from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from pathlib import Path
from typing import Any

from core.multimodal_writeup.venue_config import get_writeup_venue_config
from core.settings import PaperConfig

from .contracts import (
    PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION,
    PAPER_STAGE_V2_IMPL,
    PAPER_STAGE_V2_PAPER_STAGE_POLICY_SCHEMA_VERSION,
    PAPER_STAGE_V2_REFERENCE_EXEMPLAR_PROFILE_SCHEMA_VERSION,
    PAPER_STAGE_V2_SUBMISSION_READINESS_CONTRACT_SCHEMA_VERSION,
    PAPER_STAGE_V2_VENUE_PROFILE_SCHEMA_VERSION,
)


_GOVERNANCE_SUBFLOW_ID = "governance_freeze_input_contract_bootstrap"
_GOVERNANCE_DISPLAY_NAME = "governance freeze / input contract bootstrap"
_DEFAULT_REQUIRED_SECTIONS = [
    "abstract",
    "introduction",
    "related_work",
    "methodology",
    "experiments",
    "conclusion",
    "limitations",
    "references",
]
_DEFAULT_HARD_GATE_RULES = [
    {
        "rule_id": "main_text_exact_page_budget",
        "description": "The six main-text sections must land at the configured page target.",
        "waivable": False,
    },
    {
        "rule_id": "limitations_section_required",
        "description": "A dedicated Limitations section must appear before References.",
        "waivable": False,
    },
    {
        "rule_id": "placeholder_citations_forbidden",
        "description": "Placeholder citations are forbidden in the canonical submission path.",
        "waivable": False,
    },
    {
        "rule_id": "body_citations_resolvable",
        "description": "Body citations must resolve to real-paper metadata.",
        "waivable": False,
    },
    {
        "rule_id": "main_text_core_result_artifact_required",
        "description": "At least one main-text core result figure or table must exist.",
        "waivable": False,
    },
    {
        "rule_id": "methodology_figure_required",
        "description": "Prefer at least one main-text methodology figure.",
        "waivable": True,
    },
    {
        "rule_id": "appendix_artifact_required",
        "description": "Prefer at least one appendix figure or table.",
        "waivable": True,
    },
    {
        "rule_id": "body_distinct_citation_count_minimum",
        "description": "Prefer at least 15 distinct real papers cited in the six-section body text.",
        "waivable": True,
    },
]
_DEFAULT_WAIVABLE_RULE_IDS = [
    "methodology_figure_required",
    "appendix_artifact_required",
    "body_distinct_citation_count_minimum",
]
_DEFAULT_ROUND_BUDGETS = {
    "content_review_patch_loop_max_rounds": 2,
    "page_budget_adjustment_loop_max_rounds": 2,
    "light_content_review_after_page_budget_max_rounds": 1,
    "review_blocked_patch_loop_max_rounds": 2,
}
_DEFAULT_CORE_ARTIFACT_LABELS = {
    "required_main_text_artifact_classes": [
        "core_result_figure_or_table",
    ],
    "preferred_main_text_artifact_classes": [
        "methodology_figure",
    ],
    "preferred_appendix_artifact_classes": [
        "appendix_figure_or_table",
    ],
}
_DEFAULT_REFERENCE_EXTENSIONS = {".pdf", ".md", ".txt", ".bib"}
_GOVERNANCE_INPUT_SPECS = (
    (
        "submission_readiness_contract",
        "submission_readiness_contract_path",
        PAPER_STAGE_V2_SUBMISSION_READINESS_CONTRACT_SCHEMA_VERSION,
    ),
    (
        "reference_exemplar_profile",
        "reference_exemplar_profile_path",
        PAPER_STAGE_V2_REFERENCE_EXEMPLAR_PROFILE_SCHEMA_VERSION,
    ),
    (
        "paper_stage_policy",
        "paper_stage_policy_path",
        PAPER_STAGE_V2_PAPER_STAGE_POLICY_SCHEMA_VERSION,
    ),
    (
        "venue_profile",
        "venue_profile_path",
        PAPER_STAGE_V2_VENUE_PROFILE_SCHEMA_VERSION,
    ),
)
_GOVERNANCE_OUTPUT_SPECS = (
    (
        "submission_readiness_contract_json",
        "submission_readiness_contract_path",
    ),
    (
        "reference_exemplar_profile_json",
        "reference_exemplar_profile_path",
    ),
    (
        "paper_stage_policy_json",
        "paper_stage_policy_path",
    ),
    (
        "venue_profile_json",
        "venue_profile_path",
    ),
)


