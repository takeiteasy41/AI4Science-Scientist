from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import textwrap
import unicodedata
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

try:
    from PIL import Image

    _HAS_PIL = True
except ModuleNotFoundError:
    Image = None
    _HAS_PIL = False

from core.atomic_persistence import atomic_write_json, atomic_write_text
from core.paper_section_normalization import (
    clean_markdown_heading,
    normalize_markdown_to_six_sections,
)

from .contracts import (
    PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION,
    PAPER_STAGE_V2_CITATION_CANDIDATE_SET_SCHEMA_VERSION,
    PAPER_STAGE_V2_CITATION_VERIFICATION_VERDICT_SCHEMA_VERSION,
    PAPER_STAGE_V2_COMPILE_RECORD_SCHEMA_VERSION,
    PAPER_STAGE_V2_VISUAL_PLACEMENT_CONTRACT_SCHEMA_VERSION,
    PAPER_STAGE_V2_IMPL,
    PAPER_STAGE_V2_PROMOTE_RECORD_SCHEMA_VERSION,
    PAPER_STAGE_V2_REFERENCE_LAYOUT_PROFILE_SCHEMA_VERSION,
    PAPER_STAGE_V2_WRITEUP_INPUTS_MANIFEST_SCHEMA_VERSION,
)
from .governance import (
    assert_governance_input_paths_match,
    assert_governance_summary_match,
    load_and_validate_governance_inputs,
)
from .plotting import FIGURE_CARDS_MANIFEST_SCHEMA_VERSION


COMPILE_BACKEND_DETERMINISTIC_MARKDOWN_PDF = "deterministic_markdown_pdf"
COMPILE_BACKEND_AAAI_LATEX = "aaai_latex"
COMPILE_ENGINE_DETERMINISTIC_PDF_VERSION = "v2_native_deterministic_pdf_v1"
COMPILE_ENGINE_AAAI_LATEX_VERSION = "v2_aaai_latex_v1"
COMPILE_ENGINE_VERSION = COMPILE_ENGINE_DETERMINISTIC_PDF_VERSION
AAAI_TEMPLATE_DIR = (
    Path(__file__).resolve().parents[1]
    / "multimodal_writeup"
    / "templates"
    / "aaai_2027"
)
COMPILE_MAIN_SECTION_IDS = (
    "abstract",
    "introduction",
    "related_work",
    "methodology",
    "experiments",
    "conclusion",
)
COMPILE_MAIN_METHOD_FIGURE_ID = "main_method_overview"
COMPILE_MAIN_METHOD_FIGURE_SECTION_ID = "methodology"
COMPILE_FIGURE_LATEX_PLACEMENT_BY_ID = {
    "prior_method_limitations": {
        "target_section": "introduction",
        "insertion": "after_first_paragraph",
    },
    COMPILE_MAIN_METHOD_FIGURE_ID: {
        # Queue the double-column float before Related Work. A figure* emitted
        # immediately before Methodology is too late to reach page three.
        "latex_queue_anchor_section": "related_work",
        "insertion": "before_section",
        "pdf_contract": {
            "expected_page": 3,
            "top_fraction_max": 0.4,
        },
    },
    "main_result_table": {
        "latex_queue_anchor_section": "experiments",
        "insertion": "prepend",
        "pdf_contract": {
            "must_precede_sections": ["conclusion", "limitations", "references"],
        },
    },
}
COMPILE_FORBIDDEN_CAPTION_VENUE_TERMS = (
    "aaai",
    "acl",
    "emnlp",
    "iclr",
    "neurips",
)
AAAI_TEMPLATE_SUPPORT_FILES = ("aaai2027.sty", "aaai2027.bst")
LATEX_COMPILE_BACKENDS = {
    COMPILE_BACKEND_AAAI_LATEX,
}
_CITATION_MARKER_PATTERN = re.compile(r"\[@([A-Za-z0-9._:-]+)\]")
_RAW_TEX_INPUT_DIRECTIVE_PATTERN = re.compile(
    r"\\(?P<directive>input|include|includegraphics)\s*\{"
)
_LATEX_TEXT_MARKER_PATTERN = re.compile(
    r"\[@(?P<citation>[A-Za-z0-9._:-]+)\]"
    r"|(?P<reference>"
    r"Figure~\\ref\{fig:[A-Za-z0-9._:-]+\}"
    r"|Fig\.~\\ref\{fig:[A-Za-z0-9._:-]+\}"
    r"|Table~\\ref\{tab:[A-Za-z0-9._:-]+\}"
    r"|\\ref\{[A-Za-z0-9._:-]+\}"
    r")"
)
_LATEX_REF_PATTERN = re.compile(
    r"\\(?:ref|autoref|pageref)\s*\{\s*([^{}\s]+)\s*\}"
)
_LATEX_LABEL_PATTERN = re.compile(r"\\label\s*\{\s*([^{}\s]+)\s*\}")
_LATEX_INPUT_PATTERN = re.compile(
    r"\\(?:input|include)\s*\{\s*"
    r"(?:\\detokenize\{(?P<detokenized>[^{}]+)\}|(?P<plain>[^{}]+))"
    r"\s*\}"
)
_LATEX_REFERENCE_ALIASES = {
    "fig:main-ablation-effects": "fig:main-metric-delta-comparison",
}
_LATEX_UNRESOLVED_REFERENCE_PATTERN = re.compile(
    r"LaTeX Warning:\s+(?:Reference|Citation)\s+[`']([^`']+)[`'].*?undefined",
    re.IGNORECASE,
)
_LATEX_UNRESOLVED_REFERENCE_SUMMARY_PATTERN = re.compile(
    r"There were undefined (?:references|citations)\.",
    re.IGNORECASE,
)
LATEX_COMMAND_TIMEOUT_SECONDS = int(
    os.environ.get("MULTIMODAL_LATEX_COMMAND_TIMEOUT_SECONDS", "300")
)
LATEX_AUXILIARY_COMMAND_TIMEOUT_SECONDS = int(
    os.environ.get("MULTIMODAL_LATEX_AUXILIARY_TIMEOUT_SECONDS", "20")
)
LATEX_GRAPHIC_TRIM_WHITE_THRESHOLD = 245
LATEX_GRAPHIC_TRIM_MIN_MARGIN_FRACTION = 0.08
LATEX_GRAPHIC_TRIM_MAX_EDGE_FRACTION = 0.28
LATEX_GRAPHIC_TRIM_MIN_RETAINED_WIDTH_FRACTION = 0.35
LATEX_GRAPHIC_TRIM_MIN_RETAINED_HEIGHT_FRACTION = 0.25
LATEX_GRAPHIC_TRIM_PADDING_FRACTION = 0.015
LATEX_GRAPHIC_CROP_DIR_NAME = "_paper_stage_v2_crops"
LATEX_TOOLCHAIN_DIR_CANDIDATES = (
    str(os.environ.get("MIKTEX_BINDIR", "") or "").strip(),
    str(os.environ.get("MIKTEX_BIN_DIR", "") or "").strip(),
    str(os.environ.get("TEXLIVE_BINDIR", "") or "").strip(),
    r"E:\Programs\MiKTeX\miktex\bin\x64",
    r"C:\Program Files\MiKTeX\miktex\bin\x64",
)


def _compile_decisions_from_governance(
    governance_inputs: dict[str, Any],
) -> dict[str, Any]:
    submission_readiness_contract = (
        governance_inputs.get("submission_readiness_contract", {})
        if isinstance(governance_inputs.get("submission_readiness_contract", {}), dict)
        else {}
    )
    venue_profile = (
        governance_inputs.get("venue_profile", {})
        if isinstance(governance_inputs.get("venue_profile", {}), dict)
        else {}
    )
    compile_backend = str(
        submission_readiness_contract.get(
            "compile_backend",
            COMPILE_BACKEND_DETERMINISTIC_MARKDOWN_PDF,
        )
        or COMPILE_BACKEND_DETERMINISTIC_MARKDOWN_PDF
    ).strip() or COMPILE_BACKEND_DETERMINISTIC_MARKDOWN_PDF
    if compile_backend not in {
        COMPILE_BACKEND_DETERMINISTIC_MARKDOWN_PDF,
        COMPILE_BACKEND_AAAI_LATEX,
    }:
        raise RuntimeError(f"compile_backend_unsupported:{compile_backend or 'missing'}")
    paper_tex_required = bool(
        submission_readiness_contract.get("compile_require_tex", False)
    ) or compile_backend in LATEX_COMPILE_BACKENDS
    template_source_dir = ""
    template_name = ""
    latex_engine = ""
    if compile_backend in LATEX_COMPILE_BACKENDS:
        template_source_dir = str(
            Path(str(venue_profile.get("template_dir", "") or "").strip()).resolve()
        )
        template_name = "aaai_2027"
        latex_engine = "pdflatex"
    compile_engine = COMPILE_ENGINE_DETERMINISTIC_PDF_VERSION
    if compile_backend == COMPILE_BACKEND_AAAI_LATEX:
        compile_engine = COMPILE_ENGINE_AAAI_LATEX_VERSION
    return {
        "compile_backend": compile_backend,
        "compile_engine": compile_engine,
        "paper_tex_required": paper_tex_required,
        "template_name": template_name,
        "template_source_dir": template_source_dir,
        "latex_engine": latex_engine,
    }


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _as_text(value: Any, default: str = "") -> str:
    text = str(value or "").strip()
    return text if text else default


def _required_text(value: Any, *, error_code: str) -> str:
    text = _as_text(value)
    if not text:
        raise RuntimeError(error_code)
    return text


def _normalize_string_list(values: Any) -> list[str]:
    normalized: list[str] = []
    for value in _as_list(values):
        text = _as_text(value)
        if text and text not in normalized:
            normalized.append(text)
    return normalized


def _review_status_is_approved(review_status: Any) -> bool:
    return _as_text(review_status).lower().startswith("approved")


def _approved_main_visual_card_ids(rows: list[dict[str, Any]]) -> list[str]:
    visual_ids: list[str] = []
    for row in rows:
        figure_id = _as_text(row.get("figure_id", ""))
        if not figure_id or figure_id == COMPILE_MAIN_METHOD_FIGURE_ID:
            continue
        if _as_text(row.get("figure_type", "")).lower() != "main":
            continue
        artifact_kind = _as_text(
            row.get("artifact_kind", "figure"),
            default="figure",
        ).lower()
        if artifact_kind not in {"figure", "table"}:
            continue
        if _review_status_is_approved(row.get("review_status", "")):
            visual_ids.append(figure_id)
    return visual_ids


def _caption_has_venue_specific_terms(caption: str) -> str:
    lower_caption = _as_text(caption).lower()
    for term in COMPILE_FORBIDDEN_CAPTION_VENUE_TERMS:
        if re.search(rf"\b{re.escape(term)}\b", lower_caption):
            return term
    return ""


def _assert_main_method_figure_contract(
    figure_cards_manifest: dict[str, Any],
) -> None:
    rows = [
        row
        for row in _as_list(figure_cards_manifest.get("figure_cards", []))
        if isinstance(row, dict)
    ]
    method_rows = [
        row
        for row in rows
        if _as_text(row.get("figure_id", "")) == COMPILE_MAIN_METHOD_FIGURE_ID
    ]
    if not method_rows:
        return
    if len(method_rows) > 1:
        raise RuntimeError(
            "compile_main_method_figure_duplicate:"
            + COMPILE_MAIN_METHOD_FIGURE_ID
        )

    method_row = method_rows[0]
    approved_main_visual_ids = _approved_main_visual_card_ids(rows)
    review_status = _as_text(method_row.get("review_status", "")).lower()
    if not _review_status_is_approved(review_status):
        if approved_main_visual_ids:
            raise RuntimeError(
                "compile_main_method_figure_blocked:"
                + COMPILE_MAIN_METHOD_FIGURE_ID
                + ":review_status="
                + (review_status or "missing")
                + ":approved_main_visual_ids="
                + ",".join(approved_main_visual_ids)
            )
        return

    if _as_text(method_row.get("figure_type", "")).lower() != "main":
        raise RuntimeError(
            "compile_main_method_figure_type_mismatch:"
            + COMPILE_MAIN_METHOD_FIGURE_ID
        )
    artifact_kind = _as_text(
        method_row.get("artifact_kind", "figure"),
        default="figure",
    ).lower()
    if artifact_kind != "figure":
        raise RuntimeError(
            "compile_main_method_figure_kind_mismatch:"
            + COMPILE_MAIN_METHOD_FIGURE_ID
        )
    allowed_locations = [
        _as_text(value).lower()
        for value in _as_list(method_row.get("allowed_locations", []))
        if _as_text(value)
    ]
    if allowed_locations != [COMPILE_MAIN_METHOD_FIGURE_SECTION_ID]:
        raise RuntimeError(
            "compile_main_method_figure_placement_mismatch:"
            + COMPILE_MAIN_METHOD_FIGURE_ID
        )
    if not _as_text(method_row.get("figure_path", "")):
        raise RuntimeError(
            "compile_main_method_figure_path_missing:"
            + COMPILE_MAIN_METHOD_FIGURE_ID
        )
    leaked_term = _caption_has_venue_specific_terms(
        _as_text(method_row.get("caption_intent", ""))
    )
    if leaked_term:
        raise RuntimeError(
            "compile_main_method_figure_caption_venue_leak:"
            + COMPILE_MAIN_METHOD_FIGURE_ID
            + ":"
            + leaked_term
        )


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


