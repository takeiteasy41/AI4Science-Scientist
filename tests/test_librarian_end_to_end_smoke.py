import io
from contextlib import redirect_stdout

import requests

from agents.librarian import LibrarianAgent
from agents.domain_keywords import DomainKeywordFilter
from agents.literature_connectors import (
    SOURCE_ARXIV,
    SOURCE_CROSSREF,
    SOURCE_DUCKDUCKGO,
    SOURCE_EUROPE_PMC,
    SOURCE_OPENALEX,
)


class _HistoryStub:
    def __init__(self):
        self.saved = []

    def check_duplicate(self, paper):
        return False, None

    def add_to_history(self, paper, topic, extraction=None):
        self.saved.append((paper, topic, extraction))


class _RateLimiterStub:
    def is_circuit_open(self, source):
        return False

    def wait_if_needed(self, source):
        return None

    def record_success(self, source):
        return None

    def record_failure(self, source):
        return None


class _CitationExpanderStub:
    def __init__(self, expanded_results=None):
        self.expanded_results = list(expanded_results or [])
        self.calls = []

    def expand_papers(self, papers, citations_per_paper, references_per_paper):
        self.calls.append((papers, citations_per_paper, references_per_paper))
        return list(self.expanded_results)


class _ConnectorStub:
    def __init__(self, source_name, results=None, enabled=True):
        self.source_name = source_name
        self.results = list(results or [])
        self.enabled = enabled
        self.calls = []

    def is_enabled_for(self, *, search_mode, domain):
        return self.enabled

    def search(self, query, *, limit, sort="relevance", domain="unknown"):
        self.calls.append(("search", query, domain, limit, sort))
        return list(self.results)


class _QueryAwareConnectorStub(_ConnectorStub):
    def __init__(self, source_name, query_results=None, enabled=True):
        super().__init__(source_name, results=[], enabled=enabled)
        self.query_results = {
            str(query): list(results or [])
            for query, results in (query_results or {}).items()
        }

    def search(self, query, *, limit, sort="relevance", domain="unknown"):
        self.calls.append(("search", query, domain, limit, sort))
        return list(self.query_results.get(str(query), []))


class _OpenAlexRepairStub(_ConnectorStub):
    def __init__(self, results=None, enabled=True):
        super().__init__(SOURCE_OPENALEX, results=results, enabled=enabled)

    def fetch_by_doi(self, doi):
        self.calls.append(("fetch_by_doi", doi))
        if doi == "10.1000/sparse":
            return {
                "source": SOURCE_OPENALEX,
                "title": "Sparse Paper",
                "abstract": "Recovered abstract from OpenAlex",
                "pmid": "12345",
                "journal": "Recovered Journal",
            }
        return {}

    def fetch_by_title(self, title, year=None):
        self.calls.append(("fetch_by_title", title, year))
        return {}


class _TimeoutOpenAlexRepairStub(_OpenAlexRepairStub):
    def fetch_by_title(self, title, year=None):
        self.calls.append(("fetch_by_title", title, year))
        raise requests.exceptions.ReadTimeout("OpenAlex title lookup timed out")


class _CrossrefRepairStub(_ConnectorStub):
    def __init__(self, results=None, enabled=True):
        super().__init__(SOURCE_CROSSREF, results=results, enabled=enabled)

    def fetch_by_doi(self, doi):
        self.calls.append(("fetch_by_doi", doi))
        if doi == "10.1000/sparse":
            return {
                "source": SOURCE_CROSSREF,
                "title": "Sparse Paper",
                "year": 2024,
                "doi": "10.1000/sparse",
            }
        return {}

    def fetch_by_title(self, title, year=None):
        self.calls.append(("fetch_by_title", title, year))
        return {}


class _EuropePMCRepairStub(_ConnectorStub):
    def __init__(self, results=None, enabled=True):
        super().__init__(SOURCE_EUROPE_PMC, results=results, enabled=enabled)

    def fetch_core_record(self, **kwargs):
        self.calls.append(("fetch_core_record", kwargs))
        if kwargs.get("doi") == "10.1000/sparse":
            return {
                "source": SOURCE_EUROPE_PMC,
                "title": "Sparse Paper",
                "pmcid": "PMC999",
            }
        return {}


def _build_smoke_agent(connectors, domain):
    agent = LibrarianAgent()
    agent.USE_PARALLEL_MODE = False
    agent.current_domain = domain
    agent.paper_connectors = connectors
    agent.history = _HistoryStub()
    agent.rate_limiter = _RateLimiterStub()
    agent._generate_multi_strategy_queries = lambda topic: [topic]
    agent._extract_batch = lambda papers: agent._fallback_extract(papers)
    agent._filter_by_relevance = lambda topic, extractions, min_relevance_score=0.3: extractions
    agent._two_stage_summarize = (
        lambda topic, extractions: (
            "summary",
            {
                "topic": topic,
                "total_papers": len(extractions),
                "detailed_extractions": extractions,
                "summary": "summary",
            },
        )
    )
    return agent


def test_search_candidate_selection_prefers_relevant_complete_papers_and_rejects_obvious_non_papers():
    agent = LibrarianAgent()
    agent.current_domain = "protein_structure"
    agent.domain_filter = None

    candidates = [
        {
            "title": "Protein structure prediction - Wikipedia",
            "abstract": "Wikipedia article about protein structure prediction",
            "url": "https://en.wikipedia.org/wiki/Protein_structure_prediction",
            "hybrid_score": 9.0,
            "citation_count": 500,
            "year": 2024,
        },
        {
            "title": "Multi-state protein structure prediction with calibrated ensembles",
            "abstract": "Protein structure prediction with explicit multi-state ensemble modeling.",
            "url": "https://doi.org/10.1000/protein",
            "doi": "10.1000/protein",
            "journal": "Nature Methods",
            "hybrid_score": 6.0,
            "citation_count": 80,
            "year": 2025,
        },
        {
            "title": "Sparse protein note",
            "abstract": "",
            "url": "https://example.com/sparse",
            "hybrid_score": 6.1,
            "citation_count": 0,
            "year": 2018,
        },
    ]

    pre_screened = agent._pre_screen_search_candidates(candidates)
    selected = agent._select_search_candidates_for_extraction(pre_screened, top_k=2)

    selected_titles = [item["title"] for item in selected]
    assert "Protein structure prediction - Wikipedia" not in selected_titles
    assert selected_titles[0] == "Multi-state protein structure prediction with calibrated ensembles"


