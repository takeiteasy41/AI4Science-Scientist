#!/usr/bin/env python3
"""Dataset source policy and fallback control for AI4S orchestration."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

import requests

from core.ai4s_dataset_registry import (
    is_ai4s_dataset_entry_usable,
    load_ai4s_dataset_catalog_entries,
    refresh_ai4s_dataset_readme,
)


def _normalize_text_list(value: Any, *, limit: int | None = None) -> list[str]:
    if not isinstance(value, list):
        return []
    normalized = [str(item).strip() for item in value if str(item).strip()]
    if limit is not None:
        return normalized[:limit]
    return normalized


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

try:
    from core.experiment_artifact_contracts import (
        build_canonical_artifact_paths,
        build_experiment_results_dir,
        build_stage_artifact_dir,
    )
    from core.artifact_validator import validate_dataset_manifest_payload
except ModuleNotFoundError as exc:
    if exc.name != "pydantic":
        raise

    _FALLBACK_STAGE_DIR_MAP = {
        "stage1_basic_validation": "stage1",
        "stage2_real_dataset_validation": "stage2",
        "stage3_systematic_tuning": "stage3",
        "stage4_research_exploration": "stage4",
        "stage5_component_ablation": "stage5",
        "completed": "final",
    }

    def build_experiment_results_dir(*, artifact_scope_id: Any | None = None) -> str:
        scope = str(artifact_scope_id or "").strip()
        if scope:
            return f"/workspace/project/results/{scope}"
        return "/workspace/project/results"

    def build_stage_artifact_dir(stage: Any, *, artifact_scope_id: Any | None = None) -> str:
        stage_name = str(stage or "stage1_basic_validation").strip()
        stage_dir = _FALLBACK_STAGE_DIR_MAP.get(stage_name, "stage1")
        return f"{build_experiment_results_dir(artifact_scope_id=artifact_scope_id)}/{stage_dir}"

    def build_canonical_artifact_paths(
        *,
        include_optional: bool = True,
        artifact_scope_id: Any | None = None,
    ) -> dict[str, str]:
        experiment_results_dir = build_experiment_results_dir(
            artifact_scope_id=artifact_scope_id
        )
        mapping = {
            "metrics_json": f"{experiment_results_dir}/metrics.json",
            "structured_metrics_json": f"{experiment_results_dir}/structured_metrics.json",
            "dataset_manifest_json": f"{experiment_results_dir}/dataset_manifest.json",
            "run_manifest_json": f"{experiment_results_dir}/run_manifest.json",
            "report_md": f"{experiment_results_dir}/report.md",
        }
        if include_optional:
            mapping["figure_png"] = f"{experiment_results_dir}/figure.png"
        return mapping

    def validate_dataset_manifest_payload(
        payload: Any,
        *,
        current_stage: Any | None = None,
    ) -> dict[str, Any]:
        payload = payload if isinstance(payload, dict) else {}
        stage_name = str(
            payload.get("stage_name", "") or payload.get("stage", "") or ""
        ).strip()
        effective_stage = str(current_stage or stage_name or "").strip()
        data_source = (
            payload.get("data_source", {})
            if isinstance(payload.get("data_source", {}), dict)
            else {}
        )
        source = str(data_source.get("source", "") or "").strip()
        dataset_name = str(data_source.get("dataset_name", "") or "").strip()
        is_real_data = payload.get("is_real_data")
        if not isinstance(is_real_data, bool):
            nested_is_real_data = data_source.get("is_real_data")
            if isinstance(nested_is_real_data, bool):
                is_real_data = nested_is_real_data
        errors: list[str] = []
        if not stage_name:
            errors.append("stage_name_missing_or_invalid")
        elif effective_stage and stage_name != effective_stage:
            errors.append(f"stage_name_mismatch:{stage_name}->{effective_stage}")
        if not isinstance(payload.get("mirrored_to_root"), bool):
            errors.append("mirrored_to_root_missing_or_not_bool")
        elif not bool(payload.get("mirrored_to_root")):
            errors.append("mirrored_to_root_false")
        if not source:
            errors.append("data_source_missing")
        if not dataset_name:
            errors.append("data_source_dataset_name_missing")
        if not isinstance(is_real_data, bool):
            errors.append("is_real_data_missing_or_not_bool")
        elif effective_stage == DEFAULT_STAGE2_STAGE_NAME and is_real_data is not True:
            errors.append(f"{DEFAULT_STAGE2_STAGE_NAME}_requires_real_data")
        if (
            effective_stage == DEFAULT_STAGE2_STAGE_NAME
            and (
                data_source.get("is_synthetic") is True
                or source.lower()
                in {"synthetic", "synthetic_data", "generated", "mock", "placeholder"}
            )
        ):
            errors.append(f"{DEFAULT_STAGE2_STAGE_NAME}_rejects_synthetic_data")
        return {
            "present": bool(payload),
            "ready": len(errors) == 0,
            "missing_fields": [],
            "errors": errors,
            "stage_name": stage_name,
            "stage_artifact_dir": str(payload.get("stage_artifact_dir", "") or "").strip(),
            "mirrored_to_root": bool(payload.get("mirrored_to_root"))
            if isinstance(payload.get("mirrored_to_root"), bool)
            else False,
            "canonical_artifact_paths": payload.get("canonical_artifact_paths", {})
            if isinstance(payload.get("canonical_artifact_paths", {}), dict)
            else {},
            "data_source": data_source,
            "has_data_source": bool(source),
            "data_source_dataset_name": dataset_name,
            "has_data_source_provenance": bool(
                str(data_source.get("provenance", "") or "").strip()
                or str(data_source.get("url", "") or "").strip()
                or str(data_source.get("citation", "") or "").strip()
            ),
            "is_real_data": bool(is_real_data) if isinstance(is_real_data, bool) else False,
        }


class DatasetSelectionAdapterProtocol(Protocol):
    def update_dataset_selection(self, run_id: str, **kwargs: Any) -> Any:
        ...


# Codex workspace copies include backend-neutral modules under `core/`
# and do not depend on any separate legacy runtime tree.
STAGE2_HELPER_RELATIVE_PATH = "core/dataset_selector.py"
STAGE2_HELPER_SANDBOX_PATH = "/workspace/project/core/dataset_selector.py"
DEFAULT_STAGE2_PLAN_PATH = "/workspace/project/results/stage2/dataset_selection_plan.json"
DEFAULT_STAGE2_MANIFEST_PATH = "/workspace/project/results/stage2/dataset_manifest.json"
DEFAULT_ROOT_MANIFEST_PATH = "/workspace/project/results/dataset_manifest.json"
DEFAULT_STAGE2_STAGE_NAME = "stage2_real_dataset_validation"
AI4S_DATASETS_ROOT = PROJECT_ROOT / "ai4s_datasets"
AI4S_DATASETS_SANDBOX_ROOT = "/workspace/project/ai4s_datasets"
AI4S_DATASETS_CATALOG_PATH = AI4S_DATASETS_ROOT / "dataset_catalog.json"
AI4S_DATASETS_README_PATH = AI4S_DATASETS_ROOT / "README.md"
AI4S_DATASETS_CATALOG_SANDBOX_PATH = (
    f"{AI4S_DATASETS_SANDBOX_ROOT}/dataset_catalog.json"
)
AI4S_DATASETS_README_SANDBOX_PATH = f"{AI4S_DATASETS_SANDBOX_ROOT}/README.md"
AI4S_DATASETS_SOURCE = "ai4s_datasets"
AI4S_FIRST_DATASET_POLICY = "ai4s_datasets_then_hf_then_openml_then_uci"
AI4S_LOCAL_CANDIDATE_PRIORITY = (
    "protein_structures",
    "pdb_structures",
    "casp14_targets",
    "protein_g_benchmark",
    "nmr_ensemble",
)


def build_stage2_plan_path(*, artifact_scope_id: str = "") -> str:
    return (
        f"{build_stage_artifact_dir(DEFAULT_STAGE2_STAGE_NAME, artifact_scope_id=artifact_scope_id)}"
        "/dataset_selection_plan.json"
    )


def build_stage2_manifest_path(*, artifact_scope_id: str = "") -> str:
    return (
        f"{build_stage_artifact_dir(DEFAULT_STAGE2_STAGE_NAME, artifact_scope_id=artifact_scope_id)}"
        "/dataset_manifest.json"
    )


def build_stage2_canonical_manifest_path(*, artifact_scope_id: str = "") -> str:
    return build_canonical_artifact_paths(
        include_optional=False,
        artifact_scope_id=artifact_scope_id,
    )["dataset_manifest_json"]

PROTEIN_STRUCTURE_CANDIDATE_POOL: dict[str, list[dict[str, Any]]] = {
    "huggingface": [
        {
            "source": "huggingface",
            "dataset_name": "Structure Class Prediction (ProteinShake)",
            "dataset_id": "SaProtHub/Dataset-Structure_Class-ProteinShake",
            "url": "https://huggingface.co/datasets/SaProtHub/Dataset-Structure_Class-ProteinShake",
            "version": "main",
            "citation": "Hugging Face dataset card: SaProtHub/Dataset-Structure_Class-ProteinShake",
            "description": "Protein structure classification benchmark hosted on Hugging Face.",
            "domain_tags": ["protein", "structure", "classification", "proteinshake"],
            "is_synthetic": False,
            "selection_reason": "Primary HuggingFace protein-structure candidate.",
            "loader": {
                "library": "datasets",
                "entrypoint": "load_dataset",
                "kwargs": {
                    "path": "SaProtHub/Dataset-Structure_Class-ProteinShake",
                    "split": "train",
                },
                "subset_strategy": "first_n",
                "subset_value": 512,
                "notes": [
                    "Do not call datasets.list_datasets.",
                    "Load the fixed dataset path above directly.",
                ],
            },
        },
        {
            "source": "huggingface",
            "dataset_name": "Binding Site Detection (ProteinShake)",
            "dataset_id": "SaProtHub/Dataset-Binding_Site_Detection-ProteinShake",
            "url": "https://huggingface.co/datasets/SaProtHub/Dataset-Binding_Site_Detection-ProteinShake",
            "version": "main",
            "citation": "Hugging Face dataset card: SaProtHub/Dataset-Binding_Site_Detection-ProteinShake",
            "description": "Protein binding-site benchmark on Hugging Face.",
            "domain_tags": ["protein", "structure", "binding", "proteinshake"],
            "is_synthetic": False,
            "selection_reason": "Secondary HuggingFace protein-structure candidate.",
            "loader": {
                "library": "datasets",
                "entrypoint": "load_dataset",
                "kwargs": {
                    "path": "SaProtHub/Dataset-Binding_Site_Detection-ProteinShake",
                    "split": "train",
                },
                "subset_strategy": "first_n",
                "subset_value": 512,
                "notes": [
                    "Do not browse for alternate HuggingFace datasets.",
                    "Stay inside the fixed candidate pool for Stage 2.",
                ],
            },
        },
    ],
    "openml": [
        {
            "source": "openml",
            "dataset_name": "protein_structure",
            "dataset_id": "46588",
            "url": "https://api.openml.org/d/46588",
            "version": "1",
            "citation": "OpenML dataset record 46588 (protein_structure).",
            "description": "OpenML fallback record for protein structure experiments.",
            "domain_tags": ["protein", "structure", "openml"],
            "is_synthetic": False,
            "selection_reason": "Primary OpenML protein-structure fallback candidate.",
            "loader": {
                "library": "sklearn.datasets",
                "entrypoint": "fetch_openml",
                "kwargs": {"data_id": 46588, "as_frame": True},
                "subset_strategy": "first_n",
                "subset_value": 512,
                "notes": [
                    "Call fetch_openml with the fixed data_id above.",
                    "Do not use free-form OpenML search.",
                ],
            },
        }
    ],
    "uci": [
        {
            "source": "uci",
            "dataset_name": "Physicochemical Properties of Protein Tertiary Structure",
            "dataset_id": "265",
            "url": "https://archive.ics.uci.edu/dataset/265/physicochemical+properties+of+protein+tertiary+structure",
            "version": "latest",
            "citation": "UCI Machine Learning Repository dataset 265: Physicochemical Properties of Protein Tertiary Structure.",
            "description": "UCI protein tertiary structure benchmark.",
            "domain_tags": ["protein", "tertiary", "structure", "uci"],
            "is_synthetic": False,
            "selection_reason": "Primary UCI protein-structure fallback candidate.",
            "loader": {
                "library": "ucimlrepo",
                "entrypoint": "fetch_ucirepo",
                "kwargs": {"id": 265},
                "subset_strategy": "first_n",
                "subset_value": 512,
                "notes": [
                    "Use the fixed UCI dataset id above.",
                    "Do not search UCI dynamically at runtime.",
                ],
            },
        },
        {
            "source": "uci",
            "dataset_name": "9mers from CullPDB",
            "dataset_id": "866",
            "url": "https://archive.ics.uci.edu/dataset/866/9mers+from+cullpdb",
            "version": "latest",
            "citation": "UCI Machine Learning Repository dataset 866: 9mers from CullPDB.",
            "description": "Secondary UCI protein-structure candidate.",
            "domain_tags": ["protein", "structure", "cullpdb", "uci"],
            "is_synthetic": False,
            "selection_reason": "Secondary UCI protein-structure fallback candidate.",
            "loader": {
                "library": "ucimlrepo",
                "entrypoint": "fetch_ucirepo",
                "kwargs": {"id": 866},
                "subset_strategy": "first_n",
                "subset_value": 512,
                "notes": [
                    "Only use this after the primary UCI candidate fails.",
                    "Stay within the fixed fallback chain.",
                ],
            },
        },
    ],
}


@dataclass
class DatasetSelectionState:
    policy: str = AI4S_FIRST_DATASET_POLICY
    domain: str = "protein_structure"
    source_order: list[str] = field(
        default_factory=lambda: [AI4S_DATASETS_SOURCE, "huggingface", "openml", "uci"]
    )
    preferred_source: str = AI4S_DATASETS_SOURCE
    current_source: str = AI4S_DATASETS_SOURCE
    selected_source: str = AI4S_DATASETS_SOURCE
    fallback_triggered: bool = False
    fallback_reason: str = ""
    last_fallback_reason: str = ""
    status: str = "initialized"
    switch_count: int = 0
    evidence: list[str] = field(default_factory=list)
    source_reachability: dict[str, dict[str, Any]] = field(default_factory=dict)
    candidate_pool: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    selected_candidate: dict[str, Any] = field(default_factory=dict)
    selected_candidate_index: int = 0
    helper_script_relpath: str = STAGE2_HELPER_RELATIVE_PATH
    helper_script_sandbox_path: str = STAGE2_HELPER_SANDBOX_PATH
    helper_plan_path: str = DEFAULT_STAGE2_PLAN_PATH
    helper_manifest_path: str = DEFAULT_STAGE2_MANIFEST_PATH
    helper_canonical_manifest_path: str = DEFAULT_ROOT_MANIFEST_PATH
    artifact_scope_id: str = ""
    last_fallback_signature: str = ""


class DatasetSelector:
    """Drive source selection and fallback using runtime feedback."""

    _SOURCE_ORDER_BY_POLICY = {
        AI4S_FIRST_DATASET_POLICY: [
            AI4S_DATASETS_SOURCE,
            "huggingface",
            "openml",
            "uci",
        ],
        "hf_then_openml_then_uci": [
            AI4S_DATASETS_SOURCE,
            "huggingface",
            "openml",
            "uci",
        ],
        "sklearn_first_then_uci": ["sklearn", "uci"],
    }

    _SOURCE_KEYWORDS = {
        AI4S_DATASETS_SOURCE: (
            "ai4s_datasets",
            "dataset_catalog.json",
            "/workspace/project/ai4s_datasets",
            "local dataset catalog",
        ),
        "huggingface": (
            "huggingface",
            "load_dataset(",
            "huggingface_hub",
            "hf_hub_download",
            "datasets.",
        ),
        "openml": ("openml", "fetch_openml"),
        "uci": ("uci", "ucimlrepo", "fetch_ucirepo"),
        "sklearn": (
            "sklearn.datasets",
            "load_iris",
            "load_wine",
            "load_breast_cancer",
            "fetch_openml",
        ),
    }

    _ERROR_MARKERS_BY_SOURCE = {
        AI4S_DATASETS_SOURCE: (
            "ai4s_datasets",
            "dataset_catalog.json",
            "readme.md",
            "no such file or directory",
            "file not found",
        ),
        "huggingface": (
            "huggingface.co",
            "hf_hub_download",
            "doesn't exist on the hub",
            "cannot be accessed",
            "repository not found",
            "dataset not found",
            "cannot send a request, as the client has been closed",
            "network is unreachable",
            "proxyerror",
            "ssl",
        ),
        "openml": (
            "openml",
            "fetch_openml",
            "openmlapiexception",
            "failed to fetch",
            "network is unreachable",
        ),
        "uci": (
            "ucimlrepo",
            "fetch_ucirepo",
            "dataset not found",
            "network is unreachable",
        ),
        "sklearn": (
            "fetch_openml",
            "openml",
            "dataset not found",
            "network is unreachable",
        ),
    }

    _DATASET_RUNTIME_MARKERS = (
        "download",
        "downloading",
        "fetch_openml",
        "fetch_ucirepo",
        "load_dataset",
        "loading ",
        "preprocess",
    )

    _ARBITRARY_DISCOVERY_MARKERS = (
        "datasets.list_datasets",
        "list_datasets(",
        "openml.datasets.list_datasets",
        "search_openml",
        "list_openml",
        "browse for alternate",
        "browse alternate datasets",
    )

    def __init__(
        self,
        policy: str = AI4S_FIRST_DATASET_POLICY,
        *,
        domain: str = "protein_structure",
        probe_timeout_seconds: float = 6.0,
        artifact_scope_id: str = "",
    ) -> None:
        self.policy = policy
        self.domain = domain
        self.probe_timeout_seconds = probe_timeout_seconds
        self.artifact_scope_id = str(artifact_scope_id or "").strip()
        self._states: dict[str, DatasetSelectionState] = {}

    def register_run(
        self,
        adapter: DatasetSelectionAdapterProtocol,
        run_id: str,
    ) -> None:
        self._refresh_ai4s_datasets_readme()
        source_order = self._SOURCE_ORDER_BY_POLICY.get(
            self.policy, [AI4S_DATASETS_SOURCE, "huggingface", "openml", "uci"]
        )
        candidate_pool = self._build_candidate_pool(self.domain, source_order)
        reachability = self._probe_source_reachability(source_order)
        preferred_source = self._select_initial_source(source_order, reachability)
        selected_candidate = self._select_candidate_for_source(
            candidate_pool, preferred_source, candidate_index=0
        )
        helper_plan_path = build_stage2_plan_path(
            artifact_scope_id=self.artifact_scope_id
        )
        helper_manifest_path = build_stage2_manifest_path(
            artifact_scope_id=self.artifact_scope_id
        )
        helper_canonical_manifest_path = build_stage2_canonical_manifest_path(
            artifact_scope_id=self.artifact_scope_id
        )
        state = DatasetSelectionState(
            policy=self.policy,
            domain=self.domain,
            source_order=source_order,
            preferred_source=preferred_source,
            current_source=preferred_source,
            selected_source=preferred_source,
            status="ready",
            source_reachability=reachability,
            candidate_pool=candidate_pool,
            selected_candidate=selected_candidate,
            selected_candidate_index=0,
            helper_plan_path=helper_plan_path,
            helper_manifest_path=helper_manifest_path,
            helper_canonical_manifest_path=helper_canonical_manifest_path,
            artifact_scope_id=self.artifact_scope_id,
        )
        self._states[run_id] = state
        adapter.update_dataset_selection(run_id, **asdict(state))

    def get_state(self, run_id: str) -> DatasetSelectionState:
        state = self._states.get(run_id)
        if state is None:
            self._refresh_ai4s_datasets_readme()
            source_order = self._SOURCE_ORDER_BY_POLICY.get(
                self.policy, [AI4S_DATASETS_SOURCE, "huggingface", "openml", "uci"]
            )
            candidate_pool = self._build_candidate_pool(self.domain, source_order)
            initial_source = source_order[0] if source_order else AI4S_DATASETS_SOURCE
            state = DatasetSelectionState(
                policy=self.policy,
                domain=self.domain,
                source_order=source_order,
                preferred_source=initial_source,
                current_source=initial_source,
                selected_source=initial_source,
                candidate_pool=candidate_pool,
                selected_candidate=self._select_candidate_for_source(
                    candidate_pool, initial_source, candidate_index=0
                ),
                selected_candidate_index=0,
                helper_plan_path=build_stage2_plan_path(
                    artifact_scope_id=self.artifact_scope_id
                ),
                helper_manifest_path=build_stage2_manifest_path(
                    artifact_scope_id=self.artifact_scope_id
                ),
                helper_canonical_manifest_path=build_stage2_canonical_manifest_path(
                    artifact_scope_id=self.artifact_scope_id
                ),
                artifact_scope_id=self.artifact_scope_id,
            )
            self._states[run_id] = state
        return state

    def build_initial_action(
        self,
        adapter: DatasetSelectionAdapterProtocol,
        run_id: str,
    ) -> dict[str, Any] | None:
        """Build an initial instruction that includes source policy and network hints."""
        state = self.get_state(run_id)
        state.status = "instruction_sent"
        state.selected_candidate = self._select_candidate_for_source(
            state.candidate_pool,
            state.current_source,
            candidate_index=state.selected_candidate_index,
        )
        state.evidence.append(f"Initial source selected: {state.current_source}")
        adapter.update_dataset_selection(run_id, **asdict(state))
        return {
            "type": "append_instruction",
            "text": self._build_initial_source_instruction(state),
        }

    def evaluate_and_build_action(
        self,
        adapter: DatasetSelectionAdapterProtocol,
        run_id: str,
        *,
        messages: list[str],
        conversation_errors: list[str],
        observation_errors: list[str],
        stage_state: dict[str, Any] | None = None,
        artifact_probe: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        state = self.get_state(run_id)
        self._update_inferred_source(state, messages)
        detected_next_source = self._detect_next_source_usage(state, messages)

        fallback_reason = self._get_fallback_reason(
            state,
            messages,
            conversation_errors,
            observation_errors,
            stage_state=stage_state,
            artifact_probe=artifact_probe,
        )
        if fallback_reason:
            if self._should_force_advance_to_detected_source(
                state,
                fallback_reason=fallback_reason,
                detected_source=detected_next_source,
            ):
                from_source = state.current_source
                state.fallback_triggered = True
                state.fallback_reason = fallback_reason
                state.last_fallback_reason = fallback_reason
                state.last_fallback_signature = self._build_fallback_signature(
                    state,
                    fallback_reason,
                )
                state.evidence.append(fallback_reason)
                state.switch_count += 1
                state.current_source = detected_next_source
                state.selected_source = detected_next_source
                state.selected_candidate_index = 0
                state.selected_candidate = self._select_candidate_for_source(
                    state.candidate_pool,
                    detected_next_source,
                    candidate_index=0,
                )
                state.status = f"fallback_to_{detected_next_source}"
                adapter.update_dataset_selection(run_id, **asdict(state))
                return {
                    "type": "append_instruction",
                    "text": self._build_fallback_instruction(
                        from_source=from_source,
                        to_source=detected_next_source,
                        reason=fallback_reason,
                        state=state,
                    ),
                }
            fallback_signature = self._build_fallback_signature(state, fallback_reason)
            if (
                state.fallback_triggered
                and fallback_signature == state.last_fallback_signature
            ):
                if state.status.startswith("fallback_"):
                    state.status = "running"
                adapter.update_dataset_selection(run_id, **asdict(state))
                return None
            from_source = state.current_source
            state.fallback_triggered = True
            state.fallback_reason = fallback_reason
            state.last_fallback_reason = fallback_reason
            state.last_fallback_signature = fallback_signature
            state.evidence.append(fallback_reason)
            if self._should_repin_current_huggingface_candidate(
                state,
                fallback_reason=fallback_reason,
            ):
                state.selected_source = from_source
                state.status = f"fallback_within_{from_source}"
                adapter.update_dataset_selection(run_id, **asdict(state))
                return {
                    "type": "append_instruction",
                    "text": self._build_current_candidate_repin_instruction(
                        source=from_source,
                        reason=fallback_reason,
                        state=state,
                    ),
                }
            next_candidate = self._next_candidate_for_source(state)
            if next_candidate:
                previous_candidate = json.loads(json.dumps(state.selected_candidate))
                state.selected_candidate_index += 1
                state.selected_candidate = next_candidate
                state.selected_source = from_source
                state.status = f"fallback_within_{from_source}"
                adapter.update_dataset_selection(run_id, **asdict(state))
                return {
                    "type": "append_instruction",
                    "text": self._build_intra_source_fallback_instruction(
                        source=from_source,
                        reason=fallback_reason,
                        previous_candidate=previous_candidate,
                        state=state,
                    ),
                }

            next_source = self._next_source(state)
            if next_source:
                state.switch_count += 1
                state.current_source = next_source
                state.selected_source = next_source
                state.selected_candidate_index = 0
                state.selected_candidate = self._select_candidate_for_source(
                    state.candidate_pool, next_source, candidate_index=0
                )
                state.status = f"fallback_to_{next_source}"
                adapter.update_dataset_selection(run_id, **asdict(state))
                return {
                    "type": "append_instruction",
                    "text": self._build_fallback_instruction(
                        from_source=from_source,
                        to_source=next_source,
                        reason=fallback_reason,
                        state=state,
                    ),
                }

            state.status = "fallback_exhausted"
            adapter.update_dataset_selection(run_id, **asdict(state))
            return {
                "type": "append_instruction",
                "text": (
                    "Dataset fallback chain exhausted. Keep Stage 2 deterministic: do not "
                    "search for arbitrary new datasets. Re-run the repository helper, document "
                    "the blocked sources with provenance, and stop with a clear real-data blocker."
                ),
            }

        if self._should_sync_detected_source_from_carryover(
            state,
            stage_state=stage_state,
            artifact_probe=artifact_probe,
            detected_source=detected_next_source,
        ):
            previous_source = state.current_source
            state.current_source = detected_next_source
            state.selected_source = detected_next_source
            state.selected_candidate_index = 0
            state.selected_candidate = self._select_candidate_for_source(
                state.candidate_pool,
                detected_next_source,
                candidate_index=0,
            )
            if (
                previous_source in state.source_order
                and detected_next_source in state.source_order
                and state.source_order.index(detected_next_source)
                > state.source_order.index(previous_source)
            ):
                state.switch_count += 1
            state.status = "running"

        adapter.update_dataset_selection(run_id, **asdict(state))
        return None

    def finalize(
        self,
        adapter: DatasetSelectionAdapterProtocol,
        run_id: str,
        messages: list[str],
    ) -> dict[str, Any]:
        state = self.get_state(run_id)
        self._update_inferred_source(state, messages)
        state.selected_candidate = self._select_candidate_for_source(
            state.candidate_pool,
            state.current_source,
            candidate_index=state.selected_candidate_index,
        )
        if state.status in {"initialized", "ready", "instruction_sent", "running"}:
            state.status = "completed"
        adapter.update_dataset_selection(run_id, **asdict(state))
        return asdict(state)

    def reconcile_with_artifact_probe(
        self,
        adapter: DatasetSelectionAdapterProtocol,
        run_id: str,
        *,
        artifact_probe: dict[str, Any] | None = None,
        completion_status: bool | None = None,
    ) -> dict[str, Any]:
        state = self.get_state(run_id)
        if self._apply_artifact_probe_reconciliation(
            state,
            artifact_probe=artifact_probe,
            completion_status=completion_status,
        ):
            adapter.update_dataset_selection(run_id, **asdict(state))
        return asdict(state)

    def build_stage2_selection_plan(
        self,
        *,
        preferred_source: str = "",
        probe_reachability: bool = True,
        current_stage: str = DEFAULT_STAGE2_STAGE_NAME,
    ) -> dict[str, Any]:
        self._refresh_ai4s_datasets_readme()
        source_order = self._SOURCE_ORDER_BY_POLICY.get(
            self.policy, [AI4S_DATASETS_SOURCE, "huggingface", "openml", "uci"]
        )
        candidate_pool = self._build_candidate_pool(self.domain, source_order)
        reachability = (
            self._probe_source_reachability(source_order)
            if probe_reachability
            else {
                source: {
                    "reachable": True,
                    "probe_url": "",
                    "status_code": "",
                    "error": "",
                }
                for source in source_order
            }
        )
        selected_source = self._resolve_plan_source(
            source_order,
            preferred_source=preferred_source,
            reachability=reachability,
        )
        selected_candidate = self._select_candidate_for_source(
            candidate_pool, selected_source
        )
        plan = {
            "schema_version": "ai4s_dataset_selection_v1",
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "current_stage": current_stage,
            "artifact_scope_id": self.artifact_scope_id,
            "policy": self.policy,
            "domain": self.domain,
            "source_order": list(source_order),
            "preferred_source": preferred_source or source_order[0],
            "selected_source": selected_source,
            "selected_candidate": selected_candidate,
            "candidate_pool": candidate_pool,
            "source_reachability": reachability,
            "helper": {
                "script_relpath": STAGE2_HELPER_RELATIVE_PATH,
                "script_sandbox_path": STAGE2_HELPER_SANDBOX_PATH,
                "plan_output_path": build_stage2_plan_path(
                    artifact_scope_id=self.artifact_scope_id
                ),
                "manifest_output_path": build_stage2_manifest_path(
                    artifact_scope_id=self.artifact_scope_id
                ),
                "canonical_manifest_output_path": build_stage2_canonical_manifest_path(
                    artifact_scope_id=self.artifact_scope_id
                ),
                "dataset_root": AI4S_DATASETS_SANDBOX_ROOT,
                "dataset_catalog_path": AI4S_DATASETS_CATALOG_SANDBOX_PATH,
                "dataset_readme_path": AI4S_DATASETS_README_SANDBOX_PATH,
            },
            "selection_reason": (
                f"Deterministic Stage 2 candidate chosen from fixed pool for "
                f"domain={self.domain}, source={selected_source}."
            ),
        }
        plan["dataset_manifest"] = self.build_stage2_dataset_manifest(
            plan,
            current_stage=current_stage,
        )
        plan["dataset_manifest_validation"] = validate_dataset_manifest_payload(
            plan["dataset_manifest"],
            current_stage=current_stage,
        )
        return plan

    def write_stage2_selection_artifacts(
        self,
        plan: dict[str, Any],
        *,
        output_json: str = "",
        manifest_output: str = "",
        root_manifest_output: str = "",
    ) -> dict[str, Any]:
        manifest = self.build_stage2_dataset_manifest(
            plan,
            current_stage=str(
                plan.get("current_stage", DEFAULT_STAGE2_STAGE_NAME)
                or DEFAULT_STAGE2_STAGE_NAME
            ),
        )
        if output_json:
            self._write_json(output_json, plan)
        if manifest_output:
            self._write_json(manifest_output, manifest)
        if root_manifest_output:
            self._write_json(root_manifest_output, manifest)
        return manifest

    def build_stage2_dataset_manifest(
        self,
        plan: dict[str, Any],
        *,
        current_stage: str = DEFAULT_STAGE2_STAGE_NAME,
    ) -> dict[str, Any]:
        candidate = (
            plan.get("selected_candidate", {})
            if isinstance(plan.get("selected_candidate", {}), dict)
            else {}
        )
        helper = plan.get("helper", {}) if isinstance(plan.get("helper", {}), dict) else {}
        return {
            "stage_name": current_stage,
            "stage_artifact_dir": build_stage_artifact_dir(
                current_stage,
                artifact_scope_id=self.artifact_scope_id,
            ),
            "mirrored_to_root": True,
            "canonical_artifact_paths": build_canonical_artifact_paths(
                include_optional=False,
                artifact_scope_id=self.artifact_scope_id,
            ),
            "is_real_data": True,
            "selection_policy": plan.get("policy", self.policy),
            "selection_order": list(plan.get("source_order", [])),
            "selection_reason": str(plan.get("selection_reason", "") or "").strip(),
            "selection_helper": {
                "script_relpath": helper.get(
                    "script_relpath", STAGE2_HELPER_RELATIVE_PATH
                ),
                "script_sandbox_path": helper.get(
                    "script_sandbox_path", STAGE2_HELPER_SANDBOX_PATH
                ),
                "plan_output_path": helper.get(
                    "plan_output_path",
                    build_stage2_plan_path(
                        artifact_scope_id=self.artifact_scope_id
                    ),
                ),
                "manifest_output_path": helper.get(
                    "manifest_output_path",
                    build_stage2_manifest_path(
                        artifact_scope_id=self.artifact_scope_id
                    ),
                ),
                "canonical_manifest_output_path": helper.get(
                    "canonical_manifest_output_path",
                    build_stage2_canonical_manifest_path(
                        artifact_scope_id=self.artifact_scope_id
                    ),
                ),
                "dataset_root": helper.get(
                    "dataset_root", AI4S_DATASETS_SANDBOX_ROOT
                ),
                "dataset_catalog_path": helper.get(
                    "dataset_catalog_path", AI4S_DATASETS_CATALOG_SANDBOX_PATH
                ),
                "dataset_readme_path": helper.get(
                    "dataset_readme_path", AI4S_DATASETS_README_SANDBOX_PATH
                ),
            },
            "data_source": {
                "source": str(candidate.get("source", "") or "").strip(),
                "dataset_name": str(candidate.get("dataset_name", "") or "").strip(),
                "dataset_id": str(candidate.get("dataset_id", "") or "").strip(),
                "url": str(candidate.get("url", "") or "").strip(),
                "version": str(candidate.get("version", "") or "").strip(),
                "citation": str(candidate.get("citation", "") or "").strip(),
                "description": str(candidate.get("description", "") or "").strip(),
                "domain_tags": list(candidate.get("domain_tags", []))
                if isinstance(candidate.get("domain_tags", []), list)
                else [],
                "is_synthetic": False,
                "provenance": (
                    f"Selected deterministically by {STAGE2_HELPER_RELATIVE_PATH} "
                    f"from the fixed {self.policy} candidate pool."
                ),
                "loader": candidate.get("loader", {})
                if isinstance(candidate.get("loader", {}), dict)
                else {},
                "local_cache": candidate.get("local_cache", {})
                if isinstance(candidate.get("local_cache", {}), dict)
                else {},
                "resolved_paths": list(candidate.get("resolved_paths", []))
                if isinstance(candidate.get("resolved_paths", []), list)
                else [],
            },
        }

    def _update_inferred_source(
        self, state: DatasetSelectionState, messages: list[str]
    ) -> None:
        if not messages:
            return
        latest_text = "\n".join(messages[-6:]).lower()
        pinned_source = self._normalize_source_key(
            state.selected_source or state.current_source
        )
        for source, keywords in self._SOURCE_KEYWORDS.items():
            if any(keyword in latest_text for keyword in keywords):
                if pinned_source and source != pinned_source:
                    if state.status == "instruction_sent":
                        state.status = "running"
                    evidence = (
                        "Observed off-policy source mention in latest agent output: "
                        f"{source}. Keeping selector pinned to {pinned_source}."
                    )
                    if evidence not in state.evidence:
                        state.evidence.append(evidence)
                    return
                resolved_source = source or pinned_source
                if not resolved_source:
                    return
                state.current_source = resolved_source
                state.selected_source = resolved_source
                state.selected_candidate_index = self._candidate_index_for_source(
                    state.candidate_pool,
                    resolved_source,
                    state.selected_candidate,
                )
                state.selected_candidate = self._select_candidate_for_source(
                    state.candidate_pool,
                    resolved_source,
                    candidate_index=state.selected_candidate_index,
                )
                state.status = "running"
                evidence = f"Detected {resolved_source} usage in latest agent output."
                if not state.evidence or state.evidence[-1] != evidence:
                    state.evidence.append(evidence)
                return

    def _get_fallback_reason(
        self,
        state: DatasetSelectionState,
        messages: list[str],
        conversation_errors: list[str],
        observation_errors: list[str],
        *,
        stage_state: dict[str, Any] | None = None,
        artifact_probe: dict[str, Any] | None = None,
    ) -> str:
        if not state.source_order:
            return ""

        if state.current_source == state.source_order[-1] and state.fallback_triggered:
            return ""

        recent_conversation_errors = conversation_errors[-3:] if isinstance(conversation_errors, list) else []
        recent_observation_errors = observation_errors[-3:] if isinstance(observation_errors, list) else []
        errors_text = "\n".join(recent_conversation_errors + recent_observation_errors).lower()
        messages_text = "\n".join(messages[-8:]).lower()
        combined_text = f"{errors_text}\n{messages_text}"
        previous_source_runtime_carryover = self._is_previous_source_runtime_carryover(
            state=state,
            text=combined_text,
        )
        source_markers = self._ERROR_MARKERS_BY_SOURCE.get(state.current_source, ())
        has_source_specific_failure = bool(
            source_markers and any(marker in combined_text for marker in source_markers)
        )
        has_live_dataset_runtime_signal = any(
            marker in messages_text for marker in self._DATASET_RUNTIME_MARKERS
        )
        explicit_source_failure = (
            has_source_specific_failure
            and has_live_dataset_runtime_signal
            and not previous_source_runtime_carryover
        )
        source_failure_count = self._count_recent_source_failures(
            recent_conversation_errors=recent_conversation_errors,
            recent_observation_errors=recent_observation_errors,
            source_markers=source_markers,
        )
        has_intra_source_fallback = self._next_candidate_for_source(state) is not None

        candidate_drift_reason = self._detect_fixed_pool_drift(
            state,
            messages,
            conversation_errors,
            observation_errors,
        )
        if candidate_drift_reason:
            return candidate_drift_reason

        artifact_source_drift_reason = self._detect_artifact_source_drift(
            state,
            stage_state=stage_state,
            artifact_probe=artifact_probe,
        )
        if artifact_source_drift_reason:
            return artifact_source_drift_reason

        if self._should_pause_fallback_for_artifact_repair(
            stage_state=stage_state,
            artifact_probe=artifact_probe,
            explicit_source_failure=explicit_source_failure,
            source_failure_count=source_failure_count,
            has_intra_source_fallback=has_intra_source_fallback,
        ):
            return ""

        if recent_conversation_errors or recent_observation_errors:
            if explicit_source_failure:
                return (
                    f"Observed runtime errors while using source={state.current_source}. "
                    "Switching to next source in deterministic fallback chain."
                )

        generic_markers = (
            "dataset not found",
            "doesn't exist on the hub",
            "cannot be accessed",
            "cannot fetch",
            "failed to fetch",
            "network is unreachable",
            "connectionerror",
            "proxyerror",
            "ssl",
            "list_datasets",
            "syntaxerror",
        )
        if (
            has_live_dataset_runtime_signal
            and not previous_source_runtime_carryover
            and any(marker in combined_text for marker in generic_markers)
        ):
            return (
                f"Detected dataset acquisition failure signals for source={state.current_source}. "
                "Switching to next source in deterministic fallback chain."
            )
        return ""

    @staticmethod
    def _should_pause_fallback_for_artifact_repair(
        *,
        stage_state: dict[str, Any] | None = None,
        artifact_probe: dict[str, Any] | None = None,
        explicit_source_failure: bool = False,
        source_failure_count: int = 0,
        has_intra_source_fallback: bool = False,
    ) -> bool:
        stage_state = stage_state if isinstance(stage_state, dict) else {}
        artifact_probe = artifact_probe if isinstance(artifact_probe, dict) else {}
        current_stage = str(stage_state.get("current_stage", "") or "").strip()
        next_action = str(stage_state.get("next_action", "") or "").strip()
        invalid_artifacts = artifact_probe.get("invalid", []) if isinstance(artifact_probe.get("invalid", []), list) else []
        missing_artifacts = artifact_probe.get("missing", []) if isinstance(artifact_probe.get("missing", []), list) else []

        if current_stage != "stage2_real_dataset_validation":
            return False
        if next_action == "switch_to_real_small_dataset":
            return False
        has_artifact_repair_context = bool(
            next_action in {"generate_missing_stage2_artifacts", "write_numeric_metrics_artifact"}
            or invalid_artifacts
            or missing_artifacts
        )
        if not has_artifact_repair_context:
            return False
        if explicit_source_failure and has_intra_source_fallback:
            return False
        if explicit_source_failure and source_failure_count >= 2:
            return False
        return True

    @staticmethod
    def _count_recent_source_failures(
        *,
        recent_conversation_errors: list[str],
        recent_observation_errors: list[str],
        source_markers: tuple[str, ...],
    ) -> int:
        count = 0
        for item in list(recent_conversation_errors or []) + list(recent_observation_errors or []):
            lowered = str(item or "").strip().lower()
            if lowered and source_markers and any(marker in lowered for marker in source_markers):
                count += 1
        return count

    @staticmethod
    def _select_initial_source(
        source_order: list[str], reachability: dict[str, dict[str, Any]]
    ) -> str:
        for source in source_order:
            probe = reachability.get(source, {})
            if probe.get("reachable"):
                return source
        return source_order[0] if source_order else AI4S_DATASETS_SOURCE

    def _next_source(self, state: DatasetSelectionState) -> str | None:
        if state.current_source not in state.source_order:
            return None
        idx = state.source_order.index(state.current_source)
        if idx + 1 >= len(state.source_order):
            return None
        return state.source_order[idx + 1]

    def _detect_next_source_usage(
        self,
        state: DatasetSelectionState,
        messages: list[str],
    ) -> str:
        if not messages:
            return ""
        next_source = self._next_source(state)
        if not next_source:
            return ""
        latest_text = "\n".join(messages[-6:]).lower()
        source_keywords = self._SOURCE_KEYWORDS.get(next_source, ())
        if source_keywords and any(keyword in latest_text for keyword in source_keywords):
            return next_source
        return ""

    @staticmethod
    def _should_force_advance_to_detected_source(
        state: DatasetSelectionState,
        *,
        fallback_reason: str,
        detected_source: str,
    ) -> bool:
        prior_reason = str(
            state.last_fallback_reason or state.fallback_reason or fallback_reason or ""
        ).strip()
        return bool(
            detected_source
            and state.fallback_triggered
            and DatasetSelector._is_fixed_pool_policy_violation_reason(prior_reason)
            and DatasetSelector._is_fixed_pool_policy_violation_reason(fallback_reason)
        )

    def _should_sync_detected_source_from_carryover(
        self,
        state: DatasetSelectionState,
        *,
        stage_state: dict[str, Any] | None,
        artifact_probe: dict[str, Any] | None,
        detected_source: str,
    ) -> bool:
        if not detected_source:
            return False
        return self._is_stage1_root_artifact_carryover(
            stage_state=stage_state,
            artifact_probe=artifact_probe,
        )

    def _next_candidate_for_source(
        self,
        state: DatasetSelectionState,
    ) -> dict[str, Any] | None:
        candidates = state.candidate_pool.get(state.current_source, [])
        if not isinstance(candidates, list):
            return None
        next_index = state.selected_candidate_index + 1
        if next_index >= len(candidates):
            return None
        candidate = candidates[next_index]
        if not isinstance(candidate, dict):
            return None
        return json.loads(json.dumps(candidate))

    @staticmethod
    def _load_ai4s_dataset_catalog_entries() -> list[dict[str, Any]]:
        return load_ai4s_dataset_catalog_entries(project_root=PROJECT_ROOT)

    @staticmethod
    def _candidate_priority_key(entry: dict[str, Any]) -> tuple[int, str]:
        name = str(entry.get("name", "") or "").strip()
        normalized = name.lower()
        try:
            priority = AI4S_LOCAL_CANDIDATE_PRIORITY.index(normalized)
        except ValueError:
            priority = len(AI4S_LOCAL_CANDIDATE_PRIORITY)
        return priority, normalized

    @staticmethod
    def _resolve_catalog_entry_source_family(entry: dict[str, Any]) -> str:
        explicit_family = str(entry.get("source_family", "") or "").strip().lower()
        if explicit_family in {"local", "huggingface", "openml", "uci"}:
            return explicit_family

        source = str(entry.get("source", "") or "").strip().lower()
        if not source or source.startswith("local:") or "ai4s_datasets" in source:
            return "local"
        if "huggingface.co" in source:
            return "huggingface"
        if "openml" in source:
            return "openml"
        if "uci" in source or "archive.ics.uci.edu" in source or "ucirepo" in source:
            return "uci"
        return "local"

    @staticmethod
    def _catalog_entry_status(entry: dict[str, Any]) -> str:
        return str(entry.get("status", "ready") or "ready").strip().lower() or "ready"

    @classmethod
    def _catalog_entry_is_usable(cls, entry: dict[str, Any]) -> bool:
        return is_ai4s_dataset_entry_usable(entry)

    @staticmethod
    def _catalog_entry_domain_tags(entry: dict[str, Any]) -> list[str]:
        tags = _normalize_text_list(entry.get("domain_tags", []))
        if tags:
            return tags

        resolved_paths = _normalize_text_list(entry.get("resolved_paths", []))
        name = str(entry.get("name", "") or "").strip().lower()
        description = str(entry.get("description", "") or "").strip().lower()
        joined = " ".join(
            [name, description, " ".join(path.lower() for path in resolved_paths)]
        )
        inferred: list[str] = []
        if any(marker in joined for marker in ("protein", ".pdb", "casp", "ensemble")):
            inferred.extend(["protein", "structure"])
        if any(marker in joined for marker in ("qm9", "molecule", "molecular", "chemistry")):
            inferred.extend(["chemistry", "molecular_property_prediction"])
        inferred.extend(["local", "ai4s_datasets"])
        deduped: list[str] = []
        for tag in inferred:
            if tag and tag not in deduped:
                deduped.append(tag)
        return deduped

    @staticmethod
    def _catalog_entry_notes(entry: dict[str, Any]) -> list[str]:
        return _normalize_text_list(entry.get("notes", []), limit=6)

    def _build_ai4s_datasets_candidates(self, domain: str) -> list[dict[str, Any]]:
        resolved_domain = self._resolve_catalog_domain(domain)
        catalog_entries = sorted(
            self._load_ai4s_dataset_catalog_entries(),
            key=self._candidate_priority_key,
        )
        candidates: list[dict[str, Any]] = []

        for entry in catalog_entries:
            if not self._catalog_entry_is_usable(entry):
                continue
            entry_name = str(entry.get("name", "") or "").strip()
            description = str(entry.get("description", "") or "").strip()
            modality = str(entry.get("modality", "") or "").strip()
            resolved_paths = [
                str(path).strip()
                for path in entry.get("resolved_paths", [])
                if str(path).strip()
            ] if isinstance(entry.get("resolved_paths", []), list) else []
            domain_tags = self._catalog_entry_domain_tags(entry)
            search_blob = " ".join(
                [
                    entry_name.lower(),
                    description.lower(),
                    modality.lower(),
                    " ".join(tag.lower() for tag in domain_tags),
                    " ".join(path.lower() for path in resolved_paths),
                ]
            )
            if resolved_domain == "protein_structure" and not any(
                marker in search_blob
                for marker in ("protein", "structure", ".pdb", "casp", "ensemble")
            ):
                continue

            target_id = f"{AI4S_DATASETS_SOURCE}::{entry_name}"
            candidates.append(
                {
                    "source": AI4S_DATASETS_SOURCE,
                    "dataset_name": entry_name,
                    "dataset_id": target_id,
                    "url": "",
                    "version": "local",
                    "citation": "Local AI4S dataset catalog entry.",
                    "description": description,
                    "domain_tags": domain_tags,
                    "is_synthetic": False,
                    "selection_reason": (
                        "Prefer locally curated AI4S datasets before remote acquisition."
                    ),
                    "resolved_paths": resolved_paths,
                    "loader": {
                        "library": "local_files",
                        "entrypoint": "load_from_ai4s_datasets",
                        "kwargs": {
                            "dataset_root": AI4S_DATASETS_SANDBOX_ROOT,
                            "catalog_path": AI4S_DATASETS_CATALOG_SANDBOX_PATH,
                            "readme_path": AI4S_DATASETS_README_SANDBOX_PATH,
                            "dataset_name": entry_name,
                            "resolved_paths": resolved_paths,
                        },
                        "subset_strategy": "curated_local_subset",
                        "subset_value": len(resolved_paths),
                        "notes": [
                            "Inspect ai4s_datasets/README.md before choosing the local dataset.",
                            "Keep local dataset usage inside ai4s_datasets rather than arbitrary workspace paths.",
                        ],
                    },
                    "local_cache": {
                        "dataset_root": AI4S_DATASETS_SANDBOX_ROOT,
                        "target_dir": AI4S_DATASETS_SANDBOX_ROOT,
                        "readme_path": AI4S_DATASETS_README_SANDBOX_PATH,
                        "catalog_path": AI4S_DATASETS_CATALOG_SANDBOX_PATH,
                    },
                }
            )

        if candidates:
            return candidates

        pdb_files = sorted(path.name for path in AI4S_DATASETS_ROOT.glob("*.pdb"))
        if not pdb_files:
            return []

        return [
            {
                "source": AI4S_DATASETS_SOURCE,
                "dataset_name": "local_pdb_bundle",
                "dataset_id": f"{AI4S_DATASETS_SOURCE}::local_pdb_bundle",
                "url": "",
                "version": "local",
                "citation": "Local AI4S datasets directory scan.",
                "description": "Fallback local protein-structure bundle from ai4s_datasets.",
                "domain_tags": ["protein", "structure", "local", "ai4s_datasets"],
                "is_synthetic": False,
                "selection_reason": "Fallback to local ai4s_datasets PDB bundle.",
                "resolved_paths": pdb_files,
                "loader": {
                    "library": "local_files",
                    "entrypoint": "load_from_ai4s_datasets",
                    "kwargs": {
                        "dataset_root": AI4S_DATASETS_SANDBOX_ROOT,
                        "readme_path": AI4S_DATASETS_README_SANDBOX_PATH,
                        "resolved_paths": pdb_files,
                    },
                    "subset_strategy": "all_local_pdbs",
                    "subset_value": len(pdb_files),
                    "notes": [
                        "Use local ai4s_datasets PDB files before remote downloads.",
                    ],
                },
                "local_cache": {
                    "dataset_root": AI4S_DATASETS_SANDBOX_ROOT,
                    "target_dir": AI4S_DATASETS_SANDBOX_ROOT,
                    "readme_path": AI4S_DATASETS_README_SANDBOX_PATH,
                    "catalog_path": AI4S_DATASETS_CATALOG_SANDBOX_PATH,
                },
            }
        ]

    @staticmethod
    def _attach_local_cache_metadata(candidate: dict[str, Any]) -> dict[str, Any]:
        candidate = json.loads(json.dumps(candidate))
        source = str(candidate.get("source", "") or "").strip().lower()
        loader = candidate.get("loader", {}) if isinstance(candidate.get("loader", {}), dict) else {}
        kwargs = loader.get("kwargs", {}) if isinstance(loader.get("kwargs", {}), dict) else {}
        notes = list(loader.get("notes", [])) if isinstance(loader.get("notes", []), list) else []

        if source == "huggingface":
            kwargs.setdefault("cache_dir", f"{AI4S_DATASETS_SANDBOX_ROOT}/huggingface")
        elif source == "openml":
            kwargs.setdefault("data_home", f"{AI4S_DATASETS_SANDBOX_ROOT}/openml")

        cache_target = (
            AI4S_DATASETS_SANDBOX_ROOT
            if source == AI4S_DATASETS_SOURCE
            else f"{AI4S_DATASETS_SANDBOX_ROOT}/{source}"
        )
        cache_note = (
            f"Store fetched artifacts under {cache_target} and keep README.md updated with the dataset summary."
        )
        if cache_note not in notes:
            notes.append(cache_note)

        loader["kwargs"] = kwargs
        loader["notes"] = notes
        candidate["loader"] = loader
        candidate["local_cache"] = {
            "dataset_root": AI4S_DATASETS_SANDBOX_ROOT,
            "target_dir": cache_target,
            "readme_path": AI4S_DATASETS_README_SANDBOX_PATH,
            "catalog_path": AI4S_DATASETS_CATALOG_SANDBOX_PATH,
        }
        return candidate

    def _refresh_ai4s_datasets_readme(self) -> None:
        refresh_ai4s_dataset_readme(project_root=PROJECT_ROOT)

    def _build_candidate_pool(
        self,
        domain: str,
        source_order: list[str],
    ) -> dict[str, list[dict[str, Any]]]:
        catalog_key = self._resolve_catalog_domain(domain)
        catalog = (
            PROTEIN_STRUCTURE_CANDIDATE_POOL
            if catalog_key == "protein_structure"
            else PROTEIN_STRUCTURE_CANDIDATE_POOL
        )
        pool: dict[str, list[dict[str, Any]]] = {}
        for source in source_order:
            if source == AI4S_DATASETS_SOURCE:
                pool[source] = self._build_ai4s_datasets_candidates(domain)
                continue

            candidates = catalog.get(source, [])
            pool[source] = [
                self._attach_local_cache_metadata(candidate)
                for candidate in candidates
                if isinstance(candidate, dict)
            ]
        return pool

    @staticmethod
    def _resolve_catalog_domain(domain: str) -> str:
        normalized = str(domain or "").strip().lower()
        if "protein" in normalized:
            return "protein_structure"
        return "protein_structure"

    @staticmethod
    def _select_candidate_for_source(
        candidate_pool: dict[str, list[dict[str, Any]]],
        source: str,
        *,
        candidate_index: int = 0,
    ) -> dict[str, Any]:
        candidates = candidate_pool.get(source, [])
        if isinstance(candidates, list):
            for idx, candidate in enumerate(candidates):
                if idx < max(candidate_index, 0):
                    continue
                if isinstance(candidate, dict):
                    return json.loads(json.dumps(candidate))
        return {}

    @staticmethod
    def _candidate_index_for_source(
        candidate_pool: dict[str, list[dict[str, Any]]],
        source: str,
        candidate: dict[str, Any] | None,
    ) -> int:
        candidates = candidate_pool.get(source, [])
        if not isinstance(candidates, list) or not isinstance(candidate, dict):
            return 0
        candidate_id = str(candidate.get("dataset_id", "") or "").strip().lower()
        candidate_name = str(candidate.get("dataset_name", "") or "").strip().lower()
        for idx, item in enumerate(candidates):
            if not isinstance(item, dict):
                continue
            item_id = str(item.get("dataset_id", "") or "").strip().lower()
            item_name = str(item.get("dataset_name", "") or "").strip().lower()
            if candidate_id and candidate_id == item_id:
                return idx
            if candidate_name and candidate_name == item_name:
                return idx
        return 0

    @staticmethod
    def _candidate_matches_data_source(
        candidate: dict[str, Any] | None,
        data_source: dict[str, Any] | None,
    ) -> bool:
        if not isinstance(candidate, dict) or not isinstance(data_source, dict):
            return False
        dataset_id = str(data_source.get("dataset_id", "") or "").strip().lower()
        dataset_name = str(data_source.get("dataset_name", "") or "").strip().lower()
        dataset_url = str(data_source.get("url", "") or "").strip().lower()
        candidate_id = str(candidate.get("dataset_id", "") or "").strip().lower()
        candidate_name = str(candidate.get("dataset_name", "") or "").strip().lower()
        candidate_url = str(candidate.get("url", "") or "").strip().lower()
        if dataset_id and candidate_id and dataset_id != candidate_id:
            return False
        if dataset_name and candidate_name and dataset_name != candidate_name:
            return False
        if dataset_url and candidate_url and dataset_url != candidate_url:
            return False
        if dataset_id and candidate_id and dataset_id == candidate_id:
            return True
        if dataset_url and candidate_url and dataset_url == candidate_url:
            return True
        if dataset_name and candidate_name and dataset_name == candidate_name:
            return True
        return False

    @classmethod
    def _resolve_candidate_from_data_source(
        cls,
        candidate_pool: dict[str, list[dict[str, Any]]],
        source: str,
        data_source: dict[str, Any],
    ) -> dict[str, Any] | None:
        candidates = (
            candidate_pool.get(source, [])
            if isinstance(candidate_pool.get(source, []), list)
            else []
        )
        if not candidates:
            return None

        for candidate in candidates:
            if cls._candidate_matches_data_source(candidate, data_source):
                return json.loads(json.dumps(candidate))
        return None

    @classmethod
    def _infer_candidate_source_from_data_source(
        cls,
        candidate_pool: dict[str, list[dict[str, Any]]],
        source_order: list[str],
        data_source: dict[str, Any] | None,
        *,
        observed_source: str = "",
    ) -> tuple[str, dict[str, Any] | None]:
        data_source = data_source if isinstance(data_source, dict) else {}
        normalized_observed_source = cls._normalize_source_key(observed_source)
        observed_source_family = cls._resolve_source_family(
            normalized_observed_source,
            source_order,
        )
        preferred_sources: list[str] = []
        for source in (normalized_observed_source, observed_source_family):
            if source and source in source_order and source not in preferred_sources:
                preferred_sources.append(source)
        for source in [*preferred_sources, *source_order]:
            if source not in source_order:
                continue
            candidate = cls._resolve_candidate_from_data_source(
                candidate_pool,
                source,
                data_source,
            )
            if candidate is not None:
                return source, candidate
        fallback_source = preferred_sources[0] if preferred_sources else ""
        return fallback_source, None

    @staticmethod
    def _ordered_sources_from_preference(
        source_order: list[str],
        preferred_source: str,
    ) -> list[str]:
        if preferred_source not in source_order:
            return list(source_order)
        start_idx = source_order.index(preferred_source)
        return list(source_order[start_idx:])

    def _resolve_plan_source(
        self,
        source_order: list[str],
        *,
        preferred_source: str,
        reachability: dict[str, dict[str, Any]],
    ) -> str:
        ordered_sources = self._ordered_sources_from_preference(
            source_order,
            preferred_source or (source_order[0] if source_order else ""),
        )
        for source in ordered_sources:
            probe = reachability.get(source, {})
            if probe.get("reachable"):
                return source
        return ordered_sources[0] if ordered_sources else AI4S_DATASETS_SOURCE

    def _probe_source_reachability(
        self, source_order: list[str]
    ) -> dict[str, dict[str, Any]]:
        probes: dict[str, dict[str, Any]] = {}
        for source in source_order:
            probes[source] = self._probe_single_source(source)
        return probes

    def _probe_single_source(self, source: str) -> dict[str, Any]:
        if source == AI4S_DATASETS_SOURCE:
            dataset_root_exists = AI4S_DATASETS_ROOT.exists()
            catalog_exists = AI4S_DATASETS_CATALOG_PATH.exists()
            readme_exists = AI4S_DATASETS_README_PATH.exists()
            if dataset_root_exists:
                return {
                    "reachable": True,
                    "probe_url": AI4S_DATASETS_SANDBOX_ROOT,
                    "status_code": 200,
                    "error": "",
                    "catalog_exists": catalog_exists,
                    "readme_exists": readme_exists,
                }
            return {
                "reachable": False,
                "probe_url": AI4S_DATASETS_SANDBOX_ROOT,
                "status_code": "",
                "error": "ai4s_datasets directory missing",
                "catalog_exists": catalog_exists,
                "readme_exists": readme_exists,
            }

        source_urls = self._probe_urls_for_source(source)

        if not source_urls:
            return {
                "reachable": False,
                "probe_url": "",
                "error": f"No probe url for source={source}",
            }

        errors: list[str] = []
        for source_url in source_urls:
            try:
                response = requests.head(
                    source_url,
                    timeout=self.probe_timeout_seconds,
                    allow_redirects=True,
                )
                if response.ok:
                    return {
                        "reachable": True,
                        "probe_url": source_url,
                        "status_code": response.status_code,
                        "error": "",
                    }
                errors.append(f"{source_url}: HTTP {response.status_code}")
            except Exception as exc:
                errors.append(f"{source_url}: {exc}")

        return {
            "reachable": False,
            "probe_url": source_urls[0],
            "error": " | ".join(errors[:3]),
        }

    @staticmethod
    def _probe_urls_for_source(source: str) -> list[str]:
        if source == "huggingface":
            urls: list[str] = []
            hf_endpoint = str(os.getenv("HF_ENDPOINT", "") or "").strip()
            if hf_endpoint:
                urls.append(hf_endpoint.rstrip("/"))
            urls.extend(["https://huggingface.co", "https://hf-mirror.com"])
            deduped: list[str] = []
            seen: set[str] = set()
            for item in urls:
                if not item or item in seen:
                    continue
                seen.add(item)
                deduped.append(item)
            return deduped

        source_url = {
            "openml": "https://www.openml.org",
            "uci": "https://archive.ics.uci.edu",
            "sklearn": "https://scikit-learn.org",
        }.get(source)
        return [source_url] if source_url else []

    @staticmethod
    def _proxy_and_mirror_hints() -> list[str]:
        hints: list[str] = []
        if os.getenv("HTTPS_PROXY") or os.getenv("HTTP_PROXY"):
            hints.append(
                "Proxy appears configured via HTTP(S)_PROXY. Reuse it for dataset downloads."
            )
        else:
            hints.append(
                "If network is restricted, set HTTP_PROXY/HTTPS_PROXY before retrying remote downloads."
            )
        hf_endpoint = os.getenv("HF_ENDPOINT")
        if hf_endpoint:
            hints.append(f"Use existing HF_ENDPOINT={hf_endpoint} for Hub access.")
        else:
            hints.append(
                "If HF Hub is blocked, set HF_ENDPOINT=https://hf-mirror.com and retry once."
            )
        return hints

    def _build_initial_source_instruction(self, state: DatasetSelectionState) -> str:
        chain = " -> ".join(state.source_order)
        source_candidates = (
            state.candidate_pool.get(state.current_source, [])
            if isinstance(state.candidate_pool.get(state.current_source, []), list)
            else []
        )
        source_candidate_order = " -> ".join(
            str(candidate.get("dataset_id", "") or "").strip()
            for candidate in source_candidates
            if isinstance(candidate, dict) and str(candidate.get("dataset_id", "") or "").strip()
        )
        reachability_lines = []
        for src in state.source_order:
            probe = state.source_reachability.get(src, {})
            reachable = probe.get("reachable", False)
            reachability_lines.append(
                f"- {src}: reachable={reachable}, probe_url={probe.get('probe_url', '')}, "
                f"error={probe.get('error', '')}"
            )
        network_hints = "\n".join(
            f"- {line}" for line in self._proxy_and_mirror_hints()
        )
        candidate = state.selected_candidate
        loader_call = self._describe_candidate_loader(candidate)
        helper_command = self._build_helper_command(
            preferred_source=state.current_source,
            stage_name=DEFAULT_STAGE2_STAGE_NAME,
        )
        local_cache = (
            candidate.get("local_cache", {})
            if isinstance(candidate.get("local_cache", {}), dict)
            else {}
        )
        target_dir = str(local_cache.get("target_dir", "") or "").strip()
        source_guardrails = "\n".join(
            f"- {line}"
            for line in self._build_source_specific_guardrails(
                source=state.current_source,
                candidate=candidate,
            )
        )

        instruction = (
            "Deterministic Stage 2 dataset policy initialization:\n"
            f"- Policy chain: {chain}\n"
            f"- Domain: {state.domain}\n"
            f"- Start with source: {state.current_source}\n"
            f"- Fixed candidate order for source {state.current_source}: {source_candidate_order or 'none'}\n"
            f"- Fixed candidate: {candidate.get('dataset_id', '')} ({candidate.get('dataset_name', '')})\n"
            f"- Fixed candidate URL: {candidate.get('url', '')}\n"
            f"- Exact loader contract: {loader_call}\n"
            "- Source reachability probes:\n"
            f"{chr(10).join(reachability_lines)}\n"
            "- Network/mirror guidance:\n"
            f"{network_hints}\n"
            "- For Stage 2 real-data validation, run the repository helper first:\n"
            f"  {helper_command}\n"
            "- The helper writes a deterministic selection plan and a base dataset_manifest.json.\n"
            "- Your very next action must be either the helper command above or the exact loader contract above.\n"
            f"- Check {AI4S_DATASETS_README_SANDBOX_PATH} and {AI4S_DATASETS_CATALOG_SANDBOX_PATH} before improvising dataset choices.\n"
            "- Do not spend a turn listing, browsing, comparing, or inspecting any other datasets before attempting the fixed candidate.\n"
            "- Do not call datasets.list_datasets, do not browse for arbitrary new datasets, "
            "and do not use ad-hoc Python one-liners for dataset discovery.\n"
            "- Load only the exact fixed candidate above. If that candidate fails, wait for the "
            "supervisor fallback instruction instead of inventing a new dataset identifier.\n"
            "- Stay on the current source until the fixed candidates for that source are exhausted; only then move to the next source in the chain.\n"
            "- If the helper path is missing in the sandbox, use the exact fixed candidate and exact loader contract above directly; "
            "do not substitute a different dataset.\n"
            f"- If the candidate needs downloading or caching, place it under {target_dir or AI4S_DATASETS_SANDBOX_ROOT} and keep README.md updated.\n"
            "- Any out-of-pool dataset identifier, OpenML/UCI search, or dataset discovery API call "
            "will be treated as a policy violation and trigger deterministic fallback.\n"
            "- Stay inside the fixed candidate pool and fallback order above.\n"
            "- After the helper selects the candidate, load that exact dataset, keep runtime lightweight, "
            "and preserve the helper provenance in dataset_manifest.json."
        )
        if source_guardrails:
            instruction += "\n- Source-specific hard guardrails:\n" + source_guardrails
        return instruction

    def _apply_artifact_probe_reconciliation(
        self,
        state: DatasetSelectionState,
        *,
        artifact_probe: dict[str, Any] | None = None,
        completion_status: bool | None = None,
    ) -> bool:
        artifact_probe = artifact_probe if isinstance(artifact_probe, dict) else {}
        details = (
            artifact_probe.get("details", {})
            if isinstance(artifact_probe.get("details", {}), dict)
            else {}
        )
        dataset_manifest_probe = (
            details.get("dataset_manifest_json", {})
            if isinstance(details.get("dataset_manifest_json", {}), dict)
            else {}
        )
        if not (
            dataset_manifest_probe.get("present", False)
            and dataset_manifest_probe.get("parsed", False)
            and dataset_manifest_probe.get("ready", False)
        ):
            return False

        data_source = (
            dataset_manifest_probe.get("data_source", {})
            if isinstance(dataset_manifest_probe.get("data_source", {}), dict)
            else {}
        )
        observed_source = self._normalize_source_key(
            data_source.get("source") or dataset_manifest_probe.get("source", "")
        )
        resolved_source, selected_candidate = self._infer_candidate_source_from_data_source(
            state.candidate_pool,
            state.source_order,
            data_source,
            observed_source=observed_source,
        )
        if (
            not resolved_source
            or resolved_source not in state.source_order
            or selected_candidate is None
        ):
            return False

        changed = False
        if state.current_source != resolved_source:
            state.current_source = resolved_source
            changed = True
        if state.selected_source != resolved_source:
            state.selected_source = resolved_source
            changed = True
        resolved_index = self._candidate_index_for_source(
            state.candidate_pool,
            resolved_source,
            selected_candidate,
        )
        if state.selected_candidate_index != resolved_index:
            state.selected_candidate_index = resolved_index
            changed = True
        if state.selected_candidate != selected_candidate:
            state.selected_candidate = selected_candidate
            changed = True

        should_complete = (
            bool(completion_status)
            if completion_status is not None
            else bool(dataset_manifest_probe.get("ready", False))
        )
        if should_complete and state.status != "completed":
            state.status = "completed"
            changed = True

        evidence = (
            "Artifact dataset manifest reconciled selector to "
            f"{resolved_source} from dataset_manifest.json."
        )
        if evidence not in state.evidence:
            state.evidence.append(evidence)
            changed = True
        return changed

    def _build_fallback_instruction(
        self,
        *,
        from_source: str,
        to_source: str,
        reason: str,
        state: DatasetSelectionState,
    ) -> str:
        mirror_hints = "\n".join(f"- {line}" for line in self._proxy_and_mirror_hints())
        candidate = state.selected_candidate
        loader_call = self._describe_candidate_loader(candidate)
        helper_command = self._build_helper_command(
            preferred_source=to_source,
            stage_name=DEFAULT_STAGE2_STAGE_NAME,
        )
        local_cache = (
            candidate.get("local_cache", {})
            if isinstance(candidate.get("local_cache", {}), dict)
            else {}
        )
        target_dir = str(local_cache.get("target_dir", "") or "").strip()
        source_guardrails = "\n".join(
            f"- {line}"
            for line in self._build_source_specific_guardrails(
                source=to_source,
                candidate=candidate,
            )
        )
        instruction = (
            "Dataset fallback policy triggered.\n"
            f"Reason: {reason}\n"
            f"Switch source: {from_source} -> {to_source}\n"
            f"Fallback chain: {' -> '.join(state.source_order)}\n"
            f"Fixed fallback candidate: {candidate.get('dataset_id', '')} ({candidate.get('dataset_name', '')})\n"
            f"Candidate URL: {candidate.get('url', '')}\n"
            f"Exact fallback loader contract: {loader_call}\n"
            "Before switching, you may attempt one quick network retry with proxy/mirror settings:\n"
            f"{mirror_hints}\n"
            "Then rerun the helper with the next preferred source:\n"
            f"  {helper_command}\n"
            "Your very next action must be either the helper command above or the exact fallback loader contract above.\n"
            "Do not spend a turn listing, browsing, comparing, or inspecting other datasets.\n"
            "If the helper path is missing in the sandbox, use the exact fallback candidate and exact fallback loader contract above directly.\n"
            f"Any downloaded files must be cached under {target_dir or AI4S_DATASETS_SANDBOX_ROOT} and reflected in README.md.\n"
            "Do not search for additional datasets outside the fixed pool, and do not switch sources "
            "merely to repair Stage 2 artifact formatting.\n"
            "After the helper rewrites the deterministic plan, continue the same experiment pipeline, "
            "rerun end-to-end, and preserve provenance in dataset_manifest.json."
        )
        if source_guardrails:
            instruction += "\nSource-specific hard guardrails:\n" + source_guardrails
        return instruction

    def _build_intra_source_fallback_instruction(
        self,
        *,
        source: str,
        reason: str,
        previous_candidate: dict[str, Any],
        state: DatasetSelectionState,
    ) -> str:
        mirror_hints = "\n".join(f"- {line}" for line in self._proxy_and_mirror_hints())
        candidate = state.selected_candidate
        loader_call = self._describe_candidate_loader(candidate)
        helper_command = self._build_helper_command(
            preferred_source=source,
            stage_name=DEFAULT_STAGE2_STAGE_NAME,
        )
        local_cache = (
            candidate.get("local_cache", {})
            if isinstance(candidate.get("local_cache", {}), dict)
            else {}
        )
        target_dir = str(local_cache.get("target_dir", "") or "").strip()
        source_guardrails = "\n".join(
            f"- {line}"
            for line in self._build_source_specific_guardrails(
                source=source,
                candidate=candidate,
            )
        )
        instruction = (
            "Dataset fallback policy triggered.\n"
            f"Reason: {reason}\n"
            f"Stay on source: {source}\n"
            "Advance to the next fixed candidate within the same source before falling back to another source.\n"
            f"Previous candidate: {previous_candidate.get('dataset_id', '')} ({previous_candidate.get('dataset_name', '')})\n"
            f"Next fixed candidate: {candidate.get('dataset_id', '')} ({candidate.get('dataset_name', '')})\n"
            f"Candidate URL: {candidate.get('url', '')}\n"
            f"Exact fallback loader contract: {loader_call}\n"
            "You may attempt one quick network retry with proxy/mirror settings:\n"
            f"{mirror_hints}\n"
            "Then rerun the helper while keeping HuggingFace as the preferred source:\n"
            f"  {helper_command}\n"
            "Your very next action must be either the helper command above or the exact fallback loader contract above.\n"
            "Do not spend a turn listing, browsing, comparing, or inspecting other datasets.\n"
            "If the helper path is missing in the sandbox, use the exact fixed candidate and exact loader contract above directly.\n"
            f"Any downloaded files must be cached under {target_dir or AI4S_DATASETS_SANDBOX_ROOT} and reflected in README.md.\n"
            "Do not search for additional datasets outside the fixed pool. Only after all fixed candidates for this source fail may you move to the next source in the chain.\n"
            "After the helper rewrites the deterministic plan, continue the same experiment pipeline, rerun end-to-end, and preserve provenance in dataset_manifest.json."
        )
        if source_guardrails:
            instruction += "\nSource-specific hard guardrails:\n" + source_guardrails
        return instruction

    def _build_current_candidate_repin_instruction(
        self,
        *,
        source: str,
        reason: str,
        state: DatasetSelectionState,
    ) -> str:
        mirror_hints = "\n".join(f"- {line}" for line in self._proxy_and_mirror_hints())
        candidate = state.selected_candidate
        loader_call = self._describe_candidate_loader(candidate)
        helper_command = self._build_helper_command(
            preferred_source=source,
            stage_name=DEFAULT_STAGE2_STAGE_NAME,
        )
        local_cache = (
            candidate.get("local_cache", {})
            if isinstance(candidate.get("local_cache", {}), dict)
            else {}
        )
        target_dir = str(local_cache.get("target_dir", "") or "").strip()
        source_guardrails = "\n".join(
            f"- {line}"
            for line in self._build_source_specific_guardrails(
                source=source,
                candidate=candidate,
            )
        )
        instruction = (
            "Dataset fallback policy triggered.\n"
            f"Reason: {reason}\n"
            f"Stay on source: {source}\n"
            "Policy correction: the observed HuggingFace dataset drift does not count as a real candidate failure.\n"
            f"Pinned fixed candidate: {candidate.get('dataset_id', '')} ({candidate.get('dataset_name', '')})\n"
            f"Candidate URL: {candidate.get('url', '')}\n"
            f"Exact pinned loader contract: {loader_call}\n"
            "You may attempt one quick network retry with proxy/mirror settings:\n"
            f"{mirror_hints}\n"
            "Then rerun the helper while keeping HuggingFace as the preferred source:\n"
            f"  {helper_command}\n"
            "Your very next action must be either the helper command above or the exact pinned loader contract above.\n"
            "Do not spend a turn listing, browsing, comparing, or inspecting other datasets.\n"
            "Do not browse alternate HuggingFace repos, and do not substitute the pinned candidate with another out-of-pool dataset.\n"
            f"Any downloaded files must be cached under {target_dir or AI4S_DATASETS_SANDBOX_ROOT} and reflected in README.md.\n"
            "Only after this pinned candidate produces a real runtime or acquisition failure may you advance to the next fixed HuggingFace candidate.\n"
            "Only after the fixed HuggingFace candidates genuinely fail may you move to OpenML.\n"
            "After the helper rewrites the deterministic plan, continue the same experiment pipeline, rerun end-to-end, and preserve provenance in dataset_manifest.json."
        )
        if source_guardrails:
            instruction += "\nSource-specific hard guardrails:\n" + source_guardrails
        return instruction

    @staticmethod
    def _build_source_specific_guardrails(
        *,
        source: str,
        candidate: dict[str, Any] | None,
    ) -> list[str]:
        candidate = candidate if isinstance(candidate, dict) else {}
        source_key = str(source or "").strip().lower()
        dataset_id = str(candidate.get("dataset_id", "") or "").strip()
        local_cache = (
            candidate.get("local_cache", {})
            if isinstance(candidate.get("local_cache", {}), dict)
            else {}
        )
        target_dir = str(local_cache.get("target_dir", "") or "").strip()
        if source_key == AI4S_DATASETS_SOURCE:
            return [
                "Prefer the curated datasets already present under ai4s_datasets before any remote fetch.",
                f"Inspect {AI4S_DATASETS_README_SANDBOX_PATH} and keep usage pinned to catalogued entries under {AI4S_DATASETS_SANDBOX_ROOT}.",
                f"Keep dataset_manifest.json pinned to source=ai4s_datasets and dataset_id={dataset_id or 'the fixed ai4s_datasets id above'}.",
                "If you build a narrower PDB pair or chain split, record that under split/description/helper metadata instead of replacing dataset_name or dataset_id.",
                "Do not jump to arbitrary local workspace files outside ai4s_datasets.",
            ]
        if source_key == "openml":
            return [
                "Use only the fixed OpenML record above; do not substitute any other source.",
                f"Keep dataset_manifest.json pinned to source=openml and dataset_id={dataset_id or 'the fixed OpenML id above'}.",
                f"Cache the fetched OpenML payload under {target_dir or AI4S_DATASETS_SANDBOX_ROOT} and keep README.md aligned.",
                "Do not substitute the fixed candidate with arbitrary local files outside ai4s_datasets.",
            ]
        if source_key == "uci":
            return [
                "Use only the fixed UCI record above; do not substitute any other source.",
                f"Keep dataset_manifest.json pinned to source=uci and dataset_id={dataset_id or 'the fixed UCI id above'}.",
                f"Cache the fetched UCI payload under {target_dir or AI4S_DATASETS_SANDBOX_ROOT} and keep README.md aligned.",
                "Do not substitute the fixed candidate with arbitrary local files outside ai4s_datasets.",
            ]
        if source_key == "huggingface":
            return [
                "Use only the fixed HuggingFace dataset id above before advancing to the next fixed HuggingFace candidate.",
                f"Cache downloaded HuggingFace artifacts under {target_dir or AI4S_DATASETS_SANDBOX_ROOT} and keep README.md aligned.",
                "Do not browse alternate Hub datasets, and do not replace the fixed candidate with arbitrary out-of-pool sources.",
            ]
        return []

    @staticmethod
    def _is_fixed_pool_policy_violation_reason(fallback_reason: str) -> bool:
        normalized = str(fallback_reason or "").strip().lower()
        if not normalized:
            return False
        markers = (
            "dataset candidate drift outside the fixed pool",
            "dataset discovery outside the fixed candidate pool",
        )
        return any(marker in normalized for marker in markers)

    def _should_repin_current_huggingface_candidate(
        self,
        state: DatasetSelectionState,
        *,
        fallback_reason: str,
    ) -> bool:
        return (
            str(state.current_source or "").strip().lower() == "huggingface"
            and self._is_fixed_pool_policy_violation_reason(fallback_reason)
        )

    @staticmethod
    def _build_fallback_signature(
        state: DatasetSelectionState,
        fallback_reason: str,
    ) -> str:
        candidate_id = str(
            (
                state.selected_candidate
                if isinstance(state.selected_candidate, dict)
                else {}
            ).get("dataset_id", "")
            or ""
        ).strip().lower()
        return "::".join(
            [
                str(state.current_source or "").strip().lower(),
                candidate_id,
                str(fallback_reason or "").strip().lower(),
            ]
        )

    def _detect_fixed_pool_drift(
        self,
        state: DatasetSelectionState,
        messages: list[str],
        conversation_errors: list[str],
        observation_errors: list[str],
    ) -> str:
        text_parts: list[str] = []
        if isinstance(messages, list):
            text_parts.extend(str(item) for item in messages[-8:] if str(item).strip())
        if isinstance(conversation_errors, list):
            text_parts.extend(str(item) for item in conversation_errors[-3:] if str(item).strip())
        if isinstance(observation_errors, list):
            text_parts.extend(str(item) for item in observation_errors[-3:] if str(item).strip())
        if not text_parts:
            return ""

        combined_text = "\n".join(text_parts)
        lowered = combined_text.lower()
        if self._is_previous_source_runtime_carryover(
            state=state,
            text=lowered,
        ):
            return ""
        source_markers = self._ERROR_MARKERS_BY_SOURCE.get(state.current_source, ())
        if source_markers and any(marker in lowered for marker in source_markers):
            has_live_dataset_runtime_signal = any(
                marker in lowered for marker in self._DATASET_RUNTIME_MARKERS
            )
            if has_live_dataset_runtime_signal:
                return ""
        if any(marker in lowered for marker in self._ARBITRARY_DISCOVERY_MARKERS):
            return (
                f"Detected dataset discovery outside the fixed candidate pool while using "
                f"source={state.current_source}. Switching to next source in deterministic "
                "fallback chain."
            )

        allowed_ids = self._allowed_candidate_ids_for_source(
            state.candidate_pool,
            state.current_source,
        )
        referenced_ids = self._extract_dataset_identifiers_for_source(
            state.current_source,
            combined_text,
        )
        out_of_pool_ids = [
            dataset_id for dataset_id in referenced_ids if dataset_id not in allowed_ids
        ]
        if not out_of_pool_ids:
            return ""

        return (
            f"Detected dataset candidate drift outside the fixed pool while using "
            f"source={state.current_source}: {out_of_pool_ids[0]}. Switching to next "
            "source in deterministic fallback chain."
        )

    def _detect_artifact_source_drift(
        self,
        state: DatasetSelectionState,
        *,
        stage_state: dict[str, Any] | None,
        artifact_probe: dict[str, Any] | None,
    ) -> str:
        stage_state = stage_state if isinstance(stage_state, dict) else {}
        current_stage = str(stage_state.get("current_stage", "") or "").strip()
        if current_stage not in {
            "stage2_real_dataset_validation",
            "stage3_systematic_tuning",
            "stage4_research_exploration",
            "stage5_component_ablation",
        }:
            return ""
        artifact_probe = artifact_probe if isinstance(artifact_probe, dict) else {}
        if self._is_stage1_root_artifact_carryover(
            stage_state=stage_state,
            artifact_probe=artifact_probe,
        ):
            return ""
        details = (
            artifact_probe.get("details", {})
            if isinstance(artifact_probe.get("details", {}), dict)
            else {}
        )
        dataset_manifest_probe = (
            details.get("dataset_manifest_json", {})
            if isinstance(details.get("dataset_manifest_json", {}), dict)
            else {}
        )
        if not dataset_manifest_probe.get("present", False):
            return ""

        data_source = (
            dataset_manifest_probe.get("data_source", {})
            if isinstance(dataset_manifest_probe.get("data_source", {}), dict)
            else {}
        )
        observed_source = self._normalize_source_key(
            data_source.get("source") or dataset_manifest_probe.get("source", "")
        )
        if not observed_source:
            return ""
        inferred_source, matched_candidate = self._infer_candidate_source_from_data_source(
            state.candidate_pool,
            state.source_order,
            data_source,
            observed_source=observed_source,
        )
        observed_source_family = self._resolve_source_family(
            observed_source,
            state.source_order,
        )
        current_source = self._normalize_source_key(
            state.current_source or state.selected_source
        )
        if self._is_previous_source_manifest_carryover(
            current_source=current_source,
            observed_source_family=observed_source_family,
            source_order=state.source_order,
        ):
            return ""

        comparison_source = inferred_source or observed_source_family or observed_source
        if comparison_source not in state.source_order:
            return (
                f"Detected dataset source drift outside the fixed candidate pool: "
                f"source={observed_source}. Switching to next source in deterministic "
                "fallback chain."
            )
        if matched_candidate is not None:
            return ""

        allowed_ids = self._allowed_candidate_ids_for_source(
            state.candidate_pool,
            comparison_source,
        )
        allowed_names = self._allowed_candidate_names_for_source(
            state.candidate_pool,
            comparison_source,
        )
        allowed_urls = self._allowed_candidate_urls_for_source(
            state.candidate_pool,
            comparison_source,
        )
        observed_id = str(data_source.get("dataset_id", "") or "").strip().lower()
        observed_name = str(data_source.get("dataset_name", "") or "").strip().lower()
        observed_url = str(data_source.get("url", "") or "").strip().lower()
        if allowed_ids or allowed_names or allowed_urls:
            drift_ref = observed_id or observed_name or observed_url or observed_source
            return (
                f"Detected dataset manifest drift outside the fixed candidate pool while "
                f"using source={comparison_source}: {drift_ref}. Switching to next source "
                "in deterministic fallback chain."
            )
        return ""

    @staticmethod
    def _is_stage1_root_artifact_carryover(
        *,
        stage_state: dict[str, Any] | None,
        artifact_probe: dict[str, Any] | None,
    ) -> bool:
        stage_state = stage_state if isinstance(stage_state, dict) else {}
        artifact_probe = artifact_probe if isinstance(artifact_probe, dict) else {}
        if str(stage_state.get("current_stage", "") or "").strip() != DEFAULT_STAGE2_STAGE_NAME:
            return False

        details = (
            artifact_probe.get("details", {})
            if isinstance(artifact_probe.get("details", {}), dict)
            else {}
        )
        mismatch_marker = (
            "stage_name_mismatch:stage1_basic_validation->"
            "stage2_real_dataset_validation"
        )
        stage1_generated_marker = "/stage1/generated/"

        def _collect_probe_error_text(probe: dict[str, Any]) -> str:
            error_parts = [str(probe.get("error", "") or "").strip()]
            validation_errors = (
                probe.get("validation_errors", [])
                if isinstance(probe.get("validation_errors", []), list)
                else []
            )
            error_parts.extend(
                str(item).strip() for item in validation_errors if str(item).strip()
            )
            return ";".join(part for part in error_parts if part)

        dataset_error = str(
            _collect_probe_error_text(
                (
                    details.get("dataset_manifest_json", {})
                    if isinstance(details.get("dataset_manifest_json", {}), dict)
                    else {}
                )
            )
            or ""
        )
        run_error = str(
            _collect_probe_error_text(
                (
                    details.get("run_manifest_json", {})
                    if isinstance(details.get("run_manifest_json", {}), dict)
                    else {}
                )
            )
            or ""
        )
        normalized_run_error = run_error.replace("\\", "/")
        return (
            mismatch_marker in dataset_error
            or mismatch_marker in run_error
            or (
                "code_entrypoint_outside_stage_generated_dir" in normalized_run_error
                and stage1_generated_marker in normalized_run_error
            )
        )

    @staticmethod
    def _resolve_source_family(
        observed_source: str,
        source_order: list[str],
    ) -> str:
        normalized = str(observed_source or "").strip().lower()
        if not normalized:
            return ""
        if normalized in source_order:
            return normalized
        for source in source_order:
            source_key = str(source or "").strip().lower()
            if source_key and normalized.startswith(source_key):
                return source_key
        return ""

    @staticmethod
    def _is_previous_source_manifest_carryover(
        *,
        current_source: str,
        observed_source_family: str,
        source_order: list[str],
    ) -> bool:
        current_key = str(current_source or "").strip().lower()
        observed_key = str(observed_source_family or "").strip().lower()
        if not current_key or not observed_key or current_key == observed_key:
            return False
        if current_key not in source_order or observed_key not in source_order:
            return False
        return source_order.index(observed_key) < source_order.index(current_key)

    def _is_previous_source_runtime_carryover(
        self,
        *,
        state: DatasetSelectionState,
        text: str,
    ) -> bool:
        lowered = str(text or "").strip().lower()
        current_source = self._normalize_source_key(
            state.current_source or state.selected_source
        )
        if not lowered or current_source not in state.source_order:
            return False
        current_keywords = self._SOURCE_KEYWORDS.get(current_source, ())
        if any(keyword in lowered for keyword in current_keywords):
            return False

        current_index = state.source_order.index(current_source)
        if current_index <= 0:
            return False
        for source in reversed(state.source_order[:current_index]):
            source_key = self._normalize_source_key(source)
            source_keywords = self._SOURCE_KEYWORDS.get(source_key, ())
            if any(keyword in lowered for keyword in source_keywords):
                return True
        return False

    @staticmethod
    def _allowed_candidate_ids_for_source(
        candidate_pool: dict[str, list[dict[str, Any]]],
        source: str,
    ) -> set[str]:
        allowed: set[str] = set()
        for candidate in candidate_pool.get(source, []):
            if not isinstance(candidate, dict):
                continue
            dataset_id = str(candidate.get("dataset_id", "") or "").strip().lower()
            if dataset_id:
                allowed.add(dataset_id)
        return allowed

    @classmethod
    def _allowed_candidate_names_for_source(
        cls,
        candidate_pool: dict[str, list[dict[str, Any]]],
        source: str,
    ) -> set[str]:
        allowed: set[str] = set()
        for candidate in candidate_pool.get(source, []):
            if not isinstance(candidate, dict):
                continue
            dataset_name = str(candidate.get("dataset_name", "") or "").strip().lower()
            if dataset_name:
                allowed.add(dataset_name)
        return allowed

    @classmethod
    def _allowed_candidate_urls_for_source(
        cls,
        candidate_pool: dict[str, list[dict[str, Any]]],
        source: str,
    ) -> set[str]:
        allowed: set[str] = set()
        for candidate in candidate_pool.get(source, []):
            if not isinstance(candidate, dict):
                continue
            dataset_url = str(candidate.get("url", "") or "").strip().lower()
            if dataset_url:
                allowed.add(dataset_url)
        return allowed

    @staticmethod
    def _normalize_source_key(source: Any) -> str:
        normalized = str(source or "").strip().lower()
        aliases = {
            "hf": "huggingface",
            "huggingface_hub": "huggingface",
        }
        return aliases.get(normalized, normalized)

    @classmethod
    def _extract_dataset_identifiers_for_source(
        cls,
        source: str,
        text: str,
    ) -> list[str]:
        if not isinstance(text, str) or not text.strip():
            return []

        patterns: tuple[str, ...]
        if source == "huggingface":
            patterns = (
                r"load_dataset\(\s*['\"]([^'\"]+/[^'\"]+)['\"]",
                r"https?://huggingface\.co/datasets/([A-Za-z0-9][\w.-]*/[A-Za-z0-9][\w.-]+)",
                r"(?:loading|dataset)\s+['\"]?([A-Za-z0-9][\w.-]*/[A-Za-z0-9][\w.-]+)['\"]?",
                r"(?:try|use|load|dataset|huggingface|hugging face)[^'\n\r]{0,80}['\"]([A-Za-z0-9][\w.-]*/[A-Za-z0-9][\w.-]+)['\"]",
            )
        elif source == "openml":
            patterns = (
                r"data_id\s*=\s*(\d+)",
                r"https?://api\.openml\.org/d/(\d+)",
                r"openml[^0-9]{0,20}dataset[^0-9]{0,20}(\d+)",
            )
        elif source == "uci":
            patterns = (
                r"fetch_ucirepo\([^)]*id\s*=\s*(\d+)",
                r"https?://archive\.ics\.uci\.edu/dataset/(\d+)",
                r"uci[^0-9]{0,20}dataset[^0-9]{0,20}(\d+)",
            )
        else:
            return []

        matches: list[str] = []
        for pattern in patterns:
            for match in re.findall(pattern, text, flags=re.IGNORECASE):
                normalized = str(match or "").strip().lower()
                if not normalized:
                    continue
                matches.append(normalized)

        deduped: list[str] = []
        seen: set[str] = set()
        for match in matches:
            if match in seen:
                continue
            seen.add(match)
            deduped.append(match)
        return deduped

    @staticmethod
    def _describe_candidate_loader(candidate: dict[str, Any]) -> str:
        loader = candidate.get("loader", {}) if isinstance(candidate, dict) else {}
        if not isinstance(loader, dict) or not loader:
            return "unspecified_loader"

        library = str(loader.get("library", "") or "").strip()
        entrypoint = str(loader.get("entrypoint", "") or "").strip()
        kwargs = loader.get("kwargs", {})
        if not isinstance(kwargs, dict):
            kwargs = {}
        ordered_kwargs = ", ".join(
            f"{key}={json.dumps(value, ensure_ascii=True)}"
            for key, value in kwargs.items()
            if str(key).strip()
        )
        callable_name = ".".join(
            part for part in (library, entrypoint) if part
        ) or "loader"
        if ordered_kwargs:
            return f"{callable_name}({ordered_kwargs})"
        return f"{callable_name}()"

    @staticmethod
    def _write_json(path: str, payload: dict[str, Any]) -> None:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(payload, ensure_ascii=True, indent=2) + "\n",
            encoding="utf-8",
        )

    def _build_helper_command(
        self,
        *,
        preferred_source: str,
        stage_name: str,
    ) -> str:
        artifact_scope_id = str(self.artifact_scope_id or "").strip()
        artifact_scope_arg = (
            f"--artifact-scope-id {artifact_scope_id} "
            if artifact_scope_id
            else ""
        )
        return (
            f"python {STAGE2_HELPER_SANDBOX_PATH} "
            f"--domain protein_structure "
            f"--policy {AI4S_FIRST_DATASET_POLICY} "
            f"--preferred-source {preferred_source} "
            f"--stage {stage_name} "
            f"{artifact_scope_arg}"
            f"--output-json {build_stage2_plan_path(artifact_scope_id=artifact_scope_id)} "
            f"--manifest-output {build_stage2_manifest_path(artifact_scope_id=artifact_scope_id)} "
            f"--root-manifest-output {build_stage2_canonical_manifest_path(artifact_scope_id=artifact_scope_id)}"
        )


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Deterministically select a Stage 2 real dataset candidate."
    )
    parser.add_argument("--domain", default="protein_structure")
    parser.add_argument("--policy", default=AI4S_FIRST_DATASET_POLICY)
    parser.add_argument("--preferred-source", default=AI4S_DATASETS_SOURCE)
    parser.add_argument("--stage", default=DEFAULT_STAGE2_STAGE_NAME)
    parser.add_argument("--output-json", default="")
    parser.add_argument("--manifest-output", default="")
    parser.add_argument("--root-manifest-output", default="")
    parser.add_argument("--artifact-scope-id", default="")
    parser.add_argument(
        "--skip-probes",
        action="store_true",
        help="Skip source reachability probes and use fixed source order only.",
    )
    return parser


def main() -> int:
    parser = _build_arg_parser()
    args = parser.parse_args()

    selector = DatasetSelector(
        policy=args.policy,
        domain=args.domain,
        artifact_scope_id=args.artifact_scope_id,
    )
    plan = selector.build_stage2_selection_plan(
        preferred_source=args.preferred_source,
        probe_reachability=not bool(args.skip_probes),
        current_stage=args.stage,
    )
    selector.write_stage2_selection_artifacts(
        plan,
        output_json=args.output_json,
        manifest_output=args.manifest_output,
        root_manifest_output=args.root_manifest_output,
    )
    print(json.dumps(plan, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())






