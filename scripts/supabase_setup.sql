-- Run once in Supabase Dashboard -> SQL Editor to enable pgvector and create the table.
CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA extensions;

CREATE TABLE IF NOT EXISTS public.harness_docs (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    title TEXT NOT NULL,
    section TEXT NOT NULL,
    tags JSONB NOT NULL DEFAULT '[]'::jsonb,
    content TEXT NOT NULL,
    embedding extensions.vector(384) NOT NULL
);

CREATE INDEX IF NOT EXISTS harness_docs_embedding_idx
    ON public.harness_docs
    USING hnsw (embedding extensions.vector_cosine_ops);
