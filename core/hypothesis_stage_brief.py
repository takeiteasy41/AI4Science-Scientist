from __future__ import annotations

from copy import deepcopy
import re
from typing import Any, Dict


def _clean_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _clean_multiline_text(value: Any) -> str:
    lines = [str(line or "").rstrip() for line in str(value or "").splitlines()]
    cleaned = [line for line in lines if line.strip()]
    return "\n".join(cleaned).strip()


def _clean_string_list(values: Any, *, limit: int | None = None) -> list[str]:
    if not isinstance(values, (list, tuple)):
        return []
    cleaned: list[str] = []
    for item in values:
        text = _clean_text(item)
        if not text or text in cleaned:
            continue
        cleaned.append(text)
        if limit is not None and len(cleaned) >= limit:
            break
    return cleaned


def _split_nonempty_lines(value: Any, *, limit: int | None = None) -> list[str]:
    cleaned: list[str] = []
    for line in str(value or "").splitlines():
        text = str(line or "").strip()
        if not text or text in cleaned:
            continue
        cleaned.append(text)
        if limit is not None and len(cleaned) >= limit:
            break
    return cleaned


def _derive_contract_strength(benchmark_evidence_bundle: Dict[str, Any]) -> str:
    resolution_status = _clean_text(
        benchmark_evidence_bundle.get("resolution_status", "")
    ).lower()
    selected_target = (
        benchmark_evidence_bundle.get("selected_target", {})
        if isinstance(benchmark_evidence_bundle.get("selected_target", {}), dict)
        else {}
    )
    comparability = _clean_text(selected_target.get("comparability", "")).lower()
    if resolution_status == "resolved" and comparability in {"", "exact", "resolved"}:
        return "strong"
    if comparability == "adjacent" or resolution_status == "fallback":
        return "adjacent"
    if resolution_status:
        return resolution_status
    return "unknown"


def _derive_forbidden_drifts(
    *,
    protocol: Dict[str, Any],
    selected_target: Dict[str, Any],
) -> list[str]:
    forbidden_drifts: list[str] = []
    protocol_constraints = (
        ("task", "Do not switch benchmark task family away from {}."),
        (
            "dataset_or_benchmark",
            "Do not switch benchmark dataset family away from {}.",
        ),
        ("metric", "Do not switch benchmark metric family away from {}."),
    )
    for key, template in protocol_constraints:
        value = _clean_text(protocol.get(key, ""))
        if not value:
            continue
        rendered = template.format(value)
        if rendered not in forbidden_drifts:
            forbidden_drifts.append(rendered)

    baseline_name = _clean_text(selected_target.get("model_name", ""))
    if baseline_name:
        comparator_drift = (
            f"Do not replace the comparable baseline family away from {baseline_name} unless the benchmark contract is re-established."
        )
        if comparator_drift not in forbidden_drifts:
            forbidden_drifts.append(comparator_drift)
    return forbidden_drifts


def _derive_minimum_mvp_requirements(
    *,
    protocol: Dict[str, Any],
    selected_target: Dict[str, Any],
) -> list[str]:
    minimum_mvp_requirements: list[str] = []

    task = _clean_text(protocol.get("task", ""))
    dataset = _clean_text(protocol.get("dataset_or_benchmark", ""))
    metric = _clean_text(protocol.get("metric", ""))
    if task and dataset and metric:
        minimum_mvp_requirements.append(
            f"Define the first MVP success test on {task} / {dataset} using {metric}."
        )

    baseline_name = _clean_text(selected_target.get("model_name", ""))
    comparability = _clean_text(selected_target.get("comparability", "")).lower()
    if baseline_name:
        minimum_mvp_requirements.append(
            f"Name {baseline_name} as the first MVP comparator, or justify a narrower comparator in the same baseline family."
        )
    if comparability == "adjacent":
        minimum_mvp_requirements.append(
            "If the comparator is only adjacent rather than exact, label that status explicitly in the MVP plan."
        )
    return minimum_mvp_requirements


