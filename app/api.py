"""FastAPI service exposing MigrateMate single, batch, and mapping endpoints."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, PlainTextResponse
from pydantic import BaseModel, Field

from app.batch import convert_batch
from app.graph import run_migration
from app.info import get_project_info, load_flow_markdown
from app.mappings import STAGE_MAPPINGS, TRIGGER_MAPPINGS
from app.web import render_web_ui_html
from app.rag import (
    EmbeddingProvider,
    VectorStore,
    create_vector_store,
    get_embedding_provider,
    ingest_chunks,
    load_harness_chunks,
)
from app.schemas import BatchConversionSummary, ConversionReport, TemplateExtractionReport
from app.templates import extract_common_templates

DEFAULT_DOCS_DIR = Path(__file__).resolve().parent.parent / "data" / "harness_docs"


class ConvertRequest(BaseModel):
    """Request body for converting a single Spinnaker pipeline JSON."""

    pipeline: dict[str, Any] | str
    max_repairs: int | None = Field(default=None, ge=0, le=10)
    confidence_threshold: float | None = Field(default=None, ge=0.0, le=1.0)


class BatchConvertRequest(BaseModel):
    """Request body for batch-converting multiple Spinnaker pipelines."""

    pipelines: list[dict[str, Any] | str] = Field(min_length=1)
    max_repairs: int | None = Field(default=None, ge=0, le=10)
    confidence_threshold: float | None = Field(default=None, ge=0.0, le=1.0)
    max_workers: int = Field(default=4, ge=1, le=16)
    extract_templates: bool = False
    min_template_occurrences: int = Field(default=2, ge=2)


class BatchConvertResponse(BaseModel):
    """Response body for batch conversion with optional template extraction."""

    summary: BatchConversionSummary
    template_report: TemplateExtractionReport | None = None


def _ensure_rag_dependencies(app: FastAPI) -> tuple[VectorStore, EmbeddingProvider]:
    store: VectorStore | None = getattr(app.state, "vector_store", None)
    embedder: EmbeddingProvider | None = getattr(app.state, "embedder", None)

    if embedder is None:
        embedder = get_embedding_provider()
        app.state.embedder = embedder
    if store is None:
        store = create_vector_store()
        app.state.vector_store = store

    if store.count() == 0 and DEFAULT_DOCS_DIR.exists():
        ingest_chunks(load_harness_chunks(DEFAULT_DOCS_DIR), store=store, embedder=embedder)

    return store, embedder


@asynccontextmanager
async def lifespan(app: FastAPI):
    _ensure_rag_dependencies(app)
    yield


app = FastAPI(
    title="MigrateMate API",
    description="Convert Spinnaker pipeline JSON to validated Harness CD YAML.",
    version="0.1.0",
    lifespan=lifespan,
)


@app.get("/", response_class=HTMLResponse)
def home() -> HTMLResponse:
    """Serve the interactive MigrateMate web UI."""
    return HTMLResponse(content=render_web_ui_html())


@app.get("/health")
def health(request: Request) -> dict[str, Any]:
    """Health check and vector store readiness endpoint."""
    store, _ = _ensure_rag_dependencies(request.app)
    return {
        "status": "ok",
        "docs_count": store.count(),
        "stage_mappings_count": len(STAGE_MAPPINGS),
        "trigger_mappings_count": len(TRIGGER_MAPPINGS),
    }


@app.get("/info")
def project_info(request: Request) -> dict[str, Any]:
    """Return project overview, architecture, workflow nodes, and Mermaid diagrams."""
    store, _ = _ensure_rag_dependencies(request.app)
    return get_project_info(docs_count=store.count())


@app.get("/info/flow", response_class=PlainTextResponse)
def project_flow_markdown() -> PlainTextResponse:
    """Return flow.md with architecture diagrams and flowcharts as Markdown."""
    return PlainTextResponse(content=load_flow_markdown(), media_type="text/markdown")


@app.get("/mappings")
def list_mappings() -> dict[str, Any]:
    """Return supported Spinnaker-to-Harness stage and trigger mappings."""
    return {
        "stages": {k: v.model_dump() for k, v in STAGE_MAPPINGS.items()},
        "triggers": {
            k: {
                "spinnaker_type": v.spinnaker_type,
                "harness_trigger_type": v.harness_trigger_type,
                "field_hints": v.field_hints,
                "notes": list(v.notes),
            }
            for k, v in TRIGGER_MAPPINGS.items()
        },
    }


@app.post("/convert", response_model=ConversionReport)
def convert_pipeline(payload: ConvertRequest, request: Request) -> ConversionReport:
    """Convert a single Spinnaker pipeline JSON into validated Harness CD YAML."""
    store, embedder = _ensure_rag_dependencies(request.app)
    state = run_migration(
        payload.pipeline,
        max_repairs=payload.max_repairs,
        confidence_threshold=payload.confidence_threshold,
        vector_store=store,
        embedder=embedder,
    )
    return ConversionReport.model_validate(state["conversion_report"])


@app.post("/convert/batch", response_model=BatchConvertResponse)
def convert_pipelines_batch(
    payload: BatchConvertRequest,
    request: Request,
) -> BatchConvertResponse:
    """Batch-convert multiple Spinnaker pipelines and optionally extract templates."""
    store, embedder = _ensure_rag_dependencies(request.app)
    summary = convert_batch(
        payload.pipelines,
        max_workers=payload.max_workers,
        max_repairs=payload.max_repairs,
        confidence_threshold=payload.confidence_threshold,
        vector_store=store,
        embedder=embedder,
    )

    template_report: TemplateExtractionReport | None = None
    if payload.extract_templates:
        yamls = {
            f"{item.pipeline_name or idx}.yaml": item.report.harness_yaml
            for idx, item in enumerate(summary.results)
            if item.report.harness_yaml.strip()
        }
        template_report = extract_common_templates(
            yamls,
            min_occurrences=payload.min_template_occurrences,
        )

    return BatchConvertResponse(summary=summary, template_report=template_report)