def test_search_candidate_selection_now_prioritizes_topic_centrality_and_source_quality():
    agent = LibrarianAgent()

    candidates = [
        {
            "title": "Protein structure prediction with calibrated ensembles",
            "source": SOURCE_OPENALEX,
            "source_quality": "high",
            "retrieval_query_index": 1,
            "retrieval_query_text": "protein structure prediction",
            "pre_extraction_relevance_score": 13.5,
            "semantic_similarity": 0.62,
            "domain_keyword_score": 6.0,
            "hybrid_score": 4.8,
            "citation_count": 18,
            "year": 2025,
            "abstract": "Directly about protein structure prediction.",
            "journal": "Nature Methods",
        },
        {
            "title": "General biomedical retrieval memory",
            "source": SOURCE_CROSSREF,
            "source_quality": "medium",
            "retrieval_query_index": 1,
            "retrieval_query_text": "protein structure prediction",
            "pre_extraction_relevance_score": 4.0,
            "semantic_similarity": 0.05,
            "domain_keyword_score": 3.0,
            "hybrid_score": 9.4,
            "citation_count": 320,
            "year": 2025,
            "abstract": "Metadata-rich general retrieval system for biomedical repositories.",
            "doi": "10.1000/noisy",
            "journal": "General Systems",
        },
    ]

    selected = agent._select_search_candidates_for_extraction(candidates, top_k=1)

    assert [paper["title"] for paper in selected] == [
        "Protein structure prediction with calibrated ensembles"
    ]


def test_search_candidate_selection_applies_soft_query_cap_when_alternatives_exist():
    agent = LibrarianAgent()

    candidates = [
        {
            "title": "Q1 paper A",
            "source": SOURCE_OPENALEX,
            "source_quality": "high",
            "retrieval_query_index": 1,
            "retrieval_query_text": "query one",
            "pre_extraction_relevance_score": 12.0,
            "semantic_similarity": 0.45,
            "domain_keyword_score": 5.0,
            "hybrid_score": 8.0,
            "citation_count": 50,
            "year": 2025,
            "abstract": "protein structure",
        },
        {
            "title": "Q1 paper B",
            "source": SOURCE_OPENALEX,
            "source_quality": "high",
            "retrieval_query_index": 1,
            "retrieval_query_text": "query one",
            "pre_extraction_relevance_score": 11.8,
            "semantic_similarity": 0.44,
            "domain_keyword_score": 5.0,
            "hybrid_score": 7.9,
            "citation_count": 48,
            "year": 2025,
            "abstract": "protein structure",
        },
        {
            "title": "Q1 paper C",
            "source": SOURCE_OPENALEX,
            "source_quality": "high",
            "retrieval_query_index": 1,
            "retrieval_query_text": "query one",
            "pre_extraction_relevance_score": 11.6,
            "semantic_similarity": 0.43,
            "domain_keyword_score": 5.0,
            "hybrid_score": 7.8,
            "citation_count": 46,
            "year": 2025,
            "abstract": "protein structure",
        },
        {
            "title": "Q1 paper D",
            "source": SOURCE_OPENALEX,
            "source_quality": "high",
            "retrieval_query_index": 1,
            "retrieval_query_text": "query one",
            "pre_extraction_relevance_score": 11.4,
            "semantic_similarity": 0.42,
            "domain_keyword_score": 5.0,
            "hybrid_score": 7.7,
            "citation_count": 44,
            "year": 2025,
            "abstract": "protein structure",
        },
        {
            "title": "Q2 paper",
            "source": SOURCE_OPENALEX,
            "source_quality": "high",
            "retrieval_query_index": 2,
            "retrieval_query_text": "query two",
            "pre_extraction_relevance_score": 10.5,
            "semantic_similarity": 0.40,
            "domain_keyword_score": 4.8,
            "hybrid_score": 7.4,
            "citation_count": 40,
            "year": 2025,
            "abstract": "protein structure",
        },
        {
            "title": "Q3 paper",
            "source": SOURCE_OPENALEX,
            "source_quality": "high",
            "retrieval_query_index": 3,
            "retrieval_query_text": "query three",
            "pre_extraction_relevance_score": 10.4,
            "semantic_similarity": 0.39,
            "domain_keyword_score": 4.8,
            "hybrid_score": 7.3,
            "citation_count": 38,
            "year": 2025,
            "abstract": "protein structure",
        },
    ]

    selected = agent._select_search_candidates_for_extraction(candidates, top_k=4)

    selected_titles = [paper["title"] for paper in selected]
    assert "Q2 paper" in selected_titles
    assert "Q3 paper" in selected_titles
    assert sum(1 for paper in selected if paper["retrieval_query_index"] == 1) == 2


