import re
from copy import deepcopy

from core.settings import HypothesisConfig
from workflows.discovery_loop import DiscoveryWorkflow


def _structured_draft(title, mechanism_tag):
    return {
        "title": title,
        "short_hypothesis": f"{title} improves the baseline through a concrete {mechanism_tag} mechanism.",
        "primary_baseline": "ESMFold",
        "implementation_diff": [
            f"Add a {mechanism_tag} module to the baseline.",
            "Keep the MVP limited to one narrow benchmark slice.",
        ],
        "mechanism_tags": [mechanism_tag, "adapter"],
        "related_work_boundary": f"Nearest work uses adjacent retrieval-style ideas, but {title} keeps the claim narrow and benchmark-grounded.",
        "falsifiability_test": "If the modified baseline does not beat the named baseline under matched compute, the claim is false.",
        "compute_budget_risk": "The auxiliary module may increase runtime modestly.",
        "mvp_scope": "Train only the lightweight added module on a public benchmark subset.",
        "benchmark_plan": {
            "task": "multi_state_structure_prediction",
            "dataset_or_benchmark": "apo_holo_paired_set",
            "metric": "rmsd_mean",
        },
    }


def _data_input_structured_draft(title, mechanism_tag="state token"):
    draft = _structured_draft(title, mechanism_tag)
    draft["mechanism_tags"] = [mechanism_tag, "adapter"]
    draft["implementation_diff"] = [
        f"Inject a {mechanism_tag} pairing stage into the input preprocessing path.",
        "Keep the backbone unchanged and the scope narrow.",
    ]
    return draft


def _incomplete_structured_draft(title, mechanism_tag):
    draft = _structured_draft(title, mechanism_tag)
    draft["benchmark_plan"] = {
        "task": "multi_state_structure_prediction",
        "dataset_or_benchmark": "",
        "metric": "",
    }
    return draft


def _markdown_for_title(title):
    return f"""
**Core Innovation**: {title} introduces a narrow mechanism-level extension.

**Innovation Components** (MUST be independently verifiable):
- Component A: Add one concrete module. - [EMPIRICAL] - Compare against ESMFold.

**Specific Method**:
- Architecture: Extend ESMFold with one small module.
- Loss Function: Keep the baseline loss.
- Training Strategy: Freeze the backbone.

**Mathematical Formalization**: Minimal formalization only.

**Falsifiability Conditions**: If the benchmark metric does not improve, the claim fails.

**Feasibility**:
- Data Source: apo_holo_paired_set
- Compute: 1 GPU
- Concrete Baselines: ESMFold
- Validation Metrics: rmsd_mean

**MVP Plan**:
- MVP Scope: Lightweight module only.
- MVP Baseline: ESMFold
- MVP Budget: Small subset.
- MVP Success Test: Improve rmsd_mean.

**Novelty**: Keep the claim narrow.
""".strip()


def _generation_output_for_titles(*titles):
    rendered = []
    for idx, title in enumerate(titles, start=1):
        rendered.append(f"--- Hypothesis {idx} ---\n{_markdown_for_title(title)}")
    return "\n\n".join(rendered).strip()


class _GeneratorStub:
    def __init__(
        self,
        draft_responses=None,
        reflect_responses=None,
        finalize_responses=None,
        finalize_metadata_responses=None,
        legacy_diversity_responses=None,
        legacy_context_responses=None,
    ):
        self.last_generation_metadata = {
            "request_count": 1,
            "resample_count": 0,
            "collision_rejection_count": 0,
        }
        self.last_ideation_metadata = {}
        self.draft_responses = list(draft_responses or [])
        self.reflect_responses = list(reflect_responses or [])
        self.finalize_responses = list(finalize_responses or [])
        self.finalize_metadata_responses = list(finalize_metadata_responses or [])
        self.legacy_diversity_responses = list(legacy_diversity_responses or [])
        self.legacy_context_responses = list(legacy_context_responses or [])
        self.generate_structured_calls = []
        self.reflect_calls = []
        self.finalize_calls = []
        self.legacy_diversity_calls = []
        self.legacy_context_calls = []

    def _get_diversity_strategies(self):
        return [
            {"angle": "first_principles", "description": "Mechanistic", "focus": "Distinct mechanism"},
            {"angle": "data_driven", "description": "Data-centric", "focus": "Distinct mechanism"},
        ]

    def _is_semantically_similar(self, candidate, existing_candidates):
        normalized_candidate = re.sub(r"\s+", " ", str(candidate or "").lower()).strip()
        if not normalized_candidate:
            return False

        candidate_prefix = normalized_candidate[:240]
        for existing in existing_candidates:
            normalized_existing = re.sub(r"\s+", " ", str(existing or "").lower()).strip()
            if normalized_existing and normalized_existing[:240] == candidate_prefix:
                return True
        return False

    def batch_propose_with_diversity_constraints(self, goal, prompt, n=3):
        self.legacy_diversity_calls.append({"goal": goal, "prompt": prompt, "n": n})
        if self.legacy_diversity_responses:
            response = self.legacy_diversity_responses.pop(0)
            if isinstance(response, tuple):
                return response
            return response, "success"
        return ("--- Hypothesis 1 ---\nCandidate A", "success")

    def batch_propose_with_context(self, goal, prompt, n=3):
        self.legacy_context_calls.append({"goal": goal, "prompt": prompt, "n": n})
        if self.legacy_context_responses:
            response = self.legacy_context_responses.pop(0)
            if isinstance(response, tuple):
                return response
            return response, "success"
        return ("--- Hypothesis 1 ---\nFallback Candidate", "success")

    def generate_structured_draft(
        self,
        goal,
        domain_focused_prompt,
        strategy=None,
        archive_context="",
        negative_guidance_context="",
        benchmark_contract="",
        track_profile=None,
    ):
        self.generate_structured_calls.append(
            {
                "goal": goal,
                "domain_focused_prompt": domain_focused_prompt,
                "strategy": strategy or {},
                "archive_context": archive_context,
                "negative_guidance_context": negative_guidance_context,
                "benchmark_contract": benchmark_contract,
                "track_profile": deepcopy(track_profile or {}),
            }
        )
        if not self.draft_responses:
            return {}
        return deepcopy(self.draft_responses.pop(0))

    def reflect_structured_draft(
        self,
        draft,
        *,
        domain="unknown",
        novelty_grounding="",
        archive_context="",
        benchmark_contract="",
        round_idx=1,
    ):
        self.reflect_calls.append(
            {
                "draft": deepcopy(draft),
                "domain": domain,
                "novelty_grounding": novelty_grounding,
                "archive_context": archive_context,
                "benchmark_contract": benchmark_contract,
                "round_idx": round_idx,
            }
        )
        if self.reflect_responses:
            return deepcopy(self.reflect_responses.pop(0))
        return deepcopy(draft)

    def finalize_structured_draft(self, draft, *, domain="unknown", benchmark_contract=""):
        self.finalize_calls.append(
            {
                "draft": deepcopy(draft),
                "domain": domain,
                "benchmark_contract": benchmark_contract,
            }
        )
        if self.finalize_metadata_responses:
            self.last_ideation_metadata = deepcopy(self.finalize_metadata_responses.pop(0))
        else:
            self.last_ideation_metadata = {
                "mode": "finalize_structured_draft",
                "response_received": True,
                "parse_success": True,
                "fallback_used": False,
                "retry_used": False,
                "semantic_drift_detected": False,
                "drift_issue_count": 0,
            }
        if self.finalize_responses:
            return self.finalize_responses.pop(0)
        return _markdown_for_title(draft.get("title", "Candidate"))


def _novelty_report(
    risk,
    *,
    grounding_confidence="high",
    entity_normalization_warnings=None,
    similar_papers=None,
    query_entities=None,
    retrieval_hit_count=None,
    rescue_plan=None,
):
    normalized_similar_papers = (
        similar_papers
        if similar_papers is not None
        else [
            {
                "title": "Nearest Prior Work",
                "year": 2024,
                "citation_count": 12,
                "overlap_terms": ["retrieval", "adapter"],
                "source": "openalex",
                "url": "https://openalex.org/W-nearest",
                "anchor_gate_passed": True,
            }
        ]
    )
    report = {
        "novelty_risk": risk,
        "grounding_confidence": grounding_confidence,
        "similar_papers": normalized_similar_papers,
        "novelty_adjustment_advice": "Keep the claim narrow and isolate the concrete delta.",
        "retrieval_hit_count": (
            int(retrieval_hit_count)
            if retrieval_hit_count is not None
            else len(normalized_similar_papers)
        ),
        "grounding_queries": ["retrieval adapter esmfold"],
        "query_entities": query_entities
        if query_entities is not None
        else {
            "mechanism_terms": ["retrieval", "adapter"],
            "baseline_terms": ["esmfold"],
            "task_terms": ["structure_prediction"],
            "benchmark_terms": ["cameo", "tm_score"],
        },
        "entity_normalization_warnings": list(entity_normalization_warnings or []),
    }
    if rescue_plan is not None:
        report["rescue_plan"] = deepcopy(rescue_plan)
    return report


class _DomainAdapterStub:
    def __init__(self):
        self.last_goal = ""
        self.last_literature_context = ""
        self.last_domain_key = ""
        self.last_scientific_lens_request = {}

    def get_domain_context(self, domain_key):
        return {
            "name": "Protein Structure Prediction",
            "focus": "New architectures/features/training paradigms/dynamic modeling",
            "metrics": "RMSD, TM-score, pLDDT, DockQ, CAPRI",
            "key_gaps": [
                "Multi-conformation prediction (ensemble)",
                "Zero-shot generalization to unknown targets",
            ],
        }

    def generate_domain_focused_prompt(self, goal, literature_review, domain_key):
        self.last_goal = goal
        self.last_literature_context = literature_review
        self.last_domain_key = domain_key
        return f"prompt::{goal}::{domain_key}"

    def select_scientific_lens(self, domain_key, literature_review="", covered_lenses=None):
        self.last_scientific_lens_request = {
            "domain_key": domain_key,
            "literature_review": literature_review,
            "covered_lenses": list(covered_lenses or []),
        }
        candidates = []
        lowered_review = str(literature_review or "").lower()
        if "zero-shot" in lowered_review:
            candidates.append("zero-shot generalization")
        if "conformation" in lowered_review or "ensemble" in lowered_review:
            candidates.append("conformational heterogeneity")
        if "interaction" in lowered_review or "induced-fit" in lowered_review:
            candidates.append("dynamic interaction / induced-fit behavior")
        if "biophysical" in lowered_review or "geometry" in lowered_review:
            candidates.append("biophysical or geometric constraint framing")
        candidates.extend(
            [
                "conformational heterogeneity",
                "zero-shot generalization",
                "dynamic interaction / induced-fit behavior",
                "biophysical or geometric constraint framing",
            ]
        )
        covered = {str(item or "").strip().lower() for item in (covered_lenses or [])}
        for candidate in candidates:
            normalized_candidate = str(candidate or "").strip().lower()
            if normalized_candidate and normalized_candidate not in covered:
                return candidate
        return candidates[0] if candidates else ""


class _LibrarianStub:
    def __init__(self, reports=None):
        self.reports = list(reports or [])
        self.calls = []

    def ground_structured_draft_novelty(self, draft, *, top_k=5, domain=None):
        self.calls.append(
            {
                "draft": deepcopy(draft),
                "top_k": top_k,
                "domain": domain,
            }
        )
        if self.reports:
            return deepcopy(self.reports.pop(0))
        return {
            "novelty_risk": "low",
            "grounding_confidence": "high",
            "similar_papers": [
                {
                    "title": "Nearest Prior Work",
                    "year": 2024,
                    "citation_count": 12,
                    "overlap_terms": ["retrieval", "adapter"],
                    "source": "openalex",
                    "url": "https://openalex.org/W-nearest",
                }
            ],
            "novelty_adjustment_advice": "Keep the claim narrow and isolate the concrete delta.",
            "grounding_queries": ["retrieval adapter esmfold"],
            "query_entities": {
                "mechanism_terms": ["retrieval", "adapter"],
                "baseline_terms": ["esmfold"],
                "task_terms": ["structure_prediction"],
                "benchmark_terms": ["cameo", "tm_score"],
            },
            "entity_normalization_warnings": [],
        }

    def build_structured_draft_track_rescue_plan(self, draft, grounding_report):
        report = grounding_report if isinstance(grounding_report, dict) else {}
        if "rescue_plan" in report and isinstance(report["rescue_plan"], dict):
            return deepcopy(report["rescue_plan"])

        repair_actions = []
        novelty_risk = str(report.get("novelty_risk", "") or "").strip().lower()
        grounding_confidence = str(
            report.get("grounding_confidence", "") or ""
        ).strip().lower()
        similar_papers = (
            report.get("similar_papers", [])
            if isinstance(report.get("similar_papers", []), list)
            else []
        )
        retrieval_hit_count = int(report.get("retrieval_hit_count", len(similar_papers)) or 0)
        query_entities = (
            report.get("query_entities", {})
            if isinstance(report.get("query_entities", {}), dict)
            else {}
        )
        warnings = [
            str(item).strip()
            for item in report.get("entity_normalization_warnings", [])
            if str(item).strip()
        ]
        filtered_unknown_with_raw_hits = (
            novelty_risk == "unknown"
            and grounding_confidence in {"low", "unknown"}
            and retrieval_hit_count > 0
            and not similar_papers
        )
        retrieval_heavy_filtered_unknown_with_raw_hits = (
            filtered_unknown_with_raw_hits and retrieval_hit_count >= 6
        )
        has_repairable_anchor_entities = bool(
            query_entities.get("mechanism_terms", [])
            or query_entities.get("baseline_terms", [])
            or query_entities.get("task_terms", [])
            or query_entities.get("benchmark_terms", [])
        )
        if grounding_confidence in {"low", "unknown"} and warnings:
            repair_actions.append("terminology_normalization")
        if filtered_unknown_with_raw_hits and has_repairable_anchor_entities:
            if "terminology_normalization" not in repair_actions:
                repair_actions.append("terminology_normalization")
        if (
            retrieval_heavy_filtered_unknown_with_raw_hits
            and "benchmark_concretization" not in repair_actions
        ):
            repair_actions.append("benchmark_concretization")
        if novelty_risk in {"medium", "high"} and report.get("similar_papers"):
            repair_actions.append("claim_narrowing")
        if not repair_actions:
            return {
                "rescue_allowed": False,
                "repair_actions": [],
                "reason": "no_repairable_issue_detected",
                "guidance": "",
            }
        if filtered_unknown_with_raw_hits and has_repairable_anchor_entities:
            guidance = (
                "Normalize terminology and concretize the existing benchmark anchors "
                "without weakening the grounding gate or introducing a new baseline family."
            )
            if retrieval_heavy_filtered_unknown_with_raw_hits:
                guidance = (
                    "Normalize terminology, restate the named comparator, and concretize "
                    "the existing benchmark task, dataset, and metric without weakening "
                    "the grounding gate or introducing a new baseline family."
                )
            return {
                "rescue_allowed": True,
                "repair_actions": (
                    ["terminology_normalization", "benchmark_concretization"]
                    if retrieval_heavy_filtered_unknown_with_raw_hits
                    else ["terminology_normalization"]
                ),
                "reason": "filtered_unknown_raw_hits",
                "guidance": guidance,
            }
        return {
            "rescue_allowed": True,
            "repair_actions": repair_actions,
            "reason": "stubbed_repairable_issue",
            "guidance": "Normalize terminology and narrow the claim without introducing a new baseline, benchmark family, or module.",
        }


class _QualityReportStub:
    def __init__(
        self,
        *,
        overall_grade="B",
        feasibility_score=7.0,
        claim_clarity_score=7.0,
        measurability_score=7.0,
        feedback=None,
        weaknesses=None,
        critical_risks=None,
    ):
        self.overall_grade = overall_grade
        self.feasibility_score = feasibility_score
        self.claim_clarity_score = claim_clarity_score
        self.measurability_score = measurability_score
        self.feedback = list(feedback or [])
        self.weaknesses = list(weaknesses or [])
        self.critical_risks = list(critical_risks or [])


class _ValidatorStub:
    def __init__(self, reports=None):
        self.reports = list(reports or [])
        self.calls = []

    def validate(self, hypothesis, domain_key="unknown"):
        self.calls.append(
            {
                "hypothesis": hypothesis,
                "domain_key": domain_key,
            }
        )
        if self.reports:
            return deepcopy(self.reports.pop(0))
        return _QualityReportStub()


def test_evaluate_and_record_ideation_preaccept_quality_records_summary_and_pass_flag():
    workflow = _build_workflow_stub()
    metrics = workflow._initialize_hypothesis_stage_metrics()
    report = _QualityReportStub(
        overall_grade="B",
        feasibility_score=7.0,
        claim_clarity_score=7.0,
        measurability_score=7.5,
    )

    evaluation, summary = workflow._evaluate_and_record_ideation_preaccept_quality(
        metrics,
        report,
        log_prefix="[Ideation] Pre-accept quality gate | ",
    )

    assert evaluation["passed"] is True
    assert "grade=B" in summary
    assert metrics["branch_decisions"]["ideation_last_preaccept_quality_summary"] == summary


def test_validate_and_record_ideation_preaccept_quality_updates_count_and_summary():
    validator = _ValidatorStub(
        reports=[
            _QualityReportStub(
                overall_grade="B",
                feasibility_score=7.0,
                claim_clarity_score=7.0,
                measurability_score=7.5,
            )
        ]
    )
    workflow = _build_workflow_stub(validator=validator)
    metrics = workflow._initialize_hypothesis_stage_metrics()

    report, evaluation, summary, validation_count = (
        workflow._validate_and_record_ideation_preaccept_quality(
            metrics,
            _markdown_for_title("Candidate One"),
            validation_count=2,
            log_prefix="[Ideation] Pre-accept quality gate | ",
        )
    )

    assert report.overall_grade == "B"
    assert evaluation["passed"] is True
    assert "grade=B" in summary
    assert validation_count == 3
    assert len(validator.calls) == 1
    assert metrics["branch_decisions"]["ideation_last_preaccept_quality_summary"] == summary
    assert metrics["step_durations"]["ideation_preaccept_validation"] >= 0.0


def test_evaluate_ideation_preaccept_quality_gate_rejects_c_grade_even_when_score_floors_pass(
    monkeypatch,
):
    workflow = _build_workflow_stub()
    monkeypatch.setattr(HypothesisConfig, "TARGET_GRADE", "B")
    report = _QualityReportStub(
        overall_grade="C",
        feasibility_score=7.0,
        claim_clarity_score=7.0,
        measurability_score=7.5,
    )

    evaluation = workflow._evaluate_ideation_preaccept_quality_gate(report)

    assert evaluation["passed"] is False
    assert "overall_grade" in evaluation["failed_dimensions"]
    assert evaluation["minimum_overall_grade"] == "B"
    assert evaluation["overall_grade"] == "C"


def test_reject_ideation_preaccept_repair_candidate_appends_record_and_returns_empty_draft():
    workflow = _build_workflow_stub()
    rejected_draft_records = []
    draft = _structured_draft("Candidate One", "retrieval")

    result = workflow._reject_ideation_preaccept_repair_candidate(
        draft,
        rejected_draft_records=rejected_draft_records,
        rejection_stage="preaccept_quality_gate",
        rejection_reason="quality_repair_invalid_draft",
        log_message="[Ideation] Candidate rejected during pre-accept repair: empty or unparsable revision.",
    )

    assert result == {}
    assert len(rejected_draft_records) == 1
    assert rejected_draft_records[0]["title"] == "Candidate One"
    assert rejected_draft_records[0]["rejection_stage"] == "preaccept_quality_gate"
    assert rejected_draft_records[0]["rejection_reason"] == "quality_repair_invalid_draft"


def test_abort_ideation_reflection_candidate_appends_optional_record_and_returns_true():
    workflow = _build_workflow_stub()
    rejected_draft_records = []
    draft = _structured_draft("Candidate One", "retrieval")

    aborted = workflow._abort_ideation_reflection_candidate(
        draft,
        rejected_draft_records=rejected_draft_records,
        rejection_stage="reflection_grounding",
        rejection_reason="grounding_unknown_after_reflection",
        log_message="[Ideation] Candidate rejected after reflection: novelty grounding still unknown.",
    )

    assert aborted is True
    assert len(rejected_draft_records) == 1
    assert rejected_draft_records[0]["title"] == "Candidate One"
    assert rejected_draft_records[0]["rejection_stage"] == "reflection_grounding"
    assert (
        rejected_draft_records[0]["rejection_reason"]
        == "grounding_unknown_after_reflection"
    )

    aborted_without_record = workflow._abort_ideation_reflection_candidate(
        draft,
        log_message="[Ideation] Candidate aborted during reflection: empty or unparsable revision.",
    )

    assert aborted_without_record is True
    assert len(rejected_draft_records) == 1


def test_rollback_ideation_preaccept_repair_candidate_restores_best_state_and_refinalizes():
    generator = _GeneratorStub(
        finalize_responses=[_markdown_for_title("Candidate One")],
        finalize_metadata_responses=[
            {
                "mode": "finalize_structured_draft",
                "response_received": True,
                "parse_success": True,
                "fallback_used": False,
                "retry_used": False,
                "semantic_drift_detected": False,
                "drift_issue_count": 0,
            }
        ],
    )
    workflow = _build_workflow_stub(generator=generator)
    best_state = workflow._build_ideation_candidate_trajectory_state(
        _structured_draft("Candidate One", "retrieval"),
        _novelty_report("low", grounding_confidence="high", retrieval_hit_count=3),
        source_stage="preaccept_quality_repair_grounding",
    )

    (
        rollback_applied,
        rollback_count,
        rollback_reason,
        rollback_summary,
        rollback_snapshot,
        draft,
        grounding_report,
        grounding_text,
        finalized_text,
        finalize_metadata,
    ) = workflow._rollback_ideation_preaccept_repair_candidate(
        best_state,
        rollback_reason="preaccept_quality_repair_grounding_tier_d",
        rollback_log_message="[Ideation] Rolled back to best grounded state during pre-accept repair after evidence tier fell to Tier D.",
        rollback_count=0,
        last_reason="",
        last_summary="",
        last_snapshot={},
        benchmark_contract="",
    )

    assert rollback_applied is True
    assert rollback_count == 1
    assert rollback_reason == "preaccept_quality_repair_grounding_tier_d"
    assert isinstance(rollback_summary, str) and rollback_summary
    assert rollback_snapshot["novelty_risk"] == "low"
    assert draft["title"] == "Candidate One"
    assert grounding_report["novelty_risk"] == "low"
    assert isinstance(grounding_text, str) and grounding_text
    assert "Candidate One" in finalized_text
    assert finalize_metadata["mode"] == "finalize_structured_draft"


def test_attempt_ideation_preaccept_quality_repair_rejects_invalid_repair_draft():
    generator = _GeneratorStub(reflect_responses=[{}])
    workflow = _build_workflow_stub(generator=generator)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    rejected_draft_records = []
    repair_state = {
        "draft": _structured_draft("Candidate One", "retrieval"),
        "grounding_report": _novelty_report("low"),
        "grounding_text": "Grounding summary",
        "finalized_text": _markdown_for_title("Candidate One"),
        "finalize_metadata": {},
        "preaccept_quality_report": _QualityReportStub(
            overall_grade="C",
            feasibility_score=6.0,
            claim_clarity_score=5.5,
            measurability_score=7.0,
            feedback=["Tighten the implementation delta."],
            weaknesses=["Claim wording is still too broad."],
        ),
        "preaccept_evaluation": {
            "passed": False,
            "failed_dimensions": ["feasibility", "claim_clarity"],
        },
        "preaccept_quality_summary": "grade=C",
        "preaccept_validation_count": 1,
        "preaccept_quality_rejection_count": 0,
        "preaccept_quality_rejected": False,
        "candidate_discard_count": 0,
        "missing_mvp_discard_count": 0,
        "orthogonal_sector_rejection_count": 0,
        "last_orthogonal_sector_alignment": {},
        "benchmark_contract_rejection_count": 0,
        "last_benchmark_contract_violation_reason": "",
        "best_rollback_state": None,
        "best_state_rollback_count": 0,
        "last_best_state_rollback_reason": "",
        "last_best_state_rollback_summary": "",
        "last_best_state_rollback_snapshot": {},
        "finalize_drift_discard_count": 0,
        "grounding_rejection_count": 0,
        "candidate_trajectory_history": [],
        "last_candidate_history_state_count": 0,
    }

    outcome = workflow._attempt_ideation_preaccept_quality_repair(
        metrics,
        repair_state,
        track_profile={},
        archive_context="",
        benchmark_contract="",
        benchmark_contract_snapshot={},
        stable_frame={},
        slot_index=0,
        scientific_lens="",
        rejected_draft_records=rejected_draft_records,
        require_grounding=False,
        repair_round_idx=1,
    )

    assert outcome == "rejected"
    assert repair_state["preaccept_quality_rejected"] is True
    assert repair_state["preaccept_quality_rejection_count"] == 1
    assert repair_state["draft"] == {}
    assert len(rejected_draft_records) == 1
    assert (
        rejected_draft_records[0]["rejection_reason"]
        == "quality_repair_invalid_draft"
    )


def test_run_ideation_preaccept_quality_repair_loop_records_floor_reject_without_repair():
    workflow = _build_workflow_stub(validator=_ValidatorStub(
        reports=[
            _QualityReportStub(
                overall_grade="C",
                feasibility_score=6.0,
                claim_clarity_score=5.5,
                measurability_score=7.0,
                feedback=["Tighten the implementation delta."],
                weaknesses=["Claim wording is still too broad."],
            )
        ]
    ))
    metrics = workflow._initialize_hypothesis_stage_metrics()
    rejected_draft_records = []
    repair_loop_state = {
        "draft": _structured_draft("Candidate One", "retrieval"),
        "grounding_report": _novelty_report("low"),
        "grounding_text": "Grounding summary",
        "finalized_text": _markdown_for_title("Candidate One"),
        "finalize_metadata": {},
        "preaccept_quality_report": None,
        "preaccept_validation_count": 0,
        "preaccept_quality_rejection_count": 0,
        "preaccept_candidate_count_checked": 0,
        "preaccept_quality_repair_count": 0,
        "preaccept_quality_repair_success_count": 0,
        "preaccept_pass_count": 0,
        "candidate_discard_count": 0,
        "missing_mvp_discard_count": 0,
        "orthogonal_sector_rejection_count": 0,
        "last_orthogonal_sector_alignment": {},
        "benchmark_contract_rejection_count": 0,
        "last_benchmark_contract_violation_reason": "",
        "best_rollback_state": None,
        "best_state_rollback_count": 0,
        "last_best_state_rollback_reason": "",
        "last_best_state_rollback_summary": "",
        "last_best_state_rollback_snapshot": {},
        "finalize_drift_discard_count": 0,
        "grounding_rejection_count": 0,
        "candidate_trajectory_history": [],
        "last_candidate_history_state_count": 0,
    }

    workflow._run_ideation_preaccept_quality_repair_loop(
        metrics,
        repair_loop_state,
        track_profile={},
        archive_context="",
        benchmark_contract="",
        benchmark_contract_snapshot={},
        stable_frame={},
        slot_index=0,
        scientific_lens="",
        rejected_draft_records=rejected_draft_records,
        require_grounding=False,
        preaccept_repair_rounds=0,
        reflection_rounds_used=0,
    )

    assert repair_loop_state["preaccept_candidate_count_checked"] == 1
    assert repair_loop_state["preaccept_validation_count"] == 1
    assert repair_loop_state["preaccept_quality_repair_count"] == 0
    assert repair_loop_state["preaccept_quality_repair_success_count"] == 0
    assert repair_loop_state["preaccept_quality_rejection_count"] == 1
    assert repair_loop_state["preaccept_pass_count"] == 0
    assert repair_loop_state["continue_outer_loop"] is True
    assert len(rejected_draft_records) == 1
    assert rejected_draft_records[0]["rejection_stage"] == "preaccept_quality_gate"


def test_build_ideation_preaccept_loop_state_collects_finalize_to_preaccept_entry_payload():
    workflow = _build_workflow_stub()
    best_state = workflow._build_ideation_candidate_trajectory_state(
        _structured_draft("Candidate One", "retrieval"),
        _novelty_report("low", grounding_confidence="high", retrieval_hit_count=3),
        source_stage="reflection_grounding",
        round_kind="standard",
        round_index=1,
    )

    repair_loop_state = workflow._build_ideation_preaccept_loop_state(
        draft=_structured_draft("Candidate One Repaired", "retrieval"),
        grounding_report=_novelty_report(
            "low",
            grounding_confidence="high",
            retrieval_hit_count=2,
        ),
        grounding_text="Updated grounding summary",
        finalized_text=_markdown_for_title("Candidate One Repaired"),
        finalize_metadata={"fallback_used": False, "retry_used": True},
        preaccept_quality_report=None,
        preaccept_validation_count=2,
        preaccept_quality_rejection_count=1,
        preaccept_candidate_count_checked=1,
        preaccept_quality_repair_count=1,
        preaccept_quality_repair_success_count=1,
        preaccept_pass_count=1,
        candidate_discard_count=2,
        missing_mvp_discard_count=1,
        orthogonal_sector_rejection_count=1,
        last_orthogonal_sector_alignment={"aligned": True},
        benchmark_contract_rejection_count=1,
        last_benchmark_contract_violation_reason="task_mismatch",
        best_rollback_state=best_state,
        best_state_rollback_count=1,
        last_best_state_rollback_reason="finalize_semantic_drift",
        last_best_state_rollback_summary="novelty=low | confidence=high",
        last_best_state_rollback_snapshot={"novelty_risk": "low"},
        finalize_drift_discard_count=1,
        grounding_rejection_count=1,
        candidate_trajectory_history=[best_state],
        last_candidate_history_state_count=1,
    )

    assert repair_loop_state["draft"]["title"] == "Candidate One Repaired"
    assert repair_loop_state["grounding_text"] == "Updated grounding summary"
    assert "Candidate One Repaired" in repair_loop_state["finalized_text"]
    assert repair_loop_state["finalize_metadata"] == {
        "fallback_used": False,
        "retry_used": True,
    }
    assert repair_loop_state["preaccept_validation_count"] == 2
    assert repair_loop_state["preaccept_quality_rejection_count"] == 1
    assert repair_loop_state["candidate_discard_count"] == 2
    assert repair_loop_state["benchmark_contract_rejection_count"] == 1
    assert repair_loop_state["last_benchmark_contract_violation_reason"] == "task_mismatch"
    assert repair_loop_state["best_state_rollback_count"] == 1
    assert repair_loop_state["last_best_state_rollback_reason"] == "finalize_semantic_drift"
    assert repair_loop_state["candidate_trajectory_history"][0]["source_stage"] == "reflection_grounding"


def test_build_ideation_preaccept_loop_state_deepcopies_mutable_handoff_payloads():
    workflow = _build_workflow_stub()
    original_alignment = {"aligned": True}
    original_history = [
        workflow._build_ideation_candidate_trajectory_state(
            _structured_draft("Candidate One", "retrieval"),
            _novelty_report("low", grounding_confidence="high", retrieval_hit_count=3),
            source_stage="reflection_grounding",
            round_kind="standard",
            round_index=1,
        )
    ]
    original_snapshot = {"novelty_risk": "low"}
    original_best_state = deepcopy(original_history[0])

    repair_loop_state = workflow._build_ideation_preaccept_loop_state(
        draft=_structured_draft("Candidate One", "retrieval"),
        grounding_report=_novelty_report("low", grounding_confidence="high", retrieval_hit_count=3),
        grounding_text="Grounding summary",
        finalized_text=_markdown_for_title("Candidate One"),
        finalize_metadata={"fallback_used": False},
        preaccept_quality_report=None,
        preaccept_validation_count=1,
        preaccept_quality_rejection_count=0,
        preaccept_candidate_count_checked=1,
        preaccept_quality_repair_count=0,
        preaccept_quality_repair_success_count=0,
        preaccept_pass_count=0,
        candidate_discard_count=0,
        missing_mvp_discard_count=0,
        orthogonal_sector_rejection_count=0,
        last_orthogonal_sector_alignment=original_alignment,
        benchmark_contract_rejection_count=0,
        last_benchmark_contract_violation_reason="",
        best_rollback_state=original_best_state,
        best_state_rollback_count=0,
        last_best_state_rollback_reason="",
        last_best_state_rollback_summary="",
        last_best_state_rollback_snapshot=original_snapshot,
        finalize_drift_discard_count=0,
        grounding_rejection_count=0,
        candidate_trajectory_history=original_history,
        last_candidate_history_state_count=1,
    )

    repair_loop_state["last_orthogonal_sector_alignment"]["aligned"] = False
    repair_loop_state["last_best_state_rollback_snapshot"]["novelty_risk"] = "high"
    repair_loop_state["candidate_trajectory_history"][0]["source_stage"] = "mutated"
    repair_loop_state["best_rollback_state"]["source_stage"] = "mutated"

    assert original_alignment == {"aligned": True}
    assert original_snapshot == {"novelty_risk": "low"}
    assert original_history[0]["source_stage"] == "reflection_grounding"
    assert original_best_state["source_stage"] == "reflection_grounding"


