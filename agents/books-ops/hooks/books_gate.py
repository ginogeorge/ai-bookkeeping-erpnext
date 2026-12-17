"""PreToolUse gate for the books-ops plugin (denies; never advises).

Reads the hook JSON on stdin. Prints a PreToolUse deny when a call would
change the ledger, approve a payee rule or send mail without the gate being
in place. Silent exit 0 for everything else.

What it denies
  (a) Bash: `python -m books.poster post` or `... lock` unless `--approval FILE`
      names a JSON file that exists, has `approved_by`, and names a `backup`
      file that exists. For `post` the approval's `batch_hash` must also equal
      the `batch_hash` in the dry-run file (`--dryrun FILE`, else `dryrun.json`
      next to the `--entries` file, else in the working directory). A `post` also
      needs the auditor's receipt (`--audit FILE`, else `audit.json` next to the
      `--entries` file) saying PASS, with an `entries_hash` equal to the hash of
      the entries file being posted. An audit that never ran, failed, or checked
      other entries is denied: silence must never look like a pass.
  (b) mcp__erp__insert_doc, submit_doc, cancel_doc: the tool input must carry an
      `approval` field that points to such a file (exists, `approved_by`, backup
      exists; if the input has a `dryrun` field the hashes must match too).
  (c) mcp__db__write_query, and Bash running sqlite3/psql/mysql: a statement that
      touches the payee-rules table and updates, deletes, replaces or alters it,
      or inserts a row with status 'approved' or 'retired', must END with the
      marker `-- owner-approved:YYYY-MM-DD` (end of the statement's last line).
      The marker is at the end because some DB tools silently skip statements
      that START with a comment. UPDATE and DELETE always need the marker: the
      hook cannot see the stored status of the row, so it assumes the worst.
      Inserting a draft rule is allowed.
  (d) mcp__mail__send_message: always. Books never e-mail; the owner sends.
  (e) mcp__bankfeed__*: anything that isn't a plain read (list, get, check,
      search) or the connector's own sign-in. A feed connector such as Era
      Context can also change categories, rules, connections and billing.

Fail closed: a gated call whose input cannot be parsed is denied. A non-gated
call with garbage input is allowed. Stdin that is not JSON at all is denied
only if the raw text names a gated tool.

Lessons built in
  * A hook that times out fails OPEN. Keep it fast (standard library, no
    network, no DB) and keep a watchdog: on a gated call a hang becomes a deny.
  * Prove the hook with a real tool call in a real session, not only with unit
    tests, and test the gate against the exact command the poster runs.
  * Some DB tools skip a statement that starts with a comment, so the owner
    marker goes at the end of the line.

Limits: this is a seatbelt, not a vault. It reads the command text; it cannot
see what a script does inside. Keep scripts that write to the ledger out of
the agents' tool lists, and keep the agent `tools:` lists tight.
"""
import hashlib
import json
import os
import re
import shlex
import sys
import threading
from pathlib import Path

ERP_WRITE = re.compile(r"(^|__)erp__(insert|submit|cancel)_doc$")
DB_WRITE = re.compile(r"(^|__)db__write_query$")
MAIL_SEND = re.compile(r"(^|__)mail__send_message$")
FEED_TOOL = re.compile(r"(^|__)bankfeed__")
FEED_READ = re.compile(r"__(?:(?:list|get|check|search)(?:_[a-z0-9]+)+|authenticate|complete_authentication)$")
SHELL_TOOLS = ("Bash", "PowerShell")

POSTER_CALL = re.compile(r"(?:-m\s+books\.poster\b|books[\\/]poster\.py\b)(?P<rest>[^;&|\n]*)")
DB_CLI = re.compile(r"\b(sqlite3|psql|mysql|mariadb|duckdb)\b", re.I)
RULES_TABLE = re.compile(r"payee_rules?", re.I)
STRONG_VERB = re.compile(r"\b(update|delete|replace|upsert|merge|alter|drop|truncate)\b", re.I)
INSERT_VERB = re.compile(r"\binsert\b", re.I)
STATUS_LITERAL = re.compile(r"""['"](approved|retired)['"]|\bstatus\s*=\s*(approved|retired)\b""", re.I)
MARKER_END = re.compile(r"--[ \t]*owner-approved:\d{4}-\d{2}-\d{2}['\"\s)]*$")

_gated = [False]


