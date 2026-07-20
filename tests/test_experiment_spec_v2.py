from copy import deepcopy
import inspect
import re

import pytest
from pydantic import ValidationError

from agents.domain_adapter import build_legacy_domain_context_v2
from core.experiment_schema import ExperimentSpecV2
from core.experiment_spec import (
    EXPERIMENT_SPEC_V2_SCHEMA_VERSION,
    RUN_LOCAL_TASK_CONTRACT_V2_SCHEMA_VERSION,
    ExperimentSpecVersionError,
    build_experiment_spec,
    build_experiment_spec_v2_comparison,
    build_run_local_task_contract_v2,
    canonical_experiment_payload_hash,
    migrate_experiment_spec_v1_to_v2,
    normalize_experiment_spec,
    normalize_experiment_spec_v2,
    normalize_experiment_spec_v2_comparison,
    normalize_run_local_task_contract_v2,
    project_experiment_spec_v2_to_v1,
)
import core.experiment_spec as experiment_spec_module


SHA_A = "sha256:" + "a" * 64
SHA_B = "sha256:" + "b" * 64


def _hashed_record(payload):
    record = deepcopy(payload)
    record["payload_hash"] = canonical_experiment_payload_hash(record)
    return record


def _build_v1(*, hypothesis="Demo hypothesis", user_goal="Demo goal"):
    return build_experiment_spec(
        hypothesis=hypothesis,
        domain="protein_structure",
        user_goal=user_goal,
        current_stage="stage1_basic_validation",
        artifact_scope_id="demo_scope",
        requirements=["preserve the V1 execution path"],
        constraints=["do not infer V2 from the domain string"],
        dataset_policy="ai4s_datasets_then_hf_then_openml_then_uci",
        gpu_mode="off",
    )


def _build_context():
    return build_legacy_domain_context_v2(
        legacy_domain_key="protein_structure",
        task_descriptor="Anonymous geometry prediction probe",
        activation_state="shadow",
    )


def _build_provenance(*, origin_id):
    return _hashed_record(
        {
            "schema_version": "evidence_provenance_ref_v2",
            "origin_type": "registered_source",
            "origin_id": origin_id,
            "origin_version": "v1",
            "access_policy": "registered_access_policy",
            "source_refs": [f"source:{origin_id}"],
        }
    )


def _build_lineage(*, is_synthetic):
    return _hashed_record(
        {
            "schema_version": "evidence_lineage_flags_v2",
            "is_synthetic": is_synthetic,
            "is_simulation": False,
            "is_deidentified": None,
            "is_external": False,
            "contains_sensitive_data": False,
            "source_refs": ["lineage:registered"],
        }
    )


def _build_selected_source(*, source_id, evidence_class, role, payload_hash):
    return _hashed_record(
        {
            "source_id": source_id,
            "evidence_class": evidence_class,
            "role": role,
            "provenance": _build_provenance(origin_id=source_id),
            "lineage_flags": _build_lineage(is_synthetic=False),
            "source_refs": [f"source:{source_id}"],
            "source_payload_hash": payload_hash,
            "validator_profile_key": "requested_validator_profile",
            "validator_profile_version": "validator_profile_v1",
        }
    )


def _build_evaluation_protocol():
    return _hashed_record(
        {
            "schema_version": "evaluation_protocol_ref_v2",
            "protocol_key": "registered_protocol",
            "protocol_version": "protocol_v1",
            "source_refs": ["benchmark:registered_protocol"],
        }
    )


def _build_risk_policy():
    return _hashed_record(
        {
            "schema_version": "risk_policy_v2",
            "policy_key": "generic_scientific_risk",
            "policy_version": "risk_policy_v1",
            "risk_flags": ["distribution_shift", "leakage"],
            "required_controls": ["negative_control", "split_audit"],
            "source_refs": ["risk:generic"],
        }
    )


def _build_claim_policy():
    return _hashed_record(
        {
            "schema_version": "claim_policy_v2",
            "policy_version": "claim_policy_v1",
            "maximum_permitted_claim_types": ["pre_run_plan_only"],
            "source_refs": ["claim:pre_run"],
        }
    )


