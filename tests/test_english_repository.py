"""Offline regression tests for the GitHub English-only policy."""
import importlib.util
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("check_english_repository", ROOT / "scripts/check_english_repository.py")
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)

class EnglishRepositoryTests(unittest.TestCase):
    def test_japanese_unicode_is_rejected(self):
        self.assertTrue(MODULE.has_japanese("\u65e5\u672c\u8a9e"))
        self.assertTrue(MODULE.has_japanese("\u30c6\u30b9\u30c8"))
        self.assertFalse(MODULE.has_japanese("English documentation for REQ-073"))

    def test_japanese_document_body_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "document.md").write_text("\u8a66\u9a13", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "JAPANESE_CONTENT"):
                MODULE.validate_paths(["document.md"], root)

    def test_japanese_filename_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "JAPANESE_PATH"):
                MODULE.validate_paths(["\u624b\u9806.md"], Path(tmp))

    def test_english_source_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "guide.md").write_text("Manual test procedure", encoding="utf-8")
            self.assertEqual(MODULE.validate_paths(["guide.md"], root), 1)

if __name__ == "__main__":
    unittest.main()
