from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import core.multimodal_codex_route as codex_route_module
import scripts.multimodal_codex_paper_route as route_module


def _make_workspace_tmp_dir() -> Path:
    root = Path.cwd() / ".pytest_tmp_multimodal_codex_paper_route"
    root.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(dir=str(root)))


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _normalize_path_string(value: str) -> str:
    return str(value).replace("\\", "/")


def _build_minimal_route_project(project_dir: Path) -> None:
    writeup_inputs_dir = project_dir / "writeup_inputs"
    sections_dir = writeup_inputs_dir / "sections"
    figure_cards_dir = project_dir / "figure_cards"
    sections_dir.mkdir(parents=True, exist_ok=True)
    figure_cards_dir.mkdir(parents=True, exist_ok=True)

    (project_dir / "paper.md").write_text("# Seed Draft\n", encoding="utf-8")
    _write_json(
        project_dir / "multimodal_project_manifest.json",
        {
            "format": "local_multimodal_paper_project.v1",
            "experiment_id": "exp-route-snapshot",
            "rendered_main_figure_names": ["main_tm_delta_comparison.png"],
            "rendered_appendix_figure_names": ["appendix_training_loss.png"],
        },
    )
    _write_json(
        project_dir / "research_packet.json",
        {
            "paper_title": "Route Test Paper",
            "research_question": "Does retrieval help?",
            "hypothesis": "Retrieval improves the controlled baseline.",
            "method_summary": "Compact method summary for the route input package.",
            "constraints": {
                "venue": "emnlp",
                "page_limit": 8,
                "main_text_page_target": 8,
                "main_text_page_policy": "exact",
                "main_text_page_constraint": "hard",
            },
        },
    )
    _write_json(
        project_dir / "evidence_ledger.json",
        {
            "schema_version": "paper_evidence_ledger_v1",
            "evidence_rows": [
                {
                    "evidence_id": "final_metric_1",
                    "recommended_usage": "main",
                    "source_section": "experiments",
                    "metric_name": "rmsd",
                    "metric_value": 1.1,
                    "source_artifact_key": "metrics_json",
                },
                {
                    "evidence_id": "ablation_metric_1",
                    "recommended_usage": "main",
                    "source_section": "experiments",
                    "summary": "Ablations isolate the key component.",
                    "source_stage": "stage5",
                },
                {
                    "evidence_id": "stage_metric_1",
                    "recommended_usage": "appendix",
                    "source_section": "appendix",
                    "summary": "Stage summaries add appendix-only context.",
                    "source_stage": "stage4",
                },
            ],
        },
    )
    _write_json(
        project_dir / "claim_graph.json",
        {
            "schema_version": "paper_claim_graph_v1",
            "claims": [
                {
                    "claim_id": "claim_core_1",
                    "claim_text": "The model improves the main benchmark.",
                    "main_text_eligible": True,
                    "recommended_section": "experiments",
                    "supporting_evidence_ids": ["final_metric_1"],
                    "counter_evidence_ids": [],
                },
                {
                    "claim_id": "claim_support_1",
                    "claim_text": "Ablations isolate the key component.",
                    "main_text_eligible": True,
                    "recommended_section": "experiments",
                    "supporting_evidence_ids": ["ablation_metric_1"],
                    "counter_evidence_ids": [],
                },
                {
                    "claim_id": "claim_appendix_1",
                    "claim_text": "Stage summaries add appendix-only context.",
                    "main_text_eligible": False,
                    "recommended_section": "conclusion",
                    "supporting_evidence_ids": ["stage_metric_1"],
                    "counter_evidence_ids": [],
                },
            ],
        },
    )
    _write_json(
        project_dir / "provenance_map.json",
        {
            "schema_version": "paper_provenance_map_v1",
            "claims": [],
            "artifacts": [],
        },
    )
    _write_json(project_dir / "artifact_plan.json", {"schema_version": "paper_artifact_plan_v1", "artifacts": []})
    _write_json(
        project_dir / "figure_review.json",
        {"summary": {"approved_main_figure_count": 1}, "figure_reviews": []},
    )
    _write_json(
        project_dir / "paper_figure_data.json",
        {
            "schema_version": "scientific_plotting_figure_bundle_v1",
            "main_figure_specs": [],
            "appendix_figure_specs": [],
            "artifact_plan_sha256": "",
            "source_manifest_sha256": "",
        },
    )
    _write_json(
        project_dir / "figure_manifest.json",
        {
            "schema_version": "scientific_plotting_manifest_v1",
            "main_figure_names": ["main_tm_delta_comparison.png"],
            "appendix_figure_names": ["appendix_training_loss.png"],
            "blocked_figures": [],
            "render_log": [],
            "artifact_plan_sha256": "",
            "paper_figure_data_sha256": "",
            "source_manifest_sha256": "",
        },
    )
    _write_json(
        project_dir / "citation_candidates.json",
        {
            "schema_version": "paper_citation_candidates_v1",
            "candidate_count": 2,
            "candidates": [
                {
                    "citation_id": "Example2024Retrieval",
                    "cite_key": "Example2024Retrieval",
                    "title": "Retrieval for Protein Structure",
                },
                {
                    "citation_id": "Example2022Baseline",
                    "cite_key": "Example2022Baseline",
                    "title": "Baseline Paper",
                },
            ],
        },
    )
    _write_json(
        project_dir / "evidence_priority_seed.json",
        {
            "schema_version": "paper_evidence_priority_seed_v1",
            "must_consider": [
                {
                    "evidence_id": "ablation_metric_1",
                    "claim_ids": ["claim_support_1"],
                    "recommended_usage": "main",
                    "source_section": "experiments",
                    "reason": "Referenced by the current claim graph.",
                }
            ],
            "must_use_by_default": [
                {
                    "evidence_id": "final_metric_1",
                    "claim_ids": ["claim_core_1"],
                    "recommended_usage": "main",
                    "source_section": "experiments",
                    "reason": "Supports a main-text-eligible paper-facing claim.",
                }
            ],
            "appendix_only": [
                {
                    "evidence_id": "stage_metric_1",
                    "claim_ids": ["claim_appendix_1"],
                    "recommended_usage": "appendix",
                    "source_section": "appendix",
                    "reason": "Appendix-only context.",
                }
            ],
            "do_not_use_as_support": [],
            "counts": {},
        },
    )
    _write_json(
        project_dir / "citation_intent_seed.json",
        {
            "schema_version": "paper_citation_intent_seed_v1",
            "intents": [
                {
                    "intent_id": "citation_intent_introduction_1",
                    "section": "introduction",
                    "purpose": "Use broad problem-setting citations.",
                    "strength": "required",
                    "candidate_citation_ids": ["Example2024Retrieval"],
                    "related_claim_ids": ["claim_core_1"],
                },
                {
                    "intent_id": "citation_intent_related_work_1",
                    "section": "related_work",
                    "purpose": "Organize prior methods.",
                    "strength": "required",
                    "candidate_citation_ids": ["Example2024Retrieval", "Example2022Baseline"],
                    "related_claim_ids": ["claim_core_1"],
                },
            ],
        },
    )
    _write_json(
        figure_cards_dir / "manifest.json",
        {
            "schema_version": "paper_figure_cards_manifest_v1",
            "figure_card_count": 1,
            "figure_cards": [
                {
                    "figure_id": "main_tm_delta_comparison",
                    "figure_path": str(project_dir / "figures" / "main_tm_delta_comparison.png"),
                    "figure_type": "main",
                    "allowed_locations": ["experiments"],
                    "allowed_claim_ids": ["claim_core_1", "claim_support_1"],
                    "data_source_ids": ["final_metric_1", "ablation_metric_1"],
                    "review_status": "approved_main",
                }
            ],
        },
    )
    _write_json(
        writeup_inputs_dir / "core_brief.json",
        {
            "paper_title": "Route Test Paper",
            "goal": "Route goal",
            "domain": "protein_structure",
            "paper_facing_hypothesis": "Retrieval improves the controlled baseline.",
            "key_findings": ["Finding one", "Finding two", "Finding three", "Finding four"],
            "ranked_numeric_metrics": [
                {
                    "metric_name": "rmsd",
                    "metric_value": 1.1,
                    "effect_direction": "down",
                }
            ],
            "main_claim_summaries": [
                {
                    "claim_id": "claim_core_1",
                    "section": "experiments",
                    "summary": "Main result claim.",
                }
            ],
            "main_artifact_summaries": [
                {
                    "artifact_id": "main_tm_delta_comparison",
                    "placement": "experiments",
                    "summary": "Main figure summary.",
                }
            ],
        },
    )
    _write_json(writeup_inputs_dir / "shared_context.json", {"paper_title": "Route Test Paper"})
    _write_json(writeup_inputs_dir / "section_briefs.json", {"sections": {}})
    _write_json(writeup_inputs_dir / "appendix_support.json", {"appendix_repro_summary": []})
    _write_json(writeup_inputs_dir / "appendix_brief.json", {"appendix": []})
    _write_json(writeup_inputs_dir / "reflection_brief.json", {"paper_title": "Route Test Paper"})
    section_inputs: dict[str, str] = {}
    section_input_entries: dict[str, dict] = {}
    for section_id in route_module.SIX_SECTION_ORDER:
        section_path = sections_dir / f"{section_id}.json"
        _write_json(
            section_path,
            {
                "section_id": section_id,
                "claim_refs": [],
                "evidence_refs": [],
                "figure_refs": [],
                "citation_requirements": [],
                "limitations_refs": [],
                "appendix_refs": [],
                "budget_hint": "Keep this section concise.",
                "notes": [f"{section_id} notes"],
            },
        )
        relative_path = f"sections/{section_id}.json"
        section_inputs[section_id] = relative_path
        section_input_entries[section_id] = route_module._path_hash_entry(section_path)
    artifact_entries = {
        "shared_context_json": route_module._path_hash_entry(
            writeup_inputs_dir / "shared_context.json"
        ),
        "appendix_support_json": route_module._path_hash_entry(
            writeup_inputs_dir / "appendix_support.json"
        ),
        "core_brief_json": route_module._path_hash_entry(
            writeup_inputs_dir / "core_brief.json"
        ),
        "section_briefs_json": route_module._path_hash_entry(
            writeup_inputs_dir / "section_briefs.json"
        ),
        "appendix_brief_json": route_module._path_hash_entry(
            writeup_inputs_dir / "appendix_brief.json"
        ),
        "reflection_brief_json": route_module._path_hash_entry(
            writeup_inputs_dir / "reflection_brief.json"
        ),
        "research_packet_json": route_module._path_hash_entry(
            project_dir / "research_packet.json"
        ),
        "evidence_ledger_json": route_module._path_hash_entry(
            project_dir / "evidence_ledger.json"
        ),
        "claim_graph_json": route_module._path_hash_entry(
            project_dir / "claim_graph.json"
        ),
        "artifact_plan_json": route_module._path_hash_entry(
            project_dir / "artifact_plan.json"
        ),
        "provenance_map_json": route_module._path_hash_entry(
            project_dir / "provenance_map.json"
        ),
        "citation_candidates_json": route_module._path_hash_entry(
            project_dir / "citation_candidates.json"
        ),
        "evidence_priority_seed_json": route_module._path_hash_entry(
            project_dir / "evidence_priority_seed.json"
        ),
        "citation_intent_seed_json": route_module._path_hash_entry(
            project_dir / "citation_intent_seed.json"
        ),
        "figure_cards_manifest_json": route_module._path_hash_entry(
            figure_cards_dir / "manifest.json"
        ),
        "figure_review_json": route_module._path_hash_entry(
            project_dir / "figure_review.json"
        ),
        "figure_manifest_json": route_module._path_hash_entry(
            project_dir / "figure_manifest.json"
        ),
    }
    _write_json(
        writeup_inputs_dir / "manifest.json",
        {
            "schema_version": "multimodal_writeup_inputs_manifest_v1",
            "six_section_order": list(route_module.SIX_SECTION_ORDER),
            "section_inputs": section_inputs,
            "section_input_entries": section_input_entries,
            "approved_main_figures": ["main_tm_delta_comparison.png"],
            "approved_appendix_figures": ["appendix_training_loss.png"],
            "main_text_page_target": 8,
            "main_text_page_policy": "exact",
            "max_main_figures": 3,
            "max_appendix_figures": 4,
            "artifact_entries": artifact_entries,
            "source_manifest_sha256": "seed-source-manifest-sha",
        },
    )
    _write_json(
        project_dir / "multimodal_project_manifest.json",
        {
            "format": "local_multimodal_paper_project.v1",
            "experiment_id": "exp-route-snapshot",
            "rendered_main_figure_names": ["main_tm_delta_comparison.png"],
            "rendered_appendix_figure_names": ["appendix_training_loss.png"],
            "package_build": {
                "core_artifacts": {
                    "writeup_inputs_manifest_json": route_module._path_hash_entry(
                        writeup_inputs_dir / "manifest.json",
                        relative_to=project_dir,
                    ),
                    "research_packet_json": route_module._path_hash_entry(
                        project_dir / "research_packet.json",
                        relative_to=project_dir,
                    ),
                    "evidence_ledger_json": route_module._path_hash_entry(
                        project_dir / "evidence_ledger.json",
                        relative_to=project_dir,
                    ),
                    "claim_graph_json": route_module._path_hash_entry(
                        project_dir / "claim_graph.json",
                        relative_to=project_dir,
                    ),
                    "artifact_plan_json": route_module._path_hash_entry(
                        project_dir / "artifact_plan.json",
                        relative_to=project_dir,
                    ),
                    "paper_figure_data_json": route_module._path_hash_entry(
                        project_dir / "paper_figure_data.json",
                        relative_to=project_dir,
                    ),
                    "figure_manifest_json": route_module._path_hash_entry(
                        project_dir / "figure_manifest.json",
                        relative_to=project_dir,
                    ),
                    "figure_review_json": route_module._path_hash_entry(
                        project_dir / "figure_review.json",
                        relative_to=project_dir,
                    ),
                    "citation_candidates_json": route_module._path_hash_entry(
                        project_dir / "citation_candidates.json",
                        relative_to=project_dir,
                    ),
                }
            },
        },
    )


