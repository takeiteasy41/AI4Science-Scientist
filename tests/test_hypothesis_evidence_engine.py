from copy import deepcopy

from core.hypothesis_evidence_engine import (
    annotate_hypothesis_evidence_tier,
    classify_hypothesis_evidence_tier,
)


def _grounding_report(
    novelty_risk: str,
    *,
    grounding_confidence: str = "high",
    similar_papers=None,
    retrieval_hit_count: int | None = None,
    entity_normalization_warnings=None,
):
    papers = (
        similar_papers
        if similar_papers is not None
        else [
            {
                "title": "Nearest Prior Work",
                "year": 2024,
                "citation_count": 12,
            }
        ]
    )
    return {
        "novelty_risk": novelty_risk,
        "grounding_confidence": grounding_confidence,
        "similar_papers": papers,
        "retrieval_hit_count": (
            int(retrieval_hit_count)
            if retrieval_hit_count is not None
            else len(papers)
        ),
        "entity_normalization_warnings": list(entity_normalization_warnings or []),
    }


def test_classify_hypothesis_evidence_tier_distinguishes_a_b_c_d():
    assert classify_hypothesis_evidence_tier(
        _grounding_report("low", grounding_confidence="high", retrieval_hit_count=3)
    ) == "Tier A"
    assert classify_hypothesis_evidence_tier(
        _grounding_report("medium", grounding_confidence="high", retrieval_hit_count=2)
    ) == "Tier B"
    assert classify_hypothesis_evidence_tier(
        _grounding_report(
            "unknown",
            grounding_confidence="low",
            similar_papers=[],
            retrieval_hit_count=3,
            entity_normalization_warnings=["Sparse grounding entities"],
        )
    ) == "Tier C"
    assert classify_hypothesis_evidence_tier(
        _grounding_report("high", grounding_confidence="high", retrieval_hit_count=3)
    ) == "Tier D"


def test_annotate_hypothesis_evidence_tier_returns_copy_without_mutating_input():
    original = _grounding_report(
        "unknown",
        grounding_confidence="low",
        similar_papers=[],
        retrieval_hit_count=2,
        entity_normalization_warnings=["Sparse grounding entities"],
    )
    snapshot = deepcopy(original)

    annotated = annotate_hypothesis_evidence_tier(original)

    assert annotated["evidence_tier"] == "Tier C"
    assert "evidence_tier" not in original
    assert original == snapshot
