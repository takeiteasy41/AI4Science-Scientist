from __future__ import annotations

from typing import Any

from core.artifact_validator import artifact_probe_has_structured_activity
from core.domain_relevance import assess_dataset_domain_relevance
from core.experiment_control_contracts import (
    build_stage_state,
    get_stage_complete_action,
    get_stage_continue_action,
    normalize_supervision_decision,
    normalize_stage_state,
)
from core.experiment_schema import StagePolicy
from core.experiment_artifact_contracts import get_required_artifact_keys
from core.experiment_stage_contracts import resolve_stage_name
from core.settings import ExperimentConfig
from core.stage_progression_policy import get_default_candidate_next_stage

_STAGE_SEQUENCE = [
    "stage1_basic_validation",
    "stage2_real_dataset_validation",
    "stage3_systematic_tuning",
    "stage4_research_exploration",
    "stage5_component_ablation",
]
_REVIEW_REQUIRED_STAGES = set(_STAGE_SEQUENCE)
_VALIDATOR_REQUIRED_STAGES = {
    "stage2_real_dataset_validation",
    "stage3_systematic_tuning",
    "stage4_research_exploration",
    "stage5_component_ablation",
}
_VALID_REVIEW_GATE_STATUSES = {
    "pending",
    "blocked",
    "exhausted",
    "passed",
    "skipped",
}
_CANONICAL_EXIT_PHASE_SEQUENCE = (
    "implementation_review",
    "stage_transition",
)
_PROXY_BACKBONE_MARKERS = (
    "proxy backbone",
    "proxy_backbone",
    "proxy-only",
    "proxy only",
    "proxy path",
    "lightweight proxy",
    "toy ",
    "placeholder",
)
_ARTIFACT_ONLY_MARKERS = (
    "artifact-only",
    "artifact only",
    "narrative-only",
    "narrative only",
    "report-only",
    "report only",
)
_ENGINEERING_PREFLIGHT_MARKERS = (
    "preflight",
    "smoke run",
    "smoke-run",
    "bootstrap",
)
_NEGATED_METHOD_WARNING_CONTEXTS = (
    "without falling back to a proxy-only placeholder path",
    "without falling back to a proxy-only path",
    "without falling back to a proxy path",
    "rather than a proxy-only placeholder path",
    "rather than a proxy-only path",
    "rather than a proxy path",
    "not a proxy-only placeholder path",
    "not a proxy-only path",
    "not bypassed by a simpler convenience script, placeholder path, or artifact-only narrative",
    "must not rely on proxy-only or synthetic evidence",
    "no critical component was left as a placeholder or proxy-only path",
)


def _normalize_missing_required_phase_records(
    value: Any,
    *,
    limit: int | None = None,
) -> list[str]:
    allowed = set(_CANONICAL_EXIT_PHASE_SEQUENCE)
    normalized = [
        str(item).strip()
        for item in (value if isinstance(value, list) else [])
        if str(item).strip() in allowed
    ]
    if limit is not None:
        return normalized[:limit]
    return normalized


def _normalize_stage_policy(
    stage_policy: dict[str, Any] | StagePolicy | None,
) -> dict[str, Any]:
    if isinstance(stage_policy, StagePolicy):
        return stage_policy.model_dump(mode="python")
    if isinstance(stage_policy, dict):
        try:
            return StagePolicy.model_validate(stage_policy).model_dump(mode="python")
        except Exception:
            return {}
    return {}


def _next_stage_name(
    stage_name: str,
    *,
    stage_policy: dict[str, Any] | StagePolicy | None = None,
) -> str:
    normalized_stage = resolve_stage_name(stage_name, "stage1_basic_validation")
    normalized_policy = _normalize_stage_policy(stage_policy)
    transition_map = (
        normalized_policy.get("stage_transition_map", {})
        if isinstance(normalized_policy.get("stage_transition_map", {}), dict)
        else {}
    )
    candidate = str(transition_map.get(normalized_stage, "") or "").strip()
    if candidate:
        return resolve_stage_name(candidate, normalized_stage)
    return get_default_candidate_next_stage(normalized_stage, "stage1_basic_validation")


def resolve_review_findings_verdict(
    implementation_review: dict[str, Any] | None,
) -> str:
    review = implementation_review if isinstance(implementation_review, dict) else {}
    return str(
        review.get("findings_verdict", review.get("verdict", "")) or ""
    ).strip().lower()


def resolve_review_gate_status(
    implementation_review: dict[str, Any] | None,
) -> str:
    review = implementation_review if isinstance(implementation_review, dict) else {}
    explicit_status = str(review.get("gate_status", "") or "").strip().lower()
    findings_verdict = resolve_review_findings_verdict(review)
    round_limit_reached = bool(
        review.get(
            "round_limit_reached",
            review.get("review_limit_reached", False),
        )
    )

    if findings_verdict == "revise":
        return "exhausted" if round_limit_reached else "blocked"
    if findings_verdict in {"pass", "passed"}:
        return "passed"
    if findings_verdict == "skipped":
        return "skipped"
    if explicit_status in _VALID_REVIEW_GATE_STATUSES:
        return explicit_status
    return "pending"


def _prune_future_completed_stages(
    completed_stages: list[str],
    *,
    current_stage: str,
) -> list[str]:
    normalized_current_stage = resolve_stage_name(current_stage, "stage1_basic_validation")
    if normalized_current_stage == "completed":
        return [
            stage_name
            for stage_name in completed_stages
            if resolve_stage_name(stage_name, "") in _STAGE_SEQUENCE
        ]
    if normalized_current_stage not in _STAGE_SEQUENCE:
        return completed_stages

    current_index = _STAGE_SEQUENCE.index(normalized_current_stage)
    allowed_stages = set(_STAGE_SEQUENCE[: current_index + 1])
    return [
        stage_name
        for stage_name in completed_stages
        if resolve_stage_name(stage_name, "") in allowed_stages
    ]


def _stage_comes_before(stage_name: str, current_stage: str) -> bool:
    normalized_stage = resolve_stage_name(stage_name, "")
    normalized_current_stage = resolve_stage_name(current_stage, "")
    if normalized_stage not in _STAGE_SEQUENCE:
        return False
    if normalized_current_stage == "completed":
        return True
    if normalized_current_stage not in _STAGE_SEQUENCE:
        return False
    return _STAGE_SEQUENCE.index(normalized_stage) < _STAGE_SEQUENCE.index(
        normalized_current_stage
    )


def _message_contains_metric(text: str) -> bool:
    if not isinstance(text, str) or not text.strip():
        return False
    lowered = text.lower()
    markers = (
        "accuracy=",
        "accuracy:",
        "macro-f1",
        "macro_f1",
        "f1=",
        "f1:",
        "rmse=",
        "loss=",
        "tm-score",
        "tm_score",
    )
    return any(marker in lowered for marker in markers)


def _message_has_runnable_signal(text: str) -> bool:
    if not isinstance(text, str) or not text.strip():
        return False

    lowered = text.lower()
    positive_markers = (
        "training completed",
        "evaluation completed",
        "run completed",
        "finished running",
        "executed successfully",
        "epoch ",
        "step ",
        "validation",
        "saved metrics",
        "wrote metrics.json",
        "wrote report.md",
        "dataset_manifest",
        "run_manifest",
    )
    negative_markers = (
        "planning",
        "i will",
        "i'll",
        "need to",
        "going to",
        "will now",
        "next i",
        "installing packages",
        "setting up environment",
    )
    has_positive_signal = any(marker in lowered for marker in positive_markers)
    blocked_by_planning_only = (
        any(marker in lowered for marker in negative_markers)
        and not _message_contains_metric(text)
    )
    return has_positive_signal and not blocked_by_planning_only


def _has_stage3_baseline_comparison_shape_gap(
    run_manifest_probe: dict[str, Any],
    *,
    run_manifest_stage_evidence_missing: list[str],
    run_manifest_validation_errors: list[str],
) -> bool:
    if "baseline_comparison" in run_manifest_stage_evidence_missing:
        return True
    return any(
        str(item).startswith("stage3_systematic_tuning_baseline_comparison_")
        for item in run_manifest_validation_errors
    )


def _has_stage3_validation_capture_gap(
    run_manifest_probe: dict[str, Any],
    *,
    run_manifest_validation_errors: list[str],
) -> bool:
    validation_missing_fields = _normalize_text_list(
        run_manifest_probe.get("validation_missing_fields", []),
        limit=8,
    )
    if validation_missing_fields:
        return True

    validation_ready = run_manifest_probe.get("validation_ready", None)
    if isinstance(validation_ready, bool) and not validation_ready:
        return True

    validation_payload = (
        run_manifest_probe.get("validation", {})
        if isinstance(run_manifest_probe.get("validation", {}), dict)
        else {}
    )
    validation_errors = _normalize_text_list(
        validation_payload.get("errors", []),
        limit=8,
    )
    if validation_errors:
        return True

    return any(
        str(item).startswith("stage3_systematic_tuning_validation_")
        for item in run_manifest_validation_errors
    )


def _has_later_stage_validation_capture_gap(
    run_manifest_probe: dict[str, Any],
    *,
    run_manifest_validation_errors: list[str],
    stage_name: str,
) -> bool:
    normalized_stage = resolve_stage_name(stage_name, "")
    if normalized_stage not in {
        "stage4_research_exploration",
        "stage5_component_ablation",
    }:
        return False

    validation_missing_fields = _normalize_text_list(
        run_manifest_probe.get("validation_missing_fields", []),
        limit=8,
    )
    if validation_missing_fields:
        return True

    validation_ready = run_manifest_probe.get("validation_ready", None)
    if isinstance(validation_ready, bool) and not validation_ready:
        return True

    validation_payload = (
        run_manifest_probe.get("validation", {})
        if isinstance(run_manifest_probe.get("validation", {}), dict)
        else {}
    )
    validation_errors = _normalize_text_list(
        validation_payload.get("errors", []),
        limit=8,
    )
    if validation_errors:
        return True

    validation_error_prefix = f"{normalized_stage}_validation_"
    return any(
        str(item).startswith(validation_error_prefix)
        for item in run_manifest_validation_errors
    )


