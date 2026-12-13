"""FastAPI service exposing MigrateMate single, batch, info, and mapping endpoints."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, Response
from pydantic import BaseModel, Field

from app.batch import convert_batch
from app.graph import run_migration
from app.info import get_project_info, load_flow_markdown
from app.mappings import STAGE_MAPPINGS, TRIGGER_MAPPINGS
from app.rag import (
    EmbeddingProvider,
    LocalVectorStore,
    VectorStore,
    create_vector_store,
    get_embedding_provider,
    ingest_chunks,
    load_harness_chunks,
)
from app.schemas import BatchConversionSummary, ConversionReport, TemplateExtractionReport
from app.security import (
    SecurityMiddleware,
    audit_log,
    reject_honeypot,
    sanitize_payload,
    trusted_client_ip,
    verify_turnstile,
)
from app.templates import extract_common_templates
from app.web import MIGRATEMATE_ICON_SVG, render_web_ui_html

DEFAULT_DOCS_DIR = Path(__file__).resolve().parent.parent / "data" / "harness_docs"


class ConvertRequest(BaseModel):
    """Request body for converting a single Spinnaker pipeline JSON."""

    pipeline: dict[str, Any] | str
    max_repairs: int | None = Field(default=None, ge=0, le=10)
    confidence_threshold: float | None = Field(default=None, ge=0.0, le=1.0)
    honeypot: str = ""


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


def _local_fallback_store() -> LocalVectorStore:
    if os.getenv("VERCEL") == "1":
        return LocalVectorStore(db_path="/tmp/.migratemate_docs.db")
    return LocalVectorStore()


def _ensure_rag_dependencies(app: FastAPI) -> tuple[VectorStore, EmbeddingProvider]:
    store: VectorStore | None = getattr(app.state, "vector_store", None)
    embedder: EmbeddingProvider | None = getattr(app.state, "embedder", None)

    if embedder is None:
        embedder = get_embedding_provider()
        app.state.embedder = embedder

    if store is None:
        try:
            store = create_vector_store()
            app.state.db_error = None
        except Exception as exc:
            app.state.db_error = str(exc)
            store = _local_fallback_store()
        app.state.vector_store = store

    try:
        if store.count() == 0 and DEFAULT_DOCS_DIR.exists():
            ingest_chunks(load_harness_chunks(DEFAULT_DOCS_DIR), store=store, embedder=embedder)
    except Exception as exc:
        app.state.db_error = str(exc)
        if not isinstance(store, LocalVectorStore):
            fallback = _local_fallback_store()
            if fallback.count() == 0 and DEFAULT_DOCS_DIR.exists():
                from app.rag.embeddings import HashEmbeddingProvider

                hash_embedder = HashEmbeddingProvider()
                ingest_chunks(
                    load_harness_chunks(DEFAULT_DOCS_DIR),
                    store=fallback,
                    embedder=hash_embedder,
                )
                embedder = hash_embedder
                app.state.embedder = embedder
            store = fallback
            app.state.vector_store = store

    return store, embedder


app = FastAPI(
    title="MigrateMate API",
    description="Convert Spinnaker pipeline JSON to validated Harness CD YAML.",
    version="0.1.0",
    docs_url=None,
    redoc_url=None,
)

allowed_origins = [
    item.strip()
    for item in os.getenv("CORS_ALLOWED_ORIGINS", "").split(",")
    if item.strip()
]
app.add_middleware(SecurityMiddleware, window_seconds=60, max_requests=60)
@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    if os.getenv("ENVIRONMENT", "").lower() in {"production", "prod"}:
        if exc.status_code >= 500:
            return PlainTextResponse("Internal server error", status_code=500)
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)


@app.exception_handler(Exception)
async def unexpected_exception_handler(request: Request, exc: Exception):
    if os.getenv("ENVIRONMENT", "").lower() in {"production", "prod"}:
        return PlainTextResponse("Internal server error", status_code=500)
    raise exc


app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Turnstile-Token"],
)


@app.get("/", response_class=HTMLResponse)
def home() -> HTMLResponse:
    """Serve the interactive MigrateMate web UI."""
    return HTMLResponse(content=render_web_ui_html())


@app.get("/icon.svg")
@app.get("/favicon.ico")
def favicon() -> Response:
    """Serve the MigrateMate SVG brand icon and favicon."""
    return Response(content=MIGRATEMATE_ICON_SVG, media_type="image/svg+xml")


@app.get("/health")
def health(request: Request) -> dict[str, Any]:
    """Health check and vector store readiness endpoint."""
    store, _ = _ensure_rag_dependencies(request.app)
    db_error = getattr(request.app.state, "db_error", None)
    return {
        "status": "ok",
        "vector_store": type(store).__name__,
        "docs_count": store.count(),
        "stage_mappings_count": len(STAGE_MAPPINGS),
        "trigger_mappings_count": len(TRIGGER_MAPPINGS),
        "db_warning": db_error,
    }


@app.get("/info")
def project_info(request: Request) -> dict[str, Any]:
    """Return project overview, architecture, workflow nodes, and Mermaid diagrams."""
    docs_count: int | None = None
    store: VectorStore | None = getattr(request.app.state, "vector_store", None)
    if store is not None:
        try:
            docs_count = store.count()
        except Exception:
            docs_count = None
    if docs_count is None and DEFAULT_DOCS_DIR.exists():
        docs_count = len(load_harness_chunks(DEFAULT_DOCS_DIR))

    info = get_project_info(docs_count=docs_count)
    db_error = getattr(request.app.state, "db_error", None)
    if db_error:
        info["db_warning"] = db_error
    return info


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
    reject_honeypot(payload.model_dump())
    turnstile_token = request.headers.get("X-Turnstile-Token", "")
    if os.getenv("ENVIRONMENT", "").lower() in {"production", "prod"}:
        if not verify_turnstile(turnstile_token, trusted_client_ip(request)):
            raise HTTPException(status_code=403, detail="Bot verification failed")
    sanitized_pipeline = sanitize_payload(payload.pipeline)
    store, embedder = _ensure_rag_dependencies(request.app)
    state = run_migration(
        sanitized_pipeline,
        max_repairs=payload.max_repairs,
        confidence_threshold=payload.confidence_threshold,
        vector_store=store,
        embedder=embedder,
    )
    audit_log("pipeline.convert", "anonymous", trusted_client_ip(request), "success")
    return ConversionReport.model_validate(state["conversion_report"])


@app.post("/convert/batch", response_model=BatchConvertResponse)
def convert_pipelines_batch(
    payload: BatchConvertRequest,
    request: Request,
) -> BatchConvertResponse:
    """Batch-convert multiple Spinnaker pipelines and optionally extract templates."""
    payload.pipelines = [sanitize_payload(pipeline) for pipeline in payload.pipelines]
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
