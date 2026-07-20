from __future__ import annotations

import json
from pathlib import Path
from typing import Any


CODEX_SCHEMA_DIRNAME = "codex_schemas"
EXECUTOR_OUTPUT_SCHEMA_FILENAME = "executor_output_schema.json"
REVIEWER_OUTPUT_SCHEMA_FILENAME = "reviewer_output_schema.json"
CODEX_FORBIDDEN_SCHEMA_KEYS = {
    "allOf",
    "anyOf",
    "oneOf",
    "if",
    "then",
    "else",
    "not",
}


def _resolve_project_root(project_root: Any | None = None) -> Path:
    if project_root is None:
        return Path(__file__).resolve().parents[1]
    return Path(project_root).resolve()


def build_codex_schema_root(*, project_root: Any | None = None) -> Path:
    return _resolve_project_root(project_root) / "resources" / CODEX_SCHEMA_DIRNAME


def build_executor_output_schema_path(*, project_root: Any | None = None) -> Path:
    return build_codex_schema_root(project_root=project_root) / EXECUTOR_OUTPUT_SCHEMA_FILENAME


def build_reviewer_output_schema_path(*, project_root: Any | None = None) -> Path:
    return build_codex_schema_root(project_root=project_root) / REVIEWER_OUTPUT_SCHEMA_FILENAME


def _validate_codex_schema_node(payload: Any, *, path: str = "$") -> None:
    if isinstance(payload, dict):
        for forbidden_key in CODEX_FORBIDDEN_SCHEMA_KEYS:
            if forbidden_key in payload:
                raise ValueError(
                    f"Codex structured-output schema forbids '{forbidden_key}' at {path}"
                )
        properties = payload.get("properties", {})
        if isinstance(properties, dict) and properties:
            required = payload.get("required", None)
            if not isinstance(required, list):
                raise ValueError(
                    f"Codex structured-output schema requires a list 'required' for object properties at {path}"
                )
            property_keys = sorted(str(key).strip() for key in properties.keys() if str(key).strip())
            required_keys = sorted(str(key).strip() for key in required if str(key).strip())
            if property_keys != required_keys:
                raise ValueError(
                    "Codex structured-output schema requires object 'required' to match "
                    f"properties exactly at {path}: properties={property_keys}, required={required_keys}"
                )
        for key, value in payload.items():
            child_path = f"{path}.{key}"
            _validate_codex_schema_node(value, path=child_path)
        return
    if isinstance(payload, list):
        for index, item in enumerate(payload):
            _validate_codex_schema_node(item, path=f"{path}[{index}]")


def validate_codex_structured_output_schema(payload: dict[str, Any], *, path: Any = "") -> dict[str, Any]:
    _validate_codex_schema_node(payload, path=str(path or "$"))
    return payload


def load_json_schema(path: Any) -> dict[str, Any]:
    schema_path = Path(path).resolve()
    payload = json.loads(schema_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"JSON schema must be an object: {schema_path}")
    return validate_codex_structured_output_schema(payload, path=schema_path)
