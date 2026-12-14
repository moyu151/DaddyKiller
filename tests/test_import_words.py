"""Unit tests for import_words.py."""

import tempfile
import unittest
from pathlib import Path

from db import Database
from import_words import import_words_file, parse_words


class TestImportWords(unittest.TestCase):
    def test_parse_and_import_forbidden_and_delete(self) -> None:
        raw = "# comment\n\n词一\n词二, 词三\n词一\n"
        self.assertEqual(parse_words(raw), ["词一", "词二", "词三"])

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_path = tmp_path / "test.db"
            words_file = tmp_path / "words.txt"
            words_file.write_text(raw, encoding="utf-8")

            added, skipped = import_words_file(words_file, db_path=db_path)
            self.assertEqual((added, skipped), (3, 0))

            # Re-importing same file skips duplicates
            added2, skipped2 = import_words_file(words_file, db_path=db_path)
            self.assertEqual((added2, skipped2), (0, 3))

            # Importing as delete_keywords skips words already in forbidden keywords
            del_file = tmp_path / "del.txt"
            del_file.write_text("词一\n仅删词A\n", encoding="utf-8")
            added3, skipped3 = import_words_file(
                del_file, db_path=db_path, kind="delete"
            )
            self.assertEqual((added3, skipped3), (1, 1))

            db = Database(db_path)
            try:
                self.assertIn("词一", db.get_keywords(0))
                self.assertEqual(db.get_delete_keywords(0), ["仅删词A"])
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()
