import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest
import torch

from core.artifact_validator import (
    build_stage_artifact_validation_contract,
    build_artifact_validation_summary,
    validate_dataset_manifest_payload,
    validate_artifact_content,
    validate_evidence_rows_payload,
    validate_run_manifest_payload,
)
from core.experiment_artifact_contracts import build_stage_evidence_rows_path
from core.benchmark_stage_artifacts import (
    inject_stage4_multi_dataset_validation_into_run_manifest,
    inject_stage3_baseline_comparison_into_run_manifest,
)
from core.experiment_validator_texts import build_stage2_validator_script_text


STAGE2 = "stage2_real_dataset_validation"
STAGE3 = "stage3_systematic_tuning"
STAGE4 = "stage4_research_exploration"
STAGE5 = "stage5_component_ablation"
CANONICAL = {
    "metrics_json": "/workspace/project/results/metrics.json",
    "dataset_manifest_json": "/workspace/project/results/dataset_manifest.json",
    "run_manifest_json": "/workspace/project/results/run_manifest.json",
    "report_md": "/workspace/project/results/report.md",
}


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _stage2_metrics() -> dict:
    return {
        "stage_name": STAGE2,
        "rmsd_mean": 2.8,
        "baseline_single_rmsd_mean": 5.6,
        "two_state_top1_rmsd_mean": 4.7,
        "two_state_oracle_rmsd_mean": 2.8,
    }


def _stage3_metrics() -> dict:
    return {
        "stage_name": STAGE3,
        "rmsd_mean": 2.85,
        "baseline_single_rmsd_mean": 5.72,
        "two_state_top1_rmsd_mean": 4.61,
        "two_state_oracle_rmsd_mean": 2.85,
    }


def _stage2_selection_plan() -> dict:
    return {
        "current_stage": STAGE2,
        "selected_source": "ai4s_datasets",
        "selected_candidate": {
            "source": "ai4s_datasets",
            "dataset_name": "protein_structures",
            "dataset_id": "ai4s_datasets::protein_structures",
            "citation": "Local AI4S dataset catalog entry.",
            "is_synthetic": False,
        },
    }


def _dataset_manifest(stage_name: str) -> dict:
    stage_dir_name = {
        STAGE2: "stage2",
        STAGE3: "stage3",
        STAGE4: "stage4",
        STAGE5: "stage5",
    }.get(stage_name, "stage3")
    manifest = {
        "stage_name": stage_name,
        "stage_artifact_dir": f"/workspace/project/results/{stage_dir_name}",
        "mirrored_to_root": True,
        "canonical_artifact_paths": dict(CANONICAL),
        "data_source": {
            "source": "ai4s_datasets",
            "dataset_name": "protein_structures",
            "dataset_id": "ai4s_datasets::protein_structures",
            "citation": "Local AI4S dataset catalog entry.",
            "is_synthetic": False,
        },
        "is_real_data": True,
    }
    if stage_name == STAGE2:
        manifest["selection_helper"] = {
            "plan_output_path": "/workspace/project/results/stage2/dataset_selection_plan.json"
        }
    return manifest


def _stage1_dataset_manifest() -> dict:
    return {
        "stage_name": "stage1_basic_validation",
        "stage_artifact_dir": "/workspace/project/results/stage1",
        "mirrored_to_root": True,
        "canonical_artifact_paths": dict(CANONICAL),
        "data_source": {
            "source": "ai4s_datasets",
            "dataset_name": "protein_structures_small_proxy",
            "dataset_id": "ai4s_datasets::protein_structures_small_proxy",
            "citation": "Local AI4S dataset catalog entry.",
            "is_synthetic": False,
        },
        "is_real_data": True,
    }


def _stage2_manifest(
    *,
    validator_status: str = "passed",
    validator_exit_code=0,
) -> dict:
    return {
        "stage_name": STAGE2,
        "stage_artifact_dir": "/workspace/project/results/stage2",
        "mirrored_to_root": True,
        "canonical_artifact_paths": dict(CANONICAL),
        "package_changes": [],
        "code_entrypoints": [
            "/workspace/project/results/stage2/generated/retrieval_conditioned_two_state_stage2.py",
            "/workspace/project/results/stage2/validate_stage2_artifacts.py",
        ],
        "final_status": "success",
        "stage_evidence": {
            "stage2_artifact_validation": {
                "validator_script": "/workspace/project/results/stage2/validate_stage2_artifacts.py",
                "validator_status": validator_status,
                "validator_exit_code": validator_exit_code,
                "validation_report_path": "/workspace/project/results/stage2/stage2_validation_report.json",
            },
            "hypothesis_faithful_validation": {
                "status": "passed",
                "core_hypothesis_components": ["component_a", "component_b"],
                "executed_components": ["component_a", "component_b"],
                "missing_critical_components": [],
                "proxy_or_placeholder_components": [],
                "evidence": {
                    "entrypoints": [
                        "/workspace/project/results/stage2/generated/retrieval_conditioned_two_state_stage2.py"
                    ],
                    "metrics": ["rmsd_mean"],
                },
                "summary": "Stage 2 executed the recorded components on real data.",
            },
        },
    }


def _stage1_manifest() -> dict:
    return {
        "stage_name": "stage1_basic_validation",
        "stage_artifact_dir": "/workspace/project/results/stage1",
        "mirrored_to_root": True,
        "canonical_artifact_paths": dict(CANONICAL),
        "package_changes": [],
        "code_entrypoints": [
            "/workspace/project/results/stage1/generated/basic_validation.py"
        ],
        "final_status": "success",
    }


def _stage1_evidence_rows_payload() -> dict:
    return {
        "schema_version": "evidence_rows_v1",
        "stage_name": "stage1_basic_validation",
        "evidence_rows": [
            {
                "row_id": "stage1_trial_1",
                "row_type": "trial_row",
                "protocol_id": "stage1_trial_protocol",
                "source_artifact": "/workspace/project/results/metrics.json",
                "dataset_id": "ai4s_datasets::protein_structures_small_proxy",
                "metric_name": "rmsd_mean",
                "metric_value": 1.23,
                "target_count": 8,
                "seed_scope": "single_seed",
                "uncertainty": "not_estimated",
            },
            {
                "row_id": "stage1_param_1",
                "row_type": "parameter_row",
                "protocol_id": "stage1_trial_protocol",
                "source_artifact": "/workspace/project/results/run_manifest.json",
                "name": "seed",
                "value": "7",
            },
            {
                "row_id": "stage1_limitation_1",
                "row_type": "limitation_row",
                "protocol_id": "stage1_trial_protocol",
                "source_artifact": "/workspace/project/results/report.md",
                "limitation": "Single-seed proxy-scale Stage 1 run.",
            },
        ],
    }


def _stage2_evidence_rows_payload(*, include_fairness_note: bool = True) -> dict:
    paired_row = {
        "row_id": "stage2_paired_1",
        "row_type": "paired_row",
        "protocol_id": "stage2_real_dataset_protocol",
        "source_artifact": "/workspace/project/results/metrics.json",
        "dataset_id": "ai4s_datasets::protein_structures",
        "metric_name": "rmsd_mean",
        "metric_value": 2.8,
        "target_count": 24,
        "seed_scope": "single_seed",
        "uncertainty": "not_estimated",
        "comparison_group_id": "real_dataset_main",
        "baseline_id": "single_state_baseline",
        "variant_id": "retrieval_conditioned_two_state",
    }
    if include_fairness_note:
        paired_row["fairness_note"] = "Same dataset and evaluation protocol."
    return {
        "schema_version": "evidence_rows_v1",
        "stage_name": "stage2_real_dataset_validation",
        "evidence_rows": [
            {
                "row_id": "stage2_cohort_1",
                "row_type": "cohort_row",
                "protocol_id": "stage2_real_dataset_protocol",
                "source_artifact": "/workspace/project/results/metrics.json",
                "dataset_id": "ai4s_datasets::protein_structures",
                "metric_name": "rmsd_mean",
                "metric_value": 2.8,
                "target_count": 24,
                "seed_scope": "single_seed",
                "uncertainty": "not_estimated",
            },
            paired_row,
        ],
    }


