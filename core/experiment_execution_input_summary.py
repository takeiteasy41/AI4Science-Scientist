from __future__ import annotations

from typing import Any


EXPERIMENT_EXECUTION_INPUT_SUMMARY_KEY = "execution_input_summary"
LEGACY_EXECUTION_INPUT_SUMMARY_KEY = "legacy_execution_input_summary"


def build_execution_input_summary(
    input_package: Any,
) -> dict[str, str]:
    package = input_package if isinstance(input_package, dict) else {}
    return {
        "current_stage": str(package.get("current_stage", "") or "").strip(),
        "dataset_policy": str(package.get("dataset_policy", "") or "").strip(),
        "gpu_mode": str(package.get("gpu_mode", "") or "").strip(),
        "paper_entry_policy": str(
            package.get("paper_entry_policy", "") or ""
        ).strip(),
    }


def extract_execution_input_summary(
    payload: Any,
) -> dict[str, Any]:
    summary = payload if isinstance(payload, dict) else {}
    for key in (
        EXPERIMENT_EXECUTION_INPUT_SUMMARY_KEY,
        LEGACY_EXECUTION_INPUT_SUMMARY_KEY,
    ):
        candidate = summary.get(key, {})
        if isinstance(candidate, dict) and candidate:
            return dict(candidate)
    return {}


def build_execution_input_summary_aliases(
    execution_input_summary: Any,
) -> dict[str, dict[str, Any]]:
    normalized_summary = (
        dict(execution_input_summary)
        if isinstance(execution_input_summary, dict)
        else {}
    )
    return {
        EXPERIMENT_EXECUTION_INPUT_SUMMARY_KEY: dict(normalized_summary),
        LEGACY_EXECUTION_INPUT_SUMMARY_KEY: dict(normalized_summary),
    }


__all__ = [
    "EXPERIMENT_EXECUTION_INPUT_SUMMARY_KEY",
    "LEGACY_EXECUTION_INPUT_SUMMARY_KEY",
    "build_execution_input_summary",
    "build_execution_input_summary_aliases",
    "extract_execution_input_summary",
]
