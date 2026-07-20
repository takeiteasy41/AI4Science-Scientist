from __future__ import annotations

from copy import deepcopy
import re
from typing import Any

from core.experiment_manifest_contracts import STAGE_VALIDATOR_REPORT_FILENAMES
from core.experiment_stage_contracts import (
    EXPERIMENT_STAGE_ORDER,
    resolve_stage_name,
)


ROOT_RESULTS_DIR = "/workspace/project/results"
LEGACY_RESULTS_DIR = "/workspace/results"
PROJECT_ROOT_DIR = "/workspace/project"
STAGE_GENERATED_DIRNAME = "generated"

EXPERIMENT_ARTIFACT_CONTRACT_VERSION = "experiment_artifact_contract_v2"

STAGE_ARTIFACT_DIR_MAP = {
    "stage1_basic_validation": "stage1",
    "stage2_real_dataset_validation": "stage2",
    "stage3_systematic_tuning": "stage3",
    "stage4_research_exploration": "stage4",
    "stage5_component_ablation": "stage5",
    "completed": "final",
}

CANONICAL_ARTIFACT_FILENAME_MAP = {
    "metrics_json": "metrics.json",
    "structured_metrics_json": "structured_metrics.json",
    "dataset_manifest_json": "dataset_manifest.json",
    "run_manifest_json": "run_manifest.json",
    "report_md": "report.md",
    "figure_png": "figure.png",
}


_ARTIFACT_SCOPE_SANITIZE_PATTERN = re.compile(r"[^A-Za-z0-9_.-]+")
_RESERVED_ARTIFACT_SCOPE_SEGMENTS = {
    *STAGE_ARTIFACT_DIR_MAP.values(),
    STAGE_GENERATED_DIRNAME,
    *CANONICAL_ARTIFACT_FILENAME_MAP.values(),
}


def normalize_artifact_scope_id(value: Any, fallback: str = "") -> str:
    normalized = _ARTIFACT_SCOPE_SANITIZE_PATTERN.sub("_", str(value or "").strip())
    normalized = normalized.strip("._-")
    if not normalized:
        normalized = _ARTIFACT_SCOPE_SANITIZE_PATTERN.sub(
            "_",
            str(fallback or "").strip(),
        ).strip("._-")
    if not normalized:
        return ""
    if normalized in _RESERVED_ARTIFACT_SCOPE_SEGMENTS:
        normalized = f"experiment_id__{normalized}"
    return normalized


def build_artifact_scope_id(
    experiment_id: Any,
    hypothesis_fingerprint: Any,
) -> str:
    normalized_experiment_id = normalize_artifact_scope_id(
        experiment_id,
        fallback="experiment",
    ) or "experiment"
    normalized_fingerprint = re.sub(
        r"[^A-Za-z0-9]+",
        "",
        str(hypothesis_fingerprint or ""),
    ).lower()[:12]
    if not normalized_fingerprint:
        normalized_fingerprint = "unknown000000"
    return f"{normalized_experiment_id}__{normalized_fingerprint[:12]}"


def try_extract_artifact_scope_id(path_text: Any) -> str:
    normalized = str(path_text or "").strip().replace("\\", "/")
    if not normalized:
        return ""
    root_prefix = f"{ROOT_RESULTS_DIR}/"
    if not normalized.startswith(root_prefix):
        return ""
    remainder = normalized[len(root_prefix):].strip("/")
    if not remainder:
        return ""
    first_segment = remainder.split("/", 1)[0].strip()
    if not first_segment or first_segment in _RESERVED_ARTIFACT_SCOPE_SEGMENTS:
        return ""
    return normalize_artifact_scope_id(first_segment)


def build_experiment_results_dir(*, artifact_scope_id: Any | None = None) -> str:
    normalized_scope = normalize_artifact_scope_id(artifact_scope_id)
    if normalized_scope:
        return f"{ROOT_RESULTS_DIR}/{normalized_scope}"
    return ROOT_RESULTS_DIR


def _legacy_root_candidates(filename: str) -> list[str]:
    return [
        f"{ROOT_RESULTS_DIR}/{filename}",
        f"{LEGACY_RESULTS_DIR}/{filename}",
        f"{PROJECT_ROOT_DIR}/{filename}",
    ]


