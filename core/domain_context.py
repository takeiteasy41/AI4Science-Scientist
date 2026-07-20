"""Versioned domain-context contracts for the AI4S framework migration.

This module owns schema normalization, transition guards, and canonical hashes.
It deliberately does not own routing catalogs or scientific policy.
"""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from typing import Any

from core.settings import (
    AI4S_FRAMEWORK_CONTRACT_MODES,
    normalize_ai4s_framework_contract_mode,
)


DOMAIN_CONTEXT_V2_SCHEMA_VERSION = "domain_context_v2"
CAPABILITY_RESOLUTION_SCHEMA_VERSION = "capability_resolution_v1"
FRAMEWORK_MIGRATION_SHADOW_SCHEMA_VERSION = "ai4s_framework_migration_shadow_v1"

LEGACY_DOMAIN_CONTEXT_VERSION = "legacy_domain_context_v1"

CONTRACT_MODES = AI4S_FRAMEWORK_CONTRACT_MODES
ROUTING_RESOLUTION_STATUSES = frozenset({"resolved", "ambiguous", "unknown"})
LEGACY_MAPPING_STATUSES = frozenset({"resolved", "ambiguous", "unknown"})
STAGE_SNAPSHOT_KEYS = ("retrieval", "hypothesis", "experiment", "paper")

_DOMAIN_CONTEXT_KEYS = frozenset(
    {
        "schema_version",
        "activation_state",
        "routing_identity",
        "capability_resolution",
        "stage_snapshots",
        "host_validation_projection",
        "legacy_projection",
    }
)
_ROUTING_IDENTITY_KEYS = frozenset(
    {
        "domain_key",
        "secondary_domain_keys",
        "task_descriptor",
        "resolution",
        "identity_hash",
    }
)
_ROUTING_RESOLUTION_KEYS = frozenset(
    {"status", "source", "legacy_input", "reason"}
)
_CAPABILITY_RESOLUTION_KEYS = frozenset(
    {
        "status",
        "primary_capability_key",
        "auxiliary_capability_keys",
        "source_refs",
        "version",
        "payload_hash",
    }
)
_LEGACY_PROJECTION_KEYS = frozenset(
    {"domain_key", "mapped_domain_key", "mapping_status", "reason"}
)
_MIGRATION_SHADOW_KEYS = frozenset(
    {"schema_version", "contract_record", "domain_context_v2", "payload_hash"}
)
_CONTRACT_RECORD_KEYS = frozenset(
    {
        "contract_mode",
        "domain_context_version",
        "compatibility_fingerprint",
    }
)


class DomainContextValidationError(ValueError):
    """Raised when a domain-context migration contract is invalid."""


def _clean_text(value: Any, default: str = "") -> str:
    text = str(value or "").strip()
    return text or default


def _normalize_contract_mode(value: Any, *, path: str) -> str:
    try:
        return normalize_ai4s_framework_contract_mode(value)
    except ValueError as exc:
        raise DomainContextValidationError(f"{path}: {exc}") from exc


def _require_exact_keys(value: dict[str, Any], expected: frozenset[str], path: str) -> None:
    actual = set(value)
    missing = sorted(expected - actual)
    unknown = sorted(actual - expected)
    if missing or unknown:
        details: list[str] = []
        if missing:
            details.append("missing=" + ",".join(missing))
        if unknown:
            details.append("unknown=" + ",".join(unknown))
        raise DomainContextValidationError(f"{path}: invalid keys ({'; '.join(details)})")


def _canonical_json(payload: Any) -> str:
    try:
        return json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise DomainContextValidationError(
            f"payload is not canonically serializable: {exc}"
        ) from exc


def canonical_domain_context_hash(payload: Any) -> str:
    serialized = _canonical_json(payload)
    return "sha256:" + hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _normalize_string_list(value: Any, *, path: str) -> list[str]:
    if not isinstance(value, (list, tuple)):
        raise DomainContextValidationError(f"{path}: expected list")
    normalized = sorted(
        {
            _clean_text(item)
            for item in value
            if isinstance(item, str) and _clean_text(item)
        }
    )
    if len(normalized) != len(value):
        raise DomainContextValidationError(
            f"{path}: values must be unique non-empty strings"
        )
    return normalized


def is_usable_legacy_domain_context(value: Any) -> bool:
    # A0 must preserve historical live context bytes. Older checkpoints may
    # contain only a subset of today's fields, so completeness is a consumer
    # concern rather than a reason to replace frozen legacy metadata.
    return isinstance(value, dict) and bool(value) and "_raw" not in value


