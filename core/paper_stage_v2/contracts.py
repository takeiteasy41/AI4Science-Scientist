from __future__ import annotations

from typing import Any, NotRequired, TypedDict


PAPER_STAGE_V2_IMPL = "multimodal_v2"
PAPER_STAGE_V2_REASON_SCAFFOLD_ONLY = "paper_stage_v2_scaffold_only"
PAPER_STAGE_V2_REASON_FAIL_CLOSED = "paper_stage_v2_fail_closed"
PAPER_STAGE_V2_MANIFEST_SCHEMA_VERSION = "paper_stage_v2_manifest_v1"
PAPER_STAGE_V2_IO_CONTRACT_SCHEMA_VERSION = "paper_stage_v2_io_contract_v1"
PAPER_STAGE_V2_STATUS_SCHEMA_VERSION = "paper_stage_v2_status_v1"
PAPER_STAGE_V2_AUDIT_SCHEMA_VERSION = "paper_stage_v2_audit_v1"
PAPER_STAGE_V2_SUBFLOW_SCHEMA_VERSION = "paper_stage_v2_subflows_v1"
PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION = "paper_stage_v2_bundle_v1"
PAPER_STAGE_V2_REQUEST_SCHEMA_VERSION = "paper_stage_v2_request_v1"
PAPER_STAGE_V2_INPUT_SNAPSHOT_SCHEMA_VERSION = "paper_stage_v2_input_snapshot_v1"
PAPER_STAGE_V2_INPUT_SUMMARY_SCHEMA_VERSION = "paper_stage_v2_input_summary_v1"
PAPER_STAGE_V2_SUBMISSION_READINESS_CONTRACT_SCHEMA_VERSION = (
    "paper_stage_v2_submission_readiness_contract_v1"
)
PAPER_STAGE_V2_REFERENCE_EXEMPLAR_PROFILE_SCHEMA_VERSION = (
    "paper_stage_v2_reference_exemplar_profile_v1"
)
PAPER_STAGE_V2_PAPER_STAGE_POLICY_SCHEMA_VERSION = (
    "paper_stage_v2_paper_stage_policy_v1"
)
PAPER_STAGE_V2_VENUE_PROFILE_SCHEMA_VERSION = (
    "paper_stage_v2_venue_profile_v1"
)
PAPER_PACKAGE_MANIFEST_SCHEMA_VERSION = "paper_package_manifest_v1"
PAPER_PACKAGE_REGISTRY_SCHEMA_VERSION = "paper_package_registry_v1"
PAPER_PACKAGE_CLAIM_GRAPH_SCHEMA_VERSION = "paper_package_claim_graph_v1"
PAPER_PACKAGE_ARTIFACT_PLAN_SCHEMA_VERSION = "paper_package_artifact_plan_v1"
PAPER_STAGE_V2_IMPLEMENTATION_FORMULA_INVENTORY_SCHEMA_VERSION = (
    "paper_stage_v2_implementation_formula_inventory_v1"
)
PAPER_STAGE_V2_WRITEUP_INPUTS_MANIFEST_SCHEMA_VERSION = (
    "paper_stage_v2_writeup_inputs_manifest_v1"
)
PAPER_STAGE_V2_PAPER_CONTEXT_COMPACT_SCHEMA_VERSION = (
    "paper_stage_v2_paper_context_compact_v1"
)
PAPER_STAGE_V2_CLAIM_INDEX_SCHEMA_VERSION = "paper_stage_v2_claim_index_v1"
PAPER_STAGE_V2_EVIDENCE_INDEX_SCHEMA_VERSION = "paper_stage_v2_evidence_index_v1"
PAPER_STAGE_V2_FIGURE_INVENTORY_SCHEMA_VERSION = (
    "paper_stage_v2_figure_inventory_v1"
)
PAPER_STAGE_V2_TABLE_INVENTORY_SCHEMA_VERSION = (
    "paper_stage_v2_table_inventory_v1"
)
PAPER_STAGE_V2_ARTIFACT_VISUAL_QA_SCHEMA_VERSION = (
    "paper_stage_v2_artifact_visual_qa_v1"
)
PAPER_STAGE_V2_REFERENCE_LAYOUT_PROFILE_SCHEMA_VERSION = (
    "paper_stage_v2_reference_layout_profile_v1"
)
PAPER_STAGE_V2_SECTION_SOURCE_PACKET_SCHEMA_VERSION = (
    "paper_stage_v2_section_source_packet_v1"
)
PAPER_STAGE_V2_PLANNER_INPUT_BUNDLE_SCHEMA_VERSION = (
    "paper_stage_v2_planner_input_bundle_v1"
)
PAPER_STAGE_V2_CITATION_PLANNING_BUNDLE_SCHEMA_VERSION = (
    "paper_stage_v2_citation_planning_bundle_v1"
)
PAPER_STAGE_V2_WRITER_DRAFT_BUNDLE_SCHEMA_VERSION = (
    "paper_stage_v2_writer_draft_bundle_v1"
)
PAPER_STAGE_V2_WRITER_NORMALIZATION_BUNDLE_SCHEMA_VERSION = (
    "paper_stage_v2_writer_normalization_bundle_v1"
)
PAPER_STAGE_V2_CITATION_VERIFICATION_BUNDLE_SCHEMA_VERSION = (
    "paper_stage_v2_citation_verification_bundle_v1"
)
PAPER_STAGE_V2_CONTENT_REVIEW_BUNDLE_SCHEMA_VERSION = (
    "paper_stage_v2_content_review_bundle_v1"
)
PAPER_STAGE_V2_PAPER_PLAN_SCHEMA_VERSION = "paper_stage_v2_paper_plan_v2"
PAPER_STAGE_V2_CITATION_CANDIDATE_SET_SCHEMA_VERSION = (
    "paper_stage_v2_citation_candidate_set_v1"
)
PAPER_STAGE_V2_DRAFT_GROUNDING_SCHEMA_VERSION = (
    "paper_stage_v2_draft_grounding_v1"
)
PAPER_STAGE_V2_WRITER_NORMALIZATION_RECORD_SCHEMA_VERSION = (
    "paper_stage_v2_writer_normalization_record_v1"
)
PAPER_STAGE_V2_CITATION_VERIFICATION_VERDICT_SCHEMA_VERSION = (
    "paper_stage_v2_citation_verification_verdict_v1"
)
PAPER_STAGE_V2_CITATION_REBALANCE_PLAN_SCHEMA_VERSION = (
    "paper_stage_v2_citation_rebalance_plan_v1"
)
PAPER_STAGE_V2_CONTENT_REVIEW_VERDICT_SCHEMA_VERSION = (
    "paper_stage_v2_content_review_verdict_v1"
)
PAPER_STAGE_V2_CONTENT_REVIEW_ISSUE_PACKET_SCHEMA_VERSION = (
    "paper_stage_v2_content_review_issue_packet_v1"
)
PAPER_STAGE_V2_CONTENT_REVIEW_PATCH_CONTRACT_SCHEMA_VERSION = (
    "paper_stage_v2_content_review_patch_contract_v1"
)
PAPER_STAGE_V2_PROMOTE_RECORD_SCHEMA_VERSION = "paper_stage_v2_promote_record_v1"
PAPER_STAGE_V2_COMPILE_RECORD_SCHEMA_VERSION = "paper_stage_v2_compile_record_v2"
PAPER_STAGE_V2_EXACT_PAGE_AGGREGATE_MAX_RATIO = 1.05
PAPER_STAGE_V2_VISUAL_PLACEMENT_CONTRACT_SCHEMA_VERSION = (
    "paper_stage_v2_visual_placement_v1"
)
PAPER_STAGE_V2_PAGE_BUDGET_RECORD_SCHEMA_VERSION = (
    "paper_stage_v2_page_budget_record_v1"
)
PAPER_STAGE_V2_LIGHT_CONTENT_REVIEW_VERDICT_SCHEMA_VERSION = (
    "paper_stage_v2_light_content_review_verdict_v1"
)
PAPER_STAGE_V2_LIGHT_CONTENT_REVIEW_ISSUE_PACKET_SCHEMA_VERSION = (
    "paper_stage_v2_light_content_review_issue_packet_v1"
)
PAPER_STAGE_V2_RENDER_MANIFEST_SCHEMA_VERSION = "paper_stage_v2_render_manifest_v1"
PAPER_STAGE_V2_PAGE_INDEX_SCHEMA_VERSION = "paper_stage_v2_page_index_v1"
PAPER_STAGE_V2_PDF_REVIEW_VERDICT_SCHEMA_VERSION = (
    "paper_stage_v2_pdf_review_verdict_v1"
)
PAPER_STAGE_V2_PDF_REVIEW_ISSUE_PACKET_SCHEMA_VERSION = (
    "paper_stage_v2_pdf_review_issue_packet_v1"
)
PAPER_STAGE_V2_REVIEW_BLOCKED_PATCH_RECORD_SCHEMA_VERSION = (
    "paper_stage_v2_review_blocked_patch_record_v1"
)
PAPER_STAGE_V2_REVIEW_BLOCKED_PATCH_CONTRACT_SCHEMA_VERSION = (
    "paper_stage_v2_review_blocked_patch_contract_v1"
)
PAPER_STAGE_V2_ROUTE_AUDIT_SCHEMA_VERSION = "paper_stage_v2_route_audit_v1"
PAPER_STAGE_V2_PUBLISH_GATE_SCHEMA_VERSION = "paper_stage_v2_publish_gate_v1"
PAPER_STAGE_V2_A_BLOCK_CONTRACT_SCHEMA_VERSION = "paper_stage_v2_a_block_contract_v1"


