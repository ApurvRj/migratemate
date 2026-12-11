"""Project overview, architecture metadata, and Mermaid diagrams from flow.md."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from app.mappings import STAGE_MAPPINGS, TRIGGER_MAPPINGS

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FLOW_MD_PATH = PROJECT_ROOT / "flow.md"

_MERMAID_BLOCK_RE = re.compile(r"```mermaid\s*\n(.*?)\n```", re.DOTALL)


def load_flow_markdown() -> str:
    """Read flow.md contents if present."""
    if FLOW_MD_PATH.exists():
        return FLOW_MD_PATH.read_text(encoding="utf-8")
    return ""


def extract_mermaid_diagrams(markdown_text: str | None = None) -> list[str]:
    """Extract Mermaid diagram blocks in document order."""
    text = markdown_text if markdown_text is not None else load_flow_markdown()
    return [m.strip() for m in _MERMAID_BLOCK_RE.findall(text)]


def get_project_info(*, docs_count: int | None = None) -> dict[str, Any]:
    """Return structured project, architecture, workflow, and diagram metadata."""
    flow_md = load_flow_markdown()
    diagrams = extract_mermaid_diagrams(flow_md)

    return {
        "name": "MigrateMate",
        "version": "0.1.0",
        "tagline": "Agentic Spinnaker-to-Harness CD pipeline converter with RAG, repair loop, and confidence gating.",
        "tech_stack": {
            "orchestration": "LangGraph",
            "llm": "Google Gemini (gemini-3.5-flash-lite with deterministic offline fallback)",
            "embeddings": "Google Gemini (gemini-embedding-001, 384-d) with hash fallback",
            "vector_store": "Supabase PostgreSQL + pgvector (SQLite fallback)",
            "validation": "PyYAML + jsonschema (Draft202012) + semantic lints",
            "api": "FastAPI",
            "ui": "Streamlit",
        },
        "workflow_nodes": [
            {"step": 1, "node": "parse", "role": "Parse JSON, extract triggers/params/SpEL, compute topological execution_layers"},
            {"step": 2, "node": "map", "role": "Map 13 Spinnaker stage types & 5 triggers; translate simple SpEL; flag unmapped stages"},
            {"step": 3, "node": "retrieve", "role": "Query pgvector for relevant Harness docs & YAML templates"},
            {"step": 4, "node": "generate", "role": "Synthesize Harness CD YAML grounded in retrieved docs"},
            {"step": 5, "node": "validate", "role": "Check YAML syntax, JSON Schema, unique IDs, execution.steps, and leftover SpEL"},
            {"step": 6, "node": "repair", "role": "Feed validation errors back to LLM and retry up to MAX_REPAIR_ATTEMPTS"},
            {"step": 7, "node": "gate", "role": "Compute confidence breakdown and route to converted, needs_review, or failed"},
        ],
        "capabilities": {
            "supported_stage_types": sorted(STAGE_MAPPINGS.keys()),
            "supported_trigger_types": sorted(TRIGGER_MAPPINGS.keys()),
            "indexed_doc_chunks": docs_count,
            "batch_conversion": True,
            "template_extraction": True,
        },
        "endpoints": [
            {"method": "GET", "path": "/info", "description": "Project architecture, workflow nodes, diagrams, and endpoints"},
            {"method": "GET", "path": "/info/flow", "description": "Architecture & flowchart documentation (flow.md)"},
            {"method": "GET", "path": "/health", "description": "Service and vector store readiness check"},
            {"method": "GET", "path": "/mappings", "description": "Supported Spinnaker-to-Harness stage and trigger mappings"},
            {"method": "POST", "path": "/convert", "description": "Convert a single Spinnaker pipeline JSON"},
            {"method": "POST", "path": "/convert/batch", "description": "Batch-convert pipelines with optional template extraction"},
        ],
        "diagrams": {
            "count": len(diagrams),
            "mermaid": diagrams,
        },
        "flow_markdown": flow_md,
    }