def test_apply_ideation_preaccept_loop_state_handoff_returns_main_loop_ready_payload():
    workflow = _build_workflow_stub()
    best_state = workflow._build_ideation_candidate_trajectory_state(
        _structured_draft("Candidate One", "retrieval"),
        _novelty_report("low", grounding_confidence="high", retrieval_hit_count=3),
        source_stage="reflection_grounding",
        round_kind="standard",
        round_index=1,
    )
    repair_loop_state = {
        "draft": _structured_draft("Candidate One Repaired", "retrieval"),
        "grounding_report": _novelty_report(
            "low",
            grounding_confidence="high",
            retrieval_hit_count=2,
        ),
        "grounding_text": "Updated grounding summary",
        "finalized_text": _markdown_for_title("Candidate One Repaired"),
        "finalize_metadata": {"fallback_used": False, "retry_used": True},
        "preaccept_quality_report": _QualityReportStub(
            overall_grade="B",
            feasibility_score=7.0,
            claim_clarity_score=7.0,
            measurability_score=7.0,
        ),
        "preaccept_evaluation": {
            "passed": True,
            "failed_dimensions": [],
        },
        "preaccept_quality_summary": "grade=B | feasibility=7.0 | claim_clarity=7.0",
        "preaccept_validation_count": 2,
        "preaccept_quality_rejection_count": 0,
        "preaccept_candidate_count_checked": 1,
        "preaccept_quality_repair_count": 1,
        "preaccept_quality_repair_success_count": 1,
        "preaccept_pass_count": 1,
        "candidate_discard_count": 0,
        "missing_mvp_discard_count": 0,
        "orthogonal_sector_rejection_count": 0,
        "last_orthogonal_sector_alignment": {"aligned": True},
        "benchmark_contract_rejection_count": 0,
        "last_benchmark_contract_violation_reason": "",
        "best_rollback_state": best_state,
        "best_state_rollback_count": 1,
        "last_best_state_rollback_reason": "finalize_semantic_drift",
        "last_best_state_rollback_summary": "novelty=low | confidence=high",
        "last_best_state_rollback_snapshot": {"novelty_risk": "low"},
        "finalize_drift_discard_count": 1,
        "grounding_rejection_count": 0,
        "candidate_trajectory_history": [best_state],
        "last_candidate_history_state_count": 1,
        "continue_outer_loop": False,
    }

    handoff = workflow._apply_ideation_preaccept_loop_state_handoff(
        repair_loop_state
    )

    assert handoff["draft"]["title"] == "Candidate One Repaired"
    assert handoff["grounding_text"] == "Updated grounding summary"
    assert "Candidate One Repaired" in handoff["finalized_text"]
    assert handoff["finalize_metadata"] == {
        "fallback_used": False,
        "retry_used": True,
    }
    assert handoff["preaccept_quality_report"].overall_grade == "B"
    assert handoff["preaccept_evaluation"]["passed"] is True
    assert handoff["preaccept_validation_count"] == 2
    assert handoff["preaccept_quality_repair_count"] == 1
    assert handoff["preaccept_quality_repair_success_count"] == 1
    assert handoff["preaccept_pass_count"] == 1
    assert handoff["best_state_rollback_count"] == 1
    assert handoff["last_best_state_rollback_reason"] == "finalize_semantic_drift"
    assert handoff["candidate_trajectory_history"][0]["source_stage"] == "reflection_grounding"
    assert handoff["continue_outer_loop"] is False


def test_apply_ideation_preaccept_loop_state_handoff_preserves_continue_outer_loop_flag():
    workflow = _build_workflow_stub()

    handoff = workflow._apply_ideation_preaccept_loop_state_handoff(
        {
            "draft": {},
            "continue_outer_loop": True,
            "candidate_discard_count": 2,
            "preaccept_quality_rejection_count": 1,
        }
    )

    assert handoff["draft"] == {}
    assert handoff["candidate_discard_count"] == 2
    assert handoff["preaccept_quality_rejection_count"] == 1
    assert handoff["continue_outer_loop"] is True


def test_run_ideation_post_finalize_preaccept_handoff_runs_gate_and_returns_acceptance_ready_state():
    workflow = _build_workflow_stub(
        validator=_ValidatorStub(
            reports=[
                _QualityReportStub(
                    overall_grade="B",
                    feasibility_score=7.0,
                    claim_clarity_score=7.0,
                    measurability_score=7.0,
                    feedback=[],
                    weaknesses=[],
                )
            ]
        )
    )
    metrics = workflow._initialize_hypothesis_stage_metrics()
    side_effect_state = workflow._initialize_ideation_loop_side_effect_state()

    handoff = workflow._run_ideation_post_finalize_preaccept_handoff(
        metrics,
        preaccept_quality_gate_enabled=True,
        draft=_structured_draft("Candidate One", "retrieval"),
        grounding_report=_novelty_report("low"),
        grounding_text="Grounding summary",
        finalized_text=_markdown_for_title("Candidate One"),
        finalize_metadata={"fallback_used": False},
        preaccept_quality_report=None,
        preaccept_validation_count=0,
        preaccept_quality_rejection_count=0,
        preaccept_candidate_count_checked=0,
        preaccept_quality_repair_count=0,
        preaccept_quality_repair_success_count=0,
        preaccept_pass_count=0,
        side_effect_state=side_effect_state,
        last_orthogonal_sector_alignment={},
        best_rollback_state=None,
        best_state_rollback_count=0,
        last_best_state_rollback_reason="",
        last_best_state_rollback_summary="",
        last_best_state_rollback_snapshot={},
        candidate_trajectory_history=[],
        last_candidate_history_state_count=0,
        track_profile={},
        archive_context="",
        benchmark_contract="",
        benchmark_contract_snapshot={},
        stable_frame={},
        slot_index=0,
        scientific_lens="",
        rejected_draft_records=[],
        require_grounding=False,
        preaccept_repair_rounds=0,
        reflection_rounds_used=0,
    )

    assert handoff["continue_outer_loop"] is False
    assert handoff["preaccept_validation_count"] == 1
    assert handoff["preaccept_candidate_count_checked"] == 1
    assert handoff["preaccept_pass_count"] == 1
    assert handoff["preaccept_quality_rejection_count"] == 0
    assert handoff["preaccept_evaluation"]["passed"] is True
    assert handoff["draft"]["title"] == "Candidate One"
    assert "Candidate One" in handoff["finalized_text"]


def test_apply_ideation_preaccept_to_acceptance_handoff_returns_acceptance_ready_payload():
    workflow = _build_workflow_stub()
    preaccept_handoff = {
        "draft": _structured_draft("Candidate One", "retrieval"),
        "grounding_report": _novelty_report("low", retrieval_hit_count=2),
        "grounding_text": "Grounding summary",
        "finalized_text": _markdown_for_title("Candidate One"),
        "finalize_metadata": {"fallback_used": False},
        "preaccept_quality_report": _QualityReportStub(overall_grade="B"),
        "preaccept_evaluation": {"passed": True, "failed_dimensions": []},
        "preaccept_quality_summary": "grade=B",
        "preaccept_validation_count": 2,
        "preaccept_quality_rejection_count": 0,
        "preaccept_candidate_count_checked": 1,
        "preaccept_quality_repair_count": 1,
        "preaccept_quality_repair_success_count": 1,
        "preaccept_pass_count": 1,
        "candidate_discard_count": 0,
        "missing_mvp_discard_count": 0,
        "orthogonal_sector_rejection_count": 0,
        "last_orthogonal_sector_alignment": {},
        "benchmark_contract_rejection_count": 0,
        "last_benchmark_contract_violation_reason": "",
        "best_rollback_state": None,
        "best_state_rollback_count": 1,
        "last_best_state_rollback_reason": "finalize_semantic_drift",
        "last_best_state_rollback_summary": "summary",
        "last_best_state_rollback_snapshot": {"retrieval_hit_count": 2},
        "finalize_drift_discard_count": 0,
        "grounding_rejection_count": 0,
        "candidate_trajectory_history": [{"source_stage": "reflection_grounding"}],
        "last_candidate_history_state_count": 1,
        "continue_outer_loop": False,
    }

    handoff = workflow._apply_ideation_preaccept_to_acceptance_handoff(
        preaccept_handoff,
        current_slot_index=0,
        final_pool_duplicate_rejection_count=2,
    )

    assert handoff["draft"]["title"] == "Candidate One"
    assert handoff["preaccept_quality_summary"] == "grade=B"
    assert handoff["best_state_rollback_count"] == 1
    assert handoff["last_best_state_rollback_reason"] == "finalize_semantic_drift"
    assert handoff["side_effect_state"]["candidate_discard_count"] == 0
    assert handoff["acceptance_state"]["draft"]["title"] == "Candidate One"
    assert "Candidate One" in handoff["acceptance_state"]["finalized_text"]
    assert handoff["acceptance_state"]["final_pool_duplicate_rejection_count"] == 2
    assert handoff["acceptance_state"]["current_slot_index"] == 0
    assert handoff["continue_outer_loop"] is False


def test_accept_ideation_candidate_into_slot_records_slot_state_and_advances_current_slot():
    workflow = _build_workflow_stub()
    accepted_drafts_by_slot = [None, None]
    finalized_hypotheses_by_slot = [None, None]
    draft = _structured_draft("Candidate One", "retrieval")

    current_slot_index, finalized_count = workflow._accept_ideation_candidate_into_slot(
        accepted_drafts_by_slot,
        finalized_hypotheses_by_slot,
        slot_index=0,
        draft=draft,
        finalized_text=_markdown_for_title("Candidate One"),
        scientific_lens="conformational heterogeneity",
        track_id="anchor",
        current_slot_index=0,
        target_count=2,
    )

    assert current_slot_index == 1
    assert finalized_count == 1
    assert accepted_drafts_by_slot[0]["title"] == "Candidate One"
    assert accepted_drafts_by_slot[0]["scientific_lens"] == "conformational heterogeneity"
    assert "Candidate One" in finalized_hypotheses_by_slot[0]


def test_reject_ideation_candidate_by_final_pool_diversity_appends_record_and_increments_counts():
    workflow = _build_workflow_stub()
    rejected_draft_records = []
    draft = _structured_draft("Candidate Two", "state token")

    candidate_discard_count, final_pool_duplicate_rejection_count = (
        workflow._reject_ideation_candidate_by_final_pool_diversity(
            draft,
            rejected_draft_records,
            candidate_discard_count=2,
            final_pool_duplicate_rejection_count=1,
        )
    )

    assert candidate_discard_count == 3
    assert final_pool_duplicate_rejection_count == 2
    assert len(rejected_draft_records) == 1
    assert rejected_draft_records[0]["title"] == "Candidate Two"
    assert rejected_draft_records[0]["rejection_stage"] == "final_pool_diversity"
    assert rejected_draft_records[0]["rejection_reason"] == "semantic_duplicate_of_accepted_pool"


def test_apply_ideation_final_pool_acceptance_accepts_distinct_candidate_into_slot():
    workflow = _build_workflow_stub()
    accepted_drafts_by_slot = [None, None]
    finalized_hypotheses_by_slot = [_markdown_for_title("Candidate One"), None]
    acceptance_state = {
        "draft": _structured_draft("Candidate Two", "state token"),
        "finalized_text": _markdown_for_title("Candidate Two"),
        "candidate_discard_count": 0,
        "final_pool_duplicate_rejection_count": 0,
        "current_slot_index": 1,
    }

    accepted = workflow._apply_ideation_final_pool_acceptance(
        accepted_drafts_by_slot,
        finalized_hypotheses_by_slot,
        [],
        acceptance_state,
        slot_index=1,
        scientific_lens="state alignment",
        track_id="orthogonal",
        target_count=2,
    )

    assert accepted is True
    assert acceptance_state["accepted"] is True
    assert acceptance_state["current_slot_index"] == 2
    assert accepted_drafts_by_slot[1]["title"] == "Candidate Two"
    assert accepted_drafts_by_slot[1]["scientific_lens"] == "state alignment"
    assert "Candidate Two" in finalized_hypotheses_by_slot[1]


def test_apply_ideation_final_pool_acceptance_rejects_same_grounded_neighborhood_variant():
    workflow = _build_workflow_stub()
    accepted_draft = _structured_draft("Candidate One", "retrieval")
    accepted_draft["primary_baseline"] = "BioEmu"
    candidate_draft = _structured_draft("Candidate Two Variant", "retrieval")
    candidate_draft["primary_baseline"] = "BioEmu"
    candidate_draft["implementation_diff"] = [
        "Add a retrieval reranker to the BioEmu baseline.",
        "Keep the MVP limited to one narrow benchmark slice.",
    ]
    accepted_drafts_by_slot = [accepted_draft, None]
    finalized_hypotheses_by_slot = [_markdown_for_title("Candidate One"), None]
    acceptance_state = {
        "draft": candidate_draft,
        "finalized_text": _markdown_for_title("Candidate Two Variant"),
        "candidate_discard_count": 0,
        "final_pool_duplicate_rejection_count": 0,
        "current_slot_index": 1,
    }
    rejected_draft_records = []

    accepted = workflow._apply_ideation_final_pool_acceptance(
        accepted_drafts_by_slot,
        finalized_hypotheses_by_slot,
        rejected_draft_records,
        acceptance_state,
        slot_index=1,
        scientific_lens="state alignment",
        track_id="orthogonal",
        target_count=2,
    )

    assert accepted is False
    assert acceptance_state["accepted"] is False
    assert acceptance_state["candidate_discard_count"] == 1
    assert acceptance_state["final_pool_duplicate_rejection_count"] == 1
    assert accepted_drafts_by_slot[1] is None
    assert finalized_hypotheses_by_slot[1] is None
    assert rejected_draft_records[0]["rejection_reason"] == "semantic_duplicate_of_accepted_pool"


def test_run_ideation_acceptance_outcome_handoff_updates_writeback_fields():
    workflow = _build_workflow_stub()
    accepted_drafts_by_slot = [None, None]
    finalized_hypotheses_by_slot = [_markdown_for_title("Candidate One"), None]
    acceptance_state = {
        "draft": _structured_draft("Candidate Two", "state token"),
        "finalized_text": _markdown_for_title("Candidate Two"),
        "candidate_discard_count": 0,
        "final_pool_duplicate_rejection_count": 0,
        "current_slot_index": 1,
    }

    outcome = workflow._run_ideation_acceptance_outcome_handoff(
        accepted_drafts_by_slot,
        finalized_hypotheses_by_slot,
        [],
        acceptance_state,
        slot_index=1,
        scientific_lens="state alignment",
        track_id="orthogonal",
        target_count=2,
    )

    assert outcome["accepted"] is True
    assert outcome["continue_outer_loop"] is False
    assert outcome["candidate_discard_count"] == 0
    assert outcome["final_pool_duplicate_rejection_count"] == 0
    assert outcome["current_slot_index"] == 2
    assert accepted_drafts_by_slot[1]["title"] == "Candidate Two"
    assert "Candidate Two" in finalized_hypotheses_by_slot[1]


def test_select_ideation_runtime_slot_prefers_primary_then_overflow_missing_slot():
    workflow = _build_workflow_stub()

    primary_selection = workflow._select_ideation_runtime_slot(
        [None, None],
        [0, 0],
        [1, 1],
        current_slot_index=0,
        overflow_attempts_used=0,
        overflow_attempt_budget=1,
        target_count=2,
    )
    overflow_selection = workflow._select_ideation_runtime_slot(
        [_markdown_for_title("Candidate One"), None],
        [1, 1],
        [1, 1],
        current_slot_index=2,
        overflow_attempts_used=0,
        overflow_attempt_budget=1,
        target_count=2,
    )

    assert primary_selection["selected"] is True
    assert primary_selection["slot_index"] == 0
    assert primary_selection["overflow_mode"] is False
    assert overflow_selection["selected"] is True
    assert overflow_selection["slot_index"] == 1
    assert overflow_selection["overflow_mode"] is True
    assert overflow_selection["overflow_attempts_used"] == 1


def test_reject_ideation_candidate_by_preaccept_quality_floor_appends_record_and_increments_count():
    workflow = _build_workflow_stub()
    rejected_draft_records = []
    draft = _structured_draft("Candidate One", "retrieval")

    preaccept_quality_rejection_count = (
        workflow._reject_ideation_candidate_by_preaccept_quality_floor(
            draft,
            rejected_draft_records,
            preaccept_quality_rejection_count=2,
            failed_dimensions=["feasibility", "claim_clarity"],
        )
    )

    assert preaccept_quality_rejection_count == 3
    assert len(rejected_draft_records) == 1
    assert rejected_draft_records[0]["title"] == "Candidate One"
    assert rejected_draft_records[0]["rejection_stage"] == "preaccept_quality_gate"
    assert (
        rejected_draft_records[0]["rejection_reason"]
        == "quality_floor_failed_feasibility_claim_clarity"
    )


def test_record_ideation_final_pool_shape_metrics_records_pool_shape_summary():
    workflow = _build_workflow_stub()
    metrics = workflow._initialize_hypothesis_stage_metrics()

    full_candidate_pool_achieved, unfilled_slot_count = (
        workflow._record_ideation_final_pool_shape_metrics(
            metrics,
            finalized_hypotheses=[
                _markdown_for_title("Candidate One"),
                _markdown_for_title("Candidate Two"),
            ],
            accepted_drafts=[
                _structured_draft("Candidate One", "retrieval"),
                _structured_draft("Candidate Two", "state token"),
            ],
            target_count=3,
        )
    )

    assert full_candidate_pool_achieved is False
    assert unfilled_slot_count == 1
    assert metrics["branch_decisions"]["ideation_finalized_count"] == 2
    assert metrics["branch_decisions"]["ideation_archive_entries_used"] == 2
    assert metrics["branch_decisions"]["ideation_full_candidate_pool_achieved"] is False
    assert metrics["branch_decisions"]["ideation_unfilled_slot_count"] == 1


def test_record_ideation_attempt_budget_metrics_records_attempt_shape_summary():
    workflow = _build_workflow_stub()
    metrics = workflow._initialize_hypothesis_stage_metrics()

    workflow._record_ideation_attempt_budget_metrics(
        metrics,
        attempts_used=4,
        slot_attempt_budgets=[1, 1, 1],
        slot_attempt_counts=[2, 1, 1],
        overflow_attempt_budget=1,
        overflow_attempts_used=1,
    )

    assert metrics["branch_decisions"]["ideation_attempts_used"] == 4
    assert metrics["branch_decisions"]["ideation_slot_attempt_budgets"] == [1, 1, 1]
    assert metrics["branch_decisions"]["ideation_slot_attempt_counts"] == [2, 1, 1]
    assert metrics["branch_decisions"]["ideation_overflow_attempt_budget"] == 1
    assert metrics["branch_decisions"]["ideation_overflow_attempts_used"] == 1


def test_record_ideation_rollback_summary_metrics_records_last_rollback_state():
    workflow = _build_workflow_stub()
    metrics = workflow._initialize_hypothesis_stage_metrics()

    workflow._record_ideation_rollback_summary_metrics(
        metrics,
        best_state_rollback_count=1,
        last_best_state_rollback_reason="finalize_semantic_drift",
        last_best_state_rollback_summary="novelty=low | confidence=high",
        last_best_state_rollback_snapshot={
            "novelty_risk": "low",
            "grounding_confidence": "high",
        },
        last_candidate_history_state_count=3,
    )

    assert metrics["branch_decisions"]["ideation_best_state_rollback_count"] == 1
    assert (
        metrics["branch_decisions"]["ideation_last_best_state_rollback_reason"]
        == "finalize_semantic_drift"
    )
    assert (
        metrics["branch_decisions"]["ideation_last_best_state_rollback_summary"]
        == "novelty=low | confidence=high"
    )
    assert metrics["branch_decisions"]["ideation_last_best_state_rollback_snapshot"] == {
        "novelty_risk": "low",
        "grounding_confidence": "high",
    }
    assert metrics["branch_decisions"]["ideation_last_candidate_history_state_count"] == 3


def test_record_ideation_benchmark_contract_rejection_metrics_records_reason_and_count():
    workflow = _build_workflow_stub()
    metrics = workflow._initialize_hypothesis_stage_metrics()

    workflow._record_ideation_benchmark_contract_rejection_metrics(
        metrics,
        benchmark_contract_rejection_count=2,
        last_benchmark_contract_violation_reason="task_mismatch",
    )

    assert metrics["branch_decisions"]["ideation_benchmark_contract_rejection_count"] == 2
    assert (
        metrics["branch_decisions"]["ideation_last_benchmark_contract_violation_reason"]
        == "task_mismatch"
    )


def test_record_ideation_preaccept_summary_metrics_records_preaccept_counts():
    workflow = _build_workflow_stub()
    metrics = workflow._initialize_hypothesis_stage_metrics()

    workflow._record_ideation_preaccept_summary_metrics(
        metrics,
        preaccept_candidate_count_checked=3,
        preaccept_validation_count=4,
        preaccept_pass_count=2,
        preaccept_quality_repair_count=1,
        preaccept_quality_repair_success_count=1,
        preaccept_quality_rejection_count=1,
    )

    assert metrics["branch_decisions"]["ideation_preaccept_candidate_count_checked"] == 3
    assert metrics["branch_decisions"]["ideation_preaccept_validation_count"] == 4
    assert metrics["branch_decisions"]["ideation_preaccept_pass_count"] == 2
    assert metrics["branch_decisions"]["ideation_preaccept_quality_repair_count"] == 1
    assert metrics["branch_decisions"]["ideation_preaccept_quality_repair_success_count"] == 1
    assert metrics["branch_decisions"]["ideation_preaccept_quality_rejection_count"] == 1


def test_record_ideation_grounding_rejection_metrics_records_grounding_counts():
    workflow = _build_workflow_stub()
    metrics = workflow._initialize_hypothesis_stage_metrics()

    workflow._record_ideation_grounding_rejection_metrics(
        metrics,
        grounding_unknown_count=3,
        grounding_rejection_count=2,
    )

    assert metrics["branch_decisions"]["ideation_grounding_unknown_count"] == 3
    assert metrics["branch_decisions"]["ideation_grounding_rejection_count"] == 2


def test_record_ideation_rejected_guidance_metrics_records_archive_and_guidance_counts():
    workflow = _build_workflow_stub()
    metrics = workflow._initialize_hypothesis_stage_metrics()

    workflow._record_ideation_rejected_guidance_metrics(
        metrics,
        rejected_archive_entry_count=2,
        rejected_guidance_injected_count=1,
    )

    assert metrics["branch_decisions"]["ideation_rejected_archive_entry_count"] == 2
    assert metrics["branch_decisions"]["ideation_rejected_guidance_injected_count"] == 1


def test_record_ideation_loop_summary_metrics_records_remaining_loop_level_counts():
    workflow = _build_workflow_stub()
    metrics = workflow._initialize_hypothesis_stage_metrics()

    workflow._record_ideation_loop_summary_metrics(
        metrics,
        draft_parse_failures=2,
        track_state_snapshots=[{"track_id": "anchor"}, {"track_id": "orthogonal"}],
        orthogonal_sector_repair_count=1,
        orthogonal_sector_rejection_count=2,
        last_orthogonal_sector_alignment="off_target_then_repaired",
        reflection_rounds_used=3,
        track_rescue_count=4,
        anchor_track_repair_count=1,
        final_pool_duplicate_rejection_count=2,
    )

    assert metrics["branch_decisions"]["ideation_draft_parse_failures"] == 2
    assert metrics["branch_decisions"]["ideation_track_state_snapshots"] == [
        {"track_id": "anchor"},
        {"track_id": "orthogonal"},
    ]
    assert metrics["branch_decisions"]["ideation_orthogonal_sector_repair_count"] == 1
    assert metrics["branch_decisions"]["ideation_orthogonal_sector_rejection_count"] == 2
    assert (
        metrics["branch_decisions"]["ideation_last_orthogonal_sector_alignment"]
        == "off_target_then_repaired"
    )
    assert metrics["branch_decisions"]["ideation_reflection_rounds_used"] == 3
    assert metrics["branch_decisions"]["ideation_track_rescue_count"] == 4
    assert metrics["branch_decisions"]["ideation_anchor_track_repair_count"] == 1
    assert metrics["branch_decisions"]["ideation_final_pool_duplicate_rejection_count"] == 2


def test_record_ideation_high_overlap_discard_metrics_records_discard_counts():
    workflow = _build_workflow_stub()
    metrics = workflow._initialize_hypothesis_stage_metrics()

    workflow._record_ideation_high_overlap_discard_metrics(
        metrics,
        candidate_discard_count=2,
        high_overlap_discard_count=1,
    )

    assert metrics["branch_decisions"]["ideation_candidate_discard_count"] == 2
    assert metrics["branch_decisions"]["ideation_high_overlap_discard_count"] == 1


def test_record_ideation_finalize_drift_discard_metrics_records_count():
    workflow = _build_workflow_stub()
    metrics = workflow._initialize_hypothesis_stage_metrics()

    workflow._record_ideation_finalize_drift_discard_metrics(
        metrics,
        finalize_drift_discard_count=2,
    )

    assert metrics["branch_decisions"]["ideation_finalize_drift_discard_count"] == 2


def test_record_ideation_missing_mvp_discard_metrics_records_count():
    workflow = _build_workflow_stub()
    metrics = workflow._initialize_hypothesis_stage_metrics()

    workflow._record_ideation_missing_mvp_discard_metrics(
        metrics,
        missing_mvp_discard_count=3,
    )

    assert metrics["branch_decisions"]["ideation_missing_mvp_discard_count"] == 3


def test_record_ideation_pool_outcome_metrics_records_legacy_supplement_summary():
    workflow = _build_workflow_stub()
    metrics = workflow._initialize_hypothesis_stage_metrics()

    workflow._record_ideation_pool_outcome_metrics(
        metrics,
        structured_count=2,
        supplement_count=1,
        deficit_after_structured=1,
        supplement_invoked=True,
        final_count=3,
        outcome_type="full",
        supplement_duplicate_rejection_count=1,
    )

    assert metrics["branch_decisions"]["ideation_structured_hypothesis_count"] == 2
    assert metrics["branch_decisions"]["ideation_legacy_supplement_hypothesis_count"] == 1
    assert metrics["branch_decisions"]["ideation_remaining_deficit_after_structured"] == 1
    assert metrics["branch_decisions"]["ideation_legacy_supplement_invoked"] is True
    assert metrics["branch_decisions"]["ideation_legacy_supplement_duplicate_rejection_count"] == 1
    assert metrics["branch_decisions"]["ideation_final_hypothesis_count"] == 3
    assert metrics["branch_decisions"]["ideation_final_pool_outcome"] == "full"


def test_build_ideation_loop_pool_state_collects_loop_tail_payload():
    workflow = _build_workflow_stub()

    pool_state = workflow._build_ideation_loop_pool_state(
        attempts_used=3,
        slot_attempt_budgets=[1, 1, 1],
        slot_attempt_counts=[1, 1, 1],
        overflow_attempts_used=0,
        grounding_unknown_count=1,
        rejected_draft_records=[{"title": "Rejected Candidate"}],
        rejected_guidance_injected_count=1,
        preaccept_candidate_count_checked=2,
        preaccept_validation_count=2,
        preaccept_pass_count=2,
        preaccept_quality_repair_count=0,
        preaccept_quality_repair_success_count=0,
        preaccept_quality_rejection_count=0,
        best_state_rollback_count=1,
        last_best_state_rollback_reason="finalize_semantic_drift",
        last_best_state_rollback_summary="novelty=low | confidence=high",
        last_best_state_rollback_snapshot={"novelty_risk": "low"},
        last_candidate_history_state_count=3,
        draft_parse_failures=1,
        track_state_snapshots=[{"track_id": "anchor"}],
        orthogonal_sector_repair_count=0,
        last_orthogonal_sector_alignment={},
        reflection_rounds_used=2,
        track_rescue_count=0,
        anchor_track_repair_count=0,
        side_effect_state={
            "grounding_rejection_count": 1,
            "orthogonal_sector_rejection_count": 0,
            "candidate_discard_count": 1,
            "benchmark_contract_rejection_count": 0,
            "high_overlap_discard_count": 0,
            "finalize_drift_discard_count": 0,
            "missing_mvp_discard_count": 0,
            "last_benchmark_contract_violation_reason": "",
        },
        final_pool_duplicate_rejection_count=0,
    )

    assert pool_state["attempts_used"] == 3
    assert pool_state["slot_attempt_budgets"] == [1, 1, 1]
    assert pool_state["grounding_rejection_count"] == 1
    assert pool_state["candidate_discard_count"] == 1
    assert pool_state["best_state_rollback_count"] == 1
    assert pool_state["last_best_state_rollback_reason"] == "finalize_semantic_drift"
    assert pool_state["track_state_snapshots"] == [{"track_id": "anchor"}]


def test_finalize_ideation_loop_pool_bookkeeping_returns_partial_success_and_records_summary():
    workflow = _build_workflow_stub()
    metrics = workflow._initialize_hypothesis_stage_metrics()
    accepted_drafts_by_slot = [
        _structured_draft("Candidate One", "retrieval"),
        _structured_draft("Candidate Two", "state token"),
        None,
    ]
    finalized_hypotheses_by_slot = [
        _markdown_for_title("Candidate One"),
        _markdown_for_title("Candidate Two"),
        None,
    ]
    rendered_output, loop_error = workflow._finalize_ideation_loop_pool_bookkeeping(
        accepted_drafts_by_slot,
        finalized_hypotheses_by_slot,
        metrics,
        {
            "attempts_used": 3,
            "slot_attempt_budgets": [1, 1, 1],
            "slot_attempt_counts": [1, 1, 1],
            "overflow_attempts_used": 0,
            "grounding_unknown_count": 1,
            "grounding_rejection_count": 1,
            "rejected_draft_records": [
                {"title": "Rejected Candidate"},
            ],
            "rejected_guidance_injected_count": 1,
            "preaccept_candidate_count_checked": 2,
            "preaccept_validation_count": 2,
            "preaccept_pass_count": 2,
            "preaccept_quality_repair_count": 0,
            "preaccept_quality_repair_success_count": 0,
            "preaccept_quality_rejection_count": 0,
            "best_state_rollback_count": 1,
            "last_best_state_rollback_reason": "finalize_semantic_drift",
            "last_best_state_rollback_summary": "novelty=low | confidence=high",
            "last_best_state_rollback_snapshot": {
                "novelty_risk": "low",
            },
            "last_candidate_history_state_count": 3,
            "draft_parse_failures": 1,
            "track_state_snapshots": [{"track_id": "anchor"}],
            "orthogonal_sector_repair_count": 0,
            "orthogonal_sector_rejection_count": 0,
            "last_orthogonal_sector_alignment": {},
            "reflection_rounds_used": 2,
            "track_rescue_count": 0,
            "anchor_track_repair_count": 0,
            "final_pool_duplicate_rejection_count": 0,
            "candidate_discard_count": 1,
            "high_overlap_discard_count": 0,
            "benchmark_contract_rejection_count": 0,
            "last_benchmark_contract_violation_reason": "",
            "finalize_drift_discard_count": 0,
            "missing_mvp_discard_count": 0,
        },
        target_count=3,
        max_attempts=4,
        overflow_attempt_budget=1,
    )

    assert loop_error == "success"
    assert "Candidate One" in rendered_output
    assert "Candidate Two" in rendered_output
    assert metrics["branch_decisions"]["ideation_finalized_count"] == 2
    assert metrics["branch_decisions"]["ideation_unfilled_slot_count"] == 1
    assert metrics["branch_decisions"]["ideation_attempts_used"] == 3
    assert metrics["branch_decisions"]["ideation_rejected_archive_entry_count"] == 1


