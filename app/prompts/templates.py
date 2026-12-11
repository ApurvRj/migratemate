"""System, generation, and repair prompt templates for Harness CD YAML synthesis."""

from __future__ import annotations

import json
from collections.abc import Sequence

from app.schemas import MappedPipelinePlan, ParsedPipeline, RetrievedDoc

SYSTEM_PROMPT = """You are MigrateMate, an expert DevOps migration engineer converting Spinnaker pipeline JSON into valid Harness CD YAML.

Rules:
1. Output ONLY valid Harness CD YAML under a top-level `pipeline:` key. Do not include prose outside YAML.
2. Follow the retrieved Harness documentation and schema conventions closely.
3. Preserve stage execution order and wrap parallel wave stages inside `- parallel:` blocks.
4. Use valid Harness identifiers (`[a-zA-Z_][0-9a-zA-Z_]*`) for `identifier`, `projectIdentifier`, and `orgIdentifier`.
5. Convert Spinnaker `${ parameters.<name> }` to `<+pipeline.variables.<name>>` and `${ trigger.<prop> }` to `<+trigger.<prop>>`.
6. For unmapped stages or complex SpEL expressions that cannot be safely translated, emit a `Wait` or placeholder step with a `# REVIEW:` comment rather than inventing unsupported Harness fields.
"""


def _format_retrieved_docs(docs: Sequence[RetrievedDoc]) -> str:
    if not docs:
        return "(No retrieved documentation chunks provided.)"
    blocks = []
    for i, doc in enumerate(docs, start=1):
        blocks.append(f"--- Doc {i}: {doc.title} :: {doc.section} (score={doc.score}) ---\n{doc.content}")
    return "\n\n".join(blocks)


def build_generation_prompt(
    parsed: ParsedPipeline,
    plan: MappedPipelinePlan,
    docs: Sequence[RetrievedDoc],
) -> str:
    """Build the task prompt for initial Harness CD YAML generation."""
    summary = {
        "pipeline_name": parsed.name,
        "application": parsed.application,
        "description": parsed.description,
        "parameters": [p.model_dump(exclude={"raw"}) for p in parsed.parameters],
        "triggers": [t.model_dump() for t in plan.mapped_triggers],
        "execution_layers": plan.execution_layers,
        "mapped_stages": [s.model_dump() for s in plan.mapped_stages],
        "unmapped_stages": [u.model_dump() for u in plan.unmapped_stages],
    }
    return (
        "Convert the following mapped Spinnaker pipeline into Harness CD YAML.\n\n"
        f"## Retrieved Harness Reference Docs\n{_format_retrieved_docs(docs)}\n\n"
        f"## Parsed & Mapped Pipeline Plan\n```json\n{json.dumps(summary, indent=2)}\n```\n\n"
        "Return ONLY the Harness CD YAML document."
    )


def build_repair_prompt(
    previous_yaml: str,
    errors: Sequence[str],
    docs: Sequence[RetrievedDoc],
) -> str:
    """Build the repair prompt feeding validation errors back to the LLM."""
    error_lines = "\n".join(f"- {err}" for err in errors)
    return (
        "The generated Harness CD YAML failed validation. Fix every error below while preserving all mapped stages and variables.\n\n"
        f"## Validation Errors\n{error_lines}\n\n"
        f"## Reference Docs\n{_format_retrieved_docs(docs)}\n\n"
        f"## Previous YAML\n```yaml\n{previous_yaml}\n```\n\n"
        "Return ONLY the corrected Harness CD YAML document."
    )
