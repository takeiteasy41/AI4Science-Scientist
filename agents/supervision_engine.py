from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy
from typing import Any, Callable

from agents.implementation_fit_reviewer import (
    ImplementationFitReviewer,
    SUPPORTED_REVIEW_STAGES,
    get_pending_review_feedback_result,
    record_review_feedback_dispatch,
    reset_stage_review_tracking,
    should_dispatch_review_feedback,
)
from agents.supervision_decision_resolver import SupervisionDecisionResolver
from agents.supervision_request_planner import (
    apply_post_dispatch_updates as apply_post_dispatch_updates_via_planner,
    build_continue_request as build_continue_request_via_planner,
    build_finalize_request as build_finalize_request_via_planner,
    build_repair_request as build_repair_request_via_planner,
    build_stage_transition_request as build_stage_transition_request_via_planner,
    derive_post_dispatch_updates as derive_post_dispatch_updates_via_planner,
    select_request as select_request_via_planner,
    should_request_stage_transition as should_request_stage_transition_via_planner,
    should_request_structured_finalize_now as should_request_structured_finalize_now_via_planner,
)
from core.supervision_context import (
    SupervisionDecisionContext,
    SupervisionDispatchContext,
)
from core.artifact_validator import summarize_artifact_probe
from core.experiment_control_contracts import (
    build_supervision_decision,
    build_fallback_supervision_decision,
    normalize_paper_entry_policy,
    normalize_stage_state,
    normalize_supervision_decision,
)
from core.experiment_schema import normalize_stage_policy_payload
from core.experiment_state_summary import (
    build_compact_supervision_state_view as build_compact_supervision_state_view_payload,
    build_host_experiment_state_summary,
)
from core.experiment_artifact_contracts import get_required_artifact_keys
from core.experiment_state_machine import (
    ExperimentStateMachine,
    resolve_review_gate_status,
)
from core.stage_runtime_config import (
    STAGE_EXIT_PHASE_SEQUENCE,
    build_stage_runtime_config as build_stage_runtime_config_payload,
    normalize_stage_exit_phase_name,
)
from core.stage_progression_policy import build_default_stage_policy
from core.state_evidence import (
    append_state_aware_follow_up_summary,
    build_state_evidence,
)


FallbackDecisionBuilder = Callable[..., dict[str, Any]]
InstructionBuilder = Callable[[], str]
LatestActionKindResolver = Callable[[list[dict[str, Any]]], str]
TransitionPhaseCallback = Callable[..., None]
ResolveDecisionCallback = Callable[..., dict[str, Any]]
TryControlRunCallback = Callable[[dict[str, Any]], bool]
FeedbackInstructionBuilder = Callable[..., str]
RecordDecisionCallback = Callable[..., None]
ApplyDecisionCallback = Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]]
NextStageNameResolver = Callable[[str], str]
ProgressTrackerBuilder = Callable[[], dict[str, Any]]
ArtifactProbeProgressMarkerBuilder = Callable[[dict[str, Any]], str]
ArtifactProbeRecoverySignalChecker = Callable[[dict[str, Any]], bool]
ActiveRunChecker = Callable[[dict[str, Any]], bool]

_MEANINGFUL_PROGRESS_MESSAGE_MARKERS = (
    "/workspace/project/results/",
    "results/",
    "metrics.json",
    "dataset_manifest.json",
    "run_manifest.json",
    "report.md",
    "created",
    "wrote",
    "saved",
    "executed",
    "execution completed",
    "run completed",
    "finished",
    "fixed",
    "resolved",
    "rerun",
    "re-run",
    "traceback",
    "exception",
)
_PLANNING_ONLY_MESSAGE_MARKERS = (
    "update plan",
    "updating plan",
    "plan status",
    "i will",
    "i'll",
    "will now",
    "going to",
    "next step",
    "next i",
    "continue to",
    "still working",
    "汇报",
    "计划",
    "下一步",
    "我会",
)
_READ_ONLY_EXPLORATION_MESSAGE_MARKERS = (
    "i'm reading",
    "i’m reading",
    "i'm checking",
    "i’m checking",
    "i'm inspecting",
    "i’m inspecting",
    "i'm listing",
    "i’m listing",
    "i'm locating",
    "i’m locating",
    "i'm extracting",
    "i’m extracting",
    "i'm opening",
    "i’m opening",
    "i'm sketching",
    "i’m sketching",
)
_STALE_IMPLEMENTATION_REVIEW_REDISPATCH_ROUND_GAP = 10
_NUMERIC_PROGRESS_PATTERN = re.compile(
    r"\b(?:accuracy|loss|rmse|rmsd|f1|tm[_ -]?score|runtime|epoch|step)\b[^0-9\-+]{0,12}[-+]?\d",
    re.IGNORECASE,
)
_FOLLOW_UP_ROOT_PIN_PATTERN = re.compile(
    (
        r"^keep (?:(?:the )?(?:experiment-scoped )?results root|"
        r"/workspace/project/results(?:/[^ ]+)?/?) pinned to "
        r"(?:the )?(?:current|active) stage until"
    ),
    re.IGNORECASE,
)
_FOLLOW_UP_ROOT_ALIGNMENT_PATTERN = re.compile(
    r"^while .+(?:root|experiment-scoped canonical) metrics/report/manifests.+stage_phase_sequence\.json",
    re.IGNORECASE,
)
_FOLLOW_UP_AUTONOMY_MARKERS = (
    "keep your own autonomy",
    "keep autonomy for planning and execution",
    "preserve autonomy",
)
_FOLLOW_UP_NEXT_STAGE_PREP_MARKERS = (
    "if you prepare ",
    "do not mirror ",
)
_COMPACT_FINISH_GUARD_LINE = (
    "Do not finish or declare stage completion until the supervisor explicitly approves."
)
_COMPACT_ROOT_PIN_LINE = (
    "Keep the experiment-scoped results root pinned to the active stage until the supervisor confirms a transition."
)
_COMPACT_ROOT_ALIGNMENT_LINE = (
    "Keep experiment-scoped canonical metrics/manifests/report/STAGE_PHASE_SEQUENCE aligned to the active stage."
)
_COMPACT_AUTONOMY_LINE = (
    "Preserve your own planning, tool, coding, and debugging autonomy."
)
_COMPACT_NEXT_STAGE_PREP_LINE = (
    "Keep any next-stage preparation only in stage-owned next-stage paths until the supervisor confirms the transition."
)
_VISIBLE_SUPERVISOR_SOURCE_LABEL = "host-side supervisor"
_DUPLICATE_INSTRUCTION_REDISPATCH_ROUND_GAP = 5
_DUPLICATE_INSTRUCTION_REDISPATCH_IDLE_MIN_ROUNDS = 3
_VISIBLE_PHASE_SOURCE_LABELS = frozenset(
    {
        _VISIBLE_SUPERVISOR_SOURCE_LABEL,
        "implementation_review",
        "stage_transition",
        "transition_approval",
    }
)


def _message_change_counts_as_progress(message: str) -> bool:
    if not isinstance(message, str) or not message.strip():
        return False
    normalized = " ".join(message.strip().lower().split())
    if not normalized:
        return False
    if any(marker in normalized for marker in _READ_ONLY_EXPLORATION_MESSAGE_MARKERS):
        return False
    if _NUMERIC_PROGRESS_PATTERN.search(normalized):
        return True
    if any(marker in normalized for marker in _MEANINGFUL_PROGRESS_MESSAGE_MARKERS):
        return True
    if any(marker in normalized for marker in _PLANNING_ONLY_MESSAGE_MARKERS):
        return False
    return False

_STAGE_EXIT_PHASE_SEQUENCE = STAGE_EXIT_PHASE_SEQUENCE
_STAGE_EXIT_PHASE_INDEX = {
    phase_name: idx for idx, phase_name in enumerate(_STAGE_EXIT_PHASE_SEQUENCE)
}


def _build_stage_phase_entry(stage_name: str) -> dict[str, Any]:
    next_expected = (
        _STAGE_EXIT_PHASE_SEQUENCE[0] if stage_name in SUPPORTED_REVIEW_STAGES else ""
    )
    return {
        "stage": stage_name,
        "stage_instance_id": "",
        "instance_counter": 0,
        "required_sequence": list(_STAGE_EXIT_PHASE_SEQUENCE),
        "recorded_sequence": [],
        "current_phase": "",
        "next_expected_phase": next_expected,
        "sequence_completed": False,
        "history": [],
        "invalid_transitions": [],
    }


def _build_deterministic_transition_decision(
    *,
    request: dict[str, Any],
    stage_state: dict[str, Any],
    state_evidence: dict[str, Any] | None = None,
) -> dict[str, Any]:
    normalized_stage_state = normalize_stage_state(
        stage_state,
        fallback=stage_state,
    )
    normalized_state_evidence = (
        state_evidence if isinstance(state_evidence, dict) else {}
    )
    host_transition_gate = (
        normalized_state_evidence.get("host_transition_gate", {})
        if isinstance(normalized_state_evidence.get("host_transition_gate", {}), dict)
        else {}
    )
    current_stage = str(
        host_transition_gate.get("current_stage", "")
        or normalized_stage_state.get("current_stage", "stage1_basic_validation")
        or "stage1_basic_validation"
    ).strip()
    next_stage = str(
        host_transition_gate.get("candidate_next_stage", "")
        or normalized_stage_state.get("candidate_next_stage", current_stage)
        or current_stage
    ).strip()
    transition_candidate = bool(
        host_transition_gate.get("stage_transition_candidate", False)
    )
    gate_status = str(host_transition_gate.get("gate_status", "") or "").strip().lower()
    explicit_next_action = str(
        host_transition_gate.get("next_action", "")
        or normalized_stage_state.get("next_action", "")
        or ""
    ).strip()
    transition_probe_state = normalize_stage_state(
        {
            **normalized_stage_state,
            "current_stage": current_stage,
            "candidate_next_stage": next_stage,
            "next_action": explicit_next_action
            or normalized_stage_state.get("next_action", ""),
            "stage_transition_candidate": transition_candidate,
            "current_stage_exit_ready": bool(
                normalized_stage_state.get("current_stage_exit_ready", False)
            ),
        },
        fallback=normalized_stage_state,
    )
    allow_stage_exit = bool(
        gate_status == "ready"
        and ExperimentStateMachine.should_request_stage_transition(
            transition_probe_state
        )
    )
    next_action = ExperimentStateMachine.resolve_post_transition_next_action(
        current_stage=current_stage,
        next_stage=next_stage,
        requested_next_action=explicit_next_action
        or transition_probe_state.get("next_action", ""),
        allow_stage_exit=allow_stage_exit,
    )
    decision_type = (
        "transition_stage" if allow_stage_exit and next_stage != current_stage else "continue"
    )
    return build_supervision_decision(
        decision_type=decision_type,
        current_stage=current_stage,
        next_stage=next_stage,
        next_action=next_action,
        immediate_priority=next_action,
        allow_stage_exit=allow_stage_exit,
        instruction=str(request.get("fallback_text", "") or "").strip(),
        source="deterministic_transition",
    )


