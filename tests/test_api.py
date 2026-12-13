"""Integration tests for FastAPI endpoints in app/api.py."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.api import app
from app.rag import HashEmbeddingProvider, LocalVectorStore, ingest_chunks, load_harness_chunks

SPINNAKER_DIR = Path(__file__).resolve().parent.parent / "data" / "spinnaker"
DOCS_DIR = Path(__file__).resolve().parent.parent / "data" / "harness_docs"


def _make_client() -> TestClient:
    store = LocalVectorStore(":memory:")
    embedder = HashEmbeddingProvider()
    ingest_chunks(load_harness_chunks(DOCS_DIR), store=store, embedder=embedder)
    app.state.vector_store = store
    app.state.embedder = embedder
    return TestClient(app)


def test_health_and_mappings_endpoints() -> None:
    client = _make_client()

    home_resp = client.get("/")
    assert home_resp.status_code == 200
    assert "MigrateMate" in home_resp.text
    assert 'href="/icon.svg"' in home_resp.text
    assert 'href="/docs"' not in home_resp.text
    assert 'id="themeToggle"' in home_resp.text
    assert 'migratemate_theme' in home_resp.text
    assert ':root[data-theme="dark"]' in home_resp.text
    assert "themeToggle.addEventListener('click'" in home_resp.text

    for icon_path in ("/icon.svg", "/favicon.ico"):
        icon_resp = client.get(icon_path)
        assert icon_resp.status_code == 200
        assert "image/svg+xml" in icon_resp.headers["content-type"]
        assert "<svg" in icon_resp.text

    health_resp = client.get("/health")
    assert health_resp.status_code == 200
    health_data = health_resp.json()
    assert health_data["status"] == "ok"
    assert health_data["docs_count"] > 0
    assert health_data["stage_mappings_count"] >= 12

    mappings_resp = client.get("/mappings")
    assert mappings_resp.status_code == 200
    mappings_data = mappings_resp.json()
    assert "deployManifest" in mappings_data["stages"]
    assert "git" in mappings_data["triggers"]

    info_resp = client.get("/info")
    assert info_resp.status_code == 200
    info_data = info_resp.json()
    assert info_data["name"] == "MigrateMate"
    assert len(info_data["workflow_nodes"]) == 7
    assert info_data["diagrams"]["count"] == 4
    assert "flow_markdown" in info_data

    flow_resp = client.get("/info/flow")
    assert flow_resp.status_code == 200
    assert "text/markdown" in flow_resp.headers["content-type"]
    assert "```mermaid" in flow_resp.text


def test_convert_single_pipeline_endpoint() -> None:
    client = _make_client()
    raw = json.loads((SPINNAKER_DIR / "01_simple_k8s_deploy.json").read_text(encoding="utf-8"))

    resp = client.post("/convert", json={"pipeline": raw})
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "converted"
    assert data["schema_valid"] is True
    assert data["repairs_needed"] == 0
    assert data["needs_human_review"] is False
    assert data["unmapped_stages"] == []
    assert "pipeline:" in data["harness_yaml"]


def test_convert_batch_with_templates_endpoint() -> None:
    client = _make_client()
    p1 = json.loads((SPINNAKER_DIR / "01_simple_k8s_deploy.json").read_text(encoding="utf-8"))
    p2 = json.loads((SPINNAKER_DIR / "08_k8s_bluegreen_approval.json").read_text(encoding="utf-8"))
    p3 = json.loads((SPINNAKER_DIR / "11_k8s_canary_traffic.json").read_text(encoding="utf-8"))

    resp = client.post(
        "/convert/batch",
        json={
            "pipelines": [p1, p2, p3],
            "extract_templates": True,
            "min_template_occurrences": 2,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["summary"]["total"] == 3
    assert data["summary"]["schema_valid_count"] == 3
    assert data["template_report"]["templates_extracted"] >= 1


def test_api_falls_back_gracefully_when_pgvector_unreachable(monkeypatch, tmp_path) -> None:
    app.state.vector_store = None
    app.state.embedder = None
    app.state.db_error = None
    monkeypatch.setenv("VERCEL", "1")

    def _fail_create():
        raise RuntimeError("simulated unreachable IPv6 db")

    monkeypatch.setattr("app.api.create_vector_store", _fail_create)
    # Redirect /tmp fallback inside test via LocalVectorStore in tmp_path
    from app.rag.store import LocalVectorStore

    monkeypatch.setattr(
        "app.api._local_fallback_store",
        lambda: LocalVectorStore(tmp_path / "fallback.db"),
    )

    client = TestClient(app)
    assert client.get("/").status_code == 200
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["vector_store"] == "LocalVectorStore"
    assert "simulated unreachable" in health.json()["db_warning"]
