"""Unit and integration tests for Step 4: LangGraph workflow, validator, and repair loop."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import yaml

from app.graph import run_migration
from app.llm import DeterministicYAMLClient
from app.nodes.validate import validate_harness_yaml
from app.rag import HashEmbeddingProvider, LocalVectorStore
from app.schemas import MappedPipelinePlan, ParsedPipeline, RetrievedDoc

SPINNAKER_DIR = Path(__file__).resolve().parent.parent / "data" / "spinnaker"


def test_validator_rejects_syntax_schema_and_semantic_errors() -> None:
    empty_res = validate_harness_yaml("")
    assert not empty_res.valid

    bad_syntax = validate_harness_yaml("pipeline: [unclosed")
    assert not bad_syntax.valid
    assert any("Invalid YAML syntax" in e for e in bad_syntax.errors)

    bad_semantics = validate_harness_yaml(
        """
pipeline:
  name: Bad Pipeline
  identifier: 123-invalid
  projectIdentifier: proj
  orgIdentifier: default
  stages:
    - stage:
        name: Deploy
        identifier: dup_id
        type: Deployment
        spec: {}
    - stage:
        name: Approve
        identifier: dup_id
        type: Approval
        spec:
          execution:
            steps:
              - step:
                  name: Wait Instead
                  identifier: wait_step
                  type: Wait
                  spec: {}
    - stage:
        name: SpEL Leak
        identifier: spel_leak
        type: Custom
        spec:
          execution:
            steps:
              - step:
                  name: Echo
                  identifier: echo_step
                  type: ShellScript
                  spec:
                    script: "echo ${ parameters.env } ${ #stage('X')['status'] }"
"""
    )
    assert not bad_semantics.valid
    joined = "\n".join(bad_semantics.errors)
    assert "Schema error at 'pipeline.identifier'" in joined
    assert "Duplicate stage identifier 'dup_id'" in joined
    assert "must define a non-empty 'spec.execution.steps'" in joined
    assert "must include a 'HarnessApproval' step" in joined
    assert "Untranslated simple SpEL" in joined
    assert any("#stage('X')" in w for w in bad_semantics.warnings)


def test_end_to_end_langgraph_on_simple_and_canary_pipelines(tmp_path: Path) -> None:
    store = LocalVectorStore(tmp_path / "docs.db")
    embedder = HashEmbeddingProvider()

    simple_state = run_migration(
        SPINNAKER_DIR / "01_simple_k8s_deploy.json",
        vector_store=store,
        embedder=embedder,
    )
    assert simple_state["parse_error"] is None
    assert simple_state["schema_valid"] is True
    assert simple_state["repair_attempts"] == 0
    assert simple_state["needs_human_review"] is False
    assert "<+pipeline.variables.imageTag>" not in simple_state["validation_errors"]
    parsed_yaml = yaml.safe_load(simple_state["harness_yaml"])
    assert parsed_yaml["pipeline"]["identifier"] == "Deploy_Payments_API_to_Staging"
    assert len(parsed_yaml["pipeline"]["stages"]) == 2

    canary_state = run_migration(
        SPINNAKER_DIR / "02_canary_with_approval.json",
        vector_store=store,
        embedder=embedder,
    )
    assert canary_state["schema_valid"] is True
    assert canary_state["repair_attempts"] == 0
    assert canary_state["needs_human_review"] is True  # complex SpEL
    canary_doc = yaml.safe_load(canary_state["harness_yaml"])
    # Wave 1 has stages 1 and 2 in parallel.
    assert "parallel" in canary_doc["pipeline"]["stages"][0]
    assert len(canary_doc["pipeline"]["stages"][0]["parallel"]) == 2


class _BrokenOnceClient:
    """Test client that produces invalid YAML on first generate and repairs cleanly."""

    def __init__(self) -> None:
        self._delegate = DeterministicYAMLClient()
        self.repair_calls = 0

    def generate(
        self,
        parsed: ParsedPipeline,
        plan: MappedPipelinePlan,
        docs: Sequence[RetrievedDoc],
    ) -> str:
        return """```yaml
pipeline:
  name: Broken Draft
  identifier: 99-bad-id
  projectIdentifier: payments_api
  orgIdentifier: default
  stages:
    - stage:
        name: Deploy Step
        identifier: deploy_step
        type: Deployment
        spec:
          namespace: ${ parameters.namespace }
```"""

    def repair(
        self,
        previous_yaml: str,
        errors: Sequence[str],
        parsed: ParsedPipeline,
        plan: MappedPipelinePlan,
        docs: Sequence[RetrievedDoc],
    ) -> str:
        self.repair_calls += 1
        return self._delegate.repair(previous_yaml, errors, parsed, plan, docs)


class _AlwaysBrokenClient:
    def generate(self, parsed, plan, docs) -> str:
        return "not: [valid"

    def repair(self, previous_yaml, errors, parsed, plan, docs) -> str:
        return "still: [broken"


def test_repair_loop_fixes_invalid_yaml(tmp_path: Path) -> None:
    store = LocalVectorStore(tmp_path / "repair.db")
    embedder = HashEmbeddingProvider()
    client = _BrokenOnceClient()

    state = run_migration(
        SPINNAKER_DIR / "01_simple_k8s_deploy.json",
        max_repairs=3,
        vector_store=store,
        embedder=embedder,
        llm_client=client,
    )

    assert client.repair_calls == 1
    assert state["repair_attempts"] == 1
    assert state["schema_valid"] is True
    assert state["validation_errors"] == []


def test_repair_loop_stops_at_max_repairs(tmp_path: Path) -> None:
    store = LocalVectorStore(tmp_path / "max_repairs.db")
    embedder = HashEmbeddingProvider()

    state = run_migration(
        SPINNAKER_DIR / "01_simple_k8s_deploy.json",
        max_repairs=2,
        vector_store=store,
        embedder=embedder,
        llm_client=_AlwaysBrokenClient(),
    )

    assert state["repair_attempts"] == 2
    assert state["schema_valid"] is False
    assert state["validation_errors"]


def test_graph_short_circuits_on_parse_error() -> None:
    state = run_migration("{invalid json")
    assert state["parse_error"] is not None
    assert state.get("mapped_plan") is None
    assert state.get("harness_yaml") is None
