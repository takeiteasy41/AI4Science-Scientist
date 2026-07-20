from core.settings import ExperimentConfig


def test_experiment_config_exposes_neutral_experiment_settings_surface():
    assert isinstance(ExperimentConfig.LEGACY_BACKEND_ENABLED, bool)
    assert isinstance(ExperimentConfig.EXPERIMENT_DATASET_POLICY, str)
    assert isinstance(ExperimentConfig.EXPERIMENT_START_STAGE, str)
    assert isinstance(ExperimentConfig.EXPERIMENT_GPU_MODE, str)
    assert isinstance(ExperimentConfig.EXPERIMENT_PAPER_ENTRY_POLICY, str)


def test_experiment_config_runtime_surface_uses_neutral_names():
    assert isinstance(ExperimentConfig.CODEX_EXECUTION_MODE, str)
    assert isinstance(ExperimentConfig.LEGACY_BACKEND_ENABLED, bool)
