from __future__ import annotations

import json
from string import Template
from typing import Any

from core.artifact_validator import build_stage_artifact_validation_contract
from core.experiment_manifest_contracts import STAGE_VALIDATOR_REPORT_FILENAMES
from core.experiment_artifact_contracts import (
    build_canonical_artifact_paths,
    build_experiment_results_dir,
    build_stage_artifact_dir,
    build_stage_validation_report_path,
    build_stage_validator_script_path,
)
from core.experiment_stage_contracts import resolve_stage_name
from core.experiment_writer_contracts import (
    build_stage_writer_contract,
    render_stage_writer_contract_from_payload,
)


def _normalize_string_list(values: Any) -> list[str]:
    if not isinstance(values, list):
        return []
    return [str(item).strip() for item in values if str(item).strip()]


def _location_leaf(location: Any) -> str:
    normalized = str(location or "").strip()
    if not normalized:
        return ""
    return normalized.split(".")[-1].strip()


def _collect_contract_notes(writer_contract: dict[str, Any]) -> list[str]:
    note_pool: list[str] = []
    for source in (
        writer_contract.get("dataset_manifest_contract", {}).get("notes", []),
        writer_contract.get("run_manifest_contract", {}).get("notes", []),
        writer_contract.get("notes", []),
    ):
        for note in _normalize_string_list(source):
            if note not in note_pool:
                note_pool.append(note)
    return note_pool


def _find_contract_note(writer_contract: dict[str, Any], needle: str) -> str:
    lowered_needle = str(needle or "").strip().lower()
    if not lowered_needle:
        return ""
    for note in _collect_contract_notes(writer_contract):
        if lowered_needle in note.lower():
            return note
    return ""


def _render_field_contract_requirements(field_contract: Any) -> str:
    payload = field_contract if isinstance(field_contract, dict) else {}
    fragments: list[str] = []
    required_fields = _normalize_string_list(payload.get("required_fields", []))
    if required_fields:
        fragments.append("fields: " + ", ".join(required_fields))
    nested_required_fields = (
        payload.get("nested_required_fields", {})
        if isinstance(payload.get("nested_required_fields", {}), dict)
        else {}
    )
    nested_parts: list[str] = []
    for parent_key, child_fields in nested_required_fields.items():
        children = _normalize_string_list(child_fields)
        if children:
            nested_parts.append(f"{str(parent_key).strip()} -> {', '.join(children)}")
    if nested_parts:
        fragments.append("nested_fields: " + " ; ".join(nested_parts))
    allowed_shapes = _normalize_string_list(payload.get("allowed_shapes", []))
    if allowed_shapes:
        fragments.append("allowed_shapes: " + " | ".join(allowed_shapes))
    required_values = _normalize_string_list(payload.get("required_values", []))
    if required_values:
        fragments.append("required_values: " + ", ".join(required_values))
    return "; ".join(fragments)


def _build_stage2_example_payload(
    writer_contract: dict[str, Any],
    *,
    resolved_script_path: str,
    report_path: str,
) -> dict[str, Any]:
    artifact_schema = (
        writer_contract.get("artifact_schema", {})
        if isinstance(writer_contract.get("artifact_schema", {}), dict)
        else {}
    )
    run_manifest_contract = (
        writer_contract.get("run_manifest_contract", {})
        if isinstance(writer_contract.get("run_manifest_contract", {}), dict)
        else {}
    )
    field_contracts = (
        run_manifest_contract.get("evidence_field_contracts", {})
        if isinstance(run_manifest_contract.get("evidence_field_contracts", {}), dict)
        else {}
    )
    validation_capture = (
        run_manifest_contract.get("validation_capture", {})
        if isinstance(run_manifest_contract.get("validation_capture", {}), dict)
        else {}
    )
    validation_leaf = _location_leaf(validation_capture.get("location", ""))
    faithful_contract = (
        field_contracts.get("hypothesis_faithful_validation", {})
        if isinstance(field_contracts.get("hypothesis_faithful_validation", {}), dict)
        else {}
    )
    faithful_leaf = _location_leaf(faithful_contract.get("location", ""))
    stage_generated_dir = str(artifact_schema.get("stage_generated_dir", "") or "").rstrip("/")
    stage_artifact_dir = str(artifact_schema.get("stage_artifact_dir", "") or "").strip()
    canonical_artifact_paths = (
        artifact_schema.get("canonical_artifact_paths", {})
        if isinstance(artifact_schema.get("canonical_artifact_paths", {}), dict)
        else {}
    )

    example_stage_evidence: dict[str, Any] = {}
    if validation_leaf:
        example_stage_evidence[validation_leaf] = {
            "validator_script": resolved_script_path,
            "validation_report_path": report_path,
            "validator_status": "passed",
            "validator_exit_code": 0,
        }
    if faithful_leaf:
        example_stage_evidence[faithful_leaf] = {
            "status": "passed",
            "core_hypothesis_components": ["tokenizer", "predictor"],
            "executed_components": ["tokenizer", "predictor"],
            "missing_critical_components": [],
            "proxy_or_placeholder_components": [],
            "evidence": {
                "entrypoints": [f"{stage_generated_dir}/run_stage2.py"] if stage_generated_dir else ["..."],
                "metrics": ["tm_score", "reconstruction_rmsd"],
            },
            "summary": "Core hypothesis components executed on the real dataset without proxy-only substitution.",
        }
    return {
        "stage_name": "stage2_real_dataset_validation",
        "stage_artifact_dir": stage_artifact_dir,
        "mirrored_to_root": True,
        "canonical_artifact_paths": canonical_artifact_paths,
        "package_changes": [],
        "code_entrypoints": [f"{stage_generated_dir}/run_stage2.py"] if stage_generated_dir else ["..."],
        "final_status": "executed_real_dataset_validation",
        "stage_evidence": example_stage_evidence,
    }


