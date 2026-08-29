"""Cached market quotes used for hedge calculations."""

from __future__ import annotations

import csv
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from io import StringIO
import json
from pathlib import Path
import ssl
from urllib.parse import quote
from urllib.request import Request, urlopen

CACHE_PATH = Path(__file__).resolve().parent / "data" / "market_data.json"
SYSTEM_CERT_PATH = Path("/etc/ssl/cert.pem")
MARKETS = {
    "spx": {
        "label": "S&P 500",
        "stooq_symbol": "^spx",
        "yahoo_symbol": "^GSPC",
        "source": "Stooq",
    }
}


class MarketDataError(RuntimeError):
    """Raised when a quote cannot be loaded from the market-data provider."""


def load_market_snapshot(
    symbol: str = "spx",
    *,
    refresh: bool = False,
    cache_path: Path = CACHE_PATH,
    fetcher=None,
) -> dict:
    """Load a market quote from cache, optionally refreshing it first."""
    symbol = symbol.lower()
    cached_quotes = _read_cache(cache_path)
    cached = cached_quotes.get(symbol)
    if cached and not refresh:
        return {**cached, "available": True, "stale": False}
    if not refresh:
        return _unavailable_snapshot(symbol, "Nog geen marktdata-cache beschikbaar.")

    try:
        quote_snapshot = (fetcher or fetch_market_quote)(symbol)
    except MarketDataError as exc:
        if cached:
            return {**cached, "available": True, "stale": True, "error": str(exc)}
        return _unavailable_snapshot(symbol, str(exc))

    cached_quotes[symbol] = quote_snapshot
    _write_cache(cache_path, cached_quotes)
    return {**quote_snapshot, "available": True, "stale": False}


def fetch_stooq_quote(symbol: str = "spx", *, timeout: int = 4) -> dict:
    market = MARKETS.get(symbol.lower())
    if not market:
        raise MarketDataError(f"Onbekend markt symbool: {symbol}")

    stooq_symbol = quote(market["stooq_symbol"])
    url = f"https://stooq.com/q/l/?s={stooq_symbol}&f=sd2t2ohlcv&h&e=csv"
    request = Request(url, headers={"User-Agent": "degiro-dashboard/1.0"})
    try:
        with urlopen(request, timeout=timeout, context=_ssl_context()) as response:
            payload = response.read().decode("utf-8", errors="replace")
    except OSError as exc:
        raise MarketDataError(f"Marktdata kon niet worden opgehaald: {exc}") from exc
    return parse_stooq_quote(payload, symbol)


def fetch_market_quote(symbol: str = "spx", *, timeout: int = 4) -> dict:
    try:
        return fetch_stooq_quote(symbol, timeout=timeout)
    except MarketDataError as stooq_error:
        try:
            return fetch_yahoo_quote(symbol, timeout=timeout)
        except MarketDataError as yahoo_error:
            raise MarketDataError(f"{stooq_error} Yahoo fallback: {yahoo_error}") from yahoo_error


def fetch_yahoo_quote(symbol: str = "spx", *, timeout: int = 4) -> dict:
    market = MARKETS.get(symbol.lower())
    if not market:
        raise MarketDataError(f"Onbekend markt symbool: {symbol}")

    yahoo_symbol = quote(market["yahoo_symbol"])
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{yahoo_symbol}?range=1d&interval=1d"
    request = Request(url, headers={"User-Agent": "degiro-dashboard/1.0"})
    try:
        with urlopen(request, timeout=timeout, context=_ssl_context()) as response:
            payload = response.read().decode("utf-8", errors="replace")
    except OSError as exc:
        raise MarketDataError(f"Yahoo marktdata kon niet worden opgehaald: {exc}") from exc
    return parse_yahoo_quote(payload, symbol)


def _ssl_context():
    if SYSTEM_CERT_PATH.exists():
        return ssl.create_default_context(cafile=str(SYSTEM_CERT_PATH))
    return ssl.create_default_context()


def parse_yahoo_quote(payload: str, symbol: str = "spx") -> dict:
    market = MARKETS.get(symbol.lower(), {"label": symbol.upper(), "source": "Yahoo Finance"})
    try:
        data = json.loads(payload)
        result = data["chart"]["result"][0]
        meta = result["meta"]
    except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
        raise MarketDataError("Yahoo marktdata bevat geen quote.") from exc

    close_value = _decimal(str(meta.get("regularMarketPrice", "")))
    timestamp = meta.get("regularMarketTime")
    if close_value <= 0 or not timestamp:
        raise MarketDataError("Yahoo marktdata bevat geen geldige slotstand.")

    quote_date = datetime.fromtimestamp(int(timestamp), tz=timezone.utc).date()
    return {
        "symbol": symbol.lower(),
        "label": market["label"],
        "value": _number(close_value),
        "value_label": _index_value(close_value),
        "xsp_value": _number(close_value / Decimal(10)),
        "xsp_value_label": _index_value(close_value / Decimal(10)),
        "date": quote_date.isoformat(),
        "date_label": quote_date.strftime("%d-%m-%Y"),
        "time": "",
        "source": "Yahoo Finance",
        "retrieved_at": datetime.utcnow().replace(microsecond=0).isoformat() + "Z",
    }


def parse_stooq_quote(payload: str, symbol: str = "spx") -> dict:
    market = MARKETS.get(symbol.lower(), {"label": symbol.upper(), "source": "Stooq"})
    rows = list(csv.DictReader(StringIO(payload)))
    if not rows:
        raise MarketDataError("Marktdata bevat geen quote.")

    row = rows[0]
    close_value = _decimal(row.get("Close", ""))
    quote_date = _parse_date(row.get("Date", ""))
    quote_time = row.get("Time") or ""
    if close_value <= 0 or not quote_date:
        raise MarketDataError("Marktdata bevat geen geldige slotstand.")

    return {
        "symbol": symbol.lower(),
        "label": market["label"],
        "value": _number(close_value),
        "value_label": _index_value(close_value),
        "xsp_value": _number(close_value / Decimal(10)),
        "xsp_value_label": _index_value(close_value / Decimal(10)),
        "date": quote_date.isoformat(),
        "date_label": quote_date.strftime("%d-%m-%Y"),
        "time": quote_time,
        "source": market.get("source", "Stooq"),
        "retrieved_at": datetime.utcnow().replace(microsecond=0).isoformat() + "Z",
    }


def _read_cache(cache_path: Path) -> dict:
    if not cache_path.exists():
        return {}
    try:
        return json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _write_cache(cache_path: Path, quotes: dict) -> None:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(quotes, indent=2, sort_keys=True), encoding="utf-8")


def _unavailable_snapshot(symbol: str, error: str) -> dict:
    market = MARKETS.get(symbol.lower(), {"label": symbol.upper()})
    return {
        "available": False,
        "stale": False,
        "symbol": symbol.lower(),
        "label": market["label"],
        "error": error,
    }


def _parse_date(value: str):
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return None


def _decimal(value: str) -> Decimal:
    if not value:
        return Decimal()
    try:
        return Decimal(value.replace(",", ""))
    except InvalidOperation:
        return Decimal()


def _number(value: Decimal) -> str:
    rendered = f"{value:.4f}"
    return rendered.rstrip("0").rstrip(".")


def _index_value(value: Decimal) -> str:
    rendered = f"{value:,.2f}"
    return rendered.replace(",", "X").replace(".", ",").replace("X", ".")