def normalize_hypothesis_stage_brief(brief: Dict[str, Any] | None) -> Dict[str, Any]:
    payload = brief if isinstance(brief, dict) else {}

    goal_frame = payload.get("goal_frame", {}) if isinstance(payload.get("goal_frame", {}), dict) else {}
    domain_frame = payload.get("domain_frame", {}) if isinstance(payload.get("domain_frame", {}), dict) else {}
    literature_frame = (
        payload.get("literature_frame", {})
        if isinstance(payload.get("literature_frame", {}), dict)
        else {}
    )
    benchmark_frame = (
        payload.get("benchmark_frame", {})
        if isinstance(payload.get("benchmark_frame", {}), dict)
        else {}
    )
    memory_frame = (
        payload.get("memory_frame", {})
        if isinstance(payload.get("memory_frame", {}), dict)
        else {}
    )
    generation_guardrails = (
        payload.get("generation_guardrails", {})
        if isinstance(payload.get("generation_guardrails", {}), dict)
        else {}
    )

    benchmark_evidence_bundle = (
        deepcopy(benchmark_frame.get("benchmark_evidence_bundle", {}))
        if isinstance(benchmark_frame.get("benchmark_evidence_bundle", {}), dict)
        else {}
    )
    selected_target = (
        deepcopy(benchmark_frame.get("selected_target", {}))
        if isinstance(benchmark_frame.get("selected_target", {}), dict)
        else {}
    )
    goal_text = _clean_text(goal_frame.get("goal", "")) or _clean_text(
        goal_frame.get("user_goal", "")
    )

    normalized = {
        "goal_frame": {
            "user_goal": _clean_text(goal_frame.get("user_goal", "")),
            "goal": goal_text,
            "goal_constraints": _clean_string_list(goal_frame.get("goal_constraints", []), limit=8),
            "explicit_success_target": _clean_text(goal_frame.get("explicit_success_target", "")),
        },
        "domain_frame": {
            "domain_key": _clean_text(domain_frame.get("domain_key", "")) or "unknown",
            "domain_name": _clean_text(domain_frame.get("domain_name", "")),
            "domain_focus": _clean_text(domain_frame.get("domain_focus", "")),
            "domain_metrics": _clean_text(domain_frame.get("domain_metrics", "")),
            "domain_key_gaps": _clean_string_list(domain_frame.get("domain_key_gaps", []), limit=8),
        },
        "literature_frame": {
            "literature_summary": _clean_multiline_text(
                literature_frame.get("literature_summary", "")
            )
            or "No literature input",
            "dominant_methods": _clean_string_list(literature_frame.get("dominant_methods", []), limit=8),
            "validated_findings": _clean_string_list(literature_frame.get("validated_findings", []), limit=8),
            "open_gaps": _clean_string_list(literature_frame.get("open_gaps", []), limit=8),
            "quality_risks": _clean_string_list(literature_frame.get("quality_risks", []), limit=8),
            "design_constraints": _clean_string_list(literature_frame.get("design_constraints", []), limit=8),
        },
        "benchmark_frame": {
            "protocol_candidates": deepcopy(benchmark_frame.get("protocol_candidates", []))
            if isinstance(benchmark_frame.get("protocol_candidates", []), list)
            else [],
            "benchmark_evidence_bundle": benchmark_evidence_bundle,
            "resolution_status": _clean_text(benchmark_frame.get("resolution_status", "")),
            "selected_target": selected_target,
            "contract_strength": _clean_text(benchmark_frame.get("contract_strength", "")),
            "benchmark_contract_text": _clean_multiline_text(
                benchmark_frame.get("benchmark_contract_text", "")
            ),
        },
        "memory_frame": {
            "historical_failure_modes": _clean_string_list(
                memory_frame.get("historical_failure_modes", []),
                limit=8,
            ),
            "prior_winner_patterns": _clean_string_list(
                memory_frame.get("prior_winner_patterns", []),
                limit=8,
            ),
            "prior_loser_patterns": _clean_string_list(
                memory_frame.get("prior_loser_patterns", []),
                limit=8,
            ),
            "matched_memory_entries": _clean_string_list(
                memory_frame.get("matched_memory_entries", []),
                limit=16,
            ),
            "memory_context_text": _clean_multiline_text(
                memory_frame.get("memory_context_text", "")
            ),
        },
        "generation_guardrails": {
            "forbidden_drifts": _clean_string_list(
                generation_guardrails.get("forbidden_drifts", []),
                limit=8,
            ),
            "must_preserve_anchors": _clean_string_list(
                generation_guardrails.get("must_preserve_anchors", []),
                limit=8,
            ),
            "minimum_mvp_requirements": _clean_string_list(
                generation_guardrails.get("minimum_mvp_requirements", []),
                limit=8,
            ),
            "evidence_policy": _clean_text(generation_guardrails.get("evidence_policy", "")),
        },
    }
    return normalized


