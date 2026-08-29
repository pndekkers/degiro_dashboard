from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from portfolio_dashboard.market_data import MarketDataError, load_market_snapshot, parse_stooq_quote, parse_yahoo_quote


class MarketDataTest(unittest.TestCase):
    def test_parses_stooq_spx_quote(self):
        payload = "Symbol,Date,Time,Open,High,Low,Close,Volume\n^SPX,2026-06-26,22:04:00,6120.1,6150.2,6111.3,6141.02,0\n"

        quote = parse_stooq_quote(payload, "spx")

        self.assertEqual(quote["label"], "S&P 500")
        self.assertEqual(quote["value"], "6141.02")
        self.assertEqual(quote["value_label"], "6.141,02")
        self.assertEqual(quote["xsp_value"], "614.102")
        self.assertEqual(quote["xsp_value_label"], "614,10")
        self.assertEqual(quote["date_label"], "26-06-2026")

    def test_parses_yahoo_spx_quote(self):
        payload = '{"chart":{"result":[{"meta":{"regularMarketPrice":6141.02,"regularMarketTime":1782499486}}],"error":null}}'

        quote = parse_yahoo_quote(payload, "spx")

        self.assertEqual(quote["label"], "S&P 500")
        self.assertEqual(quote["source"], "Yahoo Finance")
        self.assertEqual(quote["value_label"], "6.141,02")
        self.assertEqual(quote["xsp_value_label"], "614,10")

    def test_refresh_writes_and_cache_reads_snapshot(self):
        with TemporaryDirectory() as directory:
            cache_path = Path(directory) / "market_data.json"

            refreshed = load_market_snapshot(
                "spx",
                refresh=True,
                cache_path=cache_path,
                fetcher=lambda symbol: {
                    "symbol": symbol,
                    "label": "S&P 500",
                    "value": "6123.45",
                    "value_label": "6.123,45",
                    "xsp_value": "612.345",
                    "xsp_value_label": "612,35",
                    "date": "2026-06-26",
                    "date_label": "26-06-2026",
                    "time": "22:00:00",
                    "source": "Test",
                    "retrieved_at": "2026-06-26T22:00:00Z",
                },
            )
            cached = load_market_snapshot("spx", cache_path=cache_path)

        self.assertTrue(refreshed["available"])
        self.assertFalse(refreshed["stale"])
        self.assertEqual(cached["value_label"], "6.123,45")
        self.assertFalse(cached["stale"])

    def test_cache_only_without_cache_does_not_fetch(self):
        with TemporaryDirectory() as directory:
            cache_path = Path(directory) / "market_data.json"

            snapshot = load_market_snapshot(
                "spx",
                cache_path=cache_path,
                fetcher=lambda symbol: (_ for _ in ()).throw(AssertionError("should not fetch")),
            )

        self.assertFalse(snapshot["available"])
        self.assertEqual(snapshot["label"], "S&P 500")

    def test_refresh_falls_back_to_stale_cache(self):
        with TemporaryDirectory() as directory:
            cache_path = Path(directory) / "market_data.json"
            load_market_snapshot(
                "spx",
                refresh=True,
                cache_path=cache_path,
                fetcher=lambda symbol: {
                    "symbol": symbol,
                    "label": "S&P 500",
                    "value": "6123.45",
                    "value_label": "6.123,45",
                    "xsp_value": "612.345",
                    "xsp_value_label": "612,35",
                    "date": "2026-06-26",
                    "date_label": "26-06-2026",
                    "time": "22:00:00",
                    "source": "Test",
                    "retrieved_at": "2026-06-26T22:00:00Z",
                },
            )

            snapshot = load_market_snapshot(
                "spx",
                refresh=True,
                cache_path=cache_path,
                fetcher=lambda symbol: (_ for _ in ()).throw(MarketDataError("offline")),
            )

        self.assertTrue(snapshot["available"])
        self.assertTrue(snapshot["stale"])
        self.assertEqual(snapshot["value_label"], "6.123,45")
        self.assertEqual(snapshot["error"], "offline")


if __name__ == "__main__":
    unittest.main()