def test_search_candidate_selection_bounds_low_quality_sources_when_higher_quality_alternatives_exist():
    agent = LibrarianAgent()

    candidates = [
        {
            "title": "High source paper A",
            "source": SOURCE_OPENALEX,
            "source_quality": "high",
            "retrieval_query_index": 1,
            "retrieval_query_text": "query one",
            "pre_extraction_relevance_score": 9.6,
            "semantic_similarity": 0.36,
            "domain_keyword_score": 4.6,
            "hybrid_score": 6.4,
            "citation_count": 20,
            "year": 2025,
            "abstract": "protein structure",
        },
        {
            "title": "High source paper B",
            "source": SOURCE_OPENALEX,
            "source_quality": "high",
            "retrieval_query_index": 2,
            "retrieval_query_text": "query two",
            "pre_extraction_relevance_score": 9.4,
            "semantic_similarity": 0.35,
            "domain_keyword_score": 4.6,
            "hybrid_score": 6.3,
            "citation_count": 19,
            "year": 2025,
            "abstract": "protein structure",
        },
        {
            "title": "High source paper C",
            "source": SOURCE_OPENALEX,
            "source_quality": "high",
            "retrieval_query_index": 3,
            "retrieval_query_text": "query three",
            "pre_extraction_relevance_score": 9.2,
            "semantic_similarity": 0.34,
            "domain_keyword_score": 4.5,
            "hybrid_score": 6.2,
            "citation_count": 18,
            "year": 2025,
            "abstract": "protein structure",
        },
        {
            "title": "Low source paper A",
            "source": SOURCE_DUCKDUCKGO,
            "source_quality": "low",
            "retrieval_query_index": 4,
            "retrieval_query_text": "query four",
            "pre_extraction_relevance_score": 10.8,
            "semantic_similarity": 0.30,
            "domain_keyword_score": 4.3,
            "hybrid_score": 8.8,
            "citation_count": 0,
            "year": 2025,
            "abstract": "protein structure",
        },
        {
            "title": "Low source paper B",
            "source": SOURCE_DUCKDUCKGO,
            "source_quality": "low",
            "retrieval_query_index": 5,
            "retrieval_query_text": "query five",
            "pre_extraction_relevance_score": 10.7,
            "semantic_similarity": 0.29,
            "domain_keyword_score": 4.3,
            "hybrid_score": 8.7,
            "citation_count": 0,
            "year": 2025,
            "abstract": "protein structure",
        },
        {
            "title": "Low source paper C",
            "source": SOURCE_DUCKDUCKGO,
            "source_quality": "low",
            "retrieval_query_index": 6,
            "retrieval_query_text": "query six",
            "pre_extraction_relevance_score": 10.6,
            "semantic_similarity": 0.28,
            "domain_keyword_score": 4.2,
            "hybrid_score": 8.6,
            "citation_count": 0,
            "year": 2025,
            "abstract": "protein structure",
        },
    ]

    selected = agent._select_search_candidates_for_extraction(candidates, top_k=4)

    assert len(selected) == 4
    assert sum(1 for paper in selected if paper["source"] == SOURCE_DUCKDUCKGO) == 1


def test_pre_extraction_relevance_gate_filters_cross_domain_noise_before_top_k_selection():
    agent = LibrarianAgent()
    agent.current_domain = "protein_structure"
    agent.domain_filter = DomainKeywordFilter("protein_structure")

    papers = [
        {
            "source": SOURCE_OPENALEX,
            "title": "Protein structure prediction with calibrated ensembles",
            "abstract": "Protein structure prediction benchmarked on apo holo conformations.",
            "concepts": ["Protein Structure", "Conformation"],
            "hybrid_score": 5.0,
            "citation_count": 10,
            "year": 2025,
        },
        {
            "source": SOURCE_CROSSREF,
            "title": "General retrieval memory for biomedical repositories",
            "abstract": "Broad retrieval infrastructure for biology corpora and medical records.",
            "concepts": ["Biomedical Retrieval"],
            "hybrid_score": 9.0,
            "citation_count": 200,
            "year": 2025,
        },
    ]

    kept = agent._apply_pre_extraction_relevance_gate(
        "protein structure prediction",
        papers,
    )

    assert [paper["title"] for paper in kept] == [
        "Protein structure prediction with calibrated ensembles"
    ]
    assert kept[0]["semantic_similarity"] > 0
    assert kept[0]["domain_keyword_score"] >= 4.5


def test_search_and_verify_extended_smoke_attaches_pre_cap_candidate_observability_report():
    connectors = {
        SOURCE_OPENALEX: _QueryAwareConnectorStub(
            SOURCE_OPENALEX,
            query_results={
                "protein folding ensembles": [
                    {
                        "source": SOURCE_OPENALEX,
                        "id": "W-protein-1",
                        "title": "Protein folding ensembles with calibrated state decoding",
                        "abstract": "Protein structure prediction with explicit ensemble states.",
                        "year": 2025,
                        "url": "https://openalex.org/W-protein-1",
                        "citation_count": 30,
                        "journal": "Nature Methods",
                    }
                ],
                "broad retrieval systems": [
                    {
                        "source": SOURCE_OPENALEX,
                        "id": "W-broad-1",
                        "title": "Retrieval systems for biological sequence archives",
                        "abstract": "Broad retrieval benchmark for biology corpora.",
                        "year": 2024,
                        "url": "https://openalex.org/W-broad-1",
                        "citation_count": 12,
                        "journal": "Bioinformatics",
                    }
                ],
            },
        ),
        SOURCE_ARXIV: _ConnectorStub(SOURCE_ARXIV, results=[]),
        SOURCE_CROSSREF: _QueryAwareConnectorStub(
            SOURCE_CROSSREF,
            query_results={
                "broad retrieval systems": [
                    {
                        "source": SOURCE_CROSSREF,
                        "id": "10.1000/noisy-1",
                        "title": "General retrieval memory for biomedical records",
                        "abstract": "Generic retrieval over biomedical records.",
                        "year": 2025,
                        "url": "https://doi.org/10.1000/noisy-1",
                        "citation_count": 110,
                        "journal": "General Systems",
                    }
                ]
            },
        ),
        SOURCE_EUROPE_PMC: _ConnectorStub(SOURCE_EUROPE_PMC, results=[]),
        SOURCE_DUCKDUCKGO: _ConnectorStub(SOURCE_DUCKDUCKGO, results=[]),
    }
    agent = _build_smoke_agent(connectors, domain="protein_structure")

    summary, knowledge_base = agent.search_and_verify_extended(
        topic="protein structure prediction",
        min_papers=1,
        max_papers=2,
        batch_size=2,
        use_domain_filter=False,
        use_citation_expansion=False,
        search_queries=["protein folding ensembles", "broad retrieval systems"],
        search_mode="literature",
    )

    assert summary == "summary"
    observability = knowledge_base["retrieval_observability"]
    assert observability["used_parallel"] is False
    assert observability["global"]["selected_for_extraction"] == 1
    assert observability["global"]["after_pre_relevance_gate"] == 1
    assert observability["global"]["pre_relevance_removed"] == 2
    assert observability["global"]["retrieved_by_source"][SOURCE_OPENALEX] == 2
    assert observability["global"]["retrieved_by_source"][SOURCE_CROSSREF] == 1
    assert observability["global"]["selected_by_query"]["protein folding ensembles"] == 1

    per_query = observability["per_query"]
    assert len(per_query) == 2
    assert per_query[0]["query"] == "protein folding ensembles"
    assert per_query[0]["unique_kept"] == 1
    assert per_query[0]["selected_for_extraction"] == 1
    assert per_query[0]["retrieved_by_source"][SOURCE_OPENALEX] == 1
    assert per_query[1]["query"] == "broad retrieval systems"
    assert per_query[1]["unique_kept"] == 2
    assert per_query[1]["selected_for_extraction"] == 0
    assert per_query[1]["retrieved_by_source"][SOURCE_OPENALEX] == 1
    assert per_query[1]["retrieved_by_source"][SOURCE_CROSSREF] == 1