def _legacy_stage_candidates(filename: str, stage_dir: str) -> list[str]:
    return [
        f"{ROOT_RESULTS_DIR}/{stage_dir}/{filename}",
        f"{LEGACY_RESULTS_DIR}/{stage_dir}/{filename}",
        f"{PROJECT_ROOT_DIR}/{stage_dir}/{filename}",
    ]


def _scoped_root_candidates(
    filename: str,
    *,
    artifact_scope_id: Any | None = None,
) -> list[str]:
    return [
        f"{build_experiment_results_dir(artifact_scope_id=artifact_scope_id)}/{filename}"
    ]


def _scoped_stage_candidates(
    filename: str,
    stage_dir: str,
    *,
    artifact_scope_id: Any | None = None,
) -> list[str]:
    return [
        f"{build_experiment_results_dir(artifact_scope_id=artifact_scope_id)}/{stage_dir}/{filename}"
    ]


EXPERIMENT_ARTIFACT_CONTRACT: dict[str, dict[str, Any]] = {
    "metrics_json": {
        "filename": "metrics.json",
        "required": True,
        "description": "Primary metrics in JSON form.",
        "sandbox_candidates": _legacy_root_candidates("metrics.json"),
    },
    "structured_metrics_json": {
        "filename": "structured_metrics.json",
        "required": False,
        "description": "Structured metrics artifact with machine-readable numeric fields.",
        "sandbox_candidates": _legacy_root_candidates("structured_metrics.json"),
    },
    "dataset_manifest_json": {
        "filename": "dataset_manifest.json",
        "required": True,
        "description": "Dataset provenance, real-vs-synthetic status, and sample information.",
        "sandbox_candidates": _legacy_root_candidates("dataset_manifest.json"),
    },
    "run_manifest_json": {
        "filename": "run_manifest.json",
        "required": True,
        "description": "What code ran, key package installs, and final run status.",
        "sandbox_candidates": _legacy_root_candidates("run_manifest.json"),
    },
    "report_md": {
        "filename": "report.md",
        "required": True,
        "description": "Concise scientific report with dataset choice, method summary, metrics, and conclusion.",
        "sandbox_candidates": _legacy_root_candidates("report.md"),
    },
    "figure_png": {
        "filename": "figure.png",
        "required": False,
        "description": "Optional figure when a plot materially helps explain the result.",
        "sandbox_candidates": _legacy_root_candidates("figure.png"),
    },
}

def build_artifact_contract() -> dict[str, dict[str, Any]]:
    return deepcopy(EXPERIMENT_ARTIFACT_CONTRACT)


def stage_artifact_dir_name(stage: Any) -> str:
    normalized = resolve_stage_name(stage, "stage1_basic_validation")
    return STAGE_ARTIFACT_DIR_MAP.get(normalized, "stage1")


def build_stage_artifact_dir(
    stage: Any,
    *,
    artifact_scope_id: Any | None = None,
) -> str:
    return (
        f"{build_experiment_results_dir(artifact_scope_id=artifact_scope_id)}"
        f"/{stage_artifact_dir_name(stage)}"
    )


def build_stage_generated_dir(
    stage: Any,
    *,
    artifact_scope_id: Any | None = None,
) -> str:
    return (
        f"{build_stage_artifact_dir(stage, artifact_scope_id=artifact_scope_id)}"
        f"/{STAGE_GENERATED_DIRNAME}"
    )


def build_stage_validator_script_path(
    stage: Any,
    *,
    artifact_scope_id: Any | None = None,
) -> str:
    stage_dir = stage_artifact_dir_name(stage)
    return (
        f"{build_stage_artifact_dir(stage, artifact_scope_id=artifact_scope_id)}"
        f"/validate_{stage_dir}_artifacts.py"
    )


def build_stage_validation_report_path(
    stage: Any,
    *,
    artifact_scope_id: Any | None = None,
) -> str:
    normalized_stage = resolve_stage_name(stage, "stage1_basic_validation")
    stage_dir = stage_artifact_dir_name(normalized_stage)
    filename = STAGE_VALIDATOR_REPORT_FILENAMES.get(
        normalized_stage,
        f"{stage_dir}_validation_report.json",
    )
    return (
        f"{build_stage_artifact_dir(normalized_stage, artifact_scope_id=artifact_scope_id)}"
        f"/{filename}"
    )


