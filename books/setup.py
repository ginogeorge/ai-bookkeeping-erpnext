"""Guided setup: answer one question at a time, get a working starter folder.

    python -m books.setup                              # asks you, writes my-books/
    python -m books.setup --answers answers.json       # no questions: use a saved answers file
    python -m books.setup --questions                  # list the questions and stop

It writes only to the output folder (git-ignored): accounts.json, payee_rules.csv,
ledger.json (a practice ledger), balances.json to fill in, setup_answers.json and
SETUP_PLAN.md, your own checklist with the exact commands. It never connects to a
bank or a ledger, and it never asks for a password, key or account number.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from datetime import date
from pathlib import Path

from books.engine import CATEGORIES

DEFAULT_OUT = "my-books"
DIGITS = re.compile(r"\d[\s-]?\d[\s-]?\d[\s-]?\d")     # 4+ digits in a row: looks like an account number
MONTH = re.compile(r"\d{4}-(0[1-9]|1[0-2])")

# The ledger account each category is booked to, before " - CODE" is added.
ACCOUNT_FOR = {
    "INCOME": "Income", "RENT_INCOME": "Rental Income", "INTEREST_INCOME": "Interest Income",
    "REFUND": "Refunds", "OWNER_CONTRIBUTION": "Owner Contributions", "OWNER_DRAW": "Owner Draws",
    "BANKFEE": "Bank Fees", "SOFTWARE": "Software", "UTILITIES": "Utilities",
    "INSURANCE": "Insurance", "REPAIRS": "Repairs", "SUPPLIES": "Supplies",
    "PROFESSIONAL_FEES": "Professional Fees", "TAXES_LICENSES": "Taxes and Licenses",
    "LOAN_PAYMENT": "Loan Payable", "INTERCOMPANY": "Intercompany", "OTHER_EXPENSE": "Other Expenses",
}
MONEY_IN = {"INCOME", "RENT_INCOME", "INTEREST_INCOME", "REFUND", "OWNER_CONTRIBUTION"}
BOTH_WAYS = {"TRANSFER", "INTERCOMPANY"}


class AnswerError(ValueError):
    """The answer can't be used. The message says what to type instead."""


