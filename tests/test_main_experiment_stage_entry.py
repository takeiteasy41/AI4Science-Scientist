from datetime import datetime
import builtins

import main
from core.checkpoint import ExperimentCheckpoint


class _FrozenDateTime:
    @classmethod
    def now(cls):
        return datetime(2026, 4, 30, 12, 30, 45)


def test_prepare_fresh_experiment_run_checkpoint_creates_new_task_id(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(main, "datetime", _FrozenDateTime)
    checkpoint = ExperimentCheckpoint(checkpoint_dir=str(tmp_path))
    source_checkpoint = {
        "experiment_id": "protein_structure_20260421_012215",
        "stage": "experiment",
        "timestamp": "2026-04-21T01:22:15",
        "data": {
            "user_goal": "Original protein objective",
            "goal": "I aim to develop a novel method for protein structure prediction.",
            "domain": "protein_structure",
            "domain_key": "protein_structure",
            "domain_context": {"name": "Protein Structure Prediction"},
            "domain_keywords": "protein, folding, structure",
            "search_keywords": "protein structure prediction, diffusion",
            "detected_language": "English",
            "hypothesis": "Seed hypothesis",
            "stages": {
                "literature": {
                    "review": "literature summary",
                    "extraction_db": {},
                    "domain": "protein_structure",
                }
            },
        },
    }

    fresh_checkpoint = main._prepare_fresh_experiment_run_checkpoint(
        checkpoint,
        source_checkpoint,
    )
    loaded = checkpoint.load_checkpoint(fresh_checkpoint["experiment_id"])

    assert fresh_checkpoint["experiment_id"] == "protein_structure_20260430_123045"
    assert loaded["stage"] == "hypothesis_gen"
    assert loaded["data"]["hypothesis"] == "Seed hypothesis"
    assert loaded["data"]["user_goal"] == "Original protein objective"
    assert loaded["data"]["domain_key"] == "protein_structure"
    assert loaded["data"]["domain_context"]["name"] == (
        "Protein Structure Prediction"
    )
    assert loaded["data"]["domain_keywords"] == "protein, folding, structure"
    assert loaded["data"]["search_keywords"] == (
        "protein structure prediction, diffusion"
    )
    assert loaded["data"]["detected_language"] == "English"


def test_main_experiment_menu_mode_2_uses_fresh_checkpoint_context(monkeypatch):
    selected_checkpoint = {
        "experiment_id": "protein_structure_20260421_012215",
        "stage": "experiment",
        "timestamp": "2026-04-21T01:22:15",
        "data": {
            "goal": "I aim to develop a novel method for protein structure prediction.",
            "domain": "protein_structure",
            "hypothesis": "Seed hypothesis",
        },
    }
    fresh_checkpoint = {
        "experiment_id": "protein_structure_20260430_123045",
        "stage": "hypothesis_gen",
        "timestamp": "2026-04-30T12:30:45",
        "data": {
            "goal": "I aim to develop a novel method for protein structure prediction.",
            "domain": "protein_structure",
            "hypothesis": "Seed hypothesis",
        },
    }
    inputs = iter(["4", "y", "2"])
    run_calls = []

    class _DummyWorkflow:
        def run(self, goal, start_stage=None, resume_exp_id=None):
            run_calls.append(
                {
                    "goal": goal,
                    "start_stage": start_stage,
                    "resume_exp_id": resume_exp_id,
                }
            )

    monkeypatch.setattr(main, "print_menu", lambda: None)
    monkeypatch.setattr(
        main,
        "find_all_checkpoints_for_stage",
        lambda stage_id: [selected_checkpoint],
    )
    monkeypatch.setattr(
        main,
        "_prepare_fresh_experiment_run_checkpoint",
        lambda checkpoint, source_checkpoint: fresh_checkpoint,
    )
    monkeypatch.setattr(main, "DiscoveryWorkflow", _DummyWorkflow)
    monkeypatch.setattr(builtins, "input", lambda prompt="": next(inputs))

    main.main()

    assert run_calls == [
        {
            "goal": "I aim to develop a novel method for protein structure prediction.",
            "start_stage": "experiment",
            "resume_exp_id": "protein_structure_20260430_123045",
        }
    ]


def test_run_new_experiment_starts_from_full_workflow(monkeypatch):
    inputs = iter(["Design a new protein structure prediction method"])
    run_calls = []

    class _DummyWorkflow:
        def run(self, goal, start_stage=None, resume_exp_id=None):
            run_calls.append(
                {
                    "goal": goal,
                    "start_stage": start_stage,
                    "resume_exp_id": resume_exp_id,
                }
            )

    monkeypatch.setattr(main, "DiscoveryWorkflow", _DummyWorkflow)
    monkeypatch.setattr(main.sys, "argv", ["main.py"])
    monkeypatch.setattr(builtins, "input", lambda prompt="": next(inputs))

    main.run_new_experiment()

    assert run_calls == [
        {
            "goal": "Design a new protein structure prediction method",
            "start_stage": "full",
            "resume_exp_id": None,
        }
    ]
