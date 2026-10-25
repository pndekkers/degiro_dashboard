from __future__ import annotations

import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from portfolio_dashboard.app import create_app
from portfolio_dashboard.dashboard import (
    _activity_chart_for_view,
    _activity_data,
    _income_chart_for_view,
    _portfolio_charts,
    _view_options,
)


def transaction_row(day: str, quantity: str) -> list[str]:
    row = [""] * 17
    row[0] = day
    row[6] = quantity
    return row


def account_row(day: str, description: str, amount: str) -> list[str]:
    row = [""] * 12
    row[0] = day
    row[2] = day
    row[3] = "Test product"
    row[4] = "TESTISIN0001"
    row[5] = description
    row[7] = "EUR"
    row[8] = amount
    return row


class DashboardPortfolioChartsTest(unittest.TestCase):
    def test_dashboard_renders_portfolio_pie_section(self):
        with tempfile.TemporaryDirectory() as temporary:
            upload_dir = Path(temporary)
            (upload_dir / "Portfolio_25_10_2026.csv").write_text(
                "Product,Symbool/ISIN,Aantal,Slotkoers,Lokale waarde,,Waarde in EUR\n"
                "CASH & CASH FUND & FTX CASH (EUR),,,,EUR,100,100\n",
                encoding="utf-8",
            )
            app = create_app({"TESTING": True, "UPLOAD_FOLDER": upload_dir})

            response = app.test_client().get("/?income_view=yearly&activity_view=all")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"portfolio-pie-grid", response.data)
        self.assertIn(b"Dividend &amp; kosten", response.data)
        self.assertNotIn(b'name="income_period"', response.data)
        self.assertNotIn(b'name="activity_period"', response.data)
        self.assertEqual(response.data.count(b"chart-view-controls"), 2)
        self.assertIn(b'aria-current="true">Per jaar</a>', response.data)
        self.assertIn(b'aria-current="true">Totaal</a>', response.data)
        self.assertIn(b"Totaal over 12 maanden", response.data)
        self.assertIn(b"Aantal handelingen over 12 maanden", response.data)

    def test_activity_tracks_transaction_count(self):
        activity = _activity_data(
            [
                transaction_row("02-10-2026", "2"),
                transaction_row("03-10-2026", "-1"),
            ],
            [(2026, 10)],
        )

        self.assertEqual(activity[0]["buys"], 1)
        self.assertEqual(activity[0]["sells"], 1)

    def test_builds_four_pie_charts_with_twelve_month_totals(self):
        etf_analysis = {
            "available": True,
            "value": "€ 1.000",
            "regions": [
                {"label": "Europe Developed", "percent": Decimal("55"), "percent_label": "55%"},
                {"label": "North America", "percent": Decimal("40"), "percent_label": "40%"},
                {"label": "Other", "percent": Decimal("5"), "percent_label": "5%"},
            ],
            "sectors": [
                {"label": "Technology", "percent": Decimal("70"), "percent_label": "70%"},
                {"label": "Financial Services", "percent": Decimal("30"), "percent_label": "30%"},
            ],
        }
        income = [
            {"dividend": Decimal("75"), "costs": Decimal("5")},
            {"dividend": Decimal("25"), "costs": Decimal("5")},
        ]
        activity = [
            {"buys": 3, "sells": 1},
            {"buys": 2, "sells": 4},
        ]

        charts = _portfolio_charts(etf_analysis, income, activity)

        self.assertEqual(set(charts), {"regions", "sectors", "income", "activity"})
        self.assertEqual(charts["regions"]["total_label"], "€ 1.000")
        self.assertEqual([item["value_label"] for item in charts["income"]["items"]], ["€ 100", "€ 10"])
        self.assertIsNone(charts["income"]["total_label"])
        self.assertEqual([item["value_label"] for item in charts["activity"]["items"]], ["5", "5"])
        self.assertIsNone(charts["activity"]["total_label"])
        region_colors = {item["label"]: item["color"] for item in charts["regions"]["items"]}
        self.assertNotEqual(region_colors["North America"], region_colors["Other"])
        self.assertAlmostEqual(
            sum(float(item["percent"]) for item in charts["activity"]["items"]),
            100,
        )

    def test_view_choices_include_months_years_and_total(self):
        options = _view_options("yearly")

        self.assertEqual(
            [(option["value"], option["label"]) for option in options],
            [
                ("12m", "Laatste 12 maanden"),
                ("yearly", "Per jaar"),
                ("all", "Totaal"),
            ],
        )
        self.assertEqual([option["value"] for option in options if option["selected"]], ["yearly"])

    def test_groups_income_and_activity_by_calendar_year(self):
        account_rows = [
            account_row("01-03-2025", "Dividend", "50,00"),
            account_row("01-03-2025", "Dividendbelasting", "-10,00"),
            account_row("02-03-2025", "DEGIRO transactiekosten", "-3,00"),
            account_row("01-03-2026", "Dividend", "75,00"),
        ]
        income = _income_chart_for_view(
            account_rows,
            [],
            Decimal("115"),
            Decimal("3"),
            [2026, 2025],
            "yearly",
        )
        transaction_rows = [
            transaction_row("01-03-2025", "2"),
            transaction_row("02-03-2025", "-1"),
            transaction_row("03-03-2026", "3"),
        ]
        activity = _activity_chart_for_view(
            transaction_rows,
            [],
            [2026, 2025],
            "yearly",
        )

        self.assertEqual(
            income,
            [
                {"label": "2025", "dividend": Decimal("40.00"), "costs": Decimal("3.00")},
                {"label": "2026", "dividend": Decimal("75.00"), "costs": Decimal("0")},
            ],
        )
        self.assertEqual(
            activity,
            [
                {"label": "2025", "buys": 1, "sells": 1},
                {"label": "2026", "buys": 1, "sells": 0},
            ],
        )


if __name__ == "__main__":
    unittest.main()
