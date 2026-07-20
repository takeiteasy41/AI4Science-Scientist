from agents.benchmark_context_builder import build_literature_benchmark_context


def test_hypothesis_constrains_protocol_before_bundle_resolution():
    literature_review = (
        "Recent literature summaries emphasize monomer structure prediction on CAMEO "
        "and often report TM-score as the main metric."
    )
    hypothesis = (
        "Zero-shot prediction of alternative monomer conformations via a K-mode ensemble "
        "structure head with permutation-invariant set matching. Success is defined by "
        "best-of-K recovery and coverage of observed conformer sets."
    )

    def provider(protocol):
        if protocol["task"] != "multi_state_structure_prediction":
            return []
        if protocol["dataset_or_benchmark"] != "apo_holo_paired_set":
            return []
        if protocol["metric"] != "rmsd_mean":
            return []
        return [
            {
                "model_name": "Aligned Multi-State Baseline",
                "score": 1.91,
                "metric": "rmsd_mean",
                "dataset": "apo_holo_paired_set",
                "split": "test",
                "source_url": "https://www.wizwand.com/sota/mock-multi-state-protein-structure",
                "raw_evidence_excerpt": "best-of-K RMSD on apo/holo paired conformer set",
                "comparability": "exact",
                "confidence": "high",
            }
        ]

    context = build_literature_benchmark_context(
        user_goal="Improve protein structure prediction quality.",
        domain="protein_structure",
        literature_review=literature_review,
        extraction_db={},
        hypothesis=hypothesis,
        structured_leaderboard_candidate_provider=provider,
    )

    protocol = context["benchmark_protocol"]
    bundle = context["benchmark_evidence_bundle"]

    assert protocol["task"] == "multi_state_structure_prediction"
    assert protocol["output_type"] == "ensemble_best_of_k"
    assert protocol["dataset_or_benchmark"] == "apo_holo_paired_set"
    assert protocol["metric"] == "rmsd_mean"
    assert bundle["protocol"]["task"] == "multi_state_structure_prediction"
    assert bundle["protocol"]["dataset_or_benchmark"] == "apo_holo_paired_set"
    assert bundle["protocol"]["metric"] == "rmsd_mean"
    assert bundle["resolution_status"] in {"resolved", "fallback"}
    assert bundle["selected_target"]["model_name"] == "Aligned Multi-State Baseline"


def test_hypothesis_locked_multistate_protocol_does_not_fall_back_to_single_state():
    literature_review = (
        "Recent literature summaries emphasize monomer structure prediction on CAMEO "
        "and often report TM-score as the main metric."
    )
    hypothesis = (
        "Predict alternative monomer conformations with a K-mode ensemble head, "
        "permutation-invariant set matching, and coverage-oriented best-of-K evaluation."
    )

    def provider(protocol):
        if protocol["task"] != "single_state_structure_prediction":
            return []
        return [
            {
                "model_name": "Single-State Baseline",
                "score": 0.82,
                "metric": "tm_score",
                "dataset": "cameo",
                "split": "test",
                "source_url": "https://www.wizwand.com/sota/mock-single-state-protein-structure",
                "raw_evidence_excerpt": "TM-score on CAMEO",
                "comparability": "exact",
                "confidence": "high",
            }
        ]

    context = build_literature_benchmark_context(
        user_goal="Improve protein structure prediction quality.",
        domain="protein_structure",
        literature_review=literature_review,
        extraction_db={},
        hypothesis=hypothesis,
        structured_leaderboard_candidate_provider=provider,
    )

    protocol = context["benchmark_protocol"]
    bundle = context["benchmark_evidence_bundle"]

    assert protocol["task"] == "multi_state_structure_prediction"
    assert protocol["output_type"] == "ensemble_best_of_k"
    assert protocol["dataset_or_benchmark"] == "apo_holo_paired_set"
    assert protocol["metric"] == "rmsd_mean"
    assert bundle["protocol"]["task"] == "multi_state_structure_prediction"
    assert bundle["resolution_status"] == "unresolved"


def test_non_protein_domain_does_not_trigger_protein_multistate_lock():
    literature_review = (
        "Recent climate forecasting literature centers WeatherBench evaluation and "
        "reports RMSE as the main metric for medium-range weather forecasting."
    )
    hypothesis = (
        "Use best-of-K stochastic forecast heads with coverage-aware calibration to "
        "improve uncertainty handling for WeatherBench weather forecasting."
    )

    def provider(protocol):
        if protocol["task"] != "weather_forecasting":
            return []
        if protocol["dataset_or_benchmark"] != "weatherbench":
            return []
        if protocol["metric"] != "rmse":
            return []
        return [
            {
                "model_name": "WeatherBench Baseline",
                "score": 0.41,
                "metric": "rmse",
                "dataset": "weatherbench",
                "split": "test",
                "source_url": "https://www.wizwand.com/sota/mock-weatherbench-forecasting",
                "raw_evidence_excerpt": "RMSE on WeatherBench medium-range forecasting",
                "comparability": "exact",
                "confidence": "high",
            }
        ]

    context = build_literature_benchmark_context(
        user_goal="Improve climate modeling weather forecasting accuracy.",
        domain="climate_modeling",
        literature_review=literature_review,
        extraction_db={},
        hypothesis=hypothesis,
        structured_leaderboard_candidate_provider=provider,
    )

    protocol = context["benchmark_protocol"]
    bundle = context["benchmark_evidence_bundle"]

    assert protocol["task"] == "weather_forecasting"
    assert protocol["output_type"] == "spatiotemporal_forecast"
    assert protocol["dataset_or_benchmark"] == "weatherbench"
    assert protocol["metric"] == "rmse"
    assert bundle["protocol"]["task"] == "weather_forecasting"
    assert bundle["protocol"]["dataset_or_benchmark"] == "weatherbench"
    assert bundle["protocol"]["metric"] == "rmse"
    assert bundle["resolution_status"] in {"resolved", "fallback"}
    assert bundle["selected_target"]["model_name"] == "WeatherBench Baseline"
