from core.paper_section_normalization import normalize_markdown_to_six_sections


def test_normalize_markdown_accepts_top_level_section_headings_without_title():
    payload = normalize_markdown_to_six_sections(
        "\n".join(
            [
                "# Abstract",
                "Abstract body.",
                "",
                "# Introduction",
                "Introduction body.",
                "",
                "# Related Work",
                "Related work body.",
                "",
                "# Methodology",
                "Methodology body.",
                "",
                "# Experiments",
                "Experiments body.",
                "",
                "# Conclusion",
                "Conclusion body.",
                "",
                "# Appendix",
                "Appendix body.",
            ]
        )
    )

    assert payload["title"] == "Untitled Paper"
    assert payload["sections"]["abstract"] == "Abstract body."
    assert payload["sections"]["introduction"] == "Introduction body."
    assert payload["sections"]["related_work"] == "Related work body."
    assert payload["sections"]["methodology"] == "Methodology body."
    assert payload["sections"]["experiments"] == "Experiments body."
    assert payload["sections"]["conclusion"] == "Conclusion body."
    assert payload["appendix_sections"] == [
        {"title": "Appendix Notes", "content": "Appendix body."}
    ]


def test_normalize_markdown_accepts_plain_text_title_before_first_section():
    payload = normalize_markdown_to_six_sections(
        "\n".join(
            [
                "Task-Specific AI4S Discovery With Evidence-Grounded Validation",
                "",
                "## Abstract",
                "Abstract body.",
                "",
                "## Introduction",
                "Introduction body.",
                "",
                "## Related Work",
                "Related work body.",
                "",
                "## Methodology",
                "Methodology body.",
                "",
                "## Experiments",
                "Experiments body.",
                "",
                "## Conclusion",
                "Conclusion body.",
            ]
        )
    )

    assert payload["title"] == (
        "Task-Specific AI4S Discovery With Evidence-Grounded Validation"
    )
    assert payload["sections"]["abstract"] == "Abstract body."
    assert payload["sections"]["conclusion"] == "Conclusion body."


def test_normalize_markdown_keeps_top_level_title_with_section_keywords():
    payload = normalize_markdown_to_six_sections(
        "\n".join(
            [
                "# Experimental Method Validation for AI4S Discovery",
                "",
                "## Abstract",
                "Abstract body.",
                "",
                "## Introduction",
                "Introduction body.",
            ]
        )
    )

    assert payload["title"] == "Experimental Method Validation for AI4S Discovery"
    assert payload["sections"]["abstract"] == "Abstract body."
    assert payload["sections"]["introduction"] == "Introduction body."


def test_normalize_markdown_promotes_embedded_limitations_subsection_from_experiments():
    payload = normalize_markdown_to_six_sections(
        "\n".join(
            [
                "# Paper Title",
                "",
                "## Abstract",
                "Abstract body.",
                "",
                "## Introduction",
                "Introduction body.",
                "",
                "## Related Work",
                "Related work body.",
                "",
                "## Methodology",
                "Methodology body.",
                "",
                "## Experiments",
                "Experiment body.",
                "",
                "### Limitations and Future Work",
                "The evaluation is bounded by the small target set.",
                "",
                "Future work should add uncertainty estimates.",
                "",
                "## Conclusion",
                "Conclusion body.",
            ]
        )
    )

    assert payload["sections"]["experiments"] == "Experiment body."
    assert payload["sections"]["conclusion"] == "Conclusion body."
    assert payload["merged_sources"]["limitations"] == (
        "The evaluation is bounded by the small target set.\n\n"
        "Future work should add uncertainty estimates."
    )


def test_normalize_markdown_does_not_promote_plain_limitations_wording():
    payload = normalize_markdown_to_six_sections(
        "\n".join(
            [
                "# Paper Title",
                "",
                "## Abstract",
                "Abstract body.",
                "",
                "## Introduction",
                "Introduction body.",
                "",
                "## Related Work",
                "Related work body.",
                "",
                "## Methodology",
                "Methodology body.",
                "",
                "## Experiments",
                "Experiment body. Limitations include a small target set.",
                "",
                "## Conclusion",
                "Conclusion body.",
            ]
        )
    )

    assert "Limitations include" in payload["sections"]["experiments"]
    assert payload["merged_sources"]["limitations"] == ""
