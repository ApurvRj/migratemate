"""Pytest configuration ensuring unit/integration tests stay isolated from local .env."""

from __future__ import annotations

import os

import pytest

# Prevent app/__init__.py from loading local developer .env credentials during pytest runs.
os.environ.setdefault("MIGRATEMATE_SKIP_DOTENV", "1")


@pytest.fixture(autouse=True)
def _isolate_env_from_developer_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in (
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "DATABASE_URL",
        "SUPABASE_DB_URL",
        "LLM_PROVIDER",
        "EMBEDDING_PROVIDER",
    ):
        monkeypatch.delenv(key, raising=False)
