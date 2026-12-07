# Sample data (invented)

Every company, description, account and amount here is made up for the demo and the tests.
Two sample companies: **Company A** (a holding company with checking, savings and a credit card)
and **Company B** (a rental LLC with one checking account). One month: January 2026.

| File | What |
|---|---|
| `bank_lines.json` | 17 bank and card lines as a bank-feed aggregator would deliver them (one is still pending) |
| `payee_rules.csv` | the rule table: approved, draft and retired rules, lower priority number wins |
| `accounts.json` | own bank and card accounts mapped to ledger accounts and cost centers |
| `balances_jan.json` | opening (prior closing) and independent closing balances for January |
| `balances_now.json` | today's bank-reported balances for the Monday summary |
| `ledger_empty.json` | an empty local ledger with its chart of accounts |

Balances are debit-minus-credit, so a credit-card balance owed is negative.
The lines are built to show every path: a normal expense, income, a transfer pair,
a card payment that posts before the checking leg, a same-account bounce, a line with
no rule, a draft-rule hit, an unpaired transfer and a pending line that must not be booked.
