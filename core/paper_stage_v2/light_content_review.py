from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.atomic_persistence import atomic_write_json

from . import compile as compile_runtime
from . import page_budget as page_budget_runtime
from .contracts import (
    PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION,
    PAPER_STAGE_V2_COMPILE_RECORD_SCHEMA_VERSION,
    PAPER_STAGE_V2_CONTENT_REVIEW_VERDICT_SCHEMA_VERSION,
    PAPER_STAGE_V2_DRAFT_GROUNDING_SCHEMA_VERSION,
    PAPER_STAGE_V2_IMPL,
    PAPER_STAGE_V2_LIGHT_CONTENT_REVIEW_ISSUE_PACKET_SCHEMA_VERSION,
    PAPER_STAGE_V2_LIGHT_CONTENT_REVIEW_VERDICT_SCHEMA_VERSION,
    PAPER_STAGE_V2_PAGE_BUDGET_RECORD_SCHEMA_VERSION,
)


_LIMITATIONS_SECTION_RE = re.compile(r"\\section\*?\{Limitations\}", re.IGNORECASE)
_APPENDIX_SECTION_RE = re.compile(r"\\appendix\b", re.IGNORECASE)
_REFERENCES_SECTION_RE = re.compile(
    r"\\(?:bibliography|begin\{thebibliography\}|section\*?\{References\})",
    re.IGNORECASE,
)
_FIGURE_BLOCK_RE = re.compile(
    r"\\begin\{(?P<env>figure\*?|table\*?)\}.*?"
    r"\\caption\{(?P<caption>.*?)\}.*?"
    r"\\label\{(?:fig|tab):(?P<label>[^}]+)\}.*?"
    r"\\end\{(?P=env)\}",
    re.IGNORECASE | re.DOTALL,
)
_SECTION_START_RES = {
    "abstract": re.compile(r"\\begin\{abstract\}", re.IGNORECASE),
    "introduction": re.compile(r"\\section\{Introduction\}", re.IGNORECASE),
    "related_work": re.compile(r"\\section\{Related Work\}", re.IGNORECASE),
    "methodology": re.compile(r"\\section\{Methodology\}", re.IGNORECASE),
    "experiments": re.compile(r"\\section\{Experiments\}", re.IGNORECASE),
    "conclusion": re.compile(r"\\section\{Conclusion\}", re.IGNORECASE),
    "limitations": re.compile(r"\\section\{Limitations\}", re.IGNORECASE),
    "appendix": re.compile(r"\\appendix\b", re.IGNORECASE),
}


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _as_text(value: Any, default: str = "") -> str:
    text = str(value or "").strip()
    return text if text else default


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
        raise RuntimeError(f"light_content_review_missing_or_invalid_input:{label}")
    if _as_text(payload.get("schema_version", "")) != expected_schema_version:
        raise RuntimeError(
            "light_content_review_schema_mismatch:"
            + f"{label}:{_as_text(payload.get('schema_version', '')) or 'missing'}"
        )
    return payload


def _required_bundle(path: Path) -> dict[str, Any]:
    payload = _read_json(path)
    if not payload:
        raise RuntimeError(f"light_content_review_missing_or_invalid_bundle:{path.name}")
    if _as_text(payload.get("schema_version", "")) != PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION:
        raise RuntimeError(
            "light_content_review_bundle_schema_mismatch:"
            + (_as_text(payload.get("schema_version", "")) or "missing")
        )
    return payload


def _required_figure_cards_manifest(path: Path) -> dict[str, Any]:
    payload = _read_json(path)
    if not payload:
        raise RuntimeError(
            "light_content_review_missing_or_invalid_input:figure_cards_manifest"
        )
    if not isinstance(payload.get("figure_cards", []), list):
        raise RuntimeError(
            "light_content_review_schema_mismatch:figure_cards_manifest:figure_cards"
        )
    return payload


def _required_round_budget(page_budget_bundle: dict[str, Any]) -> int:
    paper_stage_policy_path = Path(
        _as_text(page_budget_bundle.get("paper_stage_policy_path", ""))
    )
    if not paper_stage_policy_path.exists():
        raise RuntimeError("light_content_review_missing_or_invalid_input:paper_stage_policy")
    paper_stage_policy = _read_json(paper_stage_policy_path)
    round_budgets = _as_dict(paper_stage_policy.get("round_budgets", {}))
    max_rounds = int(
        round_budgets.get("light_content_review_after_page_budget_max_rounds", 0) or 0
    )
    if max_rounds <= 0:
        raise RuntimeError("light_content_review_round_budget_invalid")
    return max_rounds


def _ordered_unique_ints(values: list[int]) -> list[int]:
    ordered: list[int] = []
    for value in values:
        number = int(value or 0)
        if number > 0 and number not in ordered:
            ordered.append(number)
    return ordered


def _ordered_unique_strings(values: list[str]) -> list[str]:
    ordered: list[str] = []
    for value in values:
        text = _as_text(value)
        if text and text not in ordered:
            ordered.append(text)
    return ordered


def _record_or_assessment_value(
    *,
    page_budget_record: dict[str, Any],
    assessment: dict[str, Any],
    field: str,
    default: Any,
) -> Any:
    if field in page_budget_record:
        return page_budget_record.get(field, default)
    return assessment.get(field, default)


def _record_or_assessment_int(
    *,
    page_budget_record: dict[str, Any],
    assessment: dict[str, Any],
    field: str,
    default: int = 0,
) -> int:
    return int(
        _record_or_assessment_value(
            page_budget_record=page_budget_record,
            assessment=assessment,
            field=field,
            default=default,
        )
        or 0
    )


def _record_or_assessment_text(
    *,
    page_budget_record: dict[str, Any],
    assessment: dict[str, Any],
    field: str,
    default: str = "",
) -> str:
    return _as_text(
        _record_or_assessment_value(
            page_budget_record=page_budget_record,
            assessment=assessment,
            field=field,
            default=default,
        )
    )


def _record_or_assessment_bool(
    *,
    page_budget_record: dict[str, Any],
    assessment: dict[str, Any],
    field: str,
    default: bool = False,
) -> bool:
    return bool(
        _record_or_assessment_value(
            page_budget_record=page_budget_record,
            assessment=assessment,
            field=field,
            default=default,
        )
    )


def _record_or_assessment_int_list(
    *,
    page_budget_record: dict[str, Any],
    assessment: dict[str, Any],
    field: str,
) -> list[int]:
    return _ordered_unique_ints(
        _as_list(
            _record_or_assessment_value(
                page_budget_record=page_budget_record,
                assessment=assessment,
                field=field,
                default=[],
            )
        )
    )


def _latex_label_id(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9:.-]+", "-", str(value or "").strip()).strip("-") or "artifact"


