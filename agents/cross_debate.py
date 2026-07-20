import json
import re

from agents.base import BaseAgent
from core.settings import Config, HypothesisConfig


class CrossDebateAgent(BaseAgent):
    """Compare hypothesis candidates and extract cross-candidate evidence."""

    def __init__(self):
        super().__init__(
            name="CrossDebate",
            role="Scientific debate arbiter specializing in cross-candidate comparison for AI4S hypotheses",
        )
        self.last_analysis_metadata = {}

    def _humanize_zero_based_references(self, text: str, total_hypotheses: int) -> str:
        """Convert display-only zero-based hypothesis references into user-facing 1-based labels."""
        if not text or total_hypotheses <= 0:
            return text

        def repl(match):
            raw_number = match.group(1)
            try:
                index = int(raw_number)
            except (TypeError, ValueError):
                return match.group(0)
            if 0 <= index < total_hypotheses:
                return f"Hypothesis {index + 1}"
            return match.group(0)

        return re.sub(r"\bHypothesis\s+(\d+)\b", repl, str(text))

    def _request_cross_debate_analysis(self, prompt: str):
        response = self.llm.chat(
            self.role,
            prompt,
            temperature=0.3,
            model=Config.MODEL_NAME,
            timeout=HypothesisConfig.CROSS_DEBATE_LLM_TIMEOUT,
        )
        if response:
            try:
                json_match = re.search(r"\{.*\}", response, re.DOTALL)
                if json_match:
                    result = json.loads(json_match.group())
                    if isinstance(result, dict):
                        self.last_analysis_metadata = {
                            "context_mode": "compact" if HypothesisConfig.CROSS_DEBATE_COMPACT_CONTEXT else "raw",
                            "fallback_used": False,
                            "response_mode": "json",
                            "model_used": Config.MODEL_NAME,
                            "models_attempted": [Config.MODEL_NAME],
                        }
                        return result
            except json.JSONDecodeError:
                pass
        self.last_analysis_metadata = {
            "context_mode": "compact" if HypothesisConfig.CROSS_DEBATE_COMPACT_CONTEXT else "raw",
            "fallback_used": False,
            "response_mode": "unparsed_text" if response else "empty",
            "model_used": Config.MODEL_NAME if response else "",
            "models_attempted": [Config.MODEL_NAME],
        }
        return response or ""

    def _normalize_hypothesis_index(self, value, total_hypotheses: int) -> int:
        if isinstance(value, int):
            idx = value
        elif isinstance(value, str):
            match = re.search(r"(\d+)", value.strip())
            if match:
                number = int(match.group(1))
                idx = number - 1 if number >= 1 else 0
            else:
                idx = 0
        elif isinstance(value, dict):
            candidate = (
                value.get("idx")
                or value.get("index")
                or value.get("hypothesis")
                or value.get("id")
                or 0
            )
            return self._normalize_hypothesis_index(candidate, total_hypotheses)
        else:
            idx = 0

        if total_hypotheses <= 0:
            return 0
        return max(0, min(idx, total_hypotheses - 1))

    def debate_all_hypotheses(
        self,
        hypotheses: list,
        quality_reports: list,
        previous_debates: str = "",
        domain_key: str = "unknown",
    ) -> dict:
        """Run cross-candidate comparison and return structured analysis."""
        hypotheses_context = self._build_comparison_context(
            hypotheses,
            quality_reports,
            previous_debates,
        )

        prompt = f"""
        TASK: Perform a deep cross-candidate comparison of the following research hypotheses.

        {hypotheses_context}

        DOMAIN: {domain_key}

        REQUIREMENTS:
        1. Compare strengths and weaknesses of each hypothesis objectively.
        2. Identify the scenario where each hypothesis is the strongest fit.
        3. Detect complementary pairs that could be combined into a better synthesis.
        4. Analyze tradeoffs across novelty, feasibility, and scientific rigor.

        OUTPUT FORMAT (JSON only):
        {{
            "comparison": "Complete cross-candidate comparison report (200-400 words)",
            "pairwise_analysis": [
                {{
                    "h1_idx": 0,
                    "h2_idx": 1,
                    "winner": "h1/h2/tie",
                    "reason": "comparison rationale",
                    "key_difference": "key differentiator"
                }}
            ],
            "best_for_scenarios": {{
                "theory-first": 0,
                "engineering-first": 1,
                "data-efficiency": 0,
                "long-term-impact": 1
            }},
            "complementary_pairs": [
                {{
                    "h1_idx": 0,
                    "h2_idx": 1,
                    "synergy": "why these two are complementary (50-100 words)"
                }}
            ],
            "ranking": [0, 1],
            "key_insights": ["insight 1", "insight 2"]
        }}

        IMPORTANT:
        - Output ONLY valid JSON.
        - Use ZERO-BASED indices for all hypothesis references (`h1_idx`, `h2_idx`, `ranking`, and `best_for_scenarios`).
        - Be objective and evidence-based.
        - Consider both strengths and weaknesses.
        """

        response = self._request_cross_debate_analysis(prompt)
        if isinstance(response, dict):
            response = dict(response)
            response["comparison"] = self._humanize_zero_based_references(
                response.get("comparison", ""),
                len(hypotheses),
            )
            if isinstance(response.get("key_insights"), list):
                response["key_insights"] = [
                    self._humanize_zero_based_references(item, len(hypotheses))
                    for item in response.get("key_insights", [])
                ]
            return response
        fallback = self._fallback_analysis(hypotheses, quality_reports)
        self.last_analysis_metadata = {
            **(self.last_analysis_metadata or {}),
            "context_mode": "compact" if HypothesisConfig.CROSS_DEBATE_COMPACT_CONTEXT else "raw",
            "fallback_used": True,
            "response_mode": "validator_fallback",
        }
        return fallback

    def _truncate_text(self, text: str, limit: int) -> str:
        cleaned = re.sub(r"\s+", " ", str(text or "")).strip()
        if not cleaned:
            return ""
        if len(cleaned) <= limit:
            return cleaned
        return cleaned[: max(limit - 3, 1)].rstrip() + "..."

    def _extract_candidate_debate_excerpt(self, previous_debates: str, hypothesis_idx: int) -> str:
        if not previous_debates:
            return ""

        pattern = rf"=== Hypothesis {hypothesis_idx + 1} ===\n(.*?)(?=\n=== Hypothesis \d+ ===|\Z)"
        match = re.search(pattern, previous_debates, re.DOTALL)
        if not match:
            return ""

        return self._truncate_text(
            match.group(1).strip(),
            HypothesisConfig.CROSS_DEBATE_DEBATE_MAX_CHARS,
        )

    def _build_compact_candidate_context(
        self,
        idx: int,
        hypothesis: str,
        report,
        previous_debates: str,
    ) -> str:
        lines = [
            f"--- Hypothesis {idx + 1} ---",
            "Core hypothesis:",
            self._truncate_text(
                hypothesis,
                HypothesisConfig.CROSS_DEBATE_HYPOTHESIS_MAX_CHARS,
            ) or "N/A",
        ]

        if report:
            quality_summary = report.to_summary_dict() if hasattr(report, "to_summary_dict") else {}
            scores = quality_summary.get("scores", {}) if isinstance(quality_summary, dict) else {}
            lines.extend(
                [
                    "Validator summary:",
                    f"- Overall grade: {quality_summary.get('overall_grade', 'unknown') if isinstance(quality_summary, dict) else 'unknown'}",
                    (
                        "- Scores: "
                        f"specificity={scores.get('specificity', 'n/a')}, "
                        f"feasibility={scores.get('feasibility', 'n/a')}, "
                        f"novelty={scores.get('novelty', 'n/a')}, "
                        f"measurability={scores.get('measurability', 'n/a')}, "
                        f"claim_clarity={scores.get('claim_clarity', 'n/a')}"
                    ),
                ]
            )
            strengths = quality_summary.get("strengths", []) if isinstance(quality_summary, dict) else []
            weaknesses = quality_summary.get("weaknesses", []) if isinstance(quality_summary, dict) else []
            suggestions = quality_summary.get("improvement_suggestions", []) if isinstance(quality_summary, dict) else []
            if strengths:
                lines.append(f"- Strengths: {'; '.join([str(item) for item in strengths[:3]])}")
            if weaknesses:
                lines.append(f"- Weaknesses: {'; '.join([str(item) for item in weaknesses[:3]])}")
            if suggestions:
                lines.append(f"- Required fixes: {'; '.join([str(item) for item in suggestions[:3]])}")

        debate_excerpt = self._extract_candidate_debate_excerpt(previous_debates, idx)
        if debate_excerpt:
            lines.extend(
                [
                    "Single-candidate debate summary:",
                    debate_excerpt,
                ]
            )

        return "\n".join(lines)

    def _build_comparison_context(
        self,
        hypotheses: list,
        quality_reports: list,
        previous_debates: str,
    ) -> str:
        context = "=" * 60 + "\n"
        if HypothesisConfig.CROSS_DEBATE_COMPACT_CONTEXT:
            context += "Candidate hypotheses with compact validator/debate evidence\n"
        else:
            context += "Candidate hypotheses and validator quality summaries\n"
        context += "=" * 60 + "\n\n"

        for idx, hypothesis in enumerate(hypotheses):
            report = quality_reports[idx] if idx < len(quality_reports) else None
            if HypothesisConfig.CROSS_DEBATE_COMPACT_CONTEXT:
                context += self._build_compact_candidate_context(
                    idx,
                    hypothesis,
                    report,
                    previous_debates,
                )
                context += "\n\n"
                continue

            context += f"--- Hypothesis {idx + 1} ---\n"
            context += (
                "Content:\n"
                + self._truncate_text(
                    hypothesis,
                    HypothesisConfig.CROSS_DEBATE_HYPOTHESIS_MAX_CHARS,
                )
                + "\n\n"
            )
            if report:
                context += "Quality summary:\n"
                context += f"  - Overall grade: {report.overall_grade}\n"
                context += f"  - Specificity: {report.specificity_score:.1f}/10\n"
                context += f"  - Feasibility: {report.feasibility_score:.1f}/10\n"
                context += f"  - Novelty: {report.novelty_score:.1f}/10\n"
                context += f"  - Measurability: {report.measurability_score:.1f}/10\n"
                context += f"  - Claim clarity: {report.claim_clarity_score:.1f}/10\n\n"

        if previous_debates and not HypothesisConfig.CROSS_DEBATE_COMPACT_CONTEXT:
            context += "=" * 60 + "\n"
            context += "Previous single-candidate debates\n"
            context += "=" * 60 + "\n"
            context += (
                self._truncate_text(
                    previous_debates,
                    HypothesisConfig.CROSS_DEBATE_RAW_HISTORY_MAX_CHARS,
                )
                + "\n\n"
            )

        return context

    def _fallback_analysis(self, hypotheses: list, quality_reports: list) -> dict:
        scores = []
        for report in quality_reports:
            score = (
                report.specificity_score * 0.2
                + report.feasibility_score * 0.2
                + report.novelty_score * 0.3
                + report.measurability_score * 0.15
                + report.claim_clarity_score * 0.15
            )
            scores.append(score)

        ranking = sorted(range(len(scores)), key=lambda idx: scores[idx], reverse=True)
        fallback_winner = ranking[0] if ranking else 0

        return {
            "comparison": "Fallback cross-debate analysis based on validator quality scores only.",
            "pairwise_analysis": [],
            "best_for_scenarios": {
                "overall_best": fallback_winner,
                "theory_first": fallback_winner,
                "engineering_first": fallback_winner,
            },
            "complementary_pairs": [],
            "ranking": ranking,
            "key_insights": ["Fallback ordering used validator scores because cross-debate output was unavailable."],
        }

    def generate_cross_debate_summary(
        self,
        cross_debate_result: dict,
        hypotheses: list,
    ) -> str:
        summary = "## Third-Round Cross-Hypothesis Comparison\n\n"

        if "comparison" in cross_debate_result:
            summary += f"### Overall Comparison\n{cross_debate_result['comparison']}\n\n"

        if "ranking" in cross_debate_result:
            summary += "### Overall Ranking\n"
            for index, value in enumerate(cross_debate_result["ranking"]):
                normalized_idx = self._normalize_hypothesis_index(value, len(hypotheses))
                summary += f"{index + 1}. Hypothesis {normalized_idx + 1}\n"
            summary += "\n"

        if "key_insights" in cross_debate_result:
            summary += "### Key Insights\n"
            for insight in cross_debate_result["key_insights"]:
                summary += f"- {insight}\n"
            summary += "\n"

        complementary_pairs = cross_debate_result.get("complementary_pairs", [])
        if complementary_pairs:
            summary += "### Complementary Pairs\n"
            for pair in complementary_pairs:
                h1 = self._normalize_hypothesis_index(pair.get("h1_idx", 0), len(hypotheses)) + 1
                h2 = self._normalize_hypothesis_index(pair.get("h2_idx", 0), len(hypotheses)) + 1
                synergy = pair.get("synergy", "")
                summary += f"- Hypothesis {h1} + Hypothesis {h2}: {synergy}\n"

        return summary
