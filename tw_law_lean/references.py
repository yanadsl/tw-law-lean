"""Recognize Taiwan citation forms and resolve them against a fixed snapshot."""
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, replace
import re

from .source import ITEM as ITEM_HEADING, Law, NUMBER, article_url, number, subitem_parts

N = rf"[{NUMBER}]+"
ARTICLE = (rf"第\s*(?P<a>{N})(?:\s*[-－–]\s*(?P<dash>{N}))?\s*條"
           rf"(?:\s*之\s*(?!參[加與]|拾得)(?P<branch>{N}))?|(?P<ar>前(?:{N})?條|次條|同條項?|(?<!各)該條(?=規定|所[定稱列]|之規定|第|表列)|本條)(?!例|文|件)")
PARAGRAPH = rf"第\s*(?P<p>{N})\s*項|(?P<pr>前(?:{N})?項|次項|(?<!不)同項(?!目)|(?<!各)該項(?=規定|所[定稱列]|之規定|第)|本項)"
SUBITEM = rf"第\s*(?P<s>{N})\s*目(?:\s*之\s*(?P<part>{N}))?|(?P<sr>前目|次目|(?<!不)同目(?!錄|的)|本目)"
ITEM = rf"第\s*(?P<i>{N})\s*款|(?P<ir>前(?:{N})?款|次款|(?<![不共])同款|(?<!各)該款(?=規定|所[定稱列]|之規定|第)|本款)"
DESCRIPTOR = r"\s*(?:(?:本文[或及]但書|但書|本文|前段|後段)\s*)?"
CITATION = re.compile(
    rf"(?:(?:(?:{ARTICLE})(?:{DESCRIPTOR}(?:{PARAGRAPH}))?(?:{DESCRIPTOR}(?:{ITEM}))?"
    rf"|(?:{PARAGRAPH.replace('?P<', '?P<bare_')})(?:{DESCRIPTOR}(?:{ITEM.replace('?P<', '?P<bare_')}))?"
    rf"|(?:{ITEM.replace('?P<', '?P<only_')}))(?:{DESCRIPTOR}(?:{SUBITEM}))?|(?:{SUBITEM.replace('?P<', '?P<bare_')}))"
)
PART_TAIL = re.compile(rf"\s*(?:(?P<range>至|到)\s*(?:之\s*)?|[、及或]\s*之\s*)(?P<part>{N})")
ATTACHMENT_SCOPE = re.compile(rf"(?P<attachment>附件|附表|附錄|附圖)(?:[一二三四五六七八九十0-9]+)?(?:所列|之)?\s*$")
ATTACHMENT_PART_RANGE = re.compile(rf"(?:附件|附表|附錄|附圖)[^。；！？]*目之{N}至(?:之)?{N}[、及與或]?$")
AREA_NOTICE = re.compile(r"公告不宜設立工廠(?:者)?(?:之)?\s*$")
RANGE = re.compile(r"\s*(?:至|到)\s*")
LIST_LINK = re.compile(r"\s*(?:但書\s*|本文\s*|前段\s*|後段\s*)?(?:、|及|與|或|暨|以及)\s*")
SUBDIVISION_INTRO = re.compile(r"\s*(?:所列|所定|所稱|[（(]\s*(?:不含|不包括|包括|除))\s*")
PERSON_SUBITEM_LIST = re.compile(
    r"\s*之(?:自然人|負責人|法人|代表人|代理人)(?:(?:及|與)其(?:代理人|代表人))?\s*[、及或與]\s*"
)
APPLICATION_LINK = re.compile(r"\s*(?:準用|所稱|所定)\s*")
BARE_ITEM_LINK = re.compile(r"[^。；！？「」『』]{0,100}。\s*(?:依)?\s*")
ITEM_CONTINUATION = re.compile(r"(?:^|；)[^。；！？]{0,30}亦同。\s*$")
TABLE_ROW5_CONTINUATION = re.compile(r"\s*使用之二樓有\s*$")
EXCLUDED_SUBDIVISION = re.compile(r"\s*外之規定")
SUBDIVISION_LINK = re.compile(r"\s*(?:所定|之|規定|應|所列|事項|加計)[^。；！？「」『』]{0,45}[、，；或及]\s*$")
LOCAL_ITEM_LIST = re.compile(r"\s*，?[^。；！？、，「」『』]{0,40}[、，；]\s*(?:但|惟)?除?\s*$")
ENUMERATED_ITEM_LINK = re.compile(r"\s*[^。；？！、，應須得免依]{0,30}(?:、|，|及|或)\s*$")
COMBINED_DISPOSITION = re.compile(rf"(?:[、及或]\s*第\s*{N}\s*款)*以外之其餘各款併為處分")
PROVISION_LIST = re.compile(r"(?:準用|適用)[^。；：]{1,65}之下列規定[：:]\s*$")
NESTED_PROVISION_LIST = re.compile(r"有(?P<law>[^。；：，、]{1,60})下列情形之一者[，,][^。；：]{1,45}[：:]\s*$")
QUALIFIED_ITEM_LIST = re.compile(
    r"\s*(?:(?:之)?各款[^。；：]{0,90}(?:如下|接受下列[^。；：]{1,35})"
    r"|所定[^。；：]{1,60}(?:認定方式|分類標準)如下)[：:]\s*"
)
PROVISION_EXCEPTION_HEAD = re.compile(r"\s*規定。\s*但\s*$")
PROVISION_EXCEPTION_TAIL = re.compile(r"[^。；！？]{1,160}不予準用")
ITEMS_ANCHOR = re.compile(rf"^\s*(?P<paragraph>前項|第\s*{N}\s*項)(?:各款|所列)")
PREVIOUS_ITEM_INTRO = re.compile(r"(?:如左|如下|下列|左列)")
TASK_ASSIGNMENT_END = re.compile(r"(?:承辦|兼辦)\s*$")
ITEM_ENUMERATION_CONTINUATION = re.compile(r"\s*(?:(?:及|與|或|暨|、)\s*)*$")
ANCHORED_ITEM_LINK = re.compile(r"(?:其中|[，、；]|[及與或])\s*$")
RELATED_ITEM_LINK = re.compile(
    r"\s*(?:有關[^。；！？]{1,75}(?:及|與|或)|應與|申請[^。；！？]{1,32}時，已發生"
    r"|[^。；！？]{1,40}業務之行銷及)\s*$"
)
CALCULATED_ITEM_LINK = re.compile(r"[^。；！？]{0,75}個別加計項目[^。；！？]{0,30}(?:分別對應減除當年度|減除後之)\s*$")
SCOPED_LIST_LINK = re.compile(r"[^。；！？「」『』]{0,45}(?:、|及|與|或|暨|以及)\s*$")
# A disposition can separate two article references governed by the same named law.
DISPOSITION_LINK = re.compile(
    r"\s*(?:前段|後段|本文|但書)?"
    r"(?:許可|施以|撤銷|免其|停止|以保護管束替代|付保護管束)[^，、。；！？「」『』]{0,35}，\s*"
)
LOCAL_PARA = re.compile(r"^前|^次|^本")
VERSION_TEXT = re.compile(r"原$|(?:修正|增訂|公布)(?:公布)?之$")
ROC_DATE = rf"(?:中華民國|民國)?\s*(?P<year>{N})\s*年\s*(?P<month>{N})\s*月\s*(?P<day>{N})\s*日"
AMENDMENT_DAY = ROC_DATE + r"\s*(?:修正|增訂|制定)(?P<published>公布|發布)?之\s*"
DATED_AMENDMENT = re.compile(AMENDMENT_DAY + r"$")
DATED_NAMED_AMENDMENT = re.compile(AMENDMENT_DAY + r"(?P<title>[^、。；，！？]{1,60}?)\s*$")
FIXED_POST_AMENDMENT_REFERENCE = re.compile(r"中華民國七十四年民法親屬編修正後之\s*$")
BEFORE_PROMULGATION = re.compile(ROC_DATE + r"\s*修正公布前之\s*(?P<title>[^、。；，！？]{1,60})\s*$")
COMPACT = re.compile(
    rf"(?P<lead>前項|本項)?第\s*(?P<numbers>{N}(?:[、與及或]\s*(?:第\s*)?{N})+)"
    rf"(?P<unit>條|項|款)(?!之)"
)
BOUNDARY = re.compile(r"[。；！？「」『』]")
HISTORICAL = re.compile(r"(?:修正|公布|施行|增訂|修訂|修法)前|修正公布前", re.ASCII)
TRANSITION_SUBJECT = re.compile(r"(?:修正|公布|施行|增訂|修訂|修法)前[^。；！？]{0,150}者[，,]\s*(?P<result>[^。；！？]{0,80})$")
OPERATIVE_TRANSITION = re.compile(
    r"本(?:法|條例|規則|辦法)施行前(?:已[^。；！？]{1,100}[，,]\s*(?:得)?不適用"
    r"|[^。；！？]{1,100}於本(?:法|條例|規則|辦法)施行後裁處者[，,]\s*除)\s*$"
    r"|施行前[^。；！？]{1,130}[，,]\s*得(?:占用|採計為擔任)\s*$"
    r"|本(?:法|條例)公布施行前[，,]\s*非因\s*$"
)
RECURRING_PUBLICATION = re.compile(rf"每月\s*{N}\s*日(?:以)?前[，,]?\s*公布前一月(?:本法|本條例)?\s*$")
# Reviewed citations in transitional clauses that apply the operative provision.
VERIFIED_TRANSITION_REFERENCES = frozenset({
    ("A0040001", "19990414", "3", 2, 18, "前項"),
    ("A0040001", "19990414", "4", 2, 20, "前項"),
    ("D0020034", "20020717", "30", 1, 50, "第二十六條"),
    ("D0020034", "20020717", "30", 1, 56, "第二十七條"),
    ("D0020063", "20071212", "50", 2, 37, "前項"),
    ("D0050039", "20240822", "37", 1, 97, "前條"),
    ("D0050043", "20240726", "5", 2, 52, "前項"),
    ("D0050102", "20030312", "3", 2, 19, "前項"),
    ("D0050105", "20030312", "3", 2, 19, "前項"),
    ("D0060083", "20261116", "7", 2, 55, "前項"),
    ("E0040006", "19990915", "2", 2, 33, "前項"),
    ("F0110004", "20180629", "3-1", 5, 64, "前項"),
    ("G0380039", "20150204", "10", 3, 24, "前二項"),
    ("G0380210", "20230425", "4", 5, 49, "前項"),
    ("G0380210", "20230425", "5-2", 2, 61, "前項"),
    ("G0380270", "20210630", "8", 1, 66, "前二條"),
    ("G0380270", "20210630", "9", 3, 17, "前二項"),
    ("G0390005", "20260930", "16", 2, 52, "前項"),
    ("G0390005", "20260930", "16", 4, 82, "前項"),
    ("G0390005", "20260930", "17", 2, 53, "前項"),
    ("G0390068", "20260930", "16", 2, 52, "前項"),
    ("G0390068", "20260930", "16", 4, 83, "前項"),
    ("G0390068", "20260930", "17", 2, 53, "前項"),
    ("G0390068", "20260930", "36", 3, 55, "第一項第一款"),
    ("G0390068", "20260930", "36", 3, 62, "第三款"),
    ("G0400005", "20180212", "65-1", 1, 30, "前條第二項"),
    ("G0400010", "20151231", "11", 2, 54, "前項"),
    ("G0400010", "20151231", "16", 3, 54, "前項"),
    ("G0400012", "20090925", "5", 2, 57, "前項"),
    ("G0400013", "20240202", "4", 2, 51, "前項第一款"),
    ("G0400067", "20260805", "22-1", 3, 53, "前二項"),
    ("H0060069", "20190227", "12", 1, 69, "第六條"),
    ("H0060069", "20190227", "12", 1, 73, "第七條"),
    ("H0060069", "20190227", "12", 1, 77, "第九條"),
    ("H0120001", "20260715", "38", 2, 53, "前項"),
    ("H0170101", "20150701", "5", 3, 18, "前項"),
    ("K0090065", "20211018", "4-1", 3, 69, "前二項"),
    ("M0100016", "20200722", "13", 2, 28, "前項"),
    ("M0140049", "20221202", "13", 4, 55, "前項"),
    ("O0050024", "20250103", "31", 2, 91, "前項第一款"),
    ("O0100008", "20240412", "3", 2, 58, "前項"),
    ("P0050001", "20180613", "5-1", 3, 32, "前二項"),
    ("P0050001", "20180613", "5-1", 5, 18, "前項"),
    ("P0050001", "20180613", "5-1", 7, 18, "前項"),
    ("P0050013", "20260128", "5", 3, 32, "前二項"),
    ("S0030020", "20221221", "5", 2, 25, "前項"),
})
UNKNOWN_LAW = re.compile(
    r"(?:^|依據|依照|依|按|準用|適用|違反|所定|規定|及|與|並|、|，|。|；|[「『（(])"
    r"(?P<name>[\u3400-\u9fff]{2,30}?(?:施行細則|施行法|條例|辦法|規則|準則|通則|規程|法律|法))"
    r"\s*[」』]?\s*(?:之\s*)?$"
)
DECLARATION = re.compile(r"[（(]\s*(?:以下|下)(?:均)?(?:簡)?稱\s*[「『]?([^）)「」『』]{1,35})[」』]?\s*[）)]")
INLINE_DECLARATION = re.compile(r"\s*" + DECLARATION.pattern + r"\s*")
ENABLING_LAW = re.compile(r"^本[^，。]{1,10}?依([^，。第]+)(?=第)")
CHAPTER_LOCATION = re.compile(rf"(?:第\s*{N}\s*[編章節](?:\s*之\s*{N})?\s*)+$")
CHAPTER_IN_LIST = re.compile(rf"第\s*{N}\s*章(?:\s*之\s*{N})?\s*(?P<title>[^、。；，！？」』]{{1,30}}?)[、]\s*$")
SCOPE_END = re.compile(r"\s*(?:[」』]\s*)?(?:之\s*)?$")
LAW_ANAPHORA = {"同法", "同條例", "同辦法", "該法", "該條例", "該規則", "該辦法"}
SUBITEM_LINE = re.compile(rf"(?m)^[（(]([{NUMBER}]+)[）)]")
TITLE_EDITION = re.compile(r"(?P<title>.+)[（(](?:新|舊)\s*(\d+)\.(\d+)\.(\d+)\s*制定[）)]")
REGULATIONS_OF = re.compile(r"(?P<base>本法|本條例|同法|同條例|該法|該條例|其)施行細則\s*(?:之\s*)?$")
UNSUPPORTED_SUBITEM = re.compile(rf"\s*(?:第\s*{N}\s*目(?:之\s*{N})?|(?:前|同|次|本)目)")
ALIASES = {
    "憲法": "A0000001", "憲法增修條文": "A0000002", "增修條文": "A0000002",
    "刑法": "C0000001", "本法": "", "本條例": "", "本規則": "", "本辦法": "",
    "本細則": "", "本準則": "", "本規程": "", "本通則": "", "本憲法": "A0000001",
}


