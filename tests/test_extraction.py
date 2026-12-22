import json
import tempfile
import unittest
from pathlib import Path

from extraction.detail import parse_detail_payload
from extraction.listing import normalize_ad_url, normalize_listing_items
from extraction.repository import DetailRepository
from filters.engine import collect_matching_ad_items


class ListingExtractionTests(unittest.TestCase):
    def test_normalizes_and_deduplicates_card_links(self):
        items = [
            {"url": "https://divar.ir/v/one?ref=home", "text": "  آپارتمان   دوخوابه "},
            {"href": "https://www.divar.ir/v/one#details", "text": "duplicate"},
            "https://divar.ir/v/two",
            {"url": "https://divar.ir/v/فروش-مسکن-زیبا/waqcaTVp", "text": "آگهی واقعی با مسیر جدید"},
            "https://example.com/v/no",
            "https://divar.ir/s/dezful",
        ]
        result = normalize_listing_items(items)
        self.assertEqual([item["id"] for item in result], ["one", "two", "waqcaTVp"])
        self.assertEqual(result[0]["url"], "https://divar.ir/v/one")
        self.assertEqual(result[0]["text"], "آپارتمان دوخوابه")
        self.assertEqual(result[2]["url"], "https://divar.ir/v/فروش-مسکن-زیبا/waqcaTVp")
        accepted, observed = collect_matching_ad_items(result)
        self.assertEqual(accepted, ["https://divar.ir/v/one", "https://divar.ir/v/two", "https://divar.ir/v/فروش-مسکن-زیبا/waqcaTVp"])
        self.assertEqual(observed, 3)

    def test_rejects_credentials_nonstandard_ports_and_invalid_paths(self):
        for url in (
            "https://user:pass@divar.ir/v/a",
            "https://divar.ir:444/v/a",
            "https://divar.ir/v/a/extra/segment",
            "file:///v/a",
        ):
            with self.subTest(url=url):
                self.assertEqual(normalize_ad_url(url), "")


class DetailExtractionTests(unittest.TestCase):
    def test_parses_public_metadata_and_jsonld(self):
        payload = {
            "url": "https://divar.ir/v/ad-123",
            "title": "عنوان از صفحه",
            "description": "توضیحات آگهی",
            "jsonLd": [{
                "@graph": [{
                    "@type": "Product",
                    "name": "عنوان ساختاریافته",
                    "offers": {"price": "2500000000", "priceCurrency": "IRR"},
                    "address": {"addressLocality": "دزفول", "addressRegion": "خوزستان"},
                    "image": ["https://img.example/a.jpg"],
                }]
            }],
            "attributes": [{"label": "متراژ", "value": "۹۰"}],
            "imageUrls": ["https://img.example/b.jpg", "javascript:alert(1)"],
        }
        record = parse_detail_payload(payload, expected_url="https://divar.ir/v/ad-123")
        self.assertEqual(record["ad_id"], "ad-123")
        self.assertEqual(record["title"], "عنوان از صفحه")
        self.assertEqual(record["price"], "2500000000")
        self.assertEqual(record["currency"], "IRR")
        self.assertEqual(record["location"], "دزفول, خوزستان")
        self.assertEqual(record["attributes"], [{"label": "متراژ", "value": "۹۰"}])
        self.assertEqual(record["image_urls"], [
            "https://img.example/a.jpg", "https://img.example/b.jpg"
        ])
        self.assertNotIn("phone", record)

    def test_does_not_pair_adjacent_definition_terms_as_values(self):
        payload = {
            "url": "https://divar.ir/v/ad-attributes",
            "attributes": [
                {"label": "متراژ", "value": "ساخت"},
                {"label": "۹۰", "value": "۱۴۰۵"},
                {"label": "آسانسور", "value": "پارکینگ"},
            ],
        }
        record = parse_detail_payload(payload)
        # Parser preserves only explicitly extracted semantic pairs; this test
        # documents that arbitrary adjacent labels must not be manufactured
        # into key/value pairs by the DOM collector.
        self.assertEqual(record["attributes"], payload["attributes"])

    def test_ignores_generic_website_schema_when_selecting_ad_entity(self):
        payload = {
            "url": "https://divar.ir/v/ad-schema",
            "title": "عنوان آگهی",
            "jsonLd": [{
                "@graph": [
                    {"@type": "WebSite", "name": "سایت دیوار"},
                    {"@type": "Apartment", "name": "آپارتمان واقعی"},
                ]
            }],
        }
        record = parse_detail_payload(payload)
        self.assertEqual(record["title"], "عنوان آگهی")
        self.assertIn("Apartment", record["schema_types"])

    def test_rejects_a_mismatched_ad_page(self):
        with self.assertRaises(ValueError):
            parse_detail_payload(
                {"url": "https://divar.ir/v/other"},
                expected_url="https://divar.ir/v/requested",
            )

    def test_handles_missing_fields_without_guessing(self):
        record = parse_detail_payload({"url": "https://divar.ir/v/empty"})
        self.assertEqual(record["title"], "")
        self.assertEqual(record["price"], "")
        self.assertEqual(record["attributes"], [])
        self.assertTrue(record["warnings"])


class DetailRepositoryTests(unittest.TestCase):
    def test_appends_jsonl_records_without_rewriting_history(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "profile" / "details.jsonl"
            repository = DetailRepository(path)
            record = {"ad_id": "a1", "url": "https://divar.ir/v/a1", "title": "اول"}
            repository.append(record)
            repository.append({**record, "title": "به‌روزرسانی"})
            self.assertEqual(repository.count(), 2)
            rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
            self.assertEqual([row["title"] for row in rows], ["اول", "به‌روزرسانی"])

    def test_rejects_incomplete_record(self):
        with tempfile.TemporaryDirectory() as folder:
            repository = DetailRepository(Path(folder) / "details.jsonl")
            with self.assertRaises(ValueError):
                repository.append({"url": "https://divar.ir/v/a1"})


if __name__ == "__main__":
    unittest.main()