class PaperStageV2Request(TypedDict, total=False):
    goal: str
    hypothesis: str
    domain: str
    domain_metadata: dict
    experiment_id: str
    experiment_results: dict
    final_objective_summary: dict
    paper_markdown_path: str


class PaperStageV2Paths(TypedDict, total=False):
    repo_root: str
    output_root: str
    project_dir: str
    stage_dir: str
    planner_dir: str
    inputs_dir: str
    bundles_dir: str
    reviews_dir: str
    render_dir: str
    audit_dir: str
    writeup_inputs_dir: str
    copied_artifacts_dir: str
    figures_dir: str
    figure_cards_dir: str
    paper_path: str
    paper_tex_path: str
    promote_record_path: str
    compile_record_path: str
    pdf_path: str
    manifest_path: str
    status_path: str
    audit_path: str
    subflows_path: str
    io_contract_path: str
    request_path: str
    input_snapshot_path: str
    input_summary_path: str
    submission_readiness_contract_path: str
    reference_exemplar_profile_path: str
    paper_stage_policy_path: str
    venue_profile_path: str
    final_closure_path: str
    experiment_materials_handoff_path: str
    writeup_inputs_manifest_path: str
    writeup_inputs_paper_context_path: str
    writeup_inputs_claim_index_path: str
    writeup_inputs_evidence_index_path: str
    writeup_inputs_figure_inventory_path: str
    writeup_inputs_table_inventory_path: str
    writeup_inputs_reference_layout_profile_path: str
    writeup_inputs_section_packets_dir: str
    writeup_inputs_abstract_packet_path: str
    writeup_inputs_introduction_packet_path: str
    writeup_inputs_related_work_packet_path: str
    writeup_inputs_methodology_packet_path: str
    writeup_inputs_experiments_packet_path: str
    writeup_inputs_conclusion_packet_path: str
    writeup_inputs_appendix_packet_path: str
    paper_package_manifest_path: str
    paper_package_registry_path: str
    paper_package_claim_graph_path: str
    implementation_formula_inventory_path: str
    paper_package_artifact_plan_path: str
    claim_graph_path: str
    artifact_plan_path: str
    governance_bundle_path: str
    evidence_packaging_bundle_path: str
    artifact_planning_bundle_path: str
    artifact_preparation_bundle_path: str
    artifact_planner_adapter_input_path: str
    artifact_planner_adapter_prompt_path: str
    artifact_planner_adapter_schema_path: str
    artifact_planner_adapter_output_path: str
    artifact_planner_adapter_parsed_output_path: str
    artifact_planner_adapter_stdout_path: str
    artifact_planner_adapter_stderr_path: str
    artifact_planner_adapter_events_path: str
    artifact_planner_adapter_status_path: str
    artifact_review_adapter_input_path: str
    artifact_review_adapter_prompt_path: str
    artifact_review_adapter_schema_path: str
    artifact_review_adapter_output_path: str
    artifact_review_adapter_parsed_output_path: str
    artifact_review_adapter_stdout_path: str
    artifact_review_adapter_stderr_path: str
    artifact_review_adapter_events_path: str
    artifact_review_adapter_status_path: str
    paper_figure_data_path: str
    figure_manifest_path: str
    figure_review_path: str
    artifact_visual_qa_path: str
    figure_cards_manifest_path: str
    codex_method_figure_prompt_path: str
    codex_method_figure_output_path: str
    codex_method_figure_status_path: str
    main_method_figure_svg_path: str
    main_method_figure_png_path: str
    plot_bundle_path: str
    writeup_inputs_bundle_path: str
    hash_refresh_bundle_path: str
    planner_input_bundle_path: str
    citation_planning_bundle_path: str
    writer_draft_bundle_path: str
    writer_normalization_bundle_path: str
    citation_verification_bundle_path: str
    content_review_full_bundle_path: str
    citation_verification_verdict_path: str
    citation_rebalance_plan_path: str
    content_review_bundle_path: str
    content_review_verdict_path: str
    content_review_issue_packet_path: str
    content_review_patch_contract_path: str
    promote_bundle_path: str
    compile_bundle_path: str
    page_budget_bundle_path: str
    page_budget_record_path: str
    light_content_review_bundle_path: str
    light_content_review_verdict_path: str
    light_content_review_issue_packet_path: str
    render_capture_bundle_path: str
    render_manifest_path: str
    page_index_path: str
    render_page_images_dir: str
    pdf_review_bundle_path: str
    pdf_review_verdict_path: str
    pdf_review_issue_packet_path: str
    review_blocked_patch_bundle_path: str
    review_blocked_patch_record_path: str
    review_blocked_patch_contract_path: str
    route_audit_bundle_path: str
    route_audit_path: str
    publish_bundle_path: str
    publish_gate_path: str
    paper_plan_path: str
    citation_candidate_set_path: str
    paper_codex_v2_raw_path: str
    writer_normalization_record_path: str
    writer_normalization_preview_tex_path: str
    paper_codex_v2_path: str
    paper_codex_v2_grounding_path: str
    codex_planner_prompt_path: str
    codex_planner_raw_output_path: str
    codex_planner_output_path: str
    codex_planner_status_path: str
    codex_writer_prompt_path: str
    codex_writer_output_path: str
    codex_writer_status_path: str


