"""Application orchestration independent from any presentation toolkit."""
from __future__ import annotations

import queue
from typing import Any

from core.events import WorkerCommand, WorkerDecision
from core.tasks import TaskManager


class ApplicationService:
    """Owns command/event channels and the single background worker lifecycle."""

    def __init__(self, worker_factory, *, events=None, commands=None, decisions=None,
                 task_manager=None):
        self.events = events if events is not None else queue.Queue()
        self.commands = commands if commands is not None else queue.Queue()
        self.decisions = decisions if decisions is not None else queue.Queue()
        self.tasks = task_manager or TaskManager(self.events, self.commands, self.decisions)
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

    def start(self, config: dict[str, Any]):
        return self.tasks.start(self.worker_factory, config)

    def stop(self):
        return self.tasks.stop()

    def join(self, timeout=None):
        return self.tasks.join(timeout)

    def command(self, kind, value=None):
        self.commands.put(WorkerCommand(kind, value))

    def decision(self, kind, value=None):
        self.decisions.put(WorkerDecision(kind, value))
