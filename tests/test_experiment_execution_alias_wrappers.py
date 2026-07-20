from copy import deepcopy

import pytest

from core.experiment_execution_input_summary import (
    EXPERIMENT_EXECUTION_INPUT_SUMMARY_KEY,
    LEGACY_EXECUTION_INPUT_SUMMARY_KEY,
    build_execution_input_summary_aliases,
)
from core.experiment_execution_package import (
    EXPERIMENT_EXECUTION_PACKAGE_KEY,
    EXPERIMENT_SPEC_V2_COMPARISON_KEY,
    EXPERIMENT_SPEC_V2_SHADOW_KEY,
    LEGACY_EXECUTION_INPUT_PACKAGE_KEY,
    LEGACY_EXECUTION_INPUT_PACKAGE_PRESENCE_KEY,
    build_execution_input_package_mirror,
    extract_execution_input_package,
    extract_experiment_spec_v2_comparison,
    extract_experiment_spec_v2_shadow,
    summarize_execution_input_package_presence,
)


def test_execution_package_keys_use_neutral_legacy_names():
    assert EXPERIMENT_EXECUTION_PACKAGE_KEY == "experiment_execution_package"
    assert LEGACY_EXECUTION_INPUT_PACKAGE_KEY == "legacy_execution_input_package"
    assert (
        LEGACY_EXECUTION_INPUT_PACKAGE_PRESENCE_KEY
        == "has_legacy_execution_input_package"
    )


def test_execution_summary_keys_use_neutral_legacy_names():
    assert EXPERIMENT_EXECUTION_INPUT_SUMMARY_KEY == "execution_input_summary"
    assert LEGACY_EXECUTION_INPUT_SUMMARY_KEY == "legacy_execution_input_summary"


def test_execution_package_and_summary_alias_helpers_keep_neutral_and_legacy_mirrors():
    package_payload = build_execution_input_package_mirror({"current_stage": "stage1_basic_validation"})
    summary_payload = build_execution_input_summary_aliases({"current_stage": "stage1_basic_validation"})

    assert set(package_payload.keys()) == {
        EXPERIMENT_EXECUTION_PACKAGE_KEY,
        LEGACY_EXECUTION_INPUT_PACKAGE_KEY,
    }
    assert set(summary_payload.keys()) == {
        EXPERIMENT_EXECUTION_INPUT_SUMMARY_KEY,
        LEGACY_EXECUTION_INPUT_SUMMARY_KEY,
    }


def test_execution_package_mirror_without_sidecars_keeps_exact_legacy_shape_and_values():
    v1 = {
        "current_stage": "stage1_basic_validation",
        "resume_context": {"requested_stage": "stage1_basic_validation"},
    }

    payload = build_execution_input_package_mirror(v1)

    assert payload == {
        EXPERIMENT_EXECUTION_PACKAGE_KEY: v1,
        LEGACY_EXECUTION_INPUT_PACKAGE_KEY: v1,
    }
    assert set(payload) == {
        EXPERIMENT_EXECUTION_PACKAGE_KEY,
        LEGACY_EXECUTION_INPUT_PACKAGE_KEY,
    }


def test_execution_package_mirror_attaches_v2_records_only_as_outer_siblings():
    v1 = {"current_stage": "stage1_basic_validation"}
    shadow = {
        "schema_version": "experiment_spec_v2",
        "domain_context": {"context_hash": "sha256:context"},
    }
    comparison = {
        "schema_version": "experiment_spec_v2_comparison_v1",
        "comparison_status": "equivalent_projection",
    }

    payload = build_execution_input_package_mirror(
        v1,
        experiment_spec_v2_shadow=shadow,
        experiment_spec_v2_comparison=comparison,
    )

    assert payload[EXPERIMENT_SPEC_V2_SHADOW_KEY] == shadow
    assert payload[EXPERIMENT_SPEC_V2_COMPARISON_KEY] == comparison
    assert EXPERIMENT_SPEC_V2_SHADOW_KEY not in payload[EXPERIMENT_EXECUTION_PACKAGE_KEY]
    assert EXPERIMENT_SPEC_V2_COMPARISON_KEY not in payload[EXPERIMENT_EXECUTION_PACKAGE_KEY]
    assert EXPERIMENT_SPEC_V2_SHADOW_KEY not in payload[LEGACY_EXECUTION_INPUT_PACKAGE_KEY]
    assert EXPERIMENT_SPEC_V2_COMPARISON_KEY not in payload[LEGACY_EXECUTION_INPUT_PACKAGE_KEY]