class PaperStageV2SubflowState(TypedDict, total=False):
    subflow_id: str
    display_name: str
    phase_kind: str
    status: str
    started_at: str
    finished_at: str
    inputs_ready: bool
    outputs_present: bool
    implemented: bool
    notes: list[str]
    bundle_file: str
    status_file: str
    output_files: list[str]


class PaperStageV2StatusPayload(TypedDict, total=False):
    schema_version: str
    paper_stage_impl: str
    success: bool
    reason: str
    published: bool
    project_dir: str
    paper_path: str
    paper_source_mode: str
    pdf_path: str
    manifest_path: str
    subflow_status_path: str
    io_contract_path: str
    counts: dict
    current_phase: str
    implemented_subflows: list[str]
    promote_status: str
    promote_blocked_reason: str
    page_budget_status: str
    page_budget_blocked_reason: str
    light_content_review_status: str
    light_content_review_blocked_reason: str
    render_capture_status: str
    pdf_review_status: str
    review_blocked_patch_record_path: str
    review_blocked_patch_contract_path: str
    route_audit_path: str
    publish_bundle_path: str
    route_audit_status: str
    publish_gate_path: str
    gate_decision: str
    publish_blocked_reason: str
    publish_blocking_issue_count: int
    terminal_report: dict
    notes: list[str]


class PaperStageV2AuditPayload(TypedDict, total=False):
    schema_version: str
    paper_stage_impl: str
    success: bool
    reason: str
    published: bool
    current_phase: str
    timeline: list[dict]
    subflow_status_path: str
    io_contract_path: str
    review_blocked_patch_record_path: str
    review_blocked_patch_contract_path: str
    route_audit_path: str
    publish_bundle_path: str
    route_audit_status: str
    publish_gate_path: str
    gate_decision: str
    publish_blocked_reason: str
    publish_blocking_issue_count: int
    terminal_report: dict
    route_audit: dict
    notes: list[str]


class PaperStageV2IOContractPayload(TypedDict, total=False):
    schema_version: str
    paper_stage_impl: str
    subflow_count: int
    subflows: list[dict]


class _SubflowSpec(TypedDict):
    subflow_id: str
    display_name: str
    bundle_key: str
    input_dependencies: list[str]
    conditional_input_dependencies: NotRequired[list[str]]
    expected_outputs: list[str]
    conditional_expected_outputs: NotRequired[list[str]]
    auxiliary_bundle_keys: NotRequired[list[str]]


class _ABlockCompatibilityMirrorSpec(TypedDict):
    subflow_id: str
    display_name: str
    bundle_key: str
    canonical_owner_subflow_id: str
    canonical_owner_output_key: str
    compatibility_output_key: str
    compatibility_status: str
    legacy_external_visibility: str
    status_row_scope: str
    removal_condition: str


SYSTEM_SUBFLOW_SPECS: tuple[dict[str, str], ...] = (
    {
        "subflow_id": "stage_bootstrap",
        "display_name": "stage bootstrap",
    },
    {
        "subflow_id": "io_contract_materialization",
        "display_name": "io contract materialization",
    },
)


