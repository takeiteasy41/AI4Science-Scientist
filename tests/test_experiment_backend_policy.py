from core.experiment_backend_policy import (
    resolve_legacy_backend_fallback_policy,
    resolve_experiment_backend_policy,
)


def test_backend_policy_reports_removed_legacy_backend_fallback_before_authoritative_run():
    policy = resolve_experiment_backend_policy(
        requested_backend="codex",
        fallback_backend="legacy_backend_debug",
        codex_backend_available=False,
        authoritative_run_started=False,
        authoritative_artifact_scope_written=False,
    )

    assert policy["requested_backend"] == "codex"
    assert policy["effective_backend"] == "codex"
    assert policy["authoritative_backend"] == "codex"
    assert policy["fallback_applied"] is False
    assert policy["resolution_reason"] == "requested_backend_unavailable_without_fallback"
    assert policy["fallback_reason"] == "legacy_backend_removed"


def test_backend_policy_does_not_fallback_by_default_when_codex_is_unavailable():
    policy = resolve_experiment_backend_policy(
        requested_backend="codex",
        codex_backend_available=False,
        authoritative_run_started=False,
        authoritative_artifact_scope_written=False,
    )

    assert policy["requested_backend"] == "codex"
    assert policy["effective_backend"] == "codex"
    assert policy["authoritative_backend"] == "codex"
    assert policy["fallback_backend"] == "codex"
    assert policy["fallback_applied"] is False
    assert policy["resolution_reason"] == "requested_backend_unavailable_without_fallback"
    assert policy["fallback_reason"] == "fallback_backend_not_supported"


def test_backend_policy_blocks_fallback_after_authoritative_run_starts():
    policy = resolve_experiment_backend_policy(
        requested_backend="codex",
        fallback_backend="legacy_backend_debug",
        codex_backend_available=False,
        authoritative_run_started=True,
        authoritative_artifact_scope_written=True,
    )

    assert policy["effective_backend"] == "codex"
    assert policy["fallback_applied"] is False
    assert policy["resolution_reason"] == "requested_backend_unavailable_without_fallback"
    assert policy["fallback_reason"] == "fallback_blocked_after_authoritative_run_started"


def test_backend_policy_shadow_mode_requires_explicit_request():
    policy = resolve_experiment_backend_policy(
        requested_backend="codex",
        codex_shadow_mode="codex",
        codex_backend_available=True,
        explicit_shadow_request=False,
    )

    assert policy["effective_backend"] == "codex"
    assert policy["shadow_backend_requested"] is True
    assert policy["shadow_enabled"] is False
    assert policy["shadow_backend_effective"] == "off"
    assert policy["shadow_resolution_reason"] == "explicit_shadow_request_required"


def test_backend_policy_redirects_removed_legacy_backend_requests_to_codex():
    explicit = resolve_experiment_backend_policy(
        requested_backend="legacy_backend_debug",
        codex_backend_available=True,
        explicit_legacy_backend_request=True,
    )
    implicit = resolve_experiment_backend_policy(
        requested_backend="legacy_backend_debug",
        codex_backend_available=True,
    )

    assert explicit["requested_backend"] == "codex"
    assert explicit["effective_backend"] == "codex"
    assert explicit["legacy_backend_requested"] is True
    assert explicit["legacy_backend_enabled"] is False
    assert explicit["legacy_backend_active"] is False
    assert (
        explicit["resolution_reason"]
        == "legacy_backend_removed_redirected_to_codex"
    )
    assert explicit["legacy_backend_reason"] == "legacy_backend_removed"
    assert explicit["supported_legacy_backends"] == []

    assert implicit["requested_backend"] == "codex"
    assert implicit["effective_backend"] == "codex"
    assert implicit["legacy_backend_requested"] is True
    assert implicit["legacy_backend_enabled"] is False
    assert implicit["legacy_backend_active"] is False
    assert (
        implicit["resolution_reason"]
        == "legacy_backend_removed_redirected_to_codex"
    )
    assert implicit["legacy_backend_reason"] == "legacy_backend_removed"
    assert implicit["supported_legacy_backends"] == []


def test_legacy_backend_fallback_policy_is_retired_for_preflight_and_bootstrap_paths():
    preflight = resolve_legacy_backend_fallback_policy(
        requested_backend="codex",
        fallback_backend="legacy_backend_debug",
        codex_backend_available=True,
        preflight_failed=True,
    )
    bootstrap = resolve_legacy_backend_fallback_policy(
        requested_backend="codex",
        fallback_backend="legacy_backend_debug",
        codex_backend_available=True,
        bootstrap_failed=True,
    )

    assert preflight["fallback_allowed"] is False
    assert preflight["fallback_reason"] == "legacy_backend_removed"
    assert bootstrap["fallback_allowed"] is False
    assert bootstrap["fallback_reason"] == "legacy_backend_removed"


def test_backend_policy_exports_only_neutral_resolution_fields():
    payload = resolve_experiment_backend_policy(
        requested_backend="legacy_backend_debug",
        codex_backend_available=True,
        explicit_legacy_backend_request=True,
    )

    assert set(payload.keys()) == {
        "requested_backend",
        "effective_backend",
        "fallback_backend",
        "fallback_applied",
        "resolution_reason",
        "codex_backend_available",
        "legacy_backend_requested",
        "legacy_backend_enabled",
        "legacy_backend_active",
        "legacy_backend_reason",
        "explicit_legacy_backend_request",
        "codex_shadow_mode",
        "shadow_backend_effective",
        "shadow_resolution_reason",
        "shadow_backend_requested",
        "shadow_enabled",
        "explicit_shadow_request",
        "authoritative_backend",
        "authoritative_run_started",
        "authoritative_artifact_scope_written",
        "fallback_reason",
        "default_cutover_ready",
        "default_cutover_reason",
        "supported_backends",
        "supported_legacy_backends",
        "supported_shadow_modes",
    }
