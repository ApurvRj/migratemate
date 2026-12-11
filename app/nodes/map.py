"""Stage and trigger mapper node for MigrateMate."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.mappings import (
    get_stage_mapping,
    get_trigger_mapping,
    translate_spel_expression,
)
from app.schemas import (
    MappedPipelinePlan,
    MappedStage,
    MappedTrigger,
    ParsedPipeline,
    SpinnakerStage,
    SpinnakerTrigger,
    StageMappingSpec,
    UnmappedStage,
)


def _extract_hinted_fields(
    config: Mapping[str, Any],
    field_hints: Mapping[str, str],
) -> dict[str, Any]:
    """Extract present Spinnaker config fields keyed by their Harness target hint."""
    extracted: dict[str, Any] = {}
    for src_key, dst_hint in field_hints.items():
        if src_key in config and config[src_key] is not None:
            extracted[src_key] = {
                "harness_target": dst_hint,
                "value": config[src_key],
            }
    return extracted


def _map_single_stage(
    stage: SpinnakerStage,
    spec: StageMappingSpec,
) -> MappedStage:
    """Build a MappedStage from a SpinnakerStage and its StageMappingSpec."""
    extracted = _extract_hinted_fields(stage.config, spec.field_hints)
    spel_translations = [translate_spel_expression(expr) for expr in stage.spel_expressions]
    notes = list(spec.notes)
    queries = list(spec.retrieval_queries)
    review_reasons: list[str] = []

    harness_step_type = spec.harness_step_type
    if stage.type == "deployManifest":
        traffic_mgmt = stage.config.get("trafficManagement")
        if isinstance(traffic_mgmt, Mapping) and traffic_mgmt.get("enabled"):
            strategy = str(traffic_mgmt.get("options", {}).get("strategy") or "").lower()
            if strategy == "redblack" or strategy == "bluegreen":
                harness_step_type = "K8sBlueGreenDeploy"
            elif strategy == "canary":
                harness_step_type = "K8sCanaryDeploy"
            notes.append(f"Detected trafficManagement strategy '{strategy or 'enabled'}'.")

    if stage.stage_enabled is not None:
        review_reasons.append(
            f"Stage '{stage.name}' ({stage.ref_id}) uses conditional stageEnabled expression."
        )

    unresolved_spel = [t for t in spel_translations if not t.auto_translated]
    if unresolved_spel:
        review_reasons.append(
            f"Stage '{stage.name}' ({stage.ref_id}) has {len(unresolved_spel)} complex SpEL expression(s)."
        )

    confidence = spec.base_confidence
    confidence -= 0.05 * len(unresolved_spel)
    if stage.stage_enabled is not None:
        confidence -= 0.05
    confidence = round(max(0.1, min(1.0, confidence)), 2)

    return MappedStage(
        ref_id=stage.ref_id,
        name=stage.name,
        spinnaker_type=stage.type,
        harness_stage_type=spec.harness_stage_type,
        harness_step_type=harness_step_type,
        category=spec.category,
        requisite_stage_ref_ids=list(stage.requisite_stage_ref_ids),
        downstream_stage_ref_ids=list(stage.downstream_stage_ref_ids),
        fail_pipeline=stage.fail_pipeline,
        continue_pipeline=stage.continue_pipeline,
        extracted_fields=extracted,
        spel_translations=spel_translations,
        mapping_notes=notes,
        retrieval_queries=queries,
        confidence=confidence,
        review_reasons=review_reasons,
    )


def _map_single_trigger(trigger: SpinnakerTrigger) -> MappedTrigger:
    """Map a SpinnakerTrigger to a MappedTrigger."""
    spec = get_trigger_mapping(trigger.type)
    if spec is None:
        return MappedTrigger(
            spinnaker_type=trigger.type,
            harness_trigger_type=None,
            enabled=trigger.enabled,
            mapped=False,
            extracted_fields=dict(trigger.config),
            notes=[f"Trigger type '{trigger.type}' has no entry in TRIGGER_MAPPINGS."],
        )

    return MappedTrigger(
        spinnaker_type=trigger.type,
        harness_trigger_type=spec.harness_trigger_type,
        enabled=trigger.enabled,
        mapped=True,
        extracted_fields=_extract_hinted_fields(trigger.config, spec.field_hints),
        notes=list(spec.notes),
    )


def map_pipeline_stages(
    parsed: ParsedPipeline | Mapping[str, Any],
) -> MappedPipelinePlan:
    """Map all stages and triggers in a ParsedPipeline to Harness equivalents."""
    pipeline = (
        parsed if isinstance(parsed, ParsedPipeline) else ParsedPipeline.model_validate(parsed)
    )

    mapped_stages: list[MappedStage] = []
    unmapped_stages: list[UnmappedStage] = []
    review_reasons: list[str] = []
    seen_queries: dict[str, None] = {}

    if pipeline.stages:
        seen_queries.setdefault("Harness CD pipeline top-level YAML schema stages variables", None)

    for stage in pipeline.stages:
        spec = get_stage_mapping(stage.type)
        if spec is None:
            reason = f"Stage '{stage.name}' ({stage.ref_id}) has unmapped Spinnaker type '{stage.type}'."
            unmapped_stages.append(
                UnmappedStage(
                    ref_id=stage.ref_id,
                    name=stage.name,
                    spinnaker_type=stage.type,
                    requisite_stage_ref_ids=list(stage.requisite_stage_ref_ids),
                    config_keys=sorted(stage.config.keys()),
                    reason=reason,
                )
            )
            review_reasons.append(reason)
            continue

        mapped = _map_single_stage(stage, spec)
        mapped_stages.append(mapped)
        review_reasons.extend(mapped.review_reasons)
        for query in mapped.retrieval_queries:
            seen_queries.setdefault(query, None)

    mapped_triggers = [_map_single_trigger(t) for t in pipeline.triggers]
    for trigger in mapped_triggers:
        if not trigger.mapped:
            review_reasons.append(
                f"Trigger type '{trigger.spinnaker_type}' is unmapped and requires manual setup."
            )

    total_stages = len(pipeline.stages)
    if total_stages == 0:
        mapping_confidence = 0.0
        review_reasons.append("Pipeline contains no stages to convert.")
    else:
        mapped_sum = sum(s.confidence for s in mapped_stages)
        mapping_confidence = round(mapped_sum / total_stages, 2)

    needs_human_review = bool(unmapped_stages) or any(
        not t.mapped for t in mapped_triggers
    ) or any(
        not tr.auto_translated
        for stage in mapped_stages
        for tr in stage.spel_translations
    ) or total_stages == 0

    return MappedPipelinePlan(
        pipeline_name=pipeline.name,
        application=pipeline.application,
        mapped_stages=mapped_stages,
        unmapped_stages=unmapped_stages,
        mapped_triggers=mapped_triggers,
        execution_layers=[list(layer) for layer in pipeline.execution_layers],
        retrieval_queries=list(seen_queries.keys()),
        mapping_confidence=mapping_confidence,
        needs_human_review=needs_human_review,
        review_reasons=review_reasons,
    )


def map_node(state: Mapping[str, Any]) -> dict[str, Any]:
    """LangGraph-compatible node that maps `parsed_pipeline` in workflow state."""
    parsed_pipeline = state.get("parsed_pipeline")
    if parsed_pipeline is None:
        return {
            "mapped_plan": None,
            "map_error": "Missing 'parsed_pipeline' in workflow state.",
        }

    plan = map_pipeline_stages(parsed_pipeline)
    return {
        "mapped_plan": plan.model_dump(),
        "map_error": None,
        "unmapped_stages": [s.model_dump() for s in plan.unmapped_stages],
        "needs_human_review": plan.needs_human_review,
        "retrieval_queries": plan.retrieval_queries,
    }
