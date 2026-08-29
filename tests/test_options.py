from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from portfolio_dashboard.app import create_app
from portfolio_dashboard.options import (
    _build_hedge_renewal_marker,
    _build_income_chart,
    _build_portfolio_chart,
    _build_result_periods,
    _build_strike_target,
    _build_tail_hedge_status,
    _build_xsp_put_lanes,
    _portfolio_month_ticks,
    _select_result_period,
    _select_timeline_period,
)


class OptionsResultPeriodsTest(unittest.TestCase):
    def test_builds_quick_period_controls(self):
        monthly = {
            (2023, 1): Decimal("10"),
            (2025, 12): Decimal("-20"),
            (2026, 2): Decimal("30"),
        }

        periods = _build_result_periods(monthly)

        self.assertEqual([period["key"] for period in periods], ["ytd", "1m", "3m", "6m", "1y", "3y", "5y", "all"])
        self.assertEqual([period["label"] for period in periods], ["YTD", "1m", "3m", "6m", "1j", "3j", "5j", "Alles"])

    def test_selects_fixed_and_custom_month_ranges(self):
        monthly = {
            (2023, 1): Decimal("10"),
            (2025, 12): Decimal("-20"),
            (2026, 2): Decimal("30"),
        }

        one_year = _select_result_period(monthly, "1y")
        three_years = _select_result_period(monthly, "3y")
        ytd = _select_result_period(monthly, "ytd")
        one_month = _select_result_period(monthly, "1m")
        custom = _select_result_period(monthly, "custom", "2025-01", "2026-06")

        self.assertEqual(one_year["month_count"], 12)
        self.assertEqual(three_years["month_count"], 36)
        self.assertEqual(ytd["start"], "2026-01")
        self.assertEqual(ytd["end"], "2026-02")
        self.assertEqual(one_month["month_count"], 1)
        self.assertEqual(custom["start"], "2025-01")
        self.assertEqual(custom["end"], "2026-06")
        self.assertEqual(custom["month_count"], 18)
        self.assertTrue(any(month["value"] == 0 for month in custom["months"]))

    def test_selects_timeline_periods_for_whole_chart(self):
        one_year = _select_timeline_period("1y", portfolio_snapshots=[], contracts=[], today=date(2026, 6, 15))
        three_years = _select_timeline_period("3y", portfolio_snapshots=[], contracts=[], today=date(2026, 6, 15))
        ytd = _select_timeline_period("ytd", portfolio_snapshots=[], contracts=[], today=date(2026, 6, 15))
        one_month = _select_timeline_period("1m", portfolio_snapshots=[], contracts=[], today=date(2026, 6, 15))
        custom = _select_timeline_period("custom", "2026-01", "2026-12", portfolio_snapshots=[], contracts=[], today=date(2026, 6, 15))

        self.assertEqual(one_year["start"], "2025-06")
        self.assertEqual(one_year["end"], "2026-12")
        self.assertEqual(three_years["start"], "2023-06")
        self.assertEqual(three_years["end"], "2026-12")
        self.assertEqual(ytd["start"], "2026-01")
        self.assertEqual(ytd["end"], "2026-12")
        self.assertEqual(one_month["start"], "2026-05")
        self.assertEqual(one_month["end"], "2026-12")
        self.assertEqual(custom["month_count"], 12)

    def test_builds_portfolio_value_chart_from_exports(self):
        first = SimpleNamespace(rows=[["ETF", "", "", "", "", "", "1.000,00"], ["Cash", "", "", "", "", "", "250,00"]])
        second = SimpleNamespace(rows=[["ETF", "", "", "", "", "", "1.200,00"], ["Cash", "", "", "", "", "", "300,00"]])

        chart = _build_portfolio_chart(
            [
                (Path("Portfolio_01_01_2026.csv"), first),
                (Path("Portfolio_01_02_2026.csv"), second),
            ],
            None,
            today=date(2026, 2, 15),
        )

        self.assertTrue(chart["available"])
        self.assertEqual(chart["latest_value"], "€ 1.500")
        self.assertEqual(chart["min_label"], "€ 1.100")
        self.assertEqual(chart["mid_label"], "€ 1.350")
        self.assertEqual(chart["max_label"], "€ 1.600")
        self.assertEqual(chart["latest_axis_label"], "€ 1.500")
        self.assertEqual(chart["latest_axis_y"], 20.0)
        self.assertEqual(chart["first_label"], "aug 25")
        self.assertEqual(chart["last_label"], "aug 26")
        self.assertEqual(chart["month_ticks"][0]["label"], "aug 25")
        self.assertEqual(chart["month_ticks"][-1]["label"], "aug 26")
        self.assertEqual(len(chart["points"]), 8)
        self.assertGreater(len({point["value_label"] for point in chart["points"][:5]}), 1)
        self.assertLessEqual(chart["points"][-1]["x"], 50)
        self.assertTrue(chart["uses_estimates"])
        self.assertIn("0.0,", chart["line"])
        self.assertTrue(chart["area"].endswith(",100"))

    def test_portfolio_axis_uses_quarterly_months_and_years_for_long_ranges(self):
        quarterly = _portfolio_month_ticks(
            (2023, 12),
            (2026, 12),
            date(2023, 12, 1),
            date(2027, 1, 1),
        )
        yearly = _portfolio_month_ticks(
            (2020, 1),
            (2026, 12),
            date(2020, 1, 1),
            date(2027, 1, 1),
        )

        self.assertEqual(quarterly[0]["label"], "jan 24")
        self.assertEqual(quarterly[-1]["label"], "okt 26")
        self.assertLess(len(quarterly), 16)
        self.assertEqual([tick["label"] for tick in yearly], ["2020", "2021", "2022", "2023", "2024", "2025", "2026"])

    def test_builds_xsp_put_lanes_sorted_by_value(self):
        portfolio_chart = {
            "available": True,
            "start_date": date(2026, 1, 1),
            "end_date": date(2026, 8, 1),
            "axis_max_value": Decimal("16000"),
        }
        contracts = [
            {
                "status": "Open",
                "underlying": "XSP",
                "kind": "Put",
                "opened": date(2026, 2, 1),
                "expiry": date(2026, 7, 17),
                "current_value": Decimal("120"),
                "strike": "500",
                "opened_label": "01-02-2026",
                "expiry_label": "17-07-2026",
            },
            {
                "status": "Open",
                "underlying": "XSP",
                "kind": "Put",
                "opened": date(2026, 3, 1),
                "expiry": date(2026, 6, 19),
                "current_value": Decimal("300"),
                "strike": "480",
                "opened_label": "01-03-2026",
                "expiry_label": "19-06-2026",
            },
        ]

        lanes = _build_xsp_put_lanes(contracts, portfolio_chart)

        self.assertEqual([lane["label"] for lane in lanes], ["XSP Put 480", "XSP Put 500"])
        self.assertEqual(lanes[0]["rank"], 42.373)
        self.assertEqual(lanes[1]["rank"], 51.575)
        self.assertEqual(lanes[0]["value_label"], "€ 300")
        self.assertEqual(
            lanes[0]["axis_ticks"],
            [
                {"label": "€ 20.000", "y": 0.0},
                {"label": "€ 2.000", "y": 23.246},
                {"label": "€ 200", "y": 46.45},
                {"label": "€ 20", "y": 69.258},
                {"label": "€ 2", "y": 88.907},
                {"label": "€ 0", "y": 100.0},
            ],
        )

    def test_builds_income_chart_inside_portfolio_period(self):
        portfolio_chart = {
            "available": True,
            "start_date": date(2026, 1, 1),
            "end_date": date(2026, 7, 1),
        }
        monthly = {
            (2026, 1): Decimal("100"),
            (2026, 3): Decimal("-50"),
            (2026, 8): Decimal("999"),
        }

        chart = _build_income_chart(monthly, portfolio_chart)

        self.assertTrue(chart["available"])
        self.assertEqual(chart["max_label"], "+€ 100")
        self.assertEqual(chart["min_label"], "−€ 100")
        self.assertEqual([bar["value_label"] for bar in chart["bars"]], ["+€ 100", "−€ 50"])
        self.assertEqual([bar["result_class"] for bar in chart["bars"]], ["positive", "negative"])

    def test_builds_strike_target_from_xsp_market_value(self):
        target = _build_strike_target(
            {
                "available": True,
                "label": "S&P 500",
                "value_label": "6.141,02",
                "xsp_value": "614.102",
                "xsp_value_label": "614,10",
                "date_label": "26-06-2026",
            },
            Decimal("30"),
        )

        self.assertTrue(target["available"])
        self.assertEqual(target["strike_label"], "XSP 425")
        self.assertEqual(target["percent_label"], "30%")
        self.assertEqual(target["raw_strike"], "429.8714")

    def test_builds_tail_hedge_status_cards(self):
        contracts = [
            {
                "status": "Open",
                "underlying": "XSP",
                "kind": "Put",
                "expiry": date(2026, 7, 17),
                "opened": date(2026, 6, 1),
                "current_value": Decimal("42"),
                "cashflow": Decimal("-100"),
                "premium_paid": Decimal("100"),
            },
            {
                "status": "Gesloten",
                "underlying": "XSP",
                "kind": "Put",
                "expiry": date(2026, 1, 17),
                "opened": date(2026, 1, 1),
                "current_value": Decimal(),
                "cashflow": Decimal("-180"),
                "premium_paid": Decimal("180"),
            },
        ]
        portfolio_chart = {"latest_raw_value": Decimal("10000")}
        portfolio_snapshots = [
            {"date": date(2025, 7, 1), "value": Decimal("10000")},
            {"date": date(2026, 6, 1), "value": Decimal("10000")},
        ]
        hedge_renewal = {"date_label": "19-06-2026"}
        strike_target = {"available": True, "strike_label": "XSP 425"}

        status = _build_tail_hedge_status(
            contracts,
            portfolio_chart,
            portfolio_snapshots,
            hedge_renewal,
            strike_target,
            Decimal("0.4"),
            today=date(2026, 6, 7),
        )

        self.assertTrue(status["available"])
        self.assertEqual([card["label"] for card in status["cards"]], ["Hedge at risk", "12m budget", "Actie"])
        self.assertEqual(status["cards"][0]["value"], "0,42%")
        self.assertEqual(status["cards"][0]["gauge"]["position"], 52.5)
        self.assertEqual(status["cards"][0]["gauge"]["label"], "0,4%")
        self.assertIn("Doelzone 0,30%-0,50%", status["cards"][0]["chips"])
        self.assertEqual(status["cards"][1]["value"], "49,58%")
        self.assertEqual(status["cards"][1]["gauge"]["position"], 24.792)
        self.assertEqual(status["cards"][1]["gauge"]["label"], "100%")
        self.assertIn("€ 238 / € 480", status["cards"][1]["chips"])
        self.assertEqual(status["cards"][2]["value"], "Roll over 12 dagen")
        self.assertEqual(status["cards"][2]["gauge"]["position"], 57.143)
        self.assertEqual(status["cards"][2]["gauge"]["label"], "roll")
        self.assertIn("Koop € 40", status["cards"][2]["chips"])
        self.assertIn("XSP 425", status["cards"][2]["chips"])

    def test_builds_hedge_renewal_marker_from_latest_xsp_put_expiry(self):
        portfolio_chart = {
            "available": True,
            "start_date": date(2026, 1, 1),
            "end_date": date(2026, 8, 1),
        }
        contracts = [
            {
                "status": "Open",
                "underlying": "XSP",
                "kind": "Put",
                "expiry": date(2026, 7, 17),
                "expiry_label": "17-07-2026",
            },
            {
                "status": "Open",
                "underlying": "XSP",
                "kind": "Put",
                "expiry": date(2026, 6, 19),
                "expiry_label": "19-06-2026",
            },
        ]

        marker = _build_hedge_renewal_marker(contracts, portfolio_chart, 4)

        self.assertTrue(marker["available"])
        self.assertEqual(marker["date_label"], "19-06-2026")
        self.assertEqual(marker["short_date_label"], "19-6")
        self.assertEqual(marker["weeks"], 4)
        self.assertTrue(any(control["active"] for control in marker["controls"]))

    def test_options_route_can_hide_xsp_puts(self):
        with TemporaryDirectory() as directory:
            app = create_app({"TESTING": True, "UPLOAD_FOLDER": Path(directory)})
            with patch("portfolio_dashboard.app.build_options_dashboard", return_value={"available": False}) as build:
                response = app.test_client().get("/options?xsp_puts=off&renewal=off&income=on&strike=off&hedge_weeks=6&strike_pct=35&hedge_budget_pct=0.6")

        self.assertEqual(response.status_code, 200)
        self.assertFalse(build.call_args.kwargs["show_xsp_puts"])
        self.assertFalse(build.call_args.kwargs["show_hedge_renewal"])
        self.assertTrue(build.call_args.kwargs["show_income"])
        self.assertFalse(build.call_args.kwargs["show_strike_target"])
        self.assertEqual(build.call_args.kwargs["hedge_renewal_weeks"], 6)
        self.assertEqual(build.call_args.kwargs["strike_target_percent"], Decimal("35"))
        self.assertEqual(build.call_args.kwargs["hedge_budget_percent"], Decimal("0.6"))

    def test_refresh_market_data_redirects_back_to_current_options_view(self):
        app = create_app({"TESTING": True})
        with patch(
            "portfolio_dashboard.app.load_market_snapshot",
            return_value={
                "available": True,
                "stale": False,
                "value_label": "6.141,02",
                "date_label": "26-06-2026",
            },
        ) as refresh:
            response = app.test_client().post(
                "/refresh-market-data",
                data={
                    "period": "custom",
                    "start": "2026-01",
                    "end": "2026-12",
                    "xsp_puts": "off",
                    "renewal": "on",
                    "income": "on",
                    "strike": "on",
                    "hedge_weeks": "6",
                    "strike_pct": "35",
                    "hedge_budget_pct": "0.6",
                },
            )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(refresh.call_args.args, ("spx",))
        self.assertTrue(refresh.call_args.kwargs["refresh"])
        self.assertIn("period=custom", response.location)
        self.assertIn("strike_pct=35", response.location)
        self.assertIn("hedge_budget_pct=0.6", response.location)
        self.assertIn("xsp_puts=off", response.location)

    def test_refresh_market_data_warns_when_live_refresh_falls_back_to_cache(self):
        app = create_app({"TESTING": True})
        with patch(
            "portfolio_dashboard.app.load_market_snapshot",
            return_value={
                "available": True,
                "stale": True,
                "value_label": "6.100,00",
                "date_label": "25-06-2026",
            },
        ):
            response = app.test_client().post("/refresh-market-data", follow_redirects=False)

        self.assertEqual(response.status_code, 302)


if __name__ == "__main__":
    unittest.main()
