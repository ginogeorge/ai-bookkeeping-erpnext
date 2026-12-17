"""ERPNext adapter: the same three ledger calls the poster needs, over the Frappe REST API.

Only the payload builders are unit-tested here (no network in tests). The
client reads its address and key from environment variables; nothing about a
real server lives in this repo.

    ERP_URL         e.g. https://erp.example.com
    ERP_API_KEY     an API key of a user that can create and submit Journal Entries
    ERP_API_SECRET  its secret

Tip: give the day-to-day preparer a separate ERP user that can create draft
entries but cannot submit them. Then even a buggy preparer cannot post.

CLI (never submits an entry; you do that in ERPNext):
    python -m books.erpnext check  --entries E.json          # reads only
    python -m books.erpnext drafts --entries E.json          # shows what it would create
    python -m books.erpnext drafts --entries E.json --yes    # creates drafts

The tests run these against a small stand-in server, not a real site. Try them on
a trial or test site before you point them at your own.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


def journal_entry_payload(entry: dict) -> dict:
    """Map an engine entry to an ERPNext Journal Entry document."""
    return {
        "doctype": "Journal Entry",
        "voucher_type": "Bank Entry",
        "company": entry["company"],
        "posting_date": entry["posting_date"],
        "cheque_no": entry["cheque_no"],          # idempotency key = bank transaction id
        "cheque_date": entry["posting_date"],
        "user_remark": entry.get("user_remark", ""),
        "accounts": [
            {
                "account": a["account"],
                "debit_in_account_currency": float(a["debit"]),
                "credit_in_account_currency": float(a["credit"]),
                **({"cost_center": a["cost_center"]} if a.get("cost_center") else {}),
            }
            for a in entry["accounts"]
        ],
    }


def reversal_payload(original: dict) -> dict:
    """Corrections are reversing entries: swap every debit and credit, keep the trail."""
    rev = journal_entry_payload(original)
    rev["cheque_no"] = f"REV-{original['cheque_no']}"
    rev["user_remark"] = f"Reversal of {original['cheque_no']}"
    for a in rev["accounts"]:
        a["debit_in_account_currency"], a["credit_in_account_currency"] = (
            a["credit_in_account_currency"], a["debit_in_account_currency"])
    return rev


def accounting_period_payload(company: str, start: str, end: str) -> dict:
    """Close one month for one company (ERPNext Accounting Period)."""
    return {
        "doctype": "Accounting Period",
        "period_name": f"{company} {start[:7]}",
        "company": company,
        "start_date": start,
        "end_date": end,
        "closed_documents": [{"document_type": dt, "closed": 1}
                             for dt in ("Journal Entry", "Payment Entry", "Sales Invoice", "Purchase Invoice")],
    }


class ERPNextLedger:
    def __init__(self, url: str | None = None, key: str | None = None, secret: str | None = None):
        self.url = (url or os.environ["ERP_URL"]).rstrip("/")
        self._auth = f"token {key or os.environ['ERP_API_KEY']}:{secret or os.environ['ERP_API_SECRET']}"

    def _call(self, method: str, path: str, body: dict | None = None) -> dict:
        req = urllib.request.Request(
            self.url + path, method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Authorization": self._auth, "Content-Type": "application/json",
                     "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read())

    def posted_by_cheque(self, cheque_nos: list[str]) -> list[dict]:
        filters = json.dumps([["cheque_no", "in", cheque_nos], ["docstatus", "!=", 2]])
        q = urllib.parse.urlencode({"filters": filters, "fields": json.dumps(["name", "cheque_no", "docstatus"]),
                                    "limit_page_length": 0})
        return self._call("GET", f"/api/resource/Journal%20Entry?{q}")["data"]

    def existing_names(self, doctype: str, names: list[str]) -> set[str]:
        """Which of these records exist. Reads only."""
        q = urllib.parse.urlencode({"filters": json.dumps([["name", "in", names]]),
                                    "fields": json.dumps(["name"]), "limit_page_length": 0})
        return {r["name"] for r in self._call("GET", f"/api/resource/{urllib.parse.quote(doctype)}?{q}")["data"]}

    def insert_draft(self, entry: dict) -> str:
        """Create a draft. It doesn't touch the ledger until a person submits it in ERPNext."""
        return self._call("POST", "/api/resource/Journal%20Entry", journal_entry_payload(entry))["data"]["name"]

    def insert_and_submit(self, entry: dict) -> str:
        doc = self._call("POST", "/api/resource/Journal%20Entry", journal_entry_payload(entry))["data"]
        self._call("PUT", f"/api/resource/Journal%20Entry/{urllib.parse.quote(doc['name'])}", {"docstatus": 1})
        return doc["name"]


