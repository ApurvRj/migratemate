"""Unit tests for Step 2: stage mapping table and stage mapper node."""

from __future__ import annotations

from pathlib import Path

from app.mappings import (
    STAGE_MAPPINGS,
    TRIGGER_MAPPINGS,
    get_stage_mapping,
    get_trigger_mapping,
    translate_spel_expression,
)
from app.nodes.map import map_node, map_pipeline_stages
from app.nodes.parse import parse_node, parse_spinnaker_pipeline

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "data" / "spinnaker"


def test_starter_stage_mappings_are_registered() -> None:
    expected_types = [
        "deployManifest",
        "deploy",
        "manualJudgment",
        "kayentaCanary",
        "undoRolloutManifest",
        "rollbackCluster",
        "runJobManifest",
        "script",
        "webhook",
        "wait",
        "bakeManifest",
        "pipeline",
    ]
    for stage_type in expected_types:
        assert stage_type in STAGE_MAPPINGS
        spec = get_stage_mapping(stage_type)
        assert spec is not None
        assert spec.harness_stage_type
        assert spec.harness_step_type
        assert 0.0 < spec.base_confidence <= 1.0


def test_case_insensitive_stage_and_trigger_lookup() -> None:
    assert get_stage_mapping("MANUALJUDGMENT") == STAGE_MAPPINGS["manualJudgment"]
    assert get_stage_mapping("nonexistentStage") is None

    assert "git" in TRIGGER_MAPPINGS
    assert get_trigger_mapping("GIT").harness_trigger_type == "Webhook"
    assert get_trigger_mapping("unknownTrigger") is None


def test_translate_spel_expressions() -> None:
    simple_param = translate_spel_expression("${ parameters.imageTag }")
    assert simple_param.auto_translated is True
    assert simple_param.harness_expression == "<+pipeline.variables.imageTag>"
    assert simple_param.needs_review is False

    trigger_expr = translate_spel_expression("${ trigger.branch }")
    assert trigger_expr.auto_translated is True
    assert trigger_expr.harness_expression == "<+trigger.branch>"
    assert trigger_expr.needs_review is True

    complex_expr = translate_spel_expression(
        "${ #stage('Approve Production Rollout')['context']['judgmentInput'] }"
    )
    assert complex_expr.auto_translated is False
    assert complex_expr.harness_expression is None
    assert complex_expr.needs_review is True


def test_map_simple_k8s_deploy_pipeline() -> None:
    parsed = parse_spinnaker_pipeline(FIXTURES_DIR / "01_simple_k8s_deploy.json")
    plan = map_pipeline_stages(parsed)

    assert plan.unmapped_stages == []
    assert plan.needs_human_review is False
    assert plan.mapping_confidence > 0.8
    assert [s.harness_step_type for s in plan.mapped_stages] == [
        "K8sManifestBake",
        "K8sRollingDeploy",
    ]
    assert plan.mapped_triggers[0].harness_trigger_type == "Webhook"
    assert plan.mapped_stages[1].extracted_fields["account"]["value"] == "k8s-staging"
    assert plan.retrieval_queries  # non-empty RAG queries generated


def test_map_canary_pipeline_flags_complex_spel_for_review() -> None:
    parsed = parse_spinnaker_pipeline(FIXTURES_DIR / "02_canary_with_approval.json")
    plan = map_pipeline_stages(parsed)

    assert plan.unmapped_stages == []
    assert plan.needs_human_review is True
    assert any("complex SpEL" in reason for reason in plan.review_reasons)
    assert [s.harness_step_type for s in plan.mapped_stages] == [
        "K8sRollingDeploy",
        "K8sRollingDeploy",
        "Verify",
        "HarnessApproval",
        "Http",
    ]
    assert plan.execution_layers == [["1", "2"], ["3"], ["4"], ["5"]]


def test_map_deploy_manifest_traffic_management_selects_strategy() -> None:
    parsed = parse_spinnaker_pipeline(
        {
            "name": "bluegreen-deploy",
            "application": "web",
            "stages": [
                {
                    "refId": "1",
                    "name": "Blue/Green Deploy",
                    "type": "deployManifest",
                    "account": "k8s-prod",
                    "trafficManagement": {
                        "enabled": True,
                        "options": {"strategy": "redblack"},
                    },
                }
            ],
        }
    )
    plan = map_pipeline_stages(parsed)
    assert plan.mapped_stages[0].harness_step_type == "K8sBlueGreenDeploy"
    assert any("trafficManagement" in n for n in plan.mapped_stages[0].mapping_notes)


def test_unmapped_stage_always_triggers_human_review() -> None:
    parsed = parse_spinnaker_pipeline(
        {
            "name": "custom-stage-pipeline",
            "application": "billing",
            "stages": [
                {"refId": "1", "name": "Wait 5m", "type": "wait", "waitTime": 300},
                {
                    "refId": "2",
                    "name": "Custom Terraform",
                    "type": "terraformPlanApply",
                    "requisiteStageRefIds": ["1"],
                    "workspace": "prod",
                },
            ],
        }
    )
    plan = map_pipeline_stages(parsed)

    assert len(plan.mapped_stages) == 1
    assert len(plan.unmapped_stages) == 1
    assert plan.unmapped_stages[0].spinnaker_type == "terraformPlanApply"
    assert plan.unmapped_stages[0].config_keys == ["workspace"]
    assert plan.needs_human_review is True
    assert plan.mapping_confidence < 0.6
    assert any("terraformPlanApply" in r for r in plan.review_reasons)


def test_map_node_langgraph_pipeline_handoff() -> None:
    state = parse_node(
        {
            "raw_pipeline": {
                "name": "script-job",
                "application": "ops",
                "triggers": [{"type": "pubsub", "enabled": True}],
                "stages": [
                    {
                        "refId": "1",
                        "name": "Run Script",
                        "type": "script",
                        "command": "echo ok",
                    }
                ],
            }
        }
    )
    next_state = map_node(state)

    assert next_state["map_error"] is None
    assert next_state["unmapped_stages"] == []
    assert next_state["needs_human_review"] is True  # unmapped 'pubsub' trigger
    assert next_state["mapped_plan"]["mapped_stages"][0]["harness_step_type"] == "ShellScript"

    missing = map_node({})
    assert missing["mapped_plan"] is None
    assert "Missing 'parsed_pipeline'" in missing["map_error"]
