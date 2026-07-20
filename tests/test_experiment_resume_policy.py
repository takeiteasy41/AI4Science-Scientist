import json
from pathlib import Path

from agents.codex_experiment_agent import CodexExperimentAgent
from agents.experiment_coordinator import ExperimentCoordinator
from core.codex_cli_runner import CodexCliRunner
from core.codex_docker_runner import CodexDockerRunner
from core.checkpoint import ExperimentCheckpoint
from core.experiment_execution_package import (
    EXPERIMENT_EXECUTION_PACKAGE_KEY,
    LEGACY_EXECUTION_INPUT_PACKAGE_KEY,
    LEGACY_EXECUTION_INPUT_PACKAGE_PRESENCE_KEY,
    build_execution_input_package_mirror,
    summarize_execution_input_package_presence,
)
from core.settings import ExperimentConfig
from workflows.discovery_loop import DiscoveryWorkflow


def _base_experiment_payload() -> dict:
    return {
        "user_goal": "test goal",
        "goal": "test goal translated",
        "hypothesis": "test hypothesis",
        "domain": "protein_structure",
        "experiment_id": "exp-1",
        "stages": {},
    }


def _build_execution_input_package_fixture(
    current_stage: str,
    *,
    requested_stage: str | None = None,
    sandbox_mode: str | None = None,
) -> dict[str, object]:
    package: dict[str, object] = {
        "current_stage": current_stage,
    }
    resume_context: dict[str, str] = {}
    if requested_stage is not None:
        resume_context["requested_stage"] = requested_stage
    if sandbox_mode is not None:
        resume_context["sandbox_mode"] = sandbox_mode
    if resume_context:
        package["resume_context"] = resume_context
    return package


class _HostStatusAgentStub:
    def __init__(
        self,
        *,
        project_root: Path,
        results_dir: Path,
    ) -> None:
        self.project_root = project_root
        self.results_dir = results_dir

    def get_host_status_index_path(self) -> str:
        return str(self.results_dir / "latest_run_status.json")


def test_save_stage_snapshot_does_not_overwrite_main_checkpoint(tmp_path):
    checkpoint = ExperimentCheckpoint(checkpoint_dir=str(tmp_path))
    main_payload = _base_experiment_payload()

    checkpoint.save_checkpoint("exp-1", "experiment", main_payload)

    snapshot_payload = dict(main_payload)
    snapshot_payload["experiment_checkpoint_status"] = "pre_execution_snapshot"
    snapshot_path = checkpoint.save_stage_snapshot(
        "exp-1",
        "experiment",
        snapshot_payload,
        snapshot_label="pre_execution_snapshot",
    )

    main_checkpoint = json.loads(
        (tmp_path / "exp-1.json").read_text(encoding="utf-8")
    )
    stage_snapshot = json.loads(
        Path(snapshot_path).read_text(encoding="utf-8")
    )

    assert main_checkpoint["data"].get("experiment_checkpoint_status", "") == ""
    assert (
        stage_snapshot["data"]["experiment_checkpoint_status"]
        == "pre_execution_snapshot"
    )


