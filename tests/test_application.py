import threading
import time
import unittest

from browser.worker import BrowserWorker
from core.controller import ApplicationController
from core.events import AppEvent, WorkerCommand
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

    def test_worker_emits_typed_events_compatible_with_tuple_consumers(self):
        import queue

        events = queue.Queue()
        worker = BrowserWorker(events, queue.Queue(), queue.Queue(), {})
        worker.emit("status", "ready")
        event = events.get_nowait()
        self.assertIsInstance(event, AppEvent)
        self.assertEqual(event, ("status", "ready"))
        self.assertEqual(WorkerCommand("collect", 10), ("collect", 10))

    def test_task_manager_stop_without_worker_is_safe(self):
        manager = TaskManager(None, None, None)
        self.assertFalse(manager.stop())
        self.assertFalse(manager.is_running)


class KeywordSearchDialogContractTests(unittest.TestCase):
    def test_keyword_dialog_uses_only_keyword_as_user_input(self):
        import ast
        from pathlib import Path

        source = Path("ui/app.py").read_text(encoding="utf-8")
        module = ast.parse(source)
        method = next(
            node for node in ast.walk(module)
            if isinstance(node, ast.FunctionDef) and node.name == "open_keyword_dialog"
        )
        method_source = ast.get_source_segment(source, method)
        self.assertIn('"keyword": keyword_var.get()', method_source)
        self.assertIn('"target_count": self.config_data.get("max_ads_per_run", 10)', method_source)
        self.assertIn('"message": self.config_data.get("message", "سلام")', method_source)
        self.assertNotIn("count_var", method_source)
        self.assertNotIn("message_box", method_source)
        self.assertIn('self.controller.command("keyword_search", request)', method_source)


class KeywordSearchSubmitContractTests(unittest.TestCase):
    def test_keyword_search_submits_with_enter_without_autocomplete_click(self):
        import ast
        from pathlib import Path

        source = Path("browser/worker.py").read_text(encoding="utf-8")
        module = ast.parse(source)
        method = next(
            node for node in ast.walk(module)
            if isinstance(node, ast.FunctionDef) and node.name == "search_by_keyword"
        )
        method_source = ast.get_source_segment(source, method)
        self.assertIn('visible[0].fill(spec["keyword"], timeout=10000)', method_source)
        self.assertIn('visible[0].press("Enter", timeout=10000)', method_source)
        self.assertNotIn("_click_first_search_suggestion", source)
        self.assertNotIn("اولین پیشنهاد", method_source)


if __name__ == "__main__":
    unittest.main()
