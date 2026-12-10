"""Read historical MOJ pages and apply explicitly sourced version links."""
from dataclasses import replace
from hashlib import sha256
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from urllib.parse import parse_qs, urlsplit

from .bulk import ARTICLE_LABEL, _paragraphs
from .references import Reference, Target, target_status
from .source import CODE, DELETED, Law


class HistoricalPage(HTMLParser):
    def __init__(self, code: str):
        super().__init__()
        self.code = code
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
                self.articles[self.article] = paragraphs
            self.article = ""


def _read_snapshot(path: Path, code: str, revision: str, url: str) -> Law:
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or parsed.netloc != "law.moj.gov.tw"
            or parsed.path != "/LawClass/LawOldVer.aspx"
            or parse_qs(parsed.query).get("pcode") != [code] or not CODE.fullmatch(code)):
        raise ValueError(f"歷史版本網址不符：{url}")
    data = path.read_bytes()
    page = HistoricalPage(code)
    page.feed(data.decode("utf-8-sig"))
    page.close()
    if not page.valid_law or not page.title or not page.articles or page.revision != revision:
        raise ValueError(f"{path} 的歷史版本或法規代碼不符")
    return Law(code, page.title, page.revision, "", page.articles, page.deleted,
               sha256(data).hexdigest(), url)


class History:
    """A reviewed citation gets an old-version target only for its recorded source revision."""

    def __init__(self, path: Path | None):
        self.snapshots = {}
        self.citations = {}
        if path is None:
            return
        for entry in json.loads(path.read_text(encoding="utf-8")):
            code, revision = entry["historical_law"], entry["historical_revision"]
            key = f"{code}@{revision}"
            self.snapshots[key] = _read_snapshot(path.parent / entry["snapshot"], code, revision, entry["url"])
            for text, (article, paragraph) in entry["targets"].items():
                target = Target(code, article, paragraph, version=revision)
                citation = (entry["source_law"], entry["source_revision"], entry["source_article"],
                            entry["source_paragraph"], text)
                if citation in self.citations:
                    raise ValueError(f"歷史引用對應重複：{citation}")
                self.citations[citation] = target

    def apply(self, law: Law, reference: Reference) -> Reference:
        if reference.reason != "version_dependent":
            return reference
        source = reference.source
        key = (source.law, law.revision, source.article, source.paragraph, reference.text)
        target = self.citations.get(key)
        if target is None:
            return reference
        status, reason = target_status(target, self.snapshots)
        return replace(reference, target=target, status=status, reason=reason or "historical_verified")
