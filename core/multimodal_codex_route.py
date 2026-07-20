from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from core.multimodal_page_structure import (
    estimate_main_and_appendix_page_counts,
    page_section_markers_from_text,
    truncate_text_preserving_lines,
)
from core.multimodal_paper import (
    COMPUTE_DISCLOSURE_ROWS_KEY,
    LEGACY_COMPUTE_DISCLOSURE_ROWS_KEY,
    LEGACY_LICENSE_DISCLOSURE_ROWS_KEY,
    LICENSE_DISCLOSURE_ROWS_KEY,
    _path_hash_entry,
    _build_appendix_brief_payload,
    _build_result_table_rows,
    _deduped_appendix_cohort_target_summary,
    _normalize_primary_variant_metric_row_labels,
    _run_local_plot_aggregator,
    _sync_plot_artifact_hash_metadata,
    _writeup_manifest_source_sha,
    prepare_multimodal_project,
    run_multimodal_pdf_generation,
)
from core.paper_stage_paths import build_paper_stage_paths
from core.pypdf_compat import import_pdf_reader
from core.codex_docker_runner import CodexDockerRunner
from core.codex_cli_runner import CodexCliRunner
from core.paper_codex_docker import (
    build_paper_codex_session_container_name,
    build_paper_codex_session_status_path,
    cleanup_paper_codex_session_container,
)
from core.settings import Config, ExperimentConfig, PaperConfig
import scripts.multimodal_codex_content_reviewer as content_reviewer_script_module

try:
    import pymupdf
except ModuleNotFoundError:
    pymupdf = None

try:
    PdfReader = import_pdf_reader()
except ModuleNotFoundError:
    PdfReader = None


REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CODEX_ROUTE_SCRIPT = "scripts/multimodal_codex_paper_route.py"
DEFAULT_CODEX_CONTENT_REVIEWER_SCRIPT = "scripts/multimodal_codex_content_reviewer.py"
DEFAULT_CODEX_REVIEWER_SCRIPT = "scripts/multimodal_codex_paper_reviewer.py"
ROUTE_WORKSPACE_DIR_KEYS = (
    "route_dir",
    "inputs_dir",
    "draft_dir",
    "reviewer_dir",
    "render_dir",
    "reports_dir",
    "patch_manifests_dir",
)
ROUTE_STATUS_SCHEMA_VERSION = "paper_route_status_v2"
ROUTE_AUDIT_SCHEMA_VERSION = "paper_route_audit_v1"
PATCH_MANIFEST_SCHEMA_VERSION = "paper_codex_patch_manifest_v1"
LAYOUT_PATCH_STATE_SCHEMA_VERSION = "paper_codex_layout_patch_state_v1"
RENDER_MANIFEST_SCHEMA_VERSION = "paper_codex_route_render_manifest_v1"
PAGE_SUMMARIES_SCHEMA_VERSION = "paper_codex_route_page_summaries_v1"
PAGE_IMAGE_FILENAME_TEMPLATE = "page_{page_number:03d}.png"
PATCH_MANIFEST_FILENAME_RE = re.compile(r"patch_round_(\d+)\.json$")
PATCH_MANIFEST_FILENAME_TEMPLATE = "patch_round_{round_index:03d}.json"
MAX_PATCH_ROUNDS = 2
MAX_PDF_REVIEW_ATTEMPTS = 2
PDF_REVIEW_RETRY_BACKOFF_SECONDS = 5
WRITER_SESSION_ROLE = "writer"


def _base_disabled_result(reason: str) -> dict[str, Any]:
    return {
        "enabled": False,
        "success": False,
        "reason": str(reason or "").strip(),
        "project_dir": "",
        "pdf_path": "",
        "status_path": "",
        "manifest_path": "",
        "paper_path": "",
        "paper_source_mode": "",
        "final_closure_json": "",
        "experiment_materials_handoff_json": "",
        "writeup_inputs_manifest_json": "",
        "paper_route_mode": "codex_skills",
        "multimodal_route_status_path": "",
        "multimodal_route_inputs_path": "",
        "multimodal_route_input_snapshot_path": "",
        "multimodal_enhanced_paper_path": "",
        "multimodal_route_success": False,
        "multimodal_route_compile_fallback_to_native": False,
        "multimodal_route_compile_pipeline_success": False,
        "multimodal_route_compile_pdf_artifact_available": False,
        "multimodal_route_render_success": False,
        "multimodal_route_render_artifact_exists": False,
        "multimodal_route_render_manifest_path": "",
        "multimodal_route_render_pdf_path": "",
        "multimodal_route_render_latex_dir": "",
        "multimodal_route_render_page_images_dir": "",
        "multimodal_route_render_page_summaries_path": "",
        "multimodal_route_content_review_bundle_path": "",
        "multimodal_route_content_review_success": False,
        "multimodal_route_content_review_blocked": False,
        "multimodal_route_content_review_exhausted": False,
        "multimodal_route_content_review_reason": "",
        "multimodal_route_content_review_verdict": "",
        "multimodal_route_content_review_verdict_path": "",
        "multimodal_route_content_review_issue_packet_path": "",
        "multimodal_route_content_review_issue_count": 0,
        "multimodal_route_content_review_blocking_issue_count": 0,
        "multimodal_route_content_review_blocking_issue_ids": [],
        "multimodal_route_content_review_patch_round_count": 0,
        "multimodal_route_pdf_review_bundle_path": "",
        "multimodal_route_pdf_review_success": False,
        "multimodal_route_pdf_review_reason": "",
        "multimodal_route_pdf_review_verdict": "",
        "multimodal_route_pdf_review_verdict_path": "",
        "multimodal_route_pdf_review_issue_packet_path": "",
        "multimodal_route_pdf_review_issue_count": 0,
        "multimodal_route_pdf_review_blocking_issue_count": 0,
        "multimodal_route_pdf_review_blocking_issue_ids": [],
        "multimodal_route_pdf_review_status_path": "",
        "multimodal_route_review_success": False,
        "multimodal_route_review_verdict_path": "",
        "multimodal_route_review_issue_packet_path": "",
        "multimodal_route_reviewer_status_path": "",
        "multimodal_route_selected_paper_output_path": "",
        "multimodal_route_render_source_markdown_path": "",
        "multimodal_route_render_source_markdown_origin": "",
        "multimodal_route_render_source_markdown_sha256": "",
        "multimodal_route_compile_fallback": {},
        "multimodal_route_audit_path": "",
        "multimodal_route_published": False,
        "multimodal_route_published_with_content_review_exhausted": False,
        "multimodal_route_debug_mode": bool(PaperConfig.MULTIMODAL_CODEX_DEBUG_MODE),
        "multimodal_route_writer_session": {},
        "multimodal_route_writer_execution_diagnostics": {},
        "multimodal_route_writer_timeout_diagnostics": {},
        "multimodal_route_selected_route_result": "",
        "multimodal_route_publish_blocked_by_review": False,
        "multimodal_route_publish_blocked_by_page_budget": False,
        "multimodal_route_fallback_route": "",
        "multimodal_route_fallback_result": "",
        "multimodal_route_final_artifact_origin": "",
    }


