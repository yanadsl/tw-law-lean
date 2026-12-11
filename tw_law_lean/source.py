"""Read snapshots from the Ministry of Justice Laws & Regulations Database."""
from dataclasses import dataclass, field
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from unicodedata import east_asian_width
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen

MOJ = "https://law.moj.gov.tw/LawClass/"
CODE = re.compile(r"[A-Z][0-9]{7}")
ARTICLE_ID = re.compile(r"[1-9][0-9]*(?:-[1-9][0-9]*)?")
NUMBER = "0-9０-９零〇一二三四五六七八九十百千萬壹貳參肆伍陸柒捌玖拾佰仟兩"
ITEM = re.compile(rf"^\s*([{NUMBER}]+)(?:\s*[、．.]|\s+)")
SPACED_ITEM = re.compile(rf"^\s*([{NUMBER}]+(?:[ \t]+[{NUMBER}]+)+)\s*[、．.]")
SUBITEM = re.compile(rf"^\s*[（(]([{NUMBER}]+)[）)]")
SUBITEM_PART = re.compile(r"^\s*([0-9０-９]+)[.．、](?![0-9０-９])")
DELETED = re.compile(r"\s*[（(]\s*(?:刪除|删除)\s*[）)]\s*")
DIGITS = dict(zip("零〇一二三四五六七八九兩", (0, 0, *range(1, 10), 2)))
FORMAL = str.maketrans("壹貳參肆伍陸柒捌玖拾佰仟", "一二三四五六七八九十百千")
UNITS = {"十": 10, "百": 100, "千": 1000}


def number(raw: str) -> int:
    raw = raw.translate(FORMAL)
    if raw.isdecimal():
        return int(raw)
    if all(char in DIGITS for char in raw):
        return int("".join(str(DIGITS[char]) for char in raw))
    if "萬" in raw:
        large, small = raw.split("萬", 1)
        return number(large) * 10000 + (number(small) if small else 0)
    total = 0
    digit = None
    for char in raw:
        if char in UNITS:
            total += (1 if digit in (None, 0) else digit) * UNITS[char]
            digit = None
        else:
            digit = DIGITS[char] if not char.isdecimal() else int(char)
    return total + (digit or 0)


def subitem_parts(text: str) -> dict[int, set[int]]:
    parts: dict[int, set[int]] = {}
    current = None
    for line in text.splitlines():
        if marker := SUBITEM.match(line):
            current = number(marker[1])
        elif current is not None and (marker := SUBITEM_PART.match(line)):
            parts.setdefault(current, set()).add(number(marker[1]))
    return parts


@dataclass
class Paragraph:
    text: str
    items: dict[int, str]
    subitems: dict[int, set[int]] = field(default_factory=dict)


@dataclass(frozen=True)
class ArticleTable:
    items: tuple[int, ...]
    url: str
    digest: str


@dataclass
class Law:
    code: str
    title: str
    revision: str
    effective_note: str
    articles: dict[str, list[Paragraph]]
    deleted: set[str]
    digest: str
    source_url: str = ""
    dataset_date: str = ""
    abandon_note: str = ""
    former_titles: tuple[str, ...] = ()
    chapters: tuple[str, ...] = ()
    structure_sources: dict[str, dict[str, str]] = field(default_factory=dict)
    complete_article_urls: dict[str, str] = field(default_factory=dict)
    tables: dict[str, ArticleTable] = field(default_factory=dict)
    amendment_deletions: frozenset[str] = frozenset()
    inline_tables: dict[str, tuple[str, ...]] = field(default_factory=dict)
    source_cells: dict[str, tuple[str, ...]] = field(default_factory=dict)
    inline_segments: dict[str, tuple[tuple[str, str], ...]] = field(default_factory=dict)


def law_url(code: str) -> str:
    if not CODE.fullmatch(code):
        raise ValueError(f"法規代碼格式錯誤：{code}")
    return MOJ + f"LawAll.aspx?pcode={code}"


