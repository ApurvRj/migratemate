"""Unit and integration tests for Step 5: confidence gate and conversion report."""

from __future__ import annotations

from pathlib import Path

from app.graph import run_migration
from app.rag import HashEmbeddingProvider, LocalVectorStore

SPINNAKER_DIR = Path(__file__).resolve().parent.parent / "data" / "spinnaker"


class _BrokenAlwaysClient:
    def generate(self, parsed, plan, docs) -> str:
        return "invalid: [yaml"

    def repair(self, previous_yaml, errors, parsed, plan, docs) -> str:
        return "still: [invalid"


def test_gate_approves_clean_high_confidence_conversion(tmp_path: Path) -> None:
    store = LocalVectorStore(tmp_path / "gate_ok.db")
    embedder = HashEmbeddingProvider()

    state = run_migration(
        SPINNAKER_DIR / "01_simple_k8s_deploy.json",
        vector_store=store,
        embedder=embedder,
    )
    report = state["conversion_report"]

    assert report["status"] == "converted"
    assert report["schema_valid"] is True
    assert report["repairs_needed"] == 0
    assert report["confidence"] >= 0.75
    assert report["needs_human_review"] is False
    assert report["unmapped_stages"] == []
    assert report["harness_yaml"].startswith("pipeline:")
    assert len(report["stage_summaries"]) == 2
    assert report["confidence_breakdown"]["final_confidence"] == report["confidence"]


def test_gate_flags_canary_with_complex_spel_for_human_review(tmp_path: Path) -> None:
    store = LocalVectorStore(tmp_path / "gate_canary.db")
    embedder = HashEmbeddingProvider()

    state = run_migration(
        SPINNAKER_DIR / "02_canary_with_approval.json",
        vector_store=store,
        embedder=embedder,
    )
    report = state["conversion_report"]

    assert report["status"] == "needs_review"
    assert report["schema_valid"] is True
    assert report["needs_human_review"] is True
    assert any("complex SpEL" in r for r in report["review_reasons"])


def test_gate_flags_unmapped_stage_and_caps_confidence(tmp_path: Path) -> None:
    store = LocalVectorStore(tmp_path / "gate_unmapped.db")
    embedder = HashEmbeddingProvider()

    state = run_migration(
        {
            "name": "terraform-deploy",
            "application": "infra",
            "stages": [
                {"refId": "1", "name": "Wait", "type": "wait", "waitTime": 10},
                {"refId": "2", "name": "Apply TF", "type": "terraformApply"},
            ],
        },
        vector_store=store,
        embedder=embedder,
    )
    report = state["conversion_report"]

    assert report["status"] == "needs_review"
    assert report["schema_valid"] is True
    assert report["needs_human_review"] is True
    assert report["confidence"] <= 0.65
    assert report["unmapped_stages"] == ["Apply TF (terraformApply)"]
    assert any("terraformApply" in r for r in report["review_reasons"])


def test_gate_respects_custom_confidence_threshold(tmp_path: Path) -> None:
    store = LocalVectorStore(tmp_path / "gate_thresh.db")
    embedder = HashEmbeddingProvider()

    state = run_migration(
        SPINNAKER_DIR / "01_simple_k8s_deploy.json",
        confidence_threshold=0.95,
        vector_store=store,
        embedder=embedder,
    )
    report = state["conversion_report"]

    assert report["status"] == "needs_review"
    assert report["needs_human_review"] is True
    assert any("below review threshold" in r for r in report["review_reasons"])


def test_gate_marks_failed_when_validation_and_parse_fail(tmp_path: Path) -> None:
    store = LocalVectorStore(tmp_path / "gate_fail.db")
    embedder = HashEmbeddingProvider()

    failed_state = run_migration(
        SPINNAKER_DIR / "01_simple_k8s_deploy.json",
        max_repairs=1,
        vector_store=store,
        embedder=embedder,
        llm_client=_BrokenAlwaysClient(),
    )
    failed_report = failed_state["conversion_report"]
    assert failed_report["status"] == "failed"
    assert failed_report["schema_valid"] is False
    assert failed_report["repairs_needed"] == 1
    assert failed_report["confidence"] <= 0.40
    assert failed_report["needs_human_review"] is True
    assert failed_report["validation_errors"]

    parse_fail_state = run_migration("{not-json")
    parse_report = parse_fail_state["conversion_report"]
    assert parse_report["status"] == "failed"
    assert parse_report["confidence"] == 0.0
    assert parse_report["needs_human_review"] is True
    assert any("Invalid JSON" in e for e in parse_report["validation_errors"])
