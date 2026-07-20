from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Optional

from agents.benchmark_resolver import resolve_benchmark_evidence
from agents.experiment_backend_factory import (
    ExperimentAgentProtocol,
    ExperimentBackendFactory,
)
from agents.librarian import search_wizwand_benchmark_candidates
from core.benchmark_protocol import (
    normalize_benchmark_evidence_bundle_payload,
    normalize_benchmark_protocol_payload,
)
from core.experiment_backend_config import (
    CODEX_BACKEND,
)
from core.experiment_execution_package import (
    build_execution_input_package_mirror,
    extract_execution_input_package,
)
from core.settings import ExperimentConfig
from core.stage_registry import EXPERIMENT_SUBSTAGE_ORDER, normalize_stage


class ExperimentCoordinator:
    """Stable host-side entry boundary for experiment execution.

    The current implementation is intentionally thin: it delegates to the
    configured experiment backend while preserving a stable host-side control
    boundary for experiment validation.
    """

    def __init__(
        self,
        *,
        experiment_agent: ExperimentAgentProtocol | None = None,
        experiment_backend: str | None = None,
        backend_factory: ExperimentBackendFactory | None = None,
    ) -> None:
        self._backend_factory = backend_factory or ExperimentBackendFactory()
        self._backend_resolution: dict[str, Any] = {}
        if experiment_agent is not None:
            self._experiment_agent = experiment_agent
            self._backend_resolution = {
                "requested_backend": "injected",
                "effective_backend": "injected",
                "fallback_backend": "",
                "fallback_applied": False,
                "resolution_reason": "explicit_experiment_agent_injected",
                "codex_backend_available": False,
                "legacy_backend_requested": False,
                "legacy_backend_enabled": False,
                "legacy_backend_active": False,
                "legacy_backend_reason": "",
                "codex_shadow_mode": "off",
                "shadow_backend_effective": "off",
                "shadow_resolution_reason": "shadow_mode_disabled",
                "supported_backends": [],
                "supported_legacy_backends": [],
                "supported_shadow_modes": [],
            }
        else:
            self._experiment_agent = self._backend_factory.build(
                backend=experiment_backend
            )
            self._backend_resolution = dict(self._backend_factory.last_resolution)

    @property
    def experiment_agent(self) -> ExperimentAgentProtocol:
        return self._experiment_agent

    @property
    def backend_resolution(self) -> dict[str, Any]:
        return dict(self._backend_resolution)

    def run_full_pipeline(
        self,
        hypothesis: str,
        domain: str = "protein_structure",
        user_goal: str = "",
        skip_execution: bool = False,
        approval_callback: Optional[Callable[[str], bool]] = None,
        resume_from: Optional[str] = None,
        start_stage: Optional[str] = None,
        sandbox_mode: str = "new",
        stage_policy: Optional[dict[str, Any]] = None,
        follow_up_context: Optional[dict[str, Any]] = None,
        benchmark_evidence_bundle: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        stage_loop_runner = getattr(self._experiment_agent, "run_stage_loop", None)
        if callable(stage_loop_runner):
            results = stage_loop_runner(
                hypothesis=hypothesis,
                domain=domain,
                user_goal=user_goal,
                skip_execution=skip_execution,
                approval_callback=approval_callback,
                resume_from=resume_from,
                start_stage=start_stage,
                sandbox_mode=sandbox_mode,
                stage_policy=stage_policy,
                follow_up_context=follow_up_context,
                benchmark_evidence_bundle=benchmark_evidence_bundle,
            )
        else:
            results = self._experiment_agent.run_full_pipeline(
                hypothesis=hypothesis,
                domain=domain,
                user_goal=user_goal,
                skip_execution=skip_execution,
                approval_callback=approval_callback,
                resume_from=resume_from,
                start_stage=start_stage,
                sandbox_mode=sandbox_mode,
                stage_policy=stage_policy,
                follow_up_context=follow_up_context,
                benchmark_evidence_bundle=benchmark_evidence_bundle,
            )
        return results

    def run_discovery_experiment(
        self,
        *,
        hypothesis: str,
        domain: str = "protein_structure",
        user_goal: str = "",
        skip_execution: bool = False,
        approval_callback: Optional[Callable[[str], bool]] = None,
        resume_from: Optional[str] = None,
        start_stage: Optional[str] = None,
        sandbox_mode: str = "new",
        stage_policy: Optional[dict[str, Any]] = None,
        follow_up_context: Optional[dict[str, Any]] = None,
        benchmark_evidence_bundle: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        return self.run_full_pipeline(
            hypothesis=hypothesis,
            domain=domain,
            user_goal=user_goal,
            skip_execution=skip_execution,
            approval_callback=approval_callback,
            resume_from=resume_from,
            start_stage=start_stage,
            sandbox_mode=sandbox_mode,
            stage_policy=stage_policy,
            follow_up_context=follow_up_context,
            benchmark_evidence_bundle=benchmark_evidence_bundle,
        )

    def prepare_discovery_experiment(
        self,
        *,
        hypothesis: str,
        domain: str = "protein_structure",
        user_goal: str = "",
        approval_callback: Optional[Callable[[str], bool]] = None,
        resume_from: Optional[str] = None,
        start_stage: Optional[str] = None,
        sandbox_mode: str = "new",
        stage_policy: Optional[dict[str, Any]] = None,
        follow_up_context: Optional[dict[str, Any]] = None,
        benchmark_evidence_bundle: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        return self.run_full_pipeline(
            hypothesis=hypothesis,
            domain=domain,
            user_goal=user_goal,
            skip_execution=True,
            approval_callback=approval_callback,
            resume_from=resume_from,
            start_stage=start_stage,
            sandbox_mode=sandbox_mode,
            stage_policy=stage_policy,
            follow_up_context=follow_up_context,
            benchmark_evidence_bundle=benchmark_evidence_bundle,
        )

    def build_discovery_result_view(
        self,
        experiment_results: Any,
    ) -> dict[str, Any]:
        results = experiment_results if isinstance(experiment_results, dict) else {}
        stages = (
            results.get("stages", {})
            if isinstance(results.get("stages", {}), dict)
            else {}
        )
        execution_stage = (
            stages.get("execution", {})
            if isinstance(stages.get("execution", {}), dict)
            else {}
        )
        artifact_info = (
            execution_stage.get("artifacts", {})
            if isinstance(execution_stage.get("artifacts", {}), dict)
            else {}
        )
        artifact_metrics = (
            artifact_info.get("metrics", {})
            if isinstance(artifact_info.get("metrics", {}), dict)
            else {}
        )
        artifact_validation = (
            execution_stage.get("artifact_validation", {})
            if isinstance(execution_stage.get("artifact_validation", {}), dict)
            else {}
        )
        host_status = (
            execution_stage.get("host_status", {})
            if isinstance(execution_stage.get("host_status", {}), dict)
            else {}
        )
        experiment_state = (
            results.get("experiment_state", {})
            if isinstance(results.get("experiment_state", {}), dict)
            else {}
        )
        stage_snapshot = (
            results.get("stage_snapshot", {})
            if isinstance(results.get("stage_snapshot", {}), dict)
            else {}
        )
        stage_snapshot_consistency = (
            results.get("stage_snapshot_consistency", {})
            if isinstance(results.get("stage_snapshot_consistency", {}), dict)
            else {}
        )
        supervision_state = (
            execution_stage.get("supervision_state", {})
            if isinstance(execution_stage.get("supervision_state", {}), dict)
            else {}
        )
        effective_stage_policy = (
            supervision_state.get("stage_policy", {})
            if isinstance(supervision_state.get("stage_policy", {}), dict)
            else {}
        )
        canonical_stage_source = str(
            execution_stage.get("canonical_stage_source", "") or ""
        )
        key_findings = (
            results.get("key_findings", [])
            if isinstance(results.get("key_findings", []), list)
            else []
        )
        performance_report = str(stages.get("performance_report", "N/A") or "N/A")
        final_closure = (
            results.get("final_closure", {})
            if isinstance(results.get("final_closure", {}), dict)
            else (
                execution_stage.get("final_closure", {})
                if isinstance(execution_stage.get("final_closure", {}), dict)
                else {}
            )
        )
        stage_loop = (
            results.get("stage_loop", {})
            if isinstance(results.get("stage_loop", {}), dict)
            else {}
        )

        return {
            "experiment_results": results,
            "stages": stages,
            "execution_stage": execution_stage,
            "artifact_info": artifact_info,
            "artifact_metrics": artifact_metrics,
            "artifact_validation": artifact_validation,
            "host_status": host_status,
            "experiment_state": experiment_state,
            "stage_snapshot": stage_snapshot,
            "stage_snapshot_consistency": stage_snapshot_consistency,
            "supervision_state": supervision_state,
            "effective_stage_policy": effective_stage_policy,
            "canonical_stage_source": canonical_stage_source,
            "key_findings": [str(item) for item in key_findings if str(item).strip()],
            "performance_report": performance_report,
            "final_closure": final_closure,
            "stage_loop": stage_loop,
        }

    def build_discovery_publication_view(
        self,
        experiment_results: Any,
        final_objective_summary: Any,
    ) -> dict[str, Any]:
        result_view = self.build_discovery_result_view(experiment_results)
        summary = (
            final_objective_summary
            if isinstance(final_objective_summary, dict)
            else {}
        )
        gate_decision = str(summary.get("gate_decision", "unknown") or "unknown")
        final_objective_status = str(
            summary.get("final_objective_status", "unknown") or "unknown"
        )
        paper_readiness = (
            summary.get("paper_readiness", {})
            if isinstance(summary.get("paper_readiness", {}), dict)
            else {}
        )
        paper_gate_mode = str(
            paper_readiness.get("paper_gate_mode", "strict") or "strict"
        ).strip() or "strict"
        paper_gate_ignored_blockers = (
            paper_readiness.get("ignored_blocking_issues", [])
            if isinstance(paper_readiness.get("ignored_blocking_issues", []), list)
            else []
        )
        stage_snapshot, experiment_state = self._extract_stage_views_from_mapping(
            result_view
        )
        stage_loop = self._extract_stage_loop_from_mapping(result_view)
        state_aware_route = str(
            summary.get("state_aware_route", "generic_objective_route")
            or "generic_objective_route"
        )
        requires_stage_contract_completion = bool(
            summary.get("requires_stage_contract_completion", False)
        )
        current_stage = (
            self._resolve_current_stage_from_host_truth(
                stage_snapshot=stage_snapshot,
                experiment_state=experiment_state,
                stage_loop=stage_loop,
            )
            or "unknown"
        )
        follow_up_experiment_plan = self._reconcile_follow_up_experiment_plan_with_host_truth(
            plan=(
                summary.get("follow_up_experiment_plan", {})
                if isinstance(summary.get("follow_up_experiment_plan", {}), dict)
                else {}
            ),
            experiment_id=str(
                result_view.get("experiment_results", {}).get("experiment_id", "")
                if isinstance(result_view.get("experiment_results", {}), dict)
                else ""
            ).strip(),
            current_stage=current_stage,
            preferred_action=summary.get("recommended_next_action", ""),
            experiment_state=experiment_state,
            stage_snapshot=stage_snapshot,
            stage_loop=stage_loop,
            state_aware_route=state_aware_route,
            requires_stage_contract_retry=requires_stage_contract_completion,
        )
        recommended_next_action = str(
            follow_up_experiment_plan.get("recommended_next_action", "")
            or self._resolve_stage_action_preferring_host_truth(
                preferred_action=summary.get("recommended_next_action", ""),
                experiment_state=experiment_state,
                stage_snapshot=stage_snapshot,
                stage_loop=stage_loop,
            )
            or ""
        ).strip()
        requires_stage_contract_retry = requires_stage_contract_completion
        status_code = (
            "STAGE_CONTRACT_INCOMPLETE"
            if requires_stage_contract_completion
            else final_objective_status.upper()
        )
        return {
            "result_view": result_view,
            "final_objective_summary": summary,
            "gate_decision": gate_decision,
            "final_objective_status": final_objective_status,
            "paper_readiness": paper_readiness,
            "paper_gate_mode": paper_gate_mode,
            "paper_gate_ignored_blockers": [
                str(item).strip()
                for item in paper_gate_ignored_blockers
                if str(item).strip()
            ],
            "follow_up_experiment_plan": follow_up_experiment_plan,
            "recommended_next_action": recommended_next_action,
            "state_aware_route": state_aware_route,
            "requires_stage_contract_completion": requires_stage_contract_completion,
            "requires_stage_contract_retry": requires_stage_contract_retry,
            "current_stage": current_stage,
            "stage_loop": stage_loop,
            "terminal_stage_ready": bool(stage_loop.get("terminal_stage_ready", False)),
            "canonical_stage_source": str(
                result_view.get("canonical_stage_source", "") or ""
            ),
            "effective_stage_policy": (
                result_view.get("effective_stage_policy", {})
                if isinstance(result_view.get("effective_stage_policy", {}), dict)
                else {}
            ),
            "final_closure": (
                result_view.get("final_closure", {})
                if isinstance(result_view.get("final_closure", {}), dict)
                else {}
            ),
            "allow_paper": gate_decision == "allow_paper",
            "requires_failure_summary": gate_decision == "failure_summary",
            "status_code": status_code,
        }

    @staticmethod
    def _extract_stage_views_from_mapping(
        payload: Any,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        payload = payload if isinstance(payload, dict) else {}
        execution_stage = (
            payload.get("execution_stage", {})
            if isinstance(payload.get("execution_stage", {}), dict)
            else {}
        )
        if not execution_stage:
            stages = payload.get("stages", {}) if isinstance(payload.get("stages", {}), dict) else {}
            execution_stage = (
                stages.get("execution", {})
                if isinstance(stages.get("execution", {}), dict)
                else {}
            )
        stage_snapshot = (
            payload.get("stage_snapshot", {})
            if isinstance(payload.get("stage_snapshot", {}), dict)
            else {}
        )
        if not stage_snapshot:
            stage_snapshot = (
                execution_stage.get("stage_snapshot", {})
                if isinstance(execution_stage.get("stage_snapshot", {}), dict)
                else (
                    execution_stage.get("experiment_stage_state", {})
                    if isinstance(
                        execution_stage.get("experiment_stage_state", {}),
                        dict,
                    )
                    else {}
                )
            )
        experiment_state = (
            payload.get("experiment_state", {})
            if isinstance(payload.get("experiment_state", {}), dict)
            else {}
        )
        if not experiment_state:
            experiment_state = (
                execution_stage.get("experiment_state", {})
                if isinstance(execution_stage.get("experiment_state", {}), dict)
                else {}
            )
        return stage_snapshot, experiment_state

    @staticmethod
    def _extract_stage_loop_from_mapping(
        payload: Any,
    ) -> dict[str, Any]:
        payload = payload if isinstance(payload, dict) else {}
        stage_loop = (
            payload.get("stage_loop", {})
            if isinstance(payload.get("stage_loop", {}), dict)
            else {}
        )
        if stage_loop:
            return stage_loop
        execution_stage = (
            payload.get("execution_stage", {})
            if isinstance(payload.get("execution_stage", {}), dict)
            else {}
        )
        if not execution_stage:
            stages = payload.get("stages", {}) if isinstance(payload.get("stages", {}), dict) else {}
            execution_stage = (
                stages.get("execution", {})
                if isinstance(stages.get("execution", {}), dict)
                else {}
            )
        return (
            execution_stage.get("stage_loop", {})
            if isinstance(execution_stage.get("stage_loop", {}), dict)
            else {}
        )

    @staticmethod
    def _extract_latest_stage_loop_history_entry(
        stage_loop: Any,
    ) -> dict[str, Any]:
        stage_loop = stage_loop if isinstance(stage_loop, dict) else {}
        history = (
            stage_loop.get("history", [])
            if isinstance(stage_loop.get("history", []), list)
            else []
        )
        for item in reversed(history):
            if isinstance(item, dict):
                return item
        return {}

    @classmethod
    def _resolve_current_stage_from_host_truth(
        cls,
        *,
        stage_snapshot: Any = None,
        experiment_state: Any = None,
        stage_loop: Any = None,
    ) -> str:
        stage_snapshot = stage_snapshot if isinstance(stage_snapshot, dict) else {}
        experiment_state = experiment_state if isinstance(experiment_state, dict) else {}
        for candidate in (
            stage_snapshot.get("current_stage", ""),
            experiment_state.get("current_stage", ""),
        ):
            normalized = str(candidate or "").strip()
            if normalized:
                return normalized
        return cls._extract_experiment_substage_name(
            cls._extract_latest_stage_loop_history_entry(stage_loop),
            "current_stage",
        )

    @classmethod
    def _resolve_stage_action_from_stage_loop(
        cls,
        stage_loop: Any,
    ) -> str:
        latest_entry = cls._extract_latest_stage_loop_history_entry(stage_loop)
        return str(
            latest_entry.get("host_next_action", "")
            or latest_entry.get("next_action", "")
            or ""
        ).strip()

    @staticmethod
    def _resolve_host_owned_stage_action(
        *,
        preferred_action: Any = "",
        experiment_state: Any = None,
        stage_snapshot: Any = None,
        stage_loop: Any = None,
    ) -> str:
        experiment_state = experiment_state if isinstance(experiment_state, dict) else {}
        stage_snapshot = stage_snapshot if isinstance(stage_snapshot, dict) else {}
        stage_loop_action = ExperimentCoordinator._resolve_stage_action_from_stage_loop(
            stage_loop
        )
        for candidate in (
            preferred_action,
            experiment_state.get("next_recommended_action", ""),
            stage_snapshot.get("next_action", ""),
            stage_snapshot.get("next_recommended_action", ""),
            stage_loop_action,
        ):
            normalized = str(candidate or "").strip()
            if normalized:
                return normalized
        return ""

    @classmethod
    def _resolve_stage_action_preferring_host_truth(
        cls,
        *,
        preferred_action: Any = "",
        experiment_state: Any = None,
        stage_snapshot: Any = None,
        stage_loop: Any = None,
    ) -> str:
        experiment_state = experiment_state if isinstance(experiment_state, dict) else {}
        stage_snapshot = stage_snapshot if isinstance(stage_snapshot, dict) else {}
        host_owned_action = cls._resolve_host_owned_stage_action(
            preferred_action="",
            experiment_state=experiment_state,
            stage_snapshot=stage_snapshot,
            stage_loop=stage_loop,
        )
        if host_owned_action:
            return host_owned_action
        return str(preferred_action or "").strip()

    @classmethod
    def _reconcile_follow_up_experiment_plan_with_host_truth(
        cls,
        *,
        plan: Any,
        experiment_id: str,
        current_stage: str,
        preferred_action: Any = "",
        experiment_state: Any = None,
        stage_snapshot: Any = None,
        stage_loop: Any = None,
        state_aware_route: str,
        requires_stage_contract_retry: bool,
    ) -> dict[str, Any]:
        stage_snapshot = stage_snapshot if isinstance(stage_snapshot, dict) else {}
        experiment_state = experiment_state if isinstance(experiment_state, dict) else {}
        stage_loop = stage_loop if isinstance(stage_loop, dict) else {}
        resolved_current_stage = cls._resolve_current_stage_from_host_truth(
            stage_snapshot=stage_snapshot,
            experiment_state=experiment_state,
            stage_loop=stage_loop,
        ) or str(current_stage or "").strip()
        reconciled_plan = dict(plan) if isinstance(plan, dict) else {}
        resolved_action = cls._resolve_stage_action_preferring_host_truth(
            preferred_action=(
                preferred_action
                or reconciled_plan.get("recommended_next_action", "")
                or reconciled_plan.get("reason", "")
            ),
            experiment_state=experiment_state,
            stage_snapshot=stage_snapshot,
            stage_loop=stage_loop,
        )
        stale_start_stage = normalize_stage(reconciled_plan.get("start_stage", ""))
        if (
            resolved_current_stage
            and stale_start_stage
            and stale_start_stage != normalize_stage(resolved_current_stage)
        ):
            reconciled_plan.pop("start_stage", None)
        if resolved_action:
            reconciled_plan["recommended_next_action"] = resolved_action
            reconciled_plan["reason"] = resolved_action
        return cls._normalize_follow_up_experiment_plan(
            plan=reconciled_plan,
            experiment_id=experiment_id,
            current_stage=resolved_current_stage,
            recommended_next_action=resolved_action,
            state_aware_route=state_aware_route,
            requires_stage_contract_retry=requires_stage_contract_retry,
        )

    @classmethod
    def _normalize_follow_up_experiment_plan(
        cls,
        *,
        plan: Any,
        experiment_id: str,
        current_stage: str,
        recommended_next_action: str,
        state_aware_route: str,
        requires_stage_contract_retry: bool,
    ) -> dict[str, Any]:
        normalized_plan = dict(plan) if isinstance(plan, dict) else {}
        if not normalized_plan and not requires_stage_contract_retry:
            return {}

        resolved_action = str(
            normalized_plan.get("recommended_next_action", "") or recommended_next_action or ""
        ).strip()
        if not normalized_plan and not resolved_action:
            return {}

        resolved_current_stage = str(current_stage or "").strip()
        resolved_start_stage = str(
            normalized_plan.get("start_stage", "") or ""
        ).strip()
        if not resolved_start_stage:
            resolved_start_stage = cls.resolve_follow_up_start_stage(
                recommended_next_action=resolved_action,
                current_stage=resolved_current_stage,
            )

        resolved_plan = dict(normalized_plan)
        resolved_plan["plan_type"] = str(
            resolved_plan.get("plan_type", "") or "resume_stage_contract_retry"
        ).strip()
        resolved_plan["resume_from"] = str(
            resolved_plan.get("resume_from", "") or experiment_id or ""
        ).strip()
        resolved_plan["follow_up_intent"] = str(
            resolved_plan.get("follow_up_intent", "") or "resume_stage_contract_retry"
        ).strip()
        resolved_plan["start_stage"] = resolved_start_stage
        resolved_plan["sandbox_mode"] = str(
            resolved_plan.get("sandbox_mode", "") or "new"
        ).strip()
        resolved_plan["recommended_next_action"] = resolved_action
        resolved_plan["state_aware_route"] = str(
            resolved_plan.get("state_aware_route", "") or state_aware_route or ""
        ).strip()
        resolved_plan["reason"] = str(
            resolved_plan.get("reason", "")
            or resolved_action
            or "complete_supervised_stage_contract_before_retry"
        ).strip()
        resolved_plan["reuse_existing_experiment_context"] = bool(
            resolved_plan.get("reuse_existing_experiment_context", bool(experiment_id))
        )
        return resolved_plan

    @classmethod
    def _normalize_entry_snapshot_resume_context(
        cls,
        *,
        resume_context: Any,
        follow_up_experiment_plan: dict[str, Any],
        stage_snapshot: dict[str, Any],
        experiment_state: dict[str, Any],
        state_aware_route: str,
    ) -> dict[str, Any]:
        normalized_resume_context = (
            dict(resume_context) if isinstance(resume_context, dict) else {}
        )
        stage_loop = (
            normalized_resume_context.get("follow_up_context", {}).get("stage_loop", {})
            if isinstance(normalized_resume_context.get("follow_up_context", {}), dict)
            and isinstance(
                normalized_resume_context.get("follow_up_context", {}).get(
                    "stage_loop",
                    {},
                ),
                dict,
            )
            else {}
        )
        recommended_next_action = cls._resolve_stage_action_preferring_host_truth(
            preferred_action=follow_up_experiment_plan.get("recommended_next_action", "")
            or normalized_resume_context.get("recommended_next_action", ""),
            experiment_state=experiment_state,
            stage_snapshot=stage_snapshot,
            stage_loop=stage_loop,
        )
        follow_up_intent = str(
            normalized_resume_context.get("follow_up_intent", "")
            or follow_up_experiment_plan.get("follow_up_intent", "")
            or follow_up_experiment_plan.get("plan_type", "")
            or ""
        ).strip()
        requested_stage = str(
            normalized_resume_context.get("requested_stage", "")
            or stage_snapshot.get("current_stage", "")
            or experiment_state.get("current_stage", "")
            or cls._resolve_current_stage_from_host_truth(
                stage_snapshot=stage_snapshot,
                experiment_state=experiment_state,
                stage_loop=stage_loop,
            )
            or ""
        ).strip()
        normalized_resume_context["requested_stage"] = requested_stage
        normalized_resume_context["follow_up_intent"] = follow_up_intent
        normalized_resume_context["recommended_next_action"] = recommended_next_action
        normalized_resume_context["state_aware_route"] = str(
            normalized_resume_context.get("state_aware_route", "")
            or follow_up_experiment_plan.get("state_aware_route", "")
            or state_aware_route
            or ""
        ).strip()
        return normalized_resume_context

    def get_host_status_index_path(self) -> str:
        return self._experiment_agent.get_host_status_index_path()

    def inspect_session_strategy(
        self,
        *,
        hypothesis: str,
        domain: str = "protein_structure",
        resume_from: Optional[str] = None,
    ) -> dict[str, Any]:
        return self._experiment_agent.inspect_session_strategy(
            hypothesis=hypothesis,
            domain=domain,
            resume_from=resume_from,
        )

    @staticmethod
    def extract_follow_up_experiment_plan(
        checkpoint_data: Any,
    ) -> dict[str, Any]:
        checkpoint_data = checkpoint_data if isinstance(checkpoint_data, dict) else {}
        payload = (
            checkpoint_data.get("data", {})
            if isinstance(checkpoint_data.get("data", {}), dict)
            else {}
        )
        experiment_entry_snapshot = (
            payload.get("experiment_entry_snapshot", {})
            if isinstance(payload.get("experiment_entry_snapshot", {}), dict)
            else {}
        )
        entry_snapshot_resume_context = (
            experiment_entry_snapshot.get("resume_context", {})
            if isinstance(experiment_entry_snapshot.get("resume_context", {}), dict)
            else {}
        )
        stage_loop = ExperimentCoordinator._extract_stage_loop_from_mapping(payload)
        plan = (
            payload.get("follow_up_experiment_plan", {})
            if isinstance(payload.get("follow_up_experiment_plan", {}), dict)
            else {}
        )
        entry_snapshot_plan = (
            experiment_entry_snapshot.get("follow_up_experiment_plan", {})
            if isinstance(
                experiment_entry_snapshot.get("follow_up_experiment_plan", {}),
                dict,
            )
            else {}
        )

        final_objective_summary = (
            payload.get("final_objective_summary", {})
            if isinstance(payload.get("final_objective_summary", {}), dict)
            else {}
        )
        stage_snapshot, experiment_state = ExperimentCoordinator._extract_stage_views_from_mapping(
            payload
        )
        if not stage_snapshot and not experiment_state:
            stage_snapshot, experiment_state = (
                ExperimentCoordinator._extract_stage_views_from_mapping(
                    experiment_entry_snapshot
                )
        )
        if not stage_loop:
            stage_loop = ExperimentCoordinator._extract_stage_loop_from_mapping(
                experiment_entry_snapshot
            )
        selected_plan = plan if plan else entry_snapshot_plan
        return ExperimentCoordinator._reconcile_follow_up_experiment_plan_with_host_truth(
            plan=selected_plan,
            experiment_id=str(
                checkpoint_data.get("experiment_id", "") or payload.get("experiment_id", "") or ""
            ).strip(),
            current_stage=ExperimentCoordinator._resolve_current_stage_from_host_truth(
                stage_snapshot=stage_snapshot,
                experiment_state=experiment_state,
                stage_loop=stage_loop,
            ),
            preferred_action=(
                final_objective_summary.get("recommended_next_action", "")
                or experiment_entry_snapshot.get("recommended_next_action", "")
                or entry_snapshot_resume_context.get("recommended_next_action", "")
            ),
            experiment_state=experiment_state,
            stage_snapshot=stage_snapshot,
            stage_loop=stage_loop,
            state_aware_route=str(
                final_objective_summary.get("state_aware_route", "")
                or experiment_entry_snapshot.get("state_aware_route", "")
                or entry_snapshot_resume_context.get("state_aware_route", "")
                or ""
            ).strip(),
            requires_stage_contract_retry=bool(
                final_objective_summary.get("requires_stage_contract_completion", False)
                or experiment_entry_snapshot.get("requires_stage_contract_retry", False)
                or str(
                    entry_snapshot_resume_context.get("follow_up_intent", "") or ""
                ).strip()
                == "resume_stage_contract_retry"
            ),
        )

    @staticmethod
    def extract_checkpoint_benchmark_evidence_bundle(
        checkpoint_data: Any,
    ) -> dict[str, Any]:
        checkpoint_data = checkpoint_data if isinstance(checkpoint_data, dict) else {}
        payload = (
            checkpoint_data.get("data", {})
            if isinstance(checkpoint_data.get("data", {}), dict)
            else {}
        )
        stages = payload.get("stages", {}) if isinstance(payload.get("stages", {}), dict) else {}
        execution_stage = (
            stages.get("execution", {})
            if isinstance(stages.get("execution", {}), dict)
            else {}
        )
        literature_stage = (
            stages.get("literature", {})
            if isinstance(stages.get("literature", {}), dict)
            else {}
        )

        for source in (
            payload.get("benchmark_evidence_bundle"),
            execution_stage.get("benchmark_evidence_bundle"),
            literature_stage.get("benchmark_evidence_bundle"),
        ):
            if isinstance(source, dict) and source:
                return normalize_benchmark_evidence_bundle_payload(source)

        return {}

    @staticmethod
    def backfill_checkpoint_benchmark_evidence_bundle(
        checkpoint_data: Any,
    ) -> dict[str, Any]:
        checkpoint_data = checkpoint_data if isinstance(checkpoint_data, dict) else {}
        payload = (
            checkpoint_data.get("data", {})
            if isinstance(checkpoint_data.get("data", {}), dict)
            else {}
        )
        stages = payload.get("stages", {}) if isinstance(payload.get("stages", {}), dict) else {}
        literature_stage = (
            stages.get("literature", {})
            if isinstance(stages.get("literature", {}), dict)
            else {}
        )
        if not literature_stage:
            return {}

        try:
            benchmark_protocol = normalize_benchmark_protocol_payload(
                literature_stage.get("benchmark_protocol")
            )
        except Exception:
            return {}

        extraction_db = (
            literature_stage.get("extraction_db", {})
            if isinstance(literature_stage.get("extraction_db", {}), dict)
            else {}
        )
        literature_review = str(literature_stage.get("review", "") or "").strip()
        candidates = search_wizwand_benchmark_candidates(
            user_goal=str(payload.get("user_goal", "") or "").strip(),
            domain=str(payload.get("domain", "") or benchmark_protocol.get("domain", "") or "").strip(),
            benchmark_protocol=benchmark_protocol,
            literature_review=literature_review,
            extraction_db=extraction_db,
        )
        if not candidates:
            return {}
        return resolve_benchmark_evidence(
            benchmark_protocol,
            candidates=candidates,
        )

    def resolve_follow_up_resume_policy(
        self,
        *,
        checkpoint_data: Any,
        explicit_start_stage: Optional[str] = None,
    ) -> dict[str, Any]:
        follow_up_plan = self.extract_follow_up_experiment_plan(checkpoint_data)
        benchmark_evidence_bundle = self.extract_checkpoint_benchmark_evidence_bundle(
            checkpoint_data
        )
        current_resolution_status = str(
            benchmark_evidence_bundle.get("resolution_status", "") or ""
        ).strip()
        if not benchmark_evidence_bundle or current_resolution_status == "unresolved":
            backfilled_bundle = self.backfill_checkpoint_benchmark_evidence_bundle(
                checkpoint_data
            )
            if isinstance(backfilled_bundle, dict) and backfilled_bundle:
                backfilled_resolution_status = str(
                    backfilled_bundle.get("resolution_status", "") or ""
                ).strip()
                if backfilled_resolution_status and backfilled_resolution_status != "unresolved":
                    benchmark_evidence_bundle = backfilled_bundle
        checkpoint_data = checkpoint_data if isinstance(checkpoint_data, dict) else {}
        payload = (
            checkpoint_data.get("data", {})
            if isinstance(checkpoint_data.get("data", {}), dict)
            else {}
        )
        experiment_id = str(
            checkpoint_data.get("experiment_id", "") or payload.get("experiment_id", "") or ""
        ).strip()
        latest_stage_snapshot: dict[str, Any] = {}
        latest_experiment_state: dict[str, Any] = {}
        latest_stage_loop: dict[str, Any] = {}
        if experiment_id:
            (
                latest_stage_snapshot,
                latest_experiment_state,
                latest_stage_loop,
            ) = self._load_latest_host_stage_truth_for_experiment(experiment_id)
        latest_host_current_stage = self._resolve_current_stage_from_host_truth(
            stage_snapshot=latest_stage_snapshot,
            experiment_state=latest_experiment_state,
            stage_loop=latest_stage_loop,
        )
        latest_host_next_action = self._resolve_stage_action_preferring_host_truth(
            preferred_action=follow_up_plan.get("recommended_next_action", ""),
            experiment_state=latest_experiment_state,
            stage_snapshot=latest_stage_snapshot,
            stage_loop=latest_stage_loop,
        )
        if latest_host_current_stage or latest_host_next_action:
            reconciled_follow_up_plan = dict(follow_up_plan)
            stale_start_stage = normalize_stage(
                reconciled_follow_up_plan.get("start_stage", "")
            )
            if latest_host_current_stage and stale_start_stage != normalize_stage(
                latest_host_current_stage
            ):
                reconciled_follow_up_plan.pop("start_stage", None)
            if latest_host_next_action:
                reconciled_follow_up_plan["recommended_next_action"] = latest_host_next_action
                reconciled_follow_up_plan["reason"] = latest_host_next_action
            follow_up_plan = self._normalize_follow_up_experiment_plan(
                plan=reconciled_follow_up_plan,
                experiment_id=experiment_id,
                current_stage=latest_host_current_stage
                or normalize_stage(follow_up_plan.get("start_stage"))
                or "",
                recommended_next_action=latest_host_next_action,
                state_aware_route=str(
                    follow_up_plan.get("state_aware_route", "") or ""
                ).strip(),
                requires_stage_contract_retry=bool(reconciled_follow_up_plan),
            )
        effective_start_stage = normalize_stage(explicit_start_stage)
        follow_up_start_stage = normalize_stage(follow_up_plan.get("start_stage"))
        inferred_resume_stage = self._infer_resume_stage_from_checkpoint(checkpoint_data)
        if effective_start_stage in {"experiment", "paper"}:
            effective_start_stage = (
                follow_up_start_stage or inferred_resume_stage or effective_start_stage
            )
        elif not effective_start_stage:
            effective_start_stage = follow_up_start_stage or inferred_resume_stage
        boundary_checkpoint_data: dict[str, Any] = {}
        if experiment_id and effective_start_stage in EXPERIMENT_SUBSTAGE_ORDER:
            boundary_checkpoint_data = (
                self._load_latest_stage_boundary_snapshot_for_experiment(
                    experiment_id,
                    effective_start_stage,
                )
            )
            if boundary_checkpoint_data:
                follow_up_plan = self._extract_authoritative_follow_up_plan_from_checkpoint(
                    boundary_checkpoint_data,
                    fallback_stage=effective_start_stage,
                )
                boundary_benchmark_evidence_bundle = (
                    self.extract_checkpoint_benchmark_evidence_bundle(
                        boundary_checkpoint_data
                    )
                )
                if (
                    isinstance(boundary_benchmark_evidence_bundle, dict)
                    and boundary_benchmark_evidence_bundle
                ):
                    benchmark_evidence_bundle = boundary_benchmark_evidence_bundle
        preferred_mode = str(
            follow_up_plan.get("sandbox_mode", "") or ""
        ).strip().lower()
        return {
            "follow_up_experiment_plan": follow_up_plan,
            "benchmark_evidence_bundle": benchmark_evidence_bundle,
            "effective_start_stage": effective_start_stage,
            "preferred_mode": preferred_mode,
            "resume_reason": str(follow_up_plan.get("reason", "") or "").strip(),
            "resume_checkpoint_data": boundary_checkpoint_data,
        }

    def _load_latest_host_stage_truth_for_experiment(
        self,
        experiment_id: str,
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        experiment_id = str(experiment_id or "").strip()
        if not experiment_id or "_experiment_agent" not in self.__dict__:
            return {}, {}, {}

        for snapshot_payload in filter(
            None,
            (
                self._load_latest_host_status_for_experiment(experiment_id),
                self._load_latest_stage_snapshot_for_experiment(experiment_id),
            ),
        ):
            payload = (
                snapshot_payload.get("data", {})
                if isinstance(snapshot_payload.get("data", {}), dict)
                else {}
            )
            stage_snapshot, experiment_state = self._extract_stage_views_from_mapping(
                snapshot_payload
            )
            if not stage_snapshot and not experiment_state and payload:
                stage_snapshot, experiment_state = self._extract_stage_views_from_mapping(
                    payload
                )
            stage_loop = self._extract_stage_loop_from_mapping(snapshot_payload)
            if not stage_loop and payload:
                stage_loop = self._extract_stage_loop_from_mapping(payload)
            if stage_snapshot or experiment_state or stage_loop:
                return stage_snapshot, experiment_state, stage_loop
        return {}, {}, {}

    def _infer_resume_stage_from_checkpoint(self, checkpoint_data: Any) -> str:
        checkpoint_data = checkpoint_data if isinstance(checkpoint_data, dict) else {}
        payload = (
            checkpoint_data.get("data", {})
            if isinstance(checkpoint_data.get("data", {}), dict)
            else {}
        )
        payload_stage_snapshot, payload_experiment_state = (
            self._extract_stage_views_from_mapping(payload)
        )
        checkpoint_status = str(
            payload.get("experiment_checkpoint_status", "") or ""
        ).strip()

        for container in (
            payload.get("stage_snapshot", {}),
            payload_stage_snapshot,
            payload.get("experiment_state", {}),
            payload_experiment_state,
            payload.get("supervision_decision", {}),
        ):
            stage_name = self._extract_experiment_substage_name(container, "current_stage")
            if stage_name:
                return stage_name

        for stage_loop in (
            self._extract_stage_loop_from_mapping(payload),
            self._extract_stage_loop_from_mapping(
                payload.get("experiment_entry_snapshot", {})
            ),
        ):
            stage_name = self._extract_experiment_substage_name(
                self._extract_latest_stage_loop_history_entry(stage_loop),
                "current_stage",
            )
            if stage_name:
                return stage_name

        experiment_id = str(
            checkpoint_data.get("experiment_id", "") or payload.get("experiment_id", "") or ""
        ).strip()
        if experiment_id:
            for snapshot_payload in filter(
                None,
                (
                    self._load_latest_host_status_for_experiment(experiment_id),
                    self._load_latest_stage_snapshot_for_experiment(experiment_id),
                ),
            ):
                snapshot_data = (
                    snapshot_payload.get("data", {})
                    if isinstance(snapshot_payload.get("data", {}), dict)
                    else {}
                )
                for container, key in (
                    (snapshot_payload.get("stage_snapshot", {}), "current_stage"),
                    (snapshot_payload.get("experiment_state", {}), "current_stage"),
                    (snapshot_data.get("stage_snapshot", {}), "current_stage"),
                    (snapshot_data.get("experiment_state", {}), "current_stage"),
                    (snapshot_data.get("supervision_decision", {}), "current_stage"),
                    (snapshot_payload, "current_stage"),
                    (
                        extract_execution_input_package(snapshot_data),
                        "current_stage",
                    ),
                    (snapshot_data.get("resume_context", {}), "requested_stage"),
                ):
                    stage_name = self._extract_experiment_substage_name(container, key)
                    if stage_name:
                        return stage_name

        if checkpoint_status != "pre_execution_snapshot":
            for container, key in (
                (extract_execution_input_package(payload), "current_stage"),
                (payload.get("resume_context", {}), "requested_stage"),
            ):
                stage_name = self._extract_experiment_substage_name(container, key)
                if stage_name:
                    return stage_name
        return ""

    @staticmethod
    def _extract_experiment_substage_name(
        payload: Any,
        key: str,
    ) -> str:
        if not isinstance(payload, dict):
            return ""
        stage_name = normalize_stage(payload.get(key))
        if stage_name in EXPERIMENT_SUBSTAGE_ORDER:
            return stage_name
        return ""

    def _load_latest_host_status_for_experiment(
        self,
        experiment_id: str,
    ) -> dict[str, Any]:
        status_index_path = Path(self.get_host_status_index_path())
        try:
            latest_status = json.loads(status_index_path.read_text(encoding="utf-8"))
        except Exception:
            return {}
        if not isinstance(latest_status, dict):
            return {}
        checkpoint_experiment_id = str(
            latest_status.get("checkpoint_experiment_id", "") or ""
        ).strip()
        if checkpoint_experiment_id != str(experiment_id or "").strip():
            return {}
        return latest_status

    def _load_latest_stage_snapshot_for_experiment(
        self,
        experiment_id: str,
    ) -> dict[str, Any]:
        experiment_id = str(experiment_id or "").strip()
        if not experiment_id:
            return {}

        experiment_agent = self.__dict__.get("_experiment_agent")
        project_root = getattr(experiment_agent, "project_root", None)
        if not isinstance(project_root, Path):
            return {}

        history_dir = project_root / "experiment_checkpoints" / "_experiment_stage_history"
        if not history_dir.exists():
            return {}

        snapshots = sorted(
            history_dir.glob(f"{experiment_id}__*.json"),
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )
        for snapshot_path in snapshots:
            try:
                payload = json.loads(snapshot_path.read_text(encoding="utf-8"))
            except Exception:
                continue
            if isinstance(payload, dict):
                return payload
        return {}

    def _load_latest_stage_boundary_snapshot_for_experiment(
        self,
        experiment_id: str,
        target_stage: str,
    ) -> dict[str, Any]:
        experiment_id = str(experiment_id or "").strip()
        normalized_target_stage = normalize_stage(target_stage) or str(
            target_stage or ""
        ).strip()
        if not experiment_id or not normalized_target_stage:
            return {}

        experiment_agent = self.__dict__.get("_experiment_agent")
        project_root = getattr(experiment_agent, "project_root", None)
        if not isinstance(project_root, Path):
            return {}

        history_dir = project_root / "experiment_checkpoints" / "_experiment_stage_history"
        if not history_dir.exists():
            return {}

        snapshots = sorted(
            history_dir.glob(f"{experiment_id}__*.json"),
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )
        for snapshot_path in snapshots:
            try:
                payload = json.loads(snapshot_path.read_text(encoding="utf-8"))
            except Exception:
                continue
            if not isinstance(payload, dict):
                continue
            data = (
                payload.get("data", {})
                if isinstance(payload.get("data", {}), dict)
                else {}
            )
            if (
                str(data.get("experiment_checkpoint_status", "") or "").strip()
                != "stage_boundary_snapshot"
            ):
                continue
            boundary_stage = (
                normalize_stage(data.get("stage_boundary_target_stage", ""))
                or self._extract_experiment_substage_name(
                    data.get("stage_snapshot", {}),
                    "current_stage",
                )
                or self._extract_experiment_substage_name(
                    data.get("resume_context", {}),
                    "requested_stage",
                )
            )
            if boundary_stage == normalized_target_stage:
                return payload
        return {}

    @classmethod
    def _extract_authoritative_follow_up_plan_from_checkpoint(
        cls,
        checkpoint_data: Any,
        *,
        fallback_stage: str,
    ) -> dict[str, Any]:
        checkpoint_data = checkpoint_data if isinstance(checkpoint_data, dict) else {}
        payload = (
            checkpoint_data.get("data", {})
            if isinstance(checkpoint_data.get("data", {}), dict)
            else {}
        )
        experiment_entry_snapshot = (
            payload.get("experiment_entry_snapshot", {})
            if isinstance(payload.get("experiment_entry_snapshot", {}), dict)
            else {}
        )
        selected_plan = (
            payload.get("follow_up_experiment_plan", {})
            if isinstance(payload.get("follow_up_experiment_plan", {}), dict)
            else {}
        )
        if not selected_plan:
            selected_plan = (
                experiment_entry_snapshot.get("follow_up_experiment_plan", {})
                if isinstance(
                    experiment_entry_snapshot.get("follow_up_experiment_plan", {}),
                    dict,
                )
                else {}
            )
        stage_snapshot, experiment_state = cls._extract_stage_views_from_mapping(payload)
        if not stage_snapshot and not experiment_state:
            stage_snapshot, experiment_state = cls._extract_stage_views_from_mapping(
                experiment_entry_snapshot
            )
        stage_loop = cls._extract_stage_loop_from_mapping(payload)
        if not stage_loop:
            stage_loop = cls._extract_stage_loop_from_mapping(experiment_entry_snapshot)
        current_stage = cls._resolve_current_stage_from_host_truth(
            stage_snapshot=stage_snapshot,
            experiment_state=experiment_state,
            stage_loop=stage_loop,
        ) or normalize_stage(fallback_stage) or str(fallback_stage or "").strip()
        recommended_next_action = cls._resolve_stage_action_preferring_host_truth(
            preferred_action=(
                selected_plan.get("recommended_next_action", "")
                if isinstance(selected_plan, dict)
                else ""
            ),
            experiment_state=experiment_state,
            stage_snapshot=stage_snapshot,
            stage_loop=stage_loop,
        )
        state_aware_route = str(
            (
                selected_plan.get("state_aware_route", "")
                if isinstance(selected_plan, dict)
                else ""
            )
            or payload.get("state_aware_route", "")
            or experiment_entry_snapshot.get("state_aware_route", "")
            or ""
        ).strip()
        return cls._normalize_follow_up_experiment_plan(
            plan=selected_plan,
            experiment_id=str(
                checkpoint_data.get("experiment_id", "")
                or payload.get("experiment_id", "")
                or ""
            ).strip(),
            current_stage=current_stage,
            recommended_next_action=recommended_next_action,
            state_aware_route=state_aware_route,
            requires_stage_contract_retry=True,
        )

    @staticmethod
    def resolve_follow_up_start_stage(
        *,
        recommended_next_action: str,
        current_stage: str,
    ) -> str:
        action = str(recommended_next_action or "").strip()
        stage = str(current_stage or "").strip()
        action_to_stage = {
            "obtain_runnable_experiment_signal": "stage1_basic_validation",
            "complete_stage1_basic_validation": "stage1_basic_validation",
            "advance_to_stage2_real_dataset_validation": "stage2_real_dataset_validation",
            "continue_stage2_real_dataset_validation": "stage2_real_dataset_validation",
            "finish_stage2_real_dataset_validation": "stage2_real_dataset_validation",
            "complete_stage2_real_dataset_validation": "stage2_real_dataset_validation",
            "run_parameter_tuning": "stage3_systematic_tuning",
            "continue_stage3_systematic_tuning": "stage3_systematic_tuning",
            "complete_stage3_systematic_tuning": "stage3_systematic_tuning",
            "generate_missing_stage3_artifacts": "stage3_systematic_tuning",
            "record_tuning_history": "stage3_systematic_tuning",
            "persist_best_config": "stage3_systematic_tuning",
            "repair_stage3_baseline_comparison_shape": "stage3_systematic_tuning",
            "finalize_stage3_validation_capture": "stage3_systematic_tuning",
            "compare_against_stage2_baseline": "stage3_systematic_tuning",
            "continue_stage4_research_exploration": "stage4_research_exploration",
            "complete_stage4_research_exploration": "stage4_research_exploration",
            "generate_missing_stage4_artifacts": "stage4_research_exploration",
            "record_exploration_manifest": "stage4_research_exploration",
            "document_novelty_note": "stage4_research_exploration",
            "record_multi_dataset_validation": "stage4_research_exploration",
            "continue_stage5_component_ablation": "stage5_component_ablation",
            "complete_stage5_component_ablation": "stage5_component_ablation",
            "generate_missing_stage5_artifacts": "stage5_component_ablation",
            "record_ablation_table": "stage5_component_ablation",
            "compare_component_contributions": "stage5_component_ablation",
            "record_controlled_fairness_check": "stage5_component_ablation",
            "return_to_execution_fix_chain": "stage1_basic_validation",
        }
        return action_to_stage.get(action, stage or "stage1_basic_validation")

    def build_follow_up_experiment_plan(
        self,
        *,
        publication_view: Any,
        experiment_id: Optional[str],
    ) -> dict[str, Any]:
        publication_view = (
            publication_view if isinstance(publication_view, dict) else {}
        )
        if publication_view.get("allow_paper", False):
            return {}
        if not publication_view.get("requires_stage_contract_retry", False):
            return {}

        current_stage = str(publication_view.get("current_stage", "") or "").strip()
        return self._reconcile_follow_up_experiment_plan_with_host_truth(
            plan=publication_view.get("follow_up_experiment_plan", {}),
            experiment_id=str(experiment_id or "").strip(),
            current_stage=current_stage,
            preferred_action=publication_view.get("recommended_next_action", ""),
            experiment_state=publication_view.get("experiment_state", {}),
            stage_snapshot=publication_view.get("stage_snapshot", {}),
            stage_loop=publication_view.get("stage_loop", {}),
            state_aware_route=str(
                publication_view.get("state_aware_route", "") or ""
            ).strip(),
            requires_stage_contract_retry=True,
        )

    @staticmethod
    def build_experiment_entry_snapshot(
        *,
        experiment_results: Any,
        final_objective_summary: Any | None = None,
    ) -> dict[str, Any]:
        experiment_results = (
            experiment_results if isinstance(experiment_results, dict) else {}
        )
        final_objective_summary = (
            final_objective_summary
            if isinstance(final_objective_summary, dict)
            else {}
        )
        experiment_objective = (
            experiment_results.get("experiment_objective", {})
            if isinstance(experiment_results.get("experiment_objective", {}), dict)
            else {}
        )
        benchmark_evidence_bundle = (
            experiment_results.get("benchmark_evidence_bundle", {})
            if isinstance(experiment_results.get("benchmark_evidence_bundle", {}), dict)
            else {}
        )
        execution_input_package = extract_execution_input_package(
            experiment_results
        )
        resume_context = (
            experiment_results.get("resume_context", {})
            if isinstance(experiment_results.get("resume_context", {}), dict)
            else {}
        )
        stage_snapshot, experiment_state = (
            ExperimentCoordinator._extract_stage_views_from_mapping(experiment_results)
        )
        stage_loop = ExperimentCoordinator._extract_stage_loop_from_mapping(
            experiment_results
        )
        follow_up_experiment_plan = ExperimentCoordinator._reconcile_follow_up_experiment_plan_with_host_truth(
            plan=(
                final_objective_summary.get("follow_up_experiment_plan", {})
                if isinstance(
                    final_objective_summary.get("follow_up_experiment_plan", {}),
                    dict,
                )
                else {}
            ),
            experiment_id=str(experiment_results.get("experiment_id", "") or "").strip(),
            current_stage=ExperimentCoordinator._resolve_current_stage_from_host_truth(
                stage_snapshot=stage_snapshot,
                experiment_state=experiment_state,
                stage_loop=stage_loop,
            ),
            preferred_action=final_objective_summary.get("recommended_next_action", ""),
            experiment_state=experiment_state,
            stage_snapshot=stage_snapshot,
            stage_loop=stage_loop,
            state_aware_route=str(
                final_objective_summary.get("state_aware_route", "") or ""
            ).strip(),
            requires_stage_contract_retry=bool(
                final_objective_summary.get("requires_stage_contract_completion", False)
            ),
        )
        normalized_resume_context = ExperimentCoordinator._normalize_entry_snapshot_resume_context(
            resume_context=resume_context,
            follow_up_experiment_plan=follow_up_experiment_plan,
            stage_snapshot=stage_snapshot,
            experiment_state=experiment_state,
            state_aware_route=str(
                final_objective_summary.get("state_aware_route", "") or ""
            ).strip(),
        )
        sandbox_strategy = (
            experiment_results.get("sandbox_session_strategy", {})
            if isinstance(experiment_results.get("sandbox_session_strategy", {}), dict)
            else {}
        )
        sandbox_mode = str(
            resume_context.get("sandbox_mode", "")
            or (
                execution_input_package.get("resume_context", {})
                if isinstance(execution_input_package.get("resume_context", {}), dict)
                else {}
            ).get("sandbox_mode", "")
            or sandbox_strategy.get("selected_mode", "")
            or ""
        ).strip()
        execution_input_package_fields = build_execution_input_package_mirror(
            execution_input_package
        )

        return {
            "experiment_objective": experiment_objective,
            "benchmark_evidence_bundle": benchmark_evidence_bundle,
            **execution_input_package_fields,
            "resume_context": normalized_resume_context,
            "follow_up_experiment_plan": follow_up_experiment_plan,
            "recommended_next_action": ExperimentCoordinator._resolve_stage_action_preferring_host_truth(
                preferred_action=final_objective_summary.get("recommended_next_action", ""),
                experiment_state=experiment_state,
                stage_snapshot=stage_snapshot,
                stage_loop=stage_loop,
            ),
            "state_aware_route": str(
                final_objective_summary.get("state_aware_route", "") or ""
            ).strip(),
            "requires_stage_contract_retry": bool(
                final_objective_summary.get("requires_stage_contract_completion", False)
            ),
            "stage_snapshot": stage_snapshot,
            "experiment_state": experiment_state,
            "stage_loop": stage_loop,
            "sandbox_mode": sandbox_mode,
            "sandbox_strategy": sandbox_strategy,
        }

    @staticmethod
    def build_experiment_checkpoint_payload(
        *,
        user_goal: str,
        goal: str,
        hypothesis: str,
        experiment_id: str,
        domain: str,
        experiment_results: Any,
        final_objective_summary: Any,
    ) -> dict[str, Any]:
        experiment_results = (
            experiment_results if isinstance(experiment_results, dict) else {}
        )
        final_objective_summary = (
            final_objective_summary
            if isinstance(final_objective_summary, dict)
            else {}
        )
        experiment_entry_snapshot = (
            ExperimentCoordinator.build_experiment_entry_snapshot(
                experiment_results=experiment_results,
                final_objective_summary=final_objective_summary,
            )
        )
        stage_snapshot, experiment_state = (
            ExperimentCoordinator._extract_stage_views_from_mapping(experiment_results)
        )
        stage_loop = ExperimentCoordinator._extract_stage_loop_from_mapping(
            experiment_results
        )
        normalized_follow_up_experiment_plan = ExperimentCoordinator._reconcile_follow_up_experiment_plan_with_host_truth(
            plan=(
                final_objective_summary.get("follow_up_experiment_plan", {})
                if isinstance(
                    final_objective_summary.get("follow_up_experiment_plan", {}),
                    dict,
                )
                else {}
            ),
            experiment_id=str(experiment_id or "").strip(),
            current_stage=ExperimentCoordinator._resolve_current_stage_from_host_truth(
                stage_snapshot=stage_snapshot,
                experiment_state=experiment_state,
                stage_loop=stage_loop,
            ),
            preferred_action=final_objective_summary.get("recommended_next_action", ""),
            experiment_state=experiment_state,
            stage_snapshot=stage_snapshot,
            stage_loop=stage_loop,
            state_aware_route=str(
                final_objective_summary.get("state_aware_route", "") or ""
            ).strip(),
            requires_stage_contract_retry=bool(
                final_objective_summary.get("requires_stage_contract_completion", False)
            ),
        )
        stages = (
            experiment_results.get("stages", {})
            if isinstance(experiment_results.get("stages", {}), dict)
            else {}
        )
        execution_input_package = extract_execution_input_package(
            experiment_results
        )
        execution_input_package_fields = build_execution_input_package_mirror(
            execution_input_package
        )
        return {
            "user_goal": str(user_goal or ""),
            "goal": str(goal or user_goal or ""),
            "hypothesis": str(hypothesis or ""),
            "domain": str(domain or "unknown"),
            "experiment_id": str(experiment_id or ""),
            "stages": stages,
            "benchmark_evidence_bundle": (
                experiment_results.get("benchmark_evidence_bundle", {})
                if isinstance(
                    experiment_results.get("benchmark_evidence_bundle", {}),
                    dict,
                )
                else {}
            ),
            "experiment_objective": (
                experiment_results.get("experiment_objective", {})
                if isinstance(experiment_results.get("experiment_objective", {}), dict)
                else {}
            ),
            **execution_input_package_fields,
            "resume_context": (
                experiment_results.get("resume_context", {})
                if isinstance(experiment_results.get("resume_context", {}), dict)
                else {}
            ),
            "failure_packet": (
                experiment_results.get("failure_packet", {})
                if isinstance(experiment_results.get("failure_packet", {}), dict)
                else {}
            ),
            "key_findings": (
                experiment_results.get("key_findings", [])
                if isinstance(experiment_results.get("key_findings", []), list)
                else []
            ),
            "performance_report": str(stages.get("performance_report", "") or ""),
            "final_objective_summary": final_objective_summary,
            "final_closure": (
                experiment_results.get("final_closure", {})
                if isinstance(experiment_results.get("final_closure", {}), dict)
                else {}
            ),
            "follow_up_experiment_plan": normalized_follow_up_experiment_plan,
            "experiment_entry_snapshot": experiment_entry_snapshot,
            "stage_loop": stage_loop,
        }

    def resolve_sandbox_launch_plan(
        self,
        *,
        hypothesis: str,
        domain: str = "protein_structure",
        resume_from: Optional[str] = None,
        preferred_mode: Optional[str] = None,
        approval_callback: Optional[Callable[[str], bool]] = None,
    ) -> dict[str, Any]:
        sandbox_strategy = self.inspect_session_strategy(
            hypothesis=hypothesis,
            domain=domain,
            resume_from=resume_from,
        )
        preferred_mode = str(preferred_mode or "").strip().lower()
        active_session = (
            sandbox_strategy.get("active_session", {})
            if isinstance(sandbox_strategy.get("active_session", {}), dict)
            else {}
        )
        reuse_available = bool(sandbox_strategy.get("reuse_available", False))
        force_new_required = bool(sandbox_strategy.get("force_new_required", False))

        if force_new_required:
            sandbox_mode = "new"
            strategy_status = "force_new_required"
        elif preferred_mode == "new":
            sandbox_mode = "new"
            strategy_status = "preferred_new"
        elif preferred_mode == "reuse" and reuse_available:
            sandbox_mode = "reuse"
            strategy_status = "reuse_preferred"
        elif reuse_available:
            _ = approval_callback
            sandbox_mode = "new"
            strategy_status = "fresh_default"
        elif active_session:
            sandbox_mode = "new"
            strategy_status = "active_session_not_reusable"
        else:
            sandbox_mode = "new"
            strategy_status = "no_active_session"

        return {
            "sandbox_mode": sandbox_mode,
            "strategy_status": strategy_status,
            "sandbox_strategy": sandbox_strategy,
            "active_session": active_session,
            "preferred_mode": preferred_mode,
            "host_status_index_path": self.get_host_status_index_path(),
        }

    def __getattr__(self, name: str) -> Any:
        agent = self.__dict__.get("_experiment_agent")
        if agent is None:
            raise AttributeError(name)
        return getattr(agent, name)
