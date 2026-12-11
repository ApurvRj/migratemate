# MigrateMate: Architecture & Execution Flow

**MigrateMate** is an agentic AI pipeline converter that transforms **Spinnaker pipeline JSON** into schema-validated **Harness CD YAML**, using Retrieval-Augmented Generation (**Supabase `pgvector`** + **Google Gemini**), a bounded validate-and-repair loop (**LangGraph**), and a deterministic confidence gate that flags risky or unmapped stages for human review.

---

## 1. High-Level System Architecture

```mermaid
flowchart LR
    subgraph Clients["Entry Points"]
        UI["Streamlit UI<br/>ui/streamlit_app.py"]
        API["FastAPI Service<br/>app/api.py"]
        CLI["CLI Scripts<br/>scripts/ & eval/"]
    end

    subgraph Core["LangGraph Pipeline (app/graph.py)"]
        P["Parse Node<br/>app/nodes/parse.py"]
        M["Map Node<br/>app/nodes/map.py"]
        R["Retrieve Node<br/>app/nodes/retrieve.py"]
        G["Generate Node<br/>app/nodes/generate.py"]
        V["Validate Node<br/>app/nodes/validate.py"]
        RP["Repair Node<br/>app/nodes/repair.py"]
        GT["Gate Node<br/>app/nodes/gate.py"]
    end

    subgraph Infra["AI & Vector Storage"]
        DB[("Supabase PostgreSQL<br/>+ pgvector (harness_docs)")]
        DOCS["Harness Docs & Templates<br/>data/harness_docs/*.md"]
        LLM["Google Gemini<br/>gemini-3.5-flash-lite<br/>+ gemini-embedding-001"]
    end

    subgraph Post["Batch & Reuse"]
        B["Batch Runner<br/>app/batch.py"]
        T["Template Extractor<br/>app/templates.py"]
    end

    UI --> Core
    API --> Core
    CLI --> Core
    CLI --> B

    DOCS -->|scripts/ingest.py| DB
    R <-->|"Cosine similarity search"| DB
    R <-->|Embed queries| LLM
    G <-->|Synthesize YAML| LLM
    RP <-->|Fix errors| LLM

    B --> Core
    B --> T
```

---

## 2. LangGraph Conversion & Repair Flowchart

Every single-pipeline conversion runs through the compiled `StateGraph` in [app/graph.py](app/graph.py):

```mermaid
flowchart TD
    START([START: raw_pipeline JSON]) --> PARSE["1. Parse Node<br/>Validate JSON, extract triggers/params,<br/>compute topological execution_layers,<br/>extract SpEL expressions"]

    PARSE --> CHECK_PARSE{parse_error?}
    CHECK_PARSE -- Yes --> GATE["7. Gate Node<br/>status = 'failed'<br/>confidence = 0.0"]
    CHECK_PARSE -- No --> MAP["2. Map Node<br/>Match 13 Spinnaker stages & 5 triggers<br/>Translate simple SpEL -> Harness JEXL<br/>Flag unmapped stages & complex SpEL"]

    MAP --> RETRIEVE["3. Retrieve Node<br/>Query Supabase pgvector (or SQLite fallback)<br/>for top Harness docs & YAML snippets"]

    RETRIEVE --> GENERATE["4. Generate Node<br/>GeminiYAMLClient (or DeterministicYAMLClient)<br/>writes Harness CD YAML"]

    GENERATE --> VALIDATE["5. Validate Node<br/>PyYAML syntax + Draft202012Validator<br/>+ semantic lints (unique IDs, steps, SpEL)"]

    VALIDATE --> CHECK_VALID{schema_valid?}
    CHECK_VALID -- Yes --> GATE
    CHECK_VALID -- No --> CHECK_RETRIES{"repair_attempts < max_repairs<br/>(default: 3)?"}

    CHECK_RETRIES -- Yes --> REPAIR["6. Repair Node<br/>Send validation errors + previous YAML<br/>+ retrieved docs back to LLM;<br/>increment repair_attempts"]
    REPAIR --> VALIDATE

    CHECK_RETRIES -- No --> GATE

    GATE --> CHECK_REVIEW{"schema_valid AND<br/>not needs_human_review AND<br/>confidence >= threshold (0.75)?"}
    CHECK_REVIEW -- Yes --> OUT_OK(["status: 'converted'<br/>Harness YAML + ConversionReport"])
    CHECK_REVIEW -- No & Valid --> OUT_REV(["status: 'needs_review'<br/>Flagged YAML + review_reasons"])
    CHECK_REVIEW -- Invalid --> OUT_FAIL(["status: 'failed'<br/>validation_errors + review_reasons"])
```

---

