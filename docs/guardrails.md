# Guardrails

The model doing the bookkeeping is the easy part. These rules are what make the books safe to trust.

| Guardrail | Where it lives |
|---|---|
| Posted lines only; pending lines are never booked | `books/engine.py` `validate_inputs` |
| Only approved rules post; a draft-rule hit goes to review; only the owner approves a rule | `engine.match_rule`, `hooks/books_gate.py` (rule changes need an owner marker) |
| An unpaired transfer leg never posts | `engine.pair_transfers` |
| Preparer and auditor share no code | `books/audit.py` (a test fails if it imports the engine) |
| Every line covered exactly once; amounts, dates and transfers recomputed from source | `books/audit.py` |
| Reconcile to the cent; never plug | `books/reconcile.py` |
| One writer; backup → dry run → owner's yes for this batch → post → read back | `books/poster.py`, `agents/books-ops/agents/poster.md` |
| No post without the auditor's PASS receipt for these exact entries: an audit that never ran, failed, or checked an older version is refused (a seatbelt: a hand-written receipt is not detected) | `books/audit.py` writes `audit.json`; `poster._check_audit`, `hooks/books_gate.py` |
| The approval names the backup and the exact batch hash | `poster._check_approval`, `hooks/books_gate.py` |
| Idempotent by bank transaction id (`cheque_no`) | `engine.skip_posted` |
| Conflicts are never posted | `engine.skip_posted`, `poster.post` |
| All-or-nothing write | `LocalLedger.write_atomic` (in ERPNext: one transaction per batch, roll back on any error, never in parallel) |
| Nothing posts into a locked month; months lock one at a time | `poster.dry_run`, `poster.lock_month` |
| Corrections are reversing entries; posted entries are never edited or deleted | `erpnext.reversal_payload` |
| Books never send e-mail; drafts only, the owner sends | `hooks/books_gate.py` |
| A run marked OK is not proof | `poster.read_back`; the auditor recomputes the Monday summary |

## Standing approvals, carefully

Per-batch approval is the default. Once a process has run cleanly for months you may grant a narrow standing approval, for example: rule-matched, feed-sourced, conflict-free lines, below a per-line amount cap and a per-run line cap, oldest first, posted daily through the full gate (backup, dry run with zero conflicts and zero review lines, independent re-pull and audit, post, read back). Record it as a decision that can be switched off by retiring one row. Anything outside it still waits for the owner.

## Hooks fail open if you let them

A hook that crashes or times out lets the call through. Keep gate hooks fast and standard-library only, fail closed on parse errors for gated tools, and prove every gate with a real tool call in the mode the agent actually runs in, not just with unit tests.