# Every question: key, the question, why it matters, the choices (None = free text), the default.
QUESTIONS = [
    {"key": "companies", "ask": "Which companies do you keep books for?",
     "why": "Each legal entity gets its own ledger. Give each one a name and a short code.",
     "format": "Name:CODE, separated by commas. Example: Holding Company:HC, Rental LLC:RL",
     "choices": None, "default": None},
    {"key": "accounts", "ask": "Which bank accounts and cards does each company use?",
     "why": "Every line must come from a known account. Use nicknames, never account numbers.",
     "format": "CODE/Nickname:bank or CODE/Nickname:card. Example: HC/Checking:bank, HC/Card:card, RL/Checking:bank",
     "choices": None, "default": None},
    {"key": "bank_feed", "ask": "Where will the bank lines come from?",
     "why": "Start with the source you can read today. You can switch later without changing the books.",
     "choices": {"csv": "a CSV file you download from your bank (free)",
                 "era": "Era Context, the bank connector I use with Claude (live bank connections need a paid Era plan)",
                 "other": "another bank-feed service your AI tool can read"},
     "default": "csv"},
    {"key": "ledger", "ask": "Which ledger do you want to start with?",
     "why": "Practice first, so nothing touches your live books while you learn.",
     "choices": {"practice": "the practice ledger, a file on your computer",
                 "erpnext-trial": "a trial ERPNext site with nothing real in it",
                 "erpnext-live": "an ERPNext site you already run"},
     "default": "practice"},
    {"key": "agent", "ask": "Who will run the steps?",
     "why": "The scripts work without AI. The agents do the preparing, checking and explaining.",
     "choices": {"claude-code": "Claude Code with the books-ops plugin in this repo",
                 "other-agent": "another AI coding agent (you adapt the role files yourself)",
                 "scripts": "just me, running the scripts"},
     "default": "claude-code"},
    {"key": "rules_store", "ask": "Where will the payee rules live?",
     "why": "Rules are data you can read and approve. A file is enough until several agents share them.",
     "choices": {"csv": "a CSV file in your folder", "sql": "a SQL table (SQLite is enough)"},
     "default": "csv"},
    {"key": "payees", "ask": "Which payees do you see every month, and what are they?",
     "why": "These become your first rules. They start as drafts, so nothing posts until you approve them.",
     "format": "CODE/TEXT ON THE BANK LINE=CATEGORY, separated by commas, or none. "
               "Example: RL/RENT PLATFORM=RENT_INCOME, HC/SOFTWARE CO=SOFTWARE. "
               "Categories: " + ", ".join(sorted(CATEGORIES)),
     "choices": None, "default": "none"},
    {"key": "first_month", "ask": "Which month do you want to load first?",
     "why": "Pick one finished month you have statements for, so you can prove the result to the cent.",
     "format": "YYYY-MM", "choices": None, "default": None},
    {"key": "approval", "ask": "What needs your yes?",
     "why": "Start strict. Allow routine lines in advance only after a few clean months.",
     "choices": {"every-batch": "every batch, every time",
                 "routine-later": "every batch now, routine lines under a limit later"},
     "default": "every-batch"},
    {"key": "backup", "ask": "Have you restored a backup of your ledger and seen it work?",
     "why": "A backup you have never restored is a guess. Your answer decides what comes first in the plan.",
     "choices": {"yes": "yes, I have tested a restore", "no": "not yet"}, "default": "no"},
    {"key": "accountant", "ask": "Who will check the first month before you rely on it?",
     "why": "The tools keep books. They don't give tax or accounting advice.",
     "choices": {"accountant": "my accountant", "not-yet": "nobody yet"}, "default": "accountant"},
]


# ---------------------------------------------------------------- checking answers

def _items(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"[,\n]", text) if p.strip()]


def _no_numbers(text: str) -> None:
    if DIGITS.search(text):
        raise AnswerError(f"{text!r} looks like it has an account number in it; use a nickname or other text")


def parse_companies(text: str) -> list[dict]:
    out: list[dict] = []
    for item in _items(text):
        name, sep, code = (p.strip() for p in item.rpartition(":"))
        code = code.upper()
        if not sep or not name or not re.fullmatch(r"[A-Z][A-Z0-9]{0,4}", code):
            raise AnswerError(f"{item!r}: write it as Name:CODE, with a code of 1 to 5 letters or digits")
        if any(c["abbr"] == code or c["name"].lower() == name.lower() for c in out):
            raise AnswerError(f"{item!r}: each company needs its own name and code")
        out.append({"name": name, "abbr": code})
    if not out:
        raise AnswerError("give at least one company")
    return out


def _company(code: str, companies: list[dict], item: str) -> dict:
    for c in companies:
        if c["abbr"] == code.strip().upper():
            return c
    raise AnswerError(f"{item!r}: there is no company with the code {code.strip().upper()!r}")


def parse_accounts(text: str, companies: list[dict]) -> list[dict]:
    out: list[dict] = []
    for item in _items(text):
        m = re.fullmatch(r"([^/]+)/([^:]+):\s*(bank|card)", item, re.I)
        if not m:
            raise AnswerError(f"{item!r}: write it as CODE/Nickname:bank or CODE/Nickname:card")
        comp, nick, kind = _company(m[1], companies, item), m[2].strip(), m[3].lower()
        _no_numbers(nick)
        slug = re.sub(r"[^A-Z0-9]+", "-", nick.upper()).strip("-")
        if not slug:
            raise AnswerError(f"{item!r}: use letters in the nickname")
        key = f"{comp['abbr']}-{slug}"
        if any(a["key"] == key for a in out):
            raise AnswerError(f"{item!r}: you already have that account")
        if nick.lower() in {n.lower() for n in ACCOUNT_FOR.values()}:
            raise AnswerError(f"{item!r}: that nickname is also an income or expense account; choose another")
        out.append({"key": key, "company": comp["name"], "abbr": comp["abbr"],
                    "ledger_account": f"{nick} - {comp['abbr']}",
                    "cost_center": f"Main - {comp['abbr']}", "type": kind})
    without = [c["abbr"] for c in companies if c["abbr"] not in {a["abbr"] for a in out}]
    if without:
        raise AnswerError(f"add at least one account for: {', '.join(without)}")
    return out