def article_url(code: str, article: str) -> str:
    return MOJ + f"LawSingle.aspx?pcode={code}&flno={article}"


class LawPage(HTMLParser):
    """Collect the article lines and metadata using MOJ's HTML markup."""

    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
            "param", "source", "track", "wbr"}

    def __init__(self, code: str, plain_article_labels: bool = False,
                 legacy_layout: bool = False):
        super().__init__()
        self.code = code
        self.plain_article_labels = plain_article_labels
        self.legacy_layout = legacy_layout
        self.title = ""
        self.revision = ""
        self.effective_note = ""
        self.article = ""
        self.lines = []
        self.articles = {}
        self.deleted = set()
        self.complete_article_urls = {}
        self.inline_tables: dict[str, list[str]] = {}
        self.inline_segments: dict[str, list[tuple[str, str]]] = {}
        self.stack: list[tuple[str, str, list[str]]] = []

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag in self.VOID:
            if tag == "br":
                self.handle_data("\n")
            return
        role = ""
        classes = (attrs.get("class") or "").split()
        page_id = attrs.get("id")
        if tag == "a" and page_id == "hlLawName":
            href = (attrs.get("href") or "").replace("&amp;", "&")
            if parse_qs(urlsplit(href).query).get("pcode") != [self.code]:
                raise ValueError(f"網頁與指定的法規代碼不符：{self.code}")
            role = "title"
        elif tag == "tr" and page_id in {"trLNNDate", "trLNODate"}:
            role = "revision"
        elif tag == "tr" and page_id == "VaildState":
            role = "effective_note"
        elif tag == "div" and "col-no" in classes:
            role = "label"
            self.article = ""
        elif tag == "a" and any(frame[1] == "label" for frame in self.stack):
            href = (attrs.get("href") or "").replace("&amp;", "&")
            query = parse_qs(urlsplit(href).query)
            number_text = query.get("flno", [attrs.get("name") or ""])[0]
            if ARTICLE_ID.fullmatch(number_text):
                self.article = number_text
        elif tag == "a" and self.article:
            href = (attrs.get("href") or "").replace("&amp;", "&")
            if re.fullmatch(r"LawGetFile\.ashx\?FileId=[0-9]+&lan=C", href):
                self.complete_article_urls[self.article] = MOJ + href
        elif tag == "div" and "law-article" in classes and self.article:
            role = "article"
            self.lines = []
        elif (self.legacy_layout and tag == "div" and self.article
              and {"col-data", "text-pre"} <= set(classes)):
            role = "legacy-article"
        elif tag == "div" and any(frame[1] == "article" for frame in self.stack):
            role = ("table" if "text-pre" in classes else
                    next((value for value in classes if re.fullmatch(r"line-\d{4}", value)), ""))
        self.stack.append((tag, role, []))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_data(self, text):
        for _, role, buffer in self.stack:
            if role and role != "article" and (role != "label" or self.plain_article_labels):
                buffer.append(text)

    def handle_endtag(self, tag):
        if tag in self.VOID:
            return
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                break
        else:
            return
        frames = self.stack[index:]
        del self.stack[index:]
        for _, role, buffer in reversed(frames):
            value = " ".join("".join(buffer).split())
            if role == "title":
                self.title = value
            elif role == "revision":
                self.revision = value.split("：", 1)[-1].strip()
            elif role == "effective_note":
                self.effective_note = value.split("：", 1)[-1].strip()
            elif role == "label" and self.plain_article_labels and not self.article:
                if match := re.fullmatch(rf"第\s*({ARTICLE_ID.pattern})\s*條", value):
                    self.article = match[1]
            elif role.startswith("line-"):
                self.lines.append((int(role[5:]), value))
                self.inline_segments.setdefault(self.article, []).append((role, value))
            elif role == "table":
                table = "".join(buffer).strip()
                if table.startswith("┌") and table.endswith("┘"):
                    self.inline_tables.setdefault(self.article, []).append(table)
                    self.inline_segments.setdefault(self.article, []).append((role, table))
            elif role == "legacy-article":
                self.lines = _legacy_article_lines("".join(buffer))
                self.finish_article()
            elif role == "article":
                self.finish_article()

    def finish_article(self):
        key = self.article
        self.article = ""
        paragraphs: list[Paragraph] = []
        item = None
        for indent, line in self.lines:
            if not line:
                continue
            if indent == 0:
                paragraphs.append(Paragraph(line, {}))
                item = None
                continue
            mark = SPACED_ITEM.match(line) or ITEM.match(line)
            if item is not None and paragraphs[-1].subitems.get(item) and SUBITEM_PART.match(line):
                mark = None
            if not paragraphs:
                paragraphs.append(Paragraph("" if mark else line, {}))
                if not mark:
                    continue
            paragraph = paragraphs[-1]
            if mark:
                item = number("".join(mark[1].split()))
                if item in paragraph.items:
                    raise ValueError(f"{self.code} 第 {key} 條有重複款號 {item}")
                paragraph.items[item] = line
            elif item is None:
                paragraph.text += "\n" + line
            else:
                if marker := SUBITEM.match(line):
                    paragraph.subitems.setdefault(item, set()).add(number(marker[1]))
                paragraph.items[item] += "\n" + line
        if key in self.deleted or key in self.articles:
            raise ValueError(f"{self.code} 有重複條號 {key}")
        if len(paragraphs) == 1 and not paragraphs[0].items and DELETED.fullmatch(paragraphs[0].text):
            self.deleted.add(key)
        elif paragraphs:
            self.articles[key] = paragraphs
        else:
            raise ValueError(f"{self.code} 第 {key} 條缺少可辨識的條文")


