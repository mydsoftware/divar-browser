import tempfile
import unittest
from pathlib import Path

from openpyxl import load_workbook

from extraction.excel_export import HEADERS, export_records


class ExcelExportTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.path = Path(self.temp_dir.name) / "exports" / "extracted_ads.xlsx"

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_export_writes_phone_and_profile_metadata_as_text(self):
        result = export_records(
            [{
                "ad_id": "ad-1",
                "url": "https://divar.ir/v/ad-1",
                "title": "آپارتمان",
                "phone": "+989121234567",
                "phone_status": "revealed",
                "price": "۵ میلیارد",
                "attributes": {"rooms": "2"},
                "image_urls": ["https://example.test/a.jpg"],
                "warnings": [],
            }],
            self.path,
            profile_id="p-one",
            profile_name="پروفایل اول",
            keyword="آپارتمان",
        )

        workbook = load_workbook(self.path, data_only=True)
        sheet = workbook["آگهی‌ها"]
        self.assertEqual(tuple(cell.value for cell in sheet[1]), HEADERS)
        self.assertEqual(sheet.max_row, 2)
        self.assertEqual(sheet.cell(2, 1).value, "p-one")
        self.assertEqual(sheet.cell(2, 2).value, "پروفایل اول")
        self.assertEqual(sheet.cell(2, 11).value, "+989121234567")
        self.assertEqual(sheet.cell(2, 11).number_format, "@")
        self.assertEqual(sheet.cell(2, 12).value, "revealed")
        self.assertEqual(sheet.cell(2, 18).hyperlink.target, "https://divar.ir/v/ad-1")
        self.assertEqual(result["added"], 1)
        self.assertEqual(result["updated"], 0)
        self.assertTrue(sheet.sheet_view.rightToLeft)
        workbook.close()

    def test_export_upserts_existing_ad_without_duplicate_rows(self):
        first = {
            "ad_id": "ad-1",
            "url": "https://divar.ir/v/ad-1",
            "title": "عنوان قبلی",
            "phone": "09120000000",
        }
        second = {
            **first,
            "title": "عنوان جدید",
            "phone": "09121111111",
            "phone_status": "revealed",
        }
        export_records([first], self.path, profile_id="p-one", profile_name="اول", keyword="الف")
        result = export_records(
            [second, {**first, "ad_id": "ad-2", "url": "https://divar.ir/v/ad-2"}],
            self.path,
            profile_id="p-one",
            profile_name="اول",
            keyword="ب",
        )

        workbook = load_workbook(self.path, data_only=True)
        sheet = workbook["آگهی‌ها"]
        self.assertEqual(sheet.max_row, 3)
        self.assertEqual(sheet.cell(2, 6).value, "عنوان جدید")
        self.assertEqual(sheet.cell(2, 11).value, "09121111111")
        self.assertEqual(result["added"], 1)
        self.assertEqual(result["updated"], 1)
        self.assertEqual(result["total"], 2)
        workbook.close()

    def test_untrusted_text_is_not_written_as_formula(self):
        export_records(
            [{
                "ad_id": "ad-1",
                "url": "https://divar.ir/v/ad-1",
                "title": "=HYPERLINK(\\"https://example.test\\",\\"click\\")",
                "phone": "09120000000",
            }],
            self.path,
            profile_id="p-one",
            profile_name="اول",
        )
        workbook = load_workbook(self.path, data_only=False)
        sheet = workbook["آگهی‌ها"]
        self.assertEqual(sheet.cell(2, 6).data_type, "s")
        self.assertTrue(sheet.cell(2, 6).value.startswith("'="))
        workbook.close()


if __name__ == "__main__":
    unittest.main()
