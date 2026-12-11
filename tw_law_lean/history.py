"""Read historical MOJ pages and apply explicitly sourced version links."""
from dataclasses import replace
from hashlib import sha256
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from urllib.parse import parse_qs, unquote, urlsplit

from .bulk import ARTICLE_LABEL, _paragraphs
from .references import Reference, Target, target_status
from .source import (ARTICLE_ID, CODE, DELETED, NUMBER, Law, LawPage, Paragraph, number,
                     _legacy_article_lines)


D005_LEGACY_PARAGRAPHS = {
    "19": {3: "第一項第十二款之兒童課後照顧服務，得由直轄市、縣 (市) 政府指定所屬國民小學辦理，其辦理方式、人員資格等相關事項標準，由教育部會同內政部定之。"},
    "37": {3: "繼續安置之聲請，得以電訊傳真或其他科技設備為之。"},
    "38": {
        1: "直轄市、縣 (市) 主管機關、父母、監護人、受安置兒童及少年對於前條第二項裁定有不服者，得於裁定送達後十日內提起抗告。對於抗告法院之裁定不得再抗告。",
        2: "聲請及抗告期間，原安置機關、機構或寄養家庭得繼續安置。",
        3: "安置期間因情事變更或無依原裁定繼續安置之必要者，直轄市、縣 (市)主管機關、父母、原監護人、受安置兒童及少年得向法院聲請變更或撤銷之。",
    },
}


def _normalized_body(paragraphs) -> str:
    return re.sub(r"\s+", "", "".join(
        paragraph.text + "".join(paragraph.items.values()) for paragraph in paragraphs
    ))


def _legacy_article_paragraphs(code: str, article: str, text: str):
    """Recover paragraph boundaries from the explicitly opted-in old MOJ text-pre cells."""
    parser = LawPage(code)
    parser.article = article
    parser.lines = _legacy_article_lines(text)
    parser.finish_article()
    return parser.articles.get(article, [])


def _split_reviewed_paragraphs(text: str, starts: list[str]) -> list[Paragraph]:
    lines = text.splitlines()
    boundaries = [0]
    for marker in starts:
        matches = [index for index, line in enumerate(lines) if line.strip() == marker]
        if len(matches) != 1 or matches[0] <= boundaries[-1]:
            raise ValueError(f"歷史版段落開頭無法唯一核對：{marker}")
        boundaries.append(matches[0])
    paragraphs = []
    for begin, end in zip(boundaries, [*boundaries[1:], len(lines)], strict=True):
        segment = _paragraphs("\n".join(lines[begin:end]).strip())
        if len(segment) != 1:
            raise ValueError("歷史版段落切分與原文版面不符")
        paragraphs.extend(segment)
    if _normalized_body(paragraphs) != re.sub(r"\s+", "", text):
        raise ValueError("歷史版切分後的全文與原文不符")
    return paragraphs


