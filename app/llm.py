"""LLM clients (Gemini + deterministic fallback) for Harness YAML synthesis and repair."""

from __future__ import annotations

import os
import re
from collections.abc import Sequence
from typing import Any, Protocol

import yaml

from app.prompts import SYSTEM_PROMPT, build_generation_prompt, build_repair_prompt
from app.schemas import MappedPipelinePlan, MappedStage, ParsedPipeline, RetrievedDoc, UnmappedStage

DEFAULT_GEMINI_LLM_MODEL = "gemini-3.5-flash-lite"

_FENCE_RE = re.compile(r"^```(?:yaml|yml)?\s*\n(.*?)\n```\s*$", re.DOTALL | re.IGNORECASE)
_SIMPLE_PARAM_GLOBAL_RE = re.compile(r"\$\{\s*parameters\.([A-Za-z0-9_.-]+)\s*\}")
_SIMPLE_TRIGGER_GLOBAL_RE = re.compile(
    r"\$\{\s*(?:execution\['trigger'\]|trigger)\.([A-Za-z0-9_.-]+)\s*\}"
)


class YAMLGeneratorClient(Protocol):
    """Protocol for Harness YAML synthesis and error-driven repair."""

    def generate(
        self,
        parsed: ParsedPipeline,
        plan: MappedPipelinePlan,
        docs: Sequence[RetrievedDoc],
    ) -> str:
        """Generate initial Harness CD YAML."""

    def repair(
        self,
        previous_yaml: str,
        errors: Sequence[str],
        parsed: ParsedPipeline,
        plan: MappedPipelinePlan,
        docs: Sequence[RetrievedDoc],
    ) -> str:
        """Repair invalid Harness CD YAML using validator error messages."""


def strip_yaml_fences(text: str) -> str:
    """Remove optional ```yaml ... ``` markdown fences around model output."""
    stripped = text.strip()
    match = _FENCE_RE.match(stripped)
    if match:
        return match.group(1).strip() + "\n"
    return stripped + ("\n" if stripped else "")


def to_harness_identifier(name: str, fallback: str = "item") -> str:
    """Convert arbitrary pipeline/stage names into valid Harness `[a-zA-Z_][0-9a-zA-Z_]*` IDs."""
    cleaned = re.sub(r"[^0-9a-zA-Z_]+", "_", name.strip()).strip("_")
    if not cleaned:
        cleaned = fallback
    if cleaned[0].isdigit():
        cleaned = f"s_{cleaned}"
    return cleaned


def _translate_inline_spel(value: Any) -> Any:
    """Recursively replace simple SpEL `${ parameters.x }` / `${ trigger.x }` in strings."""
    if isinstance(value, str):
        updated = _SIMPLE_PARAM_GLOBAL_RE.sub(r"<+pipeline.variables.\1>", value)
        updated = _SIMPLE_TRIGGER_GLOBAL_RE.sub(r"<+trigger.\1>", updated)
        return updated
    if isinstance(value, list):
        return [_translate_inline_spel(v) for v in value]
    if isinstance(value, dict):
        return {k: _translate_inline_spel(v) for k, v in value.items()}
    return value


