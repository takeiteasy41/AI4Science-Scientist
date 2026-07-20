from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.atomic_persistence import atomic_write_json

from .contracts import (
    PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION,
    PAPER_STAGE_V2_COMPILE_RECORD_SCHEMA_VERSION,
    PAPER_STAGE_V2_IMPL,
    PAPER_STAGE_V2_PAGE_BUDGET_RECORD_SCHEMA_VERSION,
    PAPER_STAGE_V2_PDF_REVIEW_ISSUE_PACKET_SCHEMA_VERSION,
    PAPER_STAGE_V2_PDF_REVIEW_VERDICT_SCHEMA_VERSION,
    PAPER_STAGE_V2_PUBLISH_GATE_SCHEMA_VERSION,
    PAPER_STAGE_V2_REVIEW_BLOCKED_PATCH_CONTRACT_SCHEMA_VERSION,
    PAPER_STAGE_V2_REVIEW_BLOCKED_PATCH_RECORD_SCHEMA_VERSION,
    PAPER_STAGE_V2_ROUTE_AUDIT_SCHEMA_VERSION,
)


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _as_text(value: Any, default: str = "") -> str:
    text = str(value or "").strip()
    return text if text else default


def _normalize_string_list(values: Any) -> list[str]:
    normalized: list[str] = []
    for value in _as_list(values):
        text = _as_text(value)
        if text and text not in normalized:
            normalized.append(text)
    return normalized


