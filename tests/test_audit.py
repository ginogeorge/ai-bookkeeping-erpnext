"""Seeded-error tests: each test breaks one thing and expects the auditor to name it."""
import copy
import unittest
from pathlib import Path

from helpers import ROOT, sample

from books import audit, engine


class Audit(unittest.TestCase):
    def setUp(self):
        self.lines, rules, self.accounts = sample()
        rows = engine.classify(self.lines, rules, self.accounts)
        self.entries, review = engine.prepare_entries(rows, self.accounts)
        self.review_ids = {r["id"] for r in review}

    def run_audit(self, entries):
        return audit.audit(self.lines, entries, self.accounts, self.review_ids)

    def kinds(self, entries):
        return {f.split()[0] for f in self.run_audit(entries)}

    def test_clean_month_passes(self):
        self.assertEqual(self.run_audit(self.entries), [])

    def test_auditor_does_not_import_engine(self):
        src = (ROOT / "books" / "audit.py").read_text(encoding="utf-8")
        self.assertNotIn("import engine", src)
        self.assertNotIn("from books.engine", src)
        self.assertNotIn("from books import engine", src)

    def test_unbalanced(self):
        e = copy.deepcopy(self.entries)
        e[0]["accounts"][0]["debit"] = str(float(e[0]["accounts"][0]["debit"]) + 1)
        self.assertIn("UNBALANCED", self.kinds(e))

    def test_duplicate(self):
        self.assertIn("DUPLICATE", self.kinds(self.entries + [copy.deepcopy(self.entries[0])]))

    def test_uncovered(self):
        self.assertIn("UNCOVERED", self.kinds(self.entries[1:]))

    def test_unknown_source(self):
        e = copy.deepcopy(self.entries)
        e[0]["cheque_no"] = "txn-x99"
        self.assertIn("UNKNOWN_SOURCE", self.kinds(e))

    def test_pending_line_counts_as_unknown(self):
        e = copy.deepcopy(self.entries)
        e[0]["cheque_no"] = "txn-b05"
        self.assertIn("UNKNOWN_SOURCE", self.kinds(e))

    def test_wrong_amount(self):
        e = copy.deepcopy(self.entries)
        target = next(x for x in e if x["cheque_no"] == "txn-a02")
        for a in target["accounts"]:
            for side in ("debit", "credit"):
                if a[side] == "45.00":
                    a[side] = "54.00"
        self.assertIn("WRONG_AMOUNT", self.kinds(e))

    def test_wrong_date(self):
        e = copy.deepcopy(self.entries)
        next(x for x in e if x["cheque_no"] == "txn-a02")["posting_date"] = "2026-01-01"
        self.assertIn("WRONG_DATE", self.kinds(e))

    def test_broken_transfer_to_non_own_account(self):
        e = copy.deepcopy(self.entries)
        pair = next(x for x in e if x["cheque_no"] == "txn-a03+txn-a04")
        pair["accounts"][0]["account"] = "Software - A"
        self.assertIn("BROKEN_TRANSFER", self.kinds(e))

    def test_account_drift(self):
        e = copy.deepcopy(self.entries)
        target = next(x for x in e if x["cheque_no"] == "txn-a08")
        for a in target["accounts"]:
            if a["account"] == "Checking - A":
                a["account"] = "Savings - A"
        self.assertIn("ACCOUNT_DRIFT", self.kinds(e))

    def test_transit_open(self):
        e = [x for x in self.entries if x["cheque_no"] != "txn-b04"]
        review = self.review_ids | {"txn-b04"}
        kinds = {f.split()[0] for f in audit.audit(self.lines, e, self.accounts, review)}
        self.assertIn("TRANSIT_OPEN", kinds)

    def test_cli_exit_codes(self):
        import json, tempfile
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "e.json").write_text(json.dumps(self.entries[1:]), encoding="utf-8")
            (d / "l.json").write_text(json.dumps(self.lines), encoding="utf-8")
            (d / "a.json").write_text(json.dumps(self.accounts), encoding="utf-8")
            args = ["--source", str(d / "l.json"), "--entries", str(d / "e.json"), "--accounts", str(d / "a.json")]
            import contextlib, io
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(audit.main(args), 1)


if __name__ == "__main__":
    unittest.main()
