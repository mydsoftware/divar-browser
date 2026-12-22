import tempfile
import unittest
from pathlib import Path

from core import ads, settings
from database.history import HistoryRepository
from messaging import consent


class ModularCoreTests(unittest.TestCase):
    def test_settings_service_round_trips_without_runtime_keys(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "nested" / "config.json"
            values = {**settings.DEFAULT_CONFIG, "message": "پیام مستقل", "_db_path": "/private/history.db"}
            settings.write_config(values, path)
            loaded = settings.read_config(path)
            self.assertEqual(loaded["message"], "پیام مستقل")
            self.assertNotIn("_db_path", loaded)

    def test_domain_url_and_collection_rules_are_independent(self):
        self.assertTrue(ads.valid_ad("https://divar.ir/v/abc"))
        self.assertFalse(ads.valid_ad("https://example.com/v/abc"))
        self.assertEqual(ads.identifier("https://divar.ir/v/abc/"), "abc")
        self.assertEqual(ads.parse_collection_limit("50"), 50)
        self.assertEqual(
            ads.collect_unique_ad_urls(
                ["https://divar.ir/v/a", "https://divar.ir/v/a?from=feed",
                 "https://divar.ir/v/b"],
                limit=2,
            ),
            ["https://divar.ir/v/a", "https://divar.ir/v/b"],
        )

    def test_consent_repository_requires_explicit_confirmation_and_is_profile_scoped(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            extracted = root / "profile-a" / "extracted.txt"
            allowed_a = root / "profile-a" / "allowed.txt"
            allowed_b = root / "profile-b" / "allowed.txt"
            extracted.parent.mkdir(parents=True)
            extracted.write_text("ad-1" + chr(10) + "ad-2" + chr(10), encoding="utf-8")
            self.assertFalse(consent.create_authorized_from_extracted(
                confirmed=False, extracted_path=extracted, authorized_path=allowed_a
            ))
            self.assertTrue(consent.create_authorized_from_extracted(
                confirmed=True, extracted_path=extracted, authorized_path=allowed_a
            ))
            self.assertEqual(consent.authorized_ad_ids(allowed_a), {"ad-1", "ad-2"})
            self.assertEqual(consent.authorized_ad_ids(allowed_b), set())

    def test_history_repository_keeps_profile_databases_separate(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            first = HistoryRepository(root / "a" / "history.db")
            second = HistoryRepository(root / "b" / "history.db")
            try:
                first.save("https://divar.ir/v/ad-1", "send_clicked")
                self.assertTrue(first.exists("ad-1"))
                self.assertFalse(second.exists("ad-1"))
            finally:
                first.close()
                second.close()


if __name__ == "__main__":
    unittest.main()