def parse_payees(text: str, companies: list[dict]) -> list[dict]:
    if text.strip().lower() in ("", "none"):
        return []
    rules: list[dict] = []
    for item in _items(text):
        m = re.fullmatch(r"([^/]+)/(.+)=\s*([A-Za-z_]+)", item)
        if not m:
            raise AnswerError(f"{item!r}: write it as CODE/TEXT=CATEGORY")
        comp, match, cat = _company(m[1], companies, item), m[2].strip().upper(), m[3].upper()
        _no_numbers(match)
        if cat not in CATEGORIES:
            raise AnswerError(f"{item!r}: {cat} isn't a category; choose from {', '.join(sorted(CATEGORIES))}")
        transfer = cat == "TRANSFER"
        rules.append({
            "id": len(rules) + 1, "company": comp["name"], "match_text": match,
            "direction": "any" if cat in BOTH_WAYS else "in" if cat in MONEY_IN else "out",
            "category": cat, "account": "" if transfer else f"{ACCOUNT_FOR[cat]} - {comp['abbr']}",
            "cost_center": "" if transfer else f"Main - {comp['abbr']}",
            "priority": 5 if transfer else 10, "status": "draft"})
    return rules


def parse_month(text: str, today: date | None = None) -> str:
    if not MONTH.fullmatch(text):
        raise AnswerError("write the month as YYYY-MM, for example 2026-01")
    if text >= f"{today or date.today():%Y-%m}":
        raise AnswerError("pick a month that has already ended")
    return text


def check(key: str, value, so_far: dict, today: date | None = None):
    """Return the parsed answer, or raise AnswerError. `so_far` holds earlier parsed answers."""
    q = next(q for q in QUESTIONS if q["key"] == key)
    if not isinstance(value, str):
        raise AnswerError("the answer must be text")
    value = value.strip() or (q["default"] or "")
    if q["choices"]:
        names = list(q["choices"])
        if value.isdigit() and 1 <= int(value) <= len(names):
            return names[int(value) - 1]
        if value.lower() in names:
            return value.lower()
        raise AnswerError(f"choose one of: {', '.join(names)}")
    if not value:
        raise AnswerError("this one needs an answer")
    if key == "companies":
        return parse_companies(value)
    if key == "accounts":
        return parse_accounts(value, so_far["companies"])
    if key == "payees":
        return parse_payees(value, so_far["companies"])
    return parse_month(value, today)


def check_all(raw: dict, today: date | None = None) -> dict:
    unknown = set(raw) - {q["key"] for q in QUESTIONS}
    if unknown:
        raise AnswerError(f"unknown answers: {', '.join(sorted(unknown))}")
    parsed: dict = {}
    for q in QUESTIONS:
        try:
            parsed[q["key"]] = check(q["key"], raw.get(q["key"], ""), parsed, today)
        except AnswerError as exc:
            raise AnswerError(f"{q['key']}: {exc}") from exc
    return parsed


# ---------------------------------------------------------------- the files

def practice_ledger(p: dict) -> dict:
    names = {a["ledger_account"] for a in p["accounts"]}
    for c in p["companies"]:
        names |= {f"{n} - {c['abbr']}" for n in (*ACCOUNT_FOR.values(), "Transfers in Transit", "Suspense")}
    return {"accounts": [{"name": n} for n in sorted(names)], "entries": [], "locks": {}}


