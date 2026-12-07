"""Month-end close calendar by business day, with the role that owns each step.

    python -m books.close_calendar 2026 1            # close of January 2026, done in February
    python -m books.close_calendar 2026 1 --holiday 2026-02-16
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta

STEPS = [
    (1, "Final pull of posted bank and card lines; cut-off (pending lines excluded)", "data puller"),
    (2, "Classify by payee rules, pair transfers, build the review list and draft entries", "bookkeeper"),
    (2, "Owner rules on the review list (each ruling becomes a rule or a one-off override)", "owner"),
    (3, "Tie every account to its statement to the cent; match transfers and intercompany", "reconciler"),
    (4, "Cut-off, accruals, depreciation, prepaid and unearned items, coding: APPROVE or REJECT", "controller"),
    (4, "Cold recomputation from the source lines: PASS or FAIL", "auditor"),
    (5, "P&L by company and cost center, balance sheet, cash flow, variances, close memo", "CFO"),
    (5, "Owner's yes in the chat; backup, dry run, post, read back; lock the month per company", "owner + poster"),
]


def business_days(year: int, month: int, holidays: set[date] | None = None):
    """Yield business days of the given month (Mon-Fri, minus holidays)."""
    holidays = holidays or set()
    d = date(year, month, 1)
    while d.month == month:
        if d.weekday() < 5 and d not in holidays:
            yield d
        d += timedelta(days=1)


def close_schedule(year: int, month: int, holidays: set[date] | None = None) -> list[tuple[date, str, str]]:
    """The close of (year, month) runs in the FOLLOWING month's first business days."""
    ny, nm = (year + 1, 1) if month == 12 else (year, month + 1)
    days = list(business_days(ny, nm, holidays))
    return [(days[bd - 1], step, role) for bd, step, role in STEPS]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="books.close_calendar")
    ap.add_argument("year", type=int)
    ap.add_argument("month", type=int)
    ap.add_argument("--holiday", action="append", default=[], type=date.fromisoformat)
    a = ap.parse_args(argv)
    for d, step, role in close_schedule(a.year, a.month, set(a.holiday)):
        print(f"{d:%a %Y-%m-%d}  {role:15} {step}")
    print("Any auditor FAIL or controller REJECT stops the close; nothing is locked.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
