"""Spinnaker pipeline JSON parser and DAG analyzer."""

from __future__ import annotations

import json
from collections import deque
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from app.schemas import (
    ParsedPipeline,
    SpinnakerArtifact,
    SpinnakerParameter,
    SpinnakerStage,
    SpinnakerTrigger,
)

_COMMON_STAGE_KEYS = frozenset(
    {
        "refId",
        "name",
        "type",
        "requisiteStageRefIds",
        "comments",
        "stageEnabled",
        "failPipeline",
        "continuePipeline",
        "completeOtherBranchesThenFail",
        "expectedArtifactIds",
    }
)

_COMMON_TRIGGER_KEYS = frozenset({"type", "enabled", "expectedArtifactIds"})


class SpinnakerParseError(ValueError):
    """Raised when a Spinnaker pipeline JSON cannot be parsed into a valid DAG."""


def extract_spel_expressions(value: Any) -> list[str]:
    """Recursively extract unique SpEL `${...}` expressions in encounter order."""
    seen: dict[str, None] = {}

    def _scan_string(text: str) -> None:
        i = 0
        n = len(text)
        while i < n - 1:
            if text[i] == "$" and text[i + 1] == "{":
                expr, end_idx = _read_balanced_spel(text, i)
                if expr is not None:
                    seen.setdefault(expr, None)
                    i = end_idx
                    continue
            i += 1

    def _walk(node: Any) -> None:
        if isinstance(node, str):
            _scan_string(node)
        elif isinstance(node, Mapping):
            for v in node.values():
                _walk(v)
        elif isinstance(node, (list, tuple)):
            for item in node:
                _walk(item)

    _walk(value)
    return list(seen.keys())


def _read_balanced_spel(text: str, start: int) -> tuple[str | None, int]:
    """Read a balanced `${...}` expression starting at `start`."""
    depth = 0
    in_quote: str | None = None
    escaped = False
    i = start + 1  # points at '{'

    while i < len(text):
        ch = text[i]
        if escaped:
            escaped = False
        elif in_quote is not None:
            if ch == "\\":
                escaped = True
            elif ch == in_quote:
                in_quote = None
        else:
            if ch in ("'", '"'):
                in_quote = ch
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return text[start : i + 1], i + 1
        i += 1

    return None, start + 2


def _load_raw_pipeline(source: str | Path | Mapping[str, Any]) -> dict[str, Any]:
    """Load and validate that the raw pipeline input is a JSON object."""
    if isinstance(source, Path):
        if not source.exists():
            raise SpinnakerParseError(f"Pipeline file not found: {source}")
        try:
            text = source.read_text(encoding="utf-8")
        except OSError as exc:
            raise SpinnakerParseError(f"Failed to read pipeline file {source}: {exc}") from exc
        return _load_json_object(text)

    if isinstance(source, str):
        stripped = source.strip()
        if not stripped:
            raise SpinnakerParseError("Pipeline JSON input is empty.")
        # Treat path-like strings as file paths only when they do not start like JSON.
        if not stripped.startswith("{") and not stripped.startswith("["):
            path = Path(source)
            if path.exists() and path.is_file():
                return _load_raw_pipeline(path)
        return _load_json_object(stripped)

    if isinstance(source, Mapping):
        return dict(source)

    raise SpinnakerParseError(f"Unsupported pipeline source type: {type(source).__name__}")


def _load_json_object(text: str) -> dict[str, Any]:
    try:
        loaded = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SpinnakerParseError(f"Invalid JSON pipeline: {exc}") from exc
    if not isinstance(loaded, dict):
        raise SpinnakerParseError("Spinnaker pipeline root must be a JSON object.")
    return loaded


def _parse_parameters(raw_params: Any, warnings: list[str]) -> list[SpinnakerParameter]:
    if raw_params is None:
        return []
    if not isinstance(raw_params, list):
        raise SpinnakerParseError("'parameterConfig' must be a list.")

    parameters: list[SpinnakerParameter] = []
    for idx, item in enumerate(raw_params):
        if not isinstance(item, Mapping):
            raise SpinnakerParseError(f"Parameter at index {idx} must be an object.")
        name = str(item.get("name", "")).strip()
        if not name:
            warnings.append(f"Parameter at index {idx} is missing a 'name'.")
            name = f"unnamed_param_{idx}"

        raw_options = item.get("options") or []
        options: list[str] = []
        if isinstance(raw_options, list):
            for opt in raw_options:
                if isinstance(opt, Mapping) and "value" in opt:
                    options.append(str(opt["value"]))
                elif opt is not None:
                    options.append(str(opt))

        parameters.append(
            SpinnakerParameter(
                name=name,
                default=item.get("default"),
                description=str(item.get("description") or ""),
                required=bool(item.get("required", False)),
                has_options=bool(item.get("hasOptions", bool(options))),
                options=options,
                pinned=bool(item.get("pinned", False)),
                raw=dict(item),
            )
        )
    return parameters


