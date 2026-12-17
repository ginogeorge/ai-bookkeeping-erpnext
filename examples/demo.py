"""Run one sample month end to end, in a temporary folder, with the invented sample data.

    python examples/demo.py

Steps: classify -> draft entries + review list -> independent audit ->
reconcile -> backup + dry run -> (you, as the owner, approve) -> post ->
read back -> run the same post again (nothing posts twice) -> lock the month
-> close calendar -> Monday summary block.

In real use the approval file is written only after the owner says yes in
the chat that is doing the posting. The demo writes it for you.
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from books import audit, close_calendar, engine, poster, reconcile, weekly_summary  # noqa: E402

SAMPLE = ROOT / "sample_data"


def say(title: str) -> None:
    print(f"\n== {title} ==")


def main() -> int:
    work = Path(tempfile.mkdtemp(prefix="books-demo-"))
    load = lambda p: json.loads(Path(p).read_text(encoding="utf-8"))
    lines, accounts = load(SAMPLE / "bank_lines.json"), load(SAMPLE / "accounts.json")
    rules = engine.load_rules(SAMPLE / "payee_rules.csv")
    shutil.copy(SAMPLE / "ledger_empty.json", work / "ledger.json")
    ledger = poster.LocalLedger(work / "ledger.json")

    say("1. Classify by payee rules and pair transfers")
    rows = engine.classify(lines, rules, accounts)
    print(f"{len(lines)} lines in, {len(rows)} posted lines classified (pending lines are not booked)")

    say("2. Draft entries and the review list")
    entries, review = engine.prepare_entries(rows, accounts)
    print(f"{len(entries)} draft entries")
    for r in review:
        print(f"  REVIEW {r['id']} {r['date']} {r['amount']:>9} {r['desc']}: {', '.join(r['reasons'])}")

    say("3. Independent audit (does not import the engine)")
    findings = audit.audit(lines, entries, accounts, {r["id"] for r in review})
    print("PASS" if not findings else "FAIL\n  " + "\n  ".join(findings))
    if findings:
        return 1
    (work / "audit.json").write_text(json.dumps(audit.receipt(entries, findings)), encoding="utf-8")
    print("  receipt audit.json: the poster checks it before it posts")

    say("4. Reconcile each account to the cent")
    for r in reconcile.reconcile(entries, load(SAMPLE / "balances_jan.json")):
        print(f"  {r['status']:5} {r['account']:16} difference {r.get('difference', '-')}")
    print("  The DIFF is exactly the lines still in review: the month cannot close until the owner rules on them.")

    say("5. Backup and dry run")
    backup = ledger.backup(work / "backups")
    report = poster.dry_run(entries, ledger)
    print(f"  backup {backup.name}; batch {report['batch_hash']}: {report['to_post']} to post, "
          f"debits {report['total_debit']} = credits {report['total_credit']}, problems {len(report['problems'])}")

    say("6. Post without an audit receipt, then without approval (both refused)")
    try:
        poster.post(entries, ledger, work / "approval.json", work / "not_audited.json")
    except poster.GateError as exc:
        print(f"  REFUSED: {exc}")
    try:
        poster.post(entries, ledger, work / "approval.json", work / "audit.json")
    except poster.GateError as exc:
        print(f"  REFUSED: {exc}")

    say("7. Owner says yes; post and read back")
    (work / "approval.json").write_text(json.dumps(
        {"batch_hash": report["batch_hash"], "backup": str(backup), "approved_by": "owner",
         "note": "demo: the owner approved this exact batch"}), encoding="utf-8")
    res = poster.post(entries, ledger, work / "approval.json", work / "audit.json")
    print(f"  posted {res['posted']}, skipped {res['skipped']}, read back ok: {res['readback']['ok']}")

    say("8. Run the same post again (idempotent by bank transaction id)")
    report2 = poster.dry_run(entries, ledger)
    print(f"  to post {report2['to_post']}, already posted {len(report2['skipped'])}")

    say("9. Lock January for Company B (one ended month, owner's yes)")
    poster.lock_month(ledger, "Company B", "2026-01-31", work / "approval.json", today=date(2026, 2, 6))
    print(f"  locks: {ledger.read()['locks']}")

    say("10. Close calendar for January (runs in February)")
    for d, step, role in close_calendar.close_schedule(2026, 1):
        print(f"  {d:%a %d %b}  {role:15} {step}")

    say("11. Monday summary block")
    block = weekly_summary.build(lines, accounts, load(SAMPLE / "balances_now.json"),
                                 ledger.read()["entries"], review, date(2026, 1, 25))
    print("  " + "\n  ".join(block))
    print(f"\nAll files are in {work}. Every number here is sample data.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
