import json

import pytest

import agents.librarian as librarian_module
from agents.judge import TournamentJudgeAgent
from agents.librarian import HybridSearcher, LibrarianAgent
from core.settings import LiteratureSearchConfig


class _RateLimiterStub:
    def is_circuit_open(self, source):
        return False

    def wait_if_needed(self, source):
        return None

    def record_success(self, source):
        return None

    def record_failure(self, source):
        return None


class _HistoryStub:
    def check_duplicate(self, paper):
        return False, None


class _DeduplicatorStub:
    def check_and_add(self, paper):
        return False, "", None


class _PaperConnectorStub:
    source_name = "openalex"

    def __init__(self, papers):
        self.papers = list(papers)

    def is_enabled_for(self, *, search_mode, domain):
        return True

    def search(self, query, *, limit, sort="relevance", domain="unknown"):
        return list(self.papers)


class _HybridSearchRecorder:
    def __init__(self):
        self.calls = []

    def search(self, query, papers, **kwargs):
        self.calls.append({"query": query, "papers": list(papers), **kwargs})
        return [dict(paper, hybrid_score=1.0) for paper in papers]


class _JudgeLLMStub:
    def __init__(self, responses):
        self.responses = dict(responses)

    def chat(self, role, prompt, *, model, **kwargs):
        return json.dumps(self.responses[model])


def _conflicting_rank_searcher(monkeypatch):
    searcher = HybridSearcher()
    monkeypatch.setattr(
        searcher,
        "_compute_bm25",
        lambda query, papers: [(0, 9.0), (1, 1.0)],
    )
    monkeypatch.setattr(
        searcher,
        "_compute_dense",
        lambda query, papers: [(1, 9.0), (0, 1.0)],
    )
    return searcher


def test_hybrid_search_channel_weights_change_conflicting_rrf_order(monkeypatch):
    searcher = _conflicting_rank_searcher(monkeypatch)
    papers = [
        {"title": "BM25 first", "citation_count": 0},
        {"title": "TF-IDF first", "citation_count": 0},
    ]

    bm25_favored = searcher.search(
        "query",
        papers,
        bm25_weight=0.9,
        dense_weight=0.1,
        citation_weight=0.0,
    )
    tfidf_favored = searcher.search(
        "query",
        papers,
        bm25_weight=0.1,
        dense_weight=0.9,
        citation_weight=0.0,
    )

    assert [paper["title"] for paper in bm25_favored] == [
        "BM25 first",
        "TF-IDF first",
    ]
    assert [paper["title"] for paper in tfidf_favored] == [
        "TF-IDF first",
        "BM25 first",
    ]


def test_hybrid_search_equal_default_weights_preserve_legacy_rrf_score_scale(monkeypatch):
    searcher = _conflicting_rank_searcher(monkeypatch)
    papers = [
        {"title": "BM25 first", "citation_count": 0},
        {"title": "TF-IDF first", "citation_count": 0},
    ]

    ranked = searcher.search(
        "query",
        papers,
        bm25_weight=0.4,
        dense_weight=0.4,
        citation_weight=0.0,
    )

    legacy_equal_channel_score = 1.0 / 60 + 1.0 / 61
    assert ranked[0]["hybrid_score"] == pytest.approx(legacy_equal_channel_score)
    assert ranked[1]["hybrid_score"] == pytest.approx(legacy_equal_channel_score)


def _build_active_search_agent():
    papers = [
        {
            "source": "openalex",
            "id": f"W-{index}",
            "title": f"Relevant paper {index}",
            "abstract": "directly relevant evidence",
            "year": 2025,
            "url": f"https://openalex.org/W-{index}",
            "citation_count": index,
        }
        for index in range(10)
    ]
    recorder = _HybridSearchRecorder()
    agent = LibrarianAgent()
    agent.current_domain = "unknown"
    agent.domain_filter = None
    agent.paper_connectors = {"openalex": _PaperConnectorStub(papers)}
    agent.rate_limiter = _RateLimiterStub()
    agent.history = _HistoryStub()
    agent.hybrid_searcher = recorder
    agent.MAX_PARALLEL_WORKERS = 1
    agent._pre_screen_search_candidates = lambda candidates: list(candidates)
    agent._apply_pre_extraction_relevance_gate = (
        lambda topic, candidates: list(candidates)
    )
    agent._select_search_candidates_for_extraction = (
        lambda candidates, top_k: list(candidates)[:top_k]
    )
    return agent, recorder


