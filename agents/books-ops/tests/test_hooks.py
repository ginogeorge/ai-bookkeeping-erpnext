"""Feeds sample hook JSON to books_gate.py through stdin, like Claude Code does.

Run from the repo root:
    python -m unittest discover -s agents/books-ops/tests -p "test_*.py"

All amounts, ids and names below are invented samples.
"""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parent.parent / "hooks" / "books_gate.py"
ROOT = HOOK.parents[3]
_spec = importlib.util.spec_from_file_location("books_gate", HOOK)
books_gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(books_gate)
entries_hash = books_gate.entries_hash
MARK = "-- owner-approved:2026-01-05"


def run_raw(text):
    p = subprocess.run([sys.executable, "-I", str(HOOK)], input=text,
                       capture_output=True, text=True, timeout=20)
    return p.returncode, p.stdout.strip()


def run(payload):
    return run_raw(json.dumps(payload))


def bash(cmd):
    return {"tool_name": "Bash", "tool_input": {"command": cmd}}


def sql(query):
    return {"tool_name": "mcp__db__write_query", "tool_input": {"query": query}}


class GateCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.entries = self.dir / "entries.json"
        self.entries.write_text("[]", encoding="utf-8")
        self.backup = self.dir / "backup_20260105.json"
        self.backup.write_text("{}", encoding="utf-8")
        self.dryrun = self.dir / "dryrun.json"
        self.dryrun.write_text(json.dumps({"batch_hash": "abc123"}), encoding="utf-8")
        self.approval = self.dir / "approval.json"
        self.write_approval()
        self.receipt = self.dir / "audit.json"
        self.write_receipt()

    def write_receipt(self, **over):
        data = {"result": "PASS", "entries_hash": entries_hash([]), "auditor": "books.audit"}
        data.update(over)
        self.receipt.write_text(json.dumps(data), encoding="utf-8")

    def write_approval(self, **over):
        data = {"batch_hash": "abc123", "backup": str(self.backup),
                "approved_by": "owner", "note": "sample batch"}
        data.update(over)
        self.approval.write_text(json.dumps(data), encoding="utf-8")

    def post_cmd(self, approval=True, extra=""):
        cmd = f'python -m books.poster post --entries "{self.entries}" --ledger ledger.json'
        if approval:
            cmd += f' --approval "{self.approval}"'
        return cmd + extra

    def lock_cmd(self, approval=True):
        cmd = 'python -m books.poster lock --ledger ledger.json --company "Company A" --through 2026-01-31'
        if approval:
            cmd += f' --approval "{self.approval}"'
        return cmd

    def assertDenied(self, payload, fragment=None):
        code, out = run(payload)
        self.assertEqual(code, 0)
        self.assertTrue(out, "expected a deny, got silence")
        data = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(data["hookEventName"], "PreToolUse")
        self.assertEqual(data["permissionDecision"], "deny")
        if fragment:
            self.assertIn(fragment, data["permissionDecisionReason"])

    def assertAllowed(self, payload):
        self.assertEqual(run(payload), (0, ""))


class BankFeed(GateCase):
    def feed(self, tool):
        return {"tool_name": f"mcp__bankfeed__{tool}", "tool_input": {}}

    def test_reads_and_sign_in_pass(self):
        for t in ("transactions__list_transactions", "accounts__check_account_balance", "list_accounts",
                  "insights__get_cash_flow", "authenticate", "complete_authentication"):
            self.assertEqual(run(self.feed(t)), (0, ""), t)

    def test_anything_else_is_denied(self):
        for t in ("transactions__update_transactions", "transactions__manage_automation_rules",
                  "connections__disconnect_institution", "billing__upgrade", "list", "get__delete_all"):
            self.assertDenied(self.feed(t), "read-only")

    def test_powershell_is_gated_too(self):
        self.assertDenied({"tool_name": "PowerShell", "tool_input": {"command": self.post_cmd(approval=False)}})