def test_resume_policy_prefers_latest_real_substage_over_preflight_checkpoint(tmp_path):
    agent = _HostStatusAgentStub(
        project_root=tmp_path,
        results_dir=tmp_path / "experiment_results" / "codex_runs",
    )
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    latest_status = {
        "checkpoint_experiment_id": "exp-1",
        "current_stage": "stage2_real_dataset_validation",
        "stage_snapshot": {
            "current_stage": "stage2_real_dataset_validation",
        },
        "experiment_state": {
            "current_stage": "stage2_real_dataset_validation",
        },
    }
    (agent.results_dir / "latest_run_status.json").write_text(
        json.dumps(latest_status, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    coordinator = ExperimentCoordinator(experiment_agent=agent)
    checkpoint_data = {
        "experiment_id": "exp-1",
        "data": {
            "experiment_checkpoint_status": "pre_execution_snapshot",
            EXPERIMENT_EXECUTION_PACKAGE_KEY: _build_execution_input_package_fixture(
                "stage1_basic_validation",
            ),
            "resume_context": {
                "requested_stage": "stage1_basic_validation",
            },
        },
    }

    policy = coordinator.resolve_follow_up_resume_policy(
        checkpoint_data=checkpoint_data,
        explicit_start_stage=None,
    )

    assert policy["effective_start_stage"] == "stage2_real_dataset_validation"

    experiment_entry_policy = coordinator.resolve_follow_up_resume_policy(
        checkpoint_data=checkpoint_data,
        explicit_start_stage="experiment",
    )

    assert (
        experiment_entry_policy["effective_start_stage"]
        == "stage2_real_dataset_validation"
    )


def test_resume_policy_prefers_neutral_execution_package_over_legacy_package():
    class _HostStatusStub:
        def get_host_status_index_path(self):
            return "missing_host_status.json"

    coordinator = ExperimentCoordinator(experiment_agent=_HostStatusStub())

    policy = coordinator.resolve_follow_up_resume_policy(
        checkpoint_data={
            "experiment_id": "exp-1",
            "data": {
                "experiment_checkpoint_status": "finalized_execution",
                EXPERIMENT_EXECUTION_PACKAGE_KEY: _build_execution_input_package_fixture(
                    "stage3_systematic_tuning",
                    requested_stage="stage3_systematic_tuning",
                ),
                LEGACY_EXECUTION_INPUT_PACKAGE_KEY: _build_execution_input_package_fixture(
                    "stage1_basic_validation",
                    requested_stage="stage1_basic_validation",
                ),
                "resume_context": {
                    "requested_stage": "stage1_basic_validation",
                },
            },
        },
        explicit_start_stage="experiment",
    )

    assert policy["effective_start_stage"] == "stage3_systematic_tuning"

def test_discovery_workflow_experiment_entry_uses_configured_experiment_start_stage(
    monkeypatch,
):
    monkeypatch.setattr(
        ExperimentConfig,
        "EXPERIMENT_START_STAGE",
        "stage3",
    )

    assert (
        DiscoveryWorkflow._resolve_requested_start_stage("experiment")
        == "stage3_systematic_tuning"
    )
    assert (
        DiscoveryWorkflow._resolve_requested_start_stage("stage4")
        == "stage4_research_exploration"
    )

def test_resume_policy_falls_back_to_latest_stage_history_snapshot_when_host_status_is_missing(
    tmp_path,
):
    agent = _HostStatusAgentStub(
        project_root=tmp_path,
        results_dir=tmp_path / "experiment_results" / "codex_runs",
    )
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    history_dir = tmp_path / "experiment_checkpoints" / "_experiment_stage_history"
    history_dir.mkdir(parents=True, exist_ok=True)
    (history_dir / "exp-1__20260422T215754_541449__pre_execution_snapshot.json").write_text(
        json.dumps(
            {
                "experiment_id": "exp-1",
                "stage": "experiment",
                "timestamp": "2026-04-22T21:57:54.541449",
                "data": {
                    "experiment_checkpoint_status": "pre_execution_snapshot",
                    "stage_snapshot": {
                        "current_stage": "stage2_real_dataset_validation",
                    },
                    EXPERIMENT_EXECUTION_PACKAGE_KEY: _build_execution_input_package_fixture(
                        "stage2_real_dataset_validation",
                    ),
                    "resume_context": {
                        "requested_stage": "stage2_real_dataset_validation",
                    },
                },
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    coordinator = ExperimentCoordinator(experiment_agent=agent)
    checkpoint_data = {
        "experiment_id": "exp-1",
        "data": {
            "experiment_checkpoint_status": "pre_execution_snapshot",
            EXPERIMENT_EXECUTION_PACKAGE_KEY: _build_execution_input_package_fixture(
                "stage1_basic_validation",
            ),
            "resume_context": {
                "requested_stage": "stage1_basic_validation",
            },
        },
    }

    policy = coordinator.resolve_follow_up_resume_policy(
        checkpoint_data=checkpoint_data,
        explicit_start_stage="experiment",
    )

    assert policy["effective_start_stage"] == "stage2_real_dataset_validation"


def test_resume_policy_reconciles_stale_follow_up_plan_with_latest_stage_history_truth(
    tmp_path,
):
    agent = _HostStatusAgentStub(
        project_root=tmp_path,
        results_dir=tmp_path / "experiment_results" / "codex_runs",
    )
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    history_dir = tmp_path / "experiment_checkpoints" / "_experiment_stage_history"
    history_dir.mkdir(parents=True, exist_ok=True)
    (history_dir / "exp-1__20260428T120000_000000__execution_snapshot.json").write_text(
        json.dumps(
            {
                "experiment_id": "exp-1",
                "stage": "experiment",
                "timestamp": "2026-04-28T12:00:00.000000",
                "data": {
                    "experiment_checkpoint_status": "finalized_execution",
                    "stage_snapshot": {
                        "current_stage": "stage3_systematic_tuning",
                        "candidate_next_stage": "stage4_research_exploration",
                        "next_action": "complete_stage3_systematic_tuning",
                        "completed_stages": [
                            "stage1_basic_validation",
                            "stage2_real_dataset_validation",
                        ],
                    },
                    "experiment_state": {
                        "current_stage": "stage3_systematic_tuning",
                        "candidate_next_stage": "stage4_research_exploration",
                        "next_recommended_action": "complete_stage3_systematic_tuning",
                        "completed_stages": [
                            "stage1_basic_validation",
                            "stage2_real_dataset_validation",
                        ],
                    },
                },
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    coordinator = ExperimentCoordinator(experiment_agent=agent)
    policy = coordinator.resolve_follow_up_resume_policy(
        checkpoint_data={
            "experiment_id": "exp-1",
            "data": {
                "experiment_checkpoint_status": "pre_execution_snapshot",
                "follow_up_experiment_plan": {
                    "plan_type": "resume_stage_contract_retry",
                    "resume_from": "exp-1",
                    "follow_up_intent": "resume_stage_contract_retry",
                    "start_stage": "stage1_basic_validation",
                    "sandbox_mode": "new",
                    "recommended_next_action": "complete_stage1_basic_validation",
                    "state_aware_route": "stage_contract_incomplete",
                    "reason": "complete_stage1_basic_validation",
                    "reuse_existing_experiment_context": True,
                },
                "resume_context": {
                    "requested_stage": "stage1_basic_validation",
                },
            },
        },
        explicit_start_stage="experiment",
    )

    assert policy["effective_start_stage"] == "stage3_systematic_tuning"
    assert policy["preferred_mode"] == "new"
    assert policy["resume_reason"] == "complete_stage3_systematic_tuning"
    assert policy["follow_up_experiment_plan"] == {
        "plan_type": "resume_stage_contract_retry",
        "resume_from": "exp-1",
        "follow_up_intent": "resume_stage_contract_retry",
        "start_stage": "stage3_systematic_tuning",
        "sandbox_mode": "new",
        "recommended_next_action": "complete_stage3_systematic_tuning",
        "state_aware_route": "stage_contract_incomplete",
        "reason": "complete_stage3_systematic_tuning",
        "reuse_existing_experiment_context": True,
    }


def test_resume_policy_prefers_stage_boundary_snapshot_over_midstage_host_action(
    tmp_path,
):
    agent = _HostStatusAgentStub(
        project_root=tmp_path,
        results_dir=tmp_path / "experiment_results" / "codex_runs",
    )
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    latest_status = {
        "checkpoint_experiment_id": "exp-1",
        "current_stage": "stage3_systematic_tuning",
        "stage_snapshot": {
            "current_stage": "stage3_systematic_tuning",
            "candidate_next_stage": "stage4_research_exploration",
            "next_action": "generate_missing_stage3_artifacts",
        },
        "experiment_state": {
            "current_stage": "stage3_systematic_tuning",
            "candidate_next_stage": "stage4_research_exploration",
            "next_recommended_action": "generate_missing_stage3_artifacts",
        },
    }
    (agent.results_dir / "latest_run_status.json").write_text(
        json.dumps(latest_status, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    history_dir = tmp_path / "experiment_checkpoints" / "_experiment_stage_history"
    history_dir.mkdir(parents=True, exist_ok=True)
    boundary_snapshot = {
        "experiment_id": "exp-1",
        "stage": "experiment",
        "timestamp": "2026-05-01T08:10:00.000000",
        "data": {
            "experiment_checkpoint_status": "stage_boundary_snapshot",
            "stage_boundary_source_stage": "stage2_real_dataset_validation",
            "stage_boundary_target_stage": "stage3_systematic_tuning",
            "user_goal": "goal",
            "goal": "goal translated",
            "hypothesis": "boundary hypothesis",
            "follow_up_experiment_plan": {
                "plan_type": "resume_stage_boundary_restart",
                "resume_from": "exp-1",
                "follow_up_intent": "restart_from_stage_boundary",
                "start_stage": "stage3_systematic_tuning",
                "sandbox_mode": "new",
                "recommended_next_action": "continue_stage3_systematic_tuning",
                "state_aware_route": "stage_boundary_restart",
                "reason": "continue_stage3_systematic_tuning",
                "reuse_existing_experiment_context": True,
            },
            "resume_context": {
                "requested_stage": "stage3_systematic_tuning",
                "recommended_next_action": "continue_stage3_systematic_tuning",
                "state_aware_route": "stage_boundary_restart",
            },
            "stage_snapshot": {
                "current_stage": "stage3_systematic_tuning",
                "candidate_next_stage": "stage4_research_exploration",
                "next_action": "continue_stage3_systematic_tuning",
            },
            "experiment_state": {
                "current_stage": "stage3_systematic_tuning",
                "candidate_next_stage": "stage4_research_exploration",
                "next_recommended_action": "continue_stage3_systematic_tuning",
            },
        },
    }
    (
        history_dir / "exp-1__20260501T081000_000000__stage3_systematic_tuning__boundary_snapshot.json"
    ).write_text(
        json.dumps(boundary_snapshot, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    coordinator = ExperimentCoordinator(experiment_agent=agent)
    policy = coordinator.resolve_follow_up_resume_policy(
        checkpoint_data={
            "experiment_id": "exp-1",
            "data": {
                "experiment_checkpoint_status": "finalized_execution",
                "resume_context": {
                    "requested_stage": "stage3_systematic_tuning",
                },
            },
        },
        explicit_start_stage="experiment",
    )

    assert policy["effective_start_stage"] == "stage3_systematic_tuning"
    assert (
        policy["follow_up_experiment_plan"]["recommended_next_action"]
        == "continue_stage3_systematic_tuning"
    )
    assert (
        policy["follow_up_experiment_plan"]["state_aware_route"]
        == "stage_boundary_restart"
    )
    assert (
        policy["resume_checkpoint_data"]["data"]["experiment_checkpoint_status"]
        == "stage_boundary_snapshot"
    )


def test_resolve_follow_up_resume_policy_backfills_host_stage_action_when_checkpoint_plan_missing():
    coordinator = object.__new__(ExperimentCoordinator)

    policy = coordinator.resolve_follow_up_resume_policy(
        checkpoint_data={
            "experiment_id": "exp-1",
            "data": {
                "final_objective_summary": {
                    "recommended_next_action": "",
                    "state_aware_route": "stage_contract_incomplete",
                    "requires_stage_contract_completion": True,
                },
                "stages": {
                    "execution": {
                        "stage_snapshot": {
                            "current_stage": "stage1_basic_validation",
                            "candidate_next_stage": "stage2_real_dataset_validation",
                            "next_action": "complete_stage1_basic_validation",
                        },
                        "experiment_state": {
                            "current_stage": "stage1_basic_validation",
                        },
                    }
                },
            },
        },
        explicit_start_stage="experiment",
    )

    assert policy["effective_start_stage"] == "stage1_basic_validation"
    assert policy["preferred_mode"] == "new"
    assert policy["resume_reason"] == "complete_stage1_basic_validation"
    assert policy["follow_up_experiment_plan"] == {
        "plan_type": "resume_stage_contract_retry",
        "resume_from": "exp-1",
        "follow_up_intent": "resume_stage_contract_retry",
        "start_stage": "stage1_basic_validation",
        "sandbox_mode": "new",
        "recommended_next_action": "complete_stage1_basic_validation",
        "state_aware_route": "stage_contract_incomplete",
        "reason": "complete_stage1_basic_validation",
        "reuse_existing_experiment_context": True,
    }


def test_resume_policy_prefers_latest_host_stage_truth_over_legacy_checkpoint_fields_on_non_preflight_snapshot(
    tmp_path,
):
    agent = _HostStatusAgentStub(
        project_root=tmp_path,
        results_dir=tmp_path / "experiment_results" / "codex_runs",
    )
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    latest_status = {
        "checkpoint_experiment_id": "exp-1",
        "current_stage": "stage2_real_dataset_validation",
        "stage_snapshot": {
            "current_stage": "stage2_real_dataset_validation",
        },
        "experiment_state": {
            "current_stage": "stage2_real_dataset_validation",
        },
    }
    (agent.results_dir / "latest_run_status.json").write_text(
        json.dumps(latest_status, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    coordinator = ExperimentCoordinator(experiment_agent=agent)
    checkpoint_data = {
        "experiment_id": "exp-1",
        "data": {
            "experiment_checkpoint_status": "finalized_execution",
            EXPERIMENT_EXECUTION_PACKAGE_KEY: _build_execution_input_package_fixture(
                "stage1_basic_validation",
            ),
            "resume_context": {
                "requested_stage": "stage1_basic_validation",
            },
        },
    }

    policy = coordinator.resolve_follow_up_resume_policy(
        checkpoint_data=checkpoint_data,
        explicit_start_stage="experiment",
    )

    assert policy["effective_start_stage"] == "stage2_real_dataset_validation"


def test_build_experiment_checkpoint_payload_synthesizes_follow_up_plan_from_host_stage_action():
    checkpoint_payload = ExperimentCoordinator.build_experiment_checkpoint_payload(
        user_goal="goal",
        goal="goal",
        hypothesis="hypothesis",
        experiment_id="exp-1",
        domain="protein_structure",
        experiment_results={
            "experiment_id": "exp-1",
            "stage_snapshot": {
                "current_stage": "stage1_basic_validation",
                "candidate_next_stage": "stage2_real_dataset_validation",
                "next_action": "complete_stage1_basic_validation",
            },
            "experiment_state": {
                "current_stage": "stage1_basic_validation",
                "next_recommended_action": "complete_stage1_basic_validation",
            },
            "stages": {
                "execution": {
                    "stage_snapshot": {
                        "current_stage": "stage1_basic_validation",
                        "candidate_next_stage": "stage2_real_dataset_validation",
                        "next_action": "complete_stage1_basic_validation",
                    },
                    "experiment_state": {
                        "current_stage": "stage1_basic_validation",
                        "next_recommended_action": "complete_stage1_basic_validation",
                    },
                }
            },
            "stage_loop": {
                "mode": "host_auto_transition",
                "history": [
                    {"current_stage": "stage1_basic_validation"},
                    {"current_stage": "stage2_real_dataset_validation"},
                ],
                "terminal_stage_ready": False,
                "stop_reason": "transition_candidate_not_ready",
            },
        },
        final_objective_summary={
            "recommended_next_action": "",
            "state_aware_route": "stage_contract_incomplete",
            "requires_stage_contract_completion": True,
        },
    )

    expected_plan = {
        "plan_type": "resume_stage_contract_retry",
        "resume_from": "exp-1",
        "follow_up_intent": "resume_stage_contract_retry",
        "start_stage": "stage1_basic_validation",
        "sandbox_mode": "new",
        "recommended_next_action": "complete_stage1_basic_validation",
        "state_aware_route": "stage_contract_incomplete",
        "reason": "complete_stage1_basic_validation",
        "reuse_existing_experiment_context": True,
    }

    assert checkpoint_payload["follow_up_experiment_plan"] == expected_plan
    assert (
        checkpoint_payload["experiment_entry_snapshot"]["follow_up_experiment_plan"]
        == expected_plan
    )


def test_build_experiment_checkpoint_payload_prefers_host_stage_truth_over_stale_summary_action():
    checkpoint_payload = ExperimentCoordinator.build_experiment_checkpoint_payload(
        user_goal="goal",
        goal="goal",
        hypothesis="hypothesis",
        experiment_id="exp-1",
        domain="protein_structure",
        experiment_results={
            "experiment_id": "exp-1",
            "stage_snapshot": {
                "current_stage": "stage2_real_dataset_validation",
                "candidate_next_stage": "stage3_systematic_tuning",
                "next_action": "complete_stage2_real_dataset_validation",
            },
            "experiment_state": {
                "current_stage": "stage2_real_dataset_validation",
                "next_recommended_action": "complete_stage2_real_dataset_validation",
            },
            "stage_loop": {
                "mode": "host_auto_transition",
                "history": [
                    {
                        "current_stage": "stage2_real_dataset_validation",
                        "host_next_action": "complete_stage2_real_dataset_validation",
                    }
                ],
            },
        },
        final_objective_summary={
            "recommended_next_action": "repair_stage_artifacts",
            "state_aware_route": "stage_contract_incomplete",
            "requires_stage_contract_completion": True,
        },
    )

    assert checkpoint_payload["follow_up_experiment_plan"] == {
        "plan_type": "resume_stage_contract_retry",
        "resume_from": "exp-1",
        "follow_up_intent": "resume_stage_contract_retry",
        "start_stage": "stage2_real_dataset_validation",
        "sandbox_mode": "new",
        "recommended_next_action": "complete_stage2_real_dataset_validation",
        "state_aware_route": "stage_contract_incomplete",
        "reason": "complete_stage2_real_dataset_validation",
        "reuse_existing_experiment_context": True,
    }
    assert (
        checkpoint_payload["experiment_entry_snapshot"]["recommended_next_action"]
        == "complete_stage2_real_dataset_validation"
    )


def test_checkpoint_payload_and_entry_snapshot_mirror_neutral_execution_package():
    expected_package = _build_execution_input_package_fixture(
        "stage2_real_dataset_validation",
        requested_stage="stage2_real_dataset_validation",
        sandbox_mode="reuse",
    )
    expected_mirror = build_execution_input_package_mirror(expected_package)

    checkpoint_payload = ExperimentCoordinator.build_experiment_checkpoint_payload(
        user_goal="goal",
        goal="goal",
        hypothesis="hypothesis",
        experiment_id="exp-1",
        domain="protein_structure",
        experiment_results={
            "experiment_id": "exp-1",
            EXPERIMENT_EXECUTION_PACKAGE_KEY: dict(
                expected_mirror[EXPERIMENT_EXECUTION_PACKAGE_KEY]
            ),
            LEGACY_EXECUTION_INPUT_PACKAGE_KEY: _build_execution_input_package_fixture(
                "stage1_basic_validation",
                requested_stage="stage1_basic_validation",
                sandbox_mode="new",
            ),
            "resume_context": {},
            "stages": {},
        },
        final_objective_summary={},
    )

    assert checkpoint_payload[EXPERIMENT_EXECUTION_PACKAGE_KEY] == expected_package
    assert {
        EXPERIMENT_EXECUTION_PACKAGE_KEY: checkpoint_payload[
            EXPERIMENT_EXECUTION_PACKAGE_KEY
        ],
        LEGACY_EXECUTION_INPUT_PACKAGE_KEY: checkpoint_payload[
            LEGACY_EXECUTION_INPUT_PACKAGE_KEY
        ],
    } == expected_mirror
    assert {
        EXPERIMENT_EXECUTION_PACKAGE_KEY: checkpoint_payload[
            "experiment_entry_snapshot"
        ][EXPERIMENT_EXECUTION_PACKAGE_KEY],
        LEGACY_EXECUTION_INPUT_PACKAGE_KEY: checkpoint_payload[
            "experiment_entry_snapshot"
        ][LEGACY_EXECUTION_INPUT_PACKAGE_KEY],
    } == expected_mirror
    assert checkpoint_payload["experiment_entry_snapshot"]["sandbox_mode"] == "reuse"


def test_execution_input_package_uses_neutral_legacy_key_names():
    assert LEGACY_EXECUTION_INPUT_PACKAGE_KEY == "legacy_execution_input_package"
    assert (
        LEGACY_EXECUTION_INPUT_PACKAGE_PRESENCE_KEY
        == "has_legacy_execution_input_package"
    )


def test_list_checkpoints_reports_neutral_execution_package_presence(tmp_path):
    checkpoint = ExperimentCheckpoint(checkpoint_dir=str(tmp_path))
    payload = {
        "user_goal": "test goal",
        "goal": "test goal",
        "hypothesis": "test hypothesis",
        "domain": "protein_structure",
        "experiment_id": "exp-1",
        "stages": {},
        **build_execution_input_package_mirror(
            _build_execution_input_package_fixture(
                "stage1_basic_validation",
            )
        ),
    }
    checkpoint.save_checkpoint(
        "exp-1",
        "experiment",
        payload,
    )

    listing = checkpoint.list_checkpoints()
    expected_presence = summarize_execution_input_package_presence(payload)

    assert listing[0]["has_experiment_execution_package"] == expected_presence[
        "has_experiment_execution_package"
    ]
    assert listing[0]["has_legacy_execution_input_package"] == expected_presence[
        LEGACY_EXECUTION_INPUT_PACKAGE_PRESENCE_KEY
    ]


def test_execution_input_package_presence_summary_preserves_compatibility_flags():
    assert summarize_execution_input_package_presence(
        {
            EXPERIMENT_EXECUTION_PACKAGE_KEY: _build_execution_input_package_fixture(
                "stage1_basic_validation",
            )
        }
    ) == {
        "has_experiment_execution_package": True,
        LEGACY_EXECUTION_INPUT_PACKAGE_PRESENCE_KEY: True,
    }
    assert summarize_execution_input_package_presence(
        {
            LEGACY_EXECUTION_INPUT_PACKAGE_KEY: _build_execution_input_package_fixture(
                "stage1_basic_validation",
            )
        }
    ) == {
        "has_experiment_execution_package": True,
        LEGACY_EXECUTION_INPUT_PACKAGE_PRESENCE_KEY: True,
    }
    assert summarize_execution_input_package_presence(
        {EXPERIMENT_EXECUTION_PACKAGE_KEY: "invalid"}
    ) == {
        "has_experiment_execution_package": False,
        LEGACY_EXECUTION_INPUT_PACKAGE_PRESENCE_KEY: False,
    }


def test_experiment_entry_snapshot_resume_context_normalizes_follow_up_target():
    checkpoint_payload = ExperimentCoordinator.build_experiment_checkpoint_payload(
        user_goal="goal",
        goal="goal",
        hypothesis="hypothesis",
        experiment_id="exp-1",
        domain="protein_structure",
        experiment_results={
            "experiment_id": "exp-1",
            "stage_snapshot": {
                "current_stage": "stage1_basic_validation",
                "candidate_next_stage": "stage2_real_dataset_validation",
                "next_action": "complete_stage1_basic_validation",
            },
            "experiment_state": {
                "current_stage": "stage1_basic_validation",
                "next_recommended_action": "complete_stage1_basic_validation",
            },
            "stage_loop": {
                "mode": "host_auto_transition",
                "history": [
                    {"current_stage": "stage1_basic_validation"},
                    {"current_stage": "stage2_real_dataset_validation"},
                ],
            },
        },
        final_objective_summary={
            "recommended_next_action": "",
            "state_aware_route": "stage_contract_incomplete",
            "requires_stage_contract_completion": True,
        },
    )

    assert checkpoint_payload["experiment_entry_snapshot"]["resume_context"] == {
        "requested_stage": "stage1_basic_validation",
        "follow_up_intent": "resume_stage_contract_retry",
        "recommended_next_action": "complete_stage1_basic_validation",
        "state_aware_route": "stage_contract_incomplete",
    }
    assert (
        checkpoint_payload["experiment_entry_snapshot"]["recommended_next_action"]
        == "complete_stage1_basic_validation"
    )
    assert checkpoint_payload["experiment_entry_snapshot"]["state_aware_route"] == (
        "stage_contract_incomplete"
    )
    assert (
        checkpoint_payload["experiment_entry_snapshot"]["requires_stage_contract_retry"]
        is True
    )
    assert checkpoint_payload["experiment_entry_snapshot"]["stage_snapshot"] == {
        "current_stage": "stage1_basic_validation",
        "candidate_next_stage": "stage2_real_dataset_validation",
        "next_action": "complete_stage1_basic_validation",
    }
    assert checkpoint_payload["stage_loop"]["mode"] == "host_auto_transition"
    assert (
        checkpoint_payload["experiment_entry_snapshot"]["stage_loop"]["history"][1][
            "current_stage"
        ]
        == "stage2_real_dataset_validation"
    )


def test_stage_loop_only_checkpoint_payload_and_resume_policy_use_latest_loop_history():
    checkpoint_payload = ExperimentCoordinator.build_experiment_checkpoint_payload(
        user_goal="goal",
        goal="goal",
        hypothesis="hypothesis",
        experiment_id="exp-1",
        domain="protein_structure",
        experiment_results={
            "experiment_id": "exp-1",
            "resume_context": {
                "follow_up_context": {
                    "stage_loop": {
                        "history": [
                            {"current_stage": "stage1_basic_validation"},
                            {"current_stage": "stage2_real_dataset_validation"},
                        ]
                    }
                }
            },
            "stage_loop": {
                "mode": "host_auto_transition",
                "history": [
                    {
                        "current_stage": "stage1_basic_validation",
                        "host_next_action": "complete_stage1_basic_validation",
                    },
                    {
                        "current_stage": "stage2_real_dataset_validation",
                        "host_next_action": "complete_stage2_real_dataset_validation",
                    },
                ],
                "terminal_stage_ready": False,
                "stop_reason": "transition_candidate_not_ready",
            },
        },
        final_objective_summary={
            "recommended_next_action": "",
            "state_aware_route": "stage_contract_incomplete",
            "requires_stage_contract_completion": True,
        },
    )

    assert checkpoint_payload["follow_up_experiment_plan"]["start_stage"] == (
        "stage2_real_dataset_validation"
    )
    assert checkpoint_payload["follow_up_experiment_plan"]["recommended_next_action"] == (
        "complete_stage2_real_dataset_validation"
    )
    assert checkpoint_payload["experiment_entry_snapshot"]["resume_context"] == {
        "follow_up_context": {
            "stage_loop": {
                "history": [
                    {"current_stage": "stage1_basic_validation"},
                    {"current_stage": "stage2_real_dataset_validation"},
                ]
            }
        },
        "requested_stage": "stage2_real_dataset_validation",
        "follow_up_intent": "resume_stage_contract_retry",
        "recommended_next_action": "complete_stage2_real_dataset_validation",
        "state_aware_route": "stage_contract_incomplete",
    }

    coordinator = object.__new__(ExperimentCoordinator)
    policy = coordinator.resolve_follow_up_resume_policy(
        checkpoint_data={"experiment_id": "exp-1", "data": checkpoint_payload},
        explicit_start_stage="experiment",
    )

    assert policy["effective_start_stage"] == "stage2_real_dataset_validation"
    assert (
        policy["follow_up_experiment_plan"]["recommended_next_action"]
        == "complete_stage2_real_dataset_validation"
    )


def test_extract_follow_up_experiment_plan_uses_experiment_entry_snapshot_when_top_level_fields_are_missing():
    checkpoint_data = {
        "experiment_id": "exp-1",
        "data": {
            "experiment_entry_snapshot": {
                "recommended_next_action": "complete_stage1_basic_validation",
                "state_aware_route": "stage_contract_incomplete",
                "requires_stage_contract_retry": True,
                "stage_snapshot": {
                    "current_stage": "stage1_basic_validation",
                    "candidate_next_stage": "stage2_real_dataset_validation",
                    "next_action": "complete_stage1_basic_validation",
                },
                "follow_up_experiment_plan": {
                    "plan_type": "resume_stage_contract_retry",
                    "resume_from": "exp-1",
                    "follow_up_intent": "resume_stage_contract_retry",
                    "start_stage": "stage1_basic_validation",
                    "sandbox_mode": "new",
                    "recommended_next_action": "complete_stage1_basic_validation",
                    "state_aware_route": "stage_contract_incomplete",
                    "reason": "complete_stage1_basic_validation",
                    "reuse_existing_experiment_context": True,
                },
            }
        },
    }

    plan = ExperimentCoordinator.extract_follow_up_experiment_plan(checkpoint_data)

    assert plan == checkpoint_data["data"]["experiment_entry_snapshot"][
        "follow_up_experiment_plan"
    ]


def test_extract_follow_up_experiment_plan_can_synthesize_from_entry_snapshot_resume_context_only():
    checkpoint_data = {
        "experiment_id": "exp-1",
        "data": {
            "experiment_entry_snapshot": {
                "resume_context": {
                    "requested_stage": "stage1_basic_validation",
                    "follow_up_intent": "resume_stage_contract_retry",
                    "recommended_next_action": "complete_stage1_basic_validation",
                    "state_aware_route": "stage_contract_incomplete",
                },
                "stage_snapshot": {
                    "current_stage": "stage1_basic_validation",
                    "candidate_next_stage": "stage2_real_dataset_validation",
                    "next_action": "complete_stage1_basic_validation",
                },
            }
        },
    }

    plan = ExperimentCoordinator.extract_follow_up_experiment_plan(checkpoint_data)

    assert plan == {
        "plan_type": "resume_stage_contract_retry",
        "resume_from": "exp-1",
        "follow_up_intent": "resume_stage_contract_retry",
        "start_stage": "stage1_basic_validation",
        "sandbox_mode": "new",
        "recommended_next_action": "complete_stage1_basic_validation",
        "state_aware_route": "stage_contract_incomplete",
        "reason": "complete_stage1_basic_validation",
        "reuse_existing_experiment_context": True,
    }


def test_extract_follow_up_experiment_plan_prefers_stage_truth_over_stale_resume_context_action():
    checkpoint_data = {
        "experiment_id": "exp-1",
        "data": {
            "experiment_entry_snapshot": {
                "resume_context": {
                    "requested_stage": "stage1_basic_validation",
                    "follow_up_intent": "resume_stage_contract_retry",
                    "recommended_next_action": "repair_stage_artifacts",
                    "state_aware_route": "stage_contract_incomplete",
                },
                "stage_snapshot": {
                    "current_stage": "stage1_basic_validation",
                    "candidate_next_stage": "stage2_real_dataset_validation",
                    "next_action": "complete_stage1_basic_validation",
                },
                "experiment_state": {
                    "current_stage": "stage1_basic_validation",
                    "next_recommended_action": "complete_stage1_basic_validation",
                },
            }
        },
    }

    plan = ExperimentCoordinator.extract_follow_up_experiment_plan(checkpoint_data)

    assert plan["recommended_next_action"] == "complete_stage1_basic_validation"
    assert plan["reason"] == "complete_stage1_basic_validation"
    assert plan["start_stage"] == "stage1_basic_validation"


def test_extract_follow_up_experiment_plan_reconciles_stale_top_level_plan_with_checkpoint_stage_truth():
    checkpoint_data = {
        "experiment_id": "exp-1",
        "data": {
            "follow_up_experiment_plan": {
                "plan_type": "resume_stage_contract_retry",
                "resume_from": "exp-1",
                "follow_up_intent": "resume_stage_contract_retry",
                "start_stage": "stage1_basic_validation",
                "sandbox_mode": "new",
                "recommended_next_action": "repair_stage_artifacts",
                "state_aware_route": "stage_contract_incomplete",
                "reason": "repair_stage_artifacts",
                "reuse_existing_experiment_context": True,
            },
            "stage_snapshot": {
                "current_stage": "stage2_real_dataset_validation",
                "candidate_next_stage": "stage3_systematic_tuning",
                "next_action": "complete_stage2_real_dataset_validation",
            },
            "experiment_state": {
                "current_stage": "stage2_real_dataset_validation",
                "next_recommended_action": "complete_stage2_real_dataset_validation",
            },
        },
    }

    plan = ExperimentCoordinator.extract_follow_up_experiment_plan(checkpoint_data)

    assert plan["start_stage"] == "stage2_real_dataset_validation"
    assert plan["recommended_next_action"] == "complete_stage2_real_dataset_validation"
    assert plan["reason"] == "complete_stage2_real_dataset_validation"


def test_experiment_substages_reuse_checkpoint_literature_and_hypothesis():
    for stage_name in (
        "stage1_basic_validation",
        "stage2_real_dataset_validation",
        "stage3_systematic_tuning",
        "stage4_research_exploration",
        "stage5_component_ablation",
    ):
        assert DiscoveryWorkflow._checkpoint_reuse_entry_stage(stage_name) == "experiment"
        assert DiscoveryWorkflow._should_reuse_checkpoint_literature(stage_name) is True
        assert DiscoveryWorkflow._should_reuse_checkpoint_hypothesis(stage_name) is True

    assert DiscoveryWorkflow._should_reuse_checkpoint_literature("hypothesis_gen") is True
    assert DiscoveryWorkflow._should_reuse_checkpoint_hypothesis("hypothesis_gen") is False


def test_codex_resume_launch_plan_forces_fresh_container_even_when_reuse_is_preferred(
    tmp_path,
):
    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=CodexDockerRunner(binary_parts=["docker"]),
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    coordinator = ExperimentCoordinator(experiment_agent=agent)
    launch_plan = coordinator.resolve_sandbox_launch_plan(
        hypothesis="Resume hypothesis",
        domain="protein_structure",
        resume_from="exp-1",
        preferred_mode="reuse",
    )

    assert launch_plan["sandbox_mode"] == "new"
    assert launch_plan["strategy_status"] == "force_new_required"
    assert launch_plan["sandbox_strategy"]["selected_mode"] == "new"
    assert launch_plan["sandbox_strategy"]["force_new_required"] is True
    assert (
        launch_plan["sandbox_strategy"]["resume_policy"]["resume_mode"]
        == "fresh_container_resume_without_prior_run"
    )
