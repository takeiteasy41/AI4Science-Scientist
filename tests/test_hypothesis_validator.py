from agents.hypothesis_validator import HypothesisQualityValidator
from core.settings import HypothesisConfig


def _build_validator_stub():
    validator = object.__new__(HypothesisQualityValidator)
    validator.grade_thresholds = {
        "A": HypothesisConfig.GRADE_A_MIN,
        "B": HypothesisConfig.GRADE_B_MIN,
        "C": HypothesisConfig.GRADE_C_MIN,
        "D": 0.0,
    }
    return validator


def test_structured_validator_penalizes_adjacent_benchmark_and_missing_isolation_controls():
    validator = _build_validator_stub()

    report = validator._parse_structured_evaluation(
        {
            "scores": {
                "specificity": {"score": 8.0, "reason": "clear method"},
                "feasibility": {"score": 8.0, "reason": "feasible"},
                "novelty": {"score": 8.0, "reason": "novel"},
                "measurability": {"score": 8.0, "reason": "measurable"},
                "claim_clarity": {"score": 8.0, "reason": "clear claims"},
            },
            "strengths": ["well scoped"],
            "weaknesses": [],
            "improvement_suggestions": [],
            "quality_flags": {
                "theoretical_empirical_separation": "clear",
                "independent_verifiability": True,
                "falsifiability_present": True,
                "baseline_defined": True,
                "metrics_defined": True,
                "benchmark_hygiene": "reference_only",
                "ablation_isolation": "unclear",
                "data_leakage_controls": "unclear",
                "compute_realism": "unrealistic",
                "adjacent_benchmark_dependency": True,
            },
            "critical_risks": ["adjacent benchmark used as target"],
        }
    )

    assert report.overall_grade == "D"
    assert report.measurability_score < 8.0
    assert report.claim_clarity_score < 8.0
    assert report.feasibility_score < 8.0
    assert "adjacent benchmark used as target" in report.critical_risks
    assert report.quality_flags["benchmark_hygiene"] == "reference_only"
    assert report.quality_flags["ablation_isolation"] == "unclear"


def test_quality_summary_exposes_flags_and_risks():
    validator = _build_validator_stub()

    report = validator._parse_structured_evaluation(
        {
            "scores": {
                "specificity": {"score": 7.0, "reason": "clear enough"},
                "feasibility": {"score": 7.0, "reason": "feasible enough"},
                "novelty": {"score": 7.0, "reason": "novel enough"},
                "measurability": {"score": 7.0, "reason": "measurable enough"},
                "claim_clarity": {"score": 7.0, "reason": "clear enough"},
            },
            "strengths": ["good focus"],
            "weaknesses": ["needs stronger benchmark hygiene"],
            "improvement_suggestions": ["lock the benchmark protocol"],
            "quality_flags": {
                "theoretical_empirical_separation": "clear",
                "independent_verifiability": True,
                "falsifiability_present": True,
                "baseline_defined": True,
                "metrics_defined": True,
                "benchmark_hygiene": "clear",
                "ablation_isolation": "clear",
                "data_leakage_controls": "clear",
                "compute_realism": "realistic",
                "adjacent_benchmark_dependency": False,
            },
            "critical_risks": ["none"],
        }
    )

    summary = report.to_summary_dict()

    assert "quality_flags" in summary
    assert "critical_risks" in summary
    assert summary["quality_flags"]["benchmark_hygiene"] == "clear"
    assert summary["critical_risks"] == ["none"]
