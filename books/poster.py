"""The only path that writes to the ledger: backup -> dry run -> approval -> post -> read back.

The ledger here is a local JSON file (LocalLedger) so the whole gate can be run
and tested anywhere. books.erpnext shows the same calls against ERPNext's REST
API; swap it in behind the same three methods.

Rules enforced in code, not in a prompt:
  * No post without a backup taken for this batch.
  * No post without the auditor's PASS receipt (audit.json) for these exact
    entries: an audit that never ran, failed, or checked other entries is refused.
  * No post without an approval file that names that backup and the exact
    batch hash shown in the dry run. A different batch needs a new approval.
  * Idempotent: cheque_no = bank transaction id. Re-running a posted batch
    posts nothing; an entry posted in a different shape is a conflict and is
    never posted.
  * All-or-nothing: the new ledger is written in one atomic replace.
  * Nothing is posted on or before a company's locked date.
  * Read back after posting: every cheque_no is present exactly once.
  * Corrections are reversing entries, never edits or deletes.

CLI:
    python -m books.poster dry-run --entries E.json --ledger L.json --backup-dir backups
    python -m books.poster post    --entries E.json --ledger L.json --approval approval.json [--audit audit.json]
    python -m books.poster lock    --ledger L.json --company "Company A" --through 2026-01-31 --approval approval.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from books.engine import skip_posted


class GateError(RuntimeError):
    """The gate refused. Nothing was written."""


def _d(x) -> Decimal:
    return Decimal(str(x)).quantize(Decimal("0.01"))


def batch_hash(entries: list[dict]) -> str:
    canon = json.dumps(sorted(entries, key=lambda e: e["cheque_no"]), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode()).hexdigest()[:16]


class LocalLedger:
    """A JSON-file ledger: {"accounts": [...], "entries": [...], "locks": {company: "YYYY-MM-DD"}}."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def read(self) -> dict:
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data.setdefault("entries", [])
        data.setdefault("locks", {})
        return data

    def write_atomic(self, data: dict) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

    def backup(self, backup_dir: Path) -> Path:
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        dest = backup_dir / f"ledger_{stamp}.json"
        if dest.exists():  # never overwrite a backup
            raise GateError(f"backup {dest} already exists")
        shutil.copy2(self.path, dest)
        return dest


def dry_run(entries: list[dict], ledger: LocalLedger) -> dict:
    data = ledger.read()
    known = {a["name"] for a in data.get("accounts", [])}
    split = skip_posted(entries, data["entries"])
    problems = []
    for e in split["to_post"]:
        dr = sum(_d(a["debit"]) for a in e["accounts"])
        cr = sum(_d(a["credit"]) for a in e["accounts"])
        if dr != cr:
            problems.append(f"{e['cheque_no']}: debit {dr} != credit {cr}")
        for a in e["accounts"]:
            if known and a["account"] not in known:
                problems.append(f"{e['cheque_no']}: account '{a['account']}' does not exist")
        lock = data["locks"].get(e["company"])
        if lock and e["posting_date"] <= lock:
            problems.append(f"{e['cheque_no']}: {e['posting_date']} is in a locked period (through {lock})")
    total = sum((_d(a["debit"]) for e in split["to_post"] for a in e["accounts"]), Decimal("0.00"))
    return {
        "batch_hash": batch_hash(split["to_post"]),
        "to_post": len(split["to_post"]), "skipped": [e["cheque_no"] for e in split["skipped"]],
        "conflict": [e["cheque_no"] for e in split["conflict"]],
        "total_debit": str(total), "total_credit": str(total),
        "samples": split["to_post"][:5], "problems": problems,
        "rollback": "restore the backup file, or post reversing entries for these cheque_no values",
    }


def _check_approval(approval_path: Path, expected_hash: str | None) -> dict:
    if approval_path is None or not Path(approval_path).is_file():
        raise GateError("no approval file: the owner's yes for this batch is required")
    appr = json.loads(Path(approval_path).read_text(encoding="utf-8"))
    backup = appr.get("backup")
    if not backup or not Path(backup).is_file():
        raise GateError("approval does not name an existing backup file")
    if expected_hash is not None and appr.get("batch_hash") != expected_hash:
        raise GateError("approval is for a different batch (hash mismatch): show a new dry run")
    if appr.get("approved_by") != "owner":
        raise GateError("only the owner approves a post")
    return appr


def _check_audit(audit_path: Path, entries: list[dict]) -> dict:
    if audit_path is None or not Path(audit_path).is_file():
        raise GateError("no audit receipt: run books.audit on these entries first (it writes audit.json)")
    try:
        rec = json.loads(Path(audit_path).read_text(encoding="utf-8"))
    except ValueError:
        raise GateError("the audit receipt is not readable JSON")
    if not isinstance(rec, dict) or rec.get("result") != "PASS":
        raise GateError("the audit did not pass: fix the findings and audit again")
    if rec.get("entries_hash") != batch_hash(entries):
        raise GateError("the audit receipt is for different entries: audit these exact entries again")
    return rec