def test_rerank_by_relevance_prefers_more_recent_papers_when_scores_are_equal():
    agent = LibrarianAgent()

    extractions = [
        {"title": "Older relevant paper", "relevance_score": 8.0, "citations": 50, "year": 2021},
        {"title": "Newer relevant paper", "relevance_score": 8.0, "citations": 50, "year": 2025},
    ]

    ranked = agent._rerank_by_relevance("protein structure prediction", extractions)

    assert ranked[0]["title"] == "Newer relevant paper"


def test_filter_by_relevance_rejects_cross_domain_noise_with_semantic_and_domain_signals():
    agent = LibrarianAgent()
    agent.current_domain = "protein_structure"
    agent.domain_filter = DomainKeywordFilter("protein_structure")
    agent._literature_llm_chat = lambda **kwargs: """
    [
      {"index": 0, "score": 8.5, "keep": true, "cross_domain_noise": false, "reason": "Directly about protein structure prediction."},
      {"index": 1, "score": 6.0, "keep": true, "cross_domain_noise": true, "reason": "Cross-domain neuroscience paper using generic retrieval language."}
    ]
    """

    extractions = [
        {
            "title": "Multi-state protein structure prediction with calibrated ensembles",
            "core_problem": "Predicting multiple protein conformations from sequence.",
            "research_gap": "Existing methods collapse to one state.",
            "proposed_method": "A protein structure ensemble decoder.",
            "key_innovation": "Two-state protein-specific output head.",
            "abstract": "Protein structure prediction benchmarked on apo holo conformations.",
            "concepts": ["Protein Structure", "Conformation"],
        },
        {
            "title": "Retrieval memory for whole-brain fMRI dynamics",
            "core_problem": "Decoding brain activity over time.",
            "research_gap": "Current fMRI decoders miss temporal memory.",
            "proposed_method": "A retrieval memory module for neural time series.",
            "key_innovation": "Dynamic brain-state selection.",
            "abstract": "fMRI trajectory decoding with retrieval memory and state ranking.",
            "concepts": ["fMRI", "Brain Imaging"],
        },
    ]

    filtered = agent._filter_by_relevance("protein structure prediction", extractions)

    assert len(filtered) == 1
    assert filtered[0]["title"] == "Multi-state protein structure prediction with calibrated ensembles"
    assert filtered[0]["semantic_similarity"] > 0
    assert filtered[0]["domain_keyword_score"] >= 5.0


def test_filter_by_relevance_treats_cross_domain_noise_as_hard_reject_even_when_auto_keep_would_apply():
    agent = LibrarianAgent()
    agent.current_domain = "protein_structure"
    agent.domain_filter = DomainKeywordFilter("protein_structure")
    agent._literature_llm_chat = lambda **kwargs: """
    [
      {"index": 0, "score": 8.8, "keep": true, "cross_domain_noise": false, "reason": "Protein structure paper."},
      {"index": 1, "score": 8.7, "keep": true, "cross_domain_noise": true, "reason": "Cross-domain paper reusing protein structure terminology."}
    ]
    """

    extractions = [
        {
            "title": "Protein structure prediction with calibrated two-state decoders",
            "core_problem": "Predicting multiple protein conformations from sequence.",
            "research_gap": "Existing protein structure methods collapse to one state.",
            "proposed_method": "A protein structure ensemble decoder.",
            "key_innovation": "Two-state protein-specific output head.",
            "abstract": "Protein structure prediction benchmarked on apo holo conformations.",
            "concepts": ["Protein Structure", "Conformation"],
        },
        {
            "title": "Brain protein structure memory for fMRI state decoding",
            "core_problem": "Decoding brain activity over time.",
            "research_gap": "Current fMRI decoders miss memory for state transitions in protein-inspired settings.",
            "proposed_method": "A retrieval memory module for neural time series with protein structure priors.",
            "key_innovation": "Protein structure token reuse for fMRI state selection.",
            "abstract": "Protein structure memory, conformational state ranking, and sequence-style retrieval for whole-brain fMRI decoding.",
            "concepts": ["Protein Structure", "Brain Imaging", "Conformation"],
        },
    ]

    filtered = agent._filter_by_relevance("protein structure prediction", extractions)

    assert len(filtered) == 1
    assert filtered[0]["title"] == "Protein structure prediction with calibrated two-state decoders"


