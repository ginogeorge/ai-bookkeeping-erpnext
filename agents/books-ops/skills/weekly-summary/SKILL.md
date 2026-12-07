---
name: weekly-summary
description: "Builds the Monday money block: seven lines per company group covering bank-reported cash, money in and out, unusual items, unreconciled lines with their age, feed health and how many items need the owner. Read-only. Runs after the daily feed and before the morning digest, and is delivered only inside that single digest. Use for 'weekly finance summary', 'Monday money summary', 'how did the companies do this week'."
metadata:
  version: "0.1.0"
  model_hint: "sonnet"
---

# Weekly summary (Monday, read-only)

Load the `conventions` skill first. This skill writes nothing to the ledger, the rules table or any message channel. It produces one block of text and a linked report file.

## When it runs
Monday, after the daily bank-feed pull and before the morning digest is assembled. The block is handed to the digest. **It sends no message of its own.**

## The seven lines
1. **Header:** the week (Monday to Sunday dates) and the run time.
2. **Cash:** bank-reported cash per company (from balances, not from the ledger), with the date of the balance.
3. **Flow:** money in and money out on bank lines for the week, per company, and the count of ledger postings made in the week.
4. **Unusual items:** large or new payees, duplicates, refunds, anything the cfo flags. Up to three, each with its sample amount and date.
5. **Unreconciled:** lines not yet reconciled, per company, with the age in days of the oldest.
6. **Feed health:** each account's last good pull. A feed that is broken or stale for more than two days is named.
7. **Needs you:** the count of items waiting on the owner (review list, rule approvals, decisions) and the link to the full report.

## Steps
1. **data-puller** pulls the last 7 days of posted lines and the latest balances.
2. **cfo** builds the block and the report, using `python -m books.weekly_summary --lines lines.json --accounts accounts.json --balances-now balances_now.json --ledger ledger.json --review review.json --week-end <Sunday>` for the numbers.
3. **auditor** recomputes the totals cold from the source files. On **PASS**, the block ships as written. On **FAIL**, the first line becomes `UNVERIFIED: auditor FAIL` and the block says which line failed.
4. Hand the block and the report path to the morning digest. Do not send anything else.

## Rules
- Posted lines only. Pending lines never count.
- Cash comes from bank-reported balances. If a balance is missing, say "no balance" for that account. Do not estimate.
- No account numbers or last digits. Use aliases.
- No investment or tax advice.
- A week with no activity still gets the block: "no movement" per company.

## Example (all figures are samples)
```
Books, week of 2026-01-05
Cash: Company A 12,000.00 | Company B 3,400.00 (balances of 2026-01-11)
Flow: A in 4,200.00 out 3,150.00 (31 postings) | B in 1,800.00 out 950.00 (12 postings)
Unusual: new payee "SAMPLE HARDWARE" 120.00 on 2026-01-08
Unreconciled: A 2 lines (oldest 6 days) | B 0
Feed: all accounts pulled 2026-01-12
Needs you: 3 items - see Books_WeeklySummary_2026-01-12.md
```
