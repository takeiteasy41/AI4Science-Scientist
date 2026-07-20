from __future__ import annotations

from copy import deepcopy
from typing import Any

try:
    from core.experiment_schema import StageContract, model_to_payload
except ModuleNotFoundError as exc:
    if exc.name != "pydantic":
        raise

    class StageContract:
        def __init__(self, payload: Any | None = None) -> None:
            self._payload = payload if isinstance(payload, dict) else {}

        @classmethod
        def model_validate(cls, payload: Any) -> "StageContract":
            return cls(payload if isinstance(payload, dict) else {})

        def model_dump(self, *, mode: str = "python") -> dict[str, Any]:
            _ = mode
            return deepcopy(self._payload)

    def model_to_payload(model: Any) -> dict[str, Any]:
        if hasattr(model, "model_dump"):
            try:
                payload = model.model_dump(mode="python")
            except TypeError:
                payload = model.model_dump()
            return payload if isinstance(payload, dict) else {}
        if isinstance(model, dict):
            return deepcopy(model)
        return {}


EXPERIMENT_STAGE_ORDER = [
    "stage1_basic_validation",
    "stage2_real_dataset_validation",
    "stage3_systematic_tuning",
    "stage4_research_exploration",
    "stage5_component_ablation",
    "completed",
]

EXPERIMENT_STAGE_CONTRACTS: dict[str, dict[str, Any]] = {
    "stage1_basic_validation": {
        "goal": "Write runnable experiment code from the hypothesis and prompt context, then verify the basic method path on a real, traceable, small dataset.",
        "allowed_data": [
            "small real datasets from local curated AI4S data, HuggingFace, OpenML, UCI, or equivalent traceable sources",
        ],
        "rules": [
            "Synthetic or proxy-only completion evidence is not acceptable for Stage 1 exit.",
            "Selected data must be real, traceable, and small enough for fast iteration.",
            "The goal is functional correctness, not scientific finality.",
        ],
        "required_evidence": [
            "Runnable code path.",
            "At least one measurable metric or explicit run-completion signal.",
            "Real dataset provenance with non-synthetic labeling.",
            "Concrete error diagnosis if the first run fails.",
        ],
        "exit_criteria": [
            "Runnable experiment code exists for the current hypothesis and can complete a basic validation path on a real, traceable dataset.",
            "Stage 1 completion must use a real non-synthetic small dataset and must not rely on proxy-only or synthetic evidence.",
            "At least one measurable metric or explicit run-completion signal is available.",
            "If the initial run fails, the failure cause is diagnosed and iteratively repaired until the basic method path is functionally correct or a concrete blocker is documented.",
        ],
    },
    "stage2_real_dataset_validation": {
        "goal": "Validate the hypothesis on a real, traceable, domain-relevant, small dataset using a hypothesis-faithful method path rather than a proxy-only placeholder path.",
        "allowed_data": [
            "small real datasets from skeleton, UCI, HuggingFace, OpenML, or equivalent sources",
        ],
        "rules": [
            "Synthetic completion evidence is not acceptable.",
            "Selected data must be domain relevant, not merely convenient.",
            "Runtime should remain manageable.",
            "The core hypothesis components must actually execute; real-data proxy scripts that bypass the method are not acceptable Stage 2 evidence.",
        ],
        "required_evidence": [
            "Numeric metrics.",
            "Real dataset provenance.",
            "Valid run manifest.",
            "Valid report.",
            "Canonical artifacts mirrored to root.",
            "Structured hypothesis-faithful validation evidence showing which core hypothesis components executed and confirming that no critical component was left as a placeholder or proxy-only path.",
        ],
        "exit_criteria": [
            "Required artifacts are present and parse successfully.",
            "Dataset manifest indicates a real non-synthetic dataset source with provenance.",
            "The selected dataset may be more complex than Stage 1 but must still be small enough for fast iteration rather than a large production-scale benchmark.",
            "The selected dataset is relevant to the target scientific domain instead of being merely convenient generic data.",
            "Metrics artifact contains numeric metrics suitable for later paper consumption.",
            "Run manifest records hypothesis-faithful execution evidence showing that the core method path, not a proxy-only placeholder path, was actually executed.",
        ],
    },
    "stage3_systematic_tuning": {
        "goal": "Improve performance through systematic tuning without changing the Stage 2 architecture.",
        "allowed_data": [
            "the real datasets established by Stage 2",
        ],
        "rules": [
            "Do not replace the real-data path with synthetic placeholders.",
            "Do not silently change the Stage 2 model architecture.",
            "A baseline comparison must remain machine-readable.",
            "Tune only non-architectural knobs such as learning rate, epochs, batch size, optimizer, scheduler, or comparable settings.",
        ],
        "required_evidence": [
            "tuning_history",
            "best_config",
            "baseline_comparison",
        ],
        "optional_contextual_evidence": [
            "Literature- or web-supported reference score when the hypothesis is improvement-oriented.",
        ],
        "exit_criteria": [
            "Hyperparameter search history is recorded.",
            "The Stage 2 baseline remains identifiable and comparable.",
            "Best result is compared against the Stage 2 baseline and target metric.",
            "Stage 3 tuning changes should be limited to items such as learning rate, epoch count, batch size, optimizer settings, or similarly non-architectural knobs.",
            "If the hypothesis is an improvement-style claim and credible references are available, record a literature- or web-supported SOTA/reference score for contextual comparison rather than inventing one.",
        ],
    },
    "stage4_research_exploration": {
        "goal": "Run more research-oriented experiments beyond pure tuning, test creative modifications, and seek additional insight or useful negative results.",
        "rules": [
            "At least one exploration should go beyond pure hyperparameter tuning.",
            "Additional small real datasets are encouraged.",
            "Multiple HuggingFace datasets are preferred when they improve credibility.",
            "Exploration should aim to produce new insight, useful negative results, or a creative hypothesis-relevant modification.",
        ],
        "required_evidence": [
            "exploration_manifest",
            "novelty_note",
            "multi_dataset_validation",
        ],
        "exit_criteria": [
            "At least one research-oriented modification beyond pure tuning is tested.",
            "Additional validation evidence is produced on broader small real datasets when feasible, with preference for multiple small HuggingFace datasets when that improves credibility.",
            "The report captures what new insight the exploration adds or fails to add.",
        ],
    },
    "stage5_component_ablation": {
        "goal": "Quantify which components or modules contribute to the observed behavior.",
        "rules": [
            "Use datasets already established by earlier stages.",
            "Do not silently switch to new datasets for ablation.",
            "Fairness must be explicit.",
            "If selected-template arity differs across variants, keep the retrieved candidate-pool budget explicit and truthful instead of claiming a stronger fixed-budget parity than the executable path supports.",
            "Component comparisons should change one contribution axis at a time whenever possible.",
            "Use the ungated-consensus versus single-template contrast for the multi-template branch effect, and reserve the full-versus-ungated contrast for the disagreement-gate effect.",
        ],
        "required_evidence": [
            "ablation_table",
            "component_comparison",
            "controlled_fairness_check",
        ],
        "exit_criteria": [
            "Component or module ablations are run fairly on datasets already established before Stage 5 rather than silently switching to new datasets.",
            "Comparisons are controlled so the ablation evidence is interpretable.",
            "Structured comparison artifacts are produced for later paper use.",
        ],
    },
    "completed": {
        "goal": "Package the final structured experiment result cleanly without losing reproducibility or evidence quality.",
        "exit_criteria": [
            "All mandatory structured artifacts are present and valid.",
            "The final conclusion is supported by the persisted metrics and manifests.",
            "The run is ready for upper-layer analysis and paper-gate review.",
        ],
    },
}

