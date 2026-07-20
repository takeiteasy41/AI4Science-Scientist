from __future__ import annotations

import ast
import hashlib
import json
import re
import shlex
import shutil
from copy import deepcopy
from pathlib import Path
from typing import Any

from .contracts import (
    PAPER_PACKAGE_CLAIM_GRAPH_SCHEMA_VERSION,
    PAPER_PACKAGE_MANIFEST_SCHEMA_VERSION,
    PAPER_PACKAGE_REGISTRY_SCHEMA_VERSION,
    PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION,
    PAPER_STAGE_V2_IMPL,
    PAPER_STAGE_V2_IMPLEMENTATION_FORMULA_INVENTORY_SCHEMA_VERSION,
    PAPER_STAGE_V2_PAPER_STAGE_POLICY_SCHEMA_VERSION,
    PAPER_STAGE_V2_REFERENCE_EXEMPLAR_PROFILE_SCHEMA_VERSION,
    PAPER_STAGE_V2_SUBMISSION_READINESS_CONTRACT_SCHEMA_VERSION,
    PAPER_STAGE_V2_VENUE_PROFILE_SCHEMA_VERSION,
)
from .governance import validate_governance_freeze_payloads
from .governance import (
    build_governance_summary_payload,
    governance_input_paths,
    load_and_validate_governance_bundle,
)
from .paths import safe_stage_name
from .status import utc_now_iso


VALID_FINAL_CLOSURE_SCHEMA_VERSION = "paper_ready_final_closure_v1"
VALID_MATERIALS_HANDOFF_SCHEMA_VERSION = "experiment_materials_handoff_v1"
COPYABLE_TEXT_SUFFIXES = {
    ".json",
    ".md",
    ".txt",
    ".yaml",
    ".yml",
    ".csv",
    ".tsv",
    ".py",
}
MAX_COPY_BYTES = 2 * 1024 * 1024
_STAGE_MATERIALS_REQUIRED_ARTIFACT_KEYS = {
    "metrics_json",
    "dataset_manifest_json",
    "run_manifest_json",
    "report_md",
}
_CITATION_CANDIDATE_SOURCE_FIELDS = (
    "citation_candidates",
    "related_work_candidates",
    "reference_candidates",
)
_LITERATURE_EXTRACTION_DEFAULT_ELIGIBLE_SECTION_IDS = (
    "introduction",
    "related_work",
    "methodology",
    "experiments",
    "conclusion",
)
RESOLVABLE_METADATA_FIELDS = (
    "doi",
    "arxiv_id",
    "pmid",
    "openalex_id",
    "semantic_scholar_id",
    "corpus_id",
    "url",
)
_EVIDENCE_PACKAGING_OUTPUT_SPECS = (
    ("paper_package_manifest_json", "paper_package_manifest_path"),
    ("paper_package_registry_json", "paper_package_registry_path"),
    ("paper_package_claim_graph_json", "paper_package_claim_graph_path"),
    ("claim_graph_json", "claim_graph_path"),
    ("implementation_formula_inventory_json", "implementation_formula_inventory_path"),
)
_EVIDENCE_PACKAGING_EXPECTED_OUTPUTS = (
    "paper_package_manifest.json",
    "paper_package_registry.json",
    "paper_package_claim_graph.json",
    "claim_graph.json",
    "paper_stage_v2/implementation_formula_inventory.json",
)
_FORMULA_INVENTORY_ALLOWED_COMPLETED_STATUSES = {
    "completed",
    "completed_absent",
}
_FORMULA_INVENTORY_FAILED_STATUSES = {
    "source_resolution_failed",
    "extraction_failed",
}
_FORMULA_INVENTORY_SECTION_TARGETS = {
    "methodology",
    "experiments",
    "appendix",
}
_FORMULA_INVENTORY_UNSAFE_LATEX_TOKENS = (
    "\\write18",
    "\\input",
    "\\include",
    "\\openout",
    "\\read",
    "\\catcode",
    "\\usepackage",
    "\\documentclass",
)
_FORMULA_INVENTORY_DOMAIN_TERMS = (
    "CASP",
    "ESMFold",
    "RMSD",
    "TM-score",
    "Angstrom",
)
_FORMULA_INVENTORY_AUTO_MAX_CANDIDATES = 4
_FORMULA_INVENTORY_AUTO_MAX_PER_SECTION = 2
_FORMULA_INVENTORY_AUTO_MATH_CALLS = {
    "abs",
    "clip",
    "count_nonzero",
    "exp",
    "len",
    "log",
    "max",
    "maximum",
    "mean",
    "median",
    "min",
    "minimum",
    "nanmean",
    "nanstd",
    "norm",
    "sqrt",
    "std",
    "sum",
}
_FORMULA_INVENTORY_AUTO_EXPERIMENT_HINTS = (
    "accuracy",
    "auc",
    "baseline",
    "correlation",
    "delta",
    "distance",
    "error",
    "f1",
    "gain",
    "improvement",
    "loss",
    "mae",
    "mean",
    "median",
    "metric",
    "mse",
    "precision",
    "ratio",
    "recall",
    "rmse",
    "score",
    "std",
    "variance",
)
_FORMULA_INVENTORY_AUTO_METHOD_HINTS = (
    "aggregate",
    "attention",
    "bias",
    "coverage",
    "distance",
    "embedding",
    "gate",
    "logit",
    "norm",
    "prob",
    "query",
    "rate",
    "similarity",
    "temperature",
    "weight",
)
_FORMULA_INVENTORY_AUTO_NON_FORMULA_HINTS = (
    "artifact",
    "bundle",
    "column",
    "config",
    "csv",
    "dir",
    "file",
    "handle",
    "id",
    "index",
    "json",
    "key",
    "label",
    "logger",
    "manifest",
    "message",
    "metadata",
    "path",
    "payload",
    "png",
    "record",
    "report",
    "schema",
    "status",
    "text",
    "title",
    "version",
)
_FORMULA_INVENTORY_AUTO_VARIABLE_EXCLUDE = {
    "float",
    "int",
    "len",
    "list",
    "math",
    "max",
    "min",
    "np",
    "sum",
    "torch",
}
_FORMULA_INVENTORY_IDENTIFIER_BASE_SYMBOLS = {
    "accuracy": "a",
    "aligned": "a",
    "attention": "A",
    "bias": "b",
    "coverage": "c",
    "delta": r"\Delta",
    "diff": r"\Delta",
    "distance": "d",
    "distances": "d",
    "embedding": "e",
    "error": "e",
    "gate": "g",
    "gain": "g",
    "key": "k",
    "loss": "L",
    "mean": r"\mu",
    "metric": "m",
    "norm": "n",
    "prob": "p",
    "probability": "p",
    "query": "q",
    "rate": "r",
    "ratio": "r",
    "score": "s",
    "scores": "s",
    "similarity": "s",
    "std": r"\sigma",
    "temperature": r"\tau",
    "truth": "t",
    "value": "v",
    "values": "v",
    "variance": r"\sigma^2",
    "weight": "w",
    "weights": "w",
}
_FORMULA_INVENTORY_IDENTIFIER_GENERIC_TOKENS = {
    "array",
    "computed",
    "data",
    "final",
    "input",
    "output",
    "return",
    "result",
    "results",
    "tensor",
    "value",
    "values",
    "variable",
}


def _as_dict(value: Any) -> dict[str, Any]:
    return deepcopy(value) if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return deepcopy(value) if isinstance(value, list) else []


def _as_text(value: Any, default: str = "") -> str:
    text = str(value or default).strip()
    return text or default


