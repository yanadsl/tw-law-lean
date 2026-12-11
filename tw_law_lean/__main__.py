"""Command-line entry point."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
import json
from pathlib import Path
import subprocess
import sys

from .bulk import FEEDS, download_bulk, read_corpus
from .history import History
from .lean import render_batch
from .lint import check_amendments
from .references import Checker, target_status, target_url
from .review import audit
from .source import CODE, download_law, read_law
from .structure import apply_structure


PILOT = ("J0080037", "A0000001", "A0000002", "B0000001", "C0000001",
         "B0010001", "C0010001", "A0030055", "I0050021", "J0080001")


def json_file(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _valid_alias(value: object) -> bool:
    if isinstance(value, str):
        return CODE.fullmatch(value) is not None
    return isinstance(value, dict) and bool(value) and all(
        CODE.fullmatch(source) and isinstance(target, str) and CODE.fullmatch(target)
        for source, target in value.items()
    )


def _reference_row(law, ref, proof_corpus):
    row = asdict(ref) | {"source_url": target_url(ref.source),
                         "target_url": target_url(ref.target, proof_corpus) if ref.target else None}
    row.pop("versions")
    if ref.source_cell is None:
        row.pop("source_cell")
    if ref.versions:
        row["versions"] = [{"target": asdict(target), "url": target_url(target, proof_corpus),
                            "status": target_status(target, proof_corpus)[0]} for target in ref.versions]
    if ref.status != "exists":
        p = law.articles[ref.source.article][ref.source.paragraph - 1]
        if ref.source_cell is not None:
            passage = law.source_cells[ref.source.article][ref.source_cell - 1]
        else:
            passage = p.text if ref.source.item is None else p.items[ref.source.item]
        row["context"] = passage[max(0, ref.start - 90):ref.end + 90]
    return row


def _report(law, references, proof_corpus):
    counts = Counter(ref.status for ref in references)
    return {
        "code": law.code,
        "title": law.title,
        "revision": law.revision,
        "effective_note": law.effective_note,
        "dataset_date": law.dataset_date,
        "abandon_note": law.abandon_note,
        "source_url": law.source_url,
        "source_sha256": law.digest,
        **({"structure_sources": law.structure_sources} if law.structure_sources else {}),
        "articles": len(law.articles),
        "deleted_articles": len(law.deleted),
        "counts": {status: counts[status] for status in ("exists", "missing", "unresolved")},
        "references": [_reference_row(law, ref, proof_corpus) for ref in references],
    }


def source_codes(args, parser):
    if args.pilot:
        return PILOT
    if args.codes:
        return tuple(dict.fromkeys(args.codes))
    return ()


def verify(directory: Path, executable: str, jobs: int) -> int:
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    filenames = sorted({row["lean_file"] for row in manifest})
    if not filenames or any(Path(name).name != name or not name.endswith(".lean") for name in filenames):
        raise ValueError("manifest.json 缺少有效的 Lean 檔名")

    def compile_file(name):
        path = directory / name
        return name, subprocess.run([executable, str(path)], check=False, text=True,
                                    capture_output=True)

    failures = 0
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for name, result in pool.map(compile_file, filenames):
            failures += bool(result.returncode)
            print(f"{'失敗' if result.returncode else '通過'} {name}", flush=True)
            if result.stdout:
                print(result.stdout, end="")
            if result.stderr:
                print(result.stderr, end="", file=sys.stderr)
    print(f"Lean 驗證 {len(filenames) - failures}/{len(filenames)} 通過")
    return int(failures > 0)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python3 -m tw_law_lean",
                                     description="檢查臺灣法規的條、項、款引用")
    subcommands = parser.add_subparsers(dest="command", required=True)
    fetch = subcommands.add_parser("fetch", help="下載法務部的所有條文頁面")
    generate = subcommands.add_parser("generate", help="產生 Lean 檔與引用報告")
    for command in (fetch, generate):
        command.add_argument("codes", nargs="*", metavar="PCODE", help="法規代碼")
        command.add_argument("--pilot", action="store_true", help="使用內建的試跑法規清單")
        command.add_argument("--data", type=Path, default=Path("data"), help="HTML 快照目錄")
    fetch.add_argument("--bulk", choices=("law", "order", "all"), help="下載中文法規整批資料")
    generate.add_argument("--bulk", type=Path, action="append", default=[],
                          help="載入官方 JSON 或 ZIP，可重複指定")
    generate.add_argument("--out", type=Path, default=Path("build"), help="輸出目錄")
    generate.add_argument("--aliases", type=Path, help="法規別名到 pcode 的 JSON 對應表")
    generate.add_argument("--history", type=Path, help="已核對的歷史引用與快照對應表")
    generate.add_argument("--structure", type=Path, help="同版本同文字的官方條項切分來源")
    generate.add_argument("--batch-size", type=int, default=1, metavar="N",
                          help="每一份 Lean 檔包含的法規數")
    generate.add_argument("--allow-missing", action="store_true", help="有缺漏時仍回傳成功")
    lint = subcommands.add_parser("lint", help="用法規快照檢查對照表轉錄的修正指示")
    lint.add_argument("--code", required=True, help="法規代碼")
    lint.add_argument("--base", required=True, type=Path, help="修正前的法務部 HTML 快照")
    lint.add_argument("--bill", required=True, type=Path, help="修正指示 JSON")
    lint.add_argument("--report", type=Path, help="輸出 JSON 報告路徑")
    verify_command = subcommands.add_parser("verify", help="編譯清單中的 Lean 證明")
    verify_command.add_argument("--out", type=Path, default=Path("build"), help="產物目錄")
    verify_command.add_argument("--lean", default="lean", help="Lean 執行檔")
    verify_command.add_argument("--jobs", type=int, default=2, help="並行編譯數")
    audit_command = subcommands.add_parser("audit", help="將缺漏和未解析引用匯出為可複核的清單")
    audit_command.add_argument("--out", type=Path, default=Path("build"), help="已有報告的目錄")
    audit_command.add_argument("--baseline", type=Path, help="前次結果的 manifest.json")
    audit_command.add_argument("--findings", type=Path, help="逐案複核紀錄 JSON")
    args = parser.parse_args(argv)
    if args.command == "audit":
        try:
            summary = audit(args.out, args.baseline, args.findings)
            json_file(args.out / "review-summary.json", summary)
            print(f"已匯出 {summary['remaining']} 筆至 {args.out / 'review.csv'}")
            return 0
        except (OSError, ValueError) as exc:
            print(f"錯誤：{exc}", file=sys.stderr)
            return 2
    if args.command == "verify":
        try:
            if args.jobs < 1:
                raise ValueError("--jobs 需為正整數")
            return verify(args.out, args.lean, args.jobs)
        except (OSError, ValueError) as exc:
            print(f"錯誤：{exc}", file=sys.stderr)
            return 2
    if args.command == "lint":
        try:
            law = read_law(args.base, args.code)
            operations = json.loads(args.bill.read_text(encoding="utf-8"))
            report = check_amendments(law, operations)
            if args.report:
                json_file(args.report, report)
            else:
                print(json.dumps(report, ensure_ascii=False, indent=2))
            return int(report["counts"]["failed"] > 0)
        except (OSError, ValueError) as exc:
            print(f"錯誤：{exc}", file=sys.stderr)
            return 2
    if args.pilot and args.codes:
        parser.error("--pilot 和法規代碼請擇一使用")
    codes = source_codes(args, parser)
    try:
        if args.command == "fetch":
            if not codes and not args.bulk:
                parser.error("fetch 需要法規代碼、--pilot 或 --bulk")
            if args.bulk:
                feeds = FEEDS if args.bulk == "all" else (args.bulk,)
                for feed in feeds:
                    print(download_bulk(args.data, feed), flush=True)
            for code in codes:
                print(download_law(args.data, code), flush=True)
            return 0
        paths = {file.stem: file for file in args.data.glob("*.html") if CODE.fullmatch(file.stem)}
        corpus = {}
        for archive in args.bulk:
            additional = read_corpus(archive)
            if overlap := corpus.keys() & additional.keys():
                raise ValueError(f"整批檔案有重複法規代碼：{min(overlap)}")
            corpus.update(additional)
        corpus.update({code: read_law(path, code) for code, path in paths.items()})
        codes = codes or tuple(sorted(corpus))
        if not codes:
            parser.error(f"{args.data} 沒有可用快照，請執行 fetch 或指定 --bulk")
        for code in codes:
            if code not in corpus:
                raise ValueError(f"資料中缺少法規 {code}")
        aliases = None
        if args.aliases:
            aliases = json.loads(args.aliases.read_text(encoding="utf-8"))
            if not isinstance(aliases, dict) or any(
                not name.strip() or not _valid_alias(value) for name, value in aliases.items()
            ):
                raise ValueError("別名 JSON 應將非空白名稱對應到目標 pcode 或來源 pcode 至目標 pcode 的對應表")
        if args.batch_size < 1:
            raise ValueError("--batch-size 需為正整數")
        if args.structure:
            apply_structure(corpus, args.structure)
        history = History(args.history)
        checker = Checker(corpus, aliases, history.named_versions, history.snapshots,
                          history.reading_dates, history.pre_promulgation, history.source_editions)
        proof_corpus = corpus | history.snapshots
        manifest = []
        for index in range(0, len(codes), args.batch_size):
            batch = codes[index:index + args.batch_size]
            lean_file = f"{batch[0]}.lean" if len(batch) == 1 else f"{batch[0]}_{batch[-1]}.lean"
            results = []
            for code in batch:
                law = corpus[code]
                references = [history.apply(law, ref, corpus) for ref in checker.scan(law)]
                results.append((law, references))
                report = _report(law, references, proof_corpus)
                json_file(args.out / f"{code}.json", report)
                row = {key: value for key, value in report.items() if key != "references"}
                manifest.append(row | {"lean_file": lean_file})
                counts = report["counts"]
                print(f"{code} {law.title} | {len(law.articles)} 條 | "
                      f"{counts['exists']} 存在、{counts['missing']} 缺漏、{counts['unresolved']} 未解析")
            (args.out / lean_file).write_text(render_batch(proof_corpus, results), encoding="utf-8")
        json_file(args.out / "manifest.json", manifest)
        return int(not args.allow_missing and any(row["counts"]["missing"] for row in manifest))
    except (OSError, ValueError) as exc:
        print(f"錯誤：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
