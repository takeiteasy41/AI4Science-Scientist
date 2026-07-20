from agents.librarian import LibrarianAgent
from agents.literature_connectors import SOURCE_OPENALEX


def _valid_structured_draft():
    return {
        "title": "Retrieval-Guided Local Geometry Adapter",
        "short_hypothesis": "A retrieval-conditioned local geometry adapter can improve hard-target structure prediction with bounded compute.",
        "primary_baseline": "ESMFold",
        "implementation_diff": [
            "Add a retrieval-conditioned local adapter before the first structure pass.",
            "Inject a short-range pair bias only for local residue neighborhoods.",
        ],
        "mechanism_tags": ["retrieval", "local_geometry", "adapter"],
        "related_work_boundary": "Closest work adds retrieval or memory, but this draft narrows the claim to bounded local geometry improvement under a fixed baseline.",
        "falsifiability_test": "If the retrieval-conditioned adapter fails to beat the baseline on the declared benchmark under matched compute, the claim is false.",
        "compute_budget_risk": "Memory precomputation and retrieval coverage may dominate the MVP runtime.",
        "mvp_scope": "Freeze the backbone and train only the retrieval adapter on a public benchmark subset.",
        "benchmark_plan": {
            "task": "single_state_structure_prediction",
            "dataset_or_benchmark": "cameo",
            "metric": "tm_score",
        },
    }


def _valid_multistate_structured_draft():
    return {
        "title": "Archive-Conditioned State Bridge",
        "short_hypothesis": "An archive-conditioned bridge can recover latent state bifurcations under a frozen facebook/esmfold_v1 trunk.",
        "primary_baseline": "facebook/esmfold_v1 frozen trunk",
        "implementation_diff": [
            "Add an archive-conditioned state bridge before refinement.",
            "Score paired endpoint consistency for latent state branches.",
        ],
        "mechanism_tags": ["archive_bridge", "state_bifurcation", "paired_endpoint_alignment"],
        "related_work_boundary": "Closest work models single structures, while this draft focuses on recovering multiple latent states with one frozen baseline family.",
        "falsifiability_test": "If the state bridge fails to recover paired endpoint states better than the frozen baseline, the claim is false.",
        "compute_budget_risk": "Archive retrieval and state scoring may increase inference latency.",
        "mvp_scope": "Freeze the backbone and fit only the state bridge on a paired-state subset.",
        "benchmark_plan": {
            "task": "multi_state_structure_prediction",
            "dataset_or_benchmark": "apo_holo_paired_set",
            "metric": "rmsd_mean",
        },
    }


def _valid_multistate_structured_draft_with_openfold_bioemu_baseline():
    draft = _valid_multistate_structured_draft()
    draft["primary_baseline"] = (
        "OpenFold (single-sequence / no-MSA setting), with BioEmu as an adjacent "
        "ensemble comparator for multi-state evaluation"
    )
    return draft


def _valid_multistate_structured_draft_with_alphafold_baseline():
    draft = _valid_multistate_structured_draft()
    draft["primary_baseline"] = "AlphaFold2 single-sequence trunk for apo-holo state recovery"
    return draft


class _OpenAlexGroundingStub:
    def __init__(self, results):
        self.results = list(results)
        self.calls = []

    def search(self, query, *, limit, sort="relevance", domain="unknown"):
        self.calls.append(
            {
                "query": query,
                "limit": limit,
                "sort": sort,
                "domain": domain,
            }
        )
        return list(self.results)


class _ConditionalOpenAlexGroundingStub:
    def __init__(self, routes):
        self.routes = list(routes)
        self.calls = []

    def search(self, query, *, limit, sort="relevance", domain="unknown"):
        self.calls.append(
            {
                "query": query,
                "limit": limit,
                "sort": sort,
                "domain": domain,
            }
        )
        normalized_query = str(query or "").lower()
        results = []
        for route in self.routes:
            required_terms = route.get("required_terms", [])
            if all(term in normalized_query for term in required_terms):
                results.extend(route.get("results", []))
        return results


