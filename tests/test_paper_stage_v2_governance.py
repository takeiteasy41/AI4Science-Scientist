from __future__ import annotations

from pathlib import Path

import pytest

from core.paper_stage_v2.governance import (
    build_governance_freeze_payloads,
    validate_governance_freeze_payloads,
)
from core.paper_stage_v2.input_builder import (
    build_stage_input_snapshot,
    build_stage_input_summary,
    normalize_paper_stage_v2_request,
)
from core.paper_stage_v2.paths import build_paper_stage_v2_paths
from core.settings import PaperConfig


TEST_STAGE_V2_GOVERNANCE_POLICY = {
    "round_budgets": {
        "content_review_patch_loop_max_rounds": 2,
        "page_budget_adjustment_loop_max_rounds": 2,
        "light_content_review_after_page_budget_max_rounds": 1,
        "review_blocked_patch_loop_max_rounds": 2,
    },
    "waive_policy": {
        "allowed_rule_ids": [
            "methodology_figure_required",
            "appendix_artifact_required",
            "body_distinct_citation_count_minimum",
        ]
    },
    "core_artifact_labels": {
        "required_main_text_artifact_classes": [
            "core_result_figure_or_table",
        ],
        "preferred_main_text_artifact_classes": [
            "methodology_figure",
        ],
        "preferred_appendix_artifact_classes": [
            "appendix_figure_or_table",
        ],
    },
}


def _minimal_request_payload() -> dict:
    return normalize_paper_stage_v2_request(
        goal="Produce a paper-ready package.",
        hypothesis="A compact governance freeze reduces downstream ambiguity.",
        domain="nlp",
        domain_metadata={
            "domain_key": "nlp",
            "paper_stage_policy": TEST_STAGE_V2_GOVERNANCE_POLICY,
        },
        experiment_id="exp-governance",
        experiment_results={
            "final_closure": {
                "schema_version": "paper_ready_final_closure_v1",
            },
            "experiment_materials_handoff": {
                "schema_version": "experiment_materials_handoff_v1",
            },
        },
        final_objective_summary={
            "final_objective_status": "satisfied",
            "recommended_next_action": "proceed_to_paper_generation",
        },
        paper_markdown_path="",
    )


def test_build_governance_freeze_payloads_materializes_core_contracts(tmp_path):
    repo_root = tmp_path / "workspace"
    references_dir = repo_root / "references" / "AAAI2026"
    references_dir.mkdir(parents=True)
    (references_dir / "style_reference.md").write_text(
        "# Style reference\n",
        encoding="utf-8",
    )

    paths = build_paper_stage_v2_paths(
        experiment_id="exp-governance",
        repo_root=repo_root,
        output_root="results/paper_multimodal_v2",
    )
    request_payload = _minimal_request_payload()
    payloads = build_governance_freeze_payloads(
        paths=paths,
        request_payload=request_payload,
        input_snapshot_payload=build_stage_input_snapshot(request_payload),
        input_summary_payload=build_stage_input_summary(request_payload),
    )

    assert payloads["submission_readiness_contract"]["single_source_of_truth"] is True
    assert payloads["submission_readiness_contract"]["venue_id"]
    assert payloads["paper_stage_policy"]["round_budgets"][
        "content_review_patch_loop_max_rounds"
    ] == 2
    assert payloads["paper_stage_policy"]["waive_policy"]["allowed_rule_ids"]
    assert payloads["venue_profile"]["slug"]
    assert payloads["reference_exemplar_profile"]["style_only"] is True
    assert (
        payloads["reference_exemplar_profile"]["citation_candidate_source"]
        == "separate"
    )
    assert payloads["reference_exemplar_profile"]["selected_exemplar_count"] == 1
    assert payloads["reference_exemplar_profile"]["selected_exemplars"] == [
        {
            "relative_path": "references/AAAI2026/style_reference.md",
            "file_name": "style_reference.md",
            "extension": ".md",
        }
    ]
    assert payloads["output_files"] == [
        str(paths["submission_readiness_contract_path"]),
        str(paths["reference_exemplar_profile_path"]),
        str(paths["paper_stage_policy_path"]),
        str(paths["venue_profile_path"]),
    ]