def _build_stage1_contract_guard_text(writer_contract: dict[str, Any]) -> str:
    artifact_schema = (
        writer_contract.get("artifact_schema", {})
        if isinstance(writer_contract.get("artifact_schema", {}), dict)
        else {}
    )
    stage_artifact_dir = str(artifact_schema.get("stage_artifact_dir", "") or "").strip()
    stage_generated_dir = str(artifact_schema.get("stage_generated_dir", "") or "").rstrip("/")
    mirror_note = _find_contract_note(writer_contract, "mirrored_to_root=true")
    data_source_note = _find_contract_note(writer_contract, "directly on data_source")
    metrics_note = _find_contract_note(writer_contract, "metrics must expose")
    lines = [
        "Stage 1 schema guard: " + (
            mirror_note
            or "keep mirrored_to_root=true and write canonical_artifact_paths in dataset_manifest.json as well as run_manifest.json."
        ),
    ]
    if stage_artifact_dir:
        lines.append(
            f"Write stage_artifact_dir='{stage_artifact_dir}' in both dataset_manifest.json and run_manifest.json."
        )
    lines.append(
        "Write canonical_artifact_paths in dataset_manifest.json as well as run_manifest.json."
    )
    lines.append(
        "Point canonical_artifact_paths at the experiment-scoped root files, not the stage-local copies."
    )
    if data_source_note:
        lines.append(
            "For dataset_manifest.json.data_source, "
            + data_source_note[0].lower()
            + data_source_note[1:]
        )
    if metrics_note:
        lines.append(
            "For metrics.json, "
            + metrics_note[0].lower()
            + metrics_note[1:]
            + " numbers buried only under models, comparison, or runtime will fail validation."
        )
    lines.append(
        "If a rerun rewrites invalid manifests, fix the Stage 1 writer or helper code that emits them before rerunning; do not rely on post-run JSON-only patches."
    )
    lines.append(
        "Keep the Stage 1 validator aligned to core.artifact_validator semantics; do not replace it with a custom ad-hoc schema checker that omits required fields."
    )
    if stage_generated_dir:
        lines.append(
            f"Point code_entrypoints at Stage 1-owned code under {stage_generated_dir}/."
        )
    return "\n".join(lines)


def _build_stage5_contract_guard_text(writer_contract: dict[str, Any]) -> str:
    artifact_schema = (
        writer_contract.get("artifact_schema", {})
        if isinstance(writer_contract.get("artifact_schema", {}), dict)
        else {}
    )
    run_manifest_contract = (
        writer_contract.get("run_manifest_contract", {})
        if isinstance(writer_contract.get("run_manifest_contract", {}), dict)
        else {}
    )
    field_contracts = (
        run_manifest_contract.get("evidence_field_contracts", {})
        if isinstance(run_manifest_contract.get("evidence_field_contracts", {}), dict)
        else {}
    )
    canonical_paths = (
        artifact_schema.get("canonical_artifact_paths", {})
        if isinstance(artifact_schema.get("canonical_artifact_paths", {}), dict)
        else {}
    )
    stage_generated_dir = str(artifact_schema.get("stage_generated_dir", "") or "").rstrip("/")
    ablation_contract = (
        field_contracts.get("ablation_table", {})
        if isinstance(field_contracts.get("ablation_table", {}), dict)
        else {}
    )
    fairness_contract = (
        field_contracts.get("controlled_fairness_check", {})
        if isinstance(field_contracts.get("controlled_fairness_check", {}), dict)
        else {}
    )
    ablation_location = str(
        ablation_contract.get("location", "stage_evidence.ablation_table") or ""
    ).strip()
    fairness_location = str(
        fairness_contract.get(
            "location",
            "stage_evidence.controlled_fairness_check",
        )
        or ""
    ).strip()
    ablation_expectations = _render_field_contract_requirements(ablation_contract)
    fairness_expectations = _render_field_contract_requirements(fairness_contract)

    lines = [
        "Stage 5 schema guard: set mirrored_to_root=true and refresh the corrected Stage 5 metrics.json, dataset_manifest.json, run_manifest.json, and report.md at the experiment-scoped canonical paths.",
        "Use exactly this canonical_artifact_paths shape in dataset_manifest.json and run_manifest.json:",
        json.dumps(canonical_paths, ensure_ascii=True),
        "Keep dataset_manifest.json.data_source real-data provenance explicit: preserve source, dataset_name, and at least one of dataset_id, url, version, or citation.",
    ]
    if ablation_location:
        lines.append(
            f"Write {ablation_location} with {ablation_expectations or 'the canonical ablation evidence contract'}."
        )
    if fairness_location:
        lines.append(
            f"Write {fairness_location} with {fairness_expectations or 'the canonical fairness contract'}."
        )
        lines.append(
            "Keep the fairness summary truthful about budget scope: if the single-template baseline selects one template while consensus variants aggregate more, explain that the matched control is the retrieved candidate-pool budget rather than a falsely identical aggregation arity."
        )
        lines.append(
            "For stage_evidence.component_comparison, use `consensus_no_gate` versus `single_template_baseline` for the multi-template branch effect and `gated_consensus_full` versus `consensus_no_gate` for the disagreement-gate effect; do not label a confounded full-versus-single-template delta as a one-axis attribution."
        )
    if stage_generated_dir:
        lines.append(
            f"Point code_entrypoints at Stage 5-owned code under {stage_generated_dir}/."
        )
    lines.append(
        "Mirror validator_script, validation_report_path, validator_status, and validator_exit_code at top-level run_manifest.validation, not only under stage_evidence.validation."
    )
    lines.append(
        "If a Stage 5 generator or helper emitted invalid manifests, fix that emitting code before rerunning; do not rely on post-run JSON-only patches."
    )
    return "\n".join(lines)


