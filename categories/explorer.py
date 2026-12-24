"""Helpers for browsing verified, city-scoped category catalogs."""
from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlsplit

from .catalog import load_catalog


def city_from_divar_url(url: str) -> str | None:
    """Extract a city slug only from a Divar city/category URL."""
    try:
        parsed = urlsplit(str(url or "").strip())
    except ValueError:
        return None
    if parsed.scheme not in ("http", "https") or (parsed.hostname or "").lower() != "divar.ir":
        return None
    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) < 2 or parts[0] != "s" or not re.fullmatch(r"[a-z0-9-]+", parts[1]):
        return None
    return parts[1]


def catalog_path_for_city(project_root: str | Path, city: str) -> Path:
    """Return the conventional local catalog path for a validated city slug."""
    city = str(city or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9-]+", city):
        raise ValueError("شناسه شهر نامعتبر است.")
    return Path(project_root) / "categories" / "catalogs" / f"{city}.json"


def load_city_catalog(project_root: str | Path, city: str) -> dict:
    """Load and validate a catalog, ensuring it belongs to the requested city."""
    path = catalog_path_for_city(project_root, city)
    catalog = load_catalog(path)
    if catalog.get("city") != city:
        raise ValueError("کاتالوگ انتخاب‌شده متعلق به این شهر نیست.")
    return catalog


def matching_node_ids(catalog: dict, query: str = "") -> set[str]:
    """Return matches plus their ancestors so a filtered tree remains navigable."""
    nodes = catalog.get("nodes", [])
    by_id = {node["id"]: node for node in nodes}
    query = " ".join(str(query or "").casefold().split())
    if not query:
        return set(by_id)

    visible: set[str] = set()
    for node in nodes:
        haystack = " ".join((
            str(node.get("title", "")),
            str(node.get("id", "")),
            str(node.get("url", "")),
        )).casefold()
        if query not in haystack:
            continue
        current = node
        visited: set[str] = set()
        while current and current["id"] not in visited:
            visible.add(current["id"])
            visited.add(current["id"])
            current = by_id.get(current.get("parent_id"))
    return visible


def category_path(catalog: dict, node_id: str) -> list[dict]:
    """Return the selected node's root-to-node ancestry."""
    by_id = {node["id"]: node for node in catalog.get("nodes", [])}
    if node_id not in by_id:
        raise KeyError(node_id)
    path: list[dict] = []
    current = by_id[node_id]
    visited: set[str] = set()
    while current:
        if current["id"] in visited:
            raise ValueError("چرخه در مسیر دسته‌بندی شناسایی شد.")
        visited.add(current["id"])
        path.append(current)
        current = by_id.get(current.get("parent_id"))
    return list(reversed(path))
