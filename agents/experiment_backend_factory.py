from __future__ import annotations

from typing import Any, Optional, Protocol, runtime_checkable

from core.experiment_backend_config import (
    CODEX_BACKEND,
)
from core.experiment_backend_policy import resolve_experiment_backend_policy
from core.settings import ExperimentConfig


@runtime_checkable
class ExperimentAgentProtocol(Protocol):
    def run_stage_loop(
        self,
        hypothesis: str,
        domain: str = "protein_structure",
        user_goal: str = "",
        skip_execution: bool = False,
        approval_callback: Optional[Any] = None,
        resume_from: Optional[str] = None,
        start_stage: Optional[str] = None,
        sandbox_mode: str = "new",
        stage_policy: Optional[dict[str, Any]] = None,
        follow_up_context: Optional[dict[str, Any]] = None,
        benchmark_evidence_bundle: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        ...

    def run_full_pipeline(
        self,
        hypothesis: str,
        domain: str = "protein_structure",
        user_goal: str = "",
        skip_execution: bool = False,
        approval_callback: Optional[Any] = None,
        resume_from: Optional[str] = None,
        start_stage: Optional[str] = None,
        sandbox_mode: str = "new",
        stage_policy: Optional[dict[str, Any]] = None,
        follow_up_context: Optional[dict[str, Any]] = None,
        benchmark_evidence_bundle: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        ...


class ExperimentBackendFactory:
    def __init__(self) -> None:
        self.last_resolution: dict[str, Any] = {}

    def build_resolution(
        self,
        *,
        backend: Any = None,
        codex_shadow_mode: Any = None,
        fallback_backend: Any = None,
        explicit_legacy_backend_request: bool = False,
        explicit_shadow_request: bool = False,
    ) -> dict[str, Any]:
        resolution = resolve_experiment_backend_policy(
            requested_backend=(
                backend
                if backend is not None
                else ExperimentConfig.EXPERIMENT_BACKEND
            ),
            codex_shadow_mode=(
                codex_shadow_mode
                if codex_shadow_mode is not None
                else ExperimentConfig.CODEX_SHADOW_MODE
            ),
            fallback_backend=(
                fallback_backend
                if fallback_backend is not None
                else ExperimentConfig.CODEX_FALLBACK_BACKEND
            ),
            codex_backend_available=self._codex_backend_available(),
            legacy_backend_enabled=ExperimentConfig.LEGACY_BACKEND_ENABLED,
            explicit_legacy_backend_request=bool(
                explicit_legacy_backend_request
            ),
            explicit_shadow_request=explicit_shadow_request,
        )
        self.last_resolution = dict(resolution)
        return dict(resolution)

    def build(
        self,
        *,
        backend: Any = None,
        codex_shadow_mode: Any = None,
        fallback_backend: Any = None,
        explicit_legacy_backend_request: bool = False,
        explicit_shadow_request: bool = False,
    ) -> ExperimentAgentProtocol:
        resolution = self.build_resolution(
            backend=backend,
            codex_shadow_mode=codex_shadow_mode,
            fallback_backend=fallback_backend,
            explicit_legacy_backend_request=explicit_legacy_backend_request,
            explicit_shadow_request=explicit_shadow_request,
        )
        effective_backend = str(resolution.get("effective_backend", "") or "").strip()
        if effective_backend == CODEX_BACKEND:
            from agents.codex_experiment_agent import CodexExperimentAgent

            return CodexExperimentAgent()
        raise ValueError(
            f"Unsupported experiment backend resolution: {effective_backend or 'unknown'}"
        )

    @staticmethod
    def _codex_backend_available() -> bool:
        return bool(ExperimentConfig.CODEX_BACKEND_ENABLED)
