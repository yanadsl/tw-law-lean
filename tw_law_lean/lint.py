"""Check amendment instructions transcribed from a bill comparison table."""
from collections import Counter
import re

from .source import ARTICLE_ID, Law, article_url


def _text(law: Law, article: str, paragraph: int | None, item: int | None) -> str | None:
    paragraphs = law.articles.get(article)
    if paragraphs is None:
        return None
    if paragraph is None:
        return "\n".join("\n".join([p.text, *p.items.values()]) for p in paragraphs)
    if not 1 <= paragraph <= len(paragraphs):
        return None
    selected = paragraphs[paragraph - 1]
    return selected.items.get(item) if item is not None else "\n".join(
        [selected.text, *selected.items.values()]
    )


def _normalize(text: str) -> str:
    return re.sub(r"\s+", "", text)


def check_amendments(law: Law, operations: list[dict]) -> dict:
    if not isinstance(operations, list) or not operations:
        raise ValueError("修正指示應為非空白 JSON 陣列")
    rows = []
    seen = set()
    for index, row in enumerate(operations, 1):
        if not isinstance(row, dict):
            raise ValueError(f"第 {index} 筆修正指示應為 JSON 物件")
        article = row.get("article")
        paragraph = row.get("paragraph")
        item = row.get("item")
        operation = row.get("operation")
        old = row.get("old")
        new = row.get("new")
        if not isinstance(article, str) or not ARTICLE_ID.fullmatch(article):
            raise ValueError(f"第 {index} 筆修正指示的條號有誤")
        if any(v is not None and (type(v) is not int or v < 1) for v in (paragraph, item)):
            raise ValueError(f"第 {index} 筆修正指示的項或款需為正整數")
        if item is not None and paragraph is None:
            raise ValueError(f"第 {index} 筆修正指示的款需要指定項")
        if operation not in ("增訂", "修正", "刪除"):
            raise ValueError(f"第 {index} 筆修正指示的操作應為增訂、修正或刪除")
        if any(v is not None and (not isinstance(v, str) or not v.strip()) for v in (old, new)):
            raise ValueError(f"第 {index} 筆修正指示的 old、new 須為非空白字串")
        if operation in {"增訂", "修正"} and new is None:
            raise ValueError(f"第 {index} 筆修正指示缺少新條文")
        if (operation == "增訂" and old is not None) or (operation == "刪除" and new is not None):
            raise ValueError(f"第 {index} 筆修正指示的新舊文字欄位與操作不符")

        actual = _text(law, article, paragraph, item)
        reason = ""
        key = (article, paragraph, item)
        if key in seen:
            reason = "duplicate_target"
        elif operation == "增訂":
            if actual is not None or (paragraph is None and article in law.deleted):
                reason = "target_already_numbered"
            elif paragraph is not None and _text(law, article, paragraph if item else None, None) is None:
                reason = "parent_missing"
        elif actual is None:
            reason = "target_missing"
        elif old is not None and _normalize(old) not in _normalize(actual):
            reason = "old_text_missing"
        elif operation == "修正" and _normalize(new) == _normalize(actual):
            reason = "no_change"
        seen.add(key)
        rows.append({"row": index, "amendment": row, "passed": not reason, "reason": reason,
                     "base_url": article_url(law.code, article)})
    counts = Counter(row["passed"] for row in rows)
    return {"code": law.code, "title": law.title, "revision": law.revision,
            "source_url": law.source_url, "source_sha256": law.digest,
            "counts": {"passed": counts[True], "failed": counts[False]}, "checks": rows}
