"""Market data from a free provider, behind one small interface so the provider can be swapped in
config/market.yaml. Only two public functions: get_quote(symbol) and get_candles(symbol, interval, count).

Both return plain dicts. Providers only ever talk to their own fixed web address; the symbol you give is
checked first and can never change which site is contacted.
"""
import os
import re
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from core.config import load_yaml

SYMBOL_RE = re.compile(r"^[A-Za-z0-9.^=_\-]{1,20}$")
INTERVALS = ("1m", "5m", "15m", "30m", "1h", "1d", "1wk")
MAX_CANDLES = 100
HTTP_TIMEOUT = 15
_cache = {}


class MarketDataError(Exception):
    """A problem to explain to the user in plain words."""


def _settings():
    return load_yaml("market.yaml")


def resolve_symbol(symbol):
    """Apply the short names from config/market.yaml, then check the symbol is plain."""
    cfg = _settings()
    provider = cfg.get("provider", "yahoo")
    aliases = {str(k).upper(): str(v) for k, v in ((cfg.get("aliases") or {}).get(provider) or {}).items()}
    text = (symbol or "").strip()
    text = aliases.get(text.upper(), text)
    if not SYMBOL_RE.match(text):
        raise MarketDataError(f"'{symbol}' is not a valid symbol (examples: AAPL, ^GSPC, NAS100, NPN.JO)")
    return text


def _get_json(url, params=None, headers=None):
    """One web request. Tests replace this function, so nothing real is contacted."""
    import requests

    try:
        response = requests.get(url, params=params, headers=headers, timeout=HTTP_TIMEOUT)
    except requests.RequestException as e:
        raise MarketDataError(f"could not reach the market data provider ({type(e).__name__}). Check the internet connection") from e
    if response.status_code == 429:
        raise MarketDataError("the provider says too many requests. Wait a minute, or switch provider in config/market.yaml")
    if response.status_code in (401, 403):
        raise MarketDataError(f"the provider refused the request (HTTP {response.status_code}). Check the key, or switch provider in config/market.yaml")
    try:
        return response.json()
    except ValueError as e:
        raise MarketDataError(f"the provider sent something unexpected (HTTP {response.status_code})") from e


