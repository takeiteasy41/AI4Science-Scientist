import json
import os
import re
from datetime import datetime
from typing import Dict, List

from core.settings import HypothesisConfig


class FindingsMemory:
    FAILURE_STATUSES = {
        "FAILURE",
        "NEGATIVE_RESULT",
        "OBJECTIVE_UNMET",
        "RUNTIME_FAILURE",
    }

    def __init__(self, file_path="findings_memory.json"):
        self.file_path = file_path
        if not os.path.exists(file_path):
            with open(file_path, "w", encoding="utf-8") as f:
                json.dump([], f, ensure_ascii=False)

    def _load_entries(self) -> List[Dict]:
        try:
            with open(self.file_path, "r", encoding="utf-8") as f:
                payload = json.load(f)
        except Exception:
            return []
        return payload if isinstance(payload, list) else []

    def _save_entries(self, entries: List[Dict]):
        normalized_entries = entries if isinstance(entries, list) else []
        with open(self.file_path, "w", encoding="utf-8") as f:
            json.dump(normalized_entries, f, ensure_ascii=False, indent=4)

    def _normalize_goal_text(self, goal: str) -> str:
        text = str(goal or "").strip().lower()
        return re.sub(r"\s+", "", text)

    def _goal_tokens(self, goal: str) -> List[str]:
        return re.findall(r"[a-z0-9]+", str(goal or "").lower())

    def _goal_match_score(self, query_goal: str, candidate_goal: str) -> float:
        query_norm = self._normalize_goal_text(query_goal)
        candidate_norm = self._normalize_goal_text(candidate_goal)
        if not query_norm or not candidate_norm:
            return 0.0
        if query_norm == candidate_norm:
            return 1.0
        if len(query_norm) >= 12 and (query_norm in candidate_norm or candidate_norm in query_norm):
            return 0.85

        query_tokens = set(self._goal_tokens(query_goal))
        candidate_tokens = set(self._goal_tokens(candidate_goal))
        if not query_tokens or not candidate_tokens:
            return 0.0

        overlap = query_tokens & candidate_tokens
        union = query_tokens | candidate_tokens
        return len(overlap) / len(union) if union else 0.0

    def _truncate_text(self, text: str, limit: int) -> str:
        normalized = re.sub(r"\s+", " ", str(text or "")).strip()
        if len(normalized) <= limit:
            return normalized
        return normalized[: max(limit - 3, 1)].rstrip() + "..."

    def _append_entry(self, entry: Dict):
        entries = self._load_entries()
        experiment_id = str(entry.get("experiment_id", "") or "").strip()
        entry_type = str(entry.get("entry_type", "") or "").strip()

        if experiment_id and entry_type:
            entries = [
                item
                for item in entries
                if not (
                    str(item.get("experiment_id", "") or "").strip() == experiment_id
                    and str(item.get("entry_type", "") or "").strip() == entry_type
                )
            ]

        entries.append(entry)
        max_entries = max(10, int(HypothesisConfig.FINDINGS_MEMORY_MAX_ENTRIES))
        if len(entries) > max_entries:
            entries = entries[-max_entries:]
        self._save_entries(entries)

    def add_finding(
        self,
        goal: str,
        hypothesis: str,
        code: str,
        result: str,
        status_code: str,
        analysis: str = "",
        *,
        domain_key: str = "unknown",
        experiment_id: str = "",
        metadata: Dict = None,
    ):
        entry = {
            "entry_type": "experiment_outcome",
            "timestamp": datetime.now().isoformat(),
            "goal": goal,
            "goal_normalized": self._normalize_goal_text(goal),
            "domain_key": domain_key or "unknown",
            "experiment_id": experiment_id or "",
            "hypothesis": hypothesis,
            "code": code,
            "result": result,
            "status": status_code,
            "analysis": analysis,
            "metadata": metadata or {},
        }
        self._append_entry(entry)

    def add_hypothesis_outcome(
        self,
        *,
        goal: str,
        domain_key: str,
        win_hypothesis: str,
        lose_hypotheses: List[Dict],
        winner_reason: str,
        failure_modes: List[str],
        experiment_id: str = "",
        final_hypothesis: str = "",
    ):
        entry = {
            "entry_type": "hypothesis_outcome",
            "timestamp": datetime.now().isoformat(),
            "goal": goal,
            "goal_normalized": self._normalize_goal_text(goal),
            "domain_key": domain_key or "unknown",
            "experiment_id": experiment_id or "",
            "win_hypothesis": str(win_hypothesis or "").strip(),
            "final_hypothesis": str(final_hypothesis or "").strip(),
            "lose_hypotheses": lose_hypotheses if isinstance(lose_hypotheses, list) else [],
            "winner_reason": str(winner_reason or "").strip(),
            "failure_modes": [str(item).strip() for item in (failure_modes or []) if str(item).strip()],
            "status": "HYPOTHESIS_SELECTED",
        }
        self._append_entry(entry)

    def _entry_matches(
        self,
        entry: Dict,
        *,
        goal: str,
        domain_key: str = "unknown",
        min_goal_score: float = 0.5,
        entry_type: str = "",
    ) -> bool:
        if not isinstance(entry, dict):
            return False

        if entry_type and str(entry.get("entry_type", "") or "").strip() != entry_type:
            return False

        target_domain = str(domain_key or "unknown").strip()
        entry_domain = str(entry.get("domain_key", "") or entry.get("domain", "") or "unknown").strip()
        if target_domain and target_domain != "unknown" and entry_domain and entry_domain != target_domain:
            return False

        score = self._goal_match_score(goal, entry.get("goal", ""))
        return score >= min_goal_score

    def get_related_failures(self, goal: str, domain_key: str = "unknown") -> str:
        entries = self._load_entries()
        matched = [
            item
            for item in entries
            if self._entry_matches(item, goal=goal, domain_key=domain_key, min_goal_score=0.5)
            and str(item.get("status", "") or "").upper() in self.FAILURE_STATUSES
        ]

        if not matched:
            return "No historical failure records."

        matched.sort(key=lambda item: str(item.get("timestamp", "") or ""), reverse=True)
        lines = []
        for item in matched[:3]:
            status = str(item.get("status", "") or "").upper()
            status_label = "[Runtime failure]" if status == "FAILURE" else "[Weak results]"
            analysis_text = item.get("analysis", "No meta-analysis recorded")
            lines.append(
                f"- {status_label} Hypothesis: {self._truncate_text(item.get('hypothesis', ''), 80)}\n"
                f"  Observation: {self._truncate_text(item.get('result', ''), 120)}\n"
                f"  >> Lesson learned: {self._truncate_text(analysis_text, 180)}"
            )
        return "\n".join(lines)

    def build_hypothesis_generation_context(
        self,
        goal: str,
        domain_key: str = "unknown",
        *,
        max_items: int = 3,
        max_chars: int = 1200,
    ) -> Dict:
        if not HypothesisConfig.FINDINGS_MEMORY_ENABLED:
            return {"brief": "", "matched_entries": 0}

        entries = self._load_entries()
        matched = [
            item
            for item in entries
            if self._entry_matches(
                item,
                goal=goal,
                domain_key=domain_key,
                min_goal_score=0.5,
                entry_type="hypothesis_outcome",
            )
        ]
        matched.sort(key=lambda item: str(item.get("timestamp", "") or ""), reverse=True)
        matched = matched[: max(1, int(max_items or 1))]
        if not matched:
            return {"brief": "", "matched_entries": 0}

        sections = ["Historical hypothesis memory (auxiliary evidence only):"]
        for idx, item in enumerate(matched, start=1):
            winner = item.get("win_hypothesis") or item.get("final_hypothesis") or ""
            winner_reason = item.get("winner_reason", "")
            failure_modes = [
                str(mode).strip()
                for mode in (item.get("failure_modes", []) or [])
                if str(mode).strip()
            ][:3]
            loser_items = item.get("lose_hypotheses", []) or []
            loser_notes = []
            for loser in loser_items[:2]:
                if not isinstance(loser, dict):
                    continue
                hypothesis_excerpt = self._truncate_text(loser.get("hypothesis", ""), 90)
                reason = self._truncate_text(loser.get("why_lose", ""), 90)
                if hypothesis_excerpt or reason:
                    loser_notes.append(f"{hypothesis_excerpt} ({reason or 'not selected'})")

            sections.append(f"- Prior winner {idx}: {self._truncate_text(winner, 140)}")
            if winner_reason:
                sections.append(f"  Why it won: {self._truncate_text(winner_reason, 180)}")
            if failure_modes:
                sections.append(
                    f"  Recurrent failure modes: {'; '.join([self._truncate_text(item, 80) for item in failure_modes])}"
                )
            if loser_notes:
                sections.append(f"  Avoid repeating: {'; '.join(loser_notes)}")

        brief = "\n".join(sections).strip()
        brief = self._truncate_text(brief, max(120, int(max_chars or 1200)))
        return {
            "brief": brief,
            "matched_entries": len(matched),
        }
