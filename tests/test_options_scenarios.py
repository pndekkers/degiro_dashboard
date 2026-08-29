from __future__ import annotations

from datetime import date
from decimal import Decimal
import unittest
from unittest.mock import patch

from portfolio_dashboard.app import create_app
from portfolio_dashboard.options_scenarios import (
    OptionInputs,
    black_scholes_put_delta,
    black_scholes_put_price,
    build_options_scenario_dashboard,
)


class OptionsScenarioValuationTest(unittest.TestCase):
    def test_black_scholes_put_price_matches_reference_value(self):
        price = black_scholes_put_price(
            OptionInputs(
                spot=100,
                strike=100,
                dte=365,
                implied_volatility=0.20,
                risk_free_rate=0.05,
                dividend_yield=0,
            )
        )

        self.assertAlmostEqual(price, 5.57, places=2)

    def test_black_scholes_put_delta_matches_reference_value(self):
        delta = black_scholes_put_delta(
            OptionInputs(
                spot=100,
                strike=100,
                dte=365,
                implied_volatility=0.20,
                risk_free_rate=0.05,
                dividend_yield=0,
            )
        )

        self.assertAlmostEqual(delta, -0.36, places=2)

    @patch("portfolio_dashboard.options_scenarios.load_market_snapshot", return_value={"available": False})
    def test_builds_single_put_scenario_matrix(self, _market):
        dashboard = build_options_scenario_dashboard(
            spot=Decimal("600"),
            strike_percent=Decimal("20"),
            dte=90,
            implied_volatility_percent=Decimal("25"),
            stress_implied_volatility_percent=Decimal("45"),
            risk_free_rate_percent=Decimal("4"),
            dividend_yield_percent=Decimal("1.5"),
            portfolio_value=Decimal("100000"),
            monthly_budget_percent=Decimal("0.4"),
            crash_day=30,
            roll_dte=30,
            today=date(2026, 6, 29),
        )

        self.assertEqual(dashboard["summary"]["strike_label"], "XSP 480")
        self.assertEqual(dashboard["summary"]["expiry_label"], "27-09-2026")
        self.assertEqual(dashboard["summary"]["actual_dte_label"], "90 DTE")
        self.assertEqual(dashboard["summary"]["premium_label"], "$0.84")
        self.assertEqual(dashboard["summary"]["contract_premium_label"], "$83.69")
        self.assertEqual(dashboard["summary"]["delta_label"], "-0.028")
        self.assertEqual(dashboard["summary"]["delta_check_label"], "Binnen band")
        self.assertEqual(dashboard["summary"]["renewal_label"], "29-07-2026")
        self.assertEqual(dashboard["sizing"]["cycle_budget_label"], "$400")
        self.assertEqual(dashboard["sizing"]["contract_count_label"], "4")
        self.assertEqual(dashboard["sizing"]["total_premium_label"], "$334.76")
        self.assertEqual(dashboard["matrix"]["columns"], ["Vandaag", "Na 30d", "Na 60d", "Na 90d"])
        self.assertEqual(
            [row["iv_label"] for row in dashboard["matrix"]["rows"]],
            ["IV 25%", "IV 45%", "IV 50%", "IV 55%", "IV 60%"],
        )
        self.assertEqual(dashboard["matrix"]["rows"][3]["move"], "-30%")
        self.assertEqual(dashboard["matrix"]["rows"][3]["portfolio_loss_label"], "$30000")
        self.assertEqual(dashboard["matrix"]["rows"][3]["cells"][-1]["value"], "$60")
        self.assertEqual(dashboard["matrix"]["rows"][3]["cells"][-1]["class"], "positive")
        self.assertEqual(dashboard["matrix"]["rows"][3]["cells"][-1]["return_label"], "+7069%")
        self.assertEqual(dashboard["matrix"]["rows"][3]["cells"][-1]["total_net"], "+$23665")
        self.assertEqual(dashboard["matrix"]["rows"][3]["cells"][-1]["coverage_label"], "+79%")
        self.assertEqual(dashboard["comparison"]["elapsed_label"], "na 30 dagen")
        self.assertEqual(dashboard["comparison"]["profile"]["label"], "Robuust")
        self.assertEqual([profile["key"] for profile in dashboard["comparison"]["profiles"]], ["robust", "balanced", "crash"])
        self.assertEqual([row["strike_detail_label"] for row in dashboard["comparison"]["rows"]], ["20% OTM", "25% OTM", "30% OTM", "35% OTM", "40% OTM"])
        self.assertEqual(sum(1 for row in dashboard["comparison"]["rows"] if row["is_best"]), 1)
        self.assertTrue(dashboard["comparison"]["rows"][0]["is_best"])
        self.assertEqual(dashboard["comparison"]["rows"][0]["score_label"], "+87%")
        self.assertIn("coverage_label", dashboard["comparison"]["rows"][0]["down_20"])
        self.assertIn("coverage_label", dashboard["comparison"]["rows"][0]["down_30"])
        self.assertEqual(dashboard["inputs"]["roll_mode"], "days")
        self.assertEqual(dashboard["inputs"]["roll_days"], 30)
        self.assertEqual(dashboard["roll_simulation"]["cycle_count_label"], "13")
        self.assertEqual(dashboard["roll_simulation"]["cycle_days_label"], "Elke 30 dagen")
        self.assertEqual(dashboard["roll_simulation"]["total_planned_premium_label"], "$3885.69")
        self.assertEqual(dashboard["roll_simulation"]["cycles"][0]["buy_date_label"], "29-06-2026")
        self.assertEqual(dashboard["roll_simulation"]["cycles"][0]["renewal_date_label"], "29-07-2026")
        self.assertEqual(dashboard["roll_simulation"]["cycles"][0]["expiry_date_label"], "16-10-2026")
        self.assertEqual(dashboard["roll_simulation"]["cycles"][0]["actual_dte"], 109)
        self.assertEqual(
            [scenario["label"] for scenario in dashboard["roll_simulation"]["scenarios"]],
            [
                "-30% na 7 dagen",
                "-30% na 14 dagen",
                "-30% na 30 dagen",
                "-30% na 60 dagen",
                "-30% na 90 dagen",
                "-40% na 30 dagen",
            ],
        )
        self.assertEqual(dashboard["roll_simulation"]["bleed_control"]["label"], "-30% langzaam in 12 maanden")
        self.assertEqual(
            [scenario["iv_label"] for scenario in dashboard["roll_simulation"]["scenarios"][:3]],
            ["IV 62.67%", "IV 60.33%", "IV 55%"],
        )
        self.assertEqual(dashboard["optimizer"]["total_count_label"], "120")
        self.assertEqual(len(dashboard["optimizer"]["rows"]), 12)
        self.assertTrue(dashboard["optimizer"]["rows"][0]["is_best"])
        self.assertIn("score_label", dashboard["optimizer"]["rows"][0])
        self.assertIn("delta_label", dashboard["optimizer"]["rows"][0])
        self.assertIn("delta_check_label", dashboard["optimizer"]["rows"][0])
        self.assertIn("remaining_dte_label", dashboard["optimizer"]["rows"][0])
        self.assertIn("roll_check_label", dashboard["optimizer"]["rows"][0])
        self.assertEqual(dashboard["heatmap"]["drawdown_count_label"], "10")
        self.assertEqual(dashboard["heatmap"]["dte_count_label"], "6")
        self.assertEqual(dashboard["heatmap"]["columns"][0]["label"], "15 DTE")
        self.assertEqual(dashboard["heatmap"]["columns"][1]["label"], "30 DTE")
        self.assertEqual(dashboard["heatmap"]["assumptions"][0]["label"], "Crashscenario")
        self.assertEqual(dashboard["heatmap"]["rows"][0]["label"], "-5%")
        self.assertIn("coverage_label", dashboard["heatmap"]["rows"][0]["cells"][0])
        self.assertIn("net_label", dashboard["heatmap"]["rows"][0]["cells"][0])
        self.assertEqual(dashboard["target_crash"]["target_label"], "-25% tot -30% / 30d")
        self.assertIn("strategy_label", dashboard["target_crash"]["best"])
        self.assertIn("down_25_net_label", dashboard["target_crash"]["best"])
        self.assertIn("down_30_net_label", dashboard["target_crash"]["best"])
        self.assertLessEqual(len(dashboard["target_crash"]["rows"]), 5)
        self.assertFalse(dashboard["option_chain"]["has_input"])

    @patch("portfolio_dashboard.options_scenarios.load_market_snapshot", return_value={"available": False})
    def test_imports_option_chain_text_and_ranks_contracts(self, _market):
        chain_text = """
        XSP 515 21AUG26 0,32 0,24 0,32
        Cum. vol. 5 Bied Vol. 10 Laat Vol. 10
        XSP 520 21AUG26 0,54 0,25 0,33
        XSP 525 21AUG26 0,36 0,27 0,35
        XSP 563 21AUG26 10,39 0,43 0,50
        """
        dashboard = build_options_scenario_dashboard(
            spot=Decimal("750.18"),
            strike_percent=Decimal("30"),
            dte=60,
            implied_volatility_percent=Decimal("44"),
            stress_implied_volatility_percent=Decimal("45"),
            portfolio_value=Decimal("100000"),
            monthly_budget_percent=Decimal("0.3"),
            crash_day=30,
            option_chain_text=chain_text,
            today=date(2026, 7, 24),
        )

        self.assertTrue(dashboard["option_chain"]["has_input"])
        self.assertEqual(dashboard["option_chain"]["parsed_count_label"], "4")
        self.assertIn("series_label", dashboard["option_chain"]["best"])
        self.assertIn("IV ", dashboard["option_chain"]["best"]["iv_label"])
        self.assertIn("delta_label", dashboard["option_chain"]["best"])
        self.assertIn("efficiency_label", dashboard["option_chain"]["best"])
        self.assertEqual(dashboard["option_chain"]["interpreted_rows"][0]["mid_label"], "$0.28")
        self.assertLessEqual(len(dashboard["option_chain"]["rows"]), 8)
        self.assertTrue(dashboard["option_chain"]["heatmap"]["has_rows"])
        self.assertEqual(dashboard["option_chain"]["heatmap"]["columns"][0]["label"], "-10%")
        self.assertEqual(dashboard["option_chain"]["heatmap"]["columns"][-1]["label"], "-40%")
        self.assertEqual(len(dashboard["option_chain"]["heatmap"]["rows"]), 4)
        self.assertEqual(dashboard["option_chain"]["heatmap"]["rows"][0]["series_label"], "XSP 515 21AUG26")
        self.assertIn("contracten", dashboard["option_chain"]["heatmap"]["rows"][0]["meta_label"])
        self.assertEqual(len(dashboard["option_chain"]["heatmap"]["rows"][0]["cells"]), 7)
        self.assertIn("coverage_label", dashboard["option_chain"]["heatmap"]["rows"][0]["cells"][0])
        self.assertTrue(any(cell["is_best"] for row in dashboard["option_chain"]["heatmap"]["rows"] for cell in row["cells"]))
        self.assertTrue(dashboard["option_chain"]["map"]["has_points"])
        self.assertEqual(dashboard["option_chain"]["map"]["columns"][0]["label"], "10 DTE")
        self.assertEqual(dashboard["option_chain"]["map"]["columns"][-1]["label"], "90 DTE")
        self.assertEqual(dashboard["option_chain"]["map"]["rows"][0]["label"], "-5%")
        self.assertEqual(dashboard["option_chain"]["map"]["rows"][-1]["label"], "-40%")
        self.assertTrue(any(not cell["is_empty"] for row in dashboard["option_chain"]["map"]["rows"] for cell in row["cells"]))
        self.assertEqual(dashboard["option_chain"]["map"]["x_axis_label"], "DTE bij aankoop")
        explained_cells = [
            cell
            for row in dashboard["option_chain"]["map"]["rows"]
            for cell in row["cells"]
            if not cell["is_empty"]
        ]
        self.assertIn("primary_reason", explained_cells[0])
        self.assertRegex(explained_cells[0]["expiry_label"], r"^\d{2}[A-Z]{3}$")
        self.assertTrue(explained_cells[0]["reason_labels"])
        self.assertTrue(dashboard["option_chain"]["map"]["has_highlights"])
        self.assertIn("primary_reason", dashboard["option_chain"]["map"]["highlights"][0])
        winning_series = [
            cell["series_label"]
            for row in dashboard["option_chain"]["map"]["rows"]
            for cell in row["cells"]
            if not cell["is_empty"]
        ]
        self.assertLess(len(set(winning_series)), len(winning_series))
        winning_titles = [
            cell["title"]
            for row in dashboard["option_chain"]["map"]["rows"]
            for cell in row["cells"]
            if not cell["is_empty"]
        ]
        self.assertTrue(any("DTE bij aankoop" in title for title in winning_titles))

    @patch("portfolio_dashboard.options_scenarios.load_market_snapshot", return_value={"available": False})
    def test_imports_stacked_degiro_option_chain_text(self, _market):
        chain_text = """
        XSP 360 21AUG26
        XSP 365 21AUG26
        XSP 370 21AUG26
        Laatst	Bied	Laat
        0,15
        Cum. vol. —
        0,01
        Bied Vol. 10
        0,09
        Laat Vol. 10
        —
        Cum. vol. —
        0,02
        Bied Vol. 10
        0,09
        Laat Vol. 10
        0,27
        Cum. vol. —
        0,02
        Bied Vol. 10
        0,09
        Laat Vol. 10
        """
        dashboard = build_options_scenario_dashboard(
            spot=Decimal("750.18"),
            implied_volatility_percent=Decimal("44"),
            portfolio_value=Decimal("100000"),
            monthly_budget_percent=Decimal("0.3"),
            option_chain_text=chain_text,
            today=date(2026, 7, 24),
        )

        self.assertEqual(dashboard["option_chain"]["parsed_count_label"], "3")
        contracts = dashboard["option_chain"]["contracts"]
        self.assertEqual(contracts[0]["series_label"], "XSP 360 21AUG26")
        self.assertEqual(contracts[0]["bid"], Decimal("0.01"))
        self.assertEqual(contracts[0]["ask"], Decimal("0.09"))
        self.assertIsNone(contracts[1]["last"])
        self.assertTrue(dashboard["option_chain"]["heatmap"]["has_rows"])

    @patch("portfolio_dashboard.options_scenarios.load_market_snapshot", return_value={"available": False})
    def test_imports_barchart_put_csv_and_ignores_calls(self, _market):
        chain_text = """Symbol,Symbol,Strike,"Exp Date",Latest,Theor.,IV,Delta,Gamma,Theta,Vega,Rho,Volume,"Open Int",Vol/OI,"ITM Prob",Type,DTE,"Exp Type","Last Trade","30D His Vol","Earnings Date~","Dividend Date",Released~,"IV Rank","Avg IV"
$XSP|20260831|525.00C,$XSP,525.00,08/31/26,205.00,205.00,18.00%,0.9990,0.0000,0.0000,0.0000,0.0000,0,4,0.00,100.00%,Call,60,weekly,N/A,14.46%,N/A,N/A,--,24.02%,13.91%
$XSP|20260831|525.00P,$XSP,525.00,08/31/26,0.54,0.33,41.64%,-0.0123,0.0001,-0.0142,0.0331,-0.0045,0,38,0.00,0.54%,Put,60,weekly,07/01/26,14.46%,N/A,N/A,--,24.02%,13.91%
$XSP|20260831|530.00P,$XSP,530.00,08/31/26,0.61,0.36,40.10%,-0.0140,0.0001,-0.0142,0.0331,-0.0045,0,40,0.00,0.60%,Put,60,weekly,07/01/26,14.46%,N/A,N/A,--,24.02%,13.91%
"""

        dashboard = build_options_scenario_dashboard(
            spot=Decimal("740.72"),
            strike_percent=Decimal("30"),
            dte=60,
            implied_volatility_percent=Decimal("44"),
            stress_implied_volatility_percent=Decimal("45"),
            portfolio_value=Decimal("100000"),
            monthly_budget_percent=Decimal("0.3"),
            crash_day=21,
            option_chain_text=chain_text,
            today=date(2026, 7, 5),
        )

        contracts = dashboard["option_chain"]["contracts"]
        self.assertEqual(dashboard["option_chain"]["parsed_count_label"], "2")
        self.assertEqual(contracts[0]["series_label"], "XSP 525 31AUG26")
        self.assertEqual(contracts[0]["mid"], Decimal("0.33"))
        self.assertEqual(contracts[0]["bid"], Decimal("0.33"))
        self.assertEqual(contracts[0]["ask"], Decimal("0.33"))
        self.assertEqual(contracts[0]["iv"], Decimal("41.64"))
        self.assertEqual(contracts[0]["delta"], Decimal("-0.0123"))
        self.assertEqual(contracts[0]["theta"], Decimal("-0.0142"))
        self.assertEqual(contracts[0]["vega"], Decimal("0.0331"))
        self.assertEqual(contracts[0]["gamma"], Decimal("0.0001"))
        self.assertEqual(contracts[0]["dte"], 60)
        self.assertIn("theta -0.0142", dashboard["option_chain"]["rows"][0]["greeks_label"])
        self.assertEqual(dashboard["option_chain"]["interpreted_rows"][0]["source_label"], "Barchart modelprijs")
        self.assertIn("Barchart CSV-regels", dashboard["option_chain"]["note"])

    @patch("portfolio_dashboard.options_scenarios.load_market_snapshot", return_value={"available": False})
    def test_imports_barchart_csv_with_expiry_only_in_filename(self, _market):
        chain_text = """Strike,Latest,Theor.,IV,Delta,Gamma,Theta,Vega,Rho,Volume,"Open Int",Vol/OI,"ITM Prob",Type,"Last Trade"
520.00,0.00,0.00,0.00%,0.0000,0.0000,0.0000,0.0000,0.0000,0,7,0.00,100.00%,Call,N/A
520.00,0.54,0.33,41.64%,-0.0123,0.0001,-0.0142,0.0331,-0.0045,0,38,0.00,0.54%,Put,07/01/26
525.00,0.61,0.36,40.10%,-0.0140,0.0001,-0.0142,0.0331,-0.0045,0,40,0.00,0.60%,Put,07/01/26
"""

        dashboard = build_options_scenario_dashboard(
            spot=Decimal("740.72"),
            portfolio_value=Decimal("100000"),
            monthly_budget_percent=Decimal("0.3"),
            option_chain_text=chain_text,
            option_chain_filename="$xsp-volatility-greeks-exp-2026-08-21-show-all-07-06-2026.csv",
            today=date(2026, 7, 6),
        )

        contracts = dashboard["option_chain"]["contracts"]
        self.assertEqual(dashboard["option_chain"]["parsed_count_label"], "2")
        self.assertEqual(contracts[0]["series_label"], "XSP 520 21AUG26")
        self.assertEqual(contracts[0]["expiry"], date(2026, 8, 21))
        self.assertEqual(contracts[0]["dte"], 46)
        self.assertEqual(contracts[0]["mid"], Decimal("0.33"))
        self.assertEqual(contracts[0]["iv"], Decimal("41.64"))
        self.assertEqual(contracts[0]["delta"], Decimal("-0.0123"))

    @patch("portfolio_dashboard.options_scenarios.load_market_snapshot", return_value={"available": False})
    def test_imports_barchart_csv_with_bom_and_short_rows(self, _market):
        chain_text = """\ufeffStrike,Latest,Theor.,Type
520.00,0.54,0.33,Put
short,row
525.00,0.61,0.36,Put
530.00,200.00,200.00,Call
"""

        dashboard = build_options_scenario_dashboard(
            spot=Decimal("740.72"),
            portfolio_value=Decimal("100000"),
            monthly_budget_percent=Decimal("0.3"),
            option_chain_text=chain_text,
            option_chain_filename="$xsp-volatility-greeks-exp-2026-08-21-show-all-07-06-2026.csv",
            today=date(2026, 7, 6),
        )

        contracts = dashboard["option_chain"]["contracts"]
        self.assertEqual(dashboard["option_chain"]["parsed_count_label"], "2")
        self.assertEqual([contract["series_label"] for contract in contracts], ["XSP 520 21AUG26", "XSP 525 21AUG26"])
        self.assertEqual([contract["dte"] for contract in contracts], [46, 46])

    @patch("portfolio_dashboard.options_scenarios.load_market_snapshot", return_value={"available": False})
    def test_imports_multiple_barchart_csv_blocks(self, _market):
        chain_text = """# filename: $xsp-volatility-greeks-exp-2026-08-21-show-all-07-06-2026.csv
Strike,Latest,Theor.,IV,Delta,Gamma,Theta,Vega,Rho,Volume,"Open Int",Vol/OI,"ITM Prob",Type,"Last Trade"
520.00,0.54,0.33,41.64%,-0.0123,0.0001,-0.0142,0.0331,-0.0045,0,38,0.00,0.54%,Put,07/01/26

# filename: $xsp-volatility-greeks-exp-2026-08-31-show-all-07-06-2026.csv
Symbol,Symbol,Strike,"Exp Date",Latest,Theor.,IV,Delta,Gamma,Theta,Vega,Rho,Volume,"Open Int",Vol/OI,"ITM Prob",Type,DTE,"Exp Type","Last Trade","30D His Vol","Earnings Date~","Dividend Date",Released~,"IV Rank","Avg IV"
$XSP|20260831|525.00C,$XSP,525.00,08/31/26,205.00,205.00,18.00%,0.9990,0.0000,0.0000,0.0000,0.0000,0,4,0.00,100.00%,Call,56,weekly,N/A,14.46%,N/A,N/A,--,24.02%,13.91%
$XSP|20260831|525.00P,$XSP,525.00,08/31/26,0.54,0.33,41.64%,-0.0123,0.0001,-0.0142,0.0331,-0.0045,0,38,0.00,0.54%,Put,56,weekly,07/01/26,14.46%,N/A,N/A,--,24.02%,13.91%
"""

        dashboard = build_options_scenario_dashboard(
            spot=Decimal("740.72"),
            portfolio_value=Decimal("100000"),
            monthly_budget_percent=Decimal("0.3"),
            option_chain_text=chain_text,
            today=date(2026, 7, 6),
        )

        contracts = dashboard["option_chain"]["contracts"]
        self.assertEqual(dashboard["option_chain"]["parsed_count_label"], "2")
        self.assertEqual([contract["series_label"] for contract in contracts], ["XSP 520 21AUG26", "XSP 525 31AUG26"])
        self.assertEqual([contract["dte"] for contract in contracts], [46, 56])
        self.assertTrue(dashboard["option_chain"]["map"]["has_points"])

    @patch("portfolio_dashboard.options_scenarios.load_market_snapshot", return_value={"available": False})
    def test_option_chain_score_mode_can_prioritize_convexity(self, _market):
        chain_text = """
        XSP 525 21AUG26 0,54 0,25 0,38
        XSP 600 21AUG26 0,80 0,70 0,82
        XSP 700 21SEP26 0,45 0,40 0,50
        """

        compromise = build_options_scenario_dashboard(
            spot=Decimal("748.32"),
            portfolio_value=Decimal("100000"),
            monthly_budget_percent=Decimal("0.4"),
            option_chain_text=chain_text,
            chain_score_mode="compromise",
            today=date(2026, 7, 5),
        )
        convexity = build_options_scenario_dashboard(
            spot=Decimal("748.32"),
            portfolio_value=Decimal("100000"),
            monthly_budget_percent=Decimal("0.4"),
            option_chain_text=chain_text,
            chain_score_mode="convexity",
            today=date(2026, 7, 5),
        )

        self.assertEqual(compromise["option_chain"]["best"]["series_label"], "XSP 600 21AUG26")
        self.assertEqual(convexity["inputs"]["chain_score_mode"], "convexity")
        self.assertEqual(convexity["option_chain"]["best"]["series_label"], "XSP 700 21SEP26")
        self.assertEqual(convexity["option_chain"]["valid_count_label"], "3")

    @patch("portfolio_dashboard.options_scenarios.load_market_snapshot", return_value={"available": False})
    def test_option_chain_custom_score_weights_are_preserved(self, _market):
        dashboard = build_options_scenario_dashboard(
            spot=Decimal("748.32"),
            option_chain_text="XSP 700 21SEP26 0,45 0,40 0,50",
            chain_score_mode="custom",
            chain_weight_coverage=Decimal("2.5"),
            chain_weight_payout=Decimal("1.5"),
            chain_weight_efficiency=Decimal("4"),
            chain_weight_overhedge=Decimal("0.2"),
            chain_weight_quality=Decimal("0.4"),
            today=date(2026, 7, 5),
        )

        self.assertEqual(dashboard["inputs"]["chain_score_mode"], "custom")
        self.assertEqual(dashboard["inputs"]["chain_weight_coverage"], "2.5")
        self.assertEqual(dashboard["inputs"]["chain_weight_payout"], "1.5")
        self.assertEqual(dashboard["inputs"]["chain_weight_efficiency"], "4")
        self.assertEqual(dashboard["inputs"]["chain_weight_overhedge"], "0.2")
        self.assertEqual(dashboard["inputs"]["chain_weight_quality"], "0.4")
        self.assertTrue(dashboard["option_chain"]["has_rows"])

    @patch("portfolio_dashboard.options_scenarios.load_market_snapshot", return_value={"available": False})
    def test_uses_custom_optimizer_ranges(self, _market):
        dashboard = build_options_scenario_dashboard(
            spot=Decimal("600"),
            strike_percent=Decimal("20"),
            dte=90,
            implied_volatility_percent=Decimal("25"),
            optimizer_strike_min=Decimal("25"),
            optimizer_strike_max=Decimal("35"),
            optimizer_strike_step=Decimal("5"),
            optimizer_dte_min=45,
            optimizer_dte_max=75,
            optimizer_dte_step=15,
            optimizer_roll_min=21,
            optimizer_roll_max=35,
            optimizer_roll_step=7,
            today=date(2026, 6, 29),
        )

        self.assertEqual(dashboard["inputs"]["optimizer_strike_min"], "25")
        self.assertEqual(dashboard["inputs"]["optimizer_strike_max"], "35")
        self.assertEqual(dashboard["inputs"]["optimizer_dte_min"], 45)
        self.assertEqual(dashboard["inputs"]["optimizer_roll_max"], 35)
        self.assertEqual(dashboard["optimizer"]["total_count_label"], "27")
        self.assertEqual(dashboard["optimizer"]["evaluated_count_label"], "27")
        self.assertFalse(dashboard["optimizer"]["is_limited"])
        self.assertIn("bleed-", dashboard["optimizer"]["score_label"])

    @patch("portfolio_dashboard.options_scenarios.load_market_snapshot", return_value={"available": False})
    def test_uses_delta_preset_for_band(self, _market):
        dashboard = build_options_scenario_dashboard(
            spot=Decimal("600"),
            strike_percent=Decimal("20"),
            dte=90,
            implied_volatility_percent=Decimal("25"),
            delta_preset="robust",
            today=date(2026, 6, 29),
        )

        self.assertEqual(dashboard["inputs"]["delta_preset"], "robust")
        self.assertEqual(dashboard["inputs"]["delta_min"], "-0.060")
        self.assertEqual(dashboard["inputs"]["delta_max"], "-0.010")
        self.assertEqual(dashboard["summary"]["delta_check_label"], "Binnen band")

    @patch("portfolio_dashboard.options_scenarios.load_market_snapshot", return_value={"available": False})
    def test_optimizer_flags_late_rolls(self, _market):
        dashboard = build_options_scenario_dashboard(
            spot=Decimal("750.18"),
            strike_percent=Decimal("33.3"),
            dte=60,
            implied_volatility_percent=Decimal("44"),
            optimizer_strike_min=Decimal("35"),
            optimizer_strike_max=Decimal("35"),
            optimizer_strike_step=Decimal("5"),
            optimizer_dte_min=45,
            optimizer_dte_max=45,
            optimizer_dte_step=15,
            optimizer_roll_min=42,
            optimizer_roll_max=42,
            optimizer_roll_step=7,
            optimizer_valid_only=False,
            today=date(2026, 7, 2),
        )

        row = dashboard["optimizer"]["rows"][0]
        self.assertEqual(row["strategy_label"], "34.68% OTM · 45 DTE · 42d")
        self.assertEqual(row["remaining_dte_label"], "3 DTE")
        self.assertEqual(row["roll_check_label"], "Laat")
        self.assertEqual(row["roll_check_class"], "negative")

    @patch("portfolio_dashboard.options_scenarios.load_market_snapshot", return_value={"available": False})
    def test_optimizer_filters_invalid_candidates_by_default(self, _market):
        dashboard = build_options_scenario_dashboard(
            spot=Decimal("750.18"),
            strike_percent=Decimal("33.3"),
            dte=60,
            implied_volatility_percent=Decimal("44"),
            optimizer_strike_min=Decimal("35"),
            optimizer_strike_max=Decimal("35"),
            optimizer_strike_step=Decimal("5"),
            optimizer_dte_min=45,
            optimizer_dte_max=45,
            optimizer_dte_step=15,
            optimizer_roll_min=42,
            optimizer_roll_max=42,
            optimizer_roll_step=7,
            today=date(2026, 7, 2),
        )

        self.assertEqual(dashboard["optimizer"]["rows"], [])
        self.assertTrue(dashboard["optimizer"]["valid_only"])
        self.assertEqual(dashboard["optimizer"]["valid_count_label"], "0")

    @patch("portfolio_dashboard.options_scenarios.load_market_snapshot", return_value={"available": False})
    def test_uses_custom_roll_scenario_assumptions(self, _market):
        dashboard = build_options_scenario_dashboard(
            spot=Decimal("600"),
            strike_percent=Decimal("20"),
            dte=90,
            implied_volatility_percent=Decimal("25"),
            crash_day=45,
            slow_bear_move_percent=Decimal("40"),
            slow_bear_months=6,
            today=date(2026, 6, 29),
        )

        self.assertEqual(dashboard["inputs"]["crash_day"], 45)
        self.assertEqual(dashboard["inputs"]["slow_bear_move_pct"], "40")
        self.assertEqual(dashboard["inputs"]["slow_bear_months"], 6)
        self.assertEqual(
            [scenario["label"] for scenario in dashboard["roll_simulation"]["scenarios"]],
            [
                "-40% na 7 dagen",
                "-40% na 14 dagen",
                "-40% na 30 dagen",
                "-40% na 45 dagen",
                "-40% na 60 dagen",
                "-40% na 90 dagen",
            ],
        )
        self.assertEqual(dashboard["roll_simulation"]["bleed_control"]["label"], "-40% langzaam in 6 maanden")

    @patch("portfolio_dashboard.options_scenarios.load_market_snapshot", return_value={"available": False})
    def test_single_option_uses_exact_dte_while_rolls_use_monthly_expiry(self, _market):
        dashboard = build_options_scenario_dashboard(
            spot=Decimal("600"),
            strike_percent=Decimal("20"),
            dte=60,
            implied_volatility_percent=Decimal("25"),
            roll_dte=30,
            today=date(2026, 6, 29),
        )

        self.assertEqual(dashboard["inputs"]["dte"], 60)
        self.assertEqual(dashboard["summary"]["expiry_label"], "28-08-2026")
        self.assertEqual(dashboard["summary"]["actual_dte_label"], "60 DTE")
        self.assertEqual(dashboard["roll_simulation"]["cycles"][0]["expiry_date_label"], "18-09-2026")
        self.assertEqual(dashboard["roll_simulation"]["cycles"][0]["actual_dte"], 81)
        self.assertEqual(dashboard["roll_simulation"]["cycles"][0]["renewal_date_label"], "29-07-2026")

    @patch("portfolio_dashboard.options_scenarios.load_market_snapshot", return_value={"available": False})
    def test_roll_simulation_can_use_remaining_dte_mode(self, _market):
        dashboard = build_options_scenario_dashboard(
            spot=Decimal("600"),
            strike_percent=Decimal("20"),
            dte=60,
            implied_volatility_percent=Decimal("25"),
            roll_dte=30,
            roll_mode="dte",
            today=date(2026, 6, 29),
        )

        self.assertEqual(dashboard["inputs"]["roll_mode"], "dte")
        self.assertEqual(dashboard["roll_simulation"]["cycle_days_label"], "Bij resterende DTE")
        self.assertEqual(dashboard["roll_simulation"]["cycles"][0]["renewal_date_label"], "19-08-2026")

    @patch("portfolio_dashboard.options_scenarios.load_market_snapshot", return_value={"available": False})
    def test_roll_simulation_accepts_custom_day_rhythm(self, _market):
        dashboard = build_options_scenario_dashboard(
            spot=Decimal("600"),
            strike_percent=Decimal("20"),
            dte=60,
            implied_volatility_percent=Decimal("25"),
            roll_days=21,
            today=date(2026, 6, 29),
        )

        self.assertEqual(dashboard["inputs"]["roll_mode"], "days")
        self.assertEqual(dashboard["inputs"]["roll_days"], 21)
        self.assertEqual(dashboard["roll_simulation"]["cycle_days_label"], "Elke 21 dagen")
        self.assertEqual(dashboard["roll_simulation"]["cycles"][0]["renewal_date_label"], "20-07-2026")

    @patch("portfolio_dashboard.options_scenarios.load_market_snapshot", return_value={"available": False})
    def test_legacy_roll_day_presets_map_to_custom_day_rhythm(self, _market):
        dashboard = build_options_scenario_dashboard(
            spot=Decimal("600"),
            strike_percent=Decimal("20"),
            dte=60,
            implied_volatility_percent=Decimal("25"),
            roll_mode="days_28",
            today=date(2026, 6, 29),
        )

        self.assertEqual(dashboard["inputs"]["roll_mode"], "days")
        self.assertEqual(dashboard["inputs"]["roll_days"], 28)
        self.assertEqual(dashboard["roll_simulation"]["cycle_days_label"], "Elke 28 dagen")
        self.assertEqual(dashboard["roll_simulation"]["cycles"][0]["renewal_date_label"], "27-07-2026")

    @patch("portfolio_dashboard.options_scenarios.load_market_snapshot", return_value={"available": False})
    def test_uses_selected_score_profile(self, _market):
        dashboard = build_options_scenario_dashboard(
            spot=Decimal("600"),
            strike_percent=Decimal("20"),
            dte=90,
            implied_volatility_percent=Decimal("25"),
            score_profile="crash",
            today=date(2026, 6, 29),
        )

        self.assertEqual(dashboard["inputs"]["score_profile"], "crash")
        self.assertEqual(dashboard["comparison"]["profile"]["label"], "Crash-only")
        self.assertIn("-40% 60", dashboard["comparison"]["profile"]["weights_label"])

    @patch("portfolio_dashboard.options_scenarios.load_market_snapshot", return_value={"available": False})
    def test_tiny_premium_is_not_displayed_as_zero(self, _market):
        dashboard = build_options_scenario_dashboard(
            spot=Decimal("740"),
            strike_percent=Decimal("30"),
            dte=60,
            implied_volatility_percent=Decimal("18.8"),
            risk_free_rate_percent=Decimal("4"),
            dividend_yield_percent=Decimal("1.5"),
            roll_dte=30,
            today=date(2026, 6, 29),
        )

        self.assertEqual(dashboard["summary"]["strike_label"], "XSP 520")
        self.assertEqual(dashboard["summary"]["premium_label"], "<$0.01")
        self.assertEqual(dashboard["summary"]["contract_premium_label"], "<$0.01")

    @patch("portfolio_dashboard.options_scenarios.load_market_snapshot", return_value={"available": False})
    def test_uses_exact_strike_and_derives_otm_percent(self, _market):
        dashboard = build_options_scenario_dashboard(
            spot=Decimal("740.49"),
            strike_mode="strike",
            strike=Decimal("525"),
            strike_percent=Decimal("30"),
            dte=53,
            implied_volatility_percent=Decimal("41.64"),
            risk_free_rate_percent=Decimal("4"),
            dividend_yield_percent=Decimal("1.5"),
            roll_dte=30,
            today=date(2026, 6, 29),
        )

        self.assertEqual(dashboard["inputs"]["strike_mode"], "strike")
        self.assertEqual(dashboard["inputs"]["strike"], "525")
        self.assertEqual(dashboard["inputs"]["strike_pct"], "29.1")
        self.assertEqual(dashboard["summary"]["strike_label"], "XSP 525")
        self.assertEqual(dashboard["summary"]["strike_detail_label"], "29.1% OTM")

    @patch("portfolio_dashboard.options_scenarios.load_market_snapshot", return_value={"available": False})
    def test_options_scenarios_route_redirects_to_chains(self, _market):
        app = create_app({"TESTING": True})

        response = app.test_client().get("/options/scenarios?spot=600&strike_mode=strike&strike=525&strike_pct=20&dte=90&iv_pct=25")

        self.assertEqual(response.status_code, 302)
        self.assertIn("/options/chains?", response.headers["Location"])

    @patch("portfolio_dashboard.options_scenarios.load_market_snapshot", return_value={"available": False})
    def test_options_chains_route_renders_clean_import_view(self, _market):
        app = create_app({"TESTING": True})

        response = app.test_client().get("/options/chains?spot=600&strike_mode=strike&strike=525&strike_pct=20&dte=90&iv_pct=25")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Option chain invoer", response.data)
        self.assertIn(b">Heatmap</a>", response.data)
        self.assertIn(b"aria-current=\"page\">Option Chains</a>", response.data)
        self.assertIn(b"/options/heatmap", response.data)
        self.assertIn(b"Chain tekst", response.data)
        self.assertIn(b"Stress IV", response.data)
        self.assertIn(b"Aannames en filters", response.data)
        self.assertIn(b"Crash-only", response.data)
        self.assertIn(b"name=\"optimizer_strike_min\"", response.data)
        self.assertIn(b"Crashduur", response.data)
        self.assertIn(b"Analyseer chain", response.data)
        self.assertIn(b"Delta-band", response.data)
        self.assertIn(b"name=\"roll_days\"", response.data)
        self.assertIn(b">DTE</span>", response.data)
        self.assertNotIn(b"Strategie heatmap", response.data)
        self.assertNotIn(b"Waarde per scenario", response.data)
        self.assertNotIn(b"Geplande cycli", response.data)

    @patch("portfolio_dashboard.options_scenarios.load_market_snapshot", return_value={"available": False})
    def test_options_scenarios_route_shows_interpreted_chain_feedback(self, _market):
        app = create_app({"TESTING": True})
        future_expiry = f"21AUG{(date.today().year + 1) % 100:02d}"

        response = app.test_client().post(
            "/options/chains",
            data={
                "spot": "750.18",
                "iv_pct": "44",
                "portfolio_value": "100000",
                "monthly_budget_pct": "0.3",
                "option_chain_text": f"XSP 525 {future_expiry} 0,36 0,27 0,35",
            },
            follow_redirects=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Geinterpreteerde input", response.data)
        self.assertIn(b"Open heatmap", response.data)
        self.assertIn(f"XSP 525 {future_expiry}".encode(), response.data)
        self.assertIn(b"mid", response.data)
        self.assertNotIn(b"option_chain_text=XSP", response.data)

    @patch("portfolio_dashboard.options_scenarios.load_market_snapshot", return_value={"available": False})
    def test_options_heatmap_route_renders_clean_decision_view(self, _market):
        app = create_app({"TESTING": True})
        client = app.test_client()
        future_expiry = f"21AUG{(date.today().year + 1) % 100:02d}"

        chain_response = client.post(
            "/options/chains",
            data={
                "spot": "750.18",
                "iv_pct": "44",
                "portfolio_value": "100000",
                "monthly_budget_pct": "0.3",
                "option_chain_text": f"XSP 525 {future_expiry} 0,36 0,27 0,35",
            },
        )
        chain_query = chain_response.headers["Location"].split("?", 1)[1]

        response = client.get(f"/options/heatmap?{chain_query}")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Heatmap instellen", response.data)
        self.assertIn(b"Modelaannames", response.data)
        self.assertIn(b"aria-current=\"page\">Heatmap</a>", response.data)
        self.assertIn(b">Option Chains</a>", response.data)
        self.assertIn(b"Rollmodus", response.data)
        self.assertIn(b"Scenario-resultaat map", response.data)
        self.assertIn(b"Best in class", response.data)
        self.assertIn(b"Diagnose: chain per drawdown", response.data)
        self.assertIn(b"Put / aantal", response.data)
        self.assertIn(b"Groene rand", response.data)
        self.assertIn(f"XSP 525 {future_expiry}".encode(), response.data)
        self.assertNotIn(b"name=\"option_chain_text\"", response.data)
        self.assertNotIn(b"Waarom wint deze?", response.data)
        self.assertNotIn(b"Scenario waardering", response.data)
        self.assertNotIn(b"Geinterpreteerde input", response.data)

    @patch("portfolio_dashboard.options_scenarios.load_market_snapshot", return_value={"available": False})
    def test_options_heatmap_route_shows_empty_state_without_chain(self, _market):
        app = create_app({"TESTING": True})

        response = app.test_client().get("/options/heatmap")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Nog geen option chain geladen", response.data)
        self.assertIn(b"Option chain laden", response.data)

    @patch("portfolio_dashboard.options_scenarios.load_market_snapshot", return_value={"available": False})
    def test_calculate_button_preserves_exact_strike_mode(self, _market):
        app = create_app({"TESTING": True})

        response = app.test_client().get("/options/chains?spot=740.72&strike_mode=strike&strike=525&strike_pct=29.8&dte=60&iv_pct=41")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b'name="strike_mode" type="hidden" value="strike"', response.data)
        self.assertIn(b'name="strike_pct" type="hidden" value="29.12"', response.data)
        self.assertIn(b'name="strike" type="hidden" value="525"', response.data)


if __name__ == "__main__":
    unittest.main()
