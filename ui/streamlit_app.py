"""Streamlit demo UI for MigrateMate: Spinnaker-to-Harness Pipeline Converter."""

from __future__ import annotations

import html
import sys
from pathlib import Path

import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.batch import convert_batch
from app.graph import run_migration
from app.info import get_project_info
from app.mappings import STAGE_MAPPINGS, TRIGGER_MAPPINGS
from app.rag import (
    create_vector_store,
    get_embedding_provider,
    ingest_chunks,
    load_harness_chunks,
)
from app.templates import extract_common_templates

SPINNAKER_DIR = PROJECT_ROOT / "data" / "spinnaker"
DOCS_DIR = PROJECT_ROOT / "data" / "harness_docs"

st.set_page_config(
    page_title="MigrateMate — Spinnaker to Harness CD",
    page_icon="🔀",
    layout="wide",
)

if "theme" not in st.session_state:
    st.session_state.theme = "light"

dark_mode = st.session_state.theme == "dark"

theme_css = """
<style>
  :root { color-scheme: light; }
  .stApp, [data-testid="stSidebar"] {
    background: #f4f7f5;
    color: #17231c;
  }
  [data-testid="stHeader"] { background: rgba(255,255,255,.94); }
  [data-testid="stSidebar"] { border-right: 1px solid #d9e3dc; }
  [data-testid="stMetric"], [data-testid="stExpander"], .stCodeBlock,
  [data-testid="stDataFrame"] {
    border-radius: 8px;
  }
</style>
""" if not dark_mode else """
<style>
  :root { color-scheme: dark; }
  .stApp, [data-testid="stSidebar"] {
    background: #101712;
    color: #edf4ef;
  }
  [data-testid="stHeader"] { background: rgba(24,33,27,.96); }
  [data-testid="stSidebar"] { border-right: 1px solid #33443a; }
  [data-testid="stMetric"], [data-testid="stExpander"], .stCodeBlock,
  [data-testid="stDataFrame"] {
    background: #18211b;
    border: 1px solid #33443a;
    border-radius: 8px;
  }
  [data-testid="stTextArea"] textarea,
  [data-testid="stTextInput"] input,
  [data-baseweb="select"] > div {
    background: #18211b !important;
    color: #edf4ef !important;
  }
  .stCodeBlock { border: 1px solid #33443a; }
</style>
"""
st.markdown(theme_css, unsafe_allow_html=True)


@st.cache_resource
def _get_rag_resources():
    embedder = get_embedding_provider()
    store = create_vector_store()
    if store.count() == 0 and DOCS_DIR.exists():
        ingest_chunks(load_harness_chunks(DOCS_DIR), store=store, embedder=embedder)
    return store, embedder


st.title("MigrateMate: Spinnaker → Harness CD Converter")
st.caption(
    "LangGraph pipeline with deterministic stage mapping, RAG grounding, "
    "schema validation/repair, confidence gating, and template extraction."
)

with st.sidebar:
    st.header("Settings")
    dark_toggle = st.toggle(
        "Dark mode",
        value=dark_mode,
        help="Switch MigrateMate between light and dark themes.",
    )
    st.session_state.theme = "dark" if dark_toggle else "light"
    if dark_toggle != dark_mode:
        st.rerun()
    threshold = st.slider("Confidence threshold", 0.0, 1.0, 0.75, 0.05)
    max_repairs = st.number_input("Max repair attempts", min_value=0, max_value=5, value=3)
    workspace_options = [
        "Single Pipeline",
        "Batch & Templates",
        "Mapping Reference",
        "Project Info & Flow",
    ]
    default_idx = 3 if st.query_params.get("page") == "info" else 0
    mode = st.radio("Workspace", workspace_options, index=default_idx)

store, embedder = _get_rag_resources()

