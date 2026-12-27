"""Usage and spending: every model call is written to data/usage.jsonl with its token counts and an estimated
cost, so Jarvis can show "today" and enforce the daily limit (config/budget.yaml).

Costs are estimates from config/pricing.yaml. Models on your own PC (Ollama) cost nothing."""
import json
import threading
from datetime import datetime

from core.config import ROOT, load_yaml

LOG = ROOT / "data" / "usage.jsonl"
OVERRIDE = ROOT / "data" / "budget.json"  # the limit you set from the page or with /budget (wins over budget.yaml)
_lock = threading.Lock()


class BudgetExceeded(Exception):
    """The daily limit is reached and nothing free is available to continue with."""


def price_for(model):
    """{'input', 'output', 'cache_read', 'cache_write'} per million tokens, or None when the model is free/unknown."""
    cfg = load_yaml("pricing.yaml")
    if any(model.startswith(prefix) for prefix in cfg.get("free_prefixes") or []):
        return None
    return (cfg.get("prices") or {}).get(model)


def is_paid(model):
    return price_for(model) is not None


def read_usage(response):
    """(fresh_input, cache_read, cache_write, output) tokens from a LiteLLM response. Works for any provider."""
    usage = getattr(response, "usage", None)
    if usage is None:
        return 0, 0, 0, 0
    total_in = int(getattr(usage, "prompt_tokens", 0) or 0)
    output = int(getattr(usage, "completion_tokens", 0) or 0)
    details = getattr(usage, "prompt_tokens_details", None)
    cache_read = int(getattr(usage, "cache_read_input_tokens", None) or getattr(details, "cached_tokens", 0) or 0)
    cache_write = int(getattr(usage, "cache_creation_input_tokens", None) or getattr(details, "cache_creation_tokens", 0) or 0)
    fresh = max(0, total_in - cache_read - cache_write)
    return fresh, cache_read, cache_write, output


def cost_of(model, fresh, cache_read, cache_write, output):
    price = price_for(model)
    if not price:
        return 0.0
    return (fresh * price["input"] + cache_read * price.get("cache_read", price["input"])
            + cache_write * price.get("cache_write", price["input"]) + output * price["output"]) / 1_000_000


def record(brain_name, model, response):
    """Log one model call and return its entry."""
    fresh, cache_read, cache_write, output = read_usage(response)
    now = datetime.now()
    entry = {
        "time": now.isoformat(timespec="seconds"), "date": now.strftime("%Y-%m-%d"), "brain": brain_name, "model": model,
        "input": fresh, "cache_read": cache_read, "cache_write": cache_write, "output": output,
        "cost": round(cost_of(model, fresh, cache_read, cache_write, output), 6),
    }
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with _lock, open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
    except OSError:
        pass  # never let logging stop an answer
    return entry


def entries_for(date=None):
    date = date or datetime.now().strftime("%Y-%m-%d")
    if not LOG.exists():
        return []
    rows = []
    for line in LOG.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if row.get("date") == date:
            rows.append(row)
    return rows


def daily_limit():
    try:
        value = json.loads(OVERRIDE.read_text(encoding="utf-8")).get("daily_limit_usd")
        if isinstance(value, (int, float)) and value >= 0:
            return float(value)
    except (OSError, ValueError, AttributeError):
        pass
    return float(load_yaml("budget.yaml").get("daily_limit_usd", 2.0))


def set_daily_limit(amount):
    """Remember a new daily limit (US dollars). Raises ValueError for anything that is not a sensible amount."""
    value = float(amount)
    if not 0 <= value <= 10000:
        raise ValueError("the limit must be between 0 and 10000 dollars")
    OVERRIDE.parent.mkdir(parents=True, exist_ok=True)
    OVERRIDE.write_text(json.dumps({"daily_limit_usd": round(value, 4)}), encoding="utf-8")
    return round(value, 4)


def status():
    """Today's totals and where they stand against the limit."""
    rows = entries_for()
    spent = sum(r.get("cost", 0) for r in rows)
    limit = daily_limit()
    cfg = load_yaml("budget.yaml")
    warn_at = float(cfg.get("warn_at", 0.8))
    fraction = (spent / limit) if limit > 0 else (1.0 if spent > 0 else 0.0)
    level = "capped" if spent >= limit else "warn" if fraction >= warn_at else "ok"
    return {
        "spent": round(spent, 4), "limit": limit, "fraction": round(fraction, 3), "level": level,
        "calls": len(rows), "input": sum(r.get("input", 0) for r in rows),
        "cache_read": sum(r.get("cache_read", 0) for r in rows), "cache_write": sum(r.get("cache_write", 0) for r in rows),
        "output": sum(r.get("output", 0) for r in rows), "at_limit": cfg.get("at_limit", "local"),
    }


def check_budget(model):
    """Raises BudgetExceeded if `model` is paid and the daily limit has been reached."""
    if not is_paid(model):
        return
    info = status()
    if info["level"] == "capped":
        raise BudgetExceeded(
            f"The daily limit of ${info['limit']:.2f} is reached (spent ${info['spent']:.2f} today). "
            "Raise it with /budget <dollars> (or on the web page), or wait until tomorrow."
        )


def money(value):
    return f"${value:.4f}" if value < 0.1 else f"${value:.2f}"


def tokens(n):
    return f"{n/1000:.1f}k" if n >= 1000 else str(n)


def turn_summary(entries):
    """One dim line describing the model calls behind a reply."""
    if not entries:
        return ""
    fresh = sum(e["input"] for e in entries)
    cached = sum(e["cache_read"] for e in entries)
    wrote = sum(e["cache_write"] for e in entries)
    out = sum(e["output"] for e in entries)
    cost = sum(e["cost"] for e in entries)
    brains = ", ".join(dict.fromkeys(e["brain"] for e in entries))
    total_in = fresh + cached + wrote
    cache_note = f" ({tokens(cached)} from cache)" if cached else ""
    price = "free" if cost == 0 else money(cost)
    return f"{brains} | {len(entries)} call{'s' if len(entries) != 1 else ''} | {tokens(total_in)} in{cache_note} | {tokens(out)} out | {price}"
