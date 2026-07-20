import json
import os
from copy import deepcopy
from datetime import datetime
from typing import Dict, List, Optional

from core.domain_context import validate_framework_migration_shadow
from core.experiment_execution_package import (
    extract_execution_input_package,
    LEGACY_EXECUTION_INPUT_PACKAGE_PRESENCE_KEY,
    summarize_execution_input_package_presence,
)
from core.stage_io_schema import validate_stage_payload
from core.stage_registry import MAIN_STAGE_ORDER, normalize_stage
from core.settings import HypothesisConfig


class ExperimentCheckpoint:
    HYPOTHESIS_STAGE_SNAPSHOT_FORMAT = "hypothesis_stage_summary.v2"
    FRESH_EXPERIMENT_SEED_KIND = "fresh_experiment_seed"

    STAGE_ORDER = MAIN_STAGE_ORDER

    def __init__(self, checkpoint_dir: str = "experiment_checkpoints"):
        self.checkpoint_dir = checkpoint_dir
        os.makedirs(checkpoint_dir, exist_ok=True)

    def get_checkpoint_path(self, experiment_id: str) -> str:
        return os.path.join(self.checkpoint_dir, f"{experiment_id}.json")

    def _get_hypothesis_stage_history_dir(self) -> str:
        history_dir = os.path.join(self.checkpoint_dir, "_hypothesis_stage_history")
        os.makedirs(history_dir, exist_ok=True)
        return history_dir

    def _get_experiment_stage_history_dir(self) -> str:
        history_dir = os.path.join(self.checkpoint_dir, "_experiment_stage_history")
        os.makedirs(history_dir, exist_ok=True)
        return history_dir

    def _write_checkpoint_file(self, path: str, payload: Dict):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)

    @staticmethod
    def _build_fresh_experiment_seed_data(source_data: Dict | None) -> Dict:
        payload = source_data if isinstance(source_data, dict) else {}
        seed_data: Dict = {}

        for field in (
            "user_goal",
            "goal",
            "search_keywords",
            "domain",
            "domain_key",
            "domain_keywords",
            "detected_language",
            "hypothesis",
            "math_verification_report",
        ):
            value = payload.get(field)
            if isinstance(value, str):
                if value.strip():
                    seed_data[field] = value
            elif value:
                seed_data[field] = deepcopy(value)

        domain_context = payload.get("domain_context")
        if (
            isinstance(domain_context, dict)
            and domain_context
            and "_raw" not in domain_context
        ):
            seed_data["domain_context"] = deepcopy(domain_context)

        literature_stage = (
            payload.get("stages", {}).get("literature", {})
            if isinstance(payload.get("stages", {}), dict)
            and isinstance(payload.get("stages", {}).get("literature", {}), dict)
            else {}
        )
        if literature_stage:
            seed_data["stages"] = {"literature": deepcopy(literature_stage)}

        for field in (
            "benchmark_evidence_bundle",
            "experiment_objective",
            "hypothesis_stage_artifacts",
            "evolution_outcome",
        ):
            value = payload.get(field)
            if isinstance(value, dict) and value:
                seed_data[field] = deepcopy(value)

        return seed_data

    @staticmethod
    def _infer_fresh_experiment_seed_stage(seed_data: Dict | None) -> str:
        payload = seed_data if isinstance(seed_data, dict) else {}
        if str(payload.get("hypothesis", "") or "").strip():
            return "hypothesis_gen"
        literature_stage = (
            payload.get("stages", {}).get("literature", {})
            if isinstance(payload.get("stages", {}), dict)
            and isinstance(payload.get("stages", {}).get("literature", {}), dict)
            else {}
        )
        if literature_stage:
            return "literature_search"
        return "domain_identification"

    def create_fresh_experiment_seed_checkpoint(
        self,
        *,
        source_checkpoint: Dict,
        new_experiment_id: str,
    ) -> Dict:
        source_payload = (
            source_checkpoint.get("data", {})
            if isinstance(source_checkpoint, dict)
            and isinstance(source_checkpoint.get("data", {}), dict)
            else {}
        )
        seed_data = self._build_fresh_experiment_seed_data(source_payload)
        checkpoint_stage = self._infer_fresh_experiment_seed_stage(seed_data)
        checkpoint_payload = {
            "experiment_id": str(new_experiment_id or "").strip(),
            "checkpoint_kind": self.FRESH_EXPERIMENT_SEED_KIND,
            "stage": checkpoint_stage,
            "timestamp": datetime.now().isoformat(),
            "data": seed_data,
        }
        source_migration_shadow = (
            source_checkpoint.get("migration_shadow", {})
            if isinstance(source_checkpoint, dict)
            else {}
        )
        shadow_valid, normalized_shadow, _ = validate_framework_migration_shadow(
            source_migration_shadow
        )
        if shadow_valid:
            checkpoint_payload["migration_shadow"] = normalized_shadow
        self._write_checkpoint_file(
            self.get_checkpoint_path(checkpoint_payload["experiment_id"]),
            checkpoint_payload,
        )
        return checkpoint_payload

    @staticmethod
    def extract_user_goal(data: Dict | None) -> str:
        payload = data if isinstance(data, dict) else {}
        return str(payload.get("user_goal", "") or "").strip()

    @staticmethod
    def extract_goal(data: Dict | None) -> str:
        payload = data if isinstance(data, dict) else {}
        return str(payload.get("goal", "") or "").strip()

    def _truncate_text(self, text: str, limit: int = 200) -> str:
        normalized = str(text or "").strip()
        if len(normalized) <= limit:
            return normalized
        return normalized[: max(limit - 3, 1)].rstrip() + "..."

    def _extract_execution_artifact_summary(self, checkpoint_data: Dict) -> Dict:
        stages = checkpoint_data.get("stages", {}) if isinstance(checkpoint_data.get("stages"), dict) else {}
        execution = stages.get("execution", {}) if isinstance(stages.get("execution"), dict) else {}
        artifacts = execution.get("artifacts", {}) if isinstance(execution.get("artifacts"), dict) else {}
        artifact_summary = execution.get("artifact_summary", {}) if isinstance(execution.get("artifact_summary"), dict) else {}

        return {
            "artifact_root": execution.get("artifact_root", artifact_summary.get("artifact_root", artifacts.get("artifact_root", ""))),
            "metrics_json": artifact_summary.get("metrics_json", artifacts.get("metrics_json", "")),
            "structured_metrics_json": artifact_summary.get("structured_metrics_json", artifacts.get("structured_metrics_json", "")),
            "dataset_manifest_json": artifact_summary.get("dataset_manifest_json", artifacts.get("dataset_manifest_json", "")),
            "run_manifest_json": artifact_summary.get("run_manifest_json", artifacts.get("run_manifest_json", "")),
            "result_file": execution.get("result_file", ""),
        }

    def _extract_hypothesis_stage_summary(self, checkpoint_data: Dict) -> Dict:
        artifacts = (
            checkpoint_data.get("hypothesis_stage_artifacts", {})
            if isinstance(checkpoint_data.get("hypothesis_stage_artifacts"), dict)
            else {}
        )
        candidates = artifacts.get("candidates", []) if isinstance(artifacts.get("candidates", []), list) else []
        final_hypothesis = str(checkpoint_data.get("hypothesis", "") or "").strip()

        return {
            "has_hypothesis_stage_artifacts": bool(artifacts),
            "final_hypothesis_excerpt": self._truncate_text(final_hypothesis, 160),
            "candidate_count": len(candidates),
            "candidates": candidates,
        }

    def _extract_pre_experiment_contract_summary(self, checkpoint_data: Dict) -> Dict:
        checkpoint_data = checkpoint_data if isinstance(checkpoint_data, dict) else {}
        experiment_objective = (
            checkpoint_data.get("experiment_objective", {})
            if isinstance(checkpoint_data.get("experiment_objective"), dict)
            else {}
        )
        execution_input_package_presence = summarize_execution_input_package_presence(
            checkpoint_data
        )
        benchmark_evidence_bundle = (
            checkpoint_data.get("benchmark_evidence_bundle", {})
            if isinstance(checkpoint_data.get("benchmark_evidence_bundle"), dict)
            else {}
        )
        selected_target = (
            benchmark_evidence_bundle.get("selected_target", {})
            if isinstance(benchmark_evidence_bundle.get("selected_target"), dict)
            else {}
        )
        return {
            "has_experiment_objective": bool(experiment_objective),
            **execution_input_package_presence,
            "benchmark_resolution_status": str(
                benchmark_evidence_bundle.get("resolution_status", "") or ""
            ).strip(),
            "selected_benchmark_target": str(
                selected_target.get("model_name", "") or ""
            ).strip(),
        }

    def _build_hypothesis_stage_snapshot_summary(self, checkpoint: Dict) -> Dict:
        data = checkpoint.get("data", {}) if isinstance(checkpoint.get("data", {}), dict) else {}
        hypothesis_stage_summary = self._extract_hypothesis_stage_summary(data)
        return {
            "snapshot_format": self.HYPOTHESIS_STAGE_SNAPSHOT_FORMAT,
            "experiment_id": checkpoint.get("experiment_id"),
            "stage": checkpoint.get("stage"),
            "timestamp": checkpoint.get("timestamp"),
            "goal_excerpt": self._truncate_text(self.extract_goal(data), 160),
            "hypothesis_stage_summary": hypothesis_stage_summary,
        }

    def _save_hypothesis_stage_snapshot(self, checkpoint: Dict) -> Optional[str]:
        if not HypothesisConfig.SAVE_HYPOTHESIS_STAGE_SNAPSHOTS:
            return None

        experiment_id = str(checkpoint.get("experiment_id", "") or "").strip()
        timestamp = str(checkpoint.get("timestamp", "") or datetime.now().isoformat()).strip()
        if not experiment_id:
            return None

        safe_timestamp = timestamp.replace(":", "").replace("-", "").replace(".", "_")
        history_dir = self._get_hypothesis_stage_history_dir()
        snapshot_path = os.path.join(history_dir, f"{experiment_id}__{safe_timestamp}.json")
        snapshot_payload = (
            self._build_hypothesis_stage_snapshot_summary(checkpoint)
            if HypothesisConfig.SNAPSHOT_SUMMARY_ONLY
            else checkpoint
        )
        self._write_checkpoint_file(snapshot_path, snapshot_payload)
        self._prune_hypothesis_stage_snapshots(experiment_id)
        return snapshot_path

    def _prune_hypothesis_stage_snapshots(self, experiment_id: str):
        max_files = HypothesisConfig.HYPOTHESIS_STAGE_SNAPSHOT_MAX_FILES
        snapshots = self.list_hypothesis_stage_snapshots(experiment_id=experiment_id)
        for snapshot in snapshots[max_files:]:
            snapshot_path = snapshot.get("snapshot_path", "")
            if snapshot_path and os.path.exists(snapshot_path):
                try:
                    os.remove(snapshot_path)
                except OSError:
                    pass

    def save_checkpoint(
        self,
        experiment_id: str,
        stage: str,
        data: Dict,
        *,
        migration_shadow: Dict | None = None,
    ) -> str:
        normalized_stage = normalize_stage(stage) or stage
        safe_input = data if isinstance(data, dict) else {}
        is_valid, normalized_data, errors = validate_stage_payload(normalized_stage, safe_input)

        if not is_valid:
            print(f"[Schema Warning] Stage '{normalized_stage}' payload validation found {len(errors)} issue(s):")
            for err in errors[:8]:
                print(f"  - {err}")

        checkpoint_path = self.get_checkpoint_path(experiment_id)
        checkpoint = {
            "experiment_id": experiment_id,
            "stage": normalized_stage,
            "timestamp": datetime.now().isoformat(),
            "data": normalized_data,
        }
        shadow_valid, normalized_shadow, shadow_errors = (
            validate_framework_migration_shadow(migration_shadow)
            if migration_shadow
            else (False, {}, [])
        )
        if shadow_valid:
            checkpoint["migration_shadow"] = normalized_shadow
        elif migration_shadow:
            print(
                "[Schema Warning] Checkpoint migration shadow was rejected: "
                + "; ".join(shadow_errors[:3])
            )

        self._write_checkpoint_file(checkpoint_path, checkpoint)
        if normalized_stage == "hypothesis_gen":
            self._save_hypothesis_stage_snapshot(checkpoint)

        return checkpoint_path

    def save_stage_snapshot(
        self,
        experiment_id: str,
        stage: str,
        data: Dict,
        *,
        snapshot_label: str = "snapshot",
    ) -> str:
        normalized_stage = normalize_stage(stage) or stage
        safe_input = data if isinstance(data, dict) else {}
        is_valid, normalized_data, errors = validate_stage_payload(
            normalized_stage,
            safe_input,
        )

        if not is_valid:
            print(
                f"[Schema Warning] Stage snapshot '{normalized_stage}' payload validation found {len(errors)} issue(s):"
            )
            for err in errors[:8]:
                print(f"  - {err}")

        timestamp = datetime.now().isoformat()
        normalized_label = str(snapshot_label or "snapshot").strip() or "snapshot"
        safe_label = (
            normalized_label.replace(":", "_")
            .replace("/", "_")
            .replace("\\", "_")
            .replace(" ", "_")
        )
        safe_timestamp = timestamp.replace(":", "").replace("-", "").replace(".", "_")
        history_path = os.path.join(
            self._get_experiment_stage_history_dir(),
            f"{experiment_id}__{safe_timestamp}__{safe_label}.json",
        )
        snapshot = {
            "experiment_id": experiment_id,
            "stage": normalized_stage,
            "timestamp": timestamp,
            "data": normalized_data,
        }
        self._write_checkpoint_file(history_path, snapshot)
        return history_path

    def load_checkpoint(self, experiment_id: str) -> Optional[Dict]:
        checkpoint_path = self.get_checkpoint_path(experiment_id)
        if not os.path.exists(checkpoint_path):
            return None

        try:
            with open(checkpoint_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None

    def list_checkpoints(self) -> List[Dict]:
        checkpoints = []
        for fname in os.listdir(self.checkpoint_dir):
            if not fname.endswith(".json"):
                continue
            fpath = os.path.join(self.checkpoint_dir, fname)
            try:
                with open(fpath, "r", encoding="utf-8") as f:
                    cp = json.load(f)
            except Exception:
                continue
            if not isinstance(cp, dict):
                continue
            if str(cp.get("checkpoint_kind", "") or "").strip() == self.FRESH_EXPERIMENT_SEED_KIND:
                continue
            experiment_id = str(cp.get("experiment_id", "") or "").strip()
            stage = str(cp.get("stage", "") or "").strip()
            if not experiment_id or not stage:
                continue

            data = cp.get("data", {}) if isinstance(cp.get("data", {}), dict) else {}
            pre_experiment_contract_summary = self._extract_pre_experiment_contract_summary(
                data
            )
            checkpoints.append(
                {
                    "experiment_id": experiment_id,
                    "stage": stage,
                    "timestamp": str(cp.get("timestamp", "") or ""),
                    "has_literature": bool(data.get("stages", {}).get("literature", {}).get("review")),
                    "has_hypothesis": bool(data.get("hypothesis")),
                    "has_experiment_artifacts": bool(self._extract_execution_artifact_summary(data).get("artifact_root")),
                    "execution_artifact_summary": self._extract_execution_artifact_summary(data),
                    "hypothesis_stage_summary": self._extract_hypothesis_stage_summary(data),
                    "has_experiment_objective": pre_experiment_contract_summary.get(
                        "has_experiment_objective", False
                    ),
                    "has_experiment_execution_package": pre_experiment_contract_summary.get(
                        "has_experiment_execution_package", False
                    ),
                    LEGACY_EXECUTION_INPUT_PACKAGE_PRESENCE_KEY: pre_experiment_contract_summary.get(
                        LEGACY_EXECUTION_INPUT_PACKAGE_PRESENCE_KEY,
                        False,
                    ),
                    "benchmark_resolution_status": pre_experiment_contract_summary.get(
                        "benchmark_resolution_status", ""
                    ),
                    "selected_benchmark_target": pre_experiment_contract_summary.get(
                        "selected_benchmark_target", ""
                    ),
                }
            )

        return sorted(checkpoints, key=lambda x: x.get("timestamp", ""), reverse=True)

    def list_hypothesis_stage_snapshots(self, experiment_id: str = None, limit: int = None) -> List[Dict]:
        history_dir = self._get_hypothesis_stage_history_dir()
        snapshots = []
        target_prefix = f"{experiment_id}__" if experiment_id else ""

        for fname in os.listdir(history_dir):
            if not fname.endswith(".json"):
                continue
            if target_prefix and not fname.startswith(target_prefix):
                continue

            fpath = os.path.join(history_dir, fname)
            try:
                with open(fpath, "r", encoding="utf-8") as f:
                    cp = json.load(f)
            except Exception:
                continue

            hypothesis_stage_summary = (
                cp.get("hypothesis_stage_summary", {})
                if cp.get("snapshot_format") == self.HYPOTHESIS_STAGE_SNAPSHOT_FORMAT
                else self._extract_hypothesis_stage_summary(cp.get("data", {}))
            )
            snapshots.append(
                {
                    "experiment_id": cp.get("experiment_id"),
                    "stage": cp.get("stage"),
                    "timestamp": cp.get("timestamp"),
                    "snapshot_path": fpath,
                    "hypothesis_stage_summary": hypothesis_stage_summary,
                }
            )

        snapshots = sorted(snapshots, key=lambda x: x.get("timestamp", ""), reverse=True)
        if limit is not None:
            return snapshots[: max(int(limit), 0)]
        return snapshots

    def find_checkpoint_for_stage(self, target_stage: str) -> Optional[Dict]:
        target_stage = normalize_stage(target_stage) or target_stage
        checkpoints = self.list_checkpoints()

        for cp in checkpoints:
            exp_id = cp.get("experiment_id")
            full_cp = self.load_checkpoint(exp_id)
            if not full_cp:
                continue

            data = full_cp.get("data", {}) if isinstance(full_cp.get("data", {}), dict) else {}

            if target_stage == "literature_search":
                return full_cp

            if target_stage == "hypothesis_gen":
                if data.get("stages", {}).get("literature", {}).get("review"):
                    return full_cp

            if target_stage == "experiment":
                if data.get("hypothesis") and data.get("stages", {}).get("literature", {}).get("review"):
                    return full_cp

            if target_stage == "paper":
                if data.get("hypothesis") and data.get("stages", {}).get("experiment"):
                    return full_cp

        return None

    def delete_checkpoint(self, experiment_id: str) -> bool:
        checkpoint_path = self.get_checkpoint_path(experiment_id)
        if os.path.exists(checkpoint_path):
            os.remove(checkpoint_path)
            return True
        return False
