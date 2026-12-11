"""Batch conversion runner for migrating many Spinnaker pipelines at once."""

from __future__ import annotations

import json
import time
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from app.graph import run_migration
from app.llm import YAMLGeneratorClient, get_yaml_client, to_harness_identifier
from app.rag import (
    EmbeddingProvider,
    LocalVectorStore,
    VectorStore,
    get_embedding_provider,
    ingest_chunks,
    load_harness_chunks,
)
from app.schemas import BatchConversionSummary, BatchItemResult, ConversionReport

DEFAULT_DOCS_DIR = Path(__file__).resolve().parent.parent / "data" / "harness_docs"


def _source_label(source: str | Path | Mapping[str, Any], index: int) -> str:
    if isinstance(source, Path):
        return str(source)
    if isinstance(source, Mapping):
        return str(source.get("name") or source.get("id") or f"inline_pipeline_{index + 1}")
    return f"inline_json_{index + 1}"


def _unique_yaml_stem(
    source: str | Path | Mapping[str, Any],
    pipeline_name: str,
    index: int,
    used_stems: set[str],
) -> str:
    if isinstance(source, Path):
        base = source.stem
    elif pipeline_name:
        base = to_harness_identifier(pipeline_name, fallback=f"pipeline_{index + 1}")
    else:
        base = f"pipeline_{index + 1}"

    candidate = base
    suffix = 2
    while candidate in used_stems:
        candidate = f"{base}_{suffix}"
        suffix += 1
    used_stems.add(candidate)
    return candidate


def convert_batch(
    sources: Sequence[str | Path | Mapping[str, Any]],
    *,
    output_dir: Path | None = None,
    max_workers: int = 4,
    max_repairs: int | None = None,
    confidence_threshold: float | None = None,
    vector_store: VectorStore | None = None,
    embedder: EmbeddingProvider | None = None,
    llm_client: YAMLGeneratorClient | None = None,
    docs_dir: Path = DEFAULT_DOCS_DIR,
    extract_templates: bool = False,
    min_template_occurrences: int = 2,
) -> BatchConversionSummary:
    """Convert a sequence of Spinnaker pipelines and optionally write YAML + reports."""
    t0 = time.perf_counter()

    resolved_embedder = embedder or get_embedding_provider()
    resolved_store = vector_store or LocalVectorStore(":memory:")
    resolved_client = llm_client or get_yaml_client()

    if resolved_store.count() == 0 and docs_dir.exists():
        chunks = load_harness_chunks(docs_dir)
        ingest_chunks(chunks, store=resolved_store, embedder=resolved_embedder)

    def _run_one(item: tuple[int, str | Path | Mapping[str, Any]]) -> tuple[int, ConversionReport]:
        idx, src = item
        state = run_migration(
            src,
            max_repairs=max_repairs,
            confidence_threshold=confidence_threshold,
            vector_store=resolved_store,
            embedder=resolved_embedder,
            llm_client=resolved_client,
        )
        report = ConversionReport.model_validate(state["conversion_report"])
        return idx, report

    indexed = list(enumerate(sources))
    ordered_reports: list[ConversionReport | None] = [None] * len(sources)

    if max_workers > 1 and len(sources) > 1:
        with ThreadPoolExecutor(max_workers=min(max_workers, len(sources))) as pool:
            for idx, report in pool.map(_run_one, indexed):
                ordered_reports[idx] = report
    else:
        for item in indexed:
            idx, report = _run_one(item)
            ordered_reports[idx] = report

    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)

    used_stems: set[str] = set()
    results: list[BatchItemResult] = []
    converted = 0
    needs_review = 0
    failed = 0
    schema_valid_count = 0
    conf_sum = 0.0

    for idx, src in indexed:
        report = ordered_reports[idx]
        assert report is not None

        if report.status == "converted":
            converted += 1
        elif report.status == "needs_review":
            needs_review += 1
        else:
            failed += 1

        if report.schema_valid:
            schema_valid_count += 1
        conf_sum += report.confidence

        yaml_path_str: str | None = None
        if output_dir is not None and report.harness_yaml.strip():
            stem = _unique_yaml_stem(src, report.pipeline_name, idx, used_stems)
            yaml_path = output_dir / f"{stem}.yaml"
            yaml_path.write_text(report.harness_yaml, encoding="utf-8")
            yaml_path_str = str(yaml_path)

        results.append(
            BatchItemResult(
                source=_source_label(src, idx),
                pipeline_name=report.pipeline_name,
                status=report.status,
                schema_valid=report.schema_valid,
                repairs_needed=report.repairs_needed,
                confidence=report.confidence,
                needs_human_review=report.needs_human_review,
                unmapped_stages=list(report.unmapped_stages),
                output_yaml_path=yaml_path_str,
                report=report,
            )
        )

    elapsed = round(time.perf_counter() - t0, 4)
    total = len(results)
    summary = BatchConversionSummary(
        total=total,
        converted=converted,
        needs_review=needs_review,
        failed=failed,
        schema_valid_count=schema_valid_count,
        avg_confidence=round(conf_sum / total, 2) if total else 0.0,
        elapsed_seconds=elapsed,
        results=results,
    )

    if output_dir is not None:
        (output_dir / "batch_report.json").write_text(
            summary.model_dump_json(indent=2),
            encoding="utf-8",
        )
        review_queue = sorted(
            [
                {
                    "source": r.source,
                    "pipeline_name": r.pipeline_name,
                    "status": r.status,
                    "confidence": r.confidence,
                    "unmapped_stages": r.unmapped_stages,
                    "review_reasons": r.report.review_reasons,
                    "output_yaml_path": r.output_yaml_path,
                }
                for r in results
                if r.needs_human_review or r.status == "failed"
            ],
            key=lambda item: item["confidence"],
        )
        (output_dir / "review_queue.json").write_text(
            json.dumps(review_queue, indent=2),
            encoding="utf-8",
        )
        if extract_templates:
            from app.templates import extract_templates_from_dir

            extract_templates_from_dir(
                output_dir,
                output_dir=output_dir,
                min_occurrences=min_template_occurrences,
            )

    return summary


def convert_directory(
    input_dir: Path,
    *,
    pattern: str = "*.json",
    output_dir: Path | None = None,
    max_workers: int = 4,
    max_repairs: int | None = None,
    confidence_threshold: float | None = None,
    vector_store: VectorStore | None = None,
    embedder: EmbeddingProvider | None = None,
    llm_client: YAMLGeneratorClient | None = None,
    docs_dir: Path = DEFAULT_DOCS_DIR,
    extract_templates: bool = False,
    min_template_occurrences: int = 2,
) -> BatchConversionSummary:
    """Discover Spinnaker JSON files in `input_dir` and run batch conversion."""
    if not input_dir.exists() or not input_dir.is_dir():
        raise FileNotFoundError(f"Input directory not found: {input_dir}")

    files = sorted(input_dir.glob(pattern))
    return convert_batch(
        files,
        output_dir=output_dir,
        max_workers=max_workers,
        max_repairs=max_repairs,
        confidence_threshold=confidence_threshold,
        vector_store=vector_store,
        embedder=embedder,
        llm_client=llm_client,
        docs_dir=docs_dir,
        extract_templates=extract_templates,
        min_template_occurrences=min_template_occurrences,
    )