def _materialize_projection_and_plan(project_dir: Path) -> dict:
    projection = route_module._materialize_projection_artifacts(project_dir)
    route_module._write_fallback_paper_plan(project_dir=project_dir, projection=projection)
    return projection


def _build_recovered_writer_payload(
    *,
    container_package_root: str = "/workspace/project/package",
    paper_ready: bool = True,
    remaining_risks: list[str] | None = None,
) -> dict:
    return {
        "schema_version": "paper_codex_writer_output_v2",
        "route_name": "codex_skills",
        "status": "completed",
        "summary": "Recovered writer output from docker event stream.",
        "paper_output_path": f"{container_package_root}/paper_codex.md",
        "notes_output_path": (
            f"{container_package_root}/codex_route/draft/paper_improvement_notes.md"
        ),
        "paper_markdown": (
            "# Route Test Paper\n\n"
            "## Abstract\nMain result.\n\n"
            "## Introduction\nContext.\n\n"
            "## Related Work\nPrior work.\n\n"
            "## Methodology\nMethod.\n\n"
            "## Experiments\nEvidence.\n\n"
            "## Conclusion\nTakeaway.\n"
        ),
        "improvement_notes_markdown": "- recovered from stream",
        "claim_policy": [
            {
                "claim_id": "claim_core_1",
                "section_id": "experiments",
                "policy": "use",
                "rationale": "Main claim",
                "supporting_evidence_ids": ["final_metric_1"],
                "counter_evidence_ids": [],
            }
        ],
        "section_tasks": [
            {
                "section_id": section_id,
                "goal": f"Write {section_id}",
                "claim_ids": ["claim_core_1"] if section_id == "experiments" else [],
                "evidence_ids": ["final_metric_1"] if section_id == "experiments" else [],
                "citation_intent_ids": [],
                "figure_ids": ["main_tm_delta_comparison"] if section_id == "experiments" else [],
                "notes": "",
            }
            for section_id in route_module.SIX_SECTION_ORDER
        ],
        "updated_files": [
            f"{container_package_root}/paper_codex.md",
            f"{container_package_root}/codex_route/draft/paper_improvement_notes.md",
        ],
        "evidence_sources_used": ["claim_graph.json"],
        "remaining_risks": list(remaining_risks or []),
        "paper_ready": bool(paper_ready),
        "revision_response": {
            "resolved_issue_ids": [],
            "remaining_issue_ids": [],
        },
    }


def test_writer_workspace_copies_paper_stage_and_repo_local_skills():
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    _build_minimal_route_project(project_dir)
    _materialize_projection_and_plan(project_dir)

    writer_workspace = route_module._build_writer_workspace_copy(project_dir)

    copied_project_paths = set(writer_workspace["copied_project_relative_paths"])
    copied_repo_paths = set(writer_workspace["copied_repo_relative_paths"])

    assert "paper_stage" in copied_project_paths
    assert "provenance_map.json" in copied_project_paths
    assert "resources/codex_schemas/paper_codex_planner_output_schema.json" in copied_repo_paths
    assert "resources/codex_schemas/paper_codex_writer_output_schema.json" in copied_repo_paths
    assert "codex_skills/ai4s-paper-core/SKILL.md" in copied_repo_paths
    assert "codex_skills/ai4s-paper-planner/SKILL.md" in copied_repo_paths
    assert "codex_skills/ai4s-paper-writer/SKILL.md" in copied_repo_paths
    assert writer_workspace["external_writer_skill_sources"] == []


