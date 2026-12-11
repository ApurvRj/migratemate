"""LangGraph workflow orchestrating parse -> map -> retrieve -> generate -> validate/repair."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from app.llm import YAMLGeneratorClient
from app.nodes.gate import gate_node
from app.nodes.generate import generate_node
from app.nodes.map import map_node
from app.nodes.parse import parse_node
from app.nodes.repair import repair_node
from app.nodes.retrieve import retrieve_node
from app.nodes.validate import validate_node
from app.rag import EmbeddingProvider, VectorStore


class MigrationState(TypedDict, total=False):
    """Shared state passed between MigrateMate LangGraph nodes."""

    # Inputs & dependencies
    raw_pipeline: str | Path | Mapping[str, Any]
    max_repairs: int
    confidence_threshold: float | None
    vector_store: VectorStore | None
    embedder: EmbeddingProvider | None
    llm_client: YAMLGeneratorClient | None

    # Parse
    parsed_pipeline: dict[str, Any] | None
    parse_error: str | None
    parse_warnings: list[str]

    # Map
    mapped_plan: dict[str, Any] | None
    map_error: str | None
    unmapped_stages: list[dict[str, Any]]
    needs_human_review: bool
    retrieval_queries: list[str]

    # Retrieve
    retrieved_docs: list[dict[str, Any]]
    retrieve_error: str | None

    # Generate, Validate & Repair
    harness_yaml: str
    generate_error: str | None
    validation_result: dict[str, Any] | None
    schema_valid: bool
    validation_errors: list[str]
    validation_warnings: list[str]
    repair_attempts: int
    repair_error: str | None

    # Gate & Report
    conversion_report: dict[str, Any] | None
    status: str
    confidence: float


def _route_after_parse(state: MigrationState) -> str:
    if state.get("parse_error"):
        return "gate"
    return "map"


def _route_after_validate(state: MigrationState) -> str:
    if state.get("schema_valid"):
        return "gate"
    max_repairs = int(state.get("max_repairs", os.getenv("MAX_REPAIR_ATTEMPTS", "3")))
    attempts = int(state.get("repair_attempts", 0))
    if attempts < max_repairs:
        return "repair"
    return "gate"


def build_migration_graph():
    """Construct and compile the MigrateMate LangGraph workflow."""
    graph = StateGraph(MigrationState)

    graph.add_node("parse", parse_node)
    graph.add_node("map", map_node)
    graph.add_node("retrieve", retrieve_node)
    graph.add_node("generate", generate_node)
    graph.add_node("validate", validate_node)
    graph.add_node("repair", repair_node)
    graph.add_node("gate", gate_node)

    graph.add_edge(START, "parse")
    graph.add_conditional_edges("parse", _route_after_parse, {"map": "map", "gate": "gate"})
    graph.add_edge("map", "retrieve")
    graph.add_edge("retrieve", "generate")
    graph.add_edge("generate", "validate")
    graph.add_conditional_edges(
        "validate",
        _route_after_validate,
        {"repair": "repair", "gate": "gate"},
    )
    graph.add_edge("repair", "validate")
    graph.add_edge("gate", END)

    return graph.compile()


def run_migration(
    raw_pipeline: str | Path | Mapping[str, Any],
    *,
    max_repairs: int | None = None,
    confidence_threshold: float | None = None,
    vector_store: VectorStore | None = None,
    embedder: EmbeddingProvider | None = None,
    llm_client: YAMLGeneratorClient | None = None,
) -> MigrationState:
    """Execute the full MigrateMate LangGraph workflow for a Spinnaker pipeline."""
    app = build_migration_graph()
    resolved_max_repairs = (
        max_repairs
        if max_repairs is not None
        else int(os.getenv("MAX_REPAIR_ATTEMPTS", "3"))
    )
    initial_state: MigrationState = {
        "raw_pipeline": raw_pipeline,
        "max_repairs": resolved_max_repairs,
        "confidence_threshold": confidence_threshold,
        "vector_store": vector_store,
        "embedder": embedder,
        "llm_client": llm_client,
        "repair_attempts": 0,
    }
    return app.invoke(initial_state)
