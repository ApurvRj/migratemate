"""Confidence gate and conversion report builder node."""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any

from app.schemas import (
    ConfidenceBreakdown,
    ConversionReport,
    MappedPipelinePlan,
    StageConversionSummary,
)

DEFAULT_CONFIDENCE_THRESHOLD = 0.75


def _dedupe(items: list[str]) -> list[str]:
    seen: dict[str, None] = {}
    for item in items:
        if item:
            seen.setdefault(item, None)
    return list(seen.keys())


def build_conversion_report(
    state: Mapping[str, Any],
    *,
    confidence_threshold: float | None = None,
) -> ConversionReport:
    """Compute confidence, evaluate human-review gate, and assemble ConversionReport."""
    threshold = (
        confidence_threshold
        if confidence_threshold is not None
        else float(os.getenv("CONFIDENCE_THRESHOLD", str(DEFAULT_CONFIDENCE_THRESHOLD)))
    )

    parse_error = state.get("parse_error")
    map_error = state.get("map_error")
    if parse_error or map_error:
        err_msg = str(parse_error or map_error)
        return ConversionReport(
            status="failed",
            schema_valid=False,
            repairs_needed=0,
            confidence=0.0,
            needs_human_review=True,
            review_reasons=[err_msg],
            warnings=list(state.get("parse_warnings") or []),
            validation_errors=[err_msg],
            confidence_breakdown=ConfidenceBreakdown(threshold=threshold),
            harness_yaml="",
        )

    raw_plan = state.get("mapped_plan")
    if raw_plan is None:
        return ConversionReport(
            status="failed",
            schema_valid=False,
            confidence=0.0,
            needs_human_review=True,
            review_reasons=["Missing mapped pipeline plan."],
            validation_errors=["Missing mapped pipeline plan."],
            confidence_breakdown=ConfidenceBreakdown(threshold=threshold),
        )

    plan = (
        raw_plan
        if isinstance(raw_plan, MappedPipelinePlan)
        else MappedPipelinePlan.model_validate(raw_plan)
    )
    schema_valid = bool(state.get("schema_valid", False))
    repairs_needed = int(state.get("repair_attempts", 0))
    retrieved_docs = list(state.get("retrieved_docs") or [])
    parse_warnings = list(state.get("parse_warnings") or [])
    validation_errors = list(state.get("validation_errors") or [])
    validation_warnings = list(state.get("validation_warnings") or [])
    harness_yaml = str(state.get("harness_yaml") or "")

    total_stages = len(plan.mapped_stages) + len(plan.unmapped_stages)
    retrieval_coverage = 1.0 if retrieved_docs or total_stages == 0 else 0.7
    repair_penalty = round(min(0.24, 0.08 * repairs_needed), 2)
    warning_penalty = round(min(0.20, 0.05 * len(validation_warnings)), 2)

    raw_score = 0.85 * plan.mapping_confidence + 0.15 * retrieval_coverage
    raw_score -= repair_penalty + warning_penalty

    if not schema_valid:
        raw_score = min(raw_score, 0.40)
    if plan.unmapped_stages:
        raw_score = min(raw_score, 0.65)
    if total_stages == 0:
        raw_score = 0.0

    final_confidence = round(max(0.0, min(1.0, raw_score)), 2)

    review_reasons = list(plan.review_reasons)
    if not schema_valid:
        review_reasons.append(
            f"Generated Harness YAML failed schema/lint validation ({len(validation_errors)} error(s))."
        )
    if validation_warnings:
        review_reasons.extend(validation_warnings)
    if final_confidence < threshold:
        review_reasons.append(
            f"Confidence {final_confidence:.2f} is below review threshold {threshold:.2f}."
        )
    if repairs_needed > 0 and schema_valid:
        review_reasons.append(
            f"Required {repairs_needed} automated repair iteration(s); verify repaired YAML."
        )

    review_reasons = _dedupe(review_reasons)
    needs_human_review = (
        plan.needs_human_review
        or not schema_valid
        or final_confidence < threshold
        or bool(validation_warnings)
    )

    if not schema_valid:
        status = "failed"
    elif needs_human_review:
        status = "needs_review"
    else:
        status = "converted"

    stage_summaries: list[StageConversionSummary] = [
        StageConversionSummary(
            ref_id=s.ref_id,
            name=s.name,
            spinnaker_type=s.spinnaker_type,
            mapped=True,
            harness_stage_type=s.harness_stage_type,
            harness_step_type=s.harness_step_type,
            confidence=s.confidence,
            review_reasons=list(s.review_reasons),
        )
        for s in plan.mapped_stages
    ]
    stage_summaries.extend(
        StageConversionSummary(
            ref_id=u.ref_id,
            name=u.name,
            spinnaker_type=u.spinnaker_type,
            mapped=False,
            confidence=0.0,
            review_reasons=[u.reason],
        )
        for u in plan.unmapped_stages
    )

    return ConversionReport(
        status=status,
        pipeline_name=plan.pipeline_name,
        application=plan.application,
        schema_valid=schema_valid,
        repairs_needed=repairs_needed,
        confidence=final_confidence,
        needs_human_review=needs_human_review,
        unmapped_stages=[f"{u.name} ({u.spinnaker_type})" for u in plan.unmapped_stages],
        review_reasons=review_reasons,
        warnings=_dedupe(parse_warnings + validation_warnings),
        validation_errors=validation_errors,
        stage_summaries=stage_summaries,
        confidence_breakdown=ConfidenceBreakdown(
            mapping_confidence=plan.mapping_confidence,
            retrieval_coverage=retrieval_coverage,
            repair_penalty=repair_penalty,
            warning_penalty=warning_penalty,
            final_confidence=final_confidence,
            threshold=threshold,
        ),
        harness_yaml=harness_yaml,
    )


def gate_node(state: Mapping[str, Any]) -> dict[str, Any]:
    """LangGraph-compatible node that evaluates confidence and builds ConversionReport."""
    report = build_conversion_report(
        state,
        confidence_threshold=state.get("confidence_threshold"),
    )
    return {
        "conversion_report": report.model_dump(),
        "status": report.status,
        "confidence": report.confidence,
        "needs_human_review": report.needs_human_review,
    }
