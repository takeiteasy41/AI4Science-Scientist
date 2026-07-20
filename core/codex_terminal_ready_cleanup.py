from __future__ import annotations

import json
import re
import shutil
from copy import deepcopy
from pathlib import Path
from typing import Any

from agents.codex_experiment_agent import CodexExperimentAgent
from agents.supervision_engine import SupervisionEngine
from core.atomic_persistence import atomic_write_json
from core.codex_cli_runner import CodexCliRunner
from core.codex_docker_runner import CodexDockerRunner
from core.codex_run_layout import (
    build_codex_executor_attempt_dir,
    build_codex_executor_session_dir,
    build_codex_executor_root_dir,
    build_codex_reviewer_root_dir,
    build_codex_reviewer_round_dir,
    build_codex_run_dir,
    build_codex_run_host_status_path,
    build_codex_run_summary_path,
    build_codex_runs_root,
    build_codex_shared_final_closure_path,
    build_codex_stage_executor_workspace_copy_dir,
    build_codex_stage_record_path,
    build_codex_stage_reviewer_review_dir,
)
from core.experiment_control_contracts import (
    get_stage_complete_action,
    get_stage_continue_action,
    normalize_stage_state,
)
from core.experiment_state_machine import ExperimentStateMachine
from core.experiment_state_summary import (
    build_host_experiment_state_from_execution_stage,
    extract_stage_phase_sequence_summary,
)
from core.stage_registry import EXPERIMENT_SUBSTAGE_ORDER, normalize_stage


_EXECUTOR_SESSION_DIR_RE = re.compile(r"^session_(\d+)$")
_EXECUTOR_ATTEMPT_DIR_RE = re.compile(r"^attempt_(\d+)$")
_REVIEWER_DIR_RE = re.compile(r"^round_(\d+)$")
_STAGE_REVIEW_DIR_RE = re.compile(r"^review_(\d+)$")
_TERMINAL_STAGE = "stage5_component_ablation"
_FINAL_ACTION = get_stage_continue_action("completed")


def _resolve_project_root(project_root: Any | None = None) -> Path:
    if project_root is None:
        return Path(__file__).resolve().parents[1]
    return Path(project_root).resolve()