def _clean_str(value: Any, default: str = "") -> str:
    text = str(value or default).strip()
    return text or default


def _as_dict(value: Any) -> dict[str, Any]:
    return deepcopy(value) if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return deepcopy(value) if isinstance(value, list) else []


def _as_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"true", "1", "yes", "y"}:
            return True
        if lowered in {"false", "0", "no", "n"}:
            return False
    return bool(default)


def _read_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _sha256_payload(payload: Any) -> str:
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


def _relative_path_text(path: Path, *, root: Path) -> str:
    try:
        return str(path.resolve().relative_to(root.resolve())).replace("\\", "/")
    except Exception:
        return str(path.resolve()).replace("\\", "/")


def _discover_reference_exemplars(repo_root: Path) -> tuple[Path, list[dict[str, str]]]:
    references_root = repo_root / "references"
    if not references_root.exists() or not references_root.is_dir():
        return references_root, []

    active_reference_roots = [
        path
        for path in sorted(references_root.iterdir())
        if path.is_dir() and path.name.lower().startswith("aaai")
    ]
    exemplar_rows: list[dict[str, str]] = []
    for reference_root in active_reference_roots:
        for candidate in sorted(reference_root.rglob("*")):
            if not candidate.is_file():
                continue
            if candidate.suffix.lower() not in _DEFAULT_REFERENCE_EXTENSIONS:
                continue
            exemplar_rows.append(
                {
                    "relative_path": _relative_path_text(candidate, root=repo_root),
                    "file_name": candidate.name,
                    "extension": candidate.suffix.lower(),
                }
            )
    return references_root, exemplar_rows


def _venue_profile_payload(*, venue_slug: str) -> dict[str, Any]:
    venue_config = dict(get_writeup_venue_config(venue_slug))
    template_dir = Path(str(venue_config.get("template_dir", "") or "")).resolve()
    return {
        "schema_version": PAPER_STAGE_V2_VENUE_PROFILE_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "slug": _clean_str(venue_config.get("slug", venue_slug), default=venue_slug),
        "display_name": _clean_str(venue_config.get("display_name", venue_slug)),
        "template_dir": str(template_dir),
        "default_page_limit": int(venue_config.get("default_page_limit", 0) or 0),
        "citation_style": _clean_str(venue_config.get("citation_style", "")),
        "main_text_limit_guidance": _clean_str(
            venue_config.get("main_text_limit_guidance", "")
        ),
        "citation_guidance": _clean_str(venue_config.get("citation_guidance", "")),
        "template_scaffolding_guidance": _clean_str(
            venue_config.get("template_scaffolding_guidance", "")
        ),
        "limitations_drafting_guidance": _clean_str(
            venue_config.get("limitations_drafting_guidance", "")
        ),
        "page_limit_reflection_guidance": _clean_str(
            venue_config.get("page_limit_reflection_guidance", "")
        ),
        "compile_backend": _clean_str(PaperConfig.STAGE_V2_COMPILE_BACKEND),
        "compile_require_tex": bool(PaperConfig.STAGE_V2_COMPILE_REQUIRE_TEX),
        "main_text_page_policy": _clean_str(
            PaperConfig.MULTIMODAL_MAIN_TEXT_PAGE_POLICY
        ),
        "main_text_page_target": int(PaperConfig.MULTIMODAL_MAIN_TEXT_PAGE_TARGET),
    }


