from __future__ import annotations

import json
from pathlib import Path

import pytest

from core.paper_stage_v2.input_builder import normalize_paper_stage_v2_request
from core.settings import PaperConfig
from workflows.discovery_loop import DiscoveryWorkflow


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


def _normalize_path_string(value: str) -> str:
    return str(value).replace("\\", "/")


def _a_block_stage_io_stub(prefix: str) -> dict:
    return {
        "paper_stage_v2_a_block_canonical_paths": {
            "artifact_plan_path": f"{prefix}/artifact_plan.json",
            "artifact_preparation_bundle_path": (
                f"{prefix}/paper_stage_v2/bundles/artifact_preparation_bundle.json"
            ),
            "writeup_inputs_bundle_path": (
                f"{prefix}/paper_stage_v2/bundles/writeup_inputs_bundle.json"
            ),
        },
        "paper_stage_v2_a_block_compatibility_paths": {
            "paper_package_artifact_plan_path": (
                f"{prefix}/paper_package_artifact_plan.json"
            ),
            "hash_refresh_bundle_path": (
                f"{prefix}/paper_stage_v2/bundles/hash_refresh_bundle.json"
            ),
        },
        "paper_stage_v2_a_block_compatibility_policy": {
            "status": "temporary_transition_aid",
            "canonical_external_subflow_order": [
                "evidence_packaging",
                "artifact_preparation",
                "writeup_input_materialization",
            ],
            "compatibility_fields": {
                "paper_stage_v2_paper_package_artifact_plan_path": {
                    "field_role": "compatibility_pointer",
                    "canonical_owner_subflow_id": "artifact_preparation",
                },
                "paper_stage_v2_hash_refresh_bundle_path": {
                    "field_role": "compatibility_pointer",
                    "canonical_owner_subflow_id": "writeup_input_materialization",
                },
            },
        },
        "paper_stage_v2_a_block_dependency_audit": {
            "status": "compatibility_dependencies_remaining",
            "canonical_external_subflow_order": [
                "evidence_packaging",
                "artifact_preparation",
                "writeup_input_materialization",
            ],
            "legacy_top_level_fields": {
                "paper_stage_v2_paper_package_artifact_plan_path": {
                    "field_role": "compatibility_pointer",
                    "canonical_owner_subflow_id": "artifact_preparation",
                },
                "paper_stage_v2_hash_refresh_bundle_path": {
                    "field_role": "compatibility_pointer",
                    "canonical_owner_subflow_id": "writeup_input_materialization",
                },
            },
            "canonical_replacement_fields": {
                "artifact_plan": [
                    "paper_stage_v2_artifact_plan_path",
                    "paper_stage_v2_a_block_canonical_paths.artifact_plan_path",
                ],
                "writeup_input_freeze_metadata": [
                    "writeup_inputs_bundle.json.freeze_metadata",
                    (
                        "writeup_inputs_manifest.json."
                        "writeup_input_materialization_freeze"
                    ),
                ],
            },
            "compatibility_removal_blockers": [
                {
                    "legacy_dependency": (
                        "paper_stage_v2_paper_package_artifact_plan_path"
                    ),
                    "canonical_owner_subflow_id": "artifact_preparation",
                },
                {
                    "legacy_dependency": "paper_stage_v2_hash_refresh_bundle_path",
                    "canonical_owner_subflow_id": "writeup_input_materialization",
                },
            ],
        },
    }


def _default_discovery_citation_candidates(count: int = 18) -> list[dict]:
    return [
        {
            "candidate_id": f"disc_citation_{index:02d}",
            "title": f"Discovery Citation Candidate {index}",
            "authors": ["A. Author", "B. Author"],
            "venue": "EMNLP",
            "year": 2020 + (index % 5),
            "doi": f"10.1000/discovery-citation-{index:02d}",
            "eligible_section_ids": [
                "introduction",
                "related_work",
                "methodology",
                "experiments",
                "conclusion",
            ],
            "grounding_rationale": "Grounded citation candidate for the Discovery integration test.",
        }
        for index in range(1, count + 1)
    ]


class _MemoryStub:
    def __init__(self) -> None:
        self.calls = []

    def add_finding(self, **kwargs) -> None:
        self.calls.append(kwargs)

    def get_related_failures(self, *args, **kwargs):
        return ""


class _ExperimentAgentStub:
    def __init__(self) -> None:
        self.calls = []

    def build_experiment_checkpoint_payload(self, **kwargs):
        payload = {
            "user_goal": kwargs.get("user_goal", ""),
            "goal": kwargs.get("goal", ""),
            "hypothesis": kwargs.get("hypothesis", ""),
        }
        self.calls.append(payload.copy())
        return payload


class _CheckpointStub:
    def __init__(self) -> None:
        self.calls = []

    def save_checkpoint(
        self,
        experiment_id,
        stage,
        payload,
        *,
        migration_shadow=None,
    ) -> None:
        self.calls.append(
            {
                "experiment_id": experiment_id,
                "stage": stage,
                "payload": payload,
                "migration_shadow": migration_shadow,
            }
        )


def _build_workflow_stub() -> DiscoveryWorkflow:
    workflow = object.__new__(DiscoveryWorkflow)
    workflow.current_domain = "protein_structure"
    workflow.current_domain_info = {
        "user_goal": "goal",
        "goal": "goal",
        "domain_key": "protein_structure",
        "domain_context": {
            "name": "Protein Structure Prediction",
            "focus": "Dynamic modeling",
            "key_gaps": ["multi-conformation prediction"],
        },
        "domain_keywords": "protein, fold, TM-score",
        "search_keywords": "protein structure prediction, AlphaFold, TM-score",
        "detected_language": "English",
    }
    workflow.memory = _MemoryStub()
    workflow.experiment_agent = _ExperimentAgentStub()
    workflow.domain_adapter = type(
        "_DomainAdapterStub",
        (),
        {
            "get_domain_context": staticmethod(
                lambda domain: {
                    "name": "Protein Structure Prediction",
                    "focus": "Dynamic modeling",
                    "key_gaps": ["multi-conformation prediction"],
                }
            )
        },
    )()
    return workflow


def test_normalize_paper_stage_v2_request_promotes_multimodal_input_fields():
    request_payload = normalize_paper_stage_v2_request(
        goal="goal",
        hypothesis="hypothesis",
        domain="protein_structure",
        domain_metadata={"domain_key": "protein_structure"},
        experiment_id="exp-promoted-fields",
        experiment_results={
            "final_closure": {"schema_version": "paper_ready_final_closure_v1"},
            "experiment_materials_handoff": {
                "schema_version": "experiment_materials_handoff_v1"
            },
            "stage_loop": {"codex_stage_loop_mode": "host_auto_transition"},
            "benchmark_evidence_bundle": {"benchmark_id": "bench-1"},
            "key_findings": ["finding-1"],
            "citation_candidates": [{"candidate_id": "citation-1"}],
            "related_work_candidates": [{"candidate_id": "related-1"}],
            "reference_candidates": [{"candidate_id": "reference-1"}],
        },
        final_objective_summary={},
        paper_markdown_path="",
    )

    assert request_payload["stage_loop"]["codex_stage_loop_mode"] == "host_auto_transition"
    assert request_payload["benchmark_evidence_bundle"]["benchmark_id"] == "bench-1"
    assert request_payload["key_findings"] == ["finding-1"]
    assert request_payload["citation_candidates"][0]["candidate_id"] == "citation-1"
    assert request_payload["related_work_candidates"][0]["candidate_id"] == "related-1"
    assert request_payload["reference_candidates"][0]["candidate_id"] == "reference-1"


def test_build_multimodal_paper_input_results_merges_partial_payloads_across_sources():
    workflow = _build_workflow_stub()

    live_results = {
        "final_closure": {
            "paper_facing_final_hypothesis": {"text": "live hypothesis"},
            "live_only": True,
        },
        "experiment_materials_handoff": {
            "final_hypothesis": {"text": "live handoff"},
        },
        "stage_loop": {
            "governance": {"owner": "live"},
        },
        "benchmark_evidence_bundle": {
            "resolution_status": "live",
        },
        "stages": {
            "execution": {
                "runtime_status": "completed",
                "artifacts": {"report_md": "live/report.md"},
            }
        },
        "citation_candidates": [
            {"candidate_id": "live-citation"},
            {"candidate_id": "shared-citation"},
        ],
        "related_work_candidates": [{"candidate_id": "live-related"}],
        "reference_candidates": [{"candidate_id": "live-reference"}],
        "key_findings": ["live finding"],
    }
    checkpoint_payload = {
        "final_closure": {
            "paper_facing_final_hypothesis": {"confidence": "high"},
            "checkpoint_only": "kept",
        },
        "experiment_materials_handoff": {
            "schema_version": "experiment_materials_handoff_v1",
            "stage_summary_rows": [{"stage_name": "checkpoint"}],
        },
        "stage_loop": {
            "governance": {"checkpoint_mode": "resume"},
            "budget": {"checkpoint_rounds": 3},
        },
        "benchmark_evidence_bundle": {
            "benchmark_id": "checkpoint-bench",
        },
        "stages": {
            "execution": {
                "artifact_status": "validated",
                "artifacts": {"metrics_json": "checkpoint/metrics.json"},
            }
        },
        "citation_candidates": [
            {"candidate_id": "checkpoint-citation"},
            {"candidate_id": "shared-citation"},
        ],
        "related_work_candidates": [{"candidate_id": "checkpoint-related"}],
        "reference_candidates": [{"candidate_id": "checkpoint-reference"}],
        "key_findings": ["checkpoint finding"],
    }
    publication_view = {
        "final_closure": {
            "schema_version": "paper_ready_final_closure_v1",
            "paper_facing_final_hypothesis": {"source": "publication"},
            "publication_only": "available",
        },
        "experiment_materials_handoff": {
            "publication_summary": "ready",
        },
        "stage_loop": {
            "governance": {"publication_mode": "strict"},
            "budget": {"max_rounds": 2},
        },
        "benchmark_evidence_bundle": {
            "publication_reason": "carry_over",
        },
        "stages": {
            "execution": {
                "status": "completed",
                "artifacts": {
                    "dataset_manifest_json": "publication/dataset_manifest.json"
                },
            }
        },
        "citation_candidates": [{"candidate_id": "publication-citation"}],
        "related_work_candidates": [{"candidate_id": "publication-related"}],
        "reference_candidates": [{"candidate_id": "publication-reference"}],
        "key_findings": ["publication finding"],
    }

    merged = workflow._build_multimodal_paper_input_results(
        experiment_results=live_results,
        resume_checkpoint_payload=checkpoint_payload,
        publication_view=publication_view,
    )

    assert merged["final_closure"]["schema_version"] == "paper_ready_final_closure_v1"
    assert (
        merged["final_closure"]["paper_facing_final_hypothesis"]["text"]
        == "live hypothesis"
    )
    assert (
        merged["final_closure"]["paper_facing_final_hypothesis"]["confidence"]
        == "high"
    )
    assert (
        merged["final_closure"]["paper_facing_final_hypothesis"]["source"]
        == "publication"
    )
    assert merged["final_closure"]["checkpoint_only"] == "kept"
    assert merged["final_closure"]["publication_only"] == "available"
    assert (
        merged["experiment_materials_handoff"]["schema_version"]
        == "experiment_materials_handoff_v1"
    )
    assert merged["experiment_materials_handoff"]["publication_summary"] == "ready"
    assert merged["stage_loop"]["governance"]["owner"] == "live"
    assert merged["stage_loop"]["governance"]["checkpoint_mode"] == "resume"
    assert merged["stage_loop"]["governance"]["publication_mode"] == "strict"
    assert merged["benchmark_evidence_bundle"]["resolution_status"] == "live"
    assert merged["benchmark_evidence_bundle"]["benchmark_id"] == "checkpoint-bench"
    assert merged["benchmark_evidence_bundle"]["publication_reason"] == "carry_over"
    assert merged["stages"]["execution"]["status"] == "completed"
    assert merged["stages"]["execution"]["runtime_status"] == "completed"
    assert merged["stages"]["execution"]["artifact_status"] == "validated"
    assert (
        merged["stages"]["execution"]["artifacts"]["report_md"] == "live/report.md"
    )
    assert (
        merged["stages"]["execution"]["artifacts"]["metrics_json"]
        == "checkpoint/metrics.json"
    )
    assert (
        merged["stages"]["execution"]["artifacts"]["dataset_manifest_json"]
        == "publication/dataset_manifest.json"
    )
    assert [row["candidate_id"] for row in merged["citation_candidates"]] == [
        "live-citation",
        "shared-citation",
        "checkpoint-citation",
        "publication-citation",
    ]
    assert [row["candidate_id"] for row in merged["related_work_candidates"]] == [
        "live-related",
        "checkpoint-related",
        "publication-related",
    ]
    assert [row["candidate_id"] for row in merged["reference_candidates"]] == [
        "live-reference",
        "checkpoint-reference",
        "publication-reference",
    ]
    assert merged["key_findings"] == [
        "live finding",
        "checkpoint finding",
        "publication finding",
    ]


