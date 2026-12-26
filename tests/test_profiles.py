import json
import tempfile
import unittest
from pathlib import Path

from profiles import ProfileStore, ProfileStoreError


DEFAULTS = {
    "group_url": "https://divar.ir/s/dezful/buy-residential",
    "message": "سلام",
    "profile_dir": "chrome_profile",
    "max_ads_per_run": 10,
    "max_scrolls": 100,
    "delay_seconds": 8,
}


class ProfileStoreTests(unittest.TestCase):
    def test_first_run_adopts_existing_legacy_profile_without_moving_data(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            legacy_chrome = root / "chrome_profile"
            legacy_chrome.mkdir()
            (legacy_chrome / "marker.txt").write_text("existing session", encoding="utf-8")
            (root / "config.json").write_text(
                json.dumps({"message": "پیام قدیمی", "profile_dir": "chrome_profile"}),
                encoding="utf-8",
            )
            (root / "divar_assistant.db").write_bytes(b"legacy database")

            store = ProfileStore(root, DEFAULTS)
            config = store.load_config()

            self.assertEqual(store.active_profile_id, "default")
            self.assertEqual(config["message"], "پیام قدیمی")
            self.assertEqual(Path(config["_profile_dir"]), legacy_chrome)
            self.assertEqual(Path(config["_db_path"]), root / "divar_assistant.db")
            self.assertTrue((legacy_chrome / "marker.txt").exists())
            self.assertEqual((root / "divar_assistant.db").read_bytes(), b"legacy database")

    def test_two_profiles_have_distinct_paths_for_every_mutable_resource(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = ProfileStore(Path(temp_dir), DEFAULTS)
            first = store.create("فروش")
            second = store.create("خرید")
            a = store.load_config(first["id"])
            b = store.load_config(second["id"])

            keys = (
                "_profile_dir", "_db_path", "_extracted_ids_file",
                "_authorized_ad_ids_file", "_diagnostics_dir", "_config_path",
            )
            for key in keys:
                with self.subTest(path=key):
                    self.assertNotEqual(a[key], b[key])

    def test_profile_settings_are_saved_and_loaded_independently(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = ProfileStore(Path(temp_dir), DEFAULTS)
            first = store.create("اول")
            second = store.create("دوم")
            config = store.load_config(first["id"])
            config["message"] = "پیام پروفایل اول"
            config["group_url"] = "https://divar.ir/s/dezful/first"
            store.save_config(first["id"], config)

            self.assertEqual(store.load_config(first["id"])["message"], "پیام پروفایل اول")
            self.assertEqual(store.load_config(second["id"])["message"], DEFAULTS["message"])
            saved = json.loads(Path(config["_config_path"]).read_text(encoding="utf-8"))
            self.assertFalse(any(key.startswith("_") for key in saved))

    def test_active_profile_persists_across_store_instances(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            store = ProfileStore(root, DEFAULTS)
            profile = store.create("دوم")
            store.set_active(profile["id"])
            reopened = ProfileStore(root, DEFAULTS)
            self.assertEqual(reopened.active_profile_id, profile["id"])

    def test_rename_changes_only_profile_metadata(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = ProfileStore(Path(temp_dir), DEFAULTS)
            profile = store.create("نام اول")
            config_before = store.load_config(profile["id"])["_config_path"]
            store.rename(profile["id"], "نام دوم")
            renamed = store.get_profile(profile["id"])
            self.assertEqual(renamed["name"], "نام دوم")
            self.assertEqual(store.load_config(profile["id"])["_config_path"], config_before)

    def test_default_profile_cannot_be_deleted(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = ProfileStore(Path(temp_dir), DEFAULTS)
            with self.assertRaises(ProfileStoreError):
                store.delete("default")

    def test_delete_removes_only_selected_profile_data(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = ProfileStore(Path(temp_dir), DEFAULTS)
            first = store.create("اول")
            second = store.create("دوم")
            first_dir = Path(store.load_config(first["id"])["_profile_dir"]).parent
            second_dir = Path(store.load_config(second["id"])["_profile_dir"]).parent
            (first_dir / "private.txt").write_text("private", encoding="utf-8")

            store.delete(first["id"])

            self.assertFalse(first_dir.exists())
            self.assertTrue(second_dir.exists())
            self.assertEqual(store.get_profile(second["id"])["id"], second["id"])

    def test_manifest_rejects_path_traversal(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "profiles.json").write_text(json.dumps({
                "version": 1,
                "active_profile_id": "default",
                "profiles": [{
                    "id": "default",
                    "name": "پیش‌فرض",
                    "data_dir": "../outside",
                    "config_path": "config.json",
                    "legacy": True,
                }],
            }), encoding="utf-8")
            with self.assertRaises(ProfileStoreError):
                ProfileStore(root, DEFAULTS)

    def test_legacy_profile_preserves_custom_absolute_chrome_directory(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir) / "app"
            root.mkdir()
            external_chrome = Path(temp_dir) / "existing_chrome_session"
            external_chrome.mkdir()
            (root / "config.json").write_text(json.dumps({
                "profile_dir": str(external_chrome),
            }), encoding="utf-8")
            store = ProfileStore(root, DEFAULTS)
            config = store.load_config()
            self.assertEqual(Path(config["_profile_dir"]), external_chrome)

    def test_manifest_rejects_shared_profile_data_directory(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "profiles.json").write_text(json.dumps({
                "version": 1,
                "active_profile_id": "default",
                "profiles": [
                    {
                        "id": "default",
                        "name": "پیش‌فرض",
                        "data_dir": ".",
                        "config_path": "config.json",
                        "legacy": True,
                    },
                    {
                        "id": "p-second",
                        "name": "دوم",
                        "data_dir": ".",
                        "config_path": "config.json",
                        "legacy": False,
                    },
                ],
            }), encoding="utf-8")
            with self.assertRaises(ProfileStoreError):
                ProfileStore(root, DEFAULTS)

    def test_profile_id_is_unique_and_safe_for_filesystem(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = ProfileStore(Path(temp_dir), DEFAULTS)
            first = store.create("یک")
            second = store.create("دو")
            self.assertNotEqual(first["id"], second["id"])
            self.assertRegex(first["id"], r"^p-[a-f0-9]{12}$")
            self.assertNotIn("/", first["id"])


    def test_detail_export_path_is_isolated_and_not_persisted_as_runtime_config(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            store = ProfileStore(root, DEFAULTS)
            default_config = store.load_config()
            default_path = Path(default_config["_extracted_details_file"])
            self.assertEqual(default_path, root / "extracted_ad_details.jsonl")

            profile = store.create("پروفایل دوم")
            second_config = store.load_config(profile["id"])
            second_path = Path(second_config["_extracted_details_file"])
            self.assertEqual(
                second_path,
                root / "user_data" / "profiles" / profile["id"] / "extracted_ad_details.jsonl",
            )
            self.assertNotEqual(default_path, second_path)

            store.save_config(profile["id"], second_config)
            saved = json.loads(Path(profile["config_path"]).read_text(encoding="utf-8"))
            self.assertNotIn("_extracted_details_file", saved)

if __name__ == "__main__":
    unittest.main()
