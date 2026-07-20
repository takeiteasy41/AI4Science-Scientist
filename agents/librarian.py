import arxiv
import time
import re
import hashlib
import importlib
import json
import os
import math
import threading
import io
import html
from urllib.parse import quote, urljoin, urlparse
from contextlib import nullcontext
from functools import lru_cache
import numpy as np
import requests
from datetime import datetime, timezone
from typing import List, Dict, Tuple, Optional, Any
from agents.base import BaseAgent
from agents.domain_keywords import (
    DOMAIN_KEYWORD_WHITELIST,
    DomainKeywordFilter,
    get_domain_from_goal,
    normalize_legacy_domain_key,
)
from agents.literature_connectors import (
    BENCHMARK_SEARCH_MODE,
    LITERATURE_SEARCH_MODE,
    SEARCH_MODE_SOURCE_ORDERS,
    SOURCE_ARXIV,
    SOURCE_CROSSREF,
    SOURCE_DUCKDUCKGO,
    SOURCE_EUROPE_PMC,
    SOURCE_OPENALEX,
    build_default_paper_connectors,
    normalize_title_for_match,
)
from agents.semantic_filter import CitationExpander, SemanticFilter
from core.benchmark_profiles import get_benchmark_profile, normalize_benchmark_name
from core.hypothesis_domain_packs import resolve_hypothesis_domain_pack
from core.prompts import build_prompt, get_role
from core.settings import Config, LiteratureSearchConfig


def _safe_int(value, default: int = 0) -> int:
    if value is None:
        return default
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        cleaned = value.strip().replace(",", "")
        if not cleaned:
            return default
        try:
            return int(float(cleaned))
        except (TypeError, ValueError):
            return default
    return default


def _safe_float(value, default: float = 0.0) -> float:
    if value is None:
        return default
    if isinstance(value, bool):
        return float(value)
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        cleaned = value.strip().replace(",", "")
        if not cleaned:
            return default
        try:
            return float(cleaned)
        except (TypeError, ValueError):
            return default
    return default


_SEARCH_MODE_SOURCE_ORDERS = SEARCH_MODE_SOURCE_ORDERS

_BENCHMARK_NON_PAPER_TEXT_TOKENS = (
    "blog",
    "tutorial",
    "slides",
    "slide deck",
    "documentation",
    "docs",
    "forum",
    "webinar",
)

_BENCHMARK_NON_PAPER_URL_TOKENS = (
    "/blog/",
    "/docs/",
    "/slides/",
    "/tutorial",
    "medium.com",
    "speakerdeck.com",
    "readthedocs",
    "reddit.com",
    "youtube.com",
    "forum",
)

_LITERATURE_HARD_REJECT_URL_TOKENS = (
    "wikipedia.org",
    "youtube.com",
    "medium.com",
    "reddit.com",
    "speakerdeck.com",
    "readthedocs",
)

_LITERATURE_HARD_REJECT_TEXT_TOKENS = (
    "wikipedia",
    "tutorial",
    "slide deck",
    "slides",
    "webinar",
)

_BENCHMARK_METRIC_TEXT_TOKENS = (
    "accuracy",
    "auc",
    "f1",
    "loss",
    "mae",
    "mse",
    "pearson",
    "rmse",
    "rmsd",
    "score",
    "spearman",
    "tm score",
    "tm-score",
)

_BENCHMARK_DATASET_ANCHOR_TOKENS = (
    "benchmark",
    "dataset",
    "leaderboard",
    "split",
    "holdout",
    "cameo",
    "era5",
    "weatherbench",
)

_BENCHMARK_FILTER_STOPWORDS = {
    "a",
    "an",
    "and",
    "for",
    "in",
    "of",
    "on",
    "or",
    "the",
    "to",
    "with",
    "study",
    "using",
}

_NOVELTY_QUERY_STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "benchmark",
    "baseline",
    "by",
    "compute",
    "data",
    "dataset",
    "for",
    "from",
    "goal",
    "hypothesis",
    "idea",
    "in",
    "into",
    "is",
    "it",
    "metric",
    "model",
    "of",
    "on",
    "or",
    "plan",
    "proposal",
    "research",
    "scope",
    "task",
    "test",
    "that",
    "the",
    "their",
    "this",
    "to",
    "using",
    "with",
}

_PAPERS_WITH_CODE_URL_PATTERN = re.compile(
    r"https?://(?:www\.)?paperswithcode\.com/[^\s)>\"]+",
    re.IGNORECASE,
)
_WIZWAND_URL_PATTERN = re.compile(
    r"https?://(?:www\.)?wizwand\.com/sota/[^\s)>\"]+",
    re.IGNORECASE,
)
_PWC_ARCHIVE_DATASET_ID = "pwc-archive/evaluation-tables"
_PWC_ARCHIVE_BASE_URLS = (
    "https://huggingface.co",
    "https://hf-mirror.com",
)
_PWC_SITE_BASE_URL = "https://paperswithcode.com"
_WIZWAND_SITE_BASE_URL = "https://www.wizwand.com"
_WIZWAND_API_BASE_URL = "https://dl-api.vhrgateway.com/api"
_PWC_SITE_REQUEST_TIMEOUT_SECONDS = 4
_WIZWAND_SITE_REQUEST_TIMEOUT_SECONDS = 10
_PWC_SITE_MAX_SEARCH_RESULTS = 4
_WIZWAND_SITE_MAX_SHORTLIST_URLS = 6
_WIZWAND_BROAD_DISCOVERY_LIMIT = 12
_CONFIDENCE_SEVERITY = {
    "high": 0,
    "medium": 1,
    "low": 2,
    "unknown": 3,
}
_PWC_SITE_FAILURE_TTL_SECONDS = 300.0
_PWC_SITE_FAILED_AT: float | None = None
_PWC_SITE_FAILURE_LOCK = threading.Lock()
_PWC_ARCHIVE_BASE_FAILURE_TTL_SECONDS = 300.0
_PWC_ARCHIVE_BASE_FAILURES: dict[str, float] = {}
_PWC_ARCHIVE_BASE_FAILURES_LOCK = threading.Lock()
class _PwcSiteUnavailableError(RuntimeError):
    pass


def _normalize_search_mode(value: Any) -> str:
    normalized = str(value or "").strip().lower()
    if normalized == BENCHMARK_SEARCH_MODE:
        return BENCHMARK_SEARCH_MODE
    return LITERATURE_SEARCH_MODE


