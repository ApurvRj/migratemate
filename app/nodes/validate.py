"""Validator node: YAML syntax, JSON Schema, and Harness semantic lint checks."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

import yaml
from jsonschema import Draft202012Validator

from app.nodes.parse import extract_spel_expressions
from app.schemas import ValidationResult

_IDENTIFIER_PATTERN = r"^[a-zA-Z_][0-9a-zA-Z_]*$"
_IDENTIFIER_RE = re.compile(_IDENTIFIER_PATTERN)
_SIMPLE_SPEL_RE = re.compile(
    r"^\$\{\s*(?:parameters|trigger|execution\['trigger'\])\.[A-Za-z0-9_.-]+\s*\}$"
)

_STAGE_ITEM_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["stage"],
    "properties": {
        "stage": {
            "type": "object",
            "required": ["name", "identifier", "type", "spec"],
            "properties": {
                "name": {"type": "string", "minLength": 1},
                "identifier": {"type": "string", "pattern": _IDENTIFIER_PATTERN},
                "type": {
                    "type": "string",
                    "enum": ["Deployment", "Approval", "Custom", "Pipeline", "CI"],
                },
                "spec": {"type": "object"},
            },
        }
    },
    "additionalProperties": True,
}

HARNESS_PIPELINE_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "required": ["pipeline"],
    "properties": {
        "pipeline": {
            "type": "object",
            "required": ["name", "identifier", "projectIdentifier", "orgIdentifier", "stages"],
            "properties": {
                "name": {"type": "string", "minLength": 1},
                "identifier": {"type": "string", "pattern": _IDENTIFIER_PATTERN},
                "projectIdentifier": {"type": "string", "pattern": _IDENTIFIER_PATTERN},
                "orgIdentifier": {"type": "string", "pattern": _IDENTIFIER_PATTERN},
                "description": {"type": "string"},
                "variables": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["name", "type"],
                        "properties": {
                            "name": {"type": "string", "minLength": 1},
                            "type": {"type": "string", "enum": ["String", "Number", "Secret"]},
                            "default": {},
                            "required": {"type": "boolean"},
                            "allowedValues": {},
                        },
                    },
                },
                "stages": {
                    "type": "array",
                    "minItems": 1,
                    "items": {
                        "oneOf": [
                            _STAGE_ITEM_SCHEMA,
                            {
                                "type": "object",
                                "required": ["parallel"],
                                "properties": {
                                    "parallel": {
                                        "type": "array",
                                        "minItems": 1,
                                        "items": _STAGE_ITEM_SCHEMA,
                                    }
                                },
                                "additionalProperties": True,
                            },
                        ]
                    },
                },
            },
            "additionalProperties": True,
        }
    },
    "additionalProperties": True,
}

_VALIDATOR = Draft202012Validator(HARNESS_PIPELINE_SCHEMA)


def _iter_stage_dicts(stages: list[Any]) -> list[dict[str, Any]]:
    """Flatten sequential and parallel Harness stage entries."""
    flattened: list[dict[str, Any]] = []
    for entry in stages:
        if not isinstance(entry, Mapping):
            continue
        if "stage" in entry and isinstance(entry["stage"], Mapping):
            flattened.append(dict(entry["stage"]))
        elif "parallel" in entry and isinstance(entry["parallel"], list):
            for nested in entry["parallel"]:
                if isinstance(nested, Mapping) and isinstance(nested.get("stage"), Mapping):
                    flattened.append(dict(nested["stage"]))
    return flattened


def validate_harness_yaml(yaml_text: str) -> ValidationResult:
    """Validate generated Harness CD YAML against JSON Schema and semantic lints."""
    if not yaml_text or not yaml_text.strip():
        return ValidationResult(valid=False, errors=["Generated YAML is empty."])

    try:
        doc = yaml.safe_load(yaml_text)
    except yaml.YAMLError as exc:
        return ValidationResult(valid=False, errors=[f"Invalid YAML syntax: {exc}"])

    if not isinstance(doc, Mapping):
        return ValidationResult(
            valid=False,
            errors=["Harness YAML root must be a mapping containing 'pipeline'."],
        )

    errors: list[str] = []
    warnings: list[str] = []

    for schema_err in sorted(_VALIDATOR.iter_errors(doc), key=lambda e: list(e.path)):
        path = ".".join(str(p) for p in schema_err.path) or "<root>"
        errors.append(f"Schema error at '{path}': {schema_err.message}")

    pipeline = doc.get("pipeline")
    stages_raw = pipeline.get("stages") if isinstance(pipeline, Mapping) else None
    stage_dicts = _iter_stage_dicts(stages_raw) if isinstance(stages_raw, list) else []

    seen_stage_ids: set[str] = set()
    step_types: list[str] = []

    for stage in stage_dicts:
        stage_id = str(stage.get("identifier") or "")
        if stage_id:
            if stage_id in seen_stage_ids:
                errors.append(f"Duplicate stage identifier '{stage_id}'.")
            seen_stage_ids.add(stage_id)

        stage_type = stage.get("type")
        spec = stage.get("spec") if isinstance(stage.get("spec"), Mapping) else {}
        if stage_type in {"Deployment", "Approval", "Custom"}:
            execution = spec.get("execution")
            steps = execution.get("steps") if isinstance(execution, Mapping) else None
            if not isinstance(steps, list) or not steps:
                errors.append(
                    f"Stage '{stage_id or stage.get('name')}' of type '{stage_type}' "
                    "must define a non-empty 'spec.execution.steps' list."
                )
                continue

            stage_step_types: list[str] = []
            for idx, step_wrapper in enumerate(steps):
                step = step_wrapper.get("step") if isinstance(step_wrapper, Mapping) else None
                if not isinstance(step, Mapping):
                    errors.append(
                        f"Stage '{stage_id}' step[{idx}] must be a mapping with a 'step' key."
                    )
                    continue
                step_id = str(step.get("identifier") or "")
                if not _IDENTIFIER_RE.match(step_id):
                    errors.append(
                        f"Stage '{stage_id}' step[{idx}] has invalid identifier '{step_id}'."
                    )
                step_type = str(step.get("type") or "")
                if not step_type:
                    errors.append(f"Stage '{stage_id}' step[{idx}] is missing 'type'.")
                else:
                    stage_step_types.append(step_type)
                    step_types.append(step_type)

            if stage_type == "Approval" and "HarnessApproval" not in stage_step_types:
                errors.append(
                    f"Approval stage '{stage_id}' must include a 'HarnessApproval' step."
                )

    for expr in extract_spel_expressions(doc):
        if _SIMPLE_SPEL_RE.match(expr):
            errors.append(f"Untranslated simple SpEL expression left in YAML: {expr}")
        else:
            warnings.append(f"Complex SpEL expression remains for human review: {expr}")

    return ValidationResult(
        valid=not errors,
        errors=errors,
        warnings=warnings,
        stage_count=len(stage_dicts),
        step_types=step_types,
    )


def validate_node(state: Mapping[str, Any]) -> dict[str, Any]:
    """LangGraph-compatible node that validates `harness_yaml`."""
    yaml_text = str(state.get("harness_yaml") or "")
    result = validate_harness_yaml(yaml_text)
    return {
        "validation_result": result.model_dump(),
        "schema_valid": result.valid,
        "validation_errors": result.errors,
        "validation_warnings": result.warnings,
    }
