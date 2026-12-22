"""Thread lifecycle management for background application tasks."""
from __future__ import annotations

import threading

from core.events import WorkerDecision


class TaskManager:
    """Owns at most one worker thread and provides deterministic stop semantics."""

    def __init__(self, events, commands, decisions):
        self.events = events
        self.commands = commands
        self.decisions = decisions
        self.worker = None
        self.thread = None

    @property
    def is_running(self):
        return self.thread is not None and self.thread.is_alive()

    def start(self, worker_factory, config):
        if self.is_running:
            return None
        worker = worker_factory(
            self.events, self.commands, self.decisions, dict(config)
        )
        thread = threading.Thread(
            target=worker.run,
            daemon=True,
            name="DivarBrowserWorker",
        )
        self.worker = worker
        self.thread = thread
        thread.start()
        return worker

    def stop(self):
        if self.worker is None:
            return False
        self.worker.stop_event.set()
        self.decisions.put(WorkerDecision("stop"))
        return True

    def join(self, timeout=None):
        if self.thread is not None:
            self.thread.join(timeout)
