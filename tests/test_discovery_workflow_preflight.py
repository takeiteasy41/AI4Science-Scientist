import pytest

import core.checkpoint as checkpoint_module

from agents.domain_adapter import build_legacy_domain_context_v2
from core.domain_context import (
    DomainContextValidationError,
    build_framework_migration_shadow,
)
from core.paper_stage_v2.input_builder import (
    build_stage_input_snapshot,
    normalize_paper_stage_v2_request,
)
from core.settings import AI4SFrameworkConfig
from workflows.discovery_loop import DiscoveryWorkflow


class _DomainAdapterStub:
    def __init__(self):
        self.calls = []

    def get_domain_context(self, domain):
        self.calls.append(domain)
        return {
            "name": f"{domain} fallback",
            "focus": "fallback focus",
            "key_gaps": [],
        }

    def identify_and_translate(self, goal):
        return {
            "user_goal": goal,
            "goal": "Develop catalysts with active-site selectivity.",
            "domain_key": "catalysis",
            "domain_context": {
                "name": "Catalysis",
                "focus": "Catalyst design",
                "key_gaps": [],
            },
            "domain_keywords": "catalyst, turnover, selectivity",
            "search_keywords": "catalyst design, reaction mechanism, active site",
            "detected_language": "English",
        }

    @staticmethod
    def summarize_literature_review(goal, literature_review, domain_key):
        return literature_review


def _build_domain_restore_workflow():
    workflow = object.__new__(DiscoveryWorkflow)
    workflow.domain_adapter = _DomainAdapterStub()
    return workflow


class _ResumePolicyExperimentAgentStub:
    def __init__(self):
        self.calls = []

    def resolve_follow_up_resume_policy(
        self,
        *,
        checkpoint_data=None,
        explicit_start_stage=None,
    ):
        self.calls.append(
            {
                "checkpoint_data": checkpoint_data,
                "explicit_start_stage": explicit_start_stage,
            }
        )
        return {"effective_start_stage": explicit_start_stage or "literature_search"}


class _MemoryStub:
    def get_related_failures(self, goal, domain_key=None):
        return "No historical failure records."


class _LibrarianStub:
    def __init__(self):
        self.current_domain = "unknown"
        self.calls = []
        self.benchmark_candidate_calls = []
        self.result = (
            "No relevant papers found from configured literature sources.",
            {},
        )

    def search_and_verify_extended(
        self,
        topic,
        min_papers=50,
        max_papers=100,
        batch_size=10,
        use_domain_filter=True,
        use_citation_expansion=False,
        search_queries=None,
        search_mode="literature",
        domain_key=None,
    ):
        self.calls.append(
            {
                "topic": topic,
                "min_papers": min_papers,
                "max_papers": max_papers,
                "batch_size": batch_size,
                "search_queries": search_queries,
                "domain_key": domain_key,
            }
        )
        return self.result

    def search_wizwand_benchmark_candidates(self, **kwargs):
        self.benchmark_candidate_calls.append(kwargs)
        return []


class _CheckpointStub:
    payload = {}
    migration_shadow = {}
    stage = "domain_identification"
    loads = []
    saved = []

    def load_checkpoint(self, experiment_id):
        self.__class__.loads.append(experiment_id)
        if experiment_id is None:
            return None
        return {
            "experiment_id": experiment_id,
            "stage": self.__class__.stage,
            "migration_shadow": self.__class__.migration_shadow,
            "data": self.__class__.payload,
        }

    def save_checkpoint(
        self,
        experiment_id,
        stage,
        data,
        *,
        migration_shadow=None,
    ):
        self.__class__.saved.append(
            {
                "experiment_id": experiment_id,
                "stage": stage,
                "data": data,
                "migration_shadow": migration_shadow,
            }
        )
        return f"experiment_checkpoints/{experiment_id}.json"

    def save_stage_snapshot(
        self,
        experiment_id,
        stage,
        data,
        *,
        snapshot_label="snapshot",
    ):
        self.__class__.saved.append(
            {
                "experiment_id": experiment_id,
                "stage": stage,
                "data": data,
                "snapshot_label": snapshot_label,
            }
        )
        return f"experiment_checkpoints/{experiment_id}__{snapshot_label}.json"

    @staticmethod
    def extract_user_goal(data):
        payload = data if isinstance(data, dict) else {}
        return str(payload.get("user_goal", "") or "").strip()

    @staticmethod
    def extract_goal(data):
        payload = data if isinstance(data, dict) else {}
        return str(payload.get("goal", "") or "").strip()