def _caption_word_count(text: str) -> int:
    return len(re.findall(r"\b\w+\b", str(text or "")))


def _normalize_caption_text(text: str) -> str:
    compact = re.sub(r"\s+", " ", str(text or "").strip())
    return compact


def _figure_blocks_by_label(tex_source: str) -> dict[str, dict[str, Any]]:
    blocks: dict[str, dict[str, Any]] = {}
    for match in _FIGURE_BLOCK_RE.finditer(str(tex_source or "")):
        label = _as_text(match.group("label"))
        if not label or label in blocks:
            continue
        blocks[label] = {
            "label": label,
            "environment": _as_text(match.group("env")),
            "caption": _normalize_caption_text(match.group("caption")),
            "start": int(match.start()),
            "end": int(match.end()),
        }
    return blocks


def _limitations_precede_references_in_tex(tex_source: str) -> bool:
    limitations_match = _LIMITATIONS_SECTION_RE.search(str(tex_source or ""))
    references_match = _REFERENCES_SECTION_RE.search(str(tex_source or ""))
    return (
        limitations_match is not None
        and references_match is not None
        and limitations_match.start() < references_match.start()
    )


def _issue(
    *,
    category: str,
    summary: str,
    detail: str,
    required_action: str,
    page_numbers: list[int] | None = None,
    related_figure_ids: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "severity": "blocking",
        "category": category,
        "summary": summary,
        "detail": detail,
        "required_action": required_action,
        "page_numbers": _ordered_unique_ints(page_numbers or []),
        "related_figure_ids": _ordered_unique_strings(related_figure_ids or []),
    }


def cleanup_light_content_review_outputs(*, paths: dict[str, Path]) -> None:
    for output_path in (
        Path(paths["light_content_review_verdict_path"]),
        Path(paths["light_content_review_issue_packet_path"]),
    ):
        _cleanup_output(output_path)
        if output_path.exists():
            raise RuntimeError(
                "light_content_review_cleanup_failed_stale_output:" + output_path.name
            )


def build_light_content_review_bundle(*, paths: dict[str, Path]) -> dict[str, Any]:
    required_inputs = [
        ("page_budget_bundle", Path(paths["page_budget_bundle_path"])),
        ("page_budget_record", Path(paths["page_budget_record_path"])),
        ("compile_record", Path(paths["compile_record_path"])),
        ("paper_markdown", Path(paths["paper_path"])),
        ("content_review_verdict", Path(paths["content_review_verdict_path"])),
        ("reviewed_grounding", Path(paths["paper_codex_v2_grounding_path"])),
        ("figure_cards_manifest", Path(paths["figure_cards_manifest_path"])),
        ("compiled_pdf", Path(paths["pdf_path"])),
    ]
    missing_inputs = [label for label, path in required_inputs if not path.exists()]
    if missing_inputs:
        raise RuntimeError(
            "light_content_review_missing_required_inputs:" + ",".join(missing_inputs)
        )

    page_budget_bundle_path = Path(paths["page_budget_bundle_path"]).resolve()
    page_budget_record_path = Path(paths["page_budget_record_path"]).resolve()
    compile_record_path = Path(paths["compile_record_path"]).resolve()
    paper_path = Path(paths["paper_path"]).resolve()
    content_review_verdict_path = Path(paths["content_review_verdict_path"]).resolve()
    grounding_path = Path(paths["paper_codex_v2_grounding_path"]).resolve()
    figure_cards_manifest_path = Path(paths["figure_cards_manifest_path"]).resolve()
    pdf_path = Path(paths["pdf_path"]).resolve()

    page_budget_bundle = _required_bundle(page_budget_bundle_path)
    page_budget_record = _required_json(
        path=page_budget_record_path,
        label="page_budget_record",
        expected_schema_version=PAPER_STAGE_V2_PAGE_BUDGET_RECORD_SCHEMA_VERSION,
    )
    compile_record = _required_json(
        path=compile_record_path,
        label="compile_record",
        expected_schema_version=PAPER_STAGE_V2_COMPILE_RECORD_SCHEMA_VERSION,
    )
    content_review_verdict = _required_json(
        path=content_review_verdict_path,
        label="content_review_verdict",
        expected_schema_version=PAPER_STAGE_V2_CONTENT_REVIEW_VERDICT_SCHEMA_VERSION,
    )
    _required_json(
        path=grounding_path,
        label="reviewed_grounding",
        expected_schema_version=PAPER_STAGE_V2_DRAFT_GROUNDING_SCHEMA_VERSION,
    )
    _required_figure_cards_manifest(figure_cards_manifest_path)

    paper_tex_required = bool(page_budget_bundle.get("paper_tex_required", False))
    paper_tex_path = Path(
        _as_text(page_budget_bundle.get("paper_tex_path", ""))
    ).resolve()
    if paper_tex_required and not paper_tex_path.exists():
        raise RuntimeError("light_content_review_missing_required_inputs:paper_tex")

    max_rounds = _required_round_budget(page_budget_bundle)
    visible_output_paths = [
        str(Path(paths["light_content_review_verdict_path"]).resolve()),
        str(Path(paths["light_content_review_issue_packet_path"]).resolve()),
    ]
    return {
        "schema_version": PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "subflow_id": "light_content_review",
        "display_name": "content review (light)",
        "bundle_path": str(Path(paths["light_content_review_bundle_path"]).resolve()),
        "status_file": str(Path(paths["subflows_path"]).resolve()),
        "implemented": True,
        "review_mode": "post_page_budget_light_review",
        "review_scope": [
            "grounding_drift",
            "figure_table_placement_drift",
            "boundary_drift",
            "limitations_misuse",
            "caption_over_compression",
        ],
        "input_dependencies": [
            "page_budget_bundle.json",
            "paper_stage_v2/page_budget_record.json",
            "paper_stage_v2/compile_record.json",
            "paper.md",
            "content_review_verdict.json",
            "paper_codex_v2_grounding.json",
            "figure_cards/manifest.json",
            "paper.pdf",
        ],
        "conditional_input_dependencies": ["paper.tex"] if paper_tex_required else [],
        "expected_outputs": [
            "light_content_review_verdict.json",
            "light_content_review_issue_packet.json",
        ],
        "page_budget_bundle_path": str(page_budget_bundle_path),
        "page_budget_bundle_sha256": _sha256_file(page_budget_bundle_path),
        "page_budget_record_path": str(page_budget_record_path),
        "page_budget_record_sha256": _sha256_file(page_budget_record_path),
        "compile_record_path": str(compile_record_path),
        "compile_record_sha256": _sha256_file(compile_record_path),
        "paper_path": str(paper_path),
        "paper_sha256": _sha256_file(paper_path),
        "content_review_verdict_path": str(content_review_verdict_path),
        "content_review_verdict_sha256": _sha256_file(content_review_verdict_path),
        "reviewed_grounding_path": str(grounding_path),
        "reviewed_grounding_sha256": _sha256_file(grounding_path),
        "figure_cards_manifest_path": str(figure_cards_manifest_path),
        "figure_cards_manifest_sha256": _sha256_file(figure_cards_manifest_path),
        "pdf_path": str(pdf_path),
        "pdf_sha256": _sha256_file(pdf_path),
        "paper_tex_required": paper_tex_required,
        "paper_tex_path": str(paper_tex_path) if paper_tex_required else "",
        "paper_tex_sha256": _sha256_file(paper_tex_path) if paper_tex_required else "",
        "page_constraints": _as_dict(page_budget_record.get("page_constraints", {})),
        "max_rounds": max_rounds,
        "review_verdict_output_path": str(
            Path(paths["light_content_review_verdict_path"]).resolve()
        ),
        "review_issue_packet_output_path": str(
            Path(paths["light_content_review_issue_packet_path"]).resolve()
        ),
        "visible_input_paths": [
            str(page_budget_bundle_path),
            str(page_budget_record_path),
            str(compile_record_path),
            str(paper_path),
            str(content_review_verdict_path),
            str(grounding_path),
            str(figure_cards_manifest_path),
            str(pdf_path),
            *([str(paper_tex_path)] if paper_tex_required else []),
        ],
        "visible_output_paths": visible_output_paths,
        "notes": [
            "Light review is a post-page-budget, pre-render seam over active canonical compile artifacts only.",
            "It checks only narrow drift and boundary risks without reopening the full Step 11/12 content-review contract.",
        ],
    }


