from agents.experiment_backend_factory import ExperimentBackendFactory
from agents.codex_experiment_agent import CodexExperimentAgent
from core.experiment_backend_config import (
    CODEX_BACKEND,
    LEGACY_DEBUG_BACKEND,
    build_experiment_backend_settings,
    is_legacy_backend_request,
    normalize_codex_shadow_mode,
    normalize_experiment_backend,
)
import core.experiment_backend_config as experiment_backend_config
from core.settings import ExperimentConfig


def test_normalize_experiment_backend_defaults_to_codex():
    assert normalize_experiment_backend("") == CODEX_BACKEND
    assert normalize_experiment_backend("default") == CODEX_BACKEND
    assert normalize_experiment_backend("codex_cli") == CODEX_BACKEND
    assert normalize_experiment_backend(LEGACY_DEBUG_BACKEND) == CODEX_BACKEND
    assert normalize_experiment_backend("unknown") == CODEX_BACKEND


def test_normalize_codex_shadow_mode_defaults_to_off():
    assert normalize_codex_shadow_mode("") == "off"
    assert normalize_codex_shadow_mode("false") == "off"
    assert normalize_codex_shadow_mode("enabled") == CODEX_BACKEND
    assert normalize_codex_shadow_mode("shadow") == CODEX_BACKEND
    assert normalize_codex_shadow_mode("unknown") == "off"


def test_backend_settings_report_removed_legacy_backend_fallback_when_codex_is_unavailable():
    resolved = build_experiment_backend_settings(
        requested_backend=CODEX_BACKEND,
        codex_shadow_mode="off",
        fallback_backend=LEGACY_DEBUG_BACKEND,
        codex_backend_available=False,
    )

    assert resolved["requested_backend"] == CODEX_BACKEND
    assert resolved["effective_backend"] == CODEX_BACKEND
    assert resolved["fallback_applied"] is False
    assert resolved["resolution_reason"] == "requested_backend_unavailable_without_fallback"


def test_backend_settings_do_not_fallback_by_default_when_codex_is_unavailable():
    resolved = build_experiment_backend_settings(
        requested_backend=CODEX_BACKEND,
        codex_shadow_mode="off",
        codex_backend_available=False,
    )

    assert resolved["requested_backend"] == CODEX_BACKEND
    assert resolved["effective_backend"] == CODEX_BACKEND
    assert resolved["fallback_backend"] == CODEX_BACKEND
    assert resolved["fallback_applied"] is False
    assert resolved["resolution_reason"] == "requested_backend_unavailable_without_fallback"


def test_experiment_backend_factory_defaults_to_codex(monkeypatch):
    monkeypatch.setattr(ExperimentConfig, "EXPERIMENT_BACKEND", CODEX_BACKEND)
    monkeypatch.setattr(ExperimentConfig, "CODEX_BACKEND_ENABLED", True)
    factory = ExperimentBackendFactory()

    agent = factory.build()

    assert isinstance(agent, CodexExperimentAgent)
    assert factory.last_resolution["effective_backend"] == CODEX_BACKEND
    assert factory.last_resolution["requested_backend"] == CODEX_BACKEND


def test_experiment_backend_factory_redirects_ordinary_legacy_backend_selection_even_when_legacy_is_enabled(
    monkeypatch,
):
    monkeypatch.setattr(ExperimentConfig, "CODEX_BACKEND_ENABLED", True)
    monkeypatch.setattr(ExperimentConfig, "LEGACY_BACKEND_ENABLED", True)
    factory = ExperimentBackendFactory()

    agent = factory.build(backend=LEGACY_DEBUG_BACKEND)

    assert isinstance(agent, CodexExperimentAgent)
    assert factory.last_resolution["requested_backend"] == CODEX_BACKEND
    assert factory.last_resolution["effective_backend"] == CODEX_BACKEND
    assert factory.last_resolution["fallback_applied"] is False
    assert factory.last_resolution["legacy_backend_active"] is False
    assert (
        factory.last_resolution["resolution_reason"]
        == "legacy_backend_removed_redirected_to_codex"
    )
    assert factory.last_resolution["supported_legacy_backends"] == []


def test_experiment_backend_factory_redirects_explicit_legacy_backend_selection_when_legacy_disabled(
    monkeypatch,
):
    monkeypatch.setattr(ExperimentConfig, "CODEX_BACKEND_ENABLED", True)
    monkeypatch.setattr(ExperimentConfig, "LEGACY_BACKEND_ENABLED", False)
    factory = ExperimentBackendFactory()

    agent = factory.build(backend=LEGACY_DEBUG_BACKEND)

    assert isinstance(agent, CodexExperimentAgent)
    assert factory.last_resolution["requested_backend"] == CODEX_BACKEND
    assert factory.last_resolution["effective_backend"] == CODEX_BACKEND
    assert factory.last_resolution["fallback_applied"] is False
    assert factory.last_resolution["legacy_backend_active"] is False
    assert (
        factory.last_resolution["resolution_reason"]
        == "legacy_backend_removed_redirected_to_codex"
    )


def test_experiment_backend_factory_redirects_removed_legacy_backend_request_to_codex(
    monkeypatch,
):
    monkeypatch.setattr(ExperimentConfig, "CODEX_BACKEND_ENABLED", True)
    factory = ExperimentBackendFactory()

    agent = factory.build(
        backend=LEGACY_DEBUG_BACKEND,
        explicit_legacy_backend_request=True,
    )

    assert isinstance(agent, CodexExperimentAgent)
    assert factory.last_resolution["requested_backend"] == CODEX_BACKEND
    assert factory.last_resolution["effective_backend"] == CODEX_BACKEND
    assert factory.last_resolution["legacy_backend_requested"] is True
    assert factory.last_resolution["legacy_backend_active"] is False
    assert (
        factory.last_resolution["resolution_reason"]
        == "legacy_backend_removed_redirected_to_codex"
    )
    assert factory.last_resolution["supported_legacy_backends"] == []


def test_experiment_backend_factory_keeps_codex_when_unavailable_and_no_fallback(monkeypatch):
    monkeypatch.setattr(ExperimentConfig, "CODEX_BACKEND_ENABLED", False)
    factory = ExperimentBackendFactory()

    agent = factory.build(backend=CODEX_BACKEND)

    assert isinstance(agent, CodexExperimentAgent)
    assert factory.last_resolution["requested_backend"] == CODEX_BACKEND
    assert factory.last_resolution["effective_backend"] == CODEX_BACKEND
    assert factory.last_resolution["fallback_applied"] is False
    assert (
        factory.last_resolution["resolution_reason"]
        == "requested_backend_unavailable_without_fallback"
    )


def test_experiment_backend_factory_returns_codex_agent_when_enabled(monkeypatch):
    monkeypatch.setattr(ExperimentConfig, "CODEX_BACKEND_ENABLED", True)
    factory = ExperimentBackendFactory()

    agent = factory.build(backend=CODEX_BACKEND)

    assert isinstance(agent, CodexExperimentAgent)
    assert factory.last_resolution["requested_backend"] == CODEX_BACKEND
    assert factory.last_resolution["effective_backend"] == CODEX_BACKEND
    assert factory.last_resolution["fallback_applied"] is False


def test_backend_config_surface_is_neutral_only():
    assert LEGACY_DEBUG_BACKEND == "legacy_backend_debug"
    assert is_legacy_backend_request(LEGACY_DEBUG_BACKEND) is True
    assert is_legacy_backend_request("removed_backend_alias") is False
    exported_names = set(dir(experiment_backend_config))
    assert {"CODEX_BACKEND", "LEGACY_DEBUG_BACKEND"} <= exported_names