def test_parallel_search_pre_extraction_relevance_gate_blocks_broad_query_noise_before_extraction_cap():
    agent = LibrarianAgent()
    agent.current_domain = "protein_structure"
    agent.domain_filter = DomainKeywordFilter("protein_structure")
    agent.MAX_PARALLEL_WORKERS = 2
    agent.rate_limiter = _RateLimiterStub()
    agent.history = _HistoryStub()
    agent.paper_connectors = {
        SOURCE_OPENALEX: _QueryAwareConnectorStub(
            SOURCE_OPENALEX,
            query_results={
                "protein structure prediction": [
                    {
                        "source": SOURCE_OPENALEX,
                        "id": "W-strong-1",
                        "title": "Protein structure prediction with calibrated ensembles",
                        "abstract": "Directly about protein structure prediction.",
                        "year": 2025,
                        "url": "https://openalex.org/W-strong-1",
                        "citation_count": 8,
                        "journal": "Nature Methods",
                        "hybrid_score": 5.5,
                    }
                ]
            },
        ),
        SOURCE_ARXIV: _ConnectorStub(SOURCE_ARXIV, results=[]),
        SOURCE_CROSSREF: _QueryAwareConnectorStub(
            SOURCE_CROSSREF,
            query_results={
                "broad retrieval systems": [
                    {
                        "source": SOURCE_CROSSREF,
                        "id": "10.1000/broad-1",
                        "title": "General retrieval memory for biomedical repositories",
                        "abstract": "Broad retrieval infrastructure for biology corpora.",
                        "year": 2025,
                        "url": "https://doi.org/10.1000/broad-1",
                        "citation_count": 220,
                        "journal": "General Systems",
                        "hybrid_score": 8.0,
                    },
                    {
                        "source": SOURCE_CROSSREF,
                        "id": "10.1000/broad-2",
                        "title": "Scalable archive retrieval for omics databases",
                        "abstract": "Metadata-rich retrieval for large omics repositories.",
                        "year": 2025,
                        "url": "https://doi.org/10.1000/broad-2",
                        "citation_count": 180,
                        "journal": "General Systems",
                        "hybrid_score": 7.8,
                    },
                ]
            },
        ),
        SOURCE_EUROPE_PMC: _ConnectorStub(SOURCE_EUROPE_PMC, results=[]),
        SOURCE_DUCKDUCKGO: _ConnectorStub(SOURCE_DUCKDUCKGO, results=[]),
    }

    selected = agent._parallel_search(
        topic="protein structure prediction",
        min_papers=1,
        max_papers=2,
        search_queries=["protein structure prediction", "broad retrieval systems"],
        search_mode="literature",
    )

    selected_titles = [paper["title"] for paper in selected]
    assert selected_titles == [
        "Protein structure prediction with calibrated ensembles",
    ]

    observability = agent.last_candidate_pressure_report
    assert observability["used_parallel"] is True
    assert observability["global"]["after_pre_relevance_gate"] == 1
    assert observability["global"]["pre_relevance_removed"] == 2
    assert observability["global"]["selected_for_extraction"] == 1
    assert observability["global"]["selected_by_source"][SOURCE_OPENALEX] == 1

    per_query = observability["per_query"]
    assert len(per_query) == 2
    assert per_query[0]["query"] == "protein structure prediction"
    assert per_query[0]["unique_kept"] == 1
    assert per_query[1]["query"] == "broad retrieval systems"
    assert per_query[1]["unique_kept"] == 2
    assert per_query[1]["retrieved_by_source"][SOURCE_CROSSREF] == 2


def test_search_and_verify_extended_smoke_repairs_sparse_metadata_and_uses_europe_pmc_for_protein():
    connectors = {
        SOURCE_OPENALEX: _OpenAlexRepairStub(
            results=[
                {
                    "source": SOURCE_OPENALEX,
                    "id": "W-open",
                    "title": "Dense OpenAlex Paper",
                    "abstract": "Well formed abstract",
                    "year": 2025,
                    "url": "https://openalex.org/W-open",
                    "citation_count": 50,
                    "journal": "OpenAlex Journal",
                }
            ]
        ),
        SOURCE_ARXIV: _ConnectorStub(
            SOURCE_ARXIV,
            results=[
                {
                    "source": SOURCE_ARXIV,
                    "id": "arxiv-sparse",
                    "title": "Sparse Paper",
                    "abstract": "",
                    "year": None,
                    "url": "https://arxiv.org/abs/2401.00001",
                    "citation_count": 0,
                    "doi": "10.1000/sparse",
                    "journal": "",
                }
            ],
        ),
        SOURCE_CROSSREF: _CrossrefRepairStub(results=[]),
        SOURCE_EUROPE_PMC: _EuropePMCRepairStub(results=[]),
        SOURCE_DUCKDUCKGO: _ConnectorStub(SOURCE_DUCKDUCKGO, results=[]),
    }
    agent = _build_smoke_agent(connectors, domain="protein_structure")

    summary, knowledge_base = agent.search_and_verify_extended(
        topic="protein structure prediction",
        min_papers=1,
        max_papers=5,
        batch_size=5,
        use_domain_filter=False,
        use_citation_expansion=False,
        search_queries=["protein structure prediction"],
        search_mode="literature",
    )

    assert summary == "summary"
    assert knowledge_base["total_papers"] == 2
    titles = [item["title"] for item in knowledge_base["detailed_extractions"]]
    assert "Sparse Paper" in titles
    sparse = next(item for item in knowledge_base["detailed_extractions"] if item["title"] == "Sparse Paper")
    assert sparse["year"] == 2024
    assert sparse["abstract"] == "Recovered abstract from OpenAlex"
    assert sparse["source"] == SOURCE_ARXIV
    assert any(call[0] == "search" for call in connectors[SOURCE_EUROPE_PMC].calls)
    assert any(call[0] == "fetch_core_record" for call in connectors[SOURCE_EUROPE_PMC].calls)


def test_search_and_verify_extended_smoke_keeps_europe_pmc_off_for_climate():
    connectors = {
        SOURCE_OPENALEX: _OpenAlexRepairStub(
            results=[
                {
                    "source": SOURCE_OPENALEX,
                    "id": "W-climate",
                    "title": "Climate Transformer Paper",
                    "abstract": "Weather forecasting with transformers",
                    "year": 2025,
                    "url": "https://openalex.org/W-climate",
                    "citation_count": 10,
                    "journal": "Climate Journal",
                }
            ]
        ),
        SOURCE_ARXIV: _ConnectorStub(SOURCE_ARXIV, results=[]),
        SOURCE_CROSSREF: _CrossrefRepairStub(results=[]),
        SOURCE_EUROPE_PMC: _EuropePMCRepairStub(results=[], enabled=False),
        SOURCE_DUCKDUCKGO: _ConnectorStub(SOURCE_DUCKDUCKGO, results=[]),
    }
    agent = _build_smoke_agent(connectors, domain="climate_modeling")

    summary, knowledge_base = agent.search_and_verify_extended(
        topic="weather forecasting transformer",
        min_papers=1,
        max_papers=5,
        batch_size=5,
        use_domain_filter=False,
        use_citation_expansion=False,
        search_queries=["weather forecasting transformer"],
        search_mode="literature",
    )

    assert summary == "summary"
    assert knowledge_base["total_papers"] == 1
    assert knowledge_base["detailed_extractions"][0]["title"] == "Climate Transformer Paper"
    assert connectors[SOURCE_EUROPE_PMC].calls == []


