from typing import Any, Dict, List, Tuple

from core.stage_registry import EXPERIMENT_SUBSTAGE_ORDER, normalize_stage


Schema = Dict[str, Any]


def _base_stage_payload_schema() -> Schema:
    return {
        "type": "object",
        "required": ["hypothesis", "domain", "stages", "experiment_id", "user_goal", "goal"],
        "properties": {
            "hypothesis": {"type": "string", "default": ""},
            "domain": {"type": "string", "default": "unknown"},
            "domain_key": {"type": "string", "default": "unknown"},
            "domain_context": {"type": "object", "default": {}},
            "domain_keywords": {"type": "string", "default": ""},
            "search_keywords": {"type": "string", "default": ""},
            "detected_language": {"type": "string", "default": "Unknown"},
            "experiment_id": {"type": "string", "default": ""},
            "stages": {"type": "object", "default": {}},
            "experiment_objective": {"type": "object", "default": {}},
            "failure_packet": {"type": "object", "default": {}},
            "key_findings": {"type": "array", "items": {"type": "string"}, "default": []},
            "performance_report": {"type": "string", "default": ""},
            "user_goal": {"type": "string", "default": ""},
            "goal": {"type": "string", "default": ""},
            "math_verification_report": {"type": "string", "default": ""},
        },
        "additionalProperties": True,
    }