@pytest.fixture(autouse=True)
def _reset_checkpoint_migration_shadow():
    _CheckpointStub.migration_shadow = {}
    yield
    _CheckpointStub.migration_shadow = {}


def _build_run_resume_smoke_workflow():
    workflow = _build_domain_restore_workflow()
    workflow.experiment_agent = _ResumePolicyExperimentAgentStub()
    workflow.librarian = _LibrarianStub()
    workflow.memory = _MemoryStub()
    workflow.current_domain = "unknown"
    workflow.current_domain_info = {}
    workflow._last_hypothesis_stage_brief = {}
    workflow._build_hypothesis_memory_context = (
        lambda goal, domain: {"brief": "", "matched_entries": 0}
    )
    workflow.generated_hypothesis_calls = []

    def _generate_initial_hypotheses_stub(**kwargs):
        workflow.generated_hypothesis_calls.append(kwargs)
        return "", "ideation_failed", {}

    workflow._generate_initial_hypotheses = _generate_initial_hypotheses_stub
    return workflow


def _checkpoint_domain_payload(**overrides):
    payload = {
        "user_goal": "Original catalyst goal",
        "goal": "Develop catalysts with active-site selectivity.",
        "search_keywords": "catalyst design, reaction mechanism, active site",
        "domain": "catalysis",
        "domain_key": "catalysis",
        "domain_context": {
            "name": "Catalysis",
            "focus": "Catalyst design",
        },
        "domain_keywords": "catalyst, turnover, selectivity",
        "detected_language": "English",
    }
    payload.update(overrides)
    return payload


def _checkpoint_literature_payload(**overrides):
    payload = {
        "user_goal": "Original catalyst goal",
        "goal": "Develop catalysts with active-site selectivity.",
        "stages": {
            "literature": {
                "review": "Checkpoint literature review",
                "extraction_db": {"total_papers": 3},
                "domain": "catalysis",
                "benchmark_protocol": {
                    "domain": "catalysis",
                    "task": "catalyst activity prediction",
                    "input_regime": "molecular_graphs",
                    "output_type": "scalar_regression",
                    "dataset_or_benchmark": "CatBench",
                    "metric": "MAE",
                    "direction": "lower_is_better",
                    "comparison_mode": "literature_conditioned_evaluation",
                    "provenance_policy": ["official_benchmark"],
                },
                "benchmark_evidence_bundle": {
                    "protocol": {
                        "domain": "catalysis",
                        "task": "catalyst activity prediction",
                        "input_regime": "molecular_graphs",
                        "output_type": "scalar_regression",
                        "dataset_or_benchmark": "CatBench",
                        "metric": "MAE",
                        "direction": "lower_is_better",
                        "comparison_mode": "literature_conditioned_evaluation",
                        "provenance_policy": ["official_benchmark"],
                    },
                    "candidates": [],
                    "selected_target": {
                        "model_name": "CatBench Reference Model",
                        "score": 0.12,
                        "metric": "MAE",
                        "dataset": "CatBench",
                        "source_type": "official_benchmark",
                        "source_url": "https://example.org/catbench",
                        "comparability": "exact",
                        "confidence": "high",
                    },
                    "resolution_status": "resolved",
                    "resolution_reason": "official_benchmark_match",
                    "claim_ceiling": "benchmark_comparable",
                },
            }
        },
    }
    payload.update(overrides)
    return payload


