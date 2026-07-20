import json

from agents.domain_adapter import build_legacy_domain_context_v2
from core.checkpoint import ExperimentCheckpoint
from core.domain_context import build_framework_migration_shadow


def test_create_fresh_experiment_seed_checkpoint_strips_old_experiment_state(
    tmp_path,
):
    checkpoint = ExperimentCheckpoint(checkpoint_dir=str(tmp_path))
    source_checkpoint = {
        "experiment_id": "protein_structure_20260421_012215",
        "stage": "experiment",
        "timestamp": "2026-04-21T01:22:15",
        "data": {
            "user_goal": "Original goal",
            "goal": "I aim to develop a novel method for protein structure prediction.",
            "search_keywords": "protein structure prediction, diffusion",
            "domain": "protein_structure",
            "domain_key": "protein_structure",
            "domain_context": {
                "name": "Protein Structure Prediction",
                "focus": "Structure and conformational modeling",
                "key_gaps": ["single-sequence structure prediction"],
            },
            "domain_keywords": "protein, folding, structure",
            "detected_language": "English",
            "hypothesis": "Fresh experiment seed hypothesis.",
            "math_verification_report": "math ok",
            "benchmark_evidence_bundle": {
                "resolution_status": "resolved",
            },
            "experiment_objective": {
                "objective": "validate hypothesis",
            },
            "hypothesis_stage_artifacts": {
                "candidates": [{"text": "candidate-a"}],
            },
            "evolution_outcome": {
                "winner": "candidate-a",
            },
            "stages": {
                "literature": {
                    "review": "literature summary",
                    "extraction_db": {"papers": 3},
                    "domain": "protein_structure",
                },
                "execution": {
                    "status": "completed",
                    "artifact_root": "results/old_scope",
                },
            },
            "experiment_results": {
                "old": True,
            },
            "experiment_entry_snapshot": {
                "resume_context": {"requested_stage": "stage4_research_exploration"},
            },
            "final_closure": {
                "schema_version": "paper_ready_final_closure_v1",
            },
        },
    }

    fresh_checkpoint = checkpoint.create_fresh_experiment_seed_checkpoint(
        source_checkpoint=source_checkpoint,
        new_experiment_id="protein_structure_20260430_123000",
    )
    payload = json.loads(
        (tmp_path / "protein_structure_20260430_123000.json").read_text(
            encoding="utf-8"
        )
    )

    assert fresh_checkpoint["experiment_id"] == "protein_structure_20260430_123000"
    assert fresh_checkpoint["stage"] == "hypothesis_gen"
    assert payload["data"]["hypothesis"] == "Fresh experiment seed hypothesis."
    assert payload["data"]["user_goal"] == "Original goal"
    assert payload["data"]["domain"] == "protein_structure"
    assert payload["data"]["domain_key"] == "protein_structure"
    assert payload["data"]["domain_context"]["name"] == (
        "Protein Structure Prediction"
    )
    assert payload["data"]["domain_keywords"] == "protein, folding, structure"
    assert payload["data"]["search_keywords"] == (
        "protein structure prediction, diffusion"
    )
    assert payload["data"]["detected_language"] == "English"
    assert payload["data"]["stages"]["literature"]["review"] == "literature summary"
    assert (
        payload["data"]["benchmark_evidence_bundle"]["resolution_status"]
        == "resolved"
    )
    assert "experiment_results" not in payload["data"]
    assert "experiment_entry_snapshot" not in payload["data"]
    assert "final_closure" not in payload["data"]
    assert "execution" not in payload["data"]["stages"]


