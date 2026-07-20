from __future__ import annotations

from typing import Any


PROJECT_REVIEWER_CONTRACT_VERSION = "project_reviewer_contract_v1"
_MAX_LLM_CONTRACT_ITEMS = 4
_MAX_LLM_CONTRACT_ITEM_CHARS = 120
_MAX_LLM_CONTRACT_VALUE_CHARS = 240


def build_project_reviewer_contract() -> dict[str, Any]:
    return {
        "contract_version": PROJECT_REVIEWER_CONTRACT_VERSION,
        "name": "project_side_method_faithfulness_reviewer",
        "goal": (
            "Judge whether the runnable code path genuinely implements the stage hypothesis, "
            "rather than a simple-fit proxy that only satisfies the minimum runtime or artifact requirements."
        ),
        "must_check": [
            "The executable code path aligns with the current hypothesis and stage contract.",
            "Claimed core method components are present in code and actually participate in execution.",
            "The implementation is not bypassed by a simpler convenience script, placeholder path, or artifact-only narrative.",
            "The saved stage evidence does not overclaim hypothesis-faithful execution compared with the inspected code.",
        ],
        "must_not_decide": [
            "Artifact completeness or schema validity as an end in itself.",
            "Metric quality, benchmark competitiveness, or paper-worthiness.",
            "Dataset provenance gaps unless they directly prove the code path is still a proxy.",
            "Natural-language report quality divorced from executable behavior.",
        ],
        "verdicts": {
            "pass": (
                "The executable code path is sufficiently hypothesis-faithful for the current stage gate."
            ),
            "revise": (
                "The executable code path still looks like a simplified fit, proxy, or weak substitute for the hypothesis."
            ),
        },
        "required_output_format": {
            "first_line_label": "Project-side reviewer feedback:",
            "required_fields_in_order": [
                "stage",
                "verdict",
                "review_source",
                "summary",
                "reasons",
                "required_changes",
                "evidence_paths",
                "review_attempt",
                "review_limit_reached",
            ],
            "format_rules": [
                "The first non-empty line must be exactly `Project-side reviewer feedback:`.",
                "After the label, output structured flat lines beginning with `- `.",
                "A verdict line is mandatory and must be either `pass` or `revise`.",
                "When the verdict is `revise`, include at least one concrete reason and at least one concrete required change.",
                "Include the current stage-local review_attempt and whether review_limit_reached is true or false.",
                "Do not replace the structured fields with free-form narrative only.",
            ],
        },
    }


def build_project_reviewer_contract_text() -> str:
    contract = build_project_reviewer_contract()
    lines = [
        f"Contract version: {contract['contract_version']}",
        f"Goal: {contract['goal']}",
        "Must check:",
    ]
    lines.extend(
        f"- {item}" for item in contract.get("must_check", []) if str(item).strip()
    )
    lines.append("Must not decide:")
    lines.extend(
        f"- {item}"
        for item in contract.get("must_not_decide", [])
        if str(item).strip()
    )
    lines.append("Verdicts:")
    verdicts = contract.get("verdicts", {})
    if isinstance(verdicts, dict):
        for key, value in verdicts.items():
            if str(key).strip():
                lines.append(f"- {key}: {value}")
    required_output_format = contract.get("required_output_format", {})
    if isinstance(required_output_format, dict):
        lines.append("Required reviewer output format:")
        first_line_label = str(
            required_output_format.get("first_line_label", "") or ""
        ).strip()
        if first_line_label:
            lines.append(f"- First line: {first_line_label}")
        required_fields = required_output_format.get("required_fields_in_order", [])
        if isinstance(required_fields, list) and required_fields:
            lines.append(
                "- Structured fields after the label: "
                + ", ".join(str(item).strip() for item in required_fields if str(item).strip())
            )
        format_rules = required_output_format.get("format_rules", [])
        if isinstance(format_rules, list):
            lines.extend(
                f"- {item}" for item in format_rules if str(item).strip()
            )
    return "\n".join(lines)


def build_project_reviewer_contract_for_llm(
    reviewer_contract: dict[str, Any] | None = None,
) -> str:
    contract = reviewer_contract if isinstance(reviewer_contract, dict) else {}
    if not contract:
        contract = build_project_reviewer_contract()

    lines: list[str] = []
    goal = _truncate_text(
        contract.get("goal", ""),
        limit=_MAX_LLM_CONTRACT_VALUE_CHARS,
    )
    if goal:
        lines.append(f"Reviewer goal: {goal}")

    must_check = _render_compact_contract_items(contract.get("must_check", []))
    if must_check:
        lines.append(f"Must check: {must_check}")

    must_not_decide = _render_compact_contract_items(
        contract.get("must_not_decide", [])
    )
    if must_not_decide:
        lines.append(
            "Do not fail solely for: "
            + must_not_decide
            + ". Treat these only as supporting signals when they directly show a proxy path."
        )

    verdicts = (
        contract.get("verdicts", {})
        if isinstance(contract.get("verdicts", {}), dict)
        else {}
    )
    pass_verdict = _truncate_text(
        verdicts.get("pass", ""),
        limit=_MAX_LLM_CONTRACT_VALUE_CHARS,
    )
    revise_verdict = _truncate_text(
        verdicts.get("revise", ""),
        limit=_MAX_LLM_CONTRACT_VALUE_CHARS,
    )
    if pass_verdict or revise_verdict:
        verdict_line_parts: list[str] = []
        if pass_verdict:
            verdict_line_parts.append(f"pass = {pass_verdict}")
        if revise_verdict:
            verdict_line_parts.append(f"revise = {revise_verdict}")
        lines.append("Verdicts: " + "; ".join(verdict_line_parts))

    return "\n".join(lines)


def _normalize_text_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _truncate_text(text: Any, *, limit: int) -> str:
    normalized = str(text or "").strip()
    if len(normalized) <= limit:
        return normalized
    return normalized[: max(0, limit - 3)] + "..."


def _normalize_truncated_text_list(
    value: Any,
    *,
    limit: int,
    item_limit: int = _MAX_LLM_CONTRACT_ITEM_CHARS,
) -> list[str]:
    normalized_values = _normalize_text_list(value)
    return [
        _truncate_text(item, limit=item_limit)
        for item in normalized_values[:limit]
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
