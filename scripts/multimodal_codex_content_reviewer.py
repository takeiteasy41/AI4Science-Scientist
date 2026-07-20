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
from core.paper_stage_paths import build_paper_stage_paths


DEFAULT_SCHEMA_PATH = (
    REPO_ROOT / "resources" / "codex_schemas" / "paper_codex_content_reviewer_output_schema.json"
)
CORE_SKILL_PATH = REPO_ROOT / "codex_skills" / "ai4s-paper-core" / "SKILL.md"
CONTENT_REVIEW_SKILL_PATH = (
    REPO_ROOT / "codex_skills" / "ai4s-paper-content-review" / "SKILL.md"
)
CONTENT_REVIEW_INPUTS_SCHEMA_VERSION = "paper_stage_content_review_bundle_v1"
CONTENT_REVIEW_VERDICT_SCHEMA_VERSION = "paper_codex_content_review_verdict_v1"
CONTENT_REVIEW_ISSUE_PACKET_SCHEMA_VERSION = "paper_codex_content_review_issue_packet_v1"
CONTENT_REVIEWER_WORKSPACE_ROLE = "content_reviewer"
CONTENT_REVIEWER_WORKSPACE_MANIFEST_SCHEMA_VERSION = "paper_codex_workspace_manifest_v1"
DOCKER_CODEX_HOME_DIRNAME = "docker_codex_home"
DOCKER_CONTENT_REVIEW_EXECUTION_SANDBOX = "workspace-write"

ISSUE_STATUS_VALUES = {"open", "fixed", "partially_fixed", "stale"}
ISSUE_SEVERITY_VALUES = {"blocking", "major", "minor"}
ISSUE_CATEGORY_VALUES = {
    "unsupported_claim",
    "overstrong_claim",
    "evidence_underuse",
    "figure_text_mismatch",
    "citation_gap",
    "citation_misfit",
    "schema_sync",
}
ISSUE_ACTION_VALUES = {
    "downgrade_claim",
    "add_support",
    "remove_sentence",
    "fix_figure_reference",
    "mark_citation_gap",
}
VERIFICATION_RESULT_VALUES = {"pending", "pass", "fail"}

CONTENT_REVIEW_PROJECT_COPY_RELATIVE_PATHS = (
    "paper_stage",
    "paper_codex.md",
    "writeup_inputs/appendix_support.json",
    "writeup_inputs/appendix_brief.json",
    "codex_route/draft/claim_policy.json",
    "codex_route/draft/section_tasks.json",
    "codex_route/draft/sentence_manifest.json",
    "codex_route/draft/section_support_maps",
)
CONTENT_REVIEW_REPO_COPY_RELATIVE_PATHS = (
    "resources/codex_schemas/paper_codex_content_reviewer_output_schema.json",
    "codex_skills/ai4s-paper-core/SKILL.md",
    "codex_skills/ai4s-paper-content-review/SKILL.md",
)
CONTENT_REVIEW_PROJECT_PLACEHOLDER_DIRS = ()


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


def _normalize_string_list(values: Any) -> list[str]:
    if not isinstance(values, list):
        return []
    normalized: list[str] = []
    for value in values:
        text = str(value or "").strip()
        if text and text not in normalized:
            normalized.append(text)
    return normalized


def _normalize_section_id(value: Any) -> str:
    lowered = str(value or "").strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "abstract": "abstract",
        "introduction": "introduction",
        "related_work": "related_work",
        "relatedwork": "related_work",
        "methodology": "methodology",
        "methods": "methodology",
        "method": "methodology",
        "experiments": "experiments",
        "results": "experiments",
        "conclusion": "conclusion",
        "discussion": "conclusion",
    }
    return aliases.get(lowered, "")