def test_run_paper_stage_multimodal_only_bypasses_legacy_and_saves_package_checkpoint(
    monkeypatch,
    capsys,
):
    workflow = _build_workflow_stub()
    checkpoint = _CheckpointStub()
    multimodal_calls = []

    def _fake_prepare_and_run_paper_stage_v2(**kwargs):
        multimodal_calls.append(kwargs)
        return {
            "enabled": True,
            "success": False,
            "project_dir": "results/paper_multimodal_v2/exp-paper-cutover",
            "paper_path": "results/paper_multimodal_v2/exp-paper-cutover/paper_codex_v2.md",
            "pdf_path": "",
            "status_path": "results/paper_multimodal_v2/exp-paper-cutover/paper_stage_v2/paper_stage_v2_status.json",
            "manifest_path": "results/paper_multimodal_v2/exp-paper-cutover/paper_stage_v2_manifest.json",
            "paper_source_mode": "v2_planner_writer_draft",
            "final_closure_json": "results/paper_multimodal_v2/exp-paper-cutover/final_closure.json",
            "experiment_materials_handoff_json": "results/paper_multimodal_v2/exp-paper-cutover/experiment_materials_handoff.json",
            "writeup_inputs_manifest_json": "results/paper_multimodal_v2/exp-paper-cutover/writeup_inputs/manifest.json",
            "paper_stage_impl": "multimodal_v2",
            "paper_stage_v2_status_path": "results/paper_multimodal_v2/exp-paper-cutover/paper_stage_v2/paper_stage_v2_status.json",
            "paper_stage_v2_audit_path": "results/paper_multimodal_v2/exp-paper-cutover/paper_stage_v2/audit/paper_stage_v2_audit.json",
            "paper_stage_v2_io_contract_path": "results/paper_multimodal_v2/exp-paper-cutover/paper_stage_v2/inputs/stage_io_contract.json",
            "paper_stage_v2_subflow_status_path": "results/paper_multimodal_v2/exp-paper-cutover/paper_stage_v2/paper_stage_v2_subflows.json",
            "paper_stage_v2_paper_package_manifest_path": "results/paper_multimodal_v2/exp-paper-cutover/paper_package_manifest.json",
            "paper_stage_v2_paper_package_registry_path": "results/paper_multimodal_v2/exp-paper-cutover/paper_package_registry.json",
            "paper_stage_v2_paper_package_claim_graph_path": "results/paper_multimodal_v2/exp-paper-cutover/paper_package_claim_graph.json",
            **_a_block_stage_io_stub("results/paper_multimodal_v2/exp-paper-cutover"),
            "paper_stage_v2_artifact_plan_path": "results/paper_multimodal_v2/exp-paper-cutover/artifact_plan.json",
            "paper_stage_v2_artifact_preparation_bundle_path": "results/paper_multimodal_v2/exp-paper-cutover/paper_stage_v2/bundles/artifact_preparation_bundle.json",
            "paper_stage_v2_paper_package_artifact_plan_path": "results/paper_multimodal_v2/exp-paper-cutover/paper_package_artifact_plan.json",
            "paper_stage_v2_paper_figure_data_path": "results/paper_multimodal_v2/exp-paper-cutover/paper_figure_data.json",
            "paper_stage_v2_figure_manifest_path": "results/paper_multimodal_v2/exp-paper-cutover/figure_manifest.json",
            "paper_stage_v2_figure_review_path": "results/paper_multimodal_v2/exp-paper-cutover/figure_review.json",
            "paper_stage_v2_figure_cards_manifest_path": "results/paper_multimodal_v2/exp-paper-cutover/figure_cards/manifest.json",
            "paper_stage_v2_paper_plan_path": "results/paper_multimodal_v2/exp-paper-cutover/paper_stage_v2/planner/paper_plan.json",
            "paper_stage_v2_codex_draft_path": "results/paper_multimodal_v2/exp-paper-cutover/paper_codex_v2.md",
            "paper_stage_v2_draft_grounding_path": "results/paper_multimodal_v2/exp-paper-cutover/paper_codex_v2_grounding.json",
            "paper_stage_v2_promote_record_path": "",
            "paper_stage_v2_compile_record_path": "",
            "paper_stage_v2_pdf_review_verdict": "",
            "paper_stage_v2_pdf_review_verdict_path": "",
            "paper_stage_v2_pdf_review_issue_packet_path": "",
            "paper_stage_v2_pdf_review_issue_count": 0,
            "paper_stage_v2_pdf_review_blocking_issue_count": 0,
            "paper_stage_v2_content_review_verdict_path": "results/paper_multimodal_v2/exp-paper-cutover/paper_stage_v2/reviews/content_review_verdict.json",
            "paper_stage_v2_content_review_issue_packet_path": "results/paper_multimodal_v2/exp-paper-cutover/paper_stage_v2/reviews/content_review_issue_packet.json",
            "paper_stage_v2_content_review_patch_contract_path": "",
            "reason": "paper_stage_v2_scaffold_only",
        }

    monkeypatch.setattr(PaperConfig, "PIPELINE_MODE", "multimodal_only")
    monkeypatch.setattr(PaperConfig, "STAGE_IMPL", "multimodal_v2")
    monkeypatch.setattr(PaperConfig, "MULTIMODAL_ENABLED", True)
    monkeypatch.setattr(
        "workflows.discovery_loop.prepare_and_run_paper_stage_v2",
        _fake_prepare_and_run_paper_stage_v2,
    )

    workflow._run_paper_stage(
        checkpoint=checkpoint,
        original_goal="goal",
        goal="goal",
        final_hypothesis="hypothesis",
        resume_exp_id="exp-paper-cutover",
        final_objective_summary={
            "final_objective_status": "satisfied",
            "recommended_next_action": "proceed_to_paper_generation",
        },
        experiment_results={"key_findings": ["structured outputs only"]},
        debates_context="should not be used",
        math_verification_report="should not be used",
        experiment_validation_context="should not be used",
    )

    captured = capsys.readouterr()
    assert "正在撰写" not in captured.out
    assert "[PAPER] Entering paper packaging stage [pipeline_mode=multimodal_only, stage_impl=multimodal_v2]..." in captured.out
    assert len(multimodal_calls) == 1
    assert multimodal_calls[0]["paper_markdown_path"] == ""
    assert multimodal_calls[0]["domain_metadata"]["domain_key"] == "protein_structure"
    assert (
        multimodal_calls[0]["domain_metadata"]["domain_context"]["name"]
        == "Protein Structure Prediction"
    )
    assert checkpoint.calls[0]["stage"] == "paper"
    assert checkpoint.calls[0]["payload"]["paper_pipeline_mode"] == "multimodal_only"
    assert checkpoint.calls[0]["payload"]["paper_path"].endswith("paper_codex_v2.md")
    assert checkpoint.calls[0]["payload"]["multimodal_manifest_path"].endswith(
        "paper_stage_v2_manifest.json"
    )
    assert checkpoint.calls[0]["payload"]["paper_source_mode"] == "v2_planner_writer_draft"
    assert checkpoint.calls[0]["payload"]["paper_stage_impl"] == "multimodal_v2"
    assert checkpoint.calls[0]["payload"]["paper_stage_success"] is False
    assert checkpoint.calls[0]["payload"]["paper_stage_reason"] == "paper_stage_v2_scaffold_only"
    assert checkpoint.calls[0]["payload"]["paper_stage_published"] is False
    assert checkpoint.calls[0]["payload"][
        "paper_stage_v2_paper_package_manifest_path"
    ].endswith("paper_package_manifest.json")
    assert checkpoint.calls[0]["payload"][
        "paper_stage_v2_paper_package_registry_path"
    ].endswith("paper_package_registry.json")
    assert checkpoint.calls[0]["payload"][
        "paper_stage_v2_paper_package_claim_graph_path"
    ].endswith("paper_package_claim_graph.json")
    assert checkpoint.calls[0]["payload"]["paper_stage_v2_artifact_plan_path"].endswith(
        "artifact_plan.json"
    )
    assert checkpoint.calls[0]["payload"][
        "paper_stage_v2_artifact_preparation_bundle_path"
    ].endswith("paper_stage_v2/bundles/artifact_preparation_bundle.json")
    assert checkpoint.calls[0]["payload"][
        "paper_stage_v2_paper_package_artifact_plan_path"
    ].endswith("paper_package_artifact_plan.json")
    checkpoint_a_block_policy = checkpoint.calls[0]["payload"][
        "paper_stage_v2_a_block_compatibility_policy"
    ]
    assert checkpoint.calls[0]["payload"]["paper_stage_v2_a_block_canonical_paths"][
        "artifact_plan_path"
    ].endswith("artifact_plan.json")
    assert checkpoint_a_block_policy["compatibility_fields"][
        "paper_stage_v2_paper_package_artifact_plan_path"
    ]["field_role"] == "compatibility_pointer"
    assert (
        checkpoint_a_block_policy["compatibility_fields"][
            "paper_stage_v2_paper_package_artifact_plan_path"
        ]["canonical_owner_subflow_id"]
        == "artifact_preparation"
    )
    checkpoint_a_block_audit = checkpoint.calls[0]["payload"][
        "paper_stage_v2_a_block_dependency_audit"
    ]
    assert checkpoint_a_block_audit["status"] == "compatibility_dependencies_remaining"
    assert (
        "paper_stage_v2_artifact_plan_path"
        in checkpoint_a_block_audit["canonical_replacement_fields"]["artifact_plan"]
    )
    assert (
        "writeup_inputs_bundle.json.freeze_metadata"
        in checkpoint_a_block_audit["canonical_replacement_fields"][
            "writeup_input_freeze_metadata"
        ]
    )
    assert checkpoint.calls[0]["payload"][
        "paper_stage_v2_paper_figure_data_path"
    ].endswith("paper_figure_data.json")
    assert checkpoint.calls[0]["payload"][
        "paper_stage_v2_figure_manifest_path"
    ].endswith("figure_manifest.json")
    assert checkpoint.calls[0]["payload"][
        "paper_stage_v2_figure_review_path"
    ].endswith("figure_review.json")
    assert checkpoint.calls[0]["payload"][
        "paper_stage_v2_figure_cards_manifest_path"
    ].endswith("figure_cards/manifest.json")
    assert checkpoint.calls[0]["payload"][
        "paper_stage_v2_paper_plan_path"
    ].endswith("paper_stage_v2/planner/paper_plan.json")
    assert checkpoint.calls[0]["payload"][
        "paper_stage_v2_codex_draft_path"
    ].endswith("paper_codex_v2.md")
    assert checkpoint.calls[0]["payload"][
        "paper_stage_v2_draft_grounding_path"
    ].endswith("paper_codex_v2_grounding.json")
    assert checkpoint.calls[0]["payload"]["paper_stage_v2_promote_record_path"] == ""
    assert checkpoint.calls[0]["payload"]["paper_stage_v2_compile_record_path"] == ""
    assert checkpoint.calls[0]["payload"]["paper_stage_v2_render_manifest_path"] == ""
    assert checkpoint.calls[0]["payload"]["paper_stage_v2_page_index_path"] == ""
    assert checkpoint.calls[0]["payload"]["paper_stage_v2_render_page_images_dir"] == ""
    assert checkpoint.calls[0]["payload"]["paper_stage_v2_pdf_review_verdict"] == ""
    assert checkpoint.calls[0]["payload"]["paper_stage_v2_pdf_review_verdict_path"] == ""
    assert checkpoint.calls[0]["payload"]["paper_stage_v2_pdf_review_issue_packet_path"] == ""
    assert checkpoint.calls[0]["payload"]["paper_stage_v2_pdf_review_issue_count"] == 0
    assert (
        checkpoint.calls[0]["payload"]["paper_stage_v2_pdf_review_blocking_issue_count"]
        == 0
    )
    assert checkpoint.calls[0]["payload"][
        "paper_stage_v2_content_review_verdict_path"
    ].endswith("content_review_verdict.json")
    assert checkpoint.calls[0]["payload"][
        "paper_stage_v2_content_review_issue_packet_path"
    ].endswith("content_review_issue_packet.json")
    assert (
        checkpoint.calls[0]["payload"]["paper_stage_v2_content_review_patch_contract_path"]
        == ""
    )
    assert checkpoint.calls[0]["payload"]["pdf_path"] == ""
    assert checkpoint.calls[0]["payload"]["multimodal_pdf_path"] == ""
    assert "paper_route_mode" not in checkpoint.calls[0]["payload"]
    assert "multimodal_route_status_path" not in checkpoint.calls[0]["payload"]
    assert workflow.memory.calls[0]["status_code"] == "PAPER_SCAFFOLD_ONLY"
    assert "no publishable paper artifact exists yet" in workflow.memory.calls[0]["result"]