@dataclass(frozen=True)
class Target:
    law: str
    article: str
    paragraph: int | None = None
    item: int | None = None
    subitem: int | None = None
    version: str = ""
    part: int | None = None
    table: bool = False
    all_editions: bool = False
    amendment_deletion: bool = False

    @property
    def snapshot_key(self) -> str:
        return f"{self.law}@{self.version}" if self.version else self.law


@dataclass(frozen=True)
class Reference:
    source: Target
    text: str
    start: int
    end: int
    target: Target | None
    status: str
    reason: str = ""
    versions: tuple[Target, ...] = ()
    source_cell: int | None = None


def article_order(key: str) -> tuple[int, ...]:
    return tuple(map(int, key.split("-")))


def _iso_date(date: re.Match) -> str:
    year, month, day = (number(date[k]) for k in ("year", "month", "day"))
    return f"{year + 1911:04}{month:02}{day:02}"


def target_status(target: Target, corpus: dict[str, Law]) -> tuple[str, str]:
    law = corpus[target.snapshot_key]
    if target.amendment_deletion and target.article in law.amendment_deletions:
        return "exists", "historical_deletion_verified"
    if target.table:
        if (table := law.tables.get(target.article)) is None:
            return "unresolved", "table_not_loaded"
        return ("exists", "") if target.item in table.items else ("missing", "missing_table_item")
    paragraphs = law.articles.get(target.article)
    if paragraphs is None:
        return "missing", "deleted_article" if target.article in law.deleted else "missing_article"
    if target.paragraph is not None:
        if not 1 <= target.paragraph <= len(paragraphs):
            return "missing", "missing_paragraph"
        paragraphs = [paragraphs[target.paragraph - 1]]
    if target.item is not None and not any(target.item in paragraph.items for paragraph in paragraphs):
        return "missing", "missing_item"
    if target.subitem is not None and not any(
        target.subitem in paragraph.subitems.get(target.item, ()) for paragraph in paragraphs
    ):
        return "missing", "missing_subitem"
    if target.part is not None and not any(
        target.part in subitem_parts(paragraph.items.get(target.item, "")).get(target.subitem, ())
        for paragraph in paragraphs
    ):
        return "missing", "missing_subitem_part"
    return "exists", "historical_verified" if target.version else ""