if mode == "Single Pipeline":
    sample_files = sorted(SPINNAKER_DIR.glob("*.json")) if SPINNAKER_DIR.exists() else []
    sample_names = ["(Paste custom JSON)"] + [f.name for f in sample_files]

    col_in, col_out = st.columns(2)
    with col_in:
        selected = st.selectbox("Load sample Spinnaker pipeline", sample_names)
        uploaded = st.file_uploader("Or upload Spinnaker JSON", type=["json"])

        if uploaded is not None:
            uploaded_bytes = uploaded.getvalue()
            if len(uploaded_bytes) > 2_000_000:
                st.error("Upload exceeds the 2 MB limit.")
                st.stop()
            stripped = uploaded_bytes.lstrip()
            if not stripped.startswith((b"{", b"[")):
                st.error("Upload must contain JSON data.")
                st.stop()
            default_json = uploaded_bytes.decode("utf-8")
        elif selected != "(Paste custom JSON)":
            default_json = (SPINNAKER_DIR / selected).read_text(encoding="utf-8")
        else:
            default_json = ""

        raw_json = st.text_area(
            "Spinnaker Pipeline JSON",
            value=default_json,
            placeholder="Paste your Spinnaker pipeline JSON here or upload a .json file...",
            height=420,
        )
        convert_btn = st.button("Convert to Harness YAML", type="primary", width="stretch")

    with col_out:
        if convert_btn:
            state = run_migration(
                raw_json,
                max_repairs=int(max_repairs),
                confidence_threshold=float(threshold),
                vector_store=store,
                embedder=embedder,
            )
            report = state["conversion_report"]

            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Status", report["status"])
            m2.metric("Confidence", f"{report['confidence']:.2f}")
            m3.metric("Schema Valid", str(report["schema_valid"]))
            m4.metric("Repairs", str(report["repairs_needed"]))

            if report["needs_human_review"]:
                st.warning("Flagged for human review:\n- " + "\n- ".join(report["review_reasons"]))
            else:
                st.success("High-confidence conversion — ready for Harness CD.")

            if report["unmapped_stages"]:
                st.error("Unmapped stages: " + ", ".join(report["unmapped_stages"]))

            st.subheader("Generated Harness CD YAML")
            st.code(report["harness_yaml"] or "# No YAML generated", language="yaml")

            if report["harness_yaml"]:
                st.download_button(
                    "Download Harness YAML",
                    data=report["harness_yaml"],
                    file_name="harness_pipeline.yaml",
                    mime="text/yaml",
                )

            if report["stage_summaries"]:
                st.subheader("Stage Mapping Breakdown")
                st.dataframe(report["stage_summaries"], width="stretch")

elif mode == "Batch & Templates":
    st.subheader("Batch Pipeline Conversion")
    uploaded_files = st.file_uploader(
        "Upload multiple Spinnaker JSON files (leave empty to use sample dataset)",
        type=["json"],
        accept_multiple_files=True,
    )
    run_templates = st.checkbox("Extract reusable Harness step templates", value=True)
    min_occ = st.number_input("Min pipelines per template", min_value=2, max_value=10, value=2)

    if st.button("Run Batch Conversion", type="primary"):
        if uploaded_files:
            sources = []
            for uploaded_file in uploaded_files:
                uploaded_bytes = uploaded_file.getvalue()
                if len(uploaded_bytes) > 2_000_000:
                    st.error(f"{uploaded_file.name}: upload exceeds the 2 MB limit.")
                    st.stop()
                stripped = uploaded_bytes.lstrip()
                if not stripped.startswith((b"{", b"[")):
                    st.error(f"{uploaded_file.name}: upload must contain JSON data.")
                    st.stop()
                sources.append(uploaded_bytes.decode("utf-8"))
        else:
            sources = sorted(SPINNAKER_DIR.glob("*.json"))

        summary = convert_batch(
            sources,
            max_repairs=int(max_repairs),
            confidence_threshold=float(threshold),
            vector_store=store,
            embedder=embedder,
        )

        c1, c2, c3, c4, c5 = st.columns(5)
        c1.metric("Total", summary.total)
        c2.metric("Converted", summary.converted)
        c3.metric("Needs Review", summary.needs_review)
        c4.metric("Failed", summary.failed)
        c5.metric("Avg Confidence", f"{summary.avg_confidence:.2f}")

        rows = [
            {
                "Source": Path(r.source).name,
                "Pipeline": r.pipeline_name,
                "Status": r.status,
                "Valid": r.schema_valid,
                "Confidence": r.confidence,
                "Needs Review": r.needs_human_review,
                "Unmapped": ", ".join(r.unmapped_stages),
            }
            for r in summary.results
        ]
        st.dataframe(rows, width="stretch")

        if run_templates:
            yamls = {
                f"{idx}_{r.pipeline_name or 'pipe'}.yaml": r.report.harness_yaml
                for idx, r in enumerate(summary.results)
                if r.report.harness_yaml.strip()
            }
            tpl_report = extract_common_templates(yamls, min_occurrences=int(min_occ))
            st.subheader(f"Extracted Reusable Templates ({tpl_report.templates_extracted})")
            for tpl in tpl_report.templates:
                with st.expander(
                    f"{tpl.identifier} — {tpl.step_type} "
                    f"({tpl.occurrence_count} uses across {len(tpl.pipelines)} pipelines)"
                ):
                    st.write("Varying fields (`<+input>`):", tpl.varying_fields or ["(none)"])
                    st.code(tpl.template_yaml, language="yaml")