def test_search_and_verify_extended_smoke_infers_mrna_lnp_and_enables_europe_pmc():
    connectors = {
        SOURCE_OPENALEX: _OpenAlexRepairStub(
            results=[
                {
                    "source": SOURCE_OPENALEX,
                    "id": "W-mrna",
                    "title": "mRNA lipid nanoparticle delivery optimization",
                    "abstract": "Ionizable lipid formulation improves mRNA delivery and transfection.",
                    "year": 2025,
                    "url": "https://openalex.org/W-mrna",
                    "citation_count": 8,
                    "journal": "RNA Delivery Journal",
                }
            ]
        ),
        SOURCE_ARXIV: _ConnectorStub(SOURCE_ARXIV, results=[]),
        SOURCE_CROSSREF: _CrossrefRepairStub(results=[]),
        SOURCE_EUROPE_PMC: _EuropePMCRepairStub(
            results=[
                {
                    "source": SOURCE_EUROPE_PMC,
                    "id": "PMC-mrna",
                    "title": "mRNA LNP vaccine delivery study",
                    "abstract": "Lipid nanoparticle encapsulation supports vaccine delivery.",
                    "year": 2024,
                    "url": "https://europepmc.org/article/PMC/PMC-mrna",
                    "citation_count": 5,
                    "journal": "Europe PMC Journal",
                }
            ],
            enabled=True,
        ),
        SOURCE_DUCKDUCKGO: _ConnectorStub(SOURCE_DUCKDUCKGO, results=[]),
    }
    agent = _build_smoke_agent(connectors, domain="unknown")

    summary, knowledge_base = agent.search_and_verify_extended(
        topic="mRNA lipid nanoparticle delivery optimization",
        min_papers=1,
        max_papers=5,
        batch_size=5,
        use_domain_filter=True,
        use_citation_expansion=False,
        search_queries=["mRNA lipid nanoparticle delivery optimization"],
        search_mode="literature",
    )

    assert summary == "summary"
    assert agent.current_domain == "mrna_lnp"
    assert agent.domain_filter.domain_key == "mrna_lnp"
    assert knowledge_base["total_papers"] == 2
    assert any(
        call[0] == "search" and call[2] == "mrna_lnp"
        for call in connectors[SOURCE_EUROPE_PMC].calls
    )


def test_search_and_verify_extended_consecutive_calls_do_not_reuse_previous_domain():
    connectors = {
        SOURCE_OPENALEX: _QueryAwareConnectorStub(
            SOURCE_OPENALEX,
            query_results={
                "protein structure prediction": [
                    {
                        "source": SOURCE_OPENALEX,
                        "id": "W-protein",
                        "title": "Protein structure prediction with calibrated ensembles",
                        "abstract": "Protein folding and structure prediction benchmark.",
                        "year": 2025,
                        "url": "https://openalex.org/W-protein",
                    }
                ],
                "mRNA lipid nanoparticle delivery optimization": [
                    {
                        "source": SOURCE_OPENALEX,
                        "id": "W-mrna",
                        "title": "mRNA lipid nanoparticle delivery optimization",
                        "abstract": "Ionizable lipid formulation improves mRNA delivery.",
                        "year": 2025,
                        "url": "https://openalex.org/W-mrna",
                    }
                ],
            },
        ),
        SOURCE_ARXIV: _ConnectorStub(SOURCE_ARXIV, results=[]),
        SOURCE_CROSSREF: _CrossrefRepairStub(results=[]),
        SOURCE_EUROPE_PMC: _EuropePMCRepairStub(results=[], enabled=True),
        SOURCE_DUCKDUCKGO: _ConnectorStub(SOURCE_DUCKDUCKGO, results=[]),
    }
    agent = _build_smoke_agent(connectors, domain="unknown")

    agent.search_and_verify_extended(
        topic="protein structure prediction",
        min_papers=1,
        max_papers=2,
        batch_size=2,
        use_domain_filter=True,
        use_citation_expansion=False,
        search_queries=["protein structure prediction"],
        search_mode="literature",
    )

    assert agent.current_domain == "protein_structure"
    assert agent.domain_filter.domain_key == "protein_structure"

    agent.search_and_verify_extended(
        topic="mRNA lipid nanoparticle delivery optimization",
        min_papers=1,
        max_papers=2,
        batch_size=2,
        use_domain_filter=True,
        use_citation_expansion=False,
        search_queries=["mRNA lipid nanoparticle delivery optimization"],
        search_mode="literature",
    )

    assert agent.current_domain == "mrna_lnp"
    assert agent.domain_filter.domain_key == "mrna_lnp"
    assert any(
        call[0] == "search"
        and call[1] == "mRNA lipid nanoparticle delivery optimization"
        and call[2] == "mrna_lnp"
        for call in connectors[SOURCE_OPENALEX].calls
    )


def test_search_and_verify_extended_preserves_explicit_upstream_domain():
    connectors = {
        SOURCE_OPENALEX: _ConnectorStub(SOURCE_OPENALEX, results=[]),
        SOURCE_ARXIV: _ConnectorStub(SOURCE_ARXIV, results=[]),
        SOURCE_CROSSREF: _CrossrefRepairStub(results=[]),
        SOURCE_EUROPE_PMC: _EuropePMCRepairStub(results=[], enabled=True),
        SOURCE_DUCKDUCKGO: _ConnectorStub(SOURCE_DUCKDUCKGO, results=[]),
    }
    agent = _build_smoke_agent(connectors, domain="protein_structure")

    agent.search_and_verify_extended(
        topic="protein structure prediction",
        min_papers=1,
        max_papers=2,
        use_domain_filter=True,
        search_queries=["protein structure prediction"],
        domain_key="catalysis",
    )

    assert agent.current_domain == "catalysis"
    assert agent.domain_filter.domain_key == "catalysis"