def _normalize_dataset_source_key(source: Any) -> str:
    normalized = str(source or "").strip().lower()
    if normalized.startswith("local:"):
        normalized = normalized.split(":", 1)[1].strip()
    aliases = {
        "hf": "huggingface",
        "huggingface_hub": "huggingface",
    }
    if "ai4s_datasets" in normalized:
        return "ai4s_datasets"
    return aliases.get(normalized, normalized)


def _coerce_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except Exception:
        return default


def _normalize_text_list(value: Any, *, limit: int | None = None) -> list[str]:
    if not isinstance(value, list):
        return []
    normalized = [str(item).strip() for item in value if str(item).strip()]
    if limit is not None:
        return normalized[:limit]
    return normalized


def _normalize_text(value: Any) -> str:
    return str(value or "").strip()


def _ordered_marker_matches(text_blob: str, markers: tuple[str, ...]) -> list[str]:
    matches: list[str] = []
    for marker in markers:
        normalized_marker = str(marker or "").strip().lower()
        if not normalized_marker or normalized_marker in matches:
            continue
        search_start = 0
        while True:
            match_index = text_blob.find(normalized_marker, search_start)
            if match_index < 0:
                break
            context_start = max(0, match_index - 160)
            context_end = min(
                len(text_blob),
                match_index + len(normalized_marker) + 160,
            )
            local_context = text_blob[context_start:context_end]
            if not any(
                safe_phrase in local_context
                for safe_phrase in _NEGATED_METHOD_WARNING_CONTEXTS
            ):
                matches.append(normalized_marker)
                break
            search_start = match_index + len(normalized_marker)
    return matches


def _build_forbidden_marker_watchlists(
    validation_design_review: dict[str, Any],
) -> dict[str, tuple[str, ...]]:
    method_contract = (
        validation_design_review.get("method_contract", {})
        if isinstance(validation_design_review.get("method_contract", {}), dict)
        else {}
    )
    engineering_preflight_policy = (
        validation_design_review.get("engineering_preflight_policy", {})
        if isinstance(validation_design_review.get("engineering_preflight_policy", {}), dict)
        else {}
    )
    forbidden_substitutions = _normalize_text_list(
        method_contract.get("forbidden_substitutions", []),
        limit=16,
    )
    forbidden_shortcuts = _normalize_text_list(
        method_contract.get("forbidden_shortcuts", []),
        limit=16,
    )

    substitution_markers: list[str] = []
    shortcut_markers: list[str] = []
    preflight_markers: list[str] = []

    for item in forbidden_substitutions:
        lowered = item.lower()
        substitution_markers.append(lowered)
        if "proxy" in lowered:
            substitution_markers.extend(_PROXY_BACKBONE_MARKERS)
        if "artifact-only" in lowered or "narrative" in lowered:
            substitution_markers.extend(_ARTIFACT_ONLY_MARKERS)

    for item in forbidden_shortcuts:
        lowered = item.lower()
        shortcut_markers.append(lowered)
        if "preflight" in lowered or "smoke" in lowered or "bootstrap" in lowered:
            preflight_markers.extend(_ENGINEERING_PREFLIGHT_MARKERS)
        if "artifact-only" in lowered or "report" in lowered or "narrative" in lowered:
            shortcut_markers.extend(_ARTIFACT_ONLY_MARKERS)
        if "proxy" in lowered:
            shortcut_markers.extend(_PROXY_BACKBONE_MARKERS)

    if bool(engineering_preflight_policy.get("non_admissible_for_scientific_transition", False)):
        preflight_markers.extend(_ENGINEERING_PREFLIGHT_MARKERS)

    def _dedupe(values: list[str]) -> tuple[str, ...]:
        ordered: list[str] = []
        for item in values:
            normalized = str(item or "").strip().lower()
            if normalized and normalized not in ordered:
                ordered.append(normalized)
        return tuple(ordered)

    return {
        "substitution_markers": _dedupe(substitution_markers),
        "shortcut_markers": _dedupe(shortcut_markers),
        "preflight_markers": _dedupe(preflight_markers),
    }


def _assess_host_method_faithfulness(
    *,
    validation_design_review: dict[str, Any] | None,
    runtime_fingerprint: dict[str, Any] | None,
    run_manifest_probe: dict[str, Any],
    latest_message: str,
) -> dict[str, Any]:
    design_review = (
        validation_design_review if isinstance(validation_design_review, dict) else {}
    )
    fingerprint = runtime_fingerprint if isinstance(runtime_fingerprint, dict) else {}
    method_contract = (
        design_review.get("method_contract", {})
        if isinstance(design_review.get("method_contract", {}), dict)
        else {}
    )
    host_observed = (
        fingerprint.get("host_observed", {})
        if isinstance(fingerprint.get("host_observed", {}), dict)
        else {}
    )
    run_manifest_code_entrypoints = _normalize_text_list(
        run_manifest_probe.get("code_entrypoints", []),
        limit=8,
    )
    required_runtime_fields = _normalize_text_list(
        method_contract.get("runtime_evidence_required", []),
        limit=16,
    ) or _normalize_text_list(
        fingerprint.get("critical_runtime_fields", []),
        limit=16,
    )
    missing_critical_fields = _normalize_text_list(
        fingerprint.get("missing_critical_fields", []),
        limit=16,
    )
    required_runtime_field_set = set(required_runtime_fields)
    missing_required_runtime_fields = [
        field_name
        for field_name in missing_critical_fields
        if field_name in required_runtime_field_set
    ]
    runtime_verification_status = _normalize_text(
        fingerprint.get("verification_status", "unverified")
    ).lower() or "unverified"
    verification_allows_scientific_gate = bool(
        runtime_verification_status == "verified"
        or (
            runtime_verification_status == "partially_verified"
            and not missing_required_runtime_fields
        )
    )

    text_candidates = [
        _normalize_text(host_observed.get("entrypoint", "")),
        _normalize_text(host_observed.get("command_line", "")),
        _normalize_text(run_manifest_probe.get("final_status", "")),
        _normalize_text(latest_message),
        *run_manifest_code_entrypoints,
    ]
    lower_text_blob = "\n".join(
        text.lower()
        for text in text_candidates
        if text
    )
    watchlists = _build_forbidden_marker_watchlists(design_review)
    forbidden_substitution_matches = _ordered_marker_matches(
        lower_text_blob,
        watchlists["substitution_markers"],
    )
    forbidden_shortcut_matches = _ordered_marker_matches(
        lower_text_blob,
        watchlists["shortcut_markers"],
    )
    engineering_preflight_matches = _ordered_marker_matches(
        lower_text_blob,
        watchlists["preflight_markers"],
    )
    available = bool(design_review or fingerprint)
    failed = bool(
        available
        and (
            not verification_allows_scientific_gate
            or forbidden_substitution_matches
            or forbidden_shortcut_matches
            or engineering_preflight_matches
        )
    )
    return {
        "available": available,
        "runtime_verification_status": runtime_verification_status,
        "required_runtime_fields": required_runtime_fields,
        "missing_required_runtime_fields": missing_required_runtime_fields,
        "verification_allows_scientific_gate": verification_allows_scientific_gate,
        "forbidden_substitution_detected": bool(forbidden_substitution_matches),
        "forbidden_substitution_matches": forbidden_substitution_matches,
        "forbidden_shortcut_detected": bool(forbidden_shortcut_matches),
        "forbidden_shortcut_matches": forbidden_shortcut_matches,
        "engineering_preflight_only_detected": bool(engineering_preflight_matches),
        "engineering_preflight_matches": engineering_preflight_matches,
        "satisfied": not failed,
        "failed": failed,
    }


def _parse_bool_text(value: Any, *, default: bool = False) -> bool:
    normalized = str(value or "").strip().lower()
    if normalized in {"true", "1", "yes", "ready", "passed"}:
        return True
    if normalized in {"false", "0", "no", "blocked", "pending", "failed"}:
        return False
    return bool(default)


def _extract_stage_status_entry(
    stage_state: dict[str, Any],
    stage_name: str,
) -> dict[str, Any]:
    stage_status = (
        stage_state.get("stage_status", {})
        if isinstance(stage_state.get("stage_status", {}), dict)
        else {}
    )
    return (
        stage_status.get(stage_name, {})
        if isinstance(stage_status.get(stage_name, {}), dict)
        else {}
    )


def _parse_stage_evidence_map(
    stage_state: dict[str, Any],
    stage_name: str,
) -> dict[str, str]:
    entry = _extract_stage_status_entry(stage_state, stage_name)
    evidence = _normalize_text_list(entry.get("evidence", []), limit=64)
    parsed: dict[str, str] = {}
    for item in evidence:
        if "=" not in item:
            continue
        key, value = item.split("=", 1)
        key = str(key).strip()
        value = str(value).strip()
        if key:
            parsed[key] = value
    return parsed


def _extract_prefixed_stage_evidence(
    stage_state: dict[str, Any],
    stage_name: str,
    *,
    prefixes: tuple[str, ...],
) -> list[str]:
    entry = _extract_stage_status_entry(stage_state, stage_name)
    return [
        item
        for item in _normalize_text_list(entry.get("evidence", []), limit=64)
        if any(str(item).startswith(prefix) for prefix in prefixes)
    ]


def _resolve_review_gate(
    *,
    stage_name: str,
    previous_stage_state: dict[str, Any],
    implementation_review: dict[str, Any] | None,
) -> dict[str, Any]:
    if stage_name not in _REVIEW_REQUIRED_STAGES:
        return {"status": "not_applicable", "ready": True}

    review_payload = implementation_review if isinstance(implementation_review, dict) else {}
    if not review_payload:
        parsed_evidence = _parse_stage_evidence_map(previous_stage_state, stage_name)
        review_payload = {
            "findings_verdict": parsed_evidence.get(
                "implementation_fit_review_findings_verdict",
                parsed_evidence.get("implementation_fit_review_verdict", ""),
            ),
            "gate_status": parsed_evidence.get(
                "implementation_fit_review_gate_status",
                "",
            ),
            "verdict": parsed_evidence.get("implementation_fit_review_verdict", ""),
            "round_limit_reached": _parse_bool_text(
                parsed_evidence.get("implementation_fit_review_round_limit_reached", ""),
                default=False,
            ),
        }

    gate_status = resolve_review_gate_status(review_payload)
    if gate_status == "blocked":
        return {"status": "blocked", "ready": False}
    if gate_status == "exhausted":
        return {"status": "exhausted", "ready": True}
    if gate_status == "passed":
        return {"status": "passed", "ready": True}
    if gate_status == "skipped":
        return {"status": "skipped", "ready": True}
    if gate_status == "pending":
        return {"status": "pending", "ready": False}
    return {"status": "pending", "ready": False}


