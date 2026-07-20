from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from core.settings import PaperConfig


REPO_ROOT = Path(__file__).resolve().parents[2]


def safe_stage_name(value: Any, fallback: str = "paper_stage_v2") -> str:
    normalized = re.sub(r"[^A-Za-z0-9._-]+", "_", str(value or "").strip())
    normalized = normalized.strip("._-")
    return normalized or fallback


def resolve_stage_root(path_text: Any, *, repo_root: Path = REPO_ROOT) -> Path:
    raw_path = str(path_text or "").strip()
    if not raw_path:
        return repo_root.resolve()
    candidate = Path(raw_path)
    if candidate.is_absolute():
        return candidate.resolve()
    return (repo_root.resolve() / candidate).resolve()


def build_paper_stage_v2_paths(
    *,
    experiment_id: Any,
    repo_root: Path = REPO_ROOT,
    output_root: Any | None = None,
) -> dict[str, Path]:
    resolved_repo_root = repo_root.resolve()
    resolved_output_root = resolve_stage_root(
        output_root or PaperConfig.STAGE_V2_OUTPUT_ROOT,
        repo_root=resolved_repo_root,
    )
    package_name = safe_stage_name(
        experiment_id or PaperConfig.MULTIMODAL_PACKAGE_NAME or "paper_stage_v2",
        fallback="paper_stage_v2",
    )
    project_dir = resolved_output_root / package_name
    stage_dir = project_dir / "paper_stage_v2"
    planner_dir = stage_dir / "planner"
    inputs_dir = stage_dir / "inputs"
    bundles_dir = stage_dir / "bundles"
    reviews_dir = stage_dir / "reviews"
    render_dir = stage_dir / "render"
    audit_dir = stage_dir / "audit"
    writeup_inputs_dir = project_dir / "writeup_inputs"
    writeup_inputs_section_packets_dir = writeup_inputs_dir / "section_packets"
    copied_artifacts_dir = project_dir / "artifacts"
    figures_dir = project_dir / "figures"
    figure_cards_dir = project_dir / "figure_cards"

    return {
        "repo_root": resolved_repo_root,
        "output_root": resolved_output_root,
        "project_dir": project_dir,
        "stage_dir": stage_dir,
        "planner_dir": planner_dir,
        "inputs_dir": inputs_dir,
        "bundles_dir": bundles_dir,
        "reviews_dir": reviews_dir,
        "render_dir": render_dir,
        "audit_dir": audit_dir,
        "writeup_inputs_dir": writeup_inputs_dir,
        "writeup_inputs_section_packets_dir": writeup_inputs_section_packets_dir,
        "copied_artifacts_dir": copied_artifacts_dir,
        "figures_dir": figures_dir,
        "figure_cards_dir": figure_cards_dir,
        "paper_path": project_dir / "paper.md",
        "paper_tex_path": project_dir / "paper.tex",
        "promote_record_path": stage_dir / "promote_record.json",
        "compile_record_path": stage_dir / "compile_record.json",
        "paper_codex_v2_raw_path": project_dir / "paper_codex_v2_raw.md",
        "paper_codex_v2_path": project_dir / "paper_codex_v2.md",
        "paper_codex_v2_grounding_path": project_dir / "paper_codex_v2_grounding.json",
        "pdf_path": project_dir / "paper.pdf",
        "manifest_path": project_dir / "paper_stage_v2_manifest.json",
        "status_path": stage_dir / "paper_stage_v2_status.json",
        "audit_path": audit_dir / "paper_stage_v2_audit.json",
        "subflows_path": stage_dir / "paper_stage_v2_subflows.json",
        "io_contract_path": inputs_dir / "stage_io_contract.json",
        "request_path": inputs_dir / "stage_request.json",
        "input_snapshot_path": inputs_dir / "stage_input_snapshot.json",
        "input_summary_path": inputs_dir / "stage_input_summary.json",
        "submission_readiness_contract_path": (
            inputs_dir / "submission_readiness_contract.json"
        ),
        "reference_exemplar_profile_path": (
            inputs_dir / "reference_exemplar_profile.json"
        ),
        "paper_stage_policy_path": inputs_dir / "paper_stage_policy.json",
        "venue_profile_path": inputs_dir / "venue_profile.json",
        "final_closure_path": project_dir / "final_closure.json",
        "experiment_materials_handoff_path": project_dir / "experiment_materials_handoff.json",
        "writeup_inputs_manifest_path": writeup_inputs_dir / "manifest.json",
        "writeup_inputs_paper_context_path": writeup_inputs_dir / "paper_context_compact.json",
        "writeup_inputs_claim_index_path": writeup_inputs_dir / "claim_index.json",
        "writeup_inputs_evidence_index_path": writeup_inputs_dir / "evidence_index.json",
        "writeup_inputs_figure_inventory_path": writeup_inputs_dir / "figure_inventory.json",
        "writeup_inputs_table_inventory_path": writeup_inputs_dir / "table_inventory.json",
        "writeup_inputs_reference_layout_profile_path": (
            writeup_inputs_dir / "reference_layout_profile.json"
        ),
        "writeup_inputs_abstract_packet_path": (
            writeup_inputs_section_packets_dir / "abstract.json"
        ),
        "writeup_inputs_introduction_packet_path": (
            writeup_inputs_section_packets_dir / "introduction.json"
        ),
        "writeup_inputs_related_work_packet_path": (
            writeup_inputs_section_packets_dir / "related_work.json"
        ),
        "writeup_inputs_methodology_packet_path": (
            writeup_inputs_section_packets_dir / "methodology.json"
        ),
        "writeup_inputs_experiments_packet_path": (
            writeup_inputs_section_packets_dir / "experiments.json"
        ),
        "writeup_inputs_conclusion_packet_path": (
            writeup_inputs_section_packets_dir / "conclusion.json"
        ),
        "writeup_inputs_appendix_packet_path": (
            writeup_inputs_section_packets_dir / "appendix.json"
        ),
        "paper_package_manifest_path": project_dir / "paper_package_manifest.json",
        "paper_package_registry_path": project_dir / "paper_package_registry.json",
        "paper_package_claim_graph_path": project_dir / "paper_package_claim_graph.json",
        "implementation_formula_inventory_path": (
            stage_dir / "implementation_formula_inventory.json"
        ),
        "paper_package_artifact_plan_path": project_dir / "paper_package_artifact_plan.json",
        "claim_graph_path": project_dir / "claim_graph.json",
        "artifact_plan_path": project_dir / "artifact_plan.json",
        "governance_bundle_path": bundles_dir / "governance_bundle.json",
        "evidence_packaging_bundle_path": bundles_dir / "evidence_packaging_bundle.json",
        "artifact_planning_bundle_path": bundles_dir / "artifact_planning_bundle.json",
        "artifact_preparation_bundle_path": (
            bundles_dir / "artifact_preparation_bundle.json"
        ),
        "artifact_planner_adapter_input_path": (
            planner_dir / "artifact_planner_adapter_input.json"
        ),
        "artifact_planner_adapter_prompt_path": (
            inputs_dir / "artifact_planner_adapter_prompt.txt"
        ),
        "artifact_planner_adapter_schema_path": (
            planner_dir / "artifact_planner_adapter_output_schema.json"
        ),
        "artifact_planner_adapter_output_path": (
            planner_dir / "artifact_planner_adapter_output.json"
        ),
        "artifact_planner_adapter_parsed_output_path": (
            planner_dir / "artifact_planner_adapter_parsed_output.json"
        ),
        "artifact_planner_adapter_stdout_path": (
            planner_dir / "artifact_planner_adapter_stdout.txt"
        ),
        "artifact_planner_adapter_stderr_path": (
            planner_dir / "artifact_planner_adapter_stderr.txt"
        ),
        "artifact_planner_adapter_events_path": (
            planner_dir / "artifact_planner_adapter_events.jsonl"
        ),
        "artifact_planner_adapter_status_path": (
            planner_dir / "artifact_planner_adapter_status.json"
        ),
        "artifact_review_adapter_input_path": (
            planner_dir / "artifact_review_adapter_input.json"
        ),
        "artifact_review_adapter_prompt_path": (
            inputs_dir / "artifact_review_adapter_prompt.txt"
        ),
        "artifact_review_adapter_schema_path": (
            planner_dir / "artifact_review_adapter_output_schema.json"
        ),
        "artifact_review_adapter_output_path": (
            planner_dir / "artifact_review_adapter_output.json"
        ),
        "artifact_review_adapter_parsed_output_path": (
            planner_dir / "artifact_review_adapter_parsed_output.json"
        ),
        "artifact_review_adapter_stdout_path": (
            planner_dir / "artifact_review_adapter_stdout.txt"
        ),
        "artifact_review_adapter_stderr_path": (
            planner_dir / "artifact_review_adapter_stderr.txt"
        ),
        "artifact_review_adapter_events_path": (
            planner_dir / "artifact_review_adapter_events.jsonl"
        ),
        "artifact_review_adapter_status_path": (
            planner_dir / "artifact_review_adapter_status.json"
        ),
        "paper_figure_data_path": project_dir / "paper_figure_data.json",
        "figure_manifest_path": project_dir / "figure_manifest.json",
        "figure_review_path": project_dir / "figure_review.json",
        "artifact_visual_qa_path": project_dir / "artifact_visual_qa.json",
        "figure_cards_manifest_path": figure_cards_dir / "manifest.json",
        "codex_method_figure_prompt_path": inputs_dir / "codex_method_figure_prompt.txt",
        "codex_method_figure_output_path": render_dir / "codex_method_figure_output.json",
        "codex_method_figure_status_path": render_dir / "codex_method_figure_status.json",
        "codex_planner_prompt_path": inputs_dir / "codex_planner_prompt.txt",
        "codex_planner_raw_output_path": planner_dir / "codex_planner_raw_output.json",
        "codex_planner_output_path": planner_dir / "codex_planner_output.json",
        "codex_planner_status_path": planner_dir / "codex_planner_status.json",
        "codex_writer_prompt_path": inputs_dir / "codex_writer_prompt.txt",
        "codex_writer_output_path": planner_dir / "codex_writer_output.json",
        "codex_writer_status_path": planner_dir / "codex_writer_status.json",
        "main_method_figure_svg_path": figures_dir / "main_method_overview.svg",
        "main_method_figure_png_path": figures_dir / "main_method_overview.png",
        "plot_bundle_path": bundles_dir / "plot_bundle.json",
        "writeup_inputs_bundle_path": bundles_dir / "writeup_inputs_bundle.json",
        "hash_refresh_bundle_path": bundles_dir / "hash_refresh_bundle.json",
        "planner_input_bundle_path": bundles_dir / "planner_input_bundle.json",
        "citation_planning_bundle_path": bundles_dir / "citation_planning_bundle.json",
        "writer_draft_bundle_path": bundles_dir / "writer_draft_bundle.json",
        "writer_normalization_bundle_path": (
            bundles_dir / "writer_normalization_bundle.json"
        ),
        "content_review_full_bundle_path": (
            bundles_dir / "content_review_full_bundle.json"
        ),
        "citation_verification_bundle_path": (
            bundles_dir / "citation_verification_bundle.json"
        ),
        "content_review_bundle_path": bundles_dir / "content_review_bundle.json",
        "citation_verification_verdict_path": (
            reviews_dir / "citation_verification_verdict.json"
        ),
        "citation_rebalance_plan_path": (
            reviews_dir / "citation_rebalance_plan.json"
        ),
        "content_review_verdict_path": reviews_dir / "content_review_verdict.json",
        "content_review_issue_packet_path": (
            reviews_dir / "content_review_issue_packet.json"
        ),
        "content_review_patch_contract_path": (
            reviews_dir / "content_review_patch_contract.json"
        ),
        "promote_bundle_path": bundles_dir / "promote_bundle.json",
        "compile_bundle_path": bundles_dir / "compile_bundle.json",
        "page_budget_bundle_path": bundles_dir / "page_budget_bundle.json",
        "page_budget_record_path": stage_dir / "page_budget_record.json",
        "light_content_review_bundle_path": (
            bundles_dir / "light_content_review_bundle.json"
        ),
        "light_content_review_verdict_path": (
            reviews_dir / "light_content_review_verdict.json"
        ),
        "light_content_review_issue_packet_path": (
            reviews_dir / "light_content_review_issue_packet.json"
        ),
        "render_capture_bundle_path": bundles_dir / "render_capture_bundle.json",
        "render_manifest_path": render_dir / "render_manifest.json",
        "page_index_path": render_dir / "page_index.json",
        "render_page_images_dir": render_dir / "page_images",
        "pdf_review_bundle_path": bundles_dir / "pdf_review_bundle.json",
        "pdf_review_verdict_path": reviews_dir / "pdf_review_verdict.json",
        "pdf_review_issue_packet_path": reviews_dir / "pdf_review_issue_packet.json",
        "review_blocked_patch_bundle_path": bundles_dir / "review_blocked_patch_bundle.json",
        "review_blocked_patch_record_path": (
            reviews_dir / "review_blocked_patch_record.json"
        ),
        "review_blocked_patch_contract_path": (
            reviews_dir / "review_blocked_patch_contract.json"
        ),
        "route_audit_bundle_path": bundles_dir / "route_audit_bundle.json",
        "route_audit_path": audit_dir / "route_audit.json",
        "publish_bundle_path": bundles_dir / "publish_bundle.json",
        "publish_gate_path": stage_dir / "publish_gate.json",
        "paper_plan_path": planner_dir / "paper_plan.json",
        "citation_candidate_set_path": planner_dir / "citation_candidate_set.json",
        "writer_normalization_record_path": stage_dir / "writer_normalization_record.json",
        "writer_normalization_preview_tex_path": (
            stage_dir / "writer_normalization_preview.tex"
        ),
    }