def materialize_light_content_review_bundle(*, paths: dict[str, Path]) -> dict[str, Any]:
    bundle_payload = build_light_content_review_bundle(paths=paths)
    atomic_write_json(
        Path(paths["light_content_review_bundle_path"]),
        bundle_payload,
        ensure_ascii=False,
        indent=2,
    )
    return bundle_payload


def _bundle_payload(path: Path) -> dict[str, Any]:
    payload = _required_bundle(path)
    if _as_text(payload.get("subflow_id", "")) != "light_content_review":
        raise RuntimeError("light_content_review_missing_or_invalid_bundle:" + path.name)
    return payload


def _load_inputs(bundle: dict[str, Any], *, paths: dict[str, Path]) -> dict[str, Any]:
    bundle_path = Path(_as_text(bundle.get("bundle_path", "")))
    page_budget_bundle_path = Path(_as_text(bundle.get("page_budget_bundle_path", "")))
    page_budget_record_path = Path(_as_text(bundle.get("page_budget_record_path", "")))
    compile_record_path = Path(_as_text(bundle.get("compile_record_path", "")))
    paper_path = Path(_as_text(bundle.get("paper_path", "")))
    content_review_verdict_path = Path(
        _as_text(bundle.get("content_review_verdict_path", ""))
    )
    grounding_path = Path(_as_text(bundle.get("reviewed_grounding_path", "")))
    figure_cards_manifest_path = Path(
        _as_text(bundle.get("figure_cards_manifest_path", ""))
    )
    pdf_path = Path(_as_text(bundle.get("pdf_path", "")))
    paper_tex_required = bool(bundle.get("paper_tex_required", False))
    paper_tex_path = Path(_as_text(bundle.get("paper_tex_path", "")))
    verdict_output_path = Path(_as_text(bundle.get("review_verdict_output_path", "")))
    issue_packet_output_path = Path(
        _as_text(bundle.get("review_issue_packet_output_path", ""))
    )

    _require_canonical_path(
        actual_path=bundle_path,
        expected_path=Path(paths["light_content_review_bundle_path"]),
        error_code="light_content_review_bundle_path_mismatch",
    )
    _require_canonical_path(
        actual_path=page_budget_bundle_path,
        expected_path=Path(paths["page_budget_bundle_path"]),
        error_code="light_content_review_bundle_page_budget_bundle_path_mismatch",
    )
    _require_canonical_path(
        actual_path=page_budget_record_path,
        expected_path=Path(paths["page_budget_record_path"]),
        error_code="light_content_review_bundle_page_budget_record_path_mismatch",
    )
    _require_canonical_path(
        actual_path=compile_record_path,
        expected_path=Path(paths["compile_record_path"]),
        error_code="light_content_review_bundle_compile_record_path_mismatch",
    )
    _require_canonical_path(
        actual_path=paper_path,
        expected_path=Path(paths["paper_path"]),
        error_code="light_content_review_bundle_paper_path_mismatch",
    )
    _require_canonical_path(
        actual_path=content_review_verdict_path,
        expected_path=Path(paths["content_review_verdict_path"]),
        error_code="light_content_review_bundle_content_review_verdict_path_mismatch",
    )
    _require_canonical_path(
        actual_path=grounding_path,
        expected_path=Path(paths["paper_codex_v2_grounding_path"]),
        error_code="light_content_review_bundle_reviewed_grounding_path_mismatch",
    )
    _require_canonical_path(
        actual_path=figure_cards_manifest_path,
        expected_path=Path(paths["figure_cards_manifest_path"]),
        error_code="light_content_review_bundle_figure_cards_manifest_path_mismatch",
    )
    _require_canonical_path(
        actual_path=pdf_path,
        expected_path=Path(paths["pdf_path"]),
        error_code="light_content_review_bundle_pdf_path_mismatch",
    )
    if paper_tex_required:
        _require_canonical_path(
            actual_path=paper_tex_path,
            expected_path=Path(paths["paper_tex_path"]),
            error_code="light_content_review_bundle_paper_tex_path_mismatch",
        )
    _require_canonical_path(
        actual_path=verdict_output_path,
        expected_path=Path(paths["light_content_review_verdict_path"]),
        error_code="light_content_review_bundle_verdict_output_path_mismatch",
    )
    _require_canonical_path(
        actual_path=issue_packet_output_path,
        expected_path=Path(paths["light_content_review_issue_packet_path"]),
        error_code="light_content_review_bundle_issue_packet_output_path_mismatch",
    )

    current_page_budget_bundle_sha256 = _sha256_file(page_budget_bundle_path)
    current_page_budget_record_sha256 = _sha256_file(page_budget_record_path)
    current_compile_record_sha256 = _sha256_file(compile_record_path)
    current_paper_sha256 = _sha256_file(paper_path)
    current_content_review_verdict_sha256 = _sha256_file(content_review_verdict_path)
    current_grounding_sha256 = _sha256_file(grounding_path)
    current_figure_cards_manifest_sha256 = _sha256_file(figure_cards_manifest_path)
    current_pdf_sha256 = _sha256_file(pdf_path)
    current_paper_tex_sha256 = _sha256_file(paper_tex_path) if paper_tex_required else ""
    required_sha_values = {
        "page_budget_bundle": current_page_budget_bundle_sha256,
        "page_budget_record": current_page_budget_record_sha256,
        "compile_record": current_compile_record_sha256,
        "paper_markdown": current_paper_sha256,
        "content_review_verdict": current_content_review_verdict_sha256,
        "reviewed_grounding": current_grounding_sha256,
        "figure_cards_manifest": current_figure_cards_manifest_sha256,
        "compiled_pdf": current_pdf_sha256,
    }
    missing_sha_inputs = [
        label for label, sha256 in required_sha_values.items() if not sha256
    ]
    if missing_sha_inputs:
        raise RuntimeError(
            "light_content_review_missing_or_invalid_input:" + ",".join(missing_sha_inputs)
        )
    if current_page_budget_bundle_sha256 != _as_text(
        bundle.get("page_budget_bundle_sha256", "")
    ):
        raise RuntimeError("light_content_review_bundle_page_budget_bundle_sha_mismatch")
    if current_page_budget_record_sha256 != _as_text(
        bundle.get("page_budget_record_sha256", "")
    ):
        raise RuntimeError("light_content_review_bundle_page_budget_record_sha_mismatch")
    if current_compile_record_sha256 != _as_text(
        bundle.get("compile_record_sha256", "")
    ):
        raise RuntimeError("light_content_review_bundle_compile_record_sha_mismatch")
    if current_paper_sha256 != _as_text(bundle.get("paper_sha256", "")):
        raise RuntimeError("light_content_review_bundle_paper_sha_mismatch")
    if current_content_review_verdict_sha256 != _as_text(
        bundle.get("content_review_verdict_sha256", "")
    ):
        raise RuntimeError(
            "light_content_review_bundle_content_review_verdict_sha_mismatch"
        )
    if current_grounding_sha256 != _as_text(bundle.get("reviewed_grounding_sha256", "")):
        raise RuntimeError("light_content_review_bundle_reviewed_grounding_sha_mismatch")
    if current_figure_cards_manifest_sha256 != _as_text(
        bundle.get("figure_cards_manifest_sha256", "")
    ):
        raise RuntimeError(
            "light_content_review_bundle_figure_cards_manifest_sha_mismatch"
        )
    if current_pdf_sha256 != _as_text(bundle.get("pdf_sha256", "")):
        raise RuntimeError("light_content_review_bundle_pdf_sha_mismatch")
    if paper_tex_required and current_paper_tex_sha256 != _as_text(
        bundle.get("paper_tex_sha256", "")
    ):
        raise RuntimeError("light_content_review_bundle_paper_tex_sha_mismatch")

    page_budget_bundle = _required_bundle(page_budget_bundle_path)
    page_budget_record = _required_json(
        path=page_budget_record_path,
        label="page_budget_record",
        expected_schema_version=PAPER_STAGE_V2_PAGE_BUDGET_RECORD_SCHEMA_VERSION,
    )
    compile_record = _required_json(
        path=compile_record_path,
        label="compile_record",
        expected_schema_version=PAPER_STAGE_V2_COMPILE_RECORD_SCHEMA_VERSION,
    )
    content_review_verdict = _required_json(
        path=content_review_verdict_path,
        label="content_review_verdict",
        expected_schema_version=PAPER_STAGE_V2_CONTENT_REVIEW_VERDICT_SCHEMA_VERSION,
    )
    grounding_payload = _required_json(
        path=grounding_path,
        label="reviewed_grounding",
        expected_schema_version=PAPER_STAGE_V2_DRAFT_GROUNDING_SCHEMA_VERSION,
    )
    figure_cards_manifest = _required_figure_cards_manifest(figure_cards_manifest_path)

    _require_canonical_path(
        actual_path=Path(_as_text(page_budget_record.get("page_budget_bundle_path", ""))),
        expected_path=page_budget_bundle_path,
        error_code="light_content_review_page_budget_record_page_budget_bundle_path_mismatch",
    )
    _require_canonical_path(
        actual_path=Path(_as_text(page_budget_record.get("compile_record_path", ""))),
        expected_path=compile_record_path,
        error_code="light_content_review_page_budget_record_compile_record_path_mismatch",
    )
    _require_canonical_path(
        actual_path=Path(_as_text(page_budget_record.get("pdf_output_path", ""))),
        expected_path=pdf_path,
        error_code="light_content_review_page_budget_record_pdf_path_mismatch",
    )
    if _as_text(page_budget_record.get("page_budget_bundle_sha256", "")) != (
        current_page_budget_bundle_sha256
    ):
        raise RuntimeError(
            "light_content_review_page_budget_record_page_budget_bundle_sha_mismatch"
        )
    if _as_text(page_budget_record.get("compile_record_sha256", "")) != (
        current_compile_record_sha256
    ):
        raise RuntimeError(
            "light_content_review_page_budget_record_compile_record_sha_mismatch"
        )
    if _as_text(page_budget_record.get("pdf_output_sha256", "")) != current_pdf_sha256:
        raise RuntimeError("light_content_review_page_budget_record_pdf_sha_mismatch")
    if _as_text(page_budget_record.get("page_budget_status", "")) != "completed":
        raise RuntimeError("light_content_review_page_budget_record_not_completed")

    _require_canonical_path(
        actual_path=Path(_as_text(compile_record.get("source_paper_path", ""))),
        expected_path=paper_path,
        error_code="light_content_review_compile_record_source_paper_path_mismatch",
    )
    if _as_text(compile_record.get("source_paper_sha256", "")) != current_paper_sha256:
        raise RuntimeError("light_content_review_compile_record_source_paper_sha_mismatch")
    promoted_source_grounding_sha256 = _as_text(
        compile_record.get("promoted_source_grounding_sha256", "")
    )
    if not promoted_source_grounding_sha256:
        raise RuntimeError(
            "light_content_review_compile_record_promoted_source_grounding_sha_missing"
        )
    if promoted_source_grounding_sha256 != current_grounding_sha256:
        raise RuntimeError(
            "light_content_review_compile_record_promoted_source_grounding_sha_mismatch"
        )

    if _as_text(content_review_verdict.get("review_verdict", "")).lower() != "pass":
        raise RuntimeError("light_content_review_content_review_verdict_not_passed")
    _require_canonical_path(
        actual_path=Path(_as_text(content_review_verdict.get("reviewed_grounding_path", ""))),
        expected_path=grounding_path,
        error_code="light_content_review_content_review_verdict_grounding_path_mismatch",
    )
    if _as_text(content_review_verdict.get("reviewed_grounding_sha256", "")) != (
        current_grounding_sha256
    ):
        raise RuntimeError(
            "light_content_review_content_review_verdict_grounding_sha_mismatch"
        )
    if _as_text(content_review_verdict.get("reviewed_draft_sha256", "")) != _as_text(
        compile_record.get("promoted_source_draft_sha256", "")
    ):
        raise RuntimeError(
            "light_content_review_content_review_verdict_draft_sha_mismatch"
        )

    paper_tex_text = (
        paper_tex_path.read_text(encoding="utf-8")
        if paper_tex_required
        else ""
    )
    assessment = page_budget_runtime._assess_pdf_page_budget(
        pdf_path=pdf_path,
        page_constraints=_as_dict(bundle.get("page_constraints", {})),
    )
    if int(page_budget_record.get("actual_main_page_count", 0) or 0) != int(
        assessment.get("actual_main_page_count", 0) or 0
    ):
        raise RuntimeError(
            "light_content_review_page_budget_record_main_page_count_mismatch"
        )
    if _ordered_unique_ints(page_budget_record.get("counted_main_page_numbers", [])) != (
        _ordered_unique_ints(assessment.get("counted_main_page_numbers", []))
    ):
        raise RuntimeError(
            "light_content_review_page_budget_record_counted_pages_mismatch"
        )
    if "main_text_page_limit" in page_budget_record and int(
        page_budget_record.get("main_text_page_limit", 0) or 0
    ) != int(assessment.get("main_text_page_limit", 0) or 0):
        raise RuntimeError(
            "light_content_review_page_budget_record_main_text_page_limit_mismatch"
        )
    if "limitations_boundary_satisfied" in page_budget_record and bool(
        page_budget_record.get("limitations_boundary_satisfied", True)
    ) != bool(assessment.get("limitations_boundary_satisfied", True)):
        raise RuntimeError(
            "light_content_review_page_budget_record_limitations_boundary_mismatch"
        )
    if "limitations_boundary_reason" in page_budget_record and _as_text(
        page_budget_record.get("limitations_boundary_reason", "")
    ) != _as_text(assessment.get("limitations_boundary_reason", "")):
        raise RuntimeError(
            "light_content_review_page_budget_record_limitations_boundary_reason_mismatch"
        )
    if "limitations_overflow_page_numbers" in page_budget_record and _ordered_unique_ints(
        page_budget_record.get("limitations_overflow_page_numbers", [])
    ) != _ordered_unique_ints(assessment.get("limitations_overflow_page_numbers", [])):
        raise RuntimeError(
            "light_content_review_page_budget_record_limitations_overflow_pages_mismatch"
        )

    return {
        "bundle_path": bundle_path,
        "page_budget_bundle_path": page_budget_bundle_path,
        "page_budget_bundle_sha256": current_page_budget_bundle_sha256,
        "page_budget_bundle": page_budget_bundle,
        "page_budget_record_path": page_budget_record_path,
        "page_budget_record_sha256": current_page_budget_record_sha256,
        "page_budget_record": page_budget_record,
        "compile_record_path": compile_record_path,
        "compile_record_sha256": current_compile_record_sha256,
        "compile_record": compile_record,
        "paper_path": paper_path,
        "paper_sha256": current_paper_sha256,
        "content_review_verdict_path": content_review_verdict_path,
        "content_review_verdict_sha256": current_content_review_verdict_sha256,
        "content_review_verdict": content_review_verdict,
        "grounding_path": grounding_path,
        "grounding_sha256": current_grounding_sha256,
        "grounding_payload": grounding_payload,
        "figure_cards_manifest_path": figure_cards_manifest_path,
        "figure_cards_manifest_sha256": current_figure_cards_manifest_sha256,
        "figure_cards_manifest": figure_cards_manifest,
        "pdf_path": pdf_path,
        "pdf_sha256": current_pdf_sha256,
        "paper_tex_required": paper_tex_required,
        "paper_tex_path": paper_tex_path,
        "paper_tex_sha256": current_paper_tex_sha256,
        "paper_tex_text": paper_tex_text,
        "max_rounds": int(bundle.get("max_rounds", 0) or 0),
        "assessment": assessment,
        "verdict_output_path": verdict_output_path,
        "issue_packet_output_path": issue_packet_output_path,
    }


