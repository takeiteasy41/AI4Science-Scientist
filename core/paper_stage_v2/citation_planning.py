from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Any

from core.atomic_persistence import atomic_write_json
from core.paper_section_normalization import SIX_SECTION_ORDER

from .contracts import (
    PAPER_STAGE_V2_CLAIM_INDEX_SCHEMA_VERSION,
    PAPER_STAGE_V2_CITATION_CANDIDATE_SET_SCHEMA_VERSION,
    PAPER_STAGE_V2_CITATION_PLANNING_BUNDLE_SCHEMA_VERSION,
    PAPER_STAGE_V2_EVIDENCE_INDEX_SCHEMA_VERSION,
    PAPER_STAGE_V2_FIGURE_INVENTORY_SCHEMA_VERSION,
    PAPER_STAGE_V2_IMPL,
    PAPER_STAGE_V2_PAPER_CONTEXT_COMPACT_SCHEMA_VERSION,
    PAPER_STAGE_V2_PAPER_PLAN_SCHEMA_VERSION,
    PAPER_STAGE_V2_PLANNER_INPUT_BUNDLE_SCHEMA_VERSION,
    PAPER_STAGE_V2_REFERENCE_LAYOUT_PROFILE_SCHEMA_VERSION,
    PAPER_STAGE_V2_SECTION_SOURCE_PACKET_SCHEMA_VERSION,
    PAPER_STAGE_V2_TABLE_INVENTORY_SCHEMA_VERSION,
    PAPER_STAGE_V2_WRITER_DRAFT_BUNDLE_SCHEMA_VERSION,
)
from .governance import (
    assert_governance_input_paths_match,
    assert_governance_summary_match,
    load_and_validate_governance_inputs,
)
from .paper_plan import validate_paper_plan_payload


APPENDIX_SECTION_ID = "appendix"
MAIN_SECTION_IDS = tuple(SIX_SECTION_ORDER)
VALID_SECTION_IDS = set(MAIN_SECTION_IDS) | {APPENDIX_SECTION_ID}
DEFAULT_CITATION_SECTION_ID = "related_work"
RESOLVABLE_METADATA_FIELDS = (
    "doi",
    "arxiv_id",
    "pmid",
    "openalex_id",
    "semantic_scholar_id",
    "corpus_id",
    "url",
)


