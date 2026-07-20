from __future__ import annotations

from typing import Any


CODEX_BACKEND = "codex"
LEGACY_DEBUG_BACKEND = "legacy_backend_debug"

DEFAULT_EXPERIMENT_BACKEND = CODEX_BACKEND
DEFAULT_CODEX_FALLBACK_BACKEND = CODEX_BACKEND
DEFAULT_CODEX_SHADOW_MODE = "off"
DEFAULT_LEGACY_BACKEND_ENABLED = False

PRIMARY_EXPERIMENT_BACKENDS = (
    CODEX_BACKEND,
)

LEGACY_EXPERIMENT_BACKENDS = ()

SUPPORTED_EXPERIMENT_BACKENDS = (
    *PRIMARY_EXPERIMENT_BACKENDS,
    *LEGACY_EXPERIMENT_BACKENDS,
)

SUPPORTED_CODEX_SHADOW_MODES = (
    "off",
    "codex",
)


def _normalize_backend_token(value: Any) -> str:
    return str(value or "").strip().lower().replace("-", "_")


def is_legacy_backend_request(value: Any) -> bool:
    normalized = _normalize_backend_token(value)
    return normalized == LEGACY_DEBUG_BACKEND


def normalize_experiment_backend(
    value: Any,
    fallback: str = DEFAULT_EXPERIMENT_BACKEND,
) -> str:
    normalized_fallback = str(fallback or DEFAULT_EXPERIMENT_BACKEND).strip().lower()
    if normalized_fallback not in SUPPORTED_EXPERIMENT_BACKENDS:
        normalized_fallback = DEFAULT_EXPERIMENT_BACKEND

    normalized = _normalize_backend_token(value)
    aliases = {
        "default": DEFAULT_EXPERIMENT_BACKEND,
        "codex_cli": CODEX_BACKEND,
    }
    normalized = aliases.get(normalized, normalized)
    if normalized not in SUPPORTED_EXPERIMENT_BACKENDS:
        return normalized_fallback
    return normalized


def normalize_codex_shadow_mode(value: Any) -> str:
    normalized = str(value or "").strip().lower().replace("-", "_")
    aliases = {
        "": DEFAULT_CODEX_SHADOW_MODE,
        "0": "off",
        "false": "off",
        "disabled": "off",
        "none": "off",
        "on": "codex",
        "1": "codex",
        "true": "codex",
        "enabled": "codex",
        "shadow": "codex",
        "codex_cli": "codex",
    }
    normalized = aliases.get(normalized, normalized)
    if normalized not in SUPPORTED_CODEX_SHADOW_MODES:
        return DEFAULT_CODEX_SHADOW_MODE
    return normalized


def build_experiment_backend_settings(
    *,
    requested_backend: Any = None,
    codex_shadow_mode: Any = None,
    fallback_backend: Any = None,
    codex_backend_available: bool = False,
    legacy_backend_enabled: bool = DEFAULT_LEGACY_BACKEND_ENABLED,
    explicit_legacy_backend_request: bool = False,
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
        else normalize_experiment_backend(requested_backend)
    )
    normalized_fallback_backend = (
        CODEX_BACKEND
        if legacy_backend_fallback_requested
        else normalize_experiment_backend(
            fallback_backend,
            DEFAULT_CODEX_FALLBACK_BACKEND,
        )
    )
    normalized_shadow_mode = normalize_codex_shadow_mode(codex_shadow_mode)
    legacy_backend_enabled_flag = False

    availability = {
        CODEX_BACKEND: bool(codex_backend_available),
    }

    effective_backend = normalized_requested_backend
    fallback_applied = False
    resolution_reason = "requested_backend_available"
    legacy_backend_reason = ""

    if legacy_backend_requested:
        effective_backend = CODEX_BACKEND
        resolution_reason = "legacy_backend_removed_redirected_to_codex"
        legacy_backend_reason = "legacy_backend_removed"
    elif not availability.get(normalized_requested_backend, False):
        resolution_reason = "requested_backend_unavailable_without_fallback"

    shadow_backend_requested = normalized_shadow_mode == CODEX_BACKEND
    shadow_backend_effective = (
        CODEX_BACKEND if shadow_backend_requested and availability.get(CODEX_BACKEND, False) else "off"
    )
    shadow_reason = "shadow_mode_disabled"
    if shadow_backend_requested and shadow_backend_effective == CODEX_BACKEND:
        shadow_reason = "shadow_codex_backend_available"
    elif shadow_backend_requested:
        shadow_reason = "shadow_codex_backend_unavailable"

    return {
        "requested_backend": normalized_requested_backend,
        "effective_backend": effective_backend,
        "fallback_backend": normalized_fallback_backend,
        "fallback_applied": fallback_applied,
        "resolution_reason": resolution_reason,
        "codex_backend_available": bool(codex_backend_available),
        "legacy_backend_requested": legacy_backend_requested,
        "legacy_backend_enabled": legacy_backend_enabled_flag,
        "legacy_backend_active": False,
        "legacy_backend_reason": legacy_backend_reason,
        "explicit_legacy_backend_request": bool(explicit_legacy_backend_request),
        "codex_shadow_mode": normalized_shadow_mode,
        "shadow_backend_effective": shadow_backend_effective,
        "shadow_resolution_reason": shadow_reason,
        "supported_backends": list(PRIMARY_EXPERIMENT_BACKENDS),
        "supported_legacy_backends": list(LEGACY_EXPERIMENT_BACKENDS),
        "supported_shadow_modes": list(SUPPORTED_CODEX_SHADOW_MODES),
    }