def _is_appendix_only_figure(figure_card: dict[str, Any]) -> bool:
    figure_type = _as_text(figure_card.get("figure_type", "")).lower()
    allowed_locations = [
        _as_text(item).lower()
        for item in _as_list(figure_card.get("allowed_locations", []))
        if _as_text(item)
    ]
    if figure_type == "appendix":
        return True
    return bool(allowed_locations) and all(location == "appendix" for location in allowed_locations)


def _visual_target_section(figure_asset: dict[str, Any]) -> str:
    try:
        return compile_runtime._figure_asset_target_section(figure_asset)
    except RuntimeError as exc:
        raise RuntimeError(
            "light_content_review_compile_record_visual_contract_invalid:"
            + str(exc).strip()
        ) from exc


def _visual_latex_anchor_section(figure_asset: dict[str, Any]) -> str:
    figure_id = _as_text(figure_asset.get("figure_id", ""))
    scientific_section_id = _visual_target_section(figure_asset)
    placement = _as_dict(
        compile_runtime.COMPILE_FIGURE_LATEX_PLACEMENT_BY_ID.get(figure_id, {})
    )
    anchor_section_id = _as_text(
        placement.get(
            "latex_queue_anchor_section",
            placement.get("target_section", scientific_section_id),
        ),
        default=scientific_section_id,
    ).lower()
    if anchor_section_id in (*compile_runtime.COMPILE_MAIN_SECTION_IDS, "appendix"):
        return anchor_section_id
    return scientific_section_id