def _paper_stage_policy_payload(
    *,
    request_payload: dict[str, Any],
    paths: dict[str, Path],
) -> dict[str, Any]:
    final_objective_summary = _as_dict(
        request_payload.get("final_objective_summary", {})
    )
    policy_overrides, policy_source = _resolve_explicit_governance_policy_source(
        request_payload=request_payload
    )

    round_budgets = _as_dict(policy_overrides.get("round_budgets", {}))

    allowed_rule_ids = [
        _clean_str(item)
        for item in _as_list(
            _as_dict(policy_overrides.get("waive_policy", {})).get(
                "allowed_rule_ids",
                [],
            )
        )
        if _clean_str(item)
    ]

    core_artifact_labels = _as_dict(policy_overrides.get("core_artifact_labels", {}))

    return {
        "schema_version": PAPER_STAGE_V2_PAPER_STAGE_POLICY_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "policy_source": policy_source,
        "final_objective_status": _clean_str(
            final_objective_summary.get("final_objective_status", ""),
            default="unknown",
        ),
        "recommended_next_action": _clean_str(
            final_objective_summary.get("recommended_next_action", ""),
            default="review_governance_inputs",
        ),
        "round_budgets": round_budgets,
        "waive_policy": {
            "default_mode": "explicit_allow_list",
            "allowed_rule_ids": allowed_rule_ids,
        },
        "core_artifact_labels": core_artifact_labels,
        "core_field_sources": {
            "round_budgets": policy_source if round_budgets else "",
            "waive_policy_allowed_rule_ids": policy_source if allowed_rule_ids else "",
            "core_artifact_labels": policy_source if core_artifact_labels else "",
        },
        "trace_artifacts": {
            "stage_request_path": str(paths["request_path"]),
            "stage_input_snapshot_path": str(paths["input_snapshot_path"]),
            "stage_input_summary_path": str(paths["input_summary_path"]),
            "final_closure_path": str(paths["final_closure_path"]),
            "experiment_materials_handoff_path": str(
                paths["experiment_materials_handoff_path"]
            ),
        },
    }


def _resolve_explicit_governance_policy_source(
    *,
    request_payload: dict[str, Any],
) -> tuple[dict[str, Any], str]:
    domain_metadata = _as_dict(request_payload.get("domain_metadata", {}))
    request_policy = _as_dict(domain_metadata.get("paper_stage_policy", {}))
    if request_policy:
        return request_policy, "domain_metadata.paper_stage_policy"

    config_policy = getattr(PaperConfig, "STAGE_V2_GOVERNANCE_POLICY", {})
    if isinstance(config_policy, dict) and config_policy:
        return deepcopy(config_policy), "paper.stage_v2_governance_policy"

    return {}, ""


def _submission_readiness_contract_payload(
    *,
    request_payload: dict[str, Any],
    venue_profile: dict[str, Any],
    paper_stage_policy: dict[str, Any],
) -> dict[str, Any]:
    allowed_rule_ids = [
        _clean_str(item)
        for item in _as_list(
            _as_dict(paper_stage_policy.get("waive_policy", {})).get(
                "allowed_rule_ids",
                [],
            )
        )
        if _clean_str(item)
    ]
    return {
        "schema_version": (
            PAPER_STAGE_V2_SUBMISSION_READINESS_CONTRACT_SCHEMA_VERSION
        ),
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "single_source_of_truth": True,
        "experiment_id": _clean_str(request_payload.get("experiment_id", "")),
        "venue_id": _clean_str(venue_profile.get("slug", "")),
        "compile_backend": _clean_str(venue_profile.get("compile_backend", "")),
        "compile_require_tex": _as_bool(
            venue_profile.get("compile_require_tex", False)
        ),
        "main_text_page_policy": _clean_str(
            venue_profile.get("main_text_page_policy", "")
        ),
        "main_text_page_target": int(
            venue_profile.get("main_text_page_target", 0) or 0
        ),
        "required_sections": list(_DEFAULT_REQUIRED_SECTIONS),
        "hard_gate_rules": deepcopy(_DEFAULT_HARD_GATE_RULES),
        "waivable_rule_ids": allowed_rule_ids,
        "core_artifact_minimums": {
            "main_text_core_result_figure_or_table_required": True,
            "methodology_figure_required": True,
            "appendix_figure_or_table_required": True,
            "body_distinct_citation_count_minimum": 15,
        },
        "citation_rules": {
            "placeholder_citations_forbidden": True,
            "body_citations_must_resolve": True,
            "body_distinct_citation_count_minimum": 15,
        },
    }