A_BLOCK_EXTERNAL_SUBFLOW_ORDER: tuple[str, ...] = (
    "evidence_packaging",
    "artifact_preparation",
    "writeup_input_materialization",
)
A_BLOCK_CANONICAL_REPLACEMENT_FIELDS: dict[str, list[str]] = {
    "artifact_plan": [
        "paper_stage_v2_artifact_plan_path",
        "paper_stage_v2_a_block_canonical_paths.artifact_plan_path",
    ],
    "artifact_preparation_bundle": [
        "paper_stage_v2_artifact_preparation_bundle_path",
        "paper_stage_v2_a_block_canonical_paths.artifact_preparation_bundle_path",
    ],
    "writeup_input_freeze_metadata": [
        "writeup_inputs_bundle.json.freeze_metadata",
        "writeup_inputs_manifest.json.writeup_input_materialization_freeze",
        "paper_stage_v2_a_block_canonical_paths.writeup_inputs_bundle_path",
        "paper_stage_v2_a_block_canonical_paths.writeup_inputs_manifest_path",
    ],
}
A_BLOCK_COMPATIBILITY_REMOVAL_CANDIDATES: tuple[dict[str, Any], ...] = (
    {
        "legacy_dependency": "paper_stage_v2_paper_package_artifact_plan_path",
        "legacy_artifact": "paper_package_artifact_plan.json",
        "canonical_replacement_fields": A_BLOCK_CANONICAL_REPLACEMENT_FIELDS[
            "artifact_plan"
        ],
        "canonical_owner_subflow_id": "artifact_preparation",
        "removal_condition": (
            "No downstream caller reads paper_stage_v2_paper_package_artifact_plan_path "
            "or paper_package_artifact_plan.json as an artifact-preparation source."
        ),
    },
    {
        "legacy_dependency": "artifact_planning_bundle_path",
        "legacy_artifact": "paper_stage_v2/bundles/artifact_planning_bundle.json",
        "canonical_replacement_fields": A_BLOCK_CANONICAL_REPLACEMENT_FIELDS[
            "artifact_preparation_bundle"
        ],
        "canonical_owner_subflow_id": "artifact_preparation",
        "removal_condition": (
            "No downstream caller reads artifact_planning_bundle.json instead of "
            "artifact_preparation_bundle.json."
        ),
    },
    {
        "legacy_dependency": "plot_bundle_path",
        "legacy_artifact": "paper_stage_v2/bundles/plot_bundle.json",
        "canonical_replacement_fields": A_BLOCK_CANONICAL_REPLACEMENT_FIELDS[
            "artifact_preparation_bundle"
        ],
        "canonical_owner_subflow_id": "artifact_preparation",
        "removal_condition": (
            "No downstream caller reads plot_bundle.json instead of "
            "artifact_preparation_bundle.json and canonical visual artifacts."
        ),
    },
    {
        "legacy_dependency": "paper_stage_v2_hash_refresh_bundle_path",
        "legacy_artifact": "paper_stage_v2/bundles/hash_refresh_bundle.json",
        "canonical_replacement_fields": A_BLOCK_CANONICAL_REPLACEMENT_FIELDS[
            "writeup_input_freeze_metadata"
        ],
        "canonical_owner_subflow_id": "writeup_input_materialization",
        "removal_condition": (
            "No downstream caller reads paper_stage_v2_hash_refresh_bundle_path "
            "or hash_refresh_bundle.json instead of writeup_input_materialization "
            "freeze metadata."
        ),
    },
)
A_BLOCK_COMPATIBILITY_INTERNAL_CONSUMERS: dict[str, list[dict[str, Any]]] = {
    "paper_stage_v2_paper_package_artifact_plan_path": [
        {
            "consumer_scope": "artifact_preparation_internal_compatibility_audit",
            "consumer_file": "core/paper_stage_v2/artifact_planning.py",
            "consumer_reason": (
                "Record the temporary paper_package_artifact_plan.json mirror "
                "as an audit-only compatibility source when present."
            ),
            "blocks_a_block_done": False,
        },
        {
            "consumer_scope": "writeup_input_materialization_compatibility_source",
            "consumer_file": "core/paper_stage_v2/writeup_inputs.py",
            "consumer_reason": (
                "Track compatibility source hashes while writeup materialization "
                "freezes canonical artifact_preparation outputs."
            ),
            "blocks_a_block_done": False,
        },
        {
            "consumer_scope": "runner_result_manifest_compatibility_pointer",
            "consumer_file": "core/paper_stage_v2/runner.py",
            "consumer_reason": (
                "Expose the legacy path as a compatibility pointer in result and "
                "manifest payloads."
            ),
            "blocks_a_block_done": False,
        },
    ],
    "artifact_planning_bundle_path": [
        {
            "consumer_scope": "artifact_preparation_internal_compatibility_audit",
            "consumer_file": "core/paper_stage_v2/artifact_planning.py",
            "consumer_reason": (
                "Record the temporary artifact_planning_bundle.json mirror as an "
                "audit-only compatibility source; canonical validation is owned by "
                "artifact_preparation_bundle.json."
            ),
            "blocks_a_block_done": False,
        },
        {
            "consumer_scope": "writeup_input_materialization_compatibility_source",
            "consumer_file": "core/paper_stage_v2/writeup_inputs.py",
            "consumer_reason": (
                "Track the legacy planning bundle as a compatibility source, not "
                "as the canonical artifact-preparation contract."
            ),
            "blocks_a_block_done": False,
        },
    ],
    "plot_bundle_path": [
        {
            "consumer_scope": "artifact_preparation_internal_compatibility_audit",
            "consumer_file": "core/paper_stage_v2/artifact_planning.py",
            "consumer_reason": (
                "Record the temporary plot_bundle.json mirror as an audit-only "
                "compatibility source; canonical validation is owned by "
                "artifact_preparation_bundle.json."
            ),
            "blocks_a_block_done": False,
        },
        {
            "consumer_scope": "runner_manifest_compatibility_pointer",
            "consumer_file": "core/paper_stage_v2/runner.py",
            "consumer_reason": (
                "Expose plot_bundle_path under compatibility_bundle_paths rather "
                "than canonical bundle_paths."
            ),
            "blocks_a_block_done": False,
        },
    ],
    "paper_stage_v2_hash_refresh_bundle_path": [
        {
            "consumer_scope": "writeup_input_materialization_compatibility_output",
            "consumer_file": "core/paper_stage_v2/writeup_inputs.py",
            "consumer_reason": (
                "Materialize hash_refresh_bundle.json as a compatibility output "
                "for freeze metadata owned by writeup_input_materialization."
            ),
            "blocks_a_block_done": False,
        },
        {
            "consumer_scope": "runner_result_manifest_compatibility_pointer",
            "consumer_file": "core/paper_stage_v2/runner.py",
            "consumer_reason": (
                "Expose paper_stage_v2_hash_refresh_bundle_path as a compatibility "
                "pointer when the file exists."
            ),
            "blocks_a_block_done": False,
        },
    ],
}


