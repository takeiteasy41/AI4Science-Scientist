from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class SupervisionDecisionContext:
    intent: str
    stage_state: dict[str, Any]
    artifact_probe: dict[str, Any]
    dataset_policy: str
    paper_entry_policy: str
    latest_message: str
    latest_errors: list[str]
    fallback_text: str
    experiment_state_summary: dict[str, Any] = field(default_factory=dict)
    state_evidence: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SupervisionDispatchContext:
    run_id: str
    supervision_state: dict[str, Any]
    supervision_gate: dict[str, Any]
    round_idx: int
    request: dict[str, Any] | None
    decision_context: SupervisionDecisionContext
    stage_state: dict[str, Any]
