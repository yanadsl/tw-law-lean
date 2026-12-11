import json
from hashlib import sha256
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest

from tw_law_lean.source import Law, Paragraph, read_law
from tw_law_lean.structure import _grid_cells, _without_space, apply_structure


ROOT = Path(__file__).resolve().parents[1]
CASES = (
    ("D0120029", "118", 21, ("line", "table"), "3943c116bffba71ec7ab2c405d6607d2b539e34ae210640fac0d129caf6b726c"),
    ("D0120029", "157", 34, ("line", "table"), "bc3a89eec09ba880940ee4cdc8a509dc695e904d039a3fc59d65de339242616c"),
    ("D0070115", "33", 20, ("line", "table", "line", "line", "line", "line", "line", "line", "line"),
     "6c13f3a198c3919bec6f27c441f95956e4df9f18154dbd180f11ba5d531c6da3"),
    ("H0070030", "4", 14, ("line", "table", "line", "line"),
     "1d1215bb2559148d116e0162e0416bffe8b0c815ef18fcfd11dfa3958b7c97fb"),
)


class InlineTableTests(unittest.TestCase):
    def test_dom_order_tables_preserve_text_and_article_paragraphs(self):
        for code, article, expected_cells, expected_order, expected_digest in CASES:
            with self.subTest(law=code, article=article):
                snapshot = ROOT / "examples" / "structure" / f"{code}.html"
                page = read_law(snapshot, code)
                revision = re.fullmatch(r"民國\s*(\d+)\s*年\s*(\d+)\s*月\s*(\d+)\s*日", page.revision)
                self.assertIsNotNone(revision)
                year, month, day = map(int, revision.groups())
                segments = page.inline_segments[article]
                ordered = "".join(text for _, text in segments)
                lines = "".join(text for kind, text in segments if kind.startswith("line-"))
                order = tuple("table" if kind == "table" else "line" for kind, _ in segments)
                self.assertEqual(sum(kind == "table" for kind, _ in segments), 1)
                self.assertEqual(order, expected_order)
                self.assertEqual(len(page.inline_tables[article]), 1)
                cells = _grid_cells(page.inline_tables[article][0])
                self.assertEqual(len(cells), expected_cells)
                ordered_normalized = _without_space(ordered)
                self.assertEqual(sha256(ordered_normalized.encode()).hexdigest(), expected_digest)

                raw = Paragraph(ordered, {})
                law = Law(code, page.title, f"{year + 1911:04}{month:02}{day:02}", "",
                          {article: [raw]}, set(), "synthetic")
                with TemporaryDirectory() as directory:
                    manifest = Path(directory) / "manifest.json"
                    manifest.write_text(json.dumps([{
                        "law": code, "snapshot": str(snapshot), "inline_tables": [article],
                    }]), encoding="utf-8")
                    apply_structure({code: law}, manifest)

                self.assertEqual(len(law.articles[article]), len(page.articles[article]))
                self.assertEqual(law.articles[article], page.articles[article])
                self.assertEqual(_without_space(lines), _without_space(
                    "".join(p.text + "".join(p.items.values()) for p in law.articles[article])
                ))
                self.assertEqual(law.source_cells[article], cells)

    def test_dom_order_mismatch_is_rejected(self):
        code, article, *_ = CASES[-1]
        snapshot = ROOT / "examples" / "structure" / f"{code}.html"
        page = read_law(snapshot, code)
        parsed_date = re.fullmatch(r"民國\s*(\d+)\s*年\s*(\d+)\s*月\s*(\d+)\s*日", page.revision)
        year, month, day = map(int, parsed_date.groups())
        law = Law(code, page.title, f"{year + 1911:04}{month:02}{day:02}", "",
                  {article: [Paragraph("不同條文", {})]}, set(), "synthetic")
        with TemporaryDirectory() as directory:
            manifest = Path(directory) / "manifest.json"
            manifest.write_text(json.dumps([{
                "law": code, "snapshot": str(snapshot), "inline_tables": [article],
            }]), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "內嵌表格與整批資料文字不同"):
                apply_structure({code: law}, manifest)


if __name__ == "__main__":
    unittest.main()