def _resolve_phase_sequence_gate(
    *,
    stage_name: str,
    previous_stage_state: dict[str, Any],
    stage_phase_sequence: dict[str, Any] | None,
) -> dict[str, Any]:
    if stage_name not in _REVIEW_REQUIRED_STAGES:
        return {"status": "not_applicable", "ready": True, "missing": []}

    sequence_payload = stage_phase_sequence if isinstance(stage_phase_sequence, dict) else {}
    if not sequence_payload:
        parsed_evidence = _parse_stage_evidence_map(previous_stage_state, stage_name)
        sequence_payload = {
            "sequence_ready": _parse_bool_text(
                parsed_evidence.get("phase_sequence_ready", ""),
                default=False,
            ),
            "missing_required_phase_records": _normalize_missing_required_phase_records(
                parsed_evidence.get("missing_required_phase_records", "").split(",")
                if parsed_evidence.get("missing_required_phase_records")
                else []
            ),
        }

    ready = bool(sequence_payload.get("sequence_ready", False))
    missing_records = _normalize_missing_required_phase_records(
        sequence_payload.get("missing_required_phase_records", []),
        limit=4,
    )
    if ready:
        return {"status": "passed", "ready": True, "missing": []}
    return {
        "status": "blocked" if missing_records else "pending",
        "ready": False,
        "missing": missing_records,
    }


def _compose_exit_gate(
    *,
    technical_ready: bool,
    review_gate_ready: bool,
    artifact_validation_ready: bool,
    phase_sequence_ready: bool,
    validator_ready: bool,
) -> dict[str, bool]:
    composed_ready = bool(
        technical_ready
        and review_gate_ready
        and artifact_validation_ready
        and phase_sequence_ready
        and validator_ready
    )
    return {
        "technical_ready": bool(technical_ready),
        "review_gate_ready": bool(review_gate_ready),
        "artifact_validation_ready": bool(artifact_validation_ready),
        "phase_sequence_ready": bool(phase_sequence_ready),
        "validator_ready": bool(validator_ready),
        "composed_exit_gate_ready": composed_ready,
    }


def _candidate_matches_data_source(
    candidate: dict[str, Any],
    data_source: dict[str, Any],
) -> bool:
    observed_source = _normalize_dataset_source_key(data_source.get("source", ""))
    candidate_source = _normalize_dataset_source_key(candidate.get("source", ""))
    observed_id = str(data_source.get("dataset_id", "") or "").strip().lower()
    observed_name = str(data_source.get("dataset_name", "") or "").strip().lower()
    observed_url = str(data_source.get("url", "") or "").strip().lower()
    candidate_id = str(candidate.get("dataset_id", "") or "").strip().lower()
    candidate_name = str(candidate.get("dataset_name", "") or "").strip().lower()
    candidate_url = str(candidate.get("url", "") or "").strip().lower()
    if observed_id and candidate_id and observed_id != candidate_id:
        return False
    if observed_name and candidate_name and observed_name != candidate_name:
        return False
    if observed_url and candidate_url and observed_url != candidate_url:
        return False
    if observed_id and candidate_id and observed_id == candidate_id:
        return True
    if observed_url and candidate_url and observed_url == candidate_url:
        return True
    if observed_name and candidate_name and observed_name == candidate_name:
        return True
    if observed_source and candidate_source and observed_source != candidate_source:
        return False
    if observed_source == "ai4s_datasets" and candidate_source == "ai4s_datasets":
        normalized_observed_name = observed_name.replace("local:", "").replace(
            "ai4s_local_", ""
        )
        normalized_candidate_name = candidate_name.replace("local:", "")
        normalized_observed_id = observed_id.replace("local:", "")
        normalized_candidate_id = candidate_id.replace("local:", "")
        if (
            normalized_observed_name
            and normalized_candidate_name
            and (
                normalized_observed_name == normalized_candidate_name
                or normalized_candidate_name in normalized_observed_name
                or normalized_observed_name in normalized_candidate_name
            )
        ):
            return True
        if (
            normalized_observed_id
            and normalized_candidate_id
            and (
                normalized_observed_id == normalized_candidate_id
                or normalized_candidate_id in normalized_observed_id
                or normalized_observed_id in normalized_candidate_id
            )
        ):
            return True
        if observed_url and "/ai4s_datasets" in observed_url:
            return True
    return False


def _build_dataset_domain_relevance_source(
    dataset_probe: dict[str, Any],
) -> dict[str, Any]:
    dataset_probe = dataset_probe if isinstance(dataset_probe, dict) else {}
    nested_data_source = (
        dataset_probe.get("data_source", {})
        if isinstance(dataset_probe.get("data_source", {}), dict)
        else {}
    )
    merged = dict(nested_data_source)
    for key in (
        "source",
        "dataset_name",
        "dataset_id",
        "url",
        "version",
        "citation",
        "provenance",
        "description",
    ):
        value = dataset_probe.get(key)
        if value in (None, ""):
            continue
        merged.setdefault(key, value)
    return merged


def _infer_fixed_pool_source(
    source_order: list[str],
    candidate_pool: dict[str, Any],
    data_source: dict[str, Any],
    *,
    observed_source: str,
) -> tuple[str, bool]:
    preferred_sources: list[str] = []
    if observed_source and observed_source in source_order:
        preferred_sources.append(observed_source)
    ordered_sources = preferred_sources + [
        source for source in source_order if source not in preferred_sources
    ]
    for source in ordered_sources:
        candidates = (
            candidate_pool.get(source, [])
            if isinstance(candidate_pool.get(source, []), list)
            else []
        )
        for candidate in candidates:
            if isinstance(candidate, dict) and _candidate_matches_data_source(
                candidate,
                data_source,
            ):
                return source, True
    fallback_source = preferred_sources[0] if preferred_sources else ""
    return fallback_source, False


def _matches_fixed_candidate_pool(
    dataset_probe: dict[str, Any],
    dataset_selection: dict[str, Any],
) -> bool:
    dataset_probe = dataset_probe if isinstance(dataset_probe, dict) else {}
    dataset_selection = (
        dataset_selection if isinstance(dataset_selection, dict) else {}
    )
    data_source = (
        dataset_probe.get("data_source", {})
        if isinstance(dataset_probe.get("data_source", {}), dict)
        else {}
    )
    resolved_source = _normalize_dataset_source_key(
        data_source.get("source") or dataset_probe.get("source", "")
    )
    if not resolved_source:
        return True

    source_order = [
        _normalize_dataset_source_key(item)
        for item in dataset_selection.get("source_order", [])
        if str(item).strip()
    ] if isinstance(dataset_selection.get("source_order", []), list) else []

    candidate_pool = (
        dataset_selection.get("candidate_pool", {})
        if isinstance(dataset_selection.get("candidate_pool", {}), dict)
        else {}
    )
    comparison_source = resolved_source
    matched_candidate = False
    if source_order:
        comparison_source, matched_candidate = _infer_fixed_pool_source(
            source_order,
            candidate_pool,
            data_source,
            observed_source=resolved_source,
        )
        if not comparison_source:
            return False

    candidates = (
        candidate_pool.get(comparison_source, [])
        if isinstance(candidate_pool.get(comparison_source, []), list)
        else []
    )
    if not candidates:
        return True
    if matched_candidate:
        return True

    for candidate in candidates:
        if isinstance(candidate, dict) and _candidate_matches_data_source(
            candidate,
            data_source,
        ):
            return True
    return False