def test_finalize_ideation_generation_pool_outcome_records_strategy_and_returns_output():
    workflow = _build_workflow_stub()
    metrics = workflow._initialize_hypothesis_stage_metrics()

    hypotheses_raw, gen_error, prompt = workflow._finalize_ideation_generation_pool_outcome(
        metrics,
        hypotheses=[
            _markdown_for_title("Candidate One"),
            _markdown_for_title("Candidate Two"),
            _markdown_for_title("Candidate Three"),
        ],
        domain_focused_prompt="prompt::goal::domain",
        generation_strategy="ideation_loop_plus_legacy_supplement_full",
        scaffold_fallback_used=True,
        structured_count=2,
        supplement_count=1,
        deficit_after_structured=1,
        supplement_invoked=True,
        supplement_duplicate_rejection_count=1,
        outcome_type="full",
    )

    assert gen_error == "success"
    assert prompt == "prompt::goal::domain"
    assert "Candidate One" in hypotheses_raw
    assert metrics["branch_decisions"]["generation_strategy"] == "ideation_loop_plus_legacy_supplement_full"
    assert metrics["branch_decisions"]["ideation_scaffold_fallback_used"] is True
    assert metrics["branch_decisions"]["ideation_structured_hypothesis_count"] == 2
    assert metrics["branch_decisions"]["ideation_legacy_supplement_hypothesis_count"] == 1
    assert metrics["branch_decisions"]["ideation_final_hypothesis_count"] == 3
    assert metrics["branch_decisions"]["ideation_final_pool_outcome"] == "full"


def _build_workflow_stub(generator=None, librarian=None, validator=None):
    workflow = object.__new__(DiscoveryWorkflow)
    workflow.current_domain = "protein_structure"
    workflow.generator = generator or _GeneratorStub()
    workflow.domain_adapter = _DomainAdapterStub()
    workflow.librarian = librarian or _LibrarianStub()
    workflow.hypothesis_validator = validator or _ValidatorStub()
    return workflow


def test_hypothesis_config_exposes_ideation_scaffold_flags():
    assert HypothesisConfig.IDEATION_LOOP_ENABLED is True
    assert HypothesisConfig.IDEATION_SLOT_ATTEMPT_BUDGETS == [1, 1, 1]
    assert HypothesisConfig.IDEATION_OVERFLOW_ATTEMPTS == 6
    assert HypothesisConfig.IDEATION_PREACCEPT_QUALITY_GATE_ENABLED is True
    assert HypothesisConfig.IDEATION_PREACCEPT_MIN_FEASIBILITY == 6.5
    assert HypothesisConfig.IDEATION_PREACCEPT_MIN_CLAIM_CLARITY == 6.5
    assert HypothesisConfig.IDEATION_PREACCEPT_MIN_MEASURABILITY == 0.0
    assert HypothesisConfig.IDEATION_PREACCEPT_REPAIR_ROUNDS == 1
    assert HypothesisConfig.IDEATION_REFLECTION_ROUNDS == 2
    assert HypothesisConfig.IDEATION_GROUNDING_TOP_K == 5
    assert HypothesisConfig.IDEATION_ARCHIVE_ENABLED is True
    assert HypothesisConfig.IDEATION_ARCHIVE_RECENT_ITEMS == 4
    assert HypothesisConfig.IDEATION_USE_BENCHMARK_CONTRACT is True
    assert HypothesisConfig.IDEATION_FINALIZE_REQUIRE_GROUNDING is True


def test_build_ideation_benchmark_contract_context_includes_resolution_guardrail():
    workflow = _build_workflow_stub()

    context = workflow._build_ideation_benchmark_contract_context(
        {
            "resolution_status": "fallback",
            "resolution_reason": "adjacent_reference_match",
            "protocol": {
                "task": "multi_state_structure_prediction",
                "dataset_or_benchmark": "apo_holo_paired_set",
                "metric": "rmsd_mean",
            },
            "selected_target": {
                "model_name": "BioEmu",
                "comparability": "adjacent",
            },
        }
    )

    assert "Resolution status: fallback" in context
    assert "Task: multi_state_structure_prediction" in context
    assert "Dataset or benchmark: apo_holo_paired_set" in context
    assert "Target metric: rmsd_mean" in context
    assert "Comparable baseline target: BioEmu" in context
    assert "do not present adjacent or fallback benchmark evidence" in context


def test_build_ideation_archive_context_adds_orthogonal_mutation_contract():
    workflow = _build_workflow_stub()

    archive_context = workflow._build_ideation_archive_context(
        [_structured_draft("Candidate One", "retrieval")],
        strategy={
            "angle": "data_driven",
            "description": "Data-centric",
            "focus": "Distinct mechanism",
        },
    )

    assert "Avoid reusing the same mechanism family" in archive_context
    assert "Candidate One" in archive_context
    assert "Mutation families already used: architecture_and_representation, retrieval_and_external_context" in archive_context
    assert "Required orthogonal exploration contract for the next candidate:" in archive_context
    assert "Required orthogonal exploration sector: data_and_input_processing" in archive_context
    assert "Keep the backbone close to the accepted drafts" in archive_context


def test_infer_ideation_dominant_mutation_family_is_stable_for_representative_track_drafts():
    workflow = _build_workflow_stub()
    anchor_draft = {
        **_structured_draft("Anchor Candidate", "contrastive"),
        "mechanism_tags": ["contrastive supervision", "adapter"],
        "implementation_diff": [
            "Add a contrastive objective with paired-state supervision to the baseline.",
            "Keep the module footprint small and benchmark-grounded.",
        ],
    }
    orthogonal_draft = {
        **_structured_draft("Orthogonal Candidate", "state token"),
        "mechanism_tags": ["state token", "adapter"],
        "implementation_diff": [
            "Inject a state token pairing stage into the input preprocessing path.",
            "Keep the backbone unchanged and narrow the benchmark slice.",
        ],
    }
    wildcard_draft = {
        **_structured_draft("Wildcard Candidate", "external memory"),
        "mechanism_tags": ["external memory", "adapter"],
        "implementation_diff": [
            "Use retrieval over a small external memory of structural templates.",
            "Keep the added module lightweight and benchmark-grounded.",
        ],
    }

    assert workflow._infer_ideation_dominant_mutation_family(anchor_draft) == "objective_and_loss"
    assert workflow._infer_ideation_dominant_mutation_family(orthogonal_draft) == "data_and_input_processing"
    assert workflow._infer_ideation_dominant_mutation_family(wildcard_draft) == "retrieval_and_external_context"


def test_select_ideation_orthogonal_mutation_family_uses_cross_domain_priority_order():
    workflow = _build_workflow_stub()
    retrieval_draft = {
        **_structured_draft("Wildcard Candidate", "external memory"),
        "mechanism_tags": ["external memory", "adapter"],
        "implementation_diff": [
            "Use retrieval over a small external memory of structural templates.",
            "Keep the module lightweight and benchmark-grounded.",
        ],
    }
    data_draft = {
        **_structured_draft("Orthogonal Candidate", "state token"),
        "mechanism_tags": ["state token", "adapter"],
        "implementation_diff": [
            "Inject a state token pairing stage into the input preprocessing path.",
            "Keep the backbone unchanged and the scope narrow.",
        ],
    }

    target_family = workflow._select_ideation_orthogonal_mutation_family(
        [retrieval_draft, data_draft],
        strategy={"angle": "cross_domain"},
    )

    assert target_family == "objective_and_loss"


def test_build_ideation_candidate_track_profile_assigns_anchor_orthogonal_wildcard_slots():
    workflow = _build_workflow_stub()
    strategies = workflow.generator._get_diversity_strategies()

    anchor_track = workflow._build_ideation_candidate_track_profile(0, strategies)
    orthogonal_track = workflow._build_ideation_candidate_track_profile(1, strategies)
    wildcard_track = workflow._build_ideation_candidate_track_profile(2, strategies)

    assert anchor_track["track_id"] == "anchor"
    assert anchor_track["strategy"]["angle"] == "first_principles"
    assert "maximally conservative" in anchor_track["policy_summary"]
    assert anchor_track["named_comparator_required"] is True

    assert orthogonal_track["track_id"] == "orthogonal"
    assert orthogonal_track["strategy"]["angle"] == "data_driven"
    assert orthogonal_track["archive_orthogonal_pressure"] == "required"
    assert orthogonal_track["target_mutation_family"] == ""
    assert orthogonal_track["target_mutation_family_enforcement_mode"] == "awaiting_reference_pool"
    assert orthogonal_track["scientific_lens_mode"] == "required"
    assert any(
        "required orthogonal exploration sector" in requirement.lower()
        for requirement in orthogonal_track["requirements"]
    )

    assert wildcard_track["track_id"] == "wildcard"
    assert wildcard_track["strategy"]["angle"] == "first_principles"
    assert wildcard_track["target_mutation_family"] == ""
    assert wildcard_track["target_mutation_family_enforcement_mode"] == "awaiting_reference_pool"
    assert wildcard_track["scientific_lens_mode"] == "required"
    assert any(
        "concrete comparator or baseline" in requirement.lower()
        for requirement in wildcard_track["requirements"]
    )
    assert wildcard_track["benchmark_plan_required"] is True


def test_build_ideation_archive_context_adds_scientific_lens_contract_for_later_tracks():
    workflow = _build_workflow_stub()
    track_profile = workflow._build_ideation_candidate_track_profile(
        1,
        workflow.generator._get_diversity_strategies(),
    )
    scientific_lens = workflow._select_ideation_scientific_lens(
        [_structured_draft("Candidate One", "retrieval")],
        track_profile=track_profile,
        literature_review="Open Gaps: zero-shot generalization; dynamic interaction / induced-fit behavior",
    )

    archive_context = workflow._build_ideation_archive_context(
        [
            {
                **_structured_draft("Candidate One", "retrieval"),
                "scientific_lens": "conformational heterogeneity",
            }
        ],
        strategy=track_profile["strategy"],
        track_profile=track_profile,
        literature_review="Open Gaps: zero-shot generalization; dynamic interaction / induced-fit behavior",
        scientific_lens=scientific_lens,
    )

    assert "Required orthogonal exploration contract for the next candidate:" in archive_context
    assert "Required scientific lens for this candidate:" in archive_context
    assert "Required scientific lens: zero-shot generalization" in archive_context
    assert "Scientific lenses already covered: conformational heterogeneity" in archive_context


def test_build_ideation_rejected_archive_context_compresses_failure_patterns():
    workflow = _build_workflow_stub()
    track_profile = workflow._build_ideation_candidate_track_profile(
        2,
        workflow.generator._get_diversity_strategies(),
    )
    rejected_records = [
        workflow._build_ideation_rejected_draft_record(
            _structured_draft("Candidate One", "retrieval"),
            rejection_stage="initial_grounding",
            rejection_reason="grounding_tier_d_no_rescue",
        ),
        workflow._build_ideation_rejected_draft_record(
            _structured_draft("Candidate Two", "spectral_router"),
            rejection_stage="reflection_grounding",
            rejection_reason="repeated_high_overlap_grounding",
        ),
    ]

    rejected_context = workflow._build_ideation_rejected_archive_context(
        rejected_records,
        track_profile=track_profile,
    )

    assert "Same-run rejected-pattern guidance:" in rejected_context
    assert "Rejected pattern 1: title=Candidate One" in rejected_context
    assert "reason=grounding_tier_d_no_rescue" in rejected_context
    assert "reason=repeated_high_overlap_grounding" in rejected_context
    assert "Mechanism families already rejected in this run:" in rejected_context
    assert "retrieval_and_external_context" in rejected_context
    assert "Failure modes already observed:" in rejected_context
    assert "Benchmark anchors already tied to rejected patterns:" in rejected_context
    assert _structured_draft("Candidate One", "retrieval")["short_hypothesis"] not in rejected_context


def test_generate_initial_hypotheses_uses_legacy_direct_path_when_ideation_disabled(monkeypatch):
    workflow = _build_workflow_stub()
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_LOOP_ENABLED", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_USE_BENCHMARK_CONTRACT", True)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="",
        benchmark_evidence_bundle={
            "resolution_status": "resolved",
            "protocol": {
                "task": "single_state_structure_prediction",
                "dataset_or_benchmark": "cameo",
                "metric": "tm_score",
            },
        },
        hypothesis_stage_metrics=metrics,
    )

    assert gen_error == "success"
    assert hypotheses_raw.startswith("--- Hypothesis 1 ---")
    assert metrics["branch_decisions"]["generation_strategy"] == "legacy_direct"
    assert metrics["branch_decisions"]["ideation_scaffold_fallback_used"] is False
    assert metrics["branch_decisions"]["ideation_benchmark_contract_injected"] is False
    assert "[Benchmark Contract]" not in workflow.domain_adapter.last_literature_context


def test_generate_initial_hypotheses_uses_ideation_loop_and_threads_archive_and_benchmark_context(monkeypatch):
    anchor_draft = _structured_draft("Candidate One", "retrieval")
    anchor_draft["primary_baseline"] = "BioEmu"
    orthogonal_draft = _data_input_structured_draft("Candidate Two")
    orthogonal_draft["primary_baseline"] = "BioEmu"
    orthogonal_draft["benchmark_plan"] = {
        "task": "single_state_structure_prediction",
        "dataset_or_benchmark": "cameo",
        "metric": "tm_score",
    }
    generator = _GeneratorStub(
        draft_responses=[
            anchor_draft,
            orthogonal_draft,
        ],
        finalize_responses=[
            _markdown_for_title("Candidate One"),
            _markdown_for_title("Candidate Two"),
        ],
    )
    workflow = _build_workflow_stub(generator=generator)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_LOOP_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_USE_BENCHMARK_CONTRACT", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_ARCHIVE_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_ARCHIVE_RECENT_ITEMS", 4)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 1)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_GROUNDING_TOP_K", 3)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", True)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 2)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses(
        original_goal="Improve protein structure prediction",
        goal="Improve protein structure prediction with benchmark-grounded candidates",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle={
            "resolution_status": "fallback",
            "resolution_reason": "adjacent_reference_match",
            "protocol": {
                "task": "multi_state_structure_prediction",
                "dataset_or_benchmark": "apo_holo_paired_set",
                "metric": "rmsd_mean",
            },
            "selected_target": {
                "model_name": "BioEmu",
                "comparability": "adjacent",
            },
        },
        hypothesis_stage_metrics=metrics,
    )

    assert gen_error == "success"
    hypotheses = workflow._parse_hypotheses_from_generation_output(hypotheses_raw)
    assert len(hypotheses) == 2
    assert metrics["branch_decisions"]["generation_strategy"] == "ideation_loop"
    assert metrics["branch_decisions"]["ideation_scaffold_fallback_used"] is False
    assert metrics["branch_decisions"]["ideation_benchmark_contract_injected"] is True
    assert metrics["branch_decisions"]["ideation_finalized_count"] == 2
    assert metrics["branch_decisions"]["ideation_structured_hypothesis_count"] == 2
    assert metrics["branch_decisions"]["ideation_legacy_supplement_hypothesis_count"] == 0
    assert metrics["branch_decisions"]["ideation_remaining_deficit_after_structured"] == 0
    assert metrics["branch_decisions"]["ideation_legacy_supplement_invoked"] is False
    assert metrics["branch_decisions"]["ideation_legacy_supplement_duplicate_rejection_count"] == 0
    assert metrics["branch_decisions"]["ideation_final_hypothesis_count"] == 2
    assert metrics["branch_decisions"]["ideation_final_pool_outcome"] == "full"
    hypothesis_stage_brief = workflow._last_hypothesis_stage_brief
    assert hypothesis_stage_brief["goal_frame"]["goal"].startswith(
        "Improve protein structure prediction with benchmark-grounded candidates"
    )
    assert hypothesis_stage_brief["domain_frame"]["domain_key"] == "protein_structure"
    assert hypothesis_stage_brief["benchmark_frame"]["resolution_status"] == "fallback"
    assert "[Historical Hypothesis Memory]" in workflow.domain_adapter.last_literature_context
    assert "[Hypothesis Stage Brief]" in workflow.domain_adapter.last_literature_context
    assert "[Benchmark Contract]" in workflow.domain_adapter.last_literature_context
    assert "Comparable baseline target: BioEmu" in workflow.domain_adapter.last_literature_context
    assert generator.generate_structured_calls[0]["archive_context"] == ""
    assert "Candidate One" in generator.generate_structured_calls[1]["archive_context"]
    assert "retrieval" in generator.generate_structured_calls[1]["archive_context"]
    assert "Required orthogonal exploration contract for the next candidate:" in generator.generate_structured_calls[1]["archive_context"]
    assert "Required orthogonal exploration sector: data_and_input_processing" in generator.generate_structured_calls[1]["archive_context"]
    assert "Required scientific lens for this candidate:" in generator.generate_structured_calls[1]["archive_context"]
    assert generator.generate_structured_calls[1]["negative_guidance_context"] == ""
    assert "[Benchmark Contract]" in generator.finalize_calls[0]["benchmark_contract"]
    assert "Task: multi_state_structure_prediction" in generator.finalize_calls[0]["benchmark_contract"]
    assert "Dataset or benchmark: apo_holo_paired_set" in generator.finalize_calls[0]["benchmark_contract"]
    assert "Target metric: rmsd_mean" in generator.finalize_calls[0]["benchmark_contract"]
    assert "Evidence comparability: adjacent" in generator.finalize_calls[0]["benchmark_contract"]
    assert generator.reflect_calls[0]["novelty_grounding"].startswith("Novelty risk:")
    assert generator.generate_structured_calls[0]["track_profile"]["track_id"] == "anchor"
    assert generator.generate_structured_calls[1]["track_profile"]["track_id"] == "orthogonal"


def test_generate_initial_hypotheses_threads_stage_brief_guardrails_into_track_profile_requirements(
    monkeypatch,
):
    anchor_draft = _structured_draft("Candidate One", "retrieval")
    generator = _GeneratorStub(
        draft_responses=[anchor_draft],
        finalize_responses=[_markdown_for_title("Candidate One")],
    )
    workflow = _build_workflow_stub(generator=generator)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_LOOP_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_USE_BENCHMARK_CONTRACT", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_ARCHIVE_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", False)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 1)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses(
        original_goal="Improve protein structure prediction",
        goal="Improve protein structure prediction with benchmark-grounded candidates",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle={
            "resolution_status": "fallback",
            "resolution_reason": "adjacent_reference_match",
            "protocol": {
                "task": "multi_state_structure_prediction",
                "dataset_or_benchmark": "apo_holo_paired_set",
                "metric": "rmsd_mean",
            },
            "selected_target": {
                "model_name": "BioEmu",
                "comparability": "adjacent",
            },
        },
        hypothesis_stage_metrics=metrics,
    )

    assert gen_error == "success"
    assert hypotheses_raw
    track_requirements = generator.generate_structured_calls[0]["track_profile"]["requirements"]
    assert any(
        "Preserve these stage-brief anchors when concretizing the draft:" in requirement
        for requirement in track_requirements
    )
    assert any("multi_state_structure_prediction" in requirement for requirement in track_requirements)
    assert any("apo_holo_paired_set" in requirement for requirement in track_requirements)
    assert any("rmsd_mean" in requirement for requirement in track_requirements)
    assert any("BioEmu" in requirement for requirement in track_requirements)
    assert any(
        "Follow this stage-brief evidence policy:" in requirement
        for requirement in track_requirements
    )
    assert any(
        "Honor these stage-brief MVP requirements:" in requirement
        for requirement in track_requirements
    )
    assert any(
        "Define the first MVP success test on multi_state_structure_prediction / apo_holo_paired_set using rmsd_mean."
        in requirement
        for requirement in track_requirements
    )
    assert any(
        "Name BioEmu as the first MVP comparator" in requirement
        for requirement in track_requirements
    )


def test_generate_initial_hypotheses_relaxes_non_anchor_protocol_lock_for_broad_goal_under_adjacent_contract(
    monkeypatch,
):
    anchor_draft = _structured_draft("Candidate One", "retrieval")
    anchor_draft["primary_baseline"] = "BioEmu"
    orthogonal_draft = _data_input_structured_draft("Candidate Two")
    orthogonal_draft["benchmark_plan"] = {
        "task": "single_state_structure_prediction",
        "dataset_or_benchmark": "cameo",
        "metric": "tm_score",
    }
    generator = _GeneratorStub(
        draft_responses=[anchor_draft, orthogonal_draft],
        finalize_responses=[
            _markdown_for_title("Candidate One"),
            _markdown_for_title("Candidate Two"),
        ],
    )
    workflow = _build_workflow_stub(generator=generator)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_LOOP_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_USE_BENCHMARK_CONTRACT", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_ARCHIVE_ENABLED", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", False)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 2)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses(
        original_goal="Improve protein structure prediction",
        goal="Improve protein structure prediction with benchmark-grounded candidates",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle={
            "resolution_status": "fallback",
            "resolution_reason": "adjacent_reference_match",
            "protocol": {
                "task": "multi_state_structure_prediction",
                "dataset_or_benchmark": "apo_holo_paired_set",
                "metric": "rmsd_mean",
            },
            "selected_target": {
                "model_name": "BioEmu",
                "comparability": "adjacent",
            },
        },
        hypothesis_stage_metrics=metrics,
    )

    assert gen_error == "success"
    assert hypotheses_raw
    anchor_profile = generator.generate_structured_calls[0]["track_profile"]
    orthogonal_profile = generator.generate_structured_calls[1]["track_profile"]
    assert anchor_profile["stable_frame"]["task_family"] == "multi_state_structure_prediction"
    assert orthogonal_profile["stable_frame"]["task_family"] == "single_state_structure_prediction"
    assert orthogonal_profile["stable_frame"]["dataset_family"] == "cameo"
    assert orthogonal_profile["stable_frame"]["metric_family"] == "tm_score"
    assert orthogonal_profile["stable_frame"]["baseline_family"] == ""
    anchor_requirements = anchor_profile["requirements"]
    orthogonal_requirements = orthogonal_profile["requirements"]
    assert any(
        "Preserve these stage-brief anchors when concretizing the draft:" in requirement
        for requirement in anchor_requirements
    )
    assert not any(
        "Preserve these stage-brief anchors when concretizing the draft:" in requirement
        for requirement in orthogonal_requirements
    )
    assert any(
        "Exploratory non-anchor slots may use one of these benchmark-grounded protocol candidates:"
        in requirement
        for requirement in orthogonal_requirements
    )
    assert any(
        "single_state_structure_prediction / cameo / tm_score" in requirement
        for requirement in orthogonal_requirements
    )
    assert any(
        "protein_docking / cameo / tm_score" in requirement
        for requirement in orthogonal_requirements
    )


def test_generate_initial_hypotheses_rejects_off_contract_draft_before_grounding(
    monkeypatch,
):
    off_contract_draft = _structured_draft("Candidate One Drifted", "retrieval")
    off_contract_draft["benchmark_plan"] = {
        "task": "single_state_structure_prediction",
        "dataset_or_benchmark": "cameo",
        "metric": "tm_score",
    }
    generator = _GeneratorStub(draft_responses=[off_contract_draft])
    librarian = _LibrarianStub()
    workflow = _build_workflow_stub(generator=generator, librarian=librarian)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_SLOT_ATTEMPT_BUDGETS", [1])
    monkeypatch.setattr(HypothesisConfig, "IDEATION_OVERFLOW_ATTEMPTS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_QUALITY_GATE_ENABLED", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", True)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 1)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses_with_ideation_loop(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle={
            "resolution_status": "fallback",
            "protocol": {
                "task": "multi_state_structure_prediction",
                "dataset_or_benchmark": "apo_holo_paired_set",
                "metric": "rmsd_mean",
            },
        },
        hypothesis_stage_metrics=metrics,
        include_benchmark_contract=True,
    )

    assert hypotheses_raw is None
    assert gen_error == "ideation_failed"
    assert len(librarian.calls) == 0
    assert len(generator.finalize_calls) == 0
    assert metrics["branch_decisions"]["ideation_candidate_discard_count"] == 1
    assert metrics["branch_decisions"]["ideation_benchmark_contract_rejection_count"] == 1
    assert metrics["branch_decisions"]["ideation_last_benchmark_contract_violation_reason"] == "task_mismatch"


def test_generate_initial_hypotheses_uses_bounded_anchor_first_pass_contract_rescue_for_text_mismatch(
    monkeypatch,
):
    drifting_anchor_draft = _structured_draft("Candidate One", "retrieval")
    drifting_anchor_draft["primary_baseline"] = "BioEmu"
    drifting_anchor_draft["title"] = "Single-state CAMEO adapter for fast structure prediction"
    drifting_anchor_draft["short_hypothesis"] = (
        "A single-state CAMEO adapter can improve the BioEmu baseline with bounded compute."
    )
    repaired_anchor_draft = deepcopy(drifting_anchor_draft)
    repaired_anchor_draft["title"] = "BioEmu adapter for multi-state apo/holo structure prediction"
    repaired_anchor_draft["short_hypothesis"] = (
        "A BioEmu adapter can improve multi-state apo/holo structure prediction with bounded compute."
    )
    generator = _GeneratorStub(
        draft_responses=[drifting_anchor_draft],
        reflect_responses=[repaired_anchor_draft],
        finalize_responses=[_markdown_for_title("Candidate One")],
    )
    librarian = _LibrarianStub(
        reports=[_novelty_report("low", grounding_confidence="high", retrieval_hit_count=3)]
    )
    workflow = _build_workflow_stub(generator=generator, librarian=librarian)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_SLOT_ATTEMPT_BUDGETS", [1])
    monkeypatch.setattr(HypothesisConfig, "IDEATION_OVERFLOW_ATTEMPTS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_QUALITY_GATE_ENABLED", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", True)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 1)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses_with_ideation_loop(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle={
            "resolution_status": "fallback",
            "protocol": {
                "task": "multi_state_structure_prediction",
                "dataset_or_benchmark": "apo_holo_paired_set",
                "metric": "rmsd_mean",
            },
            "selected_target": {"model_name": "BioEmu", "comparability": "adjacent"},
        },
        hypothesis_stage_metrics=metrics,
        include_benchmark_contract=True,
    )

    assert gen_error == "success"
    assert "Candidate One" in hypotheses_raw
    assert len(generator.reflect_calls) == 1
    assert "ANCHOR FIRST-PASS CONTRACT RESCUE DIRECTIVE:" in generator.reflect_calls[0]["novelty_grounding"]
    assert "title_task_family_mismatch" in generator.reflect_calls[0]["novelty_grounding"]
    assert "Edit the current anchor draft in place instead of proposing a new candidate." in generator.reflect_calls[0]["novelty_grounding"]
    assert len(librarian.calls) == 1
    assert librarian.calls[0]["draft"]["title"] == repaired_anchor_draft["title"]
    assert len(generator.finalize_calls) == 1
    assert metrics["branch_decisions"]["ideation_anchor_contract_rescue_attempt_count"] == 1
    assert metrics["branch_decisions"]["ideation_anchor_contract_rescue_success_count"] == 1
    assert metrics["branch_decisions"]["ideation_anchor_contract_rescue_failure_count"] == 0
    assert metrics["branch_decisions"]["ideation_last_anchor_contract_rescue_violation_reason"] == "title_task_family_mismatch"
    assert metrics["branch_decisions"]["ideation_last_anchor_contract_rescue_failure_reason"] == ""
    assert metrics["branch_decisions"]["ideation_last_anchor_contract_rescue_fallback_used"] is False
    assert metrics["branch_decisions"]["ideation_benchmark_contract_rejection_count"] == 0
    assert metrics["branch_decisions"]["ideation_candidate_discard_count"] == 0
    assert metrics["branch_decisions"]["ideation_finalized_count"] == 1


def test_attempt_anchor_first_pass_contract_rescue_uses_deterministic_fallback_on_overflow_text_mismatch():
    workflow = _build_workflow_stub(generator=_GeneratorStub())
    metrics = workflow._initialize_hypothesis_stage_metrics()
    benchmark_evidence_bundle = {
        "resolution_status": "fallback",
        "protocol": {
            "task": "multi_state_structure_prediction",
            "dataset_or_benchmark": "apo_holo_paired_set",
            "metric": "rmsd_mean",
        },
        "selected_target": {
            "model_name": "BioEmu",
            "comparability": "adjacent",
        },
    }
    contract_snapshot = workflow._build_ideation_benchmark_contract_snapshot(
        benchmark_evidence_bundle
    )
    strategies = workflow.generator._get_diversity_strategies()
    track_profile = workflow._build_ideation_candidate_track_profile(0, strategies)
    drifting_anchor_draft = _structured_draft("Candidate One", "retrieval")
    drifting_anchor_draft["primary_baseline"] = "BioEmu"
    drifting_anchor_draft["title"] = "Single-state CAMEO adapter for fast structure prediction"
    drifting_anchor_draft["short_hypothesis"] = (
        "A single-state CAMEO adapter can improve the BioEmu baseline with bounded compute."
    )
    stable_frame = workflow._build_ideation_candidate_stable_frame(
        slot_index=0,
        track_profile=track_profile,
        benchmark_contract_snapshot=contract_snapshot,
        scientific_lens="",
    )

    rescue = workflow._attempt_anchor_first_pass_contract_rescue(
        metrics,
        draft=drifting_anchor_draft,
        violation_reason="short_hypothesis_task_family_mismatch",
        track_profile=track_profile,
        benchmark_contract="",
        benchmark_contract_snapshot=contract_snapshot,
        stable_frame=stable_frame,
        archive_context="",
        slot_attempt_count=2,
        overflow_mode=True,
    )

    assert rescue["attempted"] is True
    assert rescue["rescued"] is True
    assert rescue["fallback_used"] is True
    assert rescue["attempt_mode"] == "deterministic_only"
    assert rescue["violation_reason"] == ""
    assert len(workflow.generator.reflect_calls) == 0
    within_contract, violation_reason = workflow._structured_draft_matches_benchmark_contract(
        rescue["draft"],
        contract_snapshot,
        stable_frame,
    )
    assert within_contract is True
    assert violation_reason == ""


def test_generate_initial_hypotheses_allows_metric_family_alias_under_benchmark_contract(
    monkeypatch,
):
    alias_metric_draft = _structured_draft("Candidate One", "retrieval")
    alias_metric_draft["benchmark_plan"]["metric"] = "rmsd"
    generator = _GeneratorStub(
        draft_responses=[alias_metric_draft],
        finalize_responses=[_markdown_for_title("Candidate One")],
    )
    librarian = _LibrarianStub(
        reports=[_novelty_report("low", grounding_confidence="high", retrieval_hit_count=3)]
    )
    workflow = _build_workflow_stub(generator=generator, librarian=librarian)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_SLOT_ATTEMPT_BUDGETS", [1])
    monkeypatch.setattr(HypothesisConfig, "IDEATION_OVERFLOW_ATTEMPTS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_QUALITY_GATE_ENABLED", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", True)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 1)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses_with_ideation_loop(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle={
            "resolution_status": "fallback",
            "protocol": {
                "task": "multi_state_structure_prediction",
                "dataset_or_benchmark": "apo_holo_paired_set",
                "metric": "rmsd_mean",
            },
        },
        hypothesis_stage_metrics=metrics,
        include_benchmark_contract=True,
    )

    assert gen_error == "success"
    assert "Candidate One" in hypotheses_raw
    assert len(librarian.calls) == 1
    assert librarian.calls[0]["draft"]["benchmark_plan"]["metric"] == "rmsd"
    assert metrics["branch_decisions"]["ideation_benchmark_contract_rejection_count"] == 0
    assert metrics["branch_decisions"]["ideation_finalized_count"] == 1


def test_stable_frame_consistency_rejects_title_task_family_drift_before_grounding():
    workflow = _build_workflow_stub()
    draft = _structured_draft("Single-state CAMEO Adapter", "retrieval")
    draft["primary_baseline"] = "BioEmu"
    draft["title"] = "Single-state CAMEO adapter for fast structure prediction"
    draft["short_hypothesis"] = (
        "A single-state CAMEO adapter can improve the BioEmu baseline with bounded compute."
    )
    draft["benchmark_plan"] = {
        "task": "multi_state_structure_prediction",
        "dataset_or_benchmark": "apo_holo_paired_set",
        "metric": "rmsd",
    }
    contract_snapshot = workflow._build_ideation_benchmark_contract_snapshot(
        {
            "resolution_status": "fallback",
            "protocol": {
                "task": "multi_state_structure_prediction",
                "dataset_or_benchmark": "apo_holo_paired_set",
                "metric": "rmsd_mean",
            },
            "selected_target": {"model_name": "BioEmu", "comparability": "adjacent"},
        }
    )
    stable_frame = workflow._build_ideation_candidate_stable_frame(
        slot_index=0,
        track_profile=workflow._build_ideation_candidate_track_profile(
            0,
            workflow.generator._get_diversity_strategies(),
        ),
        benchmark_contract_snapshot=contract_snapshot,
        scientific_lens="",
    )

    within_frame, violation_reason = workflow._structured_draft_matches_benchmark_contract(
        draft,
        contract_snapshot,
        stable_frame,
    )

    assert within_frame is False
    assert violation_reason == "title_task_family_mismatch"


