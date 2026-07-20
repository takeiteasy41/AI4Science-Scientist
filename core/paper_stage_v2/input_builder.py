from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from typing import Any

from .contracts import (
    PAPER_STAGE_V2_INPUT_SNAPSHOT_SCHEMA_VERSION,
    PAPER_STAGE_V2_INPUT_SUMMARY_SCHEMA_VERSION,
    PAPER_STAGE_V2_REQUEST_SCHEMA_VERSION,
)


def _as_clean_string(value: Any, default: str = "") -> str:
    text = str(value or default).strip()
    return text or default


def _as_dict(value: Any) -> dict[str, Any]:
    return deepcopy(value) if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return deepcopy(value) if isinstance(value, list) else []


def _sha256_payload(payload: Any) -> str:
    serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _extract_export_payload(
    experiment_results: dict[str, Any],
    key: str,
) -> dict[str, Any]:
    direct_payload = experiment_results.get(key, {})
    if isinstance(direct_payload, dict):
        return deepcopy(direct_payload)

    stages = experiment_results.get("stages", {})
    if isinstance(stages, dict):
        execution = stages.get("execution", {})
        if isinstance(execution, dict):
            nested_payload = execution.get(key, {})
            if isinstance(nested_payload, dict):
                return deepcopy(nested_payload)

    return {}


def normalize_paper_stage_v2_request(
    *,
    goal: Any,
    hypothesis: Any,
    domain: Any,
    domain_metadata: Any,
    experiment_id: Any,
    experiment_results: Any,
    final_objective_summary: Any,
    paper_markdown_path: Any,
) -> dict[str, Any]:
    normalized_results = _as_dict(experiment_results)
    return {
        "schema_version": PAPER_STAGE_V2_REQUEST_SCHEMA_VERSION,
        "goal": _as_clean_string(goal),
        "hypothesis": _as_clean_string(hypothesis),
        "domain": _as_clean_string(domain, default="unknown"),
        "domain_metadata": _as_dict(domain_metadata),
        "experiment_id": _as_clean_string(experiment_id, default="paper_stage_v2"),
        "experiment_results": normalized_results,
        "final_objective_summary": _as_dict(final_objective_summary),
        "paper_markdown_path": _as_clean_string(paper_markdown_path),
        "final_closure": _extract_export_payload(normalized_results, "final_closure"),
        "experiment_materials_handoff": _extract_export_payload(
            normalized_results,
            "experiment_materials_handoff",
        ),
        "stage_loop": _extract_export_payload(normalized_results, "stage_loop"),
        "benchmark_evidence_bundle": _extract_export_payload(
            normalized_results,
            "benchmark_evidence_bundle",
        ),
        "key_findings": _as_list(normalized_results.get("key_findings", [])),
        "citation_candidates": _as_list(
            normalized_results.get("citation_candidates", [])
        ),
        "related_work_candidates": _as_list(
            normalized_results.get("related_work_candidates", [])
        ),
        "reference_candidates": _as_list(
            normalized_results.get("reference_candidates", [])
        ),
    }


def build_stage_input_snapshot(request_payload: dict[str, Any]) -> dict[str, Any]:
    experiment_results = _as_dict(request_payload.get("experiment_results", {}))
    final_closure = _as_dict(request_payload.get("final_closure", {}))
    materials_handoff = _as_dict(
        request_payload.get("experiment_materials_handoff", {})
    )
    final_objective_summary = _as_dict(
        request_payload.get("final_objective_summary", {})
    )

    return {
        "schema_version": PAPER_STAGE_V2_INPUT_SNAPSHOT_SCHEMA_VERSION,
        "paper_stage_impl": "multimodal_v2",
        "experiment_id": _as_clean_string(request_payload.get("experiment_id", "")),
        "goal": _as_clean_string(request_payload.get("goal", "")),
        "hypothesis": _as_clean_string(request_payload.get("hypothesis", "")),
        "domain": _as_clean_string(request_payload.get("domain", "")),
        "hashes": {
            "request_sha256": _sha256_payload(request_payload),
            "experiment_results_sha256": _sha256_payload(experiment_results),
            "final_closure_sha256": _sha256_payload(final_closure),
            "experiment_materials_handoff_sha256": _sha256_payload(materials_handoff),
            "final_objective_summary_sha256": _sha256_payload(
                final_objective_summary
            ),
        },
        "presence": {
            "has_final_closure": bool(final_closure),
            "has_experiment_materials_handoff": bool(materials_handoff),
            "has_key_findings": bool(request_payload.get("key_findings", [])),
            "has_stages_payload": bool(experiment_results.get("stages", {})),
        },
        "source_counts": {
            "key_findings_count": len(_as_list(request_payload.get("key_findings", []))),
            "stage_count": len(_as_dict(experiment_results.get("stages", {}))),
        },
    }


def build_stage_input_summary(request_payload: dict[str, Any]) -> dict[str, Any]:
    experiment_results = _as_dict(request_payload.get("experiment_results", {}))
    final_closure = _as_dict(request_payload.get("final_closure", {}))
    materials_handoff = _as_dict(
        request_payload.get("experiment_materials_handoff", {})
    )
    final_objective_summary = _as_dict(
        request_payload.get("final_objective_summary", {})
    )
    stages = _as_dict(experiment_results.get("stages", {}))

    return {
        "schema_version": PAPER_STAGE_V2_INPUT_SUMMARY_SCHEMA_VERSION,
        "paper_stage_impl": "multimodal_v2",
        "experiment_id": _as_clean_string(request_payload.get("experiment_id", "")),
        "goal": _as_clean_string(request_payload.get("goal", "")),
        "hypothesis": _as_clean_string(request_payload.get("hypothesis", "")),
        "domain": _as_clean_string(request_payload.get("domain", "")),
        "final_closure_schema_version": _as_clean_string(
            final_closure.get("schema_version", "")
        ),
        "experiment_materials_handoff_schema_version": _as_clean_string(
            materials_handoff.get("schema_version", "")
        ),
        "final_objective_status": _as_clean_string(
            final_objective_summary.get("final_objective_status", "")
        ),
        "recommended_next_action": _as_clean_string(
            final_objective_summary.get("recommended_next_action", "")
        ),
        "stage_names": sorted(str(key) for key in stages.keys()),
        "key_findings_preview": [
            str(item) for item in _as_list(request_payload.get("key_findings", []))[:5]
        ],
    }