def post(entries: list[dict], ledger: LocalLedger, approval_path: Path, audit_path: Path | None = None) -> dict:
    """audit_path defaults to nothing: a caller that does not name a receipt is refused."""
    report = dry_run(entries, ledger)
    if report["problems"]:
        raise GateError("dry run has problems: " + "; ".join(report["problems"]))
    _check_audit(audit_path, entries)
    _check_approval(approval_path, report["batch_hash"])
    data = ledger.read()
    split = skip_posted(entries, data["entries"])
    stamp = datetime.now().isoformat(timespec="seconds")
    for e in split["to_post"]:
        data["entries"].append({**e, "posted_at": stamp})
    ledger.write_atomic(data)  # all or nothing
    return {"posted": len(split["to_post"]), "skipped": len(split["skipped"]),
            "conflict": len(split["conflict"]), "readback": read_back(split["to_post"], ledger)}


def read_back(entries: list[dict], ledger: LocalLedger) -> dict:
    """A run marked OK is not proof: count every cheque_no in the ledger itself."""
    counts: dict[str, int] = {}
    for e in ledger.read()["entries"]:
        if not e.get("cancelled"):
            counts[e["cheque_no"]] = counts.get(e["cheque_no"], 0) + 1
    missing = [e["cheque_no"] for e in entries if counts.get(e["cheque_no"], 0) == 0]
    doubled = [c for c, n in counts.items() if n > 1]
    return {"ok": not missing and not doubled, "missing": missing, "doubled": doubled}


def lock_month(ledger: LocalLedger, company: str, through: str, approval_path: Path,
               today: date | None = None) -> str:
    """Lock one ended month, directly after the last locked one, with the owner's yes."""
    _check_approval(approval_path, None)
    end = date.fromisoformat(through)
    today = today or date.today()
    nxt = date(end.year + (end.month == 12), end.month % 12 + 1, 1)
    if (nxt - end).days != 1:
        raise GateError("lock date must be the last day of a month")
    if end >= today:
        raise GateError("cannot lock a month that has not ended")
    data = ledger.read()
    last = data["locks"].get(company)
    if last:
        last_d = date.fromisoformat(last)
        expected = date(last_d.year + (last_d.month == 12), last_d.month % 12 + 1, 1)
        if (end.year, end.month) != (expected.year, expected.month):
            raise GateError(f"next month to lock is {expected:%Y-%m}; months are locked one at a time")
    data["locks"][company] = through
    ledger.write_atomic(data)
    return through


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="books.poster")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("dry-run")
    d.add_argument("--entries", required=True, type=Path)
    d.add_argument("--ledger", required=True, type=Path)
    d.add_argument("--backup-dir", required=True, type=Path)
    p = sub.add_parser("post")
    p.add_argument("--entries", required=True, type=Path)
    p.add_argument("--ledger", required=True, type=Path)
    p.add_argument("--approval", type=Path)
    p.add_argument("--audit", type=Path, help="audit receipt (default: audit.json next to --entries)")
    l = sub.add_parser("lock")
    l.add_argument("--ledger", required=True, type=Path)
    l.add_argument("--company", required=True)
    l.add_argument("--through", required=True)
    l.add_argument("--approval", type=Path)
    a = ap.parse_args(argv)
    ledger = LocalLedger(a.ledger)
    try:
        if a.cmd == "dry-run":
            entries = json.loads(a.entries.read_text(encoding="utf-8"))
            backup = ledger.backup(a.backup_dir)
            report = dry_run(entries, ledger)
            report["backup"] = str(backup)
            (a.entries.parent / "dryrun.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
            print(f"backup {backup}\nbatch {report['batch_hash']}: {report['to_post']} to post, "
                  f"{len(report['skipped'])} already posted, {len(report['conflict'])} conflicts, "
                  f"debits {report['total_debit']} = credits {report['total_credit']}")
            for prob in report["problems"]:
                print(f"PROBLEM {prob}")
            print("Waiting for the owner's yes. Approval file must name this backup and batch.")
            return 1 if report["problems"] else 0
        if a.cmd == "post":
            entries = json.loads(a.entries.read_text(encoding="utf-8"))
            res = post(entries, ledger, a.approval, a.audit or a.entries.parent / "audit.json")
            print(json.dumps(res, indent=2))
            return 0 if res["readback"]["ok"] else 1
        lock_month(ledger, a.company, a.through, a.approval)
        print(f"locked {a.company} through {a.through}")
        return 0
    except GateError as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
