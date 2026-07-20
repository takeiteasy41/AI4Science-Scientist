from agents.base import BaseAgent
from agents.domain_adapter import DomainAdapter
from core.prompts import build_prompt, get_role
from core.settings import Config, HypothesisConfig


class CriticAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            name="Critic", 
            role=get_role("critic")
        )
        self.domain_adapter = DomainAdapter()
        self.last_debate_metadata = {}

    def _request_prompt(self, prompt: str, model_name: str = None) -> str:
        return self.llm.chat(
            self.role,
            prompt,
            temperature=0.5,
            model=model_name,
            timeout=HypothesisConfig.CRITIC_LLM_TIMEOUT,
        )

    def _build_debate_prompt(
        self,
        hypothesis: str,
        quality_report: str = "",
        previous_debate_history: str = "",
        round_num: int = 1,
        domain_key: str = "unknown",
    ) -> str:
        perspective = self.domain_adapter.get_critic_perspective(domain_key, round_num)
        if round_num == 1:
            return build_prompt(
                "critic",
                "theoretical",
                hypothesis=hypothesis,
                domain=domain_key,
                quality_report=quality_report,
                history=previous_debate_history,
                perspective=perspective,
            )
        return build_prompt(
            "critic",
            "implementation",
            hypothesis=hypothesis,
            domain=domain_key,
            quality_report=quality_report,
            history=previous_debate_history,
            perspective=perspective,
        )

    def debate_hypothesis(self, hypothesis: str, quality_report: str = "", previous_debate_history: str = "", round_num: int = 1, domain_key: str = "unknown") -> str:
        prompt = self._build_debate_prompt(
            hypothesis=hypothesis,
            quality_report=quality_report,
            previous_debate_history=previous_debate_history,
            round_num=round_num,
            domain_key=domain_key,
        )
        response = self._request_prompt(prompt, Config.MODEL_NAME)
        self.last_debate_metadata = {
            "primary_model": Config.MODEL_NAME,
            "model_used": Config.MODEL_NAME if response else "",
            "fallback_attempted": False,
            "fallback_used": False,
            "response_received": bool(response),
        }
        return response