def _build_agent_stub(results):
    agent = object.__new__(LibrarianAgent)
    agent.current_domain = "protein_structure"
    agent.paper_connectors = {
        SOURCE_OPENALEX: _OpenAlexGroundingStub(results),
    }
    return agent


def test_structured_draft_grounding_queries_are_built_from_distinctive_draft_fields():
    agent = _build_agent_stub(results=[])

    queries = agent._build_structured_draft_grounding_queries(
        _valid_structured_draft()
    )

    assert len(queries) == 3
    assert any("retrieval" in query for query in queries)
    assert any("esmfold" in query for query in queries)
    assert any("cameo" in query for query in queries)
    assert any("structure" in query for query in queries)
    assert any("retrieval-guided local geometry adapter" in query for query in queries)
    assert any("local geometry" in query for query in queries)
    assert any("single state structure prediction" in query for query in queries)


def test_multistate_grounding_query_entities_inject_canonical_task_and_benchmark_anchors():
    agent = _build_agent_stub(results=[])

    entities = agent._build_structured_draft_grounding_query_entities(
        _valid_multistate_structured_draft()
    )

    assert entities["baseline_terms"][0] == "esmfold"
    assert "protein conformation prediction" in entities["task_phrases"]
    assert "alternative conformation" in entities["task_phrases"]
    assert "conformer ensemble" in entities["task_phrases"]
    assert "apo holo" in entities["benchmark_phrases"]
    assert any(
        query == "esmfold protein conformation prediction apo holo"
        for query in entities["canonical_queries"]
    )


def test_multistate_grounding_query_entities_canonicalize_openfold_bioemu_composite_baseline():
    agent = _build_agent_stub(results=[])

    entities = agent._build_structured_draft_grounding_query_entities(
        _valid_multistate_structured_draft_with_openfold_bioemu_baseline()
    )

    assert entities["baseline_terms"] == ["openfold", "bioemu"]
    assert entities["baseline_phrases"][:2] == ["openfold", "bioemu"]
    assert "openfold protein conformation prediction apo holo" in entities["canonical_queries"]
    assert "bioemu protein conformation prediction apo holo" in entities["canonical_queries"]


def test_multistate_grounding_query_entities_canonicalize_alphafold_class_baseline():
    agent = _build_agent_stub(results=[])

    entities = agent._build_structured_draft_grounding_query_entities(
        _valid_multistate_structured_draft_with_alphafold_baseline()
    )

    assert entities["baseline_terms"] == ["alphafold"]
    assert entities["baseline_phrases"] == ["alphafold"]
    assert "alphafold protein conformation prediction apo holo" in entities["canonical_queries"]


def test_multistate_grounding_queries_add_canonical_retrieval_friendly_query():
    agent = object.__new__(LibrarianAgent)
    agent.current_domain = "protein_structure"
    agent.paper_connectors = {
        SOURCE_OPENALEX: _ConditionalOpenAlexGroundingStub(
            routes=[
                {
                    "required_terms": [
                        "esmfold",
                        "protein conformation prediction",
                        "apo holo",
                    ],
                    "results": [
                        {
                            "source": SOURCE_OPENALEX,
                            "title": "ESMFold Apo Holo Protein Conformation Prediction",
                            "abstract": "A frozen ESMFold baseline is adapted for alternative conformation recovery on apo holo paired targets.",
                            "year": 2025,
                            "citation_count": 12,
                            "url": "https://openalex.org/W-multistate",
                            "journal": "Protein Science",
                            "concepts": [
                                "Protein Structure",
                                "Alternative Conformation",
                            ],
                        }
                    ],
                }
            ]
        ),
    }

    report = agent.ground_structured_draft_novelty(
        _valid_multistate_structured_draft(),
        top_k=3,
        domain="protein_structure",
    )

    assert any(
        "esmfold protein conformation prediction apo holo" == query
        for query in report["grounding_queries"]
    )
    assert report["retrieval_hit_count"] == 1
    assert report["similar_papers"]
    assert report["similar_papers"][0]["title"] == "ESMFold Apo Holo Protein Conformation Prediction"


