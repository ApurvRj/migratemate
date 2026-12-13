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

-- Public RLS policy: documentation is readable only through an authenticated role.
-- Service-role ingestion bypasses RLS and must never be exposed to browser clients.
ALTER TABLE public.harness_docs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.harness_docs FORCE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.harness_docs FROM anon;
GRANT SELECT ON TABLE public.harness_docs TO authenticated;

DROP POLICY IF EXISTS harness_docs_authenticated_read ON public.harness_docs;
CREATE POLICY harness_docs_authenticated_read
    ON public.harness_docs
    FOR SELECT
    TO authenticated
    USING (true);