def test_stable_frame_consistency_rejects_baseline_family_drift_before_grounding():
    workflow = _build_workflow_stub()
    draft = _structured_draft("Candidate One", "retrieval")
    draft["primary_baseline"] = "OpenFold"
    contract_snapshot = workflow._build_ideation_benchmark_contract_snapshot(
        {
            "resolution_status": "fallback",
            "protocol": {
                "task": "multi_state_structure_prediction",
                "dataset_or_benchmark": "apo_holo_paired_set",
                "metric": "rmsd_mean",
            },
            "selected_target": {"model_name": "BioEmu", "comparability": "adjacent"},
        }
    )
    stable_frame = workflow._build_ideation_candidate_stable_frame(
        slot_index=0,
        track_profile=workflow._build_ideation_candidate_track_profile(
            0,
            workflow.generator._get_diversity_strategies(),
        ),
        benchmark_contract_snapshot=contract_snapshot,
        scientific_lens="",
    )

    within_frame, violation_reason = workflow._structured_draft_matches_benchmark_contract(
        draft,
        contract_snapshot,
        stable_frame,
    )

    assert within_frame is False
    assert violation_reason == "baseline_family_mismatch"


def test_stable_frame_consistency_allows_host_enforced_mechanism_family_drift_to_reach_target_sector_repair():
    workflow = _build_workflow_stub()
    draft = _structured_draft("Candidate One", "retrieval")
    stable_frame = {
        "slot_id": "slot_2_orthogonal",
        "slot_index": 1,
        "track_id": "orthogonal",
        "task_family": "multi_state_structure_prediction",
        "dataset_family": "apo_holo_paired_set",
        "metric_family": "rmsd_mean",
        "baseline_family": "esmfold",
        "mechanism_family_target": "data_and_input_processing",
        "mechanism_family_enforcement_mode": "host_enforced_required",
        "scientific_lens": "state alignment",
        "evidence_requirement": "frame_aligned",
        "risk_budget": "bounded",
        "repair_budget": 0,
    }

    within_frame, violation_reason = workflow._structured_draft_matches_stable_frame(
        draft,
        stable_frame,
    )

    assert within_frame is True
    assert violation_reason == ""


def test_stable_frame_consistency_allows_wildcard_when_target_family_is_unset():
    workflow = _build_workflow_stub()
    draft = _structured_draft("Candidate Wildcard", "latent_sampler")
    stable_frame = {
        "slot_id": "slot_3_wildcard",
        "slot_index": 2,
        "track_id": "wildcard",
        "task_family": "multi_state_structure_prediction",
        "dataset_family": "apo_holo_paired_set",
        "metric_family": "rmsd_mean",
        "baseline_family": "esmfold",
        "mechanism_family_target": "",
        "mechanism_family_enforcement_mode": "awaiting_reference_pool",
        "scientific_lens": "exploration",
        "evidence_requirement": "frame_aligned",
        "risk_budget": "bounded_wildcard",
        "repair_budget": 1,
    }

    within_frame, violation_reason = workflow._structured_draft_matches_stable_frame(
        draft,
        stable_frame,
    )

    assert within_frame is True
    assert violation_reason == ""


def test_stable_frame_conflict_check_does_not_apply_protein_task_cues_to_climate_domain():
    workflow = _build_workflow_stub()
    workflow.current_domain = "climate_modeling"

    assert (
        workflow._text_conflicts_with_ideation_frame_family(
            "A single deterministic weather forecasting baseline with bounded compute.",
            expected_family="weather_forecasting",
            family_kind="task_family",
        )
        is False
    )
    assert (
        workflow._text_conflicts_with_ideation_frame_family(
            "Evaluate on WeatherBench with RMSE and best-of-K calibration coverage.",
            expected_family="weatherbench",
            family_kind="dataset_family",
        )
        is False
    )


def test_classify_ideation_evidence_tier_distinguishes_a_b_c_d():
    workflow = _build_workflow_stub()

    assert workflow._classify_ideation_evidence_tier(
        _novelty_report("low", grounding_confidence="high", retrieval_hit_count=3)
    ) == "Tier A"
    assert workflow._classify_ideation_evidence_tier(
        _novelty_report("medium", grounding_confidence="high", retrieval_hit_count=2)
    ) == "Tier B"
    assert workflow._classify_ideation_evidence_tier(
        _novelty_report(
            "unknown",
            grounding_confidence="low",
            similar_papers=[],
            retrieval_hit_count=3,
            entity_normalization_warnings=["Sparse grounding entities"],
        )
    ) == "Tier C"
    assert workflow._classify_ideation_evidence_tier(
        _novelty_report("high", grounding_confidence="high", retrieval_hit_count=3)
    ) == "Tier D"


def test_generate_initial_hypotheses_assigns_wildcard_track_to_third_candidate_slot(monkeypatch):
    anchor_draft = _structured_draft("Candidate One", "retrieval")
    anchor_draft["primary_baseline"] = "BioEmu"
    orthogonal_draft = _data_input_structured_draft("Candidate Two")
    orthogonal_draft["primary_baseline"] = "BioEmu"
    orthogonal_draft["benchmark_plan"] = {
        "task": "single_state_structure_prediction",
        "dataset_or_benchmark": "cameo",
        "metric": "tm_score",
    }
    wildcard_draft = _structured_draft("Candidate Three", "latent_sampler")
    wildcard_draft["primary_baseline"] = "BioEmu"
    wildcard_draft["benchmark_plan"] = {
        "task": "single_state_structure_prediction",
        "dataset_or_benchmark": "cameo",
        "metric": "tm_score",
    }
    generator = _GeneratorStub(
        draft_responses=[
            anchor_draft,
            orthogonal_draft,
            wildcard_draft,
        ],
        finalize_responses=[
            _markdown_for_title("Candidate One"),
            _markdown_for_title("Candidate Two"),
            _markdown_for_title("Candidate Three"),
        ],
    )
    workflow = _build_workflow_stub(generator=generator)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_LOOP_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_USE_BENCHMARK_CONTRACT", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_ARCHIVE_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", False)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 3)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle={
            "resolution_status": "fallback",
            "protocol": {
                "task": "multi_state_structure_prediction",
                "dataset_or_benchmark": "apo_holo_paired_set",
                "metric": "rmsd_mean",
            },
            "selected_target": {
                "model_name": "BioEmu",
                "comparability": "adjacent",
            },
        },
        hypothesis_stage_metrics=metrics,
    )

    assert gen_error == "success"
    hypotheses = workflow._parse_hypotheses_from_generation_output(hypotheses_raw)
    assert len(hypotheses) == 3
    assert [call["track_profile"]["track_id"] for call in generator.generate_structured_calls] == [
        "anchor",
        "orthogonal",
        "wildcard",
    ]
    assert generator.generate_structured_calls[2]["track_profile"]["bounded_compute_required"] is True
    assert generator.generate_structured_calls[2]["track_profile"]["named_comparator_required"] is True
    wildcard_frame = generator.generate_structured_calls[2]["track_profile"]["stable_frame"]
    assert wildcard_frame["task_family"] == "single_state_structure_prediction"
    assert wildcard_frame["dataset_family"] == "cameo"
    assert wildcard_frame["metric_family"] == "tm_score"


def test_build_ideation_candidate_stable_frame_downgrades_wildcard_overflow_from_distant_task_to_nearer_protocol():
    workflow = _build_workflow_stub()
    benchmark_evidence_bundle = {
        "resolution_status": "fallback",
        "protocol": {
            "task": "multi_state_structure_prediction",
            "dataset_or_benchmark": "apo_holo_paired_set",
            "metric": "rmsd_mean",
        },
        "selected_target": {
            "model_name": "BioEmu",
            "comparability": "adjacent",
        },
    }
    _, stage_brief = workflow._build_generation_literature_context(
        original_goal="Improve protein docking accuracy",
        goal="Improve protein docking accuracy with a benchmark-grounded candidate",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=benchmark_evidence_bundle,
        include_benchmark_contract=False,
    )
    benchmark_contract_snapshot = workflow._build_ideation_benchmark_contract_snapshot(
        benchmark_evidence_bundle
    )
    strategies = workflow.generator._get_diversity_strategies()
    wildcard_track = workflow._apply_stage_brief_guardrails_to_track_profile(
        workflow._build_ideation_candidate_track_profile(2, strategies),
        stage_brief,
    )

    distant_frame = workflow._build_ideation_candidate_stable_frame(
        slot_index=2,
        track_profile=wildcard_track,
        benchmark_contract_snapshot=benchmark_contract_snapshot,
        hypothesis_stage_brief=stage_brief,
        scientific_lens="",
    )
    downgraded_frame = workflow._build_ideation_candidate_stable_frame(
        slot_index=2,
        track_profile=wildcard_track,
        benchmark_contract_snapshot=benchmark_contract_snapshot,
        hypothesis_stage_brief=stage_brief,
        scientific_lens="",
        slot_policy_state={"wildcard_nearer_protocol_on_overflow": True},
    )

    assert distant_frame["task_family"] == "protein_docking"
    assert distant_frame["dataset_family"] == "cameo"
    assert distant_frame["metric_family"] == "tm_score"
    assert downgraded_frame["task_family"] == "single_state_structure_prediction"
    assert downgraded_frame["dataset_family"] == "cameo"
    assert downgraded_frame["metric_family"] == "tm_score"


def test_generate_initial_hypotheses_threads_stable_frame_into_track_profiles(monkeypatch):
    anchor_draft = _structured_draft("Candidate One", "retrieval")
    anchor_draft["primary_baseline"] = "BioEmu"
    orthogonal_draft = _data_input_structured_draft("Candidate Two")
    orthogonal_draft["primary_baseline"] = "BioEmu"
    generator = _GeneratorStub(
        draft_responses=[
            anchor_draft,
            orthogonal_draft,
        ],
        finalize_responses=[
            _markdown_for_title("Candidate One"),
            _markdown_for_title("Candidate Two"),
        ],
    )
    workflow = _build_workflow_stub(generator=generator)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_LOOP_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_USE_BENCHMARK_CONTRACT", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_ARCHIVE_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", False)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 2)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle={
            "resolution_status": "fallback",
            "protocol": {
                "task": "multi_state_structure_prediction",
                "dataset_or_benchmark": "apo_holo_paired_set",
                "metric": "rmsd_mean",
            },
            "selected_target": {"model_name": "BioEmu", "comparability": "adjacent"},
        },
        hypothesis_stage_metrics=metrics,
    )

    assert gen_error == "success"
    assert len(workflow._parse_hypotheses_from_generation_output(hypotheses_raw)) == 2
    anchor_frame = generator.generate_structured_calls[0]["track_profile"]["stable_frame"]
    orthogonal_frame = generator.generate_structured_calls[1]["track_profile"]["stable_frame"]
    assert anchor_frame["slot_id"] == "slot_1_anchor"
    assert anchor_frame["task_family"] == "multi_state_structure_prediction"
    assert anchor_frame["dataset_family"] == "apo_holo_paired_set"
    assert anchor_frame["metric_family"] == "rmsd_mean"
    assert anchor_frame["baseline_family"] == "bioemu"
    assert orthogonal_frame["slot_id"] == "slot_2_orthogonal"
    assert orthogonal_frame["mechanism_family_target"] == "data_and_input_processing"
    assert orthogonal_frame["scientific_lens"]


def test_generate_initial_hypotheses_records_target_mutation_family_state_in_metrics(monkeypatch):
    anchor_draft = {
        **_structured_draft("Candidate One", "external memory"),
        "mechanism_tags": ["external memory", "adapter"],
        "implementation_diff": [
            "Use retrieval over a small external memory of structural templates.",
            "Keep the added module lightweight and benchmark-grounded.",
        ],
    }
    anchor_draft["primary_baseline"] = "BioEmu"
    orthogonal_draft = {
        **_structured_draft("Candidate Two", "state token"),
        "mechanism_tags": ["state token", "adapter"],
        "implementation_diff": [
            "Inject a state token pairing stage into the input preprocessing path.",
            "Keep the backbone unchanged and the scope narrow.",
        ],
    }
    orthogonal_draft["primary_baseline"] = "BioEmu"
    wildcard_draft = {
        **_structured_draft("Candidate Three", "contrastive"),
        "mechanism_tags": ["contrastive supervision", "adapter"],
        "implementation_diff": [
            "Add a contrastive objective with paired-state supervision to the baseline.",
            "Keep the module footprint small and benchmark-grounded.",
        ],
    }
    wildcard_draft["primary_baseline"] = "BioEmu"
    generator = _GeneratorStub(
        draft_responses=[
            anchor_draft,
            orthogonal_draft,
            wildcard_draft,
        ],
        finalize_responses=[
            _markdown_for_title("Candidate One"),
            _markdown_for_title("Candidate Two"),
            _markdown_for_title("Candidate Three"),
        ],
    )
    librarian = _LibrarianStub(
        reports=[
            _novelty_report("low"),
            _novelty_report("low"),
            _novelty_report("low"),
        ]
    )
    workflow = _build_workflow_stub(generator=generator, librarian=librarian)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_LOOP_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_USE_BENCHMARK_CONTRACT", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_ARCHIVE_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_SLOT_ATTEMPT_BUDGETS", [1, 1, 1])
    monkeypatch.setattr(HypothesisConfig, "IDEATION_OVERFLOW_ATTEMPTS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", True)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 3)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses(
        original_goal="Improve protein structure prediction",
        literature_review="Open gaps: conformational heterogeneity and induced-fit behavior",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle={
            "resolution_status": "fallback",
            "protocol": {
                "task": "multi_state_structure_prediction",
                "dataset_or_benchmark": "apo_holo_paired_set",
                "metric": "rmsd_mean",
            },
            "selected_target": {
                "model_name": "BioEmu",
                "comparability": "adjacent",
            },
        },
        hypothesis_stage_metrics=metrics,
    )

    assert gen_error == "success"
    assert len(workflow._parse_hypotheses_from_generation_output(hypotheses_raw)) == 3
    assert generator.generate_structured_calls[1]["track_profile"]["target_mutation_family"] == "data_and_input_processing"
    assert (
        generator.generate_structured_calls[1]["track_profile"]["target_mutation_family_enforcement_mode"]
        == "host_enforced_required"
    )
    assert generator.generate_structured_calls[2]["track_profile"]["target_mutation_family"] == "architecture_and_representation"
    assert (
        generator.generate_structured_calls[2]["track_profile"]["target_mutation_family_enforcement_mode"]
        == "prompt_only_preferred"
    )
    assert len(generator.reflect_calls) == 0

    track_snapshots = metrics["branch_decisions"]["ideation_track_state_snapshots"]
    assert [snapshot["track_id"] for snapshot in track_snapshots] == [
        "anchor",
        "orthogonal",
        "wildcard",
    ]
    assert track_snapshots[0]["target_mutation_family"] == ""
    assert track_snapshots[0]["target_mutation_family_enforcement_mode"] == "disabled"
    assert track_snapshots[1]["target_mutation_family"] == "data_and_input_processing"
    assert track_snapshots[1]["accepted_dominant_mutation_families"] == [
        "retrieval_and_external_context"
    ]
    assert track_snapshots[2]["target_mutation_family"] == "architecture_and_representation"
    assert track_snapshots[2]["accepted_dominant_mutation_families"] == [
        "retrieval_and_external_context",
        "data_and_input_processing",
    ]
    assert (
        metrics["branch_decisions"]["ideation_last_track_state_snapshot"]["track_id"]
        == "wildcard"
    )


def test_batch2_orthogonal_host_enforcement_blocks_off_target_prompt_drift_before_grounding(
    monkeypatch,
):
    anchor_draft = {
        **_structured_draft("Candidate One", "external memory"),
        "mechanism_tags": ["external memory", "adapter"],
        "implementation_diff": [
            "Use retrieval over a small external memory of structural templates.",
            "Keep the added module lightweight and benchmark-grounded.",
        ],
    }
    anchor_draft["primary_baseline"] = "BioEmu"
    off_target_orthogonal_draft = {
        **_structured_draft("Candidate Two", "retrieval memory"),
        "mechanism_tags": ["retrieval memory", "adapter"],
        "implementation_diff": [
            "Add retrieval over a compact external memory bank for candidate conditioning.",
            "Keep the comparator explicit and the MVP bounded.",
        ],
    }
    off_target_orthogonal_draft["primary_baseline"] = "BioEmu"
    generator = _GeneratorStub(
        draft_responses=[
            anchor_draft,
            off_target_orthogonal_draft,
        ],
        finalize_responses=[
            _markdown_for_title("Candidate One"),
            _markdown_for_title("Candidate Two"),
        ],
    )
    librarian = _LibrarianStub(
        reports=[
            _novelty_report("low"),
            _novelty_report("low"),
        ]
    )
    workflow = _build_workflow_stub(generator=generator, librarian=librarian)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_LOOP_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_USE_BENCHMARK_CONTRACT", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_ARCHIVE_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_SLOT_ATTEMPT_BUDGETS", [1, 1])
    monkeypatch.setattr(HypothesisConfig, "IDEATION_OVERFLOW_ATTEMPTS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", True)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 2)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses_with_ideation_loop(
        original_goal="Improve protein structure prediction",
        literature_review="Open gaps: conformational heterogeneity and induced-fit behavior",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle={
            "resolution_status": "fallback",
            "protocol": {
                "task": "multi_state_structure_prediction",
                "dataset_or_benchmark": "apo_holo_paired_set",
                "metric": "rmsd_mean",
            },
            "selected_target": {
                "model_name": "BioEmu",
                "comparability": "adjacent",
            },
        },
        hypothesis_stage_metrics=metrics,
        include_benchmark_contract=False,
    )

    assert gen_error == "success"
    hypotheses = workflow._parse_hypotheses_from_generation_output(hypotheses_raw)
    assert len(hypotheses) == 1
    assert "Candidate One" in hypotheses[0]
    assert generator.generate_structured_calls[1]["track_profile"]["track_id"] == "orthogonal"
    assert generator.generate_structured_calls[1]["track_profile"]["target_mutation_family"] == "data_and_input_processing"
    assert (
        generator.generate_structured_calls[1]["track_profile"]["target_mutation_family_enforcement_mode"]
        == "host_enforced_required"
    )
    assert (
        workflow._infer_ideation_dominant_mutation_family(off_target_orthogonal_draft)
        == "retrieval_and_external_context"
    )
    assert len(generator.reflect_calls) == 1
    assert "ORTHOGONAL TARGET-SECTOR DIRECTIVE:" in generator.reflect_calls[0]["novelty_grounding"]
    assert len(librarian.calls) == 1
    assert librarian.calls[0]["draft"]["title"] == "Candidate One"
    assert metrics["branch_decisions"]["ideation_orthogonal_sector_repair_count"] == 1
    assert metrics["branch_decisions"]["ideation_orthogonal_sector_rejection_count"] == 1
    assert metrics["branch_decisions"]["ideation_finalized_count"] == 1


def test_generate_initial_hypotheses_repairs_off_target_orthogonal_before_grounding(monkeypatch):
    anchor_draft = {
        **_structured_draft("Candidate One", "external memory"),
        "mechanism_tags": ["external memory", "adapter"],
        "implementation_diff": [
            "Use retrieval over a small external memory of structural templates.",
            "Keep the added module lightweight and benchmark-grounded.",
        ],
    }
    anchor_draft["primary_baseline"] = "BioEmu"
    off_target_orthogonal_draft = {
        **_structured_draft("Candidate Two", "retrieval memory"),
        "mechanism_tags": ["retrieval memory", "adapter"],
        "implementation_diff": [
            "Add retrieval over a compact external memory bank for candidate conditioning.",
            "Keep the comparator explicit and the MVP bounded.",
        ],
    }
    off_target_orthogonal_draft["primary_baseline"] = "BioEmu"
    repaired_orthogonal_draft = {
        **_structured_draft("Candidate Two Repaired", "state token"),
        "mechanism_tags": ["state token", "adapter"],
        "implementation_diff": [
            "Inject a state token pairing stage into the input preprocessing path.",
            "Keep the comparator explicit and the MVP bounded.",
        ],
    }
    repaired_orthogonal_draft["primary_baseline"] = "BioEmu"
    generator = _GeneratorStub(
        draft_responses=[
            anchor_draft,
            off_target_orthogonal_draft,
        ],
        reflect_responses=[repaired_orthogonal_draft],
        finalize_responses=[
            _markdown_for_title("Candidate One"),
            _markdown_for_title("Candidate Two Repaired"),
        ],
    )
    librarian = _LibrarianStub(
        reports=[
            _novelty_report("low"),
            _novelty_report("low"),
        ]
    )
    workflow = _build_workflow_stub(generator=generator, librarian=librarian)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_LOOP_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_USE_BENCHMARK_CONTRACT", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_ARCHIVE_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_SLOT_ATTEMPT_BUDGETS", [1, 1])
    monkeypatch.setattr(HypothesisConfig, "IDEATION_OVERFLOW_ATTEMPTS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", True)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 2)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses_with_ideation_loop(
        original_goal="Improve protein structure prediction",
        literature_review="Open gaps: conformational heterogeneity and induced-fit behavior",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle={
            "resolution_status": "fallback",
            "protocol": {
                "task": "multi_state_structure_prediction",
                "dataset_or_benchmark": "apo_holo_paired_set",
                "metric": "rmsd_mean",
            },
            "selected_target": {
                "model_name": "BioEmu",
                "comparability": "adjacent",
            },
        },
        hypothesis_stage_metrics=metrics,
        include_benchmark_contract=False,
    )

    assert gen_error == "success"
    hypotheses = workflow._parse_hypotheses_from_generation_output(hypotheses_raw)
    assert len(hypotheses) == 2
    assert len(generator.reflect_calls) == 1
    assert "ORTHOGONAL TARGET-SECTOR DIRECTIVE:" in generator.reflect_calls[0]["novelty_grounding"]
    assert "Required target mechanism family: data_and_input_processing" in generator.reflect_calls[0]["novelty_grounding"]
    assert len(librarian.calls) == 2
    assert librarian.calls[1]["draft"]["title"] == "Candidate Two Repaired"
    assert (
        workflow._infer_ideation_dominant_mutation_family(librarian.calls[1]["draft"])
        == "data_and_input_processing"
    )
    assert metrics["branch_decisions"]["ideation_orthogonal_sector_repair_count"] == 1
    assert metrics["branch_decisions"]["ideation_orthogonal_sector_rejection_count"] == 0
    assert metrics["branch_decisions"]["ideation_finalized_count"] == 2


def test_generate_initial_hypotheses_advances_across_slots_even_when_anchor_slot_fails(monkeypatch):
    orthogonal_draft = _structured_draft("Candidate Two", "spectral_router")
    orthogonal_draft["primary_baseline"] = "BioEmu"
    wildcard_draft = _structured_draft("Candidate Three", "latent_sampler")
    wildcard_draft["primary_baseline"] = "BioEmu"
    generator = _GeneratorStub(
        draft_responses=[
            {},
            orthogonal_draft,
            wildcard_draft,
        ],
        finalize_responses=[
            _markdown_for_title("Candidate Two"),
            _markdown_for_title("Candidate Three"),
        ],
    )
    workflow = _build_workflow_stub(generator=generator)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_LOOP_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_USE_BENCHMARK_CONTRACT", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_ARCHIVE_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_SLOT_ATTEMPT_BUDGETS", [1, 1, 1])
    monkeypatch.setattr(HypothesisConfig, "IDEATION_OVERFLOW_ATTEMPTS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", False)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 3)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses_with_ideation_loop(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle={
            "resolution_status": "fallback",
            "protocol": {
                "task": "multi_state_structure_prediction",
                "dataset_or_benchmark": "apo_holo_paired_set",
                "metric": "rmsd_mean",
            },
            "selected_target": {
                "model_name": "BioEmu",
                "comparability": "adjacent",
            },
        },
        hypothesis_stage_metrics=metrics,
        include_benchmark_contract=False,
    )

    assert gen_error == "success"
    hypotheses = workflow._parse_hypotheses_from_generation_output(hypotheses_raw)
    assert len(hypotheses) == 2
    assert "Candidate Two" in hypotheses[0]
    assert "Candidate Three" in hypotheses[1]
    assert [call["track_profile"]["track_id"] for call in generator.generate_structured_calls] == [
        "anchor",
        "orthogonal",
        "wildcard",
    ]
    assert generator.generate_structured_calls[1]["track_profile"]["construction_mode"] == "conservative_backfill"
    assert generator.generate_structured_calls[1]["track_profile"]["archive_orthogonal_pressure"] == "ignore_if_needed"
    assert generator.generate_structured_calls[1]["track_profile"]["scientific_lens_mode"] == "none"
    assert generator.generate_structured_calls[2]["track_profile"]["construction_mode"] == "conservative_backfill"
    assert metrics["branch_decisions"]["ideation_slot_attempt_counts"] == [1, 1, 1]
    assert metrics["branch_decisions"]["ideation_overflow_attempts_used"] == 0
    assert metrics["branch_decisions"]["ideation_finalized_count"] == 2
    assert metrics["branch_decisions"]["ideation_full_candidate_pool_achieved"] is False
    assert metrics["branch_decisions"]["ideation_unfilled_slot_count"] == 1


def test_generate_initial_hypotheses_uses_overflow_to_backfill_missing_slot_and_preserves_slot_order(
    monkeypatch,
):
    orthogonal_draft = _structured_draft("Candidate Two", "spectral_router")
    orthogonal_draft["primary_baseline"] = "BioEmu"
    wildcard_draft = _structured_draft("Candidate Three", "latent_sampler")
    wildcard_draft["primary_baseline"] = "BioEmu"
    overflow_anchor_draft = _structured_draft("Candidate One", "retrieval")
    overflow_anchor_draft["primary_baseline"] = "BioEmu"
    generator = _GeneratorStub(
        draft_responses=[
            {},
            orthogonal_draft,
            wildcard_draft,
            overflow_anchor_draft,
        ],
        finalize_responses=[
            _markdown_for_title("Candidate Two"),
            _markdown_for_title("Candidate Three"),
            _markdown_for_title("Candidate One"),
        ],
    )
    workflow = _build_workflow_stub(generator=generator)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_LOOP_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_USE_BENCHMARK_CONTRACT", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_ARCHIVE_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_SLOT_ATTEMPT_BUDGETS", [1, 1, 1])
    monkeypatch.setattr(HypothesisConfig, "IDEATION_OVERFLOW_ATTEMPTS", 1)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", False)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 3)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses_with_ideation_loop(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle={
            "resolution_status": "fallback",
            "protocol": {
                "task": "multi_state_structure_prediction",
                "dataset_or_benchmark": "apo_holo_paired_set",
                "metric": "rmsd_mean",
            },
            "selected_target": {
                "model_name": "BioEmu",
                "comparability": "adjacent",
            },
        },
        hypothesis_stage_metrics=metrics,
        include_benchmark_contract=False,
    )

    assert gen_error == "success"
    hypotheses = workflow._parse_hypotheses_from_generation_output(hypotheses_raw)
    assert len(hypotheses) == 3
    assert "Candidate One" in hypotheses[0]
    assert "Candidate Two" in hypotheses[1]
    assert "Candidate Three" in hypotheses[2]
    assert [call["track_profile"]["track_id"] for call in generator.generate_structured_calls] == [
        "anchor",
        "orthogonal",
        "wildcard",
        "anchor",
    ]
    assert metrics["branch_decisions"]["ideation_slot_attempt_counts"] == [2, 1, 1]
    assert metrics["branch_decisions"]["ideation_overflow_attempt_budget"] == 1
    assert metrics["branch_decisions"]["ideation_overflow_attempts_used"] == 1
    assert metrics["branch_decisions"]["ideation_full_candidate_pool_achieved"] is True
    assert metrics["branch_decisions"]["ideation_unfilled_slot_count"] == 0


def test_generate_initial_hypotheses_rejects_final_pool_duplicate_and_uses_overflow_for_distinct_replacement(
    monkeypatch,
):
    duplicate_markdown = _markdown_for_title("Candidate One")
    anchor_draft = _structured_draft("Candidate One", "retrieval")
    anchor_draft["primary_baseline"] = "BioEmu"
    orthogonal_draft = _data_input_structured_draft("Candidate Two")
    orthogonal_draft["primary_baseline"] = "BioEmu"
    overflow_replacement_draft = _data_input_structured_draft("Candidate Three", "state token")
    overflow_replacement_draft["primary_baseline"] = "BioEmu"
    generator = _GeneratorStub(
        draft_responses=[
            anchor_draft,
            orthogonal_draft,
            overflow_replacement_draft,
        ],
        finalize_responses=[
            duplicate_markdown,
            duplicate_markdown,
            _markdown_for_title("Candidate Three"),
        ],
    )
    workflow = _build_workflow_stub(generator=generator)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_QUALITY_GATE_ENABLED", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_SLOT_ATTEMPT_BUDGETS", [1, 1])
    monkeypatch.setattr(HypothesisConfig, "IDEATION_OVERFLOW_ATTEMPTS", 1)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 2)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses_with_ideation_loop(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=None,
        hypothesis_stage_metrics=metrics,
        include_benchmark_contract=False,
    )

    assert gen_error == "success"
    hypotheses = workflow._parse_hypotheses_from_generation_output(hypotheses_raw)
    assert len(hypotheses) == 2
    assert "Candidate One" in hypotheses[0]
    assert "Candidate Three" in hypotheses[1]
    assert "Candidate Two" not in hypotheses_raw
    assert len(generator.finalize_calls) == 3
    assert [call["track_profile"]["track_id"] for call in generator.generate_structured_calls] == [
        "anchor",
        "orthogonal",
        "orthogonal",
    ]
    assert "semantic_duplicate_of_accepted_pool" in generator.generate_structured_calls[2][
        "negative_guidance_context"
    ]
    assert metrics["branch_decisions"]["ideation_overflow_attempts_used"] == 1
    assert metrics["branch_decisions"]["ideation_candidate_discard_count"] == 1
    assert metrics["branch_decisions"]["ideation_final_pool_duplicate_rejection_count"] == 1
    assert metrics["branch_decisions"]["ideation_full_candidate_pool_achieved"] is True


def test_generate_initial_hypotheses_rejects_structural_pool_variant_and_uses_overflow_for_distinct_replacement(
    monkeypatch,
):
    anchor_draft = _structured_draft("Candidate One", "retrieval")
    anchor_draft["primary_baseline"] = "BioEmu"
    orthogonal_draft = _data_input_structured_draft("Candidate Two", "state token")
    orthogonal_draft["primary_baseline"] = "BioEmu"
    wildcard_variant_draft = _structured_draft("Candidate Three Variant", "retrieval")
    wildcard_variant_draft["primary_baseline"] = "BioEmu"
    wildcard_variant_draft["implementation_diff"] = [
        "Add a retrieval reranker to the BioEmu baseline.",
        "Keep the MVP limited to one narrow benchmark slice.",
    ]
    overflow_replacement_draft = _structured_draft("Candidate Four", "latent_sampler")
    overflow_replacement_draft["primary_baseline"] = "BioEmu"
    generator = _GeneratorStub(
        draft_responses=[
            anchor_draft,
            orthogonal_draft,
            wildcard_variant_draft,
            overflow_replacement_draft,
        ],
        finalize_responses=[
            _markdown_for_title("Candidate One"),
            _markdown_for_title("Candidate Two"),
            _markdown_for_title("Candidate Three Variant"),
            _markdown_for_title("Candidate Four"),
        ],
    )
    workflow = _build_workflow_stub(generator=generator)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_QUALITY_GATE_ENABLED", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_SLOT_ATTEMPT_BUDGETS", [1, 1, 1])
    monkeypatch.setattr(HypothesisConfig, "IDEATION_OVERFLOW_ATTEMPTS", 1)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 3)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses_with_ideation_loop(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=None,
        hypothesis_stage_metrics=metrics,
        include_benchmark_contract=False,
    )

    assert gen_error == "success"
    hypotheses = workflow._parse_hypotheses_from_generation_output(hypotheses_raw)
    assert len(hypotheses) == 3
    assert "Candidate One" in hypotheses[0]
    assert "Candidate Two" in hypotheses[1]
    assert "Candidate Four" in hypotheses[2]
    assert "Candidate Three Variant" not in hypotheses_raw
    assert len(generator.finalize_calls) == 4
    assert [call["track_profile"]["track_id"] for call in generator.generate_structured_calls] == [
        "anchor",
        "orthogonal",
        "wildcard",
        "wildcard",
    ]
    assert "semantic_duplicate_of_accepted_pool" in generator.generate_structured_calls[3][
        "negative_guidance_context"
    ]
    assert metrics["branch_decisions"]["ideation_overflow_attempts_used"] == 1
    assert metrics["branch_decisions"]["ideation_candidate_discard_count"] == 1
    assert metrics["branch_decisions"]["ideation_final_pool_duplicate_rejection_count"] == 1
    assert metrics["branch_decisions"]["ideation_full_candidate_pool_achieved"] is True


