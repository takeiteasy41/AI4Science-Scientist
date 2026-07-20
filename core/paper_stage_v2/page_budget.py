from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.atomic_persistence import atomic_write_json, atomic_write_text
from core.multimodal_page_structure import (
    estimate_main_and_appendix_page_counts,
    page_section_markers_from_text,
    truncate_text_preserving_lines,
)
from core.pypdf_compat import import_pdf_reader

from . import compile as compile_runtime
from .contracts import (
    PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION,
    PAPER_STAGE_V2_COMPILE_RECORD_SCHEMA_VERSION,
    PAPER_STAGE_V2_IMPL,
    PAPER_STAGE_V2_PAGE_BUDGET_RECORD_SCHEMA_VERSION,
)

try:
    import pymupdf
except ModuleNotFoundError:
    pymupdf = None

try:
    PdfReader = import_pdf_reader()
except ModuleNotFoundError:
    PdfReader = None


_PDF_PAGE_RE = re.compile(rb"/Type\s*/Page\b")
_ABSTRACT_HEADING_RE = re.compile(r"(?:^|\n)\s*Abstract\b", re.IGNORECASE)
_LIMITATIONS_HEADING_RE = re.compile(r"(?:^|\n)\s*Limitations\b", re.IGNORECASE)
_REFERENCES_HEADING_RE = re.compile(r"(?:^|\n)\s*(?:References|Bibliography)\b")
_APPENDIX_HEADING_RE = re.compile(
    r"(?:^|\n)\s*(?:Appendix\b|A\s+Additional Experimental Details\b)",
    re.IGNORECASE,
)
_REFERENCES_BOUNDARY_LINE_RE = re.compile(
    r"(?im)^[^\S\r\n]*(?:References|Bibliography)[^\S\r\n]*$"
)
_APPENDIX_BOUNDARY_LINE_RE = re.compile(
    r"(?im)^[^\S\r\n]*(?:Appendix|A\s+Additional Experimental Details)[^\S\r\n]*$"
)
_PAGE_NOISE_LINE_RE = re.compile(r"^(?:\d+|page\s+\d+)$", re.IGNORECASE)
_LIMITATIONS_SECTION_RE = re.compile(
    r"\\section\*?\{Limitations\}",
    re.IGNORECASE,
)
_PAGE_BREAK_MARKER_RE = re.compile(
    r"\n*% Added for V2 page-budget main-text break \d+\.\n\\clearpage\n?"
)
_TIGHTEN_MARKER = "% Added for V2 page-budget tightening."
_TIGHTEN_BLOCK = "\n".join(
    [
        _TIGHTEN_MARKER,
        r"\setlength{\textfloatsep}{6pt plus 1pt minus 2pt}",
        r"\setlength{\floatsep}{6pt plus 1pt minus 2pt}",
        r"\setlength{\intextsep}{6pt plus 1pt minus 2pt}",
        r"\setlength{\dbltextfloatsep}{8pt plus 1pt minus 2pt}",
        r"\setlength{\dblfloatsep}{6pt plus 1pt minus 2pt}",
        r"\setlength{\abovecaptionskip}{4pt}",
        r"\setlength{\belowcaptionskip}{0pt}",
    ]
)
_COMPACT_MARKER = "% Added for V2 page-budget compact overflow layout."
_COMPACT_BLOCK = "\n".join(
    [
        _COMPACT_MARKER,
        r"\setlength{\abovedisplayskip}{4pt plus 1pt minus 2pt}",
        r"\setlength{\belowdisplayskip}{4pt plus 1pt minus 2pt}",
        r"\setlength{\abovedisplayshortskip}{3pt plus 1pt minus 1pt}",
        r"\setlength{\belowdisplayshortskip}{3pt plus 1pt minus 1pt}",
        r"\setlength{\parskip}{0pt}",
    ]
)
_COMPACT_SINGLE_COLUMN_GRAPHICS_HEIGHT = r"0.24\textheight"
_COMPACT_GRAPHIC_EXEMPT_LABELS = {
    r"\label{fig:prior-method-limitations}",
}
_COMPACT_GRAPHIC_BEGIN = "% Added for V2 page-budget compact graphic begin."
_COMPACT_GRAPHIC_END = "% Added for V2 page-budget compact graphic end."
_COMPACT_FLOAT_BEGIN = "% Added for V2 page-budget compact float placement begin."
_COMPACT_FLOAT_END = "% Added for V2 page-budget compact float placement end."
_COMPACT_GRAPHIC_BLOCK_RE = re.compile(
    rf"{re.escape(_COMPACT_GRAPHIC_BEGIN)}\n"
    r"% (?P<original>[ \t]*\\includegraphics[^\r\n]*)\n"
    r"\\includegraphics[^\r\n]*\n"
    rf"{re.escape(_COMPACT_GRAPHIC_END)}"
)
_COMPACT_FLOAT_BLOCK_RE = re.compile(
    rf"{re.escape(_COMPACT_FLOAT_BEGIN)}\n"
    r"(?P<original>\\begin\{figure\}\[!t\])\n"
    rf"{re.escape(_COMPACT_FLOAT_END)}"
)
_INCLUDEGRAPHICS_LINE_RE = re.compile(r"(?m)^[ \t]*\\includegraphics[^\r\n]*$")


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
    error_prefix: str = "page_budget",
) -> dict[str, Any]:
    payload = _read_json(path)
    if not payload:
        raise RuntimeError(f"{error_prefix}_missing_or_invalid_input:{label}")
    if _as_text(payload.get("schema_version", "")) != expected_schema_version:
        raise RuntimeError(
            f"{error_prefix}_schema_mismatch:"
            + f"{label}:{_as_text(payload.get('schema_version', '')) or 'missing'}"
        )
    return payload


def _required_bundle(path: Path) -> dict[str, Any]:
    payload = _read_json(path)
    if not payload:
        raise RuntimeError(f"page_budget_missing_or_invalid_bundle:{path.name}")
    if _as_text(payload.get("schema_version", "")) != PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION:
        raise RuntimeError(
            "page_budget_bundle_schema_mismatch:"
            + (_as_text(payload.get("schema_version", "")) or "missing")
        )
    return payload


