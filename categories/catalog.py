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
        return ["شناسه شهر موجود نیست."]
    nodes = catalog.get("nodes")
    if not isinstance(nodes, list):
        return ["فهرست nodes معتبر نیست."]

    by_id, urls = {}, set()
    for index, node in enumerate(nodes):
        if not isinstance(node, dict):
            errors.append(f"گره شماره {index} شیء نیست.")
            continue
        node_id, url = node.get("id"), node.get("url")
        if not isinstance(node_id, str) or not node_id or node_id in by_id:
            errors.append(f"شناسه خالی یا تکراری در گره {index}: {node_id!r}")
        else:
            by_id[node_id] = node
        if not isinstance(url, str):
            errors.append(f"URL نامعتبر برای {node_id!r}")
            continue
        parsed = urlsplit(url)
        parts = [part for part in parsed.path.split("/") if part]
        if (parsed.scheme != "https" or parsed.hostname != "divar.ir"
                or len(parts) < 3 or parts[:2] != ["s", city]
                or parsed.query or parsed.fragment):
            errors.append(f"URL خارج از محدوده شهر برای {node_id!r}: {url}")
        if url in urls:
            errors.append(f"URL تکراری: {url}")
        urls.add(url)
        if not isinstance(node.get("depth"), int) or node["depth"] < 1:
            errors.append(f"عمق نامعتبر برای {node_id!r}")
        if not isinstance(node.get("children", []), list):
            errors.append(f"children باید فهرست باشد: {node_id!r}")
        elif len(node.get("children", [])) != len(set(node.get("children", []))):
            errors.append(f"فرزند تکراری برای {node_id!r}")
        if not isinstance(node.get("verified"), bool):
            errors.append(f"وضعیت verified باید boolean باشد: {node_id!r}")
        if node.get("is_leaf") not in (True, False, None):
            errors.append(f"is_leaf نامعتبر برای {node_id!r}")

    for node_id, node in by_id.items():
        parent_id = node.get("parent_id")
        if parent_id is not None:
            parent = by_id.get(parent_id)
            if parent is None:
                errors.append(f"والد ناموجود برای {node_id!r}: {parent_id!r}")
            elif node_id not in parent.get("children", []):
                errors.append(f"رابطه والد/فرزند یک‌طرفه است: {parent_id} -> {node_id}")
            if parent_id == node_id:
                errors.append(f"گره نمی‌تواند والد خودش باشد: {node_id}")
        for child_id in node.get("children", []):
            child = by_id.get(child_id)
            if child is None:
                errors.append(f"فرزند ناموجود برای {node_id!r}: {child_id!r}")
            elif child.get("parent_id") != node_id:
                errors.append(f"رابطه والد/فرزند ناسازگار: {node_id} -> {child_id}")

    limits = catalog.get("limits")
    if isinstance(limits, dict) and "max_depth" in limits:
        declared_depth = limits.get("max_depth")
        actual_depth = max(
            (node.get("depth", 0) for node in by_id.values()
             if isinstance(node.get("depth"), int) and not isinstance(node.get("depth"), bool)),
            default=0,
        )
        if (not isinstance(declared_depth, int) or isinstance(declared_depth, bool)
                or declared_depth < 1):
            errors.append("limits.max_depth باید عدد صحیح مثبت باشد.")
        elif catalog.get("complete") is True and actual_depth > declared_depth:
            errors.append(
                f"عمق واقعی درخت ({actual_depth}) از limits.max_depth ({declared_depth}) بیشتر است."
            )

    # Detect parent cycles without relying on recursion depth.
    for node_id in by_id:
        seen, current = set(), node_id
        while current in by_id:
            if current in seen:
                errors.append(f"چرخه در درخت دسته‌بندی از {node_id!r}")
                break
            seen.add(current)
            current = by_id[current].get("parent_id")
            if current is None:
                break

    if catalog.get("complete") is True:
        if catalog.get("stopped_reason") or catalog.get("failures"):
            errors.append("کاتالوگ کامل نمی‌تواند توقف یا خطای ثبت‌شده داشته باشد.")
        if any(not node.get("verified") for node in by_id.values()):
            errors.append("کاتالوگ کامل دارای گره تأییدنشده است.")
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