def test_multistate_grounding_queries_add_canonical_query_for_composite_openfold_bioemu_baseline():
    agent = object.__new__(LibrarianAgent)
    agent.current_domain = "protein_structure"
    agent.paper_connectors = {
        SOURCE_OPENALEX: _ConditionalOpenAlexGroundingStub(
            routes=[
                {
                    "required_terms": [
                        "openfold",
                        "protein conformation prediction",
                        "apo holo",
                    ],
                    "results": [
                        {
                            "source": SOURCE_OPENALEX,
                            "title": "OpenFold Apo Holo Protein Conformation Prediction",
                            "abstract": "An OpenFold baseline is adapted for apo holo alternative conformation recovery.",
                            "year": 2025,
                            "citation_count": 10,
                            "url": "https://openalex.org/W-openfold-multistate",
                            "journal": "Protein Science",
                            "concepts": [
                                "Protein Structure",
                                "Alternative Conformation",
                            ],
                        }
                    ],
                }
            ]
        ),
    }

    report = agent.ground_structured_draft_novelty(
        _valid_multistate_structured_draft_with_openfold_bioemu_baseline(),
        top_k=3,
        domain="protein_structure",
    )

    assert "openfold protein conformation prediction apo holo" in report["grounding_queries"]
    assert "bioemu protein conformation prediction apo holo" in report["grounding_queries"]
    assert report["retrieval_hit_count"] == 1
    assert report["similar_papers"]
    assert report["similar_papers"][0]["title"] == "OpenFold Apo Holo Protein Conformation Prediction"


def test_multistate_grounding_queries_add_task_benchmark_fallback_when_baseline_query_is_too_narrow():
    agent = object.__new__(LibrarianAgent)
    agent.current_domain = "protein_structure"
    agent.paper_connectors = {
        SOURCE_OPENALEX: _ConditionalOpenAlexGroundingStub(
            routes=[
                {
                    "required_terms": [
                        "alternative conformation",
                        "apo holo",
                    ],
                    "results": [
                        {
                            "source": SOURCE_OPENALEX,
                            "title": "Alternative Conformation Prediction on Apo Holo Protein Benchmarks",
                            "abstract": "Alternative conformation recovery on apo holo protein targets improves multi-state structure prediction under bounded evaluation.",
                            "year": 2025,
                            "citation_count": 8,
                            "url": "https://openalex.org/W-alt-conformation",
                            "journal": "Protein Science",
                            "concepts": [
                                "Protein Structure",
                                "Alternative Conformation",
                            ],
                        }
                    ],
                }
            ]
        ),
    }
    draft = _valid_multistate_structured_draft()
    draft["primary_baseline"] = "BioEmu"

    report = agent.ground_structured_draft_novelty(
        draft,
        top_k=3,
        domain="protein_structure",
    )

    assert "alternative conformation apo holo" in report["grounding_queries"]
    assert report["retrieval_hit_count"] == 1
    assert report["similar_papers"]
    assert report["similar_papers"][0]["title"] == (
        "Alternative Conformation Prediction on Apo Holo Protein Benchmarks"
    )


