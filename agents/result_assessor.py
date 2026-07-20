from __future__ import annotations

from typing import Any

from agents.experiment_objective import ExperimentObjectiveAgent
from agents.result_analyzer import ResultAnalyzerAgent
from core.experiment_state_machine import resolve_review_gate_status
from core.experiment_schema import (
    normalize_execution_assessment_payload,
    normalize_objective_evaluation_payload,
    normalize_scientific_assessment_payload,
    normalize_stage_gate_context_payload,
)
from core.experiment_state_summary import resolve_snapshot_only_stage_view


class ResultAssessor:
    """Thin boundary for experiment result assessment.

    This keeps the current analysis behavior intact while giving the host-side
    pipeline a dedicated entrypoint for later refactors.
    """

    def __init__(
        self,
        *,
        result_analyzer: ResultAnalyzerAgent | None = None,
        objective_agent: ExperimentObjectiveAgent | None = None,
    ) -> None:
        self.result_analyzer = result_analyzer or ResultAnalyzerAgent()
        self.objective_agent = objective_agent or ExperimentObjectiveAgent()

    def assess_execution_stage(
        self,
        *,
        execution_stage: dict[str, Any],
        objective_context: dict[str, Any],
        domain: str,
    ) -> dict[str, Any]:
        execution_stage = execution_stage if isinstance(execution_stage, dict) else {}
        objective_context = (
            objective_context if isinstance(objective_context, dict) else {}
        )
        stage_gate_view = resolve_snapshot_only_stage_view(
            stage_snapshot=execution_stage.get(
                "stage_snapshot",
                execution_stage.get("experiment_stage_state", {}),
            ),
            experiment_state_summary=execution_stage.get("experiment_state", {}),
        )

        synthetic_result = {
            "status": execution_stage.get("status", "unknown"),
            "runtime_status": execution_stage.get("runtime_status", "unknown"),
            "artifact_status": execution_stage.get("artifact_status", "unavailable"),
            "metric_status": execution_stage.get("metric_status", "unavailable"),
            "stdout": execution_stage.get("latest_agent_message", ""),
            "stderr": execution_stage.get("latest_error", ""),
            "metrics": execution_stage.get("metrics", {}),
            "artifacts": execution_stage.get("artifacts", {}),
            "artifact_root": execution_stage.get("artifact_root", ""),
            "config_requested": False,
            "config_applied": True,
        }
        analysis = self.result_analyzer.analyze_experiment_result(synthetic_result)
        analysis = analysis if isinstance(analysis, dict) else {}
        scientific_assessment = normalize_scientific_assessment_payload(
            analysis.get("scientific_assessment", {})
            if isinstance(analysis.get("scientific_assessment", {}), dict)
            else {}
        )
        scientific_assessment = self._apply_stage2_truthfulness_override(
            scientific_assessment=scientific_assessment,
            execution_stage=execution_stage,
            stage_gate_view=stage_gate_view,
        )
        state_aware_objective_context = self._build_state_aware_objective_context(
            objective_context=objective_context,
            stage_gate_view=stage_gate_view,
        )
        objective_assessment = normalize_objective_evaluation_payload(
            self.objective_agent.evaluate_result(
                state_aware_objective_context,
                scientific_assessment,
                analysis.get("metrics", {})
                if isinstance(analysis.get("metrics", {}), dict)
                else {},
            )
        )
        scientific_completion_ready = self.is_scientifically_ready_for_completion(
            scientific_assessment,
            objective_assessment,
        )
        stage_gate_context = normalize_stage_gate_context_payload(
            {
                "stage_snapshot_available": bool(
                    stage_gate_view.get("snapshot_available", False)
                ),
                "stage_completion_source": str(
                    stage_gate_view.get("source", "") or ""
                ).strip(),
                "current_stage": str(
                    stage_gate_view.get("current_stage", "") or ""
                ).strip(),
                "candidate_next_stage": str(
                    stage_gate_view.get("candidate_next_stage", "") or ""
                ).strip(),
                "stage2_completed": bool(stage_gate_view.get("stage2_completed", False)),
            }
        )
        return normalize_execution_assessment_payload(
            {
                "status": (
                    "completed"
                    if execution_stage.get("analysis_ready")
                    and scientific_completion_ready
                    else (
                        "failed_validation"
                        if execution_stage.get("analysis_ready")
                        else execution_stage.get("status", "failed")
                    )
                ),
                "metrics": (
                    analysis.get("metrics", {})
                    if isinstance(analysis.get("metrics", {}), dict)
                    else {}
                ),
                "metrics_source": str(analysis.get("metrics_source", "") or "").strip(),
                "analysis": str(analysis.get("analysis", "") or "").strip(),
                "scientific_assessment": scientific_assessment,
                "result_file": str(analysis.get("result_file", "") or "").strip(),
                "artifact_summary": (
                    analysis.get("artifact_summary", {})
                    if isinstance(analysis.get("artifact_summary", {}), dict)
                    else {}
                ),
                "objective_assessment": objective_assessment,
                "scientific_completion_ready": scientific_completion_ready,
                "domain": str(domain or "").strip(),
                "stage_gate_context": stage_gate_context,
            }
        )

    @staticmethod
    def _apply_stage2_truthfulness_override(
        *,
        scientific_assessment: dict[str, Any],
        execution_stage: dict[str, Any],
        stage_gate_view: dict[str, Any],
    ) -> dict[str, Any]:
        scientific_assessment = normalize_scientific_assessment_payload(
            scientific_assessment
        )
        if not isinstance(scientific_assessment, dict):
            return {}

        current_stage = str(stage_gate_view.get("current_stage", "") or "").strip()
        if current_stage != "stage2_real_dataset_validation":
            return scientific_assessment

        experiment_state = (
            execution_stage.get("experiment_state", {})
            if isinstance(execution_stage.get("experiment_state"), dict)
            else {}
        )
        implementation_review = (
            experiment_state.get("implementation_review", {})
            if isinstance(experiment_state.get("implementation_review"), dict)
            else {}
        )
        review_gate_status = resolve_review_gate_status(implementation_review)
        review_blocked = review_gate_status == "blocked"
        if not review_blocked:
            return scientific_assessment

        adjusted = dict(scientific_assessment)
        adjusted["config_truthful"] = False
        adjusted["scientific_useful"] = False

        issues = (
            list(adjusted.get("issues", []))
            if isinstance(adjusted.get("issues", []), list)
            else []
        )
        issues.append("implementation_review_blocked_hypothesis_faithfulness")
        if review_gate_status:
            issues.append(f"implementation_review_gate_status:{review_gate_status}")
        adjusted["issues"] = list(
            dict.fromkeys(str(item).strip() for item in issues if str(item).strip())
        )

        recommendations = (
            list(adjusted.get("recommendations", []))
            if isinstance(adjusted.get("recommendations", []), list)
            else []
        )
        required_changes = (
            implementation_review.get("required_changes", [])
            if isinstance(implementation_review.get("required_changes", []), list)
            else []
        )
        if required_changes:
            recommendations.extend(
                str(item).strip() for item in required_changes if str(item).strip()
            )
        else:
            recommendations.append(
                "apply_stage2_implementation_review_required_changes_before_claiming_hypothesis_faithfulness"
            )
        adjusted["recommendations"] = list(
            dict.fromkeys(
                str(item).strip()
                for item in recommendations
                if str(item).strip()
            )
        )

        current_verdict = str(adjusted.get("verdict", "") or "").strip()
        if current_verdict not in {
            "technical_failure",
            "inauthentic_data_source",
            "domain_mismatch",
        }:
            adjusted["verdict"] = "untruthful_config_result"

        return normalize_scientific_assessment_payload(adjusted)

    @staticmethod
    def _build_state_aware_objective_context(
        *,
        objective_context: dict[str, Any],
        stage_gate_view: dict[str, Any],
    ) -> dict[str, Any]:
        context = dict(objective_context) if isinstance(objective_context, dict) else {}
        if not isinstance(stage_gate_view, dict) or not stage_gate_view:
            return context
        context["_stage_gate_view"] = {
            "snapshot_available": bool(stage_gate_view.get("snapshot_available", False)),
            "current_stage": str(stage_gate_view.get("current_stage", "") or "").strip(),
            "candidate_next_stage": str(
                stage_gate_view.get("candidate_next_stage", "") or ""
            ).strip(),
            "current_stage_exit_ready": bool(
                stage_gate_view.get("current_stage_exit_ready", False)
            ),
            "stage_transition_candidate": bool(
                stage_gate_view.get("stage_transition_candidate", False)
            ),
            "stage2_completed": bool(stage_gate_view.get("stage2_completed", False)),
            "source": str(stage_gate_view.get("source", "") or "").strip(),
        }
        return context

    @staticmethod
    def is_scientifically_ready_for_completion(
        scientific_assessment: dict[str, Any],
        objective_assessment: dict[str, Any],
    ) -> bool:
        scientific_assessment = normalize_scientific_assessment_payload(
            scientific_assessment
        )
        objective_assessment = normalize_objective_evaluation_payload(
            objective_assessment
        )
        if not isinstance(scientific_assessment, dict):
            return False
        if not bool(scientific_assessment.get("technical_success", False)):
            return False
        if not bool(scientific_assessment.get("authentic_real_data", False)):
            return False
        if not bool(scientific_assessment.get("config_truthful", False)):
            return False
        if not bool(scientific_assessment.get("domain_relevant_data", True)):
            return False
        if not bool(scientific_assessment.get("scientific_useful", False)):
            return False
        if not isinstance(objective_assessment, dict):
            return True
        blocking_issues = objective_assessment.get("blocking_issues", [])
        return not isinstance(blocking_issues, list) or not any(
            str(item).strip() for item in blocking_issues
        )