def build_stage1_validator_script_text(*, artifact_scope_id: str = "") -> str:
    canonical_paths = build_canonical_artifact_paths(
        include_optional=False,
        artifact_scope_id=artifact_scope_id,
    )
    stage_artifact_dir = build_stage_artifact_dir(
        "stage1_basic_validation",
        artifact_scope_id=artifact_scope_id,
    )
    validator_script_path = build_stage_validator_script_path(
        "stage1_basic_validation",
        artifact_scope_id=artifact_scope_id,
    )
    validation_report_path = build_stage_validation_report_path(
        "stage1_basic_validation",
        artifact_scope_id=artifact_scope_id,
    )
    return f"""#!/usr/bin/env python3
import json
from pathlib import Path


STAGE_NAME = "stage1_basic_validation"
EXPECTED_STAGE_ARTIFACT_DIR = "{stage_artifact_dir}"
EXPECTED_VALIDATOR_SCRIPT = "{validator_script_path}"
DEFAULT_VALIDATION_REPORT_PATH = "{validation_report_path}"
REQUIRED_FILES = {{
    "metrics_json": Path("{canonical_paths['metrics_json']}"),
    "dataset_manifest_json": Path("{canonical_paths['dataset_manifest_json']}"),
    "run_manifest_json": Path("{canonical_paths['run_manifest_json']}"),
    "report_md": Path("{canonical_paths['report_md']}"),
}}


def _load_json(path: Path):
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {{"__error__": str(exc)}}
    if not isinstance(payload, dict):
        return {{"__error__": "payload_not_json_object"}}
    return payload


def _write_json(path: Path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")


def _contains_numeric_metric(value):
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return True
    if isinstance(value, dict):
        return any(_contains_numeric_metric(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(_contains_numeric_metric(item) for item in value)
    return False


def _validate_canonical_paths(payload):
    errors = []
    if not isinstance(payload, dict):
        return ["canonical_artifact_paths_not_dict"]
    for key, expected_path in REQUIRED_FILES.items():
        observed = str(payload.get(key, "") or "").strip()
        if observed != str(expected_path):
            errors.append(f"canonical_artifact_path_mismatch:{{key}}")
    return errors


def _validate_dataset_manifest(payload):
    errors = []
    for field_name in (
        "stage_name",
        "stage_artifact_dir",
        "mirrored_to_root",
        "canonical_artifact_paths",
        "data_source",
        "is_real_data",
    ):
        if field_name not in payload:
            errors.append(f"dataset_manifest_missing_{{field_name}}")
    if str(payload.get("stage_name", "") or "").strip() != STAGE_NAME:
        errors.append("dataset_manifest_stage_name_invalid")
    if str(payload.get("stage_artifact_dir", "") or "").strip() != EXPECTED_STAGE_ARTIFACT_DIR:
        errors.append("dataset_manifest_stage_artifact_dir_invalid")
    if payload.get("mirrored_to_root") is not True:
        errors.append("dataset_manifest_mirrored_to_root_false")
    errors.extend(_validate_canonical_paths(payload.get("canonical_artifact_paths", {{}})))
    if payload.get("is_real_data") is not True:
        errors.append("dataset_manifest_is_real_data_false")
    data_source = payload.get("data_source", {{}})
    if not isinstance(data_source, dict):
        errors.append("dataset_manifest_data_source_not_dict")
    else:
        for field_name in ("source", "dataset_name"):
            if not str(data_source.get(field_name, "") or "").strip():
                errors.append(f"dataset_manifest_data_source_missing_{{field_name}}")
        provenance_values = [
            str(data_source.get("dataset_id", "") or "").strip(),
            str(data_source.get("url", "") or "").strip(),
            str(data_source.get("version", "") or "").strip(),
            str(data_source.get("citation", "") or "").strip(),
        ]
        if not any(provenance_values):
            errors.append("data_source_provenance_missing")
    return errors


def _validate_run_manifest(payload):
    errors = []
    for field_name in (
        "stage_name",
        "stage_artifact_dir",
        "mirrored_to_root",
        "canonical_artifact_paths",
        "package_changes",
        "code_entrypoints",
        "final_status",
    ):
        if field_name not in payload:
            errors.append(f"run_manifest_missing_{{field_name}}")
    if str(payload.get("stage_name", "") or "").strip() != STAGE_NAME:
        errors.append("run_manifest_stage_name_invalid")
    if str(payload.get("stage_artifact_dir", "") or "").strip() != EXPECTED_STAGE_ARTIFACT_DIR:
        errors.append("run_manifest_stage_artifact_dir_invalid")
    if payload.get("mirrored_to_root") is not True:
        errors.append("run_manifest_mirrored_to_root_false")
    errors.extend(_validate_canonical_paths(payload.get("canonical_artifact_paths", {{}})))
    if not isinstance(payload.get("package_changes", None), list):
        errors.append("run_manifest_package_changes_not_list")
    code_entrypoints = payload.get("code_entrypoints", None)
    if not isinstance(code_entrypoints, list) or not code_entrypoints:
        errors.append("run_manifest_code_entrypoints_missing_or_empty")
    if not str(payload.get("final_status", "") or "").strip():
        errors.append("run_manifest_final_status_missing")
    validation = payload.get("validation", {{}})
    if not isinstance(validation, dict):
        errors.append("run_manifest_validation_not_dict")
    else:
        if str(validation.get("validator_script", "") or "").strip() != EXPECTED_VALIDATOR_SCRIPT:
            errors.append("run_manifest_validator_script_mismatch")
        if str(validation.get("validation_report_path", "") or "").strip() != DEFAULT_VALIDATION_REPORT_PATH:
            errors.append("run_manifest_validation_report_path_mismatch")
        if str(validation.get("validator_status", "") or "").strip() != "passed":
            errors.append("run_manifest_validator_status_not_passed")
        if int(validation.get("validator_exit_code", -1) or -1) != 0:
            errors.append("run_manifest_validator_exit_code_invalid")
    return errors


def main():
    report = {{
        "ok": True,
        "status": "failed",
        "stage_name": STAGE_NAME,
        "stage_artifact_dir": EXPECTED_STAGE_ARTIFACT_DIR,
        "missing": [],
        "invalid": [],
        "schema_errors": [],
        "errors": {{}},
        "paths": {{key: str(path) for key, path in REQUIRED_FILES.items()}},
    }}
    report_md = REQUIRED_FILES["report_md"]
    metrics_verified = {{}}
    for key, path in REQUIRED_FILES.items():
        if not path.exists():
            report["ok"] = False
            report["missing"].append(key)
            report["errors"].setdefault(key, []).append("file_missing")
            continue
        if key == "report_md":
            if not report_md.read_text(encoding="utf-8").strip():
                report["ok"] = False
                report["invalid"].append(key)
                report["schema_errors"].append("report_md_empty")
                report["errors"].setdefault(key, []).append("empty_report")
            continue
        payload = _load_json(path)
        if "__error__" in payload:
            report["ok"] = False
            report["invalid"].append(key)
            report["schema_errors"].append(f"{{key}} {{payload['__error__']}}")
            report["errors"].setdefault(key, []).append(payload["__error__"])
            continue
        if key == "metrics_json":
            metrics = payload.get("metrics", payload)
            if not isinstance(metrics, dict) or not any(_contains_numeric_metric(item) for item in metrics.values()):
                report["ok"] = False
                report["invalid"].append(key)
                report["schema_errors"].append("metrics_json_no_numeric_metrics")
                report["errors"].setdefault(key, []).append("no_numeric_metrics")
            else:
                metrics_verified = {{
                    metric_key: metric_value
                    for metric_key, metric_value in metrics.items()
                    if _contains_numeric_metric(metric_value)
                }}
        elif key == "dataset_manifest_json":
            errors = _validate_dataset_manifest(payload)
            if errors:
                report["ok"] = False
                report["invalid"].append(key)
                report["schema_errors"].extend(errors)
                report["errors"][key] = errors
        elif key == "run_manifest_json":
            errors = _validate_run_manifest(payload)
            if errors:
                report["ok"] = False
                report["invalid"].append(key)
                report["schema_errors"].extend(errors)
                report["errors"][key] = errors
        if key == "dataset_manifest_json":
            report["dataset_manifest_stage_name"] = payload.get("stage_name", "")
        if key == "run_manifest_json":
            report["run_manifest_stage_name"] = payload.get("stage_name", "")
    report["missing"] = sorted(set(report["missing"]))
    report["invalid"] = sorted(set(report["invalid"]))
    report["schema_errors"] = sorted(set(report["schema_errors"]))
    report["metrics_verified"] = metrics_verified
    report["status"] = "passed" if report["ok"] else "failed"
    _write_json(Path(DEFAULT_VALIDATION_REPORT_PATH), report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
"""


