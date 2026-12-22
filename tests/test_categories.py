import unittest

from categories import (
    CATEGORIES,
    category_settings,
    get_fields,
    list_categories,
    list_subcategories,
    normalize_filter_values,
    validate_category_selection,
)


class CategoryRegistryTests(unittest.TestCase):
    def test_initial_categories_and_subcategories_are_registered(self):
        self.assertEqual(
            {key for key, _label in list_categories()},
            {"real_estate", "vehicle", "mobile", "employment", "goods"},
        )
        self.assertIn(("residential_sale", "فروش مسکونی"), list_subcategories("real_estate"))

    def test_category_fields_are_specific_and_defensively_copied(self):
        property_fields = {item["id"] for item in get_fields("real_estate")}
        vehicle_fields = {item["id"] for item in get_fields("vehicle")}
        self.assertIn("area_min", property_fields)
        self.assertIn("gearbox", vehicle_fields)
        self.assertNotIn("gearbox", property_fields)
        fields = get_fields("real_estate")
        fields.clear()
        self.assertTrue(get_fields("real_estate"))

    def test_filter_values_are_validated_and_unknown_fields_are_ignored(self):
        self.assertEqual(
            normalize_filter_values("real_estate", {
                "price_min": " 1000 ", "rooms": "2", "unknown": "ignored",
                "area_max": "",
            }),
            {"price_min": "1000", "rooms": "2"},
        )
        with self.assertRaises(ValueError):
            normalize_filter_values("vehicle", {"year_min": "-1"})
        with self.assertRaises(ValueError):
            normalize_filter_values("vehicle", {"gearbox": "spaceship"})
        with self.assertRaises(ValueError):
            normalize_filter_values("vehicle", {"year_min": "1400.5"})
        with self.assertRaises(ValueError):
            normalize_filter_values("real_estate", {"price_min": "900", "price_max": "100"})

    def test_category_settings_keep_filter_sets_separate(self):
        values = category_settings(
            "real_estate", "residential_sale",
            {
                "real_estate": {"area_min": "100"},
                "vehicle": {"year_min": "1400", "gearbox": "manual"},
            },
        )
        self.assertEqual(values["category_id"], "real_estate")
        self.assertEqual(values["category_filter_sets"]["real_estate"], {"area_min": "100"})
        self.assertEqual(
            values["category_filter_sets"]["vehicle"],
            {"year_min": "1400", "gearbox": "manual"},
        )
        with self.assertRaises(ValueError):
            validate_category_selection("real_estate", "car")

    def test_new_category_can_be_added_without_changing_registry_api(self):
        # The public API consumes registry entries rather than a fixed category enum.
        self.assertIsInstance(CATEGORIES["goods"]["fields"], list)
        self.assertIn("title", {field["id"] for field in get_fields("goods")})


if __name__ == "__main__":
    unittest.main()
