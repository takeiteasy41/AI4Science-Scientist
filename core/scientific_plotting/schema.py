from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class FigureSpec:
    figure_id: str
    filename: str
    style: str
    role: str
    section_key: str
    title: str
    payload: dict[str, Any]
    plot_kind: str = ""
    artifact_type: str = "main_figure"
    caption_stub: str = ""
    claim_ids: list[str] = field(default_factory=list)
    source_evidence_ids: list[str] = field(default_factory=list)
    caption_intent: str = ""
    grouping_keys: list[str] = field(default_factory=list)
    review_mode: str = "heuristic"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ArtifactPlanItem:
    artifact_id: str
    artifact_type: str
    placement: str
    priority: int
    artifact_label: str = ""
    claim_ids: list[str] = field(default_factory=list)
    source_evidence_ids: list[str] = field(default_factory=list)
    render_contract: dict[str, Any] = field(default_factory=dict)
    caption_intent: str = ""
    appendix_ok: bool = False
    required_for_sections: list[str] = field(default_factory=list)
    summary_requirements: list[str] = field(default_factory=list)
    table_columns: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class FigureReview:
    figure_id: str
    filename: str
    role: str
    plot_kind: str = ""
    style: str = ""
    claim_ids: list[str] = field(default_factory=list)
    review_mode: str = "heuristic"
    review_basis: list[str] = field(default_factory=list)
    visual_summary: str = ""
    axis_readability: str = ""
    legend_readability: str = ""
    caption_match: str = ""
    supports_claim: bool = False
    problems: list[str] = field(default_factory=list)
    revision_actions: list[str] = field(default_factory=list)
    review_status: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class BlockedFigure:
    figure_id: str
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class FigureManifest:
    schema_version: str
    main_figure_names: list[str] = field(default_factory=list)
    appendix_figure_names: list[str] = field(default_factory=list)
    blocked_figures: list[BlockedFigure] = field(default_factory=list)
    render_log: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "main_figure_names": list(self.main_figure_names),
            "appendix_figure_names": list(self.appendix_figure_names),
            "blocked_figures": [
                blocked.to_dict() if hasattr(blocked, "to_dict") else blocked
                for blocked in self.blocked_figures
            ],
            "render_log": list(self.render_log),
        }