def test_lightweight_preflight_experiment_results_do_not_require_executor_prepare():
    payload = DiscoveryWorkflow._build_lightweight_preflight_experiment_results(
        experiment_id="protein_structure_20260430_164852",
        hypothesis="Seed hypothesis",
        domain="protein_structure",
        user_goal="Original goal",
        requested_stage="stage1_basic_validation",
        benchmark_evidence_bundle={"resolution_status": "fallback"},
        literature_stage_payload={"review": "lit"},
        follow_up_experiment_plan={"recommended_next_action": "prepare_codex_execution_follow_up"},
        sandbox_mode="new",
        sandbox_strategy={"selected_mode": "new"},
    )

    assert payload["experiment_id"] == "protein_structure_20260430_164852"
    assert payload["stages"]["execution"]["status"] == "preflight_pending"
    assert payload["stage_snapshot"]["current_stage"] == "stage1_basic_validation"
    assert payload["resume_context"]["requested_stage"] == "stage1_basic_validation"
    assert payload["benchmark_evidence_bundle"]["resolution_status"] == "fallback"


def test_restore_current_domain_info_prefers_checkpoint_context():
    workflow = _build_domain_restore_workflow()
    payload = _checkpoint_domain_payload()

    domain_info = workflow._restore_current_domain_info_from_checkpoint_payload(
        checkpoint_payload=payload,
        fallback_user_goal="Fallback user goal",
        fallback_goal="Fallback normalized goal",
        domain="catalysis",
    )

    assert domain_info == {
        "user_goal": "Original catalyst goal",
        "goal": "Develop catalysts with active-site selectivity.",
        "domain_key": "catalysis",
        "domain_context": {
            "name": "Catalysis",
            "focus": "Catalyst design",
        },
        "domain_keywords": "catalyst, turnover, selectivity",
        "search_keywords": "catalyst design, reaction mechanism, active site",
        "detected_language": "English",
    }
    assert workflow.domain_adapter.calls == []


def test_restore_preserves_partial_legacy_context_without_adapter_refresh():
    workflow = _build_domain_restore_workflow()
    legacy_context = {
        "focus": "Frozen legacy focus",
        "custom_legacy_field": {"owner": "old checkpoint"},
    }
    payload = _checkpoint_domain_payload(domain_context=legacy_context)

    domain_info = workflow._restore_current_domain_info_from_checkpoint_payload(
        checkpoint_payload=payload,
        domain="catalysis",
    )

    assert domain_info["domain_context"] == legacy_context
    assert domain_info["domain_context"] is not legacy_context
    assert domain_info["domain_context"]["custom_legacy_field"] is not (
        legacy_context["custom_legacy_field"]
    )
    assert workflow.domain_adapter.calls == []


def test_restore_uses_saved_legacy_domain_key_when_domain_field_is_absent():
    workflow = _build_domain_restore_workflow()
    payload = _checkpoint_domain_payload(domain="")

    workflow._restore_current_domain_info_from_checkpoint_payload(
        checkpoint_payload=payload,
    )

    shadow_context = workflow.current_domain_migration_shadow["domain_context_v2"]
    assert shadow_context["legacy_projection"]["domain_key"] == "catalysis"
    assert workflow.domain_adapter.calls == []


def test_restore_resolves_conflicting_legacy_domain_fields_once_for_live_and_shadow():
    workflow = _build_domain_restore_workflow()
    payload = _checkpoint_domain_payload(
        domain="catalysis",
        domain_key="protein_structure",
    )

    domain_info = workflow._restore_current_domain_info_from_checkpoint_payload(
        checkpoint_payload=payload,
    )
    workflow.current_domain = "catalysis"
    workflow.current_domain_info = domain_info
    next_payload = workflow._current_domain_payload()

    assert domain_info["domain_key"] == "catalysis"
    assert next_payload["domain"] == "catalysis"
    assert next_payload["domain_key"] == "catalysis"
    assert workflow.current_domain_migration_shadow["domain_context_v2"][
        "legacy_projection"
    ]["domain_key"] == "catalysis"
    assert workflow.domain_adapter.calls == []


def test_restore_current_domain_info_uses_adapter_context_when_missing():
    workflow = _build_domain_restore_workflow()
    payload = _checkpoint_domain_payload(
        user_goal="",
        goal="",
        domain_context={},
        domain_key="",
    )

    domain_info = workflow._restore_current_domain_info_from_checkpoint_payload(
        checkpoint_payload=payload,
        fallback_user_goal="Fallback user goal",
        fallback_goal="Fallback normalized goal",
        domain="catalysis",
    )

    assert domain_info["user_goal"] == "Fallback user goal"
    assert domain_info["goal"] == "Fallback normalized goal"
    assert domain_info["domain_key"] == "catalysis"
    assert domain_info["domain_context"]["name"] == "catalysis fallback"
    assert workflow.domain_adapter.calls == ["catalysis"]