class PosterGate(GateCase):
    def test_read_calls_are_allowed(self):
        self.assertAllowed({"tool_name": "mcp__erp__get_list", "tool_input": {"doctype": "Account"}})
        self.assertAllowed(bash("ls -la"))
        self.assertAllowed(bash("python -m books.audit --source L.json --entries entries.json --accounts A.json"))

    def test_dry_run_needs_no_approval(self):
        self.assertAllowed(bash("python -m books.poster dry-run --entries entries.json --ledger ledger.json "
                                "--backup-dir backups"))

    def test_post_without_approval_is_denied(self):
        self.assertDenied(bash(self.post_cmd(approval=False)), "approval")

    def test_post_with_missing_backup_is_denied(self):
        self.backup.unlink()
        self.assertDenied(bash(self.post_cmd()), "backup")

    def test_post_with_mismatched_batch_hash_is_denied(self):
        self.write_approval(batch_hash="zzz999")
        self.assertDenied(bash(self.post_cmd()), "batch_hash")

    def test_post_without_dry_run_file_is_denied(self):
        self.dryrun.unlink()
        self.assertDenied(bash(self.post_cmd()), "dry")

    def test_post_with_valid_approval_is_allowed(self):
        self.assertAllowed(bash(self.post_cmd()))

    def test_post_with_explicit_dryrun_flag_is_allowed(self):
        other = self.dir / "elsewhere"
        other.mkdir()
        moved = other / "my_dryrun.json"
        moved.write_text(json.dumps({"batch_hash": "abc123"}), encoding="utf-8")
        self.dryrun.unlink()
        self.assertAllowed(bash(self.post_cmd(extra=f' --dryrun "{moved}"')))

    def test_post_with_approval_missing_approver_is_denied(self):
        self.write_approval(approved_by="")
        self.assertDenied(bash(self.post_cmd()), "approved_by")

    def test_approval_that_is_not_json_is_denied(self):
        self.approval.write_text("yes please", encoding="utf-8")
        self.assertDenied(bash(self.post_cmd()))

    def test_chained_post_is_still_checked(self):
        self.assertDenied(bash("echo start && " + self.post_cmd(approval=False)))

    def test_lock_without_approval_is_denied(self):
        self.assertDenied(bash(self.lock_cmd(approval=False)), "approval")

    def test_lock_with_valid_approval_is_allowed(self):
        self.assertAllowed(bash(self.lock_cmd()))

    def test_lock_with_missing_backup_is_denied(self):
        self.backup.unlink()
        self.assertDenied(bash(self.lock_cmd()), "backup")


class AuditReceiptGate(GateCase):
    def test_post_without_receipt_is_denied(self):
        self.assertDenied(bash(self.post_cmd(extra=f' --audit "{self.dir / "never_audited.json"}"')), "audit receipt")

    def test_post_with_failed_audit_is_denied(self):
        self.write_receipt(result="FAIL")
        self.assertDenied(bash(self.post_cmd()), "PASS")

    def test_post_after_entries_changed_is_denied(self):
        self.entries.write_text(json.dumps([{"cheque_no": "SAMPLE-1", "accounts": []}]), encoding="utf-8")
        self.assertDenied(bash(self.post_cmd()), "different entries")

    def test_post_without_entries_flag_is_denied(self):
        self.assertDenied(bash(f'python -m books.poster post --ledger ledger.json --approval "{self.approval}" --dryrun "{self.dryrun}"'), "--entries")

    def test_post_with_explicit_audit_flag_is_allowed(self):
        other = self.dir / "elsewhere"
        other.mkdir()
        moved = other / "receipt.json"
        moved.write_text(self.receipt.read_text(encoding="utf-8"), encoding="utf-8")
        self.write_receipt(result="FAIL")
        self.assertAllowed(bash(self.post_cmd(extra=f' --audit "{moved}"')))

    def test_hook_fingerprint_matches_the_poster(self):
        sys.path.insert(0, str(ROOT))
        from books import poster
        sample = [{"cheque_no": "B", "x": 1}, {"cheque_no": "A", "y": [1, 2]}]
        self.assertEqual(entries_hash(sample), poster.batch_hash(sample))


