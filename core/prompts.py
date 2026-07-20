from typing import Dict, List, Optional

from core.settings import HypothesisConfig


class PromptBuilder:
    """
    定向Prompt构建器 - 按需组装，避免冗余
    核心原则：
    1. Role简短有力（<80字符）
    2. 任务聚焦（<400字符）
    3. 按需加载上下文
    """
    
    @staticmethod
    def generator_role() -> str:
        return "AI4S researcher: deep learning + natural sciences. Publish in Nature/Science."
    
    @staticmethod
    def generator_analyze_sota(context: str) -> str:
        return f"""Analyze SOTA code:
{context}

Output (4 bullet points):
- Architecture: entry points, model layers
- Scientific method: DFT/MD/Protein Folding, inductive bias
- Strengths: why SOTA
- Gaps: OOD, efficiency trade-offs"""

    @staticmethod
    def generator_propose(goal: str, sota: str, literature: str, n: int = 3) -> str:
        context_parts = []
        if sota:
            context_parts.append(f"SOTA: {sota[:300]}")
        if literature:
            context_parts.append(f"Literature: {literature[:300]}")
        
        context = "\n".join(context_parts) if context_parts else "No prior context."
        
        return f"""Propose {n} hypotheses for: {goal}

Context:
{context}

Requirements:
1. Scientific-ML fusion (AI + physics/chemistry)
2. Theoretical justification
3. Implementation feasibility

Output format:
--- Hypothesis 1 ---
Core: [1 sentence]
Method: [2-3 sentences]
Why works: [1 sentence]"""

    @staticmethod
    def generator_debate(hypothesis: str, critique: str, history: str = "") -> str:
        history_part = f"History:\n{history}\n" if history else ""
        return f"""Hypothesis: {hypothesis[:500]}

{history_part}Critique: {critique[:500]}

Rebuttal (150 words):
1. Defend with theory
2. Fix if valid
3. Emphasize impact"""

    @staticmethod
    def generator_evolve(winner: str, critiques: str) -> str:
        return f"""Refine hypothesis:
{winner[:500]}

Fixes needed:
{critiques[:500]}

Output: Final refined hypothesis with methodology and evaluation metrics."""

    @staticmethod
    def critic_role() -> str:
        return "Senior peer reviewer for AI4S. Evaluate rigor, novelty, feasibility."

    @staticmethod
    def _truncate_block(text: str, limit: int) -> str:
        text = str(text or "").strip()
        if not text:
            return "None"
        if len(text) <= limit:
            return text
        return text[:limit].rstrip() + "..."
    
    @classmethod
    def critic_theoretical(
        cls,
        hypothesis: str,
        domain: str = "unknown",
        quality_report: str = "",
        history: str = "",
        perspective: str = "",
    ) -> str:
        quality_block = cls._truncate_block(
            quality_report if HypothesisConfig.CRITIC_USE_QUALITY_REPORT else "",
            HypothesisConfig.CRITIC_QUALITY_REPORT_MAX_CHARS,
        )
        history_block = cls._truncate_block(
            history if HypothesisConfig.CRITIC_USE_DEBATE_HISTORY else "",
            HypothesisConfig.CRITIC_DEBATE_HISTORY_MAX_CHARS,
        )
        perspective_block = cls._truncate_block(
            perspective,
            HypothesisConfig.CRITIC_PERSPECTIVE_MAX_CHARS,
        )
        return f"""Critique hypothesis (Theoretical):

Hypothesis:
{cls._truncate_block(hypothesis, 1200)}

Domain: {domain}

Structured quality gate:
{quality_block}

Previous debate history:
{history_block}

Domain-specific critique lens:
{perspective_block}

Task:
Identify the most important unresolved theoretical risks for this hypothesis.
- Prioritize weaknesses exposed by the quality gate.
- If previous debate history exists, avoid repeating points that were already resolved.
- If you repeat a prior concern, explicitly explain why it remains unresolved.
- Focus on scientific validity, hidden assumptions, falsifiability, and internal consistency.
- Prefer concrete failure modes over generic reviewer language.

Output format:
1. [Severity: High/Medium] Issue title
   Why it matters: ...
   Evidence: ...
   What would strengthen it: ...
2. ...
3. ...

Return exactly 3 critique items."""

    @classmethod
    def critic_implementation(
        cls,
        hypothesis: str,
        domain: str = "unknown",
        quality_report: str = "",
        history: str = "",
        perspective: str = "",
    ) -> str:
        quality_block = cls._truncate_block(
            quality_report if HypothesisConfig.CRITIC_USE_QUALITY_REPORT else "",
            HypothesisConfig.CRITIC_QUALITY_REPORT_MAX_CHARS,
        )
        history_block = cls._truncate_block(
            history if HypothesisConfig.CRITIC_USE_DEBATE_HISTORY else "",
            HypothesisConfig.CRITIC_DEBATE_HISTORY_MAX_CHARS,
        )
        perspective_block = cls._truncate_block(
            perspective,
            HypothesisConfig.CRITIC_PERSPECTIVE_MAX_CHARS,
        )
        return f"""Critique hypothesis (Implementation):

Hypothesis:
{cls._truncate_block(hypothesis, 1200)}

Domain: {domain}

Structured quality gate:
{quality_block}

Previous debate history:
{history_block}

Domain-specific critique lens:
{perspective_block}

Task:
Identify the most important unresolved implementation and evaluation risks for this hypothesis.
- Prioritize weaknesses exposed by the quality gate.
- If previous debate history exists, avoid repeating points that were already resolved.
- If you repeat a prior concern, explicitly explain why it remains unresolved.
- Focus on data realism, compute feasibility, benchmark validity, reproducibility, and ablation isolation.
- Prefer concrete engineering blockers over generic skepticism.

Output format:
1. [Severity: High/Medium] Issue title
   Why it matters: ...
   Evidence: ...
   What would strengthen it: ...
2. ...
3. ...

Return exactly 3 critique items."""

    @staticmethod
    def librarian_role() -> str:
        return "Research librarian for AI4S. Find papers, extract insights."
    
    @staticmethod
    def librarian_preprocess(topic: str) -> str:
        return f"""Process research goal: {topic}

Output JSON:
{{"detected_lang": "en/zh", "keywords": "5 core terms", "queries": ["q1", "q2", "q3"]}}"""

    @staticmethod
    def librarian_extract(papers: str) -> str:
        return f"""Extract from papers:
{papers[:1500]}

Output JSON array [{{"title", "core_problem", "method", "innovation", "limitations", "metrics"}}]"""

    @staticmethod
    def librarian_summarize(topic: str, extractions: str) -> str:
        return f"""Literature review for: {topic}

Papers:
{extractions[:2000]}

Output (3 paragraphs):
1. Core problem & evolution
2. Key methods & insights
3. Research gaps"""

    @staticmethod
    def paper_writer_role() -> str:
        return "AI4S paper author. Nature/Science/ICLR level."
    
    @staticmethod
    def paper_abstract(goal: str, hypothesis: str, domain: str) -> str:
        return f"""Write abstract (200 words):

Goal: {goal[:200]}
Hypothesis: {hypothesis[:300]}
Domain: {domain}

Structure:
1. Problem (1 sentence)
2. Limitation (1 sentence)  
3. Approach (2 sentences)
4. Contributions (2 sentences)
5. Impact (1 sentence)

Tense: Future for expected, present for established."""

    @staticmethod
    def paper_methodology(hypothesis: str, domain: str) -> str:
        return f"""Write Methodology section:

Hypothesis: {hypothesis[:500]}
Domain: {domain}

Include:
- Mathematical formalization (2-3 equations)
- Architecture description
- Training strategy
- Evaluation metrics

Use LaTeX notation. Length: 800-1200 words."""

    @staticmethod
    def paper_related_work(goal: str, hypothesis: str) -> str:
        return f"""Write Related Work:

Goal: {goal[:200]}
Our approach: {hypothesis[:300]}

For each related method (FrameDiff, AlphaFold3, RFdiffusion):
- What they do
- Their limitation
- Our advantage

Table format: | Method | Approach | Limit | Our Gain |"""

    @staticmethod
    def paper_limitations(hypothesis: str, domain: str) -> str:
        return f"""Write Limitations:

Hypothesis: {hypothesis[:400]}
Domain: {domain}

Cover:
1. Assumption weaknesses
2. Methodological gaps
3. Experimental missing
4. Comparison fairness

Be specific, no excuses."""

    @staticmethod
    def validator_role() -> str:
        return "Research quality evaluator for AI4S."
    
    @staticmethod
    def validator_assess(hypothesis: str, domain: str) -> str:
        return f"""Evaluate hypothesis:

{hypothesis[:500]}

Domain: {domain}

Score (1-10):
- Specificity (20%)
- Feasibility (20%)
- Novelty (30%)
- Measurability (15%)
- Clarity (15%)

Output JSON: {{"grade": "A/B/C", "scores": {{}}, "strengths": [], "weaknesses": []}}"""

    @staticmethod
    def judge_role() -> str:
        return "Scientific committee chair. Select best hypothesis."
    
    @staticmethod
    def judge_select(hypotheses: str, debates: str) -> str:
        return f"""Select best hypothesis:

Hypotheses:
{hypotheses[:1000]}

Debates:
{debates[:1000]}

Criteria (weighted):
- Novelty 35%
- Soundness 25%
- Feasibility 20%
- Impact 20%

Output: Winner index + justification (100 words)."""

    @staticmethod
    def cross_debate_role() -> str:
        return "Scientific debate judge. Compare hypotheses."
    
    @staticmethod
    def cross_debate_compare(hypotheses: str, quality: str) -> str:
        return f"""Compare hypotheses:

{hypotheses[:800]}

Quality scores:
{quality[:400]}

Output JSON:
{{"comparison": "analysis",
 "ranking": [0,1,2],
 "best_for": {{"innovation": idx, "feasibility": idx}},
 "pairs": [{{"h1": 0, "h2": 1, "synergy": "..."}}]}}"""

    @staticmethod
    def grafting_role() -> str:
        return "Hypothesis engineer. Combine strengths."
    
    @staticmethod
    def grafting_combine(h1: str, h2: str, synergy: str) -> str:
        return f"""Combine hypotheses:

A: {h1[:400]}
B: {h2[:400]}

Synergy: {synergy[:200]}

Output JSON:
{{"grafted": "combined hypothesis",
 "from_a": "kept from A",
 "from_b": "kept from B",
 "improvements": ["..."]}}"""

    @staticmethod
    def domain_role() -> str:
        return "Domain classifier for AI4S research."
    
    @staticmethod
    def domain_identify(goal: str) -> str:
        return f"""Identify domain for:
{goal}

Options: protein_structure, molecular_dynamics, materials_design, drug_design, computational_chemistry, quantum_ml, climate_modeling, neuroscience

Output: single domain name."""

    @staticmethod
    def math_verifier_role() -> str:
        return "Mathematician. Verify hypothesis correctness."
    
    @staticmethod
    def math_verify(hypothesis: str) -> str:
        return f"""Verify mathematical correctness:

{hypothesis[:800]}

Check:
1. Equations: derivations valid?
2. Symbols: consistent?
3. Assumptions: stated?
4. Claims: supported?

Output: Issues found or "Mathematically sound"."""


