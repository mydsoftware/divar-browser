from __future__ import annotations
import json
import tempfile
import unittest
from pathlib import Path
from fastapi.testclient import TestClient
from webapp.api import create_app

class WebUiApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.client = TestClient(create_app(self.root), base_url="http://127.0.0.1:8765")

    def tearDown(self):
        self.client.close()
        self.tmp.cleanup()

    def test_home_and_static_assets_are_served(self):
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn('dir="rtl"', page.text)
        self.assertEqual(self.client.get("/static/app.css").status_code, 200)
        self.assertEqual(self.client.get("/static/app.js").status_code, 200)

    def test_profile_lifecycle_isolated_from_legacy_manifest(self):
        legacy = self.root / "profiles.json"
        legacy.write_text(json.dumps({"version": 1, "active_profile_id": "default",
            "profiles": [{"id": "default", "name": "Legacy", "data_dir": ".", "config_path": "config.json", "legacy": True}]}), encoding="utf-8")
        created = self.client.post("/api/profiles", json={"name": "مشاور املاک"})
        self.assertEqual(created.status_code, 201, created.text)
        profile_id = created.json()["id"]
        self.assertTrue((self.root / "profiles" / profile_id / "config.json").is_file())
        self.assertEqual(self.client.patch("/api/profiles/" + profile_id, json={"name": "دفتر دوم"}).json()["name"], "دفتر دوم")
        self.assertEqual(self.client.post("/api/profiles/" + profile_id + "/active").status_code, 200)
        self.assertEqual(self.client.get("/api/profiles").json()["active_profile_id"], profile_id)
        self.assertEqual(self.client.delete("/api/profiles/" + profile_id).status_code, 200)
        self.assertTrue(legacy.is_file())
        self.assertEqual(self.client.delete("/api/profiles/default").status_code, 400)

    def test_categories_report_missing_city_catalog_without_fabrication(self):
        result = self.client.get("/api/categories").json()
        self.assertIn("real_estate", result["registry"])
        self.assertFalse(result["catalog"]["available"])
        self.assertEqual(result["catalog"]["node_count"], 0)

    def test_results_and_exports_are_profile_scoped(self):
        profile = self.client.post("/api/profiles", json={"name": "نتایج"}).json()
        paths = self.client.app.state.job_manager.paths.profile(profile["id"])
        paths.details.parent.mkdir(parents=True, exist_ok=True)
        paths.details.write_text('{"ad_id":"a1","title":"آپارتمان"}\n{"ad_id":"a2","title":"خانه"}\n', encoding="utf-8")
        result = self.client.get("/api/results", params={"profile_id": profile["id"], "limit": 1})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["total"], 2)
        self.assertEqual(result.json()["items"][0]["ad_id"], "a2")
        self.assertEqual(self.client.get("/api/exports/jsonl", params={"profile_id": profile["id"]}).status_code, 200)
        self.assertEqual(self.client.get("/api/exports/excel", params={"profile_id": profile["id"]}).status_code, 404)

    def test_unknown_profile_and_path_traversal_are_rejected(self):
        self.assertEqual(self.client.get("/api/results", params={"profile_id": "../outside"}).status_code, 404)
        self.assertEqual(self.client.post("/api/jobs", json={"group_url":"https://divar.ir/s/dezful","profile_id":"../escape"}).status_code, 404)

if __name__ == "__main__":
    unittest.main()