def test_run_forwards_live_discovery_findings_to_multimodal_stage(monkeypatch):
    import core.checkpoint as checkpoint_module
    import workflows.discovery_loop as discovery_loop_module

    checkpoint_store = {
        "exp-paper-forward-findings": {
            "experiment_id": "exp-paper-forward-findings",
            "data": {
                "user_goal": "goal",
                "goal": "goal",
                "hypothesis": "checkpoint hypothesis",
                "domain": "protein_structure",
                "math_verification_report": "",
                "final_closure": {
                    "schema_version": "paper_ready_final_closure_v1",
                },
                "experiment_materials_handoff": {
                    "schema_version": "experiment_materials_handoff_v1",
                },
                "stages": {
                    "literature": {},
                    "execution": {
                        "artifacts": {},
                    },
                },
            },
        }
    }

    class _CheckpointForRun:
        saved_checkpoints = []
        saved_snapshots = []

        def __init__(self, checkpoint_dir: str = "experiment_checkpoints"):
            self.checkpoint_dir = checkpoint_dir

        @staticmethod
        def extract_user_goal(data):
            return str((data or {}).get("user_goal", "") or "")

        @staticmethod
        def extract_goal(data):
            return str((data or {}).get("goal", "") or "")

        def load_checkpoint(self, experiment_id):
            return checkpoint_store.get(experiment_id)

        def save_checkpoint(
            self,
            experiment_id,
            stage,
            payload,
            *,
            migration_shadow=None,
        ):
            self.__class__.saved_checkpoints.append(
                {
                    "experiment_id": experiment_id,
                    "stage": stage,
                    "payload": payload,
                    "migration_shadow": migration_shadow,
                }
            )

        def save_stage_snapshot(
            self,
            experiment_id,
            stage,
            payload,
            snapshot_label="",
        ):
            self.__class__.saved_snapshots.append(
                {
                    "experiment_id": experiment_id,
                    "stage": stage,
                    "payload": payload,
                    "snapshot_label": snapshot_label,
                }
            )

    class _DomainAdapterStub:
        def get_domain_context(self, domain):
            return {
                "name": "Protein Structure",
                "focus": "unit test",
                "key_gaps": [],
            }

    class _ExperimentAgentRunStub(_ExperimentAgentStub):
        def __init__(self) -> None:
            super().__init__()
            self.backend_resolution = {"effective_backend": "codex"}

        def resolve_follow_up_resume_policy(
            self,
            checkpoint_data=None,
            explicit_start_stage=None,
        ):
            return {
                "effective_start_stage": "paper",
                "resume_checkpoint_data": checkpoint_data or {},
                "follow_up_experiment_plan": {},
                "preferred_mode": "new",
            }

        def resolve_sandbox_launch_plan(self, **kwargs):
            return {
                "sandbox_mode": "new",
                "sandbox_strategy": {},
                "active_session": {},
                "strategy_status": "no_active_session",
                "host_status_index_path": "host_status_index.json",
            }

        def run_discovery_experiment(self, **kwargs):
            return {
                "stages": {
                    "execution": {
                        "status": "completed",
                        "runtime_status": "completed",
                        "artifact_status": "schema_valid",
                        "metric_status": "validated",
                    }
                }
            }

        def build_discovery_result_view(self, experiment_results):
            return {
                "key_findings": ["discovery view finding"],
                "execution_stage": {"status": "completed"},
                "artifact_info": {},
                "artifact_metrics": {},
                "artifact_validation": {"ok": True},
                "performance_report": "",
                "host_status": {},
            }

        def build_discovery_publication_view(
            self,
            experiment_results,
            final_objective_summary,
        ):
            return {
                "allow_paper": True,
                "final_objective_status": "satisfied",
                "gate_decision": "allow_paper",
                "paper_gate_mode": "strict",
                "final_closure": checkpoint_store[
                    "exp-paper-forward-findings"
                ]["data"]["final_closure"],
                "experiment_materials_handoff": checkpoint_store[
                    "exp-paper-forward-findings"
                ]["data"]["experiment_materials_handoff"],
            }

        def build_follow_up_experiment_plan(self, **kwargs):
            return {}

    class _TrivialStub:
        pass

    prepare_calls = []

    def _fake_prepare_and_run_paper_stage_v2(**kwargs):
        prepare_calls.append(kwargs)
        return {
            "enabled": True,
            "success": False,
            "project_dir": "results/paper_multimodal_v2/exp-paper-forward-findings",
            "paper_path": "results/paper_multimodal_v2/exp-paper-forward-findings/paper_codex_v2.md",
            "pdf_path": "",
            "status_path": "results/paper_multimodal_v2/exp-paper-forward-findings/paper_stage_v2/paper_stage_v2_status.json",
            "manifest_path": "results/paper_multimodal_v2/exp-paper-forward-findings/paper_stage_v2_manifest.json",
            "paper_source_mode": "v2_planner_writer_draft",
            "final_closure_json": "results/paper_multimodal_v2/exp-paper-forward-findings/final_closure.json",
            "experiment_materials_handoff_json": "results/paper_multimodal_v2/exp-paper-forward-findings/experiment_materials_handoff.json",
            "writeup_inputs_manifest_json": "results/paper_multimodal_v2/exp-paper-forward-findings/writeup_inputs/manifest.json",
            "paper_stage_impl": "multimodal_v2",
            "paper_stage_v2_status_path": "results/paper_multimodal_v2/exp-paper-forward-findings/paper_stage_v2/paper_stage_v2_status.json",
            "paper_stage_v2_audit_path": "results/paper_multimodal_v2/exp-paper-forward-findings/paper_stage_v2/audit/paper_stage_v2_audit.json",
            "paper_stage_v2_io_contract_path": "results/paper_multimodal_v2/exp-paper-forward-findings/paper_stage_v2/inputs/stage_io_contract.json",
            "paper_stage_v2_subflow_status_path": "results/paper_multimodal_v2/exp-paper-forward-findings/paper_stage_v2/paper_stage_v2_subflows.json",
            "paper_stage_v2_paper_package_manifest_path": "results/paper_multimodal_v2/exp-paper-forward-findings/paper_package_manifest.json",
            "paper_stage_v2_paper_package_registry_path": "results/paper_multimodal_v2/exp-paper-forward-findings/paper_package_registry.json",
            "paper_stage_v2_paper_package_claim_graph_path": "results/paper_multimodal_v2/exp-paper-forward-findings/paper_package_claim_graph.json",
            "paper_stage_v2_artifact_plan_path": "results/paper_multimodal_v2/exp-paper-forward-findings/artifact_plan.json",
            "paper_stage_v2_artifact_preparation_bundle_path": "results/paper_multimodal_v2/exp-paper-forward-findings/paper_stage_v2/bundles/artifact_preparation_bundle.json",
            "paper_stage_v2_paper_package_artifact_plan_path": "results/paper_multimodal_v2/exp-paper-forward-findings/paper_package_artifact_plan.json",
            "paper_stage_v2_paper_figure_data_path": "results/paper_multimodal_v2/exp-paper-forward-findings/paper_figure_data.json",
            "paper_stage_v2_figure_manifest_path": "results/paper_multimodal_v2/exp-paper-forward-findings/figure_manifest.json",
            "paper_stage_v2_figure_review_path": "results/paper_multimodal_v2/exp-paper-forward-findings/figure_review.json",
            "paper_stage_v2_figure_cards_manifest_path": "results/paper_multimodal_v2/exp-paper-forward-findings/figure_cards/manifest.json",
            "paper_stage_v2_paper_plan_path": "results/paper_multimodal_v2/exp-paper-forward-findings/paper_stage_v2/planner/paper_plan.json",
            "paper_stage_v2_codex_draft_path": "results/paper_multimodal_v2/exp-paper-forward-findings/paper_codex_v2.md",
            "paper_stage_v2_draft_grounding_path": "results/paper_multimodal_v2/exp-paper-forward-findings/paper_codex_v2_grounding.json",
            "paper_stage_v2_promote_record_path": "",
            "paper_stage_v2_compile_record_path": "",
            "paper_stage_v2_pdf_review_verdict": "",
            "paper_stage_v2_pdf_review_verdict_path": "",
            "paper_stage_v2_pdf_review_issue_packet_path": "",
            "paper_stage_v2_pdf_review_issue_count": 0,
            "paper_stage_v2_pdf_review_blocking_issue_count": 0,
            "paper_stage_v2_content_review_verdict_path": "",
            "paper_stage_v2_content_review_issue_packet_path": "",
            "paper_stage_v2_content_review_patch_contract_path": "",
            "reason": "paper_stage_v2_scaffold_only",
            "published": False,
        }

    monkeypatch.setattr(checkpoint_module, "ExperimentCheckpoint", _CheckpointForRun)
    monkeypatch.setattr(discovery_loop_module, "FindingsMemory", _MemoryStub)
    monkeypatch.setattr(discovery_loop_module, "GeneratorAgent", _TrivialStub)
    monkeypatch.setattr(discovery_loop_module, "CriticAgent", _TrivialStub)
    monkeypatch.setattr(discovery_loop_module, "TournamentJudgeAgent", _TrivialStub)
    monkeypatch.setattr(discovery_loop_module, "MathVerifierAgent", _TrivialStub)
    monkeypatch.setattr(discovery_loop_module, "LibrarianAgent", _TrivialStub)
    monkeypatch.setattr(discovery_loop_module, "DomainAdapter", _DomainAdapterStub)
    monkeypatch.setattr(
        discovery_loop_module,
        "HypothesisQualityValidator",
        _TrivialStub,
    )
    monkeypatch.setattr(
        discovery_loop_module,
        "ExperimentCoordinator",
        _ExperimentAgentRunStub,
    )
    monkeypatch.setattr(discovery_loop_module, "PaperGateJudge", _TrivialStub)
    monkeypatch.setattr(discovery_loop_module, "CrossDebateAgent", _TrivialStub)
    monkeypatch.setattr(
        discovery_loop_module,
        "HypothesisGraftingAgent",
        _TrivialStub,
    )
    monkeypatch.setattr(
        discovery_loop_module,
        "prepare_and_run_paper_stage_v2",
        _fake_prepare_and_run_paper_stage_v2,
    )
    monkeypatch.setattr(PaperConfig, "PIPELINE_MODE", "multimodal_only")
    monkeypatch.setattr(PaperConfig, "STAGE_IMPL", "multimodal_v2")
    monkeypatch.setattr(PaperConfig, "MULTIMODAL_ENABLED", True)

    workflow = DiscoveryWorkflow()
    workflow._summarize_final_objective_status = lambda results: {
        "final_objective_status": "satisfied",
        "gate_decision": "allow_paper",
        "recommended_next_action": "proceed_to_paper_generation",
    }
    workflow._build_terminal_key_findings = lambda discovery_view: [
        "terminal finding"
    ]
    workflow._build_paper_gate_mode_line = lambda summary: "paper_gate_mode: strict"

    workflow.run(
        "goal",
        resume_exp_id="exp-paper-forward-findings",
        start_stage="paper",
    )

    assert len(prepare_calls) == 1
    assert prepare_calls[0]["experiment_results"]["key_findings"] == [
        "discovery view finding",
        "terminal finding",
    ]


