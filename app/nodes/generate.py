"""Generator node that synthesizes Harness CD YAML from mapped plan and retrieved docs."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.llm import YAMLGeneratorClient, get_yaml_client
from app.schemas import MappedPipelinePlan, ParsedPipeline, RetrievedDoc


def generate_harness_yaml(
    parsed: ParsedPipeline | Mapping[str, Any],
    plan: MappedPipelinePlan | Mapping[str, Any],
    docs: list[RetrievedDoc | Mapping[str, Any]],
    llm_client: YAMLGeneratorClient | None = None,
) -> str:
    """Generate Harness CD YAML using the configured LLM or deterministic client."""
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
    return client.generate(resolved_parsed, resolved_plan, resolved_docs)


def generate_node(state: Mapping[str, Any]) -> dict[str, Any]:
    """LangGraph-compatible node that generates `harness_yaml`."""
    parsed_pipeline = state.get("parsed_pipeline")
    mapped_plan = state.get("mapped_plan")
    if parsed_pipeline is None or mapped_plan is None:
        return {
            "harness_yaml": "",
            "generate_error": "Missing 'parsed_pipeline' or 'mapped_plan' in workflow state.",
        }

    yaml_text = generate_harness_yaml(
        parsed=parsed_pipeline,
        plan=mapped_plan,
        docs=state.get("retrieved_docs") or [],
        llm_client=state.get("llm_client"),
    )
    return {
        "harness_yaml": yaml_text,
        "generate_error": None,
        "repair_attempts": int(state.get("repair_attempts", 0)),
    }
