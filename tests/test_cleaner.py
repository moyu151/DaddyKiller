"""Unit tests for cleaner.py."""

import unittest

from cleaner import compact_text, normalize_digits_text, normalize_text


class TestCleaner(unittest.TestCase):
    def test_normalize_nfkc_and_whitespace(self) -> None:
        self.assertEqual(normalize_text("ＡＢＣ　１２３   Hello"), "abc 123 hello")

    def test_normalize_strips_zero_width_chars(self) -> None:
        raw = "微\u200b信\u200c：\u200dabc\ufeff_123\u00ad45"
        self.assertEqual(normalize_text(raw), "微信:abc_12345")

    def test_normalize_traditional_to_simplified(self) -> None:
        raw = "廣告兼職微信頻道資源賭博發票約砲二維碼"
        self.assertEqual(normalize_text(raw), "广告兼职微信频道资源赌博发票约炮二维码")

    def test_compact_defeats_emoji_and_punctuation(self) -> None:
        self.assertEqual(compact_text("加➕薇✨信：abc_12345"), "加薇信abc12345")

    def test_compact_replaces_cyrillic_homoglyphs_and_circled_digits(self) -> None:
        # Cyrillic а, е, о, р, с, х + circled digits ①②③④⑤
        raw = "wх:аеорс①②③④⑤"
        self.assertEqual(compact_text(raw), "wxaeopc12345")

    def test_normalize_digits_chinese_numerals(self) -> None:
        raw = "联系：一三八 零零一三 八零零零"
        self.assertIn("13800138000", normalize_digits_text(raw))

    def test_normalize_digits_yao_and_uppercase(self) -> None:
        raw = "电话 幺叁玖-零零壹叁-捌零零零"
        self.assertIn("13900138000", normalize_digits_text(raw))


if __name__ == "__main__":
    unittest.main()
