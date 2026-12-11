import html
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from tw_law_lean.bulk import _paragraphs, read_corpus
from tw_law_lean.history import History
from tw_law_lean.lean import render_batch
from tw_law_lean.lint import check_amendments
from tw_law_lean.references import Checker, Reference, Target
from tw_law_lean.source import ArticleTable, Law, Paragraph, LawPage, number, read_law
from tw_law_lean.structure import _text, _without_space, apply_structure


def law(code, title, articles):
    return Law(code, title, "20260101", "", articles, {"9"}, "test")


class SourceTests(unittest.TestCase):
    def test_bulk_zip_preserves_items_branches_and_deleted_articles(self):
        raw = {
            "UpdateDate": "2026/01/01",
            "Laws": [{
                "LawName": "範例條例",
                "LawURL": "https://law.moj.gov.tw/LawClass/LawAll.aspx?pcode=A0000001",
                "LawModifiedDate": "20260101",
                "LawEffectiveNote": "",
                "LawAbandonNote": "",
                "LawArticles": [
                    {"ArticleType": "C", "ArticleNo": "", "ArticleContent": "第一章"},
                    {"ArticleType": "A", "ArticleNo": "第 2-1 條",
                     "ArticleContent": "下列各款：\r\n一　甲\r\n十一、乙\r\n（一）子目\r\n另一項"},
                    {"ArticleType": "A", "ArticleNo": "第 9 條", "ArticleContent": "（刪除）"},
                ],
            }],
        }
        with TemporaryDirectory() as directory:
            path = Path(directory) / "ChLaw.zip"
            with ZipFile(path, "w") as archive:
                archive.writestr("ChLaw.json", json.dumps(raw, ensure_ascii=False))
            selected = read_corpus(path)["A0000001"]
        self.assertEqual(selected.dataset_date, "2026/01/01")
        self.assertEqual(selected.deleted, {"9"})
        first, second = selected.articles["2-1"]
        self.assertEqual(first.items, {1: "一　甲", 11: "十一、乙\n（一）子目"})
        self.assertEqual(second.text, "另一項")
        self.assertEqual(first.subitems, {11: {1}})

    def test_old_fixed_width_continues_a_split_citation(self):
        paragraphs = _paragraphs("甲" * 31 + "第\n二十七條。\n新的一項。")
        self.assertEqual([p.text[-10:] for p in paragraphs], ["甲甲甲甲第二十七條。", "新的一項。"])

    def test_official_structure_preserves_wording_and_revision(self):
        directory = Path(__file__).resolve().parents[1] / "examples" / "structure"
        code = "A0010021"
        page = read_law(directory / f"{code}.html", code)
        self.assertEqual(len(page.articles["2"]), 2)
        article = Paragraph("".join(p.text for p in page.articles["2"]), {})
        original = law(code, page.title, {"2": [article]})
        original.revision = "20030625"
        with TemporaryDirectory() as folder:
            config = Path(folder) / "sources.json"
            config.write_text(json.dumps([{
                "law": code, "snapshot": str(directory / f"{code}.html"), "articles": ["2"],
            }]))
            apply_structure({code: original}, config)
            self.assertEqual(original.articles["2"], page.articles["2"])
            self.assertEqual(original.structure_sources["2"]["snapshot_sha256"], page.digest)
            original.articles["2"] = [Paragraph("不同文字。", {})]
            with self.assertRaisesRegex(ValueError, "文字不同"):
                apply_structure({code: original}, config)

    def test_html_variable_item_indent(self):
        parser = LawPage("A0000001")
        parser.feed("""
          <a id="hlLawName" href="LawAll.aspx?pcode=A0000001">範例</a>
          <div class="col-no"><a href="LawSingle.aspx?pcode=A0000001&amp;flno=1">第 1 條</a></div>
          <div class="law-article">
            <div class="line-0000">各款如下：</div>
            <div class="line-0004">一　甲</div>
            <div class="line-0006">十一、乙</div>
          </div>
        """)
        self.assertEqual(list(parser.articles["1"][0].items), [1, 11])


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        self.local = law("A0031111", "範例辦法", {
            "1": [Paragraph("甲", {})],
            "1-1": [Paragraph("甲", {1: "一、甲", 3: "三、乙", 4: "四、丙"})],
            "2": [Paragraph("甲", {}), Paragraph("乙", {})],
            "3": [Paragraph("本辦法依範例條例（以下簡稱本條例）第二條第二項訂定。", {})],
        })
        self.external = law("A0032222", "範例條例", {"2": [Paragraph("乙", {}), Paragraph("丙", {})]})
        self.checker = Checker({self.local.code: self.local, self.external.code: self.external})

    def scan(self, text, article="2", paragraph=2):
        return self.checker.scan_text(text, Target(self.local.code, article, paragraph))

    def test_subitem_list_retains_parent_across_person_descriptions(self):
        self.local.articles["1-1"] = [Paragraph("", {2: "二、類型。", 3: "三、職務。"}, {
            2: {1, 2, 3}, 3: {5},
        })]
        refs = self.scan("前條第二款第一目之自然人與其代理人、第二目之負責人與其代理人、"
                         "第三目之法人與其代表人及第三款第五目。")
        self.assertEqual([(r.target.article, r.target.item, r.target.subitem) for r in refs],
                         [("1-1", 2, 1), ("1-1", 2, 2), ("1-1", 2, 3), ("1-1", 3, 5)])
        self.assertTrue(all(r.status == "exists" for r in refs))

    def test_explicit_paragraph_first_two_items_do_not_require_source_item(self):
        self.local.articles["2"][0].items = {1: "一、機構。", 2: "二、個人。"}
        refs = self.scan("第一項前二款所列資格。")
        self.assertEqual([r.target for r in refs], [Target(self.local.code, "2", 1, i) for i in (1, 2)])
        self.assertTrue(all(r.status == "exists" for r in refs))
        self.assertEqual(self.scan("前二款所列資格。")[0].reason, "missing_relative_context")

    def test_item_defined_in_enabling_provision(self):
        self.local.articles["1"][0].text = "本辦法依範例條例第二條第一項第一款（以下簡稱本款）規定訂定之。"
        self.external.articles["2"][0].items[1] = "一、資格。"
        self.local.articles["2"][0].text = "本款所稱資格如下。"
        found = self.checker.scan(self.local)
        expected = Target(self.external.code, "2", 1, 1)
        self.assertEqual([ref.target for ref in found if ref.source.article in {"1", "2"}],
                         [expected, expected])
        local = self.checker.scan_text("本款規定。", Target(self.local.code, "1-1", 1, 3))
        self.assertEqual(local[0].target, Target(self.local.code, "1-1", 1, 3))

    def test_pinned_penal_code_list_keeps_scope_inside_offense_description(self):
        source = law("C0010026", "中華民國九十六年罪犯減刑條例", {})
        source.revision = "20070704"
        article_text = [Paragraph("條文。", {})]
        penal = law("C0000001", "中華民國刑法", {
            article: article_text for article in ("173", "176", "185-1")
        })
        edition = "C0000001@20070124"
        location = Target(source.code, "3", 1, 15)
        checker = Checker(
            {source.code: source, penal.code: penal},
            historical_snapshots={edition: penal},
            source_editions={(location, source.revision, penal.code): edition},
        )
        refs = checker.scan_text(
            "刑法第一百七十六條故意炸燬第一百七十三條之物、第一百八十五條之一。", location
        )
        self.assertEqual([ref.target for ref in refs], [
            Target(penal.code, article, version="20070124") for article in ("176", "173", "185-1")
        ])
        self.assertTrue(all(ref.status == "exists" for ref in refs))

    def test_pinned_self_citation_uses_the_reviewed_amendment(self):
        current = self.local
        previous = law(current.code, current.title, {"4": [Paragraph("舊版。", {})]})
        previous.revision = "20000101"
        previous.amendment_deletions = frozenset({"5", "6", "7"})
        previous.deleted.update(previous.amendment_deletions)
        location = Target(current.code, "2", 1)
        edition = f"{current.code}@{previous.revision}"
        checker = Checker({current.code: current}, historical_snapshots={edition: previous},
                          source_editions={(location, current.revision, current.code): edition})
        refs = checker.scan_text("修正條文，除第四條、第五條至第七條自公布日施行外，其餘於指定日期施行。", location)
        self.assertEqual([r.target.article for r in refs], ["4", "5", "6", "7"])
        self.assertEqual([r.reason for r in refs], ["historical_verified"] + ["historical_deletion_verified"] * 3)
        self.assertEqual(checker.scan_text("第四條。", Target(current.code, "2", 2))[0].reason,
                         "missing_article")

    def test_branched_and_relative_ranges(self):
        refs = self.scan("第一條至第二條、前條第三款；前項。")
        self.assertEqual([ref.target.article for ref in refs], ["1", "1-1", "2", "1-1", "2"])
        self.assertEqual([ref.status for ref in refs], ["exists"] * 5)
        self.assertEqual(refs[-1].target.paragraph, 1)

    def test_fire_table_row_five_continues_article_twelve_first_item(self):
        row_five = ("第十二條所列各類場所第三層（供第十二條第一款第一目至第三目所列場所使用，"
                    "或供同條第五款第一目使用之二樓有第一款第一目至第三目所列場所使用時，應為二樓）以上之樓層。")
        target_article = Paragraph("戊類場所。", {5: "五、戊類場所", 1: "一、場所"},
                                   subitems={5: {1}, 1: {1, 2, 3}})
        source = Law("D0120029", "各類場所消防安全設備設置標準", "20240424", "",
                     {"12": [target_article], "157": [Paragraph("前言。", {})]}, set(), "test",
                     source_cells={"157": (row_five,)})
        refs = Checker({source.code: source}).scan(source)
        continued = [ref for ref in refs if ref.source.article == "157" and ref.source_cell == 1
                     and ref.target and ref.target.article == "12"]
        self.assertEqual([ref.target for ref in continued[-3:]], [
            Target("D0120029", "12", item=1, subitem=1),
            Target("D0120029", "12", item=1, subitem=2),
            Target("D0120029", "12", item=1, subitem=3),
        ])
        self.assertTrue(all(ref.status == "exists" for ref in continued[-3:]))

    def test_fire_row_five_continuation_pattern_is_narrow(self):
        from tw_law_lean.references import TABLE_ROW5_CONTINUATION

        self.assertIsNotNone(TABLE_ROW5_CONTINUATION.fullmatch("使用之二樓有"))
        self.assertIsNone(TABLE_ROW5_CONTINUATION.fullmatch("一般使用之二樓有"))

    def test_legacy_compact_item_list(self):
        refs = self.scan("本條第一項第一款；第三、第四兩款。", article="1-1", paragraph=1)
        self.assertEqual([ref.target.item for ref in refs], [1, 3, 4])

    def test_declared_alias_and_continuation(self):
        definition = self.checker.scan(self.local)[0]
        self.assertEqual(definition.target, Target(self.external.code, "2", 2))
        text = "依本條例第二條第一項及第二項，亦依同條第一項。"
        refs = self.scan(text)
        self.assertEqual([ref.target for ref in refs],
                         [Target(self.external.code, "2", value) for value in (1, 2, 1)])
        self.assertEqual(text[refs[0].start:refs[0].end], "本條例第二條第一項")

    def test_historical_unloaded_and_missing_stay_distinct(self):
        refs = self.scan("修正施行前依原第一條及第二條。依未收錄法律第九條、第十條。本辦法第九條。")
        self.assertEqual([ref.status for ref in refs], ["unresolved"] * 4 + ["missing"])
        self.assertEqual([ref.reason for ref in refs[:2]], ["version_dependent"] * 2)
        self.assertEqual(refs[-1].reason, "deleted_article")

    def test_item_list_inherits_attached_article(self):
        refs = self.scan("第一條之一第一、三、四款。")
        items = [ref for ref in refs if ref.target.item is not None]
        self.assertEqual([ref.target.item for ref in items], [1, 3, 4])
        self.assertTrue(all(ref.target.article == "1-1" and ref.status == "exists" for ref in items))

    def test_subitem_range_checks_actual_markers(self):
        paragraph = self.local.articles["1-1"][0]
        paragraph.subitems[1] = {1, 3}
        refs = self.scan("第一條之一第一款第一目至第三目。")
        self.assertEqual([ref.target.subitem for ref in refs], [1, 2, 3])
        self.assertEqual([ref.reason for ref in refs], ["", "missing_subitem", ""])

    def test_structure_expands_mixed_granularity_range(self):
        refs = self.scan("第一條至第二條第二項。")
        self.assertEqual([(ref.target.article, ref.target.paragraph) for ref in refs],
                         [("1", None), ("1-1", None), ("2", 2)])

    def test_previous_subitem_keeps_source_location(self):
        paragraph = self.local.articles["1-1"][0]
        text = "一、甲。\n（一）前目不得存在。\n（二）依前目辦理。"
        paragraph.items[1] = text
        paragraph.subitems[1] = {1, 2}
        refs = self.checker.scan_text(text, Target(self.local.code, "1-1", 1, 1))
        self.assertIsNone(refs[0].target)
        self.assertEqual(refs[1].source.subitem, 2)
        self.assertEqual(refs[1].target, Target(self.local.code, "1-1", 1, 1, 1))

    def test_law_anaphora_can_follow_a_full_title_without_article(self):
        refs = self.scan("依範例條例所定程序辦理。依該條例第二條。")
        self.assertEqual(refs[0].target, Target(self.external.code, "2"))

    def test_enforcement_regulation_of_declared_parent(self):
        rules = law("A0033333", "範例條例施行細則", {"2": [Paragraph("丁", {})]})
        checker = Checker({x.code: x for x in (self.local, self.external, rules)})
        refs = checker.scan_text("依本條例及其施行細則第二條。準用本條例施行細則第二條。",
                                 Target(self.local.code, "2", 2))
        self.assertEqual([r.target for r in refs], [Target(rules.code, "2")] * 2)
        parent_refs = checker.scan_text("依本條例第二條。", Target(rules.code, "2", 1))
        self.assertEqual(parent_refs[0].target, Target(self.external.code, "2"))

    def test_annotated_edition_is_selected_using_source_date(self):
        old = law("A0033333", "某法（舊 36.03.31 制定）", {"2": [Paragraph("甲", {})]})
        new = law("A0033334", "某法（新 84.08.09 制定）", {"2": [Paragraph("乙", {})]})
        for date, expected in (("19880101", old.code), ("19960101", new.code)):
            self.local.revision = date
            checker = Checker({x.code: x for x in (self.local, old, new)})
            refs = checker.scan_text("依某法第二條。", Target(self.local.code, "2", 1))
            self.assertEqual(refs[0].target, Target(expected, "2"))

    def test_disposition_list_retains_external_statute(self):
        criminal = law("C0000001", "中華民國刑法", {
            key: [Paragraph("甲", {}) for _ in range(count)]
            for key, count in {"87": 3, "91-1": 2, "92": 2, "98": 3, "99": 1}.items()
        })
        checker = Checker({x.code: x for x in (self.local, criminal)})
        refs = checker.scan_text(
            "依刑法第八十七條第三項前段許可延長監護，"
            "第九十一條之一第一項施以強制治療，第九十二條第二項撤銷保護管束執行原處分，"
            "第九十九條許可拘束人身自由處分之執行；第二條另有規定。",
            Target(self.local.code, "3", 1),
        )
        self.assertEqual([ref.target for ref in refs], [
            Target(criminal.code, "87", 3),
            Target(criminal.code, "91-1", 1),
            Target(criminal.code, "92", 2),
            Target(criminal.code, "99"),
            Target(self.local.code, "2"),
        ])
        refs = checker.scan_text(
            "依刑法第八十七條第三項許可延長監護，範例辦法第二條辦理後續程序。",
            Target(self.local.code, "3", 1),
        )
        self.assertEqual(refs[1].target, Target(self.local.code, "2"))
        self.assertEqual(refs[1].status, "exists")

    def test_citation_homographs_are_ignored(self):
        self.assertEqual(self.scan("共同項目、連同目錄、不同款資格或不同條件。"), [])

    def test_chapter_scope_and_incorporated_statute(self):
        criminal = law("C0000001", "中華民國刑法", {"2": [Paragraph("甲", {})]})
        criminal.chapters = ("公共危險罪",)
        checker = Checker({x.code: x for x in (self.local, criminal)})
        refs = checker.scan_text("刑法公共危險罪章第二條準用第一條；本辦法第二條。",
                                 Target(self.local.code, "2", 1))
        self.assertEqual([r.target for r in refs], [
            Target(criminal.code, "2"), Target(criminal.code, "1"), Target(self.local.code, "2")
        ])

    def test_inline_declaration_and_named_antecedent_keep_scope(self):
        rules = law("A0033333", "甲委員會組織法", {"2": [Paragraph("丁", {})]})
        checker = Checker({x.code: x for x in (self.local, self.external, rules)})
        text = "依甲委員會（以下簡稱本會）組織法第二條。"
        ref = checker.scan_text(text, Target(self.local.code, "2", 1))[0]
        self.assertEqual(ref.target, Target(rules.code, "2"))
        self.assertEqual(ref.text, text[1:-1])
        refs = checker.scan_text("依本辦法第一條及範例條例有關該條例第二條辦理。",
                                 Target(self.local.code, "2", 1))
        self.assertEqual(refs[-1].target, Target(self.external.code, "2"))

    def test_descriptors_keep_an_explicit_paragraph_parent(self):
        refs = self.scan("第1條之1第一項但書第三款及第四款。")
        self.assertEqual([ref.target for ref in refs],
                         [Target(self.local.code, "1-1", 1, item) for item in (3, 4)])
        refs = self.scan("第四十四條之參加人得閱卷。")
        self.assertEqual(refs[0].target.article, "44")

    def test_external_enumerations_keep_their_context(self):
        refs = self.scan("依附件之第一項至第八項及第十項申請。")
        self.assertEqual([r.reason for r in refs], ["attachment_reference"] * 2)
        self.assertTrue(all(r.target is None for r in refs))
        refs = self.scan("公告不宜設立工廠者之第一項至第二十七項地區。")
        self.assertEqual([r.reason for r in refs], ["notice_reference"])

        code = "N0060033"
        local = law(code, "勞工作業環境監測實施辦法", {
            "6": [Paragraph("第一項。", {})],
            "10": [Paragraph("第一項。", {}), Paragraph("第二項。", {}), Paragraph("第三項。", {})],
            "11": [Paragraph("第一項。", {}), Paragraph("第二項。", {})],
            "13": [Paragraph("本文。", {})], "16": [Paragraph("本文。", {})],
            "21": [Paragraph("本文。", {})],
        })
        refs = Checker({code: local}).scan_text(
            "附表一第二款第四十二目、附表二第三款第三目、第四目、第九目、"
            "第十目、第十五目至第十八目、第二十目、第四款第九目至第十一目、"
            "第十條第一項至第三項、第十一條第二項、第十三條、第十六條及第二十一條",
            Target(code, "33", 1),
        )
        articles = [r for r in refs if r.target and r.target.article in {"10", "11", "13", "16", "21"}]
        self.assertEqual([r.reason for r in refs if r.target is None], ["attachment_reference"] * 8)
        self.assertEqual([r.target.article for r in articles], ["10", "10", "10", "11", "13", "16", "21"])

        code = "N0060055"
        local = law(code, "壓力容器安全檢查構造標準", {
            "4": [Paragraph("本文。", {})], "45": [Paragraph("本文。", {})],
            **{str(article): [Paragraph("本文。", {})] for article in range(47, 65)},
        })
        refs = Checker({code: local}).scan_text(
            "第四條之附表一第二款至第四款、第四十五條、第四十七條至第六十四條",
            Target(code, "75", 1),
        )
        self.assertEqual([r.reason for r in refs if r.target is None], ["attachment_reference"])
        self.assertEqual([r.target.article for r in refs if r.target], ["4", "45", *map(str, range(47, 65))])

        code = "N0060015"
        local = law(code, "特定化學物質危害預防標準", {
            "17": [Paragraph("第一項。", {}), Paragraph("第二項。", {})],
            "38": [Paragraph("第一項。", {}), Paragraph("第二項。", {}),
                   Paragraph("第三項。", {}), Paragraph("第四項。", {})],
            "38-1": [Paragraph("本文。", {})],
        })
        checker = Checker({code: local})
        refs = checker.scan_text(
            "第二條附表一第三款第一目之22至24、第三目之13至15、第十七條第二項、"
            "第三十八條第二項至第四項、第三十八條之一",
            Target(code, "51", 2),
        )
        self.assertEqual([r.reason for r in refs[1:3]], ["attachment_reference"] * 2)
        self.assertTrue(all(r.target is not None for r in refs[3:]))
        self.assertEqual([r.target.article for r in refs[3:]], ["17", "38", "38", "38", "38-1"])
        direct = checker.scan_text("附件所列第十七條第二項", Target(code, "51", 2))
        self.assertEqual(direct[0].target.article, "17")

    def test_parts_of_subitems_are_verified_within_the_correct_subitem(self):
        self.local.articles["3"] = _paragraphs(
            "得申請扣除：\n一、各項支出。\n（一）例外。\n（二）一般：\n1.項目一。\n"
            "2.項目二。\n（三）特殊：\n1.項目一。"
        )
        refs = self.scan("第三條第一款第二目之1至之2及之3。")
        self.assertEqual([r.target.part for r in refs], [1, 2, 3])
        self.assertEqual([r.status for r in refs], ["exists", "exists", "missing"])
        self.assertEqual(refs[-1].reason, "missing_subitem_part")

    def test_preenactment_condition_keeps_relative_in_the_operative_rule(self):
        refs = self.scan("本辦法施行前已經許可者，得依前項申請。")
        self.assertEqual(refs[0].target, Target(self.local.code, "2", 1))
        refs = self.scan("本辦法施行前已經許可者，得依原第一條申請。")
        self.assertEqual(refs[0].reason, "version_dependent")
        refs = self.scan("施行前已經許可者，仍依修正前前項規定。")
        self.assertEqual(refs[0].reason, "version_dependent")

    def test_demonstratives_require_legislative_context(self):
        refs = self.scan("該項勞務收入與該款項應各別入帳，並附該條資料。")
        self.assertEqual(refs, [])
        refs = self.scan("前條第一項第一款及該款所列文件。")
        self.assertEqual(refs[1].target, refs[0].target)

    def test_item_series_retain_explicit_earlier_paragraph_and_article(self):
        self.local.articles["2"][0].items = {1: "一、甲", 2: "二、乙"}
        refs = self.scan("第一項第一款，應由會計師查核簽證；第二款，應由律師查核簽證。")
        self.assertEqual([r.target for r in refs],
                         [Target(self.local.code, "2", 1, item) for item in (1, 2)])
        refs = self.scan("第一條之一第一款之名稱，第三款之擔保及第四款之資料。")
        self.assertEqual([r.target for r in refs],
                         [Target(self.local.code, "1-1", None, item) for item in (1, 3, 4)])

    def test_combined_disposition_inherits_the_earlier_paragraph(self):
        text = "第一項第七款得與第三款、第六款以外之其餘各款併為處分。"
        refs = self.scan(text)
        self.assertEqual([r.target for r in refs],
                         [Target(self.local.code, "2", 1, item) for item in (7, 3, 6)])

    def test_scopes_for_provision_lists_and_prior_paragraph_items(self):
        external = law("B0010901", "外部範例法", {"1": [Paragraph("甲", {1: "一、甲"})]})
        self.local.articles["2"] = [
            Paragraph("準用外部範例法之下列規定：", {1: "一、第一條第一項第一款。"}),
            Paragraph("前項各款資料依規定辦理，其中第一款應更新。", {}),
        ]
        checker = Checker({x.code: x for x in (self.local, external)})
        found = [r for r in checker.scan(self.local) if r.source.article == "2"]
        self.assertEqual([r.target for r in found], [Target(external.code, "1", 1, 1),
                                                    Target(self.local.code, "2", 1),
                                                    Target(self.local.code, "2", 1, 1)])

    def test_article_table_scope_and_lean_rows(self):
        text = "依第一條規定，該條表列第一款至第二款與同表第三款適用。"
        self.assertEqual([r.reason for r in self.scan(text)][-2:], ["table_not_loaded", "table_not_loaded"])
        self.local.tables["1"] = ArticleTable((1, 2, 3), "https://law.moj.gov.tw/test.pdf", "test")
        refs = self.scan(text)
        self.assertEqual([r.target.item for r in refs if r.target.table], [1, 2, 3])
        self.assertTrue(all(r.status == "exists" for r in refs))
        self.assertIn("/1#table\\t1,2,3", render_batch(self.checker.corpus, [(self.local, refs)]))

    def test_named_chapter_changes_the_law_in_a_citation_list(self):
        criminal = law("C0000001", "中華民國刑法", {"230": [Paragraph("甲", {})]})
        criminal.chapters = ("妨害性自主罪",)
        checker = Checker({x.code: x for x in (self.local, criminal)})
        refs = checker.scan_text(f"依{self.local.title}第二條、刑法第十六章妨害性自主罪、第二百三十條。",
                                 Target(self.local.code, "2", 1))
        self.assertEqual([r.target.law for r in refs], [self.local.code, criminal.code])

    def test_exception_keeps_the_external_law_scope(self):
        external = law("B0010901", "外部範例法", {"1": [Paragraph("甲", {})], "2": [Paragraph("乙", {})]})
        checker = Checker({x.code: x for x in (self.local, external)})
        refs = checker.scan_text("準用外部範例法第一條至第二條規定。但第二條規定不予準用。",
                                 Target(self.local.code, "2", 1))
        self.assertEqual([r.target for r in refs], [Target(external.code, "1"), Target(external.code, "2"),
                                                    Target(external.code, "2")])

    def test_excluded_subdivision_and_operative_transition(self):
        refs = self.scan("準用第一條除第二項第一款第二目外之規定。")
        self.assertEqual(refs[1].target, Target(self.local.code, "1", 2, 1, 2))
        refs = self.scan("本法施行前已設之機關，得不適用第一項、第二項之規定。")
        self.assertEqual([r.target for r in refs], [Target(self.local.code, "2", p) for p in (1, 2)])

    def test_scope_of_nested_lists_and_same_article_paragraph(self):
        external = law("B0010901", "外部範例法", {"1": [Paragraph("甲", {1: "一、甲", 2: "二、乙"})]})
        self.local.articles["2"] = [Paragraph("下列情形：", {
            1: "一、有外部範例法下列情形之一者，各記一點：\n（一）第一條第一項第一款。\n（二）第一條第一項第二款。",
        }, {1: {1, 2}})]
        checker = Checker({x.code: x for x in (self.local, external)})
        refs = [r for r in checker.scan(self.local) if r.source.article == "2"]
        self.assertEqual([r.target for r in refs], [Target(external.code, "1", 1, i) for i in (1, 2)])
        text = "依外部範例法第一條第一項第一款規定，並以同條項第二款辦理。"
        refs = checker.scan_text(text, Target(self.local.code, "2", 1))
        self.assertEqual([r.target for r in refs], [Target(external.code, "1", 1, i) for i in (1, 2)])

    def test_child_list_can_enumerate_the_items_identified_by_its_heading(self):
        self.local.articles["1"] = [Paragraph("申請資格如下：", {1: "一、甲", 2: "二、乙"})]
        self.local.articles["2"] = [Paragraph("第一條第一項各款補助原則如下：", {
            1: "一、第一款：每年補助一次。", 2: "二、第二款：每年補助兩次。",
        })]
        checker = Checker({self.local.code: self.local})
        refs = [r for r in checker.scan(self.local) if r.source.article == "2" and r.source.item]
        self.assertEqual([r.target for r in refs], [Target(self.local.code, "1", 1, i) for i in (1, 2)])

    def test_numerals(self):
        self.assertEqual(number("一百零八"), 108)
        self.assertEqual(number("參佰伍拾"), 350)
        self.assertEqual(number("１２"), 12)


class HistoricalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = Path(__file__).resolve().parents[1] / "examples" / "historical" / "links.json"
        cls.history = History(path)

    def test_d0050001_legacy_paragraphs_match_official_source_body_and_scoped_citations(self):
        revisions = ("20030528", "20080507", "20080806", "20100512")
        expected = {
            ("19", 3): "第一項第十二款之兒童課後照顧服務，得由直轄市、縣 (市) 政府指定所屬國民小學辦理，其辦理方式、人員資格等相關事項標準，由教育部會同內政部定之。",
            ("37", 3): "繼續安置之聲請，得以電訊傳真或其他科技設備為之。",
            ("38", 1): "直轄市、縣 (市) 主管機關、父母、監護人、受安置兒童及少年對於前條第二項裁定有不服者，得於裁定送達後十日內提起抗告。對於抗告法院之裁定不得再抗告。",
            ("38", 2): "聲請及抗告期間，原安置機關、機構或寄養家庭得繼續安置。",
            ("38", 3): "安置期間因情事變更或無依原裁定繼續安置之必要者，直轄市、縣 (市)主管機關、父母、原監護人、受安置兒童及少年得向法院聲請變更或撤銷之。",
        }
        root = Path(__file__).resolve().parents[1]
        editions = [self.history.snapshots[f"D0050001@{revision}"] for revision in revisions]
        for revision, edition in zip(revisions, editions, strict=True):
            self.assertEqual([len(edition.articles[a]) for a in ("19", "37", "38")], [3, 3, 4])
            raw_html = (root / "examples" / "historical" / f"D0050001-{revision}.html").read_text(
                encoding="utf-8-sig")
            for article in ("19", "37", "38"):
                cell = re.search(r'<div class="col-no">第\s*' + article
                                 + r'\s*條</div><div class="col-data text-pre">(.*?)</div>',
                                 raw_html, re.DOTALL)
                self.assertIsNotNone(cell)
                source_body = html.unescape(cell[1])
                self.assertEqual(_text(edition.articles[article]), _without_space(source_body))
                self.assertEqual(_text(edition.articles[article]), _text(_paragraphs(source_body)))
            for (article, paragraph), body in expected.items():
                self.assertEqual(edition.articles[article][paragraph - 1].text, body)
        self.assertEqual(len(editions[-1].articles["27"]), 1)

        current = law("D0050001", "兒童及少年福利與權益保障法", {})
        old_title = "兒童及少年福利法"
        current.former_titles = (old_title,)
        source = law("B0010043", "家事非訟事件處理辦法", {})
        checker = Checker({law.code: law for law in (current, source)},
                          former_versions={old_title: editions})
        refs = checker.scan_text(
            "兒童及少年福利法第三十七條第三項、第三十八條第一項至第三項。",
            Target(source.code, "7", 1),
        )
        self.assertEqual([(r.target.article, r.target.paragraph) for r in refs],
                         [("37", 3), ("38", 1), ("38", 2), ("38", 3)])
        for ref in refs:
            self.assertEqual((ref.status, ref.reason), ("exists", "historical_verified"))
            self.assertEqual(sorted(version.version for version in ref.versions), list(revisions))

    def test_explicit_amendment_date_uses_the_matching_snapshot_for_the_list(self):
        current = law("A0031111", "範例規則", {"5": [Paragraph("甲", {})]})
        old = law(current.code, current.title, {"1": [Paragraph("乙", {})], "2": [Paragraph("丙", {})]})
        old.revision = "20140911"
        archive = f"{old.code}@{old.revision}"
        checker = Checker({current.code: current}, historical_snapshots={archive: old})
        refs = checker.scan_text("中華民國一百零三年九月十一日修正之第一條及第二條，自發布日施行。第五條另定之。",
                                 Target(current.code, "5", 1))
        self.assertEqual([r.target.snapshot_key for r in refs], [archive, archive, current.code])
        self.assertEqual([r.reason for r in refs], ["historical_verified", "historical_verified", ""])
        refs = checker.scan_text("民國一百零四年九月十一日修正之第一條及第二條，自發布日施行。",
                                 Target(current.code, "5", 1))
        self.assertEqual([r.reason for r in refs], [f"dated_version_not_loaded:{current.code}@20150911"] * 2)
        other = law("A0031112", "附屬範例規則", {"1": [Paragraph("甲", {})]})
        checker = Checker({x.code: x for x in (current, other)}, historical_snapshots={archive: old})
        refs = checker.scan_text(f"依民國一百零三年九月十一日修正公布之{current.title}第一條及第二條。",
                                 Target(other.code, "1", 1))
        self.assertEqual([r.target.snapshot_key for r in refs], [archive, archive])

    def test_relative_references_use_the_stated_amendment_edition(self):
        current = law("A0031111", "範例規則", {"5": [Paragraph("甲", {}), Paragraph("乙", {})]})
        old = law(current.code, current.title, {"4": [Paragraph("丙", {})], **current.articles})
        old.revision = "20140911"
        checker = Checker({current.code: current}, historical_snapshots={f"{old.code}@{old.revision}": old})
        found = checker.scan_text("民國一百零三年九月十一日修正之前項及前條適用。",
                                  Target(current.code, "5", 2))
        self.assertEqual([r.target for r in found], [Target(old.code, "5", 1, version=old.revision),
                                                    Target(old.code, "4", version=old.revision)])

    def test_reading_date_and_verified_amendment_deletion(self):
        source = law("M0050001", "漁業法", {"71": [Paragraph("甲", {})]})
        checker = Checker({source.code: source}, historical_snapshots=self.history.snapshots,
                          reading_dates=self.history.reading_dates)
        at = Target(source.code, "71", 1)
        refs = checker.scan_text("民國一百零五年七月五日修正之第七條之一、第三十九條自公布後六個月施行。", at)
        self.assertEqual([r.reason for r in refs], ["historical_verified", "historical_deletion_verified"])
        self.assertIn("M0050001@20160720/39#deletion", render_batch(checker.corpus, [(source, refs)]))
        ref = checker.scan_text("民國一百零五年七月五日修正公布之第七條之一。", at)[0]
        self.assertEqual(ref.reason, "dated_version_not_loaded:M0050001@20160705")

    def test_before_promulgation_uses_the_reviewed_preceding_edition(self):
        source = law("C0010026", "中華民國九十六年罪犯減刑條例", {})
        text = "中華民國九十四年一月二十六日修正公布前之槍砲彈藥刀械管制條例第十條及第十一條。"
        checker = Checker({source.code: source}, historical_snapshots=self.history.snapshots,
                          pre_promulgation=self.history.pre_promulgation)
        refs = checker.scan_text(text, Target(source.code, "3", 1))
        self.assertEqual([r.target for r in refs], [Target("D0080047", a, version="20040602") for a in ("10", "11")])
        self.assertTrue(all(r.reason == "historical_verified" for r in refs))

    def test_repealed_source_addresses_are_checked_in_all_recorded_editions(self):
        source = law("G0340133", "個人選定計算證券交易所得額課稅方式作業辦法", {})
        source.revision = "20130816"
        source.abandon_note = "廢"
        target = Target("G0340003", "14-2", 9)
        reference = Reference(Target(source.code, "1", 1), "第十四條之二第九項", 0, 9,
                              target, "missing", "deleted_article")
        verified = self.history.apply(source, reference)
        self.assertEqual(verified.reason, "historical_verified")
        self.assertEqual([edition.version for edition in verified.versions], ["20120808", "20121205", "20130710"])
        source.abandon_note = ""
        self.assertEqual(self.history.apply(source, reference), reference)

    def test_a_pending_deletion_uses_the_edition_in_force(self):
        source = law("N0080048", "私立職業訓練機構個人資料檔案安全維護計畫及處理辦法", {})
        current = law("I0050021", "個人資料保護法", {})
        current.revision = "20251111"
        current.effective_note = self.history.effective_articles[(current.code, current.revision, "27")][1]
        target = Target(current.code, "27", 3)
        reference = Reference(Target(source.code, "1", 1), "第二十七條第三項", 0, 8, target,
                              "missing", "deleted_article")
        corpus = {current.code: current}
        self.assertEqual(self.history.apply(source, reference, corpus).reason, "effective_edition_verified")
        current.effective_note = ""
        self.assertEqual(self.history.apply(source, reference, corpus), reference)

    def test_official_old_version_preserves_paragraph_indices(self):
        old = self.history.snapshots["J0080037@20011114"]
        self.assertTrue(old.articles["4"][2].text.startswith("前二項規定"))
        self.assertTrue(old.articles["6"][2].text.startswith("第一項規定"))
        self.assertTrue(old.articles["9"][1].text.startswith("前項規定"))

    def test_legislative_snapshot_keeps_former_title_and_version_in_ranges(self):
        archive = self.history.snapshots["I0050021@19950811"]
        self.assertEqual(len(archive.articles), 45)
        self.assertEqual(len(archive.articles["42"]), 3)
        old_title = "電腦處理個人資料保護法"
        current = law("I0050021", "個人資料保護法", {"1": [Paragraph("甲", {})]})
        current.former_titles = (old_title,)
        source = law("I0050023", "範例辦法", {
            "1": [Paragraph(f"本辦法依{old_title}（以下簡稱本法）第四十二條第一項訂定。", {})],
            "2": [Paragraph("依本法第四十二條至第四十四條辦理。", {})],
        })
        checker = Checker({x.code: x for x in (current, source)},
                          former_versions={old_title: self.history.named_versions[old_title]})
        refs = checker.scan(source)
        self.assertEqual([r.target.article for r in refs], ["42", "42", "43", "44"])
        self.assertTrue(all(r.target.version == "19950811" and r.reason == "historical_verified" for r in refs))

    def test_former_title_verifies_all_editions_and_flags_changed_addresses(self):
        title = "舊法"
        current = law("A0010001", "現行法", {})
        current.former_titles = (title,)
        old = law(current.code, title, {"1": [Paragraph("甲", {})], "3": [Paragraph("乙", {})]})
        old.revision = "20000101"
        newer = law(current.code, title, {**old.articles, "2": [Paragraph("丙", {})]})
        newer.revision = "20100101"
        source = law("A0010002", "範例規則", {
            "1": [Paragraph("依舊法第一條、第二條、第三條辦理。", {})],
            "2": [Paragraph("適用舊法第一條至第三條。", {})],
        })
        checker = Checker({x.code: x for x in (current, source)}, former_versions={title: [old, newer]})
        refs = checker.scan(source)
        self.assertEqual([r.status for r in refs], ["exists", "unresolved", "exists", "unresolved"])
        self.assertEqual([r.reason for r in refs], ["historical_verified", "historical_address_varies",
                                                   "historical_verified", "historical_range_varies"])
        self.assertEqual([t.version for t in refs[0].versions], ["20100101", "20000101"])
        lean = render_batch(checker.corpus, [(source, refs)])
        self.assertIn("referenceChecks 4 = true", lean)
        self.assertNotIn("@20100101/2\\t-\\t-\\ttrue", lean)
        dated = checker.scan_text("舊法民國九十九年一月一日修正之第二條。", Target(source.code, "1", 1))
        self.assertEqual(dated[0].target, Target(current.code, "2", version="20100101"))
        self.assertEqual(dated[0].reason, "historical_verified")
        self.assertFalse(dated[0].versions)

    def test_structured_historical_page_parses_spaced_item_labels(self):
        archive = self.history.snapshots["G0400026@20180730"]
        self.assertIn(30, archive.articles["20"][0].items)
        self.assertIn(3, archive.articles["20"][0].items)


class AmendmentTests(unittest.TestCase):
    def test_old_text_and_hierarchy(self):
        base = law("A0031111", "範例辦法", {"1": [Paragraph("施行日期由主管機關定之。", {})]})
        operations = [
            {"operation": "修正", "article": "1", "old": "施行日期", "new": "自公布日施行。"},
            {"operation": "增訂", "article": "2", "new": "本辦法自發布日施行。"},
            {"operation": "刪除", "article": "1", "paragraph": 2},
            {"operation": "增訂", "article": "3", "paragraph": 4, "new": "新增文字。"},
        ]
        report = check_amendments(base, operations)
        self.assertEqual(report["counts"], {"passed": 2, "failed": 2})
        self.assertEqual([row["reason"] for row in report["checks"]], ["", "", "target_missing", "parent_missing"])


if __name__ == "__main__":
    unittest.main()
