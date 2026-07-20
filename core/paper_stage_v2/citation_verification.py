from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from core.atomic_persistence import atomic_write_json, atomic_write_text
from core.paper_section_normalization import (
    SIX_SECTION_ORDER,
    normalize_markdown_to_six_sections,
    render_normalized_markdown,
)

from .citation_planning import validate_citation_candidate_set_payload
from .contracts import (
    PAPER_STAGE_V2_CITATION_CANDIDATE_SET_SCHEMA_VERSION,
    PAPER_STAGE_V2_CITATION_REBALANCE_PLAN_SCHEMA_VERSION,
    PAPER_STAGE_V2_CITATION_VERIFICATION_BUNDLE_SCHEMA_VERSION,
    PAPER_STAGE_V2_CITATION_VERIFICATION_VERDICT_SCHEMA_VERSION,
    PAPER_STAGE_V2_DRAFT_GROUNDING_SCHEMA_VERSION,
    PAPER_STAGE_V2_IMPL,
    PAPER_STAGE_V2_PAPER_PLAN_SCHEMA_VERSION,
    PAPER_STAGE_V2_WRITER_NORMALIZATION_BUNDLE_SCHEMA_VERSION,
    PAPER_STAGE_V2_WRITER_NORMALIZATION_RECORD_SCHEMA_VERSION,
)
from .governance import (
    assert_governance_input_paths_match,
    assert_governance_summary_match,
    load_and_validate_governance_inputs,
)
from .paper_plan import validate_paper_plan_payload

_BODY_SECTION_ORDER = tuple(SIX_SECTION_ORDER)
_REPORTED_SECTION_ORDER = (*SIX_SECTION_ORDER, "limitations")
_REBALANCE_ELIGIBLE_SECTION_ORDER = (
    "introduction",
    "related_work",
    "methodology",
    "experiments",
    "conclusion",
)
_CANONICAL_CITATION_CALL_PATTERN = re.compile(r"\[@([A-Za-z0-9._:-]+)\]")
_CITATION_PLACEHOLDER_PATTERNS = (
    "citation_needed",
    "todo_citation",
    "todo: citation",
    "todo citation",
    "[citation]",
    "[citation needed]",
    "[cite]",
    "citation needed",
    "insert citation",
)
_RESOLVABLE_METADATA_FIELDS = (
    "doi",
    "arxiv_id",
    "pmid",
    "openalex_id",
    "semantic_scholar_id",
    "corpus_id",
    "url",
)
_SYNTHETIC_CITATION_SUPPORT_PATTERN = re.compile(
    r"(?im)^(?:additional\s+)?citation support:\s*(?:\[@[A-Za-z0-9._:-]+\]\s*)+"
    r"|^The section-level citation context is reinforced by\s+"
    r"(?:\[@[A-Za-z0-9._:-]+\](?:,\s*|\s+and\s+|\s*)?)+\.\s*$"
    r"|^Prior work provides context for this framing\s+"
    r"(?:\[@[A-Za-z0-9._:-]+\](?:,\s*|\s+and\s+|\s*)?)+\.\s*$"
)
_LEGACY_CITATION_SUPPORT_PATTERN = re.compile(
    r"(?im)^(?:additional\s+)?citation support:\s*(?:\[@[A-Za-z0-9._:-]+\]\s*)+"
    r"|^The section-level citation context is reinforced by\s+"
    r"(?:\[@[A-Za-z0-9._:-]+\](?:,\s*|\s+and\s+|\s*)?)+\.\s*$"
)