def _back_count(token: str) -> int:
    return number(token[1:-1]) if len(token) > 2 else 1


def _step(token: str, current: int | None, last: int | None) -> int | None:
    if token[0] in {"同", "該"}:
        return last
    if token[0] == "本":
        return current
    if current is None:
        return None
    if token[0] == "次":
        return current + 1
    return current - _back_count(token)


class Checker:
    def __init__(self, corpus: dict[str, Law], aliases: dict[str, str | dict[str, str]] | None = None,
                 former_versions: dict[str, Law | list[Law]] | None = None,
                 historical_snapshots: dict[str, Law] | None = None,
                 reading_dates: dict[str, str] | None = None,
                 pre_promulgation: dict[tuple[str, str], str] | None = None,
                 source_editions: dict[tuple[Target, str, str], str] | None = None):
        former = {}
        snapshots = {}
        self.version_families: dict[str, tuple[str, ...]] = {}
        for title, versions in (former_versions or {}).items():
            editions = sorted([versions] if isinstance(versions, Law) else versions,
                              key=lambda law: law.revision, reverse=True)
            current = corpus.get(editions[0].code) if editions else None
            if (current is None or title not in current.former_titles
                    or any(law.code != current.code or law.title != title for law in editions)):
                raise ValueError(f"全國法規資料庫沿革未認證舊法名稱：{title}")
            keys = tuple(f"{law.code}@{law.revision}" for law in editions)
            former[title] = keys[0]
            snapshots.update(zip(keys, editions))
            if len(editions) > 1:
                self.version_families[keys[0]] = tuple(law.revision for law in editions)
        self.corpus = corpus | snapshots | (historical_snapshots or {})
        self.reading_dates = reading_dates or {}
        self.pre_promulgation = pre_promulgation or {}
        self.source_editions = source_editions or {}
        self.article_keys = {
            code: sorted(law.articles, key=article_order) for code, law in self.corpus.items()
        }
        self.article_orders = {
            code: list(map(article_order, keys)) for code, keys in self.article_keys.items()
        }
        global_aliases = {}
        self.source_aliases: dict[str, dict[str, str]] = {}
        for name, value in (aliases or {}).items():
            if isinstance(value, str):
                global_aliases[name] = value
            else:
                for source, target in value.items():
                    self.source_aliases.setdefault(source, {})[name] = target
        self.names = ALIASES | former | {law.title: law.code for law in corpus.values()} | global_aliases
        self.qualified_names = {
            title + chapter + "章": code
            for title, code in self.names.items() if code in corpus
            for chapter in corpus[code].chapters if chapter.endswith("罪")
        }
        self.editions: dict[str, list[tuple[str, str]]] = {}
        self.canonical_title = {key: title for title, key in former.items()}
        for code, law in corpus.items():
            title = law.title
            if edition := TITLE_EDITION.fullmatch(title):
                title = edition["title"]
                year, month, day = map(int, edition.groups()[1:])
                date = f"{year + 1911:04}{month:02}{day:02}"
                self.editions.setdefault(title, []).append((date, code))
            self.canonical_title[code] = title
        for editions in self.editions.values():
            editions.sort()
        self.former_names = {name for law in corpus.values() for name in law.former_titles} - self.names.keys()
        self.name_lengths = sorted({
            len(name) for name in self.names.keys() | self.qualified_names.keys() | self.former_names | LAW_ANAPHORA
        }, reverse=True)
        self.aliases = {}
        self.enabling_items: dict[str, Target] = {}

    def _name_suffix(self, text: str, local: dict[str, str]) -> tuple[str, int] | None:
        candidate = max((name for name in local if text.endswith(name)), key=len, default="")
        for size in self.name_lengths:
            if size <= len(candidate):
                break
            if size <= len(text):
                suffix = text[-size:]
                if (suffix in self.names or suffix in self.qualified_names
                        or suffix in self.former_names or suffix in LAW_ANAPHORA):
                    return suffix, len(text) - size
        return (candidate, len(text) - len(candidate)) if candidate else None

    def _named(self, prefix: str, local: dict[str, str]) -> tuple[str, int] | None:
        end = SCOPE_END.search(prefix).start()
        text = prefix[:end]
        if text.endswith(("）", ")")):
            trailing = list(DECLARATION.finditer(text))
            if trailing and trailing[-1].end() == len(text):
                text = text[:trailing[-1].start()].rstrip()
        if named := self._name_suffix(text, local):
            return named
        if chapter := CHAPTER_LOCATION.search(text):
            return self._name_suffix(text[:chapter.start()].rstrip(), local)
        if "以下" not in text and "下稱" not in text:
            return None
        # Some citations insert an agency abbreviation inside the official law title.
        removed = list(INLINE_DECLARATION.finditer(text))
        if removed:
            plain = INLINE_DECLARATION.sub("", text)
            if named := self._name_suffix(plain, local):
                name, position = named
                for definition in removed:
                    if position >= definition.start():
                        position += definition.end() - definition.start()
                return name, position
        return None

    def _aliases(self, law: Law) -> dict[str, str]:
        local = self.source_aliases.get(law.code, {}).copy()
        if re.fullmatch(r"[0-9]{8}", law.revision):
            for title, editions in self.editions.items():
                eligible = [code for date, code in editions if date <= law.revision]
                if eligible:
                    local[title] = law.code if self.canonical_title[law.code] == title else eligible[-1]
        parent_title, suffix, _ = law.title.rpartition("施行細則")
        if suffix and law.title.endswith(suffix):
            if parent := local.get(parent_title) or self.names.get(parent_title):
                for alias, code in ALIASES.items():
                    if code == "" and parent_title.endswith(alias[1:]):
                        local.setdefault(alias, parent)
        for paragraphs in law.articles.values():
            for paragraph in paragraphs:
                for text in (paragraph.text, *paragraph.items.values()):
                    if "以下" not in text and "下稱" not in text:
                        continue
                    for definition in DECLARATION.finditer(text):
                        preceding = re.sub(r"(?:之)?規定\s*$", "", text[:definition.start()])
                        named = self._named(preceding, local)
                        if named:
                            code = local.get(named[0], self.names.get(named[0]))
                            if code:
                                local[definition[1].strip()] = code
        basis = law.articles.get("1", [])
        if basis and (authority := ENABLING_LAW.match(basis[0].text)):
            name = authority[1].strip()
            if name in self.names and not name == law.title:
                for alias in ALIASES:
                    if (alias.startswith("本") and ALIASES[alias] == ""
                            and name.endswith(alias[1:]) and not law.title.endswith(alias[1:])):
                        local.setdefault(alias, self.names[name])
                citation = CITATION.match(basis[0].text, authority.end())
                if citation and citation["p"] and citation["i"] and not (citation["s"] or citation["sr"]):
                    definition = INLINE_DECLARATION.match(basis[0].text, citation.end())
                    parent = self.names[name]
                    if definition and definition[1] == "本款" and parent in self.corpus:
                        self.enabling_items[law.code] = self._resolve(
                            citation, Target(law.code, "1", 1), None, parent, False
                        )[0]
        return local

    def _nearby_law(self, text: str, local: dict[str, str], ending: str = "") -> str | None:
        best_end, best_length, best_code = 0, 0, None
        for names in (self.names, local):
            for name, code in names.items():
                if not code or code not in self.corpus:
                    continue
                if ending and not self.canonical_title[code].endswith(ending):
                    continue
                start = text.rfind(name)
                if start < 0:
                    continue
                end = start + len(name)
                if (end, len(name)) >= (best_end, best_length):
                    best_end, best_length, best_code = end, len(name), code
        return best_code

    def _regulations(self, prefix: str, source: Target, last: Target | None,
                     local: dict[str, str]) -> tuple[str, int] | None:
        shorthand = REGULATIONS_OF.search(prefix)
        if not shorthand:
            return None
        base = shorthand["base"]
        if base.startswith("本"):
            parent = local.get(base)
            if not parent and self.canonical_title[source.law].endswith(base[1:]):
                parent = source.law
        else:
            parent = self._nearby_law(prefix[:shorthand.start()], local)
            if not parent and last and last.snapshot_key != source.law:
                parent = last.snapshot_key
        if parent in self.corpus:
            title = self.canonical_title[parent] + "施行細則"
            if code := self.names.get(title):
                return code, shorthand.start()
        return None

    def _scope(self, prefix: str, source: Target, last: Target | None
               ) -> tuple[str | None, str, int | None]:
        local = self.aliases[source.law]
        if named := self._named(prefix, local):
            name, position = named
            if name in LAW_ANAPHORA:
                nearby = self._nearby_law(prefix[:position], local, name[1:])
                if nearby is not None:
                    return nearby, "", position
                if last is not None:
                    return last.snapshot_key, "", position
                return None, "missing_law_antecedent", position
            code = local.get(name, self.names.get(name, self.qualified_names.get(name)))
            if code is None and name in self.former_names:
                return None, f"former_law_title:{name}", position
            if code == "":
                if not self.canonical_title[source.law].endswith(name[1:]):
                    return None, f"unbound_alias:{name}", position
                code = source.law
            if code in self.corpus:
                return code, "", position
            return None, f"law_not_loaded:{code}", position
        if chapter := CHAPTER_IN_LIST.search(prefix):
            if name := self._named(prefix[:chapter.start()], local):
                code = local.get(name[0], self.names.get(name[0]))
                if code in self.corpus and chapter["title"].strip() in self.corpus[code].chapters:
                    return code, "", name[1]
        if regulations := self._regulations(prefix, source, last, local):
            code, position = regulations
            return code, "", position
        unknown = UNKNOWN_LAW.search(prefix)
        if unknown and not re.match(r"^第|^(?:本法|同法)(?:規定|所定)|^(?:前條|前項|本條|本項)",
                                    unknown["name"]):
            return None, f"unknown_law:{unknown['name']}", unknown.start("name")
        return None, "", None

    def _resolve(self, match: re.Match, source: Target, last: Target | None,
                 scoped: str | None, inherited: bool, *, exact_version: bool = False) -> list[Target]:
        def target(article, paragraph=None, item=None, subitem=None, part=None, table=False):
            code, _, version = law.partition("@")
            grouped = (law in self.version_families and not exact_version
                       and (bool(scoped) or bool(last and law == last.snapshot_key and last.all_editions)))
            return Target(code, article, paragraph, item, subitem, version, part, table, grouped)

        fields = match.groupdict()
        if (not scoped and source.item is None and fields["only_ir"] == "本款"
                and not (fields["s"] or fields["sr"]) and (basis := self.enabling_items.get(source.law))):
            return [basis]
        article = None
        paragraph = None
        item = None
        relative_law = scoped or source.law
        if not scoped and inherited and last and last.version and last.law == source.law:
            relative_law = last.snapshot_key
        if fields["a"] is not None:
            law = scoped or (last.snapshot_key if inherited and last else source.law)
            article = str(number(fields["a"]))
            branch = fields["branch"] or fields["dash"]
            if branch is not None:
                article += f"-{number(branch)}"
        elif token := fields["ar"]:
            if token in {"同條", "同條項", "該條"}:
                if last is None or (scoped and scoped.partition("@")[0] != last.law):
                    return []
                law, article = scoped or last.snapshot_key, last.article
                if token == "同條項":
                    if last.paragraph is None:
                        return []
                    paragraph = last.paragraph
            elif relative_law.partition("@")[0] != source.law:
                return []
            else:
                law = relative_law
                if token == "本條":
                    article = source.article
                else:
                    if law != source.law and source.article not in self.corpus[law].articles:
                        return []
                    keys = self.article_keys[law]
                    position = bisect_left(self.article_orders[law], article_order(source.article))
                    start = position + 1 if token == "次條" else position - _back_count(token)
                    end = start + 1 if token == "次條" else position
                    if start < 0 or end > len(keys):
                        return []
                    if end - start > 1 and not any(fields[name] for name in ("p", "pr", "i", "ir", "s", "sr")):
                        return [target(key) for key in keys[start:end]]
                    if end - start != 1:
                        return []
                    article = keys[start]
        else:
            uses_same = fields["bare_pr"] in {"同項", "該項"} or fields["only_ir"] in {"同款", "該款"}
            local_relative = LOCAL_PARA.search(fields["bare_pr"] or fields["only_ir"] or "")
            if last and (uses_same or (inherited and not local_relative)):
                if scoped and scoped.partition("@")[0] != last.law:
                    return []
                law, article = scoped or last.snapshot_key, last.article
                if fields["only_i"] or fields["only_ir"]:
                    paragraph = last.paragraph
            else:
                if uses_same or relative_law.partition("@")[0] != source.law:
                    return []
                law, article = relative_law, source.article
                if fields["only_i"] or fields["only_ir"]:
                    paragraph = source.paragraph
        subitem_text = fields["s"] or fields["bare_s"]
        subitem_relative = fields["sr"] or fields["bare_sr"]
        if fields["bare_s"] or fields["bare_sr"]:
            same_subitem = fields["bare_sr"] == "同目"
            parent = last if last and last.item and (same_subitem or (inherited and fields["bare_s"])) else source
            law, article, paragraph, item = parent.snapshot_key, parent.article, parent.paragraph, parent.item
        p = fields["p"] or fields["bare_p"]
        pr = fields["pr"] or fields["bare_pr"]
        i = fields["i"] or fields["bare_i"] or fields["only_i"]
        ir = fields["ir"] or fields["bare_ir"] or fields["only_ir"]
        same_article = (law.partition("@")[0], article) == (source.law, source.article)
        last_article = last is not None and (law.partition("@")[0], article) == (last.law, last.article)
        if p is not None:
            paragraph = number(p)
        elif pr:
            current = source.paragraph if same_article else None
            paragraph = _step(pr, current, last.paragraph if last_article else None)
            if paragraph is None or paragraph < 1:
                return []
            if pr.startswith("前") and _back_count(pr) > 1:
                if i or ir:
                    return []
                return [target(article, value) for value in range(paragraph, current)]
        if i is not None:
            item = number(i)
        elif ir:
            if (p is not None and ir.startswith("前") and not (subitem_text or subitem_relative)
                    and (source.item is None or not same_article or paragraph != source.paragraph)
                    and 1 < (count := _back_count(ir)) <= 5000):
                return [target(article, paragraph, item) for item in range(1, count + 1)]
            if paragraph is None:
                paragraph = source.paragraph if same_article else None
            current = source.item if same_article and paragraph == source.paragraph else None
            last_item = last.item if last_article and paragraph == last.paragraph else None
            item = _step(ir, current, last_item)
            if item is None or item < 1:
                return []
            if ir.startswith("前") and _back_count(ir) > 1:
                return [target(article, paragraph, value) for value in range(item, current)]
        subitem = None
        if subitem_text or subitem_relative:
            if item is None:
                return []
            if subitem_text:
                subitem = number(subitem_text)
            elif (subitem_relative == "同目" and last
                  and (law, article, paragraph, item) == (last.snapshot_key, last.article, last.paragraph, last.item)):
                subitem = last.subitem
            elif ((law, article, paragraph, item) == (source.law, source.article, source.paragraph, source.item)
                  and source.subitem is not None and subitem_relative != "同目"):
                subitem = _step(subitem_relative, source.subitem, None)
                if subitem is not None and subitem < 1:
                    return []
            if subitem is None:
                return []
        part = fields["part"] or fields["bare_part"]
        table = bool(inherited and last and last.table and fields["only_i"])
        return [target(article, paragraph, item, subitem, number(part) if part else None, table)]

    def _expand(self, start: Target, end: Target) -> list[Target] | None:
        if start.snapshot_key != end.snapshot_key:
            return None
        if start.part is not None or end.part is not None:
            if (start.part is not None and end.part is not None
                    and replace(start, part=None) == replace(end, part=None)
                    and 0 <= end.part - start.part <= 5000):
                return [replace(start, part=n) for n in range(start.part, end.part + 1)]
            return None
        if start.subitem is not None or end.subitem is not None:
            if (start.subitem is not None and end.subitem is not None
                    and replace(start, subitem=None) == replace(end, subitem=None)
                    and 0 <= end.subitem - start.subitem <= 5000):
                return [replace(start, subitem=n) for n in range(start.subitem, end.subitem + 1)]
            return None
        if start.article != end.article and start.item is end.item is None:
            low, high = article_order(start.article), article_order(end.article)
            if low < high:
                keys = self.article_keys[start.snapshot_key]
                deletions = self.corpus[start.snapshot_key].amendment_deletions
                if start.article in deletions or end.article in deletions:
                    keys = sorted(self.corpus[start.snapshot_key].articles.keys() | deletions, key=article_order)
                interior = (Target(start.law, key, version=start.version, all_editions=start.all_editions)
                            for key in keys
                            if low < article_order(key) < high)
                return [start, *interior, end]
        if start.item is not None and end.item is not None and start.paragraph == end.paragraph:
            if start.article == end.article and 0 <= end.item - start.item <= 5000:
                return [replace(start, item=i) for i in range(start.item, end.item + 1)]
        elif start.item is end.item is None:
            if start.paragraph is not None and end.paragraph is not None:
                if start.article == end.article and 0 <= end.paragraph - start.paragraph <= 5000:
                    return [replace(start, paragraph=p) for p in range(start.paragraph, end.paragraph + 1)]
            elif start.paragraph is end.paragraph is None and start.article == end.article:
                return [start]
        return None

    def _version_targets(self, target: Target) -> tuple[Target, ...]:
        if not target.all_editions:
            return ()
        return tuple(replace(target, version=version, all_editions=False)
                     for version in self.version_families.get(target.snapshot_key, ()))

    def _compact_targets(self, match: re.Match, source: Target, last: Target | None,
                         scoped: str | None, inherited: bool, *, exact_version: bool = False) -> list[Target]:
        numerals = re.split(r"[、與及或]\s*(?:第\s*)?", match["numbers"])
        if len(numerals) == 2 and len(numerals[-1]) > 1 and numerals[-1].endswith("兩"):
            numerals[-1] = numerals[-1][:-1]
        lead = match["lead"] or ""
        targets = []
        for numeral in numerals:
            explicit = CITATION.fullmatch(f"{lead}第{numeral}{match['unit']}")
            if explicit is None:
                return []
            targets.extend(self._resolve(explicit, source, last, scoped, inherited, exact_version=exact_version))
        return targets

    def _historical_scope(self, prefix: str, current_relative: bool) -> bool:
        if VERSION_TEXT.search(prefix.rstrip()):
            return True
        if not HISTORICAL.search(prefix):
            return False
        if OPERATIVE_TRANSITION.search(prefix) or RECURRING_PUBLICATION.search(prefix):
            return False
        # In a transitional clause, "before enactment" can qualify the subject
        # while a standalone "preceding paragraph" belongs to the operative rule.
        subject = TRANSITION_SUBJECT.search(prefix) if current_relative else None
        return not subject or HISTORICAL.search(subject["result"]) is not None

    def _verified_transition(self, source: Target, offset: int, citation: str) -> bool:
        revision = self.corpus[source.law].revision
        key = (source.law, revision, source.article, source.paragraph, offset, citation)
        return source.item is None and key in VERIFIED_TRANSITION_REFERENCES

    def _dated_scope(self, prefix: str, source: Target) -> tuple[str | None, str, int] | None:
        if "年" not in prefix:
            return None
        if self.pre_promulgation and "修正公布前" in prefix and (before := BEFORE_PROMULGATION.search(prefix)):
            if key := self.pre_promulgation.get((before["title"].strip(), _iso_date(before))):
                return key, "", before.start()
        if date := DATED_AMENDMENT.search(prefix):
            code, reason, position = self._scope(prefix[:date.start()], source, None)
        elif date := DATED_NAMED_AMENDMENT.search(prefix):
            name = date["title"].strip("「」『』")
            code, reason, position = self._scope(name, source, None)
            if not code or position != 0:
                return None
            position = date.start()
        else:
            return None
        if reason:
            return None, reason, position if position is not None else date.start()
        revision = _iso_date(date)
        code = (code or source.law).partition("@")[0]
        date_key = f"{code}@{revision}"
        key = code if self.corpus[code].revision == revision else date_key
        if not date["published"] and (reading_key := self.reading_dates.get(date_key)):
            if key in self.corpus and key != reading_key:
                return None, f"historical_date_ambiguous:{date_key}", date.start()
            key = reading_key
        if key in self.corpus:
            return key, "", position if position is not None else date.start()
        return None, f"dated_version_not_loaded:{date_key}", date.start()

    def _fixed_post_amendment_scope(self, prefix: str, source: Target) -> str | None:
        """Resolve this year-only citation only when its exact source is manifest-pinned."""
        if not FIXED_POST_AMENDMENT_REFERENCE.search(prefix) or not self.source_editions:
            return None
        source_revision = self.corpus[source.law].revision
        editions = {
            edition for (location, revision, _target_law), edition in self.source_editions.items()
            if location == source and revision == source_revision
        }
        return next(iter(editions)) if len(editions) == 1 else None

    def scan_text(self, text: str, source: Target, list_law: str | None = None,
                  item_parent: Target | None = None, *, source_cell: int | None = None) -> list[Reference]:
        if source.law not in self.aliases:
            self.aliases[source.law] = self._aliases(self.corpus[source.law])
        references = []
        last = None
        item_scope = None
        task_item_scope = None
        task_assignment_active = False
        previous_list_context = text.startswith("前項通知") and "各款" in text
        last_is_explicit_previous_para = False
        if source.item is None and source.paragraph and (anchor := ITEMS_ANCHOR.match(text)):
            paragraph = self.corpus[source.law].articles[source.article][source.paragraph - 1]
            if not paragraph.items:
                match_anchor = CITATION.match(text, anchor.start("paragraph"))
                targets = self._resolve(match_anchor, source, None, None, False)
                if (targets and target_status(targets[0], self.corpus)[0] == "exists"
                        and self.corpus[source.law].articles[source.article][targets[0].paragraph - 1].items):
                    item_scope = targets[0]
        paragraphs = self.corpus[source.law].articles.get(source.article, ())
        if source.item is None and source.paragraph and 1 < source.paragraph <= len(paragraphs):
            previous, current = paragraphs[source.paragraph - 2], paragraphs[source.paragraph - 1]
            item_numbers = sorted(previous.items)
            complete_classification = (bool(item_numbers)
                                       and item_numbers == list(range(1, item_numbers[-1] + 1))
                                       and bool(PREVIOUS_ITEM_INTRO.search(previous.text)))
            if complete_classification and not current.items:
                task_item_scope = Target(source.law, source.article, source.paragraph - 1)
        pending_reason = ""
        previous_end = 0
        cursor = 0
        base_source = source
        headings = []
        nested_law = None
        if source.item is not None and source.paragraph is not None and ("（" in text or "(" in text):
            paragraph = self.corpus[source.law].articles[source.article][source.paragraph - 1]
            known = paragraph.subitems.get(source.item, ())
            headings = [(marker.start(), value) for marker in SUBITEM_LINE.finditer(text)
                        if (value := number(marker[1])) in known]
            if headings and (intro := NESTED_PROVISION_LIST.search(text[:headings[0][0]])):
                nested_law, _, _ = self._scope(text[:intro.end("law")], source, None)
        heading_offsets = [offset for offset, _ in headings]
        while True:
            match = CITATION.search(text, cursor)
            compact = COMPACT.search(text, cursor)
            if match is None and compact is None:
                break
            if compact and (match is None or compact.start() <= match.start()):
                match = compact
            else:
                compact = None
            start, end = match.span()
            if (not compact and match["only_ir"] == "本款"
                    and base_source.article == "1" and base_source.paragraph == 1
                    and base_source.law in self.enabling_items
                    and (definition := INLINE_DECLARATION.match(text, previous_end))
                    and definition.span(1) == (start, end)):
                previous_end = cursor = definition.end()
                continue
            heading = bisect_right(heading_offsets, start)
            source = replace(base_source, subitem=headings[heading - 1][1]) if heading else base_source
            prefix = text[previous_end:start]
            subdivision = False
            if not compact and last is not None:
                if match["bare_s"] and last.subitem is not None and PERSON_SUBITEM_LIST.fullmatch(prefix):
                    subdivision = True
                if match["only_i"] and (last.paragraph is not None or last.article != source.article):
                    subdivision = SUBDIVISION_INTRO.fullmatch(prefix) is not None
                if (match["only_i"] and last.snapshot_key == source.law
                        and last.article == source.article and last.paragraph is not None
                        and source.paragraph is not None and last.paragraph < source.paragraph
                        and not self.corpus[source.law].articles[source.article][source.paragraph - 1].items):
                    subdivision = (subdivision or LOCAL_ITEM_LIST.fullmatch(prefix) is not None
                                   or (last.item is not None and (BARE_ITEM_LINK.fullmatch(prefix) is not None
                                                                 or ITEM_CONTINUATION.search(prefix) is not None
                                                                 or RELATED_ITEM_LINK.fullmatch(prefix) is not None)))
                if (match["only_i"] and last.item is not None
                        and (last.snapshot_key, last.article) != (source.law, source.article)):
                    subdivision = subdivision or ENUMERATED_ITEM_LINK.fullmatch(prefix) is not None
                if (match["only_i"] and source.snapshot_key == "D0120029" and source.article == "157"
                        and source_cell is not None and last.snapshot_key == source.law
                        and last.article == "12" and last.subitem == 1 and last.item == 5
                        and TABLE_ROW5_CONTINUATION.fullmatch(prefix)):
                    subdivision = True
                if (match["only_i"] and last.item is not None and last.paragraph is not None
                        and prefix.strip() == "得與" and COMBINED_DISPOSITION.match(text, end)):
                    subdivision = True
                if (match["bare_p"] and last.paragraph is not None) or (match["only_i"] and last.item is not None):
                    subdivision = subdivision or SUBDIVISION_LINK.fullmatch(prefix) is not None
                if ((match["bare_p"] or match["only_i"]) and prefix.strip() == "除"
                        and EXCLUDED_SUBDIVISION.match(text, end)):
                    subdivision = True
                if (match["only_i"] and last.snapshot_key != source.law and last.item is not None
                        and CALCULATED_ITEM_LINK.fullmatch(prefix)):
                    subdivision = True
            same = not compact and (match["ar"] in {"同條", "同條項", "該條"} or match["bare_pr"] in {"同項", "該項"}
                                    or match["only_ir"] in {"同款", "該款"} or match["bare_sr"] == "同目")
            exception = (last is not None and last.snapshot_key != source.law
                         and PROVISION_EXCEPTION_HEAD.fullmatch(prefix) is not None
                         and PROVISION_EXCEPTION_TAIL.match(text, end) is not None)
            if BOUNDARY.search(prefix) and not (subdivision or exception):
                if not same or re.search(r"[「」『』]", prefix):
                    last = None
                pending_reason = ""
            attached_compact = (compact is not None and not compact["lead"]
                                and compact["unit"] in {"項", "款"}
                                and last is not None and not prefix.strip())
            linked = subdivision or attached_compact or exception or LIST_LINK.fullmatch(prefix) is not None
            # Item 15 of the 2007 sentence-reduction law is one Penal Code offense list.
            # Keep the explicit Penal Code scope across its Article 176 object phrase
            # ("故意炸燬第173條之物") and the remaining coordinated citations.
            crime_list_continuation = (
                source.law == "C0010026" and source.article == "3"
                and source.paragraph == 1 and source.item == 15
                and last is not None and last.law == "C0000001"
                and self.source_editions.get(
                    (source, self.corpus[source.law].revision, "C0000001")
                ) == last.snapshot_key
                and target_status(last, self.corpus)[0] == "exists"
            )
            linked = linked or crime_list_continuation
            if not linked and ((last and last.snapshot_key != source.law) or pending_reason):
                linked = SCOPED_LIST_LINK.search(prefix) is not None
                if last is not None and last.snapshot_key != source.law:
                    linked = (linked or DISPOSITION_LINK.fullmatch(prefix) is not None
                              or APPLICATION_LINK.fullmatch(prefix) is not None)
            scoped, reason, name_position = self._scope(prefix, source, last)
            exact_version = False
            if (not scoped and not reason and cursor == 0 and item_parent and ITEM_HEADING.fullmatch(prefix.strip())
                    and (compact["unit"] == "款" and not compact["lead"] if compact else match["only_i"])):
                last, linked = item_parent, True
            if not scoped and not reason and (compact or match["a"]):
                if heading and nested_law and cursor <= headings[heading - 1][0]:
                    scoped = nested_law
                elif cursor == 0 and list_law:
                    scoped = list_law
            if (not compact and not scoped and not match["a"] and not match["ar"]
                    and (attachment := ATTACHMENT_SCOPE.search(prefix))):
                reason = "attachment_reference"
                name_position = attachment.start()
            elif (not compact and not scoped and match["bare_p"] and AREA_NOTICE.search(prefix)
                  and re.match(rf"\s*(?:至|到)\s*第\s*{N}\s*項地區", text[end:])):
                reason = "notice_reference"
            elif dated := self._dated_scope(prefix, source):
                scoped, reason, name_position = dated
                exact_version = bool(scoped)
            elif fixed_edition := self._fixed_post_amendment_scope(prefix, source):
                scoped, exact_version = fixed_edition, True
                name_position = FIXED_POST_AMENDMENT_REFERENCE.search(prefix).start()
            elif self._historical_scope(
                prefix, not compact and not scoped and not match["a"]
                and bool(LOCAL_PARA.search(match["bare_pr"] or match["ar"] or ""))
            ) and not self._verified_transition(source, start, match.group().strip()):
                reason = "version_dependent"
            numeric_attachment_range_end = bool(
                re.fullmatch(rf"至\s*{N}\s*、", prefix.strip())
                and ATTACHMENT_PART_RANGE.search(text[:start])
            )
            if (not compact and match["a"] and pending_reason == "attachment_reference"
                    and (prefix.strip() == "、" or numeric_attachment_range_end)):
                pending_reason = ""
            elif linked and not reason and not scoped:
                if compact or not LOCAL_PARA.search(match["bare_pr"] or match["only_ir"] or ""):
                    reason = pending_reason
            task_parent_is_last = bool(
                task_item_scope and last
                and last.snapshot_key == task_item_scope.snapshot_key
                and last.article == task_item_scope.article
                and last.paragraph == task_item_scope.paragraph
            )
            task_assignment_direct = bool(
                task_item_scope and not compact and match["only_i"] and not scoped
                and TASK_ASSIGNMENT_END.search(prefix)
                and (last is None or task_parent_is_last)
            )
            if task_assignment_direct:
                task_assignment_active = True
            elif not (task_assignment_active and task_parent_is_last
                      and ITEM_ENUMERATION_CONTINUATION.fullmatch(prefix)):
                task_assignment_active = False
            if not exact_version and self.source_editions:
                scope_code = scoped
                explicit_article = compact["unit"] == "條" if compact else match["a"] is not None
                if not scope_code and explicit_article and (not linked or not last or last.law == source.law):
                    scope_code = source.law
                key = (source, self.corpus[source.law].revision, scope_code)
                if assigned := self.source_editions.get(key):
                    scoped, exact_version = assigned, True
            if reason:
                targets = []
            elif compact:
                targets = self._compact_targets(compact, source, last, scoped, linked, exact_version=exact_version)
            else:
                anchor = last
                inherit = linked and not scoped
                previous_item_number = number(match["only_i"]) if not compact and match["only_i"] else None
                previous_item_exists = bool(
                    task_item_scope and previous_item_number in
                    self.corpus[task_item_scope.snapshot_key].articles[task_item_scope.article][
                        task_item_scope.paragraph - 1].items
                )
                task_assignment_link = bool(
                    task_assignment_active and task_item_scope and not compact and match["only_i"]
                    and previous_item_exists and not scoped
                    and (last is None or task_parent_is_last)
                )
                explicit_previous_item_link = bool(
                    previous_list_context and last_is_explicit_previous_para
                    and task_parent_is_last and task_item_scope and not compact and match["only_i"]
                    and previous_item_exists and not scoped
                )
                if task_assignment_link or explicit_previous_item_link:
                    anchor, inherit = task_item_scope, True
                if (item_scope and not scoped and match["only_i"] and ANCHORED_ITEM_LINK.search(prefix)
                        and (not inherit or last is None or last == item_scope)):
                    anchor, inherit = item_scope, True
                if (last and not scoped and match["only_i"]
                        and ((prefix.strip() == "表列" and last.paragraph is None and last.item is None)
                             or (last.table and prefix.rstrip().endswith("同表")))):
                    anchor, inherit = Target(last.law, last.article, version=last.version, table=True), True
                targets = self._resolve(match, source, anchor, scoped, inherit, exact_version=exact_version)
            range_versions = ()
            if separator := RANGE.match(text, end):
                if endpoint := CITATION.match(text, separator.end()):
                    end = endpoint.end()
                    if len(targets) == 1:
                        endpoints = self._resolve(endpoint, source, targets[0], None, True)
                        first = targets[0]
                        targets = (self._expand(first, endpoints[0]) or []) if len(endpoints) == 1 else []
                        if targets and (variants := self._version_targets(first)[1:]):
                            expansions = [self._expand(variant, replace(endpoints[0], version=variant.version,
                                                                       all_editions=False))
                                          for variant in variants]
                            addresses = [replace(target, version="", all_editions=False) for target in targets]
                            if any(expansion is None or [replace(t, version="") for t in expansion] != addresses
                                   for expansion in expansions):
                                range_versions = tuple(t for expansion in (targets, *expansions)
                                                       for t in expansion or ())
                                targets, reason = [], "historical_range_varies"
                    else:
                        targets = []
                    reason = reason or ("unsupported_range" if not targets else "")
            if targets and targets[-1].part is not None:
                while tail := PART_TAIL.match(text, end):
                    next_part = replace(targets[-1], part=number(tail["part"]))
                    end = tail.end()
                    if tail["range"]:
                        extension = self._expand(targets[-1], next_part)
                        if not extension:
                            targets, reason = [], "unsupported_range"
                            break
                        targets.extend(extension[1:])
                    else:
                        targets.append(next_part)
            if subitem := UNSUPPORTED_SUBITEM.match(text, end):
                end = subitem.end()
                targets, reason = [], reason or "subitem"
            if name_position is not None:
                start = previous_end + name_position
            evidence = text[start:end]
            if targets and targets[0].table and targets[0].article not in self.corpus[targets[0].snapshot_key].tables:
                references.append(Reference(source, evidence, start, end, None, "unresolved", "table_not_loaded", source_cell=source_cell))
                last, pending_reason = targets[-1], ""
            elif targets:
                for target in targets:
                    if (target.version and not target.all_editions and not target.table
                            and target.paragraph is None and target.item is None
                            and target.article in self.corpus[target.snapshot_key].amendment_deletions):
                        target = replace(target, amendment_deletion=True)
                    status, detail = target_status(target, self.corpus)
                    versions = self._version_targets(target)
                    found = sum(target_status(variant, self.corpus)[0] == "exists" for variant in versions)
                    if found < len(versions):
                        detail = "historical_address_varies" if found else "historical_address_unavailable"
                        references.append(Reference(source, evidence, start, end, None, "unresolved",
                                                    detail, versions, source_cell))
                    else:
                        references.append(Reference(source, evidence, start, end, target, status, detail, versions, source_cell))
                last = targets[-1]
                pending_reason = ""
            else:
                detail = reason or "missing_relative_context"
                references.append(Reference(source, evidence, start, end, None, "unresolved", detail, range_versions, source_cell))
                last = None
                pending_reason = detail if detail.startswith(("unknown_law:", "law_not_loaded:",
                                                               "version_dependent", "dated_version_not_loaded:",
                                                               "historical_date_ambiguous:",
                                                               "unbound_alias:", "former_law_title:",
                                                               "historical_range_varies", "attachment_reference",
                                                               "notice_reference")) else ""
            last_is_explicit_previous_para = bool(
                not compact and match["bare_pr"] == "前項" and targets
                and targets[-1].snapshot_key == source.law
                and targets[-1].article == source.article
                and targets[-1].paragraph == source.paragraph - 1
            )
            previous_end = cursor = end
        return references

    def scan(self, law: Law) -> list[Reference]:
        found = []
        for article, paragraphs in law.articles.items():
            for index, paragraph in enumerate(paragraphs, 1):
                source = Target(law.code, article, index)
                intro = self.scan_text(paragraph.text, source)
                found.extend(intro)
                if index == 1:
                    for cell_index, cell in enumerate(law.source_cells.get(article, ()), start=1):
                        found.extend(self.scan_text(cell, source, source_cell=cell_index))
                list_law = None
                item_parent = None
                if paragraph.items and (heading := PROVISION_LIST.search(paragraph.text)):
                    name_end = paragraph.text.rfind("之下列規定", heading.start())
                    list_law, _, _ = self._scope(paragraph.text[:name_end], source, None)
                if paragraph.items and intro and intro[-1].status == "exists" and (parent := intro[-1].target):
                    if (parent.paragraph is not None and parent.item is None and parent != source
                            and QUALIFIED_ITEM_LIST.fullmatch(paragraph.text[intro[-1].end:])
                            and self.corpus[parent.snapshot_key].articles[parent.article][parent.paragraph - 1].items):
                        item_parent = parent
                for item, text in paragraph.items.items():
                    found.extend(self.scan_text(text, replace(source, item=item), list_law, item_parent))
        return found


def target_url(target: Target, corpus: dict[str, Law] | None = None) -> str:
    if target.table and corpus is not None:
        return corpus[target.snapshot_key].tables[target.article].url
    if target.version and corpus is not None:
        return corpus[target.snapshot_key].source_url
    return article_url(target.law, target.article)
