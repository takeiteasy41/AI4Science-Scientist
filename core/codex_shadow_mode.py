from __future__ import annotations

from typing import Any

from core.experiment_backend_config import (
    CODEX_BACKEND,
    DEFAULT_CODEX_SHADOW_MODE,
    normalize_codex_shadow_mode as normalize_codex_shadow_mode_value,
)


SHADOW_MODE_DISABLED = "shadow_mode_disabled"
SHADOW_MODE_EXPLICIT_REQUEST_REQUIRED = "explicit_shadow_request_required"
SHADOW_MODE_BACKEND_UNAVAILABLE = "shadow_codex_backend_unavailable"
SHADOW_MODE_ENABLED = "shadow_codex_backend_enabled"


def normalize_codex_shadow_mode(value: Any) -> str:
    return normalize_codex_shadow_mode_value(value)


def shadow_mode_enabled(value: Any) -> bool:
    return normalize_codex_shadow_mode(value) == CODEX_BACKEND


def build_codex_shadow_policy(
    *,
    codex_shadow_mode: Any = None,
    codex_backend_available: bool = False,
    explicit_shadow_request: bool = False,
) -> dict[str, Any]:
    normalized_mode = normalize_codex_shadow_mode(
        DEFAULT_CODEX_SHADOW_MODE if codex_shadow_mode is None else codex_shadow_mode
    )
    shadow_requested = normalized_mode == CODEX_BACKEND
    shadow_effective = "off"
    shadow_enabled_flag = False
    reason = SHADOW_MODE_DISABLED

    if shadow_requested and not explicit_shadow_request:
        reason = SHADOW_MODE_EXPLICIT_REQUEST_REQUIRED
    elif shadow_requested and not bool(codex_backend_available):
        reason = SHADOW_MODE_BACKEND_UNAVAILABLE
    elif shadow_requested:
        shadow_effective = CODEX_BACKEND
        shadow_enabled_flag = True
        reason = SHADOW_MODE_ENABLED

    return {
        "codex_shadow_mode": normalized_mode,
        "shadow_backend_requested": shadow_requested,
        "explicit_shadow_request": bool(explicit_shadow_request),
        "shadow_backend_effective": shadow_effective,
        "shadow_enabled": shadow_enabled_flag,
        "shadow_resolution_reason": reason,
        "codex_backend_available": bool(codex_backend_available),
    }

