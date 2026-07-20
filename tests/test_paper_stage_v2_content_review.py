from core.paper_section_normalization import SIX_SECTION_ORDER
from core.paper_stage_v2.content_review import _collect_actionable_issues


def _base_loaded(
    *,
    paper_plan: dict | None = None,
    draft_grounding: dict | None = None,
    normalized_sections: dict | None = None,
    appendix_text: str = "",
    limitations_text: str = "",
) -> dict:
    return {
        "paper_plan": paper_plan
        or {
            "claim_decisions": [],
            "evidence_decisions": [],
            "figure_requirements": [],
            "known_risks": [],
        },
        "draft_grounding": draft_grounding
        or {
            "sections": [
                {
                    "section_id": section_id,
                    "used_claim_ids": [],
                    "used_evidence_ids": [],
                    "used_figure_ids": [],
                }
                for section_id in SIX_SECTION_ORDER
            ],
            "appendix_stub": {
                "used_claim_ids": [],
                "used_evidence_ids": [],
                "used_figure_ids": [],
            },
            "remaining_risks": [],
        },
        "section_packets": {
            **{section_id: _packet(section_id) for section_id in SIX_SECTION_ORDER},
            "appendix": _packet("appendix"),
        },
        "normalized_sections": normalized_sections
        or {
            section_id: f"{section_id} narrative."
            for section_id in SIX_SECTION_ORDER
        },
        "appendix_text": appendix_text,
        "limitations_text": limitations_text,
        "figure_inventory": {"figure_cards": []},
        "table_inventory": {"table_cards": []},
    }


def _packet(section_id: str) -> dict:
    return {
        "schema_version": "paper_stage_v2_section_source_packet_v1",
        "section_id": section_id,
        "claim_rows": [],
        "evidence_rows": [
            {
                "evidence_id": "metric_1",
                "suggested_sections": ["experiments"],
                "strength_tag": "primary",
            }
        ]
        if section_id == "experiments"
        else [],
        "figure_rows": [],
    }


def test_content_review_allows_duplicate_main_evidence_decisions_and_summary_sections():
    paper_plan = {
        "claim_decisions": [],
        "evidence_decisions": [
            {
                "evidence_id": "metric_1",
                "section_id": "experiments",
                "usage": "main",
            },
        ],
        "figure_requirements": [],
        "known_risks": [],
    }
    loaded = _base_loaded(
        paper_plan=paper_plan,
        draft_grounding={
            "sections": [
                {
                    "section_id": section_id,
                    "used_claim_ids": [],
                    "used_evidence_ids": ["metric_1"]
                    if section_id in {"abstract", "introduction", "experiments", "conclusion"}
                    else [],
                    "used_figure_ids": [],
                }
                for section_id in SIX_SECTION_ORDER
            ],
            "appendix_stub": {
                "used_claim_ids": [],
                "used_evidence_ids": [],
                "used_figure_ids": [],
            },
            "remaining_risks": [],
        },
    )

    assert _collect_actionable_issues({}, loaded) == []


def test_content_review_allows_related_work_to_ground_main_claim_with_paper_hypothesis():
    paper_plan = {
        "claim_decisions": [
            {
                "claim_id": "claim_hypothesis_1",
                "section_id": "introduction",
                "disposition": "main",
            }
        ],
        "evidence_decisions": [
            {
                "evidence_id": "paper_hypothesis",
                "section_id": "related_work",
                "usage": "support_only",
            }
        ],
        "figure_requirements": [],
        "known_risks": [],
    }
    loaded = _base_loaded(
        paper_plan=paper_plan,
        draft_grounding={
            "sections": [
                {
                    "section_id": section_id,
                    "used_claim_ids": ["claim_hypothesis_1"]
                    if section_id == "related_work"
                    else [],
                    "used_evidence_ids": ["paper_hypothesis"]
                    if section_id == "related_work"
                    else [],
                    "used_figure_ids": [],
                }
                for section_id in SIX_SECTION_ORDER
            ],
            "appendix_stub": {
                "used_claim_ids": [],
                "used_evidence_ids": [],
                "used_figure_ids": [],
            },
            "remaining_risks": [],
        },
    )

    assert _collect_actionable_issues({}, loaded) == []