BATCH = 50    # names per read, so the address never gets too long


def _chunks(items: list[str]) -> list[list[str]]:
    return [items[i:i + BATCH] for i in range(0, len(items), BATCH)]


def missing_records(entries: list[dict], erp) -> list[str]:
    """Companies, accounts and cost centers the entries name but the site doesn't have."""
    wanted = {"Company": {e["company"] for e in entries},
              "Account": {a["account"] for e in entries for a in e["accounts"]},
              "Cost Center": {a["cost_center"] for e in entries for a in e["accounts"] if a.get("cost_center")}}
    out = []
    for doctype, names in wanted.items():
        found: set[str] = set()
        for part in _chunks(sorted(names)):
            found |= erp.existing_names(doctype, part)
        out += [f"{doctype}: {n}" for n in sorted(names - found)]
    return out


def not_yet_there(entries: list[dict], erp) -> list[dict]:
    """Entries with no draft or submitted Journal Entry carrying their bank transaction id."""
    have: set[str] = set()
    for part in _chunks([e["cheque_no"] for e in entries]):
        have |= {r["cheque_no"] for r in erp.posted_by_cheque(part)}
    return [e for e in entries if e["cheque_no"] not in have]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="books.erpnext", description="Check a site, or create draft entries. Never submits.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("check", "drafts"):
        p = sub.add_parser(name)
        p.add_argument("--entries", required=True, type=Path)
    sub.choices["drafts"].add_argument("--yes", action="store_true", help="create the drafts; without it, only show the count")
    a = ap.parse_args(argv)
    try:
        entries = json.loads(a.entries.read_text(encoding="utf-8"))
        erp = ERPNextLedger()
        missing = missing_records(entries, erp)
        for m in missing:
            print(f"MISSING {m}")
        if missing:
            print("Create these in ERPNext first. Nothing was written.")
            return 1
        new = not_yet_there(entries, erp)
        print(f"{len(entries)} entries: {len(new)} new, {len(entries) - len(new)} already in ERPNext")
        if a.cmd == "check":
            print("OK: every company, account and cost center exists")
            return 0
        if not a.yes:
            print("Nothing was written. Add --yes to create the drafts.")
            return 0
        made = 0
        for e in new:
            try:
                print(f"draft {erp.insert_draft(e)} for {e['cheque_no']}")
            except OSError:
                print(f"STOPPED after {made} of {len(new)} drafts. Run the command again to create the rest.", file=sys.stderr)
                raise
            made += 1
        left = not_yet_there(new, erp)  # read back: a run marked OK is not proof
        print(f"created {made} drafts, read back ok: {not left}. Open and submit them in ERPNext yourself.")
        return 1 if left else 0
    except KeyError as exc:
        print(f"NOT RUN: missing {exc}. Set ERP_URL, ERP_API_KEY and ERP_API_SECRET as environment variables.", file=sys.stderr)
    except urllib.error.HTTPError as exc:
        print(f"ERPNext refused: {exc.code} {exc.reason}. Check the key and the user's permissions.", file=sys.stderr)
    except (OSError, ValueError) as exc:
        print(f"NOT RUN: {exc}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