def _code(*lines: str) -> str:
    return "```\n" + "\n".join(lines) + "\n```"


def plan_steps(p: dict, out: str) -> list[tuple[str, str, str]]:
    """(title, what to do, the check) for each step that fits the answers."""
    month, key = p["first_month"], p["accounts"][0]["key"]
    steps = [("Run the sample month", _code("python examples/demo.py"),
              "it refuses to post without an approval, posts after one, and posts nothing on the second run.")]

    if p["bank_feed"] == "csv":
        feed = (f"Download {month} from your bank as CSV, one file per account. Run this for each file, with that "
                f"account's key from `{out}/accounts.json`:\n\n"
                + _code(f"python -m books.import_csv --csv bank.csv --account {key} --out {out}/lines.json")
                + "\n\nIf your bank names its columns differently, add `--date-col`, `--amount-col` and "
                "`--description-col`. If money out shows as a positive number, add `--flip-sign`.")
    elif p["bank_feed"] == "era":
        feed = ("Create an Era account and connect your bank there. Copy `examples/mcp.example.json` to `.mcp.json` in "
                "the repo folder, start Claude Code with `claude --plugin-dir agents/books-ops`, type `/mcp` and sign in "
                f"to Era. Then ask: \"Use data-puller to pull the posted lines for {month} into {out}/lines.json, for "
                f"the accounts in {out}/accounts.json.\"\n\nLive bank connections are part of Era's paid plans. Without "
                "one, download a CSV from your bank and use `python -m books.import_csv`.")
    else:
        feed = (f"Have your service write `{out}/lines.json` in the same shape as `sample_data/bank_lines.json`: id, "
                "date, amount (negative = money out), account, description, status. Keep the bank's transaction id as the id.")
    steps.append((f"Get the bank lines for {month}", feed,
                  "money in and money out match your statement, and money out is negative."))

    rules = (f"Open `{out}/payee_rules.csv`. For each rule, check the text, category and account, then change `draft` to "
             "`approved` yourself." if p["payees"] else
             f"Add your first rules to `{out}/payee_rules.csv`. Use `sample_data/payee_rules.csv` as the pattern.")
    if p["rules_store"] == "sql":
        rules += (" Once the rules settle, load them into a SQL table called `payee_rules` with the same columns. The "
                  "scripts read CSV, so export the table to this file before each run.")
    steps.append(("Approve your rules", rules, "you can explain every approved rule in one sentence."))

    steps.append((
        "Classify, draft and audit",
        _code(f"python -m books.engine classify --lines {out}/lines.json --rules {out}/payee_rules.csv "
              f"--accounts {out}/accounts.json --out {out}/rows.json",
              f"python -m books.engine prepare --rows {out}/rows.json --accounts {out}/accounts.json "
              f"--out {out}/entries.json --review-out {out}/review.json",
              f"python -m books.audit --source {out}/lines.json --entries {out}/entries.json "
              f"--accounts {out}/accounts.json --review {out}/review.json")
        + f"\n\nGo through `{out}/review.json`. Add a rule for each line you recognise, then run the three commands again.",
        "the audit says PASS, and you agree with the reason for every line still in review."))
    steps.append((
        "Tie every account to its statement",
        f"Put the opening and closing balance from your statements in `{out}/balances.json`. A card balance you owe is "
        "negative.\n\n" + _code(f"python -m books.reconcile --entries {out}/entries.json --balances {out}/balances.json"),
        "every account says TIED. If one doesn't, find the line. Never add an entry to force it."))
    steps.append((
        "Post to the practice ledger",
        _code(f"python -m books.poster dry-run --entries {out}/entries.json --ledger {out}/ledger.json "
              f"--backup-dir {out}/backups")
        + f"\n\nRead the count and totals. If you agree, write `{out}/approval.json` yourself: copy `batch_hash` and "
        f"`backup` from `{out}/dryrun.json` and set `approved_by` to `owner`. Then:\n\n"
        + _code(f"python -m books.poster post --entries {out}/entries.json --ledger {out}/ledger.json "
                f"--approval {out}/approval.json"),
        "do a new dry run afterwards: it has 0 to post."))

    if p["agent"] == "claude-code":
        steps.append(("Hand the steps to the agents",
                      _code("claude --plugin-dir agents/books-ops")
                      + "\n\nAsk for the bookkeeper, then the auditor, on the same month. Keep the files you made by hand "
                      "as the answer key.",
                      "ask it to run `python -m books.poster post` with no approval file. The gate must deny it."))
    elif p["agent"] == "other-agent":
        steps.append(("Hand the steps to your agent",
                      "The role files in `agents/books-ops/agents/` are plain text: copy the rules and limits into your "
                      "tool. The gate hook is written for Claude Code, so build the same block in your tool before it can post.",
                      "ask your agent to post with no approval file. Something other than its good behaviour must stop it."))

    if p["ledger"] != "practice":
        if p["backup"] == "no":
            steps.append(("Back up ERPNext and test a restore",
                          "Take a backup, restore it to a separate site and open an entry there. Do this before anything "
                          "writes to ERPNext.", "the restored site shows the same balances."))
        site = ("For a throwaway trial site, follow the quick start at https://github.com/frappe/frappe_docker. It needs "
                "Docker and is a demo, not a place for real books."
                if p["ledger"] == "erpnext-trial" else "Use a test copy of your site first, not the live one.")
        codes = ", ".join(f"{c['name']} ({c['abbr']})" for c in p["companies"])
        steps.append((
            "Connect ERPNext, drafts only",
            f"{site} Use the same company codes there: {codes}. Create the accounts and cost centers your files name. "
            "Make a user that can create Journal Entries but not submit them, and generate its API key on the user's "
            "Settings tab, under API Access. Set `ERP_URL`, `ERP_API_KEY` and `ERP_API_SECRET` as environment variables. "
            "Never paste them into a chat or a file in this repo.\n\n"
            + _code(f"python -m books.erpnext check --entries {out}/entries.json",
                    f"python -m books.erpnext drafts --entries {out}/entries.json",
                    f"python -m books.erpnext drafts --entries {out}/entries.json --yes")
            + "\n\nThe first command only reads. The second shows what it would create. The third creates drafts, which "
            "you open and submit in ERPNext yourself.",
            "the drafts match the practice ledger, and running the last command again creates 0."))

    last = ("Show the month to your accountant before you rely on it." if p["accountant"] == "accountant" else
            "Find an accountant to look at the month before you rely on it.")
    last += (" Then lock it (`python -m books.poster lock` for the practice ledger, an Accounting Period in ERPNext) and "
             "start the next month.")
    if p["approval"] == "routine-later":
        last += (" After a few clean months, write down which routine lines may post without asking, with a limit per line "
                 "and per run. This repo doesn't automate that part.")
    steps.append(("Get it checked, then lock the month", last, "the next month opens with this month's closing balance."))
    return steps


