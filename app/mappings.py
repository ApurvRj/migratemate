"""Spinnaker-to-Harness stage, trigger, and SpEL mapping tables."""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.schemas import SpelTranslation, StageMappingSpec

_SIMPLE_PARAM_RE = re.compile(r"^\$\{\s*parameters\.([A-Za-z0-9_.-]+)\s*\}$")
_SIMPLE_TRIGGER_PROP_RE = re.compile(
    r"^\$\{\s*(?:execution\['trigger'\]|trigger)\.([A-Za-z0-9_.-]+)\s*\}$"
)


@dataclass(frozen=True)
class TriggerMappingSpec:
    """Static mapping from a Spinnaker trigger type to a Harness trigger type."""

    spinnaker_type: str
    harness_trigger_type: str
    field_hints: dict[str, str]
    notes: tuple[str, ...] = ()


STAGE_MAPPINGS: dict[str, StageMappingSpec] = {
    "deployManifest": StageMappingSpec(
        spinnaker_type="deployManifest",
        harness_stage_type="Deployment",
        harness_step_type="K8sRollingDeploy",
        category="deploy",
        description="Kubernetes manifest deploy mapped to Harness Deployment stage with K8sRollingDeploy step.",
        retrieval_queries=[
            "Harness CD Kubernetes Deployment stage K8sRollingDeploy YAML",
            "Harness CD service definition manifests infrastructureDefinition",
        ],
        base_confidence=0.90,
        notes=[
            "Check trafficManagement config; switch to K8sCanaryDeploy or K8sBlueGreenDeploy if traffic splitting is enabled.",
            "Map Spinnaker account and namespaceOverride to Harness environment infrastructureDefinition.",
        ],
        field_hints={
            "account": "infrastructure.connectorRef",
            "namespaceOverride": "infrastructure.namespace",
            "cloudProvider": "service.serviceDefinition.type",
            "manifests": "service.manifests",
            "manifestArtifactId": "service.manifests",
            "trafficManagement": "execution.strategy",
        },
    ),
    "deploy": StageMappingSpec(
        spinnaker_type="deploy",
        harness_stage_type="Deployment",
        harness_step_type="Deploy",
        category="deploy",
        description="Spinnaker server-group deploy mapped to Harness Deployment stage.",
        retrieval_queries=[
            "Harness CD Deployment stage Deploy step YAML",
        ],
        base_confidence=0.80,
        notes=[
            "Server-group cluster definitions require manual verification of Harness service and cloud infrastructure.",
        ],
        field_hints={
            "clusters": "service.artifacts_and_infrastructure",
            "account": "infrastructure.connectorRef",
        },
    ),
    "manualJudgment": StageMappingSpec(
        spinnaker_type="manualJudgment",
        harness_stage_type="Approval",
        harness_step_type="HarnessApproval",
        category="approval",
        description="Spinnaker Manual Judgment mapped to HarnessApproval step.",
        retrieval_queries=[
            "Harness CD HarnessApproval step YAML approvers instructions",
        ],
        base_confidence=0.95,
        notes=[
            "Assign Harness userGroups in spec.approvers since Spinnaker manualJudgment may rely on pipeline permissions.",
        ],
        field_hints={
            "instructions": "spec.approvalMessage",
            "judgmentInputs": "spec.approvers.actions",
            "notifications": "notificationRules",
        },
    ),
    "kayentaCanary": StageMappingSpec(
        spinnaker_type="kayentaCanary",
        harness_stage_type="Deployment",
        harness_step_type="Verify",
        category="canary",
        description="Spinnaker Kayenta Canary Analysis mapped to Harness Canary strategy with Verify step.",
        retrieval_queries=[
            "Harness CD Canary deployment strategy K8sCanaryDeploy Verify step YAML",
            "Harness Continuous Verification Verify step Prometheus health source",
        ],
        base_confidence=0.75,
        notes=[
            "Map Kayenta canaryConfigId, lifetimeDuration, and scoreThresholds to Harness Verify step and monitored service.",
        ],
        field_hints={
            "canaryConfig": "spec.verify_config",
            "deployments": "execution.canary_steps",
        },
    ),
    "canary": StageMappingSpec(
        spinnaker_type="canary",
        harness_stage_type="Deployment",
        harness_step_type="Verify",
        category="canary",
        description="Legacy Spinnaker canary stage mapped to Harness Canary strategy with Verify step.",
        retrieval_queries=[
            "Harness CD Canary deployment strategy Verify step YAML",
        ],
        base_confidence=0.70,
        notes=[
            "Legacy canary stage configuration should be reviewed against Harness Verify health sources.",
        ],
        field_hints={
            "canaryConfig": "spec.verify_config",
        },
    ),
    "undoRolloutManifest": StageMappingSpec(
        spinnaker_type="undoRolloutManifest",
        harness_stage_type="Deployment",
        harness_step_type="K8sRollingRollback",
        category="rollback",
        description="Kubernetes manifest undo rollout mapped to Harness K8sRollingRollback step.",
        retrieval_queries=[
            "Harness CD K8sRollingRollback step rollbackSteps failureStrategies YAML",
        ],
        base_confidence=0.85,
        notes=[
            "Consider placing rollback steps inside Harness stage rollbackSteps or failureStrategies.",
        ],
        field_hints={
            "account": "infrastructure.connectorRef",
            "namespace": "infrastructure.namespace",
            "manifestName": "spec.resource",
            "numRevisionsBack": "spec.revision",
        },
    ),
    "rollbackCluster": StageMappingSpec(
        spinnaker_type="rollbackCluster",
        harness_stage_type="Deployment",
        harness_step_type="Rollback",
        category="rollback",
        description="Spinnaker cluster rollback mapped to Harness rollback step / failure strategy.",
        retrieval_queries=[
            "Harness CD rollbackSteps failureStrategies YAML",
        ],
        base_confidence=0.75,
        notes=[
            "Review failure strategy triggers to ensure rollback runs on the intended failure conditions.",
        ],
        field_hints={
            "regions": "infrastructure.regions",
            "serverGroup": "spec.target",
        },
    ),
    "runJobManifest": StageMappingSpec(
        spinnaker_type="runJobManifest",
        harness_stage_type="Custom",
        harness_step_type="Run",
        category="execution",
        description="Kubernetes Job stage mapped to Harness Container Run step or K8sApply.",
        retrieval_queries=[
            "Harness Run step Container step YAML spec image command",
        ],
        base_confidence=0.85,
        notes=[
            "Translate Kubernetes Job pod spec (image, command, args, env) to Harness Run step or K8sApply.",
        ],
        field_hints={
            "account": "infrastructure.connectorRef",
            "manifest": "spec.container_or_manifest",
            "cloudProvider": "infrastructure.type",
        },
    ),
    "script": StageMappingSpec(
        spinnaker_type="script",
        harness_stage_type="Custom",
        harness_step_type="ShellScript",
        category="execution",
        description="Spinnaker Script stage mapped to Harness ShellScript step.",
        retrieval_queries=[
            "Harness ShellScript step YAML spec script environmentVariables",
        ],
        base_confidence=0.90,
        notes=[
            "Confirm execution target (delegate vs target host) for ShellScript step.",
        ],
        field_hints={
            "command": "spec.source.spec.script",
            "scriptPath": "spec.source.spec.script",
            "propertyFile": "spec.outputVariables",
        },
    ),
    "webhook": StageMappingSpec(
        spinnaker_type="webhook",
        harness_stage_type="Custom",
        harness_step_type="Http",
        category="integration",
        description="Spinnaker Webhook stage mapped to Harness Http step.",
        retrieval_queries=[
            "Harness Http step YAML url method headers requestBody",
        ],
        base_confidence=0.95,
        notes=[],
        field_hints={
            "url": "spec.url",
            "method": "spec.method",
            "payload": "spec.requestBody",
            "customHeaders": "spec.headers",
            "waitForCompletion": "spec.assertion",
        },
    ),
    "wait": StageMappingSpec(
        spinnaker_type="wait",
        harness_stage_type="Custom",
        harness_step_type="Wait",
        category="utility",
        description="Spinnaker Wait stage mapped directly to Harness Wait step.",
        retrieval_queries=[
            "Harness Wait step YAML duration",
        ],
        base_confidence=0.98,
        notes=[],
        field_hints={
            "waitTime": "spec.duration",
        },
    ),
    "bakeManifest": StageMappingSpec(
        spinnaker_type="bakeManifest",
        harness_stage_type="Deployment",
        harness_step_type="K8sManifestBake",
        category="deploy",
        description="Spinnaker Bake Manifest (Helm/Kustomize) mapped to Harness Service Manifest configuration.",
        retrieval_queries=[
            "Harness CD Helm chart manifest serviceDefinition values.yaml YAML",
        ],
        base_confidence=0.78,
        notes=[
            "Harness typically renders Helm/Kustomize manifests inside the Service definition rather than a separate bake stage.",
        ],
        field_hints={
            "templateRenderer": "service.manifests.spec.type",
            "outputName": "service.name",
            "overrides": "service.manifests.spec.valuesPaths",
            "inputArtifacts": "service.manifests.spec.store",
        },
    ),
    "pipeline": StageMappingSpec(
        spinnaker_type="pipeline",
        harness_stage_type="Pipeline",
        harness_step_type="Pipeline",
        category="orchestration",
        description="Spinnaker downstream Pipeline stage mapped to Harness Chained Pipeline stage.",
        retrieval_queries=[
            "Harness Chained Pipeline stage YAML pipelineIdentifier",
        ],
        base_confidence=0.88,
        notes=[
            "Ensure the referenced child pipeline exists in the same Harness project/org and map pipelineParameters.",
        ],
        field_hints={
            "application": "spec.projectIdentifier",
            "pipeline": "spec.pipelineIdentifier",
            "pipelineParameters": "spec.inputs",
        },
    ),
}

