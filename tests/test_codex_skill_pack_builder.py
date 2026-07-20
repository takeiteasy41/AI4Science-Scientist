import json
from pathlib import Path

from core.codex_skill_pack_builder import CodexSkillPackBuilder


def _prepare_generic_skills(tmp_path: Path) -> None:
    executor_root = tmp_path / "codex_skills" / "ai4s-experiment-executor"
    reviewer_root = tmp_path / "codex_skills" / "ai4s-implementation-reviewer"
    artifact_root = tmp_path / "codex_skills" / "ai4s-artifact-contract"
    for root, name in (
        (executor_root, "ai4s-experiment-executor"),
        (reviewer_root, "ai4s-implementation-reviewer"),
        (artifact_root, "ai4s-artifact-contract"),
    ):
        (root / "references").mkdir(parents=True, exist_ok=True)
        (root / "SKILL.md").write_text(
            f"---\nname: {name}\ndescription: demo\n---\n\n# Demo\n",
            encoding="utf-8",
        )


def test_build_executor_skill_pack_copies_generic_skills_and_writes_run_specific_references(
    tmp_path,
):
    _prepare_generic_skills(tmp_path)
    builder = CodexSkillPackBuilder(project_root=tmp_path)
    skill_instance_dir = tmp_path / "experiment_results" / "codex_runs" / "run-1" / "executor" / "session_01" / "codex_home" / "skills"

    result = builder.build_executor_skill_pack(
        skill_instance_dir,
        current_stage_context={
            "hypothesis": "Test hypothesis",
            "objective_context": {"summary": "Run Stage 2 faithfully."},
            "stage_runtime_config": {"stage": "stage2_real_dataset_validation"},
            "dataset_registry": {"dataset_catalog_path": "/workspace/project/ai4s_datasets/dataset_catalog.json"},
            "resume_context": {
                "requested_stage": "stage2_real_dataset_validation",
                "follow_up_context": {
                    "follow_up_intent": "resume_stage_contract_retry",
                    "recommended_next_action": "document_hypothesis_faithful_validation",
                    "state_aware_route": "stage_contract_incomplete",
                },
            },
        },
        input_package={
            "dataset_policy": "ai4s_datasets_then_hf_then_openml_then_uci",
            "gpu_mode": "off",
            "paper_entry_policy": "stage5_only",
        },
        prior_stage_summary={"stage1": "done"},
        benchmark_evidence_bundle={"selected_target": {"metric": "rmsd_mean"}},
    )

    assert len(result["generic_skills"]) == 2
    assert (skill_instance_dir / "ai4s-experiment-executor" / "SKILL.md").exists()
    assert (skill_instance_dir / "ai4s-artifact-contract" / "SKILL.md").exists()
    assert (skill_instance_dir / "ai4s-current-run" / "SKILL.md").exists()

    references_dir = skill_instance_dir / "ai4s-current-run" / "references"
    follow_up_plan = json.loads(
        (references_dir / "follow_up_experiment_plan.json").read_text(encoding="utf-8")
    )
    assert follow_up_plan["recommended_next_action"] == "document_hypothesis_faithful_validation"
    stage_context = json.loads(
        (references_dir / "stage_context.json").read_text(encoding="utf-8")
    )
    executor_brief = json.loads(
        (references_dir / "executor_brief.json").read_text(encoding="utf-8")
    )
    dataset_access_policy = json.loads(
        (references_dir / "dataset_access_policy.json").read_text(encoding="utf-8")
    )
    stage1_slice_plan = json.loads(
        (references_dir / "stage1_dataset_slice_plan.json").read_text(
            encoding="utf-8"
        )
    )
    prior_stage_summary = json.loads(
        (references_dir / "prior_stage_summary.json").read_text(encoding="utf-8")
    )
    assert prior_stage_summary["current_stage"] == ""
    assert prior_stage_summary["accepted_hypothesis"] == ""
    assert "input_package" not in stage_context
    assert stage_context["current_stage"] == "stage2_real_dataset_validation"
    assert "stage_runtime_overview" in stage_context
    assert executor_brief["current_stage"] == "stage2_real_dataset_validation"
    assert dataset_access_policy["restricted_dataset_network_allowed"] is True
    assert stage1_slice_plan == {}
    assert "Test hypothesis" in (references_dir / "hypothesis.md").read_text(
        encoding="utf-8"
    )