def _read_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _read_json_value(path: Path) -> Any | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _sha256_file(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except Exception:
        return ""


def _normalize_string_list(values: Any) -> list[str]:
    if not isinstance(values, list):
        return []
    normalized: list[str] = []
    for value in values:
        text = str(value or "").strip()
        if text and text not in normalized:
            normalized.append(text)
    return normalized


def _safe_file_size(path: Path | None) -> int:
    if path is None:
        return 0
    try:
        return int(path.stat().st_size)
    except OSError:
        return 0


def _read_text_tail(path: Path, *, max_chars: int = 4000) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return ""
    return str(text or "")[-max_chars:]


def _route_issue_is_page_budget(issue: Any) -> bool:
    payload = issue if isinstance(issue, dict) else {}
    issue_id = str(payload.get("issue_id", "") or "").strip().lower()
    category = str(payload.get("category", "") or "").strip().lower()
    title = str(payload.get("title", "") or "").strip().lower()
    detail = str(payload.get("detail", "") or "").strip().lower()
    if issue_id in {
        "issue_main_page_budget",
        "pdf-page-budget-main-underflow",
        "pdf-page-budget-main-overflow",
        "page_budget_1",
        "layout_references_start_window",
    }:
        return True
    if category != "layout":
        return False
    return bool(
        "main paper must be exactly" in title
        or "main paper must be at most" in title
        or "main text ends after" in title
        or "references should begin after body text on page" in detail
        or "references appears at the top of page" in detail
        or "references begins partway through page" in detail
        or "main-page budget" in detail
        or (
            "estimated at" in detail
            and (
                "before appendix material" in detail
                or "before references/backmatter" in detail
            )
            and ("requires exactly" in detail or "allows at most" in detail)
        )
    )


def _page_budget_shortfall(page_budget: dict[str, Any] | None) -> int:
    payload = page_budget if isinstance(page_budget, dict) else {}
    policy = str(payload.get("policy", "exact") or "exact").strip().lower()
    expected_main_page_count = int(payload.get("expected_main_page_count", 0) or 0)
    actual_main_page_count = int(payload.get("actual_main_page_count", 0) or 0)
    if (
        policy == "exact"
        and expected_main_page_count > 0
        and actual_main_page_count > 0
        and actual_main_page_count < expected_main_page_count
    ):
        return expected_main_page_count - actual_main_page_count
    return 0


def _route_issue_requests_main_results_visual_emphasis(issue: Any) -> bool:
    payload = issue if isinstance(issue, dict) else {}
    issue_id = str(payload.get("issue_id", "") or "").strip().lower()
    category = str(payload.get("category", "") or "").strip().lower()
    title = str(payload.get("title", "") or "").strip().lower()
    detail = str(payload.get("detail", "") or "").strip().lower()
    if issue_id in {
        "layout_main_results_visuals_undersized",
        "layout_main_evidence_readability",
        "layout_main_float_pagination",
        "layout_alt_text_captions_main_figures",
    }:
        return True
    if issue_id == "figure_text_mismatch_figure1_cohort_labels":
        return True
    if category != "layout":
        return category == "figure_text_mismatch" and any(
            marker in f"{title}\n{detail}"
            for marker in (
                "cohort labels",
                "out of sync with the table",
                "variant identity is dropped",
            )
        )
    return any(
        marker in f"{title}\n{detail}"
        for marker in (
            "visuals undersized",
            "figure sequence fills pages",
            "fill pages",
            "main-result visual",
            "main results visual",
            "undersized",
            "standalone float pages",
            "detached onto separate pages",
            "alt-text-style captions",
            "literal image descriptions",
        )
    )


def _route_issue_requests_appendix_overview_page_break(issue: Any) -> bool:
    payload = issue if isinstance(issue, dict) else {}
    issue_id = str(payload.get("issue_id", "") or "").strip().lower()
    category = str(payload.get("category", "") or "").strip().lower()
    section_id = str(payload.get("section_id", "") or "").strip().lower()
    title = str(payload.get("title", "") or "").strip().lower()
    detail = str(payload.get("detail", "") or "").strip().lower()
    if issue_id in {
        "appendix-heading-orphaned-final-page",
        "appendix_orphaned_method_pipeline_heading",
    }:
        return True
    if category != "appendix_organization" and section_id != "appendix":
        return False
    return any(
        marker in f"{title}\n{detail}"
        for marker in (
            "stranded",
            "orphaned",
            "separated from its content",
            "begins on page",
            "resumes on page",
        )
    )


def _issue_packet_page_budget(issue_packet: dict[str, Any]) -> dict[str, Any]:
    payload = issue_packet if isinstance(issue_packet, dict) else {}
    page_budget = (
        payload.get("page_budget", {})
        if isinstance(payload.get("page_budget", {}), dict)
        else {}
    )
    expected_main_page_count = int(page_budget.get("expected_main_page_count", 0) or 0)
    actual_main_page_count = int(page_budget.get("actual_main_page_count", 0) or 0)
    policy = str(page_budget.get("policy", "exact") or "exact").strip().lower() or "exact"
    page_budget_mismatch = bool(page_budget.get("page_budget_mismatch", False))
    if expected_main_page_count > 0 and actual_main_page_count > 0:
        if policy == "upper_bound":
            page_budget_mismatch = bool(actual_main_page_count > expected_main_page_count)
        else:
            page_budget_mismatch = bool(actual_main_page_count != expected_main_page_count)

    issue_rows = (
        payload.get("issues", [])
        if isinstance(payload.get("issues", []), list)
        else []
    )
    for issue in issue_rows:
        if not _route_issue_is_page_budget(issue):
            continue
        title = str(issue.get("title", "") or "").strip().lower()
        detail = str(issue.get("detail", "") or "").strip().lower()
        for pattern in (
            r"main text ends after\s+(\d+)\s+pages?\s+instead of.*?exact\s+(\d+)",
            r"estimated\s+at\s+(\d+)\s+page\(s\).*?exactly\s+(\d+)",
            r"estimated\s+at\s+(\d+)\s+page\(s\).*?at most\s+(\d+)",
            r"only\s+(\d+)\s+main-text\s+pages.*?exact-?(\d+)-page",
        ):
            match = re.search(pattern, f"{title}\n{detail}")
            if match:
                actual_main_page_count = int(match.group(1))
                expected_main_page_count = int(match.group(2))
                if policy == "upper_bound":
                    page_budget_mismatch = bool(actual_main_page_count > expected_main_page_count)
                else:
                    page_budget_mismatch = bool(
                        actual_main_page_count != expected_main_page_count
                    )
                break
        if expected_main_page_count > 0 and actual_main_page_count > 0:
            break

    if (
        expected_main_page_count <= 0
        and actual_main_page_count <= 0
        and not page_budget_mismatch
    ):
        return {}
    return {
        "constraint": str(page_budget.get("constraint", "hard") or "hard").strip()
        or "hard",
        "policy": policy,
        "expected_main_page_count": expected_main_page_count,
        "actual_main_page_count": actual_main_page_count,
        "page_budget_mismatch": page_budget_mismatch,
    }


def _default_route_layout_patch_state() -> dict[str, Any]:
    return {
        "schema_version": LAYOUT_PATCH_STATE_SCHEMA_VERSION,
        "page_budget_anchor_active": False,
        "page_budget_anchor_count": 0,
        "page_budget": {},
        "page_budget_last_observed": {},
        "page_budget_source_issue_ids": [],
        "main_results_visual_emphasis_requested": False,
        "appendix_overview_page_break_requested": False,
        "source_issue_ids": [],
    }


def _read_layout_patch_state(path: Path) -> dict[str, Any]:
    payload = _read_json(path)
    if str(payload.get("schema_version", "") or "").strip() != LAYOUT_PATCH_STATE_SCHEMA_VERSION:
        return _default_route_layout_patch_state()
    state = _default_route_layout_patch_state()
    state.update(payload)
    state["page_budget_anchor_active"] = bool(state.get("page_budget_anchor_active", False))
    state["page_budget_anchor_count"] = max(0, int(state.get("page_budget_anchor_count", 0) or 0))
    state["main_results_visual_emphasis_requested"] = bool(
        state.get("main_results_visual_emphasis_requested", False)
    )
    state["appendix_overview_page_break_requested"] = bool(
        state.get("appendix_overview_page_break_requested", False)
    )
    state["source_issue_ids"] = _normalize_string_list(state.get("source_issue_ids", []))
    state["page_budget"] = (
        state.get("page_budget", {})
        if isinstance(state.get("page_budget", {}), dict)
        else {}
    )
    state["page_budget_last_observed"] = (
        state.get("page_budget_last_observed", {})
        if isinstance(state.get("page_budget_last_observed", {}), dict)
        else {}
    )
    state["page_budget_source_issue_ids"] = _normalize_string_list(
        state.get("page_budget_source_issue_ids", [])
    )
    return state


def _persist_layout_patch_state(
    *,
    project_dir: Path,
    route_paths: dict[str, Path],
    reviewer_result: dict[str, Any],
) -> dict[str, Any]:
    issue_packet_path = Path(
        str(
            reviewer_result.get("review_issue_packet_path", "")
            or route_paths["review_issue_packet_path"]
        )
    ).resolve()
    issue_packet = _read_json(issue_packet_path) if issue_packet_path.exists() else {}
    previous_state = _read_layout_patch_state(route_paths["layout_patch_state_path"])
    observed_page_budget = _issue_packet_page_budget(issue_packet)
    observed_page_budget_source_issue_ids = _normalize_string_list(
        [
            str(issue.get("issue_id", "") or "").strip()
            for issue in (
                issue_packet.get("issues", [])
                if isinstance(issue_packet.get("issues", []), list)
                else []
            )
            if isinstance(issue, dict) and _route_issue_is_page_budget(issue)
        ]
    )
    page_budget_intent = (
        previous_state.get("page_budget", {})
        if isinstance(previous_state.get("page_budget", {}), dict)
        else {}
    )
    page_budget_anchor_count = max(
        0,
        int(previous_state.get("page_budget_anchor_count", 0) or 0),
    )
    page_budget_anchor_active = bool(previous_state.get("page_budget_anchor_active", False))
    observed_shortfall = _page_budget_shortfall(observed_page_budget)
    if observed_shortfall > 0:
        page_budget_intent = {
            **observed_page_budget,
            "page_budget_mismatch": True,
        }
        page_budget_anchor_count = observed_shortfall
        page_budget_anchor_active = True
    elif not page_budget_intent:
        page_budget_intent = observed_page_budget
        page_budget_anchor_active = bool(
            _page_budget_shortfall(page_budget_intent) > 0
            or page_budget_intent.get("page_budget_mismatch", False)
        )
        if page_budget_anchor_active and page_budget_anchor_count <= 0:
            page_budget_anchor_count = _page_budget_shortfall(page_budget_intent)
    elif page_budget_anchor_active and page_budget_anchor_count <= 0:
        page_budget_anchor_count = _page_budget_shortfall(page_budget_intent)
    state = {
        "schema_version": LAYOUT_PATCH_STATE_SCHEMA_VERSION,
        "page_budget_anchor_active": bool(page_budget_anchor_active),
        "page_budget_anchor_count": int(page_budget_anchor_count or 0),
        "page_budget": page_budget_intent,
        "page_budget_last_observed": observed_page_budget,
        "page_budget_source_issue_ids": _normalize_string_list(
            [
                *previous_state.get("page_budget_source_issue_ids", []),
                *observed_page_budget_source_issue_ids,
            ]
        ),
        "main_results_visual_emphasis_requested": bool(
            previous_state.get("main_results_visual_emphasis_requested", False)
            or any(
                _route_issue_requests_main_results_visual_emphasis(issue)
                for issue in (
                    issue_packet.get("issues", [])
                    if isinstance(issue_packet.get("issues", []), list)
                    else []
                )
                if isinstance(issue, dict)
            )
        ),
        "appendix_overview_page_break_requested": bool(
            previous_state.get("appendix_overview_page_break_requested", False)
            or any(
                _route_issue_requests_appendix_overview_page_break(issue)
                for issue in (
                    issue_packet.get("issues", [])
                    if isinstance(issue_packet.get("issues", []), list)
                    else []
                )
                if isinstance(issue, dict)
            )
        ),
        "source_issue_ids": _normalize_string_list(
            [
                *previous_state.get("source_issue_ids", []),
                *(
                    [
                        str(issue.get("issue_id", "") or "").strip()
                        for issue in issue_packet.get("issues", [])
                    ]
                    if isinstance(issue_packet.get("issues", []), list)
                    else []
                ),
            ]
        ),
    }
    _write_json(route_paths["layout_patch_state_path"], state)
    return state


def _synthetic_page_budget_issue(page_budget: dict[str, Any]) -> dict[str, Any]:
    expected = int(page_budget.get("expected_main_page_count", 0) or 0)
    actual = int(page_budget.get("actual_main_page_count", 0) or 0)
    if expected <= 0:
        expected = actual
    policy = str(page_budget.get("policy", "exact") or "exact").strip().lower() or "exact"
    policy_phrase = "at most" if policy == "upper_bound" else "exactly"
    action_phrase = (
        "Compress the main text before References/backmatter; references and appendix pages do not count."
        if policy == "upper_bound"
        else (
            "Expand or compress the main text before References/backmatter; references and appendix pages do not count, "
            "but a page with body text before the References heading counts as main text."
        )
    )
    return {
        "issue_id": "issue_main_page_budget",
        "status": "open",
        "severity": "blocking",
        "category": "layout",
        "title": f"Main paper must be {policy_phrase} {expected} pages",
        "detail": (
            f"The rendered main paper is estimated at {actual} page(s) before References/backmatter, "
            f"but the package allows {policy_phrase} {expected}. {action_phrase}"
        ),
        "required_action": "layout_patch",
        "section_id": "Main Paper",
        "sentence_ids": [],
        "page_numbers": [],
        "claim_ids": [],
        "evidence_ids": [],
        "figure_ids": [],
        "citation_ids": [],
        "verification_result": "pending",
    }


def _page_budget_trigger_ids(trigger_issue_ids: list[str]) -> list[str]:
    page_budget_ids: list[str] = []
    for issue_id in trigger_issue_ids:
        payload = {"issue_id": str(issue_id or "").strip(), "category": "layout"}
        if _route_issue_is_page_budget(payload):
            normalized = str(issue_id or "").strip()
            if normalized and normalized not in page_budget_ids:
                page_budget_ids.append(normalized)
    return page_budget_ids


def _canonicalize_review_issue_packet_for_route(
    issue_packet: dict[str, Any] | None,
    *,
    layout_state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload = deepcopy(issue_packet) if isinstance(issue_packet, dict) else {}
    normalized_issues: list[dict[str, Any]] = []
    page_budget_source_issue_ids: list[str] = []
    for issue in (
        payload.get("issues", [])
        if isinstance(payload.get("issues", []), list)
        else []
    ):
        if not isinstance(issue, dict):
            continue
        normalized_issue = deepcopy(issue)
        if _route_issue_is_page_budget(normalized_issue):
            issue_id = str(normalized_issue.get("issue_id", "") or "").strip()
            if issue_id and issue_id not in page_budget_source_issue_ids:
                page_budget_source_issue_ids.append(issue_id)
            continue
        normalized_issues.append(normalized_issue)

    state_page_budget = (
        layout_state.get("page_budget", {})
        if isinstance(layout_state, dict)
        and isinstance(layout_state.get("page_budget", {}), dict)
        else {}
    )
    observed_page_budget = _issue_packet_page_budget(payload)
    page_budget = observed_page_budget or state_page_budget
    if page_budget:
        anchor_count = max(
            0,
            int(
                layout_state.get("page_budget_anchor_count", 0)
                if isinstance(layout_state, dict)
                else 0
            )
            or 0,
        )
        if anchor_count > 0:
            page_budget = {
                **page_budget,
                "page_budget_anchor_count": anchor_count,
            }
        payload["page_budget"] = page_budget
    if page_budget and (
        page_budget_source_issue_ids
        or bool(page_budget.get("page_budget_mismatch", False))
        or (
            bool(layout_state and layout_state.get("page_budget_anchor_active", False))
            and not bool(observed_page_budget)
        )
    ):
        synthetic_issue = _synthetic_page_budget_issue(page_budget)
        synthetic_issue["source_issue_ids"] = _normalize_string_list(
            [
                *page_budget_source_issue_ids,
                *(
                    layout_state.get("page_budget_source_issue_ids", [])
                    if isinstance(layout_state, dict)
                    and isinstance(layout_state.get("page_budget_source_issue_ids", []), list)
                    else []
                ),
            ]
        )
        normalized_issues.append(synthetic_issue)
    if (
        bool(layout_state and layout_state.get("main_results_visual_emphasis_requested", False))
        and not any(
            _route_issue_requests_main_results_visual_emphasis(issue)
            for issue in normalized_issues
        )
    ):
        normalized_issues.append(
            {
                "issue_id": "layout_main_results_visuals_undersized",
                "status": "open",
                "severity": "major",
                "category": "layout",
                "title": "Main-result visuals remain undersized for the forced layout",
                "detail": "Keep the deterministic main-result visual expansion active until the route completes.",
                "required_action": "layout_patch",
                "section_id": "main_text",
                "sentence_ids": [],
                "page_numbers": [],
                "claim_ids": [],
                "evidence_ids": [],
                "figure_ids": ["main_tm_delta_comparison", "main_result_table"],
                "citation_ids": [],
                "verification_result": "pending",
            }
        )
    if (
        bool(layout_state and layout_state.get("appendix_overview_page_break_requested", False))
        and not any(
            _route_issue_requests_appendix_overview_page_break(issue)
            for issue in normalized_issues
        )
    ):
        normalized_issues.append(
            {
                "issue_id": "appendix-heading-orphaned-final-page",
                "status": "open",
                "severity": "major",
                "category": "appendix_organization",
                "title": "Appendix subsection heading is stranded across pages 6-7",
                "detail": "Keep the deterministic appendix page-break repair active until the route completes.",
                "required_action": "layout_patch",
                "section_id": "appendix",
                "sentence_ids": [],
                "page_numbers": [],
                "claim_ids": [],
                "evidence_ids": [],
                "figure_ids": [],
                "citation_ids": [],
                "verification_result": "pending",
            }
        )

    payload["issues"] = normalized_issues
    payload["blocking_issue_ids"] = _normalize_string_list(
        [
            *(
                payload.get("blocking_issue_ids", [])
                if isinstance(payload.get("blocking_issue_ids", []), list)
                else []
            ),
            *[
                str(issue.get("issue_id", "") or "").strip()
                for issue in normalized_issues
                if str(issue.get("severity", "") or "").strip().lower() == "blocking"
            ],
        ]
    )
    payload["issue_count"] = len(normalized_issues)
    payload["blocking_issue_count"] = len(payload["blocking_issue_ids"])
    return payload


def _refresh_route_owned_plot_artifacts(
    *,
    project_dir: Path,
    disclosure_texts: dict[str, Any] | None = None,
) -> dict[str, Any]:
    paper_figure_data_path = project_dir / "paper_figure_data.json"
    payload = _read_json(paper_figure_data_path)
    if not payload:
        return {
            "updated": False,
            "reason": "paper_figure_data_missing",
            "aggregator_ran": False,
            "aggregator_success": False,
            "aggregator_output": "",
        }

    updated = False
    content_updated = False
    variant_metric_rows = (
        payload.get("variant_metric_rows", [])
        if isinstance(payload.get("variant_metric_rows", []), list)
        else []
    )
    normalized_variant_metric_rows = _normalize_primary_variant_metric_row_labels(
        variant_metric_rows
    )
    paired_rows = [
        row
        for row in normalized_variant_metric_rows
        if isinstance(row, dict)
        and str(row.get("evidence_id", "") or "").startswith("paired_metric_")
    ]
    expected_result_table_rows = _build_result_table_rows(
        paired_rows or normalized_variant_metric_rows
    )
    if normalized_variant_metric_rows != variant_metric_rows:
        payload["variant_metric_rows"] = normalized_variant_metric_rows
        payload["result_table_rows"] = expected_result_table_rows
        updated = True
        content_updated = True
    else:
        current_result_table_rows = (
            payload.get("result_table_rows", [])
            if isinstance(payload.get("result_table_rows", []), list)
            else []
        )
        if current_result_table_rows != expected_result_table_rows:
            payload["result_table_rows"] = expected_result_table_rows
            updated = True
            content_updated = True

    appendix_repro_rows = (
        payload.get("appendix_repro_rows", [])
        if isinstance(payload.get("appendix_repro_rows", []), list)
        else []
    )
    if appendix_repro_rows:
        cohort_summary = _deduped_appendix_cohort_target_summary(
            normalized_variant_metric_rows
        )
        refreshed_rows: list[dict[str, Any]] = []
        for row in appendix_repro_rows:
            if not isinstance(row, dict):
                refreshed_rows.append(row)
                continue
            normalized_row = dict(row)
            field = str(normalized_row.get("field", "") or "").strip().lower()
            if field == "cohort_target_count":
                normalized_row["value"] = cohort_summary
            refreshed_rows.append(normalized_row)
        if refreshed_rows != appendix_repro_rows:
            payload["appendix_repro_rows"] = refreshed_rows
            appendix_repro_rows = refreshed_rows
            updated = True
            content_updated = True

    if isinstance(disclosure_texts, dict) and disclosure_texts:
        refreshed_rows: list[dict[str, Any]] = []
        for row in appendix_repro_rows:
            if not isinstance(row, dict):
                refreshed_rows.append(row)
                continue
            normalized_row = dict(row)
            field = str(normalized_row.get("field", "") or "").strip().lower()
            if field == "compute":
                normalized_row["value"] = str(
                    disclosure_texts.get("compute_text", "") or normalized_row.get("value", "")
                ).strip()
                normalized_row["evidence"] = str(
                    disclosure_texts.get("compute_evidence", "")
                    or normalized_row.get("evidence", "")
                ).strip()
            elif field == "licenses":
                normalized_row["value"] = str(
                    disclosure_texts.get("license_text", "") or normalized_row.get("value", "")
                ).strip()
                normalized_row["evidence"] = str(
                    disclosure_texts.get("license_evidence", "")
                    or normalized_row.get("evidence", "")
                ).strip()
            refreshed_rows.append(normalized_row)
        if refreshed_rows != appendix_repro_rows:
            payload["appendix_repro_rows"] = refreshed_rows
            updated = True
            content_updated = True

    if updated:
        paper_figure_data_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    artifact_plan_path = project_dir / "artifact_plan.json"
    figure_manifest_path = project_dir / "figure_manifest.json"
    figure_review_path = project_dir / "figure_review.json"
    writeup_manifest_path = project_dir / "writeup_inputs" / "manifest.json"
    expected_artifact_plan_sha256 = _sha256_file(artifact_plan_path)
    writeup_manifest_payload = _read_json(writeup_manifest_path)
    expected_source_manifest_sha256 = (
        _writeup_manifest_source_sha(writeup_manifest_payload)
        if writeup_manifest_payload
        else ""
    )
    paper_figure_data_sha256 = _sha256_file(paper_figure_data_path)
    figure_manifest_payload = _read_json(figure_manifest_path)
    figure_review_payload = _read_json(figure_review_path)
    metadata_sync_needed = bool(
        payload.get("artifact_plan_sha256", "") != expected_artifact_plan_sha256
        or payload.get("source_manifest_sha256", "") != expected_source_manifest_sha256
        or (
            figure_manifest_payload
            and (
                str(figure_manifest_payload.get("artifact_plan_sha256", "") or "").strip()
                != expected_artifact_plan_sha256
                or str(
                    figure_manifest_payload.get("paper_figure_data_sha256", "") or ""
                ).strip()
                != paper_figure_data_sha256
                or str(
                    figure_manifest_payload.get("source_manifest_sha256", "") or ""
                ).strip()
                != expected_source_manifest_sha256
            )
        )
        or (
            figure_review_payload
            and (
                str(figure_review_payload.get("artifact_plan_sha256", "") or "").strip()
                != expected_artifact_plan_sha256
                or str(
                    figure_review_payload.get("paper_figure_data_sha256", "") or ""
                ).strip()
                != paper_figure_data_sha256
                or str(
                    figure_review_payload.get("source_manifest_sha256", "") or ""
                ).strip()
                != expected_source_manifest_sha256
            )
        )
    )

    aggregator_ran = False
    aggregator_success = False
    aggregator_output = ""
    auto_plot_script_path = project_dir / "auto_plot_aggregator.py"
    if content_updated and auto_plot_script_path.exists():
        aggregator_ran = True
        aggregator_success, aggregator_output = _run_local_plot_aggregator(project_dir)
    plot_hash_sync = _sync_plot_artifact_hash_metadata(
        paper_figure_data_path=paper_figure_data_path,
        artifact_plan_path=artifact_plan_path,
        figure_manifest_path=figure_manifest_path,
        figure_review_path=figure_review_path,
        source_manifest_sha256=expected_source_manifest_sha256,
        project_dir=project_dir,
    )
    if metadata_sync_needed or bool(plot_hash_sync.get("artifact_metadata_updated", False)):
        updated = True
    synced_payload = _read_json(paper_figure_data_path)
    synced_manifest = _read_json(figure_manifest_path)
    synced_review = _read_json(figure_review_path)
    synced_paper_figure_data_sha256 = _sha256_file(paper_figure_data_path)
    sync_valid = bool(
        synced_payload
        and str(synced_payload.get("artifact_plan_sha256", "") or "").strip()
        == expected_artifact_plan_sha256
        and str(synced_payload.get("source_manifest_sha256", "") or "").strip()
        == expected_source_manifest_sha256
        and (
            not synced_manifest
            or (
                str(synced_manifest.get("artifact_plan_sha256", "") or "").strip()
                == expected_artifact_plan_sha256
                and str(
                    synced_manifest.get("paper_figure_data_sha256", "") or ""
                ).strip()
                == synced_paper_figure_data_sha256
                and str(
                    synced_manifest.get("source_manifest_sha256", "") or ""
                ).strip()
                == expected_source_manifest_sha256
            )
        )
        and (
            not synced_review
            or (
                str(synced_review.get("artifact_plan_sha256", "") or "").strip()
                == expected_artifact_plan_sha256
                and str(
                    synced_review.get("paper_figure_data_sha256", "") or ""
                ).strip()
                == synced_paper_figure_data_sha256
                and str(
                    synced_review.get("source_manifest_sha256", "") or ""
                ).strip()
                == expected_source_manifest_sha256
            )
        )
    )
    package_build_sync = (
        plot_hash_sync.get("package_build_sync", {})
        if isinstance(plot_hash_sync.get("package_build_sync", {}), dict)
        else {}
    )
    writeup_inputs_manifest_sync = (
        plot_hash_sync.get("writeup_inputs_manifest_sync", {})
        if isinstance(plot_hash_sync.get("writeup_inputs_manifest_sync", {}), dict)
        else {}
    )
    if bool(package_build_sync.get("updated", False)):
        updated = True
    if bool(writeup_inputs_manifest_sync.get("updated", False)):
        updated = True

    return {
        "updated": updated,
        "content_updated": content_updated,
        "reason": "updated" if updated else "no_changes_needed",
        "aggregator_ran": aggregator_ran,
        "aggregator_success": aggregator_success,
        "aggregator_output": str(aggregator_output or "").strip(),
        "sync_valid": sync_valid,
        "package_build_sync": package_build_sync,
        "writeup_inputs_manifest_sync": writeup_inputs_manifest_sync,
    }


def _plot_refresh_success(plot_refresh: dict[str, Any] | None) -> bool:
    payload = plot_refresh if isinstance(plot_refresh, dict) else {}
    sync_valid = bool(payload.get("sync_valid", True))
    content_updated = bool(payload.get("content_updated", False))
    aggregator_success = bool(payload.get("aggregator_success", False))
    return bool(sync_valid and (not content_updated or aggregator_success))


def _select_existing_artifact_path(*candidate_paths: Path) -> Path | None:
    normalized_candidates = [Path(path).resolve() for path in candidate_paths]
    for candidate in normalized_candidates:
        if candidate.exists() and candidate.is_file():
            return candidate
    return normalized_candidates[0] if normalized_candidates else None


def _text_artifact_diagnostic(*candidate_paths: Path) -> dict[str, Any]:
    selected_path = _select_existing_artifact_path(*candidate_paths)
    if selected_path is None:
        return {
            "path": "",
            "exists": False,
            "size_bytes": 0,
            "tail": "",
        }
    exists = bool(selected_path.exists() and selected_path.is_file())
    return {
        "path": str(selected_path),
        "exists": exists,
        "size_bytes": _safe_file_size(selected_path if exists else None),
        "tail": _read_text_tail(selected_path) if exists else "",
    }


def _json_artifact_diagnostic(*candidate_paths: Path) -> dict[str, Any]:
    selected_path = _select_existing_artifact_path(*candidate_paths)
    if selected_path is None:
        return {
            "path": "",
            "exists": False,
            "size_bytes": 0,
            "payload": {},
            "raw_tail": "",
        }
    exists = bool(selected_path.exists() and selected_path.is_file())
    payload = _read_json_value(selected_path) if exists else None
    return {
        "path": str(selected_path),
        "exists": exists,
        "size_bytes": _safe_file_size(selected_path if exists else None),
        "payload": payload if payload is not None else {},
        "raw_tail": (
            _read_text_tail(selected_path)
            if exists and payload is None
            else ""
        ),
    }


def _recover_route_script_report_diagnostics(
    project_dir: Path,
    *,
    paths: dict[str, Path],
) -> dict[str, Any]:
    top_level_reports_dir = paths["reports_dir"]
    workspace_reports_dir = (
        paths["route_dir"] / "writer_workspace" / "package" / "codex_route" / "reports"
    ).resolve()
    writer_session_status_path = build_paper_codex_session_status_path(
        project_root=project_dir,
        role=WRITER_SESSION_ROLE,
    )
    return {
        "top_level_reports_dir": str(top_level_reports_dir),
        "writer_workspace_reports_dir": str(workspace_reports_dir),
        "writer_stdout": _text_artifact_diagnostic(
            top_level_reports_dir / "paper_codex_route_stdout.txt",
            workspace_reports_dir / "paper_codex_route_stdout.txt",
        ),
        "writer_stderr": _text_artifact_diagnostic(
            top_level_reports_dir / "paper_codex_route_stderr.txt",
            workspace_reports_dir / "paper_codex_route_stderr.txt",
        ),
        "writer_final": _json_artifact_diagnostic(
            top_level_reports_dir / "paper_codex_route_final.json",
            workspace_reports_dir / "paper_codex_route_final.json",
        ),
        "writer_parsed": _json_artifact_diagnostic(
            top_level_reports_dir / "paper_codex_route_parsed.json",
            workspace_reports_dir / "paper_codex_route_parsed.json",
        ),
        "writer_status": _json_artifact_diagnostic(
            paths["script_status_path"],
            workspace_reports_dir / "paper_codex_route_status.json",
        ),
        "planner_stdout": _text_artifact_diagnostic(
            top_level_reports_dir / "paper_codex_planner_stdout.txt",
            workspace_reports_dir / "paper_codex_planner_stdout.txt",
        ),
        "planner_stderr": _text_artifact_diagnostic(
            top_level_reports_dir / "paper_codex_planner_stderr.txt",
            workspace_reports_dir / "paper_codex_planner_stderr.txt",
        ),
        "planner_final": _json_artifact_diagnostic(
            top_level_reports_dir / "paper_codex_planner_final.json",
            workspace_reports_dir / "paper_codex_planner_final.json",
        ),
        "planner_parsed": _json_artifact_diagnostic(
            top_level_reports_dir / "paper_codex_planner_parsed.json",
            workspace_reports_dir / "paper_codex_planner_parsed.json",
        ),
        "planner_status": _json_artifact_diagnostic(
            top_level_reports_dir / "paper_codex_planner_status.json",
            workspace_reports_dir / "paper_codex_planner_status.json",
        ),
        "writer_session": _json_artifact_diagnostic(writer_session_status_path),
    }


def _build_route_script_timeout_diagnostics(
    project_dir: Path,
    *,
    paths: dict[str, Path],
    status_payload: dict[str, Any],
    stdout_tail: str,
    stderr_tail: str,
) -> dict[str, Any]:
    execution_diagnostics = (
        status_payload.get("execution_diagnostics", {})
        if isinstance(status_payload.get("execution_diagnostics", {}), dict)
        else {}
    )
    timeout_diagnostics = (
        status_payload.get("timeout_diagnostics", {})
        if isinstance(status_payload.get("timeout_diagnostics", {}), dict)
        else {}
    )
    return {
        "timed_out": True,
        "timeout_classification": "route_script_subprocess_timeout",
        "subprocess_stdout_tail": str(stdout_tail or ""),
        "subprocess_stderr_tail": str(stderr_tail or ""),
        "partial_status_present": bool(status_payload),
        "partial_status_reason": str(status_payload.get("reason", "") or "").strip(),
        "last_known_driver_phase": str(
            status_payload.get("driver_phase", "")
            or status_payload.get("execution_phase", "")
            or ""
        ).strip(),
        "inner_execution_diagnostics": execution_diagnostics,
        "inner_timeout_diagnostics": timeout_diagnostics,
        "recovered_reports": _recover_route_script_report_diagnostics(
            project_dir,
            paths=paths,
        ),
    }


def _writer_timeout_recovery_candidates(
    *,
    paths: dict[str, Path],
    status_payload: dict[str, Any],
) -> list[Path]:
    candidates: list[Path] = []
    seen: set[Path] = set()

    def _append(path: Path | None) -> None:
        if not isinstance(path, Path):
            return
        resolved = path.resolve()
        if resolved in seen or not resolved.exists() or not resolved.is_file():
            return
        seen.add(resolved)
        candidates.append(resolved)

    route_input_snapshot_path = Path(
        str(
            status_payload.get("route_input_snapshot_path", "")
            or paths["route_input_snapshot_path"]
        )
    ).resolve()
    min_mtime = 0.0
    if route_input_snapshot_path.exists() and route_input_snapshot_path.is_file():
        min_mtime = float(route_input_snapshot_path.stat().st_mtime)

    top_level_events_path = Path(
        str(status_payload.get("events_output_path", "") or "").strip()
    )
    workspace_reports_dir = (
        paths["route_dir"] / "writer_workspace" / "package" / "codex_route" / "reports"
    ).resolve()
    workspace_events_path = workspace_reports_dir / "paper_codex_route_events.jsonl"
    _append(top_level_events_path if str(top_level_events_path).strip() else None)
    _append(workspace_events_path)

    sessions_root = workspace_reports_dir / "docker_codex_home" / "sessions"
    if sessions_root.exists():
        rollout_paths = sorted(
            (
                path
                for path in sessions_root.rglob("rollout-*.jsonl")
                if path.is_file()
                and float(path.stat().st_mtime) >= max(0.0, min_mtime - 1.0)
            ),
            key=lambda item: item.stat().st_mtime,
            reverse=True,
        )
        for rollout_path in rollout_paths:
            _append(rollout_path)
    return candidates


def _host_writer_bundle_path_for_recovery(
    *,
    project_dir: Path,
    status_payload: dict[str, Any],
) -> Path:
    execution_mode = str(status_payload.get("execution_mode", "") or "").strip().lower()
    stage_paths = build_paper_stage_paths(project_dir)
    if execution_mode == "patch_round":
        return Path(stage_paths["writer_revision_bundle_path"]).resolve()
    return Path(stage_paths["writer_draft_bundle_path"]).resolve()


def _recover_route_writer_output_after_timeout(
    *,
    project_dir: Path,
    paths: dict[str, Path],
    status_payload: dict[str, Any],
    execution_diagnostics: dict[str, Any],
    timeout_diagnostics: dict[str, Any],
) -> dict[str, Any]:
    output_schema_path = Path(
        str(status_payload.get("output_schema_path", "") or "").strip()
    ).resolve()
    final_output_path = Path(
        str(status_payload.get("final_output_path", "") or "").strip()
    ).resolve()
    parsed_output_path = Path(
        str(status_payload.get("parsed_output_path", "") or "").strip()
    ).resolve()
    if (
        not str(output_schema_path).strip()
        or not output_schema_path.exists()
        or not str(final_output_path).strip()
        or not str(parsed_output_path).strip()
    ):
        return {"recovered": False, "reason": "timeout_recovery_paths_unavailable"}

    runner = CodexCliRunner(binary_parts=[str(ExperimentConfig.CODEX_CLI_BINARY or "codex")])
    workspace_reports_dir = (
        paths["route_dir"] / "writer_workspace" / "package" / "codex_route" / "reports"
    ).resolve()
    stdout_candidates = [
        Path(str(status_payload.get("stdout_path", "") or "").strip()),
        workspace_reports_dir / "paper_codex_route_stdout.txt",
    ]
    recovery_result: dict[str, Any] = {}
    recovery_source_path = ""
    for candidate in _writer_timeout_recovery_candidates(
        paths=paths,
        status_payload=status_payload,
    ):
        stdout_path = next(
            (
                path.resolve()
                for path in stdout_candidates
                if str(path).strip() and path.exists() and path.is_file()
            ),
            None,
        )
        recovery_result = runner.recover_output_from_streams(
            output_schema_path=output_schema_path,
            final_output_path=final_output_path,
            parsed_output_path=parsed_output_path,
            events_output_path=candidate,
            stdout_path=stdout_path,
        )
        if bool(recovery_result.get("recovered", False)):
            recovery_source_path = str(candidate)
            break
    if not bool(recovery_result.get("recovered", False)):
        return {
            "recovered": False,
            "reason": str(recovery_result.get("validation_error", "") or "").strip()
            or "timeout_recovery_not_found",
        }

    parsed_output = _read_json(parsed_output_path)
    route_inputs = _read_json(
        _host_writer_bundle_path_for_recovery(
            project_dir=project_dir,
            status_payload=status_payload,
        )
    )
    if not parsed_output or not route_inputs:
        return {"recovered": False, "reason": "timeout_recovery_materialization_inputs_missing"}

    import scripts.multimodal_codex_paper_route as route_script_module

    writer_contract = route_script_module._materialize_writer_outputs(
        project_dir=project_dir,
        route_inputs=route_inputs,
        parsed_output=parsed_output,
    )
    writer_success_gate = route_script_module._writer_output_ready_for_downstream_review(
        parsed_output=parsed_output,
        writer_contract=writer_contract,
    )
    if not writer_success_gate:
        return {
            "recovered": False,
            "reason": "timeout_recovery_writer_contract_validation_failed",
            "parsed_output": parsed_output,
            "writer_contract": writer_contract,
            "cli_validation": recovery_result,
        }

    recovered_execution_diagnostics = {
        **execution_diagnostics,
        "timed_out": True,
        "recovered_after_timeout": True,
        "timeout_classification": "time_budget_exhausted_after_output_emission",
        "recovery_source_path": recovery_source_path,
        "recovery_source": str(recovery_result.get("recovery_source", "") or "").strip(),
    }
    recovered_timeout_diagnostics = {
        **timeout_diagnostics,
        "recovered_after_timeout": True,
        "timeout_classification": "time_budget_exhausted_after_output_emission",
        "recovery_source_path": recovery_source_path,
        "recovery_source": str(recovery_result.get("recovery_source", "") or "").strip(),
    }

    recovered_status_payload = {
        **status_payload,
        "success": True,
        "reason": "codex_route_completed",
        "driver_phase": "writer_exec_completed",
        "parsed_output": parsed_output,
        "cli_validation": recovery_result,
        "writer_contract": writer_contract,
        "execution_diagnostics": recovered_execution_diagnostics,
        "timeout_diagnostics": recovered_timeout_diagnostics,
    }
    _write_json(paths["script_status_path"], recovered_status_payload)

    return {
        "recovered": True,
        "reason": "codex_route_completed",
        "parsed_output": parsed_output,
        "writer_contract": writer_contract,
        "cli_validation": recovery_result,
        "status_payload": recovered_status_payload,
        "execution_diagnostics": recovered_execution_diagnostics,
        "timeout_diagnostics": recovered_timeout_diagnostics,
        "paper_output_path": str(
            writer_contract.get("paper_output_path", "")
            or status_payload.get("paper_output_path", "")
            or paths["enhanced_paper_path"]
        ).strip(),
    }


def _resolve_codex_route_script_path() -> Path:
    configured_path = (
        str(PaperConfig.MULTIMODAL_CODEX_ROUTE_SCRIPT or "").strip()
        or DEFAULT_CODEX_ROUTE_SCRIPT
    )
    candidate = Path(configured_path).expanduser()
    if candidate.is_absolute():
        return candidate
    return (REPO_ROOT / candidate).resolve()


def _resolve_codex_reviewer_script_path() -> Path:
    configured_path = str(DEFAULT_CODEX_REVIEWER_SCRIPT).strip()
    candidate = Path(configured_path).expanduser()
    if candidate.is_absolute():
        return candidate
    return (REPO_ROOT / candidate).resolve()


def _resolve_codex_content_reviewer_script_path() -> Path:
    configured_path = str(DEFAULT_CODEX_CONTENT_REVIEWER_SCRIPT).strip()
    candidate = Path(configured_path).expanduser()
    if candidate.is_absolute():
        return candidate
    return (REPO_ROOT / candidate).resolve()


def _build_route_artifact_paths(project_dir: Path) -> dict[str, Path]:
    paper_stage_paths = build_paper_stage_paths(project_dir)
    route_dir = project_dir / "codex_route"
    reports_dir = route_dir / "reports"
    render_dir = route_dir / "render"
    return {
        "route_dir": route_dir,
        "inputs_dir": route_dir / "inputs",
        "draft_dir": route_dir / "draft",
        "reviewer_dir": route_dir / "reviewer",
        "render_dir": render_dir,
        "reports_dir": reports_dir,
        "patch_manifests_dir": route_dir / "patch_manifests",
        "route_status_path": route_dir / "paper_route_status.json",
        "script_status_path": reports_dir / "paper_codex_route_status.json",
        "route_inputs_path": route_dir / "inputs" / "paper_codex_route_inputs.json",
        "route_input_snapshot_path": route_dir / "inputs" / "route_input_snapshot.json",
        "enhanced_paper_path": project_dir / "paper_codex.md",
        "native_backup_path": reports_dir / "paper.native_backup.md",
        "content_review_bundle_path": Path(paper_stage_paths["content_review_bundle_path"]).resolve(),
        "content_review_verdict_path": Path(paper_stage_paths["content_review_verdict_path"]).resolve(),
        "content_review_issue_packet_path": Path(paper_stage_paths["content_review_issue_packet_path"]).resolve(),
        "render_manifest_path": render_dir / "render_manifest.json",
        "render_pdf_path": render_dir / "paper_codex_route.pdf",
        "render_latex_dir": render_dir / "latex",
        "render_page_images_dir": render_dir / "page_images",
        "render_page_summaries_path": render_dir / "page_summaries.json",
        "pdf_review_bundle_path": Path(paper_stage_paths["pdf_review_bundle_path"]).resolve(),
        "pdf_review_context_path": Path(paper_stage_paths["pdf_review_context_path"]).resolve(),
        "reviewer_status_path": reports_dir / "paper_codex_reviewer_status.json",
        "review_verdict_path": route_dir / "reviewer" / "review_verdict.json",
        "review_issue_packet_path": route_dir / "reviewer" / "review_issue_packet.json",
        "layout_patch_state_path": route_dir / "layout_patch_state.json",
        "route_audit_path": route_dir / "route_audit.json",
    }


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _cleanup_writer_session_for_route(
    project_dir: Path,
    *,
    writer_failure_detected: bool = False,
    writer_failure_reason: str = "",
    debug_mode_enabled: bool | None = None,
) -> dict[str, Any]:
    resolved_project_dir = Path(project_dir).resolve()
    container_name = build_paper_codex_session_container_name(
        project_root=resolved_project_dir,
        role=WRITER_SESSION_ROLE,
    )
    session_status_path = build_paper_codex_session_status_path(
        project_root=resolved_project_dir,
        role=WRITER_SESSION_ROLE,
    )
    effective_debug_mode_enabled = (
        bool(PaperConfig.MULTIMODAL_CODEX_DEBUG_MODE)
        if debug_mode_enabled is None
        else bool(debug_mode_enabled)
    )
    cleanup_requested = bool(PaperConfig.MULTIMODAL_CODEX_WRITER_SESSION_REUSE)
    session_payload = (
        _read_json(session_status_path) if session_status_path.exists() else {}
    )
    runner = CodexDockerRunner(
        binary_parts=[str(ExperimentConfig.CODEX_DOCKER_BINARY or "docker")]
    )
    cleanup_skipped_due_to_debug = bool(
        cleanup_requested
        and effective_debug_mode_enabled
        and writer_failure_detected
    )
    cleanup_attempted = bool(cleanup_requested and not cleanup_skipped_due_to_debug)
    container_running = bool(runner.is_container_running(container_name=container_name))
    cleanup_completed = not container_running
    if cleanup_attempted:
        cleanup_paper_codex_session_container(
            project_root=resolved_project_dir,
            role=WRITER_SESSION_ROLE,
            container_name=container_name,
        )
        container_running = bool(runner.is_container_running(container_name=container_name))
        cleanup_completed = not container_running
    cleanup_decision = (
        "skipped_debug_preserve"
        if cleanup_skipped_due_to_debug
        else ("performed" if cleanup_attempted else "not_requested")
    )
    cleanup_reason = ""
    if cleanup_skipped_due_to_debug:
        cleanup_reason = str(writer_failure_reason or "writer_failure").strip()
    updated_payload = {
        "schema_version": str(
            session_payload.get("schema_version", "") or "paper_codex_writer_session_v1"
        ).strip()
        or "paper_codex_writer_session_v1",
        "role": str(session_payload.get("role", "") or WRITER_SESSION_ROLE).strip()
        or WRITER_SESSION_ROLE,
        "project_root": str(
            session_payload.get("project_root", "") or resolved_project_dir
        ).strip()
        or str(resolved_project_dir),
        "container_name": str(
            session_payload.get("container_name", "") or container_name
        ).strip()
        or container_name,
        "session_status_path": str(session_status_path),
        "execution_mode": str(session_payload.get("execution_mode", "") or "").strip(),
        "debug_mode_enabled": effective_debug_mode_enabled,
        "session_reused": bool(session_payload.get("session_reused", False)),
        "session_started": bool(session_payload.get("session_started", False)),
        "container_running": container_running,
        "execution_status": str(session_payload.get("execution_status", "") or "").strip(),
        "session_container_preserved_on_timeout": bool(
            session_payload.get("session_container_preserved_on_timeout", False)
        ),
        "cleanup_requested": cleanup_requested,
        "cleanup_attempted": cleanup_attempted,
        "cleanup_completed": cleanup_completed,
        "cleanup_skipped_due_to_debug": cleanup_skipped_due_to_debug,
        "cleanup_decision": cleanup_decision,
        "cleanup_reason": cleanup_reason,
        "cleanup_scope": "route_complete",
        "writer_failure_detected": bool(writer_failure_detected),
        "writer_failure_reason": str(writer_failure_reason or "").strip(),
        "session_status_source_exists": bool(session_status_path.exists()),
    }
    _write_json(session_status_path, updated_payload)
    session_payload = updated_payload
    return {
        "debug_mode_enabled": effective_debug_mode_enabled,
        "cleanup_requested": cleanup_requested,
        "cleanup_attempted": cleanup_attempted,
        "cleanup_completed": cleanup_completed,
        "cleanup_skipped_due_to_debug": cleanup_skipped_due_to_debug,
        "cleanup_decision": cleanup_decision,
        "cleanup_reason": cleanup_reason,
        "writer_failure_detected": bool(writer_failure_detected),
        "writer_failure_reason": str(writer_failure_reason or "").strip(),
        "container_name": container_name,
        "container_running": container_running,
        "session_status_path": str(session_status_path),
        "session_payload": session_payload,
    }


def _writer_status_payload_from_route_result(route_result: dict[str, Any]) -> dict[str, Any]:
    payload = (
        route_result.get("status_payload", {})
        if isinstance(route_result.get("status_payload", {}), dict)
        else {}
    )
    return payload


def _writer_execution_diagnostics_from_route_result(
    route_result: dict[str, Any],
) -> dict[str, Any]:
    status_payload = _writer_status_payload_from_route_result(route_result)
    diagnostics = (
        status_payload.get("execution_diagnostics", {})
        if isinstance(status_payload.get("execution_diagnostics", {}), dict)
        else {}
    )
    return diagnostics


def _writer_timeout_diagnostics_from_route_result(
    route_result: dict[str, Any],
) -> dict[str, Any]:
    status_payload = _writer_status_payload_from_route_result(route_result)
    diagnostics = (
        status_payload.get("timeout_diagnostics", {})
        if isinstance(status_payload.get("timeout_diagnostics", {}), dict)
        else {}
    )
    return diagnostics


def _writer_session_summary(cleanup_payload: dict[str, Any]) -> dict[str, Any]:
    session_payload = (
        cleanup_payload.get("session_payload", {})
        if isinstance(cleanup_payload.get("session_payload", {}), dict)
        else {}
    )
    return {
        "container_name": str(
            cleanup_payload.get("container_name", "")
            or session_payload.get("container_name", "")
            or ""
        ).strip(),
        "session_status_path": str(
            cleanup_payload.get("session_status_path", "")
            or session_payload.get("session_status_path", "")
            or ""
        ).strip(),
        "container_running": bool(
            cleanup_payload.get(
                "container_running",
                session_payload.get("container_running", False),
            )
        ),
        "execution_status": str(
            session_payload.get("execution_status", "") or ""
        ).strip(),
        "debug_mode_enabled": bool(
            cleanup_payload.get(
                "debug_mode_enabled",
                session_payload.get("debug_mode_enabled", False),
            )
        ),
        "cleanup_requested": bool(cleanup_payload.get("cleanup_requested", False)),
        "cleanup_attempted": bool(cleanup_payload.get("cleanup_attempted", False)),
        "cleanup_completed": bool(cleanup_payload.get("cleanup_completed", False)),
        "cleanup_skipped_due_to_debug": bool(
            cleanup_payload.get("cleanup_skipped_due_to_debug", False)
        ),
        "cleanup_decision": str(cleanup_payload.get("cleanup_decision", "") or "").strip(),
        "cleanup_reason": str(cleanup_payload.get("cleanup_reason", "") or "").strip(),
        "writer_failure_detected": bool(
            cleanup_payload.get("writer_failure_detected", False)
        ),
        "writer_failure_reason": str(
            cleanup_payload.get("writer_failure_reason", "") or ""
        ).strip(),
    }


def _writer_failure_cleanup_context(
    *,
    route_result: dict[str, Any],
    route_paths: dict[str, Path],
) -> dict[str, Any]:
    writer_status_payload = _writer_status_payload_from_route_result(route_result)
    writer_execution_diagnostics = _writer_execution_diagnostics_from_route_result(
        route_result
    )
    initial_reason = str(
        writer_status_payload.get("reason", "") or route_result.get("reason", "") or ""
    ).strip()
    initial_timeout_detected = bool(
        writer_execution_diagnostics.get("timed_out", False)
        or "timeout" in initial_reason.lower()
    )
    if not bool(route_result.get("success", False)):
        return {
            "writer_failure_detected": True,
            "writer_failure_reason": initial_reason,
            "writer_timeout_detected": initial_timeout_detected,
            "failure_source": "initial_route",
        }

    for patch_entry in reversed(_patch_round_entries(route_paths)):
        if bool(patch_entry.get("writer_success", False)):
            continue
        if str(patch_entry.get("execution_state", "") or "").strip() != "failed":
            continue
        patch_reason = str(patch_entry.get("status_reason", "") or "").strip()
        patch_round_index = int(patch_entry.get("patch_round_index", 0) or 0)
        return {
            "writer_failure_detected": True,
            "writer_failure_reason": patch_reason,
            "writer_timeout_detected": "timeout" in patch_reason.lower(),
            "failure_source": (
                f"patch_round_{patch_round_index:03d}"
                if patch_round_index > 0
                else "patch_round"
            ),
        }

    return {
        "writer_failure_detected": False,
        "writer_failure_reason": "",
        "writer_timeout_detected": False,
        "failure_source": "",
    }


def _write_route_status(
    paths: dict[str, Path],
    *,
    script_state: str,
    script_success: bool = False,
    compile_state: str = "not_started",
    compile_success: bool = False,
    compile_pipeline_success: bool = False,
    compile_pdf_artifact_available: bool = False,
    compile_fallback_to_native: bool = False,
    content_review_state: str = "not_started",
    content_review_success: bool = False,
    content_review_blocked: bool = False,
    content_review_exhausted: bool = False,
    content_review_reason: str = "",
    content_review_verdict: str = "",
    content_review_issue_count: int = 0,
    content_review_blocking_issue_count: int = 0,
    content_review_blocking_issue_ids: list[str] | None = None,
    content_review_patch_round_count: int = 0,
    render_state: str = "not_started",
    render_success: bool = False,
    pdf_review_state: str = "not_started",
    pdf_review_success: bool = False,
    pdf_review_reason: str = "",
    pdf_review_verdict: str = "",
    pdf_review_issue_count: int = 0,
    pdf_review_blocking_issue_count: int = 0,
    pdf_review_blocking_issue_ids: list[str] | None = None,
    review_state: str = "not_started",
    review_success: bool = False,
    selected_route_result: str = "pending",
    fallback_route: str = "",
    fallback_result: str = "not_attempted",
    final_artifact_origin: str = "",
    published: bool = False,
    published_with_content_review_exhausted: bool = False,
    review_verdict: str = "",
    publish_blocked_by_review: bool = False,
    page_target_mismatch: bool = False,
    reason: str = "",
    selected_paper_output_path: str = "",
    render_source_markdown_path: str = "",
    render_source_markdown_origin: str = "",
    render_source_markdown_sha256: str = "",
    compile_fallback: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload = {
        "schema_version": ROUTE_STATUS_SCHEMA_VERSION,
        "status_scope": "route_lifecycle",
        "route_name": "codex_skills",
        "selected_route": "codex_skills",
        "debug_mode_enabled": bool(PaperConfig.MULTIMODAL_CODEX_DEBUG_MODE),
        "selected_route_result": str(selected_route_result or "").strip() or "pending",
        "fallback_route": str(fallback_route or "").strip(),
        "fallback_result": str(fallback_result or "").strip() or "not_attempted",
        "final_artifact_origin": str(final_artifact_origin or "").strip(),
        "published": bool(published),
        "published_with_content_review_exhausted": bool(
            published_with_content_review_exhausted
        ),
        "publish_blocked_by_review": bool(publish_blocked_by_review),
        "publish_blocked_by_page_budget": bool(page_target_mismatch),
        "content_review_verdict": str(content_review_verdict or "").strip(),
        "content_review_issue_count": int(content_review_issue_count or 0),
        "content_review_blocking_issue_count": int(
            content_review_blocking_issue_count or 0
        ),
        "content_review_blocking_issue_ids": _normalize_string_list(
            content_review_blocking_issue_ids or []
        ),
        "content_review_blocked": bool(content_review_blocked),
        "content_review_exhausted": bool(content_review_exhausted),
        "pdf_review_verdict": str(pdf_review_verdict or "").strip(),
        "pdf_review_issue_count": int(pdf_review_issue_count or 0),
        "pdf_review_blocking_issue_count": int(
            pdf_review_blocking_issue_count or 0
        ),
        "pdf_review_blocking_issue_ids": _normalize_string_list(
            pdf_review_blocking_issue_ids or []
        ),
        "review_verdict": str(review_verdict or "").strip(),
        "render_source_markdown_origin": str(
            render_source_markdown_origin or ""
        ).strip(),
        "render_source_markdown_sha256": str(
            render_source_markdown_sha256 or ""
        ).strip(),
        "workspace": {
            "route_dir": str(paths["route_dir"]),
            "inputs_dir": str(paths["inputs_dir"]),
            "draft_dir": str(paths["draft_dir"]),
            "reviewer_dir": str(paths["reviewer_dir"]),
            "render_dir": str(paths["render_dir"]),
            "reports_dir": str(paths["reports_dir"]),
            "patch_manifests_dir": str(paths["patch_manifests_dir"]),
        },
        "artifacts": {
            "route_status_path": str(paths["route_status_path"]),
            "script_status_path": str(paths["script_status_path"]),
            "route_inputs_path": str(paths["route_inputs_path"]),
            "route_input_snapshot_path": str(paths["route_input_snapshot_path"]),
            "content_review_bundle_path": str(paths["content_review_bundle_path"]),
            "content_review_verdict_path": str(paths["content_review_verdict_path"]),
            "content_review_issue_packet_path": str(
                paths["content_review_issue_packet_path"]
            ),
            "selected_paper_output_path": str(selected_paper_output_path or "").strip(),
            "render_source_markdown_path": str(render_source_markdown_path or "").strip(),
            "render_source_markdown_origin": str(
                render_source_markdown_origin or ""
            ).strip(),
            "render_source_markdown_sha256": str(
                render_source_markdown_sha256 or ""
            ).strip(),
            "paper_output_path": str(paths["enhanced_paper_path"]),
            "native_backup_path": str(paths["native_backup_path"]),
            "render_manifest_path": str(paths["render_manifest_path"]),
            "render_pdf_path": str(paths["render_pdf_path"]),
            "render_latex_dir": str(paths["render_latex_dir"]),
            "render_page_images_dir": str(paths["render_page_images_dir"]),
            "render_page_summaries_path": str(paths["render_page_summaries_path"]),
            "pdf_review_bundle_path": str(paths["pdf_review_bundle_path"]),
            "pdf_review_status_path": str(paths["reviewer_status_path"]),
            "pdf_review_verdict_path": str(paths["review_verdict_path"]),
            "pdf_review_issue_packet_path": str(paths["review_issue_packet_path"]),
            "reviewer_status_path": str(paths["reviewer_status_path"]),
            "review_verdict_path": str(paths["review_verdict_path"]),
            "review_issue_packet_path": str(paths["review_issue_packet_path"]),
            "layout_patch_state_path": str(paths["layout_patch_state_path"]),
            "route_audit_path": str(paths["route_audit_path"]),
            "patch_manifests_dir": str(paths["patch_manifests_dir"]),
        },
        "execution": {
            "script_state": str(script_state or "").strip() or "pending",
            "script_success": bool(script_success),
            "compile_state": str(compile_state or "").strip() or "not_started",
            "compile_success": bool(compile_success),
            "compile_pipeline_success": bool(compile_pipeline_success),
            "compile_pdf_artifact_available": bool(compile_pdf_artifact_available),
            "compile_fallback_to_native": bool(compile_fallback_to_native),
            "compile_fallback": compile_fallback if isinstance(compile_fallback, dict) else {},
            "content_review_state": str(content_review_state or "").strip()
            or "not_started",
            "content_review_success": bool(content_review_success),
            "content_review_blocked": bool(content_review_blocked),
            "content_review_exhausted": bool(content_review_exhausted),
            "content_review_reason": str(content_review_reason or "").strip(),
            "content_review_patch_round_count": int(
                content_review_patch_round_count or 0
            ),
            "render_state": str(render_state or "").strip() or "not_started",
            "render_success": bool(render_success),
            "render_artifact_exists": bool(
                render_success or paths["render_pdf_path"].exists()
            ),
            "pdf_review_state": str(pdf_review_state or "").strip()
            or "not_started",
            "pdf_review_success": bool(pdf_review_success),
            "pdf_review_reason": str(pdf_review_reason or "").strip(),
            "review_state": str(review_state or "").strip() or "not_started",
            "review_success": bool(review_success),
            "reason": str(reason or "").strip(),
        },
    }
    _write_json(paths["route_status_path"], payload)
    return payload


def _initialize_route_workspace(project_dir: Path) -> dict[str, Path]:
    paths = _build_route_artifact_paths(project_dir)
    if paths["route_dir"].exists():
        shutil.rmtree(paths["route_dir"], ignore_errors=True)
    for key in ROUTE_WORKSPACE_DIR_KEYS:
        paths[key].mkdir(parents=True, exist_ok=True)
    _write_route_status(paths, script_state="pending")
    return paths


def _invoke_codex_route_script(project_dir: Path) -> dict[str, Any]:
    paths = _initialize_route_workspace(project_dir)
    route_dir = paths["route_dir"]
    status_path = paths["script_status_path"]
    _write_route_status(paths, script_state="running")
    script_path = _resolve_codex_route_script_path()
    timeout_seconds = int(PaperConfig.MULTIMODAL_CODEX_TIMEOUT_SECONDS)
    command = [
        str(Config.USER_PYTHON_PATH),
        str(script_path),
        "--project-dir",
        str(project_dir),
        "--status-path",
        str(status_path),
        "--codex-binary",
        str(ExperimentConfig.CODEX_CLI_BINARY or "codex"),
        "--model",
        str(PaperConfig.MULTIMODAL_CODEX_MODEL or ""),
        "--timeout-seconds",
        str(timeout_seconds),
        "--sandbox",
        str(PaperConfig.MULTIMODAL_CODEX_SANDBOX or "workspace-write"),
        "--execution-backend",
        "docker",
    ]
    if PaperConfig.MULTIMODAL_CODEX_DRY_RUN:
        command.append("--dry-run")

    result = {
        "route_mode": "codex_skills",
        "route_script_path": str(script_path),
        "route_status_path": str(paths["route_status_path"]),
        "script_status_path": str(status_path),
        "route_workspace_dir": str(route_dir),
        "route_inputs_path": str(paths["route_inputs_path"]),
        "route_input_snapshot_path": str(paths["route_input_snapshot_path"]),
        "paper_output_path": str(paths["enhanced_paper_path"]),
        "success": False,
        "reason": "",
        "stdout_tail": "",
        "stderr_tail": "",
        "parsed_output": {},
    }
    if not script_path.exists():
        result["reason"] = f"missing_codex_route_script: {script_path}"
        _write_route_status(
            paths,
            script_state="failed",
            reason=result["reason"],
        )
        return result

    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=max(timeout_seconds + 60, 120),
            cwd=str(REPO_ROOT),
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        result["reason"] = "codex_route_script_timeout"
        result["stdout_tail"] = str(exc.stdout or "")[-4000:]
        result["stderr_tail"] = str(exc.stderr or "")[-4000:]
        status_payload = _read_json(status_path)
        timeout_diagnostics = _build_route_script_timeout_diagnostics(
            project_dir,
            paths=paths,
            status_payload=status_payload,
            stdout_tail=result["stdout_tail"],
            stderr_tail=result["stderr_tail"],
        )
        execution_diagnostics = {
            **(
                status_payload.get("execution_diagnostics", {})
                if isinstance(status_payload.get("execution_diagnostics", {}), dict)
                else {}
            ),
            **timeout_diagnostics,
        }
        timeout_diagnostics = {
            **(
                status_payload.get("timeout_diagnostics", {})
                if isinstance(status_payload.get("timeout_diagnostics", {}), dict)
                else {}
            ),
            **timeout_diagnostics,
        }
        parsed_output = (
            status_payload.get("parsed_output", {})
            if isinstance(status_payload.get("parsed_output", {}), dict)
            else {}
        )
        status_payload = {
            **status_payload,
            "success": False,
            "reason": result["reason"],
            "parsed_output": parsed_output,
            "execution_diagnostics": execution_diagnostics,
            "timeout_diagnostics": timeout_diagnostics,
        }
        result["paper_output_path"] = str(
            status_payload.get("paper_output_path", "") or result["paper_output_path"]
        )
        result["parsed_output"] = parsed_output
        result["status_payload"] = status_payload
        result["execution_diagnostics"] = execution_diagnostics
        result["timeout_diagnostics"] = timeout_diagnostics
        recovered_route_output = _recover_route_writer_output_after_timeout(
            project_dir=project_dir,
            paths=paths,
            status_payload=status_payload,
            execution_diagnostics=execution_diagnostics,
            timeout_diagnostics=timeout_diagnostics,
        )
        if bool(recovered_route_output.get("recovered", False)):
            result["success"] = True
            result["reason"] = str(
                recovered_route_output.get("reason", "") or "codex_route_completed"
            ).strip()
            result["paper_output_path"] = str(
                recovered_route_output.get("paper_output_path", "")
                or result["paper_output_path"]
            ).strip()
            result["parsed_output"] = (
                recovered_route_output.get("parsed_output", {})
                if isinstance(recovered_route_output.get("parsed_output", {}), dict)
                else {}
            )
            result["status_payload"] = (
                recovered_route_output.get("status_payload", {})
                if isinstance(recovered_route_output.get("status_payload", {}), dict)
                else status_payload
            )
            result["execution_diagnostics"] = (
                recovered_route_output.get("execution_diagnostics", {})
                if isinstance(
                    recovered_route_output.get("execution_diagnostics", {}),
                    dict,
                )
                else execution_diagnostics
            )
            result["timeout_diagnostics"] = (
                recovered_route_output.get("timeout_diagnostics", {})
                if isinstance(
                    recovered_route_output.get("timeout_diagnostics", {}),
                    dict,
                )
                else timeout_diagnostics
            )
            _write_route_status(
                paths,
                script_state="succeeded",
                script_success=True,
                reason=result["reason"],
            )
            return result
        _write_json(status_path, status_payload)
        _write_route_status(
            paths,
            script_state="timeout",
            reason=result["reason"],
        )
        return result
    except FileNotFoundError as exc:
        result["reason"] = f"codex_route_script_launch_failed: {exc}"
        _write_route_status(
            paths,
            script_state="failed",
            reason=result["reason"],
        )
        return result

    result["stdout_tail"] = str(completed.stdout or "")[-4000:]
    result["stderr_tail"] = str(completed.stderr or "")[-4000:]
    status_payload = _read_json(status_path)
    result["success"] = bool(status_payload.get("success", False))
    result["reason"] = str(
        status_payload.get("reason", "") or result["reason"] or ""
    ).strip()
    if not result["reason"]:
        if status_payload:
            result["reason"] = "codex_route_status_missing_reason"
        elif completed.returncode != 0:
            result["reason"] = f"codex_route_script_exit_{completed.returncode}"
        else:
            result["reason"] = f"missing_codex_route_status: {status_path}"
    result["paper_output_path"] = str(
        status_payload.get("paper_output_path", "") or result["paper_output_path"]
    )
    parsed_output = (
        status_payload.get("parsed_output", {})
        if isinstance(status_payload.get("parsed_output", {}), dict)
        else {}
    )
    execution_diagnostics = (
        status_payload.get("execution_diagnostics", {})
        if isinstance(status_payload.get("execution_diagnostics", {}), dict)
        else {}
    )
    timeout_diagnostics = (
        status_payload.get("timeout_diagnostics", {})
        if isinstance(status_payload.get("timeout_diagnostics", {}), dict)
        else {}
    )
    result["parsed_output"] = parsed_output
    result["execution_diagnostics"] = execution_diagnostics
    result["timeout_diagnostics"] = timeout_diagnostics
    result["status_payload"] = status_payload
    result["returncode"] = int(completed.returncode)
    _write_route_status(
        paths,
        script_state="succeeded" if result["success"] else "failed",
        script_success=result["success"],
        reason=result["reason"],
    )
    return result


def _invoke_codex_content_reviewer_script(
    project_dir: Path,
    *,
    paths: dict[str, Path],
) -> dict[str, Any]:
    status_path = paths["reports_dir"] / "paper_codex_content_reviewer_status.json"
    script_path = _resolve_codex_content_reviewer_script_path()
    timeout_seconds = int(PaperConfig.MULTIMODAL_CODEX_TIMEOUT_SECONDS)
    command = [
        str(Config.USER_PYTHON_PATH),
        str(script_path),
        "--project-dir",
        str(project_dir),
        "--status-path",
        str(status_path),
        "--codex-binary",
        str(ExperimentConfig.CODEX_CLI_BINARY or "codex"),
        "--model",
        str(PaperConfig.MULTIMODAL_CODEX_MODEL or ""),
        "--timeout-seconds",
        str(timeout_seconds),
        "--sandbox",
        "read-only",
        "--execution-backend",
        "docker",
    ]
    if PaperConfig.MULTIMODAL_CODEX_DRY_RUN:
        command.append("--dry-run")

    result = {
        "route_mode": "codex_skills",
        "content_reviewer_script_path": str(script_path),
        "content_reviewer_status_path": str(status_path),
        "review_verdict_path": str(paths["content_review_verdict_path"]),
        "review_issue_packet_path": str(paths["content_review_issue_packet_path"]),
        "success": False,
        "reason": "",
        "stdout_tail": "",
        "stderr_tail": "",
        "parsed_output": {},
    }
    if not script_path.exists():
        result["reason"] = f"missing_codex_content_reviewer_script: {script_path}"
        return result

    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=max(timeout_seconds + 60, 120),
            cwd=str(REPO_ROOT),
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        result["reason"] = "codex_content_reviewer_script_timeout"
        result["stdout_tail"] = str(exc.stdout or "")[-4000:]
        result["stderr_tail"] = str(exc.stderr or "")[-4000:]
        return result
    except FileNotFoundError as exc:
        result["reason"] = f"codex_content_reviewer_script_launch_failed: {exc}"
        return result

    result["stdout_tail"] = str(completed.stdout or "")[-4000:]
    result["stderr_tail"] = str(completed.stderr or "")[-4000:]
    status_payload = _read_json(status_path)
    result["success"] = bool(status_payload.get("success", False))
    result["reason"] = str(
        status_payload.get("reason", "") or result["reason"] or ""
    ).strip()
    if not result["reason"]:
        if status_payload:
            result["reason"] = "codex_content_reviewer_status_missing_reason"
        elif completed.returncode != 0:
            result["reason"] = f"codex_content_reviewer_script_exit_{completed.returncode}"
        else:
            result["reason"] = f"missing_codex_content_reviewer_status: {status_path}"
    parsed_output = (
        status_payload.get("parsed_output", {})
        if isinstance(status_payload.get("parsed_output", {}), dict)
        else {}
    )
    review_contract = (
        status_payload.get("review_contract", {})
        if isinstance(status_payload.get("review_contract", {}), dict)
        else {}
    )
    if review_contract:
        result["review_verdict_path"] = str(
            review_contract.get("review_verdict_path", "")
            or result["review_verdict_path"]
        )
        result["review_issue_packet_path"] = str(
            review_contract.get("review_issue_packet_path", "")
            or result["review_issue_packet_path"]
        )
    result["parsed_output"] = parsed_output
    result["status_payload"] = status_payload
    result["returncode"] = int(completed.returncode)
    return result


def _invoke_codex_reviewer_script(
    project_dir: Path,
    *,
    paths: dict[str, Path],
) -> dict[str, Any]:
    status_path = paths["reviewer_status_path"]
    script_path = _resolve_codex_reviewer_script_path()
    timeout_seconds = int(PaperConfig.MULTIMODAL_CODEX_TIMEOUT_SECONDS)
    command = [
        str(Config.USER_PYTHON_PATH),
        str(script_path),
        "--project-dir",
        str(project_dir),
        "--status-path",
        str(status_path),
        "--codex-binary",
        str(ExperimentConfig.CODEX_CLI_BINARY or "codex"),
        "--model",
        str(PaperConfig.MULTIMODAL_CODEX_MODEL or ""),
        "--timeout-seconds",
        str(timeout_seconds),
        "--sandbox",
        "read-only",
        "--execution-backend",
        "docker",
    ]
    if PaperConfig.MULTIMODAL_CODEX_DRY_RUN:
        command.append("--dry-run")

    result = {
        "route_mode": "codex_skills",
        "reviewer_script_path": str(script_path),
        "reviewer_status_path": str(status_path),
        "review_verdict_path": str(paths["review_verdict_path"]),
        "review_issue_packet_path": str(paths["review_issue_packet_path"]),
        "success": False,
        "reason": "",
        "stdout_tail": "",
        "stderr_tail": "",
        "parsed_output": {},
    }
    if not script_path.exists():
        result["reason"] = f"missing_codex_reviewer_script: {script_path}"
        return result

    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=max(timeout_seconds + 60, 120),
            cwd=str(REPO_ROOT),
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        result["reason"] = "codex_reviewer_script_timeout"
        result["stdout_tail"] = str(exc.stdout or "")[-4000:]
        result["stderr_tail"] = str(exc.stderr or "")[-4000:]
        return result
    except FileNotFoundError as exc:
        result["reason"] = f"codex_reviewer_script_launch_failed: {exc}"
        return result

    result["stdout_tail"] = str(completed.stdout or "")[-4000:]
    result["stderr_tail"] = str(completed.stderr or "")[-4000:]
    status_payload = _read_json(status_path)
    result["success"] = bool(status_payload.get("success", False))
    result["reason"] = str(
        status_payload.get("reason", "") or result["reason"] or ""
    ).strip()
    if not result["reason"]:
        if status_payload:
            result["reason"] = "codex_reviewer_status_missing_reason"
        elif completed.returncode != 0:
            result["reason"] = f"codex_reviewer_script_exit_{completed.returncode}"
        else:
            result["reason"] = f"missing_codex_reviewer_status: {status_path}"
    parsed_output = (
        status_payload.get("parsed_output", {})
        if isinstance(status_payload.get("parsed_output", {}), dict)
        else {}
    )
    reviewer_contract = (
        status_payload.get("reviewer_contract", {})
        if isinstance(status_payload.get("reviewer_contract", {}), dict)
        else {}
    )
    if reviewer_contract:
        result["review_verdict_path"] = str(
            reviewer_contract.get("review_verdict_path", "")
            or result["review_verdict_path"]
        )
        result["review_issue_packet_path"] = str(
            reviewer_contract.get("review_issue_packet_path", "")
            or result["review_issue_packet_path"]
        )
    result["parsed_output"] = parsed_output
    result["status_payload"] = status_payload
    result["returncode"] = int(completed.returncode)
    return result


def _pdf_reviewer_result_is_retryable(reviewer_result: dict[str, Any]) -> bool:
    reason = str(reviewer_result.get("reason", "") or "").strip().lower()
    return reason in {"docker_exec_failed", "reviewer_output_missing"}


def _invoke_codex_reviewer_with_retry(
    project_dir: Path,
    *,
    paths: dict[str, Path],
) -> dict[str, Any]:
    attempt_results: list[dict[str, Any]] = []
    max_attempts = max(1, int(MAX_PDF_REVIEW_ATTEMPTS))
    last_result: dict[str, Any] = {
        "success": False,
        "review_verdict_path": str(paths["review_verdict_path"]),
        "review_issue_packet_path": str(paths["review_issue_packet_path"]),
        "reviewer_status_path": str(paths["reviewer_status_path"]),
        "reason": "reviewer_not_started",
    }
    for attempt_index in range(1, max_attempts + 1):
        current_result = _invoke_codex_reviewer_script(project_dir, paths=paths)
        current_result["attempt_index"] = attempt_index
        current_result["attempt_count"] = max_attempts
        attempt_results.append(dict(current_result))
        last_result = current_result
        if bool(current_result.get("success", False)):
            break
        if attempt_index >= max_attempts:
            break
        if not _pdf_reviewer_result_is_retryable(current_result):
            break
        time.sleep(PDF_REVIEW_RETRY_BACKOFF_SECONDS)
    last_result["attempt_results"] = attempt_results
    last_result["attempt_count"] = max_attempts
    return last_result


def _promote_enhanced_paper(project_dir: Path, enhanced_paper_path: Path) -> dict[str, Any]:
    target_paper_path = project_dir / "paper.md"
    paths = _build_route_artifact_paths(project_dir)
    native_backup_path = paths["native_backup_path"]
    promotion = {
        "promoted": False,
        "target_paper_path": str(target_paper_path),
        "native_backup_path": str(native_backup_path),
    }
    if not enhanced_paper_path.exists():
        return promotion

    target_paper_path.parent.mkdir(parents=True, exist_ok=True)
    target_paper_path.write_text(
        enhanced_paper_path.read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    promotion["promoted"] = True
    return promotion


def _restore_native_paper(project_dir: Path) -> bool:
    paths = _build_route_artifact_paths(project_dir)
    native_backup_path = paths["native_backup_path"]
    target_paper_path = project_dir / "paper.md"
    if not native_backup_path.exists():
        return False
    target_paper_path.write_text(
        native_backup_path.read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    return True


def _run_route_compile_preserving_existing_markdown(
    *,
    project_dir: Path,
) -> dict[str, Any]:
    previous_value = bool(
        getattr(PaperConfig, "MULTIMODAL_PRESERVE_EXISTING_MARKDOWN", False)
    )
    setattr(PaperConfig, "MULTIMODAL_PRESERVE_EXISTING_MARKDOWN", True)
    try:
        return run_multimodal_pdf_generation(project_dir=project_dir)
    finally:
        setattr(PaperConfig, "MULTIMODAL_PRESERVE_EXISTING_MARKDOWN", previous_value)


def _run_route_compile_with_review_issue_packet(
    *,
    project_dir: Path,
    review_issue_packet_path: Path | None = None,
    effective_issue_packet_override: dict[str, Any] | None = None,
    layout_patch_state_override: dict[str, Any] | None = None,
    compile_snapshot_dir: Path | None = None,
) -> dict[str, Any]:
    staged_packet_path = project_dir / "review_issue_packet.json"
    manifest_path = project_dir / "writeup_inputs" / "manifest.json"
    layout_patch_state_path = project_dir / "codex_route" / "layout_patch_state.json"
    previous_packet_text = ""
    previous_packet_exists = bool(staged_packet_path.exists() and staged_packet_path.is_file())
    previous_manifest_text = ""
    previous_manifest_exists = bool(manifest_path.exists() and manifest_path.is_file())
    if previous_packet_exists:
        previous_packet_text = staged_packet_path.read_text(encoding="utf-8")
    if previous_manifest_exists:
        previous_manifest_text = manifest_path.read_text(encoding="utf-8")

    try:
        resolved_issue_packet_path = (
            review_issue_packet_path.resolve()
            if isinstance(review_issue_packet_path, Path)
            and str(review_issue_packet_path).strip()
            and review_issue_packet_path.exists()
            else Path("")
        )
        if str(resolved_issue_packet_path).strip():
            route_paths = _build_route_artifact_paths(project_dir)
            issue_packet_payload = (
                deepcopy(effective_issue_packet_override)
                if isinstance(effective_issue_packet_override, dict)
                and effective_issue_packet_override
                else _read_json(resolved_issue_packet_path)
            )
            layout_patch_state = (
                deepcopy(layout_patch_state_override)
                if isinstance(layout_patch_state_override, dict)
                and layout_patch_state_override
                else _persist_layout_patch_state(
                    project_dir=project_dir,
                    route_paths=route_paths,
                    reviewer_result={
                        "review_issue_packet_path": str(resolved_issue_packet_path),
                    },
                )
            )
            if (
                isinstance(layout_patch_state_override, dict)
                and layout_patch_state_override
            ):
                _write_json(layout_patch_state_path, layout_patch_state)
            effective_issue_packet = _canonicalize_review_issue_packet_for_route(
                issue_packet_payload,
                layout_state=layout_patch_state,
            )
            if effective_issue_packet:
                if isinstance(compile_snapshot_dir, Path):
                    compile_snapshot_dir.mkdir(parents=True, exist_ok=True)
                    _write_json(
                        compile_snapshot_dir / "effective_review_issue_packet.json",
                        effective_issue_packet,
                    )
                    _write_json(
                        compile_snapshot_dir / "layout_patch_state.json",
                        layout_patch_state,
                    )
                _write_json(staged_packet_path, effective_issue_packet)
                if previous_manifest_exists:
                    manifest_payload = _read_json(manifest_path)
                    manifest_payload["review_issue_packet_json"] = "../review_issue_packet.json"
                    _write_json(manifest_path, manifest_payload)
            elif staged_packet_path.exists():
                staged_packet_path.unlink(missing_ok=True)
        elif staged_packet_path.exists():
            staged_packet_path.unlink(missing_ok=True)
        plot_refresh = _refresh_route_owned_plot_artifacts(
            project_dir=project_dir,
            disclosure_texts=_build_appendix_disclosure_texts(project_dir),
        )
        if not _plot_refresh_success(plot_refresh):
            compile_result = {
                "enabled": True,
                "success": False,
                "pdf_artifact_available": False,
                "pdf_path": "",
                "final_pdf_path": "",
                "status_path": "",
                "reason": "plot_refresh_failed",
            }
        else:
            compile_result = _run_route_compile_preserving_existing_markdown(
                project_dir=project_dir
            )
        compile_result["route_owned_plot_refresh"] = plot_refresh
        if isinstance(compile_snapshot_dir, Path):
            effective_snapshot_path = compile_snapshot_dir / "effective_review_issue_packet.json"
            layout_state_snapshot_path = compile_snapshot_dir / "layout_patch_state.json"
            compile_result["effective_review_issue_packet_path"] = (
                str(effective_snapshot_path) if effective_snapshot_path.exists() else ""
            )
            compile_result["layout_patch_state_snapshot_path"] = (
                str(layout_state_snapshot_path) if layout_state_snapshot_path.exists() else ""
            )
        return compile_result
    finally:
        if previous_manifest_exists:
            manifest_path.write_text(previous_manifest_text, encoding="utf-8")
        if previous_packet_exists:
            staged_packet_path.write_text(previous_packet_text, encoding="utf-8")
        else:
            staged_packet_path.unlink(missing_ok=True)


def _render_source_markdown_origin(
    *,
    selected_paper_output_path: str,
    render_source_markdown_path: str,
) -> str:
    selected_path = str(selected_paper_output_path or "").strip()
    render_path = str(render_source_markdown_path or "").strip()
    if not render_path:
        return ""
    if not selected_path:
        return "active_markdown"
    try:
        selected_resolved = str(Path(selected_path).resolve())
        render_resolved = str(Path(render_path).resolve())
    except Exception:
        selected_resolved = selected_path
        render_resolved = render_path
    if selected_resolved != render_resolved:
        return "selected_route_output_promoted_to_active_markdown"
    return "selected_route_output_direct"


def _annotate_writeup_status_for_codex_route(
    *,
    writeup_status: dict[str, Any],
    selected_paper_output_path: str,
    render_source_markdown_path: str,
) -> dict[str, Any]:
    if not isinstance(writeup_status, dict):
        return {}

    selected_path = str(selected_paper_output_path or "").strip()
    render_path = str(render_source_markdown_path or "").strip()
    render_origin = _render_source_markdown_origin(
        selected_paper_output_path=selected_path,
        render_source_markdown_path=render_path,
    )

    if selected_path:
        writeup_status["selected_paper_output_path"] = selected_path
    if render_path:
        writeup_status["render_source_markdown_path"] = render_path
    if render_origin:
        writeup_status["render_source_markdown_origin"] = render_origin
    writeup_status["route_name"] = "codex_skills"
    writeup_status["selected_route"] = "codex_skills"
    writeup_status["native_compile_fallback_used"] = False

    status_path_text = str(writeup_status.get("status_path", "") or "").strip()
    if not status_path_text:
        return writeup_status

    status_path = Path(status_path_text).expanduser()
    payload = _read_json(status_path) if status_path.exists() else dict(writeup_status)
    payload["route_name"] = "codex_skills"
    payload["selected_route"] = "codex_skills"
    payload["selected_paper_output_path"] = selected_path
    payload["render_source_markdown_path"] = render_path
    payload["render_source_markdown_origin"] = render_origin
    payload["native_compile_fallback_used"] = False
    _write_json(status_path, payload)
    return writeup_status


def _compile_fallback_metadata(
    *,
    initial_status: dict[str, Any],
    recovery_status: dict[str, Any] | None = None,
) -> dict[str, Any]:
    recovery = recovery_status if isinstance(recovery_status, dict) else {}
    if not isinstance(initial_status, dict) or not initial_status:
        return {}
    initial_pdf_artifact_available = bool(
        initial_status.get(
            "pdf_artifact_available",
            bool(
                initial_status.get("pdf_path", "")
                or initial_status.get("final_pdf_path", "")
            ),
        )
    )
    recovery_pdf_artifact_available = bool(
        recovery.get(
            "pdf_artifact_available",
            bool(recovery.get("pdf_path", "") or recovery.get("final_pdf_path", "")),
        )
    )
    return {
        "used": True,
        "initial_reason": str(initial_status.get("reason", "") or "").strip(),
        "initial_status_path": str(initial_status.get("status_path", "") or "").strip(),
        "initial_stdout_tail": str(initial_status.get("stdout_tail", "") or "").strip(),
        "initial_stderr_tail": str(initial_status.get("stderr_tail", "") or "").strip(),
        "initial_success": bool(initial_status.get("success", False)),
        "initial_pipeline_success": bool(initial_status.get("success", False)),
        "initial_pdf_artifact_available": initial_pdf_artifact_available,
        "recovery_reason": str(recovery.get("reason", "") or "").strip(),
        "recovery_status_path": str(recovery.get("status_path", "") or "").strip(),
        "recovery_stdout_tail": str(recovery.get("stdout_tail", "") or "").strip(),
        "recovery_stderr_tail": str(recovery.get("stderr_tail", "") or "").strip(),
        "recovery_success": bool(recovery.get("success", False)),
        "recovery_pipeline_success": bool(recovery.get("success", False)),
        "recovery_pdf_artifact_available": recovery_pdf_artifact_available,
    }


def _path_from_text(path_text: str, *, base_dir: Path) -> Path:
    normalized = str(path_text or "").strip()
    if not normalized:
        return Path("")
    candidate = Path(normalized).expanduser()
    if candidate.is_absolute():
        return candidate
    return (base_dir / candidate).resolve()


def _copy_file_if_exists(source: Path, destination: Path) -> bool:
    if not source.exists() or not source.is_file():
        return False
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)
    return True


def _copy_tree_if_exists(source: Path, destination: Path) -> bool:
    if not source.exists() or not source.is_dir():
        return False
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, destination, dirs_exist_ok=True)
    return True


def _resolve_generated_pdf_path(
    *,
    writeup_status: dict[str, Any],
    project_dir: Path,
) -> Path:
    candidate_paths = [
        str(writeup_status.get("final_pdf_path", "") or "").strip(),
        str(writeup_status.get("pdf_path", "") or "").strip(),
    ]
    pdf_outputs = (
        writeup_status.get("pdf_outputs", {})
        if isinstance(writeup_status.get("pdf_outputs", {}), dict)
        else {}
    )
    candidate_paths.append(str(pdf_outputs.get("final_pdf_path", "") or "").strip())
    attempt_paths = (
        pdf_outputs.get("attempt_pdf_paths", [])
        if isinstance(pdf_outputs.get("attempt_pdf_paths", []), list)
        else []
    )
    for attempt_path in attempt_paths:
        candidate_paths.append(str(attempt_path or "").strip())
    for path_text in candidate_paths:
        candidate = _path_from_text(path_text, base_dir=project_dir)
        if str(candidate).strip() and candidate.exists() and candidate.is_file():
            return candidate
    return Path("")


def _truncate_text(text: str, limit: int = 220) -> str:
    compact = re.sub(r"\s+", " ", str(text or "").strip())
    if len(compact) <= limit:
        return compact
    return compact[: limit - 3].rstrip() + "..."


def _page_summary_line(page_text: str, page_number: int) -> str:
    for raw_line in str(page_text or "").splitlines():
        cleaned = re.sub(r"\s+", " ", raw_line).strip()
        if cleaned:
            return _truncate_text(cleaned, limit=180)
    return f"Page {page_number}"


def _page_section_markers(page_text: str) -> list[str]:
    return page_section_markers_from_text(page_text)


def _estimate_page_structure_from_summaries(
    page_summaries: list[dict[str, Any]],
    *,
    page_count: int,
) -> dict[str, int]:
    return estimate_main_and_appendix_page_counts(
        page_summaries,
        page_count=page_count,
    )


def _extract_pdf_page_texts(pdf_path: Path) -> list[str]:
    if pymupdf is not None:
        try:
            document = pymupdf.open(str(pdf_path))
            try:
                return [str(page.get_text("text") or "") for page in document]
            finally:
                document.close()
        except Exception:
            pass
    if PdfReader is not None:
        try:
            reader = PdfReader(str(pdf_path))
            return [str(page.extract_text() or "") for page in reader.pages]
        except Exception:
            return []
    return []


def _render_pdf_page_assets(
    *,
    pdf_path: Path,
    page_images_dir: Path,
    page_summaries_path: Path,
) -> dict[str, Any]:
    page_images_dir.mkdir(parents=True, exist_ok=True)
    page_texts = _extract_pdf_page_texts(pdf_path)
    image_paths: list[str] = []
    image_errors: list[str] = []
    for stale_image_path in page_images_dir.glob("page_*.png"):
        if not stale_image_path.is_file():
            continue
        if not re.fullmatch(r"page_\d{3}\.png", stale_image_path.name):
            continue
        try:
            stale_image_path.unlink()
        except OSError as exc:
            image_errors.append(f"stale_page_image_cleanup_failed:{stale_image_path.name}:{exc}")

    if pymupdf is not None:
        try:
            document = pymupdf.open(str(pdf_path))
            try:
                for page_index, page in enumerate(document, start=1):
                    image_path = page_images_dir / PAGE_IMAGE_FILENAME_TEMPLATE.format(
                        page_number=page_index
                    )
                    pixmap = page.get_pixmap(
                        matrix=pymupdf.Matrix(1.6, 1.6),
                        alpha=False,
                    )
                    pixmap.save(str(image_path))
                    image_paths.append(str(image_path))
            finally:
                document.close()
        except Exception as exc:
            image_errors.append(str(exc))
    else:
        image_errors.append("pymupdf_unavailable")

    page_summaries: list[dict[str, Any]] = []
    page_count = max(len(page_texts), len(image_paths))
    for page_number in range(1, page_count + 1):
        page_text = page_texts[page_number - 1] if page_number - 1 < len(page_texts) else ""
        image_path = image_paths[page_number - 1] if page_number - 1 < len(image_paths) else ""
        page_summaries.append(
            {
                "page_number": page_number,
                "summary_line": _page_summary_line(page_text, page_number),
                "text_excerpt": truncate_text_preserving_lines(page_text, limit=500),
                "heading_probe_text": page_text,
                "section_markers": _page_section_markers(page_text),
                "char_count": len(str(page_text or "").strip()),
                "image_path": image_path,
            }
        )

    payload = {
        "schema_version": PAGE_SUMMARIES_SCHEMA_VERSION,
        "pdf_path": str(pdf_path),
        "page_count": page_count,
        "page_image_count": len(image_paths),
        "page_summary_count": len(page_summaries),
        **_estimate_page_structure_from_summaries(
            page_summaries,
            page_count=page_count,
        ),
        "image_generation_errors": image_errors,
        "pages": page_summaries,
    }
    _write_json(page_summaries_path, payload)
    return {
        "success": page_count > 0 and len(image_paths) == page_count,
        "page_count": page_count,
        "page_image_count": len(image_paths),
        "page_summary_count": len(page_summaries),
        **_estimate_page_structure_from_summaries(
            page_summaries,
            page_count=page_count,
        ),
        "page_images_dir": str(page_images_dir),
        "page_summaries_path": str(page_summaries_path),
        "image_generation_errors": image_errors,
        "page_summaries_preview": page_summaries[:3],
    }


def _capture_route_render_artifacts(
    *,
    project_dir: Path,
    paths: dict[str, Path],
    writeup_status: dict[str, Any],
    compile_fallback_to_native: bool,
    selected_paper_output_path: str = "",
    render_source_markdown_path: str = "",
    render_source_markdown_origin: str = "",
    compile_fallback: dict[str, Any] | None = None,
) -> dict[str, Any]:
    render_dir = paths["render_dir"]
    render_dir.mkdir(parents=True, exist_ok=True)
    source_pdf_path = _resolve_generated_pdf_path(
        writeup_status=writeup_status,
        project_dir=project_dir,
    )
    copied_pdf = _copy_file_if_exists(source_pdf_path, paths["render_pdf_path"])
    copied_latex = _copy_tree_if_exists(project_dir / "latex", paths["render_latex_dir"])
    render_source_markdown_sha256 = _sha256_file(
        Path(str(render_source_markdown_path or "").strip())
    ) if str(render_source_markdown_path or "").strip() else ""

    page_assets = {
        "success": False,
        "page_count": 0,
        "page_image_count": 0,
        "page_summary_count": 0,
        "page_images_dir": str(paths["render_page_images_dir"]),
        "page_summaries_path": str(paths["render_page_summaries_path"]),
        "image_generation_errors": [],
        "page_summaries_preview": [],
    }
    if copied_pdf and paths["render_pdf_path"].exists():
        page_assets = _render_pdf_page_assets(
            pdf_path=paths["render_pdf_path"],
            page_images_dir=paths["render_page_images_dir"],
            page_summaries_path=paths["render_page_summaries_path"],
        )
    research_packet = _read_json(project_dir / "research_packet.json")
    constraints = (
        research_packet.get("constraints", {})
        if isinstance(research_packet.get("constraints", {}), dict)
        else {}
    )
    expected_main_page_count = int(
        constraints.get("main_text_page_target", constraints.get("page_limit", 0)) or 0
    )
    main_page_policy = str(
        constraints.get("main_text_page_policy", "exact") or "exact"
    ).strip().lower() or "exact"
    configured_main_page_policy = str(
        getattr(PaperConfig, "MULTIMODAL_MAIN_TEXT_PAGE_POLICY", main_page_policy)
        or main_page_policy
    ).strip().lower()
    if configured_main_page_policy in {"exact", "upper_bound"}:
        main_page_policy = configured_main_page_policy
    configured_main_page_target = int(
        getattr(
            PaperConfig,
            "MULTIMODAL_MAIN_TEXT_PAGE_TARGET",
            expected_main_page_count,
        )
        or 0
    )
    if configured_main_page_target > 0:
        expected_main_page_count = configured_main_page_target
    main_page_count_estimate = int(
        page_assets.get(
            "main_text_page_count_estimate",
            page_assets.get("main_page_count_estimate", 0),
        )
        or 0
    )
    if main_page_policy == "upper_bound":
        main_page_count_matches_target = not (
            expected_main_page_count > 0
            and main_page_count_estimate > expected_main_page_count
        )
    else:
        main_page_count_matches_target = not (
            expected_main_page_count > 0
            and main_page_count_estimate != expected_main_page_count
        )
    page_target_mismatch = not main_page_count_matches_target

    latex_template_path = paths["render_latex_dir"] / "template.tex"
    latex_log_path = paths["render_latex_dir"] / "template.log"
    compile_pipeline_success = bool(writeup_status.get("success", False))
    compile_pdf_artifact_available = bool(
        writeup_status.get(
            "pdf_artifact_available",
            bool(writeup_status.get("pdf_path", "") or writeup_status.get("final_pdf_path", "")),
        )
    )
    manifest = {
        "schema_version": RENDER_MANIFEST_SCHEMA_VERSION,
        "compile_success": compile_pdf_artifact_available,
        "compile_pipeline_success": compile_pipeline_success,
        "compile_pdf_artifact_available": compile_pdf_artifact_available,
        "compile_fallback_to_native": bool(compile_fallback_to_native),
        "compile_fallback": compile_fallback if isinstance(compile_fallback, dict) else {},
        "compile_status_path": str(writeup_status.get("status_path", "") or "").strip(),
        "selected_paper_output_path": str(selected_paper_output_path or "").strip(),
        "render_source_markdown_path": str(render_source_markdown_path or "").strip(),
        "render_source_markdown_origin": str(
            render_source_markdown_origin or ""
        ).strip(),
        "render_source_markdown_sha256": str(
            render_source_markdown_sha256 or ""
        ).strip(),
        "source_pdf_path": str(source_pdf_path) if str(source_pdf_path).strip() else "",
        "render_pdf_path": str(paths["render_pdf_path"]) if copied_pdf else "",
        "latex_source_dir": str(project_dir / "latex"),
        "render_latex_dir": str(paths["render_latex_dir"]) if copied_latex else "",
        "latex_template_path": str(latex_template_path) if latex_template_path.exists() else "",
        "latex_log_path": str(latex_log_path) if latex_log_path.exists() else "",
        "page_images_dir": str(paths["render_page_images_dir"]),
        "page_summaries_path": str(paths["render_page_summaries_path"])
        if Path(paths["render_page_summaries_path"]).exists()
        else "",
        "page_count": int(page_assets.get("page_count", 0) or 0),
        "page_image_count": int(page_assets.get("page_image_count", 0) or 0),
        "page_summary_count": int(page_assets.get("page_summary_count", 0) or 0),
        "main_page_count_estimate": main_page_count_estimate,
        "main_text_page_count_estimate": int(
            page_assets.get("main_text_page_count_estimate", main_page_count_estimate)
            or 0
        ),
        "pre_appendix_page_count_estimate": int(
            page_assets.get("pre_appendix_page_count_estimate", 0) or 0
        ),
        "references_start_page_estimate": int(
            page_assets.get("references_start_page_estimate", 0) or 0
        ),
        "references_start_is_page_top": bool(
            page_assets.get("references_start_is_page_top", 0)
        ),
        "backmatter_start_page_estimate": int(
            page_assets.get("backmatter_start_page_estimate", 0) or 0
        ),
        "backmatter_page_count_estimate": int(
            page_assets.get("backmatter_page_count_estimate", 0) or 0
        ),
        "appendix_page_count_estimate": int(
            page_assets.get("appendix_page_count_estimate", 0) or 0
        ),
        "appendix_start_page_estimate": int(
            page_assets.get("appendix_start_page_estimate", 0) or 0
        ),
        "expected_main_page_count": expected_main_page_count,
        "main_page_policy": main_page_policy,
        "main_page_count_matches_target": main_page_count_matches_target,
        "page_target_mismatch": page_target_mismatch,
        "image_generation_errors": list(page_assets.get("image_generation_errors", [])),
        "page_summaries_preview": list(page_assets.get("page_summaries_preview", [])),
        "pdf_outputs": (
            writeup_status.get("pdf_outputs", {})
            if isinstance(writeup_status.get("pdf_outputs", {}), dict)
            else {}
        ),
        "success": bool(copied_pdf and copied_latex and page_assets.get("success", False)),
    }
    _write_json(paths["render_manifest_path"], manifest)
    return manifest


def _review_artifact_summary(
    *,
    reviewer_result: dict[str, Any],
) -> dict[str, Any]:
    parsed_output = (
        reviewer_result.get("parsed_output", {})
        if isinstance(reviewer_result.get("parsed_output", {}), dict)
        else {}
    )
    reviewer_output_status = str(parsed_output.get("status", "") or "").strip().lower()
    if not bool(reviewer_result.get("success", False)):
        return {
            "review_verdict": "",
            "blocking_issue_ids": [],
            "blocking_issue_count": 0,
            "issue_count": 0,
            "review_verdict_exists": False,
            "review_issue_packet_exists": False,
            "reviewer_output_status": reviewer_output_status,
        }
    verdict_path = Path(str(reviewer_result.get("review_verdict_path", "") or "")).resolve()
    issue_packet_path = Path(
        str(reviewer_result.get("review_issue_packet_path", "") or "")
    ).resolve()
    verdict_payload = _read_json(verdict_path) if verdict_path.exists() else {}
    issue_packet_payload = _read_json(issue_packet_path) if issue_packet_path.exists() else {}
    blocking_issue_ids = _normalize_string_list(
        issue_packet_payload.get("blocking_issue_ids", [])
    )
    return {
        "review_verdict": str(verdict_payload.get("review_verdict", "") or "").strip(),
        "blocking_issue_ids": blocking_issue_ids,
        "blocking_issue_count": len(blocking_issue_ids),
        "issue_count": int(issue_packet_payload.get("issue_count", 0) or 0),
        "review_verdict_exists": bool(verdict_path.exists()),
        "review_issue_packet_exists": bool(issue_packet_path.exists()),
        "reviewer_output_status": reviewer_output_status,
    }


def _merge_review_summaries(
    *,
    reviewer_result: dict[str, Any],
    preferred_summary: dict[str, Any] | None = None,
) -> dict[str, Any]:
    merged_summary = _review_artifact_summary(reviewer_result=reviewer_result)
    preferred = preferred_summary if isinstance(preferred_summary, dict) else {}
    if "review_verdict" in preferred:
        merged_summary["review_verdict"] = str(
            preferred.get("review_verdict", "") or ""
        ).strip()
    if "blocking_issue_ids" in preferred:
        blocking_issue_ids = _normalize_string_list(
            preferred.get("blocking_issue_ids", [])
        )
        merged_summary["blocking_issue_ids"] = blocking_issue_ids
        merged_summary["blocking_issue_count"] = len(blocking_issue_ids)
    elif "blocking_issue_count" in preferred:
        merged_summary["blocking_issue_count"] = int(
            preferred.get("blocking_issue_count", 0) or 0
        )
    if "issue_count" in preferred:
        merged_summary["issue_count"] = int(preferred.get("issue_count", 0) or 0)
    if "reviewer_output_status" in preferred:
        merged_summary["reviewer_output_status"] = str(
            preferred.get("reviewer_output_status", "") or ""
        ).strip()
    return merged_summary


def _content_review_status(
    *,
    reviewer_result: dict[str, Any],
    expected_paper_markdown_sha256: str = "",
) -> dict[str, Any]:
    review_summary = _review_artifact_summary(reviewer_result=reviewer_result)
    review_verdict_path = Path(
        str(reviewer_result.get("review_verdict_path", "") or "")
    ).resolve()
    review_issue_packet_path = Path(
        str(reviewer_result.get("review_issue_packet_path", "") or "")
    ).resolve()
    verdict_payload = _read_json(review_verdict_path) if review_verdict_path.exists() else {}
    issue_packet_payload = (
        _read_json(review_issue_packet_path) if review_issue_packet_path.exists() else {}
    )
    verdict_hash = str(verdict_payload.get("paper_draft_sha256", "") or "").strip()
    issue_packet_hash = str(
        issue_packet_payload.get("paper_draft_sha256", "") or ""
    ).strip()
    expected_hash = str(expected_paper_markdown_sha256 or "").strip()
    draft_hash_matches = bool(
        not expected_hash
        or (
            verdict_hash
            and issue_packet_hash
            and verdict_hash == expected_hash
            and issue_packet_hash == expected_hash
        )
    )
    if not draft_hash_matches:
        review_summary = {
            **review_summary,
            "review_verdict": "",
            "blocking_issue_ids": [],
            "blocking_issue_count": 0,
            "issue_count": 0,
            "reviewer_output_status": "stale_output",
        }
    blocked = bool(
        not reviewer_result.get("success", False)
        or not draft_hash_matches
        or str(review_summary.get("review_verdict", "") or "").strip().lower() == "revise"
        or int(review_summary.get("blocking_issue_count", 0) or 0) > 0
    )
    return {
        "blocked": blocked,
        "review_summary": review_summary,
        "draft_hash_matches": draft_hash_matches,
    }


def _refresh_content_review_after_patch_round(
    *,
    project_dir: Path,
    route_paths: dict[str, Path],
    was_exhausted: bool,
) -> dict[str, Any]:
    if not _content_review_inputs_available(
        route_paths=route_paths,
        enhanced_paper_path=route_paths["enhanced_paper_path"],
    ):
        skipped_state = _skipped_content_review_state(
            route_paths=route_paths,
            enhanced_paper_path=route_paths["enhanced_paper_path"],
        )
        return {
            "reviewer_result": skipped_state["reviewer_result"],
            "review_summary": skipped_state["review_summary"],
            "blocked": False,
            "exhausted": False,
            "reason": skipped_state["reason"],
        }

    reviewer_result = _invoke_codex_content_reviewer_script(project_dir, paths=route_paths)
    review_state = _content_review_status(
        reviewer_result=reviewer_result,
        expected_paper_markdown_sha256=_sha256_file(project_dir / "paper_codex.md"),
    )
    if not bool(review_state.get("draft_hash_matches", True)):
        reviewer_result["success"] = False
        reviewer_result["reason"] = "content_review_stale_output"
    blocked = bool(review_state.get("blocked", False))
    exhausted = bool(blocked and was_exhausted)
    if exhausted:
        reason = "content_review_exhausted"
    elif blocked:
        reason = str(reviewer_result.get("reason", "") or "").strip() or "content_review_blocked"
    else:
        reason = str(reviewer_result.get("reason", "") or "").strip() or "content_review_completed"
    return {
        "reviewer_result": reviewer_result,
        "review_summary": review_state.get("review_summary", {}),
        "blocked": blocked,
        "exhausted": exhausted,
        "reason": reason,
    }


def _content_review_required_input_paths(
    *,
    route_paths: dict[str, Path],
    enhanced_paper_path: Path,
) -> list[Path]:
    return [
        enhanced_paper_path,
        route_paths["draft_dir"] / "claim_policy.json",
        route_paths["draft_dir"] / "sentence_manifest.json",
        route_paths["draft_dir"] / "section_support_maps" / "manifest.json",
    ]


def _content_review_inputs_available(
    *,
    route_paths: dict[str, Path],
    enhanced_paper_path: Path,
) -> bool:
    return all(
        path.exists()
        for path in _content_review_required_input_paths(
            route_paths=route_paths,
            enhanced_paper_path=enhanced_paper_path,
        )
    )


def _skipped_content_review_state(
    *,
    route_paths: dict[str, Path],
    enhanced_paper_path: Path,
) -> dict[str, Any]:
    return {
        "success": True,
        "blocked": False,
        "exhausted": False,
        "gate_open": True,
        "reason": "content_review_skipped_unavailable_inputs",
        "review_summary": {
            "review_verdict": "pass",
            "blocking_issue_ids": [],
            "blocking_issue_count": 0,
            "issue_count": 0,
        },
        "reviewer_result": {
            "success": True,
            "review_verdict_path": str(route_paths["content_review_verdict_path"]),
            "review_issue_packet_path": str(route_paths["content_review_issue_packet_path"]),
            "reason": "content_review_skipped_unavailable_inputs",
        },
        "paper_output_path": str(enhanced_paper_path),
        "patch_round_count": 0,
    }


def _append_content_review_patch_manifest(
    *,
    project_dir: Path,
    route_paths: dict[str, Path],
    reviewer_result: dict[str, Any],
    review_summary: dict[str, Any],
) -> dict[str, Any]:
    def _is_actionable_issue(issue: Any) -> bool:
        if not isinstance(issue, dict):
            return False
        issue_id = str(issue.get("issue_id", "") or "").strip()
        status = str(issue.get("status", "") or "").strip().lower()
        return bool(issue_id) and status not in {"fixed", "stale"}

    issue_packet_path = Path(
        str(reviewer_result.get("review_issue_packet_path", "") or "")
    ).resolve()
    issue_packet_payload = _read_json(issue_packet_path) if issue_packet_path.exists() else {}
    blocking_issue_ids = _normalize_string_list(
        issue_packet_payload.get(
            "blocking_issue_ids",
            review_summary.get("blocking_issue_ids", []),
        )
    )
    trigger_issue_ids = blocking_issue_ids or [
        str(issue.get("issue_id", "") or "").strip()
        for issue in (
            issue_packet_payload.get("issues", [])
            if isinstance(issue_packet_payload.get("issues", []), list)
            else []
        )
        if _is_actionable_issue(issue)
    ]
    if not trigger_issue_ids:
        return {}
    patch_round_index = _next_patch_round_index(route_paths)
    patch_manifest_path = route_paths["patch_manifests_dir"] / PATCH_MANIFEST_FILENAME_TEMPLATE.format(
        round_index=patch_round_index
    )
    patch_manifest = {
        "schema_version": PATCH_MANIFEST_SCHEMA_VERSION,
        "route_name": "codex_skills",
        "patch_manifest_path": str(patch_manifest_path),
        "patch_round_index": patch_round_index,
        "iteration_id": f"content_review_patch_round_{patch_round_index:03d}",
        "execution_state": "pending",
        "patch_intent": "targeted_writer_patch",
        "trigger_source": "review_blocked",
        "review_verdict": str(review_summary.get("review_verdict", "") or "").strip(),
        "review_verdict_path": str(
            reviewer_result.get("review_verdict_path", "")
            or route_paths["content_review_verdict_path"]
        ),
        "review_issue_packet_path": str(issue_packet_path),
        "trigger_issue_ids": trigger_issue_ids,
        "blocking_issue_ids": blocking_issue_ids,
        "trigger_issue_count": len(trigger_issue_ids),
        "before_hashes": _patch_manifest_before_hashes(
            project_dir=project_dir,
            route_paths=route_paths,
        ),
        "after_hashes": {},
        "support_maps_regenerated": False,
        "status_reason": "content_review_blocked_pending_patch_execution",
    }
    _write_json(patch_manifest_path, patch_manifest)
    return patch_manifest


def _finalize_content_review_patch_manifest(
    *,
    project_dir: Path,
    route_paths: dict[str, Path],
    patch_manifest_path: Path,
    patch_result: dict[str, Any],
    content_reviewer_result: dict[str, Any],
) -> dict[str, Any]:
    payload = _read_json(patch_manifest_path)
    if not payload:
        return {}
    before_hashes = (
        payload.get("before_hashes", {})
        if isinstance(payload.get("before_hashes", {}), dict)
        else {}
    )
    after_hashes = _patch_manifest_before_hashes(
        project_dir=project_dir,
        route_paths=route_paths,
    )
    review_summary = _review_artifact_summary(reviewer_result=content_reviewer_result)
    if not bool(patch_result.get("success", False)):
        execution_state = "failed"
        status_reason = str(patch_result.get("reason", "") or "").strip() or "content_review_patch_round_failed"
    elif not bool(content_reviewer_result.get("success", False)):
        execution_state = "failed"
        status_reason = str(content_reviewer_result.get("reason", "") or "").strip() or "content_review_reviewer_failed"
    elif str(review_summary.get("review_verdict", "") or "").strip().lower() == "revise":
        execution_state = "applied"
        status_reason = "content_review_patch_round_review_blocked"
    else:
        execution_state = "applied"
        status_reason = "content_review_patch_round_completed"
    payload.update(
        {
            "execution_state": execution_state,
            "after_hashes": after_hashes,
            "support_maps_regenerated": _support_maps_regenerated(
                before_hashes=before_hashes,
                after_hashes=after_hashes,
            ),
            "appendix_patch_entries": (
                patch_result.get("appendix_patch_entries", [])
                if isinstance(patch_result.get("appendix_patch_entries", []), list)
                else []
            ),
            "appendix_patch_applied": bool(
                patch_result.get("appendix_patch_entries", [])
            ),
            "writer_status": {
                "success": bool(patch_result.get("success", False)),
                "reason": str(patch_result.get("reason", "") or "").strip(),
                "status_path": str(patch_result.get("patch_status_path", "") or "").strip(),
                "paper_output_path": str(patch_result.get("paper_output_path", "") or "").strip(),
            },
            "reviewer_status": {
                "success": bool(content_reviewer_result.get("success", False)),
                "reason": str(content_reviewer_result.get("reason", "") or "").strip(),
                "review_verdict": str(review_summary.get("review_verdict", "") or "").strip(),
                "blocking_issue_count": int(review_summary.get("blocking_issue_count", 0) or 0),
                "review_verdict_path": str(
                    content_reviewer_result.get("review_verdict_path", "")
                    or route_paths["content_review_verdict_path"]
                ),
                "review_issue_packet_path": str(
                    content_reviewer_result.get("review_issue_packet_path", "")
                    or route_paths["content_review_issue_packet_path"]
                ),
            },
            "status_reason": status_reason,
        }
    )
    _write_json(patch_manifest_path, payload)
    return payload


def _run_content_review_patch_loop(
    *,
    project_dir: Path,
    route_paths: dict[str, Path],
    enhanced_paper_path: Path,
) -> dict[str, Any]:
    if not _content_review_inputs_available(
        route_paths=route_paths,
        enhanced_paper_path=enhanced_paper_path,
    ):
        return _skipped_content_review_state(
            route_paths=route_paths,
            enhanced_paper_path=enhanced_paper_path,
        )
    content_review_bundle = content_reviewer_script_module._build_content_review_bundle(
        project_dir
    )
    route_paths["content_review_bundle_path"].parent.mkdir(parents=True, exist_ok=True)
    _write_json(route_paths["content_review_bundle_path"], content_review_bundle)

    reviewer_result = _invoke_codex_content_reviewer_script(project_dir, paths=route_paths)
    review_state = _content_review_status(
        reviewer_result=reviewer_result,
        expected_paper_markdown_sha256=_sha256_file(enhanced_paper_path),
    )
    if not bool(review_state.get("draft_hash_matches", True)):
        reviewer_result["success"] = False
        reviewer_result["reason"] = "content_review_stale_output"
    blocked = bool(review_state["blocked"])
    review_summary = review_state["review_summary"]
    current_paper_output_path = str(enhanced_paper_path)
    patch_round_count = 0

    while blocked and bool(reviewer_result.get("success", False)) and patch_round_count < MAX_PATCH_ROUNDS:
        patch_manifest = _append_content_review_patch_manifest(
            project_dir=project_dir,
            route_paths=route_paths,
            reviewer_result=reviewer_result,
            review_summary=review_summary,
        )
        if not patch_manifest:
            break
        patch_round_count += 1
        patch_manifest_path = Path(
            str(patch_manifest.get("patch_manifest_path", "") or "")
        ).resolve()
        patch_result = _invoke_codex_patch_round(
            project_dir,
            paths=route_paths,
            patch_manifest_path=patch_manifest_path,
            review_issue_packet_path=Path(
                str(reviewer_result.get("review_issue_packet_path", "") or "").strip()
            ).resolve(),
        )
        patched_paper_path = Path(
            str(patch_result.get("paper_output_path", "") or "")
        ).resolve()
        if bool(patch_result.get("success", False)) and patched_paper_path.exists():
            current_paper_output_path = str(patched_paper_path)
            patch_result["appendix_patch_entries"] = _apply_appendix_patch_entries_v2(
                project_dir=project_dir,
                reviewer_result=reviewer_result,
            )
            if any(
                str(entry.get("status", "") or "").strip().lower() == "failed"
                for entry in (
                    patch_result.get("appendix_patch_entries", [])
                    if isinstance(patch_result.get("appendix_patch_entries", []), list)
                    else []
                )
                if isinstance(entry, dict)
            ):
                patch_result["success"] = False
                patch_result["reason"] = "appendix_plot_refresh_failed"
                blocked = True
                _finalize_content_review_patch_manifest(
                    project_dir=project_dir,
                    route_paths=route_paths,
                    patch_manifest_path=patch_manifest_path,
                    patch_result=patch_result,
                    content_reviewer_result=reviewer_result,
                )
                break
            reviewer_result = _invoke_codex_content_reviewer_script(project_dir, paths=route_paths)
            review_state = _content_review_status(
                reviewer_result=reviewer_result,
                expected_paper_markdown_sha256=_sha256_file(patched_paper_path),
            )
            if not bool(review_state.get("draft_hash_matches", True)):
                reviewer_result["success"] = False
                reviewer_result["reason"] = "content_review_stale_output"
            blocked = bool(review_state["blocked"])
            review_summary = review_state["review_summary"]
        else:
            blocked = True
        _finalize_content_review_patch_manifest(
            project_dir=project_dir,
            route_paths=route_paths,
            patch_manifest_path=patch_manifest_path,
            patch_result=patch_result,
            content_reviewer_result=reviewer_result,
        )
        if not bool(patch_result.get("success", False)):
            break

    reviewer_success = bool(reviewer_result.get("success", False))
    exhausted = bool(
        blocked
        and reviewer_success
        and patch_round_count >= MAX_PATCH_ROUNDS
    )
    gate_open = bool(reviewer_success and (not blocked or exhausted))
    if exhausted:
        content_review_reason = "content_review_exhausted"
    elif blocked:
        content_review_reason = "content_review_blocked"
    else:
        content_review_reason = str(reviewer_result.get("reason", "") or "").strip() or (
            "content_review_passed"
        )
    return {
        "success": gate_open,
        "blocked": blocked,
        "exhausted": exhausted,
        "gate_open": gate_open,
        "reason": content_review_reason,
        "review_summary": review_summary,
        "reviewer_result": reviewer_result,
        "paper_output_path": current_paper_output_path,
        "patch_round_count": patch_round_count,
    }


def _patch_manifest_file_entries(entries: dict[str, Path]) -> dict[str, dict[str, Any]]:
    payload: dict[str, dict[str, Any]] = {}
    for key, path in entries.items():
        payload[key] = {
            "path": str(path),
            "exists": bool(path.exists() and path.is_file()),
            "sha256": _sha256_file(path),
        }
    return payload


def _patch_manifest_before_hashes(
    *,
    project_dir: Path,
    route_paths: dict[str, Path],
) -> dict[str, dict[str, Any]]:
    entries = {
        "paper_markdown_md": project_dir / "paper.md",
        "paper_codex_md": route_paths["enhanced_paper_path"],
        "research_packet_json": project_dir / "research_packet.json",
        "appendix_support_json": project_dir / "writeup_inputs" / "appendix_support.json",
        "appendix_brief_json": project_dir / "writeup_inputs" / "appendix_brief.json",
        "claim_policy_json": route_paths["draft_dir"] / "claim_policy.json",
        "section_tasks_json": route_paths["draft_dir"] / "section_tasks.json",
        "evidence_priority_map_json": route_paths["draft_dir"] / "evidence_priority_map.json",
        "sentence_manifest_json": route_paths["draft_dir"] / "sentence_manifest.json",
        "section_support_manifest_json": route_paths["draft_dir"] / "section_support_maps" / "manifest.json",
        "content_review_verdict_json": route_paths["content_review_verdict_path"],
        "content_review_issue_packet_json": route_paths["content_review_issue_packet_path"],
        "review_verdict_json": route_paths["review_verdict_path"],
        "review_issue_packet_json": route_paths["review_issue_packet_path"],
        "layout_patch_state_json": route_paths["layout_patch_state_path"],
    }
    section_support_maps_dir = route_paths["draft_dir"] / "section_support_maps"
    if section_support_maps_dir.exists():
        for support_path in sorted(section_support_maps_dir.glob("*.json")):
            if support_path.is_file():
                entries[f"section_support_map::{support_path.stem}"] = support_path
    return _patch_manifest_file_entries(entries)


def _existing_patch_manifest_paths(route_paths: dict[str, Path]) -> list[Path]:
    patch_manifests_dir = route_paths["patch_manifests_dir"]
    if not patch_manifests_dir.exists():
        return []
    manifests: list[tuple[int, Path]] = []
    for path in patch_manifests_dir.glob("patch_round_*.json"):
        if not path.is_file():
            continue
        match = PATCH_MANIFEST_FILENAME_RE.fullmatch(path.name)
        if not match:
            continue
        manifests.append((int(match.group(1)), path))
    return [path for _, path in sorted(manifests, key=lambda item: item[0])]


def _next_patch_round_index(route_paths: dict[str, Path]) -> int:
    max_round_index = 0
    for path in _existing_patch_manifest_paths(route_paths):
        match = PATCH_MANIFEST_FILENAME_RE.fullmatch(path.name)
        if not match:
            continue
        max_round_index = max(max_round_index, int(match.group(1)))
    return max_round_index + 1


def _append_pending_patch_manifest(
    *,
    project_dir: Path,
    route_paths: dict[str, Path],
    route_status_summary: dict[str, Any],
    reviewer_result: dict[str, Any],
) -> dict[str, Any]:
    selected_route_result = str(
        route_status_summary.get("selected_route_result", "") or ""
    ).strip()
    if selected_route_result != "review_blocked":
        return {}

    review_summary = (
        route_status_summary.get("review_summary", {})
        if isinstance(route_status_summary.get("review_summary", {}), dict)
        else {}
    )
    compile_fallback = (
        route_status_summary.get("compile_fallback", {})
        if isinstance(route_status_summary.get("compile_fallback", {}), dict)
        else {}
    )
    issue_packet_path = Path(
        str(
            reviewer_result.get("review_issue_packet_path", "")
            or route_paths["review_issue_packet_path"]
        )
    ).resolve()
    issue_packet_payload = _read_json(issue_packet_path) if issue_packet_path.exists() else {}
    blocking_issue_ids = _normalize_string_list(
        issue_packet_payload.get(
            "blocking_issue_ids",
            review_summary.get("blocking_issue_ids", []),
        )
    )
    trigger_issue_ids = blocking_issue_ids or [
        str(issue.get("issue_id", "") or "").strip()
        for issue in (
            issue_packet_payload.get("issues", [])
            if isinstance(issue_packet_payload.get("issues", []), list)
            else []
        )
        if isinstance(issue, dict)
        and str(issue.get("status", "") or "").strip().lower() != "fixed"
        and str(issue.get("issue_id", "") or "").strip()
    ]
    if not trigger_issue_ids:
        return {}

    patch_round_index = _next_patch_round_index(route_paths)
    patch_manifest_path = route_paths["patch_manifests_dir"] / PATCH_MANIFEST_FILENAME_TEMPLATE.format(
        round_index=patch_round_index
    )
    patch_manifest = {
        "schema_version": PATCH_MANIFEST_SCHEMA_VERSION,
        "route_name": "codex_skills",
        "patch_manifest_path": str(patch_manifest_path),
        "patch_round_index": patch_round_index,
        "iteration_id": f"patch_round_{patch_round_index:03d}",
        "execution_state": "pending",
        "patch_intent": "targeted_writer_patch",
        "trigger_source": "review_blocked",
        "review_verdict": str(route_status_summary.get("review_verdict", "") or "").strip(),
        "review_verdict_path": str(
            reviewer_result.get("review_verdict_path", "")
            or route_paths["review_verdict_path"]
        ),
        "review_issue_packet_path": str(issue_packet_path),
        "trigger_issue_ids": trigger_issue_ids,
        "blocking_issue_ids": blocking_issue_ids,
        "trigger_issue_count": len(trigger_issue_ids),
        "before_hashes": _patch_manifest_before_hashes(
            project_dir=project_dir,
            route_paths=route_paths,
        ),
        "after_hashes": {},
        "support_maps_regenerated": False,
        "appendix_patch_entries": [],
        "appendix_patch_applied": False,
        "status_reason": "review_blocked_pending_patch_execution",
    }
    _write_json(patch_manifest_path, patch_manifest)
    return patch_manifest


def _patch_round_entries(route_paths: dict[str, Path]) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for path in _existing_patch_manifest_paths(route_paths):
        payload = _read_json(path)
        writer_status = (
            payload.get("writer_status", {})
            if isinstance(payload.get("writer_status", {}), dict)
            else {}
        )
        render_status = (
            payload.get("render_status", {})
            if isinstance(payload.get("render_status", {}), dict)
            else {}
        )
        reviewer_status = (
            payload.get("reviewer_status", {})
            if isinstance(payload.get("reviewer_status", {}), dict)
            else {}
        )
        entries.append(
            {
                "patch_manifest_path": str(path),
                "patch_round_index": int(payload.get("patch_round_index", 0) or 0),
                "iteration_id": str(payload.get("iteration_id", "") or "").strip(),
                "execution_state": str(payload.get("execution_state", "") or "").strip(),
                "deterministic_layout_only": bool(
                    payload.get("deterministic_layout_only", False)
                ),
                "trigger_issue_ids": _normalize_string_list(payload.get("trigger_issue_ids", [])),
                "blocking_issue_ids": _normalize_string_list(payload.get("blocking_issue_ids", [])),
                "support_maps_regenerated": bool(payload.get("support_maps_regenerated", False)),
                "appendix_patch_applied": bool(payload.get("appendix_patch_applied", False)),
                "appendix_patch_entry_count": len(
                    payload.get("appendix_patch_entries", [])
                    if isinstance(payload.get("appendix_patch_entries", []), list)
                    else []
                ),
                "before_hashes_recorded": bool(payload.get("before_hashes")),
                "after_hashes_recorded": bool(payload.get("after_hashes")),
                "status_reason": str(payload.get("status_reason", "") or "").strip(),
                "writer_success": bool(writer_status.get("success", False)),
                "render_success": bool(render_status.get("render_success", False)),
                "reviewer_success": bool(reviewer_status.get("success", False)),
                "review_verdict": str(reviewer_status.get("review_verdict", "") or "").strip(),
                "blocking_issue_count": int(reviewer_status.get("blocking_issue_count", 0) or 0),
                "snapshot_dir": str(
                    (
                        payload.get("snapshot_artifacts", {})
                        if isinstance(payload.get("snapshot_artifacts", {}), dict)
                        else {}
                    ).get("snapshot_dir", "")
                    or ""
                ).strip(),
            }
        )
    return entries


def _selected_patch_issue_rows(
    *,
    patch_manifest: dict[str, Any],
    issue_packet: dict[str, Any],
) -> list[dict[str, Any]]:
    trigger_issue_ids = _normalize_string_list(
        patch_manifest.get(
            "trigger_issue_ids",
            issue_packet.get("blocking_issue_ids", []),
        )
    )
    trigger_page_budget_issue_ids = _page_budget_trigger_ids(trigger_issue_ids)
    issue_rows = (
        issue_packet.get("issues", [])
        if isinstance(issue_packet.get("issues", []), list)
        else []
    )
    selected_rows: list[dict[str, Any]] = []
    for issue in issue_rows:
        if not isinstance(issue, dict):
            continue
        issue_id = str(issue.get("issue_id", "") or "").strip()
        if trigger_issue_ids and issue_id not in trigger_issue_ids:
            if not (
                trigger_page_budget_issue_ids
                and _route_issue_is_page_budget(issue)
            ):
                continue
        if (
            trigger_page_budget_issue_ids
            and _route_issue_is_page_budget(issue)
            and issue_id == "issue_main_page_budget"
        ):
            selected_rows.append(issue)
            continue
        selected_rows.append(issue)
    return selected_rows


def _route_issue_is_main_result_layout_repair(issue: Any) -> bool:
    payload = issue if isinstance(issue, dict) else {}
    category = str(payload.get("category", "") or "").strip().lower()
    required_action = str(payload.get("required_action", "") or "").strip().lower()
    section_id = str(payload.get("section_id", "") or "").strip().lower()
    title = str(payload.get("title", "") or "").strip().lower()
    detail = str(payload.get("detail", "") or "").strip().lower()
    claim_ids = _normalize_string_list(payload.get("claim_ids", []))
    sentence_ids = _normalize_string_list(payload.get("sentence_ids", []))
    citation_ids = _normalize_string_list(payload.get("citation_ids", []))
    figure_ids = [
        str(value or "").strip().lower()
        for value in (
            payload.get("figure_ids", [])
            if isinstance(payload.get("figure_ids", []), list)
            else []
        )
        if str(value or "").strip()
    ]
    figure_markers = (
        "figure 1",
        "figure 2",
        "table 1",
        "main result table",
        "tm-delta",
        "ablation",
    )
    if category != "figure_text_mismatch":
        return False
    if required_action not in {"fix_figure_reference", "layout_patch"}:
        return False
    if claim_ids or sentence_ids or citation_ids:
        return False
    if section_id not in {"", "experiments", "main_text", "main_text_pagination"}:
        return False
    issue_text = f"{title}\n{detail}"
    if any(marker in issue_text for marker in figure_markers):
        return True
    return any(
        any(marker in figure_id for marker in figure_markers)
        for figure_id in figure_ids
    )


def _page_budget_issue_requires_writer_revision(
    *,
    page_budget: dict[str, Any],
    selected_issue_rows: list[dict[str, Any]],
) -> bool:
    if any(_route_issue_is_page_budget(issue) for issue in selected_issue_rows):
        return True
    if _page_budget_shortfall(page_budget) > 0:
        return True

    policy = str(page_budget.get("policy", "exact") or "exact").strip().lower() or "exact"
    expected_main_page_count = int(page_budget.get("expected_main_page_count", 0) or 0)
    actual_main_page_count = int(page_budget.get("actual_main_page_count", 0) or 0)
    if expected_main_page_count > 0 and actual_main_page_count > 0:
        if policy == "upper_bound":
            return bool(actual_main_page_count > expected_main_page_count)
        return bool(actual_main_page_count != expected_main_page_count)
    return bool(page_budget.get("page_budget_mismatch", False))


def _is_layout_only_patch_round(
    *,
    patch_manifest: dict[str, Any],
    issue_packet: dict[str, Any],
) -> bool:
    selected_issue_rows = _selected_patch_issue_rows(
        patch_manifest=patch_manifest,
        issue_packet=issue_packet,
    )
    page_budget = (
        issue_packet.get("page_budget", {})
        if isinstance(issue_packet.get("page_budget", {}), dict)
        else {}
    )
    if _page_budget_issue_requires_writer_revision(
        page_budget=page_budget,
        selected_issue_rows=selected_issue_rows,
    ):
        return False
    if not selected_issue_rows:
        return False

    for issue in selected_issue_rows:
        category = str(issue.get("category", "") or "").strip().lower()
        required_action = str(issue.get("required_action", "") or "").strip().lower()
        if category in {"layout", "appendix_organization"}:
            if required_action and required_action != "layout_patch":
                return False
            continue
        if _route_issue_is_main_result_layout_repair(issue):
            continue
        return False
    return True


def _patch_round_index_from_path(path: Path) -> int:
    match = PATCH_MANIFEST_FILENAME_RE.fullmatch(path.name)
    if not match:
        return 0
    return int(match.group(1))


def _invoke_codex_patch_round(
    project_dir: Path,
    *,
    paths: dict[str, Path],
    patch_manifest_path: Path,
    review_issue_packet_path: Path | None = None,
) -> dict[str, Any]:
    patch_round_index = _patch_round_index_from_path(patch_manifest_path)
    status_path = (
        paths["reports_dir"] / f"paper_codex_patch_round_{patch_round_index:03d}_status.json"
    )
    script_path = _resolve_codex_route_script_path()
    timeout_seconds = int(PaperConfig.MULTIMODAL_CODEX_TIMEOUT_SECONDS)
    command = [
        str(Config.USER_PYTHON_PATH),
        str(script_path),
        "--project-dir",
        str(project_dir),
        "--status-path",
        str(status_path),
        "--codex-binary",
        str(ExperimentConfig.CODEX_CLI_BINARY or "codex"),
        "--model",
        str(PaperConfig.MULTIMODAL_CODEX_MODEL or ""),
        "--timeout-seconds",
        str(timeout_seconds),
        "--sandbox",
        str(PaperConfig.MULTIMODAL_CODEX_SANDBOX or "workspace-write"),
        "--execution-backend",
        "docker",
        "--patch-manifest-path",
        str(patch_manifest_path),
        "--review-issue-packet-path",
        str(review_issue_packet_path or paths["review_issue_packet_path"]),
    ]
    if PaperConfig.MULTIMODAL_CODEX_DRY_RUN:
        command.append("--dry-run")

    result = {
        "route_mode": "codex_skills",
        "route_script_path": str(script_path),
        "patch_manifest_path": str(patch_manifest_path),
        "patch_status_path": str(status_path),
        "patch_round_index": patch_round_index,
        "paper_output_path": str(paths["enhanced_paper_path"]),
        "success": False,
        "reason": "",
        "stdout_tail": "",
        "stderr_tail": "",
        "parsed_output": {},
    }
    if not script_path.exists():
        result["reason"] = f"missing_codex_route_script: {script_path}"
        return result

    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=max(timeout_seconds + 60, 120),
            cwd=str(REPO_ROOT),
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        result["reason"] = "codex_patch_round_timeout"
        result["stdout_tail"] = str(exc.stdout or "")[-4000:]
        result["stderr_tail"] = str(exc.stderr or "")[-4000:]
        return result
    except FileNotFoundError as exc:
        result["reason"] = f"codex_patch_round_launch_failed: {exc}"
        return result

    result["stdout_tail"] = str(completed.stdout or "")[-4000:]
    result["stderr_tail"] = str(completed.stderr or "")[-4000:]
    status_payload = _read_json(status_path)
    result["success"] = bool(status_payload.get("success", False))
    result["reason"] = str(
        status_payload.get("reason", "") or result["reason"] or ""
    ).strip()
    if not result["reason"]:
        if status_payload:
            result["reason"] = "codex_patch_round_status_missing_reason"
        elif completed.returncode != 0:
            result["reason"] = f"codex_patch_round_exit_{completed.returncode}"
        else:
            result["reason"] = f"missing_codex_patch_round_status: {status_path}"
    result["paper_output_path"] = str(
        status_payload.get("paper_output_path", "") or result["paper_output_path"]
    )
    parsed_output = (
        status_payload.get("parsed_output", {})
        if isinstance(status_payload.get("parsed_output", {}), dict)
        else {}
    )
    result["parsed_output"] = parsed_output
    result["status_payload"] = status_payload
    result["returncode"] = int(completed.returncode)
    return result


def _sync_active_paper_from_enhanced(project_dir: Path, enhanced_paper_path: Path) -> bool:
    target_paper_path = project_dir / "paper.md"
    if not enhanced_paper_path.exists() or not target_paper_path.exists():
        return False
    target_paper_path.write_text(
        enhanced_paper_path.read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    return True


def _support_maps_regenerated(
    *,
    before_hashes: dict[str, Any],
    after_hashes: dict[str, Any],
) -> bool:
    tracked_prefixes = (
        "sentence_manifest_json",
        "section_support_manifest_json",
        "section_support_map::",
    )
    for key, after_entry in after_hashes.items():
        if not any(key.startswith(prefix) for prefix in tracked_prefixes):
            continue
        if not isinstance(after_entry, dict) or not after_entry.get("exists", False):
            continue
        before_entry = (
            before_hashes.get(key, {})
            if isinstance(before_hashes.get(key, {}), dict)
            else {}
        )
        if str(before_entry.get("sha256", "") or "").strip() != str(
            after_entry.get("sha256", "") or ""
        ).strip():
            return True
    return False


def _patch_snapshot_dir(patch_manifest_path: Path) -> Path:
    return patch_manifest_path.parent / patch_manifest_path.stem


def _copy_patch_snapshot(source_path: Path, destination_path: Path) -> dict[str, Any]:
    exists = bool(source_path.exists() and source_path.is_file())
    payload = {
        "source_path": str(source_path),
        "snapshot_path": "",
        "exists": exists,
    }
    if not exists:
        return payload
    try:
        if source_path.resolve() == destination_path.resolve():
            payload["snapshot_path"] = str(destination_path)
            payload["exists"] = True
            return payload
    except Exception:
        pass
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source_path, destination_path)
    payload["snapshot_path"] = str(destination_path)
    payload["exists"] = bool(destination_path.exists() and destination_path.is_file())
    return payload


def _write_patch_manifest_snapshots(
    *,
    route_paths: dict[str, Path],
    patch_manifest_path: Path,
    writeup_status: dict[str, Any] | None = None,
) -> dict[str, Any]:
    snapshot_dir = _patch_snapshot_dir(patch_manifest_path)
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    compile_status = writeup_status if isinstance(writeup_status, dict) else {}
    effective_review_issue_packet_path = Path(
        str(compile_status.get("effective_review_issue_packet_path", "") or "").strip()
    )
    layout_patch_state_snapshot_path = Path(
        str(compile_status.get("layout_patch_state_snapshot_path", "") or "").strip()
    )
    snapshots = {
        "render_manifest_json": _copy_patch_snapshot(
            route_paths["render_manifest_path"],
            snapshot_dir / "render_manifest.json",
        ),
        "page_summaries_json": _copy_patch_snapshot(
            route_paths["render_page_summaries_path"],
            snapshot_dir / "page_summaries.json",
        ),
        "review_verdict_json": _copy_patch_snapshot(
            route_paths["review_verdict_path"],
            snapshot_dir / "review_verdict.json",
        ),
        "review_issue_packet_json": _copy_patch_snapshot(
            route_paths["review_issue_packet_path"],
            snapshot_dir / "review_issue_packet.json",
        ),
        "reviewer_status_json": _copy_patch_snapshot(
            route_paths["reviewer_status_path"],
            snapshot_dir / "paper_codex_reviewer_status.json",
        ),
        "effective_review_issue_packet_json": _copy_patch_snapshot(
            effective_review_issue_packet_path,
            snapshot_dir / "effective_review_issue_packet.json",
        ),
        "layout_patch_state_json": _copy_patch_snapshot(
            layout_patch_state_snapshot_path
            if str(layout_patch_state_snapshot_path).strip()
            else route_paths["layout_patch_state_path"],
            snapshot_dir / "layout_patch_state.json",
        ),
    }
    return {
        "snapshot_dir": str(snapshot_dir),
        **snapshots,
    }


def _finalize_patch_manifest(
    *,
    project_dir: Path,
    route_paths: dict[str, Path],
    patch_manifest_path: Path,
    patch_result: dict[str, Any],
    writeup_status: dict[str, Any],
    render_manifest: dict[str, Any],
    reviewer_result: dict[str, Any],
) -> dict[str, Any]:
    payload = _read_json(patch_manifest_path)
    if not payload:
        return {}

    review_summary = _review_artifact_summary(reviewer_result=reviewer_result)
    before_hashes = (
        payload.get("before_hashes", {})
        if isinstance(payload.get("before_hashes", {}), dict)
        else {}
    )
    after_hashes = _patch_manifest_before_hashes(
        project_dir=project_dir,
        route_paths=route_paths,
    )
    review_verdict = str(review_summary.get("review_verdict", "") or "").strip().lower()
    blocking_issue_count = int(review_summary.get("blocking_issue_count", 0) or 0)
    compile_pipeline_success = bool(writeup_status.get("success", False))
    compile_success = bool(
        writeup_status.get(
            "pdf_artifact_available",
            bool(writeup_status.get("pdf_path", "") or writeup_status.get("final_pdf_path", "")),
        )
    )
    render_success = bool(render_manifest.get("success", False))
    reviewer_success = bool(reviewer_result.get("success", False))
    snapshot_artifacts = _write_patch_manifest_snapshots(
        route_paths=route_paths,
        patch_manifest_path=patch_manifest_path,
        writeup_status=writeup_status,
    )

    if not bool(patch_result.get("success", False)):
        status_reason = str(patch_result.get("reason", "") or "").strip() or "patch_round_failed"
        execution_state = "failed"
    elif not compile_success:
        status_reason = str(writeup_status.get("reason", "") or "").strip() or "patch_round_compile_failed"
        execution_state = "failed"
    elif not render_success:
        status_reason = "patch_round_render_failed"
        execution_state = "failed"
    elif not reviewer_success:
        status_reason = str(reviewer_result.get("reason", "") or "").strip() or "patch_round_reviewer_failed"
        execution_state = "failed"
    elif review_verdict == "revise" or blocking_issue_count > 0:
        status_reason = "patch_round_review_blocked"
        execution_state = "applied"
    else:
        status_reason = "patch_round_completed"
        execution_state = "applied"

    payload.update(
        {
            "execution_state": execution_state,
            "deterministic_layout_only": bool(
                patch_result.get("deterministic_layout_only", False)
                or str(patch_result.get("reason", "") or "").strip()
                == "deterministic_layout_patch_round"
            ),
            "after_hashes": after_hashes,
            "support_maps_regenerated": _support_maps_regenerated(
                before_hashes=before_hashes,
                after_hashes=after_hashes,
            ),
            "snapshot_artifacts": snapshot_artifacts,
            "appendix_patch_entries": (
                patch_result.get("appendix_patch_entries", [])
                if isinstance(patch_result.get("appendix_patch_entries", []), list)
                else []
            ),
            "appendix_patch_applied": bool(
                patch_result.get("appendix_patch_entries", [])
            ),
            "writer_status": {
                "success": bool(patch_result.get("success", False)),
                "reason": str(patch_result.get("reason", "") or "").strip(),
                "status_path": str(patch_result.get("patch_status_path", "") or "").strip(),
                "paper_output_path": str(patch_result.get("paper_output_path", "") or "").strip(),
            },
            "render_status": {
                "compile_success": compile_success,
                "compile_pipeline_success": compile_pipeline_success,
                "compile_pdf_artifact_available": compile_success,
                "render_success": render_success,
                "render_manifest_path": str(route_paths["render_manifest_path"]),
                "render_pdf_path": str(route_paths["render_pdf_path"]),
                "page_summaries_path": str(route_paths["render_page_summaries_path"]),
                "page_count": int(render_manifest.get("page_count", 0) or 0),
                "main_page_count_estimate": int(
                    render_manifest.get(
                        "main_text_page_count_estimate",
                        render_manifest.get("main_page_count_estimate", 0),
                    )
                    or 0
                ),
                "main_text_page_count_estimate": int(
                    render_manifest.get(
                        "main_text_page_count_estimate",
                        render_manifest.get("main_page_count_estimate", 0),
                    )
                    or 0
                ),
                "references_start_page_estimate": int(
                    render_manifest.get("references_start_page_estimate", 0) or 0
                ),
                "backmatter_start_page_estimate": int(
                    render_manifest.get("backmatter_start_page_estimate", 0) or 0
                ),
                "pre_appendix_page_count_estimate": int(
                    render_manifest.get("pre_appendix_page_count_estimate", 0) or 0
                ),
                "appendix_start_page_estimate": int(
                    render_manifest.get("appendix_start_page_estimate", 0) or 0
                ),
                "expected_main_page_count": int(
                    render_manifest.get("expected_main_page_count", 0) or 0
                ),
                "page_target_mismatch": bool(
                    render_manifest.get("page_target_mismatch", False)
                ),
            },
            "reviewer_status": {
                "success": reviewer_success,
                "reason": str(reviewer_result.get("reason", "") or "").strip(),
                "review_verdict": str(review_summary.get("review_verdict", "") or "").strip(),
                "issue_count": int(review_summary.get("issue_count", 0) or 0),
                "blocking_issue_count": blocking_issue_count,
                "blocking_issue_ids": _normalize_string_list(
                    review_summary.get("blocking_issue_ids", [])
                ),
                "review_verdict_path": str(
                    reviewer_result.get("review_verdict_path", "")
                    or route_paths["review_verdict_path"]
                ),
                "review_issue_packet_path": str(
                    reviewer_result.get("review_issue_packet_path", "")
                    or route_paths["review_issue_packet_path"]
                ),
            },
            "status_reason": status_reason,
        }
    )
    _write_json(patch_manifest_path, payload)
    return payload


def _appendix_disclosure_context(project_dir: Path) -> dict[str, Any]:
    final_closure = _read_json(project_dir / "final_closure.json")
    artifact_index = (
        final_closure.get("artifact_path_index", {})
        if isinstance(final_closure.get("artifact_path_index", {}), dict)
        else {}
    )
    host_run_index = (
        artifact_index.get("host_run", {})
        if isinstance(artifact_index.get("host_run", {}), dict)
        else {}
    )
    host_status_path = str(
        host_run_index.get("host_status_json", "")
        or ""
    ).strip()
    host_status_resolved_path = _resolve_project_mounted_artifact_path(
        host_status_path,
        project_dir=project_dir,
    )
    host_status = _read_json(host_status_resolved_path) if host_status_resolved_path else {}
    runtime_fingerprint_path = str(
        host_run_index.get("runtime_fingerprint_json", "")
        or (
            host_status.get("runtime_fingerprint_json", "")
            if isinstance(host_status, dict)
            else ""
        )
        or ""
    ).strip()
    runtime_fingerprint_resolved_path = _resolve_project_mounted_artifact_path(
        runtime_fingerprint_path,
        project_dir=project_dir,
    )
    runtime_fingerprint = (
        _read_json(runtime_fingerprint_resolved_path)
        if runtime_fingerprint_resolved_path
        else {}
    )
    materials_handoff = _read_json(project_dir / "experiment_materials_handoff.json")
    return {
        "final_closure": final_closure,
        "artifact_index": artifact_index,
        "runtime_fingerprint_path": runtime_fingerprint_path,
        "runtime_fingerprint": runtime_fingerprint,
        "host_status": host_status,
        "materials_handoff": materials_handoff,
    }


def _resolve_project_mounted_artifact_path(
    path_text: str,
    *,
    project_dir: Path,
) -> Path | None:
    raw = str(path_text or "").strip()
    if not raw:
        return None

    candidates: list[Path] = []
    raw_path = Path(raw)
    if raw_path.is_absolute():
        candidates.append(raw_path)
    else:
        candidates.append(project_dir / raw)

    normalized = raw.replace("\\", "/")
    mount_prefixes = ("/workspace/project/", "workspace/project/")
    for prefix in mount_prefixes:
        if normalized.startswith(prefix):
            suffix = normalized[len(prefix) :].lstrip("/")
            for base in (project_dir, *project_dir.parents, Path.cwd()):
                candidates.append(base / suffix)

    seen: set[str] = set()
    for candidate in candidates:
        try:
            resolved = candidate.resolve(strict=False)
        except Exception:
            resolved = candidate
        key = str(resolved)
        if key in seen:
            continue
        seen.add(key)
        if resolved.exists():
            return resolved
    return candidates[0] if candidates else None


def _build_appendix_disclosure_texts(project_dir: Path) -> dict[str, Any]:
    context = _appendix_disclosure_context(project_dir)
    runtime_fingerprint = context.get("runtime_fingerprint", {})
    host_status = context.get("host_status", {})
    materials_handoff = context.get("materials_handoff", {})
    executor_reported = (
        runtime_fingerprint.get("executor_reported", {})
        if isinstance(runtime_fingerprint.get("executor_reported", {}), dict)
        else {}
    )
    host_observed = (
        runtime_fingerprint.get("host_observed", {})
        if isinstance(runtime_fingerprint.get("host_observed", {}), dict)
        else {}
    )
    runtime_config = (
        executor_reported.get("runtime_config", {})
        if isinstance(executor_reported.get("runtime_config", {}), dict)
        else {}
    )
    reference_variant = (
        runtime_config.get("reference_variant", {})
        if isinstance(runtime_config.get("reference_variant", {}), dict)
        else {}
    )
    exploration_variant = (
        runtime_config.get("exploration_variant", {})
        if isinstance(runtime_config.get("exploration_variant", {}), dict)
        else {}
    )
    primary_variant = reference_variant or exploration_variant
    device = str(
        primary_variant.get("device", "")
        or exploration_variant.get("device", "")
        or reference_variant.get("device", "")
        or "unknown"
    ).strip() or "unknown"
    model_id = str(
        primary_variant.get("model_id", "")
        or exploration_variant.get("model_id", "")
        or reference_variant.get("model_id", "")
        or executor_reported.get("checkpoint_id", "")
        or "facebook/esmfold_v1"
    ).strip()
    model_dtype = str(
        primary_variant.get("model_dtype", "")
        or exploration_variant.get("model_dtype", "")
        or reference_variant.get("model_dtype", "")
    ).strip()
    top_k = (
        primary_variant.get("top_k")
        if isinstance(primary_variant.get("top_k"), (int, float))
        else exploration_variant.get("top_k")
        if isinstance(exploration_variant.get("top_k"), (int, float))
        else reference_variant.get("top_k")
    )
    train_epochs_run = (
        primary_variant.get("train_epochs_run")
        if isinstance(primary_variant.get("train_epochs_run"), (int, float))
        else exploration_variant.get("train_epochs_run")
        if isinstance(exploration_variant.get("train_epochs_run"), (int, float))
        else reference_variant.get("train_epochs_run")
    )
    window_sizes = _runtime_variant_window_summary(
        reference_variant,
        exploration_variant,
    )
    entrypoint = _short_stage_entrypoint(
        runtime_fingerprint.get("host_observed", {}).get("entrypoint", "")
        if isinstance(runtime_fingerprint.get("host_observed", {}), dict)
        else ""
    ) or _short_stage_entrypoint(executor_reported.get("entrypoint", ""))
    command_line = _short_stage_command_line(
        host_observed.get("command_line", "") or executor_reported.get("command_line", "")
    )
    model_snapshot = _runtime_model_snapshot_summary(
        primary_variant.get("model_snapshot", "")
        or exploration_variant.get("model_snapshot", "")
        or reference_variant.get("model_snapshot", "")
    )
    dataset_summary = (
        materials_handoff.get("dataset_summary", {})
        if isinstance(materials_handoff.get("dataset_summary", {}), dict)
        else {}
    )
    dataset_source = str(dataset_summary.get("source", "") or "").strip() or "local ai4s_datasets sources"
    protocol_compute_text = (
        "Verified runtime fingerprint: "
        f"entrypoint={entrypoint or 'unknown'}; "
        f"command_line={command_line or 'unknown'}; "
        f"device={device}; "
        f"model_id={model_id}; "
        f"model_dtype={model_dtype or 'unknown'}; "
        f"train_epochs_run={train_epochs_run if train_epochs_run is not None else 'unknown'}; "
        f"top_k={top_k if top_k is not None else 'unknown'}; "
        f"window_sizes={window_sizes or 'unknown'}; "
        f"gpu_mode={str(host_status.get('gpu_mode', '') or runtime_fingerprint.get('gpu_mode', '') or 'unknown').strip() or 'unknown'}."
    )
    protocol_license_text = (
        "Asset inventory and provenance summary: "
        f"datasets={dataset_source}; "
        f"model_snapshot={model_snapshot or 'unknown'}; "
        "software=repository-local route code and generated stage entrypoints; "
        "no new third-party assets were introduced by the patch round."
    )
    return {
        "runtime_fingerprint_path": context.get("runtime_fingerprint_path", ""),
        "compute_text": protocol_compute_text,
        "license_text": protocol_license_text,
        "compute_evidence": "runtime_fingerprint_json + host_run_status_json",
        "license_evidence": "experiment_materials_handoff.json + final_closure.json",
    }


def _replace_or_append_protocol_rows(
    rows: list[dict[str, Any]],
    *,
    field: str,
    value: str,
    evidence: str,
) -> bool:
    updated = False
    for row in rows:
        if not isinstance(row, dict):
            continue
        if str(row.get("field", "") or "").strip() == field:
            row["value"] = value
            row["evidence"] = evidence
            updated = True
    if not updated:
        rows.append({"field": field, "value": value, "evidence": evidence})
    return updated


def _short_stage_entrypoint(value: Any) -> str:
    normalized = str(value or "").strip().replace("\\", "/")
    if not normalized:
        return ""
    match = re.search(r"(stage\d+/generated/[^\s;]+?\.py)\b", normalized)
    if match:
        return match.group(1)
    return normalized


def _short_stage_command_line(value: Any) -> str:
    normalized = str(value or "").strip().replace("\\", "/")
    if not normalized:
        return ""
    return re.sub(
        r"(?:/workspace/project/)?results/[^/\s;]+/(stage\d+/generated/[^\s;]+?\.py)\b",
        r"\1",
        normalized,
    )


def _runtime_variant_window_summary(
    reference_variant: dict[str, Any],
    exploration_variant: dict[str, Any],
) -> str:
    def _window_values(variant: dict[str, Any]) -> list[Any]:
        values = variant.get("window_sizes", [])
        if isinstance(values, list):
            return values
        value = variant.get("window_size")
        return [value] if value not in (None, "") else []

    def _format_values(values: list[Any]) -> str:
        cleaned = [str(value).strip() for value in values if str(value).strip()]
        return "[" + ",".join(cleaned) + "]" if cleaned else ""

    reference_values = _window_values(reference_variant)
    exploration_values = _window_values(exploration_variant)
    if reference_values and exploration_values and reference_values != exploration_values:
        return (
            f"single-scale {_format_values(reference_values)}, "
            f"multiscale {_format_values(exploration_values)}"
        )
    return _format_values(reference_values or exploration_values)


def _runtime_model_snapshot_summary(value: Any) -> str:
    normalized = str(value or "").strip().replace("\\", "/").rstrip("/")
    if not normalized:
        return ""
    if "/snapshots/" in normalized:
        return normalized.rsplit("/", 1)[-1]
    return normalized


def _sync_route_owned_manifest_hashes(project_dir: Path) -> dict[str, Any]:
    resolved_project_dir = Path(project_dir).resolve()
    writeup_manifest_path = resolved_project_dir / "writeup_inputs" / "manifest.json"
    project_manifest_path = resolved_project_dir / "multimodal_project_manifest.json"
    writeup_manifest_payload = _read_json(writeup_manifest_path)
    project_manifest_payload = _read_json(project_manifest_path)
    writeup_inputs_dir = writeup_manifest_path.parent
    writeup_sync = {
        "updated": False,
        "manifest_present": bool(writeup_manifest_payload),
        "artifact_entries_present": False,
    }
    package_build_sync = {
        "updated": False,
        "manifest_present": bool(project_manifest_payload),
        "package_build_present": False,
        "core_artifacts_present": False,
    }

    if writeup_manifest_payload:
        artifact_entries_payload = (
            writeup_manifest_payload.get("artifact_entries", {})
            if isinstance(writeup_manifest_payload.get("artifact_entries", {}), dict)
            else {}
        )
        writeup_sync["artifact_entries_present"] = bool(artifact_entries_payload)
        updated_artifact_entries = dict(artifact_entries_payload)
        writeup_manifest_updated = False
        for artifact_key, artifact_path in (
            ("appendix_support_json", writeup_inputs_dir / "appendix_support.json"),
            ("appendix_brief_json", writeup_inputs_dir / "appendix_brief.json"),
            ("research_packet_json", resolved_project_dir / "research_packet.json"),
            ("provenance_map_json", resolved_project_dir / "provenance_map.json"),
        ):
            current_entry = _path_hash_entry(
                artifact_path,
                relative_to=writeup_inputs_dir,
            )
            if updated_artifact_entries.get(artifact_key) != current_entry:
                updated_artifact_entries[artifact_key] = current_entry
                writeup_manifest_updated = True
        updated_writeup_manifest = dict(writeup_manifest_payload)
        updated_writeup_manifest["artifact_entries"] = updated_artifact_entries
        source_manifest_sha256 = _writeup_manifest_source_sha(updated_writeup_manifest)
        if (
            str(updated_writeup_manifest.get("source_manifest_sha256", "") or "").strip()
            != source_manifest_sha256
        ):
            updated_writeup_manifest["source_manifest_sha256"] = source_manifest_sha256
            writeup_manifest_updated = True
        if writeup_manifest_updated:
            _write_json(writeup_manifest_path, updated_writeup_manifest)
            writeup_manifest_payload = updated_writeup_manifest
        writeup_sync["updated"] = writeup_manifest_updated

    package_build_payload = (
        project_manifest_payload.get("package_build", {})
        if isinstance(project_manifest_payload.get("package_build", {}), dict)
        else {}
    )
    package_build_sync["package_build_present"] = bool(package_build_payload)
    core_artifacts_payload = (
        package_build_payload.get("core_artifacts", {})
        if isinstance(package_build_payload.get("core_artifacts", {}), dict)
        else {}
    )
    package_build_sync["core_artifacts_present"] = bool(core_artifacts_payload)
    if project_manifest_payload and package_build_payload and core_artifacts_payload:
        updated_core_artifacts = dict(core_artifacts_payload)
        package_build_updated = False
        for artifact_key, artifact_path in (
            ("research_packet_json", resolved_project_dir / "research_packet.json"),
            ("writeup_inputs_manifest_json", writeup_manifest_path),
        ):
            current_entry = _path_hash_entry(
                artifact_path,
                relative_to=resolved_project_dir,
            )
            if updated_core_artifacts.get(artifact_key) != current_entry:
                updated_core_artifacts[artifact_key] = current_entry
                package_build_updated = True
        if package_build_updated:
            package_build_payload["core_artifacts"] = updated_core_artifacts
            project_manifest_payload["package_build"] = package_build_payload
            _write_json(project_manifest_path, project_manifest_payload)
        package_build_sync["updated"] = package_build_updated

    return {
        "writeup_inputs_manifest_sync": writeup_sync,
        "package_build_sync": package_build_sync,
    }


def _apply_appendix_patch_entries(
    *,
    project_dir: Path,
    route_paths: dict[str, Path],
    patch_manifest_path: Path,
    reviewer_result: dict[str, Any],
) -> list[dict[str, Any]]:
    issue_packet = _read_json(
        Path(str(reviewer_result.get("review_issue_packet_path", "") or "").strip())
    )
    issue_rows = (
        issue_packet.get("issues", [])
        if isinstance(issue_packet.get("issues", []), list)
        else []
    )
    trigger_issue_ids = _normalize_string_list(
        issue_packet.get("blocking_issue_ids", [])
    )
    appendix_related = []
    for issue in issue_rows:
        if not isinstance(issue, dict):
            continue
        issue_id = str(issue.get("issue_id", "") or "").strip()
        if trigger_issue_ids and issue_id not in trigger_issue_ids:
            continue
        category = str(issue.get("category", "") or "").strip().lower()
        title = str(issue.get("title", "") or "").strip().lower()
        detail = str(issue.get("detail", "") or "").strip().lower()
        if category == "appendix_organization" or "disclosure" in title or "disclosure" in detail:
            appendix_related.append(issue)
    if not appendix_related:
        return []

    appendix_support_path = project_dir / "writeup_inputs" / "appendix_support.json"
    appendix_brief_path = project_dir / "writeup_inputs" / "appendix_brief.json"
    research_packet_path = project_dir / "research_packet.json"
    appendix_support = _read_json(appendix_support_path)
    research_packet = _read_json(research_packet_path)
    shared_context = _read_json(project_dir / "writeup_inputs" / "shared_context.json")
    appendix_support.pop("compute_disclosure_rows", None)
    appendix_support.pop("license_disclosure_rows", None)
    appendix_support.pop(LEGACY_COMPUTE_DISCLOSURE_ROWS_KEY, None)
    appendix_support.pop(LEGACY_LICENSE_DISCLOSURE_ROWS_KEY, None)

    disclosure_texts = _build_appendix_disclosure_texts(project_dir)
    compute_rows = [
        {
            "field": "compute",
            "value": disclosure_texts["compute_text"],
            "evidence": disclosure_texts["compute_evidence"],
        }
    ]
    license_rows = [
        {
            "field": "licenses",
            "value": disclosure_texts["license_text"],
            "evidence": disclosure_texts["license_evidence"],
        }
    ]

    appendix_support[COMPUTE_DISCLOSURE_ROWS_KEY] = compute_rows
    appendix_support[LICENSE_DISCLOSURE_ROWS_KEY] = license_rows
    appendix_support["protocol_rows"] = (
        appendix_support.get("protocol_rows", [])
        if isinstance(appendix_support.get("protocol_rows", []), list)
        else []
    )
    _replace_or_append_protocol_rows(
        appendix_support["protocol_rows"],
        field="compute",
        value=disclosure_texts["compute_text"],
        evidence=disclosure_texts["compute_evidence"],
    )
    _replace_or_append_protocol_rows(
        appendix_support["protocol_rows"],
        field="licenses",
        value=disclosure_texts["license_text"],
        evidence=disclosure_texts["license_evidence"],
    )
    _write_json(appendix_support_path, appendix_support)

    appendix_brief = _build_appendix_brief_payload(
        appendix_support=appendix_support,
        shared_context=shared_context,
    )
    _write_json(appendix_brief_path, appendix_brief)

    if isinstance(research_packet, dict):
        appendix_repro_summary = (
            research_packet.get("appendix_repro_summary", {})
            if isinstance(research_packet.get("appendix_repro_summary", {}), dict)
            else {}
        )
        protocol_rows = (
            appendix_repro_summary.get("protocol_rows", [])
            if isinstance(appendix_repro_summary.get("protocol_rows", []), list)
            else []
        )
        _replace_or_append_protocol_rows(
            protocol_rows,
            field="compute",
            value=disclosure_texts["compute_text"],
            evidence=disclosure_texts["compute_evidence"],
        )
        _replace_or_append_protocol_rows(
            protocol_rows,
            field="licenses",
            value=disclosure_texts["license_text"],
            evidence=disclosure_texts["license_evidence"],
        )
        appendix_repro_summary["protocol_rows"] = protocol_rows
        research_packet["appendix_repro_summary"] = appendix_repro_summary
        _write_json(research_packet_path, research_packet)

    _sync_route_owned_manifest_hashes(project_dir)

    appendix_patch_entries = [
        {
            "entry_id": "appendix_compute_disclosure",
            "target_path": str(appendix_support_path),
            "field": COMPUТE_DISCLOSURE_ROWS_KEY if "COMPUТE_DISCLOSURE_ROWS_KEY" in globals() else COMPUTE_DISCLOSURE_ROWS_KEY,
            "status": "applied",
            "summary": disclosure_texts["compute_text"],
            "evidence": disclosure_texts["compute_evidence"],
        },
        {
            "entry_id": "appendix_license_disclosure",
            "target_path": str(appendix_support_path),
            "field": LICENSE_DISCLOSURE_ROWS_KEY,
            "status": "applied",
            "summary": disclosure_texts["license_text"],
            "evidence": disclosure_texts["license_evidence"],
        },
        {
            "entry_id": "appendix_protocol_compute",
            "target_path": str(research_packet_path),
            "field": "appendix_repro_summary.protocol_rows.compute",
            "status": "applied",
            "summary": disclosure_texts["compute_text"],
            "evidence": disclosure_texts["compute_evidence"],
        },
        {
            "entry_id": "appendix_protocol_license",
            "target_path": str(research_packet_path),
            "field": "appendix_repro_summary.protocol_rows.licenses",
            "status": "applied",
            "summary": disclosure_texts["license_text"],
            "evidence": disclosure_texts["license_evidence"],
        },
    ]
    return appendix_patch_entries


def _apply_appendix_patch_entries_v2(
    *,
    project_dir: Path,
    reviewer_result: dict[str, Any],
) -> list[dict[str, Any]]:
    issue_packet = _read_json(
        Path(str(reviewer_result.get("review_issue_packet_path", "") or "").strip())
    )
    issue_rows = (
        issue_packet.get("issues", [])
        if isinstance(issue_packet.get("issues", []), list)
        else []
    )
    trigger_issue_ids = _normalize_string_list(issue_packet.get("blocking_issue_ids", []))
    appendix_related = []
    for issue in issue_rows:
        if not isinstance(issue, dict):
            continue
        issue_id = str(issue.get("issue_id", "") or "").strip()
        if trigger_issue_ids and issue_id not in trigger_issue_ids:
            continue
        category = str(issue.get("category", "") or "").strip().lower()
        section_id = str(issue.get("section_id", "") or "").strip().lower()
        title = str(issue.get("title", "") or "").strip().lower()
        detail = str(issue.get("detail", "") or "").strip().lower()
        if (
            section_id == "appendix"
            or category in {"appendix_organization", "figure_text_mismatch", "layout", "schema_sync"}
            or "appendix" in title
            or "appendix" in detail
            or "disclosure" in title
            or "disclosure" in detail
        ):
            appendix_related.append(issue)
    if not appendix_related:
        return []

    appendix_support_path = project_dir / "writeup_inputs" / "appendix_support.json"
    appendix_brief_path = project_dir / "writeup_inputs" / "appendix_brief.json"
    research_packet_path = project_dir / "research_packet.json"
    appendix_support = _read_json(appendix_support_path)
    research_packet = _read_json(research_packet_path)
    shared_context = _read_json(project_dir / "writeup_inputs" / "shared_context.json")
    disclosure_texts = _build_appendix_disclosure_texts(project_dir)

    compute_rows = [
        {
            "field": "compute",
            "value": disclosure_texts["compute_text"],
            "evidence": disclosure_texts["compute_evidence"],
        }
    ]
    license_rows = [
        {
            "field": "licenses",
            "value": disclosure_texts["license_text"],
            "evidence": disclosure_texts["license_evidence"],
        }
    ]

    appendix_support[COMPUTE_DISCLOSURE_ROWS_KEY] = compute_rows
    appendix_support[LICENSE_DISCLOSURE_ROWS_KEY] = license_rows
    appendix_support["protocol_rows"] = (
        appendix_support.get("protocol_rows", [])
        if isinstance(appendix_support.get("protocol_rows", []), list)
        else []
    )
    _replace_or_append_protocol_rows(
        appendix_support["protocol_rows"],
        field="compute",
        value=disclosure_texts["compute_text"],
        evidence=disclosure_texts["compute_evidence"],
    )
    _replace_or_append_protocol_rows(
        appendix_support["protocol_rows"],
        field="licenses",
        value=disclosure_texts["license_text"],
        evidence=disclosure_texts["license_evidence"],
    )
    if any(
        str(issue.get("category", "") or "").strip().lower() in {"figure_text_mismatch", "layout", "appendix_organization", "schema_sync"}
        or str(issue.get("section_id", "") or "").strip().lower() == "appendix"
        for issue in appendix_related
        if isinstance(issue, dict)
    ):
        appendix_support["review_report"] = (
            "Appendix traceability and disclosure support were refreshed from reviewer feedback; "
            "placeholder disclosure rows were replaced and appendix-facing references were aligned to the current rendered appendix."
        )
        _replace_or_append_protocol_rows(
            appendix_support["protocol_rows"],
            field="appendix_traceability",
            value="Appendix-facing references and disclosure support were refreshed from reviewer feedback.",
            evidence="review_issue_packet.json",
        )
    _write_json(appendix_support_path, appendix_support)

    appendix_brief = _build_appendix_brief_payload(
        appendix_support=appendix_support,
        shared_context=shared_context,
    )
    _write_json(appendix_brief_path, appendix_brief)

    if isinstance(research_packet, dict):
        appendix_repro_summary = (
            research_packet.get("appendix_repro_summary", {})
            if isinstance(research_packet.get("appendix_repro_summary", {}), dict)
            else {}
        )
        protocol_rows = (
            appendix_repro_summary.get("protocol_rows", [])
            if isinstance(appendix_repro_summary.get("protocol_rows", []), list)
            else []
        )
        _replace_or_append_protocol_rows(
            protocol_rows,
            field="compute",
            value=disclosure_texts["compute_text"],
            evidence=disclosure_texts["compute_evidence"],
        )
        _replace_or_append_protocol_rows(
            protocol_rows,
            field="licenses",
            value=disclosure_texts["license_text"],
            evidence=disclosure_texts["license_evidence"],
        )
        if appendix_support.get("review_report"):
            _replace_or_append_protocol_rows(
                protocol_rows,
                field="appendix_traceability",
                value=str(appendix_support.get("review_report", "") or "").strip(),
                evidence="review_issue_packet.json",
            )
        appendix_repro_summary["protocol_rows"] = protocol_rows
        research_packet["appendix_repro_summary"] = appendix_repro_summary
        _write_json(research_packet_path, research_packet)

    _sync_route_owned_manifest_hashes(project_dir)

    plot_refresh = _refresh_route_owned_plot_artifacts(
        project_dir=project_dir,
        disclosure_texts=disclosure_texts,
    )
    refresh_status = "applied" if _plot_refresh_success(plot_refresh) else "failed"

    return [
        {
            "entry_id": "appendix_compute_disclosure",
            "target_path": str(appendix_support_path),
            "field": COMPUTE_DISCLOSURE_ROWS_KEY,
            "status": "applied",
            "summary": disclosure_texts["compute_text"],
            "evidence": disclosure_texts["compute_evidence"],
        },
        {
            "entry_id": "appendix_license_disclosure",
            "target_path": str(appendix_support_path),
            "field": LICENSE_DISCLOSURE_ROWS_KEY,
            "status": "applied",
            "summary": disclosure_texts["license_text"],
            "evidence": disclosure_texts["license_evidence"],
        },
        {
            "entry_id": "appendix_plot_refresh",
            "target_path": str(project_dir / "paper_figure_data.json"),
            "field": "route_owned_plot_refresh",
            "status": refresh_status,
            "summary": str(plot_refresh.get("reason", "") or "").strip(),
            "evidence": str(plot_refresh.get("aggregator_output", "") or "").strip(),
        },
        {
            "entry_id": "appendix_protocol_compute",
            "target_path": str(research_packet_path),
            "field": "appendix_repro_summary.protocol_rows.compute",
            "status": "applied",
            "summary": disclosure_texts["compute_text"],
            "evidence": disclosure_texts["compute_evidence"],
        },
        {
            "entry_id": "appendix_protocol_license",
            "target_path": str(research_packet_path),
            "field": "appendix_repro_summary.protocol_rows.licenses",
            "status": "applied",
            "summary": disclosure_texts["license_text"],
            "evidence": disclosure_texts["license_evidence"],
        },
    ]


def _execute_single_patch_round(
    *,
    project_dir: Path,
    route_paths: dict[str, Path],
    route_status_summary: dict[str, Any],
    reviewer_result: dict[str, Any],
    content_review_exhausted_before_patch: bool,
) -> dict[str, Any]:
    patch_manifest = _append_pending_patch_manifest(
        project_dir=project_dir,
        route_paths=route_paths,
        route_status_summary=route_status_summary,
        reviewer_result=reviewer_result,
    )
    if not patch_manifest:
        return {"attempted": False}

    patch_manifest_path = Path(
        str(patch_manifest.get("patch_manifest_path", "") or "")
    ).resolve()
    patch_snapshot_dir = _patch_snapshot_dir(patch_manifest_path)
    review_issue_packet_path = Path(
        str(reviewer_result.get("review_issue_packet_path", "") or "").strip()
    ).resolve()
    raw_issue_packet = (
        _read_json(review_issue_packet_path)
        if str(review_issue_packet_path).strip() and review_issue_packet_path.exists()
        else {}
    )
    layout_patch_state = _persist_layout_patch_state(
        project_dir=project_dir,
        route_paths=route_paths,
        reviewer_result=reviewer_result,
    )
    issue_packet = _canonicalize_review_issue_packet_for_route(
        raw_issue_packet,
        layout_state=layout_patch_state,
    )
    deterministic_layout_only = _is_layout_only_patch_round(
        patch_manifest=patch_manifest,
        issue_packet=issue_packet,
    )
    if deterministic_layout_only:
        patch_result = {
            "route_mode": "codex_skills",
            "route_script_path": "",
            "patch_manifest_path": str(patch_manifest_path),
            "patch_status_path": "",
            "patch_round_index": int(patch_manifest.get("patch_round_index", 0) or 0),
            "paper_output_path": str(route_paths["enhanced_paper_path"]),
            "success": True,
            "reason": "deterministic_layout_patch_round",
            "stdout_tail": "",
            "stderr_tail": "",
            "parsed_output": {},
            "deterministic_layout_only": True,
        }
    else:
        patch_result = _invoke_codex_patch_round(
            project_dir,
            paths=route_paths,
            patch_manifest_path=patch_manifest_path,
        )
    patch_writeup_status = {
        "enabled": True,
        "success": False,
        "pdf_path": "",
        "final_pdf_path": "",
        "status_path": "",
        "reason": str(
            patch_result.get("reason", "") or "patch_round_not_compiled"
        ).strip(),
    }
    patch_render_manifest = {
        "success": False,
        "render_pdf_path": "",
        "render_latex_dir": "",
        "page_images_dir": "",
        "page_summaries_path": "",
    }
    patch_reviewer_result = {
        "success": False,
        "review_verdict_path": "",
        "review_issue_packet_path": "",
        "reviewer_status_path": str(route_paths["reviewer_status_path"]),
        "reason": "",
    }
    refreshed_content_review = {
        "reviewer_result": {},
        "review_summary": {},
        "blocked": False,
        "exhausted": False,
        "reason": "",
    }
    appendix_patch_entries: list[dict[str, Any]] = []
    patch_compile_pipeline_success = False
    patch_compile_pdf_artifact_available = False

    patched_paper_path = Path(str(patch_result.get("paper_output_path", "") or "")).resolve()
    should_sync_active_paper = bool(
        patched_paper_path.exists()
        and (
            deterministic_layout_only
            or bool(patch_result.get("success", False))
        )
    )
    if should_sync_active_paper and _sync_active_paper_from_enhanced(project_dir, patched_paper_path):
        render_source_markdown_path = str(project_dir / "paper.md")
        render_source_markdown_origin = _render_source_markdown_origin(
            selected_paper_output_path=str(
                patch_result.get("paper_output_path", "") or ""
            ).strip(),
            render_source_markdown_path=render_source_markdown_path,
        )
        appendix_patch_entries = _apply_appendix_patch_entries_v2(
            project_dir=project_dir,
            reviewer_result=reviewer_result,
        )
        patch_result["appendix_patch_entries"] = appendix_patch_entries
        refreshed_content_review = _refresh_content_review_after_patch_round(
            project_dir=project_dir,
            route_paths=route_paths,
            was_exhausted=content_review_exhausted_before_patch,
        )
        patch_writeup_status = _run_route_compile_with_review_issue_packet(
            project_dir=project_dir,
            review_issue_packet_path=review_issue_packet_path,
            effective_issue_packet_override=issue_packet,
            layout_patch_state_override=layout_patch_state,
            compile_snapshot_dir=patch_snapshot_dir,
        )
        patch_writeup_status = _annotate_writeup_status_for_codex_route(
            writeup_status=patch_writeup_status,
            selected_paper_output_path=str(
                patch_result.get("paper_output_path", "") or ""
            ).strip(),
            render_source_markdown_path=render_source_markdown_path,
        )
        patch_compile_pipeline_success = bool(patch_writeup_status.get("success", False))
        patch_compile_pdf_artifact_available = bool(
            patch_writeup_status.get(
                "pdf_artifact_available",
                bool(
                    patch_writeup_status.get("pdf_path", "")
                    or patch_writeup_status.get("final_pdf_path", "")
                ),
            )
        )
        if bool(patch_compile_pdf_artifact_available):
            patch_render_manifest = _capture_route_render_artifacts(
                project_dir=project_dir,
                paths=route_paths,
                writeup_status=patch_writeup_status,
                compile_fallback_to_native=False,
                selected_paper_output_path=str(
                    patch_result.get("paper_output_path", "") or ""
                ).strip(),
                render_source_markdown_path=render_source_markdown_path,
                render_source_markdown_origin=render_source_markdown_origin,
                compile_fallback={},
            )
            if bool(patch_render_manifest.get("success", False)):
                patch_reviewer_result = _invoke_codex_reviewer_with_retry(
                    project_dir,
                    paths=route_paths,
                )

    _finalize_patch_manifest(
        project_dir=project_dir,
        route_paths=route_paths,
        patch_manifest_path=patch_manifest_path,
        patch_result=patch_result,
        writeup_status=patch_writeup_status,
        render_manifest=patch_render_manifest,
        reviewer_result=patch_reviewer_result,
    )
    return {
        "attempted": True,
        "patch_manifest_path": str(patch_manifest_path),
        "patch_result": patch_result,
        "appendix_patch_entries": appendix_patch_entries,
        "writeup_status": patch_writeup_status,
        "compile_success": bool(patch_compile_pdf_artifact_available),
        "compile_pipeline_success": bool(patch_compile_pipeline_success),
        "compile_pdf_artifact_available": bool(patch_compile_pdf_artifact_available),
        "render_manifest": patch_render_manifest,
        "reviewer_result": patch_reviewer_result,
        "content_reviewer_result": (
            refreshed_content_review.get("reviewer_result", {})
            if isinstance(refreshed_content_review.get("reviewer_result", {}), dict)
            else {}
        ),
        "content_review_summary": (
            refreshed_content_review.get("review_summary", {})
            if isinstance(refreshed_content_review.get("review_summary", {}), dict)
            else {}
        ),
        "content_review_blocked": bool(refreshed_content_review.get("blocked", False)),
        "content_review_exhausted": bool(refreshed_content_review.get("exhausted", False)),
        "content_review_reason": str(refreshed_content_review.get("reason", "") or "").strip(),
    }


def _render_manifest_has_page_budget_observation(render_manifest: dict[str, Any]) -> bool:
    if not isinstance(render_manifest, dict):
        return False
    expected_main_page_count = int(
        render_manifest.get("expected_main_page_count", 0) or 0
    )
    main_page_count_estimate = int(
        render_manifest.get(
            "main_text_page_count_estimate",
            render_manifest.get("main_page_count_estimate", 0),
        )
        or 0
    )
    return bool(
        render_manifest.get("page_target_mismatch", False)
        or (expected_main_page_count > 0 and main_page_count_estimate > 0)
    )


def _preserve_render_page_budget_observation(
    previous_manifest: dict[str, Any],
    candidate_manifest: dict[str, Any],
) -> dict[str, Any]:
    candidate = dict(candidate_manifest or {})
    previous = dict(previous_manifest or {})
    if (
        not candidate
        or bool(candidate.get("success", False))
        or _render_manifest_has_page_budget_observation(candidate)
        or not _render_manifest_has_page_budget_observation(previous)
    ):
        return candidate

    merged = dict(candidate)
    for key in (
        "expected_main_page_count",
        "main_page_policy",
        "main_page_count_estimate",
        "main_text_page_count_estimate",
        "pre_appendix_page_count_estimate",
        "references_start_page_estimate",
        "backmatter_start_page_estimate",
        "main_page_count_matches_target",
        "page_target_mismatch",
    ):
        if key in previous:
            merged[key] = previous.get(key)
    return merged


def _route_status_summary(
    *,
    route_result: dict[str, Any],
    compile_success: bool,
    compile_pipeline_success: bool = False,
    compile_pdf_artifact_available: bool = False,
    compile_fallback_to_native: bool,
    render_manifest: dict[str, Any],
    reviewer_result: dict[str, Any],
    selected_paper_output_path: str = "",
    render_source_markdown_path: str = "",
    render_source_markdown_origin: str = "",
    render_source_markdown_sha256: str = "",
    compile_fallback: dict[str, Any] | None = None,
    content_review_exhausted: bool = False,
) -> dict[str, Any]:
    review_summary = _review_artifact_summary(reviewer_result=reviewer_result)
    render_success = bool(render_manifest.get("success", False))
    reviewer_success = bool(reviewer_result.get("success", False))
    review_verdict = str(review_summary.get("review_verdict", "") or "").strip().lower()
    review_artifacts_present = bool(
        review_summary.get("review_verdict_exists", False)
        and review_summary.get("review_issue_packet_exists", False)
    )
    blocking_issue_count = int(review_summary.get("blocking_issue_count", 0) or 0)
    expected_main_page_count = int(
        render_manifest.get("expected_main_page_count", 0) or 0
    )
    main_page_policy = str(render_manifest.get("main_page_policy", "") or "").strip().lower()
    main_page_count_estimate = int(
        render_manifest.get(
            "main_text_page_count_estimate",
            render_manifest.get("main_page_count_estimate", 0),
        )
        or 0
    )
    manifest_page_target_mismatch = bool(render_manifest.get("page_target_mismatch", False))
    if main_page_policy == "upper_bound":
        page_target_mismatch = bool(
            expected_main_page_count > 0
            and main_page_count_estimate > expected_main_page_count
        )
    elif main_page_policy == "exact":
        page_target_mismatch = bool(
            expected_main_page_count > 0
            and main_page_count_estimate != expected_main_page_count
        )
    else:
        page_target_mismatch = manifest_page_target_mismatch
    page_target_mismatch = bool(page_target_mismatch or manifest_page_target_mismatch)
    publish_blocked_by_review = bool(
        review_verdict == "revise" or blocking_issue_count > 0 or not review_artifacts_present
    )
    publish_blocked_by_page_budget = bool(page_target_mismatch)

    if not bool(route_result.get("success", False)):
        selected_route_result = "failed"
    elif not render_success or not reviewer_success:
        selected_route_result = "failed"
    elif review_verdict == "revise" or blocking_issue_count > 0 or page_target_mismatch:
        selected_route_result = "review_blocked"
    elif not review_artifacts_present:
        selected_route_result = "failed"
    else:
        selected_route_result = "succeeded"

    used_native_fallback = bool(compile_fallback_to_native)
    fallback_route = "native" if used_native_fallback else ""
    if used_native_fallback:
        fallback_result = "succeeded" if compile_success else "failed"
    else:
        fallback_result = "not_attempted"

    if used_native_fallback and compile_success and reviewer_success:
        final_artifact_origin = "native_after_codex_failure"
    elif selected_route_result == "succeeded" and compile_success and render_success and reviewer_success:
        final_artifact_origin = "codex_skills"
    else:
        final_artifact_origin = ""

    published = bool(
        final_artifact_origin
        and compile_success
        and render_success
        and reviewer_success
        and review_verdict != "revise"
        and blocking_issue_count <= 0
        and review_artifacts_present
        and not page_target_mismatch
    )
    published_with_content_review_exhausted = bool(
        published and content_review_exhausted
    )

    return {
        "selected_route_result": selected_route_result,
        "fallback_route": fallback_route,
        "fallback_result": fallback_result,
        "final_artifact_origin": final_artifact_origin,
        "published": published,
        "published_with_content_review_exhausted": published_with_content_review_exhausted,
        "review_verdict": review_verdict,
        "review_summary": review_summary,
        "selected_paper_output_path": str(selected_paper_output_path or "").strip(),
        "render_source_markdown_path": str(render_source_markdown_path or "").strip(),
        "render_source_markdown_origin": str(
            render_source_markdown_origin or ""
        ).strip(),
        "render_source_markdown_sha256": str(
            render_source_markdown_sha256 or ""
        ).strip(),
        "compile_fallback": compile_fallback if isinstance(compile_fallback, dict) else {},
        "compile_pipeline_success": bool(compile_pipeline_success),
        "compile_pdf_artifact_available": bool(compile_pdf_artifact_available),
        "expected_main_page_count": expected_main_page_count,
        "main_page_policy": main_page_policy,
        "main_page_count_estimate": main_page_count_estimate,
        "main_text_page_count_estimate": main_page_count_estimate,
        "references_start_page_estimate": int(
            render_manifest.get("references_start_page_estimate", 0) or 0
        ),
        "backmatter_start_page_estimate": int(
            render_manifest.get("backmatter_start_page_estimate", 0) or 0
        ),
        "pre_appendix_page_count_estimate": int(
            render_manifest.get("pre_appendix_page_count_estimate", 0) or 0
        ),
        "page_target_mismatch": page_target_mismatch,
        "publish_blocked_by_review": publish_blocked_by_review,
        "publish_blocked_by_page_budget": publish_blocked_by_page_budget,
    }


def _build_gate_results(
    *,
    route_paths: dict[str, Path],
    compile_success: bool,
    render_manifest: dict[str, Any],
    reviewer_result: dict[str, Any],
    route_status_summary: dict[str, Any],
) -> dict[str, Any]:
    render_pdf_exists = route_paths["render_pdf_path"].exists()
    render_latex_exists = route_paths["render_latex_dir"].exists()
    page_summaries_path = route_paths["render_page_summaries_path"]
    page_summaries_payload = _read_json(page_summaries_path) if page_summaries_path.exists() else {}
    page_images_generated = int(page_summaries_payload.get("page_image_count", 0) or 0) > 0
    page_summaries_generated = int(page_summaries_payload.get("page_summary_count", 0) or 0) > 0
    review_summary = (
        route_status_summary.get("review_summary", {})
        if isinstance(route_status_summary.get("review_summary", {}), dict)
        else {}
    )
    expected_main_page_count = int(
        route_status_summary.get("expected_main_page_count", 0) or 0
    )
    main_page_policy = str(
        route_status_summary.get("main_page_policy", "") or ""
    ).strip().lower()
    main_page_count_estimate = int(
        route_status_summary.get(
            "main_text_page_count_estimate",
            route_status_summary.get("main_page_count_estimate", 0),
        )
        or 0
    )
    if main_page_policy == "upper_bound":
        main_page_count_matches_target = not (
            expected_main_page_count > 0
            and main_page_count_estimate > expected_main_page_count
        )
    else:
        main_page_count_matches_target = not (
            main_page_policy == "exact"
            and expected_main_page_count > 0
            and main_page_count_estimate != expected_main_page_count
        )
    render_gate_pass = bool(
        compile_success
        and bool(render_manifest.get("success", False))
        and render_pdf_exists
        and render_latex_exists
        and page_images_generated
        and page_summaries_generated
        and main_page_count_matches_target
    )
    reviewer_status_exists = route_paths["reviewer_status_path"].exists()
    review_gate_pass = bool(
        reviewer_status_exists
        and bool(reviewer_result.get("success", False))
        and not int(review_summary.get("blocking_issue_count", 0) or 0)
        and str(route_status_summary.get("review_verdict", "") or "").strip().lower() != "revise"
        and main_page_count_matches_target
    )

    publish_gate_pass = bool(
        route_status_summary.get("published", False)
        and render_gate_pass
        and review_gate_pass
    )
    if publish_gate_pass:
        publish_gate_status = "pass"
    elif render_gate_pass and reviewer_status_exists:
        publish_gate_status = "fail"
    else:
        publish_gate_status = "pending"

    return {
        "render_gate": {
            "status": "pass" if render_gate_pass else "fail",
            "checks": {
                "compile_success": bool(compile_success),
                "render_manifest_success": bool(render_manifest.get("success", False)),
                "render_pdf_exists": render_pdf_exists,
                "render_latex_exists": render_latex_exists,
                "page_images_generated": page_images_generated,
                "page_summaries_generated": page_summaries_generated,
                "expected_main_page_count": expected_main_page_count,
                "main_page_policy": main_page_policy,
                "main_page_count_estimate": main_page_count_estimate,
                "main_page_count_matches_target": main_page_count_matches_target,
            },
        },
        "review_gate": {
            "status": "pass" if review_gate_pass else "fail",
            "checks": {
                "reviewer_status_exists": reviewer_status_exists,
                "reviewer_success": bool(reviewer_result.get("success", False)),
                "reviewer_output_status": str(
                    review_summary.get("reviewer_output_status", "") or ""
                ).strip(),
                "review_verdict": str(route_status_summary.get("review_verdict", "") or "").strip(),
                "blocking_issue_count": int(review_summary.get("blocking_issue_count", 0) or 0),
                "review_verdict_exists": bool(review_summary.get("review_verdict_exists", False)),
                "review_issue_packet_exists": bool(review_summary.get("review_issue_packet_exists", False)),
                "expected_main_page_count": expected_main_page_count,
                "main_page_policy": main_page_policy,
                "main_page_count_estimate": main_page_count_estimate,
                "main_page_count_matches_target": main_page_count_matches_target,
            },
        },
        "publish_gate": {
            "status": publish_gate_status,
            "checks": {
                "published": bool(route_status_summary.get("published", False)),
                "selected_route_result": str(route_status_summary.get("selected_route_result", "") or "").strip(),
                "fallback_route": str(route_status_summary.get("fallback_route", "") or "").strip(),
                "fallback_result": str(route_status_summary.get("fallback_result", "") or "").strip(),
                "final_artifact_origin": str(route_status_summary.get("final_artifact_origin", "") or "").strip(),
                "selected_paper_output_path": str(
                    route_status_summary.get("selected_paper_output_path", "") or ""
                ).strip(),
                "render_source_markdown_path": str(
                    route_status_summary.get("render_source_markdown_path", "") or ""
                ).strip(),
                "render_source_markdown_origin": str(
                    route_status_summary.get("render_source_markdown_origin", "") or ""
                ).strip(),
                "render_source_markdown_sha256": str(
                    route_status_summary.get("render_source_markdown_sha256", "") or ""
                ).strip(),
                "published_with_content_review_exhausted": bool(
                    route_status_summary.get(
                        "published_with_content_review_exhausted",
                        False,
                    )
                ),
                "compile_fallback_used": bool(
                    route_status_summary.get("compile_fallback", {})
                ),
                "compile_fallback_initial_reason": str(
                    (
                        route_status_summary.get("compile_fallback", {})
                        if isinstance(route_status_summary.get("compile_fallback", {}), dict)
                        else {}
                    ).get("initial_reason", "")
                    or ""
                ).strip(),
                "expected_main_page_count": expected_main_page_count,
                "main_page_policy": main_page_policy,
                "main_page_count_estimate": main_page_count_estimate,
                "main_page_count_matches_target": main_page_count_matches_target,
            },
        },
    }


def _build_route_audit(
    *,
    route_paths: dict[str, Path],
    route_result: dict[str, Any],
    content_reviewer_result: dict[str, Any],
    content_review_summary: dict[str, Any],
    content_review_blocked: bool,
    content_review_exhausted: bool,
    content_review_reason: str,
    content_review_patch_round_count: int,
    compile_success: bool,
    compile_fallback_to_native: bool,
    render_manifest: dict[str, Any],
    reviewer_result: dict[str, Any],
    route_status_summary: dict[str, Any],
    gate_results: dict[str, Any],
) -> dict[str, Any]:
    render_manifest_path = route_paths["render_manifest_path"]
    render_pdf_path = route_paths["render_pdf_path"]
    review_summary = (
        route_status_summary.get("review_summary", {})
        if isinstance(route_status_summary.get("review_summary", {}), dict)
        else {}
    )
    compile_fallback = (
        route_status_summary.get("compile_fallback", {})
        if isinstance(route_status_summary.get("compile_fallback", {}), dict)
        else {}
    )
    if bool(route_status_summary.get("published", False)):
        if str(route_status_summary.get("final_artifact_origin", "") or "").strip() == "native_after_codex_failure":
            final_decision = "publish_native_fallback"
        else:
            final_decision = "publish_selected_route"
    elif str(route_status_summary.get("selected_route_result", "") or "").strip() == "review_blocked":
        final_decision = "withhold_publish_review_blocked"
    elif str(route_status_summary.get("selected_route_result", "") or "").strip() == "failed":
        final_decision = "fail_closed"
    else:
        final_decision = "fail_closed"

    return {
        "schema_version": ROUTE_AUDIT_SCHEMA_VERSION,
        "route_name": "codex_skills",
        "selected_route": "codex_skills",
        "debug_mode_enabled": bool(PaperConfig.MULTIMODAL_CODEX_DEBUG_MODE),
        "route_status_path": str(route_paths["route_status_path"]),
        "content_review": {
            "success": bool(content_reviewer_result.get("success", False)),
            "blocked": bool(content_review_blocked),
            "exhausted": bool(content_review_exhausted),
            "reason": str(content_review_reason or "").strip(),
            "patch_round_count": int(content_review_patch_round_count or 0),
            "bundle_path": str(route_paths["content_review_bundle_path"]),
            "output_status": str(
                content_review_summary.get("reviewer_output_status", "") or ""
            ).strip(),
            "review_verdict": str(
                content_review_summary.get("review_verdict", "") or ""
            ).strip(),
            "issue_count": int(content_review_summary.get("issue_count", 0) or 0),
            "blocking_issue_count": int(
                content_review_summary.get("blocking_issue_count", 0) or 0
            ),
            "blocking_issue_ids": _normalize_string_list(
                content_review_summary.get("blocking_issue_ids", [])
            ),
            "review_verdict_path": str(route_paths["content_review_verdict_path"]),
            "review_issue_packet_path": str(
                route_paths["content_review_issue_packet_path"]
            ),
        },
        "pdf_review": {
            "success": bool(reviewer_result.get("success", False)),
            "reason": str(reviewer_result.get("reason", "") or "").strip(),
            "bundle_path": str(route_paths["pdf_review_bundle_path"]),
            "status_path": str(route_paths["reviewer_status_path"]),
            "output_status": str(
                review_summary.get("reviewer_output_status", "") or ""
            ).strip(),
            "review_verdict": str(
                route_status_summary.get("review_verdict", "") or ""
            ).strip(),
            "issue_count": int(review_summary.get("issue_count", 0) or 0),
            "blocking_issue_count": int(
                review_summary.get("blocking_issue_count", 0) or 0
            ),
            "blocking_issue_ids": _normalize_string_list(
                review_summary.get("blocking_issue_ids", [])
            ),
            "review_verdict_path": str(route_paths["review_verdict_path"]),
            "review_issue_packet_path": str(route_paths["review_issue_packet_path"]),
        },
        "timeline": [
            {
                "step": "writer",
                "status": "succeeded" if bool(route_result.get("success", False)) else "failed",
                "reason": str(route_result.get("reason", "") or "").strip(),
            },
            {
                "step": "content_review",
                "status": "exhausted"
                if bool(content_review_exhausted)
                else (
                    "succeeded"
                    if bool(content_reviewer_result.get("success", False))
                    else ("failed" if bool(route_result.get("success", False)) else "not_started")
                ),
                "reason": str(content_reviewer_result.get("reason", "") or "").strip(),
            },
            {
                "step": "render",
                "status": "succeeded" if bool(render_manifest.get("success", False)) else ("failed" if compile_success else "not_started"),
                "reason": str(compile_fallback.get("initial_reason", "") or "").strip(),
            },
            {
                "step": "pdf_review",
                "status": "succeeded" if bool(reviewer_result.get("success", False)) else ("failed" if bool(render_manifest.get("success", False)) else "not_started"),
                "reason": str(reviewer_result.get("reason", "") or "").strip(),
            },
        ],
        "iterations": [
            {
                "iteration_id": "iteration_1",
                "writer": {
                    "success": bool(route_result.get("success", False)),
                    "reason": str(route_result.get("reason", "") or "").strip(),
                    "paper_output_path": str(route_result.get("paper_output_path", "") or "").strip(),
                },
                "content_review": {
                    "success": bool(content_reviewer_result.get("success", False)),
                    "blocked": bool(content_review_blocked),
                    "exhausted": bool(content_review_exhausted),
                    "reason": str(content_review_reason or "").strip(),
                    "patch_round_count": int(content_review_patch_round_count or 0),
                    "bundle_path": str(route_paths["content_review_bundle_path"]),
                    "output_status": str(
                        content_review_summary.get("reviewer_output_status", "") or ""
                    ).strip(),
                    "review_verdict": str(
                        content_review_summary.get("review_verdict", "") or ""
                    ).strip(),
                    "issue_count": int(content_review_summary.get("issue_count", 0) or 0),
                    "blocking_issue_count": int(
                        content_review_summary.get("blocking_issue_count", 0) or 0
                    ),
                    "review_verdict_path": str(route_paths["content_review_verdict_path"]),
                    "review_issue_packet_path": str(
                        route_paths["content_review_issue_packet_path"]
                    ),
                },
                "render": {
                    "compile_success": bool(compile_success),
                    "compile_pipeline_success": bool(
                        route_status_summary.get("compile_pipeline_success", False)
                    ),
                    "compile_pdf_artifact_available": bool(
                        route_status_summary.get("compile_pdf_artifact_available", False)
                    ),
                    "compile_fallback_to_native": bool(compile_fallback_to_native),
                    "compile_fallback": compile_fallback,
                    "render_success": bool(render_manifest.get("success", False)),
                    "render_artifact_exists": bool(
                        render_manifest.get("success", False) or render_pdf_path.exists()
                    ),
                    "render_manifest_path": str(render_manifest_path),
                    "render_pdf_path": str(render_pdf_path),
                    "page_summaries_path": str(route_paths["render_page_summaries_path"]),
                    "selected_paper_output_path": str(
                        route_status_summary.get("selected_paper_output_path", "") or ""
                    ).strip(),
                    "render_source_markdown_path": str(
                        route_status_summary.get("render_source_markdown_path", "") or ""
                    ).strip(),
                "render_source_markdown_origin": str(
                    route_status_summary.get("render_source_markdown_origin", "")
                    or ""
                ).strip(),
                "render_source_markdown_sha256": str(
                    route_status_summary.get("render_source_markdown_sha256", "")
                    or ""
                ).strip(),
            },
                "pdf_review": {
                    "success": bool(reviewer_result.get("success", False)),
                    "reason": str(reviewer_result.get("reason", "") or "").strip(),
                    "status_path": str(route_paths["reviewer_status_path"]),
                    "bundle_path": str(route_paths["pdf_review_bundle_path"]),
                    "output_status": str(
                        review_summary.get("reviewer_output_status", "") or ""
                    ).strip(),
                    "review_verdict": str(route_status_summary.get("review_verdict", "") or "").strip(),
                    "issue_count": int(review_summary.get("issue_count", 0) or 0),
                    "blocking_issue_count": int(review_summary.get("blocking_issue_count", 0) or 0),
                    "review_verdict_path": str(route_paths["review_verdict_path"]),
                    "review_issue_packet_path": str(route_paths["review_issue_packet_path"]),
                },
                "reviewer": {
                    "success": bool(reviewer_result.get("success", False)),
                    "output_status": str(
                        review_summary.get("reviewer_output_status", "") or ""
                    ).strip(),
                    "review_verdict": str(route_status_summary.get("review_verdict", "") or "").strip(),
                    "issue_count": int(review_summary.get("issue_count", 0) or 0),
                    "blocking_issue_count": int(review_summary.get("blocking_issue_count", 0) or 0),
                    "review_verdict_path": str(route_paths["review_verdict_path"]),
                    "review_issue_packet_path": str(route_paths["review_issue_packet_path"]),
                },
            }
        ],
        "patch_rounds": _patch_round_entries(route_paths),
        "gate_results": gate_results,
        "final_supervisor_decision": {
            "decision": final_decision,
            "published": bool(route_status_summary.get("published", False)),
            "published_with_content_review_exhausted": bool(
                route_status_summary.get(
                    "published_with_content_review_exhausted",
                    False,
                )
            ),
            "selected_route_result": str(route_status_summary.get("selected_route_result", "") or "").strip(),
            "fallback_route": str(route_status_summary.get("fallback_route", "") or "").strip(),
            "fallback_result": str(route_status_summary.get("fallback_result", "") or "").strip(),
            "final_artifact_origin": str(route_status_summary.get("final_artifact_origin", "") or "").strip(),
            "content_review_exhausted": bool(content_review_exhausted),
            "selected_paper_output_path": str(
                route_status_summary.get("selected_paper_output_path", "") or ""
            ).strip(),
            "render_source_markdown_path": str(
                route_status_summary.get("render_source_markdown_path", "") or ""
            ).strip(),
            "render_source_markdown_origin": str(
                route_status_summary.get("render_source_markdown_origin", "") or ""
            ).strip(),
            "render_source_markdown_sha256": str(
                route_status_summary.get("render_source_markdown_sha256", "")
                or ""
            ).strip(),
            "content_review_blocked": bool(content_review_blocked),
            "publish_blocked_by_review": bool(
                route_status_summary.get("publish_blocked_by_review", False)
            ),
            "publish_blocked_by_page_budget": bool(
                route_status_summary.get("publish_blocked_by_page_budget", False)
            ),
        },
    }


def _published_pdf_path(
    *,
    writeup_status: dict[str, Any],
    published: bool,
) -> str:
    if not published:
        return ""
    return str(
        writeup_status.get("pdf_path", "")
        or writeup_status.get("final_pdf_path", "")
        or ""
    ).strip()


def _not_started_writeup_status(*, project_dir: Path, reason: str = "") -> dict[str, Any]:
    return {
        "enabled": True,
        "success": False,
        "pipeline_completed_successfully": False,
        "pdf_artifact_available": False,
        "reason": str(reason or "").strip(),
        "project_dir": str(project_dir),
        "pdf_path": "",
        "final_pdf_path": "",
        "status_path": str(project_dir / "multimodal_pdf_status.json"),
        "pdf_outputs": {},
    }


def prepare_and_run_multimodal_pdf_via_codex_route(
    *,
    goal: str,
    hypothesis: str,
    domain: str,
    domain_metadata: dict[str, Any] | None = None,
    experiment_id: str,
    experiment_results: dict[str, Any],
    final_objective_summary: dict[str, Any],
    paper_markdown_path: str | None = None,
    output_root: str | Path | None = None,
) -> dict[str, Any]:
    if not PaperConfig.MULTIMODAL_ENABLED:
        return _base_disabled_result("paper.multimodal_enabled is false")

    project_info = prepare_multimodal_project(
        goal=goal,
        hypothesis=hypothesis,
        domain=domain,
        domain_metadata=domain_metadata,
        experiment_id=experiment_id,
        experiment_results=experiment_results,
        final_objective_summary=final_objective_summary,
        paper_markdown_path=paper_markdown_path,
        output_root=output_root,
    )
    project_dir = Path(str(project_info.get("project_dir", "") or "")).resolve()
    route_paths = _initialize_route_workspace(project_dir)
    plot_refresh = _refresh_route_owned_plot_artifacts(
        project_dir=project_dir,
        disclosure_texts=_build_appendix_disclosure_texts(project_dir),
    )
    if not _plot_refresh_success(plot_refresh):
        _write_route_status(
            route_paths,
            script_state="failed",
            script_success=False,
            selected_route_result="failed",
            reason="plot_artifact_hash_sync_failed",
        )
        return {
            **project_info,
            **_base_disabled_result("plot_artifact_hash_sync_failed"),
            "enabled": True,
            "paper_route_mode": "codex_skills",
            "multimodal_route_status_path": str(route_paths["route_status_path"]),
            "multimodal_route_inputs_path": str(route_paths["route_inputs_path"]),
            "multimodal_route_input_snapshot_path": str(
                route_paths["route_input_snapshot_path"]
            ),
            "multimodal_route_workspace_dir": str(route_paths["route_dir"]),
            "multimodal_route_audit_path": str(route_paths["route_audit_path"]),
            "multimodal_route_selected_route_result": "failed",
        }
    route_result = _invoke_codex_route_script(project_dir)
    route_reason = str(route_result.get("reason", "") or "").strip()

    enhanced_paper_path = Path(
        str(route_result.get("paper_output_path", "") or "")
    ).resolve()
    selected_paper_output_path = str(route_result.get("paper_output_path", "") or "").strip()
    render_source_markdown_path = ""
    render_source_markdown_origin = ""
    promotion = {"promoted": False}
    writeup_status = _not_started_writeup_status(
        project_dir=project_dir,
        reason=route_reason,
    )
    content_reviewer_result = {
        "success": False,
        "review_verdict_path": str(route_paths["content_review_verdict_path"]),
        "review_issue_packet_path": str(route_paths["content_review_issue_packet_path"]),
        "reason": "",
    }
    content_review_summary: dict[str, Any] = {}
    content_review_blocked = False
    content_review_exhausted = False
    content_review_reason = ""
    content_review_patch_round_count = 0
    compile_fallback_to_native = False
    compile_fallback_details: dict[str, Any] = {}
    if bool(route_result.get("success", False)) and enhanced_paper_path.exists():
        content_review_state = _run_content_review_patch_loop(
            project_dir=project_dir,
            route_paths=route_paths,
            enhanced_paper_path=enhanced_paper_path,
        )
        content_reviewer_result = (
            content_review_state.get("reviewer_result", {})
            if isinstance(content_review_state.get("reviewer_result", {}), dict)
            else content_reviewer_result
        )
        content_review_summary = (
            content_review_state.get("review_summary", {})
            if isinstance(content_review_state.get("review_summary", {}), dict)
            else {}
        )
        content_review_blocked = bool(content_review_state.get("blocked", False))
        content_review_exhausted = bool(
            content_review_state.get("exhausted", False)
        )
        content_review_gate_open = bool(
            content_review_state.get("gate_open", False)
        )
        content_review_reason = str(
            content_review_state.get("reason", "")
            or content_reviewer_result.get("reason", "")
            or ""
        ).strip()
        content_review_patch_round_count = int(
            content_review_state.get("patch_round_count", 0) or 0
        )
        patched_content_paper_path = Path(
            str(content_review_state.get("paper_output_path", "") or "")
        ).resolve()
        if patched_content_paper_path.exists():
            enhanced_paper_path = patched_content_paper_path
            selected_paper_output_path = str(patched_content_paper_path)
        if content_review_gate_open:
            promotion = _promote_enhanced_paper(project_dir, enhanced_paper_path)
            if promotion.get("promoted", False):
                render_source_markdown_path = str(project_dir / "paper.md")
                render_source_markdown_origin = _render_source_markdown_origin(
                    selected_paper_output_path=selected_paper_output_path,
                    render_source_markdown_path=render_source_markdown_path,
                )
            writeup_status = _run_route_compile_with_review_issue_packet(
                project_dir=project_dir,
            )
            writeup_status = _annotate_writeup_status_for_codex_route(
                writeup_status=writeup_status,
                selected_paper_output_path=selected_paper_output_path,
                render_source_markdown_path=render_source_markdown_path,
            )
            render_source_markdown_origin = str(
                writeup_status.get("render_source_markdown_origin", "")
                or render_source_markdown_origin
                or ""
            ).strip()
        else:
            route_reason = content_review_reason or "content_review_blocked"
            writeup_status = _not_started_writeup_status(
                project_dir=project_dir,
                reason=route_reason,
            )
    elif bool(route_result.get("success", False)):
        route_reason = "codex_route_missing_enhanced_paper"
        writeup_status = _not_started_writeup_status(
            project_dir=project_dir,
            reason=route_reason,
        )

    if not bool(route_result.get("success", False)) and route_reason:
        writeup_status["reason"] = route_reason

    compile_pipeline_success = bool(writeup_status.get("success", False))
    compile_pdf_artifact_available = bool(
        writeup_status.get(
            "pdf_artifact_available",
            bool(writeup_status.get("pdf_path", "") or writeup_status.get("final_pdf_path", "")),
        )
    )
    compile_success = bool(compile_pdf_artifact_available)
    if compile_success and not render_source_markdown_path:
        render_source_markdown_path = str(project_dir / "paper.md")
    if render_source_markdown_path and not render_source_markdown_origin:
        render_source_markdown_origin = _render_source_markdown_origin(
            selected_paper_output_path=selected_paper_output_path,
            render_source_markdown_path=render_source_markdown_path,
        )
    if selected_paper_output_path or render_source_markdown_path:
        writeup_status = _annotate_writeup_status_for_codex_route(
            writeup_status=writeup_status,
            selected_paper_output_path=selected_paper_output_path,
            render_source_markdown_path=render_source_markdown_path,
        )
        render_source_markdown_origin = str(
            writeup_status.get("render_source_markdown_origin", "")
            or render_source_markdown_origin
            or ""
        ).strip()
    if compile_fallback_details:
        writeup_status["compile_fallback"] = compile_fallback_details
    content_review_summary = _merge_review_summaries(
        reviewer_result=content_reviewer_result,
        preferred_summary=content_review_summary,
    )
    render_manifest = {
        "success": False,
        "render_pdf_path": "",
        "render_latex_dir": "",
        "page_images_dir": "",
        "page_summaries_path": "",
    }
    if compile_success:
        render_manifest = _capture_route_render_artifacts(
            project_dir=project_dir,
            paths=route_paths,
            writeup_status=writeup_status,
            compile_fallback_to_native=compile_fallback_to_native,
            selected_paper_output_path=selected_paper_output_path,
            render_source_markdown_path=render_source_markdown_path,
            render_source_markdown_origin=render_source_markdown_origin,
            compile_fallback=compile_fallback_details,
        )

    reviewer_result = {
        "success": False,
        "review_verdict_path": "",
        "review_issue_packet_path": "",
        "reviewer_status_path": str(route_paths["reviewer_status_path"]),
        "reason": "",
    }
    if bool(render_manifest.get("success", False)):
        reviewer_result = _invoke_codex_reviewer_with_retry(
            project_dir,
            paths=route_paths,
        )

    route_status_summary = _route_status_summary(
        route_result=route_result,
        compile_success=compile_success,
        compile_pipeline_success=compile_pipeline_success,
        compile_pdf_artifact_available=compile_pdf_artifact_available,
        compile_fallback_to_native=compile_fallback_to_native,
        render_manifest=render_manifest,
        reviewer_result=reviewer_result,
        selected_paper_output_path=selected_paper_output_path,
        render_source_markdown_path=render_source_markdown_path,
        render_source_markdown_origin=render_source_markdown_origin,
        render_source_markdown_sha256=str(
            render_manifest.get("render_source_markdown_sha256", "") or ""
        ).strip(),
        compile_fallback=compile_fallback_details,
        content_review_exhausted=content_review_exhausted,
    )
    best_writeup_status = dict(writeup_status)
    best_compile_success = bool(compile_success)
    best_compile_pipeline_success = bool(compile_pipeline_success)
    best_compile_pdf_artifact_available = bool(compile_pdf_artifact_available)
    best_render_manifest = dict(render_manifest)
    best_reviewer_result = dict(reviewer_result)
    best_route_status_summary = dict(route_status_summary)
    patch_round_result = {"attempted": False}
    patch_round_attempts = 0
    while (
        str(best_route_status_summary.get("selected_route_result", "") or "").strip()
        == "review_blocked"
        and patch_round_attempts < MAX_PATCH_ROUNDS
    ):
        patch_round_attempts += 1
        patch_round_result = _execute_single_patch_round(
            project_dir=project_dir,
            route_paths=route_paths,
            route_status_summary=best_route_status_summary,
            reviewer_result=best_reviewer_result,
            content_review_exhausted_before_patch=content_review_exhausted,
        )
        if not bool(patch_round_result.get("attempted", False)):
            break

        patch_writeup_status = (
            patch_round_result.get("writeup_status", {})
            if isinstance(patch_round_result.get("writeup_status", {}), dict)
            else {}
        )
        patch_compile_success = bool(patch_round_result.get("compile_success", False))
        patch_render_manifest = (
            patch_round_result.get("render_manifest", {})
            if isinstance(patch_round_result.get("render_manifest", {}), dict)
            else {}
        )
        patch_reviewer_result = (
            patch_round_result.get("reviewer_result", {})
            if isinstance(patch_round_result.get("reviewer_result", {}), dict)
            else {}
        )
        patch_content_reviewer_result = (
            patch_round_result.get("content_reviewer_result", {})
            if isinstance(patch_round_result.get("content_reviewer_result", {}), dict)
            else {}
        )
        patch_content_review_summary = (
            patch_round_result.get("content_review_summary", {})
            if isinstance(patch_round_result.get("content_review_summary", {}), dict)
            else {}
        )
        if patch_writeup_status:
            best_writeup_status = patch_writeup_status
        best_compile_success = bool(patch_compile_success)
        best_compile_pipeline_success = bool(
            patch_writeup_status.get("success", False)
        )
        best_compile_pdf_artifact_available = bool(
            patch_writeup_status.get(
                "pdf_artifact_available",
                bool(
                    patch_writeup_status.get("pdf_path", "")
                    or patch_writeup_status.get("final_pdf_path", "")
                ),
            )
        )
        if patch_render_manifest:
            best_render_manifest = _preserve_render_page_budget_observation(
                best_render_manifest,
                patch_render_manifest,
            )
        if patch_reviewer_result:
            best_reviewer_result = patch_reviewer_result
        if patch_content_reviewer_result:
            content_reviewer_result = patch_content_reviewer_result
        if patch_content_review_summary:
            content_review_summary = patch_content_review_summary
        if patch_content_reviewer_result or patch_content_review_summary:
            content_review_blocked = bool(
                patch_round_result.get("content_review_blocked", content_review_blocked)
            )
            content_review_exhausted = bool(
                patch_round_result.get(
                    "content_review_exhausted",
                    content_review_exhausted if content_review_blocked else False,
                )
            )
            content_review_reason = str(
                patch_round_result.get("content_review_reason", "")
                or content_review_reason
                or ""
            ).strip()
        patch_chain_success = bool(
            patch_compile_success
            and bool(patch_render_manifest.get("success", False))
            and bool(patch_reviewer_result.get("success", False))
        )
        best_route_status_summary = _route_status_summary(
            route_result=route_result,
            compile_success=best_compile_success,
            compile_pipeline_success=best_compile_pipeline_success,
            compile_pdf_artifact_available=best_compile_pdf_artifact_available,
            compile_fallback_to_native=compile_fallback_to_native,
            render_manifest=best_render_manifest,
            reviewer_result=best_reviewer_result,
            selected_paper_output_path=selected_paper_output_path,
            render_source_markdown_path=render_source_markdown_path,
            render_source_markdown_origin=render_source_markdown_origin,
            render_source_markdown_sha256=str(
                best_render_manifest.get("render_source_markdown_sha256", "") or ""
            ).strip(),
            compile_fallback=compile_fallback_details,
            content_review_exhausted=content_review_exhausted,
        )
        if not patch_chain_success:
            break

    writeup_status = best_writeup_status
    compile_success = best_compile_success
    render_manifest = best_render_manifest
    reviewer_result = best_reviewer_result
    route_status_summary = best_route_status_summary
    pdf_review_summary = (
        route_status_summary.get("review_summary", {})
        if isinstance(route_status_summary.get("review_summary", {}), dict)
        else {}
    )
    writer_execution_diagnostics = _writer_execution_diagnostics_from_route_result(
        route_result
    )
    writer_timeout_diagnostics = _writer_timeout_diagnostics_from_route_result(
        route_result
    )

    gate_results = _build_gate_results(
        route_paths=route_paths,
        compile_success=compile_success,
        render_manifest=render_manifest,
        reviewer_result=reviewer_result,
        route_status_summary=route_status_summary,
    )
    route_audit = _build_route_audit(
        route_paths=route_paths,
        route_result=route_result,
        content_reviewer_result=content_reviewer_result,
        content_review_summary=content_review_summary,
        content_review_blocked=content_review_blocked,
        content_review_exhausted=content_review_exhausted,
        content_review_reason=content_review_reason,
        content_review_patch_round_count=content_review_patch_round_count,
        compile_success=compile_success,
        compile_fallback_to_native=compile_fallback_to_native,
        render_manifest=render_manifest,
        reviewer_result=reviewer_result,
        route_status_summary=route_status_summary,
        gate_results=gate_results,
    )
    if route_audit.get("iterations") and isinstance(route_audit["iterations"][0], dict):
        writer_iteration = route_audit["iterations"][0].setdefault("writer", {})
        if isinstance(writer_iteration, dict):
            writer_iteration["status_path"] = str(route_paths["script_status_path"])
            writer_iteration["execution_diagnostics"] = writer_execution_diagnostics
            writer_iteration["timeout_diagnostics"] = writer_timeout_diagnostics
    route_audit["writer_execution_diagnostics"] = writer_execution_diagnostics
    route_audit["writer_timeout_diagnostics"] = writer_timeout_diagnostics
    _write_json(route_paths["route_audit_path"], route_audit)

    script_state = "succeeded" if bool(route_result.get("success", False)) else (
        "timeout" if route_reason == "codex_route_script_timeout" else "failed"
    )
    if compile_pipeline_success:
        compile_state = "succeeded"
    elif compile_success:
        compile_state = "recovered_pdf_available"
    else:
        compile_state = (
            "not_started"
            if (not bool(route_result.get("success", False)) or not enhanced_paper_path.exists())
            else "failed"
        )
    render_state = (
        "succeeded"
        if bool(render_manifest.get("success", False))
        else ("failed" if compile_success else "not_started")
    )
    if not bool(route_result.get("success", False)) or not enhanced_paper_path.exists():
        content_review_execution_state = "not_started"
    elif content_review_reason.startswith("content_review_skipped"):
        content_review_execution_state = "skipped"
    elif content_review_exhausted:
        content_review_execution_state = "exhausted"
    elif content_review_blocked:
        content_review_execution_state = "blocked"
    elif bool(content_reviewer_result.get("success", False)):
        content_review_execution_state = "succeeded"
    elif content_review_reason:
        content_review_execution_state = "failed"
    else:
        content_review_execution_state = "not_started"
    review_state = (
        "succeeded"
        if bool(reviewer_result.get("success", False))
        else (
            "failed"
            if bool(render_manifest.get("success", False))
            and str(reviewer_result.get("reason", "") or "").strip()
            else "not_started"
        )
    )
    if bool(route_status_summary.get("published", False)):
        if (
            not compile_pipeline_success
            and compile_pdf_artifact_available
            and not compile_fallback_to_native
        ):
            combined_reason = str(
                route_reason
                or reviewer_result.get("reason", "")
                or writeup_status.get("reason", "")
            ).strip()
        else:
            combined_reason = str(
                writeup_status.get("reason", "")
                or reviewer_result.get("reason", "")
                or route_reason
            ).strip()
    else:
        selected_route_result = str(
            route_status_summary.get("selected_route_result", "") or ""
        ).strip()
        if selected_route_result == "review_blocked":
            combined_reason = "publish_gate_blocked_by_review"
        elif selected_route_result == "failed":
            combined_reason = "publish_gate_failed"
        else:
            combined_reason = str(
                writeup_status.get("reason", "")
                or reviewer_result.get("reason", "")
                or route_reason
            ).strip() or "publish_gate_withheld"
    _write_route_status(
        route_paths,
        script_state=script_state,
        script_success=bool(route_result.get("success", False)),
        compile_state=compile_state,
        compile_success=compile_success,
        compile_pipeline_success=compile_pipeline_success,
        compile_pdf_artifact_available=compile_pdf_artifact_available,
        compile_fallback_to_native=compile_fallback_to_native,
        content_review_state=content_review_execution_state,
        content_review_success=bool(content_reviewer_result.get("success", False)),
        content_review_blocked=content_review_blocked,
        content_review_exhausted=content_review_exhausted,
        content_review_reason=content_review_reason,
        content_review_verdict=str(
            content_review_summary.get("review_verdict", "") or ""
        ).strip(),
        content_review_issue_count=int(
            content_review_summary.get("issue_count", 0) or 0
        ),
        content_review_blocking_issue_count=int(
            content_review_summary.get("blocking_issue_count", 0) or 0
        ),
        content_review_blocking_issue_ids=_normalize_string_list(
            content_review_summary.get("blocking_issue_ids", [])
        ),
        content_review_patch_round_count=content_review_patch_round_count,
        render_state=render_state,
        render_success=bool(render_manifest.get("success", False)),
        pdf_review_state=review_state,
        pdf_review_success=bool(reviewer_result.get("success", False)),
        pdf_review_reason=str(reviewer_result.get("reason", "") or "").strip(),
        pdf_review_verdict=str(
            route_status_summary.get("review_verdict", "") or ""
        ).strip(),
        pdf_review_issue_count=int(
            pdf_review_summary.get("issue_count", 0) or 0
        ),
        pdf_review_blocking_issue_count=int(
            pdf_review_summary.get("blocking_issue_count", 0) or 0
        ),
        pdf_review_blocking_issue_ids=_normalize_string_list(
            pdf_review_summary.get("blocking_issue_ids", [])
        ),
        review_state=review_state,
        review_success=bool(reviewer_result.get("success", False)),
        selected_route_result=str(route_status_summary.get("selected_route_result", "") or "").strip(),
        fallback_route=str(route_status_summary.get("fallback_route", "") or "").strip(),
        fallback_result=str(route_status_summary.get("fallback_result", "") or "").strip(),
        final_artifact_origin=str(route_status_summary.get("final_artifact_origin", "") or "").strip(),
        published=bool(route_status_summary.get("published", False)),
        published_with_content_review_exhausted=bool(
            route_status_summary.get(
                "published_with_content_review_exhausted",
                False,
            )
        ),
        review_verdict=str(route_status_summary.get("review_verdict", "") or "").strip(),
        publish_blocked_by_review=bool(route_status_summary.get("publish_blocked_by_review", False)),
        page_target_mismatch=bool(route_status_summary.get("page_target_mismatch", False)),
        reason=combined_reason,
        selected_paper_output_path=selected_paper_output_path,
        render_source_markdown_path=render_source_markdown_path,
        render_source_markdown_origin=render_source_markdown_origin,
        render_source_markdown_sha256=str(
            route_status_summary.get("render_source_markdown_sha256", "") or ""
        ).strip(),
        compile_fallback=compile_fallback_details,
    )
    writer_failure_context = _writer_failure_cleanup_context(
        route_result=route_result,
        route_paths=route_paths,
    )
    writer_session_cleanup = _cleanup_writer_session_for_route(
        project_dir,
        writer_failure_detected=bool(
            writer_failure_context.get("writer_failure_detected", False)
        ),
        writer_failure_reason=str(
            writer_failure_context.get("writer_failure_reason", "") or ""
        ).strip(),
        debug_mode_enabled=bool(PaperConfig.MULTIMODAL_CODEX_DEBUG_MODE),
    )
    writer_session = _writer_session_summary(writer_session_cleanup)
    route_audit["writer_session"] = writer_session
    route_audit["writer_session_cleanup"] = writer_session_cleanup
    route_audit["writer_failure_context"] = writer_failure_context
    _write_json(route_paths["route_audit_path"], route_audit)
    route_status_payload = _read_json(route_paths["route_status_path"])
    if route_status_payload:
        route_status_payload["debug_mode_enabled"] = bool(
            PaperConfig.MULTIMODAL_CODEX_DEBUG_MODE
        )
        route_status_payload["writer_execution_diagnostics"] = (
            writer_execution_diagnostics
        )
        route_status_payload["writer_timeout_diagnostics"] = (
            writer_timeout_diagnostics
        )
        route_status_payload["writer_session"] = writer_session
        route_status_payload["writer_session_cleanup"] = writer_session_cleanup
        route_status_payload["writer_failure_context"] = writer_failure_context
        _write_json(route_paths["route_status_path"], route_status_payload)

    return {
        **project_info,
        **writeup_status,
        "success": bool(route_status_summary.get("published", False)),
        "pdf_path": _published_pdf_path(
            writeup_status=writeup_status,
            published=bool(route_status_summary.get("published", False)),
        ),
        "reason": combined_reason,
        "paper_route_mode": "codex_skills",
        "multimodal_route_debug_mode": bool(PaperConfig.MULTIMODAL_CODEX_DEBUG_MODE),
        "multimodal_route_status_path": str(route_paths["route_status_path"]),
        "multimodal_route_script_status_path": str(route_paths["script_status_path"]),
        "multimodal_route_workspace_dir": str(route_paths["route_dir"]),
        "multimodal_route_inputs_path": str(route_paths["route_inputs_path"]),
        "multimodal_route_input_snapshot_path": str(
            route_paths["route_input_snapshot_path"]
        ),
        "multimodal_enhanced_paper_path": (
            str(enhanced_paper_path)
            if enhanced_paper_path.exists()
            else ""
        ),
        "multimodal_route_success": bool(route_result.get("success", False)),
        "multimodal_route_compile_fallback_to_native": compile_fallback_to_native,
        "multimodal_route_compile_pipeline_success": bool(compile_pipeline_success),
        "multimodal_route_compile_pdf_artifact_available": bool(
            compile_pdf_artifact_available
        ),
        "multimodal_route_script_path": str(
            route_result.get("route_script_path", "") or ""
        ),
        "multimodal_route_render_success": bool(render_manifest.get("success", False)),
        "multimodal_route_render_artifact_exists": bool(
            render_manifest.get("success", False) or route_paths["render_pdf_path"].exists()
        ),
        "multimodal_route_render_manifest_path": str(route_paths["render_manifest_path"]),
        "multimodal_route_render_pdf_path": str(route_paths["render_pdf_path"]),
        "multimodal_route_render_latex_dir": str(route_paths["render_latex_dir"]),
        "multimodal_route_render_page_images_dir": str(route_paths["render_page_images_dir"]),
        "multimodal_route_render_page_summaries_path": str(
            route_paths["render_page_summaries_path"]
        ),
        "multimodal_route_content_review_bundle_path": str(
            route_paths["content_review_bundle_path"]
        ),
        "multimodal_route_content_review_success": bool(
            content_reviewer_result.get("success", False)
        ),
        "multimodal_route_content_review_blocked": bool(content_review_blocked),
        "multimodal_route_content_review_exhausted": bool(content_review_exhausted),
        "multimodal_route_content_review_reason": str(
            content_review_reason or ""
        ).strip(),
        "multimodal_route_content_review_verdict": str(
            content_review_summary.get("review_verdict", "") or ""
        ).strip(),
        "multimodal_route_content_review_verdict_path": str(
            content_reviewer_result.get("review_verdict_path", "")
            or route_paths["content_review_verdict_path"]
        ),
        "multimodal_route_content_review_issue_packet_path": str(
            content_reviewer_result.get("review_issue_packet_path", "")
            or route_paths["content_review_issue_packet_path"]
        ),
        "multimodal_route_content_review_issue_count": int(
            content_review_summary.get("issue_count", 0) or 0
        ),
        "multimodal_route_content_review_blocking_issue_count": int(
            content_review_summary.get("blocking_issue_count", 0) or 0
        ),
        "multimodal_route_content_review_blocking_issue_ids": _normalize_string_list(
            content_review_summary.get("blocking_issue_ids", [])
        ),
        "multimodal_route_content_review_patch_round_count": int(
            content_review_patch_round_count or 0
        ),
        "multimodal_route_pdf_review_bundle_path": str(
            route_paths["pdf_review_bundle_path"]
        ),
        "multimodal_route_pdf_review_success": bool(
            reviewer_result.get("success", False)
        ),
        "multimodal_route_pdf_review_reason": str(
            reviewer_result.get("reason", "") or ""
        ).strip(),
        "multimodal_route_pdf_review_verdict": str(
            route_status_summary.get("review_verdict", "") or ""
        ).strip(),
        "multimodal_route_pdf_review_verdict_path": str(
            reviewer_result.get("review_verdict_path", "")
            or route_paths["review_verdict_path"]
        ),
        "multimodal_route_pdf_review_issue_packet_path": str(
            reviewer_result.get("review_issue_packet_path", "")
            or route_paths["review_issue_packet_path"]
        ),
        "multimodal_route_pdf_review_issue_count": int(
            pdf_review_summary.get("issue_count", 0) or 0
        ),
        "multimodal_route_pdf_review_blocking_issue_count": int(
            pdf_review_summary.get("blocking_issue_count", 0) or 0
        ),
        "multimodal_route_pdf_review_blocking_issue_ids": _normalize_string_list(
            pdf_review_summary.get("blocking_issue_ids", [])
        ),
        "multimodal_route_pdf_review_status_path": str(
            reviewer_result.get("reviewer_status_path", "") or route_paths["reviewer_status_path"]
        ),
        "multimodal_route_review_success": bool(reviewer_result.get("success", False)),
        "multimodal_route_review_verdict_path": str(
            reviewer_result.get("review_verdict_path", "") or ""
        ),
        "multimodal_route_review_issue_packet_path": str(
            reviewer_result.get("review_issue_packet_path", "") or ""
        ),
        "multimodal_route_reviewer_status_path": str(
            reviewer_result.get("reviewer_status_path", "") or route_paths["reviewer_status_path"]
        ),
        "multimodal_route_selected_paper_output_path": selected_paper_output_path,
        "multimodal_route_render_source_markdown_path": render_source_markdown_path,
        "multimodal_route_render_source_markdown_origin": render_source_markdown_origin,
        "multimodal_route_render_source_markdown_sha256": str(
            route_status_summary.get("render_source_markdown_sha256", "") or ""
        ).strip(),
        "multimodal_route_compile_fallback": compile_fallback_details,
        "multimodal_route_audit_path": str(route_paths["route_audit_path"]),
        "multimodal_route_published": bool(route_status_summary.get("published", False)),
        "multimodal_route_published_with_content_review_exhausted": bool(
            route_status_summary.get(
                "published_with_content_review_exhausted",
                False,
            )
        ),
        "multimodal_route_writer_session_container_name": str(
            writer_session_cleanup.get("container_name", "") or ""
        ),
        "multimodal_route_writer_session_status_path": str(
            writer_session_cleanup.get("session_status_path", "") or ""
        ),
        "multimodal_route_writer_session": writer_session,
        "multimodal_route_writer_session_cleanup": writer_session_cleanup,
        "multimodal_route_writer_execution_diagnostics": writer_execution_diagnostics,
        "multimodal_route_writer_timeout_diagnostics": writer_timeout_diagnostics,
        "multimodal_route_selected_route_result": str(
            route_status_summary.get("selected_route_result", "") or ""
        ),
        "multimodal_route_publish_blocked_by_review": bool(
            route_status_summary.get("publish_blocked_by_review", False)
        ),
        "multimodal_route_publish_blocked_by_page_budget": bool(
            route_status_summary.get("publish_blocked_by_page_budget", False)
        ),
        "multimodal_route_fallback_route": str(
            route_status_summary.get("fallback_route", "") or ""
        ),
        "multimodal_route_fallback_result": str(
            route_status_summary.get("fallback_result", "") or ""
        ),
        "multimodal_route_final_artifact_origin": str(
            route_status_summary.get("final_artifact_origin", "") or ""
        ),
    }
