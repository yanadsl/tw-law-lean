import json
import shutil
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from tw_law_lean.history import History
from tw_law_lean.references import Checker
from tw_law_lean.source import Law, Paragraph, number

ROOT = Path(__file__).resolve().parents[1]
HISTORICAL = ROOT / "examples" / "historical"
READING_DATE = "20201225"
MOJ_REVISION = "20210113"


class CivilReadingDateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.entry = next(
            entry for entry in json.loads((HISTORICAL / "links.json").read_text(encoding="utf-8"))
            if entry.get("historical_law") == "B0000001"
            and entry.get("historical_revision") == MOJ_REVISION
        )
        cls.temp = tempfile.TemporaryDirectory(prefix="civil-reading-date-")
        cls.staging = Path(cls.temp.name)
        for filename in [cls.entry["snapshot"]] + [
            evidence["snapshot"] for evidence in cls.entry["reading_evidence"]
        ]:
            shutil.copyfile(HISTORICAL / filename, cls.staging / filename)
        cls.manifest = cls.staging / "links.json"
        cls.manifest.write_text(json.dumps([cls.entry], ensure_ascii=False), encoding="utf-8")
        cls.history = History(cls.manifest)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_full_moj_edition_is_linked_to_verified_reading_date(self):
        self.assertEqual(self.history.reading_dates[f"B0000001@{READING_DATE}"],
                         f"B0000001@{MOJ_REVISION}")
        edition = self.history.snapshots[f"B0000001@{MOJ_REVISION}"]
        self.assertEqual((edition.title, edition.revision), ("民法", MOJ_REVISION))
        self.assertEqual(edition.amendment_deletions, frozenset({"981", "990"}))

    def test_all_sixteen_review_citations_resolve_against_the_full_edition(self):
        general = Law("B0000002", "民法總則施行法", MOJ_REVISION, "", {
            "3-1": [Paragraph(
                "中華民國一百零九年十二月二十五日修正之民法第十二條及第十三條，自一百十二年一月一日施行。", {}
            )],
        }, set(), "test")
        family = Law("B0000005", "民法親屬編施行法", MOJ_REVISION, "", {
            "4-2": [
                Paragraph("中華民國一百零九年十二月二十五日修正之民法第九百七十三條、第九百八十條、"
                          "第九百八十一條、第九百九十條、第一千零四十九條、第一千零七十七條、第一千零九十一條、"
                          "第一千一百二十七條及第一千一百二十八條，自一百十二年一月一日施行。", {}),
                Paragraph("中華民國一百零九年十二月二十五日修正之民法第九百九十條、第一千零七十七條、"
                          "第一千零九十一條、第一千一百二十七條及第一千一百二十八條施行前結婚，"
                          "修正施行後未滿十八歲者，於滿十八歲前仍適用修正施行前之規定。", {}),
            ],
        }, set(), "test")
        civil = Law("B0000001", "民法", MOJ_REVISION, "", {}, set(), "test")
        corpus = {law.code: law for law in (civil, general, family)}
        checker = Checker(corpus, historical_snapshots=self.history.snapshots,
                          reading_dates=self.history.reading_dates)
        statuses = Counter()
        targets = Counter()
        for source in (general, family):
            for ref in checker.scan(source):
                reference = self.history.apply(source, ref, corpus)
                statuses[(reference.status, reference.reason)] += 1
                self.assertIsNotNone(reference.target, reference.text)
                targets[reference.target.article] += 1
        self.assertEqual(statuses, Counter({
            ("exists", "historical_verified"): 13,
            ("exists", "historical_deletion_verified"): 3,
        }))
        self.assertEqual(targets, Counter({
            "12": 1, "13": 1, "973": 1, "980": 1, "981": 1, "990": 2,
            "1049": 1, "1077": 2, "1091": 2, "1127": 2, "1128": 2,
        }))

    def test_reading_evidence_rejects_a_missing_declared_article(self):
        invalid = json.loads(json.dumps(self.entry, ensure_ascii=False))
        invalid["reading_evidence"][0]["articles"].append("9999")
        manifest = self.staging / "invalid-links.json"
        manifest.write_text(json.dumps([invalid], ensure_ascii=False), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "分編.*缺少第 9999 條"):
            History(manifest)

    def test_chinese_article_number_with_zero_before_implicit_ten(self):
        self.assertEqual(number("一千零十"), 1010)
        self.assertEqual(number("一千零一十"), 1010)
        self.assertEqual(number("一千零三十"), 1030)


if __name__ == "__main__":
    unittest.main()
