from agents.base import BaseAgent
from core.domain_relevance import assess_dataset_domain_relevance
import json
import os
import re
from typing import Any, Dict, List, Optional


class ResultAnalyzerAgent(BaseAgent):
    RMSD_ALIASES = (
        "rmsd_mean",
        "reconstruction_rmsd_angstrom",
        "global_reconstruction_rmsd_angstrom",
        "local_reconstruction_rmsd_angstrom",
        "recon_rmsd_mean",
        "recon_rmsd_angstrom",
    )
    def __init__(self):
        super().__init__(name="ResultAnalyzer", role="AI4S 实验结果分析专家，擅长从实验输出中提取关键指标并生成分析报告")
        self.results_dir = "experiment_results"

    def _parse_json_dict(self, text: str) -> Dict[str, Any]:
        if not isinstance(text, str) or not text.strip():
            return {}

        candidates: list[str] = []
        fenced_matches = re.findall(
            r"```(?:json)?\s*(\{.*?\})\s*```",
            text,
            re.DOTALL,
        )
        candidates.extend(fenced_matches)

        raw_match = re.search(r"\{.*\}", text, re.DOTALL)
        if raw_match:
            candidates.append(raw_match.group(0))
        candidates.append(text.strip())

        for candidate in candidates:
            try:
                payload = json.loads(candidate)
            except Exception:
                continue
            if isinstance(payload, dict):
                return payload
        return {}

    def _normalize_string_list(self, value: Any) -> List[str]:
        if not isinstance(value, list):
            return []
        return [str(item).strip() for item in value if str(item).strip()]

    def _extract_entrypoint_path(self, payload: Any) -> str:
        if not isinstance(payload, dict):
            return ""
        for key in ("path", "copied_path", "original_path", "relative_path"):
            value = str(payload.get(key, "") or "").strip()
            if value:
                return value
        return ""

    def _fallback_paper_ready_closure_support(
        self,
        *,
        accepted_hypothesis: str,
        run_manifest_payload: Dict[str, Any],
        entrypoint_payloads: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        stage_evidence = (
            run_manifest_payload.get("stage_evidence", {})
            if isinstance(run_manifest_payload.get("stage_evidence", {}), dict)
            else {}
        )
        device_observation = (
            stage_evidence.get("device_observation", {})
            if isinstance(stage_evidence.get("device_observation", {}), dict)
            else {}
        )

        parameters: List[Dict[str, str]] = []
        parameter_specs = (
            (
                "requested_device",
                device_observation.get("requested_device", ""),
                "run_manifest.stage_evidence.device_observation.requested_device",
            ),
            (
                "observed_device",
                run_manifest_payload.get("observed_device", "")
                or device_observation.get("observed_device", ""),
                "run_manifest.observed_device",
            ),
            (
                "stage_name",
                run_manifest_payload.get("stage_name", ""),
                "run_manifest.stage_name",
            ),
            (
                "final_status",
                run_manifest_payload.get("final_status", ""),
                "run_manifest.final_status",
            ),
        )
        for name, value, evidence in parameter_specs:
            normalized_value = str(value or "").strip()
            if not normalized_value:
                continue
            parameters.append(
                {
                    "name": name,
                    "value": normalized_value,
                    "evidence": evidence,
                }
            )

        return {
            "paper_facing_final_hypothesis": {
                "text": str(accepted_hypothesis or "").strip(),
                "source": "fallback_original_hypothesis",
                "reconciliation_notes": [
                    "LLM reconciliation unavailable; closure keeps the accepted hypothesis text verbatim."
                ],
            },
            "executed_parameter_summary": {
                "extraction_method": "fallback_manifest_context",
                "entrypoints": [
                    self._extract_entrypoint_path(item)
                    for item in entrypoint_payloads
                    if self._extract_entrypoint_path(item)
                ],
                "parameters": parameters,
                "notes": [
                    "Fallback summary captured only manifest-backed execution context because structured LLM extraction was unavailable."
                ],
            },
        }

    def build_paper_ready_closure_support(
        self,
        *,
        accepted_hypothesis: str,
        run_manifest_payload: Dict[str, Any],
        report_text: str,
        entrypoint_payloads: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        run_manifest_payload = (
            run_manifest_payload if isinstance(run_manifest_payload, dict) else {}
        )
        normalized_entrypoints: List[Dict[str, str]] = []
        for item in entrypoint_payloads or []:
            if not isinstance(item, dict):
                continue
            path_text = self._extract_entrypoint_path(item)
            source_text = str(item.get("source_text", "") or "")
            if not path_text and not source_text.strip():
                continue
            normalized_entrypoints.append(
                {
                    "path": path_text,
                    "source_text": source_text[:6000],
                }
            )

        fallback_payload = self._fallback_paper_ready_closure_support(
            accepted_hypothesis=accepted_hypothesis,
            run_manifest_payload=run_manifest_payload,
            entrypoint_payloads=normalized_entrypoints,
        )

        prompt = f"""
TASK: Build paper-ready terminal closure support from the accepted experiment artifacts.

You must output strict JSON only.
Do not invent parameters that are not directly supported by the provided entrypoint code, run_manifest, or report.
If a value is unclear, leave it empty and mention the uncertainty in notes.

Required JSON schema:
{{
  "paper_facing_final_hypothesis": {{
    "text": "one paper-facing hypothesis paragraph",
    "source": "terminal_closure_reconciliation",
    "reconciliation_notes": ["..."]
  }},
  "executed_parameter_summary": {{
    "extraction_method": "project_llm_extraction",
    "entrypoints": ["..."],
    "parameters": [
      {{"name": "parameter_name", "value": "value", "evidence": "where it came from"}}
    ],
    "notes": ["..."]
  }}
}}

[ACCEPTED HYPOTHESIS]
{accepted_hypothesis}

[RUN MANIFEST]
{json.dumps(run_manifest_payload, ensure_ascii=False, indent=2)}

[REPORT]
{str(report_text or "")[:5000]}

[ENTRYPOINTS]
{json.dumps(normalized_entrypoints, ensure_ascii=False, indent=2)}
"""

        try:
            response = self.llm.chat(
                system_prompt=(
                    "You reconcile experiment artifacts into a paper-ready closure payload. "
                    "Return strict JSON only."
                ),
                user_prompt=prompt,
                temperature=0.1,
            )
        except Exception:
            response = ""

        parsed = self._parse_json_dict(response)
        if not parsed:
            return fallback_payload

        paper_facing_payload = parsed.get("paper_facing_final_hypothesis", {})
        if isinstance(paper_facing_payload, str):
            paper_facing_payload = {"text": paper_facing_payload}
        if not isinstance(paper_facing_payload, dict):
            paper_facing_payload = {}

        parameter_payload = parsed.get("executed_parameter_summary", {})
        if not isinstance(parameter_payload, dict):
            parameter_payload = {}

        hypothesis_text = str(paper_facing_payload.get("text", "") or "").strip()
        if not hypothesis_text:
            return fallback_payload

        entrypoints = self._normalize_string_list(
            parameter_payload.get("entrypoints", [])
        )
        if not entrypoints:
            entrypoints = [
                str(item.get("path", "") or "").strip()
                for item in normalized_entrypoints
                if str(item.get("path", "") or "").strip()
            ]

        parameters = (
            parameter_payload.get("parameters", [])
            if isinstance(parameter_payload.get("parameters", []), list)
            else []
        )
        normalized_parameters: List[Dict[str, str]] = []
        for item in parameters:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name", "") or "").strip()
            if not name:
                continue
            normalized_parameters.append(
                {
                    "name": name,
                    "value": str(item.get("value", "") or "").strip(),
                    "evidence": str(item.get("evidence", "") or "").strip(),
                }
            )

        normalized_payload = {
            "paper_facing_final_hypothesis": {
                "text": hypothesis_text,
                "source": str(
                    paper_facing_payload.get("source", "")
                    or "terminal_closure_reconciliation"
                ).strip()
                or "terminal_closure_reconciliation",
                "reconciliation_notes": self._normalize_string_list(
                    paper_facing_payload.get("reconciliation_notes", [])
                ),
            },
            "executed_parameter_summary": {
                "extraction_method": str(
                    parameter_payload.get("extraction_method", "")
                    or "project_llm_extraction"
                ).strip()
                or "project_llm_extraction",
                "entrypoints": entrypoints,
                "parameters": normalized_parameters,
                "notes": self._normalize_string_list(
                    parameter_payload.get("notes", [])
                ),
            },
        }
        if not normalized_payload["executed_parameter_summary"]["parameters"]:
            return fallback_payload
        return normalized_payload

    def _extract_logged_eval_metrics(self, text: str) -> Dict:
        if not isinstance(text, str) or not text:
            return {}

        patterns = {
            "rmsd_mean": r"rmsd_mean['\"]?\s*[:=]\s*([-+0-9.eE]+)",
            "rmsd_std": r"rmsd_std['\"]?\s*[:=]\s*([-+0-9.eE]+)",
            "clash_score_mean": r"clash_score_mean['\"]?\s*[:=]\s*([-+0-9.eE]+)",
            "energy_mean": r"energy_mean['\"]?\s*[:=]\s*([-+0-9.eE]+)",
            "energy_std": r"energy_std['\"]?\s*[:=]\s*([-+0-9.eE]+)",
        }
        metrics = {}
        for key, pattern in patterns.items():
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                try:
                    metrics[key] = float(match.group(1))
                except Exception:
                    continue
        return metrics

    def assess_scientific_utility(self, result: Dict, domain: str = "") -> Dict:
        metrics = self.get_result_metrics(result)
        stderr = result.get("stderr", "") if isinstance(result, dict) else ""
        stdout = result.get("stdout", "") if isinstance(result, dict) else ""
        metrics = {**self._extract_logged_eval_metrics(f"{stdout}\n{stderr}"), **metrics}
        metrics = self._normalize_metric_aliases(metrics)

        artifacts = result.get("artifacts", {}) if isinstance(result.get("artifacts"), dict) else {}
        data_source = artifacts.get("data_source", {}) if isinstance(artifacts.get("data_source"), dict) else {}
        technical_success = (
            result.get("runtime_status") == "completed"
            and result.get("artifact_status") == "schema_valid"
            and result.get("metric_status") == "valid"
        )
        authentic = technical_success and not bool(data_source.get("is_synthetic", True))
        config_truthful = (not result.get("config_requested")) or bool(result.get("config_applied"))
        domain_relevance = assess_dataset_domain_relevance(
            domain,
            data_source,
            latest_message=f"{stdout}\n{stderr}",
        )
        domain_relevant_data = bool(domain_relevance.get("relevant", True))

        issues = []
        recommendations = []
        scientific_useful = False
        verdict = "unknown"

        rmsd = metrics.get("rmsd_mean")
        clash = metrics.get("clash_score_mean")
        loss_series = metrics.get("loss") if isinstance(metrics.get("loss"), list) else []
        lr_series = metrics.get("learning_rate") if isinstance(metrics.get("learning_rate"), list) else []

        if not technical_success:
            verdict = "technical_failure"
            issues.append("execution_or_artifact_gate_failed")
        elif not config_truthful:
            verdict = "untruthful_config_result"
            issues.append("requested_config_not_applied")
            recommendations.append("require_configurable_main_script_and_record_config_applied")
        elif not authentic:
            verdict = "inauthentic_data_source"
            issues.append("non_real_data_or_unverified_source")
        elif not domain_relevant_data:
            verdict = "domain_mismatch"
            issues.append("dataset_domain_mismatch")
            recommendations.append("switch_to_a_real_traceable_dataset_that_matches_the_target_domain")
        elif domain == "protein_structure" or (rmsd is not None):
            if rmsd is None:
                verdict = "insufficient_scientific_signal"
                issues.append("missing_rmsd_metric")
            elif rmsd <= 5.0:
                scientific_useful = True
                verdict = "scientifically_useful"
            elif rmsd <= 15.0:
                scientific_useful = True
                verdict = "promising_but_weak"
                recommendations.append("increase_training_budget_and_validate_on_more_targets")
            else:
                verdict = "scientific_failure"
                issues.append(f"rmsd_too_high:{rmsd:.4f}")
                recommendations.append("increase_num_epochs_and_slow_learning_rate_decay")
                recommendations.append("verify_coordinate_normalization_and_loss_scale")
                if rmsd > 25.0:
                    recommendations.append("promote_best_ablation_params_into_next_tuning_round")

            if clash is not None and clash < 0.01 and rmsd is not None and rmsd > 20.0:
                issues.append("low_clash_but_high_rmsd_indicates_safe_but_inaccurate_predictions")
        else:
            scientific_useful = technical_success and authentic and config_truthful
            verdict = "technical_only"

        if loss_series and len(loss_series) >= 2:
            if float(loss_series[-1]) >= float(loss_series[0]) * 0.95:
                issues.append("training_loss_stagnant")
                recommendations.append("tune_optimizer_schedule_or_model_capacity")

        if lr_series and len(lr_series) >= 2:
            lr_start = float(lr_series[0])
            lr_end = float(lr_series[-1])
            if lr_start > 0 and lr_end < lr_start * 0.1:
                issues.append("learning_rate_decayed_too_fast")
                recommendations.append("increase_scheduler_t_max_or_disable_aggressive_decay")

        return {
            "technical_success": technical_success,
            "authentic_real_data": authentic,
            "config_truthful": config_truthful,
            "domain_relevant_data": domain_relevant_data,
            "domain_relevance": domain_relevance,
            "scientific_useful": scientific_useful,
            "verdict": verdict,
            "target_metric": "rmsd_mean" if rmsd is not None else None,
            "target_value": rmsd,
            "metrics": metrics,
            "issues": issues,
            "recommendations": list(dict.fromkeys(recommendations)),
        }

    def _normalize_metric_aliases(self, metrics: Dict) -> Dict:
        normalized = self._flatten_named_metric_entries(metrics)
        if "rmsd_mean" not in normalized:
            for key in self.RMSD_ALIASES:
                value = normalized.get(key)
                if isinstance(value, (int, float)):
                    normalized["rmsd_mean"] = float(value)
                    break
        return normalized

    def _flatten_named_metric_entries(self, metrics: Dict) -> Dict:
        normalized = dict(metrics or {})
        for metric_slot in ("primary_metric", "secondary_metric"):
            metric_entry = normalized.get(metric_slot)
            if not isinstance(metric_entry, dict):
                continue
            metric_name = str(metric_entry.get("name", "") or "").strip()
            metric_value = metric_entry.get("value")
            if metric_name and isinstance(metric_value, (int, float)):
                normalized.setdefault(metric_name, float(metric_value))
        return normalized

    def rank_results_for_optimization(self, results: List[Dict], domain: str = "") -> List[Dict]:
        ranked = []
        for i, result in enumerate(results):
            assessment = self.assess_scientific_utility(result, domain=domain)
            target_value = assessment.get("target_value")
            ranked.append({
                "index": i,
                "variant": result.get("variant", f"run_{i}"),
                "assessment": assessment,
                "sort_key": target_value if isinstance(target_value, (int, float)) else float("inf"),
                "result": result,
            })
        ranked.sort(key=lambda item: item["sort_key"])
        return ranked

    def _load_metrics_payload(self, metrics_json_path: str) -> Dict:
        if not metrics_json_path or not os.path.exists(metrics_json_path):
            return {}

        try:
            with open(metrics_json_path, 'r', encoding='utf-8') as f:
                payload = json.load(f)
            return payload if isinstance(payload, dict) else {}
        except Exception:
            return {}

    def _extract_metrics_dict_from_payload(self, payload: Dict) -> Dict:
        if not isinstance(payload, dict):
            return {}

        extracted = {}
        metadata_only_keys = {"timestamp", "status", "runtime_status", "empty_reason"}
        if any(key not in metadata_only_keys.union({"metrics"}) for key in payload):
            extracted.update(
                {
                    key: value
                    for key, value in payload.items()
                    if key not in metadata_only_keys and key != "metrics"
                }
            )

        nested = payload.get("metrics")
        if isinstance(nested, dict):
            extracted.update(nested)

        return self._normalize_metric_aliases(extracted)

    def _build_artifact_summary(self, result: Dict) -> Dict:
        if not isinstance(result, dict):
            return {}

        artifacts = result.get("artifacts", {}) if isinstance(result.get("artifacts"), dict) else {}
        return {
            "artifact_root": result.get("artifact_root", artifacts.get("artifact_root", "")),
            "metrics_json": artifacts.get("metrics_json", ""),
            "structured_metrics_json": artifacts.get("structured_metrics_json", ""),
            "dataset_manifest_json": artifacts.get("dataset_manifest_json", ""),
            "dataset_fingerprint_json": artifacts.get("dataset_fingerprint_json", ""),
            "run_manifest_json": artifacts.get("run_manifest_json", ""),
            "result_file": result.get("result_file", ""),
        }
    
    def analyze_experiment_result(self, result: Dict) -> Dict:
        stdout = result.get("stdout", "")
        stderr = result.get("stderr", "")
        status = result.get("status", "unknown")
        
        metrics = {}
        metrics = self._extract_metrics_dict_from_payload(result.get("metrics", {})) if isinstance(result.get("metrics", {}), dict) else {}
        source = "result.metrics" if metrics else "stdout"
        result_file = result.get("result_file", "")
        artifact_paths = result.get("artifacts", {}) if isinstance(result.get("artifacts"), dict) else {}
        metrics_json_candidates = []
        if artifact_paths.get("structured_metrics_json"):
            metrics_json_candidates.append(artifact_paths.get("structured_metrics_json"))
        if artifact_paths.get("metrics_json"):
            metrics_json_candidates.append(artifact_paths.get("metrics_json"))
        if result_file:
            base_dir = os.path.dirname(result_file)
            metrics_json_candidates.append(os.path.join(base_dir, "structured_metrics.json"))
            metrics_json_candidates.append(os.path.join(base_dir, "metrics.json"))

        for metrics_json in metrics_json_candidates:
            payload = self._load_metrics_payload(metrics_json)
            extracted = self._extract_metrics_dict_from_payload(payload)
            if extracted:
                metrics = extracted
                source = "metrics.json"
                break
        
        if not metrics:
            metrics = self._extract_metrics(f"{stdout}\n{stderr}")
        
        prompt = f"""
TASK: Analyze the following experiment results and provide insights.

EXPERIMENT STATUS: {status}

METRICS SOURCE: {source}
EXTRACTED METRICS:
{json.dumps(metrics, indent=2)}

STDOUT (last 1000 chars):
{stdout[-1000:]}

STDERR (last 500 chars):
{stderr[-500:]}

Please provide:
1. Success/failure assessment
2. Key observations from the metrics
3. Any warnings or issues detected
4. Recommendations for next steps
"""
        
        analysis = self.llm.chat(
            system_prompt="You are an expert at analyzing machine learning experiment results.",
            user_prompt=prompt,
            temperature=0.3
        )

        artifact_summary = self._build_artifact_summary(result)
        
        return {
            "status": status,
            "metrics": metrics,
            "metrics_source": source,
            "analysis": analysis,
            "scientific_assessment": self.assess_scientific_utility({**result, "metrics": metrics}),
            "result_file": result_file,
            "artifact_summary": artifact_summary,
        }
    
    def _extract_metrics(self, stdout: str) -> Dict:
        basic_patterns = {
            "loss": r"loss[:\s=]+([0-9.]+)",
            "accuracy": r"accuracy[:\s=]+([0-9.]+)",
            "rmse": r"RMSE[:\s=]+([0-9.]+)",
            "tm_score": r"TM-score[:\s=]+([0-9.]+)",
            "rmsd": r"RMSD[:\s=]+([0-9.]+)",
            "epoch": r"epoch[:\s]+(\d+)",
            "time": r"time[:\s=]+([0-9.]+)"
        }
        
        metrics = {}
        
        for key, pattern in basic_patterns.items():
            matches = re.findall(pattern, stdout, re.IGNORECASE)
            if matches:
                try:
                    values = [float(m) for m in matches]
                    metrics[key] = {
                        "final": values[-1],
                        "values": values[:10]
                    }
                except:
                    pass
        
        if not metrics:
            metrics = self._extract_metrics_with_llm(stdout)
        
        return metrics

    def get_result_metrics(self, result: Dict) -> Dict:
        if not isinstance(result, dict):
            return {}

        metrics = self._extract_metrics_dict_from_payload(result.get("metrics", {}))
        if isinstance(metrics, dict) and metrics:
            return self._normalize_metric_aliases(metrics)

        artifacts = result.get("artifacts", {}) if isinstance(result.get("artifacts"), dict) else {}
        for metrics_json in [artifacts.get("structured_metrics_json", ""), artifacts.get("metrics_json", "")]:
            if not metrics_json:
                continue
            payload = self._load_metrics_payload(metrics_json)
            extracted = self._extract_metrics_dict_from_payload(payload)
            if extracted:
                return self._normalize_metric_aliases(extracted)

        stdout = f"{result.get('stdout', '')}\n{result.get('stderr', '')}"
        if not isinstance(stdout, str):
            stdout = str(stdout)

        return self._normalize_metric_aliases(self._extract_metrics(stdout))
    
    def _extract_metrics_with_llm(self, stdout: str) -> Dict:
        from core.llm import LLMProvider
        llm = LLMProvider()
        
        prompt = f"""
Extract numeric metrics from the following experiment output. 
Look for patterns like: metric_name: value, metric_name = value, [metric_name] value

OUTPUT:
{stdout[:3000]}

Output as JSON with metric names as keys and their final values:
{{"metric_name": value, ...}}
Only include metrics with numeric values.
"""
        
        response = llm.chat(
            system_prompt="You extract metrics from experiment output.",
            user_prompt=prompt,
            temperature=0.1,
            timeout=30
        )
        
        if response:
            try:
                json_match = re.search(r'\{.*\}', response, re.DOTALL)
                if json_match:
                    return json.loads(json_match.group())
            except:
                pass
        
        return {}
    
    def compare_experiments(self, results: List[Dict]) -> Dict:
        comparisons = []
        
        for i, result in enumerate(results):
            analysis = self.analyze_experiment_result(result)
            analysis["variant"] = result.get("variant", f"experiment_{i}")
            comparisons.append(analysis)
        
        prompt = f"""
TASK: Compare the following ablation experiment results and determine which innovations are most effective.

RESULTS:
{json.dumps([{
    "variant": c["variant"],
    "status": c["status"],
    "metrics": c["metrics"]
} for c in comparisons], indent=2)}

Provide:
1. Ranking of variants by performance
2. Key findings about which components contribute most
3. Statistical comparison if multiple runs available
"""
        
        comparison = self.llm.chat(
            system_prompt="You compare experimental results and draw conclusions.",
            user_prompt=prompt,
            temperature=0.3
        )
        
        return {
            "comparisons": comparisons,
            "summary": comparison
        }
    
    def generate_performance_report(self, main_result: Dict, ablation_results: List[Dict]) -> str:
        prompt = f"""
TASK: Generate a comprehensive performance report for a research paper.

MAIN EXPERIMENT:
Status: {main_result.get('status')}
Metrics: {json.dumps(self.get_result_metrics(main_result), indent=2)}

ABLATION STUDIES:
{json.dumps([{
    "variant": r.get("variant"),
    "status": r.get("status"),
    "metrics": self.get_result_metrics(r)
} for r in ablation_results], indent=2)}

Generate a report in the style of a research paper experiments section:
- Present main results
- Present ablation study results in a table format
- Analyze the contribution of each component
- Discuss any unexpected results
"""
        
        report = self.llm.chat(
            system_prompt="You write research paper experiment sections.",
            user_prompt=prompt,
            temperature=0.4
        )
        
        return report or "Report generation failed."
    
    def extract_key_findings(self, results: List[Dict]) -> List[str]:
        prompt = f"""
TASK: Extract 3-5 key findings from the following experiment results.

RESULTS:
{json.dumps([{
    "variant": r.get("variant", "main"),
    "metrics": r.get("metrics", {})
} for r in results], indent=2)}

Output one finding per line, be specific and quantitative where possible.
"""
        
        response = self.llm.chat(
            system_prompt="You extract key findings from experimental data.",
            user_prompt=prompt,
            temperature=0.3
        )
        
        if response:
            findings = [line.strip() for line in response.split("\n") if line.strip()]
            return findings
        
        return []
