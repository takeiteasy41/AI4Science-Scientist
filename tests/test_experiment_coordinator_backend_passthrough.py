from __future__ import annotations

from typing import Any

from agents.experiment_coordinator import ExperimentCoordinator


class _FakeExperimentAgent:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def run_full_pipeline(
        self,
        hypothesis: str,
        domain: str = "protein_structure",
        user_goal: str = "",
        skip_execution: bool = False,
        approval_callback=None,
        resume_from: str | None = None,
        start_stage: str | None = None,
        sandbox_mode: str = "new",
        stage_policy: dict[str, Any] | None = None,
        follow_up_context: dict[str, Any] | None = None,
        benchmark_evidence_bundle: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload = {
            "hypothesis": hypothesis,
            "domain": domain,
            "user_goal": user_goal,
            "skip_execution": skip_execution,
            "approval_callback": approval_callback,
            "resume_from": resume_from,
            "start_stage": start_stage,
            "sandbox_mode": sandbox_mode,
            "stage_policy": stage_policy,
            "follow_up_context": follow_up_context,
            "benchmark_evidence_bundle": benchmark_evidence_bundle,
        }
        self.calls.append(payload)
        return {"experiment_backend": "fake", "received": payload}


class _FakeStageLoopExperimentAgent(_FakeExperimentAgent):
    def __init__(self) -> None:
        super().__init__()
        self.stage_loop_calls: list[dict[str, Any]] = []

    def run_stage_loop(
        self,
        hypothesis: str,
        domain: str = "protein_structure",
        user_goal: str = "",
        skip_execution: bool = False,
        approval_callback=None,
        resume_from: str | None = None,
        start_stage: str | None = None,
        sandbox_mode: str = "new",
        stage_policy: dict[str, Any] | None = None,
        follow_up_context: dict[str, Any] | None = None,
        benchmark_evidence_bundle: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload = {
            "hypothesis": hypothesis,
            "domain": domain,
            "user_goal": user_goal,
            "skip_execution": skip_execution,
            "approval_callback": approval_callback,
            "resume_from": resume_from,
            "start_stage": start_stage,
            "sandbox_mode": sandbox_mode,
            "stage_policy": stage_policy,
            "follow_up_context": follow_up_context,
            "benchmark_evidence_bundle": benchmark_evidence_bundle,
        }
        self.stage_loop_calls.append(payload)
        return {
            "experiment_backend": "fake",
            "received": payload,
            "stage_loop": {"mode": "single_stage"},
        }


class _FakeBackendFactory:
    def __init__(self, agent: _FakeExperimentAgent) -> None:
        self.agent = agent
        self.calls: list[dict[str, Any]] = []
        self.last_resolution = {
            "requested_backend": "codex",
            "effective_backend": "codex",
            "fallback_backend": "codex",
            "fallback_applied": False,
            "resolution_reason": "requested_backend_available",
            "codex_backend_available": True,
            "legacy_backend_requested": False,
            "legacy_backend_enabled": False,
            "legacy_backend_active": False,
            "legacy_backend_reason": "",
            "codex_shadow_mode": "off",
            "shadow_backend_effective": "off",
            "shadow_resolution_reason": "shadow_mode_disabled",
            "supported_backends": ["codex"],
            "supported_legacy_backends": [],
            "supported_shadow_modes": ["off", "codex"],
        }

    def build(self, *, backend=None, codex_shadow_mode=None, fallback_backend=None):
        self.calls.append(
            {
                "backend": backend,
                "codex_shadow_mode": codex_shadow_mode,
                "fallback_backend": fallback_backend,
            }
        )
        return self.agent


def test_experiment_coordinator_uses_backend_factory_when_agent_not_injected():
    fake_agent = _FakeExperimentAgent()
    fake_factory = _FakeBackendFactory(fake_agent)

    coordinator = ExperimentCoordinator(
        experiment_backend="codex",
        backend_factory=fake_factory,
    )

    assert coordinator.experiment_agent is fake_agent
    assert fake_factory.calls == [
        {
            "backend": "codex",
            "codex_shadow_mode": None,
            "fallback_backend": None,
        }
    ]
    assert coordinator.backend_resolution["effective_backend"] == "codex"
    assert coordinator.backend_resolution["fallback_applied"] is False
    assert coordinator.backend_resolution["supported_legacy_backends"] == []


def test_experiment_coordinator_run_full_pipeline_passthrough_with_injected_agent():
    fake_agent = _FakeExperimentAgent()
    coordinator = ExperimentCoordinator(experiment_agent=fake_agent)

    result = coordinator.run_full_pipeline(
        hypothesis="test hypothesis",
        domain="materials",
        user_goal="validate",
        skip_execution=True,
        resume_from="run-1",
        start_stage="stage2_real_dataset_validation",
        sandbox_mode="reuse",
        stage_policy={"stage_sequence": ["stage1_basic_validation"]},
        follow_up_context={"note": "follow-up"},
        benchmark_evidence_bundle={"benchmark": "bundle"},
    )

    assert result["experiment_backend"] == "fake"
    assert "shadow_runs" not in result
    assert fake_agent.calls == [
        {
            "hypothesis": "test hypothesis",
            "domain": "materials",
            "user_goal": "validate",
            "skip_execution": True,
            "approval_callback": None,
            "resume_from": "run-1",
            "start_stage": "stage2_real_dataset_validation",
            "sandbox_mode": "reuse",
            "stage_policy": {"stage_sequence": ["stage1_basic_validation"]},
            "follow_up_context": {"note": "follow-up"},
            "benchmark_evidence_bundle": {"benchmark": "bundle"},
        }
    ]
    assert (
        coordinator.backend_resolution["resolution_reason"]
        == "explicit_experiment_agent_injected"
    )


def test_experiment_coordinator_prefers_run_stage_loop_when_backend_supports_it():
    fake_agent = _FakeStageLoopExperimentAgent()
    coordinator = ExperimentCoordinator(experiment_agent=fake_agent)

    result = coordinator.run_full_pipeline(
        hypothesis="test hypothesis",
        domain="materials",
        user_goal="validate",
        skip_execution=False,
        start_stage="stage1_basic_validation",
        stage_policy={"codex_stage_loop_mode": "host_auto_transition"},
    )

    assert result["experiment_backend"] == "fake"
    assert result["stage_loop"]["mode"] == "single_stage"
    assert fake_agent.calls == []
    assert fake_agent.stage_loop_calls == [
        {
            "hypothesis": "test hypothesis",
            "domain": "materials",
            "user_goal": "validate",
            "skip_execution": False,
            "approval_callback": None,
            "resume_from": None,
            "start_stage": "stage1_basic_validation",
            "sandbox_mode": "new",
            "stage_policy": {"codex_stage_loop_mode": "host_auto_transition"},
            "follow_up_context": None,
            "benchmark_evidence_bundle": None,
        }
    ]
