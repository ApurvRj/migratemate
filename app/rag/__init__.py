"""RAG chunking, embedding, and vector store utilities for Harness docs."""

from app.rag.chunker import chunk_markdown_file, load_harness_chunks
from app.rag.embeddings import (
    EmbeddingProvider,
    GeminiEmbeddingProvider,
    HashEmbeddingProvider,
    get_embedding_provider,
)
from app.rag.store import (
    LocalVectorStore,
    PgVectorStore,
    VectorStore,
    create_vector_store,
    ingest_chunks,
    normalize_postgres_dsn,
)

__all__ = [
    "EmbeddingProvider",
    "GeminiEmbeddingProvider",
    "HashEmbeddingProvider",
    "LocalVectorStore",
    "PgVectorStore",
    "VectorStore",
    "chunk_markdown_file",
    "create_vector_store",
    "get_embedding_provider",
    "ingest_chunks",
    "load_harness_chunks",
    "normalize_postgres_dsn",
]
