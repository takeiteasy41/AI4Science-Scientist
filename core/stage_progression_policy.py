from __future__ import annotations

from typing import Any

from core.experiment_schema import StagePolicy, model_to_payload
from core.experiment_stage_contracts import (
    EXPERIMENT_STAGE_ORDER,
    resolve_stage_name,
)


DEFAULT_EXPERIMENT_STAGE_SEQUENCE = [
    "stage1_basic_validation",
    "stage2_real_dataset_validation",
    "stage3_systematic_tuning",
    "stage4_research_exploration",
    "stage5_component_ablation",
    "completed",
]

CANONICAL_STAGE_SEQUENCE = list(EXPERIMENT_STAGE_ORDER)

# Default production behavior:
# - the default supervised path now runs through Stage 5 before entering
#   completed packaging
# - completed remains a host-owned packaging handoff, not a scientific stage
DEFAULT_STAGE_TRANSITION_MAP = {
    "stage1_basic_validation": "stage2_real_dataset_validation",
    "stage2_real_dataset_validation": "stage3_systematic_tuning",
    "stage3_systematic_tuning": "stage4_research_exploration",
    "stage4_research_exploration": "stage5_component_ablation",
    "stage5_component_ablation": "completed",
    "completed": "completed",
}


def get_default_stage_sequence() -> list[str]:
    return list(DEFAULT_EXPERIMENT_STAGE_SEQUENCE)


def get_default_stage_transition_map() -> dict[str, str]:
    return dict(DEFAULT_STAGE_TRANSITION_MAP)


def build_default_stage_policy_model() -> StagePolicy:
    return StagePolicy.model_validate(
        {
            "stage_sequence": get_default_stage_sequence(),
            "stage_transition_map": get_default_stage_transition_map(),
            "terminal_stage": get_default_terminal_stage(),
            "canonical_stage_sequence": list(CANONICAL_STAGE_SEQUENCE),
        }
    )


def build_default_stage_policy() -> dict[str, Any]:
    return model_to_payload(build_default_stage_policy_model())


def is_stage_in_default_progression(stage: Any) -> bool:
    normalized_stage = resolve_stage_name(stage, "")
    return normalized_stage in DEFAULT_EXPERIMENT_STAGE_SEQUENCE


def get_default_terminal_stage() -> str:
    # The scientific default path now terminates after Stage 5.
    return DEFAULT_EXPERIMENT_STAGE_SEQUENCE[-2]


def get_canonical_next_stage(
    stage: Any,
    fallback: str = "stage1_basic_validation",
) -> str:
    normalized_stage = resolve_stage_name(stage, fallback)
    try:
        idx = CANONICAL_STAGE_SEQUENCE.index(normalized_stage)
    except ValueError:
        return normalized_stage
    if idx + 1 < len(CANONICAL_STAGE_SEQUENCE):
        return CANONICAL_STAGE_SEQUENCE[idx + 1]
    return normalized_stage


def get_default_candidate_next_stage(
    stage: Any,
    fallback: str = "stage1_basic_validation",
) -> str:
    normalized_stage = resolve_stage_name(stage, fallback)
    return DEFAULT_STAGE_TRANSITION_MAP.get(normalized_stage, normalized_stage)


def uses_default_terminal_completion(
    current_stage: Any,
    candidate_next_stage: Any,
) -> bool:
    normalized_current_stage = resolve_stage_name(current_stage, "")
    normalized_candidate_next_stage = resolve_stage_name(candidate_next_stage, "")
    return (
        normalized_current_stage == get_default_terminal_stage()
        and normalized_candidate_next_stage == "completed"
    )


def build_default_progression_summary(
    *,
    current_stage: Any,
    candidate_next_stage: Any,
) -> dict[str, Any]:
    normalized_current_stage = resolve_stage_name(current_stage, "")
    normalized_candidate_next_stage = resolve_stage_name(candidate_next_stage, "")
    return {
        "default_stage_sequence": get_default_stage_sequence(),
        "default_terminal_stage": get_default_terminal_stage(),
        "current_stage_in_default_progression": is_stage_in_default_progression(
            normalized_current_stage
        ),
        "default_candidate_next_stage": get_default_candidate_next_stage(
            normalized_current_stage,
            normalized_current_stage or "stage1_basic_validation",
        ),
        "candidate_next_stage_matches_default": bool(
            normalized_candidate_next_stage
            == get_default_candidate_next_stage(
                normalized_current_stage,
                normalized_current_stage or "stage1_basic_validation",
            )
        ),
        "uses_default_terminal_completion": uses_default_terminal_completion(
            normalized_current_stage,
            normalized_candidate_next_stage,
        ),
    }


def get_completion_phase_reason(
    *,
    current_stage: Any,
    candidate_next_stage: Any,
) -> str:
    if uses_default_terminal_completion(current_stage, candidate_next_stage):
        return "default_progression_terminal_stage_exit_ready"
    normalized_current_stage = resolve_stage_name(current_stage, "")
    if normalized_current_stage:
        return f"{normalized_current_stage}_exit_criteria_satisfied"
    return "stage_exit_criteria_satisfied"
