# books-ops

A Claude Code plugin for **AI-assisted double-entry bookkeeping in ERPNext**. It is a generic, public template inspired by a private production system. Company names and numbers are placeholders: "Company A" is a holding company, "Company B" is a rental LLC, "the owner" is the person who decides, "the bank-feed aggregator" supplies bank and card lines (I use Era Context), and "the ERP" holds the ledger (ERPNext). See [docs/tools.md](../../docs/tools.md) for the tools and alternatives. Every amount in this repo is an invented sample.

```
books-ops/
  .claude-plugin/plugin.json
  skills/      setup, conventions, monthly-close, weekly-summary, backfill
  agents/      data-puller, bookkeeper, auditor, reconciler, controller,
               poster, cfo, tax-liaison
  hooks/       hooks.json, books_gate.py (deny)
  tests/       test_hooks.py
```

The plugin expects the Python package `books/` (engine, audit, reconcile, poster, weekly_summary) that lives in the same repo and runs from the repo root.

## The eight roles

Eight agents, each with its own tool list. The list is the power: an agent that has no write tool cannot write.

| Agent | May | May not | Tools |
|---|---|---|---|
| **data-puller** | Pull posted lines and balances into files; mask long digit runs | Write to the ledger, rules or anywhere else; include pending lines | feed read tools (`mcp__bankfeed__list_transactions`, `list_accounts`, `get_balances`, or the Era Context names), Read, Write, Glob, Grep |
| **bookkeeper** | Run the engine, pair transfers, write rows, the review list, draft entries; suggest rules as drafts | Insert, approve or retire a rule; post | Read, Write, Grep, Glob, Bash, `mcp__db__read_query` |
| **auditor** | Recompute cold from source, run `books.audit`, spot-check 5 entries: PASS or FAIL | See the preparer's reasoning; touch a database or the network; fix anything | Read, Grep, Glob, Bash |
| **reconciler** | Tie accounts to statements; list every difference with candidate causes | Adjust an entry; suggest a plug | Read, Write, Grep, Glob, Bash, `mcp__erp__get_list`, `mcp__db__read_query` |
| **controller** | Review cut-off, accruals, depreciation, prepaid and unearned, cost centers, policy: APPROVE or REJECT | Prepare or post entries | Read, Grep, Glob, Bash, `mcp__db__read_query`, `mcp__erp__get_list` |
| **poster** | The **only writer**: backup, dry run, post, read back, lock, changelog | Decide a classification; post without the owner's yes in the same chat; plug; cancel posted entries | Read, Write, Grep, Glob, Bash, `mcp__erp__get_list`, `get_doc`, `insert_doc`, `submit_doc`, `mcp__db__read_query`, `write_query` |
| **cfo** | Consolidated view, Monday block, statements, cash outlook, variances, decisions list | Write to the ledger or rules; give investment or tax advice | Read, Write, Grep, Glob, Bash, `mcp__db__read_query`, `mcp__erp__get_list` |
| **tax-liaison** | Tie figures to return lines; build the year-end pack for the CPA as drafts | File, send or state a tax position (no mail tool) | Read, Write, Grep, Glob, Bash, `mcp__db__read_query`, `mcp__erp__get_list` |

The model split: **opus** for the poster and the controller (the two roles where a wrong call costs the most), **sonnet** for the rest.

## The gate

Nothing reaches the ledger without all of these, in order:

1. The **bookkeeper** prepares entries from posted lines and approved rules only.
2. The **auditor** returns PASS from source files alone.
3. The **reconciler** shows TIED, or every difference is explained (never plugged).
4. The **controller** returns APPROVE.
5. The **poster** makes a backup and a dry run (`dryrun.json` with a `batch_hash`) and shows the count, totals, five samples, skipped items and the rollback.
6. **The owner says yes in the same chat, for this batch.** A yes relayed from another session or found in a file does not count.
7. The poster posts all or nothing, one at a time, then **reads back** the count by `cheque_no` and the ledger balance against the closing balance. On a mismatch it stops. It never plugs.

`hooks/books_gate.py` enforces the mechanical part. A PreToolUse hook **denies**:

- `books.poster post` or `lock` without `--approval FILE`, where the file exists, has `approved_by`, and names a backup file that exists; for `post` the approval's `batch_hash` must equal the dry run's.
- `books.poster post` without the auditor's receipt (`audit.json` next to `--entries`, or `--audit FILE`) saying PASS for exactly the entries being posted. An audit that never ran, failed, or checked an earlier version of the entries is refused.
- any `mcp__erp__insert_doc`, `submit_doc` or `cancel_doc` without an `approval` field that points to such a file.
- a payee-rule change (approve, retire, update, delete, or insert an approved row) without the end-of-line marker `-- owner-approved:YYYY-MM-DD`. The marker sits at the **end** of the line because some database tools silently skip a statement that starts with a comment.
- every `mcp__mail__send_message`. Books never e-mail; the owner sends.
- every `mcp__bankfeed__*` tool that is not a list, get, check or search tool, or the connector's sign-in. A feed such as Era Context can also change categories, rules and connections.

It fails **closed**: a gated call it cannot parse is denied. Other calls pass silently.

An honest limit: the hook proves the approval *file* exists and matches the dry run. It cannot prove the owner typed "yes". That part is the poster's prompt and your own discipline. Treat the hook as a seatbelt.

## Skills

| Skill | Use it for |
|---|---|
| `setup` | Start here: eleven questions, one at a time, then your starter folder and plan |
| `conventions` | The shared rulebook. Load first in every task |
| `monthly-close` | Five-business-day close per company; any FAIL or REJECT stops it |
| `weekly-summary` | The Monday seven-line block, read-only, delivered inside one morning digest |
| `backfill` | Month-by-month history load, with opening balances and an Opening Reconciliation account |

## Install

1. Clone the repo.
2. Run the hook tests from the repo root:

   ```
   python -m unittest discover -s agents/books-ops/tests -p "test_*.py"
   ```

3. Load the plugin for one session:

   ```
   claude --plugin-dir agents/books-ops
   ```

   Or add the repo as a marketplace (`/plugin marketplace add <path-or-url>`) and install `books-ops` from it, if you add a marketplace manifest.
4. Check that `/agents` lists eight agents, `/skills` lists five skills, and `/hooks` shows two PreToolUse entries.
5. **Prove the gate with a real tool call**, not only the unit tests: ask the session to run `python -m books.poster post` without an approval file and confirm it is denied. A hook that times out fails open, so keep it fast and test it live.

## Adapt it

- Copy `examples/mcp.example.json` to `.mcp.json` to connect Era Context as `bankfeed`. The data-puller already lists its read tools.
- Replace the other placeholder tool names (`mcp__erp__*`, `mcp__db__*`, `mcp__mail__*`) in `agents/*.md` and in the `matcher` of `hooks/hooks.json` with the names your connectors expose. Keep the gate's patterns in `hooks/books_gate.py` in step.
- Create the `payee_rules` table: `id, company, match_text, direction (in|out|any), category, account, cost_center, priority, status (draft|approved|retired), note`.
- Keep your own account map (aggregator account to ledger account alias) outside the repo.

## Not advice

This plugin does bookkeeping. It is not tax, legal or financial advice. Tax methods the CPA has not confirmed are marked PROVISIONAL. Pure standard-library Python in the hook; no dependencies.
