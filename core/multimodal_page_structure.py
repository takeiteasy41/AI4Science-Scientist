from __future__ import annotations

import re
from typing import Any


_HSPACE = r"[^\S\r\n]*"
APPENDIX_PAGE_START_RE = re.compile(rf"^{_HSPACE}Appendix{_HSPACE}$", re.IGNORECASE)
APPENDIX_TEXT_START_RE = re.compile(
    rf"^{_HSPACE}(?:appendix|a{_HSPACE}(?:additional|supplementary|experimental|implementation|dataset|proof|ablation|extended|extra|reproducibility|appendix)|additional experimental details){_HSPACE}$",
    re.IGNORECASE,
)
APPENDIX_SUMMARY_SECTION_RE = re.compile(
    rf"^{_HSPACE}A{_HSPACE}(?:additional|supplementary|experimental|implementation|dataset|proof|ablation|extended|extra|reproducibility|appendix){_HSPACE}$",
    re.IGNORECASE,
)
LIMITATIONS_PAGE_START_RE = re.compile(
    rf"^{_HSPACE}(?:\d+(?:\.\d+)*{_HSPACE})?Limitations{_HSPACE}$",
    re.IGNORECASE,
)
LIMITATIONS_TEXT_START_RE = re.compile(
    rf"(?:^|\n){_HSPACE}(?:\d+(?:\.\d+)*{_HSPACE})?Limitations{_HSPACE}(?=\r?\n|$)",
    re.IGNORECASE,
)
REFERENCES_PAGE_START_RE = re.compile(
    rf"^{_HSPACE}(?:References|Bibliography){_HSPACE}$",
    re.IGNORECASE,
)
REFERENCES_TEXT_START_RE = re.compile(
    rf"(?:^|\n){_HSPACE}(?:References|Bibliography){_HSPACE}(?=\r?\n|$)",
    re.IGNORECASE,
)


def _first_nonempty_line(text: str) -> str:
    for raw_line in str(text or "").splitlines():
        cleaned = raw_line.strip()
        if cleaned:
            return cleaned
    return ""


def truncate_text_preserving_lines(text: str, *, limit: int = 500) -> str:
    excerpt = str(text or "").strip()
    if len(excerpt) <= limit:
        return excerpt
    return excerpt[: limit - 3].rstrip() + "..."


def _has_limitations_heading(text: str) -> bool:
    return bool(LIMITATIONS_TEXT_START_RE.search(str(text or "")))


def _has_references_heading(text: str) -> bool:
    return bool(REFERENCES_TEXT_START_RE.search(str(text or "")))


def _has_appendix_heading(text: str) -> bool:
    return any(
        APPENDIX_TEXT_START_RE.match(raw_line.strip())
        or APPENDIX_SUMMARY_SECTION_RE.match(raw_line.strip())
        for raw_line in str(text or "").splitlines()
    )


def page_section_markers_from_text(page_text: str) -> list[str]:
    markers: list[str] = []
    if _has_limitations_heading(page_text):
        markers.append("Limitations")
    if _has_references_heading(page_text):
        markers.append("References")
    if _has_appendix_heading(page_text):
        markers.append("Appendix")
    return markers


def estimate_main_and_appendix_page_counts(
    page_summaries: list[dict[str, Any]],
    *,
    page_count: int,
) -> dict[str, int]:
    appendix_start_page = 0
    limitations_start_page = 0
    references_start_page = 0
    limitations_start_is_page_top = False
    references_start_is_page_top = False
    for page_summary in page_summaries:
        if not isinstance(page_summary, dict):
            continue
        page_number = int(page_summary.get("page_number", 0) or 0)
        if page_number <= 1:
            continue
        summary_line = str(page_summary.get("summary_line", "") or "").strip()
        text_excerpt = str(page_summary.get("text_excerpt", "") or "").strip()
        heading_probe_text = str(
            page_summary.get("heading_probe_text", "") or text_excerpt
        ).strip()
        section_markers = (
            page_summary.get("section_markers", [])
            if isinstance(page_summary.get("section_markers", []), list)
            else []
        )
        normalized_markers = {
            str(marker or "").strip().lower()
            for marker in section_markers
            if str(marker or "").strip()
        }
        excerpt_first_line = _first_nonempty_line(heading_probe_text)
        limitations_heading_at_top = bool(
            LIMITATIONS_PAGE_START_RE.match(summary_line)
            or LIMITATIONS_PAGE_START_RE.match(excerpt_first_line)
        )
        reference_heading_at_top = bool(
            REFERENCES_PAGE_START_RE.match(summary_line)
            or REFERENCES_PAGE_START_RE.match(excerpt_first_line)
        )
        limitations_heading_present = bool(
            limitations_heading_at_top
            or _has_limitations_heading(heading_probe_text)
            or (
                "limitations" in normalized_markers
                and (
                    LIMITATIONS_PAGE_START_RE.match(summary_line)
                    or _has_limitations_heading(heading_probe_text)
                )
            )
        )
        references_heading_present = bool(
            reference_heading_at_top
            or _has_references_heading(heading_probe_text)
            or (
                bool({"references", "bibliography"} & normalized_markers)
                and (
                    REFERENCES_PAGE_START_RE.match(summary_line)
                    or _has_references_heading(heading_probe_text)
                )
            )
        )
        if limitations_start_page <= 0 and limitations_heading_present:
            limitations_start_page = page_number
            limitations_start_is_page_top = limitations_heading_at_top
        if references_start_page <= 0 and references_heading_present:
            references_start_page = page_number
            references_start_is_page_top = reference_heading_at_top
        if (
            APPENDIX_PAGE_START_RE.match(summary_line)
            or APPENDIX_SUMMARY_SECTION_RE.match(summary_line)
            or APPENDIX_TEXT_START_RE.match(excerpt_first_line)
        ):
            appendix_start_page = page_number
            break
    backmatter_start_page = 0
    backmatter_start_is_page_top = False
    if limitations_start_page > 1 and (
        references_start_page <= 1 or limitations_start_page <= references_start_page
    ):
        backmatter_start_page = limitations_start_page
        backmatter_start_is_page_top = limitations_start_is_page_top
    elif references_start_page > 1:
        backmatter_start_page = references_start_page
        backmatter_start_is_page_top = references_start_is_page_top
    elif appendix_start_page > 1:
        backmatter_start_page = appendix_start_page
        backmatter_start_is_page_top = True
    if backmatter_start_page > 1:
        main_page_count = (
            backmatter_start_page - 1
            if backmatter_start_is_page_top
            else backmatter_start_page
        )
    else:
        main_page_count = page_count
    pre_appendix_page_count = appendix_start_page - 1 if appendix_start_page > 1 else page_count
    appendix_page_count = max(0, page_count - pre_appendix_page_count)
    backmatter_page_count = max(0, page_count - main_page_count)
    return {
        "main_page_count_estimate": main_page_count,
        "main_text_page_count_estimate": main_page_count,
        "pre_appendix_page_count_estimate": pre_appendix_page_count,
        "limitations_start_page_estimate": limitations_start_page,
        "limitations_start_is_page_top": int(bool(limitations_start_is_page_top)),
        "references_start_page_estimate": references_start_page,
        "references_start_is_page_top": int(bool(references_start_is_page_top)),
        "backmatter_start_page_estimate": backmatter_start_page,
        "backmatter_start_is_page_top": int(bool(backmatter_start_is_page_top)),
        "backmatter_page_count_estimate": backmatter_page_count,
        "appendix_page_count_estimate": appendix_page_count,
        "appendix_start_page_estimate": appendix_start_page,
    }