def _num(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None  # drop NaN


def _text(value, limit=80):
    return " ".join(str(value or "").split())[:limit]


def _local(epoch):
    tz = ZoneInfo(_settings().get("display_timezone", "Africa/Johannesburg"))
    return datetime.fromtimestamp(int(epoch), tz).strftime("%Y-%m-%d %H:%M")


# ---------- Yahoo (no key) ----------

YAHOO_URL = "https://query1.finance.yahoo.com/v8/finance/chart/"
YAHOO_HEADERS = {"User-Agent": "Mozilla/5.0 (Jarvis personal assistant)"}
YAHOO_RANGE = {"1m": "5d", "5m": "1mo", "15m": "1mo", "30m": "1mo", "1h": "3mo", "1d": "1y", "1wk": "5y"}


def _yahoo_result(symbol, rng, interval):
    data = _get_json(YAHOO_URL + symbol, {"range": rng, "interval": interval}, YAHOO_HEADERS)
    chart = (data or {}).get("chart") or {}
    results = chart.get("result")
    if not results:
        error = chart.get("error") or {}
        raise MarketDataError(f"no data for '{symbol}' ({_text(error.get('description') or error.get('code') or 'unknown symbol')})")
    return results[0]


def _yahoo_quote(symbol):
    result = _yahoo_result(symbol, "1d", "1d")
    meta = result.get("meta") or {}
    price = _num(meta.get("regularMarketPrice"))
    if price is None:
        raise MarketDataError(f"no price available for '{symbol}'")
    prev = _num(meta.get("previousClose")) or _num(meta.get("chartPreviousClose"))
    return {
        "symbol": _text(meta.get("symbol") or symbol, 20), "name": _text(meta.get("longName") or meta.get("shortName")),
        "exchange": _text(meta.get("exchangeName"), 20), "currency": _text(meta.get("currency"), 8),
        "price": price, "prev_close": prev, "high": _num(meta.get("regularMarketDayHigh")),
        "low": _num(meta.get("regularMarketDayLow")), "open": None, "volume": _num(meta.get("regularMarketVolume")),
        "time": _local(meta["regularMarketTime"]) if meta.get("regularMarketTime") else "",
    }


def _yahoo_candles(symbol, interval, count):
    result = _yahoo_result(symbol, YAHOO_RANGE[interval], interval)
    quote = ((result.get("indicators") or {}).get("quote") or [{}])[0]
    candles = []

    def at(key, i):
        values = quote.get(key) or []
        return values[i] if i < len(values) else None

    for i, ts in enumerate(result.get("timestamp") or []):
        o, h, l, c = (_num(at(k, i)) for k in ("open", "high", "low", "close"))
        if None in (o, h, l, c):
            continue  # Yahoo leaves gaps for periods with no trading
        candles.append({"time": _local(ts), "open": o, "high": h, "low": l, "close": c, "volume": _num(at("volume", i))})
    return candles[-count:]


# ---------- Twelve Data (free key) ----------

TWELVE_URL = "https://api.twelvedata.com/"
TWELVE_INTERVAL = {"1m": "1min", "5m": "5min", "15m": "15min", "30m": "30min", "1h": "1h", "1d": "1day", "1wk": "1week"}


def _twelve_get(path, params):
    key = os.getenv("TWELVEDATA_API_KEY", "").strip()
    if not key or key.startswith("paste-"):
        raise MarketDataError("TWELVEDATA_API_KEY is missing from your .env file (or set provider: yahoo in config/market.yaml)")
    data = _get_json(TWELVE_URL + path, params, {"Authorization": f"apikey {key}"})  # key in a header, never in the web address
    if isinstance(data, dict) and data.get("status") == "error":
        raise MarketDataError(f"Twelve Data says: {_text(data.get('message'), 200)}")
    return data


def _twelve_quote(symbol):
    d = _twelve_get("quote", {"symbol": symbol})
    price = _num(d.get("close"))
    if price is None:
        raise MarketDataError(f"no price available for '{symbol}'")
    return {
        "symbol": _text(d.get("symbol") or symbol, 20), "name": _text(d.get("name")), "exchange": _text(d.get("exchange"), 20),
        "currency": _text(d.get("currency"), 8), "price": price, "prev_close": _num(d.get("previous_close")),
        "high": _num(d.get("high")), "low": _num(d.get("low")), "open": _num(d.get("open")), "volume": _num(d.get("volume")),
        "time": _text(d.get("datetime"), 25) + " (exchange time)" if d.get("datetime") else "",
    }


def _twelve_candles(symbol, interval, count):
    d = _twelve_get("time_series", {"symbol": symbol, "interval": TWELVE_INTERVAL[interval], "outputsize": count})
    candles = []
    for v in reversed(d.get("values") or []):  # Twelve Data lists newest first
        o, h, l, c = (_num(v.get(k)) for k in ("open", "high", "low", "close"))
        if None in (o, h, l, c):
            continue
        candles.append({"time": _text(v.get("datetime"), 25), "open": o, "high": h, "low": l, "close": c, "volume": _num(v.get("volume"))})
    return candles[-count:]


PROVIDERS = {"yahoo": (_yahoo_quote, _yahoo_candles), "twelvedata": (_twelve_quote, _twelve_candles)}


def _provider():
    name = _settings().get("provider", "yahoo")
    if name not in PROVIDERS:
        raise MarketDataError(f"unknown provider '{name}' in config/market.yaml (use: {', '.join(PROVIDERS)})")
    return name, PROVIDERS[name]


def _cached(key, producer):
    ttl = float(_settings().get("cache_seconds", 30))
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < ttl:
        return hit[1]
    value = producer()
    _cache[key] = (time.monotonic(), value)
    return value


def get_quote(symbol):
    name, (quote_fn, _c) = _provider()
    sym = resolve_symbol(symbol)
    quote = dict(_cached((name, "quote", sym), lambda: quote_fn(sym)))
    quote["provider"] = name
    if quote.get("prev_close"):
        quote["change"] = quote["price"] - quote["prev_close"]
        quote["change_pct"] = quote["change"] / quote["prev_close"] * 100
    return quote


def get_candles(symbol, interval, count):
    name, (_q, candles_fn) = _provider()
    sym = resolve_symbol(symbol)
    if interval not in INTERVALS:
        raise MarketDataError(f"interval must be one of: {', '.join(INTERVALS)}")
    try:
        count = max(1, min(int(count), MAX_CANDLES))
    except (TypeError, ValueError):
        raise MarketDataError("count must be a whole number") from None
    candles = _cached((name, "candles", sym, interval, count), lambda: candles_fn(sym, interval, count))
    if not candles:
        raise MarketDataError(f"no candles returned for '{sym}' at {interval} (the market may be closed, or this interval is not available)")
    return sym, name, candles
