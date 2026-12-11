"""Evaluation runner for MigrateMate over labelled Spinnaker-to-Harness cases."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.graph import run_migration
from app.rag import HashEmbeddingProvider, LocalVectorStore, ingest_chunks, load_harness_chunks


def _extract_stage_signatures(yaml_text: str) -> list[tuple[str, str | None]]:
    """Return ordered `(stage_type, first_step_type)` pairs from Harness YAML."""
    if not yaml_text.strip():
        return []
    try:
        doc = yaml.safe_load(yaml_text)
    except yaml.YAMLError:
        return []
    if not isinstance(doc, dict) or not isinstance(doc.get("pipeline"), dict):
        return []

    stages = doc["pipeline"].get("stages") or []
    signatures: list[tuple[str, str | None]] = []

    def _collect(stage_dict: dict[str, Any]) -> None:
        stage_type = str(stage_dict.get("type") or "")
        spec = stage_dict.get("spec") if isinstance(stage_dict.get("spec"), dict) else {}
        execution = spec.get("execution") if isinstance(spec.get("execution"), dict) else {}
        steps = execution.get("steps") if isinstance(execution.get("steps"), list) else []
        first_step_type: str | None = None
        if steps and isinstance(steps[0], dict) and isinstance(steps[0].get("step"), dict):
            first_step_type = str(steps[0]["step"].get("type") or "")
        signatures.append((stage_type, first_step_type))

    for entry in stages:
        if not isinstance(entry, dict):
            continue
        if isinstance(entry.get("stage"), dict):
            _collect(entry["stage"])
        elif isinstance(entry.get("parallel"), list):
            for nested in entry["parallel"]:
                if isinstance(nested, dict) and isinstance(nested.get("stage"), dict):
                    _collect(nested["stage"])

    return signatures


def load_eval_cases(cases_path: Path = PROJECT_ROOT / "eval" / "cases.jsonl") -> list[dict[str, Any]]:
    """Load evaluation case records from JSONL."""
    cases: list[dict[str, Any]] = []
    for line in cases_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped:
            cases.append(json.loads(stripped))
    return cases


def run_evaluation(
    cases_path: Path = PROJECT_ROOT / "eval" / "cases.jsonl",
    *,
    docs_dir: Path = PROJECT_ROOT / "data" / "harness_docs",
    llm_client: Any = None,
) -> dict[str, Any]:
    """Execute MigrateMate across all evaluation cases and compute aggregate metrics."""
    cases = load_eval_cases(cases_path)

    # Pre-warm vector store once so per-case timings reflect conversion latency.
    store = LocalVectorStore(":memory:")
    embedder = HashEmbeddingProvider()
    ingest_chunks(load_harness_chunks(docs_dir), store=store, embedder=embedder)

    results: list[dict[str, Any]] = []
    first_attempt_valid = 0
    post_repair_valid = 0
    total_repairs = 0
    total_stages = 0
    matched_stages = 0
    review_correct = 0
    expected_review_total = 0
    flagged_and_expected = 0
    total_latency = 0.0

    complexity_counts: dict[str, int] = {}

    for case in cases:
        complexity = str(case.get("complexity", "unknown"))
        complexity_counts[complexity] = complexity_counts.get(complexity, 0) + 1

        input_path = PROJECT_ROOT / case["input_path"]
        expected_path = PROJECT_ROOT / case["expected_path"]
        expected_yaml = expected_path.read_text(encoding="utf-8")

        t0 = time.perf_counter()
        state = run_migration(
            input_path,
            vector_store=store,
            embedder=embedder,
            llm_client=llm_client,
        )
        elapsed = time.perf_counter() - t0
        total_latency += elapsed

        report = state["conversion_report"]
        schema_valid = bool(report["schema_valid"])
        repairs_needed = int(report["repairs_needed"])
        needs_review = bool(report["needs_human_review"])
        expected_review = bool(case["expected_needs_review"])

        if schema_valid and repairs_needed == 0:
            first_attempt_valid += 1
        if schema_valid:
            post_repair_valid += 1
        total_repairs += repairs_needed

        expected_sigs = _extract_stage_signatures(expected_yaml)
        actual_sigs = _extract_stage_signatures(report["harness_yaml"])
        case_total = len(expected_sigs)
        case_matched = sum(
            1 for exp, act in zip(expected_sigs, actual_sigs) if exp == act
        )
        total_stages += case_total
        matched_stages += case_matched

        if needs_review == expected_review:
            review_correct += 1
        if expected_review:
            expected_review_total += 1
            if needs_review:
                flagged_and_expected += 1

        results.append(
            {
                "id": case["id"],
                "complexity": complexity,
                "status": report["status"],
                "schema_valid": schema_valid,
                "repairs_needed": repairs_needed,
                "confidence": report["confidence"],
                "needs_human_review": needs_review,
                "expected_needs_review": expected_review,
                "stage_accuracy": f"{case_matched}/{case_total}",
                "latency_s": round(elapsed, 4),
            }
        )

    n = len(cases)
    return {
        "dataset": {
            "total": n,
            "complexity_counts": complexity_counts,
        },
        "summary": {
            "first_attempt_valid": first_attempt_valid,
            "post_repair_valid": post_repair_valid,
            "total_cases": n,
            "matched_stages": matched_stages,
            "total_stages": total_stages,
            "avg_repairs": round(total_repairs / n, 2) if n else 0.0,
            "flagged_correctly": flagged_and_expected,
            "expected_flagged": expected_review_total,
            "review_gate_accuracy": review_correct,
            "avg_latency_seconds": round(total_latency / n, 4) if n else 0.0,
        },
        "cases": results,
    }


def format_markdown_report(eval_output: dict[str, Any]) -> str:
    """Format evaluation metrics into a Markdown report."""
    s = eval_output["summary"]
    n = s["total_cases"]
    lines = [
        "## Evaluation Summary",
        "",
        "| Metric | Result |",
        "|---|---|",
        f"| Schema-valid output on first attempt | {s['first_attempt_valid']} / {n} |",
        f"| Schema-valid after repair loop | {s['post_repair_valid']} / {n} |",
        f"| Stage-mapping accuracy vs. expected YAML | {s['matched_stages']} / {s['total_stages']} stages |",
        f"| Avg. repairs needed per pipeline | {s['avg_repairs']} |",
        f"| Flagged for human review (and correctly so) | {s['flagged_correctly']} / {s['expected_flagged']} (gate accuracy: {s['review_gate_accuracy']} / {n}) |",
        f"| Avg. conversion time | {s['avg_latency_seconds']} seconds |",
        "",
        "## Per-Case Results",
        "",
        "| Case ID | Complexity | Status | Valid | Repairs | Confidence | Review (Actual / Expected) | Stages Matched | Latency (s) |",
        "|---|---|---|---|---:|---:|---|---|---:|",
    ]
    for row in eval_output["cases"]:
        lines.append(
            f"| `{row['id']}` | {row['complexity']} | {row['status']} | "
            f"{row['schema_valid']} | {row['repairs_needed']} | {row['confidence']:.2f} | "
            f"{row['needs_human_review']} / {row['expected_needs_review']} | "
            f"{row['stage_accuracy']} | {row['latency_s']:.4f} |"
        )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run MigrateMate evaluation benchmark.")
    parser.add_argument(
        "--cases",
        type=Path,
        default=PROJECT_ROOT / "eval" / "cases.jsonl",
        help="Path to cases.jsonl",
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        default=None,
        help="Optional path to write full JSON evaluation results.",
    )
    args = parser.parse_args()

    output = run_evaluation(args.cases)
    print(format_markdown_report(output))
    if args.json_out is not None:
        args.json_out.write_text(json.dumps(output, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
