from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

from tw_law_lean.source import Law, Paragraph, read_law
from tw_law_lean.structure import _text, apply_structure
from tw_law_lean.references import Checker


ROOT = Path(__file__).resolve().parents[1]
CODE = "G0400043"
EXPECTED = {
    "11": (5, 472, "f4178492c62296d0503a91a59fe0f16574ec166abe431b55dd50fbfb5c7e3d51"),
    "18": (10, 931, "beb8262b285b6fd8ae114ccfadf8e60b5d2d06f8ea2bf56e37827a88f953d7de"),
}


class LegacyLawAllTests(unittest.TestCase):
    def test_legacy_layout_is_opt_in_and_recovers_pinned_articles(self):
        path = ROOT / "examples" / "structure" / "G0400043.html"
        with self.assertRaisesRegex(ValueError, "缺少法規名稱或條文"):
            read_law(path, CODE)
        page = read_law(path, CODE, legacy_layout=True)
        self.assertEqual(page.revision, "民國 98 年 09 月 25 日")
        for article, (count, length, digest) in EXPECTED.items():
            paragraphs = page.articles[article]
            self.assertEqual(len(paragraphs), count)
            text = _text(paragraphs)
            self.assertEqual(len(text), length)
            self.assertEqual(sha256(text.encode()).hexdigest(), digest)
        self.assertEqual(tuple(page.articles["11"][2].items), tuple(range(1, 6)))
        self.assertEqual(tuple(page.articles["18"][1].items), tuple(range(1, 22)))

    def test_manifest_reconciles_full_text_for_both_articles(self):
        path = ROOT / "examples" / "structure" / "G0400043.html"
        page = read_law(path, CODE, legacy_layout=True)
        articles = {a: [Paragraph(_text(page.articles[a]), {})] for a in EXPECTED}
        law = Law(CODE, page.title, "20090925", "", articles, set(), "synthetic")
        with TemporaryDirectory() as directory:
            manifest = Path(directory) / "sources.json"
            manifest.write_text(json.dumps([{
                "law": CODE, "snapshot": str(path), "legacy_layout": True,
                "articles": ["11", "18"],
            }]), encoding="utf-8")
            apply_structure({CODE: law}, manifest)
        for article in EXPECTED:
            self.assertEqual(law.articles[article], page.articles[article])
        self.assertEqual(set(law.structure_sources), {"11", "18"})

    def test_citations_from_articles_eleven_and_eighteen_exist(self):
        page = read_law(ROOT / "examples" / "structure" / "G0400043.html", CODE,
                        legacy_layout=True)
        law = Law(CODE, page.title, "20090925", "", page.articles, set(), "synthetic")
        refs = [r for r in Checker({CODE: law}).scan(law)
                if r.source.article in {"11", "18"}]
        self.assertEqual(len(refs), 13)
        self.assertTrue(all(r.status == "exists" for r in refs))


if __name__ == "__main__":
    unittest.main()
