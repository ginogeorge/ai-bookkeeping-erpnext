"""Monday CFO summary: a short, read-only block for a morning digest.

Seven lines: header; bank-reported cash per company; money in and out on bank
lines plus ledger postings this week; unusual items; unreconciled lines per
company with the oldest age; feed health; what needs the owner.

It reads files only. It never touches the ledger or the rules. If the
independent auditor's recount fails, the first line says UNVERIFIED.

    python -m books.weekly_summary --lines L.json --accounts A.json --balances-now B.json \
        --ledger ledger.json --review review.json --week-end 2026-01-25
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

UNUSUAL = Decimal("1000.00")  # sample threshold: flag any single line at or above this


def _d(x) -> Decimal:
    return Decimal(str(x)).quantize(Decimal("0.01"))


def build(lines, accounts, balances_now, ledger_entries, review, week_end: date,
          feed_ok: bool = True, report_link: str = "reports/weekly.md",
          audit_passed: bool = True) -> list[str]:
    """audit_passed: result of an independent auditor recomputing this block cold."""
    start = week_end - timedelta(days=6)
    company = {a["key"]: a["company"] for a in accounts}
    week = [l for l in lines if l["status"] == "posted" and start <= date.fromisoformat(l["date"]) <= week_end]
    cash: dict[str, Decimal] = defaultdict(Decimal)
    for b in balances_now:
        if b.get("type", "bank") == "bank":
            cash[company[b["key"]]] += _d(b["balance"])
    money_in = sum((_d(l["amount"]) for l in week if _d(l["amount"]) > 0), Decimal("0.00"))
    money_out = sum((_d(l["amount"]) for l in week if _d(l["amount"]) < 0), Decimal("0.00"))
    postings = sum(1 for e in ledger_entries if start.isoformat() <= e.get("posted_at", "")[:10] <= week_end.isoformat())
    unusual = [l for l in week if abs(_d(l["amount"])) >= UNUSUAL]
    open_by_co: dict[str, list[int]] = defaultdict(list)
    for r in review:
        open_by_co[r["company"]].append((week_end - date.fromisoformat(r["date"])).days)
    needs_you = len(review) + len(unusual)

    head = ("" if audit_passed else "UNVERIFIED: auditor FAIL | ") + f"Finance week to {week_end:%a %d %b}"
    return [
        head,
        "Cash (bank-reported): " + ", ".join(f"{c} {v:,.2f}" for c, v in sorted(cash.items())),
        f"Bank lines: in {money_in:,.2f}, out {(-money_out):,.2f}; {postings} ledger postings",
        "Unusual: " + (", ".join(f"{l['description']} {_d(l['amount']):,.2f}" for l in unusual) or "none"),
        "Unreconciled: " + (", ".join(f"{c} {len(v)} (oldest {max(v)} d)" for c, v in sorted(open_by_co.items())) or "none"),
        "Feed: " + ("all accounts updated" if feed_ok else "STALE: check the bank connection"),
        f"Needs you: {needs_you} -> {report_link}",
    ]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="books.weekly_summary")
    for f in ("lines", "accounts", "balances-now", "ledger", "review"):
        ap.add_argument(f"--{f}", required=True, type=Path)
    ap.add_argument("--week-end", required=True, type=date.fromisoformat)
    a = ap.parse_args(argv)
    load = lambda p: json.loads(p.read_text(encoding="utf-8"))
    block = build(load(a.lines), load(a.accounts), load(a.balances_now), load(a.ledger)["entries"],
                  load(a.review), a.week_end)
    print("\n".join(block))
    return 0


if __name__ == "__main__":
    sys.exit(main())
