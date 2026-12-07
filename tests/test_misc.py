import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

from helpers import ROOT, load, sample

from books import close_calendar, engine, erpnext, weekly_summary

sys.path.insert(0, str(ROOT / "tools"))
import privacy_scan  # noqa: E402


class Calendar(unittest.TestCase):
    def test_january_close_runs_in_february_business_days(self):
        sched = close_calendar.close_schedule(2026, 1)
        self.assertEqual(sched[0][0], date(2026, 2, 2))   # Monday 2 Feb
        self.assertEqual(sched[-1][0], date(2026, 2, 6))  # business day 5

    def test_weekends_skipped(self):
        days = list(close_calendar.business_days(2026, 2))
        self.assertTrue(all(d.weekday() < 5 for d in days))

    def test_holiday_shifts_the_calendar(self):
        sched = close_calendar.close_schedule(2026, 1, {date(2026, 2, 2)})
        self.assertEqual(sched[0][0], date(2026, 2, 3))

    def test_december_close_runs_in_january(self):
        self.assertEqual(close_calendar.close_schedule(2026, 12)[0][0].year, 2027)

    def test_every_step_has_an_owner(self):
        self.assertTrue(all(role for _, _, role in close_calendar.STEPS))


class Summary(unittest.TestCase):
    def setUp(self):
        self.lines, rules, self.accounts = sample()
        _, self.review = engine.prepare_entries(engine.classify(self.lines, rules, self.accounts), self.accounts)

    def block(self, **kw):
        return weekly_summary.build(self.lines, self.accounts, load("balances_now.json"), [], self.review,
                                    date(2026, 1, 25), **kw)

    def test_seven_lines(self):
        self.assertEqual(len(self.block()), 7)

    def test_card_balance_not_counted_as_cash(self):
        self.assertIn("Company A 8,950.00", self.block()[1])

    def test_unusual_item_flagged(self):
        self.assertIn("1,200.00", self.block()[3])

    def test_unverified_banner(self):
        self.assertTrue(self.block(audit_passed=False)[0].startswith("UNVERIFIED"))

    def test_stale_feed(self):
        self.assertIn("STALE", self.block(feed_ok=False)[5])


class ERPNextPayloads(unittest.TestCase):
    def setUp(self):
        lines, rules, accounts = sample()
        entries, _ = engine.prepare_entries(engine.classify(lines, rules, accounts), accounts)
        self.entry = next(e for e in entries if e["cheque_no"] == "txn-a02")

    def test_journal_entry_carries_bank_id(self):
        p = erpnext.journal_entry_payload(self.entry)
        self.assertEqual((p["doctype"], p["cheque_no"]), ("Journal Entry", "txn-a02"))
        self.assertEqual(sum(a["debit_in_account_currency"] for a in p["accounts"]),
                         sum(a["credit_in_account_currency"] for a in p["accounts"]))

    def test_reversal_swaps_sides(self):
        p, r = erpnext.journal_entry_payload(self.entry), erpnext.reversal_payload(self.entry)
        self.assertEqual(r["cheque_no"], "REV-txn-a02")
        self.assertEqual([a["debit_in_account_currency"] for a in r["accounts"]],
                         [a["credit_in_account_currency"] for a in p["accounts"]])

    def test_accounting_period(self):
        p = erpnext.accounting_period_payload("Company A", "2026-01-01", "2026-01-31")
        self.assertEqual(p["doctype"], "Accounting Period")
        self.assertIn("Journal Entry", [d["document_type"] for d in p["closed_documents"]])


class PrivacyScan(unittest.TestCase):
    def scan(self, text, deny=None):
        return {h.kind for h in privacy_scan.scan_text("x", text, deny or [])}

    def test_ip_blocked(self):
        self.assertIn("ipv4", self.scan("server at " + ".".join(["192", "168", "1", "20"])))

    def test_email_blocked_but_example_allowed(self):
        self.assertIn("email", self.scan("mail jane" + "@" + "realdomain.org"))
        self.assertNotIn("email", self.scan("mail owner@example.com"))

    def test_token_blocked(self):
        self.assertIn("api_token", self.scan("api_" + "key = \"" + "x" * 16 + "\""))

    def test_account_tail_blocked(self):
        self.assertIn("account_tail", self.scan("checking ending " + "1" * 4))

    def test_money_is_review_only(self):
        hits = privacy_scan.scan_text("x", "rent $1,000.00", [])
        self.assertEqual({h.level for h in hits}, {"REVIEW"})

    def test_denylist_whole_word(self):
        deny = [privacy_scan.re.compile(r"(?<![A-Za-z0-9])Acme(?![A-Za-z0-9])", privacy_scan.re.I)]
        self.assertIn("denylist", self.scan("paid ACME today", deny))
        self.assertNotIn("denylist", self.scan("paid Acmeville today", deny))

    def test_marker_skips_line(self):
        self.assertEqual(self.scan(".".join("1023") + " privacy-ok"), set())

    def test_repo_is_clean(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(privacy_scan.main(["--quiet", str(ROOT)]), 0)


class Demo(unittest.TestCase):
    def test_demo_runs(self):
        out = subprocess.run([sys.executable, str(ROOT / "examples" / "demo.py")],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("read back ok: True", out.stdout)
        self.assertIn("to post 0, already posted 11", out.stdout)


if __name__ == "__main__":
    unittest.main()
