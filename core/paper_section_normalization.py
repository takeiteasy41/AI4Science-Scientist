from __future__ import annotations

import re
from typing import Any


SIX_SECTION_ORDER = (
    "abstract",
    "introduction",
    "related_work",
    "methodology",
    "experiments",
    "conclusion",
)

SECTION_TITLES = {
    "abstract": "Abstract",
    "introduction": "Introduction",
    "related_work": "Related Work",
    "methodology": "Methodology",
    "experiments": "Experiments",
    "conclusion": "Conclusion",
}

DEFAULT_SECTION_TEXT = {
    "abstract": "Abstract not provided.",
    "introduction": "Introduction not provided.",
    "related_work": "Related work discussion not provided.",
    "methodology": "Methodology not provided.",
    "experiments": "Experiments section not provided.",
    "conclusion": "Conclusion not provided.",
}


def split_internal_peer_review(markdown_text: str) -> tuple[str, str]:
    marker = "\n---\n# Internal Peer Review Report"
    text = str(markdown_text or "")
    if marker not in text:
        return text.strip(), ""
    paper_text, review_text = text.split(marker, 1)
    return paper_text.strip(), review_text.strip()


def clean_markdown_heading(title: str) -> str:
    cleaned = re.sub(r"\*", "", str(title or "")).strip()
    cleaned = re.sub(r"^\d+(?:\.\d+)*\.?\s*", "", cleaned)
    return cleaned.strip()


def canonical_markdown_section(title: str) -> str:
    lowered = clean_markdown_heading(title).lower()
    if "abstract" in lowered:
        return "abstract"
    if "introduction" in lowered:
        return "introduction"
    if "related work" in lowered:
        return "related_work"
    if lowered == "background" or "problem setting" in lowered or "preliminar" in lowered:
        return "background"
    if "method" in lowered or "materials and methods" in lowered:
        return "methodology"
    if "experimental setup" in lowered or "implementation details" in lowered:
        return "experimental_setup"
    if "experiment" in lowered or "result" in lowered or "evaluation" in lowered:
        return "experiments"
    if "conclusion" in lowered or "discussion" in lowered:
        return "conclusion"
    if "limitation" in lowered or "future work" in lowered:
        return "limitations"
    if "reference" in lowered or "bibliography" in lowered:
        return "references"
    if "supplementary" in lowered or "appendix" in lowered:
        return "appendix"
    return ""