def _reference_exemplar_profile_payload(*, repo_root: Path) -> dict[str, Any]:
    references_root, selected_exemplars = _discover_reference_exemplars(repo_root)
    return {
        "schema_version": (
            PAPER_STAGE_V2_REFERENCE_EXEMPLAR_PROFILE_SCHEMA_VERSION
        ),
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "profile_mode": "style_only_local_references",
        "style_only": True,
        "citation_candidate_source": "separate",
        "reference_root": str(references_root.resolve()),
        "selected_exemplars": selected_exemplars,
        "selected_exemplar_count": len(selected_exemplars),
    }


def build_governance_summary_payload(
    *,
    submission_readiness_contract: dict[str, Any],
    reference_exemplar_profile: dict[str, Any],
    paper_stage_policy: dict[str, Any],
    venue_profile: dict[str, Any],
) -> dict[str, Any]:
    return {
        "venue_id": _clean_str(submission_readiness_contract.get("venue_id", "")),
        "venue_display_name": _clean_str(venue_profile.get("display_name", "")),
        "page_limit": int(venue_profile.get("default_page_limit", 0) or 0),
        "compile_backend": _clean_str(
            submission_readiness_contract.get("compile_backend", "")
        ),
        "compile_require_tex": bool(
            submission_readiness_contract.get("compile_require_tex", False)
        ),
        "main_text_page_policy": _clean_str(
            submission_readiness_contract.get("main_text_page_policy", "")
        ),
        "main_text_page_target": int(
            submission_readiness_contract.get("main_text_page_target", 0) or 0
        ),
        "required_sections": [
            _clean_str(item)
            for item in _as_list(submission_readiness_contract.get("required_sections", []))
            if _clean_str(item)
        ],
        "waivable_rule_ids": [
            _clean_str(item)
            for item in _as_list(submission_readiness_contract.get("waivable_rule_ids", []))
            if _clean_str(item)
        ],
        "core_artifact_minimums": _as_dict(
            submission_readiness_contract.get("core_artifact_minimums", {})
        ),
        "core_artifact_labels": _as_dict(
            paper_stage_policy.get("core_artifact_labels", {})
        ),
        "reference_profile_mode": _clean_str(
            reference_exemplar_profile.get("profile_mode", "")
        ),
        "reference_style_only": bool(reference_exemplar_profile.get("style_only", False)),
        "reference_exemplar_count": int(
            reference_exemplar_profile.get("selected_exemplar_count", 0) or 0
        ),
    }


def governance_input_paths(
    *,
    path_refs: dict[str, Any],
) -> dict[str, str]:
    normalized: dict[str, str] = {}
    for _, path_key, _ in _GOVERNANCE_INPUT_SPECS:
        path_text = _clean_str(path_refs.get(path_key, ""))
        normalized[path_key] = str(Path(path_text).resolve()) if path_text else ""
    return normalized


def load_and_validate_governance_inputs(
    *,
    path_refs: dict[str, Any],
    error_prefix: str,
) -> dict[str, Any]:
    payloads: dict[str, Any] = {}
    normalized_paths = governance_input_paths(path_refs=path_refs)
    for label, path_key, expected_schema_version in _GOVERNANCE_INPUT_SPECS:
        path_text = normalized_paths.get(path_key, "")
        if not path_text:
            raise RuntimeError(f"{error_prefix}_missing_or_invalid_input:{label}")
        payload = _read_json(Path(path_text))
        if not payload:
            raise RuntimeError(f"{error_prefix}_missing_or_invalid_input:{label}")
        if _clean_str(payload.get("schema_version", "")) != expected_schema_version:
            raise RuntimeError(
                f"{error_prefix}_schema_mismatch:{label}:{_clean_str(payload.get('schema_version', '')) or 'missing'}"
            )
        payloads[label] = payload
    validate_governance_freeze_payloads(payloads)
    payloads["governance_input_paths"] = normalized_paths
    payloads["governance_summary"] = build_governance_summary_payload(
        submission_readiness_contract=payloads["submission_readiness_contract"],
        reference_exemplar_profile=payloads["reference_exemplar_profile"],
        paper_stage_policy=payloads["paper_stage_policy"],
        venue_profile=payloads["venue_profile"],
    )
    return payloads


