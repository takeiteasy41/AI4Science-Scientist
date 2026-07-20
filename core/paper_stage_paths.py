from __future__ import annotations

from pathlib import Path


def build_paper_stage_paths(project_dir: str | Path) -> dict[str, Path]:
    resolved_project_dir = Path(project_dir).resolve()
    paper_stage_dir = resolved_project_dir / "paper_stage"
    core_dir = paper_stage_dir / "core"
    bundles_dir = paper_stage_dir / "bundles"
    planner_dir = paper_stage_dir / "planner"
    reviews_dir = paper_stage_dir / "reviews"

    return {
        "project_dir": resolved_project_dir,
        "paper_stage_dir": paper_stage_dir,
        "core_dir": core_dir,
        "bundles_dir": bundles_dir,
        "planner_dir": planner_dir,
        "reviews_dir": reviews_dir,
        "section_source_packets_dir": core_dir / "section_source_packets",
        "paper_context_compact_path": core_dir / "paper_context_compact.json",
        "claim_index_path": core_dir / "claim_index.json",
        "evidence_index_path": core_dir / "evidence_index.json",
        "figure_inventory_path": core_dir / "figure_inventory.json",
        "citation_index_path": core_dir / "citation_index.json",
        "constraint_profile_path": core_dir / "constraint_profile.json",
        "reference_layout_profile_path": core_dir / "reference_layout_profile.json",
        "pdf_review_context_path": core_dir / "pdf_review_context.json",
        "planner_input_bundle_path": bundles_dir / "planner_input_bundle.json",
        "writer_draft_bundle_path": bundles_dir / "writer_draft_bundle.json",
        "writer_revision_bundle_path": bundles_dir / "writer_revision_bundle.json",
        "content_review_bundle_path": bundles_dir / "content_review_bundle.json",
        "pdf_review_bundle_path": bundles_dir / "pdf_review_bundle.json",
        "paper_plan_path": planner_dir / "paper_plan.json",
        "plan_patch_path": planner_dir / "plan_patch.json",
        "content_review_verdict_path": reviews_dir / "content_review_verdict.json",
        "content_review_issue_packet_path": reviews_dir / "content_review_issue_packet.json",
        "writer_revision_response_path": reviews_dir / "writer_revision_response.json",
        "pdf_review_verdict_path": reviews_dir / "pdf_review_verdict.json",
        "pdf_review_issue_packet_path": reviews_dir / "pdf_review_issue_packet.json",
    }