def _build_step_spec(stage: MappedStage, parsed: ParsedPipeline) -> dict[str, Any]:
    """Build a Harness step definition matching the mapped Harness step type."""
    step_id = to_harness_identifier(f"{stage.name}_step", fallback=f"step_{stage.ref_id}")
    fields = {k: _translate_inline_spel(v["value"]) for k, v in stage.extracted_fields.items()}
    step_type = stage.harness_step_type

    if step_type in {"K8sRollingDeploy", "K8sCanaryDeploy", "K8sBlueGreenDeploy", "Deploy"}:
        spec: dict[str, Any] = {"skipDryRun": False}
        if step_type == "K8sRollingDeploy":
            spec["pruningEnabled"] = False
        elif step_type == "K8sCanaryDeploy":
            spec["instanceSelection"] = {"type": "Count", "spec": {"count": 1}}
        return {
            "step": {
                "name": stage.name,
                "identifier": step_id,
                "type": step_type,
                "timeout": "10m",
                "spec": spec,
            }
        }

    if step_type == "HarnessApproval":
        msg = str(fields.get("instructions") or f"Approve {stage.name}")
        return {
            "step": {
                "name": stage.name,
                "identifier": step_id,
                "type": "HarnessApproval",
                "timeout": "1d",
                "spec": {
                    "approvalMessage": msg,
                    "includePipelineExecutionHistory": True,
                    "approvers": {
                        "userGroups": ["account._account_admin"],
                        "minimumCount": 1,
                        "disallowPipelineExecutor": False,
                    },
                    "approverInputs": [],
                },
            }
        }

    if step_type == "Verify":
        canary_cfg = fields.get("canaryConfig") or {}
        duration = str(canary_cfg.get("lifetimeDuration", "PT15M")).lower().lstrip("pt") or "15m"
        return {
            "step": {
                "name": stage.name,
                "identifier": step_id,
                "type": "Verify",
                "timeout": "15m",
                "spec": {
                    "isMultiServicesOrEnvs": False,
                    "type": "Canary",
                    "monitoredService": {"type": "Default", "spec": {}},
                    "spec": {
                        "sensitivity": "MEDIUM",
                        "duration": duration,
                    },
                },
            }
        }

    if step_type in {"K8sRollingRollback", "Rollback"}:
        return {
            "step": {
                "name": stage.name,
                "identifier": step_id,
                "type": step_type,
                "timeout": "10m",
                "spec": {"pruningEnabled": False},
            }
        }

    if step_type == "ShellScript":
        script_body = str(fields.get("command") or fields.get("scriptPath") or "echo 'TODO'")
        return {
            "step": {
                "name": stage.name,
                "identifier": step_id,
                "type": "ShellScript",
                "timeout": "10m",
                "spec": {
                    "shell": "Bash",
                    "executionTarget": {},
                    "source": {"type": "Inline", "spec": {"script": script_body}},
                    "environmentVariables": [],
                    "outputVariables": [],
                },
            }
        }

    if step_type == "Run":
        return {
            "step": {
                "name": stage.name,
                "identifier": step_id,
                "type": "Run",
                "timeout": "15m",
                "spec": {
                    "connectorRef": str(fields.get("account") or "docker_connector"),
                    "image": "alpine:latest",
                    "shell": "Sh",
                    "command": "echo 'Review migrated Run Job manifest'",
                },
            }
        }

    if step_type == "Http":
        payload = fields.get("payload")
        body = payload if isinstance(payload, str) else yaml.safe_dump(payload, sort_keys=False) if payload else ""
        return {
            "step": {
                "name": stage.name,
                "identifier": step_id,
                "type": "Http",
                "timeout": "2m",
                "spec": {
                    "url": str(fields.get("url") or "https://example.com/webhook"),
                    "method": str(fields.get("method") or "POST").upper(),
                    "headers": [],
                    "requestBody": body.strip(),
                },
            }
        }

    if step_type == "Wait":
        wait_seconds = fields.get("waitTime", 60)
        return {
            "step": {
                "name": stage.name,
                "identifier": step_id,
                "type": "Wait",
                "timeout": "1h",
                "spec": {"duration": f"{wait_seconds}s"},
            }
        }

    return {
        "step": {
            "name": stage.name,
            "identifier": step_id,
            "type": step_type,
            "timeout": "10m",
            "spec": fields,
        }
    }