def test_planner_and_writer_prompts_reference_role_bundles_and_repo_local_skills():
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    _build_minimal_route_project(project_dir)
    projection = _materialize_projection_and_plan(project_dir)

    planner_bundle = route_module._planner_input_bundle_payload(
        project_dir=project_dir,
        projection=projection,
    )
    reference_profile_path = Path(projection["stage_paths"]["reference_layout_profile_path"])
    reference_profile = json.loads(reference_profile_path.read_text(encoding="utf-8"))
    planner_bundle_path = project_dir / "paper_stage" / "bundles" / "planner_input_bundle.json"
    _write_json(planner_bundle_path, planner_bundle)
    planner_prompt = route_module._build_planner_prompt(
        planner_bundle_path=planner_bundle_path,
        output_schema_path=route_module.PLANNER_SCHEMA_PATH.resolve(),
    )

    writer_bundle = route_module._writer_draft_bundle_payload(
        project_dir=project_dir,
        projection=projection,
        output_schema_path=route_module.DEFAULT_SCHEMA_PATH.resolve(),
    )
    writer_bundle_path = project_dir / "paper_stage" / "bundles" / "writer_draft_bundle.json"
    _write_json(writer_bundle_path, writer_bundle)
    writer_prompt = route_module._build_prompt(
        route_inputs_path=writer_bundle_path,
        output_schema_path=route_module.DEFAULT_SCHEMA_PATH.resolve(),
    )
    container_path_prompt = route_module._build_prompt(
        route_inputs_path=Path("/workspace/project/package/paper_stage/bundles/writer_draft_bundle.json"),
        output_schema_path=Path("/workspace/project/resources/codex_schemas/paper_codex_writer_output_schema.json"),
        route_inputs_payload=writer_bundle,
    )

    assert "Read the planner input bundle first" in planner_prompt
    assert "Do not draft manuscript prose." in planner_prompt
    assert "ai4s-paper-core" in planner_prompt
    assert "ai4s-paper-planner" in planner_prompt
    assert planner_bundle["reference_layout_profile_path"] in planner_bundle["visible_input_paths"]
    assert reference_profile["schema_version"] == route_module.REFERENCE_LAYOUT_PROFILE_SCHEMA_VERSION

    assert "Read the writer bundle first" in writer_prompt
    assert "Subflow purpose" in writer_prompt
    assert "Primary inputs are the frozen paper plan, compact paper context, the seed draft" in writer_prompt
    assert "Each section packet already includes the scoped claim, evidence, citation, and figure rows needed for that section." in writer_prompt
    assert "claim_graph.json" not in writer_prompt
    assert "figure_inventory.json" not in writer_prompt
    assert "citation_index.json" not in writer_prompt
    assert "Required outputs are `paper_markdown`" in writer_prompt
    assert "Use the frozen paper plan" in writer_prompt
    assert "Hard main-text page requirement" in writer_prompt
    assert "exactly 8 pages" in writer_prompt
    assert "Do not satisfy the page target by padding" in writer_prompt
    assert "revision_response" in writer_prompt
    assert "ai4s-paper-core" in writer_prompt
    assert "ai4s-paper-writer" in writer_prompt
    assert "Set `paper_ready=true`" in writer_prompt
    assert "Do not set `paper_ready=false` only because page budget" in writer_prompt
    assert "ml-paper-writing" not in writer_prompt
    assert "nature-polishing" not in writer_prompt
    assert "writing-anti-ai" not in writer_prompt
    assert "Hard main-text page requirement" in container_path_prompt
    assert "exactly 8 pages" in container_path_prompt


def test_route_input_snapshot_records_planner_and_writer_hashes():
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    _build_minimal_route_project(project_dir)
    projection = _materialize_projection_and_plan(project_dir)

    writer_workspace = route_module._build_writer_workspace_copy(project_dir)
    workspace_root = Path(writer_workspace["workspace_root"]).resolve()
    workspace_package_dir = Path(writer_workspace["workspace_package_dir"]).resolve()
    planner_bundle = route_module._planner_input_bundle_payload(
        project_dir=workspace_package_dir,
        projection=route_module._materialize_projection_artifacts(workspace_package_dir),
    )
    route_bundle = route_module._writer_draft_bundle_payload(
        project_dir=workspace_package_dir,
        projection=route_module._materialize_projection_artifacts(workspace_package_dir),
        output_schema_path=Path(writer_workspace["workspace_output_schema_path"]).resolve(),
    )
    route_inputs_path = Path(writer_workspace["workspace_route_inputs_path"]).resolve()
    _write_json(route_inputs_path, route_bundle)

    planner_prompt = route_module._build_planner_prompt(
        planner_bundle_path=Path(writer_workspace["workspace_planner_bundle_path"]).resolve(),
        output_schema_path=Path(writer_workspace["workspace_planner_output_schema_path"]).resolve(),
    )
    writer_prompt = route_module._build_prompt(
        route_inputs_path=route_inputs_path,
        output_schema_path=Path(writer_workspace["workspace_output_schema_path"]).resolve(),
    )
    snapshot = route_module._build_route_input_snapshot(
        workspace_root=workspace_root,
        project_dir=workspace_package_dir,
        workspace_manifest=writer_workspace,
        route_inputs=route_bundle,
        route_inputs_path=route_inputs_path,
        planner_prompt_text=planner_prompt,
        prompt_text=writer_prompt,
        planner_output_schema_path=Path(writer_workspace["workspace_planner_output_schema_path"]).resolve(),
        output_schema_path=Path(writer_workspace["workspace_output_schema_path"]).resolve(),
        core_skill_path=Path(writer_workspace["workspace_core_skill_path"]).resolve(),
        planner_skill_path=Path(writer_workspace["workspace_planner_skill_path"]).resolve(),
        writer_skill_path=Path(writer_workspace["workspace_writer_skill_path"]).resolve(),
        writer_skill_paths=[
            Path(str(path)).resolve()
            for path in writer_workspace["workspace_writer_skill_paths"]
        ],
        codex_binary="codex",
        model="gpt-test",
        timeout_seconds=900,
        sandbox="workspace-write",
        dry_run=True,
        reviewer_prompt_text="pdf reviewer prompt",
    )

    assert snapshot["planner_prompt_hash"] == route_module._sha256_text(planner_prompt)
    assert snapshot["writer_prompt_hash"] == route_module._sha256_text(writer_prompt)
    assert snapshot["content_review_exhaustion_policy"] == "allow_downstream"
    assert (
        snapshot["promotion_policy"]
        == "selected_route_output_promotes_to_active_markdown"
    )
    assert snapshot["patch_budget"]["max_patch_rounds"] == route_module.MAX_PATCH_ROUNDS
    assert (
        snapshot["package_artifact_hashes"]["package/writeup_inputs/manifest.json"][
            "exists"
        ]
        is True
    )
    assert snapshot["schema_hashes"]["resources/codex_schemas/paper_codex_planner_output_schema.json"]["exists"] is True
    assert snapshot["skill_hashes"]["codex_skills/ai4s-paper-core/SKILL.md"]["exists"] is True
    assert snapshot["skill_hashes"]["codex_skills/ai4s-paper-planner/SKILL.md"]["exists"] is True
    assert snapshot["skill_hashes"]["codex_skills/ai4s-paper-writer/SKILL.md"]["exists"] is True


def test_writer_output_ready_for_downstream_review_requires_writer_contract_success():
    assert route_module._writer_output_ready_for_downstream_review(
        parsed_output={
            "status": "completed",
            "paper_ready": True,
            "paper_markdown": "# Draft\n",
        },
        writer_contract={"success": False},
    ) is False


def test_validate_writeup_inputs_manifest_requires_section_contract_keys():
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    _build_minimal_route_project(project_dir)

    experiments_path = project_dir / "writeup_inputs" / "sections" / "experiments.json"
    payload = json.loads(experiments_path.read_text(encoding="utf-8"))
    payload.pop("budget_hint", None)
    _write_json(experiments_path, payload)
    manifest_path = project_dir / "writeup_inputs" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["section_input_entries"]["experiments"] = route_module._path_hash_entry(
        experiments_path
    )
    _write_json(manifest_path, manifest)

    validation = route_module._validate_writeup_inputs_manifest(project_dir)

    assert validation["valid"] is False
    assert validation["checks"]["required_section_key_checks"]["experiments"] is False


def test_validate_package_build_core_artifacts_requires_matching_sha():
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    _build_minimal_route_project(project_dir)

    manifest_path = project_dir / "multimodal_project_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["package_build"]["core_artifacts"]["artifact_plan_json"]["sha256"] = (
        "stale-sha"
    )
    _write_json(manifest_path, manifest)

    validation = route_module._validate_package_build_core_artifacts(project_dir)

    assert validation["valid"] is False
    assert (
        validation["checks"]["core_artifact_hash_checks"]["artifact_plan_json"] is False
    )


def test_validate_package_build_core_artifacts_requires_required_key_set():
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    _build_minimal_route_project(project_dir)

    manifest_path = project_dir / "multimodal_project_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["package_build"]["core_artifacts"].pop("artifact_plan_json", None)
    _write_json(manifest_path, manifest)

    validation = route_module._validate_package_build_core_artifacts(project_dir)

    assert validation["valid"] is False
    assert validation["checks"]["required_core_artifact_keys_present"] is False
    assert "artifact_plan_json" in validation["checks"]["missing_required_core_artifact_keys"]


def test_projection_uses_approved_figures_not_rendered_figures():
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    _build_minimal_route_project(project_dir)

    manifest_path = project_dir / "multimodal_project_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["rendered_main_figure_names"] = ["rendered_but_not_approved.png"]
    manifest["rendered_appendix_figure_names"] = ["appendix_rendered_only.png"]
    _write_json(manifest_path, manifest)

    writeup_manifest_path = project_dir / "writeup_inputs" / "manifest.json"
    writeup_manifest = json.loads(writeup_manifest_path.read_text(encoding="utf-8"))
    writeup_manifest["approved_main_figures"] = ["main_tm_delta_comparison.png"]
    writeup_manifest["approved_appendix_figures"] = ["appendix_training_loss.png"]
    _write_json(writeup_manifest_path, writeup_manifest)

    projection = route_module._materialize_projection_artifacts(project_dir)

    assert projection["figure_inventory"]["main_figures"] == [
        "main_tm_delta_comparison.png"
    ]
    assert projection["figure_inventory"]["appendix_figures"] == [
        "appendix_training_loss.png"
    ]


