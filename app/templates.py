"""Extract reusable Harness Step Templates across converted pipelines."""

from __future__ import annotations

import copy
from collections import defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml

from app.llm import to_harness_identifier
from app.schemas import ExtractedTemplate, TemplateExtractionReport


def _iter_stage_entries(pipeline_doc: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Return mutable references to all `stage` dicts inside a parsed Harness YAML."""
    pipeline = pipeline_doc.get("pipeline")
    if not isinstance(pipeline, dict):
        return []
    stages = pipeline.get("stages")
    if not isinstance(stages, list):
        return []

    refs: list[dict[str, Any]] = []
    for entry in stages:
        if not isinstance(entry, dict):
            continue
        if isinstance(entry.get("stage"), dict):
            refs.append(entry["stage"])
        elif isinstance(entry.get("parallel"), list):
            for nested in entry["parallel"]:
                if isinstance(nested, dict) and isinstance(nested.get("stage"), dict):
                    refs.append(nested["stage"])
    return refs


def _build_template_spec(
    step_type: str,
    step_occurrences: list[dict[str, Any]],
) -> tuple[dict[str, Any], list[str], dict[str, Any]]:
    """Compare `spec` across occurrences; keep constants and parameterize varying fields."""
    specs = [
        occ.get("spec") if isinstance(occ.get("spec"), dict) else {}
        for occ in step_occurrences
    ]
    all_keys: list[str] = []
    seen_keys: set[str] = set()
    for spec in specs:
        for key in spec:
            if key not in seen_keys:
                seen_keys.add(key)
                all_keys.append(key)

    template_spec: dict[str, Any] = {}
    varying_fields: list[str] = []
    timeouts = {str(occ.get("timeout") or "10m") for occ in step_occurrences}
    common_timeout = next(iter(timeouts)) if len(timeouts) == 1 else "<+input>"

    for key in all_keys:
        values = [spec.get(key) for spec in specs]
        first = values[0]
        if all(val == first for val in values[1:]):
            template_spec[key] = copy.deepcopy(first)
        else:
            varying_fields.append(key)
            template_spec[key] = "<+input>"

    return (
        {
            "type": step_type,
            "timeout": common_timeout,
            "spec": template_spec,
        },
        varying_fields,
        {"common_timeout": common_timeout},
    )


def extract_common_templates(
    pipelines: Mapping[str, str] | Sequence[tuple[str, str]],
    *,
    min_occurrences: int = 2,
    project_identifier: str = "default_project",
    org_identifier: str = "default",
) -> TemplateExtractionReport:
    """Identify recurring Harness step patterns and rewrite pipelines to reference templates."""
    items = list(pipelines.items()) if isinstance(pipelines, Mapping) else list(pipelines)

    parsed_docs: dict[str, dict[str, Any]] = {}
    # Group by (stage_type, step_type) -> list of (pipeline_key, step_dict)
    groups: dict[tuple[str, str], list[tuple[str, dict[str, Any]]]] = defaultdict(list)

    for key, yaml_text in items:
        if not yaml_text or not yaml_text.strip():
            continue
        try:
            doc = yaml.safe_load(yaml_text)
        except yaml.YAMLError:
            continue
        if not isinstance(doc, dict) or not isinstance(doc.get("pipeline"), dict):
            continue

        parsed_docs[key] = copy.deepcopy(doc)
        for stage in _iter_stage_entries(parsed_docs[key]):
            stage_type = str(stage.get("type") or "")
            spec = stage.get("spec")
            if not isinstance(spec, dict):
                continue
            execution = spec.get("execution")
            if not isinstance(execution, dict):
                continue
            steps = execution.get("steps")
            if not isinstance(steps, list):
                continue
            for wrapper in steps:
                if not isinstance(wrapper, dict) or not isinstance(wrapper.get("step"), dict):
                    continue
                step = wrapper["step"]
                step_type = str(step.get("type") or "")
                if step_type:
                    groups[(stage_type, step_type)].append((key, step))

    extracted_templates: list[ExtractedTemplate] = []
    used_tpl_ids: set[str] = set()

    for (stage_type, step_type), occurrences in sorted(groups.items()):
        distinct_pipelines = sorted({pipe_key for pipe_key, _ in occurrences})
        if len(distinct_pipelines) < min_occurrences:
            continue

        base_id = to_harness_identifier(f"tpl_{stage_type}_{step_type}".lower())
        tpl_id = base_id
        suffix = 2
        while tpl_id in used_tpl_ids:
            tpl_id = f"{base_id}_{suffix}"
            suffix += 1
        used_tpl_ids.add(tpl_id)

        step_dicts = [step for _, step in occurrences]
        tpl_spec_block, varying_fields, _ = _build_template_spec(step_type, step_dicts)

        template_doc = {
            "template": {
                "name": f"Reusable {step_type} Step ({stage_type})",
                "identifier": tpl_id,
                "versionLabel": "1.0",
                "type": "Step",
                "projectIdentifier": to_harness_identifier(project_identifier, "default_project"),
                "orgIdentifier": to_harness_identifier(org_identifier, "default"),
                "spec": tpl_spec_block,
            }
        }
        template_yaml = yaml.safe_dump(template_doc, sort_keys=False)

        # Rewrite matching steps across pipelines to reference the extracted template.
        for _, step in occurrences:
            orig_spec = step.get("spec") if isinstance(step.get("spec"), dict) else {}
            inputs_spec = {
                k: copy.deepcopy(orig_spec[k])
                for k in varying_fields
                if k in orig_spec
            }
            step_name = step.get("name", step_type)
            step_id = step.get("identifier", to_harness_identifier(step_name))
            step.clear()
            step["name"] = step_name
            step["identifier"] = step_id
            step["template"] = {
                "templateRef": tpl_id,
                "versionLabel": "1.0",
                "templateInputs": {
                    "type": step_type,
                    "spec": inputs_spec,
                },
            }

        extracted_templates.append(
            ExtractedTemplate(
                identifier=tpl_id,
                name=f"Reusable {step_type} Step ({stage_type})",
                stage_type=stage_type,
                step_type=step_type,
                occurrence_count=len(occurrences),
                pipelines=distinct_pipelines,
                varying_fields=varying_fields,
                template_yaml=template_yaml,
            )
        )

    rewritten = {
        key: yaml.safe_dump(doc, sort_keys=False)
        for key, doc in parsed_docs.items()
    }
    return TemplateExtractionReport(
        total_pipelines_scanned=len(parsed_docs),
        min_occurrences=min_occurrences,
        templates_extracted=len(extracted_templates),
        templates=extracted_templates,
        rewritten_pipelines=rewritten,
    )


def extract_templates_from_dir(
    yaml_dir: Path,
    *,
    output_dir: Path | None = None,
    min_occurrences: int = 2,
) -> TemplateExtractionReport:
    """Load converted Harness YAML files from `yaml_dir` and extract reusable templates."""
    if not yaml_dir.exists() or not yaml_dir.is_dir():
        raise FileNotFoundError(f"YAML directory not found: {yaml_dir}")

    pipelines = {
        path.name: path.read_text(encoding="utf-8")
        for path in sorted(yaml_dir.glob("*.yaml"))
    }
    report = extract_common_templates(pipelines, min_occurrences=min_occurrences)

    if output_dir is not None:
        templates_dir = output_dir / "templates"
        rewritten_dir = output_dir / "rewritten"
        templates_dir.mkdir(parents=True, exist_ok=True)
        rewritten_dir.mkdir(parents=True, exist_ok=True)

        for tpl in report.templates:
            (templates_dir / f"{tpl.identifier}.yaml").write_text(
                tpl.template_yaml,
                encoding="utf-8",
            )
        for filename, yaml_text in report.rewritten_pipelines.items():
            (rewritten_dir / filename).write_text(yaml_text, encoding="utf-8")
        (output_dir / "template_report.json").write_text(
            report.model_dump_json(indent=2),
            encoding="utf-8",
        )

    return report