_LOWERCASE_STAGE_INDEX: dict[str, StageMappingSpec] = {
    key.lower(): spec for key, spec in STAGE_MAPPINGS.items()
}


TRIGGER_MAPPINGS: dict[str, TriggerMappingSpec] = {
    "git": TriggerMappingSpec(
        spinnaker_type="git",
        harness_trigger_type="Webhook",
        field_hints={
            "source": "spec.type",
            "project": "spec.spec.repoName",
            "slug": "spec.spec.repoName",
            "branch": "spec.spec.eventPayload.branch",
        },
        notes=("Configure Harness Git webhook connectorRef and branch regex condition.",),
    ),
    "docker": TriggerMappingSpec(
        spinnaker_type="docker",
        harness_trigger_type="Artifact",
        field_hints={
            "registry": "spec.spec.connectorRef",
            "repository": "spec.spec.imagePath",
            "tag": "spec.spec.tagRegex",
        },
        notes=("Map Docker registry credentials to a Harness Artifact Registry connector.",),
    ),
    "cron": TriggerMappingSpec(
        spinnaker_type="cron",
        harness_trigger_type="Scheduled",
        field_hints={
            "cronExpression": "spec.spec.expression",
        },
        notes=("Verify Quartz 7-field Spinnaker cron vs Harness cron expression format.",),
    ),
    "webhook": TriggerMappingSpec(
        spinnaker_type="webhook",
        harness_trigger_type="Webhook",
        field_hints={
            "source": "name",
            "payloadConstraints": "spec.spec.payloadConditions",
        },
        notes=("Regenerate Harness webhook trigger secret/token.",),
    ),
    "pipeline": TriggerMappingSpec(
        spinnaker_type="pipeline",
        harness_trigger_type="Pipeline",
        field_hints={
            "application": "spec.spec.projectIdentifier",
            "pipeline": "spec.spec.pipelineIdentifier",
            "status": "spec.spec.onPipelineEvent",
        },
        notes=(),
    ),
}


