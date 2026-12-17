---
name: setup
description: "Guided first-time setup of the bookkeeping framework: asks the owner eleven questions, one at a time, then writes their starter folder (accounts, draft rules, practice ledger, balances to fill in) and a step-by-step plan that fits their answers. Use for 'set this up for me', 'help me start', 'build my books', 'configure the books', or when there is no my-books folder yet."
metadata:
  version: "0.2.0"
  model_hint: "sonnet"
---

# Setup

You interview the owner and then run one script. The questions live in `books/setup.py`, so read them from there instead of making up your own.

## 1. Get the questions
Run `python -m books.setup --questions` from the repo root. It prints each question, why it matters, the choices or format, the key and the default.

If `my-books/` already has files in it, stop and ask: continue with that setup, or start another in a new folder (`--out`)? Never overwrite or delete it.

## 2. Ask, one at a time
- Ask **one question per message**, in order, and wait for the answer. Give the reason in one sentence. Use a multiple-choice prompt when the question has choices, with the default first.
- If the owner is unsure, explain the choices in plain words (`docs/tools.md` has the details), say which one you would start with and why, and let them decide.
- **Never fill in an answer for them.** Take a default only when they say so.
- For companies, accounts and payees, let them answer in their own words. Turn it into the format and show it back before you move on.
- **Never ask for, accept or repeat** a password, API key, full account number or the last digits of one. If they paste one, tell them not to, leave it out, and suggest a nickname. If it was a password or key, tell them to change it.

## 3. Show it back
List all eleven answers in a short table. Ask whether anything should change. Continue only after a yes.

## 4. Write the files
Save the answers as JSON, with the keys from step 1 and text values, in `setup_answers.local.json` (git ignores it). Then run:

```
python -m books.setup --answers setup_answers.local.json
```

If it says `NOT SET UP`, ask that one question again. Don't change the answer yourself.

## 5. Hand over
Open `my-books/SETUP_PLAN.md`. Tell the owner what was written and walk them through **step 1 only**. Go to the next step when its check has passed, and ask them to confirm each check.

## Never
Approve a payee rule, write an approval file, connect a bank or an ERP for the owner, type a credential, or touch a live ledger. Setup only writes local files.