def test_multistate_grounding_filters_broad_wrong_task_and_generic_survey_papers():
    agent = _build_agent_stub(
        results=[
            {
                "source": SOURCE_OPENALEX,
                "title": "A Comprehensive Survey of Multimodal LLMs for Scientific Discovery",
                "abstract": "A survey of multimodal llms and foundation models for scientific discovery workflows.",
                "year": 2025,
                "citation_count": 60,
                "url": "https://openalex.org/W-survey",
                "journal": "Survey Journal",
                "concepts": ["Scientific Discovery", "Multimodal LLMs"],
            },
            {
                "source": SOURCE_OPENALEX,
                "title": "Retrieval Conditioned Local Geometry Adapters for Protein Folding",
                "abstract": "We extend ESMFold with retrieval memory and local geometry adapter components for single-structure protein folding targets.",
                "year": 2025,
                "citation_count": 25,
                "url": "https://openalex.org/W-wrong-task",
                "journal": "Nature Methods",
                "concepts": ["Protein Structure", "Retrieval"],
            },
            {
                "source": SOURCE_OPENALEX,
                "title": "Frozen ESMFold for Apo Holo Alternative Conformation Recovery",
                "abstract": "A frozen ESMFold backbone ranks alternative conformation candidates on an apo holo paired set and conformer ensemble benchmark.",
                "year": 2025,
                "citation_count": 18,
                "url": "https://openalex.org/W-aligned",
                "journal": "Protein Science",
                "concepts": ["Protein Structure", "Alternative Conformation"],
            },
            {
                "source": SOURCE_OPENALEX,
                "title": "Biophysical cartography of the native and human-engineered antibody landscapes",
                "abstract": "We analyze antibody sequence landscapes with protein structure descriptors and frozen ESMFold features under a single folded-state analysis.",
                "year": 2024,
                "citation_count": 44,
                "url": "https://openalex.org/W-antibody",
                "journal": "Cell",
                "concepts": ["Antibody", "Protein Structure"],
            },
        ]
    )

    report = agent.ground_structured_draft_novelty(
        _valid_multistate_structured_draft(),
        top_k=4,
        domain="protein_structure",
    )

    titles = [paper["title"] for paper in report["similar_papers"]]
    assert titles == ["Frozen ESMFold for Apo Holo Alternative Conformation Recovery"]
    assert report["similar_papers"][0]["anchor_gate_passed"] is True
    assert report["similar_papers"][0]["anchor_coverage"]["task"] > 0
    assert report["similar_papers"][0]["anchor_coverage"]["benchmark"] > 0
    assert "A Comprehensive Survey of Multimodal LLMs for Scientific Discovery" not in titles
    assert "Retrieval Conditioned Local Geometry Adapters for Protein Folding" not in titles
    assert "Biophysical cartography of the native and human-engineered antibody landscapes" not in titles


def test_multistate_grounding_keeps_conformational_state_literature_variants():
    title = "Diffusion in a quantized vector space generates non-idealized protein structures and predicts conformational distributions"
    abstract = "An OpenFold baseline models conformational states and conformational distributions of proteins under paired-state supervision."
    agent = _build_agent_stub(
        results=[
            {
                "source": SOURCE_OPENALEX,
                "title": title,
                "abstract": abstract,
                "year": 2025,
                "citation_count": 22,
                "url": "https://openalex.org/W-conformational-distributions",
                "journal": "Protein Science",
                "concepts": ["Protein Structure", "Conformational States"],
            },
        ]
    )

    report = agent.ground_structured_draft_novelty(
        _valid_multistate_structured_draft_with_openfold_bioemu_baseline(),
        top_k=4,
        domain="protein_structure",
    )

    assert "protein conformation prediction" not in title.lower()
    assert "alternative conformation" not in abstract.lower()
    assert "conformer ensemble" not in abstract.lower()
    assert "apo holo" not in abstract.lower()
    assert [paper["title"] for paper in report["similar_papers"]] == [title]
    assert report["similar_papers"][0]["anchor_gate_passed"] is True
    assert report["similar_papers"][0]["anchor_coverage"]["task"] > 0