def _read_json_dict(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _list_indexed_dirs(root: Path, pattern: re.Pattern[str]) -> list[dict[str, Any]]:
    if not root.exists():
        return []
    items: list[dict[str, Any]] = []
    for child in sorted(root.iterdir()):
        if not child.is_dir():
            continue
        match = pattern.match(child.name)
        if not match:
            continue
        try:
            index = int(match.group(1))
        except (TypeError, ValueError):
            continue
        items.append({"index": index, "name": child.name, "path": str(child.resolve())})
    return items


def _select_latest_passing_reviewer_round(run_root: Path, *, current_stage: str = "") -> dict[str, Any]:
    latest: dict[str, Any] = {}
    root_candidates: list[tuple[Path, re.Pattern[str]]] = []
    if str(current_stage or "").strip():
        root_candidates.append(
            (
                build_codex_stage_reviewer_review_dir(
                    run_root.name,
                    current_stage,
                    1,
                    project_root=run_root.parents[2],
                ).parent,
                _STAGE_REVIEW_DIR_RE,
            )
        )
    root_candidates.append((run_root / "reviewer", _REVIEWER_DIR_RE))
    for reviewer_root, pattern in root_candidates:
        for item in _list_indexed_dirs(reviewer_root, pattern):
            round_dir = Path(item["path"])
            parsed_output_path = round_dir / "output" / "parsed_output.json"
            payload = _read_json_dict(parsed_output_path)
            verdict = str(payload.get("verdict", "") or "").strip().lower()
            if verdict not in {"pass", "passed"}:
                continue
            latest = {
                "round_index": int(item["index"]),
                "round_dir": str(round_dir),
                "parsed_output_json": str(parsed_output_path.resolve()),
                "payload": payload,
            }
        if latest:
            break
    return latest


def _list_executor_attempts(run_root: Path, *, current_stage: str = "", committed_session_index: int = 0) -> list[dict[str, Any]]:
    executor_root = run_root / "executor"
    items: list[dict[str, Any]] = []
    if str(current_stage or "").strip():
        stage_executor_root = (
            build_codex_stage_executor_workspace_copy_dir(
                run_root.name,
                current_stage,
                project_root=run_root.parents[2],
            ).parent
        )
        for attempt_item in _list_indexed_dirs(stage_executor_root, _EXECUTOR_ATTEMPT_DIR_RE):
            attempt_dir = Path(attempt_item["path"])
            items.append(
                {
                    "session_index": int(committed_session_index or 1),
                    "attempt_index": int(attempt_item["index"]),
                    "name": attempt_dir.name,
                    "path": str(attempt_dir.resolve()),
                }
            )
        if items:
            return items
    if not executor_root.exists():
        return items
    for session_item in _list_indexed_dirs(executor_root, _EXECUTOR_SESSION_DIR_RE):
        session_dir = Path(session_item["path"])
        for attempt_item in _list_indexed_dirs(session_dir, _EXECUTOR_ATTEMPT_DIR_RE):
            attempt_dir = Path(attempt_item["path"])
            items.append(
                {
                    "session_index": int(session_item["index"]),
                    "attempt_index": int(attempt_item["index"]),
                    "name": f"{session_dir.name}/{attempt_dir.name}",
                    "path": str(attempt_dir.resolve()),
                }
            )
    return items


def _select_committed_executor_attempt(
    run_root: Path,
    committed_session_index: int,
    committed_attempt_index: int,
    *,
    current_stage: str = "",
) -> dict[str, Any]:
    executor_items = _list_executor_attempts(
        run_root,
        current_stage=current_stage,
        committed_session_index=committed_session_index,
    )
    if not executor_items:
        return {}
    if committed_session_index > 0 and committed_attempt_index > 0:
        selected = next(
            (
                item
                for item in executor_items
                if int(item["session_index"]) == int(committed_session_index)
                and int(item["attempt_index"]) == int(committed_attempt_index)
            ),
            executor_items[-1],
        )
    else:
        selected = executor_items[-1]
    return {
        "session_index": int(selected["session_index"]),
        "attempt_index": int(selected["attempt_index"]),
        "attempt_dir": str(Path(selected["path"]).resolve()),
        "all_executor_items": executor_items,
    }


def _infer_prior_completed_stages(
    artifact_scope_id: str,
    *,
    project_root: Path,
    current_stage: str,
) -> list[str]:
    results_root = project_root / "results" / str(artifact_scope_id or "").strip()
    if not results_root.exists():
        return []
    completed: list[str] = []
    for stage_name in EXPERIMENT_SUBSTAGE_ORDER:
        if stage_name == current_stage:
            break
        stage_dir = results_root / stage_name.replace("_basic_validation", "").replace("_real_dataset_validation", "").replace("_systematic_tuning", "").replace("_research_exploration", "").replace("_component_ablation", "")
        # Use canonical stage dir names instead of reconstructing alternate aliases.
        stage_alias_map = {
            "stage1_basic_validation": "stage1",
            "stage2_real_dataset_validation": "stage2",
            "stage3_systematic_tuning": "stage3",
            "stage4_research_exploration": "stage4",
            "stage5_component_ablation": "stage5",
        }
        stage_dir = results_root / stage_alias_map.get(stage_name, stage_name)
        if (
            (stage_dir / "metrics.json").exists()
            and (stage_dir / "run_manifest.json").exists()
            and (stage_dir / "report.md").exists()
        ):
            completed.append(stage_name)
    return completed


def _build_stage_loop_history(
    *,
    experiment_id: str,
    artifact_scope_id: str,
    current_stage: str,
    committed_next_action: str,
    committed_executor_session_index: int,
    committed_executor_attempt_index: int,
    existing_stage_loop: dict[str, Any] | None,
) -> dict[str, Any]:
    stage_loop = existing_stage_loop if isinstance(existing_stage_loop, dict) else {}
    history = [
        dict(item)
        for item in stage_loop.get("history", [])
        if isinstance(stage_loop.get("history", []), list) and isinstance(item, dict)
    ]
    terminal_entry = {
        "iteration": 1,
        "current_stage": current_stage,
        "next_stage": "completed",
        "transition_candidate": False,
        "host_next_action": committed_next_action,
        "experiment_id": experiment_id,
        "artifact_scope_id": artifact_scope_id,
        "executor_session_index": committed_executor_session_index,
        "executor_attempt_index": committed_executor_attempt_index,
        "executor_session_reused": False,
    }
    if not history:
        history = [dict(terminal_entry)]
    else:
        last = history[-1]
        last_current_stage = normalize_stage(last.get("current_stage")) or str(
            last.get("current_stage", "") or ""
        ).strip()
        last_next_stage = normalize_stage(last.get("next_stage")) or str(
            last.get("next_stage", "") or ""
        ).strip()
        if last_current_stage == current_stage and last_next_stage == "completed":
            terminal_entry["iteration"] = int(last.get("iteration", len(history)) or len(history))
            history[-1] = dict(terminal_entry)
        else:
            terminal_entry["iteration"] = len(history) + 1
            history.append(dict(terminal_entry))
    return {
        "mode": str(stage_loop.get("mode", "") or "host_auto_transition"),
        "max_iterations": int(stage_loop.get("max_iterations", 12) or 12),
        "history": history,
        "stop_reason": "terminal_stage_ready_for_completed_packaging",
        "terminal_stage_ready": True,
        "visited_stages": [
            str(item.get("current_stage", "") or "").strip()
            for item in history
            if str(item.get("current_stage", "") or "").strip()
        ],
    }


def _build_cleanup_report_path(run_id: str, *, project_root: Path) -> Path:
    return build_codex_run_dir(run_id, project_root=project_root) / "shared" / "terminal_ready_cleanup_report.json"


def build_terminal_ready_cleanup_plan_for_run(
    run_id: str,
    *,
    project_root: Any | None = None,
) -> dict[str, Any]:
    resolved_project_root = _resolve_project_root(project_root)
    run_root = build_codex_run_dir(run_id, project_root=resolved_project_root)
    run_summary = _read_json_dict(build_codex_run_summary_path(run_id, project_root=resolved_project_root))
    host_status = _read_json_dict(build_codex_run_host_status_path(run_id, project_root=resolved_project_root))
    artifact_probe = _read_json_dict(run_root / "shared" / "artifact_probe_latest.json")
    artifact_validation = _read_json_dict(run_root / "shared" / "artifact_validation_summary.json")
    final_closure = _read_json_dict(run_root / "shared" / "final_closure.json")
    stage_snapshot = (
        run_summary.get("stage_snapshot", {})
        if isinstance(run_summary.get("stage_snapshot", {}), dict)
        else {}
    )
    host_transition_gate = (
        run_summary.get("host_transition_gate", {})
        if isinstance(run_summary.get("host_transition_gate", {}), dict)
        else {}
    )
    current_stage = str(
        stage_snapshot.get("current_stage", "")
        or host_status.get("current_stage", "")
        or ""
    ).strip()
    artifact_scope_id = str(
        run_summary.get("artifact_scope_id", "")
        or host_status.get("artifact_scope_id", "")
        or ""
    ).strip()
    latest_passing_round = _select_latest_passing_reviewer_round(
        run_root,
        current_stage=current_stage,
    )
    committed_round_index = int(latest_passing_round.get("round_index", 0) or 0)
    execution_stage = (
        run_summary.get("stages", {}).get("execution", {})
        if isinstance(run_summary.get("stages", {}), dict)
        and isinstance(run_summary.get("stages", {}).get("execution", {}), dict)
        else {}
    )
    committed_executor_session_index = int(
        execution_stage.get("executor_session_index", 0)
        or host_status.get("executor_session_index", 0)
        or 0
    )
    committed_executor_attempt_index = int(
        execution_stage.get("executor_attempt_index", 0)
        or host_status.get("executor_attempt_index", 0)
        or 0
    )
    latest_recorded_reviewer_round_index = int(
        execution_stage.get("reviewer_round_index", 0)
        or host_status.get("reviewer_round_index", 0)
        or 0
    )
    if (
        committed_executor_session_index > 0
        and committed_executor_attempt_index > 1
        and committed_round_index > 0
        and latest_recorded_reviewer_round_index > committed_round_index
    ):
        committed_executor_attempt_index -= 1
    committed_executor = _select_committed_executor_attempt(
        run_root,
        committed_executor_session_index,
        committed_executor_attempt_index,
        current_stage=current_stage,
    )
    committed_executor_session_index = int(
        committed_executor.get("session_index", committed_executor_session_index or 0) or 0
    )
    committed_executor_attempt_index = int(
        committed_executor.get("attempt_index", committed_executor_attempt_index or 0) or 0
    )
    executor_items = _list_executor_attempts(
        run_root,
        current_stage=current_stage,
        committed_session_index=committed_executor_session_index,
    )
    reviewer_items: list[dict[str, Any]] = []
    if current_stage:
        reviewer_items = _list_indexed_dirs(
            build_codex_stage_reviewer_review_dir(
                run_id,
                current_stage,
                1,
                project_root=resolved_project_root,
            ).parent,
            _STAGE_REVIEW_DIR_RE,
        )
    if not reviewer_items:
        reviewer_items = _list_indexed_dirs(run_root / "reviewer", _REVIEWER_DIR_RE)
    host_next_action = str(host_status.get("host_next_action", "") or "").strip()
    gate_next_action = str(host_transition_gate.get("next_action", "") or "").strip()
    gate_route_reason = str(host_transition_gate.get("route_reason", "") or "").strip()
    gate_status = str(host_transition_gate.get("gate_status", "") or "").strip().lower()
    final_closure_schema = str(final_closure.get("schema_version", "") or "").strip()
    can_repair = bool(
        current_stage == _TERMINAL_STAGE
        and committed_round_index > 0
        and bool(artifact_probe.get("ready", False))
        and bool(artifact_validation.get("ready", False))
        and artifact_scope_id
    )
    stale_executor_attempts: list[dict[str, Any]] = []
    stale_reviewer_rounds: list[dict[str, Any]] = []
    if can_repair:
        stale_executor_attempts = [
            item
            for item in executor_items
            if (
                int(item["session_index"]),
                int(item["attempt_index"]),
            )
            > (
                committed_executor_session_index,
                committed_executor_attempt_index,
            )
        ]
        stale_reviewer_rounds = [
            item for item in reviewer_items if int(item["index"]) > committed_round_index
        ]
    needs_truth_repair = bool(
        can_repair
        and (
            host_next_action != _FINAL_ACTION
            or gate_next_action != _FINAL_ACTION
            or gate_status != "ready"
            or gate_route_reason != "completed_packaging_ready"
            or final_closure_schema != "paper_ready_final_closure_v1"
        )
    )
    plan = {
        "run_id": run_id,
        "run_root": str(run_root.resolve()),
        "artifact_scope_id": artifact_scope_id,
        "current_stage": current_stage,
        "can_repair": can_repair,
        "repair_reason": (
            ""
            if can_repair
            else "latest passing reviewer round or ready artifact truth unavailable"
        ),
        "latest_passing_reviewer_round_index": committed_round_index,
        "committed_executor_session_index": committed_executor_session_index,
        "committed_executor_attempt_index": committed_executor_attempt_index,
        "committed_reviewer_round_index": committed_round_index,
        "inferred_prior_completed_stages": _infer_prior_completed_stages(
            artifact_scope_id,
            project_root=resolved_project_root,
            current_stage=current_stage or _TERMINAL_STAGE,
        ),
        "needs_truth_repair": needs_truth_repair,
        "needs_final_closure": bool(
            can_repair and final_closure_schema != "paper_ready_final_closure_v1"
        ),
        "stale_executor_attempts": stale_executor_attempts,
        "stale_reviewer_rounds": stale_reviewer_rounds,
        "already_clean": bool(
            can_repair
            and not needs_truth_repair
            and not stale_executor_attempts
            and not stale_reviewer_rounds
        ),
    }
    return plan


def inventory_terminal_ready_cleanup_candidates(
    *,
    project_root: Any | None = None,
    run_id: str | None = None,
) -> dict[str, Any]:
    resolved_project_root = _resolve_project_root(project_root)
    if str(run_id or "").strip():
        run_ids = [str(run_id).strip()]
    else:
        run_ids = [
            path.name
            for path in sorted(build_codex_runs_root(project_root=resolved_project_root).iterdir())
            if path.is_dir()
        ] if build_codex_runs_root(project_root=resolved_project_root).exists() else []
    plans = [
        build_terminal_ready_cleanup_plan_for_run(
            candidate_run_id,
            project_root=resolved_project_root,
        )
        for candidate_run_id in run_ids
    ]
    return {
        "counts": {
            "total_runs": len(plans),
            "repairable_runs": sum(1 for item in plans if item.get("can_repair", False)),
            "runs_needing_truth_repair": sum(1 for item in plans if item.get("needs_truth_repair", False)),
            "runs_with_stale_executor_attempts": sum(1 for item in plans if item.get("stale_executor_attempts", [])),
            "runs_with_stale_reviewer_rounds": sum(1 for item in plans if item.get("stale_reviewer_rounds", [])),
        },
        "runs": plans,
    }


def _apply_terminal_ready_truth_repair(
    *,
    run_id: str,
    run_summary: dict[str, Any],
    plan: dict[str, Any],
    project_root: Path,
) -> dict[str, Any]:
    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=CodexDockerRunner(binary_parts=["docker"]),
    )
    agent.project_root = project_root
    agent.results_dir = build_codex_runs_root(project_root=project_root)

    run_root = build_codex_run_dir(run_id, project_root=project_root)
    artifact_scope_id = str(plan.get("artifact_scope_id", "") or "").strip()
    current_stage = str(plan.get("current_stage", "") or _TERMINAL_STAGE).strip()
    committed_round_index = int(plan.get("committed_reviewer_round_index", 0) or 0)
    committed_executor_session_index = int(
        plan.get("committed_executor_session_index", 0) or 0
    )
    committed_executor_attempt_index = int(
        plan.get("committed_executor_attempt_index", 0) or 0
    )
    reviewer_round_dir = (
        build_codex_stage_reviewer_review_dir(
            run_id,
            current_stage,
            committed_round_index,
            project_root=project_root,
        )
        if current_stage
        else build_codex_reviewer_round_dir(
            run_id,
            committed_round_index,
            project_root=project_root,
        )
    )
    if not reviewer_round_dir.exists():
        reviewer_round_dir = build_codex_reviewer_round_dir(
            run_id,
            committed_round_index,
            project_root=project_root,
        )
    reviewer_payload = _read_json_dict(
        reviewer_round_dir / "output" / "parsed_output.json"
    )
    artifact_probe = _read_json_dict(run_root / "shared" / "artifact_probe_latest.json")
    artifact_validation = _read_json_dict(run_root / "shared" / "artifact_validation_summary.json")

    execution = (
        run_summary.get("stages", {}).get("execution", {})
        if isinstance(run_summary.get("stages", {}), dict)
        and isinstance(run_summary.get("stages", {}).get("execution", {}), dict)
        else {}
    )
    implementation_review = agent._build_implementation_review(
        reviewer_output_payload=reviewer_payload,
        reviewer_status="completed",
        review_attempt=committed_round_index,
        reviewer_round_index=committed_round_index,
        review_round_limit=committed_round_index,
        requested_stage=current_stage,
        artifact_layout={"artifact_scope_id": artifact_scope_id},
    )
    follow_up_context = {
        "stage_loop": {
            "history": [
                {"current_stage": stage_name}
                for stage_name in plan.get("inferred_prior_completed_stages", [])
                if str(stage_name).strip()
            ]
        }
    }
    supervision_state = agent._build_codex_supervision_state(
        current_stage=current_stage,
        implementation_review=implementation_review,
        reviewer_round_index=committed_round_index,
    )
    existing_stage_snapshot = (
        run_summary.get("stage_snapshot", {})
        if isinstance(run_summary.get("stage_snapshot", {}), dict)
        else {}
    )
    base_stage_state = (
        normalize_stage_state(existing_stage_snapshot, fallback=existing_stage_snapshot)
        if existing_stage_snapshot
        else ExperimentStateMachine.init_stage_state(requested_stage=current_stage)
    )
    base_stage_state.update(
        {
            "artifact_scope_id": artifact_scope_id,
            "current_stage": current_stage,
            "requested_stage": current_stage,
            "candidate_next_stage": "completed",
            "next_action": get_stage_complete_action(current_stage),
            "stage_transition_candidate": True,
            "current_stage_exit_ready": True,
            "completed_stages": list(plan.get("inferred_prior_completed_stages", [])),
            "supervisor_allow_paper_entry": False,
        }
    )
    stage_status = (
        base_stage_state.get("stage_status", {})
        if isinstance(base_stage_state.get("stage_status", {}), dict)
        else {}
    )
    for completed_stage in [
        *plan.get("inferred_prior_completed_stages", []),
        current_stage,
    ]:
        if not isinstance(stage_status.get(completed_stage, {}), dict):
            continue
        stage_status[completed_stage]["status"] = "completed"
    base_stage_state["stage_status"] = stage_status
    stage_state = normalize_stage_state(base_stage_state, fallback=base_stage_state)

    execution["status"] = "completed"
    execution["runtime_status"] = "completed"
    execution["artifact_status"] = "schema_valid"
    execution["metric_status"] = "validated"
    execution["artifact_probe"] = artifact_probe
    execution["artifact_validation"] = artifact_validation
    execution["implementation_review"] = implementation_review
    execution["supervision_state"] = supervision_state
    execution["executor_session_index"] = committed_executor_session_index
    execution["executor_attempt_index"] = committed_executor_attempt_index
    execution["executor_session_reused"] = False
    execution["reviewer_round_index"] = committed_round_index
    execution["executor_session_container_name"] = (
        f"codex-session-executor-{run_id}-{current_stage}-{committed_executor_session_index:02d}"
    )

    reviewer = (
        execution.get("reviewer", {})
        if isinstance(execution.get("reviewer", {}), dict)
        else {}
    )
    reviewer_artifacts = (
        reviewer.get("artifacts", {})
        if isinstance(reviewer.get("artifacts", {}), dict)
        else {}
    )
    reviewer["status"] = "completed"
    reviewer["verdict"] = "pass"
    reviewer["output_payload"] = reviewer_payload
    reviewer_artifacts["parsed_output_json"] = str(
        reviewer_round_dir
        / "output"
        / "parsed_output.json"
    )
    reviewer["artifacts"] = reviewer_artifacts
    execution["reviewer"] = reviewer

    execution["stage_snapshot"] = stage_state
    execution["experiment_stage_state"] = stage_state
    experiment_state = build_host_experiment_state_from_execution_stage(execution)
    execution["experiment_state"] = experiment_state
    execution["host_transition_gate"] = deepcopy(
        experiment_state.get("host_transition_gate", {})
        if isinstance(experiment_state.get("host_transition_gate", {}), dict)
        else {}
    )

    host_status = (
        execution.get("host_status", {})
        if isinstance(execution.get("host_status", {}), dict)
        else {}
    )
    host_status.update(
        {
            "status": "completed",
            "runtime_status": "completed",
            "artifact_status": "schema_valid",
            "artifact_probe_status": "ready",
            "artifact_validation_status": "ready",
            "metric_status": "validated",
            "status_bucket": "ready",
            "has_failure": False,
            "failure_type": "",
            "failure_stage": "",
            "failure_reason": "",
            "failure_summary": "Executor completed and artifacts are ready for reviewer-side handling.",
            "host_next_action": str(experiment_state.get("next_recommended_action", "") or ""),
            "host_transition_gate_status": str(
                experiment_state.get("host_transition_gate", {}).get("gate_status", "")
                if isinstance(experiment_state.get("host_transition_gate", {}), dict)
                else ""
            ),
            "reviewer_status": "completed",
            "reviewer_verdict": "pass",
            "implementation_review_gate_status": "passed",
            "implementation_review_verdict": "pass",
            "reviewer_round_index": committed_round_index,
            "reviewer_round_dir": str(
                reviewer_round_dir
            ),
            "executor_session_index": committed_executor_session_index,
            "executor_attempt_index": committed_executor_attempt_index,
            "executor_session_container_name": execution["executor_session_container_name"],
            "executor_session_dir": str(
                (
                    build_codex_stage_executor_workspace_copy_dir(
                        run_id,
                        current_stage,
                        project_root=project_root,
                    ).parent
                    if current_stage
                    else build_codex_executor_session_dir(
                        run_id,
                        committed_executor_session_index,
                        project_root=project_root,
                    )
                )
            ),
            "executor_attempt_dir": str(
                (
                    build_codex_stage_executor_workspace_copy_dir(
                        run_id,
                        current_stage,
                        project_root=project_root,
                    ).parent
                    / f"attempt_{committed_executor_attempt_index:02d}"
                    if current_stage
                    else build_codex_executor_attempt_dir(
                        run_id,
                        committed_executor_session_index,
                        committed_executor_attempt_index,
                        project_root=project_root,
                    )
                )
            ),
        }
    )
    if not Path(str(host_status.get("executor_attempt_dir", ""))).exists():
        host_status["executor_session_dir"] = str(
            build_codex_executor_session_dir(
                run_id,
                committed_executor_session_index,
                project_root=project_root,
            )
        )
        host_status["executor_attempt_dir"] = str(
            build_codex_executor_attempt_dir(
                run_id,
                committed_executor_session_index,
                committed_executor_attempt_index,
                project_root=project_root,
            )
        )
    execution["host_status"] = host_status

    run_summary["stages"]["execution"] = execution
    run_summary["stage_snapshot"] = stage_state
    run_summary["experiment_state"] = experiment_state
    run_summary["host_transition_gate"] = deepcopy(execution["host_transition_gate"])
    run_summary["final_closure"] = {}

    run_summary = agent._commit_terminal_completed_packaging_if_ready(run_summary)
    if (
        str(
            run_summary.get("stage_snapshot", {}).get("next_action", "")
            if isinstance(run_summary.get("stage_snapshot", {}), dict)
            else ""
        ).strip()
        != _FINAL_ACTION
    ):
        if not SupervisionEngine.stage_phase_recorded(
            supervision_state,
            stage_name=current_stage,
            phase_name="stage_transition",
        ):
            SupervisionEngine.transition_phase(
                supervision_state,
                phase="stage_transition",
                round_idx=max(1, committed_round_index),
                reason="terminal_ready_cleanup_completed_packaging_committed",
                stage_name=current_stage,
            )
        stage_snapshot = (
            normalize_stage_state(
                run_summary.get("stage_snapshot", {}),
                fallback=run_summary.get("stage_snapshot", {}),
            )
            if isinstance(run_summary.get("stage_snapshot", {}), dict)
            else {}
        )
        completed_stages = [
            stage_name
            for stage_name in list(stage_snapshot.get("completed_stages", []))
            if str(stage_name).strip()
        ]
        if current_stage and current_stage not in completed_stages:
            completed_stages.append(current_stage)
        stage_snapshot.update(
            {
                "current_stage": current_stage,
                "candidate_next_stage": "completed",
                "next_action": _FINAL_ACTION,
                "stage_transition_candidate": False,
                "current_stage_exit_ready": True,
                "completed_stages": completed_stages,
            }
        )
        host_transition_gate = {
            "current_stage": current_stage,
            "candidate_next_stage": "completed",
            "next_action": _FINAL_ACTION,
            "stage_transition_candidate": False,
            "gate_status": "ready",
            "route_reason": "completed_packaging_ready",
            "transition_phase_only_remaining": False,
            "transition_gate_ready": True,
            "implementation_review_gate_status": "passed",
            "same_stage_repair_allowed": False,
            "artifact_contract_ready": True,
            "validator_ready": True,
            "phase_sequence_ready": True,
            "missing_required_phase_records": [],
            "gate_status_map": {
                "technical_ready": "ready",
                "review_gate_ready": "ready",
                "artifact_validation_ready": "ready",
                "phase_sequence_ready": "ready",
                "validator_ready": "ready",
                "composed_exit_gate_ready": "ready",
            },
        }
        execution = run_summary["stages"]["execution"]
        execution["supervision_state"] = supervision_state
        execution["stage_snapshot"] = stage_snapshot
        execution["experiment_stage_state"] = stage_snapshot
        execution["host_transition_gate"] = deepcopy(host_transition_gate)
        host_status = (
            execution.get("host_status", {})
            if isinstance(execution.get("host_status", {}), dict)
            else {}
        )
        host_status["host_next_action"] = _FINAL_ACTION
        host_status["host_transition_gate_status"] = "ready"
        execution["host_status"] = host_status
        run_summary["stage_snapshot"] = stage_snapshot
        run_summary["host_transition_gate"] = deepcopy(host_transition_gate)
    run_summary["stage_loop"] = _build_stage_loop_history(
        experiment_id=str(run_summary.get("experiment_id", "") or ""),
        artifact_scope_id=artifact_scope_id,
        current_stage=current_stage,
        committed_next_action=str(run_summary.get("stage_snapshot", {}).get("next_action", "") or ""),
        committed_executor_session_index=committed_executor_session_index,
        committed_executor_attempt_index=committed_executor_attempt_index,
        existing_stage_loop=run_summary.get("stage_loop", {}),
    )
    agent._inject_stage_loop_context_into_result(
        result=run_summary,
        stage_loop_summary=run_summary["stage_loop"],
    )
    run_summary = agent._attach_terminal_final_closure_if_ready(run_summary)
    agent._persist_run_summary(run_id=run_id, results_payload=run_summary)
    agent._persist_host_status(run_id=run_id, status_payload=run_summary["stages"]["execution"]["host_status"])
    return run_summary


