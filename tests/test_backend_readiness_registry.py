from core.backend_readiness_registry import (
    BackendReadinessRegistry,
    build_backend_readiness_path,
)


def test_backend_readiness_path_defaults_under_experiment_results(tmp_path):
    path = build_backend_readiness_path(project_root=tmp_path)

    assert path == (
        tmp_path
        / "experiment_results"
        / "backend_readiness"
        / "codex_cli_stage_readiness.json"
    )


def test_backend_readiness_registry_records_stage_entries(tmp_path):
    registry = BackendReadinessRegistry(project_root=tmp_path)

    payload = registry.record_stage_readiness(
        "stage1",
        verified=True,
        details={"note": "stage1 ready"},
    )

    assert payload["stages"]["stage1_basic_validation"]["verified"] is True
    assert (
        payload["stages"]["stage1_basic_validation"]["details"]["note"]
        == "stage1 ready"
    )
    assert payload["promotion_ready"] is False

    reloaded = registry.read()
    assert reloaded == payload


def test_backend_readiness_registry_requires_stage1_and_stage2_for_promotion(tmp_path):
    registry = BackendReadinessRegistry(project_root=tmp_path)

    registry.record_stage_readiness("stage1_basic_validation", verified=True)
    assert registry.can_promote_codex_to_default() is False

    registry.record_stage_readiness("stage2", verified=True)
    assert registry.can_promote_codex_to_default() is True


def test_backend_readiness_registry_preserves_extended_details_through_normalization(
    tmp_path,
):
    registry = BackendReadinessRegistry(project_root=tmp_path)
    details = {
        "source": "codex_stage_validation_run",
        "run_id": "exp-1__stage1__abc123",
        "artifact_scope_id": "exp-1__scope",
        "host_status_path": "/tmp/host_run_status.json",
        "failure_type": "",
        "status_bucket": "ready",
        "artifact_validation_ready": True,
    }

    payload = registry.write(
        {
            "backend": "codex_cli",
            "promotion_ready": True,
            "stages": {
                "stage1": {
                    "verified": True,
                    "details": details,
                }
            },
        }
    )

    stage_entry = payload["stages"]["stage1_basic_validation"]
    assert stage_entry["verified"] is True
    assert stage_entry["details"] == details
    assert payload["promotion_ready"] is False

    reloaded = registry.read()
    assert reloaded == payload
