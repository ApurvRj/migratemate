"""Tests for Step 7: batch conversion mode and CLI."""

from __future__ import annotations

import json
from pathlib import Path

import yaml

from app.batch import convert_batch, convert_directory
from scripts.convert_batch import main as batch_cli_main

SPINNAKER_DIR = Path(__file__).resolve().parent.parent / "data" / "spinnaker"


def test_convert_directory_on_all_spinnaker_fixtures(tmp_path: Path) -> None:
    out_dir = tmp_path / "harness_out"
    summary = convert_directory(
        SPINNAKER_DIR,
        output_dir=out_dir,
        max_workers=4,
    )

    assert summary.total == 15
    assert summary.converted == 10
    assert summary.needs_review == 5
    assert summary.failed == 0
    assert summary.schema_valid_count == 15
    assert len(summary.results) == 15

    # Verify YAML files, batch_report.json, and review_queue.json are written.
    yaml_files = sorted(out_dir.glob("*.yaml"))
    assert len(yaml_files) == 15
    for yf in yaml_files:
        doc = yaml.safe_load(yf.read_text(encoding="utf-8"))
        assert "pipeline" in doc

    report_json = json.loads((out_dir / "batch_report.json").read_text(encoding="utf-8"))
    assert report_json["total"] == 15

    review_queue = json.loads((out_dir / "review_queue.json").read_text(encoding="utf-8"))
    assert len(review_queue) == 5
    # Sorted by ascending confidence (riskiest first).
    confidences = [item["confidence"] for item in review_queue]
    assert confidences == sorted(confidences)


def test_convert_batch_handles_mixed_sources_and_failures(tmp_path: Path) -> None:
    out_dir = tmp_path / "mixed_out"
    sources = [
        SPINNAKER_DIR / "01_simple_k8s_deploy.json",
        {
            "name": "Duplicate Name",
            "application": "app1",
            "stages": [{"refId": "1", "name": "Wait", "type": "wait", "waitTime": 5}],
        },
        {
            "name": "Duplicate Name",
            "application": "app2",
            "stages": [{"refId": "1", "name": "Wait", "type": "wait", "waitTime": 10}],
        },
        "{invalid-json",
    ]
    summary = convert_batch(sources, output_dir=out_dir, max_workers=2)

    assert summary.total == 4
    assert summary.converted == 3
    assert summary.failed == 1
    assert summary.results[3].output_yaml_path is None

    # Collision-safe filenames for duplicate inline pipeline names.
    assert (out_dir / "Duplicate_Name.yaml").exists()
    assert (out_dir / "Duplicate_Name_2.yaml").exists()


def test_batch_cli_runs_end_to_end(tmp_path: Path, monkeypatch) -> None:
    out_dir = tmp_path / "cli_out"
    monkeypatch.setattr(
        "sys.argv",
        [
            "convert_batch.py",
            "--input-dir",
            str(SPINNAKER_DIR),
            "--output-dir",
            str(out_dir),
            "--workers",
            "2",
        ],
    )
    exit_code = batch_cli_main()
    assert exit_code == 0
    assert (out_dir / "batch_report.json").exists()
    assert (out_dir / "review_queue.json").exists()
