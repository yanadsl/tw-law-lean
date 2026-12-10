"""Recognize Taiwan citation forms and resolve them against a fixed snapshot."""
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, replace
import re

from .source import Law, NUMBER, article_url, number

N = rf"[{NUMBER}]+"
ARTICLE = (rf"第\s*(?P<a>{N})(?:\s*[-－–]\s*(?P<dash>{N}))?\s*條"
           rf"(?:\s*之\s*(?P<branch>{N}))?|(?P<ar>前(?:{N})?條|次條|同條|本條)(?!例|文|件)")
PARAGRAPH = rf"第\s*(?P<p>{N})\s*項|(?P<pr>前(?:{N})?項|次項|(?<!不)同項(?!目)|本項)"
SUBITEM = rf"第\s*(?P<s>{N})\s*目(?!\s*之\s*{N})|(?P<sr>前目|次目|(?<!不)同目(?!錄|的)|本目)"
ITEM = rf"第\s*(?P<i>{N})\s*款|(?P<ir>前(?:{N})?款|次款|(?<!不)同款|本款)"
CITATION = re.compile(
    rf"(?:(?:(?:{ARTICLE})(?:\s*(?:{PARAGRAPH}))?(?:\s*(?:{ITEM}))?"
    rf"|(?:{PARAGRAPH.replace('?P<', '?P<bare_')})(?:\s*(?:{ITEM.replace('?P<', '?P<bare_')}))?"
    rf"|(?:{ITEM.replace('?P<', '?P<only_')}))(?:\s*(?:{SUBITEM}))?|(?:{SUBITEM.replace('?P<', '?P<bare_')}))"
)
RANGE = re.compile(r"\s*(?:至|到)\s*")
LIST_LINK = re.compile(r"\s*(?:但書\s*|本文\s*|前段\s*|後段\s*)?(?:、|及|與|或|暨|以及)\s*")
SUBDIVISION_INTRO = re.compile(r"\s*(?:所列|所定|所稱)\s*")
BARE_ITEM_LINK = re.compile(r"[^。；！？「」『』]{0,100}。\s*(?:依)?\s*")
SUBDIVISION_LINK = re.compile(r"\s*(?:所定|之|規定|應|所列|事項|加計)[^。；！？「」『』]{0,45}[、，；或及]\s*$")
SCOPED_LIST_LINK = re.compile(r"[^。；！？「」『』]{0,45}(?:、|及|與|或|暨|以及)\s*$")
# A disposition can separate two article references governed by the same named law.
DISPOSITION_LINK = re.compile(
    r"\s*(?:前段|後段|本文|但書)?"
    r"(?:許可|施以|撤銷|免其|停止|以保護管束替代|付保護管束)[^，、。；！？「」『』]{0,35}，\s*"
)
LOCAL_PARA = re.compile(r"^前|^次|^本")
VERSION_TEXT = re.compile(r"原$|(?:修正|增訂|公布)(?:公布)?之$")
COMPACT = re.compile(
    rf"(?P<lead>前項|本項)?第\s*(?P<numbers>{N}(?:[、與及或]\s*(?:第\s*)?{N})+)"
    rf"(?P<unit>條|項|款)(?!之)"
)
BOUNDARY = re.compile(r"[。；！？「」『』]")
HISTORICAL = re.compile(r"(?:修正|公布|施行|增訂|修訂|修法)前|修正公布前", re.ASCII)
UNKNOWN_LAW = re.compile(
    r"(?:^|依據|依照|依|按|準用|適用|違反|所定|規定|及|與|並|、|，|。|；|[「『（(])"
    r"(?P<name>[\u3400-\u9fff]{2,30}?(?:施行細則|施行法|條例|辦法|規則|準則|通則|規程|法律|法))"
    r"\s*[」』]?\s*(?:之\s*)?$"
)
DECLARATION = re.compile(r"[（(]\s*(?:以下|下)(?:均)?(?:簡)?稱\s*[「『]?([^）)「」『』]{1,35})[」』]?\s*[）)]")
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


def article_order(key: str) -> tuple[int, ...]:
    return tuple(map(int, key.split("-")))


def target_status(target: Target, corpus: dict[str, Law]) -> tuple[str, str]:
    law = corpus[target.snapshot_key]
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
    return "exists", ""


def _back_count(token: str) -> int:
    return number(token[1:-1]) if len(token) > 2 else 1


