"""Tests for Step 8: Harness step template extraction across pipelines."""

from __future__ import annotations

import json
from pathlib import Path

import yaml

from app.batch import convert_directory
from app.templates import extract_common_templates, extract_templates_from_dir
from scripts.extract_templates import main as extract_cli_main

EXPECTED_DIR = Path(__file__).resolve().parent.parent / "data" / "expected"
SPINNAKER_DIR = Path(__file__).resolve().parent.parent / "data" / "spinnaker"


def test_extract_common_templates_parameterizes_varying_fields() -> None:
    pipe_a = """
pipeline:
  name: Service A
  identifier: service_a
  projectIdentifier: proj
  orgIdentifier: default
  stages:
    - stage:
        name: Notify A
        identifier: notify_a
        type: Custom
        spec:
          execution:
            steps:
              - step:
                  name: Notify Slack A
                  identifier: notify_a_step
                  type: Http
                  timeout: 2m
                  spec:
                    method: POST
                    url: https://hooks.example.com/a
"""
    pipe_b = """
pipeline:
  name: Service B
  identifier: service_b
  projectIdentifier: proj
  orgIdentifier: default
  stages:
    - stage:
        name: Notify B
        identifier: notify_b
        type: Custom
        spec:
          execution:
            steps:
              - step:
                  name: Notify Slack B
                  identifier: notify_b_step
                  type: Http
                  timeout: 2m
                  spec:
                    method: POST
                    url: https://hooks.example.com/b
"""
    report = extract_common_templates({"a.yaml": pipe_a, "b.yaml": pipe_b}, min_occurrences=2)

    assert report.total_pipelines_scanned == 2
    assert report.templates_extracted == 1

    tpl = report.templates[0]
    assert tpl.step_type == "Http"
    assert tpl.varying_fields == ["url"]
    tpl_doc = yaml.safe_load(tpl.template_yaml)
    assert tpl_doc["template"]["type"] == "Step"
    assert tpl_doc["template"]["spec"]["spec"]["method"] == "POST"
    assert tpl_doc["template"]["spec"]["spec"]["url"] == "<+input>"

    rewritten_a = yaml.safe_load(report.rewritten_pipelines["a.yaml"])
    step_a = rewritten_a["pipeline"]["stages"][0]["stage"]["spec"]["execution"]["steps"][0]["step"]
    assert step_a["template"]["templateRef"] == tpl.identifier
    assert step_a["template"]["templateInputs"]["spec"] == {"url": "https://hooks.example.com/a"}


def test_extract_templates_from_expected_directory(tmp_path: Path) -> None:
    out_dir = tmp_path / "tpl_out"
    report = extract_templates_from_dir(
        EXPECTED_DIR,
        output_dir=out_dir,
        min_occurrences=2,
    )

    assert report.total_pipelines_scanned == 15
    assert report.templates_extracted >= 4
    step_types = {t.step_type for t in report.templates}
    assert {"K8sRollingDeploy", "HarnessApproval", "Http", "Wait"}.issubset(step_types)
    assert (out_dir / "template_report.json").exists()
    assert len(list((out_dir / "templates").glob("*.yaml"))) == report.templates_extracted
    assert len(list((out_dir / "rewritten").glob("*.yaml"))) == 15


def test_batch_conversion_with_extract_templates(tmp_path: Path) -> None:
    out_dir = tmp_path / "batch_tpl_out"
    summary = convert_directory(
        SPINNAKER_DIR,
        output_dir=out_dir,
        max_workers=2,
        extract_templates=True,
        min_template_occurrences=2,
    )

    assert summary.total == 15
    assert (out_dir / "template_report.json").exists()
    report_data = json.loads((out_dir / "template_report.json").read_text(encoding="utf-8"))
    assert report_data["templates_extracted"] >= 4
    assert (out_dir / "templates").is_dir()
    assert (out_dir / "rewritten").is_dir()


def test_extract_templates_cli(tmp_path: Path, monkeypatch) -> None:
    out_dir = tmp_path / "cli_tpl_out"
    monkeypatch.setattr(
        "sys.argv",
        [
            "extract_templates.py",
            "--yaml-dir",
            str(EXPECTED_DIR),
            "--output-dir",
            str(out_dir),
            "--min-occurrences",
            "3",
        ],
    )
    assert extract_cli_main() == 0
    report = json.loads((out_dir / "template_report.json").read_text(encoding="utf-8"))
    assert all(len(t["pipelines"]) >= 3 for t in report["templates"])
