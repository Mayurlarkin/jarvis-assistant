"""Market data tools: a quote and recent candles for a stock or index. Read-only, runs automatically.
The provider (yahoo or twelvedata) is chosen in config/market.yaml. Prices may be delayed."""
from core import marketdata
from tools import tool

DISCLAIMER = "Data may be delayed and can contain errors. For information only, not financial advice."


def _fmt(x):
    if x is None:
        return "n/a"
    return f"{x:,.2f}" if abs(x) >= 100 else (f"{x:,.4f}" if abs(x) >= 1 else f"{x:,.6f}")


def _vol(x):
    if not x:
        return "n/a"
    for limit, suffix in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if x >= limit:
            return f"{x / limit:.2f}{suffix}"
    return f"{x:.0f}"


@tool(
    "market_quote",
    "Get the latest price for a stock or index: price, change since the previous close, day range and volume. Symbols: "
    "stocks like AAPL or NPN.JO, indices like ^GSPC (S&P 500) or ^NDX, or short names like NAS100, US30, SPX500, GER40, "
    "UK100, VIX, DXY. Never guess a price: always call this tool.",
    {"symbol": {"type": "string", "description": "e.g. AAPL, ^GSPC, NAS100"}},
)
def market_quote(symbol):
    try:
        q = marketdata.get_quote(symbol)
    except marketdata.MarketDataError as e:
        return f"Error: {e}."
    head = f"{q['name'] or q['symbol']} ({q['symbol']})" + (f", {q['exchange']}" if q["exchange"] else "") + (f", {q['currency']}" if q["currency"] else "")
    lines = [head]
    price = f"Price {_fmt(q['price'])}"
    if "change" in q:
        price += f"   Change {q['change']:+,.2f} ({q['change_pct']:+.2f}%)   Previous close {_fmt(q['prev_close'])}"
    lines.append(price)
    extra = [f"Day range {_fmt(q['low'])} to {_fmt(q['high'])}"]
    if q.get("open") is not None:
        extra.append(f"Open {_fmt(q['open'])}")
    extra.append(f"Volume {_vol(q['volume'])}")
    lines.append("   ".join(extra))
    lines.append(f"As of {q['time'] or 'unknown time'}. Source: {q['provider']}. {DISCLAIMER}")
    return "\n".join(lines)


@tool(
    "market_history",
    "Get recent candles (open, high, low, close, volume) for a stock or index, oldest first. interval is one of "
    "1m, 5m, 15m, 30m, 1h, 1d, 1wk. count is how many candles (1 to 100). Same symbols as market_quote. "
    "Intraday history is limited by the provider.",
    {
        "symbol": {"type": "string", "description": "e.g. AAPL, ^NDX, US30"},
        "interval": {"type": "string", "description": "1m, 5m, 15m, 30m, 1h, 1d or 1wk"},
        "count": {"type": "integer", "description": "How many candles, 1 to 100"},
    },
)
def market_history(symbol, interval, count):
    try:
        sym, provider, candles = marketdata.get_candles(symbol, interval, count)
    except marketdata.MarketDataError as e:
        return f"Error: {e}."
    lines = [f"{sym} {interval} candles, oldest first (time | open | high | low | close | volume). Source: {provider}."]
    for c in candles:
        lines.append(f"{c['time']} | {_fmt(c['open'])} | {_fmt(c['high'])} | {_fmt(c['low'])} | {_fmt(c['close'])} | {_vol(c['volume'])}")
    lines.append(DISCLAIMER)
    return "\n".join(lines)