def _step(token: str, current: int | None, last: int | None) -> int | None:
    if token[0] == "同":
        return last
    if token[0] == "本":
        return current
    if current is None:
        return None
    if token[0] == "次":
        return current + 1
    return current - _back_count(token)


class Checker:
    def __init__(self, corpus: dict[str, Law], aliases: dict[str, str] | None = None):
        self.corpus = corpus
        self.article_keys = {
            code: sorted(law.articles, key=article_order) for code, law in corpus.items()
        }
        self.article_orders = {
            code: list(map(article_order, keys)) for code, keys in self.article_keys.items()
        }
        self.names = ALIASES | {law.title: law.code for law in corpus.values()} | (aliases or {})
        self.editions: dict[str, list[tuple[str, str]]] = {}
        self.canonical_title = {}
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
            len(name) for name in self.names.keys() | self.former_names | LAW_ANAPHORA
        }, reverse=True)
        self.aliases = {}

    def _named(self, prefix: str, local: dict[str, str]) -> tuple[str, int] | None:
        end = SCOPE_END.search(prefix).start()
        text = prefix[:end]
        if text.endswith(("）", ")")):
            declarations = list(DECLARATION.finditer(text))
            if declarations and declarations[-1].end() == len(text):
                text = text[:declarations[-1].start()].rstrip()
        candidate = max((name for name in local if text.endswith(name)), key=len, default="")
        for size in self.name_lengths:
            if size <= len(candidate):
                break
            if size <= len(text):
                suffix = text[-size:]
                if suffix in self.names or suffix in self.former_names or suffix in LAW_ANAPHORA:
                    return suffix, len(text) - size
        return (candidate, len(text) - len(candidate)) if candidate else None

    def _aliases(self, law: Law) -> dict[str, str]:
        local = {}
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
                    if "以下" not in text:
                        continue
                    for definition in DECLARATION.finditer(text):
                        named = self._named(text[:definition.start()], local)
                        if named:
                            code = local.get(named[0], self.names.get(named[0]))
                            if code:
                                local[definition[1].strip()] = code
        basis = law.articles.get("1", [])
        if basis and (authority := re.match(r"^本[^，。]{1,10}?依([^，。第]+)第", basis[0].text)):
            name = authority[1].strip()
            if name in self.names and not name == law.title:
                for alias in ALIASES:
                    if (alias.startswith("本") and ALIASES[alias] == ""
                            and name.endswith(alias[1:]) and not law.title.endswith(alias[1:])):
                        local.setdefault(alias, self.names[name])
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
            if not parent and last and last.law != source.law:
                parent = last.law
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
                if last is not None:
                    return last.law, "", position
                nearby = self._nearby_law(prefix[:position], local, name[1:])
                if nearby is not None:
                    return nearby, "", position
                return None, "missing_law_antecedent", position
            code = local.get(name, self.names.get(name))
            if code is None and name in self.former_names:
                return None, f"former_law_title:{name}", position
            if code == "":
                if not self.canonical_title[source.law].endswith(name[1:]):
                    return None, f"unbound_alias:{name}", position
                code = source.law
            if code in self.corpus:
                return code, "", position
            return None, f"law_not_loaded:{code}", position
        if regulations := self._regulations(prefix, source, last, local):
            code, position = regulations
            return code, "", position
        unknown = UNKNOWN_LAW.search(prefix)
        if unknown and not re.match(r"^第|^(?:本法|同法)(?:規定|所定)|^(?:前條|前項|本條|本項)",
                                    unknown["name"]):
            return None, f"unknown_law:{unknown['name']}", unknown.start("name")
        return None, "", None

    def _resolve(self, match: re.Match, source: Target, last: Target | None,
                 scoped: str | None, inherited: bool) -> list[Target]:
        fields = match.groupdict()
        article = None
        paragraph = None
        item = None
        if fields["a"] is not None:
            law = scoped or (last.law if inherited and last else source.law)
            article = str(number(fields["a"]))
            branch = fields["branch"] or fields["dash"]
            if branch is not None:
                article += f"-{number(branch)}"
        elif token := fields["ar"]:
            if token == "同條":
                if last is None or (scoped and scoped != last.law):
                    return []
                law, article = last.law, last.article
            elif scoped and scoped != source.law:
                return []
            else:
                law = source.law
                if token == "本條":
                    article = source.article
                else:
                    keys = self.article_keys[law]
                    position = bisect_left(self.article_orders[law], article_order(source.article))
                    start = position + 1 if token == "次條" else position - _back_count(token)
                    end = start + 1 if token == "次條" else position
                    if start < 0 or end > len(keys):
                        return []
                    if end - start > 1 and not any(fields[name] for name in ("p", "pr", "i", "ir", "s", "sr")):
                        return [Target(law, key) for key in keys[start:end]]
                    if end - start != 1:
                        return []
                    article = keys[start]
        else:
            uses_same = fields["bare_pr"] == "同項" or (fields["only_ir"] == "同款")
            local_relative = LOCAL_PARA.search(fields["bare_pr"] or fields["only_ir"] or "")
            if last and (uses_same or (inherited and not local_relative)):
                law, article = last.law, last.article
                if fields["only_i"] or fields["only_ir"]:
                    paragraph = last.paragraph
            else:
                if uses_same or (scoped and scoped != source.law):
                    return []
                law, article = source.law, source.article
                if fields["only_i"] or fields["only_ir"]:
                    paragraph = source.paragraph
        subitem_text = fields["s"] or fields["bare_s"]
        subitem_relative = fields["sr"] or fields["bare_sr"]
        if fields["bare_s"] or fields["bare_sr"]:
            same_subitem = fields["bare_sr"] == "同目"
            parent = last if last and last.item and (same_subitem or (inherited and fields["bare_s"])) else source
            law, article, paragraph, item = parent.law, parent.article, parent.paragraph, parent.item
        p = fields["p"] or fields["bare_p"]
        pr = fields["pr"] or fields["bare_pr"]
        i = fields["i"] or fields["bare_i"] or fields["only_i"]
        ir = fields["ir"] or fields["bare_ir"] or fields["only_ir"]
        same_article = (law, article) == (source.law, source.article)
        last_article = last is not None and (law, article) == (last.law, last.article)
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
                return [Target(law, article, value) for value in range(paragraph, current)]
        if i is not None:
            item = number(i)
        elif ir:
            if paragraph is None:
                paragraph = source.paragraph if same_article else None
            current = source.item if same_article and paragraph == source.paragraph else None
            last_item = last.item if last_article and paragraph == last.paragraph else None
            item = _step(ir, current, last_item)
            if item is None or item < 1:
                return []
            if ir.startswith("前") and _back_count(ir) > 1:
                return [Target(law, article, paragraph, value) for value in range(item, current)]
        subitem = None
        if subitem_text or subitem_relative:
            if item is None:
                return []
            if subitem_text:
                subitem = number(subitem_text)
            elif (subitem_relative == "同目" and last
                  and (law, article, paragraph, item) == (last.law, last.article, last.paragraph, last.item)):
                subitem = last.subitem
            elif ((law, article, paragraph, item) == (source.law, source.article, source.paragraph, source.item)
                  and source.subitem is not None and subitem_relative != "同目"):
                subitem = _step(subitem_relative, source.subitem, None)
                if subitem is not None and subitem < 1:
                    return []
            if subitem is None:
                return []
        return [Target(law, article, paragraph, item, subitem)]

    def _expand(self, start: Target, end: Target) -> list[Target] | None:
        if start.law != end.law:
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
                interior = (Target(start.law, key) for key in self.article_keys[start.law]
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

    def _compact_targets(self, match: re.Match, source: Target, last: Target | None,
                         scoped: str | None, inherited: bool) -> list[Target]:
        numerals = re.split(r"[、與及或]\s*(?:第\s*)?", match["numbers"])
        if len(numerals) == 2 and len(numerals[-1]) > 1 and numerals[-1].endswith("兩"):
            numerals[-1] = numerals[-1][:-1]
        lead = match["lead"] or ""
        targets = []
        for numeral in numerals:
            explicit = CITATION.fullmatch(f"{lead}第{numeral}{match['unit']}")
            if explicit is None:
                return []
            targets.extend(self._resolve(explicit, source, last, scoped, inherited))
        return targets

    def scan_text(self, text: str, source: Target) -> list[Reference]:
        if source.law not in self.aliases:
            self.aliases[source.law] = self._aliases(self.corpus[source.law])
        references = []
        last = None
        pending_reason = ""
        previous_end = 0
        cursor = 0
        base_source = source
        headings = []
        if source.item is not None and source.paragraph is not None and ("（" in text or "(" in text):
            paragraph = self.corpus[source.law].articles[source.article][source.paragraph - 1]
            known = paragraph.subitems.get(source.item, ())
            headings = [(marker.start(), value) for marker in SUBITEM_LINE.finditer(text)
                        if (value := number(marker[1])) in known]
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
            heading = bisect_right(heading_offsets, start)
            source = replace(base_source, subitem=headings[heading - 1][1]) if heading else base_source
            prefix = text[previous_end:start]
            subdivision = False
            if not compact and last is not None:
                if match["only_i"] and (last.paragraph is not None or last.article != source.article):
                    subdivision = SUBDIVISION_INTRO.fullmatch(prefix) is not None
                if (match["only_i"] and last.item is not None and last.law == source.law
                        and last.article == source.article and last.paragraph is not None
                        and source.paragraph is not None and last.paragraph < source.paragraph
                        and not self.corpus[source.law].articles[source.article][source.paragraph - 1].items):
                    subdivision = subdivision or BARE_ITEM_LINK.fullmatch(prefix) is not None
                if (match["bare_p"] and last.paragraph is not None) or (match["only_i"] and last.item is not None):
                    subdivision = subdivision or SUBDIVISION_LINK.fullmatch(prefix) is not None
            same = not compact and (match["ar"] == "同條" or match["bare_pr"] == "同項"
                                    or match["only_ir"] == "同款" or match["bare_sr"] == "同目")
            if BOUNDARY.search(prefix) and not subdivision:
                if not same or re.search(r"[「」『』]", prefix):
                    last = None
                pending_reason = ""
            attached_compact = (compact is not None and not compact["lead"]
                                and compact["unit"] in {"項", "款"}
                                and last is not None and not prefix.strip())
            linked = subdivision or attached_compact or LIST_LINK.fullmatch(prefix) is not None
            if not linked and ((last and last.law != source.law) or pending_reason):
                linked = SCOPED_LIST_LINK.search(prefix) is not None
                if last is not None and last.law != source.law:
                    linked = linked or DISPOSITION_LINK.fullmatch(prefix) is not None
            scoped, reason, name_position = self._scope(prefix, source, last)
            if HISTORICAL.search(prefix) or VERSION_TEXT.search(prefix.rstrip()):
                reason = "version_dependent"
            elif linked and not reason and not scoped:
                if compact or not LOCAL_PARA.search(match["bare_pr"] or match["only_ir"] or ""):
                    reason = pending_reason
            if reason:
                targets = []
            elif compact:
                targets = self._compact_targets(compact, source, last, scoped, linked)
            else:
                targets = self._resolve(match, source, last, scoped, linked and not scoped)
            if separator := RANGE.match(text, end):
                if endpoint := CITATION.match(text, separator.end()):
                    end = endpoint.end()
                    if len(targets) == 1:
                        endpoints = self._resolve(endpoint, source, targets[0], None, True)
                        targets = (self._expand(targets[0], endpoints[0]) or []) if len(endpoints) == 1 else []
                    else:
                        targets = []
                    reason = reason or ("unsupported_range" if not targets else "")
            if subitem := UNSUPPORTED_SUBITEM.match(text, end):
                end = subitem.end()
                targets, reason = [], "subitem"
            if name_position is not None:
                start = previous_end + name_position
            evidence = text[start:end]
            if targets:
                for target in targets:
                    status, detail = target_status(target, self.corpus)
                    references.append(Reference(source, evidence, start, end, target, status, detail))
                last = targets[-1]
                pending_reason = ""
            else:
                detail = reason or "missing_relative_context"
                references.append(Reference(source, evidence, start, end, None, "unresolved", detail))
                last = None
                pending_reason = detail if detail.startswith(("unknown_law:", "law_not_loaded:",
                                                               "version_dependent", "unbound_alias:", "former_law_title:")) else ""
            previous_end = cursor = end
        return references

    def scan(self, law: Law) -> list[Reference]:
        found = []
        for article, paragraphs in law.articles.items():
            for index, paragraph in enumerate(paragraphs, 1):
                found.extend(self.scan_text(paragraph.text, Target(law.code, article, index)))
                for item, text in paragraph.items.items():
                    found.extend(self.scan_text(text, Target(law.code, article, index, item)))
        return found


def target_url(target: Target, corpus: dict[str, Law] | None = None) -> str:
    if target.version and corpus is not None:
        return corpus[target.snapshot_key].source_url
    return article_url(target.law, target.article)
