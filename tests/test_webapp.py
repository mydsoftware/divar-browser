from __future__ import annotations

import queue
import tempfile
import threading
import time
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from webapp.api import create_app
from webapp.jobs import JobStore
from webapp.security import validate_local_request


class FakeWorker:
    def __init__(self, events, commands, decisions, config):
        self.events, self.commands, self.decisions = events, commands, decisions
        self.config = config
        self.stop_event = threading.Event()

    def run(self):
        self.events.put(("status", "fake-ready"))
        while not self.stop_event.is_set():
            try:
                command = self.commands.get(timeout=0.05)
                self.events.put(("command_seen", command[0]))
            except queue.Empty:
                pass
        self.events.put(("status", "fake-stopped"))


class SecurityTests(unittest.TestCase):
    def test_host_and_origin_allowlist(self):
        self.assertTrue(validate_local_request("127.0.0.1:8765", "http://127.0.0.1:8765"))
        self.assertTrue(validate_local_request("localhost:8765", "http://localhost:8765"))
        self.assertFalse(validate_local_request("evil.example", None))
        self.assertFalse(validate_local_request("127.0.0.1:8765", "http://evil.example:8765"))
        self.assertFalse(validate_local_request("127.0.0.1:8765", "https://127.0.0.1:8765"))
        self.assertFalse(validate_local_request("127.0.0.1:8765", "http://127.0.0.1:8000"))
        self.assertFalse(validate_local_request("127.0.0.1:8765@evil.example", None))

    def test_api_rejects_external_host_and_cross_origin(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = TestClient(create_app(tmp, worker_factory=FakeWorker))
            self.assertEqual(client.get("/api/health", headers={"host": "evil.example"}).status_code, 403)
            self.assertEqual(client.get("/api/health", headers={"origin": "http://evil.example"}).status_code, 403)
            self.assertEqual(client.get("/api/health", headers={"host": "127.0.0.1:8000", "origin": "http://127.0.0.1:9000"}).status_code, 403)
            self.assertEqual(client.get("/api/health", headers={"host": "127.0.0.1:8765", "origin": "http://127.0.0.1:8765"}).status_code, 200)


class JobStoreTests(unittest.TestCase):
    def test_persistence_event_replay_and_restart_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "jobs.sqlite3"
            store = JobStore(path)
            store.create("job-1", {"group_url": "https://divar.ir/s/dezful", "message": "secret", "_db_path": "/private"})
            store.update("job-1", "running")
            event_id = store.add_event("job-1", "status", {"message": "ready"})
            self.assertNotIn("message", store.get("job-1")["config"])
            self.assertEqual(store.events_after(0)[0]["id"], event_id)
            recovered = JobStore(path).get("job-1")
            self.assertEqual(recovered["status"], "interrupted")
            self.assertEqual(JobStore(path).events_after(event_id)[0]["kind"], "interrupted")


class JobApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.client = TestClient(create_app(self.tmp.name, worker_factory=FakeWorker,
                                            catalog_root=Path(__file__).resolve().parents[1]),
                                  base_url="http://127.0.0.1:8765")

    def tearDown(self):
        manager = self.client.app.state.job_manager
        active_id = manager.active_job_id
        if active_id:
            try:
                manager.stop(active_id)
            except RuntimeError:
                pass
            deadline = time.time() + 3
            while time.time() < deadline and manager.store.get(active_id)["status"] in {"running", "stopping"}:
                time.sleep(0.05)
        self.client.close()

        manager.service.join(timeout=3)

        if manager._monitor_thread is not None:
            manager._monitor_thread.join(timeout=3)

        self.tmp.cleanup()

    def start(self):
        response = self.client.post("/api/jobs", json={"group_url": "https://divar.ir/s/dezful/buy-residential"})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()["id"]

    def test_json_responses_declare_utf8_charset(self):
        response = self.client.get("/api/categories/tree?city=dezful&q=کالای دیجیتال")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("charset=utf-8", response.headers.get("content-type", "").lower())
        self.assertEqual(response.json()["query"], "کالای دیجیتال")

    def test_bundled_category_catalog_is_available_outside_user_data_root(self):
        # The catalog is shipped with the application; user data remains isolated
        # under the temporary per-installation root.
        summary = self.client.get("/api/categories")
        self.assertEqual(summary.status_code, 200)
        catalog = summary.json()["catalog"]
        self.assertTrue(catalog["available"])
        self.assertEqual(catalog["node_count"], 236)
        self.assertEqual(catalog["verified"], 236)

        response = self.client.get("/api/categories/tree?city=dezful&q=کالای دیجیتال")
        self.assertEqual(response.status_code, 200, response.text)
        tree = response.json()
        self.assertEqual(tree["total"], 236)
        self.assertGreater(tree["visible"], 0)
        self.assertTrue(tree["roots"])

    def test_category_tree_rejects_unbundled_city(self):
        response = self.client.get("/api/categories/tree?city=tehran")
        self.assertEqual(response.status_code, 404)

    def test_start_commands_and_stop_lifecycle(self):
        job_id = self.start()
        self.assertEqual(self.client.post(f"/api/jobs/{job_id}/commands", json={"command": "collect", "value": 10}).status_code, 200)
        for forbidden in ("process", "process_one", "process_urls"):
            denied = self.client.post(f"/api/jobs/{job_id}/commands", json={"command": forbidden})
            self.assertEqual(denied.status_code, 400, forbidden)
        self.assertEqual(self.client.post(f"/api/jobs/{job_id}/stop").status_code, 200)
        deadline = time.time() + 3
        while time.time() < deadline and self.client.get(f"/api/jobs/{job_id}").json()["status"] in {"running", "stopping"}:
            time.sleep(0.05)
        self.assertIn(self.client.get(f"/api/jobs/{job_id}").json()["status"], {"completed", "failed", "stopped"})

    def test_url_validation_and_unknown_profile_rejection(self):
        self.assertEqual(self.client.post("/api/jobs", json={"group_url": "http://divar.ir/s/dezful"}).status_code, 400)
        self.assertEqual(self.client.post("/api/jobs", json={"group_url": "https://example.com"}).status_code, 400)
        self.assertEqual(self.client.post("/api/jobs", json={"group_url": "https://divar.ir/s/dezful", "profile_id": "../escape"}).status_code, 404)

    def test_single_active_worker_per_installation(self):
        self.start()
        second = self.client.post("/api/jobs", json={"group_url": "https://divar.ir/s/dezful"})
        self.assertEqual(second.status_code, 400)

    def test_websocket_replays_persisted_events(self):
        job_id = self.start()
        manager = self.client.app.state.job_manager
        manager.store.add_event(job_id, "test_event", {"n": 7})
        with self.client.websocket_connect(f"/api/events?job_id={job_id}", headers={"host": "127.0.0.1:8765", "origin": "http://127.0.0.1:8765"}) as socket:
            received = socket.receive_json()
            while received["kind"] != "test_event":
                received = socket.receive_json()
            self.assertEqual(received["payload"], {"n": 7})
        self.client.post(f"/api/jobs/{job_id}/stop")
        deadline = time.time() + 3
        while time.time() < deadline and self.client.get(f"/api/jobs/{job_id}").json()["status"] in {"running", "stopping"}:
            time.sleep(0.05)


if __name__ == "__main__":
    unittest.main()
