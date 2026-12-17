"""Independent audit of draft journal entries against the source bank lines.

This module deliberately does NOT import books.engine. It recomputes from the
source lines and the entries alone, so a bug in the preparer cannot hide
itself in the check. It never sees the preparer's reasoning.

Checks (each finding names the entry or source id):
    UNBALANCED       debits != credits in an entry
    DUPLICATE        a source id covered by more than one entry
    UNCOVERED        a posted source line covered by no entry and not on the review list
    UNKNOWN_SOURCE   an entry cites an id that is not a posted source line
    WRONG_AMOUNT     the own-account movement != the source amount
    WRONG_DATE       an entry dated before its source line
    BROKEN_TRANSFER  a two-id entry that does not move equal, opposite amounts
                     between the two own accounts, or touches a non-own account
    ACCOUNT_DRIFT    per own account, entry movement != source movement
    TRANSIT_OPEN     a transit account does not net to zero

Receipt: every CLI run writes `audit.json` next to the entries file (or to
--receipt): PASS or FAIL, the number of findings and the fingerprint of the
exact entries it checked. The poster refuses to post without a PASS receipt
whose fingerprint matches the batch, so an audit that never ran, failed, or
checked a different version of the entries cannot look like one that passed.
A FAIL run overwrites an older PASS receipt.

CLI (exit 0 = PASS, 1 = FAIL):
    python -m books.audit --source lines.json --entries entries.json --accounts accounts.json [--review review.json] [--receipt audit.json]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from pathlib import Path

ZERO = Decimal("0.00")


def _d(x) -> Decimal:
    return Decimal(str(x)).quantize(Decimal("0.01"))


def entries_hash(entries: list[dict]) -> str:
    """Fingerprint of a set of entries, order-independent.

    Kept here on purpose instead of importing it, so the audit depends on no
    other books module. It must give the same value as poster.batch_hash for
    the same entries; a test checks that.
    """
    canon = json.dumps(sorted(entries, key=lambda e: e["cheque_no"]), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode()).hexdigest()[:16]


def receipt(entries: list[dict], findings: list[str]) -> dict:
    """The record the poster checks before it posts."""
    return {"result": "PASS" if not findings else "FAIL", "findings": len(findings),
            "entries_hash": entries_hash(entries), "entries": len(entries),
            "auditor": "books.audit", "audited_at": datetime.now().isoformat(timespec="seconds")}


def audit(source: list[dict], entries: list[dict], accounts: list[dict],
          review_ids: set[str] | None = None) -> list[str]:
    review_ids = review_ids or set()
    src = {s["id"]: s for s in source if s.get("status", "posted") == "posted"}
    own = {a["key"]: a["ledger_account"] for a in accounts}
    own_accounts = set(own.values())
    findings: list[str] = []
    covered: dict[str, int] = defaultdict(int)
    movement: dict[str, Decimal] = defaultdict(lambda: ZERO)
    transit: dict[str, Decimal] = defaultdict(lambda: ZERO)

    for e in entries:
        cid = e["cheque_no"]
        ids = cid.split("+")
        dr = sum((_d(a["debit"]) for a in e["accounts"]), ZERO)
        cr = sum((_d(a["credit"]) for a in e["accounts"]), ZERO)
        if dr != cr:
            findings.append(f"UNBALANCED {cid}: debit {dr} credit {cr}")
        net = defaultdict(lambda: ZERO)
        for a in e["accounts"]:
            net[a["account"]] += _d(a["debit"]) - _d(a["credit"])
            if "in Transit" in a["account"]:
                transit[a["account"]] += _d(a["debit"]) - _d(a["credit"])
        for acct, amt in net.items():
            if acct in own_accounts:
                movement[acct] += amt
        for i in ids:
            covered[i] += 1
            if i not in src:
                findings.append(f"UNKNOWN_SOURCE {cid}: {i} is not a posted source line")
            elif e["posting_date"] < src[i]["date"]:
                findings.append(f"WRONG_DATE {cid}: dated {e['posting_date']} before source {src[i]['date']}")
        if any(i not in src for i in ids):
            continue
        if len(ids) == 1:
            s = src[ids[0]]
            got = net.get(own[s["account"]], ZERO)
            if got != _d(s["amount"]):
                findings.append(f"WRONG_AMOUNT {cid}: own account moves {got}, source says {_d(s['amount'])}")
        elif len(ids) == 2:
            a, b = (src[i] for i in ids)
            acc_a, acc_b = own[a["account"]], own[b["account"]]
            ok = (_d(a["amount"]) == -_d(b["amount"]) and acc_a != acc_b
                  and net.get(acc_a, ZERO) == _d(a["amount"])
                  and net.get(acc_b, ZERO) == _d(b["amount"])
                  and all(acct in own_accounts or v == ZERO for acct, v in net.items()))
            if not ok:
                findings.append(f"BROKEN_TRANSFER {cid}")
        else:
            findings.append(f"BROKEN_TRANSFER {cid}: cites {len(ids)} source lines")

    for i, n in covered.items():
        if n > 1:
            findings.append(f"DUPLICATE {i}: covered by {n} entries")
    for i in src:
        if i not in covered and i not in review_ids:
            findings.append(f"UNCOVERED {i}: no entry and not on the review list")

    expected: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for s in src.values():
        if s["id"] in covered:
            expected[own[s["account"]]] += _d(s["amount"])
    for acct in sorted(set(expected) | set(movement)):
        if expected[acct] != movement[acct]:
            findings.append(f"ACCOUNT_DRIFT {acct}: entries move {movement[acct]}, source {expected[acct]}")
    for acct, bal in sorted(transit.items()):
        if bal != ZERO:
            findings.append(f"TRANSIT_OPEN {acct}: nets to {bal}")
    return findings


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="books.audit")
    ap.add_argument("--source", required=True, type=Path)
    ap.add_argument("--entries", required=True, type=Path)
    ap.add_argument("--accounts", required=True, type=Path)
    ap.add_argument("--review", type=Path, help="review list from the preparer (ids only are used)")
    ap.add_argument("--receipt", type=Path, help="where to write the receipt (default: audit.json next to --entries)")
    a = ap.parse_args(argv)
    load = lambda p: json.loads(p.read_text(encoding="utf-8"))
    review_ids = {r["id"] for r in load(a.review)} if a.review else set()
    entries = load(a.entries)
    findings = audit(load(a.source), entries, load(a.accounts), review_ids)
    for f in findings:
        print(f)
    rec = receipt(entries, findings)
    out = a.receipt or a.entries.parent / "audit.json"
    out.write_text(json.dumps(rec, indent=2), encoding="utf-8")
    print(("PASS" if not findings else f"FAIL ({len(findings)} findings)") + f"; receipt {out} (entries {rec['entries_hash']})")
    return 0 if not findings else 1


if __name__ == "__main__":
    sys.exit(main())