def build_stage_runtime_fingerprint_path(
    stage: Any,
    *,
    artifact_scope_id: Any | None = None,
) -> str:
    normalized_stage = resolve_stage_name(stage, "stage1_basic_validation")
    return (
        f"{build_stage_artifact_dir(normalized_stage, artifact_scope_id=artifact_scope_id)}"
        "/runtime_fingerprint.json"
    )


def build_stage_evidence_rows_path(
    stage: Any,
    *,
    artifact_scope_id: Any | None = None,
) -> str:
    normalized_stage = resolve_stage_name(stage, "stage1_basic_validation")
    return (
        f"{build_stage_artifact_dir(normalized_stage, artifact_scope_id=artifact_scope_id)}"
        "/evidence_rows.json"
    )


def list_expected_artifact_filenames(*, include_optional: bool = True) -> list[str]:
    filenames = []
    for spec in EXPERIMENT_ARTIFACT_CONTRACT.values():
        if not include_optional and not bool(spec.get("required", False)):
            continue
        filename = str(spec.get("filename", "") or "").strip()
        if filename:
            filenames.append(filename)
    return filenames


def build_canonical_artifact_paths(
    *,
    include_optional: bool = True,
    artifact_scope_id: Any | None = None,
) -> dict[str, str]:
    mapping: dict[str, str] = {}
    experiment_results_dir = build_experiment_results_dir(
        artifact_scope_id=artifact_scope_id
    )
    for key, filename in CANONICAL_ARTIFACT_FILENAME_MAP.items():
        spec = EXPERIMENT_ARTIFACT_CONTRACT.get(key, {})
        if not include_optional and not bool(spec.get("required", False)):
            continue
        mapping[key] = f"{experiment_results_dir}/{filename}"
    return mapping


def build_stage_local_artifact_paths(
    stage: Any,
    *,
    include_optional: bool = True,
    artifact_scope_id: Any | None = None,
) -> dict[str, str]:
    mapping: dict[str, str] = {}
    stage_artifact_dir = build_stage_artifact_dir(
        stage,
        artifact_scope_id=artifact_scope_id,
    )
    for key, filename in CANONICAL_ARTIFACT_FILENAME_MAP.items():
        spec = EXPERIMENT_ARTIFACT_CONTRACT.get(key, {})
        if not include_optional and not bool(spec.get("required", False)):
            continue
        mapping[key] = f"{stage_artifact_dir}/{filename}"
    return mapping


def get_required_artifact_keys() -> tuple[str, ...]:
    return tuple(
        key
        for key, spec in EXPERIMENT_ARTIFACT_CONTRACT.items()
        if bool(spec.get("required", False))
    )


