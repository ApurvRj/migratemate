"""Tests for Step 6: evaluation dataset, expected YAMLs, and evaluation runner."""

from __future__ import annotations

from pathlib import Path

from app.nodes.validate import validate_harness_yaml
from eval.run_eval import format_markdown_report, load_eval_cases, run_evaluation

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def test_all_expected_yamls_are_schema_valid() -> None:
    cases = load_eval_cases()
    assert len(cases) == 15

    for case in cases:
        input_path = PROJECT_ROOT / case["input_path"]
        expected_path = PROJECT_ROOT / case["expected_path"]
        assert input_path.exists(), f"Missing input fixture: {input_path}"
        assert expected_path.exists(), f"Missing expected YAML: {expected_path}"

        validation = validate_harness_yaml(expected_path.read_text(encoding="utf-8"))
        assert validation.valid, f"Expected YAML invalid for {case['id']}: {validation.errors}"


def test_run_evaluation_produces_complete_metrics() -> None:
    output = run_evaluation()
    summary = output["summary"]

    assert summary["total_cases"] == 15
    assert summary["first_attempt_valid"] == 15
    assert summary["post_repair_valid"] == 15
    assert summary["total_stages"] == 37
    assert summary["matched_stages"] == 37
    assert summary["flagged_correctly"] == 5
    assert summary["expected_flagged"] == 5
    assert summary["review_gate_accuracy"] == 15

    markdown = format_markdown_report(output)
    assert "## Evaluation Summary" in markdown
    assert "37 / 37 stages" in markdown
    assert "01_simple_k8s_deploy" in markdown