class HistoricalPage(HTMLParser):
    def __init__(self, code: str, revision: str = "", legacy_line_articles: set[str] | None = None,
                 paragraph_starts: dict[str, list[str]] | None = None):
        super().__init__()
        self.code = code
        self.expected_revision = revision
        self.legacy_line_articles = legacy_line_articles or set()
        self.paragraph_starts = paragraph_starts or {}
        self.title = ""
        self.revision = ""
        self.article = ""
        self.articles = {}
        self.deleted = set()
        self.header = ""
        self.capture = None
        self.buffer = []
        self.depth = 0
        self.valid_law = False

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        classes = (attrs.get("class") or "").split()
        if attrs.get("id") == "hlPrint":
            self.valid_law = parse_qs(urlsplit(attrs.get("href", "")).query).get("pcode") == [self.code]
        if self.capture:
            if tag == self.capture[0]:
                self.depth += 1
            if tag == "br":
                self.buffer.append("\n")
            return
        if tag == "th":
            self.capture = (tag, "header")
        elif tag == "td" and self.header in {"法規名稱", "修正日期", "公布日期", "制定日期"}:
            self.capture = (tag, self.header)
        elif tag == "div" and "col-no" in classes:
            self.capture = (tag, "number")
            self.article = ""
        elif tag == "div" and {"col-data", "text-pre"} <= set(classes) and self.article:
            self.capture = (tag, "article")
        if self.capture:
            self.depth = 1
            self.buffer = []

    def handle_data(self, data):
        if self.capture:
            self.buffer.append(data)

    def handle_endtag(self, tag):
        if not self.capture or self.capture[0] != tag:
            return
        self.depth -= 1
        if self.depth:
            return
        role = self.capture[1]
        value = "".join(self.buffer).strip()
        self.capture = None
        if role == "header":
            self.header = value.strip("：:")
        elif role == "法規名稱":
            self.title = value
            self.header = ""
        elif role in {"修正日期", "公布日期", "制定日期"}:
            if match := re.search(r"民國\s*(\d+)\s*年\s*(\d+)\s*月\s*(\d+)\s*日", value):
                year, month, day = map(int, match.groups())
                self.revision = f"{year + 1911:04}{month:02}{day:02}"
            self.header = ""
        elif role == "number":
            if match := ARTICLE_LABEL.fullmatch(value):
                self.article = match[1]
        elif role == "article":
            if self.article in self.deleted or self.article in self.articles:
                raise ValueError(f"歷史快照重複列出第 {self.article} 條")
            if DELETED.fullmatch(value):
                self.deleted.add(self.article)
            elif paragraphs := _paragraphs(value):
                if starts := self.paragraph_starts.get(self.article):
                    paragraphs = _split_reviewed_paragraphs(value, starts)
                if self.article in self.legacy_line_articles:
                    if self.code != "D0050001":
                        raise ValueError(f"{self.code} 不支援舊式段落切分")
                    candidate = _legacy_article_paragraphs(self.code, self.article, value)
                    expected = D005_LEGACY_PARAGRAPHS.get(self.article, {})
                    if _normalized_body(candidate) != re.sub(r"\s+", "", value):
                        raise ValueError(f"{self.code}@{self.expected_revision} 第 {self.article} 條全文正規化不符")
                    if any(index > len(candidate) or candidate[index - 1].text != text
                           for index, text in expected.items()):
                        raise ValueError(f"{self.code}@{self.expected_revision} 第 {self.article} 條官方段落證據不符")
                    paragraphs = candidate
                self.articles[self.article] = paragraphs
            self.article = ""


class LegislativePage(HTMLParser):
    """Read the article cells on a Legislative Yuan full-version page."""

    def __init__(self):
        super().__init__()
        self.cell_depth = 0
        self.article_depth = 0
        self.article = []
        self.heading = []
        self.heading_open = False
        self.spacing = False
        self.articles = {}
        self.deleted = set()

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == "td":
            self.cell_depth += 1
            if re.fullmatch(r"part[0-9]+", attrs.get("id", "")):
                self.article_depth = self.cell_depth
                self.article = []
                self.heading = []
        if not self.article_depth:
            return
        if tag == "font" and attrs.get("color", "").lower() == "c000ff":
            self.heading_open = True
        elif tag == "nobr":
            self.spacing = True
        elif tag == "br" and self.cell_depth > self.article_depth:
            self.article.append("\n")

    def handle_data(self, data):
        if not self.article_depth:
            return
        if self.heading_open:
            self.heading.append(data)
        elif not self.spacing and self.cell_depth > self.article_depth:
            self.article.append(data)

    def handle_endtag(self, tag):
        if tag == "font":
            self.heading_open = False
        elif tag == "nobr":
            self.spacing = False
        elif tag == "td":
            if self.cell_depth == self.article_depth and self.article_depth:
                self.finish_article()
                self.article_depth = 0
            self.cell_depth -= 1

    def finish_article(self):
        label = "".join(self.heading).strip()
        article = re.fullmatch(rf"第\s*([{NUMBER}]+)\s*條(?:\s*之\s*([{NUMBER}]+))?", label)
        if not article:
            raise ValueError(f"立法院歷史版本含無法識別的條號：{label}")
        key = str(number(article[1]))
        if article[2]:
            key += f"-{number(article[2])}"
        if key in self.articles or key in self.deleted:
            raise ValueError(f"立法院歷史版本重複列出第 {key} 條")
        text = "\n".join(line.strip() for line in "".join(self.article).splitlines()).strip()
        if DELETED.fullmatch(text):
            self.deleted.add(key)
        elif paragraphs := _paragraphs(text, fixed_width=False):
            self.articles[key] = paragraphs


