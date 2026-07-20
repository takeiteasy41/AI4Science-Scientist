from core.multimodal_writeup.tools import literature_search


class _FakeConnector:
    def __init__(self, results):
        self._results = results

    def search(self, query, *, limit, sort="relevance", domain="unknown"):
        return list(self._results)


def test_search_for_papers_uses_repo_connectors_and_synthesizes_bibtex(monkeypatch):
    duplicate_openalex = {
        "source": "openalex",
        "title": "Protein Design with Structured Priors",
        "abstract": "We study protein design with structure-aware priors.",
        "year": 2024,
        "doi": "10.1000/test-doi",
        "citation_count": 42,
        "authors": ["Alice Example", "Bob Example"],
        "venue": "NeurIPS",
        "source_quality": "high",
        "url": "https://example.org/openalex-paper",
    }
    duplicate_crossref = {
        "source": "crossref",
        "title": "Protein Design with Structured Priors",
        "abstract": "",
        "year": 2024,
        "doi": "10.1000/test-doi",
        "citation_count": 40,
        "authors": ["Alice Example", "Bob Example"],
        "venue": "Advances in Neural Information Processing Systems",
        "source_quality": "medium",
        "url": "https://doi.org/10.1000/test-doi",
    }
    arxiv_only = {
        "source": "arxiv",
        "title": "Graph Diffusion Models for Molecules",
        "abstract": "A preprint about molecular diffusion models.",
        "year": 2025,
        "doi": "",
        "arxiv_id": "2501.12345",
        "citation_count": 0,
        "authors": ["Carol Example"],
        "venue": "arXiv",
        "publication_types": ["preprint"],
        "source_quality": "medium",
        "url": "https://arxiv.org/abs/2501.12345",
    }

    monkeypatch.setattr(
        literature_search,
        "build_default_paper_connectors",
        lambda: {
            "openalex": _FakeConnector([duplicate_openalex]),
            "arxiv": _FakeConnector([arxiv_only]),
            "crossref": _FakeConnector([duplicate_crossref]),
            "europe_pmc": _FakeConnector([]),
            "duckduckgo": _FakeConnector([]),
        },
    )
    monkeypatch.setattr(
        literature_search,
        "_fetch_bibtex_for_doi",
        lambda doi: "@article{fetched,\n  title = {Fetched from DOI}\n}"
        if doi == "10.1000/test-doi"
        else "",
    )

    papers = literature_search.search_for_papers(
        "protein design structured priors",
        result_limit=5,
    )

    assert papers is not None
    assert len(papers) == 2
    assert papers[0]["title"] == "Protein Design with Structured Priors"
    assert papers[0]["authors"] == "Alice Example, Bob Example"
    assert papers[0]["citationStyles"]["bibtex"].startswith("@article{fetched")

    assert papers[1]["title"] == "Graph Diffusion Models for Molecules"
    assert papers[1]["source"] == "arxiv"
    assert papers[1]["citationStyles"]["bibtex"].startswith("@misc{")


def test_literature_search_sanitizes_fetched_bibtex_markup_and_mojibake(monkeypatch):
    class _FakeResponse:
        status_code = 200
        text = """@article{dirty,
  title = {A <i>de novo</i> method},
  journal = {A &amp; B},
  pages = {1â€“9},
  month = July
}"""

    monkeypatch.setattr(literature_search.requests, "get", lambda *args, **kwargs: _FakeResponse())

    bibtex = literature_search._fetch_bibtex_for_doi("10.1000/example")

    assert "<i>" not in bibtex
    assert "de novo" in bibtex
    assert r"A \& B" in bibtex
    assert "1--9" in bibtex
    assert "month = {July}" in bibtex


def test_literature_search_synthesized_bibtex_does_not_double_escape_ampersands(monkeypatch):
    paper = {
        "source": "arxiv",
        "title": r"A \& B Protein Method",
        "abstract": "A preprint.",
        "year": 2025,
        "doi": "",
        "citation_count": 0,
        "authors": [r"Alice \& Bob Example"],
        "venue": r"Methods \& Models",
        "publication_types": ["preprint"],
        "source_quality": "medium",
        "url": "https://example.org/preprint",
    }

    monkeypatch.setattr(
        literature_search,
        "build_default_paper_connectors",
        lambda: {
            "openalex": _FakeConnector([]),
            "arxiv": _FakeConnector([paper]),
            "crossref": _FakeConnector([]),
            "europe_pmc": _FakeConnector([]),
            "duckduckgo": _FakeConnector([]),
        },
    )

    papers = literature_search.search_for_papers("protein method", result_limit=1)
    bibtex = papers[0]["citationStyles"]["bibtex"]

    assert r"A \& B Protein Method" in bibtex
    assert r"Alice \& Bob Example" in bibtex
    assert r"Methods \& Models" in bibtex
    assert r"\\&" not in bibtex