def test_restore_current_domain_info_uses_valid_top_level_migration_shadow_without_reclassification():
    workflow = _build_domain_restore_workflow()
    payload = _checkpoint_domain_payload()
    migration_shadow = build_framework_migration_shadow(
        build_legacy_domain_context_v2(
            legacy_domain_key="catalysis",
            task_descriptor=payload["goal"],
            activation_state="shadow",
        ),
        contract_mode="shadow",
    )

    domain_info = workflow._restore_current_domain_info_from_checkpoint_payload(
        checkpoint_payload=payload,
        migration_shadow=migration_shadow,
        fallback_user_goal="Fallback user goal",
        fallback_goal="A protein-looking fallback must not reclassify the run.",
        domain="catalysis",
    )

    assert domain_info == {
        key: value for key, value in payload.items() if key != "domain"
    }
    assert workflow.current_domain_migration_shadow == migration_shadow
    assert (
        workflow.current_domain_migration_shadow["domain_context_v2"][
            "routing_identity"
        ]["domain_key"]
        == "unknown"
    )
    assert workflow.domain_adapter.calls == []


def test_restore_malformed_context_rebuilds_from_legacy_key_without_goal_reclassification():
    workflow = _build_domain_restore_workflow()
    payload = _checkpoint_domain_payload(
        domain_context={"_raw": "malformed context"},
    )

    domain_info = workflow._restore_current_domain_info_from_checkpoint_payload(
        checkpoint_payload=payload,
        migration_shadow={
            "schema_version": "ai4s_framework_migration_shadow_v1",
            "domain_context_v2": {"schema_version": "domain_context_v2"},
        },
        fallback_goal="A protein-looking fallback must not reclassify the run.",
        domain="catalysis",
    )

    assert domain_info["domain_key"] == "catalysis"
    assert domain_info["domain_context"] == {
        "name": "catalysis fallback",
        "focus": "fallback focus",
        "key_gaps": [],
    }
    assert "_raw" not in domain_info["domain_context"]
    assert workflow.domain_adapter.calls == ["catalysis"]
    routing_identity = workflow.current_domain_migration_shadow[
        "domain_context_v2"
    ]["routing_identity"]
    assert routing_identity["domain_key"] == "unknown"
    assert routing_identity["resolution"]["legacy_input"] == "catalysis"


def test_restore_rebuilds_valid_shadow_bound_to_a_different_legacy_domain():
    workflow = _build_domain_restore_workflow()
    payload = _checkpoint_domain_payload()
    protein_shadow = build_framework_migration_shadow(
        build_legacy_domain_context_v2(
            legacy_domain_key="protein_structure",
            task_descriptor=payload["goal"],
            activation_state="shadow",
        ),
        contract_mode="shadow",
    )

    workflow._restore_current_domain_info_from_checkpoint_payload(
        checkpoint_payload=payload,
        migration_shadow=protein_shadow,
        domain="catalysis",
    )

    rebuilt_context = workflow.current_domain_migration_shadow[
        "domain_context_v2"
    ]
    assert rebuilt_context["legacy_projection"]["domain_key"] == "catalysis"
    assert rebuilt_context["routing_identity"]["domain_key"] == "unknown"
    assert workflow.current_domain_migration_shadow != protein_shadow
    assert workflow.domain_adapter.calls == []


