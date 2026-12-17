---
name: conventions
description: "Shared rulebook for every bookkeeping task in the ERP: posted lines only, payee rules in a SQL table, transfer pairing, one entry per bank line, idempotent posting, an immutable ledger, no plugs, math in code. Load this first whenever a task touches payee rules, a ledger, a bank-feed pull, the monthly close, the Monday summary, opening balances or any books-ops skill or agent. Triggers on 'books', 'bookkeeping', 'close the month', 'post to the ERP', 'payee rule', 'reconcile', 'opening balances'."
metadata:
  version: "0.1.0"
  model_hint: "any - reference, not reasoning"
---

# Books conventions (read first by every skill and agent)

Setting: the owner has two or more companies (for example Company A, a holding company, and Company B, a rental LLC) whose money moves through bank accounts and cards read by a bank-feed aggregator. The ERP holds the double-entry ledger. The model prepares and checks. Code does the math. The owner decides.

## 1. Rules that never bend
1. **Posted lines only.** Pending bank lines are excluded from every pull, entry and report. A pending line is counted only in the "pending" note of the reconciliation.
2. **Payee rules live in one SQL table**, `payee_rules`: `id, company, match_text, direction (in|out|any), category, account, cost_center, priority, status (draft|approved|retired), note`. First match by `(priority, id)` wins. Only `approved` rules can post. A hit on a `draft` rule still goes to the review list.
3. **Only the owner approves a rule.** Each ruling on a review item becomes a rule row or a one-off override, never a silent edit. The agents suggest rules. They never insert an approved rule, approve one or retire one. A hook denies it without the owner's end-of-line marker.
4. **One entry per bank line.** A transfer pair is one entry, dated on the later leg.
5. **No account means Suspense.** A line with no approved rule goes to the Suspense account and to the review list. It is never guessed.
6. **Idempotency.** `cheque_no` = the bank transaction id. For a transfer pair, `cheque_no` = `idOut+idIn`. Posting the same batch twice changes nothing. An id that exists with a different shape is a conflict: stop, never overwrite.
7. **The ledger is immutable.** A correction is a reversing entry plus a new entry. Never edit or delete a posted entry. A locked month stays locked.
8. **Never plug.** A reconciliation difference is reported with its causes, never hidden in an adjustment. Statements win over the ledger.
9. **Opening balance = the prior closing balance.** Never derive an opening balance backwards from today.
10. **Money is `Decimal`.** Never float. Math in code, never in the model's head. Show the formula.
11. **A run marked OK is not proof.** Read rows back from the ledger, open the file, count. A worker's "done" note is not evidence.
12. **Independent audit.** The auditor never sees the preparer's reasoning and never imports the engine.
13. **Provisional tax methods.** A depreciation method or tax treatment the CPA has not confirmed is labelled PROVISIONAL in every output.
14. **Not tax, legal or financial advice.** Outputs say so when they touch tax.
15. **Secrets stay put.** Never print, copy or move credentials. Never show an account number or its last digits: use an alias such as "Operating 1".

## 2. Transfer pairing
Evaluate in this order:
1. **The aggregator's own transfer link wins.** If the feed links two lines as a transfer, pair them.
2. Otherwise pair lines with **exactly opposite amounts, in the same company**, where the in-leg is up to **5 days after** or **3 days before** the out-leg. If several fit, the **closest date** wins. Each line pairs at most once.
3. A transfer that leaves and returns to the **same account** (a bounce) goes through a **Transfers in Transit** account, so it is visible until it clears.
4. An **unpaired leg never posts.** It goes to the review list with its age.
5. A transfer between two companies is intercompany: each company books its own side against its intercompany account. The reconciler matches the two sides.

## 3. Truth sources (in this order)
1. The bank or card statement for the period (the owner provides it).
2. The aggregator's posted lines and balances.
3. The ledger in the ERP.
4. Cached files in the working folder (a cache only).

## 4. Roles
| Agent | Does | Writes to the ledger |
|---|---|---|
| data-puller | pulls posted lines and balances into files | no |
| bookkeeper | classifies, pairs, drafts entries, lists review items | no |
| auditor | cold recomputation from source: PASS or FAIL | no |
| reconciler | ties accounts to statements, lists differences | no |
| controller | cut-off, accruals, depreciation, policy: APPROVE or REJECT | no |
| poster | backup, dry run, the owner's yes, post, read back, lock | **yes, the only one** |
| cfo | consolidated view, Monday block, decisions list | no |
| tax-liaison | return tie-outs and the CPA pack (drafts) | no |

## 5. The gate for any ledger write
Backup, dry run, the owner's explicit yes in the same chat for this batch, post, read back. An approval relayed from another session, quoted from a file or given for a different batch does not count. A hook (`books_gate.py`) denies a post or lock without an approval file that names an existing backup and the dry run's `batch_hash`, and denies a post without the auditor's PASS receipt (`audit.json`) for exactly those entries.

## 6. Hard stops (owner only)
Approving or retiring a rule. Posting or locking. Sending any message to anyone (books never e-mail). Changing credentials. Deleting files or data. Any tax position. Any move of money.

## 7. Files and folders
One folder per company and month: `<Company>_<YYYY-MM>/` holding `lines.json`, `balances.json`, `rows.json`, `review.md`, `entries.json`, `audit.txt`, `audit.json` (the receipt), `dryrun.json`, `backups/`, `approval.json`. Reports are named `Books_[Type]_YYYY-MM-DD`.

## 8. Definition of done
Deliverable verified by re-reading -> auditor PASS -> reconciler TIED (or every difference explained) -> controller APPROVE -> owner's yes -> post -> read back -> changelog row -> durable facts written to project memory.

## 9. Output format
Answer first, short bullets, tables only for comparisons. Flag unverified numbers. Any number in an example or template is a sample.
