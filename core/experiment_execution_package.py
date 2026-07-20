from __future__ import annotations

from copy import deepcopy
from typing import Any


EXPERIMENT_EXECUTION_PACKAGE_KEY = "experiment_execution_package"
LEGACY_EXECUTION_INPUT_PACKAGE_KEY = "legacy_execution_input_package"
LEGACY_EXECUTION_INPUT_PACKAGE_PRESENCE_KEY = "has_legacy_execution_input_package"
EXPERIMENT_SPEC_V2_SHADOW_KEY = "experiment_spec_v2_shadow"
EXPERIMENT_SPEC_V2_COMPARISON_KEY = "experiment_spec_v2_comparison"


def extract_execution_input_package(payload: Any) -> dict[str, Any]:
    mapping = payload if isinstance(payload, dict) else {}
    neutral_package = mapping.get(EXPERIMENT_EXECUTION_PACKAGE_KEY, {})
    if isinstance(neutral_package, dict) and neutral_package:
        return neutral_package
    legacy_package = mapping.get(LEGACY_EXECUTION_INPUT_PACKAGE_KEY, {})
    if isinstance(legacy_package, dict) and legacy_package:
        return legacy_package
    if isinstance(neutral_package, dict):
        return neutral_package
    if isinstance(legacy_package, dict):
        return legacy_package
    return {}


def _extract_outer_mapping_record(payload: Any, key: str) -> dict[str, Any]:
    mapping = payload if isinstance(payload, dict) else {}
    record = mapping.get(key, {})
    if not isinstance(record, dict) or not record:
        return {}
    return deepcopy(record)


def extract_experiment_spec_v2_shadow(payload: Any) -> dict[str, Any]:
    return _extract_outer_mapping_record(payload, EXPERIMENT_SPEC_V2_SHADOW_KEY)


def extract_experiment_spec_v2_comparison(payload: Any) -> dict[str, Any]:
    return _extract_outer_mapping_record(payload, EXPERIMENT_SPEC_V2_COMPARISON_KEY)


def build_execution_input_package_mirror(
    input_package: Any,
    *,
    experiment_spec_v2_shadow: Any = None,
    experiment_spec_v2_comparison: Any = None,
) -> dict[str, dict[str, Any]]:
    normalized_package = (
        dict(input_package) if isinstance(input_package, dict) else {}
    )
    mirrored_package = {
        EXPERIMENT_EXECUTION_PACKAGE_KEY: dict(normalized_package),
        LEGACY_EXECUTION_INPUT_PACKAGE_KEY: dict(normalized_package),
    }
    if isinstance(experiment_spec_v2_shadow, dict) and experiment_spec_v2_shadow:
        mirrored_package[EXPERIMENT_SPEC_V2_SHADOW_KEY] = deepcopy(
            experiment_spec_v2_shadow
        )
    if (
        isinstance(experiment_spec_v2_comparison, dict)
        and experiment_spec_v2_comparison
    ):
        mirrored_package[EXPERIMENT_SPEC_V2_COMPARISON_KEY] = deepcopy(
            experiment_spec_v2_comparison
        )
    return mirrored_package


def summarize_execution_input_package_presence(payload: Any) -> dict[str, bool]:
    mapping = payload if isinstance(payload, dict) else {}
    legacy_package = mapping.get(LEGACY_EXECUTION_INPUT_PACKAGE_KEY, {})
    if not isinstance(legacy_package, dict):
        legacy_package = {}
    execution_input_package = extract_execution_input_package(mapping)
    has_legacy_execution_input_package = bool(legacy_package or execution_input_package)
    return {
        "has_experiment_execution_package": bool(execution_input_package),
        LEGACY_EXECUTION_INPUT_PACKAGE_PRESENCE_KEY: has_legacy_execution_input_package,
    }


__all__ = [
    "EXPERIMENT_EXECUTION_PACKAGE_KEY",
    "EXPERIMENT_SPEC_V2_COMPARISON_KEY",
    "EXPERIMENT_SPEC_V2_SHADOW_KEY",
    "LEGACY_EXECUTION_INPUT_PACKAGE_KEY",
    "LEGACY_EXECUTION_INPUT_PACKAGE_PRESENCE_KEY",
    "build_execution_input_package_mirror",
    "extract_execution_input_package",
    "extract_experiment_spec_v2_comparison",
    "extract_experiment_spec_v2_shadow",
    "summarize_execution_input_package_presence",
]