def _stage3_manifest(
    *,
    validator_status: str = "passed",
    validator_exit_code=0,
) -> dict:
    return {
        "stage_name": STAGE3,
        "stage_artifact_dir": "/workspace/project/results/stage3",
        "mirrored_to_root": True,
        "canonical_artifact_paths": dict(CANONICAL),
        "package_changes": [],
        "code_entrypoints": [
            "/workspace/project/results/stage3/generated/systematic_tuning_stage3.py",
            "/workspace/project/validate_stage3_artifacts.py",
        ],
        "final_status": "success",
        "validation": {
            "validator_script": "/workspace/project/validate_stage3_artifacts.py",
            "validation_report_path": "/workspace/project/results/stage3/stage3_validation_report.json",
            "validator_status": validator_status,
            "validator_exit_code": validator_exit_code,
        },
        "tuning_history": [{"config_name": "baseline", "rmsd_mean": 2.85}],
        "best_config": {"name": "baseline"},
        "baseline_comparison": {
            "metric_name": "rmsd_mean",
            "baseline_stage_name": STAGE2,
            "baseline_entrypoint": "/workspace/project/results/stage2/generated/retrieval_conditioned_two_state_stage2.py",
            "baseline_metrics_path": "/workspace/project/results/stage2/metrics.json",
            "baseline_rmsd_mean": 2.8,
            "best_tuned_rmsd_mean": 2.85,
            "absolute_improvement": -0.05,
            "relative_improvement_fraction": -0.01,
            "lower_is_better": True,
            "baseline_origin": "measured_real_experiment",
            "candidate_origin": "measured_real_experiment",
            "baseline_run_ref": {
                "stage_name": STAGE2,
                "artifact_dir": "/workspace/project/results/stage2",
                "metrics_json": "/workspace/project/results/stage2/metrics.json",
                "entrypoint": "/workspace/project/results/stage2/generated/retrieval_conditioned_two_state_stage2.py",
            },
            "candidate_run_ref": {
                "stage_name": STAGE3,
                "artifact_dir": "/workspace/project/results/stage3",
                "metrics_json": "/workspace/project/results/stage3/metrics.json",
                "run_manifest_json": "/workspace/project/results/stage3/run_manifest.json",
                "entrypoint": "/workspace/project/results/stage3/generated/systematic_tuning_stage3.py",
            },
        },
        "stage_evidence": {
            "baseline_architecture_source": "/workspace/project/results/stage2/generated/retrieval_conditioned_two_state_stage2.py",
            "baseline_metrics_source": "/workspace/project/results/stage2/metrics.json",
            "architecture_change": "none",
            "executed_components": [
                "component_a",
                "component_b",
                "non_architectural_hyperparameter_tuning",
            ],
            "runtime_route": {
                "stage3_owned_entrypoint": "/workspace/project/results/stage3/generated/systematic_tuning_stage3.py",
                "invokes_stage2_main": False,
                "imports_stage2_architecture_module_only": True,
            },
            "tuned_knobs_only": ["learning_rate"],
            "forbidden_architectural_changes_made": False,
            "baseline_comparison_metric": "rmsd_mean",
            "baseline_provenance": {
                "stage_name": STAGE2,
                "entrypoint": "/workspace/project/results/stage2/generated/retrieval_conditioned_two_state_stage2.py",
                "metrics_path": "/workspace/project/results/stage2/metrics.json",
            },
        },
    }


def _stage4_metrics() -> dict:
    return {
        "stage_name": STAGE4,
        "rmsd_mean": 30.4,
        "apo_rmsd_mean": 31.2,
        "holo_rmsd_mean": 29.6,
    }


def _stage5_metrics() -> dict:
    return {
        "stage_name": STAGE5,
        "rmsd_mean": 0.94,
    }


def _stage4_manifest() -> dict:
    return {
        "stage_name": STAGE4,
        "stage_artifact_dir": "/workspace/project/results/stage4",
        "mirrored_to_root": True,
        "canonical_artifact_paths": dict(CANONICAL),
        "package_changes": [],
        "code_entrypoints": [
            "/workspace/project/results/stage4/generated/stage4_research_exploration.py",
        ],
        "final_status": "success",
        "validation": {
            "validator_script": "/workspace/project/results/stage4/validate_stage4_artifacts.py",
            "validation_report_path": "/workspace/project/results/stage4/stage4_validation_report.json",
            "validator_status": "passed",
            "validator_exit_code": 0,
        },
        "stage_evidence": {
            "exploration_manifest": {
                "exploration_type": "head_replacement_with_conditional_latent_ensemble",
                "modification": "stage4 architectural exploration",
            },
            "novelty_note": {
                "summary": "Stage 4 explores a research-oriented modification beyond tuning."
            },
            "multi_dataset_validation": {
                "summary": "broader validation",
                "rows": [
                    {
                        "dataset_id": "apo_holo_paired_set",
                        "metric_name": "rmsd_mean",
                        "value": 30.4,
                    },
                    {
                        "dataset_id": "protein_structure_aux_set",
                        "metric_name": "rmsd_mean",
                        "value": 32.1,
                    },
                ],
            },
        },
    }


def _stage5_manifest(
    *,
    validator_status: str = "passed",
    validator_exit_code=0,
) -> dict:
    return {
        "stage_name": STAGE5,
        "stage_artifact_dir": "/workspace/project/results/stage5",
        "mirrored_to_root": True,
        "canonical_artifact_paths": dict(CANONICAL),
        "package_changes": [],
        "code_entrypoints": [
            "/workspace/project/results/stage5/generated/stage5_component_ablation.py",
            "/workspace/project/results/stage5/validate_stage5_artifacts.py",
        ],
        "final_status": "success",
        "validation": {
            "validator_script": "/workspace/project/results/stage5/validate_stage5_artifacts.py",
            "validation_report_path": "/workspace/project/results/stage5/stage5_validation_report.json",
            "validator_status": validator_status,
            "validator_exit_code": validator_exit_code,
        },
        "stage_evidence": {
            "ablation_table": [
                {
                    "component": "full_model",
                    "rmsd_mean": 0.94,
                    "delta_vs_full": 0.0,
                }
            ],
            "component_comparison": {
                "full_model": {
                    "signal": 0.0,
                    "interpretation": "reference variant",
                }
            },
            "controlled_fairness_check": {
                "same_dataset": True,
                "same_budget": True,
                "summary": "All ablations reuse the same dataset and budget.",
            },
        },
    }


def _passing_report(stage_name: str, metrics: dict) -> dict:
    return {
        "status": "passed",
        "ok": True,
        "stage_name": stage_name,
        "errors": {},
        "missing": [],
        "invalid": [],
        "schema_errors": [],
        "metrics_verified": {
            key: value
            for key, value in metrics.items()
            if isinstance(value, (int, float)) and not isinstance(value, bool)
        },
    }


def _artifacts(tmp_path: Path) -> dict:
    results = tmp_path / "results"
    return {
        "metrics_json": str(results / "metrics.json"),
        "dataset_manifest_json": str(results / "dataset_manifest.json"),
        "run_manifest_json": str(results / "run_manifest.json"),
        "report_md": str(results / "report.md"),
    }


def _write_root_stage_files(
    tmp_path: Path,
    *,
    metrics_payload: dict,
    dataset_manifest: dict,
    run_manifest: dict,
) -> None:
    results = tmp_path / "results"
    _write_json(results / "metrics.json", metrics_payload)
    _write_json(results / "dataset_manifest.json", dataset_manifest)
    _write_json(results / "run_manifest.json", run_manifest)
    _write_text(results / "report.md", "# report\n")
    if str(dataset_manifest.get("stage_name", "") or "").strip() == STAGE2:
        _write_json(
            results / "stage2" / "dataset_selection_plan.json",
            _stage2_selection_plan(),
        )


def test_metrics_probe_accepts_nested_metric_value_objects():
    probe = validate_artifact_content(
        "metrics_json",
        json.dumps(
            {
                "stage_name": "stage1_basic_validation",
                "metrics": {
                    "rmsd_mean": {
                        "value": 1.23,
                        "higher_is_better": False,
                        "unit": "normalized_ca_rmsd",
                    }
                },
            }
        ),
        current_stage="stage1_basic_validation",
    )

    assert probe["ready"] is True
    assert probe["has_numeric_metrics"] is True
    assert probe["error"] == ""


def test_stage2_atomicity_fails_when_manifest_claims_pass_but_validator_script_is_missing(
    tmp_path,
    monkeypatch,
):
    monkeypatch.chdir(tmp_path)
    metrics = _stage2_metrics()
    _write_root_stage_files(
        tmp_path,
        metrics_payload=metrics,
        dataset_manifest=_dataset_manifest(STAGE2),
        run_manifest=_stage2_manifest(),
    )
    _write_json(
        tmp_path / "results" / "stage2" / "stage2_validation_report.json",
        _passing_report(STAGE2, metrics),
    )

    summary = build_artifact_validation_summary(
        _artifacts(tmp_path),
        current_stage=STAGE2,
    )

    assert summary["ready"] is False
    assert "run_manifest_json" in summary["invalid"]
    validation = summary["details"]["run_manifest_json"]["validation"]
    assert validation["ready"] is False
    assert "validator_script_file_missing" in validation["errors"]


