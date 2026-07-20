from __future__ import annotations


DATASET_MANIFEST_REQUIRED_FIELDS = (
    "stage_name",
    "stage_artifact_dir",
    "mirrored_to_root",
    "canonical_artifact_paths",
    "data_source",
    "is_real_data",
)

RUN_MANIFEST_REQUIRED_FIELDS = (
    "stage_name",
    "stage_artifact_dir",
    "mirrored_to_root",
    "canonical_artifact_paths",
    "package_changes",
    "code_entrypoints",
    "final_status",
)

STAGE_RUN_MANIFEST_EVIDENCE_FIELDS = {
    "stage2_real_dataset_validation": (
        "stage2_artifact_validation",
        "hypothesis_faithful_validation",
    ),
    "stage3_systematic_tuning": (
        "tuning_history",
        "best_config",
        "baseline_comparison",
    ),
    "stage4_research_exploration": (
        "exploration_manifest",
        "novelty_note",
        "multi_dataset_validation",
    ),
    "stage5_component_ablation": (
        "ablation_table",
        "component_comparison",
        "controlled_fairness_check",
    ),
}

STAGE_RUN_MANIFEST_VALIDATION_FIELDS = {
    "stage3_systematic_tuning": (
        "validator_script",
        "validation_report_path",
        "validator_status",
        "validator_exit_code",
    ),
    "stage4_research_exploration": (
        "validator_script",
        "validation_report_path",
        "validator_status",
        "validator_exit_code",
    ),
    "stage5_component_ablation": (
        "validator_script",
        "validation_report_path",
        "validator_status",
        "validator_exit_code",
    ),
}

STAGE_VALIDATOR_REPORT_FILENAMES = {
    "stage1_basic_validation": "stage1_validation_report.json",
    "stage2_real_dataset_validation": "stage2_validation_report.json",
    "stage3_systematic_tuning": "stage3_validation_report.json",
    "stage4_research_exploration": "stage4_validation_report.json",
    "stage5_component_ablation": "stage5_validation_report.json",
}

REAL_DATA_REQUIRED_STAGES = {
    "stage1_basic_validation",
    "stage2_real_dataset_validation",
    "stage3_systematic_tuning",
    "stage4_research_exploration",
    "stage5_component_ablation",
    "completed",
}

DATA_SOURCE_REQUIRED_FIELDS = (
    "source",
    "dataset_name",
)

DATA_SOURCE_PROVENANCE_FIELDS = (
    "dataset_id",
    "url",
    "version",
    "citation",
)

EVIDENCE_ROWS_SCHEMA_VERSION = "evidence_rows_v1"

EVIDENCE_ROW_COMMON_REQUIRED_FIELDS = (
    "row_id",
    "row_type",
    "protocol_id",
    "source_stage",
    "source_artifact",
    "host_claimability_tier",
    "recommended_usage",
    "promotion_status",
)

EVIDENCE_ROW_TYPE_REQUIRED_FIELDS = {
    "trial_row": (
        "dataset_id",
        "metric_name",
        "metric_value",
        "target_count",
        "seed_scope",
        "uncertainty",
    ),
    "parameter_row": (
        "name",
        "value",
    ),
    "limitation_row": (
        "limitation",
    ),
    "cohort_row": (
        "dataset_id",
        "metric_name",
        "metric_value",
        "target_count",
        "seed_scope",
        "uncertainty",
    ),
    "paired_row": (
        "dataset_id",
        "metric_name",
        "metric_value",
        "target_count",
        "seed_scope",
        "uncertainty",
        "comparison_group_id",
        "baseline_id",
        "variant_id",
        "fairness_note",
    ),
}

STAGE_EVIDENCE_ROWS_REQUIRED_ROW_TYPES = {
    "stage1_basic_validation": (
        "trial_row",
        "parameter_row",
        "limitation_row",
    ),
    "stage2_real_dataset_validation": (
        "cohort_row",
        "paired_row",
    ),
}

HOST_CLAIMABILITY_TIER_VALUES = (
    "none",
    "diagnostic_only",
    "appendix_only",
    "supporting_only",
    "main_text_candidate",
)

EVIDENCE_ROW_RECOMMENDED_USAGE_VALUES = (
    "main",
    "appendix",
    "diagnostic_only",
)

EVIDENCE_ROW_PROMOTION_STATUS_VALUES = (
    "unreviewed",
    "validated_diagnostic",
    "validated_appendix",
    "validated_main_candidate",
    "rejected_for_claim",
)
