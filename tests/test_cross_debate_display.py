from agents.cross_debate import CrossDebateAgent


def test_cross_debate_humanizes_zero_based_hypothesis_references():
    agent = CrossDebateAgent()
    agent._request_cross_debate_analysis = lambda prompt: {
        "comparison": "Hypothesis 0 is stronger than Hypothesis 2, while Hypothesis 3 is out of range.",
        "pairwise_analysis": [],
        "best_for_scenarios": {"overall_best": 0},
        "complementary_pairs": [],
        "ranking": [0, 2, 1],
        "key_insights": [
            "Hypothesis 0 has the cleanest benchmark hygiene.",
            "Hypothesis 2 is the most original.",
        ],
    }

    result = agent.debate_all_hypotheses(
        hypotheses=["h1", "h2", "h3"],
        quality_reports=[],
        previous_debates="",
        domain_key="protein_structure",
    )

    assert "Hypothesis 1" in result["comparison"]
    assert "Hypothesis 3" in result["comparison"]
    assert "Hypothesis 4" not in result["comparison"]
    assert result["key_insights"][0].startswith("Hypothesis 1")
    assert result["key_insights"][1].startswith("Hypothesis 3")
