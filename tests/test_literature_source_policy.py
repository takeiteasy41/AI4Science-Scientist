from agents.librarian import (
    BENCHMARK_SEARCH_MODE,
    LITERATURE_SEARCH_MODE,
    LibrarianAgent,
    ProactiveDeduplicator,
    _filter_search_results_for_mode,
)
from agents.domain_keywords import get_domain_from_goal
from agents.literature_connectors import (
    SOURCE_ARXIV,
    SOURCE_CROSSREF,
    SOURCE_DUCKDUCKGO,
    SOURCE_EUROPE_PMC,
    SOURCE_OPENALEX,
    EuropePMCConnector,
    OpenAlexConnector,
    CrossrefConnector,
    build_default_paper_connectors,
    reconstruct_openalex_abstract,
)
from agents.semantic_filter import CitationExpander


def _build_agent_stub(domain: str = "unknown"):
    agent = object.__new__(LibrarianAgent)
    agent.current_domain = domain
    agent.paper_connectors = build_default_paper_connectors(source_execution_locks={})
    return agent


def test_literature_mode_source_order_uses_new_policy():
    agent = _build_agent_stub(domain="protein_structure")

    sources = agent._resolve_enabled_sources(
        search_mode=LITERATURE_SEARCH_MODE,
        domain="protein_structure",
    )

    assert sources == [
        SOURCE_OPENALEX,
        SOURCE_ARXIV,
        SOURCE_CROSSREF,
        SOURCE_EUROPE_PMC,
        SOURCE_DUCKDUCKGO,
    ]


def test_benchmark_mode_excludes_duckduckgo_and_keeps_lifescience_epmc():
    agent = _build_agent_stub(domain="protein_structure")

    sources = agent._resolve_enabled_sources(
        search_mode=BENCHMARK_SEARCH_MODE,
        domain="protein_structure",
    )

    assert sources == [
        SOURCE_OPENALEX,
        SOURCE_EUROPE_PMC,
        SOURCE_ARXIV,
        SOURCE_CROSSREF,
    ]
    assert SOURCE_DUCKDUCKGO not in sources


def test_benchmark_mode_disables_europe_pmc_for_climate():
    agent = _build_agent_stub(domain="climate_modeling")

    sources = agent._resolve_enabled_sources(
        search_mode=BENCHMARK_SEARCH_MODE,
        domain="climate_modeling",
    )

    assert sources == [
        SOURCE_OPENALEX,
        SOURCE_ARXIV,
        SOURCE_CROSSREF,
    ]
    assert SOURCE_EUROPE_PMC not in sources


def test_get_domain_from_goal_recognizes_mrna_lnp():
    domain = get_domain_from_goal(
        "Optimize mRNA lipid nanoparticle delivery with ionizable lipid formulation"
    )

    assert domain == "mrna_lnp"


def test_get_domain_from_goal_covers_ai4s_generic_fallback_domains():
    examples = {
        "mathematical_discovery": "Prove a theorem with Lean formal verification",
        "catalysis": "Design catalysts with active site selectivity",
        "astronomy": "Detect exoplanets from telescope spectra",
        "fluid_dynamics": "Predict CFD turbulence and fluid flow with neural operators",
        "seismology": "Classify seismic wave arrivals for earthquake early warning",
        "electronics": "Optimize semiconductor transistor device simulation",
    }

    detected = {
        domain: get_domain_from_goal(goal)
        for domain, goal in examples.items()
    }

    assert detected == {domain: domain for domain in examples}


def test_get_domain_from_goal_returns_unknown_for_tied_domain_evidence():
    assert (
        get_domain_from_goal(
            "Use DFT for materials and computational chemistry predictions."
        )
        == "unknown"
    )