def test_checkpoint_shadow_never_changes_current_domain_payload_or_paper_request_hash():
    workflow = _build_domain_restore_workflow()
    workflow.current_domain = "catalysis"
    workflow.current_domain_info = {
        key: value for key, value in _checkpoint_domain_payload().items() if key != "domain"
    }
    before = workflow._current_domain_payload()
    before_request = normalize_paper_stage_v2_request(
        goal=before["goal"],
        hypothesis="Catalysis hypothesis",
        domain=before["domain"],
        domain_metadata=before,
        experiment_id="catalysis_test",
        experiment_results={"status": "unchanged"},
        final_objective_summary={},
        paper_markdown_path="paper.md",
    )

    workflow.current_domain_migration_shadow = build_framework_migration_shadow(
        build_legacy_domain_context_v2(
            legacy_domain_key="catalysis",
            task_descriptor=before["goal"],
            activation_state="shadow",
        ),
        contract_mode="shadow",
    )
    after = workflow._current_domain_payload()
    after_request = normalize_paper_stage_v2_request(
        goal=after["goal"],
        hypothesis="Catalysis hypothesis",
        domain=after["domain"],
        domain_metadata=after,
        experiment_id="catalysis_test",
        experiment_results={"status": "unchanged"},
        final_objective_summary={},
        paper_markdown_path="paper.md",
    )

    assert after == before
    assert after_request == before_request
    assert (
        build_stage_input_snapshot(after_request)["hashes"]["request_sha256"]
        == build_stage_input_snapshot(before_request)["hashes"]["request_sha256"]
    )


def test_workflow_fails_closed_if_active_mode_is_selected_before_gate_c1(monkeypatch):
    monkeypatch.setattr(AI4SFrameworkConfig, "CONTRACT_MODE", "active")

    with pytest.raises(DomainContextValidationError):
        DiscoveryWorkflow._build_current_domain_migration_shadow(
            legacy_domain_key="protein_structure",
            task_descriptor="Develop a protein structure method.",
        )


def test_run_rejects_active_mode_before_any_checkpoint_or_agent_call(monkeypatch):
    monkeypatch.setattr(AI4SFrameworkConfig, "CONTRACT_MODE", "active")
    _CheckpointStub.loads = []
    _CheckpointStub.saved = []
    workflow = object.__new__(DiscoveryWorkflow)
    workflow.domain_adapter = _DomainAdapterStub()

    class _UnexpectedAgentUse:
        def __getattr__(self, name):
            raise AssertionError(f"active preflight accessed agent member: {name}")

    workflow.experiment_agent = _UnexpectedAgentUse()
    workflow.librarian = _UnexpectedAgentUse()
    workflow.memory = _UnexpectedAgentUse()

    with pytest.raises(DomainContextValidationError):
        workflow.run(
            "Develop a protein structure method.",
            resume_exp_id="must_not_be_loaded",
        )

    assert workflow.domain_adapter.calls == []
    assert _CheckpointStub.loads == []
    assert _CheckpointStub.saved == []


def test_workflow_legacy_mode_emits_no_migration_shadow(monkeypatch):
    monkeypatch.setattr(AI4SFrameworkConfig, "CONTRACT_MODE", "legacy")

    assert DiscoveryWorkflow._build_current_domain_migration_shadow(
        legacy_domain_key="protein_structure",
        task_descriptor="Develop a protein structure method.",
    ) == {}


def test_run_resume_domain_checkpoint_restores_payload_and_literature_queries(
    monkeypatch,
):
    _CheckpointStub.payload = _checkpoint_domain_payload()
    _CheckpointStub.migration_shadow = build_framework_migration_shadow(
        build_legacy_domain_context_v2(
            legacy_domain_key="catalysis",
            task_descriptor="Develop catalysts with active-site selectivity.",
            activation_state="shadow",
        ),
        contract_mode="shadow",
    )
    _CheckpointStub.stage = "domain_identification"
    _CheckpointStub.loads = []
    _CheckpointStub.saved = []
    monkeypatch.setattr(checkpoint_module, "ExperimentCheckpoint", _CheckpointStub)
    workflow = _build_run_resume_smoke_workflow()

    result = workflow.run(
        "Ignored prompt goal",
        resume_exp_id="catalysis_20260531_010000",
        start_stage="literature_search",
    )

    assert result is None
    assert workflow.current_domain == "catalysis"
    assert workflow.current_domain_info["user_goal"] == "Original catalyst goal"
    assert workflow.current_domain_info["goal"] == (
        "Develop catalysts with active-site selectivity."
    )
    assert workflow.current_domain_info["domain_context"]["name"] == "Catalysis"
    assert (
        workflow.current_domain_migration_shadow
        == _CheckpointStub.migration_shadow
    )
    assert workflow.librarian.current_domain == "catalysis"
    assert workflow.librarian.calls == [
        {
            "topic": "Develop catalysts with active-site selectivity.",
            "min_papers": 50,
            "max_papers": 100,
            "batch_size": 10,
            "search_queries": [
                "catalyst design reaction mechanism active site",
                "catalyst design",
                "reaction mechanism",
                "active site",
                "Develop catalysts with active-site selectivity.",
            ],
            "domain_key": "catalysis",
        }
    ]
    assert _CheckpointStub.loads == [
        "catalysis_20260531_010000",
        "catalysis_20260531_010000",
    ]
    assert _CheckpointStub.saved == []


