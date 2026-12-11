# MigrateMate: Spinnaker-to-Harness Pipeline Converter

> An agentic AI tool that converts Spinnaker pipelines into validated Harness CD YAML, flagging risky conversions for human review.

![status](https://img.shields.io/badge/status-mvp%20complete-brightgreen) ![python](https://img.shields.io/badge/python-3.11+-blue)

## Problem Statement

Migrating hundreds of CI/CD pipelines by hand is slow and inconsistent. Engineers re-create each Spinnaker stage (deploy, manual judgment, canary, rollback) as Harness configuration, and small YAML mistakes only surface late in testing. At scale this delays modernization and drains engineering effort.

## Solution

MigrateMate takes a Spinnaker pipeline JSON and produces Harness YAML. It maps stages to Harness equivalents, retrieves schema docs and example templates (RAG), validates the output, and repairs errors in a loop. Low-confidence conversions are flagged for human review instead of being guessed.

## Architecture

```mermaid
flowchart LR
    A[Spinnaker pipeline JSON] --> B[Parser Node<br/>extract stages, triggers, params]
    B --> C[Stage Mapper<br/>Spinnaker stage to Harness step]
    C --> D[Retriever Node<br/>pgvector search]
    D --> E[(Harness docs and<br/>template examples)]
    E --> D
    D --> F[Generator Node<br/>LLM writes Harness YAML]
    F --> G[Validator Node<br/>schema and lint checks]
    G -- errors --> H[Repair Node<br/>fix using error messages]
    H --> G
    G -- valid --> I{Confidence<br/>high enough?}
    I -- Yes --> J[Converted YAML<br/>and conversion report]
    I -- No --> K[Flag for human review]
```

**Agent flow (LangGraph):**

1. **Parse:** read the pipeline JSON and extract stages, triggers, parameters, dependencies, and SpEL expressions.
2. **Map:** match each Spinnaker stage type to its Harness equivalent.
3. **Retrieve:** fetch relevant Harness schema docs and template examples from the vector store.
4. **Generate:** the LLM writes the Harness YAML, grounded in the retrieved context.
5. **Validate and repair:** check against the schema, feed errors back to the LLM, and retry up to a set limit.
6. **Gate:** low confidence or unmapped stages go to human review, with a report explaining why.

## Stage Mapping (starter)

| Spinnaker stage | Harness equivalent |
|---|---|
| Deploy (manifest / server group) | Deployment stage with Deploy step |
| Manual Judgment | Approval step |
| Canary Analysis | Canary strategy with Verify step |
| Rollback | Rollback steps / failure strategy |
| Run Job / Script | Shell Script or Run step |
| Webhook | HTTP step |

Extend this table as you cover more stage types. Unmapped stages should always trigger the human-review flag.

## Tech Stack

| Layer | Choice |
|---|---|
| Agent orchestration | LangGraph |
| LLM and embeddings | Google Gemini (`gemini-3.5-flash-lite`, `gemini-embedding-001`) |
| Vector store | Supabase (PostgreSQL + pgvector) |
| Validation | YAML schema validation (jsonschema / PyYAML) |
| API | FastAPI |
| Demo UI | Streamlit |
| Eval | pytest + labelled conversion set |

## Project Structure

```
migratemate/
├── app/
│   ├── graph.py          # LangGraph workflow
│   ├── schemas.py        # Pydantic models for parsed pipelines
│   ├── nodes/            # parse, map, retrieve, generate, validate, repair
│   ├── mappings.py       # stage mapping table
│   ├── prompts/          # system and task prompts
│   └── api.py            # FastAPI endpoints
├── data/
│   ├── spinnaker/        # public / synthetic Spinnaker pipeline JSONs
│   ├── expected/         # hand-written correct Harness YAML
│   └── harness_docs/     # docs and templates used for RAG
├── eval/
│   ├── cases.jsonl       # case id, input path, expected path, notes
│   └── run_eval.py       # validity, accuracy, repair, latency report
├── tests/                # pytest unit and integration tests
├── ui/streamlit_app.py
├── .env.example
├── pyproject.toml
├── requirements.txt
└── README.md
```

## Getting Started

```bash
git clone https://github.com/<your-username>/migratemate.git
cd migratemate
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-ui.txt

cp .env.example .env        # set GEMINI_API_KEY and Supabase DATABASE_URL
# Optional: run scripts/supabase_setup.sql in Supabase SQL Editor
python scripts/ingest.py --provider gemini
python eval/run_eval.py
python scripts/convert_batch.py --input-dir data/spinnaker --output-dir out/batch --extract-templates
uvicorn app.api:app --reload
streamlit run ui/streamlit_app.py
pytest -v
```

## Evaluation

Measured on 15 synthetic Spinnaker pipelines with hand-written expected Harness YAML in [eval/cases.jsonl](eval/cases.jsonl) using the offline deterministic generator and local hash-embedding vector store (live Gemini + Supabase pgvector runs require `GEMINI_API_KEY` and `DATABASE_URL`):

| Metric | Result |
|---|---|
| Schema-valid output on first attempt | 15 / 15 |
| Schema-valid after repair loop | 15 / 15 |
| Stage-mapping accuracy vs. expected YAML | 37 / 37 stages |
| Avg. repairs needed per pipeline | 0.0 |
| Flagged for human review (and correctly so) | 5 / 5 (gate accuracy: 15 / 15) |
| Avg. conversion time | 0.0057 seconds |
| Manual conversion time (estimate, not measured) | 15–30 minutes |

Dataset: 15 pipelines: 5 simple, 5 medium, 2 complex, 3 with stage types outside the mapping table (`terraformPlanApply`, `bake`, `evaluateVariables`, `checkPreconditions`).

## Roadmap

- [x] Parse Spinnaker JSON (stages, triggers, parameters)
- [x] Stage mapping table and tests
- [x] Ingest Harness docs and templates into pgvector
- [x] LangGraph workflow with validate-and-repair loop
- [x] Confidence gate and conversion report
- [x] Evaluation set and results table
- [x] Batch mode for converting many pipelines at once
- [x] Template extraction to reuse common steps across pipelines

## Author

**Apurv Raj**: AI/ML Engineer | [LinkedIn](#) | [GitHub](#) | [Portfolio](#)