def _stage_schemas() -> Dict[str, Schema]:
    schemas: Dict[str, Schema] = {
        "domain_identification": {
            "type": "object",
            "required": ["user_goal", "goal", "search_keywords", "domain"],
            "properties": {
                "user_goal": {"type": "string", "default": ""},
                "goal": {"type": "string", "default": ""},
                "search_keywords": {"type": "string", "default": ""},
                "domain": {"type": "string", "default": "unknown"},
                "domain_key": {"type": "string", "default": "unknown"},
                "domain_context": {"type": "object", "default": {}},
                "domain_keywords": {"type": "string", "default": ""},
                "detected_language": {"type": "string", "default": "Unknown"},
            },
            "additionalProperties": True,
        },
        "literature_search": {
            "type": "object",
            "required": ["user_goal", "goal", "stages"],
            "properties": {
                "user_goal": {"type": "string", "default": ""},
                "goal": {"type": "string", "default": ""},
                "stages": {
                    "type": "object",
                    "required": ["literature"],
                    "properties": {
                        "literature": {
                            "type": "object",
                            "required": ["review", "extraction_db", "domain"],
                            "properties": {
                                "review": {"type": "string", "default": ""},
                                "extraction_db": {"type": "object", "default": {}},
                                "domain": {"type": "string", "default": "unknown"},
                            },
                            "additionalProperties": True,
                        }
                    },
                    "additionalProperties": True,
                },
            },
            "additionalProperties": True,
        },
        "hypothesis_gen": {
            "type": "object",
            "required": ["user_goal", "goal", "hypothesis", "stages"],
            "properties": {
                "user_goal": {"type": "string", "default": ""},
                "goal": {"type": "string", "default": ""},
                "hypothesis": {"type": "string", "default": ""},
                "math_verification_report": {"type": "string", "default": ""},
                "stages": {
                    "type": "object",
                    "required": ["literature"],
                    "properties": {
                        "literature": {
                            "type": "object",
                            "required": ["review", "extraction_db", "domain"],
                            "properties": {
                                "review": {"type": "string", "default": ""},
                                "extraction_db": {"type": "object", "default": {}},
                                "domain": {"type": "string", "default": "unknown"},
                            },
                            "additionalProperties": True,
                        }
                    },
                    "additionalProperties": True,
                },
            },
            "additionalProperties": True,
        },
        "experiment": _base_stage_payload_schema(),
        "paper": {
            "type": "object",
            "required": ["user_goal", "goal", "hypothesis"],
            "properties": {
                "user_goal": {"type": "string", "default": ""},
                "goal": {"type": "string", "default": ""},
                "hypothesis": {"type": "string", "default": ""},
                "domain": {"type": "string", "default": "unknown"},
                "domain_key": {"type": "string", "default": "unknown"},
                "domain_context": {"type": "object", "default": {}},
                "domain_keywords": {"type": "string", "default": ""},
                "search_keywords": {"type": "string", "default": ""},
                "detected_language": {"type": "string", "default": "Unknown"},
                "paper_pipeline_mode": {
                    "type": "string",
                    "default": "multimodal_only",
                },
                "paper_path": {"type": "string", "default": "paper.md"},
                "pdf_path": {"type": "string", "default": ""},
                "multimodal_project_dir": {"type": "string", "default": ""},
                "multimodal_pdf_path": {"type": "string", "default": ""},
                "multimodal_status_path": {"type": "string", "default": ""},
                "multimodal_manifest_path": {"type": "string", "default": ""},
                "multimodal_final_closure_json": {
                    "type": "string",
                    "default": "",
                },
                "multimodal_experiment_materials_handoff_json": {
                    "type": "string",
                    "default": "",
                },
                "multimodal_writeup_inputs_manifest_json": {
                    "type": "string",
                    "default": "",
                },
                "paper_source_mode": {"type": "string", "default": ""},
                "paper_stage_impl": {"type": "string", "default": "multimodal_v2"},
                "paper_stage_v2_status_path": {"type": "string", "default": ""},
                "paper_stage_v2_audit_path": {"type": "string", "default": ""},
                "paper_stage_v2_io_contract_path": {"type": "string", "default": ""},
                "paper_stage_v2_subflow_status_path": {
                    "type": "string",
                    "default": "",
                },
                "paper_stage_v2_submission_readiness_contract_path": {
                    "type": "string",
                    "default": "",
                },
                "paper_stage_v2_reference_exemplar_profile_path": {
                    "type": "string",
                    "default": "",
                },
                "paper_stage_v2_paper_stage_policy_path": {
                    "type": "string",
                    "default": "",
                },
                "paper_stage_v2_venue_profile_path": {
                    "type": "string",
                    "default": "",
                },
                "paper_stage_v2_paper_package_manifest_path": {
                    "type": "string",
                    "default": "",
                },
                "paper_stage_v2_paper_package_registry_path": {
                    "type": "string",
                    "default": "",
                },
                "paper_stage_v2_paper_package_claim_graph_path": {
                    "type": "string",
                    "default": "",
                },
                "paper_stage_v2_a_block_canonical_paths": {
                    "type": "object",
                    "default": {},
                    "description": (
                        "Canonical A-block paths owned by evidence_packaging, "
                        "artifact_preparation, and writeup_input_materialization."
                    ),
                },
                "paper_stage_v2_a_block_compatibility_paths": {
                    "type": "object",
                    "default": {},
                    "description": (
                        "Temporary legacy A-block mirror paths retained for "
                        "downstream compatibility."
                    ),
                },
                "paper_stage_v2_a_block_compatibility_policy": {
                    "type": "object",
                    "default": {},
                    "description": (
                        "Machine-readable policy that classifies deprecated "
                        "A-block top-level fields as compatibility pointers."
                    ),
                },
                "paper_stage_v2_a_block_dependency_audit": {
                    "type": "object",
                    "default": {},
                    "description": (
                        "Machine-readable audit of remaining temporary A-block "
                        "legacy dependencies and their canonical replacement fields."
                    ),
                },
                "paper_stage_v2_artifact_plan_path": {
                    "type": "string",
                    "default": "",
                    "description": (
                        "Canonical paper_stage_v2 artifact_preparation plan path."
                    ),
                },
                "paper_stage_v2_artifact_preparation_bundle_path": {
                    "type": "string",
                    "default": "",
                },
                "paper_stage_v2_paper_package_artifact_plan_path": {
                    "type": "string",
                    "default": "",
                    "description": (
                        "Temporary compatibility mirror for legacy callers; "
                        "prefer paper_stage_v2_artifact_plan_path."
                    ),
                },
                "paper_stage_v2_paper_figure_data_path": {
                    "type": "string",
                    "default": "",
                },
                "paper_stage_v2_figure_manifest_path": {
                    "type": "string",
                    "default": "",
                },
                "paper_stage_v2_figure_review_path": {
                    "type": "string",
                    "default": "",
                },
                "paper_stage_v2_figure_cards_manifest_path": {
                    "type": "string",
                    "default": "",
                },
                "paper_stage_v2_paper_plan_path": {
                    "type": "string",
                    "default": "",
                },
                "paper_stage_v2_codex_draft_path": {
                    "type": "string",
                    "default": "",
                },
                "paper_stage_v2_draft_grounding_path": {
                    "type": "string",
                    "default": "",
                },
                "paper_stage_v2_promote_record_path": {
                    "type": "string",
                    "default": "",
                },
                "paper_stage_v2_compile_record_path": {
                    "type": "string",
                    "default": "",
                },
                "paper_stage_v2_content_review_verdict_path": {
                    "type": "string",
                    "default": "",
                },
                "paper_stage_v2_content_review_issue_packet_path": {
                    "type": "string",
                    "default": "",
                },
                "paper_stage_v2_content_review_patch_contract_path": {
                    "type": "string",
                    "default": "",
                },
                "paper_stage_v2_review_blocked_patch_record_path": {
                    "type": "string",
                    "default": "",
                },
                "paper_stage_v2_review_blocked_patch_contract_path": {
                    "type": "string",
                    "default": "",
                },
                "paper_stage_v2_publish_gate_path": {
                    "type": "string",
                    "default": "",
                },
                "paper_stage_v2_gate_decision": {
                    "type": "string",
                    "default": "",
                },
                "paper_stage_v2_publish_blocked_reason": {
                    "type": "string",
                    "default": "",
                },
                "paper_stage_v2_publish_blocking_issue_count": {
                    "type": "integer",
                    "default": 0,
                },
                "paper_stage_success": {"type": "boolean", "default": False},
                "paper_stage_reason": {"type": "string", "default": ""},
                "paper_stage_published": {"type": "boolean", "default": False},
            },
            "additionalProperties": True,
        },
    }

    for stage in EXPERIMENT_SUBSTAGE_ORDER:
        schemas[stage] = _base_stage_payload_schema()

    return schemas


