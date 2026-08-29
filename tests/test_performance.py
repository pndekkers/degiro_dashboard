import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

from portfolio_dashboard.dashboard import build_dashboard
from portfolio_dashboard.performance import _external_cashflows, calculate_performance


def account_row(day: str, description: str, amount: str, currency: str = "EUR") -> list[str]:
    return [day, "", day, "", "", description, "", currency, amount, currency, "", ""]


class PerformanceTest(unittest.TestCase):
    def test_only_external_cashflows_are_included(self):
        rows = [
            account_row("01-01-2025", "iDEAL Deposit", "1.000,00"),
            account_row("02-01-2025", "Degiro Cash Sweep Transfer", "500,00"),
            account_row("03-01-2025", "Valuta creditering", "250,00"),
            account_row("04-01-2025", "Dividend", "20,00"),
            account_row("05-01-2025", "flatex terugstorting", "-100,00"),
            account_row("06-01-2025", "iDEAL Deposit", "50,00", "USD"),
        ]

        flows = _external_cashflows(rows, date(2025, 12, 31))

        self.assertEqual([flow.amount for flow in flows], [Decimal("1000"), Decimal("-100")])

    def test_calculates_result_modified_dietz_and_xirr(self):
        rows = [account_row("01-01-2025", "iDEAL Deposit", "1.000,00")]

        result = calculate_performance(rows, Decimal("1100"), date(2026, 1, 1))

        self.assertTrue(result["available"])
        self.assertEqual(result["net_contributions"], Decimal("1000"))
        self.assertEqual(result["total_result"], Decimal("100"))
        self.assertEqual(result["modified_dietz"], Decimal("0.1"))
        self.assertAlmostEqual(float(result["annualized_return"]), 0.1, places=8)

    def test_dashboard_exposes_formatted_performance(self):
        with tempfile.TemporaryDirectory() as temporary:
            upload_dir = Path(temporary)
            (upload_dir / "Portfolio_01_01_2026.csv").write_text(
                "Product,Symbool/ISIN,Aantal,Slotkoers,Valuta,Lokale waarde,Waarde in EUR\n"
                "ETF,NL0000000001,1,1100,EUR,1100,1100\n",
                encoding="utf-8",
            )
            (upload_dir / "Rekeningoverzicht.csv").write_text(
                "Datum,Tijd,Valutadatum,Product,ISIN,Omschrijving,FX,Mutatie,,Saldo,,Order Id\n"
                "01-01-2025,,,,,iDEAL Deposit,,EUR,\"1.000,00\",EUR,0,\n",
                encoding="utf-8",
            )

            dashboard = build_dashboard(upload_dir)

        self.assertEqual(dashboard["performance"]["modified_dietz_label"], "+10,0%")
        self.assertEqual(dashboard["performance"]["total_result_label"], "+€ 100")
        self.assertEqual(dashboard["performance"]["annualized_return_label"], "+10,0%")


if __name__ == "__main__":
    unittest.main()
