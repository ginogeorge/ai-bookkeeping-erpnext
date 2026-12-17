# Lessons from running it

- **The bank feed can be wrong in a way id-matching can't see.** Card lines the aggregator reported as posted (most likely declined authorisations) loaded, matched and reconciled by id, but the bank balance never moved. A daily balance check (ledger balance vs unposted feed lines vs the bank's own balance, zero tolerance) now catches that class of error.
- **A gate that never ran looks exactly like a gate that passed.** Ours failed silently twice: once because the hook launcher picked the wrong Python, once because a short hook timeout let calls through. Prove every gate with a real tool call.
- **An audit that never ran looks exactly like an audit that passed.** A reader pointed out that separating preparer and auditor only helps if something records that the audit ran on this batch. Now the audit writes a receipt with the fingerprint of the entries it checked, and the poster and the hook refuse to post without a matching PASS.
- **An "ask" rule is not a gate in an unattended mode.** If a mode never prompts, an ask becomes an allow. Anything that must never happen unprompted (like e-mail) gets a hard deny.
- **Test a gate against the real command.** Our first gate patterns looked for the company name; the poster's actual command never contained it.
- **A database tool may skip a statement that starts with a comment.** Put approval markers at the end of the line, and always read rows back.
- **A test proves a fix only if the old code would fail it.** Write the failing test first.
- **Rule priority matters.** An internal-transfer description also matched an income rule; transfer rules now rank ahead of income rules.
- **A bounce on one account can't net to zero in one entry.** Book each leg through a Transfers in Transit account so each reconciles against its own bank line.
- **Opening must come from the prior close.** Deriving it backwards from this month's closing makes every tie-out pass by construction.
- **Weekly beats monthly for a small business.** A short weekly close keeps the review list small, so the month end is mostly checking, not catching up.