def test_stage1_atomicity_keeps_explicit_validator_report_expectation_visible(
    tmp_path,
    monkeypatch,
):
    monkeypatch.chdir(tmp_path)
    _write_root_stage_files(
        tmp_path,
        metrics_payload={
            "stage_name": "stage1_basic_validation",
            "metrics": {"rmsd_mean": {"value": 1.23}},
        },
        dataset_manifest=_stage1_dataset_manifest(),
        run_manifest=_stage1_manifest(),
    )

    summary = build_artifact_validation_summary(
        _artifacts(tmp_path),
        current_stage="stage1_basic_validation",
    )

    assert summary["ready"] is False
    assert "run_manifest_json" in summary["invalid"]
    validation = summary["details"]["run_manifest_json"]["validation"]
    assert validation["ready"] is False
    assert "validator_script_missing" in validation["errors"]


def test_stage1_artifact_validation_contract_keeps_summary_level_capture_visible():
    contract = build_stage_artifact_validation_contract("stage1_basic_validation")
    validation_capture = contract["run_manifest_contract"]["validation_capture"]

    assert validation_capture["location"] == "validation"
    assert validation_capture["required_fields"] == [
        "validator_script",
        "validation_report_path",
        "validator_status",
        "validator_exit_code",
    ]
    assert validation_capture["manifest_required_fields"] == []
    assert validation_capture["enforced_by"] == "artifact_validation_summary"


def test_stage2_atomicity_rejects_stage1_root_run_manifest_carryover_as_missing_stage2_evidence(
    tmp_path,
    monkeypatch,
):
    monkeypatch.chdir(tmp_path)
    metrics = _stage2_metrics()
    _write_root_stage_files(
        tmp_path,
        metrics_payload=metrics,
        dataset_manifest=_dataset_manifest(STAGE2),
        run_manifest=_stage1_manifest(),
    )

    summary = build_artifact_validation_summary(
        _artifacts(tmp_path),
        current_stage=STAGE2,
    )

    run_manifest = summary["details"]["run_manifest_json"]

    assert summary["ready"] is False
    assert "run_manifest_json" in summary["invalid"]
    assert (
        "stage_name_mismatch:stage1_basic_validation->stage2_real_dataset_validation"
        in run_manifest["validation_errors"]
    )
    assert run_manifest["stage_evidence_ready"] is False
    assert "stage2_artifact_validation" in run_manifest["stage_evidence_missing_fields"]
    assert "hypothesis_faithful_validation" in run_manifest["stage_evidence_missing_fields"]


def test_stage2_atomicity_passes_only_with_real_script_report_and_manifest_alignment(
    tmp_path,
    monkeypatch,
):
    monkeypatch.chdir(tmp_path)
    metrics = _stage2_metrics()
    _write_root_stage_files(
        tmp_path,
        metrics_payload=metrics,
        dataset_manifest=_dataset_manifest(STAGE2),
        run_manifest=_stage2_manifest(),
    )
    _write_text(
        tmp_path / "results" / "stage2" / "validate_stage2_artifacts.py",
        "print('ok')\n",
    )
    _write_json(
        tmp_path / "results" / "stage2" / "stage2_validation_report.json",
        _passing_report(STAGE2, metrics),
    )

    summary = build_artifact_validation_summary(
        _artifacts(tmp_path),
        current_stage=STAGE2,
    )

    assert summary["ready"] is True
    assert summary["invalid"] == []
    assert summary["details"]["run_manifest_json"]["validation"]["ready"] is True


def test_stage2_metrics_probe_accepts_nested_numeric_metrics():
    payload = {
        "baseline": {
            "rmsd_mean": 5.5,
            "fold_rmsd_values": [5.4, 5.6],
        },
        "comparative_signal": {
            "absolute_improvement_rmsd_mean": 1.7,
        },
        "subset_metrics": {
            "apo": {
                "baseline": {"mean": 5.6},
            }
        },
    }

    probe = validate_artifact_content(
        "metrics_json",
        json.dumps(payload),
        current_stage=STAGE2,
    )

    assert probe["ready"] is True
    assert probe["has_numeric_metrics"] is True
    assert probe["error"] == ""