def load_and_validate_governance_bundle(
    *,
    paths: dict[str, Path],
    bundle_path: Path,
    missing_error_prefix: str,
    invalid_error_prefix: str,
) -> dict[str, Any]:
    payload = _read_json(bundle_path)
    if not payload:
        raise RuntimeError(f"{missing_error_prefix}:governance_bundle_json")
    if _clean_str(payload.get("schema_version", "")) != PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION:
        raise RuntimeError(f"{invalid_error_prefix}:schema_version")
    if _clean_str(payload.get("subflow_id", "")) != _GOVERNANCE_SUBFLOW_ID:
        raise RuntimeError(f"{invalid_error_prefix}:subflow_id")
    expected_outputs = {
        bundle_key: str(paths[path_key])
        for bundle_key, path_key in _GOVERNANCE_OUTPUT_SPECS
    }
    actual_outputs = _as_dict(payload.get("materialized_outputs", {}))
    if actual_outputs != expected_outputs:
        raise RuntimeError(f"{invalid_error_prefix}:materialized_outputs")
    expected_sha256 = {
        bundle_key: _sha256_payload(_read_json(Path(paths[path_key])))
        for bundle_key, path_key in _GOVERNANCE_OUTPUT_SPECS
    }
    actual_sha256 = _as_dict(payload.get("frozen_output_sha256", {}))
    for bundle_key, expected_sha in expected_sha256.items():
        if _clean_str(actual_sha256.get(bundle_key, "")) != expected_sha:
            raise RuntimeError(f"{invalid_error_prefix}_output_sha_mismatch:{bundle_key}")
    return payload


def assert_governance_input_paths_match(
    *,
    expected: dict[str, Any],
    actual: Any,
    error_code: str,
) -> None:
    expected_paths = governance_input_paths(path_refs=expected)
    actual_paths = governance_input_paths(path_refs=actual if isinstance(actual, dict) else {})
    if actual_paths != expected_paths:
        raise RuntimeError(error_code)


def assert_governance_summary_match(
    *,
    expected: dict[str, Any],
    actual: Any,
    error_code: str,
) -> None:
    actual_summary = deepcopy(actual) if isinstance(actual, dict) else {}
    if actual_summary != expected:
        raise RuntimeError(error_code)


def _build_bundle_payload(
    *,
    paths: dict[str, Path],
    input_snapshot_payload: dict[str, Any],
    input_summary_payload: dict[str, Any],
    output_payloads: dict[str, dict[str, Any]],
    output_files: list[str],
) -> dict[str, Any]:
    materialized_outputs = {
        bundle_key: str(paths[path_key])
        for bundle_key, path_key in _GOVERNANCE_OUTPUT_SPECS
    }
    return {
        "schema_version": PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "subflow_id": _GOVERNANCE_SUBFLOW_ID,
        "display_name": _GOVERNANCE_DISPLAY_NAME,
        "bundle_path": str(paths["governance_bundle_path"]),
        "status_file": str(paths["subflows_path"]),
        "implemented": True,
        "input_dependencies": [
            "stage_request.json",
            "stage_input_snapshot.json",
            "stage_input_summary.json",
            "final_closure.json",
            "experiment_materials_handoff.json",
        ],
        "expected_outputs": [
            "submission_readiness_contract.json",
            "reference_exemplar_profile.json",
            "paper_stage_policy.json",
            "venue_profile.json",
        ],
        "input_hashes": dict(_as_dict(input_snapshot_payload.get("hashes", {}))),
        "input_presence": dict(_as_dict(input_snapshot_payload.get("presence", {}))),
        "input_summary": dict(input_summary_payload),
        "materialized_outputs": materialized_outputs,
        "frozen_output_sha256": {
            bundle_key: _sha256_payload(_as_dict(output_payloads.get(bundle_key, {})))
            for bundle_key, _ in _GOVERNANCE_OUTPUT_SPECS
        },
        "output_files": output_files,
        "notes": [
            "Governance inputs are frozen before evidence packaging.",
            "stage_request/input_snapshot/input_summary/final_closure/experiment_materials_handoff remain trace artifacts in this round.",
        ],
    }


