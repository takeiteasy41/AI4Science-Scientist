import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List

from agents.base import BaseAgent
from agents.domain_adapter import DomainAdapter
from core.settings import HypothesisConfig


@dataclass
class QualityReport:
    specificity_score: float
    feasibility_score: float
    novelty_score: float
    measurability_score: float
    claim_clarity_score: float
    overall_grade: str
    feedback: List[str]
    strengths: List[str]
    weaknesses: List[str]
    quality_flags: Dict[str, Any] = field(default_factory=dict)
    critical_risks: List[str] = field(default_factory=list)

    def to_summary_dict(self) -> Dict[str, Any]:
        return {
            "overall_grade": self.overall_grade,
            "scores": {
                "specificity": self.specificity_score,
                "feasibility": self.feasibility_score,
                "novelty": self.novelty_score,
                "measurability": self.measurability_score,
                "claim_clarity": self.claim_clarity_score,
            },
            "strengths": self.strengths[:3],
            "weaknesses": self.weaknesses[:3],
            "improvement_suggestions": self.feedback[:5],
            "quality_flags": dict(self.quality_flags or {}),
            "critical_risks": list(self.critical_risks[:4]),
        }

    def to_summary_block(self) -> str:
        return (
            f"Grade: {self.overall_grade}\n"
            f"- Specificity: {self.specificity_score:.1f}/10\n"
            f"- Feasibility: {self.feasibility_score:.1f}/10\n"
            f"- Novelty: {self.novelty_score:.1f}/10\n"
            f"- Measurability: {self.measurability_score:.1f}/10\n"
            f"- Claim clarity: {self.claim_clarity_score:.1f}/10\n"
            f"- Strengths: {', '.join(self.strengths[:3]) or 'None'}\n"
            f"- Weaknesses: {', '.join(self.weaknesses[:3]) or 'None'}\n"
            f"- Suggestions: {', '.join(self.feedback[:5]) or 'None'}\n"
            f"- Critical risks: {', '.join(self.critical_risks[:3]) or 'None'}"
        )

    def __str__(self) -> str:
        return self.to_summary_block()