def _section_spans(tex_source: str) -> dict[str, tuple[int, int]]:
    ordered_section_ids = (
        "abstract",
        "introduction",
        "related_work",
        "methodology",
        "experiments",
        "conclusion",
        "limitations",
        "appendix",
    )
    starts: list[tuple[str, int]] = []
    for section_id in ordered_section_ids:
        match = _SECTION_START_RES[section_id].search(str(tex_source or ""))
        if match is None:
            continue
        starts.append((section_id, int(match.start())))
    spans: dict[str, tuple[int, int]] = {}
    for index, (section_id, start) in enumerate(starts):
        next_start = starts[index + 1][1] if index + 1 < len(starts) else len(tex_source)
        spans[section_id] = (start, next_start)
    return spans


def _offset_in_section(
    *,
    block_start: int,
    section_id: str,
    section_spans: dict[str, tuple[int, int]],
) -> bool:
    span = section_spans.get(section_id)
    if span is None:
        return False
    section_start, section_end = span
    return section_start <= int(block_start) < section_end


def _latex_gap_is_whitespace_or_comment(text: str) -> bool:
    for line in str(text or "").splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("%"):
            return False
    return True


def _before_section_anchor_allows_block(
    *,
    tex_source: str,
    figure_asset: dict[str, Any],
    block_start: int,
    block_end: int,
    target_section_id: str,
    section_spans: dict[str, tuple[int, int]],
) -> bool:
    figure_id = _as_text(figure_asset.get("figure_id", ""))
    placement = _as_dict(
        compile_runtime.COMPILE_FIGURE_LATEX_PLACEMENT_BY_ID.get(figure_id, {})
    )
    if _as_text(placement.get("insertion", "")).lower() != "before_section":
        return False
    anchor_section_id = _as_text(
        placement.get(
            "latex_queue_anchor_section",
            placement.get("target_section", target_section_id),
        ),
        default=target_section_id,
    ).lower()
    if anchor_section_id != target_section_id:
        return False
    target_span = section_spans.get(target_section_id)
    if target_span is None:
        return False
    target_heading_start, _target_section_end = target_span
    if not (0 <= block_start < block_end <= target_heading_start):
        return False
    section_order = list(compile_runtime.COMPILE_MAIN_SECTION_IDS)
    if target_section_id not in section_order:
        return False
    target_index = section_order.index(target_section_id)
    if target_index <= 0:
        return False
    previous_section_id = section_order[target_index - 1]
    if not _offset_in_section(
        block_start=block_start,
        section_id=previous_section_id,
        section_spans=section_spans,
    ):
        return False
    gap_text = str(tex_source or "")[int(block_end) : int(target_heading_start)]
    return _latex_gap_is_whitespace_or_comment(gap_text)


