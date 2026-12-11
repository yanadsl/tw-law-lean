"""Recover official article divisions without changing the bulk snapshot's wording."""

from hashlib import sha256
import json
from pathlib import Path
import re

from .source import ArticleTable, Law, Paragraph, article_url, read_law
from .references import article_order


def _without_space(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _text(paragraphs: list[Paragraph]) -> str:
    return _without_space("".join(
        paragraph.text + "".join(paragraph.items.values()) for paragraph in paragraphs
    ))


def _grid_cells(table: str) -> tuple[str, ...]:
    cells = []
    block = []
    for line in table.splitlines():
        if re.fullmatch(r"[┌┬┐├┼┤└┴┘─]+", line):
            if block:
                cells.extend("".join(part.strip() for part in column) for column in zip(*block, strict=True))
                block.clear()
        elif line.startswith("│") and line.endswith("│"):
            block.append(line[1:-1].split("│"))
        else:
            raise ValueError("表格的列界線無法核對")
    if block or not cells:
        raise ValueError("表格的儲存格無法核對")
    return tuple(cell for cell in cells if cell)


def apply_structure(corpus: dict[str, Law], manifest: Path) -> None:
    """Use a named MOJ HTML snapshot only for articles with identical text and revision."""
    for entry in json.loads(manifest.read_text(encoding="utf-8")):
        code = entry["law"]
        if code not in corpus:
            raise ValueError(f"切分來源未收錄法規：{code}")
        bulk = corpus[code]
        page = read_law(manifest.parent / entry["snapshot"], code,
                        legacy_layout=entry.get("legacy_layout", False))
        date = re.fullmatch(r"民國\s*(\d+)\s*年\s*(\d+)\s*月\s*(\d+)\s*日", page.revision)
        if not date or page.title != bulk.title:
            raise ValueError(f"{code} 切分來源的名稱或日期無法核對")
        y, m, d = map(int, date.groups())
        if bulk.revision != f"{y + 1911:04}{m:02}{d:02}":
            raise ValueError(f"{code} 切分來源與整批資料版本不同")
        for article in sorted(entry.get("articles", []), key=article_order):
            raw = bulk.articles.get(article)
            parsed = page.articles.get(article)
            if not raw or not parsed or _text(raw) != _text(parsed):
                raise ValueError(f"{code} 第 {article} 條切分來源與整批資料文字不同")
            if article in bulk.structure_sources:
                raise ValueError(f"{code} 第 {article} 條有重複切分來源")
            bulk.articles[article] = parsed
            bulk.structure_sources[article] = {
                "url": article_url(code, article), "snapshot_sha256": page.digest,
            }
        for article in entry.get("inline_tables", []):
            raw, parsed = bulk.articles.get(article), page.articles.get(article)
            grids = page.inline_tables.get(article, ())
            segments = page.inline_segments.get(article, ())
            ordered_text = "".join(text for _, text in segments)
            ordered_lines = "".join(text for kind, text in segments if kind.startswith("line-"))
            if (not raw or not parsed or len(grids) != 1
                    or sum(kind == "table" for kind, _ in segments) != 1
                    or article in bulk.structure_sources
                    or _text(raw) != _without_space(ordered_text)
                    or _text(parsed) != _without_space(ordered_lines)):
                raise ValueError(f"{code} 第 {article} 條內嵌表格與整批資料文字不同")
            bulk.source_cells[article] = _grid_cells(grids[0])
            bulk.articles[article] = parsed
            bulk.structure_sources[article] = {
                "url": article_url(code, article), "snapshot_sha256": page.digest,
            }
        for article, table in entry.get("tables", {}).items():
            raw, parsed = bulk.articles.get(article), page.articles.get(article)
            pdf = (manifest.parent / table["snapshot"]).read_bytes()
            rows = tuple(table["items"])
            if (not raw or not parsed or _text(raw) != _text(parsed) or article in bulk.tables
                    or page.complete_article_urls.get(article) != table["url"] or not pdf.startswith(b"%PDF-")
                    or not rows or any(type(item) is not int or item < 1 for item in rows)
                    or tuple(sorted(set(rows))) != rows or sha256(pdf).hexdigest() != table["sha256"]):
                raise ValueError(f"{code} 第 {article} 條表格證據無法核對")
            bulk.tables[article] = ArticleTable(rows, table["url"], table["sha256"])