def get_artifact_candidate_map(
    *,
    include_optional: bool = True,
    current_stage: Any | None = None,
    include_stage_dirs: bool = False,
    include_all_stage_dirs: bool = False,
    prefer_current_stage_first: bool = False,
    artifact_scope_id: Any | None = None,
    include_legacy_fallback: bool = True,
) -> dict[str, list[str]]:
    mapping: dict[str, list[str]] = {}
    stage_dirs: list[str] = []
    current_stage_dir = ""
    normalized_scope = normalize_artifact_scope_id(artifact_scope_id)
    normalized_current_stage = (
        resolve_stage_name(current_stage, "")
        if current_stage is not None
        else ""
    )
    if include_all_stage_dirs:
        stage_order = list(EXPERIMENT_STAGE_ORDER)
        if normalized_current_stage in stage_order:
            current_idx = stage_order.index(normalized_current_stage)
            visible_stages = stage_order[: current_idx + 1]
        else:
            visible_stages = stage_order
        stage_dirs = list(
            dict.fromkeys(stage_artifact_dir_name(stage) for stage in visible_stages)
        )
    elif include_stage_dirs and current_stage is not None:
        stage_dirs = [stage_artifact_dir_name(current_stage)]
    if current_stage is not None:
        current_stage_dir = stage_artifact_dir_name(current_stage)

    for key, spec in EXPERIMENT_ARTIFACT_CONTRACT.items():
        if not include_optional and not bool(spec.get("required", False)):
            continue
        filename = str(spec.get("filename", "") or "").strip()
        if normalized_scope:
            root_candidates = _scoped_root_candidates(
                filename,
                artifact_scope_id=normalized_scope,
            )
            legacy_root_candidates = (
                _legacy_root_candidates(filename)
                if include_legacy_fallback and filename
                else []
            )
        else:
            root_candidates = [
                str(item)
                for item in spec.get("sandbox_candidates", [])
                if str(item).strip()
            ]
            legacy_root_candidates = []
        prioritized_stage_candidates: list[str] = []
        trailing_stage_candidates: list[str] = []
        legacy_stage_candidates: list[str] = []
        if filename:
            for stage_dir in stage_dirs:
                scoped_candidates = (
                    _scoped_stage_candidates(
                        filename,
                        stage_dir,
                        artifact_scope_id=normalized_scope,
                    )
                    if normalized_scope
                    else _legacy_stage_candidates(filename, stage_dir)
                )
                target = (
                    prioritized_stage_candidates
                    if prefer_current_stage_first and stage_dir == current_stage_dir
                    else trailing_stage_candidates
                )
                target.extend(scoped_candidates)
                if normalized_scope and include_legacy_fallback:
                    legacy_stage_candidates.extend(
                        _legacy_stage_candidates(filename, stage_dir)
                    )
        combined = (
            prioritized_stage_candidates
            + root_candidates
            + trailing_stage_candidates
            + legacy_root_candidates
            + legacy_stage_candidates
            if prefer_current_stage_first
            else (
                root_candidates
                + trailing_stage_candidates
                + legacy_root_candidates
                + legacy_stage_candidates
            )
        )
        deduped = []
        seen = set()
        for item in combined:
            if item in seen:
                continue
            seen.add(item)
            deduped.append(item)
        mapping[key] = deduped
    return mapping


def build_artifact_contract_text(
    *,
    include_optional: bool = True,
    artifact_scope_id: Any | None = None,
) -> str:
    experiment_results_dir = build_experiment_results_dir(
        artifact_scope_id=artifact_scope_id
    )
    canonical_paths = build_canonical_artifact_paths(
        include_optional=False,
        artifact_scope_id=artifact_scope_id,
    )
    lines = []
    for key, spec in EXPERIMENT_ARTIFACT_CONTRACT.items():
        if not include_optional and not bool(spec.get("required", False)):
            continue
        filename = str(spec.get("filename", "") or "").strip()
        description = str(spec.get("description", "") or "").strip()
        required = "required" if bool(spec.get("required", False)) else "optional"
        line = f"- {key} -> {filename} ({required})"
        if description:
            line += f": {description}"
        lines.append(line)
    lines.append(
        "- canonical_artifact_paths must use exactly these keys, not legacy aliases: "
        + '{"metrics_json":"%s","dataset_manifest_json":"%s","run_manifest_json":"%s","report_md":"%s"}.'
        % (
            canonical_paths["metrics_json"],
            canonical_paths["dataset_manifest_json"],
            canonical_paths["run_manifest_json"],
            canonical_paths["report_md"],
        )
    )
    lines.append(
        "- Do not use legacy canonical_artifact_paths keys such as metrics, dataset_manifest, run_manifest, or report."
    )
    lines.append(
        "- Layout policy: keep the canonical artifact entrypoints under "
        f"{experiment_results_dir}/ and store stage-specific details under "
        f"{experiment_results_dir}/stage1 ... stage5 when relevant."
    )
    lines.append(
        "- Promotion policy: do not overwrite the experiment-scoped canonical files under "
        f"{experiment_results_dir}/ with a later stage's mirrored artifacts until the supervisor has actually "
        "transitioned into that later stage. While an earlier stage is still under review, artifact validation, "
        "or stage-transition checks, keep the experiment-scoped canonical files pinned to that earlier stage."
    )
    lines.append(
        "- Generated-code layout policy: keep stage-owned scripts, helper modules, notebooks, and scratch outputs under "
        f"{experiment_results_dir}/stage1/{STAGE_GENERATED_DIRNAME} ... "
        f"{experiment_results_dir}/stage5/{STAGE_GENERATED_DIRNAME}. "
        "Do not place validator scripts, thin wrappers, or generated execution files at /workspace/project."
    )
    lines.append(
        "- Stage-specific writer-facing field requirements are injected by the supervised runtime prompt from the canonical writer contract; do not maintain those field lists here."
    )
    return "\n".join(lines)


