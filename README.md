# AI Bookkeeping for ERPNext

[![tests](https://github.com/ginogeorge/ai-bookkeeping-erpnext/actions/workflows/tests.yml/badge.svg)](https://github.com/ginogeorge/ai-bookkeeping-erpnext/actions/workflows/tests.yml) ![license](https://img.shields.io/badge/license-PolyForm%20Noncommercial%201.0.0-blue) ![commercial license](https://img.shields.io/badge/commercial%20license-available-green)

A template for running real double-entry books for several small companies with [ERPNext](https://erpnext.com) and AI agents: a bank feed, payee rules, transfer pairing, separation of duties, an independent audit, reconciliation to the cent, a gated poster that is idempotent by bank transaction id, a month-end close calendar, period locks and a Monday CFO summary. AI prepares; a person approves anything that touches the ledger.

It is the open, generic version of the system I use for my own small companies. The full story, with what worked and what broke, is in the write-up: **[How I Run the Books for Several Small Companies with ERPNext and AI Agents](https://ginojohn.com/ai-bookkeeping-erpnext)**.

> For general information only, not tax, legal, accounting or financial advice. All companies and numbers are made-up examples. See [Use at your own risk](#use-at-your-own-risk).

```mermaid
flowchart LR
    A[Bank feed<br/>posted lines only] --> B[Bookkeeper<br/>payee rules + transfer pairing]
    B --> C[Review list<br/>owner rules on each line]
    B --> D[Draft entries]
    D --> E[Auditor<br/>cold recompute]
    D --> F[Reconciler<br/>tie to the cent]
    E --> G[Controller<br/>approve / reject]
    F --> G
    G --> H{Owner's yes<br/>for this batch}
    H --> I[Poster<br/>backup, dry run, post, read back]
    I --> J[(ERPNext ledger)]
    J --> K[Period lock<br/>one month at a time]
    J --> L[CFO<br/>Monday summary]
```

## Try it in one minute

```bash
python examples/demo.py
```

Runs one invented month for two sample companies: classify 16 posted lines, draft 11 entries, put 3 lines on the review list, audit, reconcile, refuse a post without approval, post with approval, read back, prove a second run posts nothing, lock the month, print the close calendar and the Monday summary. Python 3.11+, standard library only.

## What's in the repo

| Path | What it shows |
|---|---|
| [`books/engine.py`](books/engine.py) | Validate bank lines (pending lines are never booked), classify by payee rules (first match by priority wins; draft rules still go to review), pair transfers between own accounts (aggregator link first, then exact opposite amount in a −3/+5 day window, closest date wins; same-account bounces go through a transit account), draft one journal entry per bank line, and split entries into to-post / already-posted / conflict by `cheque_no` |
| [`books/audit.py`](books/audit.py) | Independent auditor that **does not import the engine**: unbalanced, duplicate, uncovered, unknown source, wrong amount, wrong date, broken transfer, account drift, open transit |
| [`books/reconcile.py`](books/reconcile.py) | Opening (prior closing) + movement = closing, to the cent; statement first, aggregator balance minus pending lines second; lists likely causes, never plugs |
| [`books/poster.py`](books/poster.py) | The only writer: backup, dry run (accounts exist, Dr = Cr, nothing posted twice, no locked period), approval file that must name the backup and the batch hash, all-or-nothing post, read back, one-month-at-a-time lock |
| [`books/erpnext.py`](books/erpnext.py) | Journal Entry, reversal and Accounting Period payloads for ERPNext's REST API; a small client that reads its address and keys from the environment |
| [`books/close_calendar.py`](books/close_calendar.py) | Business-day close calendar (BD1 pull … BD5 lock) with the role that owns each step |
| [`books/weekly_summary.py`](books/weekly_summary.py) | Seven-line Monday block for a morning digest |
| [`agents/books-ops/`](agents/books-ops/) | A Claude Code plugin: eight role agents (data puller, bookkeeper, auditor, reconciler, controller, poster, CFO, tax liaison), four skills and a gate hook that denies ledger writes without an approval tied to a backup |
| [`sample_data/`](sample_data/) | One invented month, built to hit every path |
| [`tools/privacy_scan.py`](tools/privacy_scan.py) | Fails CI on IPs, e-mail addresses, tokens, card-like numbers and account tails; optional private denylist |
| [`docs/`](docs/) | Architecture, guardrails, the month-end close and lessons |

## Run the tests

```bash
python -m unittest discover -s tests -p "test_*.py"                  # engine, audit, reconcile, poster, calendar, summary, scan
python -m unittest discover -s agents/books-ops/tests -p "test_*.py" # the gate hook
python tools/privacy_scan.py .
```

## Design principles

1. **AI prepares, a person approves.** Agents classify, draft, check and summarise. Nothing reaches the ledger without the owner's yes for that exact batch.
2. **Separation of duties.** The preparer can't post, the auditor can't see the preparer's reasoning, the poster can't decide classification, the CFO can only read.
3. **One writer.** Exactly one agent may write to the ledger, and only through backup → dry run → approval → post → read back.
4. **Idempotent by bank id.** Every entry carries the bank transaction id in `cheque_no`. Re-running a batch posts nothing twice; a mismatch is a conflict for a person.
5. **Statements win.** Reconcile to the cent; a difference is investigated, never plugged. Corrections are reversing entries; posted entries are never edited.
6. **Gates fail closed, and a run marked OK is not proof.** Read the ledger back.

More in [docs/guardrails.md](docs/guardrails.md).

## Status

A reference template, not a drop-in product. The local JSON ledger stands in for ERPNext so the whole gate runs and is tested anywhere; `books/erpnext.py` shows the real calls. Swap in your own bank feed, database and ERP client.

## Use at your own risk

- This is sample code for learning and as a starting point. It comes with no warranty of any kind; see [LICENSE](LICENSE).
- It is not accounting, tax, legal or financial advice. All companies, accounts and numbers in it are made-up examples.
- Check your setup with a licensed CPA before you post real entries to a real ledger, and keep your own backups.
- These are my own views, not those of any employer or client.

## About

Built by **Gino John**: program and operations leader who designs AI automation for real businesses. [ginojohn.com](https://ginojohn.com) · [Get in touch](https://ginojohn.com/contact)

## License

Dual licensed:

- **Free** for personal use, study, research, hobby projects and noncommercial organizations, under the [PolyForm Noncommercial License 1.0.0](LICENSE).
- **Commercial use** (inside a business, as a paid or hosted service, in client work, or resold) needs a commercial license from me. See [COMMERCIAL-LICENSE.md](COMMERCIAL-LICENSE.md) or [get in touch](https://ginojohn.com/contact).

Versions up to and including commit `f39bcc5` (2026-12-07) were released under the MIT License, and copies of those versions keep MIT terms.