def _read_legislative_snapshot(path: Path, code: str, revision: str, url: str,
                               legislative_id: str, expected_title: str, reading_revision: str | None = None) -> Law:
    parsed = urlsplit(url)
    selector = re.fullmatch(r"[0-9A-F]+\^([0-9]{5})([0-9]{7})00\^[0-9]+", unquote(parsed.query))
    if (parsed.scheme != "https" or parsed.netloc != "lis.ly.gov.tw"
            or parsed.path != "/lglawc/lawsingle" or not selector
            or selector[1] != legislative_id or not CODE.fullmatch(code)):
        raise ValueError(f"立法院歷史版本網址不符：{url}")
    data = path.read_bytes()
    html = data.decode("utf-8-sig")
    title = re.search(r'<td\s+class=["\']?law_NA["\']?>\s*([^<]+)<span[^>]*>\(([0-9]+)\)</span>', html)
    selected = re.search(r'class=vs_stay\s*>.*?class=version_1>中華民國(\d+)年(\d+)月(\d+)日公布',
                         html, re.DOTALL)
    if not title or title[1].strip() != expected_title or title[2] != legislative_id or not selected:
        raise ValueError(f"{path} 的立法院法規名稱或代碼不符")
    year, month, day = map(int, selected.groups())
    promulgated = f"{year + 1911:04}{month:02}{day:02}"
    reading = selector[2]
    reading_iso = f"{int(reading[:3]) + 1911:04}{reading[3:]}"
    displayed = (f"版本條文 ({reading})" in html
                 or (reading_revision is not None and f"現行條文 ({reading})" in html))
    if (not displayed or revision not in {promulgated, f"{promulgated}-{reading_iso}"}
            or reading_revision not in {None, reading_iso}):
        raise ValueError(f"{path} 的立法院歷史版本日期不符")
    page = LegislativePage()
    page.feed(html)
    page.close()
    if not page.articles:
        raise ValueError(f"{path} 缺少立法院歷史版本條文")
    return Law(code, expected_title, revision, "", page.articles, page.deleted,
               sha256(data).hexdigest(), url)


def _read_snapshot(path: Path, code: str, revision: str, url: str,
                   legacy_line_articles: set[str] | None = None,
                   paragraph_starts: dict[str, list[str]] | None = None) -> Law:
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or parsed.netloc != "law.moj.gov.tw"
            or parsed.path != "/LawClass/LawOldVer.aspx"
            or parse_qs(parsed.query).get("pcode") != [code] or not CODE.fullmatch(code)):
        raise ValueError(f"歷史版本網址不符：{url}")
    data = path.read_bytes()
    html = data.decode("utf-8-sig")
    page = HistoricalPage(code, revision, legacy_line_articles, paragraph_starts)
    page.feed(html)
    page.close()
    if not page.valid_law or not page.title or page.revision != revision:
        raise ValueError(f"{path} 的歷史版本或法規代碼不符")
    articles, deleted = page.articles, page.deleted
    if not articles:
        structured = LawPage(code, plain_article_labels=True)
        structured.feed(html)
        structured.close()
        articles, deleted = structured.articles, structured.deleted
    if not articles:
        raise ValueError(f"{path} 缺少歷史版本條文")
    if paragraph_starts and any(
        len(articles.get(article, ())) != len(starts) + 1 for article, starts in paragraph_starts.items()
    ):
        raise ValueError(f"{path} 的歷史版段落切分資料不完整")
    return Law(code, page.title, page.revision, "", articles, deleted,
               sha256(data).hexdigest(), url)


