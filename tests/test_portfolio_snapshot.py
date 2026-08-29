from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

from portfolio_dashboard.app import create_app
from portfolio_dashboard.portfolio_snapshot import build_portfolio_snapshot


PORTFOLIO_CSV = """Product,Symbool/ISIN,Aantal,Slotkoers,Lokale waarde,,Waarde in EUR
Vanguard FTSE All-World,IE00B3RBWM25,"10,5","120,25","1.262,63",,"1.262,63"
Cash & Cash Fund,,,,,,"237,37"
Onbekend effect,NOT-AN-ISIN,2,5,10,,10
"""


class PortfolioSnapshotTests(unittest.TestCase):
    def test_builds_versioned_snapshot_with_exact_totals(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "Portfolio_21_06_2026.csv"
            path.write_text(PORTFOLIO_CSV, encoding="utf-8")

            snapshot = build_portfolio_snapshot(path)
            payload = snapshot.to_dict()

        self.assertEqual(payload["schema_version"], 1)
        self.assertEqual(payload["as_of"], "2026-06-21")
        self.assertEqual(snapshot.total_value_eur, Decimal("1510.00"))
        self.assertEqual(payload["totals"]["cash_value_eur"], "237.37")
        self.assertEqual(payload["positions"][0]["asset_class"], "equity_etf")
        self.assertEqual(payload["positions"][0]["quantity"], "10.5")
        self.assertIsNone(payload["positions"][2]["isin"])
        self.assertTrue(any("NOT-AN-ISIN" in warning for warning in payload["warnings"]))

    def test_api_returns_same_contract(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "Portfolio_21_06_2026.csv"
            path.write_text(PORTFOLIO_CSV, encoding="utf-8")
            app = create_app({"TESTING": True, "UPLOAD_FOLDER": Path(directory)})

            with app.test_request_context("/api/portfolio"):
                response = app.view_functions["portfolio_api"]()

        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.get_data())
        self.assertEqual(payload["schema_version"], 1)
        self.assertEqual(payload["totals"]["market_value_eur"], "1510")

    def test_api_reports_missing_portfolio(self):
        with TemporaryDirectory() as directory:
            app = create_app({"TESTING": True, "UPLOAD_FOLDER": Path(directory)})
            with app.test_request_context("/api/portfolio"):
                response, status = app.view_functions["portfolio_api"]()
        self.assertEqual(status, 404)
        self.assertIn("Geen geldige", response.get_json()["error"])


if __name__ == "__main__":
    unittest.main()
