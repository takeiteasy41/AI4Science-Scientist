import json
import re
from typing import Dict, List, Optional

from agents.base import BaseAgent
from core.settings import ExperimentConfig


class ExperimentObjectiveAgent(BaseAgent):
    LOWER_IS_BETTER = {
        "rmsd_mean",
        "rmsd",
        "rmse",
        "loss",
        "clash_score_mean",
        "clash_rate",
        "mse_loss",
    }

    HIGHER_IS_BETTER = {
        "accuracy",
        "tm_score",
        "thermodynamic_consistency_index",
    }

    METRIC_ALIASES = {
        "rmsd": "rmsd_mean",
        "rmsd_mean": "rmsd_mean",
        "reconstruction_rmsd_angstrom": "rmsd_mean",
        "global_reconstruction_rmsd_angstrom": "rmsd_mean",
        "local_reconstruction_rmsd_angstrom": "rmsd_mean",
        "recon_rmsd_mean": "rmsd_mean",
        "recon_rmsd_angstrom": "rmsd_mean",
        "rmse": "rmse",
        "loss": "loss",
        "accuracy": "accuracy",
        "tm-score": "tm_score",
        "tm_score": "tm_score",
        "clash": "clash_score_mean",
        "clash score": "clash_score_mean",
        "clash_score": "clash_score_mean",
        "energy": "energy_mean",
    }

    def __init__(self):
        super().__init__(
            name="ExperimentObjective",
            role="AI4S experiment objective analyst responsible for converting user goals into structured success criteria"
        )

    def infer_objective(self, user_goal: str, hypothesis: str, domain: str, sota_context: Optional[Dict] = None) -> Dict:
        user_goal = (user_goal or "").strip()
        hypothesis = (hypothesis or "").strip()
        text = f"{user_goal}\n{hypothesis}".lower()

        objective_type = "validate_feasibility"
        reasons = []

        threshold_target = self._extract_metric_threshold(text)
        if threshold_target:
            objective_type = "reach_metric_threshold"
            reasons.append("detected explicit metric threshold in goal/hypothesis")

        beat_sota_markers = [
            "sota", "state of the art", "outperform", "beat", "surpass", "better than baseline",
            "surpass", "beat sota", "outperform", "beat baseline", "set a new record", "best result",
            "超越", "超过sota", "优于", "超过基线", "刷新", "最好结果"
        ]
        if any(marker in text for marker in beat_sota_markers):
            objective_type = "beat_sota"
            reasons.append("detected explicit SOTA/baseline comparison intent")

        analysis_markers = [
            "analyze", "analysis", "understand", "compare components", "ablation insight",
            "analyze", "understand", "compare", "ablation", "mechanism",
            "分析", "理解", "比较", "消融", "机制"
        ]
        if objective_type == "validate_feasibility" and any(marker in text for marker in analysis_markers):
            objective_type = "analyze_behavior"
            reasons.append("detected exploratory/analysis intent")

        feasibility_markers = [
            "feasible", "feasibility", "proof of concept", "validate", "verify", "demonstrate",
            "feasible", "feasibility", "validate", "prove", "make runnable", "usable",
            "可行", "可行性", "验证", "证明", "跑通", "可用"
        ]
        if objective_type == "validate_feasibility" and any(marker in text for marker in feasibility_markers):
            reasons.append("detected feasibility validation intent")

        target_metric = threshold_target.get("metric") if threshold_target else self._guess_primary_metric(domain, text)
        comparison = threshold_target.get("comparison") if threshold_target else self._default_comparison_for_metric(target_metric)
        target_value = threshold_target.get("value") if threshold_target else None

        sota_reference = self._extract_sota_reference_name(sota_context)
        baseline_target = self._extract_sota_baseline_target(sota_context, domain, text)

        if objective_type == "beat_sota" and baseline_target:
            if not threshold_target and baseline_target.get("metric"):
                target_metric = baseline_target.get("metric")
            if target_value is None:
                target_value = baseline_target.get("value")
            if not threshold_target and baseline_target.get("comparison"):
                comparison = baseline_target.get("comparison")

        primary_metric = target_metric or self._guess_primary_metric(domain, text)
        secondary_metrics = self._build_secondary_metrics(domain, text, primary_metric)
        optimization_direction = self._optimization_direction_for_metric(primary_metric)
        requires_sota_baseline = objective_type == "beat_sota" and target_value is None
        baseline_source = baseline_target.get("source", "") if isinstance(baseline_target, dict) else ""
        baseline_confidence = baseline_target.get("confidence", "unknown") if isinstance(baseline_target, dict) else "unknown"
        success_criteria = self._build_success_criteria(
            objective_type,
            primary_metric,
            comparison,
            target_value,
            requires_sota_baseline,
        )
        stop_conditions = {
            "stop_on_objective_satisfied": True,
            "stop_on_budget_exhausted": True,
            "max_parameter_tuning_iterations": ExperimentConfig.PARAMETER_TUNING_MAX_ITERATIONS,
            "max_fix_iterations": ExperimentConfig.AUTO_FIX_MAX_ATTEMPTS,
        }

        return {
            "contract_version": "objective_contract_v1",
            "objective_type": objective_type,
            "objective_family": objective_type,
            "primary_metric": primary_metric,
            "secondary_metrics": secondary_metrics,
            "target_metric": target_metric,
            "comparison": comparison,
            "target_value": target_value,
            "optimization_direction": optimization_direction,
            "requires_sota_baseline": requires_sota_baseline,
            "sota_reference": sota_reference,
            "baseline_target": baseline_target,
            "baseline_source": baseline_source,
            "baseline_confidence": baseline_confidence,
            "evaluation_mode": "objective_driven",
            "success_criteria": success_criteria,
            "stop_conditions": stop_conditions,
            "summary": self._build_summary(objective_type, target_metric, comparison, target_value, sota_reference),
            "reasoning": reasons,
        }

    def evaluate_result(self, objective: Optional[Dict], scientific_assessment: Dict, metrics: Dict) -> Dict:
        objective = objective if isinstance(objective, dict) else {}
        scientific_assessment = scientific_assessment if isinstance(scientific_assessment, dict) else {}
        metrics = metrics if isinstance(metrics, dict) else {}

        objective_type = objective.get("objective_type", "validate_feasibility")
        primary_metric = objective.get("primary_metric") or objective.get("target_metric")
        target_metric = objective.get("target_metric") or primary_metric
        target_value = objective.get("target_value")
        comparison = objective.get("comparison")
        metric_value = self._extract_numeric_metric(metrics, primary_metric)

        technical_success = bool(scientific_assessment.get("technical_success", False))
        authentic_real_data = bool(scientific_assessment.get("authentic_real_data", False))
        config_truthful = bool(scientific_assessment.get("config_truthful", True))
        domain_relevant_data = bool(scientific_assessment.get("domain_relevant_data", True))
        scientific_useful = bool(scientific_assessment.get("scientific_useful", False))

        satisfied = False
        status = "unmet"
        reason = "objective_not_met"
        score = 0.0
        blockers: List[str] = []

        if objective_type == "validate_feasibility":
            satisfied = technical_success and authentic_real_data and config_truthful and domain_relevant_data
            status = "satisfied" if satisfied else "unmet"
            reason = "feasibility_validated" if satisfied else "feasibility_requirements_not_met"
            score = 100.0 if satisfied else (45.0 if technical_success else 10.0)
            if not technical_success:
                blockers.append("technical_execution_not_valid")
            if technical_success and not authentic_real_data:
                blockers.append("real_data_not_verified")
            if technical_success and not config_truthful:
                blockers.append("config_not_truthful")
            if technical_success and authentic_real_data and not domain_relevant_data:
                blockers.append("dataset_domain_mismatch")

        elif objective_type == "reach_metric_threshold":
            if technical_success and authentic_real_data and not domain_relevant_data:
                status = "blocked"
                reason = "dataset_domain_mismatch"
                score = 15.0
                blockers.append("dataset_domain_mismatch")
            elif technical_success and metric_value is not None and target_value is not None and self._compare(metric_value, target_value, comparison):
                satisfied = True
                status = "satisfied"
                reason = "metric_threshold_satisfied"
                score = 100.0
            elif technical_success and metric_value is not None and target_value is not None:
                score = self._threshold_progress_score(metric_value, target_value, comparison)
                reason = "metric_threshold_not_reached"
                blockers.append("primary_metric_threshold_not_met")
            else:
                score = 20.0 if technical_success else 0.0
                reason = "target_metric_unavailable_or_execution_failed"
                if not technical_success:
                    blockers.append("technical_execution_not_valid")
                if metric_value is None:
                    blockers.append("primary_metric_missing")
                if target_value is None:
                    blockers.append("target_threshold_missing")

        elif objective_type == "beat_sota":
            if objective.get("requires_sota_baseline"):
                status = "blocked"
                reason = "missing_explicit_sota_baseline"
                score = 35.0 if technical_success and scientific_useful else 10.0
                blockers.append("missing_sota_baseline")
            elif technical_success and authentic_real_data and not domain_relevant_data:
                status = "blocked"
                reason = "dataset_domain_mismatch"
                score = 15.0
                blockers.append("dataset_domain_mismatch")
            elif technical_success and metric_value is not None and target_value is not None and self._compare(metric_value, target_value, comparison):
                satisfied = scientific_useful
                status = "satisfied" if satisfied else "partial"
                reason = "sota_target_reached_but_scientific_signal_weak" if not satisfied else "beat_sota_target_satisfied"
                score = 100.0 if satisfied else 80.0
                if not scientific_useful:
                    blockers.append("scientific_signal_weak")
            else:
                score = self._threshold_progress_score(metric_value, target_value, comparison) if metric_value is not None and target_value is not None else (40.0 if technical_success else 5.0)
                reason = "sota_target_not_reached"
                if not technical_success:
                    blockers.append("technical_execution_not_valid")
                if metric_value is None:
                    blockers.append("primary_metric_missing")
                if target_value is None:
                    blockers.append("sota_target_missing")
                elif metric_value is not None:
                    blockers.append("sota_not_beaten")

        else:
            satisfied = technical_success and scientific_useful and domain_relevant_data
            status = "satisfied" if satisfied else "unmet"
            reason = "analysis_objective_supported" if satisfied else "analysis_signal_insufficient"
            score = 90.0 if satisfied else (50.0 if technical_success else 10.0)
            if not technical_success:
                blockers.append("technical_execution_not_valid")
            if technical_success and not domain_relevant_data:
                blockers.append("dataset_domain_mismatch")
            if technical_success and not scientific_useful:
                blockers.append("analysis_signal_insufficient")

        stage_gate_adjustment = self._build_stage_gate_adjustment(
            objective=objective,
        )
        if stage_gate_adjustment:
            blockers.append(stage_gate_adjustment["blocking_issue"])
            blockers = list(dict.fromkeys(blockers))
            if satisfied:
                satisfied = False
                status = "blocked"
                reason = stage_gate_adjustment["reason"]
                score = min(float(score), float(stage_gate_adjustment["score_cap"]))

        gap = self._compute_objective_gap(metric_value, target_value, comparison)
        stop_conditions = objective.get("stop_conditions", {}) if isinstance(objective.get("stop_conditions"), dict) else {}

        return {
            "contract_version": objective.get("contract_version", "objective_contract_v1"),
            "objective_type": objective_type,
            "status": status,
            "satisfied": satisfied,
            "reason": reason,
            "score": round(score, 2),
            "primary_metric": primary_metric,
            "target_metric": target_metric,
            "target_value": target_value,
            "comparison": comparison,
            "metric_value": metric_value,
            "optimization_direction": objective.get("optimization_direction", self._optimization_direction_for_metric(primary_metric)),
            "baseline_source": objective.get("baseline_source", ""),
            "baseline_confidence": objective.get("baseline_confidence", "unknown"),
            "technical_success": technical_success,
            "scientific_useful": scientific_useful,
            "authentic_real_data": authentic_real_data,
            "config_truthful": config_truthful,
            "domain_relevant_data": domain_relevant_data,
            "blocking_issues": blockers,
            "gap_to_target": gap.get("gap_to_target"),
            "gap_ratio": gap.get("gap_ratio"),
            "remaining_gap": gap.get("remaining_gap"),
            "stop_condition_met": bool(satisfied and stop_conditions.get("stop_on_objective_satisfied", True)),
            "stop_conditions": stop_conditions,
        }

    def _build_stage_gate_adjustment(self, *, objective: Dict) -> Optional[Dict]:
        if not isinstance(objective, dict):
            return None
        stage_gate_view = (
            objective.get("_stage_gate_view", {})
            if isinstance(objective.get("_stage_gate_view", {}), dict)
            else {}
        )
        if not stage_gate_view or not bool(stage_gate_view.get("snapshot_available", False)):
            return None

        current_stage = str(stage_gate_view.get("current_stage", "") or "").strip()
        if current_stage == "stage1_basic_validation":
            return {
                "blocking_issue": "real_dataset_stage_not_reached",
                "reason": "awaiting_real_dataset_validation",
                "score_cap": 85.0,
            }

        if (
            current_stage == "stage2_real_dataset_validation"
            and not bool(stage_gate_view.get("current_stage_exit_ready", False))
        ):
            return {
                "blocking_issue": "stage2_exit_criteria_not_satisfied",
                "reason": "awaiting_stage2_exit_ready",
                "score_cap": 90.0,
            }

        return None

    def suggest_parameter_candidates(self, base_params: Dict, objective_assessment: Dict, iteration: int = 0) -> Dict:
        base_params = dict(base_params or {})
        normalized = self._normalize_params(base_params)
        objective_type = objective_assessment.get("objective_type", "validate_feasibility")
        reason = objective_assessment.get("reason", "")
        optimization_direction = objective_assessment.get("optimization_direction", "minimize")
        gap_to_target = objective_assessment.get("gap_to_target")
        target_value = objective_assessment.get("target_value")
        blockers = objective_assessment.get("blocking_issues", []) if isinstance(objective_assessment.get("blocking_issues"), list) else []
        blocker_set = set(blockers)

        state_aware_tuning_block = self._build_state_aware_tuning_block(
            blocker_set=blocker_set,
        )
        if state_aware_tuning_block:
            return state_aware_tuning_block

        if "primary_metric_missing" in blocker_set:
            return {
                "status": "blocked",
                "reason": "primary_metric_missing",
                "recommended_next_action": "regenerate_code_to_emit_primary_metric",
                "candidates": [],
            }

        if "config_not_truthful" in blocker_set:
            return {
                "status": "blocked",
                "reason": "config_not_truthful",
                "recommended_next_action": "repair_config_contract_before_tuning",
                "candidates": [],
            }

        if objective_type == "beat_sota" and ("missing_sota_baseline" in blocker_set or target_value is None):
            return {
                "status": "blocked",
                "reason": "missing_sota_baseline",
                "recommended_next_action": "establish_sota_baseline_before_tuning",
                "candidates": [],
            }

        gap_value = None
        try:
            gap_value = abs(float(gap_to_target)) if gap_to_target is not None else None
        except Exception:
            gap_value = None

        large_gap = False
        if gap_value is not None:
            baseline = 1.0
            try:
                baseline = abs(float(target_value)) if target_value not in (None, 0) else 1.0
            except Exception:
                baseline = 1.0
            large_gap = (gap_value / max(baseline, 1e-6)) >= 0.2 or gap_value >= 1.0

        candidates = []

        if optimization_direction == "minimize" and large_gap:
            stability = dict(normalized)
            stability["num_epochs"] = max(int(normalized.get("num_epochs", 12)) + 16, 28)
            stability["lr"] = max(float(normalized.get("lr", 3e-4)) * 0.4, 1e-5)
            stability["batch_size"] = max(4, int(normalized.get("batch_size", 8)))
            candidates.append({
                "name": f"iter{iteration + 1}_stability_budget",
                "description": "Increase training budget and lower learning rate to close a large minimize-objective gap",
                "params": stability,
            })

        if optimization_direction == "maximize" and (large_gap or "scientific_signal_weak" in blocker_set):
            capacity = dict(normalized)
            capacity["num_epochs"] = max(int(normalized.get("num_epochs", 12)) + 18, 30)
            capacity["num_layers"] = min(int(normalized.get("num_layers", 4)) + 2, 10)
            capacity["batch_size"] = max(4, int(normalized.get("batch_size", 8)) // 2 or 4)
            candidates.append({
                "name": f"iter{iteration + 1}_capacity_signal",
                "description": "Increase capacity and training horizon to strengthen objective signal",
                "params": capacity,
            })

        conservative = dict(normalized)
        conservative["num_epochs"] = max(int(normalized.get("num_epochs", 12)) + 10, 20)
        conservative["lr"] = max(float(normalized.get("lr", 3e-4)) * 0.5, 1e-5)
        conservative["batch_size"] = max(4, int(normalized.get("batch_size", 8)))
        candidates.append({
            "name": f"iter{iteration + 1}_stability",
            "description": "Increase training budget and reduce learning rate for stability",
            "params": conservative,
        })

        capacity = dict(normalized)
        capacity["num_epochs"] = max(int(normalized.get("num_epochs", 12)) + 15, 24)
        capacity["num_layers"] = min(int(normalized.get("num_layers", 4)) + 2, 10)
        capacity["batch_size"] = max(4, int(normalized.get("batch_size", 8)) // 2 or 4)
        candidates.append({
            "name": f"iter{iteration + 1}_capacity",
            "description": "Increase model capacity and use a smaller batch for stronger fitting",
            "params": capacity,
        })

        if objective_type == "beat_sota" or reason in {"metric_threshold_not_reached", "sota_target_not_reached"}:
            aggressive = dict(normalized)
            aggressive["num_epochs"] = max(int(normalized.get("num_epochs", 12)) + 20, 30)
            aggressive["lr"] = max(float(normalized.get("lr", 3e-4)) * 0.7, 1e-5)
            aggressive["num_layers"] = min(int(normalized.get("num_layers", 4)) + 1, 10)
            candidates.append({
                "name": f"iter{iteration + 1}_aggressive_targeting",
                "description": "More aggressive tuning toward target metric improvement",
                "params": aggressive,
            })

        deduped = []
        seen = set()
        for candidate in candidates:
            key = tuple(sorted(candidate.get("params", {}).items()))
            if key in seen:
                continue
            seen.add(key)
            deduped.append(candidate)
        return {
            "status": "ok",
            "reason": "objective_aligned_candidates_generated",
            "recommended_next_action": "run_parameter_tuning",
            "candidates": deduped[:3],
        }

    @staticmethod
    def _build_state_aware_tuning_block(*, blocker_set: set[str]) -> Optional[Dict]:
        if "real_dataset_stage_not_reached" in blocker_set:
            return {
                "status": "blocked",
                "reason": "real_dataset_stage_not_reached",
                "recommended_next_action": "continue_stage2_real_dataset_validation",
                "candidates": [],
            }
        if "stage2_exit_criteria_not_satisfied" in blocker_set:
            return {
                "status": "blocked",
                "reason": "stage2_exit_criteria_not_satisfied",
                "recommended_next_action": "complete_stage2_real_dataset_validation",
                "candidates": [],
            }
        return None

    def _extract_sota_baseline_target(self, sota_context: Optional[Dict], domain: str, text: str) -> Dict:
        if not isinstance(sota_context, dict):
            return {}

        bundle_target = self._extract_benchmark_bundle_target(sota_context)
        if bundle_target:
            return bundle_target

        evaluation_text = sota_context.get("evaluation", "")
        reason = sota_context.get("reason", "")
        selected = sota_context.get("selected", {}) if isinstance(sota_context.get("selected"), dict) else {}
        repo_name = selected.get("full_name", "") or selected.get("name", "")
        combined = "\n".join([str(evaluation_text or ""), str(reason or "")])

        threshold = self._extract_metric_threshold(combined.lower())
        if threshold:
            threshold["source"] = f"sota_context:{repo_name or 'selected_repo'}"
            return threshold

        if not combined.strip() and not repo_name:
            return {}

        prompt = f"""
Infer a comparable SOTA baseline target for experiment stopping.

USER GOAL / HYPOTHESIS:
{text}

DOMAIN:
{domain}

SELECTED SOTA REPO:
{repo_name}

SOTA EVALUATION TEXT:
{combined[:1800]}

Return JSON only:
{{
  "metric": "rmsd_mean|accuracy|loss|tm_score|clash_score_mean|null",
  "comparison": "lte|gte|null",
  "value": <number or null>,
  "confidence": "high|medium|low",
  "reason": "short explanation"
}}

Rules:
- If there is no trustworthy numeric baseline in the provided text, return value as null.
- Prefer protein-structure metrics like rmsd_mean when domain is protein_structure.
- Do not invent a numeric value if unsupported.
"""

        response = self.llm.chat(
            system_prompt="You extract experiment stopping targets from SOTA context. Return JSON only.",
            user_prompt=prompt,
            temperature=0.1,
        )
        if not response:
            return {}

        try:
            json_match = re.search(r"\{.*\}", response, re.DOTALL)
            payload = json.loads(json_match.group()) if json_match else json.loads(response)
        except Exception:
            return {}

        metric = payload.get("metric")
        value = payload.get("value")
        comparison = payload.get("comparison")
        if metric in {None, "null", ""} or value in {None, "null", ""}:
            return {
                "metric": self._guess_primary_metric(domain, text),
                "comparison": self._default_comparison_for_metric(self._guess_primary_metric(domain, text)),
                "value": None,
                "confidence": payload.get("confidence", "low"),
                "reason": payload.get("reason", "No trustworthy numeric baseline extracted."),
                "source": f"sota_context:{repo_name or 'selected_repo'}",
            }

        normalized_metric = self.METRIC_ALIASES.get(str(metric).lower(), str(metric).lower())
        return {
            "metric": normalized_metric,
            "comparison": comparison or self._default_comparison_for_metric(normalized_metric),
            "value": float(value),
            "confidence": payload.get("confidence", "medium"),
            "reason": payload.get("reason", ""),
            "source": f"sota_context:{repo_name or 'selected_repo'}",
        }

    def _extract_sota_reference_name(self, sota_context: Optional[Dict]) -> str:
        if not isinstance(sota_context, dict):
            return ""
        selected = (
            sota_context.get("selected", {})
            if isinstance(sota_context.get("selected"), dict)
            else {}
        )
        if selected:
            return (
                selected.get("full_name", "")
                or selected.get("name", "")
                or selected.get("model_name", "")
            )
        selected_target = (
            sota_context.get("selected_target", {})
            if isinstance(sota_context.get("selected_target"), dict)
            else {}
        )
        return (
            str(selected_target.get("full_name", "") or "").strip()
            or str(selected_target.get("name", "") or "").strip()
            or str(selected_target.get("model_name", "") or "").strip()
        )

    def _extract_benchmark_bundle_target(self, sota_context: Dict) -> Dict:
        selected_target = (
            sota_context.get("selected_target", {})
            if isinstance(sota_context.get("selected_target"), dict)
            else {}
        )
        if not selected_target:
            return {}

        comparability = str(selected_target.get("comparability", "") or "").strip().lower()
        resolution_status = str(sota_context.get("resolution_status", "") or "").strip().lower()
        # Adjacent / fallback benchmark references are useful as literature context, but
        # they are not strict enough to become the stopping threshold for a beat-SOTA objective.
        if comparability != "exact" or resolution_status != "resolved":
            return {}

        metric = str(selected_target.get("metric", "") or "").strip()
        normalized_metric = self.METRIC_ALIASES.get(metric.lower(), metric.lower())
        try:
            value = float(selected_target.get("score"))
        except Exception:
            return {}

        source_type = str(selected_target.get("source_type", "") or "").strip()
        return {
            "metric": normalized_metric,
            "comparison": self._default_comparison_for_metric(normalized_metric),
            "value": value,
            "confidence": str(selected_target.get("confidence", "unknown") or "unknown"),
            "reason": str(sota_context.get("resolution_reason", "") or "").strip(),
            "source": f"benchmark_bundle:{resolution_status or 'unknown'}:{source_type or 'unknown'}",
        }

    def _normalize_params(self, params: Dict) -> Dict:
        normalized = dict(params or {})
        if "learning_rate" in normalized and "lr" not in normalized:
            normalized["lr"] = normalized.pop("learning_rate")
        normalized.setdefault("num_epochs", 12)
        normalized.setdefault("lr", 3e-4)
        normalized.setdefault("batch_size", 8)
        normalized.setdefault("num_layers", 4)
        return normalized

    def _extract_metric_threshold(self, text: str) -> Dict:
        metric_pattern = r"(?P<metric>rmsd(?:_mean)?|rmse|accuracy|loss|tm-score|tm_score|clash(?: score|_score)?)"
        operator_pattern = r"(?P<op><=|>=|<|>|below|under|above|over|less than|greater than|at least|at most|低于|高于|不超过|不少于|达到|超过)"
        value_pattern = r"(?P<value>\d+(?:\.\d+)?)"
        pattern = re.compile(metric_pattern + r"\s*" + operator_pattern + r"\s*" + value_pattern, re.IGNORECASE)
        match = pattern.search(text or "")
        if not match:
            return {}

        metric = self.METRIC_ALIASES.get(match.group("metric").lower(), match.group("metric").lower())
        op = match.group("op").lower()
        value = float(match.group("value"))
        comparison = self._normalize_operator(op, metric)
        return {
            "metric": metric,
            "comparison": comparison,
            "value": value,
        }

    def _normalize_operator(self, operator: str, metric: str) -> str:
        op = (operator or "").lower()
        if op in {"<", "<=", "below", "under", "less than", "低于", "不超过"}:
            return "lte"
        if op in {">", ">=", "above", "over", "greater than", "at least", "高于", "不少于", "超过"}:
            return "gte"
        if op == "达到":
            return "lte" if metric in self.LOWER_IS_BETTER else "gte"
        return self._default_comparison_for_metric(metric)

    def _default_comparison_for_metric(self, metric: Optional[str]) -> str:
        if metric in self.LOWER_IS_BETTER:
            return "lte"
        return "gte"

    def _optimization_direction_for_metric(self, metric: Optional[str]) -> str:
        if metric in self.LOWER_IS_BETTER:
            return "minimize"
        return "maximize"

    def _build_secondary_metrics(self, domain: str, text: str, primary_metric: Optional[str]) -> List[str]:
        candidates: List[str] = []
        if "protein" in (domain or "") or "rmsd" in text:
            candidates.extend(["rmsd_mean", "clash_score_mean", "energy_mean"])
        if "accuracy" in text:
            candidates.append("accuracy")
        if "loss" in text:
            candidates.append("loss")

        deduped: List[str] = []
        for metric in candidates:
            if metric and metric != primary_metric and metric not in deduped:
                deduped.append(metric)
        return deduped[:4]

    def _build_success_criteria(
        self,
        objective_type: str,
        target_metric: Optional[str],
        comparison: Optional[str],
        target_value: Optional[float],
        requires_sota_baseline: bool,
    ) -> List[str]:
        criteria: List[str] = [
            "execution must be technically valid with truthful config and schema-valid artifacts"
        ]
        if objective_type == "validate_feasibility":
            criteria.append("run must use verified real data unless the goal explicitly allows synthetic fallback")
        if target_metric and target_value is not None:
            criteria.append(f"primary metric {target_metric} must satisfy {comparison} {target_value}")
        if objective_type == "beat_sota":
            criteria.append("result must be scientifically useful, not merely technically successful")
            if requires_sota_baseline:
                criteria.append("a trustworthy numeric SOTA baseline must be extracted before success can be declared")
        if objective_type == "analyze_behavior":
            criteria.append("metrics and ablations must provide stable interpretable comparison signals")
        return criteria

    def _guess_primary_metric(self, domain: str, text: str) -> str:
        if "protein" in (domain or "") or "rmsd" in text:
            return "rmsd_mean"
        if "accuracy" in text:
            return "accuracy"
        if "loss" in text:
            return "loss"
        return "rmsd_mean"

    def _extract_numeric_metric(self, metrics: Dict, metric_name: Optional[str]) -> Optional[float]:
        if not metric_name or not isinstance(metrics, dict):
            return None

        candidate_names = [metric_name]
        if metric_name == "rmsd_mean":
            candidate_names.extend(
                [
                    "reconstruction_rmsd_angstrom",
                    "global_reconstruction_rmsd_angstrom",
                    "local_reconstruction_rmsd_angstrom",
                    "recon_rmsd_mean",
                    "recon_rmsd_angstrom",
                ]
            )
        for candidate_name in candidate_names:
            candidate = metrics.get(candidate_name)
            if isinstance(candidate, (int, float)):
                return float(candidate)
            if isinstance(candidate, list) and candidate:
                last = candidate[-1]
                if isinstance(last, (int, float)):
                    return float(last)
            if isinstance(candidate, dict):
                for key in ["final", "value", "mean"]:
                    value = candidate.get(key)
                    if isinstance(value, (int, float)):
                        return float(value)
            for metric_slot in ("primary_metric", "secondary_metric"):
                slot_value = metrics.get(metric_slot)
                if not isinstance(slot_value, dict):
                    continue
                slot_name = str(slot_value.get("name", "") or "").strip()
                slot_metric_value = slot_value.get("value")
                if slot_name == candidate_name and isinstance(slot_metric_value, (int, float)):
                    return float(slot_metric_value)
        return None

    def _compare(self, value: float, target: float, comparison: Optional[str]) -> bool:
        if comparison == "lte":
            return value <= target
        return value >= target

    def _threshold_progress_score(self, value: Optional[float], target: Optional[float], comparison: Optional[str]) -> float:
        if value is None or target is None:
            return 0.0
        if target == 0:
            return 100.0 if value == 0 else 0.0
        if comparison == "lte":
            ratio = target / max(value, 1e-8)
        else:
            ratio = value / max(target, 1e-8)
        return max(0.0, min(99.0, ratio * 100.0))

    def _compute_objective_gap(self, value: Optional[float], target: Optional[float], comparison: Optional[str]) -> Dict:
        if value is None or target is None:
            return {"gap_to_target": None, "gap_ratio": None, "remaining_gap": None}

        if comparison == "lte":
            gap = max(value - target, 0.0)
        else:
            gap = max(target - value, 0.0)

        target_scale = max(abs(target), 1e-8)
        gap_ratio = gap / target_scale
        return {
            "gap_to_target": round(gap, 6),
            "gap_ratio": round(gap_ratio, 6),
            "remaining_gap": round(gap, 6),
        }

    def _build_summary(self, objective_type: str, target_metric: Optional[str], comparison: Optional[str], target_value: Optional[float], sota_reference: str) -> str:
        if objective_type == "beat_sota":
            if target_metric and target_value is not None:
                return f"Beat SOTA objective: require {target_metric} {comparison} {target_value}."
            if sota_reference:
                return f"Beat SOTA objective: compare against selected SOTA reference {sota_reference}."
            return "Beat SOTA objective: explicit baseline comparison required before declaring success."
        if objective_type == "reach_metric_threshold" and target_metric and target_value is not None:
            return f"Threshold objective: require {target_metric} {comparison} {target_value}."
        if objective_type == "analyze_behavior":
            return "Analysis objective: obtain stable, interpretable experimental signals for comparison and ablation."
        return "Feasibility objective: require truthful configuration, real-data execution, and technically valid run artifacts."
