"""Repair node that feeds validation errors back to the LLM to fix Harness YAML."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.llm import YAMLGeneratorClient, get_yaml_client
from app.schemas import MappedPipelinePlan, ParsedPipeline, RetrievedDoc


def repair_harness_yaml(
    previous_yaml: str,
    errors: list[str],
    parsed: ParsedPipeline | Mapping[str, Any],
    plan: MappedPipelinePlan | Mapping[str, Any],
    docs: list[RetrievedDoc | Mapping[str, Any]],
    llm_client: YAMLGeneratorClient | None = None,
) -> str:
    """Repair invalid Harness CD YAML using validation error feedback."""
    resolved_parsed = (
        parsed if isinstance(parsed, ParsedPipeline) else ParsedPipeline.model_validate(parsed)
    )
    resolved_plan = (
        plan if isinstance(plan, MappedPipelinePlan) else MappedPipelinePlan.model_validate(plan)
    )
    resolved_docs = [
        d if isinstance(d, RetrievedDoc) else RetrievedDoc.model_validate(d) for d in docs
    ]
    client = llm_client or get_yaml_client()
    return client.repair(previous_yaml, errors, resolved_parsed, resolved_plan, resolved_docs)


def repair_node(state: Mapping[str, Any]) -> dict[str, Any]:
    """LangGraph-compatible node that repairs `harness_yaml` and increments repair count."""
    parsed_pipeline = state.get("parsed_pipeline")
    mapped_plan = state.get("mapped_plan")
    if parsed_pipeline is None or mapped_plan is None:
        return {
            "repair_error": "Missing 'parsed_pipeline' or 'mapped_plan' in workflow state.",
        }

    repaired = repair_harness_yaml(
        previous_yaml=str(state.get("harness_yaml") or ""),
        errors=list(state.get("validation_errors") or []),
        parsed=parsed_pipeline,
        plan=mapped_plan,
        docs=state.get("retrieved_docs") or [],
        llm_client=state.get("llm_client"),
    )
    attempts = int(state.get("repair_attempts", 0)) + 1
    return {
        "harness_yaml": repaired,
        "repair_attempts": attempts,
        "repair_error": None,
    }
