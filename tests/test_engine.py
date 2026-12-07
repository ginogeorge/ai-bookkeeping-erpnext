import unittest

from helpers import line, rule, sample

from books import engine
from books.engine import InputError


class Validation(unittest.TestCase):
    def setUp(self):
        _, _, self.accounts = sample()

    def test_pending_lines_are_dropped(self):
        out = engine.validate_inputs([line("a", "2026-01-01", "-1.00"),
                                      line("b", "2026-01-02", "-2.00", status="pending")], [], self.accounts)
        self.assertEqual([l["id"] for l in out], ["a"])

    def test_duplicate_id_rejected(self):
        with self.assertRaises(InputError):
            engine.validate_inputs([line("a", "2026-01-01", "1.00"), line("a", "2026-01-02", "2.00")], [], self.accounts)

    def test_unknown_account_rejected(self):
        with self.assertRaises(InputError):
            engine.validate_inputs([line("a", "2026-01-01", "1.00", account="ZZZ")], [], self.accounts)

    def test_three_decimals_rejected(self):
        with self.assertRaises(InputError):
            engine.validate_inputs([line("a", "2026-01-01", "1.005")], [], self.accounts)

    def test_bad_date_rejected(self):
        with self.assertRaises(InputError):
            engine.validate_inputs([line("a", "2026-13-01", "1.00")], [], self.accounts)

    def test_bad_rule_category_rejected(self):
        with self.assertRaises(InputError):
            engine.validate_inputs([], [rule(1, "X", "NOT_A_CATEGORY")], self.accounts)


class Rules(unittest.TestCase):
    def setUp(self):
        _, _, self.accounts = sample()

    def classify(self, lines, rules):
        return {r["id"]: r for r in engine.classify(lines, rules, self.accounts)}

    def test_lower_priority_number_wins(self):
        rows = self.classify([line("a", "2026-01-01", "50.00", desc="ONLINE TRANSFER PAYOUT")],
                             [rule(1, "PAYOUT", "INCOME", "Income - A", priority=10),
                              rule(2, "TRANSFER", "TRANSFER", priority=5)])
        self.assertEqual(rows["a"]["category"], "TRANSFER")

    def test_same_priority_lower_id_wins(self):
        rows = self.classify([line("a", "2026-01-01", "-5.00", desc="FEE SOFTWARE")],
                             [rule(2, "SOFTWARE", "SOFTWARE", "Software - A"), rule(1, "FEE", "BANKFEE", "Bank Fees - A")])
        self.assertEqual(rows["a"]["rule_id"], 1)

    def test_direction_respected(self):
        rows = self.classify([line("a", "2026-01-01", "5.00", desc="REFUND SOFTWARE")],
                             [rule(1, "SOFTWARE", "SOFTWARE", "Software - A", direction="out")])
        self.assertEqual(rows["a"]["review"], ["no rule"])

    def test_retired_rule_never_matches(self):
        rows = self.classify([line("a", "2026-01-01", "-5.00", desc="OLD VENDOR")],
                             [rule(1, "OLD VENDOR", "OTHER_EXPENSE", "Other - A", status="retired")])
        self.assertEqual(rows["a"]["review"], ["no rule"])

    def test_draft_rule_classifies_but_goes_to_review(self):
        rows = self.classify([line("a", "2026-01-01", "-5.00", desc="NEW VENDOR")],
                             [rule(9, "NEW VENDOR", "SUPPLIES", "Supplies - A", status="draft")])
        self.assertEqual(rows["a"]["category"], "SUPPLIES")
        self.assertEqual(rows["a"]["review"], ["draft rule 9"])

    def test_other_company_rule_ignored(self):
        rows = self.classify([line("a", "2026-01-01", "-5.00", desc="REPAIR")],
                             [rule(1, "REPAIR", "REPAIRS", "Repairs - B", company="Company B")])
        self.assertEqual(rows["a"]["review"], ["no rule"])

    def test_match_is_case_insensitive(self):
        rows = self.classify([line("a", "2026-01-01", "-5.00", desc="Sample Software Co")],
                             [rule(1, "software co", "SOFTWARE", "Software - A")])
        self.assertEqual(rows["a"]["rule_id"], 1)

    def test_at_acct_uses_bank_account_cost_center(self):
        rows = self.classify([line("a", "2026-01-01", "-5.00", account="A-CARD", desc="HARDWARE")],
                             [rule(1, "HARDWARE", "REPAIRS", "Repairs - A", cost_center="@acct")])
        self.assertEqual(rows["a"]["cost_center"], "Unit 1 - A")