def test_run_resume_literature_checkpoint_restores_stage_payload_and_skips_librarian(
    monkeypatch,
):
    _CheckpointStub.payload = _checkpoint_literature_payload()
    _CheckpointStub.stage = "literature_search"
    _CheckpointStub.loads = []
    _CheckpointStub.saved = []
    monkeypatch.setattr(checkpoint_module, "ExperimentCheckpoint", _CheckpointStub)
    workflow = _build_run_resume_smoke_workflow()

    result = workflow.run(
        "Ignored prompt goal",
        resume_exp_id="catalysis_20260531_020000",
        start_stage="literature_search",
    )

    assert result is None
    assert workflow.current_domain == "catalysis"
    assert workflow.current_domain_info["user_goal"] == "Original catalyst goal"
    assert workflow.current_domain_info["goal"] == (
        "Develop catalysts with active-site selectivity."
    )
    assert workflow.current_domain_info["domain_key"] == "catalysis"
    assert workflow.current_domain_info["domain_context"]["name"] == (
        "catalysis fallback"
    )
    assert workflow.librarian.calls == []
    assert workflow.librarian.benchmark_candidate_calls == []
    assert workflow.generated_hypothesis_calls[0]["literature_review"] == (
        "Checkpoint literature review"
    )
    assert (
        workflow.generated_hypothesis_calls[0]["benchmark_evidence_bundle"][
            "resolution_status"
        ]
        == "resolved"
    )
    assert _CheckpointStub.loads == [
        "catalysis_20260531_020000",
        "catalysis_20260531_020000",
    ]
    assert _CheckpointStub.saved == []


@pytest.mark.parametrize("start_stage", ["experiment", "paper"])
def test_direct_resume_restores_complete_domain_projection_before_skipping_literature(
    monkeypatch,
    start_stage,
):
    checkpoint_payload = _checkpoint_literature_payload()
    checkpoint_payload.update(_checkpoint_domain_payload())
    _CheckpointStub.payload = checkpoint_payload
    _CheckpointStub.stage = "literature_search"
    _CheckpointStub.loads = []
    _CheckpointStub.saved = []
    monkeypatch.setattr(checkpoint_module, "ExperimentCheckpoint", _CheckpointStub)
    workflow = _build_run_resume_smoke_workflow()
    workflow.current_domain = "protein_structure"
    workflow.current_domain_info = _checkpoint_domain_payload(
        domain="protein_structure",
        domain_key="protein_structure",
        user_goal="Old protein goal",
        goal="Old normalized protein goal",
        domain_context={"name": "Protein Structure", "focus": "Old focus"},
        domain_keywords="old protein keywords",
        search_keywords="old protein search keywords",
        detected_language="Old language",
    )

    result = workflow.run(
        "Ignored prompt goal",
        resume_exp_id="catalysis_20260531_030000",
        start_stage=start_stage,
    )

    assert result is None
    assert workflow.current_domain == "catalysis"
    assert workflow.current_domain_info == {
        key: value
        for key, value in _checkpoint_domain_payload().items()
        if key != "domain"
    }
    assert workflow.librarian.calls == []
    assert workflow.generated_hypothesis_calls[0]["goal"] == (
        "Develop catalysts with active-site selectivity."
    )


def test_run_resets_stale_domain_state_before_reading_a_new_full_goal(monkeypatch):
    _CheckpointStub.payload = {}
    _CheckpointStub.stage = "domain_identification"
    _CheckpointStub.loads = []
    _CheckpointStub.saved = []
    monkeypatch.setattr(checkpoint_module, "ExperimentCheckpoint", _CheckpointStub)
    workflow = _build_run_resume_smoke_workflow()
    workflow.current_domain = "protein_structure"
    workflow.current_domain_info = _checkpoint_domain_payload(
        domain="protein_structure",
        domain_key="protein_structure",
        user_goal="Old protein goal",
        goal="Old normalized protein goal",
    )

    result = workflow.run(
        "New catalyst objective",
        start_stage="full",
    )

    assert result is None
    assert workflow.domain_adapter.calls[0] == "unknown"
    assert workflow.current_domain == "catalysis"
    assert workflow.current_domain_info["user_goal"] == "New catalyst objective"
    assert workflow.current_domain_info["domain_key"] == "catalysis"