def test_writer_revision_bundle_targets_only_actionable_issue_sections():
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    _build_minimal_route_project(project_dir)
    projection = _materialize_projection_and_plan(project_dir)
    issue_packet_path = (
        projection["stage_paths"]["reviews_dir"] / "content_review_issue_packet.json"
    )
    _write_json(
        issue_packet_path,
        {
            "schema_version": "paper_codex_content_review_issue_packet_v1",
            "route_name": "codex_skills",
            "review_verdict": "revise",
            "summary": "One actionable issue and one stale issue.",
            "issue_count": 2,
            "blocking_issue_count": 0,
            "blocking_issue_ids": [],
            "inspected_artifacts": [],
            "remaining_risks": [],
            "issues": [
                {
                    "issue_id": "content_issue_open_major",
                    "status": "open",
                    "severity": "major",
                    "category": "schema_sync",
                    "title": "Open major issue",
                    "detail": "Still actionable.",
                    "required_action": "remove_sentence",
                    "section_id": "experiments",
                    "sentence_ids": ["experiments_sentence_1"],
                    "page_numbers": [],
                    "claim_ids": [],
                    "evidence_ids": [],
                    "figure_ids": [],
                    "citation_ids": [],
                    "verification_result": "fail",
                },
                {
                    "issue_id": "content_issue_stale",
                    "status": "stale",
                    "severity": "major",
                    "category": "figure_text_mismatch",
                    "title": "Stale issue",
                    "detail": "Grounding already downgraded this.",
                    "required_action": "fix_figure_reference",
                    "section_id": "conclusion",
                    "sentence_ids": ["conclusion_sentence_1"],
                    "page_numbers": [],
                    "claim_ids": [],
                    "evidence_ids": [],
                    "figure_ids": [],
                    "citation_ids": [],
                    "verification_result": "pending",
                },
            ],
        },
    )

    bundle = route_module._writer_revision_bundle_payload(
        project_dir=project_dir,
        projection=projection,
        review_issue_packet_path=issue_packet_path,
        output_schema_path=project_dir / "writer_revision_output_schema.json",
    )

    assert list(bundle["target_section_packet_paths"].keys()) == ["experiments"]
    assert all(
        "conclusion" not in _normalize_path_string(path)
        for path in bundle["target_support_map_paths"]
    )


def test_writer_contract_fails_for_unapproved_figure_id():
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    _build_minimal_route_project(project_dir)
    _write_json(
        project_dir / "figure_cards" / "blocked_main_figure.json",
        {
            "schema_version": "paper_figure_card_v1",
            "figure_id": "blocked_main_figure",
            "figure_path": str(project_dir / "figures" / "blocked_main_figure.png"),
            "figure_type": "main",
            "allowed_locations": ["experiments"],
            "allowed_claim_ids": ["claim_core_1"],
            "data_source_ids": ["final_metric_1"],
            "review_status": "blocked",
        },
    )
    _write_json(
        project_dir / "figure_cards" / "manifest.json",
        {
            "schema_version": "paper_figure_cards_manifest_v1",
            "figure_card_count": 2,
            "main_figure_card_ids": [
                "main_tm_delta_comparison",
                "blocked_main_figure",
            ],
            "appendix_figure_card_ids": [],
            "figure_cards": [
                {
                    "figure_id": "main_tm_delta_comparison",
                    "figure_path": str(project_dir / "figures" / "main_tm_delta_comparison.png"),
                    "figure_type": "main",
                    "allowed_locations": ["experiments"],
                    "allowed_claim_ids": ["claim_core_1", "claim_support_1"],
                    "data_source_ids": ["final_metric_1", "ablation_metric_1"],
                    "review_status": "approved_main",
                },
                {
                    "figure_id": "blocked_main_figure",
                    "figure_path": str(project_dir / "figures" / "blocked_main_figure.png"),
                    "figure_type": "main",
                    "allowed_locations": ["experiments"],
                    "allowed_claim_ids": ["claim_core_1"],
                    "data_source_ids": ["final_metric_1"],
                    "review_status": "blocked",
                },
            ],
        },
    )
    projection = _materialize_projection_and_plan(project_dir)

    writer_bundle = route_module._writer_draft_bundle_payload(
        project_dir=project_dir,
        projection=projection,
        output_schema_path=route_module.DEFAULT_SCHEMA_PATH.resolve(),
    )
    parsed_output = {
        "schema_version": "paper_codex_writer_output_v2",
        "route_name": "codex_skills",
        "status": "completed",
        "summary": "Writer output with unapproved figure reference.",
        "paper_output_path": writer_bundle["paper_output_path"],
        "notes_output_path": writer_bundle["writer_notes_output_path"],
        "paper_markdown": (
            "# Route Test Paper\n\n"
            "## Abstract\nMain result.\n\n"
            "## Introduction\nContext.\n\n"
            "## Related Work\nPrior work.\n\n"
            "## Methodology\nMethod.\n\n"
            "## Experiments\nEvidence.\n\n"
            "## Conclusion\nTakeaway.\n"
        ),
        "improvement_notes_markdown": "- tightened wording",
        "claim_policy": [],
        "section_tasks": [
            {
                "section_id": section_id,
                "goal": f"Write {section_id}",
                "claim_ids": ["claim_core_1"] if section_id == "experiments" else [],
                "evidence_ids": ["final_metric_1"] if section_id == "experiments" else [],
                "citation_intent_ids": [],
                "figure_ids": ["blocked_main_figure"] if section_id == "experiments" else [],
                "notes": "",
            }
            for section_id in route_module.SIX_SECTION_ORDER
        ],
        "updated_files": [writer_bundle["paper_output_path"]],
        "evidence_sources_used": ["claim_graph.json"],
        "remaining_risks": [],
        "paper_ready": True,
        "revision_response": {
            "resolved_issue_ids": [],
            "remaining_issue_ids": [],
        },
    }

    result = route_module._materialize_writer_outputs(
        project_dir=project_dir,
        route_inputs=writer_bundle,
        parsed_output=parsed_output,
    )

    assert result["success"] is False
    assert "blocked_main_figure" in result["unknown_ids"]["figures"]


def test_materialize_writer_outputs_persists_revision_response():
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    _build_minimal_route_project(project_dir)
    projection = _materialize_projection_and_plan(project_dir)

    writer_bundle = route_module._writer_draft_bundle_payload(
        project_dir=project_dir,
        projection=projection,
        output_schema_path=route_module.DEFAULT_SCHEMA_PATH.resolve(),
    )
    parsed_output = {
        "schema_version": "paper_codex_writer_output_v2",
        "route_name": "codex_skills",
        "status": "completed",
        "summary": "Writer output for revision-response persistence.",
        "paper_output_path": writer_bundle["paper_output_path"],
        "notes_output_path": writer_bundle["writer_notes_output_path"],
        "paper_markdown": (
            "# Route Test Paper\n\n"
            "## Abstract\nMain result.\n\n"
            "## Introduction\nContext.\n\n"
            "## Related Work\nPrior work.\n\n"
            "## Methodology\nMethod.\n\n"
            "## Experiments\nEvidence.\n\n"
            "## Conclusion\nTakeaway.\n"
        ),
        "improvement_notes_markdown": "- tightened wording",
        "claim_policy": [
            {
                "claim_id": "claim_core_1",
                "section_id": "experiments",
                "policy": "use",
                "rationale": "Main claim",
                "supporting_evidence_ids": ["final_metric_1"],
                "counter_evidence_ids": [],
            }
        ],
        "section_tasks": [
            {
                "section_id": section_id,
                "goal": f"Write {section_id}",
                "claim_ids": ["claim_core_1"] if section_id == "experiments" else [],
                "evidence_ids": ["final_metric_1"] if section_id == "experiments" else [],
                "citation_intent_ids": [],
                "figure_ids": [],
                "notes": "",
            }
            for section_id in route_module.SIX_SECTION_ORDER
        ],
        "updated_files": [writer_bundle["paper_output_path"], writer_bundle["writer_notes_output_path"]],
        "evidence_sources_used": ["claim_graph.json"],
        "remaining_risks": [],
        "paper_ready": True,
        "revision_response": {
            "resolved_issue_ids": ["issue_1"],
            "remaining_issue_ids": [],
        },
    }

    result = route_module._materialize_writer_outputs(
        project_dir=project_dir,
        route_inputs=writer_bundle,
        parsed_output=parsed_output,
    )

    revision_response_path = Path(writer_bundle["revision_response_output_path"]).resolve()
    assert result["success"] is True
    assert revision_response_path.exists()
    revision_response = json.loads(revision_response_path.read_text(encoding="utf-8"))
    assert revision_response["schema_version"] == "paper_stage_revision_response_v1"
    assert revision_response["resolved_issue_ids"] == ["issue_1"]