class ExperimentStateMachine:
    """Compatibility extraction for pure stage-state assessment logic.

    This module does not replace orchestrator control flow yet. It only owns the
    pure state derivation so the current implementation has a single reusable
    place to evolve.
    """

    @staticmethod
    def init_stage_state(
        requested_stage: str = "stage1_basic_validation",
        *,
        stage_policy: dict[str, Any] | StagePolicy | None = None,
    ) -> dict[str, Any]:
        stage_state = build_stage_state(requested_stage=requested_stage)
        if stage_policy is None:
            return stage_state
        normalized_stage_state = normalize_stage_state(stage_state)
        current_stage = resolve_stage_name(
            normalized_stage_state.get("current_stage", requested_stage),
            "stage1_basic_validation",
        )
        normalized_stage_state["candidate_next_stage"] = _next_stage_name(
            current_stage,
            stage_policy=stage_policy,
        )
        if current_stage == "completed":
            normalized_stage_state["candidate_next_stage"] = "completed"
        return normalize_stage_state(
            normalized_stage_state,
            fallback=normalized_stage_state,
        )

    @staticmethod
    def resolve_post_transition_next_action(
        *,
        current_stage: Any,
        next_stage: Any,
        requested_next_action: Any,
        allow_stage_exit: bool,
    ) -> str:
        normalized_next_action = str(requested_next_action or "").strip()
        if not allow_stage_exit:
            return normalized_next_action or "continue_current_stage"

        normalized_current_stage = resolve_stage_name(
            current_stage,
            "stage1_basic_validation",
        )
        normalized_next_stage = resolve_stage_name(
            next_stage,
            normalized_current_stage,
        )
        canonical_next_action = get_stage_continue_action(normalized_next_stage)
        stale_current_stage_actions = {
            "",
            "continue_current_stage",
            get_stage_complete_action(normalized_current_stage),
            get_stage_continue_action(normalized_current_stage),
        }
        if normalized_next_action in stale_current_stage_actions:
            return canonical_next_action
        return normalized_next_action

    @staticmethod
    def assess_stage_state(
        *,
        artifact_probe: dict[str, Any],
        latest_message: str,
        all_errors: list[str],
        dataset_selection: dict[str, Any],
        domain: str = "unknown",
        requested_stage: str = "stage1_basic_validation",
        previous_stage_state: dict[str, Any] | None = None,
        implementation_review: dict[str, Any] | None = None,
        stage_phase_sequence: dict[str, Any] | None = None,
        validation_design_review: dict[str, Any] | None = None,
        runtime_fingerprint: dict[str, Any] | None = None,
        stage_policy: dict[str, Any] | StagePolicy | None = None,
    ) -> dict[str, Any]:
        requested_stage = resolve_stage_name(requested_stage, "stage1_basic_validation")
        previous_stage_state = previous_stage_state if isinstance(previous_stage_state, dict) else {}
        current_stage = resolve_stage_name(
            previous_stage_state.get("current_stage", requested_stage),
            requested_stage,
        )
        stage_state = normalize_stage_state(
            build_stage_state(
                requested_stage=str(
                    previous_stage_state.get("requested_stage", requested_stage)
                    or requested_stage
                ),
                current_stage=current_stage,
                target_domain=str(domain or "unknown"),
            )
        )
        details = (
            artifact_probe.get("details", {})
            if isinstance(artifact_probe.get("details", {}), dict)
            else {}
        )
        missing_artifacts = (
            artifact_probe.get("missing", [])
            if isinstance(artifact_probe.get("missing", []), list)
            else []
        )
        invalid_artifacts = (
            artifact_probe.get("invalid", [])
            if isinstance(artifact_probe.get("invalid", []), list)
            else []
        )
        metrics_probe = (
            details.get("metrics_json", {})
            if isinstance(details.get("metrics_json", {}), dict)
            else {}
        )
        dataset_probe = (
            details.get("dataset_manifest_json", {})
            if isinstance(details.get("dataset_manifest_json", {}), dict)
            else {}
        )
        run_manifest_probe = (
            details.get("run_manifest_json", {})
            if isinstance(details.get("run_manifest_json", {}), dict)
            else {}
        )
        run_manifest_stage_evidence_missing = (
            run_manifest_probe.get("stage_evidence_missing_fields", [])
            if isinstance(run_manifest_probe.get("stage_evidence_missing_fields", []), list)
            else []
        )
        run_manifest_stage_evidence = (
            run_manifest_probe.get("stage_evidence", {})
            if isinstance(run_manifest_probe.get("stage_evidence"), dict)
            else {}
        )
        run_manifest_validation_errors = (
            run_manifest_probe.get("validation_errors", [])
            if isinstance(run_manifest_probe.get("validation_errors", []), list)
            else []
        )
        stage3_baseline_comparison_shape_gap = _has_stage3_baseline_comparison_shape_gap(
            run_manifest_probe,
            run_manifest_stage_evidence_missing=run_manifest_stage_evidence_missing,
            run_manifest_validation_errors=run_manifest_validation_errors,
        )
        stage3_validation_capture_gap = _has_stage3_validation_capture_gap(
            run_manifest_probe,
            run_manifest_validation_errors=run_manifest_validation_errors,
        )
        stage4_validation_capture_gap = _has_later_stage_validation_capture_gap(
            run_manifest_probe,
            run_manifest_validation_errors=run_manifest_validation_errors,
            stage_name="stage4_research_exploration",
        )
        stage5_validation_capture_gap = _has_later_stage_validation_capture_gap(
            run_manifest_probe,
            run_manifest_validation_errors=run_manifest_validation_errors,
            stage_name="stage5_component_ablation",
        )
        has_message_metric = _message_contains_metric(latest_message)
        has_runnable_signal = _message_has_runnable_signal(latest_message)
        has_error = bool(all_errors)
        data_source = str(
            dataset_probe.get("source", "")
            or dataset_selection.get("selected_source", "")
            or dataset_selection.get("current_source", "")
            or ""
        ).strip()
        dataset_domain_relevance_source = _build_dataset_domain_relevance_source(
            dataset_probe
        )
        dataset_domain_relevance = assess_dataset_domain_relevance(
            domain,
            dataset_domain_relevance_source,
            latest_message=latest_message,
        )
        domain_relevant_data = bool(dataset_domain_relevance.get("relevant", True))
        fixed_candidate_pool_compliant = _matches_fixed_candidate_pool(
            dataset_probe,
            dataset_selection,
        )
        dataset_selection_status = str(
            dataset_selection.get("status", "") or ""
        ).strip()
        dataset_selection_switch_count = _coerce_int(
            dataset_selection.get("switch_count", 0),
            default=0,
        )
        source_order = (
            dataset_selection.get("source_order", [])
            if isinstance(dataset_selection.get("source_order", []), list)
            else []
        )
        dataset_fallback_in_progress = dataset_selection_status.startswith("fallback_")
        dataset_selection_active = dataset_selection_status in {
            "instruction_sent",
            "running",
        }
        dataset_selection_unstable = bool(
            dataset_fallback_in_progress or dataset_selection_active
        )
        dataset_selection_thrash_detected = (
            dataset_selection_switch_count >= max(3, len(source_order) or 0)
        )
        is_real_data = dataset_probe.get("is_real_data")
        dataset_manifest_is_valid = bool(
            dataset_probe.get("present", False)
            and dataset_probe.get("parsed", False)
            and dataset_probe.get("ready", False)
        )
        if is_real_data is None and dataset_manifest_is_valid:
            is_real_data = data_source.lower() not in {
                "",
                "unknown",
                "synthetic",
                "synthetic_data",
                "sklearn",
            }
        elif is_real_data is None:
            is_real_data = False

        missing_non_metric_artifacts = [
            name for name in missing_artifacts if name != "metrics_json"
        ]
        invalid_non_metric_artifacts = [
            name for name in invalid_artifacts if name != "metrics_json"
        ]
        stage2_hypothesis_faithful_validation_payload = (
            run_manifest_stage_evidence.get("hypothesis_faithful_validation", {})
            if isinstance(
                run_manifest_stage_evidence.get("hypothesis_faithful_validation", {}),
                dict,
            )
            else {}
        )
        stage2_hypothesis_status = str(
            stage2_hypothesis_faithful_validation_payload.get("status", "") or ""
        ).strip().lower()
        stage2_missing_critical_components = _normalize_text_list(
            stage2_hypothesis_faithful_validation_payload.get(
                "missing_critical_components",
                [],
            ),
            limit=16,
        )
        stage2_proxy_components = _normalize_text_list(
            stage2_hypothesis_faithful_validation_payload.get(
                "proxy_or_placeholder_components",
                [],
            ),
            limit=16,
        )
        stage2_hypothesis_faithful_validation_missing = (
            "hypothesis_faithful_validation" in run_manifest_stage_evidence_missing
        )
        stage2_hypothesis_faithful_validation_invalid = any(
            str(error).startswith(
                "stage2_real_dataset_validation_hypothesis_faithful_validation_"
            )
            for error in run_manifest_validation_errors
        )
        stage2_hypothesis_faithful_validation_gap = bool(
            stage2_hypothesis_faithful_validation_missing
            or stage2_hypothesis_faithful_validation_invalid
        )
        stage2_hypothesis_faithfulness_satisfied = bool(
            not stage2_hypothesis_faithful_validation_gap
            and bool(stage2_hypothesis_faithful_validation_payload)
            and stage2_hypothesis_status == "passed"
            and not stage2_missing_critical_components
            and not stage2_proxy_components
        )
        stage2_hypothesis_faithfulness_failed = bool(
            not stage2_hypothesis_faithful_validation_gap
            and bool(stage2_hypothesis_faithful_validation_payload)
            and not stage2_hypothesis_faithfulness_satisfied
        )
        stage2_hypothesis_faithfulness_gate_enabled = bool(
            ExperimentConfig.ENFORCE_STAGE2_HYPOTHESIS_FAITHFULNESS
        )
        stage2_hypothesis_faithfulness_gate_satisfied = bool(
            stage2_hypothesis_faithfulness_satisfied
            or not stage2_hypothesis_faithfulness_gate_enabled
        )
        stage2_hypothesis_faithfulness_gate_failed = bool(
            stage2_hypothesis_faithfulness_failed
            and stage2_hypothesis_faithfulness_gate_enabled
        )
        stage2_host_method_gate_satisfied = True
        stage2_host_method_gate_failed = False
        stage2_scientific_path_gate_satisfied = bool(
            stage2_hypothesis_faithfulness_gate_satisfied
        )
        stage2_scientific_path_gate_failed = bool(
            stage2_hypothesis_faithfulness_gate_failed
        )
        stage2_artifact_validation_missing = (
            "stage2_artifact_validation" in run_manifest_stage_evidence_missing
        )
        stage2_artifact_validation_invalid = any(
            str(error).startswith(
                "stage2_real_dataset_validation_stage2_artifact_validation_"
            )
            for error in run_manifest_validation_errors
        )
        stage2_evidence_gap = bool(
            stage2_artifact_validation_missing or stage2_artifact_validation_invalid
        )
        stage2_manifest_contract_gap = bool(
            "run_manifest_json" in missing_non_metric_artifacts
            or "run_manifest_json" in invalid_non_metric_artifacts
            or (
                "report_md" in missing_non_metric_artifacts
                and (
                    stage2_evidence_gap
                    or stage2_hypothesis_faithful_validation_gap
                    or "run_manifest_json" in missing_non_metric_artifacts
                    or "run_manifest_json" in invalid_non_metric_artifacts
                )
            )
        )
        stage2_generic_invalid_non_metric_artifacts = [
            name
            for name in invalid_non_metric_artifacts
            if not (
                name == "run_manifest_json"
                and (stage2_evidence_gap or stage2_hypothesis_faithful_validation_gap)
                and run_manifest_probe.get("present", False)
                and run_manifest_probe.get("parsed", False)
            )
        ]
        stage3_generic_missing_non_metric_artifacts = [
            name for name in missing_non_metric_artifacts if name != "run_manifest_json"
        ]
        stage3_generic_invalid_non_metric_artifacts = [
            name
            for name in invalid_non_metric_artifacts
            if not (
                name == "run_manifest_json"
                and (
                    stage3_baseline_comparison_shape_gap
                    or stage3_validation_capture_gap
                )
                and run_manifest_probe.get("present", False)
                and run_manifest_probe.get("parsed", False)
            )
        ]
        metrics_missing = "metrics_json" in missing_artifacts
        metrics_invalid = "metrics_json" in invalid_artifacts
        dataset_manifest_invalid = "dataset_manifest_json" in invalid_artifacts
        run_manifest_validation = (
            run_manifest_probe.get("validation", {})
            if isinstance(run_manifest_probe.get("validation", {}), dict)
            else {}
        )
        review_gate = _resolve_review_gate(
            stage_name=current_stage,
            previous_stage_state=previous_stage_state,
            implementation_review=implementation_review,
        )
        phase_sequence_gate = _resolve_phase_sequence_gate(
            stage_name=current_stage,
            previous_stage_state=previous_stage_state,
            stage_phase_sequence=stage_phase_sequence,
        )
        missing_phase_records = _normalize_text_list(
            phase_sequence_gate.get("missing", []),
            limit=4,
        )
        host_method_faithfulness = _assess_host_method_faithfulness(
            validation_design_review=validation_design_review,
            runtime_fingerprint=runtime_fingerprint,
            run_manifest_probe=run_manifest_probe,
            latest_message=latest_message,
        )
        current_stage_technical_ready = False
        current_stage_artifact_contract_ready = False
        current_stage_validator_ready = current_stage not in _VALIDATOR_REQUIRED_STAGES
        current_stage_review_evidence = _extract_prefixed_stage_evidence(
            previous_stage_state,
            current_stage,
            prefixes=("implementation_fit_review_",),
        )

        if current_stage == "stage1_basic_validation":
            stage1_host_method_gate_actionable = bool(
                host_method_faithfulness.get("available", False)
                and (
                    bool(run_manifest_probe.get("present", False))
                    or bool(artifact_probe.get("ready", False))
                )
            )
            stage1_host_method_gate_satisfied = bool(
                not stage1_host_method_gate_actionable
                or host_method_faithfulness.get("satisfied", True)
            )
            current_stage_technical_ready = bool(
                not has_error
                and (
                    metrics_probe.get("has_numeric_metrics", False)
                    or run_manifest_probe.get("ready", False)
                    or artifact_probe.get("ready", False)
                )
                and not dataset_selection_unstable
                and not dataset_selection_thrash_detected
                and stage1_host_method_gate_satisfied
            )
            current_stage_artifact_contract_ready = bool(
                artifact_probe.get("ready", False)
                and not missing_artifacts
                and not invalid_artifacts
            )
            current_stage_validator_ready = True
        elif current_stage == "stage2_real_dataset_validation":
            stage2_host_method_gate_satisfied = bool(
                host_method_faithfulness.get("satisfied", True)
            )
            stage2_host_method_gate_failed = bool(
                host_method_faithfulness.get("failed", False)
            )
            stage2_scientific_path_gate_satisfied = bool(
                stage2_hypothesis_faithfulness_gate_satisfied
                and stage2_host_method_gate_satisfied
            )
            stage2_scientific_path_gate_failed = bool(
                stage2_hypothesis_faithfulness_gate_failed
                or stage2_host_method_gate_failed
            )
            stage2_artifact_validation = (
                run_manifest_stage_evidence.get("stage2_artifact_validation", {})
                if isinstance(
                    run_manifest_stage_evidence.get("stage2_artifact_validation", {}),
                    dict,
                )
                else {}
            )
            stage2_validator_status = str(
                stage2_artifact_validation.get("validator_status", "") or ""
            ).strip().lower()
            stage2_validator_exit_code = _coerce_int(
                stage2_artifact_validation.get("validator_exit_code", 1),
                default=1,
            )
            stage2_validation_ready = run_manifest_validation.get("ready", None)
            current_stage_technical_ready = bool(
                artifact_probe.get("ready", False)
                and metrics_probe.get("has_numeric_metrics", False)
                and bool(is_real_data)
                and fixed_candidate_pool_compliant
                and domain_relevant_data
                and run_manifest_probe.get("stage_evidence_ready", False)
                and stage2_scientific_path_gate_satisfied
            )
            current_stage_artifact_contract_ready = bool(
                artifact_probe.get("ready", False)
                and not missing_artifacts
                and not invalid_artifacts
                and not stage2_evidence_gap
                and not stage2_hypothesis_faithful_validation_gap
            )
            if isinstance(stage2_validation_ready, bool):
                current_stage_validator_ready = stage2_validation_ready
            else:
                current_stage_validator_ready = bool(
                    stage2_artifact_validation
                    and stage2_validator_status == "passed"
                    and stage2_validator_exit_code == 0
                    and not stage2_evidence_gap
                )
        elif current_stage == "stage3_systematic_tuning":
            validator_status = str(
                run_manifest_validation.get("validator_status", "") or ""
            ).strip().lower()
            validator_exit_code = run_manifest_validation.get("validator_exit_code", None)
            validator_ready = run_manifest_validation.get("ready", None)
            current_stage_technical_ready = bool(
                artifact_probe.get("ready", False)
                and metrics_probe.get("has_numeric_metrics", False)
                and bool(is_real_data)
                and bool(run_manifest_stage_evidence.get("tuning_history"))
                and bool(run_manifest_stage_evidence.get("best_config"))
                and bool(run_manifest_stage_evidence.get("baseline_comparison"))
            )
            current_stage_artifact_contract_ready = bool(
                artifact_probe.get("ready", False)
                and not metrics_missing
                and not metrics_invalid
                and not stage3_generic_missing_non_metric_artifacts
                and not stage3_generic_invalid_non_metric_artifacts
                and not run_manifest_stage_evidence_missing
            )
            if isinstance(validator_ready, bool):
                current_stage_validator_ready = validator_ready
            else:
                current_stage_validator_ready = bool(
                    validator_status == "passed"
                    and (validator_exit_code in {0, "0", None} or _coerce_int(validator_exit_code, default=1) == 0)
                )
        elif current_stage == "stage4_research_exploration":
            validator_status = str(
                run_manifest_validation.get("validator_status", "") or ""
            ).strip().lower()
            validator_exit_code = run_manifest_validation.get("validator_exit_code", None)
            validator_ready = run_manifest_validation.get("ready", None)
            current_stage_technical_ready = bool(
                artifact_probe.get("ready", False)
                and metrics_probe.get("has_numeric_metrics", False)
                and bool(is_real_data)
                and bool(run_manifest_stage_evidence.get("exploration_manifest"))
                and bool(run_manifest_stage_evidence.get("novelty_note"))
                and bool(run_manifest_stage_evidence.get("multi_dataset_validation"))
            )
            current_stage_artifact_contract_ready = bool(
                artifact_probe.get("ready", False)
                and not metrics_missing
                and not metrics_invalid
                and not missing_non_metric_artifacts
                and not invalid_non_metric_artifacts
                and not run_manifest_stage_evidence_missing
            )
            if isinstance(validator_ready, bool):
                current_stage_validator_ready = validator_ready
            else:
                current_stage_validator_ready = bool(
                    validator_status == "passed"
                    and (validator_exit_code in {0, "0", None} or _coerce_int(validator_exit_code, default=1) == 0)
                )
        elif current_stage == "stage5_component_ablation":
            validator_status = str(
                run_manifest_validation.get("validator_status", "") or ""
            ).strip().lower()
            validator_exit_code = run_manifest_validation.get("validator_exit_code", None)
            validator_ready = run_manifest_validation.get("ready", None)
            current_stage_technical_ready = bool(
                artifact_probe.get("ready", False)
                and metrics_probe.get("has_numeric_metrics", False)
                and bool(is_real_data)
                and bool(run_manifest_stage_evidence.get("ablation_table"))
                and bool(run_manifest_stage_evidence.get("component_comparison"))
                and bool(run_manifest_stage_evidence.get("controlled_fairness_check"))
            )
            current_stage_artifact_contract_ready = bool(
                artifact_probe.get("ready", False)
                and not metrics_missing
                and not metrics_invalid
                and not missing_non_metric_artifacts
                and not invalid_non_metric_artifacts
                and not run_manifest_stage_evidence_missing
            )
            if isinstance(validator_ready, bool):
                current_stage_validator_ready = validator_ready
            else:
                current_stage_validator_ready = bool(
                    validator_status == "passed"
                    and (validator_exit_code in {0, "0", None} or _coerce_int(validator_exit_code, default=1) == 0)
                )

        current_stage_artifact_validation_ready = bool(
            current_stage_artifact_contract_ready
        )
        current_stage_gate = _compose_exit_gate(
            technical_ready=current_stage_technical_ready,
            review_gate_ready=bool(review_gate.get("ready", False)),
            artifact_validation_ready=current_stage_artifact_validation_ready,
            phase_sequence_ready=bool(phase_sequence_gate.get("ready", False)),
            validator_ready=current_stage_validator_ready,
        )
        current_stage_gate_evidence = [
            f"technical_ready={current_stage_gate['technical_ready']}",
            f"review_gate_ready={current_stage_gate['review_gate_ready']}",
            f"artifact_validation_ready={current_stage_gate['artifact_validation_ready']}",
            f"artifact_contract_ready={current_stage_artifact_contract_ready}",
            f"phase_sequence_ready={current_stage_gate['phase_sequence_ready']}",
            f"validator_ready={current_stage_gate['validator_ready']}",
            f"composed_exit_gate_ready={current_stage_gate['composed_exit_gate_ready']}",
            f"review_gate_status={str(review_gate.get('status', '') or 'pending')}",
        ]
        if missing_phase_records:
            current_stage_gate_evidence.append(
                "missing_required_phase_records=" + ",".join(missing_phase_records)
            )
        current_stage_transition_dispatch_ready = bool(
            current_stage_gate["technical_ready"]
            and current_stage_gate["review_gate_ready"]
            and current_stage_gate["artifact_validation_ready"]
            and current_stage_gate["validator_ready"]
            and missing_phase_records == ["stage_transition"]
        )
        current_stage_gate_evidence.append(
            "transition_phase_only_remaining="
            f"{current_stage_transition_dispatch_ready}"
        )
        current_stage_gate_evidence.append(
            "transition_gate_ready="
            f"{current_stage_transition_dispatch_ready}"
        )

        completed_stages = previous_stage_state.get("completed_stages", [])
        if not isinstance(completed_stages, list):
            completed_stages = []
        completed_stages = [
            str(item).strip() for item in completed_stages if str(item).strip()
        ]
        completed_stages = _prune_future_completed_stages(
            completed_stages,
            current_stage=current_stage,
        )
        previously_completed_stages = set(completed_stages)

        current_stage_completed = bool(current_stage_gate["composed_exit_gate_ready"])
        current_stage_transition_candidate = bool(
            current_stage_completed or current_stage_transition_dispatch_ready
        )
        stage1_completed = bool(
            (
                "stage1_basic_validation" in previously_completed_stages
                and _stage_comes_before("stage1_basic_validation", current_stage)
            )
            or (
                current_stage == "stage1_basic_validation"
                and current_stage_completed
            )
        )
        stage1_transition_ready = bool(
            current_stage_transition_candidate
            if current_stage == "stage1_basic_validation"
            else (
                stage1_completed
                and not dataset_selection_unstable
                and not dataset_selection_thrash_detected
            )
        )
        stage2_completed = bool(
            (
                "stage2_real_dataset_validation" in previously_completed_stages
                and _stage_comes_before(
                    "stage2_real_dataset_validation",
                    current_stage,
                )
            )
            or (
                current_stage == "stage2_real_dataset_validation"
                and current_stage_completed
            )
        )
        stage3_completed = bool(
            (
                "stage3_systematic_tuning" in previously_completed_stages
                and _stage_comes_before("stage3_systematic_tuning", current_stage)
            )
            or (
                current_stage == "stage3_systematic_tuning"
                and current_stage_completed
            )
        )
        stage4_completed = bool(
            (
                "stage4_research_exploration" in previously_completed_stages
                and _stage_comes_before("stage4_research_exploration", current_stage)
            )
            or (
                current_stage == "stage4_research_exploration"
                and current_stage_completed
            )
        )
        stage5_completed = bool(
            (
                "stage5_component_ablation" in previously_completed_stages
                and _stage_comes_before("stage5_component_ablation", current_stage)
            )
            or (
                current_stage == "stage5_component_ablation"
                and current_stage_completed
            )
        )

        completed_stages = [
            stage_name
            for stage_name in completed_stages
            if stage_name != current_stage or current_stage_completed
        ]

        for stage_name, completed in (
            ("stage1_basic_validation", stage1_completed),
            ("stage2_real_dataset_validation", stage2_completed),
            ("stage3_systematic_tuning", stage3_completed),
            ("stage4_research_exploration", stage4_completed),
            ("stage5_component_ablation", stage5_completed),
        ):
            if completed and stage_name not in completed_stages:
                completed_stages.append(stage_name)

        stage_state["stage_status"]["stage1_basic_validation"]["status"] = (
            "completed" if stage1_completed else "in_progress"
        )
        stage_state["stage_status"]["stage1_basic_validation"]["evidence"] = [
            f"metrics_probe_numeric={metrics_probe.get('has_numeric_metrics', False)}",
            f"run_manifest_ready={run_manifest_probe.get('ready', False)}",
            f"artifact_probe_ready={artifact_probe.get('ready', False)}",
            f"has_message_metric={has_message_metric}",
            f"has_runnable_signal={has_runnable_signal}",
            f"latest_message_present={bool(latest_message.strip())}",
            f"has_error={has_error}",
            f"dataset_selection_status={dataset_selection_status or 'unknown'}",
            f"dataset_selection_active={dataset_selection_active}",
            f"dataset_fallback_in_progress={dataset_fallback_in_progress}",
            f"dataset_selection_unstable={dataset_selection_unstable}",
            f"dataset_selection_switch_count={dataset_selection_switch_count}",
            f"dataset_selection_thrash_detected={dataset_selection_thrash_detected}",
            f"stage1_transition_ready={stage1_transition_ready}",
            f"sticky_completed={'stage1_basic_validation' in previously_completed_stages}",
        ] + (
            [
                "host_method_faithfulness_available="
                f"{bool(host_method_faithfulness.get('available', False))}",
                "runtime_verification_status="
                f"{host_method_faithfulness.get('runtime_verification_status', 'unverified') or 'unverified'}",
                "required_runtime_fields_missing="
                f"{','.join(host_method_faithfulness.get('missing_required_runtime_fields', [])) or 'none'}",
                "forbidden_substitution_detected="
                f"{bool(host_method_faithfulness.get('forbidden_substitution_detected', False))}",
                "forbidden_shortcut_detected="
                f"{bool(host_method_faithfulness.get('forbidden_shortcut_detected', False))}",
                "engineering_preflight_only_detected="
                f"{bool(host_method_faithfulness.get('engineering_preflight_only_detected', False))}",
                "stage1_method_faithfulness_actionable="
                f"{stage1_host_method_gate_actionable}",
                "stage1_method_faithfulness_satisfied="
                f"{bool(host_method_faithfulness.get('satisfied', True))}",
            ]
            + current_stage_review_evidence
            + current_stage_gate_evidence
            if current_stage == "stage1_basic_validation"
            else []
        )
        stage_state["stage_status"]["stage2_real_dataset_validation"]["status"] = (
            "completed"
            if stage2_completed
            else (
                "in_progress"
                if current_stage == "stage2_real_dataset_validation" or stage1_transition_ready
                else "pending"
            )
        )
        stage_state["stage_status"]["stage2_real_dataset_validation"]["evidence"] = [
            f"artifact_probe_ready={artifact_probe.get('ready', False)}",
            f"data_source={data_source or 'unknown'}",
            f"is_real_data={bool(is_real_data)}",
            f"fixed_candidate_pool_compliant={fixed_candidate_pool_compliant}",
            f"domain={str(domain or 'unknown')}",
            f"domain_relevant_data={domain_relevant_data}",
            f"domain_relevance_reason={dataset_domain_relevance.get('reason', 'unknown')}",
            f"stage2_validation_recorded={bool(run_manifest_probe.get('stage_evidence_ready', False))}",
            f"stage2_validation_missing={','.join(run_manifest_stage_evidence_missing) or 'none'}",
            f"stage2_manifest_contract_gap={stage2_manifest_contract_gap}",
            f"stage2_artifact_validation_present={bool(run_manifest_stage_evidence.get('stage2_artifact_validation'))}",
            f"stage2_artifact_validation_gap={stage2_evidence_gap}",
            f"hypothesis_faithful_validation_present={bool(run_manifest_stage_evidence.get('hypothesis_faithful_validation'))}",
            f"hypothesis_faithful_validation_gap={stage2_hypothesis_faithful_validation_gap}",
            f"hypothesis_faithfulness_gate_enabled={stage2_hypothesis_faithfulness_gate_enabled}",
            f"hypothesis_faithfulness_satisfied={stage2_hypothesis_faithfulness_satisfied}",
            f"hypothesis_faithfulness_failed={stage2_hypothesis_faithfulness_failed}",
            f"hypothesis_faithfulness_gate_satisfied={stage2_hypothesis_faithfulness_gate_satisfied}",
            f"hypothesis_faithfulness_gate_failed={stage2_hypothesis_faithfulness_gate_failed}",
            f"missing_artifacts={','.join(missing_artifacts) or 'none'}",
            f"invalid_artifacts={','.join(invalid_artifacts) or 'none'}",
            f"dataset_selection_status={dataset_selection_status or 'unknown'}",
            f"dataset_selection_active={dataset_selection_active}",
            f"dataset_fallback_in_progress={dataset_fallback_in_progress}",
            f"dataset_selection_unstable={dataset_selection_unstable}",
            f"dataset_selection_switch_count={dataset_selection_switch_count}",
            f"dataset_selection_thrash_detected={dataset_selection_thrash_detected}",
            f"sticky_completed={'stage2_real_dataset_validation' in previously_completed_stages}",
        ] + (
            [
                "host_method_faithfulness_available="
                f"{bool(host_method_faithfulness.get('available', False))}",
                "runtime_verification_status="
                f"{host_method_faithfulness.get('runtime_verification_status', 'unverified') or 'unverified'}",
                "required_runtime_fields_missing="
                f"{','.join(host_method_faithfulness.get('missing_required_runtime_fields', [])) or 'none'}",
                "forbidden_substitution_detected="
                f"{bool(host_method_faithfulness.get('forbidden_substitution_detected', False))}",
                "forbidden_shortcut_detected="
                f"{bool(host_method_faithfulness.get('forbidden_shortcut_detected', False))}",
                "engineering_preflight_only_detected="
                f"{bool(host_method_faithfulness.get('engineering_preflight_only_detected', False))}",
                f"stage2_host_method_gate_satisfied={stage2_host_method_gate_satisfied}",
                f"stage2_host_method_gate_failed={stage2_host_method_gate_failed}",
                f"stage2_scientific_path_gate_satisfied={stage2_scientific_path_gate_satisfied}",
                f"stage2_scientific_path_gate_failed={stage2_scientific_path_gate_failed}",
            ]
            + current_stage_review_evidence
            + current_stage_gate_evidence
            if current_stage == "stage2_real_dataset_validation"
            else []
        )
        stage_state["stage_status"]["stage3_systematic_tuning"]["status"] = (
            "completed"
            if stage3_completed
            else (
                "in_progress"
                if current_stage == "stage3_systematic_tuning"
                else "pending"
            )
        )
        stage_state["stage_status"]["stage3_systematic_tuning"]["evidence"] = [
            f"is_real_data={bool(is_real_data)}",
            f"run_manifest_ready={run_manifest_probe.get('ready', False)}",
            f"stage_evidence_ready={run_manifest_probe.get('stage_evidence_ready', False)}",
            f"stage_evidence_missing={','.join(run_manifest_stage_evidence_missing) or 'none'}",
            f"tuning_history_present={bool(run_manifest_stage_evidence.get('tuning_history'))}",
            f"best_config_present={bool(run_manifest_stage_evidence.get('best_config'))}",
            f"baseline_comparison_present={bool(run_manifest_stage_evidence.get('baseline_comparison'))}",
            f"dataset_selection_status={dataset_selection_status or 'unknown'}",
            f"dataset_selection_active={dataset_selection_active}",
            f"dataset_fallback_in_progress={dataset_fallback_in_progress}",
            f"dataset_selection_unstable={dataset_selection_unstable}",
            f"dataset_selection_switch_count={dataset_selection_switch_count}",
            f"dataset_selection_thrash_detected={dataset_selection_thrash_detected}",
        ] + (
            current_stage_review_evidence + current_stage_gate_evidence
            if current_stage == "stage3_systematic_tuning"
            else []
        )
        stage_state["stage_status"]["stage4_research_exploration"]["status"] = (
            "completed"
            if stage4_completed
            else (
                "in_progress"
                if current_stage == "stage4_research_exploration"
                else "pending"
            )
        )
        stage_state["stage_status"]["stage4_research_exploration"]["evidence"] = [
            f"is_real_data={bool(is_real_data)}",
            f"run_manifest_ready={run_manifest_probe.get('ready', False)}",
            f"stage_evidence_ready={run_manifest_probe.get('stage_evidence_ready', False)}",
            f"stage_evidence_missing={','.join(run_manifest_stage_evidence_missing) or 'none'}",
            f"exploration_manifest_present={bool(run_manifest_stage_evidence.get('exploration_manifest'))}",
            f"novelty_note_present={bool(run_manifest_stage_evidence.get('novelty_note'))}",
            f"multi_dataset_validation_present={bool(run_manifest_stage_evidence.get('multi_dataset_validation'))}",
            f"dataset_selection_status={dataset_selection_status or 'unknown'}",
            f"dataset_selection_active={dataset_selection_active}",
            f"dataset_fallback_in_progress={dataset_fallback_in_progress}",
            f"dataset_selection_unstable={dataset_selection_unstable}",
            f"dataset_selection_switch_count={dataset_selection_switch_count}",
            f"dataset_selection_thrash_detected={dataset_selection_thrash_detected}",
        ] + (
            current_stage_review_evidence + current_stage_gate_evidence
            if current_stage == "stage4_research_exploration"
            else []
        )
        stage_state["stage_status"]["stage5_component_ablation"]["status"] = (
            "completed"
            if stage5_completed
            else (
                "in_progress"
                if current_stage == "stage5_component_ablation"
                else "pending"
            )
        )
        stage_state["stage_status"]["stage5_component_ablation"]["evidence"] = [
            f"is_real_data={bool(is_real_data)}",
            f"run_manifest_ready={run_manifest_probe.get('ready', False)}",
            f"stage_evidence_ready={run_manifest_probe.get('stage_evidence_ready', False)}",
            f"stage_evidence_missing={','.join(run_manifest_stage_evidence_missing) or 'none'}",
            f"ablation_table_present={bool(run_manifest_stage_evidence.get('ablation_table'))}",
            f"component_comparison_present={bool(run_manifest_stage_evidence.get('component_comparison'))}",
            f"controlled_fairness_check_present={bool(run_manifest_stage_evidence.get('controlled_fairness_check'))}",
            f"dataset_selection_status={dataset_selection_status or 'unknown'}",
            f"dataset_selection_active={dataset_selection_active}",
            f"dataset_fallback_in_progress={dataset_fallback_in_progress}",
            f"dataset_selection_unstable={dataset_selection_unstable}",
            f"dataset_selection_switch_count={dataset_selection_switch_count}",
            f"dataset_selection_thrash_detected={dataset_selection_thrash_detected}",
        ] + (
            current_stage_review_evidence + current_stage_gate_evidence
            if current_stage == "stage5_component_ablation"
            else []
        )

        stage_state["requested_stage"] = str(
            previous_stage_state.get("requested_stage", requested_stage) or requested_stage
        )
        stage_state["current_stage"] = current_stage
        stage_state["target_domain"] = str(domain or "unknown")
        stage_state["completed_stages"] = completed_stages
        stage_state["candidate_next_stage"] = _next_stage_name(
            current_stage,
            stage_policy=stage_policy,
        )
        stage_state["completed"] = current_stage == "completed"
        stage_state["current_stage_exit_ready"] = False
        stage_state["stage_transition_candidate"] = False

        if current_stage == "completed":
            stage_state["completed"] = True
            stage_state["current_stage_exit_ready"] = True
            stage_state["stage_transition_candidate"] = False
            stage_state["candidate_next_stage"] = "completed"
            stage_state["next_action"] = get_stage_continue_action("completed")
        elif current_stage == "stage1_basic_validation":
            stage_state["current_stage_exit_ready"] = False
            stage_state["stage_transition_candidate"] = stage1_transition_ready
            stage_state["needs_transition_to_stage2"] = stage1_transition_ready
            stage_state["candidate_next_stage"] = _next_stage_name(
                current_stage,
                stage_policy=stage_policy,
            )
            stage_state["next_action"] = (
                get_stage_complete_action(current_stage)
                if stage1_transition_ready
                else (
                    "revise_hypothesis_faithful_implementation"
                    if (
                        review_gate.get("status") == "blocked"
                        or (
                            stage1_host_method_gate_actionable
                            and bool(host_method_faithfulness.get("failed", False))
                        )
                    )
                    else (
                        "generate_missing_stage1_artifacts"
                        if (
                            current_stage_technical_ready
                            and not current_stage_artifact_contract_ready
                        )
                        else get_stage_continue_action(current_stage)
                    )
                )
            )
        elif current_stage == "stage2_real_dataset_validation":
            stage_state["current_stage_exit_ready"] = False
            stage_state["needs_transition_to_stage2"] = False
            stage_state["candidate_next_stage"] = _next_stage_name(
                current_stage,
                stage_policy=stage_policy,
            )
            stage_state["stage_transition_candidate"] = current_stage_transition_candidate
            if current_stage_transition_candidate:
                stage_state["next_action"] = get_stage_complete_action(current_stage)
            elif review_gate.get("status") == "blocked":
                stage_state["next_action"] = "revise_hypothesis_faithful_implementation"
            elif missing_non_metric_artifacts or stage2_generic_invalid_non_metric_artifacts:
                stage_state["next_action"] = "generate_missing_stage2_artifacts"
            elif (
                stage2_manifest_contract_gap
                or stage2_evidence_gap
                or stage2_hypothesis_faithful_validation_gap
            ):
                stage_state["next_action"] = "document_hypothesis_faithful_validation"
            elif stage2_scientific_path_gate_failed:
                stage_state["next_action"] = "revise_hypothesis_faithful_implementation"
            elif metrics_missing or metrics_invalid or not metrics_probe.get("has_numeric_metrics", False):
                stage_state["next_action"] = "write_numeric_metrics_artifact"
            elif dataset_manifest_is_valid and not is_real_data:
                stage_state["next_action"] = "switch_to_real_small_dataset"
            elif dataset_manifest_is_valid and is_real_data and not fixed_candidate_pool_compliant:
                stage_state["next_action"] = "switch_to_real_small_dataset"
            elif dataset_manifest_is_valid and is_real_data and not domain_relevant_data:
                stage_state["next_action"] = "switch_to_domain_relevant_real_dataset"
            elif dataset_manifest_invalid:
                stage_state["next_action"] = "generate_missing_stage2_artifacts"
            else:
                stage_state["next_action"] = get_stage_continue_action(current_stage)
        elif current_stage == "stage3_systematic_tuning":
            stage_state["current_stage_exit_ready"] = False
            stage_state["needs_transition_to_stage2"] = False
            stage_state["candidate_next_stage"] = _next_stage_name(
                current_stage,
                stage_policy=stage_policy,
            )
            stage_state["stage_transition_candidate"] = current_stage_transition_candidate
            if current_stage_transition_candidate:
                stage_state["next_action"] = get_stage_complete_action(current_stage)
            elif review_gate.get("status") == "blocked":
                stage_state["next_action"] = "revise_hypothesis_faithful_implementation"
            elif not is_real_data:
                stage_state["next_action"] = "restore_real_dataset_validation"
            elif stage3_generic_missing_non_metric_artifacts or stage3_generic_invalid_non_metric_artifacts:
                stage_state["next_action"] = "generate_missing_stage3_artifacts"
            elif metrics_missing or metrics_invalid or not metrics_probe.get("has_numeric_metrics", False):
                stage_state["next_action"] = "write_numeric_metrics_artifact"
            elif "tuning_history" in run_manifest_stage_evidence_missing:
                stage_state["next_action"] = "record_tuning_history"
            elif "best_config" in run_manifest_stage_evidence_missing:
                stage_state["next_action"] = "persist_best_config"
            elif stage3_baseline_comparison_shape_gap:
                stage_state["next_action"] = "repair_stage3_baseline_comparison_shape"
            elif stage3_validation_capture_gap:
                stage_state["next_action"] = "finalize_stage3_validation_capture"
            else:
                stage_state["next_action"] = get_stage_continue_action(current_stage)
        elif current_stage == "stage4_research_exploration":
            stage_state["current_stage_exit_ready"] = False
            stage_state["needs_transition_to_stage2"] = False
            stage_state["candidate_next_stage"] = _next_stage_name(
                current_stage,
                stage_policy=stage_policy,
            )
            stage_state["stage_transition_candidate"] = current_stage_transition_candidate
            stage4_generic_missing_non_metric_artifacts = [
                name for name in missing_non_metric_artifacts if name != "run_manifest_json"
            ]
            stage4_generic_invalid_non_metric_artifacts = [
                name
                for name in invalid_non_metric_artifacts
                if not (
                    name == "run_manifest_json"
                    and (
                        bool(run_manifest_stage_evidence_missing)
                        or stage4_validation_capture_gap
                    )
                    and run_manifest_probe.get("present", False)
                    and run_manifest_probe.get("parsed", False)
                )
            ]
            if current_stage_transition_candidate:
                stage_state["next_action"] = get_stage_complete_action(current_stage)
            elif review_gate.get("status") == "blocked":
                stage_state["next_action"] = "revise_hypothesis_faithful_implementation"
            elif not is_real_data:
                stage_state["next_action"] = "restore_real_dataset_validation"
            elif stage4_generic_missing_non_metric_artifacts or stage4_generic_invalid_non_metric_artifacts:
                stage_state["next_action"] = "generate_missing_stage4_artifacts"
            elif metrics_missing or metrics_invalid or not metrics_probe.get("has_numeric_metrics", False):
                stage_state["next_action"] = "write_numeric_metrics_artifact"
            elif "exploration_manifest" in run_manifest_stage_evidence_missing:
                stage_state["next_action"] = "record_exploration_manifest"
            elif "novelty_note" in run_manifest_stage_evidence_missing:
                stage_state["next_action"] = "document_novelty_note"
            elif "multi_dataset_validation" in run_manifest_stage_evidence_missing:
                stage_state["next_action"] = "record_multi_dataset_validation"
            elif stage4_validation_capture_gap:
                stage_state["next_action"] = "finalize_stage4_validation_capture"
            else:
                stage_state["next_action"] = get_stage_continue_action(current_stage)
        elif current_stage == "stage5_component_ablation":
            stage_state["current_stage_exit_ready"] = False
            stage_state["needs_transition_to_stage2"] = False
            stage_state["candidate_next_stage"] = _next_stage_name(
                current_stage,
                stage_policy=stage_policy,
            )
            stage_state["stage_transition_candidate"] = current_stage_transition_candidate
            stage5_generic_missing_non_metric_artifacts = [
                name for name in missing_non_metric_artifacts if name != "run_manifest_json"
            ]
            stage5_generic_invalid_non_metric_artifacts = [
                name
                for name in invalid_non_metric_artifacts
                if not (
                    name == "run_manifest_json"
                    and (
                        bool(run_manifest_stage_evidence_missing)
                        or stage5_validation_capture_gap
                    )
                    and run_manifest_probe.get("present", False)
                    and run_manifest_probe.get("parsed", False)
                )
            ]
            if current_stage_transition_candidate:
                stage_state["next_action"] = get_stage_complete_action(current_stage)
            elif review_gate.get("status") == "blocked":
                stage_state["next_action"] = "revise_hypothesis_faithful_implementation"
            elif not is_real_data:
                stage_state["next_action"] = "restore_real_dataset_validation"
            elif stage5_generic_missing_non_metric_artifacts or stage5_generic_invalid_non_metric_artifacts:
                stage_state["next_action"] = "generate_missing_stage5_artifacts"
            elif metrics_missing or metrics_invalid or not metrics_probe.get("has_numeric_metrics", False):
                stage_state["next_action"] = "write_numeric_metrics_artifact"
            elif "ablation_table" in run_manifest_stage_evidence_missing:
                stage_state["next_action"] = "record_ablation_table"
            elif "component_comparison" in run_manifest_stage_evidence_missing:
                stage_state["next_action"] = "compare_component_contributions"
            elif "controlled_fairness_check" in run_manifest_stage_evidence_missing:
                stage_state["next_action"] = "record_controlled_fairness_check"
            elif stage5_validation_capture_gap:
                stage_state["next_action"] = "finalize_stage5_validation_capture"
            else:
                stage_state["next_action"] = get_stage_continue_action(current_stage)
        else:
            stage_state["needs_transition_to_stage2"] = False
            stage_state["next_action"] = "continue_current_stage"
            stage_state["stage_transition_candidate"] = bool(
                stage_state.get("current_stage_exit_ready", False)
                and stage_state.get("candidate_next_stage", current_stage) != current_stage
            )

        return normalize_stage_state(stage_state, fallback=stage_state)

    @staticmethod
    def apply_supervision_decision(
        stage_state: dict[str, Any],
        decision: dict[str, Any],
        *,
        next_stage_name_resolver: Any | None = None,
        stage_policy: dict[str, Any] | StagePolicy | None = None,
    ) -> dict[str, Any]:
        normalized_stage_state = normalize_stage_state(stage_state)
        if not isinstance(decision, dict) or not decision:
            return normalized_stage_state

        normalized_decision = normalize_supervision_decision(
            decision,
            fallback=decision,
        )
        current_stage = resolve_stage_name(
            normalized_decision.get(
                "current_stage",
                normalized_stage_state.get("current_stage", "stage1_basic_validation"),
            ),
            "stage1_basic_validation",
        )
        next_stage = resolve_stage_name(
            normalized_decision.get(
                "next_stage",
                normalized_stage_state.get("candidate_next_stage", current_stage),
            ),
            current_stage,
        )
        allow_stage_exit = bool(normalized_decision.get("allow_stage_exit", False))
        allow_paper_entry = bool(normalized_decision.get("allow_paper_entry", False))
        next_action = str(
            normalized_decision.get(
                "next_action",
                normalized_stage_state.get("next_action", "continue_current_stage"),
            )
            or "continue_current_stage"
        ).strip()

        if not callable(next_stage_name_resolver):
            next_stage_name_resolver = lambda stage: _next_stage_name(
                stage,
                stage_policy=stage_policy,
            )

        completed_stages = normalized_stage_state.get("completed_stages", [])
        if not isinstance(completed_stages, list):
            completed_stages = []
        completed_stages = [
            str(item).strip() for item in completed_stages if str(item).strip()
        ]
        normalized_stage_state["completed_stages"] = completed_stages
        normalized_stage_state["supervisor_allow_paper_entry"] = allow_paper_entry

        if allow_stage_exit and current_stage != "completed":
            if current_stage not in completed_stages:
                completed_stages.append(current_stage)
            if isinstance(normalized_stage_state.get("stage_status"), dict) and isinstance(
                normalized_stage_state["stage_status"].get(current_stage), dict
            ):
                normalized_stage_state["stage_status"][current_stage]["status"] = (
                    "completed"
                )
            normalized_stage_state["current_stage_exit_ready"] = False
            normalized_stage_state["stage_transition_candidate"] = False
            normalized_stage_state["needs_transition_to_stage2"] = False
            if next_stage == "completed" and not allow_paper_entry:
                # Keep the terminal handoff owned by the host paper gate.
                normalized_stage_state["current_stage"] = current_stage
                normalized_stage_state["candidate_next_stage"] = "completed"
                normalized_stage_state["completed"] = False
                normalized_stage_state["next_action"] = get_stage_continue_action(
                    "completed"
                )
                normalized_stage_state["current_stage_exit_ready"] = True
                return normalize_stage_state(
                    normalized_stage_state,
                    fallback=normalized_stage_state,
                )
            normalized_stage_state["current_stage"] = next_stage
            normalized_stage_state["candidate_next_stage"] = next_stage_name_resolver(
                next_stage
            )
            normalized_stage_state["completed"] = next_stage == "completed"
            normalized_stage_state["next_action"] = (
                ExperimentStateMachine.resolve_post_transition_next_action(
                    current_stage=current_stage,
                    next_stage=next_stage,
                    requested_next_action=next_action,
                    allow_stage_exit=allow_stage_exit,
                )
            )
            if next_stage == "completed":
                normalized_stage_state["current_stage_exit_ready"] = True
            return normalize_stage_state(
                normalized_stage_state,
                fallback=normalized_stage_state,
            )

        normalized_stage_state["current_stage"] = current_stage
        normalized_stage_state["candidate_next_stage"] = next_stage_name_resolver(
            current_stage
        )
        normalized_stage_state["next_action"] = next_action
        normalized_stage_state["stage_transition_candidate"] = False
        if current_stage == "completed":
            normalized_stage_state["completed"] = True
            normalized_stage_state["current_stage_exit_ready"] = True
        return normalize_stage_state(
            normalized_stage_state,
            fallback=normalized_stage_state,
        )

    @staticmethod
    def should_finalize_completed_run(stage_state: dict[str, Any]) -> bool:
        normalized_stage_state = normalize_stage_state(stage_state)
        current_stage = str(normalized_stage_state.get("current_stage", "") or "").strip()
        if current_stage == "completed":
            return bool(
                normalized_stage_state.get("supervisor_allow_paper_entry", False)
            )
        return bool(
            normalized_stage_state.get("candidate_next_stage") == "completed"
            and normalized_stage_state.get("current_stage_exit_ready", False)
            and str(normalized_stage_state.get("next_action", "") or "").strip()
            == get_stage_continue_action("completed")
        )

    @staticmethod
    def should_request_stage_transition(stage_state: dict[str, Any]) -> bool:
        normalized_stage_state = normalize_stage_state(stage_state)
        current_stage = str(
            normalized_stage_state.get("current_stage", "") or ""
        ).strip()
        if not current_stage or current_stage == "completed":
            return False

        candidate_next_stage = str(
            normalized_stage_state.get("candidate_next_stage", current_stage)
            or current_stage
        ).strip()
        if not candidate_next_stage or candidate_next_stage == current_stage:
            return False

        next_action = str(
            normalized_stage_state.get("next_action", "") or ""
        ).strip()
        if next_action != get_stage_complete_action(current_stage):
            return False

        if bool(normalized_stage_state.get("current_stage_exit_ready", False)):
            return True

        return bool(normalized_stage_state.get("stage_transition_candidate", False))

    @staticmethod
    def should_request_structured_finalize_now(
        stage_state: dict[str, Any],
        artifact_probe: dict[str, Any],
        *,
        required_artifacts: tuple[str, ...] | list[str] | None = None,
    ) -> bool:
        normalized_stage_state = normalize_stage_state(stage_state)
        if not ExperimentStateMachine.should_finalize_completed_run(
            normalized_stage_state
        ):
            return False

        return artifact_probe_has_structured_activity(
            artifact_probe,
            required_artifacts=required_artifacts or get_required_artifact_keys(),
        )
