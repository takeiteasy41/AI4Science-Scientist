from __future__ import annotations

import re
from typing import Any, Callable

from agents.benchmark_resolver import resolve_benchmark_evidence
from core.benchmark_profiles import DEFAULT_BENCHMARK_PROFILE_REGISTRY
from core.benchmark_profiles import resolve_benchmark_profile_selection
from core.benchmark_protocol import (
    normalize_benchmark_candidate_payload,
    normalize_benchmark_protocol_payload,
)
from core.hypothesis_domain_packs import resolve_hypothesis_domain_pack


DEFAULT_BOOTSTRAP_BENCHMARK = "literature_reported_benchmark"

LOWER_IS_BETTER_METRICS = {
    "rmse",
    "rmsd",
    "rmsd_mean",
    "loss",
    "mse",
    "mae",
    "clash_score_mean",
    "clash_rate",
    "energy_error",
    "formation_energy",
    "activation_energy",
    "admet_prediction_error",
    "parameter_estimation_error",
    "pressure_difference_error",
    "location_error",
    "magnitude_error",
    "threshold_voltage",
    "power_consumption",
    "circuit_depth",
    "training_time",
}

DOMAIN_COMPARISON_MODES = {
    "protein_structure": "offline_structural_evaluation",
    "climate_modeling": "forecast_benchmark_evaluation",
    "neuroscience": "offline_neural_decoding_evaluation",
    "drug_design": "offline_molecular_benchmark_evaluation",
}

DOMAIN_INPUT_REGIMES = {
    "protein_structure": "sequence_only",
    "climate_modeling": "spatiotemporal_fields",
    "neuroscience": "neural_recordings",
    "drug_design": "molecular_graph_or_smiles",
}

DOMAIN_OUTPUT_TYPES = {
    "climate_modeling": "spatiotemporal_forecast",
    "neuroscience": "decoded_signal_labels",
    "drug_design": "generated_molecule_set",
}