def build_routing_identity(
    *,
    domain_key: str,
    task_descriptor: str,
    secondary_domain_keys: list[str] | tuple[str, ...] | None = None,
    resolution: dict[str, Any] | None = None,
) -> dict[str, Any]:
    normalized_domain_key = _clean_text(domain_key, "unknown")
    normalized_secondary = _normalize_string_list(
        list(secondary_domain_keys or []),
        path="routing_identity.secondary_domain_keys",
    )
    normalized_secondary = [
        item for item in normalized_secondary if item != normalized_domain_key
    ]

    raw_resolution = resolution if isinstance(resolution, dict) else {}
    status = _clean_text(raw_resolution.get("status"), "unknown").lower()
    if status not in ROUTING_RESOLUTION_STATUSES:
        status = "unknown"
    normalized_resolution = {
        "status": status,
        "source": _clean_text(raw_resolution.get("source"), "legacy_reader"),
        "legacy_input": _clean_text(raw_resolution.get("legacy_input")),
        "reason": _clean_text(raw_resolution.get("reason"), "insufficient_evidence"),
    }
    identity = {
        "domain_key": normalized_domain_key,
        "secondary_domain_keys": normalized_secondary,
        "task_descriptor": _clean_text(task_descriptor),
        "resolution": normalized_resolution,
    }
    identity["identity_hash"] = canonical_domain_context_hash(identity)
    return identity