EXPERIMENT_STAGE_PROTOCOL_LINES = [
    "Stage contracts are upper-layer scientific completion protocols, not hardcoded execution scripts.",
    "Each stage defines the current goal, exit criteria, and required evidence only.",
    "The experiment executor keeps autonomy for planning, tool use, repository inspection, MCP or skills usage, coding, debugging, and reruns.",
    "Do not force a rigid step-by-step internal path unless an actual safety or environment constraint requires it.",
    "If the user asks a provenance, interpretation, or clarification question about existing results or artifacts, answer directly from the currently available evidence first.",
    "A clarification question is not by itself permission to continue experimentation, rewrite artifacts, install packages, or start a new recovery branch.",
    "Do not run git add, git commit, git push, or similar repository-history operations unless the user explicitly asks for that.",
    "Never present synthetic, placeholder, estimated, or generated numbers as real experimental results; label their provenance clearly.",
    "If real evidence is missing, say so plainly before proposing any new run, and do not silently replace prior artifacts just because the user asked how a number was obtained.",
]

EXPERIMENT_SANDBOX_POLICY_LINES = [
    "Runs execute inside the codex-managed experiment sandbox created from the project base image.",
    "Default experiment-validation policy is to start from a fresh sandbox unless the host explicitly requests reuse.",
    "Do not assume files, package installs, caches, or intermediate artifacts from an earlier sandbox still exist.",
    "Assume common scientific Python packages may already be available in the sandbox.",
    "Prefer the existing sandbox Python environment first; do not create a new uv or conda environment unless an actual dependency conflict forces it.",
    "If extra packages are needed, install them into the active sandbox environment and record them in run_manifest.json.",
    "Write structured outputs under the experiment-scoped results directory specified by the current artifact schema so upper-layer supervision can validate them.",
    "Preserve experiment-executor autonomy for planning, tool use, repository inspection, MCP usage, coding, debugging, and reruns.",
]

