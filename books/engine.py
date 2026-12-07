"""Bookkeeping engine: validate bank lines, classify them by payee rules, pair
transfers between own accounts, build the review list and draft journal entries.

The engine prepares; it never posts. Posting is books.poster's job, after
books.audit (which does not import this module) has passed the entries.

Data shapes (all money is a decimal string, negative = money out):

    line    {"id", "date", "amount", "account", "description", "status",
             "transfer_link"?}            status: "posted" | "pending"
    rule    {"id", "company", "match_text", "direction", "category", "account",
             "cost_center", "priority", "status"}   status: draft|approved|retired
    account {"key", "company", "abbr", "ledger_account", "cost_center", "type"}

CLI:
    python -m books.engine classify --lines L.json --rules R.csv --accounts A.json --out rows.json
    python -m books.engine prepare  --rows rows.json --accounts A.json --out entries.json
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

CENT = Decimal("0.01")
TRANSFER = "TRANSFER"
TRANSFER_WINDOW_AFTER = 5    # in-leg may post up to 5 days after the out-leg
TRANSFER_WINDOW_BEFORE = 3   # ...or up to 3 days before it (card autopay posts first)
CATEGORIES = {
    "INCOME", "RENT_INCOME", "INTEREST_INCOME", "REFUND", "OWNER_CONTRIBUTION",
    "OWNER_DRAW", "TRANSFER", "BANKFEE", "SOFTWARE", "UTILITIES", "INSURANCE",
    "REPAIRS", "SUPPLIES", "PROFESSIONAL_FEES", "TAXES_LICENSES", "LOAN_PAYMENT",
    "INTERCOMPANY", "OTHER_EXPENSE",
}


class InputError(ValueError):
    """Raised when inputs are not safe to classify. Nothing is half-processed."""


# ---------------------------------------------------------------- loading

def money(value) -> Decimal:
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise InputError(f"not a money amount: {value!r}") from exc
    if d != d.quantize(CENT):
        raise InputError(f"more than 2 decimals: {value!r}")
    return d.quantize(CENT)


def load_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_rules(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    for r in rows:
        r["id"] = int(r["id"])
        r["priority"] = int(r["priority"])
        r["cost_center"] = r.get("cost_center") or None
        r["account"] = r.get("account") or None
    return rows


def validate_inputs(lines: list[dict], rules: list[dict], accounts: list[dict]) -> list[dict]:
    """Return the posted lines only. Raise InputError on anything unsafe."""
    keys = {a["key"] for a in accounts}
    seen: set[str] = set()
    errors: list[str] = []
    for ln in lines:
        lid = ln.get("id")
        if not lid:
            errors.append("line without id")
            continue
        if lid in seen:
            errors.append(f"duplicate line id {lid}")
        seen.add(lid)
        if ln.get("account") not in keys:
            errors.append(f"{lid}: unknown account key {ln.get('account')!r}")
        try:
            date.fromisoformat(ln["date"])
            money(ln["amount"])
        except (KeyError, ValueError, InputError) as exc:
            errors.append(f"{lid}: {exc}")
        if ln.get("status") not in ("posted", "pending"):
            errors.append(f"{lid}: status must be posted or pending")
    for r in rules:
        if r["direction"] not in ("in", "out", "any"):
            errors.append(f"rule {r['id']}: bad direction")
        if r["status"] not in ("draft", "approved", "retired"):
            errors.append(f"rule {r['id']}: bad status")
        if r["category"] not in CATEGORIES:
            errors.append(f"rule {r['id']}: unknown category {r['category']}")
    if errors:
        raise InputError("; ".join(errors))
    # Cut-off: pending lines are never booked; they can still change or vanish.
    return [ln for ln in lines if ln["status"] == "posted"]


# ---------------------------------------------------------------- classify

def _account_map(accounts: list[dict]) -> dict[str, dict]:
    return {a["key"]: a for a in accounts}


def match_rule(line: dict, company: str, rules: list[dict]) -> dict | None:
    """First live rule by (priority, id) whose company, direction and text match."""
    text = (line.get("description", "") + " " + line.get("raw", "")).upper()
    direction = "in" if money(line["amount"]) > 0 else "out"
    for r in sorted(rules, key=lambda r: (r["priority"], r["id"])):
        if r["status"] == "retired" or r["company"] != company:
            continue
        if r["direction"] not in (direction, "any"):
            continue
        if r["match_text"].upper() in text:
            return r
    return None


def classify(lines: list[dict], rules: list[dict], accounts: list[dict]) -> list[dict]:
    amap = _account_map(accounts)
    rows = []
    for ln in validate_inputs(lines, rules, accounts):
        acct = amap[ln["account"]]
        rule = match_rule(ln, acct["company"], rules)
        row = {
            "id": ln["id"], "date": ln["date"], "amount": str(money(ln["amount"])),
            "company": acct["company"], "own_account": acct["ledger_account"],
            "account_key": ln["account"], "desc": ln.get("description", ""),
            "transfer_link": ln.get("transfer_link"),
            "category": None, "account": None, "cost_center": None,
            "rule_id": None, "pair": None, "review": [],
        }
        if rule is None:
            row["review"].append("no rule")
        else:
            row.update(category=rule["category"], account=rule["account"], rule_id=rule["id"])
            cc = rule["cost_center"]
            row["cost_center"] = acct.get("cost_center") if cc == "@acct" else cc
            if rule["status"] == "draft":
                row["review"].append(f"draft rule {rule['id']}")
        rows.append(row)
    pair_transfers(rows)
    return rows


def _days(a: str, b: str) -> int:
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def match_score(out_row: dict, in_row: dict) -> tuple[int, int] | None:
    """Lower is better. None = not a valid pair."""
    if out_row["company"] != in_row["company"]:
        return None
    if money(out_row["amount"]) != -money(in_row["amount"]) or money(out_row["amount"]) >= 0:
        return None
    gap = _days(out_row["date"], in_row["date"])
    if not -TRANSFER_WINDOW_BEFORE <= gap <= TRANSFER_WINDOW_AFTER:
        return None
    same_account = out_row["account_key"] == in_row["account_key"]
    if same_account and "RETURN" not in in_row["desc"].upper():
        return None
    return (abs(gap), 1 if same_account else 0)


def pair_transfers(rows: list[dict]) -> None:
    """Pair TRANSFER legs in place. Unpaired legs go to review and never post."""
    legs = [r for r in rows if r["category"] == TRANSFER]
    outs = sorted((r for r in legs if money(r["amount"]) < 0), key=lambda r: (r["date"], r["id"]))
    ins = [r for r in legs if money(r["amount"]) > 0]
    used: set[str] = set()
    # 1. The aggregator's own transfer link wins when both legs carry it.
    by_link: dict[str, list[dict]] = {}
    for r in legs:
        if r.get("transfer_link"):
            by_link.setdefault(r["transfer_link"], []).append(r)
    for group in by_link.values():
        o = [r for r in group if money(r["amount"]) < 0]
        i = [r for r in group if money(r["amount"]) > 0]
        if len(o) == 1 and len(i) == 1 and match_score(o[0], i[0]) is not None:
            o[0]["pair"], i[0]["pair"] = i[0]["id"], o[0]["id"]
            used.update({o[0]["id"], i[0]["id"]})
    # 2. Otherwise: exact opposite amount, same company, date window, closest wins.
    for o in outs:
        if o["id"] in used:
            continue
        best = None
        for i in ins:
            if i["id"] in used:
                continue
            score = match_score(o, i)
            if score is not None and (best is None or score < best[0]):
                best = (score, i)
        if best:
            i = best[1]
            o["pair"], i["pair"] = i["id"], o["id"]
            used.update({o["id"], i["id"]})
    for r in legs:
        if r["pair"] is None:
            r["review"].append("unpaired transfer")


# ---------------------------------------------------------------- entries

def _jl(account: str, debit: Decimal = Decimal(0), credit: Decimal = Decimal(0), cc=None) -> dict:
    return {"account": account, "debit": str(debit.quantize(CENT)),
            "credit": str(credit.quantize(CENT)), "cost_center": cc}


def prepare_entries(rows: list[dict], accounts: list[dict]) -> tuple[list[dict], list[dict]]:
    """Return (entries, review). Rows with any review reason are not drafted."""
    amap = {a["ledger_account"]: a for a in accounts}
    by_id = {r["id"]: r for r in rows}
    entries, review, done = [], [], set()
    for r in sorted(rows, key=lambda r: (r["date"], r["id"])):
        if r["id"] in done:
            continue
        if r["review"]:
            review.append({"id": r["id"], "date": r["date"], "amount": r["amount"],
                           "company": r["company"], "desc": r["desc"], "reasons": r["review"]})
            continue
        abbr = amap[r["own_account"]]["abbr"]
        amt = money(r["amount"])
        if r["category"] == TRANSFER:
            other = by_id[r["pair"]]
            if other["review"]:
                review.append({"id": r["id"], "date": r["date"], "amount": r["amount"],
                               "company": r["company"], "desc": r["desc"],
                               "reasons": [f"pair {other['id']} is in review"]})
                continue
            out_r, in_r = (r, other) if amt < 0 else (other, r)
            size = -money(out_r["amount"])
            if out_r["own_account"] == in_r["own_account"]:
                # Same-account bounce: two one-sided entries through Transfers in Transit,
                # so each leg reconciles against its own bank line.
                transit = f"Transfers in Transit - {abbr}"
                entries.append(_entry(out_r, [_jl(transit, debit=size), _jl(out_r["own_account"], credit=size)],
                                      out_r["id"], "transfer out (in transit)"))
                entries.append(_entry(in_r, [_jl(in_r["own_account"], debit=size), _jl(transit, credit=size)],
                                      in_r["id"], "transfer back (in transit)"))
            else:
                later = max(out_r, in_r, key=lambda x: (x["date"], x["id"]))
                entries.append(_entry(later, [_jl(in_r["own_account"], debit=size),
                                              _jl(out_r["own_account"], credit=size)],
                                      f"{out_r['id']}+{in_r['id']}", "transfer between own accounts"))
            done.update({r["id"], other["id"]})
            continue
        target = r["account"] or f"Suspense - {abbr}"
        if amt < 0:
            jl = [_jl(target, debit=-amt, cc=r["cost_center"]), _jl(r["own_account"], credit=-amt)]
        else:
            jl = [_jl(r["own_account"], debit=amt), _jl(target, credit=amt, cc=r["cost_center"])]
        entries.append(_entry(r, jl, r["id"], r["desc"]))
        done.add(r["id"])
    return entries, review


def _entry(row: dict, lines: list[dict], cheque_no: str, remark: str) -> dict:
    return {"company": row["company"], "posting_date": row["date"], "cheque_no": cheque_no,
            "user_remark": remark, "accounts": lines}


def entry_shape(e: dict) -> tuple:
    return (e["company"], e["posting_date"],
            tuple(sorted((a["account"], a["debit"], a["credit"]) for a in e["accounts"])))


def skip_posted(entries: list[dict], ledger: list[dict]) -> dict[str, list[dict]]:
    """Split entries into to_post / skipped (already posted, same shape) / conflict.

    Idempotency key: cheque_no = bank transaction id ("idOut+idIn" for a pair).
    A conflict (posted in a different shape, or one leg of a pair already used
    by another entry) is never posted; a person looks at it.
    """
    posted = {e["cheque_no"]: e for e in ledger if not e.get("cancelled")}
    used_ids = {i: e["cheque_no"] for e in posted.values() for i in e["cheque_no"].split("+")}
    out = {"to_post": [], "skipped": [], "conflict": []}
    for e in entries:
        prev = posted.get(e["cheque_no"])
        if prev is not None:
            out["skipped" if entry_shape(prev) == entry_shape(e) else "conflict"].append(e)
        elif any(i in used_ids for i in e["cheque_no"].split("+")):
            out["conflict"].append(e)
        else:
            out["to_post"].append(e)
    return out


def summarize(rows: list[dict]) -> dict:
    s = {"lines": len(rows), "in": Decimal(0), "out": Decimal(0), "review": 0, "by_category": {}}
    for r in rows:
        a = money(r["amount"])
        s["in" if a > 0 else "out"] += a
        s["review"] += bool(r["review"])
        k = r["category"] or "UNCLASSIFIED"
        s["by_category"][k] = str(money(s["by_category"].get(k, "0")) + a)
    s["in"], s["out"] = str(s["in"]), str(s["out"])
    return s


# ---------------------------------------------------------------- CLI

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="books.engine")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("classify")
    c.add_argument("--lines", required=True, type=Path)
    c.add_argument("--rules", required=True, type=Path)
    c.add_argument("--accounts", required=True, type=Path)
    c.add_argument("--out", required=True, type=Path)
    p = sub.add_parser("prepare")
    p.add_argument("--rows", required=True, type=Path)
    p.add_argument("--accounts", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--review-out", type=Path)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "classify":
            rows = classify(load_json(a.lines), load_rules(a.rules), load_json(a.accounts))
            a.out.write_text(json.dumps(rows, indent=2), encoding="utf-8")
            print(json.dumps(summarize(rows)))
        else:
            entries, review = prepare_entries(load_json(a.rows), load_json(a.accounts))
            a.out.write_text(json.dumps(entries, indent=2), encoding="utf-8")
            if a.review_out:
                a.review_out.write_text(json.dumps(review, indent=2), encoding="utf-8")
            print(f"{len(entries)} draft entries, {len(review)} lines in review")
    except InputError as exc:
        print(f"INPUT ERROR: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