def test_benchmark_mode_keeps_metadata_style_primary_paper_hits():
    papers = [
        {
            "source": SOURCE_OPENALEX,
            "title": "Highly accurate protein structure prediction with AlphaFold",
            "abstract": "Protein structure prediction benchmarked on CASP targets.",
            "url": "https://openalex.org/W3177828909",
        }
    ]

    filtered = _filter_search_results_for_mode(
        papers,
        search_mode=BENCHMARK_SEARCH_MODE,
    )

    assert len(filtered) == 1
    assert filtered[0]["title"] == "Highly accurate protein structure prediction with AlphaFold"


def test_reconstruct_openalex_abstract_restores_token_order():
    abstract = reconstruct_openalex_abstract(
        {
            "protein": [0],
            "structure": [1],
            "prediction": [2],
        }
    )

    assert abstract == "protein structure prediction"


def test_openalex_normalize_work_maps_key_fields():
    normalized = OpenAlexConnector.normalize_work(
        {
            "id": "https://openalex.org/W123",
            "title": "Test Paper",
            "publication_year": 2024,
            "cited_by_count": 42,
            "referenced_works_count": 7,
            "abstract_inverted_index": {"hello": [0], "world": [1]},
            "ids": {
                "doi": "https://doi.org/10.1000/test",
                "pmid": "https://pubmed.ncbi.nlm.nih.gov/123456/",
            },
            "best_oa_location": {
                "pdf_url": "https://example.com/paper.pdf",
                "landing_page_url": "https://example.com/landing",
            },
            "primary_location": {
                "landing_page_url": "https://example.com/landing",
                "source": {"display_name": "Nature"},
            },
            "primary_topic": {"display_name": "Protein Structure"},
            "topics": [{"display_name": "Machine Learning"}],
            "authorships": [{"author": {"display_name": "Alice"}}],
            "type": "article",
        }
    )

    assert normalized["source"] == SOURCE_OPENALEX
    assert normalized["abstract"] == "hello world"
    assert normalized["year"] == 2024
    assert normalized["citation_count"] == 42
    assert normalized["reference_count"] == 7
    assert normalized["doi"] == "10.1000/test"
    assert normalized["pmid"] == "123456"
    assert normalized["journal"] == "Nature"
    assert normalized["open_access_pdf"] == "https://example.com/paper.pdf"
    assert normalized["authors"] == ["Alice"]
    assert normalized["concepts"][0] == "Protein Structure"


def test_openalex_search_applies_domain_filter_when_requested(monkeypatch):
    connector = OpenAlexConnector()

    class FakeResponse:
        status_code = 200

        def json(self):
            return {
                "results": [
                    {
                        "id": "https://openalex.org/W-protein",
                        "title": "Protein structure prediction with calibrated ensembles",
                        "publication_year": 2025,
                        "cited_by_count": 12,
                        "abstract_inverted_index": {
                            "protein": [0],
                            "structure": [1],
                            "prediction": [2],
                            "ensemble": [3],
                        },
                        "primary_location": {
                            "source": {"display_name": "Nature Methods"},
                        },
                        "primary_topic": {"display_name": "Protein Structure"},
                    },
                    {
                        "id": "https://openalex.org/W-brain",
                        "title": "Memory retrieval for whole-brain fMRI dynamics",
                        "publication_year": 2025,
                        "cited_by_count": 18,
                        "abstract_inverted_index": {
                            "whole": [0],
                            "brain": [1],
                            "fmri": [2],
                            "dynamics": [3],
                        },
                        "primary_location": {
                            "source": {"display_name": "NeuroImage"},
                        },
                        "primary_topic": {"display_name": "Brain Imaging"},
                    },
                ]
            }

    def fake_get(url, params=None, timeout=20):
        return FakeResponse()

    monkeypatch.setattr(connector.session, "get", fake_get)

    unfiltered = connector.search(
        "protein structure prediction",
        limit=10,
        domain="unknown",
    )
    filtered = connector.search(
        "protein structure prediction",
        limit=10,
        domain="protein_structure",
    )

    assert len(unfiltered) == 2
    assert [paper["title"] for paper in filtered] == [
        "Protein structure prediction with calibrated ensembles"
    ]


