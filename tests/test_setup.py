import contextlib
import io
import json
import os
import tempfile
import threading
import unittest
from datetime import date
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, unquote, urlparse

from helpers import ROOT

from books import audit, engine, erpnext, import_csv, poster, reconcile, setup
from books.import_csv import CsvError
from books.setup import AnswerError

TODAY = date(2026, 3, 10)
ANSWERS = {
    "companies": "Holding Company:HC, Rental LLC:RL",
    "accounts": "HC/Checking:bank, HC/Card:card, RL/Checking:bank",
    "bank_feed": "csv", "ledger": "erpnext-trial", "agent": "claude-code", "rules_store": "csv",
    "payees": "HC/SOFTWARE CO=SOFTWARE, HC/PAYMENT=TRANSFER, RL/RENT PLATFORM=RENT_INCOME",
    "first_month": "2026-01", "approval": "every-batch", "backup": "no", "accountant": "accountant",
}


def quiet(fn, *args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = fn(*args)
    return code, out.getvalue() + err.getvalue()


class TempCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def write(self, name, text):
        (self.dir / name).write_text(text, encoding="utf-8")
        return str(self.dir / name)


class Answers(unittest.TestCase):
    def bad(self, **over):
        with self.assertRaises(AnswerError) as ctx:
            setup.check_all({**ANSWERS, **over}, TODAY)
        return str(ctx.exception)

    def test_good_answers(self):
        p = setup.check_all(ANSWERS, TODAY)
        self.assertEqual([a["key"] for a in p["accounts"]], ["HC-CHECKING", "HC-CARD", "RL-CHECKING"])
        self.assertEqual({r["status"] for r in p["payees"]}, {"draft"})  # setup never approves a rule
        self.assertEqual([r["direction"] for r in p["payees"]], ["out", "any", "in"])

    def test_every_category_gets_an_account(self):
        self.assertEqual(set(setup.ACCOUNT_FOR) | {"TRANSFER"}, engine.CATEGORIES)

    def test_account_numbers_are_refused(self):
        self.assertIn("account number", self.bad(accounts="HC/Checking 4321:bank, RL/Checking:bank"))  # privacy-ok
        self.assertIn("account number", self.bad(payees="HC/LOAN 12 34 56=LOAN_PAYMENT"))

    def test_bad_answers_name_the_question(self):
        self.assertIn("companies", self.bad(companies="Holding Company"))
        self.assertIn("companies", self.bad(companies="One:HC, Two:HC"))
        self.assertIn("RL", self.bad(accounts="HC/Checking:bank"))
        self.assertIn("ZZ", self.bad(accounts="ZZ/Checking:bank"))
        self.assertIn("isn't a category", self.bad(payees="HC/THING=NOPE"))
        self.assertIn("already ended", self.bad(first_month="2026-03"))
        self.assertIn("YYYY-MM", self.bad(first_month="2026-13"))
        self.assertIn("choose one of", self.bad(bank_feed="magic"))
        self.assertIn("unknown answers", self.bad(password="x"))
        self.assertIn("needs an answer", self.bad(companies=""))
        self.assertIn("must be text", self.bad(companies=["a"]))

    def test_interview_asks_again_and_takes_numbers_and_defaults(self):
        typed = iter(["nope", "Only Co:OC", "OC/Checking:bank", "2", "", "", "", "", "2026-02", "", "", ""])
        said = []
        raw, p = setup.interview(lambda _: next(typed), said.append, TODAY)
        self.assertEqual((p["bank_feed"], p["ledger"], p["agent"]), ("era", "practice", "claude-code"))
        self.assertTrue(any("Not yet" in s for s in said))
        self.assertEqual(setup.check_all(raw, TODAY), p)  # saved answers give the same result


class Plan(unittest.TestCase):
    def text(self, **over):
        return setup.plan(setup.check_all({**ANSWERS, **over}, TODAY), "my-books")

    def test_plan_follows_the_answers(self):
        self.assertIn("books.import_csv", self.text())
        self.assertIn("era", self.text(bank_feed="era").lower())
        self.assertIn("test a restore", self.text())
        self.assertNotIn("test a restore", self.text(backup="yes"))
        self.assertNotIn("Connect ERPNext", self.text(ledger="practice"))
        self.assertNotIn("claude --plugin-dir", self.text(agent="scripts"))
        self.assertIn("Find an accountant", self.text(accountant="not-yet"))
        self.assertIn("routine lines", self.text(approval="routine-later"))

    def test_every_combination_of_choices_makes_a_plan(self):
        for q in setup.QUESTIONS:
            for choice in q["choices"] or []:
                text = self.text(**{q["key"]: choice})
                self.assertEqual(text.count("\n## "), text.count("**Check:**"))

    def test_files_the_plan_names_exist(self):
        for f in ("examples/demo.py", "examples/mcp.example.json", "docs/tools.md", "agents/books-ops/agents",
                  "sample_data/payee_rules.csv", "sample_data/bank_lines.json"):
            self.assertTrue((ROOT / f).exists(), f)


class CsvImport(TempCase):
    ROWS = [{"Date": "01/05/2026", "Amount": "-45.00", "Description": "SOFTWARE CO 123456789"},  # privacy-ok
            {"Date": "2026-01-06", "Amount": "(1,200.50)", "Description": "PAYMENT"},
            {"Date": "2026-01-06", "Amount": "(1,200.50)", "Description": "PAYMENT"}]

    def test_reads_masks_and_keeps_identical_lines(self):
        lines, _ = import_csv.convert(self.ROWS, "HC-CHECKING")
        self.assertEqual(lines[0]["date"], "2026-01-05")
        self.assertEqual(lines[0]["description"], "SOFTWARE CO ######")
        self.assertEqual(lines[1]["amount"], "-1200.50")
        self.assertEqual(len({ln["id"] for ln in lines}), 3)

    def test_same_file_twice_adds_nothing(self):
        lines, _ = import_csv.convert(self.ROWS, "HC-CHECKING")
        merged, added = import_csv.merge([], lines)
        self.assertEqual((added, import_csv.merge(merged, lines)[1]), (3, 0))

    def test_flip_sign_and_status(self):
        rows = [{"Date": "2026-01-05", "Amount": "45.00", "Description": "A", "Status": "Posted"},
                {"Date": "2026-01-05", "Amount": "9.00", "Description": "B", "Status": "Pending"}]
        lines, left_out = import_csv.convert(rows, "K", status_col="Status", flip_sign=True)
        self.assertEqual(([ln["amount"] for ln in lines], left_out), (["-45.00"], 1))

    def test_unsafe_input_is_refused(self):
        row = self.ROWS[0]
        for bad in ({**row, "Amount": "abc"}, {**row, "Amount": "1.005"}, {**row, "Amount": "NaN"},
                    {**row, "Amount": ""}, {**row, "Date": "5 Jan"}):
            with self.assertRaises(CsvError):
                import_csv.convert([bad], "K")
        with self.assertRaises(CsvError):
            import_csv.convert([row], "K", amount_col="Value")
        with self.assertRaises(CsvError):
            import_csv.convert([], "K")

    def test_same_id_with_other_details_is_an_error(self):
        lines, _ = import_csv.convert(self.ROWS, "K")
        with self.assertRaises(CsvError):
            import_csv.merge(lines, [{**lines[0], "amount": "-46.00"}])


class EndToEnd(TempCase):
    """Answer the questions, import a CSV, approve the rules, and get the month tied and posted."""

    def test_from_answers_to_posted(self):
        out = self.dir / "my-books"
        answers = self.write("answers.json", json.dumps(ANSWERS))
        self.assertEqual(quiet(setup.main, ["--answers", answers, "--out", str(out)])[0], 0)
        self.assertIn("Nothing was changed", quiet(setup.main, ["--answers", answers, "--out", str(out)])[1])

        lines = str(out / "lines.json")
        for name, key, body in (
                ("a.csv", "HC-CHECKING", "2026-01-05,-45.00,SOFTWARE CO MONTHLY\n2026-01-10,-200.00,CARD PAYMENT\n"),
                ("b.csv", "HC-CARD", "2026-01-09,200.00,PAYMENT THANK YOU\n"),
                ("c.csv", "RL-CHECKING", "2026-01-12,1500.00,RENT PLATFORM PAYOUT\n")):
            code, said = quiet(import_csv.main, ["--csv", self.write(name, "Date,Amount,Description\n" + body),
                                                 "--account", key, "--out", lines])
            self.assertEqual(code, 0, said)

        def run():
            for fn, args in (
                    (engine.main, ["classify", "--lines", lines, "--rules", f"{out}/payee_rules.csv",
                                   "--accounts", f"{out}/accounts.json", "--out", f"{out}/rows.json"]),
                    (engine.main, ["prepare", "--rows", f"{out}/rows.json", "--accounts", f"{out}/accounts.json",
                                   "--out", f"{out}/entries.json", "--review-out", f"{out}/review.json"]),
                    (audit.main, ["--source", lines, "--entries", f"{out}/entries.json", "--accounts",
                                  f"{out}/accounts.json", "--review", f"{out}/review.json"])):
                code, said = quiet(fn, args)
                self.assertEqual(code, 0, said)
            return json.loads((out / "entries.json").read_text(encoding="utf-8"))

        self.assertEqual(run(), [])  # every rule is a draft, so nothing is prepared
        rules = out / "payee_rules.csv"
        rules.write_text(rules.read_text(encoding="utf-8").replace(",draft", ",approved"), encoding="utf-8")
        self.assertEqual(len(run()), 3)

        tie = ["--entries", f"{out}/entries.json", "--balances", f"{out}/balances.json"]
        self.assertEqual(quiet(reconcile.main, tie)[0], 2)  # balances not filled in yet
        closing = {"Checking - HC": ("1000.00", "755.00"), "Card - HC": ("-200.00", "0.00"),
                   "Checking - RL": ("0.00", "1500.00")}
        (out / "balances.json").write_text(json.dumps(
            [{"ledger_account": k, "opening": o, "statement_closing": c} for k, (o, c) in closing.items()]),
            encoding="utf-8")
        code, said = quiet(reconcile.main, tie)
        self.assertEqual((code, said.count("TIED")), (0, 3), said)

        led = ["--entries", f"{out}/entries.json", "--ledger", f"{out}/ledger.json"]
        self.assertEqual(quiet(poster.main, ["dry-run", *led, "--backup-dir", f"{out}/backups"])[0], 0)
        self.assertEqual(quiet(poster.main, ["post", *led])[0], 2)  # no approval
        dry = json.loads((out / "dryrun.json").read_text(encoding="utf-8"))
        (out / "approval.json").write_text(json.dumps(
            {"batch_hash": dry["batch_hash"], "backup": dry["backup"], "approved_by": "owner"}), encoding="utf-8")
        self.assertEqual(quiet(poster.main, ["post", *led, "--approval", f"{out}/approval.json"])[0], 0)
        self.assertIn(": 0 to post", quiet(poster.main, ["dry-run", *led, "--backup-dir", f"{out}/backups"])[1])


class FakeERPNext(BaseHTTPRequestHandler):
    """Answers the three calls the client makes. A stand-in, not a real ERPNext."""
    records: dict = {}
    journal: list = []
    writes: list = []

    def log_message(self, *args):
        pass

    def reply(self, data, code=200):
        body = json.dumps({"data": data}).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urlparse(self.path)
        doctype = unquote(url.path.rsplit("/", 1)[1])
        filters = json.loads(parse_qs(url.query)["filters"][0])
        wanted = set(filters[0][2])
        if doctype == "Journal Entry":
            return self.reply([j for j in self.journal if j["cheque_no"] in wanted])
        self.reply([{"name": n} for n in self.records[doctype] if n in wanted])

    def do_POST(self):
        doc = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.writes.append(("POST", doc))
        self.journal.append({"name": f"JV-{len(self.journal) + 1}", "cheque_no": doc["cheque_no"], "docstatus": 0})
        self.reply(self.journal[-1])

    def do_PUT(self):
        self.writes.append(("PUT", self.path))
        self.reply({})


class ERPNextDrafts(TempCase):
    def setUp(self):
        super().setUp()
        FakeERPNext.records = {"Company": ["Holding Company"], "Account": ["Checking - HC", "Software - HC"],
                               "Cost Center": ["Main - HC"]}
        FakeERPNext.journal, FakeERPNext.writes = [], []
        server = HTTPServer(("127.0.0.1", 0), FakeERPNext)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        env = mock.patch.dict(os.environ, {"ERP_URL": f"http://127.0.0.1:{server.server_port}",
                                           "ERP_API_KEY": "k", "ERP_API_SECRET": "s"})
        env.start()
        self.addCleanup(env.stop)
        self.file = self.write("entries.json", json.dumps([{
            "company": "Holding Company", "posting_date": "2026-01-05", "cheque_no": f"txn-{n}", "user_remark": "",
            "accounts": [{"account": "Software - HC", "debit": "45.00", "credit": "0.00", "cost_center": "Main - HC"},
                         {"account": "Checking - HC", "debit": "0.00", "credit": "45.00", "cost_center": None}]}
            for n in range(60)]))

    def run_cli(self, *args):
        return quiet(erpnext.main, [*args[:1], "--entries", self.file, *args[1:]])

    def test_check_and_preview_write_nothing(self):
        self.assertEqual(self.run_cli("check")[0], 0)
        code, said = self.run_cli("drafts")
        self.assertIn("60 new", said)
        self.assertEqual((code, FakeERPNext.writes), (0, []))

    def test_missing_account_stops_before_writing(self):
        FakeERPNext.records["Account"] = ["Checking - HC"]
        code, said = self.run_cli("drafts", "--yes")
        self.assertIn("MISSING Account: Software - HC", said)
        self.assertEqual((code, FakeERPNext.writes), (1, []))

    def test_drafts_are_created_once_and_never_submitted(self):
        self.assertEqual(self.run_cli("drafts", "--yes")[0], 0)
        self.assertEqual({m for m, _ in FakeERPNext.writes}, {"POST"})
        self.assertFalse(any("docstatus" in doc for _, doc in FakeERPNext.writes))
        self.assertIn("created 0 drafts", self.run_cli("drafts", "--yes")[1])
        self.assertEqual(len(FakeERPNext.journal), 60)

    def test_no_settings_is_a_clear_message(self):
        with mock.patch.dict(os.environ):
            del os.environ["ERP_URL"]
            code, said = self.run_cli("check")
        self.assertEqual(code, 2)
        self.assertIn("ERP_URL", said)


if __name__ == "__main__":
    unittest.main()
