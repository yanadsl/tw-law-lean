import unittest

from tw_law_lean.references import Checker, Target
from tw_law_lean.source import Law, Paragraph


class TransitionalReferenceScopeTests(unittest.TestCase):
    def test_verified_reference_requires_the_reviewed_location_and_revision(self):
        law = Law("H0170101", "博物館法", "20150701", "", {
            "5": [Paragraph("第一項。", {}), Paragraph("第二項。", {}), Paragraph("", {})],
        }, set(), "test")
        checker = Checker({law.code: law})
        source = Target(law.code, "5", 3)
        text = "本法公布施行前已設立之博物館，得免依前項規定申請。"
        ref = checker.scan_text(text, source)[0]
        self.assertEqual(ref.target, Target(law.code, "5", 2))
        self.assertEqual(ref.status, "exists")
        self.assertEqual(checker.scan_text("依本法，" + text, source)[0].reason, "version_dependent")
        law.revision = "20261201"
        self.assertEqual(checker.scan_text(text, source)[0].reason, "version_dependent")

    def test_old_civil_procedure_keeps_its_version_qualifier(self):
        act = Law("B0010002", "民事訴訟法施行法", "20231129", "", {"12": [Paragraph("", {})]}, set(), "test")
        civil = Law("B0010001", "民事訴訟法", "20231129", "", {
            "521": [Paragraph("第一項。", {}), Paragraph("第二項。", {})],
        }, set(), "test")
        checker = Checker({law.code: law for law in (act, civil)})
        text = ("支付命令於修正施行後確定者，適用修正後之規定；"
                "於施行前確定者，債務人仍得依修正前民事訴訟法第五百二十一條第二項規定提起再審之訴。")
        ref = checker.scan_text(text, Target(act.code, "12", 1))[0]
        self.assertEqual(ref.reason, "version_dependent")
        self.assertIsNone(ref.target)

    def test_old_civil_code_keeps_its_version_qualifier(self):
        act = Law("B0000005", "民法親屬編施行法", "20210113", "", {"12": [Paragraph("", {})]}, set(), "test")
        civil = Law("B0000001", "民法", "20210113", "", {"1080": [Paragraph("條文。", {})] * 5}, set(), "test")
        checker = Checker({law.code: law for law in (act, civil)})
        text = ("民法親屬編施行後修正前所發生之事實，"
                "依修正之民法第一千零八十條第五項之規定得為終止收養關係之原因者，得聲請許可終止收養關係。")
        ref = checker.scan_text(text, Target(act.code, "12", 1))[0]
        self.assertEqual(ref.reason, "version_dependent")
        self.assertIsNone(ref.target)
