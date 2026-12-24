import json
import tempfile
import unittest
from pathlib import Path

from categories.explorer import (
    category_path,
    catalog_path_for_city,
    city_from_divar_url,
    load_city_catalog,
    matching_node_ids,
)


def sample_catalog():
    return {
        "schema_version": 1,
        "city": "dezful",
        "complete": True,
        "stopped_reason": None,
        "failures": [],
        "summary": {"discovered": 3, "root_categories": 1},
        "nodes": [
            {
                "id": "dezful.home-kitchen", "title": "خانه و آشپزخانه",
                "city": "dezful", "url": "https://divar.ir/s/dezful/home-kitchen",
                "parent_id": None, "depth": 1, "is_leaf": False,
                "verified": True, "status": "verified",
                "children": ["dezful.washing-cleaning"],
            },
            {
                "id": "dezful.washing-cleaning", "title": "شست‌وشو و نظافت",
                "city": "dezful", "url": "https://divar.ir/s/dezful/washing-cleaning",
                "parent_id": "dezful.home-kitchen", "depth": 2, "is_leaf": False,
                "verified": True, "status": "verified",
                "children": ["dezful.detergent-tissue"],
            },
            {
                "id": "dezful.detergent-tissue", "title": "مواد شوینده",
                "city": "dezful", "url": "https://divar.ir/s/dezful/detergent-tissue",
                "parent_id": "dezful.washing-cleaning", "depth": 3, "is_leaf": True,
                "verified": True, "status": "verified", "children": [],
            },
        ],
    }


class CategoryExplorerHelperTests(unittest.TestCase):
    def test_dialog_module_imports_without_creating_a_window(self):
        from ui.category_explorer import CategoryExplorerDialog
        self.assertTrue(callable(CategoryExplorerDialog))

    def test_city_is_extracted_only_from_divar_city_urls(self):
        self.assertEqual(city_from_divar_url("https://divar.ir/s/dezful/buy-apartment"), "dezful")
        self.assertEqual(city_from_divar_url("https://divar.ir/s/tehran"), "tehran")
        self.assertIsNone(city_from_divar_url("https://example.com/s/dezful"))
        self.assertIsNone(city_from_divar_url("https://divar.ir/v/title/id"))
        self.assertIsNone(city_from_divar_url("https://divar.ir/"))

    def test_catalog_path_rejects_invalid_city(self):
        with self.assertRaises(ValueError):
            catalog_path_for_city(".", "../dezful")

    def test_matching_keeps_ancestors_but_not_unrelated_branches(self):
        catalog = sample_catalog()
        self.assertEqual(
            matching_node_ids(catalog, "مواد شوینده"),
            {
                "dezful.home-kitchen",
                "dezful.washing-cleaning",
                "dezful.detergent-tissue",
            },
        )
        self.assertEqual(len(matching_node_ids(catalog, "")), 3)

    def test_category_path_is_root_to_selected_node(self):
        path = category_path(sample_catalog(), "dezful.detergent-tissue")
        self.assertEqual(
            [node["id"] for node in path],
            [
                "dezful.home-kitchen",
                "dezful.washing-cleaning",
                "dezful.detergent-tissue",
            ],
        )

    def test_category_path_rejects_unknown_node(self):
        with self.assertRaises(KeyError):
            category_path(sample_catalog(), "missing")

    def test_load_city_catalog_validates_city_and_schema(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "categories" / "catalogs" / "dezful.json"
            target.parent.mkdir(parents=True)
            target.write_text(json.dumps(sample_catalog(), ensure_ascii=False), encoding="utf-8")
            loaded = load_city_catalog(folder, "dezful")
            self.assertEqual(loaded["city"], "dezful")
            tehran_path = Path(folder) / "categories" / "catalogs" / "tehran.json"
            tehran_path.write_text(json.dumps(sample_catalog(), ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_city_catalog(folder, "tehran")


if __name__ == "__main__":
    unittest.main()
