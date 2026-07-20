from __future__ import annotations

from typing import Any

from core.benchmark_protocol import (
    BENCHMARK_COMPARABILITY_LEVELS,
    BenchmarkCandidate,
    BenchmarkEvidenceBundle,
    BenchmarkProtocol,
    normalize_benchmark_candidate_payload,
    normalize_benchmark_protocol_payload,
)


BENCHMARK_CLAIM_CEILINGS = (
    "internal_baseline_beaten",
    "literature_reference_beaten",
    "official_benchmark_sota_beaten",
)
EXTERNAL_REFERENCE_SOURCE_TYPES = {
    "official_benchmark",
    "structured_leaderboard",
    "primary_paper",
}
COMPARABILITY_SEVERITY = {
    "exact": 0,
    "partial": 1,
    "adjacent": 2,
    "invalid": 3,
}


def _normalize_string(value: Any) -> str:
    return str(value or "").strip()


def _normalize_string_lower(value: Any) -> str:
    return _normalize_string(value).lower()


def _normalize_string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    normalized: list[str] = []
    seen: set[str] = set()
    for item in value:
        text = _normalize_string(item)
        if not text or text in seen:
            continue
        normalized.append(text)
        seen.add(text)
    return normalized


def _normalize_protocol_like(payload: Any) -> dict[str, Any]:
    if isinstance(payload, BenchmarkProtocol):
        return payload.model_dump(mode="python")
    if isinstance(payload, dict):
        try:
            return normalize_benchmark_protocol_payload(payload)
        except Exception:
            return {
                "schema_version": _normalize_string(payload.get("schema_version", "")),
                "domain": _normalize_string(payload.get("domain", "")),
                "task": _normalize_string(payload.get("task", "")),
                "input_regime": _normalize_string(payload.get("input_regime", "")),
                "output_type": _normalize_string(payload.get("output_type", "")),
                "dataset_or_benchmark": _normalize_string(
                    payload.get("dataset_or_benchmark", "")
                ),
                "split_or_cutoff": _normalize_string(payload.get("split_or_cutoff", "")),
                "metric": _normalize_string(payload.get("metric", "")),
                "direction": _normalize_string(payload.get("direction", "")),
                "comparison_mode": _normalize_string(payload.get("comparison_mode", "")),
                "provenance_policy": _normalize_string_list(
                    payload.get("provenance_policy")
                ),
            }
    return {}


def _normalize_candidate_like(payload: Any) -> dict[str, Any]:
    if isinstance(payload, BenchmarkCandidate):
        return payload.model_dump(mode="python")
    if isinstance(payload, dict):
        try:
            return normalize_benchmark_candidate_payload(payload)
        except Exception:
            score = payload.get("score")
            try:
                normalized_score = float(score) if score is not None else None
            except Exception:
                normalized_score = None
            return {
                "schema_version": _normalize_string(payload.get("schema_version", "")),
                "model_name": _normalize_string(payload.get("model_name", "")),
                "score": normalized_score,
                "metric": _normalize_string(payload.get("metric", "")),
                "dataset": _normalize_string(payload.get("dataset", "")),
                "split": _normalize_string(payload.get("split", "")),
                "source_type": _normalize_string(payload.get("source_type", "")),
                "source_url": _normalize_string(payload.get("source_url", "")),
                "paper_doi": _normalize_string(payload.get("paper_doi", "")),
                "table_locator": _normalize_string(payload.get("table_locator", "")),
                "raw_evidence_excerpt": _normalize_string(
                    payload.get("raw_evidence_excerpt", "")
                ),
                "comparability": _normalize_string(payload.get("comparability", "")),
                "confidence": _normalize_string(payload.get("confidence", "")),
            }
    return {}


