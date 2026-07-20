from __future__ import annotations

from typing import Any

from core.artifact_validator import build_stage_artifact_validation_contract
from core.experiment_artifact_contracts import (
    build_canonical_artifact_paths,
    build_stage_artifact_contract_text,
    build_stage_artifact_dir,
    build_stage_evidence_rows_path,
    build_stage_generated_dir,
    build_stage_local_artifact_paths,
    build_stage_validation_report_path,
    build_stage_validator_script_path,
    build_experiment_results_dir,
    get_required_artifact_keys,
)
from core.experiment_manifest_contracts import (
    REAL_DATA_REQUIRED_STAGES,
)
from core.experiment_stage_contracts import (
    EXPERIMENT_STAGE_ORDER,
    build_stage_contract_text,
    get_stage_contract,
    resolve_stage_name,
)
from core.experiment_writer_contracts import build_stage_writer_contract
from core.experiment_validation_design import (
    build_runtime_fingerprint_contract,
    build_validation_design_contract,
)
from core.experiment_validator_texts import build_stage_validator_instruction
from core.project_reviewer_contract import (
    build_project_reviewer_contract,
    build_project_reviewer_contract_text,
)
from core.stage_progression_policy import (
    build_default_progression_summary,
    get_default_candidate_next_stage,
)


IMPLEMENTATION_REVIEW_PHASE = "implementation_review"
ARTIFACT_VALIDATION_PHASE = "artifact_validation"
STAGE_TRANSITION_PHASE = "stage_transition"
TRANSITION_APPROVAL_PHASE = "transition_approval"

STAGE_EXIT_PHASE_SEQUENCE = (
    IMPLEMENTATION_REVIEW_PHASE,
    STAGE_TRANSITION_PHASE,
)

STAGE_EXIT_PHASE_ALIASES = {
    ARTIFACT_VALIDATION_PHASE: STAGE_TRANSITION_PHASE,
    TRANSITION_APPROVAL_PHASE: STAGE_TRANSITION_PHASE,
}


def normalize_stage_exit_phase_name(phase: Any) -> str:
    normalized_phase = str(phase or "").strip()
    if not normalized_phase:
        return ""
    return str(STAGE_EXIT_PHASE_ALIASES.get(normalized_phase, normalized_phase)).strip()

_STAGE_SPECIFIC_REVIEWER_FOCUS = {
    "stage1_basic_validation": (
        "- Verify the runnable path actually exercises the basic hypothesis mechanism instead of a toy proxy.\n"
        "- Reject Stage 1 passes where the code or report still labels the executed path as a lightweight proxy, toy stand-in, or non-faithful placeholder for the claimed method.\n"
        "- Ignore paper-worthiness; focus on functional method faithfulness."
    ),
    "stage2_real_dataset_validation": (
        "- Verify the real-data executable path actually runs the claimed hypothesis components.\n"
        "- Reject scripts that only do dataset loading, metrics scripting, or artifact narration."
    ),
    "stage3_systematic_tuning": (
        "- Verify the executable path performs real non-architectural tuning rather than a single rerun with artifact-only baseline claims.\n"
        "- Reject Stage 3 exits that silently change architecture or only narrate tuning in run_manifest/report."
    ),
    "stage4_research_exploration": (
        "- Verify the executable path goes beyond pure tuning and actually runs a research-oriented exploration or broader validation path.\n"
        "- Reject Stage 4 exits where novelty lives only in artifact prose without a corresponding executable experiment path."
    ),
    "stage5_component_ablation": (
        "- Verify the executable path performs controlled component ablations on established datasets rather than only reporting an ablation table.\n"
        "- Reject Stage 5 exits where fairness or controlled comparison is asserted in artifacts but not reflected in runnable code."
    ),
}

