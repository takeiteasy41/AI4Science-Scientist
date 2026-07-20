from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import traceback
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.atomic_persistence import atomic_write_json, atomic_write_text
from core.codex_cli_runner import CodexCliRunner
from core.multimodal_page_structure import estimate_main_and_appendix_page_counts
from core.paper_stage_paths import build_paper_stage_paths
from core.paper_codex_docker import (
    SANITIZED_PACKAGE_DIRNAME,
    apply_paper_codex_workspace_manifest_paths,
    build_paper_codex_workspace_copy,
    build_paper_codex_workspace_layout,
    build_scoped_mount_plan,
    host_path_to_container_path,
    rewrite_json_file_paths_in_place,
    rewrite_project_payload_paths_for_container,
    rewrite_project_payload_paths_for_host_root,
    run_codex_exec_via_docker,
)
from core.settings import PaperConfig


DEFAULT_SCHEMA_PATH = (
    REPO_ROOT / "resources" / "codex_schemas" / "paper_codex_reviewer_output_schema.json"
)
CORE_SKILL_PATH = REPO_ROOT / "codex_skills" / "ai4s-paper-core" / "SKILL.md"
PDF_REVIEW_SKILL_PATH = REPO_ROOT / "codex_skills" / "ai4s-paper-pdf-review" / "SKILL.md"
REVIEWER_SANDBOX = "read-only"
REVIEWER_INPUTS_SCHEMA_VERSION = "paper_stage_pdf_review_bundle_v1"
REVIEW_VERDICT_SCHEMA_VERSION = "paper_codex_review_verdict_v1"
REVIEW_ISSUE_PACKET_SCHEMA_VERSION = "paper_codex_review_issue_packet_v1"
DOCKER_CODEX_HOME_DIRNAME = "docker_codex_home"
DOCKER_REVIEWER_EXECUTION_SANDBOX = "workspace-write"
REVIEWER_WORKSPACE_ROLE = "reviewer"
REVIEWER_WORKSPACE_MANIFEST_SCHEMA_VERSION = "paper_codex_workspace_manifest_v1"
REVIEWER_PROJECT_COPY_RELATIVE_PATHS = (
    "paper_stage",
    "codex_route/render/render_manifest.json",
    "codex_route/render/paper_codex_route.pdf",
    "codex_route/render/page_summaries.json",
)
REVIEWER_REPO_COPY_RELATIVE_PATHS = (
    "resources/codex_schemas/paper_codex_reviewer_output_schema.json",
    "codex_skills/ai4s-paper-core/SKILL.md",
    "codex_skills/ai4s-paper-pdf-review/SKILL.md",
)
REVIEWER_PROJECT_PLACEHOLDER_DIRS = (
    "codex_route/reviewer",
)

ISSUE_STATUS_VALUES = {"open", "fixed", "partially_fixed", "stale"}
ISSUE_SEVERITY_VALUES = {"blocking", "major", "minor"}
ISSUE_CATEGORY_VALUES = {
    "unsupported_claim",
    "overstrong_claim",
    "evidence_underuse",
    "figure_text_mismatch",
    "citation_gap",
    "citation_misfit",
    "layout",
    "appendix_organization",
    "schema_sync",
}
ISSUE_ACTION_VALUES = {
    "downgrade_claim",
    "add_support",
    "remove_sentence",
    "fix_figure_reference",
    "mark_citation_gap",
    "layout_patch",
}
VERIFICATION_RESULT_VALUES = {"pending", "pass", "fail"}