def _candidate_rows_from_source(
    payload: dict[str, Any],
    *,
    source_label: str,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for field_name in _CITATION_CANDIDATE_SOURCE_FIELDS:
        for index, item in enumerate(_as_list(payload.get(field_name, []))):
            if not isinstance(item, dict):
                continue
            row = deepcopy(item)
            row.setdefault("source_pointer", f"{source_label}.{field_name}[{index}]")
            row.setdefault("source_priority", source_label)
            rows.append(row)
    return rows


def _candidate_rows_from_literature_stage(
    experiment_results: dict[str, Any],
    *,
    source_label: str,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    literature_stage = _as_dict(_as_dict(experiment_results.get("stages", {})).get("literature", {}))
    extraction_db = _as_dict(literature_stage.get("extraction_db", {}))
    for field_name in ("detailed_extractions", "foundational_works"):
        for index, item in enumerate(_as_list(extraction_db.get(field_name, []))):
            if not isinstance(item, dict):
                continue
            row = deepcopy(item)
            row.setdefault(
                "source_pointer",
                (
                    f"{source_label}.stages.literature.extraction_db."
                    f"{field_name}[{index}]"
                ),
            )
            row.setdefault(
                "source_priority",
                f"{source_label}.literature_extraction_db",
            )
            if not _as_list(row.get("eligible_section_ids", [])):
                row["eligible_section_ids"] = list(
                    _LITERATURE_EXTRACTION_DEFAULT_ELIGIBLE_SECTION_IDS
                )
            if not _as_text(row.get("grounding_rationale", "")):
                rationale = (
                    _as_text(row.get("relevance_reason", ""))
                    or _as_text(row.get("research_gap", ""))
                    or _as_text(row.get("related_work", ""))
                    or _as_text(row.get("core_problem", ""))
                )
                row["grounding_rationale"] = (
                    rationale
                    or "Grounded from frozen literature-stage extraction metadata."
                )
            rows.append(row)
    return rows


def _collect_citation_candidate_metadata_pool(
    *,
    request_payload: dict[str, Any],
    experiment_results: dict[str, Any],
    final_closure: dict[str, Any],
    materials_handoff: dict[str, Any],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for source_label, payload in (
        ("stage_request", request_payload),
        ("experiment_results", experiment_results),
        ("final_closure", final_closure),
        ("experiment_materials_handoff", materials_handoff),
    ):
        for row in _candidate_rows_from_source(payload, source_label=source_label):
            identity = _citation_candidate_identity(row)
            if identity in seen:
                continue
            seen.add(identity)
            rows.append(row)
    for row in _candidate_rows_from_literature_stage(
        experiment_results,
        source_label="experiment_results",
    ):
        identity = _citation_candidate_identity(row)
        if identity in seen:
            continue
        seen.add(identity)
        rows.append(row)
    return rows


def _citation_candidate_identity(row: dict[str, Any]) -> str:
    for field_name in ("candidate_id", "citation_id", "paper_id"):
        text = _as_text(row.get(field_name, ""))
        if text:
            return f"{field_name}:{text.lower()}"
    for field_name in RESOLVABLE_METADATA_FIELDS:
        text = _as_text(row.get(field_name, ""))
        if text:
            return f"{field_name}:{text.lower()}"
    title = _as_text(row.get("title", "")) or _as_text(row.get("paper_title", ""))
    year = _as_text(row.get("year", "")) or _as_text(row.get("publication_year", ""))
    venue = (
        _as_text(row.get("venue", ""))
        or _as_text(row.get("journal", ""))
        or _as_text(row.get("booktitle", ""))
        or _as_text(row.get("publication_venue", ""))
    )
    if title:
        return "title_year_venue:" + json.dumps(
            {
                "title": title.lower(),
                "year": year,
                "venue": venue.lower(),
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    return "row_hash:" + hashlib.sha256(
        json.dumps(row, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


def _normalize_slashes(path_text: str) -> str:
    return str(path_text or "").replace("\\", "/")


def _relative_to(base: Path, target: Path) -> str:
    return _normalize_slashes(target.resolve().relative_to(base.resolve()).as_posix())


def _portable_path_reference(
    path: Path | None,
    *,
    repo_root: Path,
    fallback_text: str = "",
) -> str:
    if path is None:
        return _normalize_slashes(fallback_text)
    resolved_path = path.resolve()
    try:
        return _normalize_slashes(resolved_path.relative_to(repo_root.resolve()).as_posix())
    except Exception:
        external_root = safe_stage_name(resolved_path.parent.name, fallback="external")
        return _normalize_slashes(Path("external") / external_root / resolved_path.name)


def _reference_style_hints(repo_root: Path) -> dict[str, Any]:
    references_dir = repo_root / "references"
    if not references_dir.exists() or not references_dir.is_dir():
        return {
            "reference_dir_present": False,
            "reference_files": [],
        }
    reference_files = sorted(
        path.name
        for path in references_dir.iterdir()
        if path.is_file() and path.suffix.lower() in {".pdf", ".png", ".jpg", ".jpeg"}
    )
    return {
        "reference_dir_present": True,
        "reference_files": reference_files[:12],
    }


def _load_frozen_governance_payloads(paths: dict[str, Path]) -> dict[str, Any]:
    submission_readiness_contract = _read_json_payload(
        Path(paths["submission_readiness_contract_path"])
    )
    reference_exemplar_profile = _read_json_payload(
        Path(paths["reference_exemplar_profile_path"])
    )
    paper_stage_policy = _read_json_payload(Path(paths["paper_stage_policy_path"]))
    venue_profile = _read_json_payload(Path(paths["venue_profile_path"]))

    governance_status = {
        "submission_readiness_contract": _schema_status(
            submission_readiness_contract,
            PAPER_STAGE_V2_SUBMISSION_READINESS_CONTRACT_SCHEMA_VERSION,
        ),
        "reference_exemplar_profile": _schema_status(
            reference_exemplar_profile,
            PAPER_STAGE_V2_REFERENCE_EXEMPLAR_PROFILE_SCHEMA_VERSION,
        ),
        "paper_stage_policy": _schema_status(
            paper_stage_policy,
            PAPER_STAGE_V2_PAPER_STAGE_POLICY_SCHEMA_VERSION,
        ),
        "venue_profile": _schema_status(
            venue_profile,
            PAPER_STAGE_V2_VENUE_PROFILE_SCHEMA_VERSION,
        ),
    }
    if not all(status["schema_valid"] for status in governance_status.values()):
        invalid_keys = [
            key for key, status in governance_status.items() if not status["schema_valid"]
        ]
        raise RuntimeError(
            "evidence_packaging_missing_or_invalid_governance_inputs: "
            + ", ".join(invalid_keys)
        )

    validate_governance_freeze_payloads(
        {
            "submission_readiness_contract": submission_readiness_contract,
            "reference_exemplar_profile": reference_exemplar_profile,
            "paper_stage_policy": paper_stage_policy,
            "venue_profile": venue_profile,
        }
    )

    return {
        "submission_readiness_contract": submission_readiness_contract,
        "reference_exemplar_profile": reference_exemplar_profile,
        "paper_stage_policy": paper_stage_policy,
        "venue_profile": venue_profile,
        "status": governance_status,
        "governance_input_paths": governance_input_paths(path_refs=paths),
        "governance_summary": build_governance_summary_payload(
            submission_readiness_contract=submission_readiness_contract,
            reference_exemplar_profile=reference_exemplar_profile,
            paper_stage_policy=paper_stage_policy,
            venue_profile=venue_profile,
        ),
    }


def load_and_validate_evidence_packaging_bundle(
    *,
    paths: dict[str, Path],
    bundle_path: Path,
    missing_error_prefix: str,
    invalid_error_prefix: str,
) -> dict[str, Any]:
    payload = _read_json_payload(bundle_path)
    if not payload:
        raise RuntimeError(f"{missing_error_prefix}:evidence_packaging_bundle_json")
    if _as_text(payload.get("schema_version", "")) != PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION:
        raise RuntimeError(f"{invalid_error_prefix}:schema_version")
    if _as_text(payload.get("subflow_id", "")) != "evidence_packaging":
        raise RuntimeError(f"{invalid_error_prefix}:subflow_id")
    if _as_list(payload.get("expected_outputs", [])) != (
        _evidence_packaging_expected_outputs()
    ):
        raise RuntimeError(f"{invalid_error_prefix}:expected_outputs")
    expected_outputs = _evidence_packaging_materialized_outputs(paths)
    actual_outputs = _as_dict(payload.get("materialized_outputs", {}))
    if actual_outputs != expected_outputs:
        raise RuntimeError(f"{invalid_error_prefix}:materialized_outputs")
    inventory_path = Path(paths["implementation_formula_inventory_path"])
    inventory_payload = _read_json_payload(inventory_path)
    if not inventory_payload:
        raise RuntimeError(
            f"{invalid_error_prefix}:implementation_formula_inventory_json"
        )
    inventory_failures = _validate_formula_inventory_payload(
        inventory_payload,
        paths=paths,
        completed_bundle=True,
    )
    if inventory_failures:
        raise RuntimeError(
            f"{invalid_error_prefix}:implementation_formula_inventory:"
            + ",".join(inventory_failures[:8])
        )
    expected_sha256 = _evidence_packaging_output_sha256(paths)
    actual_sha256 = _as_dict(payload.get("frozen_output_sha256", {}))
    for bundle_key, expected_sha in expected_sha256.items():
        if _as_text(actual_sha256.get(bundle_key, "")) != expected_sha:
            raise RuntimeError(f"{invalid_error_prefix}_output_sha_mismatch:{bundle_key}")
    governance_bundle_payload = load_and_validate_governance_bundle(
        paths=paths,
        bundle_path=Path(paths["governance_bundle_path"]),
        missing_error_prefix="evidence_packaging_bundle_missing_or_invalid_input",
        invalid_error_prefix="evidence_packaging_bundle_governance_bundle_invalid",
    )
    if _as_text(payload.get("governance_bundle_json", "")) != str(
        Path(paths["governance_bundle_path"])
    ):
        raise RuntimeError(f"{invalid_error_prefix}:governance_bundle_json")
    if _as_dict(payload.get("governance_frozen_output_sha256", {})) != _as_dict(
        governance_bundle_payload.get("frozen_output_sha256", {})
    ):
        raise RuntimeError(f"{invalid_error_prefix}:governance_frozen_output_sha256")
    if _as_dict(payload.get("governance_input_paths", {})) != governance_input_paths(
        path_refs=paths
    ):
        raise RuntimeError(f"{invalid_error_prefix}:governance_input_paths")
    expected_governance_summary = build_governance_summary_payload(
        submission_readiness_contract=_read_json_payload(
            Path(paths["submission_readiness_contract_path"])
        ),
        reference_exemplar_profile=_read_json_payload(
            Path(paths["reference_exemplar_profile_path"])
        ),
        paper_stage_policy=_read_json_payload(Path(paths["paper_stage_policy_path"])),
        venue_profile=_read_json_payload(Path(paths["venue_profile_path"])),
    )
    if _as_dict(payload.get("governance_summary", {})) != expected_governance_summary:
        raise RuntimeError(f"{invalid_error_prefix}:governance_summary")
    if not bool(payload.get("copy_contract_satisfied", False)):
        raise RuntimeError(f"{invalid_error_prefix}:copy_contract_satisfied")
    if _as_list(payload.get("copy_contract_failures", [])):
        raise RuntimeError(f"{invalid_error_prefix}:copy_contract_failures")
    return payload


def _resolve_local_path(path_text: Any, *, repo_root: Path) -> Path | None:
    raw_path = _as_text(path_text)
    if not raw_path:
        return None
    resolved_repo_root = repo_root.resolve()
    normalized = raw_path.replace("\\", "/")
    for prefix in (
        "/workspace/project/",
        "workspace/project/",
    ):
        if normalized.startswith(prefix):
            relative = normalized[len(prefix) :].strip("/")
            if not relative:
                return resolved_repo_root
            return (resolved_repo_root / Path(relative)).resolve()
    if normalized in {"/workspace/project", "workspace/project"}:
        return resolved_repo_root
    candidate = Path(raw_path)
    if candidate.is_absolute():
        resolved_candidate = candidate.resolve()
        if resolved_candidate.exists():
            return resolved_candidate
        relocated = _relocate_stale_repo_absolute_path(
            normalized,
            repo_root=resolved_repo_root,
        )
        return relocated or resolved_candidate
    return (resolved_repo_root / candidate).resolve()


def _relocate_stale_repo_absolute_path(
    normalized_path_text: str,
    *,
    repo_root: Path,
) -> Path | None:
    for marker in (
        "experiment_results/",
        "results/",
    ):
        marker_index = normalized_path_text.find(marker)
        if marker_index < 0 or (
            marker_index > 0 and normalized_path_text[marker_index - 1] != "/"
        ):
            continue
        relative = normalized_path_text[marker_index:].strip("/")
        if not relative:
            continue
        relocated = (repo_root / Path(relative)).resolve()
        try:
            relocated.relative_to(repo_root)
        except ValueError:
            continue
        return relocated
    return None


def _read_json_payload(path: Path | None) -> dict[str, Any]:
    if path is None or not path.exists() or not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _sha256_payload(payload: Any) -> str:
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


def _schema_status(payload: dict[str, Any], expected_schema_version: str) -> dict[str, Any]:
    schema_version = _as_text(payload.get("schema_version", ""))
    return {
        "available": bool(payload),
        "schema_version": schema_version,
        "schema_valid": schema_version == expected_schema_version,
        "expected_schema_version": expected_schema_version,
    }


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _evidence_packaging_expected_outputs() -> list[str]:
    return list(_EVIDENCE_PACKAGING_EXPECTED_OUTPUTS)


def _evidence_packaging_materialized_outputs(paths: dict[str, Path]) -> dict[str, str]:
    return {
        bundle_key: str(paths[path_key])
        for bundle_key, path_key in _EVIDENCE_PACKAGING_OUTPUT_SPECS
    }


def _evidence_packaging_output_sha256(paths: dict[str, Path]) -> dict[str, str]:
    return {
        bundle_key: _sha256_payload(_read_json_payload(Path(paths[path_key])))
        for bundle_key, path_key in _EVIDENCE_PACKAGING_OUTPUT_SPECS
    }


def _path_text_is_python(value: Any) -> bool:
    return _as_text(value).replace("\\", "/").lower().endswith(".py")


def _portable_source_hint(path_text: Any, *, repo_root: Path) -> str:
    raw_path = _as_text(path_text)
    if not raw_path:
        return ""
    normalized = raw_path.replace("\\", "/")
    for prefix in ("/workspace/project/", "workspace/project/"):
        if normalized.startswith(prefix):
            return normalized[len(prefix) :].strip("/")
    if normalized in {"/workspace/project", "workspace/project"}:
        return ""
    candidate = Path(raw_path)
    if candidate.is_absolute():
        try:
            return _normalize_slashes(candidate.resolve().relative_to(repo_root.resolve()).as_posix())
        except Exception:
            external_root = safe_stage_name(candidate.parent.name, fallback="external")
            return _normalize_slashes(Path("external") / external_root / candidate.name)
    return _normalize_slashes(normalized)


def _candidate_python_paths_from_command(command_text: Any) -> list[str]:
    command = _as_text(command_text)
    if not command:
        return []
    try:
        tokens = shlex.split(command, posix=False)
    except ValueError:
        tokens = command.split()
    candidates: list[str] = []
    for token in tokens:
        cleaned = token.strip().strip("\"'").rstrip(",;")
        if _path_text_is_python(cleaned):
            candidates.append(cleaned)
    return candidates


def _resolve_candidate_source_path(
    path_text: Any,
    *,
    repo_root: Path,
    run_manifest_path: Path | None,
) -> Path | None:
    raw_path = _as_text(path_text)
    if not raw_path or not _path_text_is_python(raw_path):
        return None
    normalized = raw_path.replace("\\", "/")
    if normalized.startswith(("/workspace/project/", "workspace/project/")):
        candidate = _resolve_local_path(raw_path, repo_root=repo_root)
        return candidate if candidate and candidate.exists() and candidate.is_file() else None
    raw_candidate = Path(raw_path)
    candidates: list[Path] = []
    if raw_candidate.is_absolute():
        resolved = _resolve_local_path(raw_path, repo_root=repo_root)
        if resolved is not None:
            candidates.append(resolved)
    else:
        if run_manifest_path is not None:
            candidates.append((run_manifest_path.parent / raw_candidate).resolve())
        candidates.append((repo_root / raw_candidate).resolve())
    for candidate in candidates:
        if not candidate.exists() or not candidate.is_file():
            continue
        if candidate.suffix.lower() != ".py":
            continue
        try:
            candidate.relative_to(repo_root.resolve())
        except ValueError:
            continue
        return candidate
    return None


def _source_entry_for_path(
    *,
    source_path: Path,
    source_ref: str,
    role: str,
    repo_root: Path,
) -> dict[str, Any]:
    try:
        text = source_path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        text = source_path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    portable_path = _portable_path_reference(source_path, repo_root=repo_root)
    return {
        "path": source_path,
        "text": text,
        "lines": lines,
        "record": {
            "source_ref": source_ref,
            "project_relative_path": portable_path,
            "portable_path": portable_path,
            "sha256": _sha256_file(source_path),
            "role": role,
            "line_count": len(lines),
        },
    }


def _resolve_implementation_source_candidates(
    *,
    paths: dict[str, Path],
    final_closure: dict[str, Any],
    materials_handoff: dict[str, Any],
    execution_artifacts: dict[str, Any],
    run_manifest_payload: dict[str, Any],
    stage_summary_rows: list[dict[str, Any]],
    stage_materials_summary: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    repo_root = Path(paths["repo_root"]).resolve()
    run_manifest_path = _resolve_local_path(
        execution_artifacts.get("run_manifest_json", ""),
        repo_root=repo_root,
    )
    if run_manifest_path is not None and not run_manifest_path.exists():
        run_manifest_path = None

    raw_candidates: list[tuple[str, str]] = []
    for key in ("entrypoint", "script", "program", "python_file", "source_path"):
        value = run_manifest_payload.get(key, "")
        if _path_text_is_python(value):
            raw_candidates.append((key, _as_text(value)))
    for command_key in ("command", "argv"):
        command_value = run_manifest_payload.get(command_key, "")
        if isinstance(command_value, list):
            command_value = " ".join(_as_text(item) for item in command_value)
        for candidate in _candidate_python_paths_from_command(command_value):
            raw_candidates.append((command_key, candidate))
    for artifact_key, artifact_value in execution_artifacts.items():
        if _path_text_is_python(artifact_value):
            raw_candidates.append((f"execution_artifacts.{artifact_key}", _as_text(artifact_value)))
    for payload_name, payload in (
        ("final_closure", final_closure),
        ("experiment_materials_handoff", materials_handoff),
    ):
        for index_key in ("executable_sources", "executable_source_index"):
            source_index = _as_dict(_as_dict(payload).get(index_key, {}))
            bundle_dir = _as_text(source_index.get("bundle_dir", ""))
            for entry_index, raw_entry in enumerate(_as_list(source_index.get("entries", []))):
                entry = _as_dict(raw_entry)
                has_direct_source_path = False
                for path_key in (
                    "original_path",
                    "source_path",
                    "path",
                    "local_path",
                    "resolved_path",
                ):
                    source_value = entry.get(path_key, "")
                    if _path_text_is_python(source_value):
                        has_direct_source_path = True
                        raw_candidates.append(
                            (
                                f"{payload_name}.{index_key}.entries[{entry_index}].{path_key}",
                                _as_text(source_value),
                            )
                        )
                relative_path = _as_text(entry.get("relative_path", ""))
                if (
                    not has_direct_source_path
                    and relative_path
                    and _path_text_is_python(relative_path)
                ):
                    raw_candidates.append(
                        (
                            f"{payload_name}.{index_key}.entries[{entry_index}].relative_path",
                            relative_path,
                        )
                    )
                    if bundle_dir:
                        bundle_path = Path(bundle_dir)
                        raw_candidates.append(
                            (
                                f"{payload_name}.{index_key}.entries[{entry_index}].bundle_relative_path",
                                str((bundle_path / relative_path)),
                            )
                        )
                        raw_candidates.append(
                            (
                                f"{payload_name}.{index_key}.entries[{entry_index}].bundle_parent_relative_path",
                                str((bundle_path.parent / relative_path)),
                            )
                        )
    for row_index, row in enumerate(stage_summary_rows, start=1):
        artifact_paths = _as_dict(row.get("artifact_paths", {}))
        for artifact_key, artifact_value in artifact_paths.items():
            if _path_text_is_python(artifact_value):
                raw_candidates.append(
                    (
                        f"stage_summary_rows[{row_index - 1}].artifact_paths.{artifact_key}",
                        _as_text(artifact_value),
                    )
                )
    for stage_name, payload in stage_materials_summary.items():
        canonical_paths = _as_dict(_as_dict(payload).get("canonical_artifact_paths", {}))
        for artifact_key, artifact_value in canonical_paths.items():
            if _path_text_is_python(artifact_value):
                raw_candidates.append(
                    (
                        f"stage_materials_summary.{stage_name}.canonical_artifact_paths.{artifact_key}",
                        _as_text(artifact_value),
                    )
                )

    entries: list[dict[str, Any]] = []
    unresolved: list[dict[str, str]] = []
    seen_paths: set[Path] = set()
    seen_hints: set[str] = set()
    for role, raw_path in raw_candidates:
        source_path = _resolve_candidate_source_path(
            raw_path,
            repo_root=repo_root,
            run_manifest_path=run_manifest_path,
        )
        if source_path is None:
            source_hint = _portable_source_hint(raw_path, repo_root=repo_root)
            unresolved_key = f"{role}:{source_hint}"
            if source_hint and unresolved_key not in seen_hints:
                seen_hints.add(unresolved_key)
                unresolved.append(
                    {
                        "source_hint": source_hint,
                        "role": role,
                        "reason": "source_file_not_resolved",
                    }
                )
            continue
        if source_path in seen_paths:
            continue
        seen_paths.add(source_path)
        entries.append(
            _source_entry_for_path(
                source_path=source_path,
                source_ref=f"source_{len(entries) + 1:03d}",
                role=role,
                repo_root=repo_root,
            )
        )
    return entries, unresolved


def _formula_hint_present(text: str, hints: tuple[str, ...]) -> bool:
    lowered = text.lower()
    return any(hint in lowered for hint in hints)


def _formula_ast_function_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parent = _formula_ast_function_name(node.value)
        return f"{parent}.{node.attr}" if parent else node.attr
    return ""


def _formula_call_short_name(node: ast.AST) -> str:
    name = _formula_ast_function_name(node)
    return name.rsplit(".", 1)[-1].lower()


def _formula_assignment_target_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Subscript):
        return _formula_assignment_target_name(node.value)
    if isinstance(node, ast.Tuple):
        names = [
            _formula_assignment_target_name(item)
            for item in node.elts
            if _formula_assignment_target_name(item)
        ]
        return "_".join(names[:3])
    return ""


def _formula_identifier_tokens(value: Any) -> list[str]:
    raw = _as_text(value)
    return [token for token in re.findall(r"[A-Za-z0-9]+", raw) if token]


def _formula_latex_subscript(tokens: list[str]) -> str:
    cleaned_tokens = [
        "".join(ch for ch in token.lower() if ch.isalnum())
        for token in tokens
        if token
    ]
    cleaned_tokens = [token for token in cleaned_tokens if token]
    if not cleaned_tokens:
        return ""
    return r"_{\mathrm{" + r"\_".join(cleaned_tokens[:2]) + "}}"


def _formula_latex_identifier(value: Any) -> str:
    raw = _as_text(value)
    tokens = _formula_identifier_tokens(raw) or ["value"]
    lowered_tokens = [token.lower() for token in tokens]
    semantic_tokens = [
        token
        for token in lowered_tokens
        if token not in _FORMULA_INVENTORY_IDENTIFIER_GENERIC_TOKENS
    ] or lowered_tokens
    is_constant = bool(raw and raw.upper() == raw and any(ch.isalpha() for ch in raw))
    base_token = next(
        (
            token
            for token in reversed(semantic_tokens)
            if token in _FORMULA_INVENTORY_IDENTIFIER_BASE_SYMBOLS
        ),
        semantic_tokens[0],
    )
    base_symbol = (
        "C"
        if is_constant
        else _FORMULA_INVENTORY_IDENTIFIER_BASE_SYMBOLS.get(
            base_token,
            base_token[:1].lower(),
        )
    )
    if is_constant:
        subscript_tokens = [base_token]
    else:
        subscript_tokens = [
            token
            for token in semantic_tokens
            if token != base_token
            and token not in _FORMULA_INVENTORY_IDENTIFIER_GENERIC_TOKENS
        ]
    return base_symbol + _formula_latex_subscript(subscript_tokens)


def _formula_latex_string_value(value: str) -> str:
    cleaned = "".join(ch if ch.isalnum() else "_" for ch in value).strip("_")
    if not cleaned:
        cleaned = "field"
    return _formula_latex_identifier(cleaned)


def _formula_slice_latex(node: ast.AST) -> str:
    if isinstance(node, ast.Constant):
        if isinstance(node.value, str):
            return _formula_latex_string_value(node.value)
        return _as_text(node.value)
    if isinstance(node, ast.Name):
        return _formula_latex_identifier(node.id)
    if isinstance(node, ast.Tuple):
        parts = [_formula_slice_latex(item) for item in node.elts]
        return ",".join(part for part in parts if part)
    if isinstance(node, ast.Slice):
        return r"\cdot"
    return r"\cdot"


_FORMULA_INVENTORY_SINGLE_LINE_MAX_CHARS = 96
_FORMULA_INVENTORY_LONG_LHS_MAX_CHARS = 34


def _split_latex_rhs_at_top_level_ops(rhs: str) -> list[str]:
    text = _as_text(rhs)
    if not text:
        return []
    split_tokens = (r" \cdot ", " + ", " - ")
    parts: list[str] = []
    cursor = 0
    brace_depth = 0
    paren_depth = 0
    index = 0
    while index < len(text):
        char = text[index]
        if char == "{":
            brace_depth += 1
            index += 1
            continue
        if char == "}":
            brace_depth = max(0, brace_depth - 1)
            index += 1
            continue
        if char == "(":
            paren_depth += 1
            index += 1
            continue
        if char == ")":
            paren_depth = max(0, paren_depth - 1)
            index += 1
            continue
        if brace_depth == 0 and paren_depth == 0:
            matched_token = next(
                (token for token in split_tokens if text.startswith(token, index)),
                "",
            )
            if matched_token:
                head = text[cursor:index].strip()
                if head:
                    parts.append(head)
                cursor = index + len(matched_token)
                parts.append(matched_token.strip())
                index = cursor
                continue
        index += 1
    tail = text[cursor:].strip()
    if tail:
        parts.append(tail)
    if len(parts) < 3:
        return [text]
    merged: list[str] = [parts[0]]
    index = 1
    while index < len(parts):
        op = parts[index]
        value = parts[index + 1] if index + 1 < len(parts) else ""
        if value:
            merged.append(f"{op} {value}".strip())
        index += 2
    return merged


def _formula_display_latex(*, lhs: str, rhs: str) -> str:
    left = _as_text(lhs)
    right = _as_text(rhs)
    if not left or not right:
        return ""
    one_line = f"{left} = {right}"
    rhs_parts = _split_latex_rhs_at_top_level_ops(right)
    needs_multiline = (
        len(one_line) > _FORMULA_INVENTORY_SINGLE_LINE_MAX_CHARS
        or len(left) > _FORMULA_INVENTORY_LONG_LHS_MAX_CHARS
        or len(rhs_parts) > 1
    )
    if not needs_multiline:
        return "\\[\n" + one_line + "\n\\]"

    rows: list[str] = []
    separate_lhs = len(left) > _FORMULA_INVENTORY_LONG_LHS_MAX_CHARS or (
        len(rhs_parts) == 1
        and len(one_line) > _FORMULA_INVENTORY_SINGLE_LINE_MAX_CHARS
    )
    if separate_lhs:
        rows.append(rf"{left} \\")
        first_prefix = r"&= "
    else:
        first_prefix = rf"{left} &= "
    if len(rhs_parts) == 1:
        rows.append(first_prefix + rhs_parts[0])
    else:
        rows.append(first_prefix + rhs_parts[0] + r" \\")
        for part in rhs_parts[1:-1]:
            rows.append(r"&\quad " + part + r" \\")
        rows.append(r"&\quad " + rhs_parts[-1])
    return "\\[\n\\begin{aligned}\n" + "\n".join(rows) + "\n\\end{aligned}\n\\]"


def _formula_ast_to_latex(node: ast.AST, *, depth: int = 0) -> str:
    if depth > 7:
        return r"\cdots"
    if isinstance(node, ast.Name):
        return _formula_latex_identifier(node.id)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)):
            return str(node.value)
        if isinstance(node.value, str):
            return _formula_latex_string_value(node.value)
        if node.value is None:
            return r"\varnothing"
        return _formula_latex_identifier(node.value)
    if isinstance(node, ast.UnaryOp):
        operand = _formula_ast_to_latex(node.operand, depth=depth + 1)
        if isinstance(node.op, ast.USub):
            return f"-{operand}"
        return operand
    if isinstance(node, ast.BinOp):
        left = _formula_ast_to_latex(node.left, depth=depth + 1)
        right = _formula_ast_to_latex(node.right, depth=depth + 1)
        if isinstance(node.op, ast.Div):
            return rf"\frac{{{left}}}{{{right}}}"
        if isinstance(node.op, ast.Mult):
            return rf"{left} \cdot {right}"
        if isinstance(node.op, ast.Add):
            return rf"{left} + {right}"
        if isinstance(node.op, ast.Sub):
            return rf"{left} - {right}"
        if isinstance(node.op, ast.Pow):
            if isinstance(node.left, ast.BinOp):
                left = rf"\left({left}\right)"
            return rf"{left}^{{{right}}}"
        if isinstance(node.op, ast.MatMult):
            return rf"\operatorname{{matmul}}({left}, {right})"
        if isinstance(node.op, ast.Mod):
            return rf"\operatorname{{mod}}({left}, {right})"
        return rf"\operatorname{{op}}({left}, {right})"
    if isinstance(node, ast.BoolOp):
        joiner = r" \land " if isinstance(node.op, ast.And) else r" \lor "
        return joiner.join(
            _formula_ast_to_latex(item, depth=depth + 1) for item in node.values
        )
    if isinstance(node, ast.Compare):
        left = _formula_ast_to_latex(node.left, depth=depth + 1)
        parts = [left]
        op_map = {
            ast.Eq: "=",
            ast.NotEq: r"\ne",
            ast.Lt: "<",
            ast.LtE: r"\le",
            ast.Gt: ">",
            ast.GtE: r"\ge",
        }
        for op, comparator in zip(node.ops, node.comparators):
            op_text = op_map.get(type(op), r"\sim")
            parts.append(op_text)
            parts.append(_formula_ast_to_latex(comparator, depth=depth + 1))
        return " ".join(parts)
    if isinstance(node, ast.IfExp):
        body = _formula_ast_to_latex(node.body, depth=depth + 1)
        test = _formula_ast_to_latex(node.test, depth=depth + 1)
        fallback = _formula_ast_to_latex(node.orelse, depth=depth + 1)
        return rf"\begin{{cases}} {body}, & {test} \\ {fallback}, & \mathrm{{otherwise}} \end{{cases}}"
    if isinstance(node, ast.Call):
        func_name = _formula_call_short_name(node.func)
        args = [_formula_ast_to_latex(arg, depth=depth + 1) for arg in node.args[:3]]
        if func_name in {"float", "int"} and args:
            return args[0]
        if func_name == "sqrt" and args:
            return rf"\sqrt{{{args[0]}}}"
        if func_name in {"abs", "fabs"} and args:
            return rf"\left|{args[0]}\right|"
        if func_name in {"exp", "log"} and args:
            return rf"\{func_name}\left({args[0]}\right)"
        if func_name in {"max", "maximum"} and args:
            return rf"\max\left({', '.join(args)}\right)"
        if func_name in {"min", "minimum"} and args:
            return rf"\min\left({', '.join(args)}\right)"
        if func_name == "len" and args:
            return rf"\left|{args[0]}\right|"
        if func_name in {"sum", "count_nonzero"}:
            if func_name == "sum" and args:
                return rf"\sum\left({args[0]}\right)"
            return rf"\operatorname{{{func_name}}}({', '.join(args)})"
        if func_name in _FORMULA_INVENTORY_AUTO_MATH_CALLS:
            return rf"\operatorname{{{func_name}}}({', '.join(args)})"
        if args:
            return rf"\operatorname{{{safe_stage_name(func_name, fallback='fn')}}}({', '.join(args)})"
        return rf"\operatorname{{{safe_stage_name(func_name, fallback='fn')}}}()"
    if isinstance(node, ast.Attribute):
        name = _formula_ast_function_name(node)
        return _formula_latex_identifier(name)
    if isinstance(node, ast.Subscript):
        value = _formula_ast_to_latex(node.value, depth=depth + 1)
        slice_text = _formula_slice_latex(node.slice)
        return rf"{value}_{{{slice_text}}}"
    if isinstance(node, ast.Tuple):
        return ", ".join(
            _formula_ast_to_latex(item, depth=depth + 1) for item in node.elts[:4]
        )
    if isinstance(node, ast.List):
        return r"\left[\cdots\right]"
    if isinstance(node, ast.GeneratorExp):
        return _formula_ast_to_latex(node.elt, depth=depth + 1)
    if isinstance(node, ast.ListComp):
        return _formula_ast_to_latex(node.elt, depth=depth + 1)
    return r"\cdots"


def _formula_expression_has_math(node: ast.AST) -> bool:
    for child in ast.walk(node):
        if isinstance(child, ast.BinOp) and not isinstance(child.op, ast.FloorDiv):
            return True
        if isinstance(child, (ast.BoolOp, ast.Compare)):
            return True
        if isinstance(child, ast.Call) and (
            _formula_call_short_name(child.func) in _FORMULA_INVENTORY_AUTO_MATH_CALLS
        ):
            return True
    return False


def _formula_expression_score(
    *,
    target_name: str,
    function_name: str,
    expression_node: ast.AST,
) -> int:
    search_text = f"{target_name} {function_name}".lower()
    if _formula_hint_present(search_text, _FORMULA_INVENTORY_AUTO_NON_FORMULA_HINTS):
        return -10
    if target_name.isupper():
        return -10
    score = 0
    if _formula_hint_present(search_text, _FORMULA_INVENTORY_AUTO_EXPERIMENT_HINTS):
        score += 3
    if _formula_hint_present(search_text, _FORMULA_INVENTORY_AUTO_METHOD_HINTS):
        score += 2
    for child in ast.walk(expression_node):
        if isinstance(child, ast.BinOp):
            if isinstance(child.op, (ast.Div, ast.Pow, ast.MatMult)):
                score += 2
            elif isinstance(child.op, (ast.Add, ast.Sub, ast.Mult)):
                score += 1
        if isinstance(child, ast.Call) and (
            _formula_call_short_name(child.func) in _FORMULA_INVENTORY_AUTO_MATH_CALLS
        ):
            score += 2
    return score


def _formula_section_target(*, target_name: str, function_name: str) -> str:
    search_text = f"{target_name} {function_name}".lower()
    if _formula_hint_present(search_text, _FORMULA_INVENTORY_AUTO_EXPERIMENT_HINTS):
        return "experiments"
    return "methodology"


def _formula_plain_english(*, target_name: str, section_target: str) -> str:
    readable_target = target_name.replace("_", " ").strip() or "the reported quantity"
    if section_target == "experiments":
        return (
            "The implementation computes the reported quantitative quantity "
            f"`{readable_target}` from run-linked executable code."
        )
    return (
        "The implementation defines the method-side computed quantity "
        f"`{readable_target}` from run-linked executable code."
    )


def _formula_variable_map(*, target_name: str, expression_node: ast.AST) -> dict[str, str]:
    names = {target_name} if target_name else set()
    for child in ast.walk(expression_node):
        if isinstance(child, ast.Name):
            if child.id not in _FORMULA_INVENTORY_AUTO_VARIABLE_EXCLUDE:
                names.add(child.id)
    variables: dict[str, str] = {}
    for name in sorted(names)[:8]:
        latex_name = _formula_latex_identifier(name)
        variables[latex_name] = f"implementation variable `{name}`"
    return variables


def _deterministic_formula_candidate_rows_from_sources(
    source_entries: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    raw_candidates: list[dict[str, Any]] = []

    class FormulaVisitor(ast.NodeVisitor):
        def __init__(self, *, source_entry: dict[str, Any], source_order: int) -> None:
            self.source_entry = source_entry
            self.source_order = source_order
            self.function_stack: list[str] = []

        def visit_FunctionDef(self, node: ast.FunctionDef) -> Any:
            self.function_stack.append(node.name)
            self.generic_visit(node)
            self.function_stack.pop()

        def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> Any:
            self.visit_FunctionDef(node)

        def visit_Assign(self, node: ast.Assign) -> Any:
            target_name = ""
            for target in node.targets:
                target_name = _formula_assignment_target_name(target)
                if target_name:
                    break
            self._maybe_add_candidate(
                node=node,
                target_name=target_name,
                expression_node=node.value,
            )
            self.generic_visit(node)

        def visit_AnnAssign(self, node: ast.AnnAssign) -> Any:
            self._maybe_add_candidate(
                node=node,
                target_name=_formula_assignment_target_name(node.target),
                expression_node=node.value,
            )
            self.generic_visit(node)

        def visit_Return(self, node: ast.Return) -> Any:
            function_name = self.function_stack[-1] if self.function_stack else ""
            target_name = f"{function_name}_return" if function_name else "return_value"
            self._maybe_add_candidate(
                node=node,
                target_name=target_name,
                expression_node=node.value,
            )
            self.generic_visit(node)

        def _maybe_add_candidate(
            self,
            *,
            node: ast.AST,
            target_name: str,
            expression_node: ast.AST | None,
        ) -> None:
            if expression_node is None or not target_name:
                return
            if not _formula_expression_has_math(expression_node):
                return
            function_name = self.function_stack[-1] if self.function_stack else ""
            score = _formula_expression_score(
                target_name=target_name,
                function_name=function_name,
                expression_node=expression_node,
            )
            if score < 4:
                return
            start = int(getattr(node, "lineno", 0) or 0)
            end = int(getattr(node, "end_lineno", start) or start)
            if start < 1 or end < start:
                return
            lines = list(self.source_entry.get("lines", []))
            if end > len(lines):
                return
            section_target = _formula_section_target(
                target_name=target_name,
                function_name=function_name,
            )
            lhs = _formula_latex_identifier(target_name)
            rhs = _formula_ast_to_latex(expression_node)
            if not rhs or rhs == r"\cdots":
                return
            source_ref = _as_text(self.source_entry["record"].get("source_ref", ""))
            formula_id = safe_stage_name(
                f"formula_auto_{section_target}_{target_name}_{source_ref}_{start}",
                fallback=f"formula_auto_{len(raw_candidates) + 1:03d}",
            )
            raw_candidates.append(
                {
                    "_auto_score": score,
                    "_auto_source_order": self.source_order,
                    "formula_id": formula_id,
                    "section_target": section_target,
                    "required_for_main_text": False,
                    "latex": _formula_display_latex(lhs=lhs, rhs=rhs),
                    "plain_english": _formula_plain_english(
                        target_name=target_name,
                        section_target=section_target,
                    ),
                    "variables": _formula_variable_map(
                        target_name=target_name,
                        expression_node=expression_node,
                    ),
                    "source_ref": source_ref,
                    "source_line_start": start,
                    "source_line_end": end,
                    "source_excerpt_sha256": _source_excerpt_sha256(lines, start, end),
                    "linked_claim_ids": [],
                    "linked_evidence_ids": [],
                }
            )

    for source_order, source_entry in enumerate(source_entries):
        try:
            tree = ast.parse(_as_text(source_entry.get("text", "")))
        except SyntaxError:
            continue
        FormulaVisitor(source_entry=source_entry, source_order=source_order).visit(tree)

    selected: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str]] = set()
    section_counts = {section: 0 for section in _FORMULA_INVENTORY_SECTION_TARGETS}
    sorted_candidates = sorted(
        raw_candidates,
        key=lambda row: (
            -int(row.get("_auto_score", 0) or 0),
            int(row.get("_auto_source_order", 0) or 0),
            int(row.get("source_line_start", 0) or 0),
            _as_text(row.get("formula_id", "")),
        ),
    )
    for row in sorted_candidates:
        section_target = _as_text(row.get("section_target", ""))
        if section_counts.get(section_target, 0) >= _FORMULA_INVENTORY_AUTO_MAX_PER_SECTION:
            continue
        dedupe_key = (
            section_target,
            _as_text(row.get("latex", "")),
        )
        if dedupe_key in seen_keys:
            continue
        seen_keys.add(dedupe_key)
        clean_row = {
            key: deepcopy(value)
            for key, value in row.items()
            if not key.startswith("_auto_")
        }
        if section_target in {"methodology", "experiments"} and section_counts.get(
            section_target,
            0,
        ) == 0:
            clean_row["required_for_main_text"] = True
        selected.append(clean_row)
        section_counts[section_target] = section_counts.get(section_target, 0) + 1
        if len(selected) >= _FORMULA_INVENTORY_AUTO_MAX_CANDIDATES:
            break
    return selected


def _candidate_rows_for_formula_inventory(
    *,
    request_payload: dict[str, Any],
    materials_handoff: dict[str, Any],
    source_entries: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for source in (
        request_payload.get("implementation_formula_candidates", []),
        materials_handoff.get("implementation_formula_candidates", []),
    ):
        rows.extend(row for row in _as_list(source) if isinstance(row, dict))
    if not rows and source_entries:
        rows.extend(_deterministic_formula_candidate_rows_from_sources(source_entries))
    return rows



def _line_span_from_candidate(row: dict[str, Any]) -> tuple[int, int] | None:
    try:
        start = int(row.get("source_line_start", 0) or 0)
        end = int(row.get("source_line_end", 0) or 0)
    except (TypeError, ValueError):
        return None
    if start < 1 or end < start:
        return None
    return start, end


def _source_excerpt_sha256(lines: list[str], start: int, end: int) -> str:
    excerpt = "\n".join(lines[start - 1 : end])
    return hashlib.sha256(excerpt.encode("utf-8")).hexdigest()


def _formula_candidate_text(row: dict[str, Any]) -> str:
    return json.dumps(row, ensure_ascii=False, sort_keys=True)


def _unsafe_latex_reason(latex: str) -> str:
    lower_latex = latex.lower()
    for token in _FORMULA_INVENTORY_UNSAFE_LATEX_TOKENS:
        if token.lower() in lower_latex:
            return f"unsafe_latex_token:{token}"
    return ""


def _unsupported_domain_term_reason(
    *,
    row: dict[str, Any],
    source_text: str,
) -> str:
    row_text = _formula_candidate_text(row).lower()
    source_text_lower = source_text.lower()
    for term in _FORMULA_INVENTORY_DOMAIN_TERMS:
        if term.lower() in row_text and term.lower() not in source_text_lower:
            return f"unsupported_domain_term:{term}"
    return ""


def _excluded_formula_candidate(row: dict[str, Any], *, reason: str) -> dict[str, Any]:
    return {
        "formula_id": safe_stage_name(
            row.get("formula_id", ""),
            fallback="formula_candidate",
        ),
        "section_target": _as_text(row.get("section_target", "")),
        "source_ref": _as_text(row.get("source_ref", "")),
        "source_line_start": int(row.get("source_line_start", 0) or 0)
        if str(row.get("source_line_start", "") or "").isdigit()
        else 0,
        "source_line_end": int(row.get("source_line_end", 0) or 0)
        if str(row.get("source_line_end", "") or "").isdigit()
        else 0,
        "exclusion_reason": reason,
    }


def _source_entry_for_candidate(
    row: dict[str, Any],
    *,
    source_entries: list[dict[str, Any]],
) -> dict[str, Any] | None:
    source_ref = _as_text(row.get("source_ref", ""))
    if source_ref:
        for entry in source_entries:
            if _as_text(entry["record"].get("source_ref", "")) == source_ref:
                return entry
    source_path = _normalize_slashes(_as_text(row.get("source_path", "")))
    portable_path = _normalize_slashes(_as_text(row.get("portable_path", "")))
    project_relative_path = _normalize_slashes(
        _as_text(row.get("project_relative_path", ""))
    )
    for entry in source_entries:
        record = entry["record"]
        known_paths = {
            _normalize_slashes(_as_text(record.get("portable_path", ""))),
            _normalize_slashes(_as_text(record.get("project_relative_path", ""))),
        }
        if source_path and source_path in known_paths:
            return entry
        if portable_path and portable_path in known_paths:
            return entry
        if project_relative_path and project_relative_path in known_paths:
            return entry
    return None


def _normalize_formula_variables(value: Any) -> dict[str, str]:
    variables: dict[str, str] = {}
    for key, item in _as_dict(value).items():
        name = _as_text(key)
        description = _as_text(item)
        if name and description:
            variables[name] = description
    return variables


def _validate_formula_candidate_row(
    row: dict[str, Any],
    *,
    source_entries: list[dict[str, Any]],
    candidate_index: int,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    formula_id = safe_stage_name(
        row.get("formula_id", ""),
        fallback=f"formula_{candidate_index:03d}",
    )
    section_target = _as_text(row.get("section_target", ""))
    if section_target not in _FORMULA_INVENTORY_SECTION_TARGETS:
        return None, _excluded_formula_candidate(row, reason="invalid_section_target")
    latex = _as_text(row.get("latex", ""))
    if not latex:
        return None, _excluded_formula_candidate(row, reason="missing_latex")
    unsafe_reason = _unsafe_latex_reason(latex)
    if unsafe_reason:
        return None, _excluded_formula_candidate(row, reason=unsafe_reason)
    plain_english = _as_text(row.get("plain_english", ""))
    if not plain_english:
        return None, _excluded_formula_candidate(row, reason="missing_plain_english")
    source_entry = _source_entry_for_candidate(row, source_entries=source_entries)
    if source_entry is None:
        return None, _excluded_formula_candidate(row, reason="source_ref_unresolved")
    line_span = _line_span_from_candidate(row)
    if line_span is None:
        return None, _excluded_formula_candidate(row, reason="invalid_line_span")
    start, end = line_span
    lines = list(source_entry.get("lines", []))
    if end > len(lines):
        return None, _excluded_formula_candidate(row, reason="line_span_out_of_range")
    expected_excerpt_sha = _source_excerpt_sha256(lines, start, end)
    supplied_excerpt_sha = _as_text(row.get("source_excerpt_sha256", ""))
    if supplied_excerpt_sha and supplied_excerpt_sha != expected_excerpt_sha:
        return None, _excluded_formula_candidate(row, reason="source_excerpt_sha_mismatch")
    domain_reason = _unsupported_domain_term_reason(
        row=row,
        source_text=_as_text(source_entry.get("text", "")),
    )
    if domain_reason:
        return None, _excluded_formula_candidate(row, reason=domain_reason)
    return (
        {
            "formula_id": formula_id,
            "section_target": section_target,
            "required_for_main_text": bool(row.get("required_for_main_text", False)),
            "latex": latex,
            "plain_english": plain_english,
            "variables": _normalize_formula_variables(row.get("variables", {})),
            "source_ref": _as_text(source_entry["record"].get("source_ref", "")),
            "source_line_start": start,
            "source_line_end": end,
            "source_excerpt_sha256": expected_excerpt_sha,
            "linked_claim_ids": [
                _as_text(item)
                for item in _as_list(row.get("linked_claim_ids", []))
                if _as_text(item)
            ],
            "linked_evidence_ids": [
                _as_text(item)
                for item in _as_list(row.get("linked_evidence_ids", []))
                if _as_text(item)
            ],
            "validation_status": "validated",
        },
        None,
    )


def _payload_contains_local_absolute_path(value: Any, *, repo_root: Path) -> bool:
    repo_text = _normalize_slashes(str(repo_root.resolve()))
    if isinstance(value, dict):
        return any(
            _payload_contains_local_absolute_path(item, repo_root=repo_root)
            for item in value.values()
        )
    if isinstance(value, list):
        return any(
            _payload_contains_local_absolute_path(item, repo_root=repo_root)
            for item in value
        )
    if not isinstance(value, str):
        return False
    text = _normalize_slashes(value)
    if repo_text and text.startswith(repo_text):
        return True
    if len(text) >= 3 and text[1] == ":" and text[2] == "/":
        return True
    if text.startswith("//"):
        return True
    return False


def _validate_formula_inventory_payload(
    payload: dict[str, Any],
    *,
    paths: dict[str, Path],
    completed_bundle: bool,
) -> list[str]:
    failures: list[str] = []
    repo_root = Path(paths["repo_root"]).resolve()
    if _as_text(payload.get("schema_version", "")) != (
        PAPER_STAGE_V2_IMPLEMENTATION_FORMULA_INVENTORY_SCHEMA_VERSION
    ):
        failures.append("schema_version")
    if _as_text(payload.get("paper_stage_impl", "")) != PAPER_STAGE_V2_IMPL:
        failures.append("paper_stage_impl")
    if _as_text(payload.get("subflow_id", "")) != "evidence_packaging":
        failures.append("subflow_id")
    status = _as_text(payload.get("status", ""))
    if status in _FORMULA_INVENTORY_FAILED_STATUSES and completed_bundle:
        failures.append(f"status:{status}")
    elif status not in (
        _FORMULA_INVENTORY_ALLOWED_COMPLETED_STATUSES
        | _FORMULA_INVENTORY_FAILED_STATUSES
    ):
        failures.append("status")
    if _payload_contains_local_absolute_path(payload, repo_root=repo_root):
        failures.append("portable_paths")

    source_resolution = _as_dict(payload.get("source_resolution", {}))
    source_records = [
        row
        for row in _as_list(source_resolution.get("resolved_source_files", []))
        if isinstance(row, dict)
    ]
    unresolved_source_records = [
        row
        for row in _as_list(source_resolution.get("unresolved_sources", []))
        if isinstance(row, dict)
    ]
    if status in _FORMULA_INVENTORY_ALLOWED_COMPLETED_STATUSES and unresolved_source_records:
        failures.append("source_resolution_failed")
    source_lookup: dict[str, tuple[dict[str, Any], Path | None]] = {}
    for record in source_records:
        source_ref = _as_text(record.get("source_ref", ""))
        project_relative_path = _as_text(record.get("project_relative_path", ""))
        portable_path = _as_text(record.get("portable_path", ""))
        sha256 = _as_text(record.get("sha256", ""))
        if not source_ref or not project_relative_path or not portable_path or not sha256:
            failures.append("source_record_fields")
            continue
        if project_relative_path != portable_path:
            failures.append(f"source_record_path_mismatch:{source_ref}")
            continue
        source_path = (repo_root / Path(project_relative_path)).resolve()
        try:
            source_path.relative_to(repo_root)
        except ValueError:
            failures.append(f"source_record_outside_repo:{source_ref}")
            source_lookup[source_ref] = (record, None)
            continue
        if not source_path.exists() or not source_path.is_file():
            failures.append(f"source_record_missing:{source_ref}")
            source_lookup[source_ref] = (record, None)
            continue
        if _sha256_file(source_path) != sha256:
            failures.append(f"source_record_sha_mismatch:{source_ref}")
        source_lookup[source_ref] = (record, source_path)

    formula_candidates = [
        row
        for row in _as_list(payload.get("formula_candidates", []))
        if isinstance(row, dict)
    ]
    if status == "completed" and not formula_candidates:
        failures.append("completed_without_candidates")
    if status == "completed_absent" and formula_candidates:
        failures.append("completed_absent_with_candidates")
    for candidate in formula_candidates:
        formula_id = _as_text(candidate.get("formula_id", "formula_candidate"))
        if _as_text(candidate.get("validation_status", "")) != "validated":
            failures.append(f"candidate_not_validated:{formula_id}")
        if _as_text(candidate.get("section_target", "")) not in _FORMULA_INVENTORY_SECTION_TARGETS:
            failures.append(f"candidate_section_target:{formula_id}")
        if not _as_text(candidate.get("latex", "")):
            failures.append(f"candidate_latex:{formula_id}")
        if _unsafe_latex_reason(_as_text(candidate.get("latex", ""))):
            failures.append(f"candidate_unsafe_latex:{formula_id}")
        if not _as_text(candidate.get("plain_english", "")):
            failures.append(f"candidate_plain_english:{formula_id}")
        source_ref = _as_text(candidate.get("source_ref", ""))
        record_and_path = source_lookup.get(source_ref)
        if record_and_path is None:
            failures.append(f"candidate_source_ref:{formula_id}")
            continue
        _record, source_path = record_and_path
        if source_path is None:
            failures.append(f"candidate_source_missing:{formula_id}")
            continue
        line_span = _line_span_from_candidate(candidate)
        if line_span is None:
            failures.append(f"candidate_line_span:{formula_id}")
            continue
        start, end = line_span
        try:
            source_text = source_path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            source_text = source_path.read_text(encoding="utf-8", errors="replace")
        source_lines = source_text.splitlines()
        if end > len(source_lines):
            failures.append(f"candidate_line_span_out_of_range:{formula_id}")
            continue
        excerpt_sha = _source_excerpt_sha256(source_lines, start, end)
        if _as_text(candidate.get("source_excerpt_sha256", "")) != excerpt_sha:
            failures.append(f"candidate_source_excerpt_sha:{formula_id}")
        domain_reason = _unsupported_domain_term_reason(
            row=candidate,
            source_text=source_text,
        )
        if domain_reason:
            failures.append(f"candidate_{domain_reason}:{formula_id}")
    return failures


def _build_absent_formula_inventory_payload(
    *,
    request_payload: dict[str, Any],
    source_entries: list[dict[str, Any]],
    unresolved_sources: list[dict[str, str]],
    excluded_candidates: list[dict[str, Any]],
    absence_reason: str,
) -> dict[str, Any]:
    return {
        "schema_version": PAPER_STAGE_V2_IMPLEMENTATION_FORMULA_INVENTORY_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "subflow_id": "evidence_packaging",
        "generated_at": utc_now_iso(),
        "experiment_id": _as_text(request_payload.get("experiment_id", "")),
        "status": "completed_absent",
        "source_resolution": {
            "resolved_source_files": [
                deepcopy(entry["record"]) for entry in source_entries
            ],
            "unresolved_sources": deepcopy(unresolved_sources),
        },
        "formula_candidates": [],
        "excluded_candidates": excluded_candidates,
        "absence_reason": absence_reason,
        "validation_summary": {
            "validated_formula_count": 0,
            "excluded_formula_count": len(excluded_candidates),
            "unsafe_latex_count": sum(
                1
                for item in excluded_candidates
                if _as_text(item.get("exclusion_reason", "")).startswith("unsafe_latex")
            ),
            "domain_specific_hallucination_count": sum(
                1
                for item in excluded_candidates
                if _as_text(item.get("exclusion_reason", "")).startswith(
                    "unsupported_domain_term"
                )
            ),
            "resolved_source_file_count": len(source_entries),
            "unresolved_source_count": len(unresolved_sources),
        },
    }


def _build_implementation_formula_inventory_payload(
    *,
    paths: dict[str, Path],
    request_payload: dict[str, Any],
    final_closure: dict[str, Any],
    materials_handoff: dict[str, Any],
    execution_artifacts: dict[str, Any],
    run_manifest_payload: dict[str, Any],
    stage_summary_rows: list[dict[str, Any]],
    stage_materials_summary: dict[str, Any],
) -> dict[str, Any]:
    source_entries, unresolved_sources = _resolve_implementation_source_candidates(
        paths=paths,
        final_closure=final_closure,
        materials_handoff=materials_handoff,
        execution_artifacts=execution_artifacts,
        run_manifest_payload=run_manifest_payload,
        stage_summary_rows=stage_summary_rows,
        stage_materials_summary=stage_materials_summary,
    )
    validated_candidates: list[dict[str, Any]] = []
    excluded_candidates: list[dict[str, Any]] = []
    for index, row in enumerate(
        _candidate_rows_for_formula_inventory(
            request_payload=request_payload,
            materials_handoff=materials_handoff,
            source_entries=source_entries,
        ),
        start=1,
    ):
        validated, excluded = _validate_formula_candidate_row(
            row,
            source_entries=source_entries,
            candidate_index=index,
        )
        if validated is not None:
            validated_candidates.append(validated)
        if excluded is not None:
            excluded_candidates.append(excluded)

    if not validated_candidates:
        absence_reason = (
            "no_candidate_formulas_validated"
            if excluded_candidates
            else (
                "no_verified_run_linked_python_source"
                if not source_entries
                else "no_formula_candidates_submitted"
            )
        )
        payload = _build_absent_formula_inventory_payload(
            request_payload=request_payload,
            source_entries=source_entries,
            unresolved_sources=unresolved_sources,
            excluded_candidates=excluded_candidates,
            absence_reason=absence_reason,
        )
    else:
        payload = {
            "schema_version": (
                PAPER_STAGE_V2_IMPLEMENTATION_FORMULA_INVENTORY_SCHEMA_VERSION
            ),
            "paper_stage_impl": PAPER_STAGE_V2_IMPL,
            "subflow_id": "evidence_packaging",
            "generated_at": utc_now_iso(),
            "experiment_id": _as_text(request_payload.get("experiment_id", "")),
            "status": "completed",
            "source_resolution": {
                "resolved_source_files": [
                    deepcopy(entry["record"]) for entry in source_entries
                ],
                "unresolved_sources": deepcopy(unresolved_sources),
            },
            "formula_candidates": validated_candidates,
            "excluded_candidates": excluded_candidates,
            "absence_reason": "",
            "validation_summary": {
                "validated_formula_count": len(validated_candidates),
                "excluded_formula_count": len(excluded_candidates),
                "unsafe_latex_count": sum(
                    1
                    for item in excluded_candidates
                    if _as_text(item.get("exclusion_reason", "")).startswith(
                        "unsafe_latex"
                    )
                ),
                "domain_specific_hallucination_count": sum(
                    1
                    for item in excluded_candidates
                    if _as_text(item.get("exclusion_reason", "")).startswith(
                        "unsupported_domain_term"
                    )
                ),
                "resolved_source_file_count": len(source_entries),
                "unresolved_source_count": len(unresolved_sources),
            },
        }
    validation_failures = _validate_formula_inventory_payload(
        payload,
        paths=paths,
        completed_bundle=False,
    )
    if validation_failures:
        raise RuntimeError(
            "implementation_formula_inventory_invalid: "
            + ", ".join(validation_failures[:8])
        )
    return payload


def _normalize_hypothesis_payload(value: Any, *, default_source: str) -> dict[str, Any]:
    if isinstance(value, dict):
        text = _as_text(value.get("text", ""))
        if text:
            return {
                "text": text,
                "source": _as_text(value.get("source", default_source), default_source),
            }
        return {}
    text = _as_text(value)
    if not text:
        return {}
    return {
        "text": text,
        "source": default_source,
    }


def _coerce_stage_summary_rows_from_stage_metrics(
    stage_metrics_summary: dict[str, Any],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for stage_name in sorted(stage_metrics_summary.keys()):
        stage_payload = _as_dict(stage_metrics_summary.get(stage_name, {}))
        key_metrics = _as_dict(stage_payload.get("key_metrics", {}))
        if not key_metrics:
            key_metrics = {
                key: value
                for key, value in stage_payload.items()
                if isinstance(value, (int, float, str, bool))
                and key not in {"final_status", "status"}
            }
        rows.append(
            {
                "stage_name": _as_text(stage_name),
                "final_status": _as_text(
                    stage_payload.get("final_status", stage_payload.get("status", ""))
                ),
                "key_metrics": key_metrics,
                "artifact_paths": _as_dict(stage_payload.get("artifact_paths", {})),
            }
        )
    return rows


def _coerce_parameter_rows(executed_parameter_summary: dict[str, Any]) -> list[dict[str, Any]]:
    parameter_rows = _as_list(executed_parameter_summary.get("parameters", []))
    normalized_rows = [row for row in parameter_rows if isinstance(row, dict)]
    if normalized_rows:
        return normalized_rows

    rows: list[dict[str, Any]] = []
    for key, value in executed_parameter_summary.items():
        rows.append(
            {
                "name": _as_text(key),
                "value": value,
            }
        )
    return rows


def _coerce_ablation_rows(ablation_summary: dict[str, Any]) -> list[dict[str, Any]]:
    table_rows = _as_list(ablation_summary.get("ablation_table", []))
    return [row for row in table_rows if isinstance(row, dict)]


def _copyable_suffix(path: Path) -> bool:
    return path.suffix.lower() in COPYABLE_TEXT_SUFFIXES


def _artifact_copy_candidates(
    *,
    repo_root: Path,
    execution_artifacts: dict[str, Any],
    stage_summary_rows: list[dict[str, Any]],
    stage_materials_summary: dict[str, Any],
) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []

    for artifact_key, raw_value in execution_artifacts.items():
        resolved_source = _resolve_local_path(raw_value, repo_root=repo_root)
        if resolved_source is None:
            continue
        if not _copyable_suffix(resolved_source):
            continue
        candidates.append(
            {
                "inventory_id": f"execution::{artifact_key}",
                "source_scope": "execution_artifacts",
                "artifact_key": _as_text(artifact_key),
                "stage_name": "",
                "source_path": _as_text(raw_value),
                "dest_rel_path": f"artifacts/execution/{resolved_source.name}",
                "required_for_copy_contract": True,
            }
        )

    for row_index, row in enumerate(stage_summary_rows, start=1):
        stage_name = safe_stage_name(row.get("stage_name", ""), fallback=f"stage_{row_index}")
        artifact_paths = _as_dict(row.get("artifact_paths", {}))
        for artifact_key, raw_value in artifact_paths.items():
            resolved_source = _resolve_local_path(raw_value, repo_root=repo_root)
            if resolved_source is None:
                continue
            if not _copyable_suffix(resolved_source):
                continue
            candidates.append(
                {
                    "inventory_id": f"stage_row::{stage_name}::{artifact_key}",
                    "source_scope": "stage_summary_rows",
                    "artifact_key": _as_text(artifact_key),
                    "stage_name": stage_name,
                    "source_path": _as_text(raw_value),
                    "dest_rel_path": f"artifacts/stage_rows/{stage_name}/{resolved_source.name}",
                    "required_for_copy_contract": True,
                }
            )

    for stage_name, payload in stage_materials_summary.items():
        canonical_artifact_paths = _as_dict(_as_dict(payload).get("canonical_artifact_paths", {}))
        stage_slug = safe_stage_name(stage_name, fallback="stage_materials")
        for artifact_key, raw_value in canonical_artifact_paths.items():
            resolved_source = _resolve_local_path(raw_value, repo_root=repo_root)
            if resolved_source is None:
                continue
            if not _copyable_suffix(resolved_source):
                continue
            candidates.append(
                {
                    "inventory_id": f"stage_materials::{stage_slug}::{artifact_key}",
                    "source_scope": "stage_materials_summary",
                    "artifact_key": _as_text(artifact_key),
                    "stage_name": stage_slug,
                    "source_path": _as_text(raw_value),
                    "dest_rel_path": (
                        f"artifacts/stage_materials/{stage_slug}/{artifact_key}/{resolved_source.name}"
                    ),
                    "required_for_copy_contract": (
                        _as_text(artifact_key) in _STAGE_MATERIALS_REQUIRED_ARTIFACT_KEYS
                    ),
                }
            )

    return candidates


def _materialize_copied_artifacts(
    *,
    paths: dict[str, Path],
    execution_artifacts: dict[str, Any],
    stage_summary_rows: list[dict[str, Any]],
    stage_materials_summary: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[str]]:
    repo_root = Path(paths["repo_root"])
    project_dir = Path(paths["project_dir"])
    copied_dir = Path(paths["copied_artifacts_dir"])
    copied_dir.mkdir(parents=True, exist_ok=True)

    inventory: list[dict[str, Any]] = []
    gaps: list[str] = []
    for candidate in _artifact_copy_candidates(
        repo_root=repo_root,
        execution_artifacts=execution_artifacts,
        stage_summary_rows=stage_summary_rows,
        stage_materials_summary=stage_materials_summary,
    ):
        source_path = _resolve_local_path(candidate.get("source_path", ""), repo_root=repo_root)
        copied_path = project_dir / str(candidate.get("dest_rel_path", "artifacts/unknown"))
        entry = {
            "inventory_id": candidate["inventory_id"],
            "source_scope": candidate["source_scope"],
            "artifact_key": candidate["artifact_key"],
            "stage_name": candidate["stage_name"],
            "source_path": _portable_path_reference(
                source_path,
                repo_root=repo_root,
                fallback_text=_as_text(candidate.get("source_path", "")),
            ),
            "copied_path": _normalize_slashes(candidate["dest_rel_path"]),
            "copied": False,
            "copy_reason": "",
            "content_kind": source_path.suffix.lower() if source_path is not None else "",
            "file_size_bytes": 0,
            "required_for_copy_contract": bool(
                candidate.get("required_for_copy_contract", True)
            ),
        }
        if source_path is None:
            entry["copy_reason"] = "source_path_missing"
            inventory.append(entry)
            gaps.append(f"missing_artifact_path::{candidate['inventory_id']}")
            continue
        if not source_path.exists() or not source_path.is_file():
            entry["copy_reason"] = "source_file_missing"
            inventory.append(entry)
            gaps.append(f"missing_artifact_file::{candidate['inventory_id']}")
            continue
        file_size = source_path.stat().st_size
        entry["file_size_bytes"] = int(file_size)
        if not _copyable_suffix(source_path):
            entry["copy_reason"] = "unsupported_suffix"
            inventory.append(entry)
            continue
        if file_size > MAX_COPY_BYTES:
            entry["copy_reason"] = "file_too_large"
            inventory.append(entry)
            gaps.append(f"artifact_not_copied_file_too_large::{candidate['inventory_id']}")
            continue
        copied_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_path, copied_path)
        entry["copied"] = True
        entry["copy_reason"] = "copied"
        inventory.append(entry)

    return inventory, gaps


def _copied_execution_artifact_map(copied_artifact_inventory: list[dict[str, Any]]) -> dict[str, str]:
    artifact_map: dict[str, str] = {}
    for entry in copied_artifact_inventory:
        if entry.get("source_scope") != "execution_artifacts":
            continue
        if not entry.get("copied"):
            continue
        artifact_key = _as_text(entry.get("artifact_key", ""))
        copied_path = _as_text(entry.get("copied_path", ""))
        if artifact_key and copied_path:
            artifact_map[artifact_key] = copied_path
    return artifact_map


def _append_evidence_item(
    evidence_items: list[dict[str, Any]],
    evidence_lookup: dict[str, dict[str, Any]],
    *,
    evidence_id: str,
    evidence_type: str,
    source_priority: str,
    source_pointer: str,
    source_file: str,
    source_artifact_key: str,
    copied_source_path: str,
    payload: Any,
    value: Any,
    stage_name: str = "",
    variant_tag: str = "",
    baseline_tag: str = "",
    quality_flags: list[str] | None = None,
    limitations: list[str] | None = None,
    fallback_origin: str = "",
) -> None:
    normalized_id = safe_stage_name(evidence_id, fallback=f"evidence_{len(evidence_items) + 1}")
    item = {
        "evidence_id": normalized_id,
        "evidence_type": evidence_type,
        "source_priority": source_priority,
        "source_pointer": source_pointer,
        "source_file": source_file,
        "source_artifact_key": source_artifact_key,
        "copied_source_path": copied_source_path,
        "stage_name": stage_name,
        "variant_tag": variant_tag,
        "baseline_tag": baseline_tag,
        "payload": deepcopy(payload),
        "value": value,
        "quality_flags": [
            _as_text(flag)
            for flag in list(quality_flags or [])
            if _as_text(flag)
        ],
        "limitations": [
            _as_text(item)
            for item in list(limitations or [])
            if _as_text(item)
        ],
        "fallback_origin": fallback_origin,
    }
    evidence_items.append(item)
    evidence_lookup[normalized_id] = item


def _claim_confidence(
    *,
    supporting_evidence_ids: list[str],
    evidence_lookup: dict[str, dict[str, Any]],
) -> str:
    if not supporting_evidence_ids:
        return "low"
    has_primary_support = any(
        _as_text(evidence_lookup.get(evidence_id, {}).get("source_priority", ""))
        in {"final_closure", "experiment_materials_handoff"}
        for evidence_id in supporting_evidence_ids
    )
    if has_primary_support and len(supporting_evidence_ids) >= 2:
        return "medium"
    return "low"


def _claim_coverage(
    *,
    supporting_evidence_ids: list[str],
    evidence_lookup: dict[str, dict[str, Any]],
) -> str:
    if not supporting_evidence_ids:
        return "missing"
    has_primary_support = any(
        _as_text(evidence_lookup.get(evidence_id, {}).get("source_priority", ""))
        in {"final_closure", "experiment_materials_handoff"}
        for evidence_id in supporting_evidence_ids
    )
    if has_primary_support and len(supporting_evidence_ids) >= 2:
        return "substantial"
    return "partial"


def _claim_provenance_state(
    supporting_evidence_ids: list[str],
    evidence_lookup: dict[str, dict[str, Any]],
) -> str:
    if not supporting_evidence_ids:
        return "missing"
    if all(
        _as_text(evidence_lookup.get(evidence_id, {}).get("copied_source_path", ""))
        or _as_text(evidence_lookup.get(evidence_id, {}).get("source_file", ""))
        for evidence_id in supporting_evidence_ids
    ):
        return "grounded"
    return "partial"


def _claim_source_artifacts(
    supporting_evidence_ids: list[str],
    evidence_lookup: dict[str, dict[str, Any]],
) -> list[str]:
    artifacts: list[str] = []
    seen: set[str] = set()
    for evidence_id in supporting_evidence_ids:
        entry = evidence_lookup.get(evidence_id, {})
        artifact_path = _as_text(entry.get("copied_source_path", "")) or _as_text(
            entry.get("source_file", "")
        )
        if not artifact_path or artifact_path in seen:
            continue
        seen.add(artifact_path)
        artifacts.append(artifact_path)
    return artifacts


def build_evidence_packaging_payloads(
    *,
    paths: dict[str, Path],
    request_payload: dict[str, Any],
    input_snapshot_payload: dict[str, Any],
    input_summary_payload: dict[str, Any],
) -> dict[str, Any]:
    project_dir = Path(paths["project_dir"])
    frozen_governance = _load_frozen_governance_payloads(paths)
    governance_bundle_payload = load_and_validate_governance_bundle(
        paths=paths,
        bundle_path=Path(paths["governance_bundle_path"]),
        missing_error_prefix="evidence_packaging_missing_or_invalid_governance_inputs",
        invalid_error_prefix="evidence_packaging_governance_bundle_invalid",
    )
    experiment_results = _as_dict(request_payload.get("experiment_results", {}))
    final_closure = _as_dict(request_payload.get("final_closure", {}))
    materials_handoff = _as_dict(
        request_payload.get("experiment_materials_handoff", {})
    )
    final_objective_summary = _as_dict(
        request_payload.get("final_objective_summary", {})
    )
    stages = _as_dict(experiment_results.get("stages", {}))
    execution_stage = _as_dict(stages.get("execution", {}))
    execution_artifacts = _as_dict(execution_stage.get("artifacts", {}))
    key_findings = [
        _as_text(item)
        for item in _as_list(request_payload.get("key_findings", []))
        if _as_text(item)
    ]
    citation_candidate_metadata_pool = _collect_citation_candidate_metadata_pool(
        request_payload=request_payload,
        experiment_results=experiment_results,
        final_closure=final_closure,
        materials_handoff=materials_handoff,
    )

    final_closure_status = _schema_status(
        final_closure,
        VALID_FINAL_CLOSURE_SCHEMA_VERSION,
    )
    materials_handoff_status = _schema_status(
        materials_handoff,
        VALID_MATERIALS_HANDOFF_SCHEMA_VERSION,
    )

    stage_materials_summary = (
        _as_dict(materials_handoff.get("stage_materials_summary", {}))
        if materials_handoff_status["schema_valid"]
        else {}
    )
    final_result_summary = {}
    final_result_source_pointer = ""
    final_result_source_priority = ""
    fallback_origin = ""
    gaps: list[str] = []

    if final_closure_status["schema_valid"]:
        final_result_summary = _as_dict(final_closure.get("final_result_summary", {}))
        if final_result_summary:
            final_result_source_pointer = "final_closure.final_result_summary"
            final_result_source_priority = "final_closure"

    if not final_result_summary and materials_handoff_status["schema_valid"]:
        final_result_summary = _as_dict(materials_handoff.get("final_result_summary", {}))
        if final_result_summary:
            final_result_source_pointer = "experiment_materials_handoff.final_result_summary"
            final_result_source_priority = "experiment_materials_handoff"

    execution_metrics_payload = _as_dict(execution_artifacts.get("metrics", {}))
    execution_metrics_path = _resolve_local_path(
        execution_artifacts.get("metrics_json", ""),
        repo_root=Path(paths["repo_root"]),
    )
    if not execution_metrics_payload:
        execution_metrics_payload = _read_json_payload(execution_metrics_path)
    dataset_manifest_payload = _read_json_payload(
        _resolve_local_path(
            execution_artifacts.get("dataset_manifest_json", ""),
            repo_root=Path(paths["repo_root"]),
        )
    )
    run_manifest_payload = _read_json_payload(
        _resolve_local_path(
            execution_artifacts.get("run_manifest_json", ""),
            repo_root=Path(paths["repo_root"]),
        )
    )

    if not final_result_summary:
        final_result_summary = {
            "status": _as_text(execution_stage.get("status", "")),
            "runtime_status": _as_text(execution_stage.get("runtime_status", "")),
            "artifact_status": _as_text(execution_stage.get("artifact_status", "")),
            "metric_status": _as_text(execution_stage.get("metric_status", "")),
            "latest_message": _as_text(execution_stage.get("latest_message", "")),
            "metrics": execution_metrics_payload,
        }
        final_result_source_pointer = "experiment_results.stages.execution"
        final_result_source_priority = "execution_fallback"
        fallback_origin = "execution_artifacts"
        gaps.append("fallback_final_result_summary_from_execution")

    stage_summary_rows: list[dict[str, Any]] = []
    stage_summary_source_pointer = ""
    stage_summary_source_priority = ""

    if final_closure_status["schema_valid"]:
        stage_summary_rows = _coerce_stage_summary_rows_from_stage_metrics(
            _as_dict(final_closure.get("stage_metrics_summary", {}))
        )
        if stage_summary_rows:
            stage_summary_source_pointer = "final_closure.stage_metrics_summary"
            stage_summary_source_priority = "final_closure"

    if not stage_summary_rows:
        stage_summary_rows = [
            row for row in _as_list(materials_handoff.get("stage_summary_rows", []))
            if isinstance(row, dict)
        ]
        if stage_summary_rows:
            stage_summary_source_pointer = "experiment_materials_handoff.stage_summary_rows"
            stage_summary_source_priority = (
                "experiment_materials_handoff"
                if materials_handoff_status["schema_valid"]
                else "invalid_materials_handoff"
            )
            if not materials_handoff_status["schema_valid"]:
                gaps.append("fallback_stage_summary_rows_from_invalid_materials_handoff")

    if not stage_summary_rows:
        minimal_metrics = _as_dict(final_result_summary.get("metrics", {}))
        if minimal_metrics:
            stage_summary_rows = [
                {
                    "stage_name": "execution_fallback",
                    "final_status": _as_text(final_result_summary.get("status", "completed")),
                    "key_metrics": minimal_metrics,
                    "artifact_paths": {},
                }
            ]
            stage_summary_source_pointer = "experiment_results.stages.execution"
            stage_summary_source_priority = "execution_fallback"
            gaps.append("fallback_stage_summary_rows_from_execution")

    executed_parameter_summary = {}
    parameter_rows: list[dict[str, Any]] = []
    parameter_source_pointer = ""
    parameter_source_priority = ""

    if final_closure_status["schema_valid"]:
        executed_parameter_summary = _as_dict(
            final_closure.get("executed_parameter_summary", {})
        )
        parameter_rows = _coerce_parameter_rows(executed_parameter_summary)
        if parameter_rows:
            parameter_source_pointer = "final_closure.executed_parameter_summary"
            parameter_source_priority = "final_closure"

    if not parameter_rows and materials_handoff_status["schema_valid"]:
        parameter_rows = [
            row for row in _as_list(materials_handoff.get("parameter_rows", []))
            if isinstance(row, dict)
        ]
        if parameter_rows:
            parameter_source_pointer = "experiment_materials_handoff.parameter_rows"
            parameter_source_priority = "experiment_materials_handoff"

    if not parameter_rows:
        parameter_rows = _coerce_parameter_rows(_as_dict(execution_stage.get("parameters", {})))
        if parameter_rows:
            parameter_source_pointer = "experiment_results.stages.execution.parameters"
            parameter_source_priority = "execution_fallback"
            gaps.append("fallback_parameter_rows_from_execution")

    ablation_rows: list[dict[str, Any]] = []
    ablation_source_pointer = ""
    ablation_source_priority = ""
    if materials_handoff_status["schema_valid"]:
        ablation_rows = [
            row for row in _as_list(materials_handoff.get("ablation_rows", []))
            if isinstance(row, dict)
        ]
        if ablation_rows:
            ablation_source_pointer = "experiment_materials_handoff.ablation_rows"
            ablation_source_priority = "experiment_materials_handoff"

    if not ablation_rows and final_closure_status["schema_valid"]:
        ablation_rows = _coerce_ablation_rows(_as_dict(final_closure.get("ablation_summary", {})))
        if ablation_rows:
            ablation_source_pointer = "final_closure.ablation_summary.ablation_table"
            ablation_source_priority = "final_closure"

    if not final_closure_status["schema_valid"]:
        gaps.append("final_closure_missing_or_invalid")
    if not materials_handoff_status["schema_valid"]:
        gaps.append("experiment_materials_handoff_missing_or_invalid")

    hypothesis_payload = {}
    hypothesis_source_pointer = ""
    hypothesis_source_priority = ""
    if final_closure_status["schema_valid"]:
        hypothesis_payload = _normalize_hypothesis_payload(
            final_closure.get("paper_facing_final_hypothesis", {}),
            default_source="final_closure",
        )
        if hypothesis_payload:
            hypothesis_source_pointer = "final_closure.paper_facing_final_hypothesis"
            hypothesis_source_priority = "final_closure"

    if not hypothesis_payload and materials_handoff_status["schema_valid"]:
        hypothesis_payload = _normalize_hypothesis_payload(
            materials_handoff.get("final_hypothesis", {}),
            default_source="experiment_materials_handoff",
        )
        if hypothesis_payload:
            hypothesis_source_pointer = "experiment_materials_handoff.final_hypothesis"
            hypothesis_source_priority = "experiment_materials_handoff"

    if not hypothesis_payload:
        gaps.append("paper_facing_hypothesis_unavailable")

    copied_artifact_inventory, copy_gaps = _materialize_copied_artifacts(
        paths=paths,
        execution_artifacts=execution_artifacts,
        stage_summary_rows=stage_summary_rows,
        stage_materials_summary=stage_materials_summary,
    )
    gaps.extend(copy_gaps)
    copied_execution_artifacts = _copied_execution_artifact_map(copied_artifact_inventory)
    implementation_formula_inventory = _build_implementation_formula_inventory_payload(
        paths=paths,
        request_payload=request_payload,
        final_closure=final_closure,
        materials_handoff=materials_handoff,
        execution_artifacts=execution_artifacts,
        run_manifest_payload=run_manifest_payload,
        stage_summary_rows=stage_summary_rows,
        stage_materials_summary=stage_materials_summary,
    )

    evidence_items: list[dict[str, Any]] = []
    evidence_lookup: dict[str, dict[str, Any]] = {}
    if hypothesis_payload:
        _append_evidence_item(
            evidence_items,
            evidence_lookup,
            evidence_id="paper_hypothesis",
            evidence_type="paper_hypothesis",
            source_priority=hypothesis_source_priority,
            source_pointer=hypothesis_source_pointer,
            source_file="final_closure.json"
            if hypothesis_source_priority == "final_closure"
            else "experiment_materials_handoff.json",
            source_artifact_key="final_closure_json"
            if hypothesis_source_priority == "final_closure"
            else "experiment_materials_handoff_json",
            copied_source_path="final_closure.json"
            if hypothesis_source_priority == "final_closure"
            else "experiment_materials_handoff.json",
            payload=hypothesis_payload,
            value=hypothesis_payload.get("text", ""),
            quality_flags=["schema_valid_source"],
            limitations=[],
        )

    for index, finding in enumerate(key_findings, start=1):
        _append_evidence_item(
            evidence_items,
            evidence_lookup,
            evidence_id=f"finding_{index}",
            evidence_type="key_finding",
            source_priority="request_payload",
            source_pointer=f"stage_request.key_findings[{index - 1}]",
            source_file="paper_stage_v2/inputs/stage_request.json",
            source_artifact_key="stage_request_json",
            copied_source_path="paper_stage_v2/inputs/stage_request.json",
            payload={"text": finding},
            value=finding,
            quality_flags=["request_payload_source"],
            limitations=[],
        )

    final_metrics = _as_dict(final_result_summary.get("metrics", {}))
    final_metric_source_priority = final_result_source_priority
    final_metric_source_pointer = f"{final_result_source_pointer}.metrics"
    final_metric_source_file = (
        "final_closure.json"
        if final_result_source_priority == "final_closure"
        else (
            "experiment_materials_handoff.json"
            if final_result_source_priority == "experiment_materials_handoff"
            else copied_execution_artifacts.get("metrics_json", "paper_stage_v2/inputs/stage_request.json")
        )
    )
    final_metric_source_artifact_key = (
        "final_closure_json"
        if final_result_source_priority == "final_closure"
        else (
            "experiment_materials_handoff_json"
            if final_result_source_priority == "experiment_materials_handoff"
            else "metrics_json"
        )
    )
    final_metric_copied_source_path = (
        "final_closure.json"
        if final_result_source_priority == "final_closure"
        else (
            "experiment_materials_handoff.json"
            if final_result_source_priority == "experiment_materials_handoff"
            else copied_execution_artifacts.get("metrics_json", "")
        )
    )
    if not final_metrics and execution_metrics_payload:
        final_metrics = execution_metrics_payload
        final_metric_source_priority = "execution_fallback"
        final_metric_source_pointer = "execution_metrics_payload"
        final_metric_source_file = copied_execution_artifacts.get(
            "metrics_json",
            "paper_stage_v2/inputs/stage_request.json",
        )
        final_metric_source_artifact_key = "metrics_json"
        final_metric_copied_source_path = copied_execution_artifacts.get("metrics_json", "")
        gaps.append("fallback_final_metrics_from_execution")
    target_count = final_result_summary.get("target_count")
    if target_count in (None, ""):
        target_count = dataset_manifest_payload.get("target_count")
    limitations = []
    if not target_count:
        limitations.append("target_count_missing")
    if final_metric_source_priority == "execution_fallback":
        limitations.append("derived_from_execution_fallback")
    if (
        final_result_source_priority in {"final_closure", "experiment_materials_handoff"}
        and final_metric_source_priority == "execution_fallback"
    ):
        limitations.append("metrics_borrowed_from_execution")

    for metric_name, metric_value in final_metrics.items():
        _append_evidence_item(
            evidence_items,
            evidence_lookup,
            evidence_id=f"final_metric_{metric_name}",
            evidence_type="final_metric",
            source_priority=final_metric_source_priority,
            source_pointer=f"{final_metric_source_pointer}.{metric_name}",
            source_file=final_metric_source_file,
            source_artifact_key=final_metric_source_artifact_key,
            copied_source_path=final_metric_copied_source_path,
            payload={"metric_name": metric_name},
            value=metric_value,
            variant_tag="final_result",
            baseline_tag="baseline" if "baseline" in _as_text(metric_name).lower() else "",
            quality_flags=[
                "schema_valid_source"
                if final_metric_source_priority in {"final_closure", "experiment_materials_handoff"}
                else "execution_fallback"
            ],
            limitations=limitations,
            fallback_origin=(
                fallback_origin or "execution_metrics_payload"
                if final_metric_source_priority == "execution_fallback"
                else ""
            ),
        )

    for row_index, row in enumerate(stage_summary_rows, start=1):
        stage_name = _as_text(row.get("stage_name", ""), default=f"stage_{row_index}")
        stage_slug = safe_stage_name(stage_name, fallback=f"stage_{row_index}")
        artifact_paths = _as_dict(row.get("artifact_paths", {}))
        copied_stage_report = ""
        report_path_text = _as_text(artifact_paths.get("report_md", ""))
        if report_path_text:
            for inventory_entry in copied_artifact_inventory:
                if inventory_entry.get("source_scope") != "stage_summary_rows":
                    continue
                if inventory_entry.get("stage_name") != stage_slug:
                    continue
                if inventory_entry.get("artifact_key") != "report_md":
                    continue
                copied_stage_report = _as_text(inventory_entry.get("copied_path", ""))
                break
        if stage_summary_source_priority == "final_closure":
            stage_summary_source_file = "final_closure.json"
            stage_summary_source_artifact_key = "final_closure_json"
            stage_summary_copied_source_path = "final_closure.json"
        elif (
            stage_summary_source_priority.startswith("experiment_materials_handoff")
            or stage_summary_source_priority == "invalid_materials_handoff"
        ):
            stage_summary_source_file = "experiment_materials_handoff.json"
            stage_summary_source_artifact_key = "experiment_materials_handoff_json"
            stage_summary_copied_source_path = "experiment_materials_handoff.json"
        else:
            stage_summary_source_file = (
                copied_stage_report
                or copied_execution_artifacts.get(
                    "report_md",
                    "paper_stage_v2/inputs/stage_request.json",
                )
            )
            stage_summary_source_artifact_key = (
                "report_md"
                if stage_summary_source_file
                != "paper_stage_v2/inputs/stage_request.json"
                else "stage_request_json"
            )
            stage_summary_copied_source_path = copied_stage_report
        _append_evidence_item(
            evidence_items,
            evidence_lookup,
            evidence_id=f"stage_summary_{stage_slug}",
            evidence_type="stage_summary_row",
            source_priority=stage_summary_source_priority,
            source_pointer=f"{stage_summary_source_pointer}[{row_index - 1}]",
            source_file=stage_summary_source_file,
            source_artifact_key=stage_summary_source_artifact_key,
            copied_source_path=stage_summary_copied_source_path,
            payload=row,
            value=_as_dict(row.get("key_metrics", {})),
            stage_name=stage_name,
            variant_tag=stage_name,
            quality_flags=[
                "schema_valid_source"
                if stage_summary_source_priority in {"final_closure", "experiment_materials_handoff"}
                else (
                    "invalid_schema_source"
                    if stage_summary_source_priority == "invalid_materials_handoff"
                    else "execution_fallback"
                )
            ],
            limitations=[
                "stage_summary_source_degraded"
                if stage_summary_source_priority in {"invalid_materials_handoff", "execution_fallback"}
                else ""
            ],
            fallback_origin=""
            if stage_summary_source_priority in {"final_closure", "experiment_materials_handoff"}
            else stage_summary_source_priority,
        )
        key_metrics = _as_dict(row.get("key_metrics", {}))
        for metric_name, metric_value in key_metrics.items():
            _append_evidence_item(
                evidence_items,
                evidence_lookup,
                evidence_id=f"stage_metric_{stage_slug}_{metric_name}",
                evidence_type="stage_metric",
                source_priority=stage_summary_source_priority,
                source_pointer=f"{stage_summary_source_pointer}[{row_index - 1}].key_metrics.{metric_name}",
                source_file=stage_summary_source_file,
                source_artifact_key=stage_summary_source_artifact_key,
                copied_source_path=stage_summary_copied_source_path,
                payload={"metric_name": metric_name},
                value=metric_value,
                stage_name=stage_name,
                variant_tag=stage_name,
                baseline_tag="baseline" if "baseline" in _as_text(metric_name).lower() else "",
                quality_flags=[
                    "schema_valid_source"
                    if stage_summary_source_priority in {"final_closure", "experiment_materials_handoff"}
                    else "degraded_source"
                ],
                limitations=[],
                fallback_origin=""
                if stage_summary_source_priority in {"final_closure", "experiment_materials_handoff"}
                else stage_summary_source_priority,
            )

    for row_index, row in enumerate(parameter_rows, start=1):
        parameter_name = _as_text(
            row.get("name", row.get("parameter", f"parameter_{row_index}"))
        )
        _append_evidence_item(
            evidence_items,
            evidence_lookup,
            evidence_id=f"parameter_{parameter_name}",
            evidence_type="parameter",
            source_priority=parameter_source_priority or "execution_fallback",
            source_pointer=f"{parameter_source_pointer}[{row_index - 1}]"
            if parameter_source_pointer.endswith("parameter_rows")
            else f"{parameter_source_pointer}.{parameter_name}",
            source_file=(
                "final_closure.json"
                if parameter_source_priority == "final_closure"
                else (
                    "experiment_materials_handoff.json"
                    if parameter_source_priority == "experiment_materials_handoff"
                    else copied_execution_artifacts.get("run_manifest_json", "paper_stage_v2/inputs/stage_request.json")
                )
            ),
            source_artifact_key=(
                "final_closure_json"
                if parameter_source_priority == "final_closure"
                else (
                    "experiment_materials_handoff_json"
                    if parameter_source_priority == "experiment_materials_handoff"
                    else "run_manifest_json"
                )
            ),
            copied_source_path=(
                "final_closure.json"
                if parameter_source_priority == "final_closure"
                else (
                    "experiment_materials_handoff.json"
                    if parameter_source_priority == "experiment_materials_handoff"
                    else copied_execution_artifacts.get("run_manifest_json", "")
                )
            ),
            payload=row,
            value=row.get("value", ""),
            quality_flags=[
                "schema_valid_source"
                if parameter_source_priority in {"final_closure", "experiment_materials_handoff"}
                else "execution_fallback"
            ],
            limitations=[],
            fallback_origin=""
            if parameter_source_priority in {"final_closure", "experiment_materials_handoff"}
            else "execution_parameters",
        )

    for row_index, row in enumerate(ablation_rows, start=1):
        component_name = _as_text(
            row.get("component", row.get("ablation_name", f"ablation_{row_index}"))
        )
        _append_evidence_item(
            evidence_items,
            evidence_lookup,
            evidence_id=f"ablation_{component_name}",
            evidence_type="ablation_row",
            source_priority=ablation_source_priority or "unknown",
            source_pointer=f"{ablation_source_pointer}[{row_index - 1}]"
            if ablation_source_pointer
            else f"ablation_rows[{row_index - 1}]",
            source_file=(
                "experiment_materials_handoff.json"
                if ablation_source_priority == "experiment_materials_handoff"
                else "final_closure.json"
            ),
            source_artifact_key=(
                "experiment_materials_handoff_json"
                if ablation_source_priority == "experiment_materials_handoff"
                else "final_closure_json"
            ),
            copied_source_path=(
                "experiment_materials_handoff.json"
                if ablation_source_priority == "experiment_materials_handoff"
                else "final_closure.json"
            ),
            payload=row,
            value=row,
            variant_tag=component_name,
            baseline_tag="baseline" if "baseline" in component_name.lower() else "",
            quality_flags=["schema_valid_source"],
            limitations=[],
        )

    quantitative_evidence_ids = [
        item["evidence_id"]
        for item in evidence_items
        if item["evidence_type"] in {"final_metric", "stage_metric", "ablation_row"}
    ]
    stage_context_evidence_ids = [
        item["evidence_id"]
        for item in evidence_items
        if item["evidence_type"] == "stage_summary_row"
    ]
    support_seed_ids = quantitative_evidence_ids[:6] or stage_context_evidence_ids[:6]

    claims: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []

    if hypothesis_payload:
        hypothesis_support_ids = support_seed_ids[:4]
        claims.append(
            {
                "claim_id": "claim_hypothesis_1",
                "claim_text": _as_text(hypothesis_payload.get("text", "")),
                "claim_type": "hypothesis",
                "scope": "paper_package",
                "confidence": _claim_confidence(
                    supporting_evidence_ids=hypothesis_support_ids,
                    evidence_lookup=evidence_lookup,
                ),
                "evidence_coverage": _claim_coverage(
                    supporting_evidence_ids=hypothesis_support_ids,
                    evidence_lookup=evidence_lookup,
                ),
                "provenance_state": _claim_provenance_state(
                    hypothesis_support_ids,
                    evidence_lookup,
                ),
                "supporting_evidence_ids": hypothesis_support_ids,
                "source_artifacts": _claim_source_artifacts(
                    hypothesis_support_ids,
                    evidence_lookup,
                ),
                "dependency_edges": [],
                "unresolved_gaps": [
                    gap for gap in gaps if gap in {"paper_facing_hypothesis_unavailable"}
                ],
            }
        )

    for index, finding in enumerate(key_findings, start=1):
        support_ids = support_seed_ids[:4]
        claim_id = f"claim_finding_{index}"
        dependency_edges: list[dict[str, Any]] = []
        if claims and claims[0]["claim_id"] == "claim_hypothesis_1":
            edge = {
                "edge_id": f"edge_finding_{index}_to_hypothesis",
                "relation": "evaluates",
                "target_claim_id": "claim_hypothesis_1",
            }
            dependency_edges.append(edge)
            edges.append(
                {
                    "edge_id": edge["edge_id"],
                    "from_claim_id": claim_id,
                    "to_claim_id": edge["target_claim_id"],
                    "relation": edge["relation"],
                }
            )
        claims.append(
            {
                "claim_id": claim_id,
                "claim_text": finding,
                "claim_type": "finding",
                "scope": "result_summary",
                "confidence": _claim_confidence(
                    supporting_evidence_ids=support_ids,
                    evidence_lookup=evidence_lookup,
                ),
                "evidence_coverage": _claim_coverage(
                    supporting_evidence_ids=support_ids,
                    evidence_lookup=evidence_lookup,
                ),
                "provenance_state": _claim_provenance_state(
                    support_ids,
                    evidence_lookup,
                ),
                "supporting_evidence_ids": support_ids,
                "source_artifacts": _claim_source_artifacts(
                    support_ids,
                    evidence_lookup,
                ),
                "dependency_edges": dependency_edges,
                "unresolved_gaps": list(gaps),
            }
        )

    if not claims and support_seed_ids:
        claims.append(
            {
                "claim_id": "claim_evidence_availability_1",
                "claim_text": "Execution artifacts were packaged for downstream paper-stage processing.",
                "claim_type": "evidence_availability",
                "scope": "package_integrity",
                "confidence": "low",
                "evidence_coverage": "partial",
                "provenance_state": _claim_provenance_state(
                    support_seed_ids[:4],
                    evidence_lookup,
                ),
                "supporting_evidence_ids": support_seed_ids[:4],
                "source_artifacts": _claim_source_artifacts(
                    support_seed_ids[:4],
                    evidence_lookup,
                ),
                "dependency_edges": [],
                "unresolved_gaps": list(gaps),
            }
        )

    claim_graph = {
        "schema_version": PAPER_PACKAGE_CLAIM_GRAPH_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "subflow_id": "evidence_packaging",
        "generated_at": utc_now_iso(),
        "experiment_id": _as_text(request_payload.get("experiment_id", "")),
        "claims": claims,
        "edges": edges,
    }

    paper_package_manifest = {
        "schema_version": PAPER_PACKAGE_MANIFEST_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "subflow_id": "evidence_packaging",
        "generated_at": utc_now_iso(),
        "experiment_id": _as_text(request_payload.get("experiment_id", "")),
        "goal": _as_text(request_payload.get("goal", "")),
        "domain": _as_text(request_payload.get("domain", "unknown"), default="unknown"),
        "objective_summary": {
            "final_objective_status": _as_text(
                final_objective_summary.get("final_objective_status", "")
            ),
            "recommended_next_action": _as_text(
                final_objective_summary.get("recommended_next_action", "")
            ),
        },
        "input_status": {
            "governance_freeze": _as_dict(frozen_governance.get("status", {})),
            "final_closure": final_closure_status,
            "experiment_materials_handoff": materials_handoff_status,
            "execution_fallback": {
                "available": bool(execution_stage or execution_artifacts),
                "metrics_available": bool(final_metrics),
                "dataset_manifest_available": bool(dataset_manifest_payload),
                "run_manifest_available": bool(run_manifest_payload),
            },
        },
        "gaps": gaps,
        "copied_artifact_inventory": copied_artifact_inventory,
        "canonical_outputs": {
            "paper_package_manifest_json": "paper_package_manifest.json",
            "paper_package_registry_json": "paper_package_registry.json",
            "paper_package_claim_graph_json": "paper_package_claim_graph.json",
        },
        "legacy_aliases": {
            "claim_graph.json": "paper_package_claim_graph.json",
        },
        "reference_style_hints": {
            "reference_dir_present": _reference_style_hints(
                Path(paths["repo_root"])
            ).get("reference_dir_present", False),
            "reference_files": [
                _as_text(item.get("file_name", ""))
                for item in _as_list(
                    _as_dict(
                        frozen_governance.get("reference_exemplar_profile", {})
                    ).get("selected_exemplars", [])
                )
                if _as_text(_as_dict(item).get("file_name", ""))
            ][:12],
            "reference_profile_mode": _as_text(
                _as_dict(frozen_governance.get("reference_exemplar_profile", {})).get(
                    "profile_mode",
                    "",
                )
            ),
        },
        "citation_candidate_metadata_pool": citation_candidate_metadata_pool,
        "subflow_summary": {
            "evidence_item_count": len(evidence_items),
            "claim_count": len(claims),
            "copied_artifact_count": sum(
                1 for entry in copied_artifact_inventory if entry.get("copied")
            ),
            "has_paper_facing_hypothesis": bool(hypothesis_payload),
            "citation_candidate_metadata_count": len(citation_candidate_metadata_pool),
        },
        "source_hashes": _as_dict(input_snapshot_payload.get("hashes", {})),
        "input_summary": {
            "final_closure_schema_version": _as_text(
                input_summary_payload.get("final_closure_schema_version", "")
            ),
            "experiment_materials_handoff_schema_version": _as_text(
                input_summary_payload.get(
                    "experiment_materials_handoff_schema_version",
                    "",
                )
            ),
            "stage_names": _as_list(input_summary_payload.get("stage_names", [])),
            "key_findings_preview": _as_list(
                input_summary_payload.get("key_findings_preview", [])
            ),
        },
    }

    registry = {
        "schema_version": PAPER_PACKAGE_REGISTRY_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "subflow_id": "evidence_packaging",
        "generated_at": utc_now_iso(),
        "experiment_id": _as_text(request_payload.get("experiment_id", "")),
        "paper_facing_hypothesis": hypothesis_payload,
        "final_result_summary": final_result_summary,
        "dataset_manifest_summary": dataset_manifest_payload,
        "run_manifest_summary": run_manifest_payload,
        "evidence_items": evidence_items,
        "artifact_inventory": copied_artifact_inventory,
        "citation_candidate_metadata_pool": citation_candidate_metadata_pool,
        "gaps": gaps,
    }
    frozen_output_payloads = {
        "paper_package_manifest_json": paper_package_manifest,
        "paper_package_registry_json": registry,
        "paper_package_claim_graph_json": claim_graph,
        "claim_graph_json": claim_graph,
        "implementation_formula_inventory_json": implementation_formula_inventory,
    }

    bundle_payload = {
        "schema_version": PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "subflow_id": "evidence_packaging",
        "display_name": "packaging / structured evidence preparation",
        "bundle_path": str(paths["evidence_packaging_bundle_path"]),
        "status_file": str(paths["subflows_path"]),
        "implemented": True,
        "input_dependencies": [
            "governance_bundle.json",
            "submission_readiness_contract.json",
            "reference_exemplar_profile.json",
            "paper_stage_policy.json",
            "venue_profile.json",
            "stage_request.json",
            "stage_input_snapshot.json",
            "final_closure.json",
            "experiment_materials_handoff.json",
        ],
        "expected_outputs": _evidence_packaging_expected_outputs(),
        "materialized_outputs": _evidence_packaging_materialized_outputs(paths),
        "frozen_output_sha256": {
            key: _sha256_payload(payload)
            for key, payload in frozen_output_payloads.items()
        },
        "governance_bundle_json": str(paths["governance_bundle_path"]),
        "governance_frozen_output_sha256": _as_dict(
            governance_bundle_payload.get("frozen_output_sha256", {})
        ),
        "governance_input_paths": _as_dict(
            frozen_governance.get("governance_input_paths", {})
        ),
        "governance_summary": _as_dict(frozen_governance.get("governance_summary", {})),
        "copied_artifacts_dir": str(paths["copied_artifacts_dir"]),
        "copied_artifact_count": sum(
            1 for entry in copied_artifact_inventory if entry.get("copied")
        ),
        "gap_count": len(gaps),
        "governance_status": _as_dict(frozen_governance.get("status", {})),
        "notes": [
            "Canonical paper package evidence contract is materialized.",
            "This bundle freezes the evidence-packaging boundary for downstream plotting, writeup, review, compile, and publish subflows.",
        ],
    }
    copy_contract_failures = [
        entry["inventory_id"]
        for entry in copied_artifact_inventory
        if entry.get("required_for_copy_contract", True) and not entry.get("copied")
    ]
    copy_contract_satisfied = len(copy_contract_failures) == 0
    bundle_payload["copy_contract_satisfied"] = copy_contract_satisfied
    bundle_payload["copy_contract_failures"] = copy_contract_failures

    output_files = [
        str(paths[path_key])
        for _bundle_key, path_key in _EVIDENCE_PACKAGING_OUTPUT_SPECS
    ]

    return {
        "paper_package_manifest": paper_package_manifest,
        "paper_package_registry": registry,
        "paper_package_claim_graph": claim_graph,
        "claim_graph_mirror": deepcopy(claim_graph),
        "implementation_formula_inventory": implementation_formula_inventory,
        "bundle_payload": bundle_payload,
        "output_files": output_files,
        "copied_artifact_inventory": copied_artifact_inventory,
        "copy_contract_satisfied": copy_contract_satisfied,
        "copy_contract_failures": copy_contract_failures,
    }
