import json

import main


def test_find_all_checkpoints_for_experiment_hides_fresh_seed_checkpoint(tmp_path, monkeypatch):
    checkpoint_dir = tmp_path / "experiment_checkpoints"
    checkpoint_dir.mkdir()
    fresh_seed_payload = {
        "experiment_id": "protein_structure_20260430_164852",
        "checkpoint_kind": "fresh_experiment_seed",
        "stage": "hypothesis_gen",
        "timestamp": "2026-04-30T16:48:52",
        "data": {
            "goal": "I aim to develop a novel method for protein structure prediction.",
            "hypothesis": "Seed hypothesis",
            "stages": {"literature": {"review": "lit"}},
        },
    }
    regular_payload = {
        "experiment_id": "protein_structure_20260421_012215",
        "stage": "experiment",
        "timestamp": "2026-04-30T16:09:05",
        "data": {
            "goal": "I aim to develop a novel method for protein structure prediction.",
            "hypothesis": "Seed hypothesis",
            "stages": {"literature": {"review": "lit"}},
            "experiment_results": {"old": True},
        },
    }
    (checkpoint_dir / "protein_structure_20260430_164852.json").write_text(
        json.dumps(fresh_seed_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (checkpoint_dir / "protein_structure_20260421_012215.json").write_text(
        json.dumps(regular_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)

    checkpoints = main.find_all_checkpoints_for_stage("experiment")

    assert [item["experiment_id"] for item in checkpoints] == [
        "protein_structure_20260421_012215"
    ]