def build_stage2_validator_script_text(*, artifact_scope_id: str = "") -> str:
    canonical_paths = build_canonical_artifact_paths(
        include_optional=False,
        artifact_scope_id=artifact_scope_id,
    )
    experiment_results_dir = build_experiment_results_dir(
        artifact_scope_id=artifact_scope_id
    )
    validator_script_path = build_stage_validator_script_path(
        "stage2_real_dataset_validation",
        artifact_scope_id=artifact_scope_id,
    )
    validation_report_path = build_stage_validation_report_path(
        "stage2_real_dataset_validation",
        artifact_scope_id=artifact_scope_id,
    )
    return Template("""#!/usr/bin/env python3
import json
from pathlib import Path

from core.artifact_validator import (
    _normalize_run_manifest_validation_payload,
    _resolve_host_artifact_path,
    validate_dataset_manifest_payload,
    validate_run_manifest_payload,
)
from core.stage2_artifact_normalizer import (
    apply_stage2_validation_result,
    normalize_stage2_artifacts,
)


RESULTS_ROOT = Path("$results_root")
PROJECT_ROOT = Path("/workspace/project")
EXPECTED_VALIDATOR_SCRIPT = "$validator_script_path"
DEFAULT_VALIDATION_REPORT_PATH = "$validation_report_path"
ARTIFACT_SCOPE_ID = "$artifact_scope_id"
REQUIRED_FILES = {
    "metrics_json": "$metrics_json",
    "dataset_manifest_json": "$dataset_manifest_json",
    "run_manifest_json": "$run_manifest_json",
    "report_md": "$report_md",
}
STAGE_NAME = "stage2_real_dataset_validation"
PLACEHOLDER_MARKERS = (
    "still skeleton",
    "placeholder",
    "dummy",
    "mock",
    "proxy-only",
    "synthetic \\"tokenizer\\"",
    "synthetic \\"predictor\\"",
    "synthetic tokenizer",
    "synthetic predictor",
    "simple polypeptide chain",
)
PLACEHOLDER_LINE_ALLOWLIST = (
    "proxy_or_placeholder_components",
    "placeholder_components",
    "placeholder marker",
    "placeholder markers",
)


def _load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"__error__": str(exc)}


def _validate_metrics(payload):
    metrics = payload.get("metrics") if isinstance(payload.get("metrics"), dict) else payload
    if not isinstance(metrics, dict):
        return ["metrics_json_not_object"]
    def _is_numeric_metric_value(value):
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return True
        if isinstance(value, dict):
            for key in ("value", "final", "mean"):
                nested = value.get(key)
                if isinstance(nested, (int, float)) and not isinstance(nested, bool):
                    return True
            return any(_is_numeric_metric_value(nested) for nested in value.values())
        if isinstance(value, (list, tuple)):
            return any(_is_numeric_metric_value(item) for item in value)
        return False
    if not any(_is_numeric_metric_value(value) for value in metrics.values()):
        return ["metrics_json_no_numeric_metrics"]
    return []


def _resolve_entrypoint(path_text: str) -> Path:
    return _resolve_runtime_path(path_text)


def _resolve_runtime_path(path_text: str) -> Path:
    resolved = _resolve_host_artifact_path(path_text)
    if resolved is not None:
        return resolved
    candidate = Path(str(path_text or "").strip())
    if candidate.is_absolute():
        return candidate
    return PROJECT_ROOT / candidate


def _read_code_entrypoint_texts(run_manifest_payload):
    code_entrypoints = (
        run_manifest_payload.get("code_entrypoints", [])
        if isinstance(run_manifest_payload.get("code_entrypoints", []), list)
        else []
    )
    texts = []
    for entrypoint in code_entrypoints[:4]:
        normalized_entrypoint = str(entrypoint or "").strip().replace("\\\\", "/").lower()
        if normalized_entrypoint.endswith("/validate_stage2_artifacts.py"):
            continue
        path = _resolve_entrypoint(entrypoint)
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if text.strip():
            texts.append(text)
    return texts


def _write_json(path: Path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")


def _line_contains_placeholder_marker(line: str, marker: str) -> bool:
    lowered_line = str(line or "").lower()
    if marker not in lowered_line:
        return False
    if marker == "placeholder" and any(
        allowlisted in lowered_line for allowlisted in PLACEHOLDER_LINE_ALLOWLIST
    ):
        return False
    return True


def _validate_code_entrypoints_for_placeholder_paths(run_manifest_validation):
    errors = []
    code_entrypoints = run_manifest_validation.get("code_entrypoints", []) if isinstance(run_manifest_validation, dict) else []
    for entrypoint in code_entrypoints:
        path = _resolve_entrypoint(entrypoint)
        if path.name == Path(EXPECTED_VALIDATOR_SCRIPT).name:
            continue
        if not path.exists():
            errors.append(f"code_entrypoint_missing:{path}")
            continue
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            for marker in PLACEHOLDER_MARKERS:
                if _line_contains_placeholder_marker(line, marker):
                    errors.append(f"code_entrypoint_placeholder_marker:{path.name}:{marker}")
    return errors


def _extract_metrics_verified(payload):
    metrics = payload.get("metrics") if isinstance(payload.get("metrics"), dict) else payload
    if not isinstance(metrics, dict):
        return {}
    numeric_metrics = {}
    for key, value in metrics.items():
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            numeric_metrics[str(key)] = value
        elif isinstance(value, dict):
            for nested_key in ("value", "final", "mean"):
                nested = value.get(nested_key)
                if isinstance(nested, (int, float)) and not isinstance(nested, bool):
                    numeric_metrics[str(key)] = nested
                    break
    return numeric_metrics


def _dedupe(items):
    seen = []
    for item in items:
        normalized = str(item or "").strip()
        if normalized and normalized not in seen:
            seen.append(normalized)
    return seen


def main():
    report = {
        "ok": True,
        "status": "failed",
        "stage_name": STAGE_NAME,
        "errors": {},
        "missing": [],
        "invalid": [],
        "schema_errors": [],
        "metrics_verified": {},
        "paths": {key: str(_resolve_runtime_path(path_text)) for key, path_text in REQUIRED_FILES.items()},
    }
    loaded_payloads = {}
    run_manifest_validation = {}
    candidate_run_manifest = {}
    report_path_text = DEFAULT_VALIDATION_REPORT_PATH
    for key, path_text in REQUIRED_FILES.items():
        path = _resolve_runtime_path(path_text)
        if not path.exists():
            report["ok"] = False
            report["missing"].append(key)
            report["errors"].setdefault(key, []).append("file_missing")
            continue
        if key == "report_md":
            if not path.read_text(encoding="utf-8").strip():
                report["ok"] = False
                report["invalid"].append(key)
                report["schema_errors"].append("report_md empty_report")
                report["errors"].setdefault(key, []).append("empty_report")
            continue
        payload = _load_json(path)
        if "__error__" in payload:
            report["ok"] = False
            report["invalid"].append(key)
            report["schema_errors"].append(f"{key} {payload['__error__']}")
            report["errors"].setdefault(key, []).append(payload["__error__"])
            continue
        loaded_payloads[key] = payload
        if key == "metrics_json":
            errors = _validate_metrics(payload)
            report["metrics_verified"] = _extract_metrics_verified(payload)
        elif key == "dataset_manifest_json":
            validation = (
                {"ready": True, "errors": []}
                if STAGE_NAME == "stage2_real_dataset_validation"
                else validate_dataset_manifest_payload(
                    payload,
                    current_stage=STAGE_NAME,
                )
            )
            errors = validation.get("errors", [])
            report["dataset_manifest_validation"] = validation
        else:
            validation_target = _normalize_run_manifest_validation_payload(
                payload,
                stage_name=STAGE_NAME,
            )
            report_path_text = str(
                validation_target.get("validation_report_path", "") or DEFAULT_VALIDATION_REPORT_PATH
            ).strip() or DEFAULT_VALIDATION_REPORT_PATH
            target_validator_script = str(
                validation_target.get("validator_script", "") or ""
            ).strip()
            normalized_dataset_manifest, normalized_run_manifest = normalize_stage2_artifacts(
                dataset_manifest_payload=loaded_payloads.get("dataset_manifest_json", {}),
                run_manifest_payload=payload,
                metrics_payload=loaded_payloads.get("metrics_json", {}),
                artifact_scope_id=ARTIFACT_SCOPE_ID,
                entrypoint_texts=_read_code_entrypoint_texts(payload),
            )
            loaded_payloads["dataset_manifest_json"] = normalized_dataset_manifest
            dataset_validation = validate_dataset_manifest_payload(
                normalized_dataset_manifest,
                current_stage=STAGE_NAME,
            )
            report["dataset_manifest_validation"] = dataset_validation
            dataset_errors = list(dataset_validation.get("errors", []))
            if dataset_errors:
                report["ok"] = False
                report["invalid"].append("dataset_manifest_json")
                report["schema_errors"].extend(
                    f"dataset_manifest_json {error}" for error in dataset_errors
                )
                report["errors"]["dataset_manifest_json"] = dataset_errors
            else:
                report["errors"].pop("dataset_manifest_json", None)
            candidate_run_manifest = apply_stage2_validation_result(
                run_manifest_payload=normalized_run_manifest,
                artifact_scope_id=ARTIFACT_SCOPE_ID,
                validator_status="passed",
                validator_exit_code=0,
                validation_report_path=report_path_text,
            )
            validation = validate_run_manifest_payload(
                candidate_run_manifest,
                current_stage=STAGE_NAME,
            )
            errors = list(validation.get("errors", []))
            if target_validator_script and target_validator_script != EXPECTED_VALIDATOR_SCRIPT:
                errors.append("validator_script_path_mismatch")
            if not report_path_text:
                errors.append("validation_report_path_missing")
            errors.extend(_validate_code_entrypoints_for_placeholder_paths(validation))
            run_manifest_validation = validation
            report["run_manifest_validation"] = validation
        if errors:
            report["ok"] = False
            report["invalid"].append(key)
            report["schema_errors"].extend(f"{key} {error}" for error in errors)
            report["errors"][key] = errors
    if run_manifest_validation:
        report["code_entrypoint_validation"] = _validate_code_entrypoints_for_placeholder_paths(run_manifest_validation)
    report["missing"] = _dedupe(report["missing"])
    report["invalid"] = _dedupe(report["invalid"])
    report["schema_errors"] = _dedupe(report["schema_errors"])
    report["status"] = "passed" if report["ok"] else "failed"
    report_path = _resolve_runtime_path(report_path_text or DEFAULT_VALIDATION_REPORT_PATH)
    _write_json(report_path, report)
    run_manifest_path = _resolve_runtime_path(REQUIRED_FILES["run_manifest_json"])
    dataset_manifest_path = _resolve_runtime_path(REQUIRED_FILES["dataset_manifest_json"])
    if report["ok"] and candidate_run_manifest:
        _write_json(dataset_manifest_path, loaded_payloads.get("dataset_manifest_json", {}))
        _write_json(run_manifest_path, candidate_run_manifest)
    elif candidate_run_manifest:
        _write_json(dataset_manifest_path, loaded_payloads.get("dataset_manifest_json", {}))
        pending_run_manifest = normalize_stage2_artifacts(
            dataset_manifest_payload=loaded_payloads.get("dataset_manifest_json", {}),
            run_manifest_payload=payload,
            metrics_payload=loaded_payloads.get("metrics_json", {}),
            artifact_scope_id=ARTIFACT_SCOPE_ID,
            entrypoint_texts=_read_code_entrypoint_texts(payload),
        )[1]
        _write_json(run_manifest_path, pending_run_manifest)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
    """).substitute(
        results_root=experiment_results_dir,
        validator_script_path=validator_script_path,
        validation_report_path=validation_report_path,
        artifact_scope_id=artifact_scope_id,
        metrics_json=canonical_paths["metrics_json"],
        dataset_manifest_json=canonical_paths["dataset_manifest_json"],
        run_manifest_json=canonical_paths["run_manifest_json"],
        report_md=canonical_paths["report_md"],
    )