def build_hypothesis_stage_brief(
    *,
    user_goal: str,
    goal: str = "",
    domain_key: str = "unknown",
    domain_context: Dict[str, Any] | None = None,
    literature_review: str = "",
    hypothesis_memory_context: str = "",
    benchmark_evidence_bundle: Dict[str, Any] | None = None,
    benchmark_contract_text: str = "",
) -> Dict[str, Any]:
    domain_payload = domain_context if isinstance(domain_context, dict) else {}
    benchmark_payload = (
        deepcopy(benchmark_evidence_bundle)
        if isinstance(benchmark_evidence_bundle, dict)
        else {}
    )
    protocol = (
        deepcopy(benchmark_payload.get("protocol", {}))
        if isinstance(benchmark_payload.get("protocol", {}), dict)
        else {}
    )
    selected_target = (
        deepcopy(benchmark_payload.get("selected_target", {}))
        if isinstance(benchmark_payload.get("selected_target", {}), dict)
        else {}
    )

    must_preserve_anchors = []
    for value in (
        protocol.get("task", ""),
        protocol.get("dataset_or_benchmark", ""),
        protocol.get("metric", ""),
        selected_target.get("model_name", ""),
    ):
        text = _clean_text(value)
        if text and text not in must_preserve_anchors:
            must_preserve_anchors.append(text)
    forbidden_drifts = _derive_forbidden_drifts(
        protocol=protocol,
        selected_target=selected_target,
    )
    minimum_mvp_requirements = _derive_minimum_mvp_requirements(
        protocol=protocol,
        selected_target=selected_target,
    )
    resolved_goal = _clean_text(goal or user_goal)

    brief = {
        "goal_frame": {
            "user_goal": user_goal,
            "goal": resolved_goal,
            "goal_constraints": [],
            "explicit_success_target": "",
        },
        "domain_frame": {
            "domain_key": domain_key or "unknown",
            "domain_name": domain_payload.get("name", ""),
            "domain_focus": domain_payload.get("focus", ""),
            "domain_metrics": domain_payload.get("metrics", ""),
            "domain_key_gaps": list(domain_payload.get("key_gaps", []) or []),
        },
        "literature_frame": {
            "literature_summary": literature_review or "No literature input",
            "dominant_methods": [],
            "validated_findings": [],
            "open_gaps": [],
            "quality_risks": [],
            "design_constraints": [],
        },
        "benchmark_frame": {
            "protocol_candidates": [protocol] if protocol else [],
            "benchmark_evidence_bundle": benchmark_payload,
            "resolution_status": benchmark_payload.get("resolution_status", ""),
            "selected_target": selected_target,
            "contract_strength": _derive_contract_strength(benchmark_payload),
            "benchmark_contract_text": benchmark_contract_text,
        },
        "memory_frame": {
            "historical_failure_modes": [],
            "prior_winner_patterns": [],
            "prior_loser_patterns": [],
            "matched_memory_entries": _split_nonempty_lines(hypothesis_memory_context, limit=16),
            "memory_context_text": hypothesis_memory_context,
        },
        "generation_guardrails": {
            "forbidden_drifts": forbidden_drifts,
            "must_preserve_anchors": must_preserve_anchors,
            "minimum_mvp_requirements": minimum_mvp_requirements,
            "evidence_policy": (
                "Use literature, benchmark evidence, and historical memory as aligned "
                "inputs without collapsing them into a single hard gate."
            ),
        },
    }
    return normalize_hypothesis_stage_brief(brief)


def summarize_hypothesis_stage_brief(brief: Dict[str, Any] | None) -> str:
    normalized = normalize_hypothesis_stage_brief(brief)
    goal_frame = normalized["goal_frame"]
    domain_frame = normalized["domain_frame"]
    literature_frame = normalized["literature_frame"]
    benchmark_frame = normalized["benchmark_frame"]
    memory_frame = normalized["memory_frame"]
    generation_guardrails = normalized["generation_guardrails"]

    lines = ["[Hypothesis Stage Brief]"]

    lines.extend(
        [
            "Goal frame:",
            f"- User goal: {goal_frame['user_goal'] or 'n/a'}",
            f"- Goal: {goal_frame['goal'] or goal_frame['user_goal'] or 'n/a'}",
        ]
    )
    if goal_frame["explicit_success_target"]:
        lines.append(f"- Explicit success target: {goal_frame['explicit_success_target']}")
    if goal_frame["goal_constraints"]:
        lines.append("- Goal constraints: " + "; ".join(goal_frame["goal_constraints"]))

    lines.extend(
        [
            "",
            "Domain frame:",
            f"- Domain key: {domain_frame['domain_key']}",
            f"- Domain name: {domain_frame['domain_name'] or 'unknown'}",
        ]
    )
    if domain_frame["domain_focus"]:
        lines.append(f"- Domain focus: {domain_frame['domain_focus']}")
    if domain_frame["domain_metrics"]:
        lines.append(f"- Domain metrics: {domain_frame['domain_metrics']}")
    if domain_frame["domain_key_gaps"]:
        lines.append("- Domain key gaps: " + "; ".join(domain_frame["domain_key_gaps"][:5]))

    lines.extend(["", "[Literature Frame]", literature_frame["literature_summary"]])

    if memory_frame["memory_context_text"]:
        lines.extend(["", "[Historical Hypothesis Memory]", memory_frame["memory_context_text"]])

    if benchmark_frame["benchmark_contract_text"]:
        benchmark_text = benchmark_frame["benchmark_contract_text"]
        if benchmark_text.startswith("[Benchmark Contract]"):
            lines.extend(["", benchmark_text])
        else:
            lines.extend(["", "[Benchmark Contract]", benchmark_text])

    if generation_guardrails["must_preserve_anchors"]:
        lines.extend(
            [
                "",
                "[Generation Guardrails]",
                "- Must preserve anchors: "
                + "; ".join(generation_guardrails["must_preserve_anchors"]),
            ]
        )
    if generation_guardrails["evidence_policy"]:
        if "[Generation Guardrails]" not in lines:
            lines.extend(["", "[Generation Guardrails]"])
        lines.append(f"- Evidence policy: {generation_guardrails['evidence_policy']}")

    return "\n".join(lines).strip()
