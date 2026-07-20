from workflows.discovery_loop import DiscoveryWorkflow


class _ReportStub:
    def __init__(
        self,
        *,
        overall_grade,
        feasibility_score,
        claim_clarity_score,
        specificity_score=7.0,
        novelty_score=7.0,
        measurability_score=7.0,
    ):
        self.overall_grade = overall_grade
        self.feasibility_score = feasibility_score
        self.claim_clarity_score = claim_clarity_score
        self.specificity_score = specificity_score
        self.novelty_score = novelty_score
        self.measurability_score = measurability_score

    def to_summary_dict(self):
        return {
            "overall_grade": self.overall_grade,
            "scores": {
                "specificity": self.specificity_score,
                "feasibility": self.feasibility_score,
                "novelty": self.novelty_score,
                "measurability": self.measurability_score,
                "claim_clarity": self.claim_clarity_score,
            },
            "strengths": [],
            "weaknesses": [],
            "improvement_suggestions": [],
        }


def _build_workflow_stub():
    workflow = object.__new__(DiscoveryWorkflow)
    workflow.judge = type("JudgeStub", (), {"last_selection_result": {}})()
    return workflow


def test_populate_initial_hypothesis_quality_metrics_records_real_values():
    workflow = _build_workflow_stub()
    metrics = workflow._initialize_hypothesis_stage_metrics()
    metrics["branch_decisions"]["ideation_grounding_rejection_count"] = 2
    metrics["branch_decisions"]["ideation_reflection_rounds_used"] = 3

    workflow._populate_initial_hypothesis_quality_metrics(
        metrics,
        [
            _ReportStub(overall_grade="A", feasibility_score=8.0, claim_clarity_score=7.0),
            _ReportStub(overall_grade="C", feasibility_score=6.0, claim_clarity_score=5.0),
        ],
    )

    assert metrics["quality_metrics"]["initial_candidate_mean_feasibility_score"] == 7.0
    assert metrics["quality_metrics"]["initial_candidate_mean_claim_clarity_score"] == 6.0
    assert metrics["quality_metrics"]["initial_candidate_b_or_better_rate"] == 0.5
    assert metrics["quality_metrics"]["ideation_grounding_rejection_count"] == 2
    assert metrics["quality_metrics"]["ideation_reflection_rounds_used"] == 3
    assert metrics["quality_metrics"]["initial_candidate_needs_refine_rate"] == 0.5


def test_populate_ideation_preaccept_quality_metrics_records_real_values():
    workflow = _build_workflow_stub()
    metrics = workflow._initialize_hypothesis_stage_metrics()
    metrics["branch_decisions"]["ideation_preaccept_candidate_count_checked"] = 3
    metrics["branch_decisions"]["ideation_preaccept_validation_count"] = 4
    metrics["branch_decisions"]["ideation_preaccept_pass_count"] = 2
    metrics["branch_decisions"]["ideation_preaccept_quality_repair_count"] = 1
    metrics["branch_decisions"]["ideation_preaccept_quality_repair_success_count"] = 1
    metrics["branch_decisions"]["ideation_preaccept_quality_rejection_count"] = 1

    workflow._populate_ideation_preaccept_quality_metrics(metrics)

    assert metrics["quality_metrics"]["ideation_preaccept_candidate_count_checked"] == 3
    assert metrics["quality_metrics"]["ideation_preaccept_validation_count"] == 4
    assert metrics["quality_metrics"]["ideation_preaccept_pass_rate"] == 0.667
    assert metrics["quality_metrics"]["ideation_preaccept_rejection_rate"] == 0.333
    assert metrics["quality_metrics"]["ideation_preaccept_quality_repair_count"] == 1
    assert metrics["quality_metrics"]["ideation_preaccept_quality_repair_success_rate"] == 1.0


