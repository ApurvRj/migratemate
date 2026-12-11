"""Tests for Gemini LLM/embeddings providers, dotenv loader, and Supabase DSN handling."""

from __future__ import annotations

import math
import os
from types import SimpleNamespace

import pytest

from app.config import load_env
from app.llm import (
    DeterministicYAMLClient,
    GeminiYAMLClient,
    get_yaml_client,
)
from app.nodes.map import map_pipeline_stages
from app.nodes.parse import parse_spinnaker_pipeline
from app.rag.embeddings import (
    GeminiEmbeddingProvider,
    HashEmbeddingProvider,
    get_embedding_provider,
)
from app.rag.store import LocalVectorStore, normalize_postgres_dsn


class _FakeGeminiModels:
    def __init__(self) -> None:
        self.generate_calls: list[dict] = []
        self.embed_calls: list[dict] = []

    def generate_content(self, **kwargs):
        self.generate_calls.append(kwargs)
        yaml_text = """```yaml
pipeline:
  name: Test Pipe
  identifier: Test_Pipe
  projectIdentifier: proj
  orgIdentifier: default
  stages: []
```"""
        return SimpleNamespace(text=yaml_text)

    def embed_content(self, **kwargs):
        self.embed_calls.append(kwargs)
        contents = kwargs["contents"]
        return SimpleNamespace(
            embeddings=[
                SimpleNamespace(values=[1.0] * 384)
                for _ in contents
            ]
        )


def test_gemini_yaml_client_strips_fences_and_passes_model() -> None:
    fake_client = SimpleNamespace(models=_FakeGeminiModels())
    client = GeminiYAMLClient(
        api_key="test-key",
        model="gemini-2.5-flash",
        client=fake_client,
    )
    parsed = parse_spinnaker_pipeline(
        {"name": "Demo", "application": "app", "stages": [{"refId": "1", "name": "Wait", "type": "wait"}]}
    )
    plan = map_pipeline_stages(parsed)

    out = client.generate(parsed, plan, [])
    assert out.startswith("pipeline:")
    assert "```" not in out
    assert fake_client.models.generate_calls[0]["model"] == "gemini-2.5-flash"

    repaired = client.repair(out, ["some error"], parsed, plan, [])
    assert repaired.startswith("pipeline:")
    assert len(fake_client.models.generate_calls) == 2


def test_gemini_embedding_provider_normalizes_vectors() -> None:
    fake_client = SimpleNamespace(models=_FakeGeminiModels())
    embedder = GeminiEmbeddingProvider(
        api_key="test-key",
        model="gemini-embedding-001",
        dim=384,
        client=fake_client,
    )
    vectors = embedder.embed_texts(["Harness K8sRollingDeploy", "HarnessApproval step"])
    assert len(vectors) == 2
    assert len(vectors[0]) == 384
    norm = math.sqrt(sum(v * v for v in vectors[0]))
    assert pytest.approx(norm, rel=1e-5) == 1.0
    assert fake_client.models.embed_calls[0]["model"] == "gemini-embedding-001"


def test_provider_selection_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    monkeypatch.delenv("EMBEDDING_PROVIDER", raising=False)

    assert isinstance(get_yaml_client(), DeterministicYAMLClient)
    assert isinstance(get_embedding_provider(), HashEmbeddingProvider)

    # Placeholder key from .env.example should safely fall back offline.
    monkeypatch.setenv("GEMINI_API_KEY", "your-gemini-api-key-here")
    assert isinstance(get_yaml_client(), DeterministicYAMLClient)
    assert isinstance(get_embedding_provider(), HashEmbeddingProvider)

    # Real-looking API key selects Gemini clients.
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSyExampleKey12345")
    assert isinstance(get_yaml_client(), GeminiYAMLClient)
    assert isinstance(get_embedding_provider(), GeminiEmbeddingProvider)


def test_supabase_dsn_normalization() -> None:
    pooler = "postgresql+psycopg://postgres.proj:pw@aws-0-us-east-1.pooler.supabase.com:6543/postgres"
    assert normalize_postgres_dsn(pooler) == (
        "postgresql://postgres.proj:pw@aws-0-us-east-1.pooler.supabase.com:6543/postgres?sslmode=require&connect_timeout=5"
    )

    direct = "postgresql://postgres:pw@db.proj.supabase.co:5432/postgres?connect_timeout=10"
    assert normalize_postgres_dsn(direct) == (
        "postgresql://postgres:pw@db.proj.supabase.co:5432/postgres?connect_timeout=10&sslmode=require"
    )

    already_ssl = "postgresql://postgres:pw@db.proj.supabase.co:5432/postgres?sslmode=verify-full"
    assert normalize_postgres_dsn(already_ssl) == f"{already_ssl}&connect_timeout=5"

    unencoded_at = "postgresql://postgres:my@pass#1@db.proj.supabase.co:5432/postgres"
    assert normalize_postgres_dsn(unencoded_at) == (
        "postgresql://postgres:my%40pass%231@db.proj.supabase.co:5432/postgres?sslmode=require&connect_timeout=5"
    )

    local_store = LocalVectorStore(":memory:")
    assert local_store.count() == 0


def test_load_env_reads_dotenv_file(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MIGRATEMATE_SKIP_DOTENV", raising=False)
    monkeypatch.delenv("TEST_GEMINI_KEY", raising=False)
    monkeypatch.setenv("EXISTING_KEY", "from-shell")

    env_file = tmp_path / ".env"
    env_file.write_text(
        "# comment\nTEST_GEMINI_KEY='AIza_abc123'\nEXISTING_KEY=from-file\n",
        encoding="utf-8",
    )

    assert load_env(env_file) is True
    assert os.environ["TEST_GEMINI_KEY"] == "AIza_abc123"
    assert os.environ["EXISTING_KEY"] == "from-shell"
    monkeypatch.delenv("TEST_GEMINI_KEY", raising=False)
