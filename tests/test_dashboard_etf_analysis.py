from __future__ import annotations

import unittest
from unittest.mock import patch

from portfolio_dashboard.dashboard import _etf_analysis
from portfolio_dashboard.etf_profiles import holding_identity


class DashboardEtfAnalysisTest(unittest.TestCase):
    def test_alphabet_share_classes_share_one_identity(self):
        self.assertEqual(holding_identity("Alphabet, Inc. A"), ("alphabet", "Alphabet Inc."))
        self.assertEqual(holding_identity("Alphabet, Inc. C"), ("alphabet", "Alphabet Inc."))

    def test_top_holdings_are_rebuilt_after_merging_alphabet_share_classes(self):
        profile = {
            "name": "Test ETF",
            "as_of": "31-05-2026",
            "source": "https://example.test",
            "regions": {"North America": 100},
            "sectors": {"Technology": 100},
            "top_holdings": {
                "NVIDIA Corp.": 10,
                "Apple": 9,
                "Microsoft": 8,
                "Amazon.com, Inc.": 7,
                "Broadcom Inc.": 6,
                "Meta Platforms": 5,
                "Alphabet, Inc. A": 3,
                "Alphabet, Inc. C": 2,
                "Tesla": 4,
                "Berkshire Hathaway": 3.5,
                "JPMorgan Chase": 2.5,
            },
        }
        rows = [["Test ETF", "TESTISIN0001", "", "", "", "", "1000"]]

        with patch("portfolio_dashboard.dashboard.load_etf_profiles", return_value={"TESTISIN0001": profile}):
            analysis = _etf_analysis(rows)

        labels = [item["label"] for item in analysis["top_holdings"]]
        alphabet = next(item for item in analysis["top_holdings"] if item["label"] == "Alphabet Inc.")

        self.assertEqual(len(labels), 10)
        self.assertIn("JPMorgan Chase", labels)
        self.assertNotIn("Alphabet, Inc. A", labels)
        self.assertNotIn("Alphabet, Inc. C", labels)
        self.assertEqual(f"{alphabet['percent']:.0f}%", "5%")


if __name__ == "__main__":
    unittest.main()