def test_content_review_blocks_control_plane_prose_and_raw_evidence_ids():
    loaded = _base_loaded(
        normalized_sections={
            **{section_id: f"{section_id} narrative." for section_id in SIX_SECTION_ORDER},
            "experiments": (
                "Experiments starts from the frozen source packet: "
                "Experiments packages 1 claims, 27 evidence rows, 1 figures, and 1 tables. "
                "The evidence trace for this section is limited to "
                "final_metric_backbone_only_combined_tm_score_mean / final_metric. "
                "Experiments keeps metric identifiers not rewritten as new measurements "
                "within the frozen package."
            ),
        }
    )

    issues = _collect_actionable_issues({}, loaded)

    hygiene_issues = [
        issue
        for issue in issues
        if issue["category"] == "publication_prose_hygiene"
    ]
    assert len(hygiene_issues) == 1
    issue = hygiene_issues[0]
    assert issue["severity"] == "blocking"
    assert issue["section_id"] == "experiments"
    assert issue["required_action"] == "rewrite_publication_prose"
    assert "frozen source packet" in issue["detail"]
    assert "final_metric_backbone_only_combined_tm_score_mean / final_metric" in issue["detail"]


def test_content_review_blocks_audit_inventory_style_fallback_prose():
    loaded = _base_loaded(
        normalized_sections={
            **{section_id: f"{section_id} narrative." for section_id in SIX_SECTION_ORDER},
            "methodology": (
                "Methodology keeps paper readiness separate from empirical validity. "
                "Methodology keeps claim descriptions auditable without extra assertions. "
                "The section objective is to describe the time-split memory construction. "
                "The prose uses the approved artifact inventory only as bounded support."
            ),
        }
    )

    issues = _collect_actionable_issues({}, loaded)

    hygiene_issues = [
        issue
        for issue in issues
        if issue["category"] == "publication_prose_hygiene"
    ]
    assert len(hygiene_issues) == 1
    issue = hygiene_issues[0]
    assert issue["severity"] == "blocking"
    assert issue["section_id"] == "methodology"
    assert issue["required_action"] == "rewrite_publication_prose"
    assert "paper readiness" in issue["detail"]
    assert "section objective" in issue["detail"]
    assert "artifact inventory" in issue["detail"]


def test_content_review_blocks_synthetic_citation_support_and_appendix_audit_prose():
    loaded = _base_loaded(
        normalized_sections={
            **{section_id: f"{section_id} narrative." for section_id in SIX_SECTION_ORDER},
            "methodology": (
                "The method uses a sparse local geometric memory to add pairwise bias "
                "without converting the run into a template-search system.\n\n"
                "Citation support: [@doi_10.1006_jmbi.2001.4580]"
            ),
        },
        appendix_text=(
            "Used only the appendix packet and the appendix_stub_plan as a lightweight "
            "provenance stub anchored by the approved appendix reproducibility table; "
            "no new scientific claims were introduced."
        ),
        limitations_text=(
            "Several limitations are explicit in the frozen evidence package, including "
            "the small target count and missing repeated-seed analysis."
        ),
    )

    issues = _collect_actionable_issues({}, loaded)

    hygiene_issues = [
        issue
        for issue in issues
        if issue["category"] == "publication_prose_hygiene"
    ]
    assert len(hygiene_issues) == 3
    issue_details = "\n".join(issue["detail"] for issue in hygiene_issues)
    assert "citation support:" in issue_details
    assert "frozen evidence package" in issue_details
    assert "appendix packet" in issue_details
    assert "no new scientific claims were introduced" in issue_details
    assert all(issue["severity"] == "blocking" for issue in hygiene_issues)
    assert all(
        issue["required_action"] == "rewrite_publication_prose"
        for issue in hygiene_issues
    )


def test_content_review_allows_paper_style_metric_language():
    loaded = _base_loaded(
        normalized_sections={
            **{section_id: f"{section_id} narrative." for section_id in SIX_SECTION_ORDER},
            "experiments": (
                "The retrieval-augmented ESMFold model improves combined TM-score on "
                "the homology-filtered test set while retaining the backbone-only "
                "control as a conservative baseline. The analysis reports the CASP14 "
                "subset separately because its effect is mixed."
            ),
        }
    )

    assert _collect_actionable_issues({}, loaded) == []