def _build_stage_block(
    stage: MappedStage,
    parsed: ParsedPipeline,
    used_ids: set[str],
) -> dict[str, Any]:
    """Build a Harness stage block for a MappedStage."""
    base_id = to_harness_identifier(stage.name, fallback=f"stage_{stage.ref_id}")
    stage_id = base_id
    suffix = 2
    while stage_id in used_ids:
        stage_id = f"{base_id}_{suffix}"
        suffix += 1
    used_ids.add(stage_id)

    app_id = to_harness_identifier(parsed.application or "default_service", fallback="service")

    if stage.harness_stage_type == "Pipeline":
        fields = {k: v["value"] for k, v in stage.extracted_fields.items()}
        return {
            "stage": {
                "name": stage.name,
                "identifier": stage_id,
                "type": "Pipeline",
                "spec": {
                    "org": "default",
                    "project": to_harness_identifier(
                        str(fields.get("application") or parsed.application or "default_project")
                    ),
                    "pipeline": to_harness_identifier(str(fields.get("pipeline") or "child_pipeline")),
                    "inputSetReferences": [],
                },
            }
        }

    if stage.harness_stage_type == "Deployment":
        fields = {k: _translate_inline_spel(v["value"]) for k, v in stage.extracted_fields.items()}
        connector = to_harness_identifier(str(fields.get("account") or "k8s_connector"))
        namespace = str(fields.get("namespaceOverride") or fields.get("namespace") or "default")
        step = _build_step_spec(stage, parsed)
        return {
            "stage": {
                "name": stage.name,
                "identifier": stage_id,
                "type": "Deployment",
                "spec": {
                    "deploymentType": "Kubernetes",
                    "service": {"serviceRef": app_id},
                    "environment": {
                        "environmentRef": to_harness_identifier(namespace, fallback="env"),
                        "deployToAll": False,
                        "infrastructureDefinitions": [
                            {
                                "identifier": f"{connector}_infra",
                                "inputs": {
                                    "identifier": f"{connector}_infra",
                                    "type": "KubernetesDirect",
                                    "spec": {
                                        "connectorRef": connector,
                                        "namespace": namespace,
                                    },
                                },
                            }
                        ],
                    },
                    "execution": {
                        "steps": [step],
                        "rollbackSteps": [],
                    },
                },
            }
        }

    step = _build_step_spec(stage, parsed)
    return {
        "stage": {
            "name": stage.name,
            "identifier": stage_id,
            "type": stage.harness_stage_type,
            "spec": {
                "execution": {
                    "steps": [step],
                }
            },
        }
    }


def _build_unmapped_placeholder(stage: UnmappedStage, used_ids: set[str]) -> dict[str, Any]:
    """Emit a flagged Wait placeholder stage for an unmapped Spinnaker stage."""
    base_id = to_harness_identifier(stage.name, fallback=f"unmapped_{stage.ref_id}")
    stage_id = base_id
    suffix = 2
    while stage_id in used_ids:
        stage_id = f"{base_id}_{suffix}"
        suffix += 1
    used_ids.add(stage_id)

    return {
        "stage": {
            "name": f"{stage.name} (REVIEW: unmapped {stage.spinnaker_type})",
            "identifier": stage_id,
            "type": "Custom",
            "spec": {
                "execution": {
                    "steps": [
                        {
                            "step": {
                                "name": f"Manual Review Placeholder ({stage.spinnaker_type})",
                                "identifier": f"{stage_id}_review",
                                "type": "Wait",
                                "timeout": "1h",
                                "spec": {"duration": "1s"},
                            }
                        }
                    ]
                }
            },
        }
    }