def test_ground_structured_draft_novelty_uses_openalex_and_normalizes_similar_papers():
    agent = _build_agent_stub(
        results=[
            {
                "source": SOURCE_OPENALEX,
                "title": "Retrieval Conditioned Local Geometry Adapters for Protein Folding",
                "abstract": "We extend ESMFold with retrieval memory and local geometry adapter components for hard targets.",
                "year": 2025,
                "citation_count": 25,
                "url": "https://openalex.org/W1",
                "journal": "Nature Methods",
                "concepts": ["Protein Structure", "Retrieval"],
            },
            {
                "source": SOURCE_OPENALEX,
                "title": "State Ranking Calibration with Frozen ESMFold Features",
                "abstract": "A calibration layer atop a frozen ESMFold backbone improves state ranking stability.",
                "year": 2024,
                "citation_count": 10,
                "url": "https://openalex.org/W2",
                "journal": "ICLR",
                "concepts": ["Calibration"],
            },
            {
                "source": SOURCE_OPENALEX,
                "title": "General Diffusion Model for Molecules",
                "abstract": "A broad generative model for molecular synthesis without protein structure components.",
                "year": 2023,
                "citation_count": 40,
                "url": "https://openalex.org/W3",
                "journal": "NeurIPS",
                "concepts": ["Diffusion"],
            },
        ]
    )

    report = agent.ground_structured_draft_novelty(
        _valid_structured_draft(),
        top_k=3,
        domain="protein_structure",
    )

    connector = agent.paper_connectors[SOURCE_OPENALEX]
    assert len(connector.calls) == 3
    assert all(call["domain"] == "protein_structure" for call in connector.calls)
    assert report["grounding_confidence"] == "high"
    assert report["retrieval_hit_count"] == 3
    assert report["novelty_risk"] == "medium"
    assert len(report["similar_papers"]) == 2
    assert report["similar_papers"][0]["title"] == "Retrieval Conditioned Local Geometry Adapters for Protein Folding"
    assert report["similar_papers"][0]["source"] == SOURCE_OPENALEX
    assert report["similar_papers"][0]["overlap_terms"]
    assert report["similar_papers"][0]["citation_count"] == 25
    assert report["query_entities"]["mechanism_terms"]
    assert report["query_entities"]["baseline_terms"] == ["esmfold"]
    assert report["entity_normalization_warnings"] == []
    assert "ESMFold" in report["novelty_adjustment_advice"]


def test_ground_structured_draft_novelty_returns_unknown_for_invalid_draft():
    agent = _build_agent_stub(results=[])

    report = agent.ground_structured_draft_novelty({}, top_k=2)

    assert report["novelty_risk"] == "unknown"
    assert report["similar_papers"] == []
    assert report["grounding_confidence"] == "unknown"
    assert report["retrieval_hit_count"] == 0
    assert report["grounding_queries"] == []


def test_ground_structured_draft_novelty_treats_zero_hit_retrieval_as_unknown_not_low():
    agent = _build_agent_stub(results=[])

    report = agent.ground_structured_draft_novelty(
        _valid_structured_draft(),
        top_k=3,
        domain="protein_structure",
    )

    assert report["retrieval_hit_count"] == 0
    assert report["grounding_confidence"] == "unknown"
    assert report["novelty_risk"] == "unknown"
    assert report["similar_papers"] == []
    assert report["query_entities"]["mechanism_terms"]
    assert "do not interpret this as novelty" in report["novelty_adjustment_advice"]


def test_ground_structured_draft_novelty_marks_sparse_entities_as_low_confidence():
    agent = _build_agent_stub(
        results=[
            {
                "source": SOURCE_OPENALEX,
                "title": "A General Protein Method",
                "abstract": "A broad protein method with weakly specified grounding entities.",
                "year": 2024,
                "citation_count": 5,
                "url": "https://openalex.org/W-sparse",
                "journal": "General Journal",
                "concepts": ["Protein"],
            }
        ]
    )
    weak_draft = _valid_structured_draft()
    weak_draft["mechanism_tags"] = ["adapter"]
    weak_draft["primary_baseline"] = ""

    report = agent.ground_structured_draft_novelty(
        weak_draft,
        top_k=2,
        domain="protein_structure",
    )

    assert report["retrieval_hit_count"] == 1
    assert report["grounding_confidence"] == "low"
    assert report["novelty_risk"] == "unknown"
    assert report["entity_normalization_warnings"]
    assert "grounding confidence is low" in report["novelty_adjustment_advice"].lower()


def test_classify_structured_draft_novelty_risk_keeps_non_mechanistic_high_overlap_at_medium():
    agent = object.__new__(LibrarianAgent)

    novelty_risk = agent._classify_structured_draft_novelty_risk(
        [
            {
                "title": "Nearest Prior Work A",
                "match_score": 7.1,
                "anchor_gate_passed": True,
                "matched_anchors": {
                    "mechanism": [],
                    "baseline": ["bioemu"],
                    "task": ["protein conformation prediction"],
                    "benchmark": ["apo holo"],
                },
            },
            {
                "title": "Nearest Prior Work B",
                "match_score": 6.8,
                "anchor_gate_passed": True,
                "matched_anchors": {
                    "mechanism": [],
                    "baseline": ["bioemu"],
                    "task": ["alternative conformation"],
                    "benchmark": ["apo holo paired set"],
                },
            },
        ],
        grounding_confidence="high",
        retrieval_hit_count=14,
    )

    assert novelty_risk == "medium"


