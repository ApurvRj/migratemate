"""Unit tests for Step 1: Spinnaker pipeline JSON parser."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.nodes.parse import (
    SpinnakerParseError,
    extract_spel_expressions,
    parse_node,
    parse_spinnaker_pipeline,
)

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "data" / "spinnaker"


def test_parse_simple_k8s_deploy_from_file() -> None:
    parsed = parse_spinnaker_pipeline(FIXTURES_DIR / "01_simple_k8s_deploy.json")

    assert parsed.id == "pipe-k8s-staging-001"
    assert parsed.name == "Deploy Payments API to Staging"
    assert parsed.application == "payments-api"
    assert parsed.warnings == []

    # Parameters
    assert [p.name for p in parsed.parameters] == ["imageTag", "namespace"]
    assert parsed.parameters[0].required is True
    assert parsed.parameters[1].options == ["staging", "qa"]

    # Triggers & artifacts
    assert len(parsed.triggers) == 1
    assert parsed.triggers[0].type == "git"
    assert parsed.triggers[0].config["branch"] == "main"
    assert len(parsed.expected_artifacts) == 1
    assert parsed.expected_artifacts[0].id == "art-docker-payments"

    # Stages & linear DAG
    assert [s.ref_id for s in parsed.stages] == ["1", "2"]
    assert parsed.execution_layers == [["1"], ["2"]]
    assert parsed.root_stage_ids == ["1"]
    assert parsed.leaf_stage_ids == ["2"]
    assert parsed.stages[0].downstream_stage_ref_ids == ["2"]
    assert parsed.all_spel_expressions == [
        "${ parameters.imageTag }",
        "${ parameters.namespace }",
    ]


def test_parse_canary_dag_parallel_fan_in() -> None:
    parsed = parse_spinnaker_pipeline(FIXTURES_DIR / "02_canary_with_approval.json")

    assert parsed.execution_layers == [["1", "2"], ["3"], ["4"], ["5"]]
    assert parsed.root_stage_ids == ["1", "2"]
    assert parsed.leaf_stage_ids == ["5"]

    by_id = {s.ref_id: s for s in parsed.stages}
    assert by_id["1"].downstream_stage_ref_ids == ["3"]
    assert by_id["2"].downstream_stage_ref_ids == ["3"]
    assert by_id["3"].requisite_stage_ref_ids == ["1", "2"]
    assert "${ #stage('Approve Production Rollout')['context']['judgmentInput'] }" in (
        parsed.all_spel_expressions
    )


def test_parse_script_and_spel_warnings() -> None:
    parsed = parse_spinnaker_pipeline(FIXTURES_DIR / "03_script_and_spel.json")

    assert parsed.execution_layers == [["job-1"], ["script-2"]]
    assert any("disabled" in w for w in parsed.warnings)
    assert "${ execution['trigger']['type'] == 'cron' }" in parsed.stages[0].spel_expressions
    assert "${ parameters.env ?: 'staging' }" in parsed.stages[1].spel_expressions
    assert parsed.stages[1].fail_pipeline is False
    assert parsed.stages[1].continue_pipeline is True


def test_parse_accepts_json_string_and_dict() -> None:
    raw_text = (FIXTURES_DIR / "01_simple_k8s_deploy.json").read_text(encoding="utf-8")
    from_str = parse_spinnaker_pipeline(raw_text)
    from_dict = parse_spinnaker_pipeline(json.loads(raw_text))

    assert from_str == from_dict


def test_extract_spel_handles_nested_braces_and_quotes() -> None:
    payload = {
        "a": "prefix ${ {'env': 'prod', 'tag': '}'} } suffix",
        "b": ["${ parameters.region }", "${ parameters.region }"],
    }
    exprs = extract_spel_expressions(payload)
    assert exprs == [
        "${ {'env': 'prod', 'tag': '}'} }",
        "${ parameters.region }",
    ]


def test_parse_rejects_invalid_inputs() -> None:
    with pytest.raises(SpinnakerParseError, match="empty"):
        parse_spinnaker_pipeline("   ")

    with pytest.raises(SpinnakerParseError, match="Invalid JSON"):
        parse_spinnaker_pipeline("{not valid json")

    with pytest.raises(SpinnakerParseError, match="JSON object"):
        parse_spinnaker_pipeline("[]")

    with pytest.raises(SpinnakerParseError, match="not found"):
        parse_spinnaker_pipeline(Path("/nonexistent/pipeline.json"))


def test_parse_rejects_duplicate_ref_ids_and_cycles() -> None:
    dup_pipeline = {
        "name": "dup",
        "application": "app",
        "stages": [
            {"refId": "1", "name": "A", "type": "wait"},
            {"refId": "1", "name": "B", "type": "wait"},
        ],
    }
    with pytest.raises(SpinnakerParseError, match="Duplicate stage refId"):
        parse_spinnaker_pipeline(dup_pipeline)

    self_cycle = {
        "name": "self-cycle",
        "application": "app",
        "stages": [
            {"refId": "1", "name": "A", "type": "wait", "requisiteStageRefIds": ["1"]},
        ],
    }
    with pytest.raises(SpinnakerParseError, match="depends on itself"):
        parse_spinnaker_pipeline(self_cycle)

    two_node_cycle = {
        "name": "cycle",
        "application": "app",
        "stages": [
            {"refId": "1", "name": "A", "type": "wait", "requisiteStageRefIds": ["2"]},
            {"refId": "2", "name": "B", "type": "wait", "requisiteStageRefIds": ["1"]},
        ],
    }
    with pytest.raises(SpinnakerParseError, match="Dependency cycle"):
        parse_spinnaker_pipeline(two_node_cycle)


def test_dangling_requisite_ref_produces_warning_and_keeps_valid_dag() -> None:
    pipeline = {
        "name": "dangling",
        "application": "app",
        "stages": [
            {
                "refId": "1",
                "name": "Deploy",
                "type": "deployManifest",
                "requisiteStageRefIds": ["999"],
            }
        ],
    }
    parsed = parse_spinnaker_pipeline(pipeline)
    assert parsed.execution_layers == [["1"]]
    assert parsed.stages[0].requisite_stage_ref_ids == []
    assert any("unknown requisiteStageRefId '999'" in w for w in parsed.warnings)


def test_parse_node_langgraph_interface() -> None:
    raw = json.loads((FIXTURES_DIR / "01_simple_k8s_deploy.json").read_text(encoding="utf-8"))
    ok_state = parse_node({"raw_pipeline": raw})
    assert ok_state["parse_error"] is None
    assert ok_state["parsed_pipeline"]["name"] == "Deploy Payments API to Staging"

    err_state = parse_node({"raw_pipeline": "{bad"})
    assert err_state["parsed_pipeline"] is None
    assert "Invalid JSON" in err_state["parse_error"]

    missing_state = parse_node({})
    assert missing_state["parsed_pipeline"] is None
    assert "Missing 'raw_pipeline'" in missing_state["parse_error"]
