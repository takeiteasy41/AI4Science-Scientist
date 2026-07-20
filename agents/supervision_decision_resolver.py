from __future__ import annotations

from typing import Any, Callable

from agents.supervision_state_evidence_rules import (
    RULE_HARD_DECISION_SOURCE,
    build_rule_stage_state,
    resolve_state_evidence_rule,
)
from core.experiment_control_contracts import (
    build_fallback_supervision_decision,
    normalize_supervision_decision,
)
from core.state_evidence import build_state_evidence
from core.supervision_context import SupervisionDecisionContext


FallbackDecisionBuilder = Callable[..., dict[str, Any]]


class SupervisionDecisionResolver:
    """Owner for supervision decision arbitration.

    The resolver owns the shared decision pipeline:
    deterministic fallback decision -> optional instruction enhancement -> hard-rule arbitration.
    """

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
        state_evidence = build_state_evidence(
            stage_state=stage_state if isinstance(stage_state, dict) else {},
            artifact_probe=artifact_probe if isinstance(artifact_probe, dict) else {},
            latest_errors=latest_errors if isinstance(latest_errors, list) else [],
            experiment_state_summary={},
        )
        return self.decide_from_context(
            SupervisionDecisionContext(
                intent=intent,
                stage_state=stage_state,
                artifact_probe=artifact_probe,
                dataset_policy=dataset_policy,
                paper_entry_policy=paper_entry_policy,
                latest_message=latest_message,
                latest_errors=latest_errors,
                fallback_text=fallback_text,
                experiment_state_summary={},
                state_evidence=state_evidence,
            )
        )

    def decide_from_context(
        self,
        context: SupervisionDecisionContext,
    ) -> dict[str, Any]:
        state_evidence = (
            context.state_evidence
            if isinstance(context.state_evidence, dict) and context.state_evidence
            else build_state_evidence(
                stage_state=(
                    context.stage_state if isinstance(context.stage_state, dict) else {}
                ),
                artifact_probe=(
                    context.artifact_probe
                    if isinstance(context.artifact_probe, dict)
                    else {}
                ),
                latest_errors=(
                    context.latest_errors if isinstance(context.latest_errors, list) else []
                ),
                experiment_state_summary=(
                    context.experiment_state_summary
                    if isinstance(context.experiment_state_summary, dict)
                    else {}
                ),
            )
        )
        decision = self._build_base_decision(
            context=context,
        )
        decision = self._apply_instruction_enhancement(
            decision=decision,
            context=context,
            state_evidence=state_evidence,
        )
        return self._apply_state_evidence_rules(
            decision=decision,
            context=context,
            state_evidence=state_evidence,
        )

    def _build_base_decision(
        self,
        *,
        context: SupervisionDecisionContext,
    ) -> dict[str, Any]:
        return self._build_fallback_decision(
            intent=context.intent,
            stage_state=context.stage_state,
            artifact_probe=context.artifact_probe,
            fallback_text=context.fallback_text,
            paper_entry_policy=context.paper_entry_policy,
            latest_errors=context.latest_errors,
        )

    def _apply_instruction_enhancement(
        self,
        *,
        decision: dict[str, Any],
        context: SupervisionDecisionContext,
        state_evidence: dict[str, Any],
    ) -> dict[str, Any]:
        instruction = self._call_state_controller_build_instruction(
            context=context,
            state_evidence=state_evidence,
        )
        if not instruction:
            return decision
        if self._should_reject_instruction_enhancement(
            instruction=instruction,
            context=context,
        ):
            return decision

        normalized_decision = normalize_supervision_decision(
            decision,
            paper_entry_policy=context.paper_entry_policy,
            stage_exit_ready=bool(
                context.stage_state.get("current_stage_exit_ready", False)
            ),
            latest_errors=context.latest_errors,
        )
        evidence = (
            normalized_decision.get("evidence", [])
            if isinstance(normalized_decision.get("evidence", []), list)
            else []
        )
        evidence.append("instruction_enhanced_by_state_controller=true")
        return normalize_supervision_decision(
            {
                **normalized_decision,
                "instruction": instruction,
                "source": "instruction_enhanced_fallback",
                "evidence": evidence,
            },
            fallback=normalized_decision,
            paper_entry_policy=context.paper_entry_policy,
            stage_exit_ready=bool(
                context.stage_state.get("current_stage_exit_ready", False)
            ),
            latest_errors=context.latest_errors,
        )

    @staticmethod
    def _should_reject_instruction_enhancement(
        *,
        instruction: str,
        context: SupervisionDecisionContext,
    ) -> bool:
        normalized_instruction = str(instruction or "").strip()
        if not normalized_instruction:
            return False

        fallback_text = str(context.fallback_text or "").strip().lower()
        if (
            "persisted phase truth repair is required before stage_transition"
            in fallback_text
        ):
            return False

        if str(context.intent or "").strip().lower() != "request_artifacts":
            return False

        lowered = normalized_instruction.lower()
        if any(
            marker in lowered
            for marker in (
                "stage_phase_sequence.json",
                "implementation_review_and_artifact_validation.json",
                "artifact-validation and stage-transition records",
                "artifact_validation and stage_transition records",
                "write the missing artifact-validation",
                "write the missing artifact_validation",
            )
        ):
            return True

        next_action = str(
            (context.stage_state or {}).get("next_action", "") or ""
        ).strip()
        if next_action not in {
            "finalize_stage3_validation_capture",
            "finalize_stage4_validation_capture",
            "finalize_stage5_validation_capture",
        }:
            return False

        if "run_manifest.validation" not in lowered:
            return True
        if "stage_transition" in lowered and any(
            marker in lowered
            for marker in (
                "record ",
                "records",
                "write ",
                "persist ",
                "complete",
                "passed",
            )
        ):
            return True
        return False

    def _apply_state_evidence_rules(
        self,
        *,
        decision: dict[str, Any],
        context: SupervisionDecisionContext,
        state_evidence: dict[str, Any],
    ) -> dict[str, Any]:
        rule = self._resolve_state_evidence_rule(
            context=context,
            state_evidence=state_evidence,
            current_decision=decision,
        )
        if rule is None:
            return decision

        latest_errors = (
            context.latest_errors
            if bool(rule.get("preserve_latest_errors", False))
            else []
        )
        rule_stage_state = build_rule_stage_state(
            stage_state=context.stage_state,
            rule_name=str(rule["name"]),
            state_evidence=state_evidence,
        )
        ruled_decision = self._build_fallback_decision(
            intent=str(rule.get("intent", context.intent) or context.intent),
            stage_state=rule_stage_state,
            artifact_probe=context.artifact_probe,
            fallback_text=str(
                rule.get("fallback_text", context.fallback_text) or context.fallback_text
            ),
            paper_entry_policy=context.paper_entry_policy,
            latest_errors=latest_errors,
        )
        if not isinstance(ruled_decision, dict):
            return decision

        evidence = (
            ruled_decision.get("evidence", [])
            if isinstance(ruled_decision.get("evidence", []), list)
            else []
        )
        base_source = str(decision.get("source", "") or "unknown").strip() or "unknown"
        evidence.append(f"state_evidence_rule={rule['name']}")
        evidence.append(f"base_decision_source={base_source}")
        evidence.append("rule_hard_applied=true")
        forced_updates = (
            rule.get("forced_updates", {})
            if isinstance(rule.get("forced_updates", {}), dict)
            else {}
        )
        return normalize_supervision_decision(
            {
                **ruled_decision,
                **forced_updates,
                "source": RULE_HARD_DECISION_SOURCE,
                "evidence": evidence,
            },
            paper_entry_policy=context.paper_entry_policy,
            stage_exit_ready=bool(
                context.stage_state.get("current_stage_exit_ready", False)
            ),
            latest_errors=latest_errors,
        )

    def _resolve_state_evidence_rule(
        self,
        *,
        context: SupervisionDecisionContext,
        state_evidence: dict[str, Any],
        current_decision: dict[str, Any],
    ) -> dict[str, Any] | None:
        if not isinstance(state_evidence, dict) or not state_evidence:
            return None

        normalized_decision = normalize_supervision_decision(
            current_decision,
            paper_entry_policy=context.paper_entry_policy,
            stage_exit_ready=bool(
                context.stage_state.get("current_stage_exit_ready", False)
            ),
            latest_errors=context.latest_errors,
        )
        current_decision_type = self._resolve_current_decision_type(
            current_decision=current_decision,
            normalized_decision=normalized_decision,
            context=context,
        )
        return resolve_state_evidence_rule(
            context=context,
            state_evidence=state_evidence,
            current_decision_type=current_decision_type,
        )

    @staticmethod
    def _resolve_current_decision_type(
        *,
        current_decision: dict[str, Any],
        normalized_decision: dict[str, Any],
        context: SupervisionDecisionContext,
    ) -> str:
        raw_decision_type = str(
            current_decision.get("decision_type", "") or ""
        ).strip()
        if raw_decision_type:
            return raw_decision_type

        intent = str(context.intent or "").strip().lower()
        if intent == "repair":
            return "repair"
        if intent == "request_artifacts":
            return "request_artifacts"
        if intent == "dataset_switch":
            return "switch_dataset"
        if intent == "stage_transition":
            return "transition_stage"
        if intent == "finalize":
            return "finalize_stage"
        return str(
            normalized_decision.get("decision_type", "continue") or "continue"
        ).strip()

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

    def _call_state_controller_build_instruction(
        self,
        *,
        context: SupervisionDecisionContext,
        state_evidence: dict[str, Any],
    ) -> str:
        build_instruction = getattr(self.state_controller, "build_instruction", None)
        if not callable(build_instruction):
            return ""
        try:
            instruction = build_instruction(
                intent=context.intent,
                stage_state=context.stage_state,
                artifact_probe=context.artifact_probe,
                dataset_policy=context.dataset_policy,
                paper_entry_policy=context.paper_entry_policy,
                latest_message=context.latest_message,
                latest_errors=context.latest_errors,
                fallback_text=context.fallback_text,
                experiment_state_summary=context.experiment_state_summary,
                state_evidence=state_evidence,
            )
        except Exception:
            return ""
        if not isinstance(instruction, str):
            return ""
        return instruction.strip()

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