def plan(p: dict, out: str) -> str:
    chosen = [("Bank feed", p["bank_feed"]), ("Ledger", p["ledger"]), ("Run by", p["agent"]),
              ("Rules in", p["rules_store"]), ("Your yes", p["approval"]), ("First month", p["first_month"])]
    text = ["# Your setup plan", "",
            "Made by `python -m books.setup` from your answers. Run every command from the repo folder. Work down the list "
            "and stop when a check fails.", "", "| Choice | Yours |", "|---|---|"]
    text += [f"| {k} | {v} |" for k, v in chosen]
    for n, (title, body, ok) in enumerate(plan_steps(p, out), 1):
        text += ["", f"## {n}. {title}", "", body, "", f"- [ ] **Check:** {ok}"]
    text += ["", "Type `py` instead of `python` if Windows doesn't find it. `docs/tools.md` explains each tool and the "
             "alternatives.", "", "For general information only, not tax, legal, accounting or financial advice.", ""]
    return "\n".join(text)


def refuse_if_used(out: Path) -> None:
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise AnswerError(f"{out} already exists and isn't empty. Nothing was changed. Choose another folder with --out")


def write_all(p: dict, raw: dict, out: Path) -> list[str]:
    refuse_if_used(out)
    out.mkdir(parents=True, exist_ok=True)

    def dump(name: str, data) -> None:
        (out / name).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    dump("setup_answers.json", raw)
    dump("accounts.json", p["accounts"])
    dump("ledger.json", practice_ledger(p))
    dump("balances.json", [{"ledger_account": a["ledger_account"], "opening": "FILL IN",
                            "statement_closing": "FILL IN"} for a in p["accounts"]])
    with open(out / "payee_rules.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, ["id", "company", "match_text", "direction", "category", "account",
                                "cost_center", "priority", "status"])
        w.writeheader()
        w.writerows(p["payees"])
    (out / "SETUP_PLAN.md").write_text(plan(p, out.as_posix()), encoding="utf-8")
    return sorted(f.name for f in out.iterdir())