def test_build_hypothesis_stage_artifacts_includes_stage_metrics_snapshot():
    workflow = _build_workflow_stub()
    stage_metrics = workflow._initialize_hypothesis_stage_metrics()
    stage_metrics["quality_metrics"]["initial_candidate_mean_feasibility_score"] = 7.0
    stage_metrics["branch_decisions"]["ideation_structured_hypothesis_count"] = 2
    stage_metrics["branch_decisions"]["ideation_legacy_supplement_hypothesis_count"] = 1
    stage_metrics["branch_decisions"]["ideation_remaining_deficit_after_structured"] = 1
    stage_metrics["branch_decisions"]["ideation_legacy_supplement_invoked"] = True
    stage_metrics["branch_decisions"]["ideation_legacy_supplement_duplicate_rejection_count"] = 1
    stage_metrics["branch_decisions"]["ideation_final_hypothesis_count"] = 3
    stage_metrics["branch_decisions"]["ideation_final_pool_outcome"] = "full"
    evolution_outcome = workflow._finalize_evolution_outcome(
        workflow._initialize_evolution_outcome("Original hypothesis"),
        verdict="USE_ORIGINAL",
        accepted_source="original",
        accepted_hypothesis="Original hypothesis",
        validation_summary={
            "verdict": "USE_ORIGINAL",
            "issues_resolved": [],
            "issues_remaining": ["Issue A"],
            "regression_risks": [],
            "reasoning": "Second evolution did not pass validation.",
        },
    )

    artifacts = workflow._build_hypothesis_stage_artifacts(
        hypotheses=["Hypothesis text"],
        quality_reports=[
            _ReportStub(overall_grade="B", feasibility_score=7.0, claim_clarity_score=6.5)
        ],
        stage_metrics=stage_metrics,
        evolution_outcome=evolution_outcome,
        hypothesis_stage_brief={
            "goal_frame": {"user_goal": "Improve protein structure prediction"},
            "domain_frame": {"domain_key": "protein_structure"},
        },
    )

    assert "candidates" in artifacts
    assert artifacts["stage_metrics"]["quality_metrics"]["initial_candidate_mean_feasibility_score"] == 7.0
    assert artifacts["stage_metrics"]["branch_decisions"]["ideation_structured_hypothesis_count"] == 2
    assert artifacts["stage_metrics"]["branch_decisions"]["ideation_legacy_supplement_hypothesis_count"] == 1
    assert artifacts["stage_metrics"]["branch_decisions"]["ideation_remaining_deficit_after_structured"] == 1
    assert artifacts["stage_metrics"]["branch_decisions"]["ideation_legacy_supplement_invoked"] is True
    assert artifacts["stage_metrics"]["branch_decisions"]["ideation_legacy_supplement_duplicate_rejection_count"] == 1
    assert artifacts["stage_metrics"]["branch_decisions"]["ideation_final_hypothesis_count"] == 3
    assert artifacts["stage_metrics"]["branch_decisions"]["ideation_final_pool_outcome"] == "full"
    assert artifacts["evolution_outcome"]["finalized"] is True
    assert artifacts["evolution_outcome"]["final_verdict"] == "USE_ORIGINAL"
    assert artifacts["candidates"][0]["overall_grade"] == "B"
    assert artifacts["hypothesis_stage_brief"]["goal_frame"]["user_goal"] == "Improve protein structure prediction"
    assert artifacts["hypothesis_stage_brief"]["domain_frame"]["domain_key"] == "protein_structure"


def test_finalize_evolution_outcome_marks_second_pass_fallback_as_finalized():
    workflow = _build_workflow_stub()
    outcome = workflow._initialize_evolution_outcome("Original hypothesis")
    outcome["initial_evolved_hypothesis"] = "First evolved hypothesis"
    outcome["initial_validation"] = {
        "verdict": "NEEDS_RE-EVOLUTION",
        "issues_resolved": ["Issue 1"],
        "issues_remaining": ["Issue 2"],
        "regression_risks": [],
        "reasoning": "Need another pass.",
    }
    outcome["second_evolution_attempted"] = True
    outcome["second_evolved_hypothesis"] = "Second evolved hypothesis"

    finalized = workflow._finalize_evolution_outcome(
        outcome,
        verdict="USE_ORIGINAL",
        accepted_source="original",
        accepted_hypothesis="Original hypothesis",
        validation_summary={
            "verdict": "NEEDS_RE-EVOLUTION",
            "issues_resolved": ["Issue 1"],
            "issues_remaining": ["Issue 2"],
            "regression_risks": ["Regression A"],
            "reasoning": "Second evolution still failed validation.",
        },
        reasoning="Second evolution still failed validation.",
    )

    assert finalized["finalized"] is True
    assert finalized["final_verdict"] == "USE_ORIGINAL"
    assert finalized["accepted_hypothesis_source"] == "original"
    assert finalized["accepted_hypothesis_text"] == "Original hypothesis"
    assert finalized["issues_remaining"] == ["Issue 2"]
    assert finalized["regression_risks"] == ["Regression A"]


def test_format_evolution_final_decision_uses_finalized_source_and_reasoning():
    workflow = _build_workflow_stub()

    message = workflow._format_evolution_final_decision(
        {
            "final_verdict": "USE_EVOLVED",
            "accepted_hypothesis_source": "second_evolved",
            "reasoning": "All critical issues were resolved.",
        }
    )

    assert "USE_EVOLVED" in message
    assert "accepted second evolved hypothesis" in message
    assert "All critical issues were resolved." in message
