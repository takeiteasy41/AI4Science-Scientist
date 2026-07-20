import json
from typing import Any, Dict, List

from agents.base import BaseAgent
from core.experiment_control_contracts import (
    build_fallback_supervision_decision,
    build_supervision_decision_schema_text,
    normalize_supervision_decision,
)
from core.host_transition_gate_text import (
    build_host_transition_route_instruction_text,
)
from core.experiment_state_controller_payload import (
    build_state_controller_payload,
    build_state_controller_payload_size_summary,
    build_state_controller_prompt_payload,
    build_state_controller_prompt_payload_size_summary,
    build_state_controller_prompt_context,
    normalize_state_controller_payload,
)
from core.experiment_stage_contracts import (
    build_state_controller_protocol_text,
    build_state_controller_sandbox_policy_text,
)


def build_state_controller_prompt_size_summary(payload: Any) -> dict[str, Any]:
    normalized_payload = normalize_state_controller_payload(payload)
    prompt_context = build_state_controller_prompt_context(normalized_payload)
    few_shot = ExperimentStateController._build_few_shot_examples()
    prompt_payload = build_state_controller_prompt_payload(normalized_payload)
    payload_json = json.dumps(prompt_payload, ensure_ascii=False, indent=2)
    stage_protocol_text = build_state_controller_protocol_text()
    sandbox_policy_text = build_state_controller_sandbox_policy_text()
    section_chars = {
        "stage_contract_text": len(prompt_context["stage_contract_text"]),
        "state_evidence_summary_text": len(prompt_context["state_evidence_summary_text"]),
        "follow_up_specialization_text": len(
            prompt_context["follow_up_specialization_text"]
        ),
        "stage_protocol_text": len(stage_protocol_text),
        "sandbox_policy_text": len(sandbox_policy_text),
        "few_shot_examples": len(few_shot),
        "payload_json": len(payload_json),
    }
    prompt = _render_state_controller_prompt(
        normalized_payload,
        prompt_context=prompt_context,
        few_shot=few_shot,
        payload_json=payload_json,
        stage_protocol_text=stage_protocol_text,
        sandbox_policy_text=sandbox_policy_text,
    )
    return {
        "section_chars": section_chars,
        "prompt_chars": len(prompt),
        "payload_size_summary": build_state_controller_payload_size_summary(
            normalized_payload
        ),
        "prompt_payload_size_summary": build_state_controller_prompt_payload_size_summary(
            normalized_payload
        ),
    }


def _render_state_controller_prompt(
    payload: Dict[str, Any],
    *,
    prompt_context: dict[str, str] | None = None,
    few_shot: str | None = None,
    payload_json: str | None = None,
    stage_protocol_text: str | None = None,
    sandbox_policy_text: str | None = None,
) -> str:
    normalized_payload = normalize_state_controller_payload(payload)
    prompt_payload = build_state_controller_prompt_payload(normalized_payload)
    resolved_prompt_context = (
        prompt_context
        if isinstance(prompt_context, dict)
        else build_state_controller_prompt_context(normalized_payload)
    )
    resolved_few_shot = (
        str(few_shot)
        if isinstance(few_shot, str)
        else ExperimentStateController._build_few_shot_examples()
    )
    resolved_payload_json = (
        str(payload_json)
        if isinstance(payload_json, str)
        else json.dumps(prompt_payload, ensure_ascii=False, indent=2)
    )
    resolved_stage_protocol_text = (
        str(stage_protocol_text)
        if isinstance(stage_protocol_text, str)
        else build_state_controller_protocol_text()
    )
    resolved_sandbox_policy_text = (
        str(sandbox_policy_text)
        if isinstance(sandbox_policy_text, str)
        else build_state_controller_sandbox_policy_text()
    )
    return f"""
You are supervising the experiment executor as an external experiment-state controller.

Important constraints:
- The experiment executor keeps autonomy for planning, tool use, MCP access, package installation, repository inspection, coding, and debugging.
- Do not convert the task into a rigid step-by-step script.
- Your instruction should define the current scientific objective, completion evidence, and immediate priority only.
- Keep the instruction concise and action-oriented.
- Preserve the requirement to write structured artifacts under /workspace/project/results when relevant.
- Treat the provided stage_state and state-aware evidence as authoritative. Do not invent a stage transition from generic stage numbering when the payload does not explicitly justify it.
- Unless you are explicitly approving a stage exit or completed-run packaging, your instruction should tell the experiment executor not to call the Finish tool or end the run on its own.

Return JSON only with this schema:
{build_supervision_decision_schema_text()}

Shared stage contract:
{resolved_prompt_context["stage_contract_text"]}

State-aware evidence summary:
{resolved_prompt_context["state_evidence_summary_text"]}

State-aware follow-up specialization:
{resolved_prompt_context["follow_up_specialization_text"]}

Scientific stage protocol:
{resolved_stage_protocol_text}

Sandbox environment contract:
{resolved_sandbox_policy_text}

Few-shot supervision examples:
{resolved_few_shot}

Current supervision payload (compact prompt view):
```json
{resolved_payload_json}
```
"""


