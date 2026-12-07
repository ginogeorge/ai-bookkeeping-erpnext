"""ERPNext adapter: the same three ledger calls the poster needs, over the Frappe REST API.

Only the payload builders are unit-tested here (no network in tests). The
client reads its address and key from environment variables; nothing about a
real server lives in this repo.

    ERP_URL         e.g. https://erp.example.com
    ERP_API_KEY     an API key of a user that can create and submit Journal Entries
    ERP_API_SECRET  its secret

Tip: give the day-to-day preparer a separate ERP user that can create draft
entries but cannot submit them. Then even a buggy preparer cannot post.
"""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request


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


class ERPNextLedger:  # pragma: no cover - needs a live server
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

    def insert_and_submit(self, entry: dict) -> str:
        doc = self._call("POST", "/api/resource/Journal%20Entry", journal_entry_payload(entry))["data"]
        self._call("PUT", f"/api/resource/Journal%20Entry/{urllib.parse.quote(doc['name'])}", {"docstatus": 1})
        return doc["name"]