def test_literature_checkpoint_reuses_complete_current_domain_projection(monkeypatch):
    _CheckpointStub.payload = {}
    _CheckpointStub.migration_shadow = {}
    _CheckpointStub.stage = "domain_identification"
    _CheckpointStub.loads = []
    _CheckpointStub.saved = []
    monkeypatch.setattr(checkpoint_module, "ExperimentCheckpoint", _CheckpointStub)
    workflow = _build_run_resume_smoke_workflow()
    workflow.librarian.result = (
        "Dominant methods: catalyst graph models.",
        {"total_papers": 3},
    )

    result = workflow.run(
        "New catalyst objective",
        start_stage="full",
    )

    assert result is None
    literature_save = next(
        item for item in _CheckpointStub.saved if item["stage"] == "literature_search"
    )
    assert literature_save["data"]["user_goal"] == "New catalyst objective"
    assert literature_save["data"]["goal"] == (
        "Develop catalysts with active-site selectivity."
    )
    assert literature_save["data"]["domain"] == "catalysis"
    assert literature_save["data"]["domain_key"] == "catalysis"
    assert literature_save["data"]["domain_context"]["name"] == "Catalysis"
    assert literature_save["data"]["domain_keywords"] == (
        "catalyst, turnover, selectivity"
    )
    assert literature_save["data"]["search_keywords"] == (
        "catalyst design, reaction mechanism, active site"
    )
    assert literature_save["data"]["detected_language"] == "English"
    domain_save = next(
        item for item in _CheckpointStub.saved if item["stage"] == "domain_identification"
    )
    assert domain_save["migration_shadow"] == literature_save["migration_shadow"]
    assert domain_save["migration_shadow"]["domain_context_v2"][
        "capability_resolution"
    ]["status"] == "unresolved"
    assert "migration_shadow" not in domain_save["data"]
    assert "migration_shadow" not in literature_save["data"]


def test_build_literature_search_queries_respects_comma_separated_keywords():
    queries = DiscoveryWorkflow._build_literature_search_queries(
        search_keywords="catalyst design, reaction mechanism, active site",
        goal="Develop active-site catalysts.",
    )

    assert queries == [
        "catalyst design reaction mechanism active site",
        "catalyst design",
        "reaction mechanism",
        "active site",
        "Develop active-site catalysts.",
    ]


def test_build_literature_search_queries_preserves_legacy_whitespace_chunks():
    queries = DiscoveryWorkflow._build_literature_search_queries(
        search_keywords="protein structure prediction diffusion ensemble scoring",
        goal="Improve protein structure prediction.",
    )

    assert queries == [
        "protein structure prediction diffusion ensemble scoring",
        "protein structure prediction diffusion",
        "structure prediction diffusion ensemble",
        "diffusion ensemble scoring",
        "Improve protein structure prediction.",
    ]


@pytest.mark.parametrize(
    ("literature_review", "expected"),
    [
        ("Dominant methods: graph neural networks for catalyst screening.", True),
        ("", False),
        ("\u672a\u627e\u5230\u76f8\u5173\u6587\u732e", False),
        ("\u68c0\u7d22\u6587\u732e\u65f6\u53d1\u751f\u9519\u8bef: timeout", False),
        ("妫€绱㈡枃鐚椂鍙戠敓閿欒: timeout", False),
        ("No relevant papers found from configured literature sources.", False),
        ("No literature found for this query.", False),
        ("Literature retrieval failed: source timeout", False),
        ("Error: source connector failed", False),
    ],
)
def test_is_usable_literature_review_filters_known_empty_or_error_texts(
    literature_review,
    expected,
):
    assert (
        DiscoveryWorkflow._is_usable_literature_review(literature_review) is expected
    )