def _verify_reading_evidence(path: Path, law: Law, reading_revision: str,
                             entries: list[dict]) -> None:
    """Verify a full MOJ edition against cited articles in official LY divisions."""
    if (not isinstance(reading_revision, str) or not re.fullmatch(r"[0-9]{8}", reading_revision)
            or reading_revision > law.revision):
        raise ValueError(f"{law.code}@{law.revision} 的立院議決日期不符")
    if not isinstance(entries, list) or not entries:
        raise ValueError(f"{law.code}@{law.revision} 缺少立法院分編證據")
    seen_articles: set[str] = set()
    seen_part_articles: set[str] = set()
    for entry in entries:
        try:
            legislative_id = entry["legislative_id"]
            title = entry["legislative_title"]
            articles = entry["articles"]
            snapshot = entry["snapshot"]
            url = entry["url"]
        except (KeyError, TypeError) as exc:
            raise ValueError(f"{law.code}@{law.revision} 的立法院分編證據欄位不完整") from exc
        if (not isinstance(articles, list) or not articles
                or any(not isinstance(article, str)
                       or not ARTICLE_ID.fullmatch(article)
                       for article in articles)
                or len(set(articles)) != len(articles)
                or seen_articles.intersection(articles)):
            raise ValueError(f"{law.code}@{law.revision} 的立法院查核條號重複或格式錯誤")
        if not isinstance(title, str) or not title.startswith(f"{law.title}第"):
            raise ValueError(f"{law.code}@{law.revision} 的立法院分編名稱不符：{title}")
        part_revision = f"{law.revision}-{reading_revision}"
        part = _read_legislative_snapshot(path.parent / snapshot, law.code, part_revision,
                                          url, legislative_id, title, reading_revision)
        part_keys = set(part.articles) | part.deleted
        if seen_part_articles.intersection(part_keys):
            raise ValueError(f"{law.code}@{law.revision} 的立法院分編有重複條號")
        seen_part_articles.update(part_keys)
        for article in articles:
            if article not in part_keys:
                raise ValueError(f"{law.code}@{law.revision} 分編 {title} 缺少第 {article} 條")
            moj_deleted = article in law.deleted
            part_deleted = article in part.deleted
            if moj_deleted != part_deleted:
                raise ValueError(f"{law.code}@{law.revision} 第 {article} 條刪除狀態與分編不符")
            if not moj_deleted and law.articles.get(article) != part.articles.get(article):
                raise ValueError(f"{law.code}@{law.revision} 第 {article} 條本文與分編不符")
        seen_articles.update(articles)