def build_a_block_compatibility_consumer_audit() -> dict[str, Any]:
    internal_compatibility_consumers = {
        legacy_dependency: [dict(consumer) for consumer in consumers]
        for legacy_dependency, consumers in A_BLOCK_COMPATIBILITY_INTERNAL_CONSUMERS.items()
    }
    active_compatibility_removal_blockers = [
        {
            **dict(candidate),
            "active_consumers": [
                dict(consumer)
                for consumer in internal_compatibility_consumers.get(
                    str(candidate.get("legacy_dependency", "") or ""),
                    [],
                )
                if bool(consumer.get("blocks_a_block_done", False))
            ],
        }
        for candidate in A_BLOCK_COMPATIBILITY_REMOVAL_CANDIDATES
        if any(
            bool(consumer.get("blocks_a_block_done", False))
            for consumer in internal_compatibility_consumers.get(
                str(candidate.get("legacy_dependency", "") or ""),
                [],
            )
        )
    ]
    return {
        "compatibility_removal_candidates": [
            dict(candidate) for candidate in A_BLOCK_COMPATIBILITY_REMOVAL_CANDIDATES
        ],
        "consumer_audit_status": (
            "all_detected_consumers_are_internal_or_compatibility_scoped"
            if not active_compatibility_removal_blockers
            else "active_downstream_compatibility_consumers_detected"
        ),
        "internal_compatibility_consumers": internal_compatibility_consumers,
        "active_compatibility_removal_blockers": (
            active_compatibility_removal_blockers
        ),
        "active_compatibility_removal_blocker_count": len(
            active_compatibility_removal_blockers
        ),
    }
A_BLOCK_FINAL_LANDING_POLICY: dict[str, Any] = {
    "status_name": "A_BLOCK_DONE",
    "scope": "paper_stage_v2_a_block",
    "external_subflow_order": list(A_BLOCK_EXTERNAL_SUBFLOW_ORDER),
    "completion_gate": {
        "required_completed_external_subflows": list(A_BLOCK_EXTERNAL_SUBFLOW_ORDER),
        "codex_planner_is_next_external_subflow": True,
        "legacy_a_block_rows_not_persisted_in_external_ledger": True,
        "compatibility_outputs_allowed_only_as_temporary_shims": True,
        "active_compatibility_removal_blocker_count_is_zero": True,
        "open_ended_next_optimization_recommendations_allowed": False,
    },
    "terminal_stop_condition": {
        "status": "stop_when_completion_gate_satisfied",
        "required_external_subflow_order": list(A_BLOCK_EXTERNAL_SUBFLOW_ORDER),
        "next_external_subflow": "codex_planner",
        "current_explicit_next_step_when_satisfied": "none",
        "followup_required_when_satisfied": False,
        "report_only": [
            "completion_evidence",
            "concrete_failing_gates",
            "concrete_compatibility_blockers",
            "potential_compatibility_removal_candidates",
        ],
        "forbidden_report_items": [
            "generic_next_step_optimization_direction",
            "generic_future_optimization_advice",
            "open_ended_improvement_advice_without_named_gate",
        ],
    },
    "allowed_followup_sources": [
        "failed_gate",
        "failed_test",
        "compatibility_removal_blocker",
        "explicit_user_request",
    ],
    "non_actionable_recommendation_policy": {
        "generic_next_step_advice_allowed": False,
        "requires_named_gate_or_blocker": True,
        "stop_response_when_a_block_done": True,
        "current_explicit_next_step_when_a_block_done": "none",
    },
    "allowed_residuals": [
        "paper_package_artifact_plan.json compatibility mirror",
        "paper_stage_v2/bundles/artifact_planning_bundle.json compatibility mirror",
        "paper_stage_v2/bundles/plot_bundle.json compatibility mirror",
        "paper_stage_v2/bundles/hash_refresh_bundle.json compatibility output",
        "run_route_plot_hash_refresh compatibility shim",
    ],
    "allowed_residual_condition": (
        "Allowed only while downstream callers or compatibility tests still read "
        "the legacy outputs; they must point back to artifact_preparation or "
        "writeup_input_materialization as canonical owners."
    ),
    "forbidden_residuals": [
        "external artifact_planning business subflow",
        "external artifact_plan_local_plotting business subflow",
        "external route_plot_hash_refresh business subflow",
        "LLM-authored experimental results",
        "LLM-authored evidence_id values",
        "LLM-authored deterministic QA pass",
        "LLM-written canonical asset files",
        "generic next-step optimization advice without a failing gate",
    ],
    "llm_decision_scope": [
        "artifact_choice",
        "main_vs_appendix_placement",
        "visual_form_policy",
        "table_column_policy",
        "table_columns",
        "label_compression_policy",
        "revision_hint_policy",
        "method_overview_design_intent",
        "review_revision_advice",
    ],
    "fixed_python_scope": [
        "evidence_and_metric_loading",
        "schema_validation",
        "evidence_id_validation",
        "renderer_and_api_execution",
        "asset_file_writing",
        "asset_existence_checks",
        "visual_qa_gate",
        "hash_freeze",
        "manifest_inventory_bundle_materialization",
        "fail_closed_gates",
    ],
    "terminal_response_policy": (
        "When A_BLOCK_DONE is satisfied, report completion and any concrete failing "
        "gates or compatibility blockers only. Do not invent optional optimization "
        "directions."
    ),
}
A_BLOCK_COMPATIBILITY_ALIASES: tuple[dict[str, Any], ...] = (
    {
        "external_subflow_id": "evidence_packaging",
        "legacy_subflow_ids": ["evidence_packaging"],
        "compatibility_status": "canonical",
        "removal_condition": "",
    },
    {
        "external_subflow_id": "artifact_preparation",
        "legacy_subflow_ids": [
            "artifact_planning",
            "artifact_plan_local_plotting",
        ],
        "compatibility_status": "temporary_alias",
        "canonical_outputs": [
            "artifact_plan.json",
            "paper_figure_data.json",
            "figure_manifest.json",
            "figure_review.json",
            "artifact_visual_qa.json",
            "figure_cards/manifest.json",
            "paper_stage_v2/bundles/artifact_preparation_bundle.json",
        ],
        "compatibility_outputs": [
            "paper_package_artifact_plan.json",
            "artifact_planning_bundle.json",
            "paper_stage_v2/bundles/plot_bundle.json",
        ],
        "removal_condition": (
            "Remove after callers consume artifact_preparation_bundle.json and "
            "artifact_plan.json as the single artifact-preparation contract."
        ),
    },
    {
        "external_subflow_id": "writeup_input_materialization",
        "legacy_subflow_ids": [
            "route_plot_hash_refresh",
            "writeup_inputs_and_bundle_materialization",
        ],
        "compatibility_status": "temporary_alias",
        "canonical_outputs": [
            "writeup_inputs/manifest.json",
            "paper_stage_v2/bundles/writeup_inputs_bundle.json",
            "paper_stage_v2/bundles/planner_input_bundle.json",
            "paper_stage_v2/bundles/citation_planning_bundle.json",
        ],
        "compatibility_outputs": [
            "paper_stage_v2/bundles/hash_refresh_bundle.json",
        ],
        "removal_condition": (
            "Remove after freeze metadata is embedded in writeup input "
            "materialization outputs and no downstream caller requires "
            "hash_refresh_bundle.json."
        ),
    },
)


