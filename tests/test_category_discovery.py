import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from categories.catalog import load_catalog, save_catalog, validate_catalog
from categories.discovery import (
    CategoryDiscovery, canonical_category_url, _category_links_from_page,
)


class Locator:
    def __init__(self, items):
        self.items = items

    def evaluate_all(self, _script):
        return self.items


class FakePage:
    def __init__(self, pages):
        self.pages = pages
        self.url = ""
        self.current = None

    def locator(self, _selector):
        return Locator(self.current["links"])

    def goto(self, url, **_kwargs):
        self.url = url
        self.current = self.pages[url]
        return MagicMock(status=self.current.get("status", 200))

    def wait_for_timeout(self, _ms):
        pass

    def title(self):
        return self.current.get("title", "Divar")


class DynamicNavigationPage:
    url = "https://divar.ir/s/dezful"

    def __init__(self):
        self.reads = 0
        self.partial = [
            {"href": "/s/dezful/real-estate", "title": "املاک"},
            {"href": "/s/dezful/vehicles", "title": "وسایل نقلیه"},
        ]
        self.complete = self.partial + [
            {"href": f"/s/dezful/category-{i}", "title": f"دسته {i}"}
            for i in range(3, 11)
        ]

    def locator(self, _selector):
        page = self

        class DynamicLocator:
            def evaluate_all(self, _script):
                page.reads += 1
                return page.partial if page.reads == 1 else page.complete

        return DynamicLocator()

    def evaluate(self, _script):
        pass

    def wait_for_timeout(self, _ms):
        pass


