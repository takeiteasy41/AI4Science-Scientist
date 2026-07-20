from __future__ import annotations

from typing import Any

from core.experiment_readiness import assess_paper_readiness
from core.experiment_state_summary import extract_canonical_stage_snapshot


class PaperGateJudge:
    """Thin boundary for paper-readiness decisions."""

    def judge(
        self,
        *,
        execution_stage: dict[str, Any],
        analysis_stage: dict[str, Any],
        stage_snapshot: dict[str, Any],
        experiment_state_summary: dict[str, Any],
        supervision_decision: dict[str, Any],
    ) -> dict[str, Any]:
        return assess_paper_readiness(
            execution_stage=execution_stage,
            analysis_stage=analysis_stage,
            stage_snapshot=extract_canonical_stage_snapshot(stage_snapshot),
            experiment_state_summary=experiment_state_summary,
            supervision_decision=supervision_decision,
        )
