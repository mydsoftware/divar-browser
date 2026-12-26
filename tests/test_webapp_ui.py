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

    def test_filter_ui_uses_catalog_selection_metadata_not_legacy_static_selects(self):
        static = Path(__file__).parents[1] / "webapp" / "static"
        html = (static / "index.html").read_text(encoding="utf-8")
        script = (static / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="selectedCategory"', html)
        self.assertNotIn('id="category"', html)
        self.assertNotIn('id="subcategory"', html)
        self.assertIn("category_node_id:selectedCategory.id", script)
        self.assertIn("category_breadcrumb:selectedCategory.breadcrumb", script)
        self.assertIn('button.dataset.categoryVerified!=="true"', script)
        self.assertIn('command("run_filter",value)', script)

    def test_filter_worker_extracts_details_after_successful_collection_and_ui_refreshes_results(self):
        root = Path(__file__).parents[1]
        worker = (root / "browser" / "worker.py").read_text(encoding="utf-8")
        script = (root / "webapp" / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn('collected = self.collect(spec["target_count"])', worker)
        self.assertIn('if collected and self.ads', worker)
        self.assertIn('self.extract_details()', worker)
        self.assertIn('["detail_progress","details_stopped","collection_complete","details_complete"].includes(e.kind)', script)
        self.assertIn('activeOperation', script)
        self.assertIn('operationLabel(job.operation_status||"idle")', script)
        self.assertIn('e.kind==="details_started"', script)
        self.assertIn('e.kind==="operation_finished"', script)
        self.assertIn('sessionLabel(job.status)', script)
        self.assertIn('loadResults().catch(()=>{})', script)
        self.assertIn('loadResults().catch(()=>{})},5000)', script)

    def test_job_store_tracks_operation_separately_from_browser_session(self):
        from webapp.jobs import JobStore
        store = JobStore(self.root / "jobs.sqlite3")
        store.create("job-operation-state", {"group_url": "https://divar.ir/s/dezful"})
        initial = store.get("job-operation-state")
        self.assertEqual(initial["status"], "starting")
        self.assertEqual(initial["operation_status"], "idle")
        self.assertIsNone(initial["operation_command"])

        store.update("job-operation-state", "running")
        store.update_operation("job-operation-state", "queued", "run_filter")
        queued = store.get("job-operation-state")
        self.assertEqual(queued["status"], "running")
        self.assertEqual(queued["operation_status"], "queued")
        self.assertEqual(queued["operation_command"], "run_filter")

        store.update_operation("job-operation-state", "running")
        store.update_operation("job-operation-state", "completed")
        completed = store.get("job-operation-state")
        self.assertEqual(completed["status"], "running")
        self.assertEqual(completed["operation_status"], "completed")
        listed = store.list()
        self.assertEqual(listed[0]["operation_status"], "completed")
        self.assertEqual(listed[0]["operation_command"], "run_filter")

    def test_job_store_migrates_existing_database_without_losing_jobs(self):
        import sqlite3
        from webapp.jobs import JobStore
        path = self.root / "legacy-jobs.sqlite3"
        with sqlite3.connect(path) as db:
            db.execute("""
                CREATE TABLE jobs (
                    id TEXT PRIMARY KEY, status TEXT NOT NULL, created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL, config_json TEXT NOT NULL DEFAULT '{}', error TEXT
                )
            """)
            db.execute(
                "INSERT INTO jobs(id,status,created_at,updated_at,config_json,error) VALUES(?,?,?,?,?,?)",
                ("legacy-job", "running", "2026-01-01T00:00:00+00:00",
                 "2026-01-01T00:00:00+00:00", "{}", None),
            )
            db.commit()

        store = JobStore(path)
        migrated = store.get("legacy-job")
        self.assertEqual(migrated["status"], "interrupted")
        self.assertEqual(migrated["operation_status"], "idle")
        self.assertIsNone(migrated["operation_command"])

    def test_job_manager_maps_operation_events_without_ending_browser_session(self):
        from webapp.jobs import JobManager
        manager = JobManager(self.root / "manager", worker_factory=lambda *args: None)
        manager.store.create("job-state-machine", {})
        manager.store.update("job-state-machine", "running")

        manager._apply_operation_event("job-state-machine", "operation_started",
                                       {"command": "run_filter"})
        manager._apply_operation_event("job-state-machine", "collection_complete", 4)
        collected = manager.store.get("job-state-machine")
        self.assertEqual(collected["status"], "running")
        self.assertEqual(collected["operation_status"], "completed")

        manager._apply_operation_event("job-state-machine", "details_started",
                                       {"total": 4})
        manager._apply_operation_event("job-state-machine", "details_complete",
                                       {"records": 4, "errors": 0})
        completed = manager.store.get("job-state-machine")
        self.assertEqual(completed["status"], "running")
        self.assertEqual(completed["operation_status"], "completed")
        self.assertEqual(completed["operation_command"], "run_filter")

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

    def test_categories_load_city_catalog_from_canonical_path(self):
        missing = self.client.get("/api/categories").json()
        self.assertIn("real_estate", missing["registry"])
        self.assertFalse(missing["catalog"]["available"])
        self.assertEqual(missing["catalog"]["node_count"], 0)

        from categories.catalog import save_catalog
        catalog = {
            "schema_version": 1,
            "city": "dezful",
            "complete": True,
            "stopped_reason": None,
            "failures": [],
            "nodes": [{
                "id": "dezful.real-estate",
                "title": "املاک",
                "url": "https://divar.ir/s/dezful/real-estate",
                "parent_id": None,
                "depth": 1,
                "is_leaf": True,
                "verified": True,
                "children": [],
            }],
        }
        save_catalog(catalog, self.root / "categories" / "catalogs" / "dezful.json")
        loaded = self.client.get("/api/categories").json()
        self.assertTrue(loaded["catalog"]["available"])
        self.assertEqual(loaded["catalog"]["node_count"], 1)
        self.assertEqual(loaded["catalog"]["verified"], 1)
        self.assertTrue(loaded["catalog"]["complete"])

    def test_category_tree_endpoint_returns_nested_verified_catalog(self):
        from categories.catalog import save_catalog
        catalog = {
            "schema_version": 1, "city": "dezful", "complete": True,
            "stopped_reason": None, "failures": [], "limits": {"max_depth": 2},
            "nodes": [
                {"id": "dezful.root", "title": "املاک", "url": "https://divar.ir/s/dezful/root",
                 "parent_id": None, "depth": 1, "is_leaf": False, "verified": True,
                 "status": "verified", "children": ["dezful.land"]},
                {"id": "dezful.land", "title": "زمین", "url": "https://divar.ir/s/dezful/land",
                 "parent_id": "dezful.root", "depth": 2, "is_leaf": True, "verified": True,
                 "status": "verified", "children": []},
            ],
        }
        save_catalog(catalog, self.root / "categories" / "catalogs" / "dezful.json")
        response = self.client.get("/api/categories/tree")
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(payload["total"], 2)
        self.assertEqual(payload["visible"], 2)
        self.assertEqual(payload["roots"][0]["children"][0]["url"],
                         "https://divar.ir/s/dezful/land")
        self.assertEqual(payload["roots"][0]["children"][0]["breadcrumb"], ["املاک", "زمین"])
        self.assertTrue(payload["roots"][0]["children"][0]["verified"])

    def test_category_tree_search_keeps_ancestors_and_rejects_unknown_city(self):
        from categories.catalog import save_catalog
        catalog = {
            "schema_version": 1, "city": "dezful", "complete": True,
            "stopped_reason": None, "failures": [],
            "nodes": [
                {"id": "dezful.root", "title": "املاک", "url": "https://divar.ir/s/dezful/root",
                 "parent_id": None, "depth": 1, "is_leaf": False, "verified": True,
                 "children": ["dezful.land"]},
                {"id": "dezful.land", "title": "زمین", "url": "https://divar.ir/s/dezful/land",
                 "parent_id": "dezful.root", "depth": 2, "is_leaf": True, "verified": True,
                 "children": []},
            ],
        }
        save_catalog(catalog, self.root / "categories" / "catalogs" / "dezful.json")
        result = self.client.get("/api/categories/tree", params={"q": "زمین"}).json()
        self.assertEqual(result["visible"], 2)
        self.assertEqual(len(result["roots"]), 1)
        self.assertEqual([child["id"] for child in result["roots"][0]["children"]], ["dezful.land"])
        self.assertEqual(self.client.get("/api/categories/tree", params={"city": "../outside"}).status_code, 404)

    def test_category_tree_reports_missing_and_invalid_catalog(self):
        self.assertEqual(self.client.get("/api/categories/tree").status_code, 404)
        path = self.root / "categories" / "catalogs" / "dezful.json"
        path.parent.mkdir(parents=True)
        path.write_text("{invalid", encoding="utf-8")
        self.assertEqual(self.client.get("/api/categories/tree").status_code, 503)

    def test_websocket_client_contains_job_scoped_switch_and_stale_event_guards(self):
        script = (Path(__file__).parents[1] / "webapp" / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn("socketJobId", script)
        self.assertIn("socketGeneration", script)
        self.assertIn("eventCursors[id]||0", script)
        self.assertIn("activeJob?.id!==id", script)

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
