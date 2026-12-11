"""Build a version-aware review queue from generated per-law reports."""
from collections import Counter
import csv
import json
from pathlib import Path
import re


def review_category(report: dict, reference: dict) -> str:
    reason = reference["reason"].partition(":")[0]
    if reason in {"version_dependent", "dated_version_not_loaded", "historical_date_ambiguous",
                  "former_law_title", "historical_address_varies",
                  "historical_address_unavailable", "historical_range_varies"}:
        return "historical_version"
    if reason in {"unknown_law", "law_not_loaded", "unbound_alias", "missing_law_antecedent"}:
        return "law_scope_or_title"
    if report["abandon_note"]:
        return "repealed_source_version"
    if reason in {"attachment_reference", "notice_reference", "table_not_loaded", "missing_table_item"}:
        return "external_document"
    if reason == "deleted_article":
        return "target_marked_deleted"
    if reason in {"missing_relative_context", "unsupported_range"}:
        return "relative_or_range"
    if reason in {"subitem", "missing_subitem", "missing_subitem_part", "missing_item", "missing_paragraph"}:
        return "subdivision_or_scope"
    if reason == "missing_article" and re.search(r"第[^條]{1,23}條", reference["text"]):
        return "explicit_article_candidate"
    return "context_needed"


def _totals(rows: list[dict]) -> dict[str, int]:
    totals: Counter = Counter()
    for row in rows:
        totals.update(row["counts"])
    return dict(sorted(totals.items()))


def _cell(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def _version_evidence(version: dict) -> str:
    target = version["target"]
    locator = "/".join(str(target[k]) for k in ("article", "paragraph", "item", "subitem", "part")
                       if target[k] is not None)
    return f"{target['version']} {locator} {version['status']} {version['url']}"


def audit(directory: Path, baseline: Path | None = None,
          findings_path: Path | None = None) -> dict:
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    notes = {}
    if findings_path:
        for row in json.loads(findings_path.read_text(encoding="utf-8")):
            key = (row["source_law"], row["source_article"], row["target_law"], row["target_article"])
            notes[key] = row
    matched_notes = set()
    reviewed_rows = 0
    confirmed_issues = 0
    categories: Counter = Counter()
    reasons: Counter = Counter()
    historical_verified = 0
    with (directory / "review.csv").open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.writer(stream)
        writer.writerow(["分類", "判定", "原因", "來源法規", "來源版本", "來源條",
                         "來源項", "來源款", "來源目", "引用片段", "上下文", "來源網址", "目標網址", "個案複核",
                         "歷史版本證據"])
        for row in manifest:
            report = json.loads((directory / f"{row['code']}.json").read_text(encoding="utf-8"))
            for reference in report["references"]:
                if reference["status"] == "exists":
                    historical_verified += reference["reason"] in {
                        "historical_verified", "historical_deletion_verified", "effective_edition_verified",
                    }
                    continue
                source = reference["source"]
                target = reference["target"] or {}
                key = (source["law"], source["article"], target.get("law"), target.get("article"))
                finding = notes.get(key, {})
                note = ""
                if (finding and finding.get("source_revision", report["revision"]) == report["revision"]
                        and finding.get("source_paragraph", source["paragraph"]) == source["paragraph"]
                        and finding.get("citation", reference["text"]) == reference["text"]
                        and finding.get("reason", reference["reason"]) == reference["reason"]):
                    matched_notes.add(key)
                    if finding.get("confirmed_issue"):
                        confirmed_issues += 1
                        continue
                    note = finding["note"]
                    reviewed_rows += 1
                category = review_category(report, reference)
                reasons[reference["reason"].partition(":")[0]] += 1
                categories[category] += 1
                fields = (category, reference["status"], reference["reason"], report["title"],
                          report["revision"], source["article"], source["paragraph"], source["item"], source.get("subitem"),
                          reference["text"], reference.get("context", ""), reference["source_url"],
                          reference["target_url"], note,
                          "\n".join(map(_version_evidence, reference.get("versions", []))))
                writer.writerow(map(_cell, fields))
    summary = {
        "totals": _totals(manifest), "remaining": sum(categories.values()),
        "historical_verified": historical_verified,
        "confirmed_issues": confirmed_issues,
        "manual_review_notes": len(matched_notes), "rows_with_manual_notes": reviewed_rows,
        "review_categories": dict(categories.most_common()),
        "reasons": dict(reasons.most_common()),
    }
    if baseline is not None:
        before = _totals(json.loads(baseline.read_text(encoding="utf-8")))
        summary["baseline"] = before
        summary["changes"] = {key: summary["totals"].get(key, 0) - before.get(key, 0)
                              for key in sorted(summary["totals"].keys() | before.keys())}
    return summary