def test_search_and_verify_extended_explicit_unknown_does_not_infer_or_reuse():
    connectors = {
        SOURCE_OPENALEX: _ConnectorStub(SOURCE_OPENALEX, results=[]),
        SOURCE_ARXIV: _ConnectorStub(SOURCE_ARXIV, results=[]),
        SOURCE_CROSSREF: _CrossrefRepairStub(results=[]),
        SOURCE_EUROPE_PMC: _EuropePMCRepairStub(results=[], enabled=True),
        SOURCE_DUCKDUCKGO: _ConnectorStub(SOURCE_DUCKDUCKGO, results=[]),
    }
    agent = _build_smoke_agent(connectors, domain="protein_structure")

    agent.search_and_verify_extended(
        topic="protein structure prediction",
        min_papers=1,
        max_papers=2,
        use_domain_filter=True,
        search_queries=["protein structure prediction"],
        domain_key="unknown",
    )

    assert agent.current_domain == "unknown"
    assert agent.domain_filter is None


def test_direct_search_unknown_topic_clears_previous_mutable_domain_state():
    agent = object.__new__(LibrarianAgent)
    agent.current_domain = "protein_structure"

    agent._configure_domain_state_for_search(
        topic="Improve a generic scientific validation workflow.",
        use_domain_filter=True,
        domain_key=None,
    )

    assert agent.current_domain == "unknown"
    assert agent.domain_filter is None


def test_direct_search_invalid_explicit_domain_fails_closed_without_inference():
    agent = object.__new__(LibrarianAgent)
    agent.current_domain = "protein_structure"

    agent._configure_domain_state_for_search(
        topic="Design catalysts with active-site selectivity.",
        use_domain_filter=True,
        domain_key="not_a_registered_domain",
    )

    assert agent.current_domain == "unknown"
    assert agent.domain_filter is None


def test_search_and_verify_extended_clears_domain_filter_when_disabled_after_reuse():
    connectors = {
        SOURCE_OPENALEX: _QueryAwareConnectorStub(
            SOURCE_OPENALEX,
            query_results={
                "protein structure prediction": [
                    {
                        "source": SOURCE_OPENALEX,
                        "id": "W-protein",
                        "title": "Protein structure prediction with calibrated ensembles",
                        "abstract": "Protein folding and structure prediction benchmark.",
                        "year": 2025,
                        "url": "https://openalex.org/W-protein",
                    }
                ],
                "weather forecasting transformer": [
                    {
                        "source": SOURCE_OPENALEX,
                        "id": "W-climate",
                        "title": "Weather forecasting transformer",
                        "abstract": "Climate model and atmospheric forecast benchmark.",
                        "year": 2025,
                        "url": "https://openalex.org/W-climate",
                    }
                ],
            },
        ),
        SOURCE_ARXIV: _ConnectorStub(SOURCE_ARXIV, results=[]),
        SOURCE_CROSSREF: _CrossrefRepairStub(results=[]),
        SOURCE_EUROPE_PMC: _EuropePMCRepairStub(results=[], enabled=True),
        SOURCE_DUCKDUCKGO: _ConnectorStub(SOURCE_DUCKDUCKGO, results=[]),
    }
    agent = _build_smoke_agent(connectors, domain="unknown")

    agent.search_and_verify_extended(
        topic="protein structure prediction",
        min_papers=1,
        max_papers=2,
        batch_size=2,
        use_domain_filter=True,
        use_citation_expansion=False,
        search_queries=["protein structure prediction"],
        search_mode="literature",
    )

    assert agent.domain_filter.domain_key == "protein_structure"

    agent.search_and_verify_extended(
        topic="weather forecasting transformer",
        min_papers=1,
        max_papers=2,
        batch_size=2,
        use_domain_filter=False,
        use_citation_expansion=False,
        search_queries=["weather forecasting transformer"],
        search_mode="literature",
    )

    assert agent.current_domain == "climate_modeling"
    assert agent.domain_filter is None


def test_search_and_verify_extended_smoke_applies_citation_expansion_outputs():
    connectors = {
        SOURCE_OPENALEX: _OpenAlexRepairStub(
            results=[
                {
                    "source": SOURCE_OPENALEX,
                    "id": "W-seed1",
                    "title": "Diffusion Atlas for Protein Folding Landscapes",
                    "abstract": "seed one abstract",
                    "year": 2025,
                    "url": "https://openalex.org/W-seed1",
                    "citation_count": 10,
                    "journal": "Journal One",
                },
                    {
                        "source": SOURCE_OPENALEX,
                        "id": "W-seed2",
                        "title": "Graph Attention Model for Enzyme Conformation Ranking",
                        "abstract": "Protein structure ensemble ranking for enzyme conformational states.",
                        "year": 2025,
                        "url": "https://openalex.org/W-seed2",
                        "citation_count": 9,
                        "journal": "Journal Two",
                    },
                    {
                        "source": SOURCE_OPENALEX,
                        "id": "W-seed3",
                        "title": "Sequence Conditioned Backbone Geometry Predictor",
                        "abstract": "Sequence conditioned protein backbone geometry prediction for structure recovery.",
                        "year": 2025,
                        "url": "https://openalex.org/W-seed3",
                        "citation_count": 8,
                        "journal": "Journal Three",
                    },
                {
                    "source": SOURCE_OPENALEX,
                    "id": "W-seed4",
                    "title": "CryoEM Informed Multistate Structure Reconstruction",
                    "abstract": "seed four abstract",
                    "year": 2025,
                    "url": "https://openalex.org/W-seed4",
                    "citation_count": 7,
                    "journal": "Journal Four",
                },
                    {
                        "source": SOURCE_OPENALEX,
                        "id": "W-seed5",
                        "title": "Hybrid Sampling Strategy for Protein State Discovery",
                        "abstract": "Hybrid sampling for protein state discovery in multistate structure prediction.",
                        "year": 2025,
                        "url": "https://openalex.org/W-seed5",
                        "citation_count": 6,
                        "journal": "Journal Five",
                    },
            ]
        ),
        SOURCE_ARXIV: _ConnectorStub(SOURCE_ARXIV, results=[]),
        SOURCE_CROSSREF: _CrossrefRepairStub(results=[]),
        SOURCE_EUROPE_PMC: _EuropePMCRepairStub(results=[]),
        SOURCE_DUCKDUCKGO: _ConnectorStub(SOURCE_DUCKDUCKGO, results=[]),
    }
    agent = _build_smoke_agent(connectors, domain="protein_structure")
    agent.citation_expander = _CitationExpanderStub(
        expanded_results=[
            {
                "source": SOURCE_OPENALEX,
                "id": "W-expanded",
                "title": "Expanded Paper",
                "abstract": "expanded abstract",
                "year": 2024,
                "url": "https://openalex.org/W-expanded",
                "citation_count": 4,
                "journal": "Expanded Journal",
            }
        ]
    )

    summary, knowledge_base = agent.search_and_verify_extended(
        topic="protein structure prediction",
        min_papers=1,
        max_papers=10,
        batch_size=10,
        use_domain_filter=False,
        use_citation_expansion=True,
        search_queries=["protein structure prediction"],
        search_mode="literature",
    )

    titles = [item["title"] for item in knowledge_base["detailed_extractions"]]
    assert summary == "summary"
    assert "Expanded Paper" in titles
    assert len(agent.citation_expander.calls) == 1
    assert any(saved[0].get("title") == "Expanded Paper" for saved in agent.history.saved)


