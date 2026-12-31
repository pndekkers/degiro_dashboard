from __future__ import annotations

import json
import unittest
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory

from portfolio_dashboard.etf_profiles import (
    ETF_PROFILES,
    FACTSHEET_URLS,
    _enhance_countries_from_factsheet,
    _enhance_sectors_from_factsheet,
    _factsheet_url,
    _is_better_country_breakdown,
    _justetf_load_more_url,
    _keep_better_cached_countries,
    _keep_better_cached_sectors,
    _normalise_profile,
    _parse_breakdown,
    _parse_factsheet_country_breakdown,
    _parse_factsheet_sector_breakdown,
    _parse_justetf_rows,
    load_etf_profiles,
    refresh_etf_profiles,
)


class EtfProfilesTest(unittest.TestCase):
    def test_curated_profiles_limit_other_to_official_residuals(self):
        tdiv = ETF_PROFILES["NL0011683594"]
        vwrl = ETF_PROFILES["IE00B3RBWM25"]

        self.assertNotIn("Other", tdiv["countries"])
        self.assertEqual(tdiv["sectors"]["Other"], 0.4)
        self.assertEqual(vwrl["countries"]["Other"], 5.51)

    def test_stale_cache_cannot_restore_a_larger_other_bucket(self):
        with TemporaryDirectory() as directory:
            cache_path = Path(directory) / "etf_profiles.json"
            cache_path.write_text(
                json.dumps(
                    {
                        "profiles": {
                            "NL0011683594": {
                                "countries": {"United States": 50, "Other": 50},
                                "sectors": {"Financial Services": 70, "Other": 30},
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            with patch("portfolio_dashboard.etf_profiles.CACHE_PATH", cache_path):
                profile = load_etf_profiles()["NL0011683594"]

        self.assertNotIn("Other", profile["countries"])
        self.assertEqual(profile["sectors"]["Other"], 0.4)

    def test_breakdown_continues_after_show_more(self):
        lines = [
            "Countries",
            "United States",
            "55.0%",
            "Show more",
            "Japan",
            "7.5%",
            "United Kingdom",
            "4.0%",
            "Show less",
            "Other",
            "33.5%",
            "Sectors",
        ]

        self.assertEqual(
            _parse_breakdown(lines, "Countries"),
            {
                "United States": 55.0,
                "Japan": 7.5,
                "United Kingdom": 4.0,
                "Other": 33.5,
            },
        )

    def test_factsheet_country_breakdown_parses_more_detailed_countries(self):
        text = """
        Country Breakdown
        United States 23.21%
        United Kingdom 10.82%
        France 9.78%
        Switzerland 9.74%
        Canada 6.94%
        Germany 6.76%
        Japan 6.50%
        Australia 6.18%
        Other/Cash 20.07%
        Fund Description
        """

        self.assertEqual(
            _parse_factsheet_country_breakdown(text),
            {
                "United States": 23.21,
                "United Kingdom": 10.82,
                "France": 9.78,
                "Switzerland": 9.74,
                "Canada": 6.94,
                "Germany": 6.76,
                "Japan": 6.50,
                "Australia": 6.18,
                "Other": 20.07,
            },
        )

    def test_vanguard_market_allocation_is_parsed_from_factsheet(self):
        text = """
        Weighted exposure
        Information Technology 38.6%
        Source: Vanguard
        Market allocation
        United States 61.2% Japan 5.8 United Kingdom 3.7 Canada 3.1
        France 2.7 Switzerland 2.6 Germany 2.2 Australia 1.9
        Taiwan 1.8 India 1.4 Other 13.6%
        Glossary for ETF attributes
        """

        self.assertEqual(
            _parse_factsheet_country_breakdown(text),
            {
                "United States": 61.2,
                "Japan": 5.8,
                "United Kingdom": 3.7,
                "Canada": 3.1,
                "France": 2.7,
                "Switzerland": 2.6,
                "Germany": 2.2,
                "Australia": 1.9,
                "Taiwan": 1.8,
                "India": 1.4,
                "Other": 13.6,
            },
        )

    def test_vanguard_market_allocation_accepts_korea_alias(self):
        text = """
        Market allocation
        United States 60.0% Japan 6.0 Korea 2.0 United Kingdom 3.0
        Canada 3.0 France 3.0 Switzerland 3.0 Germany 3.0
        Australia 2.0 Taiwan 2.0 Other 13.0%
        Glossary
        """

        self.assertEqual(_parse_factsheet_country_breakdown(text)["South Korea"], 2.0)

    def test_vanguard_market_allocation_derives_missing_other_bucket(self):
        text = """
        Weighted exposure Technology
        Source: VanguardMarket allocation United States
        United States 61.8 %
        Japan 5.8
        Taiwan 3.3
        United Kingdom 3.2
        Canada 2.9  Korea 2.9%
          China 2.7
          Switzerland 2.0
          France 2.0
          Germany 1.9
        Glossary for ETF attributes
        """

        self.assertEqual(
            _parse_factsheet_country_breakdown(text),
            {
                "United States": 61.8,
                "Japan": 5.8,
                "Taiwan": 3.3,
                "United Kingdom": 3.2,
                "Canada": 2.9,
                "South Korea": 2.9,
                "China": 2.7,
                "Switzerland": 2.0,
                "France": 2.0,
                "Germany": 1.9,
                "Other": 11.5,
            },
        )

    def test_vanguard_weighted_exposure_parses_full_sector_breakdown(self):
        text = """
        Weighted exposure Technology
        Technology 35.3 %
        Financials 14.4
        Industrials 12.4
        Consumer Discretionary 11.5
        Health Care 7.4
        Energy 4.0Consumer Staples 3.8%
        Telecommunications 3.5
        Basic Materials 3.4
        Utilities 2.6
        Real Estate 1.8
        Source: VanguardMarket allocation United States
        """

        self.assertEqual(
            _parse_factsheet_sector_breakdown(text),
            {
                "Technology": 35.3,
                "Financial Services": 14.4,
                "Industrials": 12.4,
                "Consumer Cyclical": 11.5,
                "Healthcare": 7.4,
                "Energy": 4.0,
                "Consumer Defensive": 3.8,
                "Communication Services": 3.5,
                "Basic Materials": 3.4,
                "Utilities": 2.6,
                "Real Estate": 1.8,
            },
        )

    def test_factsheet_sector_breakdown_derives_missing_other_bucket(self):
        text = """
        Sector Breakdown
        Financials 31.38%
        Energy 20.48%
        Health Care 9.07%
        Telecommunication 8.66%
        Fund Description
        """

        self.assertEqual(
            _parse_factsheet_sector_breakdown(text),
            {
                "Financial Services": 31.38,
                "Energy": 20.48,
                "Healthcare": 9.07,
                "Communication Services": 8.66,
                "Other": 30.41,
            },
        )

    def test_vanguard_single_country_market_allocation_deduplicates_label(self):
        text = """
        Source: Vanguard
        Market allocationUnited States United States 100.0%
        Glossary for ETF attributes
        """

        self.assertEqual(_parse_factsheet_country_breakdown(text), {"United States": 100.0})

    def test_factsheet_breakdown_is_better_when_other_shrinks(self):
        current = {"United States": 24.17, "France": 10.16, "United Kingdom": 9.29, "Germany": 6.89, "Other": 49.49}
        candidate = {
            "United States": 23.21,
            "United Kingdom": 10.82,
            "France": 9.78,
            "Switzerland": 9.74,
            "Canada": 6.94,
            "Germany": 6.76,
            "Japan": 6.50,
            "Australia": 6.18,
            "Other": 20.07,
        }

        self.assertTrue(_is_better_country_breakdown(current, candidate))

    def test_factsheet_breakdown_can_be_better_with_same_number_of_labels(self):
        current = {"United States": 94.54, "Ireland": 1.46, "Other": 4.0}
        candidate = {"United States": 100.0}

        self.assertTrue(_is_better_country_breakdown(current, candidate))

    def test_vwrl_uses_static_factsheet_fallback_when_page_link_is_missing(self):
        parsed = {
            "countries": {
                "United States": 56.99,
                "Japan": 5.63,
                "Taiwan": 2.89,
                "United Kingdom": 2.85,
                "Other": 31.64,
            }
        }
        factsheet_text = """
        Market allocation
        United States 56.99% Japan 5.63 Taiwan 2.89 United Kingdom 2.85
        Canada 2.80 France 2.65 Switzerland 2.55 Germany 2.25
        Australia 1.80 India 1.40 Other 18.19%
        Glossary
        """

        with patch("portfolio_dashboard.etf_profiles._fetch_url_bytes", return_value=b"pdf") as fetch:
            with patch("portfolio_dashboard.etf_profiles._pdf_text", return_value=factsheet_text):
                _enhance_countries_from_factsheet("IE00B3RBWM25", "", parsed, 15)

        fetch.assert_called_once()
        self.assertEqual(fetch.call_args.args[0], FACTSHEET_URLS["IE00B3RBWM25"])
        self.assertEqual(parsed["countries"]["Canada"], 2.80)
        self.assertEqual(parsed["regions"]["North America"], 59.79)
        self.assertEqual(parsed["country_source"], FACTSHEET_URLS["IE00B3RBWM25"])

    def test_vusa_uses_static_factsheet_fallback_for_sectors(self):
        parsed = {
            "sectors": {
                "Technology": 35.6,
                "Communication Services": 10.95,
                "Consumer Cyclical": 10.04,
                "Financial Services": 9.68,
                "Other": 33.73,
            }
        }
        factsheet_text = """
        Weighted exposure Information Technology
        Information Technology 38.6 %
        Financials 11.3
        Communication Services 10.4
        Consumer Discretionary 9.7
        Health Care 8.3
        Industrials 8.3Consumer Staples 4.5%
        Energy 3.1
        Utilities 2.1
        Materials 1.8
        Real Estate 1.8
        Source: VanguardMarket allocation United States
        """

        with patch("portfolio_dashboard.etf_profiles._fetch_url_bytes", return_value=b"pdf") as fetch:
            with patch("portfolio_dashboard.etf_profiles._pdf_text", return_value=factsheet_text):
                _enhance_sectors_from_factsheet("IE00B3XXRP09", "", parsed, 15)

        fetch.assert_called_once()
        self.assertEqual(fetch.call_args.args[0], FACTSHEET_URLS["IE00B3XXRP09"])
        self.assertNotIn("Other", parsed["sectors"])
        self.assertEqual(parsed["sectors"]["Technology"], 38.6)
        self.assertEqual(parsed["sector_source"], FACTSHEET_URLS["IE00B3XXRP09"])

    def test_factsheet_url_is_extracted_from_justetf_page(self):
        page = '<a href="https://api.fundinfo.com/document/example/MR_GB_en_NL0011683594_YES_2026-05-31.pdf">Factsheet</a>'

        self.assertEqual(
            _factsheet_url(page),
            "https://api.fundinfo.com/document/example/MR_GB_en_NL0011683594_YES_2026-05-31.pdf",
        )

    def test_justetf_load_more_url_is_extracted_from_wicket_script(self):
        page = 'Wicket.Ajax.ajax({"u":"/uk/etf-profile.html?1-1.0-holdingsSection-countries-loadMoreCountries&isin=IE00B3RBWM25&_wicket=1","c":"id43"});'

        self.assertEqual(
            _justetf_load_more_url(
                page,
                "https://www.justetf.com/uk/etf-profile.html?isin=IE00B3RBWM25",
                "countries",
            ),
            "https://www.justetf.com/uk/etf-profile.html?1-1.0-holdingsSection-countries-loadMoreCountries&isin=IE00B3RBWM25&_wicket=1",
        )

    def test_expanded_justetf_rows_parse_more_than_top_four(self):
        rows = "".join(
            f"""
            <tr data-testid="etf-holdings_countries_row">
              <td data-testid="tl_etf-holdings_countries_value_name">{name}</td>
              <td><span data-testid="tl_etf-holdings_countries_value_percentage">{value}%</span></td>
            </tr>
            """
            for name, value in [
                ("United States", "56.99"),
                ("Japan", "5.63"),
                ("Taiwan", "2.89"),
                ("United Kingdom", "2.85"),
                ("Canada", "2.80"),
                ("France", "2.65"),
                ("Switzerland", "2.55"),
                ("Germany", "2.25"),
                ("Australia", "1.80"),
                ("India", "1.40"),
                ("Other", "18.19"),
            ]
        )

        self.assertEqual(
            _parse_justetf_rows(f"<table>{rows}</table>", "countries"),
            {
                "United States": 56.99,
                "Japan": 5.63,
                "Taiwan": 2.89,
                "United Kingdom": 2.85,
                "Canada": 2.80,
                "France": 2.65,
                "Switzerland": 2.55,
                "Germany": 2.25,
                "Australia": 1.80,
                "India": 1.40,
                "Other": 18.19,
            },
        )

    def test_better_cached_countries_are_not_downgraded(self):
        profile = {
            "country_source": "https://example.test/factsheet.pdf",
            "countries": {
                "United States": 23.21,
                "United Kingdom": 10.82,
                "France": 9.78,
                "Switzerland": 9.74,
                "Canada": 6.94,
                "Germany": 6.76,
                "Japan": 6.50,
                "Australia": 6.18,
                "Other": 20.07,
            },
        }
        parsed = {
            "countries": {
                "United States": 24.17,
                "France": 10.16,
                "United Kingdom": 9.29,
                "Germany": 6.89,
                "Other": 49.49,
            }
        }

        _keep_better_cached_countries(profile, parsed)

        self.assertEqual(parsed["countries"], profile["countries"])
        self.assertEqual(parsed["country_source"], profile["country_source"])

    def test_better_cached_sectors_are_not_downgraded(self):
        profile = {
            "sector_source": "https://example.test/official",
            "sectors": {
                "Financial Services": 42.5,
                "Energy": 12.5,
                "Healthcare": 12.2,
                "Consumer Defensive": 10.5,
                "Communication Services": 8.1,
                "Utilities": 6.9,
                "Consumer Cyclical": 3.1,
                "Industrials": 2.7,
                "Basic Materials": 0.6,
                "Technology": 0.4,
                "Other": 0.4,
            },
        }
        parsed = {
            "sectors": {
                "Financial Services": 42.35,
                "Healthcare": 12.4,
                "Energy": 12.13,
                "Consumer Defensive": 10.87,
                "Other": 22.25,
            }
        }

        _keep_better_cached_sectors(profile, parsed)

        self.assertEqual(parsed["sectors"], profile["sectors"])
        self.assertEqual(parsed["sector_source"], profile["sector_source"])

    def test_profile_top_holdings_consolidate_alphabet_share_classes(self):
        profile = _normalise_profile(
            {
                "name": "VWRL",
                "countries": {"United States": 100},
                "top_holdings": {
                    "NVIDIA Corp.": 4.58,
                    "Alphabet, Inc. A": 2.19,
                    "Alphabet, Inc. C": 1.78,
                    "Apple": 3.83,
                },
            }
        )

        self.assertEqual(profile["top_holdings"]["Alphabet Inc."], 3.97)
        self.assertNotIn("Alphabet, Inc. A", profile["top_holdings"])
        self.assertNotIn("Alphabet, Inc. C", profile["top_holdings"])

    def test_profile_regions_are_rebuilt_from_current_countries(self):
        profile = _normalise_profile(
            {
                "name": "VWRL",
                "countries": {"United States": 60, "Canada": 3, "France": 2, "Other": 35},
                "regions": {"Other": 100},
            }
        )

        self.assertEqual(profile["regions"]["North America"], 63)
        self.assertEqual(profile["regions"]["Europe Developed"], 2)
        self.assertEqual(profile["regions"]["Other"], 35)

    def test_refresh_can_use_factsheet_when_justetf_is_unreachable(self):
        factsheet_text = """
        Weighted exposure Information Technology
        Information Technology 38.6 %
        Financials 11.3
        Communication Services 10.4
        Consumer Discretionary 9.7
        Health Care 8.3
        Industrials 8.3Consumer Staples 4.5%
        Energy 3.1
        Utilities 2.1
        Materials 1.8
        Real Estate 1.8
        Source: VanguardMarket allocation United States
        United States 100.0 %
        Glossary for ETF attributes
        """

        with TemporaryDirectory() as directory:
            upload_dir = Path(directory)
            (upload_dir / "Portfolio_01_06_2026.csv").write_text(
                "Product,Symbool/ISIN,Aantal,Slotkoers,Valuta,Lokale waarde,Waarde in EUR\n"
                "Vanguard S&P 500,IE00B3XXRP09,1,100,EUR,100,100\n",
                encoding="utf-8",
            )
            cache_path = upload_dir / "etf_profiles.json"

            with patch("portfolio_dashboard.etf_profiles.CACHE_PATH", cache_path):
                with patch("portfolio_dashboard.etf_profiles._fetch_justetf_page", side_effect=OSError("offline")):
                    with patch("portfolio_dashboard.etf_profiles._fetch_url_bytes", return_value=b"pdf"):
                        with patch("portfolio_dashboard.etf_profiles._pdf_text", return_value=factsheet_text):
                            result = refresh_etf_profiles(upload_dir)

        self.assertEqual(result["updated"], 1)


if __name__ == "__main__":
    unittest.main()