def _build_contract(
    *,
    hypothesis="Demo hypothesis",
    context=None,
    selected_sources=None,
    task_descriptor="Anonymous geometry prediction probe",
    status="blocked",
    status_reason_codes=None,
    primary_capability_key=None,
    external_execution_required=False,
    allowed_evidence_classes=None,
):
    context = deepcopy(context) if context is not None else _build_context()
    if selected_sources is None:
        selected_sources = [
            _build_selected_source(
                source_id="source-b",
                evidence_class="public_benchmark",
                role="primary",
                payload_hash=SHA_B,
            ),
            _build_selected_source(
                source_id="source-a",
                evidence_class="observational_dataset",
                role="contextual",
                payload_hash=SHA_A,
            ),
        ]
    if status_reason_codes is None:
        status_reason_codes = (
            ["insufficient_structural_evidence"] if status == "blocked" else []
        )
    return build_run_local_task_contract_v2(
        status=status,
        status_reason_codes=status_reason_codes,
        task_descriptor=task_descriptor,
        routing_identity_hash=context["routing_identity"]["identity_hash"],
        capability_resolution_hash=context["capability_resolution"]["payload_hash"],
        hypothesis=hypothesis,
        primary_capability_key=primary_capability_key,
        auxiliary_capability_keys=[],
        execution_mode="local_pre_run_plan",
        evaluation_protocol=_build_evaluation_protocol(),
        risk_policy=_build_risk_policy(),
        allowed_evidence_classes=(
            ["public_benchmark", "observational_dataset"]
            if allowed_evidence_classes is None
            else allowed_evidence_classes
        ),
        selected_evidence_sources=selected_sources,
        requested_validation_targets=[
            {
                "target_id": "target-b",
                "target_type": "scientific_fidelity",
                "description": "Evaluate the pre-run target.",
                "source_refs": ["target:benchmark"],
            },
            {
                "target_id": "target-a",
                "target_type": "negative_control",
                "description": "Run the registered negative control.",
                "source_refs": ["target:negative-control"],
            },
        ],
        claim_policy=_build_claim_policy(),
        external_execution_required=external_execution_required,
        external_validation_requirements=[
            {
                "requirement_id": "requirement-b",
                "requirement_type": "external_confirmation",
                "description": "Retain the external validation ceiling.",
                "required_for_claim_types": ["external_validity"],
                "source_refs": ["requirement:external"],
            },
            {
                "requirement_id": "requirement-a",
                "requirement_type": "independent_check",
                "description": "Retain independent verification.",
                "required_for_claim_types": ["independent_support"],
                "source_refs": ["requirement:independent"],
            },
        ],
        source_refs=["hypothesis:snapshot", "benchmark:protocol"],
    )


def _build_v2(*, hypothesis="Demo hypothesis"):
    v1 = _build_v1(hypothesis=hypothesis)
    context = _build_context()
    contract = _build_contract(hypothesis=hypothesis, context=context)
    return v1, context, contract, migrate_experiment_spec_v1_to_v2(
        v1,
        domain_context=context,
        run_local_task_contract=contract,
    )


def _rehash_record(record):
    updated = deepcopy(record)
    updated.pop("payload_hash", None)
    updated["payload_hash"] = canonical_experiment_payload_hash(updated)
    return updated


def test_canonical_hypothesis_binding_hash_has_independent_fixed_digest():
    payload = {
        "schema_version": "experiment_spec_hypothesis_binding_v1",
        "hypothesis": "Demo hypothesis",
    }

    assert canonical_experiment_payload_hash(payload) == (
        "sha256:73dbb78e7587f19d54915a15a42a0d871fe107534bcfc0ecb1ce185fb5e2cf1c"
    )
    assert canonical_experiment_payload_hash(dict(reversed(list(payload.items())))) == (
        "sha256:73dbb78e7587f19d54915a15a42a0d871fe107534bcfc0ecb1ce185fb5e2cf1c"
    )