def test_generate_initial_hypotheses_fails_when_final_pool_duplicate_exhausts_remaining_budget(
    monkeypatch,
):
    duplicate_markdown = _markdown_for_title("Candidate One")
    anchor_draft = _structured_draft("Candidate One", "retrieval")
    anchor_draft["primary_baseline"] = "BioEmu"
    orthogonal_draft = _data_input_structured_draft("Candidate Two")
    orthogonal_draft["primary_baseline"] = "BioEmu"
    generator = _GeneratorStub(
        draft_responses=[
            anchor_draft,
            orthogonal_draft,
        ],
        finalize_responses=[
            duplicate_markdown,
            duplicate_markdown,
        ],
    )
    workflow = _build_workflow_stub(generator=generator)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_QUALITY_GATE_ENABLED", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_SLOT_ATTEMPT_BUDGETS", [1, 1])
    monkeypatch.setattr(HypothesisConfig, "IDEATION_OVERFLOW_ATTEMPTS", 0)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 2)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses_with_ideation_loop(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=None,
        hypothesis_stage_metrics=metrics,
        include_benchmark_contract=False,
    )

    assert gen_error == "success"
    hypotheses = workflow._parse_hypotheses_from_generation_output(hypotheses_raw)
    assert len(hypotheses) == 1
    assert "Candidate One" in hypotheses[0]
    assert len(generator.finalize_calls) == 2
    assert metrics["branch_decisions"]["ideation_candidate_discard_count"] == 1
    assert metrics["branch_decisions"]["ideation_final_pool_duplicate_rejection_count"] == 1
    assert metrics["branch_decisions"]["ideation_finalized_count"] == 1
    assert metrics["branch_decisions"]["ideation_full_candidate_pool_achieved"] is False
    assert metrics["branch_decisions"]["ideation_unfilled_slot_count"] == 1


def test_generate_initial_hypotheses_rejects_candidate_below_preaccept_quality_floor(
    monkeypatch,
):
    anchor_draft = _structured_draft("Candidate One", "retrieval")
    anchor_draft["primary_baseline"] = "BioEmu"
    generator = _GeneratorStub(
        draft_responses=[anchor_draft],
        finalize_responses=[_markdown_for_title("Candidate One")],
    )
    validator = _ValidatorStub(
        reports=[
            _QualityReportStub(
                overall_grade="C",
                feasibility_score=6.0,
                claim_clarity_score=5.5,
                measurability_score=7.0,
                feedback=["Make the implementation delta more concretely executable."],
                weaknesses=["Claim framing is still too loose."],
            )
        ]
    )
    workflow = _build_workflow_stub(generator=generator, validator=validator)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_LOOP_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_USE_BENCHMARK_CONTRACT", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_ARCHIVE_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_SLOT_ATTEMPT_BUDGETS", [1])
    monkeypatch.setattr(HypothesisConfig, "IDEATION_OVERFLOW_ATTEMPTS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_QUALITY_GATE_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_MIN_FEASIBILITY", 6.5)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_MIN_CLAIM_CLARITY", 6.5)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_MIN_MEASURABILITY", 0.0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_REPAIR_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", False)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 1)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses_with_ideation_loop(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle={
            "resolution_status": "fallback",
            "protocol": {
                "task": "multi_state_structure_prediction",
                "dataset_or_benchmark": "apo_holo_paired_set",
                "metric": "rmsd_mean",
            },
            "selected_target": {
                "model_name": "BioEmu",
                "comparability": "adjacent",
            },
        },
        hypothesis_stage_metrics=metrics,
        include_benchmark_contract=False,
    )

    assert hypotheses_raw is None
    assert gen_error == "ideation_failed"
    assert len(generator.reflect_calls) == 0
    assert len(validator.calls) == 1
    assert metrics["branch_decisions"]["ideation_preaccept_candidate_count_checked"] == 1
    assert metrics["branch_decisions"]["ideation_preaccept_validation_count"] == 1
    assert metrics["branch_decisions"]["ideation_preaccept_pass_count"] == 0
    assert metrics["branch_decisions"]["ideation_preaccept_quality_repair_count"] == 0
    assert metrics["branch_decisions"]["ideation_preaccept_quality_rejection_count"] == 1
    assert metrics["branch_decisions"]["ideation_rejected_archive_entry_count"] == 1
    assert metrics["quality_metrics"]["ideation_preaccept_rejection_rate"] == 1.0


def test_generate_initial_hypotheses_uses_bounded_preaccept_quality_repair_before_acceptance(
    monkeypatch,
):
    repaired_draft = _structured_draft("Candidate One Repaired", "retrieval")
    repaired_draft["primary_baseline"] = "BioEmu"
    repaired_draft["related_work_boundary"] = (
        "Nearest work remains adjacent retrieval-style adaptation, but the repaired candidate narrows the empirical claim to one benchmark slice."
    )
    initial_draft = _structured_draft("Candidate One", "retrieval")
    initial_draft["primary_baseline"] = "BioEmu"
    generator = _GeneratorStub(
        draft_responses=[initial_draft],
        reflect_responses=[repaired_draft],
        finalize_responses=[
            _markdown_for_title("Candidate One"),
            _markdown_for_title("Candidate One Repaired"),
        ],
    )
    validator = _ValidatorStub(
        reports=[
            _QualityReportStub(
                overall_grade="C",
                feasibility_score=6.0,
                claim_clarity_score=5.5,
                measurability_score=7.0,
                feedback=[
                    "Tighten the implementation delta so the MVP is directly executable.",
                    "Separate the empirical claim from the broader intuition.",
                ],
                weaknesses=["Claim wording is still too broad."],
            ),
            _QualityReportStub(
                overall_grade="B",
                feasibility_score=7.0,
                claim_clarity_score=7.0,
                measurability_score=7.0,
                feedback=[],
                weaknesses=[],
            ),
        ]
    )
    workflow = _build_workflow_stub(generator=generator, validator=validator)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_LOOP_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_USE_BENCHMARK_CONTRACT", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_ARCHIVE_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_SLOT_ATTEMPT_BUDGETS", [1])
    monkeypatch.setattr(HypothesisConfig, "IDEATION_OVERFLOW_ATTEMPTS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_QUALITY_GATE_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_MIN_FEASIBILITY", 6.5)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_MIN_CLAIM_CLARITY", 6.5)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_MIN_MEASURABILITY", 0.0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_REPAIR_ROUNDS", 1)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", False)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 1)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses_with_ideation_loop(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle={
            "resolution_status": "fallback",
            "protocol": {
                "task": "multi_state_structure_prediction",
                "dataset_or_benchmark": "apo_holo_paired_set",
                "metric": "rmsd_mean",
            },
            "selected_target": {
                "model_name": "BioEmu",
                "comparability": "adjacent",
            },
        },
        hypothesis_stage_metrics=metrics,
        include_benchmark_contract=False,
    )

    assert gen_error == "success"
    assert "Candidate One Repaired" in hypotheses_raw
    assert len(generator.reflect_calls) == 1
    assert "PRE-ACCEPT QUALITY GATE DIRECTIVE:" in generator.reflect_calls[0]["novelty_grounding"]
    assert "feasibility" in generator.reflect_calls[0]["novelty_grounding"]
    assert "claim_clarity" in generator.reflect_calls[0]["novelty_grounding"]
    assert "Stage-brief minimum MVP requirements:" in generator.reflect_calls[0]["novelty_grounding"]
    assert (
        "Define the first MVP success test on multi_state_structure_prediction / apo_holo_paired_set using rmsd_mean."
        in generator.reflect_calls[0]["novelty_grounding"]
    )
    assert (
        "Name BioEmu as the first MVP comparator, or justify a narrower comparator in the same baseline family."
        in generator.reflect_calls[0]["novelty_grounding"]
    )
    assert len(validator.calls) == 2
    assert metrics["branch_decisions"]["ideation_preaccept_candidate_count_checked"] == 1
    assert metrics["branch_decisions"]["ideation_preaccept_validation_count"] == 2
    assert metrics["branch_decisions"]["ideation_preaccept_pass_count"] == 1
    assert metrics["branch_decisions"]["ideation_preaccept_quality_repair_count"] == 1
    assert metrics["branch_decisions"]["ideation_preaccept_quality_repair_success_count"] == 1
    assert metrics["branch_decisions"]["ideation_preaccept_quality_rejection_count"] == 0
    assert metrics["quality_metrics"]["ideation_preaccept_quality_repair_success_rate"] == 1.0


def test_generate_initial_hypotheses_uses_bounded_preaccept_quality_repair_when_grade_floor_fails_even_if_scores_pass(
    monkeypatch,
):
    repaired_draft = _structured_draft("Candidate One Grade Repaired", "retrieval")
    repaired_draft["primary_baseline"] = "BioEmu"
    repaired_draft["related_work_boundary"] = (
        "Nearest work remains adjacent retrieval-style adaptation, but the repaired candidate narrows the empirical claim to one benchmark slice."
    )
    initial_draft = _structured_draft("Candidate One", "retrieval")
    initial_draft["primary_baseline"] = "BioEmu"
    generator = _GeneratorStub(
        draft_responses=[initial_draft],
        reflect_responses=[repaired_draft],
        finalize_responses=[
            _markdown_for_title("Candidate One"),
            _markdown_for_title("Candidate One Grade Repaired"),
        ],
    )
    validator = _ValidatorStub(
        reports=[
            _QualityReportStub(
                overall_grade="C",
                feasibility_score=7.0,
                claim_clarity_score=7.0,
                measurability_score=7.0,
                feedback=[
                    "Tighten the implementation delta so the novelty and specificity are less generic."
                ],
                weaknesses=["The candidate still reads like a C-level pool entry."],
            ),
            _QualityReportStub(
                overall_grade="B",
                feasibility_score=7.0,
                claim_clarity_score=7.0,
                measurability_score=7.0,
                feedback=[],
                weaknesses=[],
            ),
        ]
    )
    workflow = _build_workflow_stub(generator=generator, validator=validator)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_LOOP_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_USE_BENCHMARK_CONTRACT", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_ARCHIVE_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_SLOT_ATTEMPT_BUDGETS", [1])
    monkeypatch.setattr(HypothesisConfig, "IDEATION_OVERFLOW_ATTEMPTS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_QUALITY_GATE_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_MIN_FEASIBILITY", 6.5)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_MIN_CLAIM_CLARITY", 6.5)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_MIN_MEASURABILITY", 0.0)
    monkeypatch.setattr(HypothesisConfig, "TARGET_GRADE", "B")
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_REPAIR_ROUNDS", 1)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", False)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 1)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses_with_ideation_loop(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle={
            "resolution_status": "fallback",
            "protocol": {
                "task": "multi_state_structure_prediction",
                "dataset_or_benchmark": "apo_holo_paired_set",
                "metric": "rmsd_mean",
            },
            "selected_target": {
                "model_name": "BioEmu",
                "comparability": "adjacent",
            },
        },
        hypothesis_stage_metrics=metrics,
        include_benchmark_contract=False,
    )

    assert gen_error == "success"
    assert "Candidate One Grade Repaired" in hypotheses_raw
    assert len(generator.reflect_calls) == 1
    assert "PRE-ACCEPT QUALITY GATE DIRECTIVE:" in generator.reflect_calls[0]["novelty_grounding"]
    assert "Minimum acceptable overall grade before pool acceptance: B | current grade: C" in generator.reflect_calls[0]["novelty_grounding"]
    assert len(validator.calls) == 2
    assert metrics["branch_decisions"]["ideation_preaccept_quality_repair_count"] == 1
    assert metrics["branch_decisions"]["ideation_preaccept_quality_repair_success_count"] == 1
    assert metrics["branch_decisions"]["ideation_preaccept_quality_rejection_count"] == 0


def test_preaccept_quality_repair_accepts_semantic_adjacent_comparator_status_without_literal_adjacent(
    monkeypatch,
):
    repaired_draft = _structured_draft("Candidate One Semantically Repaired", "retrieval")
    repaired_draft["primary_baseline"] = "BioEmu"
    repaired_draft["related_work_boundary"] = (
        "Closest prior work is a same-family BioEmu retrieval adapter used only as a reference comparator rather than an exact benchmark-matched target, "
        "so the repaired candidate narrows the empirical claim to one benchmark slice."
    )
    initial_draft = _structured_draft("Candidate One", "retrieval")
    initial_draft["primary_baseline"] = "BioEmu"
    generator = _GeneratorStub(
        draft_responses=[initial_draft],
        reflect_responses=[repaired_draft],
        finalize_responses=[
            _markdown_for_title("Candidate One"),
            _markdown_for_title("Candidate One Semantically Repaired"),
        ],
    )
    validator = _ValidatorStub(
        reports=[
            _QualityReportStub(
                overall_grade="C",
                feasibility_score=6.0,
                claim_clarity_score=5.5,
                measurability_score=7.0,
                feedback=[
                    "Tighten the implementation delta so the MVP is directly executable.",
                    "Separate the empirical claim from the broader intuition.",
                ],
                weaknesses=["Claim wording is still too broad."],
            ),
            _QualityReportStub(
                overall_grade="B",
                feasibility_score=7.0,
                claim_clarity_score=7.0,
                measurability_score=7.0,
                feedback=[],
                weaknesses=[],
            ),
        ]
    )
    workflow = _build_workflow_stub(generator=generator, validator=validator)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_LOOP_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_USE_BENCHMARK_CONTRACT", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_ARCHIVE_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_SLOT_ATTEMPT_BUDGETS", [1])
    monkeypatch.setattr(HypothesisConfig, "IDEATION_OVERFLOW_ATTEMPTS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_QUALITY_GATE_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_MIN_FEASIBILITY", 6.5)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_MIN_CLAIM_CLARITY", 6.5)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_MIN_MEASURABILITY", 0.0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_REPAIR_ROUNDS", 1)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", False)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 1)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses_with_ideation_loop(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle={
            "resolution_status": "fallback",
            "protocol": {
                "task": "multi_state_structure_prediction",
                "dataset_or_benchmark": "apo_holo_paired_set",
                "metric": "rmsd_mean",
            },
            "selected_target": {
                "model_name": "BioEmu",
                "comparability": "adjacent",
            },
        },
        hypothesis_stage_metrics=metrics,
        include_benchmark_contract=False,
    )

    assert gen_error == "success"
    assert "Candidate One Semantically Repaired" in hypotheses_raw
    assert len(validator.calls) == 2
    assert metrics["branch_decisions"]["ideation_preaccept_quality_repair_count"] == 1
    assert metrics["branch_decisions"]["ideation_preaccept_quality_repair_success_count"] == 1
    assert metrics["branch_decisions"]["ideation_preaccept_quality_rejection_count"] == 0
    assert (
        metrics["branch_decisions"]["ideation_last_preaccept_repair_minimum_mvp_violation_reason"]
        == ""
    )


def test_preaccept_quality_repair_rejects_benchmark_contract_drift(monkeypatch):
    repaired_draft = _structured_draft("Candidate One Repaired", "retrieval")
    repaired_draft["benchmark_plan"] = {
        "task": "protein_docking",
        "dataset_or_benchmark": "cameo",
        "metric": "tm_score",
    }
    generator = _GeneratorStub(
        draft_responses=[_structured_draft("Candidate One", "retrieval")],
        reflect_responses=[repaired_draft],
        finalize_responses=[
            _markdown_for_title("Candidate One"),
        ],
    )
    validator = _ValidatorStub(
        reports=[
            _QualityReportStub(
                overall_grade="C",
                feasibility_score=6.0,
                claim_clarity_score=5.5,
                measurability_score=7.0,
                feedback=["Tighten the implementation delta."],
                weaknesses=["Claim wording is still too broad."],
            ),
        ]
    )
    workflow = _build_workflow_stub(generator=generator, validator=validator)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_QUALITY_GATE_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_REPAIR_ROUNDS", 1)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", False)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 1)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses_with_ideation_loop(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=None,
        hypothesis_stage_metrics=metrics,
        include_benchmark_contract=False,
    )

    assert hypotheses_raw is None
    assert gen_error == "ideation_failed"
    assert metrics["branch_decisions"]["ideation_preaccept_quality_repair_count"] == 1
    assert metrics["branch_decisions"]["ideation_preaccept_quality_rejection_count"] == 1
    assert metrics["branch_decisions"]["ideation_benchmark_contract_rejection_count"] == 1
    assert metrics["branch_decisions"]["ideation_last_preaccept_repair_contract_violation_reason"] == "task_mismatch"
    assert metrics["branch_decisions"]["ideation_best_state_rollback_count"] == 1


def test_build_ideation_preaccept_quality_gate_guidance_includes_stage_brief_minimum_mvp_requirements():
    workflow = _build_workflow_stub()
    report = _QualityReportStub(
        overall_grade="C",
        feasibility_score=6.0,
        claim_clarity_score=5.5,
        measurability_score=7.0,
        feedback=["Tighten the implementation delta so the MVP is directly executable."],
        weaknesses=["Claim wording is still too broad."],
    )
    evaluation = workflow._evaluate_ideation_preaccept_quality_gate(report)

    guidance = workflow._build_ideation_preaccept_quality_gate_guidance(
        report,
        evaluation,
        track_profile={
            "stage_brief_minimum_mvp_requirements": [
                "Define the first MVP success test on multi_state_structure_prediction / apo_holo_paired_set using rmsd_mean.",
                "Name BioEmu as the first MVP comparator, or justify a narrower comparator in the same baseline family.",
            ]
        },
    )

    assert "Stage-brief minimum MVP requirements:" in guidance
    assert (
        "Define the first MVP success test on multi_state_structure_prediction / apo_holo_paired_set using rmsd_mean."
        in guidance
    )
    assert (
        "Name BioEmu as the first MVP comparator, or justify a narrower comparator in the same baseline family."
        in guidance
    )


def test_preaccept_quality_repair_rejects_when_adjacent_comparator_status_is_not_explicit(
    monkeypatch,
):
    repaired_draft = _structured_draft("Candidate One Repaired", "retrieval")
    repaired_draft["primary_baseline"] = "BioEmu"
    repaired_draft["related_work_boundary"] = (
        "Nearest work remains retrieval-style adaptation, but the repaired candidate narrows the empirical claim to one benchmark slice."
    )
    initial_draft = _structured_draft("Candidate One", "retrieval")
    initial_draft["primary_baseline"] = "BioEmu"
    generator = _GeneratorStub(
        draft_responses=[initial_draft],
        reflect_responses=[repaired_draft],
        finalize_responses=[_markdown_for_title("Candidate One")],
    )
    validator = _ValidatorStub(
        reports=[
            _QualityReportStub(
                overall_grade="C",
                feasibility_score=6.0,
                claim_clarity_score=5.5,
                measurability_score=7.0,
                feedback=["Tighten the implementation delta."],
                weaknesses=["Claim wording is still too broad."],
            ),
        ]
    )
    workflow = _build_workflow_stub(generator=generator, validator=validator)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_QUALITY_GATE_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_REPAIR_ROUNDS", 1)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", False)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 1)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses_with_ideation_loop(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle={
            "resolution_status": "fallback",
            "protocol": {
                "task": "multi_state_structure_prediction",
                "dataset_or_benchmark": "apo_holo_paired_set",
                "metric": "rmsd_mean",
            },
            "selected_target": {
                "model_name": "BioEmu",
                "comparability": "adjacent",
            },
        },
        hypothesis_stage_metrics=metrics,
        include_benchmark_contract=False,
    )

    assert hypotheses_raw is None
    assert gen_error == "ideation_failed"
    assert metrics["branch_decisions"]["ideation_preaccept_quality_repair_count"] == 1
    assert metrics["branch_decisions"]["ideation_preaccept_quality_rejection_count"] == 1
    assert (
        metrics["branch_decisions"]["ideation_last_preaccept_repair_minimum_mvp_violation_reason"]
        == "minimum_mvp_requirement_adjacent_comparator_status_missing"
    )


def test_preaccept_quality_repair_rejects_tier_d_after_regrounding(monkeypatch):
    repaired_draft = _structured_draft("Candidate One Repaired", "retrieval")
    generator = _GeneratorStub(
        draft_responses=[_structured_draft("Candidate One", "retrieval")],
        reflect_responses=[repaired_draft],
        finalize_responses=[
            _markdown_for_title("Candidate One"),
            _markdown_for_title("Candidate One Repaired"),
        ],
    )
    validator = _ValidatorStub(
        reports=[
            _QualityReportStub(
                overall_grade="C",
                feasibility_score=6.0,
                claim_clarity_score=5.5,
                measurability_score=7.0,
                feedback=["Tighten the implementation delta."],
                weaknesses=["Claim wording is still too broad."],
            ),
        ]
    )
    librarian = _LibrarianStub(
        reports=[
            _novelty_report("low", grounding_confidence="high", retrieval_hit_count=3),
            _novelty_report("high", grounding_confidence="high", retrieval_hit_count=3),
        ]
    )
    workflow = _build_workflow_stub(generator=generator, validator=validator, librarian=librarian)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_QUALITY_GATE_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_REPAIR_ROUNDS", 1)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", True)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 1)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses_with_ideation_loop(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=None,
        hypothesis_stage_metrics=metrics,
        include_benchmark_contract=False,
    )

    assert hypotheses_raw is None
    assert gen_error == "ideation_failed"
    assert metrics["branch_decisions"]["ideation_preaccept_quality_repair_count"] == 1
    assert metrics["branch_decisions"]["ideation_preaccept_quality_rejection_count"] == 1
    assert metrics["branch_decisions"]["ideation_grounding_rejection_count"] == 1
    assert metrics["branch_decisions"]["ideation_best_state_rollback_count"] == 1

def test_generate_initial_hypotheses_threads_same_run_rejected_guidance_to_later_attempts(
    monkeypatch,
):
    generator = _GeneratorStub(
        draft_responses=[
            _structured_draft("Candidate One", "retrieval"),
            _structured_draft("Candidate Two", "spectral_router"),
        ],
        finalize_responses=[
            _markdown_for_title("Candidate Two"),
        ],
    )
    librarian = _LibrarianStub(
        reports=[
            _novelty_report(
                "unknown",
                grounding_confidence="low",
                similar_papers=[],
            ),
            _novelty_report("low"),
        ]
    )
    workflow = _build_workflow_stub(generator=generator, librarian=librarian)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_LOOP_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_USE_BENCHMARK_CONTRACT", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_ARCHIVE_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_SLOT_ATTEMPT_BUDGETS", [2])
    monkeypatch.setattr(HypothesisConfig, "IDEATION_OVERFLOW_ATTEMPTS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", True)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 1)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses_with_ideation_loop(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=None,
        hypothesis_stage_metrics=metrics,
        include_benchmark_contract=False,
    )

    assert gen_error == "success"
    assert "Candidate Two" in hypotheses_raw
    assert generator.generate_structured_calls[0]["negative_guidance_context"] == ""
    negative_guidance_context = generator.generate_structured_calls[1]["negative_guidance_context"]
    assert "Same-run rejected-pattern guidance:" in negative_guidance_context
    assert "Rejected pattern 1: title=Candidate One" in negative_guidance_context
    assert "retrieval_and_external_context" in negative_guidance_context
    assert "grounding_tier_d_no_rescue" in negative_guidance_context
    assert _structured_draft("Candidate One", "retrieval")["short_hypothesis"] not in negative_guidance_context
    assert generator.generate_structured_calls[1]["archive_context"] == ""
    assert metrics["branch_decisions"]["ideation_rejected_archive_entry_count"] == 1
    assert metrics["branch_decisions"]["ideation_rejected_guidance_injected_count"] == 1


def test_generate_initial_hypotheses_keeps_tier_c_candidate_alive_without_rescue(monkeypatch):
    generator = _GeneratorStub(
        draft_responses=[_structured_draft("Candidate One", "retrieval")],
        finalize_responses=[_markdown_for_title("Candidate One")],
    )
    librarian = _LibrarianStub(
        reports=[
            _novelty_report(
                "unknown",
                grounding_confidence="low",
                similar_papers=[],
                retrieval_hit_count=3,
                entity_normalization_warnings=[
                    "Mechanism terms are too sparse for stable grounding.",
                ],
            ),
        ]
    )
    workflow = _build_workflow_stub(generator=generator, librarian=librarian)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_LOOP_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_USE_BENCHMARK_CONTRACT", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_ARCHIVE_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_SLOT_ATTEMPT_BUDGETS", [1])
    monkeypatch.setattr(HypothesisConfig, "IDEATION_OVERFLOW_ATTEMPTS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_QUALITY_GATE_ENABLED", False)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 1)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses_with_ideation_loop(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=None,
        hypothesis_stage_metrics=metrics,
        include_benchmark_contract=False,
    )

    assert gen_error == "success"
    assert "Candidate One" in hypotheses_raw
    assert len(generator.reflect_calls) == 0
    assert metrics["branch_decisions"]["ideation_grounding_rejection_count"] == 0
    assert metrics["branch_decisions"]["ideation_finalized_count"] == 1


def test_generate_initial_hypotheses_rejects_initial_high_overlap_tier_d_without_rescue(monkeypatch):
    generator = _GeneratorStub(
        draft_responses=[_structured_draft("Candidate One", "retrieval")],
    )
    librarian = _LibrarianStub(
        reports=[
            _novelty_report(
                "high",
                grounding_confidence="high",
                retrieval_hit_count=3,
            ),
        ]
    )
    workflow = _build_workflow_stub(generator=generator, librarian=librarian)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_LOOP_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_USE_BENCHMARK_CONTRACT", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_ARCHIVE_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", True)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 1)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses_with_ideation_loop(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=None,
        hypothesis_stage_metrics=metrics,
        include_benchmark_contract=False,
    )

    assert hypotheses_raw is None
    assert gen_error == "ideation_failed"
    assert len(generator.reflect_calls) == 0
    assert len(generator.finalize_calls) == 0
    assert metrics["branch_decisions"]["ideation_grounding_rejection_count"] == 1
    assert metrics["branch_decisions"]["ideation_finalized_count"] == 0


def test_generate_initial_hypotheses_uses_track_aware_rescue_for_repairable_wildcard(monkeypatch):
    generator = _GeneratorStub(
        draft_responses=[
            _structured_draft("Candidate One", "retrieval"),
            _data_input_structured_draft("Candidate Two"),
            _structured_draft("Candidate Three", "latent_sampler"),
        ],
        finalize_responses=[
            _markdown_for_title("Candidate One"),
            _markdown_for_title("Candidate Two"),
            _markdown_for_title("Candidate Three"),
        ],
    )
    librarian = _LibrarianStub(
        reports=[
            _novelty_report("low"),
            _novelty_report("low"),
            _novelty_report(
                "unknown",
                grounding_confidence="low",
                entity_normalization_warnings=["Mechanism terms are too sparse for stable grounding."],
                similar_papers=[],
            ),
            _novelty_report("low"),
        ]
    )
    workflow = _build_workflow_stub(generator=generator, librarian=librarian)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_LOOP_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_USE_BENCHMARK_CONTRACT", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_ARCHIVE_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", True)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 3)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses(
        original_goal="Improve protein structure prediction",
        literature_review="Open Gaps: zero-shot generalization",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=None,
        hypothesis_stage_metrics=metrics,
    )

    assert gen_error == "success"
    hypotheses = workflow._parse_hypotheses_from_generation_output(hypotheses_raw)
    assert len(hypotheses) == 3
    assert len(generator.reflect_calls) == 1
    assert "TRACK-AWARE RESCUE DIRECTIVE:" in generator.reflect_calls[0]["novelty_grounding"]
    assert "Normalize terminology and narrow the claim" in generator.reflect_calls[0]["novelty_grounding"]
    assert generator.generate_structured_calls[2]["track_profile"]["track_id"] == "wildcard"
    assert metrics["branch_decisions"]["ideation_track_rescue_count"] == 1
    assert metrics["branch_decisions"]["ideation_grounding_rejection_count"] == 0


def test_generate_initial_hypotheses_uses_track_aware_rescue_for_filtered_unknown_with_raw_hits_and_no_warnings(
    monkeypatch,
):
    generator = _GeneratorStub(
        draft_responses=[
            _structured_draft("Candidate One", "retrieval"),
            _data_input_structured_draft("Candidate Two"),
            _structured_draft("Candidate Three", "latent_sampler"),
        ],
        finalize_responses=[
            _markdown_for_title("Candidate One"),
            _markdown_for_title("Candidate Two"),
            _markdown_for_title("Candidate Three"),
        ],
    )
    librarian = _LibrarianStub(
        reports=[
            _novelty_report("low"),
            _novelty_report("low"),
            _novelty_report(
                "unknown",
                grounding_confidence="low",
                entity_normalization_warnings=[],
                similar_papers=[],
                retrieval_hit_count=4,
            ),
            _novelty_report("low"),
        ]
    )
    workflow = _build_workflow_stub(generator=generator, librarian=librarian)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_LOOP_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_USE_BENCHMARK_CONTRACT", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_ARCHIVE_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", True)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 3)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses(
        original_goal="Improve protein structure prediction",
        literature_review="Open gaps: zero-shot generalization",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=None,
        hypothesis_stage_metrics=metrics,
    )

    assert gen_error == "success"
    hypotheses = workflow._parse_hypotheses_from_generation_output(hypotheses_raw)
    assert len(hypotheses) == 3
    assert len(generator.reflect_calls) == 1
    assert "TRACK-AWARE RESCUE DIRECTIVE:" in generator.reflect_calls[0]["novelty_grounding"]
    assert "without weakening the grounding gate" in generator.reflect_calls[0]["novelty_grounding"]
    assert "named comparator" not in generator.reflect_calls[0]["novelty_grounding"].lower()
    assert generator.generate_structured_calls[2]["track_profile"]["track_id"] == "wildcard"
    assert metrics["branch_decisions"]["ideation_track_rescue_count"] == 1
    assert metrics["branch_decisions"]["ideation_grounding_rejection_count"] == 0


def test_generate_initial_hypotheses_strengthens_retrieval_heavy_wildcard_rescue_and_recovers(
    monkeypatch,
):
    generator = _GeneratorStub(
        draft_responses=[
            _structured_draft("Candidate One", "retrieval"),
            _data_input_structured_draft("Candidate Two"),
            _structured_draft("Candidate Three", "latent_sampler"),
        ],
        finalize_responses=[
            _markdown_for_title("Candidate One"),
            _markdown_for_title("Candidate Two"),
            _markdown_for_title("Candidate Three"),
        ],
    )
    librarian = _LibrarianStub(
        reports=[
            _novelty_report("low"),
            _novelty_report("low"),
            _novelty_report(
                "unknown",
                grounding_confidence="low",
                entity_normalization_warnings=[],
                similar_papers=[],
                retrieval_hit_count=7,
            ),
            _novelty_report("low"),
        ]
    )
    workflow = _build_workflow_stub(generator=generator, librarian=librarian)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_LOOP_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_USE_BENCHMARK_CONTRACT", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_ARCHIVE_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", True)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 3)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses(
        original_goal="Improve protein structure prediction",
        literature_review="Open gaps: dynamic interaction / induced-fit behavior",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=None,
        hypothesis_stage_metrics=metrics,
    )

    assert gen_error == "success"
    hypotheses = workflow._parse_hypotheses_from_generation_output(hypotheses_raw)
    assert len(hypotheses) == 3
    assert len(generator.reflect_calls) == 1
    rescue_grounding = generator.reflect_calls[0]["novelty_grounding"]
    assert "TRACK-AWARE RESCUE DIRECTIVE:" in rescue_grounding
    assert "named comparator" in rescue_grounding.lower()
    assert "task, dataset, and metric" in rescue_grounding.lower()
    assert "without weakening the grounding gate" in rescue_grounding.lower()
    assert generator.generate_structured_calls[2]["track_profile"]["track_id"] == "wildcard"
    assert metrics["branch_decisions"]["ideation_track_rescue_count"] == 1
    assert metrics["branch_decisions"]["ideation_grounding_rejection_count"] == 0
    assert metrics["branch_decisions"]["ideation_finalized_count"] == 3