def _normalize_bundle_like(payload: Any) -> dict[str, Any]:
    if isinstance(payload, BenchmarkEvidenceBundle):
        return payload.model_dump(mode="python")
    if not isinstance(payload, dict):
        return {}
    raw_candidates = payload.get("candidates")
    normalized_candidates = []
    if isinstance(raw_candidates, list):
        normalized_candidates = [_normalize_candidate_like(item) for item in raw_candidates]
    normalized = dict(payload)
    normalized["protocol"] = _normalize_protocol_like(payload.get("protocol"))
    normalized["candidates"] = normalized_candidates
    normalized["selected_target"] = _normalize_candidate_like(
        payload.get("selected_target")
    )
    normalized["resolution_status"] = _normalize_string(
        payload.get("resolution_status", "")
    )
    normalized["resolution_reason"] = _normalize_string(
        payload.get("resolution_reason", "")
    )
    normalized["claim_ceiling"] = _normalize_string(payload.get("claim_ceiling", ""))
    return normalized


def _worse_comparability(left: str, right: str) -> str:
    if left not in COMPARABILITY_SEVERITY:
        return right if right in COMPARABILITY_SEVERITY else "invalid"
    if right not in COMPARABILITY_SEVERITY:
        return left
    if COMPARABILITY_SEVERITY[left] >= COMPARABILITY_SEVERITY[right]:
        return left
    return right


def assess_benchmark_candidate_comparability(
    protocol: Any,
    candidate: Any,
) -> dict[str, Any]:
    normalized_protocol = _normalize_protocol_like(protocol)
    normalized_candidate = _normalize_candidate_like(candidate)

    protocol_metric = _normalize_string_lower(normalized_protocol.get("metric", ""))
    candidate_metric = _normalize_string_lower(normalized_candidate.get("metric", ""))
    protocol_dataset = _normalize_string_lower(
        normalized_protocol.get("dataset_or_benchmark", "")
    )
    candidate_dataset = _normalize_string_lower(normalized_candidate.get("dataset", ""))
    protocol_split = _normalize_string_lower(
        normalized_protocol.get("split_or_cutoff", "")
    )
    candidate_split = _normalize_string_lower(normalized_candidate.get("split", ""))
    candidate_hint = _normalize_string_lower(
        normalized_candidate.get("comparability", "")
    )
    if candidate_hint not in BENCHMARK_COMPARABILITY_LEVELS:
        candidate_hint = ""

    reasons: list[str] = []
    exact_match_fields: list[str] = []
    mismatched_fields: list[str] = []

    if not protocol_metric or not protocol_dataset or not candidate_metric or not candidate_dataset:
        derived = "invalid"
        reasons.append("insufficient_protocol_or_candidate_fields")
        if not protocol_metric or not candidate_metric:
            mismatched_fields.append("metric")
        if not protocol_dataset or not candidate_dataset:
            mismatched_fields.append("dataset_or_benchmark")
    elif protocol_metric != candidate_metric:
        derived = "invalid"
        reasons.append("metric_mismatch")
        mismatched_fields.append("metric")
        if protocol_dataset == candidate_dataset:
            exact_match_fields.append("dataset_or_benchmark")
    elif protocol_dataset == candidate_dataset:
        exact_match_fields.extend(["metric", "dataset_or_benchmark"])
        if protocol_split == candidate_split:
            derived = "exact"
            exact_match_fields.append("split_or_cutoff")
            reasons.append("dataset_metric_split_aligned")
        else:
            derived = "partial"
            mismatched_fields.append("split_or_cutoff")
            reasons.append("split_mismatch_or_missing")
    else:
        derived = "adjacent"
        exact_match_fields.append("metric")
        mismatched_fields.append("dataset_or_benchmark")
        if protocol_split and candidate_split and protocol_split != candidate_split:
            mismatched_fields.append("split_or_cutoff")
        reasons.append("dataset_mismatch")

    effective = _worse_comparability(derived, candidate_hint)
    if candidate_hint and candidate_hint != derived:
        reasons.append(f"candidate_hint_downgraded_to_{candidate_hint}")

    return {
        "comparability": effective,
        "derived_comparability": derived,
        "candidate_hint": candidate_hint,
        "reason": reasons[0] if reasons else "",
        "reasons": reasons,
        "exact_match_fields": exact_match_fields,
        "mismatched_fields": mismatched_fields,
        "protocol_metric": normalized_protocol.get("metric", ""),
        "candidate_metric": normalized_candidate.get("metric", ""),
        "protocol_dataset_or_benchmark": normalized_protocol.get(
            "dataset_or_benchmark", ""
        ),
        "candidate_dataset": normalized_candidate.get("dataset", ""),
        "protocol_split_or_cutoff": normalized_protocol.get("split_or_cutoff", ""),
        "candidate_split": normalized_candidate.get("split", ""),
    }