def _required_round_budget(bundle: dict[str, Any]) -> int:
    paper_stage_policy_path = Path(_as_text(bundle.get("paper_stage_policy_path", "")))
    if not paper_stage_policy_path.exists():
        raise RuntimeError("page_budget_missing_or_invalid_input:paper_stage_policy")
    paper_stage_policy = _read_json(paper_stage_policy_path)
    round_budgets = _as_dict(paper_stage_policy.get("round_budgets", {}))
    max_rounds = int(round_budgets.get("page_budget_adjustment_loop_max_rounds", 0) or 0)
    if max_rounds <= 0:
        raise RuntimeError("page_budget_round_budget_invalid")
    return max_rounds


def _fallback_pdf_page_count(pdf_path: Path) -> int:
    try:
        payload = pdf_path.read_bytes()
    except Exception:
        return 0
    return len(_PDF_PAGE_RE.findall(payload))


def _read_pdf_page_count(pdf_path: Path) -> int:
    if PdfReader is not None:
        try:
            reader = PdfReader(str(pdf_path))
            return len(reader.pages)
        except Exception:
            pass
    if pymupdf is not None:
        try:
            document = pymupdf.open(str(pdf_path))
            try:
                return sum(1 for _ in document)
            finally:
                document.close()
        except Exception:
            pass
    return _fallback_pdf_page_count(pdf_path)


def _extract_pdf_page_texts(pdf_path: Path) -> list[str]:
    if pymupdf is not None:
        try:
            document = pymupdf.open(str(pdf_path))
            try:
                return [str(page.get_text("text") or "") for page in document]
            finally:
                document.close()
        except Exception:
            pass
    if PdfReader is not None:
        try:
            reader = PdfReader(str(pdf_path))
            return [str(page.extract_text() or "") for page in reader.pages]
        except Exception:
            return []
    return []


def _first_nonempty_line(text: str) -> str:
    for raw_line in str(text or "").splitlines():
        cleaned = re.sub(r"\s+", " ", raw_line).strip()
        if cleaned:
            return cleaned
    return ""


def _truncate_text(text: str, limit: int = 160) -> str:
    compact = re.sub(r"\s+", " ", str(text or "").strip())
    if len(compact) <= limit:
        return compact
    return compact[: limit - 3].rstrip() + "..."


def _page_section_markers(page_text: str) -> list[str]:
    return page_section_markers_from_text(page_text)


def _is_blank_probe_row(row: dict[str, Any]) -> bool:
    first_line = _as_text(row.get("first_nonempty_line", ""))
    text_excerpt = _as_text(row.get("text_excerpt", ""))
    return not first_line and not text_excerpt


def _main_text_page_limit_from_constraints(
    page_constraints: dict[str, Any],
    *,
    target: int,
) -> tuple[int, str]:
    if target > 0:
        return target, "main_text_page_target"
    page_limit = int(page_constraints.get("page_limit", 0) or 0)
    if page_limit > 0:
        return page_limit, "page_limit"
    return 0, ""


def _has_substantive_page_text(text: str) -> bool:
    for raw_line in str(text or "").splitlines():
        line = re.sub(r"\s+", " ", raw_line).strip()
        if not line:
            continue
        if _PAGE_NOISE_LINE_RE.fullmatch(line):
            continue
        return True
    return False


def _first_backmatter_boundary(text: str) -> tuple[int, str] | None:
    matches: list[tuple[int, str]] = []
    references_match = _REFERENCES_BOUNDARY_LINE_RE.search(str(text or ""))
    appendix_match = _APPENDIX_BOUNDARY_LINE_RE.search(str(text or ""))
    if references_match is not None:
        matches.append((int(references_match.start()), "references"))
    if appendix_match is not None:
        matches.append((int(appendix_match.start()), "appendix"))
    if not matches:
        return None
    return min(matches, key=lambda row: row[0])


def _assess_limitations_main_text_boundary(
    *,
    page_texts: list[str],
    page_count: int,
    main_text_page_limit: int,
    limitations_start_page: int,
) -> dict[str, Any]:
    if main_text_page_limit <= 0:
        return {
            "limitations_boundary_satisfied": True,
            "limitations_boundary_retry_needed": False,
            "limitations_boundary_reason": "",
            "limitations_overflow_page_numbers": [],
        }

    if limitations_start_page <= 0:
        return {
            "limitations_boundary_satisfied": False,
            "limitations_boundary_retry_needed": False,
            "limitations_boundary_reason": "limitations_anchor_missing",
            "limitations_overflow_page_numbers": [],
        }

    if limitations_start_page > main_text_page_limit:
        return {
            "limitations_boundary_satisfied": False,
            "limitations_boundary_retry_needed": True,
            "limitations_boundary_reason": "limitations_started_after_main_text_limit",
            "limitations_overflow_page_numbers": [limitations_start_page],
        }

    # A bibliography or appendix boundary may legitimately begin later on the
    # same page as Limitations. Once that ordered boundary has been observed,
    # text on subsequent pages belongs to back matter (including heading-less
    # continuation floats) and must not be classified as Limitations overflow.
    boundary_precedes_limitations = False
    last_main_page = min(main_text_page_limit, page_count)
    for page_number in range(limitations_start_page, last_main_page + 1):
        page_text = page_texts[page_number - 1] if page_number - 1 < len(page_texts) else ""
        boundary = _first_backmatter_boundary(page_text)
        if boundary is None:
            continue
        boundary_index, _ = boundary
        if page_number > limitations_start_page:
            return {
                "limitations_boundary_satisfied": True,
                "limitations_boundary_retry_needed": False,
                "limitations_boundary_reason": "",
                "limitations_overflow_page_numbers": [],
            }
        limitations_match = _LIMITATIONS_HEADING_RE.search(page_text)
        if limitations_match is not None and limitations_match.start() < boundary_index:
            return {
                "limitations_boundary_satisfied": True,
                "limitations_boundary_retry_needed": False,
                "limitations_boundary_reason": "",
                "limitations_overflow_page_numbers": [],
            }
        boundary_precedes_limitations = True

    if boundary_precedes_limitations:
        return {
            "limitations_boundary_satisfied": False,
            "limitations_boundary_retry_needed": False,
            "limitations_boundary_reason": "backmatter_precedes_limitations",
            "limitations_overflow_page_numbers": [],
        }

    overflow_pages: list[int] = []
    for page_number in range(main_text_page_limit + 1, page_count + 1):
        page_text = page_texts[page_number - 1] if page_number - 1 < len(page_texts) else ""
        if not _has_substantive_page_text(page_text):
            continue
        boundary = _first_backmatter_boundary(page_text)
        if boundary is None:
            overflow_pages.append(page_number)
            continue
        boundary_index, boundary_kind = boundary
        prefix_text = page_text[:boundary_index]
        if _has_substantive_page_text(prefix_text):
            return {
                "limitations_boundary_satisfied": False,
                "limitations_boundary_retry_needed": True,
                "limitations_boundary_reason": f"limitations_overflow_before_{boundary_kind}",
                "limitations_overflow_page_numbers": [page_number],
            }
        return {
            "limitations_boundary_satisfied": True,
            "limitations_boundary_retry_needed": False,
            "limitations_boundary_reason": "",
            "limitations_overflow_page_numbers": [],
        }

    if overflow_pages:
        return {
            "limitations_boundary_satisfied": False,
            "limitations_boundary_retry_needed": True,
            "limitations_boundary_reason": "missing_references_or_appendix_boundary",
            "limitations_overflow_page_numbers": overflow_pages,
        }
    return {
        "limitations_boundary_satisfied": True,
        "limitations_boundary_retry_needed": False,
        "limitations_boundary_reason": "",
        "limitations_overflow_page_numbers": [],
    }