def test_run_local_contract_has_independent_fixed_digest_fixture():
    assert _build_contract()["payload_hash"] == (
        "sha256:c7a886e2d7e147f557ae40f66f7c4eaeed1a671d45908d36275c5919ad338c22"
    )


def test_v2_round_trip_is_exact_and_does_not_mutate_inputs():
    v1 = _build_v1()
    context = _build_context()
    contract = _build_contract(context=context)
    expected_v1 = deepcopy(v1)
    expected_context = deepcopy(context)
    expected_contract = deepcopy(contract)

    v2 = migrate_experiment_spec_v1_to_v2(
        v1,
        domain_context=context,
        run_local_task_contract=contract,
    )

    assert v2["schema_version"] == EXPERIMENT_SPEC_V2_SCHEMA_VERSION
    assert v2["run_local_task_contract"]["schema_version"] == (
        RUN_LOCAL_TASK_CONTRACT_V2_SCHEMA_VERSION
    )
    assert normalize_experiment_spec_v2(v2) == v2
    assert v1 == expected_v1
    assert context == expected_context
    assert contract == expected_contract


def test_v1_to_v2_requires_explicit_context_and_contract():
    with pytest.raises(TypeError):
        migrate_experiment_spec_v1_to_v2(_build_v1())


def test_v1_to_v2_to_v1_projection_is_exact():
    v1, _, _, v2 = _build_v2()

    assert project_experiment_spec_v2_to_v1(v2) == v1


def test_v1_list_order_and_duplicates_survive_v2_projection_exactly():
    raw_v1 = _build_v1()
    raw_v1["requirements"] = ["second", "first", "second"]
    raw_v1["constraints"] = ["zeta", "alpha", "zeta"]
    normalized_v1 = normalize_experiment_spec(raw_v1)
    context = _build_context()
    contract = _build_contract(context=context)

    v2 = migrate_experiment_spec_v1_to_v2(
        normalized_v1,
        domain_context=context,
        run_local_task_contract=contract,
    )

    assert v2["requirements"] == ["second", "first", "second"]
    assert v2["constraints"] == ["zeta", "alpha", "zeta"]
    assert project_experiment_spec_v2_to_v1(v2) == normalized_v1


def test_v1_normalizer_rejects_an_actual_v2_model_instance_before_field_loss():
    _, _, _, v2 = _build_v2()
    v2_model = ExperimentSpecV2.model_validate(v2)

    with pytest.raises(ExperimentSpecVersionError):
        normalize_experiment_spec(v2_model)


def test_v2_rejects_unknown_top_level_and_nested_contract_fields():
    _, _, _, v2 = _build_v2()
    top_level = deepcopy(v2)
    top_level["host_verdict"] = "passed"
    nested = deepcopy(v2)
    nested["run_local_task_contract"]["validated_claim_types"] = ["success"]

    with pytest.raises(ValidationError):
        normalize_experiment_spec_v2(top_level)
    with pytest.raises(ValidationError):
        normalize_experiment_spec_v2(nested)


def test_v2_rejects_host_truth_hidden_in_nested_provenance():
    _, _, _, v2 = _build_v2()
    tampered = deepcopy(v2)
    tampered["run_local_task_contract"]["selected_evidence_sources"][0][
        "provenance"
    ]["host_verdict"] = "passed"

    with pytest.raises(ValidationError):
        normalize_experiment_spec_v2(tampered)


def test_v2_rejects_string_coercion_for_load_bearing_boolean_fields():
    _, _, _, v2 = _build_v2()
    tampered = deepcopy(v2)
    tampered["run_local_task_contract"]["selected_evidence_sources"][0][
        "lineage_flags"
    ]["is_synthetic"] = "false"

    with pytest.raises(ValidationError):
        normalize_experiment_spec_v2(tampered)
    with pytest.raises(ValidationError):
        _build_contract(external_execution_required="false")