def test_crossref_normalize_work_maps_doi_year_and_journal():
    normalized = CrossrefConnector.normalize_work(
        {
            "DOI": "10.1000/xyz",
            "title": ["Crossref Paper"],
            "published-print": {"date-parts": [[2023, 7, 1]]},
            "URL": "https://doi.org/10.1000/xyz",
            "is-referenced-by-count": 9,
            "reference-count": 3,
            "container-title": ["Journal of Testing"],
            "type": "journal-article",
            "author": [{"given": "Alice", "family": "Smith"}],
            "link": [{"URL": "https://example.com/test.pdf", "content-type": "application/pdf"}],
        }
    )

    assert normalized["source"] == SOURCE_CROSSREF
    assert normalized["doi"] == "10.1000/xyz"
    assert normalized["year"] == 2023
    assert normalized["citation_count"] == 9
    assert normalized["reference_count"] == 3
    assert normalized["journal"] == "Journal of Testing"
    assert normalized["open_access_pdf"] == "https://example.com/test.pdf"
    assert normalized["authors"] == ["Alice Smith"]


def test_europe_pmc_fetch_helpers(monkeypatch):
    connector = EuropePMCConnector()

    class FakeResponse:
        def __init__(self, payload=None, text="", status_code=200):
            self._payload = payload or {}
            self.text = text
            self.status_code = status_code

        def json(self):
            return self._payload

    def fake_get(url, params=None, timeout=20, headers=None):
        params = params or {}
        if "search" in url:
            return FakeResponse(
                {
                    "resultList": {
                        "result": [
                            {
                                "id": "PMC123",
                                "pmcid": "PMC123",
                                "pmid": "999",
                                "doi": "10.1000/pmc",
                                "title": "PMC Paper",
                                "pubYear": "2024",
                                "journalTitle": "PMC Journal",
                                "citedByCount": 5,
                                "hasPDF": "Y",
                            }
                        ]
                    }
                }
            )
        return FakeResponse(text="<article>ok</article>")

    monkeypatch.setattr(connector.session, "get", fake_get)
    monkeypatch.setattr("agents.literature_connectors.requests.get", fake_get)

    core = connector.fetch_core_record(doi="10.1000/pmc")
    xml = connector.fetch_fulltext_xml("PMC123")

    assert core["pmcid"] == "PMC123"
    assert core["doi"] == "10.1000/pmc"
    assert xml == "<article>ok</article>"


def test_repair_paper_metadata_merges_missing_fields_from_connectors():
    agent = _build_agent_stub(domain="protein_structure")

    class StubOpenAlex:
        def fetch_by_doi(self, doi):
            return {
                "source": SOURCE_OPENALEX,
                "title": "Sparse Paper",
                "abstract": "Recovered abstract",
                "pmid": "12345",
                "journal": "Recovered Journal",
                "concepts": ["Protein Structure"],
            }

        def fetch_by_title(self, title, year=None):
            return {}

    class StubCrossref:
        def fetch_by_doi(self, doi):
            return {
                "source": SOURCE_CROSSREF,
                "title": "Sparse Paper",
                "year": 2024,
                "doi": "10.1000/sparse",
                "publisher": "Recovered Publisher",
            }

        def fetch_by_title(self, title, year=None):
            return {}

    class StubEuropePMC:
        def is_enabled_for(self, *, search_mode, domain):
            return True

        def fetch_core_record(self, **kwargs):
            return {
                "source": SOURCE_EUROPE_PMC,
                "title": "Sparse Paper",
                "pmcid": "PMC999",
            }

    agent.paper_connectors = {
        SOURCE_OPENALEX: StubOpenAlex(),
        SOURCE_CROSSREF: StubCrossref(),
        SOURCE_EUROPE_PMC: StubEuropePMC(),
    }

    repaired = agent._repair_paper_metadata(
        {
            "source": SOURCE_ARXIV,
            "title": "Sparse Paper",
            "doi": "10.1000/sparse",
            "abstract": "",
            "year": None,
            "journal": "",
            "pmid": "",
            "pmcid": "",
        }
    )

    assert repaired["abstract"] == "Recovered abstract"
    assert repaired["year"] == 2024
    assert repaired["journal"] == "Recovered Journal"
    assert repaired["pmid"] == "12345"
    assert repaired["pmcid"] == "PMC999"
    assert set(repaired["metadata_sources"]) == {
        SOURCE_OPENALEX,
        SOURCE_CROSSREF,
        SOURCE_EUROPE_PMC,
    }