def test_build_structured_draft_track_rescue_plan_targets_repairable_grounding_issues():
    agent = _build_agent_stub(results=[])
    report = {
        "novelty_risk": "unknown",
        "grounding_confidence": "low",
        "similar_papers": [],
        "query_entities": {
            "mechanism_terms": ["adapter"],
            "baseline_terms": [],
            "task_terms": [],
            "benchmark_terms": [],
        },
        "entity_normalization_warnings": [
            "Mechanism terms are too sparse for stable grounding.",
        ],
    }

    rescue_plan = agent.build_structured_draft_track_rescue_plan(
        _valid_structured_draft(),
        report,
    )

    assert rescue_plan["rescue_allowed"] is True
    assert "terminology_normalization" in rescue_plan["repair_actions"]
    assert "benchmark_concretization" in rescue_plan["repair_actions"]
    assert "single host-approved rescue pass" in rescue_plan["guidance"].lower()


def test_build_structured_draft_track_rescue_plan_stays_off_for_clean_low_risk_grounding():
    agent = _build_agent_stub(results=[])
    report = {
        "novelty_risk": "low",
        "grounding_confidence": "high",
        "similar_papers": [
            {
                "title": "Nearest Prior Work",
                "overlap_terms": ["retrieval"],
            }
        ],
        "query_entities": {
            "mechanism_terms": ["retrieval", "adapter"],
            "baseline_terms": ["esmfold"],
            "task_terms": ["structure_prediction"],
            "benchmark_terms": ["cameo", "tm_score"],
        },
        "entity_normalization_warnings": [],
    }

    rescue_plan = agent.build_structured_draft_track_rescue_plan(
        _valid_structured_draft(),
        report,
    )

    assert rescue_plan["rescue_allowed"] is False
    assert rescue_plan["repair_actions"] == []


def test_build_structured_draft_track_rescue_plan_binds_claim_narrowing_to_same_family_contract():
    agent = _build_agent_stub(results=[])
    report = {
        "novelty_risk": "high",
        "grounding_confidence": "high",
        "similar_papers": [
            {
                "title": "Nearest Prior Work",
                "overlap_terms": ["retrieval", "adapter"],
            }
        ],
        "query_entities": {
            "mechanism_terms": ["retrieval", "adapter"],
            "baseline_terms": ["esmfold"],
            "task_terms": ["single_state_structure_prediction"],
            "benchmark_terms": ["cameo", "tm_score"],
        },
        "entity_normalization_warnings": [],
    }

    rescue_plan = agent.build_structured_draft_track_rescue_plan(
        _valid_structured_draft(),
        report,
    )

    assert rescue_plan["rescue_allowed"] is True
    assert "claim_narrowing" in rescue_plan["repair_actions"]
    assert "same baseline family, benchmark family, and canonical mechanism family" in rescue_plan["guidance"]
    assert "new baseline, benchmark family, dataset family, mechanism family, or module" in rescue_plan["guidance"]


