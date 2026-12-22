"""Typed queue contracts shared by the UI, controller, and browser worker."""
from __future__ import annotations

from typing import Any, NamedTuple


class AppEvent(NamedTuple):
    kind: str
    value: Any = None


class WorkerCommand(NamedTuple):
    kind: str
    value: Any = None


class WorkerDecision(NamedTuple):
    kind: str
    value: Any = None