def test_validate_governance_freeze_payloads_fails_closed_on_missing_round_budgets(
    tmp_path,
):
    repo_root = tmp_path / "workspace"
    repo_root.mkdir(parents=True)
    paths = build_paper_stage_v2_paths(
        experiment_id="exp-governance-invalid",
        repo_root=repo_root,
        output_root="results/paper_multimodal_v2",
    )
    request_payload = _minimal_request_payload()
    payloads = build_governance_freeze_payloads(
        paths=paths,
        request_payload=request_payload,
        input_snapshot_payload=build_stage_input_snapshot(request_payload),
        input_summary_payload=build_stage_input_summary(request_payload),
    )

    payloads["paper_stage_policy"]["round_budgets"] = {}

    with pytest.raises(RuntimeError, match="governance_freeze_missing_required_field"):
        validate_governance_freeze_payloads(
            {
                "submission_readiness_contract": payloads[
                    "submission_readiness_contract"
                ],
                "reference_exemplar_profile": payloads[
                    "reference_exemplar_profile"
                ],
                "paper_stage_policy": payloads["paper_stage_policy"],
                "venue_profile": payloads["venue_profile"],
            }
        )


def test_build_governance_freeze_payloads_fails_without_explicit_policy_source(
    tmp_path,
    monkeypatch,
):
    repo_root = tmp_path / "workspace"
    repo_root.mkdir(parents=True)
    monkeypatch.setattr(
        PaperConfig,
        "STAGE_V2_GOVERNANCE_POLICY",
        {},
        raising=False,
    )
    paths = build_paper_stage_v2_paths(
        experiment_id="exp-governance-missing-source",
        repo_root=repo_root,
        output_root="results/paper_multimodal_v2",
    )
    request_payload = normalize_paper_stage_v2_request(
        goal="Produce a paper-ready package.",
        hypothesis="Governance must be explicit.",
        domain="nlp",
        domain_metadata={"domain_key": "nlp"},
        experiment_id="exp-governance-missing-source",
        experiment_results={
            "final_closure": {
                "schema_version": "paper_ready_final_closure_v1",
            },
            "experiment_materials_handoff": {
                "schema_version": "experiment_materials_handoff_v1",
            },
        },
        final_objective_summary={
            "final_objective_status": "satisfied",
            "recommended_next_action": "proceed_to_paper_generation",
        },
        paper_markdown_path="",
    )

    with pytest.raises(RuntimeError, match="governance_freeze_missing_required_field"):
        build_governance_freeze_payloads(
            paths=paths,
            request_payload=request_payload,
            input_snapshot_payload=build_stage_input_snapshot(request_payload),
            input_summary_payload=build_stage_input_summary(request_payload),
        )


def test_validate_governance_freeze_payloads_rejects_boolean_round_budget(tmp_path):
    repo_root = tmp_path / "workspace"
    repo_root.mkdir(parents=True)
    paths = build_paper_stage_v2_paths(
        experiment_id="exp-governance-bool-budget",
        repo_root=repo_root,
        output_root="results/paper_multimodal_v2",
    )
    request_payload = _minimal_request_payload()
    payloads = build_governance_freeze_payloads(
        paths=paths,
        request_payload=request_payload,
        input_snapshot_payload=build_stage_input_snapshot(request_payload),
        input_summary_payload=build_stage_input_summary(request_payload),
    )

    payloads["paper_stage_policy"]["round_budgets"][
        "content_review_patch_loop_max_rounds"
    ] = True

    with pytest.raises(
        RuntimeError,
        match="governance_freeze_invalid_core_field:content_review_patch_loop_max_rounds",
    ):
        validate_governance_freeze_payloads(
            {
                "submission_readiness_contract": payloads[
                    "submission_readiness_contract"
                ],
                "reference_exemplar_profile": payloads[
                    "reference_exemplar_profile"
                ],
                "paper_stage_policy": payloads["paper_stage_policy"],
                "venue_profile": payloads["venue_profile"],
            }
        )
