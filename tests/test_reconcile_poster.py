import json
import shutil
import tempfile
import unittest
from datetime import date
from pathlib import Path

from helpers import SAMPLE, load, sample

from books import audit, engine, poster, reconcile


def month_entries():
    lines, rules, accounts = sample()
    entries, review = engine.prepare_entries(engine.classify(lines, rules, accounts), accounts)
    return entries, review


class Reconcile(unittest.TestCase):
    def setUp(self):
        self.entries, _ = month_entries()
        self.rows = {r["account"]: r for r in reconcile.reconcile(self.entries, load("balances_jan.json"))}

    def test_clean_accounts_tie_to_the_cent(self):
        for acct in ("Savings - A", "Credit Card - A", "Checking - B"):
            self.assertEqual(self.rows[acct]["status"], "TIED", acct)

    def test_review_lines_show_as_difference(self):
        self.assertEqual(self.rows["Checking - A"]["status"], "DIFF")
        self.assertEqual(self.rows["Checking - A"]["difference"], "-390.00")
        self.assertTrue(self.rows["Checking - A"]["likely_causes"])

    def test_aggregator_balance_minus_pending(self):
        self.assertEqual(self.rows["Checking - B"]["closing_source"], "aggregator")
        self.assertEqual(self.rows["Checking - B"]["closing"], "4600.00")

    def test_no_closing_is_untied(self):
        rows = reconcile.reconcile(self.entries, [{"ledger_account": "Savings - A", "opening": "0"}])
        self.assertEqual(rows[0]["status"], "UNTIED")

    def test_duplicate_suggested_when_diff_equals_an_entry(self):
        card = next(e for e in self.entries if e["cheque_no"] == "txn-a05")
        rows = {r["account"]: r for r in reconcile.reconcile(self.entries + [card], load("balances_jan.json"))}
        self.assertEqual(rows["Credit Card - A"]["difference"], "120.00")
        self.assertTrue(any("duplicate" in c for c in rows["Credit Card - A"]["likely_causes"]))

    def test_wrong_sign_suggested(self):
        flipped = json.loads(json.dumps(self.entries))
        e = next(x for x in flipped if x["cheque_no"] == "txn-a05")
        for a in e["accounts"]:
            a["debit"], a["credit"] = a["credit"], a["debit"]
        rows = {r["account"]: r for r in reconcile.reconcile(flipped, load("balances_jan.json"))}
        self.assertTrue(any("wrong sign" in c for c in rows["Credit Card - A"]["likely_causes"]))

    def test_reconcile_never_creates_entries(self):
        before = json.dumps(self.entries, sort_keys=True)
        reconcile.reconcile(self.entries, load("balances_jan.json"))
        self.assertEqual(before, json.dumps(self.entries, sort_keys=True))