def test_run_paper_stage_multimodal_only_fails_fast_when_multimodal_is_disabled(
    monkeypatch,
):
    workflow = _build_workflow_stub()
    checkpoint = _CheckpointStub()

    monkeypatch.setattr(PaperConfig, "PIPELINE_MODE", "multimodal_only")
    monkeypatch.setattr(PaperConfig, "MULTIMODAL_ENABLED", False)
    monkeypatch.setattr(
        "workflows.discovery_loop.prepare_and_run_paper_stage_v2",
        lambda **kwargs: (_ for _ in ()).throw(
            AssertionError("paper stage v2 helper should not be called when disabled")
        ),
    )

    with pytest.raises(
        RuntimeError,
        match="paper.multimodal_enabled is false while paper.pipeline_mode=multimodal_only",
    ):
        workflow._run_paper_stage(
            checkpoint=checkpoint,
            original_goal="goal",
            goal="goal",
            final_hypothesis="hypothesis",
            resume_exp_id="exp-paper-cutover",
            final_objective_summary={},
            experiment_results={},
            debates_context="",
            math_verification_report="",
            experiment_validation_context="",
        )

    assert checkpoint.calls == []


def test_checkpoint_field_helpers_keep_pdf_sidecar_scope_narrow():
    workflow = _build_workflow_stub()

    multimodal_result = {
        "project_dir": "results/paper_multimodal/final_paper_package",
        "pdf_path": "results/paper_multimodal/final_paper_package/final.pdf",
        "status_path": "results/paper_multimodal/final_paper_package/multimodal_pdf_status.json",
        "manifest_path": "results/paper_multimodal/final_paper_package/multimodal_project_manifest.json",
        "final_closure_json": "results/paper_multimodal/final_paper_package/final_closure.json",
        "experiment_materials_handoff_json": "results/paper_multimodal/final_paper_package/experiment_materials_handoff.json",
        "writeup_inputs_manifest_json": "results/paper_multimodal/final_paper_package/writeup_inputs/manifest.json",
        "paper_source_mode": "seed_from_context",
        "paper_stage_impl": "multimodal_v2",
        "paper_stage_v2_status_path": "results/paper_multimodal_v2/exp-paper-cutover/paper_stage_v2/paper_stage_v2_status.json",
        "paper_stage_v2_audit_path": "results/paper_multimodal_v2/exp-paper-cutover/paper_stage_v2/audit/paper_stage_v2_audit.json",
        "paper_stage_v2_io_contract_path": "results/paper_multimodal_v2/exp-paper-cutover/paper_stage_v2/inputs/stage_io_contract.json",
        "paper_stage_v2_subflow_status_path": "results/paper_multimodal_v2/exp-paper-cutover/paper_stage_v2/paper_stage_v2_subflows.json",
        "paper_stage_v2_paper_package_manifest_path": "results/paper_multimodal_v2/exp-paper-cutover/paper_package_manifest.json",
        "paper_stage_v2_paper_package_registry_path": "results/paper_multimodal_v2/exp-paper-cutover/paper_package_registry.json",
        "paper_stage_v2_paper_package_claim_graph_path": "results/paper_multimodal_v2/exp-paper-cutover/paper_package_claim_graph.json",
        **_a_block_stage_io_stub("results/paper_multimodal_v2/exp-paper-cutover"),
        "paper_stage_v2_artifact_plan_path": "results/paper_multimodal_v2/exp-paper-cutover/artifact_plan.json",
        "paper_stage_v2_artifact_preparation_bundle_path": "results/paper_multimodal_v2/exp-paper-cutover/paper_stage_v2/bundles/artifact_preparation_bundle.json",
        "paper_stage_v2_paper_package_artifact_plan_path": "results/paper_multimodal_v2/exp-paper-cutover/paper_package_artifact_plan.json",
        "paper_stage_v2_paper_figure_data_path": "results/paper_multimodal_v2/exp-paper-cutover/paper_figure_data.json",
        "paper_stage_v2_figure_manifest_path": "results/paper_multimodal_v2/exp-paper-cutover/figure_manifest.json",
        "paper_stage_v2_figure_review_path": "results/paper_multimodal_v2/exp-paper-cutover/figure_review.json",
        "paper_stage_v2_figure_cards_manifest_path": "results/paper_multimodal_v2/exp-paper-cutover/figure_cards/manifest.json",
        "paper_stage_v2_paper_plan_path": "results/paper_multimodal_v2/exp-paper-cutover/paper_stage_v2/planner/paper_plan.json",
        "paper_stage_v2_codex_draft_path": "results/paper_multimodal_v2/exp-paper-cutover/paper_codex_v2.md",
        "paper_stage_v2_draft_grounding_path": "results/paper_multimodal_v2/exp-paper-cutover/paper_codex_v2_grounding.json",
        "paper_stage_v2_compile_record_path": "",
        "paper_stage_v2_pdf_review_verdict": "",
        "paper_stage_v2_pdf_review_verdict_path": "",
        "paper_stage_v2_pdf_review_issue_packet_path": "",
        "paper_stage_v2_pdf_review_issue_count": 0,
        "paper_stage_v2_pdf_review_blocking_issue_count": 0,
        "paper_stage_v2_content_review_verdict_path": "results/paper_multimodal_v2/exp-paper-cutover/paper_stage_v2/reviews/content_review_verdict.json",
        "paper_stage_v2_content_review_issue_packet_path": "results/paper_multimodal_v2/exp-paper-cutover/paper_stage_v2/reviews/content_review_issue_packet.json",
        "paper_stage_v2_content_review_patch_contract_path": "",
        "success": False,
        "reason": "paper_stage_v2_scaffold_only",
        "published": False,
    }

    legacy_fields = workflow._multimodal_pdf_checkpoint_fields(
        multimodal_result
    )
    multimodal_fields = workflow._multimodal_package_checkpoint_fields(
        multimodal_result
    )

    assert legacy_fields == {
        "multimodal_project_dir": "results/paper_multimodal/final_paper_package",
        "pdf_path": "results/paper_multimodal/final_paper_package/final.pdf",
        "multimodal_pdf_path": "results/paper_multimodal/final_paper_package/final.pdf",
        "multimodal_status_path": "results/paper_multimodal/final_paper_package/multimodal_pdf_status.json",
    }
    assert "multimodal_manifest_path" not in legacy_fields
    assert "paper_source_mode" not in legacy_fields
    assert multimodal_fields["multimodal_manifest_path"].endswith(
        "multimodal_project_manifest.json"
    )
    assert multimodal_fields["paper_source_mode"] == "seed_from_context"
    assert multimodal_fields["paper_stage_impl"] == "multimodal_v2"
    assert multimodal_fields["paper_stage_success"] is False
    assert multimodal_fields["paper_stage_reason"] == "paper_stage_v2_scaffold_only"
    assert multimodal_fields["paper_stage_published"] is False
    assert multimodal_fields["paper_stage_v2_paper_package_manifest_path"].endswith(
        "paper_package_manifest.json"
    )
    assert multimodal_fields["paper_stage_v2_paper_package_registry_path"].endswith(
        "paper_package_registry.json"
    )
    assert multimodal_fields["paper_stage_v2_paper_package_claim_graph_path"].endswith(
        "paper_package_claim_graph.json"
    )
    assert multimodal_fields["paper_stage_v2_artifact_plan_path"].endswith(
        "artifact_plan.json"
    )
    assert multimodal_fields["paper_stage_v2_artifact_preparation_bundle_path"].endswith(
        "paper_stage_v2/bundles/artifact_preparation_bundle.json"
    )
    assert multimodal_fields["paper_stage_v2_paper_package_artifact_plan_path"].endswith(
        "paper_package_artifact_plan.json"
    )
    helper_a_block_policy = multimodal_fields[
        "paper_stage_v2_a_block_compatibility_policy"
    ]
    assert multimodal_fields["paper_stage_v2_a_block_canonical_paths"][
        "artifact_plan_path"
    ].endswith("artifact_plan.json")
    assert helper_a_block_policy["compatibility_fields"][
        "paper_stage_v2_paper_package_artifact_plan_path"
    ]["field_role"] == "compatibility_pointer"
    helper_a_block_audit = multimodal_fields["paper_stage_v2_a_block_dependency_audit"]
    assert helper_a_block_audit["status"] == "compatibility_dependencies_remaining"
    helper_blocker_dependencies = {
        item["legacy_dependency"]
        for item in helper_a_block_audit["compatibility_removal_blockers"]
    }
    assert "paper_stage_v2_paper_package_artifact_plan_path" in (
        helper_blocker_dependencies
    )
    assert multimodal_fields["paper_stage_v2_paper_figure_data_path"].endswith(
        "paper_figure_data.json"
    )
    assert multimodal_fields["paper_stage_v2_figure_manifest_path"].endswith(
        "figure_manifest.json"
    )
    assert multimodal_fields["paper_stage_v2_figure_review_path"].endswith(
        "figure_review.json"
    )

    canonical_first_result = dict(multimodal_result)
    canonical_first_result.pop("paper_stage_v2_artifact_plan_path")
    canonical_first_result.pop("paper_stage_v2_artifact_preparation_bundle_path")
    canonical_first_result.pop("paper_stage_v2_paper_package_artifact_plan_path")
    canonical_first_fields = workflow._multimodal_package_checkpoint_fields(
        canonical_first_result
    )
    assert canonical_first_fields["paper_stage_v2_artifact_plan_path"].endswith(
        "artifact_plan.json"
    )
    assert canonical_first_fields[
        "paper_stage_v2_artifact_preparation_bundle_path"
    ].endswith("paper_stage_v2/bundles/artifact_preparation_bundle.json")
    assert canonical_first_fields[
        "paper_stage_v2_paper_package_artifact_plan_path"
    ].endswith("paper_package_artifact_plan.json")
    assert canonical_first_fields["paper_stage_v2_a_block_canonical_paths"][
        "artifact_plan_path"
    ].endswith("artifact_plan.json")
    assert multimodal_fields["paper_stage_v2_figure_cards_manifest_path"].endswith(
        "figure_cards/manifest.json"
    )
    assert multimodal_fields["paper_stage_v2_paper_plan_path"].endswith(
        "paper_stage_v2/planner/paper_plan.json"
    )
    assert multimodal_fields["paper_stage_v2_codex_draft_path"].endswith(
        "paper_codex_v2.md"
    )
    assert multimodal_fields["paper_stage_v2_draft_grounding_path"].endswith(
        "paper_codex_v2_grounding.json"
    )
    assert multimodal_fields["paper_stage_v2_content_review_verdict_path"].endswith(
        "content_review_verdict.json"
    )
    assert multimodal_fields["paper_stage_v2_content_review_issue_packet_path"].endswith(
        "content_review_issue_packet.json"
    )
    assert multimodal_fields["paper_stage_v2_content_review_patch_contract_path"] == ""
    assert multimodal_fields["paper_stage_v2_compile_record_path"] == ""
    assert multimodal_fields["paper_stage_v2_pdf_review_verdict"] == ""
    assert multimodal_fields["paper_stage_v2_pdf_review_verdict_path"] == ""
    assert multimodal_fields["paper_stage_v2_pdf_review_issue_packet_path"] == ""
    assert multimodal_fields["paper_stage_v2_pdf_review_issue_count"] == 0
    assert multimodal_fields["paper_stage_v2_pdf_review_blocking_issue_count"] == 0
    assert multimodal_fields["pdf_path"].endswith("final.pdf")
    assert "multimodal_route_status_path" not in multimodal_fields