def test_old_execution_package_extractor_ignores_v2_outer_sidecars():
    v1 = {"current_stage": "stage2_real_dataset_validation"}
    payload = build_execution_input_package_mirror(
        v1,
        experiment_spec_v2_shadow={"schema_version": "experiment_spec_v2"},
        experiment_spec_v2_comparison={"comparison_status": "invalid_v2"},
    )

    assert extract_execution_input_package(payload) == v1


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        (
            {LEGACY_EXECUTION_INPUT_PACKAGE_KEY: {"source": "legacy"}},
            {"source": "legacy"},
        ),
        (
            {
                EXPERIMENT_EXECUTION_PACKAGE_KEY: {"source": "neutral"},
                LEGACY_EXECUTION_INPUT_PACKAGE_KEY: {"source": "legacy"},
            },
            {"source": "neutral"},
        ),
        (
            {
                EXPERIMENT_EXECUTION_PACKAGE_KEY: "invalid-neutral",
                LEGACY_EXECUTION_INPUT_PACKAGE_KEY: {"source": "legacy"},
            },
            {"source": "legacy"},
        ),
    ],
)
def test_old_execution_package_extractor_keeps_legacy_fallback_and_priority(
    payload,
    expected,
):
    assert extract_execution_input_package(payload) == expected


def test_v2_only_payload_does_not_become_a_v1_execution_package():
    payload = {
        EXPERIMENT_SPEC_V2_SHADOW_KEY: {"schema_version": "experiment_spec_v2"},
        EXPERIMENT_SPEC_V2_COMPARISON_KEY: {"comparison_status": "invalid_v2"},
    }

    assert extract_execution_input_package(payload) == {}


def test_v2_extractors_never_synthesize_records_from_v1_mirrors():
    payload = build_execution_input_package_mirror(
        {
            EXPERIMENT_SPEC_V2_SHADOW_KEY: {"nested": "not-an-outer-sidecar"},
            EXPERIMENT_SPEC_V2_COMPARISON_KEY: {"nested": "not-an-outer-comparison"},
        }
    )

    assert extract_experiment_spec_v2_shadow(payload) == {}
    assert extract_experiment_spec_v2_comparison(payload) == {}


def test_execution_package_extractors_are_independent_of_outer_insertion_order():
    v1 = {"current_stage": "stage3_systematic_tuning"}
    shadow = {"schema_version": "experiment_spec_v2"}
    comparison = {"comparison_status": "equivalent_projection"}
    forward = {
        EXPERIMENT_EXECUTION_PACKAGE_KEY: v1,
        LEGACY_EXECUTION_INPUT_PACKAGE_KEY: v1,
        EXPERIMENT_SPEC_V2_SHADOW_KEY: shadow,
        EXPERIMENT_SPEC_V2_COMPARISON_KEY: comparison,
    }
    reverse = dict(reversed(list(forward.items())))

    for payload in (forward, reverse):
        assert extract_execution_input_package(payload) == v1
        assert extract_experiment_spec_v2_shadow(payload) == shadow
        assert extract_experiment_spec_v2_comparison(payload) == comparison


def test_v2_sidecar_builder_deep_copies_caller_owned_records():
    shadow = {"domain_context": {"source_refs": ["identity:sha256:a"]}}
    comparison = {"difference_paths": ["domain_context.context_hash"]}
    expected_shadow = deepcopy(shadow)
    expected_comparison = deepcopy(comparison)

    payload = build_execution_input_package_mirror(
        {"current_stage": "stage1_basic_validation"},
        experiment_spec_v2_shadow=shadow,
        experiment_spec_v2_comparison=comparison,
    )
    shadow["domain_context"]["source_refs"].append("mutated")
    comparison["difference_paths"].append("mutated")

    assert payload[EXPERIMENT_SPEC_V2_SHADOW_KEY] == expected_shadow
    assert payload[EXPERIMENT_SPEC_V2_COMPARISON_KEY] == expected_comparison


def test_v2_sidecar_extractors_return_deep_copies():
    payload = build_execution_input_package_mirror(
        {"current_stage": "stage1_basic_validation"},
        experiment_spec_v2_shadow={"nested": {"items": ["shadow"]}},
        experiment_spec_v2_comparison={"nested": {"items": ["comparison"]}},
    )

    shadow = extract_experiment_spec_v2_shadow(payload)
    comparison = extract_experiment_spec_v2_comparison(payload)
    shadow["nested"]["items"].append("mutated")
    comparison["nested"]["items"].append("mutated")

    assert payload[EXPERIMENT_SPEC_V2_SHADOW_KEY] == {"nested": {"items": ["shadow"]}}
    assert payload[EXPERIMENT_SPEC_V2_COMPARISON_KEY] == {
        "nested": {"items": ["comparison"]}
    }