class Deny(Exception):
    pass


def deny_json(reason):
    return json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": "books-ops gate: " + reason}})


def strings(obj):
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, dict):
        return [s for v in obj.values() for s in strings(v)]
    if isinstance(obj, list):
        return [s for v in obj for s in strings(v)]
    return []


def resolve(p, bases):
    path = Path(str(p).strip().strip("'\""))
    if path.is_absolute():
        return path
    for b in bases:
        cand = Path(b) / path
        if cand.exists():
            return cand
    return Path(bases[0]) / path if bases else path


def load_json(path):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as exc:
        raise Deny(f"cannot read JSON file {path}: {type(exc).__name__}")
    if not isinstance(data, dict):
        raise Deny(f"{path} is not a JSON object")
    return data


def check_approval(approval_ref, bases, need_hash_from=None):
    """Validate an approval file. Returns its batch_hash (may be None)."""
    if not isinstance(approval_ref, str) or not approval_ref.strip():
        raise Deny("no --approval file given: the owner's yes must be recorded in an approval file")
    path = resolve(approval_ref, bases)
    if not path.is_file():
        raise Deny(f"approval file does not exist: {approval_ref}")
    data = load_json(path)
    if not str(data.get("approved_by") or "").strip():
        raise Deny("approval file has no approved_by")
    backup = data.get("backup")
    if not isinstance(backup, str) or not backup.strip():
        raise Deny("approval file names no backup file")
    if not resolve(backup, [path.parent] + list(bases)).is_file():
        raise Deny(f"the backup named in the approval does not exist: {backup}")
    bh = data.get("batch_hash")
    if need_hash_from is not None:
        if not isinstance(bh, str) or not bh.strip():
            raise Deny("approval file has no batch_hash")
        dry = load_json(need_hash_from)
        dh = dry.get("batch_hash")
        if not isinstance(dh, str) or dh != bh:
            raise Deny("approval batch_hash does not match the dry run (the batch changed or was never dry-run)")
    return bh


def entries_hash(entries):
    """Same fingerprint as books.poster.batch_hash and books.audit.entries_hash."""
    canon = json.dumps(sorted(entries, key=lambda e: e["cheque_no"]), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode()).hexdigest()[:16]


def check_audit(entries_path, receipt_path):
    """The auditor's PASS receipt must exist and cover exactly these entries."""
    if not receipt_path.is_file():
        raise Deny(f"no audit receipt ({receipt_path.name}): run books.audit on these entries first")
    rec = load_json(receipt_path)
    if rec.get("result") != "PASS":
        raise Deny("the audit receipt does not say PASS: fix the findings and audit again")
    try:
        with open(entries_path, "r", encoding="utf-8") as fh:
            entries = json.load(fh)
        actual = entries_hash(entries)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        raise Deny(f"cannot read the entries file to match the audit receipt: {type(exc).__name__}")
    if rec.get("entries_hash") != actual:
        raise Deny("the audit receipt is for different entries (they changed after the audit): audit again")


def parse_poster_args(rest):
    try:
        toks = shlex.split(rest, posix=False)
    except ValueError:
        toks = rest.split()
    toks = [t.strip("'\"") for t in toks]
    sub = None
    flags = {}
    i = 0
    while i < len(toks):
        t = toks[i]
        if t.startswith("--"):
            if "=" in t:
                k, v = t.split("=", 1)
                flags[k] = v
            elif i + 1 < len(toks) and not toks[i + 1].startswith("--"):
                flags[t] = toks[i + 1]
                i += 1
            else:
                flags[t] = ""
        elif sub is None and not t.startswith("-"):
            sub = t
        i += 1
    return sub, flags


def check_poster(command, bases):
    for m in POSTER_CALL.finditer(command):
        sub, flags = parse_poster_args(m.group("rest"))
        if sub is None or sub[0] in "$`(":
            raise Deny("cannot tell which books.poster command this is; spell it out")
        if sub not in ("post", "lock"):
            continue
        _gated[0] = True
        if sub == "post":
            if "--dryrun" in flags and flags["--dryrun"]:
                dry = resolve(flags["--dryrun"], bases)
            elif flags.get("--entries"):
                dry = resolve(flags["--entries"], bases).parent / "dryrun.json"
            else:
                dry = Path(bases[0]) / "dryrun.json"
            if not dry.is_file():
                raise Deny(f"no dry-run file found ({dry.name}): run `books.poster dry-run` first")
            if not flags.get("--entries"):
                raise Deny("name the entries file with --entries, so the audit receipt can be matched to it")
            entries = resolve(flags["--entries"], bases)
            receipt = resolve(flags["--audit"], bases) if flags.get("--audit") else entries.parent / "audit.json"
            check_audit(entries, receipt)
            check_approval(flags.get("--approval"), bases, need_hash_from=dry)
        else:
            check_approval(flags.get("--approval"), bases)