def build_stage_artifact_contract_text(
    stage: Any,
    *,
    include_optional: bool = True,
    artifact_scope_id: Any | None = None,
) -> str:
    normalized_stage = resolve_stage_name(stage, "stage1_basic_validation")
    stage_dir = build_stage_artifact_dir(
        normalized_stage,
        artifact_scope_id=artifact_scope_id,
    )
    canonical_paths = build_canonical_artifact_paths(
        include_optional=False,
        artifact_scope_id=artifact_scope_id,
    )
    experiment_results_dir = build_experiment_results_dir(
        artifact_scope_id=artifact_scope_id
    )

    lines = []
    for key, spec in EXPERIMENT_ARTIFACT_CONTRACT.items():
        if not include_optional and not bool(spec.get("required", False)):
            continue
        filename = str(spec.get("filename", "") or "").strip()
        description = str(spec.get("description", "") or "").strip()
        required = "required" if bool(spec.get("required", False)) else "optional"
        line = f"- {key} -> {filename} ({required})"
        if description:
            line += f": {description}"
        lines.append(line)

    lines.append(
        "- canonical_artifact_paths must use exactly these keys, not legacy aliases: "
        + '{"metrics_json":"%s","dataset_manifest_json":"%s","run_manifest_json":"%s","report_md":"%s"}.'
        % (
            canonical_paths["metrics_json"],
            canonical_paths["dataset_manifest_json"],
            canonical_paths["run_manifest_json"],
            canonical_paths["report_md"],
        )
    )
    lines.append(
        "- Do not use legacy canonical_artifact_paths keys such as metrics, dataset_manifest, run_manifest, or report."
    )
    lines.append(
        f"- Store detailed artifacts for this stage under {stage_dir}/ and mirror canonical entrypoints under {experiment_results_dir}/."
    )
    lines.append(
        "- Keep the experiment-scoped canonical metrics/report/manifests aligned to the active stage. "
        "When this stage owns the run, refresh the validator-facing root mirrors from the current stage outputs "
        "instead of leaving earlier-stage root files active."
    )
    lines.append(
        "- Keep stage-owned generated code for this stage under "
        f"{build_stage_generated_dir(normalized_stage, artifact_scope_id=artifact_scope_id)}/. "
        "Keep validator scripts and executable entrypoints inside the stage-owned results tree rather than at /workspace/project."
    )
    lines.append(
        "- Stage-specific writer-facing field requirements for this stage are injected by the supervised runtime prompt from the canonical writer contract; keep this builder layout-oriented."
    )
    return "\n".join(lines)


__all__ = [
    "CANONICAL_ARTIFACT_FILENAME_MAP",
    "EXPERIMENT_ARTIFACT_CONTRACT",
    "EXPERIMENT_ARTIFACT_CONTRACT_VERSION",
    "LEGACY_RESULTS_DIR",
    "PROJECT_ROOT_DIR",
    "ROOT_RESULTS_DIR",
    "STAGE_ARTIFACT_DIR_MAP",
    "STAGE_GENERATED_DIRNAME",
    "build_artifact_contract",
    "build_artifact_scope_id",
    "build_artifact_contract_text",
    "build_canonical_artifact_paths",
    "build_experiment_results_dir",
    "build_stage_artifact_contract_text",
    "build_stage_artifact_dir",
    "build_stage_generated_dir",
    "build_stage_evidence_rows_path",
    "build_stage_local_artifact_paths",
    "build_stage_validation_report_path",
    "build_stage_validator_script_path",
    "get_artifact_candidate_map",
    "get_required_artifact_keys",
    "list_expected_artifact_filenames",
    "normalize_artifact_scope_id",
    "stage_artifact_dir_name",
    "try_extract_artifact_scope_id",
]