def get_stage_mapping(stage_type: str) -> StageMappingSpec | None:
    """Look up a StageMappingSpec by exact or case-insensitive Spinnaker stage type."""
    if stage_type in STAGE_MAPPINGS:
        return STAGE_MAPPINGS[stage_type]
    return _LOWERCASE_STAGE_INDEX.get(stage_type.lower())


def get_trigger_mapping(trigger_type: str) -> TriggerMappingSpec | None:
    """Look up a TriggerMappingSpec by Spinnaker trigger type."""
    return TRIGGER_MAPPINGS.get(trigger_type.lower())


def translate_spel_expression(expression: str) -> SpelTranslation:
    """Attempt deterministic SpEL-to-Harness translation; flag complex expressions for review."""
    param_match = _SIMPLE_PARAM_RE.match(expression)
    if param_match:
        param_name = param_match.group(1)
        return SpelTranslation(
            original=expression,
            harness_expression=f"<+pipeline.variables.{param_name}>",
            auto_translated=True,
            needs_review=False,
        )

    trigger_match = _SIMPLE_TRIGGER_PROP_RE.match(expression)
    if trigger_match:
        prop_name = trigger_match.group(1)
        return SpelTranslation(
            original=expression,
            harness_expression=f"<+trigger.{prop_name}>",
            auto_translated=True,
            needs_review=True,
            reason="Trigger property mapping should be verified against Harness trigger payload schema.",
        )

    return SpelTranslation(
        original=expression,
        harness_expression=None,
        auto_translated=False,
        needs_review=True,
        reason="Complex SpEL expression requires manual or LLM-assisted translation and review.",
    )
