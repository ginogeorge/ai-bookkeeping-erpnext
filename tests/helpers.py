import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
SAMPLE = ROOT / "sample_data"


def load(name):
    return json.loads((SAMPLE / name).read_text(encoding="utf-8"))


def sample():
    from books import engine
    return load("bank_lines.json"), engine.load_rules(SAMPLE / "payee_rules.csv"), load("accounts.json")


def line(i, d, amount, account="A-CHK", desc="SAMPLE", status="posted", **kw):
    return {"id": i, "date": d, "amount": amount, "account": account, "description": desc,
            "status": status, **kw}


def rule(i, match, category, account=None, direction="any", company="Company A",
         priority=10, status="approved", cost_center=None):
    return {"id": i, "company": company, "match_text": match, "direction": direction,
            "category": category, "account": account, "cost_center": cost_center,
            "priority": priority, "status": status}
