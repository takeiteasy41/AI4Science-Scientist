from typing import Optional

from core.stage_progression_policy import DEFAULT_EXPERIMENT_STAGE_SEQUENCE


MAIN_STAGE_ORDER = [
    "literature_search",
    "hypothesis_gen",
    "experiment",
    "paper",
]

EXPERIMENT_SUBSTAGE_ORDER = [
    "stage1_basic_validation",
    "stage2_real_dataset_validation",
    "stage3_systematic_tuning",
    "stage4_research_exploration",
    "stage5_component_ablation",
]

CHECKPOINT_STAGE_ORDER = [
    "literature_search",
    "hypothesis_gen",
    *EXPERIMENT_SUBSTAGE_ORDER,
    "experiment",
    "paper",
]

STAGE_ALIASES = {
    "full": "full",
    "literature": "literature_search",
    "hypothesis": "hypothesis_gen",
    "paper_write": "paper",
    "paper_writing": "paper",
    "stage1": "stage1_basic_validation",
    "stage2": "stage2_real_dataset_validation",
    "stage3": "stage3_systematic_tuning",
    "stage4": "stage4_research_exploration",
    "stage5": "stage5_component_ablation",
    # Legacy local-pipeline aliases kept only for checkpoint/start-stage compatibility.
    "run": "stage1_basic_validation",
    "execute": "stage1_basic_validation",
    "planning": "stage1_basic_validation",
    "github_search": "stage1_basic_validation",
    "sota_eval": "stage1_basic_validation",
    "code_gen": "stage1_basic_validation",
    "config_gen": "stage1_basic_validation",
    "execution": "stage1_basic_validation",
    "analysis": "stage2_real_dataset_validation",
    "ablation": "stage5_component_ablation",
    "ablation_stage": "stage5_component_ablation",
    "ablation_gen": "stage5_component_ablation",
    "ablation_run": "stage5_component_ablation",
}

# 主流程阶段进入实验子流程时，对应的默认入口
MAIN_TO_EXPERIMENT_ENTRY = {
    "experiment": DEFAULT_EXPERIMENT_STAGE_SEQUENCE[0],
    "paper": DEFAULT_EXPERIMENT_STAGE_SEQUENCE[-2],
}

STAGE_PREREQUISITES = {
    "hypothesis_gen": ["literature_search"],
    "stage1_basic_validation": ["literature_search", "hypothesis_gen"],
    "stage2_real_dataset_validation": ["stage1_basic_validation"],
    "stage3_systematic_tuning": ["stage2_real_dataset_validation"],
    "stage4_research_exploration": ["stage3_systematic_tuning"],
    "stage5_component_ablation": ["stage4_research_exploration"],
    "experiment": ["literature_search", "hypothesis_gen"],
    "paper": ["literature_search", "hypothesis_gen", "experiment"],
}


def normalize_stage(stage: Optional[str]) -> Optional[str]:
    if not stage:
        return stage
    s = str(stage).strip()
    return STAGE_ALIASES.get(s, s)


def to_experiment_entry_stage(stage: Optional[str]) -> Optional[str]:
    s = normalize_stage(stage)
    if not s:
        return s
    if s in EXPERIMENT_SUBSTAGE_ORDER:
        return s
    return MAIN_TO_EXPERIMENT_ENTRY.get(s)
