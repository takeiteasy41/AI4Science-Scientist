import hashlib
import html
import math
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Union
from urllib.parse import quote

import requests

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from agents.literature_connectors import (
    LITERATURE_SEARCH_MODE,
    SEARCH_MODE_SOURCE_ORDERS,
    build_default_paper_connectors,
    normalize_doi,
    normalize_title_for_match,
)

from core.multimodal_writeup.tools.base_tool import BaseTool


SOURCE_QUALITY_RANK = {
    "high": 3,
    "medium": 2,
    "low": 1,
}
DEFAULT_SOURCE_ORDER = tuple(
    SEARCH_MODE_SOURCE_ORDERS.get(LITERATURE_SEARCH_MODE, ())
)
DEFAULT_SEARCH_DOMAIN = "unknown"


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _split_query_tokens(value: str) -> set[str]:
    return {
        token
        for token in re.findall(r"[a-z0-9]+", str(value or "").lower())
        if token
    }


def _query_overlap_score(query: str, paper: Dict[str, Any]) -> float:
    query_tokens = _split_query_tokens(query)
    if not query_tokens:
        return 0.0
    text = " ".join(
        [
            str(paper.get("title") or ""),
            str(paper.get("abstract") or paper.get("description") or ""),
            str(paper.get("venue") or ""),
            str(paper.get("journal") or ""),
        ]
    )
    paper_tokens = _split_query_tokens(text)
    if not paper_tokens:
        return 0.0
    return len(query_tokens & paper_tokens) / max(len(query_tokens), 1)


def _paper_identity_key(paper: Dict[str, Any]) -> str:
    doi = normalize_doi(paper.get("doi"))
    if doi:
        return f"doi:{doi}"

    arxiv_id = str(paper.get("arxiv_id") or "").strip().lower()
    if arxiv_id:
        return f"arxiv:{arxiv_id}"

    normalized_title = normalize_title_for_match(paper.get("title"))
    year = _safe_int(paper.get("year"), 0)
    if normalized_title:
        return f"title:{normalized_title}:{year}"

    url = str(paper.get("url") or paper.get("id") or "").strip().lower()
    return f"url:{url}"


def _paper_rank_tuple(
    query: str,
    paper: Dict[str, Any],
    source_order: tuple[str, ...],
) -> tuple[float, int, float, int, int]:
    source = str(paper.get("source") or "").strip().lower()
    source_priority = len(source_order) - source_order.index(source) if source in source_order else 0
    quality_rank = SOURCE_QUALITY_RANK.get(
        str(paper.get("source_quality") or "").strip().lower(),
        0,
    )
    citation_count = _safe_int(
        paper.get("citation_count", paper.get("citationCount", 0)),
        0,
    )
    year = _safe_int(paper.get("year"), 0)
    overlap = _query_overlap_score(query, paper)
    citation_score = math.log1p(max(citation_count, 0))
    return (
        overlap,
        quality_rank,
        citation_score,
        year,
        source_priority,
    )


def _merge_paper_records(
    existing: Dict[str, Any],
    candidate: Dict[str, Any],
) -> Dict[str, Any]:
    merged = dict(existing)
    scalar_fields = (
        "id",
        "title",
        "abstract",
        "year",
        "url",
        "citation_count",
        "reference_count",
        "doi",
        "pmid",
        "pmcid",
        "arxiv_id",
        "venue",
        "journal",
        "open_access_pdf",
        "publisher",
        "source_quality",
    )
    list_fields = ("authors", "publication_types", "concepts")

    for field in scalar_fields:
        current = merged.get(field)
        replacement = candidate.get(field)
        if current in (None, "", [], {}):
            if replacement not in (None, "", [], {}):
                merged[field] = replacement

    for field in list_fields:
        current = merged.get(field)
        replacement = candidate.get(field)
        if not current and replacement:
            merged[field] = replacement

    if _safe_int(candidate.get("citation_count"), 0) > _safe_int(
        merged.get("citation_count"),
        0,
    ):
        merged["citation_count"] = candidate.get("citation_count")

    return merged


def _escape_bibtex_text(value: str) -> str:
    text = _sanitize_bibtex_payload_text(str(value or ""))
    for char in ("&", "%", "$", "#", "_"):
        text = re.sub(rf"(?<!\\){re.escape(char)}", rf"\\{char}", text)
    return text.strip()


def _sanitize_bibtex_payload_text(value: str) -> str:
    text = html.unescape(str(value or ""))
    replacements = {
        "â€“": "--",
        "â€”": "---",
        "â€™": "'",
        "â€˜": "'",
        "â€œ": '"',
        "â€": '"',
        "â€�": '"',
        "–": "--",
        "—": "---",
        "\u00a0": " ",
    }
    for source, target in replacements.items():
        text = text.replace(source, target)
    text = re.sub(r"</?[^>\s]+(?:\s+[^>]*)?>", "", text)
    text = re.sub(
        r"(?im)^(\s*month\s*=\s*)([A-Za-z][A-Za-z]+)(\s*,?\s*)$",
        lambda match: f"{match.group(1)}{{{match.group(2)}}}{match.group(3)}",
        text,
    )
    return text.strip()


