"""Ingest Harness documentation and YAML templates into the vector store."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.rag import create_vector_store, get_embedding_provider, ingest_chunks, load_harness_chunks


def ingest_harness_docs(
    docs_dir: Path = PROJECT_ROOT / "data" / "harness_docs",
    database_url: str | None = None,
    provider: str | None = None,
) -> int:
    """Load, embed, and upsert all Harness documentation chunks."""
    chunks = load_harness_chunks(docs_dir)
    embedder = get_embedding_provider(provider=provider)
    store = create_vector_store(database_url=database_url)
    return ingest_chunks(chunks, store=store, embedder=embedder)


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingest Harness docs into pgvector/local store.")
    parser.add_argument(
        "--docs-dir",
        type=Path,
        default=PROJECT_ROOT / "data" / "harness_docs",
        help="Directory containing Harness markdown docs and templates.",
    )
    parser.add_argument(
        "--database-url",
        type=str,
        default=None,
        help="PostgreSQL pgvector DSN or SQLite path. Defaults to DATABASE_URL env var or local SQLite.",
    )
    parser.add_argument(
        "--provider",
        type=str,
        default=None,
        choices=["auto", "gemini", "hash"],
        help="Embedding provider override.",
    )
    args = parser.parse_args()

    count = ingest_harness_docs(
        docs_dir=args.docs_dir,
        database_url=args.database_url,
        provider=args.provider,
    )
    print(f"Ingested {count} Harness doc chunks from {args.docs_dir}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