class History:
    """Load cited official editions and recorded source-to-edition mappings."""

    def __init__(self, path: Path | None):
        self.snapshots = {}
        self.citations = {}
        self.named_versions: dict[str, list[Law]] = {}
        self.reading_dates: dict[str, str] = {}
        self.pre_promulgation: dict[tuple[str, str], str] = {}
        self.coexisting_versions: dict[tuple[str, str, str, str], list[str]] = {}
        self.effective_articles: dict[tuple[str, str, str], tuple[str, str]] = {}
        self.source_editions: dict[tuple[Target, str, str], str] = {}
        if path is None:
            return
        for entry in json.loads(path.read_text(encoding="utf-8")):
            code, revision = entry["historical_law"], entry["historical_revision"]
            key = f"{code}@{revision}"
            if key in self.snapshots:
                raise ValueError(f"重複的歷史快照：{key}")
            title = entry.get("former_title")
            reading_revision = entry.get("reading_revision")
            legacy_line_articles = set(entry.get("legacy_line_articles", []))
            paragraph_starts = entry.get("paragraph_starts", {})
            if (not isinstance(paragraph_starts, dict) or any(
                    not ARTICLE_ID.fullmatch(article) or article in legacy_line_articles
                    or not isinstance(starts, list) or not starts
                    or any(not isinstance(marker, str) or not marker.strip() for marker in starts)
                    for article, starts in paragraph_starts.items())
                    or paragraph_starts and entry.get("legislative_id")):
                raise ValueError(f"{key} 的歷史版段落切分設定不符")
            if legacy_line_articles and (code != "D0050001"
                                         or legacy_line_articles != {"19", "37", "38"}):
                raise ValueError(f"{key} 的舊式段落切分範圍不符")
            if "reading_evidence" in entry:
                if legislative_id := entry.get("legislative_id"):
                    raise ValueError(f"{key} 的立法院主快照不接受分編交叉證據")
                if not reading_revision:
                    raise ValueError(f"{key} 的分編證據缺少議決日期")
                law = _read_snapshot(path.parent / entry["snapshot"], code, revision, entry["url"],
                                     legacy_line_articles, paragraph_starts)
                _verify_reading_evidence(path, law, reading_revision, entry["reading_evidence"])
            elif legislative_id := entry.get("legislative_id"):
                law = _read_legislative_snapshot(path.parent / entry["snapshot"], code, revision,
                                                entry["url"], legislative_id, title or entry["legislative_title"],
                                                reading_revision)
            else:
                law = _read_snapshot(path.parent / entry["snapshot"], code, revision, entry["url"],
                                     legacy_line_articles, paragraph_starts)
            if reading_revision:
                if "reading_evidence" not in entry and not legislative_id:
                    raise ValueError(f"{key} 的非立法院快照缺少議決日期證據")
                reading_key = f"{code}@{reading_revision}"
                if reading_key in self.reading_dates:
                    raise ValueError(f"重複的立法院議決日期：{reading_key}")
                self.reading_dates[reading_key] = key
            if title:
                if title != law.title:
                    raise ValueError(f"{key} 的官方舊法名稱不符")
                self.named_versions.setdefault(title, []).append(law)
            if deletions := entry.get("amendment_deletions"):
                if not set(deletions) <= law.deleted:
                    raise ValueError(f"{key} 的修正刪除清單與版本不符")
                law.amendment_deletions = frozenset(deletions)
            if cutoff := entry.get("before_promulgation"):
                marker = (law.title, cutoff)
                if not re.fullmatch(r"[0-9]{8}", cutoff) or revision >= cutoff or marker in self.pre_promulgation:
                    raise ValueError(f"{key} 的修正公布日對應不符")
                self.pre_promulgation[marker] = key
            self.snapshots[key] = law
            for source in entry.get("fixed_sources", []):
                location = Target(source["law"], source["article"], source["paragraph"], source.get("item"))
                scope = (location, source["revision"], code)
                if (scope in self.source_editions or not re.fullmatch(r"[0-9]{8}", source["revision"])
                        or revision[:8] > source["revision"]):
                    raise ValueError(f"法規來源引用版本不符：{scope}")
                self.source_editions[scope] = key
            if effective := entry.get("pending_deletion"):
                revised = effective["promulgated_revision"]
                note = "".join(effective["effective_note"].split())
                if not re.fullmatch(r"[0-9]{8}", revised) or revised <= revision or not note:
                    raise ValueError(f"{key} 的未生效刪除對應不符")
                for article in effective["articles"]:
                    scope = (code, revised, article)
                    if article not in law.articles or scope in self.effective_articles:
                        raise ValueError(f"{key} 第 {article} 條的未生效刪除對應不符")
                    self.effective_articles[scope] = (revision, note)
            for source in entry.get("coexisting_sources", []):
                for article in source["target_articles"]:
                    scope = (source["law"], source["revision"], code, article)
                    self.coexisting_versions.setdefault(scope, []).append(revision)
            for text, (article, paragraph) in entry.get("targets", {}).items():
                target = Target(code, article, paragraph, version=revision)
                citation = (entry["source_law"], entry["source_revision"], entry["source_article"],
                            entry["source_paragraph"], text)
                if citation in self.citations:
                    raise ValueError(f"歷史引用對應重複：{citation}")
                self.citations[citation] = target

    def apply(self, law: Law, reference: Reference, corpus: dict[str, Law] | None = None) -> Reference:
        target = reference.target
        if law.abandon_note and reference.status == "missing" and target and not target.version:
            scope = (law.code, law.revision, target.law, target.article)
            revisions = self.coexisting_versions.get(scope, [])
            if revisions:
                versions = tuple(replace(target, version=revision) for revision in sorted(revisions))
                present = sum(target_status(edition, self.snapshots)[0] == "exists" for edition in versions)
                if present == len(versions):
                    return replace(reference, target=versions[-1], status="exists", reason="historical_verified",
                                   versions=versions)
                reason = "historical_address_varies" if present else "historical_address_unavailable"
                return replace(reference, target=None, status="unresolved", reason=reason, versions=versions)
        if corpus and target and not target.version and not law.abandon_note and reference.reason == "deleted_article":
            current = corpus[target.law]
            if evidence := self.effective_articles.get((target.law, current.revision, target.article)):
                revision, note = evidence
                if "".join(current.effective_note.split()) == note:
                    effective = replace(target, version=revision)
                    if target_status(effective, self.snapshots)[0] == "exists":
                        return replace(reference, target=effective, status="exists", reason="effective_edition_verified")
        if reference.reason != "version_dependent":
            return reference
        source = reference.source
        key = (source.law, law.revision, source.article, source.paragraph, reference.text)
        target = self.citations.get(key)
        if target is None:
            return reference
        status, reason = target_status(target, self.snapshots)
        return replace(reference, target=target, status=status, reason=reason or "historical_verified")