def build_stage_validator_script_text(
    stage: Any,
    *,
    artifact_scope_id: str = "",
) -> str:
    normalized_stage = resolve_stage_name(stage, "")
    if normalized_stage == "stage1_basic_validation":
        return build_stage1_validator_script_text(
            artifact_scope_id=artifact_scope_id
        )
    if normalized_stage == "stage2_real_dataset_validation":
        return build_stage2_validator_script_text(
            artifact_scope_id=artifact_scope_id
        )
    if normalized_stage not in {
        "stage3_systematic_tuning",
        "stage4_research_exploration",
        "stage5_component_ablation",
    }:
        raise ValueError(f"Stage validator script not defined for: {stage}")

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
    validator_contract = build_stage_artifact_validation_contract(normalized_stage)
    required_stage_evidence_fields = list(
        validator_contract.get("run_manifest_contract", {}).get(
            "stage_evidence_fields",
            [],
        )
    )
    return f"""#!/usr/bin/env python3
import json
from pathlib import Path

from core.artifact_validator import (
    _resolve_host_artifact_path,
    validate_dataset_manifest_payload,
    validate_run_manifest_payload,
)


RESULTS_ROOT = Path("{experiment_results_dir}")
PROJECT_ROOT = Path("/workspace/project")
DEFAULT_VALIDATION_REPORT_PATH = "{build_stage_validation_report_path(normalized_stage, artifact_scope_id=artifact_scope_id)}"
REQUIRED_FILES = {{
    "metrics_json": Path("{canonical_paths['metrics_json']}"),
    "dataset_manifest_json": Path("{canonical_paths['dataset_manifest_json']}"),
    "run_manifest_json": Path("{canonical_paths['run_manifest_json']}"),
    "report_md": Path("{canonical_paths['report_md']}"),
}}
STAGE_NAME = "{normalized_stage}"
REQUIRED_STAGE_EVIDENCE_FIELDS = {json.dumps(required_stage_evidence_fields)}


def _load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {{"__error__": str(exc)}}


def _resolve_runtime_path(path_text: str) -> Path:
    resolved = _resolve_host_artifact_path(path_text)
    if resolved is not None:
        return resolved
    candidate = Path(str(path_text or "").strip())
    if candidate.is_absolute():
        return candidate
    return PROJECT_ROOT / candidate


def _write_json(path: Path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")


def _validate_metrics(payload):
    metrics = payload.get("metrics") if isinstance(payload.get("metrics"), dict) else payload
    if not isinstance(metrics, dict):
        return ["metrics_json_not_object"]
    def _is_numeric_metric_value(value):
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return True
        if isinstance(value, dict):
            for key in ("value", "final", "mean"):
                nested = value.get(key)
                if isinstance(nested, (int, float)) and not isinstance(nested, bool):
                    return True
            return any(_is_numeric_metric_value(nested) for nested in value.values())
        if isinstance(value, (list, tuple)):
            return any(_is_numeric_metric_value(item) for item in value)
        return False
    if not any(_is_numeric_metric_value(value) for value in metrics.values()):
        return ["metrics_json_no_numeric_metrics"]
    return []


def main():
    report = {{
        "ok": True,
        "status": "failed",
        "stage_name": STAGE_NAME,
        "stage_artifact_dir": "{stage_dir}",
        "errors": {{}},
        "paths": {{key: str(path) for key, path in REQUIRED_FILES.items()}},
    }}
    for key, path in REQUIRED_FILES.items():
        if not path.exists():
            report["ok"] = False
            report["errors"].setdefault(key, []).append("file_missing")
            continue
        if key == "report_md":
            if not path.read_text(encoding="utf-8").strip():
                report["ok"] = False
                report["errors"].setdefault(key, []).append("empty_report")
            continue

        payload = _load_json(path)
        if "__error__" in payload:
            report["ok"] = False
            report["errors"].setdefault(key, []).append(payload["__error__"])
            continue

        if key == "metrics_json":
            errors = _validate_metrics(payload)
        elif key == "dataset_manifest_json":
            validation = validate_dataset_manifest_payload(
                payload,
                current_stage=STAGE_NAME,
            )
            errors = validation.get("errors", [])
            report["dataset_manifest_validation"] = validation
        else:
            validation = validate_run_manifest_payload(
                payload,
                current_stage=STAGE_NAME,
            )
            errors = validation.get("errors", [])
            report["run_manifest_validation"] = validation
            report["required_stage_evidence_fields"] = REQUIRED_STAGE_EVIDENCE_FIELDS

        if errors:
            report["ok"] = False
            report["errors"][key] = errors

    report["status"] = "passed" if report["ok"] else "failed"
    report_path = _resolve_runtime_path(DEFAULT_VALIDATION_REPORT_PATH)
    _write_json(report_path, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
"""


