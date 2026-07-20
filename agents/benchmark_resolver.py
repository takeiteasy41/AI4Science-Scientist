from __future__ import annotations

from typing import Any

from core.benchmark_claim_policy import (
    COMPARABILITY_SEVERITY,
    assess_benchmark_candidate_comparability,
    determine_benchmark_claim_ceiling,
)
from core.benchmark_profiles import (
    DEFAULT_BENCHMARK_PROFILE_REGISTRY,
    BenchmarkProfileRegistry,
    normalize_benchmark_task_name,
)
from core.benchmark_protocol import (
    build_empty_benchmark_evidence_bundle,
    normalize_benchmark_candidate_payload,
    normalize_benchmark_evidence_bundle_payload,
    normalize_benchmark_protocol_payload,
)


CONFIDENCE_SEVERITY = {
    "high": 0,
    "medium": 1,
    "low": 2,
    "unknown": 3,
}


class BenchmarkResolver:
    def __init__(
        self,
        profile_registry: BenchmarkProfileRegistry | None = None,
    ) -> None:
        self.profile_registry = profile_registry or DEFAULT_BENCHMARK_PROFILE_REGISTRY

    def resolve(
        self,
        protocol: Any,
        candidates: list[Any] | None = None,
    ) -> dict[str, Any]:
        normalized_protocol = normalize_benchmark_protocol_payload(protocol)
        selection = self.profile_registry.resolve_selection_from_protocol(
            normalized_protocol
        )
        comparison_protocol = dict(normalized_protocol)
        comparison_protocol["task"] = selection["resolved_task"]
        comparison_protocol["metric"] = selection["selected_metric"]
        comparison_protocol["dataset_or_benchmark"] = selection["resolved_benchmark"]

        annotated_candidates = self._annotate_candidates(
            comparison_protocol=comparison_protocol,
            selection=selection,
            candidates=candidates or [],
        )
        bundle = build_empty_benchmark_evidence_bundle(comparison_protocol)
        bundle["candidates"] = [item["candidate"] for item in annotated_candidates]

        if not annotated_candidates:
            bundle["resolution_status"] = "unresolved"
            bundle["resolution_reason"] = "no_candidates_supplied"
        else:
            selected = next(
                (
                    item
                    for item in annotated_candidates
                    if item["comparability"] != "invalid"
                ),
                None,
            )
            if selected is None:
                bundle["resolution_status"] = "unresolved"
                bundle["resolution_reason"] = "no_compatible_candidates"
            else:
                bundle["selected_target"] = selected["candidate"]
                if selected["comparability"] == "exact":
                    bundle["resolution_status"] = "resolved"
                    bundle["resolution_reason"] = (
                        f"{selected['candidate']['source_type']}_match"
                    )
                else:
                    bundle["resolution_status"] = "fallback"
                    bundle["resolution_reason"] = (
                        f"{selected['comparability']}_reference_match"
                    )

        claim_view = determine_benchmark_claim_ceiling(bundle)
        bundle["claim_ceiling"] = claim_view["claim_ceiling"]
        return normalize_benchmark_evidence_bundle_payload(bundle)

    def _annotate_candidates(
        self,
        *,
        comparison_protocol: dict[str, Any],
        selection: dict[str, Any],
        candidates: list[Any],
    ) -> list[dict[str, Any]]:
        annotated: list[dict[str, Any]] = []
        source_priority = list(selection.get("source_priority", []))
        direction = str(comparison_protocol.get("direction", "") or "").strip()
        domain = str(selection.get("domain", "") or "").strip()

        for raw_candidate in candidates:
            try:
                candidate = normalize_benchmark_candidate_payload(raw_candidate)
            except Exception:
                continue

            resolved_candidate = dict(candidate)
            resolved_candidate["metric"] = normalize_benchmark_task_name(
                resolved_candidate.get("metric", "")
            )
            resolved_candidate["dataset"] = self.profile_registry.resolve_benchmark_name(
                domain,
                resolved_candidate.get("dataset", ""),
            )
            comparability_view = assess_benchmark_candidate_comparability(
                comparison_protocol,
                resolved_candidate,
            )
            resolved_candidate["comparability"] = comparability_view["comparability"]
            annotated.append(
                {
                    "candidate": resolved_candidate,
                    "comparability": comparability_view["comparability"],
                    "source_rank": self._source_rank(
                        resolved_candidate.get("source_type", ""),
                        source_priority,
                    ),
                    "confidence_rank": CONFIDENCE_SEVERITY.get(
                        str(resolved_candidate.get("confidence", "") or "").strip()
                        or "unknown",
                        CONFIDENCE_SEVERITY["unknown"],
                    ),
                    "score_rank": self._score_rank(
                        resolved_candidate.get("score"),
                        direction,
                    ),
                }
            )

        annotated.sort(
            key=lambda item: (
                item["source_rank"],
                COMPARABILITY_SEVERITY.get(item["comparability"], 99),
                item["confidence_rank"],
                item["score_rank"],
            )
        )
        return annotated

    @staticmethod
    def _source_rank(source_type: Any, source_priority: list[str]) -> int:
        normalized_source = str(source_type or "").strip()
        if normalized_source in source_priority:
            return source_priority.index(normalized_source)
        return len(source_priority)

    @staticmethod
    def _score_rank(score: Any, direction: str) -> float:
        try:
            value = float(score)
        except Exception:
            return float("inf")
        if direction == "higher_is_better":
            return -value
        return value


def build_benchmark_resolver(
    profile_registry: BenchmarkProfileRegistry | None = None,
) -> BenchmarkResolver:
    return BenchmarkResolver(profile_registry=profile_registry)


def resolve_benchmark_evidence(
    protocol: Any,
    candidates: list[Any] | None = None,
    *,
    profile_registry: BenchmarkProfileRegistry | None = None,
) -> dict[str, Any]:
    resolver = build_benchmark_resolver(profile_registry=profile_registry)
    return resolver.resolve(protocol=protocol, candidates=candidates)


__all__ = [
    "BenchmarkResolver",
    "build_benchmark_resolver",
    "resolve_benchmark_evidence",
]
