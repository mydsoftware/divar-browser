"""Backward-compatible Tkinter facade over the platform-neutral service."""
from __future__ import annotations

from core.services import ApplicationService


class ApplicationController:
    """Preserves the legacy controller API while delegating orchestration."""

    def __init__(self, worker_factory=None, *, service=None):
        factory = worker_factory
        if service is None and factory is None:
            from browser.worker import BrowserWorker
            factory = BrowserWorker
        self.service = service or ApplicationService(factory)
        self.events = self.service.events
        self.commands = self.service.commands
        self.decisions = self.service.decisions
        self.tasks = self.service.tasks
        self.worker_factory = factory

    @property
    def worker(self):
        return self.service.worker

    @property
    def thread(self):
        return self.service.thread

    @property
    def is_running(self):
        return self.service.is_running

    def start(self, config):
        return self.service.start(config)

    def stop(self):
        return self.service.stop()

    def command(self, *parts):
        if not parts:
            raise ValueError("فرمان نمی‌تواند خالی باشد.")
        self.service.command(parts[0], parts[1] if len(parts) > 1 else None)

    def decision(self, *parts):
        if not parts:
            raise ValueError("تصمیم نمی‌تواند خالی باشد.")
        self.service.decision(parts[0], parts[1] if len(parts) > 1 else None)
