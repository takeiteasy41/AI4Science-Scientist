from core.hypothesis_stage_brief import (
    build_hypothesis_stage_brief,
    summarize_hypothesis_stage_brief,
)


def test_build_hypothesis_stage_brief_collects_upstream_frames():
    brief = build_hypothesis_stage_brief(
        user_goal="Improve protein structure prediction",
        goal="Improve protein structure prediction with a narrow benchmark-grounded change",
        domain_key="protein_structure",
        domain_context={
            "name": "Protein Structure Prediction",
            "focus": "New architectures/features/training paradigms/dynamic modeling",
            "metrics": "RMSD, TM-score, pLDDT",
            "key_gaps": ["Multi-conformation prediction", "Zero-shot generalization"],
        },
        literature_review="Dominant Methods: retrieval adapters\nOpen Gaps: zero-shot generalization",
        hypothesis_memory_context="Historical hypothesis memory (auxiliary evidence only):\n- Prior winner 1: Keep the claim narrow",
        benchmark_evidence_bundle={
            "resolution_status": "fallback",
            "protocol": {
                "task": "multi_state_structure_prediction",
                "dataset_or_benchmark": "apo_holo_paired_set",
                "metric": "rmsd_mean",
            },
            "selected_target": {
                "model_name": "BioEmu",
                "comparability": "adjacent",
            },
        },
        benchmark_contract_text=(
            "[Benchmark Contract]\n"
            "Task: multi_state_structure_prediction\n"
            "Dataset or benchmark: apo_holo_paired_set\n"
            "Target metric: rmsd_mean"
        ),
    )

    assert brief["goal_frame"]["user_goal"] == "Improve protein structure prediction"
    assert brief["goal_frame"]["goal"].startswith("Improve protein structure prediction")
    assert brief["domain_frame"]["domain_key"] == "protein_structure"
    assert brief["domain_frame"]["domain_name"] == "Protein Structure Prediction"
    assert brief["literature_frame"]["literature_summary"].startswith("Dominant Methods:")
    assert brief["benchmark_frame"]["resolution_status"] == "fallback"
    assert brief["benchmark_frame"]["contract_strength"] == "adjacent"
    assert brief["memory_frame"]["memory_context_text"].startswith(
        "Historical hypothesis memory"
    )
    assert (
        "Do not switch benchmark task family away from multi_state_structure_prediction."
        in brief["generation_guardrails"]["forbidden_drifts"]
    )
    assert (
        "Do not switch benchmark dataset family away from apo_holo_paired_set."
        in brief["generation_guardrails"]["forbidden_drifts"]
    )
    assert (
        "Do not switch benchmark metric family away from rmsd_mean."
        in brief["generation_guardrails"]["forbidden_drifts"]
    )
    assert (
        "Do not replace the comparable baseline family away from BioEmu unless the benchmark contract is re-established."
        in brief["generation_guardrails"]["forbidden_drifts"]
    )
    assert (
        "Define the first MVP success test on multi_state_structure_prediction / apo_holo_paired_set using rmsd_mean."
        in brief["generation_guardrails"]["minimum_mvp_requirements"]
    )
    assert (
        "Name BioEmu as the first MVP comparator, or justify a narrower comparator in the same baseline family."
        in brief["generation_guardrails"]["minimum_mvp_requirements"]
    )
    assert (
        "If the comparator is only adjacent rather than exact, label that status explicitly in the MVP plan."
        in brief["generation_guardrails"]["minimum_mvp_requirements"]
    )
    assert "multi_state_structure_prediction" in brief["generation_guardrails"]["must_preserve_anchors"]
    assert "BioEmu" in brief["generation_guardrails"]["must_preserve_anchors"]


def test_summarize_hypothesis_stage_brief_renders_prompt_compatible_sections():
    brief = build_hypothesis_stage_brief(
        user_goal="Improve protein structure prediction",
        domain_key="protein_structure",
        domain_context={"name": "Protein Structure Prediction", "focus": "Dynamic modeling", "metrics": "RMSD"},
        literature_review="Literature summary",
        hypothesis_memory_context="Prior failures",
        benchmark_contract_text="[Benchmark Contract]\nComparable baseline target: BioEmu",
    )

    summary = summarize_hypothesis_stage_brief(brief)

    assert summary.startswith("[Hypothesis Stage Brief]")
    assert "[Literature Frame]" in summary
    assert "[Historical Hypothesis Memory]" in summary
    assert "[Benchmark Contract]" in summary
    assert "Comparable baseline target: BioEmu" in summary