def build_stage_contracts() -> dict[str, dict[str, Any]]:
    return build_stage_contract_payloads()


def build_stage_contract_models() -> dict[str, StageContract]:
    return {
        stage_name: StageContract.model_validate(deepcopy(contract))
        for stage_name, contract in EXPERIMENT_STAGE_CONTRACTS.items()
        if isinstance(contract, dict)
    }


def build_stage_contract_payloads() -> dict[str, dict[str, Any]]:
    return {
        stage_name: model_to_payload(contract_model)
        for stage_name, contract_model in build_stage_contract_models().items()
    }


def resolve_stage_name(stage: Any, fallback: str = "stage1_basic_validation") -> str:
    normalized = str(stage or fallback or "stage1_basic_validation").strip()
    if normalized not in EXPERIMENT_STAGE_ORDER:
        return fallback
    return normalized


def get_stage_contract(stage: Any) -> dict[str, Any]:
    normalized = resolve_stage_name(stage)
    return model_to_payload(get_stage_contract_model(normalized))


def get_stage_contract_model(stage: Any) -> StageContract:
    normalized = resolve_stage_name(stage)
    contract = EXPERIMENT_STAGE_CONTRACTS.get(normalized, {})
    if not isinstance(contract, dict):
        contract = {}
    return StageContract.model_validate(deepcopy(contract))


def normalize_stage_contract_payloads(
    stage_contracts: Any,
) -> dict[str, dict[str, Any]]:
    normalized_contracts = build_stage_contract_payloads()
    if not isinstance(stage_contracts, dict) or not stage_contracts:
        return normalized_contracts

    for stage_name in EXPERIMENT_STAGE_ORDER:
        if stage_name not in normalized_contracts:
            continue
        raw_contract = stage_contracts.get(stage_name)
        if isinstance(raw_contract, StageContract):
            normalized_contracts[stage_name] = model_to_payload(raw_contract)
        elif isinstance(raw_contract, dict):
            normalized_contracts[stage_name] = model_to_payload(
                StageContract.model_validate(raw_contract)
            )
    return normalized_contracts


def build_stage_contract_text(
    stage: Any,
    stage_contracts: dict[str, Any] | None = None,
) -> str:
    normalized = resolve_stage_name(stage)
    effective_contracts = normalize_stage_contract_payloads(stage_contracts)
    contract = effective_contracts.get(normalized, {})
    if not isinstance(contract, dict) or not contract:
        return f"Current stage: {normalized}"

    goal = str(contract.get("goal", "") or "").strip()
    allowed_data = contract.get("allowed_data", [])
    rules = contract.get("rules", [])
    required_evidence = contract.get("required_evidence", [])
    optional_contextual_evidence = contract.get("optional_contextual_evidence", [])
    exit_criteria = contract.get("exit_criteria", [])
    lines = [f"Current stage: {normalized}"]
    if goal:
        lines.append(f"Current stage goal: {goal}")
    if isinstance(allowed_data, list) and allowed_data:
        lines.append("Allowed data:")
        lines.extend(
            f"- {str(item).strip()}"
            for item in allowed_data
            if str(item).strip()
        )
    if isinstance(rules, list) and rules:
        lines.append("Rules:")
        lines.extend(
            f"- {str(item).strip()}" for item in rules if str(item).strip()
        )
    if isinstance(required_evidence, list) and required_evidence:
        lines.append("Required evidence:")
        lines.extend(
            f"- {str(item).strip()}"
            for item in required_evidence
            if str(item).strip()
        )
    if isinstance(optional_contextual_evidence, list) and optional_contextual_evidence:
        lines.append("Optional contextual evidence:")
        lines.extend(
            f"- {str(item).strip()}"
            for item in optional_contextual_evidence
            if str(item).strip()
        )
    lines.append("Stage exit criteria:")
    if isinstance(exit_criteria, list) and exit_criteria:
        lines.extend(
            f"- {str(item).strip()}"
            for item in exit_criteria
            if str(item).strip()
        )
    else:
        lines.append("- No explicit exit criteria provided.")
    return "\n".join(lines)