@pytest.mark.parametrize(
    ("path", "malformed_value"),
    [
        (("resume_context", "resume_requested"), "false"),
        (("resume_context", "carry_over_notes"), ["  "]),
        (("sandbox_policy", "reuse_existing_python"), "false"),
        (
            (
                "stage_contracts",
                "stage1_basic_validation",
                "allowed_data",
            ),
            [123],
        ),
        (
            ("stage_runtime_configs", "stage1_basic_validation"),
            "not-an-object",
        ),
    ],
)
def test_v2_rejects_inherited_v1_nested_coercions_and_comparison_marks_invalid(
    path,
    malformed_value,
):
    v1, _, _, v2 = _build_v2()
    malformed = deepcopy(v2)
    target = malformed
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = malformed_value

    with pytest.raises(ValidationError):
        normalize_experiment_spec_v2(malformed)
    assert build_experiment_spec_v2_comparison(v1, malformed)[
        "comparison_status"
    ] == "invalid_v2"


def test_v2_preserves_legacy_freeform_history_without_treating_it_as_host_truth():
    raw_v1 = _build_v1()
    raw_v1["resume_context"]["stage_loop"] = {"host_verdict": "legacy-history"}
    raw_v1["stage_runtime_configs"]["stage1_basic_validation"][
        "legacy_schema_extension"
    ] = {"metric_value": {"type": "number"}}
    normalized_v1 = normalize_experiment_spec(raw_v1)
    context = _build_context()
    contract = _build_contract(context=context)

    v2 = migrate_experiment_spec_v1_to_v2(
        normalized_v1,
        domain_context=context,
        run_local_task_contract=contract,
    )

    assert project_experiment_spec_v2_to_v1(v2) == normalized_v1
    assert build_experiment_spec_v2_comparison(normalized_v1, v2)[
        "comparison_status"
    ] == "equivalent_projection"
    assert "host_verdict" not in repr(v2["domain_context"])
    assert "host_verdict" not in repr(v2["run_local_task_contract"])


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("resume_context", "stage_loop", "host_verdict"), "sidecar-only"),
        (
            (
                "stage_runtime_configs",
                "stage1_basic_validation",
                "host_verdict",
            ),
            "sidecar-only",
        ),
    ],
)
def test_v2_only_legacy_freeform_injection_is_projection_mismatch_not_invalid(
    path,
    value,
):
    v1, _, _, v2 = _build_v2()
    injected = deepcopy(v2)
    target = injected
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value

    comparison = build_experiment_spec_v2_comparison(v1, injected)

    assert comparison["comparison_status"] == "projection_mismatch"
    assert comparison["projection_equal"] is False


@pytest.mark.parametrize(
    "overrides",
    [
        {"status_reason_codes": "insufficient_structural_evidence"},
        {"allowed_evidence_classes": "public_benchmark"},
        {"primary_capability_key": 123},
        {"hypothesis": 123},
    ],
)
def test_contract_builder_rejects_coercible_wrong_scalar_and_list_types(overrides):
    with pytest.raises((ValidationError, ValueError)):
        _build_contract(**overrides)


def test_v2_rejects_empty_load_bearing_source_refs():
    _, _, _, v2 = _build_v2()
    tampered = deepcopy(v2)
    tampered["run_local_task_contract"]["selected_evidence_sources"][0][
        "provenance"
    ]["source_refs"] = []

    with pytest.raises(ValueError, match="source_refs"):
        normalize_experiment_spec_v2(tampered)


def test_v2_rejects_domain_context_hash_mismatch():
    _, _, _, v2 = _build_v2()
    tampered = deepcopy(v2)
    tampered["domain_context"]["context_hash"] = SHA_A

    with pytest.raises(ValueError, match="context_hash"):
        normalize_experiment_spec_v2(tampered)


def test_v2_rejects_contract_payload_hash_mismatch():
    _, _, _, v2 = _build_v2()
    tampered = deepcopy(v2)
    tampered["run_local_task_contract"]["payload_hash"] = SHA_A

    with pytest.raises(ValueError, match="payload_hash"):
        normalize_experiment_spec_v2(tampered)