def _read_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _sha256_file(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except Exception:
        return ""


def _review_input_artifact_hashes(
    *,
    render_manifest_path: Path,
    render_pdf_path: Path,
    render_page_summaries_path: Path,
) -> dict[str, str]:
    render_manifest = _read_json(render_manifest_path)
    return {
        "render_manifest_sha256": _sha256_file(render_manifest_path),
        "render_pdf_sha256": _sha256_file(render_pdf_path),
        "render_page_summaries_sha256": _sha256_file(render_page_summaries_path),
        "render_source_markdown_sha256": str(
            render_manifest.get("render_source_markdown_sha256", "") or ""
        ).strip(),
    }


def _expected_review_input_hashes(reviewer_inputs: dict[str, Any]) -> dict[str, str]:
    payload = reviewer_inputs if isinstance(reviewer_inputs, dict) else {}
    return {
        "render_manifest_sha256": str(
            payload.get("render_manifest_sha256", "") or ""
        ).strip(),
        "render_pdf_sha256": str(payload.get("render_pdf_sha256", "") or "").strip(),
        "render_page_summaries_sha256": str(
            payload.get("render_page_summaries_sha256", "") or ""
        ).strip(),
        "render_source_markdown_sha256": str(
            payload.get("render_source_markdown_sha256", "") or ""
        ).strip(),
    }


def _review_input_hashes_match(
    *,
    expected_hashes: dict[str, str],
    current_hashes: dict[str, str],
) -> bool:
    required_hash_fields = (
        "render_manifest_sha256",
        "render_pdf_sha256",
        "render_page_summaries_sha256",
    )
    if not all(
        str(expected_hashes.get(field, "") or "").strip()
        and str(current_hashes.get(field, "") or "").strip()
        and str(expected_hashes.get(field, "") or "").strip()
        == str(current_hashes.get(field, "") or "").strip()
        for field in required_hash_fields
    ):
        return False
    expected_source_hash = str(
        expected_hashes.get("render_source_markdown_sha256", "") or ""
    ).strip()
    if not expected_source_hash:
        return True
    return bool(
        str(current_hashes.get("render_source_markdown_sha256", "") or "").strip()
        == expected_source_hash
    )


def _normalize_string_list(values: Any) -> list[str]:
    if not isinstance(values, list):
        return []
    normalized: list[str] = []
    for value in values:
        text = str(value or "").strip()
        if text and text not in normalized:
            normalized.append(text)
    return normalized


def _route_paths(project_dir: Path) -> dict[str, Path]:
    stage_paths = build_paper_stage_paths(project_dir)
    route_dir = project_dir / "codex_route"
    draft_dir = route_dir / "draft"
    reviewer_dir = route_dir / "reviewer"
    render_dir = route_dir / "render"
    reports_dir = route_dir / "reports"
    section_support_maps_dir = draft_dir / "section_support_maps"
    return {
        "route_dir": route_dir,
        "draft_dir": draft_dir,
        "reviewer_dir": reviewer_dir,
        "render_dir": render_dir,
        "reports_dir": reports_dir,
        "pdf_review_bundle_path": Path(stage_paths["pdf_review_bundle_path"]).resolve(),
        "pdf_review_context_path": Path(stage_paths["pdf_review_context_path"]).resolve(),
        "route_status_path": route_dir / "paper_route_status.json",
        "route_audit_path": route_dir / "route_audit.json",
        "reviewer_inputs_path": reviewer_dir / "paper_codex_reviewer_inputs.json",
        "reviewer_prompt_path": reviewer_dir / "paper_codex_reviewer_prompt.txt",
        "reviewer_status_path": reports_dir / "paper_codex_reviewer_status.json",
        "reviewer_final_output_path": reviewer_dir / "paper_codex_reviewer_final.json",
        "reviewer_parsed_output_path": reviewer_dir / "paper_codex_reviewer_parsed.json",
        "reviewer_stdout_path": reviewer_dir / "paper_codex_reviewer_stdout.txt",
        "reviewer_stderr_path": reviewer_dir / "paper_codex_reviewer_stderr.txt",
        "reviewer_events_path": reviewer_dir / "paper_codex_reviewer_events.jsonl",
        "review_verdict_path": reviewer_dir / "review_verdict.json",
        "review_issue_packet_path": reviewer_dir / "review_issue_packet.json",
        "paper_output_path": project_dir / "paper_codex.md",
        "claim_policy_path": draft_dir / "claim_policy.json",
        "section_tasks_path": draft_dir / "section_tasks.json",
        "evidence_priority_map_path": draft_dir / "evidence_priority_map.json",
        "sentence_manifest_path": draft_dir / "sentence_manifest.json",
        "section_support_manifest_path": section_support_maps_dir / "manifest.json",
        "section_support_maps_dir": section_support_maps_dir,
        "render_manifest_path": render_dir / "render_manifest.json",
        "render_pdf_path": render_dir / "paper_codex_route.pdf",
        "render_latex_dir": render_dir / "latex",
        "render_page_images_dir": render_dir / "page_images",
        "render_page_summaries_path": render_dir / "page_summaries.json",
    }


def _estimate_main_and_appendix_page_counts(
    render_manifest: dict[str, Any],
) -> dict[str, int]:
    page_summaries_path = Path(
        str(render_manifest.get("page_summaries_path", "") or "").strip()
    ).resolve()
    page_summaries_payload = _read_json(page_summaries_path) if page_summaries_path.exists() else {}
    pages = (
        page_summaries_payload.get("pages", [])
        if isinstance(page_summaries_payload.get("pages", []), list)
        else []
    )
    total_page_count = int(render_manifest.get("page_count", 0) or 0)
    return estimate_main_and_appendix_page_counts(
        pages,
        page_count=total_page_count,
    )


def _unique_path_list(values: list[Any]) -> list[str]:
    result: list[str] = []
    for value in values:
        text = str(value or "").strip()
        if text and text not in result:
            result.append(text)
    return result


def _normalize_relative_project_path(path: Any, *, project_dir: Path) -> str:
    try:
        return str(Path(path).resolve().relative_to(project_dir.resolve())).replace("\\", "/")
    except Exception:
        return ""


def _reviewer_workspace_paths(project_dir: Path) -> dict[str, Path]:
    route_dir = project_dir / "codex_route"
    layout = build_paper_codex_workspace_layout(
        route_dir=route_dir,
        role=REVIEWER_WORKSPACE_ROLE,
    )
    workspace_root = Path(str(layout["workspace_root"])).resolve()
    workspace_package_dir = Path(str(layout["workspace_package_dir"])).resolve()
    workspace_reviewer_dir = workspace_package_dir / "codex_route" / "reviewer"
    workspace_stage_paths = build_paper_stage_paths(workspace_package_dir)
    return {
        "workspace_root": workspace_root,
        "workspace_package_dir": workspace_package_dir,
        "workspace_reviewer_dir": workspace_reviewer_dir,
        "workspace_reviewer_inputs_path": workspace_reviewer_dir / "paper_codex_reviewer_inputs.json",
        "workspace_reviewer_prompt_path": workspace_reviewer_dir / "paper_codex_reviewer_prompt.txt",
        "workspace_final_output_path": workspace_reviewer_dir / "paper_codex_reviewer_final.json",
        "workspace_parsed_output_path": workspace_reviewer_dir / "paper_codex_reviewer_parsed.json",
        "workspace_stdout_path": workspace_reviewer_dir / "paper_codex_reviewer_stdout.txt",
        "workspace_stderr_path": workspace_reviewer_dir / "paper_codex_reviewer_stderr.txt",
        "workspace_events_path": workspace_reviewer_dir / "paper_codex_reviewer_events.jsonl",
        "workspace_output_schema_path": workspace_root
        / "resources"
        / "codex_schemas"
        / "paper_codex_reviewer_output_schema.json",
        "workspace_core_skill_path": workspace_root
        / "codex_skills"
        / "ai4s-paper-core"
        / "SKILL.md",
        "workspace_evidence_skill_path": workspace_root
        / "codex_skills"
        / "ai4s-paper-core"
        / "SKILL.md",
        "workspace_pdf_review_skill_path": workspace_root
        / "codex_skills"
        / "ai4s-paper-pdf-review"
        / "SKILL.md",
        "workspace_pdf_review_bundle_path": Path(
            workspace_stage_paths["pdf_review_bundle_path"]
        ).resolve(),
        "workspace_codex_home_dir": workspace_reviewer_dir / DOCKER_CODEX_HOME_DIRNAME,
        "workspace_manifest_path": workspace_root / "workspace_manifest.json",
    }


def _project_dir_from_reviewer_inputs_path(reviewer_inputs_path: Path) -> Path:
    path = Path(reviewer_inputs_path)
    if path.name != "paper_codex_reviewer_inputs.json":
        return Path("")
    if path.parent.name != "reviewer":
        return Path("")
    route_dir = path.parent.parent
    if route_dir.name != "codex_route":
        return Path("")
    return route_dir.parent


def _build_reviewer_workspace_copy(project_dir: Path) -> dict[str, Any]:
    workspace_paths = _reviewer_workspace_paths(project_dir)
    manifest = build_paper_codex_workspace_copy(
        workspace_root=workspace_paths["workspace_root"],
        project_dir=project_dir,
        project_relative_paths=REVIEWER_PROJECT_COPY_RELATIVE_PATHS,
        repo_root=REPO_ROOT,
        repo_relative_paths=REVIEWER_REPO_COPY_RELATIVE_PATHS,
        project_placeholder_dirs=REVIEWER_PROJECT_PLACEHOLDER_DIRS,
        role=REVIEWER_WORKSPACE_ROLE,
    )
    workspace_paths = apply_paper_codex_workspace_manifest_paths(
        workspace_paths,
        manifest,
    )
    rewrite_json_file_paths_in_place(
        workspace_paths["workspace_package_dir"]
        / "codex_route"
        / "render"
        / "render_manifest.json",
        source_root=project_dir,
        destination_root=workspace_paths["workspace_package_dir"],
    )
    rewrite_json_file_paths_in_place(
        workspace_paths["workspace_package_dir"]
        / "codex_route"
        / "render"
        / "page_summaries.json",
        source_root=project_dir,
        destination_root=workspace_paths["workspace_package_dir"],
    )
    result = {**workspace_paths}
    result.update(
        {
            "schema_version": REVIEWER_WORKSPACE_MANIFEST_SCHEMA_VERSION,
            "role": REVIEWER_WORKSPACE_ROLE,
            "visible_root_entries": list(manifest.get("visible_root_entries", [])),
            "copied_project_relative_paths": list(
                manifest.get("copied_project_relative_paths", [])
            ),
            "copied_repo_relative_paths": list(
                manifest.get("copied_repo_relative_paths", [])
            ),
            "workspace_manifest_path": manifest.get(
                "workspace_manifest_path",
                str(workspace_paths["workspace_manifest_path"]),
            ),
        }
    )
    return result


def _build_reviewer_inputs(project_dir: Path) -> dict[str, Any]:
    paths = _route_paths(project_dir)
    render_manifest = _read_json(paths["render_manifest_path"])
    review_input_hashes = _review_input_artifact_hashes(
        render_manifest_path=paths["render_manifest_path"],
        render_pdf_path=paths["render_pdf_path"],
        render_page_summaries_path=paths["render_page_summaries_path"],
    )
    page_structure = _estimate_main_and_appendix_page_counts(render_manifest)
    stage_paths = build_paper_stage_paths(project_dir)
    paper_context = _read_json(stage_paths["paper_context_compact_path"])
    figure_inventory = _read_json(stage_paths["figure_inventory_path"])
    constraint_profile = _read_json(stage_paths["constraint_profile_path"])
    research_packet = _read_json(project_dir / "research_packet.json")
    if not paper_context:
        paper_context = {
            "paper_title": str(research_packet.get("paper_title", "") or "").strip()
        }
    if not figure_inventory:
        figure_inventory = {
            "main_figures": [],
            "appendix_figures": [],
        }
    if not constraint_profile:
        constraint_profile = (
            research_packet.get("constraints", {})
            if isinstance(research_packet.get("constraints", {}), dict)
            else {}
        )
    constraints = (
        constraint_profile
        if isinstance(constraint_profile, dict)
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
    main_page_constraint = str(
        constraints.get("main_text_page_constraint", "hard") or "hard"
    ).strip().lower() or "hard"
    pdf_review_context = {
        "schema_version": "paper_stage_pdf_review_context_v1",
        "expected_main_page_count": expected_main_page_count,
        "main_page_policy": main_page_policy,
        "main_text_page_count_estimate": int(
            page_structure.get("main_text_page_count_estimate", page_structure["main_page_count_estimate"])
        ),
        "references_start_page_estimate": int(
            page_structure.get("references_start_page_estimate", 0)
        ),
        "references_start_is_page_top": int(
            bool(page_structure.get("references_start_is_page_top", 0))
        ),
        "backmatter_start_page_estimate": int(
            page_structure.get("backmatter_start_page_estimate", 0)
        ),
        "appendix_start_expectation": int(page_structure["appendix_start_page_estimate"]),
        "required_main_figures": _normalize_string_list(
            figure_inventory.get("main_figures", [])
        ),
        "forbidden_layout_patterns": [
            "main_text_page_budget_mismatch",
            "references_start_window_violation",
            "appendix_leaks_into_main_budget",
            "missing_required_main_figure",
        ],
        "section_order": ["abstract", "introduction", "related_work", "methodology", "experiments", "conclusion"],
        "paper_title": str(paper_context.get("paper_title", "") or "").strip(),
    }
    paths["pdf_review_context_path"].parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(
        paths["pdf_review_context_path"],
        pdf_review_context,
        ensure_ascii=False,
        indent=2,
    )
    visible_input_paths = _unique_path_list(
        [
            paths["render_manifest_path"],
            paths["render_pdf_path"],
            paths["render_page_summaries_path"],
            paths["pdf_review_context_path"],
        ]
    )
    visible_output_paths = _unique_path_list(
        [
            paths["review_verdict_path"],
            paths["review_issue_packet_path"],
        ]
    )
    return {
        "schema_version": REVIEWER_INPUTS_SCHEMA_VERSION,
        "route_name": "codex_skills",
        "review_mode": "read_only",
        "render_manifest_path": str(paths["render_manifest_path"]),
        "render_pdf_path": str(paths["render_pdf_path"]),
        "render_page_summaries_path": str(paths["render_page_summaries_path"]),
        "pdf_review_context_path": str(paths["pdf_review_context_path"]),
        "expected_main_page_count": expected_main_page_count,
        "main_page_policy": main_page_policy,
        "main_page_constraint": main_page_constraint,
        "main_page_count_estimate": int(
            page_structure.get("main_text_page_count_estimate", page_structure["main_page_count_estimate"])
        ),
        "main_text_page_count_estimate": int(
            page_structure.get("main_text_page_count_estimate", page_structure["main_page_count_estimate"])
        ),
        "pre_appendix_page_count_estimate": int(
            page_structure.get("pre_appendix_page_count_estimate", 0)
        ),
        "references_start_page_estimate": int(
            page_structure.get("references_start_page_estimate", 0)
        ),
        "references_start_is_page_top": int(
            bool(page_structure.get("references_start_is_page_top", 0))
        ),
        "backmatter_start_page_estimate": int(
            page_structure.get("backmatter_start_page_estimate", 0)
        ),
        "appendix_page_count_estimate": int(page_structure["appendix_page_count_estimate"]),
        "appendix_start_page_estimate": int(page_structure["appendix_start_page_estimate"]),
        "visible_input_paths": visible_input_paths,
        "visible_output_paths": visible_output_paths,
        "review_verdict_output_path": str(paths["review_verdict_path"]),
        "review_issue_packet_output_path": str(paths["review_issue_packet_path"]),
        "render_page_count": int(render_manifest.get("page_count", 0) or 0),
        "render_manifest_sha256": review_input_hashes["render_manifest_sha256"],
        "render_pdf_sha256": review_input_hashes["render_pdf_sha256"],
        "render_page_summaries_sha256": review_input_hashes[
            "render_page_summaries_sha256"
        ],
        "render_source_markdown_sha256": review_input_hashes[
            "render_source_markdown_sha256"
        ],
    }


def _build_prompt(
    *,
    reviewer_inputs_path: Path,
    output_schema_path: Path,
    core_skill_path: Path | str = CORE_SKILL_PATH,
    pdf_review_skill_path: Path | str = PDF_REVIEW_SKILL_PATH,
    reviewer_inputs: dict[str, Any] | None = None,
    evidence_skill_path: Path | str | None = None,
) -> str:
    if evidence_skill_path and not core_skill_path:
        core_skill_path = evidence_skill_path
    resolved_reviewer_inputs = (
        reviewer_inputs
        if isinstance(reviewer_inputs, dict)
        else _read_json(reviewer_inputs_path)
    )
    if not resolved_reviewer_inputs:
        derived_project_dir = _project_dir_from_reviewer_inputs_path(
            Path(reviewer_inputs_path)
        )
        if derived_project_dir.exists():
            resolved_reviewer_inputs = _build_reviewer_inputs(derived_project_dir)
    if not resolved_reviewer_inputs:
        raise RuntimeError(
            f"reviewer_inputs_missing_for_prompt: {reviewer_inputs_path}"
        )
    expected_main_page_count = int(
        resolved_reviewer_inputs.get(
            "expected_main_page_count",
            resolved_reviewer_inputs.get("render_page_count", 0),
        )
        or 0
    )
    main_page_policy = str(
        resolved_reviewer_inputs.get("main_page_policy", "exact") or "exact"
    ).strip().lower() or "exact"
    main_page_constraint = str(
        resolved_reviewer_inputs.get("main_page_constraint", "hard") or "hard"
    ).strip().lower() or "hard"
    if main_page_policy == "upper_bound":
        page_budget_guidance = (
            f"The main paper page budget is a {main_page_constraint} constraint: at most "
            f"{expected_main_page_count} page(s) before References/backmatter. "
            "References and appendix pages do not count toward that budget. "
            "A shorter main text is valid; only a rendered main text above the limit is blocking."
        )
    else:
        page_budget_guidance = (
            f"The main paper page budget is a {main_page_constraint} constraint: exactly "
            f"{expected_main_page_count} page(s) before References/backmatter. "
            "References and appendix pages do not count toward that budget; a page that contains "
            "main-text body before the References heading still counts as a main-text page. "
            f"References may therefore begin after body text on page {expected_main_page_count}, "
            f"or at the top of page {expected_main_page_count + 1}. "
            f"If References appears at the top of page {expected_main_page_count}, "
            f"or only partway through page {expected_main_page_count + 1}, treat that as a blocking "
            "page-budget/layout failure. "
            "If the rendered main text is shorter or longer than required, treat it as a blocking review issue."
        )
    return "\n".join(
        [
            "You are the independent PDF reviewer for the `codex_skills` paper route.",
            "",
            "Use these workspace-local skill instructions before reviewing, in the listed order:",
            f"- {core_skill_path}",
            f"- {pdf_review_skill_path}",
            "",
            "Read the PDF review bundle first:",
            f"- {reviewer_inputs_path}",
            "",
            "Then inspect only the files listed under `visible_input_paths` in that package.",
            "Treat every path outside `visible_input_paths` and `visible_output_paths` as out of scope.",
            "",
            page_budget_guidance,
            "",
            "This is a strict read-only review.",
            "Do not modify any files.",
            "Return findings only through the declared JSON outputs.",
            "",
            "Your task:",
            "1. Return `review_verdict` as `pass` or `revise`.",
            "2. Return structured `issues` only with schema-approved enums.",
            "3. Use `status=open` and `verification_result=pending` for new issues unless the schema clearly requires another value.",
            "4. Use `severity=blocking` only when the issue should stop the route from advancing.",
            "5. Focus on final-paper quality: page budget, appendix organization, figure/readability problems, and any obvious visible overstatement in the rendered result.",
            "",
            "Return one final JSON object matching this schema path:",
            f"- {output_schema_path}",
        ]
    ).strip() + "\n"


def _normalized_review_output_status(parsed_output: Any) -> str:
    payload = parsed_output if isinstance(parsed_output, dict) else {}
    return str(payload.get("status", "") or "").strip().lower()


def _default_issue_id(index: int) -> str:
    return f"review_issue_{index}"


def _is_page_budget_issue(issue: Any) -> bool:
    payload = issue if isinstance(issue, dict) else {}
    issue_id = str(payload.get("issue_id", "") or "").strip().lower()
    category = str(payload.get("category", "") or "").strip().lower()
    title = str(payload.get("title", "") or "").strip().lower()
    detail = str(payload.get("detail", "") or "").strip().lower()
    if issue_id in {
        "issue_main_page_budget",
        "pdf-page-budget-main-underflow",
        "pdf-page-budget-main-overflow",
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


def _references_start_window_observation(
    *,
    expected_main_page_count: int,
    main_page_policy: str,
    references_start_page_estimate: int,
    references_start_is_page_top: bool,
) -> dict[str, Any]:
    if (
        str(main_page_policy or "").strip().lower() != "exact"
        or expected_main_page_count <= 0
        or references_start_page_estimate <= 0
    ):
        return {}
    if (
        references_start_page_estimate == expected_main_page_count
        and not references_start_is_page_top
    ) or (
        references_start_page_estimate == expected_main_page_count + 1
        and references_start_is_page_top
    ):
        return {
            "allowed": True,
            "detail": "",
            "page_numbers": [references_start_page_estimate],
        }

    expected = expected_main_page_count
    observed_page = references_start_page_estimate
    if observed_page < expected:
        detail = (
            f"References is first detected on page {observed_page}, earlier than the allowed "
            f"window for an exact {expected}-page main-text budget. References should begin "
            f"after body text on page {expected} or at the top of page {expected + 1}."
        )
    elif observed_page == expected and references_start_is_page_top:
        detail = (
            f"References appears at the top of page {expected}, which leaves only "
            f"{max(expected - 1, 0)} page(s) of body text before the heading. References "
            f"should begin after body text on page {expected} or at the top of page {expected + 1}."
        )
    elif observed_page == expected + 1 and not references_start_is_page_top:
        detail = (
            f"References begins partway through page {expected + 1}, so page {expected + 1} still "
            f"contains main-text body before the heading. References should begin after body text "
            f"on page {expected} or at the top of page {expected + 1}."
        )
    else:
        detail = (
            f"References is first detected on page {observed_page}, later than the allowed window "
            f"for an exact {expected}-page main-text budget. References should begin after body "
            f"text on page {expected} or at the top of page {expected + 1}."
        )
    return {
        "allowed": False,
        "detail": detail,
        "page_numbers": [observed_page],
    }


def _page_budget_issue_detail(
    *,
    expected_main_page_count: int,
    actual_main_page_count: int,
    main_page_policy: str,
    references_window: dict[str, Any] | None = None,
) -> str:
    references_payload = references_window if isinstance(references_window, dict) else {}
    policy = str(main_page_policy or "exact").strip().lower() or "exact"
    if policy == "upper_bound":
        return (
            f"The rendered main paper is estimated at {actual_main_page_count} page(s) "
            "before References/backmatter, "
            f"but the package allows at most {expected_main_page_count}. "
            "Compress the main text before References/backmatter; references and appendix pages do not count."
        )
    if str(references_payload.get("detail", "") or "").strip():
        return (
            f"The rendered main paper is estimated at {actual_main_page_count} page(s) before "
            f"References/backmatter. The exact {expected_main_page_count}-page main-text "
            f"constraint is still violated. {str(references_payload.get('detail', '') or '').strip()} "
            "A page with body text before the References heading counts as a main-text page; "
            "references and appendix pages do not count."
        ).strip()
    return (
        f"The rendered main paper is estimated at {actual_main_page_count} page(s) "
        "before References/backmatter, "
        f"but the package requires exactly {expected_main_page_count}. "
        "Expand or compress the main text before References/backmatter; references and appendix "
        "pages do not count, but a page with body text before the References heading counts as "
        "a main-text page."
    )


def _normalize_issue(issue: Any, index: int) -> dict[str, Any]:
    payload = issue if isinstance(issue, dict) else {}
    issue_id = str(payload.get("issue_id", "") or "").strip() or _default_issue_id(index)
    status = str(payload.get("status", "") or "").strip().lower()
    if status not in ISSUE_STATUS_VALUES:
        status = "open"
    severity = str(payload.get("severity", "") or "").strip().lower()
    if severity not in ISSUE_SEVERITY_VALUES:
        severity = "major"
    category = str(payload.get("category", "") or "").strip().lower()
    if category not in ISSUE_CATEGORY_VALUES:
        category = "schema_sync"
    required_action = str(payload.get("required_action", "") or "").strip().lower()
    if required_action not in ISSUE_ACTION_VALUES:
        required_action = "add_support"
    verification_result = str(payload.get("verification_result", "") or "").strip().lower()
    if verification_result not in VERIFICATION_RESULT_VALUES:
        verification_result = "pending"
    normalized = {
        "issue_id": issue_id,
        "status": status,
        "severity": severity,
        "category": category,
        "title": str(payload.get("title", "") or "").strip() or issue_id,
        "detail": str(payload.get("detail", "") or "").strip() or "No detail provided.",
        "required_action": required_action,
        "section_id": str(payload.get("section_id", "") or "").strip(),
        "sentence_ids": _normalize_string_list(payload.get("sentence_ids", [])),
        "page_numbers": [
            int(page_number)
            for page_number in (payload.get("page_numbers", []) if isinstance(payload.get("page_numbers", []), list) else [])
            if isinstance(page_number, int) and page_number >= 1
        ],
        "claim_ids": _normalize_string_list(payload.get("claim_ids", [])),
        "evidence_ids": _normalize_string_list(payload.get("evidence_ids", [])),
        "figure_ids": _normalize_string_list(payload.get("figure_ids", [])),
        "citation_ids": _normalize_string_list(payload.get("citation_ids", [])),
        "verification_result": verification_result,
    }
    return normalized


def _snapshot_read_only_artifacts(project_dir: Path) -> dict[str, str]:
    paths = _route_paths(project_dir)
    tracked_paths = [
        paths["paper_output_path"],
        paths["render_manifest_path"],
        paths["render_pdf_path"],
        paths["render_page_summaries_path"],
    ]
    render_page_images_dir = paths["render_page_images_dir"]
    if render_page_images_dir.exists():
        tracked_paths.extend(
            sorted(
                path
                for path in render_page_images_dir.glob("*")
                if path.is_file()
            )
        )
    snapshot: dict[str, str] = {}
    for path in tracked_paths:
        if path.exists() and path.is_file():
            snapshot[str(path)] = _sha256_file(path)
    return snapshot


def _materialize_reviewer_outputs(
    *,
    project_dir: Path,
    reviewer_inputs: dict[str, Any],
    parsed_output: dict[str, Any],
    expected_read_only_snapshot: dict[str, str] | None = None,
) -> dict[str, Any]:
    verdict_path = Path(
        str(reviewer_inputs.get("review_verdict_output_path", "") or "")
    ).resolve()
    issue_packet_path = Path(
        str(reviewer_inputs.get("review_issue_packet_output_path", "") or "")
    ).resolve()
    baseline_snapshot = dict(
        expected_read_only_snapshot or _snapshot_read_only_artifacts(project_dir)
    )
    expected_review_input_hashes = _expected_review_input_hashes(reviewer_inputs)
    current_review_input_hashes = _review_input_artifact_hashes(
        render_manifest_path=Path(
            str(reviewer_inputs.get("render_manifest_path", "") or "")
        ).resolve(),
        render_pdf_path=Path(str(reviewer_inputs.get("render_pdf_path", "") or "")).resolve(),
        render_page_summaries_path=Path(
            str(reviewer_inputs.get("render_page_summaries_path", "") or "")
        ).resolve(),
    )
    review_input_hashes_match = _review_input_hashes_match(
        expected_hashes=expected_review_input_hashes,
        current_hashes=current_review_input_hashes,
    )

    normalized_issues = [
        _normalize_issue(issue, index)
        for index, issue in enumerate(
            parsed_output.get("issues", []) if isinstance(parsed_output.get("issues", []), list) else [],
            start=1,
        )
    ]
    expected_main_page_count = int(
        reviewer_inputs.get("expected_main_page_count", reviewer_inputs.get("render_page_count", 0))
        or 0
    )
    main_page_policy = str(
        reviewer_inputs.get("main_page_policy", "exact") or "exact"
    ).strip().lower() or "exact"
    main_page_constraint = str(
        reviewer_inputs.get("main_page_constraint", "hard") or "hard"
    ).strip().lower() or "hard"
    actual_main_page_count = int(
        reviewer_inputs.get(
            "main_text_page_count_estimate",
            reviewer_inputs.get("main_page_count_estimate", reviewer_inputs.get("render_page_count", 0)),
        )
        or 0
    )
    references_start_page_estimate = int(
        reviewer_inputs.get("references_start_page_estimate", 0) or 0
    )
    references_start_is_page_top = bool(
        reviewer_inputs.get("references_start_is_page_top", 0)
    )
    references_window = _references_start_window_observation(
        expected_main_page_count=expected_main_page_count,
        main_page_policy=main_page_policy,
        references_start_page_estimate=references_start_page_estimate,
        references_start_is_page_top=references_start_is_page_top,
    )
    references_window_invalid = bool(
        references_window and not bool(references_window.get("allowed", False))
    )
    for issue in normalized_issues:
        if not _is_page_budget_issue(issue):
            continue
        issue["category"] = "layout"
        issue["severity"] = "blocking"
        issue["required_action"] = "layout_patch"
        if references_window_invalid:
            detail_text = str(issue.get("detail", "") or "").strip()
            references_detail = str(references_window.get("detail", "") or "").strip()
            if references_detail and references_detail.lower() not in detail_text.lower():
                issue["detail"] = (
                    f"{detail_text} {references_detail}".strip()
                    if detail_text
                    else references_detail
                )
    if main_page_policy == "upper_bound":
        page_budget_mismatch = (
            expected_main_page_count > 0
            and actual_main_page_count > expected_main_page_count
        )
    else:
        page_budget_mismatch = (
            main_page_policy == "exact"
            and expected_main_page_count > 0
            and (
                actual_main_page_count != expected_main_page_count
                or references_window_invalid
            )
        )
    if page_budget_mismatch and not any(
        _is_page_budget_issue(issue)
        for issue in normalized_issues
        if isinstance(issue, dict)
    ):
        policy_phrase = "at most" if main_page_policy == "upper_bound" else "exactly"
        action_phrase = (
            "Compress the main text before References/backmatter; references and appendix pages do not count."
            if main_page_policy == "upper_bound"
            else (
                "Expand or compress the main text before References/backmatter; references and appendix pages do not count, "
                "but a page with body text before the References heading counts as main text."
            )
        )
        normalized_issues.append(
            {
                "issue_id": "issue_main_page_budget",
                "status": "open",
                "severity": "blocking",
                "category": "layout",
                "title": f"Main paper must be {policy_phrase} {expected_main_page_count} pages",
                "detail": _page_budget_issue_detail(
                    expected_main_page_count=expected_main_page_count,
                    actual_main_page_count=actual_main_page_count,
                    main_page_policy=main_page_policy,
                    references_window=references_window,
                ),
                "required_action": "layout_patch",
                "section_id": "Main Paper",
                "sentence_ids": [],
                "page_numbers": (
                    references_window.get("page_numbers", [])
                    if isinstance(references_window, dict)
                    else []
                ),
                "claim_ids": [],
                "evidence_ids": [],
                "figure_ids": [],
                "citation_ids": [],
                "verification_result": "pending",
            }
        )
    blocking_issue_ids = [
        issue["issue_id"]
        for issue in normalized_issues
        if issue.get("severity") == "blocking" and issue.get("status") != "fixed"
    ]
    review_verdict = str(parsed_output.get("review_verdict", "") or "").strip().lower()
    if review_verdict not in {"pass", "revise"}:
        review_verdict = "revise" if blocking_issue_ids or normalized_issues else "pass"
    if blocking_issue_ids and review_verdict == "pass":
        review_verdict = "revise"

    issue_packet_payload = {
        "schema_version": REVIEW_ISSUE_PACKET_SCHEMA_VERSION,
        "route_name": str(parsed_output.get("route_name", "") or "codex_skills").strip() or "codex_skills",
        "review_verdict": review_verdict,
        "summary": str(parsed_output.get("summary", "") or "").strip(),
        "issue_count": len(normalized_issues),
        "blocking_issue_count": len(blocking_issue_ids),
        "blocking_issue_ids": blocking_issue_ids,
        "inspected_artifacts": _normalize_string_list(parsed_output.get("inspected_artifacts", [])),
        "remaining_risks": _normalize_string_list(parsed_output.get("remaining_risks", [])),
        "issues": normalized_issues,
        "page_budget": {
            "constraint": main_page_constraint,
            "policy": main_page_policy,
            "expected_main_page_count": expected_main_page_count,
            "actual_main_page_count": actual_main_page_count,
            "references_start_page_estimate": int(
                reviewer_inputs.get("references_start_page_estimate", 0) or 0
            ),
            "references_start_is_page_top": int(bool(references_start_is_page_top)),
            "backmatter_start_page_estimate": int(
                reviewer_inputs.get("backmatter_start_page_estimate", 0) or 0
            ),
            "appendix_start_page_estimate": int(
                reviewer_inputs.get("appendix_start_page_estimate", 0) or 0
            ),
            "page_budget_mismatch": page_budget_mismatch,
            "references_start_window_valid": not references_window_invalid,
        },
    }
    verdict_payload = {
        "schema_version": REVIEW_VERDICT_SCHEMA_VERSION,
        "route_name": issue_packet_payload["route_name"],
        "review_verdict": review_verdict,
        "summary": issue_packet_payload["summary"],
        "issue_count": len(normalized_issues),
        "blocking_issue_count": len(blocking_issue_ids),
        "blocking_issue_ids": blocking_issue_ids,
        "reviewed_render_artifact_hashes": current_review_input_hashes,
    }
    issue_packet_payload["reviewed_render_artifact_hashes"] = current_review_input_hashes

    verdict_path.parent.mkdir(parents=True, exist_ok=True)
    issue_packet_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(verdict_path, verdict_payload, ensure_ascii=False, indent=2)
    atomic_write_json(issue_packet_path, issue_packet_payload, ensure_ascii=False, indent=2)

    after_snapshot = _snapshot_read_only_artifacts(project_dir)
    read_only_artifacts_unchanged = baseline_snapshot == after_snapshot
    path_mismatch = {
        "review_verdict_output_path_matches": str(parsed_output.get("review_verdict_output_path", "") or "").strip()
        == str(verdict_path),
        "review_issue_packet_output_path_matches": str(parsed_output.get("review_issue_packet_output_path", "") or "").strip()
        == str(issue_packet_path),
    }
    return {
        "success": bool(
            verdict_path.exists()
            and issue_packet_path.exists()
            and read_only_artifacts_unchanged
            and review_input_hashes_match
        ),
        "review_verdict": review_verdict,
        "review_verdict_path": str(verdict_path),
        "review_issue_packet_path": str(issue_packet_path),
        "issue_count": len(normalized_issues),
        "blocking_issue_count": len(blocking_issue_ids),
        "blocking_issue_ids": blocking_issue_ids,
        "read_only_artifacts_unchanged": read_only_artifacts_unchanged,
        "review_input_hashes_match": review_input_hashes_match,
        "expected_review_input_hashes": expected_review_input_hashes,
        "current_review_input_hashes": current_review_input_hashes,
        "parsed_output_status": _normalized_review_output_status(parsed_output),
        "path_mismatch": path_mismatch,
    }


def _write_status(path: Path, payload: dict[str, Any]) -> None:
    atomic_write_json(path, payload, ensure_ascii=False, indent=2)


def _copy_text_artifact(source_path: Path, destination_path: Path) -> None:
    if not source_path.exists() or not source_path.is_file():
        return
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(
        destination_path,
        source_path.read_text(encoding="utf-8"),
        encoding="utf-8",
    )


def _translate_json_artifact_to_project(
    *,
    source_path: Path,
    destination_path: Path,
    source_root: str,
    destination_root: Path,
) -> dict[str, Any]:
    payload = _read_json(source_path)
    if not payload:
        return {}
    translated_payload = rewrite_project_payload_paths_for_host_root(
        payload,
        source_root=source_root,
        destination_root=destination_root,
    )
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(
        destination_path,
        translated_payload,
        ensure_ascii=False,
        indent=2,
    )
    return translated_payload if isinstance(translated_payload, dict) else {}


def _normalize_execution_backend(value: Any) -> str:
    normalized = str(value or "cli").strip().lower() or "cli"
    if normalized not in {"cli", "docker"}:
        return "cli"
    return normalized


def _clear_previous_execution_artifacts(*paths: Path | None) -> None:
    for path in paths:
        if not isinstance(path, Path):
            continue
        try:
            path.unlink(missing_ok=True)
        except OSError:
            continue
        warnings_path = path.with_name("stderr_warnings.txt")
        try:
            warnings_path.unlink(missing_ok=True)
        except OSError:
            continue


def _build_reviewer_docker_mount_plan(workspace_root: Path) -> dict[str, Any]:
    resolved_workspace_root = Path(workspace_root).resolve()
    workspace_package_dir = resolved_workspace_root / SANITIZED_PACKAGE_DIRNAME
    workspace_reviewer_dir = workspace_package_dir / "codex_route" / "reviewer"
    return build_scoped_mount_plan(
        project_root=resolved_workspace_root,
        writable_paths=[workspace_reviewer_dir],
        read_only_paths=[
            workspace_package_dir,
            resolved_workspace_root / "resources",
            resolved_workspace_root / "codex_skills",
        ],
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project-dir", required=True)
    parser.add_argument("--status-path", required=True)
    parser.add_argument("--codex-binary", default="codex")
    parser.add_argument("--model", default="")
    parser.add_argument("--timeout-seconds", type=int, default=900)
    parser.add_argument("--sandbox", default=REVIEWER_SANDBOX)
    parser.add_argument("--execution-backend", default="cli")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    project_dir = Path(args.project_dir).resolve()
    status_path = Path(args.status_path).resolve()
    paths = _route_paths(project_dir)
    for key in (
        "route_dir",
        "draft_dir",
        "reviewer_dir",
        "render_dir",
        "reports_dir",
    ):
        paths[key].mkdir(parents=True, exist_ok=True)

    reviewer_inputs_path = paths["reviewer_inputs_path"]
    reviewer_prompt_path = paths["reviewer_prompt_path"]
    output_schema_path = DEFAULT_SCHEMA_PATH.resolve()
    enforced_sandbox = REVIEWER_SANDBOX
    execution_backend = _normalize_execution_backend(args.execution_backend)

    status_payload: dict[str, Any] = {
        "schema_version": "paper_codex_reviewer_status_v1",
        "route_name": "codex_skills",
        "project_dir": str(project_dir),
        "reviewer_dir": str(paths["reviewer_dir"]),
        "render_dir": str(paths["render_dir"]),
        "status_path": str(status_path),
        "reviewer_inputs_path": str(reviewer_inputs_path),
        "reviewer_prompt_path": str(reviewer_prompt_path),
        "output_schema_path": str(output_schema_path),
        "final_output_path": str(paths["reviewer_final_output_path"]),
        "parsed_output_path": str(paths["reviewer_parsed_output_path"]),
        "stdout_path": str(paths["reviewer_stdout_path"]),
        "stderr_path": str(paths["reviewer_stderr_path"]),
        "events_output_path": str(paths["reviewer_events_path"]),
        "review_verdict_path": str(paths["review_verdict_path"]),
        "review_issue_packet_path": str(paths["review_issue_packet_path"]),
        "sandbox": enforced_sandbox,
        "execution_backend": execution_backend,
        "success": False,
        "reason": "",
        "parsed_output": {},
        "cli_validation": {},
        "docker_execution": {},
        "reviewer_contract": {},
        "workspace_copy": {},
        "dry_run": bool(args.dry_run),
    }
    read_only_snapshot_before_execution: dict[str, str] = {}

    try:
        if not bool(args.dry_run):
            _clear_previous_execution_artifacts(
                paths["reviewer_final_output_path"],
                paths["reviewer_parsed_output_path"],
                paths["reviewer_stdout_path"],
                paths["reviewer_stderr_path"],
                paths["reviewer_events_path"],
            )
        reviewer_workspace = _build_reviewer_workspace_copy(project_dir)
        workspace_root = Path(str(reviewer_workspace["workspace_root"])).resolve()
        workspace_package_dir = Path(
            str(reviewer_workspace["workspace_package_dir"])
        ).resolve()
        workspace_reviewer_dir = Path(
            str(reviewer_workspace["workspace_reviewer_dir"])
        ).resolve()
        workspace_reviewer_inputs_path = Path(
            str(reviewer_workspace["workspace_reviewer_inputs_path"])
        ).resolve()
        workspace_reviewer_prompt_path = Path(
            str(reviewer_workspace["workspace_reviewer_prompt_path"])
        ).resolve()
        workspace_final_output_path = Path(
            str(reviewer_workspace["workspace_final_output_path"])
        ).resolve()
        workspace_parsed_output_path = Path(
            str(reviewer_workspace["workspace_parsed_output_path"])
        ).resolve()
        workspace_stdout_path = Path(
            str(reviewer_workspace["workspace_stdout_path"])
        ).resolve()
        workspace_stderr_path = Path(
            str(reviewer_workspace["workspace_stderr_path"])
        ).resolve()
        workspace_events_path = Path(
            str(reviewer_workspace["workspace_events_path"])
        ).resolve()
        workspace_output_schema_path = Path(
            str(reviewer_workspace["workspace_output_schema_path"])
        ).resolve()
        workspace_core_skill_path = Path(
            str(reviewer_workspace["workspace_core_skill_path"])
        ).resolve()
        workspace_pdf_review_skill_path = Path(
            str(reviewer_workspace["workspace_pdf_review_skill_path"])
        ).resolve()
        workspace_pdf_review_bundle_path = Path(
            str(reviewer_workspace["workspace_pdf_review_bundle_path"])
        ).resolve()
        workspace_codex_home_dir = Path(
            str(reviewer_workspace["workspace_codex_home_dir"])
        ).resolve()
        status_payload["workspace_copy"] = {
            "schema_version": REVIEWER_WORKSPACE_MANIFEST_SCHEMA_VERSION,
            "role": REVIEWER_WORKSPACE_ROLE,
            "workspace_root": str(workspace_root),
            "workspace_package_dir": str(workspace_package_dir),
            "workspace_manifest_path": str(
                reviewer_workspace.get("workspace_manifest_path", "")
            ),
            "visible_root_entries": list(
                reviewer_workspace.get("visible_root_entries", [])
            ),
            "copied_project_relative_paths": list(
                reviewer_workspace.get("copied_project_relative_paths", [])
            ),
            "copied_repo_relative_paths": list(
                reviewer_workspace.get("copied_repo_relative_paths", [])
            ),
        }
        reviewer_inputs = _build_reviewer_inputs(project_dir)
        workspace_reviewer_inputs = _build_reviewer_inputs(workspace_package_dir)
        if execution_backend == "docker":
            reviewer_inputs_for_execution = rewrite_project_payload_paths_for_container(
                workspace_reviewer_inputs,
                project_root=workspace_root,
            )
            atomic_write_json(
                workspace_pdf_review_bundle_path,
                reviewer_inputs_for_execution,
                ensure_ascii=False,
                indent=2,
            )
            atomic_write_json(
                paths["pdf_review_bundle_path"],
                reviewer_inputs,
                ensure_ascii=False,
                indent=2,
            )
            atomic_write_json(
                workspace_reviewer_inputs_path,
                reviewer_inputs_for_execution,
                ensure_ascii=False,
                indent=2,
            )
            atomic_write_json(
                reviewer_inputs_path,
                reviewer_inputs_for_execution,
                ensure_ascii=False,
                indent=2,
            )
            prompt_reviewer_inputs_path = host_path_to_container_path(
                workspace_pdf_review_bundle_path,
                project_root=workspace_root,
            )
            prompt_output_schema_path = host_path_to_container_path(
                workspace_output_schema_path,
                project_root=workspace_root,
            )
            prompt_core_skill_path = host_path_to_container_path(
                workspace_core_skill_path,
                project_root=workspace_root,
            )
            prompt_pdf_review_skill_path = host_path_to_container_path(
                workspace_pdf_review_skill_path,
                project_root=workspace_root,
            )
            translated_source_root = host_path_to_container_path(
                workspace_package_dir,
                project_root=workspace_root,
            )
        else:
            atomic_write_json(
                workspace_pdf_review_bundle_path,
                workspace_reviewer_inputs,
                ensure_ascii=False,
                indent=2,
            )
            atomic_write_json(
                paths["pdf_review_bundle_path"],
                reviewer_inputs,
                ensure_ascii=False,
                indent=2,
            )
            atomic_write_json(
                workspace_reviewer_inputs_path,
                workspace_reviewer_inputs,
                ensure_ascii=False,
                indent=2,
            )
            atomic_write_json(
                reviewer_inputs_path,
                workspace_reviewer_inputs,
                ensure_ascii=False,
                indent=2,
            )
            prompt_reviewer_inputs_path = workspace_pdf_review_bundle_path
            prompt_output_schema_path = workspace_output_schema_path
            prompt_core_skill_path = workspace_core_skill_path
            prompt_pdf_review_skill_path = workspace_pdf_review_skill_path
            translated_source_root = str(workspace_package_dir)
        prompt_text = _build_prompt(
            reviewer_inputs_path=prompt_reviewer_inputs_path,
            output_schema_path=prompt_output_schema_path,
            core_skill_path=prompt_core_skill_path,
            pdf_review_skill_path=prompt_pdf_review_skill_path,
            reviewer_inputs=workspace_reviewer_inputs,
        )
        atomic_write_text(
            workspace_reviewer_prompt_path,
            prompt_text,
            encoding="utf-8",
        )
        atomic_write_text(reviewer_prompt_path, prompt_text, encoding="utf-8")

        runner = CodexCliRunner(binary_parts=[str(args.codex_binary or "codex")])
        read_only_snapshot_before_execution = _snapshot_read_only_artifacts(project_dir)
        if execution_backend == "docker":
            docker_execution = run_codex_exec_via_docker(
                prompt=prompt_text,
                project_root=workspace_root,
                working_dir=workspace_reviewer_dir,
                output_schema_path=workspace_output_schema_path,
                final_output_path=workspace_final_output_path,
                sandbox=DOCKER_REVIEWER_EXECUTION_SANDBOX,
                model=str(args.model or "").strip() or None,
                timeout_seconds=max(60, int(args.timeout_seconds)),
                stdout_path=workspace_stdout_path,
                stderr_path=workspace_stderr_path,
                events_output_path=workspace_events_path,
                codex_home_dir=workspace_codex_home_dir,
                mount_plan=_build_reviewer_docker_mount_plan(workspace_root),
                dry_run=bool(args.dry_run),
            )
            status_payload["docker_execution"] = docker_execution
            if bool(args.dry_run):
                cli_validation = {
                    "schema_valid": False,
                    "validation_error": "",
                    "final_output_present": False,
                    "execution_status": "dry_run",
                }
            else:
                cli_validation = runner.validate_existing_output(
                    output_schema_path=workspace_output_schema_path,
                    final_output_path=workspace_final_output_path,
                    parsed_output_path=workspace_parsed_output_path,
                )
                docker_result = (
                    docker_execution.get("docker_result", {})
                    if isinstance(docker_execution.get("docker_result", {}), dict)
                    else {}
                )
                if (
                    not bool(cli_validation.get("schema_valid", False))
                    and not bool(cli_validation.get("final_output_present", False))
                ):
                    recovery_result = runner.recover_output_from_streams(
                        output_schema_path=workspace_output_schema_path,
                        final_output_path=workspace_final_output_path,
                        parsed_output_path=workspace_parsed_output_path,
                        events_output_path=workspace_events_path,
                        stdout_path=workspace_stdout_path,
                    )
                    if recovery_result.get("recovered", False):
                        cli_validation = recovery_result
                    else:
                        docker_execution_status = str(
                            docker_result.get("execution_status", "") or "failed"
                        ).strip() or "failed"
                        cli_validation["execution_status"] = docker_execution_status
                        cli_validation["validation_error"] = (
                            f"docker_exec_{docker_execution_status}"
                        )
        else:
            cli_validation = runner.run_exec(
                prompt=prompt_text,
                working_dir=workspace_reviewer_dir,
                output_schema_path=workspace_output_schema_path,
                final_output_path=workspace_final_output_path,
                sandbox=enforced_sandbox,
                model=str(args.model or "").strip() or None,
                timeout_seconds=max(60, int(args.timeout_seconds)),
                events_output_path=workspace_events_path,
                stdout_path=workspace_stdout_path,
                stderr_path=workspace_stderr_path,
                parsed_output_path=workspace_parsed_output_path,
                dry_run=bool(args.dry_run),
            )
        status_payload["cli_validation"] = cli_validation
        _copy_text_artifact(workspace_stdout_path, paths["reviewer_stdout_path"])
        _copy_text_artifact(workspace_stderr_path, paths["reviewer_stderr_path"])
        _copy_text_artifact(workspace_events_path, paths["reviewer_events_path"])
        _translate_json_artifact_to_project(
            source_path=workspace_final_output_path,
            destination_path=paths["reviewer_final_output_path"],
            source_root=translated_source_root,
            destination_root=project_dir,
        )
        parsed_output = _translate_json_artifact_to_project(
            source_path=workspace_parsed_output_path,
            destination_path=paths["reviewer_parsed_output_path"],
            source_root=translated_source_root,
            destination_root=project_dir,
        )
        if not parsed_output:
            parsed_output = _read_json(paths["reviewer_parsed_output_path"])
        status_payload["parsed_output"] = parsed_output
        parsed_output_status = _normalized_review_output_status(parsed_output)
        status_payload["parsed_output_status"] = parsed_output_status

        reviewer_contract = {}
        if (
            bool(cli_validation.get("schema_valid", False))
            and parsed_output
            and parsed_output_status == "completed"
        ):
            reviewer_contract = _materialize_reviewer_outputs(
                project_dir=project_dir,
                reviewer_inputs=reviewer_inputs,
                parsed_output=parsed_output,
                expected_read_only_snapshot=read_only_snapshot_before_execution,
            )
        elif bool(cli_validation.get("schema_valid", False)) or parsed_output:
            reviewer_contract = {
                "success": False,
                "review_verdict_path": str(paths["review_verdict_path"]),
                "review_issue_packet_path": str(paths["review_issue_packet_path"]),
                "read_only_artifacts_unchanged": (
                    read_only_snapshot_before_execution
                    == _snapshot_read_only_artifacts(project_dir)
                ),
                "parsed_output_status": parsed_output_status,
            }
        status_payload["reviewer_contract"] = reviewer_contract
        status_payload["success"] = bool(
            cli_validation.get("schema_valid", False)
            and parsed_output_status == "completed"
            and reviewer_contract.get("success", False)
        )
        if status_payload["success"]:
            status_payload["reason"] = "codex_reviewer_completed"
        elif bool(args.dry_run):
            status_payload["reason"] = "codex_reviewer_dry_run"
        elif reviewer_contract and not reviewer_contract.get(
            "review_input_hashes_match", True
        ):
            status_payload["reason"] = "reviewer_render_inputs_changed"
        elif reviewer_contract and not reviewer_contract.get(
            "read_only_artifacts_unchanged", True
        ):
            status_payload["reason"] = "reviewer_read_only_artifacts_modified"
        elif (
            bool(cli_validation.get("schema_valid", False))
            and parsed_output_status
            and parsed_output_status != "completed"
        ):
            status_payload["reason"] = f"reviewer_output_status_{parsed_output_status}"
        elif reviewer_contract and not reviewer_contract.get("success", False):
            status_payload["reason"] = "reviewer_contract_validation_failed"
        else:
            status_payload["reason"] = str(
                cli_validation.get("validation_error", "")
                or cli_validation.get("execution_status", "")
                or "reviewer_output_missing"
            ).strip()
    except Exception:
        status_payload["reason"] = traceback.format_exc(limit=5)

    _write_status(status_path, status_payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
