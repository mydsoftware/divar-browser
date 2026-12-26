"""Local-only FastAPI application and static Web UI."""
from __future__ import annotations
import asyncio
import json
import os
from pathlib import Path
from typing import Any
from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from webapp.jobs import JobManager
from webapp.profiles import ProfileRegistry
from webapp.security import LocalOnlyMiddleware

class UTF8JSONResponse(JSONResponse):
    """JSON response with an explicit UTF-8 charset for legacy HTTP clients."""
    media_type = "application/json; charset=utf-8"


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

class ProfileCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=60)

class ProfileRenameRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=60)

def default_data_root() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "MYD" / "DivarBrowser" / "Windows"

def create_app(data_root: str | Path | None = None, *, worker_factory=None,
               manager: JobManager | None = None,
               catalog_root: str | Path | None = None) -> FastAPI:
    root = Path(data_root or default_data_root()).expanduser().resolve()
    # Bundled, read-only catalogs belong to the application source/package, not the
    # per-installation mutable data directory (LOCALAPPDATA on Windows).
    catalog_root = Path(catalog_root or Path(__file__).resolve().parents[1]).expanduser().resolve()
    app = FastAPI(
        title="MYD Divar Browser Local API",
        version="0.4.0",
        default_response_class=UTF8JSONResponse,
    )
    app.add_middleware(LocalOnlyMiddleware)
    app.state.job_manager = manager or JobManager(root, worker_factory=worker_factory)
    app.state.profiles = ProfileRegistry(root)
    static_dir = Path(__file__).with_name("static")
    app.mount("/static", StaticFiles(directory=static_dir), name="static")

    @app.get("/")
    def home():
        return FileResponse(static_dir / "index.html")

    @app.get("/api/health")
    def health():
        return {"ok": True, "service": "myd-divar-browser", "platform": "windows-local", "version": app.version}

    @app.get("/api/jobs")
    def list_jobs(limit: int = 50):
        return {"items": app.state.job_manager.store.list(limit)}

    @app.post("/api/jobs", status_code=201)
    def start_job(request: StartJobRequest):
        try:
            profile = app.state.profiles.get(request.profile_id)
            payload = request.model_dump(exclude_none=True)
            payload["_profile_name"] = profile["name"]
            return app.state.job_manager.start(payload)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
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

    @app.get("/api/profiles")
    def list_profiles():
        return app.state.profiles.list()

    @app.post("/api/profiles", status_code=201)
    def create_profile(request: ProfileCreateRequest):
        try:
            return app.state.profiles.create(request.name)
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.patch("/api/profiles/{profile_id}")
    def rename_profile(profile_id: str, request: ProfileRenameRequest):
        try:
            return app.state.profiles.rename(profile_id, request.name)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/profiles/{profile_id}/active")
    def activate_profile(profile_id: str):
        try:
            return app.state.profiles.set_active(profile_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.delete("/api/profiles/{profile_id}")
    def delete_profile(profile_id: str):
        manager = app.state.job_manager
        active_id = manager.active_job_id
        if active_id:
            active = manager.store.get(active_id) or {}
            if (active.get("config") or {}).get("profile_id") == profile_id:
                raise HTTPException(status_code=409, detail="پروفایل در حال استفاده توسط کار فعال است.")
        try:
            return app.state.profiles.delete(profile_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/categories")
    def categories():
        from categories.registry import CATEGORIES
        from categories.explorer import catalog_path_for_city, load_city_catalog
        catalog_path = catalog_path_for_city(catalog_root, "dezful")
        catalog = {"available": False, "city": "دزفول", "node_count": 0}
        if catalog_path.is_file():
            try:
                loaded = load_city_catalog(catalog_root, "dezful")
                depths = [node.get("depth", 0) for node in loaded.get("nodes", [])]
                actual_depth = max(depths, default=0)
                declared_depth = (loaded.get("limits") or {}).get("max_depth")
                catalog = {
                    "available": True,
                    "city": loaded.get("city"),
                    "node_count": len(loaded.get("nodes", [])),
                    "verified": sum(1 for node in loaded.get("nodes", []) if node.get("verified")),
                    "complete": loaded.get("complete") is True,
                    "max_depth": actual_depth,
                    "declared_max_depth": declared_depth,
                    "depth_consistent": declared_depth is None or declared_depth >= actual_depth,
                }
            except (OSError, ValueError):
                catalog["invalid"] = True
        return {"registry": CATEGORIES, "catalog": catalog}

    @app.get("/api/categories/tree")
    def category_tree(city: str = "dezful", q: str = Query(default="", max_length=120)):
        # Only catalogs explicitly installed with this application are addressable.
        if city != "dezful":
            raise HTTPException(status_code=404, detail="کاتالوگ این شهر در این نسخه موجود نیست.")
        from categories.explorer import (
            catalog_path_for_city, load_city_catalog, matching_node_ids,
        )
        catalog_path = catalog_path_for_city(catalog_root, city)
        if not catalog_path.is_file():
            raise HTTPException(status_code=404, detail="کاتالوگ دسته‌بندی دزفول نصب نشده است.")
        try:
            catalog = load_city_catalog(catalog_root, city)
        except (OSError, ValueError) as exc:
            raise HTTPException(status_code=503, detail="کاتالوگ دسته‌بندی نامعتبر یا غیرقابل‌خواندن است.") from exc

        nodes = catalog.get("nodes", [])
        by_id = {node["id"]: node for node in nodes}
        visible_ids = matching_node_ids(catalog, q)
        def serialize(node_id: str, ancestors: list[str], visited: frozenset[str]):
            if node_id in visited:
                raise HTTPException(status_code=503, detail="چرخه در ساختار درخت دسته‌بندی شناسایی شد.")
            node = by_id[node_id]
            path = ancestors + [node.get("title", node_id)]
            return {
                "id": node_id,
                "title": node.get("title", node_id),
                "url": node.get("url"),
                "parent_id": node.get("parent_id"),
                "depth": node.get("depth"),
                "is_leaf": node.get("is_leaf"),
                "verified": node.get("verified") is True,
                "status": node.get("status"),
                "breadcrumb": path,
                "children": [
                    serialize(child_id, path, visited | {node_id})
                    for child_id in node.get("children", [])
                    if child_id in visible_ids and child_id in by_id
                ],
            }
        roots = [
            serialize(node["id"], [], frozenset())
            for node in nodes
            if node.get("parent_id") is None and node["id"] in visible_ids
        ]
        return {
            "city": city,
            "query": q,
            "total": len(nodes),
            "visible": len(visible_ids),
            "roots": roots,
        }

    def profile_paths(profile_id):
        try:
            app.state.profiles.get(profile_id)
            return app.state.job_manager.paths.profile(profile_id)
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=404, detail="پروفایل پیدا نشد.") from exc

    @app.get("/api/results")
    def results(profile_id: str = "default", limit: int = 100):
        paths = profile_paths(profile_id)
        if not paths.details.is_file():
            return {"items": [], "total": 0}
        records = []
        with paths.details.open("r", encoding="utf-8") as stream:
            for line in stream:
                if not line.strip():
                    continue
                try:
                    value = json.loads(line)
                    if isinstance(value, dict):
                        records.append(value)
                except json.JSONDecodeError:
                    continue
        bounded = max(1, min(500, limit))
        return {"items": list(reversed(records[-bounded:])), "total": len(records)}

    @app.get("/api/exports/jsonl")
    def export_jsonl(profile_id: str = "default"):
        paths = profile_paths(profile_id)
        if not paths.details.is_file():
            raise HTTPException(status_code=404, detail="فایل JSONL هنوز ایجاد نشده است.")
        return FileResponse(paths.details, media_type="application/x-ndjson",
                            filename="myd-" + profile_id + "-ads.jsonl")

    @app.get("/api/exports/excel")
    def export_excel(profile_id: str = "default"):
        paths = profile_paths(profile_id)
        if not paths.excel_export.is_file():
            raise HTTPException(status_code=404, detail="فایل Excel هنوز ایجاد نشده است.")
        return FileResponse(paths.excel_export,
                            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                            filename="myd-" + profile_id + "-ads.xlsx")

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