def build_stage2_validator_instruction(
    *,
    script_path: str = "",
    compact: bool = False,
    artifact_scope_id: str = "",
) -> str:
    writer_contract = build_stage_writer_contract(
        "stage2_real_dataset_validation",
        artifact_scope_id=artifact_scope_id,
    )
    artifact_schema = (
        writer_contract.get("artifact_schema", {})
        if isinstance(writer_contract.get("artifact_schema", {}), dict)
        else {}
    )
    run_manifest_contract = writer_contract["run_manifest_contract"]
    validation_capture = run_manifest_contract["validation_capture"]
    field_contracts = run_manifest_contract["evidence_field_contracts"]
    validator_location = str(
        validation_capture.get("location", "stage_evidence.stage2_artifact_validation")
        or ""
    ).strip()
    faithful_contract = (
        field_contracts.get("hypothesis_faithful_validation", {})
        if isinstance(field_contracts.get("hypothesis_faithful_validation", {}), dict)
        else {}
    )
    faithful_location = str(
        faithful_contract.get(
            "location",
            "stage_evidence.hypothesis_faithful_validation",
        )
        or ""
    ).strip()
    resolved_script_path = script_path or build_stage_validator_script_path(
        "stage2_real_dataset_validation",
        artifact_scope_id=artifact_scope_id,
    )
    report_path = str(
        artifact_schema.get("validation_report_path", "") or ""
    ).strip() or build_stage_validation_report_path(
        "stage2_real_dataset_validation",
        artifact_scope_id=artifact_scope_id,
    )
    canonical_paths = (
        artifact_schema.get("canonical_artifact_paths", {})
        if isinstance(artifact_schema.get("canonical_artifact_paths", {}), dict)
        else {}
    )
    experiment_results_dir = str(
        artifact_schema.get("experiment_results_dir", "") or ""
    ).strip() or build_experiment_results_dir(
        artifact_scope_id=artifact_scope_id
    )
    validator_expectations = _render_field_contract_requirements(validation_capture)
    faithful_expectations = _render_field_contract_requirements(faithful_contract)
    base_instruction = (
        f"Before declaring Stage 2 complete, use the checked-in validator at {resolved_script_path} if it already exists. "
        "Only create it from the source below when the file is genuinely missing.\n"
        f"If {resolved_script_path} already exists, update it in place instead of issuing a create-only write against the same path.\n"
        f"Run `python {resolved_script_path}`, and only claim completion if it exits with code 0.\n"
        "If validation fails, repair the artifacts and rerun the validator until it passes.\n"
        f"The checked-in validator must write the JSON validation report to {report_path} itself.\n"
        "Do not hand-write a summary-only stage2_validation_report.json placeholder; let the checked-in validator write the full report format it expects.\n"
        "If that validation_report_path does not exist yet, rerun the validator first instead of trying to open the missing report path.\n"
        "Do not mark stage_evidence.stage2_artifact_validation.validator_status='passed' or validator_exit_code=0 inside the Stage 2 entrypoint before the checked-in validator actually succeeds.\n"
        "Leave run_manifest.json with validator_status='passed' and validator_exit_code=0 only when the current validator run really passed.\n"
        "Set run_manifest.final_status to a non-empty execution outcome string such as executed_real_dataset_validation.\n"
        f"Keep run_manifest.json aligned to {validator_location} with {validator_expectations}.\n"
        f"Keep run_manifest.json aligned to {faithful_location} with {faithful_expectations}.\n"
        "Do not store Stage 2 validator metadata or BioEmu-path execution proof only under top-level run_manifest.validation; keep those structures under stage_evidence.\n"
        "When hypothesis_faithful_validation.status='passed', copy every core_hypothesis_components item verbatim into executed_components; do not paraphrase or rename those component strings.\n"
        "Use exactly this canonical_artifact_paths shape in dataset_manifest.json and run_manifest.json:\n"
        f'{json.dumps(canonical_paths, ensure_ascii=True)}\n'
        "Do not use legacy keys like metrics, dataset_manifest, run_manifest, or report.\n"
        f"Do not nest Stage 2 evidence under stage_evidence.stage2_real_dataset_validation; keep {validator_location} and {faithful_location} directly under stage_evidence.\n"
        "Keep dataset_manifest.json.data_source.source, dataset_name, and dataset_id pinned to the fixed candidate selected by dataset_selection_plan.json.\n"
        "If you evaluate a narrower subset such as specific PDB IDs or chain splits, record that under split, description, or helper metadata instead of replacing the fixed candidate identity.\n"
        f"When Stage 2 follows Stage 1, overwrite the experiment-scoped canonical artifacts under {experiment_results_dir}/ with fresh Stage 2 real-data outputs. "
        "Do not keep stage_name=stage1_basic_validation, source=synthetic, or is_real_data=false active in that experiment root during Stage 2.\n"
        f"Zero-byte or placeholder files under {build_stage_artifact_dir('stage2_real_dataset_validation', artifact_scope_id=artifact_scope_id)}/ do not count as completion evidence. "
        "Rewrite dataset_manifest.json, run_manifest.json, metrics.json, and the validator report with non-empty parseable content before refreshing the experiment-scoped canonical paths.\n"
        "Keep the validator script, generated execution code, and helper modules inside the scoped results tree. Do not create /workspace/project/validate_stage2_artifacts.py or repo-root thin wrappers.\n"
        "Stage 2 must fail if the real-data script is still a skeleton, placeholder, mock, dummy, or proxy-only path that bypasses the core hypothesis method."
    )
    contract_summary = render_stage_writer_contract_from_payload(
        writer_contract,
        mode="validator",
        focus_fields=[
            "stage2_artifact_validation",
            "hypothesis_faithful_validation",
            "validator_status",
        ],
        compact=True,
    )
    if compact:
        return (
            f"{base_instruction}\n"
            f"Canonical writer contract:\n{contract_summary}\n"
            "Minimal stage_evidence shape:\n"
            f"{json.dumps(_build_stage2_example_payload(writer_contract, resolved_script_path=resolved_script_path, report_path=report_path), ensure_ascii=True)}"
        )
    return (
        f"{base_instruction}\n"
        f"Canonical writer contract:\n{contract_summary}\n"
        "Minimal stage_evidence shape:\n"
        f"{json.dumps(_build_stage2_example_payload(writer_contract, resolved_script_path=resolved_script_path, report_path=report_path), ensure_ascii=True)}\n"
        "Validator source:\n"
        f"```python\n{build_stage2_validator_script_text(artifact_scope_id=artifact_scope_id)}\n```"
    )