def _is_plain_section_heading(title: str) -> bool:
    cleaned = clean_markdown_heading(title).lower()
    cleaned = re.sub(r"[:.\s]+$", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned in {
        "abstract",
        "introduction",
        "related work",
        "background",
        "problem setting",
        "preliminaries",
        "method",
        "methods",
        "methodology",
        "materials and methods",
        "experimental setup",
        "implementation details",
        "experiment",
        "experiments",
        "experimental results",
        "result",
        "results",
        "evaluation",
        "conclusion",
        "discussion",
        "limitations",
        "limitations and future work",
        "future work",
        "reference",
        "references",
        "bibliography",
        "supplementary material",
        "supplementary information",
        "appendix",
    }


def _plain_text_title_from_preamble(lines: list[str]) -> str:
    non_empty_lines = [
        str(line or "").strip() for line in lines if str(line or "").strip()
    ]
    if len(non_empty_lines) != 1:
        return ""
    candidate = clean_markdown_heading(non_empty_lines[0])
    if not candidate or _is_plain_section_heading(candidate):
        return ""
    if candidate.startswith(("-", "*", ">", "|", "`")):
        return ""
    if len(candidate) > 180:
        return ""
    if len(re.findall(r"\S+", candidate)) > 24:
        return ""
    return candidate


def parse_markdown_paper(markdown_text: str) -> tuple[str, list[tuple[str, str]]]:
    title = "Untitled Paper"
    sections: list[tuple[str, str]] = []
    current_title = None
    current_lines: list[str] = []
    pre_heading_lines: list[str] = []

    for line in str(markdown_text or "").splitlines():
        title_match = re.match(r"^#\s+(.*)$", line)
        if title_match:
            heading = title_match.group(1).strip()
            if (
                title == "Untitled Paper"
                and current_title is None
                and canonical_markdown_section(heading)
            ):
                title = _plain_text_title_from_preamble(pre_heading_lines) or title
            if title == "Untitled Paper" and not _is_plain_section_heading(heading):
                title = heading or title
                continue
            if current_title is not None:
                sections.append((current_title, "\n".join(current_lines).strip()))
            current_title = heading
            current_lines = []
            continue
        match = re.match(r"^##\s+(.*)$", line)
        if match:
            if (
                title == "Untitled Paper"
                and current_title is None
                and canonical_markdown_section(match.group(1).strip())
            ):
                title = _plain_text_title_from_preamble(pre_heading_lines) or title
            if current_title is not None:
                sections.append((current_title, "\n".join(current_lines).strip()))
            current_title = match.group(1).strip()
            current_lines = []
            continue
        if current_title is not None:
            current_lines.append(line)
        elif title == "Untitled Paper":
            pre_heading_lines.append(line)

    if current_title is not None:
        sections.append((current_title, "\n".join(current_lines).strip()))

    return title, sections


def _append_section(parts: list[str], content: str) -> None:
    text = str(content or "").strip()
    if text:
        parts.append(text)


def _join_section_parts(parts: list[str], fallback: str) -> str:
    cleaned = [str(part).strip() for part in parts if str(part).strip()]
    return "\n\n".join(cleaned) if cleaned else fallback


def _split_limitations_subsection(content: str) -> tuple[str, str]:
    text = str(content or "").strip()
    if not text:
        return "", ""
    match = re.search(
        r"(?ims)(?:^|\n)###\s*limitations?(?:\s+and\s+future\s+work)?\s*\n",
        text,
    )
    if not match:
        return text, ""
    heading_start = match.start()
    body_start = match.end()
    main_text = text[:heading_start].strip()
    limitations_text = text[body_start:].strip()
    return main_text, limitations_text


def normalize_markdown_to_six_sections(markdown_text: str) -> dict[str, Any]:
    paper_text, review_report = split_internal_peer_review(markdown_text)
    title, parsed_sections = parse_markdown_paper(paper_text)

    buckets: dict[str, list[str]] = {
        key: [] for key in (
            "abstract",
            "introduction",
            "related_work",
            "background",
            "methodology",
            "experimental_setup",
            "experiments",
            "conclusion",
            "limitations",
            "references",
            "appendix",
        )
    }
    extras: list[dict[str, str]] = []

    for raw_title, content in parsed_sections:
        canonical = canonical_markdown_section(raw_title)
        if canonical in buckets:
            if canonical in SIX_SECTION_ORDER:
                content, embedded_limitations = _split_limitations_subsection(content)
                if embedded_limitations:
                    _append_section(buckets["limitations"], embedded_limitations)
            _append_section(buckets[canonical], content)
            continue
        extras.append(
            {
                "title": clean_markdown_heading(raw_title),
                "content": str(content or "").strip(),
            }
        )

    methodology_parts: list[str] = []
    methodology_body = _join_section_parts(
        buckets["methodology"],
        DEFAULT_SECTION_TEXT["methodology"],
    )
    if methodology_body != DEFAULT_SECTION_TEXT["methodology"] or buckets["background"]:
        if methodology_body and methodology_body != DEFAULT_SECTION_TEXT["methodology"]:
            methodology_parts.append(methodology_body)
        if buckets["background"]:
            methodology_parts.append(
                "### Problem Setting and Preliminaries\n"
                + _join_section_parts(
                    buckets["background"],
                    "Problem setting and preliminaries not provided.",
                )
            )
    methodology_text = _join_section_parts(
        methodology_parts,
        DEFAULT_SECTION_TEXT["methodology"],
    )

    experiments_parts: list[str] = []
    if buckets["experimental_setup"]:
        experiments_parts.append(
            "### Experimental Setup\n"
            + _join_section_parts(
                buckets["experimental_setup"],
                "Experimental setup not provided.",
            )
        )
    experiments_body = _join_section_parts(
        buckets["experiments"],
        DEFAULT_SECTION_TEXT["experiments"],
    )
    if experiments_body:
        experiments_parts.append(experiments_body)
    experiments_text = _join_section_parts(
        experiments_parts,
        DEFAULT_SECTION_TEXT["experiments"],
    )

    conclusion_parts: list[str] = []
    conclusion_body = _join_section_parts(
        buckets["conclusion"],
        DEFAULT_SECTION_TEXT["conclusion"],
    )
    if conclusion_body and conclusion_body != DEFAULT_SECTION_TEXT["conclusion"]:
        conclusion_parts.append(conclusion_body)
    conclusion_text = _join_section_parts(
        conclusion_parts,
        DEFAULT_SECTION_TEXT["conclusion"],
    )

    sections = {
        "abstract": _join_section_parts(
            buckets["abstract"],
            DEFAULT_SECTION_TEXT["abstract"],
        ),
        "introduction": _join_section_parts(
            buckets["introduction"],
            DEFAULT_SECTION_TEXT["introduction"],
        ),
        "related_work": _join_section_parts(
            buckets["related_work"],
            DEFAULT_SECTION_TEXT["related_work"],
        ),
        "methodology": methodology_text,
        "experiments": experiments_text,
        "conclusion": conclusion_text,
    }

    appendix_sections = [
        {
            "title": "Appendix Notes",
            "content": _join_section_parts(buckets["appendix"], ""),
        }
    ] if buckets["appendix"] else []
    appendix_sections.extend(
        extra
        for extra in extras
        if str(extra.get("title", "")).strip() and str(extra.get("content", "")).strip()
    )

    return {
        "title": title,
        "sections": sections,
        "references_text": _join_section_parts(buckets["references"], ""),
        "appendix_sections": appendix_sections,
        "review_report": review_report,
        "merged_sources": {
            "background": _join_section_parts(buckets["background"], ""),
            "experimental_setup": _join_section_parts(
                buckets["experimental_setup"],
                "",
            ),
            "limitations": _join_section_parts(buckets["limitations"], ""),
        },
    }


def render_normalized_markdown(normalized: dict[str, Any]) -> str:
    payload = normalized if isinstance(normalized, dict) else {}
    title = str(payload.get("title", "") or "").strip() or "Untitled Paper"
    sections = (
        payload.get("sections", {})
        if isinstance(payload.get("sections", {}), dict)
        else {}
    )
    review_report = str(payload.get("review_report", "") or "").strip()

    lines = [f"# {title}", ""]
    for section_key in SIX_SECTION_ORDER:
        lines.append(f"## {SECTION_TITLES[section_key]}")
        lines.append(
            str(sections.get(section_key, "") or DEFAULT_SECTION_TEXT[section_key]).strip()
            or DEFAULT_SECTION_TEXT[section_key]
        )
        lines.append("")

    rendered = "\n".join(lines).strip() + "\n"
    if review_report:
        rendered += (
            "\n---\n# Internal Peer Review Report\n"
            + review_report.strip()
            + "\n"
        )
    return rendered