def _prune_stale_paths(paths: list[dict[str, Any]], *, run_root: Path) -> list[str]:
    removed: list[str] = []
    for item in paths:
        candidate = Path(str(item.get("path", "") or "")).resolve()
        if not candidate.exists():
            continue
        if not candidate.is_relative_to(run_root.resolve()):
            continue
        shutil.rmtree(candidate)
        removed.append(str(candidate))
    return removed


def repair_terminal_ready_run(
    run_id: str,
    *,
    project_root: Any | None = None,
    prune_stale_attempts: bool = False,
) -> dict[str, Any]:
    resolved_project_root = _resolve_project_root(project_root)
    plan = build_terminal_ready_cleanup_plan_for_run(
        run_id,
        project_root=resolved_project_root,
    )
    result = {"plan": plan, "applied": False, "pruned": {"executor": [], "reviewer": []}}
    if not plan.get("can_repair", False):
        return result

    run_summary = _read_json_dict(
        build_codex_run_summary_path(run_id, project_root=resolved_project_root)
    )
    repaired_summary = _apply_terminal_ready_truth_repair(
        run_id=run_id,
        run_summary=run_summary,
        plan=plan,
        project_root=resolved_project_root,
    )
    if prune_stale_attempts:
        run_root = build_codex_run_dir(run_id, project_root=resolved_project_root)
        result["pruned"]["executor"] = _prune_stale_paths(
            plan.get("stale_executor_attempts", []),
            run_root=run_root,
        )
        result["pruned"]["reviewer"] = _prune_stale_paths(
            plan.get("stale_reviewer_rounds", []),
            run_root=run_root,
        )
    report = {
        "schema_version": "codex_terminal_ready_cleanup_report_v1",
        "run_id": run_id,
        "plan": plan,
        "applied": True,
        "pruned": result["pruned"],
        "final_stage_snapshot": repaired_summary.get("stage_snapshot", {}),
        "final_host_transition_gate": repaired_summary.get("host_transition_gate", {}),
    }
    atomic_write_json(
        _build_cleanup_report_path(run_id, project_root=resolved_project_root),
        report,
        ensure_ascii=False,
        indent=2,
    )
    result["applied"] = True
    result["report_path"] = str(
        _build_cleanup_report_path(run_id, project_root=resolved_project_root)
    )
    result["final_stage_snapshot"] = repaired_summary.get("stage_snapshot", {})
    result["final_host_transition_gate"] = repaired_summary.get("host_transition_gate", {})
    return result


def apply_terminal_ready_cleanup(
    *,
    project_root: Any | None = None,
    run_id: str | None = None,
    prune_stale_attempts: bool = False,
) -> dict[str, Any]:
    inventory = inventory_terminal_ready_cleanup_candidates(
        project_root=project_root,
        run_id=run_id,
    )
    repaired_runs = []
    for item in inventory.get("runs", []):
        if not isinstance(item, dict):
            continue
        if not item.get("can_repair", False):
            continue
        if not (
            item.get("needs_truth_repair", False)
            or item.get("stale_executor_attempts", [])
            or item.get("stale_reviewer_rounds", [])
        ):
            continue
        repaired_runs.append(
            repair_terminal_ready_run(
                str(item.get("run_id", "") or ""),
                project_root=project_root,
                prune_stale_attempts=prune_stale_attempts,
            )
        )
    return {
        "inventory": inventory,
        "repaired_runs": repaired_runs,
    }


__all__ = [
    "apply_terminal_ready_cleanup",
    "build_terminal_ready_cleanup_plan_for_run",
    "inventory_terminal_ready_cleanup_candidates",
    "repair_terminal_ready_run",
]