def test_fresh_seed_round_trips_top_level_domain_context_migration_shadow_without_changing_data(
    tmp_path,
):
    checkpoint = ExperimentCheckpoint(checkpoint_dir=str(tmp_path))
    domain_context_v2 = build_legacy_domain_context_v2(
        legacy_domain_key="protein_structure",
        task_descriptor="Develop a new protein structure method.",
        activation_state="shadow",
    )
    migration_shadow = build_framework_migration_shadow(
        domain_context_v2,
        contract_mode="shadow",
    )
    source_checkpoint = {
        "experiment_id": "protein_structure_source",
        "stage": "hypothesis_gen",
        "timestamp": "2026-07-20T00:00:00",
        "migration_shadow": migration_shadow,
        "data": {
            "user_goal": "Original goal",
            "goal": "Develop a new protein structure method.",
            "domain": "protein_structure",
            "domain_key": "protein_structure",
            "domain_context": {
                "name": "Protein Structure Prediction",
                "focus": "Structure and conformational modeling",
                "key_gaps": ["single-sequence structure prediction"],
            },
            "hypothesis": "Fresh hypothesis.",
        },
    }

    fresh = checkpoint.create_fresh_experiment_seed_checkpoint(
        source_checkpoint=source_checkpoint,
        new_experiment_id="protein_structure_fresh",
    )
    payload = json.loads(
        (tmp_path / "protein_structure_fresh.json").read_text(encoding="utf-8")
    )

    assert fresh["migration_shadow"] == migration_shadow
    assert payload["migration_shadow"] == migration_shadow
    assert "migration_shadow" not in payload["data"]
    assert "domain_context_v2" not in payload["data"]

    source_checkpoint["migration_shadow"]["domain_context_v2"][
        "activation_state"
    ] = "mutated"
    assert payload["migration_shadow"]["domain_context_v2"]["activation_state"] == (
        "shadow"
    )


def test_fresh_seed_drops_malformed_legacy_context_and_migration_shadow(tmp_path):
    checkpoint = ExperimentCheckpoint(checkpoint_dir=str(tmp_path))
    source_checkpoint = {
        "experiment_id": "malformed_source",
        "stage": "domain_identification",
        "migration_shadow": {
            "schema_version": "ai4s_framework_migration_shadow_v1",
            "domain_context_v2": {"schema_version": "domain_context_v2"},
        },
        "data": {
            "user_goal": "Original goal",
            "goal": "Original normalized goal",
            "domain": "catalysis",
            "domain_key": "catalysis",
            "domain_context": "malformed context",
        },
    }

    checkpoint.create_fresh_experiment_seed_checkpoint(
        source_checkpoint=source_checkpoint,
        new_experiment_id="malformed_fresh",
    )
    payload = json.loads(
        (tmp_path / "malformed_fresh.json").read_text(encoding="utf-8")
    )

    assert payload["data"]["domain"] == "catalysis"
    assert payload["data"]["domain_key"] == "catalysis"
    assert "domain_context" not in payload["data"]
    assert "migration_shadow" not in payload


def test_save_checkpoint_keeps_valid_migration_shadow_outside_stage_data(tmp_path):
    checkpoint = ExperimentCheckpoint(checkpoint_dir=str(tmp_path))
    migration_shadow = build_framework_migration_shadow(
        build_legacy_domain_context_v2(
            legacy_domain_key="protein_structure",
            task_descriptor="Develop a new protein structure method.",
            activation_state="shadow",
        ),
        contract_mode="shadow",
    )
    stage_data = {
        "user_goal": "Original goal",
        "goal": "Develop a new protein structure method.",
        "search_keywords": "protein structure",
        "domain": "protein_structure",
        "domain_key": "protein_structure",
        "domain_context": {
            "name": "Protein Structure Prediction",
            "focus": "Structure and conformational modeling",
            "key_gaps": ["single-sequence structure prediction"],
        },
    }

    checkpoint.save_checkpoint(
        "protein_structure_checkpoint",
        "domain_identification",
        stage_data,
        migration_shadow=migration_shadow,
    )
    payload = json.loads(
        (tmp_path / "protein_structure_checkpoint.json").read_text(encoding="utf-8")
    )

    assert payload["data"] == stage_data
    assert payload["migration_shadow"] == migration_shadow
    assert "migration_shadow" not in payload["data"]


def test_save_checkpoint_rejects_malformed_migration_shadow_without_changing_data(
    tmp_path,
):
    checkpoint = ExperimentCheckpoint(checkpoint_dir=str(tmp_path))
    stage_data = {
        "user_goal": "Original goal",
        "goal": "Develop catalysts.",
        "search_keywords": "catalyst",
        "domain": "catalysis",
    }

    checkpoint.save_checkpoint(
        "malformed_shadow_checkpoint",
        "domain_identification",
        stage_data,
        migration_shadow={
            "schema_version": "ai4s_framework_migration_shadow_v1",
            "domain_context_v2": {"schema_version": "domain_context_v2"},
        },
    )
    payload = json.loads(
        (tmp_path / "malformed_shadow_checkpoint.json").read_text(encoding="utf-8")
    )

    assert payload["data"] == stage_data
    assert "migration_shadow" not in payload