def _assess_pdf_page_budget(
    *,
    pdf_path: Path,
    page_constraints: dict[str, Any],
) -> dict[str, Any]:
    page_texts = _extract_pdf_page_texts(pdf_path)
    page_count = max(_read_pdf_page_count(pdf_path), len(page_texts))
    if page_count <= 0:
        raise RuntimeError("page_budget_missing_or_invalid_pdf_page_count")

    page_probe_rows: list[dict[str, Any]] = []
    for page_number in range(1, page_count + 1):
        page_text = page_texts[page_number - 1] if page_number - 1 < len(page_texts) else ""
        page_probe_rows.append(
            {
                "page_number": page_number,
                "summary_line": _truncate_text(
                    _first_nonempty_line(page_text) or f"Page {page_number}",
                    limit=180,
                ),
                "first_nonempty_line": _truncate_text(
                    _first_nonempty_line(page_text),
                    limit=180,
                ),
                "text_excerpt": truncate_text_preserving_lines(page_text, limit=500),
                "heading_probe_text": page_text,
                "section_markers": _page_section_markers(page_text),
            }
        )

    anchor_detection = estimate_main_and_appendix_page_counts(
        page_probe_rows,
        page_count=page_count,
    )
    target = int(page_constraints.get("main_text_page_target", 0) or 0)
    main_text_page_limit, main_text_page_limit_source = _main_text_page_limit_from_constraints(
        page_constraints,
        target=target,
    )
    policy = _as_text(page_constraints.get("main_text_page_policy", "exact"), default="exact").lower()
    constraint = _as_text(
        page_constraints.get("main_text_page_constraint", "hard"),
        default="hard",
    ).lower()
    limitations_start_page = int(
        anchor_detection.get("limitations_start_page_estimate", 0) or 0
    )
    references_start_page = int(
        anchor_detection.get("references_start_page_estimate", 0) or 0
    )
    appendix_start_page = int(
        anchor_detection.get("appendix_start_page_estimate", 0) or 0
    )
    backmatter_start_page = int(
        anchor_detection.get("backmatter_start_page_estimate", 0) or 0
    )
    main_page_count_estimate = int(
        anchor_detection.get("main_page_count_estimate", 0) or 0
    )
    abstract_start_page = 0
    for row in page_probe_rows:
        page_number = int(row.get("page_number", 0) or 0)
        if page_number <= 0:
            continue
        summary_line = _as_text(row.get("summary_line", ""))
        text_excerpt = _as_text(row.get("text_excerpt", ""))
        if _ABSTRACT_HEADING_RE.search(summary_line) or _ABSTRACT_HEADING_RE.search(
            text_excerpt
        ):
            abstract_start_page = page_number
            break
    counted_main_page_numbers = [
        int(row.get("page_number", 0) or 0)
        for row in page_probe_rows
        if int(row.get("page_number", 0) or 0) > 0
        and (abstract_start_page <= 0 or int(row.get("page_number", 0) or 0) >= abstract_start_page)
        and (
            main_page_count_estimate <= 0
            or int(row.get("page_number", 0) or 0) <= main_page_count_estimate
        )
        and not _is_blank_probe_row(row)
    ]
    actual_main_page_count = len(counted_main_page_numbers)
    page_budget_mismatch = bool(
        target > 0 and policy == "exact" and actual_main_page_count != target
    )
    limitations_boundary = _assess_limitations_main_text_boundary(
        page_texts=page_texts,
        page_count=page_count,
        main_text_page_limit=main_text_page_limit,
        limitations_start_page=limitations_start_page,
    )
    return {
        "page_count": page_count,
        "page_probe_rows": page_probe_rows,
        "counted_main_page_numbers": counted_main_page_numbers,
        "main_text_page_target": target,
        "main_text_page_limit": main_text_page_limit,
        "main_text_page_limit_source": main_text_page_limit_source,
        "main_text_page_policy": policy or "exact",
        "main_text_page_constraint": constraint or "hard",
        "actual_main_page_count": actual_main_page_count,
        "main_page_count_estimate": actual_main_page_count,
        "shortfall_pages": max(0, target - actual_main_page_count),
        "overflow_pages": max(0, actual_main_page_count - target),
        "page_budget_mismatch": page_budget_mismatch,
        "page_budget_satisfied": not page_budget_mismatch,
        **limitations_boundary,
        "abstract_start_page_estimate": abstract_start_page,
        "limitations_start_page_estimate": limitations_start_page,
        "references_start_page_estimate": references_start_page,
        "appendix_start_page_estimate": appendix_start_page,
        "backmatter_start_page_estimate": backmatter_start_page,
        "backmatter_page_count_estimate": int(
            anchor_detection.get("backmatter_page_count_estimate", 0) or 0
        ),
        "anchor_detection": anchor_detection,
    }


