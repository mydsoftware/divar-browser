import unittest

from extraction.search import normalize_keyword_request


class KeywordSearchValidationTests(unittest.TestCase):
    def test_normalizes_keyword_and_count(self):
        self.assertEqual(
            normalize_keyword_request({
                "keyword": "  آپارتمان دزفول  ",
                "target_count": "25",
                "message": " سلام ",
            }),
            {"keyword": "آپارتمان دزفول", "target_count": 25, "message": "سلام"},
        )

    def test_rejects_empty_keyword(self):
        with self.assertRaisesRegex(ValueError, "کلمه کلیدی"):
            normalize_keyword_request({"keyword": "  ", "target_count": 5})

    def test_rejects_invalid_count(self):
        for value in ("0", "-1", "abc", ""):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_keyword_request({"keyword": "خانه", "target_count": value})

    def test_rejects_oversized_input(self):
        with self.assertRaises(ValueError):
            normalize_keyword_request({"keyword": "x" * 161, "target_count": 1})
        with self.assertRaises(ValueError):
            normalize_keyword_request({
                "keyword": "خانه", "target_count": 1, "message": "x" * 2001
            })


if __name__ == "__main__":
    unittest.main()