# ---------------------------------------------------------------- asking

def show(n: int, q: dict) -> str:
    text = [f"\n{n}/{len(QUESTIONS)}  {q['ask']}", f"     {q['why']}"]
    if q["choices"]:
        text += [f"     {i}. {name}: {what}" for i, (name, what) in enumerate(q["choices"].items(), 1)]
    else:
        text.append(f"     Format: {q['format']}")
    return "\n".join(text)


def interview(read=input, say=print, today: date | None = None) -> tuple[dict, dict]:
    """Ask every question, again if the answer can't be used. Returns (answers as typed, parsed)."""
    raw: dict = {}
    parsed: dict = {}
    for n, q in enumerate(QUESTIONS, 1):
        say(show(n, q))
        default = f" [{q['default']}]" if q["default"] else ""
        while True:
            answer = read(f"     Your answer{default}: ")
            try:
                parsed[q["key"]] = check(q["key"], answer, parsed, today)
            except AnswerError as exc:
                say(f"     Not yet: {exc}.")
                continue
            raw[q["key"]] = parsed[q["key"]] if q["choices"] else (answer.strip() or q["default"])
            break
    return raw, parsed


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="books.setup", description="Guided setup, one question at a time.")
    ap.add_argument("--out", type=Path, default=Path(DEFAULT_OUT))
    ap.add_argument("--answers", type=Path, help="a JSON file with the answers; asks nothing")
    ap.add_argument("--questions", action="store_true", help="print the questions and stop")
    a = ap.parse_args(argv)
    if a.questions:
        for n, q in enumerate(QUESTIONS, 1):
            print(show(n, q))
            print(f"     Key: {q['key']}" + (f"   Default: {q['default']}" if q["default"] else ""))
        return 0
    try:
        refuse_if_used(a.out)
        if a.answers:
            raw = json.loads(a.answers.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise AnswerError("the answers file must be a JSON object")
            parsed = check_all(raw)
        else:
            print(f"{len(QUESTIONS)} questions. Press Enter to take the answer in brackets. "
                  "Never type a password, key or account number here.")
            raw, parsed = interview()
        files = write_all(parsed, raw, a.out)
    except (OSError, ValueError) as exc:
        print(f"NOT SET UP: {exc}", file=sys.stderr)
        return 2
    except (EOFError, KeyboardInterrupt):
        print("\nStopped. Nothing was written.", file=sys.stderr)
        return 1
    print(f"\nWrote {a.out.as_posix()}/: {', '.join(files)}\nOpen {a.out.as_posix()}/SETUP_PLAN.md and start at step 1.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
