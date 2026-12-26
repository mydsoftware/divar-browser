"""Platform-neutral ports used by application services and platform adapters."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Mapping, Protocol, runtime_checkable


@runtime_checkable
class Clock(Protocol):
    def now(self) -> datetime: ...


@runtime_checkable
class HistoryRepositoryPort(Protocol):
    def exists(self, ad_id: str) -> bool: ...
    def save(self, url: str, status: str, note: str = "") -> None: ...
    def close(self) -> None: ...


@runtime_checkable
class BrowserSessionPort(Protocol):
    page: Any

    def __enter__(self) -> "BrowserSessionPort": ...
    def __exit__(self, exc_type, exc_value, traceback) -> bool | None: ...


@runtime_checkable
class BrowserAdapter(Protocol):
    """Factory contract; implementations own platform-specific browser startup."""

    def __call__(self, user_data_dir: str | Path, **options: Any) -> BrowserSessionPort: ...


@runtime_checkable
class WorkerPort(Protocol):
    stop_event: Any

    def run(self) -> None: ...


WorkerFactory = Callable[[Any, Any, Any, Mapping[str, Any]], WorkerPort]
