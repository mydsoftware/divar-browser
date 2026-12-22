import threading
import time
import unittest

from core.controller import ApplicationController
from core.tasks import TaskManager


class FakeWorker:
    def __init__(self, events, commands, decisions, config):
        self.events = events
        self.commands = commands
        self.decisions = decisions
        self.config = config
        self.stop_event = threading.Event()
        self.started = threading.Event()

    def run(self):
        self.started.set()
        self.stop_event.wait(2)


class ApplicationControllerTests(unittest.TestCase):
    def test_controller_starts_only_one_worker_and_stops_it(self):
        controller = ApplicationController(FakeWorker)
        worker = controller.start({"profile": "A"})
        self.assertIsNotNone(worker)
        self.assertTrue(worker.started.wait(1))
        self.assertTrue(controller.is_running)
        self.assertIsNone(controller.start({"profile": "B"}))

        self.assertTrue(controller.stop())
        controller.tasks.join(1)
        self.assertTrue(worker.stop_event.is_set())
        self.assertFalse(controller.is_running)

    def test_controller_routes_commands_and_decisions_to_owned_queues(self):
        controller = ApplicationController(FakeWorker)
        controller.command("collect", 25)
        controller.decision("approve", True)
        self.assertEqual(controller.commands.get_nowait(), ("collect", 25))
        self.assertEqual(controller.decisions.get_nowait(), ("approve", True))

    def test_task_manager_stop_without_worker_is_safe(self):
        manager = TaskManager(None, None, None)
        self.assertFalse(manager.stop())
        self.assertFalse(manager.is_running)


if __name__ == "__main__":
    unittest.main()
