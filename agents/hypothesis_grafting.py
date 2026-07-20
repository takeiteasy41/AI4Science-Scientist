import json
import re

from agents.base import BaseAgent
from core.settings import Config, HypothesisConfig


class HypothesisGraftingAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            name="HypothesisGrafting",
            role="AI4S hypothesis synthesis specialist combining complementary candidate ideas into stronger proposals",
        )

    def _chat_json_with_fallback(self, prompt: str, temperature: float, timeout: int):
        response = self.llm.chat(
            self.role,
            prompt,
            temperature=temperature,
            model=Config.MODEL_NAME,
            timeout=timeout,
        )
        if not response:
            return None
        try:
            json_match = re.search(r"\{.*\}", response, re.DOTALL)
            if json_match:
                result = json.loads(json_match.group())
                if isinstance(result, dict):
                    return result
        except json.JSONDecodeError:
            return None
        return None

    def _normalize_index(self, value, total: int, default: int = 0) -> int:
        if total <= 0:
            return 0

        idx = default
        if isinstance(value, int):
            idx = value
        elif isinstance(value, str):
            match = re.search(r"(\d+)", value)
            if match:
                number = int(match.group(1))
                idx = number - 1 if number >= 1 else 0

        return max(0, min(idx, total - 1))

    def graft_hypotheses(
        self,
        hypotheses: list,
        cross_debate_result: dict,
        domain_key: str = "unknown",
    ) -> dict:
        if not cross_debate_result.get("complementary_pairs"):
            return {
                "grafted_hypotheses": [],
                "grafting_reports": ["No complementary hypothesis pairs were identified."],
            }

        complementary_pairs = cross_debate_result["complementary_pairs"]
        grafted = []
        reports = []

        for pair in complementary_pairs[:2]:
            h1_idx = self._normalize_index(pair.get("h1_idx", 0), len(hypotheses), default=0)
            h2_idx = self._normalize_index(pair.get("h2_idx", 1), len(hypotheses), default=1)
            synergy = pair.get("synergy", "")

            if h1_idx >= len(hypotheses) or h2_idx >= len(hypotheses):
                continue

            result = self._graft_two_hypotheses(
                hypotheses[h1_idx],
                hypotheses[h2_idx],
                synergy,
                domain_key,
            )
            if not result:
                continue

            grafted_text = result.get("grafted_hypothesis", "")
            if grafted_text:
                if isinstance(grafted_text, str):
                    grafted.append(grafted_text)
                else:
                    try:
                        grafted.append(json.dumps(grafted_text, ensure_ascii=False))
                    except Exception:
                        grafted.append(str(grafted_text))

            report_text = result.get("report")
            if not report_text:
                improvements = result.get("improvements", [])
                improvements_text = "; ".join([str(item) for item in improvements[:3]]) if isinstance(improvements, list) else str(improvements)
                report_text = (
                    f"from_h1: {result.get('from_h1', '')}; "
                    f"from_h2: {result.get('from_h2', '')}; "
                    f"novelty: {result.get('novelty', '')}; "
                    f"feasibility: {result.get('feasibility', '')}; "
                    f"improvements: {improvements_text}"
                ).strip()
            reports.append(report_text)

        return {
            "grafted_hypotheses": grafted,
            "grafting_reports": reports,
        }

    def _graft_two_hypotheses(
        self,
        h1: str,
        h2: str,
        synergy_context: str,
        domain_key: str,
    ) -> dict:
        prompt = f"""
        TASK: Combine the strongest parts of the following two hypotheses into a new, stronger hypothesis.

        Hypothesis A:
        {h1[:1000]}

        ---

        Hypothesis B:
        {h2[:1000]}

        ---

        Synergy context from cross-debate:
        {synergy_context}

        DOMAIN: {domain_key}

        REQUIREMENTS:
        1. Preserve the core innovations from both source hypotheses.
        2. Resolve the key limitations of each source hypothesis.
        3. Ensure the new hypothesis remains feasible and testable.
        4. The new hypothesis should be stronger than either source candidate alone.

        OUTPUT FORMAT (JSON):
        {{
            "grafted_hypothesis": "complete grafted hypothesis",
            "from_h1": "what is preserved from hypothesis A",
            "from_h2": "what is preserved from hypothesis B",
            "improvements": ["improvement 1", "improvement 2"],
            "novelty": "main novelty gain",
            "feasibility": "feasibility assessment"
        }}

        LANGUAGE: English only
        """

        result = self._chat_json_with_fallback(
            prompt,
            temperature=0.5,
            timeout=HypothesisConfig.GRAFTING_LLM_TIMEOUT,
        )
        if not result:
            return None

        if "report" not in result:
            improvements = result.get("improvements", [])
            improvements_text = "; ".join([str(item) for item in improvements[:3]]) if isinstance(improvements, list) else str(improvements)
            result["report"] = (
                f"from_h1: {result.get('from_h1', '')}; "
                f"from_h2: {result.get('from_h2', '')}; "
                f"novelty: {result.get('novelty', '')}; "
                f"feasibility: {result.get('feasibility', '')}; "
                f"improvements: {improvements_text}"
            ).strip()
        return result

    def evaluate_grafted(
        self,
        original_hypotheses: list,
        grafted_hypotheses: list,
        domain_key: str = "unknown",
    ) -> dict:
        if not grafted_hypotheses:
            return {"verdict": "no_grafted", "reason": "No grafted hypothesis to evaluate."}

        prompt = f"""
        TASK: Evaluate whether any grafted hypothesis is better than the original hypotheses.

        ORIGINAL HYPOTHESES:
        {chr(10).join([f'Hypothesis {i + 1}: {h[:500]}' for i, h in enumerate(original_hypotheses)])}

        GRAFTED HYPOTHESES:
        {chr(10).join([f'Grafted {i + 1}: {h[:500]}' for i, h in enumerate(grafted_hypotheses)])}

        DOMAIN: {domain_key}

        OUTPUT FORMAT (JSON):
        {{
            "verdict": "use_grafted / use_original / use_best_of_both",
            "best_hypothesis": "full text of the best hypothesis",
            "reason": "selection rationale",
            "ranking": [
                {{"hypothesis": "original_1/original_2/grafted_1", "score": 8.5, "reason": "..."}}
            ]
        }}

        CRITERIA:
        - Novelty: 35%
        - Soundness: 25%
        - Feasibility: 25%
        - Impact: 15%
        """

        result = self._chat_json_with_fallback(
            prompt,
            temperature=0.3,
            timeout=HypothesisConfig.GRAFT_EVALUATION_LLM_TIMEOUT,
        )
        if not result:
            return {"verdict": "use_original", "reason": "Graft evaluation failed, so the pipeline keeps the original candidates."}

        return result