class SupervisionEngine:
    """Host-side owner facade for supervision decisions and stage-exit control."""

    def __init__(
        self,
        *,
        state_controller: Any | None = None,
        fallback_decision_builder: FallbackDecisionBuilder | None = None,
    ) -> None:
        self.state_controller = state_controller
        self._fallback_decision_builder = (
            fallback_decision_builder or self._default_fallback_decision_builder
        )
        self._decision_resolver = SupervisionDecisionResolver(
            state_controller=state_controller,
            fallback_decision_builder=self._fallback_decision_builder,
        )

    @staticmethod
    def resolve_implementation_review_max_rounds(
        supervision_state: dict[str, Any] | None,
    ) -> int:
        if not isinstance(supervision_state, dict):
            return 2
        review_root = (
            supervision_state.get("implementation_fit_review", {})
            if isinstance(supervision_state.get("implementation_fit_review", {}), dict)
            else {}
        )
        return max(1, int(review_root.get("max_rounds", 0) or 2))

    @staticmethod
    def _build_stage_instance_id(stage_name: str, counter: int) -> str:
        normalized_stage = str(stage_name or "").strip() or "stage1_basic_validation"
        return f"{normalized_stage}#{max(1, int(counter or 1))}"

    @staticmethod
    def _ensure_stage_instance_tracker(state: dict[str, Any]) -> dict[str, Any]:
        tracker = state.setdefault("stage_instance_tracker", {})
        if not isinstance(tracker, dict):
            tracker = {}
            state["stage_instance_tracker"] = tracker
        stage_counters = tracker.setdefault("stage_counters", {})
        if not isinstance(stage_counters, dict):
            stage_counters = {}
            tracker["stage_counters"] = stage_counters
        stage_instances = tracker.setdefault("stage_instances", {})
        if not isinstance(stage_instances, dict):
            stage_instances = {}
            tracker["stage_instances"] = stage_instances
        tracker.setdefault("current_stage", "")
        tracker.setdefault("current_instance_id", "")
        tracker.setdefault("fresh_sandbox_reset_applied", False)
        return tracker

    @staticmethod
    def _scrub_stage_review_evidence(
        stage_state: dict[str, Any],
        *,
        stage_name: str,
    ) -> dict[str, Any]:
        if not isinstance(stage_state, dict):
            return {}
        stage_status = (
            stage_state.get("stage_status", {})
            if isinstance(stage_state.get("stage_status", {}), dict)
            else {}
        )
        current_stage_status = (
            stage_status.get(stage_name, {})
            if isinstance(stage_status.get(stage_name, {}), dict)
            else {}
        )
        if not isinstance(current_stage_status, dict):
            return stage_state
        current_stage_status["evidence"] = [
            item
            for item in current_stage_status.get("evidence", [])
            if str(item).strip()
            and not str(item).startswith("implementation_fit_review_")
        ]
        stage_status[stage_name] = current_stage_status
        stage_state["stage_status"] = stage_status
        return stage_state

    @staticmethod
    def _reset_stage_phase_entry(
        state: dict[str, Any],
        *,
        stage_name: str,
        stage_instance_id: str,
        instance_counter: int,
    ) -> None:
        fsm = state.setdefault("stage_phase_fsm", {})
        if not isinstance(fsm, dict):
            fsm = {}
            state["stage_phase_fsm"] = fsm
        fsm["sequence"] = list(_STAGE_EXIT_PHASE_SEQUENCE)
        stages = fsm.setdefault("stages", {})
        if not isinstance(stages, dict):
            stages = {}
            fsm["stages"] = stages
        stage_entry = _build_stage_phase_entry(stage_name)
        stage_entry["stage_instance_id"] = str(stage_instance_id or "").strip()
        stage_entry["instance_counter"] = int(instance_counter or 0)
        stages[stage_name] = stage_entry
        fsm["current_stage"] = stage_name

    @staticmethod
    def _reset_stage_instance_tracking(
        state: dict[str, Any],
        *,
        stage_name: str,
        stage_state: dict[str, Any],
    ) -> dict[str, Any]:
        tracker = SupervisionEngine._ensure_stage_instance_tracker(state)
        stage_counters = (
            tracker.get("stage_counters", {})
            if isinstance(tracker.get("stage_counters", {}), dict)
            else {}
        )
        next_counter = int(stage_counters.get(stage_name, 0) or 0) + 1
        stage_counters[stage_name] = next_counter
        tracker["stage_counters"] = stage_counters
        stage_instance_id = SupervisionEngine._build_stage_instance_id(
            stage_name,
            next_counter,
        )
        stage_instances = (
            tracker.get("stage_instances", {})
            if isinstance(tracker.get("stage_instances", {}), dict)
            else {}
        )
        stage_instances[stage_name] = {
            "instance_id": stage_instance_id,
            "counter": next_counter,
        }
        tracker["stage_instances"] = stage_instances
        tracker["current_stage"] = stage_name
        tracker["current_instance_id"] = stage_instance_id

        resume_context = (
            state.get("resume_context", {})
            if isinstance(state.get("resume_context", {}), dict)
            else {}
        )
        if str(resume_context.get("sandbox_mode", "") or "").strip().lower() == "new":
            tracker["fresh_sandbox_reset_applied"] = True

        reset_stage_review_tracking(
            state,
            current_stage=stage_name,
            max_rounds=SupervisionEngine.resolve_implementation_review_max_rounds(state),
            stage_instance_id=stage_instance_id,
            instance_counter=next_counter,
        )
        SupervisionEngine._reset_stage_phase_entry(
            state,
            stage_name=stage_name,
            stage_instance_id=stage_instance_id,
            instance_counter=next_counter,
        )
        normalized_stage_state = SupervisionEngine._scrub_stage_review_evidence(
            deepcopy(stage_state) if isinstance(stage_state, dict) else {},
            stage_name=stage_name,
        )
        if (
            str(state.get("current_phase_stage", "") or "").strip() == stage_name
            and normalize_stage_exit_phase_name(str(state.get("current_phase", "") or ""))
        ):
            state["current_phase"] = "execution"
            state["current_phase_stage"] = stage_name
            state["phase_reason"] = "stage_instance_reset"
        return normalized_stage_state

    def decide(
        self,
        *,
        intent: str,
        stage_state: dict[str, Any],
        artifact_probe: dict[str, Any],
        dataset_policy: str,
        paper_entry_policy: str,
        latest_message: str,
        latest_errors: list[str],
        fallback_text: str,
    ) -> dict[str, Any]:
        return self._decision_resolver.decide(
            intent=intent,
            stage_state=stage_state,
            artifact_probe=artifact_probe,
            dataset_policy=dataset_policy,
            paper_entry_policy=paper_entry_policy,
            latest_message=latest_message,
            latest_errors=latest_errors,
            fallback_text=fallback_text,
        )

    def decide_from_context(
        self,
        context: SupervisionDecisionContext,
    ) -> dict[str, Any]:
        return self._decision_resolver.decide_from_context(context)

    @staticmethod
    def resolve_decision(
        *,
        supervision_engine: Any | None = None,
        state_controller: Any | None = None,
        fallback_decision_builder: FallbackDecisionBuilder | None = None,
        intent: str,
        stage_state: dict[str, Any],
        artifact_probe: dict[str, Any],
        dataset_policy: str,
        paper_entry_policy: str,
        latest_message: str,
        latest_errors: list[str],
        fallback_text: str,
        experiment_state_summary: dict[str, Any] | None = None,
        ) -> dict[str, Any]:
        effective_supervision_engine = (
            supervision_engine
            if supervision_engine is not None
            else SupervisionEngine(
                state_controller=state_controller,
                fallback_decision_builder=fallback_decision_builder,
            )
        )
        normalized_stage_state = stage_state if isinstance(stage_state, dict) else {}
        normalized_artifact_probe = (
            artifact_probe if isinstance(artifact_probe, dict) else {}
        )
        normalized_latest_errors = (
            latest_errors if isinstance(latest_errors, list) else []
        )
        normalized_experiment_state_summary = (
            experiment_state_summary
            if isinstance(experiment_state_summary, dict)
            else {}
        )
        state_evidence = build_state_evidence(
            stage_state=normalized_stage_state,
            artifact_probe=normalized_artifact_probe,
            latest_errors=normalized_latest_errors,
            experiment_state_summary=normalized_experiment_state_summary,
        )
        context = SupervisionDecisionContext(
            intent=intent,
            stage_state=normalized_stage_state,
            artifact_probe=normalized_artifact_probe,
            dataset_policy=dataset_policy,
            paper_entry_policy=paper_entry_policy,
            latest_message=latest_message,
            latest_errors=normalized_latest_errors,
            fallback_text=fallback_text,
            experiment_state_summary=normalized_experiment_state_summary,
            state_evidence=state_evidence,
        )
        decide_from_context = getattr(
            effective_supervision_engine,
            "decide_from_context",
            None,
        )
        if callable(decide_from_context):
            return decide_from_context(context)
        return effective_supervision_engine.decide(
            intent=context.intent,
            stage_state=context.stage_state,
            artifact_probe=context.artifact_probe,
            dataset_policy=context.dataset_policy,
            paper_entry_policy=context.paper_entry_policy,
            latest_message=context.latest_message,
            latest_errors=context.latest_errors,
            fallback_text=context.fallback_text,
        )

    def build_repair_request(
        self,
        *,
        stage_state: dict[str, Any] | None = None,
        latest_errors: list[str],
        repair_instruction_builder: InstructionBuilder,
        state_evidence: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        return build_repair_request_via_planner(
            stage_state=stage_state,
            latest_errors=latest_errors,
            repair_instruction_builder=repair_instruction_builder,
            state_evidence=state_evidence,
        )

    def build_stage_transition_request(
        self,
        *,
        transition_instruction_builder: InstructionBuilder,
        stage_state: dict[str, Any] | None = None,
        state_evidence: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return build_stage_transition_request_via_planner(
            transition_instruction_builder=transition_instruction_builder,
            stage_state=stage_state,
            state_evidence=state_evidence,
        )

    def build_finalize_request(
        self,
        *,
        finalize_instruction_builder: InstructionBuilder,
        deferred_reason: str,
        phase_reason: str,
        stage_state: dict[str, Any] | None = None,
        state_evidence: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return build_finalize_request_via_planner(
            finalize_instruction_builder=finalize_instruction_builder,
            deferred_reason=deferred_reason,
            phase_reason=phase_reason,
            stage_state=stage_state,
            state_evidence=state_evidence,
        )

    def build_continue_request(
        self,
        *,
        continue_instruction_builder: InstructionBuilder,
        stage_state: dict[str, Any] | None = None,
        state_evidence: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return build_continue_request_via_planner(
            continue_instruction_builder=continue_instruction_builder,
            stage_state=stage_state,
            state_evidence=state_evidence,
        )

    def select_request(
        self,
        *,
        stage_state: dict[str, Any],
        artifact_probe: dict[str, Any],
        latest_errors: list[str],
        idle_rounds: int,
        finalize_requested: bool,
        idle_rounds_before_finalize: int,
        idle_rounds_before_nudge: int,
        transition_instruction_builder: InstructionBuilder,
        missing_artifact_instruction_builder: InstructionBuilder,
        numeric_metrics_instruction_builder: InstructionBuilder,
        switch_real_dataset_instruction_builder: InstructionBuilder,
        switch_domain_relevant_dataset_instruction_builder: InstructionBuilder,
        restore_real_dataset_instruction_builder: InstructionBuilder | None = None,
        request_artifact_instruction_builder: InstructionBuilder | None = None,
        repair_instruction_builder: InstructionBuilder,
        finalize_instruction_builder: InstructionBuilder,
        continue_instruction_builder: InstructionBuilder,
        state_evidence: dict[str, Any] | None = None,
        stage_policy: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        return select_request_via_planner(
            stage_state=stage_state,
            artifact_probe=artifact_probe,
            latest_errors=latest_errors,
            idle_rounds=idle_rounds,
            finalize_requested=finalize_requested,
            idle_rounds_before_finalize=idle_rounds_before_finalize,
            idle_rounds_before_nudge=idle_rounds_before_nudge,
            transition_instruction_builder=transition_instruction_builder,
            missing_artifact_instruction_builder=missing_artifact_instruction_builder,
            numeric_metrics_instruction_builder=numeric_metrics_instruction_builder,
            switch_real_dataset_instruction_builder=switch_real_dataset_instruction_builder,
            switch_domain_relevant_dataset_instruction_builder=(
                switch_domain_relevant_dataset_instruction_builder
            ),
            restore_real_dataset_instruction_builder=(
                restore_real_dataset_instruction_builder
            ),
            request_artifact_instruction_builder=request_artifact_instruction_builder,
            repair_instruction_builder=repair_instruction_builder,
            finalize_instruction_builder=finalize_instruction_builder,
            continue_instruction_builder=continue_instruction_builder,
            state_evidence=state_evidence,
            stage_policy=stage_policy,
        )

    @staticmethod
    def build_stage_runtime_config(
        stage: Any,
        *,
        next_stage: Any | None = None,
    ) -> dict[str, Any]:
        return build_stage_runtime_config_payload(stage, next_stage=next_stage)

    @staticmethod
    def _normalize_supervision_gate_value(value: Any) -> str:
        return str(value or "").strip().lower()

    @staticmethod
    def _derive_supervision_visibility(
        *,
        execution_status: Any,
        latest_agent_state: Any,
    ) -> dict[str, Any]:
        normalized_execution_status = (
            SupervisionEngine._normalize_supervision_gate_value(execution_status)
        )
        normalized_agent_state = (
            SupervisionEngine._normalize_supervision_gate_value(latest_agent_state)
        )

        waiting_for_task_execution_statuses = {"idle", "finished"}
        running_execution_statuses = {"running", "queued"}
        waiting_for_confirmation_execution_statuses = {"waiting_for_confirmation"}
        stopped_execution_statuses = {"paused", "stopped"}
        error_execution_statuses = {"error", "stuck"}

        waiting_for_task_agent_states = {
            "awaiting_user_input",
            "finished",
            "user_confirmed",
            "user_rejected",
        }
        running_agent_states = {"running", "loading", "init"}
        waiting_for_confirmation_agent_states = {"awaiting_user_confirmation"}
        stopped_agent_states = {"paused", "stopped", "rejected"}
        error_agent_states = {"error", "rate_limited"}

        if normalized_execution_status:
            if normalized_execution_status in waiting_for_task_execution_statuses:
                return {
                    "waiting_for_task_visible": True,
                    "status_label": "waiting_for_task",
                    "status_source": "execution_status",
                }
            if normalized_execution_status in running_execution_statuses:
                return {
                    "waiting_for_task_visible": False,
                    "status_label": "running_task",
                    "status_source": "execution_status",
                }
            if normalized_execution_status in waiting_for_confirmation_execution_statuses:
                return {
                    "waiting_for_task_visible": False,
                    "status_label": "waiting_for_user_confirmation",
                    "status_source": "execution_status",
                }
            if normalized_execution_status in stopped_execution_statuses:
                return {
                    "waiting_for_task_visible": False,
                    "status_label": "agent_stopped",
                    "status_source": "execution_status",
                }
            if normalized_execution_status in error_execution_statuses:
                return {
                    "waiting_for_task_visible": False,
                    "status_label": "error",
                    "status_source": "execution_status",
                }

        if normalized_agent_state:
            if normalized_agent_state in waiting_for_task_agent_states:
                return {
                    "waiting_for_task_visible": True,
                    "status_label": "waiting_for_task",
                    "status_source": "agent_state",
                }
            if normalized_agent_state in running_agent_states:
                return {
                    "waiting_for_task_visible": False,
                    "status_label": "running_task",
                    "status_source": "agent_state",
                }
            if normalized_agent_state in waiting_for_confirmation_agent_states:
                return {
                    "waiting_for_task_visible": False,
                    "status_label": "waiting_for_user_confirmation",
                    "status_source": "agent_state",
                }
            if normalized_agent_state in stopped_agent_states:
                return {
                    "waiting_for_task_visible": False,
                    "status_label": "agent_stopped",
                    "status_source": "agent_state",
                }
            if normalized_agent_state in error_agent_states:
                return {
                    "waiting_for_task_visible": False,
                    "status_label": "error",
                    "status_source": "agent_state",
                }

        return {
            "waiting_for_task_visible": False,
            "status_label": "unknown",
            "status_source": "",
        }

    @staticmethod
    def gate_indicates_waiting_for_task(supervision_gate: dict[str, Any]) -> bool:
        if not isinstance(supervision_gate, dict):
            return False
        return bool(supervision_gate.get("waiting_for_task_visible", False))

    @staticmethod
    def build_supervision_gate(
        *,
        adapter: Any,
        run_id: str,
        events: list[dict[str, Any]],
        wait_for_idle_before_supervision: bool,
        latest_action_kind_resolver: LatestActionKindResolver,
    ) -> dict[str, Any]:
        # Preserve the legacy argument for call compatibility, but keep
        # Waiting-for-task gating hard-enforced in the main supervision flow.
        del wait_for_idle_before_supervision
        latest_agent_state = adapter.extract_latest_agent_state(events)
        execution_status = ""
        status_source = "event_stream"
        try:
            execution_status = adapter.get_execution_status(run_id)
            if execution_status:
                status_source = "conversation_info"
        except Exception:
            execution_status = ""

        latest_action_kind = latest_action_kind_resolver(events)
        latest_finish_claim_observed = latest_action_kind == "finishaction"
        latest_terminal_claim_observed = latest_action_kind == "terminalaction"
        latest_finish_claim_id = ""
        latest_finish_claim_timestamp = ""
        for event in reversed(events):
            if (
                str(event.get("kind", "") or "").strip() == "ActionEvent"
                and str(event.get("tool_name", "") or "").strip().lower() == "finish"
            ):
                latest_finish_claim_id = str(event.get("id", "") or "").strip()
                latest_finish_claim_timestamp = str(
                    event.get("timestamp", "") or ""
                ).strip()
                break
        visibility = SupervisionEngine._derive_supervision_visibility(
            execution_status=execution_status,
            latest_agent_state=latest_agent_state,
        )
        base_gate = {
            "execution_status": execution_status,
            "latest_agent_state": latest_agent_state,
            "latest_action_kind": latest_action_kind,
            "latest_finish_claim_observed": latest_finish_claim_observed,
            "latest_finish_claim_id": latest_finish_claim_id,
            "latest_finish_claim_timestamp": latest_finish_claim_timestamp,
            "latest_terminal_claim_observed": latest_terminal_claim_observed,
            "status_source": status_source,
            "waiting_for_task_visible": bool(
                visibility.get("waiting_for_task_visible", False)
            ),
            "idle_gate_satisfied": bool(
                visibility.get("waiting_for_task_visible", False)
            ),
            "status_label": str(visibility.get("status_label", "") or ""),
            "status_label_source": str(visibility.get("status_source", "") or ""),
            "dispatch_mode": "wait_for_idle",
            "dispatch_exception": "",
            "runtime_blocked": False,
            "runtime_repair_required": False,
        }

        if str(visibility.get("status_label", "") or "") == "running_task":
            return {
                **base_gate,
                "can_dispatch": False,
                "reason": "agent_still_running",
            }

        if bool(visibility.get("waiting_for_task_visible", False)):
            return {
                **base_gate,
                "can_dispatch": True,
                "reason": "agent_idle_waiting_for_task",
                "dispatch_mode": "idle_gate_satisfied",
            }

        if (
            str(visibility.get("status_label", "") or "")
            == "waiting_for_user_confirmation"
        ):
            return {
                **base_gate,
                "can_dispatch": False,
                "reason": "agent_waiting_for_user_confirmation",
            }

        if (
            str(visibility.get("status_label", "") or "")
            in {"agent_stopped", "error"}
        ):
            return {
                **base_gate,
                "can_dispatch": False,
                "reason": "agent_not_waiting_for_task",
            }

        return {
            **base_gate,
            "can_dispatch": False,
            "reason": "runtime_status_unknown_blocked",
            "runtime_blocked": True,
            "runtime_repair_required": True,
        }

    @staticmethod
    def build_experiment_state_summary(
        *,
        stage_state: dict[str, Any],
        artifact_probe: dict[str, Any],
        supervision_state: dict[str, Any],
        supervision_decision: dict[str, Any],
        dataset_selection: dict[str, Any],
        execution_status: str,
    ) -> dict[str, Any]:
        artifact_probe = artifact_probe if isinstance(artifact_probe, dict) else {}
        details = (
            artifact_probe.get("details", {})
            if isinstance(artifact_probe.get("details", {}), dict)
            else {}
        )
        metrics_detail = (
            details.get("metrics_json", {})
            if isinstance(details.get("metrics_json", {}), dict)
            else {}
        )
        dataset_detail = (
            details.get("dataset_manifest_json", {})
            if isinstance(details.get("dataset_manifest_json", {}), dict)
            else {}
        )
        run_manifest_detail = (
            details.get("run_manifest_json", {})
            if isinstance(details.get("run_manifest_json", {}), dict)
            else {}
        )
        artifact_ready = bool(artifact_probe.get("ready", False))
        has_missing_or_invalid = bool(
            artifact_probe.get("missing") or artifact_probe.get("invalid")
        )
        artifact_status = (
            "schema_valid"
            if artifact_ready
            else ("invalid" if has_missing_or_invalid else "unavailable")
        )
        metric_status = (
            "valid"
            if bool(metrics_detail.get("has_numeric_metrics", False))
            else ("invalid" if metrics_detail.get("present", False) else "unavailable")
        )
        runtime_status = str(execution_status or "unknown").strip() or "unknown"
        if runtime_status not in {
            "completed",
            "running",
            "queued",
            "error",
            "failed",
            "stuck",
            "skipped",
            "incomplete",
            "unknown",
        }:
            runtime_status = "unknown"
        artifacts: dict[str, Any] = {}
        data_source = {
            "source": str(dataset_detail.get("source", "") or "").strip(),
            "dataset_name": str(dataset_detail.get("dataset_name", "") or "").strip(),
            "is_synthetic": not bool(dataset_detail.get("is_real_data", False)),
        }
        if any(data_source.values()):
            artifacts["data_source"] = data_source
        metrics_path = str(metrics_detail.get("path", "") or "").strip()
        dataset_path = str(dataset_detail.get("path", "") or "").strip()
        run_manifest_path = str(run_manifest_detail.get("path", "") or "").strip()
        report_path = str(
            (
                details.get("report_md", {})
                if isinstance(details.get("report_md", {}), dict)
                else {}
            ).get("path", "")
            or ""
        ).strip()
        if metrics_detail.get("present", False):
            artifacts["metrics_json"] = metrics_path or "probe://metrics_json"
        if dataset_detail.get("present", False):
            artifacts["dataset_manifest_json"] = (
                dataset_path or "probe://dataset_manifest_json"
            )
        if run_manifest_detail.get("present", False):
            artifacts["run_manifest_json"] = (
                run_manifest_path or "probe://run_manifest_json"
            )
        if details.get("report_md", {}).get("present", False):
            artifacts["report_md"] = report_path or "probe://report_md"
        canonical_stage_snapshot = SupervisionEngine.resolve_stage_snapshot(
            supervision_state,
            fallback_stage_state=stage_state,
        )
        return build_host_experiment_state_summary(
            stage_snapshot=canonical_stage_snapshot,
            artifact_validation_summary={"details": details},
            artifact_probe_summary=summarize_artifact_probe(
                artifact_probe,
                include_parsed=True,
                error_limit=None,
            ),
            supervision_state=(
                supervision_state if isinstance(supervision_state, dict) else {}
            ),
            supervision_decision=(
                supervision_decision if isinstance(supervision_decision, dict) else {}
            ),
            data_source=data_source if any(data_source.values()) else {},
            dataset_selection=(
                dataset_selection if isinstance(dataset_selection, dict) else {}
            ),
            artifacts=artifacts,
            execution_status=runtime_status,
            runtime_status=runtime_status,
            artifact_status=artifact_status,
            metric_status=metric_status,
        )

    @staticmethod
    def build_compact_supervision_state_view(
        supervision_state: dict[str, Any] | None,
    ) -> dict[str, Any]:
        return build_compact_supervision_state_view_payload(supervision_state)

    @staticmethod
    def can_dispatch_supervision_instruction(
        supervision_gate: dict[str, Any],
    ) -> bool:
        if not isinstance(supervision_gate, dict):
            return False
        return bool(supervision_gate.get("can_dispatch", False))

    @staticmethod
    def gate_indicates_runtime_blocked(
        supervision_gate: dict[str, Any],
    ) -> bool:
        if not isinstance(supervision_gate, dict):
            return False
        if bool(supervision_gate.get("runtime_blocked", False)):
            return True
        status_label = str(
            supervision_gate.get("status_label", "") or ""
        ).strip().lower()
        reason = str(supervision_gate.get("reason", "") or "").strip().lower()
        return (
            status_label == "unknown"
            or reason == "runtime_status_unknown_blocked"
        ) and not bool(supervision_gate.get("waiting_for_task_visible", False))

    @staticmethod
    def supervision_gate_indicates_active_run(
        supervision_gate: dict[str, Any],
    ) -> bool:
        if not isinstance(supervision_gate, dict):
            return False

        if SupervisionEngine.gate_indicates_runtime_blocked(supervision_gate):
            return False

        status_label = str(
            supervision_gate.get("status_label", "") or ""
        ).strip().lower()
        execution_status = str(
            supervision_gate.get("execution_status", "") or ""
        ).strip().lower()
        latest_action_kind = str(
            supervision_gate.get("latest_action_kind", "") or ""
        ).strip().lower()
        if status_label == "running_task":
            return True
        if execution_status in {"running", "queued"}:
            return True
        return latest_action_kind in {"tasktrackeraction", "cmdrunaction"}

    @staticmethod
    def dispatch_request(
        *,
        run_id: str,
        supervision_state: dict[str, Any],
        supervision_gate: dict[str, Any],
        round_idx: int,
        request: dict[str, Any] | None,
        stage_state: dict[str, Any],
        artifact_probe: dict[str, Any],
        dataset_policy: str,
        paper_entry_policy: str,
        latest_message: str,
        latest_errors: list[str],
        experiment_state_summary: dict[str, Any] | None = None,
        can_dispatch_instruction: Callable[[dict[str, Any]], bool],
        transition_phase: TransitionPhaseCallback,
        resolve_decision: ResolveDecisionCallback | None = None,
        try_control_run: TryControlRunCallback,
        record_decision: RecordDecisionCallback,
        apply_decision: ApplyDecisionCallback,
        supervision_engine: Any | None = None,
        state_controller: Any | None = None,
        fallback_decision_builder: FallbackDecisionBuilder | None = None,
    ) -> dict[str, Any]:
        if resolve_decision is None:
            resolve_decision = lambda **kwargs: SupervisionEngine.resolve_decision(
                supervision_engine=supervision_engine,
                state_controller=state_controller,
                fallback_decision_builder=fallback_decision_builder,
                experiment_state_summary=experiment_state_summary,
                **kwargs,
            )
        resolved_stage_state = SupervisionEngine.resolve_stage_snapshot(
            supervision_state,
            fallback_stage_state=stage_state,
        )
        normalized_experiment_state_summary = (
            experiment_state_summary
            if isinstance(experiment_state_summary, dict)
            else {}
        )
        state_evidence = build_state_evidence(
            stage_state=resolved_stage_state,
            artifact_probe=artifact_probe if isinstance(artifact_probe, dict) else {},
            latest_errors=latest_errors if isinstance(latest_errors, list) else [],
            experiment_state_summary=normalized_experiment_state_summary,
        )
        return SupervisionEngine.dispatch_request_from_context(
            context=SupervisionDispatchContext(
                run_id=run_id,
                supervision_state=supervision_state,
                supervision_gate=supervision_gate,
                round_idx=round_idx,
                request=request,
                decision_context=SupervisionDecisionContext(
                    intent=str(request.get("intent", "") or "").strip()
                    if isinstance(request, dict)
                    else "",
                    stage_state=resolved_stage_state,
                    artifact_probe=artifact_probe,
                    dataset_policy=dataset_policy,
                    paper_entry_policy=paper_entry_policy,
                    latest_message=latest_message,
                    latest_errors=latest_errors,
                    fallback_text=str(request.get("fallback_text", "") or "").strip()
                    if isinstance(request, dict)
                    else "",
                    experiment_state_summary=normalized_experiment_state_summary,
                    state_evidence=state_evidence,
                ),
                stage_state=resolved_stage_state,
            ),
            can_dispatch_instruction=can_dispatch_instruction,
            transition_phase=transition_phase,
            resolve_decision=resolve_decision,
            try_control_run=try_control_run,
            record_decision=record_decision,
            apply_decision=apply_decision,
        )

    @staticmethod
    def dispatch_request_from_context(
        *,
        context: SupervisionDispatchContext,
        can_dispatch_instruction: Callable[[dict[str, Any]], bool],
        transition_phase: TransitionPhaseCallback,
        resolve_decision: ResolveDecisionCallback,
        try_control_run: TryControlRunCallback,
        record_decision: RecordDecisionCallback,
        apply_decision: ApplyDecisionCallback,
    ) -> dict[str, Any]:
        request = context.request
        stage_state = SupervisionEngine.resolve_stage_snapshot(
            context.supervision_state,
            fallback_stage_state=context.stage_state,
        )
        if not isinstance(request, dict) or not request:
            return {
                "handled": False,
                "deferred": False,
                "dispatched": False,
                "decision": {},
                "stage_state": stage_state,
            }

        gate_closed = not can_dispatch_instruction(context.supervision_gate)
        request_stage_name = str(
            stage_state.get("current_stage", "stage1_basic_validation")
            or "stage1_basic_validation"
        ).strip()
        if gate_closed:
            gate_runtime_blocked = SupervisionEngine.gate_indicates_runtime_blocked(
                context.supervision_gate
            )
            deferred_phase = (
                "execution_repair" if gate_runtime_blocked else "execution"
            )
            deferred_reason = (
                str(context.supervision_gate.get("reason", "") or "").strip()
                if gate_runtime_blocked
                else str(request.get("deferred_reason", "") or "").strip()
            )
            transition_phase(
                context.supervision_state,
                phase=deferred_phase,
                round_idx=context.round_idx,
                reason=deferred_reason,
                stage_name=request_stage_name,
            )
            return {
                "handled": True,
                "deferred": True,
                "dispatched": False,
                "decision": {},
                "stage_state": stage_state,
            }

        state_evidence = (
            context.decision_context.state_evidence
            if isinstance(context.decision_context.state_evidence, dict)
            and context.decision_context.state_evidence
            else build_state_evidence(
                stage_state=context.decision_context.stage_state,
                artifact_probe=context.decision_context.artifact_probe,
                latest_errors=context.decision_context.latest_errors,
                experiment_state_summary=context.decision_context.experiment_state_summary,
            )
        )
        request_intent = str(request.get("intent", "") or "").strip()
        if request_intent in {"stage_transition", "transition_approval"}:
            decision = _build_deterministic_transition_decision(
                request=request,
                stage_state=stage_state,
                state_evidence=state_evidence,
            )
        else:
            decision = resolve_decision(
                intent=context.decision_context.intent,
                stage_state=context.decision_context.stage_state,
                artifact_probe=context.decision_context.artifact_probe,
                dataset_policy=context.decision_context.dataset_policy,
                paper_entry_policy=context.decision_context.paper_entry_policy,
                latest_message=context.decision_context.latest_message,
                latest_errors=context.decision_context.latest_errors,
                fallback_text=context.decision_context.fallback_text,
            )
        effective_decision = dict(decision) if isinstance(decision, dict) else {}
        request_phase = SupervisionEngine.resolve_request_phase(request)
        request_work_intent = SupervisionEngine.resolve_request_work_intent(request)
        request_guard_flow = SupervisionEngine.resolve_request_guard_flow(request)
        request_dispatch_key = SupervisionEngine.resolve_request_dispatch_key(request)
        request_tracking_phase = request_phase or "execution"
        source_label = SupervisionEngine.resolve_instruction_source_label(request)
        effective_decision["instruction"] = SupervisionEngine.compact_follow_up_instruction(
            str(
                effective_decision.get(
                    "instruction",
                    request.get("fallback_text", ""),
                )
                or ""
            ),
            state_evidence=state_evidence,
        )
        effective_decision["instruction"] = SupervisionEngine.prefix_instruction_source(
            str(effective_decision.get("instruction", "") or ""),
            source_label,
        )
        if SupervisionEngine.should_suppress_duplicate_instruction_dispatch(
            context.supervision_state,
            stage_name=request_stage_name,
            phase=request_dispatch_key,
            phase_reason=str(request.get("phase_reason", "") or "").strip(),
            instruction_text=str(effective_decision.get("instruction", "") or ""),
            current_round=context.round_idx,
        ):
            return {
                "handled": True,
                "deferred": False,
                "dispatched": False,
                "decision": effective_decision,
                "stage_state": stage_state,
            }
        if not try_control_run(
            {
                "type": "append_instruction",
                "text": effective_decision.get(
                    "instruction",
                    str(request.get("fallback_text", "") or ""),
                ),
                "source_label": source_label,
                "phase": request_tracking_phase,
                "work_intent": request_work_intent,
                "guard_flow": request_guard_flow,
            }
        ):
            return {
                "handled": True,
                "deferred": False,
                "dispatched": False,
                "decision": effective_decision,
                "stage_state": stage_state,
            }

        record_decision(
            context.supervision_state,
            round_idx=context.round_idx,
            intent=str(request.get("intent", "") or "").strip(),
            decision=effective_decision,
        )
        next_stage_state = apply_decision(stage_state, effective_decision)
        SupervisionEngine.record_instruction_dispatch(
            context.supervision_state,
            stage_name=request_stage_name,
            phase=request_dispatch_key,
            phase_reason=str(request.get("phase_reason", "") or "").strip(),
            instruction_text=str(effective_decision.get("instruction", "") or ""),
            source_label=source_label,
            round_idx=context.round_idx,
        )
        transition_phase(
            context.supervision_state,
            phase=request_tracking_phase,
            round_idx=context.round_idx,
            reason=str(request.get("phase_reason", "") or "").strip(),
            stage_name=request_stage_name,
        )
        transition_commit_guard_required = bool(
            request_tracking_phase == "stage_transition"
            and effective_decision.get("allow_stage_exit", False)
        )
        if transition_commit_guard_required and not SupervisionEngine.stage_phase_recorded(
            context.supervision_state,
            stage_name=request_stage_name,
            phase_name="stage_transition",
        ):
            committed_stage_state = SupervisionEngine.resolve_stage_snapshot(
                context.supervision_state,
                fallback_stage_state=stage_state,
            )
        else:
            committed_stage_state = SupervisionEngine.store_stage_context(
                context.supervision_state,
                stage_state=next_stage_state,
            )
        return {
            "handled": True,
            "deferred": False,
            "dispatched": True,
            "decision": effective_decision,
            "stage_state": committed_stage_state,
        }

    @staticmethod
    def resolve_instruction_source_label(request: dict[str, Any] | None) -> str:
        request = request if isinstance(request, dict) else {}
        explicit_label = SupervisionEngine._normalize_visible_source_label(
            request.get("source_label", "")
        )
        if explicit_label:
            return explicit_label

        phase = SupervisionEngine.resolve_request_phase(request)
        phase_to_label = {
            "implementation_review": "implementation_review",
            "stage_transition": "stage_transition",
        }
        if phase:
            return SupervisionEngine._normalize_visible_source_label(
                phase_to_label.get(phase, phase)
            )
        return _VISIBLE_SUPERVISOR_SOURCE_LABEL

    @staticmethod
    def _normalize_visible_source_label(label: Any) -> str:
        normalized_label = str(label or "").strip()
        if not normalized_label:
            return ""
        if normalized_label in _VISIBLE_PHASE_SOURCE_LABELS:
            return normalized_label
        return _VISIBLE_SUPERVISOR_SOURCE_LABEL

    @staticmethod
    def resolve_request_phase(request: dict[str, Any] | None) -> str:
        request = request if isinstance(request, dict) else {}
        normalized_phase = normalize_stage_exit_phase_name(
            str(request.get("phase", "") or "").strip()
        )
        if normalized_phase in {
            "implementation_review",
            "stage_transition",
        }:
            return normalized_phase
        return ""

    @staticmethod
    def resolve_request_work_intent(request: dict[str, Any] | None) -> str:
        request = request if isinstance(request, dict) else {}
        return str(request.get("work_intent", "") or "").strip().lower()

    @staticmethod
    def resolve_request_guard_flow(request: dict[str, Any] | None) -> str:
        request = request if isinstance(request, dict) else {}
        return str(request.get("guard_flow", "") or "").strip().lower()

    @staticmethod
    def resolve_request_dispatch_key(request: dict[str, Any] | None) -> str:
        phase = SupervisionEngine.resolve_request_phase(request)
        if phase:
            return phase
        work_intent = SupervisionEngine.resolve_request_work_intent(request)
        if work_intent:
            return f"work_intent:{work_intent}"
        guard_flow = SupervisionEngine.resolve_request_guard_flow(request)
        if guard_flow:
            return f"guard:{guard_flow}"
        return "execution"

    @staticmethod
    def prefix_instruction_source(text: str, source_label: str) -> str:
        normalized_text = str(text or "").strip()
        if not normalized_text:
            return ""

        normalized_label = str(source_label or "").strip()
        if not normalized_label:
            return normalized_text

        prefix = f"[{normalized_label}] "
        if normalized_text.lower().startswith(prefix.lower()):
            return normalized_text
        return f"{prefix}{normalized_text}"

    @staticmethod
    def compact_follow_up_instruction(
        instruction_text: str,
        *,
        state_evidence: dict[str, Any] | None = None,
    ) -> str:
        normalized_text = str(instruction_text or "").strip()
        if not normalized_text:
            return ""

        lines: list[str] = []
        seen_lines: set[str] = set()
        saw_finish_guard = False
        saw_root_pin = False
        saw_root_alignment = False
        saw_autonomy = False
        saw_next_stage_prep = False

        for raw_line in normalized_text.splitlines():
            line = str(raw_line or "").strip()
            if not line:
                continue
            if line == "State-aware priority snapshot:" or line == "Follow-up snapshot:":
                continue
            if line.startswith(
                (
                    "- current_stage=",
                    "- candidate_next_stage=",
                    "- artifact_gaps=",
                    "- stage_evidence_gaps=",
                    "- stage_consistency=",
                    "- follow_up_specialization=",
                    "- implementation_review=",
                    "- stage_phase_sequence=",
                    "- stage_runtime_config=",
                    "- stage_exit_gates=",
                    "- risk_flags=",
                    "- stage=",
                    "- follow_up=",
                    "- review=",
                    "- phase_sequence=",
                )
            ):
                continue

            lowered = line.lower()
            compact_line = line
            if "do not call the finish tool" in lowered and (
                "declare the stage complete" in lowered
                or "completed-run packaging" in lowered
            ):
                if saw_finish_guard:
                    continue
                compact_line = _COMPACT_FINISH_GUARD_LINE
                saw_finish_guard = True
            elif _FOLLOW_UP_ROOT_PIN_PATTERN.match(line):
                if saw_root_pin:
                    continue
                compact_line = _COMPACT_ROOT_PIN_LINE
                saw_root_pin = True
            elif _FOLLOW_UP_ROOT_ALIGNMENT_PATTERN.match(lowered):
                if saw_root_alignment:
                    continue
                compact_line = _COMPACT_ROOT_ALIGNMENT_LINE
                saw_root_alignment = True
            elif any(marker in lowered for marker in _FOLLOW_UP_AUTONOMY_MARKERS):
                if saw_autonomy:
                    continue
                compact_line = _COMPACT_AUTONOMY_LINE
                saw_autonomy = True
            elif any(lowered.startswith(marker) for marker in _FOLLOW_UP_NEXT_STAGE_PREP_MARKERS):
                if saw_next_stage_prep:
                    continue
                compact_line = _COMPACT_NEXT_STAGE_PREP_LINE
                saw_next_stage_prep = True

            normalized_compact_line = " ".join(compact_line.split()).lower()
            if normalized_compact_line in seen_lines:
                continue
            seen_lines.add(normalized_compact_line)
            lines.append(compact_line)

        compact_text = "\n".join(lines)
        return append_state_aware_follow_up_summary(
            compact_text,
            state_evidence=(
                state_evidence if isinstance(state_evidence, dict) else {}
            ),
        )

    @staticmethod
    def should_suppress_duplicate_instruction_dispatch(
        supervision_state: dict[str, Any] | None,
        *,
        stage_name: str,
        phase: str,
        phase_reason: str,
        instruction_text: str,
        current_round: int | None = None,
    ) -> bool:
        if not isinstance(supervision_state, dict):
            return False
        signature = SupervisionEngine._build_instruction_dispatch_signature(
            stage_name=stage_name,
            phase=phase,
            phase_reason=phase_reason,
            instruction_text=instruction_text,
        )
        recorded = SupervisionEngine._get_recorded_instruction_dispatch(
            supervision_state,
            stage_name=stage_name,
            phase=phase,
        )
        if not signature or signature != str(recorded.get("signature", "") or ""):
            return False
        if SupervisionEngine._should_allow_duplicate_instruction_redispatch(
            supervision_state,
            phase=phase,
            recorded=recorded,
            current_round=current_round,
        ):
            return False
        return True

    @staticmethod
    def _should_allow_duplicate_instruction_redispatch(
        supervision_state: dict[str, Any] | None,
        *,
        phase: str,
        recorded: dict[str, Any] | None,
        current_round: int | None = None,
    ) -> bool:
        if not isinstance(supervision_state, dict):
            return False
        if not isinstance(recorded, dict):
            return False
        normalized_phase = str(phase or "").strip()
        if not normalized_phase.startswith("work_intent:"):
            return False

        effective_current_round = int(
            current_round
            if current_round is not None
            else supervision_state.get("current_round", 0) or 0
        )
        recorded_round = int(recorded.get("round", 0) or 0)
        idle_rounds = int(supervision_state.get("idle_rounds", 0) or 0)
        if effective_current_round <= recorded_round:
            return False
        if idle_rounds < _DUPLICATE_INSTRUCTION_REDISPATCH_IDLE_MIN_ROUNDS:
            return False
        return (
            effective_current_round - recorded_round
            >= _DUPLICATE_INSTRUCTION_REDISPATCH_ROUND_GAP
        )

    @staticmethod
    def record_instruction_dispatch(
        supervision_state: dict[str, Any] | None,
        *,
        stage_name: str,
        phase: str,
        phase_reason: str,
        instruction_text: str,
        source_label: str,
        round_idx: int,
    ) -> None:
        if not isinstance(supervision_state, dict):
            return
        dispatch_root = supervision_state.setdefault("instruction_dispatch", {})
        if not isinstance(dispatch_root, dict):
            dispatch_root = {}
            supervision_state["instruction_dispatch"] = dispatch_root
        stage_dispatch_root = dispatch_root.setdefault(stage_name, {})
        if not isinstance(stage_dispatch_root, dict):
            stage_dispatch_root = {}
            dispatch_root[stage_name] = stage_dispatch_root
        stage_dispatch_root[phase] = {
            "signature": SupervisionEngine._build_instruction_dispatch_signature(
                stage_name=stage_name,
                phase=phase,
                phase_reason=phase_reason,
                instruction_text=instruction_text,
            ),
            "phase_reason": str(phase_reason or "").strip(),
            "source_label": str(source_label or "").strip(),
            "round": int(round_idx or 0),
        }

    @staticmethod
    def _get_recorded_instruction_dispatch(
        supervision_state: dict[str, Any],
        *,
        stage_name: str,
        phase: str,
    ) -> dict[str, Any]:
        dispatch_root = (
            supervision_state.get("instruction_dispatch", {})
            if isinstance(supervision_state.get("instruction_dispatch", {}), dict)
            else {}
        )
        stage_dispatch_root = (
            dispatch_root.get(stage_name, {})
            if isinstance(dispatch_root.get(stage_name, {}), dict)
            else {}
        )
        recorded = (
            stage_dispatch_root.get(phase, {})
            if isinstance(stage_dispatch_root.get(phase, {}), dict)
            else {}
        )
        return recorded

    @staticmethod
    def _build_instruction_dispatch_signature(
        *,
        stage_name: str,
        phase: str,
        phase_reason: str,
        instruction_text: str,
    ) -> str:
        normalized_text = " ".join(str(instruction_text or "").split())
        if not normalized_text:
            return ""
        signature_payload = json.dumps(
            {
                "stage": str(stage_name or "").strip(),
                "phase": str(phase or "").strip(),
                "phase_reason": str(phase_reason or "").strip(),
                "instruction": normalized_text,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
        return hashlib.sha256(signature_payload.encode("utf-8")).hexdigest()

    @staticmethod
    def record_decision(
        state: dict[str, Any],
        *,
        round_idx: int,
        intent: str,
        decision: dict[str, Any],
    ) -> None:
        if not isinstance(state, dict) or not isinstance(decision, dict):
            return
        normalized_decision = normalize_supervision_decision(decision)
        entry = {
            "round": round_idx,
            "intent": intent,
            "schema_version": str(
                normalized_decision.get("schema_version", "") or ""
            ).strip(),
            "decision_type": str(
                normalized_decision.get("decision_type", "") or ""
            ).strip(),
            "current_stage": str(
                normalized_decision.get("current_stage", "") or ""
            ).strip(),
            "next_stage": str(
                normalized_decision.get("next_stage", "") or ""
            ).strip(),
            "next_action": str(
                normalized_decision.get("next_action", "") or ""
            ).strip(),
            "immediate_priority": str(
                normalized_decision.get("immediate_priority", "") or ""
            ).strip(),
            "requires_artifact_regeneration": bool(
                normalized_decision.get("requires_artifact_regeneration", False)
            ),
            "requires_dataset_switch": bool(
                normalized_decision.get("requires_dataset_switch", False)
            ),
            "allow_stage_exit": bool(
                normalized_decision.get("allow_stage_exit", False)
            ),
            "allow_paper_entry": bool(
                normalized_decision.get("allow_paper_entry", False)
            ),
            "missing_artifacts": [
                str(item)
                for item in normalized_decision.get("missing_artifacts", [])
                if str(item).strip()
            ]
            if isinstance(normalized_decision.get("missing_artifacts"), list)
            else [],
            "source": str(
                normalized_decision.get("source", "unknown") or "unknown"
            ).strip(),
            "instruction_excerpt": str(
                normalized_decision.get("instruction", "") or ""
            ).strip()[:500],
        }
        state["last_decision"] = entry
        history = state.setdefault("decision_history", [])
        history.append(entry)

    @staticmethod
    def apply_decision_to_stage_state(
        stage_state: dict[str, Any],
        decision: dict[str, Any],
        *,
        next_stage_name_resolver: NextStageNameResolver | None = None,
        stage_policy: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        kwargs: dict[str, Any] = {}
        if callable(next_stage_name_resolver):
            kwargs["next_stage_name_resolver"] = next_stage_name_resolver
        if stage_policy is not None:
            kwargs["stage_policy"] = stage_policy
        return ExperimentStateMachine.apply_supervision_decision(
            stage_state,
            decision,
            **kwargs,
        )

    @staticmethod
    def derive_post_dispatch_updates(
        *,
        request: dict[str, Any],
        dispatch_result: dict[str, Any],
        finalize_requested: bool,
    ) -> dict[str, Any]:
        return derive_post_dispatch_updates_via_planner(
            request=request,
            dispatch_result=dispatch_result,
            finalize_requested=finalize_requested,
        )

    @staticmethod
    def apply_post_dispatch_updates(
        *,
        supervision_state: dict[str, Any],
        post_dispatch_updates: dict[str, Any],
        finalize_requested: bool,
    ) -> dict[str, Any]:
        return apply_post_dispatch_updates_via_planner(
            supervision_state=supervision_state,
            post_dispatch_updates=post_dispatch_updates,
            finalize_requested=finalize_requested,
        )

    @staticmethod
    def resolve_stage_snapshot(
        supervision_state: dict[str, Any] | None,
        *,
        fallback_stage_state: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if isinstance(fallback_stage_state, dict) and fallback_stage_state:
            return normalize_stage_state(
                fallback_stage_state,
                fallback=fallback_stage_state,
            )
        state = supervision_state if isinstance(supervision_state, dict) else {}
        stage_snapshot = (
            state.get("stage_snapshot", {})
            if isinstance(state.get("stage_snapshot", {}), dict)
            else {}
        )
        if stage_snapshot:
            return normalize_stage_state(stage_snapshot, fallback=stage_snapshot)
        stage_state = (
            state.get("stage_state", {})
            if isinstance(state.get("stage_state", {}), dict)
            else {}
        )
        if stage_state:
            return normalize_stage_state(stage_state, fallback=stage_state)
        return {}

    @staticmethod
    def resolve_stage_policy(
        supervision_state: dict[str, Any] | None,
        *,
        fallback_stage_policy: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        if isinstance(fallback_stage_policy, dict):
            try:
                return normalize_stage_policy_payload(fallback_stage_policy)
            except Exception:
                return dict(fallback_stage_policy)
        state = supervision_state if isinstance(supervision_state, dict) else {}
        stage_policy = (
            state.get("stage_policy", {})
            if isinstance(state.get("stage_policy", {}), dict)
            else {}
        )
        if not stage_policy:
            return None
        try:
            return normalize_stage_policy_payload(stage_policy)
        except Exception:
            return dict(stage_policy)

    @staticmethod
    def resolve_effective_stage_policy(
        supervision_state: dict[str, Any] | None,
        *,
        fallback_stage_policy: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        resolved_stage_policy = SupervisionEngine.resolve_stage_policy(
            supervision_state,
            fallback_stage_policy=fallback_stage_policy,
        )
        if isinstance(resolved_stage_policy, dict) and resolved_stage_policy:
            return resolved_stage_policy
        return build_default_stage_policy()

    @staticmethod
    def resolve_stage_context(
        supervision_state: dict[str, Any] | None,
        *,
        fallback_stage_state: dict[str, Any] | None = None,
        fallback_stage_policy: dict[str, Any] | None = None,
        fallback_requested_stage: str = "stage1_basic_validation",
    ) -> dict[str, Any]:
        state = supervision_state if isinstance(supervision_state, dict) else {}
        resolved_stage_policy = SupervisionEngine.resolve_effective_stage_policy(
            state,
            fallback_stage_policy=fallback_stage_policy,
        )
        requested_stage = str(
            state.get("requested_stage", "") or fallback_requested_stage or ""
        ).strip()
        if not requested_stage and isinstance(fallback_stage_state, dict):
            requested_stage = str(
                fallback_stage_state.get("requested_stage", "")
                or fallback_stage_state.get("current_stage", "")
                or ""
            ).strip()
        if not requested_stage:
            requested_stage = "stage1_basic_validation"

        resolved_stage_snapshot = SupervisionEngine.resolve_stage_snapshot(
            state,
            fallback_stage_state=fallback_stage_state,
        )
        if not resolved_stage_snapshot:
            resolved_stage_snapshot = ExperimentStateMachine.init_stage_state(
                requested_stage=requested_stage,
                stage_policy=resolved_stage_policy,
            )

        current_stage = str(
            resolved_stage_snapshot.get("current_stage", requested_stage)
            or requested_stage
        ).strip() or requested_stage
        requested_stage = str(
            resolved_stage_snapshot.get("requested_stage", requested_stage)
            or requested_stage
        ).strip() or requested_stage
        return {
            "stage_snapshot": resolved_stage_snapshot,
            "stage_policy": resolved_stage_policy,
            "current_stage": current_stage,
            "requested_stage": requested_stage,
        }

    @staticmethod
    def assess_stage_snapshot(
        *,
        supervision_state: dict[str, Any] | None,
        artifact_probe: dict[str, Any],
        latest_message: str,
        latest_errors: list[str],
        dataset_selection: dict[str, Any],
        domain: str,
        fallback_stage_state: dict[str, Any] | None = None,
        fallback_stage_policy: dict[str, Any] | None = None,
        fallback_requested_stage: str = "stage1_basic_validation",
    ) -> dict[str, Any]:
        resolved_stage_context = SupervisionEngine.resolve_stage_context(
            supervision_state,
            fallback_stage_state=fallback_stage_state,
            fallback_stage_policy=fallback_stage_policy,
            fallback_requested_stage=fallback_requested_stage,
        )
        return ExperimentStateMachine.assess_stage_state(
            artifact_probe=artifact_probe,
            latest_message=latest_message,
            all_errors=latest_errors,
            dataset_selection=dataset_selection,
            domain=domain,
            requested_stage=resolved_stage_context["requested_stage"],
            previous_stage_state=resolved_stage_context["stage_snapshot"],
            stage_policy=resolved_stage_context["stage_policy"],
        )

    @staticmethod
    def store_stage_context(
        state: dict[str, Any],
        *,
        stage_state: dict[str, Any],
        stage_policy: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        normalized_stage_snapshot = normalize_stage_state(
            stage_state,
            fallback=stage_state,
        )
        if not isinstance(state, dict):
            return normalized_stage_snapshot
        previous_stage_snapshot = (
            state.get("stage_snapshot", {})
            if isinstance(state.get("stage_snapshot", {}), dict)
            else {}
        )
        previous_stage = str(
            previous_stage_snapshot.get("current_stage", "") or ""
        ).strip()
        current_stage = str(
            normalized_stage_snapshot.get("current_stage", "stage1_basic_validation")
            or "stage1_basic_validation"
        ).strip()
        tracker = SupervisionEngine._ensure_stage_instance_tracker(state)
        tracked_stage = str(tracker.get("current_stage", "") or "").strip()
        resume_context = (
            state.get("resume_context", {})
            if isinstance(state.get("resume_context", {}), dict)
            else {}
        )
        fresh_sandbox_stage_reset_pending = bool(
            str(resume_context.get("sandbox_mode", "") or "").strip().lower() == "new"
            and not bool(tracker.get("fresh_sandbox_reset_applied", False))
        )
        should_reset_stage_instance = bool(
            current_stage in SUPPORTED_REVIEW_STAGES
            and (
                fresh_sandbox_stage_reset_pending
                or (tracked_stage and tracked_stage != current_stage)
                or (previous_stage and previous_stage != current_stage)
            )
        )
        if should_reset_stage_instance:
            normalized_stage_snapshot = SupervisionEngine._reset_stage_instance_tracking(
                state,
                stage_name=current_stage,
                stage_state=normalized_stage_snapshot,
            )
        else:
            if (
                current_stage in SUPPORTED_REVIEW_STAGES
                and not str(tracker.get("current_instance_id", "") or "").strip()
            ):
                stage_entry = SupervisionEngine.get_stage_phase_entry(
                    state,
                    stage_name=current_stage,
                )
                review_root = (
                    state.get("implementation_fit_review", {})
                    if isinstance(state.get("implementation_fit_review", {}), dict)
                    else {}
                )
                review_stages = (
                    review_root.get("stages", {})
                    if isinstance(review_root.get("stages", {}), dict)
                    else {}
                )
                existing_stage_review = (
                    review_stages.get(current_stage, {})
                    if isinstance(review_stages.get(current_stage, {}), dict)
                    else {}
                )
                existing_counter = int(
                    (
                        stage_entry.get("instance_counter", 0)
                        if isinstance(stage_entry, dict)
                        else 0
                    )
                    or (
                        existing_stage_review.get("instance_counter", 0)
                        if isinstance(existing_stage_review, dict)
                        else 0
                    )
                    or 1
                )
                existing_instance_id = str(
                    (
                        stage_entry.get("stage_instance_id", "")
                        if isinstance(stage_entry, dict)
                        else ""
                    )
                    or (
                        existing_stage_review.get("stage_instance_id", "")
                        if isinstance(existing_stage_review, dict)
                        else ""
                    )
                    or SupervisionEngine._build_stage_instance_id(
                        current_stage,
                        existing_counter,
                    )
                ).strip()
                stage_counters = (
                    tracker.get("stage_counters", {})
                    if isinstance(tracker.get("stage_counters", {}), dict)
                    else {}
                )
                stage_counters[current_stage] = max(
                    int(stage_counters.get(current_stage, 0) or 0),
                    existing_counter,
                )
                tracker["stage_counters"] = stage_counters
                stage_instances = (
                    tracker.get("stage_instances", {})
                    if isinstance(tracker.get("stage_instances", {}), dict)
                    else {}
                )
                stage_instances[current_stage] = {
                    "instance_id": existing_instance_id,
                    "counter": existing_counter,
                }
                tracker["stage_instances"] = stage_instances
                tracker["current_instance_id"] = existing_instance_id
            tracker["current_stage"] = current_stage
            SupervisionEngine._ensure_stage_phase_tracking(
                state,
                stage_name=current_stage,
            )
        state["stage_state"] = normalized_stage_snapshot
        state["stage_snapshot"] = normalized_stage_snapshot
        resolved_stage_policy = SupervisionEngine.resolve_stage_policy(
            state,
            fallback_stage_policy=stage_policy,
        )
        if resolved_stage_policy is not None:
            state["stage_policy"] = resolved_stage_policy
        return normalized_stage_snapshot

    @staticmethod
    def init_state(
        *,
        hypothesis: str,
        dataset_policy: str,
        gpu_mode: str,
        domain: str,
        current_stage: str,
        paper_entry_policy: str,
        stage_policy: dict[str, Any] | None = None,
        resume_context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        resolved_stage_policy = SupervisionEngine.resolve_effective_stage_policy(
            {},
            fallback_stage_policy=stage_policy,
        )
        initial_stage_state = ExperimentStateMachine.init_stage_state(
            requested_stage=current_stage,
            stage_policy=resolved_stage_policy,
        )
        initial_tracking_stage = str(
            initial_stage_state.get("current_stage", current_stage) or current_stage
        ).strip() or str(current_stage or "stage1_basic_validation").strip()
        initial_stage_instance_id = SupervisionEngine._build_stage_instance_id(
            initial_tracking_stage,
            1,
        )
        state = {
            "state_machine_version": "phase1_supervision_v1",
            "scope": "single_validation_run",
            "current_phase": "bootstrapping",
            "current_phase_stage": initial_tracking_stage,
            "requested_stage": current_stage,
            "paper_entry_policy": normalize_paper_entry_policy(paper_entry_policy),
            "phase_history": [
                {
                    "round": 0,
                    "phase": "bootstrapping",
                    "reason": "run_created",
                    "stage": initial_tracking_stage,
                    "status": "entered",
                }
            ],
            "stage_phase_fsm": {
                "sequence": list(_STAGE_EXIT_PHASE_SEQUENCE),
                "current_stage": initial_tracking_stage,
                "stages": {
                    initial_tracking_stage: _build_stage_phase_entry(
                        initial_tracking_stage
                    )
                },
            },
            "stage_instance_tracker": {
                "current_stage": initial_tracking_stage,
                "current_instance_id": initial_stage_instance_id,
                "stage_counters": {initial_tracking_stage: 1},
                "stage_instances": {
                    initial_tracking_stage: {
                        "instance_id": initial_stage_instance_id,
                        "counter": 1,
                    }
                },
                "fresh_sandbox_reset_applied": bool(
                    str(
                        (
                            dict(resume_context)
                            if isinstance(resume_context, dict)
                            else {}
                        ).get("sandbox_mode", "")
                        or ""
                    ).strip().lower()
                    == "new"
                ),
            },
            "current_round": 0,
            "sent_actions": 0,
            "finalize_requested": False,
            "converged": False,
            "dataset_policy": dataset_policy,
            "gpu_mode": gpu_mode,
            "domain": str(domain or "unknown"),
            "resume_context": (
                dict(resume_context) if isinstance(resume_context, dict) else {}
            ),
            "observed_error_signal": False,
            "observed_repair_signal": False,
            "pending_errors": [],
            "idle_rounds": 0,
            "latest_message_excerpt": "",
            "latest_errors": [],
            "hypothesis_excerpt": (hypothesis or "")[:200],
            "stage_state": initial_stage_state,
            "stage_snapshot": initial_stage_state,
            "supervision_gate": {},
            "last_decision": {},
            "decision_history": [],
            "progress_tracker": SupervisionEngine.init_progress_tracker(),
        }
        state["stage_phase_fsm"]["stages"][initial_tracking_stage][
            "stage_instance_id"
        ] = initial_stage_instance_id
        state["stage_phase_fsm"]["stages"][initial_tracking_stage]["instance_counter"] = 1
        state["stage_policy"] = resolved_stage_policy
        return state

    @staticmethod
    def should_finalize_completed_run(stage_state: dict[str, Any]) -> bool:
        return ExperimentStateMachine.should_finalize_completed_run(stage_state)

    @staticmethod
    def init_progress_tracker() -> dict[str, Any]:
        return {
            "last_progress_round": 0,
            "last_message_excerpt": "",
            "last_artifact_marker": "",
            "last_execution_status": "",
            "last_latest_action_kind": "",
            "last_pending_error_count": 0,
            "last_progress_reasons": [],
            "active_run": False,
            "active_run_no_progress_rounds": 0,
            "stuck_detected": False,
            "stuck_reason": "",
        }

    @staticmethod
    def transition_phase(
        state: dict[str, Any],
        *,
        phase: str,
        round_idx: int,
        reason: str,
        stage_name: str | None = None,
    ) -> None:
        if not isinstance(state, dict):
            return
        normalized_phase = normalize_stage_exit_phase_name(phase)
        if not normalized_phase:
            return
        tracking_stage = SupervisionEngine._resolve_phase_tracking_stage(
            state,
            stage_name=stage_name,
        )
        if (
            state.get("current_phase") == normalized_phase
            and str(state.get("current_phase_stage", "") or "").strip() == tracking_stage
        ):
            if str(reason or "").strip():
                state["phase_reason"] = str(reason or "").strip()
            return
        phase_status = "entered"
        if (
            tracking_stage in SUPPORTED_REVIEW_STAGES
            and normalized_phase in _STAGE_EXIT_PHASE_INDEX
        ):
            phase_status = SupervisionEngine._advance_stage_phase_fsm(
                state,
                stage_name=tracking_stage,
                phase=normalized_phase,
                round_idx=round_idx,
                reason=reason,
            )
            if phase_status == "blocked":
                history = state.setdefault("phase_history", [])
                history.append(
                    {
                        "round": round_idx,
                        "phase": normalized_phase,
                        "reason": reason,
                        "stage": tracking_stage,
                        "status": "blocked",
                    }
                )
                return
        state["current_phase"] = normalized_phase
        state["current_phase_stage"] = tracking_stage
        state["phase_reason"] = str(reason or "").strip()
        history = state.setdefault("phase_history", [])
        history.append(
            {
                "round": round_idx,
                "phase": normalized_phase,
                "reason": reason,
                "stage": tracking_stage,
                "status": phase_status,
            }
        )

    @staticmethod
    def _resolve_phase_tracking_stage(
        state: dict[str, Any],
        *,
        stage_name: str | None = None,
    ) -> str:
        explicit_stage = str(stage_name or "").strip()
        if explicit_stage:
            return explicit_stage
        stage_snapshot = (
            state.get("stage_snapshot", {})
            if isinstance(state.get("stage_snapshot", {}), dict)
            else {}
        )
        snapshot_stage = str(
            stage_snapshot.get("current_stage", "") or state.get("requested_stage", "")
        ).strip()
        if snapshot_stage:
            return snapshot_stage
        return "stage1_basic_validation"

    @staticmethod
    def _ensure_stage_phase_tracking(
        state: dict[str, Any],
        *,
        stage_name: str,
        update_current_stage: bool = True,
    ) -> dict[str, Any]:
        if not isinstance(state, dict):
            return {}
        normalized_stage = str(stage_name or "").strip() or "stage1_basic_validation"
        fsm = state.setdefault("stage_phase_fsm", {})
        if not isinstance(fsm, dict):
            fsm = {}
            state["stage_phase_fsm"] = fsm
        fsm["sequence"] = list(_STAGE_EXIT_PHASE_SEQUENCE)
        stages = fsm.setdefault("stages", {})
        if not isinstance(stages, dict):
            stages = {}
            fsm["stages"] = stages
        if normalized_stage not in stages or not isinstance(stages.get(normalized_stage), dict):
            stages[normalized_stage] = _build_stage_phase_entry(normalized_stage)
        stage_entry = stages[normalized_stage]
        stage_entry["required_sequence"] = list(_STAGE_EXIT_PHASE_SEQUENCE)
        recorded_sequence = (
            stage_entry.get("recorded_sequence", [])
            if isinstance(stage_entry.get("recorded_sequence", []), list)
            else []
        )
        stage_entry["recorded_sequence"] = [
            phase_name
            for phase_name in (
                str(item).strip() for item in recorded_sequence if str(item).strip()
            )
            if phase_name in set(_STAGE_EXIT_PHASE_SEQUENCE)
        ]
        stage_entry.setdefault("stage_instance_id", "")
        stage_entry.setdefault("instance_counter", 0)
        tracker = (
            state.get("stage_instance_tracker", {})
            if isinstance(state.get("stage_instance_tracker", {}), dict)
            else {}
        )
        stage_instances = (
            tracker.get("stage_instances", {})
            if isinstance(tracker.get("stage_instances", {}), dict)
            else {}
        )
        stage_instance = (
            stage_instances.get(normalized_stage, {})
            if isinstance(stage_instances.get(normalized_stage, {}), dict)
            else {}
        )
        if stage_instance:
            stage_entry["stage_instance_id"] = str(
                stage_instance.get("instance_id", "") or stage_entry.get("stage_instance_id", "")
            ).strip()
            stage_entry["instance_counter"] = int(
                stage_instance.get("counter", stage_entry.get("instance_counter", 0)) or 0
            )
        if update_current_stage:
            fsm["current_stage"] = normalized_stage
        return stage_entry

    @staticmethod
    def _advance_stage_phase_fsm(
        state: dict[str, Any],
        *,
        stage_name: str,
        phase: str,
        round_idx: int,
        reason: str,
    ) -> str:
        normalized_phase = normalize_stage_exit_phase_name(phase)
        if not normalized_phase:
            return "blocked"
        stage_entry = SupervisionEngine._ensure_stage_phase_tracking(
            state,
            stage_name=stage_name,
            update_current_stage=False,
        )
        if not isinstance(stage_entry, dict):
            return "blocked"
        recorded_sequence = (
            stage_entry.get("recorded_sequence", [])
            if isinstance(stage_entry.get("recorded_sequence", []), list)
            else []
        )
        required_sequence = (
            stage_entry.get("required_sequence", [])
            if isinstance(stage_entry.get("required_sequence", []), list)
            else list(_STAGE_EXIT_PHASE_SEQUENCE)
        )
        required_sequence = [
            phase_name
            for phase_name in (
                str(item).strip() for item in required_sequence if str(item).strip()
            )
            if phase_name in set(_STAGE_EXIT_PHASE_SEQUENCE)
        ] or list(_STAGE_EXIT_PHASE_SEQUENCE)
        phase_history = (
            stage_entry.get("history", [])
            if isinstance(stage_entry.get("history", []), list)
            else []
        )
        invalid_transitions = (
            stage_entry.get("invalid_transitions", [])
            if isinstance(stage_entry.get("invalid_transitions", []), list)
            else []
        )
        status = "entered"
        if normalized_phase in recorded_sequence:
            status = "repeat"
        else:
            expected_index = len(recorded_sequence)
            expected_phase = (
                str(required_sequence[expected_index]).strip()
                if expected_index < len(required_sequence)
                else ""
            )
            if normalized_phase != expected_phase:
                invalid_transitions.append(
                    {
                        "round": round_idx,
                        "phase": normalized_phase,
                        "reason": reason,
                        "expected_phase": expected_phase,
                    }
                )
                stage_entry["invalid_transitions"] = invalid_transitions[-8:]
                stage_entry["next_expected_phase"] = expected_phase
                stage_entry["current_phase"] = str(
                    stage_entry.get("current_phase", "") or ""
                ).strip()
                return "blocked"
            recorded_sequence.append(normalized_phase)
            stage_entry["recorded_sequence"] = recorded_sequence

        stage_entry["current_phase"] = normalized_phase
        next_expected_index = len(recorded_sequence)
        next_expected_phase = (
            str(required_sequence[next_expected_index]).strip()
            if next_expected_index < len(required_sequence)
            else ""
        )
        stage_entry["next_expected_phase"] = next_expected_phase
        stage_entry["sequence_completed"] = len(recorded_sequence) >= len(required_sequence)
        phase_history.append(
            {
                "round": round_idx,
                "phase": normalized_phase,
                "reason": reason,
                "status": status,
            }
        )
        stage_entry["history"] = phase_history[-12:]
        return status

    @staticmethod
    def get_latest_implementation_review_result(
        supervision_state: dict[str, Any] | None,
        stage_state: dict[str, Any] | None,
    ) -> dict[str, Any]:
        if not isinstance(supervision_state, dict) or not isinstance(stage_state, dict):
            return {}
        current_stage = str(
            stage_state.get("current_stage", "stage1_basic_validation")
            or "stage1_basic_validation"
        ).strip()
        review_root = (
            supervision_state.get("implementation_fit_review", {})
            if isinstance(supervision_state.get("implementation_fit_review", {}), dict)
            else {}
        )
        stages = (
            review_root.get("stages", {})
            if isinstance(review_root.get("stages", {}), dict)
            else {}
        )
        stage_review = (
            stages.get(current_stage, {})
            if isinstance(stages.get(current_stage, {}), dict)
            else {}
        )
        latest_result = (
            stage_review.get("latest_result", {})
            if isinstance(stage_review.get("latest_result", {}), dict)
            else {}
        )
        return latest_result

    @staticmethod
    def get_pending_implementation_review_result(
        supervision_state: dict[str, Any] | None,
        stage_state: dict[str, Any] | None,
    ) -> dict[str, Any]:
        if not isinstance(stage_state, dict):
            return {}
        current_stage = str(
            stage_state.get("current_stage", "stage1_basic_validation")
            or "stage1_basic_validation"
        ).strip()
        return get_pending_review_feedback_result(
            supervision_state,
            current_stage=current_stage,
        )

    @staticmethod
    def get_feedback_ready_implementation_review_result(
        supervision_state: dict[str, Any] | None,
        stage_state: dict[str, Any] | None,
    ) -> dict[str, Any]:
        pending_result = SupervisionEngine.get_pending_implementation_review_result(
            supervision_state,
            stage_state,
        )
        if pending_result:
            return pending_result
        return SupervisionEngine.get_latest_implementation_review_result(
            supervision_state,
            stage_state,
        )

    @staticmethod
    def implementation_review_feedback_dispatched_for_current_stage(
        supervision_state: dict[str, Any] | None,
        stage_state: dict[str, Any] | None,
    ) -> bool:
        if not isinstance(supervision_state, dict) or not isinstance(stage_state, dict):
            return False
        current_stage = str(
            stage_state.get("current_stage", "stage1_basic_validation")
            or "stage1_basic_validation"
        ).strip()
        latest_result = SupervisionEngine.get_latest_implementation_review_result(
            supervision_state,
            stage_state,
        )
        current_digest = str(
            latest_result.get("implementation_digest", "") or ""
        ).strip()
        current_review_attempt = int(latest_result.get("review_attempt", 0) or 0)
        current_gate_status = resolve_review_gate_status(latest_result)
        if not current_digest and current_review_attempt <= 0:
            current_gate_status = current_gate_status or str(
                latest_result.get("verdict", "") or ""
            ).strip().lower()
        dispatch_root = (
            supervision_state.get("implementation_fit_review_dispatch", {})
            if isinstance(
                supervision_state.get("implementation_fit_review_dispatch", {}),
                dict,
            )
            else {}
        )
        stage_dispatch = (
            dispatch_root.get(current_stage, {})
            if isinstance(dispatch_root.get(current_stage, {}), dict)
            else {}
        )
        dispatch_digest = str(
            stage_dispatch.get("implementation_digest", "") or ""
        ).strip()
        dispatch_review_attempt = int(stage_dispatch.get("review_attempt", 0) or 0)
        dispatch_gate_status = str(
            stage_dispatch.get("gate_status", "") or ""
        ).strip().lower()
        if current_digest:
            return (
                dispatch_digest == current_digest
                and dispatch_review_attempt == current_review_attempt
            )
        if current_review_attempt > 0:
            return dispatch_review_attempt == current_review_attempt
        return bool(current_gate_status) and bool(
            current_gate_status == dispatch_gate_status
            and int(stage_dispatch.get("round", 0) or 0) > 0
        )

    @staticmethod
    def commit_pending_implementation_review_feedback(
        supervision_state: dict[str, Any] | None,
        stage_state: dict[str, Any] | None,
    ) -> dict[str, Any]:
        if not isinstance(supervision_state, dict) or not isinstance(stage_state, dict):
            return {}
        pending_result = SupervisionEngine.get_pending_implementation_review_result(
            supervision_state,
            stage_state,
        )
        if not pending_result:
            return SupervisionEngine.get_latest_implementation_review_result(
                supervision_state,
                stage_state,
            )
        current_stage = str(
            stage_state.get("current_stage", "stage1_basic_validation")
            or "stage1_basic_validation"
        ).strip()
        ImplementationFitReviewer._store_review_result(
            supervision_state=supervision_state,
            current_stage=current_stage,
            max_rounds=SupervisionEngine.resolve_implementation_review_max_rounds(
                supervision_state
            ),
            result=pending_result,
        )
        return SupervisionEngine.get_latest_implementation_review_result(
            supervision_state,
            stage_state,
        )

    @staticmethod
    def should_redispatch_stale_implementation_review_request(
        *,
        supervision_state: dict[str, Any],
        current_stage: str,
        supervision_gate: dict[str, Any] | None,
        round_idx: int | None,
    ) -> bool:
        normalized_gate = (
            supervision_gate if isinstance(supervision_gate, dict) else {}
        )
        if not normalized_gate.get("can_dispatch", False):
            return False

        execution_status = str(
            normalized_gate.get("execution_status", "") or ""
        ).strip().lower()
        latest_agent_state = str(
            normalized_gate.get("latest_agent_state", "") or ""
        ).strip().lower()
        latest_action_kind = str(
            normalized_gate.get("latest_action_kind", "") or ""
        ).strip().lower()
        idle_execution_statuses = {"idle", "finished", "paused", "error", "stuck"}
        idle_agent_states = {
            "awaiting_user_input",
            "finished",
            "paused",
            "error",
            "rejected",
            "user_confirmed",
            "user_rejected",
        }
        idle_or_waiting = (
            bool(normalized_gate.get("latest_terminal_claim_observed", False))
            or execution_status in idle_execution_statuses
            or latest_agent_state in idle_agent_states
            or latest_action_kind == "terminalaction"
        )
        if not idle_or_waiting:
            return False

        dispatch_root = (
            supervision_state.get("implementation_fit_review_dispatch", {})
            if isinstance(
                supervision_state.get("implementation_fit_review_dispatch", {}),
                dict,
            )
            else {}
        )
        stage_dispatch = (
            dispatch_root.get(current_stage, {})
            if isinstance(dispatch_root.get(current_stage, {}), dict)
            else {}
        )
        last_round = int(stage_dispatch.get("round", 0) or 0)
        if last_round <= 0:
            return True

        effective_round = int(round_idx or 0)
        if effective_round <= 0:
            return False

        latest_result = SupervisionEngine.get_latest_implementation_review_result(
            supervision_state,
            {"current_stage": current_stage},
        )
        stage_review_root = (
            supervision_state.get("implementation_fit_review", {})
            if isinstance(supervision_state.get("implementation_fit_review", {}), dict)
            else {}
        )
        stage_reviews = (
            stage_review_root.get("stages", {})
            if isinstance(stage_review_root.get("stages", {}), dict)
            else {}
        )
        stage_review = (
            stage_reviews.get(current_stage, {})
            if isinstance(stage_reviews.get(current_stage, {}), dict)
            else {}
        )
        effective_max_rounds = SupervisionEngine.resolve_implementation_review_max_rounds(
            supervision_state
        )
        current_digest = str(
            latest_result.get("implementation_digest", "") or ""
        ).strip()
        current_review_attempt = int(latest_result.get("review_attempt", 0) or 0)
        current_gate_status = resolve_review_gate_status(latest_result)
        feedback_dispatch_count = int(
            stage_review.get(
                "feedback_dispatch_count",
                stage_review.get("dispatched_review_rounds", 0),
            )
            or 0
        )
        if (
            bool(latest_result.get("round_limit_reached", False))
            or current_gate_status == "exhausted"
            or feedback_dispatch_count >= effective_max_rounds
        ):
            return False
        last_digest = str(stage_dispatch.get("implementation_digest", "") or "").strip()
        last_review_attempt = int(stage_dispatch.get("review_attempt", 0) or 0)
        last_gate_status = str(
            stage_dispatch.get("gate_status", "") or ""
        ).strip().lower()
        if (
            not last_gate_status
            and last_digest == current_digest
            and last_review_attempt == current_review_attempt
        ):
            last_gate_status = current_gate_status

        unchanged_reviewer_block = (
            current_digest == last_digest
            and current_review_attempt == last_review_attempt
            and current_gate_status == last_gate_status
        )
        if unchanged_reviewer_block:
            return effective_round >= (
                last_round + _STALE_IMPLEMENTATION_REVIEW_REDISPATCH_ROUND_GAP
            )

        return effective_round > last_round

    @staticmethod
    def should_suppress_duplicate_implementation_review_request(
        supervision_state: dict[str, Any],
        request: dict[str, Any],
        stage_state: dict[str, Any],
        supervision_gate: dict[str, Any] | None = None,
        round_idx: int | None = None,
    ) -> bool:
        if not isinstance(request, dict):
            return False
        if str(request.get("phase_reason", "") or "").strip() != (
            "implementation_fit_review_failed"
        ):
            return False
        current_stage = str(
            stage_state.get("current_stage", "stage1_basic_validation")
            or "stage1_basic_validation"
        ).strip()
        if should_dispatch_review_feedback(
            supervision_state,
            current_stage=current_stage,
        ):
            return False
        return not SupervisionEngine.should_redispatch_stale_implementation_review_request(
            supervision_state=supervision_state,
            current_stage=current_stage,
            supervision_gate=supervision_gate,
            round_idx=round_idx,
        )

    @staticmethod
    def prepare_request_for_dispatch(
        *,
        supervision_state: dict[str, Any],
        request: dict[str, Any] | None,
        stage_state: dict[str, Any],
        artifact_probe: dict[str, Any] | None,
        supervision_gate: dict[str, Any] | None,
        round_idx: int | None,
        request_guard: Callable[[dict[str, Any]], dict[str, Any] | None] | None = None,
    ) -> dict[str, Any] | None:
        normalized_request = request if isinstance(request, dict) else None
        if not normalized_request:
            return normalized_request
        if SupervisionEngine.should_suppress_duplicate_implementation_review_request(
            supervision_state,
            normalized_request,
            stage_state,
            supervision_gate,
            round_idx,
        ):
            return None
        if callable(request_guard):
            return request_guard(normalized_request)
        return normalized_request

    @staticmethod
    def record_implementation_review_request_dispatch(
        supervision_state: dict[str, Any],
        request: dict[str, Any],
        stage_state: dict[str, Any],
        round_idx: int | None = None,
    ) -> None:
        if not isinstance(request, dict):
            return
        if str(request.get("phase_reason", "") or "").strip() != (
            "implementation_fit_review_failed"
        ):
            return
        current_stage = str(
            stage_state.get("current_stage", "stage1_basic_validation")
            or "stage1_basic_validation"
        ).strip()
        record_review_feedback_dispatch(
            supervision_state,
            current_stage=current_stage,
            round_idx=round_idx,
        )

    @staticmethod
    def get_stage_phase_entry(
        supervision_state: dict[str, Any] | None,
        *,
        stage_name: str,
    ) -> dict[str, Any]:
        if not isinstance(supervision_state, dict):
            return {}
        phase_fsm = (
            supervision_state.get("stage_phase_fsm", {})
            if isinstance(supervision_state.get("stage_phase_fsm", {}), dict)
            else {}
        )
        stages = (
            phase_fsm.get("stages", {})
            if isinstance(phase_fsm.get("stages", {}), dict)
            else {}
        )
        stage_entry = stages.get(stage_name, {})
        return stage_entry if isinstance(stage_entry, dict) else {}

    @staticmethod
    def stage_phase_recorded(
        supervision_state: dict[str, Any] | None,
        *,
        stage_name: str,
        phase_name: str,
    ) -> bool:
        stage_entry = SupervisionEngine.get_stage_phase_entry(
            supervision_state,
            stage_name=stage_name,
        )
        recorded_sequence = (
            stage_entry.get("recorded_sequence", [])
            if isinstance(stage_entry.get("recorded_sequence", []), list)
            else []
        )
        return str(phase_name or "").strip() in {
            str(item).strip() for item in recorded_sequence if str(item).strip()
        }

    @staticmethod
    def get_missing_required_stage_phase_records(
        supervision_state: dict[str, Any] | None,
        *,
        stage_name: str,
    ) -> list[str]:
        stage_entry = SupervisionEngine.get_stage_phase_entry(
            supervision_state,
            stage_name=stage_name,
        )
        recorded_sequence = {
            str(item).strip()
            for item in stage_entry.get("recorded_sequence", [])
            if str(item).strip()
        }
        required_sequence = [
            str(item).strip()
            for item in stage_entry.get("required_sequence", [])
            if str(item).strip() in set(_STAGE_EXIT_PHASE_SEQUENCE)
        ] or list(_STAGE_EXIT_PHASE_SEQUENCE)
        return [
            phase_name
            for phase_name in required_sequence
            if phase_name not in recorded_sequence
        ]

    @staticmethod
    def stage_transition_phase_ready_without_feedback_dispatch(
        supervision_state: dict[str, Any] | None,
        stage_state: dict[str, Any] | None,
    ) -> bool:
        if not isinstance(stage_state, dict):
            return False
        current_stage = str(
            stage_state.get("current_stage", "stage1_basic_validation")
            or "stage1_basic_validation"
        ).strip()
        if current_stage not in SUPPORTED_REVIEW_STAGES:
            return False
        missing_required_phase_records = (
            SupervisionEngine.get_missing_required_stage_phase_records(
                supervision_state,
                stage_name=current_stage,
            )
        )
        return missing_required_phase_records == ["stage_transition"]

    @staticmethod
    def should_dispatch_implementation_review_feedback(
        supervision_state: dict[str, Any] | None,
        stage_state: dict[str, Any] | None,
        supervision_gate: dict[str, Any] | None,
        round_idx: int | None = None,
    ) -> bool:
        if not SupervisionEngine.can_dispatch_supervision_instruction(
            supervision_gate if isinstance(supervision_gate, dict) else {}
        ):
            return False
        if not isinstance(stage_state, dict):
            return False
        current_stage = str(
            stage_state.get("current_stage", "stage1_basic_validation")
            or "stage1_basic_validation"
        ).strip()
        if current_stage not in SUPPORTED_REVIEW_STAGES:
            return False
        feedback_result = SupervisionEngine.get_feedback_ready_implementation_review_result(
            supervision_state,
            stage_state,
        )
        if not feedback_result:
            return False
        pending_result = SupervisionEngine.get_pending_implementation_review_result(
            supervision_state,
            stage_state,
        )
        if pending_result:
            last_dispatch_root = (
                supervision_state.get("implementation_fit_review_dispatch", {})
                if isinstance(
                    supervision_state.get("implementation_fit_review_dispatch", {}),
                    dict,
                )
                else {}
            )
            stage_dispatch = (
                last_dispatch_root.get(current_stage, {})
                if isinstance(last_dispatch_root.get(current_stage, {}), dict)
                else {}
            )
            current_digest = str(
                feedback_result.get("implementation_digest", "") or ""
            ).strip()
            current_review_attempt = int(
                feedback_result.get("review_attempt", 0) or 0
            )
            current_gate_status = resolve_review_gate_status(feedback_result)
            last_digest = str(
                stage_dispatch.get("implementation_digest", "") or ""
            ).strip()
            last_review_attempt = int(stage_dispatch.get("review_attempt", 0) or 0)
            last_gate_status = str(
                stage_dispatch.get("gate_status", "") or ""
            ).strip().lower()
            current_feedback_matches_last_dispatch = (
                current_digest == last_digest
                and current_review_attempt == last_review_attempt
                and current_gate_status == last_gate_status
            )
            if not current_feedback_matches_last_dispatch:
                return True
            return SupervisionEngine.should_redispatch_stale_implementation_review_request(
                supervision_state=(
                    supervision_state if isinstance(supervision_state, dict) else {}
                ),
                current_stage=current_stage,
                supervision_gate=supervision_gate,
                round_idx=round_idx,
            )
        if should_dispatch_review_feedback(
            supervision_state,
            current_stage=current_stage,
        ):
            return True
        return SupervisionEngine.should_redispatch_stale_implementation_review_request(
            supervision_state=(
                supervision_state if isinstance(supervision_state, dict) else {}
            ),
            current_stage=current_stage,
            supervision_gate=supervision_gate,
            round_idx=round_idx,
        )

    @staticmethod
    def dispatch_pending_host_feedback(
        *,
        supervision_state: dict[str, Any] | None,
        stage_state: dict[str, Any] | None,
        artifact_probe: dict[str, Any] | None,
        supervision_gate: dict[str, Any] | None,
        round_idx: int,
        actionable_errors_present: bool,
        try_control_run: TryControlRunCallback,
        implementation_review_feedback_builder: FeedbackInstructionBuilder,
        transition_phase: TransitionPhaseCallback,
    ) -> bool:
        if not isinstance(stage_state, dict):
            return False
        del artifact_probe
        if actionable_errors_present:
            return False

        if (
            not actionable_errors_present
            and SupervisionEngine.should_dispatch_implementation_review_feedback(
                supervision_state,
                stage_state,
                supervision_gate,
                round_idx=round_idx,
            )
        ):
            review_result = SupervisionEngine.get_feedback_ready_implementation_review_result(
                supervision_state,
                stage_state,
            )
            review_verdict = str(review_result.get("verdict", "") or "").strip().lower()
            source_label = (
                "implementation_review"
                if review_verdict == "pass"
                else _VISIBLE_SUPERVISOR_SOURCE_LABEL
            )
            if try_control_run(
                {
                    "type": "append_instruction",
                    "source_label": source_label,
                    "text": implementation_review_feedback_builder(
                        supervision_state,
                        stage_state,
                    ),
                }
            ):
                committed_result = SupervisionEngine.commit_pending_implementation_review_feedback(
                    supervision_state,
                    stage_state,
                )
                current_stage = str(
                    stage_state.get("current_stage", "stage1_basic_validation")
                    or "stage1_basic_validation"
                ).strip()
                transition_reason = (
                    "implementation_fit_review_round_limit_feedback_dispatched"
                    if bool(committed_result.get("round_limit_reached", False))
                    else "implementation_fit_review_feedback_dispatched"
                )
                transition_phase(
                    supervision_state,
                    phase="implementation_review",
                    round_idx=round_idx,
                    reason=transition_reason,
                    stage_name=current_stage,
                )
                record_review_feedback_dispatch(
                    supervision_state,
                    current_stage=current_stage,
                    round_idx=round_idx,
                )
                return True

        return False

    @staticmethod
    def synchronize_stage_exit_phase_records(
        *,
        supervision_state: dict[str, Any] | None,
        stage_state: dict[str, Any] | None,
        artifact_probe: dict[str, Any] | None,
        round_idx: int,
        transition_phase: TransitionPhaseCallback,
    ) -> None:
        del supervision_state, stage_state, artifact_probe, round_idx, transition_phase
        return

    @staticmethod
    def should_suppress_stage_transition_until_artifact_feedback(
        supervision_state: dict[str, Any] | None,
        request: dict[str, Any] | None,
        stage_state: dict[str, Any] | None,
        artifact_probe: dict[str, Any] | None,
    ) -> bool:
        del supervision_state, request, stage_state, artifact_probe
        return False

    @staticmethod
    def update_observations(
        state: dict[str, Any],
        *,
        round_idx: int,
        latest_message: str,
        idle_rounds: int,
        observed_error_signal: bool,
        observed_repair_signal: bool,
        latest_errors: list[str],
        artifact_probe: dict[str, Any],
        stage_state: dict[str, Any],
        supervision_gate: dict[str, Any],
        progress_tracker: dict[str, Any],
        init_progress_tracker_builder: ProgressTrackerBuilder | None = None,
    ) -> None:
        if not isinstance(state, dict):
            return
        if init_progress_tracker_builder is None:
            init_progress_tracker_builder = SupervisionEngine.init_progress_tracker
        normalized_stage_snapshot = SupervisionEngine.store_stage_context(
            state,
            stage_state=stage_state,
        )
        state["current_round"] = round_idx
        state["idle_rounds"] = idle_rounds
        state["observed_error_signal"] = observed_error_signal
        state["observed_repair_signal"] = observed_repair_signal
        state["latest_message_excerpt"] = (latest_message or "")[:500]
        state["latest_errors"] = [str(item)[:500] for item in latest_errors if item]
        state["artifact_probe"] = artifact_probe
        compact_supervision_state = SupervisionEngine.build_compact_supervision_state_view(
            state
        )
        state["state_evidence"] = build_state_evidence(
            stage_state=normalized_stage_snapshot,
            artifact_probe=artifact_probe if isinstance(artifact_probe, dict) else {},
            latest_errors=[str(item) for item in latest_errors if item],
            experiment_state_summary={"supervision_state": compact_supervision_state},
        )
        state["supervision_gate"] = (
            supervision_gate if isinstance(supervision_gate, dict) else {}
        )
        state["progress_tracker"] = (
            progress_tracker
            if isinstance(progress_tracker, dict)
            else init_progress_tracker_builder()
        )

    @staticmethod
    def finalize_state(
        state: dict[str, Any],
        *,
        current_round: int,
        sent_actions: int,
        finalize_requested: bool,
        converged: bool,
        latest_message: str,
        latest_errors: list[str],
        artifact_probe: dict[str, Any],
        stage_state: dict[str, Any],
    ) -> None:
        if not isinstance(state, dict):
            return
        normalized_stage_snapshot = SupervisionEngine.store_stage_context(
            state,
            stage_state=stage_state,
        )
        state["current_round"] = current_round
        state["sent_actions"] = sent_actions
        state["finalize_requested"] = finalize_requested
        state["converged"] = converged
        state["latest_message_excerpt"] = (latest_message or "")[:500]
        state["latest_errors"] = [str(item)[:500] for item in latest_errors if item]
        state["artifact_probe"] = artifact_probe
        compact_supervision_state = SupervisionEngine.build_compact_supervision_state_view(
            state
        )
        state["state_evidence"] = build_state_evidence(
            stage_state=normalized_stage_snapshot,
            artifact_probe=artifact_probe if isinstance(artifact_probe, dict) else {},
            latest_errors=[str(item) for item in latest_errors if item],
            experiment_state_summary={"supervision_state": compact_supervision_state},
        )

    @staticmethod
    def finalize_terminal_state(
        state: dict[str, Any],
        *,
        phase: str | None,
        round_idx: int,
        phase_reason: str | None,
        sent_actions: int,
        finalize_requested: bool,
        converged: bool,
        latest_message: str,
        latest_errors: list[str],
        artifact_probe: dict[str, Any],
        stage_state: dict[str, Any],
        transition_phase: TransitionPhaseCallback | None = None,
    ) -> None:
        if transition_phase is None:
            transition_phase = SupervisionEngine.transition_phase
        if phase:
            transition_phase(
                state,
                phase=phase,
                round_idx=round_idx,
                reason=str(phase_reason or phase).strip() or str(phase),
            )
        SupervisionEngine.finalize_state(
            state,
            current_round=round_idx,
            sent_actions=sent_actions,
            finalize_requested=finalize_requested,
            converged=converged,
            latest_message=latest_message,
            latest_errors=latest_errors,
            artifact_probe=artifact_probe,
            stage_state=stage_state,
        )

    @staticmethod
    def resolve_terminal_result(
        *,
        result: dict[str, Any] | None,
        sent_actions: int,
        latest_message: str,
        latest_errors: list[str] | None,
        error_count: int | None,
        stop_before_collect: bool = False,
        stop_run: Callable[[], bool] | None = None,
        fetch_result: Callable[[], dict[str, Any]] | None = None,
        result_postprocessor: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
        latest_message_fallback: str = "",
        latest_errors_resolver: Callable[[dict[str, Any]], list[str]] | None = None,
    ) -> dict[str, Any]:
        effective_sent_actions = int(sent_actions or 0)
        if stop_before_collect and callable(stop_run) and stop_run():
            effective_sent_actions += 1

        effective_result = result if isinstance(result, dict) else {}
        if callable(fetch_result):
            fetched_result = fetch_result()
            if isinstance(fetched_result, dict):
                effective_result = fetched_result

        if callable(result_postprocessor):
            postprocessed_result = result_postprocessor(effective_result)
            if isinstance(postprocessed_result, dict):
                effective_result = postprocessed_result

        normalized_latest_message = str(
            latest_message
            or effective_result.get("latest_agent_message", "")
            or latest_message_fallback
            or ""
        )
        if isinstance(latest_errors, list):
            normalized_latest_errors = [
                str(item).strip() for item in latest_errors if str(item).strip()
            ]
        else:
            resolved_latest_errors = (
                latest_errors_resolver(effective_result)
                if callable(latest_errors_resolver)
                else []
            )
            normalized_latest_errors = [
                str(item).strip()
                for item in resolved_latest_errors
                if str(item).strip()
            ]

        normalized_error_count = (
            int(error_count or 0)
            if error_count is not None
            else int(effective_result.get("error_count", 0) or 0)
            + int(effective_result.get("observation_error_count", 0) or 0)
        )
        return {
            "result": effective_result,
            "sent_actions": effective_sent_actions,
            "latest_message": normalized_latest_message,
            "latest_errors": normalized_latest_errors,
            "error_count": normalized_error_count,
        }

    @staticmethod
    def finalize_terminal_outcome(
        *,
        supervision_engine: Any | None = None,
        emit_progress: Callable[..., None] | None,
        state: dict[str, Any],
        phase: str | None,
        round_idx: int,
        phase_reason: str | None,
        sent_actions: int,
        finalize_requested: bool,
        converged: bool,
        latest_message: str,
        latest_errors: list[str] | None,
        artifact_probe: dict[str, Any],
        stage_state: dict[str, Any],
        run_id: str,
        sandbox_id: str,
        error_count: int | None,
        observed_error_signal: bool,
        observed_repair_signal: bool,
        gpu_validation: dict[str, Any],
        dataset_selection: dict[str, Any],
        supervision_decision: dict[str, Any],
        result: dict[str, Any] | None,
        execution_status: str,
        aborted_reason: str = "",
        transition_phase: TransitionPhaseCallback | None = None,
        stop_before_collect: bool = False,
        stop_run: Callable[[], bool] | None = None,
        fetch_result: Callable[[], dict[str, Any]] | None = None,
        result_postprocessor: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
        latest_message_fallback: str = "",
        latest_errors_resolver: Callable[[dict[str, Any]], list[str]] | None = None,
    ) -> dict[str, Any]:
        effective_owner = supervision_engine if supervision_engine is not None else SupervisionEngine
        resolve_terminal_result = getattr(
            effective_owner,
            "resolve_terminal_result",
            SupervisionEngine.resolve_terminal_result,
        )
        finalize_terminal_state = getattr(
            effective_owner,
            "finalize_terminal_state",
            SupervisionEngine.finalize_terminal_state,
        )
        build_terminal_payload = getattr(
            effective_owner,
            "build_terminal_payload",
            SupervisionEngine.build_terminal_payload,
        )
        build_terminal_progress_payload = getattr(
            effective_owner,
            "build_terminal_progress_payload",
            SupervisionEngine.build_terminal_progress_payload,
        )
        if transition_phase is None:
            resolved_transition_phase = getattr(
                effective_owner,
                "transition_phase",
                None,
            )
            if callable(resolved_transition_phase):
                transition_phase = resolved_transition_phase

        resolved_terminal_result = resolve_terminal_result(
            result=result,
            sent_actions=sent_actions,
            latest_message=latest_message,
            latest_errors=latest_errors,
            error_count=error_count,
            stop_before_collect=stop_before_collect,
            stop_run=stop_run,
            fetch_result=fetch_result,
            result_postprocessor=result_postprocessor,
            latest_message_fallback=latest_message_fallback,
            latest_errors_resolver=latest_errors_resolver,
        )
        effective_sent_actions = int(
            resolved_terminal_result.get("sent_actions", sent_actions) or 0
        )
        effective_latest_message = str(
            resolved_terminal_result.get("latest_message", latest_message) or ""
        )
        effective_latest_errors = (
            resolved_terminal_result.get("latest_errors", [])
            if isinstance(resolved_terminal_result.get("latest_errors", []), list)
            else []
        )
        effective_error_count = int(
            resolved_terminal_result.get("error_count", error_count or 0) or 0
        )
        effective_result = (
            resolved_terminal_result.get("result", {})
            if isinstance(resolved_terminal_result.get("result", {}), dict)
            else {}
        )
        finalize_terminal_state(
            state,
            phase=phase,
            round_idx=round_idx,
            phase_reason=phase_reason,
            sent_actions=effective_sent_actions,
            finalize_requested=finalize_requested,
            converged=converged,
            latest_message=effective_latest_message,
            latest_errors=effective_latest_errors,
            artifact_probe=artifact_probe,
            stage_state=stage_state,
            transition_phase=transition_phase,
        )
        payload = build_terminal_payload(
            run_id=run_id,
            sandbox_id=sandbox_id,
            round_idx=round_idx,
            sent_actions=effective_sent_actions,
            converged=converged,
            latest_message=effective_latest_message,
            error_count=effective_error_count,
            observed_error_signal=observed_error_signal,
            observed_repair_signal=observed_repair_signal,
            gpu_validation=gpu_validation,
            dataset_selection=dataset_selection,
            artifact_probe=artifact_probe,
            stage_state=stage_state,
            supervision_state=state,
            supervision_decision=supervision_decision,
            result=effective_result,
            aborted_reason=aborted_reason,
        )
        if callable(emit_progress):
            emit_progress(
                **build_terminal_progress_payload(
                    current_round=round_idx,
                    latest_message=effective_latest_message,
                    latest_errors=effective_latest_errors,
                    artifact_probe=artifact_probe,
                    stage_state=stage_state,
                    supervision_decision=supervision_decision,
                    execution_status=execution_status,
                    converged=converged,
                    aborted_reason=aborted_reason,
                )
            )
        return payload

    @staticmethod
    def build_terminal_payload(
        *,
        run_id: str,
        sandbox_id: str,
        round_idx: int,
        sent_actions: int,
        converged: bool,
        latest_message: str,
        error_count: int,
        observed_error_signal: bool,
        observed_repair_signal: bool,
        gpu_validation: dict[str, Any],
        dataset_selection: dict[str, Any],
        artifact_probe: dict[str, Any],
        stage_state: dict[str, Any],
        supervision_state: dict[str, Any],
        supervision_decision: dict[str, Any],
        result: dict[str, Any],
        aborted_reason: str = "",
    ) -> dict[str, Any]:
        payload = {
            "run_id": run_id,
            "sandbox_id": sandbox_id,
            "rounds": round_idx,
            "sent_actions": sent_actions,
            "converged": converged,
            "latest_message": latest_message,
            "error_count": int(error_count or 0),
            "observed_error_signal": observed_error_signal,
            "observed_repair_signal": observed_repair_signal,
            "gpu_validation": gpu_validation,
            "dataset_selection": dataset_selection,
            "artifact_probe": artifact_probe,
            "experiment_stage_state": stage_state,
            "supervision_state": supervision_state,
            "supervision_decision": supervision_decision,
            "result": result,
        }
        if aborted_reason:
            payload["aborted_reason"] = aborted_reason
        return payload

    @staticmethod
    def build_terminal_progress_payload(
        *,
        current_round: int,
        latest_message: str,
        latest_errors: list[str],
        artifact_probe: dict[str, Any],
        stage_state: dict[str, Any],
        supervision_decision: dict[str, Any],
        execution_status: str,
        converged: bool,
        aborted_reason: str = "",
    ) -> dict[str, Any]:
        return {
            "current_round": current_round,
            "latest_message": latest_message,
            "latest_errors": latest_errors,
            "artifact_probe": artifact_probe,
            "stage_state": stage_state,
            "supervision_decision": supervision_decision,
            "execution_status": execution_status,
            "converged": converged,
            "aborted_reason": aborted_reason,
            "final": True,
        }

    @staticmethod
    def update_progress_tracker(
        state: dict[str, Any],
        *,
        round_idx: int,
        new_event_found: bool,
        latest_message: str,
        latest_errors: list[str],
        artifact_probe: dict[str, Any],
        supervision_gate: dict[str, Any],
        active_run_no_progress_rounds_before_stuck: int,
        artifact_probe_progress_marker_builder: ArtifactProbeProgressMarkerBuilder,
        artifact_probe_recovery_signal_checker: ArtifactProbeRecoverySignalChecker,
        active_run_checker: ActiveRunChecker | None = None,
        init_progress_tracker_builder: ProgressTrackerBuilder | None = None,
    ) -> dict[str, Any]:
        if init_progress_tracker_builder is None:
            init_progress_tracker_builder = SupervisionEngine.init_progress_tracker
        if active_run_checker is None:
            active_run_checker = SupervisionEngine.supervision_gate_indicates_active_run

        tracker = init_progress_tracker_builder()
        if isinstance(state, dict) and isinstance(state.get("progress_tracker"), dict):
            tracker.update(state.get("progress_tracker", {}))

        message_excerpt = (latest_message or "")[:500]
        artifact_marker = artifact_probe_progress_marker_builder(artifact_probe)
        execution_status = str(
            supervision_gate.get("execution_status", "")
            if isinstance(supervision_gate, dict)
            else ""
        ).strip().lower()
        latest_action_kind = str(
            supervision_gate.get("latest_action_kind", "")
            if isinstance(supervision_gate, dict)
            else ""
        ).strip().lower()
        active_run = active_run_checker(supervision_gate)
        normalized_error_count = len(
            [str(item).strip() for item in latest_errors if str(item).strip()]
        )

        progress_reasons: list[str] = []
        message_changed = message_excerpt and message_excerpt != str(
            tracker.get("last_message_excerpt", "")
        )
        if new_event_found and not active_run:
            progress_reasons.append("new_event")
        if message_changed and (
            not active_run or _message_change_counts_as_progress(message_excerpt)
        ):
            progress_reasons.append("message_changed")
        if artifact_marker and artifact_marker != str(
            tracker.get("last_artifact_marker", "")
        ):
            progress_reasons.append("artifact_state_changed")
        if execution_status and execution_status != str(
            tracker.get("last_execution_status", "")
        ):
            progress_reasons.append("execution_status_changed")
        if (
            latest_action_kind
            and not active_run
            and latest_action_kind != str(
                tracker.get("last_latest_action_kind", "")
            )
        ):
            progress_reasons.append("latest_action_changed")
        if (
            int(tracker.get("last_pending_error_count", 0) or 0)
            > normalized_error_count
            and artifact_probe_recovery_signal_checker(artifact_probe)
        ):
            progress_reasons.append("pending_errors_cleared_after_artifact_recovery")

        no_progress_rounds = int(tracker.get("active_run_no_progress_rounds", 0) or 0)
        stuck_detected = False
        stuck_reason = ""
        threshold = max(1, int(active_run_no_progress_rounds_before_stuck or 1))
        if progress_reasons:
            no_progress_rounds = 0
            tracker["last_progress_round"] = round_idx
            tracker["last_progress_reasons"] = progress_reasons[-4:]
        elif active_run:
            no_progress_rounds += 1
            if no_progress_rounds >= threshold:
                stuck_detected = True
                stuck_reason = "active_run_no_progress_soft_timeout_exceeded"
        else:
            no_progress_rounds = 0
            tracker["last_progress_reasons"] = []

        tracker["last_message_excerpt"] = message_excerpt
        tracker["last_artifact_marker"] = artifact_marker
        tracker["last_execution_status"] = execution_status
        tracker["last_latest_action_kind"] = latest_action_kind
        tracker["last_pending_error_count"] = normalized_error_count
        tracker["active_run"] = active_run
        tracker["active_run_no_progress_rounds"] = no_progress_rounds
        tracker["stuck_detected"] = stuck_detected
        tracker["stuck_reason"] = stuck_reason

        if isinstance(state, dict):
            state["progress_tracker"] = tracker
        return tracker

    def _build_fallback_decision(
        self,
        *,
        intent: str,
        stage_state: dict[str, Any],
        artifact_probe: dict[str, Any],
        fallback_text: str,
        paper_entry_policy: str,
        latest_errors: list[str],
    ) -> dict[str, Any]:
        return self._fallback_decision_builder(
            intent=intent,
            stage_state=stage_state,
            artifact_probe=artifact_probe,
            fallback_text=fallback_text,
            paper_entry_policy=paper_entry_policy,
            latest_errors=latest_errors,
        )

    @staticmethod
    def _default_fallback_decision_builder(
        *,
        intent: str,
        stage_state: dict[str, Any],
        artifact_probe: dict[str, Any],
        fallback_text: str,
        paper_entry_policy: str,
        latest_errors: list[str],
    ) -> dict[str, Any]:
        return build_fallback_supervision_decision(
            intent=intent,
            stage_state=stage_state,
            artifact_probe=artifact_probe,
            fallback_text=fallback_text,
            paper_entry_policy=paper_entry_policy,
            latest_errors=latest_errors,
        )

    @staticmethod
    def should_request_stage_transition(
        stage_state: dict[str, Any],
        *,
        state_evidence: dict[str, Any] | None = None,
        stage_policy: dict[str, Any] | None = None,
    ) -> bool:
        return should_request_stage_transition_via_planner(
            stage_state,
            state_evidence=state_evidence,
            stage_policy=stage_policy,
        )

    @staticmethod
    def should_request_structured_finalize_now(
        stage_state: dict[str, Any],
        artifact_probe: dict[str, Any],
        *,
        required_artifacts: tuple[str, ...] | list[str] | None = None,
        stage_policy: dict[str, Any] | None = None,
    ) -> bool:
        return should_request_structured_finalize_now_via_planner(
            stage_state,
            artifact_probe,
            required_artifacts=required_artifacts or get_required_artifact_keys(),
            stage_policy=stage_policy,
        )
