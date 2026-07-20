import agents.librarian as librarian


def test_discover_wizwand_benchmark_urls_ranks_protocol_aligned_entries_first(monkeypatch):
    protocol = {
        "domain": "protein_structure",
        "task": "multi_state_structure_prediction",
        "dataset_or_benchmark": "apo_holo_paired_set",
        "metric": "rmsd_mean",
    }

    def fake_fetch(api_path):
        if "taskSlug=protein-conformational-sampling" in api_path:
            return {
                "data": {
                    "benchmarks": [
                        {
                            "slug": "protein-conformational-sampling-on-apo-holo-paired-set",
                            "name": "Protein conformational sampling on apo/holo paired set",
                            "description": "Best-of-K conformer recovery with RMSD.",
                            "taskName": "Protein conformational sampling",
                            "datasetName": "apo holo paired set",
                            "metricKey": "RMSD",
                            "results": 6,
                        },
                        {
                            "slug": "protein-structure-prediction-on-cameo-18-low-confidence-targets-test",
                            "name": "Protein structure prediction on CAMEO 18 low-confidence targets (test)",
                            "description": "Single-state structure prediction.",
                            "taskName": "Protein structure prediction",
                            "datasetName": "CAMEO 18 low-confidence targets (test)",
                            "metricKey": "TM-score",
                            "results": 10,
                        },
                    ]
                }
            }
        return {"data": {"benchmarks": []}}

    monkeypatch.setattr(librarian, "_fetch_wizwand_api_json", fake_fetch)

    urls = librarian._discover_wizwand_benchmark_urls(
        user_goal="Predict alternative monomer conformations.",
        benchmark_protocol=protocol,
        literature_review="best-of-K coverage over apo/holo conformer sets",
    )

    assert urls
    assert (
        urls[0]
        == "https://www.wizwand.com/sota/protein-conformational-sampling-on-apo-holo-paired-set"
    )
    assert (
        "https://www.wizwand.com/sota/protein-structure-prediction-on-cameo-18-low-confidence-targets-test"
        in urls
    )


def test_wizwand_discovery_scoring_demotes_reconstruction_for_multistate():
    protocol = {
        "domain": "protein_structure",
        "task": "multi_state_structure_prediction",
        "dataset_or_benchmark": "apo_holo_paired_set",
        "metric": "rmsd_mean",
    }
    aligned_entry = {
        "slug": "protein-conformation-generation-on-md-cath-320k-1-0-500-conformations",
        "taskName": "Protein Conformation Generation",
        "datasetName": "md-cath 320k 1 0 500 conformations",
        "metricKey": "Pairwise RMSD",
        "results": 5,
    }
    reconstruction_entry = {
        "slug": "protein-reconstruction-on-cameo-512-samples",
        "taskName": "Protein Reconstruction",
        "datasetName": "CAMEO 512 samples",
        "metricKey": "RMSD",
        "results": 50,
    }

    assert librarian._score_wizwand_benchmark_discovery_entry(
        aligned_entry,
        benchmark_protocol=protocol,
    ) < librarian._score_wizwand_benchmark_discovery_entry(
        reconstruction_entry,
        benchmark_protocol=protocol,
    )


def test_search_wizwand_candidates_uses_broad_discovery_after_shortlist_miss(monkeypatch):
    protocol = {
        "domain": "protein_structure",
        "task": "multi_state_structure_prediction",
        "dataset_or_benchmark": "apo_holo_paired_set",
        "metric": "rmsd_mean",
    }

    monkeypatch.setattr(
        librarian,
        "_build_wizwand_shortlist_urls",
        lambda **kwargs: (
            "https://www.wizwand.com/sota/protein-conformational-sampling-on-missing-benchmark",
        ),
    )
    monkeypatch.setattr(
        librarian,
        "_discover_wizwand_benchmark_urls",
        lambda **kwargs: (
            "https://www.wizwand.com/sota/protein-conformational-sampling-on-apo-holo-paired-set",
        ),
    )

    def fake_extract(page_url, benchmark_protocol=None):
        if "apo-holo-paired-set" not in page_url:
            return []
        return [
            {
                "model_name": "Recovered Broad Discovery Baseline",
                "score": 1.73,
                "metric": "rmsd_mean",
                "dataset": "apo_holo_paired_set",
                "split": "",
                "source_type": "structured_leaderboard",
                "source_url": page_url,
                "paper_doi": "",
                "table_locator": "wizwand_initial_results",
                "raw_evidence_excerpt": "RMSD on apo/holo paired set",
                "comparability": "exact",
                "confidence": "medium",
            }
        ]

    monkeypatch.setattr(
        librarian,
        "_extract_wizwand_candidates_from_page",
        fake_extract,
    )

    candidates = librarian.search_wizwand_benchmark_candidates(
        user_goal="Predict alternative conformations.",
        domain="protein_structure",
        benchmark_protocol=protocol,
        literature_review="best-of-K coverage over apo/holo conformer sets",
        extraction_db={},
    )

    assert len(candidates) == 1
    assert candidates[0]["model_name"] == "Recovered Broad Discovery Baseline"
    assert candidates[0]["dataset"] == "apo_holo_paired_set"
    assert "apo-holo-paired-set" in candidates[0]["source_url"]


def test_wizwand_task_slug_aliases_include_conformation_generation_for_multistate():
    protocol = {
        "domain": "protein_structure",
        "task": "multi_state_structure_prediction",
        "dataset_or_benchmark": "apo_holo_paired_set",
        "metric": "rmsd_mean",
    }

    task_slugs = librarian._iter_wizwand_task_slug_candidates(protocol)

    assert "protein-conformation-generation" in task_slugs


def test_wizwand_metric_semantic_confidence_prefers_plain_rmsd_over_jsd_or_correlation():
    assert (
        librarian._score_wizwand_metric_semantic_confidence(
            "rmsd_mean",
            "Pairwise RMSD",
        )
        == "medium"
    )
    assert (
        librarian._score_wizwand_metric_semantic_confidence(
            "rmsd_mean",
            "Pairwise RMSD JSD",
        )
        == "low"
    )
    assert (
        librarian._score_wizwand_metric_semantic_confidence(
            "rmsd_mean",
            "Pairwise RMSD (Pearson r)",
        )
        == "low"
    )


def test_extract_wizwand_candidates_demotes_reconstruction_confidence_for_multistate(
    monkeypatch,
):
    protocol = {
        "domain": "protein_structure",
        "task": "multi_state_structure_prediction",
        "dataset_or_benchmark": "apo_holo_paired_set",
        "metric": "rmsd_mean",
    }

    monkeypatch.setattr(librarian, "_fetch_wizwand_page_html", lambda page_url: "html")

    def fake_initial_results(page_html):
        return {
            "taskName": "Protein Reconstruction",
            "metrics": [
                {
                    "name": "RMSD",
                }
            ],
            "rows": [
                {
                    "methodName": "ESM3",
                    "metricValues": {
                        "RMSD": 0.86,
                    },
                }
            ],
        }

    monkeypatch.setattr(
        librarian,
        "_extract_wizwand_initial_results_payload",
        fake_initial_results,
    )
    monkeypatch.setattr(
        librarian,
        "_normalize_wizwand_dataset_name",
        lambda page_url: "cameo_512_samples",
    )

    candidates = librarian._extract_wizwand_candidates_from_page(
        page_url="https://www.wizwand.com/sota/protein-reconstruction-on-cameo-512-samples",
        benchmark_protocol=protocol,
    )

    assert len(candidates) == 1
    assert candidates[0]["model_name"] == "ESM3"
    assert candidates[0]["confidence"] == "low"