## 3. Request Sequence Diagram (RAG + Repair Loop)

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant API as FastAPI / Streamlit
    participant Graph as LangGraph (app/graph.py)
    participant DB as Supabase pgvector
    participant Gemini as Google Gemini API
    participant Val as Validator & Gate

    User->>API: Submit Spinnaker pipeline JSON
    API->>Graph: run_migration(raw_pipeline)
    Graph->>Graph: parse_node -> execution_layers + SpEL
    Graph->>Graph: map_node -> MappedPipelinePlan + queries
    Graph->>Gemini: embed_content(queries, model=gemini-embedding-001, dim=384)
    Gemini-->>Graph: query vectors (384-d)
    Graph->>DB: SELECT ... ORDER BY embedding <=> query_vec LIMIT 3
    DB-->>Graph: Top Harness doc chunks & YAML templates
    Graph->>Gemini: generate_content(plan + docs, model=gemini-3.5-flash-lite)
    Gemini-->>Graph: Harness CD YAML
    Graph->>Val: validate_harness_yaml(yaml)
    alt Validation errors found
        Val-->>Graph: schema_valid=False, errors=[...]
        Graph->>Gemini: repair(previous_yaml, errors, docs)
        Gemini-->>Graph: Repaired YAML
        Graph->>Val: re-validate
    end
    Val-->>Graph: gate_node -> status, confidence, review_reasons
    Graph-->>API: ConversionReport
    API-->>User: JSON report + downloadable Harness YAML
```

---

## 4. Batch Conversion & Template Extraction Flow

For migrating an entire repository of pipelines at once (`scripts/convert_batch.py` or `POST /convert/batch`):

```mermaid
flowchart LR
    IN["Spinnaker JSON Folder<br/>data/spinnaker/*.json"] --> PRE["Pre-ingest Harness docs once<br/>into shared VectorStore"]
    PRE --> POOL["ThreadPoolExecutor<br/>run_migration() per pipeline"]
    POOL --> YAMLS["Converted Harness YAMLs<br/>out/batch/*.yaml"]
    POOL --> REPORT["batch_report.json<br/>aggregate counts & latency"]
    POOL --> QUEUE["review_queue.json<br/>needs_review + failed<br/>sorted by lowest confidence"]
    YAMLS --> TPL["Template Extractor<br/>app/templates.py<br/>group by (stage_type, step_type)"]
    TPL --> TPL_OUT["templates/tpl_*.yaml<br/>type: Step, varying fields parameterized"]
    TPL --> REWRITE["rewritten/*.yaml<br/>pipelines using templateRef"]
```

---

## 5. Confidence Gate Formula

Implemented in [app/nodes/gate.py](app/nodes/gate.py):

```text
raw_score = (0.85 * mapping_confidence) + (0.15 * retrieval_coverage)
            - min(0.24, 0.08 * repair_attempts)
            - min(0.20, 0.05 * len(validation_warnings))
```

- If `not schema_valid`: capped at **`0.40`** (`status = "failed"`).
- If `unmapped_stages` is non-empty: capped at **`0.65`** and `needs_human_review = True`.
- Any leftover complex SpEL (e.g. `#stage(...)`), unmapped trigger, or `confidence < 0.75` sets `status = "needs_review"`.
- Otherwise, `status = "converted"`.

---

## 6. Key Modules & API Routes

| Component | Path | Purpose |
|---|---|---|
| LangGraph Workflow | [app/graph.py](app/graph.py) | `StateGraph` wiring `parse -> map -> retrieve -> generate -> validate <-> repair -> gate` |
| Parser & DAG | [app/nodes/parse.py](app/nodes/parse.py) | Parses triggers, parameters, artifacts, topological `execution_layers`, and SpEL |
| Stage Mapper | [app/mappings.py](app/mappings.py) | `13` Spinnaker stage mappings, `5` trigger mappings, deterministic SpEL rules |
| RAG Store | [app/rag/store.py](app/rag/store.py) | Supabase `PgVectorStore` (`<=>` cosine search) + SQLite `LocalVectorStore` fallback |
| Embeddings | [app/rag/embeddings.py](app/rag/embeddings.py) | `GeminiEmbeddingProvider` (`384`-d) + offline `HashEmbeddingProvider` (`384`-d) |
| LLM Client | [app/llm.py](app/llm.py) | `GeminiYAMLClient` (with `503`/`429` model fallback) + `DeterministicYAMLClient` |
| Validator | [app/nodes/validate.py](app/nodes/validate.py) | `jsonschema.Draft202012Validator` + Harness semantic lints |
| Batch & Templates | [app/batch.py](app/batch.py), [app/templates.py](app/templates.py) | Concurrent batch migration + cross-pipeline Step Template extraction |
| FastAPI Service | [app/api.py](app/api.py) | `/health`, `/info`, `/info/flow`, `/mappings`, `/convert`, `/convert/batch` |
| Demo UI | [ui/streamlit_app.py](ui/streamlit_app.py) | Interactive converter, batch runner, template viewer, and flow/info explorer |
