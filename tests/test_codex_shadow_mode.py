from core.codex_shadow_mode import (
    SHADOW_MODE_BACKEND_UNAVAILABLE,
    SHADOW_MODE_ENABLED,
    SHADOW_MODE_EXPLICIT_REQUEST_REQUIRED,
    SHADOW_MODE_DISABLED,
    build_codex_shadow_policy,
    normalize_codex_shadow_mode,
    shadow_mode_enabled,
)


def test_codex_shadow_mode_normalization_and_enabled_flag():
    assert normalize_codex_shadow_mode("") == "off"
    assert normalize_codex_shadow_mode("enabled") == "codex"
    assert shadow_mode_enabled("shadow") is True
    assert shadow_mode_enabled("off") is False


def test_codex_shadow_policy_requires_explicit_request():
    policy = build_codex_shadow_policy(
        codex_shadow_mode="codex",
        codex_backend_available=True,
        explicit_shadow_request=False,
    )

    assert policy["shadow_backend_requested"] is True
    assert policy["shadow_enabled"] is False
    assert policy["shadow_backend_effective"] == "off"
    assert policy["shadow_resolution_reason"] == SHADOW_MODE_EXPLICIT_REQUEST_REQUIRED


def test_codex_shadow_policy_enables_only_when_available_and_explicit():
    enabled = build_codex_shadow_policy(
        codex_shadow_mode="codex",
        codex_backend_available=True,
        explicit_shadow_request=True,
    )
    unavailable = build_codex_shadow_policy(
        codex_shadow_mode="codex",
        codex_backend_available=False,
        explicit_shadow_request=True,
    )
    disabled = build_codex_shadow_policy(
        codex_shadow_mode="off",
        codex_backend_available=True,
        explicit_shadow_request=True,
    )

    assert enabled["shadow_enabled"] is True
    assert enabled["shadow_backend_effective"] == "codex"
    assert enabled["shadow_resolution_reason"] == SHADOW_MODE_ENABLED

    assert unavailable["shadow_enabled"] is False
    assert unavailable["shadow_resolution_reason"] == SHADOW_MODE_BACKEND_UNAVAILABLE

    assert disabled["shadow_enabled"] is False
    assert disabled["shadow_resolution_reason"] == SHADOW_MODE_DISABLED

