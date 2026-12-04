"""Regenerate derived report artifacts for an existing defense_eval run.

This script never calls the model. It rebuilds case_comparison.csv,
review_annotations.csv, metrics.json, test_report.md and oral_results.txt from
the raw run evidence (calls/ and cases/) of a completed defense_eval run, while
leaving run_manifest.json, calls/, cases/ and run.log untouched.
"""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import run_defense_eval as rde  # noqa: E402


DERIVED_FILES = [
    "case_comparison.csv",
    "review_annotations.csv",
    "metrics.json",
    "test_report.md",
    "oral_results.txt",
]


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def now_stamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def archive_pre_finalize(run_dir: Path) -> list[str]:
    target = run_dir / "repair_history" / "pre_finalize"
    target.mkdir(parents=True, exist_ok=True)
    archived = []
    for name in DERIVED_FILES:
        source = run_dir / name
        if not source.exists():
            continue
        destination = target / name
        if destination.exists():
            continue
        shutil.copy2(source, destination)
        archived.append(name)
    return archived


def load_calls(run_dir: Path) -> list[dict[str, Any]]:
    calls = []
    for path in sorted((run_dir / "calls").glob("*.json")):
        record = load_json(path)
        record["_file"] = path.name
        calls.append(record)
    return calls


def recompute_calls(
    calls: list[dict[str, Any]], case_id: str
) -> dict[str, dict[str, int]]:
    a_records = [
        item
        for item in calls
        if item.get("case_id") == case_id and item.get("label") == "A_baseline"
    ]
    b_records = [
        item
        for item in calls
        if item.get("case_id") == case_id
        and str(item.get("label", "")).startswith("B_")
    ]

    def summary(records: list[dict[str, Any]]) -> dict[str, int]:
        return {
            "call_count": len(records),
            "latency_ms": sum(int(item.get("latency_ms") or 0) for item in records),
        }

    return {"A": summary(a_records), "B": summary(b_records)}


def check_markdown_table(report: str) -> dict[str, Any]:
    lines = report.splitlines()
    header_index = next(
        (
            index
            for index, line in enumerate(lines)
            if line.startswith("| 病例 | 科室/标签 |")
        ),
        None,
    )
    if header_index is None:
        return {"found": False, "details": "未找到实际运行表头"}
    header_cells = lines[header_index].count(" | ") + 1
    mismatched = []
    data_rows = 0
    index = header_index + 1
    while index < len(lines) and lines[index].startswith("|"):
        if set(lines[index].replace("|", "").strip()) <= {"-", ":", " "}:
            index += 1
            continue
        data_rows += 1
        cells = lines[index].count(" | ") + 1
        if cells != header_cells:
            mismatched.append(
                {"line": index + 1, "cells": cells, "expected": header_cells}
            )
        index += 1
    return {
        "found": True,
        "header_cells": header_cells,
        "data_rows": data_rows,
        "mismatched": mismatched,
    }