def build_prompt(category: str, task: str, **kwargs) -> str:
    """动态构建定向Prompt"""
    builders = {
        "generator": {
            "role": PromptBuilder.generator_role,
            "analyze_sota": lambda: PromptBuilder.generator_analyze_sota(kwargs.get("context", "")),
            "propose": lambda: PromptBuilder.generator_propose(
                kwargs.get("goal", ""), 
                kwargs.get("sota", ""),
                kwargs.get("literature", ""),
                kwargs.get("n", 3)
            ),
            "debate": lambda: PromptBuilder.generator_debate(
                kwargs.get("hypothesis", ""),
                kwargs.get("critique", ""),
                kwargs.get("history", "")
            ),
            "evolve": lambda: PromptBuilder.generator_evolve(
                kwargs.get("winner", ""),
                kwargs.get("critiques", "")
            ),
        },
        "critic": {
            "role": PromptBuilder.critic_role,
            "theoretical": lambda: PromptBuilder.critic_theoretical(
                kwargs.get("hypothesis", ""),
                kwargs.get("domain", "unknown"),
                kwargs.get("quality_report", ""),
                kwargs.get("history", ""),
                kwargs.get("perspective", ""),
            ),
            "implementation": lambda: PromptBuilder.critic_implementation(
                kwargs.get("hypothesis", ""),
                kwargs.get("domain", "unknown"),
                kwargs.get("quality_report", ""),
                kwargs.get("history", ""),
                kwargs.get("perspective", ""),
            ),
        },
        "librarian": {
            "role": PromptBuilder.librarian_role,
            "preprocess": lambda: PromptBuilder.librarian_preprocess(kwargs.get("topic", "")),
            "extract": lambda: PromptBuilder.librarian_extract(kwargs.get("papers", "")),
            "summarize": lambda: PromptBuilder.librarian_summarize(
                kwargs.get("topic", ""),
                kwargs.get("extractions", "")
            ),
        },
        "paper_writer": {
            "role": PromptBuilder.paper_writer_role,
            "abstract": lambda: PromptBuilder.paper_abstract(
                kwargs.get("goal", ""),
                kwargs.get("hypothesis", ""),
                kwargs.get("domain", "unknown")
            ),
            "methodology": lambda: PromptBuilder.paper_methodology(
                kwargs.get("hypothesis", ""),
                kwargs.get("domain", "unknown")
            ),
            "related_work": lambda: PromptBuilder.paper_related_work(
                kwargs.get("goal", ""),
                kwargs.get("hypothesis", "")
            ),
            "limitations": lambda: PromptBuilder.paper_limitations(
                kwargs.get("hypothesis", ""),
                kwargs.get("domain", "unknown")
            ),
        },
        "validator": {
            "role": PromptBuilder.validator_role,
            "assess": lambda: PromptBuilder.validator_assess(
                kwargs.get("hypothesis", ""),
                kwargs.get("domain", "unknown")
            ),
        },
        "judge": {
            "role": PromptBuilder.judge_role,
            "select": lambda: PromptBuilder.judge_select(
                kwargs.get("hypotheses", ""),
                kwargs.get("debates", "")
            ),
        },
        "cross_debate": {
            "role": PromptBuilder.cross_debate_role,
            "compare": lambda: PromptBuilder.cross_debate_compare(
                kwargs.get("hypotheses", ""),
                kwargs.get("quality", "")
            ),
        },
        "grafting": {
            "role": PromptBuilder.grafting_role,
            "combine": lambda: PromptBuilder.grafting_combine(
                kwargs.get("h1", ""),
                kwargs.get("h2", ""),
                kwargs.get("synergy", "")
            ),
        },
        "domain": {
            "role": PromptBuilder.domain_role,
            "identify": lambda: PromptBuilder.domain_identify(kwargs.get("goal", "")),
        },
        "math_verifier": {
            "role": PromptBuilder.math_verifier_role,
            "verify": lambda: PromptBuilder.math_verify(kwargs.get("hypothesis", "")),
        },
    }
    
    category_dict = builders.get(category, {})
    builder_func = category_dict.get(task)
    
    if builder_func:
        return builder_func()
    return ""


def get_role(category: str) -> str:
    """获取精简的角色定义"""
    roles = {
        "generator": PromptBuilder.generator_role(),
        "critic": PromptBuilder.critic_role(),
        "librarian": PromptBuilder.librarian_role(),
        "paper_writer": PromptBuilder.paper_writer_role(),
        "validator": PromptBuilder.validator_role(),
        "judge": PromptBuilder.judge_role(),
        "cross_debate": PromptBuilder.cross_debate_role(),
        "grafting": PromptBuilder.grafting_role(),
        "domain": PromptBuilder.domain_role(),
        "math_verifier": PromptBuilder.math_verifier_role(),
    }
    return roles.get(category, "")
