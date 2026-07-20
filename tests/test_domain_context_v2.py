from copy import deepcopy

import pytest

from core.domain_context import (
    DomainContextValidationError,
    assert_domain_context_contract_compatibility,
    build_framework_migration_shadow,
    build_routing_identity,
    build_unresolved_domain_context_v2,
    normalize_domain_context_v2,
    normalize_framework_migration_shadow,
    transition_capability_resolution,
    validate_domain_context_v2,
    write_stage_snapshot,
)
from core.settings import (
    AI4SFrameworkConfig,
    normalize_ai4s_framework_contract_mode,
)


def _build_shadow_context():
    routing_identity = build_routing_identity(
        domain_key="ai4bio",
        task_descriptor="new single-sequence protein structure method",
        resolution={
            "status": "resolved",
            "source": "legacy_reader",
            "legacy_input": "protein_structure",
            "reason": "unambiguous_legacy_domain_mapping",
        },
    )
    return build_unresolved_domain_context_v2(
        routing_identity=routing_identity,
        legacy_projection={
            "domain_key": "protein_structure",
            "mapped_domain_key": "ai4bio",
            "mapping_status": "resolved",
            "reason": "unambiguous_legacy_domain_mapping",
        },
        activation_state="shadow",
    )


def test_a0_domain_context_hash_is_deterministic_and_capability_is_unresolved():
    first = _build_shadow_context()
    second = _build_shadow_context()

    assert first == second
    assert first["schema_version"] == "domain_context_v2"
    assert first["activation_state"] == "shadow"
    assert first["routing_identity"]["domain_key"] == "ai4bio"
    assert first["routing_identity"]["identity_hash"].startswith("sha256:")
    assert first["capability_resolution"] == {
        "status": "unresolved",
        "primary_capability_key": None,
        "auxiliary_capability_keys": [],
        "source_refs": [],
        "version": "capability_resolution_v1",
        "payload_hash": first["capability_resolution"]["payload_hash"],
    }
    assert first["capability_resolution"]["payload_hash"].startswith("sha256:")
    assert first["stage_snapshots"] == {
        "retrieval": None,
        "hypothesis": None,
        "experiment": None,
        "paper": None,
    }
    assert first["host_validation_projection"] is None


@pytest.mark.parametrize(
    "mutator",
    [
        lambda payload: payload.update({"unexpected": True}),
        lambda payload: payload["routing_identity"].update(
            {"identity_hash": "sha256:tampered"}
        ),
        lambda payload: payload["capability_resolution"].update(
            {
                "status": "candidate",
                "primary_capability_key": "tc1_structure_interaction",
            }
        ),
    ],
)
def test_a0_context_rejects_unknown_tampered_or_premature_capability_fields(mutator):
    payload = deepcopy(_build_shadow_context())
    mutator(payload)

    is_valid, normalized, errors = validate_domain_context_v2(payload)

    assert is_valid is False
    assert normalized == {}
    assert errors


def test_a0_capability_and_stage_writers_fail_closed_before_later_batches():
    context = _build_shadow_context()

    with pytest.raises(DomainContextValidationError):
        transition_capability_resolution(
            context,
            next_resolution={
                "status": "candidate",
                "primary_capability_key": "tc1_structure_interaction",
                "auxiliary_capability_keys": [],
                "source_refs": ["user_goal"],
                "version": "capability_resolution_v1",
            },
        )

    with pytest.raises(DomainContextValidationError):
        write_stage_snapshot(
            context,
            stage_key="retrieval",
            snapshot={"status": "ready"},
        )


def test_checkpoint_migration_shadow_round_trips_without_becoming_a_mode_switch():
    context = _build_shadow_context()
    shadow = build_framework_migration_shadow(
        context,
        contract_mode="shadow",
    )

    normalized = normalize_framework_migration_shadow(shadow)

    assert normalized == shadow
    assert normalized["domain_context_v2"] == context
    assert normalized["contract_record"]["contract_mode"] == "shadow"
    assert normalized["contract_record"]["compatibility_fingerprint"].startswith(
        "sha256:"
    )

    tampered = deepcopy(shadow)
    tampered["contract_record"]["contract_mode"] = "active"
    with pytest.raises(DomainContextValidationError):
        normalize_framework_migration_shadow(tampered)


def test_framework_contract_mode_has_one_strict_config_owner():
    assert AI4SFrameworkConfig.CONTRACT_MODE == "shadow"
    assert normalize_ai4s_framework_contract_mode(" SHADOW ") == "shadow"
    with pytest.raises(ValueError):
        normalize_ai4s_framework_contract_mode("half-active")

    record = assert_domain_context_contract_compatibility("shadow")
    assert set(record) == {
        "contract_mode",
        "domain_context_version",
        "compatibility_fingerprint",
    }
    assert record["contract_mode"] == "shadow"
    assert record["domain_context_version"] == "domain_context_v2"

    with pytest.raises(DomainContextValidationError):
        assert_domain_context_contract_compatibility("active")


def test_legacy_reader_context_rejects_cross_field_mapping_contradictions():
    routing_identity = build_routing_identity(
        domain_key="ai4bio",
        task_descriptor="legacy checkpoint",
        resolution={
            "status": "resolved",
            "source": "legacy_reader",
            "legacy_input": "protein_structure",
            "reason": "unambiguous_legacy_domain_mapping",
        },
    )

    with pytest.raises(DomainContextValidationError):
        build_unresolved_domain_context_v2(
            routing_identity=routing_identity,
            legacy_projection={
                "domain_key": "protein_structure",
                "mapped_domain_key": "ai4chem",
                "mapping_status": "resolved",
                "reason": "unambiguous_legacy_domain_mapping",
            },
            activation_state="shadow",
        )


def test_normalizer_returns_a_deep_copy_not_mutable_source_state():
    source = _build_shadow_context()
    normalized = normalize_domain_context_v2(source)

    source["routing_identity"]["task_descriptor"] = "mutated"

    assert normalized["routing_identity"]["task_descriptor"] == (
        "new single-sequence protein structure method"
    )