def inspect_benchmark_candidate_provenance(candidate: Any) -> dict[str, Any]:
    normalized_candidate = _normalize_candidate_like(candidate)
    source_type = _normalize_string_lower(normalized_candidate.get("source_type", ""))
    source_url = _normalize_string(normalized_candidate.get("source_url", ""))
    paper_doi = _normalize_string(normalized_candidate.get("paper_doi", ""))

    reasons: list[str] = []
    if source_type in EXTERNAL_REFERENCE_SOURCE_TYPES and not (source_url or paper_doi):
        reasons.append("external_reference_missing_source_locator")
    if source_type == "official_benchmark" and not source_url:
        reasons.append("official_benchmark_missing_source_url")
    if not source_type:
        reasons.append("source_type_missing")

    return {
        "ready": len(reasons) == 0,
        "source_type": source_type,
        "has_source_url": bool(source_url),
        "has_paper_doi": bool(paper_doi),
        "reasons": reasons,
    }


def determine_benchmark_claim_ceiling(bundle: Any) -> dict[str, Any]:
    normalized_bundle = _normalize_bundle_like(bundle)
    protocol = normalized_bundle.get("protocol", {})
    selected_target = normalized_bundle.get("selected_target", {})
    resolution_status = _normalize_string_lower(
        normalized_bundle.get("resolution_status", "")
    )

    if not selected_target:
        return {
            "claim_ceiling": "internal_baseline_beaten",
            "comparability": "invalid",
            "confidence": "unknown",
            "can_claim_beat_sota": False,
            "prohibited_sota_claim_reasons": ["selected_target_missing"],
            "resolution_status": resolution_status or "unresolved",
            "source_type": "",
        }

    comparability = assess_benchmark_candidate_comparability(protocol, selected_target)
    provenance = inspect_benchmark_candidate_provenance(selected_target)
    confidence = _normalize_string_lower(selected_target.get("confidence", "unknown"))
    if confidence not in {"high", "medium", "low", "unknown"}:
        confidence = "unknown"
    source_type = provenance.get("source_type", "")

    prohibited_reasons: list[str] = []
    if comparability["comparability"] != "exact":
        prohibited_reasons.append(
            f"comparability_not_exact:{comparability['comparability']}"
        )
    if confidence != "high":
        prohibited_reasons.append(f"confidence_not_high:{confidence}")
    prohibited_reasons.extend(provenance.get("reasons", []))

    if source_type == "official_benchmark":
        if (
            comparability["comparability"] == "exact"
            and confidence == "high"
            and provenance["ready"]
        ):
            claim_ceiling = "official_benchmark_sota_beaten"
        elif provenance["ready"] and comparability["comparability"] in {
            "exact",
            "partial",
            "adjacent",
        }:
            claim_ceiling = "literature_reference_beaten"
        else:
            claim_ceiling = "internal_baseline_beaten"
    elif (
        source_type in EXTERNAL_REFERENCE_SOURCE_TYPES
        and provenance["ready"]
        and comparability["comparability"] in {"exact", "partial", "adjacent"}
    ):
        claim_ceiling = "literature_reference_beaten"
    else:
        claim_ceiling = "internal_baseline_beaten"

    return {
        "claim_ceiling": claim_ceiling,
        "comparability": comparability["comparability"],
        "derived_comparability": comparability["derived_comparability"],
        "candidate_hint": comparability["candidate_hint"],
        "confidence": confidence,
        "can_claim_beat_sota": claim_ceiling == "official_benchmark_sota_beaten",
        "prohibited_sota_claim_reasons": prohibited_reasons,
        "resolution_status": resolution_status or "unresolved",
        "source_type": source_type,
        "provenance_ready": provenance["ready"],
    }


__all__ = [
    "BENCHMARK_CLAIM_CEILINGS",
    "COMPARABILITY_SEVERITY",
    "EXTERNAL_REFERENCE_SOURCE_TYPES",
    "assess_benchmark_candidate_comparability",
    "determine_benchmark_claim_ceiling",
    "inspect_benchmark_candidate_provenance",
]
