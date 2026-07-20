from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from core.ai4s_dataset_registry import (
    build_ai4s_dataset_catalog_path,
    build_ai4s_dataset_readme_path,
    is_ai4s_dataset_entry_usable,
    load_ai4s_dataset_catalog_entries,
    resolve_ai4s_dataset_source_family,
)


STAGE1_DATASET_SLICE_PLAN_VERSION = "stage1_dataset_slice_plan_v1"
STAGE1_DATASET_ACCESS_POLICY_VERSION = "stage1_dataset_access_policy_v1"
STAGE1_ALLOWED_REMOTE_SOURCE_FAMILIES = ("huggingface", "openml", "uci")
STAGE1_PUBLIC_PRETRAINED_BACKBONE_CACHE_ROOT = (
    "/workspace/project/ai4s_datasets/pretrained_backbones"
)
STAGE1_PUBLIC_PRETRAINED_BACKBONE_PROVIDER_ROOTS = {
    "huggingface_model_hub": (
        f"{STAGE1_PUBLIC_PRETRAINED_BACKBONE_CACHE_ROOT}/huggingface"
    ),
}
STAGE1_ALLOWED_PUBLIC_PRETRAINED_BACKBONE_MODEL_IDS = (
    "facebook/esmfold_v1",
)
STAGE1_MAX_DOWNLOAD_BYTES = 150 * 1024 * 1024
STAGE1_MAX_TABULAR_RECORDS = 1024
STAGE1_MAX_FILE_COUNT = 8
STAGE1_TARGET_FILE_COUNT = 4
STAGE1_TARGET_TABULAR_RECORDS = 256
STAGE1_TARGET_SAMPLE_COUNT = 32
STAGE1_PROTEIN_STRUCTURE_FIXED_FILES = (
    "1AKE.pdb",
    "1ank.pdb",
    "2AK2.pdb",
    "4AKE.pdb",
)
STAGE1_EXECUTION_BUDGET = {
    "max_new_python_files": 1,
    "max_model_variants": 2,
    "allow_cross_validation": False,
    "allow_multi_model_ablation": False,
    "allow_large_training_sweeps": False,
    "max_training_epochs": 40,
    "max_validator_runs": 2,
    "must_finish_single_runnable_path_before_optional_polish": True,
}


def _normalize_text(value: Any) -> str:
    return str(value or "").strip()


def _normalize_text_list(value: Any, *, limit: int | None = None) -> list[str]:
    if not isinstance(value, list):
        return []
    normalized = [str(item).strip() for item in value if str(item).strip()]
    if limit is not None:
        return normalized[:limit]
    return normalized


def _domain_tokens(
    *,
    domain: Any,
    benchmark_evidence_bundle: dict[str, Any] | None = None,
) -> list[str]:
    tokens: list[str] = []
    raw_parts = re.split(r"[^A-Za-z0-9]+", _normalize_text(domain).lower())
    for part in raw_parts:
        if part and part not in tokens:
            tokens.append(part)
    benchmark_payload = (
        benchmark_evidence_bundle if isinstance(benchmark_evidence_bundle, dict) else {}
    )
    protocol = (
        benchmark_payload.get("protocol", {})
        if isinstance(benchmark_payload.get("protocol", {}), dict)
        else {}
    )
    for source in (
        protocol.get("domain", ""),
        protocol.get("task", ""),
        protocol.get("dataset_or_benchmark", ""),
    ):
        for part in re.split(r"[^A-Za-z0-9]+", _normalize_text(source).lower()):
            if part and part not in tokens:
                tokens.append(part)
    return tokens


def _entry_domain_tags(entry: dict[str, Any]) -> list[str]:
    return [
        token.lower()
        for token in _normalize_text_list(entry.get("domain_tags", []))
        if token
    ]


def _entry_size_text(entry: dict[str, Any]) -> str:
    return _normalize_text(entry.get("size", ""))


def _entry_resolved_paths(entry: dict[str, Any]) -> list[str]:
    return _normalize_text_list(entry.get("resolved_paths", []), limit=64)