def test_repair_paper_metadata_rejects_mismatched_title_candidates():
    agent = _build_agent_stub(domain="protein_structure")

    class StubOpenAlex:
        def fetch_by_doi(self, doi):
            return {
                "source": SOURCE_OPENALEX,
                "title": "Different Paper Title",
                "abstract": "Wrong abstract",
            }

        def fetch_by_title(self, title, year=None):
            return {}

    class StubCrossref:
        def fetch_by_doi(self, doi):
            return {}

        def fetch_by_title(self, title, year=None):
            return {}

    class StubEuropePMC:
        def is_enabled_for(self, *, search_mode, domain):
            return False

    agent.paper_connectors = {
        SOURCE_OPENALEX: StubOpenAlex(),
        SOURCE_CROSSREF: StubCrossref(),
        SOURCE_EUROPE_PMC: StubEuropePMC(),
    }

    repaired = agent._repair_paper_metadata(
        {
            "source": SOURCE_ARXIV,
            "title": "Original Paper",
            "doi": "10.1000/original",
            "abstract": "",
            "year": None,
            "journal": "",
        }
    )

    assert repaired["abstract"] == ""


def test_proactive_deduplicator_prefers_identifier_matches_before_title_fuzzing():
    deduplicator = ProactiveDeduplicator()

    original = {
        "title": "A Distinct Protein Structure Paper",
        "doi": "10.1000/protein",
        "url": "https://doi.org/10.1000/protein",
    }
    duplicate = {
        "title": "Completely Different Surface Title",
        "doi": "10.1000/protein",
        "url": "https://example.com/other",
    }

    is_dup_first, _, _ = deduplicator.check_and_add(original)
    is_dup_second, reason, matched = deduplicator.check_and_add(duplicate)

    assert is_dup_first is False
    assert is_dup_second is True
    assert reason == "DOI:10.1000/protein"
    assert matched == original


def test_proactive_deduplicator_uses_pubmed_and_arxiv_identifiers():
    deduplicator = ProactiveDeduplicator()

    pmid_seed = {
        "title": "Protein State Ranking",
        "pmid": "12345",
        "url": "https://pubmed.ncbi.nlm.nih.gov/12345/",
    }
    pmid_duplicate = {
        "title": "Another Display Title",
        "pmid": "12345",
        "url": "https://example.com/paper",
    }
    pmcid_seed = {
        "title": "PMC Seed",
        "pmcid": "PMC999",
        "url": "https://europepmc.org/article/PMC/PMC999",
    }
    pmcid_duplicate = {
        "title": "PMC Duplicate Display Title",
        "pmcid": "PMC999",
        "url": "https://example.com/pmc",
    }
    arxiv_seed = {
        "title": "ArXiv Seed",
        "arxiv_id": "2401.12345",
        "url": "https://arxiv.org/abs/2401.12345",
    }
    arxiv_duplicate = {
        "title": "ArXiv Duplicate Display Title",
        "url": "https://arxiv.org/pdf/2401.12345.pdf",
    }

    assert deduplicator.check_and_add(pmid_seed)[0] is False
    assert deduplicator.check_and_add(pmid_duplicate)[0] is True
    assert deduplicator.check_and_add(pmcid_seed)[0] is False
    assert deduplicator.check_and_add(pmcid_duplicate)[0] is True
    assert deduplicator.check_and_add(arxiv_seed)[0] is False
    is_dup, reason, matched = deduplicator.check_and_add(arxiv_duplicate)
    assert is_dup is True
    assert reason == "arXiv:2401.12345"
    assert matched == arxiv_seed


