from __future__ import annotations

import base64
import copy
import csv
import hashlib
import json
import re
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from jsonschema import ValidationError, validate

try:
    import cairosvg

    _HAS_CAIROSVG = True
except ModuleNotFoundError:
    cairosvg = None
    _HAS_CAIROSVG = False

try:
    from PIL import Image, ImageChops, ImageDraw, ImageFont

    _HAS_PIL = True
except ModuleNotFoundError:
    Image = None
    ImageChops = None
    ImageDraw = None
    ImageFont = None
    _HAS_PIL = False

from core.atomic_persistence import atomic_write_json, atomic_write_text
from core.codex_schema_registry import load_json_schema
from core.llm import LLMProvider
from core.scientific_plotting.package_entry import render_default_package_figures
from core.scientific_plotting.style_registry import is_table_plot_kind
from core.settings import Config, PaperConfig

from .artifact_planning import validate_artifact_plan_payload
from .contracts import (
    PAPER_PACKAGE_ARTIFACT_PLAN_SCHEMA_VERSION,
    PAPER_PACKAGE_CLAIM_GRAPH_SCHEMA_VERSION,
    PAPER_PACKAGE_MANIFEST_SCHEMA_VERSION,
    PAPER_PACKAGE_REGISTRY_SCHEMA_VERSION,
    PAPER_STAGE_V2_ARTIFACT_VISUAL_QA_SCHEMA_VERSION,
    PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION,
    PAPER_STAGE_V2_IMPL,
)
from .paths import REPO_ROOT, safe_stage_name
from .status import utc_now_iso


PAPER_FIGURE_DATA_SCHEMA_VERSION = "scientific_plotting_figure_bundle_v1"
FIGURE_CARDS_MANIFEST_SCHEMA_VERSION = "paper_figure_cards_manifest_v1"
CODEX_METHOD_FIGURE_OUTPUT_SCHEMA_VERSION = "paper_stage_v2_codex_method_figure_output_v1"
METHOD_FIGURE_IMAGE_OUTPUT_SCHEMA_VERSION = "paper_stage_v2_method_figure_image_output_v1"
_VALID_ARTIFACT_KINDS = {"figure", "table"}
_VALID_VISUAL_ROLES = {"main", "appendix"}
_VALID_ARTIFACT_REVIEW_ADAPTER_STATUSES = {
    "passed",
    "revision_recommended",
    "blocked",
}
CODEX_METHOD_FIGURE_SCHEMA_PATH = (
    REPO_ROOT
    / "resources"
    / "codex_schemas"
    / "paper_stage_v2_codex_method_figure_output_schema.json"
)
ARTIFACT_REVIEW_ADAPTER_OUTPUT_SCHEMA_PATH = (
    REPO_ROOT
    / "resources"
    / "codex_schemas"
    / "paper_stage_v2_artifact_review_adapter_output_schema.json"
)
METHOD_FIGURE_TITLE_PROMPT_CHARS = 180
METHOD_FIGURE_HYPOTHESIS_PROMPT_CHARS = 700
METHOD_FIGURE_CLAIM_PROMPT_CHARS = 280
METHOD_FIGURE_FINDING_PROMPT_CHARS = 220
METHOD_FIGURE_REFERENCE_FILE_LIMIT = 8
METHOD_FIGURE_IMAGE_ENDPOINT = "/v1/images/generations"
METHOD_FIGURE_IMAGE_EDIT_ENDPOINT = "/v1/images/edits"
METHOD_FIGURE_IMAGE_MIN_WIDTH = 900
METHOD_FIGURE_IMAGE_MIN_HEIGHT = 480
METHOD_FIGURE_IMAGE_MIN_ASPECT_RATIO = 1.45
METHOD_FIGURE_IMAGE_MAX_ASPECT_RATIO = 2.75
METHOD_FIGURE_IMAGE_LAYOUT_PROFILE = "aaai_2027_landscape_architecture"
PRIOR_LIMITATIONS_IMAGE_MIN_WIDTH = 900
PRIOR_LIMITATIONS_IMAGE_MIN_HEIGHT = 900
PRIOR_LIMITATIONS_IMAGE_MIN_ASPECT_RATIO = 0.9
PRIOR_LIMITATIONS_IMAGE_MAX_ASPECT_RATIO = 1.1
PRIOR_LIMITATIONS_IMAGE_LAYOUT_PROFILE = "aaai_2027_single_column_square_motivation"
PRIOR_LIMITATIONS_BACKGROUND_NEAR_WHITE_MIN_CHANNEL = 252
PRIOR_LIMITATIONS_BACKGROUND_MEAN_MIN_CHANNEL = 253.0
PRIOR_LIMITATIONS_BACKGROUND_NEAR_WHITE_FRACTION_MIN = 0.95
PRIOR_LIMITATIONS_BACKGROUND_OUTER_RING_MAX_WIDTH = 12
PRIOR_LIMITATIONS_BACKGROUND_CORNER_PATCH_MAX_SIZE = 32
METHOD_FIGURE_VLM_RETRY_ATTEMPTS_DEFAULT = 3
METHOD_FIGURE_REVIEW_REPAIR_ATTEMPTS_DEFAULT = 2
MANAGED_IMAGE_REVIEW_REPAIR_ATTEMPTS_DEFAULT = 1
ARTIFACT_REVIEW_ADAPTER_RETRY_MAX_ATTEMPTS = 2
METHOD_FIGURE_VLM_REVIEW_MAX_TOKENS = 900
METHOD_FIGURE_VLM_RETRY_BACKOFF_MAX_SECONDS = 30.0
VISUAL_GATE_DECISION_POLICY_VERSION = "paper_stage_v2_visual_gate_decision_v1"
VISUAL_GATE_REVIEW_PROMPT_VERSION = "paper_stage_v2_visual_gate_prompt_v4"
VISUAL_GATE_REVIEW_NORMALIZER_VERSION = "paper_stage_v2_visual_gate_normalizer_v1"
MANAGED_IMAGE_GENERATION_PROMPT_VERSION = (
    "paper_stage_v2_managed_image_generation_prompt_v2"
)
VISUAL_GATE_NON_WAIVABLE_CHECK_KEYS = (
    "scientific_content_consistent",
    "caption_claim_aligned",
    "directed_flow_invariants_satisfied",
    "primary_content_readable",
    "main_visual_argument_complete",
)
VISUAL_GATE_HARD_ISSUE_FAMILIES = frozenset(
    {
        "asset_missing_or_corrupt",
        "scientific_content_conflict",
        "fabricated_unsupported_content",
        "caption_or_claim_mismatch",
        "primary_content_unreadable",
        "directed_flow_contradiction",
        "wrong_figure_intent_or_placement_profile",
    }
)
VISUAL_GATE_REPAIRABLE_ISSUE_FAMILIES = frozenset(
    {
        "primary_flow_connector_missing",
        "primary_label_marginal",
        "core_region_overlap_or_clipping",
        "major_layout_imbalance",
        "main_visual_argument_incomplete",
        "placement_scale_readability_marginal",
    }
)
VISUAL_GATE_ADVISORY_ISSUE_FAMILIES = frozenset(
    {
        "secondary_label_marginal",
        "secondary_legend_marginal",
        "connector_endpoint_cosmetic",
        "local_whitespace_cosmetic",
        "decorative_element_suboptimal",
        "minor_alignment_or_spacing",
    }
)
METHOD_FIGURE_LLM_REPAIR_ATTEMPTS = 2
METHOD_FIGURE_IMAGE_EDIT_FIELD_NAMES = ("image[]", "image")
METHOD_FIGURE_PNG_ONLY_BACKENDS = frozenset(
    {"direct_image_generation", "direct_image_edit_retry"}
)
METHOD_FIGURE_IMAGE_ASYNC_STATUSES = {
    "pending",
    "processing",
    "queued",
    "running",
    "submitted",
    "in_progress",
}
METHOD_FIGURE_IMAGE_COMPLETED_STATUSES = {"completed", "succeeded", "success"}
METHOD_FIGURE_IMAGE_FAILED_STATUSES = {"failed", "error", "cancelled", "canceled"}
METHOD_FIGURE_IMAGE_ASYNC_POLL_SECONDS = 5.0
METHOD_FIGURE_IMAGE_ASYNC_POLL_REQUEST_ERROR_RETRY_ATTEMPTS = 6
METHOD_FIGURE_IMAGE_DOWNLOAD_TIMEOUT_SECONDS = 60.0
METHOD_FIGURE_IMAGE_VIP_FAILOVER_MODEL = "gpt-image-2-vip"
METHOD_FIGURE_IMAGE_API_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/126.0.0.0 Safari/537.36"
)
METHOD_FIGURE_IMAGE_LOCAL_TRACE_SCHEMA_VERSION = "paper_stage_v2_image_generation_trace_v1"
_METHOD_FIGURE_IMAGE_TRACE_LOCK = threading.Lock()
METHOD_FIGURE_REVIEW_CHECKLIST = [
    {
        "check_id": "font_text_readability",
        "description": "Font and visible text are readable at AAAI full-width size.",
    },
    {
        "check_id": "drawing_rendering_errors",
        "description": "No drawing artifacts, malformed shapes, or rendering errors.",
    },
    {
        "check_id": "blur_or_low_resolution",
        "description": "Image is sharp enough for reviewer inspection after PDF placement.",
    },
    {
        "check_id": "content_correctness",
        "description": "Visible workflow content matches the grounded method brief.",
    },
    {
        "check_id": "layout_spacing",
        "description": "Landscape layout has stable spacing and no overcrowded tiny labels.",
    },
    {
        "check_id": "aaai_double_column_full_width_readability",
        "description": "Figure remains readable as an AAAI double-column or full-width figure.",
    },
    {
        "check_id": "caption_figure_card_consistency",
        "description": "Visible content aligns with the caption intent and figure card.",
    },
]
PRIOR_LIMITATIONS_REVIEW_CHECKLIST = [
    {
        "check_id": "old_method_limitation_grounding",
        "description": (
            "The visible argument is grounded in the run's hypothesis and explains a "
            "specific limitation of existing methods rather than the proposed architecture."
        ),
    },
    {
        "check_id": "scientific_visual_specificity",
        "description": (
            "Scientific glyphs, labels, and relations are task-specific without inventing "
            "unsupported domain content."
        ),
    },
    {
        "check_id": "single_column_information_density",
        "description": (
            "The square uses its area effectively without becoming sparse, decorative, or crowded."
        ),
    },
    {
        "check_id": "single_column_text_readability",
        "description": "Technical labels remain readable in a first-page single-column placement.",
    },
    {
        "check_id": "paper_figure_craft",
        "description": (
            "Typography, vector shapes, connectors, grouping, and restrained colors form a "
            "coherent publication-quality figure."
        ),
    },
    {
        "check_id": "bitmap_boundary",
        "description": (
            "The outer canvas is white and the bitmap contains no title, caption, figure number, "
            "legend, or page header."
        ),
    },
]
METHOD_FIGURE_QUALITY_SCORE_KEYS = (
    "scientific_grounding",
    "visual_argument",
    "information_density",
    "visual_hierarchy",
    "placement_readability",
)
OFFICIAL_PLOT_PALETTE = [
    "#D6404E",
    "#8DA0CB",
    "#FC8D62",
    "#66C2A5",
    "#FF9F89",
    "#8FD9C6",
    "#E6550D",
    "#2CA25F",
    "#FFB7B2",
    "#B5EAD7",
    "#E2F0CB",
    "#FFDAC1",
    "#C7CEEA",
    "#E0E0E0",
    "#F0F8FF",
    "#333333",
    "#d9d9d9",
    "#cccccc",
    "#555555",
]


def _as_dict(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return list(value) if isinstance(value, list) else []


def _as_text(value: Any, default: str = "") -> str:
    text = str(value or default).strip()
    return text or default


def _configured_attempt_budget(
    attribute_name: str,
    *,
    default: int,
    minimum: int,
) -> int:
    raw_value = getattr(PaperConfig, attribute_name, default)
    try:
        value = int(raw_value)
    except (TypeError, ValueError):
        value = default
    return max(minimum, value)


def _method_figure_vlm_retry_max_attempts() -> int:
    return _configured_attempt_budget(
        "MULTIMODAL_METHOD_FIGURE_VLM_RETRY_ATTEMPTS",
        default=METHOD_FIGURE_VLM_RETRY_ATTEMPTS_DEFAULT,
        minimum=1,
    )


def _method_figure_vlm_review_model_candidates(primary_model: str) -> list[str]:
    candidates: list[str] = []
    seen: set[str] = set()
    configured = [
        primary_model,
        *_as_list(getattr(PaperConfig, "MULTIMODAL_MODEL_VLM_FALLBACKS", [])),
    ]
    for raw_model in configured:
        candidate = _as_text(raw_model)
        lowered = candidate.lower()
        if not candidate or lowered in seen:
            continue
        if candidate != primary_model:
            try:
                if not model_supports_images(candidate):
                    continue
            except Exception:
                continue
        seen.add(lowered)
        candidates.append(candidate)
    return candidates or [primary_model]


def _method_figure_vlm_request_timeout() -> tuple[float, float]:
    try:
        connect_timeout = float(
            getattr(
                PaperConfig,
                "MULTIMODAL_METHOD_FIGURE_VLM_CONNECT_TIMEOUT_SECONDS",
                60,
            )
        )
    except (TypeError, ValueError):
        connect_timeout = 60.0
    try:
        read_timeout = float(
            getattr(
                PaperConfig,
                "MULTIMODAL_METHOD_FIGURE_VLM_READ_TIMEOUT_SECONDS",
                180,
            )
        )
    except (TypeError, ValueError):
        read_timeout = 180.0
    connect_timeout = max(1.0, connect_timeout)
    read_timeout = max(connect_timeout, read_timeout)
    return connect_timeout, read_timeout


def _method_figure_review_max_repair_attempts() -> int:
    return _configured_attempt_budget(
        "MULTIMODAL_METHOD_FIGURE_REVIEW_REPAIR_ATTEMPTS",
        default=METHOD_FIGURE_REVIEW_REPAIR_ATTEMPTS_DEFAULT,
        minimum=0,
    )


def _method_figure_review_max_total_attempts() -> int:
    return 1 + _method_figure_review_max_repair_attempts()


def _managed_image_review_max_repair_attempts() -> int:
    return _configured_attempt_budget(
        "MULTIMODAL_MANAGED_IMAGE_REVIEW_REPAIR_ATTEMPTS",
        default=MANAGED_IMAGE_REVIEW_REPAIR_ATTEMPTS_DEFAULT,
        minimum=0,
    )


def _managed_image_review_max_total_attempts() -> int:
    return 1 + _managed_image_review_max_repair_attempts()


def _ordered_unique_strings(values: list[Any]) -> list[str]:
    ordered: list[str] = []
    for value in values:
        text = _as_text(value)
        if text and text not in ordered:
            ordered.append(text)
    return ordered


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value or "").strip().lower()
    return text in {"1", "true", "yes", "y", "approved", "pass", "passed"}


def model_supports_images(model: str) -> bool:
    from core.multimodal_writeup.vlm import model_supports_images as _model_supports_images

    return _model_supports_images(model)


def create_vlm_client(model: str):
    from core.multimodal_writeup.vlm import create_client

    return create_client(model)


def get_response_from_vlm_once(*args, **kwargs):
    from core.multimodal_writeup.vlm import (
        get_response_from_vlm_once as _get_response_from_vlm_once,
    )

    return _get_response_from_vlm_once(*args, **kwargs)


def _compact_prompt_text(value: Any, *, max_chars: int) -> str:
    text = re.sub(r"\s+", " ", _as_text(value)).strip()
    if not text or len(text) <= max_chars:
        return text
    if max_chars <= 3:
        return text[:max_chars]
    return text[: max_chars - 3].rstrip() + "..."


def _compact_method_figure_brief(brief: dict[str, Any]) -> dict[str, Any]:
    reference_style_hints = _as_dict(brief.get("reference_style_hints", {}))
    compact_reference_hints = {
        "reference_dir_present": bool(reference_style_hints.get("reference_dir_present", False)),
        "reference_profile_mode": _compact_prompt_text(
            reference_style_hints.get("reference_profile_mode", ""),
            max_chars=120,
        ),
        "reference_files": [
            _compact_prompt_text(item, max_chars=120)
            for item in _as_list(reference_style_hints.get("reference_files", []))[
                :METHOD_FIGURE_REFERENCE_FILE_LIMIT
            ]
            if _as_text(item)
        ],
    }
    return {
        "paper_title": _compact_prompt_text(
            brief.get("paper_title", ""),
            max_chars=METHOD_FIGURE_TITLE_PROMPT_CHARS,
        ),
        "domain": _compact_prompt_text(brief.get("domain", "unknown"), max_chars=80),
        "hypothesis_text": _compact_prompt_text(
            brief.get("hypothesis_text", ""),
            max_chars=METHOD_FIGURE_HYPOTHESIS_PROMPT_CHARS,
        ),
        "primary_claims": [
            {
                "claim_id": _as_text(item.get("claim_id", "")),
                "claim_text": _compact_prompt_text(
                    item.get("claim_text", ""),
                    max_chars=METHOD_FIGURE_CLAIM_PROMPT_CHARS,
                ),
            }
            for item in _as_list(brief.get("primary_claims", []))
            if isinstance(item, dict)
        ],
        "planning_units": [
            {
                "artifact_unit_id": _as_text(item.get("artifact_unit_id", "")),
                "unit_kind": _as_text(item.get("unit_kind", "")),
                "target_section": _as_text(item.get("target_section", "")),
                "claim_refs": [
                    _as_text(ref)
                    for ref in _as_list(item.get("claim_refs", []))[:4]
                    if _as_text(ref)
                ],
                "evidence_refs": [
                    _as_text(ref)
                    for ref in _as_list(item.get("evidence_refs", []))[:6]
                    if _as_text(ref)
                ],
            }
            for item in _as_list(brief.get("planning_units", []))[:4]
            if isinstance(item, dict)
        ],
        "key_findings": [
            _compact_prompt_text(item, max_chars=METHOD_FIGURE_FINDING_PROMPT_CHARS)
            for item in _as_list(brief.get("key_findings", []))[:4]
            if _as_text(item)
        ],
        "codex_instruction": _compact_prompt_text(
            brief.get("codex_instruction", ""),
            max_chars=260,
        ),
        "reference_style_hints": compact_reference_hints,
    }


def _compact_motivation_figure_brief(brief: dict[str, Any]) -> dict[str, Any]:
    compact = _compact_method_figure_brief(brief)
    return {
        "paper_title": compact["paper_title"],
        "domain": compact["domain"],
        "hypothesis_text": compact["hypothesis_text"],
        "primary_claims": compact["primary_claims"][:2],
        "motivation_source_excerpts": {
            key: _compact_prompt_text(value, max_chars=520)
            for key, value in _as_dict(
                brief.get("motivation_source_excerpts", {})
            ).items()
            if _as_text(value)
        },
        "codex_instruction": compact["codex_instruction"],
        "reference_style_hints": compact["reference_style_hints"],
    }


def _normalize_string_list(value: Any) -> list[str]:
    result: list[str] = []
    for item in _as_list(value):
        text = _as_text(item)
        if text and text not in result:
            result.append(text)
    return result


def _review_adapter_string_field(value: Any) -> str:
    values = _normalize_string_list(value)
    if values:
        return "; ".join(values)
    return _as_text(value)


def _relative_to(base: Path, target: Path) -> str:
    return str(target.resolve().relative_to(base.resolve())).replace("\\", "/")


def _sha256_payload(payload: Any) -> str:
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


def _method_figure_image_local_trace_path(response_output_path: Path) -> Path:
    return Path(response_output_path).parent / "image_generation_trace.jsonl"


def _method_figure_image_local_trace_figure_id(response_output_path: Path) -> str:
    stem = re.sub(r"_attempt_[0-9]+$", "", Path(response_output_path).stem)
    managed_prefix = "codex_managed_image_"
    managed_suffix = "_image_response"
    if stem.startswith(managed_prefix) and stem.endswith(managed_suffix):
        figure_id = stem[len(managed_prefix) : -len(managed_suffix)]
        if figure_id:
            return figure_id
    if stem.startswith("codex_method_figure_image"):
        return "main_method_overview"
    return safe_stage_name(stem) or "unknown_figure"


def _append_method_figure_image_local_trace_event(
    *,
    trace_path: Path,
    event: dict[str, Any],
) -> tuple[dict[str, Any], str]:
    try:
        with _METHOD_FIGURE_IMAGE_TRACE_LOCK:
            trace_path.parent.mkdir(parents=True, exist_ok=True)
            sequence = 1
            if trace_path.is_file():
                with trace_path.open("r", encoding="utf-8") as trace_file:
                    sequence += sum(1 for line in trace_file if line.strip())
            record = {
                "schema_version": METHOD_FIGURE_IMAGE_LOCAL_TRACE_SCHEMA_VERSION,
                "sequence": sequence,
                "occurred_at": utc_now_iso(),
                **event,
            }
            with trace_path.open("a", encoding="utf-8", newline="\n") as trace_file:
                trace_file.write(json.dumps(record, ensure_ascii=False, sort_keys=True))
                trace_file.write("\n")
                trace_file.flush()
        return record, ""
    except OSError as exc:
        return {}, f"{type(exc).__name__}: {exc}"


def _start_method_figure_image_local_trace(
    *,
    response_output_path: Path,
    operation: str,
    endpoint_url: str,
    prompt_text: str,
    request_payload: dict[str, Any],
) -> dict[str, Any]:
    trace_path = _method_figure_image_local_trace_path(response_output_path)
    local_call_id = f"image_call_{uuid.uuid4().hex}"
    trace_context: dict[str, Any] = {
        "local_call_id": local_call_id,
        "trace_path": str(trace_path),
        "figure_id": _method_figure_image_local_trace_figure_id(response_output_path),
        "operation": _as_text(operation, default="generation"),
        "service_task_id": "",
        "_started_perf_counter": time.perf_counter(),
    }
    record, trace_error = _append_method_figure_image_local_trace_event(
        trace_path=trace_path,
        event={
            "event_type": "submitted",
            "local_call_id": local_call_id,
            "figure_id": trace_context["figure_id"],
            "operation": trace_context["operation"],
            "endpoint_url": _as_text(endpoint_url),
            "response_output_path": str(response_output_path),
            "request_payload_keys": sorted(str(key) for key in request_payload),
            "request_payload_sha256": _sha256_payload(request_payload),
            "prompt_sha256": hashlib.sha256(prompt_text.encode("utf-8")).hexdigest(),
        },
    )
    if record:
        trace_context["submission_sequence"] = record["sequence"]
    if trace_error:
        trace_context["trace_error"] = trace_error
    return trace_context


def _finish_method_figure_image_local_trace(
    *,
    result: dict[str, Any],
    trace_context: dict[str, Any],
) -> dict[str, Any]:
    started_perf_counter = trace_context.pop("_started_perf_counter", None)
    if isinstance(started_perf_counter, (int, float)):
        result["elapsed_ms"] = round(
            max(0.0, (time.perf_counter() - float(started_perf_counter)) * 1000.0),
            3,
        )
    trace_path_text = _as_text(trace_context.get("trace_path", ""))
    if not trace_path_text:
        return result
    async_poll = _as_dict(result.get("async_poll", {}))
    service_task_id = _as_text(
        trace_context.get("service_task_id", "") or async_poll.get("task_id", "")
    )
    trace_context["service_task_id"] = service_task_id
    record, trace_error = _append_method_figure_image_local_trace_event(
        trace_path=Path(trace_path_text),
        event={
            "event_type": "resolved",
            "local_call_id": _as_text(trace_context.get("local_call_id", "")),
            "figure_id": _as_text(trace_context.get("figure_id", "")),
            "operation": _as_text(trace_context.get("operation", "")),
            "service_task_id": service_task_id,
            "schema_valid": bool(result.get("schema_valid", False)),
            "execution_status": _as_text(result.get("execution_status", "")),
            "validation_error": _as_text(result.get("validation_error", "")),
            "final_output_present": bool(result.get("final_output_present", False)),
            "response_output_path": _as_text(result.get("response_output_path", "")),
            "elapsed_ms": float(result.get("elapsed_ms", 0.0) or 0.0),
        },
    )
    local_trace = _as_dict(result.get("local_trace", {}))
    local_trace.update(trace_context)
    if record:
        local_trace["resolution_sequence"] = record["sequence"]
    if trace_error:
        local_trace["trace_error"] = trace_error
    result["local_trace"] = local_trace
    return result


def _archive_method_figure_image_local_version(
    *,
    source_path: Path,
    trace_context: dict[str, Any],
    label: str,
) -> tuple[str, str]:
    trace_path_text = _as_text(trace_context.get("trace_path", ""))
    local_call_id = _as_text(trace_context.get("local_call_id", ""))
    if not trace_path_text or not local_call_id:
        return "", "method_figure_image_local_trace_context_missing"
    try:
        source = Path(source_path)
        if not source.is_file():
            return "", "method_figure_image_local_version_source_missing"
        archive_dir = (
            Path(trace_path_text).parent
            / "image_generation_versions"
            / safe_stage_name(
                _as_text(trace_context.get("figure_id", ""), default="unknown_figure")
            )
        )
        archive_dir.mkdir(parents=True, exist_ok=True)
        archive_path = (
            archive_dir
            / f"{local_call_id}_{safe_stage_name(label)}{source.suffix.lower()}"
        )
        shutil.copy2(source, archive_path)
        return str(archive_path), ""
    except OSError as exc:
        return "", (
            "method_figure_image_local_version_archive_failed: "
            f"{type(exc).__name__}: {exc}"
        )


def _promote_method_figure_image_candidate_with_local_history(
    *,
    candidate_output_path: Path,
    output_path: Path,
    execution_result: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    trace_context = _as_dict(execution_result.get("local_trace", {}))
    if not trace_context:
        try:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            candidate_output_path.replace(output_path)
        except Exception as exc:
            return f"method_figure_image_asset_promotion_failed: {exc}", {}
        return "", {}

    selected_archive_path, selected_archive_error = _archive_method_figure_image_local_version(
        source_path=candidate_output_path,
        trace_context=trace_context,
        label="selected",
    )
    if selected_archive_error:
        return selected_archive_error, {}
    superseded_archive_path = ""
    if output_path.is_file():
        superseded_archive_path, superseded_archive_error = (
            _archive_method_figure_image_local_version(
                source_path=output_path,
                trace_context=trace_context,
                label="superseded",
            )
        )
        if superseded_archive_error:
            return superseded_archive_error, {}
    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        candidate_output_path.replace(output_path)
    except Exception as exc:
        return f"method_figure_image_asset_promotion_failed: {exc}", {}

    selected_record, trace_error = _append_method_figure_image_local_trace_event(
        trace_path=Path(_as_text(trace_context.get("trace_path", ""))),
        event={
            "event_type": "selected",
            "local_call_id": _as_text(trace_context.get("local_call_id", "")),
            "figure_id": _as_text(trace_context.get("figure_id", "")),
            "operation": _as_text(trace_context.get("operation", "")),
            "service_task_id": _as_text(trace_context.get("service_task_id", "")),
            "selected_output_path": str(output_path),
            "selected_asset_archive_path": selected_archive_path,
            "superseded_asset_archive_path": superseded_archive_path,
        },
    )
    local_trace = _as_dict(execution_result.get("local_trace", {}))
    local_trace["selected_asset_archive_path"] = selected_archive_path
    local_trace["superseded_asset_archive_path"] = superseded_archive_path
    if selected_record:
        local_trace["selected_sequence"] = selected_record["sequence"]
    if trace_error:
        local_trace["trace_error"] = trace_error
    execution_result["local_trace"] = local_trace
    return "", selected_record


def _read_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _artifact_kind_for_spec(spec: dict[str, Any]) -> str:
    explicit_kind = _as_text(spec.get("artifact_kind", "")).lower()
    if explicit_kind in _VALID_ARTIFACT_KINDS:
        return explicit_kind
    if is_table_plot_kind(
        plot_kind=_as_text(spec.get("plot_kind", "")),
        style_name=_as_text(spec.get("style", "")),
    ):
        return "table"
    return "figure"


def _artifact_kind_for_card(card: dict[str, Any]) -> str:
    explicit_kind = _as_text(card.get("artifact_kind", "")).lower()
    if explicit_kind in _VALID_ARTIFACT_KINDS:
        return explicit_kind
    return _artifact_kind_for_spec(card)


def _review_status_is_approved(review_status: str) -> bool:
    return _as_text(review_status).startswith("approved")


def _visual_gate_mode() -> str:
    return _as_text(
        getattr(PaperConfig, "MULTIMODAL_VISUAL_GATE_MODE", "strict"),
        default="strict",
    ).lower()


def _visual_gate_repeated_blocker_should_stop(
    *,
    attempt_index: int,
    max_total_attempts: int,
) -> bool:
    return not (
        _visual_gate_mode() == "loose"
        and int(attempt_index) < int(max_total_attempts)
    )


def _method_figure_backend_is_png_only(asset_generation_backend: str) -> bool:
    return _as_text(asset_generation_backend) in METHOD_FIGURE_PNG_ONLY_BACKENDS


def _asset_semantics_for_visual_artifact(
    *,
    artifact_kind: str,
    asset_paths: dict[str, Any],
) -> dict[str, Any]:
    normalized_paths = {
        str(key or "").strip(): _as_text(value)
        for key, value in _as_dict(asset_paths).items()
        if str(key or "").strip() and _as_text(value)
    }
    if artifact_kind == "table":
        return {
            "canonical_asset_path": normalized_paths.get("latex_path", ""),
            "data_asset_path": normalized_paths.get("csv_path", ""),
            "preview_asset_path": normalized_paths.get("png_path", ""),
            "editable_sidecar_path": "",
            "asset_semantics": {
                "canonical_asset": "latex_path",
                "data_asset": "csv_path",
                "preview_asset": "png_path",
                "editable_sidecar": "",
                "canonical_asset_format": "tex",
                "preview_asset_format": "png",
            },
        }
    return {
        "canonical_asset_path": normalized_paths.get("pdf_path", ""),
        "data_asset_path": normalized_paths.get("csv_path", "")
        or normalized_paths.get("json_path", ""),
        "preview_asset_path": normalized_paths.get("png_path", ""),
        "editable_sidecar_path": normalized_paths.get("svg_path", ""),
        "asset_semantics": {
            "canonical_asset": "pdf_path",
            "data_asset": "csv_path" if normalized_paths.get("csv_path") else "json_path",
            "preview_asset": "png_path",
            "editable_sidecar": "svg_path",
            "canonical_asset_format": "pdf",
            "preview_asset_format": "png",
        },
    }


def _png_pdf_sidecar_for_asset(
    *,
    project_dir: Path,
    png_rel_path: str,
) -> str:
    if not _HAS_PIL or Image is None:
        return ""
    png_path_text = _as_text(png_rel_path)
    if not png_path_text or Path(png_path_text).suffix.lower() != ".png":
        return ""
    project_root = Path(project_dir).resolve()
    png_path = (project_root / png_path_text).resolve()
    if project_root not in (png_path, *png_path.parents):
        return ""
    if not png_path.exists() or not png_path.is_file():
        return ""
    pdf_rel_path = Path(png_path_text).with_suffix(".pdf").as_posix()
    pdf_path = (project_root / pdf_rel_path).resolve()
    if project_root not in (pdf_path, *pdf_path.parents):
        return ""
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = pdf_path.with_name(pdf_path.name + ".tmp")
    try:
        with Image.open(png_path) as image:
            image.convert("RGB").save(tmp_path, format="PDF", resolution=300.0)
        tmp_path.replace(pdf_path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        return ""
    return pdf_rel_path if pdf_path.exists() and pdf_path.stat().st_size > 0 else ""


def _asset_paths_with_png_pdf_sidecar(
    *,
    project_dir: Path,
    asset_paths: dict[str, Any],
) -> dict[str, Any]:
    updated = {
        str(key): _as_text(value)
        for key, value in _as_dict(asset_paths).items()
        if str(key).strip() and _as_text(value)
    }
    if _as_text(updated.get("pdf_path", "")):
        return updated
    pdf_rel_path = _png_pdf_sidecar_for_asset(
        project_dir=project_dir,
        png_rel_path=_as_text(updated.get("png_path", "")),
    )
    if pdf_rel_path:
        updated["pdf_path"] = pdf_rel_path
    return updated


def _materialize_png_pdf_sidecars_for_figure_manifest(
    *,
    project_dir: Path,
    figure_manifest_payload: dict[str, Any],
) -> dict[str, Any]:
    payload = dict(figure_manifest_payload)
    render_log: list[Any] = []
    for item in _as_list(payload.get("render_log", [])):
        if not isinstance(item, dict):
            render_log.append(item)
            continue
        row = dict(item)
        row["asset_paths"] = _asset_paths_with_png_pdf_sidecar(
            project_dir=project_dir,
            asset_paths=_as_dict(row.get("asset_paths", {})),
        )
        semantics = _asset_semantics_for_visual_artifact(
            artifact_kind=_as_text(row.get("artifact_kind", "figure"), default="figure"),
            asset_paths=_as_dict(row.get("asset_paths", {})),
        )
        for key in (
            "canonical_asset_path",
            "data_asset_path",
            "preview_asset_path",
            "editable_sidecar_path",
        ):
            if not _as_text(row.get(key, "")):
                row[key] = semantics[key]
        merged_semantics = _as_dict(row.get("asset_semantics", {}))
        for key, value in _as_dict(semantics.get("asset_semantics", {})).items():
            if not _as_text(merged_semantics.get(key, "")):
                merged_semantics[key] = value
        row["asset_semantics"] = merged_semantics
        render_log.append(row)
    payload["render_log"] = render_log
    return payload


def _merge_declared_asset_semantics(
    inferred: dict[str, Any],
    declared: dict[str, Any],
) -> dict[str, Any]:
    merged = dict(inferred)
    declared_payload = _as_dict(declared)
    for key in (
        "canonical_asset_path",
        "data_asset_path",
        "preview_asset_path",
        "editable_sidecar_path",
    ):
        declared_value = _as_text(declared_payload.get(key, ""))
        if declared_value:
            merged[key] = declared_value
    declared_semantics = _as_dict(declared_payload.get("asset_semantics", {}))
    if declared_semantics:
        merged_semantics = _as_dict(merged.get("asset_semantics", {}))
        merged_semantics.update(declared_semantics)
        merged["asset_semantics"] = merged_semantics
    return merged


def validate_artifact_visual_qa_payload(
    payload: dict[str, Any],
    *,
    error_prefix: str,
) -> None:
    if (
        _as_text(payload.get("schema_version", ""))
        != PAPER_STAGE_V2_ARTIFACT_VISUAL_QA_SCHEMA_VERSION
    ):
        raise RuntimeError(f"{error_prefix}:schema_version")
    if _as_text(payload.get("subflow_id", "")) != "artifact_preparation":
        raise RuntimeError(f"{error_prefix}:subflow_id")
    if (
        _as_text(payload.get("canonical_owner_subflow_id", ""))
        != "artifact_preparation"
    ):
        raise RuntimeError(f"{error_prefix}:canonical_owner_subflow_id")
    if (
        _as_text(payload.get("compatibility_source_subflow_id", ""))
        != "artifact_plan_local_plotting"
    ):
        raise RuntimeError(f"{error_prefix}:compatibility_source_subflow_id")
    if (
        _as_text(payload.get("canonical_internal_step_id", ""))
        != "artifact_preparation_review_advisory"
    ):
        raise RuntimeError(f"{error_prefix}:canonical_internal_step_id")
    expected_count = int(payload.get("expected_visual_artifact_count", 0) or 0)
    if expected_count <= 0:
        raise RuntimeError(f"{error_prefix}:expected_visual_artifact_count")
    visual_artifacts = _as_list(payload.get("visual_artifacts", []))
    if not visual_artifacts:
        raise RuntimeError(f"{error_prefix}:visual_artifacts")
    if expected_count != len(visual_artifacts):
        raise RuntimeError(f"{error_prefix}:visual_artifact_count_mismatch")
    reviewed_count = int(payload.get("reviewed_visual_artifact_count", 0) or 0)
    if reviewed_count != len(visual_artifacts):
        raise RuntimeError(f"{error_prefix}:reviewed_visual_artifact_count")
    seen_ids: set[str] = set()
    derived_blocking_ids: list[str] = []
    for index, artifact in enumerate(visual_artifacts):
        if not isinstance(artifact, dict):
            raise RuntimeError(f"{error_prefix}:visual_artifacts[{index}]")
        artifact_id = _as_text(artifact.get("artifact_id", ""))
        if not artifact_id:
            raise RuntimeError(f"{error_prefix}:artifact_id")
        if artifact_id in seen_ids:
            raise RuntimeError(f"{error_prefix}:duplicate_artifact_id")
        seen_ids.add(artifact_id)
        if _as_text(artifact.get("artifact_kind", "")).lower() not in _VALID_ARTIFACT_KINDS:
            raise RuntimeError(f"{error_prefix}:artifact_kind")
        if _as_text(artifact.get("role", "")).lower() not in _VALID_VISUAL_ROLES:
            raise RuntimeError(f"{error_prefix}:role")
        if not _as_text(artifact.get("review_status", "")):
            raise RuntimeError(f"{error_prefix}:review_status")
        if "qa_gate_required" not in artifact:
            raise RuntimeError(f"{error_prefix}:qa_gate_required")
        if "approved" not in artifact:
            raise RuntimeError(f"{error_prefix}:approved")
        approved = bool(artifact.get("approved", False))
        if approved != _review_status_is_approved(_as_text(artifact.get("review_status", ""))):
            raise RuntimeError(f"{error_prefix}:approved_review_status_mismatch")
        if bool(artifact.get("qa_gate_required", False)) and not approved:
            derived_blocking_ids.append(artifact_id)
    qa_gate_blocking_ids = _as_list(payload.get("qa_gate_blocking_ids", []))
    for artifact_id in qa_gate_blocking_ids:
        if _as_text(artifact_id) not in seen_ids:
            raise RuntimeError(f"{error_prefix}:qa_gate_blocking_ids")
    if _normalize_string_list(qa_gate_blocking_ids) != derived_blocking_ids:
        raise RuntimeError(f"{error_prefix}:qa_gate_blocking_ids_mismatch")
    derived_summary_lists = {
        "approved_main_figure_ids": [
            _as_text(item.get("artifact_id", ""))
            for item in visual_artifacts
            if isinstance(item, dict)
            and bool(item.get("approved", False))
            and _as_text(item.get("artifact_kind", "")).lower() == "figure"
            and _as_text(item.get("role", "")).lower() == "main"
        ],
        "approved_appendix_figure_ids": [
            _as_text(item.get("artifact_id", ""))
            for item in visual_artifacts
            if isinstance(item, dict)
            and bool(item.get("approved", False))
            and _as_text(item.get("artifact_kind", "")).lower() == "figure"
            and _as_text(item.get("role", "")).lower() == "appendix"
        ],
        "approved_main_table_ids": [
            _as_text(item.get("artifact_id", ""))
            for item in visual_artifacts
            if isinstance(item, dict)
            and bool(item.get("approved", False))
            and _as_text(item.get("artifact_kind", "")).lower() == "table"
            and _as_text(item.get("role", "")).lower() == "main"
        ],
        "approved_appendix_table_ids": [
            _as_text(item.get("artifact_id", ""))
            for item in visual_artifacts
            if isinstance(item, dict)
            and bool(item.get("approved", False))
            and _as_text(item.get("artifact_kind", "")).lower() == "table"
            and _as_text(item.get("role", "")).lower() == "appendix"
        ],
        "blocked_visual_ids": [
            _as_text(item.get("artifact_id", ""))
            for item in visual_artifacts
            if isinstance(item, dict) and not bool(item.get("approved", False))
        ],
    }
    for field_name, derived_values in derived_summary_lists.items():
        if _normalize_string_list(payload.get(field_name, [])) != derived_values:
            raise RuntimeError(f"{error_prefix}:{field_name}_mismatch")


def validate_artifact_visual_qa_against_paper_figure_data(
    *,
    paper_figure_data_payload: dict[str, Any],
    artifact_visual_qa_payload: dict[str, Any],
    error_prefix: str,
) -> None:
    validate_artifact_visual_qa_payload(
        artifact_visual_qa_payload,
        error_prefix=error_prefix,
    )
    expected_specs = _expected_visual_artifact_specs(paper_figure_data_payload)
    actual_rows = {
        _as_text(item.get("artifact_id", "")): item
        for item in _as_list(artifact_visual_qa_payload.get("visual_artifacts", []))
        if isinstance(item, dict) and _as_text(item.get("artifact_id", ""))
    }
    expected_ids = list(expected_specs.keys())
    actual_ids = list(actual_rows.keys())
    if expected_ids != actual_ids:
        raise RuntimeError(f"{error_prefix}:artifact_id_coverage_mismatch")
    for artifact_id, expected_spec in expected_specs.items():
        actual_row = _as_dict(actual_rows.get(artifact_id, {}))
        if not actual_row:
            raise RuntimeError(f"{error_prefix}:missing_artifact_id")
        if _as_text(actual_row.get("artifact_kind", "")).lower() != _as_text(
            expected_spec.get("artifact_kind", "")
        ).lower():
            raise RuntimeError(f"{error_prefix}:artifact_kind_mismatch")
        if _as_text(actual_row.get("role", "")).lower() != _as_text(
            expected_spec.get("role", "")
        ).lower():
            raise RuntimeError(f"{error_prefix}:role_mismatch")
        if _as_text(actual_row.get("section_key", "")) != _as_text(
            expected_spec.get("section_key", "")
        ):
            raise RuntimeError(f"{error_prefix}:section_key_mismatch")
        if _normalize_string_list(actual_row.get("claim_ids", [])) != _normalize_string_list(
            expected_spec.get("claim_ids", [])
        ):
            raise RuntimeError(f"{error_prefix}:claim_ids_mismatch")
        if _normalize_string_list(
            actual_row.get("data_source_ids", [])
        ) != _normalize_string_list(expected_spec.get("data_source_ids", [])):
            raise RuntimeError(f"{error_prefix}:data_source_ids_mismatch")
        if bool(actual_row.get("qa_gate_required", False)) != bool(
            expected_spec.get("qa_gate_required", False)
        ):
            raise RuntimeError(f"{error_prefix}:qa_gate_required_mismatch")


def validate_artifact_visual_qa_assets(
    *,
    project_dir: Path,
    artifact_visual_qa_payload: dict[str, Any],
    error_prefix: str,
) -> None:
    validate_artifact_visual_qa_payload(
        artifact_visual_qa_payload,
        error_prefix=error_prefix,
    )
    project_root = project_dir.resolve()
    for artifact in _as_list(artifact_visual_qa_payload.get("visual_artifacts", [])):
        if not isinstance(artifact, dict) or not bool(artifact.get("approved", False)):
            continue
        artifact_id = _as_text(artifact.get("artifact_id", ""))
        figure_path = _as_text(artifact.get("figure_path", ""))
        asset_paths = _as_dict(artifact.get("asset_paths", {}))
        png_path = _as_text(asset_paths.get("png_path", ""))
        if figure_path and png_path and figure_path != png_path:
            raise RuntimeError(f"{error_prefix}:visual_asset_path_mismatch:{artifact_id}")
        visual_asset_path = figure_path or png_path
        if not visual_asset_path:
            raise RuntimeError(f"{error_prefix}:visual_asset_path_missing:{artifact_id}")
        visual_asset = (project_dir / visual_asset_path).resolve()
        if project_root not in (visual_asset, *visual_asset.parents):
            raise RuntimeError(
                f"{error_prefix}:visual_asset_path_outside_project:{artifact_id}"
            )
        if not visual_asset.exists():
            raise RuntimeError(
                f"{error_prefix}:visual_asset_path_missing_on_disk:{artifact_id}"
            )
        if not visual_asset.is_file():
            raise RuntimeError(
                f"{error_prefix}:visual_asset_path_not_file:{artifact_id}"
            )
        for asset_key, relative_path in asset_paths.items():
            normalized_path = _as_text(relative_path)
            if not normalized_path:
                continue
            resolved_path = (project_dir / normalized_path).resolve()
            if project_root not in (resolved_path, *resolved_path.parents):
                raise RuntimeError(
                    f"{error_prefix}:declared_asset_outside_project:{artifact_id}:{asset_key}"
                )
            if not resolved_path.exists():
                raise RuntimeError(
                    f"{error_prefix}:declared_asset_missing_on_disk:{artifact_id}:{asset_key}"
                )
            if not resolved_path.is_file():
                raise RuntimeError(
                    f"{error_prefix}:declared_asset_not_file:{artifact_id}:{asset_key}"
                )
        for semantic_key in (
            "canonical_asset_path",
            "data_asset_path",
            "preview_asset_path",
            "editable_sidecar_path",
        ):
            semantic_path = _as_text(artifact.get(semantic_key, ""))
            if not semantic_path:
                continue
            if semantic_path not in {_as_text(value) for value in asset_paths.values()}:
                raise RuntimeError(
                    f"{error_prefix}:semantic_asset_not_declared:{artifact_id}:{semantic_key}"
                )
        if _as_text(artifact.get("artifact_kind", "")).lower() == "table":
            _validate_approved_table_visual_asset(
                project_dir=project_dir,
                artifact=artifact,
                error_prefix=error_prefix,
            )


def _validate_approved_table_visual_asset(
    *,
    project_dir: Path,
    artifact: dict[str, Any],
    error_prefix: str,
) -> None:
    artifact_id = _as_text(artifact.get("artifact_id", ""))
    canonical_asset_path = _as_text(artifact.get("canonical_asset_path", ""))
    data_asset_path = _as_text(artifact.get("data_asset_path", ""))
    if not canonical_asset_path.endswith(".tex"):
        raise RuntimeError(f"{error_prefix}:table_canonical_asset_not_tex:{artifact_id}")
    if not data_asset_path.endswith(".csv"):
        raise RuntimeError(f"{error_prefix}:table_data_asset_not_csv:{artifact_id}")
    csv_path = (project_dir / data_asset_path).resolve()
    if not _csv_table_has_content(csv_path):
        raise RuntimeError(f"{error_prefix}:table_data_asset_placeholder_only:{artifact_id}")


def _csv_table_has_content(path: Path) -> bool:
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.reader(handle))
    except OSError:
        return False
    body_rows = rows[1:] if rows else []
    if not body_rows:
        return False
    for row in body_rows:
        for cell in row:
            normalized = str(cell or "").strip()
            if normalized and normalized not in {"--", "-", "n/a", "N/A"}:
                return True
    return False


def _coerce_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return float(value)
    if isinstance(value, (int, float)):
        return float(value)
    try:
        text = str(value).strip()
        if not text:
            return None
        return float(text)
    except Exception:
        return None


def _explicit_metric_direction(value: Any) -> str:
    if isinstance(value, dict):
        for key in (
            "objective_direction",
            "metric_direction",
            "optimization_direction",
            "direction",
        ):
            resolved = _explicit_metric_direction(value.get(key))
            if resolved:
                return resolved
        if isinstance(value.get("higher_is_better"), bool):
            return "higher_is_better" if value["higher_is_better"] else "lower_is_better"
        if isinstance(value.get("lower_is_better"), bool):
            return "lower_is_better" if value["lower_is_better"] else "higher_is_better"
        return ""
    normalized = _as_text(value).lower().replace("-", "_").replace(" ", "_")
    if normalized in {"higher_is_better", "maximize", "max", "higher", "larger"}:
        return "higher_is_better"
    if normalized in {"lower_is_better", "minimize", "min", "lower", "smaller"}:
        return "lower_is_better"
    return ""


def _metric_direction(metric_name: str, explicit_direction: Any = "") -> str:
    explicit = _explicit_metric_direction(explicit_direction)
    if explicit:
        return explicit
    normalized = _as_text(metric_name).lower()
    if any(token in normalized for token in ("loss", "error", "mae", "mse", "rmse")):
        return "lower_is_better"
    return "higher_is_better"


def _metric_direction_from_payloads(metric_name: str, *payloads: dict[str, Any]) -> str:
    for payload in payloads:
        explicit = _explicit_metric_direction(payload)
        if explicit:
            return explicit
    return _metric_direction(metric_name)


def _metric_unit(metric_name: str, explicit_unit: Any = "") -> str:
    unit_text = _as_text(explicit_unit)
    if unit_text:
        return unit_text
    normalized = _as_text(metric_name).lower()
    if "loss" in normalized:
        return "loss"
    return "score"


def _metric_label(metric_name: str) -> str:
    normalized = _as_text(metric_name)
    if not normalized:
        return "Metric"
    text = normalized.replace("_", " ")
    generic_replacements = {
        "auc": "AUC",
        "f1": "F1",
        "mae": "MAE",
        "mse": "MSE",
        "rmse": "RMSE",
    }
    lowered = text.lower()
    for source, target in generic_replacements.items():
        if lowered == source:
            return target
    return text[:1].upper() + text[1:]


def _compact_plot_label(value: Any, *, default: str = "evaluation") -> str:
    text = _as_text(value, default=default)
    text = re.sub(r"[_\-]+", " ", text)
    text = re.sub(r"\bv\d+\b", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return default
    return text[:36]


def _planner_decisions(unit: dict[str, Any]) -> dict[str, Any]:
    return _as_dict(unit.get("planner_decisions", {}))


def _planner_table_column_policy(unit: dict[str, Any]) -> str:
    return _as_text(
        _planner_decisions(unit).get(
            "table_column_policy",
            "planner_selects_columns_from_evidence_payload",
        )
    )


def _planner_table_columns(
    unit: dict[str, Any],
    *,
    default_columns: list[str],
) -> list[str]:
    decisions = _planner_decisions(unit)
    policy = _planner_table_column_policy(unit)
    explicit_columns = [
        _as_text(item)
        for item in _as_list(decisions.get("table_columns", []))
        if _as_text(item)
    ]
    if policy in {
        "planner_selects_columns_from_evidence_payload",
        "compact_metric_comparison_columns",
        "appendix_reproducibility_columns",
    }:
        return explicit_columns or list(default_columns)
    if policy == "full_metric_comparison_columns":
        return explicit_columns or [
            "cohort",
            "baseline",
            "model",
            "delta",
            "metric_name",
            "evidence_id",
        ]
    return list(default_columns)


def _planner_label_compression_policy(unit: dict[str, Any]) -> str:
    return _as_text(
        _planner_decisions(unit).get(
            "label_compression_policy",
            "planner_controls_human_readable_labels",
        )
    )


def _planner_visual_form_policy(
    unit: dict[str, Any],
    *,
    default: str = "paired_bar_delta",
) -> str:
    return _as_text(_planner_decisions(unit).get("visual_form_policy", ""), default=default)


def _visual_contract_for_policy(
    visual_form_policy: str,
    *,
    default_plot_kind: str,
    default_style: str,
) -> dict[str, str]:
    policy = _as_text(visual_form_policy)
    if policy == "no_plot":
        return {"plot_kind": "no_plot", "style": "no_plot"}
    mapping = {
        "paired_bar_delta": {"plot_kind": "paired_bar", "style": "bar_paired_delta"},
        "horizontal_bar_delta": {
            "plot_kind": "grouped_bar",
            "style": "bar_horizontal_delta",
        },
        "grouped_bar": {"plot_kind": "grouped_bar", "style": "bar_grouped_hatch"},
        "line_trend": {"plot_kind": "training_curve", "style": "line_loss_with_inset"},
    }
    return dict(
        mapping.get(
            policy,
            {"plot_kind": default_plot_kind, "style": default_style},
        )
    )


def _apply_label_policy(value: Any, *, policy: str, default: str = "evaluation") -> str:
    if policy == "preserve_evidence_metric_names":
        return _as_text(value, default=default)
    return _compact_plot_label(value, default=default)


def _planner_decision_payload(unit: dict[str, Any]) -> dict[str, Any]:
    decisions = _planner_decisions(unit)
    if not decisions:
        return {}
    payload = {
        "schema_version": _as_text(decisions.get("schema_version", "")),
        "artifact_choice": _as_text(decisions.get("artifact_choice", "")),
        "main_vs_appendix_placement": _as_text(
            decisions.get("main_vs_appendix_placement", "")
        ),
        "visual_form_policy": _as_text(decisions.get("visual_form_policy", "")),
        "table_column_policy": _as_text(decisions.get("table_column_policy", "")),
        "table_columns": [
            _as_text(item)
            for item in _as_list(decisions.get("table_columns", []))
            if _as_text(item)
        ],
        "label_compression_policy": _as_text(
            decisions.get("label_compression_policy", "")
        ),
        "revision_hint_policy": _as_text(decisions.get("revision_hint_policy", "")),
    }
    return {key: value for key, value in payload.items() if value not in ("", [])}


def _ablation_effect_metric(payload: dict[str, Any]) -> tuple[str, float | None]:
    metric_base = _as_text(payload.get("metric_name", "metric"))
    for key in ("delta", "metric_delta"):
        value = _coerce_float(payload.get(key))
        if value is None:
            continue
        if key == "delta" and metric_base:
            return f"{metric_base}_delta", value
        return key, value
    for key, value in payload.items():
        if key in {
            "component",
            "ablation_name",
            "notes",
            "baseline_metric_value",
            "variant_metric_value",
        }:
            continue
        if key.startswith(("baseline_", "variant_")):
            continue
        numeric_value = _coerce_float(value)
        if numeric_value is not None:
            return _as_text(key), numeric_value
    return "", None


def _find_primary_claims(claim_graph: dict[str, Any], limit: int = 3) -> list[dict[str, Any]]:
    claims = [
        claim
        for claim in _as_list(claim_graph.get("claims", []))
        if isinstance(claim, dict) and _as_text(claim.get("claim_text", ""))
    ]
    return claims[:limit]


def _evidence_lookup(registry: dict[str, Any]) -> dict[str, dict[str, Any]]:
    lookup: dict[str, dict[str, Any]] = {}
    for item in _as_list(registry.get("evidence_items", [])):
        if not isinstance(item, dict):
            continue
        evidence_id = _as_text(item.get("evidence_id", ""))
        if evidence_id:
            lookup[evidence_id] = item
    return lookup


def _planning_units(artifact_plan: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        item
        for item in _as_list(artifact_plan.get("planning_units", []))
        if isinstance(item, dict)
    ]


def _planning_unit_lookup(artifact_plan: dict[str, Any]) -> dict[str, dict[str, Any]]:
    units: dict[str, dict[str, Any]] = {}
    for item in _planning_units(artifact_plan):
        unit_id = _as_text(item.get("artifact_unit_id", ""))
        if unit_id:
            units[unit_id] = item
    return units


def _placement_policy(unit: dict[str, Any]) -> str:
    return _as_text(unit.get("placement_policy", ""))


def _policy_allows_main_text(unit: dict[str, Any]) -> bool:
    return _placement_policy(unit) == "must_keep_main_text"


def _policy_allows_appendix(unit: dict[str, Any]) -> bool:
    return _placement_policy(unit) == "appendix_allowed"


def _variant_metric_rows(registry: dict[str, Any]) -> list[dict[str, Any]]:
    evidence_items = [
        item
        for item in _as_list(registry.get("evidence_items", []))
        if isinstance(item, dict) and item.get("evidence_type") == "final_metric"
    ]
    by_metric: dict[str, dict[str, dict[str, Any]]] = {}
    for item in evidence_items:
        metric_name = _as_text(_as_dict(item.get("payload", {})).get("metric_name", ""))
        if not metric_name:
            continue
        if metric_name.startswith("baseline_"):
            root_name = metric_name.removeprefix("baseline_")
            by_metric.setdefault(root_name, {})["baseline"] = item
        else:
            by_metric.setdefault(metric_name, {})["model"] = item

    rows: list[dict[str, Any]] = []
    dataset_name = _as_text(
        _as_dict(registry.get("dataset_manifest_summary", {})).get("dataset_name", ""),
        default="exported evaluation",
    )
    for metric_name, paired in sorted(by_metric.items()):
        model_item = paired.get("model")
        baseline_item = paired.get("baseline")
        if not isinstance(model_item, dict) or not isinstance(baseline_item, dict):
            continue
        model_payload = _as_dict(model_item.get("payload", {}))
        baseline_payload = _as_dict(baseline_item.get("payload", {}))
        model_value = _coerce_float(model_item.get("value"))
        baseline_value = _coerce_float(baseline_item.get("value"))
        if model_value is None or baseline_value is None:
            continue
        explicit_unit = _as_text(model_payload.get("unit", "")) or _as_text(
            baseline_payload.get("unit", "")
        )
        rows.append(
            {
                "label": _metric_label(metric_name),
                "cohort": dataset_name,
                "metric_name": metric_name,
                "baseline_value": baseline_value,
                "model_value": model_value,
                "delta": model_value - baseline_value,
                "unit": _metric_unit(metric_name, explicit_unit=explicit_unit),
                "objective_direction": _metric_direction_from_payloads(
                    metric_name,
                    model_payload,
                    baseline_payload,
                ),
                "evidence_id": _as_text(model_item.get("evidence_id", "")),
                "baseline_evidence_id": _as_text(baseline_item.get("evidence_id", "")),
            }
        )
    return rows


def _result_table_rows(
    variant_metric_rows: list[dict[str, Any]],
    ablation_effect_rows: list[dict[str, Any]] | None = None,
    *,
    table_unit: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    label_policy = _planner_label_compression_policy(table_unit or {})
    for row in variant_metric_rows:
        if not isinstance(row, dict):
            continue
        metric_name = _as_text(row.get("metric_name", ""))
        rows.append(
            {
                "cohort": (
                    _apply_label_policy(
                        metric_name,
                        policy=label_policy,
                        default="metric",
                    )
                    if label_policy == "preserve_evidence_metric_names"
                    else _metric_label(metric_name)
                ),
                "baseline": f"{float(row.get('baseline_value', 0.0)):.4f}",
                "model": f"{float(row.get('model_value', 0.0)):.4f}",
                "delta": f"{float(row.get('delta', 0.0)):+.4f}",
                "metric_name": metric_name,
                "evidence_id": _as_text(row.get("evidence_id", "")),
            }
        )
    if rows:
        return rows

    ablation_rows = [row for row in _as_list(ablation_effect_rows) if isinstance(row, dict)]
    if not ablation_rows:
        return []
    headline_rows = [
        row
        for row in ablation_rows
        if "backbone" in _as_text(row.get("baseline_variant", "")).lower()
    ]
    if not headline_rows:
        first_component = _as_text(ablation_rows[0].get("component", ""))
        headline_rows = [
            row
            for row in ablation_rows
            if _as_text(row.get("component", "")) == first_component
        ]
    for row in headline_rows[:6]:
        baseline_value = _coerce_float(row.get("baseline_value"))
        model_value = _coerce_float(row.get("model_value"))
        delta_value = _coerce_float(row.get("delta"))
        if baseline_value is None or model_value is None or delta_value is None:
            continue
        metric_name = _as_text(row.get("metric_name", ""))
        rows.append(
            {
                "cohort": _apply_label_policy(
                    row.get("cohort", ""),
                    policy=label_policy,
                ),
                "baseline": f"{baseline_value:.4f}",
                "model": f"{model_value:.4f}",
                "delta": f"{delta_value:+.4f}",
                "metric_name": metric_name,
                "evidence_id": _as_text(row.get("evidence_id", "")),
                "comparison": _as_text(row.get("comparison", "")),
            }
        )
    return rows


def _metric_plot_rows(
    variant_metric_rows: list[dict[str, Any]],
    result_table_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    rows = [row for row in _as_list(variant_metric_rows) if isinstance(row, dict)]
    if rows:
        return rows

    fallback_rows: list[dict[str, Any]] = []
    for row in _as_list(result_table_rows):
        if not isinstance(row, dict):
            continue
        baseline_value = _coerce_float(row.get("baseline"))
        model_value = _coerce_float(row.get("model"))
        delta_value = _coerce_float(row.get("delta"))
        if baseline_value is None or model_value is None or delta_value is None:
            continue
        metric_name = _as_text(row.get("metric_name", ""), default="metric_delta")
        cohort = _as_text(row.get("cohort", ""), default=_metric_label(metric_name))
        fallback_rows.append(
            {
                "label": cohort,
                "cohort": cohort,
                "metric_name": metric_name,
                "baseline_value": baseline_value,
                "model_value": model_value,
                "delta": delta_value,
                "unit": _metric_unit(metric_name),
                "objective_direction": _metric_direction(metric_name),
                "evidence_id": _as_text(row.get("evidence_id", "")),
                **(
                    {"comparison": _as_text(row.get("comparison", ""))}
                    if _as_text(row.get("comparison", ""))
                    else {}
                ),
            }
        )
    return fallback_rows


def _ablation_effect_rows(registry: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in _as_list(registry.get("evidence_items", [])):
        if not isinstance(item, dict) or item.get("evidence_type") != "ablation_row":
            continue
        payload = _as_dict(item.get("payload", {}))
        if not payload and isinstance(item.get("value"), dict):
            payload = _as_dict(item.get("value", {}))
        metric_name, metric_value = _ablation_effect_metric(payload)
        if not metric_name or metric_value is None:
            continue
        component = _as_text(payload.get("component", payload.get("ablation_name", "")))
        cohort = _compact_plot_label(
            payload.get("dataset_name", payload.get("panel_id", payload.get("dataset_id", "")))
        )
        component_label = component.replace("_", " ")
        label = f"{component_label} ({cohort})" if cohort else component_label
        baseline_value = _coerce_float(payload.get("baseline_metric_value"))
        model_value = _coerce_float(payload.get("variant_metric_value"))
        delta_value = _coerce_float(payload.get("delta"))
        rows.append(
            {
                "label": label,
                "component": component,
                "cohort": cohort,
                "comparison": (
                    _as_text(payload.get("baseline_variant", "baseline"))
                    + " vs "
                    + _as_text(payload.get("variant", payload.get("ablation_name", "variant")))
                ),
                "metric_name": metric_name,
                "value": metric_value,
                "baseline_value": baseline_value,
                "model_value": model_value,
                "delta": delta_value if delta_value is not None else metric_value,
                "baseline_variant": _as_text(payload.get("baseline_variant", "")),
                "variant": _as_text(payload.get("variant", "")),
                "unit": _metric_unit(metric_name, explicit_unit=payload.get("unit", "")),
                "objective_direction": _metric_direction_from_payloads(
                    metric_name,
                    payload,
                ),
                "notes": _as_text(payload.get("notes", "")),
                "evidence_id": _as_text(item.get("evidence_id", "")),
            }
        )
    return rows


def _training_curve_rows(registry: dict[str, Any]) -> list[dict[str, Any]]:
    candidates = [
        item
        for item in _as_list(registry.get("evidence_items", []))
        if isinstance(item, dict) and item.get("evidence_type") == "stage_metric"
    ]
    if not candidates:
        return []
    by_metric_name: dict[str, list[dict[str, Any]]] = {}
    for item in candidates:
        metric_name = _as_text(_as_dict(item.get("payload", {})).get("metric_name", ""))
        if not metric_name:
            continue
        by_metric_name.setdefault(metric_name, []).append(item)
    if not by_metric_name:
        return []

    preferred_metric_name = ""
    preferred_rows: list[dict[str, Any]] = []
    for metric_name, rows in by_metric_name.items():
        if "loss" in metric_name.lower():
            preferred_metric_name = metric_name
            preferred_rows = rows
            break
    if not preferred_rows:
        preferred_metric_name, preferred_rows = max(
            by_metric_name.items(),
            key=lambda pair: len(pair[1]),
        )

    ordered_rows = sorted(
        preferred_rows,
        key=lambda item: _as_text(item.get("stage_name", "")),
    )
    curve_rows: list[dict[str, Any]] = []
    for index, item in enumerate(ordered_rows):
        value = _coerce_float(item.get("value"))
        if value is None:
            continue
        stage_name = _as_text(item.get("stage_name", ""), default=f"stage_{index + 1}")
        curve_rows.append(
            {
                "step": index,
                "label": stage_name.replace("_", " "),
                "stage_name": stage_name,
                "loss": value,
                "metric_name": preferred_metric_name,
                "unit": _metric_unit(
                    preferred_metric_name,
                    explicit_unit=_as_dict(item.get("payload", {})).get("unit", ""),
                ),
                "evidence_id": _as_text(item.get("evidence_id", "")),
            }
        )
    return curve_rows


def _registry_evidence_items(
    registry: dict[str, Any],
    evidence_type: str = "",
) -> list[dict[str, Any]]:
    return [
        item
        for item in _as_list(registry.get("evidence_items", []))
        if isinstance(item, dict)
        and (not evidence_type or item.get("evidence_type") == evidence_type)
    ]


def _evidence_payload(item: dict[str, Any]) -> dict[str, Any]:
    payload = _as_dict(item.get("payload", {}))
    if payload:
        return payload
    return _as_dict(item.get("value", {}))


def _recorded_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, list):
        return "; ".join(_recorded_text(item) for item in value if _recorded_text(item))
    return str(value).strip()


def _format_repro_number(value: Any) -> str:
    number = _coerce_float(value)
    if number is None:
        return _recorded_text(value)
    if float(number).is_integer():
        return str(int(number))
    formatted = f"{number:.4f}" if abs(number) < 10 else f"{number:.2f}"
    return formatted.rstrip("0").rstrip(".")


def _readable_repro_label(value: Any) -> str:
    raw_text = _recorded_text(value)
    text = raw_text.replace("_", " ")
    text = text.replace("-", " ")
    text = re.sub(r"\s+", " ", text).strip()
    generic_replacements = {
        "single scale": "single-scale",
        "multi scale": "multi-scale",
        "multiscale": "multi-scale",
    }
    lowered = text.lower()
    for source, target in generic_replacements.items():
        lowered = lowered.replace(source, target)
    if not lowered:
        return ""
    for token in re.findall(r"\b[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*\b", raw_text):
        if not any(character.isupper() for character in token):
            continue
        token_parts = [re.escape(part.lower()) for part in token.split("-") if part]
        if not token_parts:
            continue
        token_pattern = r"\b" + r"[-\s]?".join(token_parts) + r"\b"
        lowered = re.sub(token_pattern, token, lowered, flags=re.IGNORECASE)
    return lowered[:1].upper() + lowered[1:]


def _join_unique_text(values: list[Any], *, limit: int = 5) -> str:
    joined: list[str] = []
    for value in values:
        text = _readable_repro_label(value)
        if text and text not in joined:
            joined.append(text)
        if len(joined) >= limit:
            break
    return "; ".join(joined)


def _append_repro_row(
    rows: list[dict[str, Any]],
    *,
    field: str,
    value: Any,
    evidence: str,
) -> None:
    text = _recorded_text(value)
    if not text:
        return
    rows.append({"field": field, "value": text, "evidence": evidence})


def _ablation_payloads(registry: dict[str, Any]) -> list[dict[str, Any]]:
    payloads: list[dict[str, Any]] = []
    for item in _registry_evidence_items(registry, "ablation_row"):
        payload = _evidence_payload(item)
        if not payload:
            continue
        payload = dict(payload)
        payload["evidence_id"] = _as_text(item.get("evidence_id", ""))
        payloads.append(payload)
    return payloads


def _stage_summary_payloads(registry: dict[str, Any]) -> list[dict[str, Any]]:
    payloads: list[dict[str, Any]] = []
    for item in _registry_evidence_items(registry, "stage_summary_row"):
        payload = _evidence_payload(item)
        if not payload:
            continue
        payload = dict(payload)
        if not _recorded_text(payload.get("stage_name")):
            payload["stage_name"] = _recorded_text(item.get("stage_name"))
        payloads.append(payload)
    return payloads


def _stage_sort_key(stage_name: Any) -> tuple[int, str]:
    text = _recorded_text(stage_name)
    match = re.search(r"stage(\d+)", text)
    return (int(match.group(1)) if match else 999, text)


def _repro_panel_summary(ablation_payloads: list[dict[str, Any]]) -> str:
    panels: list[str] = []
    seen: set[str] = set()
    for payload in ablation_payloads:
        raw_name = (
            payload.get("dataset_name")
            or payload.get("panel_id")
            or payload.get("dataset_id")
            or ""
        )
        label = _compact_plot_label(raw_name, default="")
        if not label or label in seen:
            continue
        seen.add(label)
        target_count = payload.get("target_count")
        if target_count not in ("", None):
            panels.append(f"{label} (n={_format_repro_number(target_count)})")
        else:
            panels.append(label)
    return "; ".join(panels)


def _repro_endpoint_summary(ablation_payloads: list[dict[str, Any]]) -> str:
    metric_name = ""
    for payload in ablation_payloads:
        metric_name = _recorded_text(payload.get("metric_name"))
        if metric_name:
            break
    if not metric_name:
        return ""
    direction = "higher is better" if _metric_direction(metric_name) == "higher_is_better" else "lower is better"
    return f"{_readable_repro_label(metric_name)} delta; {direction}"


def _repro_ablation_setting_rows(
    ablation_payloads: list[dict[str, Any]],
) -> list[dict[str, str]]:
    by_component: dict[str, dict[str, list[str]]] = {}
    for payload in ablation_payloads:
        component = _recorded_text(payload.get("component") or payload.get("ablation_name"))
        if not component:
            continue
        entry = by_component.setdefault(
            component,
            {"baselines": [], "variants": [], "panels": []},
        )
        entry["baselines"].append(_recorded_text(payload.get("baseline_variant")))
        entry["variants"].append(_recorded_text(payload.get("variant")))
        panel_label = _compact_plot_label(
            payload.get("dataset_name") or payload.get("panel_id") or payload.get("dataset_id"),
            default="",
        )
        entry["panels"].append(panel_label)

    rows: list[dict[str, str]] = []
    for component, entry in by_component.items():
        readable_component = _readable_repro_label(component)
        field = "ablation setting"
        lowered = component.lower()
        if "local_memory" in lowered or "pair_bias" in lowered:
            field = "local memory ablation"
        elif "multiscale" in lowered or "window" in lowered:
            field = "scale ablation"
        baseline = _join_unique_text(entry["baselines"], limit=2) or "baseline"
        variant = _join_unique_text(entry["variants"], limit=2) or "variant"
        panels = _join_unique_text(entry["panels"], limit=4)
        value = f"{readable_component}: {baseline} vs {variant}"
        if panels:
            value += f"; panels: {panels}"
        rows.append(
            {
                "field": field,
                "value": value,
                "evidence": "controlled ablation summary",
            }
        )
    return rows[:3]


def _readable_stage_name(stage_name: Any) -> str:
    text = _recorded_text(stage_name)
    match = re.match(r"stage(\d+)_(.+)", text)
    if not match:
        return _readable_repro_label(text)
    stage_number, suffix = match.groups()
    suffix_label = suffix.replace("_", " ")
    suffix_label = suffix_label.replace("real dataset", "real-dataset")
    return f"Stage {stage_number} {suffix_label}"


def _readable_gate_key(key: str) -> str:
    replacements = {
        "reviewer_verdict": "reviewer verdict",
        "implementation_review_gate_status": "implementation review gate",
    }
    return replacements.get(key, key.replace("_", " "))


def _first_recorded_field(source: dict[str, Any], keys: tuple[str, ...]) -> str:
    for key in keys:
        value = source.get(key)
        text = _recorded_text(value)
        if text:
            return text
    return ""


def _parameter_value(registry: dict[str, Any], name_tokens: tuple[str, ...]) -> str:
    for item in _registry_evidence_items(registry, "parameter"):
        payload = _evidence_payload(item)
        name = _recorded_text(payload.get("name") or item.get("name")).lower()
        if not name:
            continue
        if any(token in name for token in name_tokens):
            return _recorded_text(payload.get("value") or item.get("value"))
    return ""


def _canonical_artifact_summary(
    registry: dict[str, Any],
    stage_payloads: list[dict[str, Any]],
) -> str:
    canonical_keys = {
        "metrics_json",
        "dataset_manifest_json",
        "run_manifest_json",
        "report_md",
    }
    present: set[str] = set()
    for payload in stage_payloads:
        artifact_paths = _as_dict(payload.get("artifact_paths", {}))
        present.update(key for key in artifact_paths if key in canonical_keys)
    for item in _as_list(registry.get("artifact_inventory", [])):
        if not isinstance(item, dict):
            continue
        artifact_key = _recorded_text(item.get("artifact_key"))
        if artifact_key in canonical_keys:
            present.add(artifact_key)
    if not present:
        return ""
    labels = {
        "metrics_json": "metrics",
        "dataset_manifest_json": "dataset manifests",
        "run_manifest_json": "run manifests",
        "report_md": "reports",
    }
    ordered = [labels[key] for key in sorted(canonical_keys) if key in present]
    value = ", ".join(ordered[:-1])
    if len(ordered) > 1:
        value += f", and {ordered[-1]}"
    elif ordered:
        value = ordered[0]
    value += " tracked"
    structured_gaps = [
        gap
        for gap in _as_list(registry.get("gaps", []))
        if "structured_metrics_json" in _recorded_text(gap)
    ]
    if structured_gaps:
        value += f"; structured metrics missing for {len(structured_gaps)} stages"
    return value


def _appendix_repro_rows(
    registry: dict[str, Any],
    paper_package_manifest: dict[str, Any],
) -> list[dict[str, Any]]:
    final_result_summary = _as_dict(registry.get("final_result_summary", {}))
    dataset_manifest = _as_dict(registry.get("dataset_manifest_summary", {}))
    run_manifest = _as_dict(registry.get("run_manifest_summary", {}))
    ablation_payloads = _ablation_payloads(registry)
    stage_payloads = _stage_summary_payloads(registry)
    rows: list[dict[str, Any]] = []

    panel_summary = _repro_panel_summary(ablation_payloads)
    if panel_summary:
        _append_repro_row(
            rows,
            field="evaluation panels",
            value=panel_summary,
            evidence="controlled ablation summary",
        )
    elif _recorded_text(dataset_manifest.get("dataset_name")):
        _append_repro_row(
            rows,
            field="dataset",
            value=_recorded_text(dataset_manifest.get("dataset_name")),
            evidence="dataset_manifest_json",
        )

    endpoint_summary = _repro_endpoint_summary(ablation_payloads)
    _append_repro_row(
        rows,
        field="primary endpoint",
        value=endpoint_summary,
        evidence="controlled ablation summary",
    )
    for row in _repro_ablation_setting_rows(ablation_payloads):
        rows.append(row)

    stage_names = [
        _readable_stage_name(payload.get("stage_name"))
        for payload in sorted(
            stage_payloads,
            key=lambda payload: _stage_sort_key(payload.get("stage_name")),
        )
        if _recorded_text(payload.get("stage_name"))
    ]
    if stage_names:
        _append_repro_row(
            rows,
            field="stage evidence path",
            value=" -> ".join(stage_names),
            evidence="stage summaries",
        )

    gate_parts = []
    for key in ("reviewer_verdict", "implementation_review_gate_status"):
        value = _recorded_text(final_result_summary.get(key))
        if value:
            gate_parts.append(f"{_readable_gate_key(key)}={value}")
    _append_repro_row(
        rows,
        field="gate status",
        value="; ".join(gate_parts),
        evidence="final result summary",
    )

    metrics = _as_dict(final_result_summary.get("metrics", {}))
    combined_target_count = metrics.get("combined_target_count")
    if combined_target_count in ("", None):
        combined_target_count = dataset_manifest.get("target_count")
    if combined_target_count not in ("", None):
        _append_repro_row(
            rows,
            field="target count",
            value=f"combined n={_format_repro_number(combined_target_count)}",
            evidence="final result metrics",
        )

    artifact_summary = _canonical_artifact_summary(registry, stage_payloads)
    _append_repro_row(
        rows,
        field="artifact provenance",
        value=artifact_summary,
        evidence="stage summaries; artifact inventory; gap report",
    )

    seed = _first_recorded_field(
        run_manifest,
        ("seed", "random_seed", "global_seed", "numpy_seed", "torch_seed"),
    ) or _parameter_value(registry, ("seed",))
    hardware = _first_recorded_field(
        run_manifest,
        ("hardware", "gpu", "device", "accelerator", "compute"),
    ) or _parameter_value(registry, ("hardware", "gpu", "device", "accelerator"))
    dataset_split = _first_recorded_field(
        dataset_manifest,
        (
            "split_file",
            "split_path",
            "split_manifest",
            "dataset_split",
            "split_name",
        ),
    )
    _append_repro_row(
        rows,
        field="seed",
        value=seed or "not recorded",
        evidence="run_manifest_json",
    )
    _append_repro_row(
        rows,
        field="hardware",
        value=hardware or "not recorded",
        evidence="run_manifest_json",
    )
    _append_repro_row(
        rows,
        field="dataset split file",
        value=dataset_split or "not recorded",
        evidence="dataset_manifest_json",
    )

    if not rows:
        rows.append(
            {
                "field": "package_goal",
                "value": _as_text(paper_package_manifest.get("goal", "")),
                "evidence": "paper_package_manifest_json",
            }
        )
    return rows


def _main_method_claim_ids(claim_graph: dict[str, Any]) -> list[str]:
    return [
        _as_text(item.get("claim_id", ""))
        for item in _find_primary_claims(claim_graph, limit=2)
        if _as_text(item.get("claim_id", ""))
    ]


def _main_method_source_evidence_ids(registry: dict[str, Any]) -> list[str]:
    evidence_items = [
        item
        for item in _as_list(registry.get("evidence_items", []))
        if isinstance(item, dict)
        and item.get("evidence_type") in {"paper_hypothesis", "final_metric", "key_finding"}
    ]
    evidence_ids = [
        _as_text(item.get("evidence_id", ""))
        for item in evidence_items[:6]
        if _as_text(item.get("evidence_id", ""))
    ]
    return evidence_ids


def _appendix_repro_source_evidence_ids(
    *,
    registry: dict[str, Any],
    appendix_table_unit: dict[str, Any],
    appendix_repro_rows: list[dict[str, Any]],
) -> list[str]:
    planned_ids = _normalize_string_list(appendix_table_unit.get("evidence_refs", []))
    known_evidence = _evidence_lookup(registry)
    source_ids = [evidence_id for evidence_id in planned_ids if evidence_id in known_evidence]

    visible_evidence_labels = {
        _as_text(row.get("evidence", ""))
        for row in appendix_repro_rows
        if isinstance(row, dict) and _as_text(row.get("evidence", ""))
    }
    preferred_types = {
        "ablation_row",
        "stage_summary_row",
        "stage_metric",
        "parameter",
        "final_metric",
    }
    fallback_by_type: dict[str, list[str]] = {evidence_type: [] for evidence_type in preferred_types}
    for item in _as_list(registry.get("evidence_items", [])):
        if not isinstance(item, dict):
            continue
        evidence_id = _as_text(item.get("evidence_id", ""))
        if not evidence_id or evidence_id in source_ids:
            continue
        evidence_type = _as_text(item.get("evidence_type", ""))
        if evidence_type not in preferred_types:
            continue
        source_artifact_key = _as_text(item.get("source_artifact_key", ""))
        source_file = _as_text(item.get("source_file", ""))
        source_pointer = _as_text(item.get("source_pointer", ""))
        if (
            evidence_type in visible_evidence_labels
            or f"{evidence_type}s" in visible_evidence_labels
            or (
                evidence_type == "ablation_row"
                and "controlled ablation summary" in visible_evidence_labels
            )
            or (
                evidence_type == "stage_summary_row"
                and any("stage summar" in label for label in visible_evidence_labels)
            )
            or (
                evidence_type == "final_metric"
                and any("final result" in label for label in visible_evidence_labels)
            )
            or source_artifact_key in visible_evidence_labels
            or source_file in visible_evidence_labels
            or any(label and label in source_pointer for label in visible_evidence_labels)
            or (not visible_evidence_labels and evidence_type in {"stage_summary_row", "parameter"})
        ):
            fallback_by_type.setdefault(evidence_type, []).append(evidence_id)
    fallback_ids: list[str] = []
    for evidence_type in (
        "ablation_row",
        "stage_summary_row",
        "final_metric",
        "stage_metric",
        "parameter",
    ):
        for evidence_id in fallback_by_type.get(evidence_type, []):
            if evidence_id not in fallback_ids:
                fallback_ids.append(evidence_id)
            if len(fallback_ids) >= 6:
                break
        if len(fallback_ids) >= 6:
            break
    if source_ids:
        return _normalize_string_list([*source_ids, *fallback_ids])[:8]
    if fallback_ids:
        return _normalize_string_list(fallback_ids)

    for evidence_type in ("stage_summary_row", "stage_metric", "parameter", "final_metric"):
        typed_ids = [
            _as_text(item.get("evidence_id", ""))
            for item in _as_list(registry.get("evidence_items", []))
            if isinstance(item, dict)
            and item.get("evidence_type") == evidence_type
            and _as_text(item.get("evidence_id", ""))
        ]
        if typed_ids:
            return typed_ids[:6]
    return []


def _method_figure_brief(
    *,
    paper_package_manifest: dict[str, Any],
    registry: dict[str, Any],
    claim_graph: dict[str, Any],
    artifact_plan: dict[str, Any],
) -> dict[str, Any]:
    hypothesis_text = _as_text(
        _as_dict(registry.get("paper_facing_hypothesis", {})).get("text", "")
    )
    primary_claims = [
        {
            "claim_id": _as_text(item.get("claim_id", "")),
            "claim_text": _as_text(item.get("claim_text", "")),
        }
        for item in _find_primary_claims(claim_graph, limit=3)
    ]
    planning_units = _planning_units(artifact_plan)
    top_units = [
        {
            "artifact_unit_id": _as_text(unit.get("artifact_unit_id", "")),
            "unit_kind": _as_text(unit.get("unit_kind", "")),
            "target_section": _as_text(unit.get("target_section", "")),
            "claim_refs": [
                _as_text(item)
                for item in _as_list(unit.get("claim_refs", []))
                if _as_text(item)
            ],
            "evidence_refs": [
                _as_text(item)
                for item in _as_list(unit.get("evidence_refs", []))
                if _as_text(item)
            ],
        }
        for unit in planning_units[:4]
    ]
    key_findings = [
        _as_text(item.get("value", ""))
        for item in _as_list(registry.get("evidence_items", []))
        if isinstance(item, dict) and item.get("evidence_type") == "key_finding"
    ][:4]
    return {
        "paper_title": _paper_title(paper_package_manifest),
        "domain": _as_text(
            paper_package_manifest.get("domain", "unknown"),
            default="unknown",
        ),
        "hypothesis_text": hypothesis_text,
        "primary_claims": primary_claims,
        "planning_units": top_units,
        "key_findings": key_findings,
        "codex_instruction": (
            "Draw a single conference-paper methodology overview figure with 4-6 blocks, "
            "clear left-to-right information flow, restrained typography, and paper-ready spacing."
        ),
        "reference_style_hints": _as_dict(
            paper_package_manifest.get("reference_style_hints", {})
        ),
    }


def _named_claim_section_excerpt(
    claim_text: Any,
    *,
    heading: str,
    max_chars: int,
) -> str:
    text = str(claim_text or "").replace("\r\n", "\n").replace("\r", "\n")
    if not text.strip():
        return ""
    heading_pattern = re.compile(
        rf"(?im)^\s*(?:#{{1,6}}\s*)?(?:\*\*)?{re.escape(heading)}(?:\*\*)?\s*:?\s*(.*)$"
    )
    match = heading_pattern.search(text)
    if not match:
        return ""
    inline_text = _as_text(match.group(1))
    remainder = text[match.end() :]
    next_heading = re.search(
        r"(?im)^\s*(?:#{1,6}\s+[^\n]+|\*\*[A-Za-z][^*\n]{1,80}\*\*\s*:?)\s*$",
        remainder,
    )
    if next_heading:
        remainder = remainder[: next_heading.start()]
    return _compact_prompt_text(
        " ".join(part for part in (inline_text, remainder) if part),
        max_chars=max_chars,
    )


def _motivation_figure_brief(
    *,
    paper_package_manifest: dict[str, Any],
    registry: dict[str, Any],
    claim_graph: dict[str, Any],
    artifact_plan: dict[str, Any],
) -> dict[str, Any]:
    brief = _method_figure_brief(
        paper_package_manifest=paper_package_manifest,
        registry=registry,
        claim_graph=claim_graph,
        artifact_plan=artifact_plan,
    )
    primary_claims = _as_list(brief.get("primary_claims", []))
    primary_claim = primary_claims[0] if primary_claims else {}
    primary_claim_text = _as_text(
        primary_claim.get("claim_text", "")
        if isinstance(primary_claim, dict)
        else ""
    )
    source_excerpts = {
        "scientific_intuition": _named_claim_section_excerpt(
            primary_claim_text,
            heading="Scientific Intuition",
            max_chars=420,
        ),
        "prior_work_boundary": _named_claim_section_excerpt(
            primary_claim_text,
            heading="Novelty",
            max_chars=520,
        ),
    }
    brief["motivation_source_excerpts"] = {
        key: value for key, value in source_excerpts.items() if value
    }
    brief["codex_instruction"] = (
        "Infer one task-grounded limitations story from the hypothesis and claims: "
        "what the most relevant existing approach family observes or assumes, which "
        "scientific context or relation it misses, and what failure mode or constraint "
        "follows. Keep the proposed method out of this figure; its architecture belongs in "
        "the separate methodology overview. Choose the scientific objects, short labels, "
        "and visual relations from this run's evidence rather than from a fixed domain template."
    )
    return brief


def _paper_title(paper_package_manifest: dict[str, Any]) -> str:
    return _as_text(
        paper_package_manifest.get("goal", ""),
        default="Paper Stage V2 Figure Bundle",
    )


def _local_plot_specs(
    *,
    artifact_plan: dict[str, Any],
    claim_graph: dict[str, Any],
    registry: dict[str, Any],
    variant_metric_rows: list[dict[str, Any]],
    ablation_effect_rows: list[dict[str, Any]],
    training_curve_rows: list[dict[str, Any]],
    result_table_rows: list[dict[str, Any]],
    appendix_repro_rows: list[dict[str, Any]],
) -> tuple[
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
]:
    planning_by_id = _planning_unit_lookup(artifact_plan)
    primary_claim_ids = _main_method_claim_ids(claim_graph)

    main_figure_specs: list[dict[str, Any]] = []
    appendix_figure_specs: list[dict[str, Any]] = []
    main_table_specs: list[dict[str, Any]] = []
    appendix_table_specs: list[dict[str, Any]] = []

    metric_unit = planning_by_id.get("planned_figure_metric_overview", {})
    metric_visual_form_policy = _planner_visual_form_policy(
        metric_unit,
        default="paired_bar_delta",
    )
    metric_rows_for_plot = _metric_plot_rows(variant_metric_rows, result_table_rows)
    if (
        metric_rows_for_plot
        and _policy_allows_main_text(metric_unit)
        and metric_visual_form_policy != "no_plot"
    ):
        metric_visual_contract = _visual_contract_for_policy(
            metric_visual_form_policy,
            default_plot_kind="paired_bar",
            default_style="bar_paired_delta",
        )
        main_figure_specs.append(
            {
                "figure_id": "main_metric_delta_comparison",
                "filename": "main_metric_delta_comparison.png",
                "style": metric_visual_contract["style"],
                "plot_kind": metric_visual_contract["plot_kind"],
                "artifact_kind": "figure",
                "role": "main",
                "section_key": "experiments",
                "title": "Main metric comparison",
                "caption_stub": "Main paired comparison.",
                "claim_ids": [
                    _as_text(item)
                    for item in _as_list(metric_unit.get("claim_refs", []))
                    if _as_text(item)
                ]
                or primary_claim_ids[:2],
                "source_evidence_ids": _normalize_string_list(
                    [
                        _as_text(row.get("evidence_id", ""))
                        for row in metric_rows_for_plot
                        if _as_text(row.get("evidence_id", ""))
                    ]
                ),
                "caption_intent": "Summarize the main matched baseline comparison.",
                "render_contract": metric_visual_contract,
                "planner_decisions": _planner_decision_payload(metric_unit),
            }
        )

    table_unit = planning_by_id.get("table_evidence_snapshot", {})
    if result_table_rows and _policy_allows_main_text(table_unit):
        table_columns = _planner_table_columns(
            table_unit,
            default_columns=["cohort", "baseline", "model", "delta"],
        )
        table_spec = {
            "figure_id": "main_result_table",
            "filename": "key_result_table.png",
            "style": "table_text_card",
            "artifact_kind": "table",
            "role": "main",
            "section_key": "experiments",
            "title": "Key result table",
            "caption_stub": "Key result table.",
            "claim_ids": [
                _as_text(item)
                for item in _as_list(table_unit.get("claim_refs", []))
                if _as_text(item)
            ]
            or primary_claim_ids[:2],
            "source_evidence_ids": [
                _as_text(row.get("evidence_id", ""))
                for row in result_table_rows
                if _as_text(row.get("evidence_id", ""))
            ],
            "caption_intent": "Summarize the most important quantitative evidence in a compact table.",
            "render_contract": {
                "columns": table_columns,
                "table_column_policy": _planner_table_column_policy(table_unit),
                "label_compression_policy": _planner_label_compression_policy(
                    table_unit
                ),
            },
            "planner_decisions": _planner_decision_payload(table_unit),
        }
        main_table_specs.append(table_spec)

    ablation_unit = planning_by_id.get("planned_figure_ablation_effects", {})
    ablation_visual_form_policy = _planner_visual_form_policy(
        ablation_unit,
        default="horizontal_bar_delta",
    )
    if (
        ablation_effect_rows
        and _policy_allows_main_text(ablation_unit)
        and ablation_visual_form_policy != "no_plot"
    ):
        ablation_visual_contract = _visual_contract_for_policy(
            ablation_visual_form_policy,
            default_plot_kind="grouped_bar",
            default_style="bar_horizontal_delta",
        )
        main_figure_specs.append(
            {
                "figure_id": "main_ablation_effects",
                "filename": "main_ablation_effects.png",
                "style": ablation_visual_contract["style"],
                "plot_kind": ablation_visual_contract["plot_kind"],
                "artifact_kind": "figure",
                "role": "main",
                "section_key": "experiments",
                "title": "Controlled ablation effects",
                "caption_stub": "Ablation summary.",
                "claim_ids": primary_claim_ids[:2],
                "source_evidence_ids": [
                    _as_text(row.get("evidence_id", ""))
                    for row in ablation_effect_rows
                    if _as_text(row.get("evidence_id", ""))
                ],
                "caption_intent": "Summarize controlled ablation effects for the main paper.",
                "render_contract": ablation_visual_contract,
                "planner_decisions": _planner_decision_payload(ablation_unit),
            }
        )

    stage_progress_unit = planning_by_id.get("planned_figure_stage_progress", {})
    stage_progress_visual_form_policy = _planner_visual_form_policy(
        stage_progress_unit,
        default="line_trend",
    )
    if (
        len(training_curve_rows) >= 2
        and _policy_allows_appendix(stage_progress_unit)
        and stage_progress_visual_form_policy != "no_plot"
    ):
        stage_progress_visual_contract = _visual_contract_for_policy(
            stage_progress_visual_form_policy,
            default_plot_kind="training_curve",
            default_style="line_loss_with_inset",
        )
        appendix_figure_specs.append(
            {
                "figure_id": "appendix_training_loss",
                "filename": "appendix_training_loss.png",
                "style": stage_progress_visual_contract["style"],
                "plot_kind": stage_progress_visual_contract["plot_kind"],
                "artifact_kind": "figure",
                "role": "appendix",
                "section_key": "appendix",
                "title": "Stage metric trend",
                "caption_stub": "Appendix training trend.",
                "claim_ids": [
                    _as_text(item)
                    for item in _as_list(stage_progress_unit.get("claim_refs", []))
                    if _as_text(item)
                ],
                "source_evidence_ids": [
                    _as_text(row.get("evidence_id", ""))
                    for row in training_curve_rows
                    if _as_text(row.get("evidence_id", ""))
                ],
                "caption_intent": "Provide appendix-only stage-metric trend context.",
                "render_contract": stage_progress_visual_contract,
                "planner_decisions": _planner_decision_payload(stage_progress_unit),
            }
        )

    appendix_table_unit = planning_by_id.get("table_reproducibility_snapshot", {})
    if appendix_repro_rows and _policy_allows_appendix(appendix_table_unit):
        appendix_table_columns = _planner_table_columns(
            appendix_table_unit,
            default_columns=["field", "value", "evidence"],
        )
        table_spec = {
            "figure_id": "appendix_repro_table",
            "filename": "appendix_repro_table.png",
            "style": "table_text_card",
            "artifact_kind": "table",
            "role": "appendix",
            "section_key": "appendix",
            "title": "Reproducibility snapshot",
            "caption_stub": "Appendix reproducibility snapshot.",
            "claim_ids": [],
            "source_evidence_ids": _appendix_repro_source_evidence_ids(
                registry=registry,
                appendix_table_unit=appendix_table_unit,
                appendix_repro_rows=appendix_repro_rows,
            ),
            "caption_intent": "Summarize the reproducibility and package metadata.",
            "render_contract": {
                "columns": appendix_table_columns,
                "table_column_policy": _planner_table_column_policy(
                    appendix_table_unit
                ),
                "label_compression_policy": _planner_label_compression_policy(
                    appendix_table_unit
                ),
            },
            "planner_decisions": _planner_decision_payload(appendix_table_unit),
        }
        appendix_table_specs.append(table_spec)

    return (
        main_figure_specs,
        appendix_figure_specs,
        main_table_specs,
        appendix_table_specs,
    )


def _bundle_palette() -> dict[str, Any]:
    return {
        "schema_version": "paper_stage_v2_palette_v1",
        "palette_name": "paper_stage_v2_official_palette",
        "hex_colors": list(OFFICIAL_PLOT_PALETTE),
    }
def _load_required_plotting_inputs(
    paths: dict[str, Path],
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    required_inputs = [
        (
            "paper_package_manifest_json",
            Path(paths["paper_package_manifest_path"]),
            PAPER_PACKAGE_MANIFEST_SCHEMA_VERSION,
        ),
        (
            "paper_package_registry_json",
            Path(paths["paper_package_registry_path"]),
            PAPER_PACKAGE_REGISTRY_SCHEMA_VERSION,
        ),
        (
            "paper_package_claim_graph_json",
            Path(paths["paper_package_claim_graph_path"]),
            PAPER_PACKAGE_CLAIM_GRAPH_SCHEMA_VERSION,
        ),
        (
            "artifact_plan_json",
            Path(paths["artifact_plan_path"]),
            PAPER_PACKAGE_ARTIFACT_PLAN_SCHEMA_VERSION,
        ),
    ]
    loaded: dict[str, dict[str, Any]] = {}
    for label, path, expected_schema in required_inputs:
        payload = _read_json(path)
        if not payload:
            raise RuntimeError(f"missing_or_invalid_required_plotting_input: {label}")
        if _as_text(payload.get("schema_version", "")) != expected_schema:
            raise RuntimeError(
                f"required_plotting_input_schema_mismatch: {label}:"
                f"{_as_text(payload.get('schema_version', '')) or 'missing'}"
            )
        loaded[label] = payload
    validate_artifact_plan_payload(
        loaded["artifact_plan_json"],
        error_prefix="artifact_plan_contract_invalid",
    )
    return (
        loaded["paper_package_manifest_json"],
        loaded["paper_package_registry_json"],
        loaded["paper_package_claim_graph_json"],
        loaded["artifact_plan_json"],
    )


def _build_paper_figure_data_payload(
    *,
    paths: dict[str, Path],
    paper_package_manifest: dict[str, Any],
    registry: dict[str, Any],
    claim_graph: dict[str, Any],
    artifact_plan: dict[str, Any],
) -> dict[str, Any]:
    planning_by_id = _planning_unit_lookup(artifact_plan)
    table_unit = planning_by_id.get("table_evidence_snapshot", {})
    raw_variant_metric_rows = _variant_metric_rows(registry)
    ablation_effect_rows = _ablation_effect_rows(registry)
    result_table_rows = _result_table_rows(
        raw_variant_metric_rows,
        ablation_effect_rows=ablation_effect_rows,
        table_unit=table_unit,
    )
    variant_metric_rows = _metric_plot_rows(raw_variant_metric_rows, result_table_rows)
    training_curve_rows = _training_curve_rows(registry)
    appendix_repro_rows = _appendix_repro_rows(registry, paper_package_manifest)
    (
        main_figure_specs,
        appendix_figure_specs,
        main_table_specs,
        appendix_table_specs,
    ) = _local_plot_specs(
        artifact_plan=artifact_plan,
        claim_graph=claim_graph,
        registry=registry,
        variant_metric_rows=variant_metric_rows,
        ablation_effect_rows=ablation_effect_rows,
        training_curve_rows=training_curve_rows,
        result_table_rows=result_table_rows,
        appendix_repro_rows=appendix_repro_rows,
    )
    paper_figure_data = {
        "schema_version": PAPER_FIGURE_DATA_SCHEMA_VERSION,
        "paper_title": _paper_title(paper_package_manifest),
        "domain": _as_text(
            paper_package_manifest.get("domain", "unknown"),
            default="unknown",
        ),
        "palette": _bundle_palette(),
        "codex_managed_image_figures": [
            {
                "figure_id": "prior_method_limitations",
                "filename_png": "prior_method_limitations.png",
                "filename_svg": "prior_method_limitations.svg",
                "artifact_kind": "figure",
                "role": "main",
                "section_key": "introduction",
                "allowed_locations": ["introduction"],
                "prompt_kind": "prior_method_limitations",
                "title": "Limitations of Prior Methods",
                "claim_ids": _main_method_claim_ids(claim_graph),
                "source_evidence_ids": _main_method_source_evidence_ids(registry),
                "caption_intent": (
                    "Motivate the paper by showing limitations of prior or "
                    "existing methods before introducing the proposed method."
                ),
                "visual_summary": (
                    "A square motivation figure using a compact but developed "
                    "technical schematic to show fragmented or uncertain "
                    "prior-method evidence and the need for a more reliable "
                    "scientific modeling approach."
                ),
                "motivation_figure_brief": _motivation_figure_brief(
                    paper_package_manifest=paper_package_manifest,
                    registry=registry,
                    claim_graph=claim_graph,
                    artifact_plan=artifact_plan,
                ),
                "palette": list(OFFICIAL_PLOT_PALETTE),
                "generation_status": "pending",
                "generation_reason": "",
            },
            {
                "figure_id": "main_method_overview",
                "filename_png": "main_method_overview.png",
                "filename_svg": "main_method_overview.svg",
                "artifact_kind": "figure",
                "role": "main",
                "section_key": "methodology",
                "allowed_locations": ["methodology"],
                "prompt_kind": "main_method_overview",
                "title": "Method Overview",
                "claim_ids": _main_method_claim_ids(claim_graph),
                "source_evidence_ids": _main_method_source_evidence_ids(registry),
                "caption_intent": "Summarize the paper methodology in a polished main figure.",
                "method_figure_brief": _method_figure_brief(
                    paper_package_manifest=paper_package_manifest,
                    registry=registry,
                    claim_graph=claim_graph,
                    artifact_plan=artifact_plan,
                ),
                "palette": list(OFFICIAL_PLOT_PALETTE),
                "generation_status": "pending",
                "generation_reason": "",
            },
        ],
        "codex_managed_main_figure": {
            "figure_id": "main_method_overview",
            "filename_png": "main_method_overview.png",
            "filename_svg": "main_method_overview.svg",
            "artifact_kind": "figure",
            "role": "main",
            "section_key": "methodology",
            "allowed_locations": ["methodology"],
            "prompt_kind": "main_method_overview",
            "title": "Method Overview",
            "claim_ids": _main_method_claim_ids(claim_graph),
            "source_evidence_ids": _main_method_source_evidence_ids(registry),
            "caption_intent": "Summarize the paper methodology in a polished main figure.",
            "method_figure_brief": _method_figure_brief(
                paper_package_manifest=paper_package_manifest,
                registry=registry,
                claim_graph=claim_graph,
                artifact_plan=artifact_plan,
            ),
            "palette": list(OFFICIAL_PLOT_PALETTE),
            "generation_status": "pending",
            "generation_reason": "",
        },
        "main_figure_specs": main_figure_specs,
        "appendix_figure_specs": appendix_figure_specs,
        "main_table_specs": main_table_specs,
        "appendix_table_specs": appendix_table_specs,
        "variant_metric_rows": variant_metric_rows,
        "ablation_effect_rows": ablation_effect_rows,
        "result_table_rows": result_table_rows,
        "training_curve_rows": training_curve_rows,
        "appendix_repro_rows": appendix_repro_rows,
        "artifact_plan_schema_version": _as_text(
            artifact_plan.get("schema_version", "")
        ),
        "artifact_plan_sha256": _sha256_payload(artifact_plan),
        "source_manifest_sha256": _sha256_payload(paper_package_manifest),
    }
    return paper_figure_data


def _method_figure_composition_framework(
    *,
    allow_layout_recomposition: bool,
) -> dict[str, Any]:
    framework: dict[str, Any] = {
        "layout_model": (
            "Infer 2-4 macro stages from the scientific roles in the grounding brief, "
            "then nest the required operations inside those stages. Do not turn every "
            "operation into an equal-sized standalone card."
        ),
        "macro_stage_rules": [
            "Choose stage boundaries from the supplied method semantics, never from a fixed scientific domain example.",
            "Give each macro stage one short heading and use compact internal compartments, glyphs, or mini-flows for its grounded sub-operations.",
            "Use shared stage boundaries and visual grouping to expose hierarchy while keeping every required directed edge explicit.",
        ],
        "canvas_occupancy": [
            "After normal outer margins, meaningful diagram content should occupy roughly 85-95% of the width and 70-90% of the height.",
            "Do not leave an unused interior region larger than one macro stage; enlarge or regroup scientific content instead.",
            "If the raster service returns a less-wide canvas, reflow internal modules within their macro stages; never manufacture blank top or bottom bands to imitate a wider aspect ratio.",
        ],
        "flow_grammar": [
            "Keep the primary scientific route as one compact continuous reading path with short connectors.",
            "Place auxiliary inputs adjacent to the operation they feed and converge them locally rather than routing long arrows across empty space.",
            "Keep output and validation as a compact terminal group on the primary band; when a second tier is unavoidable, align it directly under its consumer and close the route with short vertical connectors.",
        ],
        "information_hierarchy": [
            "Macro-stage headings are largest, operation labels are second, and optional annotations are smallest but still readable after full-width paper reduction.",
            "Use one short label per operation and at most one brief annotation; move explanatory prose to the caption.",
            "Prefer grounded scientific glyphs, encodings, and small multiples over decorative icons or empty card interiors.",
            "Use whitespace to separate semantic groups, not as unused canvas decoration.",
        ],
        "dynamic_slots": {
            "macro_stage_headings": (
                "derive from the grounding brief, such as acquisition or inputs, "
                "representation or evidence construction, core method or analysis, "
                "and output or validation"
            ),
            "operation_labels": (
                "copy only short labels or scientific terms grounded in the brief, "
                "claims, findings, planning units, or reviewer feedback"
            ),
            "scientific_visuals": (
                "derive domain-appropriate glyphs from the active brief; do not reuse "
                "objects from another scientific domain"
            ),
        },
        "fallback_labels": [
            "Inputs",
            "Evidence construction",
            "Core method",
            "Model or analysis",
            "Output and validation",
        ],
    }
    if allow_layout_recomposition:
        framework["revision_mode"] = [
            "Preserve the grounded semantic nodes and directed edges, but treat the previous geometry, card count, row count, and spacing as replaceable.",
            "Recompose the full layout when local edits cannot satisfy readability, route clarity, and canvas occupancy together.",
            "Do not preserve a blank region, detached branch, or repeated card pattern merely because it appeared in the source image.",
        ]
    return framework


def _build_codex_method_figure_prompt(
    *,
    project_dir: Path,
    paper_figure_data_payload: dict[str, Any],
) -> str:
    codex_main = _as_dict(paper_figure_data_payload.get("codex_managed_main_figure", {}))
    brief = _compact_method_figure_brief(_as_dict(codex_main.get("method_figure_brief", {})))
    output_skeleton = {
        "schema_version": CODEX_METHOD_FIGURE_OUTPUT_SCHEMA_VERSION,
        "figure_id": "main_method_overview",
        "title": "Method Overview",
        "alt_text": "One sentence describing the methodology diagram.",
        "visual_summary": "One concise literal summary of the visible diagram.",
        "svg_content": "<svg xmlns=\"http://www.w3.org/2000/svg\" width=\"1440\" height=\"720\" viewBox=\"0 0 1440 720\">...</svg>",
    }
    framework = _method_figure_composition_framework(
        allow_layout_recomposition=False,
    )
    return (
        "You are generating a single paper-ready methodology figure for a conference paper.\n"
        "Return exactly one raw JSON object and nothing else. Do not use markdown fences.\n"
        "The JSON object must use this exact field shape:\n"
        f"{json.dumps(output_skeleton, ensure_ascii=False, indent=2)}\n"
        "The `svg_content` field must contain a complete standalone SVG for the figure.\n"
        "Requirements:\n"
        "- Clean methodology overview with an explicit reading direction\n"
        "- Infer 2 to 4 macro stages and nest grounded operations inside them\n"
        "- Professional conference-paper style, not cartoonish\n"
        "- Use only the provided palette as the primary color source\n"
        "- Use legible sans-serif text, compact semantic spacing, and concise labels\n"
        "- SVG canvas must be at least 1400x700 or an equivalent wide landscape viewBox\n"
        "- Fill the useful canvas; do not leave large blank interior regions\n"
        "- SVG must include at least three visible text labels\n"
        "- No external fonts, no raster embeds, no script tags\n"
        "- Figure id must remain `main_method_overview`\n"
        "- Title should reflect a methodology overview, not plotting results\n"
        "- Provide brief alt text and a short visual summary\n"
        f"Project directory: {project_dir}\n"
        "Method figure brief:\n"
        f"{json.dumps(brief, ensure_ascii=False, indent=2)}\n"
        "Palette:\n"
        f"{json.dumps(codex_main.get('palette', []), ensure_ascii=False, indent=2)}\n"
        "Composition framework:\n"
        f"{json.dumps(framework, ensure_ascii=False, indent=2)}\n"
    )


def _method_figure_directed_flow_invariants(
    *,
    brief: dict[str, Any],
    review_feedback: dict[str, Any],
) -> dict[str, list[str]]:
    claim_text = " ".join(
        _as_text(item.get("claim_text", ""))
        for item in _as_list(brief.get("primary_claims", []))
        if isinstance(item, dict)
    )
    feedback_text = " ".join(
        _as_text(item)
        for key in ("problems", "revision_actions")
        for item in _as_list(review_feedback.get(key, []))
        if _as_text(item)
    )
    signal_text = _method_figure_normalized_signal_text(
        brief.get("hypothesis_text", ""),
        claim_text,
        brief.get("codex_instruction", ""),
        feedback_text,
    )
    must_show = [
        "Every displayed arrow has one grounded source, one grounded destination, and an arrowhead at the receiving object.",
        "Every required route is a continuous chain of adjacent arrow segments; visual proximity or a panel boundary never substitutes for a directed connection.",
    ]
    must_not_show = [
        "Do not use a crossing, ambiguous, or reversed arrow to imply an unstated dataflow.",
    ]
    has_retrieval = any(
        token in signal_text
        for token in (
            "retriev",
            "retrieve",
            "retrieval",
            "matching",
            "search",
            "nearest neighbor",
            "nearest-neighbor",
            "检索",
            "匹配",
            "搜索",
        )
    )
    has_frozen_source = any(
        token in signal_text
        for token in (
            "frozen",
            "offline",
            "memory",
            "prototype store",
            "retrieval store",
            "冻结",
            "离线",
            "记忆",
            "原型库",
        )
    )
    has_integration = any(
        token in signal_text
        for token in (
            "inject",
            "integration",
            "integrate",
            "fusion",
            "merge",
            "bias",
            "注入",
            "融合",
            "合并",
            "偏置",
        )
    )
    has_evaluation = any(
        token in signal_text
        for token in (
            "evaluat",
            "validation",
            "benchmark",
            "metric",
            "hypothesis",
            "评估",
            "验证",
            "基准",
            "指标",
            "假设",
        )
    )
    if has_retrieval:
        must_show.append(
            "online/query input -> a clearly labeled retrieval or matching operation node; an arrowhead terminating on that labeled node boundary counts as reaching the operation."
        )
    if has_retrieval and has_frozen_source:
        must_show.append(
            "frozen/offline source -> that same clearly labeled operation node; the query and frozen-source arrows must both terminate at that node."
        )
        must_not_show.append(
            "Do not draw an online/query input arrow into a frozen/offline store, and do not imply that the online input updates that store."
        )
        must_not_show.append(
            "Do not terminate either retrieval input at an unlabeled grouping or panel boundary, and do not let it visually bypass the shared matching operation."
        )
    if has_retrieval and has_integration:
        must_show.append(
            "retrieved evidence/result -> integration or injection adapter -> explicitly labeled downstream model input or representation -> downstream model or analysis; do not route the integration directly into an output graphic."
        )
        must_not_show.append(
            "Do not draw a retrieved evidence/result edge directly to a final predicted/estimated output; the edge must first terminate at the depicted integration or injection adapter."
        )
    if has_evaluation:
        must_show.append(
            "downstream model or analysis -> explicitly depicted predicted/estimated output -> comparison/evaluation operation <- independently sourced reference or ground-truth target; every consecutive arrow must be visible and terminate at the named receiving object."
        )
        must_show.append(
            "Show exactly one primary predicted/estimated output node on the evaluated route; that node must receive an edge from the downstream model or analysis and send an edge to comparison/evaluation."
        )
        must_show.append(
            "The reference or ground-truth target has no incoming edge from the model or predicted output and contributes only as an independent input to comparison/evaluation."
        )
        must_not_show.append(
            "Do not draw an arrow from the comparison/evaluation operation to a reference or ground-truth target; a target is an input to comparison, not its output."
        )
        must_not_show.append(
            "Do not draw a direct downstream-model/analysis-to-comparison arrow that bypasses the depicted output, and do not draw a disconnected output icon that separately points to comparison."
        )
    return {"must_show": must_show, "must_not_show": must_not_show}


def _build_method_figure_image_prompt(
    *,
    paper_figure_data_payload: dict[str, Any],
) -> str:
    codex_main = _as_dict(paper_figure_data_payload.get("codex_managed_main_figure", {}))
    brief = _compact_method_figure_brief(_as_dict(codex_main.get("method_figure_brief", {})))
    palette = [
        _as_text(item)
        for item in _as_list(codex_main.get("palette", []))[:8]
        if _as_text(item)
    ]
    size_candidates = _method_figure_image_size_candidates()
    primary_size = size_candidates[0] if size_candidates else "1536x1024"
    size_candidates_text = ", ".join(size_candidates)
    review_feedback = _as_dict(codex_main.get("review_feedback", {}))
    directed_flow_invariants = _method_figure_directed_flow_invariants(
        brief=brief,
        review_feedback=review_feedback,
    )
    publication_safe = _method_figure_feedback_requests_publication_safe_layout(
        review_feedback
    )
    review_feedback_text = ""
    if review_feedback:
        feedback_payload = {
            "previous_attempt": int(review_feedback.get("attempt_index", 0) or 0),
            "review_status": _as_text(review_feedback.get("review_status", "")),
            "issues": [
                {
                    "family": _as_text(item.get("family", "")),
                    "severity": _as_text(item.get("severity", "")),
                    "evidence": _as_text(item.get("evidence", "")),
                    "affected_region": _as_text(item.get("affected_region", "")),
                    "revision_action": _as_text(item.get("revision_action", "")),
                }
                for item in _as_list(review_feedback.get("issues", []))[:8]
                if isinstance(item, dict) and _as_text(item.get("family", ""))
            ],
            "problems": [
                _as_text(item)
                for item in _as_list(review_feedback.get("problems", []))[:8]
                if _as_text(item)
            ],
            "revision_actions": [
                _as_text(item)
                for item in _as_list(review_feedback.get("revision_actions", []))[:8]
                if _as_text(item)
            ],
        }
        review_feedback_text = (
            "\n\nReviewer feedback from the previous attempt. Correct these issues "
            "in the next image and do not repeat the prior layout mistake:\n"
            + json.dumps(feedback_payload, ensure_ascii=False, indent=2)
        )
    framework = _method_figure_composition_framework(
        allow_layout_recomposition=bool(review_feedback),
    )
    if publication_safe:
        framework["fallback_labels"] = _method_figure_publication_safe_titles(
            brief=brief,
            feedback=review_feedback,
        )
    return (
        "Create a polished landscape methodology overview figure for an AAAI-style "
        "two-column research paper. The figure must read as a wide conference "
        "architecture schematic with an effective aspect ratio around 2:1 after "
        "minimal outer whitespace is trimmed, similar "
        "to a full-width main method figure at the top of a two-column page. The image API "
        f"request will include an explicit `size` field; honor that requested "
        f"canvas size exactly. The primary target canvas is {primary_size}; size "
        f"candidates may be attempted in this order: {size_candidates_text}. "
        "Compose the figure for the full requested landscape canvas, not for a "
        "default square thumbnail. Do not make a square poster, vertical "
        "infographic, cartoon, result plot, or dense table. "
        "If the image service returns a square or less-wide canvas, reorganize "
        "sub-operations inside compact macro-stage containers and fill the useful "
        "canvas; do not add blank top or bottom bands to simulate a landscape crop. "
        "First infer 2-4 macro stages from the scientific roles in the grounding "
        "brief, then place the required operations as compact internal modules. "
        "Do not render every operation as an equal-sized standalone card. Stage and "
        "operation labels must come from the grounding brief, never from a fixed "
        "domain-specific example. Keep each operation to one short label plus at "
        "most one brief annotation line, and move explanatory prose to the caption. "
        "The figure title and caption are supplied externally by LaTeX. Do not render "
        "a formal figure-level title, standalone page-style header, Figure/Fig. number, "
        "caption paragraph, bottom caption strip, footer prose, or sentence beginning "
        "with 'Figure' or 'Fig.' inside the bitmap. Grounding metadata such as "
        "paper_title, title, and caption_intent is context only and must not appear as "
        "visible text. Only concise stage and operation labels attached to their "
        "corresponding visual regions are allowed; they are not figure-level titles. "
        "Do not omit or bypass a required intermediate operation to simplify the "
        "layout: nest that operation inside the appropriate macro stage. Before "
        "returning, visually trace every route in the Directed-flow invariants and "
        "correct any arrow that ends only at a panel boundary or uses a spatial shortcut. "
        "The reviewer has repeatedly blocked dense labels and tiny text, so prefer "
        "omitting details over squeezing them in. "
        + (
            "For this revision, follow a publication-safe redraw mode: recompose "
            "the macro-stage grouping when necessary, keep every visible label "
            "large enough for reduced AAAI full-width placement, remove redundant "
            "footer prose and tiny internal annotations, preserve grounded scientific "
            "glyphs and color-coded stage hierarchy, and keep a compact legend only "
            "when it explains an encoding that direct labels cannot. "
            if publication_safe
            else ""
        )
        +
        "Never invent similar-looking technical labels, abbreviations, metric "
        "names, fragment names, model names, dataset names, or cohort names. "
        "If a brief-grounded detail cannot be rendered accurately, omit that "
        "detail instead of creating an approximate or decorative label. "
        "No pseudo-text, gibberish, filler marks, decorative fake labels, or tiny "
        "internal annotations. Every visible word must be an intentional short "
        "English label and remain readable after shrinking to AAAI full-width size. "
        "Show the workflow encoded by the grounding brief: inputs or materials, "
        "the proposed method, the analysis or model stage, and the validation "
        "evidence. Use only a few large scientific tokens where space allows, and "
        "only when those terms appear in the grounding brief. Use simple "
        "scientifically meaningful shapes and avoid AI drawing artifacts, dense "
        "paragraphs, logos, watermarks, screenshots, tables, decorative marks, or "
        "photorealistic people. "
         "Use a white background, restrained line art, high contrast, and these colors "
         f"as accents where useful: {', '.join(palette) or 'red, blue, green, orange'}.\n\n"
        "Directed-flow invariants:\n"
        f"{json.dumps(directed_flow_invariants, ensure_ascii=False, indent=2)}\n\n"
        "Domain-neutral composition framework and dynamic slots:\n"
        f"{json.dumps(framework, ensure_ascii=False, indent=2)}\n\n"
        "Grounding brief:\n"
        f"{json.dumps(brief, ensure_ascii=False, indent=2)}"
        f"{review_feedback_text}"
    )


def _build_method_figure_image_edit_prompt(
    *,
    paper_figure_data_payload: dict[str, Any],
    source_image_record: dict[str, Any] | None = None,
) -> str:
    codex_main = _as_dict(paper_figure_data_payload.get("codex_managed_main_figure", {}))
    brief = _compact_method_figure_brief(_as_dict(codex_main.get("method_figure_brief", {})))
    review_feedback = _as_dict(codex_main.get("review_feedback", {}))
    feedback_payload = {
        "previous_attempt": int(review_feedback.get("attempt_index", 0) or 0),
        "review_status": _as_text(review_feedback.get("review_status", "")),
        "issues": [
            {
                "family": _as_text(item.get("family", "")),
                "severity": _as_text(item.get("severity", "")),
                "evidence": _as_text(item.get("evidence", "")),
                "affected_region": _as_text(item.get("affected_region", "")),
                "revision_action": _as_text(item.get("revision_action", "")),
            }
            for item in _as_list(review_feedback.get("issues", []))[:8]
            if isinstance(item, dict) and _as_text(item.get("family", ""))
        ],
        "problems": [
            _as_text(item)
            for item in _as_list(review_feedback.get("problems", []))[:8]
            if _as_text(item)
        ],
        "revision_actions": [
            _as_text(item)
            for item in _as_list(review_feedback.get("revision_actions", []))[:8]
            if _as_text(item)
        ],
    }
    surgical_flow_repair = _method_figure_feedback_prefers_surgical_image_edit(
        review_feedback
    )
    if surgical_flow_repair:
        allowed_changes = [
            "remove only reviewer-identified incorrect, reversed, bypassing, or duplicate flow connectors",
            "add or reconnect only the directed edges required by the route ledger",
            "remove a duplicate primary output node when it creates two competing evaluation routes",
            "make minimal local spacing adjustments needed for unambiguous arrowheads",
            "remove any existing formal figure-level title, figure number, caption paragraph, bottom caption strip, or footer prose",
        ]
        additional_forbidden_changes = [
            "do not redesign the macro-stage layout, replace scientific glyphs, or change the established visual style",
            "do not rename grounded operations or add a second primary predicted/estimated output",
        ]
    else:
        allowed_changes = [
            "crop or rebalance whitespace",
            "rebuild macro-stage grouping, row structure, and spatial layout while preserving grounded semantics",
            "increase label readability",
            "remove stray or overlapping text artifacts",
            "remove any existing formal figure-level title, figure number, caption paragraph, bottom caption strip, or footer prose",
            "clarify flow arrows and directionality",
            "standardize labels only when the grounded brief or review feedback supports them",
        ]
        additional_forbidden_changes = []
    content_contract = {
        "preserve_source_image_intent": True,
        "preserve_source_layout": surgical_flow_repair,
        "surgical_flow_repair": surgical_flow_repair,
        "allowed_changes": allowed_changes,
        "forbidden_changes": [
            "do not introduce new model, dataset, metric, cohort, module, or method names",
            "do not replace the grounded method with a similar-looking method family",
            "do not add decorative panels, result plots, training objectives, or ablation charts unless they are explicitly grounded in the brief",
            "do not add pseudo-text, tiny filler labels, logos, screenshots, people, or watermarks",
            *additional_forbidden_changes,
        ],
        "fail_closed_note": (
            "The pipeline will reject the edited image if visible content drifts from "
            "the method brief or if readability/layout issues remain."
        ),
    }
    route_ledger = _method_figure_directed_flow_invariants(
        brief=brief,
        review_feedback=review_feedback,
    )
    framework = _method_figure_composition_framework(
        allow_layout_recomposition=not surgical_flow_repair,
    )
    source_record = _as_dict(source_image_record)
    source_canvas = _as_dict(source_record.get("png", source_record))
    source_canvas_context = ""
    if source_canvas:
        source_canvas_context = (
            "\n\nSource canvas context (dimensions are informative, not a layout "
            "constraint):\n"
            + json.dumps(
                {
                    "width": source_canvas.get("width"),
                    "height": source_canvas.get("height"),
                    "preserve_geometry": surgical_flow_repair,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    edit_instruction = (
        "Make a surgical flow correction to the attached method-overview image. "
        "Preserve its macro-stage geometry, labels, scientific glyphs, typography, "
        "palette, and overall visual quality; change only the reviewer-identified "
        "nodes or connectors. "
        if surgical_flow_repair
        else "Edit the attached method-overview image. "
    )
    geometry_instruction = (
        "redesign unaffected regions. This is a minimal semantic-preserving repair. "
        if surgical_flow_repair
        else (
            "preserve the previous geometry merely because it already exists. Use a "
            "semantic-preserving layout redesign when local repair cannot satisfy the "
            "reviewer. "
        )
    )
    return (
        f"{edit_instruction}Preserve the grounded scientific workflow, semantic nodes, "
        f"directed edges, and figure role, but do not {geometry_instruction}"
        "The figure title and caption are supplied externally by LaTeX. The edited "
        "bitmap must contain no formal figure-level title, Figure/Fig. number, caption "
        "paragraph, bottom caption strip, standalone header, or footer prose. Preserve "
        "only concise stage and operation labels attached to their visual regions. "
        "Apply the reviewer-requested fixes needed for publication "
        "readability, route clarity, and compact canvas use. If a term is not present "
        "in the grounding brief, claim/evidence context, source image, or reviewer "
        "feedback, omit it rather than inventing it. Treat the route ledger below as "
        "a non-negotiable drawing specification, not a prose suggestion. Preserve or "
        "add one clearly labeled internal operation whenever it is required to keep a "
        "grounded route continuous.\n\n"
         "Content-preservation contract:\n"
         f"{json.dumps(content_contract, ensure_ascii=False, indent=2)}\n\n"
        "Domain-neutral composition framework:\n"
        f"{json.dumps(framework, ensure_ascii=False, indent=2)}\n\n"
        "Visible route ledger / Directed-flow invariants:\n"
        f"{json.dumps(route_ledger, ensure_ascii=False, indent=2)}\n\n"
        "Reviewer feedback to fix:\n"
        f"{json.dumps(feedback_payload, ensure_ascii=False, indent=2)}\n\n"
        "Grounding brief that constrains visible content:\n"
        f"{json.dumps(brief, ensure_ascii=False, indent=2)}"
        f"{source_canvas_context}"
    )


def _method_figure_image_output_payload(
    *,
    paper_figure_data_payload: dict[str, Any],
    execution_result: dict[str, Any],
) -> dict[str, Any]:
    codex_main = _as_dict(paper_figure_data_payload.get("codex_managed_main_figure", {}))
    brief = _compact_method_figure_brief(_as_dict(codex_main.get("method_figure_brief", {})))
    focus = (
        _as_text(brief.get("paper_title", ""))
        or _as_text(brief.get("domain", ""))
        or "the AI4S study"
    )
    return {
        "schema_version": METHOD_FIGURE_IMAGE_OUTPUT_SCHEMA_VERSION,
        "figure_id": "main_method_overview",
        "title": "Method Overview",
        "alt_text": (
            "Landscape methodology overview for "
            + focus
            + " showing inputs, method flow, and evaluation."
        ),
        "visual_summary": (
            "A generated methodology schematic grounded in the paper's method brief, "
            "claims, evidence boundaries, and figure-card intent."
        ),
        "image_metadata": _as_dict(execution_result.get("image_metadata", {})),
    }


def _method_figure_svg_escape(value: Any) -> str:
    text = _as_text(value)
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _method_figure_clean_label(value: Any, *, default: str, max_chars: int = 24) -> str:
    text = _as_text(value)
    text = re.sub(r"\bde[-\s]+homology\b", "DEHOMOLOGYTOKEN", text, flags=re.IGNORECASE)
    text = re.sub(r"\bhomology[-\s]+filtered\b", "HOMOLOGYFILTEREDTOKEN", text, flags=re.IGNORECASE)
    text = re.sub(r"\btime[-\s]+split\b", "TIMESPLITTOKEN", text, flags=re.IGNORECASE)
    text = re.sub(r"\btm[-\s]+score\b", "TMSCORETOKEN", text, flags=re.IGNORECASE)
    text = re.sub(r"\bpair[-\s]+bias\b", "PAIRBIASTOKEN", text, flags=re.IGNORECASE)
    text = re.sub(r"\bsingle[-\s]+sequence\b", "SINGLESEQUENCETOKEN", text, flags=re.IGNORECASE)
    text = re.sub(r"_+", " ", text)
    text = re.sub(r"-+", " ", text)
    text = re.sub(r"(?<![A-Za-z0-9])/+|/+(?![A-Za-z0-9])", " ", text)
    text = text.replace("DEHOMOLOGYTOKEN", "De-homology")
    text = text.replace("HOMOLOGYFILTEREDTOKEN", "homology-filtered")
    text = text.replace("TIMESPLITTOKEN", "Time-split")
    text = text.replace("TMSCORETOKEN", "TM-score")
    text = text.replace("PAIRBIASTOKEN", "pair-bias")
    text = text.replace("SINGLESEQUENCETOKEN", "single-sequence")
    text = re.sub(r"[^A-Za-z0-9 .:+/\-]+", " ", text)
    text = re.sub(r"\s*/\s*", "/", text)
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\bde homology\b", "De-homology", text, flags=re.IGNORECASE)
    text = re.sub(r"\btime split\b", "Time-split", text, flags=re.IGNORECASE)
    text = re.sub(r"\btm score\b", "TM-score", text, flags=re.IGNORECASE)
    text = re.sub(r"\bpair bias\b", "pair-bias", text, flags=re.IGNORECASE)
    if not text:
        text = default
    words: list[str] = []
    current = ""
    for word in text.split():
        candidate = (current + " " + word).strip()
        if len(candidate) > max_chars:
            break
        current = candidate
        words.append(word)
    return current or default


def _method_figure_feedback_text(feedback: dict[str, Any]) -> str:
    parts: list[str] = []
    for key in ("review_status", "visual_summary", "aaai_readability", "caption_match"):
        value = _as_text(feedback.get(key, ""))
        if value:
            parts.append(value)
    for key in ("revision_actions", "problems"):
        parts.extend(
            _as_text(item)
            for item in _as_list(feedback.get(key, []))
            if _as_text(item)
        )
    return " ".join(parts)


def _method_figure_normalized_signal_text(*values: Any) -> str:
    return re.sub(
        r"\s+",
        " ",
        " ".join(_as_text(value) for value in values if _as_text(value)).lower(),
    ).replace("_", " ").replace("-", " ").replace("/", " ").strip()


def _method_figure_signal_fragments(value: Any) -> list[str]:
    text = _as_text(value)
    if not text:
        return []
    fragments = re.split(r"[\n\r.;。；!?！？]+", text)
    return [
        _method_figure_normalized_signal_text(fragment)
        for fragment in fragments
        if _as_text(fragment)
    ]


def _method_figure_text_fragments(value: Any) -> list[str]:
    text = _as_text(value)
    if not text:
        return []
    return [
        fragment.strip()
        for fragment in re.split(r"[\n\r.;。；!?！？]+", text)
        if fragment.strip()
    ]


def _method_figure_fragment_is_negative_instruction(fragment: str) -> bool:
    normalized = _method_figure_normalized_signal_text(fragment)
    if not normalized:
        return False
    negative_cues = (
        "do not",
        "don t",
        "dont",
        "must not",
        "should not",
        "shall not",
        "cannot",
        "can not",
        "not default",
        "no default",
        "avoid default",
        "avoid hard coded",
        "avoid hardcoded",
        "not assume",
        "unless evidence",
        "unless explicitly",
        "without evidence",
        "without explicit evidence",
        "forbidden",
        "not use",
        "not include",
        "remove",
        "不要",
        "不要默认",
        "避免",
        "除非",
        "不能",
        "不得",
        "禁止",
        "不应",
        "不应该",
    )
    return any(cue in normalized for cue in negative_cues)


def _method_figure_positive_token_group_present(
    value: Any,
    token_group: tuple[str, ...],
) -> bool:
    normalized_group = tuple(
        _method_figure_normalized_signal_text(token)
        for token in token_group
        if _method_figure_normalized_signal_text(token)
    )
    if not normalized_group:
        return False
    for fragment in _method_figure_signal_fragments(value):
        if _method_figure_fragment_is_negative_instruction(fragment):
            continue
        if all(token in fragment for token in normalized_group):
            return True
    return False


def _method_figure_positive_signal_text(value: Any) -> str:
    return ". ".join(
        fragment
        for fragment in _method_figure_text_fragments(value)
        if not _method_figure_fragment_is_negative_instruction(fragment)
    )


def _method_figure_signal_has_window_lengths(value: Any) -> bool:
    text = _method_figure_normalized_signal_text(value)
    return bool(
        "8/12/16" in text
        or "8 12 16" in text
        or re.search(r"\b8\b.{0,12}\b12\b.{0,12}\b16\b", text)
    )


def _method_figure_feedback_requests_publication_safe_layout(
    feedback: dict[str, Any],
) -> bool:
    if not feedback:
        return False
    normalized = _method_figure_normalized_signal_text(
        _method_figure_feedback_text(feedback)
    )
    return any(
        token in normalized
        for token in (
            "small internal labels",
            "tiny text",
            "too small",
            "footer text",
            "minimum font",
            "font size",
            "dense annotation",
            "dense annotations",
            "below safe publication font",
            "hard to read",
            "whitespace",
            "uncluttered",
            "aaai two column",
            "reduced full width",
            "overly generic",
            "generic labels",
            "placeholder",
            "generic five card workflow",
            "content is incomplete",
            "full width method schematic",
            "specific local memory construction",
            "dense line breaks",
            "readability is acceptable",
            "likely marginal",
            "methodology",
            "evidence boundaries",
            "does not match the method brief",
            "missing esmfold",
            "missing method",
            "method specific",
            "scientific flow is incorrect",
            "incorrect flow",
            "unused vertical whitespace",
            "large unused blank area",
            "blank area below",
            "tightly cropped",
            "cramped",
            "underspecified",
            "sparse blocks",
            "no placeholder footer",
            "generic boxes",
            "visual content is generic",
            "tiny black chevrons",
            "border overlap",
            "flow direction weak",
            "predicted structure output",
            "evaluation only",
            "distance orientation buckets",
            "complete and concise",
        )
    )


def _method_figure_local_layout_publication_safe(feedback: dict[str, Any]) -> bool:
    return not feedback or _method_figure_feedback_requests_publication_safe_layout(
        feedback
    )


def _method_figure_publication_safe_titles(
    *,
    brief: dict[str, Any],
    feedback: dict[str, Any],
) -> list[str]:
    source_parts: list[str] = [
        _method_figure_feedback_text(feedback),
        _as_text(brief.get("domain", "")),
        _as_text(brief.get("hypothesis_text", "")),
    ]
    for item in _as_list(brief.get("primary_claims", [])):
        if isinstance(item, dict):
            source_parts.append(_as_text(item.get("claim_text", "")))
    for item in _as_list(brief.get("planning_units", [])):
        if isinstance(item, dict):
            source_parts.append(_as_text(item.get("artifact_unit_id", "")))
            source_parts.append(_as_text(item.get("unit_kind", "")))
            source_parts.extend(_as_text(ref) for ref in _as_list(item.get("evidence_refs", [])))
    normalized = _method_figure_normalized_signal_text(
        _method_figure_positive_signal_text(". ".join(source_parts))
    )
    component_blocks = _method_figure_publication_safe_component_blocks(
        brief=brief,
        feedback=feedback,
    )
    if component_blocks:
        return [block["title"] for block in component_blocks[:5]]

    titles: list[str] = []

    def add(label: str) -> None:
        if label.lower() not in {item.lower() for item in titles}:
            titles.append(label)

    if "sequence" in normalized:
        add("Sequence input")
    else:
        add("Input data")
    if "temporal split" in normalized or "time split" in normalized:
        add("Temporal split")
    if "de homology" in normalized or (
        "homology" in normalized and ("filter" in normalized or "filtered" in normalized)
    ):
        add("De-homology filter")
    if "memory retrieval" in normalized or (
        "memory" in normalized and "retrieval" in normalized
    ):
        add("Memory retrieval")
    elif "local geometric memory" in normalized:
        add("Memory retrieval")
    elif "retrieval" in normalized:
        add("Retrieval")
    if "tm score" in normalized or "cameo" in normalized:
        add("TM-score validation")
    elif "validation" in normalized or "evaluation" in normalized:
        add("Validation")
    if "pair bias" in normalized and len(titles) < 5:
        add("Pair bias injection")
    for fallback in (
        "Method module",
        "Model analysis",
        "Validation",
    ):
        if len(titles) >= 5:
            break
        add(fallback)
    return titles[:5]


def _method_figure_source_text(
    *,
    brief: dict[str, Any],
    feedback: dict[str, Any],
) -> str:
    feedback_parts: list[str] = []
    preserved_graph_context = _as_dict(
        feedback.get("preserved_graph_context", {})
    )
    feedback_parts.extend(
        _as_text(item)
        for key in ("problems", "revision_actions")
        for item in _as_list(preserved_graph_context.get(key, []))
        if _as_text(item)
    )
    feedback_parts.extend(
        _as_text(item)
        for item in _as_list(feedback.get("problems", []))
        if _as_text(item)
    )
    feedback_parts.extend(
        _as_text(item)
        for item in _as_list(feedback.get("revision_actions", []))
        if _as_text(item)
    )
    source_parts: list[str] = [
        " ".join(feedback_parts),
        _as_text(brief.get("domain", "")),
        _as_text(brief.get("hypothesis_text", "")),
        _as_text(brief.get("paper_title", "")),
    ]
    for item in _as_list(brief.get("primary_claims", [])):
        if isinstance(item, dict):
            source_parts.append(_as_text(item.get("claim_text", "")))
    for item in _as_list(brief.get("planning_units", [])):
        if not isinstance(item, dict):
            continue
        source_parts.append(_as_text(item.get("artifact_unit_id", "")))
        source_parts.append(_as_text(item.get("unit_kind", "")))
        source_parts.append(_as_text(item.get("target_section", "")))
        source_parts.extend(
            _as_text(ref)
            for ref in _as_list(item.get("claim_refs", []))
            if _as_text(ref)
        )
        source_parts.extend(
            _as_text(ref)
            for ref in _as_list(item.get("evidence_refs", []))
            if _as_text(ref)
        )
    source_parts.extend(
        _as_text(item)
        for item in _as_list(brief.get("key_findings", []))
        if _as_text(item)
    )
    return ". ".join(part.rstrip(" .") for part in source_parts if part)


def _method_figure_evidence_component_phrases(value: Any) -> list[str]:
    normalized = _method_figure_normalized_signal_text(value)
    if not normalized:
        return []
    phrases: list[str] = []

    def add(label: str, *token_groups: tuple[str, ...]) -> None:
        if not token_groups:
            return
        if not any(
            _method_figure_positive_token_group_present(value, group)
            for group in token_groups
        ):
            return
        if label.lower() not in {item.lower() for item in phrases}:
            phrases.append(label)

    if any(
        _method_figure_positive_token_group_present(value, group)
        for group in (
            ("distance", "prototype"),
            ("orientation", "prototype"),
            ("orient", "prototype"),
            ("distance", "bucket"),
            ("orientation", "bucket"),
            ("orient", "bucket"),
        )
    ):
        add(
            "Distance/orientation prototypes",
            ("distance", "prototype"),
            ("orientation", "prototype"),
            ("orient", "prototype"),
            ("distance", "bucket"),
            ("orientation", "bucket"),
            ("orient", "bucket"),
        )
    add("Sequence input", ("sequence", "input"), ("single", "sequence"))
    add(
        "ESM/ESMFold embeddings",
        ("esm", "esmfold", "embedding"),
        ("esm", "esmfold", "encoder"),
        ("esm", "esmfold", "token"),
        ("esm", "esmfold"),
    )
    add("ESMFold embeddings", ("esmfold", "embedding"), ("esmfold", "token"))
    add(
        "ESM/ESMFold no-MSA/no-template boundary",
        ("esmfold", "msa"),
        ("esmfold", "template"),
        ("esmfold", "single", "sequence"),
        ("esm", "esmfold", "msa"),
        ("esm", "esmfold", "template"),
    )
    add(
        "Strict time-split de-homology filtered",
        ("strict", "time", "split", "de", "homology"),
        ("time", "split", "homology", "filter"),
        ("time", "split", "homology", "filtered"),
    )
    add(
        "De-homology filtered",
        ("de", "homology", "filtered"),
        ("de", "homology", "filtering"),
        ("homology", "filtered"),
        ("homology", "filtering"),
    )
    add("Time-split", ("time", "split"), ("temporal", "split"))
    add(
        "Frozen local geometric memory retrieval" if "frozen" in normalized else "Local geometric memory retrieval",
        ("local", "geometric", "memory", "retrieval"),
        ("local", "geometric", "memory", "retrieve"),
        ("local", "geometric", "memory", "faiss"),
        ("local", "geometric", "memory", "top", "k"),
    )
    add(
        "Frozen local memory construction",
        ("frozen", "memory", "construction"),
        ("frozen", "local", "memory", "construction"),
        ("time", "split", "de", "homology", "filtered", "memory"),
        ("time", "split", "homology", "filtered", "memory"),
    )
    add("Memory retrieval", ("memory", "retrieval"), ("memory", "retrieve"))
    add("Multiscale fragment retrieval", ("multiscale", "fragment", "retrieval"))
    add(
        "8/12/16 fragment retrieval",
        ("8", "12", "16", "fragment", "retrieval"),
        ("8", "12", "16", "fragment", "retrieve"),
        ("8", "12", "16", "window"),
    )
    add(
        "Multiscale fragments",
        ("multiscale", "window", "bank"),
        ("multiscale", "windows"),
        ("multiscale", "fragment"),
    )
    add("Multiscale fragments", ("multiscale", "fragment"))
    add(
        "Retrieved local distance/orient. prototypes",
        ("local", "distance", "orientation", "prototype"),
        ("retrieved", "local", "prototype"),
    )
    add(
        "Distance/orientation prototypes",
        ("distance", "orientation", "prototype"),
        ("distance", "orientation", "bucket"),
        ("distance", "orient", "prototype"),
        ("distance", "orient", "bucket"),
    )
    add("Local geometric prototypes", ("local", "geometric", "prototype"))
    add("Geometric prototypes", ("geometric", "prototype"))
    add("Prototype aggregation", ("prototype", "aggregation"))
    add("Residual pair-bias injection", ("residual", "pair", "bias", "injection"))
    add("Pair bias injection", ("pair", "bias", "injection"), ("pair", "bias"))
    add("Structure module", ("structure", "module"))
    add("Pair representation", ("pair", "representation"))
    if "pair representation" in normalized and "structure module" in normalized:
        add("Structure module", ("pair", "representation", "structure", "module"))
    add("CAMEO TM-score evaluation", ("cameo", "tm", "score"))
    add(
        "CAMEO single-sequence TM-score evaluation",
        ("cameo", "single", "sequence", "tm", "score"),
        ("cameo", "tm", "score", "msa"),
        ("cameo", "tm", "score", "template"),
    )
    add("TM-score evaluation", ("tm", "score"))
    add("Evaluation", ("evaluation",), ("validation",))
    return phrases


def _method_figure_candidate_phrases_from_text(value: Any) -> list[str]:
    text = _as_text(value)
    if not text:
        return []
    phrases: list[str] = _method_figure_evidence_component_phrases(text)
    parts: list[str] = []
    for fragment in _method_figure_text_fragments(text):
        if _method_figure_fragment_is_negative_instruction(fragment):
            continue
        parts.extend(
            item
            for item in re.split(
                r"\s*(?:->|,|;|\band\b|\bwith\b|\bbefore\b|\bafter\b|\bplus\b)\s*",
                fragment,
                flags=re.IGNORECASE,
            )
            if _as_text(item)
        )
    for part in parts:
        cleaned = re.sub(
            r"^\s*(?:redraw|replace|move|use|ensure|make|missing|misses|explicit|for|as|a|an|the|and|or|to|into|on|under|rather than|which)\b[: ]*",
            "",
            _as_text(part),
            flags=re.IGNORECASE,
        )
        cleaned = re.sub(
            r"^\s*\d+\s*(?:redraw|replace|move|use|ensure|make|missing|misses|explicit|for|as|a|an|the|and|or|to|into|on|under)\b[: ]*",
            "",
            cleaned,
            flags=re.IGNORECASE,
        )
        cleaned = re.sub(r"^\s*\d+\s+", "", cleaned)
        cleaned = re.sub(
            r"^\s*step\s+\d+\s+(?:as|to|with|label\s+reads|heading\s+is|heading\s+to|text\s+to)\b[: ]*",
            "",
            cleaned,
            flags=re.IGNORECASE,
        )
        cleaned = re.sub(
            r"^\s*(?:explicit modules? for|modules? for|module for|labels? for)\b[: ]*",
            "",
            cleaned,
            flags=re.IGNORECASE,
        )
        cleaned = re.sub(r"\s+", " ", cleaned).strip(" .:")
        if not cleaned:
            continue
        normalized_cleaned = _method_figure_normalized_signal_text(cleaned)
        if any(
            fragment in normalized_cleaned
            for fragment in (
                "figure is overly generic",
                "does not match",
                "is overly generic",
                "looks like",
                "does not convey",
                "content is incomplete",
                "caption match",
                "claimed protein structure prediction method",
                "protein structure prediction",
                "publication safe",
                "method overview",
                "left to right",
                "workflow",
                "bottom sentence",
                "available canvas",
                "scientific flow is incorrect",
                "incorrect flow",
                "method specific workflow",
                "method specific",
                "scientifically correct label",
                "without a separator",
                "making the source representation ambiguous",
                "source representation ambiguous",
                "heading is oversized",
                "crowded inside",
                "comfortable internal padding",
                "large unused vertical whitespace",
                "sparse cards",
                "underdeveloped",
                "readability after",
                "weakening alignment",
                "aaai placement",
                "labels are awkward",
            )
        ):
            continue
        if normalized_cleaned.startswith("no ") and not any(
            phrase in normalized_cleaned
            for phrase in (
                "no msa",
                "no template",
                "no deep msa",
                "no global template",
            )
        ):
            continue
        if re.search(r"\bomits?\b", normalized_cleaned) and (
            "phrase" in normalized_cleaned or "detail" in normalized_cleaned
        ):
            continue
        if len(cleaned.split()) > 9:
            continue
        if re.fullmatch(r"(?:[A-Za-z]\s*){1,4}(?:\+\s*(?:[A-Za-z]\s*){1,4})+", cleaned):
            continue
        if re.search(r"\b(?:frac|sum|mathcal|odot|tau|lambda)\b", normalized_cleaned):
            continue
        if _method_figure_feedback_phrase_is_generic_action(cleaned):
            continue
        if not _method_figure_phrase_has_method_signal(cleaned) and not re.search(
            r"[_/-]|[A-Z]{2,}|encoder|retriev|prototype|aggregation|calibrat|screening|module|representation|memory|evaluation|validation|prediction|embedding|fragments?|output|filter|split|bias|injection|condition|score",
            cleaned,
        ):
            continue
        label = _method_figure_clean_label(cleaned, default="", max_chars=64)
        if label and label.lower() not in {item.lower() for item in phrases}:
            phrases.append(label)
    return phrases


def _method_figure_component_score(label: str, *, source_index: int) -> tuple[int, int]:
    normalized = _method_figure_normalized_signal_text(label)
    score = 0
    priority_tokens = (
        "input",
        "encoder",
        "embedding",
        "memory",
        "retrieval",
        "retrieve",
        "fragment",
        "prototype",
        "aggregation",
        "residual",
        "bias",
        "injection",
        "representation",
        "module",
        "calibration",
        "calibrat",
        "filter",
        "split",
        "evaluation",
        "validation",
        "screening",
        "prediction",
        "output",
        "yield",
    )
    score += sum(3 for token in priority_tokens if token in normalized)
    preferred_component_groups = (
        ("embedding",),
        ("encoder",),
        ("memory", "retrieval"),
        ("local", "geometric", "memory"),
        ("fragment",),
        ("prototype",),
        ("residual", "pair", "bias"),
        ("distance", "orientation", "prototype"),
        ("pair", "bias"),
        ("pair", "representation"),
        ("structure", "module"),
        ("tm", "score"),
        ("prediction",),
        ("yield", "prediction"),
        ("evaluation",),
        ("validation",),
    )
    score += sum(
        5
        for token_group in preferred_component_groups
        if all(token in normalized for token in token_group)
    )
    if normalized.strip() == "structure module":
        score += 8
    diagnostic_fragments = (
        "target filtering detail",
        "target filter",
        "aaai placement",
        "source representation ambiguous",
        "heading",
        "readability",
        "padding",
        "whitespace",
        "sparse",
        "underdeveloped",
    )
    score -= sum(6 for fragment in diagnostic_fragments if fragment in normalized)
    if "_" in label or "-" in label or "/" in label:
        score += 2
    if any(ch.isupper() for ch in label[1:]):
        score += 1
    return (-score, source_index)


def _method_figure_component_category(label: str) -> str:
    normalized = _method_figure_normalized_signal_text(label)
    if any(
        token in normalized
        for token in ("evaluation", "validation", "screening", "output", "score", "prediction")
    ):
        return "validate"
    if any(token in normalized for token in ("input", "sequence", "source", "condition")):
        return "input"
    if any(token in normalized for token in ("encoder", "embedding", "encode", "feature")):
        return "transform"
    if any(
        token in normalized
        for token in ("memory", "retrieval", "retrieve", "filter", "split")
    ):
        return "retrieve"
    if any(token in normalized for token in ("fragment", "prototype", "aggregation")):
        return "prototype"
    if any(
        token in normalized
        for token in (
            "bias",
            "calibration",
            "integrat",
            "injection",
        )
    ):
        return "integrate"
    if "representation" in normalized or "module" in normalized:
        return "integrate"
    return "method"


def _method_figure_select_component_labels(
    phrases: list[str],
) -> list[tuple[str, str, list[str]]]:
    ordered_categories = [
        "input",
        "transform",
        "retrieve",
        "prototype",
        "integrate",
        "method",
        "validate",
    ]
    buckets: dict[str, list[str]] = {category: [] for category in ordered_categories}
    for label in phrases:
        category = _method_figure_component_category(label)
        buckets.setdefault(category, []).append(label)

    selected: list[tuple[str, str, list[str]]] = []
    for category in ordered_categories:
        bucket = sorted(
            buckets.get(category, []),
            key=lambda label: _method_figure_component_score(
                label,
                source_index=phrases.index(label),
            ),
        )
        for label in bucket:
            normalized = _method_figure_normalized_signal_text(label)
            if any(
                normalized in _method_figure_normalized_signal_text(existing)
                or _method_figure_normalized_signal_text(existing) in normalized
                for existing, _, _ in selected
            ):
                continue
            extras = [
                extra
                for extra in bucket
                if extra.lower() != label.lower()
            ][:5]
            selected.append((label, category, extras))
            break
        if len(selected) >= 6 and (
            any(item_category == "validate" for _, item_category, _ in selected)
            or not buckets.get("validate")
        ):
            break
    if len(selected) < 5:
        selected_categories = {category for _, category, _ in selected}
        ranked_remaining = sorted(
            [
                (index, label)
                for index, label in enumerate(phrases)
                if label.lower() not in {item.lower() for item, _, _ in selected}
                and _method_figure_component_category(label) not in selected_categories
            ],
            key=lambda item: _method_figure_component_score(
                item[1],
                source_index=item[0],
            ),
        )
        for _, label in ranked_remaining:
            normalized = _method_figure_normalized_signal_text(label)
            if any(
                normalized in _method_figure_normalized_signal_text(existing)
                or _method_figure_normalized_signal_text(existing) in normalized
                for existing, _, _ in selected
            ):
                continue
            selected.append((label, _method_figure_component_category(label), []))
            selected_categories.add(_method_figure_component_category(label))
            if len(selected) >= 6:
                break
    if len(selected) < 5:
        ranked_remaining = sorted(
            [
                (index, label)
                for index, label in enumerate(phrases)
                if label.lower() not in {item.lower() for item, _, _ in selected}
            ],
            key=lambda item: _method_figure_component_score(
                item[1],
                source_index=item[0],
            ),
        )
        for _, label in ranked_remaining:
            normalized = _method_figure_normalized_signal_text(label)
            if any(
                normalized in _method_figure_normalized_signal_text(existing)
                or _method_figure_normalized_signal_text(existing) in normalized
                for existing, _, _ in selected
            ):
                continue
            selected.append((label, _method_figure_component_category(label), []))
            if len(selected) >= 6:
                break
    if len(selected) >= 6:
        high_signal_method_tokens = ("representation", "module", "output", "prediction")
        selected = [
            item
            for item in selected
            if item[1] != "method"
            or any(
                token in _method_figure_normalized_signal_text(item[0])
                for token in high_signal_method_tokens
            )
        ] or selected
    selected_categories = {category for _, category, _ in selected}
    if "input" not in selected_categories:
        input_label = next(
            (
                label
                for label in phrases
                if _method_figure_component_category(label) == "input"
            ),
            "",
        )
        if input_label:
            selected.insert(0, (input_label, "input", []))
            selected_categories.add("input")
    if "transform" not in selected_categories:
        transform_label = next(
            (
                label
                for label in phrases
                if _method_figure_component_category(label) == "transform"
            ),
            "",
        )
        if transform_label:
            selected.insert(1, (transform_label, "transform", []))
    else:
        transform_index = next(
            (index for index, item in enumerate(selected) if item[1] == "transform"),
            -1,
        )
        if transform_index >= 0:
            transform_label, transform_category, transform_extras = selected[transform_index]
            transform_bucket_extras = [
                label
                for label in phrases
                if _method_figure_component_category(label) == "transform"
                and label.lower() != transform_label.lower()
            ]
            selected[transform_index] = (
                transform_label,
                transform_category,
                list(dict.fromkeys([*transform_extras, *transform_bucket_extras]))[:5],
            )
    if len(selected) > 6 and not any(category == "validate" for _, category, _ in selected[:6]):
        validation_index = next(
            (index for index, item in enumerate(selected) if item[1] == "validate"),
            -1,
        )
        if validation_index >= 0:
            validation_item = selected[validation_index]
            removable_index = next(
                (
                    index
                    for index, (_, category, _) in enumerate(selected[:6])
                    if category == "input"
                ),
                5,
            )
            without_validation = [
                item for index, item in enumerate(selected) if index != validation_index
            ]
            selected = [
                *without_validation[:removable_index],
                *without_validation[removable_index + 1 : 6],
                validation_item,
                *without_validation[6:],
            ]
    deduped: list[tuple[str, str, list[str]]] = []
    seen_categories: set[str] = set()
    seen_integrate_titles: set[str] = set()
    for label, category, extras in selected:
        if category == "integrate":
            title = _method_figure_evidence_conditioned_title(
                label=label,
                category=category,
                extras=extras,
            )
            normalized_title = _method_figure_normalized_signal_text(title)
            if seen_integrate_titles:
                if deduped:
                    previous_label, previous_category, previous_extras = deduped[-1]
                    if previous_category == "integrate":
                        deduped[-1] = (
                            previous_label,
                            previous_category,
                            list(dict.fromkeys([*previous_extras, label, *extras]))[:5],
                        )
                continue
            if normalized_title in seen_integrate_titles:
                continue
            seen_integrate_titles.add(normalized_title)
            deduped.append((label, category, extras))
            seen_categories.add(category)
            continue
        if category in seen_categories and category != "method":
            if deduped:
                previous_label, previous_category, previous_extras = deduped[-1]
                if previous_category == category:
                    merged_extras = [
                        *previous_extras,
                        label,
                        *extras,
                    ]
                    deduped[-1] = (
                        previous_label,
                        previous_category,
                        list(dict.fromkeys(merged_extras))[:5],
                    )
            continue
        deduped.append((label, category, extras))
        seen_categories.add(category)
    selected = deduped
    if any(item[1] == "retrieve" for item in deduped) and any(
        item[1] == "prototype" for item in deduped
    ):
        source_signal = _method_figure_normalized_signal_text(
            " ".join(phrases),
            " ".join(
                " ".join([label, *extras])
                for label, _, extras in deduped
            ),
        )
        prototype_feeds_retrieval = any(
            token in source_signal
            for token in (
                "move multiscale",
                "before memory",
                "inside the memory branch",
                "memory branch",
                "retrieval flow",
                "prototype construction",
            )
        )
    else:
        prototype_feeds_retrieval = False
    category_order = {
        "input": 0,
        "transform": 1,
        "prototype": 2 if prototype_feeds_retrieval else 3,
        "retrieve": 3 if prototype_feeds_retrieval else 2,
        "integrate": 4,
        "method": 5,
        "validate": 6,
    }
    selected = sorted(
        enumerate(selected),
        key=lambda item: (
            category_order.get(item[1][1], 99),
            item[0],
        ),
    )
    selected = [item for _, item in selected]
    if len(selected) > 6:
        selected = sorted(
            enumerate(selected),
            key=lambda item: (
                1 if item[1][1] == "method" else 0,
                1 if _method_figure_normalized_signal_text(item[1][0]).startswith("protein structure prediction") else 0,
                item[0],
            ),
        )
        selected = [item for _, item in selected[:6]]
        selected = sorted(
            enumerate(selected),
            key=lambda item: (
                category_order.get(item[1][1], 99),
                item[0],
            ),
        )
        selected = [item for _, item in selected]
    if len(selected) > 5:
        input_index = next(
            (index for index, item in enumerate(selected) if item[1] == "input"),
            -1,
        )
        transform_index = next(
            (index for index, item in enumerate(selected) if item[1] == "transform"),
            -1,
        )
        if input_index >= 0 and transform_index >= 0:
            input_label, _, input_extras = selected[input_index]
            transform_label, transform_category, transform_extras = selected[transform_index]
            selected[transform_index] = (
                transform_label,
                transform_category,
                list(dict.fromkeys([input_label, *input_extras, *transform_extras]))[:5],
            )
            selected = [
                item for index, item in enumerate(selected) if index != input_index
            ]
    if len(selected) > 5:
        selected = [item for item in selected if item[1] != "method"] or selected
    if len(selected) > 5:
        selected = selected[:5]
    return selected


def _method_figure_short_detail_label(value: str) -> str:
    if "\n" in _as_text(value):
        return value
    normalized = _method_figure_normalized_signal_text(value)
    replacements = (
        ("esm esmfold embeddings + sequence input", "Sequence input\nESM/ESMFold features"),
        ("esm esmfold features + sequence input", "Sequence input\nESM/ESMFold features"),
        ("esm esmfold embeddings sequence input", "Sequence input\nESM/ESMFold features"),
        ("esm esmfold features sequence input", "Sequence input\nESM/ESMFold features"),
        ("sequence input esm esmfold", "Sequence input\nESM/ESMFold features"),
        ("sequence input feature", "Sequence input\nFeature extraction"),
        ("time split homology filtered", "time-split\nfiltered memory"),
        ("time split de homology filtered", "time-split\nfiltered memory"),
        ("time split dehomology filtered", "time-split\nfiltered memory"),
        ("time split", "time-split"),
        ("homology filtered", "filtered memory"),
        ("de homology filtered", "filtered memory"),
        ("dehomology filtered", "filtered memory"),
        ("distance orientation buckets", "distance/orientation\nbuckets"),
        ("distance orient buckets", "distance/orientation\nbuckets"),
        ("distance orientation prototypes", "distance/orientation\nprototypes"),
        ("distance orient prototypes", "distance/orientation\nprototypes"),
        ("into pair representation", "into pair repr."),
        ("to pair representation", "to pair repr."),
        ("pair representation", "pair repr."),
    )
    for needle, replacement in replacements:
        if needle in normalized:
            return replacement
    return value


def _method_figure_display_label(value: str) -> str:
    label = _method_figure_clean_label(value, default="", max_chars=64)
    if not label:
        return ""
    if label[0].islower():
        label = label[0].upper() + label[1:]
    return label


def _method_figure_title_prefix(words: list[str], end_index: int, *, max_chars: int = 30) -> str:
    return _method_figure_clean_label(
        " ".join(words[: end_index + 1]),
        default="",
        max_chars=max_chars,
    )


def _method_figure_component_title(label: str) -> str:
    normalized = _method_figure_normalized_signal_text(label)
    clean = _method_figure_clean_label(label, default="", max_chars=64)
    words = clean.split()
    while words and words[0].lower() in {
        "ablation",
        "artifact",
        "final",
        "main",
        "planned",
        "primary",
        "result",
        "results",
    }:
        words = words[1:]
    if not words:
        return "Method module"

    def through_token(tokens: tuple[str, ...], *, max_chars: int = 30) -> str:
        for index, word in enumerate(words):
            word_normalized = _method_figure_normalized_signal_text(word)
            if any(token in word_normalized for token in tokens):
                return _method_figure_display_label(
                    _method_figure_title_prefix(words, index, max_chars=max_chars)
                )
        return ""

    for tokens in (
        ("input",),
        ("encoder",),
        ("embedding",),
        ("filter", "filtered"),
        ("split",),
        ("retrieval", "retrieve"),
        ("memory",),
        ("fragment",),
        ("window",),
        ("prototype",),
        ("bias", "injection"),
        ("representation",),
        ("module",),
        ("prediction",),
        ("screening",),
        ("validation", "evaluation", "score"),
        ("output",),
    ):
        title = through_token(tokens)
        if title:
            if "memory" in normalized and "retrieval" in normalized:
                return "Memory retrieval"
            return title

    suffixes = (
        "input",
        "encoder",
        "embedding",
        "filter",
        "filtered",
        "split",
        "memory",
        "retrieval",
        "window",
        "prototypes",
        "prototype",
        "aggregation",
        "injection",
        "representation",
        "module",
        "calibration",
        "evaluation",
        "validation",
        "prediction",
        "screening",
        "output",
    )
    for size in range(min(3, len(words)), 0, -1):
        candidate = " ".join(words[:size])
        candidate_normalized = _method_figure_normalized_signal_text(candidate)
        if any(token in candidate_normalized for token in suffixes) or size == 1:
            return _method_figure_display_label(candidate)
    return _method_figure_display_label(" ".join(words[:3])) or "Method module"


def _method_figure_component_detail(label: str, title: str) -> str:
    remaining = _method_figure_clean_label(label, default="", max_chars=64)
    title_normalized = _method_figure_normalized_signal_text(title)
    remaining_words = []
    for word in remaining.split():
        if word.lower() in {"and", "or", "with", "the", "a", "an"}:
            continue
        if word.lower() in title_normalized.split():
            continue
        remaining_words.append(word)
    return _method_figure_clean_label(
        " ".join(remaining_words),
        default="",
        max_chars=34,
    )


def _method_figure_component_extra_detail(
    extras: list[str],
    *,
    title: str = "",
    existing_detail: str = "",
) -> str:
    detail_labels: list[str] = []
    seen_text = _method_figure_normalized_signal_text(title, existing_detail)
    for extra in extras:
        title = _method_figure_component_title(extra)
        detail = _method_figure_component_detail(extra, title)
        for candidate in (title, detail):
            candidate = _method_figure_clean_label(
                candidate,
                default="",
                max_chars=42,
            )
            if not candidate:
                continue
            candidate_normalized = _method_figure_normalized_signal_text(candidate)
            if candidate_normalized in {
                "ablation",
                "artifact",
                "final",
                "main",
                "method module",
                "planned",
                "primary",
                "result",
                "results",
            }:
                continue
            candidate_tokens = [
                token
                for token in candidate_normalized.split()
                if len(token) > 2
            ]
            if candidate_normalized in seen_text or (
                candidate_tokens
                and all(token in seen_text for token in candidate_tokens)
            ):
                continue
            if candidate.lower() not in {item.lower() for item in detail_labels}:
                detail_labels.append(candidate)
                seen_text = f"{seen_text} {candidate_normalized}".strip()
                break
        if len(detail_labels) >= 2:
            break
    return _method_figure_clean_label(" + ".join(detail_labels), default="", max_chars=72)


def _method_figure_evidence_conditioned_title(
    *,
    label: str,
    category: str,
    extras: list[str],
) -> str:
    combined = _method_figure_normalized_signal_text(label, " ".join(extras))
    if category == "transform":
        if "esm" in combined and "esmfold" in combined:
            return "ESM/ESMFold features"
    if category == "retrieve":
        if (
            "local geometric memory" in combined
            and ("retrieval" in combined or "retrieve" in combined)
        ):
            return "Local geometric\nMemory retrieval"
        if "frozen local memory construction" in combined:
            return "Frozen local\ngeometric memory"
        if "frozen local geometric memory retrieval" in combined:
            return "Local geometric\nMemory retrieval"
        if (
            "local geometric memory retrieval" in combined
            or (
                "local geometric memory" in combined
                and ("retrieval" in combined or "retrieve" in combined)
            )
        ):
            return "Local geometric\nMemory retrieval"
        if "memory" in combined and (
            "time split" in combined or "temporal split" in combined
        ) and (
            "homology" in combined
            or "filter" in combined
            or "filtered" in combined
        ):
            return "Time-split\nMemory retrieval"
        if "memory retrieval" in combined or (
            "memory" in combined and "retrieval" in combined
        ):
            return "Memory retrieval"
    if category == "prototype":
        if (
            "multiscale local prototype" in combined
            or "multiscale fragment prototype construction" in combined
            or (
                "multiscale" in combined
                and "distance orientation" in combined
                and "prototype" in combined
            )
        ):
            return "Multiscale local\nprototypes"
        if "multiscale" in combined and "fragment" in combined:
            return "Multiscale\nfragments"
        if (
            "multiscale" in combined
            and (
                "prototype" in combined
                or "local" in combined
                or "retrieval flow" in combined
            )
        ):
            return "Multiscale local\nprototypes"
        if ("8 12 16" in combined or "8/12/16" in combined) and "fragment" in combined:
            return "8/12/16 fragments"
        if "distance" in combined and (
            "orientation" in combined or "orient" in combined
        ):
            return "Distance/orient.\nprototypes"
        if "geometric prototype" in combined:
            return "Geometric prototypes"
    if category == "integrate":
        if "pair representation" in combined and "structure module" in combined and "pair bias" not in combined:
            return "Structure module"
        if "structure module" in combined and "pair bias" not in combined:
            return "Structure module"
        if "residual" in combined and "pair bias" in combined:
            return "Residual\npair-bias"
        if "pair bias" in combined:
            return "Pair bias injection" if "injection" in combined else "Pair bias"
    if category == "validate":
        if (
            ("predicted structure" in combined or "structure output" in combined)
            and ("tm score" in combined or "cameo" in combined or "evaluation" in combined)
        ):
            return "Predicted structure"
        if "single sequence" in combined and "tm score" in combined:
            return "CAMEO\nTM-score"
        if "tm score" in combined:
            return "CAMEO\nTM-score" if "cameo" in combined else "TM-score"
    return _method_figure_component_title(label)


def _method_figure_evidence_conditioned_details(
    *,
    category: str,
    label: str,
    extras: list[str],
    title: str,
    base_detail: str,
) -> str:
    combined = _method_figure_normalized_signal_text(label, " ".join(extras))
    visible = _method_figure_normalized_signal_text(title, base_detail)
    details: list[str] = []

    def add_if_missing(display_label: str) -> None:
        nonlocal visible
        cleaned = _method_figure_clean_label(
            display_label,
            default="",
            max_chars=42,
        )
        if not cleaned:
            return
        normalized = _method_figure_normalized_signal_text(cleaned)
        if f" {normalized} " in f" {visible} ":
            return
        if cleaned.lower() in {item.lower() for item in details}:
            return
        details.append(cleaned)
        visible = f"{visible} {normalized}".strip()

    if category == "retrieve":
        if "homology" in combined and "memory" in combined and (
            "time split" in combined or "temporal split" in combined
        ):
            detail_lines: list[str] = []
            label_signal = _method_figure_normalized_signal_text(label)
            if (
                "homology filtered" in label_signal
                or "homology filter" in label_signal
                or "strict homology filtering" in combined
                or "strict homology filtered" in combined
            ):
                detail_lines.append("time-split")
                detail_lines.append("homology-filtered")
            elif "de homology" in combined or "dehomology" in combined:
                detail_lines.append("time-split")
                detail_lines.append("de-homology filter")
            elif (
                "homology filtered" in combined
                or "homology filter" in combined
                or "strict" in combined
            ):
                detail_lines.append("time-split")
                detail_lines.append("homology-filtered")
            elif "frozen" in combined:
                detail_lines.append("frozen memory")
            elif len(detail_lines) < 2 and "local" in combined and "geometric" in combined:
                detail_lines.append("local geometry")
            elif len(detail_lines) < 2 and _method_figure_signal_has_window_lengths(combined):
                detail_lines.append(
                    "8/12/16 fragments"
                    if "fragment" in combined
                    else "8/12/16 windows"
                )
            return "\n".join(detail_lines[:2]) or "retrieval bank"
        if ("8 12 16" in combined or "8/12/16" in combined) and (
            "fragment" in combined or "window" in combined
        ):
            add_if_missing("8/12/16 windows")
        if "strict time split de homology" in combined or (
            "time split" in combined
            and ("de homology" in combined or "homology filter" in combined)
        ):
            add_if_missing("time-split homology-filtered")
        elif "strict" in combined and "time split" in combined:
            add_if_missing("Strict time-split")
        elif "temporal split" in combined:
            add_if_missing("Temporal split")
        elif "time split" in combined:
            add_if_missing("Time-split")
        has_frozen = "frozen" in combined
        has_local_geometric_memory = "local geometric memory" in combined
        if "de homology" in combined or (
            "homology" in combined and "filter" in combined
        ):
            if "filtered" in combined:
                add_if_missing("homology-filtered")
            else:
                add_if_missing("homology filter")
        if has_frozen and has_local_geometric_memory:
            add_if_missing("Frozen local geometric memory")
        elif has_frozen:
            add_if_missing("Frozen")
        if has_local_geometric_memory:
            add_if_missing("Local geometric memory")
        elif "geometric memory" in combined:
            add_if_missing("Geometric memory")
        if "memory" in combined and "geometric memory" not in combined:
            add_if_missing("Memory")
        if "memory retrieval" in combined or (
            "memory" in combined and "retrieval" in combined
        ):
            add_if_missing("Memory retrieval")
    elif category == "prototype":
        if _method_figure_signal_has_window_lengths(combined) and (
            "value" in combined or "values" in combined
        ):
            if "distance" in combined and (
                "orientation" in combined or "orient" in combined
            ):
                return "distance/orientation\nbuckets + values"
            return "local geometry\nvalues"
        if "distance" in combined and (
            "orientation" in combined or "orient" in combined
        ):
            if _method_figure_signal_has_window_lengths(combined):
                return "8/12/16 windows\ndistance/orientation buckets"
            return "distance/orientation\nbuckets"
        if "multiscale" in combined and (
            "fragment" in combined
            or "prototype" in combined
            or _method_figure_signal_has_window_lengths(combined)
        ):
            detail_lines = []
            if "distance" in combined and (
                "orientation" in combined or "orient" in combined
            ):
                if _method_figure_signal_has_window_lengths(combined):
                    detail_lines.append("8/12/16 windows")
                    detail_lines.append("distance/orientation buckets")
                else:
                    detail_lines.append("distance/orientation")
                    detail_lines.append("buckets")
            elif _method_figure_signal_has_window_lengths(combined):
                if "prototype" in combined:
                    detail_lines.append("geometric prototypes")
                    detail_lines.append("8/12/16 windows")
                else:
                    detail_lines.append("overlapping windows")
                    if "value" in combined or "values" in combined:
                        detail_lines.append("prototype values")
            elif "fragment" in combined:
                detail_lines.append("multiscale fragments")
            elif "local" in combined or "prototype" in combined:
                detail_lines.append("local prototypes")
            elif "local" in combined:
                detail_lines.append("local fragments")
            return "\n".join(detail_lines[:2]) or "geometric prototypes"
        if "distance" in combined and ("orientation" in combined or "orient" in combined):
            return "distance/orientation\nbuckets"
        if ("8 12 16" in combined or "8/12/16" in combined) and "fragment" in combined:
            add_if_missing("8/12/16 windows")
        elif "8 12 16" in combined or "8/12/16" in combined:
            add_if_missing("8/12/16 windows")
        if "local" in combined and "distance" in combined and "orientation" in combined:
            add_if_missing("distance/orientation buckets")
        elif "distance" in combined and ("orientation" in combined or "orient" in combined):
            add_if_missing("distance/orientation buckets")
        if "multiscale" in combined and "fragment" in combined:
            add_if_missing("Multiscale fragments")
        if "local geometric prototype" in combined:
            add_if_missing("Local geometric prototypes")
        if "geometric prototype" in combined:
            add_if_missing("Geometric prototypes")
    elif category == "integrate":
        if "pair representation" in combined:
            if "structure module" in combined or "module" in combined:
                if "residual" in combined or "pair bias" in combined:
                    return "into pair\nrepresentation"
                return "pair representation\nstructure module"
            return "pair representation"
        if "pair representation" in combined and "structure module" in combined:
            add_if_missing("into pair representation")
            return _method_figure_clean_label(
                " ".join(details),
                default=base_detail,
                max_chars=88,
            )
        if "local" in combined and "distance" in combined and "orientation" in combined:
            add_if_missing("local distance/orient. prototypes")
        elif "prototype" in combined:
            add_if_missing("from prototypes")
        if "residual" in combined and "pair bias" in combined:
            add_if_missing("add residual pair-bias")
        if "pair representation" in combined:
            add_if_missing("to pair representation")
        if "structure module" in combined:
            add_if_missing("then module")
    elif category == "method":
        if "pair bias" in combined:
            add_if_missing("Pair bias input")
        if "structure module" in combined:
            add_if_missing("Structure module")
    elif category == "validate":
        if (
            "predicted structure" in combined
            or "structure output" in combined
        ) and "tm score" in combined:
            return "Predicted structure\nsingle-sequence TM-score"
        if "single sequence" in combined and "tm score" in combined:
            return "single-sequence TM-score evaluation"
        if "structure" in combined and (
            "tm score" in combined or "cameo" in combined or "evaluation" in combined
        ):
            return "CAMEO TM-score\nevaluation"
        if "single sequence" in combined:
            add_if_missing("single-sequence")
        if "low homology" in combined:
            add_if_missing("low-homology targets")
        if "tm score" in combined:
            add_if_missing("TM-score evaluation")
        if details:
            pass
        elif "validation" in combined:
            add_if_missing("validation")
        elif "evaluation" in combined:
            add_if_missing("evaluation")
    elif category == "input":
        if "single sequence" in combined:
            add_if_missing("Single sequence")
        elif "sequence" in combined:
            add_if_missing("Sequence source")
    elif category == "transform":
        if "single sequence" in combined:
            add_if_missing("single-sequence input")
        elif "sequence input" in combined:
            add_if_missing("Sequence input")
        if "msa" in combined or "template" in combined:
            add_if_missing("no MSA/template")
        if "esm" in combined and "esmfold" in combined:
            add_if_missing("ESM/ESMFold features")
        elif "embedding" in combined:
            add_if_missing("Feature embeddings")

    if not details:
        return base_detail
    if category == "transform":
        has_single_sequence = any(
            "single sequence" in _method_figure_normalized_signal_text(detail)
            for detail in details
        )
        has_no_msa_template = any(
            "msa" in _method_figure_normalized_signal_text(detail)
            or "template" in _method_figure_normalized_signal_text(detail)
            for detail in details
        )
        if has_single_sequence and has_no_msa_template:
            return "single-sequence\nno MSA/template"
        if has_no_msa_template and (
            "esmfold" in combined or "no msa" in combined or "no template" in combined
        ):
            return "single-sequence\nno MSA/template"
    return _method_figure_short_detail_label(
        _method_figure_clean_label(
            " ".join(details),
            default=base_detail,
            max_chars=88,
        )
    )


def _method_figure_publication_safe_subtitle(
    *,
    category: str,
    title: str,
    detail: str,
    label: str,
    extras: list[str],
) -> str:
    signal = _method_figure_normalized_signal_text(
        title,
        detail,
        label,
        " ".join(extras),
    )
    if category == "input":
        return "Input"
    if category == "transform":
        if any(token in signal for token in ("feature", "embedding", "encoder", "esm")):
            return "Extract features"
        return "Encode"
    if category == "retrieve":
        if (
            "memory" in signal
            and "frozen" in signal
            and "local" in signal
            and "geometric" in signal
        ):
            return "Frozen local\ngeometric memory"
        if "memory" in signal and "local" in signal and "geometric" in signal:
            return "Local geometric"
        if "memory" in signal:
            return "Memory retrieval"
        if (
            "frozen" in signal
            and "local" in signal
            and "geometric" in signal
            and "memory" in signal
        ):
            return "Frozen local geometric"
        if "frozen" in signal and "local" in signal and "memory" in signal:
            return "Frozen local memory"
        if "frozen" in signal and "memory" in signal:
            return "Frozen retrieval"
        if "frozen" in signal and ("time split" in signal or "de homology" in signal):
            return "Frozen source"
        if "memory" in signal:
            return "Memory retrieval"
        if "filter" in signal or "split" in signal:
            return "Filtered source"
        return "Retrieve"
    if category == "prototype":
        if _method_figure_signal_has_window_lengths(signal) and "fragment" in signal:
            return "8/12/16 fragments"
        if _method_figure_signal_has_window_lengths(signal):
            return "8/12/16 windows"
        if "prototype" in signal:
            return "Geometric prototypes"
        if "fragment" in signal:
            return "Local fragments"
        if "distance" in signal or "orientation" in signal:
            return "Local geometry"
        if "prototype" in signal:
            return "Prototype aggregation"
        return "Aggregate"
    if category == "integrate":
        if "structure module" in signal:
            return "Before structure module"
        if "pair representation" in signal and ("residual" in signal or "pair bias" in signal):
            return "Pair representation"
        if "module" in signal and ("pair" in signal or "representation" in signal):
            return "Before structure"
        if "pair" in signal and ("bias" in signal or "injection" in signal):
            return "Pair-bias injection"
        if "representation" in signal:
            return "Representation update"
        return "Integrate"
    if category == "validate":
        if "predicted" in signal or "structure output" in signal:
            return "Structure output"
        return "Evaluation" if "evaluation" in signal or "score" in signal else "Validate"
    return "Method"


def _method_figure_publication_safe_component_blocks(
    *,
    brief: dict[str, Any],
    feedback: dict[str, Any],
) -> list[dict[str, str]]:
    source_text = _method_figure_source_text(brief=brief, feedback=feedback)
    positive_source_text = _method_figure_positive_signal_text(source_text)
    phrases = _method_figure_candidate_phrases_from_text(source_text)
    selected = _method_figure_select_component_labels(phrases)
    if len(selected) < 3:
        return []
    blocks: list[dict[str, str]] = []
    for label, category, extras in selected[:6]:
        context_extras = [*extras, positive_source_text]
        title = _method_figure_evidence_conditioned_title(
            label=label,
            category=category,
            extras=extras,
        )
        detail = _method_figure_component_detail(label, title)
        extra_detail = _method_figure_component_extra_detail(
            extras,
            title=title,
            existing_detail=detail,
        )
        if extra_detail:
            detail = _method_figure_clean_label(
                " + ".join(item for item in (detail, extra_detail) if item),
                default="",
                max_chars=88,
            )
        detail = _method_figure_evidence_conditioned_details(
            category=category,
            label=label,
            extras=context_extras,
            title=title,
            base_detail=detail,
        )
        detail = _method_figure_short_detail_label(detail)
        subtitle = _method_figure_publication_safe_subtitle(
            category=category,
            title=title,
            detail=detail,
            label=label,
            extras=context_extras,
        )
        blocks.append(
            {
                "title": title,
                "subtitle": subtitle,
                "detail": detail,
            }
        )
    return blocks


def _method_figure_compact_pipeline_label(value: Any, *, default: str = "") -> str:
    raw_text = _as_text(value)
    if not raw_text:
        return default
    normalized = raw_text.lower().replace("_", " ").replace("-", " ")
    pattern_labels = [
        (("sequence", "input"), "Sequence input"),
        (("local", "geometric", "memory"), "Local geometric memory"),
        (("memory", "retrieval"), "Memory retrieval"),
        (("temporal", "split"), "Temporal split"),
        (("time", "split"), "Temporal split"),
        (("de", "homology"), "De-homology filter"),
        (("homology", "filter"), "De-homology filter"),
        (("fragment", "retrieval"), "Fragment retrieval"),
        (("pair", "bias"), "Pair bias injection"),
        (("pair", "representation"), "Pair representation"),
        (("tm", "score"), "TM-score validation"),
        (("cameo",), "CAMEO validation"),
        (("evaluation",), "Evaluation"),
        (("validation",), "Validation"),
    ]
    for required_tokens, label in pattern_labels:
        if all(token in normalized for token in required_tokens):
            return label
    return _method_figure_clean_label(raw_text, default=default, max_chars=26)


def _method_figure_phrase_has_method_signal(value: Any) -> bool:
    normalized = _method_figure_normalized_signal_text(value)
    if not normalized:
        return False
    method_token_groups = (
        ("sequence", "input"),
        ("esmfold",),
        ("esm",),
        ("local", "geometric", "memory"),
        ("geometric", "memory"),
        ("memory", "retrieval"),
        ("temporal", "split"),
        ("time", "split"),
        ("de", "homology"),
        ("homology", "filter"),
        ("fragment", "retrieval"),
        ("prototype",),
        ("pair", "bias"),
        ("pair", "representation"),
        ("structure", "module"),
        ("tm", "score"),
        ("cameo",),
        ("evaluation",),
        ("validation",),
    )
    return any(
        all(token in normalized for token in token_group)
        for token_group in method_token_groups
    )


def _method_figure_feedback_phrase_is_generic_action(value: Any) -> bool:
    normalized = _method_figure_normalized_signal_text(value)
    if not normalized:
        return True
    action_prefixes = (
        "redraw",
        "regenerate",
        "increase",
        "remove",
        "replace",
        "use",
        "ensure",
        "move",
        "revise",
        "change",
        "fix",
        "simplify",
        "reserve",
        "make",
    )
    if normalized.startswith(action_prefixes) and not _method_figure_phrase_has_method_signal(
        value
    ):
        return True
    generic_fragments = (
        "generic label",
        "placeholder footer",
        "available canvas",
        "readable at aaai",
        "font size",
        "smallest labels",
        "tiny matrix",
        "compact annotations",
    )
    return any(fragment in normalized for fragment in generic_fragments)


def _method_figure_feedback_pipeline_labels(feedback: dict[str, Any]) -> list[str]:
    texts: list[str] = []
    for key in ("revision_actions", "problems"):
        texts.extend(
            _as_text(item)
            for item in _as_list(feedback.get(key, []))
            if _as_text(item)
        )
    labels: list[str] = []
    for text in texts:
        candidates: list[tuple[str, bool]] = []
        if re.search(r"\bpipeline\s*:", text, flags=re.IGNORECASE):
            candidates.append(
                (
                    re.split(r"\bpipeline\s*:", text, maxsplit=1, flags=re.IGNORECASE)[-1],
                    True,
                )
            )
        elif "->" in text:
            candidates.append((text, True))
        elif _method_figure_phrase_has_method_signal(text):
            candidates.append((text, False))
        for candidate, explicit_pipeline in candidates:
            for phrase in re.split(r"\s*(?:->|,|;)\s*", candidate):
                if not explicit_pipeline and (
                    _method_figure_feedback_phrase_is_generic_action(phrase)
                    or not _method_figure_phrase_has_method_signal(phrase)
                ):
                    continue
                label = _method_figure_compact_pipeline_label(phrase)
                if not label:
                    continue
                if label.lower() in {
                    "redraw as a landscape",
                    "regenerate with readable labels",
                }:
                    continue
                if label.lower() not in {item.lower() for item in labels}:
                    labels.append(label)
                if len(labels) >= 5:
                    return labels
    return labels


def _method_figure_keyword_candidates(brief: dict[str, Any]) -> list[str]:
    source_parts: list[str] = []
    source_parts.append(_as_text(brief.get("hypothesis_text", "")))
    for item in _as_list(brief.get("primary_claims", [])):
        if isinstance(item, dict):
            source_parts.append(_as_text(item.get("claim_text", "")))
    for item in _as_list(brief.get("planning_units", [])):
        if isinstance(item, dict):
            source_parts.append(_as_text(item.get("artifact_unit_id", "")))
            source_parts.append(_as_text(item.get("unit_kind", "")))
            source_parts.extend(_as_text(ref) for ref in _as_list(item.get("evidence_refs", [])))
    raw_text = _method_figure_positive_signal_text(
        ". ".join(part for part in source_parts if part)
    )
    stopwords = {
        "and",
        "the",
        "for",
        "with",
        "from",
        "this",
        "that",
        "core",
        "claim",
        "result",
        "final",
        "metric",
        "stage",
        "table",
        "figure",
        "planned",
        "paper",
        "method",
        "evidence",
        "innovation",
        "component",
        "components",
        "scientific",
        "intuition",
        "prediction",
    }
    scored_candidates: list[tuple[int, int, str]] = []
    for token in re.findall(r"[A-Za-z][A-Za-z0-9_-]{2,}", raw_text):
        normalized = token.strip("_-")
        if not normalized or normalized.lower() in stopwords:
            continue
        if len(normalized) > 28:
            continue
        has_signal = (
            "_" in normalized
            or "-" in normalized
            or any(ch.isupper() for ch in normalized[1:])
            or any(ch.isdigit() for ch in normalized)
        )
        label = _method_figure_clean_label(
            normalized,
            default="Method",
            max_chars=24,
        )
        if not label:
            continue
        if label.lower() in {item[2].lower() for item in scored_candidates}:
            continue
        score = 0
        if "_" in normalized or "-" in normalized:
            score += 5
        if any(ch.isupper() for ch in normalized[1:]):
            score += 4
        if any(ch.isdigit() for ch in normalized):
            score += 2
        if normalized.isupper() and len(normalized) <= 8:
            score += 3
        if not has_signal:
            score -= 2
        scored_candidates.append((score, len(scored_candidates), label))
    scored_candidates.sort(key=lambda item: (-item[0], item[1]))
    return [label for _, _, label in scored_candidates[:6]]


def _local_method_figure_blocks(
    paper_figure_data_payload: dict[str, Any],
) -> list[dict[str, str]]:
    codex_main = _as_dict(paper_figure_data_payload.get("codex_managed_main_figure", {}))
    brief = _compact_method_figure_brief(_as_dict(codex_main.get("method_figure_brief", {})))
    feedback = _as_dict(codex_main.get("review_feedback", {}))
    feedback_labels = _method_figure_feedback_pipeline_labels(feedback)
    if _method_figure_feedback_requests_publication_safe_layout(feedback):
        full_brief = _as_dict(codex_main.get("method_figure_brief", {}))
        component_blocks = _method_figure_publication_safe_component_blocks(
            brief=full_brief or brief,
            feedback=feedback,
        )
        if component_blocks:
            return component_blocks
        titles = _method_figure_publication_safe_titles(
            brief=full_brief or brief,
            feedback=feedback,
        )
        subtitle_by_category = {
            "input": "Input",
            "transform": "Transform",
            "retrieve": "Retrieve",
            "prototype": "Aggregate",
            "integrate": "Integrate",
            "validate": "Validate",
            "method": "Method",
        }
        return [
            {
                "title": title,
                "subtitle": subtitle_by_category.get(
                    _method_figure_component_category(title),
                    "Method",
                ),
            }
            for index, title in enumerate(titles[:5])
        ]
    if len(feedback_labels) >= 4:
        titles = feedback_labels[:5]
        if len(titles) < 5:
            titles.append("Evaluation")
        subtitles = ["Input", "Filter", "Retrieval", "Model update", "Validation"]
        return [
            {
                "title": title,
                "subtitle": subtitles[index] if index < len(subtitles) else "",
            }
            for index, title in enumerate(titles[:5])
        ]

    full_brief = _as_dict(codex_main.get("method_figure_brief", {}))
    component_blocks = _method_figure_publication_safe_component_blocks(
        brief=full_brief or brief,
        feedback=feedback,
    )
    if len(component_blocks) >= 4:
        return component_blocks[:5]

    domain_label = _method_figure_clean_label(
        brief.get("domain", ""),
        default="Input data",
        max_chars=22,
    )
    keywords = _method_figure_keyword_candidates(brief)
    method_label = keywords[0] if keywords else "Method module"
    analysis_label = keywords[1] if len(keywords) > 1 else "Model analysis"
    planning_units = [
        item
        for item in _as_list(brief.get("planning_units", []))
        if isinstance(item, dict)
    ]
    evidence_count = len(
        {
            _as_text(ref)
            for item in planning_units
            for ref in _as_list(item.get("evidence_refs", []))
            if _as_text(ref)
        }
    )
    evidence_note = (
        f"{evidence_count} source ids" if evidence_count else "Claim linked"
    )
    review_note = "Readable redraw" if feedback else "Reviewed output"
    return [
        {
            "title": "Input data",
            "subtitle": domain_label,
        },
        {
            "title": method_label,
            "subtitle": evidence_note,
        },
        {
            "title": analysis_label,
            "subtitle": "Core module",
        },
        {
            "title": keywords[2] if len(keywords) > 2 else "Model analysis",
            "subtitle": "Result analysis",
        },
        {
            "title": "Validation",
            "subtitle": review_note,
        },
    ]


def _method_figure_wrap_lines(
    value: Any,
    *,
    max_chars: int,
    max_lines: int,
) -> list[str]:
    raw_text = _as_text(value)
    if "\n" in raw_text:
        forced_lines = [
            _method_figure_clean_label(line, default="", max_chars=120)
            for line in raw_text.splitlines()
            if _method_figure_clean_label(line, default="", max_chars=120)
        ]
        if forced_lines:
            return forced_lines[:max_lines]
    text = _method_figure_clean_label(value, default="", max_chars=120)
    if not text:
        return []
    lines: list[str] = []
    current = ""
    for word in text.split():
        if len(word) > max_chars:
            if current:
                lines.append(current)
                current = ""
                if len(lines) >= max_lines:
                    break
            lines.append(word)
            if len(lines) >= max_lines:
                break
            continue
        candidate = (current + " " + word).strip()
        if current and len(candidate) > max_chars:
            lines.append(current)
            current = word
            if len(lines) >= max_lines:
                break
        else:
            current = candidate
    if current and len(lines) < max_lines:
        lines.append(current)
    return lines[:max_lines]


def _method_figure_svg_text_lines(
    *,
    x: float,
    y: float,
    lines: list[str],
    font_size: int,
    fill: str,
    weight: str = "400",
    line_height: int = 28,
) -> list[str]:
    if not lines:
        return []
    start_y = y - ((len(lines) - 1) * line_height / 2)
    return [
        (
            f'<text x="{x:.0f}" y="{start_y + index * line_height:.0f}" '
            'text-anchor="middle" font-family="Arial, Helvetica, sans-serif" '
            f'font-size="{font_size}" font-weight="{weight}" fill="{fill}">'
            + _method_figure_svg_escape(line)
            + "</text>"
        )
        for index, line in enumerate(lines)
    ]


def _method_figure_svg_motif(
    *,
    block: dict[str, str],
    x: float,
    y: float,
    width: float,
    fill: str,
) -> list[str]:
    signal = _method_figure_normalized_signal_text(
        block.get("title", ""),
        block.get("subtitle", ""),
        block.get("detail", ""),
    )
    motif_y = y
    if "predicted" in signal or "structure output" in signal:
        center_x = x + width / 2
        ribbon_upper = (
            f"M {center_x - 64:.0f} {motif_y + 42:.0f} "
            f"C {center_x - 44:.0f} {motif_y + 8:.0f}, "
            f"{center_x - 18:.0f} {motif_y + 8:.0f}, "
            f"{center_x - 2:.0f} {motif_y + 34:.0f} "
            f"S {center_x + 30:.0f} {motif_y + 70:.0f}, "
            f"{center_x + 52:.0f} {motif_y + 34:.0f}"
        )
        ribbon_lower = (
            f"M {center_x - 64:.0f} {motif_y + 58:.0f} "
            f"C {center_x - 42:.0f} {motif_y + 28:.0f}, "
            f"{center_x - 16:.0f} {motif_y + 28:.0f}, "
            f"{center_x + 2:.0f} {motif_y + 52:.0f} "
            f"S {center_x + 28:.0f} {motif_y + 86:.0f}, "
            f"{center_x + 52:.0f} {motif_y + 50:.0f}"
        )
        return [
            f'<g data-method-motif="structure-output" fill="none" stroke="{fill}" stroke-width="5" stroke-linecap="round" stroke-linejoin="round">',
            f'<path d="{ribbon_upper}"/>',
            f'<path d="{ribbon_lower}" opacity="0.72"/>',
            f'<ellipse cx="{center_x - 34:.0f}" cy="{motif_y + 28:.0f}" rx="20" ry="10" transform="rotate(-22 {center_x - 34:.0f} {motif_y + 28:.0f})" fill="#ffffff" stroke="{fill}" stroke-width="4"/>',
            f'<ellipse cx="{center_x + 24:.0f}" cy="{motif_y + 62:.0f}" rx="22" ry="10" transform="rotate(25 {center_x + 24:.0f} {motif_y + 62:.0f})" fill="#ffffff" stroke="{fill}" stroke-width="4"/>',
            f'<circle cx="{center_x - 64:.0f}" cy="{motif_y + 50:.0f}" r="5" fill="{fill}" stroke="none"/>',
            f'<circle cx="{center_x - 2:.0f}" cy="{motif_y + 43:.0f}" r="5" fill="{fill}" stroke="none"/>',
            f'<circle cx="{center_x + 52:.0f}" cy="{motif_y + 42:.0f}" r="5" fill="{fill}" stroke="none"/>',
            "</g>",
        ]
    if "distance" in signal or "orientation" in signal or "bucket" in signal:
        lines = [
            f'<g data-method-motif="pair-matrix" fill="none" stroke="{fill}" stroke-width="3">',
        ]
        cell = 18
        start_x = x + width / 2 - 36
        for row in range(3):
            for col in range(3):
                cell_fill = "#F8FAFC" if (row + col) % 2 else "#ffffff"
                lines.append(
                    f'<rect x="{start_x + col * cell:.0f}" y="{motif_y + row * cell:.0f}" width="{cell}" height="{cell}" fill="{cell_fill}"/>'
                )
        lines.extend(
            [
                f'<circle cx="{start_x + 9:.0f}" cy="{motif_y + 9:.0f}" r="4" fill="{fill}" stroke="none"/>',
                f'<circle cx="{start_x + 45:.0f}" cy="{motif_y + 45:.0f}" r="4" fill="{fill}" stroke="none"/>',
            ]
        )
        lines.append("</g>")
        return lines
    if "memory" in signal or "8/12/16" in signal:
        return [
            f'<g data-method-motif="memory-bank" fill="none" stroke="{fill}" stroke-width="4">',
            f'<rect x="{x + width / 2 - 48:.0f}" y="{motif_y:.0f}" width="96" height="14" rx="5"/>',
            f'<rect x="{x + width / 2 - 38:.0f}" y="{motif_y + 22:.0f}" width="76" height="14" rx="5"/>',
            f'<rect x="{x + width / 2 - 28:.0f}" y="{motif_y + 44:.0f}" width="56" height="14" rx="5"/>',
            "</g>",
        ]
    if "pair bias" in signal or "pair representation" in signal:
        center_x = x + width / 2
        lines = [
            f'<g data-method-motif="pair-bias-injection" fill="none" stroke="{fill}" stroke-width="4" stroke-linecap="round">',
            f'<rect x="{center_x - 64:.0f}" y="{motif_y + 5:.0f}" width="42" height="42" rx="6"/>',
            f'<line x1="{center_x - 12:.0f}" y1="{motif_y + 26:.0f}" x2="{center_x + 24:.0f}" y2="{motif_y + 26:.0f}"/>',
            f'<polygon points="{center_x + 34:.0f},{motif_y + 26:.0f} {center_x + 18:.0f},{motif_y + 16:.0f} {center_x + 18:.0f},{motif_y + 36:.0f}" fill="{fill}" stroke="none"/>',
        ]
        cell = 14
        matrix_x = center_x + 46
        matrix_y = motif_y + 4
        for row in range(3):
            for col in range(3):
                lines.append(
                    f'<rect x="{matrix_x + col * cell:.0f}" y="{matrix_y + row * cell:.0f}" width="{cell}" height="{cell}" fill="#ffffff"/>'
                )
        lines.append("</g>")
        return lines
    return []


def _method_figure_layout(*, publication_safe: bool, block_count: int) -> dict[str, int]:
    width = 1536
    height = 640 if publication_safe else 720
    block_width = 260 if publication_safe and block_count <= 5 else (228 if publication_safe else 230)
    block_height = 390 if publication_safe else 184
    top = 118 if publication_safe else 255
    left = 30 if publication_safe else 72
    return {
        "width": width,
        "height": height,
        "block_width": block_width,
        "block_height": block_height,
        "top": top,
        "left": left,
    }


def _method_figure_palette(paper_figure_data_payload: dict[str, Any]) -> list[str]:
    codex_main = _as_dict(paper_figure_data_payload.get("codex_managed_main_figure", {}))
    raw_palette = [
        _as_text(item)
        for item in _as_list(codex_main.get("palette", []))
        if _as_text(item)
    ] or list(OFFICIAL_PLOT_PALETTE)
    palette: list[str] = []
    for value in raw_palette:
        if re.match(r"^#[0-9A-Fa-f]{6}$", value) and value not in palette:
            palette.append(value)
        if len(palette) >= 5:
            break
    return palette or ["#D6404E", "#8DA0CB", "#FC8D62", "#66C2A5", "#555555"]


def _local_method_figure_needs_branch_graph(
    paper_figure_data_payload: dict[str, Any],
) -> bool:
    codex_main = _as_dict(paper_figure_data_payload.get("codex_managed_main_figure", {}))
    brief = _as_dict(codex_main.get("method_figure_brief", {}))
    feedback = _as_dict(codex_main.get("review_feedback", {}))
    feedback_text = _method_figure_feedback_text(feedback)
    if not feedback_text:
        return False
    if bool(feedback.get("preserve_branch_graph", False)):
        return True
    signal_text = _method_figure_normalized_signal_text(
        _method_figure_source_text(brief=brief, feedback=feedback)
    )
    has_retrieval = any(
        token in signal_text
        for token in ("retriev", "retrieve", "retrieval", "matching")
    )
    has_integration = any(
        token in signal_text
        for token in ("inject", "integration", "integrate", "fusion", "bias")
    )
    has_evaluation = any(
        token in signal_text
        for token in ("evaluat", "validation", "benchmark", "metric", "prediction")
    )
    normalized_feedback = _method_figure_normalized_signal_text(feedback_text)
    explicit_graph_feedback = any(
        token in normalized_feedback
        for token in (
            "shared retrieval",
            "same retrieval",
            "retrieval matching",
            "comparison path",
            "comparison operation",
            "comparison evaluation",
            "reference target",
            "ground truth",
            "ground-truth",
            "predicted output",
            "model output",
        )
    )
    return has_retrieval and has_integration and has_evaluation and explicit_graph_feedback


def _local_method_figure_branch_graph_labels(
    paper_figure_data_payload: dict[str, Any],
) -> dict[str, dict[str, str]]:
    codex_main = _as_dict(paper_figure_data_payload.get("codex_managed_main_figure", {}))
    brief = _as_dict(codex_main.get("method_figure_brief", {}))
    feedback = _as_dict(codex_main.get("review_feedback", {}))
    blocks = _method_figure_publication_safe_component_blocks(
        brief=brief,
        feedback=feedback,
    ) or _local_method_figure_blocks(paper_figure_data_payload)
    blocks_by_category: dict[str, list[dict[str, str]]] = {}
    for block in blocks:
        category = _method_figure_component_category(block.get("title", ""))
        blocks_by_category.setdefault(category, []).append(block)

    def block_text(category: str, *, field: str = "title", default: str) -> str:
        for block in blocks_by_category.get(category, []):
            text = _method_figure_clean_label(
                block.get(field, ""),
                default="",
                max_chars=56,
            )
            if text:
                return text
        return default

    source_text = _method_figure_source_text(brief=brief, feedback=feedback)
    normalized_source = _method_figure_normalized_signal_text(source_text)
    model_match = re.search(
        r"\b(?:[A-Za-z][A-Za-z0-9_/-]*\s+){0,2}"
        r"(?:structure|prediction|analysis)\s+module\b",
        source_text,
        flags=re.IGNORECASE,
    )
    model_title_source = model_match.group(0) if model_match else "Downstream model"
    if model_match:
        model_title_source = re.sub(
            r"^(?:before|after|into|to)\s+(?:the\s+)?",
            "",
            model_title_source,
            flags=re.IGNORECASE,
        )
        named_structure_module = re.fullmatch(
            r"(?:the\s+)?(.+?)\s+structure\s+module",
            model_title_source,
            flags=re.IGNORECASE,
        )
        if named_structure_module:
            model_name = named_structure_module.group(1).strip()
            if any(character.isupper() or character.isdigit() for character in model_name):
                model_title_source = f"{model_name} model"
    model_title = _method_figure_clean_label(
        model_title_source,
        default="Downstream model",
        max_chars=42,
    )
    input_title = block_text("transform", default=block_text("input", default="Query input"))
    prototype_title = block_text("prototype", default="Retrieved evidence")
    integration_title = block_text("integrate", default="Integration adapter")
    evaluation_title = block_text("validate", default="Evaluation metric")
    frozen_memory_title = (
        "Frozen local memory"
        if "local" in normalized_source
        else "Frozen evidence memory"
    )
    frozen_memory_subtitle = (
        "Time-split\nHomology filter"
        if "time split" in normalized_source
        and any(token in normalized_source for token in ("homology", "de homology"))
        else "Offline source"
    )
    retrieved_prototype_label = (
        "Local geometric prototypes"
        if "local geometric" in normalized_source
        else _method_figure_clean_label(
            prototype_title,
            default="Retrieved prototypes",
            max_chars=42,
        )
    )
    residual_pair_bias_label = (
        "Residual pair-bias"
        if "residual" in normalized_source and "pair bias" in normalized_source
        else integration_title
    )
    output_title = (
        "Predicted output"
        if any(token in normalized_source for token in ("predict", "prediction"))
        else "Model output"
    )
    structure_output_label = (
        "Predicted structure"
        if "structure" in normalized_source and "predict" in normalized_source
        else output_title
    )
    reference_title = (
        "CAMEO reference structure"
        if "cameo" in normalized_source and "structure" in normalized_source
        else "Reference target"
    )
    comparison_title = (
        "TM-score evaluation"
        if "tm score" in normalized_source
        else "Comparison"
    )
    comparison_subtitle = (
        "CAMEO comparison"
        if "cameo" in normalized_source
        else evaluation_title
    )
    return {
        "query": {"title": "Query input", "subtitle": input_title},
        "frozen_source": {
            "title": frozen_memory_title,
            "subtitle": frozen_memory_subtitle,
        },
        "matching": {
            "title": "Shared retrieval",
            "subtitle": retrieved_prototype_label,
        },
        "residual_pair_bias": {
            "title": residual_pair_bias_label,
            "subtitle": "Injection adapter",
        },
        "pair_representation": {
            "title": (
                "Pair representation"
                if "pair representation" in normalized_source
                else "Model representation"
            ),
            "subtitle": "Downstream model input",
        },
        "downstream_model": {
            "title": model_title,
            "subtitle": "Downstream model",
        },
        "predicted_output": {
            "title": structure_output_label,
            "subtitle": "Model output",
        },
        "reference_target": {
            "title": reference_title,
            "subtitle": "Independent source",
        },
        "comparison": {
            "title": comparison_title,
            "subtitle": comparison_subtitle,
        },
    }


def _build_local_method_figure_branch_graph_svg(
    *,
    paper_figure_data_payload: dict[str, Any],
) -> str:
    labels = _local_method_figure_branch_graph_labels(paper_figure_data_payload)
    palette = _method_figure_palette(paper_figure_data_payload)
    width = 1536
    height = 760
    query_box = (32, 78, 200, 172)
    frozen_source_box = (32, 462, 200, 172)
    matching_box = (276, 220, 240, 212)
    integration_box = (552, 190, 290, 270)
    downstream_model_box = (878, 220, 220, 212)
    reference_target_box = (1134, 220, 370, 172)
    predicted_output_box = (878, 488, 220, 180)
    comparison_box = (1134, 488, 370, 180)
    colors = {
        "query": palette[0 % len(palette)],
        "frozen_source": palette[1 % len(palette)],
        "matching": palette[2 % len(palette)],
        "residual_pair_bias": palette[3 % len(palette)],
        "pair_representation": palette[1 % len(palette)],
        "downstream_model": palette[0 % len(palette)],
        "predicted_output": palette[3 % len(palette)],
        "reference_target": palette[2 % len(palette)],
        "comparison": palette[0 % len(palette)],
    }
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        f'<rect width="{width}" height="{height}" fill="#ffffff"/>',
        '<defs><marker id="method-flow-arrow" markerWidth="12" markerHeight="12" refX="10" refY="6" orient="auto" markerUnits="userSpaceOnUse"><path d="M 0 0 L 12 6 L 0 12 z" fill="#2E3440"/></marker></defs>',
    ]

    def add_card(
        *,
        node_id: str,
        x: int,
        y: int,
        card_width: int,
        card_height: int,
    ) -> None:
        label = labels[node_id]
        is_source = node_id in {"query", "frozen_source", "reference_target"}
        is_compact_card = card_width <= 240
        title_font_size = 25 if is_source else 28
        subtitle_font_size = 21 if is_source else 23
        title_lines = _method_figure_wrap_lines(
            label["title"],
            max_chars=15 if is_compact_card else 24,
            max_lines=2,
        )
        subtitle_lines = _method_figure_wrap_lines(
            label["subtitle"],
            max_chars=17 if is_compact_card else 28,
            max_lines=2,
        )
        color = colors[node_id]
        parts.extend(
            [
                f'<g data-flow-node="{node_id}">',
                f'<rect x="{x}" y="{y}" width="{card_width}" height="{card_height}" rx="14" fill="#ffffff" stroke="{color}" stroke-width="5"/>',
                f'<circle cx="{x + 24}" cy="{y + 24}" r="11" fill="{color}"/>',
            ]
        )
        parts.extend(
            _method_figure_svg_text_lines(
                x=x + card_width / 2,
                y=y + card_height * 0.32,
                lines=title_lines,
                font_size=title_font_size,
                fill="#1F2937",
                weight="700",
                line_height=30,
            )
        )
        parts.extend(
            _method_figure_svg_text_lines(
                x=x + card_width / 2,
                y=y + card_height * 0.68,
                lines=subtitle_lines,
                font_size=subtitle_font_size,
                fill="#374151",
                line_height=27,
            )
        )
        if node_id == "predicted_output":
            center_x = x + card_width / 2
            motif_y = y + card_height - 26
            parts.extend(
                [
                    '<g data-flow-stage="predicted_output" fill="none" '
                    f'stroke="{color}" stroke-width="4" stroke-linecap="round" '
                    'stroke-linejoin="round">',
                    (
                        f'<path d="M {center_x - 38:.0f} {motif_y:.0f} '
                        f'C {center_x - 20:.0f} {motif_y - 18:.0f}, '
                        f'{center_x - 4:.0f} {motif_y + 18:.0f}, '
                        f'{center_x + 14:.0f} {motif_y:.0f} '
                        f'S {center_x + 34:.0f} {motif_y - 12:.0f}, '
                        f'{center_x + 42:.0f} {motif_y + 8:.0f}"/>'
                    ),
                    f'<circle cx="{center_x - 38:.0f}" cy="{motif_y:.0f}" r="4" fill="{color}"/>',
                    f'<circle cx="{center_x + 42:.0f}" cy="{motif_y + 8:.0f}" r="4" fill="{color}"/>',
                    "</g>",
                ]
            )
        parts.append("</g>")

    for node_id, box in (
        ("query", query_box),
        ("frozen_source", frozen_source_box),
        ("matching", matching_box),
        ("downstream_model", downstream_model_box),
        ("reference_target", reference_target_box),
        ("predicted_output", predicted_output_box),
        ("comparison", comparison_box),
    ):
        add_card(node_id=node_id, x=box[0], y=box[1], card_width=box[2], card_height=box[3])

    integration_x, integration_y, integration_width, integration_height = integration_box
    residual_x = integration_x + 22
    residual_y = integration_y + 42
    residual_width = integration_width - 44
    residual_height = 72
    pair_x = residual_x
    pair_y = integration_y + 156
    pair_width = residual_width
    pair_height = 72
    parts.extend(
        [
            '<g data-flow-stage="retrieval_integration">',
            f'<g data-flow-node="residual_pair_bias">',
            f'<rect x="{residual_x}" y="{residual_y}" width="{residual_width}" height="{residual_height}" rx="10" fill="#ffffff" stroke="{colors["residual_pair_bias"]}" stroke-width="4"/>',
        ]
    )
    parts.extend(
        _method_figure_svg_text_lines(
            x=residual_x + residual_width / 2,
            y=residual_y + residual_height / 2 + 8,
            lines=_method_figure_wrap_lines(labels["residual_pair_bias"]["title"], max_chars=24, max_lines=1),
            font_size=22,
            fill="#1F2937",
            weight="700",
            line_height=26,
        )
    )
    parts.extend(
        [
            "</g>",
            f'<g data-flow-node="pair_representation">',
            f'<rect x="{pair_x}" y="{pair_y}" width="{pair_width}" height="{pair_height}" rx="10" fill="#ffffff" stroke="{colors["pair_representation"]}" stroke-width="4"/>',
        ]
    )
    parts.extend(
        _method_figure_svg_text_lines(
            x=pair_x + pair_width / 2,
            y=pair_y + pair_height / 2 + 8,
            lines=_method_figure_wrap_lines(labels["pair_representation"]["title"], max_chars=24, max_lines=1),
            font_size=22,
            fill="#1F2937",
            weight="700",
            line_height=26,
        )
    )
    parts.extend(["</g>", "</g>"])

    def add_arrow(
        *,
        edge_id: str,
        start: tuple[int, int],
        end: tuple[int, int],
    ) -> None:
        parts.append(
            f'<path data-flow-edge="{edge_id}" d="M {start[0]} {start[1]} L {end[0]} {end[1]}" fill="none" stroke="#2E3440" stroke-width="5" stroke-linecap="round" marker-end="url(#method-flow-arrow)"/>'
        )

    add_arrow(
        edge_id="query_to_matching",
        start=(query_box[0] + query_box[2], query_box[1] + query_box[3] // 2),
        end=(matching_box[0], matching_box[1] + 70),
    )
    add_arrow(
        edge_id="frozen_source_to_matching",
        start=(
            frozen_source_box[0] + frozen_source_box[2],
            frozen_source_box[1] + frozen_source_box[3] // 2,
        ),
        end=(matching_box[0], matching_box[1] + matching_box[3] - 58),
    )
    add_arrow(
        edge_id="matching_to_residual_pair_bias",
        start=(matching_box[0] + matching_box[2], matching_box[1] + matching_box[3] // 2),
        end=(residual_x, residual_y + residual_height // 2),
    )
    add_arrow(
        edge_id="residual_pair_bias_to_pair_representation",
        start=(residual_x + residual_width // 2, residual_y + residual_height),
        end=(pair_x + pair_width // 2, pair_y),
    )
    add_arrow(
        edge_id="pair_representation_to_downstream_model",
        start=(pair_x + pair_width, pair_y + pair_height // 2),
        end=(downstream_model_box[0], downstream_model_box[1] + downstream_model_box[3] // 2),
    )
    add_arrow(
        edge_id="downstream_model_to_predicted_output",
        start=(
            downstream_model_box[0] + downstream_model_box[2] // 2,
            downstream_model_box[1] + downstream_model_box[3],
        ),
        end=(predicted_output_box[0] + predicted_output_box[2] // 2, predicted_output_box[1]),
    )
    add_arrow(
        edge_id="predicted_output_to_comparison",
        start=(
            predicted_output_box[0] + predicted_output_box[2],
            predicted_output_box[1] + predicted_output_box[3] // 2,
        ),
        end=(comparison_box[0], comparison_box[1] + comparison_box[3] // 2),
    )
    add_arrow(
        edge_id="reference_target_to_comparison",
        start=(
            reference_target_box[0] + reference_target_box[2] // 2,
            reference_target_box[1] + reference_target_box[3],
        ),
        end=(comparison_box[0] + comparison_box[2] // 2, comparison_box[1]),
    )
    parts.append("</svg>")
    return "\n".join(parts)


def _build_local_method_figure_svg(
    *,
    paper_figure_data_payload: dict[str, Any],
) -> str:
    codex_main = _as_dict(paper_figure_data_payload.get("codex_managed_main_figure", {}))
    feedback = _as_dict(codex_main.get("review_feedback", {}))
    if _local_method_figure_needs_branch_graph(paper_figure_data_payload):
        return _build_local_method_figure_branch_graph_svg(
            paper_figure_data_payload=paper_figure_data_payload,
        )
    publication_safe = _method_figure_local_layout_publication_safe(feedback)
    blocks = _local_method_figure_blocks(paper_figure_data_payload)
    palette = _method_figure_palette(paper_figure_data_payload)
    layout = _method_figure_layout(
        publication_safe=publication_safe,
        block_count=len(blocks),
    )
    width = layout["width"]
    height = layout["height"]
    block_width = layout["block_width"]
    block_height = layout["block_height"]
    top = layout["top"]
    left = layout["left"]
    gap = int((width - (2 * left) - (len(blocks) * block_width)) / (len(blocks) - 1))
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        f'<rect width="{width}" height="{height}" fill="#ffffff"/>',
    ]
    if publication_safe:
        parts.extend(
            [
                f'<rect x="28" y="34" width="1480" height="{height - 72}" rx="18" fill="#F8FAFC" stroke="#E1E5EC" stroke-width="3"/>',
            ]
        )
    for index, block in enumerate(blocks):
        x = left + index * (block_width + gap)
        fill = palette[index % len(palette)]
        title_lines = _method_figure_wrap_lines(
            block["title"],
            max_chars=17 if publication_safe and len(blocks) > 5 else (18 if publication_safe else 20),
            max_lines=2 if publication_safe else 2,
        )
        subtitle_lines = _method_figure_wrap_lines(
            block["subtitle"],
            max_chars=17 if publication_safe and len(blocks) > 5 else (18 if publication_safe else 22),
            max_lines=2 if publication_safe else 1,
        )
        detail_lines = _method_figure_wrap_lines(
            block.get("detail", ""),
            max_chars=18 if publication_safe else 22,
            max_lines=2 if publication_safe else 1,
        )
        parts.extend(
            [
                f'<rect x="{x}" y="{top}" width="{block_width}" height="{block_height}" rx="16" fill="#ffffff" stroke="{fill}" stroke-width="6"/>',
                f'<circle cx="{x + 30}" cy="{top + 30}" r="16" fill="{fill}"/>',
                f'<text x="{x + 30}" y="{top + 38}" text-anchor="middle" font-family="Arial, Helvetica, sans-serif" font-size="24" font-weight="700" fill="#ffffff">{index + 1}</text>',
            ]
        )
        parts.extend(
            _method_figure_svg_text_lines(
                x=x + block_width / 2,
                y=top + (88 if publication_safe else 92),
                lines=title_lines,
                font_size=(27 if len(title_lines) <= 1 else 24)
                if publication_safe
                else (23 if len(title_lines) <= 1 else 21),
                fill="#222222",
                weight="700",
                line_height=29 if publication_safe else 27,
            )
        )
        parts.extend(
            _method_figure_svg_text_lines(
                x=x + block_width / 2,
                y=top + (150 if publication_safe else 142),
                lines=subtitle_lines,
                font_size=25 if publication_safe else 20,
                fill="#27313D",
                line_height=27 if publication_safe else 24,
            )
        )
        if publication_safe:
            parts.extend(
                _method_figure_svg_motif(
                    block=block,
                    x=x,
                    y=top + 302,
                    width=block_width,
                    fill=fill,
                )
            )
        parts.extend(
            _method_figure_svg_text_lines(
                x=x + block_width / 2,
                y=top + (244 if publication_safe else 164),
                lines=detail_lines,
                font_size=24 if publication_safe else 18,
                fill="#27313D",
                line_height=26 if publication_safe else 22,
            )
        )
        if index < len(blocks) - 1:
            next_x = left + (index + 1) * (block_width + gap)
            arrow_start = x + block_width + 8
            arrow_end = next_x - 8
            y = top + block_height / 2
            parts.extend(
                [
                    f'<line x1="{arrow_start}" y1="{y:.0f}" x2="{arrow_end}" y2="{y:.0f}" stroke="#2E3440" stroke-width="7" stroke-linecap="round"/>',
                    f'<polygon points="{arrow_end},{y:.0f} {arrow_end - 20},{y - 13:.0f} {arrow_end - 20},{y + 13:.0f}" fill="#2E3440"/>',
                ]
            )
    parts.append("</svg>")
    return "\n".join(parts)


def _method_figure_pil_font(size: int, *, bold: bool = False) -> Any:
    if not _HAS_PIL or ImageFont is None:
        return None
    candidates = (
        ("arialbd.ttf", "arial.ttf")
        if bold
        else ("arial.ttf", "DejaVuSans.ttf")
    )
    for candidate in candidates:
        try:
            return ImageFont.truetype(candidate, size)
        except Exception:
            continue
    return ImageFont.load_default()


def _method_figure_pil_center_text(
    draw: Any,
    *,
    x: float,
    y: float,
    text: str,
    font: Any,
    fill: str,
) -> None:
    bbox = draw.textbbox((0, 0), text, font=font)
    text_width = bbox[2] - bbox[0]
    text_height = bbox[3] - bbox[1]
    draw.text(
        (x - text_width / 2, y - text_height / 2),
        text,
        fill=fill,
        font=font,
    )


def _method_figure_pil_draw_motif(
    draw: Any,
    *,
    block: dict[str, str],
    x: float,
    y: float,
    width: float,
    fill: str,
) -> None:
    signal = _method_figure_normalized_signal_text(
        block.get("title", ""),
        block.get("subtitle", ""),
        block.get("detail", ""),
    )
    center_x = x + width / 2
    if "distance" in signal or "orientation" in signal or "bucket" in signal:
        cell = 18
        start_x = center_x - 36
        for row in range(3):
            for col in range(3):
                x0 = start_x + col * cell
                y0 = y + row * cell
                draw.rectangle(
                    [x0, y0, x0 + cell, y0 + cell],
                    outline=fill,
                    width=3,
                    fill="#F8FAFC" if (row + col) % 2 else "#ffffff",
                )
        draw.ellipse([start_x + 5, y + 5, start_x + 13, y + 13], fill=fill)
        draw.ellipse([start_x + 41, y + 41, start_x + 49, y + 49], fill=fill)
        return
    if "memory" in signal or "8/12/16" in signal:
        for offset, rect_width in enumerate((96, 76, 56)):
            y0 = y + offset * 22
            draw.rounded_rectangle(
                [center_x - rect_width / 2, y0, center_x + rect_width / 2, y0 + 14],
                radius=5,
                outline=fill,
                width=4,
                fill="#ffffff",
            )
        return
    if "pair bias" in signal or "pair representation" in signal:
        left_box = [center_x - 64, y + 5, center_x - 22, y + 47]
        draw.rounded_rectangle(left_box, radius=6, outline=fill, width=4, fill="#ffffff")
        draw.line([center_x - 12, y + 26, center_x + 24, y + 26], fill=fill, width=4)
        draw.polygon(
            [
                (center_x + 34, y + 26),
                (center_x + 18, y + 16),
                (center_x + 18, y + 36),
            ],
            fill=fill,
        )
        cell = 14
        matrix_x = center_x + 46
        matrix_y = y + 4
        for row in range(3):
            for col in range(3):
                x0 = matrix_x + col * cell
                y0 = matrix_y + row * cell
                draw.rectangle(
                    [x0, y0, x0 + cell, y0 + cell],
                    outline=fill,
                    width=3,
                    fill="#ffffff",
                )


def _render_local_method_figure_png_with_pil(
    *,
    paper_figure_data_payload: dict[str, Any],
    output_path: Path,
) -> str:
    if not _HAS_PIL or Image is None or ImageDraw is None:
        return "codex_method_figure_png_conversion_unavailable"
    codex_main = _as_dict(paper_figure_data_payload.get("codex_managed_main_figure", {}))
    feedback = _as_dict(codex_main.get("review_feedback", {}))
    publication_safe = _method_figure_local_layout_publication_safe(feedback)
    blocks = _local_method_figure_blocks(paper_figure_data_payload)
    palette = _method_figure_palette(paper_figure_data_payload)
    layout = _method_figure_layout(
        publication_safe=publication_safe,
        block_count=len(blocks),
    )
    width = layout["width"]
    height = layout["height"]
    block_width = layout["block_width"]
    block_height = layout["block_height"]
    top = layout["top"]
    left = layout["left"]
    gap = int((width - (2 * left) - (len(blocks) * block_width)) / (len(blocks) - 1))

    image = Image.new("RGB", (width, height), "#ffffff")
    draw = ImageDraw.Draw(image)
    if publication_safe:
        draw.rounded_rectangle(
            [28, 34, 1508, height - 38],
            radius=18,
            fill="#F8FAFC",
            outline="#E1E5EC",
            width=3,
        )
    index_font = _method_figure_pil_font(24, bold=True)
    block_title_font = _method_figure_pil_font(24 if publication_safe else 21, bold=True)
    block_title_single_font = _method_figure_pil_font(
        27 if publication_safe else 23,
        bold=True,
    )
    block_subtitle_font = _method_figure_pil_font(25 if publication_safe else 20)
    for index, block in enumerate(blocks):
        x = left + index * (block_width + gap)
        fill = palette[index % len(palette)]
        draw.rounded_rectangle(
            [x, top, x + block_width, top + block_height],
            radius=16 if publication_safe else 20,
            fill="#ffffff",
            outline=fill,
            width=6 if publication_safe else 5,
        )
        badge_radius = 16 if publication_safe else 16
        badge_x = x + (30 if publication_safe else 34)
        badge_y = top + (30 if publication_safe else 38)
        draw.ellipse(
            [
                badge_x - badge_radius,
                badge_y - badge_radius,
                badge_x + badge_radius,
                badge_y + badge_radius,
            ],
            fill=fill,
        )
        _method_figure_pil_center_text(
            draw,
            x=badge_x,
            y=badge_y,
            text=str(index + 1),
            font=index_font,
            fill="#ffffff",
        )
        title_lines = _method_figure_wrap_lines(
            block["title"],
            max_chars=17 if publication_safe and len(blocks) > 5 else (18 if publication_safe else 20),
            max_lines=2 if publication_safe else 2,
        )
        title_font_for_block = (
            block_title_single_font if len(title_lines) <= 1 else block_title_font
        )
        title_line_height = 29 if publication_safe else 27
        title_start = top + (88 if publication_safe else 88) - (
            (len(title_lines) - 1) * title_line_height / 2
        )
        for line_index, line in enumerate(title_lines):
            _method_figure_pil_center_text(
                draw,
                x=x + block_width / 2,
                y=title_start + line_index * title_line_height,
                text=line,
                font=title_font_for_block,
                fill="#222222",
            )
        subtitle_lines = _method_figure_wrap_lines(
            block["subtitle"],
            max_chars=17 if publication_safe and len(blocks) > 5 else (18 if publication_safe else 22),
            max_lines=2 if publication_safe else 1,
        )
        subtitle_line_height = 27 if publication_safe else 24
        subtitle_start = top + (150 if publication_safe else 142) - (
            (len(subtitle_lines) - 1) * subtitle_line_height / 2
        )
        for line_index, line in enumerate(subtitle_lines):
            _method_figure_pil_center_text(
                draw,
                x=x + block_width / 2,
                y=subtitle_start + line_index * subtitle_line_height,
                text=line,
                font=block_subtitle_font,
                fill="#27313D",
            )
        detail_lines = _method_figure_wrap_lines(
            block.get("detail", ""),
            max_chars=18 if publication_safe else 22,
            max_lines=2 if publication_safe else 1,
        )
        detail_font = _method_figure_pil_font(24 if publication_safe else 18)
        detail_line_height = 26 if publication_safe else 22
        detail_start = top + (244 if publication_safe else 164) - (
            (len(detail_lines) - 1) * detail_line_height / 2
        )
        for line_index, line in enumerate(detail_lines):
            _method_figure_pil_center_text(
                draw,
                x=x + block_width / 2,
                y=detail_start + line_index * detail_line_height,
                text=line,
                font=detail_font,
                fill="#27313D",
            )
        if publication_safe:
            _method_figure_pil_draw_motif(
                draw,
                block=block,
                x=x,
                y=top + 302,
                width=block_width,
                fill=fill,
            )
        if index < len(blocks) - 1:
            next_x = left + (index + 1) * (block_width + gap)
            arrow_start = x + block_width + 8
            arrow_end = next_x - 8
            y = top + block_height / 2
            draw.line([arrow_start, y, arrow_end, y], fill="#444444", width=5)
            draw.polygon(
                [
                    (arrow_end, y),
                    (arrow_end - 16, y - 10),
                    (arrow_end - 16, y + 10),
                ],
                fill="#444444",
            )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_name(output_path.name + ".pil.tmp")
    try:
        image.save(tmp_path, format="PNG")
        tmp_path.replace(output_path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
    return ""


def _draw_dashed_line(
    draw: Any,
    xy: tuple[float, float, float, float],
    *,
    fill: str,
    width: int = 3,
    dash: int = 14,
    gap: int = 10,
) -> None:
    x1, y1, x2, y2 = xy
    dx = x2 - x1
    dy = y2 - y1
    distance = max((dx * dx + dy * dy) ** 0.5, 1.0)
    step = dash + gap
    drawn = 0.0
    while drawn < distance:
        start = drawn / distance
        end = min(drawn + dash, distance) / distance
        draw.line(
            [
                (x1 + dx * start, y1 + dy * start),
                (x1 + dx * end, y1 + dy * end),
            ],
            fill=fill,
            width=width,
        )
        drawn += step


def _render_local_prior_limitations_png_with_pil(
    *,
    spec: dict[str, Any],
    output_path: Path,
) -> str:
    if not _HAS_PIL or Image is None or ImageDraw is None:
        return "prior_method_limitations_local_fallback_png_unavailable"

    width = height = 1024
    image = Image.new("RGB", (width, height), "#FFFFFF")
    draw = ImageDraw.Draw(image)
    label_font = _method_figure_pil_font(32, bold=True)
    accent = "#2F6FB7"
    warm = "#D8843A"
    alert = "#D6404E"
    ink = "#1F2937"

    # This fallback deliberately uses one connected causal argument. It remains
    # domain-neutral because it must be trustworthy when image generation fails.
    def draw_arrow(start: tuple[int, int], end: tuple[int, int], *, fill: str, width_px: int) -> None:
        draw.line([start, end], fill=fill, width=width_px)
        end_x, end_y = end
        arrow_half = max(8, width_px + 4)
        arrow_length = max(14, width_px * 3)
        draw.polygon(
            [
                (end_x, end_y),
                (end_x - arrow_length, end_y - arrow_half),
                (end_x - arrow_length, end_y + arrow_half),
            ],
            fill=fill,
        )

    fragment_paths = (
        ([(108, 304), (164, 330), (228, 310)], accent),
        ([(96, 486), (166, 462), (234, 490)], warm),
        ([(114, 650), (170, 622), (232, 644)], alert),
    )
    for points, color in fragment_paths:
        draw.line(points, fill=color, width=5, joint="curve")
        for x, y in points:
            draw.ellipse(
                [x - 10, y - 10, x + 10, y + 10],
                fill="#FFFFFF",
                outline=color,
                width=3,
            )

    # The central limitation is an explicit node in the directed causal path.
    context_point = (512, 490)
    context_radius = 34
    draw.ellipse(
        [
            context_point[0] - context_radius,
            context_point[1] - context_radius,
            context_point[0] + context_radius,
            context_point[1] + context_radius,
        ],
        fill="#FFFFFF",
        outline=warm,
        width=5,
    )
    connector_targets = (
        (context_point[0] - context_radius, context_point[1] - 14),
        (context_point[0] - context_radius, context_point[1]),
        (context_point[0] - context_radius, context_point[1] + 14),
    )
    for (points, color), target in zip(fragment_paths, connector_targets):
        draw_arrow(
            (points[-1][0] + 12, points[-1][1]),
            target,
            fill=color,
            width_px=4,
        )

    # Missing context leaves the old method with several incompatible outcomes.
    branch_point = (692, 490)
    outcome_nodes = (
        (842, 390),
        (910, 490),
        (842, 590),
    )
    draw_arrow(
        (context_point[0] + context_radius, context_point[1]),
        branch_point,
        fill=alert,
        width_px=6,
    )
    draw.ellipse(
        [
            branch_point[0] - 16,
            branch_point[1] - 16,
            branch_point[0] + 16,
            branch_point[1] + 16,
        ],
        fill="#FFFFFF",
        outline=alert,
        width=4,
    )
    for index, (x, y) in enumerate(outcome_nodes):
        color = (accent, warm, alert)[index]
        draw.line([branch_point, (x, y)], fill=color, width=4)
        draw.ellipse(
            [x - 18, y - 18, x + 18, y + 18],
            fill="#FFFFFF",
            outline=color,
            width=4,
        )

    _method_figure_pil_center_text(
        draw,
        x=216,
        y=806,
        text="Partial evidence",
        font=label_font,
        fill=ink,
    )
    _method_figure_pil_center_text(
        draw,
        x=490,
        y=572,
        text="Missing relation",
        font=label_font,
        fill=ink,
    )
    _method_figure_pil_center_text(
        draw,
        x=790,
        y=806,
        text="Unreliable outcomes",
        font=label_font,
        fill=ink,
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_name(output_path.name + ".prior-fallback.tmp")
    try:
        image.save(tmp_path, format="PNG")
        tmp_path.replace(output_path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
    return ""


def _finalize_local_method_figure_svg_attempt(
    *,
    paths: dict[str, Path],
    project_dir: Path,
    paper_figure_data_payload: dict[str, Any],
    attempt_payload: dict[str, Any],
    reason: str,
) -> dict[str, Any]:
    svg_content = _build_local_method_figure_svg(
        paper_figure_data_payload=paper_figure_data_payload,
    )
    svg_validation_error = _validate_codex_method_svg_content(svg_content)
    if svg_validation_error:
        attempt_payload["reason"] = svg_validation_error
        attempt_payload["local_fallback_reason"] = reason
        atomic_write_json(
            paths["codex_method_figure_status_path"],
            attempt_payload,
            ensure_ascii=False,
            indent=2,
        )
        return attempt_payload
    atomic_write_text(paths["main_method_figure_svg_path"], svg_content, encoding="utf-8")
    png_conversion_backend = "cairosvg"
    if not _HAS_CAIROSVG:
        png_conversion_backend = "pil_structured_redraw"
        pil_render_error = _render_local_method_figure_png_with_pil(
            paper_figure_data_payload=paper_figure_data_payload,
            output_path=Path(paths["main_method_figure_png_path"]),
        )
        if pil_render_error:
            attempt_payload["reason"] = pil_render_error
            attempt_payload["local_fallback_reason"] = reason
            attempt_payload["svg_path"] = _relative_to(
                project_dir,
                paths["main_method_figure_svg_path"],
            )
            atomic_write_json(
                paths["codex_method_figure_status_path"],
                attempt_payload,
                ensure_ascii=False,
                indent=2,
            )
            return attempt_payload
    else:
        try:
            cairosvg.svg2png(
                bytestring=svg_content.encode("utf-8"),
                write_to=str(paths["main_method_figure_png_path"]),
            )
        except Exception as exc:
            attempt_payload["reason"] = f"codex_method_figure_png_conversion_failed: {exc}"
            attempt_payload["local_fallback_reason"] = reason
            atomic_write_json(
                paths["codex_method_figure_status_path"],
                attempt_payload,
                ensure_ascii=False,
                indent=2,
            )
            return attempt_payload
    png_validation_error, image_metadata = _validate_method_figure_png_asset(
        Path(paths["main_method_figure_png_path"])
    )
    if png_validation_error:
        attempt_payload["reason"] = png_validation_error
        attempt_payload["local_fallback_reason"] = reason
        atomic_write_json(
            paths["codex_method_figure_status_path"],
            attempt_payload,
            ensure_ascii=False,
            indent=2,
        )
        return attempt_payload
    output_payload = {
        "schema_version": CODEX_METHOD_FIGURE_OUTPUT_SCHEMA_VERSION,
        "figure_id": "main_method_overview",
        "title": "Method Overview",
        "alt_text": "Structured methodology overview showing inputs, evidence, method, analysis, and validation.",
        "visual_summary": "A deterministic left-to-right structured SVG fallback generated after the configured image backend did not yield a usable raster.",
        "svg_content": svg_content,
    }
    atomic_write_json(
        paths["codex_method_figure_output_path"],
        output_payload,
        ensure_ascii=False,
        indent=2,
    )
    atomic_write_json(
        Path(paths["render_dir"]) / "codex_method_figure_parsed_output.json",
        output_payload,
        ensure_ascii=False,
        indent=2,
    )
    local_result = {
        "schema_version": "paper_stage_v2_method_figure_local_result_v1",
        "execution_backend": "local_structured_svg",
        "schema_valid": True,
        "execution_status": "completed",
        "final_output_present": True,
        "validation_error": "",
        "image_metadata": image_metadata,
        "png_conversion_backend": png_conversion_backend,
        "fallback_reason": reason,
    }
    attempt_payload.update(
        {
            "success": True,
            "reason": "local_method_figure_svg_generated",
            "asset_generation_backend": "local_structured_svg_fallback",
            "svg_path": _relative_to(project_dir, paths["main_method_figure_svg_path"]),
            "png_path": _relative_to(project_dir, paths["main_method_figure_png_path"]),
            "output_payload": output_payload,
            "runner_result": local_result,
            "local_fallback_reason": reason,
        }
    )
    atomic_write_json(
        paths["codex_method_figure_status_path"],
        attempt_payload,
        ensure_ascii=False,
        indent=2,
    )
    return attempt_payload


def _method_figure_image_endpoint(base_url: str) -> str:
    normalized = _as_text(base_url).rstrip("/")
    if not normalized:
        return ""
    lowered = normalized.lower()
    if lowered.endswith("/images/generations"):
        return normalized
    if lowered.endswith("/v1"):
        return normalized + "/images/generations"
    return urllib.parse.urljoin(normalized + "/", METHOD_FIGURE_IMAGE_ENDPOINT.lstrip("/"))


def _method_figure_image_edit_endpoint(base_url: str) -> str:
    normalized = _as_text(base_url).rstrip("/")
    if not normalized:
        return ""
    lowered = normalized.lower()
    if lowered.endswith("/images/edits"):
        return normalized
    if lowered.endswith("/images/generations"):
        return normalized[: -len("/images/generations")] + "/images/edits"
    if lowered.endswith("/v1"):
        return normalized + "/images/edits"
    return urllib.parse.urljoin(
        normalized + "/",
        METHOD_FIGURE_IMAGE_EDIT_ENDPOINT.lstrip("/"),
    )


def _method_figure_image_task_endpoint(*, endpoint_url: str, task_id: str) -> str:
    task = _as_text(task_id)
    if not task:
        return ""
    parsed = urllib.parse.urlparse(_as_text(endpoint_url))
    if not parsed.scheme or not parsed.netloc:
        return ""
    path = parsed.path.rstrip("/")
    if "/draw/v1/" in path:
        prefix = path.split("/draw/v1/", 1)[0].rstrip("/")
        task_path = f"{prefix}/v1/tasks/{urllib.parse.quote(task, safe='')}"
    elif "/v1/" in path:
        prefix = path.split("/v1/", 1)[0].rstrip("/")
        task_path = f"{prefix}/v1/tasks/{urllib.parse.quote(task, safe='')}"
    else:
        task_path = f"/v1/tasks/{urllib.parse.quote(task, safe='')}"
    return urllib.parse.urlunparse(
        (parsed.scheme, parsed.netloc, task_path, "", "", "")
    )


def _method_figure_image_endpoint_uses_right_codes(endpoint_url: str) -> bool:
    return urllib.parse.urlparse(_as_text(endpoint_url)).netloc.lower().endswith(
        "right.codes"
    )


def _method_figure_image_requested_size_is_ratio(requested_size: str) -> bool:
    normalized = _as_text(requested_size).strip().lower().replace("_", "-")
    return normalized in {"16:9", "16-9", "aspect-ratio-16-9", "ratio-16-9"}


def _method_figure_image_requested_size_is_explicit_pixel(requested_size: str) -> bool:
    normalized = _as_text(requested_size).strip().lower()
    return bool(re.match(r"^[1-9][0-9]{1,4}x[1-9][0-9]{1,4}$", normalized))


def _method_figure_image_generation_payload(
    *,
    endpoint_url: str,
    resolved: dict[str, Any],
    model_name: str,
    prompt_text: str,
    requested_size: str,
    async_requested: bool = True,
) -> tuple[dict[str, Any], str]:
    model = _as_text(resolved.get("model", model_name), default=model_name)
    if _method_figure_image_endpoint_uses_right_codes(endpoint_url):
        payload: dict[str, Any] = {
            "model": model,
            "prompt": prompt_text,
        }
        if async_requested:
            payload["async"] = True
        mode_suffix = "" if async_requested else "_sync"
        if _method_figure_image_requested_size_is_ratio(requested_size):
            payload["aspect_ratio"] = "16:9"
            payload["ratio"] = "16:9"
            return payload, f"right_codes_aspect_ratio_16_9{mode_suffix}"
        payload["size"] = _as_text(requested_size, default="auto")
        return payload, f"right_codes_size_without_response_format{mode_suffix}"

    return (
        {
            "model": model,
            "prompt": prompt_text,
            "size": _as_text(requested_size, default="1024x1024"),
            "response_format": _as_text(
                getattr(PaperConfig, "MULTIMODAL_METHOD_FIGURE_IMAGE_RESPONSE_FORMAT", ""),
                default="url",
            ),
            "image": [],
        },
        "openai_compatible_legacy",
    )


def _method_figure_image_api_headers(
    *,
    api_key: str,
    content_type: str = "",
) -> dict[str, str]:
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Accept": "application/json, text/plain, */*",
        "User-Agent": METHOD_FIGURE_IMAGE_API_USER_AGENT,
    }
    if content_type:
        headers["Content-Type"] = content_type
    return headers


def _safe_write_bytes(path: Path, data: bytes) -> None:
    destination = Path(path).resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = destination.with_name(destination.name + ".tmp")
    try:
        tmp_path.write_bytes(data)
        tmp_path.replace(destination)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def _remove_method_figure_asset_keys(
    paths: dict[str, Path],
    path_keys: tuple[str, ...],
) -> list[dict[str, str]]:
    cleanup_errors: list[dict[str, str]] = []
    for path_key in path_keys:
        candidate = paths.get(path_key)
        if candidate:
            try:
                Path(candidate).unlink(missing_ok=True)
            except OSError as exc:
                cleanup_errors.append(
                    {
                        "path_key": path_key,
                        "path": str(candidate),
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                )
    return cleanup_errors


def _remove_method_figure_assets(paths: dict[str, Path]) -> list[dict[str, str]]:
    return _remove_method_figure_asset_keys(
        paths,
        ("main_method_figure_png_path", "main_method_figure_svg_path"),
    )


def _png_dimensions_from_header(path: Path) -> tuple[int, int] | None:
    try:
        header = Path(path).read_bytes()[:24]
    except OSError:
        return None
    if len(header) < 24 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
        return None
    return (
        int.from_bytes(header[16:20], byteorder="big"),
        int.from_bytes(header[20:24], byteorder="big"),
    )


def _trim_method_figure_whitespace(path: Path) -> None:
    if not _HAS_PIL:
        return
    try:
        with Image.open(path) as image:
            rgb_image = image.convert("RGB")
            background = Image.new("RGB", rgb_image.size, rgb_image.getpixel((0, 0)))
            diff = ImageChops.difference(rgb_image, background)
            bbox = diff.getbbox()
            if not bbox:
                return
            width, height = rgb_image.size
            left = max(0, bbox[0] - 16)
            top = max(0, bbox[1] - 16)
            right = min(width, bbox[2] + 16)
            bottom = min(height, bbox[3] + 16)
            if (left, top, right, bottom) == (0, 0, width, height):
                return
            cropped = rgb_image.crop((left, top, right, bottom))
            tmp_path = path.with_name(path.name + ".trim.tmp")
            try:
                cropped.save(tmp_path, format="PNG")
                tmp_path.replace(path)
            finally:
                if tmp_path.exists():
                    try:
                        tmp_path.unlink()
                    except OSError:
                        pass
    except Exception:
        return


def _managed_image_figure_is_prior_limitations(spec: dict[str, Any] | None) -> bool:
    spec_payload = _as_dict(spec)
    figure_id = _as_text(spec_payload.get("figure_id", ""))
    prompt_kind = _as_text(spec_payload.get("prompt_kind", ""))
    return figure_id == "prior_method_limitations" or prompt_kind == "prior_method_limitations"


def _method_figure_layout_profile() -> dict[str, Any]:
    return {
        "layout_profile": METHOD_FIGURE_IMAGE_LAYOUT_PROFILE,
        "min_width": METHOD_FIGURE_IMAGE_MIN_WIDTH,
        "min_height": METHOD_FIGURE_IMAGE_MIN_HEIGHT,
        "min_aspect_ratio": METHOD_FIGURE_IMAGE_MIN_ASPECT_RATIO,
        "max_aspect_ratio": METHOD_FIGURE_IMAGE_MAX_ASPECT_RATIO,
        "too_small_error": "method_figure_image_png_too_small",
        "aspect_ratio_error": "method_figure_image_layout_aspect_ratio_invalid",
        "trim_whitespace": True,
    }


def _prior_limitations_figure_layout_profile() -> dict[str, Any]:
    return {
        "layout_profile": PRIOR_LIMITATIONS_IMAGE_LAYOUT_PROFILE,
        "min_width": PRIOR_LIMITATIONS_IMAGE_MIN_WIDTH,
        "min_height": PRIOR_LIMITATIONS_IMAGE_MIN_HEIGHT,
        "min_aspect_ratio": PRIOR_LIMITATIONS_IMAGE_MIN_ASPECT_RATIO,
        "max_aspect_ratio": PRIOR_LIMITATIONS_IMAGE_MAX_ASPECT_RATIO,
        "too_small_error": "prior_method_limitations_image_png_too_small",
        "aspect_ratio_error": "prior_method_limitations_image_layout_aspect_ratio_invalid",
        "trim_whitespace": False,
        "require_white_outer_background": True,
    }


def _managed_image_figure_layout_profile(
    spec: dict[str, Any] | None,
) -> dict[str, Any]:
    if _managed_image_figure_is_prior_limitations(spec):
        return _prior_limitations_figure_layout_profile()
    return _method_figure_layout_profile()


def _mean_rgb_from_pixels(pixels: list[tuple[int, int, int]]) -> list[float]:
    if not pixels:
        return [0.0, 0.0, 0.0]
    count = float(len(pixels))
    return [
        round(sum(pixel[index] for pixel in pixels) / count, 2)
        for index in range(3)
    ]


def _prior_limitations_outer_background_metadata(image: Any) -> dict[str, Any]:
    rgb_image = image.convert("RGB")
    width, height = rgb_image.size
    shortest_side = max(1, min(width, height))
    ring_width = max(
        4,
        min(PRIOR_LIMITATIONS_BACKGROUND_OUTER_RING_MAX_WIDTH, shortest_side // 128),
    )
    corner_patch_size = max(
        ring_width,
        min(PRIOR_LIMITATIONS_BACKGROUND_CORNER_PATCH_MAX_SIZE, shortest_side // 32),
    )
    ring_width = min(ring_width, width, height)
    corner_patch_size = min(corner_patch_size, width, height)

    outer_ring_pixels: list[tuple[int, int, int]] = []
    outer_ring_pixels.extend(rgb_image.crop((0, 0, width, ring_width)).getdata())
    outer_ring_pixels.extend(rgb_image.crop((0, height - ring_width, width, height)).getdata())
    outer_ring_pixels.extend(rgb_image.crop((0, ring_width, ring_width, height - ring_width)).getdata())
    outer_ring_pixels.extend(
        rgb_image.crop((width - ring_width, ring_width, width, height - ring_width)).getdata()
    )

    corner_pixels: list[tuple[int, int, int]] = []
    corner_boxes = (
        (0, 0, corner_patch_size, corner_patch_size),
        (width - corner_patch_size, 0, width, corner_patch_size),
        (0, height - corner_patch_size, corner_patch_size, height),
        (width - corner_patch_size, height - corner_patch_size, width, height),
    )
    for box in corner_boxes:
        corner_pixels.extend(rgb_image.crop(box).getdata())

    near_white_count = sum(
        1
        for red, green, blue in outer_ring_pixels
        if min(red, green, blue) >= PRIOR_LIMITATIONS_BACKGROUND_NEAR_WHITE_MIN_CHANNEL
    )
    near_white_fraction = (
        round(near_white_count / max(1, len(outer_ring_pixels)), 4)
        if outer_ring_pixels
        else 0.0
    )
    return {
        "background_check": "prior_limitations_outer_canvas_white",
        "corner_patch_size": corner_patch_size,
        "outer_ring_width": ring_width,
        "corner_patch_mean_rgb": _mean_rgb_from_pixels(corner_pixels),
        "outer_ring_mean_rgb": _mean_rgb_from_pixels(outer_ring_pixels),
        "outer_ring_near_white_fraction": near_white_fraction,
        "near_white_min_channel_threshold": PRIOR_LIMITATIONS_BACKGROUND_NEAR_WHITE_MIN_CHANNEL,
        "mean_rgb_min_channel_threshold": PRIOR_LIMITATIONS_BACKGROUND_MEAN_MIN_CHANNEL,
        "outer_ring_near_white_fraction_threshold": PRIOR_LIMITATIONS_BACKGROUND_NEAR_WHITE_FRACTION_MIN,
    }


def _validate_prior_limitations_outer_background(
    image: Any,
) -> tuple[str, dict[str, Any]]:
    metadata = _prior_limitations_outer_background_metadata(image)
    corner_mean_min = min(metadata["corner_patch_mean_rgb"])
    outer_ring_mean_min = min(metadata["outer_ring_mean_rgb"])
    near_white_fraction = float(metadata["outer_ring_near_white_fraction"])
    if (
        corner_mean_min < PRIOR_LIMITATIONS_BACKGROUND_MEAN_MIN_CHANNEL
        or outer_ring_mean_min < PRIOR_LIMITATIONS_BACKGROUND_MEAN_MIN_CHANNEL
        or near_white_fraction < PRIOR_LIMITATIONS_BACKGROUND_NEAR_WHITE_FRACTION_MIN
    ):
        return "prior_method_limitations_image_background_not_white", metadata
    return "", metadata


def _validate_method_figure_png_asset(
    path: Path,
    *,
    layout_profile: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    asset_path = Path(path)
    if not asset_path.exists() or not asset_path.is_file():
        return "method_figure_image_png_missing", {}
    if asset_path.stat().st_size <= 0:
        return "method_figure_image_png_empty", {}
    profile = dict(layout_profile or _method_figure_layout_profile())
    if bool(profile.get("trim_whitespace", True)):
        _trim_method_figure_whitespace(asset_path)

    width = height = 0
    image_format = ""
    prior_background_metadata: dict[str, Any] = {}
    prior_background_error = ""
    require_white_background = bool(profile.get("require_white_outer_background", False))
    if _HAS_PIL:
        try:
            with Image.open(asset_path) as image:
                image.verify()
            with Image.open(asset_path) as image:
                image_format = _as_text(image.format)
                width, height = int(image.width), int(image.height)
                if require_white_background:
                    prior_background_error, prior_background_metadata = (
                        _validate_prior_limitations_outer_background(image)
                    )
        except Exception as exc:
            return f"method_figure_image_png_unreadable: {exc}", {}
    else:
        if require_white_background:
            return "prior_method_limitations_image_background_check_unavailable", {}
        dimensions = _png_dimensions_from_header(asset_path)
        if not dimensions:
            return "method_figure_image_png_unreadable", {}
        width, height = dimensions
        image_format = "PNG"

    if image_format.upper() != "PNG":
        return "method_figure_image_not_png", {"format": image_format}
    metadata = {
        "format": image_format.upper(),
        "width": width,
        "height": height,
        "bytes": asset_path.stat().st_size,
        "aspect_ratio": round(width / height, 4) if height else 0.0,
        "layout_profile": _as_text(
            profile.get("layout_profile", ""),
            default=METHOD_FIGURE_IMAGE_LAYOUT_PROFILE,
        ),
        "min_width": int(profile.get("min_width", METHOD_FIGURE_IMAGE_MIN_WIDTH)),
        "min_height": int(profile.get("min_height", METHOD_FIGURE_IMAGE_MIN_HEIGHT)),
        "min_aspect_ratio": float(
            profile.get("min_aspect_ratio", METHOD_FIGURE_IMAGE_MIN_ASPECT_RATIO)
        ),
        "max_aspect_ratio": float(
            profile.get("max_aspect_ratio", METHOD_FIGURE_IMAGE_MAX_ASPECT_RATIO)
        ),
    }
    metadata.update(prior_background_metadata)
    if width < metadata["min_width"] or height < metadata["min_height"]:
        return _as_text(
            profile.get("too_small_error", ""),
            default="method_figure_image_png_too_small",
        ), metadata
    aspect_ratio = width / height if height else 0.0
    if (
        aspect_ratio < metadata["min_aspect_ratio"]
        or aspect_ratio > metadata["max_aspect_ratio"]
    ):
        return _as_text(
            profile.get("aspect_ratio_error", ""),
            default="method_figure_image_layout_aspect_ratio_invalid",
        ), metadata
    if require_white_background and prior_background_error:
        return prior_background_error, metadata
    return "", metadata


def _download_method_figure_image_url(
    *,
    image_url: str,
    output_path: Path,
    timeout: int,
) -> None:
    download_timeout = min(
        max(1.0, float(timeout or 1)),
        METHOD_FIGURE_IMAGE_DOWNLOAD_TIMEOUT_SECONDS,
    )
    request = urllib.request.Request(
        image_url,
        headers={"User-Agent": "agent-scientist-paper-stage-v2/1.0"},
    )
    with urllib.request.urlopen(request, timeout=download_timeout) as response:
        data = response.read()
    _safe_write_bytes(output_path, data)


def _multipart_form_data_bytes(
    *,
    fields: dict[str, str],
    file_field_name: str,
    file_path: Path,
) -> tuple[str, bytes]:
    boundary_seed = hashlib.sha256(
        (
            str(file_path.resolve())
            + _as_text(file_field_name)
            + json.dumps(fields, sort_keys=True)
        ).encode("utf-8")
    ).hexdigest()[:24]
    boundary = f"----paperStageV2MethodFigure{boundary_seed}"
    chunks: list[bytes] = []
    for key, value in fields.items():
        chunks.extend(
            [
                f"--{boundary}\r\n".encode("utf-8"),
                f'Content-Disposition: form-data; name="{key}"\r\n\r\n'.encode(
                    "utf-8"
                ),
                _as_text(value).encode("utf-8"),
                b"\r\n",
            ]
        )
    chunks.extend(
        [
            f"--{boundary}\r\n".encode("utf-8"),
            (
                f'Content-Disposition: form-data; name="{file_field_name}"; '
                f'filename="{file_path.name}"\r\n'
            ).encode("utf-8"),
            b"Content-Type: image/png\r\n\r\n",
            file_path.read_bytes(),
            b"\r\n",
            f"--{boundary}--\r\n".encode("utf-8"),
        ]
    )
    return f"multipart/form-data; boundary={boundary}", b"".join(chunks)


def _iter_method_figure_image_response_dicts(
    response_json: dict[str, Any],
) -> list[dict[str, Any]]:
    if not isinstance(response_json, dict):
        return []
    candidates = [response_json]
    for key in ("data", "result", "output", "response"):
        nested = response_json.get(key)
        if isinstance(nested, dict):
            candidates.append(nested)
    return candidates


def _method_figure_image_url_is_allowed(value: Any) -> bool:
    text = _as_text(value)
    if not text:
        return False
    parsed = urllib.parse.urlparse(text)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _method_figure_image_base64_string_is_plausible(value: Any) -> bool:
    text = _as_text(value)
    if len(text) < 32:
        return False
    try:
        decoded = base64.b64decode(text, validate=True)
    except Exception:
        return False
    return decoded.startswith(
        (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF87a", b"GIF89a", b"RIFF")
    )


def _append_method_figure_image_response_row(
    rows: list[Any],
    value: Any,
    *,
    source_key: str = "",
    parent_type: str = "",
) -> None:
    if isinstance(value, list):
        for item in value:
            _append_method_figure_image_response_row(
                rows,
                item,
                source_key=source_key,
                parent_type=parent_type,
            )
        return
    if isinstance(value, dict):
        b64_value = _as_text(value.get("b64_json", "") or value.get("base64", ""))
        if (
            (b64_value and _method_figure_image_base64_string_is_plausible(b64_value))
            or _method_figure_image_url_is_allowed(value.get("url", ""))
            or _method_figure_image_url_is_allowed(value.get("image_url", ""))
        ):
            rows.append(value)
        nested_parent_type = _as_text(value.get("type", ""), default=parent_type)
        for key in ("data", "images", "image", "output", "content", "result"):
            nested = value.get(key)
            if nested is not None:
                _append_method_figure_image_response_row(
                    rows,
                    nested,
                    source_key=key,
                    parent_type=nested_parent_type,
                )
        return
    if _method_figure_image_url_is_allowed(value):
        rows.append(_as_text(value))
        return
    if (
        source_key in {"b64_json", "base64", "image", "result"}
        or parent_type == "image_generation_call"
    ) and _method_figure_image_base64_string_is_plausible(value):
        rows.append({"base64": _as_text(value)})


def _method_figure_image_async_task_id(response_json: dict[str, Any]) -> str:
    for candidate in _iter_method_figure_image_response_dicts(response_json):
        task_id = _as_text(
            candidate.get("task_id", "")
            or candidate.get("taskId", "")
            or candidate.get("id", "")
        )
        if task_id:
            return task_id
    return ""


def _method_figure_image_async_status(response_json: dict[str, Any]) -> str:
    for candidate in _iter_method_figure_image_response_dicts(response_json):
        status = _as_text(candidate.get("status", "")).lower()
        if status:
            return status
    return ""


def _method_figure_image_response_data_rows(response_json: dict[str, Any]) -> list[Any]:
    if not isinstance(response_json, dict):
        return []
    rows: list[Any] = []
    for candidate in _iter_method_figure_image_response_dicts(response_json):
        _append_method_figure_image_response_row(rows, candidate)
        for key in ("data", "images", "image", "output", "content", "result"):
            _append_method_figure_image_response_row(
                rows,
                candidate.get(key),
                source_key=key,
                parent_type=_as_text(candidate.get("type", "")),
            )
    return rows


def _method_figure_image_response_has_unextractable_candidate(
    response_json: dict[str, Any],
) -> bool:
    if not isinstance(response_json, dict):
        return False
    data_rows = response_json.get("data")
    if isinstance(data_rows, list) and bool(data_rows):
        return True
    for candidate in _iter_method_figure_image_response_dicts(response_json):
        for key in (
            "images",
            "image",
            "output",
            "content",
            "result",
            "url",
            "image_url",
        ):
            value = candidate.get(key)
            if isinstance(value, (list, dict)) and bool(value):
                return True
            if _as_text(value):
                return True
    return False


def _method_figure_image_response_is_async(response_json: dict[str, Any]) -> bool:
    task_id = _method_figure_image_async_task_id(response_json)
    status_text = _method_figure_image_async_status(response_json)
    return bool(task_id and status_text in METHOD_FIGURE_IMAGE_ASYNC_STATUSES)


def _poll_method_figure_image_async_task(
    *,
    endpoint_url: str,
    task_id: str,
    api_key: str,
    timeout_seconds: int,
) -> tuple[dict[str, Any], dict[str, Any], str]:
    task_url = _method_figure_image_task_endpoint(
        endpoint_url=endpoint_url,
        task_id=task_id,
    )
    poll_record: dict[str, Any] = {
        "schema_version": "paper_stage_v2_method_figure_image_async_poll_v1",
        "task_id": _as_text(task_id),
        "task_url": task_url,
        "attempts": [],
        "completed": False,
    }
    if not task_url:
        return {}, poll_record, "method_figure_image_async_task_endpoint_missing"

    max_wait_seconds = max(1.0, float(timeout_seconds or 1))
    poll_record["max_wait_seconds"] = max_wait_seconds
    poll_record["poll_seconds"] = METHOD_FIGURE_IMAGE_ASYNC_POLL_SECONDS
    poll_record["request_error_retry_attempts"] = (
        METHOD_FIGURE_IMAGE_ASYNC_POLL_REQUEST_ERROR_RETRY_ATTEMPTS
    )
    deadline = time.monotonic() + max_wait_seconds
    attempt_index = 0
    consecutive_request_errors = 0
    last_payload: dict[str, Any] = {}

    while True:
        remaining = deadline - time.monotonic()
        if attempt_index > 0 and remaining <= 0:
            break
        attempt_index += 1
        request = urllib.request.Request(
            task_url,
            method="GET",
            headers=_method_figure_image_api_headers(api_key=api_key),
        )
        try:
            with urllib.request.urlopen(
                request,
                timeout=max(1.0, min(float(timeout_seconds or 1), 60.0)),
            ) as response:
                body = response.read().decode("utf-8", errors="replace")
                payload = json.loads(body)
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            poll_record["attempts"].append(
                {
                    "attempt_index": attempt_index,
                    "execution_status": "http_error",
                    "status_code": exc.code,
                    "response_excerpt": body[:500],
                }
            )
            return {}, poll_record, f"method_figure_image_async_poll_http_error:{exc.code}"
        except (urllib.error.URLError, ConnectionError, TimeoutError) as exc:
            consecutive_request_errors += 1
            remaining_after_error = deadline - time.monotonic()
            retryable = (
                consecutive_request_errors
                < METHOD_FIGURE_IMAGE_ASYNC_POLL_REQUEST_ERROR_RETRY_ATTEMPTS
                and remaining_after_error > 0
            )
            poll_record["attempts"].append(
                {
                    "attempt_index": attempt_index,
                    "execution_status": "request_error",
                    "retryable": retryable,
                    "error": str(exc),
                }
            )
            poll_record["last_request_error"] = str(exc)
            if retryable:
                time.sleep(
                    min(METHOD_FIGURE_IMAGE_ASYNC_POLL_SECONDS, remaining_after_error)
                )
                continue
            if remaining_after_error <= 0:
                poll_record["final_status"] = _method_figure_image_async_status(
                    last_payload
                )
                return last_payload, poll_record, "method_figure_image_async_timeout"
            return {}, poll_record, f"method_figure_image_async_poll_request_error: {exc}"
        except json.JSONDecodeError as exc:
            poll_record["attempts"].append(
                {
                    "attempt_index": attempt_index,
                    "execution_status": "json_error",
                    "error": str(exc),
                }
            )
            return {}, poll_record, f"method_figure_image_async_poll_json_decode_failed: {exc}"
        except Exception as exc:
            poll_record["attempts"].append(
                {
                    "attempt_index": attempt_index,
                    "execution_status": "failed",
                    "error": str(exc),
                }
            )
            return {}, poll_record, f"method_figure_image_async_poll_exception: {exc}"

        if not isinstance(payload, dict):
            poll_record["attempts"].append(
                {
                    "attempt_index": attempt_index,
                    "execution_status": "schema_invalid",
                }
            )
            return {}, poll_record, "method_figure_image_async_poll_response_not_object"

        consecutive_request_errors = 0
        last_payload = payload
        status_text = _method_figure_image_async_status(payload)
        data_rows = _method_figure_image_response_data_rows(payload)
        poll_record["attempts"].append(
            {
                "attempt_index": attempt_index,
                "status": status_text,
                "has_data": bool(data_rows),
                "task_id": _method_figure_image_async_task_id(payload) or task_id,
            }
        )
        if status_text in METHOD_FIGURE_IMAGE_FAILED_STATUSES:
            poll_record["final_status"] = status_text
            error_payload = _as_dict(payload.get("error", {}))
            error_message = _as_text(error_payload.get("message", ""))
            error_slug = re.sub(r"[^a-z0-9]+", "_", error_message.lower()).strip("_")
            failure_reason = f"method_figure_image_async_task_failed:{status_text}"
            if error_slug:
                failure_reason = f"{failure_reason}:{error_slug}"
            return (
                payload,
                poll_record,
                failure_reason,
            )
        if status_text in METHOD_FIGURE_IMAGE_COMPLETED_STATUSES or data_rows:
            poll_record["completed"] = True
            poll_record["final_status"] = status_text or "data_present"
            return payload, poll_record, ""
        if status_text and status_text not in METHOD_FIGURE_IMAGE_ASYNC_STATUSES:
            poll_record["final_status"] = status_text
            return (
                payload,
                poll_record,
                f"method_figure_image_async_task_unexpected_status:{status_text}",
            )

        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(METHOD_FIGURE_IMAGE_ASYNC_POLL_SECONDS, remaining))

    poll_record["final_status"] = _method_figure_image_async_status(last_payload)
    return last_payload, poll_record, "method_figure_image_async_timeout"


def _extract_method_figure_image_response(
    *,
    response_json: dict[str, Any],
    output_path: Path,
    timeout: int,
) -> tuple[str, str]:
    status_text = _as_text(response_json.get("status", "")).lower()
    task_id = _as_text(response_json.get("task_id", "") or response_json.get("id", ""))
    if task_id and status_text in METHOD_FIGURE_IMAGE_ASYNC_STATUSES:
        return f"method_figure_image_response_async_{status_text}", task_id

    data_rows = _method_figure_image_response_data_rows(response_json)
    if not data_rows:
        if _method_figure_image_response_has_unextractable_candidate(response_json):
            return "method_figure_image_response_missing_image", ""
        return "method_figure_image_response_missing_data", ""

    candidate_failures: list[str] = []
    for row in data_rows:
        if isinstance(row, str):
            image_url = _as_text(row)
            if not _method_figure_image_url_is_allowed(image_url):
                continue
            try:
                _download_method_figure_image_url(
                    image_url=image_url,
                    output_path=output_path,
                    timeout=timeout,
                )
            except Exception as exc:
                candidate_failures.append(
                    f"method_figure_image_download_failed: {exc}"
                )
                continue
            return "", image_url
        if not isinstance(row, dict):
            continue

        b64_json = _as_text(row.get("b64_json", "") or row.get("base64", ""))
        if b64_json:
            if _method_figure_image_base64_string_is_plausible(b64_json):
                try:
                    _safe_write_bytes(output_path, base64.b64decode(b64_json))
                except Exception as exc:
                    candidate_failures.append(
                        f"method_figure_image_base64_decode_failed: {exc}"
                    )
                else:
                    return "", "b64_json"
            else:
                candidate_failures.append(
                    "method_figure_image_base64_decode_failed:not_plausible_image"
                )

        image_url = _as_text(row.get("url", "") or row.get("image_url", ""))
        if image_url:
            if not _method_figure_image_url_is_allowed(image_url):
                candidate_failures.append(
                    "method_figure_image_download_failed:invalid_image_url"
                )
                continue
            try:
                _download_method_figure_image_url(
                    image_url=image_url,
                    output_path=output_path,
                    timeout=timeout,
                )
            except Exception as exc:
                candidate_failures.append(
                    f"method_figure_image_download_failed: {exc}"
                )
                continue
            return "", image_url

    if candidate_failures:
        return candidate_failures[0], ""
    return "method_figure_image_response_missing_image", ""


def _invoke_method_figure_image_relay_once(
    *,
    prompt_text: str,
    output_path: Path,
    response_output_path: Path,
    image_size: str | None = None,
    layout_profile: dict[str, Any] | None = None,
    image_model_name: str | None = None,
    async_requested: bool = True,
) -> dict[str, Any]:
    model_name = _as_text(
        image_model_name
        or getattr(PaperConfig, "MULTIMODAL_METHOD_FIGURE_IMAGE_MODEL", ""),
        default="gpt-image-2",
    )
    request_timeout_seconds = _method_figure_image_request_timeout_seconds()
    async_poll_timeout_seconds = int(PaperConfig.MULTIMODAL_CODEX_TIMEOUT_SECONDS)
    result: dict[str, Any] = {
        "schema_version": "paper_stage_v2_method_figure_image_result_v1",
        "execution_backend": "direct_image_generation",
        "model": model_name,
        "schema_valid": False,
        "validation_error": "",
        "final_output_present": False,
        "execution_status": "pending",
        "output_path": str(output_path),
        "response_output_path": str(response_output_path),
        "request_timeout_seconds": request_timeout_seconds,
        "async_poll_timeout_seconds": async_poll_timeout_seconds,
        "requested_size": _as_text(
            image_size
            or getattr(PaperConfig, "MULTIMODAL_METHOD_FIGURE_IMAGE_SIZE", ""),
            default="1024x1024",
        ),
    }
    if bool(PaperConfig.MULTIMODAL_CODEX_DRY_RUN):
        result["execution_status"] = "dry_run"
        result["validation_error"] = "method_figure_image_dry_run"
        return result

    resolved = Config.resolve_model_config(model_name)
    endpoint_url = _method_figure_image_endpoint(_as_text(resolved.get("base_url", "")))
    result["resolved_model_config"] = {
        "provider": _as_text(resolved.get("provider", "")),
        "alias": _as_text(resolved.get("alias", "")),
        "model": _as_text(resolved.get("model", "")),
        "api_key_env": _as_text(resolved.get("api_key_env", "")),
        "api_key_present": bool(resolved.get("api_key")),
        "base_url_env": _as_text(resolved.get("base_url_env", "")),
        "base_url": _as_text(resolved.get("base_url", "")),
        "url": endpoint_url,
    }
    api_key = _as_text(resolved.get("api_key", ""))
    if not api_key:
        result["execution_status"] = "configuration_error"
        result["validation_error"] = "method_figure_image_api_key_missing"
        return result
    if not endpoint_url:
        result["execution_status"] = "configuration_error"
        result["validation_error"] = "method_figure_image_endpoint_missing"
        return result

    payload, payload_mode = _method_figure_image_generation_payload(
        endpoint_url=endpoint_url,
        resolved=resolved,
        model_name=model_name,
        prompt_text=prompt_text,
        requested_size=_as_text(result.get("requested_size", ""), default="1024x1024"),
        async_requested=async_requested,
    )
    result["request_payload_mode"] = payload_mode
    result["request_payload_keys"] = sorted(str(key) for key in payload.keys())
    trace_context = _start_method_figure_image_local_trace(
        response_output_path=response_output_path,
        operation="generation" if async_requested else "generation_sync_transition",
        endpoint_url=endpoint_url,
        prompt_text=prompt_text,
        request_payload=payload,
    )
    result["local_trace"] = dict(trace_context)
    request = urllib.request.Request(
        endpoint_url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        method="POST",
        headers=_method_figure_image_api_headers(
            api_key=api_key,
            content_type="application/json",
        ),
    )
    try:
        with urllib.request.urlopen(request, timeout=request_timeout_seconds) as response:
            body = response.read().decode("utf-8", errors="replace")
            response_json = json.loads(body)
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        result["execution_status"] = "http_error"
        result["validation_error"] = f"method_figure_image_http_error:{exc.code}"
        result["response_excerpt"] = body[:1000]
        return _finish_method_figure_image_local_trace(
            result=result,
            trace_context=trace_context,
        )
    except urllib.error.URLError as exc:
        result["execution_status"] = "request_error"
        result["validation_error"] = f"method_figure_image_request_error: {exc}"
        return _finish_method_figure_image_local_trace(
            result=result,
            trace_context=trace_context,
        )
    except json.JSONDecodeError as exc:
        result["execution_status"] = "json_error"
        result["validation_error"] = f"method_figure_image_json_decode_failed: {exc}"
        return _finish_method_figure_image_local_trace(
            result=result,
            trace_context=trace_context,
        )
    except Exception as exc:
        result["execution_status"] = "failed"
        result["validation_error"] = f"method_figure_image_exception: {exc}"
        return _finish_method_figure_image_local_trace(
            result=result,
            trace_context=trace_context,
        )

    if not isinstance(response_json, dict):
        result["execution_status"] = "schema_invalid"
        result["validation_error"] = "method_figure_image_response_not_object"
        return _finish_method_figure_image_local_trace(
            result=result,
            trace_context=trace_context,
        )
    response_output_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(response_output_path, response_json, ensure_ascii=False, indent=2)
    if _method_figure_image_response_is_async(response_json):
        async_task_id = _method_figure_image_async_task_id(response_json)
        trace_context["service_task_id"] = async_task_id
        accepted_response_path = response_output_path.with_name(
            response_output_path.stem
            + "_async_accepted"
            + response_output_path.suffix
        )
        atomic_write_json(
            accepted_response_path,
            response_json,
            ensure_ascii=False,
            indent=2,
        )
        result["async_initial_response_path"] = str(accepted_response_path)
        result["async_initial_response"] = {
            "task_id": async_task_id,
            "status": _method_figure_image_async_status(response_json),
        }
        final_response_json, async_poll_record, async_poll_error = (
            _poll_method_figure_image_async_task(
                endpoint_url=endpoint_url,
                task_id=async_task_id,
                api_key=api_key,
                timeout_seconds=async_poll_timeout_seconds,
            )
        )
        result["async_poll"] = async_poll_record
        if async_poll_error:
            if isinstance(final_response_json, dict) and final_response_json:
                atomic_write_json(
                    response_output_path,
                    final_response_json,
                    ensure_ascii=False,
                    indent=2,
                )
                result["async_final_response_present"] = True
                result["async_final_response"] = {
                    "task_id": (
                        _method_figure_image_async_task_id(final_response_json)
                        or async_task_id
                    ),
                    "status": _method_figure_image_async_status(
                        final_response_json
                    ),
                    "error": _as_dict(final_response_json.get("error", {})),
                }
            result["execution_status"] = "schema_invalid"
            result["validation_error"] = async_poll_error
            return _finish_method_figure_image_local_trace(
                result=result,
                trace_context=trace_context,
            )
        response_json = final_response_json
        atomic_write_json(response_output_path, response_json, ensure_ascii=False, indent=2)
    extraction_error, source = _extract_method_figure_image_response(
        response_json=response_json,
        output_path=output_path,
        timeout=request_timeout_seconds,
    )
    if extraction_error:
        result["execution_status"] = "schema_invalid"
        result["validation_error"] = extraction_error
        return _finish_method_figure_image_local_trace(
            result=result,
            trace_context=trace_context,
        )
    validation_error, image_metadata = _validate_method_figure_png_asset(
        output_path,
        layout_profile=layout_profile,
    )
    if validation_error:
        result["execution_status"] = "asset_invalid"
        result["validation_error"] = validation_error
        result["image_metadata"] = image_metadata
        return _finish_method_figure_image_local_trace(
            result=result,
            trace_context=trace_context,
        )

    result.update(
        {
            "schema_valid": True,
            "final_output_present": True,
            "execution_status": "completed",
            "image_source": source,
            "image_metadata": image_metadata,
        }
    )
    return _finish_method_figure_image_local_trace(
        result=result,
        trace_context=trace_context,
    )


def _method_figure_image_async_failure_allows_sync_transition(
    execution_result: dict[str, Any],
) -> bool:
    """Allow one provider-operation transition for a known task contract error."""
    if _as_text(execution_result.get("execution_backend", "")) != (
        "direct_image_generation"
    ):
        return False
    resolved_config = _as_dict(execution_result.get("resolved_model_config", {}))
    if not _method_figure_image_endpoint_uses_right_codes(
        _as_text(resolved_config.get("url", ""))
    ):
        return False
    validation_error = _as_text(execution_result.get("validation_error", ""))
    if validation_error != (
        "method_figure_image_async_task_failed:failed:id_is_required"
    ):
        return False
    if bool(execution_result.get("final_output_present", False)):
        return False
    return bool(_method_figure_image_service_task_id(execution_result))


def _invoke_method_figure_image_relay(
    *,
    prompt_text: str,
    output_path: Path,
    response_output_path: Path,
    image_size: str | None = None,
    layout_profile: dict[str, Any] | None = None,
    image_model_name: str | None = None,
) -> dict[str, Any]:
    """Run one image operation, with one bounded async-to-sync transition."""
    async_result = _invoke_method_figure_image_relay_once(
        prompt_text=prompt_text,
        output_path=output_path,
        response_output_path=response_output_path,
        image_size=image_size,
        layout_profile=layout_profile,
        image_model_name=image_model_name,
        async_requested=True,
    )
    if not _method_figure_image_async_failure_allows_sync_transition(async_result):
        return async_result

    sync_response_output_path = response_output_path.with_name(
        response_output_path.stem + "_sync_transition" + response_output_path.suffix
    )
    sync_response_output_path.unlink(missing_ok=True)
    sync_result = _invoke_method_figure_image_relay_once(
        prompt_text=prompt_text,
        output_path=output_path,
        response_output_path=sync_response_output_path,
        image_size=image_size,
        layout_profile=layout_profile,
        image_model_name=image_model_name,
        async_requested=False,
    )
    async_task_id = _method_figure_image_service_task_id(async_result)
    operation_attempts = [
        {
            "request_mode": "async",
            "execution_status": _as_text(async_result.get("execution_status", "")),
            "validation_error": _as_text(async_result.get("validation_error", "")),
            "service_task_id": async_task_id,
            "response_output_path": _as_text(
                async_result.get("response_output_path", "")
            ),
        },
        {
            "request_mode": "sync",
            "execution_status": _as_text(sync_result.get("execution_status", "")),
            "validation_error": _as_text(sync_result.get("validation_error", "")),
            "service_task_id": _method_figure_image_service_task_id(sync_result),
            "response_output_path": _as_text(
                sync_result.get("response_output_path", "")
            ),
        },
    ]
    accepted_task_ids = _ordered_unique_strings(
        [
            async_task_id,
            *_as_list(sync_result.get("accepted_provider_task_ids", [])),
        ]
    )
    result = dict(sync_result)
    result["operation_attempts"] = operation_attempts
    result["operation_transition"] = {
        "transition": "async_to_sync",
        "source_validation_error": _as_text(async_result.get("validation_error", "")),
        "source_task_id": async_task_id,
        "sync_request_payload_mode": _as_text(
            sync_result.get("request_payload_mode", "")
        ),
        "sync_succeeded": bool(sync_result.get("schema_valid", False)),
    }
    result["image_post_count"] = 2
    result["accepted_provider_task_ids"] = accepted_task_ids
    result["async_initial_response_path"] = _as_text(
        async_result.get(
            "async_initial_response_path",
            async_result.get("response_output_path", ""),
        )
    )
    result["async_initial_response"] = copy.deepcopy(
        _as_dict(async_result.get("async_initial_response", {}))
    )
    result["async_final_response"] = copy.deepcopy(
        _as_dict(async_result.get("async_final_response", {}))
    )
    result["sync_transition_response_path"] = _as_text(
        sync_result.get("response_output_path", "")
    )
    result["async_initial_validation_error"] = _as_text(
        async_result.get("validation_error", "")
    )
    if sync_response_output_path.is_file():
        sync_payload = _read_json(sync_response_output_path)
        if sync_payload:
            atomic_write_json(
                response_output_path,
                sync_payload,
                ensure_ascii=False,
                indent=2,
            )
            result["response_output_path"] = str(response_output_path)
            result["selected_response_output_path"] = str(sync_response_output_path)
    return result


def _method_figure_image_size_candidates() -> list[str]:
    configured = getattr(
        PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_IMAGE_SIZE_CANDIDATES",
        [],
    )
    primary_size = _as_text(
        getattr(PaperConfig, "MULTIMODAL_METHOD_FIGURE_IMAGE_SIZE", ""),
        default="1024x1024",
    )
    raw_values: list[Any] = []
    model_name = _as_text(
        getattr(PaperConfig, "MULTIMODAL_METHOD_FIGURE_IMAGE_MODEL", ""),
        default="gpt-image-2",
    )
    try:
        resolved = Config.resolve_model_config(model_name)
        endpoint_url = _method_figure_image_endpoint(_as_text(resolved.get("base_url", "")))
    except Exception:
        endpoint_url = ""
    configured_values: list[Any] = []
    if isinstance(configured, (list, tuple)):
        configured_values.extend(configured)
    elif _as_text(configured):
        configured_values.extend(
            item.strip()
            for item in _as_text(configured).split(",")
            if item.strip()
        )
    right_codes_endpoint = _method_figure_image_endpoint_uses_right_codes(endpoint_url)
    if right_codes_endpoint:
        raw_values.extend(["auto", "16:9"])
    if configured_values:
        raw_values.extend(configured_values)
    else:
        raw_values.append(primary_size)
        raw_values.extend(["1536x1024", "1792x1024", "1024x1024"])

    candidates: list[str] = []
    for value in raw_values:
        text = _as_text(value)
        if text and text not in candidates:
            candidates.append(text)
    return candidates or ["1024x1024"]


def _image_size_candidate_is_square(value: Any) -> bool:
    text = _as_text(value).lower().replace(" ", "")
    if text in {"1:1", "square"}:
        return True
    if "x" not in text:
        return False
    width_text, height_text = text.split("x", 1)
    try:
        return int(width_text) == int(height_text)
    except ValueError:
        return False


def _image_size_candidate_is_explicit_square_pixels(value: Any) -> bool:
    text = _as_text(value).lower().replace(" ", "")
    if "x" not in text:
        return False
    width_text, height_text = text.split("x", 1)
    try:
        width = int(width_text)
        height = int(height_text)
    except ValueError:
        return False
    return width > 0 and width == height


def _prior_limitations_image_size_candidates() -> list[str]:
    configured = getattr(
        PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_IMAGE_SIZE_CANDIDATES",
        [],
    )
    configured_values: list[Any] = []
    if isinstance(configured, (list, tuple)):
        configured_values.extend(configured)
    elif _as_text(configured):
        configured_values.extend(
            item.strip()
            for item in _as_text(configured).split(",")
            if item.strip()
        )
    primary_size = _as_text(
        getattr(PaperConfig, "MULTIMODAL_METHOD_FIGURE_IMAGE_SIZE", ""),
        default="1024x1024",
    )
    raw_values: list[Any] = ["1024x1024"]
    if _image_size_candidate_is_explicit_square_pixels(primary_size):
        raw_values.append(primary_size)
    raw_values.extend(
        value
        for value in configured_values
        if _image_size_candidate_is_explicit_square_pixels(value)
    )

    candidates: list[str] = []
    for value in raw_values:
        text = _as_text(value)
        if text and text not in candidates:
            candidates.append(text)
    return candidates or ["1024x1024"]


def _managed_image_figure_image_size_candidates(spec: dict[str, Any] | None) -> list[str]:
    if _managed_image_figure_is_prior_limitations(spec):
        return _prior_limitations_image_size_candidates()
    return _method_figure_image_size_candidates()


def _method_figure_image_edit_primary_size() -> str:
    primary_size = _as_text(
        getattr(PaperConfig, "MULTIMODAL_METHOD_FIGURE_IMAGE_SIZE", ""),
        default="1024x1024",
    )
    if _method_figure_image_requested_size_is_explicit_pixel(primary_size):
        return primary_size
    return ""


def _method_figure_image_edit_can_satisfy_method_layout() -> bool:
    requested_size = _method_figure_image_edit_primary_size()
    if not _method_figure_image_requested_size_is_explicit_pixel(requested_size):
        return False
    try:
        width_text, height_text = requested_size.lower().split("x", 1)
        aspect_ratio = int(width_text) / int(height_text)
    except (TypeError, ValueError, ZeroDivisionError):
        return False
    layout_profile = _method_figure_layout_profile()
    return (
        float(layout_profile["min_aspect_ratio"])
        <= aspect_ratio
        <= float(layout_profile["max_aspect_ratio"])
    )


def _method_figure_image_edit_retry_is_eligible(
    *,
    feedback: dict[str, Any],
    source_image_path: Path,
    asset_generation_backend: str,
) -> bool:
    return (
        bool(feedback)
        and source_image_path.exists()
        and source_image_path.is_file()
        # A successful image edit is still a raster candidate that can be
        # repaired again.  Restricting this to the initial generation caused a
        # blocked but visually stronger edit to be replaced by an unrelated
        # fresh generation on the next review pass.
        and asset_generation_backend in METHOD_FIGURE_PNG_ONLY_BACKENDS
        and _method_figure_image_edit_can_satisfy_method_layout()
    )


def _method_figure_image_response_path_for_attempt(
    *,
    base_path: Path,
    attempt_index: int,
) -> Path:
    return base_path.with_name(
        f"{base_path.stem}_attempt_{attempt_index + 1:02d}{base_path.suffix}"
    )


def _method_figure_image_candidate_path_for_attempt(
    *,
    response_path: Path,
) -> Path:
    return response_path.with_suffix(".png")


def _method_figure_image_request_retry_attempts() -> int:
    return max(
        0,
        int(
            getattr(
                PaperConfig,
                "MULTIMODAL_METHOD_FIGURE_IMAGE_REQUEST_RETRY_ATTEMPTS",
                1,
            )
            or 0
        ),
    )


def _method_figure_image_request_timeout_seconds() -> int:
    return max(
        1,
        int(
            getattr(
                PaperConfig,
                "MULTIMODAL_METHOD_FIGURE_IMAGE_REQUEST_TIMEOUT_SECONDS",
                180,
            )
            or 180
        ),
    )


def _method_figure_image_request_error_is_safe_to_retry(
    execution_result: dict[str, Any],
) -> bool:
    if _as_text(execution_result.get("execution_status", "")) != "request_error":
        return False
    if not _as_text(execution_result.get("validation_error", "")).startswith(
        "method_figure_image_request_error:"
    ):
        return False
    local_trace = _as_dict(execution_result.get("local_trace", {}))
    async_poll = _as_dict(execution_result.get("async_poll", {}))
    return not bool(
        _as_text(local_trace.get("service_task_id", ""))
        or _as_text(async_poll.get("task_id", ""))
    )


def _method_figure_image_service_task_id(
    execution_result: dict[str, Any],
) -> str:
    local_trace = _as_dict(execution_result.get("local_trace", {}))
    async_poll = _as_dict(execution_result.get("async_poll", {}))
    task_id = _as_text(
        local_trace.get("service_task_id", async_poll.get("task_id", ""))
    )
    if task_id:
        return task_id
    accepted_task_ids = _as_list(
        execution_result.get("accepted_provider_task_ids", [])
    )
    return _as_text(accepted_task_ids[0]) if accepted_task_ids else ""


def _invoke_method_figure_image_with_size_candidates(
    *,
    prompt_text: str,
    output_path: Path,
    response_output_path: Path,
    paths: dict[str, Path],
    size_candidates: list[str] | None = None,
    layout_profile: dict[str, Any] | None = None,
) -> dict[str, Any]:
    attempts: list[dict[str, Any]] = []
    cleanup_errors: list[dict[str, str]] = []
    final_result: dict[str, Any] | None = None
    candidates = (
        list(size_candidates)
        if size_candidates
        else _method_figure_image_size_candidates()
    )
    request_retry_attempts = _method_figure_image_request_retry_attempts()
    primary_model_name = _as_text(
        getattr(PaperConfig, "MULTIMODAL_METHOD_FIGURE_IMAGE_MODEL", ""),
        default="gpt-image-2",
    )
    active_model_name = primary_model_name
    vip_model_name = _method_figure_image_vip_failover_model(primary_model_name)
    vip_failover_attempted = False
    for size_index, image_size in enumerate(candidates):
        request_retry_index = 0
        while True:
            attempt_index = len(attempts) + 1
            candidate_response_path = _method_figure_image_response_path_for_attempt(
                base_path=response_output_path,
                attempt_index=attempt_index - 1,
            )
            candidate_output_path = _method_figure_image_candidate_path_for_attempt(
                response_path=candidate_response_path,
            )
            candidate_output_path.unlink(missing_ok=True)
            candidate_response_path.unlink(missing_ok=True)
            execution_result = _invoke_method_figure_image_relay(
                prompt_text=prompt_text,
                output_path=candidate_output_path,
                response_output_path=candidate_response_path,
                image_size=image_size,
                layout_profile=layout_profile,
                image_model_name=active_model_name,
            )
            execution_result["attempt_index"] = attempt_index
            execution_result["size_candidate_index"] = size_index + 1
            execution_result["request_retry_index"] = request_retry_index
            execution_result["attempted_sizes"] = list(candidates)
            execution_result["candidate_output_path"] = str(candidate_output_path)
            service_task_id = _method_figure_image_service_task_id(execution_result)
            accepted_provider_task_ids = _ordered_unique_strings(
                [
                    *_as_list(
                        execution_result.get("accepted_provider_task_ids", [])
                    ),
                    service_task_id,
                ]
            )
            attempts.append(
                {
                    "attempt_index": attempt_index,
                    "size_candidate_index": size_index + 1,
                    "request_retry_index": request_retry_index,
                    "requested_size": image_size,
                    "requested_model": active_model_name,
                    "schema_valid": bool(execution_result.get("schema_valid", False)),
                    "execution_status": _as_text(
                        execution_result.get("execution_status", "")
                    ),
                    "validation_error": _as_text(
                        execution_result.get("validation_error", "")
                    ),
                    "response_output_path": str(candidate_response_path),
                    "candidate_output_path": str(candidate_output_path),
                    "service_task_id": service_task_id,
                    "accepted_provider_task_ids": accepted_provider_task_ids,
                    "image_post_count": int(
                        execution_result.get("image_post_count", 1) or 0
                    ),
                    "operation_attempts": copy.deepcopy(
                        _as_list(execution_result.get("operation_attempts", []))
                    ),
                    "image_metadata": _as_dict(
                        execution_result.get("image_metadata", {})
                    ),
                    "elapsed_ms": float(
                        execution_result.get("elapsed_ms", 0.0) or 0.0
                    ),
                }
            )
            final_result = execution_result
            if bool(execution_result.get("schema_valid", False)):
                validation_error, image_metadata = _validate_method_figure_png_asset(
                    candidate_output_path,
                    layout_profile=layout_profile,
                )
                if validation_error:
                    execution_result["schema_valid"] = False
                    execution_result["final_output_present"] = False
                    execution_result["execution_status"] = "asset_invalid"
                    execution_result["validation_error"] = validation_error
                    execution_result["image_metadata"] = image_metadata
                    attempts[-1]["schema_valid"] = False
                    attempts[-1]["execution_status"] = "asset_invalid"
                    attempts[-1]["validation_error"] = validation_error
                    attempts[-1]["image_metadata"] = image_metadata
                    final_result = execution_result
                else:
                    execution_result["image_metadata"] = image_metadata
                    attempts[-1]["image_metadata"] = image_metadata
                    final_result = execution_result
            if bool(execution_result.get("schema_valid", False)):
                promotion_error, _ = (
                    _promote_method_figure_image_candidate_with_local_history(
                        candidate_output_path=candidate_output_path,
                        output_path=output_path,
                        execution_result=execution_result,
                    )
                )
                if promotion_error:
                    execution_result["schema_valid"] = False
                    execution_result["final_output_present"] = False
                    execution_result["execution_status"] = "asset_promotion_failed"
                    execution_result["validation_error"] = promotion_error
                    attempts[-1]["schema_valid"] = False
                    attempts[-1]["execution_status"] = "asset_promotion_failed"
                    attempts[-1]["validation_error"] = _as_text(
                        execution_result.get("validation_error", "")
                    )
                else:
                    execution_result["output_path"] = str(output_path)
                    attempts[-1]["output_path"] = str(output_path)
                    final_result = execution_result
                    break
            if candidate_output_path.exists():
                try:
                    candidate_output_path.unlink()
                except OSError as exc:
                    cleanup_errors.append(
                        {
                            "path_key": "method_figure_image_candidate_path",
                            "path": str(candidate_output_path),
                            "error": f"{type(exc).__name__}: {exc}",
                        }
                    )
            if (
                not vip_failover_attempted
                and vip_model_name
                and active_model_name == primary_model_name
                and _image_backend_failure_is_excessive_system_load(
                    execution_result
                )
            ):
                attempts[-1]["model_failover_target"] = vip_model_name
                active_model_name = vip_model_name
                vip_failover_attempted = True
                request_retry_index = 0
                continue
            if (
                request_retry_index < request_retry_attempts
                and _method_figure_image_request_error_is_safe_to_retry(
                    execution_result
                )
            ):
                request_retry_index += 1
                continue
            break
        if bool(_as_dict(final_result).get("schema_valid", False)):
            break
        if _method_figure_image_failure_should_stop_size_retry(
            _as_dict(final_result)
        ):
            break

    if final_result is None:
        final_result = {
            "schema_version": "paper_stage_v2_method_figure_image_result_v1",
            "execution_backend": "direct_image_generation",
            "schema_valid": False,
            "validation_error": "method_figure_image_no_size_candidates",
            "final_output_present": False,
            "execution_status": "configuration_error",
            "output_path": str(output_path),
            "response_output_path": str(response_output_path),
        }
    final_result["initial_model"] = primary_model_name
    final_result["selected_model"] = _as_text(
        final_result.get("model", ""),
        default=active_model_name,
    )
    final_result["vip_failover_available"] = bool(vip_model_name)
    final_result["vip_failover_attempted"] = vip_failover_attempted
    selected_response_text = _as_text(final_result.get("response_output_path", ""))
    selected_response_path = Path(selected_response_text) if selected_response_text else Path()
    if selected_response_text and selected_response_path.is_file():
        try:
            selected_response_payload = _read_json(selected_response_path)
            atomic_write_json(
                response_output_path,
                selected_response_payload,
                ensure_ascii=False,
                indent=2,
            )
            final_result["selected_response_output_path"] = str(selected_response_path)
            final_result["response_output_path"] = str(response_output_path)
        except Exception:
            final_result["selected_response_output_path"] = str(selected_response_path)
    final_result["attempted_sizes"] = list(candidates)
    final_result["attempts"] = attempts
    if cleanup_errors:
        final_result["cleanup_errors"] = cleanup_errors
    return final_result


def _invoke_method_figure_image_edit_relay(
    *,
    prompt_text: str,
    input_image_path: Path,
    output_path: Path,
    response_output_path: Path,
    image_size: str | None = None,
    image_field_name: str = "image[]",
    include_optional_fields: bool = True,
) -> dict[str, Any]:
    model_name = _as_text(
        getattr(PaperConfig, "MULTIMODAL_METHOD_FIGURE_IMAGE_MODEL", ""),
        default="gpt-image-2",
    )
    request_timeout_seconds = _method_figure_image_request_timeout_seconds()
    async_poll_timeout_seconds = int(PaperConfig.MULTIMODAL_CODEX_TIMEOUT_SECONDS)
    result: dict[str, Any] = {
        "schema_version": "paper_stage_v2_method_figure_image_result_v1",
        "execution_backend": "direct_image_edit_retry",
        "model": model_name,
        "schema_valid": False,
        "validation_error": "",
        "final_output_present": False,
        "execution_status": "pending",
        "input_image_path": str(input_image_path),
        "output_path": str(output_path),
        "response_output_path": str(response_output_path),
        "request_timeout_seconds": request_timeout_seconds,
        "async_poll_timeout_seconds": async_poll_timeout_seconds,
        "image_field_name": _as_text(image_field_name, default="image[]"),
        "include_optional_fields": bool(include_optional_fields),
        "requested_size": _as_text(
            image_size
            or getattr(PaperConfig, "MULTIMODAL_METHOD_FIGURE_IMAGE_SIZE", ""),
            default="1024x1024",
        ),
    }
    if bool(PaperConfig.MULTIMODAL_CODEX_DRY_RUN):
        result["execution_status"] = "dry_run"
        result["validation_error"] = "method_figure_image_edit_dry_run"
        return result
    source_path = Path(input_image_path)
    if not source_path.exists() or not source_path.is_file():
        result["execution_status"] = "asset_missing"
        result["validation_error"] = "method_figure_image_edit_source_missing"
        return result

    resolved = Config.resolve_model_config(model_name)
    endpoint_url = _method_figure_image_edit_endpoint(_as_text(resolved.get("base_url", "")))
    result["resolved_model_config"] = {
        "provider": _as_text(resolved.get("provider", "")),
        "alias": _as_text(resolved.get("alias", "")),
        "model": _as_text(resolved.get("model", "")),
        "api_key_env": _as_text(resolved.get("api_key_env", "")),
        "api_key_present": bool(resolved.get("api_key")),
        "base_url_env": _as_text(resolved.get("base_url_env", "")),
        "base_url": _as_text(resolved.get("base_url", "")),
        "url": endpoint_url,
    }
    api_key = _as_text(resolved.get("api_key", ""))
    if not api_key:
        result["execution_status"] = "configuration_error"
        result["validation_error"] = "method_figure_image_edit_api_key_missing"
        return result
    if not endpoint_url:
        result["execution_status"] = "configuration_error"
        result["validation_error"] = "method_figure_image_edit_endpoint_missing"
        return result

    fields = {
        "model": _as_text(resolved.get("model", model_name), default=model_name),
        "prompt": prompt_text,
        "size": _as_text(result.get("requested_size", ""), default="1024x1024"),
    }
    if _method_figure_image_endpoint_uses_right_codes(endpoint_url):
        fields["async"] = "true"
    if include_optional_fields:
        fields["response_format"] = _as_text(
            getattr(PaperConfig, "MULTIMODAL_METHOD_FIGURE_IMAGE_RESPONSE_FORMAT", ""),
            default="url",
        )
        fields["output_format"] = "png"
    try:
        content_type, body = _multipart_form_data_bytes(
            fields=fields,
            file_field_name=_as_text(image_field_name, default="image[]"),
            file_path=source_path,
        )
    except Exception as exc:
        result["execution_status"] = "asset_read_error"
        result["validation_error"] = f"method_figure_image_edit_source_read_failed: {exc}"
        return result

    trace_payload = dict(fields)
    trace_payload["_image_field_name"] = _as_text(
        image_field_name,
        default="image[]",
    )
    trace_context = _start_method_figure_image_local_trace(
        response_output_path=response_output_path,
        operation="edit",
        endpoint_url=endpoint_url,
        prompt_text=prompt_text,
        request_payload=trace_payload,
    )
    result["local_trace"] = dict(trace_context)
    request = urllib.request.Request(
        endpoint_url,
        data=body,
        method="POST",
        headers=_method_figure_image_api_headers(
            api_key=api_key,
            content_type=content_type,
        ),
    )
    try:
        with urllib.request.urlopen(request, timeout=request_timeout_seconds) as response:
            body_text = response.read().decode("utf-8", errors="replace")
            response_json = json.loads(body_text)
    except urllib.error.HTTPError as exc:
        body_text = exc.read().decode("utf-8", errors="replace")
        result["execution_status"] = "http_error"
        result["validation_error"] = f"method_figure_image_edit_http_error:{exc.code}"
        result["response_excerpt"] = body_text[:1000]
        return _finish_method_figure_image_local_trace(
            result=result,
            trace_context=trace_context,
        )
    except urllib.error.URLError as exc:
        result["execution_status"] = "request_error"
        result["validation_error"] = f"method_figure_image_edit_request_error: {exc}"
        return _finish_method_figure_image_local_trace(
            result=result,
            trace_context=trace_context,
        )
    except json.JSONDecodeError as exc:
        result["execution_status"] = "json_error"
        result["validation_error"] = f"method_figure_image_edit_json_decode_failed: {exc}"
        return _finish_method_figure_image_local_trace(
            result=result,
            trace_context=trace_context,
        )
    except Exception as exc:
        result["execution_status"] = "failed"
        result["validation_error"] = f"method_figure_image_edit_exception: {exc}"
        return _finish_method_figure_image_local_trace(
            result=result,
            trace_context=trace_context,
        )

    if not isinstance(response_json, dict):
        result["execution_status"] = "schema_invalid"
        result["validation_error"] = "method_figure_image_edit_response_not_object"
        return _finish_method_figure_image_local_trace(
            result=result,
            trace_context=trace_context,
        )
    response_output_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(response_output_path, response_json, ensure_ascii=False, indent=2)
    if _method_figure_image_response_is_async(response_json):
        async_task_id = _method_figure_image_async_task_id(response_json)
        trace_context["service_task_id"] = async_task_id
        final_response_json, async_poll_record, async_poll_error = (
            _poll_method_figure_image_async_task(
                endpoint_url=endpoint_url,
                task_id=async_task_id,
                api_key=api_key,
                timeout_seconds=async_poll_timeout_seconds,
            )
        )
        result["async_poll"] = async_poll_record
        if async_poll_error:
            if isinstance(final_response_json, dict) and final_response_json:
                atomic_write_json(
                    response_output_path,
                    final_response_json,
                    ensure_ascii=False,
                    indent=2,
                )
                result["async_final_response_present"] = True
            result["execution_status"] = "schema_invalid"
            result["validation_error"] = async_poll_error.replace(
                "method_figure_image_",
                "method_figure_image_edit_",
                1,
            )
            return _finish_method_figure_image_local_trace(
                result=result,
                trace_context=trace_context,
            )
        response_json = final_response_json
        atomic_write_json(response_output_path, response_json, ensure_ascii=False, indent=2)
    extraction_error, source = _extract_method_figure_image_response(
        response_json=response_json,
        output_path=output_path,
        timeout=request_timeout_seconds,
    )
    if extraction_error:
        result["execution_status"] = "schema_invalid"
        result["validation_error"] = extraction_error.replace(
            "method_figure_image_",
            "method_figure_image_edit_",
            1,
        )
        return _finish_method_figure_image_local_trace(
            result=result,
            trace_context=trace_context,
        )
    validation_error, image_metadata = _validate_method_figure_png_asset(output_path)
    if validation_error:
        result["execution_status"] = "asset_invalid"
        result["validation_error"] = validation_error.replace(
            "method_figure_image_",
            "method_figure_image_edit_",
            1,
        )
        result["image_metadata"] = image_metadata
        return _finish_method_figure_image_local_trace(
            result=result,
            trace_context=trace_context,
        )

    result.update(
        {
            "schema_valid": True,
            "final_output_present": True,
            "execution_status": "completed",
            "image_source": source,
            "image_metadata": image_metadata,
        }
    )
    return _finish_method_figure_image_local_trace(
        result=result,
        trace_context=trace_context,
    )


def _invoke_method_figure_image_edit_with_field_candidates(
    *,
    prompt_text: str,
    input_image_path: Path,
    output_path: Path,
    response_output_path: Path,
    paths: dict[str, Path],
) -> dict[str, Any]:
    attempts: list[dict[str, Any]] = []
    cleanup_errors: list[dict[str, str]] = []
    final_result: dict[str, Any] | None = None
    primary_size = _method_figure_image_edit_primary_size()
    field_plan = [
        (field_name, True) for field_name in METHOD_FIGURE_IMAGE_EDIT_FIELD_NAMES
    ] + [(field_name, False) for field_name in METHOD_FIGURE_IMAGE_EDIT_FIELD_NAMES]
    for index, (field_name, include_optional_fields) in enumerate(field_plan):
        candidate_response_path = _method_figure_image_response_path_for_attempt(
            base_path=response_output_path,
            attempt_index=index,
        )
        candidate_output_path = _method_figure_image_candidate_path_for_attempt(
            response_path=candidate_response_path,
        )
        candidate_output_path.unlink(missing_ok=True)
        candidate_response_path.unlink(missing_ok=True)
        execution_result = _invoke_method_figure_image_edit_relay(
            prompt_text=prompt_text,
            input_image_path=input_image_path,
            output_path=candidate_output_path,
            response_output_path=candidate_response_path,
            image_size=primary_size,
            image_field_name=field_name,
            include_optional_fields=include_optional_fields,
        )
        execution_result["attempt_index"] = index + 1
        execution_result["candidate_output_path"] = str(candidate_output_path)
        attempts.append(
            {
                "attempt_index": index + 1,
                "image_field_name": field_name,
                "include_optional_fields": bool(include_optional_fields),
                "requested_size": primary_size,
                "schema_valid": bool(execution_result.get("schema_valid", False)),
                "execution_status": _as_text(execution_result.get("execution_status", "")),
                "validation_error": _as_text(execution_result.get("validation_error", "")),
                "response_output_path": str(candidate_response_path),
                "candidate_output_path": str(candidate_output_path),
                "service_task_id": _method_figure_image_service_task_id(
                    execution_result
                ),
                "image_metadata": _as_dict(execution_result.get("image_metadata", {})),
                "elapsed_ms": float(execution_result.get("elapsed_ms", 0.0) or 0.0),
            }
        )
        final_result = execution_result
        if bool(execution_result.get("schema_valid", False)):
            validation_error, image_metadata = _validate_method_figure_png_asset(
                candidate_output_path
            )
            if validation_error:
                execution_result["schema_valid"] = False
                execution_result["final_output_present"] = False
                execution_result["execution_status"] = "asset_invalid"
                execution_result["validation_error"] = validation_error
                execution_result["image_metadata"] = image_metadata
                attempts[-1]["schema_valid"] = False
                attempts[-1]["execution_status"] = "asset_invalid"
                attempts[-1]["validation_error"] = validation_error
                attempts[-1]["image_metadata"] = image_metadata
            else:
                execution_result["image_metadata"] = image_metadata
                attempts[-1]["image_metadata"] = image_metadata
                promotion_error, _ = (
                    _promote_method_figure_image_candidate_with_local_history(
                        candidate_output_path=candidate_output_path,
                        output_path=output_path,
                        execution_result=execution_result,
                    )
                )
                if promotion_error:
                    execution_result["schema_valid"] = False
                    execution_result["final_output_present"] = False
                    execution_result["execution_status"] = "asset_promotion_failed"
                    execution_result["validation_error"] = promotion_error.replace(
                        "method_figure_image_",
                        "method_figure_image_edit_",
                        1,
                    )
                    attempts[-1]["schema_valid"] = False
                    attempts[-1]["execution_status"] = "asset_promotion_failed"
                    attempts[-1]["validation_error"] = _as_text(
                        execution_result.get("validation_error", "")
                    )
                else:
                    execution_result["output_path"] = str(output_path)
                    attempts[-1]["output_path"] = str(output_path)
                    final_result = execution_result
                    break
        if candidate_output_path.exists():
            try:
                candidate_output_path.unlink()
            except OSError as exc:
                cleanup_errors.append(
                    {
                        "path_key": "method_figure_image_edit_candidate_path",
                        "path": str(candidate_output_path),
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                )
        if _method_figure_image_failure_should_stop_size_retry(execution_result):
            break

    if final_result is None:
        final_result = {
            "schema_version": "paper_stage_v2_method_figure_image_result_v1",
            "execution_backend": "direct_image_edit_retry",
            "schema_valid": False,
            "validation_error": "method_figure_image_edit_no_field_candidates",
            "final_output_present": False,
            "execution_status": "configuration_error",
            "input_image_path": str(input_image_path),
            "output_path": str(output_path),
            "response_output_path": str(response_output_path),
        }
    selected_response_text = _as_text(final_result.get("response_output_path", ""))
    selected_response_path = Path(selected_response_text) if selected_response_text else Path()
    if selected_response_text and selected_response_path.is_file():
        try:
            selected_response_payload = _read_json(selected_response_path)
            atomic_write_json(
                response_output_path,
                selected_response_payload,
                ensure_ascii=False,
                indent=2,
            )
            final_result["selected_response_output_path"] = str(selected_response_path)
            final_result["response_output_path"] = str(response_output_path)
        except Exception:
            final_result["selected_response_output_path"] = str(selected_response_path)
    final_result["input_image_path"] = str(input_image_path)
    final_result["attempts"] = attempts
    if cleanup_errors:
        final_result["cleanup_errors"] = cleanup_errors
    return final_result


def _svg_local_name(tag: Any) -> str:
    text = str(tag or "")
    if "}" in text:
        text = text.rsplit("}", 1)[-1]
    return text.lower()


def _parse_svg_dimension(value: str) -> float | None:
    match = re.match(r"^\s*([0-9]+(?:\.[0-9]+)?)", str(value or ""))
    if not match:
        return None
    try:
        return float(match.group(1))
    except ValueError:
        return None


def _validate_codex_method_svg_content(svg_content: str) -> str:
    text = str(svg_content or "").strip()
    if "<svg" not in text.lower():
        return "codex_method_figure_svg_missing"
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return "codex_method_figure_svg_parse_failed"
    if _svg_local_name(root.tag) != "svg":
        return "codex_method_figure_svg_root_mismatch"

    width = _parse_svg_dimension(root.attrib.get("width", ""))
    height = _parse_svg_dimension(root.attrib.get("height", ""))
    view_box_values = [
        _parse_svg_dimension(value)
        for value in re.split(r"[\s,]+", str(root.attrib.get("viewBox", "")).strip())
        if value
    ]
    if len(view_box_values) == 4 and all(value is not None for value in view_box_values):
        width = width or view_box_values[2]
        height = height or view_box_values[3]
    if width is None or height is None or width < 600 or height < 360:
        return "codex_method_figure_svg_canvas_too_small"

    text_nodes = 0
    for node in root.iter():
        local_name = _svg_local_name(node.tag)
        if local_name in {"script", "foreignobject", "iframe", "object", "embed"}:
            return "codex_method_figure_svg_disallowed_element:" + local_name
        if local_name == "image":
            return "codex_method_figure_svg_raster_embed_disallowed"
        for attr_name, attr_value in node.attrib.items():
            normalized_name = str(attr_name or "").lower()
            normalized_value = str(attr_value or "").strip().lower()
            if normalized_name.endswith("href") and (
                normalized_value.startswith(("http://", "https://", "file:"))
                or normalized_value.startswith("data:")
            ):
                return "codex_method_figure_svg_external_reference_disallowed"
            if normalized_value.startswith("url(http"):
                return "codex_method_figure_svg_external_reference_disallowed"
        if local_name == "style" and "@import" in "".join(node.itertext()).lower():
            return "codex_method_figure_svg_external_style_disallowed"
        if local_name == "text" and " ".join(node.itertext()).strip():
            text_nodes += 1
    if text_nodes < 3:
        return "codex_method_figure_svg_text_missing"
    return ""


def _extract_json_object_from_llm_text(text: str) -> dict[str, Any]:
    raw_text = str(text or "").strip()
    if not raw_text:
        return {}
    candidates = [raw_text]
    candidates.extend(
        match.strip()
        for match in re.findall(r"```(?:json)?\s*(.*?)```", raw_text, re.DOTALL | re.IGNORECASE)
        if str(match or "").strip()
    )
    object_match = re.search(r"\{.*\}", raw_text, re.DOTALL)
    if object_match:
        candidates.append(object_match.group(0).strip())
    for candidate in candidates:
        try:
            payload = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict):
            return payload
    return {}


def _codex_method_figure_svg_text(payload: dict[str, Any]) -> str:
    for key in (
        "svg_content",
        "svg",
        "svgContent",
        "figure_svg",
        "figureSvg",
    ):
        text = _as_text(payload.get(key, ""))
        if "<svg" in text.lower():
            return text
    return ""


def _normalize_codex_method_figure_output_payload_with_record(
    payload: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    record: dict[str, Any] = {
        "applied": False,
        "actions": [],
        "original_schema_version": "",
        "original_figure_id": "",
        "conflicting_schema_version": False,
        "conflicting_figure_id": False,
        "normalized_missing_figure_id": False,
    }
    if not isinstance(payload, dict) or not payload:
        return {}, record
    if "schema_version" in payload:
        record["original_schema_version"] = _as_text(payload.get("schema_version", ""))
        if (
            record["original_schema_version"]
            and record["original_schema_version"]
            != CODEX_METHOD_FIGURE_OUTPUT_SCHEMA_VERSION
        ):
            record["applied"] = True
            record["conflicting_schema_version"] = True
            record["actions"].append("conflicting_schema_version_preserved")
            return dict(payload), record
    if "figure_id" in payload:
        record["original_figure_id"] = _as_text(payload.get("figure_id", ""))
        if (
            record["original_figure_id"]
            and record["original_figure_id"] != "main_method_overview"
        ):
            record["applied"] = True
            record["conflicting_figure_id"] = True
            record["actions"].append("conflicting_figure_id_preserved")
            return dict(payload), record

    svg_content = _codex_method_figure_svg_text(payload)
    if not svg_content:
        for key in ("output", "figure", "method_figure", "method_figure_output"):
            nested = payload.get(key)
            if isinstance(nested, dict):
                normalized_nested, nested_record = (
                    _normalize_codex_method_figure_output_payload_with_record(nested)
                )
                if normalized_nested:
                    nested_record["applied"] = True
                    nested_record["actions"] = [
                        f"used_nested_payload:{key}",
                        *_as_list(nested_record.get("actions", [])),
                    ]
                    return normalized_nested, nested_record
        return dict(payload), record

    normalized = dict(payload)
    schema_version = _as_text(normalized.get("schema_version", ""))
    if not schema_version:
        normalized["schema_version"] = CODEX_METHOD_FIGURE_OUTPUT_SCHEMA_VERSION
        record["applied"] = True
        record["actions"].append("defaulted_schema_version")

    if not _as_text(normalized.get("figure_id", "")):
        normalized["figure_id"] = "main_method_overview"
        record["applied"] = True
        record["normalized_missing_figure_id"] = True
        record["actions"].append("defaulted_figure_id")
    if not _as_text(normalized.get("title", "")):
        record["applied"] = True
        record["actions"].append("defaulted_title")
    normalized["title"] = _as_text(
        normalized.get("title", ""),
        default="Method Overview",
    )
    if not _as_text(normalized.get("alt_text", "") or normalized.get("altText", "")):
        record["applied"] = True
        record["actions"].append("defaulted_alt_text")
    normalized["alt_text"] = _as_text(
        normalized.get("alt_text", "") or normalized.get("altText", ""),
        default="Method overview diagram.",
    )
    if not _as_text(
        normalized.get("visual_summary", "")
        or normalized.get("visualSummary", "")
        or normalized.get("description", "")
    ):
        record["applied"] = True
        record["actions"].append("defaulted_visual_summary")
    normalized["visual_summary"] = _as_text(
        normalized.get("visual_summary", "")
        or normalized.get("visualSummary", "")
        or normalized.get("description", ""),
        default="A left-to-right methodology overview diagram.",
    )
    if "svg_content" not in normalized:
        record["applied"] = True
        record["actions"].append("mapped_svg_content")
    normalized["svg_content"] = svg_content
    return normalized, record


def _normalize_codex_method_figure_output_payload(payload: dict[str, Any]) -> dict[str, Any]:
    normalized, _record = _normalize_codex_method_figure_output_payload_with_record(
        payload
    )
    return normalized


def _validate_codex_method_figure_output_payload(payload: dict[str, Any]) -> str:
    if not isinstance(payload, dict) or not payload:
        return "codex_method_figure_output_missing"
    schema_payload = load_json_schema(CODEX_METHOD_FIGURE_SCHEMA_PATH)
    try:
        validate(instance=payload, schema=schema_payload)
    except ValidationError as exc:
        return f"codex_method_figure_schema_invalid: {exc.message or exc}"
    return ""


def _validate_codex_method_figure_acceptance_payload(payload: dict[str, Any]) -> str:
    validation_error = _validate_codex_method_figure_output_payload(payload)
    if validation_error:
        return validation_error
    if _as_text(payload.get("figure_id", "")) != "main_method_overview":
        return "codex_method_figure_id_mismatch"
    svg_validation_error = _validate_codex_method_svg_content(
        _as_text(payload.get("svg_content", ""))
    )
    if svg_validation_error:
        return svg_validation_error
    return ""


def _build_codex_method_figure_repair_prompt(
    *,
    original_prompt: str,
    validation_error: str,
    raw_response_excerpt: str,
) -> str:
    return (
        f"{original_prompt}\n\n"
        "The previous response failed local validation and was not accepted.\n"
        f"Validation error: {_compact_prompt_text(validation_error, max_chars=500)}\n"
        "Return a corrected single raw JSON object using the exact schema_version "
        f"`{CODEX_METHOD_FIGURE_OUTPUT_SCHEMA_VERSION}`, figure_id "
        "`main_method_overview`, title, alt_text, visual_summary, and a complete "
        "standalone landscape SVG in svg_content. Do not include markdown.\n"
        "Previous response excerpt:\n"
        f"{_compact_prompt_text(raw_response_excerpt, max_chars=1500)}"
    )


def _invoke_method_figure_llm_relay(
    *,
    prompt_text: str,
    output_path: Path,
    parsed_output_path: Path,
) -> dict[str, Any]:
    model_name = str(PaperConfig.MULTIMODAL_CODEX_MODEL or "").strip()
    result: dict[str, Any] = {
        "schema_version": "paper_stage_v2_method_figure_llm_result_v1",
        "execution_backend": "direct_llm_chat",
        "model": model_name,
        "schema_valid": False,
        "validation_error": "",
        "final_output_present": False,
        "execution_status": "pending",
        "output_path": str(output_path),
        "parsed_output_path": str(parsed_output_path),
    }
    if bool(PaperConfig.MULTIMODAL_CODEX_DRY_RUN):
        result["execution_status"] = "dry_run"
        result["validation_error"] = "codex_method_figure_dry_run"
        return result

    validation_attempts: list[dict[str, Any]] = []
    try:
        llm_provider = LLMProvider()
        target_config = llm_provider._resolve_target(model_name)
        result["resolved_model_config"] = {
            "provider": _as_text(target_config.get("provider", "")),
            "alias": _as_text(target_config.get("alias", "")),
            "model": _as_text(target_config.get("model", "")),
            "base_url": _as_text(target_config.get("base_url", "")),
            "url": _as_text(target_config.get("url", "")),
        }
        current_prompt = prompt_text
        output_payload: dict[str, Any] = {}
        validation_error = ""
        llm_text = ""
        for validation_attempt_index in range(1, METHOD_FIGURE_LLM_REPAIR_ATTEMPTS + 1):
            llm_text = _as_text(
                llm_provider.chat(
                    "Return only a single raw JSON object matching the requested schema. Do not use markdown.",
                    current_prompt,
                    temperature=0.0,
                    max_retries=4,
                    model=model_name,
                    timeout=int(PaperConfig.MULTIMODAL_CODEX_TIMEOUT_SECONDS),
                    error_mode="brief",
                    retry_notice="method_figure_llm_retry",
                    failure_notice="method_figure_llm_failed",
                )
            )
            raw_response_present = bool(llm_text.strip())
            parsed_payload = _extract_json_object_from_llm_text(llm_text)
            if not raw_response_present and not parsed_payload:
                output_payload = {}
                normalization_record = {
                    "applied": False,
                    "actions": [],
                    "original_schema_version": "",
                    "original_figure_id": "",
                    "conflicting_schema_version": False,
                    "conflicting_figure_id": False,
                    "normalized_missing_figure_id": False,
                }
                validation_error = "codex_method_figure_llm_empty_response"
            else:
                output_payload, normalization_record = (
                    _normalize_codex_method_figure_output_payload_with_record(
                        parsed_payload
                    )
                )
                validation_error = _validate_codex_method_figure_acceptance_payload(
                    output_payload
                )
            validation_attempts.append(
                {
                    "attempt_index": validation_attempt_index,
                    "raw_response_present": raw_response_present,
                    "parsed_object_present": bool(parsed_payload),
                    "normalized_object_present": bool(output_payload),
                    "schema_valid": not bool(validation_error),
                    "validation_error": validation_error,
                    "normalization": normalization_record,
                }
            )
            if not validation_error:
                break
            repair_allowed = (
                raw_response_present
                and validation_error != "codex_method_figure_id_mismatch"
                and not bool(normalization_record.get("conflicting_schema_version", False))
                and not bool(normalization_record.get("conflicting_figure_id", False))
            )
            if (
                repair_allowed
                and validation_attempt_index < METHOD_FIGURE_LLM_REPAIR_ATTEMPTS
            ):
                current_prompt = _build_codex_method_figure_repair_prompt(
                    original_prompt=prompt_text,
                    validation_error=validation_error,
                    raw_response_excerpt=llm_text.strip()[:1000],
                )
            else:
                break
    except Exception as exc:
        result["execution_status"] = "failed"
        result["validation_error"] = f"codex_method_figure_llm_exception: {exc}"
        if validation_attempts:
            result["validation_attempts"] = validation_attempts
        return result

    result["raw_response_present"] = bool(str(llm_text or "").strip())
    result["validation_attempts"] = validation_attempts
    if validation_error:
        result["execution_status"] = (
            "failed"
            if validation_error == "codex_method_figure_llm_empty_response"
            else "schema_invalid"
        )
        result["validation_error"] = validation_error
        result["raw_response_excerpt"] = str(llm_text or "").strip()[:1000]
        return result

    output_path.parent.mkdir(parents=True, exist_ok=True)
    parsed_output_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(output_path, output_payload, ensure_ascii=False, indent=2)
    atomic_write_json(parsed_output_path, output_payload, ensure_ascii=False, indent=2)
    result["schema_valid"] = True
    result["final_output_present"] = True
    result["execution_status"] = "completed"
    return result


def _method_figure_image_result_is_async(response_result: dict[str, Any]) -> bool:
    validation_error = _as_text(response_result.get("validation_error", ""))
    return validation_error.startswith(
        (
            "method_figure_image_response_async_",
            "method_figure_image_async_poll_",
            "method_figure_image_async_timeout",
        )
    )


def _managed_image_existing_asset_state(
    paths: dict[str, Path],
) -> dict[str, Any]:
    status_path = Path(paths["codex_method_figure_status_path"])
    prior_status = _read_json(status_path)
    png_path = Path(paths["main_method_figure_png_path"])
    selected_snapshot = _as_dict(
        _as_dict(prior_status.get("candidate_selection", {})).get(
            "snapshot",
            {},
        )
    )
    selected_png = _as_dict(selected_snapshot.get("png", {}))
    expected_sha256 = _as_text(
        selected_png.get(
            "sha256",
            _as_dict(
                _as_dict(prior_status.get("vlm_review", {})).get(
                    "review_cache",
                    {},
                )
            ).get("asset_sha256", ""),
        )
    )
    return {
        "status_path": status_path,
        "prior_status": prior_status,
        "png_path": png_path,
        "asset_generation_backend": _as_text(
            prior_status.get("asset_generation_backend", "")
        ),
        "expected_sha256": expected_sha256,
        "current_sha256": _file_sha256(png_path),
    }


def _managed_image_existing_asset_prompt_compatible(
    *,
    paper_figure_data_payload: dict[str, Any],
    spec: dict[str, Any],
    prior_status: dict[str, Any],
    asset_sha256: str,
) -> bool:
    if not _as_text(asset_sha256):
        return False
    prior_compatibility_sha256 = _as_text(
        _as_dict(
            _as_dict(prior_status.get("vlm_review", {})).get(
                "review_cache",
                {},
            )
        ).get("asset_compatibility_sha256", "")
    )
    if not prior_compatibility_sha256:
        return False
    current_metadata = _method_figure_review_cache_metadata(
        paper_figure_data_payload=paper_figure_data_payload,
        spec=spec,
        asset_record={"png": {"sha256": _as_text(asset_sha256)}},
        configured_model=_method_figure_vlm_model(),
        client_model="",
    )
    return prior_compatibility_sha256 == _as_text(
        current_metadata.get("asset_compatibility_sha256", "")
    )


def _method_figure_image_failure_should_stop_size_retry(
    execution_result: dict[str, Any],
) -> bool:
    if _as_text(
        _as_dict(execution_result.get("operation_transition", {})).get(
            "transition",
            "",
        )
    ) == "async_to_sync":
        return True
    if _method_figure_image_result_is_async(execution_result):
        return True
    if _method_figure_image_request_error_is_safe_to_retry(execution_result):
        return True
    execution_status = _as_text(execution_result.get("execution_status", ""))
    validation_error = _as_text(execution_result.get("validation_error", ""))
    if validation_error.startswith("method_figure_image_async_task_failed:"):
        return True
    if validation_error.startswith("method_figure_image_async_poll_"):
        return True
    return execution_status in {"failed", "request_error"} and any(
        token in validation_error.lower()
        for token in (
            "connection",
            "exception:",
            "proxy",
            "remote end closed",
            "ssl",
            "timeout",
        )
    )


def _image_backend_failure_is_transient(
    execution_result: dict[str, Any],
) -> bool:
    if bool(execution_result.get("vip_failover_attempted", False)):
        return False
    validation_error = _as_text(execution_result.get("validation_error", ""))
    execution_status = _as_text(execution_result.get("execution_status", ""))
    if (
        validation_error == "method_figure_image_async_task_failed:failed"
        and _method_figure_image_service_task_id(execution_result)
    ):
        return True
    normalized = (validation_error + " " + execution_status).lower()
    transient_fragments = (
        "excessive_system_load",
        "excessive system load",
        "system_load",
        "overload",
        "server_overloaded",
        "temporarily_unavailable",
        "temporary_unavailable",
        "service_unavailable",
        "rate_limit",
        "rate limited",
        "timeout",
        "timed_out",
        "timed out",
        "request_error",
        "http_error:429",
        "http_error:500",
        "http_error:502",
        "http_error:503",
        "http_error:504",
        "http_error:524",
        "async_poll_request_error",
        "async_poll_http_error",
        "async_timeout",
        "generate_image_failed",
    )
    if any(fragment in normalized for fragment in transient_fragments):
        return True
    return execution_status in {"http_error", "request_error", "json_error"}


def _image_backend_failure_is_excessive_system_load(
    execution_result: dict[str, Any],
) -> bool:
    validation_error = _as_text(execution_result.get("validation_error", ""))
    execution_status = _as_text(execution_result.get("execution_status", ""))
    normalized = (validation_error + " " + execution_status).lower()
    return (
        "excessive_system_load" in normalized
        or "excessive system load" in normalized
    )


def _method_figure_image_vip_failover_model(primary_model_name: str) -> str:
    if _as_text(primary_model_name).strip().lower() != "gpt-image-2":
        return ""
    registry = getattr(Config, "MODEL_CONFIGS", {})
    if not isinstance(registry, dict):
        return ""
    vip_model_name = METHOD_FIGURE_IMAGE_VIP_FAILOVER_MODEL
    registry_entry = dict(
        registry.get(vip_model_name.lower(), {})
        or registry.get(vip_model_name, {})
    )
    if not registry_entry:
        return ""
    try:
        resolved = Config.resolve_model_config(vip_model_name)
    except Exception:
        return ""
    if not _as_text(resolved.get("api_key", "")):
        return ""
    if not _as_text(resolved.get("base_url", "")):
        return ""
    return vip_model_name


def _method_figure_image_failure_allows_local_redraw(
    *,
    paper_figure_data_payload: dict[str, Any],
    execution_result: dict[str, Any],
) -> bool:
    if not _managed_image_local_fallback_enabled():
        return False
    codex_main = _as_dict(paper_figure_data_payload.get("codex_managed_main_figure", {}))
    feedback = _as_dict(codex_main.get("review_feedback", {}))
    has_feedback = bool(
        _as_list(feedback.get("problems", []))
        or _as_list(feedback.get("revision_actions", []))
    )
    if not has_feedback:
        return False
    validation_error = _as_text(execution_result.get("validation_error", ""))
    execution_status = _as_text(execution_result.get("execution_status", ""))
    if validation_error.startswith(
        (
            "method_figure_image_http_error:",
            "method_figure_image_request_error:",
            "method_figure_image_json_decode_failed:",
            "method_figure_image_async_poll_",
            "method_figure_image_async_timeout",
            "method_figure_image_response_missing_data",
            "method_figure_image_response_invalid_data",
            "method_figure_image_response_missing_image",
            "method_figure_image_download_failed:",
            "method_figure_image_base64_decode_failed:",
        )
    ):
        return True
    if validation_error in {
        "method_figure_image_layout_aspect_ratio_invalid",
        "method_figure_image_png_too_small",
        "method_figure_image_png_missing",
        "method_figure_image_png_empty",
    }:
        return True
    return execution_status in {"http_error", "request_error", "json_error", "failed"}


def _finalize_codex_method_figure_svg_attempt(
    *,
    paths: dict[str, Path],
    project_dir: Path,
    attempt_payload: dict[str, Any],
) -> dict[str, Any]:
    output_payload = _read_json(Path(paths["codex_method_figure_output_path"]))
    if (
        _as_text(output_payload.get("schema_version", ""))
        != CODEX_METHOD_FIGURE_OUTPUT_SCHEMA_VERSION
    ):
        attempt_payload["reason"] = "codex_method_figure_schema_mismatch"
        atomic_write_json(
            paths["codex_method_figure_status_path"],
            attempt_payload,
            ensure_ascii=False,
            indent=2,
        )
        return attempt_payload
    if _as_text(output_payload.get("figure_id", "")) != "main_method_overview":
        attempt_payload["reason"] = "codex_method_figure_id_mismatch"
        atomic_write_json(
            paths["codex_method_figure_status_path"],
            attempt_payload,
            ensure_ascii=False,
            indent=2,
        )
        return attempt_payload

    svg_content = _as_text(output_payload.get("svg_content", ""))
    svg_validation_error = _validate_codex_method_svg_content(svg_content)
    if svg_validation_error:
        attempt_payload["reason"] = svg_validation_error
        atomic_write_json(
            paths["codex_method_figure_status_path"],
            attempt_payload,
            ensure_ascii=False,
            indent=2,
        )
        return attempt_payload

    atomic_write_text(paths["main_method_figure_svg_path"], svg_content, encoding="utf-8")
    if not _HAS_CAIROSVG:
        attempt_payload["reason"] = "codex_method_figure_png_conversion_unavailable"
        attempt_payload["svg_path"] = _relative_to(
            project_dir,
            paths["main_method_figure_svg_path"],
        )
        atomic_write_json(
            paths["codex_method_figure_status_path"],
            attempt_payload,
            ensure_ascii=False,
            indent=2,
        )
        return attempt_payload
    try:
        cairosvg.svg2png(
            bytestring=svg_content.encode("utf-8"),
            write_to=str(paths["main_method_figure_png_path"]),
        )
    except Exception as exc:
        attempt_payload["reason"] = f"codex_method_figure_png_conversion_failed: {exc}"
        atomic_write_json(
            paths["codex_method_figure_status_path"],
            attempt_payload,
            ensure_ascii=False,
            indent=2,
        )
        return attempt_payload

    attempt_payload.update(
        {
            "success": True,
            "reason": "codex_method_figure_generated",
            "svg_path": _relative_to(project_dir, paths["main_method_figure_svg_path"]),
            "png_path": _relative_to(project_dir, paths["main_method_figure_png_path"]),
            "output_payload": output_payload,
        }
    )
    atomic_write_json(
        paths["codex_method_figure_status_path"],
        attempt_payload,
        ensure_ascii=False,
        indent=2,
    )
    return attempt_payload


def _invoke_codex_method_figure(
    *,
    paths: dict[str, Path],
    paper_figure_data_payload: dict[str, Any],
    allow_local_redraw_on_image_failure: bool = True,
) -> dict[str, Any]:
    project_dir = Path(paths["project_dir"])
    image_model = _as_text(
        getattr(PaperConfig, "MULTIMODAL_METHOD_FIGURE_IMAGE_MODEL", "")
    )
    use_image_backend = bool(image_model)
    local_fallback_allowed = bool(
        allow_local_redraw_on_image_failure
        and _managed_image_local_fallback_enabled()
    )
    existing_asset_state = (
        _managed_image_existing_asset_state(paths) if use_image_backend else {}
    )
    existing_png_path = Path(
        existing_asset_state.get(
            "png_path",
            paths["main_method_figure_png_path"],
        )
    )
    existing_backend = _as_text(
        existing_asset_state.get("asset_generation_backend", "")
    )
    expected_existing_sha256 = _as_text(
        existing_asset_state.get("expected_sha256", "")
    )
    current_existing_sha256 = _as_text(
        existing_asset_state.get("current_sha256", "")
    )
    current_main_spec = _as_dict(
        paper_figure_data_payload.get("codex_managed_main_figure", {})
    )
    existing_prompt_contract_compatible = (
        _managed_image_existing_asset_prompt_compatible(
            paper_figure_data_payload=paper_figure_data_payload,
            spec=current_main_spec,
            prior_status=_as_dict(existing_asset_state.get("prior_status", {})),
            asset_sha256=current_existing_sha256,
        )
    )
    existing_validation_error = ""
    existing_image_metadata: dict[str, Any] = {}
    if use_image_backend and existing_backend in METHOD_FIGURE_PNG_ONLY_BACKENDS:
        existing_validation_error, existing_image_metadata = (
            _validate_method_figure_png_asset(existing_png_path)
        )
    discarded_disabled_local_fallback_asset = bool(
        use_image_backend
        and not _managed_image_local_fallback_enabled()
        and existing_backend
        and existing_backend not in METHOD_FIGURE_PNG_ONLY_BACKENDS
        and expected_existing_sha256
        and current_existing_sha256 == expected_existing_sha256
    )
    if discarded_disabled_local_fallback_asset:
        existing_png_path.unlink(missing_ok=True)
        existing_png_path.with_suffix(".pdf").unlink(missing_ok=True)
        current_existing_sha256 = ""
    existing_api_candidate_available = bool(
        use_image_backend
        and existing_backend in METHOD_FIGURE_PNG_ONLY_BACKENDS
        and not existing_validation_error
        and existing_png_path.is_file()
        and expected_existing_sha256
        and current_existing_sha256 == expected_existing_sha256
        and existing_prompt_contract_compatible
    )
    prompt_text = (
        _build_method_figure_image_prompt(
            paper_figure_data_payload=paper_figure_data_payload,
        )
        if use_image_backend
        else _build_codex_method_figure_prompt(
            project_dir=project_dir,
            paper_figure_data_payload=paper_figure_data_payload,
        )
    )
    atomic_write_text(paths["codex_method_figure_prompt_path"], prompt_text, encoding="utf-8")

    attempt_payload = {
        "schema_version": "paper_stage_v2_codex_method_figure_attempt_v1",
        "success": False,
        "reason": "",
        "asset_generation_backend": (
            "direct_image_generation" if use_image_backend else "direct_llm_chat"
        ),
        "local_fallback_allowed": local_fallback_allowed,
        "discarded_disabled_local_fallback_asset": (
            discarded_disabled_local_fallback_asset
        ),
        "svg_path": "",
        "png_path": "",
        "prompt_path": str(paths["codex_method_figure_prompt_path"]),
        "output_path": str(paths["codex_method_figure_output_path"]),
        "asset_entry_state": {
            "png_exists": bool(existing_png_path.is_file()),
            "png_path": str(existing_png_path),
            "prior_status_success": bool(
                _as_dict(existing_asset_state.get("prior_status", {})).get(
                    "success",
                    False,
                )
            ),
            "asset_generation_backend": existing_backend,
            "expected_sha256": expected_existing_sha256,
            "current_sha256": current_existing_sha256,
            "generation_prompt_compatible": (
                existing_prompt_contract_compatible
            ),
            "api_candidate_available": existing_api_candidate_available,
        },
    }
    cleanup_errors: list[dict[str, str]] = []
    using_image_result = use_image_backend
    if use_image_backend:
        cleanup_errors.extend(
            _remove_method_figure_asset_keys(paths, ("main_method_figure_svg_path",))
        )
        execution_result = _invoke_method_figure_image_with_size_candidates(
            prompt_text=prompt_text,
            output_path=Path(paths["main_method_figure_png_path"]),
            response_output_path=Path(paths["render_dir"])
            / "codex_method_figure_image_response.json",
            paths=paths,
        )
    else:
        execution_result = _invoke_method_figure_llm_relay(
            prompt_text=prompt_text,
            output_path=Path(paths["codex_method_figure_output_path"]),
            parsed_output_path=Path(paths["render_dir"]) / "codex_method_figure_parsed_output.json",
        )
    attempt_payload["runner_result"] = execution_result
    if (
        use_image_backend
        and _method_figure_image_result_is_async(execution_result)
        and local_fallback_allowed
    ):
        attempt_payload["image_runner_result"] = dict(execution_result)
        attempt_payload["asset_generation_backend"] = "local_structured_svg_fallback"
        return _finalize_local_method_figure_svg_attempt(
            paths=paths,
            project_dir=project_dir,
            paper_figure_data_payload=paper_figure_data_payload,
            attempt_payload=attempt_payload,
            reason=_as_text(
                execution_result.get(
                    "validation_error",
                    execution_result.get(
                        "execution_status",
                        "method_figure_image_async_unresolved",
                    ),
                ),
                default="method_figure_image_async_unresolved",
            ),
        )

    if not bool(execution_result.get("schema_valid", False)):
        backend_failure_reason = _as_text(
            execution_result.get(
                "validation_error",
                execution_result.get(
                    "execution_status",
                    "codex_method_figure_failed",
                ),
            ),
            default="codex_method_figure_failed",
        )
        if existing_api_candidate_available:
            preserved_output_payload = _read_json(
                Path(paths["codex_method_figure_output_path"])
            )
            if not preserved_output_payload:
                preserved_output_payload = _method_figure_image_output_payload(
                    paper_figure_data_payload=paper_figure_data_payload,
                    execution_result={"image_metadata": existing_image_metadata},
                )
            preserved_output_payload["image_metadata"] = existing_image_metadata
            attempt_payload.update(
                {
                    "success": True,
                    "reason": (
                        "method_figure_backend_failure_preserved_existing_api_candidate"
                    ),
                    "asset_generation_backend": existing_backend,
                    "svg_path": "",
                    "png_path": _relative_to(project_dir, existing_png_path),
                    "output_payload": preserved_output_payload,
                    "runner_result": {
                        "schema_version": (
                            "paper_stage_v2_preserved_managed_image_result_v1"
                        ),
                        "execution_backend": "preserved_existing_api_candidate",
                        "schema_valid": True,
                        "execution_status": "preserved_after_backend_failure",
                        "final_output_present": True,
                        "attempts": [],
                        "image_metadata": existing_image_metadata,
                    },
                    "image_runner_result": dict(execution_result),
                    "preserved_existing_candidate_on_backend_failure": True,
                    "backend_failure_reason": backend_failure_reason,
                }
            )
            atomic_write_json(
                paths["codex_method_figure_output_path"],
                preserved_output_payload,
                ensure_ascii=False,
                indent=2,
            )
            atomic_write_json(
                paths["codex_method_figure_status_path"],
                attempt_payload,
                ensure_ascii=False,
                indent=2,
            )
            return attempt_payload
        if (
            local_fallback_allowed
            and use_image_backend
            and _method_figure_image_failure_allows_local_redraw(
                paper_figure_data_payload=paper_figure_data_payload,
                execution_result=execution_result,
            )
        ):
            attempt_payload["image_runner_result"] = dict(execution_result)
            return _finalize_local_method_figure_svg_attempt(
                paths=paths,
                project_dir=project_dir,
                paper_figure_data_payload=paper_figure_data_payload,
                attempt_payload=attempt_payload,
                reason=_as_text(
                    execution_result.get(
                        "validation_error",
                        execution_result.get("execution_status", "codex_method_figure_failed"),
                    ),
                    default="codex_method_figure_failed",
                ),
            )
        attempt_payload["reason"] = backend_failure_reason
        if use_image_backend and _as_dict(execution_result.get("image_metadata", {})):
            attempt_payload["output_payload"] = _method_figure_image_output_payload(
                paper_figure_data_payload=paper_figure_data_payload,
                execution_result=execution_result,
            )
        if cleanup_errors:
            attempt_payload["cleanup_errors"] = cleanup_errors
        atomic_write_json(paths["codex_method_figure_status_path"], attempt_payload, ensure_ascii=False, indent=2)
        return attempt_payload

    if using_image_result:
        output_payload = _method_figure_image_output_payload(
            paper_figure_data_payload=paper_figure_data_payload,
            execution_result=execution_result,
        )
        atomic_write_json(
            paths["codex_method_figure_output_path"],
            output_payload,
            ensure_ascii=False,
            indent=2,
        )
        validation_error, image_metadata = _validate_method_figure_png_asset(
            Path(paths["main_method_figure_png_path"])
        )
        if validation_error:
            attempt_payload["reason"] = validation_error
            attempt_payload["output_payload"] = output_payload
            if cleanup_errors:
                attempt_payload["cleanup_errors"] = cleanup_errors
            atomic_write_json(paths["codex_method_figure_status_path"], attempt_payload, ensure_ascii=False, indent=2)
            return attempt_payload
        output_payload["image_metadata"] = image_metadata
        atomic_write_json(
            paths["codex_method_figure_output_path"],
            output_payload,
            ensure_ascii=False,
            indent=2,
        )
        attempt_payload.update(
            {
                "success": True,
                "reason": "method_figure_image_generated",
                "svg_path": "",
                "png_path": _relative_to(project_dir, paths["main_method_figure_png_path"]),
                "output_payload": output_payload,
            }
        )
        if cleanup_errors:
            attempt_payload["cleanup_errors"] = cleanup_errors
        atomic_write_json(paths["codex_method_figure_status_path"], attempt_payload, ensure_ascii=False, indent=2)
        return attempt_payload

    return _finalize_codex_method_figure_svg_attempt(
        paths=paths,
        project_dir=project_dir,
        attempt_payload=attempt_payload,
    )


def _invoke_local_method_figure_redraw(
    *,
    paths: dict[str, Path],
    paper_figure_data_payload: dict[str, Any],
    reason: str,
) -> dict[str, Any]:
    project_dir = Path(paths["project_dir"])
    prompt_text = _build_method_figure_image_prompt(
        paper_figure_data_payload=paper_figure_data_payload,
    )
    atomic_write_text(paths["codex_method_figure_prompt_path"], prompt_text, encoding="utf-8")
    attempt_payload = {
        "schema_version": "paper_stage_v2_codex_method_figure_attempt_v1",
        "success": False,
        "reason": "",
        "asset_generation_backend": "local_structured_svg_fallback",
        "svg_path": "",
        "png_path": "",
        "prompt_path": str(paths["codex_method_figure_prompt_path"]),
        "output_path": str(paths["codex_method_figure_output_path"]),
        "local_redraw_trigger": reason,
    }
    return _finalize_local_method_figure_svg_attempt(
        paths=paths,
        project_dir=project_dir,
        paper_figure_data_payload=paper_figure_data_payload,
        attempt_payload=attempt_payload,
        reason=reason,
    )


def _invoke_method_figure_image_edit_retry(
    *,
    paths: dict[str, Path],
    paper_figure_data_payload: dict[str, Any],
    source_image_path: Path,
    source_asset_record: dict[str, Any],
    reason: str,
) -> dict[str, Any]:
    project_dir = Path(paths["project_dir"])
    prompt_text = _build_method_figure_image_edit_prompt(
        paper_figure_data_payload=paper_figure_data_payload,
        source_image_record=source_asset_record,
    )
    review_feedback = _as_dict(
        _as_dict(paper_figure_data_payload.get("codex_managed_main_figure", {})).get(
            "review_feedback",
            {},
        )
    )
    surgical_flow_repair = _method_figure_feedback_prefers_surgical_image_edit(
        review_feedback
    )
    local_fallback_allowed = _managed_image_local_fallback_enabled()
    atomic_write_text(paths["codex_method_figure_prompt_path"], prompt_text, encoding="utf-8")
    attempt_payload = {
        "schema_version": "paper_stage_v2_codex_method_figure_attempt_v1",
        "success": False,
        "reason": "",
        "asset_generation_backend": "direct_image_edit_retry",
        "svg_path": "",
        "png_path": "",
        "prompt_path": str(paths["codex_method_figure_prompt_path"]),
        "output_path": str(paths["codex_method_figure_output_path"]),
        "image_edit_trigger": reason,
        "image_edit_source_path": str(source_image_path),
        "image_edit_source_asset_record": source_asset_record,
        "content_preservation_required": True,
        "surgical_flow_repair": surgical_flow_repair,
        "local_fallback_allowed": local_fallback_allowed,
    }
    if not Path(source_image_path).exists() or not Path(source_image_path).is_file():
        attempt_payload["reason"] = "method_figure_image_edit_source_missing"
        atomic_write_json(
            paths["codex_method_figure_status_path"],
            attempt_payload,
            ensure_ascii=False,
            indent=2,
        )
        return attempt_payload

    cleanup_errors = _remove_method_figure_asset_keys(
        paths,
        ("main_method_figure_svg_path",),
    )
    execution_result = _invoke_method_figure_image_edit_with_field_candidates(
        prompt_text=prompt_text,
        input_image_path=Path(source_image_path),
        output_path=Path(paths["main_method_figure_png_path"]),
        response_output_path=Path(paths["render_dir"])
        / "codex_method_figure_image_edit_response.json",
        paths=paths,
    )
    attempt_payload["runner_result"] = execution_result
    if not bool(execution_result.get("schema_valid", False)):
        if (
            local_fallback_allowed
            and not surgical_flow_repair
            and _method_figure_image_failure_allows_local_redraw(
                paper_figure_data_payload=paper_figure_data_payload,
                execution_result=execution_result,
            )
        ):
            local_result = _invoke_local_method_figure_redraw(
                paths=paths,
                paper_figure_data_payload=paper_figure_data_payload,
                reason="method_figure_image_edit_failure_fallback",
            )
            local_result = dict(local_result)
            local_result["image_edit_fallback_used"] = True
            local_result["image_edit_runner_result"] = execution_result
            return local_result
        attempt_payload["reason"] = _as_text(
            execution_result.get(
                "validation_error",
                execution_result.get("execution_status", "method_figure_image_edit_failed"),
            ),
            default="method_figure_image_edit_failed",
        )
        attempt_payload["preserved_source_candidate_on_edit_failure"] = True
        if _as_dict(execution_result.get("image_metadata", {})):
            attempt_payload["output_payload"] = _method_figure_image_output_payload(
                paper_figure_data_payload=paper_figure_data_payload,
                execution_result=execution_result,
            )
        if cleanup_errors:
            attempt_payload["cleanup_errors"] = cleanup_errors
        atomic_write_json(
            paths["codex_method_figure_status_path"],
            attempt_payload,
            ensure_ascii=False,
            indent=2,
        )
        return attempt_payload

    output_payload = _method_figure_image_output_payload(
        paper_figure_data_payload=paper_figure_data_payload,
        execution_result=execution_result,
    )
    output_payload["visual_summary"] = (
        "A content-preserving edited methodology schematic generated from the "
        "previous VLM-blocked image attempt and constrained by reviewer feedback."
    )
    atomic_write_json(
        paths["codex_method_figure_output_path"],
        output_payload,
        ensure_ascii=False,
        indent=2,
    )
    validation_error, image_metadata = _validate_method_figure_png_asset(
        Path(paths["main_method_figure_png_path"])
    )
    if validation_error:
        attempt_payload["reason"] = validation_error
        attempt_payload["output_payload"] = output_payload
        if cleanup_errors:
            attempt_payload["cleanup_errors"] = cleanup_errors
        atomic_write_json(
            paths["codex_method_figure_status_path"],
            attempt_payload,
            ensure_ascii=False,
            indent=2,
        )
        return attempt_payload
    output_payload["image_metadata"] = image_metadata
    atomic_write_json(
        paths["codex_method_figure_output_path"],
        output_payload,
        ensure_ascii=False,
        indent=2,
    )
    attempt_payload.update(
        {
            "success": True,
            "reason": "method_figure_image_edit_generated",
            "svg_path": "",
            "png_path": _relative_to(project_dir, paths["main_method_figure_png_path"]),
            "output_payload": output_payload,
        }
    )
    if cleanup_errors:
        attempt_payload["cleanup_errors"] = cleanup_errors
    atomic_write_json(
        paths["codex_method_figure_status_path"],
        attempt_payload,
        ensure_ascii=False,
        indent=2,
    )
    return attempt_payload


def _apply_codex_method_figure_result(
    paper_figure_data_payload: dict[str, Any],
    codex_result: dict[str, Any],
) -> dict[str, Any]:
    payload = dict(paper_figure_data_payload)
    codex_main = _as_dict(payload.get("codex_managed_main_figure", {}))
    codex_main["generation_status"] = (
        "generated" if bool(codex_result.get("success", False)) else "blocked"
    )
    codex_main["generation_reason"] = _as_text(codex_result.get("reason", ""))
    codex_main["asset_generation_backend"] = _as_text(
        codex_result.get("asset_generation_backend", "")
    )
    codex_main["asset_paths"] = {
        "svg_path": _as_text(codex_result.get("svg_path", "")),
        "png_path": _as_text(codex_result.get("png_path", "")),
    }
    if isinstance(codex_result.get("output_payload", {}), dict):
        output_payload = _as_dict(codex_result.get("output_payload", {}))
        codex_main["title"] = _as_text(output_payload.get("title", "Method Overview"))
        codex_main["alt_text"] = _as_text(output_payload.get("alt_text", ""))
        codex_main["visual_summary"] = _as_text(output_payload.get("visual_summary", ""))
    payload["codex_managed_main_figure"] = codex_main
    payload = _apply_codex_managed_image_figure_result(
        payload,
        spec=codex_main,
        codex_result={
            **codex_result,
            "figure_id": "main_method_overview",
        },
    )
    return payload


def _apply_codex_managed_image_figure_result(
    paper_figure_data_payload: dict[str, Any],
    *,
    spec: dict[str, Any],
    codex_result: dict[str, Any],
) -> dict[str, Any]:
    payload = dict(paper_figure_data_payload)
    figure_id = _as_text(
        codex_result.get("figure_id", ""),
        default=_as_text(spec.get("figure_id", "")),
    )
    if not figure_id:
        return payload
    updated_spec = dict(spec)
    updated_spec["figure_id"] = figure_id
    updated_spec["generation_status"] = (
        "generated" if bool(codex_result.get("success", False)) else "blocked"
    )
    updated_spec["generation_reason"] = _as_text(codex_result.get("reason", ""))
    updated_spec["asset_generation_backend"] = _as_text(
        codex_result.get("asset_generation_backend", "")
    )
    updated_spec["asset_paths"] = {
        key: _as_text(codex_result.get(key, ""))
        for key in ("svg_path", "png_path")
        if _as_text(codex_result.get(key, ""))
    }
    if isinstance(codex_result.get("output_payload", {}), dict):
        output_payload = _as_dict(codex_result.get("output_payload", {}))
        updated_spec["title"] = _as_text(
            output_payload.get("title", ""),
            default=_as_text(updated_spec.get("title", "")),
        )
        updated_spec["alt_text"] = _as_text(output_payload.get("alt_text", ""))
        updated_spec["visual_summary"] = _as_text(
            output_payload.get("visual_summary", ""),
            default=_as_text(updated_spec.get("visual_summary", "")),
        )

    raw_specs = _as_list(payload.get("codex_managed_image_figures", []))
    specs: list[dict[str, Any]] = []
    replaced = False
    for raw_spec in raw_specs:
        if not isinstance(raw_spec, dict):
            continue
        if _as_text(raw_spec.get("figure_id", "")) == figure_id:
            specs.append(updated_spec)
            replaced = True
        else:
            specs.append(dict(raw_spec))
    if not replaced:
        specs.append(updated_spec)
    payload["codex_managed_image_figures"] = specs
    if figure_id == "main_method_overview":
        payload["codex_managed_main_figure"] = updated_spec
    return payload


def _figure_review_status_by_id(figure_review_payload: dict[str, Any]) -> dict[str, str]:
    review_rows = _as_list(figure_review_payload.get("figure_reviews", []))
    return {
        _as_text(row.get("figure_id", "")): _as_text(row.get("review_status", ""))
        for row in review_rows
        if isinstance(row, dict) and _as_text(row.get("figure_id", ""))
    }


def _figure_review_row(
    figure_review_payload: dict[str, Any],
    *,
    figure_id: str,
) -> dict[str, Any]:
    for row in _as_list(figure_review_payload.get("figure_reviews", [])):
        if isinstance(row, dict) and _as_text(row.get("figure_id", "")) == figure_id:
            return row
    return {}


def _file_sha256(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except Exception:
        return ""


def _method_figure_asset_record(paths: dict[str, Path]) -> dict[str, Any]:
    records: dict[str, Any] = {}
    for asset_key, path_key in (
        ("png", "main_method_figure_png_path"),
        ("svg", "main_method_figure_svg_path"),
    ):
        asset_path = Path(paths[path_key])
        if not asset_path.exists() or not asset_path.is_file():
            continue
        records[asset_key] = {
            "path": str(asset_path),
            "sha256": _file_sha256(asset_path),
            "bytes": int(asset_path.stat().st_size),
        }
    return records


def _snapshot_method_figure_attempt_assets(
    *,
    paths: dict[str, Path],
    attempt_index: int,
    asset_generation_backend: str,
) -> dict[str, Any]:
    project_dir = Path(paths["project_dir"])
    snapshot_dir = Path(paths["render_dir"]) / "method_figure_attempts"
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    backend_slug = re.sub(
        r"[^A-Za-z0-9_]+",
        "_",
        _as_text(asset_generation_backend, default="asset"),
    ).strip("_") or "asset"
    records: dict[str, Any] = {
        "snapshot_dir": _relative_to(project_dir, snapshot_dir),
        "attempt_index": int(attempt_index),
        "asset_generation_backend": backend_slug,
    }
    for asset_key, path_key, suffix in (
        ("png", "main_method_figure_png_path", ".png"),
        ("svg", "main_method_figure_svg_path", ".svg"),
    ):
        source_path = Path(paths[path_key])
        if not source_path.exists() or not source_path.is_file():
            continue
        snapshot_path = snapshot_dir / (
            f"attempt_{attempt_index:02d}_{backend_slug}{suffix}"
        )
        try:
            shutil.copy2(source_path, snapshot_path)
        except Exception as exc:
            records.setdefault("errors", []).append(
                {
                    "asset_key": asset_key,
                    "source_path": str(source_path),
                    "snapshot_path": str(snapshot_path),
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )
            continue
        records[asset_key] = {
            "path": _relative_to(project_dir, snapshot_path),
            "absolute_path": str(snapshot_path),
            "source_path": str(source_path),
            "sha256": _file_sha256(snapshot_path),
            "bytes": int(snapshot_path.stat().st_size),
        }
    return records


def _reset_method_figure_attempt_snapshot_dir(paths: dict[str, Path]) -> Path:
    project_dir = Path(paths["project_dir"]).resolve()
    render_dir = Path(paths["render_dir"]).resolve()
    snapshot_dir = render_dir / "method_figure_attempts"
    resolved_snapshot_dir = snapshot_dir.resolve()
    if (
        resolved_snapshot_dir.name != "method_figure_attempts"
        or project_dir not in (resolved_snapshot_dir, *resolved_snapshot_dir.parents)
        or render_dir not in (resolved_snapshot_dir, *resolved_snapshot_dir.parents)
    ):
        raise RuntimeError("method_figure_attempt_snapshot_dir_outside_render_dir")
    try:
        if snapshot_dir.exists():
            if snapshot_dir.is_dir():
                shutil.rmtree(snapshot_dir)
            else:
                snapshot_dir.unlink()
        snapshot_dir.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        raise RuntimeError(
            f"method_figure_attempt_snapshot_dir_reset_failed: {exc}"
        ) from exc
    return snapshot_dir


def _method_figure_vlm_model() -> str:
    return _as_text(
        getattr(PaperConfig, "MULTIMODAL_METHOD_FIGURE_REVIEWER_MODEL", "")
    )


def _method_figure_vlm_required() -> bool:
    return bool(getattr(PaperConfig, "MULTIMODAL_METHOD_FIGURE_REVIEWER_REQUIRED", False))


def _build_method_figure_vlm_review_prompt(
    *,
    paper_figure_data_payload: dict[str, Any],
    review_row: dict[str, Any],
    attempt_index: int,
    asset_record: dict[str, Any],
    spec: dict[str, Any] | None = None,
) -> str:
    figure_spec = (
        _as_dict(spec)
        if isinstance(spec, dict)
        else _as_dict(paper_figure_data_payload.get("codex_managed_main_figure", {}))
    )
    figure_id = _as_text(
        figure_spec.get("figure_id", ""),
        default="main_method_overview",
    )
    prompt_kind = _as_text(figure_spec.get("prompt_kind", ""), default=figure_id)
    brief_key = (
        "motivation_figure_brief"
        if prompt_kind == "prior_method_limitations"
        else "method_figure_brief"
    )
    raw_brief = _as_dict(figure_spec.get(brief_key, {}))
    brief = (
        _compact_motivation_figure_brief(raw_brief)
        if prompt_kind == "prior_method_limitations"
        else _compact_method_figure_brief(raw_brief)
    )
    review_feedback = _as_dict(figure_spec.get("review_feedback", {}))
    png_record = _as_dict(asset_record.get("png", {}))
    prior_limitations_rules = ""
    if prompt_kind == "prior_method_limitations":
        prior_limitations_rules = (
            "For prior_method_limitations specifically, fail closed if the image "
            "is not a 1:1 square suitable for the first-page right-column top "
            "placement, or if it looks like a landscape/full-width method figure. "
            "Fail closed if it contains a visible formal figure title, figure number, "
            "page header, or a caption block that duplicates or substitutes for the "
            "LaTeX caption, such as 'Limitations of Prior Methods'. A concise in-figure "
            "scientific conclusion callout is not automatically a title, headline, or "
            "caption when it is grounded in the Brief, integrated into the visual argument, "
            "and does not repeat figure metadata or the external caption. Do not fail a "
            "non-waivable check solely because such a callout exists. If a callout or other "
            "secondary explanatory text is too dense or marginal at placement scale while "
            "the essential visual argument remains readable, report secondary_label_marginal "
            "or placement_scale_readability_marginal instead of a hard intent/readability "
            "failure. The LaTeX caption and surrounding text provide figure-level context; "
            "the bitmap should be a compact but developed technical schematic. Require a pure "
            "white outer canvas and margins, but allow restrained light-neutral fills "
            "inside small scientific glyphs or grouping regions when they improve hierarchy. "
            "Fail closed on gradients, photographic backdrops, heavy shadows, glossy "
            "poster styling, non-white outer margins, or decorative frames. "
            "Judge the semantic argument before local cosmetics. The figure must show a "
            "task-grounded existing-method assumption or input, the scientific context or "
            "relation it misses, and the resulting failure mode or constraint. The proposed "
            "method architecture belongs in the separate methodology figure; block this "
            "motivation figure if it becomes a compressed proposed-method workflow. Fail closed if "
            "the Brief contains specific scientific content but the image reduces it to "
            "generic circles, a warning icon, an abstract node-link network, or generic "
            "labels that could fit any paper. Domain-specific motifs and technical labels "
            "are desirable when grounded in the hypothesis or claims; reject invented or "
            "scientifically incorrect details, not specificity itself. "
            "Require moderate information density, a clear visual hierarchy, balanced use "
            "of the square, legible technical labels, grounded connectors, and a visual "
            "argument that survives single-column reduction. Block mostly blank layouts, "
            "tiny prose, detached decorations, card-grid dashboards, misspellings, or "
            "unreadable mini-plots. Do not enforce a fixed number of nodes, labels, panels, "
            "or arrows; evaluate whether each visible element earns its place in the "
            "brief-grounded story.\n"
        )
    directed_flow_invariants = (
        {"must_show": [], "must_not_show": []}
        if prompt_kind == "prior_method_limitations"
        else _method_figure_directed_flow_invariants(
            brief=brief,
            review_feedback=review_feedback,
        )
    )
    review_context = {
        "attempt_index": attempt_index,
        "figure_id": figure_id,
        "prompt_kind": prompt_kind,
        "title": _as_text(figure_spec.get("title", "")),
        "caption_intent": _as_text(figure_spec.get("caption_intent", "")),
        "visual_summary": _as_text(figure_spec.get("visual_summary", "")),
        "claim_ids": [
            _as_text(item)
            for item in _as_list(figure_spec.get("claim_ids", []))
            if _as_text(item)
        ],
        "source_evidence_ids": [
            _as_text(item)
            for item in _as_list(figure_spec.get("source_evidence_ids", []))
            if _as_text(item)
        ],
        "deterministic_review_status": _as_text(review_row.get("review_status", "")),
        "deterministic_review_basis": [
            _as_text(item)
            for item in _as_list(review_row.get("review_basis", []))
            if _as_text(item)
        ],
        "asset_record": png_record,
        "asset_generation_backend": _as_text(
            figure_spec.get("asset_generation_backend", "")
        ),
        "content_preservation_required": (
            _as_text(figure_spec.get("asset_generation_backend", ""))
            == "direct_image_edit_retry"
        ),
        "review_checklist": (
            PRIOR_LIMITATIONS_REVIEW_CHECKLIST
            if prompt_kind == "prior_method_limitations"
            else METHOD_FIGURE_REVIEW_CHECKLIST
        ),
        "prior_limitations_specific_rules": prior_limitations_rules,
        "directed_flow_invariants": directed_flow_invariants,
        "figure_brief": brief,
    }
    return (
        "You are the vision reviewer for a Codex-managed image figure in an "
        "AAAI 2027 two-column paper.\n"
        f"You will receive the rendered {figure_id} PNG. Inspect the image itself, "
        "not just the metadata. Fail closed if the image is blurry, has wrong or tiny text, "
        "contains drawing artifacts, has incorrect scientific content, uses an unsuitable "
        "layout for its declared figure intent, is unreadable in an AAAI figure placement, "
        "or does not match the caption/figure-card intent.\n"
        "For content-preserving image-edit retry attempts, fail closed if the edited "
        "image introduces model names, dataset names, metrics, modules, panels, or "
        "scientific mechanisms that are not grounded in the figure brief, source "
        "evidence, caption intent, or reviewer feedback. A visually polished but "
        "scientifically drifted edit is blocked.\n"
        "Check these categories: font/text readability, drawing/rendering errors, blur, "
        "content correctness, layout/spacing, readability in the declared AAAI placement, "
        "and caption/figure-card consistency.\n"
        "For every managed image, block a visible formal figure-level title, standalone "
        "page-style header, Figure/Fig. number, caption paragraph, bottom caption strip, "
        "or footer prose because LaTeX supplies the figure title and caption externally. "
        "Short stage or operation labels attached to their visual regions are allowed and "
        "must not be misclassified as a figure-level title.\n"
        "Where Review context supplies non-empty directed_flow_invariants, inspect every "
        "visible arrow against both its must_show and must_not_show lists; block a diagram "
        "whose arrows violate that contract even when its labels look plausible.\n"
        "Use standard node-link semantics. An arrowhead touching the boundary of a clearly "
        "labeled process node counts as terminating at that operation. Do not demand a "
        "redundant inner box or glyph merely to repeat the node label. Treat a boundary "
        "endpoint as incomplete only when the receiving object is an unlabeled grouping "
        "container, an ambiguous region, or the arrow visibly bypasses the named operation.\n"
        f"{prior_limitations_rules}"
        "You provide image-grounded evidence. Python policy owns the final gate decision; "
        "do not use an approved/blocked label to hide failed checks.\n"
        "Return exactly one raw JSON object and nothing else. Required keys:\n"
        "{\n"
        '  "approved": boolean,\n'
        '  "review_status": "approved_main_vlm" or "blocked",\n'
        '  "non_waivable_checks": {"scientific_content_consistent": boolean, "caption_claim_aligned": boolean, "directed_flow_invariants_satisfied": boolean, "primary_content_readable": boolean, "main_visual_argument_complete": boolean},\n'
        '  "issues": [{"family": "one allowed family", "evidence": "literal image-grounded observation", "affected_region": "short location", "revision_action": "one concrete action"}],\n'
        '  "problems": ["short concrete issue strings"],\n'
        '  "revision_actions": ["short concrete redraw instructions"],\n'
        '  "preserve_strengths": ["specific strengths the next attempt must retain"],\n'
        '  "quality_scores": {"scientific_grounding": 1-5, "visual_argument": 1-5, "information_density": 1-5, "visual_hierarchy": 1-5, "placement_readability": 1-5},\n'
        '  "overall_score": integer 1-5,\n'
        '  "visual_summary": "one concise literal description of what is visible",\n'
        '  "caption_match": "aligned" or "partial" or "mismatch",\n'
        '  "aaai_readability": "clear" or "marginal" or "bad"\n'
        "}\n"
        "Allowed issue families are: "
        f"{json.dumps(sorted(VISUAL_GATE_HARD_ISSUE_FAMILIES | VISUAL_GATE_REPAIRABLE_ISSUE_FAMILIES | VISUAL_GATE_ADVISORY_ISSUE_FAMILIES))}.\n"
        "Set every non-waivable check independently from issue-family selection. "
        "A required directed-flow invariant that is missing, contradicted, bypassed, or "
        "only implied by an unlabeled grouping boundary makes directed_flow_invariants_satisfied false. "
        "Only set primary_content_readable false when an essential primary node label, "
        "relation, or route needed to understand the main visual argument does not survive "
        "the declared placement. Marginal optional callouts, secondary labels, or explanatory "
        "text should instead use secondary_label_marginal or "
        "placement_scale_readability_marginal while primary_content_readable remains true. "
        "A missing causal or methodological argument makes "
        "main_visual_argument_complete false.\n\n"
        "Review context:\n"
        f"{json.dumps(review_context, ensure_ascii=False, indent=2)}"
    )


def _bounded_method_figure_quality_score(value: Any, *, default: int) -> int:
    try:
        score = int(round(float(value)))
    except (TypeError, ValueError):
        score = int(default)
    return max(1, min(5, score))


def _normalize_method_figure_vlm_review_payload(
    payload: dict[str, Any],
) -> dict[str, Any]:
    reviewer_approved = _as_bool(payload.get("approved", False))
    problems = [
        _as_text(item)
        for item in _as_list(payload.get("problems", []))
        if _as_text(item)
    ]
    revision_actions = [
        _as_text(item)
        for item in _as_list(payload.get("revision_actions", []))
        if _as_text(item)
    ]
    caption_match = _as_text(payload.get("caption_match", "partial"), default="partial").lower()
    if caption_match not in {"aligned", "partial", "mismatch"}:
        caption_match = "partial"
    readability = _as_text(payload.get("aaai_readability", "marginal"), default="marginal").lower()
    if readability not in {"clear", "marginal", "bad"}:
        readability = "marginal"
    derived_score = 5 if reviewer_approved else 2
    if caption_match == "aligned":
        derived_score += 1
    elif caption_match == "mismatch":
        derived_score -= 1
    if readability == "clear":
        derived_score += 1
    elif readability == "bad":
        derived_score -= 1
    if len(problems) >= 3:
        derived_score -= 1
    derived_score = max(1, min(5, derived_score))
    raw_quality_scores = _as_dict(payload.get("quality_scores", {}))
    quality_scores = {
        key: _bounded_method_figure_quality_score(
            raw_quality_scores.get(key),
            default=derived_score,
        )
        for key in METHOD_FIGURE_QUALITY_SCORE_KEYS
    }
    overall_score = _bounded_method_figure_quality_score(
        payload.get("overall_score"),
        default=round(sum(quality_scores.values()) / len(quality_scores)),
    )
    preserve_strengths = [
        _as_text(item)
        for item in _as_list(payload.get("preserve_strengths", []))
        if _as_text(item)
    ]
    structured_review = (
        "issues" in payload or "non_waivable_checks" in payload
    )
    decision: dict[str, Any]
    retryable = True
    if structured_review:
        issue_rows: list[dict[str, Any]] = []
        unknown_issue_families: list[str] = []
        issue_counts = {"hard_block": 0, "repairable": 0, "advisory": 0}
        hard_issue_families: list[str] = []
        repairable_issue_families: list[str] = []
        advisory_issue_families: list[str] = []
        for raw_issue in _as_list(payload.get("issues", [])):
            if not isinstance(raw_issue, dict):
                unknown_issue_families.append("invalid_issue_row")
                continue
            family = _as_text(
                raw_issue.get("family", raw_issue.get("rule_id", ""))
            ).lower()
            if family in VISUAL_GATE_HARD_ISSUE_FAMILIES:
                severity = "hard_block"
                hard_issue_families.append(family)
            elif family in VISUAL_GATE_REPAIRABLE_ISSUE_FAMILIES:
                severity = "repairable"
                repairable_issue_families.append(family)
            elif family in VISUAL_GATE_ADVISORY_ISSUE_FAMILIES:
                severity = "advisory"
                advisory_issue_families.append(family)
            else:
                severity = "unknown"
                unknown_issue_families.append(family or "missing_issue_family")
            issue_row = {
                "family": family,
                "severity": severity,
                "evidence": _as_text(raw_issue.get("evidence", "")),
                "affected_region": _as_text(raw_issue.get("affected_region", "")),
                "revision_action": _as_text(raw_issue.get("revision_action", "")),
            }
            issue_rows.append(issue_row)
            if severity in issue_counts:
                issue_counts[severity] += 1

        raw_checks = _as_dict(payload.get("non_waivable_checks", {}))
        missing_or_invalid_checks = [
            key
            for key in VISUAL_GATE_NON_WAIVABLE_CHECK_KEYS
            if not isinstance(raw_checks.get(key), bool)
        ]
        normalized_checks = {
            key: bool(raw_checks.get(key, False))
            for key in VISUAL_GATE_NON_WAIVABLE_CHECK_KEYS
        }
        if caption_match == "mismatch":
            normalized_checks["caption_claim_aligned"] = False
        if readability == "bad":
            normalized_checks["primary_content_readable"] = False
        failed_checks = [
            key for key, passed in normalized_checks.items() if not passed
        ]

        issue_problems = [
            _as_text(issue.get("evidence", ""))
            for issue in issue_rows
            if _as_text(issue.get("evidence", ""))
        ]
        issue_actions = [
            _as_text(issue.get("revision_action", ""))
            for issue in issue_rows
            if _as_text(issue.get("revision_action", ""))
        ]
        if issue_problems:
            problems = issue_problems
        if issue_actions:
            revision_actions = issue_actions

        if unknown_issue_families or missing_or_invalid_checks:
            approved = False
            retryable = False
            outcome = "blocked_review_contract_invalid"
            loop_action = "stop"
            for family in unknown_issue_families:
                marker = f"visual_gate_unknown_issue_family:{family}"
                if marker not in problems:
                    problems.append(marker)
            for key in missing_or_invalid_checks:
                marker = f"visual_gate_non_waivable_check_invalid:{key}"
                if marker not in problems:
                    problems.append(marker)
        elif failed_checks or hard_issue_families:
            approved = False
            outcome = "blocked_non_waivable"
            loop_action = "repair"
            for key in failed_checks:
                marker = f"non_waivable_check_failed:{key}"
                if marker not in problems:
                    problems.append(marker)
        elif repairable_issue_families:
            approved = False
            outcome = "repairable"
            loop_action = "repair"
        else:
            approved = True
            loop_action = "approve"
            outcome = (
                "approved_with_advisory"
                if advisory_issue_families
                else "approved_clean"
            )
        decision = {
            "policy_version": VISUAL_GATE_DECISION_POLICY_VERSION,
            "outcome": outcome,
            "loop_action": loop_action,
            "reviewer_approved_ignored": reviewer_approved,
            "non_waivable_checks": normalized_checks,
            "failed_non_waivable_checks": failed_checks,
            "issues": issue_rows,
            "issue_counts_by_severity": issue_counts,
            "hard_blocker_families": _ordered_unique_strings(
                [*failed_checks, *hard_issue_families]
            ),
            "repairable_issue_families": _ordered_unique_strings(
                repairable_issue_families
            ),
            "advisory_issue_families": _ordered_unique_strings(
                advisory_issue_families
            ),
            "unknown_issue_families": _ordered_unique_strings(
                unknown_issue_families
            ),
            "missing_or_invalid_non_waivable_checks": missing_or_invalid_checks,
        }
    else:
        approved = reviewer_approved
        if approved and (problems or caption_match == "mismatch" or readability == "bad"):
            approved = False
        if approved and (
            overall_score < 4
            or quality_scores["scientific_grounding"] < 4
            or quality_scores["placement_readability"] < 4
        ):
            approved = False
        decision = {
            "policy_version": VISUAL_GATE_DECISION_POLICY_VERSION,
            "outcome": "legacy_approved" if approved else "legacy_blocked",
            "loop_action": "approve" if approved else "repair",
            "legacy_payload": True,
        }
    review_status = "approved_main_vlm" if approved else "blocked"
    if not approved and not revision_actions:
        revision_actions = [
            "Redraw the managed image figure to resolve the VLM reviewer blocking issues."
        ]
    return {
        "approved": approved,
        "retryable": retryable,
        "review_status": review_status,
        "problems": problems,
        "revision_actions": revision_actions,
        "preserve_strengths": preserve_strengths,
        "quality_scores": quality_scores,
        "overall_score": overall_score,
        "visual_summary": _as_text(payload.get("visual_summary", "")),
        "caption_match": caption_match,
        "aaai_readability": readability,
        "decision": decision,
    }


def _blocked_method_figure_vlm_review(
    *,
    reason: str,
    model: str,
    required: bool,
    figure_id: str = "main_method_overview",
    retryable: bool = False,
    revision_actions: list[str] | None = None,
) -> dict[str, Any]:
    problem = _as_text(reason, default="method_figure_vlm_review_failed")
    figure_label = _as_text(figure_id, default="managed_image_figure")
    return {
        "schema_version": "paper_stage_v2_method_figure_vlm_review_v1",
        "attempted": bool(model or required),
        "figure_id": figure_label,
        "model": model,
        "required": bool(required),
        "retryable": bool(retryable),
        "review_status": "blocked",
        "approved": False,
        "review_basis": ["vlm_method_figure_review", problem],
        "problems": [problem],
        "preserve_strengths": [],
        "quality_scores": {
            key: 1 for key in METHOD_FIGURE_QUALITY_SCORE_KEYS
        },
        "overall_score": 1,
        "revision_actions": list(revision_actions)
        if revision_actions
        else [
            "Configure a vision-capable figure reviewer or regenerate "
            f"{figure_label} after fixing the reported issue."
        ],
    }


def _resolve_visual_gate_retry_exhaustion(
    review_row: dict[str, Any],
    *,
    attempt_count: int,
    max_total_attempts: int,
    asset_generation_backend: str = "",
    asset_record: dict[str, Any] | None = None,
    known_non_waivable_blocker_history: bool = False,
) -> dict[str, Any]:
    updated = copy.deepcopy(_as_dict(review_row))
    if not bool(
        getattr(
            PaperConfig,
            "MULTIMODAL_VISUAL_GATE_APPROVE_AFTER_RETRY_EXHAUSTION",
            False,
        )
    ):
        return updated
    if _review_status_is_approved(_as_text(updated.get("review_status", ""))):
        return updated

    vlm_review = copy.deepcopy(_as_dict(updated.get("vlm_review", {})))
    visual_gate_mode = _visual_gate_mode()
    png_record = _as_dict(_as_dict(asset_record).get("png", {}))
    asset_sha256 = _as_text(png_record.get("sha256", ""))
    vlm_retry_attempt_count = int(
        vlm_review.get("vlm_retry_attempt_count", 0) or 0
    )
    vlm_retry_max_attempts = int(
        vlm_review.get("vlm_retry_max_attempts", 0) or 0
    )
    vlm_candidate_schedule_exhausted = _as_bool(
        vlm_review.get("vlm_candidate_schedule_exhausted", False)
    )
    vlm_transient_candidate_exhausted = _as_bool(
        vlm_review.get("vlm_transient_candidate_exhausted", False)
    )
    loose_transport_exhausted = bool(
        visual_gate_mode == "loose"
        and not known_non_waivable_blocker_history
        and _as_text(asset_generation_backend)
        in METHOD_FIGURE_PNG_ONLY_BACKENDS
        and asset_sha256
        and _as_text(updated.get("review_mode", ""))
        == "codex_asset_vlm_deferred"
        and bool(updated.get("vlm_review_deferred", False))
        and _as_text(updated.get("vlm_review_deferred_reason", ""))
        == "transient_backend_retry_exhausted"
        and bool(vlm_review.get("deferred", False))
        and _as_text(vlm_review.get("deferred_reason", ""))
        == "transient_backend_retry_exhausted"
        and _method_figure_vlm_review_is_exhausted_schedule_unavailable(
            vlm_review
        )
    )
    if loose_transport_exhausted:
        exhaustion_resolution = {
            "policy_version": "paper_stage_v2_visual_gate_exhaustion_v4",
            "policy_mode": "loose",
            "reason": "transient_review_unavailable",
            "attempt_count": int(attempt_count),
            "max_total_attempts": int(max_total_attempts),
            "vlm_retry_attempt_count": vlm_retry_attempt_count,
            "vlm_retry_max_attempts": vlm_retry_max_attempts,
            "vlm_candidate_schedule_exhausted": (
                vlm_candidate_schedule_exhausted
            ),
            "vlm_transient_candidate_exhausted": (
                vlm_transient_candidate_exhausted
            ),
            "terminal_failure_scope": _as_text(
                vlm_review.get("terminal_failure_scope", "")
            ),
            "original_review_status": _as_text(
                updated.get("review_status", "")
            ),
            "original_review_mode": _as_text(updated.get("review_mode", "")),
            "asset_generation_backend": _as_text(asset_generation_backend),
            "asset_sha256": asset_sha256,
            "vlm_review_approved": False,
            "known_non_waivable_blocker_history": False,
        }
        approved_status = "approved_main_loose_after_review_exhaustion"
        vlm_review["operational_gate_resolution"] = copy.deepcopy(
            exhaustion_resolution
        )
        updated["review_status"] = approved_status
        updated["review_mode"] = "codex_asset_vlm_deferred_loose_exhaustion"
        updated["supports_claim"] = False
        updated["vlm_review"] = vlm_review
        updated["review_basis"] = _ordered_unique_strings(
            [
                *_normalize_string_list(updated.get("review_basis", [])),
                "loose_visual_gate_review_transport_exhaustion_policy",
            ]
        )
        updated["exhaustion_resolution"] = exhaustion_resolution
        return updated

    if max_total_attempts <= 0 or attempt_count < max_total_attempts:
        return updated

    decision = copy.deepcopy(_as_dict(vlm_review.get("decision", {})))
    if not decision or bool(decision.get("legacy_payload", False)):
        return updated
    if _normalize_string_list(decision.get("unknown_issue_families", [])):
        return updated
    if _normalize_string_list(
        decision.get("missing_or_invalid_non_waivable_checks", [])
    ):
        return updated

    failed_checks = set(
        _normalize_string_list(decision.get("failed_non_waivable_checks", []))
    )
    original_checks = copy.deepcopy(
        _as_dict(decision.get("non_waivable_checks", {}))
    )
    expected_check_keys = set(VISUAL_GATE_NON_WAIVABLE_CHECK_KEYS)
    if set(original_checks) != expected_check_keys or any(
        not isinstance(original_checks.get(check_id), bool)
        for check_id in expected_check_keys
    ):
        return updated
    if failed_checks != {
        check_id
        for check_id, passed in original_checks.items()
        if passed is False
    }:
        return updated
    hard_families = set(
        _normalize_string_list(decision.get("hard_blocker_families", []))
    )
    original_outcome = _as_text(decision.get("outcome", ""))
    if (
        visual_gate_mode == "loose"
        and _as_text(asset_generation_backend) in METHOD_FIGURE_PNG_ONLY_BACKENDS
        and asset_sha256
        and bool(vlm_review.get("attempted", False))
    ):
        exhaustion_resolution = {
            "policy_version": "paper_stage_v2_visual_gate_exhaustion_v5",
            "policy_mode": "loose",
            "reason": "bounded_review_exhausted_with_unresolved_findings",
            "attempt_count": int(attempt_count),
            "max_total_attempts": int(max_total_attempts),
            "original_outcome": original_outcome,
            "original_review_status": _as_text(updated.get("review_status", "")),
            "original_review_mode": _as_text(updated.get("review_mode", "")),
            "original_failed_non_waivable_checks": sorted(failed_checks),
            "original_hard_blocker_families": sorted(hard_families),
            "original_non_waivable_checks": original_checks,
            "asset_generation_backend": _as_text(asset_generation_backend),
            "asset_sha256": asset_sha256,
            "vlm_review_approved": False,
            "known_non_waivable_blocker_history": bool(
                known_non_waivable_blocker_history
            ),
        }
        vlm_review["operational_gate_resolution"] = copy.deepcopy(
            exhaustion_resolution
        )
        updated["review_status"] = "approved_main_loose_after_review_exhaustion"
        updated["review_mode"] = "vlm_codex_asset_loose_exhaustion"
        updated["supports_claim"] = False
        updated["vlm_review"] = vlm_review
        updated["review_basis"] = _ordered_unique_strings(
            [
                *_normalize_string_list(updated.get("review_basis", [])),
                "loose_visual_gate_bounded_review_exhaustion_policy",
            ]
        )
        updated["exhaustion_resolution"] = exhaustion_resolution
        return updated
    quality_scores = _as_dict(
        updated.get("quality_scores", vlm_review.get("quality_scores", {}))
    )
    overall_score = _bounded_method_figure_quality_score(
        updated.get("overall_score", vlm_review.get("overall_score")),
        default=1,
    )
    caption_match = _as_text(vlm_review.get("caption_match", "")).lower()
    readability = _as_text(vlm_review.get("aaai_readability", "")).lower()

    waived_checks: list[str] = []
    approval_reason = ""
    if not failed_checks and not hard_families:
        approval_reason = "repairable_or_advisory_only"
    else:
        readability_only_families = {
            "primary_content_readable",
            "primary_content_unreadable",
        }
        readability_only = (
            failed_checks == {"primary_content_readable"}
            and bool(hard_families)
            and hard_families.issubset(readability_only_families)
            and caption_match == "aligned"
            and readability == "marginal"
            and overall_score >= 3
            and _bounded_method_figure_quality_score(
                quality_scores.get("scientific_grounding"),
                default=1,
            )
            >= 4
            and _bounded_method_figure_quality_score(
                quality_scores.get("visual_argument"),
                default=1,
            )
            >= 4
        )
        if not readability_only:
            return updated
        waived_checks = ["primary_content_readable"]
        approval_reason = "marginal_readability_only"

    effective_checks = copy.deepcopy(original_checks)
    for check_id in waived_checks:
        effective_checks[check_id] = True
    exhaustion_resolution = {
        "policy_version": "paper_stage_v2_visual_gate_exhaustion_v1",
        "policy_mode": visual_gate_mode,
        "reason": approval_reason,
        "attempt_count": int(attempt_count),
        "max_total_attempts": int(max_total_attempts),
        "original_outcome": original_outcome,
        "original_failed_non_waivable_checks": sorted(failed_checks),
        "original_hard_blocker_families": sorted(hard_families),
        "original_non_waivable_checks": original_checks,
        "waived_checks": waived_checks,
    }
    decision["outcome"] = "approved_after_exhaustion"
    decision["loop_action"] = "approve"
    decision["non_waivable_checks"] = effective_checks
    decision["failed_non_waivable_checks"] = []
    decision["hard_blocker_families"] = []
    decision["exhaustion_resolution"] = exhaustion_resolution
    approved_status = "approved_main_vlm_after_exhaustion"
    vlm_review["approved"] = True
    vlm_review["review_status"] = approved_status
    vlm_review["decision"] = decision
    updated["review_status"] = approved_status
    updated["vlm_review"] = vlm_review
    updated["review_basis"] = _ordered_unique_strings(
        [
            *_normalize_string_list(updated.get("review_basis", [])),
            "bounded_retry_exhaustion_policy",
        ]
    )
    updated["exhaustion_resolution"] = exhaustion_resolution
    return updated


def _resolve_selected_candidate_retry_exhaustion(
    candidate: dict[str, Any],
    *,
    figure_id: str,
    attempt_count: int,
    max_total_attempts: int,
    known_non_waivable_blocker_history: bool = False,
) -> dict[str, Any]:
    updated = copy.deepcopy(_as_dict(candidate))
    codex_result = _as_dict(updated.get("codex_result", {}))
    snapshot = _as_dict(updated.get("snapshot", {}))
    review_row = _resolve_visual_gate_retry_exhaustion(
        _as_dict(updated.get("review_row", {})),
        attempt_count=attempt_count,
        max_total_attempts=max_total_attempts,
        asset_generation_backend=_as_text(
            codex_result.get("asset_generation_backend", "")
        ),
        asset_record=snapshot,
        known_non_waivable_blocker_history=(
            known_non_waivable_blocker_history
        ),
    )
    updated["review_row"] = review_row
    updated["vlm_review"] = copy.deepcopy(_as_dict(review_row.get("vlm_review", {})))
    review_payload = _replace_figure_review_row(
        _as_dict(updated.get("figure_review_payload", {})),
        figure_id=figure_id,
        replacement_row=review_row,
    )
    updated["figure_review_payload"] = review_payload
    return updated


def _method_figure_review_cache_metadata(
    *,
    paper_figure_data_payload: dict[str, Any],
    spec: dict[str, Any] | None,
    asset_record: dict[str, Any],
    configured_model: str,
    client_model: str,
) -> dict[str, Any]:
    figure_spec = (
        _as_dict(spec)
        if isinstance(spec, dict)
        else _as_dict(paper_figure_data_payload.get("codex_managed_main_figure", {}))
    )
    figure_id = _as_text(
        figure_spec.get("figure_id", ""),
        default="main_method_overview",
    )
    prompt_kind = _as_text(
        figure_spec.get("prompt_kind", ""),
        default=figure_id,
    )
    brief_key = (
        "motivation_figure_brief"
        if prompt_kind == "prior_method_limitations"
        else "method_figure_brief"
    )
    raw_brief = _as_dict(figure_spec.get(brief_key, {}))
    brief = (
        _compact_motivation_figure_brief(raw_brief)
        if prompt_kind == "prior_method_limitations"
        else _compact_method_figure_brief(raw_brief)
    )
    layout_profile = _managed_image_figure_layout_profile(figure_spec)
    compatibility_payload = {
        "figure_id": figure_id,
        "prompt_kind": prompt_kind,
        "layout_profile": _as_text(layout_profile.get("layout_profile", "")),
        "image_model": _as_text(
            getattr(PaperConfig, "MULTIMODAL_METHOD_FIGURE_IMAGE_MODEL", "")
        ),
        "generation_prompt_version": MANAGED_IMAGE_GENERATION_PROMPT_VERSION,
    }
    review_context_payload = {
        "figure_id": figure_id,
        "prompt_kind": prompt_kind,
        "caption_intent": _as_text(figure_spec.get("caption_intent", "")),
        "claim_ids": _normalize_string_list(figure_spec.get("claim_ids", [])),
        "source_evidence_ids": _normalize_string_list(
            figure_spec.get("source_evidence_ids", [])
        ),
        "brief": brief,
        "directed_flow_invariants": (
            {"must_show": [], "must_not_show": []}
            if prompt_kind == "prior_method_limitations"
            else _method_figure_directed_flow_invariants(
                brief=brief,
                review_feedback={},
            )
        ),
    }
    contract_payload = {
        "decision_policy_version": VISUAL_GATE_DECISION_POLICY_VERSION,
        "review_prompt_version": VISUAL_GATE_REVIEW_PROMPT_VERSION,
        "review_normalizer_version": VISUAL_GATE_REVIEW_NORMALIZER_VERSION,
        "configured_model": _as_text(configured_model),
        "client_model": _as_text(client_model),
    }
    png_record = _as_dict(asset_record.get("png", {}))
    asset_sha256 = _as_text(png_record.get("sha256", ""))
    review_contract_sha256 = _sha256_payload(contract_payload)
    review_context_sha256 = _sha256_payload(review_context_payload)
    asset_compatibility_sha256 = _sha256_payload(compatibility_payload)
    review_cache_key = _sha256_payload(
        {
            "asset_sha256": asset_sha256,
            "asset_compatibility_sha256": asset_compatibility_sha256,
            "review_contract_sha256": review_contract_sha256,
            "review_context_sha256": review_context_sha256,
        }
    )
    return {
        "schema_version": "paper_stage_v2_visual_gate_review_cache_v1",
        "review_cache_key": review_cache_key,
        "asset_sha256": asset_sha256,
        "asset_compatibility_sha256": asset_compatibility_sha256,
        "review_contract_sha256": review_contract_sha256,
        "review_context_sha256": review_context_sha256,
        "configured_model": _as_text(configured_model),
        "client_model": _as_text(client_model),
    }


_METHOD_FIGURE_VLM_RETRYABLE_STATUS_CODES = {
    408,
    409,
    425,
    429,
    500,
    502,
    503,
    504,
    520,
    522,
    524,
}


_METHOD_FIGURE_VLM_COMPAT_RETRYABLE_STATUS_CODES = {400}


_METHOD_FIGURE_VLM_CANDIDATE_LOCAL_STATUS_CODES = {401, 403, 404}


_METHOD_FIGURE_VLM_NO_ASSISTANT_TEXT_MARKER = "no assistant text"


_METHOD_FIGURE_VLM_RETRYABLE_EXCEPTION_TOKENS = (
    "bad gateway",
    "connection aborted",
    "connection error",
    "connection reset",
    "connecttimeout",
    "eof occurred",
    "gateway timeout",
    "proxyerror",
    "proxy error",
    "read timed out",
    "readtimeout",
    "remote end closed connection",
    "remotedisconnected",
    "rate limit",
    "server disconnected",
    "service unavailable",
    "sslerror",
    "ssl eof",
    "temporary failure",
    "temporarily unavailable",
    "timeout",
    "timed out",
    "too many requests",
    "unexpected eof",
    "unexpected_eof",
    "upstream",
    "violation of protocol",
    _METHOD_FIGURE_VLM_NO_ASSISTANT_TEXT_MARKER,
)


_METHOD_FIGURE_VLM_COMPAT_RETRYABLE_EXCEPTION_TOKENS = (
    "bad request",
    "400 client error",
)


_METHOD_FIGURE_VLM_CANDIDATE_LOCAL_EXCEPTION_TOKENS = (
    "api key",
    "api_key",
    "authentication",
    "credentials",
    "forbidden",
    "invalid model",
    "model is not supported",
    "model not found",
    "unauthorized",
    "unsupported model",
    "unknown model",
)


def _method_figure_vlm_exception_has_image_context(exc: Exception) -> bool:
    message = str(exc).lower()
    if any(token in message for token in ("image", "vision", "multimodal")):
        return True
    response = getattr(exc, "response", None)
    if response is None:
        return False
    for attr_name in ("text", "content"):
        value = getattr(response, attr_name, None)
        if isinstance(value, bytes):
            try:
                value = value.decode("utf-8", errors="ignore")
            except Exception:
                value = ""
        if isinstance(value, str) and any(
            token in value.lower() for token in ("image", "vision", "multimodal")
        ):
            return True
    return False


def _method_figure_vlm_exception_status_code(exc: Exception) -> int | None:
    for source in (exc, getattr(exc, "response", None)):
        if source is None:
            continue
        for attr_name in ("status_code", "code", "status"):
            value = getattr(source, attr_name, None)
            if isinstance(value, int):
                return value
            if isinstance(value, str) and value.isdigit():
                return int(value)
    message = str(exc)
    match = re.search(r"\b(4\d{2}|5\d{2})\b", message)
    if match:
        return int(match.group(1))
    return None


def _method_figure_vlm_exception_is_retryable(exc: Exception) -> bool:
    status_code = _method_figure_vlm_exception_status_code(exc)
    if status_code in _METHOD_FIGURE_VLM_RETRYABLE_STATUS_CODES:
        return True
    exc_name = type(exc).__name__.lower()
    message = f"{exc_name}: {exc}".lower()
    if any(token in message for token in _METHOD_FIGURE_VLM_RETRYABLE_EXCEPTION_TOKENS):
        return True
    if (
        status_code in _METHOD_FIGURE_VLM_COMPAT_RETRYABLE_STATUS_CODES
        and (
            _method_figure_vlm_exception_has_image_context(exc)
            or any(
                token in message
                for token in _METHOD_FIGURE_VLM_COMPAT_RETRYABLE_EXCEPTION_TOKENS
            )
        )
    ):
        return True
    return False


def _method_figure_vlm_exception_is_candidate_local(
    exc: Exception,
    *,
    failure_stage: str,
) -> bool:
    if failure_stage == "client_setup":
        return True
    status_code = _method_figure_vlm_exception_status_code(exc)
    if status_code in _METHOD_FIGURE_VLM_CANDIDATE_LOCAL_STATUS_CODES:
        return True
    message = f"{type(exc).__name__}: {exc}".lower()
    return any(
        token in message
        for token in _METHOD_FIGURE_VLM_CANDIDATE_LOCAL_EXCEPTION_TOKENS
    )


def _method_figure_vlm_exception_failure_scope(
    exc: Exception,
    *,
    failure_stage: str,
    retryable: bool,
) -> str:
    if _method_figure_vlm_exception_is_candidate_local(
        exc,
        failure_stage=failure_stage,
    ):
        return "candidate_local"
    if retryable:
        return "candidate_transient"
    return "request_global"


def _method_figure_vlm_terminal_revision_actions(
    failure_scope: str,
    *,
    schema_repair: bool,
) -> list[str] | None:
    if failure_scope == "candidate_local":
        return [
            "Fix the exhausted reviewer candidate credentials/model configuration, "
            "then re-review the unchanged managed image."
        ]
    if failure_scope != "candidate_transient":
        return None
    if schema_repair:
        return [
            "Retry the required vision review after the transient schema-repair "
            "transport failure; keep the same managed image unchanged until review "
            "succeeds."
        ]
    return [
        "Retry the required vision review after the transient reviewer/backend "
        "failure; do not treat the managed image figure as approved until review "
        "succeeds."
    ]


def _method_figure_vlm_retry_delay_seconds(
    *,
    failed_attempt_index: int,
) -> float:
    try:
        base_delay_seconds = float(
            getattr(PaperConfig, "MULTIMODAL_RETRY_BACKOFF_SECONDS", 0) or 0
        )
    except (TypeError, ValueError):
        base_delay_seconds = 0.0
    if base_delay_seconds <= 0 or failed_attempt_index < 1:
        return 0.0
    return min(
        base_delay_seconds * (2 ** (failed_attempt_index - 1)),
        METHOD_FIGURE_VLM_RETRY_BACKOFF_MAX_SECONDS,
    )


def _method_figure_vlm_review_is_transient_backend_failure(
    vlm_review: dict[str, Any],
) -> bool:
    if not bool(vlm_review.get("attempted", False)):
        return False
    if bool(vlm_review.get("approved", False)):
        return False
    if _as_text(vlm_review.get("review_status", "")) not in {
        "blocked",
        "blocked_deferred_transient_backend_failure",
    }:
        return False
    terminal_failure_scope = _as_text(
        vlm_review.get("terminal_failure_scope", "")
    )
    if terminal_failure_scope and terminal_failure_scope != "candidate_transient":
        return False
    problem_text = " ".join(
        _as_text(item)
        for item in [
            *_as_list(vlm_review.get("problems", [])),
            *_as_list(vlm_review.get("review_basis", [])),
        ]
        if _as_text(item)
    ).lower()
    transient_failure_prefixes = (
        "method_figure_vlm_review_exception:",
        "method_figure_vlm_review_schema_repair_exception:",
    )
    reviewer_backend_failure = any(
        prefix in problem_text for prefix in transient_failure_prefixes
    )
    no_assistant_text_failure = bool(
        reviewer_backend_failure
        and _METHOD_FIGURE_VLM_NO_ASSISTANT_TEXT_MARKER in problem_text
    )
    # Older runs persisted this reviewer-unavailable response as
    # retryable=false. Recognize the precise failure family so those assets
    # can be re-reviewed without regenerating the raster.
    if (
        not bool(vlm_review.get("retryable", False))
        and not no_assistant_text_failure
    ):
        return False
    if _as_text(vlm_review.get("deferred_reason", "")) == (
        "transient_backend_retry_exhausted"
    ):
        return True
    return no_assistant_text_failure or reviewer_backend_failure


def _method_figure_vlm_review_unavailable_before_judgment(
    vlm_review: dict[str, Any],
) -> bool:
    terminal_failure_scope = _as_text(
        vlm_review.get("terminal_failure_scope", "")
    )
    if terminal_failure_scope in {"candidate_local", "candidate_transient"}:
        return True
    return _method_figure_vlm_review_is_transient_backend_failure(vlm_review)


def _method_figure_vlm_review_is_exhausted_schedule_unavailable(
    vlm_review: dict[str, Any],
) -> bool:
    if not bool(vlm_review.get("attempted", False)):
        return False
    if bool(vlm_review.get("approved", False)):
        return False
    if _as_text(vlm_review.get("review_status", "")) not in {
        "blocked",
        "blocked_deferred_transient_backend_failure",
    }:
        return False
    return bool(
        _as_bool(vlm_review.get("vlm_candidate_schedule_exhausted", False))
        and _as_bool(
            vlm_review.get("vlm_transient_candidate_exhausted", False)
        )
        and _method_figure_vlm_review_unavailable_before_judgment(vlm_review)
    )


def _method_figure_vlm_review_is_cacheable(
    vlm_review: dict[str, Any],
) -> bool:
    if not bool(vlm_review.get("attempted", False)):
        return False
    if _method_figure_vlm_review_is_transient_backend_failure(vlm_review):
        return False
    if bool(vlm_review.get("cacheable", True)) is False:
        return False
    decision = _as_dict(vlm_review.get("decision", {}))
    if _as_text(decision.get("outcome", "")) == "blocked_review_contract_invalid":
        return False
    return not any(
        "method_figure_vlm_review_contract_invalid" in _as_text(problem)
        for problem in _as_list(vlm_review.get("problems", []))
    )


def _non_method_managed_image_vlm_review_should_defer_fail_closed(
    *,
    review_row: dict[str, Any],
    vlm_review: dict[str, Any],
    spec: dict[str, Any],
    codex_result: dict[str, Any],
    asset_record: dict[str, Any],
) -> bool:
    figure_id = _as_text(spec.get("figure_id", ""))
    if not figure_id or figure_id == "main_method_overview":
        return False
    if not bool(codex_result.get("success", False)):
        return False
    if not _review_status_is_approved(_as_text(review_row.get("review_status", ""))):
        return False
    if "png" not in _as_dict(asset_record):
        return False
    if not _method_figure_vlm_review_is_exhausted_schedule_unavailable(
        vlm_review
    ):
        return False
    return True


def _merge_non_method_managed_image_vlm_review_row(
    review_row: dict[str, Any],
    vlm_review: dict[str, Any],
    *,
    spec: dict[str, Any],
    codex_result: dict[str, Any],
    asset_record: dict[str, Any],
) -> dict[str, Any]:
    if not _non_method_managed_image_vlm_review_should_defer_fail_closed(
        review_row=review_row,
        vlm_review=vlm_review,
        spec=spec,
        codex_result=codex_result,
        asset_record=asset_record,
    ):
        return _merge_method_figure_vlm_review_row(review_row, vlm_review)

    figure_id = _as_text(spec.get("figure_id", ""), default="managed_image_figure")
    deferred_vlm_review = dict(vlm_review)
    deferred_vlm_review["deferred"] = True
    deferred_vlm_review["deferred_reason"] = "transient_backend_retry_exhausted"
    deferred_vlm_review["review_status"] = "blocked_deferred_transient_backend_failure"

    vlm_basis = [
        _as_text(item)
        for item in _as_list(vlm_review.get("review_basis", []))
        if _as_text(item)
    ]
    merged = dict(review_row)
    merged["review_basis"] = list(
        dict.fromkeys(
            [
                *[
                    _as_text(item)
                    for item in _as_list(review_row.get("review_basis", []))
                    if _as_text(item)
                ],
                "vlm_method_figure_review_deferred_transient_backend",
                *vlm_basis,
            ]
        )
    )
    merged["review_mode"] = "codex_asset_vlm_deferred"
    merged["review_status"] = "blocked"
    merged["problems"] = [
        _as_text(item)
        for item in _as_list(vlm_review.get("problems", []))
        if _as_text(item)
    ] or ["required_vlm_review_deferred_transient_backend_failure"]
    merged["revision_actions"] = [
        "Retry the deferred vision review when the reviewer/backend is available; "
        f"the generated {figure_id} asset passed deterministic asset checks, "
        "but required VLM content approval has not completed successfully."
    ]
    merged["supports_claim"] = False
    merged["vlm_review"] = deferred_vlm_review
    merged["vlm_review_deferred"] = True
    merged["vlm_review_deferred_reason"] = "transient_backend_retry_exhausted"
    merged["transient_review_warning"] = (
        "Required VLM review hit a retry-exhausted transient backend failure. "
        "The asset remains traceable and should be re-reviewed when the backend recovers."
    )
    return merged


def _run_method_figure_vlm_review(
    *,
    paths: dict[str, Path],
    paper_figure_data_payload: dict[str, Any],
    review_row: dict[str, Any],
    attempt_index: int,
    asset_record: dict[str, Any],
    spec: dict[str, Any] | None = None,
) -> dict[str, Any]:
    figure_id = _as_text(
        _as_dict(spec).get("figure_id", "") if isinstance(spec, dict) else "",
        default="main_method_overview",
    )
    model = _method_figure_vlm_model()
    required = _method_figure_vlm_required()
    if not model:
        if not required:
            return {
                "schema_version": "paper_stage_v2_method_figure_vlm_review_v1",
                "attempted": False,
                "model": "",
                "required": False,
                "review_status": "skipped",
                "approved": None,
                "review_basis": ["no_vlm_review_configured"],
                "problems": [],
                "revision_actions": [],
            }
        return _blocked_method_figure_vlm_review(
            reason="method_figure_vlm_reviewer_required_but_not_configured",
            model="",
            required=True,
            figure_id=figure_id,
        )
    if not model_supports_images(model):
        return _blocked_method_figure_vlm_review(
            reason=f"method_figure_vlm_model_not_vision_capable:{model}",
            model=model,
            required=required,
            figure_id=figure_id,
        )
    png_path = Path(paths["main_method_figure_png_path"])
    if not png_path.exists() or not png_path.is_file():
        return _blocked_method_figure_vlm_review(
            reason="method_figure_vlm_png_missing",
            model=model,
            required=required,
            figure_id=figure_id,
        )
    prompt = _build_method_figure_vlm_review_prompt(
        paper_figure_data_payload=paper_figure_data_payload,
        review_row=review_row,
        attempt_index=attempt_index,
        asset_record=asset_record,
        spec=spec,
    )
    vlm_retry_max_attempts = _method_figure_vlm_retry_max_attempts()
    review_model_candidates = _method_figure_vlm_review_model_candidates(model)
    review_request_schedule = [
        (model, "primary", model_attempt_index, vlm_retry_max_attempts)
        for model_attempt_index in range(1, vlm_retry_max_attempts + 1)
    ]
    review_request_schedule.extend(
        (fallback_model, "fallback", 1, 1)
        for fallback_model in review_model_candidates[1:]
    )
    current_schedule_contract = {
        "schema_version": "paper_stage_v2_vlm_request_schedule_contract_v1",
        "review_model_candidates": list(review_model_candidates),
        "primary_vlm_retry_max_attempts": vlm_retry_max_attempts,
        "fallback_vlm_attempts_per_candidate": 1,
        "vlm_request_schedule_max_attempts": len(review_request_schedule),
        "vlm_request_schedule_max_attempts_semantics": (
            "review schedule slots only; excludes bounded schema-repair requests"
        ),
        "vlm_logical_request_max_attempts": 2 * len(review_request_schedule),
        "vlm_logical_request_max_attempts_semantics": (
            "at most one review request plus one schema-repair request per schedule slot"
        ),
    }
    source_telemetry_contract_fields = (
        "vlm_request_schedule_max_attempts_semantics",
        "vlm_logical_request_max_attempts",
        "vlm_logical_request_max_attempts_semantics",
        "fallback_vlm_succeeded_semantics",
        "telemetry_scope",
    )
    vlm_request_timeout = _method_figure_vlm_request_timeout()
    vlm_retry_attempts: list[dict[str, Any]] = []

    def _with_request_telemetry(
        payload: dict[str, Any],
        *,
        completed_model_role: str = "",
    ) -> dict[str, Any]:
        review_attempts = [
            item
            for item in vlm_retry_attempts
            if _as_text(item.get("request_kind", "review")) == "review"
        ]
        primary_attempts = [
            item
            for item in review_attempts
            if _as_text(item.get("model_role", "")) == "primary"
        ]
        fallback_attempts = [
            item
            for item in review_attempts
            if _as_text(item.get("model_role", "")) == "fallback"
        ]
        primary_requests = [
            item
            for item in vlm_retry_attempts
            if _as_text(item.get("model_role", "")) == "primary"
        ]
        last_primary_request = primary_requests[-1] if primary_requests else {}
        primary_retry_exhausted = bool(
            len(primary_attempts) >= vlm_retry_max_attempts
            and _as_text(last_primary_request.get("failure_scope", ""))
            == "candidate_transient"
            and _as_text(last_primary_request.get("status", ""))
            in {"exception", "schema_repair_exception"}
        )
        primary_candidate_exhausted = bool(
            primary_retry_exhausted
            or any(bool(item.get("candidate_exhausted", False)) for item in primary_requests)
        )
        transient_candidate_exhausted = any(
            _as_text(item.get("failure_scope", "")) == "candidate_transient"
            and _as_text(item.get("status", ""))
            in {"exception", "schema_repair_exception"}
            and int(item.get("model_max_attempts", 0) or 0) > 0
            and int(item.get("model_attempt_index", 0) or 0)
            >= int(item.get("model_max_attempts", 0) or 0)
            for item in vlm_retry_attempts
        )
        enriched = dict(payload)
        enriched["vlm_retry_attempt_count"] = len(vlm_retry_attempts)
        enriched["vlm_retry_attempt_count_semantics"] = (
            "request ledger entries including the bounded schema-repair request"
        )
        enriched["vlm_retry_max_attempts"] = vlm_retry_max_attempts
        enriched["vlm_retry_attempts"] = list(vlm_retry_attempts)
        for field_name in (
            "vlm_request_schedule_max_attempts",
            "vlm_request_schedule_max_attempts_semantics",
            "vlm_logical_request_max_attempts",
            "vlm_logical_request_max_attempts_semantics",
        ):
            enriched[field_name] = current_schedule_contract[field_name]
        enriched["vlm_request_count"] = sum(
            1 for item in vlm_retry_attempts if bool(item.get("request_sent", False))
        )
        enriched["vlm_request_count_semantics"] = (
            "logical_get_response_from_vlm_once_calls; excludes internal "
            "OpenAI-compatible payload fallback HTTP POSTs"
        )
        enriched["primary_vlm_attempt_count"] = len(primary_attempts)
        enriched["primary_vlm_retry_exhausted"] = primary_retry_exhausted
        enriched["primary_vlm_candidate_exhausted"] = primary_candidate_exhausted
        enriched["vlm_transient_candidate_exhausted"] = (
            transient_candidate_exhausted
        )
        enriched["vlm_transient_candidate_exhausted_semantics"] = (
            "at least one reviewer candidate exhausted its candidate-specific "
            "review-slot budget with a candidate-transient request failure; "
            "terminal_failure_scope remains last-candidate provenance"
        )
        enriched["fallback_vlm_attempt_count"] = len(fallback_attempts)
        enriched["fallback_vlm_used"] = bool(fallback_attempts)
        enriched["fallback_vlm_succeeded"] = completed_model_role == "fallback"
        enriched["fallback_vlm_succeeded_semantics"] = (
            "valid review contract received from fallback; does not imply approved"
        )
        enriched["telemetry_scope"] = "current_call"
        enriched.setdefault("vlm_retry_exhausted", False)
        last_request = vlm_retry_attempts[-1] if vlm_retry_attempts else {}
        enriched["vlm_candidate_schedule_exhausted"] = bool(
            enriched["vlm_retry_exhausted"]
            or (
                bool(last_request.get("candidate_exhausted", False))
                and not _as_text(last_request.get("next_requested_model", ""))
            )
        )
        if completed_model_role:
            enriched["review_completed_model_role"] = completed_model_role
        return enriched

    unavailable_candidate_models: set[str] = set()

    def _next_distinct_candidate_model(
        *,
        current_schedule_index: int,
        current_model: str,
    ) -> str:
        current_model_key = current_model.lower()
        for scheduled_model, _, _, _ in review_request_schedule[
            current_schedule_index:
        ]:
            scheduled_model_key = scheduled_model.lower()
            if (
                scheduled_model_key != current_model_key
                and scheduled_model_key not in unavailable_candidate_models
            ):
                return scheduled_model
        return ""

    def _transition_to_next_candidate_if_available(
        *,
        current_schedule_index: int,
        current_model: str,
    ) -> bool:
        unavailable_candidate_models.add(current_model.lower())
        vlm_retry_attempts[-1]["candidate_exhausted"] = True
        next_candidate_model = _next_distinct_candidate_model(
            current_schedule_index=current_schedule_index,
            current_model=current_model,
        )
        if not next_candidate_model:
            return False
        vlm_retry_attempts[-1]["schedule_transition"] = "next_candidate"
        vlm_retry_attempts[-1]["next_requested_model"] = next_candidate_model
        return True

    precreated_client: Any | None = None
    precreated_client_model = ""
    precreated_client_exception: Exception | None = None
    try:
        precreated_client, precreated_client_model = create_vlm_client(model)
    except Exception as exc:
        # Cache lookup needs the resolved client model when setup succeeds. When it
        # fails, preserve the exact first failure for the scheduled attempt ledger
        # instead of invoking client setup a second time.
        precreated_client = None
        precreated_client_model = ""
        precreated_client_exception = exc
    cache_metadata = _method_figure_review_cache_metadata(
        paper_figure_data_payload=paper_figure_data_payload,
        spec=spec,
        asset_record=asset_record,
        configured_model=model,
        client_model=precreated_client_model,
    )
    review_asset_sha256 = _as_text(cache_metadata.get("asset_sha256", ""))
    status_path_value = paths.get("codex_method_figure_status_path")
    prior_status = (
        _read_json(Path(status_path_value))
        if status_path_value is not None
        else {}
    )
    cached_review_candidates = [
        _as_dict(review_row.get("vlm_review", {})),
        _as_dict(prior_status.get("vlm_review", {})),
    ]
    allowed_cached_client_models = {
        _as_text(candidate).lower()
        for candidate in [*review_model_candidates, precreated_client_model]
        if _as_text(candidate)
    }
    for cached_review in cached_review_candidates:
        cached_metadata = _as_dict(cached_review.get("review_cache", {}))
        cached_client_model = _as_text(cached_metadata.get("client_model", ""))
        if cached_client_model.lower() not in allowed_cached_client_models:
            continue
        matching_cache_metadata = _method_figure_review_cache_metadata(
            paper_figure_data_payload=paper_figure_data_payload,
            spec=spec,
            asset_record=asset_record,
            configured_model=model,
            client_model=cached_client_model,
        )
        if not (
            _as_text(matching_cache_metadata.get("asset_sha256", ""))
            and _as_text(cached_metadata.get("review_cache_key", ""))
            == _as_text(matching_cache_metadata.get("review_cache_key", ""))
            and _method_figure_vlm_review_is_cacheable(cached_review)
        ):
            continue
        cached_source_provenance_version = _as_text(
            cached_review.get("cached_review_provenance_version", "")
        )
        if cached_source_provenance_version:
            missing_source_telemetry_fields = [
                _as_text(field_name)
                for field_name in _as_list(
                    cached_review.get("cached_review_missing_telemetry_fields", [])
                )
                if _as_text(field_name)
            ]
        else:
            missing_source_telemetry_fields = [
                field_name
                for field_name in source_telemetry_contract_fields
                if field_name not in cached_review
            ]
            cached_source_provenance_version = (
                "legacy"
                if missing_source_telemetry_fields
                else "paper_stage_v2_vlm_telemetry_v2"
            )
        reused_review = copy.deepcopy(cached_review)
        reused_review["cache_hit"] = True
        reused_review["vlm_request_count"] = 0
        reused_review["vlm_elapsed_ms"] = 0.0
        reused_review["telemetry_scope"] = "cached_source_with_current_call_cost"
        reused_review["current_call_telemetry"] = {
            "cache_hit": True,
            "vlm_elapsed_ms": 0.0,
            "vlm_request_count": 0,
        }
        reused_review["cached_review_provenance_preserved"] = True
        reused_review["cached_review_provenance_version"] = (
            cached_source_provenance_version
        )
        reused_review["cached_review_missing_telemetry_fields"] = (
            missing_source_telemetry_fields
        )
        reused_review["current_schedule_contract"] = copy.deepcopy(
            current_schedule_contract
        )
        reused_review["review_cache"] = matching_cache_metadata
        reused_review["review_model_candidates"] = list(review_model_candidates)
        reused_review["review_basis"] = _ordered_unique_strings(
            [
                *_as_list(reused_review.get("review_basis", [])),
                "visual_gate_exact_review_cache_hit",
            ]
        )
        return reused_review
    for vlm_attempt_index, (
        requested_model,
        model_role,
        model_attempt_index,
        model_max_attempts,
    ) in enumerate(review_request_schedule, start=1):
        if requested_model.lower() in unavailable_candidate_models:
            continue
        request_started_at = time.perf_counter()
        review_request_index = len(vlm_retry_attempts) + 1
        client_model = ""
        request_sent = False
        failure_stage = "client_setup"
        try:
            if vlm_attempt_index == 1 and precreated_client_exception is not None:
                raise precreated_client_exception
            if vlm_attempt_index == 1:
                client = precreated_client
                client_model = precreated_client_model
            else:
                client, client_model = create_vlm_client(requested_model)
            failure_stage = "review_request"
            request_sent = True
            raw_text, _ = get_response_from_vlm_once(
                prompt,
                str(png_path),
                client,
                client_model,
                "You are a strict vision-language reviewer for publication figures.",
                temperature=0.0,
                max_images=1,
                max_tokens=METHOD_FIGURE_VLM_REVIEW_MAX_TOKENS,
                timeout=vlm_request_timeout,
            )
        except Exception as exc:
            request_elapsed_ms = round(
                max(0.0, (time.perf_counter() - request_started_at) * 1000.0),
                3,
            )
            retryable = _method_figure_vlm_exception_is_retryable(exc)
            failure_scope = _method_figure_vlm_exception_failure_scope(
                exc,
                failure_stage=failure_stage,
                retryable=retryable,
            )
            problem = f"method_figure_vlm_review_exception:{type(exc).__name__}: {exc}"
            vlm_retry_attempts.append(
                {
                    "attempt_index": review_request_index,
                    "request_index": review_request_index,
                    "request_kind": "review",
                    "status": "exception",
                    "retryable": retryable,
                    "problem": problem,
                    "failure_stage": failure_stage,
                    "failure_scope": failure_scope,
                    "request_sent": request_sent,
                    "model_role": model_role,
                    "model_attempt_index": model_attempt_index,
                    "model_max_attempts": model_max_attempts,
                    "requested_model": requested_model,
                    "client_model": _as_text(client_model),
                    "elapsed_ms": request_elapsed_ms,
                    "asset_sha256": review_asset_sha256,
                }
            )
            if failure_scope == "candidate_local":
                if _transition_to_next_candidate_if_available(
                    current_schedule_index=vlm_attempt_index,
                    current_model=requested_model,
                ):
                    continue
            elif (
                failure_scope == "candidate_transient"
                and vlm_attempt_index < len(review_request_schedule)
            ):
                next_requested_model = review_request_schedule[vlm_attempt_index][0]
                if next_requested_model == requested_model:
                    retry_delay_seconds = _method_figure_vlm_retry_delay_seconds(
                        failed_attempt_index=model_attempt_index,
                    )
                    if retry_delay_seconds > 0:
                        vlm_retry_attempts[-1]["retry_delay_seconds"] = (
                            retry_delay_seconds
                        )
                        time.sleep(retry_delay_seconds)
                continue
            blocked = _blocked_method_figure_vlm_review(
                reason=problem,
                model=model,
                required=required,
                figure_id=figure_id,
                retryable=failure_scope == "candidate_transient",
                revision_actions=_method_figure_vlm_terminal_revision_actions(
                    failure_scope,
                    schema_repair=False,
                ),
            )
            blocked["terminal_failure_scope"] = failure_scope
            blocked["cacheable"] = False
            blocked["vlm_retry_attempt_count"] = len(vlm_retry_attempts)
            blocked["vlm_retry_max_attempts"] = vlm_retry_max_attempts
            blocked["vlm_retry_attempts"] = list(vlm_retry_attempts)
            blocked["vlm_retry_exhausted"] = bool(
                failure_scope == "candidate_transient"
                and vlm_attempt_index >= len(review_request_schedule)
            )
            blocked["vlm_request_count"] = len(vlm_retry_attempts)
            blocked["vlm_elapsed_ms"] = round(
                sum(
                    float(item.get("elapsed_ms", 0.0) or 0.0)
                    for item in vlm_retry_attempts
                ),
                3,
            )
            blocked["cache_hit"] = False
            blocked["review_model_candidates"] = list(review_model_candidates)
            blocked["review_cache"] = cache_metadata
            blocked["vlm_request_timeout_seconds"] = {
                "connect": vlm_request_timeout[0],
                "read": vlm_request_timeout[1],
            }
            return _with_request_telemetry(blocked)
        vlm_retry_attempts.append(
            {
                "attempt_index": review_request_index,
                "request_index": review_request_index,
                "request_kind": "review",
                "status": "response_received",
                "retryable": False,
                "request_sent": True,
                "model_role": model_role,
                "model_attempt_index": model_attempt_index,
                "model_max_attempts": model_max_attempts,
                "requested_model": requested_model,
                "client_model": _as_text(client_model),
                "asset_sha256": review_asset_sha256,
                "elapsed_ms": round(
                    max(0.0, (time.perf_counter() - request_started_at) * 1000.0),
                    3,
                ),
            }
        )
        parsed = _extract_json_object_from_llm_text(raw_text)
        normalized = (
            _normalize_method_figure_vlm_review_payload(parsed)
            if parsed
            else {}
        )
        schema_repair_attempted = False
        contract_invalid = (
            not parsed
            or _as_text(
                _as_dict(normalized.get("decision", {})).get("outcome", "")
            )
            == "blocked_review_contract_invalid"
            or bool(
                _as_dict(normalized.get("decision", {})).get(
                    "legacy_payload",
                    False,
                )
            )
        )
        if contract_invalid:
            schema_repair_attempted = True
            schema_repair_prompt = (
                prompt
                + "\n\nCorrect the JSON contract for the same image. Return all required "
                "non_waivable_checks as booleans and use only an allowed issue family. "
                "Do not change the visual judgment merely to satisfy the schema."
            )
            schema_repair_started_at = time.perf_counter()
            try:
                schema_repair_request_index = len(vlm_retry_attempts) + 1
                repaired_raw_text, _ = get_response_from_vlm_once(
                    schema_repair_prompt,
                    str(png_path),
                    client,
                    client_model,
                    "You are a strict vision-language reviewer for publication figures.",
                    temperature=0.0,
                    max_images=1,
                    max_tokens=METHOD_FIGURE_VLM_REVIEW_MAX_TOKENS,
                    timeout=vlm_request_timeout,
                )
            except Exception as exc:
                schema_repair_elapsed_ms = round(
                    max(
                        0.0,
                        (time.perf_counter() - schema_repair_started_at) * 1000.0,
                    ),
                    3,
                )
                retryable = _method_figure_vlm_exception_is_retryable(exc)
                failure_scope = _method_figure_vlm_exception_failure_scope(
                    exc,
                    failure_stage="review_request",
                    retryable=retryable,
                )
                problem = (
                    "method_figure_vlm_review_schema_repair_exception:"
                    f"{type(exc).__name__}: {exc}"
                )
                vlm_retry_attempts.append(
                    {
                        "attempt_index": schema_repair_request_index,
                        "request_index": schema_repair_request_index,
                        "request_kind": "schema_repair",
                        "status": "schema_repair_exception",
                        "retryable": retryable,
                        "problem": problem,
                        "failure_stage": "review_request",
                        "failure_scope": failure_scope,
                        "request_sent": True,
                        "model_role": model_role,
                        "model_attempt_index": model_attempt_index,
                        "model_max_attempts": model_max_attempts,
                        "requested_model": requested_model,
                        "client_model": _as_text(client_model),
                        "asset_sha256": review_asset_sha256,
                        "elapsed_ms": schema_repair_elapsed_ms,
                    }
                )
                if failure_scope == "candidate_local":
                    if _transition_to_next_candidate_if_available(
                        current_schedule_index=vlm_attempt_index,
                        current_model=requested_model,
                    ):
                        continue
                elif (
                    failure_scope == "candidate_transient"
                    and vlm_attempt_index < len(review_request_schedule)
                ):
                    next_requested_model = review_request_schedule[vlm_attempt_index][0]
                    if next_requested_model == requested_model:
                        retry_delay_seconds = _method_figure_vlm_retry_delay_seconds(
                            failed_attempt_index=model_attempt_index,
                        )
                        if retry_delay_seconds > 0:
                            vlm_retry_attempts[-1]["retry_delay_seconds"] = (
                                retry_delay_seconds
                            )
                            time.sleep(retry_delay_seconds)
                    continue
                blocked = _blocked_method_figure_vlm_review(
                    reason=problem,
                    model=model,
                    required=required,
                    figure_id=figure_id,
                    retryable=failure_scope == "candidate_transient",
                    revision_actions=_method_figure_vlm_terminal_revision_actions(
                        failure_scope,
                        schema_repair=True,
                    ),
                )
                blocked["terminal_failure_scope"] = failure_scope
                blocked["cacheable"] = False
                blocked["schema_repair_attempted"] = True
                blocked["vlm_retry_attempt_count"] = len(vlm_retry_attempts)
                blocked["vlm_retry_max_attempts"] = vlm_retry_max_attempts
                blocked["vlm_retry_attempts"] = list(vlm_retry_attempts)
                blocked["vlm_request_count"] = len(vlm_retry_attempts)
                blocked["vlm_retry_exhausted"] = bool(
                    failure_scope == "candidate_transient"
                    and vlm_attempt_index >= len(review_request_schedule)
                )
                blocked["vlm_elapsed_ms"] = round(
                    sum(
                        float(item.get("elapsed_ms", 0.0) or 0.0)
                        for item in vlm_retry_attempts
                    ),
                    3,
                )
                blocked["cache_hit"] = False
                blocked["review_model_candidates"] = list(
                    review_model_candidates
                )
                blocked["review_cache"] = cache_metadata
                blocked["vlm_request_timeout_seconds"] = {
                    "connect": vlm_request_timeout[0],
                    "read": vlm_request_timeout[1],
                }
                return _with_request_telemetry(blocked)
            vlm_retry_attempts.append(
                {
                    "attempt_index": schema_repair_request_index,
                    "request_index": schema_repair_request_index,
                    "request_kind": "schema_repair",
                    "status": "schema_repair_response_received",
                    "retryable": False,
                    "request_sent": True,
                    "model_role": model_role,
                    "model_attempt_index": model_attempt_index,
                    "model_max_attempts": model_max_attempts,
                    "requested_model": requested_model,
                    "client_model": _as_text(client_model),
                    "asset_sha256": review_asset_sha256,
                    "elapsed_ms": round(
                        max(
                            0.0,
                            (time.perf_counter() - schema_repair_started_at) * 1000.0,
                        ),
                        3,
                    ),
                }
            )
            raw_text = repaired_raw_text
            parsed = _extract_json_object_from_llm_text(raw_text)
            normalized = (
                _normalize_method_figure_vlm_review_payload(parsed)
                if parsed
                else {}
            )
            contract_invalid = (
                not parsed
                or _as_text(
                    _as_dict(normalized.get("decision", {})).get("outcome", "")
                )
                == "blocked_review_contract_invalid"
                or bool(
                    _as_dict(normalized.get("decision", {})).get(
                        "legacy_payload",
                        False,
                    )
                )
            )
        if contract_invalid:
            blocked = _blocked_method_figure_vlm_review(
                reason="method_figure_vlm_review_contract_invalid_after_schema_repair",
                model=model,
                required=required,
                figure_id=figure_id,
                retryable=False,
            ) | {"raw_response_excerpt": str(raw_text or "").strip()[:1000]}
            blocked["cacheable"] = False
            blocked["contract_diagnostics"] = copy.deepcopy(
                _as_dict(normalized.get("decision", {}))
            )
            blocked["schema_repair_attempted"] = schema_repair_attempted
            blocked["vlm_retry_attempt_count"] = len(vlm_retry_attempts)
            blocked["vlm_retry_max_attempts"] = vlm_retry_max_attempts
            blocked["vlm_retry_attempts"] = list(vlm_retry_attempts)
            blocked["vlm_request_count"] = len(vlm_retry_attempts)
            return _with_request_telemetry(blocked)
        completed = {
            "schema_version": "paper_stage_v2_method_figure_vlm_review_v1",
            "attempted": True,
            "figure_id": figure_id,
            "model": model,
            "client_model": client_model,
            "required": required,
            "retryable": True,
            "review_model_candidates": list(review_model_candidates),
            "review_basis": ["vlm_method_figure_review"],
            "vlm_retry_attempt_count": len(vlm_retry_attempts),
            "vlm_retry_max_attempts": vlm_retry_max_attempts,
            "vlm_retry_attempts": list(vlm_retry_attempts),
            "schema_repair_attempted": schema_repair_attempted,
            "vlm_request_count": len(vlm_retry_attempts),
            "vlm_elapsed_ms": round(
                sum(
                    float(item.get("elapsed_ms", 0.0) or 0.0)
                    for item in vlm_retry_attempts
                ),
                3,
            ),
            "raw_response_sha256": hashlib.sha256(
                str(raw_text or "").encode("utf-8")
            ).hexdigest(),
            "raw_response_excerpt": str(raw_text or "").strip()[:1000],
            "cache_hit": False,
            "review_cache": _method_figure_review_cache_metadata(
                paper_figure_data_payload=paper_figure_data_payload,
                spec=spec,
                asset_record=asset_record,
                configured_model=model,
                client_model=_as_text(client_model),
            ),
            **normalized,
        }
        return _with_request_telemetry(
            completed,
            completed_model_role=model_role,
        )
    return _with_request_telemetry(
        _blocked_method_figure_vlm_review(
            reason="method_figure_vlm_review_retry_loop_exhausted",
            model=model,
            required=required,
            figure_id=figure_id,
            retryable=True,
        )
    )


def _merge_method_figure_vlm_review_row(
    review_row: dict[str, Any],
    vlm_review: dict[str, Any],
) -> dict[str, Any]:
    if not bool(vlm_review.get("attempted", False)):
        return dict(review_row)
    if (
        _review_status_is_approved(_as_text(review_row.get("review_status", "")))
        and _method_figure_vlm_review_is_exhausted_schedule_unavailable(
            vlm_review
        )
    ):
        figure_id = _as_text(
            review_row.get("figure_id", ""),
            default="main_method_overview",
        )
        deferred_vlm_review = copy.deepcopy(vlm_review)
        deferred_vlm_review["deferred"] = True
        deferred_vlm_review["deferred_reason"] = (
            "transient_backend_retry_exhausted"
        )
        deferred_vlm_review["review_status"] = (
            "blocked_deferred_transient_backend_failure"
        )
        merged = dict(review_row)
        merged["review_basis"] = _ordered_unique_strings(
            [
                *_as_list(review_row.get("review_basis", [])),
                "vlm_method_figure_review_deferred_transient_backend",
                *_as_list(vlm_review.get("review_basis", [])),
            ]
        )
        merged["review_mode"] = "codex_asset_vlm_deferred"
        merged["review_status"] = "blocked"
        merged["problems"] = _normalize_string_list(
            vlm_review.get("problems", [])
        ) or ["required_vlm_review_deferred_transient_backend_failure"]
        merged["revision_actions"] = [
            "Retry the deferred vision review when the reviewer/backend is available; "
            f"the generated {figure_id} asset remains unchanged and unapproved until "
            "that review succeeds."
        ]
        merged["supports_claim"] = False
        merged["vlm_review"] = deferred_vlm_review
        merged["vlm_review_deferred"] = True
        merged["vlm_review_deferred_reason"] = (
            "transient_backend_retry_exhausted"
        )
        merged["transient_review_warning"] = (
            "Required VLM review hit a retry-exhausted transient backend failure. "
            "The same asset should be re-reviewed without regeneration when the "
            "backend recovers."
        )
        return merged
    merged = dict(review_row)
    vlm_basis = [
        _as_text(item)
        for item in _as_list(vlm_review.get("review_basis", []))
        if _as_text(item)
    ]
    merged["review_basis"] = list(
        dict.fromkeys(
            [
                *[
                    _as_text(item)
                    for item in _as_list(review_row.get("review_basis", []))
                    if _as_text(item)
                ],
                *vlm_basis,
            ]
        )
    )
    merged["review_mode"] = "vlm_codex_asset"
    merged["review_status"] = _as_text(vlm_review.get("review_status", "blocked"))
    merged["problems"] = [
        _as_text(item)
        for item in _as_list(vlm_review.get("problems", []))
        if _as_text(item)
    ]
    merged["revision_actions"] = [
        _as_text(item)
        for item in _as_list(vlm_review.get("revision_actions", []))
        if _as_text(item)
    ]
    merged["preserve_strengths"] = [
        _as_text(item)
        for item in _as_list(vlm_review.get("preserve_strengths", []))
        if _as_text(item)
    ]
    merged["quality_scores"] = {
        key: _bounded_method_figure_quality_score(
            _as_dict(vlm_review.get("quality_scores", {})).get(key),
            default=1,
        )
        for key in METHOD_FIGURE_QUALITY_SCORE_KEYS
    }
    merged["overall_score"] = _bounded_method_figure_quality_score(
        vlm_review.get("overall_score"),
        default=1,
    )
    merged["visual_summary"] = _as_text(
        vlm_review.get("visual_summary", merged.get("visual_summary", ""))
    )
    merged["caption_match"] = _as_text(
        vlm_review.get("caption_match", merged.get("caption_match", "partial")),
        default="partial",
    )
    readability = _as_text(vlm_review.get("aaai_readability", ""), default="")
    if readability:
        merged["axis_readability"] = "clear" if readability == "clear" else "bad"
    merged["supports_claim"] = bool(vlm_review.get("approved", False)) and bool(
        review_row.get("claim_ids", [])
    )
    merged["vlm_review"] = vlm_review
    return merged


def _blocked_method_figure_generation_review_row(
    review_row: dict[str, Any],
    codex_result: dict[str, Any],
) -> dict[str, Any]:
    reason = _as_text(codex_result.get("reason", ""), default="codex_method_figure_failed")
    figure_id = _as_text(review_row.get("figure_id", ""))
    figure_label = figure_id.replace("_", " ") if figure_id else "managed image figure"
    merged = dict(review_row)
    basis = [
        *[
            _as_text(item)
            for item in _as_list(review_row.get("review_basis", []))
            if _as_text(item)
        ],
        "codex_generation_attempt",
        "asset_generation_failed",
        reason,
    ]
    merged["review_basis"] = list(dict.fromkeys(basis))
    merged["review_mode"] = "codex_asset"
    merged["review_status"] = "blocked"
    merged["problems"] = [reason]
    merged["revision_actions"] = [
        f"Regenerate the {figure_label} managed image after fixing the image generation failure."
    ]
    merged["visual_summary"] = ""
    merged["caption_match"] = "partial"
    merged["axis_readability"] = "na"
    merged["legend_readability"] = "na"
    merged["supports_claim"] = False
    return merged


def _replace_figure_review_row(
    figure_review_payload: dict[str, Any],
    *,
    figure_id: str,
    replacement_row: dict[str, Any],
) -> dict[str, Any]:
    payload = dict(figure_review_payload)
    rows: list[Any] = []
    replaced = False
    for row in _as_list(figure_review_payload.get("figure_reviews", [])):
        if isinstance(row, dict) and _as_text(row.get("figure_id", "")) == figure_id:
            rows.append(dict(replacement_row))
            replaced = True
        else:
            rows.append(row)
    if not replaced:
        rows.append(dict(replacement_row))
    payload["figure_reviews"] = rows
    return payload


def _method_figure_review_feedback(
    review_row: dict[str, Any],
    *,
    attempt_index: int,
) -> dict[str, Any]:
    vlm_review = _as_dict(review_row.get("vlm_review", {}))
    quality_scores = _as_dict(
        review_row.get("quality_scores", vlm_review.get("quality_scores", {}))
    )
    decision = _as_dict(vlm_review.get("decision", review_row.get("decision", {})))
    structured_issues = [
        {
            "family": _as_text(item.get("family", "")),
            "severity": _as_text(item.get("severity", "")).lower(),
            "evidence": _as_text(item.get("evidence", "")),
            "affected_region": _as_text(item.get("affected_region", "")),
            "revision_action": _as_text(item.get("revision_action", "")),
        }
        for item in _as_list(decision.get("issues", []))
        if isinstance(item, dict) and _as_text(item.get("family", ""))
    ]
    return {
        "attempt_index": int(attempt_index),
        "review_status": _as_text(review_row.get("review_status", "")),
        "issues": structured_issues,
        "problems": [
            _as_text(item)
            for item in _as_list(review_row.get("problems", []))
            if _as_text(item)
        ],
        "revision_actions": [
            _as_text(item)
            for item in _as_list(review_row.get("revision_actions", []))
            if _as_text(item)
        ],
        "preserve_strengths": [
            _as_text(item)
            for item in _as_list(
                review_row.get(
                    "preserve_strengths",
                    vlm_review.get("preserve_strengths", []),
                )
            )
            if _as_text(item)
        ],
        "quality_scores": {
            key: _bounded_method_figure_quality_score(
                quality_scores.get(key),
                default=1,
            )
            for key in METHOD_FIGURE_QUALITY_SCORE_KEYS
        },
        "overall_score": _bounded_method_figure_quality_score(
            review_row.get("overall_score", vlm_review.get("overall_score")),
            default=1,
        ),
        "hard_blocker_families": _normalize_string_list(
            decision.get("hard_blocker_families", [])
        ),
        "repairable_issue_families": _normalize_string_list(
            decision.get("repairable_issue_families", [])
        ),
        "failed_non_waivable_checks": _normalize_string_list(
            decision.get("failed_non_waivable_checks", [])
        ),
    }


def _method_figure_feedback_requires_fresh_api_generation(
    feedback: dict[str, Any],
) -> bool:
    topology_blockers = {
        "directed_flow_contradiction",
        "directed_flow_invariants_satisfied",
        "main_visual_argument_complete",
        "main_visual_argument_incomplete",
        "primary_flow_connector_missing",
    }
    observed = set(_normalize_string_list(feedback.get("hard_blocker_families", [])))
    observed.update(
        _normalize_string_list(feedback.get("repairable_issue_families", []))
    )
    observed.update(
        _normalize_string_list(feedback.get("failed_non_waivable_checks", []))
    )
    return bool(topology_blockers.intersection(observed)) and not (
        _method_figure_feedback_prefers_surgical_image_edit(feedback)
    )


def _method_figure_feedback_prefers_surgical_image_edit(
    feedback: dict[str, Any],
) -> bool:
    localized_flow_families = {
        "directed_flow_contradiction",
        "primary_flow_connector_missing",
        "main_visual_argument_incomplete",
    }
    flow_derived_check_families = {
        "scientific_content_consistent",
        "caption_claim_aligned",
        "directed_flow_invariants_satisfied",
        "main_visual_argument_complete",
    }
    flow_derived_issue_families = {
        "caption_or_claim_mismatch",
    }
    observed_issue_families = set(
        _normalize_string_list(feedback.get("hard_blocker_families", []))
    )
    observed_issue_families.update(
        _normalize_string_list(feedback.get("repairable_issue_families", []))
    )
    observed_failed_checks = set(
        _normalize_string_list(feedback.get("failed_non_waivable_checks", []))
    )
    observed = observed_issue_families.union(observed_failed_checks)
    if not localized_flow_families.intersection(observed_issue_families):
        return False
    if observed.difference(
        localized_flow_families
        .union(flow_derived_check_families)
        .union(flow_derived_issue_families)
    ):
        return False
    structured_issues = [
        item
        for item in _as_list(feedback.get("issues", []))
        if isinstance(item, dict) and _as_text(item.get("family", ""))
    ]
    if structured_issues:
        scoped_issues = [
            item
            for item in structured_issues
            if _as_text(item.get("severity", "")).lower() != "advisory"
        ]
        scoped_families = {
            _as_text(item.get("family", "")) for item in scoped_issues
        }
        affected_regions = {
            _as_text(item.get("affected_region", "")).lower()
            for item in scoped_issues
            if _as_text(item.get("affected_region", ""))
        }
        if not scoped_issues:
            return False
        if not localized_flow_families.intersection(scoped_families):
            return False
        if scoped_families.difference(
            localized_flow_families.union(flow_derived_issue_families)
        ):
            return False
        # Keep the edit operation local to one short route segment. Broader
        # structured scope belongs on the existing fresh-generation path.
        if len(scoped_issues) > 3 or len(affected_regions) > 3:
            return False
    quality_scores = _as_dict(feedback.get("quality_scores", {}))
    return all(
        _bounded_method_figure_quality_score(quality_scores.get(key), default=1) >= 3
        for key in (
            "information_density",
            "visual_hierarchy",
            "placement_readability",
        )
    )


def _load_existing_method_figure_review_feedback(paths: dict[str, Path]) -> dict[str, Any]:
    review_payload = _read_json(Path(paths["figure_review_path"]))
    review_row = _figure_review_row(
        review_payload,
        figure_id="main_method_overview",
    )
    if not review_row:
        return {}
    review_status = _as_text(review_row.get("review_status", ""))
    if _review_status_is_approved(review_status):
        return {}
    has_feedback = bool(
        [
            _as_text(item)
            for item in _as_list(review_row.get("problems", []))
            if _as_text(item)
        ]
        or [
            _as_text(item)
            for item in _as_list(review_row.get("revision_actions", []))
            if _as_text(item)
        ]
    )
    if not has_feedback:
        return {}
    prior_vlm_review = _as_dict(review_row.get("vlm_review", {}))
    if _method_figure_vlm_review_unavailable_before_judgment(prior_vlm_review):
        return {}
    return _method_figure_review_feedback(
        review_row,
        attempt_index=int(prior_vlm_review.get("vlm_retry_attempt_count", 0) or 0),
    )


def _method_figure_prompt_delta(feedback: dict[str, Any]) -> dict[str, Any]:
    if not feedback:
        return {
            "applied": False,
            "source_attempt_index": 0,
            "problem_count": 0,
            "revision_action_count": 0,
        }
    return {
        "applied": True,
        "source_attempt_index": int(feedback.get("attempt_index", 0) or 0),
        "problem_count": len(
            [
                _as_text(item)
                for item in _as_list(feedback.get("problems", []))
                if _as_text(item)
            ]
        ),
        "revision_action_count": len(
            [
                _as_text(item)
                for item in _as_list(feedback.get("revision_actions", []))
                if _as_text(item)
            ]
        ),
    }


def _apply_method_figure_review_feedback(
    paper_figure_data_payload: dict[str, Any],
    feedback: dict[str, Any],
) -> dict[str, Any]:
    payload = dict(paper_figure_data_payload)
    codex_main = _as_dict(payload.get("codex_managed_main_figure", {}))
    prior_feedback = _as_dict(codex_main.get("review_feedback", {}))
    updated_feedback = dict(feedback)
    if _local_method_figure_needs_branch_graph(paper_figure_data_payload):
        updated_feedback["preserve_branch_graph"] = True
        prior_context = _as_dict(
            prior_feedback.get("preserved_graph_context", {})
        )
        updated_feedback["preserved_graph_context"] = {
            key: _ordered_unique_strings(
                [
                    *_as_list(prior_context.get(key, [])),
                    *_as_list(prior_feedback.get(key, [])),
                ]
            )
            for key in ("problems", "revision_actions")
        }
    codex_main["review_feedback"] = updated_feedback
    payload["codex_managed_main_figure"] = codex_main
    return payload


def _write_codex_method_figure_status_with_review_attempts(
    *,
    paths: dict[str, Path],
    codex_result: dict[str, Any],
    review_attempts: list[dict[str, Any]],
) -> None:
    status_path = Path(paths["codex_method_figure_status_path"])
    status_payload = _read_json(status_path)
    if not status_payload:
        status_payload = dict(codex_result)
    max_repair_attempts = _method_figure_review_max_repair_attempts()
    max_total_attempts = 1 + max_repair_attempts
    status_payload["review_retry_schema_version"] = (
        "paper_stage_v2_codex_method_figure_review_retry_v1"
    )
    status_payload["review_retry_initial_attempts"] = 1
    status_payload["review_retry_max_repair_attempts"] = max_repair_attempts
    status_payload["review_retry_max_total_attempts"] = max_total_attempts
    status_payload["review_retry_max_attempts"] = max_total_attempts
    status_payload["review_retry_attempt_count"] = len(review_attempts)
    status_payload["review_retry_attempts"] = list(review_attempts)
    selected_attempt = next(
        (
            attempt
            for attempt in review_attempts
            if bool(attempt.get("selected_for_output", False))
        ),
        review_attempts[-1] if review_attempts else {},
    )
    status_payload["review_retry_final_status"] = _as_text(
        _as_dict(selected_attempt).get("review_status", "")
    )
    atomic_write_json(status_path, status_payload, ensure_ascii=False, indent=2)


def _run_codex_method_figure_review_retry_loop(
    *,
    paths: dict[str, Path],
    paper_figure_data_payload: dict[str, Any],
) -> tuple[
    dict[str, Any],
    dict[str, Any],
    dict[str, Any],
    dict[str, Any],
    list[dict[str, Any]],
]:
    current_payload = dict(paper_figure_data_payload)
    final_codex_result: dict[str, Any] = {}
    final_manifest_payload: dict[str, Any] = {}
    final_review_payload: dict[str, Any] = {}
    review_attempts: list[dict[str, Any]] = []
    candidate_records: list[dict[str, Any]] = []
    previous_hard_blocker_families: set[str] = set()
    main_spec = next(
        (
            item
            for item in _codex_managed_image_figure_specs(current_payload)
            if _as_text(item.get("figure_id", "")) == "main_method_overview"
        ),
        _as_dict(current_payload.get("codex_managed_main_figure", {})),
    )
    reusable_initial_result = _load_reusable_managed_image_candidate(
        paths=paths,
        paper_figure_data_payload=current_payload,
        spec=main_spec,
    )
    feedback: dict[str, Any] = _load_existing_method_figure_review_feedback(paths)
    prior_non_waivable_blocker_history = _review_row_has_non_waivable_blocker(
        feedback
    )
    pending_image_edit_source_path: Path | None = None
    pending_image_edit_source_record: dict[str, Any] = {}
    existing_png_path = Path(paths["main_method_figure_png_path"])
    existing_codex_main = _as_dict(
        current_payload.get("codex_managed_main_figure", {})
    )
    existing_asset_backend = _as_text(
        existing_codex_main.get("asset_generation_backend", "")
    )
    existing_image_edit_eligible = _method_figure_image_edit_retry_is_eligible(
        feedback=feedback,
        source_image_path=existing_png_path,
        asset_generation_backend=existing_asset_backend,
    )
    if existing_image_edit_eligible:
        pending_image_edit_source_path = existing_png_path
        pending_image_edit_source_record = _method_figure_asset_record(paths)
    direct_regeneration_required = (
        bool(feedback)
        and existing_png_path.exists()
        and existing_png_path.is_file()
        and existing_asset_backend == "direct_image_generation"
        and not existing_image_edit_eligible
    )
    image_edit_retry_attempted = False
    direct_regeneration_after_edit_retry_attempted = False
    max_repair_attempts = _method_figure_review_max_repair_attempts()
    max_total_attempts = 1 + max_repair_attempts
    image_backend_configured = bool(
        _as_text(getattr(PaperConfig, "MULTIMODAL_METHOD_FIGURE_IMAGE_MODEL", ""))
    )
    _reset_method_figure_attempt_snapshot_dir(paths)
    force_local_redraw = (
        bool(feedback)
        and pending_image_edit_source_path is None
        and not direct_regeneration_required
        and not image_backend_configured
    )

    for attempt_index in range(1, max_total_attempts + 1):
        if feedback:
            current_payload = _apply_method_figure_review_feedback(
                current_payload,
                feedback,
            )
        if attempt_index == 1 and reusable_initial_result:
            codex_result = reusable_initial_result
            reusable_initial_result = {}
        elif (
            feedback
            and pending_image_edit_source_path is not None
            and not _method_figure_feedback_requires_fresh_api_generation(feedback)
        ):
            codex_result = _invoke_method_figure_image_edit_retry(
                paths=paths,
                paper_figure_data_payload=current_payload,
                source_image_path=pending_image_edit_source_path,
                source_asset_record=pending_image_edit_source_record,
                reason="method_figure_vlm_review_blocked_image_edit_retry",
            )
            image_edit_retry_attempted = True
        elif feedback and _method_figure_feedback_requires_fresh_api_generation(feedback):
            codex_result = _invoke_codex_method_figure(
                paths=paths,
                paper_figure_data_payload=current_payload,
                allow_local_redraw_on_image_failure=False,
            )
        elif force_local_redraw:
            codex_result = _invoke_local_method_figure_redraw(
                paths=paths,
                paper_figure_data_payload=current_payload,
                reason="method_figure_vlm_review_blocked_local_redraw",
            )
        else:
            is_final_review_attempt = attempt_index >= max_total_attempts
            suppress_local_redraw = (
                image_backend_configured
                and image_edit_retry_attempted
                and not direct_regeneration_after_edit_retry_attempted
                and not is_final_review_attempt
            )
            codex_result = _invoke_codex_method_figure(
                paths=paths,
                paper_figure_data_payload=current_payload,
                allow_local_redraw_on_image_failure=not suppress_local_redraw,
            )
            if suppress_local_redraw:
                direct_regeneration_after_edit_retry_attempted = True
        force_local_redraw = False
        current_payload = _apply_codex_method_figure_result(
            current_payload,
            codex_result,
        )
        atomic_write_json(
            paths["paper_figure_data_path"],
            current_payload,
            ensure_ascii=False,
            indent=2,
        )

        render_default_package_figures(Path(paths["project_dir"]))
        figure_manifest_payload = _read_json(paths["figure_manifest_path"])
        figure_review_payload = _read_json(paths["figure_review_path"])
        review_row = _figure_review_row(
            figure_review_payload,
            figure_id="main_method_overview",
        )
        if bool(codex_result.get("success", False)):
            asset_record = _method_figure_asset_record(paths)
            asset_snapshot = _snapshot_method_figure_attempt_assets(
                paths=paths,
                attempt_index=attempt_index,
                asset_generation_backend=_as_text(
                    codex_result.get("asset_generation_backend", "")
                ),
            )
        else:
            asset_record = {}
            asset_snapshot = {
                "attempt_index": attempt_index,
                "asset_generation_backend": _as_text(
                    codex_result.get("asset_generation_backend", "")
                ),
                "snapshot_skipped_reason": "codex_generation_failed_before_asset_snapshot",
            }
        if bool(codex_result.get("success", False)):
            vlm_review = _run_method_figure_vlm_review(
                paths=paths,
                paper_figure_data_payload=current_payload,
                review_row=review_row,
                attempt_index=attempt_index,
                asset_record=asset_record,
            )
        else:
            vlm_review = {
                "schema_version": "paper_stage_v2_method_figure_vlm_review_v1",
                "attempted": False,
                "model": _method_figure_vlm_model(),
                "required": _method_figure_vlm_required(),
                "review_status": "skipped",
                "approved": None,
                "review_basis": ["method_figure_generation_failed_before_vlm_review"],
                "problems": [],
                "revision_actions": [],
            }
            review_row = _blocked_method_figure_generation_review_row(
                review_row,
                codex_result,
            )
            figure_review_payload = _replace_figure_review_row(
                figure_review_payload,
                figure_id="main_method_overview",
                replacement_row=review_row,
            )
            atomic_write_json(
                paths["figure_review_path"],
                figure_review_payload,
                ensure_ascii=False,
                indent=2,
            )
        if bool(codex_result.get("success", False)) and not bool(
            vlm_review.get("attempted", False)
        ):
            skipped_vlm_review = dict(vlm_review)
            vlm_review = _blocked_method_figure_vlm_review(
                reason="method_figure_vlm_review_required_for_generated_asset",
                model=_as_text(vlm_review.get("model", _method_figure_vlm_model())),
                required=True,
                revision_actions=[
                    "Configure and run a vision-capable Method figure reviewer "
                    "before approving generated, image-edited, or fallback main method figure assets."
                ],
            )
            vlm_review["skipped_vlm_review"] = skipped_vlm_review
        if bool(vlm_review.get("attempted", False)):
            review_row = _merge_method_figure_vlm_review_row(review_row, vlm_review)
            figure_review_payload = _replace_figure_review_row(
                figure_review_payload,
                figure_id="main_method_overview",
                replacement_row=review_row,
            )
            atomic_write_json(
                paths["figure_review_path"],
                figure_review_payload,
                ensure_ascii=False,
                indent=2,
            )
        review_status = _as_text(review_row.get("review_status", "missing_review"))
        review_approved = _review_status_is_approved(review_status)
        attempt_record = {
            "attempt_index": attempt_index,
            "prompt_path": str(paths["codex_method_figure_prompt_path"]),
            "prompt_sha256": _file_sha256(Path(paths["codex_method_figure_prompt_path"])),
            "codex_success": bool(codex_result.get("success", False)),
            "codex_reason": _as_text(codex_result.get("reason", "")),
            "asset_generation_backend": _as_text(
                codex_result.get("asset_generation_backend", "")
            ),
            "asset_paths": {
                key: _as_text(codex_result.get(key, ""))
                for key in ("png_path", "svg_path")
                if _as_text(codex_result.get(key, ""))
            },
            "asset_record": asset_record,
            "asset_hashes": {
                asset_key: _as_text(_as_dict(record).get("sha256", ""))
                for asset_key, record in asset_record.items()
                if isinstance(record, dict)
                and _as_text(_as_dict(record).get("sha256", ""))
            },
            "asset_snapshot": asset_snapshot,
            "review_checklist": METHOD_FIGURE_REVIEW_CHECKLIST,
            "prompt_delta": _method_figure_prompt_delta(feedback),
            "review_status": review_status,
            "review_approved": review_approved,
            "review_mode": _as_text(review_row.get("review_mode", "")),
            "review_basis": [
                _as_text(item)
                for item in _as_list(review_row.get("review_basis", []))
                if _as_text(item)
            ],
            "problems": [
                _as_text(item)
                for item in _as_list(review_row.get("problems", []))
                if _as_text(item)
            ],
            "revision_actions": [
                _as_text(item)
                for item in _as_list(review_row.get("revision_actions", []))
                if _as_text(item)
            ],
            "vlm_review": vlm_review,
            **_managed_image_call_telemetry(
                codex_result=codex_result,
                vlm_review=vlm_review,
                attempt_index=attempt_index,
            ),
        }
        if feedback:
            attempt_record["review_feedback_applied"] = feedback
        review_attempts.append(attempt_record)
        final_codex_result = codex_result
        final_manifest_payload = figure_manifest_payload
        final_review_payload = figure_review_payload
        generation_runner_result = _as_dict(
            codex_result.get("image_runner_result", {})
        )
        if not generation_runner_result:
            generation_runner_result = _as_dict(codex_result.get("runner_result", {}))
        if (
            not bool(codex_result.get("success", False))
            and _as_text(codex_result.get("asset_generation_backend", ""))
            == "direct_image_generation"
            and _method_figure_image_failure_should_stop_size_retry(
                generation_runner_result
            )
        ):
            if (
                _image_backend_failure_is_transient(generation_runner_result)
                and attempt_index < max_total_attempts
            ):
                attempt_record["retry_reason"] = (
                    "transient_generation_backend_failure_before_vlm"
                )
                continue
            attempt_record["stop_reason"] = (
                "generation_transport_or_provider_failure_before_vlm"
            )
            break
        if (
            not bool(codex_result.get("success", False))
            and _as_text(codex_result.get("asset_generation_backend", ""))
            == "direct_image_edit_retry"
        ):
            edit_runner_result = _as_dict(codex_result.get("runner_result", {}))
            if not edit_runner_result:
                edit_runner_result = _as_dict(
                    codex_result.get("image_runner_result", {})
                )
            edit_execution_status = _as_text(
                edit_runner_result.get("execution_status", "")
            ).lower()
            if (
                attempt_index < max_total_attempts
                and edit_execution_status in {"failed", "request_error"}
                and _image_backend_failure_is_transient(edit_runner_result)
            ):
                attempt_record["retry_reason"] = (
                    "transient_image_edit_backend_failure_preserve_best_api_candidate"
                )
                continue
            attempt_record["stop_reason"] = (
                "image_edit_failure_preserve_best_api_candidate"
            )
            break
        if bool(codex_result.get("success", False)):
            quality_rank = _managed_image_candidate_quality_rank(
                review_row=review_row,
                codex_result=codex_result,
                attempt_index=attempt_index,
            )
            attempt_record["quality_rank"] = list(quality_rank)
            candidate_records.append(
                {
                    "figure_id": "main_method_overview",
                    "attempt_index": attempt_index,
                    "quality_rank": quality_rank,
                    "snapshot": copy.deepcopy(asset_snapshot),
                    "codex_result": copy.deepcopy(codex_result),
                    "review_row": copy.deepcopy(review_row),
                    "vlm_review": copy.deepcopy(vlm_review),
                    "paper_figure_data_payload": copy.deepcopy(current_payload),
                    "figure_manifest_payload": copy.deepcopy(figure_manifest_payload),
                    "figure_review_payload": copy.deepcopy(figure_review_payload),
                }
            )
        if review_approved:
            break
        if _method_figure_vlm_review_unavailable_before_judgment(vlm_review):
            break
        current_hard_blocker_families = set(
            _normalize_string_list(
                _as_dict(vlm_review.get("decision", {})).get(
                    "hard_blocker_families",
                    [],
                )
            )
        )
        next_feedback = _method_figure_review_feedback(
            review_row,
            attempt_index=attempt_index,
        )
        snapshot_png = _as_dict(asset_snapshot.get("png", {}))
        snapshot_png_path = Path(_as_text(snapshot_png.get("absolute_path", "")))
        asset_generation_backend = _as_text(
            codex_result.get("asset_generation_backend", "")
        )
        image_edit_eligible = _method_figure_image_edit_retry_is_eligible(
            feedback=next_feedback,
            source_image_path=snapshot_png_path,
            asset_generation_backend=asset_generation_backend,
        )
        allow_surgical_operation_transition = bool(
            attempt_index < max_total_attempts
            and not image_edit_retry_attempted
            and image_edit_eligible
            and _method_figure_feedback_prefers_surgical_image_edit(next_feedback)
        )
        if (
            previous_hard_blocker_families
            and current_hard_blocker_families
            and previous_hard_blocker_families.intersection(
                current_hard_blocker_families
            )
            and not allow_surgical_operation_transition
            and _visual_gate_repeated_blocker_should_stop(
                attempt_index=attempt_index,
                max_total_attempts=max_total_attempts,
            )
        ):
            attempt_record["stop_reason"] = "repeated_non_waivable_blocker_family"
            break
        if allow_surgical_operation_transition:
            attempt_record["operation_transition"] = (
                "fresh_generation_to_surgical_image_edit"
            )
        previous_hard_blocker_families = current_hard_blocker_families
        if bool(codex_result.get("success", False)) or not feedback:
            feedback = next_feedback
        vlm_blocked = (
            bool(vlm_review.get("attempted", False))
            and _as_text(vlm_review.get("review_status", "")) == "blocked"
            and not bool(vlm_review.get("approved", False))
        )
        if image_edit_eligible:
            pending_image_edit_source_path = snapshot_png_path
            pending_image_edit_source_record = {
                "png": snapshot_png,
                "source_attempt_index": attempt_index,
                "source_review_status": review_status,
                "source_asset_generation_backend": asset_generation_backend,
            }
            force_local_redraw = False
        else:
            pending_image_edit_source_path = None
            pending_image_edit_source_record = {}
            force_local_redraw = (
                asset_generation_backend == "local_structured_svg_fallback"
                and vlm_blocked
            ) or (
                bool(image_edit_retry_attempted)
                and (
                    not image_backend_configured
                    or direct_regeneration_after_edit_retry_attempted
                )
            )
        if bool(vlm_review.get("attempted", False)) and not bool(
            vlm_review.get("retryable", True)
        ):
            break

    if candidate_records:
        selected_attempt_count = len(review_attempts)
        selected = _select_best_managed_image_candidate(
            candidate_records,
            figure_id="main_method_overview",
            attempt_count=selected_attempt_count,
            max_total_attempts=max_total_attempts,
            known_non_waivable_blocker_history=(
                prior_non_waivable_blocker_history
            ),
        )
        selected_attempt_index = int(selected.get("attempt_index", 0) or 0)
        selected["review_attempt_count"] = selected_attempt_count
        selected_review_row = _as_dict(selected.get("review_row", {}))
        selected_review_status = _as_text(selected_review_row.get("review_status", ""))
        selected_vlm_review = _as_dict(selected_review_row.get("vlm_review", {}))
        for attempt in review_attempts:
            attempt["selected_for_output"] = (
                int(attempt.get("attempt_index", 0) or 0)
                == selected_attempt_index
            )
            if attempt["selected_for_output"] and _review_status_is_approved(
                selected_review_status
            ):
                attempt["quality_rank"] = list(selected.get("quality_rank", ()))
                attempt["review_status"] = selected_review_status
                attempt["review_approved"] = True
                attempt["vlm_review"] = copy.deepcopy(selected_vlm_review)
                if isinstance(selected_review_row.get("exhaustion_resolution"), dict):
                    attempt["exhaustion_resolution"] = copy.deepcopy(
                        selected_review_row["exhaustion_resolution"]
                    )
        current_payload = copy.deepcopy(
            _as_dict(selected.get("paper_figure_data_payload", {}))
        )
        final_review_payload = copy.deepcopy(
            _as_dict(selected.get("figure_review_payload", {}))
        )
        final_manifest_payload = copy.deepcopy(
            _as_dict(selected.get("figure_manifest_payload", {}))
        )
        final_codex_result = copy.deepcopy(
            _as_dict(selected.get("codex_result", {}))
        )
        final_codex_result["selected_for_output"] = True
        final_codex_result["selected_attempt_index"] = selected_attempt_index
        final_codex_result["candidate_selection_policy"] = (
            "best_reviewed_candidate_non_regression"
        )
        _restore_selected_managed_image_candidate(
            paths=paths,
            spec=main_spec,
            candidate=selected,
        )
    final_codex_result = dict(final_codex_result)
    final_codex_result["review_retry_attempts"] = list(review_attempts)
    final_codex_result["review_retry_attempt_count"] = len(review_attempts)
    final_codex_result["review_retry_initial_attempts"] = 1
    final_codex_result["review_retry_max_repair_attempts"] = max_repair_attempts
    final_codex_result["review_retry_max_total_attempts"] = max_total_attempts
    final_codex_result["review_retry_max_attempts"] = max_total_attempts
    final_codex_result["review_retry_final_status"] = (
        _as_text(
            _as_dict(
                _figure_review_row(
                    final_review_payload,
                    figure_id="main_method_overview",
                )
            ).get("review_status", "")
        )
    )
    _write_codex_method_figure_status_with_review_attempts(
        paths=paths,
        codex_result=final_codex_result,
        review_attempts=review_attempts,
    )
    return (
        current_payload,
        final_codex_result,
        final_manifest_payload,
        final_review_payload,
        review_attempts,
    )


def _figure_manifest_rows_by_id(
    figure_manifest_payload: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    rows: dict[str, dict[str, Any]] = {}
    for item in _as_list(figure_manifest_payload.get("render_log", [])):
        if not isinstance(item, dict):
            continue
        figure_id = _as_text(item.get("figure_id", ""))
        if figure_id:
            rows[figure_id] = item
    return rows


def _iter_local_visual_specs(
    paper_figure_data_payload: dict[str, Any],
) -> list[dict[str, Any]]:
    specs: list[dict[str, Any]] = []
    for key in (
        "main_figure_specs",
        "appendix_figure_specs",
        "main_table_specs",
        "appendix_table_specs",
    ):
        for spec in _as_list(paper_figure_data_payload.get(key, [])):
            if isinstance(spec, dict):
                specs.append(spec)
    return specs


def _normalize_codex_managed_image_figure_spec(spec: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(spec, dict):
        return {}
    figure_id = _as_text(spec.get("figure_id", ""))
    if not figure_id:
        return {}
    role = _as_text(spec.get("role", "main"), default="main")
    section_key = _as_text(spec.get("section_key", role), default=role)
    allowed_locations = [
        _as_text(item)
        for item in _as_list(spec.get("allowed_locations", []))
        if _as_text(item)
    ]
    if not allowed_locations and section_key:
        allowed_locations = [section_key]
    normalized = dict(spec)
    normalized.update(
        {
            "figure_id": figure_id,
            "filename_png": _as_text(
                spec.get("filename_png", ""),
                default=f"{figure_id}.png",
            ),
            "filename_svg": _as_text(
                spec.get("filename_svg", ""),
                default=f"{figure_id}.svg",
            ),
            "artifact_kind": _as_text(spec.get("artifact_kind", "figure"), default="figure"),
            "role": role,
            "section_key": section_key,
            "allowed_locations": allowed_locations,
            "prompt_kind": _as_text(spec.get("prompt_kind", figure_id), default=figure_id),
            "title": _as_text(
                spec.get("title", ""),
                default=figure_id.replace("_", " ").title(),
            ),
            "claim_ids": [
                _as_text(item)
                for item in _as_list(spec.get("claim_ids", []))
                if _as_text(item)
            ],
            "source_evidence_ids": [
                _as_text(item)
                for item in _as_list(spec.get("source_evidence_ids", []))
                if _as_text(item)
            ],
            "caption_intent": _as_text(spec.get("caption_intent", "")),
            "visual_summary": _as_text(spec.get("visual_summary", "")),
        }
    )
    return normalized


def _codex_managed_image_figure_specs(
    paper_figure_data_payload: dict[str, Any],
) -> list[dict[str, Any]]:
    raw_specs = (
        _as_list(paper_figure_data_payload.get("codex_managed_image_figures", []))
        if isinstance(paper_figure_data_payload.get("codex_managed_image_figures", []), list)
        else []
    )
    if not raw_specs:
        legacy_spec = _as_dict(
            paper_figure_data_payload.get("codex_managed_main_figure", {})
        )
        raw_specs = [legacy_spec] if legacy_spec else []
    specs: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for raw_spec in raw_specs:
        if not isinstance(raw_spec, dict):
            continue
        spec = _normalize_codex_managed_image_figure_spec(raw_spec)
        figure_id = _as_text(spec.get("figure_id", ""))
        if not figure_id or figure_id in seen_ids:
            continue
        seen_ids.add(figure_id)
        specs.append(spec)
    return specs


def _codex_managed_image_figure_paths(
    paths: dict[str, Path],
    spec: dict[str, Any],
) -> dict[str, Path]:
    figure_id = _as_text(spec.get("figure_id", ""))
    if figure_id == "main_method_overview":
        return {
            **paths,
            "codex_method_figure_prompt_path": Path(
                paths["codex_method_figure_prompt_path"]
            ),
            "codex_method_figure_output_path": Path(
                paths["codex_method_figure_output_path"]
            ),
            "codex_method_figure_status_path": Path(
                paths["codex_method_figure_status_path"]
            ),
            "main_method_figure_png_path": Path(paths["main_method_figure_png_path"]),
            "main_method_figure_svg_path": Path(paths["main_method_figure_svg_path"]),
            "codex_managed_image_response_path": (
                Path(paths["render_dir"]) / "codex_method_figure_image_response.json"
            ),
        }
    safe_id = re.sub(r"[^A-Za-z0-9_.-]+", "_", figure_id).strip("_") or "managed_image"
    filename_png = _as_text(spec.get("filename_png", ""), default=f"{safe_id}.png")
    filename_svg = _as_text(spec.get("filename_svg", ""), default=f"{safe_id}.svg")
    return {
        **paths,
        "codex_method_figure_prompt_path": (
            Path(paths["inputs_dir"]) / f"codex_managed_image_{safe_id}_prompt.txt"
        ),
        "codex_method_figure_output_path": (
            Path(paths["render_dir"]) / f"codex_managed_image_{safe_id}_output.json"
        ),
        "codex_method_figure_status_path": (
            Path(paths["render_dir"]) / f"codex_managed_image_{safe_id}_status.json"
        ),
        "main_method_figure_png_path": Path(paths["figures_dir"]) / filename_png,
        "main_method_figure_svg_path": Path(paths["figures_dir"]) / filename_svg,
        "codex_managed_image_response_path": (
            Path(paths["render_dir"]) / f"codex_managed_image_{safe_id}_image_response.json"
        ),
    }


def _managed_image_local_fallback_enabled() -> bool:
    return bool(
        getattr(
            PaperConfig,
            "MULTIMODAL_MANAGED_IMAGE_ALLOW_LOCAL_FALLBACK",
            False,
        )
    )


def _load_reusable_managed_image_candidate(
    *,
    paths: dict[str, Path],
    paper_figure_data_payload: dict[str, Any],
    spec: dict[str, Any],
) -> dict[str, Any]:
    spec_paths = _codex_managed_image_figure_paths(paths, spec)
    status_path = Path(spec_paths["codex_method_figure_status_path"])
    prior_status = _read_json(status_path)
    prior_status_success = bool(prior_status.get("success", False))
    prior_backend = _as_text(prior_status.get("asset_generation_backend", ""))
    image_backend_configured = bool(
        _as_text(getattr(PaperConfig, "MULTIMODAL_METHOD_FIGURE_IMAGE_MODEL", ""))
    )
    if (
        image_backend_configured
        and not _managed_image_local_fallback_enabled()
        and prior_backend not in METHOD_FIGURE_PNG_ONLY_BACKENDS
    ):
        return {}
    png_path = Path(spec_paths["main_method_figure_png_path"])
    layout_profile = _managed_image_figure_layout_profile(spec)
    validation_error, image_metadata = _validate_method_figure_png_asset(
        png_path,
        layout_profile=layout_profile,
    )
    if validation_error:
        return {}
    asset_record = _method_figure_asset_record(spec_paths)
    current_cache_metadata = _method_figure_review_cache_metadata(
        paper_figure_data_payload=paper_figure_data_payload,
        spec=spec,
        asset_record=asset_record,
        configured_model=_method_figure_vlm_model(),
        client_model="",
    )
    cached_review = _as_dict(prior_status.get("vlm_review", {}))
    cached_metadata = _as_dict(cached_review.get("review_cache", {}))
    cached_review_compatibility_sha = _as_text(
        cached_metadata.get("asset_compatibility_sha256", "")
    )
    cached_asset_compatibility_matches = bool(
        cached_review_compatibility_sha
        and cached_review_compatibility_sha
        == _as_text(current_cache_metadata.get("asset_compatibility_sha256", ""))
    )
    cached_asset_matches = bool(
        cached_asset_compatibility_matches
        and _as_text(cached_metadata.get("asset_sha256", ""))
        == _as_text(current_cache_metadata.get("asset_sha256", ""))
    )
    selected_snapshot = _as_dict(
        _as_dict(prior_status.get("candidate_selection", {})).get("snapshot", {})
    )
    selected_png = _as_dict(selected_snapshot.get("png", {}))
    prior_runner_result = _as_dict(prior_status.get("runner_result", {}))
    prior_asset_proof = bool(
        prior_status_success
        or (
            prior_backend in METHOD_FIGURE_PNG_ONLY_BACKENDS
            and (
                _as_text(prior_status.get("png_path", ""))
                or bool(prior_runner_result.get("final_output_present", False))
                or _as_text(cached_metadata.get("asset_sha256", ""))
                or _as_text(selected_png.get("sha256", ""))
            )
        )
    )
    if not prior_asset_proof:
        return {}
    review_unavailable = _method_figure_vlm_review_unavailable_before_judgment(
        cached_review
    )
    unavailable_snapshot_matches = bool(
        review_unavailable
        and cached_asset_compatibility_matches
        and _as_text(selected_png.get("sha256", ""))
        and _as_text(selected_png.get("sha256", ""))
        == _as_text(current_cache_metadata.get("asset_sha256", ""))
    )
    # Legacy reviewer-unavailable statuses may not contain candidate_selection.snapshot.
    # The review cache asset SHA is still a cryptographic proof for reusing the
    # raster, but it never makes the failed review itself reusable.
    cached_review_asset_sha = _as_text(cached_metadata.get("asset_sha256", ""))
    unavailable_review_cache_matches = bool(
        review_unavailable
        and cached_asset_compatibility_matches
        and cached_review_asset_sha
        == _as_text(current_cache_metadata.get("asset_sha256", ""))
    )
    unavailable_asset_matches = (
        unavailable_snapshot_matches or unavailable_review_cache_matches
    )
    if not cached_asset_matches and not unavailable_asset_matches:
        return {}
    output_payload = _read_json(Path(spec_paths["codex_method_figure_output_path"]))
    project_dir = Path(paths["project_dir"])
    result = copy.deepcopy(prior_status)
    result.update(
        {
            "success": True,
            "reason": "managed_image_asset_reused_before_generation",
            "reused_asset_candidate": True,
            "reused_from_failed_status": not prior_status_success,
            "cache_candidate_source_status_path": str(status_path),
            "asset_generation_backend": _as_text(
                prior_backend,
                default="direct_image_generation",
            ),
            "png_path": _relative_to(project_dir, png_path),
            "runner_result": {
                "schema_version": "paper_stage_v2_reused_managed_image_result_v1",
                "execution_backend": "reused_existing_asset",
                "schema_valid": True,
                "final_output_present": True,
                "execution_status": "reused",
                "attempts": [],
                "image_metadata": image_metadata,
            },
            "image_post_count": 0,
            "edit_post_count": 0,
            "logical_candidate_count": 0,
        }
    )
    if output_payload:
        result["output_payload"] = output_payload
    return result


def _managed_image_attempt_snapshot_dir(
    *,
    paths: dict[str, Path],
    figure_id: str,
    reset: bool = False,
) -> Path:
    project_dir = Path(paths["project_dir"]).resolve()
    render_dir = Path(paths["render_dir"]).resolve()
    safe_id = re.sub(r"[^A-Za-z0-9_.-]+", "_", figure_id).strip("_") or "managed_image"
    snapshot_dir = render_dir / "managed_image_attempts" / safe_id
    resolved_snapshot_dir = snapshot_dir.resolve()
    if (
        project_dir not in (resolved_snapshot_dir, *resolved_snapshot_dir.parents)
        or render_dir not in (resolved_snapshot_dir, *resolved_snapshot_dir.parents)
    ):
        raise RuntimeError("managed_image_attempt_snapshot_dir_outside_render_dir")
    try:
        if reset and snapshot_dir.exists():
            if snapshot_dir.is_dir():
                shutil.rmtree(snapshot_dir)
            else:
                snapshot_dir.unlink()
        snapshot_dir.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        raise RuntimeError(
            f"managed_image_attempt_snapshot_dir_prepare_failed: {exc}"
        ) from exc
    return snapshot_dir


def _snapshot_managed_image_attempt_artifacts(
    *,
    paths: dict[str, Path],
    spec: dict[str, Any],
    attempt_index: int,
    asset_generation_backend: str,
) -> dict[str, Any]:
    figure_id = _as_text(spec.get("figure_id", ""), default="managed_image")
    spec_paths = _codex_managed_image_figure_paths(paths, spec)
    project_dir = Path(paths["project_dir"])
    snapshot_dir = _managed_image_attempt_snapshot_dir(
        paths=paths,
        figure_id=figure_id,
    )
    backend_slug = re.sub(
        r"[^A-Za-z0-9_]+",
        "_",
        _as_text(asset_generation_backend, default="asset"),
    ).strip("_") or "asset"
    records: dict[str, Any] = {
        "snapshot_dir": _relative_to(project_dir, snapshot_dir),
        "attempt_index": int(attempt_index),
        "asset_generation_backend": backend_slug,
    }
    artifact_paths = {
        "png": Path(spec_paths["main_method_figure_png_path"]),
        "svg": Path(spec_paths["main_method_figure_svg_path"]),
        "prompt": Path(spec_paths["codex_method_figure_prompt_path"]),
        "output": Path(spec_paths["codex_method_figure_output_path"]),
        "image_response": Path(spec_paths["codex_managed_image_response_path"]),
    }
    for artifact_key, source_path in artifact_paths.items():
        if not source_path.exists() or not source_path.is_file():
            continue
        suffix = source_path.suffix or ".bin"
        snapshot_path = snapshot_dir / (
            f"attempt_{attempt_index:02d}_{backend_slug}_{artifact_key}{suffix}"
        )
        try:
            shutil.copy2(source_path, snapshot_path)
        except Exception as exc:
            records.setdefault("errors", []).append(
                {
                    "artifact_key": artifact_key,
                    "source_path": str(source_path),
                    "snapshot_path": str(snapshot_path),
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )
            continue
        records[artifact_key] = {
            "path": _relative_to(project_dir, snapshot_path),
            "absolute_path": str(snapshot_path),
            "source_path": str(source_path),
            "sha256": _file_sha256(snapshot_path),
            "bytes": int(snapshot_path.stat().st_size),
        }
    return records


def _build_managed_image_figure_image_prompt(
    *,
    paper_figure_data_payload: dict[str, Any],
    spec: dict[str, Any],
) -> str:
    figure_id = _as_text(spec.get("figure_id", ""))
    prompt_kind = _as_text(spec.get("prompt_kind", figure_id), default=figure_id)
    palette = [
        _as_text(item)
        for item in _as_list(spec.get("palette", paper_figure_data_payload.get("palette", [])))[:8]
        if _as_text(item)
    ]
    if prompt_kind == "prior_method_limitations":
        intent = (
            "Create a 1:1 square, single-column AAAI-style motivation schematic "
            "for the first-page right-column top placement. Build a compact scientific "
            "argument, not a generic limitation icon or a reduced method-flow chart. First "
            "analyze the Brief and infer one grounded story: what the relevant existing "
            "approach family observes or assumes, which scientific context or relation it "
            "misses, and what failure mode or constraint follows. Keep the proposed method "
            "and its architecture out of this image; this motivation figure should establish the old-method "
            "limitation before the paper introduces its solution. This is a semantic contract, not a prescribed node-and-arrow "
            "template. Choose the visual objects, short labels, grouping, and connectors from "
            "the current run's hypothesis and claims. If the evidence is insufficient for a "
            "specific object, stay abstract instead of inventing scientific content. "
            "Calibrate the craft to strong AAAI technical figures: task-specific scientific "
            "glyphs, moderate information density, clear hierarchy, coherent grouping, thin "
            "vector strokes, restrained accent colors, and labels that name technical ideas "
            "rather than slogans. Use a pure white outer paper canvas; small light-neutral "
            "grouping fills are allowed when they improve hierarchy. Use as many grounded "
            "connectors as the argument needs, with clear direction and endpoints. Keep "
            "roughly three to seven concise technical labels, normally one to four words "
            "each, and make them readable after single-column reduction. Domain-specific "
            "visual cues are encouraged when they are directly supported by the Brief, but "
            "must never come from examples, defaults, or hard-coded domain assumptions. "
            "Do not render a formal figure title, figure number, legend, page header, or a "
            "caption paragraph inside the bitmap. At most one short task-grounded scientific "
            "conclusion callout may summarize the visual argument; it must be integrated into "
            "the schematic, remain readable at placement scale, and must not be a substitute "
            "for the LaTeX caption."
        )
        brief_key = "motivation_figure_brief"
        prompt_metadata = (
            f"Figure id metadata, not visible text: {figure_id}\n"
            "The non-rendered title metadata is intentionally omitted from the image prompt; do not invent a visible title.\n"
            f"Caption intent, not visible caption text: {_as_text(spec.get('caption_intent', ''))}\n"
            "Hard constraints:\n"
            "- Canvas/aspect: 1:1 square, optimized for the top of the first-page right column.\n"
            "- Keep the outer canvas and margins pure white. Avoid gradients, photographic backdrops, heavy shadows, glossy 3D effects, and decorative frames.\n"
            "- Do not write any formal figure title or page headline in the image, including the omitted metadata title.\n"
            "- Do not include a caption paragraph, Figure label, panel title, legend, or page-style header. One short task-grounded scientific conclusion callout is allowed when it completes the visual argument rather than repeating the external caption.\n"
            "- Do not fabricate quantitative claims, datasets, metrics, model names, domain entities, or mechanisms that are absent from the Brief.\n"
            "- Use concise technical labels rather than prose paragraphs; every visible word must be spelled correctly.\n"
            "Scientific design contract:\n"
            "- Derive the existing-method assumption, missing scientific context or relation, and resulting failure mode from the actual hypothesis and claim text in the Brief.\n"
            "- Make those limitation roles visually distinguishable through task-grounded objects and relations, not generic circles, warning symbols, or placeholder networks.\n"
            "- Do not diagram the proposed method, its modules, or its end-to-end workflow in this figure.\n"
            "- Give every major glyph, inset, and connector a semantic role in that argument. Remove decorative or disconnected marks.\n"
            "- Fill the square with a balanced, publication-ready composition while preserving enough whitespace for single-column readability.\n"
            "- Prefer an integrated composition. A few softly grouped regions are acceptable when they clarify the scientific comparison; avoid card grids and dashboard styling.\n"
            "- The framework is AI4S-generic: infer domain cues only from this run's Brief and never import a domain object from this instruction.\n"
        )
    else:
        intent = (
            "Create a paper-ready managed image figure matching the declared caption intent. "
            "Use a clean conference-paper visual style with concise labels."
        )
        brief_key = "method_figure_brief"
        prompt_metadata = (
            f"Figure id metadata, not visible text: {figure_id}\n"
            "The non-rendered title metadata is intentionally omitted from the image prompt.\n"
            f"Caption intent, context only and not visible text: {_as_text(spec.get('caption_intent', ''))}\n"
        )
    raw_brief = _as_dict(spec.get(brief_key, {}))
    brief = (
        _compact_motivation_figure_brief(raw_brief)
        if prompt_kind == "prior_method_limitations"
        else _compact_method_figure_brief(raw_brief)
    )
    feedback = _as_dict(spec.get("review_feedback", {}))
    revision_layout_contract = ""
    if prompt_kind == "prior_method_limitations" and feedback:
        revision_layout_contract = (
            "Revision drawing grammar for this square motivation schematic:\n"
            "- Preserve the white canvas, restrained blue/orange/red scientific encoding, "
            "task-grounded scientific glyphs whose meanings are supported by the Brief, and a "
            "top-to-bottom causal argument.\n"
            "- Draw exactly one integrated causal chain using only terms grounded in the Brief: "
            "relevant existing-method assumption or available evidence -> task-specific "
            "scientific context, relation, or constraint not represented under the stated "
            "protocol -> grounded ambiguity, bias, or failure mechanism -> stated "
            "target-specific limitation. Omit a chain link when the Brief does not directly "
            "support it; never substitute an example or a default scientific domain.\n"
            "- Every visible phrase must be a compact node label or one short task-grounded "
            "scientific conclusion callout; do not render a formal figure title, section "
            "banner, caption strip, legend, plot title, or prose paragraph.\n"
            "- Do not draw axes, scatter plots, curves, numeric ticks, quantitative trends, or any "
            "performance comparison not supplied by the Brief.\n"
            "- Do not make causal or mechanistic claims beyond the Brief, including leakage, "
            "universal behavior, or a task-specific procedure that is not explicitly supported.\n"
            "- Keep the result a compact technical schematic, not a dashboard or poster.\n\n"
        )
    feedback_text = ""
    if feedback:
        feedback_text = (
            "Revision feedback from the previous VLM review. Preserve the listed strengths, fix the blocking issues, and do not reduce scientific specificity or overall composition quality:\n"
            f"{json.dumps(feedback, ensure_ascii=False, indent=2)}\n"
        )
    return (
        f"{intent}\n"
        f"{prompt_metadata}"
        "Return a polished bitmap figure only. The figure title and caption are "
        "supplied externally by LaTeX. Do not render a formal figure-level title, "
        "standalone header, Figure/Fig. number, caption paragraph, bottom caption "
        "strip, or footer prose. Grounding metadata such as paper_title, title, and "
        "caption_intent is context only and must not become visible text. Only concise "
        "stage and operation labels attached to their visual regions are allowed.\n"
        "Use legible sans-serif text, restrained colors, and generous spacing.\n"
        "Avoid referencing Figure numbers because LaTeX assigns them.\n"
        f"{revision_layout_contract}"
        f"{feedback_text}"
        "Palette:\n"
        f"{json.dumps(palette, ensure_ascii=False, indent=2)}\n"
        "Brief:\n"
        f"{json.dumps(brief, ensure_ascii=False, indent=2)}\n"
    )


def _managed_image_figure_output_payload(
    *,
    spec: dict[str, Any],
    execution_result: dict[str, Any],
) -> dict[str, Any]:
    figure_id = _as_text(spec.get("figure_id", ""))
    title = _as_text(spec.get("title", ""), default=figure_id.replace("_", " ").title())
    return {
        "schema_version": METHOD_FIGURE_IMAGE_OUTPUT_SCHEMA_VERSION,
        "figure_id": figure_id,
        "title": title,
        "alt_text": _as_text(
            spec.get("alt_text", ""),
            default=title + " generated image.",
        ),
        "visual_summary": _as_text(
            spec.get("visual_summary", ""),
            default=_as_text(spec.get("caption_intent", ""), default=title),
        ),
        "image_metadata": _as_dict(execution_result.get("image_metadata", {})),
    }


def _blocked_codex_managed_image_figure_result(
    *,
    paths: dict[str, Path],
    spec: dict[str, Any],
    reason: str,
) -> dict[str, Any]:
    spec_paths = _codex_managed_image_figure_paths(paths, spec)
    prompt_text = _build_managed_image_figure_image_prompt(
        paper_figure_data_payload={},
        spec=spec,
    )
    atomic_write_text(
        spec_paths["codex_method_figure_prompt_path"],
        prompt_text,
        encoding="utf-8",
    )
    result = {
        "schema_version": "paper_stage_v2_codex_managed_image_figure_attempt_v1",
        "figure_id": _as_text(spec.get("figure_id", "")),
        "success": False,
        "reason": reason,
        "asset_generation_backend": "",
        "svg_path": "",
        "png_path": "",
        "prompt_path": str(spec_paths["codex_method_figure_prompt_path"]),
        "output_path": str(spec_paths["codex_method_figure_output_path"]),
        "local_fallback_allowed": False,
    }
    atomic_write_json(
        spec_paths["codex_method_figure_status_path"],
        result,
        ensure_ascii=False,
        indent=2,
    )
    return result


def _managed_image_backend_failure_allows_local_fallback(
    *,
    spec: dict[str, Any],
    execution_result: dict[str, Any],
) -> bool:
    if not _managed_image_local_fallback_enabled():
        return False
    if not _managed_image_figure_is_prior_limitations(spec):
        return False
    if bool(spec.get("_preserve_existing_candidate_on_backend_failure", False)):
        return False
    return _image_backend_failure_is_transient(execution_result)


def _finalize_local_prior_limitations_image_attempt(
    *,
    paths: dict[str, Path],
    project_dir: Path,
    spec: dict[str, Any],
    attempt_payload: dict[str, Any],
    output_payload: dict[str, Any],
    reason: str,
    image_runner_result: dict[str, Any],
) -> dict[str, Any]:
    spec_paths = _codex_managed_image_figure_paths(paths, spec)
    render_error = _render_local_prior_limitations_png_with_pil(
        spec=spec,
        output_path=Path(spec_paths["main_method_figure_png_path"]),
    )
    if render_error:
        attempt_payload["reason"] = render_error
        attempt_payload["local_fallback_reason"] = reason
        attempt_payload["local_fallback_allowed"] = True
        atomic_write_json(
            spec_paths["codex_method_figure_status_path"],
            attempt_payload,
            ensure_ascii=False,
            indent=2,
        )
        return attempt_payload

    validation_error, image_metadata = _validate_method_figure_png_asset(
        Path(spec_paths["main_method_figure_png_path"]),
        layout_profile=_prior_limitations_figure_layout_profile(),
    )
    output_payload = dict(output_payload)
    output_payload["image_metadata"] = image_metadata
    output_payload["visual_summary"] = _as_text(
        output_payload.get("visual_summary", ""),
        default=(
            "A deterministic square old-method limitations schematic showing partial "
            "evidence, a missing scientific relation, and divergent unreliable outcomes."
        ),
    )
    atomic_write_json(
        spec_paths["codex_method_figure_output_path"],
        output_payload,
        ensure_ascii=False,
        indent=2,
    )
    if validation_error:
        attempt_payload["reason"] = validation_error
        attempt_payload["output_payload"] = output_payload
        attempt_payload["local_fallback_reason"] = reason
        attempt_payload["local_fallback_allowed"] = True
        atomic_write_json(
            spec_paths["codex_method_figure_status_path"],
            attempt_payload,
            ensure_ascii=False,
            indent=2,
        )
        return attempt_payload

    png_rel_path = _relative_to(project_dir, spec_paths["main_method_figure_png_path"])
    pdf_rel_path = _png_pdf_sidecar_for_asset(
        project_dir=project_dir,
        png_rel_path=png_rel_path,
    )
    local_result = {
        "schema_version": "paper_stage_v2_codex_managed_image_local_result_v1",
        "execution_backend": "local_prior_limitations_png",
        "schema_valid": True,
        "execution_status": "completed",
        "final_output_present": True,
        "validation_error": "",
        "image_metadata": image_metadata,
        "fallback_reason": reason,
    }
    if pdf_rel_path:
        local_result["pdf_path"] = pdf_rel_path
    attempt_payload.update(
        {
            "success": True,
            "reason": "local_prior_method_limitations_png_generated",
            "asset_generation_backend": "local_prior_limitations_png_fallback",
            "svg_path": "",
            "png_path": png_rel_path,
            "output_payload": output_payload,
            "runner_result": local_result,
            "image_runner_result": dict(image_runner_result),
            "local_fallback_allowed": True,
            "local_fallback_reason": reason,
        }
    )
    if pdf_rel_path:
        attempt_payload["pdf_path"] = pdf_rel_path
    atomic_write_json(
        spec_paths["codex_method_figure_status_path"],
        attempt_payload,
        ensure_ascii=False,
        indent=2,
    )
    return attempt_payload


def _invoke_codex_managed_image_figure_once(
    *,
    paths: dict[str, Path],
    paper_figure_data_payload: dict[str, Any],
    spec: dict[str, Any],
) -> dict[str, Any]:
    figure_id = _as_text(spec.get("figure_id", ""))
    if figure_id == "main_method_overview":
        return _invoke_codex_method_figure(
            paths=_codex_managed_image_figure_paths(paths, spec),
            paper_figure_data_payload=paper_figure_data_payload,
        )

    image_model = _as_text(
        getattr(PaperConfig, "MULTIMODAL_METHOD_FIGURE_IMAGE_MODEL", "")
    )
    if not image_model:
        return _blocked_codex_managed_image_figure_result(
            paths=paths,
            spec=spec,
            reason="codex_managed_image_figure_image_backend_missing:" + figure_id,
        )

    spec_paths = _codex_managed_image_figure_paths(paths, spec)
    project_dir = Path(paths["project_dir"])
    existing_asset_state = _managed_image_existing_asset_state(spec_paths)
    prior_status = _as_dict(existing_asset_state.get("prior_status", {}))
    existing_png_path = Path(existing_asset_state["png_path"])
    existing_backend = _as_text(
        existing_asset_state.get(
            "asset_generation_backend",
            spec.get("asset_generation_backend", ""),
        )
    )
    existing_validation_error = ""
    existing_image_metadata: dict[str, Any] = {}
    if existing_backend in METHOD_FIGURE_PNG_ONLY_BACKENDS:
        existing_validation_error, existing_image_metadata = (
            _validate_method_figure_png_asset(
                existing_png_path,
                layout_profile=_managed_image_figure_layout_profile(spec),
            )
        )
    expected_existing_sha256 = _as_text(
        existing_asset_state.get("expected_sha256", "")
    )
    current_existing_sha256 = _as_text(
        existing_asset_state.get("current_sha256", "")
    )
    existing_prompt_contract_compatible = (
        _managed_image_existing_asset_prompt_compatible(
            paper_figure_data_payload=paper_figure_data_payload,
            spec=spec,
            prior_status=prior_status,
            asset_sha256=current_existing_sha256,
        )
    )
    discarded_disabled_local_fallback_asset = bool(
        existing_backend == "local_prior_limitations_png_fallback"
        and not _managed_image_local_fallback_enabled()
        and expected_existing_sha256
        and current_existing_sha256 == expected_existing_sha256
    )
    if discarded_disabled_local_fallback_asset:
        existing_png_path.unlink(missing_ok=True)
        existing_png_path.with_suffix(".pdf").unlink(missing_ok=True)
        current_existing_sha256 = ""
    existing_api_candidate_available = bool(
        existing_backend in METHOD_FIGURE_PNG_ONLY_BACKENDS
        and not existing_validation_error
        and existing_png_path.is_file()
        and expected_existing_sha256
        and current_existing_sha256 == expected_existing_sha256
        and existing_prompt_contract_compatible
    )
    prompt_text = _build_managed_image_figure_image_prompt(
        paper_figure_data_payload=paper_figure_data_payload,
        spec=spec,
    )
    atomic_write_text(
        spec_paths["codex_method_figure_prompt_path"],
        prompt_text,
        encoding="utf-8",
    )
    layout_profile = _managed_image_figure_layout_profile(spec)
    size_candidates = _managed_image_figure_image_size_candidates(spec)
    result = {
        "schema_version": "paper_stage_v2_codex_managed_image_figure_attempt_v1",
        "figure_id": figure_id,
        "success": False,
        "reason": "",
        "asset_generation_backend": "direct_image_generation",
        "svg_path": "",
        "png_path": "",
        "prompt_path": str(spec_paths["codex_method_figure_prompt_path"]),
        "output_path": str(spec_paths["codex_method_figure_output_path"]),
        "local_fallback_allowed": False,
        "discarded_disabled_local_fallback_asset": (
            discarded_disabled_local_fallback_asset
        ),
        "asset_entry_state": {
            "png_exists": bool(existing_png_path.is_file()),
            "png_path": str(existing_png_path),
            "prior_status_success": bool(prior_status.get("success", False)),
            "asset_generation_backend": existing_backend,
            "expected_sha256": expected_existing_sha256,
            "current_sha256": current_existing_sha256,
            "generation_prompt_compatible": (
                existing_prompt_contract_compatible
            ),
            "api_candidate_available": existing_api_candidate_available,
        },
    }
    execution_result = _invoke_method_figure_image_with_size_candidates(
        prompt_text=prompt_text,
        output_path=Path(spec_paths["main_method_figure_png_path"]),
        response_output_path=Path(spec_paths["codex_managed_image_response_path"]),
        paths=spec_paths,
        size_candidates=size_candidates,
        layout_profile=layout_profile,
    )
    result["runner_result"] = execution_result
    output_payload = _managed_image_figure_output_payload(
        spec=spec,
        execution_result=execution_result,
    )
    if not bool(execution_result.get("schema_valid", False)):
        result["reason"] = _as_text(
            execution_result.get(
                "validation_error",
                execution_result.get(
                    "execution_status",
                    "codex_managed_image_figure_failed",
                ),
            ),
            default="codex_managed_image_figure_failed",
        )
        result["output_payload"] = output_payload
        if existing_api_candidate_available:
            preserved_output_payload = _read_json(
                Path(spec_paths["codex_method_figure_output_path"])
            ) or dict(output_payload)
            preserved_output_payload["image_metadata"] = existing_image_metadata
            png_rel_path = _relative_to(project_dir, existing_png_path)
            result.update(
                {
                    "success": True,
                    "reason": (
                        "managed_image_backend_failure_preserved_existing_api_candidate"
                    ),
                    "asset_generation_backend": existing_backend,
                    "png_path": png_rel_path,
                    "output_payload": preserved_output_payload,
                    "runner_result": {
                        "schema_version": (
                            "paper_stage_v2_preserved_managed_image_result_v1"
                        ),
                        "execution_backend": "preserved_existing_api_candidate",
                        "schema_valid": True,
                        "execution_status": "preserved_after_backend_failure",
                        "final_output_present": True,
                        "image_metadata": existing_image_metadata,
                    },
                    "image_runner_result": dict(execution_result),
                    "preserved_existing_candidate_on_backend_failure": True,
                    "local_fallback_allowed": False,
                    "backend_failure_reason": result["reason"],
                }
            )
            atomic_write_json(
                spec_paths["codex_method_figure_output_path"],
                preserved_output_payload,
                ensure_ascii=False,
                indent=2,
            )
            atomic_write_json(
                spec_paths["codex_method_figure_status_path"],
                result,
                ensure_ascii=False,
                indent=2,
            )
            return result
        if _managed_image_backend_failure_allows_local_fallback(
            spec=spec,
            execution_result=execution_result,
        ):
            result["image_runner_result"] = dict(execution_result)
            return _finalize_local_prior_limitations_image_attempt(
                paths=paths,
                project_dir=project_dir,
                spec=spec,
                attempt_payload=result,
                output_payload=output_payload,
                reason=result["reason"],
                image_runner_result=execution_result,
            )
        atomic_write_json(
            spec_paths["codex_method_figure_output_path"],
            output_payload,
            ensure_ascii=False,
            indent=2,
        )
        atomic_write_json(
            spec_paths["codex_method_figure_status_path"],
            result,
            ensure_ascii=False,
            indent=2,
        )
        return result

    validation_error, image_metadata = _validate_method_figure_png_asset(
        Path(spec_paths["main_method_figure_png_path"]),
        layout_profile=layout_profile,
    )
    output_payload["image_metadata"] = image_metadata
    atomic_write_json(
        spec_paths["codex_method_figure_output_path"],
        output_payload,
        ensure_ascii=False,
        indent=2,
    )
    if validation_error:
        result["reason"] = validation_error
        result["output_payload"] = output_payload
        atomic_write_json(
            spec_paths["codex_method_figure_status_path"],
            result,
            ensure_ascii=False,
            indent=2,
        )
        return result

    result.update(
        {
            "success": True,
            "reason": "codex_managed_image_figure_generated",
            "png_path": _relative_to(
                project_dir,
                spec_paths["main_method_figure_png_path"],
            ),
            "output_payload": output_payload,
        }
    )
    atomic_write_json(
        spec_paths["codex_method_figure_status_path"],
        result,
        ensure_ascii=False,
        indent=2,
    )
    return result


def _write_codex_managed_image_status_with_vlm_review(
    *,
    paths: dict[str, Path],
    review_row: dict[str, Any],
    vlm_review: dict[str, Any],
) -> None:
    status_path = Path(paths["codex_method_figure_status_path"])
    status_payload = _read_json(status_path)
    if not status_payload:
        status_payload = {}
    max_repair_attempts = _managed_image_review_max_repair_attempts()
    status_payload["vlm_review"] = vlm_review
    status_payload["review_retry_initial_attempts"] = 1
    status_payload["review_retry_max_repair_attempts"] = max_repair_attempts
    status_payload["review_retry_max_total_attempts"] = 1 + max_repair_attempts
    status_payload["review_status"] = _as_text(review_row.get("review_status", ""))
    status_payload["review_mode"] = _as_text(review_row.get("review_mode", ""))
    status_payload["review_basis"] = [
        _as_text(item)
        for item in _as_list(review_row.get("review_basis", []))
        if _as_text(item)
    ]
    status_payload["review_blocked"] = (
        _as_text(review_row.get("review_status", "")) == "blocked"
    )
    status_payload["quality_gate_passed"] = _review_status_is_approved(
        _as_text(review_row.get("review_status", ""))
    )
    atomic_write_json(status_path, status_payload, ensure_ascii=False, indent=2)


def _managed_image_candidate_quality_rank(
    *,
    review_row: dict[str, Any],
    codex_result: dict[str, Any],
    attempt_index: int,
) -> tuple[int, ...]:
    vlm_review = _as_dict(review_row.get("vlm_review", {}))
    quality_scores = _as_dict(
        review_row.get("quality_scores", vlm_review.get("quality_scores", {}))
    )
    normalized_scores = [
        _bounded_method_figure_quality_score(quality_scores.get(key), default=1)
        for key in METHOD_FIGURE_QUALITY_SCORE_KEYS
    ]
    overall_score = _bounded_method_figure_quality_score(
        review_row.get("overall_score", vlm_review.get("overall_score")),
        default=round(sum(normalized_scores) / len(normalized_scores)),
    )
    caption_rank = {"mismatch": 0, "partial": 1, "aligned": 2}.get(
        _as_text(review_row.get("caption_match", vlm_review.get("caption_match", ""))).lower(),
        0,
    )
    readability_rank = {"bad": 0, "marginal": 1, "clear": 2}.get(
        _as_text(vlm_review.get("aaai_readability", "")).lower(),
        0,
    )
    backend = _as_text(codex_result.get("asset_generation_backend", ""))
    direct_backend = int(backend in METHOD_FIGURE_PNG_ONLY_BACKENDS)
    image_backend_configured = bool(
        _as_text(getattr(PaperConfig, "MULTIMODAL_METHOD_FIGURE_IMAGE_MODEL", ""))
    )
    api_first_backend_allowed = int(
        not image_backend_configured
        or _managed_image_local_fallback_enabled()
        or bool(direct_backend)
    )
    problem_count = len(
        [
            item
            for item in _as_list(review_row.get("problems", []))
            if _as_text(item)
        ]
    )
    decision = _as_dict(vlm_review.get("decision", {}))
    hard_blocker_count = len(
        _normalize_string_list(decision.get("hard_blocker_families", []))
    )
    return (
        api_first_backend_allowed,
        int(hard_blocker_count == 0),
        int(_review_status_is_approved(_as_text(review_row.get("review_status", "")))),
        normalized_scores[METHOD_FIGURE_QUALITY_SCORE_KEYS.index("scientific_grounding")],
        normalized_scores[METHOD_FIGURE_QUALITY_SCORE_KEYS.index("placement_readability")],
        overall_score,
        sum(normalized_scores),
        caption_rank,
        readability_rank,
        -problem_count,
        -int(attempt_index),
    )


def _review_row_has_non_waivable_blocker(review_row: dict[str, Any]) -> bool:
    row = _as_dict(review_row)
    sources = [
        row,
        _as_dict(row.get("decision", {})),
        _as_dict(row.get("vlm_review", {})),
        _as_dict(_as_dict(row.get("vlm_review", {})).get("decision", {})),
    ]
    for source in sources:
        if bool(source.get("legacy_payload", False)) and (
            not _review_status_is_approved(
                _as_text(row.get("review_status", ""))
            )
            or _as_text(source.get("outcome", "")) != "legacy_approved"
        ):
            return True
        if any(
            _normalize_string_list(source.get(field_name, []))
            for field_name in (
                "failed_non_waivable_checks",
                "hard_blocker_families",
                "unknown_issue_families",
                "missing_or_invalid_non_waivable_checks",
            )
        ):
            return True
    return False


def _select_best_managed_image_candidate(
    candidate_records: list[dict[str, Any]],
    *,
    figure_id: str,
    attempt_count: int,
    max_total_attempts: int,
    known_non_waivable_blocker_history: bool = False,
) -> dict[str, Any]:
    known_non_waivable_blocker_history = bool(
        known_non_waivable_blocker_history
    )
    for candidate in candidate_records:
        if _review_row_has_non_waivable_blocker(
            _as_dict(candidate.get("review_row", {}))
        ) or _review_row_has_non_waivable_blocker(
            _as_dict(candidate.get("vlm_review", {}))
        ):
            known_non_waivable_blocker_history = True
            break
    resolved_candidates: list[dict[str, Any]] = []
    for candidate in candidate_records:
        resolved = _resolve_selected_candidate_retry_exhaustion(
            candidate,
            figure_id=figure_id,
            attempt_count=attempt_count,
            max_total_attempts=max_total_attempts,
            known_non_waivable_blocker_history=(
                known_non_waivable_blocker_history
            ),
        )
        resolved["quality_rank"] = _managed_image_candidate_quality_rank(
            review_row=_as_dict(resolved.get("review_row", {})),
            codex_result=_as_dict(resolved.get("codex_result", {})),
            attempt_index=int(resolved.get("attempt_index", 0) or 0),
        )
        resolved_candidates.append(resolved)
    if not resolved_candidates:
        return {}
    return max(
        resolved_candidates,
        key=lambda candidate: tuple(candidate.get("quality_rank", ())),
    )


def _managed_image_call_telemetry(
    *,
    codex_result: dict[str, Any],
    vlm_review: dict[str, Any],
    attempt_index: int = 1,
) -> dict[str, Any]:
    reused = bool(
        codex_result.get("reused_asset_candidate", False)
        or codex_result.get(
            "preserved_existing_candidate_on_backend_failure",
            False,
        )
    )
    backend = _as_text(codex_result.get("asset_generation_backend", ""))
    runner_result = _as_dict(codex_result.get("runner_result", {}))
    image_runner_result = _as_dict(codex_result.get("image_runner_result", {}))
    if image_runner_result:
        runner_result = image_runner_result
    relay_attempts = [
        item
        for item in _as_list(runner_result.get("attempts", []))
        if isinstance(item, dict)
    ]
    external_backend = _as_text(
        runner_result.get("execution_backend", ""),
        default=backend,
    )
    direct_image_backend = external_backend in METHOD_FIGURE_PNG_ONLY_BACKENDS
    image_post_count = sum(
        int(item.get("image_post_count", 1) or 0) for item in relay_attempts
    )
    if direct_image_backend and not reused and image_post_count == 0:
        image_post_count = 1
    accepted_provider_task_ids = {
        _as_text(task_id)
        for item in relay_attempts
        for task_id in [
            item.get("service_task_id", ""),
            *_as_list(item.get("accepted_provider_task_ids", [])),
        ]
        if _as_text(task_id)
    }
    final_service_task_id = _method_figure_image_service_task_id(runner_result)
    if final_service_task_id:
        accepted_provider_task_ids.add(final_service_task_id)
    edit_post_count = (
        image_post_count if external_backend == "direct_image_edit_retry" else 0
    )
    if relay_attempts:
        image_elapsed_ms = sum(
            float(item.get("elapsed_ms", 0.0) or 0.0) for item in relay_attempts
        )
    elif direct_image_backend and not reused:
        image_elapsed_ms = float(runner_result.get("elapsed_ms", 0.0) or 0.0)
    else:
        image_elapsed_ms = 0.0
    vlm_attempts = [
        item
        for item in _as_list(vlm_review.get("vlm_retry_attempts", []))
        if isinstance(item, dict)
    ]
    vlm_request_count = int(
        vlm_review.get(
            "vlm_request_count",
            len(_as_list(vlm_review.get("vlm_retry_attempts", []))),
        )
        or 0
    )
    vlm_elapsed_ms = (
        sum(float(item.get("elapsed_ms", 0.0) or 0.0) for item in vlm_attempts)
        if vlm_request_count > 0
        else 0.0
    )
    first_pass_candidate = int(int(attempt_index) == 1 and not reused)
    return {
        "logical_candidate_count": 0 if reused else 1,
        "image_post_count": image_post_count,
        "edit_post_count": edit_post_count,
        "accepted_provider_task_count": len(accepted_provider_task_ids),
        "accepted_provider_task_ids": sorted(accepted_provider_task_ids),
        "vlm_request_count": vlm_request_count,
        "asset_reuse_count": int(reused),
        "review_cache_hit_count": int(bool(vlm_review.get("cache_hit", False))),
        "local_fallback_count": int(
            backend
            in {
                "local_prior_limitations_png_fallback",
                "local_structured_svg_fallback",
                "local_structured_png_fallback",
            }
        ),
        "first_pass_candidate_count": first_pass_candidate,
        "first_pass_approved_count": int(
            bool(first_pass_candidate) and bool(vlm_review.get("approved", False))
        ),
        "image_elapsed_ms": round(image_elapsed_ms, 3),
        "vlm_elapsed_ms": round(vlm_elapsed_ms, 3),
        "external_elapsed_ms": round(image_elapsed_ms + vlm_elapsed_ms, 3),
    }


def _aggregate_visual_gate_call_telemetry(
    attempts: list[dict[str, Any]],
) -> dict[str, Any]:
    count_keys = (
        "logical_candidate_count",
        "image_post_count",
        "edit_post_count",
        "accepted_provider_task_count",
        "vlm_request_count",
        "asset_reuse_count",
        "review_cache_hit_count",
        "local_fallback_count",
        "first_pass_candidate_count",
        "first_pass_approved_count",
    )
    duration_keys = (
        "image_elapsed_ms",
        "vlm_elapsed_ms",
        "external_elapsed_ms",
    )
    by_figure: dict[str, dict[str, int | float]] = {}
    for attempt in attempts:
        figure_id = _as_text(
            attempt.get("figure_id", ""),
            default="main_method_overview",
        )
        row = by_figure.setdefault(
            figure_id,
            {
                **{key: 0 for key in count_keys},
                **{key: 0.0 for key in duration_keys},
            },
        )
        for key in count_keys:
            row[key] += int(attempt.get(key, 0) or 0)
        for key in duration_keys:
            row[key] = round(
                float(row[key]) + float(attempt.get(key, 0.0) or 0.0),
                3,
            )
    for row in by_figure.values():
        first_pass_count = int(row["first_pass_candidate_count"])
        row["first_pass_approval_rate"] = (
            round(int(row["first_pass_approved_count"]) / first_pass_count, 4)
            if first_pass_count
            else None
        )
    totals = {
        key: sum(row[key] for row in by_figure.values())
        for key in count_keys
    }
    totals.update(
        {
            key: round(sum(float(row[key]) for row in by_figure.values()), 3)
            for key in duration_keys
        }
    )
    total_first_pass_count = int(totals["first_pass_candidate_count"])
    totals["first_pass_approval_rate"] = (
        round(
            int(totals["first_pass_approved_count"]) / total_first_pass_count,
            4,
        )
        if total_first_pass_count
        else None
    )
    return {
        "schema_version": "paper_stage_v2_visual_gate_call_telemetry_v1",
        "totals": totals,
        "by_figure": by_figure,
    }


def _restore_selected_managed_image_candidate(
    *,
    paths: dict[str, Path],
    spec: dict[str, Any],
    candidate: dict[str, Any],
) -> None:
    spec_paths = _codex_managed_image_figure_paths(paths, spec)
    snapshot = _as_dict(candidate.get("snapshot", {}))
    destinations = {
        "png": Path(spec_paths["main_method_figure_png_path"]),
        "svg": Path(spec_paths["main_method_figure_svg_path"]),
        "prompt": Path(spec_paths["codex_method_figure_prompt_path"]),
        "output": Path(spec_paths["codex_method_figure_output_path"]),
        "image_response": Path(spec_paths["codex_managed_image_response_path"]),
    }
    for artifact_key, destination in destinations.items():
        source_text = _as_text(_as_dict(snapshot.get(artifact_key, {})).get("absolute_path", ""))
        if not source_text:
            continue
        source = Path(source_text)
        if not source.exists() or not source.is_file():
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)

    codex_result = copy.deepcopy(_as_dict(candidate.get("codex_result", {})))
    review_row = copy.deepcopy(_as_dict(candidate.get("review_row", {})))
    vlm_review = copy.deepcopy(_as_dict(candidate.get("vlm_review", {})))
    output_payload = _as_dict(codex_result.get("output_payload", {}))
    if output_payload:
        atomic_write_json(
            Path(spec_paths["codex_method_figure_output_path"]),
            output_payload,
            ensure_ascii=False,
            indent=2,
        )
    selection_record = {
        "policy": "best_reviewed_candidate_non_regression",
        "selected_attempt_index": int(candidate.get("attempt_index", 0) or 0),
        "quality_rank": list(candidate.get("quality_rank", [])),
        "snapshot": snapshot,
    }
    status_payload = dict(codex_result)
    status_payload["candidate_selection"] = selection_record
    max_repair_attempts = (
        _method_figure_review_max_repair_attempts()
        if _as_text(spec.get("figure_id", "")) == "main_method_overview"
        else _managed_image_review_max_repair_attempts()
    )
    status_payload["review_retry_initial_attempts"] = 1
    status_payload["review_retry_max_repair_attempts"] = max_repair_attempts
    status_payload["review_retry_max_total_attempts"] = 1 + max_repair_attempts
    status_payload["review_retry_attempt_count"] = int(
        candidate.get("review_attempt_count", 0) or 0
    )
    status_payload["vlm_review"] = vlm_review
    status_payload["review_status"] = _as_text(review_row.get("review_status", ""))
    status_payload["review_mode"] = _as_text(review_row.get("review_mode", ""))
    status_payload["review_basis"] = _normalize_string_list(
        review_row.get("review_basis", [])
    )
    status_payload["review_blocked"] = not _review_status_is_approved(
        status_payload["review_status"]
    )
    exhaustion_resolution = _as_dict(review_row.get("exhaustion_resolution", {}))
    status_payload["approved_after_retry_exhaustion"] = bool(
        exhaustion_resolution
    )
    if exhaustion_resolution:
        status_payload["exhaustion_resolution"] = exhaustion_resolution
    status_payload["review_retry_exhausted"] = bool(
        exhaustion_resolution
        or (
            status_payload["review_blocked"]
            and status_payload["review_retry_attempt_count"]
            >= status_payload["review_retry_max_total_attempts"]
        )
    )
    status_payload["quality_gate_passed"] = not status_payload["review_blocked"]
    atomic_write_json(
        Path(spec_paths["codex_method_figure_status_path"]),
        status_payload,
        ensure_ascii=False,
        indent=2,
    )


def _codex_managed_image_spec_with_review_feedback(
    spec: dict[str, Any],
    feedback: dict[str, Any],
) -> dict[str, Any]:
    updated = dict(spec)
    if feedback:
        updated["review_feedback"] = feedback
    else:
        updated.pop("review_feedback", None)
    return updated


def _run_non_method_codex_managed_image_review_retry_loop(
    *,
    paths: dict[str, Path],
    paper_figure_data_payload: dict[str, Any],
    figure_review_payload: dict[str, Any],
    managed_image_results: list[dict[str, Any]],
) -> tuple[
    dict[str, Any],
    dict[str, Any],
    list[dict[str, Any]],
    list[dict[str, Any]],
]:
    current_payload = dict(paper_figure_data_payload)
    payload = dict(figure_review_payload)
    all_results = [dict(result) for result in managed_image_results]
    results_by_id = {
        _as_text(result.get("figure_id", "")): dict(result)
        for result in all_results
        if _as_text(result.get("figure_id", ""))
    }
    max_total_attempts = _managed_image_review_max_total_attempts()
    review_attempts: list[dict[str, Any]] = []
    for initial_spec in _codex_managed_image_figure_specs(current_payload):
        figure_id = _as_text(initial_spec.get("figure_id", ""))
        if not figure_id or figure_id == "main_method_overview":
            continue
        codex_result = _as_dict(results_by_id.get(figure_id, {}))
        _managed_image_attempt_snapshot_dir(
            paths=paths,
            figure_id=figure_id,
            reset=True,
        )
        feedback: dict[str, Any] = {}
        candidate_records: list[dict[str, Any]] = []
        previous_hard_blocker_families: set[str] = set()
        prior_non_waivable_blocker_history = _review_row_has_non_waivable_blocker(
            _figure_review_row(payload, figure_id=figure_id)
        )
        for attempt_index in range(1, max_total_attempts + 1):
            spec = next(
                (
                    item
                    for item in _codex_managed_image_figure_specs(current_payload)
                    if _as_text(item.get("figure_id", "")) == figure_id
                ),
                initial_spec,
            )
            if attempt_index > 1:
                spec = _codex_managed_image_spec_with_review_feedback(spec, feedback)
                if candidate_records:
                    spec["_preserve_existing_candidate_on_backend_failure"] = True
                codex_result = _invoke_codex_managed_image_figure_once(
                    paths=paths,
                    paper_figure_data_payload=current_payload,
                    spec=spec,
                )
                persisted_spec = dict(spec)
                persisted_spec.pop(
                    "_preserve_existing_candidate_on_backend_failure",
                    None,
                )
                current_payload = _apply_codex_managed_image_figure_result(
                    current_payload,
                    spec=persisted_spec,
                    codex_result=codex_result,
                )
                all_results.append(codex_result)
                results_by_id[figure_id] = dict(codex_result)
                atomic_write_json(
                    paths["paper_figure_data_path"],
                    current_payload,
                    ensure_ascii=False,
                    indent=2,
                )
            else:
                persisted_spec = dict(spec)
            spec_paths = _codex_managed_image_figure_paths(paths, spec)
            review_row = _figure_review_row(payload, figure_id=figure_id)
            if not review_row:
                review_row = {
                    "figure_id": figure_id,
                    "review_status": "blocked",
                    "review_mode": "missing_review",
                    "review_basis": ["codex_managed_image_missing_review_row"],
                    "claim_ids": _normalize_string_list(spec.get("claim_ids", [])),
                    "problems": ["codex_managed_image_missing_review_row"],
                    "revision_actions": [
                        f"Regenerate the figure review row for {figure_id} before approval."
                    ],
                }
            if not bool(codex_result.get("success", False)):
                review_row = _blocked_method_figure_generation_review_row(
                    review_row,
                    codex_result,
                )
                payload = _replace_figure_review_row(
                    payload,
                    figure_id=figure_id,
                    replacement_row=review_row,
                )
                skipped_vlm_review = {
                    "schema_version": "paper_stage_v2_method_figure_vlm_review_v1",
                    "attempted": False,
                    "figure_id": figure_id,
                    "model": _method_figure_vlm_model(),
                    "required": _method_figure_vlm_required(),
                    "review_status": "skipped",
                    "approved": None,
                    "review_basis": [
                        "codex_managed_image_generation_failed_before_vlm_review"
                    ],
                    "problems": [],
                    "revision_actions": [],
                    "vlm_request_count": 0,
                    "vlm_elapsed_ms": 0.0,
                }
                snapshot = _snapshot_managed_image_attempt_artifacts(
                    paths=paths,
                    spec=persisted_spec,
                    attempt_index=attempt_index,
                    asset_generation_backend=_as_text(
                        codex_result.get("asset_generation_backend", ""),
                        default="direct_image_generation",
                    ),
                )
                attempt_record = {
                    "figure_id": figure_id,
                    "attempt_index": attempt_index,
                    "prompt_path": str(
                        spec_paths["codex_method_figure_prompt_path"]
                    ),
                    "codex_success": False,
                    "codex_reason": _as_text(codex_result.get("reason", "")),
                    "asset_generation_backend": _as_text(
                        codex_result.get("asset_generation_backend", "")
                    ),
                    "review_status": _as_text(review_row.get("review_status", "")),
                    "review_approved": False,
                    "review_mode": _as_text(review_row.get("review_mode", "")),
                    "review_basis": _normalize_string_list(
                        review_row.get("review_basis", [])
                    ),
                    "problems": _normalize_string_list(
                        review_row.get("problems", [])
                    ),
                    "revision_actions": _normalize_string_list(
                        review_row.get("revision_actions", [])
                    ),
                    "preserve_strengths": [],
                    "quality_scores": {
                        key: 1 for key in METHOD_FIGURE_QUALITY_SCORE_KEYS
                    },
                    "overall_score": 1,
                    "snapshot": snapshot,
                    "prompt_delta": _method_figure_prompt_delta(feedback),
                    "vlm_review": skipped_vlm_review,
                    **_managed_image_call_telemetry(
                        codex_result=codex_result,
                        vlm_review=skipped_vlm_review,
                        attempt_index=attempt_index,
                    ),
                }
                review_attempts.append(attempt_record)
                generation_runner_result = _as_dict(
                    codex_result.get("image_runner_result", {})
                )
                if not generation_runner_result:
                    generation_runner_result = _as_dict(
                        codex_result.get("runner_result", {})
                    )
                if (
                    attempt_index < max_total_attempts
                    and _method_figure_image_failure_should_stop_size_retry(
                        generation_runner_result
                    )
                    and _image_backend_failure_is_transient(
                        generation_runner_result
                    )
                ):
                    attempt_record["retry_reason"] = (
                        "transient_generation_backend_failure_before_vlm"
                    )
                    continue
                figure_attempts = [
                    copy.deepcopy(attempt)
                    for attempt in review_attempts
                    if _as_text(attempt.get("figure_id", "")) == figure_id
                ]
                status_payload = copy.deepcopy(codex_result)
                status_payload.update(
                    {
                        "review_retry_initial_attempts": 1,
                        "review_retry_max_repair_attempts": (
                            _managed_image_review_max_repair_attempts()
                        ),
                        "review_retry_max_total_attempts": max_total_attempts,
                        "review_retry_attempt_count": len(figure_attempts),
                        "review_retry_attempts": figure_attempts,
                        "vlm_review": skipped_vlm_review,
                        "review_status": _as_text(
                            review_row.get("review_status", "")
                        ),
                        "review_mode": _as_text(review_row.get("review_mode", "")),
                        "review_basis": _normalize_string_list(
                            review_row.get("review_basis", [])
                        ),
                        "review_blocked": True,
                        "generation_retry_exhausted": True,
                        "review_retry_exhausted": False,
                        "quality_gate_passed": False,
                    }
                )
                atomic_write_json(
                    Path(spec_paths["codex_method_figure_status_path"]),
                    status_payload,
                    ensure_ascii=False,
                    indent=2,
                )
                break
            asset_record = _method_figure_asset_record(spec_paths)
            vlm_review = _run_method_figure_vlm_review(
                paths=spec_paths,
                paper_figure_data_payload=current_payload,
                review_row=review_row,
                attempt_index=attempt_index,
                asset_record=asset_record,
                spec=spec,
            )
            if not bool(vlm_review.get("attempted", False)):
                skipped_vlm_review = dict(vlm_review)
                vlm_review = _blocked_method_figure_vlm_review(
                    reason="codex_managed_image_vlm_review_required_for_generated_asset",
                    model=_as_text(
                        vlm_review.get("model", _method_figure_vlm_model())
                    ),
                    required=True,
                    figure_id=figure_id,
                    revision_actions=[
                        "Configure and run a vision-capable reviewer before approving "
                        f"the generated {figure_id} managed image."
                    ],
                )
                vlm_review["skipped_vlm_review"] = skipped_vlm_review
            review_row = _merge_non_method_managed_image_vlm_review_row(
                review_row,
                vlm_review,
                spec=spec,
                codex_result=codex_result,
                asset_record=asset_record,
            )
            payload = _replace_figure_review_row(
                payload,
                figure_id=figure_id,
                replacement_row=review_row,
            )
            persisted_vlm_review = _as_dict(review_row.get("vlm_review", {})) or vlm_review
            _write_codex_managed_image_status_with_vlm_review(
                paths=spec_paths,
                review_row=review_row,
                vlm_review=persisted_vlm_review,
            )
            review_status = _as_text(review_row.get("review_status", ""))
            review_approved = _review_status_is_approved(review_status)
            current_feedback = (
                {}
                if review_approved
                else _method_figure_review_feedback(
                    review_row,
                    attempt_index=attempt_index,
                )
            )
            persisted_spec = _codex_managed_image_spec_with_review_feedback(
                persisted_spec,
                current_feedback,
            )
            current_payload = _apply_codex_managed_image_figure_result(
                current_payload,
                spec=persisted_spec,
                codex_result=codex_result,
            )
            snapshot = _snapshot_managed_image_attempt_artifacts(
                paths=paths,
                spec=persisted_spec,
                attempt_index=attempt_index,
                asset_generation_backend=_as_text(
                    codex_result.get("asset_generation_backend", "")
                ),
            )
            quality_rank = _managed_image_candidate_quality_rank(
                review_row=review_row,
                codex_result=codex_result,
                attempt_index=attempt_index,
            )
            attempt_record = {
                "figure_id": figure_id,
                "attempt_index": attempt_index,
                "prompt_path": str(spec_paths["codex_method_figure_prompt_path"]),
                "prompt_sha256": _file_sha256(
                    Path(spec_paths["codex_method_figure_prompt_path"])
                ),
                "codex_success": bool(codex_result.get("success", False)),
                "codex_reason": _as_text(codex_result.get("reason", "")),
                "asset_generation_backend": _as_text(
                    codex_result.get("asset_generation_backend", "")
                ),
                "asset_paths": {
                    key: _as_text(codex_result.get(key, ""))
                    for key in ("png_path", "svg_path")
                    if _as_text(codex_result.get(key, ""))
                },
                "asset_record": asset_record,
                "review_status": review_status,
                "review_approved": review_approved,
                "review_mode": _as_text(review_row.get("review_mode", "")),
                "review_basis": [
                    _as_text(item)
                    for item in _as_list(review_row.get("review_basis", []))
                    if _as_text(item)
                ],
                "problems": [
                    _as_text(item)
                    for item in _as_list(review_row.get("problems", []))
                    if _as_text(item)
                ],
                "revision_actions": [
                    _as_text(item)
                    for item in _as_list(review_row.get("revision_actions", []))
                    if _as_text(item)
                ],
                "preserve_strengths": [
                    _as_text(item)
                    for item in _as_list(review_row.get("preserve_strengths", []))
                    if _as_text(item)
                ],
                "quality_scores": {
                    key: _bounded_method_figure_quality_score(
                        _as_dict(review_row.get("quality_scores", {})).get(key),
                        default=1,
                    )
                    for key in METHOD_FIGURE_QUALITY_SCORE_KEYS
                },
                "overall_score": _bounded_method_figure_quality_score(
                    review_row.get("overall_score"),
                    default=1,
                ),
                "quality_rank": list(quality_rank),
                "snapshot": snapshot,
                "prompt_delta": _method_figure_prompt_delta(feedback),
                "vlm_review": persisted_vlm_review,
                **_managed_image_call_telemetry(
                    codex_result=codex_result,
                    vlm_review=persisted_vlm_review,
                    attempt_index=attempt_index,
                ),
            }
            if feedback:
                attempt_record["review_feedback_applied"] = feedback
            review_attempts.append(attempt_record)
            preserved_transient_backend_failure = bool(
                codex_result.get(
                    "preserved_existing_candidate_on_backend_failure",
                    False,
                )
            ) and _image_backend_failure_is_transient(
                _as_dict(codex_result.get("image_runner_result", {}))
            )
            if not preserved_transient_backend_failure:
                candidate_records.append(
                    {
                        "figure_id": figure_id,
                        "attempt_index": attempt_index,
                        "quality_rank": quality_rank,
                        "snapshot": snapshot,
                        "codex_result": copy.deepcopy(codex_result),
                        "review_row": copy.deepcopy(review_row),
                        "vlm_review": copy.deepcopy(persisted_vlm_review),
                        "paper_figure_data_payload": copy.deepcopy(current_payload),
                        "figure_review_payload": copy.deepcopy(payload),
                        "spec": copy.deepcopy(persisted_spec),
                    }
                )
            if preserved_transient_backend_failure:
                if attempt_index < max_total_attempts:
                    attempt_record["retry_reason"] = (
                        "transient_generation_backend_failure_preserved_existing_candidate"
                    )
                    feedback = current_feedback
                    continue
                attempt_record["stop_reason"] = (
                    "transient_generation_backend_failure_retry_budget_exhausted"
                )
                break
            if review_approved:
                break
            if _method_figure_vlm_review_unavailable_before_judgment(vlm_review):
                break
            if not bool(vlm_review.get("retryable", True)):
                break
            current_hard_blocker_families = set(
                _normalize_string_list(
                    _as_dict(persisted_vlm_review.get("decision", {})).get(
                        "hard_blocker_families",
                        [],
                    )
                )
            )
            if (
                previous_hard_blocker_families
                and current_hard_blocker_families
                and previous_hard_blocker_families.intersection(
                    current_hard_blocker_families
                )
                and _visual_gate_repeated_blocker_should_stop(
                    attempt_index=attempt_index,
                    max_total_attempts=max_total_attempts,
                )
            ):
                attempt_record["stop_reason"] = (
                    "repeated_non_waivable_blocker_family"
                )
                break
            previous_hard_blocker_families = current_hard_blocker_families
            feedback = current_feedback
        if candidate_records:
            selected_attempt_count = len(
                [
                    attempt
                    for attempt in review_attempts
                    if _as_text(attempt.get("figure_id", "")) == figure_id
                ]
            )
            selected = _select_best_managed_image_candidate(
                candidate_records,
                figure_id=figure_id,
                attempt_count=selected_attempt_count,
                max_total_attempts=max_total_attempts,
                known_non_waivable_blocker_history=(
                    prior_non_waivable_blocker_history
                ),
            )
            selected_attempt_index = int(selected.get("attempt_index", 0) or 0)
            selected["review_attempt_count"] = selected_attempt_count
            selected_review_row = _as_dict(selected.get("review_row", {}))
            selected_review_status = _as_text(
                selected_review_row.get("review_status", "")
            )
            selected_vlm_review = _as_dict(
                selected_review_row.get("vlm_review", {})
            )
            for attempt in review_attempts:
                if _as_text(attempt.get("figure_id", "")) != figure_id:
                    continue
                attempt["selected_for_output"] = (
                    int(attempt.get("attempt_index", 0) or 0)
                    == selected_attempt_index
                )
                if attempt["selected_for_output"] and _review_status_is_approved(
                    selected_review_status
                ):
                    attempt["quality_rank"] = list(
                        selected.get("quality_rank", ())
                    )
                    attempt["review_status"] = selected_review_status
                    attempt["review_approved"] = True
                    attempt["vlm_review"] = copy.deepcopy(selected_vlm_review)
                    if isinstance(
                        selected_review_row.get("exhaustion_resolution"),
                        dict,
                    ):
                        attempt["exhaustion_resolution"] = copy.deepcopy(
                            selected_review_row["exhaustion_resolution"]
                        )
            current_payload = copy.deepcopy(
                _as_dict(selected.get("paper_figure_data_payload", {}))
            )
            payload = copy.deepcopy(_as_dict(selected.get("figure_review_payload", {})))
            selected_spec = copy.deepcopy(_as_dict(selected.get("spec", initial_spec)))
            selected_result = copy.deepcopy(_as_dict(selected.get("codex_result", {})))
            selected_result["selected_for_output"] = True
            selected_result["selected_attempt_index"] = selected_attempt_index
            selected_result["candidate_selection_policy"] = (
                "best_reviewed_candidate_non_regression"
            )
            _restore_selected_managed_image_candidate(
                paths=paths,
                spec=selected_spec,
                candidate=selected,
            )
            results_by_id[figure_id] = selected_result
            all_results = [
                result
                for result in all_results
                if _as_text(result.get("figure_id", "")) != figure_id
            ]
            all_results.append(selected_result)
    return current_payload, payload, all_results, review_attempts


def _apply_non_method_codex_managed_image_vlm_reviews(
    *,
    paths: dict[str, Path],
    paper_figure_data_payload: dict[str, Any],
    figure_review_payload: dict[str, Any],
    managed_image_results: list[dict[str, Any]],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    payload = dict(figure_review_payload)
    results_by_id = {
        _as_text(result.get("figure_id", "")): result
        for result in managed_image_results
        if _as_text(result.get("figure_id", ""))
    }
    review_attempts: list[dict[str, Any]] = []
    for spec in _codex_managed_image_figure_specs(paper_figure_data_payload):
        figure_id = _as_text(spec.get("figure_id", ""))
        if not figure_id or figure_id == "main_method_overview":
            continue
        codex_result = _as_dict(results_by_id.get(figure_id, {}))
        if not bool(codex_result.get("success", False)):
            continue
        spec_paths = _codex_managed_image_figure_paths(paths, spec)
        review_row = _figure_review_row(payload, figure_id=figure_id)
        if not review_row:
            review_row = {
                "figure_id": figure_id,
                "review_status": "blocked",
                "review_mode": "missing_review",
                "review_basis": ["codex_managed_image_missing_review_row"],
                "claim_ids": _normalize_string_list(spec.get("claim_ids", [])),
                "problems": ["codex_managed_image_missing_review_row"],
                "revision_actions": [
                    f"Regenerate the figure review row for {figure_id} before approval."
                ],
            }
        asset_record = _method_figure_asset_record(spec_paths)
        vlm_review = _run_method_figure_vlm_review(
            paths=spec_paths,
            paper_figure_data_payload=paper_figure_data_payload,
            review_row=review_row,
            attempt_index=1,
            asset_record=asset_record,
            spec=spec,
        )
        if not bool(vlm_review.get("attempted", False)):
            skipped_vlm_review = dict(vlm_review)
            vlm_review = _blocked_method_figure_vlm_review(
                reason="codex_managed_image_vlm_review_required_for_generated_asset",
                model=_as_text(vlm_review.get("model", _method_figure_vlm_model())),
                required=True,
                figure_id=figure_id,
                revision_actions=[
                    "Configure and run a vision-capable reviewer before approving "
                    f"the generated {figure_id} managed image."
                ],
            )
            vlm_review["skipped_vlm_review"] = skipped_vlm_review
        review_row = _merge_non_method_managed_image_vlm_review_row(
            review_row,
            vlm_review,
            spec=spec,
            codex_result=codex_result,
            asset_record=asset_record,
        )
        payload = _replace_figure_review_row(
            payload,
            figure_id=figure_id,
            replacement_row=review_row,
        )
        persisted_vlm_review = _as_dict(review_row.get("vlm_review", {})) or vlm_review
        _write_codex_managed_image_status_with_vlm_review(
            paths=spec_paths,
            review_row=review_row,
            vlm_review=persisted_vlm_review,
        )
        review_attempts.append(
            {
                "figure_id": figure_id,
                "attempt_index": 1,
                "prompt_path": str(spec_paths["codex_method_figure_prompt_path"]),
                "codex_success": bool(codex_result.get("success", False)),
                "review_status": _as_text(review_row.get("review_status", "")),
                "review_approved": _review_status_is_approved(
                    _as_text(review_row.get("review_status", ""))
                ),
                "review_mode": _as_text(review_row.get("review_mode", "")),
                "vlm_review": persisted_vlm_review,
            }
        )
    return payload, review_attempts


def _build_figure_cards_payload(
    *,
    project_dir: Path,
    paper_figure_data_payload: dict[str, Any],
    figure_manifest_payload: dict[str, Any],
    figure_review_payload: dict[str, Any],
) -> dict[str, Any]:
    review_status_by_id = _figure_review_status_by_id(figure_review_payload)
    render_log_by_id = _figure_manifest_rows_by_id(figure_manifest_payload)
    figure_cards: list[dict[str, Any]] = []

    for codex_spec in _codex_managed_image_figure_specs(paper_figure_data_payload):
        codex_figure_id = _as_text(codex_spec.get("figure_id", ""))
        if not codex_figure_id:
            continue
        codex_render_log_row = render_log_by_id.get(codex_figure_id, {})
        codex_asset_paths = {
            key: value
            for key, value in (
                _as_dict(codex_render_log_row.get("asset_paths", {}))
                or _as_dict(codex_spec.get("asset_paths", {}))
            ).items()
            if value and (project_dir / str(value)).exists()
        }
        codex_asset_paths = _asset_paths_with_png_pdf_sidecar(
            project_dir=project_dir,
            asset_paths=codex_asset_paths,
        )
        codex_asset_semantics = _asset_semantics_for_visual_artifact(
            artifact_kind="figure",
            asset_paths=codex_asset_paths,
        )
        codex_asset_semantics = _merge_declared_asset_semantics(
            codex_asset_semantics,
            codex_render_log_row,
        )
        asset_generation_backend = _as_text(
            codex_render_log_row.get(
                "asset_generation_backend",
                codex_spec.get("asset_generation_backend", ""),
            )
        )
        if (
            _method_figure_backend_is_png_only(asset_generation_backend)
        ):
            codex_asset_semantics["asset_semantics"]["raster_backed"] = True
        figure_cards.append(
            {
                "schema_version": FIGURE_CARDS_MANIFEST_SCHEMA_VERSION,
                "figure_id": codex_figure_id,
                "figure_path": _as_text(codex_asset_paths.get("png_path", "")),
                "figure_type": (
                    "appendix"
                    if _as_text(codex_spec.get("role", "main"), default="main")
                    == "appendix"
                    else "main"
                ),
                "allowed_locations": [
                    _as_text(item)
                    for item in _as_list(codex_spec.get("allowed_locations", []))
                    if _as_text(item)
                ],
                "allowed_claim_ids": [
                    _as_text(item)
                    for item in _as_list(codex_spec.get("claim_ids", []))
                    if _as_text(item)
                ],
                "data_source_ids": [
                    _as_text(item)
                    for item in _as_list(codex_spec.get("source_evidence_ids", []))
                    if _as_text(item)
                ],
                "review_status": review_status_by_id.get(codex_figure_id, "blocked"),
                "review_mode": "codex_asset",
                "caption_intent": _as_text(codex_spec.get("caption_intent", "")),
                "asset_paths": codex_asset_paths,
                **codex_asset_semantics,
                "asset_generation_backend": asset_generation_backend,
                "figure_source_mode": "codex_managed",
                "artifact_kind": "figure",
                "prompt_kind": _as_text(codex_spec.get("prompt_kind", "")),
            }
        )

    for spec in _iter_local_visual_specs(paper_figure_data_payload):
        if not isinstance(spec, dict):
            continue
        figure_id = _as_text(spec.get("figure_id", ""))
        if not figure_id:
            continue
        role = _as_text(spec.get("role", "main"), default="main")
        filename = _as_text(spec.get("filename", ""), default=f"{figure_id}.png")
        review_status = review_status_by_id.get(figure_id, "blocked")
        render_log_row = render_log_by_id.get(figure_id, {})
        png_rel_path = f"figures/{filename}"
        asset_paths = (
            _as_dict(render_log_row.get("asset_paths", {}))
            if _review_status_is_approved(review_status)
            else {}
        )
        if (
            _review_status_is_approved(review_status)
            and not asset_paths
            and (project_dir / png_rel_path).exists()
        ):
            asset_paths = {"png_path": png_rel_path}
        asset_paths = _asset_paths_with_png_pdf_sidecar(
            project_dir=project_dir,
            asset_paths=asset_paths,
        )
        artifact_kind = _artifact_kind_for_spec(spec)
        asset_semantics = _asset_semantics_for_visual_artifact(
            artifact_kind=artifact_kind,
            asset_paths=asset_paths,
        )
        figure_cards.append(
            {
                "schema_version": FIGURE_CARDS_MANIFEST_SCHEMA_VERSION,
                "figure_id": figure_id,
                "figure_path": (
                    png_rel_path
                    if _review_status_is_approved(review_status)
                    and (project_dir / png_rel_path).exists()
                    else ""
                ),
                "figure_type": "appendix" if role == "appendix" else "main",
                "allowed_locations": [_as_text(spec.get("section_key", role), default=role)],
                "allowed_claim_ids": [
                    _as_text(item)
                    for item in _as_list(spec.get("claim_ids", []))
                    if _as_text(item)
                ],
                "data_source_ids": [
                    _as_text(item)
                    for item in _as_list(spec.get("source_evidence_ids", []))
                    if _as_text(item)
                ],
                "review_status": review_status,
                "review_mode": "heuristic",
                "plot_kind": _as_text(render_log_row.get("plot_kind", spec.get("plot_kind", ""))),
                "style": _as_text(render_log_row.get("style", spec.get("style", ""))),
                "caption_intent": _as_text(spec.get("caption_intent", "")),
                "planner_decisions": _as_dict(spec.get("planner_decisions", {})),
                "render_contract": _as_dict(spec.get("render_contract", {})),
                "asset_paths": asset_paths,
                **asset_semantics,
                "figure_source_mode": "paper_figure_data",
                "artifact_kind": artifact_kind,
            }
        )

    main_ids = [
        _as_text(card.get("figure_id", ""))
        for card in figure_cards
        if _as_text(card.get("figure_type", "")) == "main"
    ]
    appendix_ids = [
        _as_text(card.get("figure_id", ""))
        for card in figure_cards
        if _as_text(card.get("figure_type", "")) == "appendix"
    ]
    payload = {
        "schema_version": FIGURE_CARDS_MANIFEST_SCHEMA_VERSION,
        "figure_card_count": len(figure_cards),
        "main_figure_card_ids": main_ids,
        "appendix_figure_card_ids": appendix_ids,
        "figure_cards": figure_cards,
    }
    figure_cards_dir = project_dir / "figure_cards"
    figure_cards_dir.mkdir(parents=True, exist_ok=True)
    for card in figure_cards:
        figure_id = _as_text(card.get("figure_id", ""))
        if not figure_id:
            continue
        atomic_write_json(
            figure_cards_dir / f"{figure_id}.json",
            card,
            ensure_ascii=False,
            indent=2,
        )
    atomic_write_json(
        figure_cards_dir / "manifest.json",
        payload,
        ensure_ascii=False,
        indent=2,
    )
    return payload


def _expected_visual_artifact_specs(
    paper_figure_data_payload: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    specs_by_id: dict[str, dict[str, Any]] = {}
    for codex_spec in _codex_managed_image_figure_specs(paper_figure_data_payload):
        codex_figure_id = _as_text(codex_spec.get("figure_id", ""))
        if not codex_figure_id:
            continue
        specs_by_id[codex_figure_id] = {
            "artifact_id": codex_figure_id,
            "artifact_kind": "figure",
            "role": _as_text(codex_spec.get("role", "main"), default="main"),
            "section_key": _as_text(
                codex_spec.get("section_key", codex_spec.get("role", "main")),
                default="main",
            ),
            "claim_ids": [
                _as_text(item)
                for item in _as_list(codex_spec.get("claim_ids", []))
                if _as_text(item)
            ],
            "data_source_ids": [
                _as_text(item)
                for item in _as_list(codex_spec.get("source_evidence_ids", []))
                if _as_text(item)
            ],
            "qa_gate_required": True,
        }
    for spec in _iter_local_visual_specs(paper_figure_data_payload):
        if not isinstance(spec, dict):
            continue
        figure_id = _as_text(spec.get("figure_id", ""))
        if not figure_id:
            continue
        role = _as_text(spec.get("role", "main"), default="main")
        specs_by_id[figure_id] = {
            "artifact_id": figure_id,
            "artifact_kind": _artifact_kind_for_spec(spec),
            "role": role,
            "section_key": _as_text(spec.get("section_key", role), default=role),
            "claim_ids": [
                _as_text(item)
                for item in _as_list(spec.get("claim_ids", []))
                if _as_text(item)
            ],
            "data_source_ids": [
                _as_text(item)
                for item in _as_list(spec.get("source_evidence_ids", []))
                if _as_text(item)
            ],
            "planner_decisions": _as_dict(spec.get("planner_decisions", {})),
            "render_contract": _as_dict(spec.get("render_contract", {})),
            "qa_gate_required": True,
        }
    return specs_by_id


def _artifact_review_adapter_input_payload(
    *,
    paper_figure_data_payload: dict[str, Any],
    figure_manifest_payload: dict[str, Any],
    figure_review_payload: dict[str, Any],
    figure_cards_manifest_payload: dict[str, Any],
    artifact_visual_qa_payload: dict[str, Any],
) -> dict[str, Any]:
    visual_artifacts = [
        {
            "artifact_id": _as_text(item.get("artifact_id", "")),
            "artifact_kind": _as_text(item.get("artifact_kind", "")),
            "role": _as_text(item.get("role", "")),
            "section_key": _as_text(item.get("section_key", "")),
            "review_status": _as_text(item.get("review_status", "")),
            "review_mode": _as_text(item.get("review_mode", "")),
            "approved": bool(item.get("approved", False)),
            "qa_gate_required": bool(item.get("qa_gate_required", False)),
            "claim_ids": _normalize_string_list(item.get("claim_ids", [])),
            "data_source_ids": _normalize_string_list(item.get("data_source_ids", [])),
            "asset_paths": _as_dict(item.get("asset_paths", {})),
            "canonical_asset_path": _as_text(item.get("canonical_asset_path", "")),
            "data_asset_path": _as_text(item.get("data_asset_path", "")),
            "preview_asset_path": _as_text(item.get("preview_asset_path", "")),
            "editable_sidecar_path": _as_text(item.get("editable_sidecar_path", "")),
            "asset_semantics": _as_dict(item.get("asset_semantics", {})),
            "planner_decisions": _as_dict(item.get("planner_decisions", {})),
            "render_contract": _as_dict(item.get("render_contract", {})),
        }
        for item in _as_list(artifact_visual_qa_payload.get("visual_artifacts", []))
        if isinstance(item, dict) and _as_text(item.get("artifact_id", ""))
    ]
    return {
        "schema_version": "paper_stage_v2_artifact_review_adapter_input_v1",
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "adapter_seam": "artifact_preparation_internal_review_adapter",
        "adapter_scope": "review_revision_advice_only",
        "decision_owner": "artifact_preparation_review_adapter",
        "instructions": {
            "review_adapter_may_recommend": [
                "review_status",
                "problems",
                "revision_actions",
                "label_compression_suggestions",
                "table_vs_figure_recommendation",
                "split_panel_or_appendix_suggestion",
            ],
            "fixed_code_must_validate": [
                "schema_validation",
                "artifact_id_validation",
                "evidence_id_validation",
                "deterministic_qa_gate",
                "renderer_execution",
                "file_writing",
                "asset_contract_validation",
                "hash_freeze",
            ],
            "do_not_render_or_generate_assets": True,
            "do_not_call_image_or_plotting_apis": True,
            "do_not_write_asset_files": True,
            "do_not_invent_artifact_ids": True,
            "do_not_invent_evidence_ids": True,
            "do_not_mark_deterministic_qa_passed": True,
            "do_not_emit_open_ended_next_step_advice": True,
        },
        "deterministic_visual_qa": {
            "expected_visual_artifact_count": int(
                artifact_visual_qa_payload.get("expected_visual_artifact_count", 0) or 0
            ),
            "missing_review_ids": _normalize_string_list(
                artifact_visual_qa_payload.get("missing_review_ids", [])
            ),
            "qa_gate_blocking_ids": _normalize_string_list(
                artifact_visual_qa_payload.get("qa_gate_blocking_ids", [])
            ),
            "approved_main_figure_ids": _normalize_string_list(
                artifact_visual_qa_payload.get("approved_main_figure_ids", [])
            ),
            "approved_appendix_figure_ids": _normalize_string_list(
                artifact_visual_qa_payload.get("approved_appendix_figure_ids", [])
            ),
            "approved_main_table_ids": _normalize_string_list(
                artifact_visual_qa_payload.get("approved_main_table_ids", [])
            ),
            "approved_appendix_table_ids": _normalize_string_list(
                artifact_visual_qa_payload.get("approved_appendix_table_ids", [])
            ),
            "blocked_visual_ids": _normalize_string_list(
                artifact_visual_qa_payload.get("blocked_visual_ids", [])
            ),
        },
        "visual_artifacts": visual_artifacts,
        "figure_reviews": _as_list(figure_review_payload.get("figure_reviews", [])),
        "figure_manifest_summary": {
            "main_figure_names": _as_list(figure_manifest_payload.get("main_figure_names", [])),
            "appendix_figure_names": _as_list(
                figure_manifest_payload.get("appendix_figure_names", [])
            ),
            "blocked_figures": _as_list(figure_manifest_payload.get("blocked_figures", [])),
            "render_log": _as_list(figure_manifest_payload.get("render_log", [])),
        },
        "figure_cards": _as_list(figure_cards_manifest_payload.get("figure_cards", [])),
        "paper_figure_data_sha256": _sha256_payload(paper_figure_data_payload),
        "figure_manifest_sha256": _sha256_payload(figure_manifest_payload),
        "figure_review_sha256": _sha256_payload(figure_review_payload),
        "figure_cards_manifest_sha256": _sha256_payload(figure_cards_manifest_payload),
        "artifact_visual_qa_pre_advice_sha256": _sha256_payload(
            artifact_visual_qa_payload
        ),
    }


def _artifact_review_adapter_prompt(adapter_input_payload: dict[str, Any]) -> str:
    compact_input = {
        "schema_version": adapter_input_payload.get("schema_version", ""),
        "adapter_seam": adapter_input_payload.get("adapter_seam", ""),
        "adapter_scope": adapter_input_payload.get("adapter_scope", ""),
        "instructions": adapter_input_payload.get("instructions", {}),
        "deterministic_visual_qa": adapter_input_payload.get(
            "deterministic_visual_qa", {}
        ),
        "visual_artifacts": adapter_input_payload.get("visual_artifacts", []),
        "figure_reviews": adapter_input_payload.get("figure_reviews", []),
    }
    return (
        "You are the artifact_preparation internal artifact review adapter for an "
        "AI4S-generic paper pipeline.\n"
        "Return only JSON. Do not use markdown.\n"
        "Your scope is review_revision_advice_only. You may recommend revisions, "
        "label compression, table-vs-figure changes, and appendix/split-panel changes.\n"
        "Do not emit next_step, optimization_direction, future_work, or other "
        "open-ended recommendation fields.\n"
        "Fixed Python owns schema validation, artifact/evidence ID validation, "
        "deterministic QA pass/fail, rendering, file writing, asset checks, hashes, "
        "freeze, and fail-closed gates.\n"
        "Do not render figures or tables, do not call image or plotting APIs, do not "
        "write asset files, do not invent artifact IDs or evidence IDs, and do not "
        "claim deterministic QA has passed.\n"
        "Output schema:\n"
        "{\n"
        '  "schema_version": "paper_stage_v2_artifact_review_adapter_output_v1",\n'
        f'  "paper_stage_impl": "{PAPER_STAGE_V2_IMPL}",\n'
        '  "adapter_seam": "artifact_preparation_internal_review_adapter",\n'
        '  "adapter_scope": "review_revision_advice_only",\n'
        '  "adapter_execution_mode": "codex_skill_adapter_output",\n'
        '  "decision_owner": "artifact_preparation_review_adapter",\n'
        '  "compatibility_status": "validated_codex_skill_adapter_output",\n'
        '  "adapter_input_sha256": "<provided below>",\n'
        '  "review_status": "passed | revision_recommended | blocked",\n'
        '  "artifact_reviews": [\n'
        "    {\n"
        '      "artifact_id": "<artifact_id from input>",\n'
        '      "affected_artifact_ids": ["<artifact_id from input>"],\n'
        '      "source_evidence_ids": ["<data_source_id from that artifact>"],\n'
        '      "review_status": "passed | revision_recommended | blocked",\n'
        '      "problems": [],\n'
        '      "revision_actions": [],\n'
        '      "label_compression_suggestions": [],\n'
        '      "table_vs_figure_recommendation": "",\n'
        '      "split_panel_or_appendix_suggestion": ""\n'
        "    }\n"
        "  ]\n"
        "}\n"
        "Every artifact_reviews item must include exactly the keys shown above. "
        "Use source_evidence_ids exactly; do not emit evidence_ids. "
        "Use empty arrays for list fields and empty strings for string fields when no "
        "problem is found. Every artifact review must reference only artifact IDs and "
        "data_source_ids from the adapter input.\n"
        "Adapter input sha256: "
        + _sha256_payload(adapter_input_payload)
        + "\n"
        "Adapter input JSON:\n"
        + json.dumps(compact_input, ensure_ascii=False, sort_keys=True)
    )


def _artifact_review_adapter_runner_paths(
    *,
    paths: dict[str, Path],
    attempt_index: int,
) -> dict[str, Path]:
    planner_dir = Path(paths["planner_dir"])
    if attempt_index <= 1:
        return {
            "parsed_output_path": Path(
                paths["artifact_review_adapter_parsed_output_path"]
            ),
            "stdout_path": Path(paths["artifact_review_adapter_stdout_path"]),
            "stderr_path": Path(paths["artifact_review_adapter_stderr_path"]),
            "events_output_path": Path(paths["artifact_review_adapter_events_path"]),
        }
    suffix = f"attempt{attempt_index}"
    return {
        "parsed_output_path": planner_dir
        / f"artifact_review_adapter_{suffix}_parsed_output.json",
        "stdout_path": planner_dir / f"artifact_review_adapter_{suffix}_stdout.txt",
        "stderr_path": planner_dir / f"artifact_review_adapter_{suffix}_stderr.txt",
        "events_output_path": planner_dir
        / f"artifact_review_adapter_{suffix}_events.jsonl",
    }


def _artifact_review_adapter_failure_reason(
    invocation_result: dict[str, Any],
) -> str:
    candidates = [
        _as_dict(invocation_result),
        _as_dict(invocation_result.get("docker_result", {})),
        _as_dict(
            _as_dict(invocation_result.get("docker_execution", {})).get(
                "docker_result", {}
            )
        ),
    ]
    for candidate in candidates:
        for field_name in ("backend_failure_reason", "validation_error"):
            reason = _as_text(candidate.get(field_name, ""))
            if reason:
                return reason
    return ""


def _artifact_review_adapter_retry_reason(
    invocation_result: dict[str, Any],
) -> str:
    if bool(invocation_result.get("schema_valid", False)):
        return ""
    # A non-empty response means the model ran; schema/business errors must
    # remain fail-closed instead of being retried as transport failures.
    if bool(invocation_result.get("final_output_present", False)) and not bool(
        invocation_result.get("final_output_empty", False)
    ):
        return ""
    from .codex_draft import _codex_artifact_adapter_transient_backend_retry_reason

    return _codex_artifact_adapter_transient_backend_retry_reason(
        invocation_result
    )


def _artifact_review_adapter_attempt_record(
    *,
    attempt_index: int,
    max_attempts: int,
    runner_paths: dict[str, Path],
    runner_result: dict[str, Any],
    adapter_ok: bool,
) -> dict[str, Any]:
    retry_reason = _artifact_review_adapter_retry_reason(runner_result)
    adapter_error = _artifact_review_adapter_failure_reason(runner_result)
    if not adapter_ok and not adapter_error:
        adapter_error = "artifact_review_adapter_output_missing"
    return {
        "attempt_index": attempt_index,
        "max_attempts": max_attempts,
        "adapter_ok": bool(adapter_ok),
        "adapter_error": adapter_error,
        "transient_backend_failure": bool(retry_reason),
        "retry_reason": retry_reason,
        "retryable_next_attempt": bool(
            retry_reason and attempt_index < max_attempts
        ),
        "runner_artifacts": {
            key: str(value) for key, value in runner_paths.items()
        },
        "runner_result": runner_result,
    }


def _artifact_review_adapter_transport_fallback_output(
    *,
    adapter_input_payload: dict[str, Any],
) -> dict[str, Any]:
    review_by_id = {
        _as_text(row.get("figure_id", "")): row
        for row in _as_list(adapter_input_payload.get("figure_reviews", []))
        if isinstance(row, dict) and _as_text(row.get("figure_id", ""))
    }
    artifact_reviews: list[dict[str, Any]] = []
    for artifact in _as_list(adapter_input_payload.get("visual_artifacts", [])):
        if not isinstance(artifact, dict):
            continue
        artifact_id = _as_text(artifact.get("artifact_id", ""))
        if not artifact_id:
            continue
        approved = bool(artifact.get("approved", False))
        existing_review = _as_dict(review_by_id.get(artifact_id, {}))
        problems = (
            []
            if approved
            else _normalize_string_list(existing_review.get("problems", []))
        )
        revision_actions = (
            []
            if approved
            else _normalize_string_list(
                existing_review.get("revision_actions", [])
            )
        )
        artifact_reviews.append(
            {
                "artifact_id": artifact_id,
                "affected_artifact_ids": [artifact_id],
                "source_evidence_ids": _normalize_string_list(
                    artifact.get("data_source_ids", [])
                ),
                "review_status": "passed" if approved else "blocked",
                "problems": problems,
                "revision_actions": revision_actions,
                "label_compression_suggestions": [],
                "table_vs_figure_recommendation": "",
                "split_panel_or_appendix_suggestion": "",
            }
        )
    return {
        "schema_version": "paper_stage_v2_artifact_review_adapter_output_v1",
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "adapter_seam": "artifact_preparation_internal_review_adapter",
        "adapter_scope": "review_revision_advice_only",
        "adapter_execution_mode": "deterministic_transport_fallback",
        "decision_owner": "artifact_preparation_review_adapter",
        "compatibility_status": "backend_exhausted_transport_fallback",
        "adapter_input_sha256": _sha256_payload(adapter_input_payload),
        "review_status": "blocked",
        "artifact_reviews": artifact_reviews,
    }


def _invoke_artifact_review_adapter(
    *,
    paths: dict[str, Path],
    adapter_input_payload: dict[str, Any],
) -> dict[str, Any]:
    from .codex_draft import _run_codex_exec

    prompt_text = _artifact_review_adapter_prompt(adapter_input_payload)
    atomic_write_text(
        paths["artifact_review_adapter_prompt_path"],
        prompt_text,
        encoding="utf-8",
    )
    adapter_schema_payload = _read_json(ARTIFACT_REVIEW_ADAPTER_OUTPUT_SCHEMA_PATH)
    atomic_write_json(
        paths["artifact_review_adapter_schema_path"],
        adapter_schema_payload,
        ensure_ascii=False,
        indent=2,
    )
    max_attempts = max(1, int(ARTIFACT_REVIEW_ADAPTER_RETRY_MAX_ATTEMPTS))
    adapter_output_path = Path(paths["artifact_review_adapter_output_path"])
    adapter_result: dict[str, Any] = {}
    adapter_output: dict[str, Any] = {}
    attempt_records: list[dict[str, Any]] = []
    for attempt_index in range(1, max_attempts + 1):
        runner_paths = _artifact_review_adapter_runner_paths(
            paths=paths,
            attempt_index=attempt_index,
        )
        for output_path in (
            adapter_output_path,
            runner_paths["parsed_output_path"],
        ):
            output_path.unlink(missing_ok=True)
        adapter_result = _run_codex_exec(
            role="artifact_review_adapter",
            prompt_text=prompt_text,
            working_dir=Path(paths["project_dir"]),
            output_schema_path=Path(paths["artifact_review_adapter_schema_path"]),
            final_output_path=adapter_output_path,
            parsed_output_path=runner_paths["parsed_output_path"],
            stdout_path=runner_paths["stdout_path"],
            stderr_path=runner_paths["stderr_path"],
            events_output_path=runner_paths["events_output_path"],
        )
        adapter_output = _read_json(adapter_output_path)
        adapter_ok = bool(adapter_result.get("schema_valid", False)) and bool(
            adapter_output
        )
        attempt_record = _artifact_review_adapter_attempt_record(
            attempt_index=attempt_index,
            max_attempts=max_attempts,
            runner_paths=runner_paths,
            runner_result=adapter_result,
            adapter_ok=adapter_ok,
        )
        attempt_records.append(attempt_record)
        if adapter_ok or not attempt_record["retryable_next_attempt"]:
            break

    adapter_invocation = dict(adapter_result)
    adapter_invocation["adapter_retry_attempts"] = attempt_records
    adapter_invocation["adapter_retry_attempt_count"] = len(attempt_records)
    adapter_invocation["adapter_retry_max_attempts"] = max_attempts
    adapter_invocation["adapter_retry_exhausted"] = bool(
        not adapter_output
        and attempt_records
        and len(attempt_records) >= max_attempts
        and bool(attempt_records[-1].get("transient_backend_failure", False))
    )
    adapter_invocation["adapter_selected_attempt_index"] = (
        int(attempt_records[-1].get("attempt_index", 0) or 0)
        if attempt_records
        else 0
    )
    adapter_invocation["adapter_failure_reason"] = (
        _artifact_review_adapter_failure_reason(adapter_invocation)
        or (
            _as_text(attempt_records[-1].get("adapter_error", ""))
            if attempt_records
            else ""
        )
    )
    if not adapter_output or not bool(adapter_result.get("schema_valid", False)):
        return {
            "adapter_output": {},
            "invocation_result": adapter_invocation,
        }
    return {
        "adapter_output": adapter_output,
        "invocation_result": adapter_invocation,
    }


def _known_artifact_source_evidence_ids(
    artifact_visual_qa_payload: dict[str, Any],
) -> tuple[set[str], dict[str, set[str]]]:
    known_evidence_ids: set[str] = set()
    evidence_ids_by_artifact: dict[str, set[str]] = {}
    for artifact in _as_list(artifact_visual_qa_payload.get("visual_artifacts", [])):
        if not isinstance(artifact, dict):
            continue
        artifact_id = _as_text(artifact.get("artifact_id", ""))
        if not artifact_id:
            continue
        evidence_ids = {
            _as_text(item)
            for item in _as_list(artifact.get("data_source_ids", []))
            if _as_text(item)
        }
        evidence_ids_by_artifact[artifact_id] = evidence_ids
        known_evidence_ids.update(evidence_ids)
    return known_evidence_ids, evidence_ids_by_artifact


def _canonicalize_artifact_review_adapter_output(
    payload: dict[str, Any],
    *,
    error_prefix: str,
) -> dict[str, Any]:
    canonical_payload = dict(payload)
    canonical_reviews: list[Any] = []
    for index, row in enumerate(_as_list(canonical_payload.get("artifact_reviews", []))):
        if not isinstance(row, dict):
            canonical_reviews.append(row)
            continue
        canonical_row = dict(row)
        artifact_id = _as_text(canonical_row.get("artifact_id", ""))

        evidence_ids_alias = _normalize_string_list(canonical_row.pop("evidence_ids", []))
        source_evidence_ids = _normalize_string_list(
            canonical_row.get("source_evidence_ids", [])
        )
        if evidence_ids_alias and source_evidence_ids and evidence_ids_alias != source_evidence_ids:
            raise RuntimeError(f"{error_prefix}:evidence_id_alias_conflict:{index}")
        if evidence_ids_alias and not source_evidence_ids:
            canonical_row["source_evidence_ids"] = evidence_ids_alias
        elif "source_evidence_ids" not in canonical_row:
            canonical_row["source_evidence_ids"] = []
        else:
            canonical_row["source_evidence_ids"] = source_evidence_ids

        affected_artifact_ids = _normalize_string_list(
            canonical_row.get("affected_artifact_ids", [])
        )
        if not affected_artifact_ids and artifact_id:
            affected_artifact_ids = [artifact_id]
        canonical_row["affected_artifact_ids"] = affected_artifact_ids

        for field_name in (
            "problems",
            "revision_actions",
            "label_compression_suggestions",
        ):
            canonical_row[field_name] = _normalize_string_list(
                canonical_row.get(field_name, [])
            )
        for field_name in (
            "table_vs_figure_recommendation",
            "split_panel_or_appendix_suggestion",
        ):
            canonical_row[field_name] = _review_adapter_string_field(
                canonical_row.get(field_name, "")
            )
        canonical_reviews.append(canonical_row)
    canonical_payload["artifact_reviews"] = canonical_reviews
    return canonical_payload


def _validate_artifact_review_adapter_output(
    *,
    payload: dict[str, Any],
    adapter_input_payload: dict[str, Any],
    artifact_visual_qa_payload: dict[str, Any],
    error_prefix: str,
) -> None:
    schema_payload = load_json_schema(ARTIFACT_REVIEW_ADAPTER_OUTPUT_SCHEMA_PATH)
    try:
        validate(instance=payload, schema=schema_payload)
    except ValidationError as exc:
        raise RuntimeError(f"{error_prefix}:schema:{exc.message or exc}") from exc
    adapter_execution_mode = _as_text(payload.get("adapter_execution_mode", ""))
    compatibility_status = _as_text(payload.get("compatibility_status", ""))
    expected_compatibility_status = {
        "codex_skill_adapter_output": "validated_codex_skill_adapter_output",
        "deterministic_transport_fallback": (
            "backend_exhausted_transport_fallback"
        ),
    }.get(adapter_execution_mode, "")
    if compatibility_status != expected_compatibility_status:
        raise RuntimeError(f"{error_prefix}:compatibility_status")
    if _as_text(payload.get("paper_stage_impl", "")) != PAPER_STAGE_V2_IMPL:
        raise RuntimeError(f"{error_prefix}:paper_stage_impl")
    if _as_text(payload.get("adapter_input_sha256", "")) != _sha256_payload(
        adapter_input_payload
    ):
        raise RuntimeError(f"{error_prefix}:adapter_input_sha256")
    if _as_text(payload.get("review_status", "")) not in (
        _VALID_ARTIFACT_REVIEW_ADAPTER_STATUSES
    ):
        raise RuntimeError(f"{error_prefix}:review_status")
    artifact_ids = {
        _as_text(item.get("artifact_id", ""))
        for item in _as_list(artifact_visual_qa_payload.get("visual_artifacts", []))
        if isinstance(item, dict) and _as_text(item.get("artifact_id", ""))
    }
    known_evidence_ids, evidence_ids_by_artifact = _known_artifact_source_evidence_ids(
        artifact_visual_qa_payload
    )
    for index, row in enumerate(_as_list(payload.get("artifact_reviews", []))):
        if not isinstance(row, dict):
            raise RuntimeError(f"{error_prefix}:artifact_reviews[{index}]")
        artifact_id = _as_text(row.get("artifact_id", ""))
        if artifact_id not in artifact_ids:
            raise RuntimeError(f"{error_prefix}:unknown_artifact_id:{artifact_id}")
        affected_artifact_ids = _normalize_string_list(
            row.get("affected_artifact_ids", [])
        )
        if artifact_id not in affected_artifact_ids:
            raise RuntimeError(f"{error_prefix}:affected_artifact_ids:{artifact_id}")
        for affected_id in affected_artifact_ids:
            if affected_id not in artifact_ids:
                raise RuntimeError(f"{error_prefix}:unknown_artifact_id:{affected_id}")
        source_evidence_ids = _normalize_string_list(row.get("source_evidence_ids", []))
        artifact_evidence_ids = set(evidence_ids_by_artifact.get(artifact_id, set()))
        for evidence_id in source_evidence_ids:
            if evidence_id not in known_evidence_ids:
                raise RuntimeError(f"{error_prefix}:unknown_evidence_id:{evidence_id}")
            if artifact_evidence_ids and evidence_id not in artifact_evidence_ids:
                raise RuntimeError(
                    f"{error_prefix}:artifact_evidence_id_mismatch:{artifact_id}:{evidence_id}"
                )
        review_status = _as_text(row.get("review_status", ""))
        if review_status not in _VALID_ARTIFACT_REVIEW_ADAPTER_STATUSES:
            raise RuntimeError(f"{error_prefix}:artifact_review_status:{artifact_id}")


def _artifact_review_adapter_summary(payload: dict[str, Any]) -> dict[str, Any]:
    artifact_reviews = [
        row
        for row in _as_list(payload.get("artifact_reviews", []))
        if isinstance(row, dict)
    ]
    structured_artifact_reviews = [
        {
            "artifact_id": _as_text(row.get("artifact_id", "")),
            "affected_artifact_ids": _normalize_string_list(
                row.get("affected_artifact_ids", [])
            ),
            "source_evidence_ids": _normalize_string_list(
                row.get("source_evidence_ids", [])
            ),
            "review_status": _as_text(row.get("review_status", "")),
            "problems": _normalize_string_list(row.get("problems", [])),
            "revision_actions": _normalize_string_list(row.get("revision_actions", [])),
            "label_compression_suggestions": _normalize_string_list(
                row.get("label_compression_suggestions", [])
            ),
            "table_vs_figure_recommendation": _as_text(
                row.get("table_vs_figure_recommendation", "")
            ),
            "split_panel_or_appendix_suggestion": _as_text(
                row.get("split_panel_or_appendix_suggestion", "")
            ),
        }
        for row in artifact_reviews
        if _as_text(row.get("artifact_id", ""))
    ]
    status_counts = {
        status: sum(
            1
            for row in structured_artifact_reviews
            if _as_text(row.get("review_status", "")) == status
        )
        for status in sorted(_VALID_ARTIFACT_REVIEW_ADAPTER_STATUSES)
    }
    return {
        "schema_version": "paper_stage_v2_artifact_review_advice_summary_v1",
        "adapter_seam": "artifact_preparation_internal_review_adapter",
        "adapter_scope": "review_revision_advice_only",
        "review_status": _as_text(payload.get("review_status", "")),
        "artifact_review_count": len(structured_artifact_reviews),
        "status_counts": status_counts,
        "affected_artifact_ids": sorted(
            {
                _as_text(artifact_id)
                for row in structured_artifact_reviews
                for artifact_id in _as_list(row.get("affected_artifact_ids", []))
                if _as_text(artifact_id)
            }
        ),
        "source_evidence_ids": sorted(
            {
                _as_text(evidence_id)
                for row in structured_artifact_reviews
                for evidence_id in _as_list(row.get("source_evidence_ids", []))
                if _as_text(evidence_id)
            }
        ),
        "artifact_reviews": structured_artifact_reviews,
    }


def _embed_artifact_review_advice(
    *,
    artifact_visual_qa_payload: dict[str, Any],
    adapter_output_payload: dict[str, Any],
    adapter_status_payload: dict[str, Any],
    paths: dict[str, Path],
) -> dict[str, Any]:
    payload = dict(artifact_visual_qa_payload)
    advice_by_artifact: dict[str, list[dict[str, Any]]] = {}
    for row in _as_list(adapter_output_payload.get("artifact_reviews", [])):
        if not isinstance(row, dict):
            continue
        for artifact_id in _normalize_string_list(row.get("affected_artifact_ids", [])):
            advice_by_artifact.setdefault(artifact_id, []).append(dict(row))
    visual_artifacts: list[dict[str, Any]] = []
    for artifact in _as_list(payload.get("visual_artifacts", [])):
        if not isinstance(artifact, dict):
            continue
        row = dict(artifact)
        artifact_id = _as_text(row.get("artifact_id", ""))
        row["review_advice"] = advice_by_artifact.get(artifact_id, [])
        visual_artifacts.append(row)
    payload["visual_artifacts"] = visual_artifacts
    payload["review_advisor"] = {
        "schema_version": "paper_stage_v2_artifact_review_advisor_record_v1",
        "adapter_seam": "artifact_preparation_internal_review_adapter",
        "adapter_scope": "review_revision_advice_only",
        "decision_owner": "artifact_preparation_review_adapter",
        "status_json": str(paths["artifact_review_adapter_status_path"]),
        "input_json": str(paths["artifact_review_adapter_input_path"]),
        "output_json": str(paths["artifact_review_adapter_output_path"]),
        "adapter_input_sha256": _as_text(
            adapter_status_payload.get("adapter_input_sha256", "")
        ),
        "adapter_output_sha256": _as_text(
            adapter_status_payload.get("adapter_output_sha256", "")
        ),
        "adapter_status_sha256": _sha256_payload(adapter_status_payload),
        "advice_summary": _artifact_review_adapter_summary(adapter_output_payload),
        "authority_boundary": {
            "deterministic_qa_owned_by_fixed_python": True,
            "advisor_may_not_set_approved": True,
            "advisor_may_not_clear_qa_gate_blocking_ids": True,
            "advisor_may_not_write_assets": True,
        },
    }
    validate_artifact_visual_qa_payload(
        payload,
        error_prefix="artifact_visual_qa_invalid",
    )
    return payload


def _materialize_artifact_review_adapter_output(
    *,
    paths: dict[str, Path],
    paper_figure_data_payload: dict[str, Any],
    figure_manifest_payload: dict[str, Any],
    figure_review_payload: dict[str, Any],
    figure_cards_manifest_payload: dict[str, Any],
    artifact_visual_qa_payload: dict[str, Any],
) -> dict[str, Any]:
    adapter_input_payload = _artifact_review_adapter_input_payload(
        paper_figure_data_payload=paper_figure_data_payload,
        figure_manifest_payload=figure_manifest_payload,
        figure_review_payload=figure_review_payload,
        figure_cards_manifest_payload=figure_cards_manifest_payload,
        artifact_visual_qa_payload=artifact_visual_qa_payload,
    )
    atomic_write_json(
        paths["artifact_review_adapter_input_path"],
        adapter_input_payload,
        ensure_ascii=False,
        indent=2,
    )
    # Persist the fixed-Python QA decision before the advisory adapter runs so
    # a transport failure cannot erase the canonical visual gate record.
    atomic_write_json(
        paths["artifact_visual_qa_path"],
        artifact_visual_qa_payload,
        ensure_ascii=False,
        indent=2,
    )
    adapter_result = _invoke_artifact_review_adapter(
        paths=paths,
        adapter_input_payload=adapter_input_payload,
    )
    adapter_output_payload = _as_dict(adapter_result.get("adapter_output", {}))
    invocation_result = _as_dict(adapter_result.get("invocation_result", {}))
    adapter_input_sha256 = _sha256_payload(adapter_input_payload)
    adapter_execution_source = "generated_review_adapter_output"
    adapter_fallback_reason = ""
    if not adapter_output_payload and bool(
        invocation_result.get("adapter_retry_exhausted", False)
    ):
        adapter_fallback_reason = _artifact_review_adapter_failure_reason(
            invocation_result
        )
        adapter_output_payload = _artifact_review_adapter_transport_fallback_output(
            adapter_input_payload=adapter_input_payload,
        )
        adapter_execution_source = (
            "generated_backend_exhausted_transport_fallback"
        )
    if not adapter_output_payload:
        adapter_failure_reason = _artifact_review_adapter_failure_reason(
            invocation_result
        )
        status_payload = {
            "schema_version": "paper_stage_v2_artifact_review_adapter_status_v1",
            "paper_stage_impl": PAPER_STAGE_V2_IMPL,
            "adapter_seam": "artifact_preparation_internal_review_adapter",
            "generated_at": utc_now_iso(),
            "adapter_execution_source": "blocked_missing_adapter_output",
            "adapter_execution_mode": "missing_required_adapter_output",
            "adapter_scope": "review_revision_advice_only",
            "adapter_input_path": str(paths["artifact_review_adapter_input_path"]),
            "adapter_output_path": str(paths["artifact_review_adapter_output_path"]),
            "adapter_input_sha256": adapter_input_sha256,
            "adapter_output_sha256": "",
            "review_adapter_invocation": invocation_result,
            "adapter_failure_reason": adapter_failure_reason,
            "authority_boundary": {
                "deterministic_qa_owned_by_fixed_python": True,
                "advisor_may_not_write_assets": True,
            },
        }
        atomic_write_json(
            paths["artifact_review_adapter_status_path"],
            status_payload,
            ensure_ascii=False,
            indent=2,
        )
        if adapter_failure_reason:
            raise RuntimeError(
                "artifact_review_adapter_invocation_failed:"
                f"{adapter_failure_reason}"
            )
        raise RuntimeError("artifact_review_adapter_output_missing")
    adapter_output_payload = _canonicalize_artifact_review_adapter_output(
        adapter_output_payload,
        error_prefix="artifact_review_adapter_output_invalid",
    )
    _validate_artifact_review_adapter_output(
        payload=adapter_output_payload,
        adapter_input_payload=adapter_input_payload,
        artifact_visual_qa_payload=artifact_visual_qa_payload,
        error_prefix="artifact_review_adapter_output_invalid",
    )
    atomic_write_json(
        paths["artifact_review_adapter_output_path"],
        adapter_output_payload,
        ensure_ascii=False,
        indent=2,
    )
    status_payload = {
        "schema_version": "paper_stage_v2_artifact_review_adapter_status_v1",
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "adapter_seam": "artifact_preparation_internal_review_adapter",
        "generated_at": utc_now_iso(),
        "adapter_execution_source": adapter_execution_source,
        "adapter_execution_mode": _as_text(
            adapter_output_payload.get("adapter_execution_mode", "")
        ),
        "adapter_scope": "review_revision_advice_only",
        "adapter_input_path": str(paths["artifact_review_adapter_input_path"]),
        "adapter_output_path": str(paths["artifact_review_adapter_output_path"]),
        "adapter_input_sha256": adapter_input_sha256,
        "adapter_output_sha256": _sha256_payload(adapter_output_payload),
        "review_adapter_invocation": invocation_result,
        "advice_summary": _artifact_review_adapter_summary(adapter_output_payload),
        "authority_boundary": {
            "deterministic_qa_owned_by_fixed_python": True,
            "advisor_may_not_set_approved": True,
            "advisor_may_not_clear_qa_gate_blocking_ids": True,
            "advisor_may_not_write_assets": True,
        },
    }
    if adapter_fallback_reason:
        status_payload["adapter_fallback_reason"] = adapter_fallback_reason
    atomic_write_json(
        paths["artifact_review_adapter_status_path"],
        status_payload,
        ensure_ascii=False,
        indent=2,
    )
    advised_visual_qa_payload = _embed_artifact_review_advice(
        artifact_visual_qa_payload=artifact_visual_qa_payload,
        adapter_output_payload=adapter_output_payload,
        adapter_status_payload=status_payload,
        paths=paths,
    )
    return {
        "adapter_input": adapter_input_payload,
        "adapter_output": adapter_output_payload,
        "status": status_payload,
        "artifact_visual_qa": advised_visual_qa_payload,
    }


def _build_artifact_visual_qa_payload(
    *,
    paper_figure_data_payload: dict[str, Any],
    figure_review_payload: dict[str, Any],
    figure_cards_manifest_payload: dict[str, Any],
) -> dict[str, Any]:
    expected_specs = _expected_visual_artifact_specs(paper_figure_data_payload)
    review_by_id = {
        _as_text(item.get("figure_id", "")): item
        for item in _as_list(figure_review_payload.get("figure_reviews", []))
        if isinstance(item, dict) and _as_text(item.get("figure_id", ""))
    }
    card_by_id = {
        _as_text(item.get("figure_id", "")): item
        for item in _as_list(figure_cards_manifest_payload.get("figure_cards", []))
        if isinstance(item, dict) and _as_text(item.get("figure_id", ""))
    }
    visual_artifacts: list[dict[str, Any]] = []
    missing_review_ids: list[str] = []
    qa_gate_blocking_ids: list[str] = []
    for artifact_id, expected_spec in expected_specs.items():
        review_row = _as_dict(review_by_id.get(artifact_id, {}))
        card_row = _as_dict(card_by_id.get(artifact_id, {}))
        if not review_row:
            missing_review_ids.append(artifact_id)
        review_status = _as_text(review_row.get("review_status", "missing_review"))
        review_mode = _as_text(review_row.get("review_mode", "missing_review"))
        role = _as_text(expected_spec.get("role", "main"), default="main").lower()
        artifact_kind = _as_text(expected_spec.get("artifact_kind", "")).lower()
        if artifact_kind not in _VALID_ARTIFACT_KINDS:
            artifact_kind = _artifact_kind_for_card(card_row) if card_row else "figure"
        qa_gate_required = bool(expected_spec.get("qa_gate_required", False))
        approved = _review_status_is_approved(review_status)
        if qa_gate_required and not approved and artifact_id not in qa_gate_blocking_ids:
            qa_gate_blocking_ids.append(artifact_id)
        asset_paths = _as_dict(card_row.get("asset_paths", {}))
        asset_semantics = _asset_semantics_for_visual_artifact(
            artifact_kind=artifact_kind,
            asset_paths=asset_paths,
        )
        asset_semantics = _merge_declared_asset_semantics(
            asset_semantics,
            card_row,
        )
        visual_artifacts.append(
            {
                "artifact_id": artifact_id,
                "artifact_kind": artifact_kind,
                "role": role if role in _VALID_VISUAL_ROLES else "main",
                "section_key": _as_text(expected_spec.get("section_key", role), default=role),
                "review_status": review_status,
                "review_mode": review_mode,
                "approved": approved,
                "exhaustion_resolution": copy.deepcopy(
                    _as_dict(review_row.get("exhaustion_resolution", {}))
                ),
                "qa_gate_required": qa_gate_required,
                "figure_path": _as_text(card_row.get("figure_path", "")),
                "asset_paths": asset_paths,
                **asset_semantics,
                "asset_generation_backend": _as_text(
                    card_row.get("asset_generation_backend", "")
                ),
                "planner_decisions": _as_dict(
                    expected_spec.get("planner_decisions", {})
                ),
                "render_contract": _as_dict(expected_spec.get("render_contract", {})),
                "claim_ids": [
                    _as_text(item)
                    for item in _as_list(expected_spec.get("claim_ids", []))
                    if _as_text(item)
                ],
                "data_source_ids": [
                    _as_text(item)
                    for item in _as_list(expected_spec.get("data_source_ids", []))
                    if _as_text(item)
                ],
            }
        )
    payload = {
        "schema_version": PAPER_STAGE_V2_ARTIFACT_VISUAL_QA_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "subflow_id": "artifact_preparation",
        "canonical_owner_subflow_id": "artifact_preparation",
        "canonical_internal_step_id": "artifact_preparation_review_advisory",
        "compatibility_source_subflow_id": "artifact_plan_local_plotting",
        "visual_gate_mode": _visual_gate_mode(),
        "expected_visual_artifact_count": len(expected_specs),
        "reviewed_visual_artifact_count": len(visual_artifacts),
        "missing_review_ids": missing_review_ids,
        "qa_gate_blocking_ids": qa_gate_blocking_ids,
        "approved_main_figure_ids": [
            row["artifact_id"]
            for row in visual_artifacts
            if row["approved"] and row["artifact_kind"] == "figure" and row["role"] == "main"
        ],
        "approved_appendix_figure_ids": [
            row["artifact_id"]
            for row in visual_artifacts
            if row["approved"] and row["artifact_kind"] == "figure" and row["role"] == "appendix"
        ],
        "approved_main_table_ids": [
            row["artifact_id"]
            for row in visual_artifacts
            if row["approved"] and row["artifact_kind"] == "table" and row["role"] == "main"
        ],
        "approved_appendix_table_ids": [
            row["artifact_id"]
            for row in visual_artifacts
            if row["approved"] and row["artifact_kind"] == "table" and row["role"] == "appendix"
        ],
        "blocked_visual_ids": [
            row["artifact_id"] for row in visual_artifacts if not row["approved"]
        ],
        "visual_artifacts": visual_artifacts,
    }
    validate_artifact_visual_qa_payload(
        payload,
        error_prefix="artifact_visual_qa_invalid",
    )
    return payload


def run_artifact_preparation_rendering(
    *,
    paths: dict[str, Path],
) -> dict[str, Any]:
    (
        paper_package_manifest,
        registry,
        claim_graph,
        artifact_plan,
    ) = _load_required_plotting_inputs(paths)

    paper_figure_data_payload = _build_paper_figure_data_payload(
        paths=paths,
        paper_package_manifest=paper_package_manifest,
        registry=registry,
        claim_graph=claim_graph,
        artifact_plan=artifact_plan,
    )
    atomic_write_json(
        paths["paper_figure_data_path"],
        paper_figure_data_payload,
        ensure_ascii=False,
        indent=2,
    )

    managed_image_results: list[dict[str, Any]] = []
    for managed_spec in _codex_managed_image_figure_specs(paper_figure_data_payload):
        if _as_text(managed_spec.get("figure_id", "")) == "main_method_overview":
            continue
        managed_result = _load_reusable_managed_image_candidate(
            paths=paths,
            paper_figure_data_payload=paper_figure_data_payload,
            spec=managed_spec,
        )
        if not managed_result:
            managed_result = _invoke_codex_managed_image_figure_once(
                paths=paths,
                paper_figure_data_payload=paper_figure_data_payload,
                spec=managed_spec,
            )
        paper_figure_data_payload = _apply_codex_managed_image_figure_result(
            paper_figure_data_payload,
            spec=managed_spec,
            codex_result=managed_result,
        )
        managed_image_results.append(managed_result)
        atomic_write_json(
            paths["paper_figure_data_path"],
            paper_figure_data_payload,
            ensure_ascii=False,
            indent=2,
        )

    (
        paper_figure_data_payload,
        codex_result,
        figure_manifest_payload,
        figure_review_payload,
        method_figure_review_attempts,
    ) = _run_codex_method_figure_review_retry_loop(
        paths=paths,
        paper_figure_data_payload=paper_figure_data_payload,
    )
    (
        paper_figure_data_payload,
        figure_review_payload,
        managed_image_results,
        managed_image_review_attempts,
    ) = _run_non_method_codex_managed_image_review_retry_loop(
        paths=paths,
        paper_figure_data_payload=paper_figure_data_payload,
        figure_review_payload=figure_review_payload,
        managed_image_results=managed_image_results,
    )
    atomic_write_json(
        paths["paper_figure_data_path"],
        paper_figure_data_payload,
        ensure_ascii=False,
        indent=2,
    )
    atomic_write_json(
        paths["figure_review_path"],
        figure_review_payload,
        ensure_ascii=False,
        indent=2,
    )
    figure_manifest_payload = _materialize_png_pdf_sidecars_for_figure_manifest(
        project_dir=Path(paths["project_dir"]),
        figure_manifest_payload=figure_manifest_payload,
    )
    atomic_write_json(
        paths["figure_manifest_path"],
        figure_manifest_payload,
        ensure_ascii=False,
        indent=2,
    )
    figure_cards_manifest_payload = _build_figure_cards_payload(
        project_dir=Path(paths["project_dir"]),
        paper_figure_data_payload=paper_figure_data_payload,
        figure_manifest_payload=figure_manifest_payload,
        figure_review_payload=figure_review_payload,
    )
    artifact_visual_qa_payload = _build_artifact_visual_qa_payload(
        paper_figure_data_payload=paper_figure_data_payload,
        figure_review_payload=figure_review_payload,
        figure_cards_manifest_payload=figure_cards_manifest_payload,
    )
    review_adapter_materialization = _materialize_artifact_review_adapter_output(
        paths=paths,
        paper_figure_data_payload=paper_figure_data_payload,
        figure_manifest_payload=figure_manifest_payload,
        figure_review_payload=figure_review_payload,
        figure_cards_manifest_payload=figure_cards_manifest_payload,
        artifact_visual_qa_payload=artifact_visual_qa_payload,
    )
    artifact_visual_qa_payload = _as_dict(
        review_adapter_materialization.get("artifact_visual_qa", {})
    )
    validate_artifact_visual_qa_assets(
        project_dir=Path(paths["project_dir"]),
        artifact_visual_qa_payload=artifact_visual_qa_payload,
        error_prefix="artifact_visual_qa_asset_invalid",
    )
    atomic_write_json(
        paths["artifact_visual_qa_path"],
        artifact_visual_qa_payload,
        ensure_ascii=False,
        indent=2,
    )

    core_paths = [
        paths["paper_figure_data_path"],
        paths["figure_manifest_path"],
        paths["figure_review_path"],
        paths["artifact_visual_qa_path"],
        paths["figure_cards_manifest_path"],
        paths["codex_method_figure_status_path"],
        paths["artifact_review_adapter_input_path"],
        paths["artifact_review_adapter_output_path"],
        paths["artifact_review_adapter_status_path"],
    ]
    missing_core_outputs = [str(path) for path in core_paths if not Path(path).exists()]
    attempted_figure_assets = [
        str(path)
        for path in (
            paths["main_method_figure_svg_path"],
            paths["main_method_figure_png_path"],
        )
        if Path(path).exists()
    ]
    missing_review_ids = _as_list(artifact_visual_qa_payload.get("missing_review_ids", []))
    qa_gate_blocking_ids = _as_list(
        artifact_visual_qa_payload.get("qa_gate_blocking_ids", [])
    )
    visual_qa_complete = not missing_review_ids and not qa_gate_blocking_ids
    completion_blocking_issues = list(missing_core_outputs)
    if missing_review_ids:
        completion_blocking_issues.append(
            "missing_review_ids:" + ",".join(_as_text(item) for item in missing_review_ids)
        )
    if qa_gate_blocking_ids:
        completion_blocking_issues.append(
            "qa_gate_blocking_ids:"
            + ",".join(_as_text(item) for item in qa_gate_blocking_ids)
        )
    completion_contract_satisfied = not completion_blocking_issues
    managed_specs = _codex_managed_image_figure_specs(paper_figure_data_payload)
    managed_results_by_id = {
        _as_text(result.get("figure_id", "")): result
        for result in [*managed_image_results, codex_result]
        if _as_text(result.get("figure_id", ""))
    }
    managed_status_paths = {
        _as_text(spec.get("figure_id", "")): str(
            _codex_managed_image_figure_paths(paths, spec)[
                "codex_method_figure_status_path"
            ]
        )
        for spec in managed_specs
        if _as_text(spec.get("figure_id", ""))
    }
    managed_attempted_assets = [
        str(path)
        for spec in managed_specs
        for path in (
            _codex_managed_image_figure_paths(paths, spec)[
                "main_method_figure_svg_path"
            ],
            _codex_managed_image_figure_paths(paths, spec)[
                "main_method_figure_png_path"
            ],
        )
        if Path(path).exists()
    ]
    managed_expected_outputs = [
        "figures/" + _as_text(spec.get("filename_png", ""), default=f"{_as_text(spec.get('figure_id', ''))}.png")
        for spec in managed_specs
        if _as_text(spec.get("figure_id", ""))
    ]
    managed_expected_outputs.extend(
        "figures/" + _as_text(spec.get("filename_svg", ""), default=f"{_as_text(spec.get('figure_id', ''))}.svg")
        for spec in managed_specs
        if _as_text(managed_results_by_id.get(_as_text(spec.get("figure_id", "")), {}).get("svg_path", ""))
    )
    bundle_payload = {
        "schema_version": PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "subflow_id": "artifact_plan_local_plotting",
        "display_name": "artifact plan + local plotting",
        "canonical_owner_subflow_id": "artifact_preparation",
        "canonical_internal_step_id": "artifact_preparation_rendering",
        "compatibility_status": "temporary_plot_bundle_compatibility_output",
        "compatibility_helper_entrypoint": "run_artifact_plan_local_plotting",
        "canonical_rendering_entrypoint": "run_artifact_preparation_rendering",
        "removal_condition": (
            "Remove plot_bundle.json and the artifact_plan_local_plotting shim "
            "after downstream callers consume artifact_preparation_bundle.json "
            "and artifact_preparation rendering outputs directly."
        ),
        "bundle_path": str(paths["plot_bundle_path"]),
        "status_file": str(paths["subflows_path"]),
        "implemented": True,
        "input_dependencies": [
            "paper_package_manifest.json",
            "paper_package_registry.json",
            "paper_package_claim_graph.json",
            "paper_package_artifact_plan.json",
        ],
        "expected_outputs": [
            "paper_figure_data.json",
            "figure_manifest.json",
            "figure_review.json",
            "artifact_visual_qa.json",
            "figure_cards/manifest.json",
            *managed_expected_outputs,
        ],
        "materialized_outputs": {
            "paper_figure_data_json": str(paths["paper_figure_data_path"]),
            "figure_manifest_json": str(paths["figure_manifest_path"]),
            "figure_review_json": str(paths["figure_review_path"]),
            "artifact_visual_qa_json": str(paths["artifact_visual_qa_path"]),
            "figure_cards_manifest_json": str(paths["figure_cards_manifest_path"]),
            "codex_method_figure_status_json": str(paths["codex_method_figure_status_path"]),
            "codex_managed_image_status_jsons": managed_status_paths,
            "artifact_review_adapter_input_json": str(
                paths["artifact_review_adapter_input_path"]
            ),
            "artifact_review_adapter_output_json": str(
                paths["artifact_review_adapter_output_path"]
            ),
            "artifact_review_adapter_status_json": str(
                paths["artifact_review_adapter_status_path"]
            ),
        },
        "attempted_figure_assets": _ordered_unique_strings(
            [*attempted_figure_assets, *managed_attempted_assets]
        ),
        "codex_managed_image_figures": [
            {
                "figure_id": _as_text(spec.get("figure_id", "")),
                "success": bool(
                    managed_results_by_id.get(
                        _as_text(spec.get("figure_id", "")),
                        {},
                    ).get("success", False)
                ),
                "reason": _as_text(
                    managed_results_by_id.get(
                        _as_text(spec.get("figure_id", "")),
                        {},
                    ).get("reason", "")
                ),
                "asset_generation_backend": _as_text(
                    managed_results_by_id.get(
                        _as_text(spec.get("figure_id", "")),
                        {},
                    ).get("asset_generation_backend", "")
                ),
                "status_path": managed_status_paths.get(
                    _as_text(spec.get("figure_id", "")),
                    "",
                ),
                "png_path": _as_text(
                    managed_results_by_id.get(
                        _as_text(spec.get("figure_id", "")),
                        {},
                    ).get("png_path", "")
                ),
                "svg_path": _as_text(
                    managed_results_by_id.get(
                        _as_text(spec.get("figure_id", "")),
                        {},
                    ).get("svg_path", "")
                ),
            }
            for spec in managed_specs
            if _as_text(spec.get("figure_id", ""))
        ],
        "codex_method_figure": {
            "success": bool(codex_result.get("success", False)),
            "reason": _as_text(codex_result.get("reason", "")),
            "asset_generation_backend": _as_text(
                codex_result.get("asset_generation_backend", "")
            ),
            "svg_path": _as_text(codex_result.get("svg_path", "")),
            "png_path": _as_text(codex_result.get("png_path", "")),
        },
        "codex_method_figure_review_retry": {
            "schema_version": "paper_stage_v2_codex_method_figure_review_retry_v1",
            "initial_attempts": 1,
            "max_repair_attempts": _method_figure_review_max_repair_attempts(),
            "max_total_attempts": _method_figure_review_max_total_attempts(),
            "max_attempts": _method_figure_review_max_total_attempts(),
            "attempt_count": len(method_figure_review_attempts),
            "final_review_status": (
                _as_text(method_figure_review_attempts[-1].get("review_status", ""))
                if method_figure_review_attempts
                else ""
            ),
            "approved": bool(
                method_figure_review_attempts
                and method_figure_review_attempts[-1].get("review_approved", False)
            ),
            "attempts": method_figure_review_attempts,
        },
        "codex_managed_image_review_retry": {
            "schema_version": "paper_stage_v2_codex_managed_image_review_retry_v1",
            "initial_attempts": 1,
            "max_repair_attempts": _managed_image_review_max_repair_attempts(),
            "max_total_attempts": _managed_image_review_max_total_attempts(),
            "attempt_count_by_figure": {
                figure_id: len(
                    [
                        attempt
                        for attempt in managed_image_review_attempts
                        if _as_text(attempt.get("figure_id", "")) == figure_id
                    ]
                )
                for figure_id in _ordered_unique_strings(
                    [
                        _as_text(attempt.get("figure_id", ""))
                        for attempt in managed_image_review_attempts
                    ]
                )
            },
        },
        "codex_managed_image_review_attempts": managed_image_review_attempts,
        "visual_gate_call_telemetry": _aggregate_visual_gate_call_telemetry(
            [
                *[
                    {"figure_id": "main_method_overview", **attempt}
                    for attempt in method_figure_review_attempts
                ],
                *managed_image_review_attempts,
            ]
        ),
        "blocked_figure_count": len(
            _as_list(figure_manifest_payload.get("blocked_figures", []))
        ),
        "visual_qa_summary": {
            "reviewed_visual_artifact_count": int(
                artifact_visual_qa_payload.get("reviewed_visual_artifact_count", 0) or 0
            ),
            "missing_review_ids": _as_list(
                artifact_visual_qa_payload.get("missing_review_ids", [])
            ),
            "qa_gate_blocking_ids": _as_list(
                artifact_visual_qa_payload.get("qa_gate_blocking_ids", [])
            ),
            "approved_main_figure_ids": _as_list(
                artifact_visual_qa_payload.get("approved_main_figure_ids", [])
            ),
            "approved_appendix_figure_ids": _as_list(
                artifact_visual_qa_payload.get("approved_appendix_figure_ids", [])
            ),
            "approved_main_table_ids": _as_list(
                artifact_visual_qa_payload.get("approved_main_table_ids", [])
            ),
            "approved_appendix_table_ids": _as_list(
                artifact_visual_qa_payload.get("approved_appendix_table_ids", [])
            ),
            "blocked_visual_ids": _as_list(
                artifact_visual_qa_payload.get("blocked_visual_ids", [])
            ),
        },
        "artifact_review_adapter": {
            "adapter_seam": "artifact_preparation_internal_review_adapter",
            "adapter_scope": "review_revision_advice_only",
            "input_json": str(paths["artifact_review_adapter_input_path"]),
            "output_json": str(paths["artifact_review_adapter_output_path"]),
            "status_json": str(paths["artifact_review_adapter_status_path"]),
            "adapter_input_sha256": _sha256_payload(
                _as_dict(review_adapter_materialization.get("adapter_input", {}))
            ),
            "adapter_output_sha256": _sha256_payload(
                _as_dict(review_adapter_materialization.get("adapter_output", {}))
            ),
            "adapter_status_sha256": _sha256_payload(
                _as_dict(review_adapter_materialization.get("status", {}))
            ),
            "advice_summary": _artifact_review_adapter_summary(
                _as_dict(review_adapter_materialization.get("adapter_output", {}))
            ),
            "authority_boundary": {
                "deterministic_qa_owned_by_fixed_python": True,
                "advisor_may_not_set_approved": True,
                "advisor_may_not_clear_qa_gate_blocking_ids": True,
                "advisor_may_not_write_assets": True,
            },
        },
        "completion_contract_satisfied": completion_contract_satisfied,
        "missing_core_outputs": missing_core_outputs,
        "completion_blocking_issues": completion_blocking_issues,
        "notes": [
            "Compatibility output: artifact_preparation owns rendering, visual QA, and figure cards.",
            "Codex-managed Method figure and local scientific plotting outputs were attempted.",
            "Figure and table visual QA is explicitly materialized before writeup_inputs consumption.",
        ],
    }
    atomic_write_json(
        paths["plot_bundle_path"],
        bundle_payload,
        ensure_ascii=False,
        indent=2,
    )
    output_files = [
        str(paths["paper_figure_data_path"]),
        str(paths["figure_manifest_path"]),
        str(paths["figure_review_path"]),
        str(paths["artifact_visual_qa_path"]),
        str(paths["figure_cards_manifest_path"]),
        str(paths["artifact_review_adapter_input_path"]),
        str(paths["artifact_review_adapter_output_path"]),
        str(paths["artifact_review_adapter_status_path"]),
    ]
    return {
        "paper_figure_data": paper_figure_data_payload,
        "figure_manifest": figure_manifest_payload,
        "figure_review": figure_review_payload,
        "artifact_visual_qa": artifact_visual_qa_payload,
        "figure_cards_manifest": figure_cards_manifest_payload,
        "artifact_review_adapter": review_adapter_materialization,
        "codex_result": codex_result,
        "codex_method_figure_review_attempts": method_figure_review_attempts,
        "codex_managed_image_review_attempts": managed_image_review_attempts,
        "visual_gate_call_telemetry": bundle_payload[
            "visual_gate_call_telemetry"
        ],
        "bundle_payload": bundle_payload,
        "output_files": output_files,
        "completion_contract_satisfied": completion_contract_satisfied,
        "missing_core_outputs": missing_core_outputs,
        "completion_blocking_issues": completion_blocking_issues,
        "attempted_figure_assets": attempted_figure_assets,
        "visual_qa_complete": visual_qa_complete,
    }


def run_artifact_plan_local_plotting(
    *,
    paths: dict[str, Path],
) -> dict[str, Any]:
    return run_artifact_preparation_rendering(paths=paths)