class ErpGate(GateCase):
    def test_insert_without_approval_is_denied(self):
        for tool in ("insert", "submit", "cancel"):
            self.assertDenied({"tool_name": f"mcp__erp__{tool}_doc",
                               "tool_input": {"doctype": "Journal Entry", "name": "JE-SAMPLE-1"}})

    def test_insert_with_valid_approval_is_allowed(self):
        self.assertAllowed({"tool_name": "mcp__erp__insert_doc",
                            "tool_input": {"doctype": "Journal Entry", "approval": str(self.approval)}})

    def test_insert_with_approval_naming_missing_backup_is_denied(self):
        self.backup.unlink()
        self.assertDenied({"tool_name": "mcp__erp__submit_doc",
                           "tool_input": {"doctype": "Journal Entry", "approval": str(self.approval)}})


class RuleGate(GateCase):
    APPROVE = "UPDATE payee_rules SET status = 'approved' WHERE id = 7"

    def test_rule_approval_without_marker_is_denied(self):
        self.assertDenied(sql(self.APPROVE), "owner-approved")

    def test_rule_retire_without_marker_is_denied(self):
        self.assertDenied(sql("UPDATE payee_rules SET status='retired' WHERE id=7;"))

    def test_rule_approval_with_end_marker_is_allowed(self):
        self.assertAllowed(sql(self.APPROVE + " " + MARK))
        self.assertAllowed(sql(self.APPROVE + "; " + MARK))

    def test_marker_on_last_line_of_multiline_statement_is_allowed(self):
        self.assertAllowed(sql("UPDATE payee_rules\nSET status = 'approved'\nWHERE id = 7; " + MARK))

    def test_marker_at_start_only_is_denied(self):
        self.assertDenied(sql(MARK + "\n" + self.APPROVE))
        self.assertDenied(sql(MARK + " " + self.APPROVE))

    def test_insert_of_approved_rule_needs_marker(self):
        q = ("INSERT INTO payee_rules (company, match_text, direction, category, status) "
             "VALUES ('Company A', 'SAMPLE UTILITY', 'out', 'Utilities', 'approved')")
        self.assertDenied(sql(q))
        self.assertAllowed(sql(q + " " + MARK))

    def test_insert_of_draft_rule_is_allowed(self):
        self.assertAllowed(sql("INSERT INTO payee_rules (company, match_text, status) "
                               "VALUES ('Company A', 'SAMPLE SHOP', 'draft')"))

    def test_other_tables_are_not_gated(self):
        self.assertAllowed(sql("INSERT INTO changelog (note) VALUES ('posted sample batch')"))

    def test_shell_database_client_is_gated_too(self):
        cmd = 'sqlite3 books.db "UPDATE payee_rules SET status=\'approved\' WHERE id=7"'
        self.assertDenied(bash(cmd))
        self.assertAllowed(bash(cmd[:-1] + " " + MARK + '"'))


class MailAndParsing(GateCase):
    def test_mail_send_is_always_denied(self):
        self.assertDenied({"tool_name": "mcp__mail__send_message",
                           "tool_input": {"to": "someone@example.com", "body": "sample"}}, "e-mail")

    def test_malformed_json_on_a_gated_tool_is_denied(self):
        code, out = run_raw('{"tool_name": "mcp__mail__send_message", "tool_input": {')
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "deny")
        code, out = run_raw('{"tool_name": "Bash", "tool_input": {"command": ')
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_gated_tool_with_unparseable_input_is_denied(self):
        self.assertDenied({"tool_name": "mcp__erp__insert_doc", "tool_input": "not an object"})
        self.assertDenied({"tool_name": "mcp__db__write_query", "tool_input": None})
        self.assertDenied({"tool_name": "Bash", "tool_input": {"command": 42}})

    def test_non_gated_tool_with_garbage_is_allowed(self):
        self.assertAllowed({"tool_name": "Read", "tool_input": "garbage"})
        self.assertAllowed({"tool_name": "mcp__erp__get_list", "tool_input": None})
        self.assertEqual(run_raw("this is not json"), (0, ""))
        self.assertEqual(run_raw(""), (0, ""))


if __name__ == "__main__":
    unittest.main()
