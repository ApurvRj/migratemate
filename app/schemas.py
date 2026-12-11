"""Pydantic data models for parsed Spinnaker pipelines."""

from __future__ import annotations

from typing import Any
from pydantic import BaseModel, Field


class SpinnakerParameter(BaseModel):
    """Pipeline input parameter extracted from Spinnaker parameterConfig."""

    name: str
    default: Any = None
    description: str = ""
    required: bool = False
    has_options: bool = False
    options: list[str] = Field(default_factory=list)
    pinned: bool = False
    raw: dict[str, Any] = Field(default_factory=dict)


class SpinnakerTrigger(BaseModel):
    """Pipeline trigger extracted from Spinnaker triggers."""

    type: str
    enabled: bool = True
    expected_artifact_ids: list[str] = Field(default_factory=list)
    config: dict[str, Any] = Field(default_factory=dict)
    spel_expressions: list[str] = Field(default_factory=list)


class SpinnakerArtifact(BaseModel):
    """Expected artifact declaration extracted from Spinnaker expectedArtifacts."""

    id: str | None = None
    display_name: str | None = None
    match_artifact: dict[str, Any] = Field(default_factory=dict)
    default_artifact: dict[str, Any] = Field(default_factory=dict)
    use_default_artifact: bool = False
    use_prior_artifact: bool = False
    raw: dict[str, Any] = Field(default_factory=dict)


class SpinnakerStage(BaseModel):
    """Single Spinnaker pipeline stage with normalized dependencies and SpEL refs."""

    ref_id: str
    name: str
    type: str
    requisite_stage_ref_ids: list[str] = Field(default_factory=list)
    downstream_stage_ref_ids: list[str] = Field(default_factory=list)
    comments: str = ""
    stage_enabled: dict[str, Any] | None = None
    fail_pipeline: bool = True
    continue_pipeline: bool = False
    complete_other_branches_then_fail: bool = False
    expected_artifact_ids: list[str] = Field(default_factory=list)
    config: dict[str, Any] = Field(default_factory=dict)
    spel_expressions: list[str] = Field(default_factory=list)


class ParsedPipeline(BaseModel):
    """Normalized representation of a Spinnaker pipeline JSON."""

    id: str | None = None
    name: str
    application: str = ""
    description: str = ""
    disabled: bool = False
    keep_waiting_pipelines: bool = False
    limit_concurrent: bool = True
    triggers: list[SpinnakerTrigger] = Field(default_factory=list)
    parameters: list[SpinnakerParameter] = Field(default_factory=list)
    expected_artifacts: list[SpinnakerArtifact] = Field(default_factory=list)
    stages: list[SpinnakerStage] = Field(default_factory=list)
    notifications: list[dict[str, Any]] = Field(default_factory=list)
    execution_layers: list[list[str]] = Field(default_factory=list)
    root_stage_ids: list[str] = Field(default_factory=list)
    leaf_stage_ids: list[str] = Field(default_factory=list)
    all_spel_expressions: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class SpelTranslation(BaseModel):
    """Result of attempting to map a Spinnaker SpEL expression to Harness JEXL."""

    original: str
    harness_expression: str | None = None
    auto_translated: bool = False
    needs_review: bool = False
    reason: str = ""


class StageMappingSpec(BaseModel):
    """Static definition mapping a Spinnaker stage type to Harness equivalents."""

    spinnaker_type: str
    harness_stage_type: str
    harness_step_type: str
    category: str
    description: str
    retrieval_queries: list[str] = Field(default_factory=list)
    base_confidence: float = 0.9
    notes: list[str] = Field(default_factory=list)
    field_hints: dict[str, str] = Field(default_factory=dict)


class MappedStage(BaseModel):
    """A Spinnaker stage paired with its Harness target mapping and extracted fields."""

    ref_id: str
    name: str
    spinnaker_type: str
    harness_stage_type: str
    harness_step_type: str
    category: str
    requisite_stage_ref_ids: list[str] = Field(default_factory=list)
    downstream_stage_ref_ids: list[str] = Field(default_factory=list)
    fail_pipeline: bool = True
    continue_pipeline: bool = False
    extracted_fields: dict[str, Any] = Field(default_factory=dict)
    spel_translations: list[SpelTranslation] = Field(default_factory=list)
    mapping_notes: list[str] = Field(default_factory=list)
    retrieval_queries: list[str] = Field(default_factory=list)
    confidence: float = 0.9
    review_reasons: list[str] = Field(default_factory=list)


class UnmappedStage(BaseModel):
    """A Spinnaker stage with no entry in the mapping table."""

    ref_id: str
    name: str
    spinnaker_type: str
    requisite_stage_ref_ids: list[str] = Field(default_factory=list)
    config_keys: list[str] = Field(default_factory=list)
    reason: str


