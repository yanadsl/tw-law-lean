"""Render a standalone Lean proof for one or more laws."""
from collections.abc import Sequence
import json

from .references import Reference, Target
from .source import Law, subitem_parts

HEADER = """import Std

-- Table rows: law/article, then one comma-separated list of items and item/subitem keys per paragraph.
-- Check rows: law/article, paragraph or "-", item or item/subitem or "-", expected Bool.
abbrev Corpus := Std.HashMap String (Array (List String))

def readCorpus (rows : String) : Option Corpus :=
  if rows.isEmpty then some ∅ else
  (rows.splitOn "\\n").foldlM (init := (∅ : Corpus)) fun corpus row =>
    match row.splitOn "\\t" with
    | key :: paragraphs =>
      if key.isEmpty || paragraphs.isEmpty || corpus.contains key then none
      else some (corpus.insert key ((paragraphs.map (·.splitOn ",")).toArray))
    | [] => none

def existsIn (corpus : Corpus) (key p i : String) : Option Bool := do
  let paragraph ← if p == "-" then some none else p.toNat?.map some
  match corpus.get? key with
  | none => return false
  | some paragraphs =>
    match paragraph with
    | none =>
      return i == "-" || paragraphs.any (·.contains i)
    | some 0 => return false
    | some (n + 1) =>
      match paragraphs[n]? with
      | none => return false
      | some items => return i == "-" || items.contains i

def verified (table rows : String) (size : Nat) : Bool :=
  match readCorpus table with
  | none => false
  | some corpus =>
    let parsed := rows.splitOn "\\n"
    parsed.length == size && parsed.all fun row =>
      match row.splitOn "\\t" with
      | [key, p, i, "true"] => existsIn corpus key p i == some true
      | [key, p, i, "false"] => existsIn corpus key p i == some false
      | _ => false
"""


def _row(target: Target, exists: bool) -> str:
    paragraph = "-" if target.paragraph is None else str(target.paragraph)
    item = "-" if target.item is None else str(target.item)
    if target.subitem is not None:
        item += f"/{target.subitem}"
    if target.part is not None:
        item += f"/{target.part}"
    key = f"{target.snapshot_key}/{target.article}"
    if target.table:
        key += "#table"
    if target.amendment_deletion:
        key += "#deletion"
    return f"{key}\t{paragraph}\t{item}\t{str(exists).lower()}"


def _strings(name: str, rows: list[str]) -> list[str]:
    # Keep each literal small enough for Lean and retain row boundaries.
    if not rows:
        return [f'def {name} : String := ""', ""]
    chunks = [json.dumps("\n".join(rows[i:i + 500]), ensure_ascii=False)
              for i in range(0, len(rows), 500)]
    return [f"def {name} : String := String.intercalate \"\\n\" [",
            ",\n".join(chunks), "]", ""]


def render_batch(corpus: dict[str, Law], results: Sequence[tuple[Law, Sequence[Reference]]]) -> str:
    lines = [HEADER]
    checks = []
    used = set()
    uses_parts = set()
    used_tables = set()
    for law, references in results:
        lines.extend([f"-- {law.code} {law.title} {law.revision}", f"-- {law.source_url}",
                      f"-- Source SHA-256: {law.digest}"])
        for article, source in law.structure_sources.items():
            lines.append(f"-- Article {article} structure SHA-256: {source['snapshot_sha256']}")
        for reference in references:
            if reference.target is None:
                continue
            for target in reference.versions or (reference.target,):
                used.add(target.snapshot_key)
                if target.part is not None:
                    uses_parts.add(target.snapshot_key)
                if target.table:
                    used_tables.add((target.snapshot_key, target.article))
                checks.append(_row(target, reference.status == "exists"))
    lines.append("")
    if not checks:
        lines.append("-- No resolved references in these snapshots.")
        return "\n".join(lines) + "\n"
    table = []
    for code in sorted(used):
        law = corpus[code]
        if "@" in code:
            lines.extend([f"-- Historical target {code}: {law.source_url}",
                          f"-- Historical source SHA-256: {law.digest}"])
        for article in sorted(law.amendment_deletions & law.deleted):
            table.append(f"{code}/{article}#deletion\t")
        for article, paragraphs in law.articles.items():
            items = []
            for paragraph in paragraphs:
                keys = [*map(str, paragraph.items)]
                keys.extend(f"{item}/{subitem}" for item in sorted(paragraph.subitems)
                            for subitem in sorted(paragraph.subitems[item]))
                if code in uses_parts:
                    for item in sorted(paragraph.subitems):
                        parts = subitem_parts(paragraph.items[item])
                        keys.extend(f"{item}/{subitem}/{part}" for subitem in sorted(parts)
                                    for part in sorted(parts[subitem]))
                items.append("\t" + ",".join(keys))
            table.append(f"{code}/{article}" + "".join(items))
            if (code, article) in used_tables:
                evidence = law.tables[article]
                lines.extend([f"-- Article {article} table: {evidence.url}",
                              f"-- Table source SHA-256: {evidence.digest}"])
                table.append(f"{code}/{article}#table\t" + ",".join(map(str, evidence.items)))
    lines.extend(_strings("articleTable", table))
    lines.extend(_strings("referenceChecks", checks))
    lines.extend([f"theorem references_verified : verified articleTable referenceChecks {len(checks)} = true := by",
                  "  native_decide", ""])
    return "\n".join(lines)
