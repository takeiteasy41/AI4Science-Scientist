from __future__ import annotations

from pathlib import Path
from typing import Any


MODULE_DIR = Path(__file__).resolve().parent

DEFAULT_WRITEUP_TYPE = "aaai"
_AAAI_WRITEUP_ALIASES = {
    "",
    "aaai",
    "aaai_2027",
    "aaai2027",
    "default",
}

VENUE_CONFIGS: dict[str, dict[str, Any]] = {
    "aaai": {
        "slug": "aaai",
        "display_name": "AAAI 2027",
        "template_dir": MODULE_DIR / "templates" / "aaai_2027",
        "default_page_limit": 7,
        "citation_style": "aaai-natbib-author-year",
        "compile_backend": "aaai_latex",
        "template_name": "aaai_2027",
        "latex_engine": "pdflatex",
        "main_text_limit_guidance": (
            "The main paper targets {page_limit} content pages in the official "
            "AAAI 2027 two-column US Letter template. References and any "
            "permitted supplementary appendix material remain outside the "
            "main-text evidence claim, and the pipeline must fail closed if the "
            "compiled page-budget gate is not satisfied."
        ),
        "citation_guidance": (
            "Use citation commands compatible with the AAAI 2027 natbib setup. "
            "Do not add an explicit bibliographystyle command; aaai2027.sty "
            "sets the bibliography style."
        ),
        "template_scaffolding_guidance": (
            "Start from the official AAAI 2027 anonymous submission template. "
            "Preserve aaai2027.sty and aaai2027.bst unchanged, keep US Letter "
            "two-column submission formatting, and do not import ACL/EMNLP "
            "preamble packages such as acl, times, hyperref, or geometry."
        ),
        "limitations_drafting_guidance": (
            "Keep limitations explicit and evidence-bounded. Do not frame "
            "unsupported subgroup, robustness, or broad secondary-metric claims "
            "as established results."
        ),
        "page_limit_reflection_guidance": (
            "The AAAI 2027 main-text target is {page_limit} pages in the "
            "official submission template. Tightening must come from concise "
            "content and compliant layout, not from disallowed style-file, font, "
            "margin, link, or spacing changes."
        ),
    },
}


def resolve_writeup_type(value: str | None) -> str:
    normalized = str(value or "").strip().lower().replace("-", "_")
    if normalized in _AAAI_WRITEUP_ALIASES:
        return DEFAULT_WRITEUP_TYPE
    raise ValueError(f"unsupported_writeup_type:{normalized}")


def get_writeup_venue_config(value: str | None) -> dict[str, Any]:
    return VENUE_CONFIGS[resolve_writeup_type(value)]


def default_page_limit(value: str | None) -> int:
    return int(get_writeup_venue_config(value).get("default_page_limit", 7))


def default_compile_backend(value: str | None) -> str:
    return str(
        get_writeup_venue_config(value).get("compile_backend", "aaai_latex")
        or "aaai_latex"
    ).strip()