def split_statements(sql):
    """Quote-aware split on ';'. The rest of the line after ';' stays with the statement."""
    out, i, n = [], 0, len(sql)
    start, quote = 0, None
    while i < n:
        c = sql[i]
        if quote:
            if c == quote:
                quote = None
        elif c in ("'", '"'):
            quote = c
        elif c == ";":
            nl = sql.find("\n", i)
            end = n if nl == -1 else nl
            out.append(sql[start:end])
            start, i = end + 1, end
        i += 1
    if start < n:
        out.append(sql[start:])
    return [s for s in out if s.strip()]


def check_sql(text):
    for st in split_statements(text):
        if not RULES_TABLE.search(st):
            continue
        strong = STRONG_VERB.search(st) is not None
        ins = INSERT_VERB.search(st) is not None and STATUS_LITERAL.search(st) is not None
        if not (strong or ins):
            continue
        _gated[0] = True
        if not MARKER_END.search(st.rstrip()):
            raise Deny("a payee-rule change needs the end-of-line marker `-- owner-approved:YYYY-MM-DD` "
                       "(only the owner approves or retires a rule; put the marker at the END of the line)")


def check(payload):
    """Raise Deny to block; return None to allow."""
    name = str(payload.get("tool_name") or "")
    if MAIL_SEND.search(name):
        _gated[0] = True
        raise Deny("books never e-mail; the owner sends. Draft the text in a file instead.")
    if FEED_TOOL.search(name) and not FEED_READ.search(name):
        _gated[0] = True
        raise Deny("the bank feed is read-only here: only list, get, check and search tools are allowed")
    is_shell = name in SHELL_TOOLS
    is_erp = ERP_WRITE.search(name) is not None
    is_db = DB_WRITE.search(name) is not None
    if not (is_shell or is_erp or is_db):
        return None
    _gated[0] = True
    ti = payload.get("tool_input")
    if not isinstance(ti, dict):
        raise Deny("tool input could not be parsed (failing closed)")
    cwd = payload.get("cwd")
    bases = [cwd] if isinstance(cwd, str) and cwd else []
    bases.append(os.getcwd())
    if is_erp:
        approval = ti.get("approval")
        dry = ti.get("dryrun")
        check_approval(approval, bases,
                       need_hash_from=resolve(dry, bases) if isinstance(dry, str) and dry else None)
        return None
    if is_db:
        text = "\n".join(strings(ti))
        if not text.strip():
            raise Deny("no statement found in the tool input (failing closed)")
        check_sql(text)
        return None
    cmd = ti.get("command")
    if not isinstance(cmd, str):
        raise Deny("shell command could not be parsed (failing closed)")
    _gated[0] = False  # most shell commands are not gated
    check_poster(cmd, bases)
    if DB_CLI.search(cmd):
        check_sql(cmd)
    return None


def salvage_name(raw):
    m = re.search(r'"tool_name"\s*:\s*"([^"]*)"', raw)
    return m.group(1) if m else ""


def main():
    def watchdog():
        if _gated[0]:
            print(deny_json("the gate timed out (failing closed)"))
            sys.stdout.flush()
        os._exit(0)

    timer = threading.Timer(10.0, watchdog)
    timer.daemon = True
    timer.start()
    raw = ""
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw or "null")
        if not isinstance(payload, dict):
            raise ValueError("payload is not an object")
        check(payload)
    except Deny as exc:
        print(deny_json(str(exc)))
    except Exception:
        name = salvage_name(raw)
        gated = (MAIL_SEND.search(name) or ERP_WRITE.search(name) or DB_WRITE.search(name)
                 or name in SHELL_TOOLS
                 or (FEED_TOOL.search(name) and not FEED_READ.search(name)))
        if gated:
            print(deny_json("could not parse the hook input for a gated tool (failing closed)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
