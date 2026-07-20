from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy
from typing import Any

from core.experiment_artifact_contracts import build_stage_generated_dir
from core.experiment_stage_contracts import resolve_stage_name
from core.project_reviewer_contract import build_project_reviewer_contract_for_llm
from core.stage_runtime_config import build_stage_runtime_config


REVIEW_BLOCKING_ACTION = "revise_hypothesis_faithful_implementation"
_VALID_REVIEW_GATE_STATUSES = {
    "blocked",
    "exhausted",
    "passed",
    "skipped",
    "pending",
}
SUPPORTED_REVIEW_STAGES = {
    "stage1_basic_validation",
    "stage2_real_dataset_validation",
    "stage3_systematic_tuning",
    "stage4_research_exploration",
    "stage5_component_ablation",
}
_MAX_ENTRYPOINTS = 2
_MAX_ENTRYPOINT_CHARS = 4000
_MAX_LLM_ENTRYPOINT_CHARS = 2400
_MAX_HISTORY_ITEMS = 6
_MAX_CHANGES = 4
_MAX_ISSUES = 4
_DEFAULT_MAX_ROUNDS = 2
_MAX_LLM_CONTEXT_ITEMS = 4
_MAX_LLM_CONTEXT_ITEM_CHARS = 120
_MAX_LLM_CONTEXT_VALUE_CHARS = 180
_MAX_LLM_CONTRACT_ITEMS = 4
_MAX_LLM_CONTRACT_ITEM_CHARS = 120
_MAX_LLM_CONTRACT_VALUE_CHARS = 240
_HYPOTHESIS_STOPWORDS = {
    "about",
    "across",
    "analysis",
    "approach",
    "better",
    "claim",
    "data",
    "dataset",
    "datasets",
    "domain",
    "evaluation",
    "experiment",
    "for",
    "from",
    "goal",
    "hypothesis",
    "improve",
    "improves",
    "improving",
    "into",
    "method",
    "model",
    "modeling",
    "models",
    "performance",
    "prediction",
    "predictive",
    "project",
    "real",
    "research",
    "results",
    "stage",
    "structure",
    "structures",
    "study",
    "system",
    "task",
    "through",
    "using",
    "validation",
    "with",
}
_SHORT_TECHNICAL_TOKENS = {"vae", "rvq", "bert", "gcn", "gnn", "lstm", "cnn", "rnn", "se3"}
_PROXY_MARKERS = (
    "simple ",
    "np.random.normal",
    "gaussian noise",
    "placeholder",
    "proxy",
    "dummy",
    "toy ",
    "baseline",
)
_STAGE1_PROXY_DISCLAIMER_MARKERS = (
    "stage 1 proxy",
    "lightweight proxy",
    "proxy prototype",
    "toy ",
    "placeholder",
    "not a full bioemu reproduction",
    "not a full reproduction",
    "not a faithful implementation",
    "frozen lightweight encoder",
    "ca-coordinate",
    "residue-order truncation",
)
_STAGE1_LATENT_ENSEMBLE_HYPOTHESIS_MARKERS = (
    "latent",
    "mixture",
    "ensemble",
)
_STAGE1_STATE_CONDITIONING_HYPOTHESIS_MARKERS = (
    "apo/holo",
    "apo holo",
    "state conditioning",
    "state embedding",
    "conditioned latent",
)
_STAGE1_BEST_OF_K_HYPOTHESIS_MARKERS = (
    "best-of-k",
    "best of k",
)
_STAGE1_BEST_OF_K_CODE_MARKERS = (
    "best_of_k",
    "best-of-k",
    "best of k",
    "k candidates",
    "candidate backbone",
)
_STAGE1_KL_HYPOTHESIS_MARKERS = (
    " kl ",
    "kl term",
    "kl warm-up",
    "kl warmup",
    "kullback",
)
_STAGE1_KL_CODE_MARKERS = (
    " kl ",
    "kl_loss",
    "kl term",
    "kld",
    "kullback",
)
_STAGE1_LATENT_SAMPLING_CODE_MARKERS = (
    "logvar",
    "log_var",
    "variance",
    "randn_like",
    "sample(",
    "sample_latent",
    "reparameter",
    "std =",
)
_COMPONENT_ALIAS_GROUPS = {
    "se3equivariantencoder": (
        "se3",
        "explicitse3equivariantencoder",
        "encode_coordinates",
        "distance_encoder",
        "coord_updater",
        "updated_coords",
    ),
    "tokenizer": (
        "tokenizer",
        "structuraltokenizer",
        "token_indices",
    ),
    "residualvq": (
        "residualvq",
        "residualvectorquantization",
        "codebooks",
        "commitment_loss",
        "vq_loss",
        "quantized",
    ),
    "predictor": (
        "predictor",
        "tokenpredictor",
        "transformer",
        "token_logits",
    ),
    "decoder": (
        "decoder",
        "decoder_layers",
        "x_recon",
    ),
    "structurereconstruction": (
        "structurereconstructor",
        "explicitstructurereconstructor",
        "reconstruct_from_tokens",
        "reconstruction_mlp",
        "x_recon",
    ),
    "egnndecoder": (
        "egnndecoder",
        "simpleegnndecoder",
        "edge_mlp",
        "coord_mlp",
        "decoder_layers",
    ),
    "hierarchicaldiscretetokens": (
        "hierarchical discrete tokens",
        "hierarchical_discrete_tokens",
        "tokens_list",
        "token_indices",
        "num_codebooks",
        "codebook",
    ),
    "residualvectorquantizer": (
        "residualvectorquantizer",
        "residualvectorquantizer",
        "codebooks",
        "quantize_single",
        "tokens_list",
        "vq_loss",
    ),
}
_STAGE2_SIGNATURE_GROUPS = (
    (
        "se3",
        "random_rotate_translate",
        "se3_token_agreement",
        "explicitse3equivariantencoder",
        "encode_coordinates",
        "verify_se3_invariance",
    ),
    (
        "tokenizer",
        "structuraltokenizer",
        "token_indices",
        "hierarchical_discrete_tokens",
        "tokens_list",
    ),
    (
        "residualvq",
        "residualvectorquantizer",
        "codebooks",
        "commitment_loss",
        "vq_loss",
        "quantize_single",
    ),
    (
        "egnndecoder",
        "decoder_layers",
        "edge_mlp",
        "coord_mlp",
        "explicitstructurereconstructor",
        "reconstruct_from_tokens",
        "reconstruction_mlp",
    ),
)
_STAGE3_TUNING_SIGNATURE_GROUPS = (
    ("learning_rate", "lr=", "lr ", "lr_scheduler", "scheduler"),
    ("batch_size", "epochs", "num_epochs", "optimizer"),
    ("grid_search", "random_search", "optuna", "trial", "search_space", "sweep"),
    ("best_config", "best_params", "best_metric", "baseline_metrics"),
)
_STAGE4_EXPLORATION_SIGNATURE_GROUPS = (
    ("variant", "experimental", "exploration", "novel", "modification"),
    ("aux_loss", "regularizer", "augmentation", "adapter", "residual_gate"),
    ("load_dataset", "huggingface", "datasets.", "dataset_list", "dataset_name"),
    ("multi_dataset", "for dataset in", "dataset_id", "validation_sets"),
)
_STAGE4_MODIFICATION_SIGNATURE_GROUPS = _STAGE4_EXPLORATION_SIGNATURE_GROUPS[:2]
_STAGE5_ABLATION_SIGNATURE_GROUPS = (
    ("ablation", "ablate", "without_", "disable_", "drop_", "remove_"),
    ("component", "module", "variant_name", "config_name", "setting_name"),
    ("shared_dataset", "same_dataset", "fixed_seed", "same_budget", "matched_budget"),
    ("fairness", "controlled", "comparison_rows", "results_table", "pandas.dataframe"),
)
_STAGE5_FAIRNESS_BOOLEAN_KEYS = (
    "same_dataset",
    "same_budget",
    "same_seed",
    "same_metric",
    "same_evaluation_protocol",
)
_STAGE5_EXPLICIT_BUDGET_KEYS = (
    "budget",
    "compute_budget",
    "epochs",
    "num_epochs",
    "batch_size",
    "train_steps",
    "max_steps",
)
_STAGE5_EXPLICIT_PROTOCOL_KEYS = (
    "metric_name",
    "primary_metric",
    "evaluation_protocol",
    "eval_protocol",
    "eval_split",
    "split",
)
_STAGE3_TUNING_SUPPORT_PACKAGE_MARKERS = (
    "optuna",
    "ray[tune]",
    "ray tune",
    "wandb",
    "weights & biases",
    "tensorboard",
    "hydra",
    "omegaconf",
    "ax-platform",
    "hyperopt",
    "nevergrad",
    "scikit-optimize",
    "skopt",
)
_STAGE3_ARCHITECTURE_PACKAGE_MARKERS = (
    "transformers",
    "timm",
    "diffusers",
    "fairseq",
    "torch_geometric",
    "torch-geometric",
    "pyg",
    "dgl",
    "e3nn",
    "detectron2",
    "mmcv",
    "mmdet",
)
_STAGE_REVIEW_EVIDENCE_KEYS = {
    "stage1_basic_validation": ("hypothesis_faithful_validation",),
    "stage2_real_dataset_validation": ("hypothesis_faithful_validation",),
    "stage3_systematic_tuning": ("tuning_history", "best_config", "baseline_comparison"),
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
_STAGE_ROOT_HINTS = {
    "stage1_basic_validation": ("stage1",),
    "stage2_real_dataset_validation": ("stage2",),
    "stage3_systematic_tuning": ("stage3",),
    "stage4_research_exploration": ("stage4",),
    "stage5_component_ablation": ("stage5",),
}


def _normalize_text_list(value: Any, *, limit: int | None = None) -> list[str]:
    if not isinstance(value, list):
        return []
    normalized = [str(item).strip() for item in value if str(item).strip()]
    if limit is not None:
        return normalized[:limit]
    return normalized


def _truncate_text(text: Any, *, limit: int) -> str:
    normalized = str(text or "").strip()
    if len(normalized) <= limit:
        return normalized
    return normalized[: max(0, limit - 3)] + "..."


def _extract_json_object(text: str) -> dict[str, Any]:
    if not isinstance(text, str) or not text.strip():
        return {}
    stripped = text.strip()
    try:
        payload = json.loads(stripped)
        return payload if isinstance(payload, dict) else {}
    except Exception:
        pass
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start < 0 or end <= start:
        return {}
    try:
        payload = json.loads(stripped[start : end + 1])
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _serialize_size_json(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    except TypeError:
        return json.dumps(str(value or ""), ensure_ascii=False, sort_keys=True)


def _normalize_review_history_for_prompt(review_history: Any) -> list[str]:
    if not isinstance(review_history, list):
        return []
    normalized: list[str] = []
    for item in review_history:
        if isinstance(item, dict):
            parts = [
                f"attempt={int(item.get('attempt', 0) or 0)}"
                if item.get("attempt") is not None
                else "",
                f"verdict={str(item.get('verdict', '') or '').strip()}",
                f"gate_status={str(item.get('gate_status', '') or '').strip()}",
                f"source={str(item.get('source', '') or '').strip()}",
                f"cached={bool(item.get('used_cached_result', False))}",
            ]
            digest = str(item.get("digest", "") or "").strip()
            if digest:
                parts.append(f"digest={digest}")
            summary = str(item.get("summary", "") or "").strip()
            if summary:
                parts.append(f"summary={_truncate_text(summary, limit=160)}")
            rendered = "; ".join(part for part in parts if part)
        else:
            rendered = str(item or "").strip()
        if rendered:
            normalized.append(rendered)
    return normalized[-_MAX_HISTORY_ITEMS:]


def _normalize_truncated_text_list(
    value: Any,
    *,
    limit: int,
    item_limit: int = _MAX_LLM_CONTEXT_ITEM_CHARS,
) -> list[str]:
    return [
        _truncate_text(item, limit=item_limit)
        for item in _normalize_text_list(value, limit=limit)
    ]


def _render_compact_contract_items(
    value: Any,
    *,
    limit: int = _MAX_LLM_CONTRACT_ITEMS,
    item_limit: int = _MAX_LLM_CONTRACT_ITEM_CHARS,
) -> str:
    normalized_values = _normalize_text_list(value)
    compact_values = _normalize_truncated_text_list(
        normalized_values,
        limit=limit,
        item_limit=item_limit,
    )
    if not compact_values:
        return ""
    rendered = "; ".join(compact_values)
    extra_count = len(normalized_values) - len(compact_values)
    if extra_count > 0:
        rendered += f"; +{extra_count} more"
    return rendered


def _build_stage_contract_for_llm(
    stage_requirement: Any,
    *,
    current_stage: str,
) -> str:
    normalized_stage = resolve_stage_name(current_stage, "stage1_basic_validation")
    contract = (
        stage_requirement.get("contract", {})
        if isinstance(stage_requirement, dict)
        and isinstance(stage_requirement.get("contract", {}), dict)
        else {}
    )
    if not contract:
        return f"Stage: {normalized_stage}"

    lines = [f"Stage: {normalized_stage}"]

    goal = _truncate_text(
        contract.get("goal", ""),
        limit=_MAX_LLM_CONTRACT_VALUE_CHARS,
    )
    if goal:
        lines.append(f"Goal: {goal}")

    allowed_data = _render_compact_contract_items(
        contract.get("allowed_data", []),
        limit=3,
        item_limit=100,
    )
    if allowed_data:
        lines.append(f"Allowed data: {allowed_data}")

    rules = _render_compact_contract_items(
        contract.get("rules", []),
        limit=4,
        item_limit=110,
    )
    if rules:
        lines.append(f"Key rules: {rules}")

    required_evidence = _render_compact_contract_items(
        contract.get("required_evidence", []),
        limit=5,
        item_limit=100,
    )
    if required_evidence:
        lines.append(f"Required evidence: {required_evidence}")

    exit_criteria = _render_compact_contract_items(
        contract.get("exit_criteria", []),
        limit=4,
        item_limit=110,
    )
    if exit_criteria:
        lines.append(f"Exit gate: {exit_criteria}")

    return "\n".join(lines)


def _compact_stage_specific_review_context_for_llm(
    stage_specific_review_context: Any,
) -> dict[str, Any]:
    if not isinstance(stage_specific_review_context, dict):
        return {}
    compact: dict[str, Any] = {}
    for key, value in stage_specific_review_context.items():
        if not isinstance(value, dict):
            continue
        entry: dict[str, Any] = {}
        if "present" in value:
            entry["present"] = bool(value.get("present", False))

        for list_key, count_key in (
            ("keys", "key_count"),
            ("items", "item_count"),
            ("tokens", "token_count"),
        ):
            normalized_values = _normalize_text_list(value.get(list_key, []))
            compact_values = _normalize_truncated_text_list(
                normalized_values,
                limit=_MAX_LLM_CONTEXT_ITEMS,
                item_limit=64,
            )
            if compact_values:
                entry[list_key] = compact_values
            if len(normalized_values) > len(compact_values):
                entry[count_key] = len(normalized_values)

        scalar_value = str(value.get("value", "") or "").strip()
        if scalar_value:
            entry["value"] = _truncate_text(
                scalar_value,
                limit=_MAX_LLM_CONTEXT_VALUE_CHARS,
            )

        if entry:
            compact[str(key)] = entry
    return compact


def _build_review_context_for_llm(review_context: Any) -> dict[str, Any]:
    if not isinstance(review_context, dict):
        return {}

    llm_context: dict[str, Any] = {}

    code_entrypoints = _normalize_truncated_text_list(
        review_context.get("code_entrypoints", []),
        limit=_MAX_ENTRYPOINTS,
        item_limit=180,
    )
    if code_entrypoints:
        llm_context["code_entrypoints"] = code_entrypoints

    package_changes_all = _normalize_text_list(review_context.get("package_changes", []))
    package_changes = _normalize_truncated_text_list(
        package_changes_all,
        limit=_MAX_LLM_CONTEXT_ITEMS,
        item_limit=90,
    )
    if package_changes:
        llm_context["package_changes"] = package_changes
    if len(package_changes_all) > len(package_changes):
        llm_context["package_change_count"] = len(package_changes_all)

    dataset_context = (
        deepcopy(review_context.get("dataset_context", {}))
        if isinstance(review_context.get("dataset_context", {}), dict)
        else {}
    )
    if dataset_context:
        llm_context["dataset_context"] = dataset_context

    faithful_validation = (
        review_context.get("hypothesis_faithful_validation", {})
        if isinstance(review_context.get("hypothesis_faithful_validation", {}), dict)
        else {}
    )
    if faithful_validation:
        compact_validation: dict[str, Any] = {}
        status = str(faithful_validation.get("status", "") or "").strip()
        if status:
            compact_validation["status"] = status
        summary = _truncate_text(
            faithful_validation.get("summary", ""),
            limit=_MAX_LLM_CONTEXT_VALUE_CHARS,
        )
        if summary:
            compact_validation["summary"] = summary
        for list_key in (
            "core_hypothesis_components",
            "executed_components",
            "missing_critical_components",
            "proxy_or_placeholder_components",
        ):
            normalized_values = _normalize_text_list(faithful_validation.get(list_key, []))
            compact_values = _normalize_truncated_text_list(
                normalized_values,
                limit=_MAX_LLM_CONTEXT_ITEMS,
                item_limit=90,
            )
            if compact_values:
                compact_validation[list_key] = compact_values
            if len(normalized_values) > len(compact_values):
                compact_validation[f"{list_key}_count"] = len(normalized_values)
        if compact_validation:
            llm_context["hypothesis_faithful_validation"] = compact_validation

    stage_specific_evidence = _compact_stage_specific_review_context_for_llm(
        review_context.get("stage_specific_evidence", {})
    )
    if stage_specific_evidence:
        llm_context["stage_specific_evidence"] = stage_specific_evidence

    return llm_context


def _build_prompt_entrypoint_snippets(entrypoint_snippets: Any) -> list[dict[str, str]]:
    if not isinstance(entrypoint_snippets, list):
        return []
    snippets: list[dict[str, str]] = []
    for item in entrypoint_snippets[:_MAX_ENTRYPOINTS]:
        if not isinstance(item, dict):
            continue
        path = str(item.get("path", "") or "").strip()
        executable_excerpt = _truncate_text(
            item.get("executable_excerpt", ""),
            limit=_MAX_LLM_ENTRYPOINT_CHARS,
        )
        if not path and not executable_excerpt:
            continue
        snippets.append(
            {
                "path": path,
                "executable_excerpt": executable_excerpt,
            }
        )
    return snippets


def _build_review_prompt_sections(
    *,
    review_payload: dict[str, Any],
    heuristic_result: dict[str, Any],
    review_history: Any,
    review_attempt: int,
    max_rounds: int,
) -> dict[str, Any]:
    project_reviewer_contract_for_llm = str(
        review_payload.get("project_reviewer_contract_for_llm", "") or ""
    ).strip()
    stage_contract_for_llm = str(
        review_payload.get("stage_contract_for_llm", "") or ""
    ).strip()
    normalized_history = _normalize_review_history_for_prompt(review_history)
    history_block = (
        "\n".join(f"- {item}" for item in normalized_history)
        if normalized_history
        else "- none"
    )
    snippets = _build_prompt_entrypoint_snippets(
        review_payload.get("entrypoint_snippets", [])
    )
    heuristic_json = json.dumps(heuristic_result, ensure_ascii=False, indent=2)
    review_context_json = json.dumps(
        review_payload.get("review_context_for_llm", {}),
        ensure_ascii=False,
        indent=2,
    )
    snippets_json = json.dumps(snippets, ensure_ascii=False, indent=2)
    prompt = f"""
You are a strict implementation-fit reviewer for AI4S experiment validation.

Your job:
- Decide whether the executed implementation really satisfies the current stage contract and hypothesis intent.
- Catch cases where the script only creates valid artifacts or a simple runnable proxy without executing the hypothesis-faithful method path.
- Prefer concrete, code-grounded reasoning over generous interpretation.

Return JSON only with this schema:
{{
  "verdict": "pass" | "revise",
  "summary": "short summary",
  "rationale": "1-3 sentence rationale grounded in code and artifacts",
  "blocking_issues": ["issue 1", "issue 2"],
  "required_changes": ["change 1", "change 2"]
}}

Review constraints:
- Do not ask for more than {_MAX_CHANGES} required changes.
- Reuse prior feedback when it still applies; do not invent a brand-new critique angle every round.
- A runnable script plus passing artifact validator is not enough if the executable code does not actually implement the claimed hypothesis components.
- If the code only mentions claimed components inside artifact-writing JSON or report text, treat that as insufficient.
- Do not fail solely because of dataset provenance, artifact completeness, report wording, paper-entry readiness, or metric target gaps.
- Those non-code closure checks belong to the artifact/state validators unless they directly show the executable path is still a proxy or placeholder.

Current stage: {review_payload.get("current_stage", "")}
Review attempt: {review_attempt}/{max_rounds}

Project reviewer contract:
{project_reviewer_contract_for_llm}

Stage contract:
{stage_contract_for_llm}

Hypothesis:
{review_payload.get("hypothesis", "")}

Latest assistant message excerpt:
{review_payload.get("latest_message_excerpt", "")}

Prior review history:
{history_block}

Heuristic pre-check:
{heuristic_json}

Structured execution evidence excerpt:
{review_context_json}

Executable entrypoint excerpts:
{snippets_json}
""".strip()
    stage_specific_focus = str(
        review_payload.get("stage_specific_review_focus", "") or ""
    ).strip()
    if stage_specific_focus:
        prompt += "\n\nStage-specific reviewer focus:\n" + stage_specific_focus
    return {
        "history_block": history_block,
        "heuristic_json": heuristic_json,
        "review_context_json": review_context_json,
        "snippets_json": snippets_json,
        "normalized_history": normalized_history,
        "project_reviewer_contract_for_llm": project_reviewer_contract_for_llm,
        "stage_contract_for_llm": stage_contract_for_llm,
        "stage_specific_focus": stage_specific_focus,
        "prompt": prompt,
    }


def build_review_prompt_size_summary(
    *,
    review_payload: dict[str, Any],
    heuristic_result: dict[str, Any],
    review_history: Any,
    review_attempt: int,
    max_rounds: int,
) -> dict[str, Any]:
    sections = _build_review_prompt_sections(
        review_payload=review_payload,
        heuristic_result=heuristic_result,
        review_history=review_history,
        review_attempt=review_attempt,
        max_rounds=max_rounds,
    )
    raw_review_context_json = _serialize_size_json(review_payload.get("review_context", {}))
    raw_entrypoint_snippets_json = _serialize_size_json(
        review_payload.get("entrypoint_snippets", [])
    )
    payload_section_chars = {
        "project_reviewer_contract_for_llm": len(
            str(review_payload.get("project_reviewer_contract_for_llm", "") or "")
        ),
        "stage_contract_for_llm": len(
            str(review_payload.get("stage_contract_for_llm", "") or "")
        ),
        "review_context_json": len(raw_review_context_json),
        "review_context_for_llm_json": len(sections["review_context_json"]),
        "entrypoint_snippets_json": len(raw_entrypoint_snippets_json),
        "prompt_entrypoint_snippets_json": len(sections["snippets_json"]),
    }
    prompt_section_chars = {
        "project_reviewer_contract_for_llm": len(
            sections["project_reviewer_contract_for_llm"]
        ),
        "stage_contract_for_llm": len(sections["stage_contract_for_llm"]),
        "hypothesis": len(str(review_payload.get("hypothesis", "") or "")),
        "latest_message_excerpt": len(
            str(review_payload.get("latest_message_excerpt", "") or "")
        ),
        "history_block": len(sections["history_block"]),
        "heuristic_precheck_json": len(sections["heuristic_json"]),
        "review_context_for_llm_json": len(sections["review_context_json"]),
        "prompt_entrypoint_snippets_json": len(sections["snippets_json"]),
        "stage_specific_focus": len(sections["stage_specific_focus"]),
    }
    return {
        "payload_section_chars": payload_section_chars,
        "prompt_section_chars": prompt_section_chars,
        "prompt_chars": len(sections["prompt"]),
        "entrypoint_count": len(
            [
                item
                for item in review_payload.get("entrypoint_snippets", [])
                if isinstance(item, dict)
            ]
        ),
        "history_items": len(sections["normalized_history"]),
    }


def _entrypoint_matches_stage(entrypoint: str, current_stage: str) -> bool:
    normalized_path = str(entrypoint or "").strip().replace("\\", "/").lower()
    normalized_stage = resolve_stage_name(current_stage, "")
    if not normalized_path or not normalized_stage:
        return False

    expected_generated_dir = build_stage_generated_dir(normalized_stage).lower()
    if normalized_path.startswith(expected_generated_dir.lower()):
        return True

    stage_hints = _STAGE_ROOT_HINTS.get(normalized_stage, ())
    if any(f"/{hint}/" in normalized_path for hint in stage_hints):
        return True

    filename = normalized_path.rsplit("/", 1)[-1]
    return any(hint in filename for hint in stage_hints)


def _resolve_review_gate_status(
    *,
    verdict: str,
    round_limit_reached: bool,
    explicit_status: str = "",
) -> str:
    normalized_verdict = str(verdict or "").strip().lower()
    if normalized_verdict == "revise":
        return "exhausted" if round_limit_reached else "blocked"
    if normalized_verdict in {"pass", "passed"}:
        return "passed"
    if normalized_verdict == "skipped":
        return "skipped"
    normalized_status = str(explicit_status or "").strip().lower()
    if normalized_status in _VALID_REVIEW_GATE_STATUSES:
        return normalized_status
    return "pending"


def _resolve_review_policy(*, verdict: str, gate_status: str) -> str:
    if str(verdict or "").strip().lower() == "revise" and gate_status == "exhausted":
        return "force_artifact_phase_after_round_limit"
    return ""


def _released_review_next_action(current_stage: str) -> str:
    normalized_stage = str(current_stage or "").strip()
    if normalized_stage == "stage1_basic_validation":
        return "obtain_runnable_experiment_signal"
    if normalized_stage in SUPPORTED_REVIEW_STAGES:
        return f"continue_{normalized_stage}"
    return "continue_current_stage"


def _build_skipped_result(*, current_stage: str, summary: str) -> dict[str, Any]:
    return {
        "applicable": False,
        "findings_verdict": "skipped",
        "verdict": "skipped",
        "gate_status": "skipped",
        "current_stage": current_stage,
        "implementation_digest": "",
        "review_attempt": 0,
        "max_rounds": 0,
        "used_cached_result": False,
        "round_limit_reached": False,
        "policy": "",
        "review_source": "skipped",
        "origin_review_source": "skipped",
        "summary": str(summary or "").strip() or "Implementation review skipped.",
        "rationale": "",
        "reasons": [],
        "blocking_issues": [],
        "required_changes": [],
        "entrypoints": [],
        "evidence_paths": [],
    }


def should_dispatch_review_feedback(
    supervision_state: dict[str, Any] | None,
    *,
    current_stage: str,
) -> bool:
    if not isinstance(supervision_state, dict):
        return True
    review_root = (
        supervision_state.get("implementation_fit_review", {})
        if isinstance(supervision_state.get("implementation_fit_review", {}), dict)
        else {}
    )
    stages = (
        review_root.get("stages", {})
        if isinstance(review_root.get("stages", {}), dict)
        else {}
    )
    stage_review = (
        stages.get(current_stage, {})
        if isinstance(stages.get(current_stage, {}), dict)
        else {}
    )
    latest_result = (
        stage_review.get("latest_result", {})
        if isinstance(stage_review.get("latest_result", {}), dict)
        else {}
    )
    current_digest = str(latest_result.get("implementation_digest", "") or "").strip()
    if not current_digest:
        return True
    dispatch_root = (
        supervision_state.get("implementation_fit_review_dispatch", {})
        if isinstance(supervision_state.get("implementation_fit_review_dispatch", {}), dict)
        else {}
    )
    stage_dispatch = (
        dispatch_root.get(current_stage, {})
        if isinstance(dispatch_root.get(current_stage, {}), dict)
        else {}
    )
    last_digest = str(stage_dispatch.get("implementation_digest", "") or "").strip()
    return current_digest != last_digest


def get_pending_review_feedback_result(
    supervision_state: dict[str, Any] | None,
    *,
    current_stage: str,
) -> dict[str, Any]:
    if not isinstance(supervision_state, dict):
        return {}
    review_root = (
        supervision_state.get("implementation_fit_review", {})
        if isinstance(supervision_state.get("implementation_fit_review", {}), dict)
        else {}
    )
    stages = (
        review_root.get("stages", {})
        if isinstance(review_root.get("stages", {}), dict)
        else {}
    )
    stage_review = (
        stages.get(current_stage, {})
        if isinstance(stages.get(current_stage, {}), dict)
        else {}
    )
    pending_result = (
        stage_review.get("pending_result", {})
        if isinstance(stage_review.get("pending_result", {}), dict)
        else {}
    )
    return pending_result


def reset_stage_review_tracking(
    supervision_state: dict[str, Any] | None,
    *,
    current_stage: str,
    max_rounds: int,
    stage_instance_id: str = "",
    instance_counter: int = 0,
) -> None:
    if not isinstance(supervision_state, dict):
        return
    effective_max_rounds = max(1, int(max_rounds or _DEFAULT_MAX_ROUNDS))
    review_root = supervision_state.setdefault("implementation_fit_review", {})
    if not isinstance(review_root, dict):
        review_root = {}
        supervision_state["implementation_fit_review"] = review_root
    review_root["max_rounds"] = effective_max_rounds
    stages = review_root.setdefault("stages", {})
    if not isinstance(stages, dict):
        stages = {}
        review_root["stages"] = stages
    stages[current_stage] = {
        "max_rounds": effective_max_rounds,
        "reviewed_digests": [],
        "history": [],
        "latest_result": {},
        "pending_result": {},
        "last_digest": "",
        "dispatched_review_rounds": 0,
        "feedback_dispatch_count": 0,
        "stage_instance_id": str(stage_instance_id or "").strip(),
        "instance_counter": int(instance_counter or 0),
    }
    dispatch_root = (
        supervision_state.get("implementation_fit_review_dispatch", {})
        if isinstance(supervision_state.get("implementation_fit_review_dispatch", {}), dict)
        else {}
    )
    if isinstance(dispatch_root, dict):
        dispatch_root.pop(current_stage, None)


def record_review_feedback_dispatch(
    supervision_state: dict[str, Any] | None,
    *,
    current_stage: str,
    round_idx: int | None = None,
) -> None:
    if not isinstance(supervision_state, dict):
        return
    review_root = (
        supervision_state.get("implementation_fit_review", {})
        if isinstance(supervision_state.get("implementation_fit_review", {}), dict)
        else {}
    )
    stages = (
        review_root.get("stages", {})
        if isinstance(review_root.get("stages", {}), dict)
        else {}
    )
    stage_review = (
        stages.get(current_stage, {})
        if isinstance(stages.get(current_stage, {}), dict)
        else {}
    )
    effective_max_rounds = max(
        1,
        int(review_root.get("max_rounds", 0) or _DEFAULT_MAX_ROUNDS),
    )
    latest_result = (
        stage_review.get("latest_result", {})
        if isinstance(stage_review.get("latest_result", {}), dict)
        else {}
    )
    digest = str(latest_result.get("implementation_digest", "") or "").strip()
    review_attempt = int(latest_result.get("review_attempt", 0) or 0)
    gate_status = _resolve_review_gate_status(
        verdict=str(latest_result.get("verdict", "") or ""),
        round_limit_reached=bool(
            latest_result.get("round_limit_reached", False)
        ),
        explicit_status=str(latest_result.get("gate_status", "") or ""),
    )
    if not digest and review_attempt <= 0 and not gate_status:
        return
    dispatch_root = supervision_state.setdefault("implementation_fit_review_dispatch", {})
    if not isinstance(dispatch_root, dict):
        dispatch_root = {}
        supervision_state["implementation_fit_review_dispatch"] = dispatch_root
    previous_dispatch = (
        dispatch_root.get(current_stage, {})
        if isinstance(dispatch_root.get(current_stage, {}), dict)
        else {}
    )
    feedback_dispatch_count = max(
        int(stage_review.get("feedback_dispatch_count", 0) or 0),
        int(stage_review.get("dispatched_review_rounds", 0) or 0),
        int(review_attempt or 0),
    )
    repeated_feedback_dispatch = bool(
        digest
        and digest == str(previous_dispatch.get("implementation_digest", "") or "").strip()
        and review_attempt == int(previous_dispatch.get("review_attempt", 0) or 0)
        and gate_status == str(previous_dispatch.get("gate_status", "") or "").strip().lower()
    )
    if repeated_feedback_dispatch:
        feedback_dispatch_count += 1
    stage_review["feedback_dispatch_count"] = feedback_dispatch_count

    verdict = str(latest_result.get("verdict", "") or "").strip().lower()
    if (
        verdict == "revise"
        and gate_status == "blocked"
        and feedback_dispatch_count >= effective_max_rounds
    ):
        exhausted_result = deepcopy(latest_result)
        exhausted_result["review_attempt"] = max(
            int(exhausted_result.get("review_attempt", 0) or 0),
            feedback_dispatch_count,
            effective_max_rounds,
        )
        exhausted_result["round_limit_reached"] = True
        exhausted_result["gate_status"] = _resolve_review_gate_status(
            verdict=str(exhausted_result.get("verdict", "") or ""),
            round_limit_reached=True,
            explicit_status=str(exhausted_result.get("gate_status", "") or ""),
        )
        exhausted_result["policy"] = _resolve_review_policy(
            verdict=str(exhausted_result.get("verdict", "") or ""),
            gate_status=str(exhausted_result.get("gate_status", "") or ""),
        )
        sanitized_exhausted = ImplementationFitReviewer._sanitize_stored_result(
            exhausted_result,
            max_rounds=effective_max_rounds,
        )
        stage_review["latest_result"] = sanitized_exhausted
        stage_review["dispatched_review_rounds"] = max(
            int(stage_review.get("dispatched_review_rounds", 0) or 0),
            int(sanitized_exhausted.get("review_attempt", 0) or 0),
        )
        history = (
            list(stage_review.get("history", []))
            if isinstance(stage_review.get("history", []), list)
            else []
        )
        history_entry = ImplementationFitReviewer._build_history_entry(
            sanitized_exhausted
        )
        if history_entry and (not history or history[-1] != history_entry):
            history.append(history_entry)
        stage_review["history"] = history[-_MAX_HISTORY_ITEMS:]
        latest_result = sanitized_exhausted
        digest = str(latest_result.get("implementation_digest", "") or "").strip()
        review_attempt = int(latest_result.get("review_attempt", 0) or 0)
        gate_status = str(latest_result.get("gate_status", "") or "").strip().lower()
    dispatch_root[current_stage] = {
        "implementation_digest": digest,
        "review_attempt": review_attempt,
        "gate_status": gate_status,
        "review_source": str(latest_result.get("review_source", "") or "").strip(),
        "round": int(round_idx or 0),
        "feedback_dispatch_count": feedback_dispatch_count,
        "max_rounds": effective_max_rounds,
    }


class ImplementationFitReviewer:
    def __init__(
        self,
        *,
        enable_llm: bool = True,
        llm_client: Any | None = None,
    ) -> None:
        self.enable_llm = bool(enable_llm)
        self._llm_client = llm_client

    def review_stage_exit_candidate(
        self,
        *,
        adapter: Any,
        run_id: str,
        hypothesis: str,
        stage_state: dict[str, Any],
        artifact_probe: dict[str, Any],
        latest_message: str,
        supervision_state: dict[str, Any] | None,
        max_rounds: int = _DEFAULT_MAX_ROUNDS,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        normalized_stage_state = (
            deepcopy(stage_state) if isinstance(stage_state, dict) else {}
        )
        current_stage = str(
            normalized_stage_state.get("current_stage", "stage1_basic_validation")
            or "stage1_basic_validation"
        ).strip()
        review_payload = self._build_review_payload(
            adapter=adapter,
            run_id=run_id,
            hypothesis=hypothesis,
            current_stage=current_stage,
            stage_state=normalized_stage_state,
            artifact_probe=artifact_probe if isinstance(artifact_probe, dict) else {},
            latest_message=latest_message,
        )
        if not self._should_review_stage(
            normalized_stage_state,
            current_stage,
            review_payload=review_payload,
        ):
            return normalized_stage_state, _build_skipped_result(
                current_stage=current_stage,
                summary="Stage is not eligible for implementation-fit review.",
            )
        if not review_payload.get("implementation_digest"):
            return normalized_stage_state, _build_skipped_result(
                current_stage=current_stage,
                summary="Implementation-fit review skipped because no executable entrypoint evidence was available.",
            )

        stage_review_state = self._get_stage_review_state(
            supervision_state,
            current_stage=current_stage,
            max_rounds=max_rounds,
        )
        digest = str(review_payload.get("implementation_digest", "") or "").strip()
        latest_result = (
            deepcopy(stage_review_state.get("latest_result", {}))
            if isinstance(stage_review_state.get("latest_result", {}), dict)
            else {}
        )
        pending_result = (
            deepcopy(stage_review_state.get("pending_result", {}))
            if isinstance(stage_review_state.get("pending_result", {}), dict)
            else {}
        )
        effective_max_rounds = max(1, int(max_rounds or _DEFAULT_MAX_ROUNDS))
        committed_rounds = int(
            stage_review_state.get("dispatched_review_rounds", 0) or 0
        )

        if pending_result and digest and digest == str(
            pending_result.get("implementation_digest", "") or ""
        ).strip():
            cached = deepcopy(pending_result)
            cached["used_cached_result"] = True
            cached["max_rounds"] = effective_max_rounds
            cached["origin_review_source"] = str(
                cached.get("origin_review_source", "") or cached.get("review_source", "")
            ).strip()
            cached["review_attempt"] = max(
                1,
                int(cached.get("review_attempt", 0) or 0),
                committed_rounds + 1,
            )
            self._store_pending_review_result(
                supervision_state=supervision_state,
                current_stage=current_stage,
                max_rounds=max_rounds,
                result=cached,
            )
            return normalized_stage_state, cached

        if latest_result and digest and digest == str(
            stage_review_state.get("last_digest", "") or ""
        ).strip():
            cached = deepcopy(latest_result)
            cached["used_cached_result"] = True
            cached["max_rounds"] = effective_max_rounds
            cached["origin_review_source"] = str(
                cached.get("origin_review_source", "") or cached.get("review_source", "")
            ).strip()
            return normalized_stage_state, cached

        if committed_rounds >= effective_max_rounds:
            return normalized_stage_state, deepcopy(latest_result)

        review_attempt = committed_rounds + 1
        result = self._run_review(
            review_payload=review_payload,
            review_history=_normalize_text_list(stage_review_state.get("history", [])),
            review_attempt=review_attempt,
            max_rounds=effective_max_rounds,
        )
        if (
            str(result.get("verdict", "") or "").strip().lower() == "revise"
            and review_attempt >= effective_max_rounds
        ):
            result["round_limit_reached"] = True
            result["gate_status"] = _resolve_review_gate_status(
                verdict=str(result.get("verdict", "") or ""),
                round_limit_reached=True,
                explicit_status=str(result.get("gate_status", "") or ""),
            )
            result["policy"] = _resolve_review_policy(
                verdict=str(result.get("verdict", "") or ""),
                gate_status=str(result.get("gate_status", "") or ""),
            )
        self._store_pending_review_result(
            supervision_state=supervision_state,
            current_stage=current_stage,
            max_rounds=max_rounds,
            result=result,
        )
        return normalized_stage_state, result

    @staticmethod
    def _should_review_stage(
        stage_state: dict[str, Any],
        current_stage: str,
        *,
        review_payload: dict[str, Any],
    ) -> bool:
        if current_stage not in SUPPORTED_REVIEW_STAGES:
            return False
        if current_stage == "completed":
            return False
        if bool(stage_state.get("completed", False)):
            return False
        if not str(review_payload.get("implementation_digest", "") or "").strip():
            return False
        if bool(stage_state.get("current_stage_exit_ready", False)):
            return True
        if str(stage_state.get("next_action", "") or "").strip() == REVIEW_BLOCKING_ACTION:
            return True
        return bool(review_payload.get("entrypoints", []))

    def _build_review_payload(
        self,
        *,
        adapter: Any,
        run_id: str,
        hypothesis: str,
        current_stage: str,
        stage_state: dict[str, Any],
        artifact_probe: dict[str, Any],
        latest_message: str,
    ) -> dict[str, Any]:
        details = (
            artifact_probe.get("details", {})
            if isinstance(artifact_probe.get("details", {}), dict)
            else {}
        )
        run_manifest_info = (
            details.get("run_manifest_json", {})
            if isinstance(details.get("run_manifest_json", {}), dict)
            else {}
        )
        report_info = (
            details.get("report_md", {})
            if isinstance(details.get("report_md", {}), dict)
            else {}
        )
        dataset_manifest_info = (
            details.get("dataset_manifest_json", {})
            if isinstance(details.get("dataset_manifest_json", {}), dict)
            else {}
        )
        run_manifest_path = str(run_manifest_info.get("path", "") or "").strip()
        run_manifest_payload = self._load_json_file(
            adapter,
            run_id=run_id,
            path=run_manifest_path,
        )
        report_path = str(report_info.get("path", "") or "").strip()
        dataset_manifest_path = str(
            dataset_manifest_info.get("path", "") or ""
        ).strip()
        dataset_manifest_payload = self._load_json_file(
            adapter,
            run_id=run_id,
            path=dataset_manifest_path,
        )
        entrypoints = self._collect_entrypoints(
            run_manifest_payload,
            current_stage=current_stage,
        )
        stage_evidence = (
            run_manifest_payload.get("stage_evidence", {})
            if isinstance(run_manifest_payload.get("stage_evidence", {}), dict)
            else {}
        )
        faithful_validation = (
            stage_evidence.get("hypothesis_faithful_validation", {})
            if isinstance(stage_evidence.get("hypothesis_faithful_validation", {}), dict)
            else {}
        )
        stage_specific_review_context = self._build_stage_specific_review_context(
            current_stage=current_stage,
            stage_evidence=stage_evidence,
        )
        dataset_review_context = self._build_dataset_review_context(
            dataset_manifest_payload
        )
        package_changes = self._normalize_package_changes(
            run_manifest_payload.get("package_changes", [])
        )
        entrypoint_snippets = self._read_entrypoint_snippets(
            adapter,
            run_id=run_id,
            entrypoints=entrypoints,
        )
        digest_payload = {
            "current_stage": current_stage,
            "hypothesis": str(hypothesis or "").strip(),
            "entrypoints": [
                {
                    "path": str(item.get("path", "") or "").strip(),
                    "executable_excerpt": str(
                        item.get("executable_excerpt", "") or ""
                    ),
                }
                for item in entrypoint_snippets
                if isinstance(item, dict)
            ],
            "stage_specific_evidence": stage_specific_review_context,
            "dataset_review_context": dataset_review_context,
            "package_changes": package_changes,
        }
        implementation_digest = hashlib.sha256(
            json.dumps(
                digest_payload,
                ensure_ascii=False,
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()
        stage_runtime_config = build_stage_runtime_config(current_stage)
        stage_requirement = (
            stage_runtime_config.get("stage_requirement", {})
            if isinstance(stage_runtime_config.get("stage_requirement", {}), dict)
            else {}
        )
        reviewer_requirement = (
            stage_runtime_config.get("reviewer_requirement", {})
            if isinstance(stage_runtime_config.get("reviewer_requirement", {}), dict)
            else {}
        )
        review_context = {
            "code_entrypoints": entrypoints,
            "package_changes": package_changes,
            "dataset_context": dataset_review_context,
            "hypothesis_faithful_validation": {
                "status": str(faithful_validation.get("status", "") or "").strip(),
                "core_hypothesis_components": _normalize_text_list(
                    faithful_validation.get("core_hypothesis_components", [])
                ),
                "executed_components": _normalize_text_list(
                    faithful_validation.get("executed_components", [])
                ),
                "missing_critical_components": _normalize_text_list(
                    faithful_validation.get("missing_critical_components", [])
                ),
                "proxy_or_placeholder_components": _normalize_text_list(
                    faithful_validation.get("proxy_or_placeholder_components", [])
                ),
                "summary": _truncate_text(
                    faithful_validation.get("summary", ""),
                    limit=260,
                ),
            },
            "stage_specific_evidence": stage_specific_review_context,
        }
        return {
            "current_stage": current_stage,
            "stage_contract_for_llm": _build_stage_contract_for_llm(
                stage_requirement,
                current_stage=current_stage,
            ),
            "project_reviewer_contract_for_llm": build_project_reviewer_contract_for_llm(
                reviewer_requirement.get("reviewer_contract", {})
            ),
            "stage_state": deepcopy(stage_state),
            "hypothesis": str(hypothesis or "").strip(),
            "latest_message_excerpt": _truncate_text(latest_message, limit=1200),
            "run_manifest_path": run_manifest_path,
            "run_manifest_stage_name": str(
                run_manifest_payload.get("stage_name", "")
                or run_manifest_payload.get("stage", "")
                or ""
            ).strip(),
            "report_path": report_path,
            "dataset_manifest_path": dataset_manifest_path,
            "review_context": review_context,
            "review_context_for_llm": _build_review_context_for_llm(review_context),
            "entrypoints": entrypoints,
            "entrypoint_snippets": entrypoint_snippets,
            "stage_specific_review_focus": reviewer_requirement.get(
                "stage_specific_focus",
                "",
            ),
            "implementation_digest": implementation_digest if entrypoint_snippets else "",
        }

    @staticmethod
    def _read_text_file(adapter: Any, *, run_id: str, path: str) -> str:
        if not run_id or not str(path or "").strip():
            return ""
        read_conversation_file = getattr(adapter, "read_conversation_file", None)
        if not callable(read_conversation_file):
            return ""
        try:
            return str(read_conversation_file(run_id, path) or "")
        except Exception:
            return ""

    def _load_json_file(self, adapter: Any, *, run_id: str, path: str) -> dict[str, Any]:
        text = self._read_text_file(adapter, run_id=run_id, path=path)
        if not text.strip():
            return {}
        try:
            payload = json.loads(text)
        except Exception:
            return {}
        return payload if isinstance(payload, dict) else {}

    @staticmethod
    def _normalize_package_changes(value: Any) -> list[str]:
        if not isinstance(value, list):
            return []
        normalized: list[str] = []
        for item in value:
            if isinstance(item, dict):
                rendered = json.dumps(item, ensure_ascii=False, sort_keys=True)
            else:
                rendered = str(item or "").strip()
            if rendered and rendered not in normalized:
                normalized.append(rendered)
        return normalized[:12]

    @staticmethod
    def _normalize_entrypoint_candidates(
        value: Any,
        *,
        limit: int = _MAX_ENTRYPOINTS,
    ) -> list[str]:
        if not isinstance(value, list):
            return []
        normalized: list[str] = []
        for item in value:
            if isinstance(item, dict):
                candidate = str(
                    item.get("path", "") or item.get("entrypoint", "") or item.get("command", "")
                ).strip()
            else:
                candidate = str(item or "").strip()
            if candidate and candidate not in normalized:
                normalized.append(candidate)
            if len(normalized) >= max(1, int(limit or _MAX_ENTRYPOINTS)):
                break
        return normalized

    @staticmethod
    def _build_dataset_review_context(dataset_manifest_payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(dataset_manifest_payload, dict) or not dataset_manifest_payload:
            return {}
        data_source = (
            dataset_manifest_payload.get("data_source", {})
            if isinstance(dataset_manifest_payload.get("data_source", {}), dict)
            else {}
        )
        if not data_source:
            data_source = {
                "source": dataset_manifest_payload.get("source", ""),
                "dataset_name": dataset_manifest_payload.get("dataset_name", ""),
                "dataset_id": dataset_manifest_payload.get("dataset_id", ""),
            }
        is_real_data = dataset_manifest_payload.get("is_real_data")
        if not isinstance(is_real_data, bool):
            nested_is_real_data = data_source.get("is_real_data")
            if isinstance(nested_is_real_data, bool):
                is_real_data = nested_is_real_data
        return {
            "source": str(data_source.get("source", "") or "").strip(),
            "dataset_name": str(data_source.get("dataset_name", "") or "").strip(),
            "dataset_id": str(data_source.get("dataset_id", "") or "").strip(),
            "citation": str(data_source.get("citation", "") or "").strip(),
            "url": str(data_source.get("url", "") or "").strip(),
            "is_real_data": bool(is_real_data) if isinstance(is_real_data, bool) else False,
        }

    @staticmethod
    def _collect_entrypoints(
        run_manifest_payload: dict[str, Any],
        *,
        current_stage: str,
    ) -> list[str]:
        if not isinstance(run_manifest_payload, dict):
            return []
        code_entrypoints = ImplementationFitReviewer._normalize_entrypoint_candidates(
            run_manifest_payload.get("code_entrypoints", []),
            limit=16,
        )
        stage_evidence = (
            run_manifest_payload.get("stage_evidence", {})
            if isinstance(run_manifest_payload.get("stage_evidence", {}), dict)
            else {}
        )
        stage2_faithful = (
            stage_evidence.get("hypothesis_faithful_validation", {})
            if isinstance(stage_evidence.get("hypothesis_faithful_validation", {}), dict)
            else {}
        )
        evidence = (
            stage2_faithful.get("evidence", {})
            if isinstance(stage2_faithful.get("evidence", {}), dict)
            else {}
        )
        faith_entrypoints = _normalize_text_list(evidence.get("entrypoints", []))
        evidence_entrypoints: list[str] = []
        for value in stage_evidence.values():
            if not isinstance(value, dict):
                continue
            evidence_entrypoints.extend(
                _normalize_text_list(value.get("entrypoints", []))
            )
            nested_evidence = (
                value.get("evidence", {})
                if isinstance(value.get("evidence", {}), dict)
                else {}
            )
            evidence_entrypoints.extend(
                _normalize_text_list(nested_evidence.get("entrypoints", []))
            )
        merged: list[str] = []
        for candidate in [*code_entrypoints, *faith_entrypoints, *evidence_entrypoints]:
            if candidate not in merged:
                merged.append(candidate)
        stage_local = [
            candidate
            for candidate in merged
            if _entrypoint_matches_stage(candidate, current_stage)
        ]
        if stage_local:
            return stage_local[:_MAX_ENTRYPOINTS]
        return merged[:_MAX_ENTRYPOINTS]

    def _read_entrypoint_snippets(
        self,
        adapter: Any,
        *,
        run_id: str,
        entrypoints: list[str],
    ) -> list[dict[str, Any]]:
        snippets: list[dict[str, Any]] = []
        for entrypoint in entrypoints[:_MAX_ENTRYPOINTS]:
            content = self._read_text_file(adapter, run_id=run_id, path=entrypoint)
            if not content.strip():
                continue
            executable_excerpt, artifact_excerpt = self._split_code_sections(content)
            review_excerpt = self._build_executable_review_excerpt(executable_excerpt)
            snippets.append(
                {
                    "path": entrypoint,
                    "content_excerpt": _truncate_text(content, limit=_MAX_ENTRYPOINT_CHARS),
                    "executable_excerpt": _truncate_text(
                        review_excerpt,
                        limit=min(_MAX_ENTRYPOINT_CHARS * 2, 8000),
                    ),
                    "artifact_excerpt": _truncate_text(artifact_excerpt, limit=1200),
                }
            )
        return snippets

    @staticmethod
    def _split_code_sections(content: str) -> tuple[str, str]:
        if not isinstance(content, str):
            return "", ""
        split_markers = (
            "\n# 3. Write Artifacts",
            "\nrun_manifest =",
            "\nstage_evidence =",
            "\nreport =",
        )
        lowered = content.lower()
        split_idx = len(content)
        for marker in split_markers:
            idx = lowered.find(marker.lower())
            if idx >= 0:
                split_idx = min(split_idx, idx)
        if split_idx >= len(content):
            return content, ""
        return content[:split_idx], content[split_idx:]

    @staticmethod
    def _build_executable_review_excerpt(content: str) -> str:
        if not isinstance(content, str):
            return ""
        normalized = content.strip()
        if not normalized:
            return ""

        head = _truncate_text(normalized, limit=2400)
        signature_lines = [
            line.rstrip()
            for line in normalized.splitlines()
            if line.lstrip().startswith(("class ", "def "))
        ]
        constructor_lines = [
            line.rstrip()
            for line in normalized.splitlines()
            if "self." in line and "=" in line and "(" in line
        ]

        sections = [head]
        if signature_lines:
            sections.append(
                "# Structural Signatures\n"
                + _truncate_text("\n".join(signature_lines), limit=2400)
            )
        if constructor_lines:
            sections.append(
                "# Runtime Wiring\n"
                + _truncate_text("\n".join(constructor_lines), limit=2400)
            )
        return "\n\n".join(section for section in sections if section.strip())

    def _run_review(
        self,
        *,
        review_payload: dict[str, Any],
        review_history: list[str],
        review_attempt: int,
        max_rounds: int,
    ) -> dict[str, Any]:
        heuristic_result = self._run_heuristic_review(
            review_payload,
            review_attempt=review_attempt,
            max_rounds=max_rounds,
        )
        llm_result = self._run_llm_review(
            review_payload=review_payload,
            review_history=review_history,
            heuristic_result=heuristic_result,
            review_attempt=review_attempt,
            max_rounds=max_rounds,
        )
        if llm_result:
            return self._normalize_result(
                llm_result,
                fallback=heuristic_result,
                review_payload=review_payload,
                review_attempt=review_attempt,
                max_rounds=max_rounds,
                review_source="llm",
            )
        return heuristic_result

    def _run_llm_review(
        self,
        *,
        review_payload: dict[str, Any],
        review_history: list[str],
        heuristic_result: dict[str, Any],
        review_attempt: int,
        max_rounds: int,
    ) -> dict[str, Any]:
        if not self.enable_llm:
            return {}
        llm = self._get_llm_client()
        if llm is None:
            return {}
        prompt = _build_review_prompt_sections(
            review_payload=review_payload,
            heuristic_result=heuristic_result,
            review_history=review_history,
            review_attempt=review_attempt,
            max_rounds=max_rounds,
        )["prompt"]
        try:
            if callable(llm) and not hasattr(llm, "chat"):
                response = llm(prompt)
            else:
                response = llm.chat(
                    system_prompt=(
                        "You review whether the executor implemented the scientific requirement faithfully. "
                        "You are strict and return JSON only."
                    ),
                    user_prompt=prompt,
                    temperature=0.1,
                    timeout=90,
                )
        except Exception:
            return {}
        return _extract_json_object(str(response or ""))

    def _get_llm_client(self) -> Any | None:
        if self._llm_client is not None:
            return self._llm_client
        try:
            from core.llm import LLMProvider
        except Exception:
            return None
        try:
            self._llm_client = LLMProvider()
        except Exception:
            return None
        return self._llm_client

    def _run_heuristic_review(
        self,
        review_payload: dict[str, Any],
        *,
        review_attempt: int,
        max_rounds: int,
    ) -> dict[str, Any]:
        current_stage = str(
            review_payload.get("current_stage", "stage1_basic_validation")
            or "stage1_basic_validation"
        ).strip()
        run_manifest_stage = resolve_stage_name(
            review_payload.get("run_manifest_stage_name", ""),
            "",
        )
        review_context = (
            review_payload.get("review_context", {})
            if isinstance(review_payload.get("review_context", {}), dict)
            else {}
        )
        stage_evidence = (
            review_context.get("stage_specific_evidence", {})
            if isinstance(review_context.get("stage_specific_evidence", {}), dict)
            else {}
        )
        faithful_validation = (
            review_context.get("hypothesis_faithful_validation", {})
            if isinstance(review_context.get("hypothesis_faithful_validation", {}), dict)
            else {}
        )
        core_components = _normalize_text_list(
            faithful_validation.get("core_hypothesis_components", [])
        )
        snippets = [
            item
            for item in review_payload.get("entrypoint_snippets", [])
            if isinstance(item, dict)
        ]
        entrypoints = _normalize_text_list(review_payload.get("entrypoints", []))
        executable_text = "\n".join(
            str(item.get("executable_excerpt", "") or "") for item in snippets
        ).lower()
        raw_text = "\n".join(
            str(item.get("content_excerpt", "") or "") for item in snippets
        ).lower()
        hypothesis_text = str(review_payload.get("hypothesis", "") or "").lower()
        hypothesis_keywords = self._extract_hypothesis_keywords(
            str(review_payload.get("hypothesis", "") or "")
        )
        matched_keywords = [
            token
            for token in hypothesis_keywords
            if self._token_in_code(token, executable_text)
            or self._token_in_code(token, raw_text)
        ]
        proxy_markers = [
            marker for marker in _PROXY_MARKERS if marker in executable_text or marker in raw_text
        ]
        missing_components = [
            component
            for component in core_components
            if not self._component_in_code(
                component,
                executable_text=executable_text,
                raw_text=raw_text,
            )
        ]
        stage2_signature_count = self._count_stage2_signatures(
            executable_text=executable_text,
            raw_text=raw_text,
        )
        out_of_stage_entrypoints = [
            entrypoint
            for entrypoint in entrypoints
            if not _entrypoint_matches_stage(entrypoint, current_stage)
        ]

        blocking_issues: list[str] = []
        required_changes: list[str] = []

        if run_manifest_stage and run_manifest_stage != current_stage:
            blocking_issues.append(
                "run_manifest stage_name does not match the current review stage; the saved execution evidence is still labeled for "
                f"{run_manifest_stage} instead of {current_stage}."
            )
            required_changes.append(
                f"Rewrite the stage-local run_manifest for {current_stage}, rerun the current stage, and mirror the refreshed current-stage artifacts before requesting exit again."
            )

        if out_of_stage_entrypoints:
            blocking_issues.append(
                "The reviewed entrypoint set still points outside the current stage-owned code path: "
                + ", ".join(out_of_stage_entrypoints[:2])
                + "."
            )
            required_changes.append(
                f"Move or replace the runnable entrypoint so the current stage executes code owned by {build_stage_generated_dir(current_stage)}/ or a thin current-stage wrapper."
            )

        if core_components and missing_components:
            blocking_issues.append(
                "run_manifest claims hypothesis-faithful execution, but the executable code does not show the claimed core components outside artifact-writing sections: "
                + ", ".join(missing_components[:3])
                + "."
            )
            required_changes.append(
                "Implement and execute the claimed core hypothesis components in the runnable code path, then refresh run_manifest evidence so it reflects real execution rather than narrative labels."
            )

        if current_stage == "stage1_basic_validation":
            stage1_proxy_declared = any(
                marker in raw_text for marker in _STAGE1_PROXY_DISCLAIMER_MARKERS
            )
            expects_latent_ensemble = any(
                marker in hypothesis_text
                for marker in _STAGE1_LATENT_ENSEMBLE_HYPOTHESIS_MARKERS
            )
            expects_state_conditioning = any(
                marker in hypothesis_text
                for marker in _STAGE1_STATE_CONDITIONING_HYPOTHESIS_MARKERS
            )
            expects_best_of_k = any(
                marker in hypothesis_text
                for marker in _STAGE1_BEST_OF_K_HYPOTHESIS_MARKERS
            )
            expects_kl = any(
                marker in f" {hypothesis_text} " for marker in _STAGE1_KL_HYPOTHESIS_MARKERS
            )
            latent_sampling_present = any(
                marker in executable_text or marker in raw_text
                for marker in _STAGE1_LATENT_SAMPLING_CODE_MARKERS
            )
            best_of_k_present = any(
                marker in executable_text or marker in raw_text
                for marker in _STAGE1_BEST_OF_K_CODE_MARKERS
            )
            kl_present = any(
                marker in f" {executable_text} {raw_text} "
                for marker in _STAGE1_KL_CODE_MARKERS
            )
            distinctive_hypothesis_gaps = [
                token for token in hypothesis_keywords if token not in matched_keywords
            ]

            if stage1_proxy_declared and (
                distinctive_hypothesis_gaps
                or expects_latent_ensemble
                or expects_state_conditioning
                or expects_best_of_k
                or expects_kl
            ):
                highlighted_gaps = ", ".join(distinctive_hypothesis_gaps[:3]) or (
                    "the stated hypothesis mechanics"
                )
                blocking_issues.append(
                    "The Stage 1 runnable path still self-identifies as a lightweight proxy or toy implementation, and the inspected code does not yet show enough executable evidence for the distinctive hypothesis mechanics: "
                    + highlighted_gaps
                    + "."
                )
                required_changes.append(
                    "Replace the self-labeled proxy Stage 1 path with a runnable implementation that actually executes the hypothesis-specific mechanism, then regenerate the artifacts from that execution."
                )

            if expects_latent_ensemble and not latent_sampling_present:
                blocking_issues.append(
                    "The Stage 1 executable path names a latent or mixture ensemble, but it still looks deterministic: the inspected code does not show latent sampling or reparameterized latent-state generation."
                )
                required_changes.append(
                    "Implement and execute real latent-state sampling or reparameterization in the Stage 1 path before claiming conditional latent ensemble behavior."
                )

            if expects_best_of_k and not best_of_k_present:
                blocking_issues.append(
                    "The Stage 1 hypothesis calls for best-of-K candidate decoding, but the executable path does not show a real candidate-selection or best-of-K loss path."
                )
                required_changes.append(
                    "Add and execute a real best-of-K candidate generation and selection path in Stage 1, then refresh the saved evidence from that rerun."
                )

            if expects_kl and not kl_present:
                blocking_issues.append(
                    "The Stage 1 hypothesis requires KL regularization or warm-up, but the executable path does not show a KL term in the training objective."
                )
                required_changes.append(
                    "Add the stated KL regularization path to the Stage 1 executable training loop and rerun before requesting reviewer pass."
                )

        if (
            current_stage == "stage2_real_dataset_validation"
            and hypothesis_keywords
            and len(matched_keywords) < min(2, len(hypothesis_keywords))
            and stage2_signature_count < 3
        ):
            blocking_issues.append(
                "The executable Stage 2 code does not appear aligned with the distinctive hypothesis mechanics; it mainly looks like dataset loading and simple metric scripting."
            )
            required_changes.append(
                "Replace the simple validation-only path with code that actually exercises the hypothesis-specific method path on the real dataset and records evidence from that path."
            )

        if proxy_markers and current_stage == "stage2_real_dataset_validation":
            blocking_issues.append(
                "The implementation contains proxy or placeholder patterns that suggest a simple-fit script rather than a faithful scientific realization."
            )
            required_changes.append(
                "Remove placeholder or proxy-style logic from the critical execution path and rerun the stage so the saved artifacts come from the faithful implementation."
            )

        stage_specific_blocking_issues, stage_specific_required_changes = (
            self._build_stage_specific_review_findings(
                current_stage=current_stage,
                stage_evidence=stage_evidence,
                dataset_context=(
                    review_context.get("dataset_context", {})
                    if isinstance(review_context.get("dataset_context", {}), dict)
                    else {}
                ),
                package_changes=(
                    review_context.get("package_changes", [])
                    if isinstance(review_context.get("package_changes", []), list)
                    else []
                ),
                executable_text=executable_text,
                raw_text=raw_text,
            )
        )
        blocking_issues.extend(stage_specific_blocking_issues)
        required_changes.extend(stage_specific_required_changes)

        if not snippets:
            return _build_skipped_result(
                current_stage=current_stage,
                summary="Implementation-fit review skipped because entrypoint code could not be read.",
            )

        verdict = "revise" if blocking_issues else "pass"
        summary = (
            "Executable implementation appears hypothesis-faithful enough for stage exit."
            if verdict == "pass"
            else "Structured artifacts exist, but the executable implementation still looks insufficiently aligned with the stage hypothesis."
        )
        rationale = (
            "The heuristic review found no clear mismatch between the executable code and the claimed stage evidence."
            if verdict == "pass"
            else "The executable code and the structured evidence diverge: the manifest claims hypothesis-faithful execution, but the inspected code looks closer to a simple runnable proxy."
        )
        return self._normalize_result(
            {
                "verdict": verdict,
                "summary": summary,
                "rationale": rationale,
                "blocking_issues": blocking_issues[:_MAX_ISSUES],
                "required_changes": required_changes[:_MAX_CHANGES],
            },
            fallback={},
            review_payload=review_payload,
            review_attempt=review_attempt,
            max_rounds=max_rounds,
            review_source="heuristic",
        )

    @staticmethod
    def _extract_hypothesis_keywords(hypothesis: str) -> list[str]:
        tokens = re.findall(r"[A-Za-z0-9][A-Za-z0-9()\\-]{2,}", str(hypothesis or ""))
        normalized: list[str] = []
        seen: set[str] = set()
        for token in tokens:
            token_lower = token.lower().replace("(3)", "3").replace("-", "")
            token_lower = token_lower.replace("se3equivariant", "se3")
            token_lower = token_lower.replace("rvqvae", "rvq")
            if token_lower in _HYPOTHESIS_STOPWORDS:
                continue
            if len(token_lower) < 4 and token_lower not in _SHORT_TECHNICAL_TOKENS:
                continue
            if token_lower not in seen:
                seen.add(token_lower)
                normalized.append(token_lower)
        return normalized[:6]

    @staticmethod
    def _token_in_code(token: str, executable_text: str) -> bool:
        normalized = re.sub(r"[^a-z0-9]+", "", str(token or "").lower())
        if not normalized:
            return False
        return normalized in re.sub(r"[^a-z0-9]+", "", executable_text or "")

    @classmethod
    def _component_in_code(
        cls,
        component: str,
        *,
        executable_text: str,
        raw_text: str,
    ) -> bool:
        normalized_component = re.sub(r"[^a-z0-9]+", "", str(component or "").lower())
        if not normalized_component:
            return False
        if cls._token_in_code(normalized_component, executable_text):
            return True
        if cls._token_in_code(normalized_component, raw_text):
            return True
        aliases = _COMPONENT_ALIAS_GROUPS.get(normalized_component, ())
        if not aliases:
            return False
        matched_aliases = sum(
            1
            for alias in aliases
            if cls._token_in_code(alias, executable_text)
            or cls._token_in_code(alias, raw_text)
        )
        if normalized_component == "residualvq":
            return matched_aliases >= 2
        if normalized_component == "egnndecoder":
            return matched_aliases >= 2
        return matched_aliases >= 1

    @classmethod
    def _count_stage2_signatures(
        cls,
        *,
        executable_text: str,
        raw_text: str,
    ) -> int:
        signature_count = 0
        for aliases in _STAGE2_SIGNATURE_GROUPS:
            if any(
                cls._token_in_code(alias, executable_text)
                or cls._token_in_code(alias, raw_text)
                for alias in aliases
            ):
                signature_count += 1
        return signature_count

    @staticmethod
    def _count_signature_groups(
        *,
        executable_text: str,
        raw_text: str,
        signature_groups: tuple[tuple[str, ...], ...],
    ) -> int:
        signature_count = 0
        normalized_executable = executable_text or ""
        normalized_raw = raw_text or ""
        for aliases in signature_groups:
            if any(
                ImplementationFitReviewer._token_in_code(alias, normalized_executable)
                or ImplementationFitReviewer._token_in_code(alias, normalized_raw)
                or alias.lower() in normalized_executable
                or alias.lower() in normalized_raw
                for alias in aliases
            ):
                signature_count += 1
        return signature_count

    @staticmethod
    def _evidence_present(stage_evidence: dict[str, Any], key: str) -> bool:
        value = stage_evidence.get(key)
        if isinstance(value, dict):
            return bool(value)
        if isinstance(value, list):
            return bool(value)
        return value not in (None, "", False)

    @staticmethod
    def _extract_dict_like_tokens(value: Any) -> list[str]:
        tokens: list[str] = []
        if isinstance(value, dict):
            for key, nested_value in value.items():
                if str(key).strip():
                    tokens.append(str(key).strip())
                if isinstance(nested_value, (str, int, float, bool)):
                    rendered = str(nested_value).strip()
                    if rendered:
                        tokens.append(rendered)
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, dict):
                    tokens.extend(
                        ImplementationFitReviewer._extract_dict_like_tokens(item)
                    )
                elif isinstance(item, (str, int, float, bool)):
                    rendered = str(item).strip()
                    if rendered:
                        tokens.append(rendered)
        elif isinstance(value, (str, int, float, bool)):
            rendered = str(value).strip()
            if rendered:
                tokens.append(rendered)
        deduped: list[str] = []
        for token in tokens:
            if token not in deduped:
                deduped.append(token)
        return deduped[:16]

    @classmethod
    def _code_mentions_any(
        cls,
        tokens: list[str],
        *,
        executable_text: str,
        raw_text: str,
    ) -> bool:
        for token in tokens:
            normalized = str(token or "").strip()
            if not normalized:
                continue
            lowered = normalized.lower()
            if (
                cls._token_in_code(lowered, executable_text)
                or cls._token_in_code(lowered, raw_text)
                or lowered in executable_text
                or lowered in raw_text
            ):
                return True
        return False

    @classmethod
    def _extract_stage3_knob_names(cls, stage_evidence: dict[str, Any]) -> list[str]:
        tuning_history = (
            stage_evidence.get("tuning_history", {})
            if isinstance(stage_evidence.get("tuning_history", {}), (dict, list))
            else {}
        )
        best_config = (
            stage_evidence.get("best_config", {})
            if isinstance(stage_evidence.get("best_config", {}), dict)
            else {}
        )
        candidate_tokens = cls._extract_dict_like_tokens(tuning_history)
        if isinstance(best_config, dict):
            candidate_tokens.extend(
                str(key).strip() for key in best_config.keys() if str(key).strip()
            )
            parameters = (
                best_config.get("parameters", {})
                if isinstance(best_config.get("parameters", {}), dict)
                else {}
            )
            candidate_tokens.extend(
                str(key).strip() for key in parameters.keys() if str(key).strip()
            )
        ignore_tokens = {
            "runs",
            "trials",
            "attempts",
            "searches",
            "metrics",
            "score",
            "summary",
            "candidate_origin",
            "baseline_origin",
            "candidate_run_ref",
            "baseline_run_ref",
            "candidate_citation",
            "baseline_citation",
            "candidate_url",
            "baseline_url",
            "measured_real_experiment",
            "literature_reference",
            "true",
            "false",
        }
        deduped: list[str] = []
        for token in candidate_tokens:
            normalized = re.sub(r"[^a-z0-9_]+", "", str(token).strip().lower())
            if not normalized or normalized in ignore_tokens or normalized.isdigit():
                continue
            if len(normalized) < 3:
                continue
            if normalized not in deduped:
                deduped.append(normalized)
        return deduped[:8]

    @classmethod
    def _package_changes_look_tuning_support_only(
        cls,
        package_changes: list[str],
    ) -> bool:
        normalized_changes = [
            str(change or "").strip().lower() for change in package_changes if str(change or "").strip()
        ]
        if not normalized_changes:
            return False
        for change in normalized_changes:
            if any(marker in change for marker in _STAGE3_TUNING_SUPPORT_PACKAGE_MARKERS):
                continue
            return False
        return True

    @classmethod
    def _package_changes_look_architecture_like(
        cls,
        package_changes: list[str],
    ) -> bool:
        normalized_changes = [
            str(change or "").strip().lower() for change in package_changes if str(change or "").strip()
        ]
        if not normalized_changes:
            return False
        install_markers = ("pip install", "uv add", "poetry add", "conda install")
        for change in normalized_changes:
            if any(marker in change for marker in _STAGE3_ARCHITECTURE_PACKAGE_MARKERS) and any(
                install_marker in change for install_marker in install_markers
            ):
                return True
        return False

    @classmethod
    def _package_changes_describe_explicit_architecture_shift(
        cls,
        package_changes: list[str],
    ) -> bool:
        normalized_changes = [
            str(change or "").strip().lower() for change in package_changes if str(change or "").strip()
        ]
        if not normalized_changes:
            return False
        explicit_architecture_markers = (
            "new architecture",
            "architecture_variant",
            "replace encoder",
            "replace decoder",
            "replace backbone",
            "new backbone",
            "new encoder",
            "new decoder",
            "new module",
            "adapter module",
        )
        for change in normalized_changes:
            if any(marker in change for marker in explicit_architecture_markers):
                return True
        return False

    @staticmethod
    def _extract_stage_refs(value: Any) -> list[str]:
        text = str(value or "").strip().lower()
        if not text:
            return []
        refs = re.findall(r"stage[1-5]", text)
        deduped: list[str] = []
        for ref in refs:
            if ref not in deduped:
                deduped.append(ref)
        return deduped

    @classmethod
    def _extract_stage4_dataset_names(cls, stage_evidence: dict[str, Any]) -> list[str]:
        multi_dataset = stage_evidence.get("multi_dataset_validation", [])
        dataset_names: list[str] = []
        if isinstance(multi_dataset, list):
            for item in multi_dataset:
                if not isinstance(item, dict):
                    continue
                candidate = str(
                    item.get("dataset", "")
                    or item.get("dataset_name", "")
                    or item.get("source", "")
                    or ""
                ).strip()
                if candidate and candidate not in dataset_names:
                    dataset_names.append(candidate)
        return dataset_names[:6]

    @staticmethod
    def _canonicalize_dataset_identity(value: Any) -> str:
        normalized = str(value or "").strip().lower()
        if not normalized:
            return ""
        normalized = re.sub(r"^[a-z]+://", "", normalized)
        normalized = normalized.replace("\\", "/")
        normalized = re.sub(r"\?.*$", "", normalized)
        normalized = re.sub(r"#.*$", "", normalized)
        normalized = re.sub(r"/(train|test|val|valid|validation|dev)$", "", normalized)
        normalized = re.sub(r"[_-](train|test|val|valid|validation|dev)$", "", normalized)
        normalized = re.sub(r"[^a-z0-9/_-]+", "", normalized)
        return normalized.strip("/_ -")

    @classmethod
    def _extract_stage4_dataset_roots(cls, stage_evidence: dict[str, Any]) -> list[str]:
        roots: list[str] = []
        for dataset_name in cls._extract_stage4_dataset_names(stage_evidence):
            candidate = cls._canonicalize_dataset_identity(dataset_name)
            if candidate and candidate not in roots:
                roots.append(candidate)
        return roots[:6]

    @staticmethod
    def _extract_text_signal_tokens(
        value: Any,
        *,
        ignore_tokens: set[str] | None = None,
        limit: int = 12,
    ) -> list[str]:
        ignore = ignore_tokens or set()
        fragments = ImplementationFitReviewer._extract_dict_like_tokens(value)
        tokens: list[str] = []
        for fragment in fragments:
            for token in re.split(r"[^a-z0-9_]+", str(fragment or "").strip().lower()):
                normalized = re.sub(r"[^a-z0-9_]+", "", token)
                if not normalized or normalized in ignore or normalized.isdigit():
                    continue
                if len(normalized) < 4:
                    continue
                if normalized not in tokens:
                    tokens.append(normalized)
                if len(tokens) >= limit:
                    return tokens
        return tokens

    @classmethod
    def _extract_stage4_descriptor_signal_tokens(
        cls,
        stage_evidence: dict[str, Any],
    ) -> list[str]:
        exploration_manifest = (
            stage_evidence.get("exploration_manifest", {})
            if isinstance(stage_evidence.get("exploration_manifest", {}), dict)
            else {}
        )
        novelty_note = stage_evidence.get("novelty_note", {})
        ignore_tokens = {
            "stage4",
            "research",
            "exploration",
            "summary",
            "change",
            "changes",
            "modification",
            "variant",
            "variants",
            "novel",
            "novelty",
            "dataset",
            "datasets",
            "validation",
            "multiple",
            "broader",
            "additional",
            "insight",
            "insights",
            "small",
            "across",
            "using",
            "real",
            "results",
        }
        tokens = cls._extract_text_signal_tokens(
            exploration_manifest,
            ignore_tokens=ignore_tokens,
            limit=10,
        )
        if isinstance(novelty_note, dict):
            novelty_value: Any = novelty_note.get("summary", "")
        else:
            novelty_value = novelty_note
        for token in cls._extract_text_signal_tokens(
            novelty_value,
            ignore_tokens=ignore_tokens,
            limit=10,
        ):
            if token not in tokens:
                tokens.append(token)
            if len(tokens) >= 10:
                break
        return tokens[:10]

    @classmethod
    def _extract_stage5_fairness_payload_tokens(
        cls,
        controlled_fairness_check: dict[str, Any],
        *,
        keys: tuple[str, ...],
    ) -> list[str]:
        tokens: list[str] = []
        for key in keys:
            if key not in controlled_fairness_check:
                continue
            value = controlled_fairness_check.get(key)
            if value in (None, "", False):
                continue
            normalized_key = re.sub(r"[^a-z0-9_]+", "", key.strip().lower())
            if normalized_key and normalized_key not in tokens:
                tokens.append(normalized_key)
            if isinstance(value, str):
                for token in cls._extract_text_signal_tokens(value, limit=6):
                    if token not in tokens:
                        tokens.append(token)
            elif isinstance(value, (int, float)):
                rendered = str(value).strip()
                if rendered and rendered not in tokens:
                    tokens.append(rendered)
        return tokens[:12]

    @staticmethod
    def _count_stage5_ablation_rows(stage_evidence: dict[str, Any]) -> int:
        ablation_table = stage_evidence.get("ablation_table", [])
        if not isinstance(ablation_table, list):
            return 0
        valid_rows = 0
        for item in ablation_table:
            if not isinstance(item, dict):
                continue
            component = str(item.get("component", "") or item.get("name", "") or "").strip()
            has_numeric_signal = any(isinstance(v, (int, float)) for v in item.values())
            if component and has_numeric_signal:
                valid_rows += 1
        return valid_rows

    @classmethod
    def _extract_stage5_component_names(
        cls,
        stage_evidence: dict[str, Any],
    ) -> list[str]:
        component_names: list[str] = []
        ablation_table = stage_evidence.get("ablation_table", [])
        if isinstance(ablation_table, list):
            for item in ablation_table:
                if not isinstance(item, dict):
                    continue
                candidate = str(
                    item.get("component", "") or item.get("name", "") or ""
                ).strip()
                if candidate and candidate not in component_names:
                    component_names.append(candidate)
        component_comparison = stage_evidence.get("component_comparison", {})
        if isinstance(component_comparison, dict):
            for key, value in component_comparison.items():
                if not isinstance(value, dict):
                    continue
                candidate = str(key).strip()
                if candidate and candidate not in component_names:
                    component_names.append(candidate)
        return component_names[:8]

    @classmethod
    def _build_stage_specific_review_findings(
        cls,
        *,
        current_stage: str,
        stage_evidence: dict[str, Any],
        dataset_context: dict[str, Any],
        package_changes: list[str],
        executable_text: str,
        raw_text: str,
    ) -> tuple[list[str], list[str]]:
        blocking_issues: list[str] = []
        required_changes: list[str] = []
        _ = package_changes

        if current_stage == "stage3_systematic_tuning":
            tuning_signature_count = cls._count_signature_groups(
                executable_text=executable_text,
                raw_text=raw_text,
                signature_groups=_STAGE3_TUNING_SIGNATURE_GROUPS,
            )
            stage3_knob_names = cls._extract_stage3_knob_names(stage_evidence)
            best_config = (
                stage_evidence.get("best_config", {})
                if isinstance(stage_evidence.get("best_config", {}), dict)
                else {}
            )
            baseline_comparison = (
                stage_evidence.get("baseline_comparison", {})
                if isinstance(stage_evidence.get("baseline_comparison", {}), dict)
                else {}
            )
            tuning_support_only_packages = cls._package_changes_look_tuning_support_only(
                package_changes
            )
            architecture_like_package_changes = cls._package_changes_look_architecture_like(
                package_changes
            )
            explicit_architecture_shift = (
                cls._package_changes_describe_explicit_architecture_shift(package_changes)
            )
            has_stage3_claim = any(
                cls._evidence_present(stage_evidence, key)
                for key in _STAGE_REVIEW_EVIDENCE_KEYS[current_stage]
            )
            if has_stage3_claim and tuning_signature_count < 3:
                blocking_issues.append(
                    "Stage 3 evidence claims systematic tuning, but the executable code does not show a credible hyperparameter search or baseline-comparison path beyond a single default run."
                )
                required_changes.append(
                    "Implement and execute an actual Stage 3 tuning path that searches non-architectural knobs, persists the best configuration, and compares it against the Stage 2 baseline before requesting exit."
                )
            if stage3_knob_names and not cls._code_mentions_any(
                stage3_knob_names,
                executable_text=executable_text,
                raw_text=raw_text,
            ):
                blocking_issues.append(
                    "Stage 3 structured evidence names tuning knobs or best-config parameters, but the executable path does not appear to touch those claimed controls."
                )
                required_changes.append(
                    "Make the Stage 3 runnable path actually sweep or apply the tuned knob set recorded in tuning_history/best_config, then regenerate the evidence from that execution."
                )
            baseline_markers = [
                "baseline",
                "candidate",
                "compare",
                "comparison",
                "delta",
                "improvement",
            ]
            if baseline_comparison and not cls._code_mentions_any(
                baseline_markers,
                executable_text=executable_text,
                raw_text=raw_text,
            ):
                blocking_issues.append(
                    "Stage 3 records a baseline comparison, but the executable code does not show a clear comparison path between the tuned candidate and the Stage 2 baseline."
                )
                required_changes.append(
                    "Add and execute an explicit candidate-vs-baseline comparison path in Stage 3 so the saved baseline_comparison evidence reflects real executable behavior."
                )
            architecture_mutation_markers = (
                "new_architecture",
                "replace_encoder",
                "replace_decoder",
                "new_backbone",
                "new_module",
                "architecture_variant",
            )
            architecture_like_params = {
                "hidden_size",
                "num_layers",
                "layers",
                "depth",
                "width",
                "backbone",
                "encoder_dim",
                "decoder_dim",
                "heads",
                "num_heads",
            }
            best_config_keys = {
                re.sub(r"[^a-z0-9_]+", "", str(key).strip().lower())
                for key in best_config.keys()
                if str(key).strip()
            }
            parameters = (
                best_config.get("parameters", {})
                if isinstance(best_config.get("parameters", {}), dict)
                else {}
            )
            best_config_keys.update(
                re.sub(r"[^a-z0-9_]+", "", str(key).strip().lower())
                for key in parameters.keys()
                if str(key).strip()
            )
            candidate_origin = str(
                baseline_comparison.get("candidate_origin", "") or ""
            ).strip().lower()
            baseline_origin = str(
                baseline_comparison.get("baseline_origin", "") or ""
            ).strip().lower()
            candidate_run_refs = cls._extract_stage_refs(
                baseline_comparison.get("candidate_run_ref", "")
            )
            baseline_run_refs = cls._extract_stage_refs(
                baseline_comparison.get("baseline_run_ref", "")
            )
            if any(marker in executable_text for marker in architecture_mutation_markers):
                blocking_issues.append(
                    "The Stage 3 executable path appears to modify model architecture rather than restricting itself to non-architectural tuning knobs."
                )
                required_changes.append(
                    "Keep Stage 3 changes limited to hyperparameters such as learning rate, epoch count, batch size, optimizer, scheduler, or similar non-architectural controls."
                )
            elif architecture_like_params.intersection(best_config_keys):
                blocking_issues.append(
                    "Stage 3 best_config appears to record architecture-like parameters rather than only non-architectural tuning knobs."
                )
                required_changes.append(
                    "Restrict Stage 3 best_config and the executable tuning path to non-architectural controls, and move architecture changes to Stage 4 exploration if needed."
                )
            if explicit_architecture_shift:
                package_summary = ", ".join(package_changes[:2]) or "package changes"
                blocking_issues.append(
                    "Stage 3 package_changes explicitly describe architecture-level modifications instead of tuning-only support: "
                    + package_summary
                    + "."
                )
                required_changes.append(
                    "Move explicit architecture modifications to Stage 4, then rerun Stage 3 with only non-architectural tuning changes."
                )
            elif (
                architecture_like_package_changes
                and not tuning_support_only_packages
                and architecture_like_params.intersection(best_config_keys)
            ):
                blocking_issues.append(
                    "Stage 3 package_changes suggest a new modeling stack while best_config simultaneously records architecture-like parameters, which looks more like architecture drift than tuning."
                )
                required_changes.append(
                    "Keep Stage 3 limited to tuning-support dependencies and non-architectural knobs; defer new modeling stacks or backbone changes to Stage 4."
                )
            if (
                candidate_origin == "measured_real_experiment"
                and candidate_run_refs
                and "stage3" not in candidate_run_refs
            ):
                blocking_issues.append(
                    "Stage 3 baseline_comparison points the tuned candidate to a non-Stage-3 measured run, so the candidate provenance is misaligned with the current tuning stage."
                )
                required_changes.append(
                    "Record the tuned candidate against a real Stage 3 run reference, then regenerate baseline_comparison from that execution."
                )
            if (
                baseline_origin == "measured_real_experiment"
                and baseline_run_refs
                and "stage2" not in baseline_run_refs
            ):
                blocking_issues.append(
                    "Stage 3 baseline_comparison does not point the baseline side to a measured Stage 2 run, so the claimed before-vs-after comparison is not stage-aligned."
                )
                required_changes.append(
                    "Anchor Stage 3 baseline_comparison to the actual Stage 2 baseline run when using measured experiment references."
                )

        elif current_stage == "stage4_research_exploration":
            tuning_signature_count = cls._count_signature_groups(
                executable_text=executable_text,
                raw_text=raw_text,
                signature_groups=_STAGE3_TUNING_SIGNATURE_GROUPS,
            )
            exploration_signature_count = cls._count_signature_groups(
                executable_text=executable_text,
                raw_text=raw_text,
                signature_groups=_STAGE4_EXPLORATION_SIGNATURE_GROUPS,
            )
            modification_signature_count = cls._count_signature_groups(
                executable_text=executable_text,
                raw_text=raw_text,
                signature_groups=_STAGE4_MODIFICATION_SIGNATURE_GROUPS,
            )
            exploration_manifest = (
                stage_evidence.get("exploration_manifest", {})
                if isinstance(stage_evidence.get("exploration_manifest", {}), dict)
                else {}
            )
            descriptor_tokens = [
                str(exploration_manifest.get(key, "") or "").strip()
                for key in (
                    "variant",
                    "exploration_type",
                    "modification",
                    "change_summary",
                    "summary",
                )
                if str(exploration_manifest.get(key, "") or "").strip()
            ]
            dataset_names = cls._extract_stage4_dataset_names(stage_evidence)
            dataset_roots = cls._extract_stage4_dataset_roots(stage_evidence)
            descriptor_signal_tokens = cls._extract_stage4_descriptor_signal_tokens(
                stage_evidence
            )
            has_stage4_claim = any(
                cls._evidence_present(stage_evidence, key)
                for key in _STAGE_REVIEW_EVIDENCE_KEYS[current_stage]
            )
            if has_stage4_claim and exploration_signature_count < 2:
                blocking_issues.append(
                    "Stage 4 evidence claims research exploration, but the executable path still looks like routine tuning without a clear exploratory modification or broader validation path."
                )
                required_changes.append(
                    "Add and execute at least one Stage 4 exploration beyond pure tuning, such as a hypothesis-relevant modification, broader multi-dataset validation, or another research-oriented variant, then refresh the structured evidence."
                )
            elif tuning_signature_count >= 2 and exploration_signature_count == 0:
                blocking_issues.append(
                    "The Stage 4 executable path appears to stay within pure hyperparameter tuning instead of moving into research-oriented exploration."
                )
                required_changes.append(
                    "Move Stage 4 beyond tuning by implementing and running a research-oriented experimental variant, then record the resulting insight or useful negative result."
                )
            if (
                has_stage4_claim
                and modification_signature_count == 0
                and not cls._code_mentions_any(
                    descriptor_signal_tokens,
                    executable_text=executable_text,
                    raw_text=raw_text,
                )
            ):
                blocking_issues.append(
                    "Stage 4 currently shows broader validation but not a concrete research modification or experimental variant beyond the carried-over Stage 3 path."
                )
                required_changes.append(
                    "Implement and execute at least one concrete Stage 4 modification, then regenerate exploration_manifest/novelty_note from that runnable variant rather than relying on broader validation alone."
                )
            if descriptor_tokens and not cls._code_mentions_any(
                descriptor_signal_tokens or descriptor_tokens,
                executable_text=executable_text,
                raw_text=raw_text,
            ) and exploration_signature_count < 3:
                blocking_issues.append(
                    "Stage 4 exploration_manifest describes a concrete experimental modification, but the executable code does not appear to realize that recorded modification."
                )
                required_changes.append(
                    "Implement the specific Stage 4 exploration recorded in exploration_manifest so the executable path matches the claimed modification before requesting exit."
                )
            if cls._evidence_present(stage_evidence, "multi_dataset_validation"):
                if len(dataset_names) < 2:
                    blocking_issues.append(
                        "Stage 4 multi_dataset_validation is present but does not show at least two distinct dataset identities, so it does not yet support a broader-validation claim."
                    )
                    required_changes.append(
                        "Record and execute Stage 4 validation across at least two distinct datasets before presenting it as multi-dataset evidence."
                    )
                elif len(dataset_roots) < 2:
                    blocking_issues.append(
                        "Stage 4 multi_dataset_validation lists multiple rows, but they collapse to the same underlying dataset identity after normalizing split or alias suffixes."
                    )
                    required_changes.append(
                        "Use genuinely different datasets in Stage 4 multi-dataset validation instead of multiple splits or aliases of the same dataset."
                    )
                multi_dataset_markers = (
                    "load_dataset",
                    "dataset_list",
                    "multi_dataset",
                    "for dataset in",
                    "validation_sets",
                )
                if not any(
                    marker in executable_text or marker in raw_text
                    for marker in multi_dataset_markers
                ):
                    blocking_issues.append(
                        "run_manifest records multi-dataset validation for Stage 4, but the inspected code does not show a real multi-dataset execution path."
                    )
                    required_changes.append(
                        "Execute the claimed Stage 4 validation across the recorded dataset set and make the runnable path, not just the artifact text, show that broader validation."
                    )
                elif (dataset_names or dataset_roots) and not cls._code_mentions_any(
                    dataset_names + dataset_roots,
                    executable_text=executable_text,
                    raw_text=raw_text,
                ):
                    blocking_issues.append(
                        "Stage 4 multi_dataset_validation records specific datasets, but the executable path does not reference those recorded dataset identities."
                    )
                    required_changes.append(
                        "Ensure the Stage 4 multi-dataset execution path actually iterates over or loads the datasets recorded in multi_dataset_validation, then refresh the structured evidence."
                    )

        elif current_stage == "stage5_component_ablation":
            ablation_signature_count = cls._count_signature_groups(
                executable_text=executable_text,
                raw_text=raw_text,
                signature_groups=_STAGE5_ABLATION_SIGNATURE_GROUPS,
            )
            component_names = cls._extract_stage5_component_names(stage_evidence)
            ablation_row_count = cls._count_stage5_ablation_rows(stage_evidence)
            controlled_fairness_check = (
                stage_evidence.get("controlled_fairness_check", {})
                if isinstance(stage_evidence.get("controlled_fairness_check", {}), dict)
                else {}
            )
            dataset_identity_pairs = {
                "dataset_name": str(dataset_context.get("dataset_name", "") or "").strip(),
                "dataset_id": str(dataset_context.get("dataset_id", "") or "").strip(),
                "source": str(dataset_context.get("source", "") or "").strip(),
            }
            has_stage5_claim = any(
                cls._evidence_present(stage_evidence, key)
                for key in _STAGE_REVIEW_EVIDENCE_KEYS[current_stage]
            )
            if has_stage5_claim and ablation_signature_count < 3:
                blocking_issues.append(
                    "Stage 5 evidence claims component ablation and fairness analysis, but the executable path does not show a controlled ablation loop or explicit fairness controls."
                )
                required_changes.append(
                    "Implement and execute a real ablation path that toggles components or modules under controlled conditions and records fair comparisons before requesting Stage 5 exit."
                )
            if ablation_row_count < 2 or len(component_names) < 2:
                blocking_issues.append(
                    "Stage 5 structured evidence does not yet show at least two comparable ablation variants, so the claimed component analysis is not interpretable."
                )
                required_changes.append(
                    "Expand Stage 5 into a real comparative ablation with at least a baseline and one altered component/module variant under matched conditions."
                )
            if component_names and not cls._code_mentions_any(
                component_names,
                executable_text=executable_text,
                raw_text=raw_text,
            ):
                blocking_issues.append(
                    "Stage 5 structured evidence names ablated components or comparison targets, but the executable code does not appear to instantiate or toggle those recorded variants."
                )
                required_changes.append(
                    "Make the Stage 5 ablation loop explicitly cover the components or variants recorded in ablation_table/component_comparison, then rerun before exit."
                )
            fairness_markers = (
                "same_dataset",
                "shared_dataset",
                "same_budget",
                "matched_budget",
                "fixed_seed",
                "controlled",
                "fairness",
            )
            if cls._evidence_present(stage_evidence, "controlled_fairness_check") and not any(
                marker in executable_text or marker in raw_text
                for marker in fairness_markers
            ):
                blocking_issues.append(
                    "run_manifest records a controlled fairness check for Stage 5, but the executable code does not show how datasets, budget, or evaluation settings were held constant."
                )
                required_changes.append(
                    "Make the Stage 5 code path explicitly preserve the same dataset, budget, seed, and evaluation conditions across ablation variants and rerun before exit."
                )
            fairness_identity_mismatch = False
            for key, dataset_value in dataset_identity_pairs.items():
                if not dataset_value:
                    continue
                fairness_value = str(controlled_fairness_check.get(key, "") or "").strip()
                if fairness_value and fairness_value != dataset_value:
                    fairness_identity_mismatch = True
                    break
            if fairness_identity_mismatch:
                blocking_issues.append(
                    "Stage 5 controlled_fairness_check names a dataset identity that does not match the current dataset_manifest provenance."
                )
                required_changes.append(
                    "Align the Stage 5 fairness payload with the actual dataset_manifest provenance and rerun the ablation under those stated conditions before requesting exit."
                )
            false_fairness_flags = [
                key
                for key in _STAGE5_FAIRNESS_BOOLEAN_KEYS
                if controlled_fairness_check.get(key) is False
            ]
            if false_fairness_flags:
                blocking_issues.append(
                    "Stage 5 controlled_fairness_check explicitly negates fairness conditions that should be held constant for a valid ablation: "
                    + ", ".join(false_fairness_flags[:3])
                    + "."
                )
                required_changes.append(
                    "Keep the recorded Stage 5 fairness conditions positive and actually controlled across variants, or remove the Stage 5 exit request until the ablation is rerun fairly."
                )
            explicit_budget_tokens = cls._extract_stage5_fairness_payload_tokens(
                controlled_fairness_check,
                keys=_STAGE5_EXPLICIT_BUDGET_KEYS,
            )
            if explicit_budget_tokens and not cls._code_mentions_any(
                explicit_budget_tokens,
                executable_text=executable_text,
                raw_text=raw_text,
            ):
                blocking_issues.append(
                    "Stage 5 controlled_fairness_check records explicit budget-control fields, but the executable ablation path does not reflect those stated training-budget controls."
                )
                required_changes.append(
                    "Make the Stage 5 ablation code explicitly preserve the recorded budget controls, such as epochs, steps, or batch size, across variants and rerun before exit."
                )
            explicit_protocol_tokens = cls._extract_stage5_fairness_payload_tokens(
                controlled_fairness_check,
                keys=_STAGE5_EXPLICIT_PROTOCOL_KEYS,
            )
            if explicit_protocol_tokens and not cls._code_mentions_any(
                explicit_protocol_tokens,
                executable_text=executable_text,
                raw_text=raw_text,
            ):
                blocking_issues.append(
                    "Stage 5 controlled_fairness_check records explicit evaluation-protocol controls, but the executable path does not show those metric or split constraints."
                )
                required_changes.append(
                    "Align the runnable Stage 5 ablation path with the recorded evaluation protocol, including the stated metric or evaluation split, before requesting exit."
                )
            same_seed = controlled_fairness_check.get("same_seed")
            if (
                same_seed is True
                and not cls._code_mentions_any(
                    ["same_seed", "fixed_seed", "seed", "random_state"],
                    executable_text=executable_text,
                    raw_text=raw_text,
                )
            ):
                blocking_issues.append(
                    "Stage 5 fairness evidence claims seed control, but the executable path does not show an explicit shared seed or equivalent randomness control."
                )
                required_changes.append(
                    "Add explicit seed control to the Stage 5 ablation path so the recorded fairness claim is supported by the runnable implementation."
                )

        return blocking_issues[:_MAX_ISSUES], required_changes[:_MAX_CHANGES]

    @classmethod
    def _build_stage_specific_review_context(
        cls,
        *,
        current_stage: str,
        stage_evidence: dict[str, Any],
    ) -> dict[str, Any]:
        evidence_keys = _STAGE_REVIEW_EVIDENCE_KEYS.get(current_stage, ())
        context: dict[str, Any] = {}
        for key in evidence_keys:
            value = stage_evidence.get(key)
            if isinstance(value, dict):
                context[key] = {
                    "present": bool(value),
                    "keys": _normalize_text_list(list(value.keys()), limit=8),
                    "tokens": self_tokens
                    if (self_tokens := cls._extract_dict_like_tokens(value))
                    else [],
                }
            elif isinstance(value, list):
                context[key] = {
                    "present": bool(value),
                    "items": _normalize_text_list(value, limit=6),
                    "tokens": cls._extract_dict_like_tokens(value),
                }
            else:
                context[key] = {
                    "present": value not in (None, "", False),
                    "value": _truncate_text(value, limit=160),
                }
        return context

    @staticmethod
    def _build_stage_specific_review_focus(*, current_stage: str) -> str:
        return build_stage_runtime_config(current_stage)["reviewer_requirement"][
            "stage_specific_focus"
        ]

    def _normalize_result(
        self,
        raw_result: dict[str, Any],
        *,
        fallback: dict[str, Any],
        review_payload: dict[str, Any],
        review_attempt: int,
        max_rounds: int,
        review_source: str,
    ) -> dict[str, Any]:
        merged = deepcopy(fallback) if isinstance(fallback, dict) else {}
        if isinstance(raw_result, dict):
            merged.update(raw_result)
        verdict = str(merged.get("verdict", "") or "").strip().lower()
        if verdict not in {"pass", "revise"}:
            verdict = "revise" if merged.get("blocking_issues") else "pass"
        entrypoints = _normalize_text_list(review_payload.get("entrypoints", []))
        evidence_paths = [
            path
            for path in [
                review_payload.get("run_manifest_path", ""),
                review_payload.get("report_path", ""),
            ]
            if str(path).strip()
        ]
        reasons = _normalize_text_list(
            merged.get("reasons", merged.get("blocking_issues", [])),
            limit=_MAX_ISSUES,
        )
        return {
            "applicable": True,
            "findings_verdict": verdict,
            "verdict": verdict,
            "gate_status": _resolve_review_gate_status(
                verdict=verdict,
                round_limit_reached=bool(merged.get("round_limit_reached", False)),
                explicit_status=str(merged.get("gate_status", "") or ""),
            ),
            "current_stage": str(
                review_payload.get("current_stage", "stage1_basic_validation")
                or "stage1_basic_validation"
            ).strip(),
            "implementation_digest": str(
                review_payload.get("implementation_digest", "") or ""
            ).strip(),
            "review_attempt": int(review_attempt),
            "max_rounds": int(max_rounds),
            "used_cached_result": bool(merged.get("used_cached_result", False)),
            "round_limit_reached": bool(merged.get("round_limit_reached", False)),
            "policy": _resolve_review_policy(
                verdict=verdict,
                gate_status=_resolve_review_gate_status(
                    verdict=verdict,
                    round_limit_reached=bool(merged.get("round_limit_reached", False)),
                    explicit_status=str(merged.get("gate_status", "") or ""),
                ),
            ),
            "review_source": str(review_source or "heuristic").strip() or "heuristic",
            "origin_review_source": str(
                merged.get("origin_review_source", review_source or "heuristic")
                or "heuristic"
            ).strip()
            or "heuristic",
            "review_limit_reached": bool(merged.get("round_limit_reached", False)),
            "summary": _truncate_text(
                merged.get("summary", "") or fallback.get("summary", ""),
                limit=260,
            ),
            "rationale": _truncate_text(
                merged.get("rationale", "") or fallback.get("rationale", ""),
                limit=700,
            ),
            "reasons": reasons,
            "blocking_issues": list(reasons),
            "required_changes": _normalize_text_list(
                merged.get("required_changes", []),
                limit=_MAX_CHANGES,
            ),
            "entrypoints": entrypoints,
            "evidence_paths": evidence_paths,
        }

    @staticmethod
    def _sanitize_stored_result(
        result: dict[str, Any],
        *,
        max_rounds: int,
    ) -> dict[str, Any]:
        sanitized_result = deepcopy(result) if isinstance(result, dict) else {}
        sanitized_result["findings_verdict"] = str(
            sanitized_result.get("findings_verdict", sanitized_result.get("verdict", ""))
            or ""
        ).strip().lower()
        sanitized_result["max_rounds"] = max(1, int(max_rounds or _DEFAULT_MAX_ROUNDS))
        sanitized_result["gate_status"] = _resolve_review_gate_status(
            verdict=str(sanitized_result.get("verdict", "") or ""),
            round_limit_reached=bool(sanitized_result.get("round_limit_reached", False)),
            explicit_status=str(sanitized_result.get("gate_status", "") or ""),
        )
        sanitized_result["review_limit_reached"] = bool(
            sanitized_result.get(
                "review_limit_reached",
                sanitized_result.get("round_limit_reached", False),
            )
        )
        sanitized_result["reasons"] = _normalize_text_list(
            sanitized_result.get(
                "reasons",
                sanitized_result.get("blocking_issues", []),
            ),
            limit=_MAX_ISSUES,
        )
        sanitized_result["blocking_issues"] = list(sanitized_result["reasons"])
        sanitized_result["policy"] = _resolve_review_policy(
            verdict=str(sanitized_result.get("verdict", "") or ""),
            gate_status=str(sanitized_result.get("gate_status", "") or ""),
        )
        return sanitized_result

    @staticmethod
    def _store_pending_review_result(
        *,
        supervision_state: dict[str, Any] | None,
        current_stage: str,
        max_rounds: int,
        result: dict[str, Any],
    ) -> None:
        if not isinstance(supervision_state, dict):
            return
        effective_max_rounds = max(1, int(max_rounds or _DEFAULT_MAX_ROUNDS))
        review_root = supervision_state.setdefault("implementation_fit_review", {})
        review_root["max_rounds"] = effective_max_rounds
        stages = review_root.setdefault("stages", {})
        if not isinstance(stages, dict):
            stages = {}
            review_root["stages"] = stages
        stage_review = stages.setdefault(current_stage, {})
        if not isinstance(stage_review, dict):
            stage_review = {}
            stages[current_stage] = stage_review
        stage_review["pending_result"] = ImplementationFitReviewer._sanitize_stored_result(
            result,
            max_rounds=effective_max_rounds,
        )
        stage_review.setdefault("reviewed_digests", [])
        stage_review.setdefault("history", [])
        stage_review.setdefault("latest_result", {})
        stage_review.setdefault("last_digest", "")
        stage_review.setdefault("dispatched_review_rounds", 0)
        stage_review.setdefault("feedback_dispatch_count", 0)
        stage_review.setdefault("stage_instance_id", "")
        stage_review.setdefault("instance_counter", 0)

    @staticmethod
    def _store_review_result(
        *,
        supervision_state: dict[str, Any] | None,
        current_stage: str,
        max_rounds: int,
        result: dict[str, Any],
        record_digest: bool = True,
    ) -> None:
        if not isinstance(supervision_state, dict):
            return
        effective_max_rounds = max(1, int(max_rounds or _DEFAULT_MAX_ROUNDS))
        review_root = supervision_state.setdefault("implementation_fit_review", {})
        review_root["max_rounds"] = effective_max_rounds
        stages = review_root.setdefault("stages", {})
        if not isinstance(stages, dict):
            stages = {}
            review_root["stages"] = stages
        stage_review = stages.setdefault(current_stage, {})
        if not isinstance(stage_review, dict):
            stage_review = {}
            stages[current_stage] = stage_review
        sanitized_result = ImplementationFitReviewer._sanitize_stored_result(
            result,
            max_rounds=effective_max_rounds,
        )
        digest = str(sanitized_result.get("implementation_digest", "") or "").strip()
        if record_digest and digest:
            reviewed_digests = _normalize_text_list(stage_review.get("reviewed_digests", []))
            if digest not in reviewed_digests:
                reviewed_digests.append(digest)
            stage_review["reviewed_digests"] = reviewed_digests
            stage_review["last_digest"] = digest
        stage_review["pending_result"] = {}
        stage_review["latest_result"] = sanitized_result
        stage_review["dispatched_review_rounds"] = max(
            int(stage_review.get("dispatched_review_rounds", 0) or 0),
            int(sanitized_result.get("review_attempt", 0) or 0),
        )
        stage_review["feedback_dispatch_count"] = max(
            int(stage_review.get("feedback_dispatch_count", 0) or 0),
            int(sanitized_result.get("review_attempt", 0) or 0),
        )
        history = (
            list(stage_review.get("history", []))
            if isinstance(stage_review.get("history", []), list)
            else []
        )
        history_entry = ImplementationFitReviewer._build_history_entry(sanitized_result)
        if history_entry:
            history.append(history_entry)
        stage_review["history"] = history[-_MAX_HISTORY_ITEMS:]

    @staticmethod
    def _get_stage_review_state(
        supervision_state: dict[str, Any] | None,
        *,
        current_stage: str,
        max_rounds: int,
    ) -> dict[str, Any]:
        if not isinstance(supervision_state, dict):
            return {
                "max_rounds": max(1, int(max_rounds or _DEFAULT_MAX_ROUNDS)),
                "reviewed_digests": [],
                "history": [],
                "latest_result": {},
                "pending_result": {},
                "last_digest": "",
                "dispatched_review_rounds": 0,
                "feedback_dispatch_count": 0,
                "stage_instance_id": "",
                "instance_counter": 0,
            }
        review_root = supervision_state.setdefault("implementation_fit_review", {})
        review_root["max_rounds"] = max(1, int(max_rounds or _DEFAULT_MAX_ROUNDS))
        stages = review_root.setdefault("stages", {})
        if not isinstance(stages, dict):
            stages = {}
            review_root["stages"] = stages
        stage_review = stages.setdefault(current_stage, {})
        if not isinstance(stage_review, dict):
            stage_review = {}
            stages[current_stage] = stage_review
        stage_review.setdefault("reviewed_digests", [])
        stage_review.setdefault("history", [])
        stage_review.setdefault("latest_result", {})
        stage_review.setdefault("pending_result", {})
        stage_review.setdefault("last_digest", "")
        stage_review.setdefault("dispatched_review_rounds", 0)
        stage_review.setdefault("feedback_dispatch_count", 0)
        stage_review.setdefault("stage_instance_id", "")
        stage_review.setdefault("instance_counter", 0)
        return stage_review

    @staticmethod
    def _build_history_entry(result: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(result, dict) or not result:
            return {}
        return {
            "attempt": int(result.get("review_attempt", 0) or 0),
            "findings_verdict": str(
                result.get("findings_verdict", result.get("verdict", "unknown"))
                or "unknown"
            ).strip(),
            "verdict": str(result.get("verdict", "unknown") or "unknown").strip(),
            "gate_status": str(
                result.get("gate_status", "pending") or "pending"
            ).strip(),
            "source": str(
                result.get("review_source", "unknown") or "unknown"
            ).strip(),
            "used_cached_result": bool(result.get("used_cached_result", False)),
            "round_limit_reached": bool(
                result.get("round_limit_reached", False)
            ),
            "digest": str(result.get("implementation_digest", "") or "").strip()[:16],
            "summary": _truncate_text(result.get("summary", ""), limit=160),
        }

    @staticmethod
    def _apply_review_result(
        stage_state: dict[str, Any],
        review_result: dict[str, Any],
    ) -> dict[str, Any]:
        if not isinstance(stage_state, dict):
            return stage_state
        current_stage = str(
            stage_state.get("current_stage", "stage1_basic_validation")
            or "stage1_basic_validation"
        ).strip()
        stage_status = (
            deepcopy(stage_state.get("stage_status", {}))
            if isinstance(stage_state.get("stage_status", {}), dict)
            else {}
        )
        current_stage_status = (
            deepcopy(stage_status.get(current_stage, {}))
            if isinstance(stage_status.get(current_stage, {}), dict)
            else {}
        )
        existing_evidence = [
            item
            for item in _normalize_text_list(current_stage_status.get("evidence", []))
            if not str(item).startswith("implementation_fit_review_")
        ]
        findings_verdict = str(
            review_result.get("findings_verdict", review_result.get("verdict", ""))
            or ""
        ).strip().lower()
        round_limit_reached = bool(review_result.get("round_limit_reached", False))
        gate_status = _resolve_review_gate_status(
            verdict=findings_verdict,
            round_limit_reached=round_limit_reached,
            explicit_status=str(review_result.get("gate_status", "") or ""),
        )
        review_policy = _resolve_review_policy(
            verdict=findings_verdict,
            gate_status=gate_status,
        )
        summary = _truncate_text(review_result.get("summary", ""), limit=180)
        blocking_issues = _normalize_text_list(
            review_result.get("reasons", review_result.get("blocking_issues", [])),
            limit=2,
        )
        required_changes = _normalize_text_list(review_result.get("required_changes", []), limit=2)
        existing_evidence.extend(
            [
                f"implementation_fit_review_findings_verdict={findings_verdict or 'unknown'}",
                f"implementation_fit_review_verdict={findings_verdict or 'unknown'}",
                f"implementation_fit_review_gate_status={gate_status}",
                f"implementation_fit_review_source={str(review_result.get('review_source', '') or 'unknown').strip()}",
                f"implementation_fit_review_origin_source={str(review_result.get('origin_review_source', '') or review_result.get('review_source', '') or 'unknown').strip()}",
                f"implementation_fit_review_used_cached_result={bool(review_result.get('used_cached_result', False))}",
                f"implementation_fit_review_attempt={int(review_result.get('review_attempt', 0) or 0)}",
                f"implementation_fit_review_round_limit_reached={bool(review_result.get('round_limit_reached', False))}",
                f"implementation_fit_review_summary={summary or 'none'}",
            ]
        )
        if blocking_issues:
            existing_evidence.append(
                "implementation_fit_review_blocking_issue="
                + _truncate_text(blocking_issues[0], limit=180)
            )
        if required_changes:
            existing_evidence.append(
                "implementation_fit_review_required_change="
                + _truncate_text(required_changes[0], limit=180)
            )
        current_stage_status["evidence"] = existing_evidence[:24]
        if review_policy:
            current_stage_status["evidence"] = (
                current_stage_status.get("evidence", [])
                + [f"implementation_fit_review_policy={review_policy}"]
            )[:24]
        if gate_status == "blocked":
            stage_state["current_stage_exit_ready"] = False
            stage_state["stage_transition_candidate"] = False
            stage_state["next_action"] = REVIEW_BLOCKING_ACTION
            stage_state["completed"] = False
            stage_state["supervisor_allow_paper_entry"] = False
            completed_stages = _normalize_text_list(stage_state.get("completed_stages", []))
            stage_state["completed_stages"] = [
                item for item in completed_stages if item != current_stage
            ]
            current_stage_status["status"] = "in_progress"
            completed_status = (
                deepcopy(stage_status.get("completed", {}))
                if isinstance(stage_status.get("completed", {}), dict)
                else {}
            )
            if completed_status:
                completed_status["status"] = "pending"
                stage_status["completed"] = completed_status
        elif (
            str(stage_state.get("next_action", "") or "").strip() == REVIEW_BLOCKING_ACTION
        ):
            stage_state["next_action"] = _released_review_next_action(current_stage)
        stage_status[current_stage] = current_stage_status
        stage_state["stage_status"] = stage_status
        return stage_state