def _normalize_benchmark_filter_text(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").lower()).strip()


def _tokenize_benchmark_filter_text(value: Any) -> set[str]:
    normalized_text = _normalize_benchmark_filter_text(value)
    return {
        token
        for token in normalized_text.split()
        if len(token) >= 4 and token not in _BENCHMARK_FILTER_STOPWORDS
    }


def _humanize_protocol_token(value: Any) -> str:
    return str(value or "").strip().replace("_", " ").replace("-", " ")


def _build_protocol_anchor_terms(value: Any) -> list[str]:
    normalized = str(value or "").strip()
    if not normalized:
        return []
    alnum_spaced = re.sub(r"(?<=[A-Za-z])(?=[0-9])", " ", normalized)
    alnum_spaced = re.sub(r"(?<=[0-9])(?=[A-Za-z])", " ", alnum_spaced)
    candidates = [
        normalized,
        normalized.replace("_", " "),
        normalized.replace("_", "-"),
        normalized.replace("-", " "),
        _humanize_protocol_token(normalized),
        alnum_spaced,
        alnum_spaced.replace("_", " "),
        alnum_spaced.replace("-", " "),
    ]
    if normalized == "rmsd_mean":
        candidates.extend(["rmsd", "rmsd mean"])
    if normalized == "tm_score":
        candidates.extend(["tm score", "tm-score"])
    deduped: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        normalized_candidate = _normalize_benchmark_filter_text(candidate)
        if not normalized_candidate or normalized_candidate in seen:
            continue
        deduped.append(normalized_candidate)
        seen.add(normalized_candidate)
    return deduped


def _extract_novelty_query_terms(
    value: Any,
    *,
    min_len: int = 3,
    max_terms: int = 8,
) -> list[str]:
    normalized_text = re.sub(r"[_/]+", " ", str(value or "").strip().lower())
    tokens = re.findall(r"[a-z0-9]+", normalized_text)
    terms: list[str] = []
    seen: set[str] = set()
    for token in tokens:
        if len(token) < min_len and not any(char.isdigit() for char in token):
            continue
        if token in _NOVELTY_QUERY_STOPWORDS:
            continue
        if token in seen:
            continue
        terms.append(token)
        seen.add(token)
        if len(terms) >= max_terms:
            break
    return terms


def _normalize_anchor_text(value: Any) -> str:
    text = re.sub(r"[_/]+", " ", str(value or "").strip().lower())
    text = re.sub(r"[^a-z0-9\s-]+", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _extract_novelty_phrases(
    value: Any,
    *,
    max_phrases: int = 6,
) -> list[str]:
    normalized = _normalize_anchor_text(value)
    if not normalized:
        return []

    candidates: list[str] = []
    for chunk in re.split(r"[,;:.()]+", normalized):
        cleaned = re.sub(r"\s+", " ", chunk).strip(" -")
        if not cleaned:
            continue
        tokens = cleaned.split()
        if len(tokens) == 1 and tokens[0] in _NOVELTY_QUERY_STOPWORDS:
            continue
        if 1 <= len(tokens) <= 5:
            candidates.append(cleaned)
        if len(tokens) >= 2:
            candidates.append(" ".join(tokens[: min(4, len(tokens))]))

    deduped: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        if not candidate or candidate in seen:
            continue
        if all(token in _NOVELTY_QUERY_STOPWORDS for token in candidate.split()):
            continue
        deduped.append(candidate)
        seen.add(candidate)
        if len(deduped) >= max_phrases:
            break
    return deduped


def _merge_grounding_terms(
    *values: Any,
    min_len: int = 3,
    max_terms: int = 8,
) -> list[str]:
    merged: list[str] = []
    seen: set[str] = set()
    for value in values:
        sources = value if isinstance(value, (list, tuple)) else [value]
        for source in sources:
            for term in _extract_novelty_query_terms(
                source,
                min_len=min_len,
                max_terms=max_terms,
            ):
                if term in seen:
                    continue
                merged.append(term)
                seen.add(term)
                if len(merged) >= max_terms:
                    return merged
    return merged


def _merge_grounding_phrases(
    *values: Any,
    max_phrases: int = 6,
) -> list[str]:
    merged: list[str] = []
    seen: set[str] = set()
    for value in values:
        sources = value if isinstance(value, (list, tuple)) else [value]
        for source in sources:
            normalized = _normalize_anchor_text(source)
            if not normalized or normalized in seen:
                continue
            merged.append(normalized)
            seen.add(normalized)
            if len(merged) >= max_phrases:
                return merged
    return merged


def _match_grounding_anchor_bucket(
    query_entities: Dict[str, List[str]] | None,
    bucket_name: str,
    searchable_text: str,
) -> list[str]:
    entities = query_entities if isinstance(query_entities, dict) else {}
    normalized_searchable_text = _normalize_anchor_text(searchable_text)
    if not normalized_searchable_text:
        return []

    matched: list[str] = []
    for raw_value in entities.get(bucket_name, []) or []:
        normalized_value = _normalize_anchor_text(raw_value)
        if not normalized_value or normalized_value in matched:
            continue
        if normalized_value in normalized_searchable_text:
            matched.append(normalized_value)
    return matched


def _count_phrase_hits(searchable_text: str, phrases: tuple[str, ...]) -> int:
    normalized_searchable_text = _normalize_anchor_text(searchable_text)
    if not normalized_searchable_text:
        return 0

    hit_count = 0
    seen: set[str] = set()
    for phrase in phrases:
        normalized_phrase = _normalize_anchor_text(phrase)
        if (
            not normalized_phrase
            or normalized_phrase in seen
            or normalized_phrase not in normalized_searchable_text
        ):
            continue
        seen.add(normalized_phrase)
        hit_count += 1
    return hit_count


def _build_archive_task_signature(
    benchmark_protocol: Optional[Dict[str, Any]] = None,
) -> tuple[str, ...]:
    protocol = benchmark_protocol if isinstance(benchmark_protocol, dict) else {}
    signature_terms = _build_protocol_anchor_terms(protocol.get("task", ""))
    domain = str(protocol.get("domain", "") or "").strip()
    task = str(protocol.get("task", "") or "").strip()
    domain_pack = resolve_hypothesis_domain_pack(domain)
    domain_aliases = (
        domain_pack.benchmark_candidate_task_aliases(
            task=task,
            provider="paperswithcode",
        )
        if domain and task
        else ()
    )
    for alias in domain_aliases:
        for normalized_alias in _build_protocol_anchor_terms(alias):
            if normalized_alias not in signature_terms:
                signature_terms.append(normalized_alias)
    return tuple(signature_terms)


def _extract_score_near_metric(evidence_text: str, metric_terms: list[str]) -> Optional[float]:
    def _parse_numeric_token(token: str) -> Optional[float]:
        cleaned = str(token or "").strip()
        if not cleaned:
            return None
        if "." not in cleaned:
            try:
                integer_value = int(cleaned)
            except (TypeError, ValueError):
                integer_value = None
            if integer_value is not None and 1900 <= integer_value <= 2100:
                return None
        try:
            return float(cleaned)
        except (TypeError, ValueError):
            return None

    for metric_term in metric_terms:
        pattern = re.compile(
            rf"{re.escape(metric_term)}[^0-9]{{0,24}}([0-9]+(?:\.[0-9]+)?)",
            re.IGNORECASE,
        )
        match = pattern.search(evidence_text)
        if not match:
            continue
        parsed_value = _parse_numeric_token(match.group(1))
        if parsed_value is not None:
            return parsed_value

    numeric_matches = re.findall(r"\b([0-9]+(?:\.[0-9]+)?)\b", evidence_text)
    if len(numeric_matches) == 1:
        return _parse_numeric_token(numeric_matches[0])
    return None


def _extract_papers_with_code_urls(*values: Any) -> list[str]:
    urls: list[str] = []
    seen: set[str] = set()
    for value in values:
        for match in _PAPERS_WITH_CODE_URL_PATTERN.findall(str(value or "")):
            normalized = match.strip().rstrip(".,;:")
            if normalized in seen:
                continue
            urls.append(normalized)
            seen.add(normalized)
    return urls


def _extract_wizwand_urls(*values: Any) -> list[str]:
    urls: list[str] = []
    seen: set[str] = set()
    for value in values:
        for match in _WIZWAND_URL_PATTERN.findall(str(value or "")):
            normalized = match.strip().rstrip(".,;:")
            if normalized in seen:
                continue
            urls.append(normalized)
            seen.add(normalized)
    return urls


def _normalize_hf_base_url(value: Any) -> str:
    return str(value or "").strip().rstrip("/")


def _rewrite_hf_url_to_base(url: Any, base_url: str) -> str:
    normalized_url = str(url or "").strip()
    normalized_base = _normalize_hf_base_url(base_url)
    if not normalized_url or not normalized_base:
        return normalized_url
    return re.sub(
        r"^https?://(?:www\.)?huggingface\.co",
        normalized_base,
        normalized_url,
        flags=re.IGNORECASE,
    )


def _select_non_empty_pwc_url(urls: list[str]) -> str:
    for url in urls:
        normalized = str(url or "").strip()
        if normalized and _PAPERS_WITH_CODE_URL_PATTERN.fullmatch(normalized):
            return normalized
    return ""


def _normalize_pwc_site_url(url: Any) -> str:
    normalized = str(url or "").strip()
    if not normalized:
        return ""
    if normalized.startswith("/"):
        normalized = f"{_PWC_SITE_BASE_URL}{normalized}"
    return normalized.split("#", 1)[0].strip()


def _normalize_wizwand_site_url(url: Any) -> str:
    normalized = str(url or "").strip()
    if not normalized:
        return ""
    if normalized.startswith("/"):
        normalized = f"{_WIZWAND_SITE_BASE_URL}{normalized}"
    return normalized.split("#", 1)[0].strip()


def _is_pwc_site_url(url: Any) -> bool:
    normalized = _normalize_pwc_site_url(url)
    if not normalized:
        return False
    parsed = urlparse(normalized)
    return parsed.netloc.lower() in {"paperswithcode.com", "www.paperswithcode.com"}


def _is_wizwand_site_url(url: Any) -> bool:
    normalized = _normalize_wizwand_site_url(url)
    if not normalized:
        return False
    parsed = urlparse(normalized)
    return parsed.netloc.lower() in {"wizwand.com", "www.wizwand.com"}


def _remember_pwc_site_failure() -> None:
    global _PWC_SITE_FAILED_AT
    with _PWC_SITE_FAILURE_LOCK:
        _PWC_SITE_FAILED_AT = time.monotonic()


def _forget_pwc_site_failure() -> None:
    global _PWC_SITE_FAILED_AT
    with _PWC_SITE_FAILURE_LOCK:
        _PWC_SITE_FAILED_AT = None


def _pwc_site_temporarily_unavailable() -> bool:
    global _PWC_SITE_FAILED_AT
    with _PWC_SITE_FAILURE_LOCK:
        failed_at = _PWC_SITE_FAILED_AT
        if failed_at is None:
            return False
        if time.monotonic() - failed_at >= _PWC_SITE_FAILURE_TTL_SECONDS:
            _PWC_SITE_FAILED_AT = None
            return False
        return True


def _extract_html_title(html_payload: Any) -> str:
    match = re.search(
        r"<title[^>]*>(.*?)</title>",
        str(html_payload or ""),
        flags=re.IGNORECASE | re.DOTALL,
    )
    if not match:
        return ""
    return re.sub(r"\s+", " ", html.unescape(match.group(1))).strip()


def _strip_html_to_text(html_payload: Any) -> str:
    text = str(html_payload or "")
    if not text:
        return ""
    text = re.sub(r"(?is)<script[^>]*>.*?</script>", " ", text)
    text = re.sub(r"(?is)<style[^>]*>.*?</style>", " ", text)
    text = re.sub(r"(?is)<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def _build_pwc_search_queries(
    benchmark_protocol: Optional[Dict[str, Any]] = None,
) -> tuple[str, ...]:
    protocol = benchmark_protocol if isinstance(benchmark_protocol, dict) else {}
    dataset = _humanize_protocol_token(protocol.get("dataset_or_benchmark", ""))
    metric = _humanize_protocol_token(protocol.get("metric", ""))
    task_aliases = list(_build_archive_task_signature(protocol))

    query_candidates = [
        f"{dataset} {task_aliases[0]} papers with code"
        if dataset and task_aliases
        else "",
        f"{dataset} {metric} papers with code" if dataset and metric else "",
        f"{task_aliases[0]} papers with code" if task_aliases else "",
    ]

    queries: list[str] = []
    seen: set[str] = set()
    for candidate in query_candidates:
        normalized = re.sub(r"\s+", " ", str(candidate or "").strip())
        if not normalized:
            continue
        dedupe_key = normalized.lower()
        if dedupe_key in seen:
            continue
        queries.append(normalized)
        seen.add(dedupe_key)
    return tuple(queries)


def _request_pwc_site_html(url: str, *, params: Optional[Dict[str, Any]] = None) -> str:
    if _pwc_site_temporarily_unavailable():
        raise _PwcSiteUnavailableError("paperswithcode site temporarily unavailable")
    normalized_url = _normalize_pwc_site_url(url)
    if not normalized_url:
        return ""
    try:
        response = requests.get(
            normalized_url,
            params=params,
            timeout=_PWC_SITE_REQUEST_TIMEOUT_SECONDS,
            headers={"User-Agent": "Mozilla/5.0"},
            allow_redirects=False,
        )
        redirect_location = str(response.headers.get("location", "") or "").strip()
        if redirect_location:
            redirected_url = urljoin(normalized_url, redirect_location)
            if not _is_pwc_site_url(redirected_url):
                _remember_pwc_site_failure()
                raise _PwcSiteUnavailableError(
                    "paperswithcode request redirected outside paperswithcode.com"
                )
            response = requests.get(
                redirected_url,
                timeout=_PWC_SITE_REQUEST_TIMEOUT_SECONDS,
                headers={"User-Agent": "Mozilla/5.0"},
                allow_redirects=False,
            )
        response.raise_for_status()
    except requests.RequestException as error:
        _remember_pwc_site_failure()
        raise _PwcSiteUnavailableError(
            "paperswithcode request failed"
        ) from error
    except _PwcSiteUnavailableError:
        raise
    except Exception:
        return ""
    _forget_pwc_site_failure()
    return str(response.text or "")


@lru_cache(maxsize=8)
def _fetch_pwc_search_html(query: str) -> str:
    normalized_query = str(query or "").strip()
    if not normalized_query:
        return ""
    return _request_pwc_site_html(
        f"{_PWC_SITE_BASE_URL}/search",
        params={"q": normalized_query},
    )


def _extract_pwc_search_result_urls(search_html: Any) -> tuple[str, ...]:
    urls: list[str] = []
    seen: set[str] = set()
    for raw_url in re.findall(
        r"""href=["']([^"']+)["']""",
        str(search_html or ""),
        flags=re.IGNORECASE,
    ):
        normalized = _normalize_pwc_site_url(raw_url)
        if (
            not normalized
            or "/sota/" not in normalized
            or not _PAPERS_WITH_CODE_URL_PATTERN.fullmatch(normalized)
            or normalized in seen
        ):
            continue
        urls.append(normalized)
        seen.add(normalized)
    return tuple(urls)


@lru_cache(maxsize=16)
def _fetch_pwc_page_payload(page_url: str) -> tuple[str, str]:
    normalized_url = _normalize_pwc_site_url(page_url)
    if not normalized_url:
        return "", ""
    page_html = _request_pwc_site_html(normalized_url)
    return _extract_html_title(page_html), _strip_html_to_text(page_html)


def _build_pwc_search_extraction_entries(
    *,
    benchmark_protocol: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    protocol = benchmark_protocol if isinstance(benchmark_protocol, dict) else {}
    entries: List[Dict[str, Any]] = []
    seen_urls: set[str] = set()

    for query in _build_pwc_search_queries(protocol):
        try:
            search_html = _fetch_pwc_search_html(query)
        except _PwcSiteUnavailableError:
            break
        if not search_html:
            continue
        for page_url in _extract_pwc_search_result_urls(search_html):
            if page_url in seen_urls:
                continue
            seen_urls.add(page_url)
            try:
                title, page_text = _fetch_pwc_page_payload(page_url)
            except _PwcSiteUnavailableError:
                return entries
            if not page_text:
                continue
            entries.append(
                {
                    "title": title or "papers_with_code_reference",
                    "url": page_url,
                    "performance": page_text[:4000],
                }
            )
            if len(entries) >= _PWC_SITE_MAX_SEARCH_RESULTS:
                return entries
    return entries


def _slugify_wizwand_term(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(value or "").strip().lower()).strip("-")


def _normalize_confidence_level(value: Any) -> str:
    normalized = str(value or "").strip().lower()
    if normalized in _CONFIDENCE_SEVERITY:
        return normalized
    return "unknown"


def _merge_confidence_levels(*levels: Any) -> str:
    normalized_levels = [
        _normalize_confidence_level(level)
        for level in levels
        if _normalize_confidence_level(level) != "unknown"
    ]
    if not normalized_levels:
        return "unknown"
    return max(
        normalized_levels,
        key=lambda level: _CONFIDENCE_SEVERITY[level],
    )


def _iter_wizwand_task_slug_candidates(
    benchmark_protocol: Optional[Dict[str, Any]] = None,
) -> tuple[str, ...]:
    protocol = benchmark_protocol if isinstance(benchmark_protocol, dict) else {}
    domain = str(protocol.get("domain", "") or "").strip()
    task = str(protocol.get("task", "") or "").strip()
    domain_pack = resolve_hypothesis_domain_pack(domain)

    slug_candidates: list[str] = []
    seen: set[str] = set()

    for raw_slug in domain_pack.benchmark_candidate_task_aliases(
        task=task,
        provider="wizwand_task_slug",
    ):
        normalized_slug = _slugify_wizwand_term(raw_slug)
        if normalized_slug and normalized_slug not in seen:
            slug_candidates.append(normalized_slug)
            seen.add(normalized_slug)

    for alias in _build_archive_task_signature(protocol):
        normalized_slug = _slugify_wizwand_term(alias)
        if normalized_slug and normalized_slug not in seen:
            slug_candidates.append(normalized_slug)
            seen.add(normalized_slug)
    return tuple(slug_candidates)


def _iter_wizwand_benchmark_slug_candidates(
    benchmark_protocol: Optional[Dict[str, Any]] = None,
) -> tuple[str, ...]:
    protocol = benchmark_protocol if isinstance(benchmark_protocol, dict) else {}
    domain = str(protocol.get("domain", "") or "").strip()
    domain_pack = resolve_hypothesis_domain_pack(domain)
    canonical_benchmark = normalize_benchmark_name(
        protocol.get("dataset_or_benchmark", "")
    )
    if not canonical_benchmark:
        return ()

    benchmark_labels: list[Any] = []
    benchmark_labels.extend(
        domain_pack.benchmark_candidate_benchmark_aliases(
            benchmark=canonical_benchmark,
            provider="wizwand_benchmark_slug",
        )
    )
    benchmark_labels.append(canonical_benchmark)
    benchmark_labels.append(_humanize_protocol_token(canonical_benchmark))
    try:
        profile = get_benchmark_profile(domain)
    except Exception:
        profile = {}
    for alias in (
        profile.get("benchmark_aliases", {}).get(canonical_benchmark, [])
        if isinstance(profile.get("benchmark_aliases", {}), dict)
        else []
    ):
        benchmark_labels.append(alias)

    slug_candidates: list[str] = []
    seen: set[str] = set()
    for label in benchmark_labels:
        normalized_slug = _slugify_wizwand_term(label)
        if not normalized_slug or normalized_slug in seen:
            continue
        slug_candidates.append(normalized_slug)
        seen.add(normalized_slug)
    return tuple(slug_candidates)


def _build_wizwand_shortlist_urls(
    *,
    benchmark_protocol: Optional[Dict[str, Any]] = None,
) -> tuple[str, ...]:
    protocol = benchmark_protocol if isinstance(benchmark_protocol, dict) else {}
    task_slugs = _iter_wizwand_task_slug_candidates(protocol)
    benchmark_slugs = _iter_wizwand_benchmark_slug_candidates(protocol)
    if not task_slugs or not benchmark_slugs:
        return ()

    urls: list[str] = []
    seen: set[str] = set()
    for task_slug in task_slugs:
        for benchmark_slug in benchmark_slugs:
            page_url = (
                f"{_WIZWAND_SITE_BASE_URL}/sota/{task_slug}-on-{benchmark_slug}"
            )
            if page_url in seen:
                continue
            urls.append(page_url)
            seen.add(page_url)
            if len(urls) >= _WIZWAND_SITE_MAX_SHORTLIST_URLS:
                return tuple(urls)
    return tuple(urls)


def _fetch_wizwand_api_json(api_path: str) -> dict[str, Any]:
    normalized_path = str(api_path or "").strip()
    if not normalized_path:
        return {}
    request_url = (
        normalized_path
        if normalized_path.startswith(("http://", "https://"))
        else f"{_WIZWAND_API_BASE_URL}{normalized_path if normalized_path.startswith('/') else '/' + normalized_path}"
    )
    try:
        response = requests.get(
            request_url,
            timeout=_WIZWAND_SITE_REQUEST_TIMEOUT_SECONDS,
            headers={
                "User-Agent": "Mozilla/5.0",
                "brek-platform": "web",
                "brek-visitor-id": f"codex-{int(time.time() * 1000)}",
            },
        )
        response.raise_for_status()
        payload = response.json()
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _build_wizwand_broad_discovery_queries(
    *,
    user_goal: str,
    benchmark_protocol: Optional[Dict[str, Any]] = None,
    literature_review: str = "",
) -> tuple[str, ...]:
    protocol = benchmark_protocol if isinstance(benchmark_protocol, dict) else {}
    query_candidates: list[str] = []
    seen: set[str] = set()

    def _append_query(value: Any) -> None:
        normalized = _normalize_benchmark_filter_text(value)
        if not normalized or normalized in seen:
            return
        seen.add(normalized)
        query_candidates.append(normalized)

    for task_slug in _iter_wizwand_task_slug_candidates(protocol):
        _append_query(task_slug.replace("-", " "))
    for benchmark_slug in _iter_wizwand_benchmark_slug_candidates(protocol):
        _append_query(benchmark_slug.replace("-", " "))

    task_label = _humanize_protocol_token(protocol.get("task", ""))
    benchmark_label = _humanize_protocol_token(protocol.get("dataset_or_benchmark", ""))
    metric_label = _humanize_protocol_token(protocol.get("metric", ""))
    _append_query(task_label)
    if task_label and benchmark_label:
        _append_query(f"{task_label} {benchmark_label}")
    if task_label and metric_label:
        _append_query(f"{task_label} {metric_label}")
    _append_query(user_goal)

    context_token_string = " ".join(
        _tokenize_benchmark_filter_text(
            " ".join(
                str(part or "")
                for part in (
                    user_goal,
                    literature_review,
                    protocol.get("task", ""),
                    protocol.get("dataset_or_benchmark", ""),
                    protocol.get("metric", ""),
                )
            )
        )
    )
    if context_token_string:
        _append_query(" ".join(context_token_string.split()[:5]))
    return tuple(query_candidates[:5])


def _score_wizwand_benchmark_discovery_entry(
    entry: dict[str, Any],
    benchmark_protocol: Optional[Dict[str, Any]] = None,
) -> tuple[int, int, int, int, str]:
    protocol = benchmark_protocol if isinstance(benchmark_protocol, dict) else {}
    entry_text = _normalize_benchmark_filter_text(
        " ".join(
            str(entry.get(key, "") or "")
            for key in (
                "name",
                "description",
                "taskName",
                "datasetName",
                "metricKey",
                "slug",
            )
        )
    )

    def _count_hits(value: Any) -> int:
        return sum(
            1
            for term in _build_protocol_anchor_terms(value)
            if term and term in entry_text
        )

    task_confidence_rank = _CONFIDENCE_SEVERITY[
        _score_wizwand_task_semantic_confidence(
            benchmark_protocol=protocol,
            task_name=entry.get("taskName", ""),
            page_url=entry.get("slug", ""),
        )
    ]
    task_hits = _count_hits(protocol.get("task", ""))
    dataset_hits = _count_hits(protocol.get("dataset_or_benchmark", ""))
    metric_hits = _count_hits(protocol.get("metric", ""))
    results_count = int(entry.get("results", 0) or 0)
    return (
        task_confidence_rank,
        -task_hits,
        -(dataset_hits + metric_hits),
        -results_count,
        str(entry.get("slug", "") or ""),
    )


def _discover_wizwand_benchmark_urls(
    *,
    user_goal: str,
    benchmark_protocol: Optional[Dict[str, Any]] = None,
    literature_review: str = "",
) -> tuple[str, ...]:
    protocol = benchmark_protocol if isinstance(benchmark_protocol, dict) else {}
    discovered_entries: list[dict[str, Any]] = []
    seen_slugs: set[str] = set()

    def _add_entries(entries: Any) -> None:
        for entry in entries if isinstance(entries, list) else []:
            if not isinstance(entry, dict):
                continue
            slug = _slugify_wizwand_term(entry.get("slug", ""))
            if not slug or slug in seen_slugs:
                continue
            seen_slugs.add(slug)
            discovered_entries.append(entry)

    for task_slug in _iter_wizwand_task_slug_candidates(protocol):
        payload = _fetch_wizwand_api_json(
            f"/sota/benchmarks-v2?page=1&limit={_WIZWAND_BROAD_DISCOVERY_LIMIT}&taskSlug={quote(task_slug)}"
        )
        data = payload.get("data", {}) if isinstance(payload.get("data", {}), dict) else {}
        _add_entries(data.get("benchmarks", []))

    for query in _build_wizwand_broad_discovery_queries(
        user_goal=user_goal,
        benchmark_protocol=protocol,
        literature_review=literature_review,
    ):
        payload = _fetch_wizwand_api_json(
            f"/sota/benchmarks-v2?page=1&limit={_WIZWAND_BROAD_DISCOVERY_LIMIT}&q={quote(query)}"
        )
        data = payload.get("data", {}) if isinstance(payload.get("data", {}), dict) else {}
        _add_entries(data.get("benchmarks", []))

    ranked_entries = sorted(
        discovered_entries,
        key=lambda entry: _score_wizwand_benchmark_discovery_entry(
            entry,
            benchmark_protocol=protocol,
        ),
    )
    urls: list[str] = []
    seen_urls: set[str] = set()
    for entry in ranked_entries:
        slug = _slugify_wizwand_term(entry.get("slug", ""))
        if not slug:
            continue
        page_url = f"{_WIZWAND_SITE_BASE_URL}/sota/{slug}"
        if page_url in seen_urls:
            continue
        seen_urls.add(page_url)
        urls.append(page_url)
        if len(urls) >= _WIZWAND_SITE_MAX_SHORTLIST_URLS:
            break
    return tuple(urls)


@lru_cache(maxsize=16)
def _fetch_wizwand_page_html(page_url: str) -> str:
    normalized_url = _normalize_wizwand_site_url(page_url)
    if not normalized_url or not _is_wizwand_site_url(normalized_url):
        return ""
    try:
        response = requests.get(
            normalized_url,
            timeout=_WIZWAND_SITE_REQUEST_TIMEOUT_SECONDS,
            headers={"User-Agent": "Mozilla/5.0"},
        )
        response.raise_for_status()
    except Exception:
        return ""
    return str(response.text or "")


def _iter_wizwand_flight_chunks(page_html: Any) -> tuple[str, ...]:
    chunks: list[str] = []
    for raw_payload in re.findall(
        r"self\.__next_f\.push\((.*?)\)</script>",
        str(page_html or ""),
        flags=re.DOTALL,
    ):
        try:
            payload = json.loads(raw_payload)
        except Exception:
            continue
        if (
            not isinstance(payload, list)
            or len(payload) < 2
            or not isinstance(payload[1], str)
        ):
            continue
        chunks.append(payload[1])
    return tuple(chunks)


def _extract_json_object_after_marker(payload_text: Any, marker: str) -> dict[str, Any]:
    text = str(payload_text or "")
    marker_index = text.find(marker)
    if marker_index < 0:
        return {}
    object_start = text.find("{", marker_index + len(marker))
    if object_start < 0:
        return {}

    depth = 0
    in_string = False
    escaped = False
    for index in range(object_start, len(text)):
        char = text[index]
        if escaped:
            escaped = False
            continue
        if char == "\\":
            escaped = True
            continue
        if char == '"':
            in_string = not in_string
            continue
        if in_string:
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(text[object_start : index + 1])
                except Exception:
                    return {}
    return {}


def _extract_wizwand_initial_results_payload(page_html: Any) -> dict[str, Any]:
    for chunk in _iter_wizwand_flight_chunks(page_html):
        if '"initialResults":' not in chunk:
            continue
        payload = _extract_json_object_after_marker(chunk, '"initialResults":')
        if payload:
            return payload
    return {}


def _extract_wizwand_dataset_slug(page_url: Any) -> str:
    normalized_url = _normalize_wizwand_site_url(page_url)
    if not normalized_url:
        return ""
    path = urlparse(normalized_url).path
    if "/sota/" in path:
        slug = path.split("/sota/", 1)[-1]
    else:
        slug = path.strip("/")
    benchmark_slug = slug.split("/", 1)[0]
    if "-on-" in benchmark_slug:
        return benchmark_slug.split("-on-", 1)[1].strip()
    return benchmark_slug.strip()


def _normalize_wizwand_dataset_name(page_url: Any) -> str:
    dataset_slug = _extract_wizwand_dataset_slug(page_url)
    return re.sub(r"[^a-z0-9]+", "_", dataset_slug.lower()).strip("_")


def _select_wizwand_metric_name(
    initial_results_payload: Any,
    protocol_metric: str,
    metric_terms: list[str],
) -> str:
    payload = (
        initial_results_payload if isinstance(initial_results_payload, dict) else {}
    )
    metrics = payload.get("metrics", [])
    for metric_payload in metrics if isinstance(metrics, list) else []:
        if not isinstance(metric_payload, dict):
            continue
        metric_name = str(metric_payload.get("name", "") or "").strip()
        normalized_metric_name = _normalize_benchmark_filter_text(metric_name)
        if not normalized_metric_name:
            continue
        if _wizwand_metric_conflicts_with_protocol(protocol_metric, normalized_metric_name):
            continue
        if any(
            term == normalized_metric_name
            or term in normalized_metric_name
            or normalized_metric_name in term
            for term in metric_terms
        ):
            return metric_name
    return ""


def _wizwand_metric_conflicts_with_protocol(
    protocol_metric: Any,
    normalized_metric_name: str,
) -> bool:
    normalized_protocol_metric = _normalize_benchmark_filter_text(protocol_metric)
    if not normalized_protocol_metric or not normalized_metric_name:
        return False

    protocol_is_error_metric = any(
        token in normalized_protocol_metric
        for token in ("rmsd", "rmse", "mae", "mse", "deviation", "loss", "error")
    )
    metric_is_correlation_view = any(
        token in normalized_metric_name
        for token in ("pearson", "spearman", "correlation", "corrcoef", "corr")
    )
    return protocol_is_error_metric and metric_is_correlation_view


def _score_wizwand_metric_semantic_confidence(
    protocol_metric: Any,
    matched_metric_name: Any,
) -> str:
    normalized_protocol_metric = _normalize_benchmark_filter_text(protocol_metric)
    normalized_metric_name = _normalize_benchmark_filter_text(matched_metric_name)
    if not normalized_protocol_metric or not normalized_metric_name:
        return "medium"

    protocol_is_error_metric = any(
        token in normalized_protocol_metric
        for token in ("rmsd", "rmse", "mae", "mse", "deviation", "loss", "error")
    )
    if not protocol_is_error_metric:
        return "medium"

    if any(
        token in normalized_metric_name
        for token in ("pearson", "spearman", "correlation", "corrcoef", "corr")
    ):
        return "low"
    if any(
        token in normalized_metric_name
        for token in ("jsd", "kl", "divergence")
    ):
        return "low"
    return "medium"


def _score_wizwand_task_semantic_confidence(
    *,
    benchmark_protocol: Optional[Dict[str, Any]] = None,
    task_name: Any,
    page_url: Any,
) -> str:
    protocol = benchmark_protocol if isinstance(benchmark_protocol, dict) else {}
    domain = str(protocol.get("domain", "") or "").strip()
    task = str(protocol.get("task", "") or "").strip()
    domain_pack = resolve_hypothesis_domain_pack(domain)
    task_text = _normalize_benchmark_filter_text(
        " ".join(str(part or "") for part in (task_name, page_url))
    )
    if not domain or not task or not task_text:
        return "medium"

    def _matches_any(aliases: tuple[str, ...] | list[str]) -> bool:
        for alias in aliases:
            normalized_alias = _normalize_benchmark_filter_text(
                str(alias or "").replace("-", " ")
            )
            if normalized_alias and normalized_alias in task_text:
                return True
        return False

    task_aliases = tuple(
        domain_pack.benchmark_candidate_task_aliases(
            task=task,
            provider="wizwand_task_slug",
        )
    )
    primary_alias_limit = domain_pack.benchmark_candidate_primary_alias_limit(
        task=task,
        provider="wizwand_task_slug",
    )
    if primary_alias_limit is None:
        primary_alias_limit = len(task_aliases)
    primary_aliases = task_aliases[:primary_alias_limit]
    secondary_aliases = task_aliases[primary_alias_limit:]
    if _matches_any(primary_aliases):
        return "medium"
    if _matches_any(secondary_aliases):
        return "low"
    if _matches_any(
        domain_pack.benchmark_candidate_adjacent_slug_hints(
            task=task,
            provider="wizwand_adjacent_slug",
        )
    ):
        return "low"

    other_task_aliases: list[str] = []
    known_task_aliases = (
        get_benchmark_profile(domain).get("task_aliases", [])
        if domain
        else []
    )
    for other_task in known_task_aliases:
        if other_task == task:
            continue
        other_task_aliases.extend(
            str(alias or "")
            for alias in domain_pack.benchmark_candidate_task_aliases(
                task=other_task,
                provider="wizwand_task_slug",
            )
        )
    if _matches_any(other_task_aliases):
        return "low"
    return "medium"


def _is_wizwand_oracle_method(method_name: Any) -> bool:
    return "oracle" in str(method_name or "").strip().lower()


def _extract_wizwand_candidates_from_page(
    *,
    page_url: str,
    benchmark_protocol: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    protocol = benchmark_protocol if isinstance(benchmark_protocol, dict) else {}
    protocol_metric = str(protocol.get("metric", "") or "").strip()
    metric_terms = _build_protocol_anchor_terms(protocol_metric)
    if not protocol_metric or not metric_terms:
        return []

    page_html = _fetch_wizwand_page_html(page_url)
    if not page_html:
        return []
    initial_results = _extract_wizwand_initial_results_payload(page_html)
    if not initial_results:
        return []
    matched_metric_name = _select_wizwand_metric_name(
        initial_results,
        protocol_metric,
        metric_terms,
    )
    if not matched_metric_name:
        return []

    dataset_name = _normalize_wizwand_dataset_name(page_url)
    rows_payload = initial_results.get("rows", [])
    if not dataset_name or not isinstance(rows_payload, list):
        return []

    task_confidence = _score_wizwand_task_semantic_confidence(
        benchmark_protocol=protocol,
        task_name=initial_results.get("taskName", ""),
        page_url=page_url,
    )
    metric_confidence = _score_wizwand_metric_semantic_confidence(
        protocol_metric,
        matched_metric_name,
    )
    candidates: List[Dict[str, Any]] = []
    seen_model_names: set[str] = set()
    for row in rows_payload:
        if not isinstance(row, dict):
            continue
        model_name = str(row.get("methodName", "") or "").strip()
        if not model_name or model_name in seen_model_names or _is_wizwand_oracle_method(
            model_name
        ):
            continue
        score = None
        metric_values = row.get("metricValues", {})
        if isinstance(metric_values, dict):
            score = metric_values.get(matched_metric_name)
        if score is None and matched_metric_name == str(
            initial_results.get("primaryMetricKey", "") or ""
        ).strip():
            score = row.get("primaryMetricValue")
        try:
            normalized_score = float(score)
        except (TypeError, ValueError):
            continue
        seen_model_names.add(model_name)
        candidates.append(
            {
                "model_name": model_name,
                "score": normalized_score,
                "metric": protocol_metric,
                "dataset": dataset_name,
                "split": "",
                "source_type": "structured_leaderboard",
                "source_url": page_url,
                "paper_doi": "",
                "table_locator": "wizwand_initial_results",
                "raw_evidence_excerpt": (
                    f"{matched_metric_name}: {normalized_score} on {dataset_name}"
                )[:280],
                "comparability": "exact",
                "confidence": _merge_confidence_levels(
                    metric_confidence,
                    task_confidence,
                ),
            }
        )
    return candidates


def extract_wizwand_benchmark_candidates_from_extraction_db(
    *,
    benchmark_protocol: Optional[Dict[str, Any]] = None,
    literature_review: str = "",
    extraction_db: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    payload = extraction_db if isinstance(extraction_db, dict) else {}
    detailed_extractions = (
        payload.get("detailed_extractions", [])
        if isinstance(payload.get("detailed_extractions", []), list)
        else []
    )
    urls: list[str] = []
    seen_urls: set[str] = set()
    for extraction in detailed_extractions:
        if not isinstance(extraction, dict):
            continue
        extracted_urls = _extract_wizwand_urls(
            extraction.get("url", ""),
            extraction.get("abstract", ""),
            extraction.get("performance", ""),
            extraction.get("data_requirements", ""),
            literature_review,
        )
        for url in extracted_urls:
            if url in seen_urls:
                continue
            seen_urls.add(url)
            urls.append(url)

    candidates: List[Dict[str, Any]] = []
    for url in urls:
        candidates.extend(
            _extract_wizwand_candidates_from_page(
                page_url=url,
                benchmark_protocol=benchmark_protocol,
            )
        )
    return candidates


def search_wizwand_benchmark_candidates(
    *,
    user_goal: str,
    domain: str,
    benchmark_protocol: Optional[Dict[str, Any]] = None,
    literature_review: str = "",
    extraction_db: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    _ = user_goal, domain
    extraction_candidates = extract_wizwand_benchmark_candidates_from_extraction_db(
        benchmark_protocol=benchmark_protocol,
        literature_review=literature_review,
        extraction_db=extraction_db,
    )
    if extraction_candidates:
        return extraction_candidates

    candidates: List[Dict[str, Any]] = []
    discovered_urls: tuple[str, ...] = ()
    page_urls: list[str] = list(
        _build_wizwand_shortlist_urls(
            benchmark_protocol=benchmark_protocol,
        )
    )
    if not page_urls:
        discovered_urls = _discover_wizwand_benchmark_urls(
            user_goal=user_goal,
            benchmark_protocol=benchmark_protocol,
            literature_review=literature_review,
        )
        page_urls.extend(discovered_urls)

    seen_urls: set[str] = set()
    for page_url in page_urls:
        if page_url in seen_urls:
            continue
        seen_urls.add(page_url)
        candidates.extend(
            _extract_wizwand_candidates_from_page(
                page_url=page_url,
                benchmark_protocol=benchmark_protocol,
            )
        )
    if candidates:
        return candidates

    if not discovered_urls:
        discovered_urls = _discover_wizwand_benchmark_urls(
            user_goal=user_goal,
            benchmark_protocol=benchmark_protocol,
            literature_review=literature_review,
        )

    for page_url in discovered_urls:
        if page_url in seen_urls:
            continue
        seen_urls.add(page_url)
        candidates.extend(
            _extract_wizwand_candidates_from_page(
                page_url=page_url,
                benchmark_protocol=benchmark_protocol,
            )
        )
    return candidates


def search_papers_with_code_benchmark_candidates(
    *,
    user_goal: str,
    domain: str,
    benchmark_protocol: Optional[Dict[str, Any]] = None,
    literature_review: str = "",
    extraction_db: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    _ = user_goal, domain
    extraction_candidates = extract_papers_with_code_benchmark_candidates_from_extraction_db(
        benchmark_protocol=benchmark_protocol,
        literature_review=literature_review,
        extraction_db=extraction_db,
    )
    if extraction_candidates:
        return extraction_candidates
    archive_candidates = extract_papers_with_code_benchmark_candidates_from_archive(
        benchmark_protocol=benchmark_protocol,
    )
    if archive_candidates:
        return archive_candidates
    online_search_entries = _build_pwc_search_extraction_entries(
        benchmark_protocol=benchmark_protocol,
    )
    if not online_search_entries:
        return []
    return extract_papers_with_code_benchmark_candidates_from_extraction_db(
        benchmark_protocol=benchmark_protocol,
        literature_review=literature_review,
        extraction_db={"detailed_extractions": online_search_entries},
    )


@lru_cache(maxsize=1)
def _pwc_archive_supports_parquet() -> bool:
    try:
        return importlib.import_module("pyarrow.parquet") is not None
    except Exception:
        return False


def _remember_pwc_archive_base_failure(base_url: Any) -> None:
    normalized_base = _normalize_hf_base_url(base_url)
    if not normalized_base:
        return
    with _PWC_ARCHIVE_BASE_FAILURES_LOCK:
        _PWC_ARCHIVE_BASE_FAILURES[normalized_base] = time.monotonic()


def _forget_pwc_archive_base_failure(base_url: Any) -> None:
    normalized_base = _normalize_hf_base_url(base_url)
    if not normalized_base:
        return
    with _PWC_ARCHIVE_BASE_FAILURES_LOCK:
        _PWC_ARCHIVE_BASE_FAILURES.pop(normalized_base, None)


def _iter_pwc_archive_base_urls() -> tuple[str, ...]:
    now = time.monotonic()
    healthy_bases: list[str] = []
    delayed_bases: list[str] = []
    with _PWC_ARCHIVE_BASE_FAILURES_LOCK:
        expired_bases = [
            base_url
            for base_url, failed_at in _PWC_ARCHIVE_BASE_FAILURES.items()
            if now - failed_at >= _PWC_ARCHIVE_BASE_FAILURE_TTL_SECONDS
        ]
        for base_url in expired_bases:
            _PWC_ARCHIVE_BASE_FAILURES.pop(base_url, None)
        for base_url in _PWC_ARCHIVE_BASE_URLS:
            normalized_base = _normalize_hf_base_url(base_url)
            if normalized_base in _PWC_ARCHIVE_BASE_FAILURES:
                delayed_bases.append(base_url)
            else:
                healthy_bases.append(base_url)
    ordered_bases = healthy_bases or delayed_bases
    return tuple(ordered_bases or _PWC_ARCHIVE_BASE_URLS)


@lru_cache(maxsize=8)
def _fetch_pwc_archive_parquet_urls(base_url: str) -> tuple[str, ...]:
    normalized_base = _normalize_hf_base_url(base_url)
    api_url = (
        f"{normalized_base}/api/datasets/{_PWC_ARCHIVE_DATASET_ID}/parquet"
    )
    response = requests.get(
        api_url,
        timeout=20,
        headers={"User-Agent": "Mozilla/5.0"},
    )
    response.raise_for_status()
    payload = response.json() if response.content else {}
    raw_urls = (
        payload.get("default", {}).get("train", [])
        if isinstance(payload.get("default", {}), dict)
        else []
    )
    normalized_urls: list[str] = []
    for raw_url in raw_urls if isinstance(raw_urls, list) else []:
        rewritten = _rewrite_hf_url_to_base(raw_url, normalized_base)
        if rewritten:
            normalized_urls.append(rewritten)
    return tuple(normalized_urls)


@lru_cache(maxsize=16)
def _download_pwc_archive_parquet_bytes(parquet_url: str) -> bytes:
    response = requests.get(
        parquet_url,
        timeout=90,
        headers={"User-Agent": "Mozilla/5.0"},
    )
    response.raise_for_status()
    return response.content


@lru_cache(maxsize=16)
def _load_pwc_archive_rows_from_parquet(parquet_url: str) -> tuple[dict[str, Any], ...]:
    try:
        import pyarrow.parquet as pq
    except Exception:
        return ()

    table = pq.read_table(
        io.BytesIO(_download_pwc_archive_parquet_bytes(parquet_url)),
        columns=["task", "synonyms", "datasets", "subtasks"],
    )
    rows = table.to_pylist()
    return tuple(row for row in rows if isinstance(row, dict))


@lru_cache(maxsize=16)
def _parquet_may_match_protocol(parquet_url: str, task_signature: tuple[str, ...]) -> bool:
    if not task_signature:
        return True
    try:
        import pyarrow.parquet as pq
    except Exception:
        return True

    parquet_file = pq.ParquetFile(
        io.BytesIO(_download_pwc_archive_parquet_bytes(parquet_url))
    )
    for batch in parquet_file.iter_batches(
        batch_size=64,
        columns=["task", "synonyms"],
    ):
        for row in batch.to_pylist():
            if not isinstance(row, dict):
                continue
            task_text = " ".join(
                part
                for part in [
                    str(row.get("task", "") or "").strip(),
                    " ".join(
                        str(item or "").strip() for item in row.get("synonyms", []) or []
                    ),
                ]
                if part
            )
            normalized_task_text = _normalize_benchmark_filter_text(task_text)
            if normalized_task_text and any(
                term in normalized_task_text for term in task_signature
            ):
                return True
    return False


def _iter_pwc_archive_dataset_entries(task_entry: Any) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    entry = task_entry if isinstance(task_entry, dict) else {}
    flattened: list[tuple[dict[str, Any], dict[str, Any]]] = []
    datasets = entry.get("datasets", [])
    if isinstance(datasets, list):
        for dataset_entry in datasets:
            if isinstance(dataset_entry, dict):
                flattened.append((entry, dataset_entry))
    subtasks = entry.get("subtasks", [])
    if isinstance(subtasks, list):
        for subtask in subtasks:
            flattened.extend(_iter_pwc_archive_dataset_entries(subtask))
    return flattened


def _select_matching_metric_value(
    metric_payload: Any,
    metric_terms: list[str],
) -> tuple[str, float] | None:
    metrics = metric_payload if isinstance(metric_payload, dict) else {}
    for metric_name, metric_value in metrics.items():
        if metric_value is None:
            continue
        normalized_name = _normalize_benchmark_filter_text(metric_name)
        if not normalized_name:
            continue
        if not any(
            term == normalized_name
            or term in normalized_name
            or normalized_name in term
            for term in metric_terms
        ):
            continue
        try:
            return str(metric_name or "").strip(), float(metric_value)
        except (TypeError, ValueError):
            continue
    return None


def _extract_pwc_archive_candidates_from_rows(
    rows: list[dict[str, Any]] | tuple[dict[str, Any], ...],
    *,
    benchmark_protocol: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    protocol = benchmark_protocol if isinstance(benchmark_protocol, dict) else {}
    task_terms = list(_build_archive_task_signature(protocol))
    dataset_terms = _build_protocol_anchor_terms(protocol.get("dataset_or_benchmark", ""))
    metric_terms = _build_protocol_anchor_terms(protocol.get("metric", ""))
    protocol_split = str(protocol.get("split_or_cutoff", "") or "").strip()

    candidates: List[Dict[str, Any]] = []
    seen_candidate_keys: set[tuple[str, str]] = set()

    for row in rows if isinstance(rows, (list, tuple)) else []:
        if not isinstance(row, dict):
            continue
        task_text = " ".join(
            part
            for part in [
                str(row.get("task", "") or "").strip(),
                " ".join(str(item or "").strip() for item in row.get("synonyms", []) or []),
            ]
            if part
        )
        normalized_task_text = _normalize_benchmark_filter_text(task_text)

        for task_entry, dataset_entry in _iter_pwc_archive_dataset_entries(row):
            dataset_name = str(dataset_entry.get("dataset", "") or "").strip()
            dataset_links = dataset_entry.get("dataset_links", [])
            dataset_link_urls = [
                str(link.get("url", "") or "").strip()
                for link in dataset_links if isinstance(link, dict)
            ] if isinstance(dataset_links, list) else []
            dataset_text = " ".join([dataset_name, *dataset_link_urls])
            normalized_dataset_text = _normalize_benchmark_filter_text(dataset_text)
            if task_terms and normalized_task_text and not any(
                term in normalized_task_text for term in task_terms
            ):
                nested_task_text = _normalize_benchmark_filter_text(
                    str(task_entry.get("task", "") or "").strip()
                )
                if not any(term in nested_task_text for term in task_terms):
                    continue
            if dataset_terms and not any(
                term in normalized_dataset_text for term in dataset_terms
            ):
                continue

            sota = dataset_entry.get("sota", {})
            rows_payload = sota.get("rows", []) if isinstance(sota, dict) else []
            for sota_row in rows_payload if isinstance(rows_payload, list) else []:
                if not isinstance(sota_row, dict):
                    continue
                matched_metric = _select_matching_metric_value(
                    sota_row.get("metrics", {}),
                    metric_terms,
                )
                if matched_metric is None:
                    continue
                matched_metric_name, score = matched_metric
                source_url = _select_non_empty_pwc_url(dataset_link_urls)
                model_name = str(
                    sota_row.get("model_name", "") or "papers_with_code_reference"
                ).strip() or "papers_with_code_reference"
                candidate_key = (source_url, model_name)
                if not source_url or candidate_key in seen_candidate_keys:
                    continue
                seen_candidate_keys.add(candidate_key)
                candidates.append(
                    {
                        "model_name": model_name,
                        "score": score,
                        "metric": str(protocol.get("metric", "") or "").strip(),
                        "dataset": str(protocol.get("dataset_or_benchmark", "") or "").strip(),
                        "split": "",
                        "source_type": "structured_leaderboard",
                        "source_url": source_url,
                        "paper_doi": "",
                        "table_locator": "pwc_archive_evaluation_tables",
                        "raw_evidence_excerpt": (
                            f"{matched_metric_name}: {score} on {dataset_name}"
                        )[:280],
                        "comparability": "exact" if not protocol_split else "partial",
                        "confidence": "medium",
                    }
                )
    return candidates


def _is_archive_base_level_failure(error: Exception) -> bool:
    return isinstance(error, requests.RequestException)


def extract_papers_with_code_benchmark_candidates_from_archive(
    *,
    benchmark_protocol: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    if not _pwc_archive_supports_parquet():
        return []
    protocol = benchmark_protocol if isinstance(benchmark_protocol, dict) else {}
    task_signature = _build_archive_task_signature(protocol)
    for base_url in _iter_pwc_archive_base_urls():
        try:
            parquet_urls = _fetch_pwc_archive_parquet_urls(base_url)
        except Exception as error:
            if _is_archive_base_level_failure(error):
                _remember_pwc_archive_base_failure(base_url)
            continue
        _forget_pwc_archive_base_failure(base_url)
        for parquet_url in parquet_urls:
            try:
                if not _parquet_may_match_protocol(parquet_url, task_signature):
                    continue
                rows = _load_pwc_archive_rows_from_parquet(parquet_url)
            except Exception as error:
                if _is_archive_base_level_failure(error):
                    _remember_pwc_archive_base_failure(base_url)
                    break
                continue
            candidates = _extract_pwc_archive_candidates_from_rows(
                rows,
                benchmark_protocol=protocol,
            )
            if candidates:
                return candidates
    return []


def extract_papers_with_code_benchmark_candidates_from_extraction_db(
    *,
    benchmark_protocol: Optional[Dict[str, Any]] = None,
    literature_review: str = "",
    extraction_db: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    protocol = benchmark_protocol if isinstance(benchmark_protocol, dict) else {}
    payload = extraction_db if isinstance(extraction_db, dict) else {}
    detailed_extractions = (
        payload.get("detailed_extractions", [])
        if isinstance(payload.get("detailed_extractions", []), list)
        else []
    )
    protocol_metric = str(protocol.get("metric", "") or "").strip()
    protocol_dataset = str(protocol.get("dataset_or_benchmark", "") or "").strip()
    protocol_split = str(protocol.get("split_or_cutoff", "") or "").strip()
    metric_terms = _build_protocol_anchor_terms(protocol_metric)
    dataset_terms = _build_protocol_anchor_terms(protocol_dataset)
    split_terms = _build_protocol_anchor_terms(protocol_split)

    candidates: List[Dict[str, Any]] = []
    seen_candidate_keys: set[tuple[str, str]] = set()

    for extraction in detailed_extractions:
        if not isinstance(extraction, dict):
            continue
        urls = _extract_papers_with_code_urls(
            extraction.get("url", ""),
            extraction.get("abstract", ""),
            extraction.get("performance", ""),
            extraction.get("data_requirements", ""),
            literature_review,
        )
        if not urls:
            continue

        raw_evidence_text = " ".join(
            str(extraction.get(field, "") or "").strip()
            for field in (
                "title",
                "performance",
                "data_requirements",
                "abstract",
            )
        )
        evidence_text = _normalize_benchmark_filter_text(raw_evidence_text)
        if not evidence_text:
            continue

        metric_anchored = bool(
            metric_terms and any(term in evidence_text for term in metric_terms)
        )
        dataset_anchored = bool(
            dataset_terms and any(term in evidence_text for term in dataset_terms)
        )
        if not metric_anchored or not dataset_anchored:
            continue

        score = _extract_score_near_metric(raw_evidence_text, metric_terms)
        if score is None:
            continue

        matched_split = ""
        if split_terms and any(term in evidence_text for term in split_terms):
            matched_split = protocol_split

        model_name = str(
            extraction.get("title", "") or "papers_with_code_reference"
        ).strip() or "papers_with_code_reference"
        for url in urls:
            candidate_key = (url, model_name)
            if candidate_key in seen_candidate_keys:
                continue
            seen_candidate_keys.add(candidate_key)
            candidates.append(
                {
                    "model_name": model_name,
                    "score": score,
                    "metric": protocol_metric,
                    "dataset": protocol_dataset,
                    "split": matched_split,
                    "source_type": "structured_leaderboard",
                    "source_url": url,
                    "paper_doi": "",
                    "table_locator": "paperswithcode_extraction",
                    "raw_evidence_excerpt": str(
                        extraction.get("performance", "")
                        or extraction.get("abstract", "")
                        or ""
                    ).strip()[:280],
                    "comparability": (
                        "exact" if matched_split or not protocol_split else "partial"
                    ),
                    "confidence": "medium",
                }
            )

    return candidates


def _benchmark_non_paper_reject_reason(paper: Any) -> str:
    normalized_paper = paper if isinstance(paper, dict) else {}
    title = _normalize_benchmark_filter_text(normalized_paper.get("title", ""))
    description = _normalize_benchmark_filter_text(
        normalized_paper.get("description", "")
    )
    url = str(normalized_paper.get("url", "") or "").strip().lower()
    combined_text = " ".join(part for part in (title, description) if part)

    if any(token in combined_text for token in _BENCHMARK_NON_PAPER_TEXT_TOKENS):
        return "non_paper_text"
    if any(token in url for token in _BENCHMARK_NON_PAPER_URL_TOKENS):
        return "non_paper_url"
    return ""


def _benchmark_title_content_mismatch_reject_reason(paper: Any) -> str:
    normalized_paper = paper if isinstance(paper, dict) else {}
    title_tokens = _tokenize_benchmark_filter_text(normalized_paper.get("title", ""))
    content_tokens = _tokenize_benchmark_filter_text(
        " ".join(
            part
            for part in (
                normalized_paper.get("abstract", ""),
                normalized_paper.get("description", ""),
            )
            if str(part or "").strip()
        )
    )
    if len(title_tokens) < 2 or len(content_tokens) < 3:
        return ""
    if title_tokens & content_tokens:
        return ""
    return "title_content_mismatch"


def _benchmark_missing_numeric_evidence_reject_reason(paper: Any) -> str:
    normalized_paper = paper if isinstance(paper, dict) else {}
    combined_text = _normalize_benchmark_filter_text(
        " ".join(
            part
            for part in (
                normalized_paper.get("title", ""),
                normalized_paper.get("abstract", ""),
                normalized_paper.get("description", ""),
            )
            if str(part or "").strip()
        )
    )
    if not combined_text:
        return ""
    if not any(token in combined_text for token in _BENCHMARK_METRIC_TEXT_TOKENS):
        return ""
    if re.search(r"\b\d+(?:\.\d+)?%?\b", combined_text):
        return ""
    return "missing_numeric_evidence"


def _benchmark_missing_dataset_anchor_reject_reason(paper: Any) -> str:
    normalized_paper = paper if isinstance(paper, dict) else {}
    combined_text = _normalize_benchmark_filter_text(
        " ".join(
            part
            for part in (
                normalized_paper.get("title", ""),
                normalized_paper.get("abstract", ""),
                normalized_paper.get("description", ""),
            )
            if str(part or "").strip()
        )
    )
    if not combined_text:
        return ""
    if not any(token in combined_text for token in _BENCHMARK_METRIC_TEXT_TOKENS):
        return ""
    if not re.search(r"\b\d+(?:\.\d+)?%?\b", combined_text):
        return ""
    if any(token in combined_text for token in _BENCHMARK_DATASET_ANCHOR_TOKENS):
        return ""
    return "missing_dataset_anchor"


def _filter_search_results_for_mode(
    papers: Any,
    search_mode: Any,
) -> list[dict[str, Any]]:
    normalized_papers = [
        paper for paper in (papers if isinstance(papers, list) else []) if isinstance(paper, dict)
    ]
    if _normalize_search_mode(search_mode) != BENCHMARK_SEARCH_MODE:
        return normalized_papers

    filtered_papers = []
    for paper in normalized_papers:
        if _benchmark_non_paper_reject_reason(paper):
            continue
        if _benchmark_title_content_mismatch_reject_reason(paper):
            continue
        filtered_papers.append(paper)
    return filtered_papers


def _literature_hard_reject_reason(extraction: Any) -> str:
    normalized_extraction = extraction if isinstance(extraction, dict) else {}
    raw_title = str(normalized_extraction.get("title", "") or "").strip()
    title = _normalize_benchmark_filter_text(raw_title)
    url = str(normalized_extraction.get("url", "") or "").strip().lower()
    combined_text = _normalize_benchmark_filter_text(
        " ".join(
            part
            for part in (
                normalized_extraction.get("title", ""),
                normalized_extraction.get("abstract", ""),
                normalized_extraction.get("description", ""),
                normalized_extraction.get("performance", ""),
            )
            if str(part or "").strip()
        )
    )

    if any(token in url for token in _LITERATURE_HARD_REJECT_URL_TOKENS):
        return "non_paper_url"
    if any(token in combined_text for token in _LITERATURE_HARD_REJECT_TEXT_TOKENS):
        return "non_paper_text"
    if re.match(r"^\d{4}/\d{2}/\d{2}\s*:", raw_title):
        return "lecture_style_title"
    if re.search(r"\blecture\s+\d+\b", title):
        return "lecture_style_title"
    return ""


class AdaptiveRateLimiter:
    """
    Adaptive rate limiter.
    Implements a token bucket, exponential backoff, and circuit-breaker mode.
    Supports concurrent access across multiple threads.
    """
    
    DEFAULT_RATES = LiteratureSearchConfig.DEFAULT_RATES or {
        SOURCE_ARXIV: {'rate': 0.33, 'capacity': 10},
        SOURCE_OPENALEX: {'rate': 2.0, 'capacity': 10},
        SOURCE_CROSSREF: {'rate': 1.5, 'capacity': 5},
        SOURCE_EUROPE_PMC: {'rate': 2.0, 'capacity': 10},
        SOURCE_DUCKDUCKGO: {'rate': 0.5, 'capacity': 10},
    }
    
    def __init__(self):
        self.lock = threading.Lock()
        self.buckets = {}
        self.failure_counts = {}
        self.consecutive_failures = {}
        self.circuit_open = {}
        self.circuit_open_time = {}
        self.base_delays = {}
        self.next_available_time = {}
        self.cooldown_until = {}
        self.min_intervals = {
            SOURCE_ARXIV: max(0.0, LiteratureSearchConfig.ARXIV_MIN_INTERVAL),
            SOURCE_OPENALEX: 0.0,
            SOURCE_CROSSREF: 0.0,
            SOURCE_EUROPE_PMC: 0.0,
            SOURCE_DUCKDUCKGO: 0.0,
        }
        self.CIRCUIT_RESET_TIME = LiteratureSearchConfig.CIRCUIT_RESET_TIME
        
        for source, config in self.DEFAULT_RATES.items():
            self.buckets[source] = {
                'rate': config['rate'],
                'capacity': config['capacity'],
                'tokens': config['capacity'],
                'last_update': time.time()
            }
            self.failure_counts[source] = 0
            self.consecutive_failures[source] = 0
            self.circuit_open[source] = False
            self.circuit_open_time[source] = 0
            self.next_available_time[source] = 0.0
            self.cooldown_until[source] = 0.0
    
    def is_circuit_open(self, source: str) -> bool:
        with self.lock:
            if source not in self.circuit_open:
                return False
            if self.circuit_open[source]:
                if time.time() - self.circuit_open_time[source] > self.CIRCUIT_RESET_TIME:
                    self.circuit_open[source] = False
                    self.consecutive_failures[source] = 0
                    return False
                return True
            return False
    
    def _refill_bucket(self, source: str):
        bucket = self.buckets.get(source)
        if not bucket:
            return
        
        now = time.time()
        elapsed = now - bucket['last_update']
        bucket['tokens'] = min(bucket['capacity'], bucket['tokens'] + elapsed * bucket['rate'])
        bucket['last_update'] = now
    
    def acquire(self, source: str, tokens: int = 1) -> bool:
        with self.lock:
            if source not in self.buckets:
                return True
            
            self._refill_bucket(source)
            bucket = self.buckets[source]
            
            if bucket['tokens'] >= tokens:
                bucket['tokens'] -= tokens
                return True
            
            return False

    def impose_cooldown(self, source: str, seconds: float):
        cooldown = max(0.0, float(seconds or 0.0))
        if cooldown <= 0:
            return

        with self.lock:
            now = time.time()
            next_allowed = now + cooldown
            self.cooldown_until[source] = max(self.cooldown_until.get(source, 0.0), next_allowed)
            self.next_available_time[source] = max(self.next_available_time.get(source, 0.0), next_allowed)
    
    def wait_if_needed(self, source: str):
        if source not in self.buckets:
            time.sleep(0.5)
            return
        
        if self.is_circuit_open(source):
            return
        
        import random
        while not self.acquire(source):
            # Base wait time = 1 / rate.
            base_wait = 1.0 / max(self.buckets.get(source, {}).get('rate', 0.33), 0.01)
            # Add ±20% random jitter to mimic natural request timing and reduce API fingerprinting risk.
            jitter = base_wait * random.uniform(0.8, 1.2)
            time.sleep(min(jitter, 2.0))
    
    def wait_if_needed(self, source: str):
        if source not in self.buckets:
            time.sleep(0.5)
            return

        if self.is_circuit_open(source):
            return

        import random
        while True:
            sleep_time = 0.0
            with self.lock:
                if source not in self.buckets:
                    return

                self._refill_bucket(source)
                bucket = self.buckets[source]
                now = time.time()
                next_slot = max(
                    self.next_available_time.get(source, 0.0),
                    self.cooldown_until.get(source, 0.0),
                )

                if bucket['tokens'] >= 1 and now >= next_slot:
                    bucket['tokens'] -= 1
                    self.next_available_time[source] = now + self.min_intervals.get(source, 0.0)
                    return

                token_wait = 0.0
                if bucket['tokens'] < 1:
                    token_wait = (1 - bucket['tokens']) / max(bucket.get('rate', 0.33), 0.01)
                schedule_wait = max(0.0, next_slot - now)
                sleep_time = max(token_wait, schedule_wait, 0.1)

            jitter = min(0.25, sleep_time * 0.1) * random.uniform(0.0, 1.0)
            time.sleep(min(sleep_time + jitter, 5.0))

    def record_failure(self, source: str):
        with self.lock:
            if source not in self.failure_counts:
                self.failure_counts[source] = 0
            self.failure_counts[source] += 1
            
            self.consecutive_failures[source] = self.consecutive_failures.get(source, 0) + 1
            
            if self.consecutive_failures[source] >= LiteratureSearchConfig.CIRCUIT_FAILURE_THRESHOLD:
                self.circuit_open[source] = True
                self.circuit_open_time[source] = time.time()
                print(f"   [Circuit Breaker] {source} disabled for {self.CIRCUIT_RESET_TIME}s due to consecutive failures")
            
            if source in self.buckets:
                self.buckets[source]['rate'] *= 0.8
                self.buckets[source]['capacity'] = max(1, int(self.buckets[source]['capacity'] * 0.8))
    
    def record_success(self, source: str):
        with self.lock:
            if source in self.failure_counts:
                self.failure_counts[source] = max(0, self.failure_counts[source] - 1)
            
            self.consecutive_failures[source] = 0
            
            if source in self.buckets:
                self.buckets[source]['rate'] = min(
                    self.DEFAULT_RATES.get(source, {}).get('rate', 1),
                    self.buckets[source]['rate'] * 1.1
                )
    
class HybridSearcher:
    def __init__(self, use_dense: bool = True):
        pass
    
    def _tokenize(self, text: str) -> List[str]:
        if not text:
            return []
        text = text.lower()
        tokens = re.findall(r'\b\w+\b', text)
        stop_words = {'the', 'a', 'an', 'and', 'or', 'but', 'in', 'on', 'at', 'to', 'for', 'of', 'with', 'by', 'is', 'are', 'was', 'were', 'be', 'been', 'being', 'have', 'has', 'had', 'do', 'does', 'did', 'will', 'would', 'could', 'should', 'may', 'might', 'must', 'shall', 'can', 'this', 'that', 'these', 'those', 'i', 'you', 'he', 'she', 'it', 'we', 'they', 'what', 'which', 'who', 'whom', 'whose', 'where', 'when', 'why', 'how', 'all', 'each', 'every', 'both', 'few', 'more', 'most', 'other', 'some', 'such', 'no', 'nor', 'not', 'only', 'own', 'same', 'so', 'than', 'too', 'very', 's', 't', 'just', 'don', 'now', 'our', 'their', 'from', 'as', 'into', 'through', 'during', 'before', 'after', 'above', 'below', 'between', 'under', 'again', 'further', 'then', 'once'}
        return [t for t in tokens if t not in stop_words and len(t) > 1]
    
    def _compute_tfidf_similarity(self, query: str, papers: List[Dict]) -> List[Tuple[int, float]]:
        if not papers:
            return []
        
        try:
            query_tokens = set(self._tokenize(query))
            if not query_tokens:
                return []
            
            doc_tokens_list = []
            for p in papers:
                title = p.get('title', '') or ''
                abstract = p.get('abstract') or ''
                doc_tokens_list.append(self._tokenize(title + ' ' + abstract))
            
            all_tokens = set()
            for tokens in doc_tokens_list:
                all_tokens.update(tokens)
            
            if not all_tokens:
                return []
            
            token_to_idx = {t: i for i, t in enumerate(all_tokens)}
            
            N = len(papers)
            idf = {}
            for token in all_tokens:
                doc_count = sum(1 for tokens in doc_tokens_list if token in tokens)
                idf[token] = math.log((N + 1) / (doc_count + 1)) + 1
            
            scores = []
            for doc_idx, tokens in enumerate(doc_tokens_list):
                doc_len = len(tokens)
                if doc_len == 0:
                    scores.append((doc_idx, 0.0))
                    continue
                
                tf = {}
                for t in tokens:
                    tf[t] = tf.get(t, 0) + 1
                
                tfidf_sum = 0.0
                for t in query_tokens:
                    if t in tf:
                        tf_norm = tf[t] / doc_len
                        tfidf_sum += tf_norm * idf.get(t, 0)
                
                scores.append((doc_idx, tfidf_sum))
            
            return sorted(scores, key=lambda x: -x[1])
        except Exception:
            return []
    
    def _compute_bm25(self, query: str, papers: List[Dict], k1: float = 1.5, b: float = 0.75) -> List[Tuple[int, float]]:
        if not papers:
            return []
        
        doc_tokens = []
        for p in papers:
            title = p.get('title', '') or ''
            abstract = p.get('abstract') or ''
            combined = title + ' ' + abstract
            doc_tokens.append(self._tokenize(combined))
        
        N = len(papers)
        doc_lengths = [len(dt) for dt in doc_tokens]
        avgdl = sum(doc_lengths) / N if doc_lengths else 1
        
        doc_freqs = {}
        for dt in doc_tokens:
            for word in set(dt):
                doc_freqs[word] = doc_freqs.get(word, 0) + 1
        
        query_tokens = self._tokenize(query)
        
        scores = []
        for idx, (doc, dt) in enumerate(zip(papers, doc_tokens)):
            score = 0
            doc_len = doc_lengths[idx]
            
            for word in query_tokens:
                if word in dt:
                    tf = dt.count(word)
                    df = doc_freqs.get(word, 0)
                    idf = math.log((N - df + 0.5) / (df + 0.5) + 1)
                    
                    tf_component = (tf * (k1 + 1)) / (tf + k1 * (1 - b + b * doc_len / avgdl))
                    score += idf * tf_component
            
            scores.append((idx, score))
        
        return sorted(scores, key=lambda x: -x[1])
    
    def _compute_dense(self, query: str, papers: List[Dict]) -> List[Tuple[int, float]]:
        return self._compute_tfidf_similarity(query, papers)
    
    def _reciprocal_rank_fusion(
        self,
        *result_lists,
        k: int = 60,
        weights: Optional[List[float]] = None,
    ) -> List[Tuple[int, float]]:
        source_weights = list(weights) if weights is not None else [1.0] * len(result_lists)
        if len(source_weights) != len(result_lists):
            raise ValueError("RRF weights must match the number of result lists")

        active_sources = []
        for results, raw_weight in zip(result_lists, source_weights):
            try:
                weight = float(raw_weight)
            except (TypeError, ValueError) as exc:
                raise ValueError("RRF weights must be finite non-negative numbers") from exc
            if not math.isfinite(weight) or weight < 0:
                raise ValueError("RRF weights must be finite non-negative numbers")
            if results and weight > 0:
                active_sources.append((results, weight))

        if not active_sources:
            return []

        mean_active_weight = sum(weight for _, weight in active_sources) / len(active_sources)
        scores = {}
        for results, weight in active_sources:
            normalized_weight = weight / mean_active_weight
            for rank, (doc_id, _) in enumerate(results):
                scores[doc_id] = scores.get(doc_id, 0) + normalized_weight / (rank + k)
        
        return sorted(scores.items(), key=lambda x: -x[1])
    
    def _citation_boost(self, results: List[Tuple[int, float]], papers: List[Dict], boost_factor: float = 0.2) -> List[Tuple[int, float]]:
        if not results:
            return results
        
        max_citations = max((_safe_float(papers[i].get('citation_count', 0), 0.0) for i, _ in results), default=1.0)
        
        boosted = []
        for doc_id, score in results:
            citations = _safe_float(papers[doc_id].get('citation_count', 0), 0.0)
            citation_norm = citations / max_citations if max_citations > 0 else 0
            new_score = score * (1 + boost_factor * citation_norm)
            boosted.append((doc_id, new_score))
        
        return sorted(boosted, key=lambda x: -x[1])
    
    def search(self, query: str, papers: List[Dict], top_k: int = 100, 
               bm25_weight: float = 0.4, dense_weight: float = 0.4, citation_weight: float = 0.2) -> List[Dict]:
        if not papers:
            return []
        
        bm25_results = self._compute_bm25(query, papers)
        dense_results = self._compute_dense(query, papers)
        
        if not dense_results:
            bm25_weight = 1.0
            dense_weight = 0.0
        
        fused = self._reciprocal_rank_fusion(
            bm25_results,
            dense_results,
            weights=[bm25_weight, dense_weight],
        )
        
        fused = self._citation_boost(fused, papers, citation_weight)
        
        top_results = []
        seen_titles = set()
        for doc_id, score in fused:
            if len(top_results) >= top_k:
                break
            
            paper = papers[doc_id]
            title = paper.get('title', '').lower()
            
            if title in seen_titles:
                continue
            seen_titles.add(title)
            
            top_results.append({**paper, 'hybrid_score': score})
        
        return top_results


class ProactiveDeduplicator:
    """
    Proactive deduplicator that removes duplicates during retrieval in real time.
    Supports multi-level deduplication: exact ID matching -> fuzzy title matching.
    Supports concurrent access across multiple threads.
    """
    
    JACCARD_THRESHOLD = LiteratureSearchConfig.DEDUP_JACCARD_THRESHOLD
    EDIT_DISTANCE_THRESHOLD = LiteratureSearchConfig.DEDUP_EDIT_DISTANCE_THRESHOLD
    MIN_TITLE_LEN_DIFF = LiteratureSearchConfig.DEDUP_MIN_TITLE_LEN_DIFF
    
    def __init__(self, use_semantic: bool = True):
        self.lock = threading.Lock()
        self.seen_papers = {}
        self.seen_titles = {}
        self.seen_simhash = {}
    
    def _normalize_title(self, title: str) -> str:
        """Normalize a title by removing case, punctuation, and spacing differences."""
        if not title:
            return ""
        t = title.lower()
        t = re.sub(r'[^\w\s]', '', t)  # Remove punctuation.
        t = re.sub(r'\s+', '', t)       # Remove whitespace.
        return t
    
    def _compute_simhash(self, text: str) -> str:
        """Compute a lightweight SimHash-style text fingerprint."""
        if not text:
            return ""
        n = 3
        ngrams = [text[i:i+n] for i in range(max(0, len(text)-n+1))]
        return hashlib.md5(str(ngrams).encode()).hexdigest()[:12]
    
    def _extract_arxiv_id(self, url: str) -> Optional[str]:
        """Extract an arXiv ID from multiple supported URL formats."""
        if not url:
            return None
        # Match: arXiv:2101.12345, https://arxiv.org/abs/2101.12345, or 2101.12345.
        patterns = [
            r'arXiv[:\.](\d+\.\d+)',
            r'arxiv\.org/abs/(\d+\.\d+)',
            r'arxiv\.org/pdf/(\d+\.\d+)',
            r'(\d{4}\.\d{4,5})'  # year.identifier
        ]
        for p in patterns:
            match = re.search(p, url, re.IGNORECASE)
            if match:
                return match.group(1)
        return None
    
    def _extract_doi(self, url: str) -> Optional[str]:
        """Extract a DOI."""
        if not url:
            return None
        doi_match = re.search(r'10\.\d{4,9}/[-._;()/:A-Z0-9]+', url, re.IGNORECASE)
        if doi_match:
            return doi_match.group(0).lower()
        return None
    
    def _jaccard_similarity(self, s1: str, s2: str) -> float:
        """Compute Jaccard similarity."""
        if not s1 or not s2:
            return 0.0
        set1 = set(s1)
        set2 = set(s2)
        if not set1 or not set2:
            return 0.0
        return len(set1 & set2) / len(set1 | set2)
    
    def _edit_distance(self, s1: str, s2: str) -> int:
        """Compute edit distance."""
        if len(s1) < len(s2):
            return self._edit_distance(s2, s1)
        if len(s2) == 0:
            return len(s1)
        
        previous_row = range(len(s2) + 1)
        for i, c1 in enumerate(s1):
            current_row = [i + 1]
            for j, c2 in enumerate(s2):
                insertions = previous_row[j + 1] + 1
                deletions = current_row[j] + 1
                substitutions = previous_row[j] + (c1 != c2)
                current_row.append(min(insertions, deletions, substitutions))
            previous_row = current_row
        return previous_row[-1]
    
    def check_and_add(self, paper: Dict) -> Tuple[bool, Optional[str], Optional[Dict]]:
        """
        Check whether a paper is a duplicate. If so, record the reason and discard it.
        Returns: (is_duplicate: bool, duplicate_reason: str/None, duplicate_of: Dict/None)
        """
        title = paper.get('title', '')
        url = paper.get('url', '')
        
        if not title:
            return (False, "no_title", None)
        
        norm_title = self._normalize_title(title)
        if len(norm_title) < 5:
            return (False, "title_too_short", None)
        
        with self.lock:
            identifier_matches: list[tuple[str, str]] = []

            # 1. Exact identifier match
            arxiv_id = str(paper.get("arxiv_id") or "") or self._extract_arxiv_id(url)
            if arxiv_id:
                identifier_matches.append((arxiv_id, f"arXiv:{arxiv_id}"))
            
            # 2. Exact DOI match
            doi = str(paper.get("doi") or "") or self._extract_doi(url)
            if doi:
                identifier_matches.append((doi, f"DOI:{doi}"))

            pmid = str(paper.get("pmid") or "").strip()
            if pmid:
                pmid_key = f"pmid:{pmid}"
                identifier_matches.append((pmid_key, pmid_key))

            pmcid = str(paper.get("pmcid") or "").strip()
            if pmcid:
                pmcid_key = f"pmcid:{pmcid}"
                identifier_matches.append((pmcid_key, pmcid_key))

            has_strong_identifier = bool(identifier_matches)
            for storage_key, reason in identifier_matches:
                if storage_key in self.seen_papers:
                    return True, reason, self.seen_papers[storage_key]
            
            # 3. Exact normalized-title match
            if norm_title in self.seen_titles:
                return True, "title_exact", self.seen_titles[norm_title]
            
            simhash = self._compute_simhash(norm_title)
            if not has_strong_identifier:
                # Only fall back to approximate title dedup when the paper lacks stable IDs.
                if simhash in self.seen_simhash:
                    existing = self.seen_simhash[simhash]
                    existing_norm = self._normalize_title(existing.get('title', ''))
                    if self._jaccard_similarity(norm_title, existing_norm) > self.JACCARD_THRESHOLD:
                        return True, "simhash_similar", existing
                
                # 5. Title edit-distance check against a small window of recent candidates
                recent_limit = 50
                seen_items = list(self.seen_titles.items())[-recent_limit:]
                for seen_norm, seen_paper in seen_items:
                    len_diff = abs(len(norm_title) - len(seen_norm))
                    if len_diff > self.MIN_TITLE_LEN_DIFF:
                        continue
                    if self._edit_distance(norm_title, seen_norm) < self.EDIT_DISTANCE_THRESHOLD:
                        return True, "edit_distance", seen_paper
            
            # Not a duplicate; record and keep it
            for storage_key, _ in identifier_matches:
                self.seen_papers[storage_key] = paper
            self.seen_titles[norm_title] = paper
            if simhash:
                self.seen_simhash[simhash] = paper
            
            return False, None, None
    
class ResearchHistory:
    """
    Retrieval history system for cross-session deduplication.
    Every retrieval compares against prior history to avoid reprocessing papers that were already seen.
    """
    
    def __init__(self, history_file="literature_history.jsonl"):
        self.history_file = history_file
        self.history = self._load_history()
    
    def _load_history(self) -> List[Dict]:
        """Load historical retrieval records."""
        if not os.path.exists(self.history_file):
            return []
        try:
            with open(self.history_file, 'r', encoding='utf-8') as f:
                lines = f.readlines()
                return [json.loads(line) for line in lines if line.strip()]
        except Exception as e:
            print(f"Warning: Failed to load history: {e}")
            return []
    
    def _normalize_for_history(self, paper: Dict) -> str:
        """Normalize a paper record for history matching."""
        title = paper.get('title', '').lower()
        title = re.sub(r'[^\w\s]', '', title)
        
        arxiv_id = str(paper.get("arxiv_id") or "").strip() or None
        doi = str(paper.get("doi") or "").strip().lower() or None
        pmid = str(paper.get("pmid") or "").strip() or None
        pmcid = str(paper.get("pmcid") or "").strip() or None
        url = paper.get('url', '')
        if not arxiv_id and url:
            match = re.search(r'(\d{4}\.\d{4,5})', url)
            if match:
                arxiv_id = match.group(1)
        
        return json.dumps({
            'title_norm': title,
            'arxiv_id': arxiv_id,
            'doi': doi,
            'pmid': pmid,
            'pmcid': pmcid,
            'year': paper.get('year')
        }, sort_keys=True)
    
    def check_duplicate(self, paper: Dict) -> Tuple[bool, Optional[Dict]]:
        """
        Check whether a paper already exists in the history store.
        Returns: (is_duplicate, duplicate_info)
        """
        paper_key = self._normalize_for_history(paper)
        
        for hist in self.history:
            # Compare normalized titles.
            title_norm = paper.get('title', '').lower()
            title_norm = re.sub(r'[^\w\s]', '', title_norm)
            
            if hist.get('title_norm') == title_norm:
                return True, hist
            
            # Compare arXiv IDs.
            arxiv_id = str(paper.get("arxiv_id") or "").strip()
            url = paper.get('url', '')
            if not arxiv_id and url:
                match = re.search(r'(\d{4}\.\d{4,5})', url)
                if match:
                    arxiv_id = match.group(1)
            if arxiv_id and hist.get('arxiv_id') == arxiv_id:
                return True, hist

            doi = str(paper.get("doi") or "").strip().lower()
            if doi and hist.get("doi") == doi:
                return True, hist

            pmid = str(paper.get("pmid") or "").strip()
            if pmid and hist.get("pmid") == pmid:
                return True, hist

            pmcid = str(paper.get("pmcid") or "").strip()
            if pmcid and hist.get("pmcid") == pmcid:
                return True, hist
        
        return False, None
    
    def add_to_history(self, paper: Dict, topic: str, extraction: Optional[Dict] = None):
        """Add a paper to the history store."""
        entry = {
            'timestamp': datetime.now().isoformat(),
            'topic': topic,
            'title': paper.get('title', ''),
            'title_norm': paper.get('title', '').lower(),
            'year': paper.get('year'),
            'url': paper.get('url', ''),
            'source': paper.get('source', ''),
            'doi': str(paper.get("doi") or "").strip().lower(),
            'pmid': str(paper.get("pmid") or "").strip(),
            'pmcid': str(paper.get("pmcid") or "").strip(),
            'arxiv_id': None,
            'extraction': extraction  # Store extracted metadata.
        }
        
        # Extract arXiv ID.
        url = paper.get('url', '')
        if paper.get("arxiv_id"):
            entry["arxiv_id"] = str(paper.get("arxiv_id"))
        elif url:
            match = re.search(r'(\d{4}\.\d{4,5})', url)
            if match:
                entry['arxiv_id'] = match.group(1)
        
        # Append to the history file.
        try:
            with open(self.history_file, 'a', encoding='utf-8') as f:
                f.write(json.dumps(entry, ensure_ascii=False) + '\n')
            self.history.append(entry)
        except Exception as e:
            print(f"Warning: Failed to save to history: {e}")
    
class LibrarianAgent(BaseAgent):
    DEFAULT_MIN_PAPERS = LiteratureSearchConfig.MIN_PAPERS
    DEFAULT_MAX_PAPERS = LiteratureSearchConfig.MAX_PAPERS
    DEFAULT_BATCH_SIZE = LiteratureSearchConfig.BATCH_SIZE
    
    USE_PARALLEL_MODE = LiteratureSearchConfig.USE_PARALLEL_SEARCH
    MAX_PARALLEL_WORKERS = LiteratureSearchConfig.MAX_PARALLEL_WORKERS
    EXTRACTION_FIELDS = [
        "core_problem",      # Core problem being addressed.
        "proposed_method",   # Proposed method.
        "key_innovation",    # Key innovation.
        "limitations",       # Known limitations.
        "performance",       # Performance metrics, when available.
        "data_requirements"  # Data requirements.
    ]
    
    def __init__(self):
        super().__init__(
            name="Librarian", 
            role=get_role("librarian")
        )
        self.hybrid_searcher = HybridSearcher(use_dense=True)
        self.deduplicator = ProactiveDeduplicator()
        self.history = ResearchHistory()
        self.rate_limiter = AdaptiveRateLimiter()
        self._source_execution_locks = {SOURCE_ARXIV: threading.Lock()}
        self.paper_connectors = build_default_paper_connectors(
            source_execution_locks=self._source_execution_locks
        )
        self.current_domain = "unknown"

        self.enabled_sources = self._resolve_enabled_sources()
        
        self.domain_filter = None
        self.semantic_filter = SemanticFilter()
        self.citation_expander = CitationExpander()
        self.last_candidate_pressure_report: Dict[str, Any] = {}

    def _init_candidate_pressure_report(
        self,
        *,
        topic: str,
        search_mode: str,
        max_papers: int,
        enabled_sources: List[str],
        used_parallel: bool,
    ) -> Dict[str, Any]:
        return {
            "topic": topic,
            "search_mode": _normalize_search_mode(search_mode),
            "max_papers": max(0, _safe_int(max_papers, 0)),
            "used_parallel": bool(used_parallel),
            "enabled_sources": list(enabled_sources),
            "per_query": [],
            "global": {
                "total_retrieved": 0,
                "duplicates_removed": 0,
                "history_duplicates_removed": 0,
                "unique_kept_before_prescreen": 0,
                "pre_screen_removed": 0,
                "after_pre_screen": 0,
                "pre_relevance_removed": 0,
                "after_pre_relevance_gate": 0,
                "selected_for_extraction": 0,
                "retrieved_by_source": {source: 0 for source in enabled_sources},
                "selected_by_source": {},
                "selected_by_query": {},
            },
        }

    def _make_candidate_pressure_query_entry(
        self,
        *,
        query_index: int,
        query: str,
        params: Dict[str, Any],
        enabled_sources: List[str],
    ) -> Dict[str, Any]:
        return {
            "query_index": max(1, _safe_int(query_index, 1)),
            "query": str(query or "").strip(),
            "limit": max(0, _safe_int(params.get("limit"), 0)),
            "sort": str(params.get("sort") or "relevance"),
            "year_from": params.get("year_from"),
            "year_to": params.get("year_to"),
            "description": str(params.get("desc") or "").strip(),
            "retrieved_after_filters": 0,
            "duplicates_removed": 0,
            "history_duplicates_removed": 0,
            "unique_kept": 0,
            "retrieved_by_source": {source: 0 for source in enabled_sources},
        }

    def _finalize_candidate_pressure_report(
        self,
        report: Dict[str, Any],
        *,
        kept_before_prescreen: List[Dict[str, Any]],
        pre_screened: List[Dict[str, Any]],
        pre_relevance_kept: List[Dict[str, Any]],
        selected: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        if not isinstance(report, dict):
            return {}

        global_stats = (
            report.get("global", {})
            if isinstance(report.get("global", {}), dict)
            else {}
        )
        global_stats["unique_kept_before_prescreen"] = len(
            kept_before_prescreen if isinstance(kept_before_prescreen, list) else []
        )
        global_stats["after_pre_screen"] = len(
            pre_screened if isinstance(pre_screened, list) else []
        )
        global_stats["pre_screen_removed"] = max(
            0,
            global_stats["unique_kept_before_prescreen"] - global_stats["after_pre_screen"],
        )
        global_stats["after_pre_relevance_gate"] = len(
            pre_relevance_kept if isinstance(pre_relevance_kept, list) else []
        )
        global_stats["pre_relevance_removed"] = max(
            0,
            global_stats["after_pre_screen"] - global_stats["after_pre_relevance_gate"],
        )
        global_stats["selected_for_extraction"] = len(
            selected if isinstance(selected, list) else []
        )

        selected_by_source: Dict[str, int] = {}
        selected_by_query: Dict[str, int] = {}
        for paper in selected if isinstance(selected, list) else []:
            source = str(paper.get("source") or "unknown").strip() or "unknown"
            selected_by_source[source] = selected_by_source.get(source, 0) + 1
            query_label = str(
                paper.get("retrieval_query_text")
                or f"query_{_safe_int(paper.get('retrieval_query_index'), 0)}"
            ).strip()
            if query_label:
                selected_by_query[query_label] = selected_by_query.get(query_label, 0) + 1
        global_stats["selected_by_source"] = selected_by_source
        global_stats["selected_by_query"] = selected_by_query
        report["global"] = global_stats

        per_query_items = report.get("per_query", [])
        selected_items = selected if isinstance(selected, list) else []
        selected_by_query_index = {
            _safe_int(paper.get("retrieval_query_index"), 0): 0
            for paper in selected_items
        }
        for paper in selected_items:
            query_index = _safe_int(paper.get("retrieval_query_index"), 0)
            if query_index > 0:
                selected_by_query_index[query_index] = selected_by_query_index.get(query_index, 0) + 1
        for item in per_query_items if isinstance(per_query_items, list) else []:
            if not isinstance(item, dict):
                continue
            item["selected_for_extraction"] = selected_by_query_index.get(
                _safe_int(item.get("query_index"), 0),
                0,
            )
        return report

    def _emit_candidate_pressure_report(self, report: Dict[str, Any]) -> None:
        if not isinstance(report, dict):
            return
        per_query = report.get("per_query", [])
        global_stats = report.get("global", {})
        print("\n[Candidate Pressure]")
        for item in per_query if isinstance(per_query, list) else []:
            if not isinstance(item, dict):
                continue
            source_counts = item.get("retrieved_by_source", {})
            print(
                "   "
                f"Q{_safe_int(item.get('query_index'), 0)} kept "
                f"{_safe_int(item.get('unique_kept'), 0)} unique / "
                f"removed {_safe_int(item.get('duplicates_removed'), 0)} duplicates"
                f" / sources={dict(source_counts) if isinstance(source_counts, dict) else {}}"
            )
        print(
            "   "
            f"Before pre-screen: {_safe_int(global_stats.get('unique_kept_before_prescreen'), 0)}"
            f", after pre-screen: {_safe_int(global_stats.get('after_pre_screen'), 0)}"
            f", after pre-relevance: {_safe_int(global_stats.get('after_pre_relevance_gate'), 0)}"
            f", selected: {_safe_int(global_stats.get('selected_for_extraction'), 0)}"
        )

    def search_papers_with_code_benchmark_candidates(
        self,
        *,
        user_goal: str,
        domain: str,
        benchmark_protocol: Optional[Dict[str, Any]] = None,
        literature_review: str = "",
        extraction_db: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        return search_papers_with_code_benchmark_candidates(
            user_goal=user_goal,
            domain=domain,
            benchmark_protocol=benchmark_protocol,
            literature_review=literature_review,
            extraction_db=extraction_db,
        )

    def search_wizwand_benchmark_candidates(
        self,
        *,
        user_goal: str,
        domain: str,
        benchmark_protocol: Optional[Dict[str, Any]] = None,
        literature_review: str = "",
        extraction_db: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        return search_wizwand_benchmark_candidates(
            user_goal=user_goal,
            domain=domain,
            benchmark_protocol=benchmark_protocol,
            literature_review=literature_review,
            extraction_db=extraction_db,
        )

    def _resolve_enabled_sources(
        self,
        search_mode: str = LITERATURE_SEARCH_MODE,
        domain: Optional[str] = None,
    ) -> List[str]:
        source_order = _SEARCH_MODE_SOURCE_ORDERS[
            _normalize_search_mode(search_mode)
        ]
        resolved_domain = str(domain or self.current_domain or "unknown").strip().lower()
        enabled_sources = []
        for source in source_order:
            if source == SOURCE_ARXIV and not LiteratureSearchConfig.ARXIV_ENABLED:
                continue
            connector = self.paper_connectors.get(source)
            if connector and not connector.is_enabled_for(
                search_mode=_normalize_search_mode(search_mode),
                domain=resolved_domain,
            ):
                continue
            enabled_sources.append(source)
        return enabled_sources
        
    def _generate_dynamic_search_params(self, query_index: int, total_queries: int) -> Dict:
        """
        Dynamically adjust retrieval parameters to increase diversity.
        Each query uses a different limit, sort strategy, or year range.
        """
        current_year = datetime.now().year
        
        params_list = [
            {'limit': 15, 'sort': 'relevance', 'year_from': None, 'year_to': None, 'desc': 'Baseline: relevance'},
            {'limit': 20, 'sort': 'relevance', 'year_from': None, 'year_to': None, 'desc': 'Expand: more results'},
            {'limit': 15, 'sort': 'publishedDate', 'year_from': current_year - 1, 'year_to': None, 'desc': 'Recent: last year'},
            {'limit': 20, 'sort': 'citedBy', 'year_from': None, 'year_to': None, 'desc': 'Citations: high impact'},
            {'limit': 25, 'sort': 'relevance', 'year_from': current_year - 2, 'year_to': None, 'desc': 'Recent 2 years'},
            {'limit': 15, 'sort': 'citedBy', 'year_from': current_year - 3, 'year_to': current_year - 1, 'desc': 'Past: rising stars'},
            {'limit': 20, 'sort': 'relevance', 'year_from': None, 'year_to': current_year - 3, 'desc': 'Classic: older but relevant'},
        ]
        
        idx = query_index % len(params_list)
        return params_list[idx]
    
    def _apply_year_filter(self, papers: List[Dict], year_from: Optional[int] = None, year_to: Optional[int] = None) -> List[Dict]:
        if year_from is None and year_to is None:
            return papers
        
        filtered = []
        for p in papers:
            year = _safe_int(p.get('year'), 0)
            if year <= 0:
                continue
            if year_from is not None and year < year_from:
                continue
            if year_to is not None and year > year_to:
                continue
            filtered.append(p)
        
        return filtered
    
    def _generate_keywords(self, topic: str) -> str:
        prompt = f"""
        Extract critical English search keywords (max 5) from the following AI for Science (AI4S) research goal.
        
        Goal: "{topic}"
        
        Output only the keywords separated by space. 
        Example: density functional theory equivariant neural networks molecular dynamics
        """
        try:
            response = self._literature_llm_chat(
                system_prompt="You are an AI4S keyword extractor.", 
                user_prompt=prompt, 
                temperature=0.1, 
                max_retries=2,
                model=Config.FAST_MODEL_NAME
            )
            if not response: raise Exception("LLM returned None")
            
            keywords = response.replace('"', '').replace('\n', ' ').strip()
            return keywords
        except:
            return topic

    def _generate_multi_strategy_queries(self, topic: str) -> List[str]:
        """
        Generate multi-strategy search queries to broaden retrieval coverage.
        """
        # Base keywords.
        base_keywords = self._generate_keywords(topic)
        queries = [base_keywords]
        
        # Try generating keyword variants.
        prompt = f"""
        Generate 3-5 alternative search query variations for the following AI4S research topic.
        Include: synonyms, related terms, and sub-fields.
        
        Topic: {topic}
        
        Output one query per line. Each query should be 2-6 words.
        Example:
        equivariant graph neural networks protein structure
        geometric deep learning molecular dynamics
        transformer protein folding
        """
        try:
            response = self._literature_llm_chat(
                system_prompt="You are an AI4S keyword variation generator.",
                user_prompt=prompt,
                temperature=0.3,
                max_retries=1,
                model=Config.FAST_MODEL_NAME
            )
            if response:
                # Parse each line as an independent query.
                lines = [l.strip() for l in response.split('\n') if l.strip()]
                queries.extend(lines[:2])  # Add at most two variants to limit API calls.
        except:
            pass
        
        # Deduplicate.
        return list(dict.fromkeys(queries))

    def _literature_llm_chat(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float | None = None,
        max_retries: int = 5,
        model: str | None = None,
        timeout: int | None = None,
    ):
        return self.llm.chat(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=temperature,
            max_retries=max_retries,
            model=model,
            timeout=timeout,
            error_mode="brief",
            retry_notice="发生错误，正在重试",
            failure_notice="发生错误，本次文献请求失败",
        )

    def search_and_verify(self, topic, n_papers=5):
        """
        Legacy method kept for backward compatibility.
        """
        search_query = self._generate_keywords(topic)
        print(f"Keywords: '{search_query}'")

        papers = self._proactive_search(
            topic,
            min_papers=n_papers,
            max_papers=max(n_papers * 2, n_papers),
            search_queries=[search_query],
            search_mode=LITERATURE_SEARCH_MODE,
        )

        if not papers:
            print("Retry with simplified keywords...")
            simple_keywords = " ".join(search_query.split()[:2])
            papers = self._proactive_search(
                topic,
                min_papers=n_papers,
                max_papers=max(n_papers * 2, n_papers),
                search_queries=[simple_keywords],
                search_mode=LITERATURE_SEARCH_MODE,
            )

        if not papers:
            return "No relevant papers found from configured literature sources."
        
        ranked_papers = self._rank_papers(papers, n_papers)
        formatted = self._format_papers(ranked_papers)
        
        summary = self._summarize_knowledge(topic, formatted)
        
        return summary

    def _search_source(
        self,
        source: str,
        query: str,
        *,
        limit: int,
        sort: str = "relevance",
        domain: Optional[str] = None,
    ) -> List[Dict]:
        connector = self.paper_connectors.get(source)
        if not connector:
            return []
        return connector.search(
            query,
            limit=limit,
            sort=sort,
            domain=str(domain or self.current_domain or "unknown"),
        )

    def _paper_needs_metadata_repair(self, paper: Dict[str, Any]) -> bool:
        return any(
            not str(paper.get(field) or "").strip()
            for field in ("doi", "year", "journal", "abstract")
        )

    def _merge_missing_paper_fields(
        self,
        paper: Dict[str, Any],
        candidate: Dict[str, Any],
    ) -> Dict[str, Any]:
        merged = dict(paper)
        if not isinstance(candidate, dict) or not candidate:
            return merged

        scalar_fields = (
            "id",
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
        )
        list_fields = ("authors", "publication_types", "concepts")

        for field in scalar_fields:
            current_value = merged.get(field)
            candidate_value = candidate.get(field)
            if current_value in (None, "", [], {}):
                if candidate_value not in (None, "", [], {}):
                    merged[field] = candidate_value

        for field in list_fields:
            current_value = merged.get(field)
            candidate_value = candidate.get(field)
            if not current_value and candidate_value:
                merged[field] = list(candidate_value)

        merged.setdefault("metadata_sources", [])
        candidate_source = str(candidate.get("source") or "").strip()
        if candidate_source and candidate_source != merged.get("source"):
            existing_sources = [
                str(item).strip()
                for item in merged.get("metadata_sources", [])
                if str(item).strip()
            ]
            if candidate_source not in existing_sources:
                existing_sources.append(candidate_source)
            merged["metadata_sources"] = existing_sources

        return merged

    def _repair_paper_metadata(self, paper: Dict[str, Any]) -> Dict[str, Any]:
        if not self._paper_needs_metadata_repair(paper):
            return paper

        repaired = dict(paper)
        openalex = self.paper_connectors.get(SOURCE_OPENALEX)
        crossref = self.paper_connectors.get(SOURCE_CROSSREF)
        europe_pmc = self.paper_connectors.get(SOURCE_EUROPE_PMC)

        title = str(repaired.get("title") or "").strip()
        year = repaired.get("year")
        doi = str(repaired.get("doi") or "").strip()
        pmcid = str(repaired.get("pmcid") or "").strip()
        pmid = str(repaired.get("pmid") or "").strip()

        candidates: list[Dict[str, Any]] = []

        if doi:
            if hasattr(openalex, "fetch_by_doi"):
                candidates.append(
                    self._safe_metadata_lookup(
                        "openalex.fetch_by_doi",
                        openalex.fetch_by_doi,
                        doi,
                    )
                )
            if hasattr(crossref, "fetch_by_doi"):
                candidates.append(
                    self._safe_metadata_lookup(
                        "crossref.fetch_by_doi",
                        crossref.fetch_by_doi,
                        doi,
                    )
                )
            if (
                europe_pmc
                and europe_pmc.is_enabled_for(
                    search_mode=LITERATURE_SEARCH_MODE,
                    domain=self.current_domain,
                )
                and hasattr(europe_pmc, "fetch_core_record")
            ):
                candidates.append(
                    self._safe_metadata_lookup(
                        "europe_pmc.fetch_core_record[doi]",
                        europe_pmc.fetch_core_record,
                        doi=doi,
                    )
                )

        if title:
            if hasattr(openalex, "fetch_by_title"):
                candidates.append(
                    self._safe_metadata_lookup(
                        "openalex.fetch_by_title",
                        openalex.fetch_by_title,
                        title,
                        year=year,
                    )
                )
            if hasattr(crossref, "fetch_by_title"):
                candidates.append(
                    self._safe_metadata_lookup(
                        "crossref.fetch_by_title",
                        crossref.fetch_by_title,
                        title,
                        year=year,
                    )
                )

        if (
            europe_pmc
            and europe_pmc.is_enabled_for(
                search_mode=LITERATURE_SEARCH_MODE,
                domain=self.current_domain,
            )
            and hasattr(europe_pmc, "fetch_core_record")
        ):
            if pmcid:
                candidates.append(
                    self._safe_metadata_lookup(
                        "europe_pmc.fetch_core_record[pmcid]",
                        europe_pmc.fetch_core_record,
                        pmcid=pmcid,
                    )
                )
            elif pmid:
                candidates.append(
                    self._safe_metadata_lookup(
                        "europe_pmc.fetch_core_record[pmid]",
                        europe_pmc.fetch_core_record,
                        pmid=pmid,
                    )
                )

        normalized_title = normalize_title_for_match(title)
        for candidate in candidates:
            if not candidate:
                continue
            candidate_title = normalize_title_for_match(candidate.get("title"))
            if normalized_title and candidate_title and candidate_title != normalized_title:
                continue
            repaired = self._merge_missing_paper_fields(repaired, candidate)

        return repaired

    def _safe_metadata_lookup(self, label: str, func, *args, **kwargs) -> Dict[str, Any]:
        try:
            result = func(*args, **kwargs)
        except Exception as exc:
            print(f"[Metadata Repair] Skipped {label} after a transient source error")
            return {}
        return result if isinstance(result, dict) else {}

    def _repair_papers_metadata(self, papers: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        repaired_papers: list[Dict[str, Any]] = []
        repaired_count = 0
        for paper in papers:
            repaired = self._repair_paper_metadata(paper)
            if repaired != paper:
                repaired_count += 1
            repaired_papers.append(repaired)
        if repaired_count > 0:
            print(f"[Metadata Repair] Repaired metadata for {repaired_count} papers")
        return repaired_papers

    def _pre_screen_search_candidates(self, papers: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        filtered: list[Dict[str, Any]] = []
        removed_count = 0
        for paper in papers if isinstance(papers, list) else []:
            if not isinstance(paper, dict):
                continue
            if _literature_hard_reject_reason(paper):
                removed_count += 1
                continue
            filtered.append(paper)
        if removed_count > 0:
            print(
                f"[Candidate Pre-Screen] Removed {removed_count} obvious non-paper hits before the extraction cap"
            )
        return filtered

    def _select_search_candidates_for_extraction(
        self,
        papers: List[Dict[str, Any]],
        top_k: int,
    ) -> List[Dict[str, Any]]:
        if not papers:
            return []

        current_year = datetime.now(timezone.utc).year
        positive_top_k = max(0, _safe_int(top_k, 0))
        if positive_top_k <= 0:
            return []

        source_quality_bonus = {
            "high": 1.0,
            "medium": 0.2,
            "low": -0.6,
        }

        def score_candidate(paper: Dict[str, Any]) -> float:
            hybrid_score = _safe_float(paper.get("hybrid_score", 0.0), 0.0)
            citation_count = _safe_float(paper.get("citation_count", 0.0), 0.0)
            year = _safe_int(paper.get("year", 0), 0)
            semantic_similarity = _safe_float(
                paper.get("semantic_similarity", 0.0),
                0.0,
            )
            pre_extraction_relevance_score = _safe_float(
                paper.get("pre_extraction_relevance_score", 0.0),
                0.0,
            )
            source_quality = str(paper.get("source_quality") or "").strip().lower()

            domain_score = 0.0
            if "domain_keyword_score" in paper:
                domain_score = _safe_float(paper.get("domain_keyword_score"), 0.0)
            elif self.domain_filter:
                domain_score = _safe_float(
                    self.domain_filter.score_paper(
                        paper.get("title", ""),
                        paper.get("abstract", "") or paper.get("description", ""),
                    ).get("score", 0.0),
                    0.0,
                )

            metadata_bonus = 0.0
            if str(paper.get("abstract") or "").strip():
                metadata_bonus += 0.30
            if str(paper.get("doi") or "").strip():
                metadata_bonus += 0.25
            if str(paper.get("pmid") or paper.get("pmcid") or paper.get("arxiv_id") or "").strip():
                metadata_bonus += 0.20
            if str(paper.get("journal") or paper.get("venue") or "").strip():
                metadata_bonus += 0.10
            if year > 0:
                metadata_bonus += 0.10

            recency_bonus = 0.0
            if year > 0:
                recency_bonus = max(0.0, 2.0 - 0.5 * max(0, current_year - year))

            citation_bonus = min(2.0, citation_count / 150.0)
            quality_bonus = source_quality_bonus.get(source_quality, 0.0)
            selection_score = (
                pre_extraction_relevance_score
                + (semantic_similarity * 4.0)
                + (0.45 * domain_score)
                + (0.50 * hybrid_score)
                + quality_bonus
                + (0.35 * metadata_bonus)
                + (0.20 * recency_bonus)
                + (0.10 * citation_bonus)
            )
            paper["_candidate_selection_score"] = round(selection_score, 4)
            return selection_score

        ranked = sorted(papers, key=score_candidate, reverse=True)

        active_query_indexes = sorted(
            {
                _safe_int(paper.get("retrieval_query_index"), 0)
                for paper in ranked
                if _safe_int(paper.get("retrieval_query_index"), 0) > 0
            }
        )
        query_count = len(active_query_indexes)
        per_query_soft_cap = (
            positive_top_k
            if query_count <= 1
            else max(1, math.ceil(positive_top_k / max(query_count, 1)))
        )
        source_quality_soft_caps = {
            "high": positive_top_k,
            "medium": max(1, math.ceil(positive_top_k * 0.6)),
            "low": max(1, math.ceil(positive_top_k * 0.2)),
        }

        def select_with_caps(
            *,
            enforce_query_cap: bool,
            enforce_source_quality_cap: bool,
        ) -> List[Dict[str, Any]]:
            selected: list[Dict[str, Any]] = []
            seen_titles = set()
            selected_by_query: Dict[int, int] = {}
            selected_by_source_quality: Dict[str, int] = {}

            for paper in ranked:
                if len(selected) >= positive_top_k:
                    break
                title_key = str(paper.get("title", "") or "").strip().lower()
                if title_key and title_key in seen_titles:
                    continue
                query_index = _safe_int(paper.get("retrieval_query_index"), 0)
                if (
                    enforce_query_cap
                    and query_index > 0
                    and selected_by_query.get(query_index, 0) >= per_query_soft_cap
                ):
                    continue
                source_quality = str(paper.get("source_quality") or "").strip().lower()
                if (
                    enforce_source_quality_cap
                    and source_quality in source_quality_soft_caps
                    and selected_by_source_quality.get(source_quality, 0)
                    >= source_quality_soft_caps[source_quality]
                ):
                    continue
                if title_key:
                    seen_titles.add(title_key)
                selected.append(paper)
                if query_index > 0:
                    selected_by_query[query_index] = selected_by_query.get(query_index, 0) + 1
                if source_quality:
                    selected_by_source_quality[source_quality] = (
                        selected_by_source_quality.get(source_quality, 0) + 1
                    )
            return selected

        selected = select_with_caps(
            enforce_query_cap=True,
            enforce_source_quality_cap=True,
        )
        if len(selected) < positive_top_k:
            selected = select_with_caps(
                enforce_query_cap=False,
                enforce_source_quality_cap=True,
            )
        if len(selected) < positive_top_k:
            selected = select_with_caps(
                enforce_query_cap=False,
                enforce_source_quality_cap=False,
            )

        return selected

    def _paper_key(self, paper: Dict[str, Any]) -> str:
        return str(
            paper.get("doi")
            or paper.get("pmcid")
            or paper.get("pmid")
            or paper.get("id")
            or paper.get("arxiv_id")
            or paper.get("url")
            or paper.get("title")
            or ""
        ).strip().lower()

    def _paper_from_extraction(self, extraction: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "source": extraction.get("source", "unknown"),
            "id": extraction.get("id", ""),
            "title": extraction.get("title", ""),
            "abstract": extraction.get("abstract", ""),
            "year": extraction.get("year"),
            "url": extraction.get("url", ""),
            "citation_count": extraction.get("citations", extraction.get("citation_count", 0)),
            "reference_count": extraction.get("reference_count", 0),
            "doi": extraction.get("doi", ""),
            "pmid": extraction.get("pmid", ""),
            "pmcid": extraction.get("pmcid", ""),
            "arxiv_id": extraction.get("arxiv_id", ""),
            "authors": extraction.get("authors", []),
            "venue": extraction.get("venue", ""),
            "journal": extraction.get("journal", ""),
            "publication_types": extraction.get("publication_types", []),
            "concepts": extraction.get("concepts", []),
            "open_access_pdf": extraction.get("open_access_pdf", ""),
        }

    def _build_structured_draft_grounding_queries(
        self,
        draft: Dict[str, Any],
    ) -> List[str]:
        if not isinstance(draft, dict):
            return []

        query_entities = self._build_structured_draft_grounding_query_entities(draft)
        mechanism_terms = list(query_entities.get("mechanism_terms", []))
        implementation_terms = list(query_entities.get("implementation_terms", []))
        title_terms = list(query_entities.get("title_terms", []))
        short_hypothesis_terms = list(query_entities.get("short_hypothesis_terms", []))
        baseline_terms = list(query_entities.get("baseline_terms", []))
        task_terms = list(query_entities.get("task_terms", []))
        benchmark_terms = list(query_entities.get("benchmark_terms", []))
        title_phrases = list(query_entities.get("title_phrases", []))
        mechanism_phrases = list(query_entities.get("mechanism_phrases", []))
        baseline_phrases = list(query_entities.get("baseline_phrases", []))
        task_phrases = list(query_entities.get("task_phrases", []))
        benchmark_phrases = list(query_entities.get("benchmark_phrases", []))
        domain_terms = list(query_entities.get("domain_terms", []))
        canonical_queries = list(query_entities.get("canonical_queries", []))

        query_candidates = [
            title_phrases[:2] + title_terms[:3] + mechanism_phrases[:2] + task_phrases[:1] + task_terms[:2] + domain_terms[:2],
            baseline_phrases[:2] + baseline_terms[:2] + mechanism_phrases[:2] + mechanism_terms[:3] + implementation_terms[:2],
            mechanism_phrases[:2] + mechanism_terms[:3] + benchmark_phrases[:2] + benchmark_terms[:2] + short_hypothesis_terms[:2] + domain_terms[:2],
        ]

        queries: list[str] = []
        seen_queries: set[str] = set()
        for query_text in canonical_queries:
            normalized_query = str(query_text or "").strip()
            if not normalized_query or normalized_query in seen_queries:
                continue
            queries.append(normalized_query)
            seen_queries.add(normalized_query)
        for candidate_terms in query_candidates:
            deduped_terms: list[str] = []
            seen_terms: set[str] = set()
            for term in candidate_terms:
                if not term or term in seen_terms:
                    continue
                deduped_terms.append(term)
                seen_terms.add(term)
                if len(deduped_terms) >= 10:
                    break
            query_text = " ".join(deduped_terms).strip()
            if not query_text:
                continue
            if query_text in seen_queries:
                continue
            queries.append(query_text)
            seen_queries.add(query_text)

        return queries

    def _build_structured_draft_grounding_query_entities(
        self,
        draft: Dict[str, Any],
    ) -> Dict[str, List[str]]:
        if not isinstance(draft, dict):
            return {
                "title_terms": [],
                "short_hypothesis_terms": [],
                "mechanism_terms": [],
                "implementation_terms": [],
                "baseline_terms": [],
                "task_terms": [],
                "benchmark_terms": [],
                "metric_terms": [],
                "title_phrases": [],
                "mechanism_phrases": [],
                "baseline_phrases": [],
                "task_phrases": [],
                "benchmark_phrases": [],
                "domain_terms": [],
                "canonical_queries": [],
            }

        benchmark_plan = draft.get("benchmark_plan", {})
        benchmark_plan = benchmark_plan if isinstance(benchmark_plan, dict) else {}

        mechanism_terms: list[str] = []
        for mechanism_tag in (
            draft.get("mechanism_tags", [])
            if isinstance(draft.get("mechanism_tags"), list)
            else []
        ):
            mechanism_terms.extend(
                _extract_novelty_query_terms(
                    mechanism_tag,
                    min_len=3,
                    max_terms=2,
                )
            )

        implementation_terms: list[str] = []
        for change in (
            draft.get("implementation_diff", [])
            if isinstance(draft.get("implementation_diff"), list)
            else []
        ):
            implementation_terms.extend(
                _extract_novelty_query_terms(
                    change,
                    min_len=4,
                    max_terms=3,
                )
            )

        title_text = str(draft.get("title", "") or "")
        short_hypothesis_text = str(draft.get("short_hypothesis", "") or "")
        baseline_text = str(draft.get("primary_baseline", "") or "")
        task_text = str(benchmark_plan.get("task", "") or "")
        benchmark_text = str(benchmark_plan.get("dataset_or_benchmark", "") or "")
        resolved_domain = str(self.current_domain or "unknown").strip() or "unknown"
        domain_pack = resolve_hypothesis_domain_pack(resolved_domain)
        grounding_profile = domain_pack.build_grounding_profile(
            title_text=title_text,
            short_hypothesis_text=short_hypothesis_text,
            baseline_text=baseline_text,
            task_text=task_text,
            benchmark_text=benchmark_text,
        )
        profile_active = bool(grounding_profile.get("grounding_profile_active"))
        canonical_baseline_phrases = list(
            grounding_profile.get("canonical_baseline_phrases", []) or []
        )
        canonical_task_phrases = list(
            grounding_profile.get("canonical_task_phrases", []) or []
        )
        canonical_benchmark_phrases = list(
            grounding_profile.get("canonical_benchmark_phrases", []) or []
        )

        title_terms = _extract_novelty_query_terms(
            title_text,
            min_len=4,
            max_terms=6,
        )
        short_hypothesis_terms = _extract_novelty_query_terms(
            short_hypothesis_text,
            min_len=4,
            max_terms=6,
        )
        raw_baseline_terms = _extract_novelty_query_terms(
            baseline_text,
            min_len=2,
            max_terms=3,
        )
        baseline_terms = _merge_grounding_terms(
            canonical_baseline_phrases if canonical_baseline_phrases else raw_baseline_terms,
            min_len=2,
            max_terms=3,
        )
        task_terms = _merge_grounding_terms(
            canonical_task_phrases,
            _extract_novelty_query_terms(
                task_text,
                min_len=4,
                max_terms=3,
            ),
            min_len=4,
            max_terms=5,
        )
        benchmark_terms = _merge_grounding_terms(
            canonical_benchmark_phrases,
            _extract_novelty_query_terms(
                benchmark_text,
                min_len=3,
                max_terms=3,
            ),
            min_len=3,
            max_terms=4,
        )
        title_phrases = _extract_novelty_phrases(title_text, max_phrases=4)
        mechanism_phrases = [
            phrase
            for source in (
                draft.get("mechanism_tags", [])
                if isinstance(draft.get("mechanism_tags"), list)
                else []
            )
            for phrase in _extract_novelty_phrases(source, max_phrases=2)
        ][:6]
        raw_baseline_phrases = _extract_novelty_phrases(
            baseline_text,
            max_phrases=3,
        )
        baseline_phrases = _merge_grounding_phrases(
            canonical_baseline_phrases if canonical_baseline_phrases else raw_baseline_phrases,
            max_phrases=4,
        )
        task_phrases = _merge_grounding_phrases(
            canonical_task_phrases,
            _extract_novelty_phrases(task_text, max_phrases=3),
            max_phrases=5,
        )
        benchmark_phrases = _merge_grounding_phrases(
            canonical_benchmark_phrases,
            _extract_novelty_phrases(benchmark_text, max_phrases=3),
            max_phrases=4,
        )
        domain_terms = _merge_grounding_terms(
            canonical_task_phrases,
            canonical_benchmark_phrases,
            canonical_baseline_phrases,
            f"{title_text} {short_hypothesis_text}",
            min_len=4,
            max_terms=8,
        )
        canonical_queries = list(grounding_profile.get("canonical_queries", []) or [])

        return {
            "title_terms": title_terms,
            "short_hypothesis_terms": short_hypothesis_terms,
            "mechanism_terms": mechanism_terms[:8],
            "implementation_terms": implementation_terms[:8],
            "baseline_terms": baseline_terms,
            "task_terms": task_terms,
            "benchmark_terms": benchmark_terms,
            "metric_terms": _extract_novelty_query_terms(
                benchmark_plan.get("metric", ""),
                min_len=2,
                max_terms=3,
            ),
            "title_phrases": title_phrases,
            "mechanism_phrases": mechanism_phrases,
            "baseline_phrases": baseline_phrases,
            "task_phrases": task_phrases,
            "benchmark_phrases": benchmark_phrases,
            "domain_terms": domain_terms,
            "canonical_queries": canonical_queries,
            "grounding_profile_id": (
                str(grounding_profile.get("grounding_profile_id", "") or "").strip()
                if profile_active
                else ""
            ),
        }

    def _build_structured_draft_grounding_warnings(
        self,
        query_entities: Dict[str, List[str]],
    ) -> List[str]:
        entities = query_entities if isinstance(query_entities, dict) else {}
        mechanism_terms = entities.get("mechanism_terms", [])
        baseline_terms = entities.get("baseline_terms", [])
        benchmark_terms = entities.get("benchmark_terms", [])
        task_terms = entities.get("task_terms", [])
        metric_terms = entities.get("metric_terms", [])
        domain_terms = entities.get("domain_terms", [])

        warnings: list[str] = []
        if len(mechanism_terms) < 2:
            warnings.append(
                "mechanism_terms_are_too_sparse_for_confident_openalex_grounding"
            )
        if not baseline_terms:
            warnings.append(
                "primary_baseline_is_missing_or_not_standardized_for_grounding"
            )
        if len(domain_terms) < 2:
            warnings.append(
                "domain_anchor_terms_are_too_sparse_for_confident_grounding"
            )
        if not benchmark_terms and not task_terms:
            warnings.append(
                "benchmark_or_task_terms_are_missing_for_grounding"
            )
        if not metric_terms:
            warnings.append(
                "benchmark_metric_terms_are_missing_for_grounding"
            )
        return warnings

    def _build_structured_draft_signature_terms(
        self,
        draft: Dict[str, Any],
    ) -> List[str]:
        if not isinstance(draft, dict):
            return []

        signature_terms: list[str] = []
        sources = [
            draft.get("primary_baseline", ""),
            draft.get("title", ""),
            draft.get("short_hypothesis", ""),
            draft.get("related_work_boundary", ""),
        ]
        sources.extend(
            draft.get("mechanism_tags", [])
            if isinstance(draft.get("mechanism_tags"), list)
            else []
        )
        sources.extend(
            draft.get("implementation_diff", [])
            if isinstance(draft.get("implementation_diff"), list)
            else []
        )

        seen_terms: set[str] = set()
        for source in sources:
            for term in _extract_novelty_query_terms(source, min_len=4, max_terms=6):
                if term in seen_terms:
                    continue
                signature_terms.append(term)
                seen_terms.add(term)
                if len(signature_terms) >= 14:
                    return signature_terms
        return signature_terms

    def _normalize_novelty_grounding_paper(
        self,
        paper: Dict[str, Any],
        signature_terms: List[str],
        query_entities: Dict[str, List[str]] | None = None,
    ) -> Dict[str, Any]:
        if not isinstance(paper, dict):
            return {}

        title = re.sub(r"\s+", " ", str(paper.get("title", "") or "")).strip()
        if not title:
            return {}

        abstract = re.sub(r"\s+", " ", str(paper.get("abstract", "") or "")).strip()
        concepts = [
            re.sub(r"\s+", " ", str(item or "")).strip()
            for item in paper.get("concepts", [])
            if str(item or "").strip()
        ] if isinstance(paper.get("concepts"), list) else []
        searchable_text = " ".join(
            [
                title,
                abstract,
                str(paper.get("journal", "") or ""),
                " ".join(concepts),
            ]
        ).lower()
        normalized_searchable_text = _normalize_anchor_text(searchable_text)
        overlap_terms = [
            term
            for term in signature_terms
            if term and term in searchable_text
        ]
        overlap_score = round(
            len(overlap_terms) / max(len(signature_terms), 1),
            3,
        )

        entities = query_entities if isinstance(query_entities, dict) else {}
        domain_pack = resolve_hypothesis_domain_pack(self.current_domain or "unknown")

        domain_matches = _match_grounding_anchor_bucket(
            entities,
            "domain_terms",
            normalized_searchable_text,
        )
        task_term_matches = _match_grounding_anchor_bucket(
            entities,
            "task_terms",
            normalized_searchable_text,
        )
        task_phrase_matches = _match_grounding_anchor_bucket(
            entities,
            "task_phrases",
            normalized_searchable_text,
        )
        task_matches = task_term_matches + task_phrase_matches
        baseline_matches = _match_grounding_anchor_bucket(
            entities,
            "baseline_terms",
            normalized_searchable_text,
        ) + _match_grounding_anchor_bucket(
            entities,
            "baseline_phrases",
            normalized_searchable_text,
        )
        benchmark_matches = _match_grounding_anchor_bucket(
            entities,
            "benchmark_terms",
            normalized_searchable_text,
        ) + _match_grounding_anchor_bucket(
            entities,
            "benchmark_phrases",
            normalized_searchable_text,
        )
        mechanism_matches = _match_grounding_anchor_bucket(
            entities,
            "mechanism_terms",
            normalized_searchable_text,
        ) + _match_grounding_anchor_bucket(
            entities,
            "mechanism_phrases",
            normalized_searchable_text,
        )
        title_phrase_matches = _match_grounding_anchor_bucket(
            entities,
            "title_phrases",
            normalized_searchable_text,
        )
        benchmark_phrase_matches = _match_grounding_anchor_bucket(
            entities,
            "benchmark_phrases",
            normalized_searchable_text,
        )

        semantic_similarity = 0.0
        signature_text = " ".join(signature_terms).strip()
        if signature_text and normalized_searchable_text:
            query_word_set = set(_normalize_anchor_text(signature_text).split())
            paper_word_set = set(normalized_searchable_text.split())
            if query_word_set and paper_word_set:
                semantic_similarity = len(query_word_set & paper_word_set) / max(
                    len(query_word_set | paper_word_set),
                    1,
                )

        anchor_coverage = {
            "domain": len(domain_matches),
            "task": len(task_matches),
            "baseline": len(baseline_matches),
            "benchmark": len(benchmark_matches),
            "mechanism": len(mechanism_matches),
            "title_phrase": len(title_phrase_matches),
        }
        pack_evaluation = domain_pack.evaluate_grounding_paper(
            searchable_text=normalized_searchable_text,
            query_entities=entities,
            anchor_coverage=anchor_coverage,
            overlap_score=overlap_score,
            semantic_similarity=semantic_similarity,
        )
        anchor_gate_passed = bool(pack_evaluation.get("anchor_gate_passed"))
        match_score = round(_safe_float(pack_evaluation.get("match_score"), 0.0), 3)

        return {
            "title": title,
            "year": _safe_int(paper.get("year"), 0) or None,
            "citation_count": _safe_int(
                paper.get("citation_count"),
                0,
            ),
            "source": str(paper.get("source") or SOURCE_OPENALEX).strip() or SOURCE_OPENALEX,
            "url": str(paper.get("url") or paper.get("id") or "").strip(),
            "journal": re.sub(r"\s+", " ", str(paper.get("journal", "") or "")).strip(),
            "overlap_terms": overlap_terms[:6],
            "overlap_score": overlap_score,
            "semantic_similarity": round(semantic_similarity, 3),
            "match_score": match_score,
            "anchor_gate_passed": anchor_gate_passed,
            "anchor_coverage": anchor_coverage,
            "matched_anchors": {
                "domain": domain_matches[:4],
                "task": task_matches[:4],
                "baseline": baseline_matches[:4],
                "benchmark": benchmark_matches[:4],
                "mechanism": mechanism_matches[:4],
                "title_phrase": title_phrase_matches[:4],
            },
        }

    def _classify_structured_draft_novelty_risk(
        self,
        similar_papers: List[Dict[str, Any]],
        *,
        grounding_confidence: str = "unknown",
        retrieval_hit_count: int = 0,
    ) -> str:
        normalized_confidence = str(grounding_confidence or "unknown").strip().lower()
        hit_count = max(0, _safe_int(retrieval_hit_count, 0))
        if hit_count <= 0:
            return "unknown"
        if not similar_papers:
            return "unknown"
        if normalized_confidence in {"unknown", "low"} and len(similar_papers) < 2:
            return "unknown"

        def _has_distinctive_overlap(paper: Dict[str, Any]) -> bool:
            matched_anchors = (
                paper.get("matched_anchors", {})
                if isinstance(paper.get("matched_anchors", {}), dict)
                else {}
            )
            anchor_coverage = (
                paper.get("anchor_coverage", {})
                if isinstance(paper.get("anchor_coverage", {}), dict)
                else {}
            )
            mechanism_matches = [
                str(item).strip()
                for item in matched_anchors.get("mechanism", [])
                if str(item).strip()
            ]
            title_phrase_matches = [
                str(item).strip()
                for item in matched_anchors.get("title_phrase", [])
                if str(item).strip()
            ]
            if mechanism_matches or title_phrase_matches:
                return True
            return (
                _safe_int(anchor_coverage.get("mechanism"), 0) > 0
                or _safe_int(anchor_coverage.get("title_phrase"), 0) > 0
            )

        high_overlap_anchor_hits = sum(
            1
            for paper in similar_papers
            if (
                _safe_float(paper.get("match_score"), 0.0) >= 6.4
                and bool(paper.get("anchor_gate_passed"))
            )
        )
        distinctive_high_overlap_hits = sum(
            1
            for paper in similar_papers
            if (
                _safe_float(paper.get("match_score"), 0.0) >= 6.4
                and bool(paper.get("anchor_gate_passed"))
                and _has_distinctive_overlap(paper)
            )
        )
        medium_overlap_hits = sum(
            1
            for paper in similar_papers
            if (
                _safe_float(paper.get("match_score"), 0.0) >= 3.2
                and bool(paper.get("anchor_gate_passed"))
            )
        )
        if distinctive_high_overlap_hits >= 2:
            return "high"
        if (
            distinctive_high_overlap_hits >= 1
            or high_overlap_anchor_hits >= 2
            or medium_overlap_hits >= 3
        ):
            return "medium"
        return "low"

    def _classify_structured_draft_grounding_confidence(
        self,
        *,
        query_entities: Dict[str, List[str]],
        retrieval_hit_count: int,
        similar_papers: List[Dict[str, Any]],
        entity_normalization_warnings: List[str],
    ) -> str:
        entities = query_entities if isinstance(query_entities, dict) else {}
        mechanism_terms = entities.get("mechanism_terms", [])
        baseline_terms = entities.get("baseline_terms", [])
        task_terms = entities.get("task_terms", [])
        benchmark_terms = entities.get("benchmark_terms", [])
        domain_terms = entities.get("domain_terms", [])
        hit_count = max(0, _safe_int(retrieval_hit_count, 0))
        warning_count = len(
            [
                warning
                for warning in entity_normalization_warnings
                if str(warning or "").strip()
            ]
        )

        if hit_count <= 0:
            return "unknown"
        if len(mechanism_terms) < 2:
            return "low"
        if len(domain_terms) < 2:
            return "low"
        if not baseline_terms and not benchmark_terms and not task_terms:
            return "low"
        if warning_count >= 4:
            return "low"
        anchor_pass_count = sum(1 for paper in similar_papers if paper.get("anchor_gate_passed"))
        if hit_count >= 3 and anchor_pass_count >= 2 and warning_count <= 1:
            return "high"
        if hit_count >= 2 and anchor_pass_count >= 1:
            return "medium"
        return "low"

    def _build_structured_draft_novelty_advice(
        self,
        draft: Dict[str, Any],
        similar_papers: List[Dict[str, Any]],
        novelty_risk: str,
        *,
        grounding_confidence: str = "unknown",
        retrieval_hit_count: int = 0,
        entity_normalization_warnings: List[str] | None = None,
    ) -> str:
        warnings = (
            entity_normalization_warnings
            if isinstance(entity_normalization_warnings, list)
            else []
        )
        baseline = str(draft.get("primary_baseline", "") or "").strip() or "the named baseline"
        top_paper = similar_papers[0] if similar_papers else {}
        top_title = str(top_paper.get("title", "") or "").strip()
        overlap_terms = top_paper.get("overlap_terms", [])
        overlap_summary = ", ".join(overlap_terms[:3]) if overlap_terms else "the nearest prior-work family"
        matched_anchors = top_paper.get("matched_anchors", {}) if isinstance(top_paper.get("matched_anchors", {}), dict) else {}
        if matched_anchors:
            prioritized_anchor_groups = [
                matched_anchors.get("mechanism", []),
                matched_anchors.get("baseline", []),
                matched_anchors.get("task", []),
                matched_anchors.get("benchmark", []),
            ]
            anchor_terms = [item for group in prioritized_anchor_groups for item in group if str(item).strip()]
            if anchor_terms:
                overlap_summary = ", ".join(anchor_terms[:3])
        normalized_confidence = str(grounding_confidence or "unknown").strip().lower()
        hit_count = max(0, _safe_int(retrieval_hit_count, 0))

        if novelty_risk == "unknown":
            if hit_count <= 0:
                return (
                    "OpenAlex grounding returned no usable hits; do not interpret this as novelty. "
                    "Standardize the mechanism naming, baseline naming, and benchmark terms before trusting the draft."
                )
            if normalized_confidence in {"low", "unknown"}:
                warning_hint = "; ".join(str(item) for item in warnings[:2]) if warnings else "the grounding entities are weak or non-standardized"
                return (
                    f"OpenAlex grounding confidence is {normalized_confidence}; do not claim novelty yet. "
                    f"First normalize terminology because {warning_hint}."
                )

        if novelty_risk == "high":
            if top_title:
                return (
                    f"High overlap detected with {top_title}; narrow the claim to the exact delta over {baseline} "
                    f"and state how {overlap_summary} differs from your mechanism."
                )
            return (
                f"High overlap detected; narrow the claim to the exact implementation delta over {baseline} "
                f"and state which mechanism remains distinct from nearby work."
            )
        if novelty_risk == "medium":
            return (
                f"Moderate overlap detected around {overlap_summary}; keep the draft benchmark-grounded, name the concrete "
                f"delta over {baseline}, and avoid presenting the idea as a broad paradigm shift."
            )
        return (
            f"Low direct overlap in cheap OpenAlex grounding; keep the novelty claim narrow, cite the nearest family, "
            f"and preserve the concrete baseline delta against {baseline}."
        )

    def build_structured_draft_track_rescue_plan(
        self,
        draft: Dict[str, Any],
        grounding_report: Dict[str, Any],
    ) -> Dict[str, Any]:
        if not isinstance(draft, dict) or not isinstance(grounding_report, dict):
            return {
                "rescue_allowed": False,
                "repair_actions": [],
                "reason": "invalid_inputs",
                "guidance": "",
            }

        novelty_risk = str(
            grounding_report.get("novelty_risk", "unknown") or "unknown"
        ).strip().lower()
        grounding_confidence = str(
            grounding_report.get("grounding_confidence", "unknown") or "unknown"
        ).strip().lower()
        warnings = [
            str(item).strip()
            for item in grounding_report.get("entity_normalization_warnings", [])
            if str(item).strip()
        ]
        similar_papers = (
            grounding_report.get("similar_papers", [])
            if isinstance(grounding_report.get("similar_papers", []), list)
            else []
        )
        retrieval_hit_count = max(
            0,
            _safe_int(grounding_report.get("retrieval_hit_count", len(similar_papers)), 0),
        )
        query_entities = (
            grounding_report.get("query_entities", {})
            if isinstance(grounding_report.get("query_entities", {}), dict)
            else {}
        )
        mechanism_terms = query_entities.get("mechanism_terms", [])
        baseline_terms = query_entities.get("baseline_terms", [])
        benchmark_terms = query_entities.get("benchmark_terms", [])
        task_terms = query_entities.get("task_terms", [])
        kept_hit_count = len(similar_papers)
        filtered_unknown_with_raw_hits = (
            novelty_risk == "unknown"
            and grounding_confidence in {"low", "unknown"}
            and retrieval_hit_count > 0
            and kept_hit_count == 0
        )
        retrieval_heavy_filtered_unknown_with_raw_hits = (
            filtered_unknown_with_raw_hits and retrieval_hit_count >= 6
        )
        has_repairable_anchor_entities = bool(
            mechanism_terms or baseline_terms or task_terms or benchmark_terms
        )

        repair_actions: List[str] = []
        reasons: List[str] = []

        if grounding_confidence in {"low", "unknown"} and warnings:
            repair_actions.append("terminology_normalization")
            reasons.append(
                "Grounding confidence is weak and the draft uses non-standardized retrieval entities."
            )

        if filtered_unknown_with_raw_hits and has_repairable_anchor_entities:
            if "terminology_normalization" not in repair_actions:
                repair_actions.append("terminology_normalization")
            reasons.append(
                "Search found raw hits but strict filtering removed them all before any grounded papers survived."
            )
        if retrieval_heavy_filtered_unknown_with_raw_hits:
            if "benchmark_concretization" not in repair_actions:
                repair_actions.append("benchmark_concretization")
            reasons.append(
                "Retrieval is broad but the benchmark framing is still too generic for any grounded hits to survive filtering."
            )

        if novelty_risk in {"medium", "high"} and similar_papers:
            repair_actions.append("claim_narrowing")
            reasons.append(
                "Nearest prior-work overlap suggests the claim should be narrowed to a more explicit delta."
            )

        if (
            (not benchmark_terms or not task_terms)
            and novelty_risk in {"unknown", "medium"}
            and "benchmark_concretization" not in repair_actions
        ):
            repair_actions.append("benchmark_concretization")
            reasons.append(
                "Grounding terms do not anchor the benchmark story strongly enough."
            )

        if not repair_actions:
            return {
                "rescue_allowed": False,
                "repair_actions": [],
                "reason": "no_repairable_issue_detected",
                "guidance": "",
            }

        guidance_lines = [
            "A single host-approved rescue pass is allowed because the issue appears repairable.",
        ]
        if filtered_unknown_with_raw_hits and has_repairable_anchor_entities:
            guidance_lines.append(
                "- Search found raw hits but zero kept hits; keep rescue bounded to terminology normalization or benchmark concretization rather than weakening the grounding gate."
            )
        if retrieval_heavy_filtered_unknown_with_raw_hits:
            guidance_lines.append(
                "- Retrieval is already broad; restate the named comparator plus the current benchmark task, dataset, and metric with canonical wording while keeping the same baseline family, benchmark family, and mechanism family."
            )
        if "terminology_normalization" in repair_actions:
            guidance_lines.append(
                "- Normalize mechanism, baseline, and benchmark terminology to improve grounding confidence."
            )
        if "claim_narrowing" in repair_actions:
            guidance_lines.append(
                "- Narrow the claim to the exact implementation delta over the named comparator while preserving the same baseline family, benchmark family, and canonical mechanism family."
            )
        if "benchmark_concretization" in repair_actions:
            guidance_lines.append(
                "- Restate the benchmark task, dataset, and metric in a more concrete, retrieval-friendly way."
            )
        guidance_lines.extend(
            [
                "- Do not introduce a new baseline, benchmark family, dataset family, mechanism family, or module during rescue.",
                "- If the repaired draft still lacks a named comparator, concrete benchmark, or falsifiability anchor, it should still be discarded.",
            ]
        )

        return {
            "rescue_allowed": True,
            "repair_actions": repair_actions,
            "reason": "; ".join(reasons),
            "guidance": "\n".join(guidance_lines).strip(),
        }

    def _passes_grounding_domain_gate(
        self,
        paper: Dict[str, Any],
        *,
        domain: Optional[str] = None,
        query_entities: Dict[str, List[str]] | None = None,
    ) -> bool:
        resolved_domain = str(domain or self.current_domain or "unknown").strip().lower()
        if not resolved_domain or resolved_domain == "unknown":
            return True
        filter_instance = DomainKeywordFilter(resolved_domain)
        searchable_text = " ".join(
            [
                str(paper.get("title", "") or ""),
                str(paper.get("abstract", "") or ""),
                " ".join(
                    str(item).strip()
                    for item in paper.get("concepts", [])
                    if str(item).strip()
                ) if isinstance(paper.get("concepts"), list) else "",
                str(paper.get("journal", "") or ""),
            ]
        )
        score = filter_instance.score_paper(
            paper.get("title", ""),
            " ".join(
                [
                    str(paper.get("abstract", "") or ""),
                    " ".join(
                        str(item).strip()
                        for item in paper.get("concepts", [])
                        if str(item).strip()
                    ) if isinstance(paper.get("concepts"), list) else "",
                    str(paper.get("journal", "") or ""),
                ]
            ),
        )
        base_domain_pass = (
            bool(score.get("should_include"))
            and (
                _safe_int(score.get("required_matches"), 0) > 0
                or _safe_float(score.get("score"), 0.0) >= 5.0
            )
        )
        if not base_domain_pass:
            return False

        domain_pack = resolve_hypothesis_domain_pack(resolved_domain)
        return domain_pack.passes_grounding_domain_gate(
            searchable_text=searchable_text,
            query_entities=query_entities,
        )

    def ground_structured_draft_novelty(
        self,
        draft: Dict[str, Any],
        *,
        top_k: int = 5,
        domain: Optional[str] = None,
    ) -> Dict[str, Any]:
        queries = self._build_structured_draft_grounding_queries(draft)
        if not queries:
            return {
                "novelty_risk": "unknown",
                "grounding_confidence": "unknown",
                "retrieval_hit_count": 0,
                "similar_papers": [],
                "novelty_adjustment_advice": "No valid structured draft fields were available for OpenAlex novelty grounding.",
                "grounding_queries": [],
                "query_entities": self._build_structured_draft_grounding_query_entities(draft),
                "entity_normalization_warnings": [],
            }

        signature_terms = self._build_structured_draft_signature_terms(draft)
        collected_by_title: Dict[str, Dict[str, Any]] = {}
        effective_top_k = max(1, min(_safe_int(top_k, 5), 10))
        resolved_domain = str(domain or self.current_domain or "unknown").strip() or "unknown"
        query_entities = self._build_structured_draft_grounding_query_entities(draft)
        entity_normalization_warnings = self._build_structured_draft_grounding_warnings(
            query_entities
        )
        domain_pack = resolve_hypothesis_domain_pack(resolved_domain)
        profile_matched = domain_pack.grounding_profile_matches(query_entities)
        raw_hit_titles: set[str] = set()

        for query in queries:
            results = self._search_source(
                SOURCE_OPENALEX,
                query,
                limit=effective_top_k,
                sort="relevance",
                domain=resolved_domain,
            )
            for paper in results:
                raw_title_key = normalize_title_for_match(paper.get("title"))
                if raw_title_key:
                    raw_hit_titles.add(raw_title_key)
                if not self._passes_grounding_domain_gate(
                    paper,
                    domain=resolved_domain,
                    query_entities=query_entities,
                ):
                    continue
                normalized = self._normalize_novelty_grounding_paper(
                    paper,
                    signature_terms,
                    query_entities=query_entities,
                )
                if not normalized:
                    continue
                if profile_matched and not normalized.get("anchor_gate_passed"):
                    continue
                if (
                    not profile_matched
                    and not normalized.get("anchor_gate_passed")
                    and _safe_float(normalized.get("match_score"), 0.0) < 2.4
                ):
                    continue
                title_key = normalize_title_for_match(normalized.get("title"))
                if not title_key:
                    continue
                current_best = collected_by_title.get(title_key)
                if current_best is None:
                    collected_by_title[title_key] = normalized
                    continue
                current_score = (
                    _safe_float(current_best.get("match_score"), 0.0),
                    _safe_float(current_best.get("semantic_similarity"), 0.0),
                    _safe_int(current_best.get("citation_count"), 0),
                    _safe_int(current_best.get("year"), 0),
                )
                new_score = (
                    _safe_float(normalized.get("match_score"), 0.0),
                    _safe_float(normalized.get("semantic_similarity"), 0.0),
                    _safe_int(normalized.get("citation_count"), 0),
                    _safe_int(normalized.get("year"), 0),
                )
                if new_score > current_score:
                    collected_by_title[title_key] = normalized

        similar_papers = sorted(
            collected_by_title.values(),
            key=lambda item: (
                _safe_float(item.get("match_score"), 0.0),
                _safe_float(item.get("semantic_similarity"), 0.0),
                _safe_int(item.get("citation_count"), 0),
                _safe_int(item.get("year"), 0),
            ),
            reverse=True,
        )[:effective_top_k]
        retrieval_hit_count = len(raw_hit_titles)
        grounding_confidence = self._classify_structured_draft_grounding_confidence(
            query_entities=query_entities,
            retrieval_hit_count=retrieval_hit_count,
            similar_papers=similar_papers,
            entity_normalization_warnings=entity_normalization_warnings,
        )
        novelty_risk = self._classify_structured_draft_novelty_risk(
            similar_papers,
            grounding_confidence=grounding_confidence,
            retrieval_hit_count=retrieval_hit_count,
        )
        novelty_adjustment_advice = self._build_structured_draft_novelty_advice(
            draft,
            similar_papers,
            novelty_risk,
            grounding_confidence=grounding_confidence,
            retrieval_hit_count=retrieval_hit_count,
            entity_normalization_warnings=entity_normalization_warnings,
        )

        return {
            "novelty_risk": novelty_risk,
            "grounding_confidence": grounding_confidence,
            "retrieval_hit_count": retrieval_hit_count,
            "similar_papers": similar_papers,
            "novelty_adjustment_advice": novelty_adjustment_advice,
            "grounding_queries": queries,
            "query_entities": query_entities,
            "entity_normalization_warnings": entity_normalization_warnings,
        }

    def _filter_final_extractions_for_knowledge_base(
        self,
        extractions: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        filtered: list[Dict[str, Any]] = []
        removed_count = 0
        for extraction in extractions if isinstance(extractions, list) else []:
            if not isinstance(extraction, dict):
                continue
            if _literature_hard_reject_reason(extraction):
                removed_count += 1
                continue
            filtered.append(extraction)
        if removed_count > 0:
            print(
                f"[Knowledge Base Filter] Removed {removed_count} non-paper extractions before history/summarization"
            )
        return filtered

    def _configure_domain_state_for_search(
        self,
        *,
        topic: str,
        use_domain_filter: bool,
        domain_key: Optional[str] = None,
    ) -> None:
        current_domain = (
            get_domain_from_goal(topic)
            if domain_key is None
            else normalize_legacy_domain_key(domain_key)
        )

        self.current_domain = current_domain
        self.domain_filter = None
        if current_domain != "unknown" and use_domain_filter:
            print(f"   [Domain] Detected: {current_domain}")
            self.domain_filter = DomainKeywordFilter(current_domain)

    def search_and_verify_extended(
        self, 
        topic: str, 
        min_papers: int = DEFAULT_MIN_PAPERS,
        max_papers: int = DEFAULT_MAX_PAPERS,
        batch_size: int = DEFAULT_BATCH_SIZE,
        use_domain_filter: bool = True,
        use_citation_expansion: bool = False,
        search_queries: Optional[List[str]] = None,
        search_mode: str = LITERATURE_SEARCH_MODE,
        domain_key: Optional[str] = None,
    ) -> Tuple[str, Dict]:
        normalized_search_mode = _normalize_search_mode(search_mode)
        self.last_candidate_pressure_report = {}
        print(f"\n{'='*60}")
        print(f"[Literature Search] Extended mode started")
        print(f"   Target: {min_papers}-{max_papers} papers, batch processing")
        print(f"   Domain Filter: {use_domain_filter}, Citation Expansion: {use_citation_expansion}")
        print(f"   Search Mode: {normalized_search_mode}")
        print(f"{'='*60}")
        
        self._configure_domain_state_for_search(
            topic=topic,
            use_domain_filter=use_domain_filter,
            domain_key=domain_key,
        )
        
        if self.USE_PARALLEL_MODE:
            papers = self._parallel_search(
                topic,
                min_papers,
                max_papers,
                search_queries=search_queries,
                search_mode=normalized_search_mode,
            )
        else:
            papers = self._proactive_search(
                topic,
                min_papers,
                max_papers,
                search_queries=search_queries,
                search_mode=normalized_search_mode,
            )
        
        if not papers:
            return "No relevant papers found from configured literature sources.", {}

        print(f"\n[Retrieval] Complete: collected {len(papers)} unique papers")

        print(f"\n[Metadata Repair] Repairing sparse metadata fields...")
        papers = self._repair_papers_metadata(papers)
        
        # 1.5 Domain keyword filtering (NEW)
        if use_domain_filter and self.domain_filter:
            print(f"\n[Domain Filter] Applying domain keyword filtering...")
            papers_before = len(papers)
            papers = self.domain_filter.filter_papers(papers)
            print(f"   - After domain filter: {len(papers)} papers (removed {papers_before - len(papers)} irrelevant)")
        
        # 2. Fine-grained batch extraction
        print(f"\n[Extraction] Starting batch extraction ({batch_size} papers per batch)...")
        if self.USE_PARALLEL_MODE and len(papers) > batch_size:
            extractions = self._parallel_batch_extract(papers, batch_size)
        else:
            papers = self._deduplicate_before_extraction(papers)
            extractions = self._batch_extract(papers, batch_size)
        
        # 3. Content-based relevance filtering + reranking
        print(f"\n[Relevance] Evaluating content relevance to research topic...")
        filtered_extractions = self._filter_by_relevance(topic, extractions)
        print(f"   - After relevance filter: {len(filtered_extractions)} papers (removed {len(extractions) - len(filtered_extractions)} irrelevant)")
        
        ranked_extractions = self._rerank_by_relevance(topic, filtered_extractions)
        print(f"   - Re-ranked by relevance score")
        ranked_extractions = self._filter_final_extractions_for_knowledge_base(
            ranked_extractions
        )
        
        # 3.6 Citation-network expansion (NEW - optional)
        if use_citation_expansion and len(ranked_extractions) >= LiteratureSearchConfig.CITATION_EXPANSION_MIN_SEEDS:
            print(f"\n[Citation Expansion] Expanding paper network...")
            expanded = self.citation_expander.expand_papers(
                ranked_extractions[:LiteratureSearchConfig.CITATION_EXPANSION_MAX_SEEDS],
                citations_per_paper=LiteratureSearchConfig.CITATION_EXPANSION_CITATIONS_PER_PAPER,
                references_per_paper=LiteratureSearchConfig.CITATION_EXPANSION_REFERENCES_PER_PAPER,
            )
            seen_keys = {
                self._paper_key(self._paper_from_extraction(ext))
                for ext in ranked_extractions
            }
            new_expanded_papers = []
            for paper in expanded:
                paper_key = self._paper_key(paper)
                if not paper_key or paper_key in seen_keys:
                    continue
                seen_keys.add(paper_key)
                new_expanded_papers.append(paper)

            if use_domain_filter and self.domain_filter and new_expanded_papers:
                new_expanded_papers = self.domain_filter.filter_papers(new_expanded_papers)

            if new_expanded_papers:
                expansion_extractions = self._fallback_extract(new_expanded_papers)
                ranked_extractions.extend(expansion_extractions)
                ranked_extractions = self._filter_final_extractions_for_knowledge_base(
                    ranked_extractions
                )
            print(f"   - Expanded to: {len(expanded)} papers ({len(new_expanded_papers)} new)")
        
        # Save filtered results to retrieval history.
        print(f"[History] Saving {len(ranked_extractions)} papers to history...")
        for ext in ranked_extractions:
            self.history.add_to_history(self._paper_from_extraction(ext), topic, ext)
        
        # 4. Two-stage summarization
        print(f"\n[Summary] Starting two-stage summarization...")
        summary, knowledge_base = self._two_stage_summarize(topic, ranked_extractions)
        if isinstance(knowledge_base, dict):
            knowledge_base["retrieval_observability"] = self.last_candidate_pressure_report
        
        print(f"\n[Complete] Literature search finished")
        print(f"   - Papers after filtering: {len(ranked_extractions)}")
        print(f"   - Summary length: ~{len(summary)} chars")
        
        return summary, knowledge_base

    def _proactive_search(
        self, 
        topic: str, 
        min_papers: int, 
        max_papers: int,
        search_queries: Optional[List[str]] = None,
        search_mode: str = LITERATURE_SEARCH_MODE,
    ) -> List[Dict]:
        deduplicator = ProactiveDeduplicator()
        enabled_sources = self._resolve_enabled_sources(
            search_mode,
            domain=self.current_domain,
        )
        candidate_report = self._init_candidate_pressure_report(
            topic=topic,
            search_mode=search_mode,
            max_papers=max_papers,
            enabled_sources=enabled_sources,
            used_parallel=False,
        )

        queries = [q.strip() for q in (search_queries or []) if isinstance(q, str) and q.strip()]
        if not queries:
            queries = self._generate_multi_strategy_queries(topic)
        
        print(f"\n[Search Strategy] Using {len(queries)} query variations:")
        for q in queries:
            print(f"   - {q}")
        
        hist_stats = {"checked": 0, "found_in_history": 0}
        all_unique_papers = []
        stats = {
            "total_retrieved": 0, 
            "duplicates_removed": 0, 
            "sources": {s: 0 for s in enabled_sources}
        }
        
        source_map = {source: source for source in enabled_sources}
        
        for query_idx, query in enumerate(queries):
            if len(all_unique_papers) >= max_papers:
                break
            
            dynamic_params = self._generate_dynamic_search_params(query_idx, len(queries))
            query_report = self._make_candidate_pressure_query_entry(
                query_index=query_idx + 1,
                query=query,
                params=dynamic_params,
                enabled_sources=enabled_sources,
            )
            print(f"\n   Query {query_idx+1}: {query}")
            print(f"   [Dynamic] limit={dynamic_params['limit']}, sort={dynamic_params['sort']}, {dynamic_params['desc']}")
            
            all_batch = []

            for source in enabled_sources:
                if self.rate_limiter.is_circuit_open(source):
                    print(f"   [Skipped] {source} circuit breaker is open")
                    continue
                try:
                    self.rate_limiter.wait_if_needed(source)
                    batch = self._search_source(
                        source,
                        query,
                        limit=dynamic_params["limit"],
                        sort=dynamic_params.get("sort", "relevance"),
                        domain=self.current_domain,
                    )
                    if batch:
                        self.rate_limiter.record_success(source)
                        all_batch.extend(batch)
                    else:
                        self.rate_limiter.record_failure(source)
                except Exception as exc:
                    self.rate_limiter.record_failure(source)
                    print(f"   [{source}] Source request failed; continuing with remaining sources")
            
            if dynamic_params.get('year_from') or dynamic_params.get('year_to'):
                year_from = dynamic_params.get('year_from')
                year_to = dynamic_params.get('year_to')
                all_batch = self._apply_year_filter(all_batch, year_from, year_to)
                print(f"   [Year Filter] {year_from or 'start'}-{year_to or 'now'} -> {len(all_batch)} papers")
            
            all_batch = _filter_search_results_for_mode(all_batch, search_mode)
            for paper in all_batch:
                if not isinstance(paper, dict):
                    continue
                paper.setdefault("retrieval_query_index", query_idx + 1)
                paper.setdefault("retrieval_query_text", query)
                paper.setdefault(
                    "retrieval_query_strategy",
                    str(dynamic_params.get("desc") or "").strip(),
                )
            query_report["retrieved_after_filters"] = len(all_batch)
            source_counts = query_report.get("retrieved_by_source", {})
            if isinstance(source_counts, dict):
                for paper in all_batch:
                    source = str(paper.get("source") or "unknown").strip() or "unknown"
                    source_counts[source] = source_counts.get(source, 0) + 1

            for paper in all_batch:
                stats["total_retrieved"] += 1
                
                source = paper.get('source', 'unknown')
                stats_key = source_map.get(source, source)
                stats["sources"][stats_key] = stats["sources"].get(stats_key, 0) + 1
                candidate_report["global"]["retrieved_by_source"][stats_key] = (
                    _safe_int(candidate_report["global"]["retrieved_by_source"].get(stats_key), 0) + 1
                )
                
                is_dup, dup_reason, _ = deduplicator.check_and_add(paper)
                if is_dup:
                    stats["duplicates_removed"] += 1
                    query_report["duplicates_removed"] = _safe_int(
                        query_report.get("duplicates_removed"), 0
                    ) + 1
                    continue
                
                hist_stats["checked"] += 1
                is_hist_dup, hist_info = self.history.check_duplicate(paper)
                if is_hist_dup:
                    hist_stats["found_in_history"] += 1
                    stats["duplicates_removed"] += 1
                    query_report["duplicates_removed"] = _safe_int(
                        query_report.get("duplicates_removed"), 0
                    ) + 1
                    query_report["history_duplicates_removed"] = _safe_int(
                        query_report.get("history_duplicates_removed"), 0
                    ) + 1
                    continue
                
                all_unique_papers.append(paper)
                query_report["unique_kept"] = _safe_int(query_report.get("unique_kept"), 0) + 1
            
            candidate_report["per_query"].append(query_report)
            time.sleep(0.5)
        
        dup_rate = stats["duplicates_removed"] / max(stats["total_retrieved"], 1) * 100
        hist_dup_rate = hist_stats["found_in_history"] / max(hist_stats["checked"], 1) * 100 if hist_stats["checked"] > 0 else 0
        candidate_report["global"]["total_retrieved"] = stats["total_retrieved"]
        candidate_report["global"]["duplicates_removed"] = stats["duplicates_removed"]
        candidate_report["global"]["history_duplicates_removed"] = hist_stats["found_in_history"]
        
        print(f"\n[Deduplication Stats]")
        print(f"   - Total API calls: {stats['total_retrieved']}")
        print(f"   - Duplicates removed: {stats['duplicates_removed']} ({dup_rate:.1f}%)")
        print(f"   - From history check: {hist_stats['found_in_history']} ({hist_dup_rate:.1f}%)")
        print(f"   - Unique papers kept: {len(all_unique_papers)}")
        print(f"   - Source distribution: {dict(stats['sources'])}")
        
        if len(all_unique_papers) >= 10 and topic:
            print(f"\n[Hybrid Search] Using BM25 + TF-IDF + Citation fusion...")
            ranked = self.hybrid_searcher.search(
                topic, 
                all_unique_papers, 
                top_k=len(all_unique_papers),
                bm25_weight=LiteratureSearchConfig.BM25_WEIGHT,
                dense_weight=LiteratureSearchConfig.DENSE_WEIGHT,
                citation_weight=LiteratureSearchConfig.CITATION_WEIGHT,
            )
        else:
            ranked = self._rank_papers(all_unique_papers, len(all_unique_papers))

        pre_screened = self._pre_screen_search_candidates(ranked)
        pre_relevance_kept = self._apply_pre_extraction_relevance_gate(topic, pre_screened)
        selected = self._select_search_candidates_for_extraction(pre_relevance_kept, top_k=max_papers)
        candidate_report = self._finalize_candidate_pressure_report(
            candidate_report,
            kept_before_prescreen=ranked,
            pre_screened=pre_screened,
            pre_relevance_kept=pre_relevance_kept,
            selected=selected,
        )
        self.last_candidate_pressure_report = candidate_report
        self._emit_candidate_pressure_report(candidate_report)
        
        return selected

    def _batch_extract(self, papers: List[Dict], batch_size: int) -> List[Dict]:
        """
        Run fine-grained extraction over papers in batches.
        """
        extractions = []
        total_batches = (len(papers) + batch_size - 1) // batch_size
        
        for i in range(0, len(papers), batch_size):
            batch = papers[i:i+batch_size]
            batch_num = i // batch_size + 1
            print(f"   Processing batch {batch_num}/{total_batches} ({len(batch)} papers)...")
            
            extraction = self._extract_batch(batch)
            extractions.extend(extraction)
            
            # Delay between batches.
            if i + batch_size < len(papers):
                time.sleep(0.3)
        
        return extractions
    
    def _deduplicate_before_extraction(self, papers: List[Dict]) -> List[Dict]:
        seen_ids = set()
        seen_titles = set()
        unique_papers = []
        removed_count = 0
        
        for p in papers:
            paper_id = p.get('id', '').strip()
            title = (p.get('title', '') or '').lower().strip()[:80]
            
            is_duplicate = False
            
            if paper_id and paper_id in seen_ids:
                is_duplicate = True
            elif title and title in seen_titles:
                is_duplicate = True
            
            if not is_duplicate:
                if paper_id:
                    seen_ids.add(paper_id)
                if title:
                    seen_titles.add(title)
                unique_papers.append(p)
            else:
                removed_count += 1
        
        if removed_count > 0:
            print(f"   [Deduplication] Removed {removed_count} duplicate papers before extraction")
        
        return unique_papers
    
    def _parallel_batch_extract(self, papers: List[Dict], batch_size: int) -> List[Dict]:
        from concurrent.futures import ThreadPoolExecutor, as_completed
        
        papers = self._deduplicate_before_extraction(papers)
        
        if not papers:
            return []
        
        batches = [papers[i:i+batch_size] for i in range(0, len(papers), batch_size)]
        total_batches = len(batches)
        
        print(f"   [Parallel Extract] Processing {total_batches} batches in parallel...")
        start_time = time.time()
        
        all_extractions = []
        
        with ThreadPoolExecutor(max_workers=min(self.MAX_PARALLEL_WORKERS, total_batches)) as executor:
            future_to_batch = {
                executor.submit(self._extract_batch, batch): idx 
                for idx, batch in enumerate(batches)
            }
            
            for future in as_completed(future_to_batch):
                batch_idx = future_to_batch[future]
                try:
                    extractions = future.result(timeout=LiteratureSearchConfig.PARALLEL_EXTRACT_TIMEOUT)
                    all_extractions.extend(extractions)
                    print(f"   [Batch {batch_idx + 1}/{total_batches}] Completed")
                except Exception as e:
                    print(f"   [Batch {batch_idx + 1}/{total_batches}] Failed; continuing with other batches")
        
        elapsed = time.time() - start_time
        print(f"   [Parallel Extract] Completed in {elapsed:.1f}s, {len(all_extractions)} papers extracted")
        
        return all_extractions

    def _extract_batch(self, papers: List[Dict]) -> List[Dict]:
        papers_text = ""
        for idx, p in enumerate(papers):
            venue_info = p.get('venue') or p.get('journal') or 'N/A'
            ref_count = p.get('reference_count', 0)
            abstract = (p.get('abstract') or 'N/A')[:1200]
            
            papers_text += f"""
### Paper {idx + 1}
Title: {p.get('title', 'N/A')}
Year: {p.get('year', 'N/A')}
Venue/Journal: {venue_info}
Citations: {p.get('citation_count', 0)} | Influential: {p.get('influential_citations', 0)} | References: {ref_count}
Abstract: {abstract}
---
"""
        
        prompt = f"""
TASK: Extract structured information from the following research papers.

EXTRACTION FIELDS (for each paper):
1. **core_problem**: What core scientific problem does this paper address?
2. **proposed_method**: What is the proposed method/approach? Be specific (architecture, loss function, etc.)
3. **key_innovation**: What is the key innovation compared to prior work?
4. **limitations**: What are the known limitations or weaknesses?
5. **performance**: What are the reported performance metrics? (specific numbers)
6. **data_requirements**: What data is required for this approach?
7. **research_gap**: What specific research gap does this paper address?
8. **related_work**: What are the main related works mentioned? (optional, from abstract)

PAPERS:
{papers_text}

OUTPUT FORMAT (JSON array):
[
  {{
    "title": "Paper title",
    "year": 2024,
    "citations": 100,
    "venue": "Conference/Journal name",
    "core_problem": "...",
    "proposed_method": "...",
    "key_innovation": "...",
    "limitations": "...",
    "performance": "...",
    "data_requirements": "...",
    "research_gap": "...",
    "related_work": "..."
  }},
  ...
]

IMPORTANT:
- Output ONLY valid JSON, no other text
- If a field is not mentioned in the paper, use "Not specified"
- Keep each field concise but informative
"""
        
        try:
            response = self._literature_llm_chat(
                system_prompt="You are an expert AI4S literature analyst.",
                user_prompt=prompt,
                temperature=0.2,
                model=Config.FAST_MODEL_NAME
            )
            
            if not response:
                print(f"      [Warning] Batch extraction failed and returned an empty response")
                return self._fallback_extract(papers)
            
            # Try multiple JSON extraction strategies.
            extractions = self._parse_json_response(response or "", papers)
            if extractions is not None:
                return extractions
            
            print(f"      [Warning] Initial parsing failed, retrying...")
            retry_prompt = prompt + "\n\nCRITICAL: Output ONLY a valid JSON array. No markdown, no explanations, no text before or after. Start with [ and end with ]."
            response = self._literature_llm_chat(
                system_prompt="You are an expert AI4S literature analyst.",
                user_prompt=retry_prompt,
                temperature=0.1,
                model=Config.FAST_MODEL_NAME
            )
            
            extractions = self._parse_json_response(response or "", papers)
            if extractions is not None:
                return extractions
            
            print(f"      [Warning] JSON parsing failed")
            return self._fallback_extract(papers)
                
        except Exception as e:
            print(f"      [Warning] Batch extraction failed; using fallback extraction")
            return self._fallback_extract(papers)
    
    def _parse_json_response(self, response: str, papers: List[Dict]) -> Optional[List[Dict]]:
        if not response:
            return None
        
        json_match = re.search(r'\[.*\]', response, re.DOTALL)
        if json_match:
            try:
                extractions = json.loads(json_match.group())
                if self._validate_extractions(extractions, len(papers)):
                    return self._add_source_info(extractions, papers)
            except json.JSONDecodeError:
                pass
        
        json_match = re.search(r'```(?:json)?\s*(\[.*?\])\s*```', response, re.DOTALL)
        if json_match:
            try:
                extractions = json.loads(json_match.group(1))
                if self._validate_extractions(extractions, len(papers)):
                    return self._add_source_info(extractions, papers)
            except json.JSONDecodeError:
                pass
        
        cleaned = self._repair_json(response)
        if cleaned:
            try:
                extractions = json.loads(cleaned)
                if self._validate_extractions(extractions, len(papers)):
                    return self._add_source_info(extractions, papers)
            except json.JSONDecodeError:
                pass
        
        extractions = self._extract_objects_one_by_one(response, len(papers))
        if extractions:
            return self._add_source_info(extractions, papers)
        
        return None
    
    def _validate_extractions(self, extractions: Any, expected_count: int) -> bool:
        if not isinstance(extractions, list):
            return False
        if len(extractions) == 0:
            return False
        valid_count = sum(1 for e in extractions if isinstance(e, dict) and e.get('title'))
        return valid_count >= max(1, expected_count // 2)
    
    def _add_source_info(self, extractions: List[Dict], papers: List[Dict]) -> List[Dict]:
        for ext, orig in zip(extractions, papers):
            ext['source'] = orig.get('source', 'unknown')
            ext['url'] = orig.get('url', '')
            ext['id'] = orig.get('id', '')
            ext['doi'] = orig.get('doi', '')
            ext['pmid'] = orig.get('pmid', '')
            ext['pmcid'] = orig.get('pmcid', '')
            ext['arxiv_id'] = orig.get('arxiv_id', '')
            ext['authors'] = orig.get('authors', [])
            ext['journal'] = orig.get('journal', '')
            ext['publication_types'] = orig.get('publication_types', [])
            ext['concepts'] = orig.get('concepts', [])
            ext['open_access_pdf'] = orig.get('open_access_pdf', '')
            ext['citation_count'] = orig.get('citation_count', 0)
            ext['reference_count'] = orig.get('reference_count', 0)
        return extractions
    
    def _repair_json(self, text: str) -> Optional[str]:
        json_match = re.search(r'\[.*\]', text, re.DOTALL)
        if not json_match:
            return None
        
        json_str = json_match.group()
        
        json_str = re.sub(r'^```\w*\n?', '', json_str)
        json_str = re.sub(r'\n?```$', '', json_str)
        
        json_str = json_str.replace("'", '"')
        json_str = re.sub(r',\s*\]', ']', json_str)
        json_str = re.sub(r',\s*\}', '}', json_str)
        json_str = re.sub(r'(\w+):', r'"\1":', json_str)
        
        return json_str
    
    def _extract_objects_one_by_one(self, text: str, expected_count: int) -> Optional[List[Dict]]:
        objects = re.findall(r'\{[^{}]*\}', text, re.DOTALL)
        if len(objects) < expected_count // 2:
            return None
        
        extractions = []
        for obj_str in objects:
            try:
                repaired = obj_str.replace("'", '"')
                repaired = re.sub(r'(\w+):', r'"\1":', repaired)
                obj = json.loads(repaired)
                if isinstance(obj, dict) and obj.get('title'):
                    extractions.append(obj)
            except (json.JSONDecodeError, Exception):
                continue
        
        if len(extractions) >= max(1, expected_count // 2):
            return extractions
        return None

    def _build_relevance_text(self, extraction: Dict[str, Any]) -> str:
        if not isinstance(extraction, dict):
            return ""
        parts = [
            extraction.get("title", ""),
            extraction.get("core_problem", ""),
            extraction.get("research_gap", ""),
            extraction.get("proposed_method", ""),
            extraction.get("key_innovation", ""),
            extraction.get("abstract", ""),
            " ".join(
                str(item).strip()
                for item in extraction.get("concepts", [])
                if str(item).strip()
            ) if isinstance(extraction.get("concepts"), list) else "",
        ]
        return " ".join(str(part or "").strip() for part in parts if str(part or "").strip())

    def _score_extraction_domain_relevance(self, extraction: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(extraction, dict):
            return {
                "score": 0.0,
                "required_matches": 0,
                "boost_matches": 0,
                "exclude_matches": 0,
                "should_include": False,
                "reason": "invalid_extraction",
            }

        filter_instance = self.domain_filter
        if filter_instance is None and self.current_domain != "unknown":
            filter_instance = DomainKeywordFilter(self.current_domain)
        if filter_instance is None:
            return {
                "score": 5.0,
                "required_matches": 0,
                "boost_matches": 0,
                "exclude_matches": 0,
                "should_include": True,
                "reason": "unknown_domain",
            }

        return filter_instance.score_paper(
            extraction.get("title", ""),
            self._build_relevance_text(extraction),
        )

    def _compute_relevance_signals(
        self,
        topic: str,
        extractions: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        if not extractions:
            return []

        documents = [self._build_relevance_text(ext) for ext in extractions]
        similarities: list[float] = [0.0 for _ in extractions]
        try:
            if documents:
                similarities = self.semantic_filter.compute_similarities(topic, documents)
        except Exception:
            similarities = [0.0 for _ in extractions]

        signals: list[Dict[str, Any]] = []
        for ext, similarity in zip(extractions, similarities):
            domain_result = self._score_extraction_domain_relevance(ext)
            domain_score = _safe_float(domain_result.get("score"), 0.0)
            exclude_matches = _safe_int(domain_result.get("exclude_matches"), 0)
            hard_reject = exclude_matches > 0 or (
                similarity < 0.045 and domain_score < 4.0
            )
            soft_keep = similarity >= 0.08 or domain_score >= 5.5
            signals.append(
                {
                    "semantic_similarity": round(max(similarity, 0.0), 4),
                    "domain_keyword_score": round(domain_score, 3),
                    "domain_should_include": bool(domain_result.get("should_include", True)),
                    "domain_reason": str(domain_result.get("reason", "") or "").strip(),
                    "exclude_matches": exclude_matches,
                    "hard_reject": hard_reject,
                    "soft_keep": soft_keep,
                }
            )
        return signals

    def _apply_pre_extraction_relevance_gate(
        self,
        topic: str,
        papers: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        if not papers:
            return []

        relevance_signals = self._compute_relevance_signals(topic, papers)
        kept: List[Dict[str, Any]] = []
        rejected: List[Dict[str, Any]] = []

        for idx, paper in enumerate(papers):
            signals = relevance_signals[idx] if idx < len(relevance_signals) else {}
            semantic_similarity = _safe_float(
                signals.get("semantic_similarity"), 0.0
            )
            domain_keyword_score = _safe_float(
                signals.get("domain_keyword_score"), 0.0
            )
            exclude_matches = _safe_int(signals.get("exclude_matches"), 0)
            paper["semantic_similarity"] = _safe_float(
                semantic_similarity, 0.0
            )
            paper["domain_keyword_score"] = _safe_float(
                domain_keyword_score, 0.0
            )
            paper["pre_extraction_domain_reason"] = str(
                signals.get("domain_reason", "") or ""
            ).strip()
            paper["pre_extraction_relevance_score"] = round(
                (semantic_similarity * 10.0)
                + domain_keyword_score,
                4,
            )
            pre_gate_reject = exclude_matches > 0 or (
                semantic_similarity < 0.02 and domain_keyword_score < 3.5
            )
            if pre_gate_reject:
                rejected.append(paper)
                continue
            kept.append(paper)

        if kept:
            print(
                f"[Pre-Extraction Relevance] Kept {len(kept)} papers before extraction "
                f"(removed {len(rejected)} weak-topic candidates)"
            )
            return kept

        fallback_ranked = sorted(
            papers,
            key=lambda item: (
                _safe_float(item.get("pre_extraction_relevance_score"), 0.0),
                _safe_float(item.get("hybrid_score"), 0.0),
                _safe_int(item.get("citation_count"), 0),
                _safe_int(item.get("year"), 0),
            ),
            reverse=True,
        )
        fallback_keep_count = max(1, min(5, len(fallback_ranked)))
        print(
            f"[Pre-Extraction Relevance] All candidates looked weak; keeping top "
            f"{fallback_keep_count} papers by lightweight relevance signals"
        )
        return fallback_ranked[:fallback_keep_count]

    def _filter_by_relevance(self, topic: str, extractions: List[Dict], min_relevance_score: float = 0.3) -> List[Dict]:
        """
        Filter papers based on content relevance.
        Evaluate the relevance of each paper's core problem / research gap to the target research goal.
        Papers below the threshold are filtered out.
        """
        if not extractions:
            return []

        relevance_signals = self._compute_relevance_signals(topic, extractions)
        auto_filtered = 0
        papers_for_eval = []
        kept_indices: list[int] = []
        for idx, ext in enumerate(extractions):
            signals = relevance_signals[idx] if idx < len(relevance_signals) else {}
            ext["semantic_similarity"] = _safe_float(
                signals.get("semantic_similarity"), 0.0
            )
            ext["domain_keyword_score"] = _safe_float(
                signals.get("domain_keyword_score"), 0.0
            )
            if signals.get("hard_reject"):
                auto_filtered += 1
                continue
            kept_indices.append(idx)
            papers_for_eval.append({
                'title': ext.get('title', ''),
                'proposed_method': ext.get('proposed_method', ''),
                'key_innovation': ext.get('key_innovation', ''),
                'core_problem': ext.get('core_problem', ''),
                'research_gap': ext.get('research_gap', ''),
                'semantic_similarity': _safe_float(signals.get('semantic_similarity'), 0.0),
                'domain_keyword_score': _safe_float(signals.get('domain_keyword_score'), 0.0),
                'domain_reason': str(signals.get('domain_reason', '') or ''),
            })

        if not papers_for_eval:
            print(f"   [Relevance] Filtered out {auto_filtered} irrelevant papers")
            return []
        
        papers_text = ""
        for idx, p in enumerate(papers_for_eval):
            papers_text += f"""
{idx+1}. {p['title'][:80]}
   Method: {p['proposed_method'][:140]}
   Innovation: {p['key_innovation'][:140]}
   Problem: {p['core_problem'][:150]}
   Gap: {p['research_gap'][:150]}
   Semantic similarity: {p['semantic_similarity']:.3f}
   Domain keyword score: {p['domain_keyword_score']:.2f}
   Domain signal: {p['domain_reason'][:120]}
"""
        
        prompt = f"""
TASK: Evaluate how relevant each paper is to the research topic.

RESEARCH TOPIC: {topic}

PAPERS:
{papers_text}

For each paper, judge whether it is actually relevant to the topic, and watch for cross-domain noise.

For each paper, return:
- score: 0-10
- keep: true/false
- cross_domain_noise: true/false
- reason: brief explanation

Scoring guidance:
- 0-2: irrelevant
- 3-4: weakly related or generic background only
- 5-6: relevant but not central
- 7-8: strongly relevant
- 9-10: highly central to the target topic

OUTPUT FORMAT (JSON array):
[
  {{"index": 0, "score": 8.5, "keep": true, "cross_domain_noise": false, "reason": "..."}},
  {{"index": 1, "score": 3.2, "keep": false, "cross_domain_noise": true, "reason": "..."}},
  ...
]

IMPORTANT: Output ONLY valid JSON, no other text.
"""
        
        try:
            response = self._literature_llm_chat(
                system_prompt="You are an expert at evaluating research paper relevance.",
                user_prompt=prompt,
                temperature=0.2,
                model=Config.FAST_MODEL_NAME
            )
            
            if not response:
                print(f"   [Relevance] LLM returned empty, skipping filter")
                return extractions
            
            json_match = re.search(r'\[.*\]', response, re.DOTALL)
            if json_match:
                scores = json.loads(json_match.group())
                
                filtered = []
                removed_count = auto_filtered
                score_lookup = {
                    _safe_int(item.get("index"), -1): item
                    for item in scores
                    if isinstance(item, dict)
                }
                kept_index_lookup = {kept_idx: relative_idx for relative_idx, kept_idx in enumerate(kept_indices)}

                for original_idx, ext in enumerate(extractions):
                    if original_idx not in kept_index_lookup:
                        continue
                    relative_idx = kept_index_lookup[original_idx]
                    score_info = score_lookup.get(relative_idx)
                    signals = relevance_signals[original_idx] if original_idx < len(relevance_signals) else {}
                    if score_info:
                        score = _safe_float(score_info.get('score', 5.0), 5.0)
                        keep = bool(score_info.get('keep', score >= min_relevance_score * 10))
                        cross_domain_noise = bool(score_info.get('cross_domain_noise', False))
                        auto_keep = bool(signals.get("soft_keep"))
                        if cross_domain_noise:
                            removed_count += 1
                        elif (keep and score >= min_relevance_score * 10) or auto_keep:
                            ext['relevance_score'] = max(score, ext.get('relevance_score', 0.0) or 0.0)
                            ext['relevance_reason'] = str(score_info.get('reason', '') or '').strip()
                            filtered.append(ext)
                        else:
                            removed_count += 1
                    elif signals.get("soft_keep"):
                        ext['relevance_score'] = max(
                            _safe_float(ext.get('relevance_score'), 0.0),
                            5.0,
                        )
                        filtered.append(ext)
                    else:
                        removed_count += 1
                
                if removed_count > 0:
                    print(f"   [Relevance] Filtered out {removed_count} irrelevant papers")
                return filtered
            else:
                print(f"   [Relevance] No valid JSON, skipping filter")
                return extractions
                
        except Exception as e:
            print(f"   [Relevance] Filtering failed; skipping relevance filter")
            return extractions
    
    def _rerank_by_relevance(self, topic: str, extractions: List[Dict]) -> List[Dict]:
        """
        Rerank papers by relevance score.
        Prioritize papers that are most relevant to the research goal.
        """
        if not extractions:
            return []
        
        if not any(ext.get('relevance_score') for ext in extractions):
            return extractions
        
        def relevance_sort_key(ext):
            score = _safe_float(ext.get('relevance_score', 5.0), 5.0)
            citations = _safe_float(ext.get('citations', 0), 0.0)
            year = _safe_int(ext.get('year', 2020), 2020)
            current_year = datetime.now(timezone.utc).year
            recency_bonus = max(0.0, 2.0 - 0.5 * max(0, current_year - year))

            final_score = score * 0.6 + min(4, citations / 100) + recency_bonus
            return final_score
        
        reranked = sorted(extractions, key=relevance_sort_key, reverse=True)
        
        return reranked

    def _fallback_extract(self, papers: List[Dict]) -> List[Dict]:
        extractions = []
        for p in papers:
            abstract = p.get('abstract') or ''
            extractions.append({
                'title': p.get('title', 'N/A'),
                'year': p.get('year', 'N/A'),
                'citations': p.get('citation_count', 0),
                'source': p.get('source', 'unknown'),
                'url': p.get('url', ''),
                'core_problem': 'Not extracted - see abstract',
                'proposed_method': 'Not extracted - see abstract',
                'key_innovation': 'Not extracted - see abstract',
                'limitations': 'Not extracted - see abstract',
                'performance': 'Not extracted - see abstract',
                'data_requirements': 'Not extracted - see abstract',
                'abstract': abstract[:500] if abstract else ''
            })
        return extractions

    def _two_stage_summarize(self, topic: str, extractions: List[Dict]) -> Tuple[str, Dict]:
        """
        Two-stage summarization:
        1. Per-batch summary (optional, useful for debugging)
        2. Global integrated summary
        """
        if not extractions:
            return "No papers to summarize.", {}
        
        # ====== Global integrated summary ======
        # Prepare condensed extractions for the top layer of the pyramid.
        condensed_extractions = []
        for ext in extractions[:30]:  # Keep detailed extraction data for the top 30 papers.
            condensed_extractions.append({
                'title': ext.get('title', 'N/A')[:80],
                'year': ext.get('year', 'N/A'),
                'core_problem': ext.get('core_problem', '')[:150],
                'key_innovation': ext.get('key_innovation', '')[:150],
                'limitations': ext.get('limitations', '')[:150],
            })
        
        # Format as text.
        condensed_text = json.dumps(condensed_extractions, ensure_ascii=False, indent=2)
        
        # Global summary prompt.
        summary_prompt = f"""
Create a comprehensive literature review for the research topic: "{topic}"

You have extracted detailed information from {len(extractions)} papers.

EXTRACTED PAPERS (condensed):
{condensed_text}

TASK:
Create a structured literature review focusing on:

1. **Core Problems Identified**: What are the main scientific problems in this field?

2. **SOTA Evolution**: 
   - Recent methods (2023-2025): What are the dominant approaches?
   - Foundational works: What are the must-cite papers that established the field?
   - Key trends: What directions is the field moving?

3. **Common Limitations**: What limitations are shared across multiple methods?

4. **Research Gaps**: What specific problems remain unsolved? What opportunities exist?

5. **Key Papers**: List the 10-15 most important papers with:
   - Title
   - Why it's important
   - What limitation it addresses

REQUIREMENTS:
- Use future tense for theoretical proposals
- Be specific about limitations and gaps
- Prioritize recent papers but include foundational works
- Output in English

OUTPUT FORMAT:
## Core Problems
[...]

## SOTA Evolution
### Recent Methods (2023-2025)
[...]

### Foundational Works
[...]

## Common Limitations
[...]

## Research Gaps
[...]

## Key Papers
[... Detailed list with importance reasoning ...]
"""
        
        try:
            summary = self._literature_llm_chat(
                system_prompt="You are an expert AI4S literature review specialist.",
                user_prompt=summary_prompt,
                temperature=0.3
            )
            summary = summary or "Summary generation failed."
        except Exception as e:
            summary = f"Summary generation failed: {str(e)[:100]}"
        
        # Build the knowledge base while preserving full extraction data.
        knowledge_base = {
            "topic": topic,
            "total_papers": len(extractions),
            "sota_methods": [],  # Filled later.
            "core_problems": [],
            "limitations": [],
            "research_gaps": [],
            "foundational_works": [],
            "detailed_extractions": extractions,  # Full extraction store.
            "summary": summary
        }
        
        return summary, knowledge_base

    def _search_arxiv(self, query, limit):
        return self._search_source(
            SOURCE_ARXIV,
            query,
            limit=limit,
            sort="relevance",
            domain=self.current_domain,
        )

    def _merge_and_deduplicate(self, arxiv_results, semantic_results):
        """Legacy method kept for backward compatibility."""
        seen = set()
        merged = []
        
        for p in arxiv_results:
            key = p['title'].lower()[:50]
            if key not in seen:
                seen.add(key)
                merged.append(p)
        
        for p in semantic_results:
            key = p['title'].lower()[:50]
            if key not in seen:
                seen.add(key)
                merged.append(p)
        
        return merged

    def _rank_papers(self, papers, top_n=None):
        now = datetime.now(timezone.utc)
        
        def score(p):
            s = 0
            
            year = _safe_int(p.get('year'), 0)
            if year > 0:
                age = now.year - year
                s += max(0, 10 - age * 1.5)
            
            citations = _safe_float(p.get('citation_count', 0), 0.0)
            s += min(3, citations / 100)
            
            influential = _safe_float(p.get('influential_citations', 0), 0.0)
            if influential:
                s += influential * 0.3
            elif citations > 0:
                s += min(1, citations / 500)  # If influential citations are unavailable but citation count exists, grant a small bonus.
            
            abstract = (p.get('abstract') or '').lower()
            sota_indicators = ['state-of-the-art', 'outperform', 'novel', 'breakthrough', 'new architecture', 'new method']
            for kw in sota_indicators:
                if kw in abstract:
                    s += 1.5
            
            negative = ['limitation', 'challenge', 'bottleneck', 'drawback']
            for kw in negative:
                if kw in abstract:
                    s += 0.5
            
            if p.get('source') == 'arxiv':
                s += 0.5
            
            return s
        
        ranked = sorted(papers, key=score, reverse=True)
        
        # Force-retain highly cited papers regardless of age.
        if top_n and len(ranked) >= top_n:
            foundation_papers = [
                p for p in ranked
                if _safe_float(p.get('citation_count', 0), 0.0) > 100 or _safe_float(p.get('influential_citations', 0), 0.0) > 10
            ]
            recent_papers = [
                p for p in ranked
                if _safe_int(p.get('year'), 0) > 0 and (now.year - _safe_int(p.get('year'), 0)) <= 2
            ]
            
            result = []
            used = set()
            
            # First retain highly cited papers.
            for p in foundation_papers[:max(2, top_n // 4)]:
                key = p['title'].lower()[:30]
                if key not in used:
                    result.append(p)
                    used.add(key)
            
            # Then retain recent papers.
            for p in recent_papers[:max(2, top_n // 3)]:
                key = p['title'].lower()[:30]
                if key not in used:
                    result.append(p)
                    used.add(key)
            
            # Fill the remaining slots.
            for p in ranked:
                if len(result) >= top_n:
                    break
                key = p['title'].lower()[:30]
                if key not in used:
                    result.append(p)
                    used.add(key)
            
            return result
        
        return ranked[:top_n] if top_n else ranked

    def _format_papers(self, papers):
        text = ""
        for p in papers:
            text += f"""
Title: {p['title']}
Year: {p.get('year', 'N/A')}
Citations: {p.get('citation_count', 0)}
Source: {p['source']}
Abstract: {(p.get('abstract') or 'N/A')[:500]}
---
"""
        return text

    def _summarize_knowledge(self, topic, raw_text):
        prompt = f"""
Create a critical literature review for topic: {topic}

PAPERS:
{raw_text}

Focus on:
1. Current SOTA methods and their performance
2. Known limitations and failure modes
3. Research gaps and opportunities

Use future tense for theoretical proposals.
"""
        response = self._literature_llm_chat(
            system_prompt="AI4S Literature Specialist. Critical and focused on finding gaps.",
            user_prompt=prompt,
            temperature=0.3
        )
        return response or "Literature review generation failed."
    
    def _parallel_search(self, topic: str, min_papers: int, max_papers: int, 
                        search_queries: Optional[List[str]] = None,
                        search_mode: str = LITERATURE_SEARCH_MODE) -> List[Dict]:
        try:
            from concurrent.futures import ThreadPoolExecutor, as_completed
            enabled_sources = self._resolve_enabled_sources(
                search_mode,
                domain=self.current_domain,
            )
            candidate_report = self._init_candidate_pressure_report(
                topic=topic,
                search_mode=search_mode,
                max_papers=max_papers,
                enabled_sources=enabled_sources,
                used_parallel=True,
            )
            
            if not search_queries:
                search_queries = self._generate_multi_strategy_queries(topic)
            
            # At this point search_queries is guaranteed to be List[str].
            query_tasks = []
            for i, q in enumerate(search_queries):
                dynamic_params = self._generate_dynamic_search_params(i, len(search_queries))
                query_tasks.append((q, dynamic_params))
            
            print(f"\n[Parallel Search] Searching {len(search_queries)} differentiated queries in parallel with a thread pool:")
            for idx, (q, params) in enumerate(query_tasks):
                year_range = f"{params.get('year_from') or 'Start'}-{params.get('year_to') or 'Now'}"
                limit = params.get('limit', 15)
                print(f"   Query {idx+1}: {q[:80]}... [Limit: {limit}, Strategy: {params.get('sort')}, Years: {year_range}, {params.get('desc')}]")
            
            start_time = time.time()
            
            all_papers = []
            
            stats = {
                "total_retrieved": 0, 
                "duplicates_removed": 0, 
                "sources": {s: 0 for s in enabled_sources}
            }
            source_map = {source: source for source in enabled_sources}
            
            def search_single_query(query_info):
                query_index, query, params = query_info
                results = []
                query = query.strip()
                if not query:
                    return {
                        "query_report": self._make_candidate_pressure_query_entry(
                            query_index=query_index + 1,
                            query=query,
                            params=params,
                            enabled_sources=enabled_sources,
                        ),
                        "papers": [],
                    }
                
                limit = params.get('limit', 15)
                sort = params.get('sort', 'relevance')
                year_from = params.get('year_from')
                year_to = params.get('year_to')
                query_report = self._make_candidate_pressure_query_entry(
                    query_index=query_index + 1,
                    query=query,
                    params=params,
                    enabled_sources=enabled_sources,
                )

                for source in enabled_sources:
                    if self.rate_limiter.is_circuit_open(source):
                        continue
                    try:
                        self.rate_limiter.wait_if_needed(source)
                        batch = self._search_source(
                            source,
                            query,
                            limit=limit,
                            sort=sort,
                            domain=self.current_domain,
                        )
                        if batch:
                            self.rate_limiter.record_success(source)
                            filtered_batch = self._apply_year_filter(batch, year_from, year_to)
                            results.extend(filtered_batch)
                        else:
                            self.rate_limiter.record_failure(source)
                    except Exception:
                        self.rate_limiter.record_failure(source)
                
                filtered_results = _filter_search_results_for_mode(results, search_mode)
                for paper in filtered_results:
                    if not isinstance(paper, dict):
                        continue
                    paper.setdefault("retrieval_query_index", query_index + 1)
                    paper.setdefault("retrieval_query_text", query)
                    paper.setdefault(
                        "retrieval_query_strategy",
                        str(params.get("desc") or "").strip(),
                    )
                query_report["retrieved_after_filters"] = len(filtered_results)
                source_counts = query_report.get("retrieved_by_source", {})
                if isinstance(source_counts, dict):
                    for paper in filtered_results:
                        source = str(paper.get("source") or "unknown").strip() or "unknown"
                        source_counts[source] = source_counts.get(source, 0) + 1
                return {
                    "query_report": query_report,
                    "papers": filtered_results,
                }
            
            query_tasks = []
            for i, q in enumerate(search_queries):
                dynamic_params = self._generate_dynamic_search_params(i, len(search_queries))
                query_tasks.append((i, q, dynamic_params))
            
            max_workers = max(1, min(self.MAX_PARALLEL_WORKERS, len(search_queries)))
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                futures = {executor.submit(search_single_query, task): task[1] for task in query_tasks}
                query_reports_by_index: Dict[int, Dict[str, Any]] = {}
                
                for future in as_completed(futures):
                    try:
                        result = future.result(timeout=LiteratureSearchConfig.PARALLEL_QUERY_TIMEOUT)
                        papers = (
                            result.get("papers", [])
                            if isinstance(result, dict)
                            else []
                        )
                        query_report = (
                            result.get("query_report", {})
                            if isinstance(result, dict)
                            else {}
                        )
                        query_index = _safe_int(query_report.get("query_index"), 0)
                        if query_index > 0:
                            query_reports_by_index[query_index] = query_report
                        for p in papers:
                            stats["total_retrieved"] += 1
                            source = p.get('source', 'unknown')
                            stats_key = source_map.get(source, source)
                            stats["sources"][stats_key] = stats["sources"].get(stats_key, 0) + 1
                            candidate_report["global"]["retrieved_by_source"][stats_key] = (
                                _safe_int(candidate_report["global"]["retrieved_by_source"].get(stats_key), 0) + 1
                            )
                            
                            is_dup, _, _ = self.deduplicator.check_and_add(p)
                            if is_dup:
                                stats["duplicates_removed"] += 1
                                if query_index > 0:
                                    query_report["duplicates_removed"] = _safe_int(
                                        query_report.get("duplicates_removed"), 0
                                    ) + 1
                                continue
                                
                            all_papers.append(p)
                            if query_index > 0:
                                query_report["unique_kept"] = _safe_int(
                                    query_report.get("unique_kept"), 0
                                ) + 1
                    except Exception as e:
                        query = futures[future]
                        print(f"   Query '{query[:30]}...' failed: {str(e)[:40]}")
                candidate_report["per_query"] = [
                    query_reports_by_index[index]
                    for index in sorted(query_reports_by_index)
                ]
            
            elapsed = time.time() - start_time
            candidate_report["global"]["total_retrieved"] = stats["total_retrieved"]
            candidate_report["global"]["duplicates_removed"] = stats["duplicates_removed"]
            
            dup_rate = stats["duplicates_removed"] / max(stats["total_retrieved"], 1) * 100
            print(f"\n[Parallel Deduplication Stats]")
            print(f"   - Total API calls (approx): {stats['total_retrieved']}")
            print(f"   - Duplicates removed: {stats['duplicates_removed']} ({dup_rate:.1f}%)")
            print(f"   - Unique papers kept: {len(all_papers)}")
            print(f"   - Source distribution: {dict(stats['sources'])}")
            print(f"[Parallel Search] Completed in {elapsed:.1f}s and retrieved {len(all_papers)} papers")

            pre_screened = self._pre_screen_search_candidates(all_papers)
            pre_relevance_kept = self._apply_pre_extraction_relevance_gate(topic, pre_screened)
            
            if len(pre_relevance_kept) >= 10 and topic:
                ranked_papers = self.hybrid_searcher.search(
                    topic, 
                    pre_relevance_kept, 
                    top_k=len(pre_relevance_kept),
                    bm25_weight=LiteratureSearchConfig.BM25_WEIGHT,
                    dense_weight=LiteratureSearchConfig.DENSE_WEIGHT,
                    citation_weight=LiteratureSearchConfig.CITATION_WEIGHT,
                )
            else:
                ranked_papers = self._rank_papers(pre_relevance_kept, len(pre_relevance_kept))

            selected_papers = self._select_search_candidates_for_extraction(
                ranked_papers,
                top_k=max_papers,
            )
            candidate_report = self._finalize_candidate_pressure_report(
                candidate_report,
                kept_before_prescreen=all_papers,
                pre_screened=pre_screened,
                pre_relevance_kept=pre_relevance_kept,
                selected=selected_papers,
            )
            self.last_candidate_pressure_report = candidate_report
            self._emit_candidate_pressure_report(candidate_report)

            return selected_papers[:max_papers]
            
        except ImportError as e:
            print(f"[Parallel Search] Parallel module unavailable, falling back to serial mode: {e}")
            return self._proactive_search(
                topic,
                min_papers,
                max_papers,
                search_queries,
                search_mode=search_mode,
            )
        except Exception as e:
            print(f"[Parallel Search] Error encountered, falling back to serial mode: {e}")
            return self._proactive_search(
                topic,
                min_papers,
                max_papers,
                search_queries,
                search_mode=search_mode,
            )