def _normalize_search_text(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").lower()).strip()


def _humanize_identifier(value: Any) -> str:
    return str(value or "").strip().replace("_", " ")


def _collect_literature_context_text(
    literature_review: str,
    extraction_db: dict[str, Any] | None,
    hypothesis: str = "",
) -> str:
    parts = [str(literature_review or "").strip()]
    payload = extraction_db if isinstance(extraction_db, dict) else {}

    for key in ("summary", "topic"):
        text = str(payload.get(key, "") or "").strip()
        if text:
            parts.append(text)

    detailed_extractions = (
        payload.get("detailed_extractions", [])
        if isinstance(payload.get("detailed_extractions", []), list)
        else []
    )
    for item in detailed_extractions[:5]:
        if not isinstance(item, dict):
            continue
        snippet_parts = [
            item.get("title", ""),
            item.get("core_problem", ""),
            item.get("proposed_method", ""),
            item.get("key_innovation", ""),
            item.get("performance", ""),
            item.get("data_requirements", ""),
            item.get("abstract", ""),
        ]
        snippet = " ".join(str(part or "").strip() for part in snippet_parts if str(part or "").strip())
        if snippet:
            parts.append(snippet)

    hypothesis_text = str(hypothesis or "").strip()
    if hypothesis_text:
        parts.append(hypothesis_text)

    return "\n".join(part for part in parts if part).strip()


def _score_alias_match(alias: str, normalized_text: str, text_tokens: set[str]) -> int:
    alias_tokens = [token for token in str(alias or "").split("_") if token]
    if not alias_tokens:
        return -1

    phrase = " ".join(alias_tokens)
    if phrase and phrase in normalized_text:
        return 100 + len(alias_tokens)

    matched_tokens = sum(1 for token in alias_tokens if token in text_tokens)
    if matched_tokens == 0:
        return -1
    return matched_tokens * 10 + len(alias_tokens)


def _infer_task(
    *,
    domain: str,
    user_goal: str,
    literature_text: str,
    hypothesis_text: str = "",
) -> str:
    profile = DEFAULT_BENCHMARK_PROFILE_REGISTRY.get(domain)
    domain_pack = resolve_hypothesis_domain_pack(domain)
    normalized_hypothesis = _normalize_search_text(f"{user_goal}\n{hypothesis_text}")
    normalized_text = _normalize_search_text(f"{user_goal}\n{literature_text}")
    pack_task = domain_pack.infer_candidate_task(
        user_goal=user_goal,
        literature_text=literature_text,
        hypothesis_text=hypothesis_text,
    )
    if pack_task:
        return profile.resolve_task_alias(pack_task)

    for candidate_text in (normalized_hypothesis, normalized_text):
        if not candidate_text:
            continue
        text_tokens = set(candidate_text.split())
        best_alias = ""
        best_score = -1
        for alias in profile.task_aliases:
            score = _score_alias_match(alias, candidate_text, text_tokens)
            if score > best_score:
                best_alias = alias
                best_score = score
        if best_alias:
            return best_alias

    return profile.resolve_task_alias("")


def _metric_search_terms(metric: str) -> list[str]:
    normalized_metric = str(metric or "").strip()
    if not normalized_metric:
        return []

    terms = {
        normalized_metric,
        _humanize_identifier(normalized_metric),
        normalized_metric.replace("_", "-"),
    }
    if normalized_metric == "tm_score":
        terms.update({"tm score", "tm-score"})
    elif normalized_metric == "rmse":
        terms.update({"root mean squared error"})
    elif normalized_metric == "roc_auc":
        terms.update({"roc auc", "roc-auc"})
    elif normalized_metric == "rmsd_mean":
        terms.update({"rmsd", "reconstruction rmsd"})

    return [_normalize_search_text(term) for term in terms if _normalize_search_text(term)]


def _infer_metric(
    *,
    domain: str,
    literature_text: str,
    task: str = "",
) -> str:
    profile = DEFAULT_BENCHMARK_PROFILE_REGISTRY.get(domain)
    domain_pack = resolve_hypothesis_domain_pack(domain)
    normalized_text = _normalize_search_text(literature_text)

    best_metric = ""
    best_match: tuple[int, int, int] | None = None
    for metric_index, metric in enumerate(profile.default_metrics):
        for term in _metric_search_terms(metric):
            if not term:
                continue
            position = normalized_text.find(term)
            if position < 0:
                continue
            match_view = (position, -len(term.split()), metric_index)
            if best_match is None or match_view < best_match:
                best_metric = metric
                best_match = match_view

    return domain_pack.select_candidate_metric(
        task=task,
        best_metric=best_metric,
        profile=profile,
    )


def _infer_benchmark(
    *,
    domain: str,
    literature_text: str,
    task: str = "",
) -> str:
    profile = DEFAULT_BENCHMARK_PROFILE_REGISTRY.get(domain)
    domain_pack = resolve_hypothesis_domain_pack(domain)
    normalized_text = _normalize_search_text(literature_text)

    best_benchmark = ""
    best_score = -1
    for canonical_name in profile.common_benchmarks:
        candidate_terms = [canonical_name, _humanize_identifier(canonical_name)]
        candidate_terms.extend(profile.benchmark_aliases.get(canonical_name, []))
        for term in candidate_terms:
            normalized_term = _normalize_search_text(term)
            if not normalized_term or normalized_term not in normalized_text:
                continue
            score = len(normalized_term.split())
            if score > best_score:
                best_benchmark = canonical_name
                best_score = score

    return domain_pack.select_candidate_benchmark(
        task=task,
        best_benchmark=best_benchmark,
        profile=profile,
    )


def _infer_direction(metric: str) -> str:
    normalized_metric = str(metric or "").strip().lower()
    if normalized_metric in LOWER_IS_BETTER_METRICS:
        return "lower_is_better"
    if any(
        token in normalized_metric
        for token in ("loss", "error", "rmse", "rmsd", "mae", "mse", "deviation")
    ):
        return "lower_is_better"
    return "higher_is_better"


def _infer_output_type(domain: str, task: str) -> str:
    domain_pack = resolve_hypothesis_domain_pack(domain)
    normalized_task = str(task or "").strip().lower()
    if domain in DOMAIN_OUTPUT_TYPES:
        default_output_type = DOMAIN_OUTPUT_TYPES[domain]
    elif domain == "protein_structure":
        default_output_type = "single_structure"
    else:
        default_output_type = "task_specific_output"
    return domain_pack.infer_output_type(
        task=normalized_task,
        default_output_type=default_output_type,
    )


def _should_lock_hypothesis_primary_protocol(
    *,
    domain: str,
    task: str,
    hypothesis_text: str,
) -> bool:
    domain_pack = resolve_hypothesis_domain_pack(domain)
    return domain_pack.should_lock_hypothesis_primary_protocol(
        task=task,
        hypothesis_text=hypothesis_text,
    )


def _build_task_shortlist(
    *,
    domain: str,
    inferred_task: str,
) -> list[str]:
    profile = DEFAULT_BENCHMARK_PROFILE_REGISTRY.get(domain)
    domain_pack = resolve_hypothesis_domain_pack(domain)
    return domain_pack.build_task_shortlist(
        inferred_task=inferred_task,
        profile=profile,
    )


def _build_protocol_from_selection(
    *,
    domain: str,
    task: str,
    metric: str,
    benchmark: str,
) -> dict[str, Any]:
    selection = resolve_benchmark_profile_selection(
        domain,
        task=task,
        metric=metric,
        benchmark=benchmark,
    )
    selected_domain = str(selection.get("domain", domain) or domain)
    selected_task = str(selection.get("resolved_task", task) or task)
    selected_metric = str(selection.get("selected_metric", "") or "").strip() or "accuracy"
    selected_benchmark = (
        str(selection.get("resolved_benchmark", "") or "").strip()
        or DEFAULT_BOOTSTRAP_BENCHMARK
    )
    return normalize_benchmark_protocol_payload(
        {
            "domain": selected_domain,
            "task": selected_task,
            "input_regime": DOMAIN_INPUT_REGIMES.get(
                selected_domain,
                "task_specific_inputs",
            ),
            "output_type": _infer_output_type(selected_domain, selected_task),
            "dataset_or_benchmark": selected_benchmark,
            "split_or_cutoff": "",
            "metric": selected_metric,
            "direction": _infer_direction(selected_metric),
            "comparison_mode": DOMAIN_COMPARISON_MODES.get(
                selected_domain,
                "literature_conditioned_evaluation",
            ),
            "provenance_policy": list(selection.get("source_priority", []))
            or ["primary_paper"],
        }
    )


def _is_supported_structured_leaderboard_url(value: Any) -> bool:
    normalized = str(value or "").strip().lower()
    return normalized.startswith("https://paperswithcode.com/") or normalized.startswith(
        "http://paperswithcode.com/"
    ) or normalized.startswith("https://www.wizwand.com/") or normalized.startswith(
        "http://www.wizwand.com/"
    )


def _normalize_structured_leaderboard_candidates(candidates: Any) -> list[dict[str, Any]]:
    normalized_candidates: list[dict[str, Any]] = []
    for candidate in candidates if isinstance(candidates, list) else []:
        if not isinstance(candidate, dict):
            continue
        raw_candidate = dict(candidate)
        if not _is_supported_structured_leaderboard_url(
            raw_candidate.get("source_url", "")
        ):
            continue
        raw_candidate["source_type"] = "structured_leaderboard"
        raw_candidate["comparability"] = str(
            raw_candidate.get("comparability", "exact") or "exact"
        ).strip()
        raw_candidate["confidence"] = str(
            raw_candidate.get("confidence", "medium") or "medium"
        ).strip()
        try:
            normalized_candidates.append(
                normalize_benchmark_candidate_payload(raw_candidate)
            )
        except Exception:
            continue
    return normalized_candidates


def build_literature_benchmark_protocol(
    *,
    user_goal: str,
    domain: str,
    literature_review: str,
    extraction_db: dict[str, Any] | None = None,
    hypothesis: str = "",
) -> dict[str, Any]:
    protocol_candidates = build_literature_benchmark_protocol_candidates(
        user_goal=user_goal,
        domain=domain,
        literature_review=literature_review,
        extraction_db=extraction_db,
        hypothesis=hypothesis,
    )
    if protocol_candidates:
        return protocol_candidates[0]

    normalized_domain = str(domain or "").strip() or "unknown"
    return _build_protocol_from_selection(
        domain=normalized_domain,
        task="",
        metric="",
        benchmark="",
    )


def build_literature_benchmark_protocol_candidates(
    *,
    user_goal: str,
    domain: str,
    literature_review: str,
    extraction_db: dict[str, Any] | None = None,
    hypothesis: str = "",
) -> list[dict[str, Any]]:
    normalized_domain = str(domain or "").strip() or "unknown"
    domain_pack = resolve_hypothesis_domain_pack(normalized_domain)
    hypothesis_text = str(hypothesis or "").strip()
    literature_text = _collect_literature_context_text(
        literature_review=literature_review,
        extraction_db=extraction_db,
        hypothesis=hypothesis_text,
    )
    requested_task = _infer_task(
        domain=normalized_domain,
        user_goal=user_goal,
        literature_text=literature_text,
        hypothesis_text=hypothesis_text,
    )
    hypothesis_metric = _infer_metric(
        domain=normalized_domain,
        literature_text=hypothesis_text,
        task=requested_task,
    )
    requested_metric = hypothesis_metric or _infer_metric(
        domain=normalized_domain,
        literature_text=literature_text,
        task=requested_task,
    )
    hypothesis_benchmark = _infer_benchmark(
        domain=normalized_domain,
        literature_text=hypothesis_text,
        task=requested_task,
    )
    requested_benchmark = hypothesis_benchmark or _infer_benchmark(
        domain=normalized_domain,
        literature_text=literature_text,
        task=requested_task,
    )
    prefer_task_defaults = _should_lock_hypothesis_primary_protocol(
        domain=normalized_domain,
        task=requested_task,
        hypothesis_text=hypothesis_text,
    )
    if prefer_task_defaults:
        requested_metric = (
            domain_pack.default_metric_for_task(requested_task) or requested_metric
        )
        requested_benchmark = (
            domain_pack.default_benchmark_for_task(requested_task)
            or requested_benchmark
        )
    task_shortlist = _build_task_shortlist(
        domain=normalized_domain,
        inferred_task=requested_task,
    )

    protocol_candidates: list[dict[str, Any]] = []
    for task_name in task_shortlist:
        default_metric = domain_pack.default_metric_for_task(task_name)
        default_benchmark = domain_pack.default_benchmark_for_task(task_name)

        if task_name == requested_task:
            metric = requested_metric or default_metric
            benchmark = requested_benchmark or default_benchmark
        else:
            metric = default_metric
            benchmark = default_benchmark
        protocol_candidates.append(
            _build_protocol_from_selection(
                domain=normalized_domain,
                task=task_name,
                metric=metric,
                benchmark=benchmark,
            )
        )
    return protocol_candidates


def build_literature_benchmark_context(
    *,
    user_goal: str,
    domain: str,
    literature_review: str,
    extraction_db: dict[str, Any] | None = None,
    hypothesis: str = "",
    structured_leaderboard_candidate_provider: Callable[
        [dict[str, Any]], list[Any]
    ]
    | None = None,
) -> dict[str, Any]:
    protocol_candidates = build_literature_benchmark_protocol_candidates(
        user_goal=user_goal,
        domain=domain,
        literature_review=literature_review,
        extraction_db=extraction_db,
        hypothesis=hypothesis,
    )
    if not protocol_candidates:
        protocol_candidates = [
            _build_protocol_from_selection(
                domain=str(domain or "").strip() or "unknown",
                task="",
                metric="",
                benchmark="",
            )
        ]

    chosen_protocol = protocol_candidates[0]
    lock_primary_protocol = _should_lock_hypothesis_primary_protocol(
        domain=domain,
        task=chosen_protocol.get("task", ""),
        hypothesis_text=hypothesis,
    )
    bundle = resolve_benchmark_evidence(chosen_protocol, candidates=[])
    for protocol_index, protocol in enumerate(protocol_candidates):
        if (
            lock_primary_protocol
            and protocol_index > 0
            and str(protocol.get("task", "") or "").strip()
            != str(chosen_protocol.get("task", "") or "").strip()
        ):
            continue
        raw_candidates: list[Any] = []
        if callable(structured_leaderboard_candidate_provider):
            try:
                raw_candidates = structured_leaderboard_candidate_provider(protocol)
            except Exception:
                raw_candidates = []
        candidate_bundle = resolve_benchmark_evidence(
            protocol,
            candidates=_normalize_structured_leaderboard_candidates(raw_candidates),
        )
        if str(candidate_bundle.get("resolution_status", "") or "").strip() != "unresolved":
            chosen_protocol = protocol
            bundle = candidate_bundle
            break
        if protocol is protocol_candidates[0]:
            chosen_protocol = protocol
            bundle = candidate_bundle
    return {
        "benchmark_protocol": chosen_protocol,
        "benchmark_evidence_bundle": bundle,
    }


__all__ = [
    "DEFAULT_BOOTSTRAP_BENCHMARK",
    "build_literature_benchmark_context",
    "build_literature_benchmark_protocol_candidates",
    "build_literature_benchmark_protocol",
]