class MappedTrigger(BaseModel):
    """A Spinnaker trigger mapped to its Harness trigger equivalent."""

    spinnaker_type: str
    harness_trigger_type: str | None = None
    enabled: bool = True
    mapped: bool = True
    extracted_fields: dict[str, Any] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)


class MappedPipelinePlan(BaseModel):
    """Complete stage and trigger mapping plan passed to RAG retrieval and generation."""

    pipeline_name: str
    application: str = ""
    mapped_stages: list[MappedStage] = Field(default_factory=list)
    unmapped_stages: list[UnmappedStage] = Field(default_factory=list)
    mapped_triggers: list[MappedTrigger] = Field(default_factory=list)
    execution_layers: list[list[str]] = Field(default_factory=list)
    retrieval_queries: list[str] = Field(default_factory=list)
    mapping_confidence: float = 1.0
    needs_human_review: bool = False
    review_reasons: list[str] = Field(default_factory=list)


class DocumentChunk(BaseModel):
    """Chunked Harness documentation or template snippet ready for embedding."""

    id: str
    source: str
    title: str
    section: str
    tags: list[str] = Field(default_factory=list)
    content: str


class RetrievedDoc(BaseModel):
    """Retrieved Harness doc chunk with cosine similarity score."""

    id: str
    source: str
    title: str
    section: str
    tags: list[str] = Field(default_factory=list)
    content: str
    score: float


class ValidationResult(BaseModel):
    """Schema and semantic lint result for generated Harness CD YAML."""

    valid: bool
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    stage_count: int = 0
    step_types: list[str] = Field(default_factory=list)


class ConfidenceBreakdown(BaseModel):
    """Transparent factor breakdown explaining the final confidence score."""

    mapping_confidence: float = 0.0
    retrieval_coverage: float = 0.0
    repair_penalty: float = 0.0
    warning_penalty: float = 0.0
    final_confidence: float = 0.0
    threshold: float = 0.75


class StageConversionSummary(BaseModel):
    """Per-stage conversion outcome recorded in the conversion report."""

    ref_id: str
    name: str
    spinnaker_type: str
    mapped: bool
    harness_stage_type: str | None = None
    harness_step_type: str | None = None
    confidence: float = 0.0
    review_reasons: list[str] = Field(default_factory=list)


class ConversionReport(BaseModel):
    """Final conversion output matching the MigrateMate API/CLI report format."""

    status: str  # "converted" | "needs_review" | "failed"
    pipeline_name: str = ""
    application: str = ""
    schema_valid: bool = False
    repairs_needed: int = 0
    confidence: float = 0.0
    needs_human_review: bool = False
    unmapped_stages: list[str] = Field(default_factory=list)
    review_reasons: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    validation_errors: list[str] = Field(default_factory=list)
    stage_summaries: list[StageConversionSummary] = Field(default_factory=list)
    confidence_breakdown: ConfidenceBreakdown = Field(default_factory=ConfidenceBreakdown)
    harness_yaml: str = ""


class BatchItemResult(BaseModel):
    """Per-pipeline result inside a batch conversion summary."""

    source: str
    pipeline_name: str = ""
    status: str
    schema_valid: bool = False
    repairs_needed: int = 0
    confidence: float = 0.0
    needs_human_review: bool = False
    unmapped_stages: list[str] = Field(default_factory=list)
    output_yaml_path: str | None = None
    report: ConversionReport


class BatchConversionSummary(BaseModel):
    """Aggregate summary across a batch of converted Spinnaker pipelines."""

    total: int = 0
    converted: int = 0
    needs_review: int = 0
    failed: int = 0
    schema_valid_count: int = 0
    avg_confidence: float = 0.0
    elapsed_seconds: float = 0.0
    results: list[BatchItemResult] = Field(default_factory=list)


class ExtractedTemplate(BaseModel):
    """Reusable Harness Step Template extracted across multiple pipelines."""

    identifier: str
    name: str
    stage_type: str
    step_type: str
    occurrence_count: int
    pipelines: list[str] = Field(default_factory=list)
    varying_fields: list[str] = Field(default_factory=list)
    template_yaml: str


class TemplateExtractionReport(BaseModel):
    """Summary of extracted Harness templates and rewritten pipeline YAMLs."""

    total_pipelines_scanned: int = 0
    min_occurrences: int = 2
    templates_extracted: int = 0
    templates: list[ExtractedTemplate] = Field(default_factory=list)
    rewritten_pipelines: dict[str, str] = Field(default_factory=dict)






