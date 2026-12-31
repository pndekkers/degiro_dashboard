"""End-to-end checks: DEGIRO exports in, dashboard figures out."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from portfolio_dashboard.app import create_app
from portfolio_dashboard.dashboard import build_dashboard
from portfolio_dashboard.degiro_files import combine_rows, export_date, load_exports
from portfolio_dashboard.imports.degiro_csv import DegiroFileKind
from portfolio_dashboard.portfolio_snapshot import load_latest_portfolio_snapshot

PORTFOLIO_HEADER = "Product,Symbool/ISIN,Aantal,Slotkoers,Valuta,Lokale waarde,Waarde in EUR\n"
ACCOUNT_HEADER = "Datum,Tijd,Valutadatum,Product,ISIN,Omschrijving,FX,Mutatie,,Saldo,,Order Id\n"
TRANSACTIONS_HEADER = (
    "Datum,Tijd,Product,ISIN,Beurs,Uitvoeringsplaats,Aantal,Koers,,Lokale waarde,,Waarde,"
    "Wisselkoers,Transactiekosten,,Totaal,,Order ID\n"
)


def booking(day, description, amount, balance="", *, currency="EUR", fx="", product="", order=""):
    return (
        f'{day},09:00,{day},{product},,{description},"{fx}",{currency},"{amount}",'
        f'{currency},"{balance}",{order}\n'
    )


class DashboardFiguresTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.uploads = 0

    def write(self, name, content):
        """Write a file as if it was uploaded after every earlier one."""
        path = self.directory / name
        path.write_text(content, encoding="utf-8")
        self.uploads += 1
        os.utime(path, (1_700_000_000 + self.uploads, 1_700_000_000 + self.uploads))

    def portfolio(self, name="Portfolio_31-12-2025.csv", value="1.100,00", extra=""):
        self.write(name, f'{PORTFOLIO_HEADER}ETF,NL0000000001,1,1,EUR,1,"{value}"\n{extra}')

    def account(self, name, *rows):
        self.write(name, ACCOUNT_HEADER + "".join(rows))

    def dashboard(self):
        return build_dashboard(self.directory)

    def test_options_count_towards_total_and_return(self):
        self.portfolio(
            extra=(
                'XSP P500 18DEC26,,2,1,USD,1,"300,00"\n'
                'ASML C1000 18DEC26,,-1,1,EUR,1,"-400,00"\n'
                'CASH & CASH FUND & FTX CASH (EUR),,,,EUR,1,"200,00"\n'
            )
        )
        self.account("Account.csv", booking("01-01-2025", "iDEAL Deposit", "1.000,00", "1.000,00"))

        dashboard = self.dashboard()
        options = next(item for item in dashboard["allocation"] if item["name"] == "Opties")

        self.assertEqual(dashboard["total_value"], "€ 1.200")
        self.assertEqual(dashboard["invested_value"], "€ 1.000")
        self.assertEqual(dashboard["performance"]["total_result"], Decimal("200"))
        self.assertEqual(options["value_label"], "−€ 100")
        self.assertEqual(options["percent_label"], "−8,3%")
        self.assertEqual(options["ring_percent"], 0)
        self.assertAlmostEqual(float(sum(item["percent"] for item in dashboard["allocation"])), 100)
        self.assertAlmostEqual(
            float(sum(item["ring_percent"] for item in dashboard["allocation"])), 100
        )

    def test_dashboard_total_equals_json_export(self):
        self.portfolio(extra='ASML C1000 18DEC26,,-1,1,EUR,1,"-400,00"\n')
        snapshot = load_latest_portfolio_snapshot(self.directory)
        self.assertEqual(snapshot.total_value_eur, Decimal("700"))
        self.assertEqual(self.dashboard()["total_value"], "€ 700")

    def test_uploading_an_older_portfolio_keeps_the_latest_export(self):
        self.portfolio("Portfolio_31-12-2025.csv", "1.100,00")
        self.portfolio("Portfolio_30-06-2025.csv", "500,00")

        dashboard = self.dashboard()

        self.assertEqual(dashboard["snapshot_date"], "31-12-2025")
        self.assertEqual(dashboard["total_value"], "€ 1.100")
        self.assertEqual(
            load_latest_portfolio_snapshot(self.directory).as_of, date(2025, 12, 31)
        )

    def test_second_upload_of_the_same_date_wins(self):
        self.portfolio("Portfolio_31-12-2025.csv", "1.100,00")
        self.portfolio("Portfolio_31-12-2025-2.csv", "1.200,00")
        self.assertEqual(self.dashboard()["total_value"], "€ 1.200")

    def test_overlapping_account_exports_are_combined_once(self):
        first = booking("01-01-2025", "iDEAL Deposit", "600,00", "600,00")
        shared = booking("01-02-2025", "iDEAL Deposit", "400,00", "1.000,00")
        fee = booking("03-02-2025", "DEGIRO Transactiekosten", "-3,00", "997,00", order="a")
        self.portfolio()
        self.account("Account_a.csv", first, shared)
        self.account("Account_b.csv", shared, fee)
        self.account("Account_b-2.csv", shared, fee)

        dashboard = self.dashboard()

        self.assertEqual(dashboard["performance"]["net_contributions"], Decimal("1000"))
        self.assertEqual(dashboard["performance"]["deposit_count"], 2)
        self.assertEqual(dashboard["costs"], "€ 3")
        self.assertEqual(dashboard["account_since"], "01-01-2025")

    def test_equal_rows_within_one_export_are_separate_bookings(self):
        row = booking("01-02-2025", "DEGIRO Transactiekosten", "-3,00")
        self.account("Account_a.csv", row, row)
        self.account("Account_b.csv", row)
        combined = combine_rows(load_exports(self.directory), DegiroFileKind.ACCOUNT_STATEMENT)
        self.assertEqual(len(combined.rows), 2)

    def test_transactions_are_combined_once(self):
        def trade(order):
            return f"01-02-2025,09:00,ETF,NL0000000001,EAM,,1,10,EUR,10,EUR,10,,-1,EUR,11,EUR,{order}\n"

        self.portfolio()
        self.write("Transactions_a.csv", TRANSACTIONS_HEADER + trade("a") + trade("b"))
        self.write("Transactions_b.csv", TRANSACTIONS_HEADER + trade("b") + trade("c"))
        self.assertEqual(sum(item["buys"] for item in self.dashboard()["activity"]), 3)

    def test_dividend_converted_as_net_amount_is_counted(self):
        self.portfolio()
        self.account(
            "Account.csv",
            booking("01-01-2025", "iDEAL Deposit", "1.000,00", "1.000,00"),
            booking("01-12-2025", "Dividend", "100,00", currency="USD", product="ETF"),
            booking("01-12-2025", "Dividendbelasting", "-15,00", currency="USD", product="ETF"),
            booking("02-12-2025", "Valuta Debitering", "-85,00", currency="USD", fx="1,2500"),
        )
        dashboard = self.dashboard()
        self.assertEqual(dashboard["net_dividend"], "€ 68")
        self.assertEqual(dashboard["warnings"], [])

    def test_yearly_dividend_uses_a_conversion_from_the_next_year(self):
        self.portfolio()
        self.account(
            "Account.csv",
            booking("30-12-2025", "Dividend", "100,00", currency="USD", product="ETF"),
            booking("02-01-2026", "Valuta Debitering", "-100,00", currency="USD", fx="1,2500"),
        )
        chart = build_dashboard(self.directory, income_view="yearly")["income_chart"]
        self.assertEqual([(item["label"], item["dividend"]) for item in chart["series"]], [("2025", 80)])
        self.assertEqual(chart["dividend_total"], "€ 80")

    def test_export_date_is_read_from_known_file_names(self):
        for name in ("Portfolio_31-12-2025", "portfolio_31_12_2025-2", "Portfolio_2025-12-31"):
            self.assertEqual(export_date(Path(f"{name}.csv")), date(2025, 12, 31))

    def test_refunded_costs_lower_the_total(self):
        self.portfolio()
        self.account(
            "Account.csv",
            booking("01-12-2025", "DEGIRO Transactiekosten", "-10,00"),
            booking("02-12-2025", "DEGIRO Transactiekosten", "4,00"),
        )
        self.assertEqual(self.dashboard()["costs"], "€ 6")

    def test_complete_history_gives_no_warnings(self):
        self.portfolio()
        self.account(
            "Account.csv",
            booking("01-01-2025", "iDEAL Deposit", "1.000,00", "1.000,00"),
            booking("15-12-2025", "DEGIRO Transactiekosten", "-1,00", "999,00"),
        )
        self.assertEqual(self.dashboard()["warnings"], [])

    def test_incomplete_history_is_reported(self):
        self.portfolio()
        self.account("Account_a.csv", booking("01-02-2025", "iDEAL Deposit", "100,00", "900,00"))
        self.account(
            "Account_b.csv",
            booking("01-08-2025", "SOFORT Deposit", "50,00", "950,00"),
            booking("02-08-2025", "Dividend", "10,00", currency="USD", product="ETF"),
        )
        text = " ".join(self.dashboard()["warnings"])
        self.assertIn("begint op 01-02-2025 met een bestaand saldo", text)
        self.assertIn("Tussen 01-02-2025 en 01-08-2025", text)
        self.assertIn("loopt tot 02-08-2025", text)
        self.assertIn("opname: SOFORT Deposit", text)
        self.assertIn("1 boeking in vreemde valuta", text)

    def test_page_shows_the_calculated_figures(self):
        self.portfolio(extra='ASML C1000 18DEC26,,-1,1,EUR,1,"-400,00"\n')
        app = create_app({"TESTING": True, "UPLOAD_FOLDER": self.directory})
        page = app.test_client().get("/").get_data(as_text=True)
        self.assertIn("Stand op 31-12-2025", page)
        self.assertIn("€ 700", page)
        self.assertIn("−€ 400", page)
        self.assertNotIn("mogelijk niet compleet", page)


if __name__ == "__main__":
    unittest.main()