def _escape_unescaped_bibtex_ampersands(value: str) -> str:
    text_fields = {
        "author",
        "booktitle",
        "howpublished",
        "journal",
        "note",
        "publisher",
        "series",
        "title",
    }
    field_pattern = re.compile(
        r"(?im)^(\s*(?P<field>[A-Za-z][A-Za-z0-9_-]*)\s*=\s*[{'])(?P<value>.*?)([}']\s*,?\s*)$"
    )

    def replace(match: re.Match[str]) -> str:
        field_name = str(match.group("field") or "").strip().lower()
        if field_name not in text_fields:
            return match.group(0)
        return (
            match.group(1)
            + re.sub(r"(?<!\\)&", r"\\&", str(match.group("value") or ""))
            + match.group(4)
        )

    return field_pattern.sub(replace, str(value or ""))


def _build_cite_key(paper: Dict[str, Any]) -> str:
    authors = paper.get("authors") or []
    first_author = ""
    if isinstance(authors, list) and authors:
        first_author = str(authors[0] or "")
    else:
        first_author = str(authors or "")

    surname = first_author.split()[-1] if first_author.strip() else "anon"
    surname = re.sub(r"[^a-z0-9]+", "", surname.lower()) or "anon"

    year = str(_safe_int(paper.get("year"), 0) or "nd")

    title_tokens = [
        token
        for token in re.findall(r"[a-z0-9]+", str(paper.get("title") or "").lower())
        if token
    ]
    title_token = title_tokens[0] if title_tokens else "paper"

    identity = _paper_identity_key(paper)
    digest = hashlib.sha1(identity.encode("utf-8")).hexdigest()[:6]
    return f"{surname}{year}{title_token}{digest}"


def _infer_bibtex_entry_type(paper: Dict[str, Any]) -> str:
    publication_types = [
        str(item or "").strip().lower()
        for item in (paper.get("publication_types") or [])
        if str(item or "").strip()
    ]
    venue = str(paper.get("venue") or paper.get("journal") or "").lower()

    if paper.get("arxiv_id") or "preprint" in publication_types:
        return "misc"
    if "proceedings" in venue or "conference" in venue or "proceedings-article" in publication_types:
        return "inproceedings"
    return "article"


def _synthesize_bibtex_entry(paper: Dict[str, Any]) -> str:
    entry_type = _infer_bibtex_entry_type(paper)
    cite_key = _build_cite_key(paper)

    authors = paper.get("authors") or []
    if not isinstance(authors, list):
        authors = [str(authors)]
    author_text = " and ".join(
        _escape_bibtex_text(str(author).strip())
        for author in authors
        if str(author).strip()
    )
    title = _escape_bibtex_text(str(paper.get("title") or "Untitled"))
    year = _safe_int(paper.get("year"), 0)
    venue = _escape_bibtex_text(str(paper.get("venue") or paper.get("journal") or ""))
    doi = normalize_doi(paper.get("doi"))
    url = str(
        paper.get("url")
        or paper.get("open_access_pdf")
        or (f"https://doi.org/{doi}" if doi else "")
    ).strip()
    arxiv_id = str(paper.get("arxiv_id") or "").strip()

    fields: list[tuple[str, str]] = []
    fields.append(("title", title))
    if author_text:
        fields.append(("author", author_text))
    if year:
        fields.append(("year", str(year)))

    if entry_type == "article" and venue:
        fields.append(("journal", venue))
    elif entry_type == "inproceedings" and venue:
        fields.append(("booktitle", venue))
    elif venue:
        fields.append(("howpublished", venue))

    if doi:
        fields.append(("doi", doi))
    if arxiv_id:
        fields.append(("archivePrefix", "arXiv"))
        fields.append(("eprint", arxiv_id))
    if url:
        fields.append(("url", url))

    rendered_fields = ",\n".join(
        f"  {name} = {{{value}}}"
        for name, value in fields
        if str(value).strip()
    )
    return f"@{entry_type}{{{cite_key},\n{rendered_fields}\n}}"


def _fetch_bibtex_for_doi(doi: str) -> str:
    normalized = normalize_doi(doi)
    if not normalized:
        return ""

    headers = {"Accept": "application/x-bibtex; charset=utf-8"}
    doi_url = f"https://doi.org/{quote(normalized, safe='/')}"
    try:
        response = requests.get(doi_url, headers=headers, timeout=20)
        if response.status_code == 200 and response.text.strip().startswith("@"):
            return _escape_unescaped_bibtex_ampersands(
                _sanitize_bibtex_payload_text(response.text)
            )
    except Exception:
        pass

    crossref_url = (
        "https://api.crossref.org/works/"
        f"{quote(normalized, safe='/')}/transform/application/x-bibtex"
    )
    try:
        response = requests.get(crossref_url, headers=headers, timeout=20)
        if response.status_code == 200 and response.text.strip().startswith("@"):
            return _escape_unescaped_bibtex_ampersands(
                _sanitize_bibtex_payload_text(response.text)
            )
    except Exception:
        pass
    return ""