_TRANSITION_REQUIREMENTS_BY_NEXT_STAGE = {
    "stage2_real_dataset_validation": [
        "Enter Stage 2 only after the current stage has completed reviewer, artifact-contract, and explicit phase-sequence checks.",
        "Preserve Stage 1-owned generated code under the Stage 1 generated directory and write new Stage 2-owned code under the Stage 2 generated directory.",
        "Immediate Stage 2 focus is to validate on a real, traceable, domain-relevant small dataset rather than extending synthetic Stage 1 evidence.",
        "Do not stop after dataset selection alone; materialize a Stage 2-owned runnable entrypoint plus Stage 2-owned run_manifest/report and cut the canonical root artifacts over to the current Stage 2 execution path.",
    ],
    "stage3_systematic_tuning": [
        "Carry the Stage 2 real-data path forward as the tuning baseline.",
        "Stage 3 changes must remain non-architectural so baseline comparison stays interpretable.",
    ],
    "stage4_research_exploration": [
        "Keep the Stage 2/Stage 3 baseline reproducible while adding exploration beyond pure tuning.",
        "Stage 4 should produce new insight, useful negative evidence, or a creative hypothesis-relevant modification.",
    ],
    "stage5_component_ablation": [
        "Freeze the established dataset/task context before entering ablation so comparisons remain controlled.",
        "Stage 5 should compare component contributions fairly, changing one contribution axis at a time whenever possible.",
    ],
    "completed": [
        "Only enter completed packaging after the current stage has completed reviewer, artifact-contract, and explicit phase-sequence checks.",
        "Package the final structured experiment result without losing canonical artifacts, provenance, or reproducibility evidence.",
    ],
}

_STAGE_COMPILATION_GUIDANCE = {
    "stage1_basic_validation": (
        "- Encode Stage 1 as the smallest credible runnable validation slice.\n"
        "- Bias the package toward a compact script or a small file set rather than a large initial architecture dump.\n"
        "- Tell the executor not to attempt one oversized create/write action for a very large experiment file; longer code should be split into smaller edits or incremental file writes.\n"
        "- Prefer reusing and incrementally editing an existing stage-owned script under the current experiment-scoped Stage 1 generated directory rather than emitting one huge new file payload.\n"
        "- Preseed and reuse the host-provided Stage 1 validator script at the canonical validator_script_path instead of inventing a second validator helper from scratch.\n"
        "- Do not run a full prototype experiment outside the final stage-owned entrypoint. Write the final stage-owned entrypoint first, then execute that same entrypoint in place.\n"
        "- Allow at most one full Stage 1 execution plus one repair rerun before final structured output packaging.\n"
        "- After the final stage-owned entrypoint and validator pass, return the final structured JSON immediately instead of spending budget on extra polish or duplicate reruns.\n"
        "- In dataset_manifest.json, keep at least one provenance field directly on data_source: dataset_id, url, version, or citation. For local ai4s_datasets entries, prefer dataset_id plus citation.\n"
        "- Push the executor to obtain a runnable signal before broader refactoring, abstraction, or later-stage polish."
    ),
    "stage2_real_dataset_validation": (
        "- Encode Stage 2 as a real-dataset validation pass with complete canonical artifacts.\n"
        "- Keep the package specialized to real-data execution and artifact completion instead of generic exploration."
    ),
    "stage3_systematic_tuning": (
        "- Encode Stage 3 as hyperparameter-level tuning on top of the established Stage 2 architecture.\n"
        "- Keep comparisons provenance-backed and avoid architecture rewrites.\n"
        "- For improvement-style hypotheses, explicitly encourage web or literature search for a credible SOTA/reference baseline before claiming performance gains."
    ),
    "stage4_research_exploration": (
        "- Encode Stage 4 as research exploration beyond pure tuning.\n"
        "- Keep the package focused on concrete exploratory experiments, not generic restarts.\n"
        "- Encourage creative hypothesis-relevant modifications and broader validation on multiple small HuggingFace datasets when feasible."
    ),
    "stage5_component_ablation": (
        "- Encode Stage 5 as fair component ablations over previously established datasets.\n"
        "- Keep dataset reuse and fairness controls explicit.\n"
        "- Make the contribution of each module interpretable instead of mixing multiple changes into one ablation step."
    ),
}


def build_stage_requirement(stage: Any) -> dict[str, Any]:
    normalized_stage = resolve_stage_name(stage, "stage1_basic_validation")
    contract_payload = get_stage_contract(normalized_stage)
    return {
        "stage": normalized_stage,
        "contract": contract_payload,
        "contract_text": build_stage_contract_text(normalized_stage),
    }