def _entry_slice_strategy(entry: dict[str, Any]) -> str:
    resolved_paths = _entry_resolved_paths(entry)
    lower_paths = [path.lower() for path in resolved_paths]
    modality = _normalize_text(entry.get("modality", "")).lower()
    if any(
        path.endswith((".pdb", ".cif", ".sdf", ".mol2", ".xyz"))
        for path in lower_paths
    ) or any(
        marker in modality for marker in ("3d", "structure", "pdb", "ensemble")
    ):
        return "file_subset"
    if any(
        path.endswith((".csv", ".tsv", ".jsonl", ".parquet", ".mat"))
        for path in lower_paths
    ):
        return "record_subset"
    return "sample_subset"


def _build_exact_slice_selection(
    *,
    entry: dict[str, Any],
    selected_strategy: str,
    domain_tokens: list[str],
) -> dict[str, Any]:
    resolved_paths = _entry_resolved_paths(entry)
    if selected_strategy == "file_subset":
        entry_name = _normalize_text(entry.get("name", "")).lower()
        normalized_domain_tokens = {token.lower() for token in domain_tokens if token}
        if (
            entry_name == "protein_structures"
            and {"protein", "structure"}.issubset(normalized_domain_tokens)
        ):
            curated_paths: list[str] = []
            resolved_path_lookup = {
                str(path).strip().lower(): str(path).strip()
                for path in resolved_paths
                if str(path).strip()
            }
            for expected_path in STAGE1_PROTEIN_STRUCTURE_FIXED_FILES:
                resolved_match = resolved_path_lookup.get(expected_path.lower(), "")
                if resolved_match:
                    curated_paths.append(resolved_match)
            if len(curated_paths) == len(STAGE1_PROTEIN_STRUCTURE_FIXED_FILES):
                return {
                    "strategy": "fixed_file_list",
                    "selection_frozen": True,
                    "selection_source": "host_curated_domain_slice",
                    "selection_id": "protein_structure_stage1_fixed_four_file_panel",
                    "selected_paths": curated_paths,
                    "selected_path_count": len(curated_paths),
                    "selection_reason": (
                        "Host-frozen Stage 1 protein-structure panel for a minimal "
                        "real-data validation slice."
                    ),
                }
        selected_paths = resolved_paths[: min(STAGE1_TARGET_FILE_COUNT, len(resolved_paths))]
        return {
            "strategy": "fixed_file_list",
            "selection_frozen": True,
            "selection_source": "host_frozen_prefix_subset",
            "selected_paths": selected_paths,
            "selected_path_count": len(selected_paths),
        }
    if selected_strategy == "record_subset":
        return {
            "strategy": "head_records",
            "selection_frozen": True,
            "start_index": 0,
            "record_count": STAGE1_TARGET_TABULAR_RECORDS,
        }
    return {
        "strategy": "head_examples",
        "selection_frozen": True,
        "start_index": 0,
        "example_count": STAGE1_TARGET_SAMPLE_COUNT,
    }


def _score_local_entry(entry: dict[str, Any], *, domain_tokens: list[str]) -> tuple[int, int, int, str]:
    tags = _entry_domain_tags(entry)
    overlap = len(set(tags).intersection(set(domain_tokens)))
    small_bonus = 1 if "small_real_dataset" in tags else 0
    modality_bonus = 1 if any(tag in tags for tag in ("structure", "graph", "molecule", "protein", "materials", "physics", "chemistry")) else 0
    resolved_path_count = len(_entry_resolved_paths(entry))
    return (
        overlap,
        small_bonus,
        modality_bonus,
        f"{9999 - resolved_path_count:04d}",
    )