class Transfers(unittest.TestCase):
    def setUp(self):
        _, _, self.accounts = sample()
        self.rules = [rule(1, "TRANSFER", "TRANSFER", priority=1), rule(2, "TRANSFER", "TRANSFER", company="Company B", priority=1)]

    def pairs(self, lines):
        return {r["id"]: r for r in engine.classify(lines, self.rules, self.accounts)}

    def test_pair_within_window(self):
        r = self.pairs([line("o", "2026-01-01", "-10.00", desc="TRANSFER"),
                        line("i", "2026-01-06", "10.00", account="A-SAV", desc="TRANSFER")])
        self.assertEqual(r["o"]["pair"], "i")

    def test_in_leg_too_late(self):
        r = self.pairs([line("o", "2026-01-01", "-10.00", desc="TRANSFER"),
                        line("i", "2026-01-07", "10.00", account="A-SAV", desc="TRANSFER")])
        self.assertIn("unpaired transfer", r["o"]["review"])

    def test_in_leg_up_to_three_days_before(self):
        r = self.pairs([line("o", "2026-01-10", "-10.00", desc="TRANSFER"),
                        line("i", "2026-01-07", "10.00", account="A-CARD", desc="TRANSFER")])
        self.assertEqual(r["o"]["pair"], "i")

    def test_in_leg_four_days_before_rejected(self):
        r = self.pairs([line("o", "2026-01-10", "-10.00", desc="TRANSFER"),
                        line("i", "2026-01-06", "10.00", account="A-CARD", desc="TRANSFER")])
        self.assertIsNone(r["o"]["pair"])

    def test_amounts_must_be_exactly_opposite(self):
        r = self.pairs([line("o", "2026-01-01", "-10.00", desc="TRANSFER"),
                        line("i", "2026-01-02", "10.01", account="A-SAV", desc="TRANSFER")])
        self.assertIsNone(r["o"]["pair"])

    def test_never_across_companies(self):
        r = self.pairs([line("o", "2026-01-01", "-10.00", desc="TRANSFER"),
                        line("i", "2026-01-02", "10.00", account="B-CHK", desc="TRANSFER")])
        self.assertIsNone(r["o"]["pair"])

    def test_closest_date_wins(self):
        r = self.pairs([line("o", "2026-01-05", "-10.00", desc="TRANSFER"),
                        line("far", "2026-01-09", "10.00", account="A-SAV", desc="TRANSFER"),
                        line("near", "2026-01-06", "10.00", account="A-SAV", desc="TRANSFER")])
        self.assertEqual(r["o"]["pair"], "near")
        self.assertIn("unpaired transfer", r["far"]["review"])

    def test_same_account_needs_return_wording(self):
        r = self.pairs([line("o", "2026-01-01", "-10.00", desc="TRANSFER"),
                        line("i", "2026-01-02", "10.00", desc="TRANSFER")])
        self.assertIsNone(r["o"]["pair"])
        r = self.pairs([line("o", "2026-01-01", "-10.00", desc="TRANSFER"),
                        line("i", "2026-01-02", "10.00", desc="TRANSFER RETURN")])
        self.assertEqual(r["o"]["pair"], "i")

    def test_other_account_beats_same_account_return_on_tie(self):
        r = self.pairs([line("o", "2026-01-01", "-10.00", desc="TRANSFER"),
                        line("ret", "2026-01-02", "10.00", desc="TRANSFER RETURN"),
                        line("sav", "2026-01-02", "10.00", account="A-SAV", desc="TRANSFER")])
        self.assertEqual(r["o"]["pair"], "sav")

    def test_aggregator_link_wins_over_closer_date(self):
        r = self.pairs([line("o", "2026-01-01", "-10.00", desc="TRANSFER", transfer_link="L1"),
                        line("near", "2026-01-01", "10.00", account="A-SAV", desc="TRANSFER"),
                        line("linked", "2026-01-04", "10.00", account="A-CARD", desc="TRANSFER", transfer_link="L1")])
        self.assertEqual(r["o"]["pair"], "linked")


