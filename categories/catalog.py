"""Validation and atomic persistence for discovered category catalogs."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from urllib.parse import urlsplit


def validate_catalog(catalog: dict) -> list[str]:
    errors = []
    if not isinstance(catalog, dict) or catalog.get("schema_version") != 1:
        return ["نسخه یا ساختار کاتالوگ معتبر نیست."]
    city = catalog.get("city")
    if not isinstance(city, str) or not city:
        errors.append("شناسه شهر موجود نیست.")
        return errors
    nodes = catalog.get("nodes")
    if not isinstance(nodes, list):
        return ["فهرست nodes معتبر نیست."]
    by_id, urls = {}, set()
    for index, node in enumerate(nodes):
        if not isinstance(node, dict):
            errors.append(f"گره شماره {index} شیء نیست.")
            continue
        node_id, url = node.get("id"), node.get("url")
        if not node_id or node_id in by_id:
            errors.append(f"شناسه خالی یا تکراری در گره {index}: {node_id!r}")
        else:
            by_id[node_id] = node
        if not isinstance(url, str):
            errors.append(f"URL نامعتبر برای {node_id!r}")
            continue
        parsed = urlsplit(url)
        parts = [part for part in parsed.path.split("/") if part]
        if (parsed.scheme != "https" or parsed.hostname != "divar.ir"
                or len(parts) < 3 or parts[:2] != ["s", city]):
            errors.append(f"URL خارج از محدوده شهر برای {node_id!r}: {url}")
        if url in urls:
            errors.append(f"URL تکراری: {url}")
        urls.add(url)
        parent_id = node.get("parent_id")
        if parent_id is not None and parent_id not in by_id and not any(
            item.get("id") == parent_id for item in nodes if isinstance(item, dict)
        ):
            errors.append(f"والد ناموجود برای {node_id!r}: {parent_id!r}")
        if not isinstance(node.get("children", []), list):
            errors.append(f"children باید فهرست باشد: {node_id!r}")
    for node in nodes:
        if not isinstance(node, dict):
            continue
        for child_id in node.get("children", []):
            child = by_id.get(child_id)
            if child is None:
                errors.append(f"فرزند ناموجود برای {node.get('id')!r}: {child_id!r}")
            elif child.get("parent_id") != node.get("id"):
                errors.append(f"رابطه والد/فرزند ناسازگار: {node.get('id')} -> {child_id}")
    return errors


def save_catalog(catalog: dict, path: str | Path) -> Path:
    errors = validate_catalog(catalog)
    if errors:
        raise ValueError("کاتالوگ نامعتبر است: " + "; ".join(errors))
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(catalog, ensure_ascii=False, indent=2) + "\n"
    fd, temporary = tempfile.mkstemp(
        prefix=target.name + ".", suffix=".tmp", dir=str(target.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    return target


def load_catalog(path: str | Path) -> dict:
    with Path(path).open("r", encoding="utf-8") as stream:
        catalog = json.load(stream)
    errors = validate_catalog(catalog)
    if errors:
        raise ValueError("کاتالوگ نامعتبر است: " + "; ".join(errors))
    return catalog