def cleanup_page_budget_outputs(*, paths: dict[str, Path]) -> None:
    for output_path in (Path(paths["page_budget_record_path"]),):
        _cleanup_output(output_path)
        if output_path.exists():
            raise RuntimeError(
                "page_budget_cleanup_failed_stale_output:" + output_path.name
            )


def build_page_budget_bundle(*, paths: dict[str, Path]) -> dict[str, Any]:
    required_inputs = [
        ("compile_bundle", Path(paths["compile_bundle_path"])),
        ("compile_record", Path(paths["compile_record_path"])),
        ("compiled_pdf", Path(paths["pdf_path"])),
    ]
    missing_inputs = [label for label, path in required_inputs if not path.exists()]
    if missing_inputs:
        raise RuntimeError(
            "page_budget_missing_required_inputs:" + ",".join(missing_inputs)
        )

    compile_bundle_path = Path(paths["compile_bundle_path"]).resolve()
    compile_record_path = Path(paths["compile_record_path"]).resolve()
    pdf_path = Path(paths["pdf_path"]).resolve()
    compile_bundle = _required_bundle(compile_bundle_path)
    compile_record = _required_json(
        path=compile_record_path,
        label="compile_record",
        expected_schema_version=PAPER_STAGE_V2_COMPILE_RECORD_SCHEMA_VERSION,
    )

    current_compile_bundle_sha256 = _sha256_file(compile_bundle_path)
    current_compile_record_sha256 = _sha256_file(compile_record_path)
    current_pdf_sha256 = _sha256_file(pdf_path)
    if not current_compile_bundle_sha256:
        raise RuntimeError("page_budget_missing_or_invalid_input:compile_bundle")
    if not current_compile_record_sha256:
        raise RuntimeError("page_budget_missing_or_invalid_input:compile_record")
    if not current_pdf_sha256:
        raise RuntimeError("page_budget_missing_or_invalid_input:compiled_pdf")

    _require_canonical_path(
        actual_path=Path(_as_text(compile_bundle.get("bundle_path", ""))),
        expected_path=compile_bundle_path,
        error_code="page_budget_compile_bundle_declared_path_mismatch",
    )
    _require_canonical_path(
        actual_path=Path(_as_text(compile_bundle.get("pdf_output_path", ""))),
        expected_path=pdf_path,
        error_code="page_budget_compile_bundle_pdf_output_path_mismatch",
    )
    _require_canonical_path(
        actual_path=Path(_as_text(compile_bundle.get("compile_record_output_path", ""))),
        expected_path=compile_record_path,
        error_code="page_budget_compile_bundle_compile_record_output_path_mismatch",
    )
    _require_canonical_path(
        actual_path=Path(_as_text(compile_record.get("compile_bundle_path", ""))),
        expected_path=compile_bundle_path,
        error_code="page_budget_compile_record_compile_bundle_path_mismatch",
    )
    _require_canonical_path(
        actual_path=Path(_as_text(compile_record.get("pdf_output_path", ""))),
        expected_path=pdf_path,
        error_code="page_budget_compile_record_pdf_output_path_mismatch",
    )
    if _as_text(compile_record.get("compile_bundle_sha256", "")) != current_compile_bundle_sha256:
        raise RuntimeError("page_budget_compile_record_compile_bundle_sha_mismatch")
    if _as_text(compile_record.get("pdf_output_sha256", "")) != current_pdf_sha256:
        raise RuntimeError("page_budget_compile_record_pdf_output_sha_mismatch")

    page_constraints = _as_dict(compile_record.get("page_constraints", {}))
    if not page_constraints:
        page_constraints = _as_dict(compile_bundle.get("page_constraints", {}))
    if not page_constraints:
        raise RuntimeError("page_budget_missing_or_invalid_input:page_constraints")

    paper_tex_path = Path(paths["paper_tex_path"]).resolve()
    paper_tex_required = bool(compile_record.get("paper_tex_required", False))
    if paper_tex_required and not paper_tex_path.exists():
        raise RuntimeError("page_budget_missing_required_inputs:paper_tex")

    max_rounds = _required_round_budget(compile_bundle)
    visible_output_paths = [
        str(Path(paths["page_budget_record_path"]).resolve()),
        str(pdf_path),
    ]
    if paper_tex_required:
        visible_output_paths.append(str(paper_tex_path))

    return {
        "schema_version": PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "subflow_id": "page_budget_adjustment_loop",
        "display_name": "page-budget adjustment loop",
        "bundle_path": str(Path(paths["page_budget_bundle_path"]).resolve()),
        "status_file": str(Path(paths["subflows_path"]).resolve()),
        "implemented": True,
        "input_dependencies": [
            "compile_bundle.json",
            "paper_stage_v2/compile_record.json",
            "paper.pdf",
        ],
        "conditional_input_dependencies": ["paper.tex"] if paper_tex_required else [],
        "expected_outputs": [
            "paper.pdf",
            "paper_stage_v2/page_budget_record.json",
        ],
        "conditional_expected_outputs": ["paper.tex"] if paper_tex_required else [],
        "compile_bundle_path": str(compile_bundle_path),
        "compile_bundle_sha256": current_compile_bundle_sha256,
        "compile_record_path": str(compile_record_path),
        "compile_record_sha256": current_compile_record_sha256,
        "paper_stage_policy_path": _as_text(compile_bundle.get("paper_stage_policy_path", "")),
        "page_constraints": page_constraints,
        "max_rounds": max_rounds,
        "compile_backend": _as_text(compile_record.get("compile_backend", "")),
        "compile_engine": _as_text(compile_record.get("compile_engine", "")),
        "paper_tex_required": paper_tex_required,
        "paper_tex_path": str(paper_tex_path) if paper_tex_required else "",
        "paper_tex_sha256": _sha256_file(paper_tex_path) if paper_tex_required else "",
        "template_name": _as_text(compile_record.get("template_name", "")),
        "template_source_dir": _as_text(compile_record.get("template_source_dir", "")),
        "latex_engine": _as_text(compile_record.get("latex_engine", "")),
        "pdf_output_path": str(pdf_path),
        "pdf_output_sha256": current_pdf_sha256,
        "page_budget_record_output_path": str(
            Path(paths["page_budget_record_path"]).resolve()
        ),
        "visible_input_paths": [
            str(compile_bundle_path),
            str(compile_record_path),
            str(pdf_path),
            *([str(paper_tex_path)] if paper_tex_required else []),
        ],
        "visible_output_paths": visible_output_paths,
        "notes": [
            "Page-budget adjustment is a post-compile, pre-render loop over canonical paper.tex and paper.pdf only.",
            "The loop may change layout but must not rewrite paper.md semantics or upstream promotion lineage.",
        ],
    }


