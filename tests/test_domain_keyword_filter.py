from agents.domain_keywords import DomainKeywordFilter


REAL_CATALYSIS_RETRIEVAL_EXAMPLES = [
    {
        "title": (
            "Inverse design of catalytic active sites via interpretable "
            "topology-based deep generative models"
        ),
        "abstract": (
            "A heterogeneous catalysis study using DFT and machine learning to "
            "design catalyst active sites for adsorption, selectivity, and stability."
        ),
        "url": "https://www.nature.com/articles/s41524-025-01649-8",
    },
    {
        "title": "Machine Learning Potentials for Heterogeneous Catalysis",
        "abstract": (
            "A perspective on machine learning potentials for catalytic surfaces, "
            "active site search, and reaction pathways in heterogeneous catalysis."
        ),
        "url": "https://pubs.acs.org/doi/abs/10.1021/acscatal.4c06717",
    },
]


def test_catalysis_whitelist_scores_real_retrieval_examples_without_false_negatives():
    domain_filter = DomainKeywordFilter("catalysis")

    assert domain_filter.get_required_keywords()

    for paper in REAL_CATALYSIS_RETRIEVAL_EXAMPLES:
        score = domain_filter.score_paper(
            title=paper["title"],
            abstract=paper["abstract"],
        )

        assert score["should_include"] is True
        assert score["required_matches"] >= 2


def test_catalysis_filter_adds_keyword_scores_to_real_retrieval_examples():
    domain_filter = DomainKeywordFilter("catalysis")
    papers = [dict(paper) for paper in REAL_CATALYSIS_RETRIEVAL_EXAMPLES]

    filtered = domain_filter.filter_papers(papers)

    assert [paper["title"] for paper in filtered] == [
        paper["title"] for paper in REAL_CATALYSIS_RETRIEVAL_EXAMPLES
    ]
    assert all(paper["domain_keyword_score"] > 3.0 for paper in filtered)