def _require_non_empty_string(payload: dict[str, Any], key: str) -> str:
    value = _clean_str(payload.get(key, ""))
    if not value:
        raise RuntimeError(f"governance_freeze_missing_required_field:{key}")
    return value


def _require_bool(payload: dict[str, Any], key: str) -> bool:
    if key not in payload or not isinstance(payload.get(key), bool):
        raise RuntimeError(f"governance_freeze_invalid_core_field:{key}")
    return bool(payload[key])


def _require_int(payload: dict[str, Any], key: str, *, minimum: int = 0) -> int:
    value = payload.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise RuntimeError(f"governance_freeze_invalid_core_field:{key}")
    return value


def _require_non_empty_list(payload: dict[str, Any], key: str) -> list[Any]:
    value = payload.get(key)
    if not isinstance(value, list) or not value:
        raise RuntimeError(f"governance_freeze_missing_required_field:{key}")
    return value


def validate_governance_freeze_payloads(payloads: dict[str, Any]) -> None:
    venue_profile = _as_dict(payloads.get("venue_profile", {}))
    paper_stage_policy = _as_dict(payloads.get("paper_stage_policy", {}))
    submission_readiness_contract = _as_dict(
        payloads.get("submission_readiness_contract", {})
    )
    reference_exemplar_profile = _as_dict(
        payloads.get("reference_exemplar_profile", {})
    )

    if (
        _clean_str(venue_profile.get("schema_version", ""))
        != PAPER_STAGE_V2_VENUE_PROFILE_SCHEMA_VERSION
    ):
        raise RuntimeError("governance_freeze_schema_mismatch:venue_profile")
    _require_non_empty_string(venue_profile, "slug")
    _require_non_empty_string(venue_profile, "display_name")
    _require_non_empty_string(venue_profile, "template_dir")
    _require_int(venue_profile, "default_page_limit", minimum=1)
    _require_non_empty_string(venue_profile, "citation_style")
    _require_non_empty_string(venue_profile, "template_scaffolding_guidance")
    _require_non_empty_string(venue_profile, "compile_backend")
    _require_bool(venue_profile, "compile_require_tex")
    _require_non_empty_string(venue_profile, "main_text_page_policy")
    _require_int(venue_profile, "main_text_page_target", minimum=1)

    if (
        _clean_str(paper_stage_policy.get("schema_version", ""))
        != PAPER_STAGE_V2_PAPER_STAGE_POLICY_SCHEMA_VERSION
    ):
        raise RuntimeError("governance_freeze_schema_mismatch:paper_stage_policy")
    _require_non_empty_string(paper_stage_policy, "policy_source")
    _require_non_empty_string(paper_stage_policy, "final_objective_status")
    _require_non_empty_string(paper_stage_policy, "recommended_next_action")
    round_budgets = _as_dict(paper_stage_policy.get("round_budgets", {}))
    if not round_budgets:
        raise RuntimeError("governance_freeze_missing_required_field:round_budgets")
    for key in _DEFAULT_ROUND_BUDGETS:
        _require_int(round_budgets, key, minimum=0)
    waive_policy = _as_dict(paper_stage_policy.get("waive_policy", {}))
    _require_non_empty_string(waive_policy, "default_mode")
    _require_non_empty_list(waive_policy, "allowed_rule_ids")
    core_artifact_labels = _as_dict(paper_stage_policy.get("core_artifact_labels", {}))
    if not core_artifact_labels:
        raise RuntimeError(
            "governance_freeze_missing_required_field:core_artifact_labels"
        )
    for key in _DEFAULT_CORE_ARTIFACT_LABELS:
        _require_non_empty_list(core_artifact_labels, key)
    core_field_sources = _as_dict(paper_stage_policy.get("core_field_sources", {}))
    for key in (
        "round_budgets",
        "waive_policy_allowed_rule_ids",
        "core_artifact_labels",
    ):
        _require_non_empty_string(core_field_sources, key)

    if (
        _clean_str(submission_readiness_contract.get("schema_version", ""))
        != PAPER_STAGE_V2_SUBMISSION_READINESS_CONTRACT_SCHEMA_VERSION
    ):
        raise RuntimeError(
            "governance_freeze_schema_mismatch:submission_readiness_contract"
        )
    if not _as_bool(
        submission_readiness_contract.get("single_source_of_truth", False)
    ):
        raise RuntimeError(
            "governance_freeze_invalid_core_field:single_source_of_truth"
        )
    _require_non_empty_string(submission_readiness_contract, "venue_id")
    _require_non_empty_string(submission_readiness_contract, "compile_backend")
    _require_bool(submission_readiness_contract, "compile_require_tex")
    _require_non_empty_string(submission_readiness_contract, "main_text_page_policy")
    _require_int(submission_readiness_contract, "main_text_page_target", minimum=1)
    _require_non_empty_list(submission_readiness_contract, "required_sections")
    _require_non_empty_list(submission_readiness_contract, "hard_gate_rules")
    _require_non_empty_list(submission_readiness_contract, "waivable_rule_ids")
    core_artifact_minimums = _as_dict(
        submission_readiness_contract.get("core_artifact_minimums", {})
    )
    if not core_artifact_minimums:
        raise RuntimeError(
            "governance_freeze_missing_required_field:core_artifact_minimums"
        )
    citation_rules = _as_dict(submission_readiness_contract.get("citation_rules", {}))
    if not citation_rules:
        raise RuntimeError(
            "governance_freeze_missing_required_field:citation_rules"
        )

    if (
        _clean_str(reference_exemplar_profile.get("schema_version", ""))
        != PAPER_STAGE_V2_REFERENCE_EXEMPLAR_PROFILE_SCHEMA_VERSION
    ):
        raise RuntimeError(
            "governance_freeze_schema_mismatch:reference_exemplar_profile"
        )
    _require_non_empty_string(reference_exemplar_profile, "profile_mode")
    _require_bool(reference_exemplar_profile, "style_only")
    _require_non_empty_string(reference_exemplar_profile, "citation_candidate_source")
    if (
        _clean_str(reference_exemplar_profile.get("citation_candidate_source", ""))
        != "separate"
    ):
        raise RuntimeError(
            "governance_freeze_invalid_core_field:citation_candidate_source"
        )
    selected_exemplars = reference_exemplar_profile.get("selected_exemplars")
    if not isinstance(selected_exemplars, list):
        raise RuntimeError(
            "governance_freeze_invalid_core_field:selected_exemplars"
        )