def test_build_executor_skill_pack_stage1_brief_surfaces_critical_constraints_first(
    tmp_path,
):
    _prepare_generic_skills(tmp_path)
    datasets_root = tmp_path / "ai4s_datasets"
    datasets_root.mkdir(parents=True, exist_ok=True)
    (datasets_root / "README.md").write_text("# datasets\n", encoding="utf-8")
    (datasets_root / "dataset_catalog.json").write_text(
        json.dumps(
            {
                "schema_version": "ai4s_dataset_registry_v1",
                "datasets": [
                    {
                        "name": "protein_structures",
                        "dataset_id": "ai4s_datasets::protein_structures",
                        "source": "local:ai4s_datasets/*.pdb",
                        "source_family": "local",
                        "status": "ready",
                        "modality": "3D macromolecular structures (PDB)",
                        "domain_tags": [
                            "protein",
                            "biomolecular_structure",
                            "3d_coordinates",
                            "small_real_dataset",
                        ],
                        "description": "Local protein structures.",
                        "size": "~5.5MB",
                        "resolved_paths": [
                            "1AKE.pdb",
                            "1ank.pdb",
                            "2AK2.pdb",
                            "4AKE.pdb",
                            "1cll.pdb",
                        ],
                    }
                ],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    skill_instance_dir = (
        tmp_path
        / "experiment_results"
        / "codex_runs"
        / "run-stage1"
        / "executor"
        / "session_01"
        / "codex_home"
        / "skills"
    )

    CodexSkillPackBuilder(project_root=tmp_path).build_executor_skill_pack(
        skill_instance_dir,
        current_stage_context={
            "hypothesis": "Stage1 hypothesis",
            "domain": "protein_structure",
            "current_stage": "stage1_basic_validation",
            "objective_context": {"summary": "Run Stage 1 faithfully."},
            "stage_runtime_config": {
                "stage": "stage1_basic_validation",
                "artifact_schema": {"requires_real_data": True},
            },
        },
        input_package={
            "dataset_policy": "ai4s_datasets_then_hf_then_openml_then_uci",
            "gpu_mode": "off",
            "paper_entry_policy": "stage5_only",
        },
        prior_stage_summary={},
        benchmark_evidence_bundle={"protocol": {"task": "protein_structure_prediction"}},
    )

    references_dir = skill_instance_dir / "ai4s-current-run" / "references"
    executor_brief_text = (references_dir / "executor_brief.json").read_text(
        encoding="utf-8"
    )
    executor_brief = json.loads(executor_brief_text)

    assert executor_brief["critical_constraints"]["read_this_first"] is True
    assert executor_brief["critical_constraints"]["max_training_epochs"] == 40
    assert executor_brief["critical_constraints"]["selected_paths"] == [
        "1AKE.pdb",
        "1ank.pdb",
        "2AK2.pdb",
        "4AKE.pdb",
    ]
    assert executor_brief["critical_constraints"]["restricted_model_network_allowed"] is True
    assert executor_brief["critical_constraints"]["allowed_model_source_families"] == [
        "huggingface_model_hub"
    ]
    assert (
        executor_brief["critical_constraints"]["public_pretrained_backbone_cache_root"]
        == "/workspace/project/ai4s_datasets/pretrained_backbones"
    )
    assert executor_brief["critical_constraints"][
        "allowed_public_pretrained_backbone_model_ids"
    ] == ["facebook/esmfold_v1"]
    assert (
        executor_brief["critical_constraints"][
            "must_keep_run_scoped_checkpoints_outside_public_cache"
        ]
        is True
    )
    assert executor_brief["critical_constraints"]["must_not_end_on_checkpoint_probe"] is True
    assert executor_brief["restricted_model_network_allowed"] is True
    assert (
        executor_brief["public_pretrained_backbone_cache_root"]
        == "/workspace/project/ai4s_datasets/pretrained_backbones"
    )
    assert executor_brief["allowed_public_pretrained_backbone_model_ids"] == [
        "facebook/esmfold_v1"
    ]
    assert (
        executor_brief_text.index('"critical_constraints"')
        < executor_brief_text.index('"current_stage"')
    )


def test_build_reviewer_skill_pack_copies_generic_skills_and_writes_review_references(
    tmp_path,
):
    _prepare_generic_skills(tmp_path)
    builder = CodexSkillPackBuilder(project_root=tmp_path)
    skill_instance_dir = tmp_path / "experiment_results" / "codex_runs" / "run-1" / "reviewer" / "round_01" / "codex_home" / "skills"

    result = builder.build_reviewer_skill_pack(
        skill_instance_dir,
        reviewer_input_package={
            "executor_summary": "Executed the stage-local Stage 2 path.",
            "commands_run_summary": ["python run_stage2.py"],
            "selected_log_excerpts": ["validator passed", "real dataset path executed"],
        },
        current_stage_context={"current_stage": "stage2_real_dataset_validation"},
        artifact_validation_summary={"ready": True, "contract_ready": True},
    )

    assert len(result["generic_skills"]) == 2
    assert (skill_instance_dir / "ai4s-implementation-reviewer" / "SKILL.md").exists()
    assert (skill_instance_dir / "ai4s-artifact-contract" / "SKILL.md").exists()
    assert (skill_instance_dir / "ai4s-current-review" / "SKILL.md").exists()

    references_dir = skill_instance_dir / "ai4s-current-review" / "references"
    executor_summary = json.loads(
        (references_dir / "executor_summary.json").read_text(encoding="utf-8")
    )
    assert executor_summary["executor_summary"] == "Executed the stage-local Stage 2 path."
    assert "validator passed" in (references_dir / "selected_log_excerpts.md").read_text(
        encoding="utf-8"
    )