LEGACY_A_BLOCK_COMPATIBILITY_SUBFLOW_SPECS: tuple[
    _ABlockCompatibilityMirrorSpec, ...
] = (
    {
        "subflow_id": "artifact_planning",
        "display_name": "artifact planning",
        "bundle_key": "artifact_planning_bundle_path",
        "canonical_owner_subflow_id": "artifact_preparation",
        "canonical_owner_output_key": "artifact_plan",
        "compatibility_output_key": "paper_package_artifact_plan_json",
        "compatibility_status": "temporary_legacy_a_block_status_row",
        "legacy_external_visibility": "deprecated_status_facade",
        "status_row_scope": "status_observability_only",
        "removal_condition": (
            "Remove after downstream callers consume artifact_preparation and "
            "artifact_plan.json status/output metadata directly."
        ),
    },
    {
        "subflow_id": "artifact_plan_local_plotting",
        "display_name": "artifact plan + local plotting",
        "bundle_key": "plot_bundle_path",
        "canonical_owner_subflow_id": "artifact_preparation",
        "canonical_owner_output_key": "artifact_preparation_bundle",
        "compatibility_output_key": "plot_bundle_json",
        "compatibility_status": "temporary_legacy_a_block_status_row",
        "legacy_external_visibility": "deprecated_status_facade",
        "status_row_scope": "status_observability_only",
        "removal_condition": (
            "Remove after downstream callers consume artifact_preparation "
            "visual artifact status and bundle metadata directly."
        ),
    },
    {
        "subflow_id": "route_plot_hash_refresh",
        "display_name": "route plot / hash refresh",
        "bundle_key": "hash_refresh_bundle_path",
        "canonical_owner_subflow_id": "writeup_input_materialization",
        "canonical_owner_output_key": "freeze_metadata",
        "compatibility_output_key": "hash_refresh_bundle_json",
        "compatibility_status": "temporary_legacy_a_block_status_row",
        "legacy_external_visibility": "deprecated_status_facade",
        "status_row_scope": "status_observability_only",
        "removal_condition": (
            "Remove after downstream callers consume writeup_input_materialization "
            "freeze metadata directly."
        ),
    },
    {
        "subflow_id": "writeup_inputs_and_bundle_materialization",
        "display_name": "writeup inputs and bundle materialization",
        "bundle_key": "writeup_inputs_bundle_path",
        "canonical_owner_subflow_id": "writeup_input_materialization",
        "canonical_owner_output_key": "writeup_inputs_bundle",
        "compatibility_output_key": "writeup_inputs_bundle_json",
        "compatibility_status": "temporary_legacy_a_block_status_row",
        "legacy_external_visibility": "deprecated_status_facade",
        "status_row_scope": "status_observability_only",
        "removal_condition": (
            "Remove after downstream callers consume writeup_input_materialization "
            "status and bundle metadata directly."
        ),
    },
)