def build_stage_validator_instruction(
    stage: Any,
    *,
    script_path: str | None = None,
    compact: bool = False,
    artifact_scope_id: str = "",
) -> str:
    normalized_stage = resolve_stage_name(stage, "")
    writer_contract = build_stage_writer_contract(
        normalized_stage,
        artifact_scope_id=artifact_scope_id,
    )
    artifact_schema = (
        writer_contract.get("artifact_schema", {})
        if isinstance(writer_contract.get("artifact_schema", {}), dict)
        else {}
    )
    validation_capture = (
        writer_contract.get("run_manifest_contract", {}).get("validation_capture", {})
        if isinstance(writer_contract.get("run_manifest_contract", {}).get("validation_capture", {}), dict)
        else {}
    )
    if normalized_stage == "stage2_real_dataset_validation":
        return build_stage2_validator_instruction(
            script_path=script_path or build_stage_validator_script_path(
                normalized_stage,
                artifact_scope_id=artifact_scope_id,
            ),
            compact=compact,
            artifact_scope_id=artifact_scope_id,
        )
    if normalized_stage not in STAGE_VALIDATOR_REPORT_FILENAMES:
        raise ValueError(f"Stage validator instruction not defined for: {stage}")

    resolved_script_path = (
        script_path
        or build_stage_validator_script_path(
            normalized_stage,
            artifact_scope_id=artifact_scope_id,
        )
    )
    report_path = build_stage_validation_report_path(
        normalized_stage,
        artifact_scope_id=artifact_scope_id,
    )
    if artifact_schema.get("validation_report_path"):
        report_path = str(artifact_schema.get("validation_report_path") or "").strip()
    stage_label = normalized_stage.replace("_", " ")
    validation_location = str(validation_capture.get("location", "validation") or "").strip()
    validation_expectations = _render_field_contract_requirements(validation_capture)
    base_instruction = (
        f"Before declaring {stage_label} complete, use the checked-in validator at "
        f"{resolved_script_path} if it already exists. Only create it from the source below when the file is genuinely missing.\n"
        f"If {resolved_script_path} already exists, update it in place instead of issuing a create-only write against the same path.\n"
        "If validation fails, repair the stage entrypoint and rerun the validator until it passes without any post-run patch script.\n"
        f"After it passes, save the JSON validator output to {report_path} and update run_manifest.json at {validation_location} with {validation_expectations}."
    )
    stage5_contract = ""
    stage1_contract = ""
    if normalized_stage == "stage1_basic_validation":
        stage1_contract = "\n" + _build_stage1_contract_guard_text(writer_contract)
    if normalized_stage == "stage5_component_ablation":
        stage5_contract = "\n" + _build_stage5_contract_guard_text(writer_contract)
    contract_focus_fields = [
        str(item).strip()
        for item in writer_contract.get("run_manifest_contract", {}).get(
            "stage_evidence_fields",
            [],
        )
        if str(item).strip()
    ]
    if str(writer_contract.get("run_manifest_contract", {}).get("validation_capture", {}).get("location", "") or "").strip():
        contract_focus_fields.append("validator_status")
    contract_summary = render_stage_writer_contract_from_payload(
        writer_contract,
        mode="validator",
        focus_fields=contract_focus_fields or None,
        compact=True,
    )
    if compact:
        return (
            base_instruction
            + stage1_contract
            + stage5_contract
            + "\nCanonical writer contract:\n"
            + contract_summary
        )
    return (
        f"{base_instruction}{stage1_contract}{stage5_contract}\n"
        f"Canonical writer contract:\n{contract_summary}\n"
        "Validator source:\n"
        f"```python\n{build_stage_validator_script_text(normalized_stage, artifact_scope_id=artifact_scope_id)}\n```"
    )


__all__ = [
    "build_stage2_validator_instruction",
    "build_stage2_validator_script_text",
    "build_stage_validator_instruction",
    "build_stage_validator_script_text",
]