def build_stage_reviewer_requirement(stage: Any) -> dict[str, Any]:
    normalized_stage = resolve_stage_name(stage, "stage1_basic_validation")
    reviewer_contract = build_project_reviewer_contract()
    return {
        "stage": normalized_stage,
        "supported": normalized_stage != "completed",
        "review_blocking_action": "revise_hypothesis_faithful_implementation",
        "reviewer_contract": reviewer_contract,
        "reviewer_contract_text": build_project_reviewer_contract_text(),
        "stage_specific_focus": _STAGE_SPECIFIC_REVIEWER_FOCUS.get(
            normalized_stage,
            "",
        ),
    }


def build_stage_artifact_schema(
    stage: Any,
    *,
    include_optional: bool = False,
    artifact_scope_id: str = "",
) -> dict[str, Any]:
    normalized_stage = resolve_stage_name(stage, "stage1_basic_validation")
    validator_contract = build_stage_artifact_validation_contract(normalized_stage)
    validator_run_manifest_contract = (
        validator_contract.get("run_manifest_contract", {})
        if isinstance(validator_contract.get("run_manifest_contract", {}), dict)
        else {}
    )
    evidence_rows_contract = (
        validator_contract.get("evidence_rows_contract", {})
        if isinstance(validator_contract.get("evidence_rows_contract", {}), dict)
        else {}
    )
    experiment_results_dir = build_experiment_results_dir(
        artifact_scope_id=artifact_scope_id
    )
    validator_instruction = ""
    if normalized_stage in {
        "stage1_basic_validation",
        "stage2_real_dataset_validation",
        "stage3_systematic_tuning",
        "stage4_research_exploration",
        "stage5_component_ablation",
    }:
        validator_instruction = build_stage_validator_instruction(
            normalized_stage,
            compact=True,
            artifact_scope_id=artifact_scope_id,
        )
    return {
        "stage": normalized_stage,
        "artifact_scope_id": artifact_scope_id,
        "required_artifact_keys": list(get_required_artifact_keys()),
        "stage_evidence_fields": [
            str(item).strip()
            for item in validator_run_manifest_contract.get(
                "stage_evidence_fields",
                [],
            )
            if str(item).strip()
        ],
        "requires_real_data": normalized_stage in REAL_DATA_REQUIRED_STAGES,
        "experiment_results_dir": experiment_results_dir,
        "canonical_artifact_paths": build_canonical_artifact_paths(
            include_optional=include_optional,
            artifact_scope_id=artifact_scope_id,
        ),
        "stage_local_artifact_paths": build_stage_local_artifact_paths(
            normalized_stage,
            include_optional=include_optional,
            artifact_scope_id=artifact_scope_id,
        ),
        "stage_artifact_dir": build_stage_artifact_dir(
            normalized_stage,
            artifact_scope_id=artifact_scope_id,
        ),
        "stage_generated_dir": build_stage_generated_dir(
            normalized_stage,
            artifact_scope_id=artifact_scope_id,
        ),
        "validator_script_path": build_stage_validator_script_path(
            normalized_stage,
            artifact_scope_id=artifact_scope_id,
        ),
        "validation_report_path": build_stage_validation_report_path(
            normalized_stage,
            artifact_scope_id=artifact_scope_id,
        ),
        "evidence_rows_path": build_stage_evidence_rows_path(
            normalized_stage,
            artifact_scope_id=artifact_scope_id,
        ),
        "evidence_rows_required_row_types": [
            str(item).strip()
            for item in evidence_rows_contract.get("stage_row_types", [])
            if str(item).strip()
        ],
        "validator_instruction": validator_instruction,
        "artifact_contract_text": build_stage_artifact_contract_text(
            normalized_stage,
            include_optional=include_optional,
            artifact_scope_id=artifact_scope_id,
        ),
    }