def _parse_triggers(raw_triggers: Any, warnings: list[str]) -> list[SpinnakerTrigger]:
    if raw_triggers is None:
        return []
    if not isinstance(raw_triggers, list):
        raise SpinnakerParseError("'triggers' must be a list.")

    triggers: list[SpinnakerTrigger] = []
    for idx, item in enumerate(raw_triggers):
        if not isinstance(item, Mapping):
            raise SpinnakerParseError(f"Trigger at index {idx} must be an object.")
        trigger_type = str(item.get("type", "")).strip()
        if not trigger_type:
            warnings.append(f"Trigger at index {idx} is missing a 'type'.")
            trigger_type = "unknown"

        enabled = bool(item.get("enabled", True))
        if not enabled:
            warnings.append(f"Trigger '{trigger_type}' at index {idx} is disabled.")

        expected_ids = [str(eid) for eid in (item.get("expectedArtifactIds") or [])]
        config = {k: v for k, v in item.items() if k not in _COMMON_TRIGGER_KEYS}

        triggers.append(
            SpinnakerTrigger(
                type=trigger_type,
                enabled=enabled,
                expected_artifact_ids=expected_ids,
                config=config,
                spel_expressions=extract_spel_expressions(config),
            )
        )
    return triggers


def _parse_artifacts(raw_artifacts: Any) -> list[SpinnakerArtifact]:
    if raw_artifacts is None:
        return []
    if not isinstance(raw_artifacts, list):
        raise SpinnakerParseError("'expectedArtifacts' must be a list.")

    artifacts: list[SpinnakerArtifact] = []
    for idx, item in enumerate(raw_artifacts):
        if not isinstance(item, Mapping):
            raise SpinnakerParseError(f"Expected artifact at index {idx} must be an object.")
        artifacts.append(
            SpinnakerArtifact(
                id=str(item["id"]) if item.get("id") is not None else None,
                display_name=item.get("displayName"),
                match_artifact=dict(item.get("matchArtifact") or {}),
                default_artifact=dict(item.get("defaultArtifact") or {}),
                use_default_artifact=bool(item.get("useDefaultArtifact", False)),
                use_prior_artifact=bool(item.get("usePriorArtifact", False)),
                raw=dict(item),
            )
        )
    return artifacts


def _parse_stages(raw_stages: Any, warnings: list[str]) -> list[SpinnakerStage]:
    if raw_stages is None:
        return []
    if not isinstance(raw_stages, list):
        raise SpinnakerParseError("'stages' must be a list.")

    stages: list[SpinnakerStage] = []
    seen_ref_ids: set[str] = set()

    for idx, item in enumerate(raw_stages):
        if not isinstance(item, Mapping):
            raise SpinnakerParseError(f"Stage at index {idx} must be an object.")

        raw_ref = item.get("refId")
        if raw_ref is None or str(raw_ref).strip() == "":
            ref_id = str(idx + 1)
            warnings.append(f"Stage at index {idx} is missing 'refId'; assigned '{ref_id}'.")
        else:
            ref_id = str(raw_ref).strip()

        if ref_id in seen_ref_ids:
            raise SpinnakerParseError(f"Duplicate stage refId '{ref_id}' found in pipeline.")
        seen_ref_ids.add(ref_id)

        stage_type = str(item.get("type", "")).strip()
        if not stage_type:
            raise SpinnakerParseError(f"Stage '{ref_id}' is missing required 'type'.")

        stage_name = str(item.get("name") or "").strip()
        if not stage_name:
            stage_name = f"{stage_type} ({ref_id})"
            warnings.append(f"Stage '{ref_id}' is missing 'name'; defaulted to '{stage_name}'.")

        raw_reqs = item.get("requisiteStageRefIds") or []
        if not isinstance(raw_reqs, list):
            raise SpinnakerParseError(
                f"Stage '{ref_id}' field 'requisiteStageRefIds' must be a list."
            )
        req_ids = [str(r).strip() for r in raw_reqs if r is not None and str(r).strip() != ""]

        config = {k: v for k, v in item.items() if k not in _COMMON_STAGE_KEYS}
        spel_expressions = extract_spel_expressions(
            {"config": config, "stageEnabled": item.get("stageEnabled")}
        )

        stages.append(
            SpinnakerStage(
                ref_id=ref_id,
                name=stage_name,
                type=stage_type,
                requisite_stage_ref_ids=req_ids,
                comments=str(item.get("comments") or ""),
                stage_enabled=dict(item["stageEnabled"])
                if isinstance(item.get("stageEnabled"), Mapping)
                else None,
                fail_pipeline=bool(item.get("failPipeline", True)),
                continue_pipeline=bool(item.get("continuePipeline", False)),
                complete_other_branches_then_fail=bool(
                    item.get("completeOtherBranchesThenFail", False)
                ),
                expected_artifact_ids=[
                    str(eid) for eid in (item.get("expectedArtifactIds") or [])
                ],
                config=config,
                spel_expressions=spel_expressions,
            )
        )

    return stages