def test_generate_initial_hypotheses_routes_overlap_claim_narrowing_without_using_rescue_channel(
    monkeypatch,
):
    repaired_wildcard = _structured_draft("Candidate Three Repaired", "latent_sampler")
    generator = _GeneratorStub(
        draft_responses=[
            _structured_draft("Candidate One", "retrieval"),
            _data_input_structured_draft("Candidate Two"),
            _structured_draft("Candidate Three", "latent_sampler"),
        ],
        reflect_responses=[repaired_wildcard],
        finalize_responses=[
            _markdown_for_title("Candidate One"),
            _markdown_for_title("Candidate Two"),
            _markdown_for_title("Candidate Three Repaired"),
        ],
    )
    librarian = _LibrarianStub(
        reports=[
            _novelty_report("low"),
            _novelty_report("low"),
            _novelty_report(
                "medium",
                grounding_confidence="high",
                similar_papers=[
                    {
                        "title": "Nearest Prior Work",
                        "year": 2024,
                        "citation_count": 12,
                        "overlap_terms": ["latent", "sampler"],
                        "source": "openalex",
                        "url": "https://openalex.org/W-nearest",
                    }
                ],
                retrieval_hit_count=3,
            ),
            _novelty_report("low"),
        ]
    )
    workflow = _build_workflow_stub(generator=generator, librarian=librarian)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_LOOP_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_USE_BENCHMARK_CONTRACT", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_ARCHIVE_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", True)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 3)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses(
        original_goal="Improve protein structure prediction",
        literature_review="Open gaps: zero-shot generalization",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=None,
        hypothesis_stage_metrics=metrics,
    )

    assert gen_error == "success"
    hypotheses = workflow._parse_hypotheses_from_generation_output(hypotheses_raw)
    assert len(hypotheses) == 3
    assert "Candidate Three Repaired" in hypotheses_raw
    assert len(generator.reflect_calls) == 1
    claim_narrowing_grounding = generator.reflect_calls[0]["novelty_grounding"]
    assert "CLAIM-NARROWING DIRECTIVE:" in claim_narrowing_grounding
    assert "TRACK-AWARE RESCUE DIRECTIVE:" not in claim_narrowing_grounding
    assert "claim" in claim_narrowing_grounding.lower()
    assert "benchmark family" in claim_narrowing_grounding.lower()
    assert metrics["branch_decisions"]["ideation_track_rescue_count"] == 0
    assert metrics["branch_decisions"]["ideation_grounding_rejection_count"] == 0
    assert metrics["branch_decisions"]["ideation_finalized_count"] == 3


def test_build_bounded_anchor_first_pass_rescue_plan_rejects_high_overlap_and_out_of_bounds_actions():
    workflow = _build_workflow_stub()
    strategies = workflow.generator._get_diversity_strategies()
    anchor_track = workflow._build_ideation_candidate_track_profile(0, strategies)
    rescue_builder = workflow.librarian.build_structured_draft_track_rescue_plan
    draft = _structured_draft("Candidate One", "retrieval")

    high_overlap_plan = workflow._build_bounded_anchor_first_pass_rescue_plan(
        track_profile=anchor_track,
        grounding_report=_novelty_report(
            "high",
            grounding_confidence="high",
            retrieval_hit_count=4,
        ),
        draft=draft,
        rescue_builder=rescue_builder,
    )

    assert high_overlap_plan["rescue_allowed"] is False
    assert high_overlap_plan["anchor_first_pass_rescue"] is False
    assert high_overlap_plan["contract_snapshot"] == {}

    out_of_bounds_plan = workflow._build_bounded_anchor_first_pass_rescue_plan(
        track_profile=anchor_track,
        grounding_report=_novelty_report(
            "unknown",
            grounding_confidence="low",
            entity_normalization_warnings=[],
            similar_papers=[],
            retrieval_hit_count=4,
            rescue_plan={
                "rescue_allowed": True,
                "repair_actions": ["claim_narrowing"],
                "reason": "out_of_bounds_anchor_first_pass_rescue",
                "guidance": "This should not open anchor first-pass rescue.",
            },
        ),
        draft=draft,
        rescue_builder=rescue_builder,
    )

    assert out_of_bounds_plan["rescue_allowed"] is False
    assert out_of_bounds_plan["anchor_first_pass_rescue"] is False
    assert out_of_bounds_plan["contract_snapshot"] == {}


def test_build_bounded_anchor_first_pass_rescue_plan_includes_explicit_edit_in_place_contract():
    workflow = _build_workflow_stub()
    strategies = workflow.generator._get_diversity_strategies()
    anchor_track = workflow._apply_stage_brief_guardrails_to_track_profile(
        workflow._build_ideation_candidate_track_profile(0, strategies),
        {
            "generation_guardrails": {
                "forbidden_drifts": [
                    "Do not switch benchmark task family away from multi_state_structure_prediction.",
                    "Do not switch benchmark dataset family away from apo_holo_paired_set.",
                    "Do not switch benchmark metric family away from rmsd_mean.",
                    "Do not replace the comparable baseline family away from BioEmu unless the benchmark contract is re-established.",
                ]
            }
        },
    )
    rescue_builder = workflow.librarian.build_structured_draft_track_rescue_plan
    draft = _structured_draft("Candidate One", "retrieval")

    rescue_plan = workflow._build_bounded_anchor_first_pass_rescue_plan(
        track_profile=anchor_track,
        grounding_report=_novelty_report(
            "unknown",
            grounding_confidence="low",
            entity_normalization_warnings=[],
            similar_papers=[],
            retrieval_hit_count=5,
        ),
        draft=draft,
        rescue_builder=rescue_builder,
    )

    assert rescue_plan["rescue_allowed"] is True
    assert rescue_plan["anchor_first_pass_rescue"] is True
    assert "Edit the current anchor draft in place instead of proposing a new candidate." in rescue_plan["guidance"]
    assert "Preserve primary baseline exactly: ESMFold" in rescue_plan["guidance"]
    assert "Preserve benchmark contract exactly: multi_state_structure_prediction / apo_holo_paired_set / rmsd_mean" in rescue_plan["guidance"]
    assert "Stage-brief forbidden drifts:" in rescue_plan["guidance"]
    assert "Do not switch benchmark task family away from multi_state_structure_prediction." in rescue_plan["guidance"]
    assert "Do not replace the comparable baseline family away from BioEmu unless the benchmark contract is re-established." in rescue_plan["guidance"]
    assert "Preserve or canonically rename these mechanism tags only: retrieval, adapter" in rescue_plan["guidance"]
    assert "Focus rescue edits on title, short_hypothesis, related_work_boundary, falsifiability_test, and benchmark_plan" in rescue_plan["guidance"]
    assert "Make title and short_hypothesis explicitly name the preserved primary baseline plus the preserved benchmark task and dataset" in rescue_plan["guidance"]
    assert "Keep mechanism_tags and implementation_diff semantically fixed except for canonical wording cleanup." in rescue_plan["guidance"]
    assert "If an edit would add a new mechanism tag, module, or family" in rescue_plan["guidance"]


def test_targeted_scaffold_validation_shows_batch2_blocks_orthogonal_prompt_drift_and_uses_supplement(
    monkeypatch,
):
    generator = _GeneratorStub(
        draft_responses=[
            _structured_draft("Candidate One", "retrieval"),
            _structured_draft("Candidate Two", "spectral_router"),
            _structured_draft("Candidate Three", "latent_sampler"),
            _structured_draft("Candidate Four", "constraint_router"),
            _structured_draft("Candidate Five", "state_router"),
        ],
        finalize_responses=[
            _markdown_for_title("Candidate One"),
            _markdown_for_title("Candidate Three"),
        ],
        legacy_diversity_responses=[
            _generation_output_for_titles("Candidate Legacy Supplement"),
        ],
    )
    librarian = _LibrarianStub(
        reports=[
            _novelty_report("low"),
            _novelty_report(
                "unknown",
                grounding_confidence="low",
                similar_papers=[],
                retrieval_hit_count=0,
            ),
            _novelty_report("low"),
            _novelty_report(
                "unknown",
                grounding_confidence="low",
                similar_papers=[],
                retrieval_hit_count=0,
            ),
            _novelty_report(
                "unknown",
                grounding_confidence="low",
                similar_papers=[],
                retrieval_hit_count=0,
            ),
        ]
    )
    workflow = _build_workflow_stub(generator=generator, librarian=librarian)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_LOOP_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_USE_BENCHMARK_CONTRACT", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_ARCHIVE_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_SLOT_ATTEMPT_BUDGETS", [1, 1, 1])
    monkeypatch.setattr(HypothesisConfig, "IDEATION_OVERFLOW_ATTEMPTS", 2)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", True)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 3)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses(
        original_goal="Improve protein structure prediction",
        literature_review="Open gaps: conformational heterogeneity and induced-fit behavior",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=None,
        hypothesis_stage_metrics=metrics,
    )

    assert gen_error == "success"
    hypotheses = workflow._parse_hypotheses_from_generation_output(hypotheses_raw)
    assert len(hypotheses) == 3
    assert "Candidate One" in hypotheses[0]
    assert "Candidate Three" in hypotheses[1]
    assert "Candidate Legacy Supplement" in hypotheses[2]
    assert [call["track_profile"]["track_id"] for call in generator.generate_structured_calls] == [
        "anchor",
        "orthogonal",
        "wildcard",
        "orthogonal",
        "wildcard",
    ]
    assert metrics["branch_decisions"]["ideation_slot_attempt_counts"] == [1, 2, 2]
    assert metrics["branch_decisions"]["ideation_overflow_attempts_used"] == 2
    assert metrics["branch_decisions"]["ideation_grounding_rejection_count"] == 1
    assert metrics["branch_decisions"]["ideation_orthogonal_sector_repair_count"] == 2
    assert metrics["branch_decisions"]["ideation_orthogonal_sector_rejection_count"] == 2
    assert metrics["branch_decisions"]["ideation_finalized_count"] == 2
    assert metrics["branch_decisions"]["ideation_unfilled_slot_count"] == 1
    assert metrics["branch_decisions"]["ideation_structured_hypothesis_count"] == 2
    assert metrics["branch_decisions"]["ideation_remaining_deficit_after_structured"] == 1
    assert metrics["branch_decisions"]["ideation_legacy_supplement_invoked"] is True


def test_targeted_scaffold_validation_uses_bounded_anchor_first_pass_rescue_for_filtered_unknown_raw_hits(
    monkeypatch,
):
    generator = _GeneratorStub(
        draft_responses=[
            _structured_draft("Candidate One", "retrieval"),
            _data_input_structured_draft("Candidate Two"),
            _structured_draft("Candidate Three", "latent_sampler"),
        ],
        finalize_responses=[
            _markdown_for_title("Candidate One"),
            _markdown_for_title("Candidate Two"),
            _markdown_for_title("Candidate Three"),
        ],
    )
    librarian = _LibrarianStub(
        reports=[
            _novelty_report(
                "unknown",
                grounding_confidence="low",
                entity_normalization_warnings=[],
                similar_papers=[],
                retrieval_hit_count=5,
            ),
            _novelty_report("low"),
            _novelty_report("low"),
            _novelty_report("low"),
        ]
    )
    workflow = _build_workflow_stub(generator=generator, librarian=librarian)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_LOOP_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_USE_BENCHMARK_CONTRACT", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_ARCHIVE_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_SLOT_ATTEMPT_BUDGETS", [1, 1, 1])
    monkeypatch.setattr(HypothesisConfig, "IDEATION_OVERFLOW_ATTEMPTS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", True)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 3)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses(
        original_goal="Improve protein structure prediction",
        literature_review="Open gaps: conformational heterogeneity and induced-fit behavior",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=None,
        hypothesis_stage_metrics=metrics,
    )

    assert gen_error == "success"
    hypotheses = workflow._parse_hypotheses_from_generation_output(hypotheses_raw)
    assert len(hypotheses) == 3
    assert "Candidate One" in hypotheses[0]
    assert "Candidate Two" in hypotheses[1]
    assert "Candidate Three" in hypotheses[2]
    assert [call["track_profile"]["track_id"] for call in generator.generate_structured_calls] == [
        "anchor",
        "orthogonal",
        "wildcard",
    ]
    assert len(generator.reflect_calls) == 1
    anchor_rescue_grounding = generator.reflect_calls[0]["novelty_grounding"]
    assert "TRACK-AWARE RESCUE DIRECTIVE:" in anchor_rescue_grounding
    assert "Anchor first-pass rescue is strictly bounded." in anchor_rescue_grounding
    assert "Preserve the baseline family, benchmark task family, benchmark dataset family, metric family, and mechanism family during rescue." in anchor_rescue_grounding
    assert "Do not weaken the grounding gate" in anchor_rescue_grounding
    assert metrics["branch_decisions"]["ideation_track_rescue_count"] == 1
    assert metrics["branch_decisions"]["ideation_grounding_rejection_count"] == 0
    assert metrics["branch_decisions"]["ideation_finalized_count"] == 3
    assert metrics["branch_decisions"]["ideation_legacy_supplement_invoked"] is False


def test_generate_initial_hypotheses_keeps_conservative_backfill_when_filtered_unknown_anchor_failure_has_warnings(
    monkeypatch,
):
    generator = _GeneratorStub(
        draft_responses=[
            _structured_draft("Candidate One", "retrieval"),
            _structured_draft("Candidate Two", "spectral_router"),
            _structured_draft("Candidate Three", "latent_sampler"),
        ],
        finalize_responses=[
            _markdown_for_title("Candidate Two"),
            _markdown_for_title("Candidate Three"),
        ],
    )
    librarian = _LibrarianStub(
        reports=[
            _novelty_report(
                "unknown",
                grounding_confidence="low",
                entity_normalization_warnings=[
                    "Benchmark/task anchor terms need normalization.",
                ],
                similar_papers=[],
                retrieval_hit_count=5,
            ),
            _novelty_report("low"),
            _novelty_report("low"),
        ]
    )
    workflow = _build_workflow_stub(generator=generator, librarian=librarian)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_LOOP_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_USE_BENCHMARK_CONTRACT", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_ARCHIVE_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_SLOT_ATTEMPT_BUDGETS", [1, 1, 1])
    monkeypatch.setattr(HypothesisConfig, "IDEATION_OVERFLOW_ATTEMPTS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", True)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 3)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses_with_ideation_loop(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=None,
        hypothesis_stage_metrics=metrics,
        include_benchmark_contract=False,
    )

    assert gen_error == "success"
    hypotheses = workflow._parse_hypotheses_from_generation_output(hypotheses_raw)
    assert len(hypotheses) == 2
    assert len(generator.reflect_calls) == 1
    assert [call["track_profile"]["track_id"] for call in generator.generate_structured_calls] == [
        "anchor",
        "orthogonal",
        "wildcard",
    ]
    assert generator.generate_structured_calls[1]["track_profile"]["construction_mode"] == "primary"
    assert generator.generate_structured_calls[1]["track_profile"]["archive_orthogonal_pressure"] == "required"
    assert generator.generate_structured_calls[1]["track_profile"]["scientific_lens_mode"] == "required"
    assert generator.generate_structured_calls[2]["track_profile"]["construction_mode"] == "conservative_backfill"
    assert metrics["branch_decisions"]["ideation_track_rescue_count"] == 0
    assert metrics["branch_decisions"]["ideation_grounding_rejection_count"] == 0
    assert metrics["branch_decisions"]["ideation_finalized_count"] == 2


def test_generate_initial_hypotheses_rejects_anchor_first_pass_rescue_that_changes_family_contract(
    monkeypatch,
):
    violating_draft = _structured_draft("Candidate One Shifted", "retrieval")
    violating_draft["primary_baseline"] = "AlphaFold2"
    generator = _GeneratorStub(
        draft_responses=[_structured_draft("Candidate One", "retrieval")],
        reflect_responses=[violating_draft],
    )
    librarian = _LibrarianStub(
        reports=[
            _novelty_report(
                "unknown",
                grounding_confidence="low",
                similar_papers=[],
                retrieval_hit_count=4,
                entity_normalization_warnings=[],
                rescue_plan={
                    "rescue_allowed": True,
                    "repair_actions": ["terminology_normalization"],
                    "reason": "filtered_unknown_raw_hits",
                    "guidance": "Normalize terminology and concretize the benchmark anchors without changing the hypothesis family.",
                },
            ),
        ]
    )
    workflow = _build_workflow_stub(generator=generator, librarian=librarian)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", True)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 1)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses_with_ideation_loop(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=None,
        hypothesis_stage_metrics=metrics,
        include_benchmark_contract=False,
    )

    assert hypotheses_raw is None
    assert gen_error == "ideation_failed"
    assert len(generator.reflect_calls) == 1
    assert "TRACK-AWARE RESCUE DIRECTIVE:" in generator.reflect_calls[0]["novelty_grounding"]
    assert len(generator.finalize_calls) == 0
    assert len(librarian.calls) == 1
    assert metrics["branch_decisions"]["ideation_track_rescue_count"] == 1
    assert metrics["branch_decisions"]["ideation_candidate_discard_count"] == 1
    assert metrics["branch_decisions"]["ideation_grounding_rejection_count"] == 0


def test_generate_initial_hypotheses_keeps_guarded_primary_pass_after_anchor_first_pass_rescue_family_drift(
    monkeypatch,
):
    violating_draft = _structured_draft("Candidate One Drifted", "contrastive_regularization")
    violating_draft["mechanism_tags"] = [
        "contrastive_regularization",
        "adapter",
    ]
    violating_draft["implementation_diff"] = [
        "Add a contrastive regularization loss to the baseline.",
        "Keep the MVP limited to one narrow benchmark slice.",
    ]
    generator = _GeneratorStub(
        draft_responses=[
            _structured_draft("Candidate One", "retrieval"),
            _data_input_structured_draft("Candidate Two"),
            _structured_draft("Candidate Three", "latent_sampler"),
        ],
        reflect_responses=[violating_draft],
        finalize_responses=[
            _markdown_for_title("Candidate Two"),
            _markdown_for_title("Candidate Three"),
        ],
    )
    librarian = _LibrarianStub(
        reports=[
            _novelty_report(
                "unknown",
                grounding_confidence="low",
                similar_papers=[],
                retrieval_hit_count=5,
                entity_normalization_warnings=[],
                rescue_plan={
                    "rescue_allowed": True,
                    "repair_actions": ["terminology_normalization"],
                    "reason": "filtered_unknown_raw_hits",
                    "guidance": "Normalize terminology and concretize the benchmark anchors without changing the hypothesis family.",
                },
            ),
            _novelty_report("low"),
            _novelty_report("low"),
        ]
    )
    workflow = _build_workflow_stub(generator=generator, librarian=librarian)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", True)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 3)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses_with_ideation_loop(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=None,
        hypothesis_stage_metrics=metrics,
        include_benchmark_contract=False,
    )

    assert gen_error == "success"
    hypotheses = workflow._parse_hypotheses_from_generation_output(hypotheses_raw)
    assert len(hypotheses) == 2
    assert len(generator.reflect_calls) == 1
    assert [call["track_profile"]["track_id"] for call in generator.generate_structured_calls[:3]] == [
        "anchor",
        "orthogonal",
        "wildcard",
    ]
    assert generator.generate_structured_calls[1]["track_profile"]["construction_mode"] == "primary"
    assert generator.generate_structured_calls[2]["track_profile"]["construction_mode"] == "primary"
    assert generator.generate_structured_calls[1]["track_profile"]["scientific_lens_mode"] == "required"
    assert generator.generate_structured_calls[2]["track_profile"]["scientific_lens_mode"] == "required"
    assert metrics["branch_decisions"]["ideation_candidate_discard_count"] == 1
    assert metrics["branch_decisions"]["ideation_track_rescue_count"] == 1
    assert metrics["branch_decisions"]["ideation_finalized_count"] == 2


def test_generate_initial_hypotheses_uses_bounded_orthogonal_recovery_mode_on_overflow(monkeypatch):
    generator = _GeneratorStub(
        draft_responses=[
            _structured_draft("Candidate One", "retrieval"),
            _data_input_structured_draft("Candidate Two"),
            _structured_draft("Candidate Three", "latent_sampler"),
            _structured_draft("Candidate Four", "constraint_router"),
        ],
        finalize_responses=[
            _markdown_for_title("Candidate One"),
            _markdown_for_title("Candidate Three"),
            _markdown_for_title("Candidate Four"),
        ],
    )
    librarian = _LibrarianStub(
        reports=[
            _novelty_report("low"),
            _novelty_report(
                "unknown",
                grounding_confidence="low",
                similar_papers=[],
                retrieval_hit_count=0,
            ),
            _novelty_report("low"),
            _novelty_report("low"),
        ]
    )
    workflow = _build_workflow_stub(generator=generator, librarian=librarian)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_LOOP_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_USE_BENCHMARK_CONTRACT", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_ARCHIVE_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_SLOT_ATTEMPT_BUDGETS", [1, 1, 1])
    monkeypatch.setattr(HypothesisConfig, "IDEATION_OVERFLOW_ATTEMPTS", 1)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", True)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 3)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses(
        original_goal="Improve protein structure prediction",
        literature_review="Open gaps: conformational heterogeneity and induced-fit behavior",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=None,
        hypothesis_stage_metrics=metrics,
    )

    assert gen_error == "success"
    hypotheses = workflow._parse_hypotheses_from_generation_output(hypotheses_raw)
    assert len(hypotheses) == 3
    assert "Candidate Four" in hypotheses[1]
    assert "Candidate Three" in hypotheses[2]
    assert [call["track_profile"]["track_id"] for call in generator.generate_structured_calls] == [
        "anchor",
        "orthogonal",
        "wildcard",
        "orthogonal",
    ]
    overflow_track = generator.generate_structured_calls[3]["track_profile"]
    assert overflow_track["construction_mode"] == "conservative_backfill"
    assert overflow_track["bounded_orthogonal_recovery"] is True
    assert overflow_track["archive_orthogonal_pressure"] == "ignore_if_needed"
    assert overflow_track["scientific_lens_mode"] == "none"
    assert overflow_track["rescue_eligible"] is True
    assert metrics["branch_decisions"]["ideation_slot_attempt_counts"] == [1, 2, 1]
    assert metrics["branch_decisions"]["ideation_overflow_attempts_used"] == 1
    assert metrics["branch_decisions"]["ideation_grounding_rejection_count"] == 1
    assert metrics["branch_decisions"]["ideation_finalized_count"] == 3
    assert metrics["branch_decisions"]["ideation_legacy_supplement_invoked"] is False


def test_generate_initial_hypotheses_uses_bounded_orthogonal_repair_during_overflow_recovery(
    monkeypatch,
):
    repaired_orthogonal = _structured_draft("Candidate Four Repaired", "constraint_router")
    generator = _GeneratorStub(
        draft_responses=[
            _structured_draft("Candidate One", "retrieval"),
            _data_input_structured_draft("Candidate Two"),
            _structured_draft("Candidate Three", "latent_sampler"),
            _structured_draft("Candidate Four", "constraint_router"),
        ],
        reflect_responses=[repaired_orthogonal],
        finalize_responses=[
            _markdown_for_title("Candidate One"),
            _markdown_for_title("Candidate Three"),
            _markdown_for_title("Candidate Four Repaired"),
        ],
    )
    librarian = _LibrarianStub(
        reports=[
            _novelty_report("low"),
            _novelty_report(
                "unknown",
                grounding_confidence="low",
                similar_papers=[],
                retrieval_hit_count=0,
            ),
            _novelty_report("low"),
            _novelty_report(
                "unknown",
                grounding_confidence="low",
                similar_papers=[],
                retrieval_hit_count=0,
                entity_normalization_warnings=[
                    "Mechanism terms are too sparse for stable grounding.",
                ],
                rescue_plan={
                    "rescue_allowed": True,
                    "repair_actions": [
                        "terminology_normalization",
                        "benchmark_concretization",
                    ],
                    "reason": "orthogonal_overflow_grounding_sparse",
                    "guidance": "Normalize terminology and restore the apo holo benchmark anchors.",
                },
            ),
            _novelty_report("low"),
        ]
    )
    workflow = _build_workflow_stub(generator=generator, librarian=librarian)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_LOOP_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_USE_BENCHMARK_CONTRACT", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_ARCHIVE_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_SLOT_ATTEMPT_BUDGETS", [1, 1, 1])
    monkeypatch.setattr(HypothesisConfig, "IDEATION_OVERFLOW_ATTEMPTS", 1)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", True)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 3)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses(
        original_goal="Improve protein structure prediction",
        literature_review="Open gaps: conformational heterogeneity and induced-fit behavior",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=None,
        hypothesis_stage_metrics=metrics,
    )

    assert gen_error == "success"
    hypotheses = workflow._parse_hypotheses_from_generation_output(hypotheses_raw)
    assert len(hypotheses) == 3
    assert "Candidate Four Repaired" in hypotheses[1]
    assert "Candidate Three" in hypotheses[2]
    assert len(generator.reflect_calls) == 1
    assert "TRACK-AWARE RESCUE DIRECTIVE:" in generator.reflect_calls[0]["novelty_grounding"]
    assert "Orthogonal recovery is strictly bounded." in generator.reflect_calls[0]["novelty_grounding"]
    assert "Normalize terminology and restore the apo holo benchmark anchors." in generator.reflect_calls[0]["novelty_grounding"]
    assert metrics["branch_decisions"]["ideation_track_rescue_count"] == 1
    assert metrics["branch_decisions"]["ideation_grounding_rejection_count"] == 1
    assert metrics["branch_decisions"]["ideation_finalized_count"] == 3


def test_generate_initial_hypotheses_keeps_high_overlap_discard_boundary_after_bounded_orthogonal_repair(
    monkeypatch,
):
    generator = _GeneratorStub(
        draft_responses=[
            _structured_draft("Candidate One", "retrieval"),
            _data_input_structured_draft("Candidate Two"),
            _structured_draft("Candidate Four", "constraint_router"),
        ],
        reflect_responses=[
            _structured_draft("Candidate One", "retrieval"),
            _structured_draft("Candidate Four Rescue", "constraint_router"),
            _structured_draft("Candidate Four Rescue Again", "constraint_router"),
        ],
        finalize_responses=[
            _markdown_for_title("Candidate One"),
        ],
    )
    librarian = _LibrarianStub(
        reports=[
            _novelty_report("low"),
            _novelty_report("low"),
            _novelty_report(
                "unknown",
                grounding_confidence="low",
                similar_papers=[],
                retrieval_hit_count=0,
            ),
            _novelty_report(
                "unknown",
                grounding_confidence="low",
                similar_papers=[],
                retrieval_hit_count=0,
                entity_normalization_warnings=[
                    "Mechanism terms are too sparse for stable grounding.",
                ],
                rescue_plan={
                    "rescue_allowed": True,
                    "repair_actions": [
                        "terminology_normalization",
                        "benchmark_concretization",
                    ],
                    "reason": "orthogonal_overflow_grounding_sparse",
                    "guidance": "Normalize terminology and restore the apo holo benchmark anchors.",
                },
            ),
            _novelty_report("high", grounding_confidence="high", retrieval_hit_count=3),
            _novelty_report("high", grounding_confidence="high", retrieval_hit_count=3),
        ]
    )
    workflow = _build_workflow_stub(generator=generator, librarian=librarian)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_LOOP_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_USE_BENCHMARK_CONTRACT", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_ARCHIVE_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_SLOT_ATTEMPT_BUDGETS", [1, 1])
    monkeypatch.setattr(HypothesisConfig, "IDEATION_OVERFLOW_ATTEMPTS", 1)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 1)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", True)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 2)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses_with_ideation_loop(
        original_goal="Improve protein structure prediction",
        literature_review="Open gaps: conformational heterogeneity and induced-fit behavior",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=None,
        hypothesis_stage_metrics=metrics,
        include_benchmark_contract=False,
    )

    assert gen_error == "success"
    hypotheses = workflow._parse_hypotheses_from_generation_output(hypotheses_raw)
    assert len(hypotheses) == 1
    assert "Candidate Four" not in hypotheses_raw
    assert len(generator.reflect_calls) == 2
    assert "TRACK-AWARE RESCUE DIRECTIVE:" not in generator.reflect_calls[0]["novelty_grounding"]
    assert "TRACK-AWARE RESCUE DIRECTIVE:" in generator.reflect_calls[1]["novelty_grounding"]
    assert metrics["branch_decisions"]["ideation_track_rescue_count"] == 1
    assert metrics["branch_decisions"]["ideation_grounding_rejection_count"] == 2
    assert metrics["branch_decisions"]["ideation_high_overlap_discard_count"] == 0
    assert metrics["branch_decisions"]["ideation_finalized_count"] == 1
    assert metrics["branch_decisions"]["ideation_full_candidate_pool_achieved"] is False


def test_generate_initial_hypotheses_rolls_back_to_best_grounded_state_after_reflection_degrades_candidate(
    monkeypatch,
    capsys,
):
    generator = _GeneratorStub(
        draft_responses=[_structured_draft("Candidate One", "retrieval")],
        finalize_responses=[_markdown_for_title("Candidate One")],
    )
    librarian = _LibrarianStub(
        reports=[
            _novelty_report(
                "low",
                grounding_confidence="high",
                retrieval_hit_count=3,
            ),
            _novelty_report(
                "unknown",
                grounding_confidence="low",
                similar_papers=[],
                retrieval_hit_count=3,
                entity_normalization_warnings=[
                    "Mechanism terms are too sparse for stable grounding.",
                ],
                rescue_plan={
                    "rescue_allowed": False,
                    "repair_actions": [],
                    "reason": "explicit_test_rollback_path",
                    "guidance": "",
                },
            ),
        ]
    )
    workflow = _build_workflow_stub(generator=generator, librarian=librarian)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 1)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_QUALITY_GATE_ENABLED", False)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 1)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses_with_ideation_loop(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=None,
        hypothesis_stage_metrics=metrics,
        include_benchmark_contract=False,
    )

    captured = capsys.readouterr().out

    assert gen_error == "success"
    assert "Candidate One" in hypotheses_raw
    assert "[Ideation] Updated grounding | novelty=unknown | confidence=low | retrieval_hits=3 | kept_hits=0 | anchor_passed=0 | top_overlap=none | entity_warnings=1" in captured
    assert "[Ideation] Rolled back to best grounded state after reflection evidence tier fell to Tier D." not in captured
    assert "[Ideation] Candidate rejected after reflection: novelty grounding still unknown." not in captured
    assert metrics["branch_decisions"]["ideation_best_state_rollback_count"] == 0
    assert metrics["branch_decisions"]["ideation_last_candidate_history_state_count"] == 2
    assert metrics["branch_decisions"]["ideation_grounding_rejection_count"] == 0
    assert metrics["branch_decisions"]["ideation_finalized_count"] == 1


def test_generate_initial_hypotheses_keeps_hard_discard_boundary_after_wildcard_rescue(monkeypatch):
    generator = _GeneratorStub(
        draft_responses=[
            _structured_draft("Candidate One", "retrieval"),
            _data_input_structured_draft("Candidate Two"),
            _structured_draft("Candidate Three", "latent_sampler"),
            _structured_draft("Candidate Four", "constraint_router"),
        ],
        finalize_responses=[
            _markdown_for_title("Candidate One"),
            _markdown_for_title("Candidate Two"),
            _markdown_for_title("Candidate Four"),
        ],
    )
    librarian = _LibrarianStub(
        reports=[
            _novelty_report("low"),
            _novelty_report("low"),
            _novelty_report("high", grounding_confidence="high"),
            _novelty_report("high", grounding_confidence="high"),
            _novelty_report("low"),
        ]
    )
    workflow = _build_workflow_stub(generator=generator, librarian=librarian)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_LOOP_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_USE_BENCHMARK_CONTRACT", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_ARCHIVE_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", False)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 3)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses(
        original_goal="Improve protein structure prediction",
        literature_review="Open Gaps: dynamic interaction / induced-fit behavior",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=None,
        hypothesis_stage_metrics=metrics,
    )

    assert gen_error == "success"
    assert "Candidate Four" in hypotheses_raw
    assert "Candidate Three" not in hypotheses_raw
    assert metrics["branch_decisions"]["ideation_track_rescue_count"] == 1
    assert metrics["branch_decisions"]["ideation_candidate_discard_count"] == 1
    assert metrics["branch_decisions"]["ideation_high_overlap_discard_count"] == 1


