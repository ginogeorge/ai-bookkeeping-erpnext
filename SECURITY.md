# Security

This repository is a template. It contains no credentials, hostnames, account numbers or real financial data. Every company, transaction and amount in `sample_data/` is invented.

- Keep real values in environment variables or a secrets manager, never in the repo (`books/erpnext.py` reads `ERP_URL`, `ERP_API_KEY`, `ERP_API_SECRET`).
- Never commit bank exports, ledger backups or statements. `tools/privacy_scan.py` runs in CI and fails on IPs, e-mail addresses, tokens, card-like numbers and account tails; pass `--denylist` with a private list of your own names to check those too.
- If you find something sensitive committed here, please open an issue without quoting the value, or contact the author through [ginojohn.com](https://ginojohn.com/contact).