def test_v2_rejects_hypothesis_rebinding():
    _, _, _, v2 = _build_v2()
    tampered = deepcopy(v2)
    tampered["hypothesis"] = "Different hypothesis"

    with pytest.raises(ValueError, match="hypothesis_hash"):
        normalize_experiment_spec_v2(tampered)


def test_v2_rejects_capability_rebinding_even_with_rehashed_contract():
    _, _, _, v2 = _build_v2()
    tampered = deepcopy(v2)
    contract = tampered["run_local_task_contract"]
    contract["capability_resolution_hash"] = SHA_B
    tampered["run_local_task_contract"] = _rehash_record(contract)

    with pytest.raises(ValueError, match="capability_resolution_hash"):
        normalize_experiment_spec_v2(tampered)


def test_contract_normalization_is_record_order_independent_and_preserves_sources():
    context = _build_context()
    sources = [
        _build_selected_source(
            source_id="source-b",
            evidence_class="public_benchmark",
            role="primary",
            payload_hash=SHA_B,
        ),
        _build_selected_source(
            source_id="source-a",
            evidence_class="observational_dataset",
            role="contextual",
            payload_hash=SHA_A,
        ),
    ]
    first = _build_contract(context=context, selected_sources=sources)
    second = _build_contract(context=context, selected_sources=list(reversed(sources)))

    assert first == second
    assert [
        source["evidence_class"] for source in first["selected_evidence_sources"]
    ] == ["observational_dataset", "public_benchmark"]
    assert [
        source["source_id"] for source in first["selected_evidence_sources"]
    ] == ["source-a", "source-b"]


def test_load_bearing_contract_change_changes_hash():
    first = _build_contract(task_descriptor="First descriptor")
    second = _build_contract(task_descriptor="Second descriptor")

    assert first["payload_hash"] != second["payload_hash"]


@pytest.mark.parametrize(
    ("status", "reason_codes", "primary"),
    [
        ("ready", [], None),
        ("blocked", [], None),
        ("unsupported", ["capability_unsupported"], "tc1_structure_interaction"),
    ],
)
def test_contract_rejects_invalid_status_capability_combinations(
    status,
    reason_codes,
    primary,
):
    with pytest.raises(ValueError):
        _build_contract(
            status=status,
            status_reason_codes=reason_codes,
            primary_capability_key=primary,
        )


@pytest.mark.parametrize(
    (
        "contract_status",
        "reason_codes",
        "primary",
        "capability_status",
        "valid",
    ),
    [
        ("ready", [], "tc_generic", "frozen", True),
        ("ready", [], "tc_generic", "resolved", False),
        ("ready", [], None, "frozen", False),
        ("blocked", ["missing_required_asset"], None, "unresolved", True),
        ("blocked", ["missing_required_asset"], "tc_generic", "candidate", True),
        ("blocked", ["missing_required_asset"], "tc_generic", "resolved", True),
        ("blocked", ["missing_required_asset"], "tc_generic", "frozen", True),
        ("blocked", ["missing_required_asset"], None, "unsupported", False),
        ("unsupported", ["capability_unsupported"], None, "unsupported", True),
        (
            "unsupported",
            ["unrepresentable_source_type"],
            None,
            "unsupported",
            False,
        ),
        (
            "unsupported",
            ["unrepresentable_validator_type"],
            "tc_generic",
            "frozen",
            True,
        ),
        (
            "unsupported",
            ["capability_unsupported"],
            "tc_generic",
            "frozen",
            False,
        ),
        (
            "unsupported",
            ["unrepresentable_source_type"],
            "tc_generic",
            "resolved",
            False,
        ),
    ],
)
def test_contract_capability_status_matrix_is_complete_and_cause_specific(
    contract_status,
    reason_codes,
    primary,
    capability_status,
    valid,
):
    call = lambda: experiment_spec_module._validate_contract_capability_status_matrix(
        contract_status=contract_status,
        status_reason_codes=reason_codes,
        contract_primary_capability_key=primary,
        capability_status=capability_status,
    )
    if valid:
        call()
    else:
        with pytest.raises(ValueError):
            call()