def materialize_page_budget_bundle(*, paths: dict[str, Path]) -> dict[str, Any]:
    bundle_payload = build_page_budget_bundle(paths=paths)
    atomic_write_json(
        Path(paths["page_budget_bundle_path"]),
        bundle_payload,
        ensure_ascii=False,
        indent=2,
    )
    return bundle_payload


def _bundle_payload(path: Path) -> dict[str, Any]:
    payload = _required_bundle(path)
    if _as_text(payload.get("subflow_id", "")) != "page_budget_adjustment_loop":
        raise RuntimeError("page_budget_missing_or_invalid_bundle:" + path.name)
    return payload


def _load_inputs(bundle: dict[str, Any], *, paths: dict[str, Path]) -> dict[str, Any]:
    bundle_path = Path(_as_text(bundle.get("bundle_path", "")))
    compile_bundle_path = Path(_as_text(bundle.get("compile_bundle_path", "")))
    compile_record_path = Path(_as_text(bundle.get("compile_record_path", "")))
    pdf_output_path = Path(_as_text(bundle.get("pdf_output_path", "")))
    page_budget_record_output_path = Path(
        _as_text(bundle.get("page_budget_record_output_path", ""))
    )
    paper_tex_path = Path(_as_text(bundle.get("paper_tex_path", "")))
    paper_tex_required = bool(bundle.get("paper_tex_required", False))

    _require_canonical_path(
        actual_path=bundle_path,
        expected_path=Path(paths["page_budget_bundle_path"]),
        error_code="page_budget_bundle_path_mismatch",
    )
    _require_canonical_path(
        actual_path=compile_bundle_path,
        expected_path=Path(paths["compile_bundle_path"]),
        error_code="page_budget_bundle_compile_bundle_path_mismatch",
    )
    _require_canonical_path(
        actual_path=compile_record_path,
        expected_path=Path(paths["compile_record_path"]),
        error_code="page_budget_bundle_compile_record_path_mismatch",
    )
    _require_canonical_path(
        actual_path=pdf_output_path,
        expected_path=Path(paths["pdf_path"]),
        error_code="page_budget_bundle_pdf_output_path_mismatch",
    )
    _require_canonical_path(
        actual_path=page_budget_record_output_path,
        expected_path=Path(paths["page_budget_record_path"]),
        error_code="page_budget_bundle_record_output_path_mismatch",
    )
    if paper_tex_required:
        _require_canonical_path(
            actual_path=paper_tex_path,
            expected_path=Path(paths["paper_tex_path"]),
            error_code="page_budget_bundle_paper_tex_path_mismatch",
        )

    current_compile_bundle_sha256 = _sha256_file(compile_bundle_path)
    current_compile_record_sha256 = _sha256_file(compile_record_path)
    current_pdf_sha256 = _sha256_file(pdf_output_path)
    current_paper_tex_sha256 = _sha256_file(paper_tex_path) if paper_tex_required else ""
    if not current_compile_bundle_sha256:
        raise RuntimeError("page_budget_missing_or_invalid_input:compile_bundle")
    if not current_compile_record_sha256:
        raise RuntimeError("page_budget_missing_or_invalid_input:compile_record")
    if not current_pdf_sha256:
        raise RuntimeError("page_budget_missing_or_invalid_input:compiled_pdf")
    if current_compile_bundle_sha256 != _as_text(bundle.get("compile_bundle_sha256", "")):
        raise RuntimeError("page_budget_bundle_compile_bundle_sha_mismatch")
    if current_compile_record_sha256 != _as_text(bundle.get("compile_record_sha256", "")):
        raise RuntimeError("page_budget_bundle_compile_record_sha_mismatch")
    if current_pdf_sha256 != _as_text(bundle.get("pdf_output_sha256", "")):
        raise RuntimeError("page_budget_bundle_pdf_output_sha_mismatch")
    if paper_tex_required and current_paper_tex_sha256 != _as_text(
        bundle.get("paper_tex_sha256", "")
    ):
        raise RuntimeError("page_budget_bundle_paper_tex_sha_mismatch")

    compile_bundle = _required_bundle(compile_bundle_path)
    compile_record = _required_json(
        path=compile_record_path,
        label="compile_record",
        expected_schema_version=PAPER_STAGE_V2_COMPILE_RECORD_SCHEMA_VERSION,
    )

    return {
        "bundle_path": bundle_path,
        "compile_bundle_path": compile_bundle_path,
        "compile_bundle_sha256": current_compile_bundle_sha256,
        "compile_bundle": compile_bundle,
        "compile_record_path": compile_record_path,
        "compile_record_sha256": current_compile_record_sha256,
        "compile_record": compile_record,
        "paper_stage_policy_path": Path(_as_text(bundle.get("paper_stage_policy_path", ""))),
        "page_constraints": _as_dict(bundle.get("page_constraints", {})),
        "max_rounds": int(bundle.get("max_rounds", 0) or 0),
        "compile_backend": _as_text(bundle.get("compile_backend", "")),
        "compile_engine": _as_text(bundle.get("compile_engine", "")),
        "paper_tex_required": paper_tex_required,
        "paper_tex_path": paper_tex_path,
        "paper_tex_sha256": current_paper_tex_sha256,
        "template_name": _as_text(bundle.get("template_name", "")),
        "template_source_dir": _as_text(bundle.get("template_source_dir", "")),
        "latex_engine": _as_text(bundle.get("latex_engine", "")),
        "pdf_output_path": pdf_output_path,
        "pdf_output_sha256": current_pdf_sha256,
        "page_budget_record_output_path": page_budget_record_output_path,
    }


