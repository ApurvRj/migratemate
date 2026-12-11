"""Retriever node that fetches Harness docs and templates for a mapped pipeline plan."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from app.rag import (
    EmbeddingProvider,
    VectorStore,
    create_vector_store,
    get_embedding_provider,
    ingest_chunks,
    load_harness_chunks,
)
from app.schemas import MappedPipelinePlan, RetrievedDoc

DEFAULT_DOCS_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "harness_docs"


def retrieve_docs(
    queries: list[str],
    store: VectorStore,
    embedder: EmbeddingProvider,
    top_k_per_query: int = 3,
    max_total_docs: int = 8,
) -> list[RetrievedDoc]:
    """Query the vector store and return deduplicated top-scoring doc chunks."""
    if not queries:
        return []

    query_embeddings = embedder.embed_texts(queries)
    best_by_id: dict[str, RetrievedDoc] = {}

    for q_vec in query_embeddings:
        hits = store.search(q_vec, top_k=top_k_per_query)
        for doc in hits:
            existing = best_by_id.get(doc.id)
            if existing is None or doc.score > existing.score:
                best_by_id[doc.id] = doc

    ranked = sorted(best_by_id.values(), key=lambda d: d.score, reverse=True)
    return ranked[:max_total_docs]


def retrieve_for_plan(
    plan: MappedPipelinePlan | Mapping[str, Any],
    store: VectorStore | None = None,
    embedder: EmbeddingProvider | None = None,
    docs_dir: Path = DEFAULT_DOCS_DIR,
    top_k_per_query: int = 3,
    max_total_docs: int = 8,
) -> list[RetrievedDoc]:
    """Retrieve relevant Harness docs for a MappedPipelinePlan, auto-ingesting if empty."""
    resolved_plan = (
        plan if isinstance(plan, MappedPipelinePlan) else MappedPipelinePlan.model_validate(plan)
    )
    resolved_embedder = embedder or get_embedding_provider()
    resolved_store = store or create_vector_store()

    if resolved_store.count() == 0 and docs_dir.exists():
        chunks = load_harness_chunks(docs_dir)
        ingest_chunks(chunks, store=resolved_store, embedder=resolved_embedder)

    return retrieve_docs(
        queries=resolved_plan.retrieval_queries,
        store=resolved_store,
        embedder=resolved_embedder,
        top_k_per_query=top_k_per_query,
        max_total_docs=max_total_docs,
    )


def retrieve_node(state: Mapping[str, Any]) -> dict[str, Any]:
    """LangGraph-compatible node that retrieves Harness docs for `mapped_plan`."""
    mapped_plan = state.get("mapped_plan")
    if mapped_plan is None:
        return {
            "retrieved_docs": [],
            "retrieve_error": "Missing 'mapped_plan' in workflow state.",
        }

    docs = retrieve_for_plan(
        plan=mapped_plan,
        store=state.get("vector_store"),
        embedder=state.get("embedder"),
    )
    return {
        "retrieved_docs": [doc.model_dump() for doc in docs],
        "retrieve_error": None,
    }
