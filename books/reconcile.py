"""Tie every own bank or card account to an independent closing balance, to the cent.

    opening + movement in the books == closing

Rules:
  * Opening is the PRIOR period's closing, never worked backwards from this
    period's closing (that would make the tie-out circular).
  * Closing comes from the statement; failing that, from the bank-feed
    aggregator's balance; failing that the account is UNTIED.
  * An aggregator balance includes pending lines (and anything posted after
    the period end). Those are subtracted first; pending lines are never booked.
  * A difference is listed with its likely causes. It is never "fixed" with a
    plug entry: statements win, and a person finds the missing line.

balances.json, one row per account:
    {"ledger_account", "opening", "statement_closing"?, "aggregator_balance"?,
     "pending": ["-12.00", ...], "after_period": ["5.00", ...]}

CLI:
    python -m books.reconcile --entries entries.json --balances balances.json [--ledger ledger.json]
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path

ZERO = Decimal("0.00")


def _d(x) -> Decimal:
    return Decimal(str(x)).quantize(Decimal("0.01"))


def movement_by_account(entries: list[dict]) -> dict[str, Decimal]:
    mv: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for e in entries:
        if e.get("cancelled"):
            continue
        for a in e["accounts"]:
            mv[a["account"]] += _d(a["debit"]) - _d(a["credit"])
    return mv


def likely_causes(diff: Decimal, entries: list[dict], account: str) -> list[str]:
    causes = []
    amounts = [(_d(a["debit"]) - _d(a["credit"])) for e in entries for a in e["accounts"]
               if a["account"] == account]
    if any(a == -diff for a in amounts):
        causes.append("duplicate: an entry of exactly this amount may be booked twice")
    if any(a * 2 == -diff for a in amounts):
        causes.append("wrong sign: an entry of half this amount may be booked the wrong way")
    causes.append("missing line: a bank line of this amount may not be booked yet")
    causes.append("timing: a line may fall on the other side of the cut-off")
    causes.append("unpaired transfer: the other leg may be in review")
    return causes


def reconcile(entries: list[dict], balances: list[dict]) -> list[dict]:
    mv = movement_by_account(entries)
    out = []
    for b in balances:
        acct = b["ledger_account"]
        opening = _d(b["opening"])
        books = opening + mv.get(acct, ZERO)
        if b.get("statement_closing") is not None:
            closing, source = _d(b["statement_closing"]), "statement"
        elif b.get("aggregator_balance") is not None:
            pending = sum((_d(p) for p in b.get("pending", [])), ZERO)
            after = sum((_d(p) for p in b.get("after_period", [])), ZERO)
            closing, source = _d(b["aggregator_balance"]) - pending - after, "aggregator"
        else:
            out.append({"account": acct, "status": "UNTIED", "books": str(books),
                        "reason": "no independent closing balance"})
            continue
        diff = closing - books
        row = {"account": acct, "status": "TIED" if diff == ZERO else "DIFF",
               "opening": str(opening), "movement": str(mv.get(acct, ZERO)),
               "books": str(books), "closing": str(closing), "closing_source": source,
               "difference": str(diff)}
        if diff != ZERO:
            row["likely_causes"] = likely_causes(diff, entries, acct)
        out.append(row)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="books.reconcile")
    ap.add_argument("--entries", required=True, type=Path, help="this period's entries")
    ap.add_argument("--balances", required=True, type=Path)
    ap.add_argument("--ledger", type=Path, help="use posted ledger entries instead of --entries")
    a = ap.parse_args(argv)
    load = lambda p: json.loads(p.read_text(encoding="utf-8"))
    entries = load(a.ledger)["entries"] if a.ledger else load(a.entries)
    try:
        rows = reconcile(entries, load(a.balances))
    except InvalidOperation:
        print(f"NOT RUN: {a.balances} has a balance that isn't a number. Fill in every opening and closing balance.",
              file=sys.stderr)
        return 2
    for r in rows:
        extra = f" difference {r['difference']}" if r["status"] == "DIFF" else ""
        print(f"{r['status']:6} {r['account']}{extra}")
        for c in r.get("likely_causes", []):
            print(f"         - {c}")
    return 0 if all(r["status"] == "TIED" for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