def _as_dict(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return list(value) if isinstance(value, list) else []


def _as_text(value: Any, default: str = "") -> str:
    text = str(value or default).strip()
    return text or default


def _normalize_string_list(value: Any) -> list[str]:
    rows: list[str] = []
    for item in _as_list(value):
        text = _as_text(item)
        if text and text not in rows:
            rows.append(text)
    return rows


def _read_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _sha256_payload(payload: Any) -> str:
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _cleanup_output(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except Exception:
        pass


def cleanup_citation_planning_outputs(*, paths: dict[str, Path]) -> None:
    _cleanup_output(Path(paths["citation_candidate_set_path"]))
    _cleanup_output(Path(paths["writer_draft_bundle_path"]))
    scoped_packet_dir = Path(paths["planner_dir"]) / "writer_scoped_section_packets"
    if scoped_packet_dir.exists():
        shutil.rmtree(scoped_packet_dir, ignore_errors=True)


def _require_string(payload: dict[str, Any], field_name: str, prefix: str) -> str:
    text = _as_text(payload.get(field_name, ""))
    if not text:
        raise RuntimeError(f"{prefix}:missing_required_field:{field_name}")
    return text


def _required_json(
    path: Path,
    *,
    label: str,
    expected_schema_version: str,
) -> dict[str, Any]:
    payload = _read_json(path)
    if not payload:
        raise RuntimeError(f"citation_planning_missing_or_invalid_input:{label}")
    if _as_text(payload.get("schema_version", "")) != expected_schema_version:
        raise RuntimeError(
            "citation_planning_schema_mismatch:"
            f"{label}:{_as_text(payload.get('schema_version', '')) or 'missing'}"
        )
    return payload


def _bundle_payload(path: Path) -> dict[str, Any]:
    payload = _read_json(path)
    if not payload:
        raise RuntimeError(f"citation_planning_missing_or_invalid_bundle:{path.name}")
    if (
        _as_text(payload.get("schema_version", ""))
        != PAPER_STAGE_V2_CITATION_PLANNING_BUNDLE_SCHEMA_VERSION
    ):
        raise RuntimeError(
            "citation_planning_bundle_schema_mismatch:"
            f"{_as_text(payload.get('schema_version', '')) or 'missing'}"
        )
    return payload


def _bundle_required_json(
    bundle_payload: dict[str, Any],
    *,
    field_name: str,
    expected_schema_version: str,
) -> dict[str, Any]:
    path = Path(_require_string(bundle_payload, field_name, "citation_planning_bundle"))
    if not path.exists():
        raise RuntimeError(f"citation_planning_missing_or_invalid_input:{field_name}")
    return _required_json(path, label=field_name, expected_schema_version=expected_schema_version)


def _section_packet_paths(
    bundle_payload: dict[str, Any],
) -> dict[str, Path]:
    packet_paths = (
        bundle_payload.get("section_source_packet_paths", {})
        if isinstance(bundle_payload.get("section_source_packet_paths", {}), dict)
        else {}
    )
    resolved: dict[str, Path] = {}
    for section_id in MAIN_SECTION_IDS:
        path_text = _as_text(packet_paths.get(section_id, ""))
        if not path_text:
            raise RuntimeError(
                f"citation_planning_missing_section_packet_path:{section_id}"
            )
        path = Path(path_text)
        if not path.exists():
            raise RuntimeError(
                f"citation_planning_missing_section_packet_path:{section_id}"
            )
        resolved[section_id] = path
    appendix_path = Path(
        _require_string(bundle_payload, "appendix_packet_path", "citation_planning_bundle")
    )
    if not appendix_path.exists():
        raise RuntimeError("citation_planning_missing_section_packet_path:appendix")
    resolved[APPENDIX_SECTION_ID] = appendix_path
    return resolved


def _portable_path_text(value: Path | str) -> str:
    return str(value).replace("\\", "/")


def _current_materialized_input_sha256(
    bundle_payload: dict[str, Any],
) -> dict[str, Any]:
    section_packet_sha256 = {
        section_id: _sha256_payload(
            _required_json(
                path,
                label=f"{section_id}_packet",
                expected_schema_version=PAPER_STAGE_V2_SECTION_SOURCE_PACKET_SCHEMA_VERSION,
            )
        )
        for section_id, path in _section_packet_paths(bundle_payload).items()
    }
    return {
        "paper_context_compact_json": _sha256_payload(
            _bundle_required_json(
                bundle_payload,
                field_name="paper_context_compact_path",
                expected_schema_version=PAPER_STAGE_V2_PAPER_CONTEXT_COMPACT_SCHEMA_VERSION,
            )
        ),
        "claim_index_json": _sha256_payload(
            _bundle_required_json(
                bundle_payload,
                field_name="claim_index_path",
                expected_schema_version=PAPER_STAGE_V2_CLAIM_INDEX_SCHEMA_VERSION,
            )
        ),
        "evidence_index_json": _sha256_payload(
            _bundle_required_json(
                bundle_payload,
                field_name="evidence_index_path",
                expected_schema_version=PAPER_STAGE_V2_EVIDENCE_INDEX_SCHEMA_VERSION,
            )
        ),
        "figure_inventory_json": _sha256_payload(
            _bundle_required_json(
                bundle_payload,
                field_name="figure_inventory_path",
                expected_schema_version=PAPER_STAGE_V2_FIGURE_INVENTORY_SCHEMA_VERSION,
            )
        ),
        "table_inventory_json": _sha256_payload(
            _bundle_required_json(
                bundle_payload,
                field_name="table_inventory_path",
                expected_schema_version=PAPER_STAGE_V2_TABLE_INVENTORY_SCHEMA_VERSION,
            )
        ),
        "reference_layout_profile_json": _sha256_payload(
            _bundle_required_json(
                bundle_payload,
                field_name="reference_layout_profile_path",
                expected_schema_version=PAPER_STAGE_V2_REFERENCE_LAYOUT_PROFILE_SCHEMA_VERSION,
            )
        ),
        "section_packet_sha256": section_packet_sha256,
    }


def _validate_bundle_source_of_truth(bundle_payload: dict[str, Any]) -> None:
    if _as_text(bundle_payload.get("source_of_truth_mode", "")) != (
        "frozen_step5_writeup_inputs"
    ):
        raise RuntimeError("citation_planning_bundle_source_of_truth_mode_invalid")
    if not _as_text(bundle_payload.get("artifact_set_freeze_anchor_sha256", "")):
        raise RuntimeError("citation_planning_bundle_artifact_set_freeze_anchor_missing")
    freeze_metadata = _as_dict(bundle_payload.get("freeze_metadata", {}))
    if not freeze_metadata:
        raise RuntimeError("citation_planning_bundle_freeze_metadata_missing")
    if _as_text(freeze_metadata.get("source", "")) != "writeup_input_materialization":
        raise RuntimeError("citation_planning_bundle_freeze_metadata_source_invalid")
    if _as_text(freeze_metadata.get("freeze_sha256", "")) != _as_text(
        bundle_payload.get("artifact_set_freeze_anchor_sha256", "")
    ):
        raise RuntimeError("citation_planning_bundle_freeze_metadata_anchor_mismatch")
    for field_name in ("writeup_inputs_manifest_path", "writeup_inputs_bundle_path"):
        path = Path(_require_string(bundle_payload, field_name, "citation_planning_bundle"))
        if not path.exists():
            raise RuntimeError(
                f"citation_planning_bundle_missing_path:{field_name}"
            )
    direct_source_paths = _as_dict(bundle_payload.get("direct_source_canonical_paths", {}))
    direct_source_sha256 = _as_dict(bundle_payload.get("direct_source_sha256", {}))
    if not direct_source_paths or not direct_source_sha256:
        raise RuntimeError("citation_planning_bundle_direct_source_contract_missing")
    for source_key, path_text in direct_source_paths.items():
        expected_sha = _as_text(direct_source_sha256.get(source_key, ""))
        if not expected_sha:
            raise RuntimeError(
                f"citation_planning_bundle_direct_source_sha_missing:{source_key}"
            )
        path = Path(_as_text(path_text))
        if not path.exists():
            raise RuntimeError(
                f"citation_planning_bundle_direct_source_missing:{source_key}"
            )
        if _sha256_file(path) != expected_sha:
            raise RuntimeError(
                f"citation_planning_bundle_direct_source_sha_mismatch:{source_key}"
            )
    expected_materialized = _as_dict(bundle_payload.get("materialized_input_sha256", {}))
    actual_materialized = _current_materialized_input_sha256(bundle_payload)
    for field_name in (
        "paper_context_compact_json",
        "claim_index_json",
        "evidence_index_json",
        "figure_inventory_json",
        "table_inventory_json",
        "reference_layout_profile_json",
    ):
        if _as_text(expected_materialized.get(field_name, "")) != _as_text(
            actual_materialized.get(field_name, "")
        ):
            raise RuntimeError(
                f"citation_planning_bundle_materialized_sha_mismatch:{field_name}"
            )
    expected_section_sha = _as_dict(expected_materialized.get("section_packet_sha256", {}))
    actual_section_sha = _as_dict(actual_materialized.get("section_packet_sha256", {}))
    for section_id in (*MAIN_SECTION_IDS, APPENDIX_SECTION_ID):
        if _as_text(expected_section_sha.get(section_id, "")) != _as_text(
            actual_section_sha.get(section_id, "")
        ):
            raise RuntimeError(
                f"citation_planning_bundle_section_packet_sha_mismatch:{section_id}"
            )


def _normalize_author_list(value: Any) -> list[str]:
    if isinstance(value, str):
        parts = re.split(r"[;,]", value)
        return [part.strip() for part in parts if part.strip()]
    return _normalize_string_list(value)


def _coerce_year(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return value if 1800 <= value <= 2100 else 0
    text = _as_text(value)
    if not text:
        return 0
    match = re.search(r"(19|20)\d{2}", text)
    if not match:
        return 0
    year = int(match.group(0))
    return year if 1800 <= year <= 2100 else 0


def _normalize_section_ids(value: Any) -> list[str]:
    normalized = [
        section_id
        for section_id in _normalize_string_list(value)
        if section_id in VALID_SECTION_IDS
    ]
    return normalized or [DEFAULT_CITATION_SECTION_ID]


def _resolver_metadata(raw_row: dict[str, Any]) -> dict[str, str]:
    return {
        field_name: _as_text(raw_row.get(field_name, ""))
        for field_name in RESOLVABLE_METADATA_FIELDS
    }


def _candidate_id(raw_row: dict[str, Any], *, title: str, year: int) -> str:
    for field_name in ("candidate_id", "citation_id", "paper_id"):
        text = _as_text(raw_row.get(field_name, ""))
        if text:
            return text
    for field_name in RESOLVABLE_METADATA_FIELDS:
        text = _as_text(raw_row.get(field_name, ""))
        if text:
            return re.sub(r"[^A-Za-z0-9._-]+", "_", f"{field_name}_{text}").strip("_")
    slug_source = f"{title}_{year or 'unknown'}"
    slug = re.sub(r"[^A-Za-z0-9._-]+", "_", slug_source).strip("_")
    return slug or "citation_candidate"


def _normalize_candidate_row(
    raw_row: dict[str, Any],
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    title = _as_text(raw_row.get("title", "")) or _as_text(raw_row.get("paper_title", ""))
    authors = _normalize_author_list(
        raw_row.get("authors", raw_row.get("author_list", raw_row.get("author_names", [])))
    )
    venue = (
        _as_text(raw_row.get("venue", ""))
        or _as_text(raw_row.get("journal", ""))
        or _as_text(raw_row.get("booktitle", ""))
        or _as_text(raw_row.get("publication_venue", ""))
    )
    year = _coerce_year(raw_row.get("year", raw_row.get("publication_year", "")))
    metadata = _resolver_metadata(raw_row)
    metadata_resolvable = any(metadata.values())
    eligible_section_ids = _normalize_section_ids(
        raw_row.get(
            "eligible_section_ids",
            raw_row.get("section_ids", raw_row.get("sections", [])),
        )
    )
    candidate_id = _candidate_id(raw_row, title=title, year=year)
    rationale = (
        _as_text(raw_row.get("grounding_rationale", ""))
        or _as_text(raw_row.get("rationale", ""))
        or _as_text(raw_row.get("why_relevant", ""))
        or f"Grounded for {', '.join(eligible_section_ids)} from frozen metadata."
    )
    missing_fields = [
        field_name
        for field_name, value in (
            ("title", title),
            ("authors", authors),
            ("venue", venue),
            ("year", year),
        )
        if not value
    ]
    if not metadata_resolvable:
        missing_fields.append("resolvable_metadata")
    if missing_fields:
        return None, {
            "candidate_id": candidate_id,
            "source_pointer": _as_text(raw_row.get("source_pointer", "")),
            "rejection_reasons": missing_fields,
        }
    return {
        "candidate_id": candidate_id,
        "title": title,
        "authors": authors,
        "year": year,
        "venue": venue,
        "doi": metadata["doi"],
        "arxiv_id": metadata["arxiv_id"],
        "pmid": metadata["pmid"],
        "openalex_id": metadata["openalex_id"],
        "semantic_scholar_id": metadata["semantic_scholar_id"],
        "corpus_id": metadata["corpus_id"],
        "url": metadata["url"],
        "eligible_section_ids": eligible_section_ids,
        "grounding_rationale": rationale,
        "source_pointer": _as_text(raw_row.get("source_pointer", "")),
        "source_priority": _as_text(raw_row.get("source_priority", "")),
        "metadata_resolvable": True,
    }, None


def _section_candidate_allocations(
    *,
    section_order: list[str],
    citation_candidates: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    allocations: list[dict[str, Any]] = []
    for section_id in section_order:
        candidate_ids = [
            _as_text(row.get("candidate_id", ""))
            for row in citation_candidates
            if section_id in _normalize_string_list(row.get("eligible_section_ids", []))
        ]
        allocations.append(
            {
                "section_id": section_id,
                "candidate_ids": [candidate_id for candidate_id in candidate_ids if candidate_id],
                "allocation_rationale": (
                    f"Frozen citation candidates available for {section_id}."
                    if candidate_ids
                    else f"No grounded citation candidates were frozen for {section_id}."
                ),
            }
        )
    return allocations


def _allowed_writer_packet_ids_by_section(paper_plan: dict[str, Any]) -> dict[str, dict[str, set[str]]]:
    allowed = {
        section_id: {
            "claim_ids": set(),
            "evidence_ids": set(),
            "figure_ids": set(),
            "table_ids": set(),
        }
        for section_id in MAIN_SECTION_IDS
    }
    for row in _as_list(paper_plan.get("section_execution_plan", [])):
        if not isinstance(row, dict):
            continue
        section_id = _as_text(row.get("section_id", ""))
        if section_id not in allowed:
            continue
        allowed[section_id]["claim_ids"].update(
            _normalize_string_list(row.get("required_claim_ids", []))
        )
        allowed[section_id]["evidence_ids"].update(
            _normalize_string_list(row.get("required_evidence_ids", []))
        )
        allowed[section_id]["evidence_ids"].update(
            _normalize_string_list(row.get("summary_evidence_ids", []))
        )
        allowed[section_id]["figure_ids"].update(
            _normalize_string_list(row.get("required_figure_ids", []))
        )
        allowed[section_id]["table_ids"].update(
            _normalize_string_list(row.get("required_table_ids", []))
        )
    return allowed


def _filter_scoped_packet_rows(
    rows: Any,
    *,
    id_field: str,
    allowed_ids: set[str],
) -> list[dict[str, Any]]:
    scoped_rows: list[dict[str, Any]] = []
    for row in _as_list(rows):
        if not isinstance(row, dict):
            continue
        row_id = _as_text(row.get(id_field, ""))
        if row_id and row_id in allowed_ids:
            scoped_rows.append(dict(row))
    return scoped_rows


def _writer_scoped_packet_payload(
    *,
    source_packet: dict[str, Any],
    section_id: str,
    allowed_ids: dict[str, set[str]],
) -> dict[str, Any]:
    scoped_payload = dict(source_packet)
    scoped_payload["claim_rows"] = _filter_scoped_packet_rows(
        source_packet.get("claim_rows", []),
        id_field="claim_id",
        allowed_ids=allowed_ids["claim_ids"],
    )
    scoped_payload["evidence_rows"] = _filter_scoped_packet_rows(
        source_packet.get("evidence_rows", []),
        id_field="evidence_id",
        allowed_ids=allowed_ids["evidence_ids"],
    )
    scoped_payload["figure_rows"] = _filter_scoped_packet_rows(
        source_packet.get("figure_rows", []),
        id_field="figure_id",
        allowed_ids=allowed_ids["figure_ids"],
    )
    scoped_payload["table_rows"] = _filter_scoped_packet_rows(
        source_packet.get("table_rows", []),
        id_field="figure_id",
        allowed_ids=allowed_ids["table_ids"],
    )
    scoped_payload["writer_scope"] = {
        "scope_owner": "paper_plan.section_execution_plan",
        "section_id": section_id,
        "allowed_claim_ids": sorted(allowed_ids["claim_ids"]),
        "allowed_evidence_ids": sorted(allowed_ids["evidence_ids"]),
        "allowed_figure_ids": sorted(allowed_ids["figure_ids"]),
        "allowed_table_ids": sorted(allowed_ids["table_ids"]),
        "source_section_packet_path": _as_text(
            source_packet.get("source_section_packet_path", "")
        ),
    }
    return scoped_payload


def _materialize_writer_scoped_section_packets(
    *,
    paths: dict[str, Path],
    citation_bundle: dict[str, Any],
    paper_plan: dict[str, Any],
) -> tuple[dict[str, str], dict[str, str]]:
    packet_paths = _section_packet_paths(citation_bundle)
    scoped_dir = Path(paths["planner_dir"]) / "writer_scoped_section_packets"
    scoped_dir.mkdir(parents=True, exist_ok=True)
    allowed_by_section = _allowed_writer_packet_ids_by_section(paper_plan)
    scoped_paths: dict[str, str] = {}
    scoped_sha256: dict[str, str] = {}
    for section_id in MAIN_SECTION_IDS:
        source_packet = _required_json(
            packet_paths[section_id],
            label=f"{section_id}_packet",
            expected_schema_version=PAPER_STAGE_V2_SECTION_SOURCE_PACKET_SCHEMA_VERSION,
        )
        source_packet["source_section_packet_path"] = str(packet_paths[section_id])
        scoped_packet = _writer_scoped_packet_payload(
            source_packet=source_packet,
            section_id=section_id,
            allowed_ids=allowed_by_section[section_id],
        )
        scoped_path = scoped_dir / f"{section_id}.json"
        atomic_write_json(scoped_path, scoped_packet, ensure_ascii=False, indent=2)
        scoped_paths[section_id] = str(scoped_path)
        scoped_sha256[section_id] = _sha256_payload(scoped_packet)
    return scoped_paths, scoped_sha256


def _citation_count_minimum(governance_inputs: dict[str, Any]) -> int:
    submission_readiness_contract = _as_dict(
        governance_inputs.get("submission_readiness_contract", {})
    )
    core_artifact_minimums = _as_dict(
        submission_readiness_contract.get("core_artifact_minimums", {})
    )
    return int(
        core_artifact_minimums.get("body_distinct_citation_count_minimum", 0) or 0
    )


def validate_citation_candidate_set_payload(
    payload: dict[str, Any],
    *,
    error_prefix: str = "citation_candidate_set_contract_invalid",
    require_existing_paths: bool = False,
    expected_planner_input_bundle_path: str | None = None,
    expected_writeup_inputs_bundle_path: str | None = None,
    expected_citation_planning_bundle_path: str | None = None,
) -> None:
    if not isinstance(payload, dict):
        raise RuntimeError(f"{error_prefix}:payload_not_object")
    if (
        _as_text(payload.get("schema_version", ""))
        != PAPER_STAGE_V2_CITATION_CANDIDATE_SET_SCHEMA_VERSION
    ):
        raise RuntimeError(f"{error_prefix}:schema_version")
    for field_name in (
        "governance_input_paths",
        "governance_summary",
        "planner_input_bundle_path",
        "planner_input_bundle_sha256",
        "paper_plan_path",
        "paper_plan_sha256",
        "writeup_inputs_bundle_path",
        "writeup_inputs_bundle_sha256",
        "citation_planning_bundle_path",
        "citation_planning_bundle_sha256",
        "source_of_truth_mode",
        "artifact_set_freeze_anchor_sha256",
        "direct_source_sha256",
        "materialized_input_sha256",
        "candidate_pool_summary",
        "section_candidate_allocations",
        "citation_candidates",
        "rejected_candidates",
    ):
        if field_name not in payload:
            raise RuntimeError(f"{error_prefix}:missing_required_field:{field_name}")
    if _as_text(payload.get("source_of_truth_mode", "")) != "frozen_step5_writeup_inputs":
        raise RuntimeError(f"{error_prefix}:source_of_truth_mode")
    if not bool(payload.get("reference_exemplar_style_only", False)):
        raise RuntimeError(f"{error_prefix}:reference_exemplar_style_only_false")
    if require_existing_paths:
        for field_name in (
            "planner_input_bundle_path",
            "paper_plan_path",
            "writeup_inputs_bundle_path",
            "citation_planning_bundle_path",
        ):
            if not Path(_require_string(payload, field_name, error_prefix)).exists():
                raise RuntimeError(f"{error_prefix}:path_does_not_exist:{field_name}")
    if expected_planner_input_bundle_path and _as_text(
        payload.get("planner_input_bundle_path", "")
    ) != expected_planner_input_bundle_path:
        raise RuntimeError(f"{error_prefix}:planner_input_bundle_path_mismatch")
    if expected_writeup_inputs_bundle_path and _as_text(
        payload.get("writeup_inputs_bundle_path", "")
    ) != expected_writeup_inputs_bundle_path:
        raise RuntimeError(f"{error_prefix}:writeup_inputs_bundle_path_mismatch")
    if expected_citation_planning_bundle_path and _as_text(
        payload.get("citation_planning_bundle_path", "")
    ) != expected_citation_planning_bundle_path:
        raise RuntimeError(f"{error_prefix}:citation_planning_bundle_path_mismatch")

    candidate_ids: set[str] = set()
    candidate_eligible_sections_by_id: dict[str, list[str]] = {}
    for row in _as_list(payload.get("citation_candidates", [])):
        if not isinstance(row, dict):
            raise RuntimeError(f"{error_prefix}:invalid_payload_list:citation_candidates")
        candidate_id = _require_string(row, "candidate_id", error_prefix)
        if candidate_id in candidate_ids:
            raise RuntimeError(f"{error_prefix}:duplicate_candidate_id:{candidate_id}")
        candidate_ids.add(candidate_id)
        if not _normalize_author_list(row.get("authors", [])):
            raise RuntimeError(f"{error_prefix}:candidate_authors_missing:{candidate_id}")
        if not _as_text(row.get("title", "")):
            raise RuntimeError(f"{error_prefix}:candidate_title_missing:{candidate_id}")
        if not _as_text(row.get("venue", "")):
            raise RuntimeError(f"{error_prefix}:candidate_venue_missing:{candidate_id}")
        if _coerce_year(row.get("year", 0)) == 0:
            raise RuntimeError(f"{error_prefix}:candidate_year_missing:{candidate_id}")
        if not any(_as_text(row.get(field_name, "")) for field_name in RESOLVABLE_METADATA_FIELDS):
            raise RuntimeError(
                f"{error_prefix}:candidate_resolvable_metadata_missing:{candidate_id}"
            )
        eligible_sections = _normalize_section_ids(row.get("eligible_section_ids", []))
        if not eligible_sections:
            raise RuntimeError(
                f"{error_prefix}:candidate_eligible_sections_missing:{candidate_id}"
            )
        candidate_eligible_sections_by_id[candidate_id] = list(eligible_sections)
    allocation_sections = [
        _as_text(row.get("section_id", ""))
        for row in _as_list(payload.get("section_candidate_allocations", []))
        if isinstance(row, dict)
    ]
    if allocation_sections != list(MAIN_SECTION_IDS):
        raise RuntimeError(f"{error_prefix}:section_candidate_allocations_order")
    for row in _as_list(payload.get("section_candidate_allocations", [])):
        if not isinstance(row, dict):
            raise RuntimeError(
                f"{error_prefix}:invalid_payload_list:section_candidate_allocations"
            )
        section_id = _require_string(row, "section_id", error_prefix)
        raw_allocation_candidate_ids = row.get("candidate_ids", [])
        if not isinstance(raw_allocation_candidate_ids, list):
            raise RuntimeError(
                f"{error_prefix}:invalid_payload_list:section_candidate_allocations.candidate_ids"
            )
        allocation_candidate_ids = [
            _as_text(candidate_id) for candidate_id in raw_allocation_candidate_ids
        ]
        if any(not candidate_id for candidate_id in allocation_candidate_ids):
            raise RuntimeError(
                f"{error_prefix}:allocation_candidate_missing:{section_id}"
            )
        if len(allocation_candidate_ids) != len(set(allocation_candidate_ids)):
            raise RuntimeError(
                f"{error_prefix}:duplicate_allocation_candidate_id:{section_id}"
            )
        for candidate_id in allocation_candidate_ids:
            if candidate_id not in candidate_ids:
                raise RuntimeError(
                    f"{error_prefix}:allocation_candidate_unknown:{section_id}:{candidate_id}"
                )
            if section_id not in candidate_eligible_sections_by_id.get(candidate_id, []):
                raise RuntimeError(
                    f"{error_prefix}:allocation_candidate_ineligible:{section_id}:{candidate_id}"
                )


def _writer_bundle_payload(
    *,
    paths: dict[str, Path],
    citation_bundle: dict[str, Any],
    figure_inventory: dict[str, Any],
    table_inventory: dict[str, Any],
    citation_candidate_set: dict[str, Any],
    paper_plan: dict[str, Any],
) -> dict[str, Any]:
    packet_paths = _section_packet_paths(citation_bundle)
    original_section_packet_paths = {
        section_id: str(packet_paths[section_id]) for section_id in MAIN_SECTION_IDS
    }
    section_packet_paths, scoped_section_packet_sha256 = (
        _materialize_writer_scoped_section_packets(
            paths=paths,
            citation_bundle=citation_bundle,
            paper_plan=paper_plan,
        )
    )
    return {
        "schema_version": PAPER_STAGE_V2_WRITER_DRAFT_BUNDLE_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "bundle_path": str(paths["writer_draft_bundle_path"]),
        "role": "writer",
        "mode": "draft",
        "page_constraints": _as_dict(citation_bundle.get("page_constraints", {})),
        "governance_summary": _as_dict(citation_bundle.get("governance_summary", {})),
        "approved_main_figure_count": int(
            figure_inventory.get("approved_main_figure_count", 0) or 0
        ),
        "main_figures": _normalize_string_list(figure_inventory.get("main_figures", [])),
        "appendix_figures": _normalize_string_list(
            figure_inventory.get("appendix_figures", [])
        ),
        "approved_main_table_count": int(
            table_inventory.get("approved_main_table_count", 0) or 0
        ),
        "main_tables": _normalize_string_list(table_inventory.get("main_tables", [])),
        "appendix_tables": _normalize_string_list(table_inventory.get("appendix_tables", [])),
        "submission_readiness_contract_path": _as_text(
            citation_bundle.get("submission_readiness_contract_path", "")
        ),
        "reference_exemplar_profile_path": _as_text(
            citation_bundle.get("reference_exemplar_profile_path", "")
        ),
        "paper_stage_policy_path": _as_text(
            citation_bundle.get("paper_stage_policy_path", "")
        ),
        "venue_profile_path": _as_text(citation_bundle.get("venue_profile_path", "")),
        "planner_input_bundle_path": _as_text(
            citation_bundle.get("planner_input_bundle_path", "")
        ),
        "citation_planning_bundle_path": str(paths["citation_planning_bundle_path"]),
        "citation_planning_bundle_sha256": _sha256_payload(citation_bundle),
        "paper_plan_path": _as_text(citation_bundle.get("paper_plan_path", "")),
        "paper_context_compact_path": _as_text(
            citation_bundle.get("paper_context_compact_path", "")
        ),
        "claim_index_path": _as_text(citation_bundle.get("claim_index_path", "")),
        "evidence_index_path": _as_text(citation_bundle.get("evidence_index_path", "")),
        "figure_inventory_path": _as_text(citation_bundle.get("figure_inventory_path", "")),
        "table_inventory_path": _as_text(citation_bundle.get("table_inventory_path", "")),
        "reference_layout_profile_path": _as_text(
            citation_bundle.get("reference_layout_profile_path", "")
        ),
        "citation_candidate_set_path": str(paths["citation_candidate_set_path"]),
        "citation_candidate_set_sha256": _sha256_payload(citation_candidate_set),
        "citation_candidate_count": len(
            _as_list(citation_candidate_set.get("citation_candidates", []))
        ),
        "reference_exemplar_style_only": bool(
            citation_candidate_set.get("reference_exemplar_style_only", False)
        ),
        "section_source_packet_paths": section_packet_paths,
        "writer_section_packet_scope": "paper_plan_section_execution_plan",
        "writer_scoped_section_packet_paths": section_packet_paths,
        "writer_scoped_section_packet_sha256": scoped_section_packet_sha256,
        "original_section_source_packet_paths": original_section_packet_paths,
        "appendix_packet_path": str(packet_paths[APPENDIX_SECTION_ID]),
        "main_section_order": list(MAIN_SECTION_IDS),
        "appendix_section_id": APPENDIX_SECTION_ID,
        "source_of_truth_mode": _as_text(citation_bundle.get("source_of_truth_mode", "")),
        "writeup_inputs_manifest_path": _as_text(
            citation_bundle.get("writeup_inputs_manifest_path", "")
        ),
        "writeup_inputs_bundle_path": _as_text(
            citation_bundle.get("writeup_inputs_bundle_path", "")
        ),
        "direct_source_canonical_paths": _as_dict(
            citation_bundle.get("direct_source_canonical_paths", {})
        ),
        "direct_source_sha256": _as_dict(citation_bundle.get("direct_source_sha256", {})),
        "materialized_input_sha256": _as_dict(
            citation_bundle.get("materialized_input_sha256", {})
        ),
        "artifact_set_freeze_anchor_sha256": _as_text(
            citation_bundle.get("artifact_set_freeze_anchor_sha256", "")
        ),
        "freeze_metadata": _as_dict(citation_bundle.get("freeze_metadata", {})),
        "paper_output_path": str(paths["paper_codex_v2_raw_path"]),
        "visible_input_paths": [
            _portable_path_text(
                _as_text(citation_bundle.get("submission_readiness_contract_path", ""))
            ),
            _portable_path_text(
                _as_text(citation_bundle.get("reference_exemplar_profile_path", ""))
            ),
            _portable_path_text(_as_text(citation_bundle.get("paper_stage_policy_path", ""))),
            _portable_path_text(_as_text(citation_bundle.get("venue_profile_path", ""))),
            _portable_path_text(_as_text(citation_bundle.get("paper_plan_path", ""))),
            _portable_path_text(
                _as_text(citation_bundle.get("paper_context_compact_path", ""))
            ),
            _portable_path_text(_as_text(citation_bundle.get("table_inventory_path", ""))),
            _portable_path_text(paths["citation_candidate_set_path"]),
            *(_portable_path_text(path) for path in section_packet_paths.values()),
            _portable_path_text(packet_paths[APPENDIX_SECTION_ID]),
        ],
        "visible_output_paths": [str(paths["paper_codex_v2_raw_path"])],
        "project_dir": str(paths["project_dir"]),
    }


def run_citation_planning(
    *,
    paths: dict[str, Path],
    paper_plan_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    cleanup_citation_planning_outputs(paths=paths)
    citation_bundle = _bundle_payload(Path(paths["citation_planning_bundle_path"]))
    _validate_bundle_source_of_truth(citation_bundle)

    governance_inputs = load_and_validate_governance_inputs(
        path_refs=citation_bundle,
        error_prefix="citation_planning",
    )
    assert_governance_input_paths_match(
        expected=governance_inputs["governance_input_paths"],
        actual=citation_bundle.get("governance_input_paths", {}),
        error_code="citation_planning_governance_input_paths_mismatch",
    )
    assert_governance_summary_match(
        expected=governance_inputs["governance_summary"],
        actual=citation_bundle.get("governance_summary", {}),
        error_code="citation_planning_governance_summary_mismatch",
    )

    planner_bundle = _required_json(
        Path(_require_string(citation_bundle, "planner_input_bundle_path", "citation_planning_bundle")),
        label="planner_input_bundle",
        expected_schema_version=PAPER_STAGE_V2_PLANNER_INPUT_BUNDLE_SCHEMA_VERSION,
    )
    if _as_text(planner_bundle.get("bundle_path", "")) != _as_text(
        citation_bundle.get("planner_input_bundle_path", "")
    ):
        raise RuntimeError("citation_planning_planner_bundle_path_mismatch")
    for field_name in (
        "writeup_inputs_bundle_path",
        "source_of_truth_mode",
        "artifact_set_freeze_anchor_sha256",
    ):
        if _as_text(planner_bundle.get(field_name, "")) != _as_text(
            citation_bundle.get(field_name, "")
        ):
            raise RuntimeError(
                f"citation_planning_planner_bundle_boundary_mismatch:{field_name}"
            )
    if _as_dict(planner_bundle.get("direct_source_sha256", {})) != _as_dict(
        citation_bundle.get("direct_source_sha256", {})
    ):
        raise RuntimeError(
            "citation_planning_planner_bundle_boundary_mismatch:direct_source_sha256"
        )
    if _as_dict(planner_bundle.get("materialized_input_sha256", {})) != _as_dict(
        citation_bundle.get("materialized_input_sha256", {})
    ):
        raise RuntimeError(
            "citation_planning_planner_bundle_boundary_mismatch:materialized_input_sha256"
        )
    if _as_dict(planner_bundle.get("freeze_metadata", {})) != _as_dict(
        citation_bundle.get("freeze_metadata", {})
    ):
        raise RuntimeError(
            "citation_planning_planner_bundle_boundary_mismatch:freeze_metadata"
        )

    paper_plan = (
        dict(paper_plan_payload)
        if isinstance(paper_plan_payload, dict)
        else _required_json(
            Path(_require_string(citation_bundle, "paper_plan_path", "citation_planning_bundle")),
            label="paper_plan",
            expected_schema_version=PAPER_STAGE_V2_PAPER_PLAN_SCHEMA_VERSION,
        )
    )
    validate_paper_plan_payload(
        paper_plan,
        error_prefix="citation_planning_paper_plan_contract_invalid",
        require_existing_paths=True,
        expected_planner_input_bundle_path=_as_text(
            citation_bundle.get("planner_input_bundle_path", "")
        ),
        expected_writeup_inputs_bundle_path=_as_text(
            citation_bundle.get("writeup_inputs_bundle_path", "")
        ),
    )

    paper_context_compact = _bundle_required_json(
        citation_bundle,
        field_name="paper_context_compact_path",
        expected_schema_version=PAPER_STAGE_V2_PAPER_CONTEXT_COMPACT_SCHEMA_VERSION,
    )
    figure_inventory = _bundle_required_json(
        citation_bundle,
        field_name="figure_inventory_path",
        expected_schema_version=PAPER_STAGE_V2_FIGURE_INVENTORY_SCHEMA_VERSION,
    )
    table_inventory = _bundle_required_json(
        citation_bundle,
        field_name="table_inventory_path",
        expected_schema_version=PAPER_STAGE_V2_TABLE_INVENTORY_SCHEMA_VERSION,
    )
    reference_layout_profile = _bundle_required_json(
        citation_bundle,
        field_name="reference_layout_profile_path",
        expected_schema_version=PAPER_STAGE_V2_REFERENCE_LAYOUT_PROFILE_SCHEMA_VERSION,
    )
    section_order = _normalize_string_list(paper_plan.get("section_order", []))
    raw_candidate_pool = _as_list(
        paper_context_compact.get("citation_candidate_metadata_pool", [])
    )
    citation_count_minimum = _citation_count_minimum(governance_inputs)
    if not raw_candidate_pool and citation_count_minimum > 0:
        raise RuntimeError(
            "citation_planning_empty_candidate_pool_for_positive_minimum:"
            + str(citation_count_minimum)
        )
    accepted_candidates: list[dict[str, Any]] = []
    rejected_candidates: list[dict[str, Any]] = []
    seen_candidate_ids: set[str] = set()
    for raw_item in raw_candidate_pool:
        if not isinstance(raw_item, dict):
            continue
        normalized_row, rejected_row = _normalize_candidate_row(raw_item)
        if rejected_row:
            rejected_candidates.append(rejected_row)
            continue
        normalized_row = _as_dict(normalized_row)
        candidate_id = _as_text(normalized_row.get("candidate_id", ""))
        if not candidate_id or candidate_id in seen_candidate_ids:
            rejected_candidates.append(
                {
                    "candidate_id": candidate_id or "citation_candidate",
                    "source_pointer": _as_text(raw_item.get("source_pointer", "")),
                    "rejection_reasons": ["duplicate_candidate_id"],
                }
            )
            continue
        seen_candidate_ids.add(candidate_id)
        accepted_candidates.append(normalized_row)
    if not accepted_candidates and citation_count_minimum > 0:
        raise RuntimeError(
            "citation_planning_no_accepted_candidates_for_positive_minimum:"
            + str(citation_count_minimum)
        )

    writeup_inputs_bundle = _read_json(
        Path(_require_string(citation_bundle, "writeup_inputs_bundle_path", "citation_planning_bundle"))
    )
    citation_candidate_set = {
        "schema_version": PAPER_STAGE_V2_CITATION_CANDIDATE_SET_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "governance_input_paths": governance_inputs["governance_input_paths"],
        "governance_summary": governance_inputs["governance_summary"],
        "planner_input_bundle_path": _as_text(
            citation_bundle.get("planner_input_bundle_path", "")
        ),
        "planner_input_bundle_sha256": _sha256_payload(planner_bundle),
        "paper_plan_path": str(paths["paper_plan_path"]),
        "paper_plan_sha256": _sha256_payload(paper_plan),
        "writeup_inputs_bundle_path": _as_text(
            citation_bundle.get("writeup_inputs_bundle_path", "")
        ),
        "writeup_inputs_bundle_sha256": _sha256_payload(writeup_inputs_bundle),
        "citation_planning_bundle_path": str(paths["citation_planning_bundle_path"]),
        "citation_planning_bundle_sha256": _sha256_payload(citation_bundle),
        "source_of_truth_mode": _as_text(citation_bundle.get("source_of_truth_mode", "")),
        "artifact_set_freeze_anchor_sha256": _as_text(
            citation_bundle.get("artifact_set_freeze_anchor_sha256", "")
        ),
        "direct_source_sha256": _as_dict(citation_bundle.get("direct_source_sha256", {})),
        "materialized_input_sha256": _as_dict(
            citation_bundle.get("materialized_input_sha256", {})
        ),
        "reference_exemplar_style_only": bool(
            reference_layout_profile.get("style_only", False)
        ),
        "candidate_pool_summary": {
            "raw_candidate_count": len(raw_candidate_pool),
            "accepted_candidate_count": len(accepted_candidates),
            "rejected_candidate_count": len(rejected_candidates),
        },
        "writer_policy_notes": [
            "Use only candidates from this frozen set.",
            "Do not convert exemplar references into domain citations.",
            "If a section has no grounded candidates, do not invent citations.",
        ],
        "section_candidate_allocations": _section_candidate_allocations(
            section_order=section_order,
            citation_candidates=accepted_candidates,
        ),
        "citation_candidates": accepted_candidates,
        "rejected_candidates": rejected_candidates,
    }
    validate_citation_candidate_set_payload(
        citation_candidate_set,
        error_prefix="citation_planning_candidate_set_contract_invalid",
        require_existing_paths=True,
        expected_planner_input_bundle_path=_as_text(
            citation_bundle.get("planner_input_bundle_path", "")
        ),
        expected_writeup_inputs_bundle_path=_as_text(
            citation_bundle.get("writeup_inputs_bundle_path", "")
        ),
        expected_citation_planning_bundle_path=str(paths["citation_planning_bundle_path"]),
    )

    writer_bundle = _writer_bundle_payload(
        paths=paths,
        citation_bundle=citation_bundle,
        figure_inventory=figure_inventory,
        table_inventory=table_inventory,
        citation_candidate_set=citation_candidate_set,
        paper_plan=paper_plan,
    )
    atomic_write_json(
        paths["citation_candidate_set_path"],
        citation_candidate_set,
        ensure_ascii=False,
        indent=2,
    )
    atomic_write_json(
        paths["writer_draft_bundle_path"],
        writer_bundle,
        ensure_ascii=False,
        indent=2,
    )
    return {
        "citation_candidate_set": citation_candidate_set,
        "writer_draft_bundle": writer_bundle,
        "output_files": [
            str(paths["citation_candidate_set_path"]),
            str(paths["writer_draft_bundle_path"]),
        ],
    }