def test_contract_rejects_selected_evidence_outside_allowed_classes():
    with pytest.raises(ValueError, match="outside allowed_evidence_classes"):
        _build_contract(allowed_evidence_classes=["public_benchmark"])


def test_ready_contract_requires_nonempty_pre_run_evidence_and_target_shape():
    with pytest.raises(ValueError, match="selected evidence sources"):
        _build_contract(
            status="ready",
            status_reason_codes=[],
            primary_capability_key="tc_generic",
            selected_sources=[],
        )

    ready = _build_contract(
        status="ready",
        status_reason_codes=[],
        primary_capability_key="tc_generic",
    )
    no_targets = deepcopy(ready)
    no_targets["requested_validation_targets"] = []
    no_targets = _rehash_record(no_targets)
    with pytest.raises(ValueError, match="validation targets"):
        normalize_run_local_task_contract_v2(no_targets)


def test_blocked_contract_can_be_explicit_without_fake_assets():
    contract = _build_contract(
        selected_sources=[],
        status="blocked",
        status_reason_codes=["missing_required_asset"],
    )

    assert contract["status"] == "blocked"
    assert contract["selected_evidence_sources"] == []
    assert contract["primary_capability_key"] is None
    assert normalize_run_local_task_contract_v2(contract) == contract


def test_comparison_equivalent_projection_is_fully_derived():
    v1, _, _, v2 = _build_v2()
    comparison = build_experiment_spec_v2_comparison(v1, v2)

    assert comparison["comparison_status"] == "equivalent_projection"
    assert comparison["projection_equal"] is True
    assert comparison["difference_paths"] == []
    assert comparison["error_codes"] == []
    assert normalize_experiment_spec_v2_comparison(
        comparison,
        live_v1=v1,
        experiment_spec_v2=v2,
    ) == comparison


def test_comparison_projection_mismatch_records_paths_without_values():
    v1, _, _, v2 = _build_v2()
    changed_v2 = deepcopy(v2)
    changed_v2["user_goal"] = "Different V2 goal"
    comparison = build_experiment_spec_v2_comparison(v1, changed_v2)

    assert comparison["comparison_status"] == "projection_mismatch"
    assert comparison["projection_equal"] is False
    assert comparison["difference_paths"] == ["user_goal"]
    assert "Different V2 goal" not in repr(comparison)


def test_comparison_invalid_v2_has_explicit_nullable_shape_and_no_raw_v2_hash():
    v1 = _build_v1()
    invalid_v2 = {"schema_version": "experiment_spec_v2", "unknown": True}
    comparison = build_experiment_spec_v2_comparison(v1, invalid_v2)

    assert comparison["comparison_status"] == "invalid_v2"
    assert comparison["v2_hash"] is None
    assert comparison["projected_v1_hash"] is None
    assert comparison["projection_equal"] is None
    assert comparison["difference_paths"] == []
    assert comparison["error_codes"]
    assert normalize_experiment_spec_v2_comparison(
        comparison,
        live_v1=v1,
        experiment_spec_v2=invalid_v2,
    ) == comparison


def test_comparison_reader_rejects_tampered_derived_fields_and_hash():
    v1, _, _, v2 = _build_v2()
    comparison = build_experiment_spec_v2_comparison(v1, v2)
    tampered_derived = deepcopy(comparison)
    tampered_derived["projection_equal"] = False
    tampered_hash = deepcopy(comparison)
    tampered_hash["payload_hash"] = SHA_A

    for tampered in (tampered_derived, tampered_hash):
        with pytest.raises(ValueError):
            normalize_experiment_spec_v2_comparison(
                tampered,
                live_v1=v1,
                experiment_spec_v2=v2,
            )


def test_v2_builder_module_contains_no_holdout_or_domain_answer_table():
    source = inspect.getsource(experiment_spec_module)

    assert re.search(
        r"\b(?:BIO|CHEM|MAT|PHY|CLI|ENE|MATH|ROB|ENG|MED|NEU|AST|GEO|OCN|AGR)-0[1-3]\b",
        source,
    ) is None
    assert "CAPABILITY_CONFIG" not in source
    assert "domain_to_capability" not in source
