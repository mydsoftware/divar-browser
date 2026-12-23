import json
import tempfile
import unittest
from pathlib import Path

from extraction.detail import (
    CONTACT_BUTTON_CLICK_JS, DETAIL_PAYLOAD_JS, PHONE_VISIBLE_JS,
    parse_detail_payload, reveal_contact_number,
)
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
        self.assertEqual(record["phone"], "")

    def test_dom_extracts_visible_phone_numbers_after_contact_reveal(self):
        self.assertIn("a[href^=\"tel:\"]", DETAIL_PAYLOAD_JS)
        self.assertIn("phonePattern", DETAIL_PAYLOAD_JS)
        self.assertIn("validPhone", DETAIL_PAYLOAD_JS)
        self.assertIn("اطلاعات تماس", CONTACT_BUTTON_CLICK_JS)
        self.assertIn("controls[0].click()", CONTACT_BUTTON_CLICK_JS)
        self.assertIn("data-myd-contact-scope", CONTACT_BUTTON_CLICK_JS)
        self.assertIn("scope.querySelectorAll", PHONE_VISIBLE_JS)
        self.assertIn("a[href^=\"tel:\"]", PHONE_VISIBLE_JS)
        self.assertIn("const pattern", PHONE_VISIBLE_JS)

    def test_reveal_contact_number_clicks_exact_control_and_waits_for_phone(self):
        class FakePage:
            def __init__(self):
                self.evaluate_calls = []
                self.waited = False
            def evaluate(self, script):
                self.evaluate_calls.append(script)
                if script == PHONE_VISIBLE_JS:
                    return False
                return {"status": "clicked"}
            def wait_for_function(self, script, timeout=None):
                self.waited = script == PHONE_VISIBLE_JS and timeout == 7000

        page = FakePage()
        self.assertEqual(reveal_contact_number(page), "revealed")
        self.assertTrue(page.waited)
        self.assertEqual(page.evaluate_calls, [PHONE_VISIBLE_JS, CONTACT_BUTTON_CLICK_JS])

    def test_reveal_contact_number_does_not_click_when_phone_is_already_visible(self):
        class FakePage:
            def __init__(self):
                self.calls = []
            def evaluate(self, script):
                self.calls.append(script)
                return True

        page = FakePage()
        self.assertEqual(reveal_contact_number(page), "already_visible")
        self.assertEqual(page.calls, [PHONE_VISIBLE_JS])

    def test_phone_field_is_backward_compatible_and_optional(self):
        payload = {"url": "https://divar.ir/v/phone-ad", "title": "عنوان", "phone": "+982161234567"}
        record = parse_detail_payload(payload)
        self.assertEqual(record["phone"], "+982161234567")
        self.assertEqual(record["phone_status"], "not_checked")
        old_record = parse_detail_payload({"url": "https://divar.ir/v/old-ad", "title": "قدیمی"})
        self.assertEqual(old_record["phone"], "")
        self.assertEqual(old_record["phone_status"], "not_checked")

    def test_dom_collector_pairs_divar_grouped_table_cells_by_column(self):
        self.assertIn("table.querySelector('tr.kt-group-row__heading')", DETAIL_PAYLOAD_JS)
        self.assertIn("table.querySelector('tr.kt-group-row__data-row')", DETAIL_PAYLOAD_JS)
        self.assertNotIn("heading.nextElementSibling", DETAIL_PAYLOAD_JS)
        self.assertIn("Math.min(labels.length, values.length)", DETAIL_PAYLOAD_JS)
        self.assertIn("value.tagName === 'DD'", DETAIL_PAYLOAD_JS)
        self.assertIn(".kt-base-row.kt-unexpandable-row", DETAIL_PAYLOAD_JS)
        self.assertIn(".kt-unexpandable-row__title", DETAIL_PAYLOAD_JS)
        self.assertIn(".kt-unexpandable-row__value", DETAIL_PAYLOAD_JS)
        self.assertIn("[data-icon]", DETAIL_PAYLOAD_JS)
        self.assertIn(".kt-info-row__title", DETAIL_PAYLOAD_JS)
        self.assertNotIn("if (value) addPair(node.innerText, value.innerText)", DETAIL_PAYLOAD_JS)

    def test_parses_divar_real_estate_attribute_pairs_from_observed_dom(self):
        payload = {
            "url": "https://divar.ir/v/slug/waBM91jK",
            "title": "فروش واحد حکیم ثنایی",
            "price": "‏۱۲,۰۰۰,۰۰۰,۰۰۰ تومان",
            "pricePerMeter": "‏۱۳۱,۸۶۸,۰۰۰ تومان",
            "currency": "تومان",
            "location": "دزفول، خ محتشم کاشانی",
            "attributes": [
                {"label": "متراژ", "value": "۹۱"},
                {"label": "ساخت", "value": "۱۳۹۳"},
                {"label": "اتاق", "value": "۲"},
                {"label": "طبقه", "value": "۵"},
                {"label": "امکانات", "value": "آسانسور", "icon": "elevator"},
                {"label": "امکانات", "value": "پارکینگ", "icon": "parking"},
                {"label": "امکانات", "value": "انباری", "icon": "cabinet"},
            ],
        }
        record = parse_detail_payload(payload)
        self.assertEqual(record["price"], "‏۱۲,۰۰۰,۰۰۰,۰۰۰ تومان")
        self.assertEqual(record["price_per_meter"], "‏۱۳۱,۸۶۸,۰۰۰ تومان")
        self.assertEqual(record["currency"], "تومان")
        self.assertEqual(record["location"], "دزفول، خ محتشم کاشانی")
        self.assertEqual(record["attributes"], [
            {"label": "متراژ", "value": "۹۱"},
            {"label": "ساخت", "value": "۱۳۹۳"},
            {"label": "اتاق", "value": "۲"},
            {"label": "طبقه", "value": "۵"},
            {"label": "امکانات", "value": "آسانسور", "icon": "elevator"},
            {"label": "امکانات", "value": "پارکینگ", "icon": "parking"},
            {"label": "امکانات", "value": "انباری", "icon": "cabinet"},
        ])

    def test_filters_divar_ui_prompts_and_non_ad_images(self):
        payload = {
            "url": "https://divar.ir/v/slug/waBM91jK",
            "title": "عنوان کامل آگهی",
            "price": "۱۲۰۰۰۰۰۰۰۰۰ تومان",
            "location": "دزفول",
            "attributes": [
                {"label": "تصویر‌ها برای همین ملک است؟", "value": "خیر"},
                {"label": "متراژ", "value": "۹۱"},
                {"label": "طبقه", "value": "۵"},
            ],
            "imageUrls": [
                "https://s100.divarcdn.com/web-assets/publics/android-chrome-512x512.png",
                "https://mapimage.divarcdn.com/v8/mapimage?x=1",
                "https://s100.divarcdn.com/static/photo/neda/webp_post/example.webp",
            ],
        }
        record = parse_detail_payload(payload)
        self.assertEqual(record["attributes"], [
            {"label": "متراژ", "value": "۹۱"},
            {"label": "طبقه", "value": "۵"},
        ])
        self.assertEqual(record["image_urls"], [
            "https://s100.divarcdn.com/static/photo/neda/webp_post/example.webp"
        ])
        self.assertEqual(record["warnings"], [])

    def test_reports_only_fields_that_are_actually_missing(self):
        record = parse_detail_payload({
            "url": "https://divar.ir/v/partial",
            "title": "عنوان",
            "attributes": [{"label": "اتاق", "value": "۲"}],
        })
        self.assertEqual(record["warnings"], [
            "قیمت از DOM یا متادیتای قابل دسترس استخراج نشد.",
            "موقعیت مکانی از DOM یا متادیتای قابل دسترس استخراج نشد.",
        ])

    def test_prefers_real_estate_schema_over_generic_website_schema(self):
        payload = {
            "url": "https://divar.ir/v/ad-schema",
            "jsonLd": [{
                "@graph": [
                    {"@type": "WebSite", "name": "سایت دیوار"},
                    {"@type": "Apartment", "name": "آپارتمان واقعی"},
                ]
            }],
        }
        record = parse_detail_payload(payload)
        self.assertEqual(record["title"], "آپارتمان واقعی")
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