elif mode == "Mapping Reference":
    st.subheader("Stage Mapping Table")
    st.dataframe(
        [
            {
                "Spinnaker Stage": spec.spinnaker_type,
                "Harness Stage": spec.harness_stage_type,
                "Harness Step": spec.harness_step_type,
                "Category": spec.category,
                "Base Confidence": spec.base_confidence,
            }
            for spec in STAGE_MAPPINGS.values()
        ],
        width="stretch",
    )
    st.subheader("Trigger Mapping Table")
    st.dataframe(
        [
            {
                "Spinnaker Trigger": spec.spinnaker_type,
                "Harness Trigger": spec.harness_trigger_type,
            }
            for spec in TRIGGER_MAPPINGS.values()
        ],
        width="stretch",
    )

else:
    info = get_project_info(docs_count=store.count())
    st.subheader(f"{info['name']} v{info['version']} — Architecture & Flow")
    st.write(info["tagline"])

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Stage Mappings", len(info["capabilities"]["supported_stage_types"]))
    c2.metric("Trigger Mappings", len(info["capabilities"]["supported_trigger_types"]))
    c3.metric("Indexed Docs", info["capabilities"]["indexed_doc_chunks"] or 0)
    c4.metric("Diagrams", info["diagrams"]["count"])

    st.subheader("Tech Stack")
    st.dataframe(
        [{"Layer": k.replace("_", " ").title(), "Choice": v} for k, v in info["tech_stack"].items()],
        width="stretch",
    )

    st.subheader("LangGraph Workflow Nodes")
    st.dataframe(info["workflow_nodes"], width="stretch")

    st.subheader("Architecture Diagrams & Flowcharts")
    diagram_titles = [
        "1. High-Level System Architecture",
        "2. LangGraph Conversion & Repair Flowchart",
        "3. Request Sequence Diagram (RAG + Repair Loop)",
        "4. Batch Conversion & Template Extraction Flow",
    ]
    for idx, diagram in enumerate(info["diagrams"]["mermaid"]):
        title = diagram_titles[idx] if idx < len(diagram_titles) else f"Diagram {idx + 1}"
        st.markdown(f"**{title}**")
        escaped = html.escape(diagram)
        st.iframe(
            f"""
            <div style="background:#ffffff;border:1px solid #e5e7eb;border-radius:8px;padding:12px;overflow:auto;">
              <pre class="mermaid">{escaped}</pre>
            </div>
            <script type="module">
              import mermaid from 'https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs';
              mermaid.initialize({{ startOnLoad: true, theme: 'default' }});
            </script>
            """,
            height=420,
        )

    st.subheader("Full flow.md Reference")
    if info["flow_markdown"]:
        st.download_button(
            "Download flow.md",
            data=info["flow_markdown"],
            file_name="flow.md",
            mime="text/markdown",
        )
        with st.expander("View raw flow.md"):
            st.markdown(info["flow_markdown"])