def _build_citation_styles(paper: Dict[str, Any]) -> Dict[str, str]:
    doi = normalize_doi(paper.get("doi"))
    bibtex = _fetch_bibtex_for_doi(doi) if doi else ""
    if not bibtex:
        bibtex = _synthesize_bibtex_entry(paper)
    return {"bibtex": bibtex}


def _adapt_paper_for_writeup(paper: Dict[str, Any]) -> Dict[str, Any]:
    authors = paper.get("authors") or []
    if not isinstance(authors, list):
        authors = [str(authors)]
    author_names = [str(author).strip() for author in authors if str(author).strip()]
    return {
        "title": str(paper.get("title") or "Unknown Title"),
        "authors": ", ".join(author_names) or "Unknown Authors",
        "venue": str(paper.get("venue") or paper.get("journal") or paper.get("source") or "Unknown Venue"),
        "year": paper.get("year") or "Unknown Year",
        "abstract": str(
            paper.get("abstract")
            or paper.get("description")
            or "No abstract available."
        ),
        "citationCount": _safe_int(
            paper.get("citation_count", paper.get("citationCount", 0)),
            0,
        ),
        "citationStyles": _build_citation_styles(paper),
        "url": str(paper.get("url") or ""),
        "doi": normalize_doi(paper.get("doi")),
        "source": str(paper.get("source") or ""),
    }


def _search_repository_sources(
    query: str,
    result_limit: int,
) -> List[Dict[str, Any]]:
    connectors = build_default_paper_connectors()
    results: List[Dict[str, Any]] = []
    per_source_limit = max(3, min(max(result_limit, 1) * 2, 12))

    for source in DEFAULT_SOURCE_ORDER:
        connector = connectors.get(source)
        if connector is None:
            continue
        if source == "duckduckgo" and results:
            continue
        try:
            source_results = connector.search(
                query,
                limit=per_source_limit,
                sort="relevance",
                domain=DEFAULT_SEARCH_DOMAIN,
            )
        except Exception:
            source_results = []
        for paper in source_results or []:
            if isinstance(paper, dict):
                results.append(paper)
    return results


def search_for_papers(
    query: str,
    result_limit: int = 10,
) -> Union[None, List[Dict[str, Any]]]:
    if not str(query or "").strip():
        return None

    raw_results = _search_repository_sources(query, result_limit=max(result_limit, 1))
    if not raw_results:
        return None

    deduped: dict[str, Dict[str, Any]] = {}
    for paper in raw_results:
        identity = _paper_identity_key(paper)
        if identity in deduped:
            current_rank = _paper_rank_tuple(query, deduped[identity], DEFAULT_SOURCE_ORDER)
            candidate_rank = _paper_rank_tuple(query, paper, DEFAULT_SOURCE_ORDER)
            deduped[identity] = _merge_paper_records(
                deduped[identity] if current_rank >= candidate_rank else paper,
                paper if current_rank >= candidate_rank else deduped[identity],
            )
            continue
        deduped[identity] = paper

    ranked = sorted(
        deduped.values(),
        key=lambda paper: _paper_rank_tuple(query, paper, DEFAULT_SOURCE_ORDER),
        reverse=True,
    )
    return [
        _adapt_paper_for_writeup(paper)
        for paper in ranked[: max(result_limit, 1)]
    ]


class RepositoryLiteratureSearchTool(BaseTool):
    def __init__(
        self,
        name: str = "SearchLiteratureSources",
        description: str = (
            "Search repository-configured literature sources such as OpenAlex, "
            "arXiv, Crossref, Europe PMC, and DuckDuckGo for relevant papers."
        ),
        max_results: int = 10,
    ):
        parameters = [
            {
                "name": "query",
                "type": "str",
                "description": "The search query to find relevant papers.",
            }
        ]
        super().__init__(name, description, parameters)
        self.max_results = max_results

    def use_tool(self, query: str) -> Optional[str]:
        papers = search_for_papers(query, result_limit=self.max_results)
        if papers:
            return self.format_papers(papers)
        return "No papers found."

    @staticmethod
    def format_papers(papers: List[Dict[str, Any]]) -> str:
        paper_strings = []
        for i, paper in enumerate(papers):
            paper_strings.append(
                f"""{i + 1}: {paper.get("title", "Unknown Title")}. {paper.get("authors", "Unknown Authors")}. {paper.get("venue", "Unknown Venue")}, {paper.get("year", "Unknown Year")}.
Source: {paper.get("source", "unknown")}
Number of citations: {paper.get("citationCount", "N/A")}
Abstract: {paper.get("abstract", "No abstract available.")}"""
            )
        return "\n\n".join(paper_strings)