def read_law(path: Path, code: str, *, legacy_layout: bool = False) -> Law:
    url = law_url(code)
    data = path.read_bytes()
    parser = LawPage(code, legacy_layout=legacy_layout)
    parser.feed(data.decode("utf-8-sig"))
    parser.close()
    if not parser.title or not parser.articles:
        raise ValueError(f"{path} 缺少法規名稱或條文")
    return Law(code, parser.title, parser.revision, parser.effective_note,
               parser.articles, parser.deleted, sha256(data).hexdigest(), url,
               complete_article_urls=parser.complete_article_urls,
               inline_tables={key: tuple(tables) for key, tables in parser.inline_tables.items()},
               inline_segments={key: tuple(segments) for key, segments in parser.inline_segments.items()})


def _legacy_article_lines(text: str) -> list[tuple[int, str]]:
    """Recover logical lines from MOJ's fixed-width legacy article cells."""
    logical: list[tuple[int, str]] = []
    previous_raw = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            previous_raw = ""
            continue
        indent = len(raw) - len(raw.lstrip())
        marker = SPACED_ITEM.match(line) or ITEM.match(line)
        nested = SUBITEM.match(line) or SUBITEM_PART.match(line)
        previous = previous_raw.rstrip()
        width = sum(2 if east_asian_width(char) in {"F", "W"} else 1 for char in previous_raw)
        wrapped = (bool(previous_raw) and not previous.endswith(("。", "！", "？", "：", "；"))
                   and not marker and not nested and width in {64, 76, 77, 78, 79, 80})
        continuation = indent > 0 and not marker and not nested or wrapped
        if continuation and logical:
            old_indent, old_line = logical[-1]
            logical[-1] = (old_indent, old_line + line)
        else:
            logical.append((4 if marker or nested else indent, line))
        previous_raw = raw
    return logical


def download_law(directory: Path, code: str) -> Path:
    url = law_url(code)
    request = Request(url, headers={"User-Agent": "tw-law-lean/0.1 (statute reference checker)"})
    with urlopen(request, timeout=60) as response:
        data = response.read()
    directory.mkdir(parents=True, exist_ok=True)
    output = directory / f"{code}.html"
    with NamedTemporaryFile(dir=directory, suffix=".html", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(data)
            stream.close()
            read_law(temporary, code)
            temporary.replace(output)
        finally:
            temporary.unlink(missing_ok=True)
    return output
