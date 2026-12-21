import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import main


class UrlValidationTests(unittest.TestCase):
    def test_accepts_divar_ad_url(self):
        self.assertTrue(main.valid_ad("https://divar.ir/v/abc123"))

    def test_accepts_divar_subdomain_ad_url(self):
        self.assertTrue(main.valid_ad("https://www.divar.ir/v/abc123"))

    def test_rejects_lookalike_domain(self):
        self.assertFalse(main.valid_ad("https://notdivar.ir/v/abc123"))
        self.assertFalse(main.valid_ad("https://divar.ir.example.com/v/abc123"))

    def test_rejects_non_ad_path(self):
        self.assertFalse(main.valid_ad("https://divar.ir/s/dezful/buy-residential"))

    def test_extracts_ad_identifier(self):
        self.assertEqual(main.identifier("https://divar.ir/v/abc123?ref=home"), "abc123")


class CollectionLimitTests(unittest.TestCase):
    def test_default_collection_limit_is_ten(self):
        import json
        config = json.loads((main.ROOT / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(config["max_ads_per_run"], 10)


class HistoryTests(unittest.TestCase):
    def test_only_completed_decisions_are_skipped(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "history.sqlite"
            with patch.object(main, "DB", db_path):
                history = main.History()
                history.save("https://divar.ir/v/error1", "error", "temporary failure")
                self.assertFalse(history.exists("error1"))

                history.save("https://divar.ir/v/sent1", "send_clicked")
                self.assertTrue(history.exists("sent1"))

                history.save("https://divar.ir/v/skip1", "skipped")
                self.assertTrue(history.exists("skip1"))
                history.close()


if __name__ == "__main__":
    unittest.main()
