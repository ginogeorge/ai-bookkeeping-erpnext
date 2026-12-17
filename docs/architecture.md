# Architecture

In my setup the bank-feed aggregator is Era Context, the ERP is ERPNext and the agents run in Claude Code. [tools.md](tools.md) lists alternatives.

```
 bank-feed aggregator ──(daily pull, posted lines, masked)──> files (lines.json, balances.json)
        │                                                           │
        └── ERP bank feed: Unreconciled Bank Transactions only      ▼
                                                     bookkeeper: classify + pair + draft
                                                           │            │
                                                     review list    draft entries
                                                     (owner rules)      │
                                              ┌────────────────────────┼───────────────┐
                                              ▼                        ▼               ▼
                                     auditor (cold)           reconciler (to the cent)  controller (policy)
                                              └──────────── PASS / TIED / APPROVE ─────┘
                                                                   ▼
                                                    owner's yes for this batch
                                                                   ▼
                                     poster: backup → dry run → post → read back → lock
                                                                   ▼
                                                            ERPNext ledger
                                                                   ▼
                                                  CFO: Monday block in the morning digest
```

## Pieces

| Piece | Runs where | Writes |
|---|---|---|
| Bank feed pull | a scheduled task on a machine that can reach the aggregator | files only |
| ERP bank feed | a loader on the ERP side | Unreconciled Bank Transactions only, never ledger entries |
| Payee rules | a SQL table (`id, company, match_text, direction, category, account, cost_center, priority, status, note`) | the owner approves rules; agents only suggest |
| Engine, auditor, reconciler | Python, standard library, `Decimal` money | JSON files |
| Poster | the only process with ledger write access | ERPNext Journal Entries and Accounting Periods |
| Agents | Claude Code plugin `agents/books-ops` | per role, see its README |
| Morning digest | one message a day | the CFO contributes a block, never its own message |

## The pull window

Pull from a few days before the end of the last good run, not from the end itself: banks back-date lines, and the poster's idempotency key makes the overlap harmless. If the aggregator returns possible duplicates or an account it has never seen, hold the run and ask; don't guess.

## Why a separate preparer login

In ERPNext, give the daily preparer a user that can create draft Journal Entries but cannot submit them. Then even a preparer bug cannot post. Only the poster's user can submit.

## Period locks

One Accounting Period per company per month, created only after the owner's yes and only for an ended month directly after the last locked one. Some document types (for example bank transactions) may not be covered by the period lock in your ERP version; check, and don't rely on the lock alone.