def _strip_page_budget_adjustments(
    tex_source: str,
    *,
    allow_unverifiable_legacy: bool = False,
) -> str:
    text = str(tex_source or "")
    had_compact_marker = _COMPACT_MARKER in text
    has_reversible_compact_blocks = any(
        marker in text for marker in (_COMPACT_GRAPHIC_BEGIN, _COMPACT_FLOAT_BEGIN)
    )
    has_legacy_compact_injections = bool(
        had_compact_marker
        and not has_reversible_compact_blocks
        and (
            _COMPACT_SINGLE_COLUMN_GRAPHICS_HEIGHT in text
            or r"\begin{figure}[!t]" in text
        )
    )
    if has_legacy_compact_injections and not allow_unverifiable_legacy:
        raise RuntimeError("page_budget_legacy_compact_restore_unverifiable")
    text = _COMPACT_GRAPHIC_BLOCK_RE.sub(
        lambda match: match.group("original"),
        text,
    )
    text = _COMPACT_FLOAT_BLOCK_RE.sub(
        lambda _match: r"\begin{figure}[t]",
        text,
    )
    text = _PAGE_BREAK_MARKER_RE.sub("\n", text)
    text = text.replace(_TIGHTEN_BLOCK + "\n", "")
    text = text.replace(_TIGHTEN_BLOCK, "")
    text = text.replace(_COMPACT_BLOCK + "\n", "")
    text = text.replace(_COMPACT_BLOCK, "")
    if has_legacy_compact_injections:
        # Older runs predate reversible markers. Their exact injected options
        # and float force are still deterministic, so restore those variants.
        text = re.sub(
            rf"(?m)^(?P<indent>[ \t]*)\\includegraphics\[(?P<options>[^\r\n\]]*)\](?P<suffix>.*)$",
            _restore_legacy_compact_graphic,
            text,
        )
        text = text.replace(r"\begin{figure}[!t]", r"\begin{figure}[t]")
    return re.sub(r"\n{3,}", "\n\n", text).lstrip("\n")


def _restore_legacy_compact_graphic(match: re.Match[str]) -> str:
    options = [item.strip() for item in match.group("options").split(",") if item.strip()]
    if not any(
        item == rf"height={_COMPACT_SINGLE_COLUMN_GRAPHICS_HEIGHT}"
        for item in options
    ):
        return match.group(0)
    restored_options = [
        item
        for item in options
        if item != rf"height={_COMPACT_SINGLE_COLUMN_GRAPHICS_HEIGHT}"
        and item != "keepaspectratio"
    ]
    option_text = ",".join(restored_options)
    return (
        f"{match.group('indent')}\\includegraphics"
        + (f"[{option_text}]" if option_text else "")
        + match.group("suffix")
    )


def _tighten_main_text_layout(tex_source: str) -> str:
    text = _strip_page_budget_adjustments(tex_source)
    if _TIGHTEN_MARKER in text:
        return text
    if r"\setlength{\emergencystretch}{2em}" in text:
        text = text.replace(
            r"\setlength{\emergencystretch}{2em}",
            r"\setlength{\emergencystretch}{2em}" + "\n" + _TIGHTEN_BLOCK,
            1,
        )
    elif r"\begin{document}" in text:
        text = text.replace(r"\begin{document}", _TIGHTEN_BLOCK + "\n\n" + r"\begin{document}", 1)
    return text


def _compact_main_text_layout(tex_source: str) -> str:
    text = str(tex_source or "")
    if _COMPACT_MARKER in text:
        return text
    if _TIGHTEN_MARKER not in text:
        text = _tighten_main_text_layout(text)
    insertion_point = _TIGHTEN_BLOCK
    if insertion_point in text:
        text = text.replace(insertion_point, insertion_point + "\n" + _COMPACT_BLOCK, 1)
    elif r"\setlength{\emergencystretch}{2em}" in text:
        text = text.replace(
            r"\setlength{\emergencystretch}{2em}",
            r"\setlength{\emergencystretch}{2em}" + "\n" + _COMPACT_BLOCK,
            1,
        )
    elif r"\begin{document}" in text:
        text = text.replace(r"\begin{document}", _COMPACT_BLOCK + "\n\n" + r"\begin{document}", 1)
    def _compact_single_column_figure(match: re.Match[str]) -> str:
        block = match.group(0)
        compact_block = re.sub(r"\s+", "", block)
        if any(re.sub(r"\s+", "", label) in compact_block for label in _COMPACT_GRAPHIC_EXEMPT_LABELS):
            return block

        def _compact_graphic_line(graphic_match: re.Match[str]) -> str:
            original = graphic_match.group(0)
            option_match = re.match(
                r"(?P<prefix>[ \t]*\\includegraphics\s*)"
                r"\[(?P<options>[^\r\n\]]*)\](?P<suffix>.*)$",
                original,
            )
            if not option_match:
                return original
            options = [
                item.strip()
                for item in option_match.group("options").split(",")
                if item.strip()
            ]
            width_index = next(
                (
                    index
                    for index, item in enumerate(options)
                    if item.replace(" ", "") == r"width=\columnwidth"
                ),
                -1,
            )
            if width_index < 0 or any(item.split("=", 1)[0].strip() == "height" for item in options):
                return original
            inserted_options = [f"height={_COMPACT_SINGLE_COLUMN_GRAPHICS_HEIGHT}"]
            if not any(item.replace(" ", "") == "keepaspectratio" for item in options):
                inserted_options.append("keepaspectratio")
            compact_options = (
                options[: width_index + 1]
                + inserted_options
                + options[width_index + 1 :]
            )
            compacted = (
                f"{option_match.group('prefix')}[{','.join(compact_options)}]"
                f"{option_match.group('suffix')}"
            )
            return (
                f"{_COMPACT_GRAPHIC_BEGIN}\n"
                f"% {original}\n"
                f"{compacted}\n"
                f"{_COMPACT_GRAPHIC_END}"
            )

        return _INCLUDEGRAPHICS_LINE_RE.sub(_compact_graphic_line, block, count=1)

    text = re.sub(
        r"\\begin\{figure\}.*?\\end\{figure\}",
        _compact_single_column_figure,
        text,
        flags=re.DOTALL,
    )
    text = text.replace(
        r"\begin{figure}[t]",
        _COMPACT_FLOAT_BEGIN + "\n"
        + r"\begin{figure}[!t]"
        + "\n"
        + _COMPACT_FLOAT_END,
    )
    return text