def test_run_paper_stage_hard_cuts_to_v2_stage_impl(
    monkeypatch,
    capsys,
):
    workflow = _build_workflow_stub()
    checkpoint = _CheckpointStub()
    codex_route_calls = []

    def _fake_prepare_and_run_paper_stage_v2(**kwargs):
        codex_route_calls.append(kwargs)
        return {
            "enabled": True,
            "success": True,
            "project_dir": "results/paper_multimodal_v2/exp-paper-codex-route",
            "paper_path": "results/paper_multimodal_v2/exp-paper-codex-route/paper.md",
            "pdf_path": "results/paper_multimodal_v2/exp-paper-codex-route/paper.pdf",
            "status_path": "results/paper_multimodal_v2/exp-paper-codex-route/paper_stage_v2/paper_stage_v2_status.json",
            "manifest_path": "results/paper_multimodal_v2/exp-paper-codex-route/paper_stage_v2_manifest.json",
            "paper_source_mode": "v2_compiled",
            "paper_stage_impl": "multimodal_v2",
            "paper_stage_v2_status_path": "results/paper_multimodal_v2/exp-paper-codex-route/paper_stage_v2/paper_stage_v2_status.json",
            "paper_stage_v2_audit_path": "results/paper_multimodal_v2/exp-paper-codex-route/paper_stage_v2/audit/paper_stage_v2_audit.json",
            "paper_stage_v2_io_contract_path": "results/paper_multimodal_v2/exp-paper-codex-route/paper_stage_v2/inputs/stage_io_contract.json",
            "paper_stage_v2_subflow_status_path": "results/paper_multimodal_v2/exp-paper-codex-route/paper_stage_v2/paper_stage_v2_subflows.json",
            "paper_stage_v2_paper_package_manifest_path": "results/paper_multimodal_v2/exp-paper-codex-route/paper_package_manifest.json",
            "paper_stage_v2_paper_package_registry_path": "results/paper_multimodal_v2/exp-paper-codex-route/paper_package_registry.json",
            "paper_stage_v2_paper_package_claim_graph_path": "results/paper_multimodal_v2/exp-paper-codex-route/paper_package_claim_graph.json",
            **_a_block_stage_io_stub("results/paper_multimodal_v2/exp-paper-codex-route"),
            "paper_stage_v2_artifact_plan_path": "results/paper_multimodal_v2/exp-paper-codex-route/artifact_plan.json",
            "paper_stage_v2_artifact_preparation_bundle_path": "results/paper_multimodal_v2/exp-paper-codex-route/paper_stage_v2/bundles/artifact_preparation_bundle.json",
            "paper_stage_v2_paper_package_artifact_plan_path": "results/paper_multimodal_v2/exp-paper-codex-route/paper_package_artifact_plan.json",
            "paper_stage_v2_paper_figure_data_path": "results/paper_multimodal_v2/exp-paper-codex-route/paper_figure_data.json",
            "paper_stage_v2_figure_manifest_path": "results/paper_multimodal_v2/exp-paper-codex-route/figure_manifest.json",
            "paper_stage_v2_figure_review_path": "results/paper_multimodal_v2/exp-paper-codex-route/figure_review.json",
            "paper_stage_v2_figure_cards_manifest_path": "results/paper_multimodal_v2/exp-paper-codex-route/figure_cards/manifest.json",
            "paper_stage_v2_promote_record_path": "results/paper_multimodal_v2/exp-paper-codex-route/paper_stage_v2/promote_record.json",
            "paper_stage_v2_compile_record_path": "results/paper_multimodal_v2/exp-paper-codex-route/paper_stage_v2/compile_record.json",
            "paper_stage_v2_pdf_review_verdict": "pass",
            "paper_stage_v2_pdf_review_verdict_path": "results/paper_multimodal_v2/exp-paper-codex-route/paper_stage_v2/reviews/pdf_review_verdict.json",
            "paper_stage_v2_pdf_review_issue_packet_path": "results/paper_multimodal_v2/exp-paper-codex-route/paper_stage_v2/reviews/pdf_review_issue_packet.json",
            "paper_stage_v2_pdf_review_issue_count": 0,
            "paper_stage_v2_pdf_review_blocking_issue_count": 0,
            "paper_stage_v2_publish_gate_path": "results/paper_multimodal_v2/exp-paper-codex-route/paper_stage_v2/publish_gate.json",
            "paper_stage_v2_gate_decision": "published",
            "paper_stage_v2_publish_blocked_reason": "",
            "paper_stage_v2_publish_blocking_issue_count": 0,
            "final_closure_json": "results/paper_multimodal_v2/exp-paper-codex-route/final_closure.json",
            "experiment_materials_handoff_json": "results/paper_multimodal_v2/exp-paper-codex-route/experiment_materials_handoff.json",
            "writeup_inputs_manifest_json": "results/paper_multimodal_v2/exp-paper-codex-route/writeup_inputs/manifest.json",
            "published": True,
            "reason": "published",
        }

    monkeypatch.setattr(PaperConfig, "PIPELINE_MODE", "multimodal_only")
    monkeypatch.setattr(PaperConfig, "STAGE_IMPL", "multimodal_v2")
    monkeypatch.setattr(PaperConfig, "MULTIMODAL_ENABLED", True)
    monkeypatch.setattr(PaperConfig, "MULTIMODAL_ROUTE_MODE", "codex_skills")
    monkeypatch.setattr(
        "workflows.discovery_loop.prepare_and_run_paper_stage_v2",
        _fake_prepare_and_run_paper_stage_v2,
    )

    workflow._run_paper_stage(
        checkpoint=checkpoint,
        original_goal="goal",
        goal="goal",
        final_hypothesis="hypothesis",
        resume_exp_id="exp-paper-codex-route",
        final_objective_summary={},
        experiment_results={},
        debates_context="",
        math_verification_report="",
        experiment_validation_context="",
    )

    captured = capsys.readouterr()
    assert "[PAPER] Entering paper packaging stage [pipeline_mode=multimodal_only, stage_impl=multimodal_v2]..." in captured.out
    assert len(codex_route_calls) == 1
    assert checkpoint.calls[0]["payload"]["paper_stage_impl"] == "multimodal_v2"
    assert checkpoint.calls[0]["payload"]["paper_stage_success"] is True
    assert checkpoint.calls[0]["payload"]["paper_stage_published"] is True
    assert checkpoint.calls[0]["payload"]["paper_stage_reason"] == "published"
    assert checkpoint.calls[0]["payload"]["paper_stage_v2_gate_decision"] == "published"
    assert checkpoint.calls[0]["payload"]["pdf_path"].endswith("paper.pdf")
    assert checkpoint.calls[0]["payload"]["multimodal_pdf_path"].endswith("paper.pdf")
    assert checkpoint.calls[0]["payload"]["paper_stage_v2_compile_record_path"].endswith(
        "paper_stage_v2/compile_record.json"
    )
    assert checkpoint.calls[0]["payload"]["paper_stage_v2_pdf_review_verdict"] == "pass"
    assert checkpoint.calls[0]["payload"]["paper_stage_v2_pdf_review_verdict_path"].endswith(
        "paper_stage_v2/reviews/pdf_review_verdict.json"
    )
    assert checkpoint.calls[0]["payload"][
        "paper_stage_v2_pdf_review_issue_packet_path"
    ].endswith("paper_stage_v2/reviews/pdf_review_issue_packet.json")
    assert checkpoint.calls[0]["payload"]["paper_stage_v2_pdf_review_issue_count"] == 0
    assert (
        checkpoint.calls[0]["payload"]["paper_stage_v2_pdf_review_blocking_issue_count"]
        == 0
    )
    assert "paper_route_mode" not in checkpoint.calls[0]["payload"]
    assert _normalize_path_string(
        checkpoint.calls[0]["payload"]["paper_stage_v2_status_path"]
    ).endswith("paper_stage_v2/paper_stage_v2_status.json")


