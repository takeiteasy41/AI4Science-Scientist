import json

from core.stage1_dataset_slice import (
    STAGE1_MAX_DOWNLOAD_BYTES,
    build_stage1_dataset_access_policy,
    build_stage1_dataset_slice_plan,
)


def test_stage1_dataset_access_policy_enables_restricted_dataset_network_only(tmp_path):
    policy = build_stage1_dataset_access_policy(project_root=tmp_path)

    assert policy["general_external_retrieval_allowed"] is False
    assert policy["restricted_dataset_network_allowed"] is True
    assert policy["restricted_model_network_allowed"] is True
    assert policy["allowed_remote_source_families"] == ["huggingface", "openml", "uci"]
    assert policy["allowed_model_source_families"] == ["huggingface_model_hub"]
    assert (
        policy["public_pretrained_backbone_cache_root"]
        == "/workspace/project/ai4s_datasets/pretrained_backbones"
    )
    assert policy["public_pretrained_backbone_provider_roots"] == {
        "huggingface_model_hub": "/workspace/project/ai4s_datasets/pretrained_backbones/huggingface"
    }
    assert policy["allowed_public_pretrained_backbone_model_ids"] == [
        "facebook/esmfold_v1"
    ]
    assert policy["max_download_bytes"] == STAGE1_MAX_DOWNLOAD_BYTES


def test_stage1_dataset_slice_plan_prefers_local_ai4s_entry_for_protein_structure(tmp_path):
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

    plan = build_stage1_dataset_slice_plan(
        domain="protein_structure",
        benchmark_evidence_bundle={},
        project_root=tmp_path,
    )

    assert plan["real_data_required"] is True
    assert plan["selection_mode"] == "local_first_then_restricted_network"
    assert plan["selection_frozen"] is True
    assert plan["selected_local_entry"]["name"] == "protein_structures"
    assert plan["selected_local_entry"]["slice_strategy"] == "file_subset"
    assert plan["exact_slice_selection"]["strategy"] == "fixed_file_list"
    assert plan["exact_slice_selection"]["selection_frozen"] is True
    assert (
        plan["exact_slice_selection"]["selection_source"]
        == "host_curated_domain_slice"
    )
    assert (
        plan["exact_slice_selection"]["selection_id"]
        == "protein_structure_stage1_fixed_four_file_panel"
    )
    assert plan["exact_slice_selection"]["selected_paths"] == [
        "1AKE.pdb",
        "1ank.pdb",
        "2AK2.pdb",
        "4AKE.pdb",
    ]
    assert plan["execution_budget"]["allow_cross_validation"] is False
    assert plan["execution_budget"]["max_model_variants"] == 2
    assert plan["execution_budget"]["max_training_epochs"] == 40
    assert plan["slice_budget"]["target_file_count"] == 4
    assert plan["remote_fallback_policy"]["restricted_dataset_network_allowed"] is True
    assert (
        plan["remote_fallback_policy"]["public_pretrained_backbone_cache_root"]
        == "/workspace/project/ai4s_datasets/pretrained_backbones"
    )