def build_governance_freeze_payloads(
    *,
    paths: dict[str, Path],
    request_payload: dict[str, Any],
    input_snapshot_payload: dict[str, Any],
    input_summary_payload: dict[str, Any],
) -> dict[str, Any]:
    venue_slug = "aaai"
    venue_profile = _venue_profile_payload(venue_slug=venue_slug)
    paper_stage_policy = _paper_stage_policy_payload(
        request_payload=request_payload,
        paths=paths,
    )
    submission_readiness_contract = _submission_readiness_contract_payload(
        request_payload=request_payload,
        venue_profile=venue_profile,
        paper_stage_policy=paper_stage_policy,
    )
    reference_exemplar_profile = _reference_exemplar_profile_payload(
        repo_root=Path(paths["repo_root"]),
    )

    payloads = {
        "submission_readiness_contract": submission_readiness_contract,
        "reference_exemplar_profile": reference_exemplar_profile,
        "paper_stage_policy": paper_stage_policy,
        "venue_profile": venue_profile,
    }
    validate_governance_freeze_payloads(payloads)

    output_files = [
        str(paths["submission_readiness_contract_path"]),
        str(paths["reference_exemplar_profile_path"]),
        str(paths["paper_stage_policy_path"]),
        str(paths["venue_profile_path"]),
    ]

    return {
        **payloads,
        "bundle_payload": _build_bundle_payload(
            paths=paths,
            input_snapshot_payload=input_snapshot_payload,
            input_summary_payload=input_summary_payload,
            output_payloads={
                "submission_readiness_contract_json": submission_readiness_contract,
                "reference_exemplar_profile_json": reference_exemplar_profile,
                "paper_stage_policy_json": paper_stage_policy,
                "venue_profile_json": venue_profile,
            },
            output_files=output_files,
        ),
        "output_files": output_files,
    }