def _collect_light_review_issues(loaded: dict[str, Any]) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    page_budget_record = loaded["page_budget_record"]
    assessment = loaded["assessment"]
    tex_source = str(loaded.get("paper_tex_text", "") or "")

    limitations_start_page = int(
        page_budget_record.get("limitations_start_page_estimate", 0) or 0
    )
    references_start_page = int(
        page_budget_record.get("references_start_page_estimate", 0) or 0
    )
    appendix_start_page = int(
        page_budget_record.get("appendix_start_page_estimate", 0) or 0
    )
    target_main_pages = int(page_budget_record.get("main_text_page_target", 0) or 0)
    actual_main_pages = int(page_budget_record.get("actual_main_page_count", 0) or 0)
    main_text_page_limit = _record_or_assessment_int(
        page_budget_record=page_budget_record,
        assessment=assessment,
        field="main_text_page_limit",
    )
    limitations_boundary_satisfied = _record_or_assessment_bool(
        page_budget_record=page_budget_record,
        assessment=assessment,
        field="limitations_boundary_satisfied",
        default=True,
    )
    limitations_boundary_reason = _record_or_assessment_text(
        page_budget_record=page_budget_record,
        assessment=assessment,
        field="limitations_boundary_reason",
    )
    limitations_overflow_page_numbers = _record_or_assessment_int_list(
        page_budget_record=page_budget_record,
        assessment=assessment,
        field="limitations_overflow_page_numbers",
    )

    if main_text_page_limit > 0 and not limitations_boundary_satisfied:
        issue_pages = limitations_overflow_page_numbers or [
            page_number
            for page_number in [limitations_start_page, references_start_page, appendix_start_page]
            if page_number > 0
        ]
        issues.append(
            _issue(
                category="boundary_drift",
                summary="Limitations exceed the active main-text page boundary.",
                detail=(
                    f"The active PDF does not keep Limitations fully within page "
                    f"{main_text_page_limit} before References or Appendix. "
                    f"Boundary reason: {limitations_boundary_reason or 'unknown'}."
                ),
                required_action="restore_limitations_within_main_text_limit",
                page_numbers=issue_pages,
            )
        )

    if (
        limitations_start_page > 0
        and references_start_page > 0
        and (
            limitations_start_page > references_start_page
            or (
                limitations_start_page == references_start_page
                and not _limitations_precede_references_in_tex(tex_source)
            )
        )
    ):
        issues.append(
            _issue(
                category="boundary_drift",
                summary="Limitations drifted behind References in the active PDF boundary map.",
                detail=(
                    "The active page-budget record places Limitations at or after References, "
                    "which violates the frozen vFinal ordering."
                ),
                required_action="restore_limitations_boundary",
                page_numbers=[limitations_start_page, references_start_page],
            )
        )
    if (
        limitations_start_page > 0
        and appendix_start_page > 0
        and limitations_start_page >= appendix_start_page
    ):
        issues.append(
            _issue(
                category="boundary_drift",
                summary="Limitations drifted into or behind Appendix territory.",
                detail=(
                    "The active page-budget record places Limitations at or after Appendix, "
                    "so the main-text/backmatter boundary is no longer coherent."
                ),
                required_action="restore_limitations_boundary",
                page_numbers=[limitations_start_page, appendix_start_page],
            )
        )
    if target_main_pages > 0 and actual_main_pages != target_main_pages:
        issues.append(
            _issue(
                category="boundary_drift",
                summary="The active PDF no longer satisfies the frozen main-text page budget.",
                detail=(
                    f"The active PDF reports {actual_main_pages} counted main-text pages "
                    f"for a frozen target of {target_main_pages}."
                ),
                required_action="rerun_page_budget_adjustment",
                page_numbers=_ordered_unique_ints(
                    assessment.get("counted_main_page_numbers", [])
                ),
            )
        )

    limitations_match = _LIMITATIONS_SECTION_RE.search(tex_source)
    appendix_match = _APPENDIX_SECTION_RE.search(tex_source)
    references_match = _REFERENCES_SECTION_RE.search(tex_source)
    figure_blocks = _figure_blocks_by_label(tex_source)
    section_spans = _section_spans(tex_source)
    if not limitations_match:
        issues.append(
            _issue(
                category="limitations_misuse",
                summary="The active TeX source lost the explicit Limitations heading.",
                detail=(
                    "Step 16 requires the post-page-budget TeX surface to keep an explicit "
                    "Limitations section before render."
                ),
                required_action="restore_limitations_boundary",
                page_numbers=[limitations_start_page] if limitations_start_page > 0 else [],
            )
        )
    else:
        block_end_positions = [
            match.start()
            for match in (references_match, appendix_match)
            if match is not None and match.start() > limitations_match.end()
        ]
        block_end = min(block_end_positions) if block_end_positions else len(tex_source)
        limitations_block = tex_source[limitations_match.end() : block_end]
        if any(
            token in limitations_block
            for token in (
                r"\includegraphics",
                r"\begin{table",
                r"\input{",
                r"\caption{",
                r"\label{fig:",
                r"\label{tab:",
            )
        ):
            issues.append(
                _issue(
                    category="limitations_misuse",
                    summary="The post-page-budget Limitations block now carries visual float content.",
                    detail=(
                        "The active TeX Limitations block contains figure/table float markers, "
                        "which turns Limitations into an overflow container."
                    ),
                    required_action="restore_limitations_boundary",
                    page_numbers=[limitations_start_page] if limitations_start_page > 0 else [],
                )
            )

    appendix_marker_offset = appendix_match.start() if appendix_match is not None else -1
    compile_figure_assets = [
        row
        for row in _as_list(loaded["compile_record"].get("figure_assets", []))
        if isinstance(row, dict)
    ]
    figure_cards = [
        row
        for row in _as_list(loaded["figure_cards_manifest"].get("figure_cards", []))
        if isinstance(row, dict)
    ]
    manifest_by_figure_id = {
        _as_text(row.get("figure_id", "")): row
        for row in figure_cards
        if _as_text(row.get("figure_id", ""))
    }
    for figure_asset in compile_figure_assets:
        figure_id = _as_text(figure_asset.get("figure_id", ""))
        if not figure_id:
            continue
        label = _latex_label_id(figure_id)
        figure_block = _as_dict(figure_blocks.get(label, {}))
        block_start = int(figure_block.get("start", -1) or -1)
        block_end = int(figure_block.get("end", -1) or -1)
        active_caption = _as_text(figure_block.get("caption", ""))
        target_section_id = _visual_target_section(figure_asset)
        latex_anchor_section_id = _visual_latex_anchor_section(figure_asset)
        main_page_numbers = _ordered_unique_ints(
            assessment.get("counted_main_page_numbers", [])
        )
        appendix_page_numbers = (
            [appendix_start_page] if appendix_start_page > 0 else []
        )
        if target_section_id in compile_runtime.COMPILE_MAIN_SECTION_IDS and block_start < 0:
            issues.append(
                _issue(
                    category="figure_table_placement_drift",
                    summary="A promoted main-text visual block disappeared from the active TeX surface.",
                    detail=(
                        f"Main-text visual `{figure_id}` is present in the frozen compile record "
                        "but no longer has an active TeX figure block after page-budget edits."
                    ),
                    required_action="restore_visual_block",
                    page_numbers=main_page_numbers,
                    related_figure_ids=[figure_id],
                )
            )
            continue
        if target_section_id == "appendix" and block_start < 0:
            issues.append(
                _issue(
                    category="figure_table_placement_drift",
                    summary="A promoted appendix visual block disappeared from the active TeX surface.",
                    detail=(
                        f"Appendix visual `{figure_id}` is present in the frozen compile record "
                        "but no longer has an active TeX figure block after page-budget edits."
                    ),
                    required_action="restore_visual_block",
                    page_numbers=appendix_page_numbers,
                    related_figure_ids=[figure_id],
                )
            )
            continue
        manifest_figure_card = _as_dict(manifest_by_figure_id.get(figure_id, {}))
        if _is_appendix_only_figure(manifest_figure_card) and appendix_marker_offset >= 0 and (
            0 <= block_start < appendix_marker_offset
        ):
            issues.append(
                _issue(
                    category="figure_table_placement_drift",
                    summary="An appendix-only visual drifted ahead of the appendix boundary.",
                    detail=(
                        f"Appendix-only visual `{figure_id}` appears in the active TeX before "
                        "the appendix marker after page-budget edits."
                    ),
                    required_action="move_visual_back_to_appendix",
                    page_numbers=appendix_page_numbers,
                    related_figure_ids=[figure_id],
                )
            )
        if (
            target_section_id in compile_runtime.COMPILE_MAIN_SECTION_IDS
            and appendix_marker_offset >= 0
            and block_start >= appendix_marker_offset
        ):
            issues.append(
                _issue(
                    category="figure_table_placement_drift",
                    summary="A promoted main-text visual drifted into appendix territory.",
                    detail=(
                        f"Main-text visual `{figure_id}` now appears at or after the appendix marker "
                        f"even though the frozen compile contract targeted it to main section `{target_section_id}`."
                    ),
                    required_action="move_visual_back_to_main_text",
                    page_numbers=main_page_numbers,
                    related_figure_ids=[figure_id],
                )
            )
        elif (
            target_section_id in compile_runtime.COMPILE_MAIN_SECTION_IDS
            and block_start >= 0
            and not _offset_in_section(
                block_start=block_start,
                section_id=latex_anchor_section_id,
                section_spans=section_spans,
            )
            and not _before_section_anchor_allows_block(
                tex_source=tex_source,
                figure_asset=figure_asset,
                block_start=block_start,
                block_end=block_end,
                target_section_id=latex_anchor_section_id,
                section_spans=section_spans,
            )
        ):
            issues.append(
                _issue(
                    category="figure_table_placement_drift",
                    summary="A promoted main-text visual drifted out of its assigned main section.",
                    detail=(
                        f"Main-text visual `{figure_id}` no longer appears inside the active TeX span "
                        f"for LaTeX anchor section `{latex_anchor_section_id}` after page-budget edits "
                        f"(scientific section `{target_section_id}`)."
                    ),
                    required_action="move_visual_back_to_main_text",
                    page_numbers=main_page_numbers,
                    related_figure_ids=[figure_id],
                )
            )
        if block_start >= 0 and active_caption and _caption_word_count(active_caption) < 4:
            issues.append(
                _issue(
                    category="caption_over_compression",
                    summary="A promoted visual caption is too compressed for the light review gate.",
                    detail=(
                        f"Visual `{figure_id}` keeps only a very short active TeX caption after page-budget "
                        "lineage, which is now below the light-review readability floor."
                    ),
                    required_action="expand_caption",
                    page_numbers=appendix_page_numbers if target_section_id == "appendix" else main_page_numbers,
                    related_figure_ids=[figure_id],
                )
            )

    deduped: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for issue in issues:
        key = (
            _as_text(issue.get("category", "")),
            _as_text(issue.get("required_action", "")),
            _as_text(issue.get("detail", "")),
        )
        if key in seen:
            continue
        seen.add(key)
        deduped.append(issue)
    for index, issue in enumerate(deduped, start=1):
        issue["issue_id"] = f"light_content_review_issue_{index}"
        issue["status"] = "open"
    return deduped