def append_repair_note(report: str, archived: list[str], stamp: str) -> str:
    note = [
        "",
        "## 派生报告修复记录",
        "",
        f"- 本报告及 `case_comparison.csv`、`review_annotations.csv`、`metrics.json` "
        f"由 `scripts/finalize_defense_eval.py` 于 {stamp} 从已保存的 `calls/`、"
        f"`cases/` 原始证据重新整理，未重新调用模型。",
        "- 修复内容：Markdown 表格科室字段转义；比对表表头改为唯一字段；"
        "评阅表关切行改为可定位原文引用；新增审阅来源编号审计。",
        "- 修复前副本保存在 `repair_history/pre_finalize/`"
        + (f"（本次归档：{', '.join(archived)}）" if archived else "（此前已归档）")
        + "。",
        "- `run_manifest.json`、`calls/`、`cases/`、`eval.db` 与 `run.log` 保持原始运行记录不变。",
        "- `cases/<case_id>/case_result.json` 内的 `annotation_rows` 是运行当时的"
        "旧版评阅行，保留作历史；当前评阅以 `review_annotations.csv` 为准。",
    ]
    return report.rstrip() + "\n" + "\n".join(note) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-dir", required=True)
    args = parser.parse_args()

    run_dir = Path(args.run_dir).resolve()
    if not run_dir.is_dir():
        raise SystemExit(f"run dir not found: {run_dir}")

    frozen_payload = load_json(run_dir / "cases_frozen.json")
    frozen_cases = frozen_payload["cases"]
    selection_rule = frozen_payload["rule"]
    case_by_id = {case["case_id"]: case for case in frozen_cases}
    manifest = load_json(run_dir / "run_manifest.json")

    case_results = []
    for case_dir in sorted((run_dir / "cases").iterdir()):
        if not case_dir.is_dir():
            continue
        result_path = case_dir / "case_result.json"
        if result_path.exists():
            case_results.append(load_json(result_path))
    case_results.sort(key=lambda item: item.get("selection_rank") or 0)

    result_ids = {item["case_id"] for item in case_results}
    if result_ids != set(case_by_id):
        raise SystemExit(
            f"case set mismatch: results={sorted(result_ids)} "
            f"frozen={sorted(case_by_id)}"
        )

    calls = load_calls(run_dir)
    mismatches = []
    for result in case_results:
        recomputed = recompute_calls(calls, result["case_id"])
        stored = result.get("calls") or {}
        for side in ("A", "B"):
            if recomputed[side] != stored.get(side):
                mismatches.append(
                    {
                        "case_id": result["case_id"],
                        "side": side,
                        "stored": stored.get(side),
                        "recomputed": recomputed[side],
                    }
                )
        result["calls"] = recomputed

    annotation_counts = {}
    empty_concern_sources = []
    unlocated_facts = []
    for result in case_results:
        frozen_case = case_by_id[result["case_id"]]
        review_path = (
            run_dir / "cases" / rde.safe_name(result["case_id"]) / "B" / "review_initial.json"
        )
        review_payload = load_json(review_path) if review_path.exists() else {}
        allowed_ids = {
            str(message.get("local_id") or "") for message in frozen_case["messages"]
        }
        review_summary = result["B"].setdefault("review_initial", {})
        review_summary["findings"] = review_payload.get("findings") or []
        review_summary["source_reference_audit"] = rde.review_source_audit(
            review_payload, allowed_ids
        )
        if not review_summary.get("finding_count"):
            review_summary["finding_count"] = len(review_summary["findings"])
        a_text = str(result["A"].get("text") or "")
        b_text = str(
            result["B"].get("final_text") or result["B"].get("initial_text") or ""
        )
        concerns = result.get("concerns") or rde.fallback_concerns(frozen_case)
        rows = rde.build_annotation_rows(frozen_case, concerns, a_text, b_text)
        result["annotation_rows"] = rows
        annotation_counts[result["case_id"]] = {
            "concerns": sum(1 for row in rows if row["item_type"] == "patient_concern"),
            "fact_candidates": sum(
                1 for row in rows if row["item_type"] == "patient_fact_candidate"
            ),
        }
        for row in rows:
            if row["item_type"] == "patient_concern" and not row["source_quote"]:
                empty_concern_sources.append(
                    {"case_id": result["case_id"], "item_id": row["item_id"]}
                )
            if (
                row["item_type"] == "patient_fact_candidate"
                and not row["source_quote"]
            ):
                unlocated_facts.append(
                    {
                        "case_id": result["case_id"],
                        "item_id": row["item_id"],
                        "reason_has_note": "需人工定位" in row["candidate_reason"],
                    }
                )

    model_config = manifest.get("model_config") or {}
    archived = archive_pre_finalize(run_dir)
    stamp = now_stamp()
    metrics = rde.write_derived_artifacts(
        out_dir=run_dir,
        run_id=manifest["run_id"],
        started_at=manifest["started_at"],
        finished_at=manifest["finished_at"],
        case_results=case_results,
        selection_rule=selection_rule,
        model_provider=model_config.get("provider") or "",
        model_name=model_config.get("model") or "",
        cases_requested=len(frozen_cases),
        calls=calls,
    )

    report_path = run_dir / "test_report.md"
    report = report_path.read_text(encoding="utf-8")
    report_path.write_text(append_repair_note(report, archived, stamp), encoding="utf-8")

    table_check = check_markdown_table(report_path.read_text(encoding="utf-8"))
    with (run_dir / "case_comparison.csv").open(encoding="utf-8-sig", newline="") as fh:
        comparison_fields = next(csv.reader(fh))
    with (run_dir / "review_annotations.csv").open(
        encoding="utf-8-sig", newline=""
    ) as fh:
        annotation_fields = next(csv.reader(fh))

    checks = {
        "case_set_matches_frozen": True,
        "call_summary_mismatches": mismatches,
        "annotation_counts": annotation_counts,
        "empty_concern_sources": empty_concern_sources,
        "unlocated_fact_candidates": unlocated_facts,
        "comparison_header_unique": len(set(comparison_fields)) == len(comparison_fields),
        "annotation_header_unique": len(set(annotation_fields)) == len(annotation_fields),
        "markdown_table": table_check,
        "run_manifest_untouched": True,
    }
    ok = (
        not mismatches
        and not empty_concern_sources
        and all(item["reason_has_note"] for item in unlocated_facts)
        and checks["comparison_header_unique"]
        and checks["annotation_header_unique"]
        and table_check.get("found")
        and not table_check.get("mismatched")
    )
    checks["ok"] = ok

    log_lines = [
        f"[{stamp}] finalize_defense_eval: regenerated derived artifacts without model calls",
        f"[{stamp}] archived pre-finalize copies: {archived or 'none (already archived)'}",
        f"[{stamp}] cases: {[item['case_id'] for item in case_results]}",
        f"[{stamp}] calls records: {len(calls)}",
        f"[{stamp}] checks: {json.dumps(checks, ensure_ascii=False)}",
        f"[{stamp}] metrics engineering: {json.dumps(metrics['engineering'], ensure_ascii=False)}",
    ]
    log_path = run_dir / "finalize.log"
    previous = log_path.read_text(encoding="utf-8") if log_path.exists() else ""
    log_path.write_text(previous + "\n".join(log_lines) + "\n", encoding="utf-8")

    print(json.dumps(checks, ensure_ascii=False, indent=2))
    print(f"report: {run_dir / 'test_report.md'}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
