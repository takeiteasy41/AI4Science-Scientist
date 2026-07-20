from core.backend_readiness_registry import BackendReadinessRegistry
from core.experiment_backend_policy import can_promote_codex_to_default


def test_backend_default_promotion_requires_stage1_and_stage2_verified(tmp_path):
    registry = BackendReadinessRegistry(project_root=tmp_path)

    assert can_promote_codex_to_default(readiness_registry=registry) is False

    registry.record_stage_readiness("stage1", verified=True)
    assert can_promote_codex_to_default(readiness_registry=registry) is False

    registry.record_stage_readiness("stage2", verified=True)
    assert can_promote_codex_to_default(readiness_registry=registry) is True


def test_backend_default_promotion_can_use_payload_without_registry():
    payload = {
        "backend": "codex_cli",
        "stages": {
            "stage1_basic_validation": {"verified": True, "details": {}},
            "stage2_real_dataset_validation": {"verified": True, "details": {}},
        },
    }

    assert can_promote_codex_to_default(readiness_payload=payload) is True