def test_generated_stage2_validator_writes_report_and_unlocks_host_gate(
    tmp_path,
    monkeypatch,
):
    monkeypatch.chdir(tmp_path)
    metrics = _stage2_metrics()
    _write_root_stage_files(
        tmp_path,
        metrics_payload=metrics,
        dataset_manifest=_dataset_manifest(STAGE2),
        run_manifest=_stage2_manifest(),
    )
    validator_script = tmp_path / "results" / "stage2" / "validate_stage2_artifacts.py"
    _write_text(
        tmp_path / "results" / "stage2" / "generated" / "retrieval_conditioned_two_state_stage2.py",
        (
            "class ConditionalLatentEnsembleHead:\n"
            "    pass\n"
            'STATE_TO_INDEX = {"apo": 0, "holo": 1}\n'
            "def rmsd_after_alignment(predicted, target):\n"
            "    return 0.0\n"
            "baseline_rmsd_mean = 2.8\n"
            "improvement_rmsd_mean = 0.2\n"
        ),
    )
    _write_text(
        validator_script,
        build_stage2_validator_script_text(),
    )

    proc = subprocess.run(
        [sys.executable, str(validator_script)],
        cwd=tmp_path,
        env={
            **os.environ,
            "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
        },
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, proc.stderr or proc.stdout
    report_path = tmp_path / "results" / "stage2" / "stage2_validation_report.json"
    assert report_path.exists()
    report_payload = json.loads(report_path.read_text(encoding="utf-8"))
    assert report_payload["status"] == "passed"
    assert report_payload["ok"] is True
    assert report_payload["metrics_verified"]["rmsd_mean"] == metrics["rmsd_mean"]

    summary = build_artifact_validation_summary(
        _artifacts(tmp_path),
        current_stage=STAGE2,
    )

    assert summary["ready"] is True
    assert summary["invalid"] == []
    assert summary["details"]["run_manifest_json"]["validation"]["ready"] is True


def test_generated_stage2_validator_normalizes_legacy_top_level_hypothesis_alias(
    tmp_path,
    monkeypatch,
):
    monkeypatch.chdir(tmp_path)
    metrics = _stage2_metrics()
    run_manifest = _stage2_manifest()
    top_level_payload = run_manifest["stage_evidence"].pop(
        "hypothesis_faithful_validation"
    )
    run_manifest["hypothesis_faithful_validation"] = top_level_payload
    _write_root_stage_files(
        tmp_path,
        metrics_payload=metrics,
        dataset_manifest=_dataset_manifest(STAGE2),
        run_manifest=run_manifest,
    )
    validator_script = tmp_path / "results" / "stage2" / "validate_stage2_artifacts.py"
    _write_text(
        tmp_path / "results" / "stage2" / "generated" / "retrieval_conditioned_two_state_stage2.py",
        (
            "class ConditionalLatentEnsembleHead:\n"
            "    pass\n"
            'STATE_TO_INDEX = {"apo": 0, "holo": 1}\n'
            "def rmsd_after_alignment(predicted, target):\n"
            "    return 0.0\n"
            "baseline_rmsd_mean = 2.8\n"
            "improvement_rmsd_mean = 0.2\n"
        ),
    )
    _write_text(
        validator_script,
        build_stage2_validator_script_text(),
    )

    proc = subprocess.run(
        [sys.executable, str(validator_script)],
        cwd=tmp_path,
        env={
            **os.environ,
            "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
        },
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, proc.stderr or proc.stdout
    normalized_run_manifest = json.loads(
        (tmp_path / "results" / "run_manifest.json").read_text(encoding="utf-8")
    )
    assert "hypothesis_faithful_validation" not in normalized_run_manifest
    assert (
        normalized_run_manifest["stage_evidence"]["hypothesis_faithful_validation"][
            "status"
        ]
        == "passed"
    )


def test_stage2_run_manifest_rejects_top_level_hypothesis_faithful_validation_alias():
    run_manifest = _stage2_manifest()
    top_level_payload = run_manifest["stage_evidence"].pop(
        "hypothesis_faithful_validation"
    )
    run_manifest["hypothesis_faithful_validation"] = top_level_payload

    validation = validate_run_manifest_payload(
        run_manifest,
        current_stage=STAGE2,
    )

    assert validation["ready"] is False
    assert (
        "stage2_real_dataset_validation_top_level_hypothesis_faithful_validation_not_allowed"
        in validation["errors"]
    )


def test_stage1_run_manifest_accepts_object_code_entrypoints_with_path_field():
    run_manifest = _stage1_manifest()
    run_manifest["canonical_artifact_paths"] = {
        "metrics_json": "/workspace/project/results/demo_scope/metrics.json",
        "dataset_manifest_json": "/workspace/project/results/demo_scope/dataset_manifest.json",
        "run_manifest_json": "/workspace/project/results/demo_scope/run_manifest.json",
        "report_md": "/workspace/project/results/demo_scope/report.md",
    }
    run_manifest["stage_artifact_dir"] = "/workspace/project/results/demo_scope/stage1"
    run_manifest["code_entrypoints"] = [
        {
            "path": "/workspace/project/results/demo_scope/stage1/generated/run_stage1_experiment.py",
            "role": "stage_owned_entrypoint",
            "command": "/opt/conda/bin/python /workspace/project/results/demo_scope/stage1/generated/run_stage1_experiment.py",
        }
    ]

    validation = validate_run_manifest_payload(
        run_manifest,
        current_stage="stage1_basic_validation",
    )

    assert validation["ready"] is True
    assert validation["errors"] == []
    assert validation["code_entrypoints"] == [
        "/workspace/project/results/demo_scope/stage1/generated/run_stage1_experiment.py"
    ]


def test_stage1_evidence_rows_accept_non_metric_rows_without_fabricated_metric_fields():
    validation = validate_evidence_rows_payload(
        _stage1_evidence_rows_payload(),
        current_stage="stage1_basic_validation",
    )

    assert validation["ready"] is True
    assert validation["errors"] == []
    assert validation["evidence_rows"][1]["row_type"] == "parameter_row"
    assert validation["evidence_rows"][1]["recommended_usage"] == "diagnostic_only"
    assert validation["evidence_rows"][2]["row_type"] == "limitation_row"
    assert "metric_name" not in validation["evidence_rows"][2]


def test_stage2_evidence_rows_require_comparison_metadata_for_paired_rows():
    validation = validate_evidence_rows_payload(
        _stage2_evidence_rows_payload(include_fairness_note=False),
        current_stage=STAGE2,
        validation_design_review={
            "claimability_rules": {
                "precedence": [
                    "none_if",
                    "diagnostic_only_if",
                    "appendix_only_if",
                    "supporting_only_if",
                    "main_text_candidate_requires",
                ],
                "default": "diagnostic_only",
                "missing_required_metadata": "diagnostic_only",
                "none_if": [],
                "diagnostic_only_if": ["comparison_metadata_incomplete"],
                "appendix_only_if": [],
                "supporting_only_if": [],
                "main_text_candidate_requires": [
                    "host_observed_runtime_verified",
                    "host_derived_review_facets_not_blocked",
                ],
            }
        },
        runtime_fingerprint={
            "verification_status": "verified",
            "critical_runtime_fields": [
                "dataset_hash",
                "entrypoint",
                "command_line",
                "config_hash",
            ],
            "missing_critical_fields": [],
            "host_observed": {
                "entrypoint": "/workspace/project/results/stage2/generated/run_stage2.py",
                "command_line": "python run_stage2.py --real-data",
            },
        },
        review_facets={
            "runtime_conformance_verdict": {"status": "passed"},
            "method_contract_verdict": {"status": "passed"},
            "dataset_eligibility_verdict": {"status": "passed"},
            "evidence_admissibility_verdict": {"status": "passed"},
        },
    )

    assert validation["ready"] is True
    assert validation["promotion_ready"] is False
    assert (
        "stage2_real_dataset_validation_evidence_rows_comparison_metadata_incomplete"
        in validation["promotion_blockers"]
    )
    paired_row = validation["evidence_rows"][1]
    assert paired_row["host_claimability_tier"] == "diagnostic_only"
    assert paired_row["recommended_usage"] == "diagnostic_only"
    assert paired_row["promotion_status"] == "rejected_for_claim"
    assert paired_row["retain_for_diagnostics"] is True
    assert (
        "stage2_real_dataset_validation_evidence_rows_row_1_paired_row_missing_fairness_note"
        in paired_row["promotion_blockers"]
    )


def test_evidence_rows_host_overwrites_executor_supplied_claimability_fields():
    payload = _stage2_evidence_rows_payload()
    payload["evidence_rows"][0]["host_claimability_tier"] = "main_text_candidate"
    payload["evidence_rows"][0]["recommended_usage"] = "main"
    payload["evidence_rows"][0]["promotion_status"] = "validated_main_candidate"
    payload["evidence_rows"][0]["retain_for_diagnostics"] = False

    validation = validate_evidence_rows_payload(
        payload,
        current_stage=STAGE2,
    )

    first_row = validation["evidence_rows"][0]

    assert validation["ready"] is True
    assert first_row["host_claimability_tier"] == "diagnostic_only"
    assert first_row["recommended_usage"] == "diagnostic_only"
    assert first_row["promotion_status"] == "validated_diagnostic"
    assert first_row["retain_for_diagnostics"] is True


def test_evidence_rows_host_overwrites_executor_supplied_paper_role_hint():
    payload = _stage2_evidence_rows_payload()
    payload["evidence_rows"][1]["paper_role_hint"] = "appendix"

    validation = validate_evidence_rows_payload(
        payload,
        current_stage=STAGE2,
        validation_design_review={
            "claimability_rules": {
                "precedence": [
                    "none_if",
                    "diagnostic_only_if",
                    "appendix_only_if",
                    "supporting_only_if",
                    "main_text_candidate_requires",
                ],
                "default": "diagnostic_only",
                "missing_required_metadata": "diagnostic_only",
                "none_if": [],
                "diagnostic_only_if": ["critical_runtime_fields_unverified"],
                "appendix_only_if": [],
                "supporting_only_if": [],
                "main_text_candidate_requires": [
                    "host_observed_runtime_verified",
                    "host_derived_review_facets_not_blocked",
                ],
            }
        },
        runtime_fingerprint={
            "verification_status": "verified",
            "critical_runtime_fields": [
                "dataset_hash",
                "entrypoint",
                "command_line",
                "config_hash",
            ],
            "missing_critical_fields": [],
            "host_observed": {
                "entrypoint": "/workspace/project/results/stage2/generated/run_stage2.py",
                "command_line": "python run_stage2.py --real-data",
            },
        },
        review_facets={
            "runtime_conformance_verdict": {"status": "passed"},
            "method_contract_verdict": {"status": "passed"},
            "dataset_eligibility_verdict": {"status": "passed"},
            "evidence_admissibility_verdict": {"status": "passed"},
        },
    )

    paired_row = validation["evidence_rows"][1]

    assert validation["ready"] is True
    assert paired_row["paper_role_hint"] == "main"
    assert paired_row["recommended_usage"] == "main"
    assert paired_row["promotion_status"] == "validated_main_candidate"


def test_evidence_rows_claimability_rules_reject_preflight_only_runtime_path():
    validation = validate_evidence_rows_payload(
        _stage2_evidence_rows_payload(),
        current_stage=STAGE2,
        validation_design_review={
            "method_contract": {
                "runtime_evidence_required": [
                    "dataset_hash",
                    "entrypoint",
                    "command_line",
                    "config_hash",
                ],
                "forbidden_substitutions": [
                    "proxy backbone on scientific path",
                ],
                "forbidden_shortcuts": [
                    "engineering-preflight-only success promoted as scientific evidence",
                ],
            },
            "engineering_preflight_policy": {
                "non_admissible_for_scientific_transition": True,
            },
            "claimability_rules": {
                "precedence": [
                    "none_if",
                    "diagnostic_only_if",
                    "appendix_only_if",
                    "supporting_only_if",
                    "main_text_candidate_requires",
                ],
                "default": "diagnostic_only",
                "missing_required_metadata": "diagnostic_only",
                "none_if": ["engineering_preflight_only"],
                "diagnostic_only_if": [],
                "appendix_only_if": [],
                "supporting_only_if": [],
                "main_text_candidate_requires": [],
            },
        },
        runtime_fingerprint={
            "verification_status": "verified",
            "critical_runtime_fields": [
                "dataset_hash",
                "entrypoint",
                "command_line",
                "config_hash",
            ],
            "missing_critical_fields": [],
            "host_observed": {
                "entrypoint": "/workspace/project/results/stage2/generated/stage2_smoke_preflight.py",
                "command_line": "python stage2_smoke_preflight.py --smoke-run",
            },
        },
    )

    assert validation["ready"] is True
    assert validation["promotion_ready"] is False
    for row in validation["evidence_rows"]:
        assert row["host_claimability_tier"] == "none"
        assert row["recommended_usage"] == "diagnostic_only"
        assert row["promotion_status"] == "rejected_for_claim"
        assert row["retain_for_diagnostics"] is True


def test_artifact_validation_summary_reads_stage_local_evidence_rows_sidecar(
    tmp_path,
    monkeypatch,
):
    monkeypatch.chdir(tmp_path)
    metrics = _stage2_metrics()
    _write_root_stage_files(
        tmp_path,
        metrics_payload=metrics,
        dataset_manifest=_dataset_manifest(STAGE2),
        run_manifest=_stage2_manifest(),
    )
    _write_text(
        tmp_path / "results" / "stage2" / "validate_stage2_artifacts.py",
        "print('ok')\n",
    )
    _write_json(
        tmp_path / "results" / "stage2" / "stage2_validation_report.json",
        _passing_report(STAGE2, metrics),
    )
    _write_json(
        tmp_path / "results" / "stage2" / "evidence_rows.json",
        _stage2_evidence_rows_payload(),
    )

    summary = build_artifact_validation_summary(
        _artifacts(tmp_path),
        current_stage=STAGE2,
        validation_design_review={
            "claimability_rules": {
                "precedence": [
                    "none_if",
                    "diagnostic_only_if",
                    "appendix_only_if",
                    "supporting_only_if",
                    "main_text_candidate_requires",
                ],
                "default": "diagnostic_only",
                "missing_required_metadata": "diagnostic_only",
                "none_if": [],
                "diagnostic_only_if": ["critical_runtime_fields_unverified"],
                "appendix_only_if": [],
                "supporting_only_if": [],
                "main_text_candidate_requires": [
                    "host_observed_runtime_verified",
                    "host_derived_review_facets_not_blocked",
                ],
            }
        },
        runtime_fingerprint={
            "verification_status": "verified",
            "critical_runtime_fields": [
                "dataset_hash",
                "entrypoint",
                "command_line",
                "config_hash",
            ],
            "missing_critical_fields": [],
            "host_observed": {
                "entrypoint": "/workspace/project/results/stage2/generated/run_stage2.py",
                "command_line": "python run_stage2.py --real-data",
            },
        },
        review_facets={
            "runtime_conformance_verdict": {"status": "passed"},
            "method_contract_verdict": {"status": "passed"},
            "dataset_eligibility_verdict": {"status": "passed"},
            "evidence_admissibility_verdict": {"status": "passed"},
        },
    )

    evidence_rows = summary["details"]["evidence_rows_json"]

    assert summary["ready"] is True
    assert evidence_rows["path"] == build_stage_evidence_rows_path(STAGE2)
    assert evidence_rows["present"] is True
    assert evidence_rows["ready"] is True
    assert evidence_rows["promotion_ready"] is True
    assert evidence_rows["missing_row_types"] == []
    assert evidence_rows["evidence_rows"][1]["promotion_status"] == "validated_main_candidate"


def test_stage2_run_manifest_rejects_duplicate_top_level_stage2_artifact_validation_alias():
    run_manifest = _stage2_manifest()
    run_manifest["stage2_artifact_validation"] = json.loads(
        json.dumps(run_manifest["stage_evidence"]["stage2_artifact_validation"])
    )

    validation = validate_run_manifest_payload(
        run_manifest,
        current_stage=STAGE2,
    )

    assert validation["ready"] is False
    assert (
        "stage2_real_dataset_validation_top_level_stage2_artifact_validation_not_allowed"
        in validation["errors"]
    )


def test_stage2_run_manifest_rejects_duplicate_top_level_hypothesis_faithful_validation_alias():
    run_manifest = _stage2_manifest()
    run_manifest["hypothesis_faithful_validation"] = json.loads(
        json.dumps(run_manifest["stage_evidence"]["hypothesis_faithful_validation"])
    )

    validation = validate_run_manifest_payload(
        run_manifest,
        current_stage=STAGE2,
    )

    assert validation["ready"] is False
    assert (
        "stage2_real_dataset_validation_top_level_hypothesis_faithful_validation_not_allowed"
        in validation["errors"]
    )


def test_stage2_run_manifest_rejects_legacy_hypothesis_faithful_payload_shape():
    run_manifest = _stage2_manifest()
    run_manifest["stage_evidence"]["hypothesis_faithful_validation"] = {
        "core_hypothesis_components_executed": ["encoder"]
    }

    validation = validate_run_manifest_payload(
        run_manifest,
        current_stage=STAGE2,
    )

    assert validation["ready"] is False
    assert (
        "stage2_real_dataset_validation_hypothesis_faithful_validation_status_invalid"
        in validation["errors"]
    )
    assert (
        "stage2_real_dataset_validation_hypothesis_faithful_validation_summary_missing"
        in validation["errors"]
    )


def test_stage2_run_manifest_accepts_structured_failed_method_faithfulness_payload():
    run_manifest = _stage2_manifest()
    run_manifest["stage_evidence"]["hypothesis_faithful_validation"] = {
        "status": "failed_method_faithfulness",
        "core_hypothesis_components": ["component_a", "component_b"],
        "executed_components": ["component_a", "component_b"],
        "missing_critical_components": ["faithful_bioemu_backbone"],
        "proxy_or_placeholder_components": ["toy_coordinate_decoder"],
        "evidence": {
            "entrypoints": [
                "/workspace/project/results/stage2/generated/retrieval_conditioned_two_state_stage2.py"
            ],
            "metrics": {"rmsd_mean": 2.8},
        },
        "summary": "The run is truthful and structured, but it is still a toy path.",
    }

    validation = validate_run_manifest_payload(
        run_manifest,
        current_stage=STAGE2,
    )

    assert validation["ready"] is True
    assert validation["errors"] == []


def test_stage2_run_manifest_normalizes_truthful_failed_method_alias_payload():
    run_manifest = _stage2_manifest()
    run_manifest["stage_evidence"]["hypothesis_faithful_validation"] = {
        "status": "failed_method_faithfulness",
        "core_hypothesis_components_executed": ["component_a", "component_b"],
        "components_not_executed": ["faithful_bioemu_backbone"],
        "proxy_or_placeholder_components_used": ["toy_coordinate_decoder"],
        "numeric_metrics": {"rmsd_mean": 2.8},
        "faithfulness_assessment": "The run is structured but still uses toy components.",
    }

    validation = validate_run_manifest_payload(
        run_manifest,
        current_stage=STAGE2,
    )

    normalized = validation["stage_evidence"]["hypothesis_faithful_validation"]

    assert validation["ready"] is True
    assert normalized["core_hypothesis_components"] == ["component_a", "component_b"]
    assert normalized["executed_components"] == ["component_a", "component_b"]
    assert normalized["missing_critical_components"] == ["faithful_bioemu_backbone"]
    assert normalized["proxy_or_placeholder_components"] == ["toy_coordinate_decoder"]
    assert normalized["summary"] == "The run is structured but still uses toy components."
    assert normalized["evidence"]["metrics"] == {"rmsd_mean": 2.8}


def test_stage2_run_manifest_normalizes_overdeclared_failed_method_core_components():
    run_manifest = _stage2_manifest()
    run_manifest["stage_evidence"]["hypothesis_faithful_validation"] = {
        "status": "failed_method_faithfulness",
        "core_hypothesis_components": [
            "component_a",
            "component_b",
            "faithful_bioemu_backbone",
        ],
        "executed_components": ["component_a", "component_b"],
        "missing_critical_components": ["multi_family_split"],
        "proxy_or_placeholder_components": ["toy_coordinate_decoder"],
        "evidence": {
            "entrypoints": [
                "/workspace/project/results/stage2/generated/retrieval_conditioned_two_state_stage2.py"
            ],
            "metrics": {"rmsd_mean": 2.8},
        },
        "summary": "The run is structured but still uses toy components.",
    }

    validation = validate_run_manifest_payload(
        run_manifest,
        current_stage=STAGE2,
    )

    normalized = validation["stage_evidence"]["hypothesis_faithful_validation"]

    assert validation["ready"] is True
    assert validation["errors"] == []
    assert normalized["core_hypothesis_components"] == [
        "component_a",
        "component_b",
    ]
    assert normalized["missing_critical_components"] == [
        "multi_family_split",
        "faithful_bioemu_backbone",
    ]


def test_stage2_run_manifest_accepts_structured_metric_mapping_in_hypothesis_faithful_evidence():
    run_manifest = _stage2_manifest()
    run_manifest["stage_evidence"]["hypothesis_faithful_validation"]["evidence"][
        "metrics"
    ] = {
        "primary_metric": "rmsd_mean",
        "baseline_rmsd_mean": 0.75,
        "proposed_rmsd_mean": 0.68,
        "delta_rmsd_mean": -0.07,
    }

    validation = validate_run_manifest_payload(
        run_manifest,
        current_stage=STAGE2,
    )

    assert validation["ready"] is True
    assert validation["errors"] == []


def test_stage2_dataset_manifest_rejects_stage_local_canonical_paths():
    manifest = _dataset_manifest(STAGE2)
    manifest["canonical_artifact_paths"] = {
        "metrics_json": "/workspace/project/results/stage2/metrics.json",
        "dataset_manifest_json": "/workspace/project/results/stage2/dataset_manifest.json",
        "run_manifest_json": "/workspace/project/results/stage2/run_manifest.json",
        "report_md": "/workspace/project/results/stage2/report.md",
    }

    validation = validate_dataset_manifest_payload(
        manifest,
        current_stage=STAGE2,
    )

    assert validation["ready"] is False
    assert "canonical_artifact_paths_mismatch:metrics_json" in validation["errors"]
    assert (
        "canonical_artifact_paths_mismatch:dataset_manifest_json"
        in validation["errors"]
    )


def test_generated_stage2_validator_normalizes_stage_local_contract_shapes_into_canonical_scope(
    tmp_path,
    monkeypatch,
):
    monkeypatch.chdir(tmp_path)
    metrics = _stage2_metrics()
    dataset_manifest = _dataset_manifest(STAGE2)
    dataset_manifest["canonical_artifact_paths"] = {
        "metrics_json": "/workspace/project/results/stage2/metrics.json",
        "dataset_manifest_json": "/workspace/project/results/stage2/dataset_manifest.json",
        "run_manifest_json": "/workspace/project/results/stage2/run_manifest.json",
        "report_md": "/workspace/project/results/stage2/report.md",
    }
    run_manifest = _stage2_manifest()
    top_level_payload = run_manifest["stage_evidence"].pop(
        "hypothesis_faithful_validation"
    )
    run_manifest["hypothesis_faithful_validation"] = top_level_payload
    _write_root_stage_files(
        tmp_path,
        metrics_payload=metrics,
        dataset_manifest=dataset_manifest,
        run_manifest=run_manifest,
    )
    validator_script = tmp_path / "results" / "stage2" / "validate_stage2_artifacts.py"
    _write_text(
        tmp_path / "results" / "stage2" / "generated" / "retrieval_conditioned_two_state_stage2.py",
        (
            "class ConditionalLatentEnsembleHead:\n"
            "    pass\n"
            'STATE_TO_INDEX = {"apo": 0, "holo": 1}\n'
            "def rmsd_after_alignment(predicted, target):\n"
            "    return 0.0\n"
            "baseline_rmsd_mean = 2.8\n"
            "improvement_rmsd_mean = 0.2\n"
        ),
    )
    _write_text(
        validator_script,
        build_stage2_validator_script_text(),
    )

    proc = subprocess.run(
        [sys.executable, str(validator_script)],
        cwd=tmp_path,
        env={
            **os.environ,
            "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
        },
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, proc.stderr or proc.stdout
    report_path = tmp_path / "results" / "stage2" / "stage2_validation_report.json"
    report_payload = json.loads(report_path.read_text(encoding="utf-8"))
    assert report_payload["status"] == "passed"
    normalized_dataset_manifest = json.loads(
        (tmp_path / "results" / "dataset_manifest.json").read_text(encoding="utf-8")
    )
    assert normalized_dataset_manifest["canonical_artifact_paths"] == CANONICAL


def test_generated_stage2_validator_rejects_duplicate_top_level_stage2_alias(
    tmp_path,
    monkeypatch,
):
    monkeypatch.chdir(tmp_path)
    metrics = _stage2_metrics()
    run_manifest = _stage2_manifest()
    run_manifest["stage2_artifact_validation"] = json.loads(
        json.dumps(run_manifest["stage_evidence"]["stage2_artifact_validation"])
    )
    _write_root_stage_files(
        tmp_path,
        metrics_payload=metrics,
        dataset_manifest=_dataset_manifest(STAGE2),
        run_manifest=run_manifest,
    )
    validator_script = tmp_path / "results" / "stage2" / "validate_stage2_artifacts.py"
    _write_text(
        tmp_path / "results" / "stage2" / "generated" / "retrieval_conditioned_two_state_stage2.py",
        (
            "class ConditionalLatentEnsembleHead:\n"
            "    pass\n"
            'STATE_TO_INDEX = {"apo": 0, "holo": 1}\n'
            "def rmsd_after_alignment(predicted, target):\n"
            "    return 0.0\n"
            "baseline_rmsd_mean = 2.8\n"
            "improvement_rmsd_mean = 0.2\n"
        ),
    )
    _write_text(
        validator_script,
        build_stage2_validator_script_text(),
    )

    proc = subprocess.run(
        [sys.executable, str(validator_script)],
        cwd=tmp_path,
        env={
            **os.environ,
            "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
        },
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, proc.stderr or proc.stdout
    normalized_run_manifest = json.loads(
        (tmp_path / "results" / "run_manifest.json").read_text(encoding="utf-8")
    )
    assert "stage2_artifact_validation" not in normalized_run_manifest
    assert (
        normalized_run_manifest["stage_evidence"]["stage2_artifact_validation"][
            "validator_status"
        ]
        == "passed"
    )


def test_stage2_atomicity_rejects_dataset_manifest_identity_drift_outside_fixed_candidate(
    tmp_path,
    monkeypatch,
):
    monkeypatch.chdir(tmp_path)
    metrics = _stage2_metrics()
    drifted_manifest = _dataset_manifest(STAGE2)
    drifted_manifest["data_source"] = {
        **drifted_manifest["data_source"],
        "dataset_name": "apo_holo_paired_set_small_real_adenylate_kinase",
        "dataset_id": "4AKE_1AKE_chain_split",
        "url": "https://www.rcsb.org/structure/4AKE",
    }
    drifted_manifest["description"] = (
        "Held-out adenylate kinase apo/holo subset recorded as if it were the base dataset identity."
    )
    drifted_manifest["split"] = {
        "train_chains": ["A"],
        "heldout_chains": ["B"],
    }
    _write_root_stage_files(
        tmp_path,
        metrics_payload=metrics,
        dataset_manifest=drifted_manifest,
        run_manifest=_stage2_manifest(),
    )
    _write_text(
        tmp_path / "results" / "stage2" / "validate_stage2_artifacts.py",
        "print('ok')\n",
    )
    _write_json(
        tmp_path / "results" / "stage2" / "stage2_validation_report.json",
        _passing_report(STAGE2, metrics),
    )

    summary = build_artifact_validation_summary(
        _artifacts(tmp_path),
        current_stage=STAGE2,
    )

    dataset_manifest = summary["details"]["dataset_manifest_json"]

    assert summary["ready"] is False
    assert "dataset_manifest_json" in summary["invalid"]
    assert (
        "stage2_real_dataset_validation_selected_candidate_dataset_name_mismatch:"
        "apo_holo_paired_set_small_real_adenylate_kinase->protein_structures"
        in dataset_manifest["validation_errors"]
    )
    assert (
        "stage2_real_dataset_validation_selected_candidate_dataset_id_mismatch:"
        "4AKE_1AKE_chain_split->ai4s_datasets::protein_structures"
        in dataset_manifest["validation_errors"]
    )


def test_stage3_atomicity_fails_when_report_passes_but_manifest_remains_pending(
    tmp_path,
    monkeypatch,
):
    monkeypatch.chdir(tmp_path)
    metrics = _stage3_metrics()
    _write_root_stage_files(
        tmp_path,
        metrics_payload=metrics,
        dataset_manifest=_dataset_manifest(STAGE3),
        run_manifest=_stage3_manifest(
            validator_status="pending",
            validator_exit_code=None,
        ),
    )
    _write_text(tmp_path / "validate_stage3_artifacts.py", "print('ok')\n")
    _write_json(
        tmp_path / "results" / "stage3" / "stage3_validation_report.json",
        _passing_report(STAGE3, metrics),
    )

    summary = build_artifact_validation_summary(
        _artifacts(tmp_path),
        current_stage=STAGE3,
    )

    assert summary["ready"] is False
    assert "run_manifest_json" in summary["invalid"]
    validation = summary["details"]["run_manifest_json"]["validation"]
    assert validation["ready"] is False
    assert "validator_manifest_status_not_passed" in validation["errors"]
    assert validation["report_status"] == "passed"


def test_stage5_atomicity_fails_when_report_passes_but_manifest_remains_pending(
    tmp_path,
    monkeypatch,
):
    monkeypatch.chdir(tmp_path)
    metrics = _stage5_metrics()
    _write_root_stage_files(
        tmp_path,
        metrics_payload=metrics,
        dataset_manifest=_dataset_manifest(STAGE5),
        run_manifest=_stage5_manifest(
            validator_status="pending",
            validator_exit_code=None,
        ),
    )
    _write_text(
        tmp_path / "results" / "stage5" / "validate_stage5_artifacts.py",
        "print('ok')\n",
    )
    _write_json(
        tmp_path / "results" / "stage5" / "stage5_validation_report.json",
        _passing_report(STAGE5, metrics),
    )

    summary = build_artifact_validation_summary(
        _artifacts(tmp_path),
        current_stage=STAGE5,
    )

    assert summary["ready"] is False
    assert "run_manifest_json" in summary["invalid"]
    validation = summary["details"]["run_manifest_json"]["validation"]
    assert validation["ready"] is False
    assert "validator_manifest_status_not_passed" in validation["errors"]
    assert validation["report_status"] == "passed"


def test_stage3_atomicity_fails_when_validation_report_is_stale_against_current_artifacts(
    tmp_path,
    monkeypatch,
):
    monkeypatch.chdir(tmp_path)
    metrics = _stage3_metrics()
    _write_root_stage_files(
        tmp_path,
        metrics_payload=metrics,
        dataset_manifest=_dataset_manifest(STAGE3),
        run_manifest=_stage3_manifest(),
    )
    _write_text(tmp_path / "validate_stage3_artifacts.py", "print('ok')\n")
    report_path = tmp_path / "results" / "stage3" / "stage3_validation_report.json"
    _write_json(report_path, _passing_report(STAGE3, metrics))

    stale_time = time.time() - 30
    os.utime(report_path, (stale_time, stale_time))

    summary = build_artifact_validation_summary(
        _artifacts(tmp_path),
        current_stage=STAGE3,
    )

    assert summary["ready"] is False
    validation = summary["details"]["run_manifest_json"]["validation"]
    assert validation["ready"] is False
    assert "validation_report_stale_against_current_stage_artifacts" in validation["errors"]


def test_stage3_atomicity_passes_when_manifest_script_and_report_are_consistent(
    tmp_path,
    monkeypatch,
):
    monkeypatch.chdir(tmp_path)
    metrics = _stage3_metrics()
    _write_root_stage_files(
        tmp_path,
        metrics_payload=metrics,
        dataset_manifest=_dataset_manifest(STAGE3),
        run_manifest=_stage3_manifest(),
    )
    _write_text(tmp_path / "validate_stage3_artifacts.py", "print('ok')\n")
    _write_json(
        tmp_path / "results" / "stage3" / "stage3_validation_report.json",
        _passing_report(STAGE3, metrics),
    )

    summary = build_artifact_validation_summary(
        _artifacts(tmp_path),
        current_stage=STAGE3,
    )

    assert summary["ready"] is True
    assert summary["invalid"] == []
    assert summary["details"]["run_manifest_json"]["validation"]["ready"] is True


def test_stage5_atomicity_fails_when_validation_report_is_stale_against_current_artifacts(
    tmp_path,
    monkeypatch,
):
    monkeypatch.chdir(tmp_path)
    metrics = _stage5_metrics()
    _write_root_stage_files(
        tmp_path,
        metrics_payload=metrics,
        dataset_manifest=_dataset_manifest(STAGE5),
        run_manifest=_stage5_manifest(),
    )
    _write_text(
        tmp_path / "results" / "stage5" / "validate_stage5_artifacts.py",
        "print('ok')\n",
    )
    report_path = tmp_path / "results" / "stage5" / "stage5_validation_report.json"
    _write_json(report_path, _passing_report(STAGE5, metrics))

    stale_time = time.time() - 30
    os.utime(report_path, (stale_time, stale_time))

    summary = build_artifact_validation_summary(
        _artifacts(tmp_path),
        current_stage=STAGE5,
    )

    assert summary["ready"] is False
    validation = summary["details"]["run_manifest_json"]["validation"]
    assert validation["ready"] is False
    assert "validation_report_stale_against_current_stage_artifacts" in validation["errors"]


def test_stage2_openfold_cache_preserves_executable_contract_keys():
    repo_root = Path(__file__).resolve().parents[1]
    module_path = repo_root / "results" / "stage2" / "generated" / "openfold_real_cache.py"
    if not module_path.exists():
        pytest.skip(f"stage2 fixture module is missing: {module_path}")
    spec = importlib.util.spec_from_file_location("stage2_openfold_real_cache_test", module_path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)

    length = 3
    handcrafted_dim = 5

    class _DummyInputEmbedder:
        def __call__(self, tf, residue_index, msa):
            msa_emb = torch.arange(length * 24, dtype=tf.dtype, device=tf.device).reshape(1, 1, length, 24)
            pair_emb = torch.zeros((1, length, length, 16), dtype=tf.dtype, device=tf.device)
            return msa_emb, pair_emb

    class _DummyRecyclingEmbedder:
        def __call__(self, msa_first_row, pair_emb, zero_coords):
            rec_m = torch.full((1, length, 24), 0.25, dtype=msa_first_row.dtype, device=msa_first_row.device)
            rec_z = torch.full((1, length, length, 16), 0.5, dtype=pair_emb.dtype, device=pair_emb.device)
            return rec_m, rec_z

    class _DummyEvoformer:
        def __call__(self, msa_emb, pair_emb, msa_mask, pair_mask, chunk_size):
            pair_out = torch.full((1, length, length, 16), 1.5, dtype=msa_emb.dtype, device=msa_emb.device)
            single_out = torch.full((1, length, 32), 2.0, dtype=msa_emb.dtype, device=msa_emb.device)
            return None, pair_out, single_out

    class _DummyStructureModule:
        def __call__(self, representations, aatype, mask):
            atom14 = torch.zeros((1, 1, length, 14, 3), dtype=representations["single"].dtype, device=representations["single"].device)
            for index in range(length):
                atom14[0, 0, index, 0] = torch.tensor([index * 3.0, 0.0, 0.0], dtype=atom14.dtype, device=atom14.device)
                atom14[0, 0, index, 1] = torch.tensor([index * 3.0 + 1.0, 0.0, 0.0], dtype=atom14.dtype, device=atom14.device)
                atom14[0, 0, index, 2] = torch.tensor([index * 3.0 + 2.0, 0.0, 0.0], dtype=atom14.dtype, device=atom14.device)
            return {
                "angles": torch.zeros((1, 1, length, 7, 2), dtype=representations["single"].dtype, device=representations["single"].device),
                "positions": atom14,
                "frames": torch.zeros((1, 1, length, 4, 4), dtype=representations["single"].dtype, device=representations["single"].device),
            }

    class _DummyResidueConstants:
        restype_order_with_x = {"A": 0}
        restype_num = 20
        restypes = ["A"]
        restype_1to3 = {"A": "ALA"}
        unk_restype = "UNK"
        restype_name_to_atom14_names = {
            "ALA": ["N", "CA", "C"] + [""] * 11,
            "UNK": ["N", "CA", "C"] + [""] * 11,
        }

    cache = module.build_cache_features(
        handcrafted_features=np.ones((length, handcrafted_dim), dtype=np.float32),
        sequence="AAA",
        openfold_cache={
            "residue_constants": _DummyResidueConstants(),
            "input_embedder": _DummyInputEmbedder(),
            "recycling_embedder": _DummyRecyclingEmbedder(),
            "evoformer": _DummyEvoformer(),
            "structure_module": _DummyStructureModule(),
        },
        device=torch.device("cpu"),
    )

    assert cache["features"].shape == (length, handcrafted_dim + 99)
    assert cache["single_repr"].shape == (length, 32)
    assert cache["pair_mean"].shape == (length, 16)
    assert cache["recycling_single"].shape == (length, 24)
    assert cache["recycling_pair"].shape == (length, 24)
    assert cache["confidence"].shape == (length, 1)
    assert cache["mobility"].shape == (length, 1)
    assert cache["gate_logits"].shape == (length, 1)
    np.testing.assert_allclose(cache["recycling_pair"], cache["msa_first_row"])


def test_stage2_run_validator_uses_repo_module_entrypoint(monkeypatch):
    repo_root = Path(__file__).resolve().parents[1]
    module_path = repo_root / "results" / "stage2" / "generated" / "torsion_flow_real_stage2.py"
    if not module_path.exists():
        pytest.skip(f"stage2 fixture module is missing: {module_path}")
    generated_dir = module_path.parent
    if str(generated_dir) not in sys.path:
        sys.path.insert(0, str(generated_dir))

    spec = importlib.util.spec_from_file_location("stage2_torsion_flow_real_stage2_test", module_path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)

    recorded = {}

    class _DummyCompletedProcess:
        returncode = 0
        stdout = ""
        stderr = ""

    def _fake_run(cmd, capture_output, text, cwd):
        recorded["cmd"] = cmd
        recorded["capture_output"] = capture_output
        recorded["text"] = text
        recorded["cwd"] = cwd
        return _DummyCompletedProcess()

    monkeypatch.setattr(module.subprocess, "run", _fake_run)

    exit_code = module.run_validator()

    assert exit_code == 0
    assert recorded["cmd"] == [sys.executable, "-m", "validate_stage2_artifacts"]
    assert recorded["capture_output"] is True
    assert recorded["text"] is True
    assert recorded["cwd"] == str(repo_root)


def test_stage3_generated_tuning_fixture_run_manifest_includes_provenance_and_validation():
    repo_root = Path(__file__).resolve().parents[1]
    module_path = (
        repo_root
        / "results"
        / "protein_structure_20260421_012215__5561fde1baaa"
        / "stage3"
        / "generated"
        / "run_stage3_tuning.py"
    )
    if not module_path.exists():
        pytest.skip(f"stage3 fixture module is missing: {module_path}")

    spec = importlib.util.spec_from_file_location(
        "stage3_run_stage3_tuning_test",
        module_path,
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)

    manifest = module.build_run_manifest(
        {"used": "cuda"},
        [{"trial": 1, "val_rmsd_mean": 1.5}],
        {"lr": 1e-3, "epochs": 40},
        {"rmsd_mean": 2.0},
        {"rmsd_mean": 1.5},
    )

    validation = manifest["validation"]
    baseline_comparison = manifest["baseline_comparison"]

    assert validation == {
        "validator_script": str(module.STAGE_DIR / "validate_stage3_artifacts.py"),
        "validation_report_path": str(module.VALIDATION_REPORT_PATH),
        "validator_status": "passed",
        "validator_exit_code": 0,
    }
    assert baseline_comparison["candidate_origin"] == "measured_real_experiment"
    assert baseline_comparison["candidate_run_ref"] == str(
        module.STAGE_PATHS["run_manifest_json"]
    )
    assert baseline_comparison["baseline_origin"] == "measured_real_experiment"
    assert baseline_comparison["baseline_run_ref"] == str(
        module.ROOT / "stage2" / "run_manifest.json"
    )


def test_stage3_run_manifest_injection_hoists_validation_and_measured_run_refs():
    payload = {
        "stage_name": "stage3_systematic_tuning",
        "stage_artifact_dir": "/workspace/project/results/exp_scope_demo/stage3",
        "canonical_artifact_paths": {
            "run_manifest_json": "/workspace/project/results/exp_scope_demo/run_manifest.json",
        },
        "stage_evidence": {
            "baseline_comparison": {
                "candidate_origin": "measured_real_experiment",
                "baseline_origin": "measured_real_experiment",
            },
            "validation": {
                "validator_status": "pending",
                "validator_exit_code": None,
            },
        },
    }

    updated = inject_stage3_baseline_comparison_into_run_manifest(
        payload,
        current_stage="stage3_systematic_tuning",
        run_id="run-1",
        metrics={},
        benchmark_evidence_bundle={},
        objective_context={},
    )

    baseline_comparison = updated["stage_evidence"]["baseline_comparison"]
    validation = updated["validation"]

    assert baseline_comparison["candidate_run_ref"] == (
        "/workspace/project/results/exp_scope_demo/stage3/run_manifest.json"
    )
    assert baseline_comparison["baseline_run_ref"] == (
        "/workspace/project/results/exp_scope_demo/stage2/run_manifest.json"
    )
    assert validation == {
        "validator_status": "pending",
        "validator_exit_code": None,
        "validator_script": "/workspace/project/results/exp_scope_demo/stage3/validate_stage3_artifacts.py",
        "validation_report_path": "/workspace/project/results/exp_scope_demo/stage3/stage3_validation_report.json",
    }
    assert "validation" not in updated["stage_evidence"]


def test_stage3_run_manifest_injection_normalizes_legacy_nested_baseline_shape():
    payload = {
        "stage_name": "stage3_systematic_tuning",
        "stage_artifact_dir": "/workspace/project/results/exp_scope_demo/stage3",
        "canonical_artifact_paths": {
            "run_manifest_json": "/workspace/project/results/exp_scope_demo/run_manifest.json",
        },
        "stage_evidence": {
            "validation": {
                "validator_status": "passed",
                "validator_exit_code": 0,
            },
            "baseline_comparison": {
                "metric_name": "rmsd_mean",
                "baseline": {
                    "stage": "stage2_real_dataset_validation",
                    "origin": "stage2_real_data_execution",
                    "artifact_path": "/workspace/project/results/exp_scope_demo/stage2/metrics.json",
                    "value": 12.0,
                },
                "candidate": {
                    "stage": "stage3_systematic_tuning",
                    "origin": "stage3_real_data_execution",
                    "artifact_path": "/workspace/project/results/exp_scope_demo/metrics.json",
                    "value": 8.0,
                },
            },
        },
    }

    updated = inject_stage3_baseline_comparison_into_run_manifest(
        payload,
        current_stage="stage3_systematic_tuning",
        run_id="run-legacy",
        metrics={},
        benchmark_evidence_bundle={},
        objective_context={},
    )

    baseline_comparison = updated["stage_evidence"]["baseline_comparison"]
    assert baseline_comparison["candidate_origin"] == "measured_real_experiment"
    assert baseline_comparison["baseline_origin"] == "measured_real_experiment"
    assert baseline_comparison["candidate_run_ref"] == (
        "/workspace/project/results/exp_scope_demo/stage3/run_manifest.json"
    )
    assert baseline_comparison["baseline_run_ref"] == (
        "/workspace/project/results/exp_scope_demo/stage2/run_manifest.json"
    )
    assert updated["validation"]["validator_script"] == (
        "/workspace/project/results/exp_scope_demo/stage3/validate_stage3_artifacts.py"
    )
    assert "validation" not in updated["stage_evidence"]


def test_stage4_run_manifest_injection_flattens_multi_dataset_validation_rows():
    payload = {
        "stage_name": STAGE4,
        "stage_artifact_dir": "/workspace/project/results/exp_scope_demo/stage4",
        "canonical_artifact_paths": {
            "run_manifest_json": "/workspace/project/results/exp_scope_demo/run_manifest.json",
        },
        "stage_evidence": {
            "multi_dataset_validation": {
                "summary": "broader validation",
                "rows": [
                    {"dataset_id": "dataset_a", "metric_name": "rmsd_mean", "value": 30.4},
                    {"dataset_id": "dataset_b", "metric_name": "rmsd_mean", "value": 32.1},
                ],
            }
        },
    }

    updated = inject_stage4_multi_dataset_validation_into_run_manifest(
        payload,
        current_stage=STAGE4,
    )

    multi_dataset_validation = updated["stage_evidence"]["multi_dataset_validation"]
    assert isinstance(multi_dataset_validation, list)
    assert multi_dataset_validation[0]["dataset_name"] == "dataset_a"
    assert multi_dataset_validation[1]["dataset_name"] == "dataset_b"


def test_stage3_atomicity_accepts_legacy_nested_baseline_shape_and_nested_validation_capture(
    tmp_path,
    monkeypatch,
):
    monkeypatch.chdir(tmp_path)
    metrics = _stage3_metrics()
    legacy_manifest = {
        "stage_name": STAGE3,
        "stage_artifact_dir": "/workspace/project/results/stage3",
        "mirrored_to_root": True,
        "canonical_artifact_paths": dict(CANONICAL),
        "package_changes": [],
        "code_entrypoints": [
            "/workspace/project/results/stage3/generated/stage3_systematic_tuning.py",
        ],
        "final_status": "completed_for_supervisor_review",
        "stage_evidence": {
            "validation": {
                "validator_script": "/workspace/project/results/stage3/validate_stage3_artifacts.py",
                "validation_report_path": "/workspace/project/results/stage3/stage3_validation_report.json",
                "validator_status": "passed",
                "validator_exit_code": 0,
            },
            "tuning_history": [
                {"trial": 1, "config": {"learning_rate": 1e-3}, "primary_metric": 2.85}
            ],
            "best_config": {"learning_rate": 1e-3},
            "baseline_comparison": {
                "metric_name": "rmsd_mean",
                "baseline": {
                    "stage": STAGE2,
                    "origin": "stage2_real_data_execution",
                    "artifact_path": "/workspace/project/results/stage2/metrics.json",
                    "value": 5.72,
                },
                "candidate": {
                    "stage": STAGE3,
                    "origin": "stage3_real_data_execution",
                    "artifact_path": "/workspace/project/results/metrics.json",
                    "value": 2.85,
                },
                "delta": -2.87,
            },
        },
    }
    _write_root_stage_files(
        tmp_path,
        metrics_payload=metrics,
        dataset_manifest=_dataset_manifest(STAGE3),
        run_manifest=legacy_manifest,
    )
    _write_text(
        tmp_path / "results" / "stage3" / "validate_stage3_artifacts.py",
        "print('ok')\n",
    )
    _write_json(
        tmp_path / "results" / "stage3" / "stage3_validation_report.json",
        _passing_report(STAGE3, metrics),
    )

    summary = build_artifact_validation_summary(
        _artifacts(tmp_path),
        current_stage=STAGE3,
    )

    run_manifest = summary["details"]["run_manifest_json"]
    assert summary["ready"] is True
    assert summary["invalid"] == []
    assert run_manifest["ready"] is True
    assert run_manifest["stage_evidence_missing_fields"] == []
    assert run_manifest["validation_missing_fields"] == []


def test_stage4_atomicity_accepts_wrapped_multi_dataset_validation_rows(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    metrics = _stage4_metrics()
    _write_root_stage_files(
        tmp_path,
        metrics_payload=metrics,
        dataset_manifest=_dataset_manifest(STAGE4),
        run_manifest=_stage4_manifest(),
    )
    _write_text(
        tmp_path / "results" / "stage4" / "validate_stage4_artifacts.py",
        "print('ok')\n",
    )
    _write_json(
        tmp_path / "results" / "stage4" / "stage4_validation_report.json",
        _passing_report(STAGE4, metrics),
    )

    summary = build_artifact_validation_summary(
        _artifacts(tmp_path),
        current_stage=STAGE4,
    )

    run_manifest = summary["details"]["run_manifest_json"]
    assert summary["ready"] is True
    assert summary["invalid"] == []
    assert run_manifest["ready"] is True
    assert run_manifest["stage_evidence_missing_fields"] == []
