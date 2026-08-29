from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
import unittest

from portfolio_dashboard.portfolio_history import portfolio_document_value, portfolio_snapshot_date, portfolio_value_snapshots


class PortfolioHistoryTest(unittest.TestCase):
    def test_reads_snapshot_date_from_degiro_filename(self):
        snapshot_date = portfolio_snapshot_date(Path("Portfolio_03_02_2026.csv"))

        self.assertEqual(snapshot_date, date(2026, 2, 3))

    def test_reads_snapshot_date_with_dashes_from_degiro_filename(self):
        snapshot_date = portfolio_snapshot_date(Path("Portfolio_23-06-2026.csv"))

        self.assertEqual(snapshot_date, date(2026, 6, 23))

    def test_sums_portfolio_document_value(self):
        document = SimpleNamespace(rows=[
            ["ETF", "", "", "", "", "", "1.250,50"],
            ["Cash", "", "", "", "", "", "99,50"],
            ["Broken", "", "", "", "", "", ""],
        ])

        self.assertEqual(portfolio_document_value(document), Decimal("1350.00"))

    def test_builds_sorted_unique_value_snapshots(self):
        first = SimpleNamespace(rows=[["ETF", "", "", "", "", "", "1.000,00"]])
        replacement = SimpleNamespace(rows=[["ETF", "", "", "", "", "", "1.100,00"]])
        second = SimpleNamespace(rows=[["ETF", "", "", "", "", "", "1.250,00"]])

        snapshots = portfolio_value_snapshots(
            [
                (Path("Portfolio_01_02_2026.csv"), second),
                (Path("Portfolio_01_01_2026.csv"), first),
                (Path("Portfolio_01_01_2026-copy.csv"), replacement),
            ]
        )

        self.assertEqual(
            snapshots,
            [
                {"date": date(2026, 1, 1), "value": Decimal("1100.00")},
                {"date": date(2026, 2, 1), "value": Decimal("1250.00")},
            ],
        )


if __name__ == "__main__":
    unittest.main()