def test_run_paper_stage_maps_upstream_rework_required_terminal_decision(
    monkeypatch,
):
    workflow = _build_workflow_stub()
    checkpoint = _CheckpointStub()

    def _fake_prepare_and_run_paper_stage_v2(**kwargs):
        return {
            "enabled": True,
            "success": False,
            "published": False,
            "project_dir": "results/paper_multimodal_v2/exp-paper-rework",
            "paper_path": "results/paper_multimodal_v2/exp-paper-rework/paper.md",
            "pdf_path": "results/paper_multimodal_v2/exp-paper-rework/paper.pdf",
            "paper_stage_impl": "multimodal_v2",
            "paper_stage_v2_gate_decision": "upstream_rework_required",
            "paper_stage_v2_publish_gate_path": "results/paper_multimodal_v2/exp-paper-rework/paper_stage_v2/publish_gate.json",
            "paper_stage_v2_status_path": "results/paper_multimodal_v2/exp-paper-rework/paper_stage_v2/paper_stage_v2_status.json",
            "paper_stage_v2_audit_path": "results/paper_multimodal_v2/exp-paper-rework/paper_stage_v2/audit/paper_stage_v2_audit.json",
            "reason": "upstream_rework_required",
        }

    monkeypatch.setattr(PaperConfig, "PIPELINE_MODE", "multimodal_only")
    monkeypatch.setattr(PaperConfig, "STAGE_IMPL", "multimodal_v2")
    monkeypatch.setattr(PaperConfig, "MULTIMODAL_ENABLED", True)
    monkeypatch.setattr(
        "workflows.discovery_loop.prepare_and_run_paper_stage_v2",
        _fake_prepare_and_run_paper_stage_v2,
    )

    workflow._run_paper_stage(
        checkpoint=checkpoint,
        original_goal="goal",
        goal="goal",
        final_hypothesis="hypothesis",
        resume_exp_id="exp-paper-rework",
        final_objective_summary={},
        experiment_results={},
        debates_context="",
        math_verification_report="",
        experiment_validation_context="",
    )

    assert workflow.memory.calls[0]["status_code"] == "PAPER_UPSTREAM_REWORK_REQUIRED"
    assert workflow.memory.calls[0]["code"] == "Paper Upstream Rework Required"
    assert "requested upstream rework" in workflow.memory.calls[0]["result"]
    assert checkpoint.calls[0]["payload"]["paper_stage_published"] is False
    assert (
        checkpoint.calls[0]["payload"]["paper_stage_v2_gate_decision"]
        == "upstream_rework_required"
    )