def test_search_and_verify_extended_smoke_tolerates_gbk_stdout():
    connectors = {
        SOURCE_OPENALEX: _OpenAlexRepairStub(
            results=[
                {
                    "source": SOURCE_OPENALEX,
                    "id": "W-gbk",
                    "title": "GBK Safe Paper",
                    "abstract": "well formed abstract",
                    "year": 2025,
                    "url": "https://openalex.org/W-gbk",
                    "citation_count": 3,
                    "journal": "Encoding Journal",
                }
            ]
        ),
        SOURCE_ARXIV: _ConnectorStub(SOURCE_ARXIV, results=[]),
        SOURCE_CROSSREF: _CrossrefRepairStub(results=[]),
        SOURCE_EUROPE_PMC: _EuropePMCRepairStub(results=[]),
        SOURCE_DUCKDUCKGO: _ConnectorStub(SOURCE_DUCKDUCKGO, results=[]),
    }
    agent = _build_smoke_agent(connectors, domain="protein_structure")

    output_buffer = io.BytesIO()
    gbk_stdout = io.TextIOWrapper(output_buffer, encoding="gbk", errors="strict")

    with redirect_stdout(gbk_stdout):
        summary, knowledge_base = agent.search_and_verify_extended(
            topic="protein structure prediction",
            min_papers=1,
            max_papers=5,
            batch_size=5,
            use_domain_filter=False,
            use_citation_expansion=False,
            search_queries=["protein structure prediction"],
            search_mode="literature",
        )
        gbk_stdout.flush()

    assert summary == "summary"
    assert knowledge_base["total_papers"] == 1


def test_search_and_verify_extended_smoke_hard_filters_non_paper_entries_from_knowledge_base():
    connectors = {
        SOURCE_OPENALEX: _OpenAlexRepairStub(
            results=[
                {
                    "source": SOURCE_OPENALEX,
                    "id": "W-paper",
                    "title": "Highly accurate protein structure prediction with AlphaFold",
                    "abstract": "Protein structure prediction benchmarked on CASP targets.",
                    "year": 2021,
                    "url": "https://openalex.org/W-paper",
                    "citation_count": 100,
                    "journal": "Nature",
                }
            ]
        ),
        SOURCE_ARXIV: _ConnectorStub(SOURCE_ARXIV, results=[]),
        SOURCE_CROSSREF: _CrossrefRepairStub(results=[]),
        SOURCE_EUROPE_PMC: _EuropePMCRepairStub(results=[]),
        SOURCE_DUCKDUCKGO: _ConnectorStub(
            SOURCE_DUCKDUCKGO,
            results=[
                {
                    "source": SOURCE_DUCKDUCKGO,
                    "id": "wiki-entry",
                    "title": "Protein structure prediction - Wikipedia",
                    "abstract": "Wikipedia summary page for protein structure prediction.",
                    "year": None,
                    "url": "https://en.wikipedia.org/wiki/Protein_structure_prediction",
                    "citation_count": 0,
                }
            ],
        ),
    }
    agent = _build_smoke_agent(connectors, domain="protein_structure")

    summary, knowledge_base = agent.search_and_verify_extended(
        topic="protein structure prediction",
        min_papers=1,
        max_papers=5,
        batch_size=5,
        use_domain_filter=False,
        use_citation_expansion=False,
        search_queries=["protein structure prediction"],
        search_mode="literature",
    )

    titles = [item["title"] for item in knowledge_base["detailed_extractions"]]
    assert summary == "summary"
    assert "Highly accurate protein structure prediction with AlphaFold" in titles
    assert "Protein structure prediction - Wikipedia" not in titles


def test_metadata_repair_timeout_is_best_effort_and_does_not_abort_workflow():
    connectors = {
        SOURCE_OPENALEX: _TimeoutOpenAlexRepairStub(
            results=[
                {
                    "source": SOURCE_OPENALEX,
                    "id": "W-timeout",
                    "title": "Timeout-prone sparse paper",
                    "abstract": "",
                    "year": None,
                    "url": "https://openalex.org/W-timeout",
                    "citation_count": 5,
                    "journal": "",
                }
            ]
        ),
        SOURCE_ARXIV: _ConnectorStub(SOURCE_ARXIV, results=[]),
        SOURCE_CROSSREF: _CrossrefRepairStub(results=[]),
        SOURCE_EUROPE_PMC: _EuropePMCRepairStub(results=[]),
        SOURCE_DUCKDUCKGO: _ConnectorStub(SOURCE_DUCKDUCKGO, results=[]),
    }
    agent = _build_smoke_agent(connectors, domain="protein_structure")

    stdout = io.StringIO()
    with redirect_stdout(stdout):
        summary, knowledge_base = agent.search_and_verify_extended(
            topic="protein structure prediction",
            min_papers=1,
            max_papers=5,
            batch_size=5,
            use_domain_filter=False,
            use_citation_expansion=False,
            search_queries=["protein structure prediction"],
            search_mode="literature",
        )

    output = stdout.getvalue()
    assert summary == "summary"
    assert knowledge_base["total_papers"] == 1
    assert "Skipped openalex.fetch_by_title after a transient source error" in output