@pytest.mark.parametrize(
    ("method_name", "expected_parallel"),
    [("_proactive_search", False), ("_parallel_search", True)],
)
def test_active_literature_search_uses_configured_hybrid_weights(
    monkeypatch,
    method_name,
    expected_parallel,
):
    monkeypatch.setattr(LiteratureSearchConfig, "BM25_WEIGHT", 0.7)
    monkeypatch.setattr(LiteratureSearchConfig, "DENSE_WEIGHT", 0.2)
    monkeypatch.setattr(LiteratureSearchConfig, "CITATION_WEIGHT", 0.1)
    monkeypatch.setattr(librarian_module.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(librarian_module, "ProactiveDeduplicator", _DeduplicatorStub)
    agent, recorder = _build_active_search_agent()
    agent.deduplicator = _DeduplicatorStub()

    getattr(agent, method_name)(
        topic="configured ranking",
        min_papers=1,
        max_papers=20,
        search_queries=["configured ranking"],
    )

    assert agent.last_candidate_pressure_report["used_parallel"] is expected_parallel
    assert len(recorder.calls) == 1
    assert recorder.calls[0]["bm25_weight"] == pytest.approx(0.7)
    assert recorder.calls[0]["dense_weight"] == pytest.approx(0.2)
    assert recorder.calls[0]["citation_weight"] == pytest.approx(0.1)


def _judge_payload(winner):
    return {
        "winner": winner,
        "reason": f"model vote for hypothesis {winner}",
        "analysis": [
            {
                "hypothesis": 1,
                "novelty": 10,
                "soundness": 0,
                "feasibility": 0,
                "impact": 0,
                "weighted_score": 10,
            },
            {
                "hypothesis": 2,
                "novelty": 0,
                "soundness": 10,
                "feasibility": 10,
                "impact": 10,
                "weighted_score": 0,
            },
        ],
    }


def test_judge_recomputes_domain_weighted_scores_before_tie_breaking():
    judge = TournamentJudgeAgent()
    judge.voting_models = ["model-a", "model-b"]
    judge.max_parallel_votes = 2
    judge.model_vote_max_retries = 1
    judge.llm = _JudgeLLMStub(
        {
            "model-a": _judge_payload(winner=1),
            "model-b": _judge_payload(winner=2),
        }
    )

    result = judge.select_best(
        goal="select the more defensible hypothesis",
        candidate_summaries=[{}, {}],
        domain_key="protein_structure",
    )

    assert result["votes"] == {1: 1, 2: 1}
    assert result["avg_scores"] == pytest.approx({1: 3.5, 2: 6.5})
    assert result["winner"] == 2
    assert all(
        model_result["weighted_scores"] == pytest.approx({1: 3.5, 2: 6.5})
        for model_result in result["model_results"]
    )


def test_judge_rejects_boolean_winner_instead_of_treating_true_as_one():
    judge = TournamentJudgeAgent()

    normalized = judge._normalize_judge_result(
        {
            "winner": True,
            "reason": "boolean is not a candidate identifier",
            "analysis": [],
        },
        hypothesis_count=2,
        weights=judge.domain_weights["unknown"],
    )

    assert normalized is None


_MISSING = object()


@pytest.mark.parametrize(
    "invalid_score",
    [_MISSING, True, "nan", float("inf"), -1, 11],
    ids=["missing", "bool", "nan", "infinity", "below-range", "above-range"],
)
def test_judge_excludes_invalid_criterion_scores_without_discarding_vote(
    invalid_score,
):
    judge = TournamentJudgeAgent()
    invalid_candidate = {
        "hypothesis": 2,
        "novelty": 5,
        "soundness": 5,
        "feasibility": 5,
        "impact": 5,
        "weighted_score": 10,
    }
    if invalid_score is _MISSING:
        invalid_candidate.pop("soundness")
    else:
        invalid_candidate["soundness"] = invalid_score

    normalized = judge._normalize_judge_result(
        {
            "winner": 2,
            "reason": "vote remains valid",
            "analysis": [
                {
                    "hypothesis": 1,
                    "novelty": 10,
                    "soundness": 0,
                    "feasibility": 0,
                    "impact": 0,
                    "weighted_score": 0,
                },
                invalid_candidate,
            ],
        },
        hypothesis_count=2,
        weights=judge.domain_weights["protein_structure"],
    )

    assert normalized["winner"] == 2
    assert normalized["weighted_scores"] == pytest.approx({1: 3.5})
    assert "weighted_score" not in normalized["analysis"][1]

    winner, votes, avg_scores, _ = judge._aggregate_votes([normalized], 2)
    assert winner == 2
    assert votes == {1: 0, 2: 1}
    assert avg_scores[2] is None