def _sha256_payload(payload: Any) -> str:
    try:
        return hashlib.sha256(
            json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()
    except Exception:
        return ""


def _cleanup_output(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        return
    except OSError:
        return


def _compile_auxiliary_paths(paths: dict[str, Path]) -> list[Path]:
    project_dir = Path(paths["project_dir"])
    return [
        project_dir / "paper.aux",
        project_dir / "paper.bbl",
        project_dir / "paper.blg",
        project_dir / "paper.log",
        project_dir / "paper.out",
        project_dir / "paper.toc",
        project_dir / "references.bib",
        project_dir / "acl.sty",
        project_dir / "acl_natbib.bst",
        project_dir / "aaai2027.sty",
        project_dir / "aaai2027.bst",
    ]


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
        raise RuntimeError(f"compile_missing_or_invalid_input:{label}")
    if _as_text(payload.get("schema_version", "")) != expected_schema_version:
        raise RuntimeError(
            "compile_schema_mismatch:"
            + f"{label}:{_as_text(payload.get('schema_version', '')) or 'missing'}"
        )
    return payload


def _promote_lineage_fields(promote_record: dict[str, Any]) -> dict[str, str]:
    return {
        "source_draft_sha256": _required_text(
            promote_record.get("source_draft_sha256", ""),
            error_code="compile_promote_record_source_draft_sha_missing",
        ),
        "source_grounding_sha256": _required_text(
            promote_record.get("source_grounding_sha256", ""),
            error_code="compile_promote_record_source_grounding_sha_missing",
        ),
        "source_normalization_record_path": _required_text(
            promote_record.get("source_normalization_record_path", ""),
            error_code="compile_promote_record_source_normalization_record_path_missing",
        ),
        "source_normalization_record_payload_sha256": _required_text(
            promote_record.get("source_normalization_record_payload_sha256", ""),
            error_code="compile_promote_record_source_normalization_record_payload_sha_missing",
        ),
    }


def _ordered_unique_text(values: Any) -> list[str]:
    ordered: list[str] = []
    for value in _as_list(values):
        text = _as_text(value)
        if text and text not in ordered:
            ordered.append(text)
    return ordered


def _normalized_bibtex_authors(values: Any) -> list[str]:
    normalized: list[str] = []
    for raw_author in _ordered_unique_text(values):
        if " and " in raw_author:
            author_parts = [
                _as_text(part)
                for part in re.split(r"\s+and\s+", raw_author)
                if _as_text(part)
            ]
            for author in author_parts:
                if author and author not in normalized:
                    normalized.append(author)
            continue
        comma_count = raw_author.count(",")
        if comma_count >= 2 and " and " not in raw_author:
            author_parts = [
                _as_text(part).rstrip(".")
                for part in raw_author.split(",")
                if _as_text(part)
            ]
            for author in author_parts:
                if author and author not in normalized:
                    normalized.append(author)
            continue
        if raw_author not in normalized:
            normalized.append(raw_author.rstrip("."))
    return normalized


def _extract_citation_marker_ids(text: str) -> list[str]:
    ordered: list[str] = []
    for match in _CITATION_MARKER_PATTERN.finditer(str(text or "")):
        citation_id = _as_text(match.group(1))
        if citation_id and citation_id not in ordered:
            ordered.append(citation_id)
    return ordered


def _controlled_latex_input_sources(
    tex_source: str,
    *,
    project_dir: Path | None,
) -> list[str]:
    sources = [str(tex_source or "")]
    if project_dir is None:
        return sources
    root = Path(project_dir).resolve()
    pending = [str(tex_source or "")]
    visited: set[Path] = set()
    while pending:
        source = pending.pop()
        for match in _LATEX_INPUT_PATTERN.finditer(source):
            relative_path = _as_text(
                match.group("detokenized") or match.group("plain")
            )
            if not relative_path:
                continue
            candidate = (root / relative_path).resolve()
            try:
                candidate.relative_to(root)
            except ValueError:
                continue
            if candidate.suffix == "":
                candidate = candidate.with_suffix(".tex")
            if candidate in visited or not candidate.is_file():
                continue
            visited.add(candidate)
            try:
                nested_source = candidate.read_text(encoding="utf-8")
            except OSError:
                continue
            sources.append(nested_source)
            pending.append(nested_source)
    return sources


def _validate_latex_references_defined(
    tex_source: str,
    *,
    project_dir: Path | None = None,
) -> None:
    sources = _controlled_latex_input_sources(tex_source, project_dir=project_dir)
    labels = {
        label
        for source in sources
        for label in _LATEX_LABEL_PATTERN.findall(source)
    }
    references = set(_LATEX_REF_PATTERN.findall(str(tex_source or "")))
    unresolved = sorted(reference for reference in references if reference not in labels)
    if unresolved:
        raise RuntimeError("compile_undefined_latex_references:" + ",".join(unresolved))


def _canonicalize_latex_reference_aliases(tex_source: str) -> str:
    text = str(tex_source or "")
    labels = set(_LATEX_LABEL_PATTERN.findall(text))
    for alias, canonical in _LATEX_REFERENCE_ALIASES.items():
        if alias in labels or canonical not in labels:
            continue
        for command in ("ref", "autoref", "pageref"):
            text = re.sub(
                rf"\\{command}\s*\{{\s*{re.escape(alias)}\s*\}}",
                rf"\\{command}{{{canonical}}}",
                text,
            )
    return text


def _latex_unresolved_reference_ids(log_text: str) -> list[str]:
    unresolved: list[str] = []
    for match in _LATEX_UNRESOLVED_REFERENCE_PATTERN.finditer(str(log_text or "")):
        reference_id = _as_text(match.group(1))
        if reference_id and reference_id not in unresolved:
            unresolved.append(reference_id)
    if _LATEX_UNRESOLVED_REFERENCE_SUMMARY_PATTERN.search(str(log_text or "")):
        if "<summary>" not in unresolved:
            unresolved.append("<summary>")
    return unresolved


def _validate_no_raw_tex_input_directives_in_markdown(paper_markdown: str) -> None:
    text = str(paper_markdown or "")
    match = _RAW_TEX_INPUT_DIRECTIVE_PATTERN.search(text)
    if not match:
        return
    directive = _as_text(match.group("directive"), default="directive")
    line_number = text.count("\n", 0, match.start()) + 1
    raise RuntimeError(
        f"compile_raw_tex_input_directive_in_markdown:{directive}:line_{line_number}"
    )


def _section_citation_map(markdown_text: str) -> dict[str, list[str]]:
    normalized = normalize_markdown_to_six_sections(markdown_text)
    sections = _as_dict(normalized.get("sections", {}))
    merged_sources = _as_dict(normalized.get("merged_sources", {}))
    result = {
        section_id: _extract_citation_marker_ids(_as_text(sections.get(section_id, "")))
        for section_id in COMPILE_MAIN_SECTION_IDS
    }
    result["limitations"] = _extract_citation_marker_ids(
        _as_text(merged_sources.get("limitations", ""))
    )
    return result


def _flatten_section_citations(section_citations: dict[str, Any]) -> list[str]:
    ordered: list[str] = []
    for section_id in (*COMPILE_MAIN_SECTION_IDS, "limitations"):
        for citation_id in _ordered_unique_text(
            _as_dict(section_citations).get(section_id, [])
        ):
            if citation_id not in ordered:
                ordered.append(citation_id)
    return ordered


def _candidate_lookup(citation_candidate_set: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        _as_text(row.get("candidate_id", "")): row
        for row in _as_list(citation_candidate_set.get("citation_candidates", []))
        if isinstance(row, dict) and _as_text(row.get("candidate_id", ""))
    }


def _validate_citation_verdict_inputs(
    *,
    citation_verification_verdict: dict[str, Any],
    citation_candidate_set: dict[str, Any],
    citation_candidate_set_path: Path,
    paper_markdown: str,
    error_prefix: str,
) -> dict[str, Any]:
    review_verdict = _as_text(citation_verification_verdict.get("review_verdict", ""))
    if review_verdict != "pass":
        raise RuntimeError(f"{error_prefix}_citation_verification_not_passed:{review_verdict or 'missing'}")
    verdict_candidate_path = Path(
        _as_text(citation_verification_verdict.get("citation_candidate_set_path", ""))
    )
    if _normalized_path(verdict_candidate_path) != _normalized_path(citation_candidate_set_path):
        raise RuntimeError(f"{error_prefix}_citation_candidate_set_path_mismatch")
    candidate_payload_sha = _sha256_payload(citation_candidate_set)
    if candidate_payload_sha != _as_text(
        citation_verification_verdict.get("citation_candidate_set_sha256", "")
    ):
        raise RuntimeError(f"{error_prefix}_citation_candidate_set_sha_mismatch")

    expected_section_citations = {
        section_id: _ordered_unique_text(
            _as_dict(citation_verification_verdict.get("section_citations", {})).get(
                section_id, []
            )
        )
        for section_id in (*COMPILE_MAIN_SECTION_IDS, "limitations")
    }
    observed_section_citations = _section_citation_map(paper_markdown)
    if observed_section_citations != expected_section_citations:
        raise RuntimeError(f"{error_prefix}_citation_markers_verdict_mismatch")

    verified_citation_ids = _flatten_section_citations(expected_section_citations)
    all_marker_ids = _extract_citation_marker_ids(paper_markdown)
    unexpected_marker_ids = [
        citation_id for citation_id in all_marker_ids if citation_id not in verified_citation_ids
    ]
    if unexpected_marker_ids:
        raise RuntimeError(
            f"{error_prefix}_unverified_citation_markers:"
            + ",".join(unexpected_marker_ids)
        )

    candidate_lookup = _candidate_lookup(citation_candidate_set)
    missing_candidate_ids = [
        citation_id for citation_id in verified_citation_ids if citation_id not in candidate_lookup
    ]
    if missing_candidate_ids:
        raise RuntimeError(
            f"{error_prefix}_citation_candidate_missing:"
            + ",".join(missing_candidate_ids)
        )
    incomplete_candidate_ids = [
        citation_id
        for citation_id in verified_citation_ids
        if not _bibtex_entry_required_fields_present(candidate_lookup[citation_id])
    ]
    if incomplete_candidate_ids:
        raise RuntimeError(
            f"{error_prefix}_citation_candidate_bibliography_metadata_missing:"
            + ",".join(incomplete_candidate_ids)
        )
    return {
        "expected_section_citations": expected_section_citations,
        "observed_section_citations": observed_section_citations,
        "verified_citation_ids": verified_citation_ids,
        "candidate_payload_sha256": candidate_payload_sha,
    }


def _write_binary_atomic(path: Path, payload: bytes) -> str:
    destination = Path(path).resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = destination.with_name(f"{destination.name}.{os.getpid()}.tmp")
    try:
        tmp_path.write_bytes(payload)
        os.replace(tmp_path, destination)
        return str(destination)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def cleanup_compile_outputs(*, paths: dict[str, Path]) -> None:
    for output_path in (
        Path(paths["pdf_path"]),
        Path(paths["paper_tex_path"]),
        Path(paths["compile_record_path"]),
        *_compile_auxiliary_paths(paths),
    ):
        _cleanup_output(output_path)
        if output_path.exists():
            raise RuntimeError(
                "compile_cleanup_failed_stale_output:" + output_path.name
            )
    crop_dir = Path(paths["project_dir"]) / "figures" / LATEX_GRAPHIC_CROP_DIR_NAME
    if crop_dir.exists():
        project_dir = Path(paths["project_dir"]).resolve()
        figures_dir = (project_dir / "figures").resolve()
        crop_dir_resolved = crop_dir.resolve()
        if (
            crop_dir_resolved.name != LATEX_GRAPHIC_CROP_DIR_NAME
            or crop_dir_resolved.parent != figures_dir
        ):
            raise RuntimeError("compile_crop_dir_cleanup_target_mismatch")
        shutil.rmtree(crop_dir_resolved)
        if crop_dir.exists():
            raise RuntimeError("compile_cleanup_failed_stale_output:" + crop_dir.name)


def _cleanup_compile_after_failure(*, paths: dict[str, Path]) -> str:
    try:
        cleanup_compile_outputs(paths=paths)
    except Exception as exc:
        return " | compile_terminal_artifact_cleanup_failed: " + str(exc).strip()
    return ""


def _read_latex_failure_excerpt(project_dir: Path, *, stem: str = "paper") -> str:
    log_path = Path(project_dir) / f"{stem}.log"
    try:
        lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    for index, line in enumerate(lines):
        stripped = line.lstrip()
        if (
            stripped.startswith("!")
            or "LaTeX Error:" in line
            or "Fatal error" in line
        ):
            context = lines[index : min(len(lines), index + 4)]
            excerpt = re.sub(r"\s+", " ", " ".join(context)).strip()
            return excerpt[:700]
    return ""


def _latex_failure_message(
    code: str,
    *,
    project_dir: Path,
    paper_tex_path: Path,
) -> str:
    excerpt = _read_latex_failure_excerpt(
        project_dir,
        stem=Path(paper_tex_path).stem,
    )
    if excerpt:
        return f"{code}: {excerpt}"
    return code


def _approved_figure_assets(
    *,
    project_dir: Path,
    figure_cards_manifest: dict[str, Any],
) -> list[dict[str, Any]]:
    _assert_main_method_figure_contract(figure_cards_manifest)
    figure_assets: list[dict[str, Any]] = []
    for row in _as_list(figure_cards_manifest.get("figure_cards", [])):
        if not isinstance(row, dict):
            continue
        review_status = _as_text(row.get("review_status", "")).lower()
        if not _review_status_is_approved(review_status):
            continue
        figure_path = _as_text(row.get("figure_path", ""))
        resolved_figure_path = ""
        if figure_path:
            candidate = Path(figure_path)
            resolved_figure_path = str(
                candidate.resolve()
                if candidate.is_absolute()
                else (project_dir / candidate).resolve()
            )
        asset_paths = {}
        for key, value in _as_dict(row.get("asset_paths", {})).items():
            text = _as_text(value)
            if not text:
                continue
            candidate = Path(text)
            asset_paths[str(key)] = str(
                candidate.resolve()
                if candidate.is_absolute()
                else (project_dir / candidate).resolve()
            )
        figure_assets.append(
            {
                "figure_id": _as_text(row.get("figure_id", "")),
                "figure_type": _as_text(row.get("figure_type", "")),
                "review_status": review_status,
                "figure_path": resolved_figure_path,
                "asset_paths": asset_paths,
                "allowed_locations": _normalize_string_list(
                    row.get("allowed_locations", [])
                ),
                "allowed_claim_ids": _normalize_string_list(
                    row.get("allowed_claim_ids", [])
                ),
                "data_source_ids": _normalize_string_list(
                    row.get("data_source_ids", [])
                ),
                "caption_intent": _artifact_caption_text(row),
                "artifact_kind": _as_text(
                    row.get("artifact_kind", "figure"),
                    default="figure",
                ),
            }
        )
    return figure_assets


def build_compile_bundle(*, paths: dict[str, Path]) -> dict[str, Any]:
    governance_inputs = load_and_validate_governance_inputs(
        path_refs=paths,
        error_prefix="compile",
    )
    required_inputs = [
        ("paper_markdown", Path(paths["paper_path"])),
        ("promote_record", Path(paths["promote_record_path"])),
        (
            "citation_verification_verdict",
            Path(paths["citation_verification_verdict_path"]),
        ),
        ("citation_candidate_set", Path(paths["citation_candidate_set_path"])),
        (
            "submission_readiness_contract",
            Path(paths["submission_readiness_contract_path"]),
        ),
        (
            "reference_exemplar_profile",
            Path(paths["reference_exemplar_profile_path"]),
        ),
        ("paper_stage_policy", Path(paths["paper_stage_policy_path"])),
        ("venue_profile", Path(paths["venue_profile_path"])),
        ("writeup_inputs_manifest", Path(paths["writeup_inputs_manifest_path"])),
        (
            "reference_layout_profile",
            Path(paths["writeup_inputs_reference_layout_profile_path"]),
        ),
        ("figure_cards_manifest", Path(paths["figure_cards_manifest_path"])),
    ]
    missing_inputs = [label for label, path in required_inputs if not path.exists()]
    if missing_inputs:
        raise RuntimeError("compile_missing_required_inputs:" + ",".join(missing_inputs))

    promote_record = _required_json(
        path=Path(paths["promote_record_path"]),
        label="promote_record",
        expected_schema_version=PAPER_STAGE_V2_PROMOTE_RECORD_SCHEMA_VERSION,
    )
    writeup_inputs_manifest = _required_json(
        path=Path(paths["writeup_inputs_manifest_path"]),
        label="writeup_inputs_manifest",
        expected_schema_version=PAPER_STAGE_V2_WRITEUP_INPUTS_MANIFEST_SCHEMA_VERSION,
    )
    reference_layout_profile = _required_json(
        path=Path(paths["writeup_inputs_reference_layout_profile_path"]),
        label="reference_layout_profile",
        expected_schema_version=PAPER_STAGE_V2_REFERENCE_LAYOUT_PROFILE_SCHEMA_VERSION,
    )
    citation_verification_verdict = _required_json(
        path=Path(paths["citation_verification_verdict_path"]),
        label="citation_verification_verdict",
        expected_schema_version=PAPER_STAGE_V2_CITATION_VERIFICATION_VERDICT_SCHEMA_VERSION,
    )
    citation_candidate_set = _required_json(
        path=Path(paths["citation_candidate_set_path"]),
        label="citation_candidate_set",
        expected_schema_version=PAPER_STAGE_V2_CITATION_CANDIDATE_SET_SCHEMA_VERSION,
    )
    figure_cards_manifest = _required_json(
        path=Path(paths["figure_cards_manifest_path"]),
        label="figure_cards_manifest",
        expected_schema_version=FIGURE_CARDS_MANIFEST_SCHEMA_VERSION,
    )

    project_dir = Path(paths["project_dir"]).resolve()
    paper_path = Path(paths["paper_path"]).resolve()
    promote_record_path = Path(paths["promote_record_path"]).resolve()
    citation_verification_verdict_path = Path(
        paths["citation_verification_verdict_path"]
    ).resolve()
    citation_candidate_set_path = Path(paths["citation_candidate_set_path"]).resolve()
    references_bib_output_path = project_dir / "references.bib"
    page_constraints = _as_dict(writeup_inputs_manifest.get("page_constraints", {}))
    compile_decisions = _compile_decisions_from_governance(governance_inputs)
    compile_backend = _as_text(compile_decisions.get("compile_backend", ""))
    paper_tex_required = bool(compile_decisions.get("paper_tex_required", False))
    compile_engine = _as_text(compile_decisions.get("compile_engine", ""))
    visible_output_paths = [
        str(Path(paths["pdf_path"]).resolve()),
        str(Path(paths["compile_record_path"]).resolve()),
    ]
    if paper_tex_required:
        visible_output_paths.append(str(Path(paths["paper_tex_path"]).resolve()))
    if compile_backend in LATEX_COMPILE_BACKENDS:
        visible_output_paths.append(str(references_bib_output_path.resolve()))
        visible_output_paths.append(
            str((project_dir / "figures" / LATEX_GRAPHIC_CROP_DIR_NAME).resolve())
        )
    current_paper_sha256 = _sha256_file(paper_path)
    if not current_paper_sha256:
        raise RuntimeError("compile_missing_or_invalid_input:paper_markdown")
    promote_record_target_path = Path(_as_text(promote_record.get("target_paper_path", "")))
    if _normalized_path(promote_record_target_path) != _normalized_path(paper_path):
        raise RuntimeError("compile_promote_record_target_path_mismatch")
    promoted_target_sha256 = _as_text(
        promote_record.get("post_promote_target_sha256", "")
    )
    if not promoted_target_sha256:
        raise RuntimeError("compile_promote_record_target_sha_missing")
    if current_paper_sha256 != promoted_target_sha256:
        raise RuntimeError("compile_promote_record_target_sha_mismatch")
    promote_lineage = _promote_lineage_fields(promote_record)
    assert_governance_input_paths_match(
        expected=governance_inputs["governance_input_paths"],
        actual=promote_record.get("governance_input_paths", {}),
        error_code="compile_governance_input_paths_mismatch",
    )
    assert_governance_summary_match(
        expected=governance_inputs["governance_summary"],
        actual=promote_record.get("governance_summary", {}),
        error_code="compile_governance_summary_mismatch",
    )
    paper_markdown = paper_path.read_text(encoding="utf-8")
    citation_render_context = _validate_citation_verdict_inputs(
        citation_verification_verdict=citation_verification_verdict,
        citation_candidate_set=citation_candidate_set,
        citation_candidate_set_path=citation_candidate_set_path,
        paper_markdown=paper_markdown,
        error_prefix="compile",
    )
    return {
        "schema_version": PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "subflow_id": "writeup_compile",
        "display_name": "writeup/compile",
        "bundle_path": str(Path(paths["compile_bundle_path"]).resolve()),
        "status_file": str(Path(paths["subflows_path"]).resolve()),
        "implemented": True,
        "input_dependencies": [
            "submission_readiness_contract.json",
            "reference_exemplar_profile.json",
            "paper_stage_policy.json",
            "venue_profile.json",
            "paper.md",
            "paper_stage_v2/promote_record.json",
            "paper_stage_v2/reviews/citation_verification_verdict.json",
            "paper_stage_v2/planner/citation_candidate_set.json",
            "writeup_inputs/manifest.json",
            "writeup_inputs/reference_layout_profile.json",
            "figure_cards/manifest.json",
        ],
        "expected_outputs": [
            "paper.pdf",
            "paper_stage_v2/compile_record.json",
        ],
        "conditional_expected_outputs": [
            "paper.tex",
            "references.bib",
            f"figures/{LATEX_GRAPHIC_CROP_DIR_NAME}/",
        ],
        "source_paper_path": str(paper_path),
        "source_paper_sha256": current_paper_sha256,
        "promote_record_path": str(promote_record_path),
        "promote_record_sha256": _sha256_file(promote_record_path),
        "citation_verification_verdict_path": str(citation_verification_verdict_path),
        "citation_verification_verdict_sha256": _sha256_file(
            citation_verification_verdict_path
        ),
        "citation_verification_verdict_payload_sha256": _sha256_payload(
            citation_verification_verdict
        ),
        "citation_candidate_set_path": str(citation_candidate_set_path),
        "citation_candidate_set_sha256": _sha256_file(citation_candidate_set_path),
        "citation_candidate_set_payload_sha256": citation_render_context[
            "candidate_payload_sha256"
        ],
        "verified_citation_ids": citation_render_context["verified_citation_ids"],
        "verified_citation_count": len(citation_render_context["verified_citation_ids"]),
        "references_bib_output_path": str(references_bib_output_path.resolve()),
        "promoted_target_sha256": promoted_target_sha256,
        "promoted_source_draft_sha256": promote_lineage["source_draft_sha256"],
        "promoted_source_grounding_sha256": promote_lineage[
            "source_grounding_sha256"
        ],
        "promoted_source_normalization_record_path": (
            promote_lineage["source_normalization_record_path"]
        ),
        "promoted_source_normalization_record_payload_sha256": (
            promote_lineage["source_normalization_record_payload_sha256"]
        ),
        "submission_readiness_contract_path": governance_inputs[
            "governance_input_paths"
        ]["submission_readiness_contract_path"],
        "reference_exemplar_profile_path": governance_inputs["governance_input_paths"][
            "reference_exemplar_profile_path"
        ],
        "paper_stage_policy_path": governance_inputs["governance_input_paths"][
            "paper_stage_policy_path"
        ],
        "venue_profile_path": governance_inputs["governance_input_paths"][
            "venue_profile_path"
        ],
        "governance_input_paths": governance_inputs["governance_input_paths"],
        "governance_summary": governance_inputs["governance_summary"],
        "page_constraints": page_constraints,
        "reference_layout_hints": {
            "reference_pdf_count": int(
                reference_layout_profile.get("reference_pdf_count", 0) or 0
            ),
            "format_observations": _normalize_string_list(
                reference_layout_profile.get("format_observations", [])
            ),
        },
        "figure_assets": _approved_figure_assets(
            project_dir=project_dir,
            figure_cards_manifest=figure_cards_manifest,
        ),
        "compile_backend": compile_backend,
        "compile_engine": compile_engine,
        "paper_tex_required": paper_tex_required,
        "template_name": _as_text(compile_decisions.get("template_name", "")),
        "template_source_dir": _as_text(
            compile_decisions.get("template_source_dir", "")
        ),
        "latex_engine": _as_text(compile_decisions.get("latex_engine", "")),
        "pdf_output_path": str(Path(paths["pdf_path"]).resolve()),
        "paper_tex_output_path": str(Path(paths["paper_tex_path"]).resolve()),
        "compile_record_output_path": str(
            Path(paths["compile_record_path"]).resolve()
        ),
        "visible_input_paths": [
            governance_inputs["governance_input_paths"][
                "submission_readiness_contract_path"
            ],
            governance_inputs["governance_input_paths"][
                "reference_exemplar_profile_path"
            ],
            governance_inputs["governance_input_paths"]["paper_stage_policy_path"],
            governance_inputs["governance_input_paths"]["venue_profile_path"],
            str(paper_path),
            str(promote_record_path),
            str(citation_verification_verdict_path),
            str(citation_candidate_set_path),
            str(Path(paths["writeup_inputs_manifest_path"]).resolve()),
            str(Path(paths["writeup_inputs_reference_layout_profile_path"]).resolve()),
            str(Path(paths["figure_cards_manifest_path"]).resolve()),
        ],
        "visible_output_paths": visible_output_paths,
        "notes": [
            "Compile runtime consumes canonical V2 paper.md, promote_record.json, frozen citation verification outputs, frozen governance inputs, and this frozen compile bundle.",
            "Layout/page validation remains downstream and is not part of compile completion.",
        ],
    }


def materialize_compile_bundle(*, paths: dict[str, Path]) -> dict[str, Any]:
    bundle_payload = build_compile_bundle(paths=paths)
    atomic_write_json(
        Path(paths["compile_bundle_path"]),
        bundle_payload,
        ensure_ascii=False,
        indent=2,
    )
    return bundle_payload


def _bundle_payload(path: Path) -> dict[str, Any]:
    payload = _read_json(path)
    if not payload:
        raise RuntimeError(f"compile_missing_or_invalid_bundle:{path.name}")
    if _as_text(payload.get("schema_version", "")) != PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION:
        raise RuntimeError(
            "compile_bundle_schema_mismatch:"
            + (_as_text(payload.get("schema_version", "")) or "missing")
        )
    return payload


def _load_inputs(
    bundle: dict[str, Any],
    *,
    paths: dict[str, Path],
) -> dict[str, Any]:
    governance_inputs = load_and_validate_governance_inputs(
        path_refs=bundle,
        error_prefix="compile",
    )
    assert_governance_input_paths_match(
        expected=governance_inputs["governance_input_paths"],
        actual=bundle.get("governance_input_paths", {}),
        error_code="compile_governance_input_paths_mismatch",
    )
    assert_governance_summary_match(
        expected=governance_inputs["governance_summary"],
        actual=bundle.get("governance_summary", {}),
        error_code="compile_governance_summary_mismatch",
    )
    source_paper_path = Path(_as_text(bundle.get("source_paper_path", "")))
    promote_record_path = Path(_as_text(bundle.get("promote_record_path", "")))
    citation_verification_verdict_path = Path(
        _as_text(bundle.get("citation_verification_verdict_path", ""))
    )
    citation_candidate_set_path = Path(
        _as_text(bundle.get("citation_candidate_set_path", ""))
    )
    references_bib_output_path = Path(
        _as_text(bundle.get("references_bib_output_path", ""))
    )
    pdf_output_path = Path(_as_text(bundle.get("pdf_output_path", "")))
    paper_tex_output_path = Path(_as_text(bundle.get("paper_tex_output_path", "")))
    compile_record_output_path = Path(
        _as_text(bundle.get("compile_record_output_path", ""))
    )
    bundle_path = Path(_as_text(bundle.get("bundle_path", "")))

    _require_canonical_path(
        actual_path=bundle_path,
        expected_path=Path(paths["compile_bundle_path"]),
        error_code="compile_bundle_path_mismatch",
    )
    _require_canonical_path(
        actual_path=source_paper_path,
        expected_path=Path(paths["paper_path"]),
        error_code="compile_bundle_source_paper_path_mismatch",
    )
    _require_canonical_path(
        actual_path=promote_record_path,
        expected_path=Path(paths["promote_record_path"]),
        error_code="compile_bundle_promote_record_path_mismatch",
    )
    _require_canonical_path(
        actual_path=citation_verification_verdict_path,
        expected_path=Path(paths["citation_verification_verdict_path"]),
        error_code="compile_bundle_citation_verification_verdict_path_mismatch",
    )
    _require_canonical_path(
        actual_path=citation_candidate_set_path,
        expected_path=Path(paths["citation_candidate_set_path"]),
        error_code="compile_bundle_citation_candidate_set_path_mismatch",
    )
    _require_canonical_path(
        actual_path=references_bib_output_path,
        expected_path=Path(paths["project_dir"]) / "references.bib",
        error_code="compile_bundle_references_bib_output_path_mismatch",
    )
    _require_canonical_path(
        actual_path=pdf_output_path,
        expected_path=Path(paths["pdf_path"]),
        error_code="compile_bundle_pdf_output_path_mismatch",
    )
    _require_canonical_path(
        actual_path=paper_tex_output_path,
        expected_path=Path(paths["paper_tex_path"]),
        error_code="compile_bundle_paper_tex_output_path_mismatch",
    )
    _require_canonical_path(
        actual_path=compile_record_output_path,
        expected_path=Path(paths["compile_record_path"]),
        error_code="compile_bundle_compile_record_output_path_mismatch",
    )

    current_paper_sha256 = _sha256_file(source_paper_path)
    if not current_paper_sha256:
        raise RuntimeError("compile_missing_or_invalid_input:paper_markdown")
    if current_paper_sha256 != _as_text(bundle.get("source_paper_sha256", "")):
        raise RuntimeError("compile_bundle_source_paper_sha_mismatch")

    current_promote_record_sha256 = _sha256_file(promote_record_path)
    if not current_promote_record_sha256:
        raise RuntimeError("compile_missing_or_invalid_input:promote_record")
    if current_promote_record_sha256 != _as_text(
        bundle.get("promote_record_sha256", "")
    ):
        raise RuntimeError("compile_bundle_promote_record_sha_mismatch")

    current_citation_verdict_sha256 = _sha256_file(citation_verification_verdict_path)
    if not current_citation_verdict_sha256:
        raise RuntimeError(
            "compile_missing_or_invalid_input:citation_verification_verdict"
        )
    if current_citation_verdict_sha256 != _as_text(
        bundle.get("citation_verification_verdict_sha256", "")
    ):
        raise RuntimeError("compile_bundle_citation_verification_verdict_sha_mismatch")

    citation_verification_verdict = _required_json(
        path=citation_verification_verdict_path,
        label="citation_verification_verdict",
        expected_schema_version=PAPER_STAGE_V2_CITATION_VERIFICATION_VERDICT_SCHEMA_VERSION,
    )
    current_citation_verdict_payload_sha256 = _sha256_payload(
        citation_verification_verdict
    )
    if current_citation_verdict_payload_sha256 != _as_text(
        bundle.get("citation_verification_verdict_payload_sha256", "")
    ):
        raise RuntimeError(
            "compile_bundle_citation_verification_verdict_payload_sha_mismatch"
        )

    current_citation_candidate_set_sha256 = _sha256_file(citation_candidate_set_path)
    if not current_citation_candidate_set_sha256:
        raise RuntimeError("compile_missing_or_invalid_input:citation_candidate_set")
    if current_citation_candidate_set_sha256 != _as_text(
        bundle.get("citation_candidate_set_sha256", "")
    ):
        raise RuntimeError("compile_bundle_citation_candidate_set_sha_mismatch")

    citation_candidate_set = _required_json(
        path=citation_candidate_set_path,
        label="citation_candidate_set",
        expected_schema_version=PAPER_STAGE_V2_CITATION_CANDIDATE_SET_SCHEMA_VERSION,
    )
    current_citation_candidate_set_payload_sha256 = _sha256_payload(
        citation_candidate_set
    )
    if current_citation_candidate_set_payload_sha256 != _as_text(
        bundle.get("citation_candidate_set_payload_sha256", "")
    ):
        raise RuntimeError("compile_bundle_citation_candidate_set_payload_sha_mismatch")

    promote_record = _required_json(
        path=promote_record_path,
        label="promote_record",
        expected_schema_version=PAPER_STAGE_V2_PROMOTE_RECORD_SCHEMA_VERSION,
    )
    promote_record_target_path = Path(
        _as_text(promote_record.get("target_paper_path", ""))
    )
    if _normalized_path(promote_record_target_path) != _normalized_path(source_paper_path):
        raise RuntimeError("compile_promote_record_target_path_mismatch")

    promote_record_target_sha256 = _as_text(
        promote_record.get("post_promote_target_sha256", "")
    )
    if not promote_record_target_sha256:
        raise RuntimeError("compile_promote_record_target_sha_missing")
    if current_paper_sha256 != promote_record_target_sha256:
        raise RuntimeError("compile_promote_record_target_sha_mismatch")
    if promote_record_target_sha256 != _as_text(
        bundle.get("promoted_target_sha256", "")
    ):
        raise RuntimeError("compile_bundle_promoted_target_sha_mismatch")
    promote_lineage = _promote_lineage_fields(promote_record)
    if _as_text(bundle.get("promoted_source_draft_sha256", "")) != promote_lineage[
        "source_draft_sha256"
    ]:
        raise RuntimeError("compile_bundle_promoted_source_draft_sha_mismatch")
    if _as_text(bundle.get("promoted_source_grounding_sha256", "")) != promote_lineage[
        "source_grounding_sha256"
    ]:
        raise RuntimeError("compile_bundle_promoted_source_grounding_sha_mismatch")
    bundle_source_normalization_record_path = _as_text(
        bundle.get("promoted_source_normalization_record_path", "")
    )
    promote_source_normalization_record_path = promote_lineage[
        "source_normalization_record_path"
    ]
    if (
        (
            not bundle_source_normalization_record_path
            and promote_source_normalization_record_path
        )
        or (
            bundle_source_normalization_record_path
            and not promote_source_normalization_record_path
        )
        or (
            bundle_source_normalization_record_path
            and promote_source_normalization_record_path
            and _normalized_path(Path(bundle_source_normalization_record_path))
            != _normalized_path(Path(promote_source_normalization_record_path))
        )
    ):
        raise RuntimeError(
            "compile_bundle_promoted_source_normalization_record_path_mismatch"
        )
    if _as_text(
        bundle.get("promoted_source_normalization_record_payload_sha256", "")
    ) != promote_lineage["source_normalization_record_payload_sha256"]:
        raise RuntimeError(
            "compile_bundle_promoted_source_normalization_record_payload_sha_mismatch"
        )
    assert_governance_input_paths_match(
        expected=governance_inputs["governance_input_paths"],
        actual=promote_record.get("governance_input_paths", {}),
        error_code="compile_governance_input_paths_mismatch",
    )
    assert_governance_summary_match(
        expected=governance_inputs["governance_summary"],
        actual=promote_record.get("governance_summary", {}),
        error_code="compile_governance_summary_mismatch",
    )
    compile_decisions = _compile_decisions_from_governance(governance_inputs)

    paper_markdown = source_paper_path.read_text(encoding="utf-8")
    citation_render_context = _validate_citation_verdict_inputs(
        citation_verification_verdict=citation_verification_verdict,
        citation_candidate_set=citation_candidate_set,
        citation_candidate_set_path=citation_candidate_set_path,
        paper_markdown=paper_markdown,
        error_prefix="compile_bundle",
    )
    bundle_verified_citation_ids = _ordered_unique_text(
        bundle.get("verified_citation_ids", [])
    )
    if bundle_verified_citation_ids != citation_render_context["verified_citation_ids"]:
        raise RuntimeError("compile_bundle_verified_citation_ids_mismatch")
    if int(bundle.get("verified_citation_count", -1) or -1) != len(
        citation_render_context["verified_citation_ids"]
    ):
        raise RuntimeError("compile_bundle_verified_citation_count_mismatch")

    compile_backend = _as_text(bundle.get("compile_backend", ""))
    if compile_backend != _as_text(compile_decisions.get("compile_backend", "")):
        raise RuntimeError("compile_bundle_governance_decision_mismatch:compile_backend")
    if _as_text(bundle.get("compile_engine", "")) != _as_text(
        compile_decisions.get("compile_engine", "")
    ):
        raise RuntimeError("compile_bundle_governance_decision_mismatch:compile_engine")
    if bool(bundle.get("paper_tex_required", False)) != bool(
        compile_decisions.get("paper_tex_required", False)
    ):
        raise RuntimeError(
            "compile_bundle_governance_decision_mismatch:paper_tex_required"
        )
    if _as_text(bundle.get("template_name", "")) != _as_text(
        compile_decisions.get("template_name", "")
    ):
        raise RuntimeError("compile_bundle_governance_decision_mismatch:template_name")
    bundle_template_source_dir = _as_text(bundle.get("template_source_dir", ""))
    expected_template_source_dir = _as_text(
        compile_decisions.get("template_source_dir", "")
    )
    if (
        (not bundle_template_source_dir and expected_template_source_dir)
        or (bundle_template_source_dir and not expected_template_source_dir)
        or (
            bundle_template_source_dir
            and expected_template_source_dir
            and _normalized_path(Path(bundle_template_source_dir))
            != _normalized_path(Path(expected_template_source_dir))
        )
    ):
        raise RuntimeError(
            "compile_bundle_governance_decision_mismatch:template_source_dir"
        )
    if _as_text(bundle.get("latex_engine", "")) != _as_text(
        compile_decisions.get("latex_engine", "")
    ):
        raise RuntimeError("compile_bundle_governance_decision_mismatch:latex_engine")

    return {
        "paper_markdown": paper_markdown,
        "source_paper_path": source_paper_path,
        "source_paper_sha256": current_paper_sha256,
        "promote_record_path": promote_record_path,
        "promote_record_sha256": current_promote_record_sha256,
        "promote_record": promote_record,
        "citation_verification_verdict_path": citation_verification_verdict_path,
        "citation_verification_verdict_sha256": current_citation_verdict_sha256,
        "citation_verification_verdict_payload_sha256": current_citation_verdict_payload_sha256,
        "citation_verification_verdict": citation_verification_verdict,
        "citation_candidate_set_path": citation_candidate_set_path,
        "citation_candidate_set_sha256": current_citation_candidate_set_sha256,
        "citation_candidate_set_payload_sha256": current_citation_candidate_set_payload_sha256,
        "citation_candidate_set": citation_candidate_set,
        "verified_citation_ids": citation_render_context["verified_citation_ids"],
        "references_bib_output_path": references_bib_output_path,
        "promoted_source_draft_sha256": _as_text(
            bundle.get("promoted_source_draft_sha256", "")
        ),
        "promoted_source_grounding_sha256": _as_text(
            bundle.get("promoted_source_grounding_sha256", "")
        ),
        "promoted_source_normalization_record_path": (
            bundle_source_normalization_record_path
        ),
        "promoted_source_normalization_record_payload_sha256": _as_text(
            bundle.get("promoted_source_normalization_record_payload_sha256", "")
        ),
        "pdf_output_path": pdf_output_path,
        "paper_tex_output_path": paper_tex_output_path,
        "compile_record_output_path": compile_record_output_path,
        "page_constraints": _as_dict(bundle.get("page_constraints", {})),
        "reference_layout_hints": _as_dict(bundle.get("reference_layout_hints", {})),
        "figure_assets": [
            row for row in _as_list(bundle.get("figure_assets", [])) if isinstance(row, dict)
        ],
        "compile_backend": _as_text(compile_decisions.get("compile_backend", "")),
        "compile_engine": _as_text(compile_decisions.get("compile_engine", "")),
        "paper_tex_required": bool(compile_decisions.get("paper_tex_required", False)),
        "template_name": _as_text(compile_decisions.get("template_name", "")),
        "template_source_dir": _as_text(
            compile_decisions.get("template_source_dir", "")
        ),
        "latex_engine": _as_text(compile_decisions.get("latex_engine", "")),
        "bundle_path": bundle_path,
        "governance_input_paths": governance_inputs["governance_input_paths"],
        "governance_summary": governance_inputs["governance_summary"],
    }


_LATEX_TEXT_REPLACEMENTS = {
    "\u00a0": " ",
    "\u00b1": r"\ensuremath{\pm}",
    "\u00d7": r"\ensuremath{\times}",
    "\u03b1": r"\ensuremath{\alpha}",
    "\u03b2": r"\ensuremath{\beta}",
    "\u03b3": r"\ensuremath{\gamma}",
    "\u03b4": r"\ensuremath{\delta}",
    "\u03bb": r"\ensuremath{\lambda}",
    "\u03c4": r"\ensuremath{\tau}",
    "\u0394": r"\ensuremath{\Delta}",
    "\u03b5": r"\ensuremath{\epsilon}",
    "\u03bc": r"\ensuremath{\mu}",
    "\u03c3": r"\ensuremath{\sigma}",
    "\u03c0": r"\ensuremath{\pi}",
    "\u2264": r"\ensuremath{\leq}",
    "\u2265": r"\ensuremath{\geq}",
    "\u2260": r"\ensuremath{\neq}",
    "\u2212": "-",
    "\u2010": "-",
    "\u2011": "-",
    "\u2012": "-",
    "\u2013": "-",
    "\u2014": "-",
    "\u2018": "'",
    "\u2019": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u2026": "...",
    "\u3001": ", ",
    "\uff0c": ", ",
    "\uff1b": "; ",
    "\uff1a": ": ",
    "\u3002": ". ",
    "\uff08": "(",
    "\uff09": ")",
    "\uff1f": "?",
    "\uff01": "!",
}

_LATEX_MATH_TEXT_REPLACEMENTS = {
    key: value.replace(r"\ensuremath{", "").rstrip("}")
    if value.startswith(r"\ensuremath{")
    else value
    for key, value in _LATEX_TEXT_REPLACEMENTS.items()
}


def _latex_ascii_fallback(char: str) -> str:
    normalized = unicodedata.normalize("NFKD", char)
    ascii_text = "".join(
        candidate
        for candidate in normalized
        if 32 <= ord(candidate) <= 126
    )
    return ascii_text


def _escape_latex(text: str) -> str:
    replacements = {
        "\\": r"\textbackslash{}",
        "&": r"\&",
        "%": r"\%",
        "$": r"\$",
        "#": r"\#",
        "_": r"\_",
        "{": r"\{",
        "}": r"\}",
        "~": r"\textasciitilde{}",
        "^": r"\textasciicircum{}",
    }
    escaped = []
    for char in str(text or ""):
        if char in replacements:
            escaped.append(replacements[char])
            continue
        if char in _LATEX_TEXT_REPLACEMENTS:
            escaped.append(_LATEX_TEXT_REPLACEMENTS[char])
            continue
        codepoint = ord(char)
        if char in {"\n", "\t"} or 32 <= codepoint <= 126:
            escaped.append(char)
            continue
        ascii_text = _latex_ascii_fallback(char)
        if ascii_text:
            escaped.append(_escape_latex(ascii_text))
        else:
            escaped.append(" ")
    return "".join(escaped)


_MATH_SEGMENT_PATTERN = re.compile(
    r"(\\\[[\s\S]*?\\\]|\\\([\s\S]*?\\\)|\$\$[\s\S]*?\$\$|\$(?!\$)(?:\\.|[^$])+\$)",
    re.DOTALL,
)
_DISPLAY_MATH_SEGMENT_PATTERN = re.compile(
    r"(\\\[[\s\S]*?\\\]|\$\$[\s\S]*?\$\$)",
    re.DOTALL,
)
_UNSAFE_LATEX_MATH_COMMAND_PATTERN = re.compile(
    r"\\(?:input|include|write18|write|openout|openin|read|catcode|usepackage|"
    r"documentclass|newcommand|renewcommand|providecommand|def|edef|xdef|gdef|"
    r"csname|expandafter|directlua|special|verbatiminput)\b",
    re.IGNORECASE,
)
_DISPLAY_MATH_SINGLE_LINE_MAX_CHARS = 96
_DISPLAY_MATH_LONG_LHS_MAX_CHARS = 34
_DISPLAY_MATH_RHS_LINE_MAX_CHARS = 72
_DISPLAY_MATH_OPERATOR_CALL_RE = re.compile(
    r"^\\operatorname\{(?P<name>[A-Za-z0-9_]+)\}\((?P<args>.*)\)$",
    re.DOTALL,
)


def _split_display_rhs_at_top_level_ops(rhs: str) -> list[str]:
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


def _split_top_level_latex_commas(value: str) -> list[str]:
    text = _as_text(value)
    if not text:
        return []
    parts: list[str] = []
    cursor = 0
    brace_depth = 0
    paren_depth = 0
    for index, char in enumerate(text):
        if char == "{":
            brace_depth += 1
            continue
        if char == "}":
            brace_depth = max(0, brace_depth - 1)
            continue
        if char == "(":
            paren_depth += 1
            continue
        if char == ")":
            paren_depth = max(0, paren_depth - 1)
            continue
        if char == "," and brace_depth == 0 and paren_depth == 0:
            parts.append(text[cursor:index].strip())
            cursor = index + 1
    parts.append(text[cursor:].strip())
    return [part for part in parts if part]


def _display_operator_rhs_rows(value: str, *, depth: int = 0) -> list[str]:
    text = _as_text(value)
    if not text:
        return []
    if len(text) <= _DISPLAY_MATH_RHS_LINE_MAX_CHARS or depth > 4:
        return [text]
    match = _DISPLAY_MATH_OPERATOR_CALL_RE.match(text)
    if match is None:
        return [text]
    name = _as_text(match.group("name"))
    args = _split_top_level_latex_commas(match.group("args"))
    if not name or not args:
        return [text]
    indent = r"\quad " * depth
    child_indent = r"\quad " * (depth + 1)
    rows = [rf"\operatorname{{{name}}}("]
    for arg_index, arg in enumerate(args):
        child_rows = _display_operator_rhs_rows(arg, depth=depth + 1)
        for row_index, row in enumerate(child_rows):
            suffix = "," if row_index == len(child_rows) - 1 and arg_index < len(args) - 1 else ""
            rows.append(child_indent + row + suffix)
    rows.append(indent + ")")
    return rows


def _display_rhs_rows(rhs: str) -> list[str]:
    rows: list[str] = []
    for part in _split_display_rhs_at_top_level_ops(rhs):
        if not part:
            continue
        rows.extend(_display_operator_rhs_rows(part))
    return rows or [_as_text(rhs)]


def _split_display_equation_once(inner: str) -> tuple[str, str]:
    text = _as_text(inner)
    brace_depth = 0
    paren_depth = 0
    for index, char in enumerate(text):
        if char == "{":
            brace_depth += 1
            continue
        if char == "}":
            brace_depth = max(0, brace_depth - 1)
            continue
        if char == "(":
            paren_depth += 1
            continue
        if char == ")":
            paren_depth = max(0, paren_depth - 1)
            continue
        if char == "=" and brace_depth == 0 and paren_depth == 0:
            return text[:index].strip(), text[index + 1 :].strip()
    return "", ""


def _format_display_equation_inner(left: str, right: str) -> str:
    left = _as_text(left)
    right = _as_text(right)
    if not left or not right:
        return f"{left} = {right}".strip()
    rhs_parts = _display_rhs_rows(right)
    needs_multiline = (
        len(f"{left} = {right}") > _DISPLAY_MATH_SINGLE_LINE_MAX_CHARS
        or len(left) > _DISPLAY_MATH_LONG_LHS_MAX_CHARS
        or len(rhs_parts) > 1
    )
    if not needs_multiline:
        return f"{left} = {right}"
    rows: list[str] = []
    separate_lhs = len(left) > _DISPLAY_MATH_LONG_LHS_MAX_CHARS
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
    return "\\begin{aligned}\n" + "\n".join(rows) + "\n\\end{aligned}"


def _normalize_existing_aligned_display_math_inner(inner: str) -> str:
    text = _as_text(inner).strip()
    match = re.fullmatch(
        r"\\begin\{aligned\}\s*(?P<body>[\s\S]*?)\s*\\end\{aligned\}",
        text,
    )
    if match is None:
        return text
    rows = [
        re.sub(r"\s+", " ", row).strip()
        for row in re.split(r"\\\\", match.group("body"))
        if row.strip()
    ]
    if not rows:
        return text
    left = ""
    right_parts: list[str] = []
    first_row_match = re.match(r"^(?P<left>.*?)\s*&?=\s*(?P<right>.+)$", rows[0], re.DOTALL)
    if first_row_match is not None:
        left = first_row_match.group("left").strip().rstrip("&").strip()
        right_parts.append(first_row_match.group("right").strip())
        continuation_rows = rows[1:]
    elif len(rows) >= 2:
        second_row_match = re.match(r"^&?=\s*(?P<right>.+)$", rows[1], re.DOTALL)
        if second_row_match is None:
            return text
        left = rows[0].strip().rstrip("&").strip()
        right_parts.append(second_row_match.group("right").strip())
        continuation_rows = rows[2:]
    else:
        return text
    for row in continuation_rows:
        continuation = re.sub(r"^&\s*", "", row).strip()
        continuation = re.sub(r"^\\quad\s*", "", continuation).strip()
        if continuation:
            right_parts.append(continuation)
    right = " ".join(right_parts).strip()
    if not left or not right:
        return text
    return _format_display_equation_inner(left, right)


def _normalize_long_display_math_inner(inner: str) -> str:
    text = _as_text(inner)
    if not text:
        return text
    if r"\begin{" in text:
        return _normalize_existing_aligned_display_math_inner(text)
    left, right = _split_display_equation_once(text)
    if not left or not right:
        return text
    return _format_display_equation_inner(left, right)


def _normalize_latex_math_segment(segment: str) -> str:
    text = str(segment or "").strip()
    if text.startswith("$$") and text.endswith("$$"):
        inner = _normalize_long_display_math_inner(text[2:-2].strip())
        return "\\[\n" + inner + "\n\\]"
    if text.startswith(r"\[") and text.endswith(r"\]"):
        inner = _normalize_long_display_math_inner(text[2:-2].strip())
        if inner != text[2:-2].strip():
            return "\\[\n" + inner + "\n\\]"
    return text


def _validate_latex_math_segment(segment: str) -> str:
    normalized = _normalize_latex_math_segment(segment)
    if _UNSAFE_LATEX_MATH_COMMAND_PATTERN.search(normalized):
        raise RuntimeError("compile_unsafe_latex_math_segment_detected")
    sanitized: list[str] = []
    for char in normalized:
        if char in _LATEX_MATH_TEXT_REPLACEMENTS:
            sanitized.append(_LATEX_MATH_TEXT_REPLACEMENTS[char])
            continue
        codepoint = ord(char)
        if char in {"\n", "\t"} or 32 <= codepoint <= 126:
            sanitized.append(char)
            continue
        ascii_text = _latex_ascii_fallback(char)
        sanitized.append(ascii_text if ascii_text else " ")
    return "".join(sanitized)


def _latex_display_math_block(segment: str) -> str:
    normalized = _validate_latex_math_segment(segment).strip()
    if normalized.startswith(r"\[") and normalized.endswith(r"\]"):
        inner = normalized[2:-2].strip()
    elif normalized.startswith("$$") and normalized.endswith("$$"):
        inner = normalized[2:-2].strip()
    else:
        return normalized
    return "\\begin{equation}\n" + inner + "\n\\end{equation}"


def _escape_latex_preserving_math(text: str) -> str:
    source = str(text or "")
    if not source:
        return ""
    rendered: list[str] = []
    cursor = 0
    for match in _MATH_SEGMENT_PATTERN.finditer(source):
        start, end = match.span()
        if start > cursor:
            rendered.append(_escape_latex_text_preserving_citation_markers(source[cursor:start]))
        rendered.append(_validate_latex_math_segment(match.group(0)))
        cursor = end
    if cursor < len(source):
        rendered.append(_escape_latex_text_preserving_citation_markers(source[cursor:]))
    return "".join(rendered)


def _escape_latex_text_preserving_citation_markers(text: str) -> str:
    source = str(text or "")
    rendered: list[str] = []
    cursor = 0
    for match in _LATEX_TEXT_MARKER_PATTERN.finditer(source):
        start, end = match.span()
        if start > cursor:
            rendered.append(_escape_latex(source[cursor:start]))
        citation_id = _as_text(match.group("citation"))
        if citation_id:
            rendered.append(r"\citep{" + citation_id + "}")
        else:
            rendered.append(_as_text(match.group("reference")))
        cursor = end
    if cursor < len(source):
        rendered.append(_escape_latex(source[cursor:]))
    return "".join(rendered)


def _bibtex_escape(value: Any) -> str:
    text = _as_text(value)
    replacements = {
        "\\": r"\textbackslash{}",
        "{": r"\{",
        "}": r"\}",
        "&": r"\&",
        "%": r"\%",
        "$": r"\$",
        "#": r"\#",
        "_": r"\_",
    }
    escaped: list[str] = []
    for char in text:
        if char in replacements:
            escaped.append(replacements[char])
            continue
        if char in _LATEX_TEXT_REPLACEMENTS:
            escaped.append(_LATEX_TEXT_REPLACEMENTS[char])
            continue
        if char in {"\n", "\t"} or 32 <= ord(char) <= 126:
            escaped.append(char)
            continue
        ascii_text = _latex_ascii_fallback(char)
        escaped.append(_escape_latex(ascii_text) if ascii_text else " ")
    return "".join(escaped).replace("\n", " ")


def _bibtex_entry_required_fields_present(candidate: dict[str, Any]) -> bool:
    return bool(
        _as_text(candidate.get("title", ""))
        and _normalized_bibtex_authors(candidate.get("authors", []))
        and _as_text(candidate.get("year", ""))
        and _as_text(candidate.get("venue", ""))
    )


def _bibtex_entry(*, citation_id: str, candidate: dict[str, Any]) -> str:
    title = _bibtex_escape(candidate.get("title", ""))
    authors = " and ".join(
        _bibtex_escape(author)
        for author in _normalized_bibtex_authors(candidate.get("authors", []))
    )
    venue = _bibtex_escape(candidate.get("venue", ""))
    year = _bibtex_escape(candidate.get("year", ""))
    fields = [
        ("title", title),
        ("author", authors),
        ("journal", venue),
        ("year", year),
    ]
    for source_field, bibtex_field in (
        ("doi", "doi"),
        ("url", "url"),
        ("arxiv_id", "eprint"),
        ("pmid", "pmid"),
    ):
        value = _bibtex_escape(candidate.get(source_field, ""))
        if value:
            fields.append((bibtex_field, value))
    rendered_fields = [f"  {field_name} = {{{value}}}" for field_name, value in fields]
    return "@article{" + citation_id + ",\n" + ",\n".join(rendered_fields) + "\n}"


def _references_bib_source(
    *,
    citation_ids: list[str],
    candidate_lookup: dict[str, dict[str, Any]],
) -> str:
    if not citation_ids:
        return "% No verified body citations were required for this compile pass.\n"
    entries = [
        _bibtex_entry(citation_id=citation_id, candidate=candidate_lookup[citation_id])
        for citation_id in citation_ids
    ]
    return "\n\n".join(entries).rstrip() + "\n"


def _is_display_math_block(text: str) -> bool:
    stripped = str(text or "").strip()
    return (
        (stripped.startswith(r"\[") and stripped.endswith(r"\]"))
        or (stripped.startswith("$$") and stripped.endswith("$$"))
    )


def _paragraph_text_to_latex_blocks(block_text: str) -> str:
    source = str(block_text or "").strip()
    if not source:
        return ""
    rendered: list[str] = []
    cursor = 0
    for match in _DISPLAY_MATH_SEGMENT_PATTERN.finditer(source):
        prefix = source[cursor : match.start()].strip()
        if prefix:
            rendered.append(_escape_latex_preserving_math(re.sub(r"\s+", " ", prefix)))
        rendered.append(_latex_display_math_block(match.group(0)))
        cursor = match.end()
    suffix = source[cursor:].strip()
    if suffix:
        rendered.append(_escape_latex_preserving_math(re.sub(r"\s+", " ", suffix)))
    return "\n\n".join(part for part in rendered if part.strip())


def _paragraph_lines_to_latex(lines: list[str]) -> str:
    block_text = "\n".join(line.rstrip() for line in lines if str(line).strip()).strip()
    if not block_text:
        return ""
    if _is_display_math_block(block_text):
        return _latex_display_math_block(block_text)
    return _paragraph_text_to_latex_blocks(
        " ".join(line.strip() for line in lines if line.strip())
    )


def _split_inline_subsection_heading(line: str) -> tuple[str, str]:
    text = str(line or "").strip()
    if not text:
        return "", ""
    body_cues_present = (
        len(text) > 120
        or _CITATION_MARKER_PATTERN.search(text) is not None
        or len(re.findall(r"[.!?]\s+", text)) >= 2
    )
    if not body_cues_present:
        return text, ""

    colon_match = re.search(r"^(.{3,80}?):\s+(.+)$", text)
    if colon_match:
        return colon_match.group(1).strip(), colon_match.group(2).strip()

    small_heading_words = {
        "a",
        "an",
        "and",
        "as",
        "at",
        "by",
        "for",
        "from",
        "in",
        "into",
        "of",
        "on",
        "or",
        "the",
        "through",
        "to",
        "under",
        "via",
        "with",
        "without",
    }
    sentence_starter_words = {
        "a",
        "an",
        "as",
        "because",
        "in",
        "it",
        "its",
        "overall",
        "our",
        "the",
        "these",
        "this",
        "those",
        "we",
    }

    token_matches = list(re.finditer(r"\S+", text))
    if len(token_matches) < 4:
        return text, ""

    def _word_token(match: re.Match[str]) -> str:
        return match.group(0).strip("`*_()[]{}.,;:")

    def _starts_upper(match: re.Match[str]) -> bool:
        token = _word_token(match)
        return bool(token) and token[0].isupper()

    def _starts_lower(match: re.Match[str]) -> bool:
        token = _word_token(match)
        return bool(token) and token[0].islower()

    for index in range(1, len(token_matches) - 1):
        current = token_matches[index]
        following = token_matches[index + 1]
        previous_tokens = [_word_token(match) for match in token_matches[:index]]
        heading_token_count = sum(1 for token in previous_tokens if token)
        if heading_token_count < 1:
            continue
        current_word = _word_token(current)
        if not current_word:
            continue
        previous_text = text[: current.start()].strip()
        if not previous_text:
            continue
        previous_words = [_word_token(match).lower() for match in token_matches[:index]]
        previous_has_content_word = any(
            word and word not in small_heading_words for word in previous_words
        )
        if not previous_has_content_word:
            continue
        if heading_token_count == 1:
            heading_word = _word_token(token_matches[0])
            if not heading_word or not heading_word[0].isupper():
                continue
            current_word_lower = current_word.lower()
            if current_word_lower in sentence_starter_words and (
                _starts_upper(current) or _starts_lower(current)
            ):
                return previous_text, text[current.start() :].strip()
            continue
        if _starts_upper(current) and _starts_lower(following):
            return previous_text, text[current.start() :].strip()
    return text, ""


def _subsection_heading_to_latex(heading_text: str) -> str:
    return (
        r"\subsection{"
        + _escape_latex(clean_markdown_heading(heading_text))
        + "}"
    )


def _section_to_latex(content: str) -> str:
    paragraphs = [part.strip() for part in str(content or "").split("\n\n")]
    rendered: list[str] = []
    for paragraph in paragraphs:
        if not paragraph:
            continue
        lines = [line.strip() for line in paragraph.splitlines() if line.strip()]
        rendered.append(_paragraph_lines_to_latex(lines))
    return "\n\n".join(rendered)


def _markdown_body_to_latex(content: str) -> str:
    paragraphs = [part.strip() for part in str(content or "").split("\n\n")]
    rendered: list[str] = []
    for paragraph in paragraphs:
        if not paragraph:
            continue
        lines = [line.rstrip() for line in paragraph.splitlines() if line.strip()]
        if len(lines) == 1 and lines[0].lstrip().startswith("### "):
            heading_text, inline_body = _split_inline_subsection_heading(
                lines[0].lstrip()[4:].strip()
            )
            rendered.append(_subsection_heading_to_latex(heading_text))
            if inline_body:
                rendered.append(_paragraph_lines_to_latex([inline_body]))
            continue
        if lines and all(re.match(r"^\s*[-*]\s+", line) for line in lines):
            items = [
                r"\item "
                + _escape_latex_preserving_math(
                    re.sub(r"^\s*[-*]\s+", "", line).strip()
                )
                for line in lines
            ]
            rendered.append("\\begin{itemize}\n" + "\n".join(items) + "\n\\end{itemize}")
            continue
        paragraph_lines: list[str] = []
        for line in lines:
            stripped = line.strip()
            if stripped.startswith("### "):
                if paragraph_lines:
                    rendered.append(_paragraph_lines_to_latex(paragraph_lines))
                    paragraph_lines = []
                heading_text, inline_body = _split_inline_subsection_heading(
                    stripped[4:].strip()
                )
                rendered.append(_subsection_heading_to_latex(heading_text))
                if inline_body:
                    paragraph_lines.append(inline_body)
            elif re.match(r"^\s*[-*]\s+", stripped):
                paragraph_lines.append(re.sub(r"^\s*[-*]\s+", "", stripped).strip())
            else:
                paragraph_lines.append(stripped)
        if paragraph_lines:
            rendered.append(_paragraph_lines_to_latex(paragraph_lines))
    return "\n\n".join(rendered)


def _latex_label_id(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9:.-]+", "-", str(value or "").strip()).strip("-") or "artifact"


def _is_latex_includeable_graphic(path: Path) -> bool:
    try:
        with Path(path).open("rb") as handle:
            header = handle.read(8)
    except OSError:
        return False
    suffix = Path(path).suffix.lower()
    if suffix == ".png":
        return header == b"\x89PNG\r\n\x1a\n"
    if suffix in {".jpg", ".jpeg"}:
        return header.startswith(b"\xff\xd8")
    if suffix == ".pdf":
        return header.startswith(b"%PDF")
    return False


def _project_relative_asset_path(path_text: str, *, anchor: str) -> str:
    relative_path = Path(path_text).as_posix()
    normalized_anchor = "/" + anchor.strip("/") + "/"
    if normalized_anchor in relative_path:
        return anchor.strip("/") + "/" + relative_path.rsplit(normalized_anchor, 1)[1]
    return relative_path


def _near_white_content_bbox(path: Path) -> tuple[int, int, int, int] | None:
    if not _HAS_PIL or Image is None:
        return None
    try:
        with Image.open(path) as image:
            rgb_image = image.convert("RGB")
            width, height = rgb_image.size
            if width <= 0 or height <= 0:
                return None
            pixels = rgb_image.load()
            left = width
            top = height
            right = 0
            bottom = 0
            for y in range(height):
                for x in range(width):
                    red, green, blue = pixels[x, y]
                    if (
                        red < LATEX_GRAPHIC_TRIM_WHITE_THRESHOLD
                        or green < LATEX_GRAPHIC_TRIM_WHITE_THRESHOLD
                        or blue < LATEX_GRAPHIC_TRIM_WHITE_THRESHOLD
                    ):
                        left = min(left, x)
                        top = min(top, y)
                        right = max(right, x + 1)
                        bottom = max(bottom, y + 1)
    except Exception:
        return None
    if left >= right or top >= bottom:
        return None
    return left, top, right, bottom


def _latex_graphic_trim_options(path: Path) -> str:
    bbox = _near_white_content_bbox(path)
    if bbox is None:
        return ""
    try:
        with Image.open(path) as image:
            width, height = image.size
    except Exception:
        return ""
    if width <= 0 or height <= 0:
        return ""

    left, top, right, bottom = bbox
    margins = {
        "left": max(0, left),
        "top": max(0, top),
        "right": max(0, width - right),
        "bottom": max(0, height - bottom),
    }
    margin_fractions = {
        "left": margins["left"] / max(1, width),
        "right": margins["right"] / max(1, width),
        "top": margins["top"] / max(1, height),
        "bottom": margins["bottom"] / max(1, height),
    }
    retained_width_fraction = max(0, right - left) / max(1, width)
    retained_height_fraction = max(0, bottom - top) / max(1, height)
    if max(margin_fractions.values()) < LATEX_GRAPHIC_TRIM_MIN_MARGIN_FRACTION:
        return ""
    if max(margin_fractions.values()) > LATEX_GRAPHIC_TRIM_MAX_EDGE_FRACTION and (
        retained_width_fraction < LATEX_GRAPHIC_TRIM_MIN_RETAINED_WIDTH_FRACTION
        or retained_height_fraction < LATEX_GRAPHIC_TRIM_MIN_RETAINED_HEIGHT_FRACTION
    ):
        return ""

    x_padding = max(4, int(round(width * LATEX_GRAPHIC_TRIM_PADDING_FRACTION)))
    y_padding = max(4, int(round(height * LATEX_GRAPHIC_TRIM_PADDING_FRACTION)))
    left_trim = max(0, margins["left"] - x_padding)
    right_trim = max(0, margins["right"] - x_padding)
    top_trim = max(0, margins["top"] - y_padding)
    bottom_trim = max(0, margins["bottom"] - y_padding)
    if max(left_trim, right_trim, top_trim, bottom_trim) <= 0:
        return ""
    return (
        "trim={"
        f"{left_trim}bp {bottom_trim}bp {right_trim}bp {top_trim}bp"
        "},clip,"
    )


def _graphic_crop_box_with_padding(path: Path) -> tuple[int, int, int, int] | None:
    bbox = _near_white_content_bbox(path)
    if bbox is None:
        return None
    try:
        with Image.open(path) as image:
            width, height = image.size
    except Exception:
        return None
    if width <= 0 or height <= 0:
        return None

    left, top, right, bottom = bbox
    margins = {
        "left": max(0, left),
        "top": max(0, top),
        "right": max(0, width - right),
        "bottom": max(0, height - bottom),
    }
    margin_fractions = {
        "left": margins["left"] / max(1, width),
        "right": margins["right"] / max(1, width),
        "top": margins["top"] / max(1, height),
        "bottom": margins["bottom"] / max(1, height),
    }
    retained_width_fraction = max(0, right - left) / max(1, width)
    retained_height_fraction = max(0, bottom - top) / max(1, height)
    if max(margin_fractions.values()) < LATEX_GRAPHIC_TRIM_MIN_MARGIN_FRACTION:
        return None
    if max(margin_fractions.values()) > LATEX_GRAPHIC_TRIM_MAX_EDGE_FRACTION and (
        retained_width_fraction < LATEX_GRAPHIC_TRIM_MIN_RETAINED_WIDTH_FRACTION
        or retained_height_fraction < LATEX_GRAPHIC_TRIM_MIN_RETAINED_HEIGHT_FRACTION
    ):
        return None

    x_padding = max(4, int(round(width * LATEX_GRAPHIC_TRIM_PADDING_FRACTION)))
    y_padding = max(4, int(round(height * LATEX_GRAPHIC_TRIM_PADDING_FRACTION)))
    crop_left = max(0, left - x_padding)
    crop_top = max(0, top - y_padding)
    crop_right = min(width, right + x_padding)
    crop_bottom = min(height, bottom + y_padding)
    if crop_right <= crop_left or crop_bottom <= crop_top:
        return None
    if (
        crop_left == 0
        and crop_top == 0
        and crop_right == width
        and crop_bottom == height
    ):
        return None
    return crop_left, crop_top, crop_right, crop_bottom


def _cropped_graphic_asset_path(path: Path) -> Path:
    if not _HAS_PIL or Image is None:
        return path
    if path.suffix.lower() not in {".png", ".jpg", ".jpeg"}:
        return path
    crop_box = _graphic_crop_box_with_padding(path)
    if crop_box is None:
        return path
    try:
        source_hash = hashlib.sha256(path.read_bytes()).hexdigest()[:12]
    except Exception:
        return path
    crop_dir = path.parent / LATEX_GRAPHIC_CROP_DIR_NAME
    crop_dir.mkdir(parents=True, exist_ok=True)
    crop_suffix = "_".join(str(value) for value in crop_box)
    crop_path = crop_dir / f"{path.stem}_{source_hash}_{crop_suffix}.png"
    if crop_path.exists() and crop_path.stat().st_size > 0:
        return crop_path
    try:
        with Image.open(path) as image:
            cropped = image.crop(crop_box)
            if cropped.mode not in {"RGB", "RGBA"}:
                cropped = cropped.convert("RGB")
            cropped.save(crop_path)
    except Exception:
        return path
    return crop_path if crop_path.exists() and crop_path.stat().st_size > 0 else path


def _generated_crop_asset_paths_from_tex(
    *,
    tex_source: str,
    project_dir: Path,
) -> list[Path]:
    crop_root = (Path(project_dir) / "figures" / LATEX_GRAPHIC_CROP_DIR_NAME).resolve()
    paths: list[Path] = []
    for match in re.finditer(r"\\detokenize\{([^{}]+)\}", tex_source):
        relative_text = _as_text(match.group(1))
        normalized_relative = relative_text.replace("\\", "/")
        crop_prefix = f"figures/{LATEX_GRAPHIC_CROP_DIR_NAME}/"
        if not normalized_relative.startswith(crop_prefix):
            continue
        candidate = (Path(project_dir) / Path(normalized_relative)).resolve()
        try:
            candidate.relative_to(crop_root)
        except ValueError:
            continue
        if candidate.exists() and candidate.is_file() and candidate not in paths:
            paths.append(candidate)
    return paths


def _includegraphics_latex(*, width_command: str, relative_path: str, source_path: Path) -> str:
    include_source_path = _cropped_graphic_asset_path(source_path)
    if include_source_path != source_path:
        relative_path = _project_relative_asset_path(str(include_source_path), anchor="figures")
        trim_options = ""
    else:
        trim_options = _latex_graphic_trim_options(source_path)
    return (
        rf"\includegraphics[{trim_options}width={width_command}]"
        rf"{{\detokenize{{{relative_path}}}}}"
    )


def _table_sidecar_declares_full_width(latex_path: Path) -> bool:
    try:
        table_source = latex_path.read_text(encoding="utf-8")
    except OSError:
        return False
    compact = re.sub(r"\s+", "", table_source)
    full_width_patterns = (
        r"\begin{tabularx}{\textwidth}",
        r"\begin{tabular*}{\textwidth}",
        r"\begin{xltabular}{\textwidth}",
        r"\resizebox{\textwidth}{!}",
        r"\begin{adjustbox}{width=\textwidth}",
        r"\begin{adjustbox}{maxwidth=\textwidth}",
    )
    if any(pattern in compact for pattern in full_width_patterns):
        return True
    for match in re.finditer(
        r"\\begin\{(?:tabularx|tabular\*|xltabular)\}\{([0-9.]+)\\textwidth\}",
        compact,
    ):
        try:
            width_fraction = float(match.group(1))
        except ValueError:
            continue
        if width_fraction >= 0.55:
            return True
    return False


def _artifact_caption_text(row: dict[str, Any]) -> str:
    figure_id = _as_text(row.get("figure_id", ""))
    caption = _as_text(
        row.get("caption_intent", ""),
        default=f"Generated appendix artifact for {figure_id}.",
    ).rstrip()
    caption = re.sub(r"\s+", " ", caption).strip()
    if not caption:
        return f"Generated appendix artifact for {figure_id}."

    lower_caption = caption.lower().rstrip(".")
    default_captions = {
        "main_method_overview": (
            "Methodology overview for the evaluated workflow, evidence flow, "
            "and reported validation stages."
        ),
        "main_result_table": (
            "Primary TM-score comparison between the backbone-only reference and "
            "the local-memory branch across the reported evaluation cohorts."
        ),
        "appendix_repro_table": (
            "Reproducibility metadata and package provenance for the promoted "
            "paper-stage artifacts."
        ),
        "main_ablation_effects": (
            "Controlled ablation effects for the local-memory branch and multiscale "
            "window bank, reported as signed changes relative to the selected reference."
        ),
    }
    if lower_caption.startswith(("summarize ", "provide ")):
        replacement = default_captions.get(figure_id)
        if replacement:
            return replacement
        caption = re.sub(r"^(summarize|provide)\s+", "", caption, flags=re.IGNORECASE)
        caption = caption[:1].upper() + caption[1:]
    if not caption.endswith("."):
        caption += "."
    return caption


def _figure_placeholder_latex(*, figure_id: str, caption: str, reason: str) -> str:
    placeholder_text = (
        f"Figure asset placeholder for {figure_id}. "
        f"The source image was not embedded because {reason}."
    )
    return "\n".join(
        [
            r"\begin{figure}[t]",
            r"\centering",
            r"\fbox{\begin{minipage}{0.92\columnwidth}\centering",
            _escape_latex(placeholder_text),
            r"\end{minipage}}",
            rf"\caption{{{_escape_latex(caption)}}}",
            rf"\label{{fig:{_latex_label_id(figure_id)}}}",
            r"\end{figure}",
        ]
    )


def _table_placeholder_latex(*, figure_id: str, caption: str, reason: str) -> str:
    placeholder_text = (
        f"Table asset placeholder for {figure_id}. "
        f"The source table was not embedded because {reason}."
    )
    return "\n".join(
        [
            r"\begin{table}[t]",
            r"\centering",
            r"\fbox{\begin{minipage}{0.92\columnwidth}\centering",
            _escape_latex(placeholder_text),
            r"\end{minipage}}",
            rf"\caption{{{_escape_latex(caption)}}}",
            rf"\label{{tab:{_latex_label_id(figure_id)}}}",
            r"\end{table}",
        ]
    )


def _table_asset_latex_block(row: dict[str, Any]) -> str:
    figure_id = _as_text(row.get("figure_id", ""))
    asset_paths = _as_dict(row.get("asset_paths", {}))
    latex_path = _as_text(asset_paths.get("latex_path", ""))
    caption = _artifact_caption_text(row)
    if not figure_id:
        return ""
    if not latex_path:
        return _table_placeholder_latex(
            figure_id=figure_id,
            caption=caption,
            reason="no LaTeX table sidecar was declared",
        )
    if not Path(latex_path).exists():
        return _table_placeholder_latex(
            figure_id=figure_id,
            caption=caption,
            reason="the declared LaTeX table sidecar is missing",
        )
    relative_path = _project_relative_asset_path(latex_path, anchor="figures")
    environment = (
        "table*" if _table_sidecar_declares_full_width(Path(latex_path)) else "table"
    )
    return "\n".join(
        [
            rf"\begin{{{environment}}}[t]",
            r"\centering",
            rf"\caption{{{_escape_latex(caption)}}}",
            rf"\label{{tab:{_latex_label_id(figure_id)}}}",
            rf"\input{{\detokenize{{{relative_path}}}}}",
            rf"\end{{{environment}}}",
        ]
    )


def _figure_asset_latex_block(row: dict[str, Any]) -> str:
    figure_id = _as_text(row.get("figure_id", ""))
    if _as_text(row.get("artifact_kind", "figure")).lower() == "table":
        return _table_asset_latex_block(row)
    figure_path = _as_text(row.get("figure_path", ""))
    if not figure_id or not figure_path:
        return ""
    relative_path = _project_relative_asset_path(figure_path, anchor="figures")
    caption = _artifact_caption_text(row)
    if not _is_latex_includeable_graphic(Path(figure_path)):
        return _figure_placeholder_latex(
            figure_id=figure_id,
            caption=caption,
            reason="the file is missing, empty, corrupt, or not a supported graphic format",
        )
    if figure_id == COMPILE_MAIN_METHOD_FIGURE_ID:
        return "\n".join(
            [
                r"\begin{figure*}[t]",
                r"\centering",
                _includegraphics_latex(
                    width_command=r"\textwidth",
                    relative_path=relative_path,
                    source_path=Path(figure_path),
                ),
                rf"\caption{{{_escape_latex(caption)}}}",
                rf"\label{{fig:{_latex_label_id(figure_id)}}}",
                r"\end{figure*}",
            ]
        )
    return "\n".join(
        [
            r"\begin{figure}[t]",
            r"\centering",
            _includegraphics_latex(
                width_command=r"\columnwidth",
                relative_path=relative_path,
                source_path=Path(figure_path),
            ),
            rf"\caption{{{_escape_latex(caption)}}}",
            rf"\label{{fig:{_latex_label_id(figure_id)}}}",
            r"\end{figure}",
        ]
    )


def _figure_asset_target_section(row: dict[str, Any]) -> str:
    figure_id = _as_text(row.get("figure_id", ""))
    figure_type = _as_text(row.get("figure_type", "")).lower()
    allowed_locations = [
        _as_text(value).lower()
        for value in _as_list(row.get("allowed_locations", []))
        if _as_text(value)
    ]
    main_allowed_locations = [
        location for location in allowed_locations if location in COMPILE_MAIN_SECTION_IDS
    ]
    if figure_type == "appendix":
        if not allowed_locations:
            raise RuntimeError(
                "compile_appendix_visual_allowed_locations_missing:" + figure_id
            )
        if allowed_locations != ["appendix"]:
            raise RuntimeError(
                "compile_appendix_visual_allowed_location_mismatch:" + figure_id
            )
        return "appendix"
    if not allowed_locations:
        raise RuntimeError("compile_main_visual_allowed_locations_missing:" + figure_id)
    if allowed_locations == ["appendix"]:
        raise RuntimeError("compile_main_visual_cannot_target_appendix:" + figure_id)
    if "appendix" in allowed_locations:
        raise RuntimeError(
            "compile_main_visual_allowed_locations_mixed_with_appendix:" + figure_id
        )
    if len(main_allowed_locations) != len(allowed_locations):
        raise RuntimeError(
            "compile_main_visual_allowed_location_mismatch:" + figure_id
        )
    if len(main_allowed_locations) > 1:
        raise RuntimeError(
            "compile_main_visual_multiple_allowed_locations:" + figure_id
        )
    if main_allowed_locations:
        return main_allowed_locations[0]
    raise RuntimeError("compile_main_visual_allowed_locations_missing:" + figure_id)


def _figure_asset_latex_placement(row: dict[str, Any]) -> tuple[str, str]:
    figure_id = _as_text(row.get("figure_id", ""))
    contract_section_id = _figure_asset_target_section(row)
    placement = COMPILE_FIGURE_LATEX_PLACEMENT_BY_ID.get(figure_id, {})
    target_section_id = _as_text(
        placement.get(
            "latex_queue_anchor_section",
            placement.get("target_section", contract_section_id),
        ),
        default=contract_section_id,
    ).lower()
    insertion = _as_text(placement.get("insertion", "append"), default="append").lower()
    if target_section_id not in (*COMPILE_MAIN_SECTION_IDS, "appendix"):
        raise RuntimeError("compile_visual_latex_anchor_section_invalid:" + figure_id)
    if insertion not in {"before_section", "prepend", "after_first_paragraph", "append"}:
        raise RuntimeError("compile_visual_latex_insertion_invalid:" + figure_id)
    return target_section_id, insertion


def _freeze_figure_asset_placement(row: dict[str, Any]) -> dict[str, Any]:
    figure_id = _as_text(row.get("figure_id", ""))
    target_section_id, insertion = _figure_asset_latex_placement(row)
    runtime_placement = COMPILE_FIGURE_LATEX_PLACEMENT_BY_ID.get(figure_id, {})
    frozen = dict(row)
    frozen["latex_placement"] = {
        "schema_version": PAPER_STAGE_V2_VISUAL_PLACEMENT_CONTRACT_SCHEMA_VERSION,
        "target_section": _as_text(row.get("allowed_locations", [""])[0])
        if isinstance(row.get("allowed_locations", []), list)
        and row.get("allowed_locations", [])
        else target_section_id,
        "latex_queue_anchor_section": target_section_id,
        "insertion": insertion,
    }
    frozen["pdf_contract"] = dict(
        runtime_placement.get("pdf_contract", {})
        if isinstance(runtime_placement.get("pdf_contract", {}), dict)
        else {}
    )
    frozen["latex_placement"]["pdf_contract"] = dict(frozen["pdf_contract"])
    return frozen


def _placed_figure_asset_latex(
    figure_assets: list[dict[str, Any]],
) -> dict[str, dict[str, str]]:
    grouped_blocks: dict[str, dict[str, list[str]]] = {
        section_id: {
            "before_section": [],
            "prepend": [],
            "after_first_paragraph": [],
            "append": [],
        }
        for section_id in (*COMPILE_MAIN_SECTION_IDS, "appendix")
    }
    for row in figure_assets:
        block = _figure_asset_latex_block(row)
        if not block:
            continue
        target_section_id, insertion = _figure_asset_latex_placement(row)
        grouped_blocks[target_section_id][insertion].append(block)
    return {
        section_id: {
            insertion: "\n\n".join(blocks).strip()
            for insertion, blocks in block_groups.items()
        }
        for section_id, block_groups in grouped_blocks.items()
    }


def _append_section_visuals(section_text: str, figure_block_text: str) -> str:
    body = str(section_text or "").strip()
    block = str(figure_block_text or "").strip()
    if not block:
        return body
    if not body:
        return block
    return body + "\n\n" + block


def _insert_after_first_latex_paragraph(latex_body: str, figure_block_text: str) -> str:
    body = str(latex_body or "").strip()
    block = str(figure_block_text or "").strip()
    if not block:
        return body
    if not body:
        return block
    paragraph_break = re.search(r"\n\s*\n", body)
    if not paragraph_break:
        return "\n\n".join(part for part in (body, block) if part)
    first_paragraph = body[: paragraph_break.start()].strip()
    remaining_body = body[paragraph_break.end() :].strip()
    return "\n\n".join(
        part for part in (first_paragraph, block, remaining_body) if part
    )


def _section_latex_with_visuals(
    *,
    section_text: str,
    figure_block_text: Any,
    latex_builder,
) -> str:
    section_body = str(section_text or "").strip()
    if isinstance(figure_block_text, dict):
        prepend_block = _as_text(figure_block_text.get("prepend", "")).strip()
        after_first_paragraph_block = _as_text(
            figure_block_text.get("after_first_paragraph", "")
        ).strip()
        append_block = _as_text(figure_block_text.get("append", "")).strip()
    else:
        prepend_block = ""
        after_first_paragraph_block = ""
        append_block = str(figure_block_text or "").strip()
    latex_body = latex_builder(section_body) if section_body else ""
    latex_body = _insert_after_first_latex_paragraph(
        latex_body,
        after_first_paragraph_block,
    )
    parts = [
        part
        for part in (prepend_block, latex_body, append_block)
        if str(part or "").strip()
    ]
    return "\n\n".join(parts)


def _before_section_figure_latex(
    placed_figure_latex: dict[str, Any],
    section_id: str,
) -> str:
    section_blocks = placed_figure_latex.get(section_id, {})
    if isinstance(section_blocks, dict):
        return _as_text(section_blocks.get("before_section", "")).strip()
    return ""


def _placed_section_figure_latex(
    placed_figure_latex: dict[str, Any],
    section_id: str,
) -> str:
    section_blocks = placed_figure_latex.get(section_id, "")
    if isinstance(section_blocks, dict):
        return "\n\n".join(
            _as_text(section_blocks.get(insertion, "")).strip()
            for insertion in (
                "before_section",
                "prepend",
                "after_first_paragraph",
                "append",
            )
            if _as_text(section_blocks.get(insertion, "")).strip()
        )
    return _as_text(section_blocks)


def _insert_before_latex_section_heading(
    latex_text: str,
    *,
    section_id: str,
    section_title: str,
    before_section_block: str,
) -> str:
    block = _as_text(before_section_block).strip()
    if not block:
        return latex_text
    pattern = re.compile(
        r"(?m)^\\section\{" + re.escape(section_title) + r"\}\s*"
    )
    match = pattern.search(latex_text)
    if not match:
        raise RuntimeError("compile_before_section_anchor_missing:" + section_id)
    return (
        latex_text[: match.start()].rstrip()
        + "\n\n"
        + block
        + "\n\n"
        + latex_text[match.start() :].lstrip()
    )


def _build_basic_article_tex_source(
    markdown_text: str,
    *,
    figure_assets: list[dict[str, Any]],
) -> str:
    normalized = normalize_markdown_to_six_sections(markdown_text)
    sections = _as_dict(normalized.get("sections", {}))
    merged_sources = _as_dict(normalized.get("merged_sources", {}))
    references_text = _as_text(normalized.get("references_text", ""))
    limitations_text = _as_text(merged_sources.get("limitations", ""))
    placed_figure_latex = _placed_figure_asset_latex(figure_assets)
    if not limitations_text:
        raise RuntimeError("compile_limitations_section_missing")
    appendix_sections = [
        row
        for row in _as_list(normalized.get("appendix_sections", []))
        if isinstance(row, dict)
    ]
    lines = [
        r"\documentclass[11pt]{article}",
        r"\usepackage[utf8]{inputenc}",
        r"\usepackage[T1]{fontenc}",
        r"\usepackage{geometry}",
        r"\usepackage{booktabs}",
        r"\usepackage{array}",
        r"\usepackage{tabularx}",
        r"\usepackage{amsmath}",
        r"\usepackage{amssymb}",
        r"\usepackage[hidelinks]{hyperref}",
        r"\newcolumntype{Y}{>{\raggedright\arraybackslash}X}",
        r"\newcolumntype{L}[1]{>{\raggedright\arraybackslash}p{#1}}",
        r"\newcolumntype{R}[1]{>{\raggedleft\arraybackslash}p{#1}}",
        r"\setlength{\tabcolsep}{5pt}",
        r"\renewcommand{\arraystretch}{1.08}",
        r"\geometry{margin=1in}",
        rf"\title{{{_escape_latex(_as_text(normalized.get('title', 'Untitled Paper')))}}}",
        r"\date{}",
        r"\begin{document}",
        r"\maketitle",
        _before_section_figure_latex(placed_figure_latex, "abstract"),
        r"\section*{Abstract}",
        _section_latex_with_visuals(
            section_text=_as_text(sections.get("abstract", "")),
            figure_block_text=placed_figure_latex.get("abstract", {}),
            latex_builder=_section_to_latex,
        ),
        _before_section_figure_latex(placed_figure_latex, "introduction"),
        r"\section{Introduction}",
        _section_latex_with_visuals(
            section_text=_as_text(sections.get("introduction", "")),
            figure_block_text=placed_figure_latex.get("introduction", {}),
            latex_builder=_section_to_latex,
        ),
        _before_section_figure_latex(placed_figure_latex, "related_work"),
        r"\section{Related Work}",
        _section_latex_with_visuals(
            section_text=_as_text(sections.get("related_work", "")),
            figure_block_text=placed_figure_latex.get("related_work", {}),
            latex_builder=_section_to_latex,
        ),
        _before_section_figure_latex(placed_figure_latex, "methodology"),
        r"\section{Methodology}",
        _section_latex_with_visuals(
            section_text=_as_text(sections.get("methodology", "")),
            figure_block_text=placed_figure_latex.get("methodology", {}),
            latex_builder=_section_to_latex,
        ),
        _before_section_figure_latex(placed_figure_latex, "experiments"),
        r"\section{Experiments}",
        _section_latex_with_visuals(
            section_text=_as_text(sections.get("experiments", "")),
            figure_block_text=placed_figure_latex.get("experiments", {}),
            latex_builder=_section_to_latex,
        ),
        _before_section_figure_latex(placed_figure_latex, "conclusion"),
        r"\section{Conclusion}",
        _section_latex_with_visuals(
            section_text=_as_text(sections.get("conclusion", "")),
            figure_block_text=placed_figure_latex.get("conclusion", {}),
            latex_builder=_section_to_latex,
        ),
        r"\section*{Limitations}",
        _section_to_latex(limitations_text),
    ]
    if references_text:
        lines.extend(
            [
                r"\section*{References}",
                _section_to_latex(references_text),
            ]
        )
    appendix_figure_latex = _placed_section_figure_latex(
        placed_figure_latex,
        "appendix",
    )
    if appendix_sections or appendix_figure_latex:
        lines.append(r"\appendix")
        for row in appendix_sections:
            title = _as_text(row.get("title", ""), default="Appendix")
            content = _as_text(row.get("content", ""))
            lines.extend(
                [
                    rf"\section*{{{_escape_latex(title)}}}",
                    _section_to_latex(content),
                ]
            )
        if appendix_figure_latex:
            lines.extend([r"\section*{Appendix Figures}", appendix_figure_latex])
    lines.extend(
        [
            r"\end{document}",
            "",
        ]
    )
    return "\n".join(lines)


def _replace_template_block(template_text: str, key: str, replacement: str) -> str:
    pattern = re.compile(
        rf"%%%%%%%%%{re.escape(key)}%%%%%%%%%.*?%%%%%%%%%{re.escape(key)}%%%%%%%%%",
        re.DOTALL,
    )
    if not pattern.search(template_text):
        raise RuntimeError(f"compile_template_block_missing:{key}")
    replacement_text = (
        f"%%%%%%%%%{key}%%%%%%%%%\n"
        + str(replacement or "").strip()
        + f"\n%%%%%%%%%{key}%%%%%%%%%"
    )
    return pattern.sub(lambda _match: replacement_text, template_text, count=1)


def _build_template_tex_source(
    markdown_text: str,
    *,
    figure_assets: list[dict[str, Any]],
    template_source_dir: Path,
    missing_template_code: str,
) -> str:
    template_path = Path(template_source_dir).resolve() / "template.tex"
    if not template_path.exists():
        raise RuntimeError(missing_template_code)
    normalized = normalize_markdown_to_six_sections(markdown_text)
    sections = _as_dict(normalized.get("sections", {}))
    merged_sources = _as_dict(normalized.get("merged_sources", {}))
    placed_figure_latex = _placed_figure_asset_latex(figure_assets)
    appendix_sections = [
        row
        for row in _as_list(normalized.get("appendix_sections", []))
        if isinstance(row, dict)
    ]
    appendix_text_parts = [
        _markdown_body_to_latex(_as_text(row.get("content", "")))
        for row in appendix_sections
        if _as_text(row.get("content", ""))
    ]
    appendix_figure_latex = _placed_section_figure_latex(
        placed_figure_latex,
        "appendix",
    )
    if appendix_figure_latex:
        appendix_text_parts.append(appendix_figure_latex)
    appendix_text = "\n\n".join(part for part in appendix_text_parts if part.strip())
    if not appendix_text:
        appendix_text = "No additional appendix material was promoted in this V2 compile pass."

    limitations_text = _as_text(merged_sources.get("limitations", ""))
    if not limitations_text:
        raise RuntimeError("compile_limitations_section_missing")

    template_text = template_path.read_text(encoding="utf-8")
    template_text = re.sub(
        r"\\begin\{filecontents\}\{references\.bib\}.*?\\end\{filecontents\}\s*",
        "",
        template_text,
        flags=re.DOTALL,
    )
    template_text = template_text.replace(r"\graphicspath{{../figures/}}", r"\graphicspath{{figures/}}")
    replacements = {
        "TITLE": _escape_latex(_as_text(normalized.get("title", "Untitled Paper"))),
        "ABSTRACT": _section_latex_with_visuals(
            section_text=_as_text(sections.get("abstract", "")),
            figure_block_text=placed_figure_latex.get("abstract", {}),
            latex_builder=_markdown_body_to_latex,
        ),
        "INTRODUCTION": _section_latex_with_visuals(
            section_text=_as_text(sections.get("introduction", "")),
            figure_block_text=placed_figure_latex.get("introduction", {}),
            latex_builder=_markdown_body_to_latex,
        ),
        "RELATED WORK": _section_latex_with_visuals(
            section_text=_as_text(sections.get("related_work", "")),
            figure_block_text=placed_figure_latex.get("related_work", {}),
            latex_builder=_markdown_body_to_latex,
        ),
        "METHODOLOGY": _section_latex_with_visuals(
            section_text=_as_text(sections.get("methodology", "")),
            figure_block_text=placed_figure_latex.get("methodology", {}),
            latex_builder=_markdown_body_to_latex,
        ),
        "EXPERIMENTS": _section_latex_with_visuals(
            section_text=_as_text(sections.get("experiments", "")),
            figure_block_text=placed_figure_latex.get("experiments", {}),
            latex_builder=_markdown_body_to_latex,
        ),
        "CONCLUSION": _section_latex_with_visuals(
            section_text=_as_text(sections.get("conclusion", "")),
            figure_block_text=placed_figure_latex.get("conclusion", {}),
            latex_builder=_markdown_body_to_latex,
        ),
        "LIMITATIONS": _markdown_body_to_latex(limitations_text),
        "APPENDIX": appendix_text,
    }
    hydrated = template_text
    for key, replacement in replacements.items():
        hydrated = _replace_template_block(hydrated, key, replacement)
    for section_id, section_title in (
        ("introduction", "Introduction"),
        ("related_work", "Related Work"),
        ("methodology", "Methodology"),
        ("experiments", "Experiments"),
        ("conclusion", "Conclusion"),
    ):
        hydrated = _insert_before_latex_section_heading(
            hydrated,
            section_id=section_id,
            section_title=section_title,
            before_section_block=_before_section_figure_latex(
                placed_figure_latex,
                section_id,
            ),
        )
    return hydrated.rstrip() + "\n"


def _build_aaai_tex_source(
    markdown_text: str,
    *,
    figure_assets: list[dict[str, Any]],
    template_source_dir: Path,
) -> str:
    return _build_template_tex_source(
        markdown_text,
        figure_assets=figure_assets,
        template_source_dir=template_source_dir,
        missing_template_code="compile_missing_aaai_template:template.tex",
    )


def _build_tex_source(
    markdown_text: str,
    *,
    compile_backend: str,
    figure_assets: list[dict[str, Any]],
    template_source_dir: Path | None = None,
) -> str:
    if compile_backend == COMPILE_BACKEND_AAAI_LATEX:
        return _build_aaai_tex_source(
            markdown_text,
            figure_assets=figure_assets,
            template_source_dir=Path(template_source_dir or AAAI_TEMPLATE_DIR),
        )
    return _build_basic_article_tex_source(
        markdown_text,
        figure_assets=figure_assets,
    )


def build_tex_hydration_preview(
    markdown_text: str,
    *,
    compile_backend: str,
    figure_assets: list[dict[str, Any]] | None = None,
    template_source_dir: Path | None = None,
) -> str:
    return _build_tex_source(
        markdown_text,
        compile_backend=compile_backend,
        figure_assets=list(figure_assets or []),
        template_source_dir=template_source_dir,
    )


def _sanitize_pdf_text(text: str) -> str:
    replacements = {
        "\u2013": "-",
        "\u2014": "-",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2022": "-",
        "\u00a0": " ",
    }
    sanitized_chars: list[str] = []
    for char in str(text or ""):
        char = replacements.get(char, char)
        codepoint = ord(char)
        if char in {"\n", "\t"}:
            sanitized_chars.append(char)
        elif 32 <= codepoint <= 126:
            sanitized_chars.append(char)
        elif 160 <= codepoint <= 255:
            sanitized_chars.append(char)
        else:
            sanitized_chars.append("?")
    return "".join(sanitized_chars)


def _escape_pdf_string(text: str) -> str:
    return (
        str(text or "")
        .replace("\\", "\\\\")
        .replace("(", "\\(")
        .replace(")", "\\)")
    )


def _pdf_text_lines(markdown_text: str, figure_assets: list[dict[str, Any]]) -> list[str]:
    lines: list[str] = []
    title = _as_text(normalize_markdown_to_six_sections(markdown_text).get("title", ""))
    if title:
        lines.append(title)
        lines.append("=" * min(len(title), 72))
        lines.append("")
    for raw_line in _sanitize_pdf_text(markdown_text).splitlines():
        stripped = raw_line.rstrip()
        if not stripped:
            lines.append("")
            continue
        if stripped.startswith("### "):
            body = stripped[4:].strip()
            wrapped = textwrap.wrap(body, width=82) or [body]
            lines.extend(wrapped)
            lines.append("")
            continue
        if stripped.startswith("## "):
            body = stripped[3:].strip().upper()
            lines.append(body)
            lines.append("")
            continue
        if stripped.startswith("# "):
            body = stripped[2:].strip()
            lines.append(body)
            lines.append("")
            continue
        if re.match(r"^\s*[-*]\s+", stripped):
            stripped = "- " + re.sub(r"^\s*[-*]\s+", "", stripped)
        wrapped = textwrap.wrap(
            stripped,
            width=88,
            break_long_words=False,
            break_on_hyphens=False,
        ) or [stripped]
        lines.extend(wrapped)
    if figure_assets:
        lines.extend(
            [
                "",
                "Compile Figure Assets",
                "---------------------",
            ]
        )
        for row in figure_assets:
            figure_id = _as_text(row.get("figure_id", ""))
            figure_type = _as_text(row.get("figure_type", ""))
            figure_path = _as_text(row.get("figure_path", ""))
            summary = f"{figure_id} [{figure_type}]"
            if figure_path:
                summary += f" -> {figure_path}"
            for wrapped in textwrap.wrap(summary, width=88) or [summary]:
                lines.append(wrapped)
    return lines


def _build_pdf_bytes(*, title: str, lines: list[str]) -> bytes:
    page_width = 612
    page_height = 792
    left_margin = 72
    top_y = 756
    line_height = 14
    lines_per_page = 48

    paged_lines: list[list[str]] = []
    current_page: list[str] = []
    for line in lines:
        current_page.append(line)
        if len(current_page) >= lines_per_page:
            paged_lines.append(current_page)
            current_page = []
    if current_page or not paged_lines:
        paged_lines.append(current_page)

    object_payloads: list[bytes] = []
    object_payloads.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    object_payloads.append(b"<< /Type /Pages /Count 0 /Kids [] >>")
    object_payloads.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    page_object_ids: list[int] = []
    content_object_ids: list[int] = []
    for page_lines in paged_lines:
        content_lines = [
            "BT",
            "/F1 11 Tf",
            f"{left_margin} {top_y} Td",
            f"{line_height} TL",
        ]
        if page_lines:
            content_lines.append(f"({_escape_pdf_string(page_lines[0])}) Tj")
            for line in page_lines[1:]:
                content_lines.append("T*")
                content_lines.append(f"({_escape_pdf_string(line)}) Tj")
        else:
            content_lines.append("() Tj")
        content_lines.append("ET")
        content_payload = "\n".join(content_lines).encode("latin-1", errors="replace")

        page_object_id = len(object_payloads) + 1
        content_object_id = page_object_id + 1
        page_object_ids.append(page_object_id)
        content_object_ids.append(content_object_id)
        object_payloads.append(
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {page_width} {page_height}] "
                f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_object_id} 0 R >>"
            ).encode("ascii")
        )
        object_payloads.append(
            b"<< /Length "
            + str(len(content_payload)).encode("ascii")
            + b" >>\nstream\n"
            + content_payload
            + b"\nendstream"
        )

    kids = " ".join(f"{object_id} 0 R" for object_id in page_object_ids)
    object_payloads[1] = (
        f"<< /Type /Pages /Count {len(page_object_ids)} /Kids [{kids}] >>".encode(
            "ascii"
        )
    )

    document = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for object_id, payload in enumerate(object_payloads, start=1):
        offsets.append(len(document))
        document.extend(f"{object_id} 0 obj\n".encode("ascii"))
        document.extend(payload)
        document.extend(b"\nendobj\n")
    xref_start = len(document)
    document.extend(f"xref\n0 {len(object_payloads) + 1}\n".encode("ascii"))
    document.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        document.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    document.extend(
        (
            f"trailer\n<< /Size {len(object_payloads) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_start}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(document)


def _write_pdf(
    *,
    pdf_output_path: Path,
    paper_markdown: str,
    figure_assets: list[dict[str, Any]],
) -> str:
    normalized = normalize_markdown_to_six_sections(paper_markdown)
    title = _as_text(normalized.get("title", ""), default="Untitled Paper")
    pdf_bytes = _build_pdf_bytes(
        title=title,
        lines=_pdf_text_lines(paper_markdown, figure_assets),
    )
    return _write_binary_atomic(pdf_output_path, pdf_bytes)


def _resolve_latex_binary(name: str) -> str:
    resolved = shutil.which(name)
    if resolved:
        return resolved
    binary_name = name
    if os.name == "nt" and not str(name).lower().endswith(".exe"):
        binary_name = f"{name}.exe"
    for directory in LATEX_TOOLCHAIN_DIR_CANDIDATES:
        if not directory:
            continue
        candidate = Path(directory) / binary_name
        if candidate.exists():
            return str(candidate)
    return name


def _latex_subprocess_env(project_dir: Path) -> dict[str, str]:
    env = os.environ.copy()
    if os.name != "nt":
        return env
    repo_root = Path(__file__).resolve().parents[2]
    repo_appdata = repo_root / ".miktex_appdata"
    repo_localappdata = repo_root / ".miktex_localappdata"
    repo_userconfig = repo_appdata / "MiKTeX"
    repo_userdata = repo_localappdata / "MiKTeX" / "miktex"
    repo_logdir = repo_userdata / "log"
    for directory in (repo_userconfig, repo_userdata, repo_logdir):
        directory.mkdir(parents=True, exist_ok=True)
    env["APPDATA"] = str(repo_appdata)
    env["LOCALAPPDATA"] = str(repo_localappdata)
    env["MIKTEX_USERCONFIG"] = str(repo_userconfig)
    env["MIKTEX_USERDATA"] = str(repo_userdata)
    env["MIKTEX_LOG_DIR"] = str(repo_logdir)
    env.setdefault("USERPROFILE", str(project_dir))
    existing_path = str(env.get("PATH", "") or "")
    prepend_dirs = [
        directory
        for directory in LATEX_TOOLCHAIN_DIR_CANDIDATES
        if directory and Path(directory).is_dir() and directory.lower() not in existing_path.lower()
    ]
    if prepend_dirs:
        env["PATH"] = os.pathsep.join(prepend_dirs + [existing_path])
    return env


def _copy_latex_template_support_files(
    project_dir: Path,
    *,
    template_source_dir: Path,
    compile_backend: str,
) -> list[str]:
    template_source_dir = Path(template_source_dir).resolve()
    if not template_source_dir.exists():
        raise RuntimeError(f"compile_missing_template_dir:{compile_backend}")
    if compile_backend == COMPILE_BACKEND_AAAI_LATEX:
        support_filenames = AAAI_TEMPLATE_SUPPORT_FILES
        missing_prefix = "compile_missing_aaai_template"
    else:
        raise RuntimeError(f"compile_latex_backend_unsupported:{compile_backend}")
    copied: list[str] = []
    for filename in support_filenames:
        source = template_source_dir / filename
        if not source.exists():
            raise RuntimeError(f"{missing_prefix}:{filename}")
        destination = project_dir / filename
        destination.write_bytes(source.read_bytes())
        copied.append(str(destination))
    references_path = project_dir / "references.bib"
    if not references_path.exists():
        atomic_write_text(
            references_path,
            "% No verified body citations were required for this compile pass.\n",
            encoding="utf-8",
        )
    copied.append(str(references_path))
    return copied


def _run_latex_command(
    command: list[str],
    *,
    cwd: Path,
    timeout_seconds: int,
) -> dict[str, Any]:
    completed = subprocess.run(
        command,
        cwd=str(cwd),
        env=_latex_subprocess_env(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_seconds,
        check=False,
    )
    return {
        "command": list(command),
        "return_code": int(completed.returncode),
        "stdout_excerpt": str(completed.stdout or "")[-4000:],
        "stderr_excerpt": str(completed.stderr or "")[-4000:],
    }


def _latex_aux_has_citations(path: Path) -> bool:
    try:
        aux_text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return r"\citation" in aux_text


def _compile_latex_template(
    *,
    project_dir: Path,
    paper_tex_path: Path,
    pdf_output_path: Path,
    template_source_dir: Path,
    template_name: str,
    compile_backend: str,
    expected_citation_count: int = 0,
) -> dict[str, Any]:
    latex_binary = _resolve_latex_binary("pdflatex")
    if shutil.which(latex_binary) is None and not Path(latex_binary).exists():
        raise RuntimeError("compile_latex_binary_missing:pdflatex")
    support_files = _copy_latex_template_support_files(
        project_dir,
        template_source_dir=template_source_dir,
        compile_backend=compile_backend,
    )
    latex_command = [
        latex_binary,
        "-interaction=nonstopmode",
        "-halt-on-error",
        "-file-line-error",
        paper_tex_path.name,
    ]
    runs: list[dict[str, Any]] = []
    first_run = _run_latex_command(
        latex_command,
        cwd=project_dir,
        timeout_seconds=LATEX_COMMAND_TIMEOUT_SECONDS,
    )
    runs.append(first_run)
    if first_run["return_code"] != 0:
        raise RuntimeError(
            _latex_failure_message(
                "compile_latex_failed:pdflatex_first",
                project_dir=project_dir,
                paper_tex_path=paper_tex_path,
            )
        )

    aux_path = project_dir / f"{paper_tex_path.stem}.aux"
    aux_has_citations = _latex_aux_has_citations(aux_path)
    if expected_citation_count > 0 and not aux_has_citations:
        raise RuntimeError("compile_latex_expected_citations_missing_from_aux")
    if aux_has_citations:
        bibtex_binary = _resolve_latex_binary("bibtex")
        bibtex_run = _run_latex_command(
            [bibtex_binary, paper_tex_path.stem],
            cwd=project_dir,
            timeout_seconds=LATEX_AUXILIARY_COMMAND_TIMEOUT_SECONDS,
        )
        bibtex_run["label"] = "bibtex"
        runs.append(bibtex_run)
        if bibtex_run["return_code"] != 0:
            raise RuntimeError(
                _latex_failure_message(
                    "compile_latex_failed:bibtex",
                    project_dir=project_dir,
                    paper_tex_path=paper_tex_path,
                )
            )
        if expected_citation_count > 0 and not (
            project_dir / f"{paper_tex_path.stem}.bbl"
        ).exists():
            raise RuntimeError("compile_latex_bbl_missing_after_bibtex")
    else:
        _cleanup_output(project_dir / f"{paper_tex_path.stem}.bbl")
        runs.append(
            {
                "command": ["bibtex", paper_tex_path.stem],
                "return_code": 0,
                "label": "bibtex_skipped_no_citations",
                "stdout_excerpt": "",
                "stderr_excerpt": "",
            }
        )

    for label in ("pdflatex_second", "pdflatex_third"):
        run = _run_latex_command(
            latex_command,
            cwd=project_dir,
            timeout_seconds=LATEX_COMMAND_TIMEOUT_SECONDS,
        )
        run["label"] = label
        runs.append(run)
        if run["return_code"] != 0:
            raise RuntimeError(
                _latex_failure_message(
                    f"compile_latex_failed:{label}",
                    project_dir=project_dir,
                    paper_tex_path=paper_tex_path,
                )
            )

    generated_pdf = project_dir / f"{paper_tex_path.stem}.pdf"
    if not generated_pdf.exists():
        raise RuntimeError("compile_latex_pdf_missing")
    log_path = project_dir / f"{paper_tex_path.stem}.log"
    if not log_path.exists():
        raise RuntimeError("compile_latex_log_missing")
    unresolved_reference_ids = _latex_unresolved_reference_ids(
        log_path.read_text(encoding="utf-8", errors="replace")
    )
    if unresolved_reference_ids:
        raise RuntimeError(
            "compile_unresolved_latex_references:"
            + ",".join(unresolved_reference_ids)
        )
    if generated_pdf.resolve() != pdf_output_path.resolve():
        _write_binary_atomic(pdf_output_path, generated_pdf.read_bytes())
    return {
        "latex_engine": "pdflatex",
        "template_name": template_name,
        "template_source_dir": str(Path(template_source_dir).resolve()),
        "template_support_files": support_files,
        "latex_runs": runs,
        "latex_log_path": str(log_path.resolve()),
        "unresolved_reference_ids": unresolved_reference_ids,
    }


def _compile_venue_latex(
    *,
    project_dir: Path,
    paper_tex_path: Path,
    pdf_output_path: Path,
    template_source_dir: Path,
    template_name: str,
    compile_backend: str,
    expected_citation_count: int = 0,
) -> dict[str, Any]:
    return _compile_latex_template(
        project_dir=project_dir,
        paper_tex_path=paper_tex_path,
        pdf_output_path=pdf_output_path,
        template_source_dir=template_source_dir,
        template_name=template_name,
        compile_backend=compile_backend,
        expected_citation_count=expected_citation_count,
    )


def run_writeup_compile(*, paths: dict[str, Path]) -> dict[str, Any]:
    cleanup_compile_outputs(paths=paths)
    try:
        bundle = _bundle_payload(Path(paths["compile_bundle_path"]))
        loaded = _load_inputs(bundle, paths=paths)
        _validate_no_raw_tex_input_directives_in_markdown(loaded["paper_markdown"])

        paper_tex_path_text = ""
        paper_tex_sha256 = ""
        latex_compile_details: dict[str, Any] = {}
        references_bib_sha256 = ""
        generated_crop_asset_paths: list[Path] = []
        if loaded["compile_backend"] in LATEX_COMPILE_BACKENDS:
            citation_lookup = _candidate_lookup(loaded["citation_candidate_set"])
            references_bib_source = _references_bib_source(
                citation_ids=loaded["verified_citation_ids"],
                candidate_lookup=citation_lookup,
            )
            atomic_write_text(
                loaded["references_bib_output_path"],
                references_bib_source,
                encoding="utf-8",
            )
            references_bib_sha256 = _sha256_file(loaded["references_bib_output_path"])
        if loaded["paper_tex_required"]:
            paper_tex_path = loaded["paper_tex_output_path"]
            tex_source = _build_tex_source(
                loaded["paper_markdown"],
                compile_backend=loaded["compile_backend"],
                figure_assets=loaded["figure_assets"],
                template_source_dir=Path(loaded["template_source_dir"])
                if _as_text(loaded["template_source_dir"], "")
                else None,
            )
            tex_source = _canonicalize_latex_reference_aliases(tex_source)
            _validate_latex_references_defined(
                tex_source,
                project_dir=Path(paths["project_dir"]).resolve(),
            )
            atomic_write_text(
                paper_tex_path,
                tex_source,
                encoding="utf-8",
            )
            generated_crop_asset_paths = _generated_crop_asset_paths_from_tex(
                tex_source=tex_source,
                project_dir=Path(paths["project_dir"]).resolve(),
            )
            paper_tex_path_text = str(paper_tex_path)
            unresolved_marker_ids = _extract_citation_marker_ids(
                paper_tex_path.read_text(encoding="utf-8")
            )
            if unresolved_marker_ids:
                raise RuntimeError(
                    "compile_unresolved_markdown_citation_markers:"
                    + ",".join(unresolved_marker_ids)
                )
            if "[@" in paper_tex_path.read_text(encoding="utf-8"):
                raise RuntimeError("compile_unresolved_markdown_citation_markers")
            paper_tex_sha256 = _sha256_file(paper_tex_path)

        if loaded["compile_backend"] in LATEX_COMPILE_BACKENDS:
            if not paper_tex_path_text:
                raise RuntimeError("compile_latex_tex_missing")
            latex_compile_details = _compile_venue_latex(
                project_dir=Path(paths["project_dir"]).resolve(),
                paper_tex_path=Path(paper_tex_path_text).resolve(),
                pdf_output_path=loaded["pdf_output_path"],
                template_source_dir=Path(loaded["template_source_dir"]).resolve(),
                template_name=loaded["template_name"],
                compile_backend=loaded["compile_backend"],
                expected_citation_count=len(loaded["verified_citation_ids"]),
            )
        else:
            _write_pdf(
                pdf_output_path=loaded["pdf_output_path"],
                paper_markdown=loaded["paper_markdown"],
                figure_assets=loaded["figure_assets"],
            )
        pdf_sha256 = _sha256_file(loaded["pdf_output_path"])
        generated_crop_asset_sha256 = {
            str(path): _sha256_file(path) for path in generated_crop_asset_paths
        }

        bundle_path = loaded["bundle_path"]
        frozen_figure_assets = [
            _freeze_figure_asset_placement(row)
            for row in loaded["figure_assets"]
            if isinstance(row, dict)
        ]
        compile_record = {
            "schema_version": PAPER_STAGE_V2_COMPILE_RECORD_SCHEMA_VERSION,
            "paper_stage_impl": PAPER_STAGE_V2_IMPL,
            "compile_backend": loaded["compile_backend"],
            "compile_engine": loaded["compile_engine"],
            "governance_input_paths": loaded["governance_input_paths"],
            "governance_summary": loaded["governance_summary"],
            "compile_bundle_path": str(bundle_path),
            "compile_bundle_sha256": _sha256_file(bundle_path),
            "source_paper_path": str(loaded["source_paper_path"]),
            "source_paper_sha256": loaded["source_paper_sha256"],
            "promote_record_path": str(loaded["promote_record_path"]),
            "promote_record_sha256": loaded["promote_record_sha256"],
            "citation_verification_verdict_path": str(
                loaded["citation_verification_verdict_path"]
            ),
            "citation_verification_verdict_sha256": loaded[
                "citation_verification_verdict_sha256"
            ],
            "citation_verification_verdict_payload_sha256": loaded[
                "citation_verification_verdict_payload_sha256"
            ],
            "citation_candidate_set_path": str(loaded["citation_candidate_set_path"]),
            "citation_candidate_set_sha256": loaded["citation_candidate_set_sha256"],
            "citation_candidate_set_payload_sha256": loaded[
                "citation_candidate_set_payload_sha256"
            ],
            "verified_citation_ids": loaded["verified_citation_ids"],
            "verified_citation_count": len(loaded["verified_citation_ids"]),
            "references_bib_path": str(loaded["references_bib_output_path"]),
            "references_bib_sha256": references_bib_sha256,
            "citation_rendering_status": "completed",
            "unresolved_markdown_citation_marker_count": 0,
            "promoted_target_sha256": _as_text(
                loaded["promote_record"].get("post_promote_target_sha256", "")
            ),
            "promoted_source_draft_sha256": loaded["promoted_source_draft_sha256"],
            "promoted_source_grounding_sha256": loaded[
                "promoted_source_grounding_sha256"
            ],
            "promoted_source_normalization_record_path": loaded[
                "promoted_source_normalization_record_path"
            ],
            "promoted_source_normalization_record_payload_sha256": loaded[
                "promoted_source_normalization_record_payload_sha256"
            ],
            "page_constraints": loaded["page_constraints"],
            "reference_layout_hints": loaded["reference_layout_hints"],
            "figure_asset_count": len(loaded["figure_assets"]),
            "figure_assets": frozen_figure_assets,
            "visual_placement_contract_schema_version": (
                PAPER_STAGE_V2_VISUAL_PLACEMENT_CONTRACT_SCHEMA_VERSION
            ),
            "paper_tex_required": loaded["paper_tex_required"],
            "paper_tex_path": paper_tex_path_text,
            "paper_tex_sha256": paper_tex_sha256,
            "generated_graphic_asset_count": len(generated_crop_asset_paths),
            "generated_graphic_asset_paths": [
                str(path) for path in generated_crop_asset_paths
            ],
            "generated_graphic_asset_sha256": generated_crop_asset_sha256,
            "template_name": loaded["template_name"]
            or latex_compile_details.get("template_name", ""),
            "template_source_dir": loaded["template_source_dir"]
            or latex_compile_details.get("template_source_dir", ""),
            "latex_engine": loaded["latex_engine"]
            or latex_compile_details.get("latex_engine", ""),
            "latex_compile": latex_compile_details,
            "pdf_output_path": str(loaded["pdf_output_path"]),
            "pdf_output_sha256": pdf_sha256,
            "completed_at": _utc_now_iso(),
        }
        atomic_write_json(
            loaded["compile_record_output_path"],
            compile_record,
            ensure_ascii=False,
            indent=2,
        )

        output_files = [
            str(loaded["pdf_output_path"]),
            str(loaded["compile_record_output_path"]),
        ]
        if loaded["paper_tex_required"]:
            output_files.append(str(loaded["paper_tex_output_path"]))
        if loaded["compile_backend"] in LATEX_COMPILE_BACKENDS:
            output_files.append(str(loaded["references_bib_output_path"]))
        output_files.extend(str(path) for path in generated_crop_asset_paths)
        completion_contract_satisfied = (
            loaded["pdf_output_path"].exists()
            and loaded["compile_record_output_path"].exists()
            and (
                not loaded["paper_tex_required"]
                or loaded["paper_tex_output_path"].exists()
            )
            and (
                loaded["compile_backend"] not in LATEX_COMPILE_BACKENDS
                or (
                    loaded["references_bib_output_path"].exists()
                    and references_bib_sha256
                    and references_bib_sha256
                    == _sha256_file(loaded["references_bib_output_path"])
                )
            )
            and all(
                path.exists()
                and generated_crop_asset_sha256.get(str(path), "")
                and generated_crop_asset_sha256.get(str(path), "") == _sha256_file(path)
                for path in generated_crop_asset_paths
            )
            and pdf_sha256 == _sha256_file(loaded["pdf_output_path"])
        )
        return {
            "bundle_payload": bundle,
            "compile_status": "completed",
            "compile_backend": loaded["compile_backend"],
            "compile_record_path": str(loaded["compile_record_output_path"]),
            "pdf_path": str(loaded["pdf_output_path"]),
            "paper_tex_path": paper_tex_path_text,
            "paper_tex_required": loaded["paper_tex_required"],
            "template_name": compile_record["template_name"],
            "latex_engine": compile_record["latex_engine"],
            "output_files": output_files,
            "completion_contract_satisfied": completion_contract_satisfied,
        }
    except Exception as exc:
        error_text = str(exc).strip()
        error_text += _cleanup_compile_after_failure(paths=paths)
        raise RuntimeError(error_text) from exc
