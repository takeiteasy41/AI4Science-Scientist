import json
import re
from typing import Any, Dict, List

from agents.base import BaseAgent
from core.prompts import build_prompt, get_role
from core.settings import Config, HypothesisConfig


class GeneratorAgent(BaseAgent):
    DIVERSITY_STOPWORDS = {
        "the",
        "and",
        "for",
        "with",
        "that",
        "this",
        "from",
        "into",
        "using",
        "will",
        "would",
        "should",
        "have",
        "has",
        "into",
        "through",
        "based",
        "model",
        "models",
        "method",
        "methods",
        "hypothesis",
        "innovation",
        "component",
        "components",
        "architecture",
        "training",
        "strategy",
        "loss",
        "function",
        "data",
        "novel",
        "publishable",
        "research",
    }
    SCIENTIFIC_STORY_BLOCKLIST = {
        "baseline",
        "benchmark",
        "dataset",
        "metric",
        "loss",
        "decoder",
        "module",
        "architecture",
        "training",
        "gpu",
        "compute",
        "ablation",
        "alphafold",
        "openfold",
        "rosettafold",
        "esmfold",
        "cameo",
        "casp",
        "tm_score",
        "rmsd",
    }
    def __init__(self):
        super().__init__(
            name="Generator",
            role=get_role("generator"),
        )
        self.last_generation_metadata = {}
        self.last_debate_metadata = {}
        self.last_ideation_metadata = {}

    def _get_diversity_strategies(self):
        return [
            {
                "angle": "first_principles",
                "description": "Start from domain first principles and mechanistic assumptions.",
                "focus": "Favor theory-grounded innovation with explicit scientific rationale.",
            },
            {
                "angle": "data_driven",
                "description": "Leverage large-scale representation learning, pretraining, or data-centric design.",
                "focus": "Favor engineering innovation with strong data utilization and trainability.",
            },
            {
                "angle": "cross_domain",
                "description": "Transfer ideas or inductive biases from adjacent scientific domains.",
                "focus": "Favor paradigm-level novelty through cross-domain synthesis.",
            },
        ]

    def analyze_sota(self, baseline_code_info):
        prompt = build_prompt("generator", "analyze_sota", context=baseline_code_info)
        return self.llm.chat(self.role, prompt, temperature=0.5)

    def batch_propose(self, goal, sota_analysis, memory_context, literature_context="No literature input.", n=3):
        prompt = build_prompt(
            "generator",
            "propose",
            goal=goal,
            sota=sota_analysis,
            literature=literature_context,
            n=n,
        )
        response = self.llm.chat(self.role, prompt, temperature=0.95)

        if not response:
            print("Warning: Initial generation blocked, retrying...")
            response = self.llm.chat(self.role, prompt, temperature=0.5)

        return response

    def evolve(self, winner_hypothesis, critiques):
        prompt = build_prompt(
            "generator",
            "evolve",
            winner=winner_hypothesis,
            critiques=critiques,
        )
        return self.llm.chat(
            self.role,
            prompt,
            temperature=0.7,
            timeout=HypothesisConfig.EVOLVE_LLM_TIMEOUT,
        )

    def validate_evolution(self, original_hypothesis, evolved_hypothesis, critiques):
        prompt = f"""
        ORIGINAL WINNING HYPOTHESIS (Before Evolution):
        {original_hypothesis}

        CRITIQUES THAT NEEDED TO BE ADDRESSED:
        {critiques}

        EVOLVED HYPOTHESIS (After Evolution):
        {evolved_hypothesis}

        TASK:
        Analyze whether the evolution successfully addressed the critiques and improved the hypothesis.

        OUTPUT FORMAT (Strict JSON):
        {{
            "improvement_detected": true/false,
            "issues_resolved": [
                "List of specific critiques that were successfully addressed"
            ],
            "issues_remaining": [
                "List of critiques that were NOT addressed or still problematic"
            ],
            "regression_risks": [
                "Any new problems introduced by the evolution"
            ],
            "verdict": "USE_EVOLVED" or "USE_ORIGINAL" or "NEEDS_RE-EVOLUTION",
            "reasoning": "Brief explanation of the verdict"
        }}

        IMPORTANT:
        - If the evolved hypothesis addresses most critiques and has no major regression, return "USE_EVOLVED"
        - If the evolved hypothesis failed to address key critiques or introduced new problems, return "USE_ORIGINAL"
        - If some critiques were addressed but others remain, return "NEEDS_RE-EVOLUTION"
        """
        return self.llm.chat(
            self.role,
            prompt,
            temperature=0.3,
            timeout=HypothesisConfig.EVOLUTION_VALIDATION_LLM_TIMEOUT,
        )

    def refine_from_failure(self, hypothesis, failure_analysis):
        prompt = f"""
        TASK: Refine the hypothesis based on failure analysis.
        ORIGINAL HYPOTHESIS:
        {hypothesis}
        FAILURE ANALYSIS:
        {failure_analysis}

        OUTPUT:
        The completely rewritten, fixed Hypothesis.
        """
        return self.llm.chat(
            self.role,
            prompt,
            temperature=0.5,
            timeout=HypothesisConfig.REFINE_LLM_TIMEOUT,
        )

    def _build_budget_and_mvp_block(self) -> str:
        return """
                HARD FEASIBILITY AND MVP CONSTRAINTS (CRITICAL):
                The hypothesis must be executable as a minimum viable project in a typical AI4S research repo.
                - Use an existing, clearly named dataset or benchmark. Do not rely on collecting a brand-new dataset first.
                - Keep the first executable version to at most 2 novel components beyond a strong baseline.
                - Prefer modifying or extending a known baseline rather than inventing a fully new stack end-to-end.
                - The primary experiment must be runnable with realistic compute for an initial study:
                  <= 1-4 GPUs, <= 24 hours for the first convincing result, or an equivalently modest academic budget.
                - Do not require inaccessible wet-lab, industrial-scale, or multi-stage data generation as the main validation path.
                - Name 1-2 concrete baselines that can actually be implemented or reproduced.
                - Define an MVP that can test the core claim before any large-scale expansion.

                MVP REQUIREMENT (MANDATORY):
                Explicitly include a short MVP plan inside the hypothesis:
                - MVP Scope: the smallest runnable version that still tests the core claim
                - MVP Baseline: the baseline to modify or compare against
                - MVP Budget: dataset scale, compute budget, and expected runtime
                - MVP Success Test: the single most important metric improvement or falsification criterion

                FEASIBILITY FAILURE MODES TO AVOID:
                - More than 2 tightly coupled new mechanisms in the first version
                - Vague claims like "large-scale pretraining" without a realistic data and compute path
                - Validation plans that depend on unavailable proprietary data or undefined infrastructure
                - Claims that require proving every subcomponent at full scale before any meaningful test
                """

    def _build_single_diversity_prompt(self, goal, domain_focused_prompt, strategy: dict, collected_hypotheses: List[str], attempt_idx: int) -> str:
        return f"""
                TASK:
                Propose EXACTLY 1 novel, publishable AI4S research hypothesis for the following goal.
                YOU MUST OUTPUT EXACTLY 1 HYPOTHESIS - NO MORE, NO LESS.

                RESEARCH GOAL: {goal}

                {domain_focused_prompt}

                DIVERSITY CONSTRAINT (CRITICAL):
                This hypothesis must primarily explore the angle: **{strategy['angle']}**
                - Description: {strategy['description']}
                - Focus: {strategy['focus']}

                IMPORTANT: Your hypothesis must be materially distinct from conventional baselines.
                {self._build_diversity_avoidance_block(collected_hypotheses, strategy['angle'], attempt_idx)}

                {self._build_budget_and_mvp_block()}

                MODULAR DESIGN REQUIREMENT (CRITICAL):
                Each innovation component must be independently verifiable.
                - Avoid tight coupling: if component A fails, we must know it is A rather than B or C.
                - Each major claim must have an explicit falsifiability path.

                CLAIM TYPING REQUIREMENT (CRITICAL):
                For EACH technical claim, explicitly classify:
                - [THEORETICAL]: claims that are mathematically guaranteed
                - [EMPIRICAL]: claims requiring experimental validation

                LANGUAGE: ENGLISH ONLY.

                OUTPUT FORMAT (Strictly follow - MUST have exactly 1 hypothesis):
                --- Hypothesis 1 ---
                **Core Innovation**: [1-Sentence Concept]
                **Innovation Components** (MUST be independently verifiable):
                - Component A: [description] - [THEORETICAL/EMPIRICAL] - [Verification Method]
                - Component B: [description] - [THEORETICAL/EMPIRICAL] - [Verification Method]
                - Component C: [description] - [THEORETICAL/EMPIRICAL] - [Verification Method]
                **Specific Method**:
                - Architecture: [model architecture details]
                - Loss Function: [loss design]
                - Training Strategy: [training approach]
                **Mathematical Formalization**: [LaTeX if applicable]
                **Falsifiability Conditions**: What experimental results would invalidate this hypothesis?
                **Feasibility**:
                - Data Source: [required data]
                - Compute: [estimated resources]
                - Concrete Baselines: [1-2 realistic baselines]
                - Validation Metrics: [specific metrics]
                **MVP Plan**:
                - MVP Scope: [smallest runnable version that tests the core claim]
                - MVP Baseline: [baseline to modify or compare against]
                - MVP Budget: [dataset scale, compute budget, expected runtime]
                - MVP Success Test: [single key metric gain or falsification criterion]
                **Novelty**: [How it differs from SOTA]
                """

    def _propose_with_diversity_constraints_sequential(self, goal, domain_focused_prompt, n=3):
        diversity_strategies = self._get_diversity_strategies()

        collected_hypotheses: List[str] = []
        total_requests = 0
        collision_rejection_count = 0

        for i in range(n):
            strategy = diversity_strategies[i % len(diversity_strategies)]
            accepted_candidate = None
            max_attempts = max(1, HypothesisConfig.DIVERSITY_RESAMPLING_MAX_ATTEMPTS)

            for attempt_idx in range(max_attempts):
                prompt = self._build_single_diversity_prompt(
                    goal,
                    domain_focused_prompt,
                    strategy,
                    collected_hypotheses,
                    attempt_idx,
                )
                total_requests += 1
                response = self.llm.chat(self.role, prompt, temperature=0.9)
                parsed_hypotheses = self._extract_hypotheses_from_response(response)
                if not parsed_hypotheses:
                    continue

                candidate = parsed_hypotheses[0]
                if self._is_semantically_similar(candidate, collected_hypotheses):
                    collision_rejection_count += 1
                    continue

                accepted_candidate = candidate
                break

            if accepted_candidate:
                collected_hypotheses.append(accepted_candidate)

        self.last_generation_metadata = {
            "request_count": total_requests,
            "resample_count": max(total_requests - len(collected_hypotheses), 0),
            "accepted_count": len(collected_hypotheses),
            "collision_rejection_count": collision_rejection_count,
        }
        if len(collected_hypotheses) < n:
            return None, "all_generation_failed"

        combined = "\n\n".join(
            [f"--- Hypothesis {i + 1} ---\n{hypothesis}" for i, hypothesis in enumerate(collected_hypotheses[:n])]
        )
        return combined, "success"

    def batch_propose_with_diversity_constraints(self, goal, domain_focused_prompt, n=3):
        return self._propose_with_diversity_constraints_sequential(goal, domain_focused_prompt, n=n)

    def batch_propose_with_context(self, goal, domain_focused_prompt, n=3):
        prompt = f"""
        TASK:
        Propose {n} novel, publishable AI4S research hypotheses for the following goal.

        RESEARCH GOAL: {goal}

        {domain_focused_prompt}

        {self._build_budget_and_mvp_block()}

        MODULAR DESIGN REQUIREMENT (CRITICAL):
        Each innovation component must be INDEPENDENTLY VERIFIABLE.
        - Avoid tight coupling: If component A fails, we must know it's A, not B or C.

        CLAIM TYPING REQUIREMENT (CRITICAL):
        For EACH technical claim, explicitly classify:
        - [THEORETICAL]: Claims that are mathematically guaranteed
        - [EMPIRICAL]: Claims requiring experimental validation

        OUTPUT FORMAT (Strictly follow):
        --- Hypothesis 1 ---
        **Core Innovation**: [1-Sentence Concept]
        **Innovation Components** (MUST be independently verifiable):
        - Component A: [description] - [THEORETICAL/EMPIRICAL] - [Verification Method]
        - Component B: [description] - [THEORETICAL/EMPIRICAL] - [Verification Method]
        - Component C: [description] - [THEORETICAL/EMPIRICAL] - [Verification Method]
        **Specific Method**:
        - Architecture: [model architecture details]
        - Loss Function: [loss design]
        - Training Strategy: [training approach]
        **Mathematical Formalization**: [LaTeX if applicable]
        **Falsifiability Conditions**: What results would INVALIDATE this hypothesis?
        **Feasibility**:
        - Data Source: [required data]
        - Compute: [estimated resources]
        - Concrete Baselines: [1-2 realistic baselines]
        - Validation Metrics: [specific metrics]
        **MVP Plan**:
        - MVP Scope: [smallest runnable version that tests the core claim]
        - MVP Baseline: [baseline to modify or compare against]
        - MVP Budget: [dataset scale, compute budget, expected runtime]
        - MVP Success Test: [single key metric gain or falsification criterion]
        **Novelty**: [How it differs from SOTA]

        --- Hypothesis 2 ---
        ...
        """

        for attempt in range(3):
            temperature = [0.95, 0.7, 0.5][min(attempt, 2)]
            try:
                response = self.llm.chat(self.role, prompt, temperature=temperature)

                if response and response.strip():
                    if "--- Hypothesis" in response:
                        return response, "success"
                    last_error = "output_format_mismatch"
                    print(f"WARNING: Attempt {attempt + 1}: Output format incorrect")
                else:
                    last_error = "empty_response"
                    print(f"WARNING: Attempt {attempt + 1}: Empty API response")
            except Exception as e:
                last_error = f"exception: {str(e)}"
                print(f"WARNING: Attempt {attempt + 1}: Exception - {str(e)[:50]}")

        return None, last_error if "last_error" in locals() else "unknown_error"

    def generate_structured_draft(
        self,
        goal: str,
        domain_focused_prompt: str,
        strategy: dict | None = None,
        archive_context: str = "",
        negative_guidance_context: str = "",
        benchmark_contract: str = "",
        track_profile: dict | None = None,
    ) -> dict:
        strategy = strategy if isinstance(strategy, dict) else {}
        angle = str(strategy.get("angle", "general") or "general").strip()
        description = str(strategy.get("description", "") or "").strip()
        focus = str(strategy.get("focus", "") or "").strip()
        track_profile = track_profile if isinstance(track_profile, dict) else {}
        track_id = str(track_profile.get("track_id", "general") or "general").strip()
        track_label = str(
            track_profile.get("label", "General candidate") or "General candidate"
        ).strip()
        policy_summary = str(track_profile.get("policy_summary", "") or "").strip()
        track_requirements = self._normalize_text_list(
            track_profile.get("requirements"),
            limit=6,
        )
        named_comparator_required = bool(
            track_profile.get("named_comparator_required", False)
        )
        bounded_compute_required = bool(
            track_profile.get("bounded_compute_required", False)
        )
        falsifiability_required = bool(
            track_profile.get("falsifiability_required", False)
        )
        benchmark_plan_required = bool(
            track_profile.get("benchmark_plan_required", False)
        )
        archive_orthogonal_pressure = str(
            track_profile.get("archive_orthogonal_pressure", "") or ""
        ).strip()
        stable_frame = (
            track_profile.get("stable_frame", {})
            if isinstance(track_profile.get("stable_frame", {}), dict)
            else {}
        )

        archive_block = f"\nARCHIVE CONSTRAINTS:\n{archive_context}\n" if archive_context else ""
        negative_guidance_block = (
            f"\nREJECTED-PATTERN GUIDANCE:\n{negative_guidance_context}\n"
            if negative_guidance_context
            else ""
        )
        benchmark_block = (
            f"\nBENCHMARK CONTRACT:\n{benchmark_contract}\n"
            if benchmark_contract
            else ""
        )
        track_policy_lines = [
            "CANDIDATE TRACK POLICY:",
            f"- Track ID: {track_id}",
            f"- Track label: {track_label}",
        ]
        if policy_summary:
            track_policy_lines.append(f"- Policy summary: {policy_summary}")
        track_policy_lines.extend(
            f"- Requirement: {requirement}"
            for requirement in track_requirements
        )
        if named_comparator_required:
            track_policy_lines.append(
                "- Mandatory guardrail: name a concrete comparator or baseline."
            )
        if bounded_compute_required:
            track_policy_lines.append(
                "- Mandatory guardrail: keep the compute story bounded and lab-scale."
            )
        if falsifiability_required:
            track_policy_lines.append(
                "- Mandatory guardrail: include a concrete falsifiability path."
            )
        if benchmark_plan_required:
            track_policy_lines.append(
                "- Mandatory guardrail: include a concrete benchmark plan with named dataset and metric."
            )
        if archive_orthogonal_pressure == "required":
            track_policy_lines.append(
                "- Archive policy: if archive constraints specify a required orthogonal sector, you must satisfy it."
            )
        elif archive_orthogonal_pressure == "optional":
            track_policy_lines.append(
                "- Archive policy: you may take a wider mechanism-family leap, but do not ignore archive evidence without replacing it with a more concrete bounded alternative."
            )
        elif archive_orthogonal_pressure == "ignore_if_needed":
            track_policy_lines.append(
                "- Archive policy: prioritize a stable, conservative MVP even if that means a smaller mechanism change."
            )
        if stable_frame:
            track_policy_lines.append("STABLE FRAME:")
            for label, key in (
                ("Slot ID", "slot_id"),
                ("Task family", "task_family"),
                ("Dataset family", "dataset_family"),
                ("Metric family", "metric_family"),
                ("Baseline family", "baseline_family"),
                ("Mechanism family target", "mechanism_family_target"),
                ("Scientific lens", "scientific_lens"),
                ("Evidence requirement", "evidence_requirement"),
                ("Risk budget", "risk_budget"),
                ("Repair budget", "repair_budget"),
            ):
                value = stable_frame.get(key, "")
                if value == "":
                    continue
                track_policy_lines.append(f"- {label}: {value}")
            track_policy_lines.append(
                "- Stable-frame guardrail: title, short_hypothesis, benchmark_plan, baseline, MVP scope, and repairs must stay within this frame."
            )
        track_policy_block = "\n".join(track_policy_lines)
        prompt = f"""
        TASK:
        Propose EXACTLY 1 structured AI4S research draft for the following goal.

        RESEARCH GOAL: {goal}

        {domain_focused_prompt}
        {benchmark_block}

        DIVERSITY STRATEGY:
        - Angle: {angle}
        - Description: {description or 'Use a materially distinct mechanism.'}
        - Focus: {focus or 'Avoid repeating prior ideas.'}
        {track_policy_block}
        {archive_block}
        {negative_guidance_block}

        {self._build_budget_and_mvp_block()}

        DRAFT REQUIREMENTS:
        - The proposal must be implementable as an MVP.
        - The proposal must make the implementation delta against a named baseline concrete.
        - Mechanism tags must describe the core technical mechanism, not generic adjectives.
        - Related work boundary must explain what nearby idea family exists and how this proposal is still distinct.
        - Falsifiability test must say what result would show the idea is wrong.
        - Compute budget risk must describe the primary execution risk under ordinary lab-scale compute.
        - If rejected-pattern guidance is present, treat it as compact anti-pattern evidence rather than raw content to paraphrase.
        - Do not repeat the same recently rejected mechanism family, benchmark framing, or failure mode unless you materially change the bounded hypothesis.
        - Core Innovation must be exactly one complete sentence, not a sentence fragment.
        - short_hypothesis should explicitly name the baseline plus the concrete mechanism delta.
        - implementation_diff must describe concrete executable changes, not abstract aspirations.
        - scientific_story is optional. If you include it, keep it as scientific intuition or narrative framing only; it must not introduce a new baseline, benchmark, dataset, metric, model, module, loss, or training-stage detail.
        - scientific_story must be 1-3 complete sentences and must not end mid-sentence.
        - The scientific intuition should explain why the mechanism could work, not restate the method checklist.
        - Specific Method must stay tightly aligned to the baseline and name where the modification enters the pipeline.

        OUTPUT FORMAT (JSON ONLY):
        {{
          "title": "proposal title",
          "short_hypothesis": "one complete sentence stating the core hypothesis",
          "primary_baseline": "named baseline",
          "implementation_diff": ["concrete executable change 1", "concrete executable change 2"],
          "mechanism_tags": ["tag1", "tag2"],
          "related_work_boundary": "closest prior-work family and the exact boundary",
          "falsifiability_test": "what result would falsify the hypothesis",
          "compute_budget_risk": "main compute or execution risk",
          "mvp_scope": "smallest runnable version",
          "scientific_story": "optional 1-3 sentence scientific intuition without new technical content",
          "benchmark_plan": {{
            "task": "benchmark task",
            "dataset_or_benchmark": "named dataset or benchmark",
            "metric": "named metric"
          }}
        }}

        Return ONLY valid JSON.
        """
        response = self.llm.chat(
            self.role,
            prompt,
            temperature=0.6,
        )
        normalized = self._normalize_structured_draft(
            self._extract_json_payload(response),
        )
        self.last_ideation_metadata = {
            "mode": "generate_structured_draft",
            "response_received": bool(response),
            "parse_success": bool(normalized),
            "strategy_angle": angle,
            "track_id": track_id,
            "negative_guidance_used": bool(negative_guidance_context),
        }
        return normalized

    def reflect_structured_draft(
        self,
        draft: dict,
        *,
        domain: str = "unknown",
        novelty_grounding: str = "",
        archive_context: str = "",
        benchmark_contract: str = "",
        round_idx: int = 1,
    ) -> dict:
        normalized_draft = self._normalize_structured_draft(draft)
        if not normalized_draft:
            self.last_ideation_metadata = {
                "mode": "reflect_structured_draft",
                "response_received": False,
                "parse_success": False,
                "round_idx": round_idx,
                "fallback_used": True,
            }
            return {}

        grounding_block = (
            f"\nNOVELTY GROUNDING:\n{novelty_grounding}\n"
            if novelty_grounding
            else "\nNOVELTY GROUNDING:\nNo external grounding available.\n"
        )
        archive_block = f"\nARCHIVE CONSTRAINTS:\n{archive_context}\n" if archive_context else ""
        benchmark_block = (
            f"\nBENCHMARK CONTRACT:\n{benchmark_contract}\n"
            if benchmark_contract
            else ""
        )
        anchor_preservation_block = self._build_reflection_anchor_preservation_block(
            normalized_draft
        )

        prompt = f"""
        TASK:
        Critically revise the following structured AI4S hypothesis draft.

        CURRENT DRAFT:
        {json.dumps(normalized_draft, ensure_ascii=False, indent=2)}

        DOMAIN: {domain}
        REFLECTION ROUND: {round_idx}
        {grounding_block}
        {benchmark_block}
        {anchor_preservation_block}
        {archive_block}

        REQUIREMENTS:
        - Improve novelty only if it remains executable.
        - Improve feasibility if the current draft overreaches.
        - Improve implementation clarity so the implementation delta can be translated into code.
        - Improve benchmark and falsifiability clarity.
        - Preserve the core idea when possible, but narrow scope if needed.
        - Preserve grounding-stable anchors unless the current draft is internally inconsistent: primary_baseline, benchmark_plan.task, benchmark_plan.dataset_or_benchmark, benchmark_plan.metric, and canonical mechanism vocabulary.
        - If you tighten the wording, keep those anchors canonical and standardized rather than renaming them into custom aliases or broader substitutes.
        - scientific_story is optional and may refine the narrative framing, but it must not smuggle in new technical content.
        - Keep Core Innovation as one complete sentence.
        - Keep scientific_story, if present, as 1-3 complete sentences with no sentence fragments.
        - Keep implementation_diff concrete enough that downstream code generation can map each item to an actual edit.
        - Keep the same JSON schema.

        OUTPUT FORMAT (JSON ONLY):
        {{
          "title": "proposal title",
          "short_hypothesis": "one-sentence core hypothesis",
          "primary_baseline": "named baseline",
          "implementation_diff": ["change 1", "change 2"],
          "mechanism_tags": ["tag1", "tag2"],
          "related_work_boundary": "closest prior-work family and the exact boundary",
          "falsifiability_test": "what result would falsify the hypothesis",
          "compute_budget_risk": "main compute or execution risk",
          "mvp_scope": "smallest runnable version",
          "scientific_story": "optional scientific intuition or narrative framing without new technical content",
          "benchmark_plan": {{
            "task": "benchmark task",
            "dataset_or_benchmark": "named dataset or benchmark",
            "metric": "named metric"
          }}
        }}

        Return ONLY valid JSON.
        """
        response = self.llm.chat(
            self.role,
            prompt,
            temperature=0.35,
        )
        revised = self._normalize_structured_draft(
            self._extract_json_payload(response),
        )
        parse_success = bool(revised)
        if not revised:
            revised = normalized_draft

        self.last_ideation_metadata = {
            "mode": "reflect_structured_draft",
            "response_received": bool(response),
            "parse_success": parse_success,
            "round_idx": round_idx,
            "fallback_used": not parse_success,
        }
        return revised

    def _build_reflection_anchor_preservation_block(
        self,
        draft: Dict[str, Any] | None,
    ) -> str:
        normalized_draft = draft if isinstance(draft, dict) else {}
        benchmark_plan = (
            normalized_draft.get("benchmark_plan", {})
            if isinstance(normalized_draft.get("benchmark_plan", {}), dict)
            else {}
        )
        primary_baseline = str(
            normalized_draft.get("primary_baseline", "") or ""
        ).strip()
        benchmark_task = str(benchmark_plan.get("task", "") or "").strip()
        benchmark_name = str(
            benchmark_plan.get("dataset_or_benchmark", "") or ""
        ).strip()
        benchmark_metric = str(benchmark_plan.get("metric", "") or "").strip()
        mechanism_tags = [
            str(item).strip()
            for item in normalized_draft.get("mechanism_tags", [])
            if str(item).strip()
        ]
        implementation_diff = [
            str(item).strip()
            for item in normalized_draft.get("implementation_diff", [])
            if str(item).strip()
        ]
        mechanism_anchor_tokens = self._extract_semantic_anchor_tokens(
            mechanism_tags + implementation_diff,
            limit=8,
        )

        lines = [
            "ANCHOR PRESERVATION CONTRACT:",
            "- Preserve these grounding-stable anchors unless the current draft is internally inconsistent or clearly wrong.",
        ]
        if primary_baseline:
            lines.append(f"- Primary baseline family: {primary_baseline}")
        if benchmark_task:
            lines.append(f"- Benchmark task family: {benchmark_task}")
        if benchmark_name:
            lines.append(f"- Benchmark dataset family: {benchmark_name}")
        if benchmark_metric:
            lines.append(f"- Benchmark metric family: {benchmark_metric}")
        if mechanism_tags:
            lines.append(
                "- Canonical mechanism vocabulary to preserve when still applicable: "
                + ", ".join(mechanism_tags[:4])
            )
        if mechanism_anchor_tokens:
            lines.append(
                "- Mechanism anchor tokens to keep semantically present when still applicable: "
                + ", ".join(mechanism_anchor_tokens[:6])
            )
        if implementation_diff:
            lines.append(
                "- Implementation anchors to keep semantically aligned when possible: "
                + " | ".join(implementation_diff[:3])
            )
        lines.extend(
            [
                "- If you narrow or clarify the claim, keep the same baseline family, benchmark family, task family, and metric family whenever the core idea is unchanged.",
                "- Do not rename stable anchors into broader, vaguer, or custom wording if the existing canonical terms already work.",
                "- If an anchor truly must change, make the smallest justified correction and keep the replacement canonical and standardized.",
            ]
        )
        return "\n".join(lines)

    def finalize_structured_draft(
        self,
        draft: dict,
        *,
        domain: str = "unknown",
        benchmark_contract: str = "",
    ) -> str:
        normalized_draft = self._normalize_structured_draft(draft)
        if not normalized_draft:
            self.last_ideation_metadata = {
                "mode": "finalize_structured_draft",
                "response_received": False,
                "parse_success": False,
                "fallback_used": True,
            }
            return ""

        prompt = self._build_finalize_structured_draft_prompt(
            normalized_draft,
            domain=domain,
            benchmark_contract=benchmark_contract,
        )
        response = self.llm.chat(
            self.role,
            prompt,
            temperature=0.35,
        )
        retry_used = False
        semantic_drift_detected = False
        drift_issues: List[str] = []
        if self._looks_like_markdown_hypothesis(response):
            alignment = self._audit_finalized_markdown_alignment(
                response,
                normalized_draft,
            )
            if alignment["is_aligned"]:
                finalized_markdown = self._ensure_scientific_story_present(
                    response.strip(),
                    normalized_draft,
                )
                self.last_ideation_metadata = {
                    "mode": "finalize_structured_draft",
                    "response_received": True,
                    "parse_success": True,
                    "fallback_used": False,
                    "retry_used": False,
                    "semantic_drift_detected": False,
                    "drift_issue_count": 0,
                }
                return finalized_markdown

            retry_used = True
            semantic_drift_detected = True
            drift_issues = list(alignment["issues"])
            retry_prompt = self._build_finalize_structured_draft_prompt(
                normalized_draft,
                domain=domain,
                benchmark_contract=benchmark_contract,
                strict_retry=True,
                drift_issues=drift_issues,
            )
            retry_response = self.llm.chat(
                self.role,
                retry_prompt,
                temperature=0.2,
            )
            if self._looks_like_markdown_hypothesis(retry_response):
                retry_alignment = self._audit_finalized_markdown_alignment(
                    retry_response,
                    normalized_draft,
                )
                if retry_alignment["is_aligned"]:
                    finalized_markdown = self._ensure_scientific_story_present(
                        retry_response.strip(),
                        normalized_draft,
                    )
                    self.last_ideation_metadata = {
                        "mode": "finalize_structured_draft",
                        "response_received": True,
                        "parse_success": True,
                        "fallback_used": False,
                        "retry_used": True,
                        "semantic_drift_detected": True,
                        "drift_issue_count": len(drift_issues),
                    }
                    return finalized_markdown
                drift_issues = list(retry_alignment["issues"])

        fallback = self._render_structured_draft_to_markdown(normalized_draft)
        self.last_ideation_metadata = {
            "mode": "finalize_structured_draft",
            "response_received": bool(response),
            "parse_success": False,
            "fallback_used": True,
            "retry_used": retry_used,
            "semantic_drift_detected": semantic_drift_detected,
            "drift_issue_count": len(drift_issues),
        }
        return fallback

    def _build_finalize_structured_draft_prompt(
        self,
        draft: Dict[str, Any],
        *,
        domain: str = "unknown",
        benchmark_contract: str = "",
        strict_retry: bool = False,
        drift_issues: List[str] | None = None,
    ) -> str:
        benchmark_block = (
            f"\nBENCHMARK CONTRACT:\n{benchmark_contract}\n"
            if benchmark_contract
            else ""
        )
        retry_block = ""
        if strict_retry:
            issue_lines = [
                f"- {issue}"
                for issue in (drift_issues or [])
                if str(issue or "").strip()
            ]
            issue_text = "\n".join(issue_lines) if issue_lines else "- Semantic drift was detected in the previous answer."
            retry_block = (
                "\nSTRICT RETRY MODE:\n"
                "The previous markdown drifted beyond the structured draft.\n"
                "You must rewrite from scratch as a format converter, not an ideation agent.\n"
                "Previously detected drift issues:\n"
                f"{issue_text}\n"
            )

        return f"""
        TASK:
        Convert the following structured AI4S hypothesis draft into the project's current long-form markdown hypothesis format.

        STRUCTURED DRAFT:
        {json.dumps(draft, ensure_ascii=False, indent=2)}

        DOMAIN: {domain}
        {benchmark_block}
        {retry_block}

        REQUIREMENTS:
        - Preserve the core proposal exactly at the mechanism level.
        - Keep the output executable as an MVP.
        - Keep the implementation delta concrete.
        - Keep the benchmark and metric references aligned with the structured draft unless the benchmark contract forbids overclaiming.
        - Output ONE markdown hypothesis body compatible with the current downstream validator.
        - The optional scientific_story field is a legal narrative channel only. If present, render it as brief scientific intuition inside the existing markdown sections, without adding a new technical claim.
        - Render Core Innovation as a complete sentence.
        - Render Scientific Intuition, if present, as complete sentence(s) only; never output a sentence fragment.
        - Render Specific Method so Architecture, Loss Function, and Training Strategy remain explicitly tied to the named baseline and the concrete implementation_diff items.

        STRICT FORMAT-CONVERSION RULES:
        - You are a format converter, not a new ideation step.
        - Do NOT introduce any new baseline, dataset, benchmark target, metric, model family, decoder, module, loss, or training stage that is absent from the structured draft.
        - Preserve the draft's primary baseline, benchmark plan, mechanism tags, and implementation-diff entities.
        - Do not use the scientific_story field to sneak in technical detail that is absent from the structured draft.
        - If a detail is not stated in the structured draft or benchmark contract, omit it instead of inventing it.
        - Reuse the structured draft's terminology when possible instead of renaming the mechanism family.

        REQUIRED MARKDOWN STRUCTURE:
        **Core Innovation**
        **Innovation Components**
        **Specific Method**
        **Mathematical Formalization**
        **Falsifiability Conditions**
        **Feasibility**
        **MVP Plan**
        **Novelty**

        Do NOT wrap the answer in JSON.
        """

    def refine_hypothesis(self, hypothesis, quality_feedback="", domain="unknown"):
        feedback_str = str(quality_feedback) if quality_feedback else ""

        prompt = f"""
        DOMAIN: {domain}

        TASK: Refine the hypothesis based on quality feedback.

        ORIGINAL HYPOTHESIS:
        {hypothesis}

        QUALITY FEEDBACK:
        {feedback_str}

        REQUIREMENTS:
        1. Address each feedback point specifically
        2. Improve specificity (be more concrete about methods)
        3. Improve feasibility (ensure it's implementable)
        4. Improve measurability (define clear metrics)
        5. Preserve the core idea unless feasibility feedback requires simplifying it

        {self._build_budget_and_mvp_block()}

        REWRITE RULES FOR LOW-FEASIBILITY HYPOTHESES:
        - Simplify the first version until it is runnable as an MVP.
        - If needed, reduce the design to 1-2 novel components beyond a baseline.
        - Replace unrealistic data or compute assumptions with explicit, modest alternatives.
        - Make the baseline, dataset, compute budget, and success test more concrete.
        - Do not add extra novelty if feasibility is currently the weaker dimension.

        OUTPUT:
        The completely rewritten, improved hypothesis maintaining the same format.
        """
        return self.llm.chat(
            self.role,
            prompt,
            temperature=0.5,
            timeout=HypothesisConfig.REFINE_LLM_TIMEOUT,
        )

    def debate(self, hypothesis: str, critique: str, previous_debate_history: str = "") -> str:
        prompt = self._build_debate_prompt(hypothesis, critique, previous_debate_history)
        response = self._request_debate_response(prompt, Config.MODEL_NAME)
        self.last_debate_metadata = {
            "primary_model": Config.MODEL_NAME,
            "model_used": Config.MODEL_NAME if self._is_debate_response_usable(response) else "",
            "fallback_attempted": False,
            "fallback_used": False,
            "response_received": bool(response.strip()) if isinstance(response, str) else False,
        }
        return response or ""

    def _is_debate_response_usable(self, response: str) -> bool:
        if not response or not isinstance(response, str):
            return False
        return bool(response.strip())

    def _build_debate_prompt(self, hypothesis: str, critique: str, previous_debate_history: str = "") -> str:
        history_str = f"\n\n=== PREVIOUS DEBATE ===\n{previous_debate_history}\n" if previous_debate_history else ""
        return f"""
HYPOTHESIS:
{hypothesis}

CRITIC'S FEEDBACK:
{critique}

{history_str}

TASK:
You are the author of this hypothesis. Respond to the critic's feedback.
- If the critic raises valid points, explain how you will address them or provide justification
- If you disagree, explain why your approach is still valid
- Suggest specific improvements if applicable

OUTPUT: Your response to the critic's feedback.
"""

    def _request_debate_response(self, prompt: str, model_name: str = None) -> str:
        return self.llm.chat(
            self.role,
            prompt,
            temperature=0.4,
            model=model_name,
            timeout=HypothesisConfig.GENERATOR_DEBATE_LLM_TIMEOUT,
        )

    def fix_math_issues(self, hypothesis: str, verification_report: str) -> str:
        prompt = f"""
HYPOTHESIS:
{hypothesis}

MATH VERIFICATION REPORT:
{verification_report}

TASK:
You are a mathematical expert. Fix the mathematical issues identified in the verification report.

REQUIREMENTS:
1. Fix each mathematical error/inconsistency mentioned in the report
2. Ensure all equations are mathematically sound
3. Maintain the original hypothesis structure and innovation

OUTPUT: The fixed hypothesis with corrected mathematics.
"""
        return self.llm.chat(
            self.role,
            prompt,
            temperature=0.3,
            timeout=HypothesisConfig.EVOLVE_LLM_TIMEOUT,
        )

    def _extract_json_payload(self, response_text: str):
        if not response_text or not isinstance(response_text, str):
            return None

        candidate_json_texts = []
        fenced_matches = re.findall(
            r"```(?:json)?\s*(\{.*?\})\s*```",
            response_text,
            re.DOTALL,
        )
        candidate_json_texts.extend(fenced_matches)

        json_match = re.search(r"\{.*\}", response_text, re.DOTALL)
        if json_match:
            candidate_json_texts.append(json_match.group(0))

        candidate_json_texts.append(response_text.strip())

        for json_text in candidate_json_texts:
            try:
                parsed = json.loads(json_text)
            except Exception:
                continue
            if isinstance(parsed, dict):
                return parsed

        return None

    def _normalize_text_list(self, value: Any, *, limit: int = 4) -> List[str]:
        if not isinstance(value, list):
            return []
        normalized = []
        for item in value:
            text = re.sub(r"\s+", " ", str(item or "")).strip()
            if text:
                normalized.append(text)
            if len(normalized) >= limit:
                break
        return normalized

    def _normalize_structured_draft(self, payload: Any) -> Dict[str, Any]:
        if not isinstance(payload, dict):
            return {}

        title = re.sub(r"\s+", " ", str(payload.get("title", "") or "")).strip()
        short_hypothesis = re.sub(
            r"\s+",
            " ",
            str(payload.get("short_hypothesis", "") or ""),
        ).strip()
        primary_baseline = re.sub(
            r"\s+",
            " ",
            str(payload.get("primary_baseline", "") or ""),
        ).strip()
        implementation_diff = self._normalize_text_list(
            payload.get("implementation_diff"),
            limit=4,
        )
        mechanism_tags = self._normalize_text_list(
            payload.get("mechanism_tags"),
            limit=5,
        )
        related_work_boundary = re.sub(
            r"\s+",
            " ",
            str(payload.get("related_work_boundary", "") or ""),
        ).strip()
        falsifiability_test = re.sub(
            r"\s+",
            " ",
            str(payload.get("falsifiability_test", "") or ""),
        ).strip()
        compute_budget_risk = re.sub(
            r"\s+",
            " ",
            str(payload.get("compute_budget_risk", "") or ""),
        ).strip()
        mvp_scope = re.sub(r"\s+", " ", str(payload.get("mvp_scope", "") or "")).strip()
        scientific_story = self._normalize_scientific_story(
            payload.get("scientific_story", ""),
        )
        benchmark_plan = payload.get("benchmark_plan", {})
        benchmark_plan = benchmark_plan if isinstance(benchmark_plan, dict) else {}
        normalized_benchmark_plan = {
            "task": re.sub(r"\s+", " ", str(benchmark_plan.get("task", "") or "")).strip(),
            "dataset_or_benchmark": re.sub(
                r"\s+",
                " ",
                str(benchmark_plan.get("dataset_or_benchmark", "") or ""),
            ).strip(),
            "metric": re.sub(
                r"\s+",
                " ",
                str(benchmark_plan.get("metric", "") or ""),
            ).strip(),
        }

        required_scalar_fields = [
            title,
            short_hypothesis,
            primary_baseline,
            related_work_boundary,
            falsifiability_test,
            compute_budget_risk,
            mvp_scope,
        ]
        if not all(required_scalar_fields):
            return {}
        if not implementation_diff or not mechanism_tags:
            return {}
        if not any(normalized_benchmark_plan.values()):
            return {}

        normalized = {
            "title": title,
            "short_hypothesis": short_hypothesis,
            "primary_baseline": primary_baseline,
            "implementation_diff": implementation_diff,
            "mechanism_tags": mechanism_tags,
            "related_work_boundary": related_work_boundary,
            "falsifiability_test": falsifiability_test,
            "compute_budget_risk": compute_budget_risk,
            "mvp_scope": mvp_scope,
            "benchmark_plan": normalized_benchmark_plan,
        }
        if scientific_story:
            normalized["scientific_story"] = scientific_story
        return normalized

    def _normalize_scientific_story(self, value: Any) -> str:
        story = re.sub(r"\s+", " ", str(value or "")).strip()
        if not story:
            return ""
        story = self._compress_scientific_story_if_needed(story)
        normalized_story = self._normalize_text_for_semantic_match(story)
        for blocked_term in self.SCIENTIFIC_STORY_BLOCKLIST:
            if re.search(rf"\b{re.escape(blocked_term)}\b", normalized_story):
                return ""
        return story

    def _compress_scientific_story_if_needed(self, story: str) -> str:
        normalized = re.sub(r"\s+", " ", str(story or "")).strip()
        if not normalized:
            return ""

        soft_limit = max(200, int(HypothesisConfig.SCIENTIFIC_STORY_SOFT_MAX_CHARS))
        hard_limit = max(soft_limit, int(HypothesisConfig.SCIENTIFIC_STORY_HARD_MAX_CHARS))
        if len(normalized) <= soft_limit:
            return normalized

        if len(normalized) > hard_limit:
            normalized = self._truncate_scientific_story_at_sentence_boundary(
                normalized,
                max_chars=hard_limit,
            )

        compressed = self._llm_compress_scientific_story(normalized, target_chars=soft_limit)
        if compressed:
            return compressed

        return self._truncate_scientific_story_at_sentence_boundary(
            normalized,
            max_chars=soft_limit,
        )

    def _llm_compress_scientific_story(
        self,
        story: str,
        *,
        target_chars: int,
    ) -> str:
        prompt = f"""
        Condense the following scientific intuition into a shorter version while preserving the core causal reasoning.

        Requirements:
        - Preserve the scientific intuition faithfully.
        - Do not introduce new baseline, benchmark, dataset, metric, model, module, loss, or training-stage detail.
        - Prefer preserving complete sentences.
        - Keep the result within {target_chars} characters if reasonably possible.
        - Return plain text only.

        Scientific intuition:
        {story}
        """
        try:
            response = self.llm.chat(self.role, prompt, temperature=0.2)
        except Exception:
            return ""
        compressed = re.sub(r"\s+", " ", str(response or "")).strip()
        if not compressed:
            return ""
        if len(compressed) > target_chars:
            compressed = self._truncate_scientific_story_at_sentence_boundary(
                compressed,
                max_chars=target_chars,
            )
        return compressed

    def _truncate_scientific_story_at_sentence_boundary(
        self,
        story: str,
        *,
        max_chars: int,
    ) -> str:
        normalized = re.sub(r"\s+", " ", str(story or "")).strip()
        if not normalized or len(normalized) <= max_chars:
            return normalized

        sentence_matches = list(
            re.finditer(r".*?(?:[.!?](?=\s|$)|$)", normalized)
        )
        sentences = [
            match.group(0).strip()
            for match in sentence_matches
            if match and match.group(0).strip()
        ]
        if not sentences:
            return normalized[:max_chars].rstrip(" ,;:") + "."

        kept_sentences: List[str] = []
        current_length = 0
        for sentence in sentences:
            projected = current_length + (1 if kept_sentences else 0) + len(sentence)
            if kept_sentences and projected > max_chars:
                break
            if not kept_sentences and len(sentence) > max_chars:
                break
            kept_sentences.append(sentence)
            current_length = projected

        if kept_sentences:
            return " ".join(kept_sentences).strip()

        window_start = max(0, max_chars - 120)
        prefix = normalized[: max_chars + 1]
        boundary_idx = max(
            prefix.rfind(". ", window_start),
            prefix.rfind("; ", window_start),
            prefix.rfind(", ", window_start),
        )
        if boundary_idx > 0:
            candidate = prefix[:boundary_idx].rstrip(" ,;:")
        else:
            whitespace_idx = normalized.rfind(" ", window_start, max_chars + 1)
            candidate = (
                normalized[:whitespace_idx].rstrip(" ,;:")
                if whitespace_idx > 0
                else normalized[:max_chars].rstrip(" ,;:")
            )
        if not candidate:
            candidate = normalized[:max_chars].rstrip(" ,;:")
        if candidate and candidate[-1] not in ".!?":
            candidate += "."
        return candidate

    def _ensure_scientific_story_present(
        self,
        markdown_text: str,
        draft: Dict[str, Any],
    ) -> str:
        scientific_story = str(draft.get("scientific_story", "") or "").strip()
        if not scientific_story:
            return markdown_text
        if self._text_contains_semantic_phrase(markdown_text, scientific_story):
            return markdown_text

        marker = "\n\n**Innovation Components**"
        if marker in markdown_text:
            intro, remainder = markdown_text.split(marker, 1)
            return (
                intro.rstrip()
                + f"\n\nScientific Intuition: {scientific_story}"
                + marker
                + remainder
            ).strip()
        return (
            markdown_text.rstrip()
            + f"\n\nScientific Intuition: {scientific_story}"
        ).strip()

    def _looks_like_markdown_hypothesis(self, text: str) -> bool:
        if not text or not isinstance(text, str):
            return False
        required_markers = [
            "**Core Innovation**",
            "**Innovation Components**",
            "**Specific Method**",
            "**Falsifiability Conditions**",
            "**Feasibility**",
            "**MVP Plan**",
            "**Novelty**",
        ]
        return all(marker in text for marker in required_markers)

    def _normalize_text_for_semantic_match(self, text: str) -> str:
        normalized = str(text or "").lower()
        normalized = normalized.replace("_", " ").replace("-", " ")
        normalized = re.sub(r"\s+", " ", normalized)
        return normalized.strip()

    def _text_contains_semantic_phrase(self, haystack: str, needle: str) -> bool:
        normalized_needle = self._normalize_text_for_semantic_match(needle)
        if not normalized_needle:
            return False
        return normalized_needle in self._normalize_text_for_semantic_match(haystack)

    def _extract_semantic_anchor_tokens(self, values: List[str], *, limit: int = 8) -> List[str]:
        seen = set()
        ordered_tokens: List[str] = []
        for value in values:
            for token in re.findall(r"[a-z0-9]+", self._normalize_text_for_semantic_match(value)):
                if len(token) <= 2 or token in self.DIVERSITY_STOPWORDS or token in seen:
                    continue
                seen.add(token)
                ordered_tokens.append(token)
                if len(ordered_tokens) >= limit:
                    return ordered_tokens
        return ordered_tokens

    def _count_present_anchor_tokens(self, text: str, tokens: List[str]) -> int:
        normalized_text = self._normalize_text_for_semantic_match(text)
        present = 0
        for token in tokens:
            if re.search(rf"\b{re.escape(token)}\b", normalized_text):
                present += 1
        return present

    def _audit_finalized_markdown_alignment(
        self,
        markdown_text: str,
        draft: Dict[str, Any],
    ) -> Dict[str, Any]:
        issues: List[str] = []
        benchmark_plan = draft.get("benchmark_plan", {}) if isinstance(draft.get("benchmark_plan", {}), dict) else {}
        baseline = str(draft.get("primary_baseline", "") or "").strip()
        benchmark_values = [
            str(benchmark_plan.get("task", "") or "").strip(),
            str(benchmark_plan.get("dataset_or_benchmark", "") or "").strip(),
            str(benchmark_plan.get("metric", "") or "").strip(),
        ]
        mechanism_values = [
            str(item).strip()
            for item in draft.get("mechanism_tags", [])
            if str(item).strip()
        ]
        implementation_values = [
            str(item).strip()
            for item in draft.get("implementation_diff", [])
            if str(item).strip()
        ]

        if baseline and not self._text_contains_semantic_phrase(markdown_text, baseline):
            issues.append(f"Missing draft baseline anchor: {baseline}")

        matched_benchmark_values = 0
        missing_benchmark_values: List[str] = []
        non_empty_benchmark_values = [value for value in benchmark_values if value]
        for value in benchmark_values:
            if not value:
                continue
            if self._text_contains_semantic_phrase(markdown_text, value):
                matched_benchmark_values += 1
            else:
                missing_benchmark_values.append(value)
        if non_empty_benchmark_values and matched_benchmark_values < min(2, len(non_empty_benchmark_values)):
            issues.extend(
                f"Missing benchmark-plan anchor: {value}"
                for value in missing_benchmark_values
            )
            issues.append("Too few benchmark-plan anchors survived finalize.")

        mechanism_anchor_tokens = self._extract_semantic_anchor_tokens(
            mechanism_values + implementation_values,
            limit=10,
        )
        if mechanism_anchor_tokens:
            required_matches = 1 if len(mechanism_anchor_tokens) == 1 else 2
            matched_tokens = self._count_present_anchor_tokens(
                markdown_text,
                mechanism_anchor_tokens,
            )
            if matched_tokens < required_matches:
                issues.append(
                    "Mechanism and implementation anchors drifted beyond the structured draft."
                )

        return {
            "is_aligned": not issues,
            "issues": issues,
        }

    def _render_structured_draft_to_markdown(self, draft: Dict[str, Any]) -> str:
        benchmark_plan = draft.get("benchmark_plan", {}) if isinstance(draft.get("benchmark_plan", {}), dict) else {}
        benchmark_task = str(benchmark_plan.get("task", "") or "").strip() or "named benchmark task"
        benchmark_name = str(benchmark_plan.get("dataset_or_benchmark", "") or "").strip() or "named public benchmark"
        benchmark_metric = str(benchmark_plan.get("metric", "") or "").strip() or "named evaluation metric"
        primary_baseline = draft.get("primary_baseline", "strong baseline")
        implementation_diff = draft.get("implementation_diff", []) if isinstance(draft.get("implementation_diff"), list) else []
        mechanism_tags = draft.get("mechanism_tags", []) if isinstance(draft.get("mechanism_tags"), list) else []
        tag_summary = ", ".join(mechanism_tags[:3]) if mechanism_tags else "baseline extension"
        first_change = implementation_diff[0] if implementation_diff else "Add a concrete baseline modification."
        second_change = (
            implementation_diff[1]
            if len(implementation_diff) > 1
            else "Keep the first version narrow enough for isolated testing."
        )
        third_change = (
            implementation_diff[2]
            if len(implementation_diff) > 2
            else "Use matched controls to isolate whether the mechanism is genuinely useful."
        )

        lines = [f"**Core Innovation**: {draft.get('short_hypothesis', '')}"]
        scientific_story = str(draft.get("scientific_story", "") or "").strip()
        if scientific_story:
            lines.extend(
                [
                    "",
                    f"Scientific Intuition: {scientific_story}",
                ]
            )
        lines.extend(
            [
                "",
                "**Innovation Components** (MUST be independently verifiable):",
                f"- Component A: {first_change} - [EMPIRICAL] - Compare against {primary_baseline} on {benchmark_name} using {benchmark_metric}.",
                f"- Component B: {second_change} - [EMPIRICAL] - Run an isolation ablation showing whether this change improves the core metric without hidden coupling.",
                f"- Component C: {third_change} - [EMPIRICAL] - Evaluate whether the claimed gain survives matched-capacity or simpler controls.",
                "",
                "**Specific Method**:",
                f"- Architecture: Start from {primary_baseline} and introduce the following concrete mechanism tags: {tag_summary}.",
                "- Loss Function: Keep the baseline loss where possible and add only the smallest auxiliary objective justified by the MVP claim.",
                f"- Training Strategy: {draft.get('mvp_scope', '')}",
                "",
                "**Mathematical Formalization**: Keep only the minimum formalization required to define the mechanism clearly; add detailed equations during downstream refinement if the design survives validation.",
                "",
                f"**Falsifiability Conditions**: {draft.get('falsifiability_test', '')}",
                "",
                "**Feasibility**:",
                f"- Data Source: Use the named benchmark or dataset in the benchmark plan: {benchmark_name}.",
                f"- Compute: Primary execution risk: {draft.get('compute_budget_risk', '')}",
                f"- Concrete Baselines: {primary_baseline}",
                f"- Validation Metrics: {benchmark_metric}",
                "",
                "**MVP Plan**:",
                f"- MVP Scope: {draft.get('mvp_scope', '')}",
                f"- MVP Baseline: {primary_baseline}",
                f"- MVP Budget: Constrain the first run to the benchmark task `{benchmark_task}` on `{benchmark_name}` with ordinary lab-scale compute.",
                f"- MVP Success Test: Beat {primary_baseline} on {benchmark_metric} for the declared MVP scope, or fail the draft's falsifiability test.",
                "",
                f"**Novelty**: {draft.get('related_work_boundary', '')}",
            ]
        )
        return "\n".join(lines).strip()

    def _extract_hypotheses_from_response(self, response: str) -> List[str]:
        if not response or not isinstance(response, str):
            return []

        parsed_hypotheses = []
        primary_matches = re.findall(
            r"--- Hypothesis \d+ ---\s*(.*?)(?=--- Hypothesis \d+ ---|\Z)",
            response,
            re.DOTALL,
        )
        if primary_matches:
            parsed_hypotheses = [match.strip() for match in primary_matches if match.strip()]

        if not parsed_hypotheses:
            alt_matches = re.findall(
                r"(?:^|\n)---?\s*Hypothesis\s*(\d+)\s*---?\s*\n(.*?)(?=(?:^|\n)---?\s*Hypothesis\s*\d+\s*---?|\Z)",
                response,
                re.DOTALL | re.IGNORECASE,
            )
            if alt_matches:
                parsed_hypotheses = [match[1].strip() for match in alt_matches if isinstance(match, tuple) and match[1].strip()]

        if not parsed_hypotheses and response.strip():
            parsed_hypotheses = [response.strip()]

        return parsed_hypotheses

    def _build_diversity_avoidance_block(self, collected_hypotheses: List[str], angle: str, attempt_idx: int) -> str:
        if not collected_hypotheses:
            return ""

        excerpts = []
        for idx, hypothesis in enumerate(collected_hypotheses[-3:], start=1):
            normalized = re.sub(r"\s+", " ", hypothesis).strip()
            excerpt = normalized[:HypothesisConfig.DIVERSITY_AVOIDANCE_EXCERPT_CHARS]
            excerpts.append(f"Accepted candidate {idx}: {excerpt}")

        guidance = [
            "MATERIAL DISTINCTNESS FROM ALREADY ACCEPTED CANDIDATES (CRITICAL):",
            f"- You are generating the {angle} angle candidate.",
            "- Do not restate the same core mechanism, training recipe, or validation claim.",
            "- Different wording is not enough; the mechanistic idea and validation path must change materially.",
        ]
        if attempt_idx > 0:
            guidance.append("- Previous attempt was too similar. Increase mechanistic and evaluation separation.")
        guidance.extend([f"- {item}" for item in excerpts])
        return "\n".join(guidance)

    def _token_signature(self, text: str) -> set:
        tokens = re.findall(r"[a-z0-9]+", str(text or "").lower())
        return {
            token
            for token in tokens
            if len(token) > 2 and token not in self.DIVERSITY_STOPWORDS
        }

    def _is_semantically_similar(self, candidate: str, existing_candidates: List[str]) -> bool:
        normalized_candidate = re.sub(r"\s+", " ", str(candidate or "").lower()).strip()
        if not normalized_candidate:
            return False

        candidate_prefix = normalized_candidate[:240]
        candidate_tokens = self._token_signature(candidate)
        threshold = HypothesisConfig.DIVERSITY_SIMILARITY_THRESHOLD

        for existing in existing_candidates:
            normalized_existing = re.sub(r"\s+", " ", str(existing or "").lower()).strip()
            if not normalized_existing:
                continue
            if candidate_prefix == normalized_existing[:240]:
                return True

            existing_tokens = self._token_signature(existing)
            if not candidate_tokens or not existing_tokens:
                continue
            overlap = candidate_tokens & existing_tokens
            union = candidate_tokens | existing_tokens
            similarity = len(overlap) / len(union) if union else 0.0
            if similarity >= threshold:
                return True

        return False
