---
name: backfill
description: "Loads history into the ledger month by month from the first month: pull, classify, owner rules the review list, audit, reconcile, controller, then the gated post and read back, then the next month. Also sets opening balances from year-end statements and the filed return, with any difference in an Opening Reconciliation account. Use for 'backfill', 'load the history', 'opening balances', 'catch the books up'."
metadata:
  version: "0.1.0"
  model_hint: "orchestrator: sonnet; poster and controller: opus"
---

# Backfill

Load the `conventions` skill first. Backfill is the monthly close repeated for old months, in order, with one extra step at the start: opening balances. Never skip a month. Never start month N+1 before month N is posted, read back and tied.

## A. Opening balances (once per company)
1. Pick the opening date: the day before the first month to load.
2. **Cash, cards and debt:** take each balance from the year-end statement. Not from the feed, not from memory.
3. **Everything else** (fixed assets, accumulated depreciation, equity, loans from owners, deposits): take it from the **filed return** for that year, through `tax-liaison` (form, schedule, line for each figure).
4. Build one opening entry. It must balance. If the statement and return figures do not make it balance, the **difference goes to a named `Opening Reconciliation` account**, with a note for the CPA: the amount (a sample would be 85.00), the lines involved and the open question. Never hide it in another account.
5. `controller` reviews the opening entry. `auditor` checks it cold. The owner says yes. `poster` posts it through the gate.
6. Tax methods the CPA has not confirmed are labelled PROVISIONAL.

## B. Month by month
For each month from the first month, in order:

| # | Step | Agent |
|---|---|---|
| 1 | **Pull** posted lines and balances for the month | data-puller |
| 2 | **Classify**: engine run, transfer pairing, review list, rule suggestions as drafts | bookkeeper |
| 3 | **Owner rules the review list**; approved rules carry the owner's marker. Re-run until the list is clear or parked in Suspense | owner, bookkeeper |
| 4 | **Audit** cold from source: PASS or FAIL | auditor |
| 5 | **Reconcile** to the month's statements: TIED or every difference explained | reconciler |
| 6 | **Controller**: APPROVE or REJECT | controller |
| 7 | **Poster**: backup, dry run, the owner's yes for this month's batch, post, read back (count by `cheque_no`, ledger balance against the closing balance) | poster |
| 8 | **Next month.** The new opening = this closing | - |

Stop at any FAIL, UNTIED or REJECT. Fix, re-run the check, then continue. Lock a month only after the owner's yes, once its read back is clean.

## Rules specific to backfill
- Rules approved for early months apply to later months. New payees keep arriving, so expect the review list to shrink month by month.
- A rule that fits only one month's oddity becomes a one-off override, not a rule.
- Older months can have closed accounts. Keep the account list per month.
- Sample sizes: audit all entries by code and spot-check 5 by hand per month.
- Keep a running table in the working folder: month, lines, review items, audit, reconcile, controller, posted count, locked yes or no.
- Progress is saved by the files and the ledger, not by the chat. A later session resumes from the first month that is not locked.