def _compile_candidate_outputs(
    *,
    paths: dict[str, Path],
    tex_source: str,
    loaded: dict[str, Any],
) -> dict[str, Any]:
    if not loaded["paper_tex_required"]:
        raise RuntimeError("page_budget_compile_backend_requires_paper_tex")
    atomic_write_text(
        loaded["paper_tex_path"],
        tex_source,
        encoding="utf-8",
    )
    latex_compile = {}
    if loaded["compile_backend"] in compile_runtime.LATEX_COMPILE_BACKENDS:
        latex_compile = compile_runtime._compile_venue_latex(
            project_dir=Path(paths["project_dir"]).resolve(),
            paper_tex_path=loaded["paper_tex_path"],
            pdf_output_path=loaded["pdf_output_path"],
            template_source_dir=Path(loaded["template_source_dir"]).resolve(),
            template_name=loaded["template_name"],
            compile_backend=loaded["compile_backend"],
        )
    else:
        raise RuntimeError("page_budget_compile_backend_unsupported")
    return {
        "paper_tex_sha256": _sha256_file(loaded["paper_tex_path"]),
        "pdf_output_sha256": _sha256_file(loaded["pdf_output_path"]),
        "latex_compile": latex_compile,
    }


def _write_record(
    *,
    loaded: dict[str, Any],
    assessment: dict[str, Any],
    page_budget_status: str,
    blocked_reason: str,
    adjustments_applied: list[dict[str, Any]],
    canonical_restore: dict[str, Any] | None = None,
) -> dict[str, Any]:
    canonical_restore = canonical_restore if isinstance(canonical_restore, dict) else {}
    record_payload = {
        "schema_version": PAPER_STAGE_V2_PAGE_BUDGET_RECORD_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "page_budget_bundle_path": str(loaded["bundle_path"]),
        "page_budget_bundle_sha256": _sha256_file(loaded["bundle_path"]),
        "compile_bundle_path": str(loaded["compile_bundle_path"]),
        "compile_bundle_sha256": loaded["compile_bundle_sha256"],
        "compile_record_path": str(loaded["compile_record_path"]),
        "compile_record_sha256": loaded["compile_record_sha256"],
        "page_constraints": loaded["page_constraints"],
        "page_budget_status": page_budget_status,
        "blocked_reason": blocked_reason,
        "page_budget_satisfied": bool(assessment.get("page_budget_satisfied", False)),
        "page_budget_mismatch": bool(assessment.get("page_budget_mismatch", False)),
        "main_text_page_target": int(assessment.get("main_text_page_target", 0) or 0),
        "main_text_page_limit": int(assessment.get("main_text_page_limit", 0) or 0),
        "main_text_page_limit_source": _as_text(
            assessment.get("main_text_page_limit_source", "")
        ),
        "main_text_page_policy": _as_text(
            assessment.get("main_text_page_policy", "exact"),
            default="exact",
        ),
        "main_text_page_constraint": _as_text(
            assessment.get("main_text_page_constraint", "hard"),
            default="hard",
        ),
        "actual_main_page_count": int(assessment.get("actual_main_page_count", 0) or 0),
        "counted_main_page_numbers": [
            int(page_number)
            for page_number in _as_list(assessment.get("counted_main_page_numbers", []))
            if int(page_number or 0) > 0
        ],
        "shortfall_pages": int(assessment.get("shortfall_pages", 0) or 0),
        "overflow_pages": int(assessment.get("overflow_pages", 0) or 0),
        "limitations_boundary_satisfied": bool(
            assessment.get("limitations_boundary_satisfied", True)
        ),
        "limitations_boundary_retry_needed": bool(
            assessment.get("limitations_boundary_retry_needed", False)
        ),
        "limitations_boundary_reason": _as_text(
            assessment.get("limitations_boundary_reason", "")
        ),
        "limitations_overflow_page_numbers": [
            int(page_number)
            for page_number in _as_list(
                assessment.get("limitations_overflow_page_numbers", [])
            )
            if int(page_number or 0) > 0
        ],
        "page_count": int(assessment.get("page_count", 0) or 0),
        "abstract_start_page_estimate": int(
            assessment.get("abstract_start_page_estimate", 0) or 0
        ),
        "limitations_start_page_estimate": int(
            assessment.get("limitations_start_page_estimate", 0) or 0
        ),
        "references_start_page_estimate": int(
            assessment.get("references_start_page_estimate", 0) or 0
        ),
        "appendix_start_page_estimate": int(
            assessment.get("appendix_start_page_estimate", 0) or 0
        ),
        "backmatter_start_page_estimate": int(
            assessment.get("backmatter_start_page_estimate", 0) or 0
        ),
        "backmatter_page_count_estimate": int(
            assessment.get("backmatter_page_count_estimate", 0) or 0
        ),
        "paper_tex_required": bool(loaded["paper_tex_required"]),
        "paper_tex_path": str(loaded["paper_tex_path"]) if loaded["paper_tex_required"] else "",
        "paper_tex_sha256": _sha256_file(loaded["paper_tex_path"])
        if loaded["paper_tex_required"]
        else "",
        "pdf_output_path": str(loaded["pdf_output_path"]),
        "pdf_output_sha256": _sha256_file(loaded["pdf_output_path"]),
        "canonical_layout_restored": bool(canonical_restore),
        "canonical_restore": canonical_restore,
        "round_count": len(adjustments_applied),
        "adjustments_applied": adjustments_applied,
        "completed_at": _utc_now_iso(),
    }
    atomic_write_json(
        loaded["page_budget_record_output_path"],
        record_payload,
        ensure_ascii=False,
        indent=2,
    )
    return record_payload


