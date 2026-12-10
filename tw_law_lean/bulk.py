"""Read the official Chinese law and order bulk downloads."""
from hashlib import sha256
import json
from pathlib import Path
import re
from shutil import copyfileobj
from tempfile import NamedTemporaryFile
from unicodedata import east_asian_width
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen
from zipfile import BadZipFile, ZipFile

from .source import ARTICLE_ID, CODE, DELETED, ITEM, SUBITEM, SUBITEM_PART, Law, Paragraph, number

FEEDS = {
    "law": ("ChLaw", "https://law.moj.gov.tw/api/Ch/Law/JSON"),
    "order": ("ChOrder", "https://law.moj.gov.tw/api/Ch/Order/JSON"),
}
ARTICLE_LABEL = re.compile(r"第\s*([1-9][0-9]*(?:-[1-9][0-9]*)?)\s*條")
NOTE = re.compile(r"^\s*[（(](?:編註|註)[：:]")
FORMER_TITLE = re.compile(r"原名稱[：:]\s*([^；;）)]+)[；;]\s*新名稱")
CHAPTER_HEADING = re.compile(r"^\s*第\s*[零〇一二三四五六七八九十百0-9]+\s*章(?:之[零〇一二三四五六七八九十百0-9]+)?\s+(?P<title>.+?)\s*$")
NESTED = re.compile(r"^\s*(?:[（(][^）)]{1,8}[）)]|[0-9０-９]+\s*[、.．])")


def _payload(path: Path) -> dict:
    try:
        if path.suffix.lower() == ".zip":
            with ZipFile(path) as archive:
                members = [name for name in archive.namelist() if name.lower().endswith(".json")]
                if len(members) != 1:
                    raise ValueError(f"{path} 應包含一份法規 JSON")
                with archive.open(members[0]) as stream:
                    payload = json.load(stream)
        else:
            payload = json.loads(path.read_bytes())
    except BadZipFile as exc:
        raise ValueError(f"{path} 不是有效的法規 ZIP") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("Laws"), list):
        raise ValueError(f"{path} 缺少 Laws 法規清單")
    return payload


def _wrapped(previous: str, line: str) -> bool:
    if not 32 <= len(previous) <= 77 or previous.endswith(("。", "！", "？", "：", "；")):
        return False
    if NOTE.match(line) or NESTED.match(line) or ITEM.match(line):
        return False
    width = sum(2 if east_asian_width(char) in {"F", "W"} else 1 for char in previous)
    return width in {64, 76, 77, 78, 79, 80}


def _paragraphs(text: str, numbered_entry: bool = False, *, fixed_width: bool = True) -> list[Paragraph]:
    paragraphs: list[Paragraph] = []
    item = None
    previous = ""
    for raw in text.splitlines():
        line = raw.strip()
        wrapped = fixed_width and _wrapped(previous, raw)
        previous = raw
        if not line:
            continue
        marker = ITEM.match(line)
        if item is not None and ((raw[0].isspace() and NESTED.match(raw))
                                 or (paragraphs[-1].subitems.get(item) and SUBITEM_PART.match(raw))):
            marker = None
        if marker and not (numbered_entry and not paragraphs):
            candidate = number(marker[1])
            if not paragraphs:
                paragraphs.append(Paragraph("", {}))
            paragraph = paragraphs[-1]
            if candidate not in paragraph.items:
                item = candidate
                paragraph.items[item] = line
                continue
        if paragraphs and (wrapped or raw[0].isspace() or NESTED.match(raw) or NOTE.match(raw)):
            paragraph = paragraphs[-1]
            joiner = "" if (wrapped or raw[0].isspace()) and not NESTED.match(raw) else "\n"
            if item is None:
                paragraph.text += joiner + line
            else:
                if marker := SUBITEM.match(line):
                    paragraph.subitems.setdefault(item, set()).add(number(marker[1]))
                paragraph.items[item] += joiner + line
        else:
            paragraphs.append(Paragraph(line, {}))
            item = None
    return paragraphs


def read_corpus(path: Path) -> dict[str, Law]:
    payload = _payload(path)
    corpus = {}
    for entry in payload["Laws"]:
        url = entry["LawURL"]
        codes = parse_qs(urlsplit(url).query).get("pcode", [])
        if len(codes) != 1 or not CODE.fullmatch(codes[0]):
            raise ValueError(f"{path} 的法規網址無有效代碼：{url}")
        code = codes[0]
        if code in corpus:
            raise ValueError(f"{path} 有重複的法規代碼：{code}")
        articles = {}
        deleted = set()
        chapters = []
        for article in entry["LawArticles"]:
            if article["ArticleType"] != "A":
                if article["ArticleType"] == "C" and (chapter := CHAPTER_HEADING.fullmatch(article["ArticleContent"])):
                    chapters.append(chapter["title"])
                continue
            label = article["ArticleNo"].strip()
            if standard := ARTICLE_LABEL.fullmatch(label):
                key = standard[1]
            elif ARTICLE_ID.fullmatch(label):
                key = label
            else:
                raise ValueError(f"{code} 有無法辨識的條號：{label}")
            if key in articles or key in deleted:
                raise ValueError(f"{code} 有重複條號 {key}")
            text = article["ArticleContent"]
            if DELETED.fullmatch(text):
                deleted.add(key)
            elif paragraphs := _paragraphs(text, numbered_entry=standard is None):
                articles[key] = paragraphs
        canon = json.dumps(entry, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        digest = sha256(canon.encode("utf-8")).hexdigest()
        former = tuple(dict.fromkeys(re.sub(r"\s+", "", match[1])
                                    for match in FORMER_TITLE.finditer(entry.get("LawHistories", ""))))
        corpus[code] = Law(code, entry["LawName"], entry["LawModifiedDate"],
                           entry["LawEffectiveNote"], articles, deleted, digest, url,
                           payload.get("UpdateDate", ""), entry.get("LawAbandonNote", ""), former,
                           tuple(dict.fromkeys(chapters)))
    return corpus


def download_bulk(directory: Path, feed: str) -> Path:
    stem, url = FEEDS[feed]
    directory.mkdir(parents=True, exist_ok=True)
    output = directory / f"{stem}.zip"
    request = Request(url, headers={"User-Agent": "tw-law-lean/0.1 (statute reference checker)"})
    with NamedTemporaryFile(dir=directory, suffix=".zip", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            with urlopen(request, timeout=120) as response:
                copyfileobj(response, stream)
            stream.close()
            _payload(temporary)
            temporary.replace(output)
        finally:
            temporary.unlink(missing_ok=True)
    return output
