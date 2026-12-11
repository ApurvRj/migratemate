"""Unit tests for Step 3: Harness docs ingestion and RAG retriever node."""

from __future__ import annotations

from pathlib import Path

from app.nodes.map import map_node, map_pipeline_stages
from app.nodes.parse import parse_node, parse_spinnaker_pipeline
from app.nodes.retrieve import retrieve_for_plan, retrieve_node
from app.rag import (
    HashEmbeddingProvider,
    LocalVectorStore,
    chunk_markdown_file,
    create_vector_store,
    ingest_chunks,
    load_harness_chunks,
)
from scripts.ingest import ingest_harness_docs

DOCS_DIR = Path(__file__).resolve().parent.parent / "data" / "harness_docs"
SPINNAKER_DIR = Path(__file__).resolve().parent.parent / "data" / "spinnaker"


def test_chunk_markdown_preserves_yaml_code_blocks() -> None:
    chunks = chunk_markdown_file(DOCS_DIR / "02_k8s_deploy_and_service.md")
    assert len(chunks) == 3
    assert chunks[0].section == "K8sRollingDeploy Deployment Stage"
    assert "K8sRollingDeploy" in chunks[0].tags
    assert "```yaml" in chunks[0].content


def test_ingest_and_retrieve_relevant_harness_docs(tmp_path: Path) -> None:
    db_path = tmp_path / "test_docs.db"
    count = ingest_harness_docs(
        docs_dir=DOCS_DIR,
        database_url=f"sqlite:///{db_path}",
        provider="hash",
    )
    assert count == len(load_harness_chunks(DOCS_DIR))
    assert count >= 10

    store = create_vector_store(database_url=f"sqlite:///{db_path}")
    embedder = HashEmbeddingProvider()

    parsed = parse_spinnaker_pipeline(SPINNAKER_DIR / "02_canary_with_approval.json")
    plan = map_pipeline_stages(parsed)

    docs = retrieve_for_plan(plan, store=store, embedder=embedder, max_total_docs=6)
    assert docs
    assert len(docs) <= 6

    sections = {d.section for d in docs}
    assert any("HarnessApproval" in s for s in sections)
    assert any("Verify" in s or "Canary" in s for s in sections)
    assert any("Http" in s for s in sections)


def test_upsert_is_idempotent() -> None:
    chunks = load_harness_chunks(DOCS_DIR)
    embedder = HashEmbeddingProvider()
    store = LocalVectorStore(":memory:")

    first = ingest_chunks(chunks, store=store, embedder=embedder)
    second = ingest_chunks(chunks, store=store, embedder=embedder)

    assert first == second == store.count()


def test_retrieve_node_auto_ingests_and_returns_docs(tmp_path: Path) -> None:
    store = LocalVectorStore(tmp_path / "auto.db")
    embedder = HashEmbeddingProvider()

    state = parse_node(
        {
            "raw_pipeline": (SPINNAKER_DIR / "01_simple_k8s_deploy.json").read_text(
                encoding="utf-8"
            )
        }
    )
    state = {**state, **map_node(state), "vector_store": store, "embedder": embedder}
    out = retrieve_node(state)

    assert out["retrieve_error"] is None
    assert store.count() > 0
    assert len(out["retrieved_docs"]) > 0
    assert any("K8sRollingDeploy" in doc["content"] for doc in out["retrieved_docs"])

    missing = retrieve_node({})
    assert missing["retrieved_docs"] == []
    assert "Missing 'mapped_plan'" in missing["retrieve_error"]