def _as_dict(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return list(value) if isinstance(value, list) else []


def _as_text(value: Any, default: str = "") -> str:
    text = str(value or "").strip()
    return text or default


def _normalize_string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    seen: set[str] = set()
    ordered: list[str] = []
    for item in value:
        text = _as_text(item)
        if text and text not in seen:
            seen.add(text)
            ordered.append(text)
    return ordered


def _read_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else ""


def _sha256_payload(payload: Any) -> str:
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


def _sha256_text(text: str) -> str:
    return hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()


def _cleanup_output(path: Path) -> None:
    if path.exists():
        path.unlink()


def cleanup_citation_verification_outputs(*, paths: dict[str, Path]) -> None:
    for key in (
        "citation_verification_bundle_path",
        "citation_verification_verdict_path",
        "citation_rebalance_plan_path",
    ):
        _cleanup_output(Path(paths[key]))


def _required_json(
    path: Path,
    *,
    label: str,
    expected_schema_version: str,
) -> dict[str, Any]:
    payload = _read_json(path)
    if not payload:
        raise RuntimeError(f"citation_verification_missing_or_invalid_input:{label}")
    if _as_text(payload.get("schema_version", "")) != expected_schema_version:
        raise RuntimeError(
            "citation_verification_schema_mismatch:"
            + label
            + ":"
            + (_as_text(payload.get("schema_version", "")) or "missing")
        )
    return payload


def build_citation_verification_bundle(*, paths: dict[str, Path]) -> dict[str, Any]:
    governance_inputs = load_and_validate_governance_inputs(
        path_refs=paths,
        error_prefix="citation_verification",
    )
    required_input_keys = (
        "paper_plan_path",
        "citation_candidate_set_path",
        "writer_normalization_bundle_path",
        "paper_codex_v2_path",
        "paper_codex_v2_grounding_path",
        "writer_normalization_record_path",
    )
    missing_inputs = [
        key.removesuffix("_path")
        for key in required_input_keys
        if not Path(paths[key]).exists()
    ]
    if missing_inputs:
        raise RuntimeError(
            "citation_verification_missing_required_inputs:" + ",".join(missing_inputs)
        )
    writer_normalization_bundle = _required_json(
        Path(paths["writer_normalization_bundle_path"]),
        label="writer_normalization_bundle",
        expected_schema_version=PAPER_STAGE_V2_WRITER_NORMALIZATION_BUNDLE_SCHEMA_VERSION,
    )
    paper_plan = _required_json(
        Path(paths["paper_plan_path"]),
        label="paper_plan",
        expected_schema_version=PAPER_STAGE_V2_PAPER_PLAN_SCHEMA_VERSION,
    )
    citation_candidate_set = _required_json(
        Path(paths["citation_candidate_set_path"]),
        label="citation_candidate_set",
        expected_schema_version=PAPER_STAGE_V2_CITATION_CANDIDATE_SET_SCHEMA_VERSION,
    )
    return {
        "schema_version": PAPER_STAGE_V2_CITATION_VERIFICATION_BUNDLE_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "subflow_id": "citation_verification_rebalance",
        "display_name": "citation verification / rebalance",
        "role": "citation_verifier",
        "review_mode": "verification_rebalance",
        "review_scope": [
            "body_distinct_citation_count",
            "section_level_citation_coverage",
            "metadata_resolvability",
            "placeholder_citation_absence",
            "multi_section_distribution",
        ],
        "allowed_operation_types": ["add", "swap", "reorder"],
        "bundle_path": str(paths["citation_verification_bundle_path"]),
        "status_file": str(paths["subflows_path"]),
        "planner_input_bundle_path": _as_text(
            paper_plan.get("planner_input_bundle_path", "")
        ),
        "writeup_inputs_bundle_path": _as_text(
            paper_plan.get("writeup_inputs_bundle_path", "")
        ),
        "citation_planning_bundle_path": _as_text(
            citation_candidate_set.get("citation_planning_bundle_path", "")
        ),
        "writer_normalization_bundle_path": str(paths["writer_normalization_bundle_path"]),
        "writer_normalization_bundle_sha256": _sha256_payload(
            writer_normalization_bundle
        ),
        "paper_plan_path": str(paths["paper_plan_path"]),
        "paper_plan_sha256": _sha256_file(Path(paths["paper_plan_path"])),
        "paper_draft_path": str(paths["paper_codex_v2_path"]),
        "paper_draft_sha256": _sha256_file(Path(paths["paper_codex_v2_path"])),
        "draft_grounding_path": str(paths["paper_codex_v2_grounding_path"]),
        "draft_grounding_sha256": _sha256_file(Path(paths["paper_codex_v2_grounding_path"])),
        "writer_normalization_record_path": str(paths["writer_normalization_record_path"]),
        "writer_normalization_record_sha256": _sha256_file(
            Path(paths["writer_normalization_record_path"])
        ),
        "citation_candidate_set_path": str(paths["citation_candidate_set_path"]),
        "citation_candidate_set_sha256": _sha256_file(
            Path(paths["citation_candidate_set_path"])
        ),
        "governance_input_paths": governance_inputs["governance_input_paths"],
        "governance_summary": governance_inputs["governance_summary"],
        "submission_readiness_contract_path": governance_inputs[
            "governance_input_paths"
        ]["submission_readiness_contract_path"],
        "reference_exemplar_profile_path": governance_inputs[
            "governance_input_paths"
        ]["reference_exemplar_profile_path"],
        "paper_stage_policy_path": governance_inputs["governance_input_paths"][
            "paper_stage_policy_path"
        ],
        "venue_profile_path": governance_inputs["governance_input_paths"][
            "venue_profile_path"
        ],
        "verification_verdict_output_path": str(paths["citation_verification_verdict_path"]),
        "rebalance_plan_output_path": str(paths["citation_rebalance_plan_path"]),
        "visible_input_paths": [
            governance_inputs["governance_input_paths"][
                "submission_readiness_contract_path"
            ],
            governance_inputs["governance_input_paths"][
                "reference_exemplar_profile_path"
            ],
            governance_inputs["governance_input_paths"]["paper_stage_policy_path"],
            governance_inputs["governance_input_paths"]["venue_profile_path"],
            str(paths["paper_plan_path"]),
            str(paths["citation_candidate_set_path"]),
            str(paths["writer_normalization_bundle_path"]),
            str(paths["paper_codex_v2_path"]),
            str(paths["paper_codex_v2_grounding_path"]),
            str(paths["writer_normalization_record_path"]),
        ],
        "visible_output_paths": [
            str(paths["citation_verification_verdict_path"]),
            str(paths["citation_rebalance_plan_path"]),
            str(paths["paper_codex_v2_path"]),
            str(paths["paper_codex_v2_grounding_path"]),
            str(paths["writer_normalization_record_path"]),
        ],
        "implemented": True,
        "input_dependencies": [
            "submission_readiness_contract.json",
            "reference_exemplar_profile.json",
            "paper_stage_policy.json",
            "venue_profile.json",
            "paper_plan.json",
            "paper_stage_v2/planner/citation_candidate_set.json",
            "paper_stage_v2/bundles/writer_normalization_bundle.json",
            "paper_codex_v2.md",
            "paper_codex_v2_grounding.json",
            "paper_stage_v2/writer_normalization_record.json",
        ],
        "expected_outputs": [
            "citation_verification_verdict.json",
            "citation_rebalance_plan.json",
            "paper_codex_v2.md",
            "paper_codex_v2_grounding.json",
            "paper_stage_v2/writer_normalization_record.json",
        ],
    }


def _bundle_payload(path: Path) -> dict[str, Any]:
    payload = _read_json(path)
    if not payload:
        raise RuntimeError(
            f"citation_verification_missing_or_invalid_bundle:{path.name}"
        )
    if (
        _as_text(payload.get("schema_version", ""))
        != PAPER_STAGE_V2_CITATION_VERIFICATION_BUNDLE_SCHEMA_VERSION
    ):
        raise RuntimeError(
            "citation_verification_bundle_schema_mismatch:"
            + (_as_text(payload.get("schema_version", "")) or "missing")
        )
    return payload


def _extract_citation_ids(text: str) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for match in _CANONICAL_CITATION_CALL_PATTERN.finditer(str(text or "")):
        citation_id = _as_text(match.group(1))
        if citation_id and citation_id not in seen:
            seen.add(citation_id)
            ordered.append(citation_id)
    return ordered


def _contains_citation_placeholders(markdown: str) -> bool:
    lowered = str(markdown or "").lower()
    return any(token in lowered for token in _CITATION_PLACEHOLDER_PATTERNS)


def _section_citation_map(markdown: str) -> dict[str, list[str]]:
    normalized = normalize_markdown_to_six_sections(markdown)
    sections = _as_dict(normalized.get("sections", {}))
    merged_sources = _as_dict(normalized.get("merged_sources", {}))
    result = {
        section_id: _extract_citation_ids(_as_text(sections.get(section_id, "")))
        for section_id in SIX_SECTION_ORDER
    }
    result["limitations"] = _extract_citation_ids(
        _as_text(merged_sources.get("limitations", ""))
    )
    return result


def _appendix_citation_ids(markdown: str) -> list[str]:
    normalized = normalize_markdown_to_six_sections(markdown)
    appendix_text = "\n\n".join(
        _as_text(row.get("content", ""))
        for row in _as_list(normalized.get("appendix_sections", []))
        if isinstance(row, dict) and _as_text(row.get("content", ""))
    )
    return _extract_citation_ids(appendix_text)


def _candidate_has_resolvable_metadata(candidate_row: dict[str, Any]) -> bool:
    return any(
        _as_text(_as_dict(candidate_row).get(field_name, ""))
        for field_name in _RESOLVABLE_METADATA_FIELDS
    )


def _candidate_is_section_eligible(candidate_row: dict[str, Any], *, section_id: str) -> bool:
    normalized_section_id = _as_text(section_id)
    if not normalized_section_id:
        return False
    effective_section_ids = (
        ["conclusion"] if normalized_section_id == "limitations" else [normalized_section_id]
    )
    eligible_section_ids = _normalize_string_list(
        _as_dict(candidate_row).get("eligible_section_ids", [])
    )
    return any(
        effective_section_id in eligible_section_ids
        for effective_section_id in effective_section_ids
    )


def _render_rebalanced_markdown(normalized_payload: dict[str, Any]) -> str:
    normalized = dict(normalized_payload) if isinstance(normalized_payload, dict) else {}
    main_text = render_normalized_markdown(
        {
            "title": _as_text(normalized.get("title", ""), "Untitled Paper"),
            "sections": _as_dict(normalized.get("sections", {})),
        }
    ).rstrip()
    merged_sources = _as_dict(normalized.get("merged_sources", {}))
    limitations_text = _as_text(merged_sources.get("limitations", ""))
    appendix_sections = [
        row
        for row in _as_list(normalized.get("appendix_sections", []))
        if isinstance(row, dict) and _as_text(row.get("content", ""))
    ]
    parts = [main_text]
    if limitations_text:
        parts.append("## Limitations\n" + limitations_text.strip())
    if appendix_sections:
        appendix_parts: list[str] = []
        for index, row in enumerate(appendix_sections):
            title = _as_text(row.get("title", ""))
            content = _as_text(row.get("content", ""))
            if not content:
                continue
            if index == 0 and title.lower().startswith("appendix"):
                appendix_parts.append(content)
            elif title:
                appendix_parts.append(f"### {title}\n{content}")
            else:
                appendix_parts.append(content)
        if appendix_parts:
            parts.append("## Appendix\n" + "\n\n".join(appendix_parts).strip())
    review_report = _as_text(normalized.get("review_report", ""))
    rendered = "\n\n".join(part.strip() for part in parts if _as_text(part)).strip() + "\n"
    if review_report:
        rendered += "\n---\n# Internal Peer Review Report\n" + review_report.strip() + "\n"
    return rendered


def _support_line_citation_ids(section_text: str) -> list[str]:
    matches = list(_SYNTHETIC_CITATION_SUPPORT_PATTERN.finditer(str(section_text or "")))
    if not matches:
        return []
    return _ordered_distinct(
        [
            citation_id
            for match in matches
            for citation_id in _extract_citation_ids(match.group(0))
        ]
    )


def _citation_support_sentence(desired_citation_ids: list[str]) -> str:
    if not desired_citation_ids:
        return ""
    citation_markers = [f"[@{citation_id}]" for citation_id in desired_citation_ids]
    if len(citation_markers) == 1:
        citation_span = citation_markers[0]
    else:
        citation_span = ", ".join(citation_markers[:-1]) + ", and " + citation_markers[-1]
    return "Prior work provides context for this framing " + citation_span + "."


def _rewrite_support_line(
    section_text: str,
    desired_citation_ids: list[str],
    *,
    section_id: str = "",
) -> str:
    text = str(section_text or "").strip()
    citation_line = _citation_support_sentence(desired_citation_ids)
    rewritten = _SYNTHETIC_CITATION_SUPPORT_PATTERN.sub("", text).strip()
    if citation_line:
        if section_id == "experiments" and rewritten:
            paragraphs = [
                paragraph.strip()
                for paragraph in re.split(r"\n\s*\n", rewritten)
                if _as_text(paragraph)
            ]
            if paragraphs:
                paragraphs[-1] = f"{paragraphs[-1].rstrip()} {citation_line}"
                return "\n\n".join(paragraphs).strip()
        rewritten = "\n\n".join(part for part in (rewritten, citation_line) if _as_text(part))
    return rewritten.strip()


def _has_legacy_support_line(markdown: str) -> bool:
    return bool(_LEGACY_CITATION_SUPPORT_PATTERN.search(str(markdown or "")))


def _ordered_distinct(values: list[str]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for value in values:
        text = _as_text(value)
        if text and text not in seen:
            seen.add(text)
            ordered.append(text)
    return ordered


def _issue(
    *,
    issue_id: str,
    severity: str,
    title: str,
    summary: str,
    rule_id: str,
    section_id: str = "",
    citation_ids: list[str] | None = None,
    suggested_citation_ids: list[str] | None = None,
    allowed_operations: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "issue_id": issue_id,
        "severity": severity,
        "title": title,
        "summary": summary,
        "rule_id": rule_id,
        "section_id": section_id,
        "citation_ids": list(citation_ids or []),
        "suggested_citation_ids": list(suggested_citation_ids or []),
        "allowed_operations": list(allowed_operations or ["add", "swap", "reorder"]),
    }


def _load_inputs(bundle: dict[str, Any]) -> dict[str, Any]:
    governance_inputs = load_and_validate_governance_inputs(
        path_refs=bundle,
        error_prefix="citation_verification",
    )
    assert_governance_input_paths_match(
        expected=governance_inputs["governance_input_paths"],
        actual=bundle.get("governance_input_paths", {}),
        error_code="citation_verification_governance_input_paths_mismatch",
    )
    assert_governance_summary_match(
        expected=governance_inputs["governance_summary"],
        actual=bundle.get("governance_summary", {}),
        error_code="citation_verification_governance_summary_mismatch",
    )

    paper_draft_path = Path(_as_text(bundle.get("paper_draft_path", "")))
    draft_grounding_path = Path(_as_text(bundle.get("draft_grounding_path", "")))
    normalization_record_path = Path(
        _as_text(bundle.get("writer_normalization_record_path", ""))
    )
    citation_candidate_set_path = Path(
        _as_text(bundle.get("citation_candidate_set_path", ""))
    )
    paper_plan_path = Path(_as_text(bundle.get("paper_plan_path", "")))
    writer_normalization_bundle_path = Path(
        _as_text(bundle.get("writer_normalization_bundle_path", ""))
    )

    anchored_paths = (
        ("paper_draft_sha256", paper_draft_path),
        ("draft_grounding_sha256", draft_grounding_path),
        ("writer_normalization_record_sha256", normalization_record_path),
        ("citation_candidate_set_sha256", citation_candidate_set_path),
        ("paper_plan_sha256", paper_plan_path),
    )
    for field_name, path in anchored_paths:
        current_sha = _sha256_file(path)
        if not current_sha or current_sha != _as_text(bundle.get(field_name, "")):
            raise RuntimeError(f"citation_verification_bundle_anchor_mismatch:{field_name}")

    writer_normalization_bundle = _required_json(
        writer_normalization_bundle_path,
        label="writer_normalization_bundle",
        expected_schema_version=PAPER_STAGE_V2_WRITER_NORMALIZATION_BUNDLE_SCHEMA_VERSION,
    )
    if _sha256_payload(writer_normalization_bundle) != _as_text(
        bundle.get("writer_normalization_bundle_sha256", "")
    ):
        raise RuntimeError(
            "citation_verification_bundle_anchor_mismatch:writer_normalization_bundle_sha256"
        )
    if _as_text(writer_normalization_bundle.get("paper_output_path", "")) != str(
        paper_draft_path
    ):
        raise RuntimeError(
            "citation_verification_writer_normalization_bundle_paper_path_mismatch"
        )
    if _as_text(writer_normalization_bundle.get("grounding_output_path", "")) != str(
        draft_grounding_path
    ):
        raise RuntimeError(
            "citation_verification_writer_normalization_bundle_grounding_path_mismatch"
        )
    if _as_text(
        writer_normalization_bundle.get("normalization_record_output_path", "")
    ) != str(normalization_record_path):
        raise RuntimeError(
            "citation_verification_writer_normalization_bundle_record_path_mismatch"
        )
    if _as_text(writer_normalization_bundle.get("citation_candidate_set_path", "")) != str(
        citation_candidate_set_path
    ):
        raise RuntimeError(
            "citation_verification_writer_normalization_bundle_citation_candidate_set_path_mismatch"
        )
    if _as_text(writer_normalization_bundle.get("paper_plan_path", "")) != str(
        paper_plan_path
    ):
        raise RuntimeError(
            "citation_verification_writer_normalization_bundle_paper_plan_path_mismatch"
        )

    paper_plan = _required_json(
        paper_plan_path,
        label="paper_plan",
        expected_schema_version=PAPER_STAGE_V2_PAPER_PLAN_SCHEMA_VERSION,
    )
    validate_paper_plan_payload(
        paper_plan,
        error_prefix="citation_verification_paper_plan_contract_invalid",
        require_existing_paths=False,
        expected_planner_input_bundle_path=_as_text(
            bundle.get("planner_input_bundle_path", "")
        ),
        expected_writeup_inputs_bundle_path=_as_text(
            bundle.get("writeup_inputs_bundle_path", "")
        ),
    )

    citation_candidate_set = _required_json(
        citation_candidate_set_path,
        label="citation_candidate_set",
        expected_schema_version=PAPER_STAGE_V2_CITATION_CANDIDATE_SET_SCHEMA_VERSION,
    )
    validate_citation_candidate_set_payload(
        citation_candidate_set,
        error_prefix="citation_verification_citation_candidate_set_contract_invalid",
        require_existing_paths=False,
        expected_planner_input_bundle_path=_as_text(
            bundle.get("planner_input_bundle_path", "")
        ),
        expected_writeup_inputs_bundle_path=_as_text(
            bundle.get("writeup_inputs_bundle_path", "")
        ),
        expected_citation_planning_bundle_path=_as_text(
            bundle.get("citation_planning_bundle_path", "")
        ),
    )
    if _as_text(citation_candidate_set.get("paper_plan_path", "")) != str(paper_plan_path):
        raise RuntimeError("citation_verification_paper_plan_path_mismatch")
    if _as_text(citation_candidate_set.get("paper_plan_sha256", "")) != _sha256_payload(
        paper_plan
    ):
        raise RuntimeError("citation_verification_paper_plan_sha256_mismatch")

    draft_grounding = _required_json(
        draft_grounding_path,
        label="draft_grounding",
        expected_schema_version=PAPER_STAGE_V2_DRAFT_GROUNDING_SCHEMA_VERSION,
    )
    if _as_text(draft_grounding.get("paper_plan_path", "")) != str(paper_plan_path):
        raise RuntimeError("citation_verification_grounding_paper_plan_path_mismatch")
    if _as_text(draft_grounding.get("paper_plan_sha256", "")) != _sha256_payload(
        paper_plan
    ):
        raise RuntimeError("citation_verification_grounding_paper_plan_sha256_mismatch")
    if _as_text(draft_grounding.get("citation_candidate_set_path", "")) != str(
        citation_candidate_set_path
    ):
        raise RuntimeError(
            "citation_verification_grounding_citation_candidate_set_path_mismatch"
        )
    if _as_text(draft_grounding.get("citation_candidate_set_sha256", "")) != _sha256_payload(
        citation_candidate_set
    ):
        raise RuntimeError(
            "citation_verification_grounding_citation_candidate_set_sha256_mismatch"
        )

    writer_normalization_record = _required_json(
        normalization_record_path,
        label="writer_normalization_record",
        expected_schema_version=PAPER_STAGE_V2_WRITER_NORMALIZATION_RECORD_SCHEMA_VERSION,
    )
    if _as_text(writer_normalization_record.get("normalized_paper_path", "")) != str(
        paper_draft_path
    ):
        raise RuntimeError(
            "citation_verification_normalization_record_paper_path_mismatch"
        )
    if _as_text(writer_normalization_record.get("normalized_paper_sha256", "")) != _sha256_text(
        paper_draft_path.read_text(encoding="utf-8")
    ):
        raise RuntimeError(
            "citation_verification_normalization_record_paper_sha256_mismatch"
        )
    if _as_text(writer_normalization_record.get("normalized_grounding_path", "")) != str(
        draft_grounding_path
    ):
        raise RuntimeError(
            "citation_verification_normalization_record_grounding_path_mismatch"
        )
    if _as_text(
        writer_normalization_record.get("normalized_grounding_sha256", "")
    ) != _sha256_payload(draft_grounding):
        raise RuntimeError(
            "citation_verification_normalization_record_grounding_sha256_mismatch"
        )
    if _as_text(writer_normalization_record.get("paper_plan_path", "")) != str(
        paper_plan_path
    ):
        raise RuntimeError(
            "citation_verification_normalization_record_paper_plan_path_mismatch"
        )
    if _as_text(writer_normalization_record.get("paper_plan_sha256", "")) != _sha256_payload(
        paper_plan
    ):
        raise RuntimeError(
            "citation_verification_normalization_record_paper_plan_sha256_mismatch"
        )
    if _as_text(
        writer_normalization_record.get("citation_candidate_set_path", "")
    ) != str(citation_candidate_set_path):
        raise RuntimeError(
            "citation_verification_normalization_record_citation_candidate_set_path_mismatch"
        )
    if _as_text(
        writer_normalization_record.get("citation_candidate_set_sha256", "")
    ) != _sha256_payload(citation_candidate_set):
        raise RuntimeError(
            "citation_verification_normalization_record_citation_candidate_set_sha256_mismatch"
        )

    paper_markdown = paper_draft_path.read_text(encoding="utf-8")
    observed_section_citations = _section_citation_map(paper_markdown)
    observed_record_scope_citation_ids = _ordered_distinct(
        [
            citation_id
            for section_id in _REPORTED_SECTION_ORDER
            for citation_id in observed_section_citations.get(section_id, [])
        ]
    )
    observed_main_text_citation_ids = _ordered_distinct(
        [
            citation_id
            for section_id in _BODY_SECTION_ORDER
            for citation_id in observed_section_citations.get(section_id, [])
        ]
    )
    recorded_main_text_citation_ids = _normalize_string_list(
        _as_dict(writer_normalization_record.get("citation_call_policy", {})).get(
            "main_text_citation_ids", []
        )
    )
    if observed_record_scope_citation_ids != recorded_main_text_citation_ids:
        raise RuntimeError(
            "citation_verification_normalization_record_main_text_citation_ids_mismatch"
        )
    expected_grounding_citation_ids_by_section = {
        section_id: list(observed_section_citations.get(section_id, []))
        for section_id in SIX_SECTION_ORDER
    }
    expected_grounding_citation_ids_by_section["conclusion"] = _ordered_distinct(
        expected_grounding_citation_ids_by_section.get("conclusion", [])
        + list(observed_section_citations.get("limitations", []))
    )
    for row in _as_list(draft_grounding.get("sections", [])):
        if not isinstance(row, dict):
            continue
        section_id = _as_text(row.get("section_id", ""))
        if section_id not in expected_grounding_citation_ids_by_section:
            continue
        if _normalize_string_list(row.get("used_citation_ids", [])) != expected_grounding_citation_ids_by_section[section_id]:
            raise RuntimeError(
                "citation_verification_grounding_citation_ids_mismatch:"
                + section_id
            )
    appendix_stub = _as_dict(draft_grounding.get("appendix_stub", {}))
    if _normalize_string_list(appendix_stub.get("used_citation_ids", [])) != _appendix_citation_ids(
        paper_markdown
    ):
        raise RuntimeError("citation_verification_grounding_citation_ids_mismatch:appendix")

    return {
        "submission_readiness_contract": governance_inputs[
            "submission_readiness_contract"
        ],
        "governance_input_paths": governance_inputs["governance_input_paths"],
        "governance_summary": governance_inputs["governance_summary"],
        "writer_normalization_bundle": writer_normalization_bundle,
        "paper_plan": paper_plan,
        "paper_plan_path": paper_plan_path,
        "paper_draft_path": paper_draft_path,
        "paper_draft_sha256": _sha256_file(paper_draft_path),
        "paper_markdown": paper_markdown,
        "draft_grounding": draft_grounding,
        "draft_grounding_path": draft_grounding_path,
        "draft_grounding_sha256": _sha256_payload(draft_grounding),
        "writer_normalization_record": writer_normalization_record,
        "writer_normalization_record_path": normalization_record_path,
        "writer_normalization_record_sha256": _sha256_payload(
            writer_normalization_record
        ),
        "citation_candidate_set": citation_candidate_set,
        "citation_candidate_set_path": citation_candidate_set_path,
        "citation_candidate_set_sha256": _sha256_payload(citation_candidate_set),
        "section_citations": observed_section_citations,
        "main_text_citation_ids": observed_main_text_citation_ids,
        "record_scope_citation_ids": observed_record_scope_citation_ids,
    }


def _candidate_lookup(citation_candidate_set: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        _as_text(row.get("candidate_id", "")): row
        for row in _as_list(citation_candidate_set.get("citation_candidates", []))
        if isinstance(row, dict) and _as_text(row.get("candidate_id", ""))
    }


def _candidate_ids_by_section(
    citation_candidate_set: dict[str, Any],
) -> dict[str, list[str]]:
    candidate_lookup = _candidate_lookup(citation_candidate_set)
    result = {section_id: [] for section_id in SIX_SECTION_ORDER}
    for row in _as_list(citation_candidate_set.get("section_candidate_allocations", [])):
        if not isinstance(row, dict):
            continue
        section_id = _as_text(row.get("section_id", ""))
        if section_id in result:
            allocation_candidate_ids = _normalize_string_list(row.get("candidate_ids", []))
            for candidate_id in allocation_candidate_ids:
                if candidate_id not in candidate_lookup:
                    raise RuntimeError(
                        "citation_verification_allocation_candidate_unknown:"
                        + f"{section_id}:{candidate_id}"
                    )
                if not _candidate_is_section_eligible(
                    _as_dict(candidate_lookup.get(candidate_id, {})),
                    section_id=section_id,
                ):
                    raise RuntimeError(
                        "citation_verification_allocation_candidate_ineligible:"
                        + f"{section_id}:{candidate_id}"
                    )
            result[section_id] = allocation_candidate_ids
    return result


def _citation_minimum(submission_readiness_contract: dict[str, Any]) -> int:
    citation_rules = _as_dict(submission_readiness_contract.get("citation_rules", {}))
    minimum = citation_rules.get("body_distinct_citation_count_minimum", 15)
    try:
        return max(int(minimum or 15), 0)
    except Exception:
        return 15


def _body_citation_issues(loaded: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    governance_summary = _as_dict(loaded.get("governance_summary", {}))
    submission_readiness_contract = _as_dict(
        loaded.get("submission_readiness_contract", {})
    )
    citation_candidate_set = _as_dict(loaded.get("citation_candidate_set", {}))
    candidate_lookup = _candidate_lookup(citation_candidate_set)
    candidate_ids_by_section = _candidate_ids_by_section(citation_candidate_set)
    section_citations = {
        section_id: _normalize_string_list(citations)
        for section_id, citations in _as_dict(loaded.get("section_citations", {})).items()
    }
    main_text_citation_ids = _normalize_string_list(
        loaded.get("main_text_citation_ids", [])
    )
    issues: list[dict[str, Any]] = []

    if _contains_citation_placeholders(_as_text(loaded.get("paper_markdown", ""))):
        issues.append(
            _issue(
                issue_id="citation_placeholder_detected",
                severity="blocking",
                title="Placeholder citations remain in the normalized draft.",
                summary=(
                    "Step 10 requires the normalized draft to be free of placeholder "
                    "citation markers before any rebalance analysis proceeds."
                ),
                rule_id="placeholder_citations_forbidden",
                citation_ids=main_text_citation_ids,
            )
        )

    ineligible_body_citation_ids: list[str] = []
    for section_id in _BODY_SECTION_ORDER:
        for citation_id in _normalize_string_list(section_citations.get(section_id, [])):
            candidate_row = _as_dict(candidate_lookup.get(citation_id, {}))
            if candidate_row and not _candidate_is_section_eligible(
                candidate_row,
                section_id=section_id,
            ):
                ineligible_body_citation_ids.append(f"{section_id}:{citation_id}")
    if ineligible_body_citation_ids:
        issues.append(
            _issue(
                issue_id="body_citations_not_section_eligible",
                severity="blocking",
                title="Body citations violate section eligibility.",
                summary=(
                    "Every body citation used after Step 9 must remain inside its "
                    "eligible section boundary from the frozen candidate set."
                ),
                rule_id="section_level_citation_coverage",
                citation_ids=ineligible_body_citation_ids,
            )
        )

    unresolved_body_citation_ids = [
        citation_id
        for citation_id in main_text_citation_ids
        if citation_id not in candidate_lookup
        or not any(
            _as_text(_as_dict(candidate_lookup.get(citation_id, {})).get(field_name, ""))
            for field_name in _RESOLVABLE_METADATA_FIELDS
        )
    ]
    if unresolved_body_citation_ids:
        issues.append(
            _issue(
                issue_id="body_citations_not_resolvable",
                severity="blocking",
                title="Body citations failed resolvable-metadata verification.",
                summary=(
                    "Every body citation used after Step 9 must still resolve to real "
                    "metadata inside the frozen candidate set."
                ),
                rule_id="body_citations_resolvable",
                citation_ids=unresolved_body_citation_ids,
            )
        )

    minimum_distinct_citations = _citation_minimum(submission_readiness_contract)
    if len(main_text_citation_ids) < minimum_distinct_citations:
        issues.append(
            _issue(
                issue_id="body_distinct_citation_count_below_minimum",
                severity="blocking",
                title="Distinct body citation count is below the configured minimum.",
                summary=(
                    f"The normalized body cites {len(main_text_citation_ids)} distinct papers, "
                    f"below the configured minimum of {minimum_distinct_citations}."
                ),
                rule_id="body_distinct_citation_count_minimum",
                citation_ids=main_text_citation_ids,
            )
        )

    cited_body_sections = [
        section_id
        for section_id in _BODY_SECTION_ORDER
        if _normalize_string_list(section_citations.get(section_id, []))
    ]
    if main_text_citation_ids and len(cited_body_sections) <= 1:
        issues.append(
            _issue(
                issue_id="body_citations_collapsed_to_single_section",
                severity="blocking",
                title="Body citations collapsed into too few sections.",
                summary=(
                    "Step 10 expects body citations to remain distributed across the body "
                    "instead of collapsing into only one section."
                ),
                rule_id="section_level_citation_coverage",
                section_id=cited_body_sections[0] if cited_body_sections else "",
                citation_ids=main_text_citation_ids,
            )
        )

    for section_id in _REBALANCE_ELIGIBLE_SECTION_ORDER:
        available_candidate_ids = _normalize_string_list(
            candidate_ids_by_section.get(section_id, [])
        )
        if not available_candidate_ids:
            continue
        if _normalize_string_list(section_citations.get(section_id, [])):
            continue
        issues.append(
            _issue(
                issue_id=f"section_citation_coverage_missing:{section_id}",
                severity="blocking",
                title=f"{section_id} has frozen candidates but no live citation coverage.",
                summary=(
                    f"The normalized {section_id} section currently uses no citations even though "
                    "the frozen candidate set still exposes eligible papers for it."
                ),
                rule_id="section_level_citation_coverage",
                section_id=section_id,
                suggested_citation_ids=available_candidate_ids[:3],
            )
        )

    unused_candidate_ids_by_section: dict[str, list[str]] = {}
    seen_used_or_suggested: set[str] = set(main_text_citation_ids)
    suggestions: list[dict[str, Any]] = []
    for section_id in _REBALANCE_ELIGIBLE_SECTION_ORDER:
        unused_candidate_ids = [
            citation_id
            for citation_id in _normalize_string_list(candidate_ids_by_section.get(section_id, []))
            if citation_id not in seen_used_or_suggested
        ]
        unused_candidate_ids_by_section[section_id] = unused_candidate_ids
    for section_id in _REBALANCE_ELIGIBLE_SECTION_ORDER:
        if _normalize_string_list(section_citations.get(section_id, [])):
            continue
        if not unused_candidate_ids_by_section.get(section_id):
            continue
        citation_id = unused_candidate_ids_by_section[section_id].pop(0)
        seen_used_or_suggested.add(citation_id)
        candidate_row = _as_dict(candidate_lookup.get(citation_id, {}))
        suggestions.append(
            {
                "operation": "add",
                "section_id": section_id,
                "citation_id": citation_id,
                "citation_title": _as_text(candidate_row.get("title", "")),
                "reason": "section_citation_coverage_missing",
                "source": "frozen_candidate_set",
            }
        )
    projected_distinct_citation_ids = set(main_text_citation_ids)
    projected_distinct_citation_ids.update(
        suggestion["citation_id"] for suggestion in suggestions
    )
    if len(projected_distinct_citation_ids) < minimum_distinct_citations:
        for section_id in _REBALANCE_ELIGIBLE_SECTION_ORDER:
            while unused_candidate_ids_by_section.get(section_id) and len(
                projected_distinct_citation_ids
            ) < minimum_distinct_citations:
                citation_id = unused_candidate_ids_by_section[section_id].pop(0)
                projected_distinct_citation_ids.add(citation_id)
                candidate_row = _as_dict(candidate_lookup.get(citation_id, {}))
                suggestions.append(
                    {
                        "operation": "add",
                        "section_id": section_id,
                        "citation_id": citation_id,
                        "citation_title": _as_text(candidate_row.get("title", "")),
                        "reason": "body_distinct_citation_count_minimum",
                        "source": "frozen_candidate_set",
                    }
                )
    return issues, suggestions


def _plan_rebalance_actions(loaded: dict[str, Any]) -> list[dict[str, Any]]:
    citation_candidate_set = _as_dict(loaded.get("citation_candidate_set", {}))
    candidate_lookup = _candidate_lookup(citation_candidate_set)
    candidate_ids_by_section = _candidate_ids_by_section(citation_candidate_set)
    section_citations = {
        section_id: _normalize_string_list(
            _as_dict(loaded.get("section_citations", {})).get(section_id, [])
        )
        for section_id in _BODY_SECTION_ORDER
    }
    desired_section_citations = {
        section_id: list(section_citations.get(section_id, []))
        for section_id in _BODY_SECTION_ORDER
    }
    actions: list[dict[str, Any]] = []

    def _unused_candidates(section_id: str, *, used_ids: set[str]) -> list[str]:
        return [
            candidate_id
            for candidate_id in _normalize_string_list(candidate_ids_by_section.get(section_id, []))
            if candidate_id not in used_ids
            and _candidate_has_resolvable_metadata(
                _as_dict(candidate_lookup.get(candidate_id, {}))
            )
            and _candidate_is_section_eligible(
                _as_dict(candidate_lookup.get(candidate_id, {})),
                section_id=section_id,
            )
        ]

    used_distinct_ids = set(
        citation_id
        for section_id in _BODY_SECTION_ORDER
        for citation_id in desired_section_citations.get(section_id, [])
    )

    for section_id in _BODY_SECTION_ORDER:
        unresolved_citation_ids = [
            citation_id
            for citation_id in desired_section_citations.get(section_id, [])
            if (
                not _candidate_has_resolvable_metadata(
                    _as_dict(candidate_lookup.get(citation_id, {}))
                )
                or not _candidate_is_section_eligible(
                    _as_dict(candidate_lookup.get(citation_id, {})),
                    section_id=section_id,
                )
            )
        ]
        if not unresolved_citation_ids:
            continue
        replacement_pool = _unused_candidates(section_id, used_ids=used_distinct_ids)
        for unresolved_citation_id in unresolved_citation_ids:
            if not replacement_pool:
                break
            replacement_citation_id = replacement_pool.pop(0)
            desired_section_citations[section_id] = [
                replacement_citation_id if citation_id == unresolved_citation_id else citation_id
                for citation_id in desired_section_citations.get(section_id, [])
            ]
            used_distinct_ids.add(replacement_citation_id)
            actions.append(
                {
                    "operation": "swap",
                    "section_id": section_id,
                    "old_citation_id": unresolved_citation_id,
                    "citation_id": replacement_citation_id,
                    "citation_title": _as_text(
                        _as_dict(candidate_lookup.get(replacement_citation_id, {})).get(
                            "title", ""
                        )
                    ),
                    "reason": "body_citations_not_resolvable",
                    "source": "frozen_candidate_set",
                }
            )
        used_distinct_ids = set(
            citation_id
            for scope_section_id in _BODY_SECTION_ORDER
            for citation_id in desired_section_citations.get(scope_section_id, [])
        )

    for section_id in _REBALANCE_ELIGIBLE_SECTION_ORDER:
        if desired_section_citations.get(section_id, []):
            continue
        replacement_pool = _unused_candidates(section_id, used_ids=used_distinct_ids)
        if not replacement_pool:
            continue
        citation_id = replacement_pool.pop(0)
        desired_section_citations[section_id].append(citation_id)
        used_distinct_ids.add(citation_id)
        actions.append(
            {
                "operation": "add",
                "section_id": section_id,
                "citation_id": citation_id,
                "citation_title": _as_text(
                    _as_dict(candidate_lookup.get(citation_id, {})).get("title", "")
                ),
                "reason": "section_citation_coverage_missing",
                "source": "frozen_candidate_set",
            }
        )

    minimum_distinct_citations = _citation_minimum(
        _as_dict(loaded.get("submission_readiness_contract", {}))
    )
    while len(used_distinct_ids) < minimum_distinct_citations:
        progressed = False
        section_order = sorted(
            _REBALANCE_ELIGIBLE_SECTION_ORDER,
            key=lambda section_id: len(desired_section_citations.get(section_id, [])),
        )
        for section_id in section_order:
            replacement_pool = _unused_candidates(section_id, used_ids=used_distinct_ids)
            if not replacement_pool:
                continue
            citation_id = replacement_pool.pop(0)
            desired_section_citations[section_id].append(citation_id)
            used_distinct_ids.add(citation_id)
            actions.append(
                {
                    "operation": "add",
                    "section_id": section_id,
                    "citation_id": citation_id,
                    "citation_title": _as_text(
                        _as_dict(candidate_lookup.get(citation_id, {})).get("title", "")
                    ),
                    "reason": "body_distinct_citation_count_minimum",
                    "source": "frozen_candidate_set",
                }
            )
            progressed = True
            if len(used_distinct_ids) >= minimum_distinct_citations:
                break
        if not progressed:
            break

    return actions


def _apply_rebalance_actions(
    loaded: dict[str, Any],
    actions: list[dict[str, Any]],
) -> dict[str, Any]:
    normalized_paper = normalize_markdown_to_six_sections(
        _as_text(loaded.get("paper_markdown", ""))
    )
    sections = _as_dict(normalized_paper.get("sections", {}))
    draft_grounding = json.loads(
        json.dumps(_as_dict(loaded.get("draft_grounding", {})), ensure_ascii=False)
    )
    writer_normalization_record = json.loads(
        json.dumps(
            _as_dict(loaded.get("writer_normalization_record", {})), ensure_ascii=False
        )
    )

    add_actions_by_section: dict[str, list[str]] = {}
    applied_actions: list[dict[str, Any]] = []
    for action in actions:
        operation = _as_text(action.get("operation", ""))
        section_id = _as_text(action.get("section_id", ""))
        if section_id not in sections:
            continue
        section_text = _as_text(sections.get(section_id, ""))
        if operation == "swap":
            old_citation_id = _as_text(action.get("old_citation_id", ""))
            new_citation_id = _as_text(action.get("citation_id", ""))
            if not old_citation_id or not new_citation_id:
                continue
            updated_text = section_text.replace(
                f"[@{old_citation_id}]",
                f"[@{new_citation_id}]",
            )
            if updated_text != section_text:
                sections[section_id] = updated_text
                applied_actions.append(dict(action))
        elif operation == "add":
            citation_id = _as_text(action.get("citation_id", ""))
            if not citation_id:
                continue
            add_actions_by_section.setdefault(section_id, [])
            if citation_id not in add_actions_by_section[section_id]:
                add_actions_by_section[section_id].append(citation_id)
                applied_actions.append(dict(action))

    for section_id in sections:
        section_text = _as_text(sections.get(section_id, ""))
        current_support_ids = _support_line_citation_ids(section_text)
        added_citation_ids = add_actions_by_section.get(section_id, [])
        desired_support_ids = _ordered_distinct(current_support_ids + added_citation_ids)
        if not current_support_ids and not added_citation_ids:
            continue
        updated_text = _rewrite_support_line(
            section_text,
            desired_support_ids,
            section_id=section_id,
        )
        if updated_text != section_text:
            sections[section_id] = updated_text
            if current_support_ids:
                applied_actions.append(
                    {
                        "operation": "reorder",
                        "section_id": section_id,
                        "citation_ids": desired_support_ids,
                        "reason": "canonical_support_line_normalization",
                        "source": "frozen_candidate_set",
                    }
                )

    normalized_paper["sections"] = sections
    rebalanced_markdown = _render_rebalanced_markdown(normalized_paper)
    rebalanced_section_citations = _section_citation_map(rebalanced_markdown)
    rebalanced_record_scope_citation_ids = _ordered_distinct(
        [
            citation_id
            for section_id in _REPORTED_SECTION_ORDER
            for citation_id in rebalanced_section_citations.get(section_id, [])
        ]
    )
    rebalanced_main_text_citation_ids = _ordered_distinct(
        [
            citation_id
            for section_id in _BODY_SECTION_ORDER
            for citation_id in rebalanced_section_citations.get(section_id, [])
        ]
    )
    section_rows = _as_list(draft_grounding.get("sections", []))
    for row in section_rows:
        if not isinstance(row, dict):
            continue
        section_id = _as_text(row.get("section_id", ""))
        if section_id in rebalanced_section_citations:
            row["used_citation_ids"] = list(rebalanced_section_citations[section_id])
    draft_grounding["sections"] = section_rows
    draft_audit = _as_dict(draft_grounding.get("draft_audit", {}))
    draft_audit["main_text_citation_ids"] = list(rebalanced_record_scope_citation_ids)
    draft_grounding["draft_audit"] = draft_audit
    citation_call_policy = _as_dict(writer_normalization_record.get("citation_call_policy", {}))
    citation_call_policy["main_text_citation_ids"] = list(
        rebalanced_record_scope_citation_ids
    )
    citation_call_policy["limitations_citation_ids"] = list(
        rebalanced_section_citations.get("limitations", [])
    )
    writer_normalization_record["citation_call_policy"] = citation_call_policy
    writer_normalization_record["normalized_paper_sha256"] = _sha256_text(
        rebalanced_markdown
    )
    writer_normalization_record["normalized_grounding_sha256"] = _sha256_payload(
        draft_grounding
    )
    mutation_performed = (
        rebalanced_markdown != _as_text(loaded.get("paper_markdown", ""))
        or draft_grounding != _as_dict(loaded.get("draft_grounding", {}))
        or writer_normalization_record
        != _as_dict(loaded.get("writer_normalization_record", {}))
    )

    atomic_write_text(
        loaded["paper_draft_path"],
        rebalanced_markdown,
        encoding="utf-8",
    )
    atomic_write_json(
        loaded["draft_grounding_path"],
        draft_grounding,
        ensure_ascii=False,
        indent=2,
    )
    atomic_write_json(
        loaded["writer_normalization_record_path"],
        writer_normalization_record,
        ensure_ascii=False,
        indent=2,
    )

    return {
        "paper_markdown": rebalanced_markdown,
        "draft_grounding": draft_grounding,
        "writer_normalization_record": writer_normalization_record,
        "applied_actions": applied_actions,
        "mutation_performed": mutation_performed,
        "main_text_citation_ids": rebalanced_main_text_citation_ids,
        "record_scope_citation_ids": rebalanced_record_scope_citation_ids,
        "section_citations": rebalanced_section_citations,
    }


def run_citation_verification_rebalance(*, paths: dict[str, Path]) -> dict[str, Any]:
    cleanup_citation_verification_outputs(paths=paths)
    bundle_payload = build_citation_verification_bundle(paths=paths)
    atomic_write_json(
        Path(paths["citation_verification_bundle_path"]),
        bundle_payload,
        ensure_ascii=False,
        indent=2,
    )
    bundle = _bundle_payload(Path(paths["citation_verification_bundle_path"]))
    loaded = _load_inputs(bundle)
    initial_issues, _ = _body_citation_issues(loaded)
    placeholder_detected = any(
        _as_text(issue.get("issue_id", "")) == "citation_placeholder_detected"
        for issue in initial_issues
    )
    planned_actions = [] if placeholder_detected else _plan_rebalance_actions(loaded)
    normalize_support_only = (
        not placeholder_detected
        and not planned_actions
        and _has_legacy_support_line(_as_text(loaded.get("paper_markdown", "")))
    )
    apply_result = (
        _apply_rebalance_actions(loaded, planned_actions)
        if not placeholder_detected and (planned_actions or normalize_support_only)
        else {
            "paper_markdown": _as_text(loaded.get("paper_markdown", "")),
            "draft_grounding": _as_dict(loaded.get("draft_grounding", {})),
            "writer_normalization_record": _as_dict(
                loaded.get("writer_normalization_record", {})
            ),
            "applied_actions": [],
            "mutation_performed": False,
            "main_text_citation_ids": _normalize_string_list(
                loaded.get("main_text_citation_ids", [])
            ),
            "record_scope_citation_ids": _normalize_string_list(
                loaded.get("record_scope_citation_ids", [])
            ),
            "section_citations": _as_dict(loaded.get("section_citations", {})),
        }
    )
    effective_section_citations = _as_dict(apply_result.get("section_citations", {})) or _section_citation_map(
        _as_text(apply_result.get("paper_markdown", ""))
    )
    effective_main_text_citation_ids = _normalize_string_list(
        apply_result.get("main_text_citation_ids", [])
    ) or _ordered_distinct(
        [
            citation_id
            for section_id in _BODY_SECTION_ORDER
            for citation_id in effective_section_citations.get(section_id, [])
        ]
    )
    effective_record_scope_citation_ids = _normalize_string_list(
        apply_result.get("record_scope_citation_ids", [])
    ) or _ordered_distinct(
        [
            citation_id
            for section_id in _REPORTED_SECTION_ORDER
            for citation_id in effective_section_citations.get(section_id, [])
        ]
    )
    effective_loaded = {
        **dict(loaded),
        "paper_markdown": _as_text(apply_result.get("paper_markdown", "")),
        "draft_grounding": _as_dict(apply_result.get("draft_grounding", {})),
        "writer_normalization_record": _as_dict(
            apply_result.get("writer_normalization_record", {})
        ),
        "section_citations": effective_section_citations,
        "main_text_citation_ids": effective_main_text_citation_ids,
        "record_scope_citation_ids": effective_record_scope_citation_ids,
    }
    issues, suggestions = _body_citation_issues(effective_loaded)
    review_verdict = "needs_rebalance" if issues else "pass"
    verdict_path = Path(_as_text(bundle.get("verification_verdict_output_path", "")))
    rebalance_plan_path = Path(_as_text(bundle.get("rebalance_plan_output_path", "")))
    blocking_issue_count = sum(
        1 for issue in issues if _as_text(issue.get("severity", "")) == "blocking"
    )
    summary = (
        "Pass. Citation usage remains inside the frozen candidate set and no rebalance is required."
        if review_verdict == "pass"
        else "Needs rebalance. Citation coverage or distinct-count issues remain inside the frozen candidate set."
    )
    rebalance_plan_payload = {
        "schema_version": PAPER_STAGE_V2_CITATION_REBALANCE_PLAN_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "review_verdict": review_verdict,
        "allowed_operation_types": ["add", "swap", "reorder"],
        "initial_review_verdict": "needs_rebalance" if initial_issues else "pass",
        "mutation_performed": bool(apply_result.get("mutation_performed", False)),
        "reviewed_draft_path": str(loaded["paper_draft_path"]),
        "reviewed_draft_sha256": _sha256_file(loaded["paper_draft_path"]),
        "citation_candidate_set_path": str(loaded["citation_candidate_set_path"]),
        "citation_candidate_set_sha256": loaded["citation_candidate_set_sha256"],
        "paper_plan_path": str(loaded["paper_plan_path"]),
        "paper_plan_sha256": _sha256_payload(loaded["paper_plan"]),
        "main_text_citation_ids": list(effective_loaded["main_text_citation_ids"]),
        "initial_issue_ids": [
            _as_text(issue.get("issue_id", ""))
            for issue in initial_issues
            if _as_text(issue.get("issue_id", ""))
        ],
        "suggestion_count": len(suggestions),
        "applied_action_count": len(_as_list(apply_result.get("applied_actions", []))),
        "applied_actions": list(_as_list(apply_result.get("applied_actions", []))),
        "suggestions": suggestions,
    }
    atomic_write_json(rebalance_plan_path, rebalance_plan_payload, ensure_ascii=False, indent=2)
    verdict_payload = {
        "section_citations": {
            section_id: _normalize_string_list(
                _as_dict(effective_loaded.get("section_citations", {})).get(section_id, [])
            )
            for section_id in _REPORTED_SECTION_ORDER
        },
        "schema_version": PAPER_STAGE_V2_CITATION_VERIFICATION_VERDICT_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "review_verdict": review_verdict,
        "issue_count": len(issues),
        "blocking_issue_count": blocking_issue_count,
        "governance_input_paths": loaded["governance_input_paths"],
        "governance_summary": loaded["governance_summary"],
        "reviewed_draft_path": str(loaded["paper_draft_path"]),
        "reviewed_draft_sha256": _sha256_file(loaded["paper_draft_path"]),
        "reviewed_grounding_path": str(loaded["draft_grounding_path"]),
        "reviewed_grounding_sha256": _sha256_payload(
            effective_loaded["draft_grounding"]
        ),
        "reviewed_normalization_record_path": str(
            loaded["writer_normalization_record_path"]
        ),
        "reviewed_normalization_record_sha256": _sha256_payload(
            effective_loaded["writer_normalization_record"]
        ),
        "citation_candidate_set_path": str(loaded["citation_candidate_set_path"]),
        "citation_candidate_set_sha256": loaded["citation_candidate_set_sha256"],
        "paper_plan_path": str(loaded["paper_plan_path"]),
        "paper_plan_sha256": _sha256_payload(loaded["paper_plan"]),
        "body_distinct_citation_count": len(effective_loaded["main_text_citation_ids"]),
        "body_distinct_citation_count_minimum": _citation_minimum(
            _as_dict(loaded["submission_readiness_contract"])
        ),
        "cited_body_sections": [
            section_id
            for section_id in _BODY_SECTION_ORDER
            if _normalize_string_list(
                _as_dict(effective_loaded.get("section_citations", {})).get(section_id, [])
            )
        ],
        "mutation_performed": bool(apply_result.get("mutation_performed", False)),
        "initial_issue_ids": [
            _as_text(issue.get("issue_id", ""))
            for issue in initial_issues
            if _as_text(issue.get("issue_id", ""))
        ],
        "issue_ids": [
            _as_text(issue.get("issue_id", ""))
            for issue in issues
            if _as_text(issue.get("issue_id", ""))
        ],
        "issues": issues,
        "rebalance_plan_path": str(rebalance_plan_path),
        "summary": summary,
    }
    atomic_write_json(verdict_path, verdict_payload, ensure_ascii=False, indent=2)
    output_files = [
        str(verdict_path),
        str(rebalance_plan_path),
        str(loaded["paper_draft_path"]),
        str(loaded["draft_grounding_path"]),
        str(loaded["writer_normalization_record_path"]),
    ]
    return {
        "bundle_payload": bundle,
        "review_verdict": review_verdict,
        "issue_count": len(issues),
        "blocking_issue_count": blocking_issue_count,
        "issue_ids": [
            _as_text(issue.get("issue_id", ""))
            for issue in issues
            if _as_text(issue.get("issue_id", ""))
        ],
        "verification_verdict_path": str(verdict_path),
        "rebalance_plan_path": str(rebalance_plan_path),
        "output_files": output_files,
        "completion_contract_satisfied": verdict_path.exists()
        and rebalance_plan_path.exists()
        and Path(loaded["paper_draft_path"]).exists()
        and Path(loaded["draft_grounding_path"]).exists()
        and Path(loaded["writer_normalization_record_path"]).exists(),
    }
