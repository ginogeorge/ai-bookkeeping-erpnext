# Month-end close

The close of a month runs in the first five business days of the next month. Print the dates with:

```bash
python -m books.close_calendar 2026 1
```

| Business day | Step | Role | Output |
|---|---|---|---|
| 1 | Final pull of posted lines; cut-off (pending excluded) | data puller | lines.json, balances.json |
| 2 | Classify, pair transfers, review list, draft entries | bookkeeper | rows.json, review.md, entries.json |
| 2 | Owner rules on each review line (becomes a rule or a one-off override) | owner | updated rules |
| 3 | Tie every account to its statement to the cent; transfers and intercompany | reconciler | reconciliation table |
| 4 | Cut-off, accruals, depreciation, prepaid and unearned items, cost-center coding | controller | APPROVE or REJECT |
| 4 | Cold recomputation from the source lines | auditor | audit.txt: PASS or FAIL |
| 5 | P&L by company and cost center, balance sheet, cash flow, variances, close memo, decisions list | CFO | close_memo.md, pl.csv, bs.csv, cashflow.csv |
| 5 | Owner's yes; backup, dry run, post, read back; lock the month per company | owner + poster | locked period |

Any auditor FAIL or controller REJECT stops the close, and nothing is locked. Depreciation methods your accountant has not confirmed are marked PROVISIONAL.

## Year end

The tax liaison role builds a pack per accountant: trial balance, fixed-asset roll-forward, contractor-payment (1099) candidates, partner (K-1) inputs, and a question list with one line per question (the figures, the source, why it matters). It ties ledger figures to the filed return line by line. Drafts only: it never files, sends or states a tax position.

## Opening balances

When you start: cash and debt from the actual year-end statements; everything else from the filed return. Any difference goes to a named Opening Reconciliation account with a note for the accountant, never into an expense or equity line silently.