def test_ideation_logs_second_grounding_summary_before_rejecting_reflected_anchor_candidate(
    monkeypatch,
    capsys,
):
    generator = _GeneratorStub(
        draft_responses=[_structured_draft("Candidate One", "retrieval")],
    )
    librarian = _LibrarianStub(
        reports=[
            _novelty_report(
                "low",
                grounding_confidence="high",
                retrieval_hit_count=3,
            ),
            _novelty_report(
                "unknown",
                grounding_confidence="low",
                similar_papers=[],
                retrieval_hit_count=3,
                entity_normalization_warnings=[
                    "Mechanism terms are too sparse for stable grounding.",
                    "Benchmark/task anchor terms are missing after reflection.",
                ],
                rescue_plan={
                    "rescue_allowed": False,
                    "repair_actions": [],
                    "reason": "explicit_test_reject_path",
                    "guidance": "",
                },
            ),
        ]
    )
    workflow = _build_workflow_stub(generator=generator, librarian=librarian)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 1)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", True)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 1)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses_with_ideation_loop(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=None,
        hypothesis_stage_metrics=metrics,
        include_benchmark_contract=False,
    )

    captured = capsys.readouterr().out

    assert gen_error == "success"
    assert "Candidate One" in hypotheses_raw
    assert len(generator.reflect_calls) == 1
    assert "[Ideation] Updated grounding | novelty=unknown | confidence=low | retrieval_hits=3 | kept_hits=0 | anchor_passed=0 | top_overlap=none | entity_warnings=2" in captured
    assert "[Ideation] Candidate rejected after reflection: evidence tier remained Tier D." not in captured
    assert "Anchor-track repair scheduled" not in captured
    assert metrics["branch_decisions"]["ideation_grounding_rejection_count"] == 0
    assert metrics["branch_decisions"]["ideation_anchor_track_repair_count"] == 0
    assert metrics["branch_decisions"]["ideation_last_initial_grounding_summary"].startswith(
        "novelty=low | confidence=high | retrieval_hits=3"
    )
    assert metrics["branch_decisions"]["ideation_last_reflection_grounding_summary"].startswith(
        "novelty=unknown | confidence=low | retrieval_hits=3 | kept_hits=0 | anchor_passed=0"
    )
    assert metrics["branch_decisions"]["ideation_last_reflection_grounding_snapshot"] == {
        "novelty_risk": "unknown",
        "grounding_confidence": "low",
        "retrieval_hit_count": 3,
        "kept_hit_count": 0,
        "anchor_pass_count": 0,
        "top_overlap_title": "none",
        "entity_warning_count": 2,
        "entity_normalization_warnings": [
            "Mechanism terms are too sparse for stable grounding.",
            "Benchmark/task anchor terms are missing after reflection.",
        ],
        "grounding_queries": ["retrieval adapter esmfold"],
    }


def test_generate_initial_hypotheses_rolls_back_after_reflection_high_overlap_tier_d_when_best_state_exists(
    monkeypatch,
    capsys,
):
    generator = _GeneratorStub(
        draft_responses=[_structured_draft("Candidate One", "retrieval")],
        finalize_responses=[_markdown_for_title("Candidate One")],
    )
    librarian = _LibrarianStub(
        reports=[
            _novelty_report(
                "low",
                grounding_confidence="high",
                retrieval_hit_count=3,
            ),
            _novelty_report(
                "high",
                grounding_confidence="high",
                retrieval_hit_count=3,
            ),
        ]
    )
    workflow = _build_workflow_stub(generator=generator, librarian=librarian)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 1)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_QUALITY_GATE_ENABLED", False)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 1)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses_with_ideation_loop(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=None,
        hypothesis_stage_metrics=metrics,
        include_benchmark_contract=False,
    )

    captured = capsys.readouterr().out

    assert gen_error == "success"
    assert "Candidate One" in hypotheses_raw
    assert "[Ideation] Rolled back to best grounded state after reflection evidence tier fell to Tier D." in captured
    assert metrics["branch_decisions"]["ideation_best_state_rollback_count"] == 1
    assert metrics["branch_decisions"]["ideation_grounding_rejection_count"] == 0
    assert metrics["branch_decisions"]["ideation_finalized_count"] == 1


def test_generate_initial_hypotheses_uses_bounded_anchor_track_repair_for_reflection_induced_degradation(
    monkeypatch,
):
    generator = _GeneratorStub(
        draft_responses=[_structured_draft("Candidate One", "retrieval")],
        finalize_responses=[_markdown_for_title("Candidate One")],
    )
    librarian = _LibrarianStub(
        reports=[
            _novelty_report(
                "low",
                grounding_confidence="high",
                retrieval_hit_count=3,
            ),
            _novelty_report(
                "unknown",
                grounding_confidence="low",
                similar_papers=[],
                retrieval_hit_count=3,
                entity_normalization_warnings=[
                    "Mechanism terms are too sparse for stable grounding.",
                    "Benchmark/task anchor terms are missing after reflection.",
                ],
                rescue_plan={
                    "rescue_allowed": True,
                    "repair_actions": ["terminology_normalization", "benchmark_concretization"],
                    "reason": "reflection_anchor_drift",
                    "guidance": "Normalize terminology and restore the benchmark anchors without changing the baseline family.",
                },
            ),
            _novelty_report(
                "low",
                grounding_confidence="high",
                retrieval_hit_count=2,
            ),
        ]
    )
    workflow = _build_workflow_stub(generator=generator, librarian=librarian)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 1)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", True)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 1)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses_with_ideation_loop(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=None,
        hypothesis_stage_metrics=metrics,
        include_benchmark_contract=False,
    )

    assert gen_error == "success"
    assert "Candidate One" in hypotheses_raw
    assert len(generator.reflect_calls) == 2
    assert "ANCHOR-TRACK REPAIR DIRECTIVE:" not in generator.reflect_calls[0]["novelty_grounding"]
    assert "ANCHOR-TRACK REPAIR DIRECTIVE:" in generator.reflect_calls[1]["novelty_grounding"]
    assert "Repair the anchor drift without changing the hypothesis family." in generator.reflect_calls[1]["novelty_grounding"]
    assert "Normalize terminology and restore the benchmark anchors without changing the baseline family." in generator.reflect_calls[1]["novelty_grounding"]
    assert "TRACK-AWARE RESCUE DIRECTIVE:" not in generator.reflect_calls[1]["novelty_grounding"]
    assert metrics["branch_decisions"]["ideation_anchor_track_repair_count"] == 1
    assert metrics["branch_decisions"]["ideation_track_rescue_count"] == 0
    assert metrics["branch_decisions"]["ideation_grounding_rejection_count"] == 0
    assert metrics["branch_decisions"]["ideation_finalized_count"] == 1


def test_generate_initial_hypotheses_bounds_anchor_track_repair_to_one_pass(monkeypatch):
    generator = _GeneratorStub(
        draft_responses=[_structured_draft("Candidate One", "retrieval")],
    )
    librarian = _LibrarianStub(
        reports=[
            _novelty_report(
                "low",
                grounding_confidence="high",
                retrieval_hit_count=3,
            ),
            _novelty_report(
                "unknown",
                grounding_confidence="low",
                similar_papers=[],
                retrieval_hit_count=3,
                entity_normalization_warnings=[
                    "Mechanism terms are too sparse for stable grounding.",
                ],
                rescue_plan={
                    "rescue_allowed": True,
                    "repair_actions": ["terminology_normalization"],
                    "reason": "reflection_anchor_drift",
                    "guidance": "Normalize the mechanism anchors without changing the benchmark family.",
                },
            ),
            _novelty_report(
                "unknown",
                grounding_confidence="low",
                similar_papers=[],
                retrieval_hit_count=2,
                entity_normalization_warnings=[
                    "Mechanism terms are too sparse for stable grounding.",
                ],
                rescue_plan={
                    "rescue_allowed": True,
                    "repair_actions": ["terminology_normalization"],
                    "reason": "reflection_anchor_drift_persists",
                    "guidance": "This should not schedule a second repair pass.",
                },
            ),
        ]
    )
    workflow = _build_workflow_stub(generator=generator, librarian=librarian)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 1)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", True)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 1)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses_with_ideation_loop(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=None,
        hypothesis_stage_metrics=metrics,
        include_benchmark_contract=False,
    )

    assert gen_error == "success"
    assert "Candidate One" in hypotheses_raw
    assert len(generator.reflect_calls) == 2
    assert "ANCHOR-TRACK REPAIR DIRECTIVE:" in generator.reflect_calls[1]["novelty_grounding"]
    assert metrics["branch_decisions"]["ideation_anchor_track_repair_count"] == 1
    assert metrics["branch_decisions"]["ideation_grounding_rejection_count"] == 0


def test_generate_initial_hypotheses_allows_bounded_claim_narrowing_in_anchor_track_repair(
    monkeypatch,
):
    generator = _GeneratorStub(
        draft_responses=[_structured_draft("Candidate One", "retrieval")],
        finalize_responses=[_markdown_for_title("Candidate One")],
    )
    librarian = _LibrarianStub(
        reports=[
            _novelty_report(
                "low",
                grounding_confidence="high",
                retrieval_hit_count=3,
            ),
            _novelty_report(
                "unknown",
                grounding_confidence="low",
                similar_papers=[],
                retrieval_hit_count=3,
                entity_normalization_warnings=[
                    "Mechanism terms are too sparse for stable grounding.",
                ],
                rescue_plan={
                    "rescue_allowed": True,
                    "repair_actions": ["claim_narrowing", "terminology_normalization"],
                    "reason": "reflection_anchor_overlap_needs_narrowing",
                    "guidance": "Narrow the claim without changing the baseline family, benchmark family, or mechanism family.",
                },
            ),
            _novelty_report(
                "low",
                grounding_confidence="high",
                retrieval_hit_count=2,
            ),
        ]
    )
    workflow = _build_workflow_stub(generator=generator, librarian=librarian)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 1)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_QUALITY_GATE_ENABLED", False)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 1)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses_with_ideation_loop(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=None,
        hypothesis_stage_metrics=metrics,
        include_benchmark_contract=False,
    )

    assert gen_error == "success"
    assert "Candidate One" in hypotheses_raw
    assert len(generator.reflect_calls) == 2
    assert "ANCHOR-TRACK REPAIR DIRECTIVE:" in generator.reflect_calls[1]["novelty_grounding"]
    assert "defensive claim narrowing" in generator.reflect_calls[1]["novelty_grounding"]
    assert "If claim narrowing is used, preserve the baseline family, benchmark family, and canonical mechanism family" in generator.reflect_calls[1]["novelty_grounding"]
    assert metrics["branch_decisions"]["ideation_anchor_track_repair_count"] == 1
    assert metrics["branch_decisions"]["ideation_grounding_rejection_count"] == 0
    assert metrics["branch_decisions"]["ideation_finalized_count"] == 1


def test_generate_initial_hypotheses_rejects_anchor_track_repair_that_changes_family_contract(
    monkeypatch,
):
    violating_draft = _structured_draft("Candidate One Shifted", "retrieval")
    violating_draft["primary_baseline"] = "AlphaFold2"
    generator = _GeneratorStub(
        draft_responses=[_structured_draft("Candidate One", "retrieval")],
        reflect_responses=[
            _structured_draft("Candidate One", "retrieval"),
            violating_draft,
        ],
    )
    librarian = _LibrarianStub(
        reports=[
            _novelty_report(
                "low",
                grounding_confidence="high",
                retrieval_hit_count=3,
            ),
            _novelty_report(
                "unknown",
                grounding_confidence="low",
                similar_papers=[],
                retrieval_hit_count=3,
                entity_normalization_warnings=[
                    "Mechanism terms are too sparse for stable grounding.",
                ],
                rescue_plan={
                    "rescue_allowed": True,
                    "repair_actions": ["claim_narrowing"],
                    "reason": "reflection_anchor_overlap_needs_narrowing",
                    "guidance": "Narrow the claim defensively but keep the original families stable.",
                },
            ),
        ]
    )
    workflow = _build_workflow_stub(generator=generator, librarian=librarian)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 1)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_QUALITY_GATE_ENABLED", False)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 1)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses_with_ideation_loop(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=None,
        hypothesis_stage_metrics=metrics,
        include_benchmark_contract=False,
    )

    assert gen_error == "success"
    assert "Candidate One" in hypotheses_raw
    assert len(generator.reflect_calls) == 2
    assert len(generator.finalize_calls) == 1
    assert metrics["branch_decisions"]["ideation_anchor_track_repair_count"] == 1
    assert metrics["branch_decisions"]["ideation_candidate_discard_count"] == 0
    assert metrics["branch_decisions"]["ideation_best_state_rollback_count"] == 1
    assert metrics["branch_decisions"]["ideation_grounding_rejection_count"] == 0


def test_generate_initial_hypotheses_rolls_back_when_anchor_track_repair_changes_family_contract(
    monkeypatch,
):
    violating_draft = _structured_draft("Candidate One Shifted", "retrieval")
    violating_draft["primary_baseline"] = "AlphaFold2"
    generator = _GeneratorStub(
        draft_responses=[_structured_draft("Candidate One", "retrieval")],
        reflect_responses=[
            _structured_draft("Candidate One", "retrieval"),
            violating_draft,
        ],
        finalize_responses=[_markdown_for_title("Candidate One")],
    )
    librarian = _LibrarianStub(
        reports=[
            _novelty_report(
                "low",
                grounding_confidence="high",
                retrieval_hit_count=3,
            ),
            _novelty_report(
                "unknown",
                grounding_confidence="low",
                similar_papers=[],
                retrieval_hit_count=3,
                entity_normalization_warnings=[
                    "Mechanism terms are too sparse for stable grounding.",
                ],
                rescue_plan={
                    "rescue_allowed": True,
                    "repair_actions": ["claim_narrowing"],
                    "reason": "reflection_anchor_overlap_needs_narrowing",
                    "guidance": "Narrow the claim defensively but keep the original families stable.",
                },
            ),
        ]
    )
    workflow = _build_workflow_stub(generator=generator, librarian=librarian)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 1)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_PREACCEPT_QUALITY_GATE_ENABLED", False)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 1)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses_with_ideation_loop(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=None,
        hypothesis_stage_metrics=metrics,
        include_benchmark_contract=False,
    )

    assert gen_error == "success"
    assert "Candidate One" in hypotheses_raw
    assert len(generator.reflect_calls) == 2
    assert len(generator.finalize_calls) == 1
    assert generator.finalize_calls[0]["draft"]["primary_baseline"] == "ESMFold"
    assert metrics["branch_decisions"]["ideation_anchor_track_repair_count"] == 1
    assert metrics["branch_decisions"]["ideation_candidate_discard_count"] == 0
    assert metrics["branch_decisions"]["ideation_best_state_rollback_count"] == 1
    assert (
        metrics["branch_decisions"]["ideation_last_best_state_rollback_reason"]
        == "anchor_repair_contract_violation_primary_baseline_changed"
    )
    assert metrics["branch_decisions"]["ideation_grounding_rejection_count"] == 0
    assert metrics["branch_decisions"]["ideation_finalized_count"] == 1


def test_generate_initial_hypotheses_keeps_high_overlap_anchor_candidate_discarded_without_repair(
    monkeypatch,
):
    generator = _GeneratorStub(
        draft_responses=[_structured_draft("Candidate One", "retrieval")],
    )
    librarian = _LibrarianStub(
        reports=[
            _novelty_report(
                "high",
                grounding_confidence="high",
                retrieval_hit_count=3,
            ),
            _novelty_report(
                "high",
                grounding_confidence="high",
                retrieval_hit_count=3,
                rescue_plan={
                    "rescue_allowed": True,
                    "repair_actions": ["terminology_normalization"],
                    "reason": "should_not_apply_to_high_overlap",
                    "guidance": "Do not use this guidance for high-overlap cases.",
                },
            ),
        ]
    )
    workflow = _build_workflow_stub(generator=generator, librarian=librarian)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 1)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", False)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 1)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses_with_ideation_loop(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=None,
        hypothesis_stage_metrics=metrics,
        include_benchmark_contract=False,
    )

    assert hypotheses_raw is None
    assert gen_error == "ideation_failed"
    assert len(generator.reflect_calls) == 1
    assert "ANCHOR-TRACK REPAIR DIRECTIVE:" not in generator.reflect_calls[0]["novelty_grounding"]
    assert metrics["branch_decisions"]["ideation_anchor_track_repair_count"] == 0
    assert metrics["branch_decisions"]["ideation_high_overlap_discard_count"] == 1


def test_build_ideation_candidate_trajectory_state_marks_known_non_overlap_as_rollback_eligible():
    workflow = _build_workflow_stub()
    draft = _structured_draft("Candidate One", "retrieval")
    grounding_report = _novelty_report(
        "low",
        grounding_confidence="high",
        retrieval_hit_count=3,
    )

    state = workflow._build_ideation_candidate_trajectory_state(
        draft,
        grounding_report,
        source_stage="initial_grounding",
        round_kind="standard",
        round_index=1,
    )

    assert state["draft"]["title"] == "Candidate One"
    assert state["grounding_report"]["novelty_risk"] == "low"
    assert state["grounding_summary"].startswith("novelty=low | confidence=high")
    assert state["grounding_snapshot"]["retrieval_hit_count"] == 3
    assert state["source_stage"] == "initial_grounding"
    assert state["round_kind"] == "standard"
    assert state["round_index"] == 1
    assert state["rollback_eligible"] is True


def test_rollback_ideation_candidate_to_best_state_returns_metric_payload_and_restored_state():
    workflow = _build_workflow_stub()
    best_state = workflow._build_ideation_candidate_trajectory_state(
        _structured_draft("Candidate One", "retrieval"),
        _novelty_report("low", grounding_confidence="high", retrieval_hit_count=3),
        source_stage="reflection_grounding",
        round_kind="standard",
        round_index=2,
    )

    rollback_state = workflow._rollback_ideation_candidate_to_best_state(
        best_state,
        reason="reflection_grounding_tier_d",
    )

    assert rollback_state["rollback_count_delta"] == 1
    assert rollback_state["rollback_reason"] == "reflection_grounding_tier_d"
    assert rollback_state["rollback_summary"].startswith("novelty=low | confidence=high")
    assert rollback_state["rollback_snapshot"]["retrieval_hit_count"] == 3
    assert rollback_state["draft"]["title"] == "Candidate One"
    assert rollback_state["grounding_report"]["novelty_risk"] == "low"
    assert "Evidence tier:" not in rollback_state["grounding_text"] or isinstance(
        rollback_state["grounding_text"], str
    )


def test_apply_ideation_rollback_metrics_updates_and_preserves_tracker_fields():
    workflow = _build_workflow_stub()
    rollback_state = workflow._rollback_ideation_candidate_to_best_state(
        workflow._build_ideation_candidate_trajectory_state(
            _structured_draft("Candidate One", "retrieval"),
            _novelty_report("low", grounding_confidence="high", retrieval_hit_count=3),
            source_stage="reflection_grounding",
        ),
        reason="finalize_semantic_drift",
    )

    updated = workflow._apply_ideation_rollback_metrics(
        rollback_state,
        rollback_count=2,
        last_reason="older_reason",
        last_summary="older_summary",
        last_snapshot={"retrieval_hit_count": 1},
    )

    assert updated[0] == 3
    assert updated[1] == "finalize_semantic_drift"
    assert updated[2].startswith("novelty=low | confidence=high")
    assert updated[3]["retrieval_hit_count"] == 3

    preserved = workflow._apply_ideation_rollback_metrics(
        {},
        rollback_count=updated[0],
        last_reason=updated[1],
        last_summary=updated[2],
        last_snapshot=updated[3],
    )

    assert preserved[0] == 3
    assert preserved[1] == "finalize_semantic_drift"
    assert preserved[2].startswith("novelty=low | confidence=high")
    assert preserved[3]["retrieval_hit_count"] == 3


def test_apply_ideation_loop_side_effect_bookkeeping_updates_counts_and_slot_policy():
    workflow = _build_workflow_stub()
    side_effect_state = workflow._initialize_ideation_loop_side_effect_state()

    updated = workflow._apply_ideation_loop_side_effect_bookkeeping(
        side_effect_state,
        slot_index=1,
        guarded_primary_pass_allowed=True,
        grounding_unknown_rejection_delta=1,
        candidate_discard_delta=2,
        grounding_rejection_delta=1,
        orthogonal_sector_rejection_delta=1,
        benchmark_contract_rejection_delta=1,
        high_overlap_discard_delta=1,
        finalize_drift_discard_delta=1,
        missing_mvp_discard_delta=1,
        benchmark_contract_violation_reason="task_mismatch",
    )

    assert updated is side_effect_state
    assert updated["candidate_discard_count"] == 2
    assert updated["grounding_rejection_count"] == 1
    assert updated["orthogonal_sector_rejection_count"] == 1
    assert updated["benchmark_contract_rejection_count"] == 1
    assert updated["high_overlap_discard_count"] == 1
    assert updated["finalize_drift_discard_count"] == 1
    assert updated["missing_mvp_discard_count"] == 1
    assert updated["last_benchmark_contract_violation_reason"] == "task_mismatch"
    assert updated["slot_failure_policy_state_by_slot"][1] == {
        "guarded_primary_pass_allowed": True,
    }
    assert updated["grounding_unknown_rejections_by_slot"][1] == 1

    preserved = workflow._apply_ideation_loop_side_effect_bookkeeping(
        side_effect_state,
        slot_index=1,
        guarded_primary_pass_allowed=False,
    )

    assert preserved["candidate_discard_count"] == 2
    assert preserved["last_benchmark_contract_violation_reason"] == "task_mismatch"
    assert preserved["slot_failure_policy_state_by_slot"][1] == {
        "guarded_primary_pass_allowed": False,
    }
    assert preserved["grounding_unknown_rejections_by_slot"][1] == 1


def test_build_ideation_runtime_track_profile_preserves_guarded_primary_pass_for_missing_prior_slot():
    workflow = _build_workflow_stub()

    runtime_profile = workflow._build_ideation_runtime_track_profile(
        slot_index=1,
        strategies=workflow.generator._get_diversity_strategies(),
        finalized_hypotheses_by_slot=[None, None, None],
        slot_attempt_counts=[1, 1, 0],
        slot_failure_policy_state_by_slot={
            0: {
                "guarded_primary_pass_allowed": True,
            }
        },
        grounding_unknown_rejections_by_slot={},
        accepted_drafts=[],
        overflow_mode=False,
    )

    assert runtime_profile["track_id"] == "orthogonal"
    assert runtime_profile["construction_mode"] == "primary"
    assert runtime_profile["orthogonality_basis_missing"] is True
    assert runtime_profile["archive_orthogonal_pressure"] == "required"
    assert runtime_profile["scientific_lens_mode"] == "required"
    assert "guarded native-track pass" in runtime_profile["policy_summary"]
    assert any(
        "guarded native-track pass" in requirement
        for requirement in runtime_profile["requirements"]
    )


def test_run_ideation_initial_grounding_rescue_entry_handoff_builds_rescue_budget_and_round_plan():
    workflow = _build_workflow_stub()
    metrics = workflow._initialize_hypothesis_stage_metrics()
    strategies = workflow.generator._get_diversity_strategies()
    track_profile = workflow._build_ideation_candidate_track_profile(2, strategies)
    grounding_report = workflow._annotate_ideation_evidence_tier(
        _novelty_report(
            "unknown",
            grounding_confidence="low",
            entity_normalization_warnings=[],
            similar_papers=[],
            retrieval_hit_count=4,
        )
    )

    handoff = workflow._run_ideation_initial_grounding_rescue_entry_handoff(
        metrics,
        draft=_structured_draft("Candidate Three", "latent_sampler"),
        grounding_report=grounding_report,
        track_profile=track_profile,
        reflection_rounds=2,
    )

    assert handoff["rescue_plan"]["rescue_allowed"] is True
    assert handoff["rescue_plan"]["repair_actions"] == ["terminology_normalization"]
    assert handoff["rescue_round_budget"] == 1
    assert handoff["round_plans"] == [
        {"kind": "rescue"},
        {"kind": "standard"},
        {"kind": "standard"},
    ]
    assert handoff["initial_grounding_summary"]
    assert (
        metrics["branch_decisions"]["ideation_last_initial_grounding_summary"]
        == handoff["initial_grounding_summary"]
    )
    assert (
        metrics["branch_decisions"]["ideation_last_initial_grounding_snapshot"][
            "novelty_risk"
        ]
        == "unknown"
    )
    assert (
        metrics["branch_decisions"]["ideation_last_initial_grounding_snapshot"][
            "retrieval_hit_count"
        ]
        == 4
    )


def test_run_ideation_initial_grounding_rescue_entry_handoff_splits_claim_narrowing_from_rescue():
    workflow = _build_workflow_stub()
    metrics = workflow._initialize_hypothesis_stage_metrics()
    strategies = workflow.generator._get_diversity_strategies()
    track_profile = workflow._build_ideation_candidate_track_profile(2, strategies)
    grounding_report = workflow._annotate_ideation_evidence_tier(
        _novelty_report(
            "medium",
            grounding_confidence="high",
            similar_papers=[
                {
                    "title": "Nearest Prior Work",
                    "year": 2024,
                    "citation_count": 12,
                    "overlap_terms": ["retrieval", "adapter"],
                    "source": "openalex",
                    "url": "https://openalex.org/W-nearest",
                }
            ],
            retrieval_hit_count=3,
        )
    )

    handoff = workflow._run_ideation_initial_grounding_rescue_entry_handoff(
        metrics,
        draft=_structured_draft("Candidate Three", "latent_sampler"),
        grounding_report=grounding_report,
        track_profile=track_profile,
        reflection_rounds=2,
    )

    assert handoff["rescue_plan"]["rescue_allowed"] is True
    assert handoff["rescue_plan"]["repair_actions"] == ["claim_narrowing"]
    assert handoff["rescue_round_budget"] == 0
    assert handoff["round_plans"] == [
        {"kind": "claim_narrowing", "guidance": handoff["rescue_plan"]["guidance"]},
        {"kind": "standard"},
        {"kind": "standard"},
    ]


def test_run_ideation_initial_grounding_post_entry_bootstrap_keeps_tier_c_candidate_alive_and_bootstraps_history():
    workflow = _build_workflow_stub()
    side_effect_state = workflow._initialize_ideation_loop_side_effect_state()
    grounding_report = workflow._annotate_ideation_evidence_tier(
        _novelty_report(
            "unknown",
            grounding_confidence="low",
            similar_papers=[],
            retrieval_hit_count=3,
            entity_normalization_warnings=[
                "Mechanism terms are too sparse for stable grounding.",
            ],
        )
    )

    bootstrap = workflow._run_ideation_initial_grounding_post_entry_bootstrap(
        side_effect_state,
        slot_index=0,
        draft=_structured_draft("Candidate One", "retrieval"),
        grounding_report=grounding_report,
        grounding_unknown_count=0,
        require_grounding=True,
        rescue_round_budget=0,
        rejected_draft_records=[],
    )

    assert bootstrap["continue_outer_loop"] is False
    assert bootstrap["grounding_unknown_count"] == 1
    assert isinstance(bootstrap["grounding_text"], str) and bootstrap["grounding_text"]
    assert bootstrap["high_overlap_rounds"] == 0
    assert bootstrap["reflection_aborted"] is False
    assert bootstrap["rescue_rounds_used"] == 0
    assert bootstrap["anchor_repair_rounds_used"] == 0
    assert len(bootstrap["candidate_trajectory_history"]) == 1
    assert bootstrap["candidate_trajectory_history"][0]["source_stage"] == "initial_grounding"
    assert bootstrap["best_rollback_state"] is None
    assert side_effect_state["grounding_rejection_count"] == 0


def test_run_ideation_initial_grounding_post_entry_bootstrap_marks_wildcard_overflow_downgrade_after_zero_hit_tier_d():
    workflow = _build_workflow_stub()
    side_effect_state = workflow._initialize_ideation_loop_side_effect_state()
    benchmark_evidence_bundle = {
        "resolution_status": "fallback",
        "protocol": {
            "task": "multi_state_structure_prediction",
            "dataset_or_benchmark": "apo_holo_paired_set",
            "metric": "rmsd_mean",
        },
        "selected_target": {
            "model_name": "BioEmu",
            "comparability": "adjacent",
        },
    }
    _, stage_brief = workflow._build_generation_literature_context(
        original_goal="Improve protein docking accuracy",
        goal="Improve protein docking accuracy with a benchmark-grounded candidate",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=benchmark_evidence_bundle,
        include_benchmark_contract=False,
    )
    benchmark_contract_snapshot = workflow._build_ideation_benchmark_contract_snapshot(
        benchmark_evidence_bundle
    )
    strategies = workflow.generator._get_diversity_strategies()
    track_profile = workflow._apply_stage_brief_guardrails_to_track_profile(
        workflow._build_ideation_candidate_track_profile(2, strategies),
        stage_brief,
    )
    track_profile["stable_frame"] = workflow._build_ideation_candidate_stable_frame(
        slot_index=2,
        track_profile=track_profile,
        benchmark_contract_snapshot=benchmark_contract_snapshot,
        hypothesis_stage_brief=stage_brief,
        scientific_lens="",
    )
    grounding_report = workflow._annotate_ideation_evidence_tier(
        _novelty_report(
            "unknown",
            grounding_confidence="unknown",
            similar_papers=[],
            retrieval_hit_count=0,
        )
    )

    bootstrap = workflow._run_ideation_initial_grounding_post_entry_bootstrap(
        side_effect_state,
        slot_index=2,
        draft=_structured_draft("Candidate Docking", "retrieval"),
        grounding_report=grounding_report,
        track_profile=track_profile,
        grounding_unknown_count=0,
        require_grounding=True,
        rescue_round_budget=0,
        rejected_draft_records=[],
    )

    assert bootstrap["continue_outer_loop"] is True
    assert side_effect_state["slot_failure_policy_state_by_slot"][2][
        "wildcard_nearer_protocol_on_overflow"
    ] is True


def test_apply_ideation_reflection_rollback_outcome_handoff_restores_best_state_and_preserves_noop_state():
    workflow = _build_workflow_stub()
    best_state = workflow._build_ideation_candidate_trajectory_state(
        _structured_draft("Candidate One", "retrieval"),
        _novelty_report("low", grounding_confidence="high", retrieval_hit_count=3),
        source_stage="reflection_grounding",
    )
    current_draft = _structured_draft("Candidate Two", "spectral_router")
    current_grounding_report = _novelty_report(
        "medium",
        grounding_confidence="high",
        retrieval_hit_count=2,
    )

    applied = workflow._apply_ideation_reflection_rollback_outcome_handoff(
        best_state,
        rollback_reason="reflection_grounding_tier_d",
        rollback_log_message="[Ideation] rollback applied",
        rollback_count=1,
        last_reason="older_reason",
        last_summary="older_summary",
        last_snapshot={"retrieval_hit_count": 1},
        current_draft=current_draft,
        current_grounding_report=current_grounding_report,
        current_grounding_text="Current grounding summary",
        high_overlap_rounds=0,
    )

    assert applied[0] is True
    assert applied[1] == 2
    assert applied[2] == "reflection_grounding_tier_d"
    assert applied[3].startswith("novelty=low | confidence=high")
    assert applied[4]["retrieval_hit_count"] == 3
    assert applied[5]["title"] == "Candidate One"
    assert applied[6]["novelty_risk"] == "low"
    assert isinstance(applied[7], str) and applied[7]
    assert applied[8] == 0

    preserved = workflow._apply_ideation_reflection_rollback_outcome_handoff(
        None,
        rollback_reason="reflection_grounding_tier_d",
        rollback_log_message="[Ideation] rollback applied",
        rollback_count=applied[1],
        last_reason=applied[2],
        last_summary=applied[3],
        last_snapshot=applied[4],
        current_draft=current_draft,
        current_grounding_report=current_grounding_report,
        current_grounding_text="Current grounding summary",
        high_overlap_rounds="not_an_int",
    )

    assert preserved[0] is False
    assert preserved[1] == 2
    assert preserved[2] == "reflection_grounding_tier_d"
    assert preserved[3].startswith("novelty=low | confidence=high")
    assert preserved[4]["retrieval_hit_count"] == 3
    assert preserved[5]["title"] == "Candidate Two"
    assert preserved[6]["novelty_risk"] == "medium"
    assert preserved[7] == "Current grounding summary"
    assert preserved[8] == 0


def test_initialize_ideation_candidate_history_sets_initial_best_state_when_eligible():
    workflow = _build_workflow_stub()

    history, best_state = workflow._initialize_ideation_candidate_history(
        _structured_draft("Candidate One", "retrieval"),
        _novelty_report("low", grounding_confidence="high", retrieval_hit_count=3),
        source_stage="initial_grounding",
    )

    assert len(history) == 1
    assert history[0]["source_stage"] == "initial_grounding"
    assert history[0]["rollback_eligible"] is True
    assert best_state == history[0]


def test_append_ideation_candidate_history_state_updates_best_state_and_count():
    workflow = _build_workflow_stub()
    history, best_state = workflow._initialize_ideation_candidate_history(
        _structured_draft("Candidate One", "retrieval"),
        _novelty_report("unknown", grounding_confidence="low", similar_papers=[], retrieval_hit_count=0),
        source_stage="initial_grounding",
    )

    updated_history, updated_best_state, candidate_state, history_count = (
        workflow._append_ideation_candidate_history_state(
            history,
            best_state,
            draft_payload=_structured_draft("Candidate One Revised", "retrieval"),
            grounding_payload=_novelty_report("low", grounding_confidence="high", retrieval_hit_count=2),
            source_stage="reflection_grounding",
            round_kind="standard",
            round_index=1,
        )
    )

    assert len(updated_history) == 2
    assert history_count == 2
    assert candidate_state["source_stage"] == "reflection_grounding"
    assert candidate_state["round_kind"] == "standard"
    assert candidate_state["round_index"] == 1
    assert candidate_state["rollback_eligible"] is True
    assert updated_best_state == candidate_state