def build_stage1_dataset_access_policy(
    *,
    project_root: Any | None = None,
) -> dict[str, Any]:
    catalog_path = build_ai4s_dataset_catalog_path(project_root=project_root)
    readme_path = build_ai4s_dataset_readme_path(project_root=project_root)
    return {
        "schema_version": STAGE1_DATASET_ACCESS_POLICY_VERSION,
        "mode": "local_first_then_restricted_network",
        "general_external_retrieval_allowed": False,
        "restricted_dataset_network_allowed": True,
        "restricted_model_network_allowed": True,
        "allowed_remote_source_families": list(STAGE1_ALLOWED_REMOTE_SOURCE_FAMILIES),
        "allowed_model_source_families": ["huggingface_model_hub"],
        "public_pretrained_backbone_cache_root": (
            STAGE1_PUBLIC_PRETRAINED_BACKBONE_CACHE_ROOT
        ),
        "public_pretrained_backbone_provider_roots": dict(
            STAGE1_PUBLIC_PRETRAINED_BACKBONE_PROVIDER_ROOTS
        ),
        "allowed_public_pretrained_backbone_model_ids": list(
            STAGE1_ALLOWED_PUBLIC_PRETRAINED_BACKBONE_MODEL_IDS
        ),
        "priority_order": [
            "ai4s_datasets",
            *STAGE1_ALLOWED_REMOTE_SOURCE_FAMILIES,
        ],
        "max_download_bytes": STAGE1_MAX_DOWNLOAD_BYTES,
        "max_tabular_records": STAGE1_MAX_TABULAR_RECORDS,
        "max_file_count": STAGE1_MAX_FILE_COUNT,
        "must_prefer_local_model_cache": True,
        "download_root_dirs": {
            "huggingface": "/workspace/project/ai4s_datasets/huggingface",
            "openml": "/workspace/project/ai4s_datasets/openml",
            "uci": "/workspace/project/ai4s_datasets/uci",
        },
        "registry_catalog_path": str(catalog_path).replace("\\", "/"),
        "registry_readme_path": str(readme_path).replace("\\", "/"),
        "must_record_downloads_in_registry": True,
        "must_refresh_readme_after_registry_change": True,
        "forbidden_backbone_cache_payloads": [
            "run-scoped checkpoints",
            "fine-tuned experiment outputs",
            "stage-local generated artifacts",
        ],
        "forbidden_remote_patterns": [
            "general_web_search",
            "arbitrary_http_scraping",
            "kaggle",
            "dropbox",
            "google_drive",
            "manual pastebin mirrors",
        ],
        "notes": [
            "Use local `ai4s_datasets/` entries first.",
            "Remote access is allowed only for dataset acquisition from HuggingFace, OpenML, or UCI.",
            "If a hypothesis-faithful public pretrained backbone is missing locally, a one-time bootstrap download from the official HuggingFace model hub is allowed.",
            "Shared public pretrained backbones must live under the dedicated pretrained_backbones cache root, not beside stage-local experiment artifacts.",
            "Only the approved public backbone ids may be cached there during Stage 1 bootstrap; keep run-scoped checkpoints outside the shared cache.",
            "Do not stop at checkpoint-readiness probing alone when the approved backbone bootstrap path is the only blocker to a real Stage 1 scientific run.",
            "Keep Stage 1 datasets small enough for a minimal real-data validation slice.",
        ],
    }