def test_materialize_writer_outputs_cleans_content_review_blockers():
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    _build_minimal_route_project(project_dir)
    evidence_ledger_path = project_dir / "evidence_ledger.json"
    evidence_ledger = json.loads(evidence_ledger_path.read_text(encoding="utf-8"))
    evidence_ledger["evidence_rows"].append(
        {
            "evidence_id": "final_metric_6",
            "recommended_usage": "appendix",
            "source_section": "appendix",
            "summary": "Appendix-only metric that must not route through main text.",
        }
    )
    _write_json(evidence_ledger_path, evidence_ledger)
    evidence_priority_seed_path = project_dir / "evidence_priority_seed.json"
    evidence_priority_seed = json.loads(
        evidence_priority_seed_path.read_text(encoding="utf-8")
    )
    evidence_priority_seed["appendix_only"].append(
        {
            "evidence_id": "final_metric_6",
            "claim_ids": ["claim_core_1"],
            "recommended_usage": "appendix",
            "source_section": "appendix",
            "reason": "Appendix-only metric from the paper plan.",
        }
    )
    _write_json(evidence_priority_seed_path, evidence_priority_seed)
    _write_json(
        project_dir / "figure_cards" / "manifest.json",
        {
            "schema_version": "paper_figure_cards_manifest_v1",
            "figure_card_count": 2,
            "figure_cards": [
                {
                    "figure_id": "main_tm_delta_comparison",
                    "figure_path": str(project_dir / "figures" / "main_tm_delta_comparison.png"),
                    "figure_type": "main",
                    "allowed_locations": ["experiments"],
                    "allowed_claim_ids": ["claim_core_1"],
                    "data_source_ids": ["final_metric_1"],
                    "review_status": "approved_main",
                },
                {
                    "figure_id": "main_result_table",
                    "figure_path": str(project_dir / "figures" / "main_result_table.png"),
                    "figure_type": "main_result_table",
                    "allowed_locations": ["experiments"],
                    "allowed_claim_ids": ["claim_core_1"],
                    "data_source_ids": ["final_metric_1"],
                    "review_status": "approved_main",
                },
            ],
        },
    )
    writeup_manifest_path = project_dir / "writeup_inputs" / "manifest.json"
    writeup_manifest = json.loads(writeup_manifest_path.read_text(encoding="utf-8"))
    writeup_manifest["approved_main_figures"] = [
        "main_tm_delta_comparison.png",
        "main_result_table.png",
    ]
    _write_json(writeup_manifest_path, writeup_manifest)
    manifest_path = project_dir / "multimodal_project_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["package_build"]["core_artifacts"]["writeup_inputs_manifest_json"] = (
        route_module._path_hash_entry(
            project_dir / "writeup_inputs" / "manifest.json",
            relative_to=project_dir,
        )
    )
    manifest["package_build"]["core_artifacts"]["evidence_ledger_json"] = (
        route_module._path_hash_entry(
            project_dir / "evidence_ledger.json",
            relative_to=project_dir,
        )
    )
    _write_json(manifest_path, manifest)
    projection = _materialize_projection_and_plan(project_dir)
    plan_path = Path(route_module.build_paper_stage_paths(project_dir)["paper_plan_path"])
    _write_json(
        plan_path,
        {
            "schema_version": "paper_stage_paper_plan_v1",
            "evidence_allocation": [
                {
                    "evidence_id": "final_metric_1",
                    "section_id": "experiments",
                    "usage": "main",
                },
                {
                    "evidence_id": "final_metric_6",
                    "section_id": "appendix",
                    "usage": "appendix",
                },
            ],
            "figure_requirements": [
                {
                    "section_id": "experiments",
                    "required_figure_ids": [
                        "main_tm_delta_comparison",
                        "main_result_table",
                    ],
                }
            ],
            "blocked_items": [
                "Block dataset-specific benefit claims for CASP14 or multiscale retrieval until the conflicting signals are resolved."
            ],
        },
    )

    writer_bundle = route_module._writer_draft_bundle_payload(
        project_dir=project_dir,
        projection=projection,
        output_schema_path=route_module.DEFAULT_SCHEMA_PATH.resolve(),
    )
    parsed_output = {
        "schema_version": "paper_codex_writer_output_v2",
        "route_name": "codex_skills",
        "status": "completed",
        "summary": "Writer output with known content-review blockers.",
        "paper_output_path": writer_bundle["paper_output_path"],
        "notes_output_path": writer_bundle["writer_notes_output_path"],
        "paper_markdown": (
            "# Route Test Paper\n\n"
            "## Abstract\nMain result uses final metric six only as a draft-side leak.\n\n"
            "## Introduction\nContext.\n\n"
            "## Related Work\nPrior work.\n\n"
            "## Methodology\nMethod.\n\n"
            "## Experiments\n"
            "The TM-score delta comparison and main result table are discussed textually, but without explicit anchors. "
            "The CASP14 multiscale gain was negative and remains part of the conservative evidence.\n\n"
            "A narrow descriptive observation remains worth preserving. "
            "The package notes that the multiscale memory bank is neutral or worse on the fixed primary panel while helping the CASP14 mini-panel. "
            "The multiscale branch was better on CASP14 in this side panel. "
            "We keep this as context rather than as a positive claim because the panel is small and the summary-level signals are not fully reconciled. "
            "We also do not promote the ablation headline as main-text proof.\n\n"
            "## Conclusion\nTakeaway also leaked final metric six before cleanup.\n"
        ),
        "improvement_notes_markdown": "- tested deterministic cleanup",
        "claim_policy": [
            {
                "claim_id": "claim_core_1",
                "section_id": "experiments",
                "policy": "use",
                "rationale": "Main claim",
                "supporting_evidence_ids": ["final_metric_1", "final_metric_6"],
                "counter_evidence_ids": [],
            }
        ],
        "section_tasks": [
            {
                "section_id": section_id,
                "goal": f"Write {section_id}",
                "claim_ids": (
                    ["claim_core_1"]
                    if section_id in {"abstract", "experiments", "conclusion"}
                    else []
                ),
                "evidence_ids": (
                    ["final_metric_1", "final_metric_6"]
                    if section_id in {"abstract", "experiments", "conclusion"}
                    else []
                ),
                "citation_intent_ids": [],
                "figure_ids": (
                    ["main_tm_delta_comparison", "main_result_table"]
                    if section_id == "experiments"
                    else []
                ),
                "notes": "",
            }
            for section_id in route_module.SIX_SECTION_ORDER
        ],
        "updated_files": [writer_bundle["paper_output_path"]],
        "evidence_sources_used": ["claim_graph.json"],
        "remaining_risks": [],
        "paper_ready": True,
        "revision_response": {
            "resolved_issue_ids": [],
            "remaining_issue_ids": [],
        },
    }

    result = route_module._materialize_writer_outputs(
        project_dir=project_dir,
        route_inputs=writer_bundle,
        parsed_output=parsed_output,
    )

    paper_markdown = Path(writer_bundle["paper_output_path"]).read_text(encoding="utf-8")
    claim_policy = json.loads(
        Path(writer_bundle["claim_policy_output_path"]).read_text(encoding="utf-8")
    )
    section_tasks = json.loads(
        Path(writer_bundle["section_tasks_output_path"]).read_text(encoding="utf-8")
    )
    experiments_support_map = json.loads(
        (project_dir / "codex_route" / "draft" / "section_support_maps" / "experiments.json").read_text(
            encoding="utf-8"
        )
    )
    evidence_priority_map = json.loads(
        Path(writer_bundle["evidence_priority_map_output_path"]).read_text(
            encoding="utf-8"
        )
    )

    assert result["success"] is True
    assert "multiscale memory bank" not in paper_markdown
    assert "helping the CASP14" not in paper_markdown
    assert "better on CASP14" not in paper_markdown
    assert "CASP14 multiscale gain was negative" in paper_markdown
    assert r"Figure~\ref{fig:tm-delta}" in paper_markdown
    assert r"Table~\ref{tab:main-results}" in paper_markdown
    assert claim_policy["claims"][0]["supporting_evidence_ids"] == ["final_metric_1"]
    experiments_task = next(
        row for row in section_tasks["sections"] if row["section_id"] == "experiments"
    )
    assert experiments_task["evidence_ids"] == ["final_metric_1"]
    assert experiments_support_map["evidence_used"] == ["final_metric_1"]
    for section_id in ("abstract", "experiments", "conclusion"):
        support_map = json.loads(
            (
                project_dir
                / "codex_route"
                / "draft"
                / "section_support_maps"
                / f"{section_id}.json"
            ).read_text(encoding="utf-8")
        )
        assert "final_metric_6" not in support_map["evidence_used"]
        assert "final_metric_6" not in support_map["covered_sentence_ids_by_evidence"]
    final_metric_6_entry = next(
        row
        for row in evidence_priority_map["entries"]
        if row["evidence_id"] == "final_metric_6"
    )
    assert final_metric_6_entry["priority_bucket"] == "appendix_only"
    assert final_metric_6_entry["planned_section_ids"] == []
    assert final_metric_6_entry["coverage_status"] == "not_planned"


