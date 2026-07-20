from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.atomic_persistence import atomic_write_json
from core.pypdf_compat import import_pdf_reader

from . import compile as compile_runtime
from .contracts import (
    PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION,
    PAPER_STAGE_V2_COMPILE_RECORD_SCHEMA_VERSION,
    PAPER_STAGE_V2_IMPL,
    PAPER_STAGE_V2_PAGE_BUDGET_RECORD_SCHEMA_VERSION,
    PAPER_STAGE_V2_PAGE_INDEX_SCHEMA_VERSION,
    PAPER_STAGE_V2_PDF_REVIEW_ISSUE_PACKET_SCHEMA_VERSION,
    PAPER_STAGE_V2_PDF_REVIEW_VERDICT_SCHEMA_VERSION,
    PAPER_STAGE_V2_RENDER_MANIFEST_SCHEMA_VERSION,
    PAPER_STAGE_V2_VISUAL_PLACEMENT_CONTRACT_SCHEMA_VERSION,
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
_ALLOWED_CLASSIFICATIONS = {"main", "appendix", "unknown"}
_MAIN_SECTION_IDS = {
    "abstract",
    "introduction",
    "related_work",
    "methodology",
    "experiments",
    "conclusion",
}
_TEXT_EDGE_MARGIN_FRACTION = 0.035
_VISUAL_WHITE_THRESHOLD = 245
_MAIN_VISUAL_MIN_PAGE_WIDTH_FRACTION = 0.65
_MAIN_VISUAL_MIN_PAGE_HEIGHT_FRACTION = 0.08
_MAIN_VISUAL_MAX_VERTICAL_WHITE_MARGIN_FRACTION = 0.14
_MAIN_VISUAL_MAX_HORIZONTAL_WHITE_MARGIN_FRACTION = 0.18
_MAIN_VISUAL_MAX_CONTENT_BBOX_AREA_FRACTION = 0.72
_MAIN_VISUAL_MAX_SINGLE_EDGE_VERTICAL_WHITE_MARGIN_FRACTION = 0.16
_MAIN_VISUAL_MAX_SINGLE_EDGE_CONTENT_BBOX_AREA_FRACTION = 0.86
_MAIN_TEXT_TERMINAL_TOLERANCE_LINES = 2.0
_MAIN_TEXT_USABLE_TOP_FRACTION = 0.075
_MAIN_TEXT_USABLE_BOTTOM_FRACTION = 0.93
_CONTROLLED_PDF_CONTRACT_FIGURE_IDS = {
    "main_method_overview",
    "main_result_table",
}
_MAIN_RESULT_TABLE_REQUIRED_PRECEDING_SECTIONS = {
    "conclusion",
    "limitations",
    "references",
}
_CAPTION_ANCHOR_STOPWORDS = {
    "caption",
    "figure",
    "main",
    "paper",
    "show",
    "shows",
    "summarize",
    "summary",
    "table",
    "that",
    "this",
    "visual",
    "with",
}
_MATH_LAYOUT_SYMBOL_RE = re.compile(r"[\u0370-\u03ff\u2200-\u22ff]")
_MATH_LAYOUT_OPERATOR_RE = re.compile(r"(?<![A-Za-z])[=+*/^_](?![A-Za-z])")
_MATH_LAYOUT_FUNCTION_RE = re.compile(
    r"\b(?:argmax|argmin|cos|exp|log|max|min|sim|sin|softmax|sqrt)\s*\(",
    re.IGNORECASE,
)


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
        raise RuntimeError(f"pdf_review_missing_or_invalid_input:{label}")
    if _as_text(payload.get("schema_version", "")) != expected_schema_version:
        raise RuntimeError(
            "pdf_review_schema_mismatch:"
            + f"{label}:{_as_text(payload.get('schema_version', '')) or 'missing'}"
        )
    return payload


def _required_bundle(path: Path) -> dict[str, Any]:
    payload = _read_json(path)
    if not payload:
        raise RuntimeError(f"pdf_review_missing_or_invalid_bundle:{path.name}")
    if _as_text(payload.get("schema_version", "")) != PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION:
        raise RuntimeError(
            "pdf_review_bundle_schema_mismatch:"
            + (_as_text(payload.get("schema_version", "")) or "missing")
        )
    return payload


def _path_is_within(*, candidate: Path, expected_parent: Path) -> bool:
    try:
        candidate.resolve().relative_to(expected_parent.resolve())
        return True
    except Exception:
        return False


def _dedupe_preserve_order(values: list[str]) -> list[str]:
    result: list[str] = []
    for value in values:
        text = _as_text(value)
        if text and text not in result:
            result.append(text)
    return result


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


def _rect_from_block(block: Any) -> tuple[float, float, float, float] | None:
    if not isinstance(block, (list, tuple)) or len(block) < 5:
        return None
    try:
        x0 = float(block[0])
        y0 = float(block[1])
        x1 = float(block[2])
        y1 = float(block[3])
    except Exception:
        return None
    if x1 <= x0 or y1 <= y0:
        return None
    return (x0, y0, x1, y1)


def _block_text(block: Any) -> str:
    if not isinstance(block, (list, tuple)) or len(block) < 5:
        return ""
    return _as_text(block[4])


def _rect_area(rect: tuple[float, float, float, float]) -> float:
    return max(0.0, rect[2] - rect[0]) * max(0.0, rect[3] - rect[1])


def _intersection_area(
    left: tuple[float, float, float, float],
    right: tuple[float, float, float, float],
) -> float:
    x0 = max(left[0], right[0])
    y0 = max(left[1], right[1])
    x1 = min(left[2], right[2])
    y1 = min(left[3], right[3])
    if x1 <= x0 or y1 <= y0:
        return 0.0
    return (x1 - x0) * (y1 - y0)


def _pixmap_near_white_metrics(pixmap: Any) -> dict[str, Any]:
    width = int(getattr(pixmap, "width", 0) or 0)
    height = int(getattr(pixmap, "height", 0) or 0)
    channel_count = int(getattr(pixmap, "n", 0) or 0)
    samples = getattr(pixmap, "samples", b"") or b""
    if width <= 0 or height <= 0 or channel_count < 3 or not samples:
        return {}

    left = width
    top = height
    right = 0
    bottom = 0
    nonwhite_count = 0
    row_stride = width * channel_count
    for y in range(height):
        row_start = y * row_stride
        for x in range(width):
            offset = row_start + x * channel_count
            try:
                red = samples[offset]
                green = samples[offset + 1]
                blue = samples[offset + 2]
            except Exception:
                continue
            if (
                red < _VISUAL_WHITE_THRESHOLD
                or green < _VISUAL_WHITE_THRESHOLD
                or blue < _VISUAL_WHITE_THRESHOLD
            ):
                nonwhite_count += 1
                left = min(left, x)
                top = min(top, y)
                right = max(right, x + 1)
                bottom = max(bottom, y + 1)
    if left >= right or top >= bottom:
        return {
            "rendered_width": width,
            "rendered_height": height,
            "nonwhite_pixel_fraction": 0.0,
        }

    bbox_area_fraction = ((right - left) * (bottom - top)) / max(1, width * height)
    return {
        "rendered_width": width,
        "rendered_height": height,
        "content_bbox": (left, top, right, bottom),
        "nonwhite_pixel_fraction": nonwhite_count / max(1, width * height),
        "content_bbox_area_fraction": bbox_area_fraction,
        "left_margin_fraction": left / max(1, width),
        "top_margin_fraction": top / max(1, height),
        "right_margin_fraction": (width - right) / max(1, width),
        "bottom_margin_fraction": (height - bottom) / max(1, height),
    }


def _rendered_image_metrics(page: Any, rect: Any) -> dict[str, Any]:
    try:
        pixmap = page.get_pixmap(
            matrix=pymupdf.Matrix(2, 2),
            clip=rect,
            alpha=False,
        )
    except Exception:
        return {}
    return _pixmap_near_white_metrics(pixmap)


def _extract_pdf_text_block_diagnostics(
    pdf_path: Path,
) -> dict[int, dict[str, Any]]:
    if pymupdf is None:
        return {}
    try:
        document = pymupdf.open(str(pdf_path))
    except Exception:
        return {}
    diagnostics: dict[int, dict[str, Any]] = {}
    try:
        for page_number, page in enumerate(document, start=1):
            blocks_raw = page.get_text("blocks")
            blocks = _as_list(blocks_raw)
            text_blocks: list[dict[str, Any]] = []
            image_blocks: list[dict[str, Any]] = []
            for block in blocks:
                rect = _rect_from_block(block)
                text = _block_text(block)
                if rect is None or not text:
                    continue
                text_blocks.append(
                    {
                        "rect": rect,
                        "text": text,
                        "area": _rect_area(rect),
                        "line_count": max(
                            1,
                            len([line for line in text.splitlines() if line.strip()]),
                        ),
                        "word_count": len(re.findall(r"\b[\w'-]+\b", text)),
                    }
                )
            page_rect = getattr(page, "rect", None)
            try:
                page_width = float(page_rect.width)
                page_height = float(page_rect.height)
            except Exception:
                page_width = max((row["rect"][2] for row in text_blocks), default=0.0)
                page_height = max((row["rect"][3] for row in text_blocks), default=0.0)
            try:
                for image_info in page.get_images(full=True):
                    xref = int(image_info[0])
                    for image_rect in page.get_image_rects(xref):
                        rect = (
                            float(image_rect.x0),
                            float(image_rect.y0),
                            float(image_rect.x1),
                            float(image_rect.y1),
                        )
                        if _rect_area(rect) <= 0:
                            continue
                        image_blocks.append(
                            {
                                "rect": rect,
                                "area": _rect_area(rect),
                                **_rendered_image_metrics(page, image_rect),
                            }
                        )
            except Exception:
                image_blocks = []
            diagnostics[page_number] = {
                "text_blocks": text_blocks,
                "image_blocks": image_blocks,
                "page_width": page_width,
                "page_height": page_height,
            }
    finally:
        try:
            document.close()
        except Exception:
            pass
    return diagnostics


def _median_float(values: list[float], *, default: float) -> float:
    cleaned = sorted(float(value) for value in values if float(value) > 0)
    if not cleaned:
        return float(default)
    midpoint = len(cleaned) // 2
    if len(cleaned) % 2:
        return cleaned[midpoint]
    return (cleaned[midpoint - 1] + cleaned[midpoint]) / 2.0


def _terminal_page_text_blocks(diagnostics: dict[str, Any]) -> list[dict[str, Any]]:
    page_width = float(diagnostics.get("page_width", 0.0) or 0.0)
    page_height = float(diagnostics.get("page_height", 0.0) or 0.0)
    if page_width <= 0 or page_height <= 0:
        return []
    top_limit = page_height * 0.045
    bottom_limit = page_height * 0.955
    blocks: list[dict[str, Any]] = []
    for row in _as_list(diagnostics.get("text_blocks", [])):
        if not isinstance(row, dict):
            continue
        rect = row.get("rect")
        if not isinstance(rect, (tuple, list)) or len(rect) < 4:
            continue
        text = _as_text(row.get("text", ""))
        if not text or re.fullmatch(r"\s*\d+\s*", text):
            continue
        normalized_rect = tuple(float(value) for value in rect[:4])
        if normalized_rect[3] <= top_limit or normalized_rect[1] >= bottom_limit:
            continue
        if normalized_rect[2] <= 0 or normalized_rect[0] >= page_width:
            continue
        blocks.append({**row, "rect": normalized_rect})
    return blocks


def _column_name(rect: tuple[float, float, float, float], *, page_width: float) -> str:
    midpoint = page_width / 2.0
    return "left" if ((rect[0] + rect[2]) / 2.0) < midpoint else "right"


def _two_column_reading_key(
    row: dict[str, Any],
    *,
    page_width: float,
) -> tuple[int, float]:
    rect = row["rect"]
    column_index = 0 if _column_name(rect, page_width=page_width) == "left" else 1
    return column_index, float(rect[1])


def _backmatter_heading_line_index(text: str) -> int | None:
    nonempty_lines = [
        line.strip() for line in str(text or "").splitlines() if line.strip()
    ]
    for index, line in enumerate(nonempty_lines):
        normalized = unicodedata.normalize("NFKC", line)
        normalized = re.sub(r"^\s*\d+(?:\.\d+)*\s*", "", normalized).strip()
        normalized = normalized.strip("#: ").casefold()
        if re.fullmatch(
            r"(?:references|bibliography|appendix)(?:\s+[a-z0-9ivx.-]+)?",
            normalized,
        ):
            return index
    return None


def _split_main_text_blocks_before_backmatter(
    blocks: list[dict[str, Any]],
    *,
    page_width: float,
) -> tuple[list[dict[str, Any]], bool]:
    boundary_rows: list[
        tuple[tuple[int, float], dict[str, Any], int, float]
    ] = []
    for row in blocks:
        text = _as_text(row.get("text", ""))
        heading_index = _backmatter_heading_line_index(text)
        if heading_index is None:
            continue
        rect = row["rect"]
        nonempty_line_count = max(
            1,
            len([line for line in text.splitlines() if line.strip()]),
        )
        heading_top = float(rect[1]) + (
            (float(rect[3]) - float(rect[1])) * heading_index / nonempty_line_count
        )
        boundary_key = (
            _two_column_reading_key(row, page_width=page_width)[0],
            heading_top,
        )
        boundary_rows.append((boundary_key, row, heading_index, heading_top))
    if not boundary_rows:
        return blocks, False

    boundary_key, boundary_row, heading_index, heading_top = min(
        boundary_rows,
        key=lambda item: item[0],
    )
    main_blocks: list[dict[str, Any]] = []
    for row in blocks:
        row_key = _two_column_reading_key(row, page_width=page_width)
        if row is boundary_row and heading_index > 0:
            prefix_lines = [
                line.strip()
                for line in _as_text(row.get("text", "")).splitlines()
                if line.strip()
            ][:heading_index]
            prefix_text = "\n".join(prefix_lines).strip()
            if prefix_text:
                rect = row["rect"]
                main_blocks.append(
                    {
                        **row,
                        "rect": (
                            float(rect[0]),
                            float(rect[1]),
                            float(rect[2]),
                            heading_top,
                        ),
                        "text": prefix_text,
                        "area": max(
                            0.0,
                            (float(rect[2]) - float(rect[0]))
                            * (heading_top - float(rect[1])),
                        ),
                        "line_count": len(prefix_lines),
                        "word_count": len(re.findall(r"\b[\w'-]+\b", prefix_text)),
                    }
                )
            continue
        if row_key < boundary_key:
            main_blocks.append(row)
    return main_blocks, True


def _main_text_blocks_before_backmatter(
    blocks: list[dict[str, Any]],
    *,
    page_width: float,
) -> list[dict[str, Any]]:
    main_blocks, _ = _split_main_text_blocks_before_backmatter(
        blocks,
        page_width=page_width,
    )
    return main_blocks


def _visual_occupied_points_in_slot(
    *,
    image_blocks: list[Any],
    page_width: float,
    page_height: float,
    slot_x0: float,
    slot_x1: float,
    slot_y0: float,
    slot_y1: float,
) -> float:
    intervals: list[tuple[float, float]] = []
    for row in image_blocks:
        if not isinstance(row, dict):
            continue
        rect = row.get("rect")
        if not isinstance(rect, (tuple, list)) or len(rect) < 4:
            continue
        x0, y0, x1, y1 = (float(value) for value in rect[:4])
        width = max(0.0, x1 - x0)
        height = max(0.0, y1 - y0)
        if width <= 0 or height <= 0:
            continue
        materially_sized = (
            width * height >= page_width * page_height * 0.01
            or (width >= page_width * 0.35 and height >= page_height * 0.04)
        )
        if not materially_sized or x1 <= slot_x0 or x0 >= slot_x1:
            continue
        overlap_top = max(slot_y0, y0)
        overlap_bottom = min(slot_y1, y1)
        if overlap_bottom > overlap_top:
            intervals.append((overlap_top, overlap_bottom))
    if not intervals:
        return 0.0
    intervals.sort()
    occupied = 0.0
    current_top, current_bottom = intervals[0]
    for top, bottom in intervals[1:]:
        if top <= current_bottom:
            current_bottom = max(current_bottom, bottom)
            continue
        occupied += current_bottom - current_top
        current_top, current_bottom = top, bottom
    return occupied + current_bottom - current_top


def _main_text_terminal_geometry(
    *,
    main_page_numbers: list[int],
    block_diagnostics: dict[int, dict[str, Any]],
) -> dict[str, Any]:
    if not main_page_numbers:
        return {}
    target_page = max(main_page_numbers)
    diagnostics = _as_dict(block_diagnostics.get(target_page, {}))
    page_width = float(diagnostics.get("page_width", 0.0) or 0.0)
    page_height = float(diagnostics.get("page_height", 0.0) or 0.0)
    blocks = _terminal_page_text_blocks(diagnostics)
    if page_width <= 0 or page_height <= 0 or not blocks:
        return {}
    blocks = _main_text_blocks_before_backmatter(blocks, page_width=page_width)
    if not blocks:
        return {}

    usable_top = page_height * _MAIN_TEXT_USABLE_TOP_FRACTION
    prior_page_bottoms: list[float] = []
    for page_number in main_page_numbers:
        if page_number == target_page:
            continue
        prior_diagnostics = _as_dict(block_diagnostics.get(page_number, {}))
        prior_blocks = _terminal_page_text_blocks(prior_diagnostics)
        right_bottoms = [
            float(row["rect"][3])
            for row in prior_blocks
            if _column_name(row["rect"], page_width=page_width) == "right"
        ]
        if right_bottoms:
            prior_page_bottoms.append(max(right_bottoms))
    inferred_bottom = (
        max(prior_page_bottoms)
        if prior_page_bottoms
        else page_height * _MAIN_TEXT_USABLE_BOTTOM_FRACTION
    )
    usable_bottom = min(
        page_height * 0.95,
        max(page_height * 0.88, inferred_bottom),
    )
    full_column_height = max(1.0, usable_bottom - usable_top)

    left_blocks = [
        row
        for row in blocks
        if _column_name(row["rect"], page_width=page_width) == "left"
    ]
    right_blocks = [
        row
        for row in blocks
        if _column_name(row["rect"], page_width=page_width) == "right"
    ]
    if right_blocks:
        terminal_column = "right"
        terminal_bottom = max(float(row["rect"][3]) for row in right_blocks)
        raw_remaining_equivalent_points = max(0.0, usable_bottom - terminal_bottom)
        visual_occupied_equivalent_points = _visual_occupied_points_in_slot(
            image_blocks=_as_list(diagnostics.get("image_blocks", [])),
            page_width=page_width,
            page_height=page_height,
            slot_x0=page_width / 2.0,
            slot_x1=page_width,
            slot_y0=terminal_bottom,
            slot_y1=usable_bottom,
        )
    elif left_blocks:
        terminal_column = "left"
        terminal_bottom = max(float(row["rect"][3]) for row in left_blocks)
        raw_remaining_equivalent_points = (
            max(0.0, usable_bottom - terminal_bottom) + full_column_height
        )
        visual_occupied_equivalent_points = _visual_occupied_points_in_slot(
            image_blocks=_as_list(diagnostics.get("image_blocks", [])),
            page_width=page_width,
            page_height=page_height,
            slot_x0=0.0,
            slot_x1=page_width / 2.0,
            slot_y0=terminal_bottom,
            slot_y1=usable_bottom,
        ) + _visual_occupied_points_in_slot(
            image_blocks=_as_list(diagnostics.get("image_blocks", [])),
            page_width=page_width,
            page_height=page_height,
            slot_x0=page_width / 2.0,
            slot_x1=page_width,
            slot_y0=usable_top,
            slot_y1=usable_bottom,
        )
    else:
        return {}
    remaining_equivalent_points = max(
        0.0,
        raw_remaining_equivalent_points - visual_occupied_equivalent_points,
    )

    line_heights: list[float] = []
    words_per_lines: list[float] = []
    for row in blocks:
        rect = row["rect"]
        line_count = max(1, int(row.get("line_count", 0) or 0))
        word_count = max(
            0,
            int(row.get("word_count", 0) or len(re.findall(r"\b[\w'-]+\b", _as_text(row.get("text", ""))))),
        )
        block_height = max(0.0, float(rect[3]) - float(rect[1]))
        if block_height > 0:
            line_heights.append(block_height / line_count)
        if word_count > 0:
            words_per_lines.append(word_count / line_count)
    line_height = min(14.0, max(7.0, _median_float(line_heights, default=9.0)))
    words_per_line = min(14.0, max(5.0, _median_float(words_per_lines, default=9.0)))
    remaining_lines = remaining_equivalent_points / line_height
    tolerance_points = line_height * _MAIN_TEXT_TERMINAL_TOLERANCE_LINES
    estimated_word_delta = max(0, int(round(remaining_lines * words_per_line)))
    return {
        "page_number": target_page,
        "terminal_column": terminal_column,
        "terminal_bottom_points": round(terminal_bottom, 2),
        "usable_bottom_points": round(usable_bottom, 2),
        "raw_remaining_equivalent_points": round(raw_remaining_equivalent_points, 2),
        "visual_occupied_equivalent_points": round(
            visual_occupied_equivalent_points,
            2,
        ),
        "remaining_equivalent_points": round(remaining_equivalent_points, 2),
        "remaining_equivalent_lines": round(remaining_lines, 2),
        "estimated_word_delta": estimated_word_delta,
        "line_height_points": round(line_height, 2),
        "estimated_words_per_line": round(words_per_line, 2),
        "tolerance_points": round(tolerance_points, 2),
        "within_tolerance": remaining_equivalent_points <= tolerance_points,
    }


def _main_text_terminal_density_issues(
    *,
    page_rows: list[dict[str, Any]],
    main_page_numbers: list[int],
    block_diagnostics: dict[int, dict[str, Any]],
    page_budget_record: dict[str, Any],
) -> list[dict[str, Any]]:
    if (
        _as_text(page_budget_record.get("main_text_page_policy", "")) != "exact"
        or not bool(page_budget_record.get("page_budget_satisfied", False))
    ):
        return []
    target = int(page_budget_record.get("main_text_page_target", 0) or 0)
    if target <= 0 or len(main_page_numbers) != target:
        return []
    geometry = _main_text_terminal_geometry(
        main_page_numbers=main_page_numbers,
        block_diagnostics=block_diagnostics,
    )
    if not geometry:
        page_number = max(main_page_numbers)
        return [
            _build_issue(
                issue_id="pdf_review_main_text_terminal_diagnostics_unavailable",
                severity="blocking",
                category="main_text_density",
                title="Exact-page terminal geometry could not be measured.",
                detail=(
                    "The exact main-text page target is satisfied, but the PDF text-block "
                    "geometry needed to verify the final-page endpoint is unavailable. "
                    "Restore PyMuPDF geometry extraction and rerun PDF review."
                ),
                page_rows=page_rows,
                page_numbers=[page_number],
                required_action="restore_pdf_geometry_diagnostics",
            )
        ]
    if bool(geometry.get("within_tolerance", False)):
        return []
    page_number = int(geometry.get("page_number", 0) or 0)
    detail = (
        f"The main text ends on page {page_number} with approximately "
        f"{geometry['remaining_equivalent_lines']} equivalent text lines still unused "
        f"before the target page bottom. Add about {geometry['estimated_word_delta']} "
        "evidence-faithful words across the paper, then recompile and measure again; "
        "do not fill the gap by disproportionately expanding Limitations."
    )
    return [
        _build_issue(
            issue_id="pdf_review_main_text_terminal_underfill",
            severity="blocking",
            category="main_text_density",
            title="The exact-page main text ends too far above the final page bottom.",
            detail=detail,
            page_rows=page_rows,
            page_numbers=[page_number],
            required_action="rebalance_main_text_density",
            diagnostics={"page_fit_geometry": geometry},
        )
    ]


def cleanup_pdf_review_outputs(*, paths: dict[str, Path]) -> None:
    for output_path in (
        Path(paths["pdf_review_verdict_path"]),
        Path(paths["pdf_review_issue_packet_path"]),
    ):
        _cleanup_output(output_path)
        if output_path.exists():
            raise RuntimeError(
                "pdf_review_cleanup_failed_stale_output:" + output_path.name
            )


def build_pdf_review_bundle(*, paths: dict[str, Path]) -> dict[str, Any]:
    required_inputs = [
        ("render_capture_bundle", Path(paths["render_capture_bundle_path"])),
        ("render_manifest", Path(paths["render_manifest_path"])),
        ("page_index", Path(paths["page_index_path"])),
        ("compile_record", Path(paths["compile_record_path"])),
        ("page_budget_record", Path(paths["page_budget_record_path"])),
        ("compiled_pdf", Path(paths["pdf_path"])),
    ]
    missing_inputs = [label for label, path in required_inputs if not path.exists()]
    if missing_inputs:
        raise RuntimeError(
            "pdf_review_missing_required_inputs:" + ",".join(missing_inputs)
        )

    render_capture_bundle_path = Path(paths["render_capture_bundle_path"]).resolve()
    render_manifest_path = Path(paths["render_manifest_path"]).resolve()
    page_index_path = Path(paths["page_index_path"]).resolve()
    compile_record_path = Path(paths["compile_record_path"]).resolve()
    page_budget_record_path = Path(paths["page_budget_record_path"]).resolve()
    pdf_path = Path(paths["pdf_path"]).resolve()
    _render_capture_bundle_payload(render_capture_bundle_path)
    _required_json(
        path=render_manifest_path,
        label="render_manifest",
        expected_schema_version=PAPER_STAGE_V2_RENDER_MANIFEST_SCHEMA_VERSION,
    )
    _required_json(
        path=page_index_path,
        label="page_index",
        expected_schema_version=PAPER_STAGE_V2_PAGE_INDEX_SCHEMA_VERSION,
    )
    _required_json(
        path=compile_record_path,
        label="compile_record",
        expected_schema_version=PAPER_STAGE_V2_COMPILE_RECORD_SCHEMA_VERSION,
    )
    _required_json(
        path=page_budget_record_path,
        label="page_budget_record",
        expected_schema_version=PAPER_STAGE_V2_PAGE_BUDGET_RECORD_SCHEMA_VERSION,
    )

    return {
        "schema_version": PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "subflow_id": "pdf_review",
        "display_name": "PDF review",
        "bundle_path": str(Path(paths["pdf_review_bundle_path"]).resolve()),
        "status_file": str(Path(paths["subflows_path"]).resolve()),
        "implemented": True,
        "input_dependencies": [
            "render_capture_bundle.json",
            "render_manifest.json",
            "page_index.json",
            "paper_stage_v2/compile_record.json",
            "paper_stage_v2/page_budget_record.json",
            "paper.pdf",
        ],
        "expected_outputs": [
            "pdf_review_verdict.json",
            "pdf_review_issue_packet.json",
        ],
        "render_capture_bundle_path": str(render_capture_bundle_path),
        "render_capture_bundle_sha256": _sha256_file(render_capture_bundle_path),
        "render_manifest_path": str(render_manifest_path),
        "render_manifest_sha256": _sha256_file(render_manifest_path),
        "page_index_path": str(page_index_path),
        "page_index_sha256": _sha256_file(page_index_path),
        "compile_record_path": str(compile_record_path),
        "compile_record_sha256": _sha256_file(compile_record_path),
        "page_budget_record_path": str(page_budget_record_path),
        "page_budget_record_sha256": _sha256_file(page_budget_record_path),
        "pdf_path": str(pdf_path),
        "pdf_sha256": _sha256_file(pdf_path),
        "review_verdict_output_path": str(Path(paths["pdf_review_verdict_path"]).resolve()),
        "review_issue_packet_output_path": str(
            Path(paths["pdf_review_issue_packet_path"]).resolve()
        ),
        "visible_input_paths": [
            str(render_capture_bundle_path),
            str(render_manifest_path),
            str(page_index_path),
            str(compile_record_path),
            str(page_budget_record_path),
            str(pdf_path),
        ],
        "visible_output_paths": [
            str(Path(paths["pdf_review_verdict_path"]).resolve()),
            str(Path(paths["pdf_review_issue_packet_path"]).resolve()),
        ],
        "notes": [
            "PDF review consumes render-native artifacts plus compile_record.json and page_budget_record.json to validate promoted visual landing and the exact-page endpoint against the active PDF.",
            "This stage is render-native and does not re-read upstream paper markdown artifacts.",
        ],
    }


def materialize_pdf_review_bundle(*, paths: dict[str, Path]) -> dict[str, Any]:
    bundle_payload = build_pdf_review_bundle(paths=paths)
    atomic_write_json(
        Path(paths["pdf_review_bundle_path"]),
        bundle_payload,
        ensure_ascii=False,
        indent=2,
    )
    return bundle_payload


def _bundle_payload(path: Path) -> dict[str, Any]:
    payload = _required_bundle(path)
    if _as_text(payload.get("subflow_id", "")) != "pdf_review":
        raise RuntimeError(
            "pdf_review_missing_or_invalid_bundle:" + path.name
        )
    return payload


def _render_capture_bundle_payload(path: Path) -> dict[str, Any]:
    payload = _required_bundle(path)
    if _as_text(payload.get("subflow_id", "")) != "render_capture":
        raise RuntimeError("pdf_review_missing_or_invalid_input:render_capture_bundle")
    return payload


def _page_anchor_hints(page_rows: list[dict[str, Any]], page_numbers: list[int]) -> list[dict[str, Any]]:
    wanted = set(page_numbers)
    hints: list[dict[str, Any]] = []
    for row in page_rows:
        page_number = int(row.get("page_number", 0) or 0)
        if page_number not in wanted:
            continue
        anchors = _as_dict(row.get("anchors", {}))
        hints.append(
            {
                "page_number": page_number,
                "classification": _as_text(row.get("classification", "")).lower(),
                "first_nonempty_line": _as_text(anchors.get("first_nonempty_line", "")),
                "section_markers": [
                    _as_text(item)
                    for item in _as_list(anchors.get("section_markers", []))
                    if _as_text(item)
                ],
            }
        )
    return hints


def _page_image_paths(page_rows: list[dict[str, Any]], page_numbers: list[int]) -> list[str]:
    wanted = set(page_numbers)
    image_paths: list[str] = []
    for row in page_rows:
        page_number = int(row.get("page_number", 0) or 0)
        if page_number not in wanted:
            continue
        image_path = _as_text(row.get("image_path", ""))
        if image_path:
            image_paths.append(image_path)
    return image_paths


def _build_issue(
    *,
    issue_id: str,
    severity: str,
    category: str,
    title: str,
    detail: str,
    page_rows: list[dict[str, Any]],
    page_numbers: list[int],
    required_action: str,
    diagnostics: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload = {
        "issue_id": issue_id,
        "severity": severity,
        "category": category,
        "title": title,
        "detail": detail,
        "page_numbers": list(page_numbers),
        "image_paths": _page_image_paths(page_rows, page_numbers),
        "anchor_hints": _page_anchor_hints(page_rows, page_numbers),
        "required_action": required_action,
    }
    if isinstance(diagnostics, dict) and diagnostics:
        payload["diagnostics"] = diagnostics
    return payload


def _normalize_text_for_match(text: str) -> str:
    compact = re.sub(r"\s+", " ", str(text or "").strip()).lower()
    return compact


def _caption_anchor_tokens(text: str) -> list[str]:
    tokens: list[str] = []
    for token in re.findall(r"[a-z0-9]+", _normalize_text_for_match(text)):
        if len(token) < 4 or token in _CAPTION_ANCHOR_STOPWORDS:
            continue
        if token not in tokens:
            tokens.append(token)
    return tokens


def _caption_anchor_matches_page(
    *,
    caption_tokens: list[str],
    page_text: str,
) -> bool:
    if len(caption_tokens) < 3:
        return False
    page_tokens = set(_caption_anchor_tokens(page_text))
    if not page_tokens:
        return False
    matched_count = sum(1 for token in caption_tokens if token in page_tokens)
    required_count = len(caption_tokens) if len(caption_tokens) <= 4 else max(
        3,
        (len(caption_tokens) * 3 + 3) // 4,
    )
    return matched_count >= required_count


def _math_layout_marker_count(text: str) -> int:
    compact = _normalize_text_for_match(text)
    if not compact:
        return 0
    return (
        len(_MATH_LAYOUT_SYMBOL_RE.findall(compact))
        + len(_MATH_LAYOUT_OPERATOR_RE.findall(compact))
        + len(_MATH_LAYOUT_FUNCTION_RE.findall(compact))
    )


def _looks_like_math_layout_fragment(text: str) -> bool:
    raw_text = str(text or "").strip()
    compact = _normalize_text_for_match(raw_text)
    if not compact:
        return False
    marker_count = _math_layout_marker_count(compact)
    if marker_count >= 2:
        return True
    if marker_count >= 1 and ("\n" in raw_text or len(compact) <= 80):
        return True
    return False


def _is_math_layout_overlap_artifact(
    *,
    left_text: str,
    right_text: str,
    left_area: float,
    right_area: float,
) -> bool:
    left_math = _looks_like_math_layout_fragment(left_text)
    right_math = _looks_like_math_layout_fragment(right_text)
    if not left_math and not right_math:
        return False
    if left_math and right_math:
        return True
    smaller_area = max(0.0, min(left_area, right_area))
    larger_area = max(1.0, max(left_area, right_area))
    return smaller_area / larger_area <= 0.25


def _visual_scope(figure_asset: dict[str, Any]) -> str:
    try:
        target_section_id = compile_runtime._figure_asset_target_section(figure_asset)
    except RuntimeError as exc:
        raise RuntimeError(
            "pdf_review_compile_record_visual_contract_invalid:"
            + str(exc).strip()
        ) from exc
    if target_section_id == "appendix":
        return "appendix"
    if target_section_id in _MAIN_SECTION_IDS:
        return "main"
    return ""


def _landing_pages_for_caption(
    *,
    page_texts: list[str],
    caption_text: str,
) -> list[int]:
    wanted = _normalize_text_for_match(caption_text)
    if not wanted or len(wanted) < 12:
        return []
    caption_tokens = _caption_anchor_tokens(caption_text)
    landing_pages: list[int] = []
    for page_number, page_text in enumerate(page_texts, start=1):
        normalized_page_text = _normalize_text_for_match(page_text)
        if wanted in normalized_page_text or _caption_anchor_matches_page(
            caption_tokens=caption_tokens,
            page_text=page_text,
        ):
            landing_pages.append(page_number)
    return landing_pages


def _exact_landing_pages_for_caption(
    *,
    page_texts: list[str],
    caption_text: str,
) -> list[int]:
    wanted = _normalize_text_for_match(caption_text)
    if not wanted or len(wanted) < 12:
        return []
    return [
        page_number
        for page_number, page_text in enumerate(page_texts, start=1)
        if wanted in _normalize_text_for_match(page_text)
    ]


def _section_heading_pattern(section_id: str) -> re.Pattern[str]:
    heading = section_id.replace("_", " ")
    suffix = (
        r"(?:\s+and\s+future\s+work)?"
        if section_id in {"conclusion", "limitations"}
        else r"(?:\s+[A-Z])?"
        if section_id == "appendix"
        else ""
    )
    return re.compile(
        rf"(?im)^\s*(?:\d+(?:\.\d+)*[.)]?\s+)?"
        rf"{re.escape(heading)}{suffix}\s*[:.]?\s*$"
    )


def _first_section_page(page_texts: list[str], section_id: str) -> int:
    pattern = _section_heading_pattern(section_id)
    for page_number, page_text in enumerate(page_texts, start=1):
        if pattern.search(str(page_text or "")):
            return page_number
    return 0


def _caption_text_block_rects(
    *,
    diagnostics: dict[str, Any],
    caption_text: str,
) -> list[tuple[float, float, float, float]]:
    caption_tokens = _caption_anchor_tokens(caption_text)
    exact_caption_rects: list[tuple[float, float, float, float]] = []
    fuzzy_caption_rects: list[tuple[float, float, float, float]] = []
    for row in _as_list(diagnostics.get("text_blocks", [])):
        if not isinstance(row, dict):
            continue
        rect = row.get("rect")
        if not isinstance(rect, (tuple, list)) or len(rect) < 4:
            continue
        text = _as_text(row.get("text", ""))
        normalized_rect = tuple(float(value) for value in rect[:4])
        if _normalize_text_for_match(caption_text) in _normalize_text_for_match(text):
            exact_caption_rects.append(normalized_rect)
        elif _caption_anchor_matches_page(
            caption_tokens=caption_tokens,
            page_text=text,
        ):
            fuzzy_caption_rects.append(normalized_rect)
    return exact_caption_rects or fuzzy_caption_rects


def _section_heading_text_block_rects(
    *,
    diagnostics: dict[str, Any],
    section_id: str,
) -> list[tuple[float, float, float, float]]:
    pattern = _section_heading_pattern(section_id)
    rects: list[tuple[float, float, float, float]] = []
    for row in _as_list(diagnostics.get("text_blocks", [])):
        if not isinstance(row, dict):
            continue
        rect = row.get("rect")
        if not isinstance(rect, (tuple, list)) or len(rect) < 4:
            continue
        if pattern.search(_as_text(row.get("text", ""))):
            rects.append(tuple(float(value) for value in rect[:4]))
    return rects


def _visual_precedes_same_page_section_heading(
    *,
    diagnostics: dict[str, Any],
    caption_text: str,
    section_id: str,
) -> bool:
    caption_rects = _caption_text_block_rects(
        diagnostics=diagnostics,
        caption_text=caption_text,
    )
    heading_rects = _section_heading_text_block_rects(
        diagnostics=diagnostics,
        section_id=section_id,
    )
    if not caption_rects or not heading_rects:
        return False
    return min(rect[1] for rect in caption_rects) < min(
        rect[1] for rect in heading_rects
    )


def _visual_top_fraction(
    *,
    diagnostics: dict[str, Any],
    caption_text: str,
) -> float | None:
    page_height = float(diagnostics.get("page_height", 0.0) or 0.0)
    if page_height <= 0:
        return None
    caption_rects = _caption_text_block_rects(
        diagnostics=diagnostics,
        caption_text=caption_text,
    )
    if not caption_rects:
        return None
    image_rects: list[tuple[float, float, float, float]] = []
    for row in _as_list(diagnostics.get("image_blocks", [])):
        if not isinstance(row, dict):
            continue
        rect = row.get("rect")
        if not isinstance(rect, (tuple, list)) or len(rect) < 4:
            continue
        normalized_rect = tuple(float(value) for value in rect[:4])
        image_rects.append(normalized_rect)

    # Pair each caption with the closest preceding image that overlaps it in X.
    # This prevents an unrelated page-top image from satisfying the target's
    # placement contract on pages containing multiple visuals.
    candidates: list[tuple[float, float]] = []
    for caption_rect in caption_rects:
        caption_left, caption_y0, caption_right, _ = caption_rect
        caption_width = max(1.0, caption_right - caption_left)
        for image_rect in image_rects:
            image_left, image_top, image_right, image_bottom = image_rect
            if image_bottom > caption_y0 + 8:
                continue
            overlap = max(0.0, min(caption_right, image_right) - max(caption_left, image_left))
            image_width = max(1.0, image_right - image_left)
            if overlap / image_width < 0.75 or overlap / caption_width < 0.1:
                continue
            candidates.append((image_bottom, image_top))
    if not candidates:
        return None
    _, top_y = max(candidates)
    return max(0.0, min(1.0, top_y / page_height))


def _frozen_pdf_contract(
    figure_asset: dict[str, Any],
) -> tuple[dict[str, Any], str]:
    invalid_contract_error = "pdf_review_visual_placement_contract_missing_or_invalid"
    placement = _as_dict(figure_asset.get("latex_placement", {}))
    schema_version = _as_text(placement.get("schema_version", ""))
    if schema_version != PAPER_STAGE_V2_VISUAL_PLACEMENT_CONTRACT_SCHEMA_VERSION:
        return {}, invalid_contract_error

    figure_id = _as_text(figure_asset.get("figure_id", ""))
    pdf_contract = _as_dict(placement.get("pdf_contract", {}))
    if figure_id == "main_method_overview":
        expected_page = pdf_contract.get("expected_page")
        top_fraction_max = pdf_contract.get("top_fraction_max")
        expected_page_is_valid = (
            isinstance(expected_page, int)
            and not isinstance(expected_page, bool)
            and expected_page > 0
        )
        top_fraction_is_valid = (
            isinstance(top_fraction_max, (int, float))
            and not isinstance(top_fraction_max, bool)
            and 0 < float(top_fraction_max) <= 1
        )
        if not expected_page_is_valid or not top_fraction_is_valid:
            return {}, invalid_contract_error
    elif figure_id == "main_result_table":
        preceding_sections = pdf_contract.get("must_precede_sections")
        if not isinstance(preceding_sections, list) or any(
            not isinstance(section_id, str) for section_id in preceding_sections
        ):
            return {}, invalid_contract_error
        normalized_sections = [
            _as_text(section_id).lower() for section_id in preceding_sections
        ]
        if (
            not normalized_sections
            or any(not section_id for section_id in normalized_sections)
            or len(normalized_sections) != len(set(normalized_sections))
            or not _MAIN_RESULT_TABLE_REQUIRED_PRECEDING_SECTIONS.issubset(
                normalized_sections
            )
        ):
            return {}, invalid_contract_error
    return pdf_contract, ""


def _visual_placement_issues(
    *,
    page_rows: list[dict[str, Any]],
    page_texts: list[str],
    compile_record: dict[str, Any],
    block_diagnostics: dict[int, dict[str, Any]],
) -> list[dict[str, Any]]:
    frozen_contracts: list[tuple[dict[str, Any], dict[str, Any], str]] = []
    for row in _as_list(compile_record.get("figure_assets", [])):
        if not isinstance(row, dict):
            continue
        figure_id = _as_text(row.get("figure_id", ""))
        pdf_contract, contract_error = _frozen_pdf_contract(row)
        if contract_error:
            placement = _as_dict(row.get("latex_placement", {}))
            if placement or figure_id in _CONTROLLED_PDF_CONTRACT_FIGURE_IDS:
                frozen_contracts.append((row, {}, contract_error))
            continue
        if pdf_contract:
            frozen_contracts.append((row, pdf_contract, ""))
    if not frozen_contracts:
        return []
    if not block_diagnostics:
        return [
            _build_issue(
                issue_id=f"pdf_review_visual_diagnostics_unavailable_{_as_text(row.get('figure_id', ''))}",
                severity="blocking",
                category="visual_placement",
                title="Visual placement diagnostics are unavailable.",
                detail=(
                    f"Placement contract for `{_as_text(row.get('figure_id', ''))}` "
                    "cannot be verified because PDF text/image diagnostics are missing."
                ),
                page_rows=page_rows,
                page_numbers=[],
                required_action="restore_pdf_block_diagnostics",
            )
            for row, pdf_contract, contract_error in frozen_contracts
            if not contract_error
        ] + [
            _build_issue(
                issue_id=f"{contract_error}_{_as_text(row.get('figure_id', ''))}",
                severity="blocking",
                category="visual_placement",
                title="Visual placement contract is missing or invalid.",
                detail=(
                    f"Frozen placement metadata for `{_as_text(row.get('figure_id', ''))}` "
                    "is absent, incomplete, or invalid."
                ),
                page_rows=page_rows,
                page_numbers=[],
                required_action="recompile_visual_placement_contract",
            )
            for row, pdf_contract, contract_error in frozen_contracts
            if contract_error
        ]
    issues: list[dict[str, Any]] = []
    for figure_asset, pdf_contract, contract_error in frozen_contracts:
        if contract_error:
            issues.append(
                _build_issue(
                    issue_id=f"{contract_error}_{_as_text(figure_asset.get('figure_id', ''))}",
                    severity="blocking",
                    category="visual_placement",
                    title="Visual placement contract is missing or invalid.",
                    detail=(
                        f"Frozen placement metadata for `{_as_text(figure_asset.get('figure_id', ''))}` "
                        "is absent, incomplete, or invalid."
                    ),
                    page_rows=page_rows,
                    page_numbers=[],
                    required_action="recompile_visual_placement_contract",
                )
            )
            continue
        figure_id = _as_text(figure_asset.get("figure_id", ""))
        if not figure_id or not pdf_contract:
            continue
        caption_text = _as_text(figure_asset.get("caption_intent", ""))
        landing_pages = _exact_landing_pages_for_caption(
            page_texts=page_texts,
            caption_text=caption_text,
        )
        if not landing_pages:
            expected_page = int(pdf_contract.get("expected_page", 0) or 0)
            issues.append(
                _build_issue(
                    issue_id=f"pdf_review_visual_contract_anchor_missing_{figure_id}",
                    severity="blocking",
                    category="visual_placement",
                    title="A contracted visual could not be located in the rendered PDF.",
                    detail=(
                        f"The caption anchor for visual `{figure_id}` was not detected, "
                        "so its required PDF placement cannot be verified."
                    ),
                    page_rows=page_rows,
                    page_numbers=[expected_page] if expected_page > 0 else [],
                    required_action="restore_visual_caption_and_placement",
                )
            )
            continue
        expected_page = int(pdf_contract.get("expected_page", 0) or 0)
        if expected_page > 0 and expected_page not in landing_pages:
            issues.append(
                _build_issue(
                    issue_id=f"pdf_review_visual_expected_page_mismatch_{figure_id}",
                    severity="blocking",
                    category="visual_placement",
                    title="A promoted visual landed on an unexpected PDF page.",
                    detail=(
                        f"Visual `{figure_id}` landed on page(s) {landing_pages}, "
                        f"but the contract requires page {expected_page}."
                    ),
                    page_rows=page_rows,
                    page_numbers=landing_pages,
                    required_action="move_visual_to_contract_page",
                )
            )
        top_fraction_max = float(pdf_contract.get("top_fraction_max", 0.0) or 0.0)
        if top_fraction_max > 0:
            pages_to_check = [
                page_number
                for page_number in landing_pages
                if expected_page <= 0 or page_number == expected_page
            ]
            top_fractions = [
                top_fraction
                for page_number in pages_to_check
                for top_fraction in [
                    _visual_top_fraction(
                        diagnostics=_as_dict(block_diagnostics.get(page_number, {})),
                        caption_text=caption_text,
                    )
                ]
                if top_fraction is not None
            ]
            if pages_to_check and not top_fractions:
                issues.append(
                    _build_issue(
                        issue_id=f"pdf_review_visual_top_unverifiable_{figure_id}",
                        severity="blocking",
                        category="visual_placement",
                        title="A promoted visual's page-top placement is not measurable.",
                        detail=(
                            f"Visual `{figure_id}` is detectable on the required page, "
                            "but no caption/image bounding box can verify its top offset."
                        ),
                        page_rows=page_rows,
                        page_numbers=pages_to_check,
                        required_action="restore_visual_bbox_detection",
                    )
                )
            elif top_fractions and min(top_fractions) > top_fraction_max:
                issues.append(
                    _build_issue(
                        issue_id=f"pdf_review_visual_not_at_top_{figure_id}",
                        severity="blocking",
                        category="visual_placement",
                        title="A promoted visual is not near the required page top.",
                        detail=(
                            f"Visual `{figure_id}` begins at approximately "
                            f"{min(top_fractions):.3f} of the page height; the "
                            f"contract allows at most {top_fraction_max:.3f}."
                        ),
                        page_rows=page_rows,
                        page_numbers=pages_to_check,
                        required_action="move_visual_to_page_top",
                    )
                )
        required_preceding_sections = [
            _as_text(section_id)
            for section_id in _as_list(pdf_contract.get("must_precede_sections", []))
            if _as_text(section_id)
        ]
        if required_preceding_sections:
            boundary_locations = [
                (page_number, section_id)
                for section_id in required_preceding_sections
                for page_number in [_first_section_page(page_texts, section_id)]
                if page_number > 0
            ]
            first_boundary_page = min(
                (page_number for page_number, _ in boundary_locations),
                default=0,
            )
            first_boundary_sections = [
                section_id
                for page_number, section_id in boundary_locations
                if page_number == first_boundary_page
            ]
            violating_landing_pages = [
                page_number
                for page_number in landing_pages
                if page_number > first_boundary_page
                or (
                    page_number == first_boundary_page
                    and not all(
                        _visual_precedes_same_page_section_heading(
                            diagnostics=_as_dict(
                                block_diagnostics.get(page_number, {})
                            ),
                            caption_text=caption_text,
                            section_id=section_id,
                        )
                        for section_id in first_boundary_sections
                    )
                )
            ]
            if first_boundary_page > 0 and violating_landing_pages:
                issues.append(
                    _build_issue(
                        issue_id=f"pdf_review_visual_after_main_body_boundary_{figure_id}",
                        severity="blocking",
                        category="visual_placement",
                        title="A main visual landed after the main-body boundary.",
                        detail=(
                            f"Visual `{figure_id}` landed on page(s) {landing_pages}, "
                            "but did not precede the first required boundary "
                            f"section(s) on page {first_boundary_page}."
                        ),
                        page_rows=page_rows,
                        page_numbers=violating_landing_pages,
                        required_action="move_visual_before_main_body_boundary",
                    )
                )
    return issues


def _visual_landing_issues(
    *,
    page_rows: list[dict[str, Any]],
    page_texts: list[str],
    compile_record: dict[str, Any],
    main_page_numbers: list[int],
    block_diagnostics: dict[int, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    figure_assets = [
        row
        for row in _as_list(compile_record.get("figure_assets", []))
        if isinstance(row, dict)
    ]
    for figure_asset in figure_assets:
        figure_id = _as_text(figure_asset.get("figure_id", ""))
        caption_text = _as_text(figure_asset.get("caption_intent", ""))
        scope = _visual_scope(figure_asset)
        if not figure_id or not caption_text or not scope:
            continue
        landing_pages = _landing_pages_for_caption(
            page_texts=page_texts,
            caption_text=caption_text,
        )
        if not landing_pages:
            continue
        landed_in_main = any(page_number in main_page_numbers for page_number in landing_pages)
        if scope == "main" and not landed_in_main:
            issues.append(
                _build_issue(
                    issue_id=f"pdf_review_main_visual_landed_outside_main_body_{figure_id}",
                    severity="blocking",
                    category="visual_landing",
                    title="A promoted main visual landed outside the main body pages.",
                    detail=(
                        f"Promoted main visual `{figure_id}` is only detectable on non-main PDF pages."
                    ),
                    page_rows=page_rows,
                    page_numbers=landing_pages,
                    required_action="move_visual_back_to_main_pages",
                )
            )
        if scope == "appendix":
            appendix_leak_pages = [
                page_number for page_number in landing_pages if page_number in main_page_numbers
            ]
            if appendix_leak_pages:
                issues.append(
                    _build_issue(
                        issue_id=f"pdf_review_appendix_visual_landed_in_main_body_{figure_id}",
                        severity="blocking",
                        category="visual_landing",
                        title="An appendix visual landed on main-body PDF pages.",
                        detail=(
                            f"Appendix visual `{figure_id}` is detectable on main-body PDF pages."
                        ),
                        page_rows=page_rows,
                        page_numbers=appendix_leak_pages,
                        required_action="move_visual_back_to_appendix_pages",
                    )
                )
    issues.extend(
        _visual_placement_issues(
            page_rows=page_rows,
            page_texts=page_texts,
            compile_record=compile_record,
            block_diagnostics=block_diagnostics or {},
        )
    )
    return issues


def _pdf_layout_structure_issues(
    *,
    page_rows: list[dict[str, Any]],
    pdf_path: Path,
    main_page_numbers: list[int],
    block_diagnostics: dict[int, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    if not main_page_numbers:
        return []
    block_diagnostics = block_diagnostics or _extract_pdf_text_block_diagnostics(pdf_path)
    if not block_diagnostics:
        return []

    issues: list[dict[str, Any]] = []
    overlap_pages: list[int] = []
    margin_pages: list[int] = []
    edge_overflow_pages: list[int] = []
    visual_whitespace_pages: list[int] = []
    margin_phrases = (
        "figure",
        "table",
        "references",
        "abstract",
        "introduction",
        "method",
        "experiment",
        "conclusion",
        "appendix",
    )
    for page_number in main_page_numbers:
        diagnostics = _as_dict(block_diagnostics.get(page_number, {}))
        text_blocks = [
            row
            for row in _as_list(diagnostics.get("text_blocks", []))
            if isinstance(row, dict)
        ]
        image_blocks = [
            row
            for row in _as_list(diagnostics.get("image_blocks", []))
            if isinstance(row, dict)
        ]
        for left_index, left in enumerate(text_blocks):
            left_rect = left.get("rect")
            if not isinstance(left_rect, tuple):
                continue
            left_area = float(left.get("area", 0.0) or 0.0)
            if left_area <= 0:
                continue
            for right in text_blocks[left_index + 1 :]:
                right_rect = right.get("rect")
                if not isinstance(right_rect, tuple):
                    continue
                right_area = float(right.get("area", 0.0) or 0.0)
                if right_area <= 0:
                    continue
                intersection = _intersection_area(left_rect, right_rect)
                if intersection <= 0:
                    continue
                overlap_ratio = intersection / max(1.0, min(left_area, right_area))
                if _is_math_layout_overlap_artifact(
                    left_text=_as_text(left.get("text", "")),
                    right_text=_as_text(right.get("text", "")),
                    left_area=left_area,
                    right_area=right_area,
                ):
                    continue
                if overlap_ratio >= 0.35:
                    overlap_pages.append(page_number)
                    break
            if page_number in overlap_pages:
                break

        page_height = float(diagnostics.get("page_height", 0.0) or 0.0)
        if page_height <= 0:
            continue
        page_width = float(diagnostics.get("page_width", 0.0) or 0.0)
        header_limit = max(18.0, page_height * _TEXT_EDGE_MARGIN_FRACTION)
        footer_limit = min(page_height - 18.0, page_height * (1.0 - _TEXT_EDGE_MARGIN_FRACTION))
        left_limit = max(18.0, page_width * _TEXT_EDGE_MARGIN_FRACTION) if page_width > 0 else 0.0
        right_limit = (
            min(page_width - 18.0, page_width * (1.0 - _TEXT_EDGE_MARGIN_FRACTION))
            if page_width > 0
            else 0.0
        )
        for block in text_blocks:
            rect = block.get("rect")
            if not isinstance(rect, tuple):
                continue
            text = _normalize_text_for_match(_as_text(block.get("text", "")))
            if not text:
                continue
            if (
                page_width > 0
                and right_limit > left_limit
                and (rect[0] < left_limit or rect[2] > right_limit)
            ):
                edge_overflow_pages.append(page_number)
                break
            if rect[1] < header_limit or rect[3] > footer_limit:
                if any(phrase in text for phrase in margin_phrases):
                    margin_pages.append(page_number)
                    break

        for image_block in image_blocks:
            rect = image_block.get("rect")
            if not isinstance(rect, tuple) or page_width <= 0 or page_height <= 0:
                continue
            rect_width = max(0.0, rect[2] - rect[0])
            rect_height = max(0.0, rect[3] - rect[1])
            if rect_width < page_width * _MAIN_VISUAL_MIN_PAGE_WIDTH_FRACTION:
                continue
            if rect_height < page_height * _MAIN_VISUAL_MIN_PAGE_HEIGHT_FRACTION:
                continue
            vertical_margin_fraction = max(
                float(image_block.get("top_margin_fraction", 0.0) or 0.0),
                float(image_block.get("bottom_margin_fraction", 0.0) or 0.0),
            )
            horizontal_margin_fraction = max(
                float(image_block.get("left_margin_fraction", 0.0) or 0.0),
                float(image_block.get("right_margin_fraction", 0.0) or 0.0),
            )
            bbox_area_fraction = float(
                image_block.get("content_bbox_area_fraction", 1.0) or 1.0
            )
            large_content_bbox_with_single_edge_margin = (
                vertical_margin_fraction
                >= _MAIN_VISUAL_MAX_SINGLE_EDGE_VERTICAL_WHITE_MARGIN_FRACTION
                and bbox_area_fraction
                <= _MAIN_VISUAL_MAX_SINGLE_EDGE_CONTENT_BBOX_AREA_FRACTION
            )
            if (
                (
                    (
                        vertical_margin_fraction
                        >= _MAIN_VISUAL_MAX_VERTICAL_WHITE_MARGIN_FRACTION
                        or horizontal_margin_fraction
                        >= _MAIN_VISUAL_MAX_HORIZONTAL_WHITE_MARGIN_FRACTION
                    )
                    and bbox_area_fraction
                    <= _MAIN_VISUAL_MAX_CONTENT_BBOX_AREA_FRACTION
                )
                or large_content_bbox_with_single_edge_margin
            ):
                visual_whitespace_pages.append(page_number)
                break

    overlap_pages = sorted(set(overlap_pages))
    if overlap_pages:
        issues.append(
            _build_issue(
                issue_id="pdf_review_main_text_block_overlap",
                severity="blocking",
                category="layout_overlap",
                title="Main-body PDF text blocks overlap.",
                detail=(
                    "PyMuPDF text-block extraction found overlapping text boxes on "
                    "main-body pages, which indicates possible visual overlap or "
                    "caption/body collision in the rendered PDF."
                ),
                page_rows=page_rows,
                page_numbers=overlap_pages,
                required_action="repair_pdf_layout_overlap",
            )
        )

    edge_overflow_pages = sorted(set(edge_overflow_pages))
    if edge_overflow_pages:
        issues.append(
            _build_issue(
                issue_id="pdf_review_main_content_exceeds_page_text_bounds",
                severity="blocking",
                category="layout_overflow",
                title="Main-body PDF content exceeds the page text bounds.",
                detail=(
                    "PyMuPDF text-block extraction found main-body text blocks "
                    "entering the reserved left or right page margin, which "
                    "indicates a table, caption, or paragraph may be clipped."
                ),
                page_rows=page_rows,
                page_numbers=edge_overflow_pages,
                required_action="repair_pdf_content_width_overflow",
            )
        )

    visual_whitespace_pages = sorted(set(visual_whitespace_pages))
    if visual_whitespace_pages:
        issues.append(
            _build_issue(
                issue_id="pdf_review_main_visual_excess_whitespace",
                severity="blocking",
                category="visual_layout",
                title="A main-body visual contains excessive unused whitespace.",
                detail=(
                    "Rendered PDF image analysis found a wide main-body visual "
                    "whose visible content occupies too little of its image box. "
                    "The visual should be cropped or re-laid out before publish."
                ),
                page_rows=page_rows,
                page_numbers=visual_whitespace_pages,
                required_action="trim_main_visual_whitespace",
            )
        )

    margin_pages = sorted(set(margin_pages))
    if margin_pages:
        issues.append(
            _build_issue(
                issue_id="pdf_review_main_content_in_header_footer_region",
                severity="blocking",
                category="header_footer_layout",
                title="Main-body content appears in the header or footer region.",
                detail=(
                    "Main-body pages contain figure/table/section text blocks in the "
                    "reserved page-margin region, which may overlap the AAAI header "
                    "or footer area."
                ),
                page_rows=page_rows,
                page_numbers=margin_pages,
                required_action="repair_header_footer_overlap",
            )
        )
    return issues


def _load_inputs(bundle: dict[str, Any], *, paths: dict[str, Path]) -> dict[str, Any]:
    bundle_path = Path(_as_text(bundle.get("bundle_path", "")))
    render_capture_bundle_path = Path(
        _as_text(bundle.get("render_capture_bundle_path", ""))
    )
    render_manifest_path = Path(_as_text(bundle.get("render_manifest_path", "")))
    page_index_path = Path(_as_text(bundle.get("page_index_path", "")))
    compile_record_path = Path(_as_text(bundle.get("compile_record_path", "")))
    page_budget_record_path = Path(_as_text(bundle.get("page_budget_record_path", "")))
    pdf_path = Path(_as_text(bundle.get("pdf_path", "")))
    verdict_output_path = Path(_as_text(bundle.get("review_verdict_output_path", "")))
    issue_packet_output_path = Path(
        _as_text(bundle.get("review_issue_packet_output_path", ""))
    )
    canonical_page_images_dir = Path(paths["render_page_images_dir"])

    _require_canonical_path(
        actual_path=bundle_path,
        expected_path=Path(paths["pdf_review_bundle_path"]),
        error_code="pdf_review_bundle_path_mismatch",
    )
    _require_canonical_path(
        actual_path=render_capture_bundle_path,
        expected_path=Path(paths["render_capture_bundle_path"]),
        error_code="pdf_review_bundle_render_capture_bundle_path_mismatch",
    )
    _require_canonical_path(
        actual_path=render_manifest_path,
        expected_path=Path(paths["render_manifest_path"]),
        error_code="pdf_review_bundle_render_manifest_path_mismatch",
    )
    _require_canonical_path(
        actual_path=page_index_path,
        expected_path=Path(paths["page_index_path"]),
        error_code="pdf_review_bundle_page_index_path_mismatch",
    )
    _require_canonical_path(
        actual_path=compile_record_path,
        expected_path=Path(paths["compile_record_path"]),
        error_code="pdf_review_bundle_compile_record_path_mismatch",
    )
    _require_canonical_path(
        actual_path=page_budget_record_path,
        expected_path=Path(paths["page_budget_record_path"]),
        error_code="pdf_review_bundle_page_budget_record_path_mismatch",
    )
    _require_canonical_path(
        actual_path=pdf_path,
        expected_path=Path(paths["pdf_path"]),
        error_code="pdf_review_bundle_pdf_path_mismatch",
    )
    _require_canonical_path(
        actual_path=verdict_output_path,
        expected_path=Path(paths["pdf_review_verdict_path"]),
        error_code="pdf_review_bundle_review_verdict_output_path_mismatch",
    )
    _require_canonical_path(
        actual_path=issue_packet_output_path,
        expected_path=Path(paths["pdf_review_issue_packet_path"]),
        error_code="pdf_review_bundle_review_issue_packet_output_path_mismatch",
    )

    current_render_capture_bundle_sha256 = _sha256_file(render_capture_bundle_path)
    current_render_manifest_sha256 = _sha256_file(render_manifest_path)
    current_page_index_sha256 = _sha256_file(page_index_path)
    current_compile_record_sha256 = _sha256_file(compile_record_path)
    current_page_budget_record_sha256 = _sha256_file(page_budget_record_path)
    current_pdf_sha256 = _sha256_file(pdf_path)
    if not current_render_capture_bundle_sha256:
        raise RuntimeError("pdf_review_missing_or_invalid_input:render_capture_bundle")
    if not current_render_manifest_sha256:
        raise RuntimeError("pdf_review_missing_or_invalid_input:render_manifest")
    if not current_page_index_sha256:
        raise RuntimeError("pdf_review_missing_or_invalid_input:page_index")
    if not current_compile_record_sha256:
        raise RuntimeError("pdf_review_missing_or_invalid_input:compile_record")
    if not current_page_budget_record_sha256:
        raise RuntimeError("pdf_review_missing_or_invalid_input:page_budget_record")
    if not current_pdf_sha256:
        raise RuntimeError("pdf_review_missing_or_invalid_input:compiled_pdf")
    if current_render_capture_bundle_sha256 != _as_text(
        bundle.get("render_capture_bundle_sha256", "")
    ):
        raise RuntimeError("pdf_review_bundle_render_capture_bundle_sha_mismatch")
    if current_render_manifest_sha256 != _as_text(bundle.get("render_manifest_sha256", "")):
        raise RuntimeError("pdf_review_bundle_render_manifest_sha_mismatch")
    if current_page_index_sha256 != _as_text(bundle.get("page_index_sha256", "")):
        raise RuntimeError("pdf_review_bundle_page_index_sha_mismatch")
    if current_compile_record_sha256 != _as_text(
        bundle.get("compile_record_sha256", "")
    ):
        raise RuntimeError("pdf_review_bundle_compile_record_sha_mismatch")
    if current_page_budget_record_sha256 != _as_text(
        bundle.get("page_budget_record_sha256", "")
    ):
        raise RuntimeError("pdf_review_bundle_page_budget_record_sha_mismatch")
    if current_pdf_sha256 != _as_text(bundle.get("pdf_sha256", "")):
        raise RuntimeError("pdf_review_bundle_pdf_sha_mismatch")

    render_capture_bundle = _render_capture_bundle_payload(render_capture_bundle_path)
    render_page_budget_record_path = Path(
        _as_text(render_capture_bundle.get("page_budget_record_path", ""))
    )
    _require_canonical_path(
        actual_path=render_page_budget_record_path,
        expected_path=page_budget_record_path,
        error_code="pdf_review_render_capture_bundle_page_budget_record_path_mismatch",
    )
    if current_page_budget_record_sha256 != _as_text(
        render_capture_bundle.get("page_budget_record_sha256", "")
    ):
        raise RuntimeError("pdf_review_render_capture_bundle_page_budget_record_sha_mismatch")
    page_budget_record = _required_json(
        path=page_budget_record_path,
        label="page_budget_record",
        expected_schema_version=PAPER_STAGE_V2_PAGE_BUDGET_RECORD_SCHEMA_VERSION,
    )
    render_manifest = _required_json(
        path=render_manifest_path,
        label="render_manifest",
        expected_schema_version=PAPER_STAGE_V2_RENDER_MANIFEST_SCHEMA_VERSION,
    )
    page_index = _required_json(
        path=page_index_path,
        label="page_index",
        expected_schema_version=PAPER_STAGE_V2_PAGE_INDEX_SCHEMA_VERSION,
    )
    compile_record = _required_json(
        path=compile_record_path,
        label="compile_record",
        expected_schema_version=PAPER_STAGE_V2_COMPILE_RECORD_SCHEMA_VERSION,
    )

    _require_canonical_path(
        actual_path=Path(_as_text(render_capture_bundle.get("bundle_path", ""))),
        expected_path=render_capture_bundle_path,
        error_code="pdf_review_render_capture_bundle_declared_path_mismatch",
    )
    _require_canonical_path(
        actual_path=Path(
            _as_text(render_capture_bundle.get("render_manifest_output_path", ""))
        ),
        expected_path=render_manifest_path,
        error_code="pdf_review_render_capture_bundle_render_manifest_output_path_mismatch",
    )
    _require_canonical_path(
        actual_path=Path(_as_text(render_capture_bundle.get("page_index_output_path", ""))),
        expected_path=page_index_path,
        error_code="pdf_review_render_capture_bundle_page_index_output_path_mismatch",
    )
    _require_canonical_path(
        actual_path=Path(_as_text(render_capture_bundle.get("pdf_path", ""))),
        expected_path=pdf_path,
        error_code="pdf_review_render_capture_bundle_pdf_path_mismatch",
    )
    _require_canonical_path(
        actual_path=Path(_as_text(render_capture_bundle.get("page_images_dir", ""))),
        expected_path=canonical_page_images_dir,
        error_code="pdf_review_render_capture_bundle_page_images_dir_mismatch",
    )
    if _as_text(render_capture_bundle.get("pdf_sha256", "")) != current_pdf_sha256:
        raise RuntimeError("pdf_review_render_capture_bundle_pdf_sha_mismatch")

    _require_canonical_path(
        actual_path=Path(_as_text(render_manifest.get("render_capture_bundle_path", ""))),
        expected_path=render_capture_bundle_path,
        error_code="pdf_review_render_manifest_render_capture_bundle_path_mismatch",
    )
    if _as_text(render_manifest.get("render_capture_bundle_sha256", "")) != (
        current_render_capture_bundle_sha256
    ):
        raise RuntimeError("pdf_review_render_manifest_render_capture_bundle_sha_mismatch")
    _require_canonical_path(
        actual_path=Path(_as_text(render_manifest.get("page_index_path", ""))),
        expected_path=page_index_path,
        error_code="pdf_review_render_manifest_page_index_path_mismatch",
    )
    if _as_text(render_manifest.get("page_index_sha256", "")) != current_page_index_sha256:
        raise RuntimeError("pdf_review_render_manifest_page_index_sha_mismatch")
    _require_canonical_path(
        actual_path=Path(_as_text(render_manifest.get("pdf_path", ""))),
        expected_path=pdf_path,
        error_code="pdf_review_render_manifest_pdf_path_mismatch",
    )
    if _as_text(render_manifest.get("pdf_sha256", "")) != current_pdf_sha256:
        raise RuntimeError("pdf_review_render_manifest_pdf_sha_mismatch")
    _require_canonical_path(
        actual_path=Path(_as_text(render_manifest.get("page_images_dir", ""))),
        expected_path=canonical_page_images_dir,
        error_code="pdf_review_render_manifest_page_images_dir_mismatch",
    )

    _require_canonical_path(
        actual_path=Path(_as_text(page_index.get("pdf_path", ""))),
        expected_path=pdf_path,
        error_code="pdf_review_page_index_pdf_path_mismatch",
    )
    _require_canonical_path(
        actual_path=Path(_as_text(compile_record.get("pdf_output_path", ""))),
        expected_path=pdf_path,
        error_code="pdf_review_compile_record_pdf_path_mismatch",
    )

    page_count = int(page_index.get("page_count", 0) or 0)
    if page_count <= 0:
        raise RuntimeError("pdf_review_page_index_page_count_invalid")
    render_manifest_page_count = int(render_manifest.get("page_count", 0) or 0)
    if render_manifest_page_count != page_count:
        raise RuntimeError("pdf_review_render_manifest_page_count_mismatch")
    pdf_page_count = _read_pdf_page_count(pdf_path)
    if pdf_page_count > 0 and pdf_page_count != page_count:
        raise RuntimeError("pdf_review_pdf_page_count_mismatch")

    raw_page_rows = _as_list(page_index.get("pages", []))
    if len(raw_page_rows) != page_count:
        raise RuntimeError("pdf_review_page_index_page_rows_mismatch")
    if any(not isinstance(row, dict) for row in raw_page_rows):
        raise RuntimeError("pdf_review_page_index_invalid_page_row_type")
    page_rows = [row for row in raw_page_rows if isinstance(row, dict)]

    seen_page_numbers: set[int] = set()
    nonempty_image_paths: list[str] = []
    for row in page_rows:
        page_number = int(row.get("page_number", 0) or 0)
        if page_number <= 0 or page_number > page_count:
            raise RuntimeError("pdf_review_page_index_page_number_out_of_range")
        if page_number in seen_page_numbers:
            raise RuntimeError("pdf_review_page_index_duplicate_page_number")
        seen_page_numbers.add(page_number)

        classification = _as_text(row.get("classification", "")).lower()
        if classification not in _ALLOWED_CLASSIFICATIONS:
            raise RuntimeError("pdf_review_page_index_invalid_classification")

        anchors = row.get("anchors", {})
        if anchors and not isinstance(anchors, dict):
            raise RuntimeError("pdf_review_page_index_invalid_anchors")

        image_path = _as_text(row.get("image_path", ""))
        if image_path:
            image_file = Path(image_path)
            if not image_file.exists():
                raise RuntimeError("pdf_review_page_index_image_path_missing_on_disk")
            if not _path_is_within(
                candidate=image_file,
                expected_parent=canonical_page_images_dir,
            ):
                raise RuntimeError("pdf_review_page_index_image_path_outside_render_dir")
            current_image_sha256 = _sha256_file(image_file)
            if not current_image_sha256:
                raise RuntimeError("pdf_review_page_index_image_path_missing_on_disk")
            if current_image_sha256 != _as_text(row.get("image_sha256", "")):
                raise RuntimeError("pdf_review_page_index_image_sha_mismatch")
            nonempty_image_paths.append(str(image_file))

    page_image_count = int(page_index.get("page_image_count", 0) or 0)
    if page_image_count != len(nonempty_image_paths):
        raise RuntimeError("pdf_review_page_index_page_image_count_mismatch")
    if int(render_manifest.get("page_image_count", 0) or 0) != page_image_count:
        raise RuntimeError("pdf_review_render_manifest_page_image_count_mismatch")
    if _as_text(render_manifest.get("capture_quality", "")) != _as_text(
        page_index.get("capture_quality", "")
    ):
        raise RuntimeError("pdf_review_render_manifest_capture_quality_mismatch")

    if int(render_manifest.get("main_page_count_estimate", 0) or 0) != int(
        page_index.get("main_page_count_estimate", 0) or 0
    ):
        raise RuntimeError("pdf_review_render_manifest_main_page_count_mismatch")
    if int(render_manifest.get("appendix_page_count_estimate", 0) or 0) != int(
        page_index.get("appendix_page_count_estimate", 0) or 0
    ):
        raise RuntimeError("pdf_review_render_manifest_appendix_page_count_mismatch")

    render_manifest_warnings = _dedupe_preserve_order(
        [_as_text(item) for item in _as_list(render_manifest.get("warnings", []))]
    )
    page_index_warnings = _dedupe_preserve_order(
        [_as_text(item) for item in _as_list(page_index.get("warnings", []))]
    )
    if render_manifest_warnings != page_index_warnings:
        raise RuntimeError("pdf_review_render_manifest_warnings_mismatch")

    return {
        "bundle_path": bundle_path,
        "render_capture_bundle_path": render_capture_bundle_path,
        "render_capture_bundle_sha256": current_render_capture_bundle_sha256,
        "render_manifest_path": render_manifest_path,
        "render_manifest_sha256": current_render_manifest_sha256,
        "render_manifest": render_manifest,
        "page_index_path": page_index_path,
        "page_index_sha256": current_page_index_sha256,
        "page_index": page_index,
        "compile_record_path": compile_record_path,
        "compile_record_sha256": current_compile_record_sha256,
        "compile_record": compile_record,
        "page_budget_record_path": page_budget_record_path,
        "page_budget_record_sha256": current_page_budget_record_sha256,
        "page_budget_record": page_budget_record,
        "pdf_path": pdf_path,
        "pdf_sha256": current_pdf_sha256,
        "page_count": page_count,
        "page_rows": page_rows,
        "page_images_dir": canonical_page_images_dir,
        "warnings": render_manifest_warnings,
        "verdict_output_path": verdict_output_path,
        "issue_packet_output_path": issue_packet_output_path,
    }


def run_pdf_review(*, paths: dict[str, Path]) -> dict[str, Any]:
    cleanup_pdf_review_outputs(paths=paths)
    bundle = _bundle_payload(Path(paths["pdf_review_bundle_path"]))
    loaded = _load_inputs(bundle, paths=paths)

    page_rows = loaded["page_rows"]
    page_texts = _extract_pdf_page_texts(loaded["pdf_path"])
    main_page_numbers = [
        int(row.get("page_number", 0) or 0)
        for row in page_rows
        if _as_text(row.get("classification", "")).lower() == "main"
    ]
    appendix_page_numbers = [
        int(row.get("page_number", 0) or 0)
        for row in page_rows
        if _as_text(row.get("classification", "")).lower() == "appendix"
    ]
    unknown_page_numbers = [
        int(row.get("page_number", 0) or 0)
        for row in page_rows
        if _as_text(row.get("classification", "")).lower() == "unknown"
    ]
    missing_image_pages = [
        int(row.get("page_number", 0) or 0)
        for row in page_rows
        if not _as_text(row.get("image_path", ""))
    ]
    page_image_count = int(loaded["page_index"].get("page_image_count", 0) or 0)
    capture_quality = _as_text(loaded["page_index"].get("capture_quality", ""))
    warnings = list(loaded["warnings"])
    block_diagnostics = _extract_pdf_text_block_diagnostics(loaded["pdf_path"])

    issues: list[dict[str, Any]] = []
    if page_image_count <= 0:
        issues.append(
            _build_issue(
                issue_id="pdf_review_zero_page_images",
                severity="blocking",
                category="capture_coverage",
                title="No page images were captured for the rendered PDF.",
                detail=(
                    "Render capture completed without any page images, so the PDF "
                    "cannot be reviewed visually at page granularity."
                ),
                page_rows=page_rows,
                page_numbers=list(range(1, loaded["page_count"] + 1)),
                required_action="rerun_render_capture",
            )
        )

    missing_main_pages = [
        page_number for page_number in missing_image_pages if page_number in main_page_numbers
    ]
    if missing_main_pages:
        issues.append(
            _build_issue(
                issue_id="pdf_review_missing_main_page_images",
                severity="blocking",
                category="capture_coverage",
                title="One or more main-body pages are missing captured page images.",
                detail=(
                    "The render-native review boundary marks these pages as main-body "
                    "content, but their page images are missing."
                ),
                page_rows=page_rows,
                page_numbers=missing_main_pages,
                required_action="restore_main_page_images",
            )
        )

    imaged_main_pages = [
        int(row.get("page_number", 0) or 0)
        for row in page_rows
        if (
            _as_text(row.get("classification", "")).lower() == "main"
            and _as_text(row.get("image_path", ""))
        )
    ]
    if main_page_numbers and not imaged_main_pages:
        issues.append(
            _build_issue(
                issue_id="pdf_review_main_body_review_coverage_incomplete",
                severity="blocking",
                category="capture_coverage",
                title="Rendered review coverage is too incomplete for the main body.",
                detail=(
                    "The page index identifies main-body pages, but none of them "
                    "retain captured page images for visual review."
                ),
                page_rows=page_rows,
                page_numbers=main_page_numbers,
                required_action="rerun_render_capture",
            )
        )
    if loaded["page_count"] > 0 and not main_page_numbers:
        issues.append(
            _build_issue(
                issue_id="pdf_review_main_body_boundary_missing",
                severity="blocking",
                category="capture_coverage",
                title="No pages were classified as main-body reviewable content.",
                detail=(
                    "The render-native page index does not expose any main-body pages, "
                    "so main-body PDF review coverage cannot be established."
                ),
                page_rows=page_rows,
                page_numbers=list(range(1, loaded["page_count"] + 1)),
                required_action="rerun_render_capture",
            )
        )

    issues.extend(
        _visual_landing_issues(
            page_rows=page_rows,
            page_texts=page_texts,
            compile_record=loaded["compile_record"],
            main_page_numbers=main_page_numbers,
            block_diagnostics=block_diagnostics,
        )
    )
    issues.extend(
        _pdf_layout_structure_issues(
            page_rows=page_rows,
            pdf_path=loaded["pdf_path"],
            main_page_numbers=main_page_numbers,
            block_diagnostics=block_diagnostics,
        )
    )
    issues.extend(
        _main_text_terminal_density_issues(
            page_rows=page_rows,
            main_page_numbers=main_page_numbers,
            block_diagnostics=block_diagnostics,
            page_budget_record=loaded["page_budget_record"],
        )
    )

    blocking_issue_ids = [
        _as_text(issue.get("issue_id", ""))
        for issue in issues
        if _as_text(issue.get("severity", "")) == "blocking"
    ]

    non_main_missing_pages = [
        page_number
        for page_number in missing_image_pages
        if page_number not in main_page_numbers
    ]
    if capture_quality == "degraded" and non_main_missing_pages and not blocking_issue_ids:
        issues.append(
            _build_issue(
                issue_id="pdf_review_degraded_nonmain_capture",
                severity="advisory",
                category="render_warning",
                title="Render capture degraded outside the main body.",
                detail=(
                    "Some appendix or unknown pages are missing page images, but the "
                    "main-body review coverage remains intact."
                ),
                page_rows=page_rows,
                page_numbers=non_main_missing_pages,
                required_action="inspect_render_warnings",
            )
        )

    if warnings and not blocking_issue_ids:
        issues.append(
            _build_issue(
                issue_id="pdf_review_nonblocking_render_warnings",
                severity="advisory",
                category="render_warning",
                title="Render capture emitted non-blocking warnings.",
                detail="; ".join(warnings),
                page_rows=page_rows,
                page_numbers=sorted(set(non_main_missing_pages or unknown_page_numbers)),
                required_action="inspect_render_warnings",
            )
        )

    references_start_page_estimate = int(
        loaded["page_index"].get("references_start_page_estimate", 0) or 0
    )
    appendix_start_page_estimate = int(
        loaded["page_index"].get("appendix_start_page_estimate", 0) or 0
    )
    if unknown_page_numbers or (
        loaded["page_count"] > 1
        and references_start_page_estimate <= 0
        and appendix_start_page_estimate <= 0
    ):
        issues.append(
            _build_issue(
                issue_id="pdf_review_boundary_estimation_weak",
                severity="advisory",
                category="boundary_estimation",
                title="Main/appendix/reference boundary estimation is weak.",
                detail=(
                    "The render-native boundary hints are incomplete or ambiguous on "
                    "some pages. Keep these hints as reviewer aids rather than hard "
                    "layout gates."
                ),
                page_rows=page_rows,
                page_numbers=unknown_page_numbers or list(range(1, loaded["page_count"] + 1)),
                required_action="manual_pdf_review",
            )
        )

    issues = [
        issue
        for issue in issues
        if _as_text(issue.get("issue_id", ""))
    ]
    issues_by_id: dict[str, dict[str, Any]] = {}
    for issue in issues:
        issue_id = _as_text(issue.get("issue_id", ""))
        if issue_id and issue_id not in issues_by_id:
            issues_by_id[issue_id] = issue
    issues = list(issues_by_id.values())

    blocking_issue_ids = [
        _as_text(issue.get("issue_id", ""))
        for issue in issues
        if _as_text(issue.get("severity", "")) == "blocking"
    ]
    review_verdict = "revise" if blocking_issue_ids else "pass"
    issue_count = len(issues)
    blocking_issue_count = len(blocking_issue_ids)
    summary = (
        "Pass. Render-native PDF review completed on canonical V2 artifacts."
        if review_verdict == "pass"
        else "Revise. Render-native PDF review found blocking issues on the canonical V2 artifacts."
    )

    issue_packet_payload = {
        "schema_version": PAPER_STAGE_V2_PDF_REVIEW_ISSUE_PACKET_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "review_verdict": review_verdict,
        "summary": summary,
        "issue_count": issue_count,
        "blocking_issue_count": blocking_issue_count,
        "blocking_issue_ids": blocking_issue_ids,
        "render_capture_bundle_path": str(loaded["render_capture_bundle_path"]),
        "render_capture_bundle_sha256": loaded["render_capture_bundle_sha256"],
        "render_manifest_path": str(loaded["render_manifest_path"]),
        "render_manifest_sha256": loaded["render_manifest_sha256"],
        "page_index_path": str(loaded["page_index_path"]),
        "page_index_sha256": loaded["page_index_sha256"],
        "compile_record_path": str(loaded["compile_record_path"]),
        "compile_record_sha256": loaded["compile_record_sha256"],
        "page_budget_record_path": str(loaded["page_budget_record_path"]),
        "page_budget_record_sha256": loaded["page_budget_record_sha256"],
        "pdf_path": str(loaded["pdf_path"]),
        "pdf_sha256": loaded["pdf_sha256"],
        "issues": issues,
        "review_scope_summary": {
            "page_count": loaded["page_count"],
            "page_image_count": page_image_count,
            "main_page_numbers": main_page_numbers,
            "appendix_page_numbers": appendix_page_numbers,
            "unknown_page_numbers": unknown_page_numbers,
            "missing_image_pages": missing_image_pages,
            "capture_quality": capture_quality,
            "warnings": warnings,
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
        "schema_version": PAPER_STAGE_V2_PDF_REVIEW_VERDICT_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "review_verdict": review_verdict,
        "summary": summary,
        "issue_count": issue_count,
        "blocking_issue_count": blocking_issue_count,
        "blocking_issue_ids": blocking_issue_ids,
        "render_capture_bundle_path": str(loaded["render_capture_bundle_path"]),
        "render_capture_bundle_sha256": loaded["render_capture_bundle_sha256"],
        "render_manifest_path": str(loaded["render_manifest_path"]),
        "render_manifest_sha256": loaded["render_manifest_sha256"],
        "page_index_path": str(loaded["page_index_path"]),
        "page_index_sha256": loaded["page_index_sha256"],
        "compile_record_path": str(loaded["compile_record_path"]),
        "compile_record_sha256": loaded["compile_record_sha256"],
        "page_budget_record_path": str(loaded["page_budget_record_path"]),
        "page_budget_record_sha256": loaded["page_budget_record_sha256"],
        "pdf_path": str(loaded["pdf_path"]),
        "pdf_sha256": loaded["pdf_sha256"],
        "issue_packet_path": str(loaded["issue_packet_output_path"]),
        "capture_quality": capture_quality,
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
    completion_contract_satisfied = (
        loaded["verdict_output_path"].exists()
        and loaded["issue_packet_output_path"].exists()
    )
    return {
        "bundle_payload": bundle,
        "review_verdict": review_verdict,
        "review_verdict_path": str(loaded["verdict_output_path"]),
        "review_issue_packet_path": str(loaded["issue_packet_output_path"]),
        "issue_count": issue_count,
        "blocking_issue_count": blocking_issue_count,
        "capture_quality": capture_quality,
        "output_files": output_files,
        "completion_contract_satisfied": completion_contract_satisfied,
    }
