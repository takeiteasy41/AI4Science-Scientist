from workflows.discovery_loop import DiscoveryWorkflow


def test_discovery_workflow_uses_fixed_paper_section_order():
    workflow = object.__new__(DiscoveryWorkflow)

    formatted = workflow._format_final_paper_layout(
        "# Demo Paper\n\n"
        "## Methodology\nMethod body.\n\n"
        "## Related Work\nRelated body.\n\n"
        "## Experiments\nExperiment body.\n\n"
        "## Conclusion\nConclusion body.\n\n"
        "## Introduction\nIntro body.\n"
    )

    intro_idx = formatted.index("## Introduction")
    related_idx = formatted.index("## Related Work")
    method_idx = formatted.index("## Methodology")
    experiments_idx = formatted.index("## Experiments")
    conclusion_idx = formatted.index("## Conclusion")
    references_idx = formatted.index("## References")

    assert intro_idx < related_idx < method_idx < experiments_idx < conclusion_idx < references_idx
