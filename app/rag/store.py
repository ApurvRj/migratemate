"""Vector store backends for Harness documentation (pgvector + local SQLite)."""

from __future__ import annotations

import json
import math
import os
import re
import sqlite3
import threading
from pathlib import Path
from typing import Protocol
from urllib.parse import quote

from app.rag.embeddings import EmbeddingProvider
from app.schemas import DocumentChunk, RetrievedDoc

DEFAULT_LOCAL_DB_PATH = Path(".migratemate_docs.db")


class VectorStore(Protocol):
    """Protocol shared by PostgreSQL pgvector and local SQLite vector stores."""

    def ensure_schema(self, dim: int) -> None:
        """Create required tables or extensions if missing."""

    def upsert(self, chunks: list[DocumentChunk], embeddings: list[list[float]]) -> int:
        """Insert or update chunks with their embedding vectors."""

    def search(self, query_embedding: list[float], top_k: int = 3) -> list[RetrievedDoc]:
        """Return the top_k most similar DocumentChunks ordered by cosine similarity."""

    def count(self) -> int:
        """Return total number of stored document chunks."""


class LocalVectorStore:
    """SQLite + NumPy cosine-similarity vector store for zero-dependency local dev/tests."""

    def __init__(self, db_path: str | Path = DEFAULT_LOCAL_DB_PATH) -> None:
        self.db_path = str(db_path)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row

    def ensure_schema(self, dim: int) -> None:
        with self._lock:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS harness_docs (
                    id TEXT PRIMARY KEY,
                    source TEXT NOT NULL,
                    title TEXT NOT NULL,
                    section TEXT NOT NULL,
                    tags_json TEXT NOT NULL,
                    content TEXT NOT NULL,
                    embedding_json TEXT NOT NULL,
                    dim INTEGER NOT NULL
                )
                """
            )
            self._conn.commit()

    def upsert(self, chunks: list[DocumentChunk], embeddings: list[list[float]]) -> int:
        if len(chunks) != len(embeddings):
            raise ValueError("chunks and embeddings must have identical lengths.")
        if not chunks:
            return 0

        with self._lock:
            self.ensure_schema(len(embeddings[0]))
            rows = [
                (
                    chunk.id,
                    chunk.source,
                    chunk.title,
                    chunk.section,
                    json.dumps(chunk.tags),
                    chunk.content,
                    json.dumps(vec),
                    len(vec),
                )
                for chunk, vec in zip(chunks, embeddings)
            ]
            self._conn.executemany(
                """
                INSERT INTO harness_docs (
                    id, source, title, section, tags_json, content, embedding_json, dim
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    source = excluded.source,
                    title = excluded.title,
                    section = excluded.section,
                    tags_json = excluded.tags_json,
                    content = excluded.content,
                    embedding_json = excluded.embedding_json,
                    dim = excluded.dim
                """,
                rows,
            )
            self._conn.commit()
        return len(rows)

    def search(self, query_embedding: list[float], top_k: int = 3) -> list[RetrievedDoc]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, source, title, section, tags_json, content, embedding_json FROM harness_docs"
            ).fetchall()
        if not rows or top_k <= 0:
            return []

        q_norm = math.sqrt(sum(x * x for x in query_embedding))
        if q_norm == 0.0:
            return []
        q = [x / q_norm for x in query_embedding]

        scored: list[tuple[float, sqlite3.Row]] = []
        for row in rows:
            vec = json.loads(row["embedding_json"])
            if len(vec) != len(q):
                continue
            v_norm = math.sqrt(sum(x * x for x in vec))
            if v_norm == 0.0:
                continue
            score = sum(a * b for a, b in zip(q, vec)) / v_norm
            scored.append((score, row))

        scored.sort(key=lambda item: item[0], reverse=True)
        results: list[RetrievedDoc] = []
        for score, row in scored[:top_k]:
            results.append(
                RetrievedDoc(
                    id=row["id"],
                    source=row["source"],
                    title=row["title"],
                    section=row["section"],
                    tags=json.loads(row["tags_json"]),
                    content=row["content"],
                    score=round(score, 4),
                )
            )
        return results

    def count(self) -> int:
        with self._lock:
            try:
                row = self._conn.execute("SELECT COUNT(*) AS cnt FROM harness_docs").fetchone()
                return int(row["cnt"]) if row else 0
            except sqlite3.OperationalError:
                return 0

    def close(self) -> None:
        self._conn.close()


def normalize_postgres_dsn(dsn: str) -> str:
    """Normalize PostgreSQL/Supabase DSNs, encode special password chars, and ensure SSL."""
    normalized = dsn.strip().replace("postgresql+psycopg://", "postgresql://", 1)
    if "://" in normalized:
        scheme, rest = normalized.split("://", 1)
        if "@" in rest:
            userinfo, host_and_path = rest.rsplit("@", 1)
            if ":" in userinfo:
                user, raw_password = userinfo.split(":", 1)
                if re.search(r"%[0-9A-Fa-f]{2}", raw_password):
                    encoded_pw = raw_password.replace("@", "%40")
                else:
                    encoded_pw = quote(raw_password, safe="")
                normalized = f"{scheme}://{user}:{encoded_pw}@{host_and_path}"

    if (
        ("supabase.co" in normalized or "supabase.com" in normalized)
        and "sslmode=" not in normalized
    ):
        sep = "&" if "?" in normalized else "?"
        normalized = f"{normalized}{sep}sslmode=require"
    if (
        (normalized.startswith("postgres://") or normalized.startswith("postgresql://"))
        and "connect_timeout=" not in normalized
    ):
        sep = "&" if "?" in normalized else "?"
        normalized = f"{normalized}{sep}connect_timeout=5"
    return normalized


class PgVectorStore:
    """PostgreSQL / Supabase pgvector store using cosine distance (`<=>`)."""

    def __init__(self, dsn: str, table_name: str = "harness_docs") -> None:
        try:
            import psycopg
            from pgvector.psycopg import register_vector
        except ImportError as exc:
            raise ImportError(
                "psycopg and pgvector are required for PgVectorStore. "
                "Install them with `pip install 'psycopg[binary]' pgvector`."
            ) from exc

        self._psycopg = psycopg
        self._register_vector = register_vector
        self.dsn = normalize_postgres_dsn(dsn)
        self.table_name = table_name

    def _connect(self):
        conn = self._psycopg.connect(self.dsn)
        conn.execute("SET search_path TO public, extensions")
        self._register_vector(conn)
        return conn

    def ensure_schema(self, dim: int) -> None:
        with self._psycopg.connect(self.dsn) as conn:
            conn.execute("SET search_path TO public, extensions")
            has_vector = conn.execute(
                "SELECT 1 FROM pg_type WHERE typname = 'vector'"
            ).fetchone()
            if not has_vector:
                conn.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA extensions")
            conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {self.table_name} (
                    id TEXT PRIMARY KEY,
                    source TEXT NOT NULL,
                    title TEXT NOT NULL,
                    section TEXT NOT NULL,
                    tags JSONB NOT NULL DEFAULT '[]'::jsonb,
                    content TEXT NOT NULL,
                    embedding vector({dim}) NOT NULL
                )
                """
            )
            conn.commit()

    def upsert(self, chunks: list[DocumentChunk], embeddings: list[list[float]]) -> int:
        if len(chunks) != len(embeddings):
            raise ValueError("chunks and embeddings must have identical lengths.")
        if not chunks:
            return 0

        self.ensure_schema(len(embeddings[0]))
        with self._connect() as conn:
            with conn.cursor() as cur:
                for chunk, vec in zip(chunks, embeddings):
                    cur.execute(
                        f"""
                        INSERT INTO {self.table_name} (
                            id, source, title, section, tags, content, embedding
                        ) VALUES (%s, %s, %s, %s, %s::jsonb, %s, %s)
                        ON CONFLICT (id) DO UPDATE SET
                            source = EXCLUDED.source,
                            title = EXCLUDED.title,
                            section = EXCLUDED.section,
                            tags = EXCLUDED.tags,
                            content = EXCLUDED.content,
                            embedding = EXCLUDED.embedding
                        """,
                        (
                            chunk.id,
                            chunk.source,
                            chunk.title,
                            chunk.section,
                            json.dumps(chunk.tags),
                            chunk.content,
                            vec,
                        ),
                    )
            conn.commit()
        return len(chunks)

    def search(self, query_embedding: list[float], top_k: int = 3) -> list[RetrievedDoc]:
        if top_k <= 0:
            return []
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT id, source, title, section, tags, content,
                       1 - (embedding <=> %s::vector) AS score
                FROM {self.table_name}
                ORDER BY embedding <=> %s::vector
                LIMIT %s
                """,
                (query_embedding, query_embedding, top_k),
            ).fetchall()

        results: list[RetrievedDoc] = []
        for row in rows:
            doc_id, source, title, section, tags, content, score = row
            results.append(
                RetrievedDoc(
                    id=doc_id,
                    source=source,
                    title=title,
                    section=section,
                    tags=list(tags or []),
                    content=content,
                    score=round(float(score), 4),
                )
            )
        return results

    def count(self) -> int:
        with self._connect() as conn:
            row = conn.execute(f"SELECT COUNT(*) FROM {self.table_name}").fetchone()
            return int(row[0]) if row else 0


def create_vector_store(database_url: str | None = None) -> VectorStore:
    """Create PgVectorStore for PostgreSQL/Supabase URLs, or LocalVectorStore fallback."""
    url = (
        database_url
        if database_url is not None
        else (os.getenv("DATABASE_URL") or os.getenv("SUPABASE_DB_URL") or "")
    ).strip()
    if url.startswith("postgres://") or url.startswith("postgresql"):
        return PgVectorStore(dsn=url)
    if url.startswith("sqlite:///"):
        return LocalVectorStore(db_path=url.removeprefix("sqlite:///"))
    if url:
        return LocalVectorStore(db_path=url)
    if os.getenv("VERCEL") == "1":
        return LocalVectorStore(db_path="/tmp/.migratemate_docs.db")
    return LocalVectorStore(db_path=DEFAULT_LOCAL_DB_PATH)


def ingest_chunks(
    chunks: list[DocumentChunk],
    store: VectorStore,
    embedder: EmbeddingProvider,
) -> int:
    """Embed and upsert document chunks into the configured vector store."""
    if not chunks:
        return 0
    embeddings = embedder.embed_texts([c.content for c in chunks])
    return store.upsert(chunks, embeddings)