def build_stage1_dataset_slice_plan(
    *,
    domain: Any,
    benchmark_evidence_bundle: dict[str, Any] | None = None,
    project_root: Any | None = None,
) -> dict[str, Any]:
    domain_text = _normalize_text(domain) or "unknown"
    domain_tokens = _domain_tokens(
        domain=domain_text,
        benchmark_evidence_bundle=benchmark_evidence_bundle,
    )
    access_policy = build_stage1_dataset_access_policy(project_root=project_root)
    catalog_entries = load_ai4s_dataset_catalog_entries(project_root=project_root)
    usable_entries = [
        dict(entry)
        for entry in catalog_entries
        if isinstance(entry, dict) and is_ai4s_dataset_entry_usable(entry)
    ]
    local_entries = [
        entry
        for entry in usable_entries
        if resolve_ai4s_dataset_source_family(
            entry.get("source_family", ""),
            source=entry.get("source", ""),
        )
        == "local"
    ]
    local_entries.sort(
        key=lambda entry: _score_local_entry(entry, domain_tokens=domain_tokens),
        reverse=True,
    )
    selected_local_entry = local_entries[0] if local_entries else {}
    selected_strategy = _entry_slice_strategy(selected_local_entry) if selected_local_entry else "sample_subset"
    exact_slice_selection = (
        _build_exact_slice_selection(
            entry=selected_local_entry,
            selected_strategy=selected_strategy,
            domain_tokens=domain_tokens,
        )
        if selected_local_entry
        else {}
    )
    if selected_strategy == "file_subset":
        exact_selected_paths = (
            _normalize_text_list(exact_slice_selection.get("selected_paths", []), limit=STAGE1_MAX_FILE_COUNT)
            if isinstance(exact_slice_selection, dict)
            else []
        )
        slice_budget = {
            "strategy": "file_subset",
            "max_file_count": STAGE1_MAX_FILE_COUNT,
            "target_file_count": len(exact_selected_paths)
            if exact_selected_paths
            else min(
                STAGE1_TARGET_FILE_COUNT,
                max(1, len(_entry_resolved_paths(selected_local_entry)))
                if selected_local_entry
                else STAGE1_TARGET_FILE_COUNT,
            ),
        }
    elif selected_strategy == "record_subset":
        slice_budget = {
            "strategy": "record_subset",
            "max_records": STAGE1_MAX_TABULAR_RECORDS,
            "target_records": min(
                STAGE1_TARGET_TABULAR_RECORDS,
                STAGE1_MAX_TABULAR_RECORDS,
            ),
        }
    else:
        slice_budget = {
            "strategy": "sample_subset",
            "max_examples": STAGE1_TARGET_SAMPLE_COUNT,
            "target_examples": STAGE1_TARGET_SAMPLE_COUNT,
        }
    compact_local_candidates = [
        {
            "name": _normalize_text(entry.get("name", "")),
            "dataset_id": _normalize_text(entry.get("dataset_id", "")),
            "source": _normalize_text(entry.get("source", "")),
            "source_family": resolve_ai4s_dataset_source_family(
                entry.get("source_family", ""),
                source=entry.get("source", ""),
            ),
            "modality": _normalize_text(entry.get("modality", "")),
            "domain_tags": _entry_domain_tags(entry),
            "size": _entry_size_text(entry),
            "resolved_paths": _entry_resolved_paths(entry)[:12],
            "selection_reason": _normalize_text(entry.get("description", "")),
            "slice_strategy": _entry_slice_strategy(entry),
        }
        for entry in local_entries[:3]
    ]
    selected_payload = (
        {
            "name": _normalize_text(selected_local_entry.get("name", "")),
            "dataset_id": _normalize_text(selected_local_entry.get("dataset_id", "")),
            "source": _normalize_text(selected_local_entry.get("source", "")),
            "source_family": "local",
            "size": _entry_size_text(selected_local_entry),
            "domain_tags": _entry_domain_tags(selected_local_entry),
            "modality": _normalize_text(selected_local_entry.get("modality", "")),
            "resolved_paths": _entry_resolved_paths(selected_local_entry)[:12],
            "slice_strategy": selected_strategy,
            "description": _normalize_text(selected_local_entry.get("description", "")),
        }
        if selected_local_entry
        else {}
    )
    return {
        "schema_version": STAGE1_DATASET_SLICE_PLAN_VERSION,
        "stage_name": "stage1_basic_validation",
        "domain": domain_text,
        "domain_tokens": domain_tokens,
        "real_data_required": True,
        "selection_mode": "local_first_then_restricted_network",
        "selection_frozen": True,
        "selected_local_entry": selected_payload,
        "exact_slice_selection": exact_slice_selection,
        "local_candidate_entries": compact_local_candidates,
        "slice_budget": slice_budget,
        "execution_budget": dict(STAGE1_EXECUTION_BUDGET),
        "remote_fallback_policy": access_policy,
        "notes": [
            "Prefer the selected local entry when available.",
            "Use the exact slice selection as binding Stage 1 data scope; do not resample a wider local subset.",
            "If no local entry is suitable, use restricted dataset networking under the remote fallback policy.",
            "Keep Stage 1 focused on the smallest credible real-data slice, not a production-scale benchmark.",
        ],
    }
