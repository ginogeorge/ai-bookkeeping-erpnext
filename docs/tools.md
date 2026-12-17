# The tools, and what to use instead

This is the stack behind the system I run, what each tool does in it, and how to swap it. You don't need all of it to start: Python and a CSV file from your bank are enough for the first month.

| Job | What I use | What it does here | Use instead |
|---|---|---|---|
| Ledger | [ERPNext](https://erpnext.com), self-hosted | Holds the double-entry books: one company per legal entity, with accounts, cost centers and month locks | The practice ledger in this repo; another accounting system with an API, draft entries and user permissions |
| Bank data | [Era Context](https://era.app), connected to Claude | Reads posted bank and card lines and balances. Used read-only | A CSV export from your bank (`books/import_csv.py`), or another bank-feed service |
| Agents | [Claude Code](https://code.claude.com/docs) with the `books-ops` plugin | Runs the eight roles, the skills and the gate hook | Another coding agent (you rebuild the gate there), or just the scripts |
| Connections | MCP (Model Context Protocol) servers | Give Claude controlled access to the bank feed, database and ledger. Each agent gets only the tools its job needs | Files passed between scripts |
| The math | Python 3.11+, standard library only | Classifies, pairs, audits and reconciles with exact decimals. The AI never does arithmetic that ends up in the books | - |
| Rules and records | SQLite, read through an MCP server | Payee rules, decisions, run history and a changelog | A CSV file (the default in this repo), or Postgres |
| Schedule | Scheduled tasks | Start the daily bank pull and the Monday summary | Run them by hand until a few months are clean |
| Delivery | One morning message | The finance summary is a block inside it | A file you open on Mondays |

## Bank data: Era Context

Era Context connects bank accounts and cards to AI tools over MCP. To use it with this repo:

1. Create an Era account and connect your bank there. Live bank connections are part of Era's paid plans. Without one, use a CSV export.
2. Copy [`examples/mcp.example.json`](../examples/mcp.example.json) to `.mcp.json` in the repo folder. It names the connector `bankfeed`, which is the name the agents and the gate look for.
3. Start Claude Code with `claude --plugin-dir agents/books-ops`, type `/mcp` and sign in to Era.
4. Ask the data-puller agent for **one week of one account**, then compare it with your bank's website before you pull a month.

Three things to know:

- **Era can do more than read.** It can change categories, rules and tags. The gate hook in this repo denies every `bankfeed` tool that isn't a list, get, check or search tool, or the sign-in.
- **Check the sign.** In this repo money out is negative. Confirm it on a line you know.
- **Check that it suits a business.** Era's public pages describe personal finance. Read its terms before you connect company accounts.

Era's own guide: [How to connect Claude to your bank account](https://era.app/articles/how-to-connect-claude-to-your-bank-account). Plans and tools change, so trust that page over this one.

## Ledger: ERPNext

- **To try it:** follow the quick start in [frappe_docker](https://github.com/frappe/frappe_docker). It needs Docker. That demo setup is for evaluation only; the same project documents a production install.
- **Two users, two keys.** The preparer's user can create Journal Entries but not submit them. Only the poster's user can submit. Set this with roles in ERPNext and test it: log in as the preparer and try to submit one.
- **API key:** open the user, go to the Settings tab, then API Access, then Generate Keys ([Frappe's guide](https://docs.frappe.io/framework/user/en/guides/integration/rest_api/token_based_authentication)). Keep it in environment variables: `ERP_URL`, `ERP_API_KEY`, `ERP_API_SECRET`.
- **Month locks:** [Accounting Period](https://docs.frappe.io/erpnext/user/manual/en/accounting-period). You choose which document types are closed, so check that yours are on the list.

`books/erpnext.py` can check your site and create **draft** entries. It never submits one. Its tests run against a small stand-in server, so try it on a trial site first. Automatic posting to ERPNext is the one part you wire yourself, behind the same gate.

## Agents: Claude Code

```
claude --plugin-dir agents/books-ops
```

Then type `/books-ops:setup`. It asks the setup questions one at a time and writes your starter folder. `/agents` should list eight agents. Before you trust the gate, ask Claude to run `python -m books.poster post` with no approval file and see it denied.

Anything an agent reads is sent to the AI provider you use. Use account nicknames, leave out account numbers, and read the provider's data terms before you load real bank lines.

## Not affiliated

I'm not affiliated with Era, Frappe (ERPNext) or Anthropic (Claude), and nobody paid for a mention. Names belong to their owners. For general information only, not tax, legal, accounting or financial advice.