def _normalize_free_text_for_match(value: Any) -> str:
    text = str(value or "").strip().lower()
    if not text:
        return ""
    text = re.sub(r"[\[\]()`\"']", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _content_review_paths(project_dir: Path) -> dict[str, Path]:
    stage_paths = build_paper_stage_paths(project_dir)
    reviews_dir = Path(stage_paths["reviews_dir"]).resolve()
    return {
        "paper_stage_paths": {key: Path(value).resolve() for key, value in stage_paths.items() if isinstance(value, Path)},
        "bundle_path": Path(stage_paths["content_review_bundle_path"]).resolve(),
        "verdict_path": Path(stage_paths["content_review_verdict_path"]).resolve(),
        "issue_packet_path": Path(stage_paths["content_review_issue_packet_path"]).resolve(),
        "reviews_dir": reviews_dir,
        "draft_dir": (project_dir / "codex_route" / "draft").resolve(),
    }


def _build_content_review_bundle(project_dir: Path) -> dict[str, Any]:
    paths = _content_review_paths(project_dir)
    stage_paths = paths["paper_stage_paths"]
    section_support_manifest_path = (
        project_dir / "codex_route" / "draft" / "section_support_maps" / "manifest.json"
    )
    appendix_support_path = project_dir / "writeup_inputs" / "appendix_support.json"
    appendix_brief_path = project_dir / "writeup_inputs" / "appendix_brief.json"
    visible_input_paths = [
        stage_paths["paper_plan_path"],
        project_dir / "paper_codex.md",
        project_dir / "codex_route" / "draft" / "claim_policy.json",
        project_dir / "codex_route" / "draft" / "sentence_manifest.json",
        section_support_manifest_path,
        stage_paths["paper_context_compact_path"],
        stage_paths["figure_inventory_path"],
        stage_paths["constraint_profile_path"],
        appendix_support_path,
        appendix_brief_path,
    ]
    section_support_manifest = _read_json(section_support_manifest_path)
    paper_draft_path = (project_dir / "paper_codex.md").resolve()
    support_map_paths = [
        str(section.get("path", "") or "").strip()
        for section in (
            section_support_manifest.get("sections", [])
            if isinstance(section_support_manifest.get("sections", []), list)
            else []
        )
        if isinstance(section, dict) and str(section.get("path", "") or "").strip()
    ]
    return {
        "schema_version": CONTENT_REVIEW_INPUTS_SCHEMA_VERSION,
        "role": "content_reviewer",
        "review_mode": "read_only",
        "paper_plan_path": str(stage_paths["paper_plan_path"]),
        "paper_draft_path": str(paper_draft_path),
        "paper_draft_sha256": _sha256_file(paper_draft_path),
        "claim_policy_path": str((project_dir / "codex_route" / "draft" / "claim_policy.json").resolve()),
        "sentence_manifest_path": str((project_dir / "codex_route" / "draft" / "sentence_manifest.json").resolve()),
        "section_support_manifest_path": str(section_support_manifest_path.resolve()),
        "section_support_map_paths": support_map_paths,
        "paper_context_compact_path": str(stage_paths["paper_context_compact_path"]),
        "figure_inventory_path": str(stage_paths["figure_inventory_path"]),
        "constraint_profile_path": str(stage_paths["constraint_profile_path"]),
        "appendix_support_path": str(appendix_support_path.resolve()),
        "appendix_brief_path": str(appendix_brief_path.resolve()),
        "visible_input_paths": [str(Path(path).resolve()) for path in visible_input_paths] + support_map_paths,
        "visible_output_paths": [
            str(paths["verdict_path"]),
            str(paths["issue_packet_path"]),
        ],
        "review_verdict_output_path": str(paths["verdict_path"]),
        "review_issue_packet_output_path": str(paths["issue_packet_path"]),
    }


def _build_workspace_paths(project_dir: Path) -> dict[str, Path]:
    layout = build_paper_codex_workspace_layout(
        route_dir=project_dir / "codex_route",
        role=CONTENT_REVIEWER_WORKSPACE_ROLE,
    )
    workspace_root = Path(str(layout["workspace_root"])).resolve()
    workspace_package_dir = Path(str(layout["workspace_package_dir"])).resolve()
    workspace_reviews_dir = workspace_package_dir / "paper_stage" / "reviews"
    return {
        "workspace_root": workspace_root,
        "workspace_package_dir": workspace_package_dir,
        "workspace_reviews_dir": workspace_reviews_dir,
        "workspace_bundle_path": workspace_package_dir / "paper_stage" / "bundles" / "content_review_bundle.json",
        "workspace_prompt_path": workspace_reviews_dir / "paper_codex_content_review_prompt.txt",
        "workspace_final_output_path": workspace_reviews_dir / "paper_codex_content_review_final.json",
        "workspace_parsed_output_path": workspace_reviews_dir / "paper_codex_content_review_parsed.json",
        "workspace_stdout_path": workspace_reviews_dir / "paper_codex_content_review_stdout.txt",
        "workspace_stderr_path": workspace_reviews_dir / "paper_codex_content_review_stderr.txt",
        "workspace_events_path": workspace_reviews_dir / "paper_codex_content_review_events.jsonl",
        "workspace_output_schema_path": workspace_root / "resources" / "codex_schemas" / "paper_codex_content_reviewer_output_schema.json",
        "workspace_core_skill_path": workspace_root / "codex_skills" / "ai4s-paper-core" / "SKILL.md",
        "workspace_content_review_skill_path": workspace_root / "codex_skills" / "ai4s-paper-content-review" / "SKILL.md",
        "workspace_codex_home_dir": workspace_reviews_dir / DOCKER_CODEX_HOME_DIRNAME,
        "workspace_manifest_path": workspace_root / "workspace_manifest.json",
    }


def _build_workspace_copy(project_dir: Path) -> dict[str, Any]:
    workspace_paths = _build_workspace_paths(project_dir)
    manifest = build_paper_codex_workspace_copy(
        workspace_root=workspace_paths["workspace_root"],
        project_dir=project_dir,
        project_relative_paths=CONTENT_REVIEW_PROJECT_COPY_RELATIVE_PATHS,
        repo_root=REPO_ROOT,
        repo_relative_paths=CONTENT_REVIEW_REPO_COPY_RELATIVE_PATHS,
        project_placeholder_dirs=CONTENT_REVIEW_PROJECT_PLACEHOLDER_DIRS,
        role=CONTENT_REVIEWER_WORKSPACE_ROLE,
    )
    workspace_paths = apply_paper_codex_workspace_manifest_paths(
        workspace_paths,
        manifest,
    )
    rewrite_json_file_paths_in_place(
        workspace_paths["workspace_package_dir"]
        / "codex_route"
        / "draft"
        / "section_support_maps"
        / "manifest.json",
        source_root=project_dir,
        destination_root=workspace_paths["workspace_package_dir"],
    )
    support_manifest_path = (
        workspace_paths["workspace_package_dir"]
        / "codex_route"
        / "draft"
        / "section_support_maps"
        / "manifest.json"
    )
    support_manifest = _read_json(support_manifest_path)
    support_sections = (
        support_manifest.get("sections", [])
        if isinstance(support_manifest.get("sections", []), list)
        else []
    )
    support_manifest_changed = False
    for section in support_sections:
        if not isinstance(section, dict):
            continue
        original_path = str(section.get("path", "") or "").strip()
        if not original_path:
            continue
        rewritten_path = (
            rewrite_project_payload_paths_for_host_root(
                {"section_path": original_path},
                source_root=project_dir,
                destination_root=workspace_paths["workspace_package_dir"],
            ).get("section_path", "")
            or original_path
        )
        rewritten_path = str(rewritten_path or "").strip()
        if rewritten_path != original_path:
            section["path"] = rewritten_path
            support_manifest_changed = True
    if support_manifest_changed:
        atomic_write_json(
            support_manifest_path,
            support_manifest,
            ensure_ascii=False,
            indent=2,
        )
    result = {**workspace_paths}
    result.update(
        {
            "schema_version": CONTENT_REVIEWER_WORKSPACE_MANIFEST_SCHEMA_VERSION,
            "role": CONTENT_REVIEWER_WORKSPACE_ROLE,
            "visible_root_entries": list(manifest.get("visible_root_entries", [])),
            "copied_project_relative_paths": list(manifest.get("copied_project_relative_paths", [])),
            "copied_repo_relative_paths": list(manifest.get("copied_repo_relative_paths", [])),
            "workspace_manifest_path": manifest.get(
                "workspace_manifest_path",
                str(workspace_paths["workspace_manifest_path"]),
            ),
        }
    )
    return result


def _build_mount_plan(workspace_root: Path) -> dict[str, Any]:
    resolved_workspace_root = Path(workspace_root).resolve()
    workspace_package_dir = resolved_workspace_root / SANITIZED_PACKAGE_DIRNAME
    workspace_reviews_dir = workspace_package_dir / "paper_stage" / "reviews"
    return build_scoped_mount_plan(
        project_root=resolved_workspace_root,
        writable_paths=[workspace_reviews_dir],
        read_only_paths=[
            workspace_package_dir,
            resolved_workspace_root / "resources",
            resolved_workspace_root / "codex_skills",
        ],
    )


def _build_prompt(
    *,
    bundle_path: Path,
    output_schema_path: Path,
    core_skill_path: Path | str = CORE_SKILL_PATH,
    content_review_skill_path: Path | str = CONTENT_REVIEW_SKILL_PATH,
) -> str:
    return "\n".join(
        [
            "You are the independent content reviewer for the codex paper route.",
            "",
            "Consult these workspace-local skill instructions before reviewing, in the listed order:",
            f"- {core_skill_path}",
            f"- {content_review_skill_path}",
            "",
            "Read the content review bundle first:",
            f"- {bundle_path}",
            "",
            "Use only the files listed under `visible_input_paths` in that bundle.",
            "Treat every path outside `visible_input_paths` and `visible_output_paths` as out of scope.",
            "This is a strict read-only review.",
            "Do not modify files.",
            "",
            "Your task:",
            "1. Return `review_verdict` as `pass` or `revise`.",
            "2. Focus on claim-evidence alignment, main-vs-appendix separation, figure-text alignment, citation fit, and preserved limitations.",
            "3. Do not review PDF layout here.",
            "",
            "Return one final JSON object matching this schema path:",
            f"- {output_schema_path}",
        ]
    ).strip() + "\n"


def _normalize_issue(issue: Any, index: int) -> dict[str, Any]:
    payload = issue if isinstance(issue, dict) else {}
    issue_id = str(payload.get("issue_id", "") or "").strip() or f"content_review_issue_{index}"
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
    return {
        "issue_id": issue_id,
        "status": status,
        "severity": severity,
        "category": category,
        "title": str(payload.get("title", "") or "").strip() or issue_id,
        "detail": str(payload.get("detail", "") or "").strip() or "No detail provided.",
        "required_action": required_action,
        "section_id": _normalize_section_id(payload.get("section_id", "")),
        "sentence_ids": _normalize_string_list(payload.get("sentence_ids", [])),
        "page_numbers": [],
        "claim_ids": _normalize_string_list(payload.get("claim_ids", [])),
        "evidence_ids": _normalize_string_list(payload.get("evidence_ids", [])),
        "figure_ids": _normalize_string_list(payload.get("figure_ids", [])),
        "citation_ids": _normalize_string_list(payload.get("citation_ids", [])),
        "verification_result": verification_result,
    }


def _snapshot_read_only_artifacts(project_dir: Path) -> dict[str, str]:
    stage_paths = build_paper_stage_paths(project_dir)
    tracked_paths = [
        stage_paths["paper_plan_path"],
        stage_paths["paper_context_compact_path"],
        stage_paths["figure_inventory_path"],
        stage_paths["constraint_profile_path"],
        project_dir / "writeup_inputs" / "appendix_support.json",
        project_dir / "writeup_inputs" / "appendix_brief.json",
        project_dir / "paper_codex.md",
        project_dir / "codex_route" / "draft" / "claim_policy.json",
        project_dir / "codex_route" / "draft" / "sentence_manifest.json",
        project_dir / "codex_route" / "draft" / "section_support_maps" / "manifest.json",
    ]
    snapshot: dict[str, str] = {}
    for path in tracked_paths:
        if path.exists() and path.is_file():
            snapshot[str(path)] = _sha256_file(path)
    return snapshot


def _load_issue_grounding(bundle: dict[str, Any]) -> dict[str, Any]:
    sentence_lookup: dict[str, dict[str, Any]] = {}
    section_sentence_ids: dict[str, list[str]] = {}
    support_maps: dict[str, dict[str, Any]] = {}
    known_section_ids: list[str] = []

    sentence_manifest_path_text = str(bundle.get("sentence_manifest_path", "") or "").strip()
    sentence_manifest = (
        _read_json(Path(sentence_manifest_path_text).resolve())
        if sentence_manifest_path_text
        else {}
    )
    for section in (
        sentence_manifest.get("sections", [])
        if isinstance(sentence_manifest.get("sections", []), list)
        else []
    ):
        if not isinstance(section, dict):
            continue
        section_id = _normalize_section_id(section.get("section_id", ""))
        sentence_ids = _normalize_string_list(section.get("sentence_ids", []))
        if not section_id:
            continue
        if section_id not in known_section_ids:
            known_section_ids.append(section_id)
        if sentence_ids:
            section_sentence_ids[section_id] = sentence_ids
    for sentence in (
        sentence_manifest.get("sentences", [])
        if isinstance(sentence_manifest.get("sentences", []), list)
        else []
    ):
        if not isinstance(sentence, dict):
            continue
        sentence_id = str(sentence.get("sentence_id", "") or "").strip()
        if not sentence_id:
            continue
        sentence_lookup[sentence_id] = sentence
        section_id = _normalize_section_id(sentence.get("section_id", ""))
        if not section_id:
            continue
        if section_id not in known_section_ids:
            known_section_ids.append(section_id)
        if section_id not in section_sentence_ids:
            section_sentence_ids[section_id] = []
        if sentence_id not in section_sentence_ids[section_id]:
            section_sentence_ids[section_id].append(sentence_id)

    support_map_paths = _normalize_string_list(bundle.get("section_support_map_paths", []))
    if not support_map_paths:
        support_manifest_path_text = str(
            bundle.get("section_support_manifest_path", "") or ""
        ).strip()
        support_manifest = (
            _read_json(Path(support_manifest_path_text).resolve())
            if support_manifest_path_text
            else {}
        )
        support_map_paths = [
            str(section.get("path", "") or "").strip()
            for section in (
                support_manifest.get("sections", [])
                if isinstance(support_manifest.get("sections", []), list)
                else []
            )
            if isinstance(section, dict) and str(section.get("path", "") or "").strip()
        ]
        for section in (
            support_manifest.get("sections", [])
            if isinstance(support_manifest.get("sections", []), list)
            else []
        ):
            if not isinstance(section, dict):
                continue
            section_id = _normalize_section_id(section.get("section_id", ""))
            if section_id and section_id not in known_section_ids:
                known_section_ids.append(section_id)
    for support_map_path_text in support_map_paths:
        support_map_path = Path(str(support_map_path_text or "").strip())
        if not str(support_map_path).strip():
            continue
        support_payload = _read_json(support_map_path.resolve())
        section_id = _normalize_section_id(support_payload.get("section_id", ""))
        if not section_id:
            continue
        support_maps[section_id] = support_payload
        if section_id not in known_section_ids:
            known_section_ids.append(section_id)
        support_sentence_ids = _normalize_string_list(support_payload.get("sentence_ids", []))
        if support_sentence_ids and section_id not in section_sentence_ids:
            section_sentence_ids[section_id] = support_sentence_ids

    return {
        "sentence_lookup": sentence_lookup,
        "section_sentence_ids": section_sentence_ids,
        "support_maps": support_maps,
        "known_section_ids": known_section_ids,
    }


def _build_stale_issue_detail(
    *,
    stale_reasons: list[str],
    grounded_sentence_ids: list[str],
) -> str:
    reason_text = "; ".join(reason for reason in stale_reasons if str(reason).strip())
    sentence_text = ", ".join(grounded_sentence_ids) if grounded_sentence_ids else "none"
    return (
        "Grounding downgraded this reviewer issue against the current draft. "
        f"{reason_text}. Current grounded sentence_ids: {sentence_text}."
    ).strip()


def _detail_match_fragments(detail: Any) -> list[str]:
    text = str(detail or "")
    if not text.strip():
        return []
    fragments: list[str] = []
    for match in re.findall(r"'([^']{4,})'|`([^`]{4,})`|\"([^\"]{4,})\"", text):
        for candidate in match:
            normalized = _normalize_free_text_for_match(candidate)
            if normalized and normalized not in fragments:
                fragments.append(normalized)
    for candidate in re.findall(r"\b[a-z]+(?:-[a-z]+)+(?:\s+[a-z]+)*(?:\s+[a-z]+(?:-[a-z]+)+)*\b", text.lower()):
        normalized = _normalize_free_text_for_match(candidate)
        if normalized and normalized not in fragments:
            fragments.append(normalized)
    return fragments


def _ground_issue_against_current_draft(
    issue: dict[str, Any],
    grounding: dict[str, Any],
) -> dict[str, Any] | None:
    sentence_lookup = (
        grounding.get("sentence_lookup", {})
        if isinstance(grounding.get("sentence_lookup", {}), dict)
        else {}
    )
    section_sentence_ids = (
        grounding.get("section_sentence_ids", {})
        if isinstance(grounding.get("section_sentence_ids", {}), dict)
        else {}
    )
    support_maps = (
        grounding.get("support_maps", {})
        if isinstance(grounding.get("support_maps", {}), dict)
        else {}
    )
    known_section_ids = set(
        _normalize_string_list(grounding.get("known_section_ids", []))
    )

    grounded_issue = dict(issue)
    section_id = _normalize_section_id(grounded_issue.get("section_id", ""))
    grounded_issue["section_id"] = section_id
    expected_section_sentence_ids = set(section_sentence_ids.get(section_id, []))
    original_sentence_ids = _normalize_string_list(grounded_issue.get("sentence_ids", []))
    grounded_sentence_ids: list[str] = []
    missing_sentence_ids: list[str] = []
    mismatched_sentence_ids: list[str] = []
    for sentence_id in original_sentence_ids:
        sentence_payload = sentence_lookup.get(sentence_id, {})
        if not sentence_payload:
            missing_sentence_ids.append(sentence_id)
            continue
        sentence_section_id = _normalize_section_id(sentence_payload.get("section_id", ""))
        if section_id:
            if expected_section_sentence_ids and sentence_id not in expected_section_sentence_ids:
                mismatched_sentence_ids.append(sentence_id)
                continue
            if sentence_section_id and sentence_section_id != section_id:
                mismatched_sentence_ids.append(sentence_id)
                continue
        grounded_sentence_ids.append(sentence_id)

    stale_reasons: list[str] = []
    if section_id and known_section_ids and section_id not in known_section_ids:
        stale_reasons.append(
            f"Section `{section_id}` is not present in the current section support maps"
        )
    if missing_sentence_ids:
        stale_reasons.append(
            f"Dropped {len(missing_sentence_ids)} missing sentence_id reference(s)"
        )
    if mismatched_sentence_ids:
        stale_reasons.append(
            f"Dropped {len(mismatched_sentence_ids)} sentence_id reference(s) outside the current section grounding"
        )

    support_payload = (
        support_maps.get(section_id, {})
        if isinstance(support_maps.get(section_id, {}), dict)
        else {}
    )
    current_evidence_ids = set(
        _normalize_string_list(support_payload.get("evidence_used", []))
    )
    if current_evidence_ids:
        grounded_evidence_ids = [
            evidence_id
            for evidence_id in _normalize_string_list(grounded_issue.get("evidence_ids", []))
            if evidence_id in current_evidence_ids
        ]
        dropped_evidence_ids = [
            evidence_id
            for evidence_id in _normalize_string_list(grounded_issue.get("evidence_ids", []))
            if evidence_id not in current_evidence_ids
        ]
        grounded_issue["evidence_ids"] = grounded_evidence_ids
        if dropped_evidence_ids:
            stale_reasons.append(
                "Dropped evidence_ids not present in the current section support map: "
                + ", ".join(dropped_evidence_ids)
            )

    grounded_issue["sentence_ids"] = grounded_sentence_ids
    if original_sentence_ids and not grounded_sentence_ids:
        return None
    current_sentence_text = _normalize_free_text_for_match(
        " ".join(
            str(sentence_lookup.get(sentence_id, {}).get("text", "") or "").strip()
            for sentence_id in grounded_sentence_ids
        )
    )
    detail_fragments = _detail_match_fragments(grounded_issue.get("detail", ""))
    if (
        grounded_sentence_ids
        and current_sentence_text
        and detail_fragments
        and not any(fragment in current_sentence_text for fragment in detail_fragments)
    ):
        stale_reasons.append(
            "Issue detail no longer matches the current grounded sentence text"
        )
    if not stale_reasons:
        return grounded_issue
    grounded_issue["status"] = "stale"
    grounded_issue["detail"] = _build_stale_issue_detail(
        stale_reasons=stale_reasons,
        grounded_sentence_ids=grounded_sentence_ids,
    )
    if grounded_issue.get("verification_result") == "fail":
        grounded_issue["verification_result"] = "pending"
    return grounded_issue


def _materialize_outputs(
    *,
    project_dir: Path,
    bundle: dict[str, Any],
    parsed_output: dict[str, Any],
) -> dict[str, Any]:
    paths = _content_review_paths(project_dir)
    verdict_path = Path(str(bundle.get("review_verdict_output_path", "") or paths["verdict_path"])).resolve()
    issue_packet_path = Path(str(bundle.get("review_issue_packet_output_path", "") or paths["issue_packet_path"])).resolve()
    normalized_issues = [
        _normalize_issue(issue, index)
        for index, issue in enumerate(
            parsed_output.get("issues", [])
            if isinstance(parsed_output.get("issues", []), list)
            else [],
            start=1,
        )
    ]
    grounding = _load_issue_grounding(bundle)
    normalized_issues = [
        grounded_issue
        for grounded_issue in (
            _ground_issue_against_current_draft(issue, grounding)
            for issue in normalized_issues
        )
        if grounded_issue is not None
    ]
    actionable_issues = [
        issue
        for issue in normalized_issues
        if issue.get("status") not in {"fixed", "stale"}
    ]
    blocking_issue_ids = [
        issue["issue_id"]
        for issue in actionable_issues
        if issue.get("severity") == "blocking"
    ]
    review_verdict = str(parsed_output.get("review_verdict", "") or "").strip().lower()
    expected_paper_draft_sha256 = str(bundle.get("paper_draft_sha256", "") or "").strip()
    current_paper_draft_sha256 = _sha256_file(
        Path(str(bundle.get("paper_draft_path", "") or "")).resolve()
    )
    paper_draft_sha256_matches = bool(
        expected_paper_draft_sha256
        and current_paper_draft_sha256
        and expected_paper_draft_sha256 == current_paper_draft_sha256
    )
    summary_text = str(parsed_output.get("summary", "") or "").strip()
    if review_verdict not in {"pass", "revise"}:
        review_verdict = "revise" if actionable_issues else "pass"
    if actionable_issues and review_verdict == "pass":
        review_verdict = "revise"
    if not actionable_issues and review_verdict == "revise":
        review_verdict = "pass"
    if review_verdict == "pass" and summary_text.lower().startswith("revise."):
        summary_text = "Pass." + summary_text[len("Revise.") :]

    verdict_payload = {
        "schema_version": CONTENT_REVIEW_VERDICT_SCHEMA_VERSION,
        "route_name": str(parsed_output.get("route_name", "") or "codex_skills").strip() or "codex_skills",
        "review_verdict": review_verdict,
        "summary": summary_text,
        "issue_count": len(normalized_issues),
        "blocking_issue_count": len(blocking_issue_ids),
        "blocking_issue_ids": blocking_issue_ids,
        "paper_draft_sha256": current_paper_draft_sha256,
    }
    issue_packet_payload = {
        "schema_version": CONTENT_REVIEW_ISSUE_PACKET_SCHEMA_VERSION,
        "route_name": verdict_payload["route_name"],
        "review_verdict": review_verdict,
        "summary": verdict_payload["summary"],
        "issue_count": len(normalized_issues),
        "blocking_issue_count": len(blocking_issue_ids),
        "blocking_issue_ids": blocking_issue_ids,
        "inspected_artifacts": _normalize_string_list(parsed_output.get("inspected_artifacts", [])),
        "remaining_risks": _normalize_string_list(parsed_output.get("remaining_risks", [])),
        "issues": normalized_issues,
        "paper_draft_sha256": current_paper_draft_sha256,
    }

    verdict_path.parent.mkdir(parents=True, exist_ok=True)
    issue_packet_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(verdict_path, verdict_payload, ensure_ascii=False, indent=2)
    atomic_write_json(issue_packet_path, issue_packet_payload, ensure_ascii=False, indent=2)

    return {
        "success": bool(verdict_path.exists() and issue_packet_path.exists()),
        "review_verdict": review_verdict,
        "review_verdict_path": str(verdict_path),
        "review_issue_packet_path": str(issue_packet_path),
        "blocking_issue_count": len(blocking_issue_ids),
        "blocking_issue_ids": blocking_issue_ids,
        "paper_draft_sha256_matches": paper_draft_sha256_matches,
        "paper_draft_sha256": current_paper_draft_sha256,
    }


def _copy_text_artifact(source_path: Path, destination_path: Path) -> None:
    if not source_path.exists() or not source_path.is_file():
        return
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(destination_path, source_path.read_text(encoding="utf-8"), encoding="utf-8")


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
    atomic_write_json(destination_path, translated_payload, ensure_ascii=False, indent=2)
    return translated_payload if isinstance(translated_payload, dict) else {}


def _clear_previous_execution_artifacts(*paths: Path | None) -> None:
    for path in paths:
        if not isinstance(path, Path):
            continue
        try:
            path.unlink(missing_ok=True)
        except OSError:
            continue


def _normalize_execution_backend(value: Any) -> str:
    normalized = str(value or "cli").strip().lower() or "cli"
    if normalized not in {"cli", "docker"}:
        return "cli"
    return normalized


def _normalized_review_output_status(parsed_output: Any) -> str:
    payload = parsed_output if isinstance(parsed_output, dict) else {}
    return str(payload.get("status", "") or "").strip().lower()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project-dir", required=True)
    parser.add_argument("--status-path", required=True)
    parser.add_argument("--codex-binary", default="codex")
    parser.add_argument("--model", default="")
    parser.add_argument("--timeout-seconds", type=int, default=900)
    parser.add_argument("--sandbox", default="read-only")
    parser.add_argument("--execution-backend", default="cli")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    project_dir = Path(args.project_dir).resolve()
    status_path = Path(args.status_path).resolve()
    paths = _content_review_paths(project_dir)
    paths["reviews_dir"].mkdir(parents=True, exist_ok=True)
    bundle_path = paths["bundle_path"]
    prompt_path = paths["reviews_dir"] / "paper_codex_content_review_prompt.txt"
    final_output_path = paths["reviews_dir"] / "paper_codex_content_review_final.json"
    parsed_output_path = paths["reviews_dir"] / "paper_codex_content_review_parsed.json"
    stdout_path = paths["reviews_dir"] / "paper_codex_content_review_stdout.txt"
    stderr_path = paths["reviews_dir"] / "paper_codex_content_review_stderr.txt"
    events_path = paths["reviews_dir"] / "paper_codex_content_review_events.jsonl"
    output_schema_path = DEFAULT_SCHEMA_PATH.resolve()
    execution_backend = _normalize_execution_backend(args.execution_backend)

    status_payload: dict[str, Any] = {
        "schema_version": "paper_codex_content_review_status_v1",
        "route_name": "codex_skills",
        "project_dir": str(project_dir),
        "status_path": str(status_path),
        "bundle_path": str(bundle_path),
        "prompt_path": str(prompt_path),
        "output_schema_path": str(output_schema_path),
        "final_output_path": str(final_output_path),
        "parsed_output_path": str(parsed_output_path),
        "stdout_path": str(stdout_path),
        "stderr_path": str(stderr_path),
        "events_path": str(events_path),
        "execution_backend": execution_backend,
        "success": False,
        "reason": "",
        "parsed_output": {},
        "parsed_output_status": "",
        "cli_validation": {},
        "docker_execution": {},
        "review_contract": {},
        "workspace_copy": {},
        "dry_run": bool(args.dry_run),
    }

    try:
        bundle = _build_content_review_bundle(project_dir)
        workspace = _build_workspace_copy(project_dir)
        workspace_root = Path(str(workspace["workspace_root"])).resolve()
        workspace_package_dir = Path(str(workspace["workspace_package_dir"])).resolve()
        workspace_bundle = _build_content_review_bundle(workspace_package_dir)
        workspace_bundle_path = Path(str(workspace["workspace_bundle_path"])).resolve()
        workspace_prompt_path = Path(str(workspace["workspace_prompt_path"])).resolve()
        workspace_final_output_path = Path(str(workspace["workspace_final_output_path"])).resolve()
        workspace_parsed_output_path = Path(str(workspace["workspace_parsed_output_path"])).resolve()
        workspace_stdout_path = Path(str(workspace["workspace_stdout_path"])).resolve()
        workspace_stderr_path = Path(str(workspace["workspace_stderr_path"])).resolve()
        workspace_events_path = Path(str(workspace["workspace_events_path"])).resolve()
        workspace_output_schema_path = Path(str(workspace["workspace_output_schema_path"])).resolve()
        workspace_core_skill_path = Path(str(workspace["workspace_core_skill_path"])).resolve()
        workspace_content_review_skill_path = Path(str(workspace["workspace_content_review_skill_path"])).resolve()
        workspace_codex_home_dir = Path(str(workspace["workspace_codex_home_dir"])).resolve()
        status_payload["workspace_copy"] = {
            "schema_version": CONTENT_REVIEWER_WORKSPACE_MANIFEST_SCHEMA_VERSION,
            "role": CONTENT_REVIEWER_WORKSPACE_ROLE,
            "workspace_root": str(workspace_root),
            "workspace_package_dir": str(workspace_package_dir),
            "workspace_manifest_path": str(
                workspace.get("workspace_manifest_path", "")
            ),
            "visible_root_entries": list(
                workspace.get("visible_root_entries", [])
            ),
            "copied_project_relative_paths": list(
                workspace.get("copied_project_relative_paths", [])
            ),
            "copied_repo_relative_paths": list(
                workspace.get("copied_repo_relative_paths", [])
            ),
        }

        _clear_previous_execution_artifacts(
            final_output_path,
            parsed_output_path,
            stdout_path,
            stderr_path,
            events_path,
            paths["verdict_path"],
            paths["issue_packet_path"],
        )

        if execution_backend == "docker":
            bundle_for_execution = rewrite_project_payload_paths_for_container(
                workspace_bundle,
                project_root=workspace_root,
            )
            atomic_write_json(workspace_bundle_path, bundle_for_execution, ensure_ascii=False, indent=2)
            atomic_write_json(bundle_path, bundle, ensure_ascii=False, indent=2)
            prompt_text = _build_prompt(
                bundle_path=host_path_to_container_path(workspace_bundle_path, project_root=workspace_root),
                output_schema_path=host_path_to_container_path(workspace_output_schema_path, project_root=workspace_root),
                core_skill_path=host_path_to_container_path(workspace_core_skill_path, project_root=workspace_root),
                content_review_skill_path=host_path_to_container_path(workspace_content_review_skill_path, project_root=workspace_root),
            )
        else:
            atomic_write_json(workspace_bundle_path, workspace_bundle, ensure_ascii=False, indent=2)
            atomic_write_json(bundle_path, bundle, ensure_ascii=False, indent=2)
            prompt_text = _build_prompt(
                bundle_path=workspace_bundle_path,
                output_schema_path=workspace_output_schema_path,
                core_skill_path=workspace_core_skill_path,
                content_review_skill_path=workspace_content_review_skill_path,
            )
        atomic_write_text(workspace_prompt_path, prompt_text, encoding="utf-8")
        atomic_write_text(prompt_path, prompt_text, encoding="utf-8")

        baseline_snapshot = _snapshot_read_only_artifacts(project_dir)
        runner = CodexCliRunner(binary_parts=[str(args.codex_binary or "codex")])
        if execution_backend == "docker":
            docker_execution = run_codex_exec_via_docker(
                prompt=prompt_text,
                project_root=workspace_root,
                working_dir=workspace_package_dir,
                output_schema_path=workspace_output_schema_path,
                final_output_path=workspace_final_output_path,
                sandbox=DOCKER_CONTENT_REVIEW_EXECUTION_SANDBOX,
                model=str(args.model or "").strip() or None,
                timeout_seconds=max(60, int(args.timeout_seconds)),
                stdout_path=workspace_stdout_path,
                stderr_path=workspace_stderr_path,
                events_output_path=workspace_events_path,
                codex_home_dir=workspace_codex_home_dir,
                mount_plan=_build_mount_plan(workspace_root),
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
                working_dir=workspace_package_dir,
                output_schema_path=workspace_output_schema_path,
                final_output_path=workspace_final_output_path,
                sandbox=str(args.sandbox or "read-only"),
                model=str(args.model or "").strip() or None,
                timeout_seconds=max(60, int(args.timeout_seconds)),
                events_output_path=workspace_events_path,
                stdout_path=workspace_stdout_path,
                stderr_path=workspace_stderr_path,
                parsed_output_path=workspace_parsed_output_path,
                dry_run=bool(args.dry_run),
            )
        status_payload["cli_validation"] = cli_validation

        _copy_text_artifact(workspace_stdout_path, stdout_path)
        _copy_text_artifact(workspace_stderr_path, stderr_path)
        _copy_text_artifact(workspace_events_path, events_path)
        translated_source_root = (
            host_path_to_container_path(workspace_package_dir, project_root=workspace_root)
            if execution_backend == "docker"
            else str(workspace_package_dir)
        )
        _translate_json_artifact_to_project(
            source_path=workspace_final_output_path,
            destination_path=final_output_path,
            source_root=translated_source_root,
            destination_root=project_dir,
        )
        parsed_output = _translate_json_artifact_to_project(
            source_path=workspace_parsed_output_path,
            destination_path=parsed_output_path,
            source_root=translated_source_root,
            destination_root=project_dir,
        )
        if not parsed_output:
            parsed_output = _read_json(parsed_output_path)
        status_payload["parsed_output"] = parsed_output
        parsed_output_status = _normalized_review_output_status(parsed_output)
        status_payload["parsed_output_status"] = parsed_output_status

        review_contract = {}
        read_only_artifacts_unchanged = (
            baseline_snapshot == _snapshot_read_only_artifacts(project_dir)
        )
        if (
            bool(cli_validation.get("schema_valid", False))
            and parsed_output
            and parsed_output_status == "completed"
        ):
            review_contract = _materialize_outputs(
                project_dir=project_dir,
                bundle=bundle,
                parsed_output=parsed_output,
            )
            review_contract["read_only_artifacts_unchanged"] = (
                read_only_artifacts_unchanged
            )
        elif bool(cli_validation.get("schema_valid", False)) or parsed_output:
            review_contract = {
                "success": False,
                "review_verdict_path": str(paths["verdict_path"]),
                "review_issue_packet_path": str(paths["issue_packet_path"]),
                "read_only_artifacts_unchanged": read_only_artifacts_unchanged,
                "parsed_output_status": parsed_output_status,
            }
        status_payload["review_contract"] = review_contract
        status_payload["success"] = bool(
            cli_validation.get("schema_valid", False)
            and parsed_output_status == "completed"
            and review_contract.get("success", False)
            and review_contract.get("paper_draft_sha256_matches", False)
            and read_only_artifacts_unchanged
        )
        if status_payload["success"]:
            status_payload["reason"] = "content_review_completed"
        elif bool(args.dry_run):
            status_payload["reason"] = "content_review_dry_run"
        elif review_contract and not review_contract.get(
            "paper_draft_sha256_matches", True
        ):
            status_payload["reason"] = "content_review_paper_draft_changed"
        elif review_contract and not review_contract.get(
            "read_only_artifacts_unchanged", True
        ):
            status_payload["reason"] = "content_review_read_only_artifacts_modified"
        elif (
            bool(cli_validation.get("schema_valid", False))
            and parsed_output_status
            and parsed_output_status != "completed"
        ):
            status_payload["reason"] = (
                f"content_review_output_status_{parsed_output_status}"
            )
        else:
            status_payload["reason"] = str(
                cli_validation.get("validation_error", "")
                or cli_validation.get("execution_status", "")
                or "content_review_output_missing"
            ).strip()
    except Exception:
        status_payload["reason"] = traceback.format_exc(limit=5)

    atomic_write_json(status_path, status_payload, ensure_ascii=False, indent=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