def test_materialize_writer_outputs_repairs_real_multimodal_paper_blockers():
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    _build_minimal_route_project(project_dir)

    evidence_ledger_path = project_dir / "evidence_ledger.json"
    evidence_ledger = json.loads(evidence_ledger_path.read_text(encoding="utf-8"))
    evidence_ledger["evidence_rows"] = [
        {
            "evidence_id": "paired_metric_1",
            "recommended_usage": "main",
            "source_section": "experiments",
            "metric_name": "tm_score_mean",
            "baseline": "esmfold_backbone_only",
            "baseline_value": 0.45227537892201886,
            "model_value": 0.45113698175657735,
            "delta": -0.0011383971654414377,
            "variant": "single_scale_reference",
            "cohort": "casp14 public targets mini panel: Local memory pair bias branch",
            "subset": "casp14_public_targets_mini_panel",
            "component": "local_memory_pair_bias_branch",
        },
        {
            "evidence_id": "paired_metric_2",
            "recommended_usage": "main",
            "source_section": "experiments",
            "metric_name": "tm_score_mean",
            "baseline": "esmfold_backbone_only",
            "baseline_value": 0.5577495527975124,
            "model_value": 0.561940023527376,
            "delta": 0.004190470729863706,
            "variant": "single_scale_reference",
            "cohort": "combined primary and casp14 panels: Local memory pair bias branch",
            "subset": "combined_primary_and_casp14_panels",
            "component": "local_memory_pair_bias_branch",
        },
        {
            "evidence_id": "paired_metric_3",
            "recommended_usage": "main",
            "source_section": "experiments",
            "metric_name": "tm_score_mean",
            "baseline": "esmfold_backbone_only",
            "baseline_value": 0.6632237266730059,
            "model_value": 0.6727430652981747,
            "delta": 0.00951933862516885,
            "variant": "single_scale_reference",
            "cohort": "protein structures time split primary panel: Local memory pair bias branch",
            "subset": "protein_structures_time_split_primary_panel",
            "component": "local_memory_pair_bias_branch",
        },
        {
            "evidence_id": "paired_metric_4",
            "recommended_usage": "main",
            "source_section": "experiments",
            "metric_name": "retrieval_tm_score_mean",
            "baseline": "single_scale_reference",
            "baseline_value": 0.45113698175657735,
            "model_value": 0.45216268239861584,
            "delta": 0.0010257006420384962,
            "variant": "multiscale_exploration",
            "cohort": "casp14 public targets mini panel: Multiscale window bank",
            "subset": "casp14_public_targets_mini_panel",
            "component": "multiscale_window_bank",
        },
    ]
    _write_json(evidence_ledger_path, evidence_ledger)

    _write_json(
        project_dir / "paper_figure_data.json",
        {
            "schema_version": "scientific_plotting_figure_bundle_v1",
            "variant_metric_rows": [
                {
                    "evidence_id": "paired_metric_1",
                    "table_label": "CASP14 mini (pair-bias)",
                    "metric_name": "tm_score_mean",
                    "baseline_value": 0.45227537892201886,
                    "model_value": 0.45113698175657735,
                    "delta": -0.0011383971654414377,
                    "baseline_variant": "esmfold_backbone_only",
                    "model_variant": "single_scale_reference",
                    "component": "local_memory_pair_bias_branch",
                },
                {
                    "evidence_id": "paired_metric_2",
                    "table_label": "Combined (pair-bias)",
                    "metric_name": "tm_score_mean",
                    "baseline_value": 0.5577495527975124,
                    "model_value": 0.561940023527376,
                    "delta": 0.004190470729863706,
                    "baseline_variant": "esmfold_backbone_only",
                    "model_variant": "single_scale_reference",
                    "component": "local_memory_pair_bias_branch",
                },
                {
                    "evidence_id": "paired_metric_3",
                    "table_label": "Primary (pair-bias)",
                    "metric_name": "tm_score_mean",
                    "baseline_value": 0.6632237266730059,
                    "model_value": 0.6727430652981747,
                    "delta": 0.00951933862516885,
                    "baseline_variant": "esmfold_backbone_only",
                    "model_variant": "single_scale_reference",
                    "component": "local_memory_pair_bias_branch",
                },
                {
                    "evidence_id": "paired_metric_4",
                    "table_label": "CASP14 mini (multi)",
                    "metric_name": "retrieval_tm_score_mean",
                    "baseline_value": 0.45113698175657735,
                    "model_value": 0.45216268239861584,
                    "delta": 0.0010257006420384962,
                    "baseline_variant": "single_scale_reference",
                    "model_variant": "multiscale_exploration",
                    "component": "multiscale_window_bank",
                },
            ],
        },
    )

    _write_json(
        project_dir / "figure_cards" / "manifest.json",
        {
            "schema_version": "paper_figure_cards_manifest_v1",
            "figure_card_count": 2,
            "figure_cards": [
                {
                    "figure_id": "main_tm_delta_comparison",
                    "figure_path": str(project_dir / "figures" / "main_tm_delta_comparison.png"),
                    "figure_type": "main",
                    "allowed_locations": ["experiments"],
                    "allowed_claim_ids": ["claim_core_1"],
                    "data_source_ids": ["paired_metric_1", "paired_metric_2", "paired_metric_3", "paired_metric_4"],
                    "review_status": "approved_main",
                },
                {
                    "figure_id": "main_result_table",
                    "figure_path": str(project_dir / "figures" / "main_result_table.png"),
                    "figure_type": "main_result_table",
                    "allowed_locations": ["experiments"],
                    "allowed_claim_ids": ["claim_core_1"],
                    "data_source_ids": ["paired_metric_1", "paired_metric_2", "paired_metric_3", "paired_metric_4"],
                    "review_status": "approved_main",
                },
            ],
        },
    )
    writeup_manifest_path = project_dir / "writeup_inputs" / "manifest.json"
    writeup_manifest = json.loads(writeup_manifest_path.read_text(encoding="utf-8"))
    writeup_manifest["approved_main_figures"] = [
        "main_tm_delta_comparison.png",
        "main_result_table.png",
    ]
    _write_json(writeup_manifest_path, writeup_manifest)
    manifest_path = project_dir / "multimodal_project_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["package_build"]["core_artifacts"]["writeup_inputs_manifest_json"] = (
        route_module._path_hash_entry(
            project_dir / "writeup_inputs" / "manifest.json",
            relative_to=project_dir,
        )
    )
    manifest["package_build"]["core_artifacts"]["evidence_ledger_json"] = (
        route_module._path_hash_entry(
            project_dir / "evidence_ledger.json",
            relative_to=project_dir,
        )
    )
    manifest["package_build"]["core_artifacts"]["paper_figure_data_json"] = (
        route_module._path_hash_entry(
            project_dir / "paper_figure_data.json",
            relative_to=project_dir,
        )
    )
    _write_json(manifest_path, manifest)

    projection = _materialize_projection_and_plan(project_dir)
    plan_path = Path(route_module.build_paper_stage_paths(project_dir)["paper_plan_path"])
    _write_json(
        plan_path,
        {
            "schema_version": "paper_stage_paper_plan_v1",
            "evidence_allocation": [
                {
                    "evidence_id": evidence_id,
                    "section_id": "experiments",
                    "usage": "main",
                }
                for evidence_id in ("paired_metric_1", "paired_metric_2", "paired_metric_3", "paired_metric_4")
            ],
            "figure_requirements": [
                {
                    "section_id": "experiments",
                    "required_figure_ids": [
                        "main_tm_delta_comparison",
                        "main_result_table",
                    ],
                }
            ],
        },
    )

    writer_bundle = route_module._writer_draft_bundle_payload(
        project_dir=project_dir,
        projection=projection,
        output_schema_path=route_module.DEFAULT_SCHEMA_PATH.resolve(),
    )
    parsed_output = {
        "schema_version": "paper_codex_writer_output_v2",
        "route_name": "codex_skills",
        "status": "completed",
        "summary": "Writer output that reproduces the latest multimodal-paper blockers.",
        "paper_output_path": writer_bundle["paper_output_path"],
        "notes_output_path": writer_bundle["writer_notes_output_path"],
        "paper_markdown": (
            "# Route Test Paper\n\n"
            "## Abstract\n"
            "A frozen local-geometric-memory branch is injected into an ESMFold-based backbone only through residual pair-bias conditioning.\n\n"
            "## Introduction\n"
            "The intervention adds a frozen local-geometric-memory branch to an ESMFold-style predictor.\n\n"
            "## Related Work\n"
            "The closest background for this study is the recent wave of high-performing protein structure predictors that raised expectations for what a strong backbone can do once sequence and structural constraints are modeled jointly \\citep{baek2021accurate5cc72c,rosignoli2024anf04c12,thangamalai2025revolutionizing0f4970}. "
            "Those advances make it tempting to evaluate every new auxiliary mechanism by whether it pushes average metrics upward.\n\n"
            "## Methodology\n"
            "The starting point is an ESMFold-based predictor. "
            "The memory itself is constructed under explicit access constraints. "
            "That design reduces the risk that any observed benefit is simply a disguised template lookup. "
            "It also sharpens the scientific interpretation of the experiment: if the branch helps, the gain must come from reusable local geometric regularities rather than from direct target leakage or from global structural retrieval. "
            "The paper should not overstate this control logic as a proof of causal isolation, but it is a central part of the experimental design and a necessary reason the intervention is worth testing. "
            "The retrieved values store local geometric prototypes rather than full atomic coordinates: the reported design references discretized C\\beta--C\\beta distance buckets, relative backbone-direction buckets, and optional three-state secondary-structure labels over the fragment and its local neighborhood.\n\n"
            "## Experiments\n"
            "Figure~\\ref{fig:tm-delta} and Table~\\ref{tab:main-results} anchor this negative-result reading by showing the scoped paired comparisons that bear directly on the main claim.\n\n"
            "The primary result is negative or mixed. The controlled evaluation does not support a robust advantage over simpler baselines. "
            "That conclusion is anchored first in the paired summaries that serve as the main evidence for the core claim. "
            "The available paired TM-score means are 0.4511, 0.5619, and 0.6727, with an additional paired retrieval-side mean of 0.4522. "
            "Taken together, these summaries are heterogeneous rather than uniformly favorable to the retrieval-augmented branch, so they are not strong enough to justify a headline improvement claim.\n\n"
            "Figure 1 and Table 1 are important because they keep the argument tied to the main paired summaries rather than to a reconstructed story about every experimental stage. "
            "The paired comparison reports four summaries with values 0.4511, 0.5619, 0.6727, and 0.4522, and these are exactly the kinds of compact comparisons that should decide the main-text claim.\n\n"
            "**Table 1.** Scoped paired-summary statistics used in the main-text interpretation (`main_result_table`).\n\n"
            "| Visible summary | Value | Main-text use |\n"
            "| --- | ---: | --- |\n"
            "| Paired TM-score mean 1 | 0.4511 | Anonymous comparator |\n"
            "| Paired TM-score mean 2 | 0.5619 | Anonymous comparator |\n"
            "| Paired TM-score mean 3 | 0.6727 | Anonymous comparator |\n"
            "| Paired retrieval-side mean | 0.4522 | Anonymous comparator |\n\n"
            "## Conclusion\n"
            "The current manuscript enriches an ESMFold-based backbone with a frozen local-geometric-memory branch.\n"
        ),
        "improvement_notes_markdown": "- regression coverage for current blockers",
        "claim_policy": [
            {
                "claim_id": "claim_core_1",
                "section_id": "experiments",
                "policy": "use",
                "rationale": "Main claim",
                "supporting_evidence_ids": ["paired_metric_1", "paired_metric_2", "paired_metric_3", "paired_metric_4"],
                "counter_evidence_ids": [],
            }
        ],
        "section_tasks": [
            {
                "section_id": section_id,
                "goal": f"Write {section_id}",
                "claim_ids": ["claim_core_1"] if section_id == "experiments" else [],
                "evidence_ids": (
                    ["paired_metric_1", "paired_metric_2", "paired_metric_3", "paired_metric_4"]
                    if section_id == "experiments"
                    else []
                ),
                "citation_intent_ids": [],
                "figure_ids": (
                    ["main_tm_delta_comparison", "main_result_table"]
                    if section_id == "experiments"
                    else []
                ),
                "notes": "",
            }
            for section_id in route_module.SIX_SECTION_ORDER
        ],
        "updated_files": [writer_bundle["paper_output_path"]],
        "evidence_sources_used": ["evidence_ledger.json"],
        "remaining_risks": [],
        "paper_ready": True,
        "revision_response": {
            "resolved_issue_ids": ["CR-001", "CR-002", "CR-003"],
            "remaining_issue_ids": [],
        },
    }

    result = route_module._materialize_writer_outputs(
        project_dir=project_dir,
        route_inputs=writer_bundle,
        parsed_output=parsed_output,
    )

    paper_markdown = Path(writer_bundle["paper_output_path"]).read_text(encoding="utf-8")

    assert result["success"] is True
    assert "\x03" not in paper_markdown
    assert "C\\beta" not in paper_markdown
    assert "C$\\beta$" not in paper_markdown
    assert "gain must come from reusable local geometric regularities" not in paper_markdown
    assert "risk-reduction evidence rather than as standalone causal identification" in paper_markdown
    assert "half-window or full-window overlap depending on the scale" not in paper_markdown
    assert "orientation bins" not in paper_markdown
    assert "secondary-structure labels" not in paper_markdown
    assert "compact local geometric summaries rather than full atomic coordinates or richer template-like structural records" in paper_markdown
    assert "ESMFold-based" not in paper_markdown
    assert "ESMFold-style" not in paper_markdown
    assert "The available paired TM-score means are" not in paper_markdown
    assert "The paired comparison reports four summaries" not in paper_markdown
    assert "0.4522" not in paper_markdown
    assert "The strongest evidence in the bundle shows" not in paper_markdown
    assert paper_markdown.count("**Table 1.**") == 1
    assert "broader post-AlphaFold analyses" in paper_markdown
    assert "recent wave of high-performing protein structure predictors" not in paper_markdown
    assert (
        paper_markdown.count(
            "These named paired comparators make clear why the evidence is mixed rather than uniformly favorable."
        )
        == 1
    )
    assert "| Panel | Metric | Comparator | Baseline | Variant | Model | Delta |" in paper_markdown
    assert "| CASP14 mini (pair-bias) | TM-score | Backbone-only baseline | 0.4523 | Pair-bias branch | 0.4511 | -0.0011 |" in paper_markdown
    assert "| CASP14 mini (multi) | Retrieval TM-score | Single-scale reference | 0.4511 | Multiscale window bank | 0.4522 | +0.0010 |" not in paper_markdown


