from core.dataset_selector import DatasetSelectionState, DatasetSelector


def test_build_helper_command_includes_scoped_artifact_paths_and_scope_flag():
    selector = DatasetSelector(
        artifact_scope_id=(
            "protein_structure_legacy_A_lightweight_frozen-backbone_"
            "torsion_re__4824a0713d8a"
        )
    )

    command = selector._build_helper_command(
        preferred_source="ai4s_datasets",
        stage_name="stage2_real_dataset_validation",
    )

    assert "python /workspace/project/core/dataset_selector.py" in command
    assert "--preferred-source ai4s_datasets" in command
    assert "--stage stage2_real_dataset_validation" in command
    assert (
        "--artifact-scope-id "
        "protein_structure_legacy_A_lightweight_frozen-backbone_"
        "torsion_re__4824a0713d8a"
    ) in command
    assert (
        "/workspace/project/results/"
        "protein_structure_legacy_A_lightweight_frozen-backbone_"
        "torsion_re__4824a0713d8a/stage2/dataset_selection_plan.json"
    ) in command
    assert (
        "/workspace/project/results/"
        "protein_structure_legacy_A_lightweight_frozen-backbone_"
        "torsion_re__4824a0713d8a/stage2/dataset_manifest.json"
    ) in command
    assert (
        "--root-manifest-output /workspace/project/results/"
        "protein_structure_legacy_A_lightweight_frozen-backbone_"
        "torsion_re__4824a0713d8a/dataset_manifest.json"
    ) in command


def test_build_helper_command_omits_empty_scope_flag():
    selector = DatasetSelector(artifact_scope_id="")

    command = selector._build_helper_command(
        preferred_source="huggingface",
        stage_name="stage2_real_dataset_validation",
    )

    assert "python /workspace/project/core/dataset_selector.py" in command
    assert "--preferred-source huggingface" in command
    assert "--artifact-scope-id" not in command
    assert "/workspace/project/results/stage2/dataset_selection_plan.json" in command
    assert "/workspace/project/results/stage2/dataset_manifest.json" in command
    assert (
        "--root-manifest-output /workspace/project/results/dataset_manifest.json"
    ) in command


def test_stage1_root_artifact_carryover_detects_validation_error_lists_and_stage1_entrypoints():
    selector = DatasetSelector()

    assert selector._is_stage1_root_artifact_carryover(
        stage_state={"current_stage": "stage2_real_dataset_validation"},
        artifact_probe={
            "details": {
                "dataset_manifest_json": {
                    "validation_errors": [
                        "stage_name_mismatch:stage1_basic_validation->stage2_real_dataset_validation"
                    ]
                },
                "run_manifest_json": {
                    "validation_errors": [
                        "code_entrypoint_outside_stage_generated_dir:/workspace/project/results/stage1/generated/demo_stage1.py"
                    ]
                },
            }
        },
    ) is True


def test_ai4s_source_guardrails_pin_manifest_identity_and_subset_metadata():
    guardrails = DatasetSelector._build_source_specific_guardrails(
        source="ai4s_datasets",
        candidate={
            "dataset_name": "protein_structures",
            "dataset_id": "ai4s_datasets::protein_structures",
        },
    )

    assert any(
        "dataset_manifest.json pinned to source=ai4s_datasets" in item
        for item in guardrails
    )
    assert any(
        "split/description/helper metadata" in item for item in guardrails
    )


def test_candidate_match_rejects_dataset_id_drift_even_when_name_matches():
    assert (
        DatasetSelector._candidate_matches_data_source(
            {
                "source": "ai4s_datasets",
                "dataset_name": "protein_structures",
                "dataset_id": "ai4s_datasets::protein_structures",
            },
            {
                "source": "ai4s_datasets",
                "dataset_name": "protein_structures",
                "dataset_id": "4AKE_1AKE_chain_split",
            },
        )
        is False
    )


def test_artifact_source_drift_detects_partial_identity_mismatch_within_same_fixed_source():
    selector = DatasetSelector()
    state = DatasetSelectionState(
        current_source="ai4s_datasets",
        selected_source="ai4s_datasets",
        source_order=["ai4s_datasets", "huggingface", "openml", "uci"],
        candidate_pool={
            "ai4s_datasets": [
                {
                    "source": "ai4s_datasets",
                    "dataset_name": "protein_structures",
                    "dataset_id": "ai4s_datasets::protein_structures",
                }
            ]
        },
    )

    drift = selector._detect_artifact_source_drift(
        state,
        stage_state={"current_stage": "stage2_real_dataset_validation"},
        artifact_probe={
            "details": {
                "dataset_manifest_json": {
                    "present": True,
                    "data_source": {
                        "source": "ai4s_datasets",
                        "dataset_name": "protein_structures",
                        "dataset_id": "4AKE_1AKE_chain_split",
                    },
                }
            }
        },
    )

    assert "dataset manifest drift outside the fixed candidate pool" in drift.lower()


def test_catalog_entry_is_usable_rejects_downloading_and_incomplete_statuses():
    assert (
        DatasetSelector._catalog_entry_is_usable({"status": "downloading"}) is False
    )
    assert (
        DatasetSelector._catalog_entry_is_usable({"status": "incomplete_download"})
        is False
    )
    assert DatasetSelector._catalog_entry_is_usable({"status": "broken"}) is False