class HypothesisQualityValidator(BaseAgent):
    def __init__(self):
        super().__init__(name="HypothesisValidator", role="AI4S research quality evaluator")
        self.domain_adapter = DomainAdapter()
        self.grade_thresholds = {
            "A": HypothesisConfig.GRADE_A_MIN,
            "B": HypothesisConfig.GRADE_B_MIN,
            "C": HypothesisConfig.GRADE_C_MIN,
            "D": 0.0,
        }

    def validate(self, hypothesis: str, domain_key: str = "unknown") -> QualityReport:
        prompt = self._build_validation_prompt(hypothesis, domain_key)
        response = self.llm.chat(
            system_prompt=self.role,
            user_prompt=prompt,
            temperature=0.2,
            timeout=HypothesisConfig.VALIDATION_TIMEOUT,
        )

        if not response:
            return self._default_report("Validator returned an empty response.")

        return self._parse_evaluation(response)

    def _build_validation_prompt(self, hypothesis: str, domain_key: str = "unknown") -> str:
        domain_context = self.domain_adapter.get_domain_context(domain_key)
        return f"""
        TASK: Evaluate the following AI4S research hypothesis with strict structured quality control.

        HYPOTHESIS:
        {hypothesis}

        TARGET DOMAIN: {domain_context['name']}
        DOMAIN METRICS: {domain_context['metrics']}
        DOMAIN GAPS: {', '.join(domain_context.get('key_gaps', [])[:5])}

        Evaluate these dimensions on a 0-10 scale:
        1. specificity: clarity, architectural detail, explicit method definition
        2. feasibility: implementability with realistic data/compute and no obvious showstoppers
        3. novelty: meaningful difference from strong baselines or SOTA
        4. measurability: baselines, metrics, protocol, and failure conditions are explicit
        5. claim_clarity: theoretical vs empirical claims are separated, components are independently verifiable, and falsifiability is explicit

        HARD QUALITY EXPECTATIONS:
        - Penalize missing falsifiability conditions.
        - Penalize missing baseline or missing validation metrics.
        - Penalize hypotheses that blur guaranteed claims vs expected empirical outcomes.
        - Penalize tightly coupled designs where sub-claims cannot be isolated.

        OUTPUT FORMAT (JSON ONLY):
        {{
          "scores": {{
            "specificity": {{"score": 0-10, "reason": "short justification"}},
            "feasibility": {{"score": 0-10, "reason": "short justification"}},
            "novelty": {{"score": 0-10, "reason": "short justification"}},
            "measurability": {{"score": 0-10, "reason": "short justification"}},
            "claim_clarity": {{"score": 0-10, "reason": "short justification"}}
          }},
          "strengths": ["strength 1", "strength 2"],
          "weaknesses": ["weakness 1", "weakness 2"],
          "improvement_suggestions": ["suggestion 1", "suggestion 2"],
          "quality_flags": {{
            "theoretical_empirical_separation": "clear/partial/unclear",
            "independent_verifiability": true,
            "falsifiability_present": true,
            "baseline_defined": true,
            "metrics_defined": true,
            "benchmark_hygiene": "clear/reference_only/unclear",
            "ablation_isolation": "clear/partial/unclear",
            "data_leakage_controls": "clear/partial/unclear",
            "compute_realism": "realistic/unclear/unrealistic",
            "adjacent_benchmark_dependency": true
          }},
          "critical_risks": ["risk 1", "risk 2"]
        }}

        REQUIREMENTS:
        - Return ONLY valid JSON.
        - All five score objects must be present.
        - Use empty arrays instead of omitting list fields.
        - If evidence is missing, lower the score instead of assuming it exists.
        """

    def _parse_evaluation(self, evaluation_text: str) -> QualityReport:
        parsed = self._extract_json_payload(evaluation_text)
        if parsed is not None:
            return self._parse_structured_evaluation(parsed)

        if HypothesisConfig.VALIDATOR_REQUIRE_STRICT_JSON:
            return self._default_report("Structured validator JSON parsing failed.")

        return self._parse_legacy_evaluation(evaluation_text)

    def _extract_json_payload(self, evaluation_text: str):
        if not evaluation_text or not isinstance(evaluation_text, str):
            return None

        candidate_json_texts = []
        fenced_matches = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", evaluation_text, re.DOTALL)
        candidate_json_texts.extend(fenced_matches)

        json_match = re.search(r"\{.*\}", evaluation_text, re.DOTALL)
        if json_match:
            candidate_json_texts.append(json_match.group(0))

        candidate_json_texts.append(evaluation_text.strip())

        for json_text in candidate_json_texts:
            try:
                result = json.loads(json_text)
            except Exception:
                continue
            if isinstance(result, dict):
                return result

        return None

    def _parse_structured_evaluation(self, payload: Dict[str, Any]) -> QualityReport:
        scores = payload.get("scores")
        if not isinstance(scores, dict):
            return self._default_report("Structured validator response is missing scores.")

        required_dimensions = [
            "specificity",
            "feasibility",
            "novelty",
            "measurability",
            "claim_clarity",
        ]

        score_values = {}
        missing_dimensions = []
        for dimension in required_dimensions:
            score_entry = scores.get(dimension)
            if not isinstance(score_entry, dict) or "score" not in score_entry:
                missing_dimensions.append(dimension)
                continue
            score_values[dimension] = self._coerce_score(score_entry.get("score"))

        if missing_dimensions:
            return self._default_report(
                f"Structured validator response is missing required dimensions: {', '.join(missing_dimensions)}."
            )

        strengths = self._normalize_text_list(payload.get("strengths"))
        weaknesses = self._normalize_text_list(payload.get("weaknesses"))
        feedback = self._normalize_text_list(payload.get("improvement_suggestions"))
        critical_risks = self._normalize_text_list(payload.get("critical_risks"))
        quality_flags = payload.get("quality_flags", {})
        if not isinstance(quality_flags, dict):
            quality_flags = {}

        if not quality_flags.get("falsifiability_present", False):
            weaknesses.insert(0, "Missing or weak falsifiability conditions.")
            feedback.insert(0, "Specify the exact experimental outcome that would invalidate the hypothesis.")
        if not quality_flags.get("baseline_defined", False):
            weaknesses.insert(0, "Baseline comparison is missing or vague.")
            feedback.insert(0, "Name explicit baselines and comparison protocol.")
        if not quality_flags.get("metrics_defined", False):
            weaknesses.insert(0, "Validation metrics are missing or underspecified.")
            feedback.insert(0, "Define measurable success metrics and evaluation criteria.")
        if quality_flags.get("theoretical_empirical_separation", "unclear") == "unclear":
            weaknesses.insert(0, "Theoretical and empirical claims are not cleanly separated.")
            feedback.insert(0, "Label guaranteed claims separately from empirical expectations.")
        if not quality_flags.get("independent_verifiability", False):
            weaknesses.insert(0, "Innovation components are not independently verifiable.")
            feedback.insert(0, "Decompose the design so each component can be tested in isolation.")

        benchmark_hygiene = self._normalize_enum_flag(
            quality_flags.get("benchmark_hygiene", ""),
            {"clear", "reference_only", "unclear"},
            default="unclear",
        )
        ablation_isolation = self._normalize_enum_flag(
            quality_flags.get("ablation_isolation", ""),
            {"clear", "partial", "unclear"},
            default="unclear",
        )
        data_leakage_controls = self._normalize_enum_flag(
            quality_flags.get("data_leakage_controls", ""),
            {"clear", "partial", "unclear"},
            default="unclear",
        )
        compute_realism = self._normalize_enum_flag(
            quality_flags.get("compute_realism", ""),
            {"realistic", "unclear", "unrealistic"},
            default="unclear",
        )
        adjacent_benchmark_dependency = self._coerce_bool(
            quality_flags.get("adjacent_benchmark_dependency", False)
        )

        if benchmark_hygiene == "reference_only":
            self._apply_penalty(score_values, "measurability", 1.0)
            self._apply_penalty(score_values, "claim_clarity", 0.5)
            self._prepend_unique(weaknesses, "Benchmark evidence relies on adjacent/reference-only comparisons.")
            self._prepend_unique(feedback, "Promote the benchmark target to an exact protocol-aligned reference before making strong claims.")
        elif benchmark_hygiene == "unclear":
            self._apply_penalty(score_values, "measurability", 1.5)
            self._apply_penalty(score_values, "claim_clarity", 1.0)
            self._prepend_unique(weaknesses, "Benchmark hygiene is unclear or under-specified.")
            self._prepend_unique(feedback, "Specify the exact benchmark, split, metric, and source of truth for comparison.")

        if ablation_isolation == "partial":
            self._apply_penalty(score_values, "specificity", 0.5)
            self._apply_penalty(score_values, "claim_clarity", 0.5)
            self._prepend_unique(weaknesses, "Ablation plan only partially isolates the proposed components.")
            self._prepend_unique(feedback, "Add matched-capacity ablations that isolate each novel component.")
        elif ablation_isolation == "unclear":
            self._apply_penalty(score_values, "specificity", 1.0)
            self._apply_penalty(score_values, "claim_clarity", 1.5)
            self._prepend_unique(weaknesses, "Ablation and attribution strategy is unclear.")
            self._prepend_unique(feedback, "Define component-isolation experiments and matched simpler baselines.")

        if data_leakage_controls == "partial":
            self._apply_penalty(score_values, "feasibility", 0.5)
            self._apply_penalty(score_values, "measurability", 0.5)
            self._prepend_unique(weaknesses, "Leakage and confound controls are only partially specified.")
            self._prepend_unique(feedback, "Strengthen split rules and confound controls for homologs, constructs, and metadata shortcuts.")
        elif data_leakage_controls == "unclear":
            self._apply_penalty(score_values, "feasibility", 1.0)
            self._apply_penalty(score_values, "measurability", 1.0)
            self._prepend_unique(weaknesses, "Leakage and confound controls are missing or unclear.")
            self._prepend_unique(feedback, "Specify family-level splits, leakage barriers, and confound stress tests.")

        if compute_realism == "unclear":
            self._apply_penalty(score_values, "feasibility", 1.0)
            self._prepend_unique(weaknesses, "Compute budget and runtime realism are unclear.")
            self._prepend_unique(feedback, "State the hardware budget, runtime envelope, and implementation scope for the MVP.")
        elif compute_realism == "unrealistic":
            self._apply_penalty(score_values, "feasibility", 2.0)
            self._prepend_unique(weaknesses, "Compute assumptions appear unrealistic for the claimed MVP.")
            self._prepend_unique(feedback, "Reduce the MVP scope or give a realistic compute plan with bounded resource usage.")

        if adjacent_benchmark_dependency:
            self._apply_penalty(score_values, "measurability", 1.0)
            self._apply_penalty(score_values, "claim_clarity", 0.5)
            self._prepend_unique(critical_risks, "Adjacent benchmark references may be treated as if they were exact targets.")
            self._prepend_unique(feedback, "Separate adjacent benchmark references from exact success criteria and objective thresholds.")

        quality_flags = {
            **quality_flags,
            "benchmark_hygiene": benchmark_hygiene,
            "ablation_isolation": ablation_isolation,
            "data_leakage_controls": data_leakage_controls,
            "compute_realism": compute_realism,
            "adjacent_benchmark_dependency": adjacent_benchmark_dependency,
        }

        overall_grade = self._calculate_grade(
            specificity=score_values["specificity"],
            feasibility=score_values["feasibility"],
            novelty=score_values["novelty"],
            measurability=score_values["measurability"],
            claim_clarity=score_values["claim_clarity"],
        )

        return QualityReport(
            specificity_score=score_values["specificity"],
            feasibility_score=score_values["feasibility"],
            novelty_score=score_values["novelty"],
            measurability_score=score_values["measurability"],
            claim_clarity_score=score_values["claim_clarity"],
            overall_grade=overall_grade,
            feedback=feedback[:5],
            strengths=strengths[:3],
            weaknesses=weaknesses[:3],
            quality_flags=quality_flags,
            critical_risks=critical_risks[:4],
        )

    def _parse_legacy_evaluation(self, evaluation_text: str) -> QualityReport:
        specificity_match = re.search(r"SPECIFICITY:\s*(\d+(?:\.\d+)?)", evaluation_text, re.IGNORECASE)
        feasibility_match = re.search(r"FEASIBILITY:\s*(\d+(?:\.\d+)?)", evaluation_text, re.IGNORECASE)
        novelty_match = re.search(r"NOVELTY:\s*(\d+(?:\.\d+)?)", evaluation_text, re.IGNORECASE)
        measurability_match = re.search(r"MEASURABILITY:\s*(\d+(?:\.\d+)?)", evaluation_text, re.IGNORECASE)
        claim_clarity_match = re.search(r"CLAIM CLARITY:\s*(\d+(?:\.\d+)?)", evaluation_text, re.IGNORECASE)

        default_score = HypothesisConfig.DEFAULT_SCORE
        specificity = float(specificity_match.group(1)) if specificity_match else default_score
        feasibility = float(feasibility_match.group(1)) if feasibility_match else default_score
        novelty = float(novelty_match.group(1)) if novelty_match else default_score
        measurability = float(measurability_match.group(1)) if measurability_match else default_score
        claim_clarity = float(claim_clarity_match.group(1)) if claim_clarity_match else 0.0

        suggestions = re.findall(
            r"IMPROVEMENT SUGGESTIONS:(.*?)(?:STRENGTHS:|$)",
            evaluation_text,
            re.DOTALL | re.IGNORECASE,
        )
        feedback = []
        if suggestions:
            feedback = [s.strip() for s in suggestions[0].split("-") if s.strip()]

        strengths = []
        if "STRENGTHS:" in evaluation_text:
            strengths_match = re.findall(
                r"-\s*(.+?)(?:\n|$)",
                evaluation_text.split("STRENGTHS:")[1].split("WEAKNESSES:")[0],
            )
            strengths = [s.strip() for s in strengths_match if s.strip()]

        weaknesses = []
        if "WEAKNESSES:" in evaluation_text:
            weaknesses_match = re.findall(
                r"-\s*(.+?)(?:\n|$)",
                evaluation_text.split("WEAKNESSES:")[1].split("IMPROVEMENT")[0],
            )
            weaknesses = [s.strip() for s in weaknesses_match if s.strip()]

        overall_grade = self._calculate_grade(
            specificity=specificity,
            feasibility=feasibility,
            novelty=novelty,
            measurability=measurability,
            claim_clarity=claim_clarity,
        )

        return QualityReport(
            specificity_score=specificity,
            feasibility_score=feasibility,
            novelty_score=novelty,
            measurability_score=measurability,
            claim_clarity_score=claim_clarity,
            overall_grade=overall_grade,
            feedback=feedback[:5],
            strengths=strengths[:3],
            weaknesses=weaknesses[:3],
            quality_flags={},
            critical_risks=[],
        )

    def _calculate_grade(
        self,
        specificity: float,
        feasibility: float,
        novelty: float,
        measurability: float,
        claim_clarity: float,
    ) -> str:
        scores = [specificity, feasibility, novelty, measurability, claim_clarity]

        if (
            all(score >= self.grade_thresholds["A"] for score in scores)
            and feasibility >= HypothesisConfig.MIN_FEASIBILITY_FOR_A
            and claim_clarity >= HypothesisConfig.MIN_CLAIM_CLARITY_FOR_A
        ):
            return "A"

        if (
            sum(1 for score in scores if score >= self.grade_thresholds["B"]) >= 4
            and feasibility >= HypothesisConfig.MIN_FEASIBILITY_FOR_B
            and claim_clarity >= HypothesisConfig.MIN_CLAIM_CLARITY_FOR_B
        ):
            return "B"

        if sum(1 for score in scores if score >= self.grade_thresholds["C"]) >= 3:
            return "C"

        return "D"

    def _coerce_score(self, value) -> float:
        try:
            score = float(value)
        except (TypeError, ValueError):
            score = 0.0
        return max(0.0, min(10.0, score))

    def _normalize_text_list(self, value) -> List[str]:
        if not isinstance(value, list):
            return []
        normalized = []
        for item in value:
            text = str(item or "").strip()
            if text:
                normalized.append(text)
        return normalized

    def _normalize_enum_flag(self, value, allowed: set[str], default: str) -> str:
        normalized = str(value or "").strip().lower()
        if normalized in allowed:
            return normalized
        return default

    def _coerce_bool(self, value) -> bool:
        if isinstance(value, bool):
            return value
        return str(value or "").strip().lower() in {"1", "true", "yes", "y"}

    def _apply_penalty(self, scores: Dict[str, float], dimension: str, penalty: float) -> None:
        if dimension not in scores:
            return
        scores[dimension] = max(0.0, min(10.0, scores[dimension] - max(0.0, penalty)))

    def _prepend_unique(self, values: List[str], message: str) -> None:
        normalized = str(message or "").strip()
        if not normalized:
            return
        if normalized in values:
            values.remove(normalized)
        values.insert(0, normalized)

    def _default_report(self, reason: str) -> QualityReport:
        return QualityReport(
            specificity_score=0.0,
            feasibility_score=0.0,
            novelty_score=0.0,
            measurability_score=0.0,
            claim_clarity_score=0.0,
            overall_grade="D",
            feedback=[reason, "Please regenerate or refine the hypothesis with explicit structure and validation criteria."],
            strengths=[],
            weaknesses=["Structured validation failed."],
            quality_flags={},
            critical_risks=[],
        )

    def _is_structured_failure_report(self, report: QualityReport) -> bool:
        if not isinstance(report, QualityReport):
            return True
        failure_feedback = " ".join([str(item) for item in report.feedback or []]).lower()
        failure_weaknesses = " ".join([str(item) for item in report.weaknesses or []]).lower()
        return (
            report.overall_grade == "D"
            and report.specificity_score == 0.0
            and report.feasibility_score == 0.0
            and report.novelty_score == 0.0
            and report.measurability_score == 0.0
            and report.claim_clarity_score == 0.0
            and (
                "structured validation failed" in failure_weaknesses
                or "validator returned an empty response" in failure_feedback
                or "structured validator" in failure_feedback
            )
        )

    def is_acceptable(self, hypothesis: str, domain_key: str = "unknown", min_grade: str = "C") -> bool:
        report = self.validate(hypothesis, domain_key)
        grade_order = {"D": 0, "C": 1, "B": 2, "A": 3}
        return grade_order.get(report.overall_grade, 0) >= grade_order.get(min_grade, 1)

    def batch_validate(self, hypotheses: List[str], domain_key: str = "unknown") -> List[QualityReport]:
        if not hypotheses:
            return []

        if not HypothesisConfig.USE_BATCH_VALIDATION or len(hypotheses) == 1:
            return [self.validate(hypotheses_item, domain_key) for hypotheses_item in hypotheses]

        requests_list = [
            {
                "system": self.role,
                "user": self._build_validation_prompt(hypotheses_item, domain_key),
                "temperature": 0.2,
                "timeout": HypothesisConfig.VALIDATION_TIMEOUT,
            }
            for hypotheses_item in hypotheses
        ]

        responses = self.llm.chat_batch(requests_list)
        reports = []
        for idx, response in enumerate(responses):
            if not response:
                fallback_report = self._default_report("Validator returned an empty response.")
                if HypothesisConfig.BATCH_VALIDATION_SINGLE_FALLBACK:
                    fallback_report = self.validate(hypotheses[idx], domain_key)
                reports.append(fallback_report)
                continue
            parsed_report = self._parse_evaluation(response)
            if (
                HypothesisConfig.BATCH_VALIDATION_SINGLE_FALLBACK
                and self._is_structured_failure_report(parsed_report)
            ):
                parsed_report = self.validate(hypotheses[idx], domain_key)
            reports.append(parsed_report)
        return reports

    def get_best_hypothesis(self, hypotheses: List[QualityReport]) -> int:
        if not hypotheses:
            return 0

        scored = [
            (
                idx,
                sum(
                    [
                        report.specificity_score,
                        report.feasibility_score,
                        report.novelty_score,
                        report.measurability_score,
                        report.claim_clarity_score,
                    ]
                ),
            )
            for idx, report in enumerate(hypotheses)
        ]
        return max(scored, key=lambda item: item[1])[0]
