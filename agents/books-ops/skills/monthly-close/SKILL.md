---
name: monthly-close
description: "Runs the month-end close for each company on a five-business-day calendar: final pull and classification, tie-out, controller review with cold audit, financial statements and close memo, then the owner's yes and the month lock. Any FAIL or REJECT stops the close. Use for 'close the month', 'month-end', 'lock January', 'run the close'."
metadata:
  version: "0.1.0"
  model_hint: "orchestrator: sonnet; controller and poster: opus"
---

# Monthly close

Load the `conventions` skill first. Run once per company, then once more for the consolidated view. BD means business day after month end. Every step names the agent that does it.

## Calendar

| Day | Step | Agent | Output |
|---|---|---|---|
| BD1-2 | **Final pull.** Posted lines up to the last day of the month, plus balances on the last day. Apply the cut-off: a line belongs to the month of its posted date. | data-puller | `lines.json`, `balances.json` |
| BD1-2 | **Classify.** Run the engine. Pair transfers. Build the review list. Suggest rules for repeating payees, as drafts. | bookkeeper | `rows.json`, `review.md`, draft `entries.json` |
| BD2 | **Owner rules the review list.** Each ruling becomes an approved rule (owner's marker) or a one-off override. Re-run the engine until the review list is empty or knowingly parked in Suspense. | owner, bookkeeper | updated `rows.json` |
| BD3 | **Tie every account** to its statement. Pair transfers and intercompany legs across companies. List every difference with candidate causes. | reconciler | `reconcile.txt` |
| BD4 | **Accruals, depreciation, prepaid and unearned items, cost-center coding, policy.** Returns APPROVE or REJECT with exact reasons. | controller | `controller.md` |
| BD4 | **Cold recomputation from source.** Returns PASS or FAIL. | auditor | `audit.txt` |
| BD5 | **Statements.** P&L by company and cost center, balance sheet, cash flow, variances against the prior month, close memo, decisions list for the owner. | cfo | `pl.csv`, `bs.csv`, `cashflow.csv`, `close_memo.md` |
| BD5 | **Owner's yes in this chat.** Then the poster posts the remaining entries and locks the month, per company. | owner, poster | lock confirmation |

## Stop rules
- **Any auditor FAIL or controller REJECT stops the close.** Nothing posts and nothing locks until the finding is fixed and the check passes again.
- A reconciliation that is UNTIED stops the lock for that company. Explain every difference. Never plug.
- A review list that still has items does not stop the close if the owner parks them in Suspense, but the close memo lists them first.
- Lock only an ended month, one company at a time, only after the owner's yes for that company.

## Outputs per company
`close_memo.md` (answer first: tied or not, what needs the owner, what changed), `pl.csv`, `bs.csv`, `cashflow.csv`, `review.md`, `audit.txt`. The memo ends with the decisions list: one line each, with the figure, the source and why it matters. Tax items are labelled PROVISIONAL until the CPA confirms.

## Steps in detail
1. **Plan.** State the company, the month, the first and last day, and the accounts in scope. Check the previous month is locked.
2. **Pull and classify.** Ask data-puller, then bookkeeper. Read `rows.json` back yourself: count rows, count review items, check no pending line is present.
3. **Rulings.** Present the review list as a table (date, payee, amount, suggested rule). Wait for the owner. Record each ruling as a rule row (draft by the bookkeeper, approved by the owner with the end-of-line marker) or an override file.
4. **Tie out.** Ask reconciler. UNTIED -> stop and report causes.
5. **Review and audit.** Ask controller and auditor separately, with no shared notes. Give the auditor only the source files, the entries and the accounts list.
6. **Statements.** Ask cfo. Recompute totals in code. Check that the balance sheet balances and that cash flow ties to the change in cash.
7. **Post and lock.** Ask poster for the backup and dry run. Show the owner the count, totals, five sample entries, the skipped list and the rollback. Only on the owner's yes in this chat does the poster post, read back and lock.
8. **Log.** Changelog row, run-log row, memory note. Next month's opening = this month's closing.

## Not advice
Reports are bookkeeping records, not tax, legal or financial advice.