def test_writer_materialization_round_trips_clean_markdown_through_route_compile(
    monkeypatch,
):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    _build_minimal_route_project(project_dir)
    projection = _materialize_projection_and_plan(project_dir)

    writer_bundle = route_module._writer_draft_bundle_payload(
        project_dir=project_dir,
        projection=projection,
        output_schema_path=route_module.DEFAULT_SCHEMA_PATH.resolve(),
    )
    parsed_output = {
        "schema_version": "paper_codex_writer_output_v2",
        "route_name": "codex_skills",
        "status": "completed",
        "summary": "Writer output for control-character route compile regression.",
        "paper_output_path": writer_bundle["paper_output_path"],
        "notes_output_path": writer_bundle["writer_notes_output_path"],
        "paper_markdown": (
            "# Route Test Paper\n\n"
            "## Abstract\nMain result.\n\n"
            "## Introduction\nContext.\n\n"
            "## Related Work\nPrior work.\n\n"
            "## Methodology\nThe stored representation includes discretized C\\beta--C\\beta distance bins while DEL\x7f and C1\x85 controls must also be scrubbed.\n\n"
            "## Experiments\nEvidence.\n\n"
            "## Conclusion\nTakeaway.\n"
        ),
        "improvement_notes_markdown": "- route compile regression",
        "claim_policy": [
            {
                "claim_id": "claim_core_1",
                "section_id": "experiments",
                "policy": "use",
                "rationale": "Main claim",
                "supporting_evidence_ids": ["final_metric_1"],
                "counter_evidence_ids": [],
            }
        ],
        "section_tasks": [
            {
                "section_id": section_id,
                "goal": f"Write {section_id}",
                "claim_ids": ["claim_core_1"] if section_id == "experiments" else [],
                "evidence_ids": ["final_metric_1"] if section_id == "experiments" else [],
                "citation_intent_ids": [],
                "figure_ids": [],
                "notes": "",
            }
            for section_id in route_module.SIX_SECTION_ORDER
        ],
        "updated_files": [writer_bundle["paper_output_path"]],
        "evidence_sources_used": ["evidence_ledger.json"],
        "remaining_risks": [],
        "paper_ready": True,
        "revision_response": {
            "resolved_issue_ids": [],
            "remaining_issue_ids": [],
        },
    }

    materialized = route_module._materialize_writer_outputs(
        project_dir=project_dir,
        route_inputs=writer_bundle,
        parsed_output=parsed_output,
    )
    assert materialized["success"] is True

    promotion = codex_route_module._promote_enhanced_paper(
        project_dir,
        Path(materialized["paper_output_path"]).resolve(),
    )
    assert promotion["promoted"] is True

    compile_inputs: list[str] = []

    def _fake_compile(*, project_dir):
        compile_inputs.append(
            Path(project_dir).joinpath("paper.md").read_text(encoding="utf-8")
        )
        return {"success": True}

    monkeypatch.setattr(
        codex_route_module,
        "run_multimodal_pdf_generation",
        _fake_compile,
    )

    compile_result = codex_route_module._run_route_compile_preserving_existing_markdown(
        project_dir=project_dir
    )

    assert compile_result["success"] is True
    assert len(compile_inputs) == 1
    assert "\x03" not in compile_inputs[0]
    assert "\x7f" not in compile_inputs[0]
    assert "\x85" not in compile_inputs[0]
    assert "C\\beta" not in compile_inputs[0]


def test_replace_experiments_main_result_paragraph_removes_stale_four_summary_paragraph_after_anchor():
    experiments_text = (
        "Across the paired backbone comparisons, stale summary.\n\n"
        "Figure~\\ref{fig:tm-delta} and Table~\\ref{tab:main-results} anchor this negative-result reading.\n\n"
        "Figure 1 and Table 1 are important because they keep the argument tied to the main paired summaries rather than to a reconstructed story about every experimental stage. "
        "The paired comparison reports four summaries with values 0.4511, 0.5619, 0.6727, and 0.4522, and these are exactly the kinds of compact comparisons that should decide the main-text claim."
    )
    paired_rows = [
        {
            "evidence_id": "paired_metric_1",
            "table_label": "CASP14 mini (pair-bias)",
            "metric_name": "tm_score_mean",
            "baseline_value": 0.4523,
            "model_value": 0.4511,
            "delta": -0.0011,
            "baseline_variant": "esmfold_backbone_only",
            "model_variant": "single_scale_reference",
            "component": "local_memory_pair_bias_branch",
        },
        {
            "evidence_id": "paired_metric_2",
            "table_label": "Combined (pair-bias)",
            "metric_name": "tm_score_mean",
            "baseline_value": 0.5577,
            "model_value": 0.5619,
            "delta": 0.0042,
            "baseline_variant": "esmfold_backbone_only",
            "model_variant": "single_scale_reference",
            "component": "local_memory_pair_bias_branch",
        },
        {
            "evidence_id": "paired_metric_3",
            "table_label": "Primary (pair-bias)",
            "metric_name": "tm_score_mean",
            "baseline_value": 0.6632,
            "model_value": 0.6727,
            "delta": 0.0095,
            "baseline_variant": "esmfold_backbone_only",
            "model_variant": "single_scale_reference",
            "component": "local_memory_pair_bias_branch",
        },
    ]

    rewritten = route_module._replace_experiments_main_result_paragraph(
        experiments_text,
        paired_rows=paired_rows,
    )

    assert "The paired comparison reports four summaries" not in rewritten
    assert "0.4522" not in rewritten
    assert rewritten.count("Across the paired backbone comparisons,") == 1