class ExperimentStateController(BaseAgent):
    """Independent LLM supervisor for experiment state control.

    This controller is intentionally outside the experiment executor. Its job is to read the
    current experiment state and produce the next supervisory instruction for
    the executor, while preserving executor autonomy for planning and tool use.
    """

    def __init__(self):
        super().__init__(
            name="ExperimentStateController",
            role=(
                "You are an upper-layer scientific experiment state controller. "
                "You do not execute experiments yourself. You supervise the experiment executor by "
                "deciding the next instruction based on stage goals, artifact evidence, "
                "runtime signals, and scientific completion criteria."
            ),
        )

    def build_decision(
        self,
        *,
        intent: str,
        stage_state: Dict[str, Any],
        artifact_probe: Dict[str, Any],
        dataset_policy: str,
        latest_message: str,
        latest_errors: List[str],
        fallback_text: str,
        paper_entry_policy: str = "stage5_only",
        experiment_state_summary: Dict[str, Any] | None = None,
        state_evidence: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        payload = build_state_controller_payload(
            intent=intent,
            stage_state=stage_state,
            artifact_probe=artifact_probe,
            dataset_policy=dataset_policy,
            latest_message=latest_message,
            latest_errors=latest_errors,
            paper_entry_policy=paper_entry_policy,
            experiment_state_summary=experiment_state_summary,
            state_evidence=state_evidence,
        )
        instruction = self._generate_instruction_text(
            payload=payload,
            fallback_text=fallback_text,
        )
        stage_exit_ready = bool(
            stage_state.get(
                "current_stage_exit_ready",
                stage_state.get("completed", False),
            )
        )
        return normalize_supervision_decision(
            build_fallback_supervision_decision(
                intent=intent,
                stage_state=stage_state,
                artifact_probe=artifact_probe,
                fallback_text=instruction,
                paper_entry_policy=paper_entry_policy,
                latest_errors=latest_errors,
                source="state_controller_instruction",
            ),
            paper_entry_policy=paper_entry_policy,
            stage_exit_ready=stage_exit_ready,
            latest_errors=latest_errors,
        )

    def _build_prompt(self, payload: Dict[str, Any]) -> str:
        return _render_state_controller_prompt(payload)

    def build_instruction(
        self,
        *,
        intent: str,
        stage_state: Dict[str, Any],
        artifact_probe: Dict[str, Any],
        dataset_policy: str,
        latest_message: str,
        latest_errors: List[str],
        fallback_text: str,
        paper_entry_policy: str = "stage5_only",
        experiment_state_summary: Dict[str, Any] | None = None,
        state_evidence: Dict[str, Any] | None = None,
    ) -> str:
        payload = build_state_controller_payload(
            intent=intent,
            stage_state=stage_state,
            artifact_probe=artifact_probe,
            dataset_policy=dataset_policy,
            latest_message=latest_message,
            latest_errors=latest_errors,
            paper_entry_policy=paper_entry_policy,
            experiment_state_summary=experiment_state_summary,
            state_evidence=state_evidence,
        )
        return self._generate_instruction_text(
            payload=payload,
            fallback_text=fallback_text,
        )

    def _generate_instruction_text(
        self,
        *,
        payload: Dict[str, Any],
        fallback_text: str,
    ) -> str:
        prompt = self._build_prompt(payload)

        try:
            response = self.llm.chat(
                system_prompt=self.role,
                user_prompt=prompt,
                temperature=0.2,
                timeout=90,
            )
        except Exception:
            response = ""

        parsed = self._extract_decision(response or "")
        instruction = str(parsed.get("instruction", "") or "").strip()
        if instruction:
            return instruction
        if isinstance(response, str) and response.strip():
            return response.strip()
        return self._build_stage_specific_fallback_text(
            payload=payload,
            fallback_text=fallback_text,
        )

    def _extract_decision(self, text: str) -> Dict[str, Any]:
        if not isinstance(text, str) or not text.strip():
            return {}
        text = text.strip()
        try:
            payload = json.loads(text)
            return payload if isinstance(payload, dict) else {}
        except Exception:
            pass

        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            try:
                payload = json.loads(text[start : end + 1])
                return payload if isinstance(payload, dict) else {}
            except Exception:
                pass
        return {}

    @staticmethod
    def _build_few_shot_examples() -> str:
        examples = ExperimentStateController._get_few_shot_examples()
        lines = []
        for idx, example in enumerate(examples, 1):
            decision_json = json.dumps(
                example["decision"],
                ensure_ascii=False,
                separators=(",", ":"),
            )
            route_reason = str(
                example.get("host_transition_route_reason", "") or ""
            ).strip()
            route_segment = (
                f" | host_transition_route_reason={route_reason}"
                if route_reason
                else ""
            )
            lines.append(
                f"Example {idx} | when={example['when']}{route_segment} | decision={decision_json}"
            )
        return "\n".join(lines)

    @staticmethod
    def _get_few_shot_examples() -> list[dict[str, Any]]:
        def _example(
            *,
            when: str,
            route_reason: str,
            decision_type: str,
            current_stage: str,
            next_stage: str,
            next_action: str,
            fallback_text: str,
            allow_stage_exit: bool = False,
            allow_paper_entry: bool = False,
        ) -> dict[str, Any]:
            decision: dict[str, Any] = {
                "decision_type": decision_type,
                "current_stage": current_stage,
                "next_stage": next_stage,
                "next_action": next_action,
                "instruction": build_host_transition_route_instruction_text(
                    current_stage=current_stage,
                    next_stage=next_stage,
                    next_action=next_action,
                    route_reason=route_reason,
                    fallback_text=fallback_text,
                ),
            }
            if allow_stage_exit:
                decision["allow_stage_exit"] = True
            if allow_paper_entry:
                decision["allow_paper_entry"] = True
            return {
                "when": when,
                "host_transition_route_reason": route_reason,
                "decision": decision,
            }

        return [
            _example(
                when="stage2_missing_artifacts",
                route_reason="artifact_validation_ready",
                decision_type="request_artifacts",
                current_stage="stage2_real_dataset_validation",
                next_stage="stage2_real_dataset_validation",
                next_action="generate_missing_stage2_artifacts",
                fallback_text="Write the missing Stage 2 artifacts.",
            ),
            _example(
                when="stage2_synthetic_dataset",
                route_reason="technical_ready",
                decision_type="switch_dataset",
                current_stage="stage2_real_dataset_validation",
                next_stage="stage2_real_dataset_validation",
                next_action="switch_to_real_small_dataset",
                fallback_text="Switch Stage 2 to a real small dataset.",
            ),
            _example(
                when="stage1_runtime_failure",
                route_reason="technical_ready",
                decision_type="repair",
                current_stage="stage1_basic_validation",
                next_stage="stage1_basic_validation",
                next_action="repair_runtime_or_environment",
                fallback_text="Repair the runtime or environment and rerun.",
            ),
            _example(
                when="stage1_transition_ready",
                route_reason="stage_transition_candidate",
                decision_type="transition_stage",
                current_stage="stage1_basic_validation",
                next_stage="stage2_real_dataset_validation",
                next_action="complete_stage1_basic_validation",
                fallback_text="Approve the Stage 1 exit and enter Stage 2.",
                allow_stage_exit=True,
            ),
            _example(
                when="stage3_finalize_validation_capture",
                route_reason="artifact_validation_ready",
                decision_type="request_artifacts",
                current_stage="stage3_systematic_tuning",
                next_stage="stage3_systematic_tuning",
                next_action="finalize_stage3_validation_capture",
                fallback_text="Repair the Stage 3 validation capture and rerun the validator.",
            ),
            _example(
                when="stage4_missing_novelty_note",
                route_reason="artifact_validation_ready",
                decision_type="request_artifacts",
                current_stage="stage4_research_exploration",
                next_stage="stage4_research_exploration",
                next_action="document_novelty_note",
                fallback_text="Write the Stage 4 novelty note.",
            ),
            _example(
                when="stage5_missing_fairness_check",
                route_reason="artifact_validation_ready",
                decision_type="request_artifacts",
                current_stage="stage5_component_ablation",
                next_stage="stage5_component_ablation",
                next_action="record_controlled_fairness_check",
                fallback_text="Persist the Stage 5 fairness check.",
            ),
            _example(
                when="stage5_completion_ready",
                route_reason="stage_transition_candidate",
                decision_type="transition_stage",
                current_stage="stage5_component_ablation",
                next_stage="completed",
                next_action="complete_stage5_component_ablation",
                fallback_text="Approve the Stage 5 exit and package completed evidence.",
                allow_stage_exit=True,
                allow_paper_entry=True,
            ),
        ]

    @staticmethod
    def _build_stage_specific_fallback_text(
        *,
        payload: Dict[str, Any],
        fallback_text: str,
    ) -> str:
        normalized_payload = payload if isinstance(payload, dict) else {}
        state_evidence = (
            normalized_payload.get("state_evidence", {})
            if isinstance(normalized_payload.get("state_evidence", {}), dict)
            else {}
        )
        host_transition_gate = (
            state_evidence.get("host_transition_gate", {})
            if isinstance(state_evidence.get("host_transition_gate", {}), dict)
            else {}
        )
        stage_state = (
            normalized_payload.get("stage_state", {})
            if isinstance(normalized_payload.get("stage_state", {}), dict)
            else {}
        )
        current_stage = str(
            host_transition_gate.get("current_stage", "")
            or stage_state.get("current_stage", "stage1_basic_validation")
            or "stage1_basic_validation"
        ).strip()
        next_stage = str(
            host_transition_gate.get("candidate_next_stage", "")
            or stage_state.get("candidate_next_stage", current_stage)
            or current_stage
        ).strip()
        next_action = str(
            host_transition_gate.get("next_action", "")
            or stage_state.get("next_action", "")
            or "continue_current_stage"
        ).strip() or "continue_current_stage"
        route_reason = str(
            host_transition_gate.get("route_reason", "") or ""
        ).strip()
        return build_host_transition_route_instruction_text(
            current_stage=current_stage,
            next_stage=next_stage,
            next_action=next_action,
            route_reason=route_reason,
            fallback_text=fallback_text,
        )
