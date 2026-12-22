"""Application-facing facade coordinating queues and background tasks."""
from __future__ import annotations

import queue

from core.events import WorkerCommand, WorkerDecision
from core.tasks import TaskManager


class ApplicationController:
    """Coordinates UI commands, worker events, and the single background task."""

    def __init__(self, worker_factory=None):
        if worker_factory is None:
            from browser.worker import BrowserWorker
            worker_factory = BrowserWorker
        self.events = queue.Queue()
        self.commands = queue.Queue()
        self.decisions = queue.Queue()
        self.tasks = TaskManager(self.events, self.commands, self.decisions)
        self.worker_factory = worker_factory

    @property
    def worker(self):
        return self.tasks.worker

    @property
    def thread(self):
        return self.tasks.thread

    @property
    def is_running(self):
        return self.tasks.is_running

    def start(self, config):
        return self.tasks.start(self.worker_factory, config)

    def stop(self):
        return self.tasks.stop()

    def command(self, *parts):
        self.commands.put(WorkerCommand(parts[0], parts[1] if len(parts) > 1 else None))

    def decision(self, *parts):
        self.decisions.put(WorkerDecision(parts[0], parts[1] if len(parts) > 1 else None))