class Gate(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        shutil.copy(SAMPLE / "ledger_empty.json", self.dir / "ledger.json")
        self.ledger = poster.LocalLedger(self.dir / "ledger.json")
        self.entries, _ = month_entries()
        self.receipt = self.dir / "audit.json"
        self.write_receipt(self.entries)

    def write_receipt(self, entries, findings=()):
        self.receipt.write_text(json.dumps(audit.receipt(entries, list(findings))), encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def approve(self, batch_hash, backup, who="owner"):
        p = self.dir / "approval.json"
        p.write_text(json.dumps({"batch_hash": batch_hash, "backup": str(backup), "approved_by": who}), encoding="utf-8")
        return p

    def ready(self):
        backup = self.ledger.backup(self.dir / "backups")
        rep = poster.dry_run(self.entries, self.ledger)
        return backup, rep

    def test_dry_run_writes_nothing(self):
        before = (self.dir / "ledger.json").read_text(encoding="utf-8")
        _, rep = self.ready()
        self.assertEqual(rep["to_post"], 11)
        self.assertEqual(rep["total_debit"], rep["total_credit"])
        self.assertEqual(before, (self.dir / "ledger.json").read_text(encoding="utf-8"))

    def test_no_approval_refused(self):
        self.ready()
        with self.assertRaises(poster.GateError):
            poster.post(self.entries, self.ledger, self.dir / "missing.json", self.receipt)

    def test_approval_without_backup_refused(self):
        _, rep = self.ready()
        with self.assertRaises(poster.GateError):
            poster.post(self.entries, self.ledger, self.approve(rep["batch_hash"], self.dir / "nope.json"), self.receipt)

    def test_approval_for_other_batch_refused(self):
        backup, _ = self.ready()
        with self.assertRaises(poster.GateError):
            poster.post(self.entries, self.ledger, self.approve("not-this-batch", backup), self.receipt)

    def test_only_owner_approves(self):
        backup, rep = self.ready()
        with self.assertRaises(poster.GateError):
            poster.post(self.entries, self.ledger, self.approve(rep["batch_hash"], backup, who="assistant"), self.receipt)

    def test_no_audit_receipt_refused(self):
        backup, rep = self.ready()
        with self.assertRaisesRegex(poster.GateError, "no audit receipt"):
            poster.post(self.entries, self.ledger, self.approve(rep["batch_hash"], backup), self.dir / "never_audited.json")
        self.assertEqual(self.ledger.read()["entries"], [])

    def test_failed_audit_refused(self):
        backup, rep = self.ready()
        self.write_receipt(self.entries, ["UNBALANCED sample"])
        with self.assertRaisesRegex(poster.GateError, "did not pass"):
            poster.post(self.entries, self.ledger, self.approve(rep["batch_hash"], backup), self.receipt)

    def test_audit_of_other_entries_refused(self):
        backup, rep = self.ready()
        self.write_receipt(self.entries[:-1])  # audited before the last entry was added
        with self.assertRaisesRegex(poster.GateError, "different entries"):
            poster.post(self.entries, self.ledger, self.approve(rep["batch_hash"], backup), self.receipt)

    def test_caller_naming_no_receipt_refused(self):
        backup, rep = self.ready()
        with self.assertRaisesRegex(poster.GateError, "no audit receipt"):
            poster.post(self.entries, self.ledger, self.approve(rep["batch_hash"], backup))

    def test_audit_and_poster_fingerprints_agree(self):
        self.assertEqual(audit.entries_hash(self.entries), poster.batch_hash(self.entries))

    def test_audit_cli_writes_receipt_and_fail_replaces_pass(self):
        src, ent, acc, rev = (self.dir / n for n in ("lines.json", "entries.json", "accounts.json", "review.json"))
        _, review = month_entries()
        lines, _, accounts = sample()
        src.write_text(json.dumps(lines))
        ent.write_text(json.dumps(self.entries))
        acc.write_text(json.dumps(accounts))
        rev.write_text(json.dumps(review))
        args = ["--source", str(src), "--entries", str(ent), "--accounts", str(acc), "--review", str(rev)]
        self.assertEqual(audit.main(args), 0)
        rec = json.loads(self.receipt.read_text())
        self.assertEqual((rec["result"], rec["entries_hash"]), ("PASS", poster.batch_hash(self.entries)))
        broken = json.loads(json.dumps(self.entries))
        broken[0]["accounts"][0]["debit"] = "1.00"
        ent.write_text(json.dumps(broken))
        self.assertEqual(audit.main(args), 1)
        self.assertEqual(json.loads(self.receipt.read_text())["result"], "FAIL")

    def test_post_then_read_back(self):
        backup, rep = self.ready()
        res = poster.post(self.entries, self.ledger, self.approve(rep["batch_hash"], backup), self.receipt)
        self.assertEqual(res["posted"], 11)
        self.assertTrue(res["readback"]["ok"])

    def test_second_run_posts_nothing(self):
        backup, rep = self.ready()
        poster.post(self.entries, self.ledger, self.approve(rep["batch_hash"], backup), self.receipt)
        rep2 = poster.dry_run(self.entries, self.ledger)
        self.assertEqual((rep2["to_post"], len(rep2["skipped"])), (0, 11))
        res = poster.post(self.entries, self.ledger, self.approve(rep2["batch_hash"], backup), self.receipt)
        self.assertEqual(res["posted"], 0)
        self.assertEqual(len(self.ledger.read()["entries"]), 11)

    def test_unbalanced_entry_blocks_whole_batch(self):
        bad = json.loads(json.dumps(self.entries))
        bad[0]["accounts"][0]["debit"] = "1.00"
        backup = self.ledger.backup(self.dir / "backups")
        rep = poster.dry_run(bad, self.ledger)
        self.assertTrue(rep["problems"])
        with self.assertRaises(poster.GateError):
            poster.post(bad, self.ledger, self.approve(rep["batch_hash"], backup), self.receipt)
        self.assertEqual(self.ledger.read()["entries"], [])

    def test_unknown_account_is_a_problem(self):
        bad = json.loads(json.dumps(self.entries))
        bad[0]["accounts"][0]["account"] = "Made Up - A"
        self.assertTrue(poster.dry_run(bad, self.ledger)["problems"])

    def test_backups_are_never_overwritten(self):
        a = self.ledger.backup(self.dir / "backups")
        b = self.ledger.backup(self.dir / "backups")
        self.assertNotEqual(a, b)

    def test_locked_period_refused(self):
        backup, _ = self.ready()
        appr = self.approve("x", backup)
        poster.lock_month(self.ledger, "Company B", "2026-01-31", appr, today=date(2026, 2, 6))
        rep = poster.dry_run(self.entries, self.ledger)
        self.assertTrue(any("locked period" in p for p in rep["problems"]))

    def test_lock_needs_ended_month(self):
        backup, _ = self.ready()
        with self.assertRaises(poster.GateError):
            poster.lock_month(self.ledger, "Company A", "2026-01-31", self.approve("x", backup), today=date(2026, 1, 20))

    def test_lock_must_be_month_end(self):
        backup, _ = self.ready()
        with self.assertRaises(poster.GateError):
            poster.lock_month(self.ledger, "Company A", "2026-01-30", self.approve("x", backup), today=date(2026, 3, 1))

    def test_lock_one_month_at_a_time(self):
        backup, _ = self.ready()
        appr = self.approve("x", backup)
        poster.lock_month(self.ledger, "Company A", "2026-01-31", appr, today=date(2026, 6, 1))
        with self.assertRaises(poster.GateError):
            poster.lock_month(self.ledger, "Company A", "2026-03-31", appr, today=date(2026, 6, 1))
        poster.lock_month(self.ledger, "Company A", "2026-02-28", appr, today=date(2026, 6, 1))
        self.assertEqual(self.ledger.read()["locks"]["Company A"], "2026-02-28")

    def test_lock_needs_approval(self):
        with self.assertRaises(poster.GateError):
            poster.lock_month(self.ledger, "Company A", "2026-01-31", self.dir / "none.json", today=date(2026, 2, 6))

    def test_read_back_detects_missing(self):
        rb = poster.read_back(self.entries[:1], self.ledger)
        self.assertFalse(rb["ok"])
        self.assertEqual(rb["missing"], [self.entries[0]["cheque_no"]])


if __name__ == "__main__":
    unittest.main()
