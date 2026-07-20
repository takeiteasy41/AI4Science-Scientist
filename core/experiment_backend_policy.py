from __future__ import annotations

from typing import Any

from core.backend_readiness_registry import BackendReadinessRegistry
from core.codex_shadow_mode import build_codex_shadow_policy
from core.experiment_backend_config import (
    CODEX_BACKEND,
    DEFAULT_CODEX_FALLBACK_BACKEND,
    DEFAULT_EXPERIMENT_BACKEND,
    DEFAULT_LEGACY_BACKEND_ENABLED,
    is_legacy_backend_request,
    normalize_experiment_backend,
)


def resolve_legacy_backend_fallback_policy(
    *,
    requested_backend: Any,
    fallback_backend: Any,
    codex_backend_available: bool,
    legacy_backend_enabled: bool = DEFAULT_LEGACY_BACKEND_ENABLED,
    preflight_failed: bool = False,
    bootstrap_failed: bool = False,
    authoritative_run_started: bool = False,
    authoritative_artifact_scope_written: bool = False,
) -> dict[str, Any]:
    del legacy_backend_enabled
    legacy_backend_requested = is_legacy_backend_request(
        requested_backend
    )
    legacy_backend_fallback_requested = is_legacy_backend_request(
        fallback_backend
    )
    normalized_requested_backend = (
        CODEX_BACKEND
        if legacy_backend_requested
        else normalize_experiment_backend(
            requested_backend,
            DEFAULT_EXPERIMENT_BACKEND,
        )
    )
    normalized_fallback_backend = (
        CODEX_BACKEND
        if legacy_backend_fallback_requested
        else normalize_experiment_backend(
            fallback_backend,
            DEFAULT_CODEX_FALLBACK_BACKEND,
        )
    )
    codex_requested = normalized_requested_backend == CODEX_BACKEND
    fallback_allowed = False
    reason = "fallback_not_applicable"
    if codex_requested and (
        bool(authoritative_run_started) or bool(authoritative_artifact_scope_written)
    ):
        reason = "fallback_blocked_after_authoritative_run_started"
    elif codex_requested and legacy_backend_fallback_requested:
        reason = "legacy_backend_removed"
    elif codex_requested:
        reason = "fallback_backend_not_supported"
        if bool(preflight_failed):
            reason = "legacy_backend_removed"
        elif bool(bootstrap_failed):
            reason = "legacy_backend_removed"
        elif bool(codex_backend_available):
            reason = "codex_backend_available_no_fallback_needed"

    return {
        "fallback_allowed": fallback_allowed,
        "fallback_backend": normalized_fallback_backend,
        "fallback_reason": reason,
    }


def can_promote_codex_to_default(
    *,
    readiness_registry: BackendReadinessRegistry | None = None,
    readiness_payload: dict[str, Any] | None = None,
) -> bool:
    if isinstance(readiness_payload, dict):
        registry = readiness_registry or BackendReadinessRegistry()
        return registry.can_promote_codex_to_default(payload=readiness_payload)
    if readiness_registry is not None:
        return readiness_registry.can_promote_codex_to_default()
    return False


def resolve_experiment_backend_policy(
    *,
    requested_backend: Any = None,
    codex_shadow_mode: Any = None,
    fallback_backend: Any = None,
    codex_backend_available: bool = False,
    legacy_backend_enabled: bool = DEFAULT_LEGACY_BACKEND_ENABLED,
    explicit_legacy_backend_request: bool = False,
    explicit_shadow_request: bool = False,
    preflight_failed: bool = False,
    bootstrap_failed: bool = False,
    authoritative_run_started: bool = False,
    authoritative_artifact_scope_written: bool = False,
    readiness_registry: BackendReadinessRegistry | None = None,
    readiness_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    legacy_backend_requested = is_legacy_backend_request(
        requested_backend
    )
    normalized_requested_backend = (
        CODEX_BACKEND
        if legacy_backend_requested
        else normalize_experiment_backend(
            requested_backend,
            DEFAULT_EXPERIMENT_BACKEND,
        )
    )
    normalized_fallback_backend = (
        CODEX_BACKEND
        if is_legacy_backend_request(fallback_backend)
        else normalize_experiment_backend(
            fallback_backend,
            DEFAULT_CODEX_FALLBACK_BACKEND,
        )
    )
    legacy_backend_enabled_flag = False
    shadow_policy = build_codex_shadow_policy(
        codex_shadow_mode=codex_shadow_mode,
        codex_backend_available=codex_backend_available,
        explicit_shadow_request=explicit_shadow_request,
    )
    fallback_policy = resolve_legacy_backend_fallback_policy(
        requested_backend=normalized_requested_backend,
        fallback_backend=fallback_backend,
        codex_backend_available=codex_backend_available,
        legacy_backend_enabled=legacy_backend_enabled,
        preflight_failed=preflight_failed,
        bootstrap_failed=bootstrap_failed,
        authoritative_run_started=authoritative_run_started,
        authoritative_artifact_scope_written=authoritative_artifact_scope_written,
    )
    effective_backend = normalized_requested_backend
    resolution_reason = "requested_backend_available"
    legacy_backend_reason = ""
    if legacy_backend_requested:
        effective_backend = CODEX_BACKEND
        resolution_reason = "legacy_backend_removed_redirected_to_codex"
        legacy_backend_reason = "legacy_backend_removed"
    elif normalized_requested_backend == CODEX_BACKEND and not bool(codex_backend_available):
        resolution_reason = "requested_backend_unavailable_without_fallback"

    promotion_ready = can_promote_codex_to_default(
        readiness_registry=readiness_registry,
        readiness_payload=readiness_payload,
    )
    default_cutover_reason = (
        "stage1_and_stage2_codex_readiness_verified"
        if promotion_ready
        else "stage1_and_stage2_codex_readiness_not_verified"
    )

    return {
        "requested_backend": normalized_requested_backend,
        "effective_backend": effective_backend,
        "fallback_backend": normalized_fallback_backend,
        "fallback_applied": bool(fallback_policy["fallback_allowed"]),
        "resolution_reason": resolution_reason,
        "codex_backend_available": bool(codex_backend_available),
        "legacy_backend_requested": legacy_backend_requested,
        "legacy_backend_enabled": legacy_backend_enabled_flag,
        "legacy_backend_active": False,
        "legacy_backend_reason": legacy_backend_reason,
        "explicit_legacy_backend_request": bool(explicit_legacy_backend_request),
        "codex_shadow_mode": shadow_policy["codex_shadow_mode"],
        "shadow_backend_effective": shadow_policy["shadow_backend_effective"],
        "shadow_resolution_reason": shadow_policy["shadow_resolution_reason"],
        "shadow_backend_requested": shadow_policy["shadow_backend_requested"],
        "shadow_enabled": shadow_policy["shadow_enabled"],
        "explicit_shadow_request": bool(explicit_shadow_request),
        "authoritative_backend": effective_backend,
        "authoritative_run_started": bool(authoritative_run_started),
        "authoritative_artifact_scope_written": bool(authoritative_artifact_scope_written),
        "fallback_reason": fallback_policy["fallback_reason"],
        "default_cutover_ready": promotion_ready,
        "default_cutover_reason": default_cutover_reason,
        "supported_backends": [CODEX_BACKEND],
        "supported_legacy_backends": [],
        "supported_shadow_modes": ["off", CODEX_BACKEND],
    }
