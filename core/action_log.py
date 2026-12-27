"""The action log: every tool Jarvis uses is written to data/action_log.jsonl (one JSON per line)."""
import json
from datetime import datetime

from core.config import ROOT

LOG = ROOT / "data" / "action_log.jsonl"


def log_action(tool, args, decision, result=""):
    """decision is one of: auto, approved, denied, blocked."""
    LOG.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "time": datetime.now().isoformat(timespec="seconds"),
        "tool": tool,
        "args": {k: str(v)[:300] for k, v in args.items()},
        "decision": decision,
        "result": str(result)[:300],
    }
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def last_actions(n=10):
    if not LOG.exists():
        return []
    lines = LOG.read_text(encoding="utf-8").splitlines()[-n:]
    return [json.loads(line) for line in lines]