def build_state_controller_stage_contract_text(
    stage: Any,
    stage_contracts: dict[str, Any] | None = None,
) -> str:
    normalized = resolve_stage_name(stage)
    effective_contracts = normalize_stage_contract_payloads(stage_contracts)
    contract = effective_contracts.get(normalized, {})
    if not isinstance(contract, dict) or not contract:
        return f"stage={normalized}"

    goal = str(contract.get("goal", "") or "").strip()
    allowed_data = _compact_contract_list(contract.get("allowed_data", []), limit=4)
    rules = _compact_contract_list(contract.get("rules", []), limit=6)
    required_evidence = _compact_contract_list(
        contract.get("required_evidence", []),
        limit=6,
    )
    optional_contextual_evidence = _compact_contract_list(
        contract.get("optional_contextual_evidence", []),
        limit=4,
    )
    exit_criteria = _compact_contract_list(contract.get("exit_criteria", []), limit=8)

    lines = [f"stage={normalized}"]
    if goal:
        lines.append(f"goal={goal}")
    if allowed_data:
        lines.append("allowed_data=" + "; ".join(allowed_data))
    if rules:
        lines.append("rules=" + "; ".join(rules))
    if required_evidence:
        lines.append("required_evidence=" + "; ".join(required_evidence))
    if optional_contextual_evidence:
        lines.append(
            "optional_contextual_evidence=" + "; ".join(optional_contextual_evidence)
        )
    lines.append(
        "exit_criteria="
        + ("; ".join(exit_criteria) if exit_criteria else "none")
    )
    return "\n".join(lines)


def build_stage_protocol_text() -> str:
    return "\n".join(f"- {line}" for line in EXPERIMENT_STAGE_PROTOCOL_LINES)


def build_state_controller_protocol_text() -> str:
    lines = [
        "Stage contracts define scientific completion criteria, not execution scripts.",
        "Keep the experiment executor autonomous for planning, tool use, repository inspection, coding, debugging, reruns, and MCP or skills usage.",
        "Do not force a rigid internal path unless a real safety or environment constraint requires it.",
        "A clarification question alone is not permission to continue experimentation, rewrite artifacts, install packages, or branch recovery work.",
        "Do not run git add, git commit, git push, or similar history operations unless the user explicitly asks for that.",
        "Never present synthetic, placeholder, estimated, or generated numbers as real experimental results.",
        "For ordinary artifact-repair requests, do not ask the experiment executor to write STAGE_PHASE_SEQUENCE.json, host-side implementation-review summaries, host-side transition records, or stage_transition records; those remain host-controlled unless the fallback request is explicitly a persisted phase-truth repair.",
    ]
    return "\n".join(f"- {line}" for line in lines)


def build_sandbox_policy_text() -> str:
    return "\n".join(f"- {line}" for line in EXPERIMENT_SANDBOX_POLICY_LINES)


def build_state_controller_sandbox_policy_text() -> str:
    lines = [
        "Default experiment-validation policy is to start from a fresh sandbox unless the host explicitly requests reuse.",
        "Do not assume files, package installs, caches, or intermediate artifacts from an earlier sandbox still exist.",
        "Prefer the existing sandbox Python environment first; do not create a new uv or conda environment unless an actual dependency conflict forces it.",
        "If extra packages are needed, install them into the active sandbox environment and record them in run_manifest.json.",
        "Write structured outputs under the experiment-scoped results directory specified by the current artifact schema so host supervision can validate them.",
    ]
    return "\n".join(f"- {line}" for line in lines)


def _compact_contract_list(value: Any, *, limit: int | None = None) -> list[str]:
    if not isinstance(value, list):
        return []
    compact = [str(item).strip() for item in value if str(item).strip()]
    if limit is not None:
        return compact[:limit]
    return compact


__all__ = [
    "EXPERIMENT_SANDBOX_POLICY_LINES",
    "EXPERIMENT_STAGE_CONTRACTS",
    "EXPERIMENT_STAGE_ORDER",
    "EXPERIMENT_STAGE_PROTOCOL_LINES",
    "build_sandbox_policy_text",
    "build_stage_contract_models",
    "build_stage_contract_payloads",
    "build_stage_contract_text",
    "build_stage_contracts",
    "build_stage_protocol_text",
    "build_state_controller_protocol_text",
    "build_state_controller_sandbox_policy_text",
    "build_state_controller_stage_contract_text",
    "get_stage_contract",
    "get_stage_contract_model",
    "normalize_stage_contract_payloads",
    "resolve_stage_name",
]