def _normalize_routing_identity(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise DomainContextValidationError("routing_identity: expected object")
    _require_exact_keys(value, _ROUTING_IDENTITY_KEYS, "routing_identity")
    resolution = value.get("resolution")
    if not isinstance(resolution, dict):
        raise DomainContextValidationError("routing_identity.resolution: expected object")
    _require_exact_keys(
        resolution,
        _ROUTING_RESOLUTION_KEYS,
        "routing_identity.resolution",
    )
    normalized = build_routing_identity(
        domain_key=_clean_text(value.get("domain_key"), "unknown"),
        task_descriptor=_clean_text(value.get("task_descriptor")),
        secondary_domain_keys=_normalize_string_list(
            value.get("secondary_domain_keys"),
            path="routing_identity.secondary_domain_keys",
        ),
        resolution=resolution,
    )
    if _clean_text(value.get("identity_hash")) != normalized["identity_hash"]:
        raise DomainContextValidationError("routing_identity.identity_hash: mismatch")
    return normalized


def _build_unresolved_capability_resolution() -> dict[str, Any]:
    payload = {
        "status": "unresolved",
        "primary_capability_key": None,
        "auxiliary_capability_keys": [],
        "source_refs": [],
        "version": CAPABILITY_RESOLUTION_SCHEMA_VERSION,
    }
    payload["payload_hash"] = canonical_domain_context_hash(payload)
    return payload


def _normalize_unresolved_capability_resolution(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise DomainContextValidationError("capability_resolution: expected object")
    _require_exact_keys(
        value,
        _CAPABILITY_RESOLUTION_KEYS,
        "capability_resolution",
    )
    expected = _build_unresolved_capability_resolution()
    if value != expected:
        raise DomainContextValidationError(
            "capability_resolution: A0 only permits the canonical unresolved record"
        )
    return expected


def _normalize_legacy_projection(value: Any) -> dict[str, str]:
    if not isinstance(value, dict):
        raise DomainContextValidationError("legacy_projection: expected object")
    _require_exact_keys(value, _LEGACY_PROJECTION_KEYS, "legacy_projection")
    mapping_status = _clean_text(value.get("mapping_status"), "unknown").lower()
    if mapping_status not in LEGACY_MAPPING_STATUSES:
        raise DomainContextValidationError(
            "legacy_projection.mapping_status: unsupported value"
        )
    normalized = {
        "domain_key": _clean_text(value.get("domain_key"), "unknown"),
        "mapped_domain_key": _clean_text(value.get("mapped_domain_key"), "unknown"),
        "mapping_status": mapping_status,
        "reason": _clean_text(value.get("reason"), "insufficient_evidence"),
    }
    if mapping_status == "resolved" and normalized["mapped_domain_key"] == "unknown":
        raise DomainContextValidationError(
            "legacy_projection: resolved mapping requires a concrete mapped domain"
        )
    if mapping_status in {"ambiguous", "unknown"} and normalized[
        "mapped_domain_key"
    ] != "unknown":
        raise DomainContextValidationError(
            "legacy_projection: unresolved mapping must map to unknown"
        )
    return normalized


def _assert_legacy_reader_projection_consistency(
    routing_identity: dict[str, Any],
    legacy_projection: dict[str, str],
) -> None:
    """Keep the A0 legacy-reader shadow internally single-valued.

    Later fresh-run routing may legitimately compare a new routing result with a
    legacy mirror. A0 has no such writer: when the source is ``legacy_reader``,
    both records describe the same mapping and therefore must agree exactly.
    """

    resolution = routing_identity["resolution"]
    if resolution["source"] != "legacy_reader":
        return
    expected = {
        "domain_key": routing_identity["domain_key"],
        "legacy_input": resolution["legacy_input"],
        "status": resolution["status"],
        "reason": resolution["reason"],
    }
    actual = {
        "domain_key": legacy_projection["mapped_domain_key"],
        "legacy_input": legacy_projection["domain_key"],
        "status": legacy_projection["mapping_status"],
        "reason": legacy_projection["reason"],
    }
    if actual != expected:
        raise DomainContextValidationError(
            "legacy reader routing identity and legacy projection disagree"
        )


def build_unresolved_domain_context_v2(
    *,
    routing_identity: dict[str, Any],
    legacy_projection: dict[str, Any],
    activation_state: str = "shadow",
) -> dict[str, Any]:
    normalized_activation_state = _normalize_contract_mode(
        activation_state,
        path="activation_state",
    )
    normalized_routing_identity = _normalize_routing_identity(routing_identity)
    normalized_legacy_projection = _normalize_legacy_projection(legacy_projection)
    _assert_legacy_reader_projection_consistency(
        normalized_routing_identity,
        normalized_legacy_projection,
    )
    return {
        "schema_version": DOMAIN_CONTEXT_V2_SCHEMA_VERSION,
        "activation_state": normalized_activation_state,
        "routing_identity": normalized_routing_identity,
        "capability_resolution": _build_unresolved_capability_resolution(),
        "stage_snapshots": {key: None for key in STAGE_SNAPSHOT_KEYS},
        "host_validation_projection": None,
        "legacy_projection": normalized_legacy_projection,
    }


def normalize_domain_context_v2(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise DomainContextValidationError("domain_context_v2: expected object")
    _require_exact_keys(value, _DOMAIN_CONTEXT_KEYS, "domain_context_v2")
    if _clean_text(value.get("schema_version")) != DOMAIN_CONTEXT_V2_SCHEMA_VERSION:
        raise DomainContextValidationError("domain_context_v2.schema_version: mismatch")

    activation_state = _normalize_contract_mode(
        value.get("activation_state"),
        path="domain_context_v2.activation_state",
    )

    stage_snapshots = value.get("stage_snapshots")
    if not isinstance(stage_snapshots, dict):
        raise DomainContextValidationError("stage_snapshots: expected object")
    if set(stage_snapshots) != set(STAGE_SNAPSHOT_KEYS):
        raise DomainContextValidationError("stage_snapshots: invalid keys")
    if any(stage_snapshots[key] is not None for key in STAGE_SNAPSHOT_KEYS):
        raise DomainContextValidationError(
            "stage_snapshots: A0 does not permit stage-owned snapshot writes"
        )
    if value.get("host_validation_projection") is not None:
        raise DomainContextValidationError(
            "host_validation_projection: A0 does not permit host projection writes"
        )

    normalized = build_unresolved_domain_context_v2(
        routing_identity=_normalize_routing_identity(value.get("routing_identity")),
        legacy_projection=_normalize_legacy_projection(value.get("legacy_projection")),
        activation_state=activation_state,
    )
    _normalize_unresolved_capability_resolution(value.get("capability_resolution"))
    return deepcopy(normalized)


def validate_domain_context_v2(
    value: Any,
) -> tuple[bool, dict[str, Any], list[str]]:
    try:
        return True, normalize_domain_context_v2(value), []
    except DomainContextValidationError as exc:
        return False, {}, [str(exc)]


def transition_capability_resolution(
    context: dict[str, Any],
    *,
    next_resolution: dict[str, Any],
) -> dict[str, Any]:
    normalized = normalize_domain_context_v2(context)
    if next_resolution == normalized["capability_resolution"]:
        return normalized
    raise DomainContextValidationError(
        "capability resolution transitions are disabled until the approved A2 batch"
    )


def write_stage_snapshot(
    context: dict[str, Any],
    *,
    stage_key: str,
    snapshot: dict[str, Any],
) -> dict[str, Any]:
    normalize_domain_context_v2(context)
    raise DomainContextValidationError(
        f"stage snapshot writes are disabled in A0: {stage_key!r}"
    )


def assert_domain_context_contract_compatibility(
    contract_mode: str,
    *,
    domain_context_version: str | None = None,
) -> dict[str, str]:
    """Validate only the contract facts owned by the A0 context module.

    Experiment, evidence, and paper versions remain owned by their existing
    modules. A cross-contract startup check can be added only when those owners
    expose canonical versions in their approved batches.
    """

    mode = _normalize_contract_mode(contract_mode, path="contract_mode")
    if mode == "active":
        raise DomainContextValidationError(
            "active contract mode is not available before Gate C1"
        )

    expected_domain_context_version = (
        DOMAIN_CONTEXT_V2_SCHEMA_VERSION
        if mode == "shadow"
        else LEGACY_DOMAIN_CONTEXT_VERSION
    )
    actual_domain_context_version = _clean_text(
        domain_context_version,
        expected_domain_context_version,
    )
    if actual_domain_context_version != expected_domain_context_version:
        raise DomainContextValidationError(
            "domain context version does not match "
            f"contract mode {mode!r}: {actual_domain_context_version!r}"
        )

    record = {
        "contract_mode": mode,
        "domain_context_version": actual_domain_context_version,
    }
    record["compatibility_fingerprint"] = canonical_domain_context_hash(record)
    return record


def build_framework_migration_shadow(
    domain_context_v2: dict[str, Any],
    *,
    contract_mode: str,
) -> dict[str, Any]:
    normalized_context = normalize_domain_context_v2(domain_context_v2)
    contract_record = assert_domain_context_contract_compatibility(
        contract_mode,
        domain_context_version=normalized_context["schema_version"],
    )
    if normalized_context["activation_state"] != contract_record["contract_mode"]:
        raise DomainContextValidationError(
            "domain context activation state does not match the frozen contract mode"
        )
    shadow = {
        "schema_version": FRAMEWORK_MIGRATION_SHADOW_SCHEMA_VERSION,
        "contract_record": contract_record,
        "domain_context_v2": normalized_context,
    }
    shadow["payload_hash"] = canonical_domain_context_hash(shadow)
    return shadow


def normalize_framework_migration_shadow(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise DomainContextValidationError("migration_shadow: expected object")
    _require_exact_keys(value, _MIGRATION_SHADOW_KEYS, "migration_shadow")
    if _clean_text(value.get("schema_version")) != FRAMEWORK_MIGRATION_SHADOW_SCHEMA_VERSION:
        raise DomainContextValidationError("migration_shadow.schema_version: mismatch")

    contract_record = value.get("contract_record")
    if not isinstance(contract_record, dict):
        raise DomainContextValidationError("migration_shadow.contract_record: expected object")
    _require_exact_keys(
        contract_record,
        _CONTRACT_RECORD_KEYS,
        "migration_shadow.contract_record",
    )
    normalized_context = normalize_domain_context_v2(value.get("domain_context_v2"))
    normalized_contract_record = assert_domain_context_contract_compatibility(
        _clean_text(contract_record.get("contract_mode")),
        domain_context_version=_clean_text(
            contract_record.get("domain_context_version")
        ),
    )
    if contract_record != normalized_contract_record:
        raise DomainContextValidationError(
            "migration_shadow.contract_record: fingerprint mismatch"
        )
    if normalized_context["activation_state"] != normalized_contract_record["contract_mode"]:
        raise DomainContextValidationError(
            "migration_shadow: context mode does not match contract record"
        )

    normalized = {
        "schema_version": FRAMEWORK_MIGRATION_SHADOW_SCHEMA_VERSION,
        "contract_record": normalized_contract_record,
        "domain_context_v2": normalized_context,
    }
    normalized["payload_hash"] = canonical_domain_context_hash(normalized)
    if _clean_text(value.get("payload_hash")) != normalized["payload_hash"]:
        raise DomainContextValidationError("migration_shadow.payload_hash: mismatch")
    return deepcopy(normalized)


def validate_framework_migration_shadow(
    value: Any,
) -> tuple[bool, dict[str, Any], list[str]]:
    try:
        return True, normalize_framework_migration_shadow(value), []
    except DomainContextValidationError as exc:
        return False, {}, [str(exc)]


__all__ = [
    "CAPABILITY_RESOLUTION_SCHEMA_VERSION",
    "CONTRACT_MODES",
    "DOMAIN_CONTEXT_V2_SCHEMA_VERSION",
    "DomainContextValidationError",
    "assert_domain_context_contract_compatibility",
    "build_framework_migration_shadow",
    "build_routing_identity",
    "build_unresolved_domain_context_v2",
    "canonical_domain_context_hash",
    "is_usable_legacy_domain_context",
    "normalize_domain_context_v2",
    "normalize_framework_migration_shadow",
    "transition_capability_resolution",
    "validate_domain_context_v2",
    "validate_framework_migration_shadow",
    "write_stage_snapshot",
]
