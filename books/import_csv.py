"""Turn a bank's CSV export into the line file the engine reads.

    python -m books.import_csv --csv bank.csv --account HC-CHECKING --out my-books/lines.json

Run it once per account; lines are added to the same output file, and importing the
same file twice adds nothing. If the export has the bank's transaction id, pass
--id-col. Without one, the id is made from the account, date, amount, description and
position among identical lines, so always export whole days.

Only posted lines belong in the file. If the export has a status column, pass
--status-col: anything other than "posted" or "cleared" is left out and counted.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

DATE_FORMATS = ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y")
LONG_DIGITS = re.compile(r"\d{6,}")
CENT = Decimal("0.01")


class CsvError(ValueError):
    """The file can't be read safely. Nothing was written."""


def parse_amount(text: str) -> Decimal:
    t = text.strip().replace(",", "").replace("$", "").replace(" ", "")
    negative = t.startswith("(") and t.endswith(")")
    t = t.strip("()")
    try:
        d = Decimal(t)
        if not d.is_finite() or d != d.quantize(CENT):
            raise InvalidOperation
    except InvalidOperation as exc:
        raise CsvError(f"not a money amount: {text!r}") from exc
    return (-d if negative else d).quantize(CENT)


def parse_date(text: str, fmt: str | None) -> str:
    for f in ([fmt] if fmt else DATE_FORMATS):
        try:
            return datetime.strptime(text.strip(), f).date().isoformat()
        except ValueError:
            continue
    raise CsvError(f"can't read the date {text!r}; pass --date-format, for example %d/%m/%Y")


def convert(rows: list[dict], account: str, *, date_col="Date", amount_col="Amount",
            description_col="Description", id_col=None, status_col=None, date_format=None,
            flip_sign=False) -> tuple[list[dict], int]:
    """Return (lines, how many were left out because they weren't posted)."""
    if not rows:
        raise CsvError("the file has no lines")
    missing = [c for c in (date_col, amount_col, description_col, id_col, status_col) if c and c not in rows[0]]
    if missing:
        raise CsvError(f"no column called {', '.join(missing)}; the file has: {', '.join(map(str, rows[0]))}")
    lines, left_out, same = [], 0, {}
    for r in rows:
        if status_col and (r[status_col] or "").strip().lower() not in ("posted", "cleared"):
            left_out += 1
            continue
        day = parse_date(r[date_col] or "", date_format)
        amount = parse_amount(r[amount_col] or "")
        amount = -amount if flip_sign else amount
        desc = LONG_DIGITS.sub("######", " ".join((r[description_col] or "").split()))
        if id_col:
            lid = (r[id_col] or "").strip()
            if not lid:
                raise CsvError(f"a line on {day} has no id in column {id_col}")
        else:
            base = f"{account}|{day}|{amount}|{desc}"
            same[base] = same.get(base, 0) + 1
            lid = "csv-" + hashlib.sha256(f"{base}|{same[base]}".encode()).hexdigest()[:16]
        lines.append({"id": lid, "date": day, "amount": str(amount), "account": account,
                      "description": desc, "status": "posted"})
    if len({ln["id"] for ln in lines}) != len(lines):
        raise CsvError("the id column has repeated values")
    return lines, left_out


def merge(old: list[dict], new: list[dict]) -> tuple[list[dict], int]:
    """Add lines that aren't there yet. The same id with other details is an error, never an overwrite."""
    have = {ln["id"]: ln for ln in old}
    added = 0
    for ln in new:
        if ln["id"] not in have:
            have[ln["id"]] = ln
            added += 1
        elif have[ln["id"]] != ln:
            raise CsvError(f"line {ln['id']} is already in the file with different details")
    return sorted(have.values(), key=lambda ln: (ln["date"], ln["id"])), added


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="books.import_csv")
    ap.add_argument("--csv", required=True, type=Path)
    ap.add_argument("--account", required=True, help="the account key from accounts.json")
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--date-col", default="Date")
    ap.add_argument("--amount-col", default="Amount")
    ap.add_argument("--description-col", default="Description")
    ap.add_argument("--id-col")
    ap.add_argument("--status-col")
    ap.add_argument("--date-format")
    ap.add_argument("--flip-sign", action="store_true", help="use when money out is shown as a positive number")
    a = ap.parse_args(argv)
    try:
        with open(a.csv, newline="", encoding="utf-8-sig") as fh:
            rows = list(csv.DictReader(fh))
        lines, left_out = convert(rows, a.account, date_col=a.date_col, amount_col=a.amount_col,
                                  description_col=a.description_col, id_col=a.id_col, status_col=a.status_col,
                                  date_format=a.date_format, flip_sign=a.flip_sign)
        old = json.loads(a.out.read_text(encoding="utf-8")) if a.out.exists() else []
        merged, added = merge(old, lines)
        a.out.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError) as exc:
        print(f"NOT IMPORTED: {exc}", file=sys.stderr)
        return 2
    amounts = [Decimal(ln["amount"]) for ln in lines]
    money_in = sum((x for x in amounts if x > 0), Decimal("0.00"))
    money_out = sum((x for x in amounts if x < 0), Decimal("0.00"))
    print(f"{len(lines)} posted lines read, {added} added, {len(lines) - added} already there, {left_out} not posted")
    print(f"money in {money_in}, money out {money_out}: compare these with your statement")
    return 0


if __name__ == "__main__":
    sys.exit(main())