def _page_budget_retry_needed(assessment: dict[str, Any]) -> bool:
    return bool(
        assessment.get("page_budget_mismatch", False)
        or assessment.get("limitations_boundary_retry_needed", False)
    )


def _limitations_boundary_unsatisfied(assessment: dict[str, Any]) -> bool:
    return bool(assessment.get("limitations_boundary_satisfied", True) is False)


def run_page_budget_adjustment_loop(*, paths: dict[str, Path]) -> dict[str, Any]:
    cleanup_page_budget_outputs(paths=paths)
    bundle = _bundle_payload(Path(paths["page_budget_bundle_path"]))
    loaded = _load_inputs(bundle, paths=paths)

    original_pdf_bytes = loaded["pdf_output_path"].read_bytes()
    original_tex_text = (
        loaded["paper_tex_path"].read_text(encoding="utf-8")
        if loaded["paper_tex_required"]
        else ""
    )
    current_tex_text = original_tex_text
    adjustments_applied: list[dict[str, Any]] = []
    canonical_restore: dict[str, Any] = {}

    try:
        canonical_tex_text = _strip_page_budget_adjustments(original_tex_text)
        if canonical_tex_text != original_tex_text:
            restore_details = _compile_candidate_outputs(
                paths=paths,
                tex_source=canonical_tex_text,
                loaded=loaded,
            )
            current_tex_text = canonical_tex_text
            canonical_restore = {
                "adjustment_mode": "restore_canonical_layout",
                "paper_tex_sha256": restore_details["paper_tex_sha256"],
                "pdf_output_sha256": restore_details["pdf_output_sha256"],
            }
        assessment = _assess_pdf_page_budget(
            pdf_path=loaded["pdf_output_path"],
            page_constraints=loaded["page_constraints"],
        )
        max_rounds = max(0, int(loaded["max_rounds"] or 0))
        for round_index in range(1, max_rounds + 1):
            if not _page_budget_retry_needed(assessment):
                break
            if (
                bool(assessment.get("page_budget_mismatch", False))
                and int(assessment.get("shortfall_pages", 0) or 0) > 0
            ):
                # Short papers need evidence-faithful draft expansion upstream.
                # Forced page breaks create blank review pages and hide the real
                # density failure, so the page-budget loop fails closed here.
                break
            if any(
                _as_text(row.get("adjustment_mode", "")) == "tighten_main_text_layout"
                for row in adjustments_applied
            ):
                adjustment_mode = "compact_main_text_layout"
                candidate_tex_text = _compact_main_text_layout(current_tex_text)
            else:
                adjustment_mode = "tighten_main_text_layout"
                candidate_tex_text = _tighten_main_text_layout(current_tex_text)
            if candidate_tex_text == current_tex_text:
                break

            compile_details = _compile_candidate_outputs(
                paths=paths,
                tex_source=candidate_tex_text,
                loaded=loaded,
            )
            current_tex_text = candidate_tex_text
            assessment = _assess_pdf_page_budget(
                pdf_path=loaded["pdf_output_path"],
                page_constraints=loaded["page_constraints"],
            )
            adjustments_applied.append(
                {
                    "round_index": round_index,
                    "adjustment_mode": adjustment_mode,
                    "actual_main_page_count_after_round": int(
                        assessment.get("actual_main_page_count", 0) or 0
                    ),
                    "page_budget_satisfied_after_round": bool(
                        assessment.get("page_budget_satisfied", False)
                    ),
                    "limitations_boundary_satisfied_after_round": bool(
                        assessment.get("limitations_boundary_satisfied", True)
                    ),
                    "limitations_boundary_reason_after_round": _as_text(
                        assessment.get("limitations_boundary_reason", "")
                    ),
                    "paper_tex_sha256": compile_details["paper_tex_sha256"],
                    "pdf_output_sha256": compile_details["pdf_output_sha256"],
                }
            )
            if not _page_budget_retry_needed(assessment):
                break

        if bool(assessment.get("page_budget_mismatch", False)):
            blocked_reason = "page_budget_target_not_reached"
            page_budget_status = "blocked"
        elif _limitations_boundary_unsatisfied(assessment):
            blocked_reason = "limitations_boundary_not_restored"
            page_budget_status = "blocked"
        else:
            blocked_reason = ""
            page_budget_status = "completed"
        record_payload = _write_record(
            loaded=loaded,
            assessment=assessment,
            page_budget_status=page_budget_status,
            blocked_reason=blocked_reason,
            adjustments_applied=adjustments_applied,
            canonical_restore=canonical_restore,
        )
        output_files = [
            str(loaded["page_budget_record_output_path"]),
            str(loaded["pdf_output_path"]),
        ]
        if loaded["paper_tex_required"]:
            output_files.append(str(loaded["paper_tex_path"]))
        return {
            "bundle_payload": bundle,
            "page_budget_status": page_budget_status,
            "blocked_reason": blocked_reason,
            "page_budget_record_path": str(loaded["page_budget_record_output_path"]),
            "actual_main_page_count": int(
                record_payload.get("actual_main_page_count", 0) or 0
            ),
            "main_text_page_target": int(
                record_payload.get("main_text_page_target", 0) or 0
            ),
            "page_budget_satisfied": bool(
                record_payload.get("page_budget_satisfied", False)
            ),
            "limitations_boundary_satisfied": bool(
                record_payload.get("limitations_boundary_satisfied", True)
            ),
            "limitations_boundary_retry_needed": bool(
                record_payload.get("limitations_boundary_retry_needed", False)
            ),
            "limitations_boundary_reason": _as_text(
                record_payload.get("limitations_boundary_reason", "")
            ),
            "limitations_overflow_page_numbers": _as_list(
                record_payload.get("limitations_overflow_page_numbers", [])
            ),
            "round_count": len(adjustments_applied),
            "output_files": output_files,
            "completion_contract_satisfied": loaded["page_budget_record_output_path"].exists(),
        }
    except Exception:
        loaded["pdf_output_path"].write_bytes(original_pdf_bytes)
        if loaded["paper_tex_required"]:
            atomic_write_text(
                loaded["paper_tex_path"],
                original_tex_text,
                encoding="utf-8",
            )
        cleanup_page_budget_outputs(paths=paths)
        raise