def run_light_content_review(*, paths: dict[str, Path]) -> dict[str, Any]:
    cleanup_light_content_review_outputs(paths=paths)
    bundle = _bundle_payload(Path(paths["light_content_review_bundle_path"]))
    loaded = _load_inputs(bundle, paths=paths)

    issues = _collect_light_review_issues(loaded)
    review_verdict = "revise" if issues else "pass"
    issue_count = len(issues)
    blocking_issue_ids = [
        _as_text(issue.get("issue_id", ""))
        for issue in issues
        if _as_text(issue.get("severity", "")) == "blocking"
    ]
    blocking_issue_count = len(blocking_issue_ids)
    light_content_review_status = "completed" if review_verdict == "pass" else "blocked"
    blocked_reason = "" if review_verdict == "pass" else "light_content_review_blocked_by_review"
    summary = (
        "Pass. Step 16 light review found no post-page-budget drift issues on the active canonical artifacts."
        if review_verdict == "pass"
        else "Revise. Step 16 light review found post-page-budget drift issues before render capture."
    )

    issue_packet_payload = {
        "schema_version": PAPER_STAGE_V2_LIGHT_CONTENT_REVIEW_ISSUE_PACKET_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "review_verdict": review_verdict,
        "light_content_review_status": light_content_review_status,
        "blocked_reason": blocked_reason,
        "summary": summary,
        "issue_count": issue_count,
        "blocking_issue_count": blocking_issue_count,
        "blocking_issue_ids": blocking_issue_ids,
        "light_content_review_bundle_path": str(loaded["bundle_path"]),
        "light_content_review_bundle_sha256": _sha256_file(loaded["bundle_path"]),
        "page_budget_bundle_path": str(loaded["page_budget_bundle_path"]),
        "page_budget_bundle_sha256": loaded["page_budget_bundle_sha256"],
        "page_budget_record_path": str(loaded["page_budget_record_path"]),
        "page_budget_record_sha256": loaded["page_budget_record_sha256"],
        "compile_record_path": str(loaded["compile_record_path"]),
        "compile_record_sha256": loaded["compile_record_sha256"],
        "paper_path": str(loaded["paper_path"]),
        "paper_sha256": loaded["paper_sha256"],
        "content_review_verdict_path": str(loaded["content_review_verdict_path"]),
        "content_review_verdict_sha256": loaded["content_review_verdict_sha256"],
        "reviewed_grounding_path": str(loaded["grounding_path"]),
        "reviewed_grounding_sha256": loaded["grounding_sha256"],
        "figure_cards_manifest_path": str(loaded["figure_cards_manifest_path"]),
        "figure_cards_manifest_sha256": loaded["figure_cards_manifest_sha256"],
        "pdf_path": str(loaded["pdf_path"]),
        "pdf_sha256": loaded["pdf_sha256"],
        "paper_tex_path": str(loaded["paper_tex_path"]) if loaded["paper_tex_required"] else "",
        "paper_tex_sha256": loaded["paper_tex_sha256"] if loaded["paper_tex_required"] else "",
        "issues": issues,
        "review_scope_summary": {
            "main_text_page_target": int(
                loaded["page_budget_record"].get("main_text_page_target", 0) or 0
            ),
            "actual_main_page_count": int(
                loaded["page_budget_record"].get("actual_main_page_count", 0) or 0
            ),
            "main_text_page_limit": _record_or_assessment_int(
                page_budget_record=loaded["page_budget_record"],
                assessment=loaded["assessment"],
                field="main_text_page_limit",
            ),
            "limitations_boundary_satisfied": _record_or_assessment_bool(
                page_budget_record=loaded["page_budget_record"],
                assessment=loaded["assessment"],
                field="limitations_boundary_satisfied",
                default=True,
            ),
            "limitations_boundary_reason": _record_or_assessment_text(
                page_budget_record=loaded["page_budget_record"],
                assessment=loaded["assessment"],
                field="limitations_boundary_reason",
            ),
            "limitations_overflow_page_numbers": _record_or_assessment_int_list(
                page_budget_record=loaded["page_budget_record"],
                assessment=loaded["assessment"],
                field="limitations_overflow_page_numbers",
            ),
            "limitations_start_page_estimate": int(
                loaded["page_budget_record"].get("limitations_start_page_estimate", 0) or 0
            ),
            "references_start_page_estimate": int(
                loaded["page_budget_record"].get("references_start_page_estimate", 0) or 0
            ),
            "appendix_start_page_estimate": int(
                loaded["page_budget_record"].get("appendix_start_page_estimate", 0) or 0
            ),
            "max_rounds": int(loaded["max_rounds"]),
            "rounds_attempted": 1,
        },
        "completed_at": _utc_now_iso(),
    }
    atomic_write_json(
        loaded["issue_packet_output_path"],
        issue_packet_payload,
        ensure_ascii=False,
        indent=2,
    )

    verdict_payload = {
        "schema_version": PAPER_STAGE_V2_LIGHT_CONTENT_REVIEW_VERDICT_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "review_verdict": review_verdict,
        "light_content_review_status": light_content_review_status,
        "blocked_reason": blocked_reason,
        "summary": summary,
        "issue_count": issue_count,
        "blocking_issue_count": blocking_issue_count,
        "blocking_issue_ids": blocking_issue_ids,
        "light_content_review_bundle_path": str(loaded["bundle_path"]),
        "light_content_review_bundle_sha256": _sha256_file(loaded["bundle_path"]),
        "page_budget_record_path": str(loaded["page_budget_record_path"]),
        "page_budget_record_sha256": loaded["page_budget_record_sha256"],
        "compile_record_path": str(loaded["compile_record_path"]),
        "compile_record_sha256": loaded["compile_record_sha256"],
        "paper_path": str(loaded["paper_path"]),
        "paper_sha256": loaded["paper_sha256"],
        "reviewed_grounding_path": str(loaded["grounding_path"]),
        "reviewed_grounding_sha256": loaded["grounding_sha256"],
        "pdf_path": str(loaded["pdf_path"]),
        "pdf_sha256": loaded["pdf_sha256"],
        "issue_packet_path": str(loaded["issue_packet_output_path"]),
        "completed_at": _utc_now_iso(),
    }
    atomic_write_json(
        loaded["verdict_output_path"],
        verdict_payload,
        ensure_ascii=False,
        indent=2,
    )

    output_files = [
        str(loaded["verdict_output_path"]),
        str(loaded["issue_packet_output_path"]),
    ]
    return {
        "bundle_payload": bundle,
        "review_verdict": review_verdict,
        "light_content_review_status": light_content_review_status,
        "blocked_reason": blocked_reason,
        "light_content_review_verdict_path": str(loaded["verdict_output_path"]),
        "light_content_review_issue_packet_path": str(
            loaded["issue_packet_output_path"]
        ),
        "issue_count": issue_count,
        "blocking_issue_count": blocking_issue_count,
        "output_files": output_files,
        "completion_contract_satisfied": all(
            Path(path).exists() for path in output_files
        ),
    }
