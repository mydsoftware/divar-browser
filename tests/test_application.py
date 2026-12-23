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
    def test_keyword_dialog_asks_for_keyword_and_target_count(self):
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
        self.assertIn('"target_count": count_var.get()', method_source)
        self.assertIn('count_var = tk.StringVar(', method_source)
        self.assertIn('count_var = tk.StringVar(value="30")', method_source)
        self.assertIn('"message": self.config_data.get("message", "سلام")', method_source)
        self.assertIn('count_entry = ttk.Entry(', method_source)
        self.assertIn('self.controller.command("keyword_search", request)', method_source)

    def test_keyword_results_show_details_and_editable_chat_message(self):
        from pathlib import Path

        source = Path("ui/app.py").read_text(encoding="utf-8")
        self.assertIn("def _load_keyword_result_records(self):", source)
        self.assertIn("def open_keyword_results(self):", source)
        self.assertIn('record.get("phone", "")', source)
        self.assertIn('extracted_at >= started_at', source)
        self.assertIn('json.dumps(record, ensure_ascii=False, indent=2)', source)
        self.assertIn('text="پیام آماده برای ارسال در چت"', source)
        self.assertIn('self.controller.command("process_urls", [record["url"]])', source)
        self.assertIn('self.controller.command("process_urls", selected_urls)', source)

    def test_keyword_results_offer_profile_scoped_excel_export(self):
        from pathlib import Path

        source = Path("ui/app.py").read_text(encoding="utf-8")
        self.assertIn("from extraction.excel_export import export_records", source)
        self.assertIn('text="ذخیره در Excel"', source)
        self.assertIn('self.config_data.get("_excel_export_file")', source)
        self.assertIn('profile_id=self.config_data.get("_profile_id", self.active_profile_id)', source)
        self.assertIn('profile_name=self.config_data.get("_profile_name", "")', source)

    def test_worker_auto_exports_each_detail_to_the_active_profile_workbook(self):
        from pathlib import Path

        source = Path("browser/worker.py").read_text(encoding="utf-8")
        self.assertIn("from extraction.excel_export import export_records", source)
        self.assertIn('excel_path = self.config.get("_excel_export_file")', source)
        self.assertIn("export_records(\n                                [record]", source)
        self.assertIn('profile_id=self.config.get("_profile_id", "default")', source)
        self.assertIn("keyword=self.active_keyword", source)

    def test_worker_accepts_explicit_reviewed_keyword_urls_for_chat_processing(self):
        from pathlib import Path

        source = Path("browser/worker.py").read_text(encoding="utf-8")
        self.assertIn('elif cmd[0] == "process_urls":', source)
        self.assertIn("self.process_urls(cmd[1])", source)


class KeywordSearchSubmitContractTests(unittest.TestCase):
    def test_default_collection_count_is_thirty(self):
        from core.settings import DEFAULT_CONFIG

        self.assertEqual(DEFAULT_CONFIG["max_ads_per_run"], 30)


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