def test_citation_expander_uses_openalex_sources(monkeypatch):
    expander = CitationExpander()

    class FakeResponse:
        def __init__(self, payload, status_code=200):
            self._payload = payload
            self.status_code = status_code

        def json(self):
            return self._payload

    def fake_get(url, params=None, timeout=15):
        params = params or {}
        filter_value = params.get("filter", "")
        if filter_value == "doi:10.1000/test":
            return FakeResponse(
                {
                    "results": [
                        {
                            "id": "https://openalex.org/W1",
                            "title": "Seed Paper",
                            "publication_year": 2024,
                            "abstract_inverted_index": {"seed": [0]},
                            "referenced_works": ["https://openalex.org/W2"],
                        }
                    ]
                }
            )
        if filter_value == "cites:https://openalex.org/W1":
            return FakeResponse(
                {
                    "results": [
                        {
                            "id": "https://openalex.org/W3",
                            "title": "Citing Paper",
                            "publication_year": 2025,
                            "abstract_inverted_index": {"citing": [0]},
                        }
                    ]
                }
            )
        if filter_value == "openalex:https://openalex.org/W2":
            return FakeResponse(
                {
                    "results": [
                        {
                            "id": "https://openalex.org/W2",
                            "title": "Reference Paper",
                            "publication_year": 2023,
                            "abstract_inverted_index": {"reference": [0]},
                        }
                    ]
                }
            )
        return FakeResponse({"results": []})

    monkeypatch.setattr(expander.session, "get", fake_get)

    expanded = expander.expand_papers(
        [{"title": "Seed Paper", "doi": "10.1000/test"}],
        citations_per_paper=1,
        references_per_paper=1,
    )

    titles = [paper.get("title") for paper in expanded]
    assert "Seed Paper" in titles
    assert "Citing Paper" in titles
    assert "Reference Paper" in titles


def test_citation_expander_resolves_seed_via_europe_pmc_when_only_pmcid_present(monkeypatch):
    expander = CitationExpander()

    class FakeResponse:
        def __init__(self, payload=None, status_code=200):
            self._payload = payload or {}
            self.status_code = status_code

        def json(self):
            return self._payload

    def fake_get(url, params=None, timeout=15):
        params = params or {}
        filter_value = params.get("filter", "")
        if filter_value == "pmid:12345":
            return FakeResponse(
                {
                    "results": [
                        {
                            "id": "https://openalex.org/W-seed",
                            "title": "Seed via PMCID",
                            "publication_year": 2024,
                            "abstract_inverted_index": {"seed": [0]},
                            "referenced_works": [],
                        }
                    ]
                }
            )
        if filter_value == "cites:https://openalex.org/W-seed":
            return FakeResponse(
                {
                    "results": [
                        {
                            "id": "https://openalex.org/W-citing",
                            "title": "Citing via PMCID",
                            "publication_year": 2025,
                            "abstract_inverted_index": {"citing": [0]},
                        }
                    ]
                }
            )
        return FakeResponse({"results": []})

    monkeypatch.setattr(expander.session, "get", fake_get)
    monkeypatch.setattr(
        expander.europe_pmc,
        "fetch_core_record",
        lambda **kwargs: {
            "doi": "",
            "pmid": "12345",
            "pmcid": "PMC999",
            "title": "Seed via PMCID",
        },
    )

    expanded = expander.expand_papers(
        [{"title": "Seed via PMCID", "pmcid": "PMC999"}],
        citations_per_paper=1,
        references_per_paper=0,
    )

    titles = [paper.get("title") for paper in expanded]
    assert "Seed via PMCID" in titles
    assert "Citing via PMCID" in titles
