# agents/judge.py
import json
import math
import random
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from termcolor import colored

from agents.base import BaseAgent
from core.settings import Config, HypothesisConfig, LLMConfig


class TournamentJudgeAgent(BaseAgent):
    _SCORE_CRITERIA = ("novelty", "soundness", "feasibility", "impact")
    _DEFAULT_SCORE_WEIGHTS = {
        "novelty": 0.30,
        "soundness": 0.25,
        "feasibility": 0.25,
        "impact": 0.20,
    }

    def __init__(self):
        super().__init__(name="TournamentJudge", role="Chair of the scientific review committee")
        self.last_selection_result = None
        self.domain_weights = {
            "protein_structure": {"novelty": 0.35, "soundness": 0.25, "feasibility": 0.20, "impact": 0.20},
            "mathematical_discovery": {"novelty": 0.30, "soundness": 0.35, "feasibility": 0.15, "impact": 0.20},
            "mrna_lnp": {"novelty": 0.25, "soundness": 0.25, "feasibility": 0.30, "impact": 0.20},
            "unknown": {"novelty": 0.30, "soundness": 0.25, "feasibility": 0.25, "impact": 0.20},
        }

        default_models = ["glm-5.1", "kimi-k2.5", "minimax-m2.5", "deepseek-v3.2", "doubao-seed-2.0-pro", "gpt-5.4"]
        configured_models = Config.TOURNAMENT_JUDGE_MODELS
        if not isinstance(configured_models, list) or not configured_models:
            configured_models = default_models

        self.voting_models = [model for model in configured_models if isinstance(model, str) and model.strip()] or default_models
        self.model_vote_max_retries = max(1, int(Config.TOURNAMENT_JUDGE_MAX_RETRIES))
        self.model_vote_retry_delay = max(0.5, float(Config.TOURNAMENT_JUDGE_RETRY_DELAY))
        self.max_parallel_votes = max(1, len(self.voting_models))

    def select_best_hypothesis(
        self,
        hypotheses: list,
        candidate_summaries: list,
        goal: str,
        domain_key: str = "unknown",
    ) -> int:
        result = self.select_best(goal=goal, candidate_summaries=candidate_summaries, domain_key=domain_key)
        self.last_selection_result = result

        if isinstance(result, dict):
            report = result.get("report")
            if isinstance(report, str) and report.strip():
                print(colored("\n" + "=" * 60, "cyan"))
                print(colored("Judge Voting Report", "cyan", attrs=["bold"]))
                print(colored("=" * 60, "cyan"))
                print(report)

            winner = result.get("winner", 1)
            try:
                winner_idx = int(winner) - 1
            except Exception:
                winner_idx = 0
            return min(max(winner_idx, 0), max(len(hypotheses) - 1, 0))

        if isinstance(result, str):
            match = re.search(r"WINNER.*?Hypothesis (\d+)", result, re.IGNORECASE)
            if match:
                return int(match.group(1)) - 1
            match = re.search(r'"winner"\s*:\s*(\d+)', result)
            if match:
                return int(match.group(1)) - 1

        return 0

    def _build_candidate_packet(self, candidate_summaries: list) -> str:
        blocks = []
        for idx, item in enumerate(candidate_summaries, start=1):
            summary = item if isinstance(item, dict) else {}
            quality = summary.get("quality_summary", {})
            scores = quality.get("scores", {}) if isinstance(quality, dict) else {}
            decision_signals = summary.get("decision_signals", [])
            if not isinstance(decision_signals, list):
                decision_signals = []
            decision_signal_text = "; ".join([str(signal).strip() for signal in decision_signals if str(signal).strip()]) or "None"
            block = [
                f"### Hypothesis {idx}",
                f"Core hypothesis: {summary.get('hypothesis_excerpt', '')}",
                f"Overall grade: {quality.get('overall_grade', 'unknown')}",
                (
                    "Scores: "
                    f"specificity={scores.get('specificity', 'n/a')}, "
                    f"feasibility={scores.get('feasibility', 'n/a')}, "
                    f"novelty={scores.get('novelty', 'n/a')}, "
                    f"measurability={scores.get('measurability', 'n/a')}, "
                    f"claim_clarity={scores.get('claim_clarity', 'n/a')}"
                ),
                f"Strengths: {', '.join(quality.get('strengths', [])) or 'None'}",
                f"Weaknesses: {', '.join(quality.get('weaknesses', [])) or 'None'}",
                f"Improvement suggestions: {', '.join(quality.get('improvement_suggestions', [])) or 'None'}",
                f"Debate summary: {summary.get('debate_summary', 'No debate summary available.')}",
            ]
            if HypothesisConfig.JUDGE_USE_STRUCTURED_SUMMARIES:
                block.extend(
                    [
                        f"Cross-candidate summary: {summary.get('cross_candidate_summary', '') or 'None'}",
                        f"Grafting summary: {summary.get('grafting_summary', '') or 'None'}",
                        f"Structured decision signals: {decision_signal_text}",
                    ]
                )
            blocks.append("\n".join(block))
        return "\n\n".join(blocks)

    def _build_judge_prompt(self, goal, domain_key, candidate_summaries, weights):
        candidates_block = self._build_candidate_packet(candidate_summaries)
        return f"""
        GOAL: {goal}
        DOMAIN: {domain_key}

        CANDIDATE SUMMARIES:
        {candidates_block}

        TASK:
        Select the SINGLE BEST research hypothesis for this specific goal and domain.

        HARD DECISION RULES:
        - Goal alignment is mandatory. Do not pick the most eloquent candidate if it drifts from the goal.
        - Strongly penalize weak feasibility or weak claim clarity.
        - Prefer hypotheses with explicit falsifiability, baselines, and measurable validation paths.
        - Use debate summaries as risk evidence, not as stylistic persuasion.
        - Treat structured decision signals as compressed evidence from single-candidate debate, cross-candidate comparison, and graft evaluation.
        - If structured signals and raw debate text conflict, prefer the more concrete and measurable evidence.
        - Do not over-credit grafted synthesis unless feasibility and claim clarity remain credible.

        RUBRIC (0-10) with weights:
        1. Novelty ({weights['novelty'] * 100:.0f}%): novel contribution relative to strong baselines.
        2. Soundness ({weights['soundness'] * 100:.0f}%): scientific rigor, internal consistency, defensibility.
        3. Feasibility ({weights['feasibility'] * 100:.0f}%): implementability with realistic data and compute.
        4. Impact ({weights['impact'] * 100:.0f}%): potential scientific or practical upside.

        OUTPUT FORMAT (JSON ONLY):
        {{
            "analysis": [
                {{
                    "hypothesis": 1,
                    "goal_alignment": 0-10,
                    "novelty": 0-10,
                    "soundness": 0-10,
                    "feasibility": 0-10,
                    "impact": 0-10,
                    "weighted_score": 0-10,
                    "reason": "brief explanation grounded in the goal and evidence"
                }}
            ],
            "winner": 1,
            "reason": "definitive reason for the winner"
        }}

        Return ONLY valid JSON.
        """

    def _build_runoff_prompt(self, goal, domain_key, finalist_summaries, weights):
        candidates_block = self._build_candidate_packet(finalist_summaries)
        return f"""
        CLOSE-CALL RUNOFF

        GOAL: {goal}
        DOMAIN: {domain_key}

        FINALIST SUMMARIES:
        {candidates_block}

        TASK:
        The first-round vote was too close to trust a coarse majority alone.
        Re-evaluate ONLY these finalists and select the SINGLE BEST hypothesis.

        HARD DECISION RULES:
        - Be decisive: do not return a tie.
        - Goal alignment, feasibility, and claim clarity take priority over stylistic novelty.
        - Use structured signals as evidence, but prefer the more concrete and measurable candidate when evidence conflicts.
        - Penalize hidden coupling, vague validation paths, and fragile assumptions.

        RUBRIC (0-10) with weights:
        1. Novelty ({weights['novelty'] * 100:.0f}%)
        2. Soundness ({weights['soundness'] * 100:.0f}%)
        3. Feasibility ({weights['feasibility'] * 100:.0f}%)
        4. Impact ({weights['impact'] * 100:.0f}%)

        OUTPUT FORMAT (JSON ONLY):
        {{
            "analysis": [
                {{
                    "hypothesis": 1,
                    "goal_alignment": 0-10,
                    "novelty": 0-10,
                    "soundness": 0-10,
                    "feasibility": 0-10,
                    "impact": 0-10,
                    "weighted_score": 0-10,
                    "reason": "brief explanation grounded in the goal and close-call evidence"
                }}
            ],
            "winner": 1,
            "reason": "definitive reason for the runoff winner"
        }}

        Return ONLY valid JSON.
        """

    def _extract_judge_result(self, response: str, hypothesis_count: int, weights=None):
        if not response or not isinstance(response, str):
            return None

        candidate_json_texts = []
        fenced_matches = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", response, re.DOTALL)
        candidate_json_texts.extend(fenced_matches)

        json_match = re.search(r"\{.*\}", response, re.DOTALL)
        if json_match:
            candidate_json_texts.append(json_match.group(0))
        candidate_json_texts.append(response.strip())

        for json_text in candidate_json_texts:
            try:
                result = json.loads(json_text)
            except Exception:
                continue

            normalized = self._normalize_judge_result(result, hypothesis_count, weights=weights)
            if normalized:
                normalized["raw_response"] = response
                return normalized

        fallback_match = re.search(r'"winner"\s*:\s*(\d+)', response)
        if not fallback_match:
            fallback_match = re.search(r"WINNER.*?Hypothesis\s*(\d+)", response, re.IGNORECASE)
        if fallback_match:
            winner = int(fallback_match.group(1))
            if 1 <= winner <= hypothesis_count:
                return {
                    "winner": winner,
                    "reason": "Winner parsed from non-JSON response",
                    "analysis": [],
                    "weighted_scores": {},
                    "raw_response": response,
                }

        return None

    def _recompute_weighted_score(self, item, weights):
        weighted_sum = 0.0
        total_weight = 0.0
        for criterion in self._SCORE_CRITERIA:
            raw_score = item.get(criterion)
            raw_weight = weights.get(criterion)
            if isinstance(raw_score, bool) or isinstance(raw_weight, bool):
                return None
            try:
                score = float(raw_score)
                weight = float(raw_weight)
            except (TypeError, ValueError):
                return None
            if (
                not math.isfinite(score)
                or score < 0
                or score > 10
                or not math.isfinite(weight)
                or weight < 0
            ):
                return None
            weighted_sum += score * weight
            total_weight += weight

        if total_weight <= 0:
            return None
        return weighted_sum / total_weight

    def _normalize_judge_result(self, result, hypothesis_count: int, weights=None):
        if not isinstance(result, dict):
            return None

        winner = result.get("winner")
        if isinstance(winner, str):
            digit_match = re.search(r"\d+", winner)
            winner = int(digit_match.group()) if digit_match else None
        if (
            isinstance(winner, bool)
            or not isinstance(winner, int)
            or winner < 1
            or winner > hypothesis_count
        ):
            return None

        analysis = result.get("analysis", [])
        if not isinstance(analysis, list):
            analysis = []

        scoring_weights = (
            weights
            if isinstance(weights, dict)
            else getattr(self, "domain_weights", {}).get(
                "unknown",
                self._DEFAULT_SCORE_WEIGHTS,
            )
        )
        weighted_scores = {}
        normalized_analysis = []
        for item in analysis:
            if not isinstance(item, dict):
                continue
            normalized_item = dict(item)
            normalized_item.pop("weighted_score", None)
            normalized_analysis.append(normalized_item)

            hypothesis_num = item.get("hypothesis")
            if isinstance(hypothesis_num, str):
                hypothesis_match = re.search(r"\d+", hypothesis_num)
                hypothesis_num = int(hypothesis_match.group()) if hypothesis_match else None
            if (
                isinstance(hypothesis_num, bool)
                or not isinstance(hypothesis_num, int)
                or hypothesis_num < 1
                or hypothesis_num > hypothesis_count
            ):
                continue

            weighted_score = self._recompute_weighted_score(item, scoring_weights)
            if weighted_score is None:
                continue

            normalized_item["weighted_score"] = weighted_score
            weighted_scores[hypothesis_num] = weighted_score

        reason = result.get("reason", "")
        if not isinstance(reason, str):
            reason = str(reason)

        return {
            "winner": winner,
            "reason": reason.strip(),
            "analysis": normalized_analysis,
            "weighted_scores": weighted_scores,
        }

    def _judge_with_single_model(self, model_name: str, prompt: str, hypothesis_count: int, weights=None):
        for attempt in range(1, self.model_vote_max_retries + 1):
            response = self.llm.chat(
                self.role,
                prompt,
                temperature=0.2,
                max_retries=5,
                model=model_name,
                timeout=LLMConfig.REQUEST_TIMEOUT,
            )

            parsed = self._extract_judge_result(response, hypothesis_count, weights=weights)
            if parsed:
                parsed["model"] = model_name
                parsed["attempt"] = attempt
                return parsed

            if attempt < self.model_vote_max_retries:
                wait_time = self.model_vote_retry_delay * (2 ** (attempt - 1)) + random.uniform(0.0, 0.8)
                print(
                    colored(
                        f"   [Judge Retry] {model_name} returned invalid output on attempt {attempt}/{self.model_vote_max_retries}; retrying in {wait_time:.1f}s",
                        "yellow",
                    )
                )
                time.sleep(wait_time)

        return None

    def _aggregate_votes(self, model_results: list, hypothesis_count: int):
        votes = {idx: 0 for idx in range(1, hypothesis_count + 1)}
        weighted_score_pool = {idx: [] for idx in range(1, hypothesis_count + 1)}

        for item in model_results:
            winner = int(item["winner"])
            votes[winner] += 1
            for hypothesis_num, score in item.get("weighted_scores", {}).items():
                if hypothesis_num in weighted_score_pool:
                    weighted_score_pool[hypothesis_num].append(score)

        avg_scores = {}
        for hypothesis_num, score_list in weighted_score_pool.items():
            avg_scores[hypothesis_num] = (sum(score_list) / len(score_list)) if score_list else None

        max_votes = max(votes.values()) if votes else 0
        finalists = [idx for idx, count in votes.items() if count == max_votes and count > 0]

        tie_note = ""
        if len(finalists) == 1:
            winner = finalists[0]
        else:
            finalist_avg = {idx: (avg_scores[idx] if avg_scores[idx] is not None else -1.0) for idx in finalists}
            best_avg = max(finalist_avg.values()) if finalist_avg else -1.0
            finalists_after_score = [idx for idx, score in finalist_avg.items() if score == best_avg]
            if len(finalists_after_score) == 1:
                winner = finalists_after_score[0]
                tie_note = "Tie broken by average weighted score."
            else:
                winner = min(finalists_after_score) if finalists_after_score else 1
                tie_note = "Tie broken by lower hypothesis index after equal votes and scores."

        return winner, votes, avg_scores, tie_note

    def _rank_hypotheses(self, votes: dict, avg_scores: dict, hypothesis_count: int):
        ranking = []
        for hypothesis_num in range(1, hypothesis_count + 1):
            ranking.append(
                (
                    hypothesis_num,
                    votes.get(hypothesis_num, 0),
                    avg_scores.get(hypothesis_num),
                )
            )

        ranking.sort(
            key=lambda item: (
                -item[1],
                -(item[2] if item[2] is not None else -1.0),
                item[0],
            )
        )
        return ranking

    def _classify_adaptive_branching(self, votes: dict, avg_scores: dict, hypothesis_count: int):
        ranking = self._rank_hypotheses(votes, avg_scores, hypothesis_count)
        if len(ranking) < 2:
            return {
                "mode": "single_candidate",
                "top_candidates": [ranking[0][0]] if ranking else [1],
                "vote_margin": None,
                "score_margin": None,
            }

        top_candidate = ranking[0]
        runner_up = ranking[1]
        vote_margin = top_candidate[1] - runner_up[1]
        top_score = top_candidate[2]
        runner_score = runner_up[2]
        if top_score is None or runner_score is None:
            score_margin = None
        else:
            score_margin = top_score - runner_score

        close_call = (
            vote_margin <= HypothesisConfig.JUDGE_CLOSE_CALL_MAX_VOTE_MARGIN
            and score_margin is not None
            and score_margin <= HypothesisConfig.JUDGE_CLOSE_CALL_MAX_SCORE_MARGIN
        )
        clear_win = (
            vote_margin >= HypothesisConfig.JUDGE_CLEAR_WIN_MIN_VOTE_MARGIN
            and score_margin is not None
            and score_margin >= HypothesisConfig.JUDGE_CLEAR_WIN_MIN_SCORE_MARGIN
        )

        mode = "standard"
        if close_call:
            mode = "close_call"
        elif clear_win:
            mode = "clear_win"

        top_k = max(2, HypothesisConfig.JUDGE_RUNOFF_TOP_K)
        top_candidates = [item[0] for item in ranking[:top_k]]
        return {
            "mode": mode,
            "top_candidates": top_candidates,
            "vote_margin": vote_margin,
            "score_margin": score_margin,
        }

    def _collect_model_votes(self, prompt: str, hypothesis_count: int, log_prefix: str, weights=None):
        model_results = []
        for model_name in self.voting_models:
            print(colored(f"   [{log_prefix}] {model_name} is evaluating the candidates...", "cyan"))

        with ThreadPoolExecutor(max_workers=self.max_parallel_votes) as executor:
            future_to_model = {
                executor.submit(
                    self._judge_with_single_model,
                    model_name,
                    prompt,
                    hypothesis_count,
                    weights,
                ): model_name
                for model_name in self.voting_models
            }

            for future in as_completed(future_to_model):
                model_name = future_to_model[future]
                try:
                    result = future.result()
                except Exception:
                    result = None

                if result:
                    model_results.append(result)
                    print(colored(f"   [{log_prefix}] {model_name} -> Hypothesis {result['winner']}", "green"))
                else:
                    print(
                        colored(
                            f"   [{log_prefix}] {model_name} failed after {self.model_vote_max_retries} attempts and is treated as abstaining",
                            "red",
                        )
                    )
        return model_results

    def _run_close_call_runoff(self, goal, domain_key, candidate_summaries, weights, finalist_indices):
        finalists = []
        index_map = {}
        for local_idx, global_idx in enumerate(finalist_indices, start=1):
            if 1 <= global_idx <= len(candidate_summaries):
                finalists.append(candidate_summaries[global_idx - 1])
                index_map[local_idx] = global_idx

        if len(finalists) < 2:
            return None

        prompt = self._build_runoff_prompt(goal, domain_key, finalists, weights)
        runoff_results = self._collect_model_votes(
            prompt,
            len(finalists),
            "Judge Runoff",
            weights=weights,
        )
        if not runoff_results:
            return None

        mapped_results = []
        for item in runoff_results:
            mapped = dict(item)
            local_winner = int(mapped.get("winner", 1))
            mapped["winner"] = index_map.get(local_winner, finalist_indices[0])
            weighted_scores = {}
            for local_hypothesis, score in item.get("weighted_scores", {}).items():
                global_hypothesis = index_map.get(local_hypothesis)
                if global_hypothesis is not None:
                    weighted_scores[global_hypothesis] = score
            mapped["weighted_scores"] = weighted_scores
            mapped_results.append(mapped)

        winner, votes, avg_scores, tie_note = self._aggregate_votes(mapped_results, len(candidate_summaries))
        winning_reasons = [
            item.get("reason", "")
            for item in mapped_results
            if item.get("winner") == winner and item.get("reason")
        ]
        final_reason = winning_reasons[0] if winning_reasons else "Selected by close-call runoff vote."
        return {
            "winner": winner,
            "reason": final_reason,
            "votes": votes,
            "avg_scores": avg_scores,
            "model_results": mapped_results,
            "tie_note": tie_note,
            "finalist_indices": finalist_indices,
        }

    def _build_voting_report(
        self,
        winner: int,
        votes: dict,
        avg_scores: dict,
        model_results: list,
        tie_note: str,
        adaptive_branching: dict = None,
        runoff_result: dict = None,
    ):
        lines = ["## Judge Analysis", "", "### Per-model votes"]
        for item in model_results:
            reason = (item.get("reason", "") or "").replace("\n", " ").strip()
            if len(reason) > 140:
                reason = reason[:140] + "..."
            lines.append(
                f"- {item.get('model')}: Hypothesis {item.get('winner')} (attempt {item.get('attempt', 1)}) | {reason or 'N/A'}"
            )

        lines.append("")
        lines.append("### Vote tally")
        for hypothesis_num in sorted(votes.keys()):
            avg_score = avg_scores.get(hypothesis_num)
            avg_text = f"{avg_score:.3f}" if avg_score is not None else "N/A"
            lines.append(f"- Hypothesis {hypothesis_num}: votes={votes[hypothesis_num]}, avg weighted_score={avg_text}")

        if tie_note:
            lines.append("")
            lines.append(f"- Tie handling: {tie_note}")

        if adaptive_branching:
            lines.append("")
            lines.append("### Adaptive branching")
            lines.append(
                f"- Mode: {adaptive_branching.get('mode', 'standard')}"
            )
            lines.append(
                f"- Vote margin: {adaptive_branching.get('vote_margin', 'N/A')}"
            )
            score_margin = adaptive_branching.get("score_margin")
            score_margin_text = f"{score_margin:.3f}" if isinstance(score_margin, (int, float)) else "N/A"
            lines.append(f"- Score margin: {score_margin_text}")
            finalists = adaptive_branching.get("top_candidates", [])
            if finalists:
                lines.append(f"- Finalists considered: {', '.join([f'Hypothesis {idx}' for idx in finalists])}")

        if runoff_result:
            lines.append("")
            lines.append("### Close-call runoff")
            for item in runoff_result.get("model_results", []):
                reason = (item.get("reason", "") or "").replace("\n", " ").strip()
                if len(reason) > 140:
                    reason = reason[:140] + "..."
                lines.append(
                    f"- {item.get('model')}: Hypothesis {item.get('winner')} (attempt {item.get('attempt', 1)}) | {reason or 'N/A'}"
                )

        lines.append("")
        lines.append("## Final winner")
        lines.append("")
        lines.append(f"**WINNER: Hypothesis {winner}**")
        return "\n".join(lines)

    def select_best(self, goal, candidate_summaries, domain_key="unknown"):
        weights = self.domain_weights.get(domain_key, self.domain_weights["unknown"])
        prompt = self._build_judge_prompt(goal, domain_key, candidate_summaries, weights)
        hypothesis_count = max(1, len(candidate_summaries))

        model_results = self._collect_model_votes(
            prompt,
            hypothesis_count,
            "Judge Vote",
            weights=weights,
        )
        if not model_results:
            report = (
                "## Judge Analysis\n\n"
                "### Per-model votes\n"
                "- All judge models failed, so the pipeline falls back to Hypothesis 1.\n\n"
                "## Final winner\n\n"
                "**WINNER: Hypothesis 1**"
            )
            return {
                "winner": 1,
                "reason": "All judge models failed; fallback winner is hypothesis 1.",
                "votes": {},
                "avg_scores": {},
                "model_results": [],
                "report": report,
            }

        winner, votes, avg_scores, tie_note = self._aggregate_votes(model_results, hypothesis_count)
        adaptive_branching = self._classify_adaptive_branching(votes, avg_scores, hypothesis_count)
        runoff_result = None
        if (
            HypothesisConfig.JUDGE_ENABLE_ADAPTIVE_BRANCHING
            and adaptive_branching.get("mode") == "close_call"
        ):
            runoff_result = self._run_close_call_runoff(
                goal,
                domain_key,
                candidate_summaries,
                weights,
                adaptive_branching.get("top_candidates", []),
            )
            if runoff_result:
                winner = runoff_result["winner"]
                votes = runoff_result["votes"]
                avg_scores = runoff_result["avg_scores"]
                tie_note = runoff_result["tie_note"]

        winning_reasons = [item.get("reason", "") for item in model_results if item.get("winner") == winner and item.get("reason")]
        if runoff_result:
            final_reason = runoff_result.get("reason", "") or "Selected by close-call runoff vote."
        else:
            final_reason = winning_reasons[0] if winning_reasons else "Selected by majority vote across independent judge models."
        report = self._build_voting_report(
            winner,
            votes,
            avg_scores,
            model_results,
            tie_note,
            adaptive_branching=adaptive_branching,
            runoff_result=runoff_result,
        )

        return {
            "winner": winner,
            "reason": final_reason,
            "votes": votes,
            "avg_scores": avg_scores,
            "model_results": model_results,
            "adaptive_branching": adaptive_branching,
            "runoff_results": runoff_result.get("model_results", []) if runoff_result else [],
            "report": report,
        }