STAGE_IO_SCHEMAS = _stage_schemas()


def _default_for_type(expected_type: str) -> Any:
    if expected_type == "string":
        return ""
    if expected_type == "integer":
        return 0
    if expected_type == "number":
        return 0.0
    if expected_type == "boolean":
        return False
    if expected_type == "array":
        return []
    if expected_type == "object":
        return {}
    return None


def _coerce_scalar(expected_type: str, value: Any) -> Any:
    if expected_type == "string":
        if value is None:
            return ""
        return str(value)

    if expected_type == "boolean":
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            lowered = value.strip().lower()
            if lowered in {"true", "1", "yes", "y"}:
                return True
            if lowered in {"false", "0", "no", "n"}:
                return False
        return bool(value)

    if expected_type == "integer":
        if isinstance(value, bool):
            return int(value)
        if isinstance(value, int):
            return value
        try:
            return int(value)
        except Exception:
            return 0

    if expected_type == "number":
        if isinstance(value, bool):
            return float(value)
        if isinstance(value, (int, float)):
            return float(value)
        try:
            return float(value)
        except Exception:
            return 0.0

    return value


def _validate_and_normalize(schema: Schema, data: Any, path: str = "$") -> Tuple[Any, List[str]]:
    errors: List[str] = []
    expected_type = schema.get("type")

    if expected_type == "object":
        if not isinstance(data, dict):
            errors.append(f"{path}: expected object, got {type(data).__name__}")
            data = {} if data is None else {"_raw": str(data)}

        out: Dict[str, Any] = dict(data)
        properties = schema.get("properties", {})
        required = schema.get("required", [])

        for key in required:
            if key not in out:
                prop_schema = properties.get(key, {})
                if "default" in prop_schema:
                    out[key] = prop_schema.get("default")
                elif "type" in prop_schema:
                    out[key] = _default_for_type(prop_schema.get("type"))
                else:
                    out[key] = None
                errors.append(f"{path}.{key}: missing required field")

        for key, prop_schema in properties.items():
            if key not in out:
                continue
            normalized_value, child_errors = _validate_and_normalize(prop_schema, out.get(key), f"{path}.{key}")
            out[key] = normalized_value
            errors.extend(child_errors)

        if not schema.get("additionalProperties", True):
            allowed = set(properties.keys())
            unknown_keys = [k for k in out.keys() if k not in allowed]
            for unknown in unknown_keys:
                out.pop(unknown, None)
                errors.append(f"{path}.{unknown}: additional property removed")

        return out, errors

    if expected_type == "array":
        if not isinstance(data, list):
            errors.append(f"{path}: expected array, got {type(data).__name__}")
            data = [] if data is None else [data]

        item_schema = schema.get("items")
        if not item_schema:
            return data, errors

        normalized_items: List[Any] = []
        for idx, item in enumerate(data):
            normalized_item, child_errors = _validate_and_normalize(item_schema, item, f"{path}[{idx}]")
            normalized_items.append(normalized_item)
            errors.extend(child_errors)

        return normalized_items, errors

    if expected_type in {"string", "number", "integer", "boolean"}:
        return _coerce_scalar(expected_type, data), errors

    return data, errors


def validate_stage_payload(stage: str, payload: Any) -> Tuple[bool, Dict[str, Any], List[str]]:
    normalized_stage = normalize_stage(stage) or stage
    schema = STAGE_IO_SCHEMAS.get(normalized_stage)

    if not schema:
        if isinstance(payload, dict):
            return True, payload, []
        return False, {"_raw": str(payload)}, [f"$.payload: expected object for unknown stage '{normalized_stage}'"]

    normalized_payload, errors = _validate_and_normalize(schema, payload)
    is_valid = len(errors) == 0
    return is_valid, normalized_payload, errors
