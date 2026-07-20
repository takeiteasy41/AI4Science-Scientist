from __future__ import annotations

from copy import deepcopy
from typing import Any


def classify_hypothesis_evidence_tier(
    grounding_report: dict[str, Any] | None,
) -> str:
    report = grounding_report if isinstance(grounding_report, dict) else {}
    novelty_risk = str(report.get("novelty_risk", "") or "unknown").strip().lower()
    grounding_confidence = str(
        report.get("grounding_confidence", "") or "unknown"
    ).strip().lower()
    similar_papers = (
        report.get("similar_papers", [])
        if isinstance(report.get("similar_papers", []), list)
        else []
    )
    retrieval_hit_count_raw = report.get("retrieval_hit_count", len(similar_papers))
    try:
        retrieval_hit_count = max(0, int(retrieval_hit_count_raw or 0))
    except (TypeError, ValueError):
        retrieval_hit_count = len(similar_papers)
    warnings = [
        str(item).strip()
        for item in report.get("entity_normalization_warnings", [])
        if str(item).strip()
    ]

    if not report:
        return "Tier D"

    # Preserve the Batch 4 gate semantics while moving the logic out of
    # DiscoveryWorkflow: clearly non-novel / high-overlap cases stay hard-reject.
    if novelty_risk == "high":
        return "Tier D"

    if similar_papers:
        if novelty_risk == "low" and grounding_confidence == "high":
            return "Tier A"
        return "Tier B"

    if retrieval_hit_count > 0:
        if novelty_risk in {"low", "medium"} and grounding_confidence in {"high", "medium"}:
            return "Tier B"
        return "Tier C"

    if warnings:
        return "Tier C"

    return "Tier D"


def annotate_hypothesis_evidence_tier(
    grounding_report: dict[str, Any] | None,
) -> dict[str, Any]:
    report = deepcopy(grounding_report) if isinstance(grounding_report, dict) else {}
    report["evidence_tier"] = classify_hypothesis_evidence_tier(report)
    return report


__all__ = [
    "annotate_hypothesis_evidence_tier",
    "classify_hypothesis_evidence_tier",
]