class DeterministicYAMLClient:
    """Offline rule-based Harness YAML synthesizer and repair client."""

    def generate(
        self,
        parsed: ParsedPipeline,
        plan: MappedPipelinePlan,
        docs: Sequence[RetrievedDoc],
    ) -> str:
        mapped_by_id = {s.ref_id: s for s in plan.mapped_stages}
        unmapped_by_id = {s.ref_id: s for s in plan.unmapped_stages}
        used_ids: set[str] = set()

        stages_yaml: list[dict[str, Any]] = []
        layers = plan.execution_layers or [[s.ref_id] for s in parsed.stages]
        for layer in layers:
            layer_blocks: list[dict[str, Any]] = []
            for ref_id in layer:
                if ref_id in mapped_by_id:
                    layer_blocks.append(_build_stage_block(mapped_by_id[ref_id], parsed, used_ids))
                elif ref_id in unmapped_by_id:
                    layer_blocks.append(_build_unmapped_placeholder(unmapped_by_id[ref_id], used_ids))
            if len(layer_blocks) == 1:
                stages_yaml.append(layer_blocks[0])
            elif len(layer_blocks) > 1:
                stages_yaml.append({"parallel": layer_blocks})

        variables = []
        for param in parsed.parameters:
            var_entry: dict[str, Any] = {
                "name": param.name,
                "type": "String",
                "required": param.required,
            }
            if param.default is not None:
                var_entry["default"] = str(param.default)
            if param.options:
                var_entry["allowedValues"] = ", ".join(param.options)
            variables.append(var_entry)

        pipeline_doc: dict[str, Any] = {
            "pipeline": {
                "name": parsed.name,
                "identifier": to_harness_identifier(parsed.name, fallback="migrated_pipeline"),
                "projectIdentifier": to_harness_identifier(
                    parsed.application or "default_project", fallback="default_project"
                ),
                "orgIdentifier": "default",
                "description": parsed.description or f"Migrated from Spinnaker pipeline '{parsed.name}'",
                "variables": variables,
                "stages": stages_yaml,
            }
        }
        return yaml.safe_dump(pipeline_doc, sort_keys=False)

    def repair(
        self,
        previous_yaml: str,
        errors: Sequence[str],
        parsed: ParsedPipeline,
        plan: MappedPipelinePlan,
        docs: Sequence[RetrievedDoc],
    ) -> str:
        """Attempt surgical YAML repairs first, falling back to full regeneration if needed."""
        cleaned = strip_yaml_fences(previous_yaml)
        cleaned = _translate_inline_spel(cleaned)
        try:
            loaded = yaml.safe_load(cleaned)
        except yaml.YAMLError:
            return self.generate(parsed, plan, docs)

        if not isinstance(loaded, dict):
            return self.generate(parsed, plan, docs)

        if "pipeline" not in loaded:
            if "stages" in loaded:
                loaded = {"pipeline": loaded}
            else:
                return self.generate(parsed, plan, docs)

        pipeline = loaded.get("pipeline")
        if not isinstance(pipeline, dict):
            return self.generate(parsed, plan, docs)

        pipeline.setdefault("name", parsed.name)
        pipeline["identifier"] = to_harness_identifier(
            str(pipeline.get("identifier") or parsed.name), fallback="migrated_pipeline"
        )
        pipeline["projectIdentifier"] = to_harness_identifier(
            str(pipeline.get("projectIdentifier") or parsed.application or "default_project"),
            fallback="default_project",
        )
        pipeline["orgIdentifier"] = to_harness_identifier(
            str(pipeline.get("orgIdentifier") or "default"), fallback="default"
        )

        if not isinstance(pipeline.get("stages"), list) or not pipeline["stages"]:
            return self.generate(parsed, plan, docs)

        seen_ids: set[str] = set()

        def _fix_stage_wrapper(item: Any) -> Any:
            if isinstance(item, dict) and "parallel" in item and isinstance(item["parallel"], list):
                return {"parallel": [_fix_stage_wrapper(sub) for sub in item["parallel"]]}
            if not isinstance(item, dict) or not isinstance(item.get("stage"), dict):
                return item
            st = item["stage"]
            raw_id = str(st.get("identifier") or st.get("name") or "stage")
            cand = to_harness_identifier(raw_id, fallback="stage")
            while cand in seen_ids:
                cand = f"{cand}_2"
            seen_ids.add(cand)
            st["identifier"] = cand
            st.setdefault("spec", {})
            if st.get("type") in {"Deployment", "Approval", "Custom"} and isinstance(st["spec"], dict):
                exec_block = st["spec"].setdefault("execution", {})
                if isinstance(exec_block, dict) and not exec_block.get("steps"):
                    default_step_type = (
                        "HarnessApproval" if st.get("type") == "Approval" else "Wait"
                    )
                    exec_block["steps"] = [
                        {
                            "step": {
                                "name": str(st.get("name") or "Step"),
                                "identifier": f"{cand}_step",
                                "type": default_step_type,
                                "timeout": "10m",
                                "spec": {},
                            }
                        }
                    ]
            return {"stage": st}

        pipeline["stages"] = [_fix_stage_wrapper(item) for item in pipeline["stages"]]
        return yaml.safe_dump(loaded, sort_keys=False)


