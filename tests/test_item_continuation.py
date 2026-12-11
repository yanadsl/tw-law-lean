import unittest

from tw_law_lean.references import Checker, Target
from tw_law_lean.source import Law, Paragraph


def law(code, title, articles):
    return Law(code, title, "20110825", "", articles, set(), "test")


def numbered_items(count):
    return {i: f"{i}、事項{i}" for i in range(1, count + 1)}


class PreviousItemContinuationTests(unittest.TestCase):
    def test_explicit_task_distribution_maps_only_listed_previous_items(self):
        items = numbered_items(8)
        source = law("A0010104", "公務員懲戒委員會辦事細則", {
            "15": [Paragraph("文書科職掌如左：", items), Paragraph(
                "科長兼辦第一款事項，書記官一人承辦第二款第五款及第八款事項。", {})],
        })
        refs = Checker({source.code: source}).scan(source)
        self.assertEqual([r.target for r in refs], [
            Target(source.code, "15", 1, i) for i in (1, 2, 5, 8)
        ])
        self.assertTrue(all(r.status == "exists" for r in refs))

    def test_explicit_previous_item_list_maps_following_distribution_clause(self):
        items = numbered_items(6)
        source = law("A0010104", "公務員懲戒委員會辦事細則", {
            "27": [Paragraph("關於左列事項，應負責稽查：", items), Paragraph(
                "前項通知應備通知單，第一第三及第五各款應聲明如有催詢的必要，"
                "對於第六款應另為通知。", {})],
        })
        refs = Checker({source.code: source}).scan(source)
        citation = next(r for r in refs if r.text == "第六款")
        self.assertEqual(citation.target, Target(source.code, "27", 1, 6))
        self.assertEqual(citation.status, "exists")

    def test_no_task_or_explicit_previous_list_context_does_not_guess(self):
        source = law("A0010104", "公務員懲戒委員會辦事細則", {
            "1": [Paragraph("職掌如下：", numbered_items(2)),
                 Paragraph("第一款另行處理。", {})],
        })
        ref = Checker({source.code: source}).scan(source)[0]
        self.assertEqual(ref.reason, "missing_item")
        self.assertEqual(ref.target, Target(source.code, "1", 2, 1))

    def test_incomplete_classification_does_not_supply_task_item_parent(self):
        source = law("A0010104", "公務員懲戒委員會辦事細則", {
            "1": [Paragraph("職掌如下：", {1: "一、甲", 3: "三、丙"}),
                 Paragraph("書記官承辦第一款。", {})],
        })
        ref = Checker({source.code: source}).scan(source)[0]
        self.assertEqual(ref.reason, "missing_item")
        self.assertEqual(ref.target, Target(source.code, "1", 2, 1))

    def test_task_verb_after_an_external_target_does_not_rebind_scope(self):
        local = law("A0010104", "公務員懲戒委員會辦事細則", {
            "1": [Paragraph("職掌如下：", numbered_items(2)),
                 Paragraph("依外部規則第一條及承辦第一款。", {})],
        })
        external = law("A0099999", "外部規則", {"1": [Paragraph("條文", {})]})
        refs = Checker({local.code: local, external.code: external}).scan(local)
        reference = next(r for r in refs if r.text == "第一款")
        self.assertEqual(reference.reason, "missing_item")
        self.assertEqual(reference.target, Target(local.code, "1", 2, 1))

    def test_task_assignment_does_not_link_unlisted_item_number(self):
        source = law("A0010104", "公務員懲戒委員會辦事細則", {
            "1": [Paragraph("職掌如下：", numbered_items(2)),
                 Paragraph("書記官承辦第九款。", {})],
        })
        ref = Checker({source.code: source}).scan(source)[0]
        self.assertEqual(ref.reason, "missing_item")
        self.assertEqual(ref.target, Target(source.code, "1", 2, 9))

    def test_compact_enumeration_does_not_use_previous_item_assignment_scope(self):
        source = law("A0010104", "公務員懲戒委員會辦事細則", {
            "1": [Paragraph("職掌如下：", numbered_items(2)),
                 Paragraph("書記官兼辦第一、第二款事項。", {})],
        })
        refs = Checker({source.code: source}).scan(source)
        self.assertEqual([ref.reason for ref in refs], ["missing_item", "missing_item"])
        self.assertTrue(all(ref.target.paragraph == 2 for ref in refs))

    def test_assignment_does_not_leak_past_its_item_list(self):
        source = law("A0010104", "公務員懲戒委員會辦事細則", {
            "1": [Paragraph("職掌如下：", numbered_items(2)), Paragraph(
                "書記官承辦第一款事項，相關資料另請備置第二款。", {})],
        })
        refs = Checker({source.code: source}).scan(source)
        self.assertEqual(refs[0].target, Target(source.code, "1", 1, 1))
        self.assertEqual(refs[0].status, "exists")
        self.assertEqual(refs[1].target, Target(source.code, "1", 2, 2))
        self.assertEqual(refs[1].reason, "missing_item")

    def test_explicit_previous_context_requires_previous_target_to_remain_current(self):
        local = law("A0010104", "公務員懲戒委員會辦事細則", {
            "1": [Paragraph("職掌如下：", numbered_items(2)), Paragraph(
                "前項通知應備通知單，另依外部規則第一條處理各款，第六款另行通知。", {})],
        })
        external = law("A0099999", "外部規則", {"1": [Paragraph("條文", {})]})
        refs = Checker({local.code: local, external.code: external}).scan(local)
        citation = next(r for r in refs if r.text == "第六款")
        self.assertEqual(citation.reason, "missing_item")
        self.assertEqual(citation.target, Target(local.code, "1", 2, 6))


if __name__ == "__main__":
    unittest.main()