def build_stage_transition_contract(
    stage: Any,
    *,
    next_stage: Any | None = None,
) -> dict[str, Any]:
    normalized_stage = resolve_stage_name(stage, "stage1_basic_validation")
    default_next_stage = (
        "completed"
        if normalized_stage == "completed"
        else get_default_candidate_next_stage(
            normalized_stage,
            "completed" if normalized_stage == "stage5_component_ablation" else normalized_stage,
        )
    )
    resolved_next_stage = resolve_stage_name(next_stage, default_next_stage)
    default_progression = build_default_progression_summary(
        current_stage=normalized_stage,
        candidate_next_stage=resolved_next_stage,
    )
    requirements = list(
        _TRANSITION_REQUIREMENTS_BY_NEXT_STAGE.get(resolved_next_stage, ())
    )
    return {
        "stage": normalized_stage,
        "next_stage": resolved_next_stage,
        "required_exit_phase_sequence": list(STAGE_EXIT_PHASE_SEQUENCE),
        "uses_default_terminal_completion": bool(
            default_progression.get("uses_default_terminal_completion", False)
        ),
        "requirements": requirements,
        "contract_text": _render_transition_contract_text(
            current_stage=normalized_stage,
            next_stage=resolved_next_stage,
            requirements=requirements,
            uses_default_terminal_completion=bool(
                default_progression.get("uses_default_terminal_completion", False)
            ),
        ),
    }


def build_stage_compilation_guidance(stage: Any) -> str:
    normalized_stage = resolve_stage_name(stage, "stage1_basic_validation")
    return _STAGE_COMPILATION_GUIDANCE.get(
        normalized_stage,
        "- Keep the package scoped to the current stage.",
    )


def build_stage_runtime_config(
    stage: Any,
    *,
    next_stage: Any | None = None,
    include_optional_artifacts: bool = False,
    artifact_scope_id: str = "",
) -> dict[str, Any]:
    normalized_stage = resolve_stage_name(stage, "stage1_basic_validation")
    return {
        "stage": normalized_stage,
        "artifact_scope_id": artifact_scope_id,
        "stage_requirement": build_stage_requirement(normalized_stage),
        "reviewer_requirement": build_stage_reviewer_requirement(normalized_stage),
        "validation_design_contract": build_validation_design_contract(
            normalized_stage,
            artifact_scope_id=artifact_scope_id,
        ),
        "runtime_fingerprint_contract": build_runtime_fingerprint_contract(
            normalized_stage,
            artifact_scope_id=artifact_scope_id,
        ),
        "artifact_schema": build_stage_artifact_schema(
            normalized_stage,
            include_optional=include_optional_artifacts,
            artifact_scope_id=artifact_scope_id,
        ),
        "writer_contract": build_stage_writer_contract(
            normalized_stage,
            artifact_scope_id=artifact_scope_id,
        ),
        "transition_contract": build_stage_transition_contract(
            normalized_stage,
            next_stage=next_stage,
        ),
        "compilation_guidance": build_stage_compilation_guidance(normalized_stage),
    }


def build_stage_runtime_configs(
    *,
    include_optional_artifacts: bool = False,
    artifact_scope_id: str = "",
) -> dict[str, dict[str, Any]]:
    return {
        stage_name: build_stage_runtime_config(
            stage_name,
            include_optional_artifacts=include_optional_artifacts,
            artifact_scope_id=artifact_scope_id,
        )
        for stage_name in EXPERIMENT_STAGE_ORDER
    }


def build_stage_transition_contract_text(
    stage: Any,
    *,
    next_stage: Any | None = None,
) -> str:
    return build_stage_transition_contract(stage, next_stage=next_stage)["contract_text"]


def _render_transition_contract_text(
    *,
    current_stage: str,
    next_stage: str,
    requirements: list[str],
    uses_default_terminal_completion: bool,
) -> str:
    lines = [
        f"Current stage transition boundary: {current_stage}",
        f"Next stage target: {next_stage}",
        "Required exit phase sequence:",
    ]
    lines.extend(f"- {phase_name}" for phase_name in STAGE_EXIT_PHASE_SEQUENCE)
    if uses_default_terminal_completion and next_stage == "completed":
        lines.append(
            "- This matches the default supervised terminal handoff after the Stage 5 component-ablation boundary."
        )
    if requirements:
        lines.append("Transition requirements:")
        lines.extend(
            f"- {str(item).strip()}"
            for item in requirements
            if str(item).strip()
        )
    return "\n".join(lines)
