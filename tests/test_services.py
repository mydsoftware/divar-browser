import queue
import tempfile
import threading
import unittest
from pathlib import Path

from core.paths import AppPaths, DataPathError
from core.services import ApplicationService


class Worker:
    def __init__(self, events, commands, decisions, config):
        self.stop_event = threading.Event()
        self.started = threading.Event()
        self.config = config

    def run(self):
        self.started.set()
        self.stop_event.wait(1)


class CoreServiceTests(unittest.TestCase):
    def test_service_lifecycle_and_message_contract(self):
        service = ApplicationService(Worker)
        worker = service.start({"edition": "windows"})
        self.assertIsNotNone(worker)
        self.assertTrue(worker.started.wait(1))
        self.assertTrue(service.is_running)
        self.assertIsNone(service.start({"edition": "android"}))
        service.command("collect", 12)
        self.assertEqual(service.commands.get_nowait(), ("collect", 12))
        service.decision("approve", True)
        self.assertEqual(service.decisions.get_nowait(), ("approve", True))
        self.assertTrue(service.stop())
        service.join(1)
        self.assertFalse(service.is_running)

    def test_paths_are_isolated_per_install_and_profile(self):
        with tempfile.TemporaryDirectory() as temp:
            paths = AppPaths.from_root(Path(temp) / "windows-edition")
            default = paths.profile()
            other = paths.profile("profile_2")
            self.assertNotEqual(default.database, other.database)
            self.assertTrue(str(other.root).startswith(str(paths.root)))
            self.assertEqual(paths.config, paths.root / "config.json")

    def test_invalid_profile_ids_are_rejected(self):
        paths = AppPaths.from_root("/tmp/myd-test")
        for value in ("../escape", "", "UpperCase"):
            with self.subTest(value=value), self.assertRaises(DataPathError):
                paths.profile(value)


if __name__ == "__main__":
    unittest.main()