class GeminiYAMLClient:
    """Google Gemini (`google-genai`) Harness YAML generator and repair client."""

    _FALLBACK_MODELS = (
        "gemini-3.5-flash",
        "gemini-3.1-flash-lite",
        "gemini-3.6-flash",
    )

    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_GEMINI_LLM_MODEL,
        client: Any = None,
    ) -> None:
        from google.genai import errors, types

        if client is None:
            from google import genai

            client = genai.Client(api_key=api_key)
        self.client = client
        self.model = model
        self._types = types
        self._errors = errors

    def _call_model(self, prompt: str) -> str:
        candidates = [self.model] + [m for m in self._FALLBACK_MODELS if m != self.model]
        last_exc: Exception | None = None
        for model_name in candidates:
            try:
                response = self.client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=self._types.GenerateContentConfig(
                        system_instruction=SYSTEM_PROMPT,
                        temperature=0.1,
                    ),
                )
                return strip_yaml_fences(response.text or "")
            except (self._errors.ServerError, self._errors.ClientError) as exc:
                code = getattr(exc, "code", None)
                if code in {429, 500, 503, 504}:
                    last_exc = exc
                    continue
                raise
        assert last_exc is not None
        raise last_exc

    def generate(
        self,
        parsed: ParsedPipeline,
        plan: MappedPipelinePlan,
        docs: Sequence[RetrievedDoc],
    ) -> str:
        prompt = build_generation_prompt(parsed, plan, docs)
        return self._call_model(prompt)

    def repair(
        self,
        previous_yaml: str,
        errors: Sequence[str],
        parsed: ParsedPipeline,
        plan: MappedPipelinePlan,
        docs: Sequence[RetrievedDoc],
    ) -> str:
        prompt = build_repair_prompt(previous_yaml, errors, docs)
        return self._call_model(prompt)


def _resolve_gemini_api_key(api_key: str | None) -> str:
    if api_key is not None:
        return api_key.strip()
    return (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()


def get_yaml_client(
    provider: str | None = None,
    api_key: str | None = None,
    model: str | None = None,
) -> YAMLGeneratorClient:
    """Return GeminiYAMLClient when GEMINI_API_KEY is configured, else DeterministicYAMLClient."""
    resolved_provider = (provider or os.getenv("LLM_PROVIDER", "auto")).lower()
    resolved_key = _resolve_gemini_api_key(api_key)
    resolved_model = model or os.getenv(
        "GEMINI_LLM_MODEL",
        os.getenv("LLM_MODEL", DEFAULT_GEMINI_LLM_MODEL),
    )

    if resolved_provider == "gemini":
        if not resolved_key:
            raise ValueError("GEMINI_API_KEY is required when LLM_PROVIDER='gemini'.")
        return GeminiYAMLClient(api_key=resolved_key, model=resolved_model)

    if (
        resolved_provider == "auto"
        and resolved_key
        and not resolved_key.startswith("your-")
    ):
        return GeminiYAMLClient(api_key=resolved_key, model=resolved_model)

    return DeterministicYAMLClient()