def _analyze_dag(
    stages: list[SpinnakerStage],
    warnings: list[str],
) -> tuple[list[list[str]], list[str], list[str]]:
    """Populate downstream links and compute topological execution layers."""
    if not stages:
        return [], [], []

    stage_by_id = {s.ref_id: s for s in stages}
    in_degree: dict[str, int] = {s.ref_id: 0 for s in stages}
    downstream: dict[str, list[str]] = {s.ref_id: [] for s in stages}

    for stage in stages:
        valid_reqs: list[str] = []
        for req_id in stage.requisite_stage_ref_ids:
            if req_id == stage.ref_id:
                raise SpinnakerParseError(f"Stage '{stage.ref_id}' depends on itself.")
            if req_id not in stage_by_id:
                warnings.append(
                    f"Stage '{stage.ref_id}' references unknown requisiteStageRefId '{req_id}'."
                )
                continue
            if req_id not in valid_reqs:
                valid_reqs.append(req_id)
                downstream[req_id].append(stage.ref_id)
                in_degree[stage.ref_id] += 1
        stage.requisite_stage_ref_ids = valid_reqs

    for stage in stages:
        stage.downstream_stage_ref_ids = downstream[stage.ref_id]

    root_stage_ids = [s.ref_id for s in stages if in_degree[s.ref_id] == 0]
    leaf_stage_ids = [s.ref_id for s in stages if not downstream[s.ref_id]]

    # Kahn's algorithm grouped by wave so parallel stages share an execution layer.
    layers: list[list[str]] = []
    queue: deque[str] = deque(root_stage_ids)
    visited_count = 0

    while queue:
        current_layer = list(queue)
        queue.clear()
        layers.append(current_layer)
        for stage_id in current_layer:
            visited_count += 1
            for child_id in downstream[stage_id]:
                in_degree[child_id] -= 1
                if in_degree[child_id] == 0:
                    queue.append(child_id)

    if visited_count != len(stages):
        cycled = [sid for sid, deg in in_degree.items() if deg > 0]
        raise SpinnakerParseError(
            f"Dependency cycle detected among stages: {', '.join(cycled)}."
        )

    return layers, root_stage_ids, leaf_stage_ids


def parse_spinnaker_pipeline(source: str | Path | Mapping[str, Any]) -> ParsedPipeline:
    """Parse a Spinnaker pipeline JSON into a normalized, DAG-ordered ParsedPipeline."""
    raw = _load_raw_pipeline(source)
    warnings: list[str] = []

    name = str(raw.get("name") or "").strip()
    if not name:
        name = "unnamed-pipeline"
        warnings.append("Pipeline is missing 'name'; defaulted to 'unnamed-pipeline'.")

    application = str(raw.get("application") or "").strip()
    if not application:
        warnings.append("Pipeline is missing 'application'.")

    parameters = _parse_parameters(raw.get("parameterConfig"), warnings)
    triggers = _parse_triggers(raw.get("triggers"), warnings)
    expected_artifacts = _parse_artifacts(raw.get("expectedArtifacts"))
    stages = _parse_stages(raw.get("stages"), warnings)

    if not stages:
        warnings.append("Pipeline contains no stages.")

    execution_layers, root_stage_ids, leaf_stage_ids = _analyze_dag(stages, warnings)

    raw_notifications = raw.get("notifications") or []
    notifications = [dict(n) for n in raw_notifications if isinstance(n, Mapping)]

    all_spel: dict[str, None] = {}
    for trigger in triggers:
        for expr in trigger.spel_expressions:
            all_spel.setdefault(expr, None)
    for stage in stages:
        for expr in stage.spel_expressions:
            all_spel.setdefault(expr, None)

    return ParsedPipeline(
        id=str(raw["id"]) if raw.get("id") is not None else None,
        name=name,
        application=application,
        description=str(raw.get("description") or ""),
        disabled=bool(raw.get("disabled", False)),
        keep_waiting_pipelines=bool(raw.get("keepWaitingPipelines", False)),
        limit_concurrent=bool(raw.get("limitConcurrent", True)),
        triggers=triggers,
        parameters=parameters,
        expected_artifacts=expected_artifacts,
        stages=stages,
        notifications=notifications,
        execution_layers=execution_layers,
        root_stage_ids=root_stage_ids,
        leaf_stage_ids=leaf_stage_ids,
        all_spel_expressions=list(all_spel.keys()),
        warnings=warnings,
    )


def parse_node(state: Mapping[str, Any]) -> dict[str, Any]:
    """LangGraph-compatible node that parses `raw_pipeline` in workflow state."""
    raw_pipeline = state.get("raw_pipeline")
    if raw_pipeline is None:
        return {
            "parsed_pipeline": None,
            "parse_error": "Missing 'raw_pipeline' in workflow state.",
            "parse_warnings": [],
        }

    try:
        parsed = parse_spinnaker_pipeline(raw_pipeline)
    except SpinnakerParseError as exc:
        return {
            "parsed_pipeline": None,
            "parse_error": str(exc),
            "parse_warnings": [],
        }

    return {
        "parsed_pipeline": parsed.model_dump(),
        "parse_error": None,
        "parse_warnings": parsed.warnings,
    }