def test_build_structured_draft_track_rescue_plan_repairs_filtered_unknown_with_raw_hits_and_no_warnings():
    agent = _build_agent_stub(results=[])
    draft = _valid_multistate_structured_draft_with_openfold_bioemu_baseline()
    query_entities = agent._build_structured_draft_grounding_query_entities(draft)
    report = {
        "novelty_risk": "unknown",
        "grounding_confidence": "low",
        "retrieval_hit_count": 9,
        "similar_papers": [],
        "query_entities": query_entities,
        "entity_normalization_warnings": [],
    }

    rescue_plan = agent.build_structured_draft_track_rescue_plan(
        draft,
        report,
    )

    assert rescue_plan["rescue_allowed"] is True
    assert rescue_plan["repair_actions"] == [
        "terminology_normalization",
        "benchmark_concretization",
    ]
    assert "raw hits" in rescue_plan["reason"].lower()
    assert "benchmark framing" in rescue_plan["reason"].lower()
    assert "zero kept hits" in rescue_plan["guidance"].lower()
    assert "named comparator" in rescue_plan["guidance"].lower()
    assert "task, dataset, and metric" in rescue_plan["guidance"].lower()
    assert "weakening the grounding gate" in rescue_plan["guidance"].lower()


def test_build_structured_draft_track_rescue_plan_keeps_lighter_filtered_unknown_raw_hits_on_terminology_only():
    agent = _build_agent_stub(results=[])
    draft = _valid_multistate_structured_draft_with_openfold_bioemu_baseline()
    query_entities = agent._build_structured_draft_grounding_query_entities(draft)
    report = {
        "novelty_risk": "unknown",
        "grounding_confidence": "low",
        "retrieval_hit_count": 4,
        "similar_papers": [],
        "query_entities": query_entities,
        "entity_normalization_warnings": [],
    }

    rescue_plan = agent.build_structured_draft_track_rescue_plan(
        draft,
        report,
    )

    assert rescue_plan["rescue_allowed"] is True
    assert rescue_plan["repair_actions"] == ["terminology_normalization"]
    assert "task, dataset, and metric" not in rescue_plan["guidance"].lower()
    assert (
        "restate the named comparator plus the current benchmark task, dataset, and metric"
        not in rescue_plan["guidance"].lower()
    )


def test_ground_structured_draft_novelty_rejects_cross_domain_generic_overlap_noise():
    agent = _build_agent_stub(
        results=[
            {
                "source": SOURCE_OPENALEX,
                "title": "Retrieval Memory Adapter for Whole Brain Dynamics",
                "abstract": "A retrieval memory adapter improves dynamic fMRI decoding and brain state ranking.",
                "year": 2025,
                "citation_count": 30,
                "url": "https://openalex.org/W-noise",
                "journal": "Neuro Methods",
                "concepts": ["Brain Imaging", "fMRI"],
            },
            {
                "source": SOURCE_OPENALEX,
                "title": "Retrieval Conditioned Local Geometry Adapters for Protein Folding",
                "abstract": "We extend ESMFold with retrieval memory and local geometry adapter components for hard targets.",
                "year": 2025,
                "citation_count": 25,
                "url": "https://openalex.org/W-protein",
                "journal": "Nature Methods",
                "concepts": ["Protein Structure", "Retrieval"],
            },
        ]
    )

    report = agent.ground_structured_draft_novelty(
        _valid_structured_draft(),
        top_k=3,
        domain="protein_structure",
    )

    titles = [paper["title"] for paper in report["similar_papers"]]
    assert "Retrieval Conditioned Local Geometry Adapters for Protein Folding" in titles
    assert "Retrieval Memory Adapter for Whole Brain Dynamics" not in titles
    assert all(paper["anchor_gate_passed"] for paper in report["similar_papers"])


def test_grounding_domain_gate_does_not_apply_protein_multistate_rule_to_climate_domain():
    agent = object.__new__(LibrarianAgent)
    agent.current_domain = "climate_modeling"
    query_entities = {
        "task_phrases": ["protein conformation prediction"],
        "benchmark_phrases": ["apo holo"],
        "task_terms": ["weather", "forecasting"],
        "benchmark_terms": ["weatherbench"],
        "grounding_profile_id": "",
    }
    paper = {
        "title": "WeatherBench Best-of-K Forecast Calibration",
        "abstract": "Coverage-aware best-of-K calibration improves weather forecasting on WeatherBench.",
        "concepts": ["Climate Modeling", "Weather Forecasting"],
        "journal": "Climate Science",
    }

    assert (
        agent._passes_grounding_domain_gate(
            paper,
            domain="climate_modeling",
            query_entities=query_entities,
        )
        is True
    )
