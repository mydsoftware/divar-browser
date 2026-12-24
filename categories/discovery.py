"""Discover Divar category trees from visible navigation links.

The crawler uses the existing real Chrome/Playwright session model. It never
infers URL slugs from labels and never treats /v/ listing links as categories.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from urllib.parse import urljoin, urlsplit, urlunsplit


DIVAR_HOST = "divar.ir"
CATEGORY_SELECTOR = 'li[role="button"] a[href]'


class CategoryDiscoveryError(RuntimeError):
    """Raised when discovery cannot safely continue."""


def canonical_category_url(href: str, base_url: str, city: str) -> str | None:
    """Return a canonical same-city category URL, or None for other links."""
    if not isinstance(href, str) or not href.strip():
        return None
    absolute = urljoin(base_url, href.strip())
    parsed = urlsplit(absolute)
    if parsed.scheme not in ("http", "https") or (parsed.hostname or "").lower() != DIVAR_HOST:
        return None
    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) < 3 or parts[0] != "s" or parts[1] != city:
        return None
    return urlunsplit(("https", DIVAR_HOST, "/" + "/".join(parts), "", ""))


def _category_links_from_page(
    page, city: str, *, settle_dynamic_navigation: bool = False
) -> list[dict]:
    """Collect visible category links, optionally waiting for lazy root navigation.

    Divar's city landing page can populate category controls after
    domcontentloaded. Repeated snapshots prevent an early, partial DOM read from
    being mistaken for the complete root list. Newly seen links retain DOM order.
    """
    links: list[dict] = []
    seen: set[str] = set()
    previous_count = -1
    stable_rounds = 0
    rounds = 8 if settle_dynamic_navigation else 1

    for attempt in range(rounds):
        raw = page.locator(CATEGORY_SELECTOR).evaluate_all(
            """els => els.map(a => ({
                href: a.getAttribute('href'),
                title: (a.innerText || a.getAttribute('aria-label') || '').trim(),
                itemText: (a.closest('li[role="button"]')?.innerText || '').trim()
            }))"""
        )
        for item in raw or []:
            href = canonical_category_url(item.get("href"), page.url, city)
            if not href or href in seen:
                continue
            title = " ".join(
                (item.get("title") or item.get("itemText") or "").split()
            )
            if not title:
                continue
            seen.add(href)
            links.append({"url": href, "title": title})

        if not settle_dynamic_navigation:
            break
        if len(links) == previous_count:
            stable_rounds += 1
        else:
            stable_rounds = 0
        previous_count = len(links)
        # Require at least three snapshots and two consecutive stable rounds.
        if attempt >= 2 and stable_rounds >= 2:
            break
        try:
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            page.wait_for_timeout(300)
        except Exception:
            # Unit-test doubles and restricted pages may not expose evaluate().
            page.wait_for_timeout(300)

    if settle_dynamic_navigation:
        try:
            page.evaluate("window.scrollTo(0, 0)")
        except Exception:
            pass
    return links


def _page_is_blocked(page) -> str | None:
    url = (page.url or "").lower()
    if any(token in url for token in ("captcha", "challenge", "access-denied")):
        return "صفحه کنترل دسترسی یا CAPTCHA مشاهده شد."
    try:
        title = (page.title() or "").lower()
        body = (page.locator("body").inner_text(timeout=2500) or "").lower()
    except Exception:
        return None
    markers = ("تأیید کنید که ربات نیستید", "ربات نیستید", "captcha", "access denied")
    if any(marker in title or marker in body for marker in markers):
        return "صفحه کنترل دسترسی یا CAPTCHA مشاهده شد."
    return None


class CategoryDiscovery:
    """Bounded recursive crawler for the visible Divar category navigation tree."""

    def __init__(
        self, page, city: str, *, max_pages: int = 500, max_depth: int = 6,
        delay_seconds: float = 1.0, navigation_timeout_ms: int = 30000,
    ):
        city = str(city or "").strip().lower()
        if not re.fullmatch(r"[a-z0-9-]+", city):
            raise ValueError("شناسه شهر نامعتبر است.")
        if not 1 <= int(max_pages) <= 5000:
            raise ValueError("max_pages باید بین ۱ تا ۵۰۰۰ باشد.")
        if not 1 <= int(max_depth) <= 12:
            raise ValueError("max_depth باید بین ۱ تا ۱۲ باشد.")
        if float(delay_seconds) < 0:
            raise ValueError("delay_seconds نمی‌تواند منفی باشد.")
        self.page = page
        self.city = city
        self.max_pages = int(max_pages)
        self.max_depth = int(max_depth)
        self.delay_seconds = float(delay_seconds)
        self.navigation_timeout_ms = int(navigation_timeout_ms)
        self.visited: set[str] = set()
        self.nodes: dict[str, dict] = {}
        self.failures: list[dict] = []
        self.rate_limited = False
        self.depth_limited = False
        self.stopped_reason: str | None = None
        if hasattr(self.page, "on"):
            self.page.on("response", self._on_response)

    def _on_response(self, response):
        """Stop discovery on any Divar HTTP 429, including background requests."""
        try:
            response_url = urlsplit(str(getattr(response, "url", "")))
            status = getattr(response, "status", None)
            if status == 429 and (response_url.hostname or "").lower() == DIVAR_HOST:
                self.rate_limited = True
                self.stopped_reason = "http_429"
        except Exception:
            return

    def _node_id(self, url: str) -> str:
        parts = [part for part in urlsplit(url).path.split("/") if part]
        return self.city + "." + ".".join(parts[2:])

    def _record_node(self, title: str, url: str, parent_id: str | None, depth: int) -> dict:
        node_id = self._node_id(url)
        existing = self.nodes.get(node_id)
        if existing:
            if existing["url"] != url:
                raise CategoryDiscoveryError(f"شناسه تکراری دسته: {node_id}")
            # A node first discovered on the city landing page is a root.
            # Recursive visits must never re-parent an established root.
            return existing
        node = {
            "id": node_id, "title": title, "city": self.city, "url": url,
            "parent_id": parent_id, "depth": depth, "is_leaf": None,
            "verified": False, "status": "discovered", "children": [],
        }
        self.nodes[node_id] = node
        if parent_id and parent_id in self.nodes:
            children = self.nodes[parent_id]["children"]
            if node_id not in children:
                children.append(node_id)
        return node

    def _visit(self, url: str, parent_id: str | None, depth: int, title: str | None = None):
        if self.stopped_reason or self.rate_limited or url in self.visited:
            return
        if len(self.visited) >= self.max_pages:
            self.stopped_reason = "max_pages"
            return
        if depth > self.max_depth:
            # Depth is a per-branch boundary, not a global crawl stop.
            self.depth_limited = True
            return

        self.visited.add(url)
        is_city_landing = urlsplit(url).path.rstrip("/") == f"/s/{self.city}"
        node = None if is_city_landing else self._record_node(
            title or url, url, parent_id, depth
        )
        if node:
            node["status"] = "visiting"
        try:
            response = self.page.goto(
                url, wait_until="domcontentloaded", timeout=self.navigation_timeout_ms
            )
            status = getattr(response, "status", None)
            if callable(status):
                status = status()
            if status == 429:
                self.rate_limited = True
                self.stopped_reason = "http_429"
                if node:
                    node["status"] = "rate_limited"
                return
            if status is not None and int(status) >= 400:
                raise CategoryDiscoveryError(f"HTTP {status}")
            self.page.wait_for_timeout(350)
            if self.rate_limited:
                self.stopped_reason = "http_429"
                if node:
                    node["status"] = "rate_limited"
                return
            blocked = _page_is_blocked(self.page)
            if blocked:
                self.stopped_reason = "access_control"
                if node:
                    node["status"] = "blocked"
                self.failures.append({"url": url, "reason": blocked})
                return

            # Breadcrumbs and child navigation can hydrate after the initial
            # document load on category pages too. Wait for stable navigation
            # on every page, not only the city landing page.
            links = _category_links_from_page(
                self.page, self.city, settle_dynamic_navigation=True
            )
            current = canonical_category_url(self.page.url, self.page.url, self.city)
            navigation_verified = current is None
            if current:
                current_index = next(
                    (i for i, link in enumerate(links) if link["url"] == current), None
                )
                navigation_verified = current_index is not None
                children = links[current_index + 1:] if navigation_verified else []
            else:
                # City landing page: all category navigation entries are roots.
                children = links

            if node:
                node["page_title"] = self.page.title()
                node["verified"] = navigation_verified
                node["status"] = "verified" if navigation_verified else "unverified_navigation"
                node["is_leaf"] = (not bool(children)) if navigation_verified else None

            # Register every root before descending into any root. Otherwise
            # the first recursive branch can encounter another root and record
            # it as a child before the landing-page loop reaches it.
            if is_city_landing:
                for child in children:
                    self._record_node(child["title"], child["url"], None, 1)

            for child in children:
                if self.stopped_reason or self.rate_limited:
                    break
                child_depth = depth + 1
                child_parent = node["id"] if node else None
                child_node = self._record_node(
                    child["title"], child["url"], child_parent, child_depth
                )
                if child_depth <= self.max_depth:
                    self._visit(child["url"], child_parent, child_depth, child["title"])
                else:
                    child_node["status"] = "depth_limit"
                    self.depth_limited = True
                if self.delay_seconds and not self.stopped_reason and not self.rate_limited:
                    self.page.wait_for_timeout(int(self.delay_seconds * 1000))
        except Exception as exc:
            if node:
                node["status"] = "failed"
            self.failures.append({"url": url, "reason": str(exc)[:500]})

    def run(self, start_url: str | None = None) -> dict:
        start_url = start_url or f"https://{DIVAR_HOST}/s/{self.city}"
        parsed = urlsplit(start_url)
        if parsed.hostname != DIVAR_HOST or parsed.path.rstrip("/") != f"/s/{self.city}":
            raise ValueError("آدرس شروع باید صفحه اصلی شهر به‌شکل /s/{city} باشد.")
        self._visit(start_url, None, 0)
        # A depth boundary is unresolved only while a discovered node remains
        # unvisited at that boundary. A node may first be encountered through
        # a deep path and later be verified through a shallower path; historical
        # depth-limit encounters must not leave a stale max_depth result.
        unresolved_depth_nodes = any(
            item["status"] == "depth_limit" and not item["verified"]
            for item in self.nodes.values()
        )
        if unresolved_depth_nodes and self.stopped_reason is None:
            self.stopped_reason = "max_depth"
        nodes = sorted(self.nodes.values(), key=lambda item: (item["depth"], item["url"]))
        return {
            "schema_version": 1, "source": "divar_visible_navigation",
            "city": self.city, "start_url": start_url,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "complete": bool(nodes) and not self.stopped_reason and not self.failures
                       and all(node["verified"] for node in nodes),
            "stopped_reason": self.stopped_reason,
            "limits": {"max_pages": self.max_pages, "max_depth": self.max_depth,
                       "delay_seconds": self.delay_seconds},
            "summary": {
                "discovered": len(nodes),
                "root_categories": sum(1 for item in nodes if item["parent_id"] is None),
                "verified": sum(1 for item in nodes if item["verified"]),
                "leaves": sum(1 for item in nodes if item["is_leaf"] is True),
                "failed": len(self.failures), "visited_pages": len(self.visited),
                "unverified": sum(1 for item in nodes if not item["verified"]),
            },
            "nodes": nodes, "failures": self.failures,
        }