class Entries(unittest.TestCase):
    def setUp(self):
        lines, rules, self.accounts = sample()
        self.rows = engine.classify(lines, rules, self.accounts)
        self.entries, self.review = engine.prepare_entries(self.rows, self.accounts)
        self.by = {e["cheque_no"]: e for e in self.entries}

    def test_counts_on_sample_month(self):
        self.assertEqual(len(self.entries), 11)
        self.assertEqual(sorted(r["id"] for r in self.review), ["txn-a09", "txn-a10", "txn-a11"])

    def test_every_entry_balances(self):
        for e in self.entries:
            dr = sum(float(a["debit"]) for a in e["accounts"])
            cr = sum(float(a["credit"]) for a in e["accounts"])
            self.assertAlmostEqual(dr, cr, places=2)

    def test_transfer_pair_is_one_entry_dated_on_later_leg(self):
        e = self.by["txn-a06+txn-a07"]
        self.assertEqual(e["posting_date"], "2026-01-14")
        self.assertEqual({a["account"] for a in e["accounts"]}, {"Checking - A", "Credit Card - A"})

    def test_same_account_bounce_goes_through_transit(self):
        out_e, back_e = self.by["txn-b03"], self.by["txn-b04"]
        self.assertIn("Transfers in Transit - B", {a["account"] for a in out_e["accounts"]})
        self.assertIn("Transfers in Transit - B", {a["account"] for a in back_e["accounts"]})

    def test_expense_debits_expense_credits_bank(self):
        e = self.by["txn-a02"]
        dr = next(a for a in e["accounts"] if a["debit"] != "0.00")
        self.assertEqual(dr["account"], "Software - A")

    def test_no_account_goes_to_suspense(self):
        rows = [{**self.rows[0], "account": None, "category": "OTHER_EXPENSE", "review": []}]
        entries, _ = engine.prepare_entries(rows, self.accounts)
        self.assertIn("Suspense - A", {a["account"] for a in entries[0]["accounts"]})

    def test_pending_line_not_drafted(self):
        self.assertNotIn("txn-b05", {i for e in self.entries for i in e["cheque_no"].split("+")})


class Idempotency(unittest.TestCase):
    def setUp(self):
        lines, rules, accounts = sample()
        self.entries, _ = engine.prepare_entries(engine.classify(lines, rules, accounts), accounts)

    def test_nothing_posted_yet(self):
        s = engine.skip_posted(self.entries, [])
        self.assertEqual(len(s["to_post"]), 11)

    def test_same_shape_is_skipped(self):
        s = engine.skip_posted(self.entries, self.entries[:3])
        self.assertEqual((len(s["to_post"]), len(s["skipped"]), len(s["conflict"])), (8, 3, 0))

    def test_different_shape_is_conflict(self):
        changed = {**self.entries[0], "posting_date": "2026-01-28"}
        s = engine.skip_posted(self.entries, [changed])
        self.assertEqual(len(s["conflict"]), 1)

    def test_one_leg_already_used_is_conflict(self):
        pair = next(e for e in self.entries if "+" in e["cheque_no"])
        first_leg = pair["cheque_no"].split("+")[0]
        s = engine.skip_posted([pair], [{**pair, "cheque_no": first_leg}])
        self.assertEqual(len(s["conflict"]), 1)

    def test_cancelled_entries_do_not_count(self):
        s = engine.skip_posted(self.entries[:1], [{**self.entries[0], "cancelled": True}])
        self.assertEqual(len(s["to_post"]), 1)


if __name__ == "__main__":
    unittest.main()