class CategoryDiscoveryTests(unittest.TestCase):
    def test_catalog_rejects_depth_metadata_below_actual_tree_depth(self):
        catalog = {
            "schema_version": 1, "city": "dezful", "complete": True,
            "stopped_reason": None, "failures": [], "limits": {"max_depth": 1},
            "nodes": [
                {"id": "dezful.root", "title": "ریشه", "url": "https://divar.ir/s/dezful/root",
                 "parent_id": None, "depth": 1, "children": ["dezful.child"],
                 "verified": True, "is_leaf": False},
                {"id": "dezful.child", "title": "فرزند", "url": "https://divar.ir/s/dezful/child",
                 "parent_id": "dezful.root", "depth": 2, "children": [],
                 "verified": True, "is_leaf": True},
            ],
        }
        errors = validate_catalog(catalog)
        self.assertTrue(any("عمق واقعی درخت" in error for error in errors))

    def test_category_discovery_default_depth_matches_complete_catalog(self):
        discovery = CategoryDiscovery(FakePage({}), "dezful")
        self.assertEqual(discovery.max_depth, 9)

    def test_city_landing_waits_for_lazy_category_navigation(self):
        page = DynamicNavigationPage()
        links = _category_links_from_page(
            page, "dezful", settle_dynamic_navigation=True
        )
        self.assertEqual(len(links), 10)
        self.assertEqual(links[0]["url"], "https://divar.ir/s/dezful/real-estate")
        self.assertEqual(links[-1]["url"], "https://divar.ir/s/dezful/category-10")

    def test_category_page_waits_for_hydrated_breadcrumb_navigation(self):
        page = DynamicNavigationPage()
        page.url = "https://divar.ir/s/dezful/detergent-tissue"
        page.partial = []
        page.complete = [
            {"href": "/s/dezful/home-kitchen", "title": "خانه و آشپزخانه"},
            {"href": "/s/dezful/washing-cleaning", "title": "شست‌وشو و نظافت"},
            {"href": "/s/dezful/detergent-tissue", "title": "مواد شوینده و دستمال کاغذی"},
            {"href": "/s/dezful/cleaning-supplies", "title": "لوازم نظافت"},
            {"href": "/s/dezful/clothes-rack", "title": "بندرخت و رخت‌آویز"},
        ]
        links = _category_links_from_page(
            page, "dezful", settle_dynamic_navigation=True
        )
        self.assertEqual(len(links), 5)
        self.assertEqual(
            links[2]["url"],
            "https://divar.ir/s/dezful/detergent-tissue",
        )
        self.assertEqual(
            [item["title"] for item in links[3:]],
            ["لوازم نظافت", "بندرخت و رخت‌آویز"],
        )

    def test_city_landing_roots_are_registered_before_recursive_visits(self):
        root = "https://divar.ir/s/dezful"
        root_slugs = [
            "real-estate", "vehicles", "electronic-devices", "home-kitchen",
            "services", "personal-goods", "entertainment", "social-services",
            "tools-materials-equipment", "jobs",
        ]
        pages = {
            root: {"links": [
                {"href": f"/s/dezful/{slug}", "title": slug}
                for slug in root_slugs
            ]}
        }
        # The first category page also exposes another root after its
        # breadcrumb. Recursive discovery must not turn that root into a child.
        pages[root + "/real-estate"] = {"links": [
            {"href": "/s/dezful/real-estate", "title": "املاک"},
            {"href": "/s/dezful/vehicles", "title": "وسایل نقلیه"},
        ]}
        for slug in root_slugs[1:]:
            pages[root + "/" + slug] = {"links": [
                {"href": "/s/dezful/" + slug, "title": slug},
            ]}

        result = CategoryDiscovery(
            FakePage(pages), "dezful", delay_seconds=0
        ).run(root)
        roots = [
            item for item in result["nodes"] if item["parent_id"] is None
        ]
        self.assertEqual(result["summary"]["root_categories"], 10)
        self.assertEqual(len(roots), 10)
        vehicles = next(
            item for item in result["nodes"]
            if item["url"] == root + "/vehicles"
        )
        self.assertIsNone(vehicles["parent_id"])

    def test_depth_limit_is_cleared_when_node_is_verified_via_shallower_path(self):
        root = "https://divar.ir/s/dezful"
        deep_root = root + "/deep-root"
        shallow_root = root + "/shallow-root"
        chain = [root + f"/deep-{i}" for i in range(1, 8)]
        shared = root + "/shared-leaf"
        pages = {
            root: {"links": [
                {"href": "/s/dezful/deep-root", "title": "شاخه عمیق"},
                {"href": "/s/dezful/shallow-root", "title": "شاخه کم‌عمق"},
            ]},
            deep_root: {"links": [
                {"href": "/s/dezful/deep-root", "title": "شاخه عمیق"},
                {"href": "/s/dezful/deep-1", "title": "عمق ۲"},
            ]},
        }
        for index, url in enumerate(chain):
            next_url = chain[index + 1] if index + 1 < len(chain) else shared
            pages[url] = {"links": [
                {"href": url.replace("https://divar.ir", ""), "title": f"عمق {index + 2}"},
                {"href": next_url.replace("https://divar.ir", ""), "title": "گره مشترک"},
            ]}
        pages[shallow_root] = {"links": [
            {"href": "/s/dezful/shallow-root", "title": "شاخه کم‌عمق"},
            {"href": "/s/dezful/shared-leaf", "title": "گره مشترک"},
        ]}
        pages[shared] = {"links": [
            {"href": "/s/dezful/shared-leaf", "title": "گره مشترک"},
        ]}

        result = CategoryDiscovery(
            FakePage(pages), "dezful", max_depth=8, delay_seconds=0
        ).run(root)
        shared_node = next(item for item in result["nodes"] if item["url"] == shared)
        self.assertTrue(shared_node["verified"])
        self.assertNotEqual(shared_node["status"], "depth_limit")
        self.assertIsNone(result["stopped_reason"])

    def test_depth_limit_truncates_only_branch_and_continues_siblings(self):
        root = "https://divar.ir/s/dezful"
        first = root + "/first"
        deep = root + "/first-child"
        second = root + "/second"
        pages = {
            root: {"links": [
                {"href": "/s/dezful/first", "title": "اول"},
                {"href": "/s/dezful/second", "title": "دوم"},
            ]},
            first: {"links": [
                {"href": "/s/dezful/first", "title": "اول"},
                {"href": "/s/dezful/first-child", "title": "فرزند عمیق"},
            ]},
            second: {"links": [
                {"href": "/s/dezful/second", "title": "دوم"},
            ]},
        }
        result = CategoryDiscovery(
            FakePage(pages), "dezful", max_depth=1, delay_seconds=0
        ).run(root)
        by_url = {item["url"]: item for item in result["nodes"]}
        self.assertEqual(result["stopped_reason"], "max_depth")
        self.assertEqual(by_url[deep]["status"], "depth_limit")
        self.assertTrue(by_url[first]["verified"])
        self.assertTrue(by_url[second]["verified"])
        self.assertEqual(result["summary"]["root_categories"], 2)
        self.assertEqual(result["summary"]["verified"], 2)
        self.assertFalse(result["complete"])

    def test_canonical_url_rejects_listing_external_and_other_city_links(self):
        base = "https://divar.ir/s/dezful"
        self.assertEqual(
            canonical_category_url("/s/dezful/buy-apartment", base, "dezful"),
            "https://divar.ir/s/dezful/buy-apartment",
        )
        self.assertIsNone(canonical_category_url("/v/title/id", base, "dezful"))
        self.assertIsNone(canonical_category_url("https://evil.test/s/dezful/x", base, "dezful"))
        self.assertIsNone(canonical_category_url("/s/tehran/buy-apartment", base, "dezful"))

    def test_discovers_root_and_children_from_breadcrumb_order(self):
        root = "https://divar.ir/s/dezful"
        real, sale = root + "/real-estate", root + "/buy-residential"
        apartment, villa, old = root + "/buy-apartment", root + "/buy-villa", root + "/buy-old-house"
        pages = {
            root: {"links": [
                {"href": "/s/dezful/real-estate", "title": "املاک"},
                {"href": "/s/dezful/vehicles", "title": "وسایل نقلیه"},
            ]},
            real: {"links": [
                {"href": "/s/dezful", "title": "همه آگهی‌ها"},
                {"href": "/s/dezful/real-estate", "title": "املاک"},
                {"href": "/s/dezful/buy-residential", "title": "فروش مسکونی"},
            ]},
            sale: {"links": [
                {"href": "/s/dezful/real-estate", "title": "املاک"},
                {"href": "/s/dezful/buy-residential", "title": "فروش مسکونی"},
                {"href": "/s/dezful/buy-apartment", "title": "آپارتمان"},
                {"href": "/s/dezful/buy-villa", "title": "خانه و ویلا"},
                {"href": "/s/dezful/buy-old-house", "title": "زمین و ملک کلنگی"},
                {"href": "/v/listing/id", "title": "آگهی"},
            ]},
            apartment: {"links": [
                {"href": "/s/dezful/real-estate", "title": "املاک"},
                {"href": "/s/dezful/buy-residential", "title": "فروش مسکونی"},
                {"href": "/s/dezful/buy-apartment", "title": "آپارتمان"},
            ]},
            villa: {"links": [
                {"href": "/s/dezful/real-estate", "title": "املاک"},
                {"href": "/s/dezful/buy-residential", "title": "فروش مسکونی"},
                {"href": "/s/dezful/buy-villa", "title": "خانه و ویلا"},
            ]},
            old: {"links": [
                {"href": "/s/dezful/real-estate", "title": "املاک"},
                {"href": "/s/dezful/buy-residential", "title": "فروش مسکونی"},
                {"href": "/s/dezful/buy-old-house", "title": "زمین و ملک کلنگی"},
            ]},
            root + "/vehicles": {"links": [
                {"href": "/s/dezful/vehicles", "title": "وسایل نقلیه"},
            ]},
        }
        result = CategoryDiscovery(FakePage(pages), "dezful", delay_seconds=0).run(root)
        by_url = {item["url"]: item for item in result["nodes"]}
        self.assertEqual(by_url[sale]["parent_id"], "dezful.real-estate")
        self.assertEqual(by_url[apartment]["parent_id"], "dezful.buy-residential")
        self.assertEqual(by_url[villa]["parent_id"], "dezful.buy-residential")
        self.assertEqual(by_url[old]["parent_id"], "dezful.buy-residential")
        self.assertTrue(by_url[apartment]["is_leaf"])
        self.assertNotIn(root + "/v/listing/id", by_url)
        self.assertEqual(result["summary"]["discovered"], 6)
        self.assertTrue(result["complete"])

    def test_empty_navigation_is_not_reported_as_complete(self):
        root = "https://divar.ir/s/dezful"
        result = CategoryDiscovery(FakePage({root: {"links": []}}), "dezful",
                                   delay_seconds=0).run(root)
        self.assertEqual(result["summary"]["discovered"], 0)
        self.assertFalse(result["complete"])

    def test_http_429_stops_crawl(self):
        root = "https://divar.ir/s/dezful"
        page = FakePage({root: {"links": [], "status": 429}})
        result = CategoryDiscovery(page, "dezful", delay_seconds=0).run(root)
        self.assertEqual(result["stopped_reason"], "http_429")
        self.assertFalse(result["complete"])

    def test_depth_and_page_limits_are_bounded(self):
        with self.assertRaises(ValueError):
            CategoryDiscovery(FakePage({}), "dezful", max_pages=0)
        with self.assertRaises(ValueError):
            CategoryDiscovery(FakePage({}), "dezful", max_depth=13)

    def test_catalog_validation_detects_parent_child_and_duplicate_errors(self):
        catalog = {
            "schema_version": 1, "city": "dezful",
            "nodes": [{
                "id": "dezful.real-estate", "url": "https://divar.ir/s/dezful/real-estate",
                "parent_id": None, "children": ["missing"],
            }],
        }
        errors = validate_catalog(catalog)
        self.assertTrue(any("فرزند ناموجود" in error for error in errors))

    def test_catalog_save_load_is_atomic_and_round_trips(self):
        catalog = {
            "schema_version": 1, "city": "dezful",
            "nodes": [{
                "id": "dezful.real-estate", "title": "املاک",
                "url": "https://divar.ir/s/dezful/real-estate",
                "parent_id": None, "children": [], "depth": 1,
                "is_leaf": True, "verified": True,
            }],
        }
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "dezful.json"
            save_catalog(catalog, path)
            self.assertEqual(load_catalog(path), catalog)


if __name__ == "__main__":
    unittest.main()