def test_run_uses_real_paper_branch_in_multimodal_only_mode_without_legacy_init(
    monkeypatch,
    tmp_path,
):
    import core.checkpoint as checkpoint_module
    import core.paper_stage_v2.plotting as plotting_module
    import core.paper_stage_v2.paths as paper_stage_paths_module
    import core.paper_stage_v2.runner as paper_stage_runner_module
    import workflows.discovery_loop as discovery_loop_module

    checkpoint_store = {
        "exp-paper-run": {
            "experiment_id": "exp-paper-run",
            "data": {
                "user_goal": "goal",
                "goal": "goal",
                "hypothesis": "checkpoint hypothesis",
                "domain": "protein_structure",
                "math_verification_report": "",
                "final_closure": {
                    "schema_version": "paper_ready_final_closure_v1",
                    "paper_facing_final_hypothesis": {
                        "text": "Checkpoint final closure hypothesis."
                    },
                },
                "experiment_materials_handoff": {
                    "schema_version": "experiment_materials_handoff_v1",
                    "stage_summary_rows": [
                        {
                            "stage_name": "stage5_component_ablation",
                            "final_status": "completed",
                        }
                    ],
                },
                "stages": {
                    "literature": {},
                    "execution": {
                        "artifacts": {
                            "metrics_json": "results/exp-paper-run/metrics.json",
                            "report_md": "results/exp-paper-run/report.md",
                        }
                    },
                },
                "key_findings": [
                    "Checkpoint evidence should remain available to the multimodal paper package."
                ],
                "citation_candidates": _default_discovery_citation_candidates(),
            },
        }
    }

    class _CheckpointForRun:
        saved_checkpoints = []
        saved_snapshots = []

        def __init__(self, checkpoint_dir: str = "experiment_checkpoints"):
            self.checkpoint_dir = checkpoint_dir

        @staticmethod
        def extract_user_goal(data):
            return str((data or {}).get("user_goal", "") or "")

        @staticmethod
        def extract_goal(data):
            return str((data or {}).get("goal", "") or "")

        def load_checkpoint(self, experiment_id):
            return checkpoint_store.get(experiment_id)

        def save_checkpoint(
            self,
            experiment_id,
            stage,
            payload,
            *,
            migration_shadow=None,
        ):
            self.__class__.saved_checkpoints.append(
                {
                    "experiment_id": experiment_id,
                    "stage": stage,
                    "payload": payload,
                    "migration_shadow": migration_shadow,
                }
            )

        def save_stage_snapshot(
            self,
            experiment_id,
            stage,
            payload,
            snapshot_label="",
        ):
            self.__class__.saved_snapshots.append(
                {
                    "experiment_id": experiment_id,
                    "stage": stage,
                    "payload": payload,
                    "snapshot_label": snapshot_label,
                }
            )

    class _DomainAdapterStub:
        def get_domain_context(self, domain):
            return {
                "name": "Protein Structure",
                "focus": "unit test",
                "key_gaps": [],
            }

    class _ExperimentAgentRunStub(_ExperimentAgentStub):
        def __init__(self) -> None:
            super().__init__()
            self.backend_resolution = {"effective_backend": "codex"}

        def resolve_follow_up_resume_policy(
            self,
            checkpoint_data=None,
            explicit_start_stage=None,
        ):
            return {
                "effective_start_stage": "paper",
                "resume_checkpoint_data": checkpoint_data or {},
                "follow_up_experiment_plan": {},
                "preferred_mode": "new",
            }

        def resolve_sandbox_launch_plan(self, **kwargs):
            return {
                "sandbox_mode": "new",
                "sandbox_strategy": {},
                "active_session": {},
                "strategy_status": "no_active_session",
                "host_status_index_path": "host_status_index.json",
            }

        def run_discovery_experiment(self, **kwargs):
            return {
                "stages": {
                    "execution": {
                        "status": "completed",
                        "runtime_status": "completed",
                        "artifact_status": "schema_valid",
                        "metric_status": "validated",
                    }
                }
            }

        def build_discovery_result_view(self, experiment_results):
            return {
                "key_findings": [
                    "Structured outputs are ready for multimodal packaging."
                ],
                "execution_stage": {"status": "completed"},
                "artifact_info": {},
                "artifact_metrics": {},
                "artifact_validation": {"ok": True},
                "performance_report": "",
                "host_status": {},
            }

        def build_discovery_publication_view(
            self,
            experiment_results,
            final_objective_summary,
        ):
            return {
                "allow_paper": True,
                "final_objective_status": "satisfied",
                "gate_decision": "allow_paper",
                "paper_gate_mode": "strict",
                "final_closure": checkpoint_store["exp-paper-run"]["data"][
                    "final_closure"
                ],
                "experiment_materials_handoff": checkpoint_store["exp-paper-run"][
                    "data"
                ]["experiment_materials_handoff"],
            }

        def build_follow_up_experiment_plan(self, **kwargs):
            return {}

    class _TrivialStub:
        pass

    monkeypatch.setattr(checkpoint_module, "ExperimentCheckpoint", _CheckpointForRun)
    monkeypatch.setattr(discovery_loop_module, "FindingsMemory", _MemoryStub)
    monkeypatch.setattr(discovery_loop_module, "GeneratorAgent", _TrivialStub)
    monkeypatch.setattr(discovery_loop_module, "CriticAgent", _TrivialStub)
    monkeypatch.setattr(discovery_loop_module, "TournamentJudgeAgent", _TrivialStub)
    monkeypatch.setattr(discovery_loop_module, "MathVerifierAgent", _TrivialStub)
    monkeypatch.setattr(discovery_loop_module, "LibrarianAgent", _TrivialStub)
    monkeypatch.setattr(discovery_loop_module, "DomainAdapter", _DomainAdapterStub)
    monkeypatch.setattr(
        discovery_loop_module,
        "HypothesisQualityValidator",
        _TrivialStub,
    )
    monkeypatch.setattr(
        discovery_loop_module,
        "ExperimentCoordinator",
        _ExperimentAgentRunStub,
    )
    monkeypatch.setattr(discovery_loop_module, "PaperGateJudge", _TrivialStub)
    monkeypatch.setattr(discovery_loop_module, "CrossDebateAgent", _TrivialStub)
    monkeypatch.setattr(
        discovery_loop_module,
        "HypothesisGraftingAgent",
        _TrivialStub,
    )
    workspace_dir = tmp_path / "workspace"
    workspace_dir.mkdir()
    metrics_path = workspace_dir / "results" / "exp-paper-run" / "metrics.json"
    report_path = workspace_dir / "results" / "exp-paper-run" / "report.md"
    metrics_path.parent.mkdir(parents=True, exist_ok=True)
    metrics_path.write_text(
        json.dumps({"accuracy": 0.81}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    report_path.write_text("# Report\n\nCheckpoint-backed evidence.\n", encoding="utf-8")
    multimodal_calls = []

    def _spy_prepare_and_run_paper_stage_v2(**kwargs):
        multimodal_calls.append(kwargs)
        return paper_stage_runner_module.prepare_and_run_paper_stage_v2(**kwargs)

    monkeypatch.setattr(PaperConfig, "PIPELINE_MODE", "multimodal_only")
    monkeypatch.setattr(PaperConfig, "STAGE_IMPL", "multimodal_v2")
    monkeypatch.setattr(PaperConfig, "MULTIMODAL_ENABLED", True)
    monkeypatch.setattr(PaperConfig, "STAGE_V2_ENABLED", True)
    monkeypatch.setattr(PaperConfig, "STAGE_V2_OUTPUT_ROOT", "results/paper_multimodal_v2")
    monkeypatch.setattr(
        PaperConfig,
        "STAGE_V2_GOVERNANCE_POLICY",
        dict(TEST_STAGE_V2_GOVERNANCE_POLICY),
        raising=False,
    )
    monkeypatch.setattr(
        paper_stage_paths_module,
        "REPO_ROOT",
        workspace_dir.resolve(),
    )
    monkeypatch.setattr(
        paper_stage_runner_module,
        "REPO_ROOT",
        workspace_dir.resolve(),
    )

    import sys

    tests_dir = str(Path(__file__).resolve().parent)
    if tests_dir not in sys.path:
        sys.path.insert(0, tests_dir)
    from test_paper_stage_v2_runner import (
        _stub_aaai_page_budget_pass,
        _stub_codex_planner_writer_success,
        _stub_render_capture_pymupdf,
    )

    _stub_aaai_page_budget_pass(monkeypatch)
    _stub_codex_planner_writer_success(monkeypatch)
    _stub_render_capture_pymupdf(
        monkeypatch,
        page_texts=[
            "Experiments\nMain result page.",
            "Appendix\nAdditional details page.",
        ],
    )

    def _fake_invoke_codex_method_figure(*, paths, paper_figure_data_payload):
        svg_path = Path(paths["main_method_figure_svg_path"])
        png_path = Path(paths["main_method_figure_png_path"])
        svg_path.parent.mkdir(parents=True, exist_ok=True)
        png_path.parent.mkdir(parents=True, exist_ok=True)
        svg_path.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="400" height="240"><rect width="400" height="240" fill="#F0F8FF"/></svg>',
            encoding="utf-8",
        )
        png_path.write_bytes(b"png")
        Path(paths["codex_method_figure_status_path"]).write_text(
            json.dumps({"success": True, "reason": "codex_method_figure_generated"}),
            encoding="utf-8",
        )
        return {
            "success": True,
            "reason": "codex_method_figure_generated",
            "svg_path": "figures/main_method_overview.svg",
            "png_path": "figures/main_method_overview.png",
            "output_payload": {
                "schema_version": "paper_stage_v2_codex_method_figure_output_v1",
                "figure_id": "main_method_overview",
                "title": "Method Overview",
                "alt_text": "Method overview",
                "visual_summary": "Method overview",
                "svg_content": '<svg xmlns="http://www.w3.org/2000/svg" width="400" height="240"></svg>',
            },
        }

    def _fake_create_vlm_client(model):
        assert model == "gpt-5.5"
        return object(), model

    def _fake_get_response_from_vlm_once(
        msg,
        image_paths,
        client,
        model,
        system_message,
        **kwargs,
    ):
        assert Path(image_paths).name == "main_method_overview.png"
        return (
            json.dumps(
                {
                    "approved": True,
                    "review_status": "approved_main_vlm",
                    "problems": [],
                    "revision_actions": [],
                    "visual_summary": "A clear landscape method overview.",
                    "caption_match": "aligned",
                    "aaai_readability": "clear",
                }
            ),
            [],
        )

    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_REVIEWER_MODEL",
        "gpt-5.5",
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_REVIEWER_REQUIRED",
        True,
        raising=False,
    )
    monkeypatch.setattr(plotting_module, "create_vlm_client", _fake_create_vlm_client)
    monkeypatch.setattr(
        plotting_module,
        "get_response_from_vlm_once",
        _fake_get_response_from_vlm_once,
    )
    monkeypatch.setattr(
        "core.paper_stage_v2.plotting._invoke_codex_method_figure",
        _fake_invoke_codex_method_figure,
    )
    monkeypatch.setattr(
        discovery_loop_module,
        "prepare_and_run_paper_stage_v2",
        _spy_prepare_and_run_paper_stage_v2,
    )

    workflow = DiscoveryWorkflow()
    workflow._summarize_final_objective_status = lambda results: {
        "final_objective_status": "satisfied",
        "gate_decision": "allow_paper",
        "recommended_next_action": "proceed_to_paper_generation",
    }
    workflow._build_terminal_key_findings = lambda discovery_view: [
        "Structured outputs are ready for multimodal packaging."
    ]
    workflow._build_paper_gate_mode_line = lambda summary: "paper_gate_mode: strict"

    workflow.run("goal", resume_exp_id="exp-paper-run", start_stage="paper")

    assert len(multimodal_calls) == 1
    assert multimodal_calls[0]["paper_markdown_path"] == ""
    assert (
        multimodal_calls[0]["experiment_results"]["final_closure"][
            "schema_version"
        ]
        == "paper_ready_final_closure_v1"
    )
    assert (
        multimodal_calls[0]["experiment_results"]["experiment_materials_handoff"][
            "schema_version"
        ]
        == "experiment_materials_handoff_v1"
    )
    assert (
        multimodal_calls[0]["experiment_results"]["stages"]["execution"][
            "artifacts"
        ]["metrics_json"]
        == "results/exp-paper-run/metrics.json"
    )
    assert multimodal_calls[0]["experiment_results"]["key_findings"] == [
        "Structured outputs are ready for multimodal packaging.",
        "Checkpoint evidence should remain available to the multimodal paper package.",
    ]
    assert _CheckpointForRun.saved_checkpoints[-1]["stage"] == "paper"
    assert _CheckpointForRun.saved_checkpoints[-1]["migration_shadow"][
        "domain_context_v2"
    ]["capability_resolution"]["status"] == "unresolved"
    assert (
        "migration_shadow"
        not in _CheckpointForRun.saved_checkpoints[-1]["payload"]
    )
    assert (
        _CheckpointForRun.saved_checkpoints[-1]["payload"]["paper_path"].endswith(
            "paper.md"
        )
    )
    assert (
        _CheckpointForRun.saved_checkpoints[-1]["payload"][
            "multimodal_status_path"
        ].endswith("paper_stage_v2_status.json")
    )
    assert (
        _CheckpointForRun.saved_checkpoints[-1]["payload"]["paper_stage_impl"]
        == "multimodal_v2"
    )
    assert (
        _CheckpointForRun.saved_checkpoints[-1]["payload"]["paper_stage_success"]
        is True
    )
    assert (
        _CheckpointForRun.saved_checkpoints[-1]["payload"]["paper_stage_reason"]
        == "published"
    )
    assert (
        _CheckpointForRun.saved_checkpoints[-1]["payload"]["paper_stage_published"]
        is True
    )
    assert (
        _CheckpointForRun.saved_checkpoints[-1]["payload"]["paper_stage_v2_gate_decision"]
        == "published"
    )
    assert (
        _CheckpointForRun.saved_checkpoints[-1]["payload"][
            "paper_stage_v2_paper_package_manifest_path"
        ].endswith("paper_package_manifest.json")
    )
    assert (
        _CheckpointForRun.saved_checkpoints[-1]["payload"][
            "paper_stage_v2_paper_package_registry_path"
        ].endswith("paper_package_registry.json")
    )
    assert (
        _CheckpointForRun.saved_checkpoints[-1]["payload"][
            "paper_stage_v2_paper_package_claim_graph_path"
        ].endswith("paper_package_claim_graph.json")
    )
    assert (
        _CheckpointForRun.saved_checkpoints[-1]["payload"][
            "paper_stage_v2_artifact_plan_path"
        ].endswith("artifact_plan.json")
    )
    assert (
        _normalize_path_string(
            _CheckpointForRun.saved_checkpoints[-1]["payload"][
                "paper_stage_v2_artifact_preparation_bundle_path"
            ]
        ).endswith("paper_stage_v2/bundles/artifact_preparation_bundle.json")
    )
    assert (
        _CheckpointForRun.saved_checkpoints[-1]["payload"][
            "paper_stage_v2_paper_package_artifact_plan_path"
        ].endswith("paper_package_artifact_plan.json")
    )
    saved_a_block_policy = _CheckpointForRun.saved_checkpoints[-1]["payload"][
        "paper_stage_v2_a_block_compatibility_policy"
    ]
    assert _CheckpointForRun.saved_checkpoints[-1]["payload"][
        "paper_stage_v2_a_block_canonical_paths"
    ]["artifact_plan_path"].endswith("artifact_plan.json")
    assert saved_a_block_policy["compatibility_fields"][
        "paper_stage_v2_paper_package_artifact_plan_path"
    ]["field_role"] == "compatibility_pointer"
    assert (
        saved_a_block_policy["compatibility_fields"][
            "paper_stage_v2_paper_package_artifact_plan_path"
        ]["canonical_owner_subflow_id"]
        == "artifact_preparation"
    )
    saved_a_block_audit = _CheckpointForRun.saved_checkpoints[-1]["payload"][
        "paper_stage_v2_a_block_dependency_audit"
    ]
    assert saved_a_block_audit["status"] == "compatibility_dependencies_remaining"
    assert (
        "paper_stage_v2_artifact_plan_path"
        in saved_a_block_audit["canonical_replacement_fields"]["artifact_plan"]
    )
    assert (
        _CheckpointForRun.saved_checkpoints[-1]["payload"][
            "paper_stage_v2_paper_figure_data_path"
        ].endswith("paper_figure_data.json")
    )
    assert (
        _CheckpointForRun.saved_checkpoints[-1]["payload"][
            "paper_stage_v2_figure_manifest_path"
        ].endswith("figure_manifest.json")
    )
    assert (
        _CheckpointForRun.saved_checkpoints[-1]["payload"][
            "paper_stage_v2_figure_review_path"
        ].endswith("figure_review.json")
    )
    assert (
        _normalize_path_string(
            _CheckpointForRun.saved_checkpoints[-1]["payload"][
                "paper_stage_v2_figure_cards_manifest_path"
            ]
        ).endswith("figure_cards/manifest.json")
    )
    assert (
        _normalize_path_string(
            _CheckpointForRun.saved_checkpoints[-1]["payload"][
            "paper_stage_v2_paper_plan_path"
            ]
        ).endswith("paper_stage_v2/planner/paper_plan.json")
    )
    assert (
        _normalize_path_string(
            _CheckpointForRun.saved_checkpoints[-1]["payload"][
            "paper_stage_v2_codex_draft_path"
            ]
        ).endswith("paper_codex_v2.md")
    )
    assert (
        _normalize_path_string(
            _CheckpointForRun.saved_checkpoints[-1]["payload"][
            "paper_stage_v2_draft_grounding_path"
            ]
        ).endswith("paper_codex_v2_grounding.json")
    )
    assert (
        _normalize_path_string(
            _CheckpointForRun.saved_checkpoints[-1]["payload"][
                "paper_stage_v2_promote_record_path"
            ]
        ).endswith("paper_stage_v2/promote_record.json")
    )
    assert (
        _normalize_path_string(
            _CheckpointForRun.saved_checkpoints[-1]["payload"][
                "paper_stage_v2_compile_record_path"
            ]
        ).endswith("paper_stage_v2/compile_record.json")
    )
    assert (
        _normalize_path_string(
            _CheckpointForRun.saved_checkpoints[-1]["payload"][
                "paper_stage_v2_render_manifest_path"
            ]
        ).endswith("paper_stage_v2/render/render_manifest.json")
    )
    assert (
        _normalize_path_string(
            _CheckpointForRun.saved_checkpoints[-1]["payload"][
                "paper_stage_v2_page_index_path"
            ]
        ).endswith("paper_stage_v2/render/page_index.json")
    )
    assert (
        _normalize_path_string(
            _CheckpointForRun.saved_checkpoints[-1]["payload"][
                "paper_stage_v2_render_page_images_dir"
            ]
        ).endswith("paper_stage_v2/render/page_images")
    )
    assert (
        _CheckpointForRun.saved_checkpoints[-1]["payload"][
            "paper_stage_v2_pdf_review_verdict"
        ]
        in {"pass", "revise"}
    )
    assert (
        _normalize_path_string(
            _CheckpointForRun.saved_checkpoints[-1]["payload"][
                "paper_stage_v2_pdf_review_verdict_path"
            ]
        ).endswith("paper_stage_v2/reviews/pdf_review_verdict.json")
    )
    assert (
        _normalize_path_string(
            _CheckpointForRun.saved_checkpoints[-1]["payload"][
                "paper_stage_v2_pdf_review_issue_packet_path"
            ]
        ).endswith("paper_stage_v2/reviews/pdf_review_issue_packet.json")
    )
    assert (
        int(
            _CheckpointForRun.saved_checkpoints[-1]["payload"][
                "paper_stage_v2_pdf_review_issue_count"
            ]
        )
        >= 0
    )
    assert (
        int(
            _CheckpointForRun.saved_checkpoints[-1]["payload"][
                "paper_stage_v2_pdf_review_blocking_issue_count"
            ]
        )
        >= 0
    )
    assert (
        _normalize_path_string(
            _CheckpointForRun.saved_checkpoints[-1]["payload"][
                "paper_stage_v2_content_review_verdict_path"
            ]
        ).endswith("content_review_verdict.json")
    )
    assert (
        _normalize_path_string(
            _CheckpointForRun.saved_checkpoints[-1]["payload"][
                "paper_stage_v2_content_review_issue_packet_path"
            ]
        ).endswith("content_review_issue_packet.json")
    )
    assert (
        _CheckpointForRun.saved_checkpoints[-1]["payload"][
            "paper_stage_v2_content_review_patch_contract_path"
        ]
        == ""
    )
    saved_payload = _CheckpointForRun.saved_checkpoints[-1]["payload"]
    assert _normalize_path_string(
        saved_payload["paper_stage_v2_review_blocked_patch_record_path"]
    ).endswith("paper_stage_v2/reviews/review_blocked_patch_record.json")
    if saved_payload["paper_stage_v2_pdf_review_verdict"] == "revise":
        assert _normalize_path_string(
            saved_payload["paper_stage_v2_review_blocked_patch_contract_path"]
        ).endswith("paper_stage_v2/reviews/review_blocked_patch_contract.json")
    else:
        assert saved_payload["paper_stage_v2_review_blocked_patch_contract_path"] == ""

    status_path = Path(
        _CheckpointForRun.saved_checkpoints[-1]["payload"]["paper_stage_v2_status_path"]
    )
    subflow_status_path = Path(
        _CheckpointForRun.saved_checkpoints[-1]["payload"][
            "paper_stage_v2_subflow_status_path"
        ]
    )
    paper_package_manifest_path = Path(
        _CheckpointForRun.saved_checkpoints[-1]["payload"][
            "paper_stage_v2_paper_package_manifest_path"
        ]
    )
    paper_package_registry_path = Path(
        _CheckpointForRun.saved_checkpoints[-1]["payload"][
            "paper_stage_v2_paper_package_registry_path"
        ]
    )
    paper_figure_data_path = Path(
        _CheckpointForRun.saved_checkpoints[-1]["payload"][
            "paper_stage_v2_paper_figure_data_path"
        ]
    )

    assert status_path.exists()
    assert subflow_status_path.exists()
    assert paper_package_manifest_path.exists()
    assert paper_package_registry_path.exists()
    assert paper_figure_data_path.exists()

    status_payload = json.loads(status_path.read_text(encoding="utf-8"))
    assert status_payload["success"] is True
    assert status_payload["published"] is True
    assert status_payload["reason"] == "published"
    assert status_payload["gate_decision"] == "published"
    expected_implemented_subflows = [
        "governance_freeze_input_contract_bootstrap",
        "evidence_packaging",
        "artifact_preparation",
        "writeup_input_materialization",
        "codex_planner",
        "citation_planning",
        "codex_writer_draft",
        "writer_normalization_hydration",
        "citation_verification_rebalance",
        "content_review_full",
        "content_review_patch_loop",
        "promote",
        "writeup_compile",
        "page_budget_adjustment_loop",
        "light_content_review",
        "render_capture",
        "pdf_review",
        "review_blocked_patch_loop",
        "route_audit",
        "gate_results_publish_status",
    ]
    assert status_payload["implemented_subflows"] == expected_implemented_subflows

    subflow_payload = json.loads(subflow_status_path.read_text(encoding="utf-8"))
    assert subflow_payload["ledger_scope"] == "canonical_external_subflows"
    assert subflow_payload["compatibility_policy"][
        "legacy_a_block_rows_persisted"
    ] is False
    subflow_rows = {item["subflow_id"]: item for item in subflow_payload["subflows"]}
    legacy_a_block_ids = {
        "artifact_planning",
        "artifact_plan_local_plotting",
        "route_plot_hash_refresh",
        "writeup_inputs_and_bundle_materialization",
    }
    assert legacy_a_block_ids.isdisjoint(subflow_rows)
    for subflow_id in expected_implemented_subflows:
        assert subflow_rows[subflow_id]["status"] == "completed"
        assert subflow_rows[subflow_id]["outputs_present"] is True