BUSINESS_SUBFLOW_SPECS: tuple[_SubflowSpec, ...] = (
    {
        "subflow_id": "governance_freeze_input_contract_bootstrap",
        "display_name": "governance freeze / input contract bootstrap",
        "bundle_key": "governance_bundle_path",
        "input_dependencies": [
            "stage_request.json",
            "stage_input_snapshot.json",
            "stage_input_summary.json",
            "final_closure.json",
            "experiment_materials_handoff.json",
        ],
        "expected_outputs": [
            "submission_readiness_contract.json",
            "reference_exemplar_profile.json",
            "paper_stage_policy.json",
            "venue_profile.json",
        ],
    },
    {
        "subflow_id": "evidence_packaging",
        "display_name": "packaging / structured evidence preparation",
        "bundle_key": "evidence_packaging_bundle_path",
        "input_dependencies": [
            "governance_bundle.json",
            "submission_readiness_contract.json",
            "reference_exemplar_profile.json",
            "paper_stage_policy.json",
            "venue_profile.json",
            "stage_request.json",
            "stage_input_snapshot.json",
            "final_closure.json",
            "experiment_materials_handoff.json",
        ],
        "expected_outputs": [
            "paper_package_manifest.json",
            "paper_package_registry.json",
            "paper_package_claim_graph.json",
            "claim_graph.json",
            "paper_stage_v2/implementation_formula_inventory.json",
        ],
    },
    {
        "subflow_id": "artifact_preparation",
        "display_name": "artifact preparation",
        "bundle_key": "artifact_preparation_bundle_path",
        "input_dependencies": [
            "governance_bundle.json",
            "evidence_packaging_bundle.json",
            "submission_readiness_contract.json",
            "reference_exemplar_profile.json",
            "paper_stage_policy.json",
            "venue_profile.json",
            "paper_package_manifest.json",
            "paper_package_registry.json",
            "paper_package_claim_graph.json",
        ],
        "expected_outputs": [
            "artifact_plan.json",
            "paper_figure_data.json",
            "figure_manifest.json",
            "figure_review.json",
            "artifact_visual_qa.json",
            "figure_cards/manifest.json",
            "paper_stage_v2/bundles/artifact_preparation_bundle.json",
        ],
        "compatibility_expected_outputs": [
            "paper_package_artifact_plan.json",
            "paper_stage_v2/bundles/artifact_planning_bundle.json",
            "paper_stage_v2/bundles/plot_bundle.json",
        ],
    },
    {
        "subflow_id": "writeup_input_materialization",
        "display_name": "writeup input materialization",
        "bundle_key": "writeup_inputs_bundle_path",
        "input_dependencies": [
            "governance_bundle.json",
            "evidence_packaging_bundle.json",
            "artifact_preparation_bundle.json",
            "submission_readiness_contract.json",
            "reference_exemplar_profile.json",
            "paper_stage_policy.json",
            "venue_profile.json",
            "paper_package_manifest.json",
            "paper_package_registry.json",
            "paper_package_claim_graph.json",
            "claim_graph.json",
            "paper_stage_v2/implementation_formula_inventory.json",
            "artifact_plan.json",
            "paper_figure_data.json",
            "figure_manifest.json",
            "figure_review.json",
            "artifact_visual_qa.json",
            "figure_cards/manifest.json",
        ],
        "compatibility_input_dependencies": [
            "artifact_planning_bundle.json",
            "paper_package_artifact_plan.json",
        ],
        "expected_outputs": [
            "writeup_inputs/manifest.json",
            "writeup_inputs/paper_context_compact.json",
            "writeup_inputs/claim_index.json",
            "writeup_inputs/evidence_index.json",
            "writeup_inputs/figure_inventory.json",
            "writeup_inputs/table_inventory.json",
            "writeup_inputs/reference_layout_profile.json",
            "writeup_inputs/section_packets/abstract.json",
            "writeup_inputs/section_packets/introduction.json",
            "writeup_inputs/section_packets/related_work.json",
            "writeup_inputs/section_packets/methodology.json",
            "writeup_inputs/section_packets/experiments.json",
            "writeup_inputs/section_packets/conclusion.json",
            "writeup_inputs/section_packets/appendix.json",
            "paper_stage_v2/bundles/writeup_inputs_bundle.json",
            "paper_stage_v2/bundles/planner_input_bundle.json",
            "paper_stage_v2/bundles/citation_planning_bundle.json",
            "paper_stage_v2_manifest.json",
        ],
        "compatibility_expected_outputs": [
            "paper_stage_v2/bundles/hash_refresh_bundle.json",
        ],
    },
    {
        "subflow_id": "codex_planner",
        "display_name": "Codex planner",
        "bundle_key": "planner_input_bundle_path",
        "input_dependencies": [
            "planner_input_bundle.json",
        ],
        "expected_outputs": [
            "paper_plan.json",
            "paper_stage_v2/planner/codex_planner_raw_output.json",
            "paper_stage_v2/planner/codex_planner_output.json",
        ],
    },
    {
        "subflow_id": "citation_planning",
        "display_name": "citation planning / candidate grounding",
        "bundle_key": "citation_planning_bundle_path",
        "input_dependencies": [
            "planner_input_bundle.json",
            "citation_planning_bundle.json",
            "paper_plan.json",
        ],
        "expected_outputs": [
            "paper_stage_v2/planner/citation_candidate_set.json",
            "paper_stage_v2/bundles/writer_draft_bundle.json",
        ],
        "auxiliary_bundle_keys": ["planner_input_bundle_path"],
    },
    {
        "subflow_id": "codex_writer_draft",
        "display_name": "Codex writer draft",
        "bundle_key": "writer_draft_bundle_path",
        "input_dependencies": [
            "planner_input_bundle.json",
            "citation_planning_bundle.json",
            "writer_draft_bundle.json",
            "paper_plan.json",
            "paper_stage_v2/planner/citation_candidate_set.json",
        ],
        "expected_outputs": [
            "paper_stage_v2/planner/codex_writer_output.json",
            "paper_codex_v2_raw.md",
        ],
        "auxiliary_bundle_keys": [
            "planner_input_bundle_path",
            "citation_planning_bundle_path",
        ],
    },
    {
        "subflow_id": "writer_normalization_hydration",
        "display_name": "writer normalization / hydration",
        "bundle_key": "writer_normalization_bundle_path",
        "input_dependencies": [
            "planner_input_bundle.json",
            "citation_planning_bundle.json",
            "writer_draft_bundle.json",
            "paper_plan.json",
            "paper_stage_v2/planner/citation_candidate_set.json",
            "paper_stage_v2/planner/codex_writer_output.json",
            "paper_codex_v2_raw.md",
        ],
        "expected_outputs": [
            "paper_codex_v2.md",
            "paper_codex_v2_grounding.json",
            "paper_stage_v2/writer_normalization_record.json",
            "paper_stage_v2/writer_normalization_preview.tex",
        ],
        "auxiliary_bundle_keys": [
            "planner_input_bundle_path",
            "citation_planning_bundle_path",
            "writer_draft_bundle_path",
        ],
    },
    {
        "subflow_id": "citation_verification_rebalance",
        "display_name": "citation verification / rebalance",
        "bundle_key": "citation_verification_bundle_path",
        "input_dependencies": [
            "submission_readiness_contract.json",
            "reference_exemplar_profile.json",
            "paper_stage_policy.json",
            "venue_profile.json",
            "paper_plan.json",
            "paper_stage_v2/planner/citation_candidate_set.json",
            "paper_codex_v2.md",
            "paper_codex_v2_grounding.json",
            "paper_stage_v2/writer_normalization_record.json",
            "paper_stage_v2/bundles/writer_normalization_bundle.json",
        ],
        "expected_outputs": [
            "citation_verification_verdict.json",
            "citation_rebalance_plan.json",
            "paper_codex_v2.md",
            "paper_codex_v2_grounding.json",
            "paper_stage_v2/writer_normalization_record.json",
        ],
    },
    {
        "subflow_id": "content_review_full",
        "display_name": "content review (full)",
        "bundle_key": "content_review_full_bundle_path",
        "input_dependencies": [
            "submission_readiness_contract.json",
            "reference_exemplar_profile.json",
            "paper_stage_policy.json",
            "venue_profile.json",
            "paper_plan.json",
            "paper_codex_v2.md",
            "paper_codex_v2_grounding.json",
            "writeup_inputs/figure_inventory.json",
            "writeup_inputs/table_inventory.json",
            "writeup_inputs/section_packets/abstract.json",
            "writeup_inputs/section_packets/introduction.json",
            "writeup_inputs/section_packets/related_work.json",
            "writeup_inputs/section_packets/methodology.json",
            "writeup_inputs/section_packets/experiments.json",
            "writeup_inputs/section_packets/conclusion.json",
            "writeup_inputs/section_packets/appendix.json",
        ],
        "expected_outputs": [
            "content_review_verdict.json",
            "content_review_issue_packet.json",
        ],
    },
    {
        "subflow_id": "content_review_patch_loop",
        "display_name": "content review patch loop",
        "bundle_key": "content_review_bundle_path",
        "input_dependencies": [
            "content_review_full_bundle.json",
            "content_review_verdict.json",
            "content_review_issue_packet.json",
            "paper_stage_v2/writer_normalization_record.json",
            "submission_readiness_contract.json",
            "reference_exemplar_profile.json",
            "paper_stage_policy.json",
            "venue_profile.json",
            "paper_plan.json",
            "paper_codex_v2.md",
            "paper_codex_v2_grounding.json",
            "writeup_inputs/figure_inventory.json",
            "writeup_inputs/table_inventory.json",
            "writeup_inputs/section_packets/abstract.json",
            "writeup_inputs/section_packets/introduction.json",
            "writeup_inputs/section_packets/related_work.json",
            "writeup_inputs/section_packets/methodology.json",
            "writeup_inputs/section_packets/experiments.json",
            "writeup_inputs/section_packets/conclusion.json",
            "writeup_inputs/section_packets/appendix.json",
        ],
        "expected_outputs": [
            "content_review_verdict.json",
            "content_review_issue_packet.json",
        ],
        "conditional_expected_outputs": [
            "paper_codex_v2.md",
            "paper_codex_v2_grounding.json",
            "paper_stage_v2/writer_normalization_record.json",
            "content_review_patch_contract.json",
        ],
    },
    {
        "subflow_id": "promote",
        "display_name": "promote",
        "bundle_key": "promote_bundle_path",
        "input_dependencies": [
            "submission_readiness_contract.json",
            "reference_exemplar_profile.json",
            "paper_stage_policy.json",
            "venue_profile.json",
            "citation_verification_verdict.json",
            "content_review_verdict.json",
            "content_review_issue_packet.json",
            "paper_codex_v2.md",
            "paper_codex_v2_grounding.json",
            "paper_stage_v2/writer_normalization_record.json",
        ],
        "expected_outputs": [
            "paper.md",
            "paper_stage_v2/promote_record.json",
        ],
    },
    {
        "subflow_id": "writeup_compile",
        "display_name": "writeup/compile",
        "bundle_key": "compile_bundle_path",
        "input_dependencies": [
            "submission_readiness_contract.json",
            "reference_exemplar_profile.json",
            "paper_stage_policy.json",
            "venue_profile.json",
            "paper.md",
            "paper_stage_v2/promote_record.json",
            "paper_stage_v2/reviews/citation_verification_verdict.json",
            "paper_stage_v2/planner/citation_candidate_set.json",
            "writeup_inputs/manifest.json",
            "writeup_inputs/reference_layout_profile.json",
            "figure_cards/manifest.json",
        ],
        "expected_outputs": [
            "paper.pdf",
            "paper_stage_v2/compile_record.json",
        ],
        "conditional_expected_outputs": [
            "paper.tex",
            "references.bib",
        ],
    },
    {
        "subflow_id": "page_budget_adjustment_loop",
        "display_name": "page-budget adjustment loop",
        "bundle_key": "page_budget_bundle_path",
        "input_dependencies": [
            "compile_bundle.json",
            "paper_stage_v2/compile_record.json",
            "paper.pdf",
        ],
        "conditional_input_dependencies": [
            "paper.tex",
        ],
        "expected_outputs": [
            "paper.pdf",
            "paper_stage_v2/page_budget_record.json",
        ],
        "conditional_expected_outputs": [
            "paper.tex",
        ],
    },
    {
        "subflow_id": "light_content_review",
        "display_name": "content review (light)",
        "bundle_key": "light_content_review_bundle_path",
        "input_dependencies": [
            "page_budget_bundle.json",
            "paper_stage_v2/page_budget_record.json",
            "paper_stage_v2/compile_record.json",
            "paper.md",
            "content_review_verdict.json",
            "paper_codex_v2_grounding.json",
            "figure_cards/manifest.json",
            "paper.pdf",
        ],
        "conditional_input_dependencies": [
            "paper.tex",
        ],
        "expected_outputs": [
            "light_content_review_verdict.json",
            "light_content_review_issue_packet.json",
        ],
    },
    {
        "subflow_id": "render_capture",
        "display_name": "render capture",
        "bundle_key": "render_capture_bundle_path",
        "input_dependencies": [
            "page_budget_bundle.json",
            "paper_stage_v2/page_budget_record.json",
            "light_content_review_verdict.json",
            "light_content_review_issue_packet.json",
            "paper.pdf",
        ],
        "expected_outputs": [
            "render_manifest.json",
            "page_index.json",
            "render/page_images/",
        ],
    },
    {
        "subflow_id": "pdf_review",
        "display_name": "PDF review",
        "bundle_key": "pdf_review_bundle_path",
        "input_dependencies": [
            "render_capture_bundle.json",
            "render_manifest.json",
            "page_index.json",
            "paper_stage_v2/compile_record.json",
            "paper_stage_v2/page_budget_record.json",
            "paper.pdf",
        ],
        "expected_outputs": [
            "pdf_review_verdict.json",
            "pdf_review_issue_packet.json",
        ],
    },
    {
        "subflow_id": "review_blocked_patch_loop",
        "display_name": "review-blocked patch loop",
        "bundle_key": "review_blocked_patch_bundle_path",
        "input_dependencies": [
            "pdf_review_bundle.json",
            "pdf_review_verdict.json",
            "pdf_review_issue_packet.json",
            "paper_stage_v2/compile_record.json",
            "paper_stage_v2/page_budget_record.json",
            "paper_stage_v2/inputs/paper_stage_policy.json",
            "paper.md",
        ],
        "expected_outputs": [
            "review_blocked_patch_record.json",
        ],
        "conditional_expected_outputs": [
            "review_blocked_patch_contract.json",
        ],
    },
    {
        "subflow_id": "route_audit",
        "display_name": "route audit",
        "bundle_key": "route_audit_bundle_path",
        "input_dependencies": [
            "review_blocked_patch_record.json",
            "pdf_review_bundle.json",
            "pdf_review_verdict.json",
            "pdf_review_issue_packet.json",
            "paper_stage_v2/compile_record.json",
            "paper_stage_v2/page_budget_record.json",
            "paper.md",
            "paper.pdf",
            "stage_input_summary.json",
        ],
        "conditional_input_dependencies": [
            "review_blocked_patch_contract.json",
        ],
        "expected_outputs": [
            "paper_stage_v2/audit/route_audit.json",
            "paper_stage_v2/bundles/publish_bundle.json",
        ],
    },
    {
        "subflow_id": "gate_results_publish_status",
        "display_name": "gate results / publish status",
        "bundle_key": "publish_bundle_path",
        "input_dependencies": [
            "paper_stage_v2/audit/route_audit.json",
            "review_blocked_patch_record.json",
            "pdf_review_bundle.json",
            "pdf_review_verdict.json",
            "pdf_review_issue_packet.json",
            "paper_stage_v2/compile_record.json",
            "paper_stage_v2/page_budget_record.json",
            "paper.md",
            "paper.pdf",
        ],
        "conditional_input_dependencies": [
            "review_blocked_patch_contract.json",
        ],
        "expected_outputs": [
            "paper_stage_v2_status.json",
            "paper_stage_v2_audit.json",
            "paper_stage_v2/publish_gate.json",
        ],
    },
)