def test_route_main_dry_run_writes_planner_and_writer_artifacts():
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    _build_minimal_route_project(project_dir)

    status_path = project_dir / "codex_route" / "reports" / "paper_codex_route_status.json"
    completed = subprocess.run(
        [
            sys.executable,
            str(Path(route_module.__file__).resolve()),
            "--project-dir",
            str(project_dir),
            "--status-path",
            str(status_path),
            "--execution-backend",
            "docker",
            "--dry-run",
        ],
        cwd=str(Path.cwd()),
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    status_payload = json.loads(status_path.read_text(encoding="utf-8"))
    planner_bundle_path = Path(status_payload["planner_bundle_path"])
    planner_bundle = json.loads(planner_bundle_path.read_text(encoding="utf-8"))
    workspace_package_dir = Path(
        status_payload["workspace_copy"]["workspace_package_dir"]
    ).resolve()
    workspace_planner_bundle_path = (
        workspace_package_dir / "paper_stage" / "bundles" / "planner_input_bundle.json"
    )
    writer_bundle = json.loads(Path(status_payload["route_inputs_path"]).read_text(encoding="utf-8"))
    planner_prompt = Path(status_payload["planner_prompt_path"]).read_text(encoding="utf-8")
    writer_prompt = Path(status_payload["prompt_path"]).read_text(encoding="utf-8")

    assert status_payload["execution_backend"] == "docker"
    assert status_payload["reason"] == "codex_route_dry_run"
    assert planner_bundle["schema_version"] == "paper_stage_planner_input_bundle_v1"
    assert writer_bundle["schema_version"] == "paper_stage_writer_draft_bundle_v1"
    assert "figure_inventory_path" not in writer_bundle
    assert "citation_index_path" not in writer_bundle
    assert "/workspace/project/" not in planner_bundle_path.read_text(encoding="utf-8")
    assert "/workspace/project/" in workspace_planner_bundle_path.read_text(
        encoding="utf-8"
    )
    assert "/workspace/project/" not in (
        project_dir / "paper_stage" / "bundles" / "writer_draft_bundle.json"
    ).read_text(encoding="utf-8")
    assert "/workspace/project/" in Path(status_payload["route_inputs_path"]).read_text(encoding="utf-8")
    assert all(
        "figure_inventory.json" not in path
        and "citation_index.json" not in path
        and "claim_graph.json" not in path
        for path in writer_bundle["visible_input_paths"]
    )
    assert "Read the planner input bundle first" in planner_prompt
    assert "Read the writer bundle first" in writer_prompt
    assert "ai4s-paper-core" in writer_prompt
    assert "claim_graph.json" not in writer_prompt


def test_route_main_recovers_writer_output_from_docker_event_stream(monkeypatch):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    _build_minimal_route_project(project_dir)
    _materialize_projection_and_plan(project_dir)
    status_path = (
        project_dir / "codex_route" / "reports" / "paper_codex_route_status.json"
    )

    monkeypatch.setattr(
        route_module,
        "_run_planner_step",
        lambda **kwargs: {
            "prompt_text": "planner prompt",
            "cli_validation": {
                "schema_valid": True,
                "validation_error": "",
                "final_output_present": True,
                "execution_status": "completed",
            },
            "docker_execution": {},
            "parsed_output": {},
            "planner_contract": {"success": True},
            "success": True,
            "reason": "planner_completed",
        },
    )
    monkeypatch.setattr(
        route_module,
        "cleanup_paper_codex_session_container",
        lambda **kwargs: None,
    )

    def _fake_run_codex_exec_via_docker(**kwargs):
        payload = _build_recovered_writer_payload()
        events_path = Path(kwargs["events_output_path"]).resolve()
        stdout_path = Path(kwargs["stdout_path"]).resolve()
        events_path.parent.mkdir(parents=True, exist_ok=True)
        event_line = json.dumps(
            {
                "type": "item.completed",
                "item": {
                    "id": "item_1",
                    "type": "assistant_message",
                    "aggregated_output": json.dumps(payload, ensure_ascii=False),
                },
            },
            ensure_ascii=False,
        )
        events_path.write_text(event_line + "\n", encoding="utf-8")
        stdout_path.write_text(event_line + "\n", encoding="utf-8")
        return {
            "docker_result": {
                "execution_status": "failed",
                "exit_code": 1,
                "timed_out": False,
            }
        }

    monkeypatch.setattr(route_module, "run_codex_exec_via_docker", _fake_run_codex_exec_via_docker)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            str(Path(route_module.__file__).resolve()),
            "--project-dir",
            str(project_dir),
            "--status-path",
            str(status_path),
            "--execution-backend",
            "docker",
        ],
    )

    exit_code = route_module.main()

    assert exit_code == 0
    status_payload = json.loads(status_path.read_text(encoding="utf-8"))
    assert status_payload["success"] is True
    assert status_payload["reason"] == "codex_route_completed"
    assert status_payload["cli_validation"]["schema_valid"] is True
    assert status_payload["cli_validation"]["recovered"] is True
    assert status_payload["cli_validation"]["recovery_source"].startswith(
        ("events_output_path:", "stdout_path:")
    )
    assert status_payload["writer_contract"]["success"] is True
    assert (project_dir / "paper_codex.md").exists()


def test_route_main_writes_status_checkpoint_before_writer_exec(monkeypatch):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    _build_minimal_route_project(project_dir)
    _materialize_projection_and_plan(project_dir)
    status_path = (
        project_dir / "codex_route" / "reports" / "paper_codex_route_status.json"
    )
    captured_precall_status: dict[str, object] = {}

    monkeypatch.setattr(
        route_module,
        "_run_planner_step",
        lambda **kwargs: {
            "prompt_text": "planner prompt",
            "cli_validation": {
                "schema_valid": True,
                "validation_error": "",
                "final_output_present": True,
                "execution_status": "completed",
            },
            "docker_execution": {},
            "parsed_output": {},
            "planner_contract": {"success": True},
            "success": True,
            "reason": "planner_completed",
        },
    )
    monkeypatch.setattr(
        route_module,
        "cleanup_paper_codex_session_container",
        lambda **kwargs: None,
    )

    def _fake_run_codex_exec_via_docker(**kwargs):
        del kwargs
        captured_precall_status.update(
            json.loads(status_path.read_text(encoding="utf-8"))
        )
        payload = _build_recovered_writer_payload()
        writer_workspace_reports_dir = (
            project_dir
            / "codex_route"
            / "writer_workspace"
            / "package"
            / "codex_route"
            / "reports"
        )
        events_path = writer_workspace_reports_dir / "paper_codex_route_events.jsonl"
        stdout_path = writer_workspace_reports_dir / "paper_codex_route_stdout.txt"
        events_path.parent.mkdir(parents=True, exist_ok=True)
        event_line = json.dumps(
            {
                "type": "item.completed",
                "item": {
                    "id": "item_1",
                    "type": "assistant_message",
                    "aggregated_output": json.dumps(payload, ensure_ascii=False),
                },
            },
            ensure_ascii=False,
        )
        events_path.write_text(event_line + "\n", encoding="utf-8")
        stdout_path.write_text(event_line + "\n", encoding="utf-8")
        return {
            "docker_result": {
                "execution_status": "failed",
                "exit_code": 1,
                "timed_out": False,
            }
        }

    monkeypatch.setattr(
        route_module,
        "run_codex_exec_via_docker",
        _fake_run_codex_exec_via_docker,
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            str(Path(route_module.__file__).resolve()),
            "--project-dir",
            str(project_dir),
            "--status-path",
            str(status_path),
            "--execution-backend",
            "docker",
        ],
    )

    exit_code = route_module.main()

    assert exit_code == 0
    assert captured_precall_status["driver_phase"] == "before_writer_exec"
    assert captured_precall_status["route_input_snapshot_validation"]["valid"] is True
    status_payload = json.loads(status_path.read_text(encoding="utf-8"))
    assert status_payload["driver_phase"] == "writer_exec_completed"
    assert status_payload["success"] is True


def test_route_main_accepts_completed_writer_output_with_downstream_review_risks(
    monkeypatch,
):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    _build_minimal_route_project(project_dir)
    _materialize_projection_and_plan(project_dir)
    status_path = (
        project_dir / "codex_route" / "reports" / "paper_codex_route_status.json"
    )

    monkeypatch.setattr(
        route_module,
        "_run_planner_step",
        lambda **kwargs: {
            "prompt_text": "planner prompt",
            "cli_validation": {
                "schema_valid": True,
                "validation_error": "",
                "final_output_present": True,
                "execution_status": "completed",
            },
            "docker_execution": {},
            "parsed_output": {},
            "planner_contract": {"success": True},
            "success": True,
            "reason": "planner_completed",
        },
    )
    monkeypatch.setattr(
        route_module,
        "cleanup_paper_codex_session_container",
        lambda **kwargs: None,
    )

    def _fake_run_codex_exec_via_docker(**kwargs):
        payload = _build_recovered_writer_payload(
            paper_ready=False,
            remaining_risks=[
                "Page-budget fit and final figure placement were not verifiable from the bundle inputs alone.",
                "The fixed evaluation panels are small, so any generalization claim should remain narrow.",
            ],
        )
        events_path = Path(kwargs["events_output_path"]).resolve()
        stdout_path = Path(kwargs["stdout_path"]).resolve()
        events_path.parent.mkdir(parents=True, exist_ok=True)
        event_line = json.dumps(
            {
                "type": "item.completed",
                "item": {
                    "id": "item_1",
                    "type": "assistant_message",
                    "aggregated_output": json.dumps(payload, ensure_ascii=False),
                },
            },
            ensure_ascii=False,
        )
        events_path.write_text(event_line + "\n", encoding="utf-8")
        stdout_path.write_text(event_line + "\n", encoding="utf-8")
        return {
            "docker_result": {
                "execution_status": "failed",
                "exit_code": 1,
                "timed_out": False,
            }
        }

    monkeypatch.setattr(route_module, "run_codex_exec_via_docker", _fake_run_codex_exec_via_docker)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            str(Path(route_module.__file__).resolve()),
            "--project-dir",
            str(project_dir),
            "--status-path",
            str(status_path),
            "--execution-backend",
            "docker",
        ],
    )

    exit_code = route_module.main()

    assert exit_code == 0
    status_payload = json.loads(status_path.read_text(encoding="utf-8"))
    assert status_payload["parsed_output"]["paper_ready"] is False
    assert status_payload["writer_contract"]["success"] is True
    assert status_payload["success"] is True
    assert status_payload["reason"] == "codex_route_completed"
    assert (project_dir / "paper_codex.md").exists()