@pytest.mark.parametrize("invalid", [None, {}, "invalid", ["invalid"], 3])
def test_invalid_v2_sidecars_are_ignored_without_affecting_v1(invalid):
    v1 = {"current_stage": "stage4_research_exploration"}
    payload = build_execution_input_package_mirror(
        v1,
        experiment_spec_v2_shadow=invalid,
        experiment_spec_v2_comparison=invalid,
    )

    assert payload == {
        EXPERIMENT_EXECUTION_PACKAGE_KEY: v1,
        LEGACY_EXECUTION_INPUT_PACKAGE_KEY: v1,
    }
    assert extract_execution_input_package(payload) == v1
    assert extract_experiment_spec_v2_shadow(
        {EXPERIMENT_SPEC_V2_SHADOW_KEY: invalid}
    ) == {}
    assert extract_experiment_spec_v2_comparison(
        {EXPERIMENT_SPEC_V2_COMPARISON_KEY: invalid}
    ) == {}


@pytest.mark.parametrize(
    ("shadow", "comparison", "expected_sidecar_key"),
    [
        ({"valid": "shadow"}, None, EXPERIMENT_SPEC_V2_SHADOW_KEY),
        ({"valid": "shadow"}, {}, EXPERIMENT_SPEC_V2_SHADOW_KEY),
        (None, {"valid": "comparison"}, EXPERIMENT_SPEC_V2_COMPARISON_KEY),
        ({}, {"valid": "comparison"}, EXPERIMENT_SPEC_V2_COMPARISON_KEY),
    ],
)
def test_invalid_or_empty_v2_record_does_not_drop_its_valid_sibling(
    shadow,
    comparison,
    expected_sidecar_key,
):
    payload = build_execution_input_package_mirror(
        {"current_stage": "stage1_basic_validation"},
        experiment_spec_v2_shadow=shadow,
        experiment_spec_v2_comparison=comparison,
    )

    assert expected_sidecar_key in payload
    unexpected_sidecar_key = (
        EXPERIMENT_SPEC_V2_COMPARISON_KEY
        if expected_sidecar_key == EXPERIMENT_SPEC_V2_SHADOW_KEY
        else EXPERIMENT_SPEC_V2_SHADOW_KEY
    )
    assert unexpected_sidecar_key not in payload
    assert set(payload) == {
        EXPERIMENT_EXECUTION_PACKAGE_KEY,
        LEGACY_EXECUTION_INPUT_PACKAGE_KEY,
        expected_sidecar_key,
    }


def test_v2_sidecars_do_not_change_v1_presence_summary_contract():
    sidecars_only = {
        EXPERIMENT_SPEC_V2_SHADOW_KEY: {"schema_version": "experiment_spec_v2"},
        EXPERIMENT_SPEC_V2_COMPARISON_KEY: {"comparison_status": "invalid_v2"},
    }
    with_v1 = build_execution_input_package_mirror(
        {"current_stage": "stage5_component_ablation"},
        experiment_spec_v2_shadow={"schema_version": "experiment_spec_v2"},
    )

    assert summarize_execution_input_package_presence(sidecars_only) == {
        "has_experiment_execution_package": False,
        LEGACY_EXECUTION_INPUT_PACKAGE_PRESENCE_KEY: False,
    }
    assert summarize_execution_input_package_presence(with_v1) == {
        "has_experiment_execution_package": True,
        LEGACY_EXECUTION_INPUT_PACKAGE_PRESENCE_KEY: True,
    }


def test_v2_sidecars_cannot_change_v1_execution_fields():
    v1 = {
        "current_stage": "stage2_real_dataset_validation",
        "resume_context": {"requested_stage": "stage2_real_dataset_validation"},
        "requirements": ["keep-v1-requirement"],
        "constraints": ["keep-v1-constraint"],
        "dataset_policy": {"allow_synthetic": False},
        "gpu_mode": "prefer",
    }
    payload = build_execution_input_package_mirror(
        v1,
        experiment_spec_v2_shadow={
            "current_stage": "completed",
            "requirements": ["must-not-leak"],
            "dataset_policy": {"allow_synthetic": True},
        },
    )

    assert extract_execution_input_package(payload) == v1
