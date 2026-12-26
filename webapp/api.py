"""FastAPI application factory for the Windows-local MYD web API."""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict, Field

from webapp.jobs import JobManager
from webapp.security import LocalOnlyMiddleware


class StartJobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    group_url: str = Field(min_length=1, max_length=2048)
    profile_id: str = Field(default="default", min_length=1, max_length=48)
    max_ads_per_run: int | None = Field(default=None, ge=1, le=500)
    headless: bool = False


class CommandRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    command: str = Field(min_length=1, max_length=40)
    value: Any = None


def default_data_root() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    if not base:
        base = str(Path.home() / "AppData" / "Local")
    return Path(base) / "MYD" / "DivarBrowser" / "Windows"


def create_app(data_root: str | Path | None = None, *, worker_factory=None,
               manager: JobManager | None = None) -> FastAPI:
    app = FastAPI(title="MYD Divar Browser Local API", version="0.3.0")
    app.add_middleware(LocalOnlyMiddleware)
    app.state.job_manager = manager or JobManager(data_root or default_data_root(),
                                                  worker_factory=worker_factory)

    @app.get("/api/health")
    def health():
        return {"ok": True, "service": "myd-divar-browser", "platform": "windows-local"}

    @app.get("/api/jobs")
    def list_jobs(limit: int = 50):
        return {"items": app.state.job_manager.store.list(limit)}

    @app.post("/api/jobs", status_code=201)
    def start_job(request: StartJobRequest):
        try:
            return app.state.job_manager.start(request.model_dump(exclude_none=True))
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str):
        job = app.state.job_manager.store.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="کار پیدا نشد.")
        return job

    @app.post("/api/jobs/{job_id}/commands")
    def send_command(job_id: str, request: CommandRequest):
        try:
            return app.state.job_manager.command(job_id, request.command, request.value)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except (ValueError, RuntimeError, TypeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/jobs/{job_id}/stop")
    def stop_job(job_id: str):
        try:
            return app.state.job_manager.stop(job_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.websocket("/api/events")
    async def events_socket(websocket: WebSocket, after: int = 0, job_id: str | None = None):
        await websocket.accept()
        cursor = max(0, after)
        try:
            while True:
                events = app.state.job_manager.store.events_after(cursor, job_id=job_id)
                for event in events:
                    await websocket.send_json(event)
                    cursor = event["id"]
                await asyncio.sleep(0.35)
        except WebSocketDisconnect:
            return

    return app
