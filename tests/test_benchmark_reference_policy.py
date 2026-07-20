from agents.experiment_objective import ExperimentObjectiveAgent


def _build_objective_agent_stub():
    return object.__new__(ExperimentObjectiveAgent)


def test_adjacent_benchmark_reference_does_not_become_beat_sota_threshold():
    agent = _build_objective_agent_stub()

    objective = agent.infer_objective(
        user_goal="Beat the current SOTA for multi-state protein structure prediction.",
        hypothesis="A multi-state ensemble predictor should outperform the current SOTA.",
        domain="protein_structure",
        sota_context={
            "resolution_status": "fallback",
            "resolution_reason": "adjacent_reference_match",
            "selected_target": {
                "model_name": "BioEmu",
                "score": 0.58,
                "metric": "rmsd_mean",
                "dataset": "md_cath_320k_1_0_500_conformations",
                "source_type": "structured_leaderboard",
                "source_url": "https://www.wizwand.com/sota/mock",
                "comparability": "adjacent",
                "confidence": "medium",
            },
        },
    )

    assert objective["objective_type"] == "beat_sota"
    assert objective["baseline_target"] == {}
    assert objective["requires_sota_baseline"] is True
    assert objective["target_value"] is None


def test_exact_resolved_benchmark_reference_can_become_beat_sota_threshold():
    agent = _build_objective_agent_stub()

    objective = agent.infer_objective(
        user_goal="Beat the current SOTA for multi-state protein structure prediction.",
        hypothesis="A multi-state ensemble predictor should outperform the current SOTA.",
        domain="protein_structure",
        sota_context={
            "resolution_status": "resolved",
            "resolution_reason": "official_benchmark_match",
            "selected_target": {
                "model_name": "Aligned Baseline",
                "score": 1.91,
                "metric": "rmsd_mean",
                "dataset": "apo_holo_paired_set",
                "source_type": "official_benchmark",
                "source_url": "https://example.com/leaderboard",
                "comparability": "exact",
                "confidence": "high",
            },
        },
    )

    assert objective["objective_type"] == "beat_sota"
    assert objective["baseline_target"]["value"] == 1.91
    assert objective["requires_sota_baseline"] is False
    assert objective["target_value"] == 1.91
