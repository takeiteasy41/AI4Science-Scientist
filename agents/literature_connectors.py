import arxiv
import re
import threading
from contextlib import nullcontext
from typing import Any, Dict, List, Optional

import requests

from agents.domain_keywords import DomainKeywordFilter
from core.settings import LiteratureSearchConfig

LITERATURE_SEARCH_MODE = "literature"
BENCHMARK_SEARCH_MODE = "benchmark"

SOURCE_OPENALEX = "openalex"
SOURCE_ARXIV = "arxiv"
SOURCE_CROSSREF = "crossref"
SOURCE_EUROPE_PMC = "europe_pmc"
SOURCE_DUCKDUCKGO = "duckduckgo"

SEARCH_MODE_SOURCE_ORDERS = {
    LITERATURE_SEARCH_MODE: (
        SOURCE_OPENALEX,
        SOURCE_ARXIV,
        SOURCE_CROSSREF,
        SOURCE_EUROPE_PMC,
        SOURCE_DUCKDUCKGO,
    ),
    BENCHMARK_SEARCH_MODE: (
        SOURCE_OPENALEX,
        SOURCE_EUROPE_PMC,
        SOURCE_ARXIV,
        SOURCE_CROSSREF,
    ),
}

EUROPE_PMC_DOMAIN_ALLOWLIST = {
    "protein_structure",
    "drug_design",
    "neuroscience",
    "molecular_dynamics",
    "mrna_lnp",
    "computational_chemistry",
}


def normalize_identifier_url(value: Any) -> str:
    return str(value or "").strip()


def normalize_doi(value: Any) -> str:
    doi = str(value or "").strip()
    if not doi:
        return ""
    doi = doi.replace("https://doi.org/", "").replace("http://doi.org/", "")
    doi = doi.replace("https://dx.doi.org/", "").replace("http://dx.doi.org/", "")
    return doi.strip().lower()