def test_apply_reflection_round_plan_bridge_inserts_anchor_repair_round_after_reflection():
    workflow = _build_workflow_stub()
    round_plans = [{"kind": "standard"}]

    updated_round_plans, scheduled = workflow._apply_reflection_round_plan_bridge(
        round_plans,
        loop_round_idx=1,
        round_kind="standard",
        anchor_repair_rounds_used=0,
        anchor_track_repair_plan={
            "repair_allowed": True,
            "guidance": "Narrow the claim without changing the hypothesis family.",
            "repair_actions": ["claim_narrowing"],
            "reason": "reflection_anchor_overlap_needs_narrowing",
            "contract_snapshot": {
                "primary_baseline": "ESMFold",
            },
        },
    )

    assert scheduled is True
    assert round_plans == [{"kind": "standard"}]
    assert len(updated_round_plans) == 2
    assert updated_round_plans[0]["kind"] == "standard"
    assert updated_round_plans[1]["kind"] == "anchor_repair"
    assert updated_round_plans[1]["guidance"] == (
        "Narrow the claim without changing the hypothesis family."
    )
    assert updated_round_plans[1]["repair_actions"] == ["claim_narrowing"]
    assert updated_round_plans[1]["reason"] == "reflection_anchor_overlap_needs_narrowing"
    assert updated_round_plans[1]["contract_snapshot"] == {
        "primary_baseline": "ESMFold",
    }


def test_apply_reflection_round_plan_bridge_does_not_insert_second_anchor_repair_round():
    workflow = _build_workflow_stub()
    round_plans = [{"kind": "anchor_repair"}]

    updated_round_plans, scheduled = workflow._apply_reflection_round_plan_bridge(
        round_plans,
        loop_round_idx=1,
        round_kind="anchor_repair",
        anchor_repair_rounds_used=1,
        anchor_track_repair_plan={
            "repair_allowed": True,
            "guidance": "This should not be inserted twice.",
            "repair_actions": ["claim_narrowing"],
            "reason": "duplicate_anchor_repair_should_not_schedule",
            "contract_snapshot": {
                "primary_baseline": "ESMFold",
            },
        },
    )

    assert scheduled is False
    assert updated_round_plans == [{"kind": "anchor_repair"}]


def test_run_ideation_reflection_round_preamble_updates_rescue_and_anchor_repair_payloads():
    workflow = _build_workflow_stub()

    rescue_preamble = workflow._run_ideation_reflection_round_preamble(
        {"kind": "rescue"},
        grounding_text="Grounding summary",
        rescue_plan={
            "guidance": "Normalize terminology without weakening the grounding gate.",
        },
        loop_round_idx=1,
        total_rounds=2,
        rescue_rounds_used=0,
        anchor_repair_rounds_used=0,
        track_rescue_count=0,
        anchor_track_repair_count=0,
    )

    assert rescue_preamble["round_kind"] == "rescue"
    assert rescue_preamble["round_label"] == "Rescue"
    assert rescue_preamble["rescue_rounds_used"] == 1
    assert rescue_preamble["track_rescue_count"] == 1
    assert rescue_preamble["anchor_repair_rounds_used"] == 0
    assert rescue_preamble["anchor_track_repair_count"] == 0
    assert "TRACK-AWARE RESCUE DIRECTIVE:" in rescue_preamble["round_grounding_text"]
    assert "Normalize terminology without weakening the grounding gate." in (
        rescue_preamble["round_grounding_text"]
    )

    anchor_repair_preamble = workflow._run_ideation_reflection_round_preamble(
        {
            "kind": "anchor_repair",
            "guidance": "Repair the anchor drift without changing the hypothesis family.",
        },
        grounding_text="Grounding summary",
        rescue_plan={},
        loop_round_idx=2,
        total_rounds=2,
        rescue_rounds_used=0,
        anchor_repair_rounds_used=0,
        track_rescue_count=0,
        anchor_track_repair_count=0,
    )

    assert anchor_repair_preamble["round_kind"] == "anchor_repair"
    assert anchor_repair_preamble["round_label"] == "Anchor repair"
    assert anchor_repair_preamble["rescue_rounds_used"] == 0
    assert anchor_repair_preamble["track_rescue_count"] == 0
    assert anchor_repair_preamble["anchor_repair_rounds_used"] == 1
    assert anchor_repair_preamble["anchor_track_repair_count"] == 1
    assert "ANCHOR-TRACK REPAIR DIRECTIVE:" in (
        anchor_repair_preamble["round_grounding_text"]
    )
    assert "Repair the anchor drift without changing the hypothesis family." in (
        anchor_repair_preamble["round_grounding_text"]
    )

    claim_narrowing_preamble = workflow._run_ideation_reflection_round_preamble(
        {
            "kind": "claim_narrowing",
            "guidance": "Narrow the claim without using the rescue channel.",
        },
        grounding_text="Grounding summary",
        rescue_plan={},
        loop_round_idx=2,
        total_rounds=2,
        rescue_rounds_used=0,
        anchor_repair_rounds_used=0,
        track_rescue_count=0,
        anchor_track_repair_count=0,
    )

    assert claim_narrowing_preamble["round_kind"] == "claim_narrowing"
    assert claim_narrowing_preamble["round_label"] == "Claim narrowing"
    assert claim_narrowing_preamble["rescue_rounds_used"] == 0
    assert claim_narrowing_preamble["track_rescue_count"] == 0
    assert claim_narrowing_preamble["anchor_repair_rounds_used"] == 0
    assert claim_narrowing_preamble["anchor_track_repair_count"] == 0
    assert "CLAIM-NARROWING DIRECTIVE:" in claim_narrowing_preamble["round_grounding_text"]
    assert "Narrow the claim without using the rescue channel." in (
        claim_narrowing_preamble["round_grounding_text"]
    )


def test_run_ideation_reflection_round_execution_bridge_records_duration_and_snapshot():
    generator = _GeneratorStub(
        reflect_responses=[_structured_draft("Candidate One Revised", "retrieval")]
    )
    workflow = _build_workflow_stub(generator=generator)
    metrics = workflow._initialize_hypothesis_stage_metrics()

    execution = workflow._run_ideation_reflection_round_execution_bridge(
        metrics,
        draft=_structured_draft("Candidate One", "retrieval"),
        round_grounding_text="Grounding summary with rescue hints",
        archive_context="Archive context",
        benchmark_contract="Benchmark contract",
        loop_round_idx=1,
        reflection_rounds_used=0,
    )

    assert execution["draft_before_reflection"]["title"] == "Candidate One"
    assert execution["draft"]["title"] == "Candidate One Revised"
    assert execution["reflection_rounds_used"] == 1
    assert metrics["step_durations"]["ideation_reflection"] >= 0.0
    assert len(generator.reflect_calls) == 1
    assert generator.reflect_calls[0]["novelty_grounding"] == "Grounding summary with rescue hints"
    assert generator.reflect_calls[0]["archive_context"] == "Archive context"
    assert generator.reflect_calls[0]["benchmark_contract"] == "Benchmark contract"
    assert generator.reflect_calls[0]["round_idx"] == 1


def test_run_ideation_reflection_result_validation_gate_rolls_back_contract_violation():
    workflow = _build_workflow_stub()
    metrics = workflow._initialize_hypothesis_stage_metrics()
    side_effect_state = workflow._initialize_ideation_loop_side_effect_state()
    best_state = workflow._build_ideation_candidate_trajectory_state(
        _structured_draft("Candidate One", "retrieval"),
        _novelty_report("low", grounding_confidence="high", retrieval_hit_count=3),
        source_stage="initial_grounding",
    )
    violating_draft = _structured_draft("Candidate Drifted", "retrieval")
    violating_draft["benchmark_plan"]["task"] = "single_state_structure_prediction"

    validation = workflow._run_ideation_reflection_result_validation_gate(
        metrics,
        side_effect_state,
        draft=violating_draft,
        grounding_report=_novelty_report(
            "low",
            grounding_confidence="high",
            retrieval_hit_count=3,
        ),
        grounding_text="Grounding summary",
        best_rollback_state=best_state,
        best_state_rollback_count=0,
        last_best_state_rollback_reason="",
        last_best_state_rollback_summary="",
        last_best_state_rollback_snapshot={},
        benchmark_contract_snapshot={
            "task": "multi_state_structure_prediction",
            "dataset_or_benchmark": "apo_holo_paired_set",
            "metric_family": "rmsd_mean",
        },
        stable_frame={},
        track_profile={},
        round_kind="standard",
        round_plan={},
        rescue_plan={},
        slot_index=0,
        high_overlap_rounds=0,
        last_orthogonal_sector_alignment={},
        rejected_draft_records=[],
    )

    assert validation["proceed_to_grounding"] is False
    assert validation["reflection_aborted"] is False
    assert validation["draft"]["title"] == "Candidate One"
    assert validation["grounding_report"]["novelty_risk"] == "low"
    assert validation["grounding_text"]
    assert validation["high_overlap_rounds"] == 0
    assert validation["best_state_rollback_count"] == 1
    assert (
        validation["last_best_state_rollback_reason"]
        == "reflection_benchmark_contract_violation_task_mismatch"
    )
    assert side_effect_state["benchmark_contract_rejection_count"] == 0


def test_restore_ideation_working_state_from_rollback_resets_high_overlap_and_restores_payload():
    workflow = _build_workflow_stub()
    rollback_state = workflow._rollback_ideation_candidate_to_best_state(
        workflow._build_ideation_candidate_trajectory_state(
            _structured_draft("Candidate One", "retrieval"),
            _novelty_report("low", grounding_confidence="high", retrieval_hit_count=3),
            source_stage="reflection_grounding",
        ),
        reason="reflection_grounding_tier_d",
    )

    draft, grounding_report, grounding_text, high_overlap_rounds = (
        workflow._restore_ideation_working_state_from_rollback(
            rollback_state,
            high_overlap_rounds=0,
        )
    )

    assert draft["title"] == "Candidate One"
    assert grounding_report["novelty_risk"] == "low"
    assert isinstance(grounding_text, str) and grounding_text
    assert high_overlap_rounds == 0


def test_restore_ideation_working_state_from_rollback_normalizes_overlap_counter_input():
    workflow = _build_workflow_stub()
    rollback_state = workflow._rollback_ideation_candidate_to_best_state(
        workflow._build_ideation_candidate_trajectory_state(
            _structured_draft("Candidate Two", "spectral_router"),
            _novelty_report("low", grounding_confidence="high", retrieval_hit_count=2),
            source_stage="preaccept_quality_repair_grounding",
        ),
        reason="preaccept_quality_repair_grounding_tier_d",
    )

    draft, grounding_report, grounding_text, high_overlap_rounds = (
        workflow._restore_ideation_working_state_from_rollback(
            rollback_state,
            high_overlap_rounds="not_an_int",
        )
    )

    assert draft["title"] == "Candidate Two"
    assert grounding_report["retrieval_hit_count"] == 2
    assert isinstance(grounding_text, str) and grounding_text
    assert high_overlap_rounds == 0


def test_finalize_ideation_candidate_returns_text_and_metadata_from_generator():
    generator = _GeneratorStub(
        finalize_responses=[_markdown_for_title("Candidate Final")],
        finalize_metadata_responses=[
            {
                "mode": "finalize_structured_draft",
                "response_received": True,
                "parse_success": True,
                "fallback_used": False,
                "retry_used": False,
                "semantic_drift_detected": False,
                "drift_issue_count": 0,
            }
        ],
    )
    workflow = _build_workflow_stub(generator=generator)

    finalized_text, finalize_metadata = workflow._finalize_ideation_candidate(
        _structured_draft("Candidate Final", "retrieval"),
        benchmark_contract="",
    )

    assert "Candidate Final" in finalized_text
    assert finalize_metadata["mode"] == "finalize_structured_draft"
    assert finalize_metadata["semantic_drift_detected"] is False


def test_run_ideation_finalize_stage_handoff_rolls_back_finalize_drift_and_returns_ready_state():
    generator = _GeneratorStub(
        finalize_responses=[
            _markdown_for_title("Candidate Final"),
            _markdown_for_title("Candidate Final"),
        ],
        finalize_metadata_responses=[
            {
                "mode": "finalize_structured_draft",
                "response_received": True,
                "parse_success": False,
                "fallback_used": True,
                "retry_used": True,
                "semantic_drift_detected": True,
                "drift_issue_count": 2,
            },
            {
                "mode": "finalize_structured_draft",
                "response_received": True,
                "parse_success": True,
                "fallback_used": False,
                "retry_used": False,
                "semantic_drift_detected": False,
                "drift_issue_count": 0,
            },
        ],
    )
    workflow = _build_workflow_stub(generator=generator)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    best_state = workflow._build_ideation_candidate_trajectory_state(
        _structured_draft("Candidate Final", "retrieval"),
        _novelty_report("low", grounding_confidence="high", retrieval_hit_count=3),
        source_stage="reflection_grounding",
    )
    side_effect_state = workflow._initialize_ideation_loop_side_effect_state()

    handoff = workflow._run_ideation_finalize_stage_handoff(
        metrics,
        draft=_structured_draft("Candidate Final", "retrieval"),
        grounding_report=_novelty_report(
            "low",
            grounding_confidence="high",
            retrieval_hit_count=3,
        ),
        grounding_text="Grounding summary",
        best_rollback_state=best_state,
        best_state_rollback_count=0,
        last_best_state_rollback_reason="",
        last_best_state_rollback_summary="",
        last_best_state_rollback_snapshot={},
        side_effect_state=side_effect_state,
        benchmark_contract="",
        rejected_draft_records=[],
    )

    assert handoff["continue_outer_loop"] is False
    assert "Candidate Final" in handoff["finalized_text"]
    assert handoff["finalize_metadata"]["semantic_drift_detected"] is False
    assert handoff["best_state_rollback_count"] == 1
    assert handoff["last_best_state_rollback_reason"] == "finalize_semantic_drift"
    assert side_effect_state["candidate_discard_count"] == 0
    assert side_effect_state["finalize_drift_discard_count"] == 0
    assert metrics["step_durations"]["ideation_finalize"] >= 0.0


def test_run_ideation_pre_grounding_orthogonal_sector_handoff_repairs_and_returns_grounding_ready_state():
    off_target_draft = {
        **_structured_draft("Candidate Two", "retrieval memory"),
        "mechanism_tags": ["retrieval memory", "adapter"],
        "implementation_diff": [
            "Add retrieval over a compact external memory bank for candidate conditioning.",
            "Keep the comparator explicit and the MVP bounded.",
        ],
    }
    off_target_draft["primary_baseline"] = "BioEmu"
    repaired_draft = {
        **_structured_draft("Candidate Two Repaired", "state token"),
        "mechanism_tags": ["state token", "adapter"],
        "implementation_diff": [
            "Inject a state token pairing stage into the input preprocessing path.",
            "Keep the comparator explicit and the MVP bounded.",
        ],
    }
    repaired_draft["primary_baseline"] = "BioEmu"
    generator = _GeneratorStub(reflect_responses=[repaired_draft])
    workflow = _build_workflow_stub(generator=generator)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    side_effect_state = workflow._initialize_ideation_loop_side_effect_state()
    rejected_draft_records = []

    handoff = workflow._run_ideation_pre_grounding_orthogonal_sector_handoff(
        metrics,
        draft=off_target_draft,
        track_profile={
            "track_id": "orthogonal",
            "target_mutation_family": "data_and_input_processing",
            "target_mutation_family_enforcement_mode": "host_enforced_required",
        },
        archive_context="Prior archive context",
        benchmark_contract="",
        benchmark_contract_snapshot={},
        stable_frame={},
        side_effect_state=side_effect_state,
        orthogonal_sector_repair_count=0,
        last_orthogonal_sector_alignment={},
        rejected_draft_records=rejected_draft_records,
    )

    assert handoff["continue_outer_loop"] is False
    assert handoff["draft"]["title"] == "Candidate Two Repaired"
    assert handoff["orthogonal_sector_repair_count"] == 1
    assert handoff["last_orthogonal_sector_alignment"]["aligned"] is True
    assert (
        handoff["last_orthogonal_sector_alignment"]["dominant_mutation_family"]
        == "data_and_input_processing"
    )
    assert rejected_draft_records == []
    assert side_effect_state["candidate_discard_count"] == 0
    assert side_effect_state["orthogonal_sector_rejection_count"] == 0
    assert metrics["step_durations"]["ideation_orthogonal_sector_realign"] >= 0.0
    assert (
        metrics["branch_decisions"]["ideation_last_orthogonal_sector_alignment"][
            "aligned"
        ]
        is True
    )
    assert len(generator.reflect_calls) == 1
    assert "ORTHOGONAL TARGET-SECTOR DIRECTIVE:" in generator.reflect_calls[0][
        "novelty_grounding"
    ]
    assert "Required target mechanism family: data_and_input_processing" in (
        generator.reflect_calls[0]["novelty_grounding"]
    )


def test_run_ideation_preaccept_repair_finalize_records_duration_and_returns_finalize_output():
    generator = _GeneratorStub(
        finalize_responses=[_markdown_for_title("Candidate Repair Final")],
        finalize_metadata_responses=[
            {
                "mode": "finalize_structured_draft",
                "response_received": True,
                "parse_success": True,
                "fallback_used": False,
                "retry_used": False,
                "semantic_drift_detected": False,
                "drift_issue_count": 0,
            }
        ],
    )
    workflow = _build_workflow_stub(generator=generator)
    metrics = workflow._initialize_hypothesis_stage_metrics()

    finalized_text, finalize_metadata = workflow._run_ideation_preaccept_repair_finalize(
        metrics,
        _structured_draft("Candidate Repair Final", "retrieval"),
        benchmark_contract="",
    )

    assert "Candidate Repair Final" in finalized_text
    assert finalize_metadata["mode"] == "finalize_structured_draft"
    assert metrics["step_durations"]["ideation_finalize"] >= 0.0

def test_generate_initial_hypotheses_supplements_partial_structured_pool_with_legacy_deficit_and_rejects_duplicate_supplement(
    monkeypatch,
):
    generator = _GeneratorStub(
        draft_responses=[
            {},
            _structured_draft("Candidate Two", "spectral_router"),
            _structured_draft("Candidate Three", "latent_sampler"),
        ],
        finalize_responses=[
            _markdown_for_title("Candidate Two"),
            _markdown_for_title("Candidate Three"),
        ],
        legacy_diversity_responses=[
            _generation_output_for_titles("Candidate Two", "Candidate Four Legacy"),
        ],
    )
    workflow = _build_workflow_stub(generator=generator)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_LOOP_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_USE_BENCHMARK_CONTRACT", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_ARCHIVE_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_SLOT_ATTEMPT_BUDGETS", [1, 1, 1])
    monkeypatch.setattr(HypothesisConfig, "IDEATION_OVERFLOW_ATTEMPTS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", False)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 3)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=None,
        hypothesis_stage_metrics=metrics,
    )

    assert gen_error == "success"
    hypotheses = workflow._parse_hypotheses_from_generation_output(hypotheses_raw)
    assert len(hypotheses) == 3
    assert "Candidate Two" in hypotheses[0]
    assert "Candidate Three" in hypotheses[1]
    assert "Candidate Four Legacy" in hypotheses[2]
    assert hypotheses_raw.count("**Core Innovation**: Candidate Two introduces a narrow mechanism-level extension.") == 1
    assert generator.legacy_diversity_calls[0]["n"] == 1
    assert metrics["branch_decisions"]["generation_strategy"] == "ideation_loop_plus_legacy_supplement_full"
    assert metrics["branch_decisions"]["ideation_scaffold_fallback_used"] is True
    assert metrics["branch_decisions"]["ideation_finalized_count"] == 2
    assert metrics["branch_decisions"]["ideation_full_candidate_pool_achieved"] is False
    assert metrics["branch_decisions"]["ideation_unfilled_slot_count"] == 1
    assert metrics["branch_decisions"]["ideation_structured_hypothesis_count"] == 2
    assert metrics["branch_decisions"]["ideation_legacy_supplement_hypothesis_count"] == 1
    assert metrics["branch_decisions"]["ideation_remaining_deficit_after_structured"] == 1
    assert metrics["branch_decisions"]["ideation_legacy_supplement_invoked"] is True
    assert metrics["branch_decisions"]["ideation_legacy_supplement_duplicate_rejection_count"] == 1
    assert metrics["branch_decisions"]["ideation_final_hypothesis_count"] == 3
    assert metrics["branch_decisions"]["ideation_final_pool_outcome"] == "full"


def test_generate_initial_hypotheses_returns_partial_success_when_legacy_supplement_does_not_fill_deficit(
    monkeypatch,
):
    generator = _GeneratorStub(
        draft_responses=[
            _structured_draft("Candidate One", "retrieval"),
            {},
            {},
        ],
        finalize_responses=[
            _markdown_for_title("Candidate One"),
        ],
        legacy_diversity_responses=[
            _generation_output_for_titles("Candidate Two Legacy"),
        ],
    )
    workflow = _build_workflow_stub(generator=generator)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_LOOP_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_USE_BENCHMARK_CONTRACT", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_ARCHIVE_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_SLOT_ATTEMPT_BUDGETS", [1, 1, 1])
    monkeypatch.setattr(HypothesisConfig, "IDEATION_OVERFLOW_ATTEMPTS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", False)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 3)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=None,
        hypothesis_stage_metrics=metrics,
    )

    assert gen_error == "success"
    hypotheses = workflow._parse_hypotheses_from_generation_output(hypotheses_raw)
    assert len(hypotheses) == 2
    assert "Candidate One" in hypotheses[0]
    assert "Candidate Two Legacy" in hypotheses[1]
    assert generator.legacy_diversity_calls[0]["n"] == 2
    assert metrics["branch_decisions"]["generation_strategy"] == "ideation_loop_plus_legacy_supplement_partial"
    assert metrics["branch_decisions"]["ideation_scaffold_fallback_used"] is True
    assert metrics["branch_decisions"]["ideation_finalized_count"] == 1
    assert metrics["branch_decisions"]["ideation_full_candidate_pool_achieved"] is False
    assert metrics["branch_decisions"]["ideation_unfilled_slot_count"] == 2
    assert metrics["branch_decisions"]["ideation_structured_hypothesis_count"] == 1
    assert metrics["branch_decisions"]["ideation_legacy_supplement_hypothesis_count"] == 1
    assert metrics["branch_decisions"]["ideation_remaining_deficit_after_structured"] == 2
    assert metrics["branch_decisions"]["ideation_legacy_supplement_invoked"] is True
    assert metrics["branch_decisions"]["ideation_legacy_supplement_duplicate_rejection_count"] == 0
    assert metrics["branch_decisions"]["ideation_final_hypothesis_count"] == 2
    assert metrics["branch_decisions"]["ideation_final_pool_outcome"] == "partial"


def test_generate_initial_hypotheses_uses_legacy_supplement_when_ideation_loop_returns_no_usable_hypotheses(
    monkeypatch,
):
    generator = _GeneratorStub(
        draft_responses=[{}],
        legacy_diversity_responses=[_generation_output_for_titles("Legacy Recovery Candidate")],
    )
    workflow = _build_workflow_stub(generator=generator)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_LOOP_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_USE_BENCHMARK_CONTRACT", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 1)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", True)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 1)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle={
            "resolution_status": "fallback",
            "protocol": {
                "task": "multi_state_structure_prediction",
                "dataset_or_benchmark": "apo_holo_paired_set",
                "metric": "rmsd_mean",
            },
        },
        hypothesis_stage_metrics=metrics,
    )

    assert gen_error == "success"
    hypotheses = workflow._parse_hypotheses_from_generation_output(hypotheses_raw)
    assert len(hypotheses) == 1
    assert "Legacy Recovery Candidate" in hypotheses[0]
    assert generator.legacy_diversity_calls[0]["n"] == 1
    assert metrics["branch_decisions"]["generation_strategy"] == "legacy_supplement_only_full"
    assert metrics["branch_decisions"]["ideation_scaffold_fallback_used"] is True
    assert metrics["branch_decisions"]["ideation_finalized_count"] == 0
    assert metrics["branch_decisions"]["ideation_structured_hypothesis_count"] == 0
    assert metrics["branch_decisions"]["ideation_legacy_supplement_hypothesis_count"] == 1
    assert metrics["branch_decisions"]["ideation_remaining_deficit_after_structured"] == 1
    assert metrics["branch_decisions"]["ideation_legacy_supplement_invoked"] is True
    assert metrics["branch_decisions"]["ideation_legacy_supplement_duplicate_rejection_count"] == 0
    assert metrics["branch_decisions"]["ideation_final_hypothesis_count"] == 1
    assert metrics["branch_decisions"]["ideation_final_pool_outcome"] == "full"


def test_generate_initial_hypotheses_returns_partial_success_when_only_legacy_supplement_recovers_subset(
    monkeypatch,
):
    generator = _GeneratorStub(
        draft_responses=[{}],
        legacy_diversity_responses=[
            _generation_output_for_titles("Legacy Recovery Candidate"),
        ],
    )
    workflow = _build_workflow_stub(generator=generator)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_LOOP_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_USE_BENCHMARK_CONTRACT", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", False)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 3)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=None,
        hypothesis_stage_metrics=metrics,
    )

    assert gen_error == "success"
    hypotheses = workflow._parse_hypotheses_from_generation_output(hypotheses_raw)
    assert len(hypotheses) == 1
    assert "Legacy Recovery Candidate" in hypotheses[0]
    assert generator.legacy_diversity_calls[0]["n"] == 3
    assert metrics["branch_decisions"]["generation_strategy"] == "legacy_supplement_only_partial"
    assert metrics["branch_decisions"]["ideation_scaffold_fallback_used"] is True
    assert metrics["branch_decisions"]["ideation_finalized_count"] == 0
    assert metrics["branch_decisions"]["ideation_structured_hypothesis_count"] == 0
    assert metrics["branch_decisions"]["ideation_legacy_supplement_hypothesis_count"] == 1
    assert metrics["branch_decisions"]["ideation_remaining_deficit_after_structured"] == 3
    assert metrics["branch_decisions"]["ideation_legacy_supplement_invoked"] is True
    assert metrics["branch_decisions"]["ideation_legacy_supplement_duplicate_rejection_count"] == 0
    assert metrics["branch_decisions"]["ideation_final_hypothesis_count"] == 1
    assert metrics["branch_decisions"]["ideation_final_pool_outcome"] == "partial"


def test_generate_initial_hypotheses_discards_repeated_high_overlap_candidate_and_restarts(monkeypatch):
    generator = _GeneratorStub(
        draft_responses=[
            _structured_draft("Candidate One", "retrieval"),
            _structured_draft("Candidate Two", "spectral_router"),
        ],
        finalize_responses=[
            _markdown_for_title("Candidate Two"),
        ],
    )
    librarian = _LibrarianStub(
        reports=[
            _novelty_report("high"),
            _novelty_report("high"),
            _novelty_report("low"),
            _novelty_report("low"),
        ]
    )
    workflow = _build_workflow_stub(generator=generator, librarian=librarian)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_LOOP_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_USE_BENCHMARK_CONTRACT", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_ARCHIVE_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 1)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", False)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 1)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=None,
        hypothesis_stage_metrics=metrics,
    )

    assert gen_error == "success"
    assert "Candidate Two" in hypotheses_raw
    assert "Candidate One" not in hypotheses_raw
    assert len(generator.finalize_calls) == 1
    assert generator.finalize_calls[0]["draft"]["title"] == "Candidate Two"
    assert metrics["branch_decisions"]["ideation_candidate_discard_count"] == 1
    assert metrics["branch_decisions"]["ideation_high_overlap_discard_count"] == 1


def test_generate_initial_hypotheses_rolls_back_when_finalize_drift_has_best_grounded_state(
    monkeypatch,
):
    generator = _GeneratorStub(
        draft_responses=[
            _structured_draft("Candidate One", "retrieval"),
        ],
        finalize_responses=[
            _markdown_for_title("Candidate One"),
            _markdown_for_title("Candidate One"),
        ],
        finalize_metadata_responses=[
            {
                "mode": "finalize_structured_draft",
                "response_received": True,
                "parse_success": False,
                "fallback_used": True,
                "retry_used": True,
                "semantic_drift_detected": True,
                "drift_issue_count": 2,
            },
            {
                "mode": "finalize_structured_draft",
                "response_received": True,
                "parse_success": True,
                "fallback_used": False,
                "retry_used": False,
                "semantic_drift_detected": False,
                "drift_issue_count": 0,
            },
        ],
        legacy_diversity_responses=[_generation_output_for_titles("Legacy Drift Recovery Candidate")],
    )
    librarian = _LibrarianStub(reports=[_novelty_report("low")])
    workflow = _build_workflow_stub(generator=generator, librarian=librarian)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_LOOP_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_USE_BENCHMARK_CONTRACT", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", False)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 1)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=None,
        hypothesis_stage_metrics=metrics,
    )

    assert gen_error == "success"
    hypotheses = workflow._parse_hypotheses_from_generation_output(hypotheses_raw)
    assert len(hypotheses) == 1
    assert "Candidate One" in hypotheses[0]
    assert generator.legacy_diversity_calls == []
    assert len(generator.finalize_calls) == 2
    assert metrics["branch_decisions"]["generation_strategy"] == "ideation_loop"
    assert metrics["branch_decisions"]["ideation_scaffold_fallback_used"] is False
    assert metrics["branch_decisions"]["ideation_candidate_discard_count"] == 0
    assert metrics["branch_decisions"]["ideation_finalize_drift_discard_count"] == 0
    assert metrics["branch_decisions"]["ideation_best_state_rollback_count"] == 1
    assert metrics["branch_decisions"]["ideation_last_best_state_rollback_reason"] == "finalize_semantic_drift"
    assert metrics["branch_decisions"]["ideation_structured_hypothesis_count"] == 1
    assert metrics["branch_decisions"]["ideation_legacy_supplement_hypothesis_count"] == 0
    assert metrics["branch_decisions"]["ideation_remaining_deficit_after_structured"] == 0
    assert metrics["branch_decisions"]["ideation_legacy_supplement_invoked"] is False
    assert metrics["branch_decisions"]["ideation_legacy_supplement_duplicate_rejection_count"] == 0
    assert metrics["branch_decisions"]["ideation_final_hypothesis_count"] == 1
    assert metrics["branch_decisions"]["ideation_final_pool_outcome"] == "full"


def test_generate_initial_hypotheses_hard_fails_when_structured_and_legacy_supplement_both_produce_no_usable_hypotheses(
    monkeypatch,
):
    generator = _GeneratorStub(
        draft_responses=[{}],
        legacy_diversity_responses=[(None, "empty_response")],
        legacy_context_responses=[(None, "empty_response")],
    )
    workflow = _build_workflow_stub(generator=generator)
    metrics = workflow._initialize_hypothesis_stage_metrics()
    monkeypatch.setattr(HypothesisConfig, "IDEATION_LOOP_ENABLED", True)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_USE_BENCHMARK_CONTRACT", False)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_REFLECTION_ROUNDS", 0)
    monkeypatch.setattr(HypothesisConfig, "IDEATION_FINALIZE_REQUIRE_GROUNDING", False)
    monkeypatch.setattr(HypothesisConfig, "CANDIDATE_COUNT", 1)

    hypotheses_raw, gen_error, _ = workflow._generate_initial_hypotheses(
        original_goal="Improve protein structure prediction",
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_evidence_bundle=None,
        hypothesis_stage_metrics=metrics,
    )

    assert hypotheses_raw is None
    assert gen_error == "empty_response"
    assert generator.legacy_diversity_calls[0]["n"] == 1
    assert generator.legacy_context_calls[0]["n"] == 1
    assert metrics["branch_decisions"]["generation_strategy"] == "generation_failed_empty_pool"
    assert metrics["branch_decisions"]["ideation_scaffold_fallback_used"] is True
    assert metrics["branch_decisions"]["ideation_finalized_count"] == 0
    assert metrics["branch_decisions"]["ideation_structured_hypothesis_count"] == 0
    assert metrics["branch_decisions"]["ideation_legacy_supplement_hypothesis_count"] == 0
    assert metrics["branch_decisions"]["ideation_remaining_deficit_after_structured"] == 1
    assert metrics["branch_decisions"]["ideation_legacy_supplement_invoked"] is True
    assert metrics["branch_decisions"]["ideation_legacy_supplement_duplicate_rejection_count"] == 0
    assert metrics["branch_decisions"]["ideation_final_hypothesis_count"] == 0
    assert metrics["branch_decisions"]["ideation_final_pool_outcome"] == "empty"