def _read_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _sha256_file(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except Exception:
        return ""


def _cleanup_output(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        return
    except OSError:
        return


def _utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _normalized_path(path: Path) -> str:
    return str(path.resolve())


def _require_canonical_path(
    *,
    actual_path: Path,
    expected_path: Path,
    error_code: str,
) -> None:
    if _normalized_path(actual_path) != _normalized_path(expected_path):
        raise RuntimeError(error_code)


def _required_json(
    *,
    path: Path,
    label: str,
    expected_schema_version: str,
) -> dict[str, Any]:
    payload = _read_json(path)
    if not payload:
        raise RuntimeError(f"publish_gate_missing_or_invalid_input:{label}")
    if _as_text(payload.get("schema_version", "")) != expected_schema_version:
        raise RuntimeError(
            "publish_gate_schema_mismatch:"
            + f"{label}:{_as_text(payload.get('schema_version', '')) or 'missing'}"
        )
    return payload


def _schema_error(label: str, field_name: str, detail: str = "missing") -> RuntimeError:
    return RuntimeError(
        "publish_gate_schema_mismatch:" + f"{label}:{field_name}:{detail}"
    )


def _required_text_field(
    payload: dict[str, Any],
    *,
    label: str,
    field_name: str,
    allow_empty: bool = False,
) -> str:
    if field_name not in payload:
        raise _schema_error(label, field_name)
    value = payload.get(field_name)
    if not isinstance(value, str):
        raise _schema_error(label, field_name, type(value).__name__)
    text = value.strip()
    if not allow_empty and not text:
        raise _schema_error(label, field_name, "empty")
    return text


def _required_bool_field(
    payload: dict[str, Any],
    *,
    label: str,
    field_name: str,
) -> bool:
    if field_name not in payload:
        raise _schema_error(label, field_name)
    value = payload.get(field_name)
    if not isinstance(value, bool):
        raise _schema_error(label, field_name, type(value).__name__)
    return value


def _required_int_field(
    payload: dict[str, Any],
    *,
    label: str,
    field_name: str,
    minimum: int | None = None,
) -> int:
    if field_name not in payload:
        raise _schema_error(label, field_name)
    value = payload.get(field_name)
    if isinstance(value, bool) or not isinstance(value, int):
        raise _schema_error(label, field_name, type(value).__name__)
    if minimum is not None and value < minimum:
        raise _schema_error(label, field_name, "out_of_range")
    return value


def _required_string_list_field(
    payload: dict[str, Any],
    *,
    label: str,
    field_name: str,
) -> list[str]:
    if field_name not in payload:
        raise _schema_error(label, field_name)
    value = payload.get(field_name)
    if not isinstance(value, list):
        raise _schema_error(label, field_name, type(value).__name__)
    normalized: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise _schema_error(label, field_name, "non_string_item")
        text = item.strip()
        if not text:
            raise _schema_error(label, field_name, "empty_item")
        if text not in normalized:
            normalized.append(text)
    return normalized


def _required_dict_list_field(
    payload: dict[str, Any],
    *,
    label: str,
    field_name: str,
) -> list[dict[str, Any]]:
    if field_name not in payload:
        raise _schema_error(label, field_name)
    value = payload.get(field_name)
    if not isinstance(value, list):
        raise _schema_error(label, field_name, type(value).__name__)
    rows: list[dict[str, Any]] = []
    for item in value:
        if not isinstance(item, dict):
            raise _schema_error(label, field_name, "non_dict_item")
        rows.append(item)
    return rows


def _required_bundle(path: Path) -> dict[str, Any]:
    payload = _read_json(path)
    if not payload:
        raise RuntimeError(f"publish_gate_missing_or_invalid_bundle:{path.name}")
    if _as_text(payload.get("schema_version", "")) != PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION:
        raise RuntimeError(
            "publish_gate_bundle_schema_mismatch:"
            + (_as_text(payload.get("schema_version", "")) or "missing")
        )
    return payload


def _pdf_review_bundle_payload(path: Path) -> dict[str, Any]:
    payload = _required_bundle(path)
    if _as_text(payload.get("subflow_id", "")) != "pdf_review":
        raise RuntimeError("publish_gate_missing_or_invalid_input:pdf_review_bundle")
    return payload


def _route_audit_bundle_payload(path: Path) -> dict[str, Any]:
    payload = _required_bundle(path)
    if _as_text(payload.get("subflow_id", "")) != "route_audit":
        raise RuntimeError("publish_gate_missing_or_invalid_input:route_audit_bundle")
    return payload


def _first_payload_mismatch(
    expected_payload: dict[str, Any],
    actual_payload: dict[str, Any],
) -> str:
    keys: list[str] = []
    for source in (expected_payload, actual_payload):
        for key in source.keys():
            if key not in keys:
                keys.append(key)
    for key in keys:
        if expected_payload.get(key) != actual_payload.get(key):
            return str(key)
    return "payload"


def _materialized_publish_bundle_payload(
    *,
    paths: dict[str, Path],
    frozen_publish_bundle_payload: dict[str, Any],
    route_audit_payload: dict[str, Any],
) -> dict[str, Any]:
    route_audit_path = Path(paths["route_audit_path"]).resolve()
    route_audit_sha256 = _sha256_file(route_audit_path)
    if not route_audit_sha256:
        raise RuntimeError("publish_gate_missing_or_invalid_input:route_audit")
    if (
        _required_text_field(
            route_audit_payload,
            label="route_audit",
            field_name="status",
        )
        != "completed"
    ):
        raise RuntimeError("publish_gate_route_audit_not_completed")
    if (
        _required_text_field(
            route_audit_payload,
            label="route_audit",
            field_name="route_audit_status",
        )
        != "completed"
    ):
        raise RuntimeError("publish_gate_route_audit_status_mismatch")
    _require_canonical_path(
        actual_path=Path(
            _required_text_field(
                route_audit_payload,
                label="route_audit",
                field_name="route_audit_path",
            )
        ),
        expected_path=route_audit_path,
        error_code="publish_gate_route_audit_path_mismatch",
    )
    _require_canonical_path(
        actual_path=Path(
            _required_text_field(
                route_audit_payload,
                label="route_audit",
                field_name="publish_bundle_path",
            )
        ),
        expected_path=Path(paths["publish_bundle_path"]),
        error_code="publish_gate_route_audit_publish_bundle_path_mismatch",
    )
    _require_canonical_path(
        actual_path=Path(
            _required_text_field(
                route_audit_payload,
                label="route_audit",
                field_name="publish_gate_output_path",
            )
        ),
        expected_path=Path(paths["publish_gate_path"]),
        error_code="publish_gate_route_audit_publish_gate_output_path_mismatch",
    )

    materialized_payload = dict(frozen_publish_bundle_payload)
    input_dependencies = _normalize_string_list(
        materialized_payload.get("input_dependencies", [])
    )
    route_audit_dependency = "paper_stage_v2/audit/route_audit.json"
    if route_audit_dependency not in input_dependencies:
        input_dependencies.append(route_audit_dependency)
    visible_input_paths = _normalize_string_list(
        materialized_payload.get("visible_input_paths", [])
    )
    route_audit_path_text = str(route_audit_path)
    if route_audit_path_text not in visible_input_paths:
        visible_input_paths.append(route_audit_path_text)
    notes = _normalize_string_list(materialized_payload.get("notes", []))
    route_audit_note = (
        "Final publish gate must consume the formal route_audit handoff before making a terminal decision."
    )
    if route_audit_note not in notes:
        notes.append(route_audit_note)
    materialized_payload["input_dependencies"] = input_dependencies
    materialized_payload["visible_input_paths"] = visible_input_paths
    materialized_payload["route_audit_path"] = route_audit_path_text
    materialized_payload["route_audit_sha256"] = route_audit_sha256
    materialized_payload["route_audit_status"] = _required_text_field(
        route_audit_payload,
        label="route_audit",
        field_name="route_audit_status",
    )
    materialized_payload["notes"] = notes
    return materialized_payload


def cleanup_publish_gate_outputs(*, paths: dict[str, Path]) -> None:
    output_path = Path(paths["publish_gate_path"])
    _cleanup_output(output_path)
    if output_path.exists():
        raise RuntimeError("publish_gate_cleanup_failed_stale_output:" + output_path.name)


def build_publish_bundle(*, paths: dict[str, Path]) -> dict[str, Any]:
    record_path = Path(paths["review_blocked_patch_record_path"])
    if not record_path.exists():
        raise RuntimeError(
            "publish_gate_missing_required_inputs:review_blocked_patch_record"
        )
    record_payload = _required_json(
        path=record_path,
        label="review_blocked_patch_record",
        expected_schema_version=PAPER_STAGE_V2_REVIEW_BLOCKED_PATCH_RECORD_SCHEMA_VERSION,
    )
    pdf_review_bundle_path = Path(
        _required_text_field(
            record_payload,
            label="review_blocked_patch_record",
            field_name="pdf_review_bundle_path",
        )
    ).resolve()
    review_verdict_path = Path(
        _required_text_field(
            record_payload,
            label="review_blocked_patch_record",
            field_name="review_verdict_path",
        )
    ).resolve()
    review_issue_packet_path = Path(
        _required_text_field(
            record_payload,
            label="review_blocked_patch_record",
            field_name="review_issue_packet_path",
        )
    ).resolve()
    compile_record_path = Path(
        _required_text_field(
            record_payload,
            label="review_blocked_patch_record",
            field_name="compile_record_path",
        )
    ).resolve()
    page_budget_record_path_text = _as_text(
        record_payload.get("page_budget_record_path", "")
    )
    page_budget_record_path = (
        Path(page_budget_record_path_text).resolve()
        if page_budget_record_path_text
        else None
    )
    reviewed_paper_path = Path(
        _required_text_field(
            record_payload,
            label="review_blocked_patch_record",
            field_name="reviewed_paper_path",
        )
    ).resolve()
    reviewed_pdf_path = Path(
        _required_text_field(
            record_payload,
            label="review_blocked_patch_record",
            field_name="reviewed_pdf_path",
        )
    ).resolve()
    contract_path_text = _as_text(record_payload.get("contract_path", ""))
    contract_path = Path(contract_path_text).resolve() if contract_path_text else None
    required_inputs = [
        ("pdf_review_bundle", pdf_review_bundle_path),
        ("pdf_review_verdict", review_verdict_path),
        ("pdf_review_issue_packet", review_issue_packet_path),
        ("compile_record", compile_record_path),
        ("page_budget_record", page_budget_record_path),
        ("paper_markdown", reviewed_paper_path),
        ("compiled_pdf", reviewed_pdf_path),
    ]
    missing_inputs = [
        label
        for label, path in required_inputs
        if path is None or not path.exists()
    ]
    if missing_inputs:
        raise RuntimeError(
            "publish_gate_missing_required_inputs:" + ",".join(missing_inputs)
        )
    visible_input_paths = [
        str(record_path.resolve()),
        str(pdf_review_bundle_path),
        str(review_verdict_path),
        str(review_issue_packet_path),
        str(compile_record_path),
        str(page_budget_record_path),
        str(reviewed_paper_path),
        str(reviewed_pdf_path),
    ]
    if contract_path_text and contract_path is not None:
        visible_input_paths.append(str(contract_path))
    bundle_payload = {
        "schema_version": PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "subflow_id": "gate_results_publish_status",
        "display_name": "gate results / publish status",
        "bundle_path": str(Path(paths["publish_bundle_path"]).resolve()),
        "status_file": str(Path(paths["subflows_path"]).resolve()),
        "implemented": True,
        "input_dependencies": [
            "review_blocked_patch_record.json",
            "pdf_review_bundle.json",
            "pdf_review_verdict.json",
            "pdf_review_issue_packet.json",
            "paper_stage_v2/compile_record.json",
            "paper_stage_v2/page_budget_record.json",
            "paper.md",
            "paper.pdf",
        ],
        "conditional_input_dependencies": [
            "review_blocked_patch_contract.json",
        ],
        "expected_outputs": [
            "paper_stage_v2_status.json",
            "paper_stage_v2_audit.json",
            "paper_stage_v2/publish_gate.json",
        ],
        "review_blocked_patch_record_path": str(record_path.resolve()),
        "review_blocked_patch_record_sha256": _sha256_file(record_path),
        "pdf_review_bundle_path": str(pdf_review_bundle_path),
        "pdf_review_bundle_sha256": _sha256_file(pdf_review_bundle_path),
        "review_verdict_path": str(review_verdict_path),
        "review_verdict_sha256": _sha256_file(review_verdict_path),
        "review_issue_packet_path": str(review_issue_packet_path),
        "review_issue_packet_sha256": _sha256_file(review_issue_packet_path),
        "compile_record_path": str(compile_record_path),
        "compile_record_sha256": _sha256_file(compile_record_path),
        "page_budget_record_path": str(page_budget_record_path),
        "page_budget_record_sha256": _sha256_file(page_budget_record_path),
        "reviewed_paper_path": str(reviewed_paper_path),
        "reviewed_paper_sha256": _sha256_file(reviewed_paper_path),
        "reviewed_pdf_path": str(reviewed_pdf_path),
        "reviewed_pdf_sha256": _sha256_file(reviewed_pdf_path),
        "publish_gate_output_path": str(Path(paths["publish_gate_path"]).resolve()),
        "visible_input_paths": visible_input_paths,
        "visible_output_paths": [str(Path(paths["publish_gate_path"]).resolve())],
        "notes": [
            "Final publish gate consumes the review-blocked patch record plus its frozen direct review/compile/paper/PDF lineage as the canonical V2 review handoff.",
            "The gate validates only lineage-safe terminal artifacts and does not revive old route-audit semantics.",
        ],
    }
    if contract_path_text:
        bundle_payload["review_blocked_patch_contract_path"] = str(contract_path)
        bundle_payload["review_blocked_patch_contract_sha256"] = (
            _sha256_file(contract_path) if contract_path and contract_path.exists() else ""
        )
    return bundle_payload


def materialize_publish_bundle(*, paths: dict[str, Path]) -> dict[str, Any]:
    route_audit_bundle_payload = _route_audit_bundle_payload(
        Path(paths["route_audit_bundle_path"])
    )
    frozen_bundle_payload = _as_dict(
        route_audit_bundle_payload.get("publish_bundle_payload", {})
    )
    if not frozen_bundle_payload:
        raise RuntimeError("publish_gate_missing_or_invalid_input:route_audit_bundle")
    current_bundle_payload = build_publish_bundle(paths=paths)
    if frozen_bundle_payload != current_bundle_payload:
        raise RuntimeError(
            "publish_gate_route_audit_bundle_publish_bundle_mismatch:"
            + _first_payload_mismatch(frozen_bundle_payload, current_bundle_payload)
        )
    route_audit_payload = _required_json(
        path=Path(paths["route_audit_path"]),
        label="route_audit",
        expected_schema_version=PAPER_STAGE_V2_ROUTE_AUDIT_SCHEMA_VERSION,
    )
    bundle_payload = _materialized_publish_bundle_payload(
        paths=paths,
        frozen_publish_bundle_payload=frozen_bundle_payload,
        route_audit_payload=route_audit_payload,
    )
    atomic_write_json(
        Path(paths["publish_bundle_path"]),
        bundle_payload,
        ensure_ascii=False,
        indent=2,
    )
    return bundle_payload


def _bundle_payload(path: Path) -> dict[str, Any]:
    payload = _required_bundle(path)
    if _as_text(payload.get("subflow_id", "")) != "gate_results_publish_status":
        raise RuntimeError("publish_gate_missing_or_invalid_bundle:" + path.name)
    return payload


def _load_inputs(bundle: dict[str, Any], *, paths: dict[str, Path]) -> dict[str, Any]:
    bundle_path = Path(_as_text(bundle.get("bundle_path", "")))
    route_audit_path = Path(_as_text(bundle.get("route_audit_path", "")))
    record_path = Path(_as_text(bundle.get("review_blocked_patch_record_path", "")))
    pdf_review_bundle_path = Path(_as_text(bundle.get("pdf_review_bundle_path", "")))
    review_verdict_path = Path(_as_text(bundle.get("review_verdict_path", "")))
    review_issue_packet_path = Path(_as_text(bundle.get("review_issue_packet_path", "")))
    compile_record_path = Path(_as_text(bundle.get("compile_record_path", "")))
    page_budget_record_path = Path(_as_text(bundle.get("page_budget_record_path", "")))
    reviewed_paper_path = Path(_as_text(bundle.get("reviewed_paper_path", "")))
    reviewed_pdf_path = Path(_as_text(bundle.get("reviewed_pdf_path", "")))
    publish_gate_output_path = Path(_as_text(bundle.get("publish_gate_output_path", "")))
    route_audit_sha256 = _as_text(bundle.get("route_audit_sha256", ""))
    contract_path = Path(paths["review_blocked_patch_contract_path"]).resolve()
    bundle_contract_path_text = _as_text(
        bundle.get("review_blocked_patch_contract_path", ""), default=""
    )
    bundle_contract_sha256 = _as_text(
        bundle.get("review_blocked_patch_contract_sha256", ""), default=""
    )

    _require_canonical_path(
        actual_path=bundle_path,
        expected_path=Path(paths["publish_bundle_path"]),
        error_code="publish_gate_bundle_path_mismatch",
    )
    if not _as_text(bundle.get("route_audit_path", "")) or not route_audit_sha256:
        raise RuntimeError("publish_gate_missing_or_invalid_input:route_audit")
    _require_canonical_path(
        actual_path=route_audit_path,
        expected_path=Path(paths["route_audit_path"]),
        error_code="publish_gate_route_audit_path_mismatch",
    )
    _require_canonical_path(
        actual_path=record_path,
        expected_path=Path(paths["review_blocked_patch_record_path"]),
        error_code="publish_gate_bundle_review_blocked_patch_record_path_mismatch",
    )
    _require_canonical_path(
        actual_path=pdf_review_bundle_path,
        expected_path=Path(paths["pdf_review_bundle_path"]),
        error_code="publish_gate_bundle_pdf_review_bundle_path_mismatch",
    )
    _require_canonical_path(
        actual_path=review_verdict_path,
        expected_path=Path(paths["pdf_review_verdict_path"]),
        error_code="publish_gate_bundle_review_verdict_path_mismatch",
    )
    _require_canonical_path(
        actual_path=review_issue_packet_path,
        expected_path=Path(paths["pdf_review_issue_packet_path"]),
        error_code="publish_gate_bundle_review_issue_packet_path_mismatch",
    )
    _require_canonical_path(
        actual_path=compile_record_path,
        expected_path=Path(paths["compile_record_path"]),
        error_code="publish_gate_bundle_compile_record_path_mismatch",
    )
    _require_canonical_path(
        actual_path=page_budget_record_path,
        expected_path=Path(paths["page_budget_record_path"]),
        error_code="publish_gate_bundle_page_budget_record_path_mismatch",
    )
    _require_canonical_path(
        actual_path=reviewed_paper_path,
        expected_path=Path(paths["paper_path"]),
        error_code="publish_gate_bundle_reviewed_paper_path_mismatch",
    )
    _require_canonical_path(
        actual_path=reviewed_pdf_path,
        expected_path=Path(paths["pdf_path"]),
        error_code="publish_gate_bundle_reviewed_pdf_path_mismatch",
    )
    _require_canonical_path(
        actual_path=publish_gate_output_path,
        expected_path=Path(paths["publish_gate_path"]),
        error_code="publish_gate_bundle_publish_gate_output_path_mismatch",
    )

    current_record_sha256 = _sha256_file(record_path)
    current_route_audit_sha256 = _sha256_file(route_audit_path)
    current_pdf_review_bundle_sha256 = _sha256_file(pdf_review_bundle_path)
    review_verdict_sha256 = _sha256_file(review_verdict_path)
    review_issue_packet_sha256 = _sha256_file(review_issue_packet_path)
    compile_record_sha256 = _sha256_file(compile_record_path)
    current_page_budget_record_sha256 = _sha256_file(page_budget_record_path)
    reviewed_paper_sha256 = _sha256_file(reviewed_paper_path)
    reviewed_pdf_sha256 = _sha256_file(reviewed_pdf_path)
    if not current_route_audit_sha256:
        raise RuntimeError("publish_gate_missing_or_invalid_input:route_audit")
    if not current_record_sha256:
        raise RuntimeError(
            "publish_gate_missing_or_invalid_input:review_blocked_patch_record"
        )
    if not current_pdf_review_bundle_sha256:
        raise RuntimeError("publish_gate_missing_or_invalid_input:pdf_review_bundle")
    if not review_verdict_sha256:
        raise RuntimeError("publish_gate_missing_or_invalid_input:pdf_review_verdict")
    if not review_issue_packet_sha256:
        raise RuntimeError(
            "publish_gate_missing_or_invalid_input:pdf_review_issue_packet"
        )
    if not compile_record_sha256:
        raise RuntimeError("publish_gate_missing_or_invalid_input:compile_record")
    if not current_page_budget_record_sha256:
        raise RuntimeError(
            "publish_gate_missing_or_invalid_input:page_budget_record"
        )
    if not reviewed_paper_sha256:
        raise RuntimeError("publish_gate_missing_or_invalid_input:paper_markdown")
    if not reviewed_pdf_sha256:
        raise RuntimeError("publish_gate_missing_or_invalid_input:compiled_pdf")
    if current_record_sha256 != _as_text(
        bundle.get("review_blocked_patch_record_sha256", "")
    ):
        raise RuntimeError(
            "publish_gate_bundle_review_blocked_patch_record_sha_mismatch"
        )
    if current_route_audit_sha256 != route_audit_sha256:
        raise RuntimeError("publish_gate_route_audit_sha_mismatch")
    if current_pdf_review_bundle_sha256 != _as_text(
        bundle.get("pdf_review_bundle_sha256", "")
    ):
        raise RuntimeError("publish_gate_bundle_pdf_review_bundle_sha_mismatch")
    if review_verdict_sha256 != _as_text(bundle.get("review_verdict_sha256", "")):
        raise RuntimeError("publish_gate_bundle_review_verdict_sha_mismatch")
    if review_issue_packet_sha256 != _as_text(
        bundle.get("review_issue_packet_sha256", "")
    ):
        raise RuntimeError("publish_gate_bundle_review_issue_packet_sha_mismatch")
    if compile_record_sha256 != _as_text(bundle.get("compile_record_sha256", "")):
        raise RuntimeError("publish_gate_bundle_compile_record_sha_mismatch")
    if current_page_budget_record_sha256 != _as_text(
        bundle.get("page_budget_record_sha256", "")
    ):
        raise RuntimeError("publish_gate_bundle_page_budget_record_sha_mismatch")
    if reviewed_paper_sha256 != _as_text(bundle.get("reviewed_paper_sha256", "")):
        raise RuntimeError("publish_gate_bundle_reviewed_paper_sha_mismatch")
    if reviewed_pdf_sha256 != _as_text(bundle.get("reviewed_pdf_sha256", "")):
        raise RuntimeError("publish_gate_bundle_reviewed_pdf_sha_mismatch")

    record_payload = _required_json(
        path=record_path,
        label="review_blocked_patch_record",
        expected_schema_version=PAPER_STAGE_V2_REVIEW_BLOCKED_PATCH_RECORD_SCHEMA_VERSION,
    )
    pdf_review_bundle_payload = _pdf_review_bundle_payload(pdf_review_bundle_path)
    page_budget_record_payload = _required_json(
        path=page_budget_record_path,
        label="page_budget_record",
        expected_schema_version=PAPER_STAGE_V2_PAGE_BUDGET_RECORD_SCHEMA_VERSION,
    )
    review_verdict = _required_text_field(
        record_payload,
        label="review_blocked_patch_record",
        field_name="review_verdict",
    ).lower()
    if review_verdict not in {"pass", "revise"}:
        raise RuntimeError(
            "publish_gate_invalid_review_verdict:" + (review_verdict or "missing")
        )

    patch_required = _required_bool_field(
        record_payload,
        label="review_blocked_patch_record",
        field_name="patch_required",
    )
    issue_count = _required_int_field(
        record_payload,
        label="review_blocked_patch_record",
        field_name="issue_count",
        minimum=0,
    )
    blocking_issue_count = _required_int_field(
        record_payload,
        label="review_blocked_patch_record",
        field_name="blocking_issue_count",
        minimum=0,
    )
    blocking_issue_ids = _required_string_list_field(
        record_payload,
        label="review_blocked_patch_record",
        field_name="blocking_issue_ids",
    )
    record_pdf_review_bundle_path = Path(
        _required_text_field(
            record_payload,
            label="review_blocked_patch_record",
            field_name="pdf_review_bundle_path",
        )
    )
    record_review_verdict_path = Path(
        _required_text_field(
            record_payload,
            label="review_blocked_patch_record",
            field_name="review_verdict_path",
        )
    )
    record_review_issue_packet_path = Path(
        _required_text_field(
            record_payload,
            label="review_blocked_patch_record",
            field_name="review_issue_packet_path",
        )
    )
    record_compile_record_path = Path(
        _required_text_field(
            record_payload,
            label="review_blocked_patch_record",
            field_name="compile_record_path",
        )
    )
    record_page_budget_record_path = Path(
        _required_text_field(
            record_payload,
            label="review_blocked_patch_record",
            field_name="page_budget_record_path",
        )
    )
    reviewed_paper_path = Path(
        _required_text_field(
            record_payload,
            label="review_blocked_patch_record",
            field_name="reviewed_paper_path",
        )
    )
    reviewed_pdf_path = Path(
        _required_text_field(
            record_payload,
            label="review_blocked_patch_record",
            field_name="reviewed_pdf_path",
        )
    )
    record_contract_path_text = _required_text_field(
        record_payload,
        label="review_blocked_patch_record",
        field_name="contract_path",
        allow_empty=True,
    )

    _require_canonical_path(
        actual_path=record_pdf_review_bundle_path,
        expected_path=pdf_review_bundle_path,
        error_code="publish_gate_pdf_review_bundle_path_mismatch",
    )
    _require_canonical_path(
        actual_path=record_review_verdict_path,
        expected_path=review_verdict_path,
        error_code="publish_gate_review_verdict_path_mismatch",
    )
    _require_canonical_path(
        actual_path=record_review_issue_packet_path,
        expected_path=review_issue_packet_path,
        error_code="publish_gate_review_issue_packet_path_mismatch",
    )
    _require_canonical_path(
        actual_path=record_compile_record_path,
        expected_path=compile_record_path,
        error_code="publish_gate_compile_record_path_mismatch",
    )
    _require_canonical_path(
        actual_path=record_page_budget_record_path,
        expected_path=page_budget_record_path,
        error_code="publish_gate_page_budget_record_path_mismatch",
    )
    _require_canonical_path(
        actual_path=reviewed_paper_path,
        expected_path=Path(paths["paper_path"]),
        error_code="publish_gate_reviewed_paper_path_mismatch",
    )
    _require_canonical_path(
        actual_path=reviewed_pdf_path,
        expected_path=Path(paths["pdf_path"]),
        error_code="publish_gate_reviewed_pdf_path_mismatch",
    )
    if record_contract_path_text:
        _require_canonical_path(
            actual_path=Path(record_contract_path_text),
            expected_path=contract_path,
            error_code="publish_gate_contract_path_mismatch",
        )
    if bundle_contract_path_text:
        _require_canonical_path(
            actual_path=Path(bundle_contract_path_text),
            expected_path=contract_path,
            error_code="publish_gate_bundle_review_blocked_patch_contract_path_mismatch",
        )

    if current_pdf_review_bundle_sha256 != _required_text_field(
        record_payload,
        label="review_blocked_patch_record",
        field_name="pdf_review_bundle_sha256",
    ):
        raise RuntimeError("publish_gate_pdf_review_bundle_sha_mismatch")
    if review_verdict_sha256 != _required_text_field(
        record_payload,
        label="review_blocked_patch_record",
        field_name="review_verdict_sha256",
    ):
        raise RuntimeError("publish_gate_review_verdict_sha_mismatch")
    if review_issue_packet_sha256 != _required_text_field(
        record_payload,
        label="review_blocked_patch_record",
        field_name="review_issue_packet_sha256",
    ):
        raise RuntimeError("publish_gate_review_issue_packet_sha_mismatch")
    if compile_record_sha256 != _required_text_field(
        record_payload,
        label="review_blocked_patch_record",
        field_name="compile_record_sha256",
    ):
        raise RuntimeError("publish_gate_compile_record_sha_mismatch")
    if current_page_budget_record_sha256 != _required_text_field(
        record_payload,
        label="review_blocked_patch_record",
        field_name="page_budget_record_sha256",
    ):
        raise RuntimeError("publish_gate_page_budget_record_sha_mismatch")
    if reviewed_paper_sha256 != _required_text_field(
        record_payload,
        label="review_blocked_patch_record",
        field_name="reviewed_paper_sha256",
    ):
        raise RuntimeError("publish_gate_reviewed_paper_sha_mismatch")
    if reviewed_pdf_sha256 != _required_text_field(
        record_payload,
        label="review_blocked_patch_record",
        field_name="reviewed_pdf_sha256",
    ):
        raise RuntimeError("publish_gate_reviewed_pdf_sha_mismatch")
    _require_canonical_path(
        actual_path=Path(
            _required_text_field(
                pdf_review_bundle_payload,
                label="pdf_review_bundle",
                field_name="review_verdict_output_path",
            )
        ),
        expected_path=review_verdict_path,
        error_code="publish_gate_pdf_review_bundle_review_verdict_output_path_mismatch",
    )
    _require_canonical_path(
        actual_path=Path(
            _required_text_field(
                pdf_review_bundle_payload,
                label="pdf_review_bundle",
                field_name="review_issue_packet_output_path",
            )
        ),
        expected_path=review_issue_packet_path,
        error_code="publish_gate_pdf_review_bundle_review_issue_packet_output_path_mismatch",
    )

    review_verdict_payload = _required_json(
        path=review_verdict_path,
        label="pdf_review_verdict",
        expected_schema_version=PAPER_STAGE_V2_PDF_REVIEW_VERDICT_SCHEMA_VERSION,
    )
    review_issue_packet_payload = _required_json(
        path=review_issue_packet_path,
        label="pdf_review_issue_packet",
        expected_schema_version=PAPER_STAGE_V2_PDF_REVIEW_ISSUE_PACKET_SCHEMA_VERSION,
    )
    compile_record_payload = _required_json(
        path=compile_record_path,
        label="compile_record",
        expected_schema_version=PAPER_STAGE_V2_COMPILE_RECORD_SCHEMA_VERSION,
    )
    if blocking_issue_count != len(blocking_issue_ids):
        raise RuntimeError("publish_gate_record_blocking_issue_ids_count_mismatch")
    if issue_count != _required_int_field(
        review_verdict_payload,
        label="pdf_review_verdict",
        field_name="issue_count",
        minimum=0,
    ):
        raise RuntimeError("publish_gate_record_issue_count_mismatch")
    if issue_count != _required_int_field(
        review_issue_packet_payload,
        label="pdf_review_issue_packet",
        field_name="issue_count",
        minimum=0,
    ):
        raise RuntimeError("publish_gate_record_issue_count_mismatch")
    if blocking_issue_count != _required_int_field(
        review_verdict_payload,
        label="pdf_review_verdict",
        field_name="blocking_issue_count",
        minimum=0,
    ):
        raise RuntimeError("publish_gate_record_blocking_issue_count_mismatch")
    if blocking_issue_count != _required_int_field(
        review_issue_packet_payload,
        label="pdf_review_issue_packet",
        field_name="blocking_issue_count",
        minimum=0,
    ):
        raise RuntimeError("publish_gate_record_blocking_issue_count_mismatch")
    if review_verdict != _required_text_field(
        review_verdict_payload,
        label="pdf_review_verdict",
        field_name="review_verdict",
    ).lower():
        raise RuntimeError("publish_gate_review_verdict_mismatch")
    if review_verdict != _required_text_field(
        review_issue_packet_payload,
        label="pdf_review_issue_packet",
        field_name="review_verdict",
    ).lower():
        raise RuntimeError("publish_gate_review_issue_packet_review_verdict_mismatch")
    if blocking_issue_ids != _required_string_list_field(
        review_verdict_payload,
        label="pdf_review_verdict",
        field_name="blocking_issue_ids",
    ):
        raise RuntimeError("publish_gate_record_blocking_issue_ids_mismatch")
    if blocking_issue_ids != _required_string_list_field(
        review_issue_packet_payload,
        label="pdf_review_issue_packet",
        field_name="blocking_issue_ids",
    ):
        raise RuntimeError("publish_gate_record_blocking_issue_ids_mismatch")

    review_verdict_pdf_path = Path(
        _required_text_field(
            review_verdict_payload,
            label="pdf_review_verdict",
            field_name="pdf_path",
        )
    )
    review_issue_packet_pdf_path = Path(
        _required_text_field(
            review_issue_packet_payload,
            label="pdf_review_issue_packet",
            field_name="pdf_path",
        )
    )
    _require_canonical_path(
        actual_path=review_verdict_pdf_path,
        expected_path=reviewed_pdf_path,
        error_code="publish_gate_review_verdict_pdf_path_mismatch",
    )
    _require_canonical_path(
        actual_path=review_issue_packet_pdf_path,
        expected_path=reviewed_pdf_path,
        error_code="publish_gate_issue_packet_pdf_path_mismatch",
    )
    if _required_text_field(
        review_verdict_payload,
        label="pdf_review_verdict",
        field_name="pdf_sha256",
    ) != reviewed_pdf_sha256:
        raise RuntimeError("publish_gate_review_verdict_pdf_sha_mismatch")
    if _required_text_field(
        review_issue_packet_payload,
        label="pdf_review_issue_packet",
        field_name="pdf_sha256",
    ) != reviewed_pdf_sha256:
        raise RuntimeError("publish_gate_issue_packet_pdf_sha_mismatch")

    compile_record_source_paper_path = Path(
        _required_text_field(
            compile_record_payload,
            label="compile_record",
            field_name="source_paper_path",
        )
    )
    active_pdf_path = Path(
        _required_text_field(
            compile_record_payload,
            label="compile_record",
            field_name="pdf_output_path",
        )
    )
    active_pdf_sha256 = _required_text_field(
        compile_record_payload,
        label="compile_record",
        field_name="pdf_output_sha256",
    )
    if _required_text_field(
        page_budget_record_payload,
        label="page_budget_record",
        field_name="page_budget_status",
    ) != "completed":
        raise RuntimeError("publish_gate_page_budget_record_not_completed")
    if _normalized_path(
        Path(
            _required_text_field(
                page_budget_record_payload,
                label="page_budget_record",
                field_name="compile_record_path",
            )
        )
    ) != _normalized_path(compile_record_path):
        raise RuntimeError("publish_gate_page_budget_record_compile_record_path_mismatch")
    if _required_text_field(
        page_budget_record_payload,
        label="page_budget_record",
        field_name="compile_record_sha256",
    ) != compile_record_sha256:
        raise RuntimeError("publish_gate_page_budget_record_compile_record_sha_mismatch")
    active_pdf_path = Path(
        _required_text_field(
            page_budget_record_payload,
            label="page_budget_record",
            field_name="pdf_output_path",
        )
    )
    active_pdf_sha256 = _required_text_field(
        page_budget_record_payload,
        label="page_budget_record",
        field_name="pdf_output_sha256",
    )
    _require_canonical_path(
        actual_path=compile_record_source_paper_path,
        expected_path=reviewed_paper_path,
        error_code="publish_gate_compile_record_source_paper_path_mismatch",
    )
    _require_canonical_path(
        actual_path=active_pdf_path,
        expected_path=reviewed_pdf_path,
        error_code="publish_gate_compile_record_pdf_output_path_mismatch",
    )
    if _required_text_field(
        compile_record_payload,
        label="compile_record",
        field_name="source_paper_sha256",
    ) != reviewed_paper_sha256:
        raise RuntimeError("publish_gate_compile_record_source_paper_sha_mismatch")
    if active_pdf_sha256 != reviewed_pdf_sha256:
        raise RuntimeError("publish_gate_compile_record_pdf_output_sha_mismatch")

    route_audit_payload = _required_json(
        path=route_audit_path,
        label="route_audit",
        expected_schema_version=PAPER_STAGE_V2_ROUTE_AUDIT_SCHEMA_VERSION,
    )
    if (
        _required_text_field(
            route_audit_payload,
            label="route_audit",
            field_name="status",
        )
        != "completed"
    ):
        raise RuntimeError("publish_gate_route_audit_not_completed")
    if (
        _required_text_field(
            route_audit_payload,
            label="route_audit",
            field_name="route_audit_status",
        )
        != "completed"
    ):
        raise RuntimeError("publish_gate_route_audit_status_mismatch")
    _require_canonical_path(
        actual_path=Path(
            _required_text_field(
                route_audit_payload,
                label="route_audit",
                field_name="route_audit_path",
            )
        ),
        expected_path=route_audit_path,
        error_code="publish_gate_route_audit_path_mismatch",
    )
    _require_canonical_path(
        actual_path=Path(
            _required_text_field(
                route_audit_payload,
                label="route_audit",
                field_name="publish_bundle_path",
            )
        ),
        expected_path=bundle_path,
        error_code="publish_gate_route_audit_publish_bundle_path_mismatch",
    )
    _require_canonical_path(
        actual_path=Path(
            _required_text_field(
                route_audit_payload,
                label="route_audit",
                field_name="publish_gate_output_path",
            )
        ),
        expected_path=publish_gate_output_path,
        error_code="publish_gate_route_audit_publish_gate_output_path_mismatch",
    )
    _require_canonical_path(
        actual_path=Path(
            _required_text_field(
                route_audit_payload,
                label="route_audit",
                field_name="review_blocked_patch_record_path",
            )
        ),
        expected_path=record_path,
        error_code="publish_gate_route_audit_record_path_mismatch",
    )
    if (
        _required_text_field(
            route_audit_payload,
            label="route_audit",
            field_name="review_verdict",
        ).lower()
        != review_verdict
    ):
        raise RuntimeError("publish_gate_route_audit_review_verdict_mismatch")
    if _required_bool_field(
        route_audit_payload,
        label="route_audit",
        field_name="patch_required",
    ) != patch_required:
        raise RuntimeError("publish_gate_route_audit_patch_required_mismatch")
    if _required_int_field(
        route_audit_payload,
        label="route_audit",
        field_name="issue_count",
        minimum=0,
    ) != issue_count:
        raise RuntimeError("publish_gate_route_audit_issue_count_mismatch")
    if _required_int_field(
        route_audit_payload,
        label="route_audit",
        field_name="blocking_issue_count",
        minimum=0,
    ) != blocking_issue_count:
        raise RuntimeError("publish_gate_route_audit_blocking_issue_count_mismatch")
    route_audit_decision_hint = _required_text_field(
        route_audit_payload,
        label="route_audit",
        field_name="publish_gate_decision_hint",
    )
    if route_audit_decision_hint not in {
        "published",
        "publish_blocked",
        "upstream_rework_required",
    }:
        raise RuntimeError("publish_gate_route_audit_decision_hint_mismatch")
    route_audit_reason_hint = _required_text_field(
        route_audit_payload,
        label="route_audit",
        field_name="publish_gate_reason_hint",
    )
    route_audit_objective_summary = _as_dict(route_audit_payload.get("objective_summary", {}))
    route_audit_publish_ready = bool(
        route_audit_objective_summary.get("publish_ready", True)
    )
    route_audit_repair_recommendation = _required_text_field(
        route_audit_payload,
        label="route_audit",
        field_name="repair_recommendation",
    )
    if route_audit_repair_recommendation not in {
        "none",
        "apply_review_blocked_patch_contract",
        "escalate_to_upstream_rework",
    }:
        raise RuntimeError("publish_gate_route_audit_repair_recommendation_mismatch")
    if route_audit_decision_hint == "published":
        if route_audit_repair_recommendation != "none" or not route_audit_publish_ready:
            raise RuntimeError("publish_gate_route_audit_decision_hint_mismatch")
    elif route_audit_decision_hint == "publish_blocked":
        if (
            route_audit_repair_recommendation != "apply_review_blocked_patch_contract"
            or not route_audit_publish_ready
        ):
            raise RuntimeError("publish_gate_route_audit_decision_hint_mismatch")
    elif route_audit_repair_recommendation != "escalate_to_upstream_rework":
        raise RuntimeError("publish_gate_route_audit_decision_hint_mismatch")

    active_contract_exists = contract_path.exists()
    contract_payload: dict[str, Any] = {}
    current_contract_sha256 = ""
    if active_contract_exists:
        if not record_contract_path_text:
            raise RuntimeError("publish_gate_active_contract_without_record_path")
        if not bundle_contract_path_text or not bundle_contract_sha256:
            raise RuntimeError("publish_gate_bundle_missing_contract_freeze")
        current_contract_sha256 = _sha256_file(contract_path)
        if current_contract_sha256 != bundle_contract_sha256:
            raise RuntimeError(
                "publish_gate_bundle_review_blocked_patch_contract_sha_mismatch"
            )
        contract_payload = _required_json(
            path=contract_path,
            label="review_blocked_patch_contract",
            expected_schema_version=PAPER_STAGE_V2_REVIEW_BLOCKED_PATCH_CONTRACT_SCHEMA_VERSION,
        )
        _require_canonical_path(
            actual_path=Path(
                _required_text_field(
                    contract_payload,
                    label="review_blocked_patch_contract",
                    field_name="pdf_review_bundle_path",
                )
            ),
            expected_path=pdf_review_bundle_path,
            error_code="publish_gate_contract_pdf_review_bundle_path_mismatch",
        )
        _require_canonical_path(
            actual_path=Path(
                _required_text_field(
                    contract_payload,
                    label="review_blocked_patch_contract",
                    field_name="review_verdict_path",
                )
            ),
            expected_path=review_verdict_path,
            error_code="publish_gate_contract_review_verdict_path_mismatch",
        )
        _require_canonical_path(
            actual_path=Path(
                _required_text_field(
                    contract_payload,
                    label="review_blocked_patch_contract",
                    field_name="review_issue_packet_path",
                )
            ),
            expected_path=review_issue_packet_path,
            error_code="publish_gate_contract_review_issue_packet_path_mismatch",
        )
        _require_canonical_path(
            actual_path=Path(
                _required_text_field(
                    contract_payload,
                    label="review_blocked_patch_contract",
                    field_name="compile_record_path",
                )
            ),
            expected_path=compile_record_path,
            error_code="publish_gate_contract_compile_record_path_mismatch",
        )
        _require_canonical_path(
            actual_path=Path(
                _required_text_field(
                    contract_payload,
                    label="review_blocked_patch_contract",
                    field_name="target_paper_path",
                )
            ),
            expected_path=reviewed_paper_path,
            error_code="publish_gate_contract_target_paper_path_mismatch",
        )
        _require_canonical_path(
            actual_path=Path(
                _required_text_field(
                    contract_payload,
                    label="review_blocked_patch_contract",
                    field_name="reviewed_pdf_path",
                )
            ),
            expected_path=reviewed_pdf_path,
            error_code="publish_gate_contract_reviewed_pdf_path_mismatch",
        )
        _require_canonical_path(
            actual_path=Path(
                _required_text_field(
                    contract_payload,
                    label="review_blocked_patch_contract",
                    field_name="page_budget_record_path",
                )
            ),
            expected_path=page_budget_record_path,
            error_code="publish_gate_contract_page_budget_record_path_mismatch",
        )
        if _required_text_field(
            contract_payload,
            label="review_blocked_patch_contract",
            field_name="pdf_review_bundle_sha256",
        ) != current_pdf_review_bundle_sha256:
            raise RuntimeError("publish_gate_contract_pdf_review_bundle_sha_mismatch")
        if _required_text_field(
            contract_payload,
            label="review_blocked_patch_contract",
            field_name="review_verdict_sha256",
        ) != review_verdict_sha256:
            raise RuntimeError("publish_gate_contract_review_verdict_sha_mismatch")
        if _required_text_field(
            contract_payload,
            label="review_blocked_patch_contract",
            field_name="review_issue_packet_sha256",
        ) != (
            review_issue_packet_sha256
        ):
            raise RuntimeError("publish_gate_contract_review_issue_packet_sha_mismatch")
        if _required_text_field(
            contract_payload,
            label="review_blocked_patch_contract",
            field_name="compile_record_sha256",
        ) != compile_record_sha256:
            raise RuntimeError("publish_gate_contract_compile_record_sha_mismatch")
        if _required_text_field(
            contract_payload,
            label="review_blocked_patch_contract",
            field_name="target_paper_sha256",
        ) != reviewed_paper_sha256:
            raise RuntimeError("publish_gate_contract_target_paper_sha_mismatch")
        if _required_text_field(
            contract_payload,
            label="review_blocked_patch_contract",
            field_name="reviewed_pdf_sha256",
        ) != reviewed_pdf_sha256:
            raise RuntimeError("publish_gate_contract_reviewed_pdf_sha_mismatch")
        if _required_text_field(
            contract_payload,
            label="review_blocked_patch_contract",
            field_name="page_budget_record_sha256",
        ) != current_page_budget_record_sha256:
            raise RuntimeError("publish_gate_contract_page_budget_record_sha_mismatch")
        contract_blocking_issue_ids = _required_string_list_field(
            contract_payload,
            label="review_blocked_patch_contract",
            field_name="blocking_issue_ids",
        )
        if blocking_issue_ids != contract_blocking_issue_ids:
            raise RuntimeError("publish_gate_contract_blocking_issue_ids_mismatch")
        if _required_text_field(
            contract_payload,
            label="review_blocked_patch_contract",
            field_name="mutation_mode",
        ) != "patch-request-only":
            raise RuntimeError("publish_gate_contract_mutation_mode_mismatch")
        if _required_string_list_field(
            contract_payload,
            label="review_blocked_patch_contract",
            field_name="required_followup_subflows",
        ) != [
            "writeup_compile",
            "page_budget_adjustment_loop",
            "light_content_review",
            "render_capture",
            "pdf_review",
        ]:
            raise RuntimeError("publish_gate_contract_required_followup_mismatch")
        blocking_issues = _required_dict_list_field(
            contract_payload,
            label="review_blocked_patch_contract",
            field_name="blocking_issues",
        )
        issue_handoffs = _required_dict_list_field(
            contract_payload,
            label="review_blocked_patch_contract",
            field_name="issue_handoffs",
        )
        blocking_issue_row_ids = [
            _required_text_field(
                row,
                label="review_blocked_patch_contract.blocking_issues",
                field_name="issue_id",
            )
            for row in blocking_issues
        ]
        issue_handoff_ids = []
        for row in issue_handoffs:
            issue_handoff_ids.append(
                _required_text_field(
                    row,
                    label="review_blocked_patch_contract.issue_handoffs",
                    field_name="issue_id",
                )
            )
            _required_text_field(
                row,
                label="review_blocked_patch_contract.issue_handoffs",
                field_name="required_action",
            )
        if blocking_issue_row_ids != contract_blocking_issue_ids:
            raise RuntimeError("publish_gate_contract_blocking_issues_mismatch")
        if issue_handoff_ids != contract_blocking_issue_ids:
            raise RuntimeError("publish_gate_contract_issue_handoffs_mismatch")
    elif bundle_contract_path_text or bundle_contract_sha256:
        raise RuntimeError("publish_gate_bundle_contract_freeze_without_contract")

    route_audit_contract_path_text = _required_text_field(
        route_audit_payload,
        label="route_audit",
        field_name="review_blocked_patch_contract_path",
        allow_empty=True,
    )
    if record_contract_path_text:
        _require_canonical_path(
            actual_path=Path(route_audit_contract_path_text),
            expected_path=contract_path,
            error_code="publish_gate_route_audit_contract_path_mismatch",
        )
    elif route_audit_contract_path_text:
        raise RuntimeError("publish_gate_route_audit_contract_path_unexpected")
    route_audit_lineage_summary = _as_dict(
        route_audit_payload.get("active_version_lineage_summary", {})
    )
    if _as_text(
        route_audit_lineage_summary.get("review_blocked_patch_record_sha256", "")
    ) != current_record_sha256:
        raise RuntimeError("publish_gate_route_audit_record_sha_mismatch")
    if _as_text(route_audit_lineage_summary.get("pdf_review_bundle_sha256", "")) != (
        current_pdf_review_bundle_sha256
    ):
        raise RuntimeError("publish_gate_route_audit_pdf_review_bundle_sha_mismatch")
    if _as_text(route_audit_lineage_summary.get("review_verdict_sha256", "")) != (
        review_verdict_sha256
    ):
        raise RuntimeError("publish_gate_route_audit_review_verdict_sha_mismatch")
    if _as_text(route_audit_lineage_summary.get("review_issue_packet_sha256", "")) != (
        review_issue_packet_sha256
    ):
        raise RuntimeError("publish_gate_route_audit_review_issue_packet_sha_mismatch")
    if _as_text(route_audit_lineage_summary.get("compile_record_sha256", "")) != (
        compile_record_sha256
    ):
        raise RuntimeError("publish_gate_route_audit_compile_record_sha_mismatch")
    if _as_text(route_audit_lineage_summary.get("page_budget_record_sha256", "")) != (
        current_page_budget_record_sha256
    ):
        raise RuntimeError("publish_gate_route_audit_page_budget_record_sha_mismatch")
    if _as_text(route_audit_lineage_summary.get("reviewed_paper_sha256", "")) != (
        reviewed_paper_sha256
    ):
        raise RuntimeError("publish_gate_route_audit_reviewed_paper_sha_mismatch")
    if _as_text(route_audit_lineage_summary.get("reviewed_pdf_sha256", "")) != (
        reviewed_pdf_sha256
    ):
        raise RuntimeError("publish_gate_route_audit_reviewed_pdf_sha_mismatch")
    route_audit_contract_sha256 = _as_text(
        route_audit_lineage_summary.get("review_blocked_patch_contract_sha256", "")
    )
    if active_contract_exists:
        if route_audit_contract_sha256 != current_contract_sha256:
            raise RuntimeError("publish_gate_route_audit_contract_sha_mismatch")
    elif route_audit_contract_sha256:
        raise RuntimeError("publish_gate_route_audit_contract_sha_unexpected")

    return {
        "bundle_path": bundle_path,
        "route_audit_path": route_audit_path,
        "route_audit_sha256": current_route_audit_sha256,
        "record_path": record_path,
        "record_sha256": current_record_sha256,
        "record_payload": record_payload,
        "pdf_review_bundle_path": pdf_review_bundle_path,
        "pdf_review_bundle_sha256": current_pdf_review_bundle_sha256,
        "review_verdict": review_verdict,
        "patch_required": patch_required,
        "issue_count": issue_count,
        "blocking_issue_count": blocking_issue_count,
        "blocking_issue_ids": blocking_issue_ids,
        "review_verdict_path": review_verdict_path,
        "review_verdict_sha256": review_verdict_sha256,
        "review_issue_packet_path": review_issue_packet_path,
        "review_issue_packet_sha256": review_issue_packet_sha256,
        "compile_record_path": compile_record_path,
        "compile_record_sha256": compile_record_sha256,
        "page_budget_record_path": page_budget_record_path,
        "page_budget_record_sha256": current_page_budget_record_sha256,
        "reviewed_paper_path": reviewed_paper_path,
        "reviewed_paper_sha256": reviewed_paper_sha256,
        "reviewed_pdf_path": reviewed_pdf_path,
        "reviewed_pdf_sha256": reviewed_pdf_sha256,
        "record_contract_path_text": record_contract_path_text,
        "active_contract_path": contract_path,
        "active_contract_exists": active_contract_exists,
        "contract_payload": contract_payload,
        "route_audit_decision_hint": route_audit_decision_hint,
        "route_audit_reason_hint": route_audit_reason_hint,
        "route_audit_repair_recommendation": route_audit_repair_recommendation,
        "route_audit_objective_summary": route_audit_objective_summary,
        "route_audit_publish_ready": route_audit_publish_ready,
        "publish_gate_output_path": publish_gate_output_path,
    }


def run_publish_gate(*, paths: dict[str, Path]) -> dict[str, Any]:
    cleanup_publish_gate_outputs(paths=paths)
    bundle = _bundle_payload(Path(paths["publish_bundle_path"]))
    loaded = _load_inputs(bundle, paths=paths)

    gate_decision = loaded["route_audit_decision_hint"]
    published = False
    if gate_decision == "published":
        if loaded["patch_required"]:
            raise RuntimeError("publish_gate_pass_with_patch_required")
        if loaded["blocking_issue_count"] != 0:
            raise RuntimeError("publish_gate_pass_with_blocking_issues")
        if loaded["record_contract_path_text"]:
            raise RuntimeError("publish_gate_pass_with_contract_path")
        if loaded["active_contract_exists"]:
            raise RuntimeError("publish_gate_pass_with_active_contract")
        if not loaded["route_audit_publish_ready"]:
            raise RuntimeError("publish_gate_route_audit_decision_hint_mismatch")
        published = True
    elif gate_decision == "publish_blocked":
        if not loaded["patch_required"]:
            raise RuntimeError("publish_gate_revise_without_patch_required")
        if loaded["blocking_issue_count"] <= 0:
            raise RuntimeError("publish_gate_revise_without_blocking_issues")
        if (
            not loaded["record_contract_path_text"]
            or not loaded["active_contract_exists"]
            or not loaded["contract_payload"]
        ):
            raise RuntimeError("publish_gate_revise_without_contract")
        if not loaded["route_audit_publish_ready"]:
            raise RuntimeError("publish_gate_route_audit_decision_hint_mismatch")
    elif gate_decision == "upstream_rework_required":
        if loaded["route_audit_publish_ready"]:
            raise RuntimeError("publish_gate_route_audit_decision_hint_mismatch")
    else:
        raise RuntimeError("publish_gate_route_audit_decision_hint_mismatch")

    reason = loaded["route_audit_reason_hint"].strip() or (
        "published" if gate_decision == "published" else "publish_blocked_by_review"
    )
    if gate_decision == "published":
        summary = "Published. The final V2 gate authorized the canonical paper and PDF."
    elif gate_decision == "publish_blocked":
        summary = (
            "Publish blocked. Blocking PDF review issues remain active in the V2 patch contract."
        )
    else:
        summary = (
            "Upstream rework required. The scientific/content objective summary is not publish-ready even though the terminal gate consumed the frozen route-audit handoff."
        )
    publish_gate_payload = {
        "schema_version": PAPER_STAGE_V2_PUBLISH_GATE_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "gate_decision": gate_decision,
        "success": published,
        "published": published,
        "reason": reason,
        "route_audit_path": str(loaded["route_audit_path"]),
        "route_audit_sha256": loaded["route_audit_sha256"],
        "route_audit_decision_hint": loaded["route_audit_decision_hint"],
        "route_audit_repair_recommendation": loaded["route_audit_repair_recommendation"],
        "objective_summary": dict(loaded["route_audit_objective_summary"]),
        "review_verdict": loaded["review_verdict"],
        "patch_required": bool(loaded["patch_required"]),
        "issue_count": int(loaded["issue_count"]),
        "blocking_issue_count": int(loaded["blocking_issue_count"]),
        "blocking_issue_ids": list(loaded["blocking_issue_ids"]),
        "review_blocked_patch_record_path": str(loaded["record_path"]),
        "review_blocked_patch_record_sha256": loaded["record_sha256"],
        "review_blocked_patch_contract_path": (
            str(loaded["active_contract_path"]) if loaded["active_contract_exists"] else ""
        ),
        "pdf_review_bundle_path": str(loaded["pdf_review_bundle_path"]),
        "pdf_review_bundle_sha256": loaded["pdf_review_bundle_sha256"],
        "review_verdict_path": str(loaded["review_verdict_path"]),
        "review_verdict_sha256": loaded["review_verdict_sha256"],
        "review_issue_packet_path": str(loaded["review_issue_packet_path"]),
        "review_issue_packet_sha256": loaded["review_issue_packet_sha256"],
        "compile_record_path": str(loaded["compile_record_path"]),
        "compile_record_sha256": loaded["compile_record_sha256"],
        "page_budget_record_path": str(loaded["page_budget_record_path"]),
        "page_budget_record_sha256": loaded["page_budget_record_sha256"],
        "paper_path": str(loaded["reviewed_paper_path"]),
        "paper_sha256": loaded["reviewed_paper_sha256"],
        "pdf_path": str(loaded["reviewed_pdf_path"]),
        "pdf_sha256": loaded["reviewed_pdf_sha256"],
        "summary": summary,
        "completed_at": _utc_now_iso(),
    }
    atomic_write_json(
        loaded["publish_gate_output_path"],
        publish_gate_payload,
        ensure_ascii=False,
        indent=2,
    )
    return {
        "bundle_payload": bundle,
        "gate_decision": gate_decision,
        "published": published,
        "reason": reason,
        "publish_gate_path": str(loaded["publish_gate_output_path"]),
        "publish_blocking_issue_count": int(loaded["blocking_issue_count"]),
        "review_blocked_patch_contract_path": (
            str(loaded["active_contract_path"]) if loaded["active_contract_exists"] else ""
        ),
        "output_files": [str(loaded["publish_gate_output_path"])],
        "completion_contract_satisfied": loaded["publish_gate_output_path"].exists(),
    }
