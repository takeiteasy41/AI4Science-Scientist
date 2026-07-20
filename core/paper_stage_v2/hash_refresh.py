from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .artifact_planning import validate_artifact_plan_payload
from .contracts import (
    PAPER_PACKAGE_ARTIFACT_PLAN_SCHEMA_VERSION,
    PAPER_STAGE_V2_ARTIFACT_VISUAL_QA_SCHEMA_VERSION,
)
from .plotting import (
    FIGURE_CARDS_MANIFEST_SCHEMA_VERSION,
    PAPER_FIGURE_DATA_SCHEMA_VERSION,
    validate_artifact_visual_qa_against_paper_figure_data,
    validate_artifact_visual_qa_assets,
)

HASH_REFRESH_SUBFLOW_ID = "route_plot_hash_refresh"
HASH_REFRESH_DISPLAY_NAME = "route plot / hash refresh"
HASH_REFRESH_INPUT_DEPENDENCIES = [
    "artifact_plan.json",
    "paper_figure_data.json",
    "artifact_visual_qa.json",
    "figure_cards/manifest.json",
]
HASH_REFRESH_EXPECTED_OUTPUTS = [
    "paper_stage_v2/bundles/hash_refresh_bundle.json",
    "paper_stage_v2_manifest.json",
]


def _as_dict(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return list(value) if isinstance(value, list) else []


def _as_text(value: Any, default: str = "") -> str:
    text = str(value or default).strip()
    return text or default


def _read_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _required_json(
    *,
    path: Path,
    label: str,
    expected_schema_version: str,
    error_prefix: str,
) -> dict[str, Any]:
    payload = _read_json(path)
    if not payload:
        raise RuntimeError(f"{error_prefix}:{label}")
    if _as_text(payload.get("schema_version", "")) != expected_schema_version:
        raise RuntimeError(
            f"{error_prefix}:{label}:{_as_text(payload.get('schema_version', '')) or 'missing'}"
        )
    return payload


def _load_hash_refresh_inputs(
    *,
    paths: dict[str, Path],
    error_prefix: str,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    artifact_plan_payload = _required_json(
        path=Path(paths["artifact_plan_path"]),
        label="artifact_plan_json",
        expected_schema_version=PAPER_PACKAGE_ARTIFACT_PLAN_SCHEMA_VERSION,
        error_prefix=error_prefix,
    )
    paper_figure_data_payload = _required_json(
        path=Path(paths["paper_figure_data_path"]),
        label="paper_figure_data_json",
        expected_schema_version=PAPER_FIGURE_DATA_SCHEMA_VERSION,
        error_prefix=error_prefix,
    )
    artifact_visual_qa_payload = _required_json(
        path=Path(paths["artifact_visual_qa_path"]),
        label="artifact_visual_qa_json",
        expected_schema_version=PAPER_STAGE_V2_ARTIFACT_VISUAL_QA_SCHEMA_VERSION,
        error_prefix=error_prefix,
    )
    figure_cards_manifest_payload = _required_json(
        path=Path(paths["figure_cards_manifest_path"]),
        label="figure_cards_manifest_json",
        expected_schema_version=FIGURE_CARDS_MANIFEST_SCHEMA_VERSION,
        error_prefix=error_prefix,
    )
    return (
        artifact_plan_payload,
        paper_figure_data_payload,
        artifact_visual_qa_payload,
        figure_cards_manifest_payload,
    )


def build_hash_refresh_payloads(
    *,
    paths: dict[str, Path],
    artifact_plan_payload: dict[str, Any],
    paper_figure_data_payload: dict[str, Any],
    artifact_visual_qa_payload: dict[str, Any],
    figure_cards_manifest_payload: dict[str, Any],
) -> dict[str, Any]:
    from .writeup_inputs import build_writeup_input_freeze_payloads

    return build_writeup_input_freeze_payloads(
        paths=paths,
        artifact_plan_payload=artifact_plan_payload,
        paper_figure_data_payload=paper_figure_data_payload,
        artifact_visual_qa_payload=artifact_visual_qa_payload,
        figure_cards_manifest_payload=figure_cards_manifest_payload,
    )


def materialize_hash_refresh_compatibility_bundle(
    *,
    paths: dict[str, Path],
    artifact_plan_payload: dict[str, Any] | None = None,
    paper_figure_data_payload: dict[str, Any] | None = None,
    artifact_visual_qa_payload: dict[str, Any] | None = None,
    figure_cards_manifest_payload: dict[str, Any] | None = None,
    missing_input_error_prefix: str = "missing_or_invalid_required_hash_refresh_input",
) -> dict[str, Any]:
    from .writeup_inputs import materialize_writeup_input_freeze_bundle

    if (
        artifact_plan_payload is None
        or paper_figure_data_payload is None
        or artifact_visual_qa_payload is None
        or figure_cards_manifest_payload is None
    ):
        (
            artifact_plan_payload,
            paper_figure_data_payload,
            artifact_visual_qa_payload,
            figure_cards_manifest_payload,
        ) = _load_hash_refresh_inputs(
            paths=paths,
            error_prefix=missing_input_error_prefix,
        )
    return materialize_writeup_input_freeze_bundle(
        paths=paths,
        artifact_plan_payload=artifact_plan_payload,
        paper_figure_data_payload=paper_figure_data_payload,
        artifact_visual_qa_payload=artifact_visual_qa_payload,
        figure_cards_manifest_payload=figure_cards_manifest_payload,
    )


def run_route_plot_hash_refresh(
    *,
    paths: dict[str, Path],
) -> dict[str, Any]:
    return materialize_hash_refresh_compatibility_bundle(paths=paths)