def extract_arxiv_id(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    patterns = (
        r"arxiv\.org/abs/(\d+\.\d+)",
        r"arxiv\.org/pdf/(\d+\.\d+)",
        r"arXiv[:\.](\d+\.\d+)",
        r"(\d{4}\.\d{4,5})",
    )
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return match.group(1)
    return ""


def normalize_title_for_match(value: Any) -> str:
    title = str(value or "").strip().lower()
    title = re.sub(r"[^\w\s]", " ", title)
    title = re.sub(r"\s+", " ", title)
    return title.strip()


def reconstruct_openalex_abstract(abstract_inverted_index: Any) -> str:
    if not isinstance(abstract_inverted_index, dict) or not abstract_inverted_index:
        return ""
    try:
        max_position = max(
            position
            for positions in abstract_inverted_index.values()
            if isinstance(positions, list)
            for position in positions
            if isinstance(position, int) and position >= 0
        )
    except ValueError:
        return ""
    tokens = [""] * (max_position + 1)
    for token, positions in abstract_inverted_index.items():
        if not isinstance(positions, list):
            continue
        for position in positions:
            if isinstance(position, int) and 0 <= position < len(tokens) and not tokens[position]:
                tokens[position] = str(token)
    return " ".join(token for token in tokens if token).strip()


def _normalize_author_names(authors: Any, field: str = "display_name") -> list[str]:
    normalized: list[str] = []
    for author in authors if isinstance(authors, list) else []:
        if isinstance(author, dict):
            if field in author and author.get(field):
                normalized.append(str(author.get(field)))
                continue
            author_info = author.get("author")
            if isinstance(author_info, dict) and author_info.get("display_name"):
                normalized.append(str(author_info.get("display_name")))
                continue
    return normalized


class BasePaperConnector:
    source_name: str = "base"

    def is_enabled_for(self, *, search_mode: str, domain: str) -> bool:
        return True

    def search(
        self,
        query: str,
        *,
        limit: int,
        sort: str = "relevance",
        domain: str = "unknown",
    ) -> list[dict[str, Any]]:
        raise NotImplementedError


class ArxivConnector(BasePaperConnector):
    source_name = SOURCE_ARXIV

    def __init__(self, source_execution_locks: Optional[dict[str, threading.Lock]] = None):
        self._source_execution_locks = source_execution_locks or {}

    def search(
        self,
        query: str,
        *,
        limit: int,
        sort: str = "relevance",
        domain: str = "unknown",
    ) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        max_retries = 3
        base_delay = 5
        effective_limit = max(1, min(limit, LiteratureSearchConfig.ARXIV_MAX_RESULTS_PER_QUERY))
        page_size = min(max(effective_limit, 5), 100)
        source_lock = self._source_execution_locks.get(SOURCE_ARXIV)
        context = (
            source_lock
            if LiteratureSearchConfig.ARXIV_SERIAL_MODE and source_lock
            else nullcontext()
        )

        with context:
            for attempt in range(max_retries):
                try:
                    client = arxiv.Client(
                        page_size=page_size,
                        delay_seconds=max(3.0, LiteratureSearchConfig.ARXIV_MIN_INTERVAL),
                        num_retries=1,
                    )
                    search = arxiv.Search(
                        query=query,
                        max_results=effective_limit,
                        sort_by=arxiv.SortCriterion.Relevance,
                    )
                    for record in client.results(search):
                        pdf_url = getattr(record, "pdf_url", "") or ""
                        results.append(
                            {
                                "source": SOURCE_ARXIV,
                                "id": record.entry_id,
                                "title": record.title,
                                "abstract": record.summary,
                                "year": record.published.year if record.published else None,
                                "url": record.entry_id,
                                "citation_count": 0,
                                "doi": normalize_doi(getattr(record, "doi", "") or ""),
                                "arxiv_id": extract_arxiv_id(record.entry_id),
                                "authors": [
                                    getattr(author, "name", "")
                                    for author in getattr(record, "authors", []) or []
                                    if getattr(author, "name", "")
                                ],
                                "journal": getattr(record, "journal_ref", "") or "",
                                "venue": getattr(record, "journal_ref", "") or "",
                                "open_access_pdf": pdf_url,
                                "publication_types": ["preprint"],
                                "concepts": [],
                            }
                        )
                    return results
                except Exception as exc:
                    error_msg = str(exc)
                    lower_msg = error_msg.lower()
                    if "429" in error_msg or "rate limit" in lower_msg:
                        wait_time = max(
                            base_delay * (2 ** attempt),
                            LiteratureSearchConfig.ARXIV_RATE_LIMIT_COOLDOWN,
                        )
                        import time
                        time.sleep(wait_time)
                    elif "503" in error_msg:
                        wait_time = base_delay * (1.5 ** attempt)
                        import time
                        time.sleep(wait_time)
                    else:
                        break
        return results


class OpenAlexConnector(BasePaperConnector):
    source_name = SOURCE_OPENALEX
    BASE_URL = "https://api.openalex.org/works"

    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({"Accept": "application/json"})

    @staticmethod
    def normalize_work(work: Dict[str, Any]) -> dict[str, Any]:
        primary_location = work.get("primary_location") or {}
        best_oa_location = work.get("best_oa_location") or {}
        source = primary_location.get("source") or {}
        primary_topic = work.get("primary_topic") or {}
        topics = work.get("topics") or []
        concepts = []
        for topic in topics:
            if isinstance(topic, dict) and topic.get("display_name"):
                concepts.append(str(topic.get("display_name")))
        if primary_topic.get("display_name") and primary_topic.get("display_name") not in concepts:
            concepts.insert(0, str(primary_topic.get("display_name")))
        ids = work.get("ids") or {}
        doi = normalize_doi(ids.get("doi") or work.get("doi"))
        pmid = normalize_identifier_url(ids.get("pmid", "")).replace(
            "https://pubmed.ncbi.nlm.nih.gov/", ""
        ).strip("/")
        return {
            "source": SOURCE_OPENALEX,
            "id": normalize_identifier_url(work.get("id")),
            "title": str(work.get("title") or work.get("display_name") or ""),
            "abstract": reconstruct_openalex_abstract(work.get("abstract_inverted_index")),
            "year": work.get("publication_year"),
            "url": normalize_identifier_url(
                primary_location.get("landing_page_url")
                or best_oa_location.get("landing_page_url")
                or work.get("id")
            ),
            "citation_count": work.get("cited_by_count", 0) or 0,
            "reference_count": work.get("referenced_works_count", 0) or 0,
            "doi": doi,
            "pmid": pmid,
            "pmcid": "",
            "arxiv_id": extract_arxiv_id(
                ids.get("arxiv")
                or primary_location.get("landing_page_url")
                or best_oa_location.get("landing_page_url")
            ),
            "authors": _normalize_author_names(work.get("authorships")),
            "venue": str(source.get("display_name") or ""),
            "journal": str(source.get("display_name") or ""),
            "publication_types": [str(work.get("type") or "")] if work.get("type") else [],
            "concepts": concepts,
            "open_access_pdf": normalize_identifier_url(best_oa_location.get("pdf_url")),
            "source_quality": "high",
        }

    def search(
        self,
        query: str,
        *,
        limit: int,
        sort: str = "relevance",
        domain: str = "unknown",
    ) -> list[dict[str, Any]]:
        params = {"search": query, "per_page": min(max(limit, 1), 25)}
        response = self.session.get(self.BASE_URL, params=params, timeout=20)
        if response.status_code != 200:
            return []
        payload = response.json()
        normalized_results = [
            self.normalize_work(work)
            for work in payload.get("results", [])
            if isinstance(work, dict)
        ]
        resolved_domain = str(domain or "unknown").strip().lower()
        if not resolved_domain or resolved_domain == "unknown":
            return normalized_results

        filter_instance = DomainKeywordFilter(resolved_domain)
        filtered_results: list[dict[str, Any]] = []
        for paper in normalized_results:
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
            required_matches = int(score.get("required_matches", 0) or 0)
            domain_score = float(score.get("score", 0.0) or 0.0)
            if required_matches > 0 or domain_score >= 5.0:
                filtered_results.append(paper)
        return filtered_results

    def fetch_by_doi(self, doi: str) -> dict[str, Any]:
        normalized_doi = normalize_doi(doi)
        if not normalized_doi:
            return {}
        response = self.session.get(
            self.BASE_URL,
            params={"filter": f"doi:{normalized_doi}", "per_page": 1},
            timeout=20,
        )
        if response.status_code != 200:
            return {}
        payload = response.json()
        results = payload.get("results", [])
        if not results:
            return {}
        return self.normalize_work(results[0])

    def fetch_by_title(self, title: str, year: Optional[int] = None) -> dict[str, Any]:
        normalized_target = normalize_title_for_match(title)
        if not normalized_target:
            return {}
        response = self.session.get(
            self.BASE_URL,
            params={"search": title, "per_page": 5},
            timeout=20,
        )
        if response.status_code != 200:
            return {}
        payload = response.json()
        candidates = [
            self.normalize_work(work)
            for work in payload.get("results", [])
            if isinstance(work, dict)
        ]
        for candidate in candidates:
            normalized_candidate = normalize_title_for_match(candidate.get("title"))
            if normalized_candidate == normalized_target:
                if year is None or not candidate.get("year") or candidate.get("year") == year:
                    return candidate
        return {}


class CrossrefConnector(BasePaperConnector):
    source_name = SOURCE_CROSSREF
    BASE_URL = "https://api.crossref.org/works"

    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({"Accept": "application/json"})

    @staticmethod
    def normalize_work(work: Dict[str, Any]) -> dict[str, Any]:
        published = work.get("published-print") or work.get("published-online") or {}
        date_parts = published.get("date-parts") or []
        year = date_parts[0][0] if date_parts and date_parts[0] else None
        links = work.get("link") or []
        pdf_url = ""
        for link in links:
            if isinstance(link, dict) and "pdf" in str(link.get("content-type", "")).lower():
                pdf_url = str(link.get("URL") or "")
                break
        return {
            "source": SOURCE_CROSSREF,
            "id": normalize_identifier_url(work.get("DOI")),
            "title": str((work.get("title") or [""])[0]),
            "abstract": str(work.get("abstract") or ""),
            "year": year,
            "url": normalize_identifier_url(
                work.get("URL") or pdf_url or f"https://doi.org/{work.get('DOI', '')}"
            ),
            "citation_count": work.get("is-referenced-by-count", 0) or 0,
            "reference_count": work.get("reference-count", 0) or 0,
            "doi": normalize_doi(work.get("DOI")),
            "pmid": "",
            "pmcid": "",
            "arxiv_id": extract_arxiv_id(
                " ".join(
                    [
                        normalize_identifier_url(work.get("URL")),
                        str((work.get("alternative-id") or [""])[0]),
                    ]
                )
            ),
            "authors": [
                " ".join(
                    part
                    for part in [author.get("given", ""), author.get("family", "")]
                    if part
                ).strip()
                for author in work.get("author", [])
                if isinstance(author, dict)
            ],
            "venue": str((work.get("container-title") or [""])[0]),
            "journal": str((work.get("container-title") or [""])[0]),
            "publication_types": [str(item) for item in work.get("type", [])]
            if isinstance(work.get("type"), list)
            else ([str(work.get("type"))] if work.get("type") else []),
            "concepts": [],
            "open_access_pdf": pdf_url,
            "publisher": str(work.get("publisher") or ""),
            "source_quality": "medium",
        }

    def search(
        self,
        query: str,
        *,
        limit: int,
        sort: str = "relevance",
        domain: str = "unknown",
    ) -> list[dict[str, Any]]:
        params = {
            "query": query,
            "rows": min(max(limit, 1), 20),
            "mailto": "codex-agent@example.com",
        }
        response = self.session.get(self.BASE_URL, params=params, timeout=20)
        if response.status_code != 200:
            return []
        payload = response.json()
        items = payload.get("message", {}).get("items", [])
        return [self.normalize_work(work) for work in items if isinstance(work, dict)]

    def fetch_by_doi(self, doi: str) -> dict[str, Any]:
        normalized_doi = normalize_doi(doi)
        if not normalized_doi:
            return {}
        response = self.session.get(
            f"{self.BASE_URL}/{normalized_doi}",
            timeout=20,
        )
        if response.status_code != 200:
            return {}
        payload = response.json()
        message = payload.get("message", {})
        if not isinstance(message, dict):
            return {}
        return self.normalize_work(message)

    def fetch_by_title(self, title: str, year: Optional[int] = None) -> dict[str, Any]:
        normalized_target = normalize_title_for_match(title)
        if not normalized_target:
            return {}
        response = self.session.get(
            self.BASE_URL,
            params={
                "query.bibliographic": title,
                "rows": 5,
                "mailto": "codex-agent@example.com",
            },
            timeout=20,
        )
        if response.status_code != 200:
            return {}
        payload = response.json()
        items = payload.get("message", {}).get("items", [])
        candidates = [
            self.normalize_work(work)
            for work in items
            if isinstance(work, dict)
        ]
        for candidate in candidates:
            normalized_candidate = normalize_title_for_match(candidate.get("title"))
            if normalized_candidate == normalized_target:
                if year is None or not candidate.get("year") or candidate.get("year") == year:
                    return candidate
        return {}


class EuropePMCConnector(BasePaperConnector):
    source_name = SOURCE_EUROPE_PMC
    BASE_URL = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"

    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({"Accept": "application/json"})

    def is_enabled_for(self, *, search_mode: str, domain: str) -> bool:
        return str(domain or "").strip().lower() in EUROPE_PMC_DOMAIN_ALLOWLIST

    @staticmethod
    def normalize_result(result: Dict[str, Any]) -> dict[str, Any]:
        pmid = str(result.get("pmid") or "")
        pmcid = str(result.get("pmcid") or "")
        doi = normalize_doi(result.get("doi"))
        url = ""
        if pmcid:
            url = f"https://europepmc.org/article/PMC/{pmcid}"
        elif pmid:
            url = f"https://europepmc.org/article/MED/{pmid}"
        elif doi:
            url = f"https://doi.org/{doi}"
        return {
            "source": SOURCE_EUROPE_PMC,
            "id": str(result.get("id") or pmcid or pmid or doi),
            "title": str(result.get("title") or ""),
            "abstract": str(result.get("abstractText") or ""),
            "year": int(result.get("pubYear")) if str(result.get("pubYear") or "").isdigit() else None,
            "url": url,
            "citation_count": int(result.get("citedByCount") or 0),
            "reference_count": 0,
            "doi": doi,
            "pmid": pmid,
            "pmcid": pmcid,
            "arxiv_id": "",
            "authors": [str(result.get("authorString") or "")] if result.get("authorString") else [],
            "venue": str(result.get("journalTitle") or ""),
            "journal": str(result.get("journalTitle") or ""),
            "publication_types": [str(item).strip() for item in str(result.get("pubType") or "").split(";") if str(item).strip()],
            "concepts": [],
            "open_access_pdf": url if str(result.get("hasPDF") or "").upper() == "Y" else "",
            "source_quality": "high",
        }

    def search(
        self,
        query: str,
        *,
        limit: int,
        sort: str = "relevance",
        domain: str = "unknown",
    ) -> list[dict[str, Any]]:
        params = {
            "query": query,
            "pageSize": min(max(limit, 1), 25),
            "format": "json",
            "resultType": "core",
        }
        response = self.session.get(self.BASE_URL, params=params, timeout=20)
        if response.status_code != 200:
            return []
        payload = response.json()
        results = payload.get("resultList", {}).get("result", [])
        return [self.normalize_result(result) for result in results if isinstance(result, dict)]

    def fetch_core_record(
        self,
        *,
        pmcid: str = "",
        pmid: str = "",
        doi: str = "",
    ) -> dict[str, Any]:
        query_parts = []
        if pmcid:
            query_parts.append(f"PMCID:{pmcid}")
        elif pmid:
            query_parts.append(f"EXT_ID:{pmid}")
            query_parts.append("SRC:MED")
        elif doi:
            query_parts.append(f'DOI:"{normalize_doi(doi)}"')
        else:
            return {}
        response = self.session.get(
            self.BASE_URL,
            params={
                "query": " AND ".join(query_parts),
                "pageSize": 1,
                "format": "json",
                "resultType": "core",
            },
            timeout=20,
        )
        if response.status_code != 200:
            return {}
        payload = response.json()
        results = payload.get("resultList", {}).get("result", [])
        if not results:
            return {}
        return self.normalize_result(results[0])

    def fetch_fulltext_xml(self, pmcid: str) -> str:
        normalized_pmcid = str(pmcid or "").strip()
        if not normalized_pmcid:
            return ""
        response = requests.get(
            f"https://www.ebi.ac.uk/europepmc/webservices/rest/{normalized_pmcid}/fullTextXML",
            headers={"Accept": "application/xml, text/xml;q=0.9, */*;q=0.1"},
            timeout=20,
        )
        if response.status_code != 200:
            return ""
        return response.text


class DuckDuckGoConnector(BasePaperConnector):
    source_name = SOURCE_DUCKDUCKGO

    def search(
        self,
        query: str,
        *,
        limit: int,
        sort: str = "relevance",
        domain: str = "unknown",
    ) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        max_retries = LiteratureSearchConfig.DUCKDUCKGO_MAX_RETRIES
        for attempt in range(max_retries):
            try:
                from ddgs import DDGS

                ddgs = DDGS(timeout=LiteratureSearchConfig.DUCKDUCKGO_TIMEOUT)
                for item in ddgs.text(query, max_results=limit) or []:
                    href = str(item.get("href") or "")
                    body = str(item.get("body") or "")
                    results.append(
                        {
                            "source": SOURCE_DUCKDUCKGO,
                            "id": href,
                            "doi": normalize_doi(href),
                            "title": str(item.get("title") or ""),
                            "abstract": body,
                            "year": None,
                            "url": href,
                            "citation_count": 0,
                            "authors": [],
                            "venue": "",
                            "journal": "",
                            "concepts": [],
                            "open_access_pdf": href if href.lower().endswith(".pdf") else "",
                            "description": body[:200],
                            "arxiv_id": extract_arxiv_id(href),
                            "source_quality": "low",
                        }
                    )
                return results
            except ImportError:
                return results
            except Exception:
                if attempt + 1 >= max_retries:
                    return results
        return results


def build_default_paper_connectors(
    source_execution_locks: Optional[dict[str, threading.Lock]] = None,
) -> dict[str, BasePaperConnector]:
    return {
        SOURCE_OPENALEX: OpenAlexConnector(),
        SOURCE_ARXIV: ArxivConnector(source_execution_locks=source_execution_locks),
        SOURCE_CROSSREF: CrossrefConnector(),
        SOURCE_EUROPE_PMC: EuropePMCConnector(),
        SOURCE_DUCKDUCKGO: DuckDuckGoConnector(),
    }
