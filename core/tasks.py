"""Platform-neutral lifecycle management for one background worker."""
from __future__ import annotations

import threading

from core.events import WorkerDecision


class TaskManager:
    """Owns at most one worker and allows the thread implementation to be injected."""

    def __init__(self, events, commands, decisions, *, thread_factory=None):
        self.events = events
        self.commands = commands
        self.decisions = decisions
        self.worker = None
        self.thread = None
        self.thread_factory = thread_factory or threading.Thread
        self._lock = threading.RLock()

    @property
    def is_running(self):
        with self._lock:
            return self.thread is not None and self.thread.is_alive()

    def start(self, worker_factory, config):
        with self._lock:
            if self.thread is not None and self.thread.is_alive():
                return None
            worker = worker_factory(self.events, self.commands, self.decisions, dict(config))
            thread = self.thread_factory(
                target=worker.run, daemon=True, name="DivarBrowserWorker"
            )
            self.worker = worker
            self.thread = thread
            try:
                thread.start()
            except Exception:
                self.worker = None
                self.thread = None
                raise
            return worker

    def stop(self):
        with self._lock:
            if self.worker is None:
                return False
            self.worker.stop_event.set()
            self.decisions.put(WorkerDecision("stop"))
            return True

    def join(self, timeout=None):
        thread = self.thread
        if thread is not None:
            thread.join(timeout)
        return thread is None or not thread.is_alive()
