import csv
import json
import shutil
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from tw_law_lean.bulk import read_corpus
from tw_law_lean.history import History
from tw_law_lean.references import Checker, Target
from tw_law_lean.source import number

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
        cls.corpus = read_corpus(ROOT / "data" / "ChLaw.zip")
        aliases = json.loads((ROOT / "examples" / "aliases.json").read_text(encoding="utf-8"))
        cls.checker = Checker(cls.corpus, aliases, historical_snapshots=cls.history.snapshots,
                              reading_dates=cls.history.reading_dates)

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
        with (ROOT / "results" / "review.csv").open(encoding="utf-8-sig", newline="") as file:
            rows = [row for row in csv.DictReader(file)
                    if row["原因"] == "dated_version_not_loaded:B0000001@20201225"]
        self.assertEqual(len(rows), 16)
        statuses = Counter()
        targets = Counter()
        for row in rows:
            source = Target("B0000002", row["來源條"], int(row["來源項"]))
            found = [reference for reference in self.checker.scan_text(row["上下文"], source)
                     if reference.text == row["引用片段"]]
            self.assertEqual(len(found), 1, row["引用片段"])
            reference = self.history.apply(self.corpus["B0000002"], found[0], self.corpus)
            statuses[(reference.status, reference.reason)] += 1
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
