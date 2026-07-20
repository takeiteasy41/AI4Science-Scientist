from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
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
from core.pypdf_compat import import_pdf_reader
from core.paper_codex_docker import (
    SANITIZED_PACKAGE_DIRNAME,
    apply_paper_codex_workspace_manifest_paths,
    build_paper_codex_session_container_name,
    build_paper_codex_session_status_path,
    build_paper_codex_workspace_copy,
    build_paper_codex_workspace_layout,
    cleanup_paper_codex_session_container,
    host_path_to_container_path,
    rewrite_json_file_paths_in_place,
    resolve_effective_docker_sandbox,
    build_scoped_mount_plan,
    rewrite_project_payload_paths_for_container,
    rewrite_project_payload_paths_for_host_root,
    run_codex_exec_via_docker,
)
from core.settings import PaperConfig
from core.paper_section_normalization import (
    DEFAULT_SECTION_TEXT,
    SECTION_TITLES,
    SIX_SECTION_ORDER,
    normalize_markdown_to_six_sections,
    render_normalized_markdown,
)
import scripts.multimodal_codex_content_reviewer as content_reviewer_script_module
import scripts.multimodal_codex_paper_reviewer as reviewer_script_module


DEFAULT_SCHEMA_PATH = (
    REPO_ROOT / "resources" / "codex_schemas" / "paper_codex_writer_output_schema.json"
)
PLANNER_SCHEMA_PATH = (
    REPO_ROOT / "resources" / "codex_schemas" / "paper_codex_planner_output_schema.json"
)
ROUTE_INPUT_SNAPSHOT_SCHEMA_VERSION = "paper_codex_route_input_snapshot_v1"
ROUTE_DRIVER_VERSION = "paper_codex_route_driver_v3"
PAPER_CONTEXT_COMPACT_SCHEMA_VERSION = "paper_stage_context_compact_v1"
CLAIM_INDEX_SCHEMA_VERSION = "paper_stage_claim_index_v1"
EVIDENCE_INDEX_SCHEMA_VERSION = "paper_stage_evidence_index_v1"
FIGURE_INVENTORY_SCHEMA_VERSION = "paper_stage_figure_inventory_v1"
CITATION_INDEX_SCHEMA_VERSION = "paper_stage_citation_index_v1"
CONSTRAINT_PROFILE_SCHEMA_VERSION = "paper_stage_constraint_profile_v1"
REFERENCE_LAYOUT_PROFILE_SCHEMA_VERSION = "paper_stage_reference_layout_profile_v1"
SECTION_SOURCE_PACKET_SCHEMA_VERSION = "paper_stage_section_source_packet_v1"
PLANNER_INPUT_BUNDLE_SCHEMA_VERSION = "paper_stage_planner_input_bundle_v1"
WRITER_DRAFT_BUNDLE_SCHEMA_VERSION = "paper_stage_writer_draft_bundle_v1"
WRITER_REVISION_BUNDLE_SCHEMA_VERSION = "paper_stage_writer_revision_bundle_v1"
PAPER_PLAN_SCHEMA_VERSION = "paper_stage_paper_plan_v1"
REVISION_RESPONSE_SCHEMA_VERSION = "paper_stage_revision_response_v1"
PLAN_PATCH_SCHEMA_VERSION = "paper_stage_plan_patch_v1"
CORE_SKILL_PATH = REPO_ROOT / "codex_skills" / "ai4s-paper-core" / "SKILL.md"
PLANNER_SKILL_PATH = REPO_ROOT / "codex_skills" / "ai4s-paper-planner" / "SKILL.md"
WRITER_SKILL_PATH = REPO_ROOT / "codex_skills" / "ai4s-paper-writer" / "SKILL.md"
CLAIM_POLICY_SCHEMA_VERSION = "paper_codex_claim_policy_v1"
SECTION_TASKS_SCHEMA_VERSION = "paper_codex_section_tasks_v1"
EVIDENCE_PRIORITY_MAP_SCHEMA_VERSION = "paper_evidence_priority_map_v1"
SENTENCE_MANIFEST_SCHEMA_VERSION = "paper_codex_sentence_manifest_v1"
SECTION_SUPPORT_MAP_SCHEMA_VERSION = "paper_codex_section_support_map_v1"
SECTION_SUPPORT_MAPS_MANIFEST_SCHEMA_VERSION = "paper_codex_section_support_maps_manifest_v1"
DOCKER_CODEX_HOME_DIRNAME = "docker_codex_home"
WRITER_WORKSPACE_ROLE = "writer"
WRITER_WORKSPACE_MANIFEST_SCHEMA_VERSION = "paper_codex_workspace_manifest_v1"
MAX_PATCH_ROUNDS = 2
MAX_PDF_REVIEW_ATTEMPTS = 2
REQUIRED_PACKAGE_BUILD_CORE_ARTIFACT_KEYS = (
    "writeup_inputs_manifest_json",
    "research_packet_json",
    "evidence_ledger_json",
    "claim_graph_json",
    "artifact_plan_json",
    "paper_figure_data_json",
    "figure_manifest_json",
    "figure_review_json",
)
_REFERENCE_LAYOUT_PROFILE_CACHE: dict[str, dict[str, Any]] = {}

WRITER_PROJECT_COPY_RELATIVE_PATHS = (
    "paper.md",
    "paper_stage",
    "writeup_inputs",
    "multimodal_project_manifest.json",
    "research_packet.json",
    "evidence_ledger.json",
    "claim_graph.json",
    "artifact_plan.json",
    "provenance_map.json",
    "paper_figure_data.json",
    "figure_manifest.json",
    "figure_review.json",
    "citation_candidates.json",
    "evidence_priority_seed.json",
    "citation_intent_seed.json",
    "review_memory.json",
    "figure_cards",
)
WRITER_PATCH_PROJECT_COPY_RELATIVE_PATHS = (
    "paper_codex.md",
    "codex_route/draft/claim_policy.json",
    "codex_route/draft/section_tasks.json",
    "codex_route/draft/sentence_manifest.json",
    "codex_route/draft/section_support_maps",
)
WRITER_REPO_COPY_RELATIVE_PATHS = (
    "resources/codex_schemas/paper_codex_planner_output_schema.json",
    "resources/codex_schemas/paper_codex_writer_output_schema.json",
    "resources/codex_schemas/paper_codex_reviewer_output_schema.json",
    "codex_skills/ai4s-paper-core/SKILL.md",
    "codex_skills/ai4s-paper-planner/SKILL.md",
    "codex_skills/ai4s-paper-writer/SKILL.md",
)
WRITER_PROJECT_PLACEHOLDER_DIRS = (
    "codex_route/inputs",
    "codex_route/draft",
    "codex_route/reviewer",
    "codex_route/render",
    "codex_route/reports",
    "codex_route/patch_manifests",
)
WRITER_TIER_SKILL_PATHS = (
    "codex_skills/ai4s-paper-core/SKILL.md",
    "codex_skills/ai4s-paper-planner/SKILL.md",
    "codex_skills/ai4s-paper-writer/SKILL.md",
)
LOCAL_WRITING_SKILL_HINTS = (
    "ml-paper-writing",
    "nature-polishing",
    "writing-anti-ai",
)
STREAM_DISCONNECT_MARKERS = (
    "stream disconnected",
    "stream disconnect",
    "connection reset",
    "broken pipe",
    "unexpected eof",
    "transport closed",
    "peer closed connection",
    "connection closed",
)

SECTION_SUPPORT_MAPS_DIRNAME = "section_support_maps"
SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9])")
NUMERIC_TOKEN_RE = re.compile(r"\d")
NONWHITESPACE_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
CONTROL_HEX_ESCAPE_RE = re.compile(r"([\x01-\x08\x0b\x0c\x0e-\x1f])([0-9A-Fa-f]{2,4})")
MAIN_TEXT_EVIDENCE_EXCLUSION_USAGES = {
    "appendix",
    "appendix_only",
    "diagnostic_only",
    "do_not_use",
    "do_not_use_as_support",
}
EXPERIMENT_FIGURE_ANCHOR_TARGETS = {
    "main_tm_delta_comparison",
    "main_result_table",
}
EXPERIMENT_FIGURE_ANCHOR_TEXT = (
    r"Figure~\ref{fig:tm-delta} and Table~\ref{tab:main-results} anchor this "
    "negative-result reading by pairing the TM-score delta comparison with "
    "the matched main result table."
)
EXPERIMENT_PAIRED_COMPARATOR_MARKERS = (
    "Across the paired backbone comparisons,",
    "These named paired comparators make clear why the evidence is mixed rather than uniformly favorable.",
)
MULTISCALE_CASP14_POSITIVE_TERMS = (
    "advantage",
    "better",
    "benefit",
    "beneficial",
    "boost",
    "gain",
    "help",
    "higher",
    "improv",
    "increase",
    "lift",
    "outperform",
    "positive",
)
EVIDENCE_PRIORITY_BUCKET_RANK = {
    "appendix_only": 10,
    "must_consider": 20,
    "must_use_by_default": 30,
    "do_not_use_as_support": 40,
}
EMPIRICAL_KEYWORDS = (
    "ablation",
    "accuracy",
    "auc",
    "baseline",
    "benchmark",
    "dataset",
    "evaluation",
    "experiment",
    "f1",
    "figure",
    "gain",
    "improv",
    "mae",
    "metric",
    "mse",
    "precision",
    "rmsd",
    "recall",
    "result",
    "table",
    "tm-score",
)
LATEX_UNICODE_REPLACEMENTS = {
    "α": r"$\alpha$",
    "β": r"$\beta$",
    "γ": r"$\gamma$",
    "Δ": r"$\Delta$",
}
BACKBONE_BASELINE_LABELS = {
    "esmfold_backbone_only": "Backbone-only baseline",
    "single_scale_reference": "Single-scale reference",
}
MODEL_VARIANT_LABELS = {
    "single_scale_reference": "Pair-bias branch",
    "multiscale_exploration": "Multiscale window bank",
}
COMPONENT_VARIANT_LABELS = {
    "local_memory_pair_bias_branch": "Pair-bias branch",
    "multiscale_window_bank": "Multiscale window bank",
}
METRIC_DISPLAY_LABELS = {
    "tm_score_mean": "TM-score",
    "retrieval_tm_score_mean": "Retrieval TM-score",
}


def _read_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _sha256_text(text: str) -> str:
    return hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()


def _sha256_file(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except Exception:
        return ""


def _path_hash_entry(path: Path, *, relative_to: Path | None = None) -> dict[str, Any]:
    payload = {
        "sha256": _sha256_file(path),
        "exists": bool(path.exists()),
    }
    if isinstance(relative_to, Path):
        try:
            payload["relative_path"] = str(path.resolve().relative_to(relative_to.resolve())).replace(
                "\\", "/"
            )
        except ValueError:
            payload["relative_path"] = str(path)
        return payload
    payload["path"] = str(path)
    return payload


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


def _claim_lookup(claim_graph: dict[str, Any]) -> dict[str, dict[str, Any]]:
    claims = (
        claim_graph.get("claims", [])
        if isinstance(claim_graph.get("claims", []), list)
        else []
    )
    lookup: dict[str, dict[str, Any]] = {}
    for claim in claims:
        if not isinstance(claim, dict):
            continue
        claim_id = str(claim.get("claim_id", "") or "").strip()
        if claim_id:
            lookup[claim_id] = claim
    return lookup


def _evidence_lookup(
    evidence_ledger: dict[str, Any],
    evidence_priority_seed: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    lookup: dict[str, dict[str, Any]] = {}
    evidence_rows = (
        evidence_ledger.get("evidence_rows", [])
        if isinstance(evidence_ledger.get("evidence_rows", []), list)
        else []
    )
    for row in evidence_rows:
        if not isinstance(row, dict):
            continue
        evidence_id = str(row.get("evidence_id", "") or "").strip()
        if evidence_id:
            lookup[evidence_id] = dict(row)

    for bucket_name in (
        "must_consider",
        "must_use_by_default",
        "appendix_only",
        "do_not_use_as_support",
    ):
        bucket_rows = (
            evidence_priority_seed.get(bucket_name, [])
            if isinstance(evidence_priority_seed.get(bucket_name, []), list)
            else []
        )
        for row in bucket_rows:
            if not isinstance(row, dict):
                continue
            evidence_id = str(row.get("evidence_id", "") or "").strip()
            if not evidence_id:
                continue
            merged = dict(lookup.get(evidence_id, {}))
            merged.setdefault("evidence_id", evidence_id)
            merged.setdefault("recommended_usage", str(row.get("recommended_usage", "") or "").strip())
            merged.setdefault("source_section", str(row.get("source_section", "") or "").strip())
            lookup[evidence_id] = merged
    return lookup


def _seed_evidence_lookup(evidence_priority_seed: dict[str, Any]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for bucket_name in (
        "must_consider",
        "must_use_by_default",
        "appendix_only",
        "do_not_use_as_support",
    ):
        bucket_rows = (
            evidence_priority_seed.get(bucket_name, [])
            if isinstance(evidence_priority_seed.get(bucket_name, []), list)
            else []
        )
        for row in bucket_rows:
            if not isinstance(row, dict):
                continue
            evidence_id = str(row.get("evidence_id", "") or "").strip()
            if not evidence_id:
                continue
            existing = result.get(evidence_id, {})
            existing_bucket = str(existing.get("priority_bucket", "") or "").strip()
            merged_claim_ids = _normalize_string_list(
                [
                    *(
                        existing.get("claim_ids", [])
                        if isinstance(existing.get("claim_ids", []), list)
                        else []
                    ),
                    *(
                        row.get("claim_ids", [])
                        if isinstance(row.get("claim_ids", []), list)
                        else []
                    ),
                ]
            )
            if (
                existing
                and EVIDENCE_PRIORITY_BUCKET_RANK.get(existing_bucket, 0)
                >= EVIDENCE_PRIORITY_BUCKET_RANK.get(bucket_name, 0)
            ):
                retained = dict(existing)
                retained["claim_ids"] = merged_claim_ids
                result[evidence_id] = retained
                continue
            result[evidence_id] = {
                "evidence_id": evidence_id,
                "priority_bucket": bucket_name,
                "claim_ids": merged_claim_ids,
                "recommended_usage": (
                    str(row.get("recommended_usage", "") or "").strip()
                    or str(existing.get("recommended_usage", "") or "").strip()
                ),
                "source_section": (
                    str(row.get("source_section", "") or "").strip()
                    or str(existing.get("source_section", "") or "").strip()
                ),
                "reason": (
                    str(row.get("reason", "") or "").strip()
                    or str(existing.get("reason", "") or "").strip()
                ),
            }
    return result


def _citation_intent_lookup(citation_intent_seed: dict[str, Any]) -> dict[str, dict[str, Any]]:
    intents = (
        citation_intent_seed.get("intents", [])
        if isinstance(citation_intent_seed.get("intents", []), list)
        else []
    )
    lookup: dict[str, dict[str, Any]] = {}
    for intent in intents:
        if not isinstance(intent, dict):
            continue
        intent_id = str(intent.get("intent_id", "") or "").strip()
        if intent_id:
            lookup[intent_id] = intent
    return lookup


def _figure_card_lookup(figure_cards_manifest: dict[str, Any]) -> dict[str, dict[str, Any]]:
    cards = (
        figure_cards_manifest.get("figure_cards", [])
        if isinstance(figure_cards_manifest.get("figure_cards", []), list)
        else []
    )
    lookup: dict[str, dict[str, Any]] = {}
    for card in cards:
        if not isinstance(card, dict):
            continue
        figure_id = str(card.get("figure_id", "") or "").strip()
        if figure_id:
            lookup[figure_id] = card
    return lookup


def _approved_figure_card_lookup(
    figure_cards_manifest: dict[str, Any],
    writeup_manifest: dict[str, Any] | None,
) -> dict[str, dict[str, Any]]:
    manifest = writeup_manifest if isinstance(writeup_manifest, dict) else {}
    approved_main_filenames = {
        str(item or "").strip()
        for item in (
            manifest.get("approved_main_figures", [])
            if isinstance(manifest.get("approved_main_figures", []), list)
            else []
        )
        if str(item or "").strip()
    }
    approved_appendix_filenames = {
        str(item or "").strip()
        for item in (
            manifest.get("approved_appendix_figures", [])
            if isinstance(manifest.get("approved_appendix_figures", []), list)
            else []
        )
        if str(item or "").strip()
    }
    approved_statuses = {
        "main": {"approved_main", "approved_main_heuristic"},
        "appendix": {"approved_appendix", "approved_appendix_heuristic"},
    }
    lookup: dict[str, dict[str, Any]] = {}
    for figure_id, card in _figure_card_lookup(figure_cards_manifest).items():
        raw_figure_type = str(card.get("figure_type", "") or "").strip().lower()
        figure_type = "appendix" if raw_figure_type == "appendix" else "main"
        filename = Path(str(card.get("figure_path", "") or "").strip()).name
        review_status = str(card.get("review_status", "") or "").strip().lower()
        if figure_type == "main":
            if (
                filename not in approved_main_filenames
                or review_status not in approved_statuses["main"]
            ):
                continue
        elif figure_type == "appendix":
            if (
                filename not in approved_appendix_filenames
                or review_status not in approved_statuses["appendix"]
            ):
                continue
        lookup[figure_id] = card
    return lookup


def _section_input_paths(writeup_manifest: dict[str, Any], project_dir: Path) -> dict[str, str]:
    section_inputs = (
        writeup_manifest.get("section_inputs", {})
        if isinstance(writeup_manifest.get("section_inputs", {}), dict)
        else {}
    )
    writeup_inputs_dir = project_dir / "writeup_inputs"
    result: dict[str, str] = {}
    for section_id in SIX_SECTION_ORDER:
        relative_path = str(section_inputs.get(section_id, "") or "").strip()
        if relative_path:
            result[section_id] = str((writeup_inputs_dir / relative_path).resolve())
    return result


def _unique_path_list(values: list[Any]) -> list[str]:
    result: list[str] = []
    for value in values:
        text = str(value or "").strip()
        if text and text not in result:
            result.append(text)
    return result


def _route_input_scope_paths(route_inputs: dict[str, Any], *field_names: str) -> list[str]:
    collected: list[Any] = []
    for field_name in field_names:
        raw_values = route_inputs.get(field_name, [])
        if not isinstance(raw_values, list):
            continue
        collected.extend(raw_values)
    return _unique_path_list(collected)


def _compact_text(value: Any, *, limit: int = 600) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 3)].rstrip() + "..."


def _compact_string_items(
    values: Any,
    *,
    max_items: int = 5,
    item_limit: int = 180,
) -> list[str]:
    if not isinstance(values, list):
        return []
    result: list[str] = []
    for value in values:
        compact = _compact_text(value, limit=item_limit)
        if compact:
            result.append(compact)
        if len(result) >= max_items:
            break
    return result


def _compact_metric_rows(values: Any, *, max_items: int = 4) -> list[dict[str, Any]]:
    if not isinstance(values, list):
        return []
    compact_rows: list[dict[str, Any]] = []
    for row in values:
        if not isinstance(row, dict):
            continue
        compact_row = {
            "metric_name": str(row.get("metric_name", "") or "").strip(),
            "metric_value": row.get("metric_value"),
            "effect_direction": str(row.get("effect_direction", "") or "").strip(),
            "is_baseline_metric": bool(row.get("is_baseline_metric", False)),
        }
        if compact_row["metric_name"]:
            compact_rows.append(compact_row)
        if len(compact_rows) >= max_items:
            break
    return compact_rows


def _compact_claim_summaries(values: Any, *, max_items: int = 4) -> list[dict[str, Any]]:
    if not isinstance(values, list):
        return []
    result: list[dict[str, Any]] = []
    for row in values:
        if not isinstance(row, dict):
            continue
        claim_id = str(row.get("claim_id", "") or "").strip()
        if not claim_id:
            continue
        result.append(
            {
                "claim_id": claim_id,
                "section": str(row.get("section", "") or row.get("section_id", "") or "").strip(),
                "summary": _compact_text(
                    row.get("summary", "") or row.get("claim_text", "") or "",
                    limit=220,
                ),
            }
        )
        if len(result) >= max_items:
            break
    return result


def _compact_artifact_summaries(values: Any, *, max_items: int = 4) -> list[dict[str, Any]]:
    if not isinstance(values, list):
        return []
    result: list[dict[str, Any]] = []
    for row in values:
        if not isinstance(row, dict):
            continue
        artifact_id = str(row.get("artifact_id", "") or "").strip()
        if not artifact_id:
            continue
        result.append(
            {
                "artifact_id": artifact_id,
                "placement": str(row.get("placement", "") or row.get("section", "") or "").strip(),
                "purpose": str(row.get("artifact_purpose", "") or row.get("purpose", "") or "").strip(),
                "summary": _compact_text(
                    row.get("summary", "") or row.get("caption_intent", "") or "",
                    limit=220,
                ),
            }
        )
        if len(result) >= max_items:
            break
    return result


def _build_route_start_summary(
    *,
    research_packet: dict[str, Any],
    core_brief: dict[str, Any],
    constraints: dict[str, Any],
    claim_lookup: dict[str, dict[str, Any]],
    seed_evidence: dict[str, dict[str, Any]],
    figure_lookup: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    stage_path = _compact_string_items(
        (
            (
                core_brief.get("experiment_protocol", {})
                if isinstance(core_brief.get("experiment_protocol", {}), dict)
                else {}
            ).get("stage_path", [])
        ),
        max_items=6,
        item_limit=80,
    )
    return {
        "paper_title": str(
            core_brief.get("paper_title", "")
            or research_packet.get("paper_title", "")
            or ""
        ).strip(),
        "goal": str(
            core_brief.get("goal", "")
            or research_packet.get("research_question", "")
            or ""
        ).strip(),
        "research_question": str(research_packet.get("research_question", "") or "").strip(),
        "domain": str(
            core_brief.get("domain", "")
            or research_packet.get("domain", "")
            or ""
        ).strip(),
        "venue": str(constraints.get("venue", "") or "").strip(),
        "main_text_page_target": int(
            constraints.get("main_text_page_target", constraints.get("page_limit", 0)) or 0
        ),
        "main_text_page_policy": str(
            constraints.get("main_text_page_policy", "exact") or "exact"
        ).strip().lower()
        or "exact",
        "paper_facing_hypothesis_summary": _compact_text(
            core_brief.get("paper_facing_hypothesis", "")
            or research_packet.get("hypothesis", "")
            or "",
            limit=700,
        ),
        "method_summary": _compact_text(
            research_packet.get("method_summary", ""),
            limit=360,
        ),
        "evidence_stance": str(core_brief.get("evidence_stance", "") or "").strip(),
        "key_findings": _compact_string_items(
            core_brief.get("key_findings", []),
            max_items=4,
            item_limit=200,
        ),
        "ranked_numeric_metrics": _compact_metric_rows(
            core_brief.get("ranked_numeric_metrics", []),
            max_items=4,
        ),
        "stage_path": stage_path,
        "main_claim_summaries": _compact_claim_summaries(
            core_brief.get("main_claim_summaries", []),
            max_items=4,
        ),
        "main_artifact_summaries": _compact_artifact_summaries(
            core_brief.get("main_artifact_summaries", []),
            max_items=4,
        ),
        "available_claim_id_count": len(claim_lookup),
        "must_use_evidence_id_count": sum(
            1
            for row in seed_evidence.values()
            if row.get("priority_bucket") == "must_use_by_default"
        ),
        "must_consider_evidence_id_count": sum(
            1
            for row in seed_evidence.values()
            if row.get("priority_bucket") == "must_consider"
        ),
        "available_figure_id_count": len(figure_lookup),
    }


def _load_projection_inputs(project_dir: Path) -> dict[str, Any]:
    manifest = _read_json(project_dir / "multimodal_project_manifest.json")
    package_build_validation = _validate_package_build_core_artifacts(project_dir)
    if not bool(package_build_validation.get("valid", False)):
        raise ValueError("package_build_core_artifact_validation_failed")
    package_build = (
        manifest.get("package_build", {})
        if isinstance(manifest.get("package_build", {}), dict)
        else {}
    )
    core_artifacts = (
        package_build.get("core_artifacts", {})
        if isinstance(package_build.get("core_artifacts", {}), dict)
        else {}
    )

    def _artifact_path(key: str, fallback: str) -> Path:
        entry = core_artifacts.get(key, {}) if isinstance(core_artifacts.get(key, {}), dict) else {}
        raw_path = str(
            entry.get("path", "") or entry.get("relative_path", "") or ""
        ).strip()
        if raw_path:
            return (project_dir / raw_path).resolve()
        return (project_dir / fallback).resolve()

    research_packet = _read_json(_artifact_path("research_packet_json", "research_packet.json"))
    evidence_ledger = _read_json(_artifact_path("evidence_ledger_json", "evidence_ledger.json"))
    figure_review = _read_json(_artifact_path("figure_review_json", "figure_review.json"))
    writeup_manifest = _read_json(
        _artifact_path("writeup_inputs_manifest_json", "writeup_inputs/manifest.json")
    )
    core_brief = _read_json(project_dir / "writeup_inputs" / "core_brief.json")
    claim_graph = _read_json(_artifact_path("claim_graph_json", "claim_graph.json"))
    artifact_plan = _read_json(_artifact_path("artifact_plan_json", "artifact_plan.json"))
    evidence_priority_seed = _read_json(project_dir / "evidence_priority_seed.json")
    citation_intent_seed = _read_json(project_dir / "citation_intent_seed.json")
    citation_candidates = _read_json(
        _artifact_path("citation_candidates_json", "citation_candidates.json")
    )
    figure_cards_manifest = _read_json(project_dir / "figure_cards" / "manifest.json")
    section_input_paths = _section_input_paths(writeup_manifest, project_dir)
    constraints = (
        research_packet.get("constraints", {})
        if isinstance(research_packet.get("constraints", {}), dict)
        else {}
    )
    claim_lookup = _claim_lookup(claim_graph)
    evidence_lookup = _evidence_lookup(evidence_ledger, evidence_priority_seed)
    seed_evidence = _seed_evidence_lookup(evidence_priority_seed)
    citation_lookup = _citation_intent_lookup(citation_intent_seed)
    figure_lookup = _approved_figure_card_lookup(
        figure_cards_manifest,
        writeup_manifest,
    )
    route_start_summary = _build_route_start_summary(
        research_packet=research_packet,
        core_brief=core_brief,
        constraints=constraints,
        claim_lookup=claim_lookup,
        seed_evidence=seed_evidence,
        figure_lookup=figure_lookup,
    )
    return {
        "manifest": manifest,
        "research_packet": research_packet,
        "evidence_ledger": evidence_ledger,
        "figure_review": figure_review,
        "writeup_manifest": writeup_manifest,
        "core_brief": core_brief,
        "claim_graph": claim_graph,
        "artifact_plan": artifact_plan,
        "evidence_priority_seed": evidence_priority_seed,
        "citation_intent_seed": citation_intent_seed,
        "citation_candidates": citation_candidates,
        "figure_cards_manifest": figure_cards_manifest,
        "section_input_paths": section_input_paths,
        "constraints": constraints,
        "claim_lookup": claim_lookup,
        "evidence_lookup": evidence_lookup,
        "seed_evidence": seed_evidence,
        "citation_lookup": citation_lookup,
        "figure_lookup": figure_lookup,
        "route_start_summary": route_start_summary,
    }


def _constraint_profile_payload(*, constraints: dict[str, Any]) -> dict[str, Any]:
    page_limit = int(constraints.get("page_limit", 0) or 0)
    main_text_page_target = int(
        constraints.get("main_text_page_target", page_limit) or 0
    )
    configured_page_policy = str(
        getattr(PaperConfig, "MULTIMODAL_MAIN_TEXT_PAGE_POLICY", "") or ""
    ).strip().lower()
    if configured_page_policy not in {"exact", "upper_bound"}:
        configured_page_policy = str(
            constraints.get("main_text_page_policy", "exact") or "exact"
        ).strip().lower()
    configured_page_target = int(
        getattr(PaperConfig, "MULTIMODAL_MAIN_TEXT_PAGE_TARGET", main_text_page_target)
        or 0
    )
    if configured_page_target > 0:
        main_text_page_target = configured_page_target
    return {
        "schema_version": CONSTRAINT_PROFILE_SCHEMA_VERSION,
        "venue": str(constraints.get("venue", "") or "").strip(),
        "page_limit": page_limit,
        "main_text_page_target": main_text_page_target,
        "main_text_page_policy": configured_page_policy or "exact",
        "main_text_page_constraint": str(
            constraints.get("main_text_page_constraint", "hard") or "hard"
        ).strip().lower()
        or "hard",
    }


def _paper_context_compact_payload(
    *,
    research_packet: dict[str, Any],
    core_brief: dict[str, Any],
    route_start_summary: dict[str, Any],
    constraint_profile: dict[str, Any],
) -> dict[str, Any]:
    return {
        "schema_version": PAPER_CONTEXT_COMPACT_SCHEMA_VERSION,
        "paper_title": str(route_start_summary.get("paper_title", "") or "").strip(),
        "goal": str(route_start_summary.get("goal", "") or "").strip(),
        "research_question": str(
            route_start_summary.get("research_question", "") or ""
        ).strip(),
        "domain": str(route_start_summary.get("domain", "") or "").strip(),
        "venue": str(constraint_profile.get("venue", "") or "").strip(),
        "page_constraints": constraint_profile,
        "paper_facing_hypothesis_summary": str(
            route_start_summary.get("paper_facing_hypothesis_summary", "") or ""
        ).strip(),
        "method_summary": str(route_start_summary.get("method_summary", "") or "").strip(),
        "evidence_stance": str(route_start_summary.get("evidence_stance", "") or "").strip(),
        "key_findings": _compact_string_items(core_brief.get("key_findings", []), max_items=6),
        "ranked_numeric_metrics": _compact_metric_rows(
            core_brief.get("ranked_numeric_metrics", []),
            max_items=6,
        ),
        "stage_path": _compact_string_items(
            route_start_summary.get("stage_path", []),
            max_items=8,
            item_limit=120,
        ),
    }


def _claim_index_payload(*, claim_lookup: dict[str, dict[str, Any]]) -> dict[str, Any]:
    claims: list[dict[str, Any]] = []
    for claim_id, claim in claim_lookup.items():
        claims.append(
            {
                "claim_id": claim_id,
                "claim_text": str(claim.get("claim_text", "") or "").strip(),
                "main_text_eligible": bool(claim.get("main_text_eligible", False)),
                "recommended_section": str(
                    claim.get("recommended_section", "") or ""
                ).strip(),
                "supporting_evidence_ids": _normalize_string_list(
                    claim.get("supporting_evidence_ids", [])
                ),
                "counter_evidence_ids": _normalize_string_list(
                    claim.get("counter_evidence_ids", [])
                ),
            }
        )
    return {
        "schema_version": CLAIM_INDEX_SCHEMA_VERSION,
        "claim_count": len(claims),
        "claims": claims,
    }


def _evidence_numeric_summary(row: dict[str, Any]) -> str:
    metric_name = str(row.get("metric_name", "") or row.get("name", "") or "").strip()
    metric_value = row.get("metric_value", row.get("value"))
    if metric_name and metric_value not in {None, ""}:
        return f"{metric_name}: {metric_value}"
    summary = str(
        row.get("summary", "") or row.get("result_summary", "") or row.get("caption", "") or ""
    ).strip()
    return _compact_text(summary, limit=180)


def _evidence_strength_tag(*, seed_row: dict[str, Any]) -> str:
    bucket = str(seed_row.get("priority_bucket", "") or "").strip()
    if bucket == "must_use_by_default":
        return "primary"
    if bucket == "must_consider":
        return "supporting"
    if bucket == "appendix_only":
        return "appendix_only"
    if bucket == "do_not_use_as_support":
        return "blocked"
    return "contextual"


def _evidence_provenance_pointer(*, row: dict[str, Any]) -> str:
    for key in (
        "source_artifact_key",
        "source_artifact_path",
        "artifact_id",
        "source_stage",
        "evidence_id",
    ):
        value = str(row.get(key, "") or "").strip()
        if value:
            return value
    return ""


def _evidence_index_payload(
    *,
    evidence_lookup: dict[str, dict[str, Any]],
    seed_evidence: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for evidence_id, row in evidence_lookup.items():
        seed_row = seed_evidence.get(evidence_id, {})
        strength_tag = _evidence_strength_tag(seed_row=seed_row)
        if strength_tag == "blocked":
            continue
        rows.append(
            {
                "evidence_id": evidence_id,
                "recommended_usage": str(row.get("recommended_usage", "") or "").strip(),
                "source_section": str(row.get("source_section", "") or "").strip(),
                "numeric_summary": _evidence_numeric_summary(row),
                "provenance_pointer": _evidence_provenance_pointer(row=row),
                "strength_tag": strength_tag,
                "claim_ids": _normalize_string_list(seed_row.get("claim_ids", [])),
            }
        )
    return {
        "schema_version": EVIDENCE_INDEX_SCHEMA_VERSION,
        "evidence_count": len(rows),
        "evidence_rows": rows,
    }


def _figure_inventory_payload(
    *,
    manifest: dict[str, Any],
    figure_review: dict[str, Any],
    writeup_manifest: dict[str, Any] | None,
    figure_lookup: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    writeup = writeup_manifest if isinstance(writeup_manifest, dict) else {}
    approved_main_figures = {
        str(item or "").strip()
        for item in (
            writeup.get("approved_main_figures", [])
            if isinstance(writeup.get("approved_main_figures", []), list)
            else []
        )
        if str(item or "").strip()
    }
    approved_appendix_figures = {
        str(item or "").strip()
        for item in (
            writeup.get("approved_appendix_figures", [])
            if isinstance(writeup.get("approved_appendix_figures", []), list)
            else []
        )
        if str(item or "").strip()
    }
    summary = (
        figure_review.get("summary", {})
        if isinstance(figure_review.get("summary", {}), dict)
        else {}
    )
    figures: list[dict[str, Any]] = []
    for figure_id, figure_row in figure_lookup.items():
        raw_figure_type = str(figure_row.get("figure_type", "") or "").strip().lower()
        figure_type = "appendix" if raw_figure_type == "appendix" else "main"
        filename = Path(str(figure_row.get("figure_path", "") or "").strip()).name
        review_status = str(figure_row.get("review_status", "") or "").strip().lower()
        if figure_type == "main":
            if filename not in approved_main_figures or review_status not in {
                "approved_main",
                "approved_main_heuristic",
            }:
                continue
        elif figure_type == "appendix":
            if filename not in approved_appendix_figures or review_status not in {
                "approved_appendix",
                "approved_appendix_heuristic",
            }:
                continue
        figures.append(
            {
                "figure_id": figure_id,
                "figure_type": figure_type,
                "allowed_locations": _normalize_string_list(
                    figure_row.get("allowed_locations", [])
                ),
                "allowed_claim_ids": _normalize_string_list(
                    figure_row.get("allowed_claim_ids", [])
                ),
                "data_source_ids": _normalize_string_list(
                    figure_row.get("data_source_ids", [])
                ),
                "review_status": str(figure_row.get("review_status", "") or "").strip(),
            }
        )
    return {
        "schema_version": FIGURE_INVENTORY_SCHEMA_VERSION,
        "approved_main_figure_count": int(
            summary.get(
                "approved_main_figure_count",
                len(
                    writeup.get("approved_main_figures", [])
                    if isinstance(writeup.get("approved_main_figures", []), list)
                    else []
                ),
            )
            or 0
        ),
        "main_figures": _normalize_string_list(
            writeup.get("approved_main_figures", [])
        ),
        "appendix_figures": _normalize_string_list(
            writeup.get("approved_appendix_figures", [])
        ),
        "figure_cards": figures,
    }


def _citation_index_payload(
    *,
    citation_lookup: dict[str, dict[str, Any]],
    citation_candidates: dict[str, Any],
) -> dict[str, Any]:
    candidates = (
        citation_candidates.get("candidates", [])
        if isinstance(citation_candidates.get("candidates", []), list)
        else []
    )
    candidate_index: dict[str, dict[str, Any]] = {}
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        candidate_id = str(
            candidate.get("citation_id", "") or candidate.get("cite_key", "") or ""
        ).strip()
        if candidate_id:
            candidate_index[candidate_id] = candidate
    intents: list[dict[str, Any]] = []
    for intent_id, intent in citation_lookup.items():
        candidate_ids = _normalize_string_list(intent.get("candidate_citation_ids", []))
        intents.append(
            {
                "intent_id": intent_id,
                "section": str(intent.get("section", "") or "").strip(),
                "purpose": str(intent.get("purpose", "") or "").strip(),
                "strength": str(intent.get("strength", "") or "").strip(),
                "candidate_citation_ids": candidate_ids,
                "candidate_titles": [
                    str(candidate_index.get(candidate_id, {}).get("title", "") or "").strip()
                    for candidate_id in candidate_ids
                    if str(candidate_index.get(candidate_id, {}).get("title", "") or "").strip()
                ],
                "related_claim_ids": _normalize_string_list(
                    intent.get("related_claim_ids", [])
                ),
            }
        )
    return {
        "schema_version": CITATION_INDEX_SCHEMA_VERSION,
        "intent_count": len(intents),
        "intents": intents,
    }


def _section_packet_summary(section_payload: dict[str, Any]) -> str:
    notes = section_payload.get("notes", [])
    if isinstance(notes, list) and notes:
        return _compact_text(" ".join(str(item or "") for item in notes), limit=220)
    if isinstance(section_payload.get("summary", ""), str):
        return _compact_text(section_payload.get("summary", ""), limit=220)
    return ""


def _section_source_packet_payload(
    *,
    section_id: str,
    section_input_path: str,
    claim_lookup: dict[str, dict[str, Any]],
    evidence_index: dict[str, Any],
    citation_index: dict[str, Any],
    figure_inventory: dict[str, Any],
) -> dict[str, Any]:
    section_payload = _read_json(Path(section_input_path))
    evidence_rows = (
        evidence_index.get("evidence_rows", [])
        if isinstance(evidence_index.get("evidence_rows", []), list)
        else []
    )
    citation_rows = (
        citation_index.get("intents", [])
        if isinstance(citation_index.get("intents", []), list)
        else []
    )
    figure_rows = (
        figure_inventory.get("figure_cards", [])
        if isinstance(figure_inventory.get("figure_cards", []), list)
        else []
    )
    claims = [
        {
            "claim_id": claim_id,
            "claim_text": str(claim.get("claim_text", "") or "").strip(),
            "main_text_eligible": bool(claim.get("main_text_eligible", False)),
            "supporting_evidence_ids": _normalize_string_list(
                claim.get("supporting_evidence_ids", [])
            ),
        }
        for claim_id, claim in claim_lookup.items()
        if str(claim.get("recommended_section", "") or "").strip() == section_id
    ]
    section_evidence = [
        row
        for row in evidence_rows
        if str(row.get("source_section", "") or "").strip() == section_id
    ]
    section_citations = [
        row
        for row in citation_rows
        if str(row.get("section", "") or "").strip() == section_id
    ]
    section_figures = [
        row
        for row in figure_rows
        if section_id in _normalize_string_list(row.get("allowed_locations", []))
    ]
    return {
        "schema_version": SECTION_SOURCE_PACKET_SCHEMA_VERSION,
        "section_id": section_id,
        "section_title": SECTION_TITLES[section_id],
        "section_input_path": str(section_input_path),
        "section_source_summary": _section_packet_summary(section_payload),
        "claim_rows": claims,
        "evidence_rows": section_evidence,
        "citation_rows": section_citations,
        "figure_rows": section_figures,
    }


def _reference_layout_profile_payload(reference_dir: Path | None = None) -> dict[str, Any]:
    resolved_reference_dir = Path(reference_dir or (REPO_ROOT / "references")).resolve()
    cache_key = str(resolved_reference_dir)
    if cache_key in _REFERENCE_LAYOUT_PROFILE_CACHE:
        return _REFERENCE_LAYOUT_PROFILE_CACHE[cache_key]

    reference_papers: list[dict[str, Any]] = []
    format_observations = [
        "Treat the local reference PDFs as proceedings-style layout exemplars: dense two-column main text, compact section headings, and evidence-bearing figures or tables integrated into the argument.",
        "When the main text misses an exact page target, expand evidence-backed prose in Abstract, Introduction, Related Work, Methodology, Experiments, and Conclusion before changing float sizes or moving backmatter.",
        "Keep References and Appendix in the same proceedings double-column flow as the main paper; appendix figures or tables may span columns only when readability requires it.",
    ]
    section_markers = [
        "abstract",
        "introduction",
        "related work",
        "method",
        "methodology",
        "experiments",
        "results",
        "conclusion",
        "references",
        "appendix",
    ]

    pdf_paths = sorted(resolved_reference_dir.glob("*.pdf")) if resolved_reference_dir.exists() else []
    try:
        reader_cls = import_pdf_reader()
    except ModuleNotFoundError:
        reader_cls = None

    for pdf_path in pdf_paths[:8]:
        row: dict[str, Any] = {
            "filename": pdf_path.name,
            "path": str(pdf_path),
            "page_count": 0,
            "visible_section_markers": [],
            "first_page_excerpt": "",
            "extraction_status": "not_attempted",
        }
        if reader_cls is None:
            row["extraction_status"] = "pdf_reader_unavailable"
            reference_papers.append(row)
            continue
        try:
            reader = reader_cls(str(pdf_path))
            pages = list(getattr(reader, "pages", []) or [])
            row["page_count"] = len(pages)
            extracted_pages: list[str] = []
            for page in pages[:2]:
                try:
                    extracted_pages.append(str(page.extract_text() or ""))
                except Exception:
                    extracted_pages.append("")
            extracted_text = "\n".join(extracted_pages).strip()
            lowered_text = extracted_text.lower()
            row["visible_section_markers"] = [
                marker for marker in section_markers if marker in lowered_text
            ]
            row["first_page_excerpt"] = re.sub(r"\s+", " ", extracted_text)[:900]
            row["extraction_status"] = "ok"
        except Exception as exc:
            row["extraction_status"] = "failed"
            row["extraction_error"] = f"{type(exc).__name__}: {exc}"
        reference_papers.append(row)

    payload = {
        "schema_version": REFERENCE_LAYOUT_PROFILE_SCHEMA_VERSION,
        "source_dir": str(resolved_reference_dir),
        "reference_pdf_count": len(reference_papers),
        "main_text_revision_priority": [
            "Abstract",
            "Introduction",
            "Related Work",
            "Methodology",
            "Experiments",
            "Conclusion",
        ],
        "appendix_layout_policy": (
            "Use the same proceedings double-column layout logic as the main paper; avoid "
            "single-column appendix switches, while allowing wider figure/table spans when "
            "they are necessary for readability."
        ),
        "format_observations": format_observations,
        "reference_papers": reference_papers,
    }
    _REFERENCE_LAYOUT_PROFILE_CACHE[cache_key] = payload
    return payload


def _materialize_projection_artifacts(project_dir: Path) -> dict[str, Any]:
    stage_paths = build_paper_stage_paths(project_dir)
    for key in ("paper_stage_dir", "core_dir", "bundles_dir", "planner_dir", "reviews_dir", "section_source_packets_dir"):
        Path(stage_paths[key]).mkdir(parents=True, exist_ok=True)

    inputs = _load_projection_inputs(project_dir)
    constraint_profile = _constraint_profile_payload(constraints=inputs["constraints"])
    paper_context = _paper_context_compact_payload(
        research_packet=inputs["research_packet"],
        core_brief=inputs["core_brief"],
        route_start_summary=inputs["route_start_summary"],
        constraint_profile=constraint_profile,
    )
    claim_index = _claim_index_payload(claim_lookup=inputs["claim_lookup"])
    evidence_index = _evidence_index_payload(
        evidence_lookup=inputs["evidence_lookup"],
        seed_evidence=inputs["seed_evidence"],
    )
    figure_inventory = _figure_inventory_payload(
        manifest=inputs["manifest"],
        figure_review=inputs["figure_review"],
        writeup_manifest=inputs["writeup_manifest"],
        figure_lookup=inputs["figure_lookup"],
    )
    citation_index = _citation_index_payload(
        citation_lookup=inputs["citation_lookup"],
        citation_candidates=inputs["citation_candidates"],
    )
    reference_layout_profile = _reference_layout_profile_payload()

    atomic_write_json(stage_paths["paper_context_compact_path"], paper_context, ensure_ascii=False, indent=2)
    atomic_write_json(stage_paths["claim_index_path"], claim_index, ensure_ascii=False, indent=2)
    atomic_write_json(stage_paths["evidence_index_path"], evidence_index, ensure_ascii=False, indent=2)
    atomic_write_json(stage_paths["figure_inventory_path"], figure_inventory, ensure_ascii=False, indent=2)
    atomic_write_json(stage_paths["citation_index_path"], citation_index, ensure_ascii=False, indent=2)
    atomic_write_json(stage_paths["constraint_profile_path"], constraint_profile, ensure_ascii=False, indent=2)
    atomic_write_json(stage_paths["reference_layout_profile_path"], reference_layout_profile, ensure_ascii=False, indent=2)

    section_source_summaries: list[dict[str, Any]] = []
    section_packet_paths: dict[str, str] = {}
    for section_id, section_input_path in inputs["section_input_paths"].items():
        packet_payload = _section_source_packet_payload(
            section_id=section_id,
            section_input_path=section_input_path,
            claim_lookup=inputs["claim_lookup"],
            evidence_index=evidence_index,
            citation_index=citation_index,
            figure_inventory=figure_inventory,
        )
        packet_path = stage_paths["section_source_packets_dir"] / f"{section_id}.json"
        atomic_write_json(packet_path, packet_payload, ensure_ascii=False, indent=2)
        section_packet_paths[section_id] = str(packet_path)
        section_source_summaries.append(
            {
                "section_id": section_id,
                "summary": str(packet_payload.get("section_source_summary", "") or "").strip(),
                "claim_count": len(packet_payload.get("claim_rows", [])),
                "evidence_count": len(packet_payload.get("evidence_rows", [])),
                "citation_count": len(packet_payload.get("citation_rows", [])),
                "figure_count": len(packet_payload.get("figure_rows", [])),
            }
        )

    if not Path(stage_paths["plan_patch_path"]).exists():
        atomic_write_json(
            stage_paths["plan_patch_path"],
            {
                "schema_version": PLAN_PATCH_SCHEMA_VERSION,
                "patches": [],
            },
            ensure_ascii=False,
            indent=2,
        )

    return {
        "stage_paths": stage_paths,
        "inputs": inputs,
        "constraint_profile": constraint_profile,
        "paper_context": paper_context,
        "claim_index": claim_index,
        "evidence_index": evidence_index,
        "figure_inventory": figure_inventory,
        "citation_index": citation_index,
        "reference_layout_profile": reference_layout_profile,
        "section_source_summaries": section_source_summaries,
        "section_packet_paths": section_packet_paths,
    }


def _planner_input_bundle_payload(
    *,
    project_dir: Path,
    projection: dict[str, Any],
) -> dict[str, Any]:
    stage_paths = projection["stage_paths"]
    return {
        "schema_version": PLANNER_INPUT_BUNDLE_SCHEMA_VERSION,
        "role": "planner",
        "bundle_scope": "projected_only",
        "paper_context_compact_path": str(stage_paths["paper_context_compact_path"]),
        "claim_index_path": str(stage_paths["claim_index_path"]),
        "evidence_index_path": str(stage_paths["evidence_index_path"]),
        "figure_inventory_path": str(stage_paths["figure_inventory_path"]),
        "citation_index_path": str(stage_paths["citation_index_path"]),
        "reference_layout_profile_path": str(stage_paths["reference_layout_profile_path"]),
        "section_source_summaries": projection["section_source_summaries"],
        "section_source_packet_paths": projection["section_packet_paths"],
        "paper_plan_output_path": str(stage_paths["paper_plan_path"]),
        "visible_input_paths": [
            str(stage_paths["paper_context_compact_path"]),
            str(stage_paths["claim_index_path"]),
            str(stage_paths["evidence_index_path"]),
            str(stage_paths["figure_inventory_path"]),
            str(stage_paths["citation_index_path"]),
            str(stage_paths["reference_layout_profile_path"]),
            *projection["section_packet_paths"].values(),
        ],
        "visible_output_paths": [str(stage_paths["paper_plan_path"])],
        "project_dir": str(project_dir),
    }


def _writer_draft_bundle_payload(
    *,
    project_dir: Path,
    projection: dict[str, Any],
    output_schema_path: Path,
) -> dict[str, Any]:
    stage_paths = projection["stage_paths"]
    page_constraints = projection["constraint_profile"]
    figure_inventory = projection["figure_inventory"]
    return {
        "schema_version": WRITER_DRAFT_BUNDLE_SCHEMA_VERSION,
        "role": "writer",
        "mode": "draft",
        "page_constraints": page_constraints,
        "approved_main_figure_count": int(
            figure_inventory.get("approved_main_figure_count", 0) or 0
        ),
        "main_figures": _normalize_string_list(figure_inventory.get("main_figures", [])),
        "appendix_figures": _normalize_string_list(figure_inventory.get("appendix_figures", [])),
        "paper_plan_path": str(stage_paths["paper_plan_path"]),
        "paper_context_compact_path": str(stage_paths["paper_context_compact_path"]),
        "section_source_packet_paths": projection["section_packet_paths"],
        "seed_draft_path": str(project_dir / "paper.md"),
        "paper_output_path": str(project_dir / "paper_codex.md"),
        "writer_notes_output_path": str(project_dir / "codex_route" / "draft" / "paper_improvement_notes.md"),
        "claim_policy_output_path": str(project_dir / "codex_route" / "draft" / "claim_policy.json"),
        "section_tasks_output_path": str(project_dir / "codex_route" / "draft" / "section_tasks.json"),
        "evidence_priority_map_output_path": str(project_dir / "codex_route" / "draft" / "evidence_priority_map.json"),
        "sentence_manifest_output_path": str(project_dir / "codex_route" / "draft" / "sentence_manifest.json"),
        "section_support_maps_dir": str(project_dir / "codex_route" / "draft" / SECTION_SUPPORT_MAPS_DIRNAME),
        "section_support_manifest_output_path": str(project_dir / "codex_route" / "draft" / SECTION_SUPPORT_MAPS_DIRNAME / "manifest.json"),
        "revision_response_output_path": str(stage_paths["writer_revision_response_path"]),
        "output_schema_path": str(output_schema_path),
        "visible_input_paths": [
            str(stage_paths["paper_plan_path"]),
            str(stage_paths["paper_context_compact_path"]),
            str(project_dir / "paper.md"),
            *projection["section_packet_paths"].values(),
        ],
    }


def _issue_target_section_ids(issue_packet: dict[str, Any]) -> list[str]:
    def _is_actionable_issue(issue: Any) -> bool:
        if not isinstance(issue, dict):
            return False
        issue_id = str(issue.get("issue_id", "") or "").strip()
        status = str(issue.get("status", "") or "").strip().lower()
        return bool(issue_id) and status not in {"fixed", "stale"}

    issues = issue_packet.get("issues", []) if isinstance(issue_packet.get("issues", []), list) else []
    section_ids: list[str] = []
    actionable_issue_seen = False
    for issue in issues:
        if not _is_actionable_issue(issue):
            continue
        actionable_issue_seen = True
        section_id = _normalize_section_id(issue.get("section_id", ""))
        if section_id and section_id not in section_ids:
            section_ids.append(section_id)
    if section_ids:
        return section_ids
    if actionable_issue_seen or not issues:
        return list(SIX_SECTION_ORDER)
    return []


def _writer_revision_bundle_payload(
    *,
    project_dir: Path,
    projection: dict[str, Any],
    review_issue_packet_path: Path,
    output_schema_path: Path,
    plan_patch_path: Path | None = None,
) -> dict[str, Any]:
    stage_paths = projection["stage_paths"]
    issue_packet = _read_json(review_issue_packet_path)
    page_constraints = projection["constraint_profile"]
    figure_inventory = projection["figure_inventory"]
    target_sections = _issue_target_section_ids(issue_packet)
    section_packet_paths = {
        section_id: projection["section_packet_paths"][section_id]
        for section_id in target_sections
        if section_id in projection["section_packet_paths"]
    }
    support_manifest = _read_json(project_dir / "codex_route" / "draft" / SECTION_SUPPORT_MAPS_DIRNAME / "manifest.json")
    support_sections = (
        support_manifest.get("sections", [])
        if isinstance(support_manifest.get("sections", []), list)
        else []
    )
    target_support_map_paths = [
        str(section.get("path", "") or "").strip()
        for section in support_sections
        if isinstance(section, dict)
        and str(section.get("section_id", "") or "").strip() in section_packet_paths
        and str(section.get("path", "") or "").strip()
    ]
    return {
        "schema_version": WRITER_REVISION_BUNDLE_SCHEMA_VERSION,
        "role": "writer",
        "mode": "revision",
        "page_constraints": page_constraints,
        "approved_main_figure_count": int(
            figure_inventory.get("approved_main_figure_count", 0) or 0
        ),
        "main_figures": _normalize_string_list(figure_inventory.get("main_figures", [])),
        "appendix_figures": _normalize_string_list(figure_inventory.get("appendix_figures", [])),
        "paper_plan_path": str(stage_paths["paper_plan_path"]),
        "current_paper_draft_path": str(project_dir / "paper_codex.md"),
        "issue_packet_path": str(review_issue_packet_path),
        "target_section_packet_paths": section_packet_paths,
        "target_support_map_paths": target_support_map_paths,
        "plan_patch_path": str(plan_patch_path or stage_paths["plan_patch_path"]),
        "paper_output_path": str(project_dir / "paper_codex.md"),
        "writer_notes_output_path": str(project_dir / "codex_route" / "draft" / "paper_improvement_notes.md"),
        "claim_policy_output_path": str(project_dir / "codex_route" / "draft" / "claim_policy.json"),
        "section_tasks_output_path": str(project_dir / "codex_route" / "draft" / "section_tasks.json"),
        "evidence_priority_map_output_path": str(project_dir / "codex_route" / "draft" / "evidence_priority_map.json"),
        "sentence_manifest_output_path": str(project_dir / "codex_route" / "draft" / "sentence_manifest.json"),
        "section_support_maps_dir": str(project_dir / "codex_route" / "draft" / SECTION_SUPPORT_MAPS_DIRNAME),
        "section_support_manifest_output_path": str(project_dir / "codex_route" / "draft" / SECTION_SUPPORT_MAPS_DIRNAME / "manifest.json"),
        "revision_response_output_path": str(stage_paths["writer_revision_response_path"]),
        "output_schema_path": str(output_schema_path),
        "visible_input_paths": [
            str(stage_paths["paper_plan_path"]),
            str(project_dir / "paper_codex.md"),
            str(review_issue_packet_path),
            str(plan_patch_path or stage_paths["plan_patch_path"]),
            *section_packet_paths.values(),
            *target_support_map_paths,
        ],
    }

def _normalize_relative_project_path(path: Any, *, project_dir: Path) -> str:
    try:
        return str(Path(path).resolve().relative_to(project_dir.resolve())).replace("\\", "/")
    except Exception:
        return ""


def _selected_external_writer_skill_sources() -> list[Path]:
    return []


def _ordered_writer_skill_paths(
    *,
    core_skill_path: Path | str,
    planner_skill_path: Path | str,
    writer_skill_path: Path | str,
    writer_skill_paths: list[Path | str] | None = None,
) -> list[Path]:
    ordered: list[Path] = []

    def _append_skill(raw_path: Path | str) -> None:
        text = str(raw_path or "").strip()
        if not text:
            return
        resolved = Path(text).resolve()
        if resolved not in ordered:
            ordered.append(resolved)

    _append_skill(core_skill_path)
    _append_skill(planner_skill_path)
    _append_skill(writer_skill_path)
    for raw_path in writer_skill_paths or []:
        _append_skill(raw_path)
    return ordered


def _ordered_writer_skill_path_texts(
    *,
    core_skill_path: Path | str,
    planner_skill_path: Path | str,
    writer_skill_path: Path | str,
    writer_skill_paths: list[Path | str] | None = None,
) -> list[str]:
    ordered: list[str] = []

    def _append_skill(raw_path: Path | str) -> None:
        text = str(raw_path or "").strip()
        if not text:
            return
        normalized = text.replace("\\", "/")
        if normalized not in ordered:
            ordered.append(normalized)

    _append_skill(core_skill_path)
    _append_skill(planner_skill_path)
    _append_skill(writer_skill_path)
    for raw_path in writer_skill_paths or []:
        _append_skill(raw_path)
    return ordered


def _relative_skill_key(skill_path: Path, *, workspace_root: Path) -> str:
    resolved_skill_path = Path(skill_path).resolve()
    try:
        return str(resolved_skill_path.relative_to(workspace_root)).replace("\\", "/")
    except ValueError:
        return str(resolved_skill_path)


def _copy_directory_contents(
    source_dir: Path,
    destination_dir: Path,
    *,
    clear_destination: bool,
) -> bool:
    if not source_dir.exists() or not source_dir.is_dir():
        return False
    destination_dir.mkdir(parents=True, exist_ok=True)
    if clear_destination:
        for child in list(destination_dir.iterdir()):
            if child.is_dir():
                shutil.rmtree(child, ignore_errors=True)
            else:
                try:
                    child.unlink()
                except OSError:
                    continue
    shutil.copytree(source_dir, destination_dir, dirs_exist_ok=True)
    return True


def _estimate_main_and_appendix_page_counts(
    page_summaries: list[dict[str, Any]],
    *,
    total_page_count: int,
) -> dict[str, Any]:
    return estimate_main_and_appendix_page_counts(
        page_summaries,
        page_count=total_page_count,
    )


def _writer_workspace_paths(project_dir: Path) -> dict[str, Any]:
    route_dir = project_dir / "codex_route"
    layout = build_paper_codex_workspace_layout(
        route_dir=route_dir,
        role=WRITER_WORKSPACE_ROLE,
    )
    workspace_root = Path(str(layout["workspace_root"])).resolve()
    workspace_package_dir = Path(str(layout["workspace_package_dir"])).resolve()
    workspace_route_dir = workspace_package_dir / "codex_route"
    workspace_inputs_dir = workspace_route_dir / "inputs"
    workspace_draft_dir = workspace_route_dir / "draft"
    workspace_reviewer_dir = workspace_route_dir / "reviewer"
    workspace_render_dir = workspace_route_dir / "render"
    workspace_reports_dir = workspace_route_dir / "reports"
    return {
        "workspace_root": workspace_root,
        "workspace_package_dir": workspace_package_dir,
        "workspace_route_dir": workspace_route_dir,
        "workspace_inputs_dir": workspace_inputs_dir,
        "workspace_draft_dir": workspace_draft_dir,
        "workspace_reviewer_dir": workspace_reviewer_dir,
        "workspace_render_dir": workspace_render_dir,
        "workspace_reports_dir": workspace_reports_dir,
        "workspace_prompt_path": workspace_inputs_dir / "paper_codex_route_prompt.txt",
        "workspace_route_inputs_path": workspace_inputs_dir / "paper_codex_route_inputs.json",
        "workspace_route_input_snapshot_path": workspace_inputs_dir / "route_input_snapshot.json",
        "workspace_final_output_path": workspace_reports_dir / "paper_codex_route_final.json",
        "workspace_parsed_output_path": workspace_reports_dir / "paper_codex_route_parsed.json",
        "workspace_stdout_path": workspace_reports_dir / "paper_codex_route_stdout.txt",
        "workspace_stderr_path": workspace_reports_dir / "paper_codex_route_stderr.txt",
        "workspace_events_output_path": workspace_reports_dir / "paper_codex_route_events.jsonl",
        "workspace_notes_output_path": workspace_draft_dir / "paper_improvement_notes.md",
        "workspace_planner_prompt_path": workspace_inputs_dir / "paper_codex_planner_prompt.txt",
        "workspace_planner_bundle_path": workspace_package_dir
        / "paper_stage"
        / "bundles"
        / "planner_input_bundle.json",
        "workspace_planner_output_schema_path": workspace_root
        / "resources"
        / "codex_schemas"
        / "paper_codex_planner_output_schema.json",
        "workspace_planner_final_output_path": workspace_reports_dir / "paper_codex_planner_final.json",
        "workspace_planner_parsed_output_path": workspace_reports_dir / "paper_codex_planner_parsed.json",
        "workspace_planner_stdout_path": workspace_reports_dir / "paper_codex_planner_stdout.txt",
        "workspace_planner_stderr_path": workspace_reports_dir / "paper_codex_planner_stderr.txt",
        "workspace_planner_events_output_path": workspace_reports_dir / "paper_codex_planner_events.jsonl",
        "workspace_output_schema_path": workspace_root
        / "resources"
        / "codex_schemas"
        / "paper_codex_writer_output_schema.json",
        "workspace_reviewer_schema_path": workspace_root
        / "resources"
        / "codex_schemas"
        / "paper_codex_reviewer_output_schema.json",
        "workspace_core_skill_path": workspace_root / "codex_skills" / "ai4s-paper-core" / "SKILL.md",
        "workspace_evidence_skill_path": workspace_root / "codex_skills" / "ai4s-paper-core" / "SKILL.md",
        "workspace_planner_skill_path": workspace_root
        / "codex_skills"
        / "ai4s-paper-planner"
        / "SKILL.md",
        "workspace_writer_skill_path": workspace_root
        / "codex_skills"
        / "ai4s-paper-writer"
        / "SKILL.md",
        "workspace_writer_skill_paths": [
            workspace_root / "codex_skills" / "ai4s-paper-core" / "SKILL.md",
            workspace_root / "codex_skills" / "ai4s-paper-writer" / "SKILL.md",
        ],
        "workspace_external_writer_skill_sources": [],
        "workspace_codex_home_dir": workspace_reports_dir / DOCKER_CODEX_HOME_DIRNAME,
        "workspace_manifest_path": workspace_root / "workspace_manifest.json",
    }


def _build_writer_workspace_copy(
    project_dir: Path,
    *,
    patch_manifest_path: Path | None = None,
    review_issue_packet_path: Path | None = None,
    preserve_existing_root: bool = False,
) -> dict[str, Any]:
    workspace_paths = _writer_workspace_paths(project_dir)
    project_relative_paths = list(WRITER_PROJECT_COPY_RELATIVE_PATHS)
    if patch_manifest_path is not None or review_issue_packet_path is not None:
        project_relative_paths.extend(WRITER_PATCH_PROJECT_COPY_RELATIVE_PATHS)
    for optional_path in (patch_manifest_path, review_issue_packet_path):
        if optional_path is None:
            continue
        normalized_relative_path = _normalize_relative_project_path(
            optional_path,
            project_dir=project_dir,
        )
        if normalized_relative_path:
            project_relative_paths.append(normalized_relative_path)
    manifest = build_paper_codex_workspace_copy(
        workspace_root=workspace_paths["workspace_root"],
        project_dir=project_dir,
        project_relative_paths=project_relative_paths,
        repo_root=REPO_ROOT,
        repo_relative_paths=WRITER_REPO_COPY_RELATIVE_PATHS,
        project_placeholder_dirs=WRITER_PROJECT_PLACEHOLDER_DIRS,
        role=WRITER_WORKSPACE_ROLE,
        preserve_existing_root=preserve_existing_root,
    )
    workspace_paths = apply_paper_codex_workspace_manifest_paths(
        workspace_paths,
        manifest,
    )
    external_writer_skill_destinations: list[str] = []
    missing_external_writer_skill_sources: list[str] = []
    if patch_manifest_path is not None or review_issue_packet_path is not None:
        rewrite_json_file_paths_in_place(
            workspace_paths["workspace_package_dir"]
            / "codex_route"
            / "draft"
            / SECTION_SUPPORT_MAPS_DIRNAME
            / "manifest.json",
            source_root=project_dir,
            destination_root=workspace_paths["workspace_package_dir"],
        )
    if patch_manifest_path is not None:
        rewrite_json_file_paths_in_place(
            workspace_paths["workspace_package_dir"]
            / _normalize_relative_project_path(
                patch_manifest_path,
                project_dir=project_dir,
            ),
            source_root=project_dir,
            destination_root=workspace_paths["workspace_package_dir"],
        )
    if review_issue_packet_path is not None:
        rewrite_json_file_paths_in_place(
            workspace_paths["workspace_package_dir"]
            / _normalize_relative_project_path(
                review_issue_packet_path,
                project_dir=project_dir,
            ),
            source_root=project_dir,
            destination_root=workspace_paths["workspace_package_dir"],
        )
    result = {**workspace_paths}
    result.update(
        {
            "schema_version": WRITER_WORKSPACE_MANIFEST_SCHEMA_VERSION,
            "role": WRITER_WORKSPACE_ROLE,
            "visible_root_entries": list(manifest.get("visible_root_entries", [])),
            "copied_project_relative_paths": list(
                manifest.get("copied_project_relative_paths", [])
            ),
            "copied_repo_relative_paths": list(
                manifest.get("copied_repo_relative_paths", [])
            ),
            "missing_project_relative_paths": list(
                manifest.get("missing_project_relative_paths", [])
            ),
            "missing_repo_relative_paths": list(
                manifest.get("missing_repo_relative_paths", [])
            ),
            "created_project_dirs": list(manifest.get("created_project_dirs", [])),
            "external_writer_skill_sources": list(
                workspace_paths.get("workspace_external_writer_skill_sources", [])
            ),
            "missing_external_writer_skill_sources": missing_external_writer_skill_sources,
            "external_writer_skill_destinations": external_writer_skill_destinations,
            "workspace_manifest_path": manifest.get(
                "workspace_manifest_path",
                str(workspace_paths["workspace_manifest_path"]),
            ),
        }
    )
    return result


def _build_writer_docker_mount_plan(workspace_root: Path) -> dict[str, Any]:
    resolved_workspace_root = Path(workspace_root).resolve()
    return build_scoped_mount_plan(
        project_root=resolved_workspace_root,
        writable_paths=[resolved_workspace_root / SANITIZED_PACKAGE_DIRNAME],
        read_only_paths=[
            resolved_workspace_root / "resources",
            resolved_workspace_root / "codex_skills",
        ],
    )


def _build_route_inputs(
    project_dir: Path,
    *,
    notes_output_path: Path,
    route_input_snapshot_path: Path,
    patch_manifest_path: Path | None = None,
    review_issue_packet_path: Path | None = None,
) -> dict[str, Any]:
    draft_dir = notes_output_path.parent
    section_support_maps_dir = draft_dir / SECTION_SUPPORT_MAPS_DIRNAME
    manifest = _read_json(project_dir / "multimodal_project_manifest.json")
    research_packet = _read_json(project_dir / "research_packet.json")
    figure_review = _read_json(project_dir / "figure_review.json")
    writeup_manifest = _read_json(project_dir / "writeup_inputs" / "manifest.json")
    core_brief = _read_json(project_dir / "writeup_inputs" / "core_brief.json")
    claim_graph = _read_json(project_dir / "claim_graph.json")
    evidence_priority_seed = _read_json(project_dir / "evidence_priority_seed.json")
    citation_intent_seed = _read_json(project_dir / "citation_intent_seed.json")
    figure_cards_manifest = _read_json(project_dir / "figure_cards" / "manifest.json")
    main_figures = (
        manifest.get("rendered_main_figure_names", [])
        if isinstance(manifest.get("rendered_main_figure_names", []), list)
        else []
    )
    appendix_figures = (
        manifest.get("rendered_appendix_figure_names", [])
        if isinstance(manifest.get("rendered_appendix_figure_names", []), list)
        else []
    )
    constraints = (
        research_packet.get("constraints", {})
        if isinstance(research_packet.get("constraints", {}), dict)
        else {}
    )
    claim_lookup = _claim_lookup(claim_graph)
    citation_lookup = _citation_intent_lookup(citation_intent_seed)
    figure_lookup = _figure_card_lookup(figure_cards_manifest)
    seed_evidence = _seed_evidence_lookup(evidence_priority_seed)
    section_input_paths = _section_input_paths(writeup_manifest, project_dir)
    route_start_summary = _build_route_start_summary(
        research_packet=research_packet,
        core_brief=core_brief,
        constraints=constraints,
        claim_lookup=claim_lookup,
        seed_evidence=seed_evidence,
        figure_lookup=figure_lookup,
    )
    full_hypothesis = str(research_packet.get("hypothesis", "") or "").strip()
    compact_hypothesis = (
        route_start_summary.get("paper_facing_hypothesis_summary", "")
        if isinstance(route_start_summary, dict)
        else ""
    )
    starter_input_paths = _unique_path_list(
        [
            project_dir / "paper.md",
            *section_input_paths.values(),
        ]
    )
    supporting_input_paths = _unique_path_list(
        [
            project_dir / "research_packet.json",
            project_dir / "writeup_inputs" / "core_brief.json",
            project_dir / "claim_graph.json",
            project_dir / "artifact_plan.json",
            project_dir / "citation_candidates.json",
            project_dir / "evidence_priority_seed.json",
            project_dir / "citation_intent_seed.json",
            project_dir / "figure_cards" / "manifest.json",
            project_dir / "figure_review.json",
        ]
    )
    supplemental_input_paths = _unique_path_list(
        [
            project_dir / "evidence_ledger.json",
            project_dir / "writeup_inputs" / "manifest.json",
            project_dir / "writeup_inputs" / "shared_context.json",
            project_dir / "writeup_inputs" / "section_briefs.json",
            project_dir / "writeup_inputs" / "appendix_support.json",
            project_dir / "writeup_inputs" / "appendix_brief.json",
            project_dir / "writeup_inputs" / "reflection_brief.json",
        ]
    )
    visible_input_paths = _unique_path_list(
        [
            *starter_input_paths,
            *supporting_input_paths,
            *( [patch_manifest_path] if patch_manifest_path is not None else [] ),
            *( [review_issue_packet_path] if review_issue_packet_path is not None else [] ),
        ]
    )
    visible_output_paths = _unique_path_list(
        [
            project_dir / "paper_codex.md",
            notes_output_path,
            draft_dir / "claim_policy.json",
            draft_dir / "section_tasks.json",
            draft_dir / "evidence_priority_map.json",
            draft_dir / "sentence_manifest.json",
            section_support_maps_dir,
            section_support_maps_dir / "manifest.json",
        ]
    )
    return {
        "schema_version": "paper_codex_route_inputs_v2",
        "package_root_dir": str(project_dir),
        "paper_markdown_path": str(project_dir / "paper.md"),
        "enhanced_paper_output_path": str(project_dir / "paper_codex.md"),
        "improvement_notes_output_path": str(notes_output_path),
        "claim_policy_output_path": str(draft_dir / "claim_policy.json"),
        "section_tasks_output_path": str(draft_dir / "section_tasks.json"),
        "evidence_priority_map_output_path": str(draft_dir / "evidence_priority_map.json"),
        "sentence_manifest_output_path": str(draft_dir / "sentence_manifest.json"),
        "section_support_maps_dir": str(section_support_maps_dir),
        "section_support_manifest_output_path": str(section_support_maps_dir / "manifest.json"),
        "writeup_manifest_path": str(project_dir / "writeup_inputs" / "manifest.json"),
        "shared_context_path": str(project_dir / "writeup_inputs" / "shared_context.json"),
        "core_brief_path": str(project_dir / "writeup_inputs" / "core_brief.json"),
        "section_briefs_path": str(project_dir / "writeup_inputs" / "section_briefs.json"),
        "appendix_support_path": str(project_dir / "writeup_inputs" / "appendix_support.json"),
        "appendix_brief_path": str(project_dir / "writeup_inputs" / "appendix_brief.json"),
        "reflection_brief_path": str(project_dir / "writeup_inputs" / "reflection_brief.json"),
        "research_packet_path": str(project_dir / "research_packet.json"),
        "evidence_ledger_path": str(project_dir / "evidence_ledger.json"),
        "claim_graph_path": str(project_dir / "claim_graph.json"),
        "artifact_plan_path": str(project_dir / "artifact_plan.json"),
        "citation_candidates_path": str(project_dir / "citation_candidates.json"),
        "evidence_priority_seed_path": str(project_dir / "evidence_priority_seed.json"),
        "citation_intent_seed_path": str(project_dir / "citation_intent_seed.json"),
        "figure_cards_manifest_path": str(project_dir / "figure_cards" / "manifest.json"),
        "figure_review_path": str(project_dir / "figure_review.json"),
        "starter_input_paths": starter_input_paths,
        "supporting_input_paths": supporting_input_paths,
        "supplemental_input_paths": supplemental_input_paths,
        "visible_input_paths": visible_input_paths,
        "visible_output_paths": visible_output_paths,
        "venue": str(constraints.get("venue", "") or ""),
        "page_limit": int(constraints.get("page_limit", 0) or 0),
        "main_text_page_target": int(
            constraints.get("main_text_page_target", constraints.get("page_limit", 0)) or 0
        ),
        "main_text_page_policy": str(
            constraints.get("main_text_page_policy", "exact") or "exact"
        ).strip().lower()
        or "exact",
        "main_text_page_constraint": str(
            constraints.get("main_text_page_constraint", "hard") or "hard"
        ).strip().lower()
        or "hard",
        "research_question": str(research_packet.get("research_question", "") or ""),
        "hypothesis": compact_hypothesis,
        "hypothesis_truncated": bool(
            full_hypothesis and compact_hypothesis and compact_hypothesis != full_hypothesis
        ),
        "route_start_summary": route_start_summary,
        "main_figures": main_figures,
        "appendix_figures": appendix_figures,
        "approved_main_figure_count": int(
            (
                figure_review.get("summary", {})
                if isinstance(figure_review.get("summary", {}), dict)
                else {}
            ).get("approved_main_figure_count", len(main_figures))
            or len(main_figures)
        ),
        "six_section_order": (
            list(writeup_manifest.get("six_section_order", []))
            if isinstance(writeup_manifest.get("six_section_order", []), list)
            else list(SIX_SECTION_ORDER)
        ),
        "section_input_paths": section_input_paths,
        "available_claim_ids": list(claim_lookup.keys()),
        "main_text_claim_ids": [
            claim_id
            for claim_id, claim in claim_lookup.items()
            if bool(claim.get("main_text_eligible", False))
        ],
        "available_evidence_ids": list(seed_evidence.keys()),
        "must_use_evidence_ids": [
            evidence_id
            for evidence_id, row in seed_evidence.items()
            if row.get("priority_bucket") == "must_use_by_default"
        ],
        "must_consider_evidence_ids": [
            evidence_id
            for evidence_id, row in seed_evidence.items()
            if row.get("priority_bucket") == "must_consider"
        ],
        "appendix_only_evidence_ids": [
            evidence_id
            for evidence_id, row in seed_evidence.items()
            if row.get("priority_bucket") == "appendix_only"
        ],
        "blocked_evidence_ids": [
            evidence_id
            for evidence_id, row in seed_evidence.items()
            if row.get("priority_bucket") == "do_not_use_as_support"
        ],
        "available_citation_intent_ids": list(citation_lookup.keys()),
        "available_figure_ids": list(figure_lookup.keys()),
    }


def _build_route_input_snapshot(
    *,
    workspace_root: Path,
    project_dir: Path,
    workspace_manifest: dict[str, Any],
    route_inputs: dict[str, Any],
    route_inputs_path: Path,
    planner_prompt_text: str = "",
    prompt_text: str = "",
    planner_output_schema_path: Path = PLANNER_SCHEMA_PATH.resolve(),
    output_schema_path: Path = DEFAULT_SCHEMA_PATH.resolve(),
    core_skill_path: Path = CORE_SKILL_PATH.resolve(),
    planner_skill_path: Path = PLANNER_SKILL_PATH.resolve(),
    writer_skill_path: Path = WRITER_SKILL_PATH.resolve(),
    evidence_skill_path: Path | None = None,
    writer_skill_paths: list[Path] | None = None,
    codex_binary: str,
    model: str,
    timeout_seconds: int,
    sandbox: str,
    dry_run: bool,
    reviewer_prompt_text: str | None = None,
) -> dict[str, Any]:
    if evidence_skill_path is not None and not core_skill_path:
        core_skill_path = evidence_skill_path
    manifest = _read_json(project_dir / "multimodal_project_manifest.json")
    source_hash_paths: dict[str, Path] = {}
    for raw_path in _unique_path_list(
        [
            *_route_input_scope_paths(route_inputs, "visible_input_paths"),
            route_inputs_path,
        ]
    ):
        candidate_path = Path(str(raw_path)).resolve()
        try:
            relative_key = str(
                candidate_path.relative_to(workspace_root.resolve())
            ).replace("\\", "/")
        except ValueError:
            relative_key = str(candidate_path)
        source_hash_paths[relative_key] = candidate_path
    source_hashes = {
        key: _path_hash_entry(path, relative_to=workspace_root)
        for key, path in source_hash_paths.items()
    }
    package_build = (
        manifest.get("package_build", {})
        if isinstance(manifest.get("package_build", {}), dict)
        else {}
    )
    core_artifacts = (
        package_build.get("core_artifacts", {})
        if isinstance(package_build.get("core_artifacts", {}), dict)
        else {}
    )
    package_artifact_paths: dict[str, Path] = {}
    if core_artifacts:
        for entry in core_artifacts.values():
            if not isinstance(entry, dict):
                continue
            raw_path = str(
                entry.get("path", "") or entry.get("relative_path", "") or ""
            ).strip()
            if not raw_path:
                continue
            normalized_key = "package/" + raw_path.replace("\\", "/")
            package_artifact_paths[normalized_key] = (project_dir / raw_path).resolve()
    else:
        package_artifact_paths = {
            "package/writeup_inputs/manifest.json": project_dir / "writeup_inputs" / "manifest.json",
            "package/research_packet.json": project_dir / "research_packet.json",
            "package/evidence_ledger.json": project_dir / "evidence_ledger.json",
            "package/claim_graph.json": project_dir / "claim_graph.json",
            "package/artifact_plan.json": project_dir / "artifact_plan.json",
            "package/paper_figure_data.json": project_dir / "paper_figure_data.json",
            "package/figure_manifest.json": project_dir / "figure_manifest.json",
            "package/figure_review.json": project_dir / "figure_review.json",
        }
    package_artifact_hashes = {
        str(relative_key): _path_hash_entry(candidate_path, relative_to=workspace_root)
        for relative_key, candidate_path in package_artifact_paths.items()
    }
    schema_hashes = {
        "resources/codex_schemas/paper_codex_planner_output_schema.json": _path_hash_entry(
            planner_output_schema_path,
            relative_to=workspace_root,
        ),
        "resources/codex_schemas/paper_codex_writer_output_schema.json": _path_hash_entry(
            output_schema_path,
            relative_to=workspace_root,
        ),
    }
    skill_hashes = {
        "codex_skills/ai4s-paper-core/SKILL.md": _path_hash_entry(
            core_skill_path,
            relative_to=workspace_root,
        ),
        "codex_skills/ai4s-paper-planner/SKILL.md": _path_hash_entry(
            planner_skill_path,
            relative_to=workspace_root,
        ),
        "codex_skills/ai4s-paper-writer/SKILL.md": _path_hash_entry(
            writer_skill_path,
            relative_to=workspace_root,
        ),
    }
    for skill_path in writer_skill_paths or []:
        resolved_skill_path = Path(skill_path).resolve()
        try:
            relative_key = str(resolved_skill_path.relative_to(workspace_root)).replace("\\", "/")
        except ValueError:
            relative_key = str(resolved_skill_path)
        if relative_key not in skill_hashes:
            skill_hashes[relative_key] = _path_hash_entry(
                resolved_skill_path,
                relative_to=workspace_root,
            )
    experiment_id = str(manifest.get("experiment_id", "") or "").strip()
    package_format = str(manifest.get("format", "") or "").strip()
    source_package_id = "::".join(
        [item for item in (package_format, experiment_id) if item]
    ) or project_dir.name
    effective_reviewer_prompt_text = str(reviewer_prompt_text or "").strip()
    if not effective_reviewer_prompt_text:
        reviewer_inputs_path = (
            project_dir / "codex_route" / "reviewer" / "paper_codex_reviewer_inputs.json"
        )
        effective_reviewer_prompt_text = reviewer_script_module._build_prompt(
            reviewer_inputs_path=reviewer_inputs_path,
            output_schema_path=reviewer_script_module.DEFAULT_SCHEMA_PATH.resolve(),
            reviewer_inputs=reviewer_script_module._build_reviewer_inputs(project_dir),
        )
    return {
        "schema_version": ROUTE_INPUT_SNAPSHOT_SCHEMA_VERSION,
        "route_mode": "codex_skills",
        "run_id": f"{source_package_id}::codex_skills",
        "source_package_id": source_package_id,
        "source_hashes": source_hashes,
        "package_scope": {
            "role": str(workspace_manifest.get("role", "") or "").strip(),
            "visible_root_entries": list(
                workspace_manifest.get("visible_root_entries", [])
                if isinstance(workspace_manifest.get("visible_root_entries", []), list)
                else []
            ),
            "copied_project_relative_paths": list(
                workspace_manifest.get("copied_project_relative_paths", [])
                if isinstance(
                    workspace_manifest.get("copied_project_relative_paths", []), list
                )
                else []
            ),
            "copied_repo_relative_paths": list(
                workspace_manifest.get("copied_repo_relative_paths", [])
                if isinstance(
                    workspace_manifest.get("copied_repo_relative_paths", []), list
                )
                else []
            ),
        },
        "template_constraints": {
            "venue": str(
                (
                    route_inputs.get("page_constraints", {})
                    if isinstance(route_inputs.get("page_constraints", {}), dict)
                    else {}
                ).get("venue", "")
                or ""
            ).strip(),
            "page_limit": int(
                (
                    route_inputs.get("page_constraints", {})
                    if isinstance(route_inputs.get("page_constraints", {}), dict)
                    else {}
                ).get("page_limit", 0)
                or 0
            ),
            "main_text_page_target": int(
                (
                    route_inputs.get("page_constraints", {})
                    if isinstance(route_inputs.get("page_constraints", {}), dict)
                    else {}
                ).get("main_text_page_target", 0)
                or 0
            ),
            "main_text_page_policy": str(
                (
                    route_inputs.get("page_constraints", {})
                    if isinstance(route_inputs.get("page_constraints", {}), dict)
                    else {}
                ).get("main_text_page_policy", "exact")
                or "exact"
            ).strip().lower()
            or "exact",
            "main_text_page_constraint": str(
                (
                    route_inputs.get("page_constraints", {})
                    if isinstance(route_inputs.get("page_constraints", {}), dict)
                    else {}
                ).get("main_text_page_constraint", "hard")
                or "hard"
            ).strip().lower()
            or "hard",
            "six_section_order": list(SIX_SECTION_ORDER),
        },
        "route_budget": {
            "timeout_seconds": int(timeout_seconds),
            "approved_main_figure_count": int(
                route_inputs.get("approved_main_figure_count", 0) or 0
            ),
            "main_figure_count": len(
                route_inputs.get("main_figures", [])
                if isinstance(route_inputs.get("main_figures", []), list)
                else []
            ),
            "appendix_figure_count": len(
                route_inputs.get("appendix_figures", [])
                if isinstance(route_inputs.get("appendix_figures", []), list)
                else []
            ),
        },
        "patch_budget": {
            "max_patch_rounds": MAX_PATCH_ROUNDS,
            "max_pdf_review_attempts": MAX_PDF_REVIEW_ATTEMPTS,
        },
        "content_review_exhaustion_policy": "allow_downstream",
        "promotion_policy": "selected_route_output_promotes_to_active_markdown",
        "permissions": {
            "sandbox": str(sandbox or "").strip(),
            "dry_run": bool(dry_run),
        },
        "driver_version": ROUTE_DRIVER_VERSION,
        "package_artifact_hashes": package_artifact_hashes,
        "schema_hashes": schema_hashes,
        "skill_hashes": skill_hashes,
        "planner_prompt_hash": _sha256_text(planner_prompt_text),
        "writer_prompt_hash": _sha256_text(prompt_text),
        "reviewer_prompt_hash": _sha256_text(effective_reviewer_prompt_text),
        "model_config": {
            "codex_binary": str(codex_binary or "").strip() or "codex",
            "model": str(model or "").strip(),
            "timeout_seconds": int(timeout_seconds),
            "sandbox": str(sandbox or "").strip(),
        },
        "writer_skill_paths": [
            str(path)
            for path in _ordered_writer_skill_paths(
                core_skill_path=core_skill_path,
                planner_skill_path="",
                writer_skill_path=writer_skill_path,
                writer_skill_paths=writer_skill_paths,
            )
        ],
    }


def _snapshot_hash_matches(entry: Any, path: Path) -> bool:
    if not isinstance(entry, dict):
        return False
    expected = _path_hash_entry(path)
    return bool(entry.get("exists", False)) == bool(expected["exists"]) and str(
        entry.get("sha256", "") or ""
    ).strip() == str(expected["sha256"])


def _resolve_manifest_relative_path(manifest_path: Path, raw_path: str) -> Path:
    return (manifest_path.parent / str(raw_path or "").strip()).resolve()


def _validate_package_build_core_artifacts(project_dir: Path) -> dict[str, Any]:
    manifest_path = (project_dir / "multimodal_project_manifest.json").resolve()
    manifest = _read_json(manifest_path)
    package_build = (
        manifest.get("package_build", {})
        if isinstance(manifest.get("package_build", {}), dict)
        else {}
    )
    core_artifacts = (
        package_build.get("core_artifacts", {})
        if isinstance(package_build.get("core_artifacts", {}), dict)
        else {}
    )
    if not package_build or not core_artifacts:
        return {
            "valid": False,
            "checks": {
                "package_build_present": bool(package_build),
                "required_core_artifact_keys_present": False,
                "core_artifact_hash_checks": {},
            },
        }
    missing_required_keys = [
        key for key in REQUIRED_PACKAGE_BUILD_CORE_ARTIFACT_KEYS if key not in core_artifacts
    ]
    checks: dict[str, bool] = {}
    for key, entry in core_artifacts.items():
        if not isinstance(entry, dict):
            checks[str(key or "")] = False
            continue
        raw_path = str(
            entry.get("path", "") or entry.get("relative_path", "") or ""
        ).strip()
        if not raw_path:
            checks[str(key or "")] = False
            continue
        candidate = (project_dir / raw_path).resolve()
        normalized_entry = dict(entry)
        if "path" not in normalized_entry:
            normalized_entry["path"] = raw_path
        checks[str(key or "")] = _snapshot_hash_matches(normalized_entry, candidate)
    return {
        "valid": bool(not missing_required_keys and checks and all(checks.values())),
        "checks": {
            "package_build_present": True,
            "required_core_artifact_keys_present": not missing_required_keys,
            "missing_required_core_artifact_keys": missing_required_keys,
            "core_artifact_hash_checks": checks,
        },
    }


def _validate_writeup_inputs_manifest(project_dir: Path) -> dict[str, Any]:
    manifest_path = (project_dir / "writeup_inputs" / "manifest.json").resolve()
    manifest = _read_json(manifest_path)
    if not manifest:
        return {
            "valid": False,
            "checks": {
                "manifest_exists": False,
                "six_section_order_matches": False,
                "section_input_hash_checks": {},
                "artifact_entry_hash_checks": {},
                "approved_main_figures_present": False,
                "approved_appendix_figures_present": False,
                "page_policy_valid": False,
            },
        }

    section_input_entries = (
        manifest.get("section_input_entries", {})
        if isinstance(manifest.get("section_input_entries", {}), dict)
        else {}
    )
    artifact_entries = (
        manifest.get("artifact_entries", {})
        if isinstance(manifest.get("artifact_entries", {}), dict)
        else {}
    )
    section_inputs = (
        manifest.get("section_inputs", {})
        if isinstance(manifest.get("section_inputs", {}), dict)
        else {}
    )
    section_input_hash_checks: dict[str, bool] = {}
    required_section_key_checks: dict[str, bool] = {}
    required_section_keys = {
        "claim_refs",
        "evidence_refs",
        "figure_refs",
        "citation_requirements",
        "limitations_refs",
        "appendix_refs",
        "budget_hint",
    }
    for section_id in SIX_SECTION_ORDER:
        raw_path = str(section_inputs.get(section_id, "") or "").strip()
        entry = section_input_entries.get(section_id, {})
        if not raw_path or not isinstance(entry, dict):
            section_input_hash_checks[section_id] = False
            required_section_key_checks[section_id] = False
            continue
        section_path = _resolve_manifest_relative_path(manifest_path, raw_path)
        section_input_hash_checks[section_id] = _snapshot_hash_matches(entry, section_path)
        section_payload = _read_json(section_path)
        required_section_key_checks[section_id] = bool(
            section_payload
            and all(key in section_payload for key in required_section_keys)
        )

    artifact_entry_hash_checks: dict[str, bool] = {}
    for key, entry in artifact_entries.items():
        if not isinstance(entry, dict):
            artifact_entry_hash_checks[str(key or "")] = False
            continue
        raw_path = str(entry.get("path", "") or "").strip()
        if not raw_path:
            artifact_entry_hash_checks[str(key or "")] = False
            continue
        artifact_path = _resolve_manifest_relative_path(manifest_path, raw_path)
        artifact_entry_hash_checks[str(key or "")] = _snapshot_hash_matches(
            entry,
            artifact_path,
        )

    six_section_order_matches = list(
        manifest.get("six_section_order", [])
        if isinstance(manifest.get("six_section_order", []), list)
        else []
    ) == list(SIX_SECTION_ORDER)
    approved_main_figures_present = isinstance(
        manifest.get("approved_main_figures", []),
        list,
    )
    approved_appendix_figures_present = isinstance(
        manifest.get("approved_appendix_figures", []),
        list,
    )
    max_main_figures = int(manifest.get("max_main_figures", 0) or 0)
    max_appendix_figures = int(manifest.get("max_appendix_figures", 0) or 0)
    figure_budget_valid = bool(
        approved_main_figures_present
        and approved_appendix_figures_present
        and max_main_figures == 3
        and max_appendix_figures == 4
        and len(manifest.get("approved_main_figures", [])) <= max_main_figures
        and len(manifest.get("approved_appendix_figures", [])) <= max_appendix_figures
    )
    main_text_page_target = int(manifest.get("main_text_page_target", 0) or 0)
    main_text_page_policy = str(
        manifest.get("main_text_page_policy", "") or ""
    ).strip().lower()
    page_policy_valid = bool(
        main_text_page_target > 0 and main_text_page_policy in {"exact", "upper_bound"}
    )
    valid = bool(
        six_section_order_matches
        and section_input_hash_checks
        and all(section_input_hash_checks.values())
        and all(required_section_key_checks.values())
        and artifact_entry_hash_checks
        and all(artifact_entry_hash_checks.values())
        and approved_main_figures_present
        and approved_appendix_figures_present
        and figure_budget_valid
        and page_policy_valid
    )
    return {
        "valid": valid,
        "checks": {
            "manifest_exists": True,
            "six_section_order_matches": six_section_order_matches,
            "section_input_hash_checks": section_input_hash_checks,
            "required_section_key_checks": required_section_key_checks,
            "artifact_entry_hash_checks": artifact_entry_hash_checks,
            "approved_main_figures_present": approved_main_figures_present,
            "approved_appendix_figures_present": approved_appendix_figures_present,
            "figure_budget_valid": figure_budget_valid,
            "page_policy_valid": page_policy_valid,
        },
    }


def _validate_route_input_snapshot(
    *,
    workspace_root: Path,
    project_dir: Path,
    route_inputs_path: Path,
    planner_output_schema_path: Path = PLANNER_SCHEMA_PATH.resolve(),
    output_schema_path: Path = DEFAULT_SCHEMA_PATH.resolve(),
    core_skill_path: Path = CORE_SKILL_PATH.resolve(),
    planner_skill_path: Path = PLANNER_SKILL_PATH.resolve(),
    writer_skill_path: Path = WRITER_SKILL_PATH.resolve(),
    evidence_skill_path: Path | None = None,
    writer_skill_paths: list[Path] | None = None,
    planner_prompt_text: str = "",
    prompt_text: str = "",
    snapshot: dict[str, Any] | None = None,
    reviewer_prompt_text: str | None = None,
) -> dict[str, Any]:
    if evidence_skill_path is not None and not core_skill_path:
        core_skill_path = evidence_skill_path
    snapshot = snapshot if isinstance(snapshot, dict) else {}
    effective_reviewer_prompt_text = str(reviewer_prompt_text or "").strip()
    if not effective_reviewer_prompt_text:
        reviewer_inputs_path = (
            project_dir / "codex_route" / "reviewer" / "paper_codex_reviewer_inputs.json"
        )
        effective_reviewer_prompt_text = reviewer_script_module._build_prompt(
            reviewer_inputs_path=reviewer_inputs_path,
            output_schema_path=reviewer_script_module.DEFAULT_SCHEMA_PATH.resolve(),
            reviewer_inputs=reviewer_script_module._build_reviewer_inputs(project_dir),
        )
    source_hashes = (
        snapshot.get("source_hashes", {})
        if isinstance(snapshot.get("source_hashes", {}), dict)
        else {}
    )
    schema_hashes = (
        snapshot.get("schema_hashes", {})
        if isinstance(snapshot.get("schema_hashes", {}), dict)
        else {}
    )
    package_artifact_hashes = (
        snapshot.get("package_artifact_hashes", {})
        if isinstance(snapshot.get("package_artifact_hashes", {}), dict)
        else {}
    )
    package_build_validation = _validate_package_build_core_artifacts(project_dir)
    skill_hashes = (
        snapshot.get("skill_hashes", {})
        if isinstance(snapshot.get("skill_hashes", {}), dict)
        else {}
    )
    source_hash_checks = {
        relative_path: _snapshot_hash_matches(
            entry,
            workspace_root / str(relative_path).replace("/", "\\"),
        )
        for relative_path, entry in source_hashes.items()
    }

    schema_hash_checks = {
        "resources/codex_schemas/paper_codex_planner_output_schema.json": _snapshot_hash_matches(
            schema_hashes.get(
                "resources/codex_schemas/paper_codex_planner_output_schema.json",
                {},
            ),
            planner_output_schema_path,
        ),
        "resources/codex_schemas/paper_codex_writer_output_schema.json": _snapshot_hash_matches(
            schema_hashes.get(
                "resources/codex_schemas/paper_codex_writer_output_schema.json",
                {},
            ),
            output_schema_path,
        ),
    }
    skill_hash_checks = {
        "codex_skills/ai4s-paper-core/SKILL.md": _snapshot_hash_matches(
            skill_hashes.get("codex_skills/ai4s-paper-core/SKILL.md", {}),
            core_skill_path,
        ),
        "codex_skills/ai4s-paper-planner/SKILL.md": _snapshot_hash_matches(
            skill_hashes.get("codex_skills/ai4s-paper-planner/SKILL.md", {}),
            planner_skill_path,
        ),
        "codex_skills/ai4s-paper-writer/SKILL.md": _snapshot_hash_matches(
            skill_hashes.get("codex_skills/ai4s-paper-writer/SKILL.md", {}),
            writer_skill_path,
        ),
    }
    for skill_path in writer_skill_paths or []:
        resolved_skill_path = Path(skill_path).resolve()
        relative_key = _relative_skill_key(
            resolved_skill_path,
            workspace_root=workspace_root,
        )
        if relative_key in skill_hash_checks:
            continue
        skill_hash_checks[relative_key] = _snapshot_hash_matches(
            skill_hashes.get(relative_key, {}),
            resolved_skill_path,
        )
    required_skill_exists_checks: dict[str, bool] = {}
    for resolved_skill_path in _ordered_writer_skill_paths(
        core_skill_path=core_skill_path,
        planner_skill_path="",
        writer_skill_path=writer_skill_path,
        writer_skill_paths=writer_skill_paths,
    ):
        relative_key = _relative_skill_key(
            resolved_skill_path,
            workspace_root=workspace_root,
        )
        required_skill_exists_checks[relative_key] = bool(resolved_skill_path.exists())
    writer_prompt_hash_matches = (
        str(snapshot.get("writer_prompt_hash", "") or "").strip()
        == _sha256_text(prompt_text)
    )
    planner_prompt_hash_matches = (
        str(snapshot.get("planner_prompt_hash", "") or "").strip()
        == _sha256_text(planner_prompt_text)
    )
    reviewer_prompt_hash_matches = (
        str(snapshot.get("reviewer_prompt_hash", "") or "").strip()
        == _sha256_text(effective_reviewer_prompt_text)
    )
    route_mode_valid = str(snapshot.get("route_mode", "") or "").strip() == "codex_skills"
    source_package_id_present = bool(
        str(snapshot.get("source_package_id", "") or "").strip()
    )
    package_scope = (
        snapshot.get("package_scope", {})
        if isinstance(snapshot.get("package_scope", {}), dict)
        else {}
    )
    package_scope_valid = (
        str(package_scope.get("role", "") or "").strip() == WRITER_WORKSPACE_ROLE
        and list(package_scope.get("visible_root_entries", []))
        == ["package", "resources", "codex_skills"]
    )
    model_config = (
        snapshot.get("model_config", {})
        if isinstance(snapshot.get("model_config", {}), dict)
        else {}
    )
    timeout_valid = int(model_config.get("timeout_seconds", 0) or 0) >= 60
    package_artifact_hash_checks = {
        relative_path: _snapshot_hash_matches(
            entry,
            workspace_root / str(relative_path).replace("/", "\\"),
        )
        for relative_path, entry in package_artifact_hashes.items()
    }
    content_review_exhaustion_policy_valid = (
        str(snapshot.get("content_review_exhaustion_policy", "") or "").strip()
        == "allow_downstream"
    )
    promotion_policy_valid = (
        str(snapshot.get("promotion_policy", "") or "").strip()
        == "selected_route_output_promotes_to_active_markdown"
    )
    patch_budget = (
        snapshot.get("patch_budget", {})
        if isinstance(snapshot.get("patch_budget", {}), dict)
        else {}
    )
    patch_budget_valid = bool(
        int(patch_budget.get("max_patch_rounds", 0) or 0) == MAX_PATCH_ROUNDS
        and int(patch_budget.get("max_pdf_review_attempts", 0) or 0)
        == MAX_PDF_REVIEW_ATTEMPTS
    )
    writeup_inputs_manifest_validation = _validate_writeup_inputs_manifest(project_dir)

    valid = bool(
        route_mode_valid
        and source_package_id_present
        and package_scope_valid
        and timeout_valid
        and content_review_exhaustion_policy_valid
        and promotion_policy_valid
        and patch_budget_valid
        and planner_prompt_hash_matches
        and writer_prompt_hash_matches
        and reviewer_prompt_hash_matches
        and all(source_hash_checks.values())
        and all(package_artifact_hash_checks.values())
        and all(schema_hash_checks.values())
        and all(skill_hash_checks.values())
        and all(required_skill_exists_checks.values())
        and bool(writeup_inputs_manifest_validation.get("valid", False))
        and bool(package_build_validation.get("valid", False))
    )
    return {
        "valid": valid,
        "checks": {
            "route_mode_valid": route_mode_valid,
            "source_package_id_present": source_package_id_present,
            "package_scope_valid": package_scope_valid,
            "timeout_seconds_valid": timeout_valid,
            "content_review_exhaustion_policy_valid": (
                content_review_exhaustion_policy_valid
            ),
            "promotion_policy_valid": promotion_policy_valid,
            "patch_budget_valid": patch_budget_valid,
            "planner_prompt_hash_matches": planner_prompt_hash_matches,
            "writer_prompt_hash_matches": writer_prompt_hash_matches,
            "reviewer_prompt_hash_matches": reviewer_prompt_hash_matches,
            "source_hash_checks": source_hash_checks,
            "package_artifact_hash_checks": package_artifact_hash_checks,
            "package_build_validation": package_build_validation,
            "schema_hash_checks": schema_hash_checks,
            "skill_hash_checks": skill_hash_checks,
            "required_skill_exists_checks": required_skill_exists_checks,
            "writeup_inputs_manifest_validation": writeup_inputs_manifest_validation,
        },
    }


def _build_patch_context(
    *,
    project_dir: Path,
    patch_manifest_path: Path | None,
    review_issue_packet_path: Path | None,
) -> dict[str, Any]:
    resolved_patch_manifest_path = (
        patch_manifest_path.resolve() if patch_manifest_path else Path("")
    )
    resolved_review_issue_packet_path = (
        review_issue_packet_path.resolve() if review_issue_packet_path else Path("")
    )
    patch_manifest = (
        _read_json(resolved_patch_manifest_path)
        if str(resolved_patch_manifest_path).strip() and resolved_patch_manifest_path.exists()
        else {}
    )
    review_issue_packet = (
        _read_json(resolved_review_issue_packet_path)
        if str(resolved_review_issue_packet_path).strip()
        and resolved_review_issue_packet_path.exists()
        else {}
    )
    trigger_issue_ids = _normalize_string_list(
        patch_manifest.get(
            "trigger_issue_ids",
            review_issue_packet.get("blocking_issue_ids", []),
        )
    )
    issue_rows = (
        review_issue_packet.get("issues", [])
        if isinstance(review_issue_packet.get("issues", []), list)
        else []
    )
    page_budget = (
        review_issue_packet.get("page_budget", {})
        if isinstance(review_issue_packet.get("page_budget", {}), dict)
        else {}
    )
    issue_summaries: list[str] = []
    for issue in issue_rows:
        if not isinstance(issue, dict):
            continue
        issue_id = str(issue.get("issue_id", "") or "").strip()
        if trigger_issue_ids and issue_id not in trigger_issue_ids:
            continue
        title = str(issue.get("title", "") or "").strip()
        detail = str(issue.get("detail", "") or "").strip()
        summary = " :: ".join(part for part in (issue_id, title, detail) if part)
        if summary:
            issue_summaries.append(summary)

    route_dir = project_dir / "codex_route"
    draft_dir = route_dir / "draft"
    return {
        "patch_manifest_path": str(resolved_patch_manifest_path)
        if str(resolved_patch_manifest_path).strip()
        else "",
        "review_issue_packet_path": str(resolved_review_issue_packet_path)
        if str(resolved_review_issue_packet_path).strip()
        else "",
        "current_paper_path": str((project_dir / "paper_codex.md").resolve()),
        "current_appendix_support_path": str((project_dir / "writeup_inputs" / "appendix_support.json").resolve()),
        "current_appendix_brief_path": str((project_dir / "writeup_inputs" / "appendix_brief.json").resolve()),
        "current_reflection_brief_path": str((project_dir / "writeup_inputs" / "reflection_brief.json").resolve()),
        "current_claim_policy_path": str((draft_dir / "claim_policy.json").resolve()),
        "current_section_tasks_path": str((draft_dir / "section_tasks.json").resolve()),
        "current_sentence_manifest_path": str(
            (draft_dir / "sentence_manifest.json").resolve()
        ),
        "current_section_support_manifest_path": str(
            (draft_dir / SECTION_SUPPORT_MAPS_DIRNAME / "manifest.json").resolve()
        ),
        "trigger_issue_ids": trigger_issue_ids,
        "issue_summaries": issue_summaries,
        "page_budget": page_budget,
    }


def _normalize_paper_plan(parsed_output: dict[str, Any]) -> dict[str, Any]:
    raw_plan = (
        parsed_output.get("paper_plan", {})
        if isinstance(parsed_output.get("paper_plan", {}), dict)
        else {}
    )
    section_objectives = (
        raw_plan.get("section_objectives", [])
        if isinstance(raw_plan.get("section_objectives", []), list)
        else []
    )
    by_section = {
        _normalize_section_id(entry.get("section_id", "")): entry
        for entry in section_objectives
        if isinstance(entry, dict) and _normalize_section_id(entry.get("section_id", ""))
    }
    normalized_section_objectives = []
    for section_id in SIX_SECTION_ORDER:
        current = by_section.get(section_id, {})
        normalized_section_objectives.append(
            {
                "section_id": section_id,
                "objective": str(
                    current.get("objective", "") or f"Write the {SECTION_TITLES[section_id]} section."
                ).strip(),
            }
        )
    return {
        "schema_version": PAPER_PLAN_SCHEMA_VERSION,
        "storyline": str(raw_plan.get("storyline", "") or "").strip(),
        "section_objectives": normalized_section_objectives,
        "claim_allocation": (
            raw_plan.get("claim_allocation", [])
            if isinstance(raw_plan.get("claim_allocation", []), list)
            else []
        ),
        "evidence_allocation": (
            raw_plan.get("evidence_allocation", [])
            if isinstance(raw_plan.get("evidence_allocation", []), list)
            else []
        ),
        "figure_requirements": (
            raw_plan.get("figure_requirements", [])
            if isinstance(raw_plan.get("figure_requirements", []), list)
            else []
        ),
        "citation_requirements": (
            raw_plan.get("citation_requirements", [])
            if isinstance(raw_plan.get("citation_requirements", []), list)
            else []
        ),
        "main_vs_appendix_policy": str(
            raw_plan.get("main_vs_appendix_policy", "") or ""
        ).strip(),
        "claim_downgrade_rules": _normalize_string_list(
            raw_plan.get("claim_downgrade_rules", [])
        ),
        "known_risks": _normalize_string_list(raw_plan.get("known_risks", [])),
        "blocked_items": _normalize_string_list(raw_plan.get("blocked_items", [])),
    }


def _materialize_planner_outputs(
    *,
    project_dir: Path,
    planner_bundle: dict[str, Any],
    parsed_output: dict[str, Any],
) -> dict[str, Any]:
    plan_path = Path(str(planner_bundle.get("paper_plan_output_path", "") or "")).resolve()
    normalized_plan = _normalize_paper_plan(parsed_output)
    plan_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(plan_path, normalized_plan, ensure_ascii=False, indent=2)
    path_mismatch = {
        "paper_plan_output_path_matches": str(
            parsed_output.get("paper_plan_output_path", "") or ""
        ).strip()
        == str(plan_path)
    }
    success = bool(
        normalized_plan.get("storyline", "")
        and len(normalized_plan.get("section_objectives", [])) == len(SIX_SECTION_ORDER)
        and plan_path.exists()
    )
    return {
        "success": success,
        "paper_plan_path": str(plan_path),
        "path_mismatch": path_mismatch,
    }


def _write_fallback_paper_plan(*, project_dir: Path, projection: dict[str, Any]) -> dict[str, Any]:
    stage_paths = projection["stage_paths"]
    claim_index = projection["claim_index"]
    evidence_index = projection["evidence_index"]
    citation_index = projection["citation_index"]
    figure_inventory = projection["figure_inventory"]
    claims = claim_index.get("claims", []) if isinstance(claim_index.get("claims", []), list) else []
    evidence_rows = (
        evidence_index.get("evidence_rows", [])
        if isinstance(evidence_index.get("evidence_rows", []), list)
        else []
    )
    citation_intents = (
        citation_index.get("intents", [])
        if isinstance(citation_index.get("intents", []), list)
        else []
    )
    figure_cards = (
        figure_inventory.get("figure_cards", [])
        if isinstance(figure_inventory.get("figure_cards", []), list)
        else []
    )
    fallback_plan = {
        "schema_version": PAPER_PLAN_SCHEMA_VERSION,
        "storyline": "Fallback dry-run plan generated without a planner model execution.",
        "section_objectives": [
            {
                "section_id": section_id,
                "objective": f"Write the {SECTION_TITLES[section_id]} section conservatively."
            }
            for section_id in SIX_SECTION_ORDER
        ],
        "claim_allocation": [
            {
                "claim_id": str(claim.get("claim_id", "") or "").strip(),
                "section_id": str(claim.get("recommended_section", "") or "experiments").strip(),
                "disposition": "main" if bool(claim.get("main_text_eligible", False)) else "appendix",
            }
            for claim in claims
            if str(claim.get("claim_id", "") or "").strip()
        ],
        "evidence_allocation": [
            {
                "evidence_id": str(row.get("evidence_id", "") or "").strip(),
                "section_id": str(row.get("source_section", "") or "experiments").strip(),
                "usage": "main"
                if str(row.get("strength_tag", "") or "").strip() in {"primary", "supporting"}
                else "appendix",
            }
            for row in evidence_rows
            if str(row.get("evidence_id", "") or "").strip()
        ],
        "figure_requirements": [
            {
                "section_id": "experiments",
                "required_figure_ids": [
                    str(card.get("figure_id", "") or "").strip()
                    for card in figure_cards
                    if str(card.get("figure_id", "") or "").strip()
                ],
            }
        ],
        "citation_requirements": [
            {
                "section_id": section_id,
                "citation_intent_ids": [
                    str(intent.get("intent_id", "") or "").strip()
                    for intent in citation_intents
                    if str(intent.get("section", "") or "").strip() == section_id
                    and str(intent.get("intent_id", "") or "").strip()
                ],
            }
            for section_id in SIX_SECTION_ORDER
        ],
        "main_vs_appendix_policy": "Use main-text-eligible claims in the main story and defer secondary details to appendix.",
        "claim_downgrade_rules": [
            "Downgrade claims that lack direct paper-facing evidence.",
            "Move appendix-only evidence out of the main text.",
        ],
        "known_risks": [],
        "blocked_items": [],
    }
    atomic_write_json(
        stage_paths["paper_plan_path"],
        fallback_plan,
        ensure_ascii=False,
        indent=2,
    )
    return fallback_plan


def _build_planner_prompt(
    *,
    planner_bundle_path: Path,
    output_schema_path: Path,
    core_skill_path: Path | str = CORE_SKILL_PATH,
    planner_skill_path: Path | str = PLANNER_SKILL_PATH,
) -> str:
    return "\n".join(
        [
            "You are planning an AI4S paper from projected paper-stage inputs.",
            "",
            "Consult these workspace-local skill instructions before planning, in the listed order:",
            f"- {core_skill_path}",
            f"- {planner_skill_path}",
            "",
            "Read the planner input bundle first:",
            f"- {planner_bundle_path}",
            "",
            "Use only the files listed in `visible_input_paths`.",
            "Do not open unrelated package files or repo files.",
            "Do not draft manuscript prose.",
            "",
            "Your task:",
            "1. Produce a complete paper plan.",
            "2. Keep the plan evidence-first and conservative.",
            "3. Explicitly decide main-text versus appendix placement.",
            "4. Explicitly downgrade or block weak claims instead of forcing them into the storyline.",
            "",
            "Return one final JSON object matching this schema path:",
            f"- {output_schema_path}",
        ]
    ).strip() + "\n"


def _build_prompt(
    *,
    route_inputs_path: Path,
    output_schema_path: Path,
    patch_context: dict[str, Any] | None = None,
    route_inputs_payload: dict[str, Any] | None = None,
    core_skill_path: Path | str = CORE_SKILL_PATH,
    writer_skill_path: Path | str = WRITER_SKILL_PATH,
    writer_skill_paths: list[Path | str] | None = None,
    evidence_skill_path: Path | str | None = None,
) -> str:
    if evidence_skill_path and not core_skill_path:
        core_skill_path = evidence_skill_path
    route_inputs_payload = (
        route_inputs_payload
        if isinstance(route_inputs_payload, dict)
        else _read_json(route_inputs_path)
    )
    page_constraints = (
        route_inputs_payload.get("page_constraints", {})
        if isinstance(route_inputs_payload.get("page_constraints", {}), dict)
        else {}
    )
    page_limit = int(
        page_constraints.get("main_text_page_target", page_constraints.get("page_limit", 0))
        or 0
    )
    page_policy = str(
        page_constraints.get("main_text_page_policy", "exact")
        or "exact"
    ).strip().lower() or "exact"
    ordered_writer_skill_paths = _ordered_writer_skill_path_texts(
        core_skill_path=core_skill_path,
        planner_skill_path="",
        writer_skill_path=writer_skill_path,
        writer_skill_paths=writer_skill_paths,
    )
    resolved_skill_lines = [f"- {skill_path}" for skill_path in ordered_writer_skill_paths]
    prompt_lines = [
        "You are writing or revising an AI4S paper from a scoped role bundle.",
        "",
        "Consult these workspace-local skill instructions before drafting, in the listed order:",
        *resolved_skill_lines,
        "",
        "Read the writer bundle first:",
        f"- {route_inputs_path}",
        "",
        "Subflow purpose: turn the frozen paper plan plus role-scoped section packets into a reviewable six-section manuscript and compact structured sidecars.",
        "This subflow is for evidence-faithful drafting, not final PDF layout polish.",
        "",
        "Use only the paths listed in `visible_input_paths`.",
        "Treat every path outside the declared bundle scope as out of bounds.",
        "Use the frozen paper plan instead of making up a new plan.",
        "Primary inputs are the frozen paper plan, compact paper context, the seed draft, and the scoped section source packets.",
        "Each section packet already includes the scoped claim, evidence, citation, and figure rows needed for that section.",
        "In revision mode, the current draft, issue packet, plan patch, and targeted support maps are the additional inputs.",
        "In revision mode, modify only what the issue packet requires.",
        "Required outputs are `paper_markdown`, `improvement_notes_markdown`, `claim_policy`, `section_tasks`, and `revision_response` in one final JSON object.",
    ]
    normalized_patch_context = patch_context or {}
    if page_limit > 0:
        if page_policy == "upper_bound":
            page_budget_lines = [
                "",
                f"Hard main-text page requirement: the rendered main paper must be at most {page_limit} pages before References/backmatter.",
                "References and appendix pages do not count toward that budget.",
                "A shorter main paper is valid under this policy; only a longer main paper is blocked by the route gates.",
            ]
        else:
            page_budget_lines = [
                "",
                f"Hard main-text page requirement: the rendered main paper must be exactly {page_limit} pages before References/backmatter.",
                "References and appendix pages do not count toward that budget; a page that contains main-text body before the References heading still counts as a main-text page.",
                f"Therefore References may begin after body text on page {page_limit}, or at the top of page {page_limit + 1}; do not force an extra page break solely for References.",
                "A shorter or longer main paper is invalid and will be blocked by the route gates.",
                "Do not satisfy the page target by padding with blank pages, manual page breaks, or appendix movement.",
            ]
        prompt_lines.extend(
            page_budget_lines
        )
    if normalized_patch_context:
        trigger_issue_ids = _normalize_string_list(
            normalized_patch_context.get("trigger_issue_ids", [])
        )
        issue_summaries = _normalize_string_list(
            normalized_patch_context.get("issue_summaries", [])
        )
        prompt_lines.extend(
            [
                "",
                "Patch mode is active.",
                "Read the current draft artifacts listed below before making changes:",
                f"- {normalized_patch_context.get('current_paper_path', '')}",
                f"- {normalized_patch_context.get('current_claim_policy_path', '')}",
                f"- {normalized_patch_context.get('current_section_tasks_path', '')}",
                f"- {normalized_patch_context.get('current_sentence_manifest_path', '')}",
                f"- {normalized_patch_context.get('current_section_support_manifest_path', '')}",
                f"- {normalized_patch_context.get('patch_manifest_path', '')}",
                f"- {normalized_patch_context.get('review_issue_packet_path', '')}",
                "",
                "Only address the review-triggered issues in this patch round.",
                "If the review issues concern appendix disclosures or appendix organization, repair the appendix support and appendix brief artifacts as part of the same round.",
            ]
        )
        if trigger_issue_ids:
            prompt_lines.append(
                "Trigger issue IDs: " + ", ".join(trigger_issue_ids)
            )
        if issue_summaries:
            prompt_lines.extend(
                [
                    "Issue summaries:",
                    *[f"- {summary}" for summary in issue_summaries],
                ]
            )
        patch_page_budget = (
            normalized_patch_context.get("page_budget", {})
            if isinstance(normalized_patch_context.get("page_budget", {}), dict)
            else {}
        )
        if patch_page_budget:
            patch_policy = str(patch_page_budget.get("policy", "exact") or "exact").strip().lower()
            patch_expected = int(patch_page_budget.get("expected_main_page_count", 0) or 0)
            patch_actual = int(patch_page_budget.get("actual_main_page_count", 0) or 0)
            if patch_policy == "exact" and patch_expected > 0 and patch_actual > 0:
                shortfall = max(0, patch_expected - patch_actual)
                overage = max(0, patch_actual - patch_expected)
                prompt_lines.extend(
                    [
                        "",
                        f"Observed main-text page budget: actual {patch_actual}, expected exactly {patch_expected}.",
                    ]
                )
                if shortfall > 0:
                    prompt_lines.extend(
                        [
                            f"This patch is a main-text underflow repair: add about {shortfall} page(s) of substantive main-section prose before adjusting figures or tables.",
                            "Expand Abstract, Introduction, Related Work, Methodology, Experiments, and Conclusion using existing claims, evidence, limitations, and analysis.",
                            "Do not solve underflow by inserting page breaks, moving References later, enlarging floats, or padding the appendix.",
                        ]
                    )
                elif overage > 0:
                    prompt_lines.append(
                        f"This patch is a main-text overage repair: compress about {overage} page(s) without dropping required evidence."
                    )
        prompt_lines.extend(
            [
                "Preserve already-supported claims, figures, numbers, and citations unless a listed issue requires a conservative correction.",
                "Return a full replacement six-section draft and full structured sidecars, not a partial diff.",
            ]
        )

    prompt_lines.extend(
        [
            "",
            "Your task:",
            "1. Return a complete six-section paper draft in `paper_markdown`.",
            "2. Return compact revision notes in `improvement_notes_markdown`.",
            "3. Return `claim_policy` using only known claim IDs already present in the bundle inputs.",
            "4. Return `section_tasks` for all six sections using only known claim, evidence, citation-intent, and figure IDs from the package.",
            "5. Always return `revision_response`; in draft mode use empty `resolved_issue_ids` and `remaining_issue_ids` arrays, and in revision mode map fixes back to issue IDs.",
            "6. Set `paper_ready=true` when you have produced a complete, evidence-faithful six-section draft that is ready for downstream content review, render, and PDF review.",
            "7. Do not set `paper_ready=false` only because page budget, figure placement, layout, or other rendered-PDF checks still require downstream reviewer verification.",
            "8. Reserve `paper_ready=false` for cases where the manuscript itself is incomplete, structurally invalid, missing required sections/sidecars, or not yet reviewable as a full draft.",
            "9. Do not invent metrics, datasets, baselines, figures, citations, or claims.",
            "10. In Methodology, do not surface appendix-only low-level implementation inventories such as raw bucket lists, orientation-bin catalogs, or bare Greek-letter LaTeX macros in prose; summarize them at a higher level.",
            "11. Do not describe outlook, perspective, or review citations as if they were direct model papers or predictor exemplars; use them only as field context.",
            "12. When the scoped main artifacts show three paired rows, do not narrate a hidden fourth summary or retrieval-side mean outside those artifacts.",
            "13. Do not write files directly. The route driver will materialize the canonical outputs from your JSON.",
            "",
            "The six required sections are exactly, in this order:",
            "- Abstract",
            "- Introduction",
            "- Related Work",
            "- Methodology",
            "- Experiments",
            "- Conclusion",
            "",
            "Use the canonical output paths declared in the writer bundle for manuscript and sidecar outputs.",
            "",
            "Return one final JSON object matching this schema path:",
            f"- {output_schema_path}",
        ]
    )
    return "\n".join(prompt_lines).strip() + "\n"


def _write_status(path: Path, payload: dict[str, Any]) -> None:
    atomic_write_json(path, payload, ensure_ascii=False, indent=2)


def _write_pending_writer_session_status(
    *,
    session_status_path: Path,
    project_dir: Path,
    container_name: str,
    execution_mode: str,
) -> None:
    atomic_write_json(
        session_status_path,
        {
            "schema_version": "paper_codex_writer_session_v1",
            "role": WRITER_WORKSPACE_ROLE,
            "project_root": str(project_dir),
            "container_name": str(container_name or "").strip(),
            "session_status_path": str(session_status_path),
            "execution_mode": str(execution_mode or "").strip(),
            "debug_mode_enabled": bool(PaperConfig.MULTIMODAL_CODEX_DEBUG_MODE),
            "session_reused": execution_mode == "patch_round",
            "session_started": False,
            "container_running": False,
            "execution_status": "pending",
            "cleanup_requested": False,
            "cleanup_attempted": False,
            "cleanup_completed": False,
            "cleanup_skipped_due_to_debug": False,
            "cleanup_decision": "pending",
            "cleanup_reason": "",
            "writer_failure_detected": False,
            "writer_failure_reason": "",
        },
        ensure_ascii=False,
        indent=2,
    )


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


def _read_text_artifact(path: Path) -> str:
    if not path.exists() or not path.is_file():
        return ""
    return path.read_text(encoding="utf-8", errors="replace")


def _tail_text_blob(
    text: str,
    *,
    max_lines: int = 80,
    max_chars: int = 12000,
) -> str:
    raw_text = str(text or "")
    if not raw_text:
        return ""
    lines = raw_text.splitlines()
    if len(lines) > max_lines:
        raw_text = "\n".join(lines[-max_lines:])
    if len(raw_text) > max_chars:
        raw_text = raw_text[-max_chars:]
    return raw_text


def _extract_last_command_execution_command(value: Any) -> str:
    last_command = ""
    if isinstance(value, dict):
        value_type = str(value.get("type", "") or "").strip().lower()
        if value_type == "command_execution":
            command = str(
                value.get("command", "")
                or value.get("input", "")
                or value.get("name", "")
                or ""
            ).strip()
            if command:
                last_command = command
        command_execution = value.get("command_execution", {})
        if isinstance(command_execution, dict):
            command = str(
                command_execution.get("command", "")
                or command_execution.get("input", "")
                or command_execution.get("name", "")
                or ""
            ).strip()
            if command:
                last_command = command
        for nested_value in value.values():
            nested_command = _extract_last_command_execution_command(nested_value)
            if nested_command:
                last_command = nested_command
        return last_command
    if isinstance(value, list):
        for nested_value in value:
            nested_command = _extract_last_command_execution_command(nested_value)
            if nested_command:
                last_command = nested_command
    return last_command


def _extract_event_activity(events_text: str) -> dict[str, Any]:
    event_count = 0
    parse_error_count = 0
    last_event_type = ""
    last_item_id = ""
    last_item_type = ""
    last_command_execution_command = ""
    assistant_completed_item_seen = False

    for raw_line in str(events_text or "").splitlines():
        stripped_line = raw_line.strip()
        if not stripped_line:
            continue
        try:
            event = json.loads(stripped_line)
        except json.JSONDecodeError:
            parse_error_count += 1
            continue
        if not isinstance(event, dict):
            continue
        event_count += 1
        event_type = str(event.get("type", "") or event.get("event", "") or "").strip()
        if event_type:
            last_event_type = event_type
        item = event.get("item", {})
        if isinstance(item, dict):
            item_id = str(item.get("id", "") or "").strip()
            item_type = str(item.get("type", "") or "").strip()
            if item_id:
                last_item_id = item_id
            if item_type:
                last_item_type = item_type
            if event_type == "item.completed" and item_type == "assistant_message":
                assistant_completed_item_seen = True
        nested_command = _extract_last_command_execution_command(event)
        if nested_command:
            last_command_execution_command = nested_command

    return {
        "event_count": event_count,
        "parse_error_count": parse_error_count,
        "last_event_type": last_event_type,
        "last_item_id": last_item_id,
        "last_item_type": last_item_type,
        "last_command_execution_command": last_command_execution_command,
        "assistant_completed_item_seen": assistant_completed_item_seen,
    }


def _collect_disconnect_indicators(*texts: str) -> list[str]:
    combined_text = "\n".join(str(text or "") for text in texts).lower()
    indicators: list[str] = []
    for marker in STREAM_DISCONNECT_MARKERS:
        if marker in combined_text and marker not in indicators:
            indicators.append(marker)
    return indicators


def _build_writer_session_status_summary(
    *,
    status_payload: dict[str, Any],
    docker_execution: dict[str, Any],
) -> dict[str, Any]:
    docker_result = (
        docker_execution.get("docker_result", {})
        if isinstance(docker_execution.get("docker_result", {}), dict)
        else {}
    )
    session_payload = (
        docker_execution.get("session_payload", {})
        if isinstance(docker_execution.get("session_payload", {}), dict)
        else {}
    )
    return {
        "container_name": str(
            session_payload.get("container_name", "")
            or status_payload.get("writer_session_container_name", "")
            or ""
        ).strip(),
        "session_status_path": str(
            session_payload.get("session_status_path", "")
            or status_payload.get("writer_session_status_path", "")
            or ""
        ).strip(),
        "container_running": bool(session_payload.get("container_running", False)),
        "execution_status": str(
            session_payload.get("execution_status", "")
            or docker_result.get("execution_status", "")
            or ""
        ).strip(),
        "session_reused": bool(session_payload.get("session_reused", False)),
        "session_started": bool(session_payload.get("session_started", False)),
        "session_container_preserved_on_timeout": bool(
            session_payload.get("session_container_preserved_on_timeout", False)
        ),
        "debug_mode_enabled": bool(PaperConfig.MULTIMODAL_CODEX_DEBUG_MODE),
    }


def _build_execution_diagnostics(
    *,
    execution_backend: str,
    cli_validation: dict[str, Any],
    docker_execution: dict[str, Any],
    parsed_output: dict[str, Any],
    stdout_path: Path,
    stderr_path: Path,
    events_output_path: Path,
) -> dict[str, Any]:
    docker_result = (
        docker_execution.get("docker_result", {})
        if isinstance(docker_execution.get("docker_result", {}), dict)
        else {}
    )
    stdout_text = _read_text_artifact(stdout_path)
    stderr_text = _read_text_artifact(stderr_path)
    events_text = _read_text_artifact(events_output_path)
    stderr_warnings_path_text = str(
        docker_result.get("stderr_warnings_path", "") or ""
    ).strip()
    stderr_warnings_text = (
        _read_text_artifact(Path(stderr_warnings_path_text).resolve())
        if stderr_warnings_path_text
        else ""
    )
    stdout_tail = _tail_text_blob(stdout_text)
    stderr_tail = _tail_text_blob(stderr_text)
    events_tail = _tail_text_blob(events_text, max_lines=120, max_chars=16000)
    stderr_warnings_tail = _tail_text_blob(
        stderr_warnings_text,
        max_lines=40,
        max_chars=4000,
    )
    event_activity = _extract_event_activity(events_text)
    disconnect_indicators = _collect_disconnect_indicators(
        stdout_tail,
        stderr_tail,
        events_tail,
        stderr_warnings_tail,
    )
    timed_out = bool(
        docker_result.get("timed_out", False)
        or str(docker_result.get("execution_status", "") or "").strip() == "timeout"
        or str(cli_validation.get("execution_status", "") or "").strip() == "timeout"
        or str(cli_validation.get("validation_error", "") or "").strip()
        == "docker_exec_timeout"
    )
    recovered = bool(cli_validation.get("recovered", False))
    parsed_output_status = str(parsed_output.get("status", "") or "").strip().lower()
    timeout_classification = ""
    if timed_out:
        if disconnect_indicators and not recovered:
            timeout_classification = "stream_disconnected_before_completion"
        elif recovered or bool(event_activity.get("assistant_completed_item_seen", False)):
            timeout_classification = "time_budget_exhausted_after_output_emission"
        else:
            timeout_classification = "time_budget_exhausted_before_completion"

    return {
        "schema_version": "paper_codex_route_execution_diagnostics_v1",
        "execution_backend": str(execution_backend or "").strip(),
        "timed_out": timed_out,
        "timeout_classification": timeout_classification,
        "disconnect_indicators": disconnect_indicators,
        "docker_execution_status": str(
            docker_result.get("execution_status", "") or ""
        ).strip(),
        "docker_timed_out": bool(docker_result.get("timed_out", False)),
        "session_container_preserved_on_timeout": bool(
            docker_result.get("session_container_preserved_on_timeout", False)
        ),
        "cli_execution_status": str(
            cli_validation.get("execution_status", "") or ""
        ).strip(),
        "cli_validation_error": str(
            cli_validation.get("validation_error", "") or ""
        ).strip(),
        "schema_valid": bool(cli_validation.get("schema_valid", False)),
        "recovered": recovered,
        "recovery_source": str(cli_validation.get("recovery_source", "") or "").strip(),
        "parsed_output_status": parsed_output_status,
        "last_event_type": str(event_activity.get("last_event_type", "") or "").strip(),
        "last_item_id": str(event_activity.get("last_item_id", "") or "").strip(),
        "last_item_type": str(event_activity.get("last_item_type", "") or "").strip(),
        "last_active_command": str(
            event_activity.get("last_command_execution_command", "") or ""
        ).strip(),
        "last_command_execution_command": str(
            event_activity.get("last_command_execution_command", "") or ""
        ).strip(),
        "assistant_completed_item_seen": bool(
            event_activity.get("assistant_completed_item_seen", False)
        ),
        "events_line_count": int(event_activity.get("event_count", 0) or 0),
        "events_parse_error_count": int(
            event_activity.get("parse_error_count", 0) or 0
        ),
        "session_exec_command": " ".join(
            str(item)
            for item in (
                docker_result.get("command", [])
                if isinstance(docker_result.get("command", []), list)
                else []
            )
            if str(item).strip()
        ),
        "stdout_tail": stdout_tail,
        "stderr_tail": stderr_tail,
        "stderr_warnings_tail": stderr_warnings_tail,
        "events_tail": events_tail,
    }


def _normalize_claim_policy_entries(
    raw_claim_policy: Any,
    claim_lookup: dict[str, dict[str, Any]],
    evidence_lookup: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    entries = raw_claim_policy if isinstance(raw_claim_policy, list) else []
    normalized_entries: list[dict[str, Any]] = []
    unknown_claim_ids: list[str] = []
    unknown_evidence_ids: list[str] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        claim_id = str(entry.get("claim_id", "") or "").strip()
        if not claim_id:
            continue
        claim = claim_lookup.get(claim_id, {})
        if not claim:
            unknown_claim_ids.append(claim_id)
        section_id = _normalize_section_id(
            entry.get("section_id", "") or claim.get("recommended_section", "")
        ) or "experiments"
        supporting_evidence_ids = _normalize_string_list(
            entry.get("supporting_evidence_ids", claim.get("supporting_evidence_ids", []))
        )
        counter_evidence_ids = _normalize_string_list(
            entry.get("counter_evidence_ids", claim.get("counter_evidence_ids", []))
        )
        for evidence_id in supporting_evidence_ids + counter_evidence_ids:
            if evidence_id not in evidence_lookup and evidence_id not in unknown_evidence_ids:
                unknown_evidence_ids.append(evidence_id)
        policy = str(entry.get("policy", "") or "").strip().lower()
        if policy not in {"use", "defer", "exclude"}:
            policy = "use" if bool(claim.get("main_text_eligible", False)) else "defer"
        normalized_entries.append(
            {
                "claim_id": claim_id,
                "claim_text": str(
                    entry.get("claim_text", "") or claim.get("claim_text", "")
                ).strip(),
                "section_id": section_id,
                "policy": policy,
                "rationale": str(entry.get("rationale", "") or "").strip(),
                "supporting_evidence_ids": supporting_evidence_ids,
                "counter_evidence_ids": counter_evidence_ids,
                "main_text_eligible": bool(claim.get("main_text_eligible", False)),
                "recommended_section": str(
                    claim.get("recommended_section", "") or ""
                ).strip(),
            }
        )
    return normalized_entries, unknown_claim_ids, unknown_evidence_ids


def _default_section_task(
    section_id: str,
    claim_policy_entries: list[dict[str, Any]],
    citation_lookup: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    default_claim_ids = [
        entry["claim_id"]
        for entry in claim_policy_entries
        if entry.get("section_id") == section_id and entry.get("policy") != "exclude"
    ]
    default_evidence_ids = []
    for entry in claim_policy_entries:
        if entry.get("section_id") != section_id or entry.get("policy") == "exclude":
            continue
        for evidence_id in _normalize_string_list(entry.get("supporting_evidence_ids", [])):
            if evidence_id not in default_evidence_ids:
                default_evidence_ids.append(evidence_id)
    default_citation_intent_ids = [
        intent_id
        for intent_id, intent in citation_lookup.items()
        if str(intent.get("section", "") or "").strip() == section_id
    ]
    return {
        "section_id": section_id,
        "goal": f"Draft the {SECTION_TITLES[section_id]} section conservatively.",
        "claim_ids": default_claim_ids,
        "evidence_ids": default_evidence_ids,
        "citation_intent_ids": default_citation_intent_ids,
        "figure_ids": [],
        "notes": "",
    }


def _normalize_section_task_entries(
    raw_section_tasks: Any,
    claim_policy_entries: list[dict[str, Any]],
    claim_lookup: dict[str, dict[str, Any]],
    evidence_lookup: dict[str, dict[str, Any]],
    citation_lookup: dict[str, dict[str, Any]],
    figure_lookup: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, list[str]]]:
    entries = raw_section_tasks if isinstance(raw_section_tasks, list) else []
    by_section: dict[str, dict[str, Any]] = {}
    unknown_ids = {
        "claims": [],
        "evidence": [],
        "citation_intents": [],
        "figures": [],
    }

    for entry in entries:
        if not isinstance(entry, dict):
            continue
        section_id = _normalize_section_id(entry.get("section_id", ""))
        if not section_id:
            continue
        claim_ids = _normalize_string_list(entry.get("claim_ids", []))
        evidence_ids = _normalize_string_list(entry.get("evidence_ids", []))
        citation_intent_ids = _normalize_string_list(entry.get("citation_intent_ids", []))
        figure_ids = _normalize_string_list(entry.get("figure_ids", []))
        for claim_id in claim_ids:
            if claim_id not in claim_lookup and claim_id not in unknown_ids["claims"]:
                unknown_ids["claims"].append(claim_id)
        for evidence_id in evidence_ids:
            if evidence_id not in evidence_lookup and evidence_id not in unknown_ids["evidence"]:
                unknown_ids["evidence"].append(evidence_id)
        for intent_id in citation_intent_ids:
            if intent_id not in citation_lookup and intent_id not in unknown_ids["citation_intents"]:
                unknown_ids["citation_intents"].append(intent_id)
        for figure_id in figure_ids:
            if figure_id not in figure_lookup and figure_id not in unknown_ids["figures"]:
                unknown_ids["figures"].append(figure_id)
        by_section[section_id] = {
            "section_id": section_id,
            "goal": str(entry.get("goal", "") or "").strip(),
            "claim_ids": claim_ids,
            "evidence_ids": evidence_ids,
            "citation_intent_ids": citation_intent_ids,
            "figure_ids": figure_ids,
            "notes": str(entry.get("notes", "") or "").strip(),
        }

    normalized_entries: list[dict[str, Any]] = []
    for section_id in SIX_SECTION_ORDER:
        default_entry = _default_section_task(section_id, claim_policy_entries, citation_lookup)
        current = by_section.get(section_id, {})
        normalized_entries.append(
            {
                "section_id": section_id,
                "goal": str(current.get("goal", "") or default_entry["goal"]).strip(),
                "claim_ids": _normalize_string_list(
                    current.get("claim_ids", default_entry["claim_ids"])
                ),
                "evidence_ids": _normalize_string_list(
                    current.get("evidence_ids", default_entry["evidence_ids"])
                ),
                "citation_intent_ids": _normalize_string_list(
                    current.get("citation_intent_ids", default_entry["citation_intent_ids"])
                ),
                "figure_ids": _normalize_string_list(
                    current.get("figure_ids", default_entry["figure_ids"])
                ),
                "notes": str(current.get("notes", "") or default_entry["notes"]).strip(),
            }
        )

    return normalized_entries, unknown_ids


def _read_current_paper_plan(project_dir: Path) -> dict[str, Any]:
    try:
        plan_path = Path(build_paper_stage_paths(project_dir)["paper_plan_path"]).resolve()
    except Exception:
        return {}
    payload = _read_json(plan_path)
    return payload if isinstance(payload, dict) else {}


def _paper_plan_excluded_main_text_evidence_ids(
    paper_plan: dict[str, Any] | None,
) -> set[str]:
    plan = paper_plan if isinstance(paper_plan, dict) else {}
    excluded: set[str] = set()
    evidence_rows = (
        plan.get("evidence_allocation", [])
        if isinstance(plan.get("evidence_allocation", []), list)
        else []
    )
    for row in evidence_rows:
        if not isinstance(row, dict):
            continue
        evidence_id = str(row.get("evidence_id", "") or "").strip()
        if not evidence_id:
            continue
        usage = str(row.get("usage", "") or "").strip().lower()
        section_id = _normalize_section_id(row.get("section_id", ""))
        raw_section = str(row.get("section_id", "") or "").strip().lower()
        if (
            usage in MAIN_TEXT_EVIDENCE_EXCLUSION_USAGES
            or section_id == "appendix"
            or raw_section == "appendix"
        ):
            excluded.add(evidence_id)
    return excluded


def _drop_values(values: Any, blocked_values: set[str]) -> list[str]:
    return [
        value
        for value in _normalize_string_list(values)
        if value not in blocked_values
    ]


def _filter_main_text_evidence_against_plan(
    *,
    claim_policy_entries: list[dict[str, Any]],
    section_tasks: list[dict[str, Any]],
    paper_plan: dict[str, Any] | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    excluded_evidence_ids = _paper_plan_excluded_main_text_evidence_ids(paper_plan)
    if not excluded_evidence_ids:
        return claim_policy_entries, section_tasks

    filtered_claim_policy: list[dict[str, Any]] = []
    for entry in claim_policy_entries:
        current = dict(entry)
        if str(current.get("policy", "") or "").strip().lower() == "use":
            current["supporting_evidence_ids"] = _drop_values(
                current.get("supporting_evidence_ids", []),
                excluded_evidence_ids,
            )
            current["counter_evidence_ids"] = _drop_values(
                current.get("counter_evidence_ids", []),
                excluded_evidence_ids,
            )
        filtered_claim_policy.append(current)

    filtered_section_tasks: list[dict[str, Any]] = []
    for task in section_tasks:
        current = dict(task)
        section_id = _normalize_section_id(current.get("section_id", ""))
        if section_id in SIX_SECTION_ORDER:
            current["evidence_ids"] = _drop_values(
                current.get("evidence_ids", []),
                excluded_evidence_ids,
            )
        filtered_section_tasks.append(current)
    return filtered_claim_policy, filtered_section_tasks


def _paper_plan_blocks_multiscale_casp14_benefit(
    paper_plan: dict[str, Any] | None,
) -> bool:
    plan = paper_plan if isinstance(paper_plan, dict) else {}
    blocked_items = (
        plan.get("blocked_items", [])
        if isinstance(plan.get("blocked_items", []), list)
        else []
    )
    for item in blocked_items:
        lowered = str(item or "").strip().lower()
        if "multiscale" in lowered and "casp14" in lowered and "benefit" in lowered:
            return True
    return False


def _is_blocked_multiscale_casp14_sentence(sentence: str) -> bool:
    lowered = str(sentence or "").strip().lower()
    if "narrow descriptive observation" in lowered and "preserv" in lowered:
        return True
    if "we keep this as context" in lowered and "positive claim" in lowered:
        return True
    if "multiscale" not in lowered or "casp14" not in lowered:
        return False

    for term in MULTISCALE_CASP14_POSITIVE_TERMS:
        for match in re.finditer(rf"\b{re.escape(term)}\w*\b", lowered):
            start, end = match.span()
            before = lowered[max(0, start - 40) : start]
            after = lowered[end : min(len(lowered), end + 50)]
            if re.search(
                r"\b(no|not|without|lack(?:s|ed|ing)?|negative|nonpositive)\s+"
                r"(?:\w+\s+){0,3}$",
                before,
            ):
                continue
            if re.search(
                r"^\s*(?:was|were|is|are|remains?|remain|became|becomes)?\s*"
                r"(?:not\s+(?:positive|better|beneficial|supported)|negative|"
                r"nonpositive|worse|lower|neutral|absent|unsupported)\b",
                after,
            ):
                continue
            return True
    return False


def _remove_blocked_multiscale_casp14_claims(
    experiments_text: str,
    *,
    paper_plan: dict[str, Any] | None,
) -> str:
    if not _paper_plan_blocks_multiscale_casp14_benefit(paper_plan):
        return str(experiments_text or "")

    paragraphs: list[str] = []
    for paragraph in re.split(r"\n\s*\n", str(experiments_text or "").strip()):
        paragraph_text = paragraph.strip()
        if not paragraph_text:
            continue
        sentences = [
            sentence.strip()
            for sentence in SENTENCE_SPLIT_RE.split(paragraph_text)
            if sentence.strip()
        ]
        kept_sentences = [
            sentence
            for sentence in sentences
            if not _is_blocked_multiscale_casp14_sentence(sentence)
        ]
        if kept_sentences:
            paragraphs.append(" ".join(kept_sentences))
    return "\n\n".join(paragraphs).strip()


def _repair_embedded_control_hex_escapes(text: str) -> str:
    def _replace(match: re.Match[str]) -> str:
        prefix = f"{ord(match.group(1)):02x}"
        codepoint_hex = prefix + match.group(2)
        try:
            candidate = chr(int(codepoint_hex, 16))
        except ValueError:
            return match.group(2)
        if candidate.isprintable() and not NONWHITESPACE_CONTROL_CHAR_RE.search(candidate):
            return candidate
        return match.group(2)

    return CONTROL_HEX_ESCAPE_RE.sub(_replace, str(text or ""))


def _sanitize_writer_markdown_text(text: str) -> str:
    sanitized = _repair_embedded_control_hex_escapes(text)
    sanitized = NONWHITESPACE_CONTROL_CHAR_RE.sub("", sanitized)
    for raw_char, latex_replacement in LATEX_UNICODE_REPLACEMENTS.items():
        sanitized = sanitized.replace(raw_char, latex_replacement)
    for macro, replacement in (
        (r"\alpha", r"$\alpha$"),
        (r"\beta", r"$\beta$"),
        (r"\gamma", r"$\gamma$"),
        (r"\Delta", r"$\Delta$"),
    ):
        sanitized = re.sub(
            rf"(?<!\$){re.escape(macro)}(?![A-Za-z])",
            lambda _match, repl=replacement: repl,
            sanitized,
        )
    sanitized = sanitized.replace(r"C$\beta$--C$\beta$", r"C$\beta$-C$\beta$")
    return sanitized


def _candidate_titles(payload: dict[str, Any] | None) -> list[str]:
    if not isinstance(payload, dict):
        return []
    candidates = payload.get("candidates", [])
    if not isinstance(candidates, list):
        return []
    return [
        str(row.get("title", "") or "").strip()
        for row in candidates
        if isinstance(row, dict) and str(row.get("title", "") or "").strip()
    ]


def _has_backbone_specific_esmfold_citation(
    citation_candidates: dict[str, Any] | None,
) -> bool:
    for title in _candidate_titles(citation_candidates):
        lowered = title.lower()
        if "esmfold" in lowered:
            return True
        if "atomic-level protein structure" in lowered and "language model" in lowered:
            return True
    return False


def _downgrade_uncited_backbone_language(
    text: str,
    *,
    citation_candidates: dict[str, Any] | None,
) -> str:
    if _has_backbone_specific_esmfold_citation(citation_candidates):
        return str(text or "")

    rewritten = str(text or "")
    replacements = (
        ("an ESMFold-based backbone", "a strong single-sequence backbone"),
        ("an ESMFold-based predictor", "a strong single-sequence backbone predictor"),
        ("an ESMFold-style predictor", "a strong single-sequence backbone predictor"),
        ("an ESMFold-based model", "a strong single-sequence backbone model"),
        ("an ESMFold backbone", "a strong single-sequence backbone"),
        ("ESMFold-based backbone", "single-sequence backbone"),
        ("ESMFold-based predictor", "single-sequence backbone predictor"),
        ("ESMFold-style predictor", "single-sequence backbone predictor"),
        ("ESMFold-based model", "single-sequence backbone model"),
        ("ESMFold backbone", "single-sequence backbone"),
        ("ESMFold pair representation", "backbone pair representation"),
        ("ESM or ESMFold stack", "backbone sequence stack"),
    )
    for source, target in replacements:
        rewritten = rewritten.replace(source, target)
    return rewritten


def _soften_methodology_attribution(methodology_text: str) -> str:
    pattern = re.compile(
        r"It also sharpens the scientific interpretation of the experiment: if the "
        r"branch helps, the gain must come from reusable local geometric "
        r"regularities rather than from direct target leakage or from global "
        r"structural retrieval\.",
        flags=re.IGNORECASE,
    )
    replacement = (
        "It also strengthens the control logic of the experiment by reducing the "
        "risk that any observed effect is acting as direct target leakage or broad "
        "structural retrieval. The main text therefore treats these access "
        "constraints as risk-reduction evidence rather than as standalone causal "
        "identification."
    )
    return pattern.sub(replacement, str(methodology_text or ""))


def _sanitize_methodology_scope(methodology_text: str) -> str:
    text = str(methodology_text or "")
    replacements = (
        (
            "The scoped package also records an exploratory 8/12/16 multiscale bank with half-window or full-window overlap depending on the scale, but that variant is evaluated separately as a component comparison rather than as the basis of the main headline comparison.",
            "The visible evidence also includes an exploratory 8/12/16 multiscale bank with half-window strides, but that variant is evaluated separately as a component comparison rather than as the basis of the main headline comparison.",
        ),
        (
            "The headline paired comparison is defined by a single-scale local bank attached to the backbone baseline. The visible evidence also includes an exploratory 8/12/16 multiscale bank with half-window strides, but that variant is evaluated separately as a component comparison rather than as the basis of the main headline comparison. A frozen sequence representation model produces token-level embeddings for the center window of each fragment, these are pooled into retrieval keys, and the stored values summarize local geometry rather than full atomic coordinates.",
            "The headline paired comparison is defined by a single-scale local bank attached to the backbone baseline. A frozen sequence representation model produces token-level embeddings for the center window of each fragment, these are pooled into retrieval keys, and the stored values summarize local geometry rather than full atomic coordinates. An exploratory multiscale variant is discussed separately rather than treated as part of the main claim.",
        ),
        (
            "The scoped implementation examples include discretized Cbeta-Cbeta distance patterns, backbone-relative orientation bins, and optional coarse secondary-structure labels in the fragment neighborhood.",
            "The visible implementation examples keep the retrieved values as compact local geometric summaries rather than a richer template-like representation.",
        ),
        (
            "The scoped implementation examples include discretized C$\\beta$-C$\\beta$ distance patterns, backbone-relative orientation bins, and optional coarse secondary-structure labels in the fragment neighborhood.",
            "The visible implementation examples keep the retrieved values as compact local geometric summaries rather than a richer template-like representation.",
        ),
        (
            "The visible implementation examples emphasize discretized Cbeta-Cbeta distance patterns in the fragment neighborhood rather than a richer template-like representation.",
            "The visible implementation examples keep the retrieved values as compact local geometric summaries rather than a richer template-like representation.",
        ),
        (
            "The visible implementation examples emphasize discretized C$\\beta$-C$\\beta$ distance patterns in the fragment neighborhood rather than a richer template-like representation.",
            "The visible implementation examples keep the retrieved values as compact local geometric summaries rather than a richer template-like representation.",
        ),
    )
    for source, target in replacements:
        text = text.replace(source, target)
    text = re.sub(
        r"The retrieved values store local geometric prototypes rather than full atomic coordinates:\s*"
        r"the reported design references discretized C\$\\beta\$-C\$\\beta\$ distance buckets, "
        r"relative backbone-direction buckets, and optional three-state secondary-structure labels "
        r"over the fragment and its local neighborhood\.",
        (
            "The retrieved values store compact local geometric summaries rather than full atomic "
            "coordinates or richer template-like structural records."
        ),
        text,
        flags=re.IGNORECASE,
    )
    return text


def _sanitize_related_work_citation_fit(
    related_work_text: str,
    *,
    citation_candidates: dict[str, Any] | None,
) -> str:
    text = str(related_work_text or "")
    source_sentence = (
        "The closest background for this study is the recent wave of high-performing "
        "protein structure predictors that raised expectations for what a strong backbone "
        "can do once sequence and structural constraints are modeled jointly "
        "\\citep{baek2021accurate5cc72c,rosignoli2024anf04c12,thangamalai2025revolutionizing0f4970}."
    )
    replacement_sentence = (
        "Recent protein-structure literature includes both direct predictor papers and broader "
        "post-AlphaFold analyses \\citep{baek2021accurate5cc72c,rosignoli2024anf04c12,"
        "thangamalai2025revolutionizing0f4970}. We use the direct method papers as "
        "architectural anchors and treat the outlook/review articles as field context rather "
        "than as standalone predictor exemplars."
    )
    if source_sentence in text:
        return text.replace(source_sentence, replacement_sentence)
    return re.sub(
        r"The closest background for this study is the recent wave of high-performing protein structure predictors "
        r"that raised expectations for what a strong backbone can do once sequence and structural constraints are "
        r"modeled jointly\s*\\citep\{[^}]*baek2021accurate5cc72c[^}]*rosignoli2024anf04c12[^}]*"
        r"thangamalai2025revolutionizing0f4970[^}]*\}\.",
        lambda _match: replacement_sentence,
        text,
        flags=re.IGNORECASE,
    )


def _paired_metric_sort_key(row: dict[str, Any]) -> tuple[int, str]:
    evidence_id = str(row.get("evidence_id", "") or "").strip()
    match = re.search(r"(\d+)$", evidence_id)
    if match:
        return (int(match.group(1)), evidence_id)
    return (9999, evidence_id)


def _fallback_table_label_from_evidence(row: dict[str, Any]) -> str:
    cohort = str(row.get("cohort", "") or "").strip()
    if ":" in cohort:
        cohort = cohort.split(":", 1)[0].strip()
    variant = str(row.get("variant", "") or "").strip().lower()
    variant_label = MODEL_VARIANT_LABELS.get(variant, "")
    if cohort and variant_label:
        return f"{cohort} ({variant_label.lower()})"
    return cohort or str(row.get("subset", "") or "").strip()


def _paired_variant_metric_rows(
    *,
    paper_figure_data: dict[str, Any] | None,
    evidence_lookup: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    payload = paper_figure_data if isinstance(paper_figure_data, dict) else {}
    figure_rows = payload.get("variant_metric_rows", [])
    if isinstance(figure_rows, list):
        paired_rows = [
            dict(row)
            for row in figure_rows
            if isinstance(row, dict)
            and str(row.get("evidence_id", "") or "").strip().startswith("paired_metric_")
            and row.get("baseline_value") is not None
            and row.get("model_value") is not None
        ]
        if paired_rows:
            preferred_rows = [
                row
                for row in paired_rows
                if str(row.get("baseline_variant", "") or "").strip().lower()
                == "esmfold_backbone_only"
                and str(row.get("model_variant", "") or "").strip().lower()
                == "single_scale_reference"
            ]
            return sorted(
                preferred_rows or paired_rows,
                key=_paired_metric_sort_key,
            )[:4]

    fallback_rows: list[dict[str, Any]] = []
    for evidence_id, row in evidence_lookup.items():
        if not str(evidence_id or "").startswith("paired_metric_") or not isinstance(row, dict):
            continue
        fallback_rows.append(
            {
                "evidence_id": evidence_id,
                "table_label": _fallback_table_label_from_evidence(row),
                "metric_name": str(row.get("metric_name", "") or "").strip(),
                "baseline_value": row.get("baseline_value"),
                "model_value": row.get("model_value"),
                "delta": row.get("delta"),
                "baseline_variant": str(row.get("baseline", "") or "").strip(),
                "model_variant": str(row.get("variant", "") or "").strip(),
                "component": str(row.get("component", "") or "").strip(),
                "subset": str(row.get("subset", "") or "").strip(),
            }
        )
    preferred_rows = [
        row
        for row in fallback_rows
        if str(row.get("baseline_variant", "") or "").strip().lower()
        == "esmfold_backbone_only"
        and str(row.get("model_variant", "") or "").strip().lower()
        == "single_scale_reference"
    ]
    return sorted(preferred_rows or fallback_rows, key=_paired_metric_sort_key)[:4]


def _variant_display_label(
    raw_value: Any,
    *,
    component: Any = "",
    role: str,
) -> str:
    normalized = str(raw_value or "").strip().lower()
    component_key = str(component or "").strip().lower()
    if role == "baseline":
        return BACKBONE_BASELINE_LABELS.get(normalized, str(raw_value or "").strip() or "Comparator")
    return (
        MODEL_VARIANT_LABELS.get(normalized)
        or COMPONENT_VARIANT_LABELS.get(component_key)
        or str(raw_value or "").strip()
        or "Variant"
    )


def _metric_display_label(metric_name: Any) -> str:
    normalized = str(metric_name or "").strip().lower()
    return METRIC_DISPLAY_LABELS.get(normalized, str(metric_name or "").strip() or "Metric")


def _format_metric_value(value: Any) -> str:
    try:
        return f"{float(value):.4f}"
    except (TypeError, ValueError):
        return str(value or "").strip()


def _format_delta_value(value: Any) -> str:
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return str(value or "").strip()
    return f"{numeric:+.4f}"


def _paired_comparator_summary_paragraph(paired_rows: list[dict[str, Any]]) -> str:
    if not paired_rows:
        return ""

    pair_bias_rows = [
        row
        for row in paired_rows
        if _variant_display_label(
            row.get("model_variant", ""),
            component=row.get("component", ""),
            role="model",
        )
        == "Pair-bias branch"
    ]
    multiscale_rows = [
        row
        for row in paired_rows
        if _variant_display_label(
            row.get("model_variant", ""),
            component=row.get("component", ""),
            role="model",
        )
        == "Multiscale window bank"
    ]

    segments: list[str] = []
    ordered_pair_bias_rows = sorted(pair_bias_rows, key=_paired_metric_sort_key)
    for index, row in enumerate(ordered_pair_bias_rows):
        panel = str(row.get("table_label", "") or row.get("subset", "") or "paired panel").strip()
        baseline_label = _variant_display_label(
            row.get("baseline_variant", ""),
            component="",
            role="baseline",
        )
        model_label = _variant_display_label(
            row.get("model_variant", ""),
            component=row.get("component", ""),
            role="model",
        )
        phrase = (
            f"the {model_label.lower()} is {('lower' if float(row.get('delta', 0.0) or 0.0) < 0 else 'higher')} "
            f"than the {baseline_label.lower()} on {panel} "
            f"({ _format_metric_value(row.get('model_value')) } vs. { _format_metric_value(row.get('baseline_value')) }; "
            f"delta { _format_delta_value(row.get('delta')) })"
        )
        if index == 0:
            segments.append(phrase)
        else:
            segments.append(f"{phrase}")

    parts: list[str] = []
    if segments:
        if len(segments) == 1:
            pair_bias_sentence = f"Across the paired backbone comparisons, {segments[0]}."
        else:
            pair_bias_sentence = (
                "Across the paired backbone comparisons, "
                + ", ".join(segments[:-1])
                + f", and {segments[-1]}."
            )
        parts.append(pair_bias_sentence)

    if multiscale_rows:
        row = sorted(multiscale_rows, key=_paired_metric_sort_key)[0]
        parts.append(
            "A separate retrieval-side comparison between the "
            f"{_variant_display_label(row.get('model_variant', ''), component=row.get('component', ''), role='model').lower()} "
            f"and the {_variant_display_label(row.get('baseline_variant', ''), role='baseline').lower()} on "
            f"{str(row.get('table_label', '') or row.get('subset', '') or 'the scoped panel').strip()} "
            f"is likewise small ({_format_metric_value(row.get('model_value'))} vs. "
            f"{_format_metric_value(row.get('baseline_value'))}; delta {_format_delta_value(row.get('delta'))})."
        )

    parts.append(
        "These named paired comparators make clear why the evidence is mixed rather than uniformly favorable."
    )
    return " ".join(part.strip() for part in parts if part.strip())


def _paired_result_table_block(paired_rows: list[dict[str, Any]]) -> str:
    if not paired_rows:
        return ""
    lines = [
        "**Table 1.** Scoped paired-comparison summary used in the main-text interpretation (`main_result_table`).",
        "",
        "| Panel | Metric | Comparator | Baseline | Variant | Model | Delta |",
        "| --- | --- | --- | ---: | --- | ---: | ---: |",
    ]
    for row in sorted(paired_rows, key=_paired_metric_sort_key):
        panel = str(row.get("table_label", "") or row.get("subset", "") or "paired panel").strip()
        metric_label = _metric_display_label(row.get("metric_name", ""))
        baseline_label = _variant_display_label(
            row.get("baseline_variant", ""),
            role="baseline",
        )
        model_label = _variant_display_label(
            row.get("model_variant", ""),
            component=row.get("component", ""),
            role="model",
        )
        lines.append(
            "| "
            + " | ".join(
                [
                    panel,
                    metric_label,
                    baseline_label,
                    _format_metric_value(row.get("baseline_value")),
                    model_label,
                    _format_metric_value(row.get("model_value")),
                    _format_delta_value(row.get("delta")),
                ]
            )
            + " |"
        )
    return "\n".join(lines)


def _replace_experiments_main_result_paragraph(
    experiments_text: str,
    *,
    paired_rows: list[dict[str, Any]],
) -> str:
    replacement = _paired_comparator_summary_paragraph(paired_rows)
    if not replacement:
        return str(experiments_text or "")
    paragraphs = [
        paragraph.strip()
        for paragraph in re.split(r"\n\s*\n", str(experiments_text or "").strip())
        if paragraph.strip()
    ]
    if not paragraphs:
        return replacement

    comparator_indices = [
        idx
        for idx, paragraph in enumerate(paragraphs)
        if any(marker in paragraph for marker in EXPERIMENT_PAIRED_COMPARATOR_MARKERS)
    ]
    stale_target_indices = [
        idx
        for idx, paragraph in enumerate(paragraphs)
        if "available paired tm-score means" in paragraph.lower()
        or "paired retrieval-side mean" in paragraph.lower()
        or "paired comparison reports four summaries" in paragraph.lower()
        or "with values 0.4511, 0.5619, 0.6727, and 0.4522" in paragraph.lower()
    ]
    if comparator_indices:
        paragraphs[comparator_indices[0]] = replacement
        removal_indices = sorted(
            {
                *comparator_indices[1:],
                *[
                    idx
                    for idx in stale_target_indices
                    if idx != comparator_indices[0]
                ],
            },
            reverse=True,
        )
        for idx in removal_indices:
            paragraphs.pop(idx)
        return "\n\n".join(paragraphs).strip()

    if stale_target_indices:
        paragraphs[stale_target_indices[0]] = replacement
        for idx in reversed(stale_target_indices[1:]):
            paragraphs.pop(idx)
        return "\n\n".join(paragraphs).strip()

    anchor_index = next(
        (
            idx
            for idx, paragraph in enumerate(paragraphs)
            if "paired summaries that serve as the main evidence" in paragraph.lower()
        ),
        -1,
    )
    if anchor_index >= 0:
        paragraphs.insert(anchor_index + 1, replacement)
    else:
        paragraphs.insert(0, replacement)
    return "\n\n".join(paragraphs).strip()


def _replace_experiments_main_result_table(
    experiments_text: str,
    *,
    paired_rows: list[dict[str, Any]],
) -> str:
    table_block = _paired_result_table_block(paired_rows)
    if not table_block:
        return str(experiments_text or "")
    paragraphs = [
        paragraph.strip()
        for paragraph in re.split(r"\n\s*\n", str(experiments_text or "").strip())
        if paragraph.strip()
    ]
    filtered: list[str] = []
    skip_table_block = False
    for paragraph in paragraphs:
        if paragraph.startswith("**Table 1.**"):
            skip_table_block = True
            continue
        if skip_table_block and paragraph.lstrip().startswith("|"):
            skip_table_block = False
            continue
        skip_table_block = False
        filtered.append(paragraph)
    filtered.append(table_block)
    return "\n\n".join(filtered).strip()


def _sanitize_experiments_route_meta_leakage(experiments_text: str) -> str:
    text = str(experiments_text or "")
    replacements = (
        (
            "The full experimental program in the package spans initial validation, real-dataset execution, tuning, exploratory comparison, and component ablation. For the main paper, however, the frozen plan intentionally strips that history down to the strongest paper-grade evidence: a paired comparison between the simpler backbone baseline and the retrieval-conditioned variant on a fixed primary panel, together with a combined summary and a local CASP14 mini-panel.",
            "The broader study spans initial validation, real-dataset execution, tuning, exploratory comparison, and component ablation. The main paper focuses on the strongest evidence for the central question: a paired comparison between the simpler backbone baseline and the retrieval-conditioned variant on a fixed primary panel, together with a combined summary and a local CASP14 mini-panel.",
        ),
        (
            "Under the paper plan's downgrade rule, a method cannot be presented as an overall improvement unless the advantage is consistent across the primary panel, the combined summary, and the CASP14 check.",
            "Under a robustness criterion, the method cannot be presented as an overall improvement unless the advantage is consistent across the primary panel, the combined summary, and the CASP14 check.",
        ),
        (
            "A useful aspect of the package is that it prevents an overly simple interpretation of the negative result.",
            "The observed pattern also prevents an overly simple interpretation of the negative result.",
        ),
        (
            "The same conservatism applies to ablations. The visible bundle explicitly blocks the current ablation headline from the main storyline because the linked ablation evidence does not contain the cited 4.4803 value and does not establish a clean component win. We therefore keep ablation detail out of the core narrative. This is not a loss for the main paper. Given the exact page budget and the mixed primary result, the manuscript is stronger when it centers on the paired evaluation that directly bears on the main claim, while reserving component-by-component diagnostics and provenance detail for appendix review.",
            "The same conservatism applies to ablations. The current ablation evidence does not establish a clean component win or justify a main-text ablation headline, so ablation detail stays out of the core narrative. That omission strengthens the paper rather than weakening it. Given the mixed primary result, the manuscript is stronger when it centers on the paired evaluation that directly bears on the main claim, while reserving component-by-component diagnostics for appendix review.",
        ),
    )
    for source, target in replacements:
        text = text.replace(source, target)
    return text


def _remove_route_meta_language(text: str) -> str:
    rewritten = str(text or "")
    rewritten = rewritten.replace(
        "The strongest evidence in the bundle shows",
        "The strongest evidence shows",
    )
    return rewritten


def _paper_plan_required_figures_for_section(
    paper_plan: dict[str, Any] | None,
    *,
    section_id: str,
) -> list[str]:
    plan = paper_plan if isinstance(paper_plan, dict) else {}
    figure_rows = (
        plan.get("figure_requirements", [])
        if isinstance(plan.get("figure_requirements", []), list)
        else []
    )
    required: list[str] = []
    for row in figure_rows:
        if not isinstance(row, dict):
            continue
        if _normalize_section_id(row.get("section_id", "")) != section_id:
            continue
        for figure_id in _normalize_string_list(row.get("required_figure_ids", [])):
            if figure_id not in required:
                required.append(figure_id)
    return required


def _section_task_figures_for_section(
    section_tasks: list[dict[str, Any]],
    *,
    section_id: str,
) -> list[str]:
    required: list[str] = []
    for task in section_tasks:
        if not isinstance(task, dict):
            continue
        if _normalize_section_id(task.get("section_id", "")) != section_id:
            continue
        for figure_id in _normalize_string_list(task.get("figure_ids", [])):
            if figure_id not in required:
                required.append(figure_id)
    return required


def _experiments_anchor_present(experiments_text: str) -> bool:
    text = str(experiments_text or "")
    has_delta_figure = bool(
        re.search(r"\\(?:Cref|cref|ref)\{fig:tm-delta\}", text)
    )
    has_result_table = bool(
        re.search(r"\\(?:Cref|cref|ref)\{tab:main-results\}", text)
    )
    return bool(has_delta_figure and has_result_table)


def _ensure_experiments_figure_text_anchor(
    experiments_text: str,
    *,
    section_tasks: list[dict[str, Any]],
    paper_plan: dict[str, Any] | None,
) -> str:
    required_figure_ids = set(
        _paper_plan_required_figures_for_section(
            paper_plan,
            section_id="experiments",
        )
        + _section_task_figures_for_section(
            section_tasks,
            section_id="experiments",
        )
    )
    if not EXPERIMENT_FIGURE_ANCHOR_TARGETS.issubset(required_figure_ids):
        return str(experiments_text or "")
    if _experiments_anchor_present(experiments_text):
        return str(experiments_text or "")

    paragraphs = [
        paragraph.strip()
        for paragraph in re.split(r"\n\s*\n", str(experiments_text or "").strip())
        if paragraph.strip()
    ]
    if not paragraphs:
        return EXPERIMENT_FIGURE_ANCHOR_TEXT
    return "\n\n".join([paragraphs[0], EXPERIMENT_FIGURE_ANCHOR_TEXT, *paragraphs[1:]]).strip()


def _apply_writer_materialization_hygiene(
    canonical_paper_markdown: str,
    *,
    section_tasks: list[dict[str, Any]],
    paper_plan: dict[str, Any] | None,
    evidence_lookup: dict[str, dict[str, Any]],
    citation_candidates: dict[str, Any] | None,
    paper_figure_data: dict[str, Any] | None,
) -> str:
    sanitized_markdown = _sanitize_writer_markdown_text(canonical_paper_markdown)
    normalized = normalize_markdown_to_six_sections(sanitized_markdown)
    sections = (
        normalized.get("sections", {})
        if isinstance(normalized.get("sections", {}), dict)
        else {}
    )
    for section_id in tuple(sections.keys()):
        section_text = _downgrade_uncited_backbone_language(
            str(sections.get(section_id, "") or ""),
            citation_candidates=citation_candidates,
        )
        sections[section_id] = _remove_route_meta_language(section_text)
    related_work_text = str(sections.get("related_work", "") or "").strip()
    related_work_text = _sanitize_related_work_citation_fit(
        related_work_text,
        citation_candidates=citation_candidates,
    )
    methodology_text = str(sections.get("methodology", "") or "").strip()
    methodology_text = _soften_methodology_attribution(methodology_text)
    methodology_text = _sanitize_methodology_scope(methodology_text)
    experiments_text = str(sections.get("experiments", "") or "").strip()
    experiments_text = _remove_blocked_multiscale_casp14_claims(
        experiments_text,
        paper_plan=paper_plan,
    )
    paired_rows = _paired_variant_metric_rows(
        paper_figure_data=paper_figure_data,
        evidence_lookup=evidence_lookup,
    )
    experiments_text = _replace_experiments_main_result_paragraph(
        experiments_text,
        paired_rows=paired_rows,
    )
    experiments_text = _replace_experiments_main_result_table(
        experiments_text,
        paired_rows=paired_rows,
    )
    experiments_text = _sanitize_experiments_route_meta_leakage(experiments_text)
    experiments_text = _ensure_experiments_figure_text_anchor(
        experiments_text,
        section_tasks=section_tasks,
        paper_plan=paper_plan,
    )
    sections["related_work"] = related_work_text or DEFAULT_SECTION_TEXT["related_work"]
    sections["methodology"] = methodology_text or DEFAULT_SECTION_TEXT["methodology"]
    sections["experiments"] = experiments_text or DEFAULT_SECTION_TEXT["experiments"]
    normalized["sections"] = sections
    return render_normalized_markdown(normalized)


def _clean_sentence_block(text: str) -> str:
    parts: list[str] = []
    for raw_line in str(text or "").splitlines():
        cleaned = raw_line.strip()
        if not cleaned:
            continue
        if cleaned.startswith("#"):
            cleaned = cleaned.lstrip("#").strip()
        if cleaned:
            parts.append(cleaned)
    return " ".join(parts).strip()


def _split_sentences(text: str) -> list[str]:
    sentences: list[str] = []
    for block in re.split(r"\n\s*\n", str(text or "").strip()):
        cleaned_block = _clean_sentence_block(block)
        if not cleaned_block:
            continue
        parts = [
            item.strip()
            for item in SENTENCE_SPLIT_RE.split(cleaned_block)
            if item.strip()
        ]
        sentences.extend(parts or [cleaned_block])
    return sentences


def _is_empirical_sentence(
    *,
    section_id: str,
    sentence_text: str,
    has_section_evidence: bool,
) -> bool:
    lowered = str(sentence_text or "").lower()
    if NUMERIC_TOKEN_RE.search(sentence_text):
        return True
    if any(keyword in lowered for keyword in EMPIRICAL_KEYWORDS):
        return True
    if section_id == "experiments" and has_section_evidence:
        return True
    return False


def _build_sentence_manifest(
    *,
    canonical_paper_markdown: str,
    sentence_manifest_path: Path,
    section_tasks: list[dict[str, Any]],
) -> tuple[dict[str, Any], dict[str, list[str]], dict[str, str]]:
    normalized = normalize_markdown_to_six_sections(canonical_paper_markdown)
    sections = (
        normalized.get("sections", {})
        if isinstance(normalized.get("sections", {}), dict)
        else {}
    )
    markdown_hash = _sha256_text(canonical_paper_markdown)
    task_lookup = {
        entry["section_id"]: entry
        for entry in section_tasks
        if isinstance(entry, dict) and str(entry.get("section_id", "") or "").strip()
    }
    section_sentence_ids: dict[str, list[str]] = {}
    section_content_hashes: dict[str, str] = {}
    sentences: list[dict[str, Any]] = []
    section_entries: list[dict[str, Any]] = []

    for section_id in SIX_SECTION_ORDER:
        section_text = str(sections.get(section_id, "") or "").strip()
        section_content_hash = _sha256_text(section_text)
        section_content_hashes[section_id] = section_content_hash
        has_section_evidence = bool(
            task_lookup.get(section_id, {}).get("evidence_ids", [])
            if isinstance(task_lookup.get(section_id, {}), dict)
            else []
        )
        section_sentence_ids[section_id] = []
        for sentence_index, sentence_text in enumerate(
            _split_sentences(section_text),
            start=1,
        ):
            sentence_id = f"{section_id}_sentence_{sentence_index}"
            role = (
                "empirical"
                if _is_empirical_sentence(
                    section_id=section_id,
                    sentence_text=sentence_text,
                    has_section_evidence=has_section_evidence,
                )
                else "narrative"
            )
            section_sentence_ids[section_id].append(sentence_id)
            sentences.append(
                {
                    "sentence_id": sentence_id,
                    "section_id": section_id,
                    "section_title": SECTION_TITLES[section_id],
                    "section_sentence_index": sentence_index,
                    "text": sentence_text,
                    "role": role,
                }
            )
        section_entries.append(
            {
                "section_id": section_id,
                "section_title": SECTION_TITLES[section_id],
                "section_text_hash": section_content_hash,
                "sentence_ids": list(section_sentence_ids[section_id]),
                "sentence_count": len(section_sentence_ids[section_id]),
            }
        )

    manifest = {
        "schema_version": SENTENCE_MANIFEST_SCHEMA_VERSION,
        "paper_output_path": str((sentence_manifest_path.parent.parent.parent / "paper_codex.md").resolve()),
        "markdown_source_hash": markdown_hash,
        "section_order": list(SIX_SECTION_ORDER),
        "sentence_count": len(sentences),
        "sections": section_entries,
        "sentences": sentences,
    }
    return manifest, section_sentence_ids, section_content_hashes


def _build_section_support_maps(
    *,
    section_tasks: list[dict[str, Any]],
    sentence_manifest: dict[str, Any],
    section_sentence_ids: dict[str, list[str]],
    section_content_hashes: dict[str, str],
    canonical_paper_markdown: str,
    claim_lookup: dict[str, dict[str, Any]],
    evidence_lookup: dict[str, dict[str, Any]],
    citation_lookup: dict[str, dict[str, Any]],
    figure_lookup: dict[str, dict[str, Any]],
    section_support_maps_dir: Path,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    sentence_manifest_hash = _sha256_text(
        json.dumps(sentence_manifest, ensure_ascii=False, sort_keys=True)
    )
    sentence_entries = (
        sentence_manifest.get("sentences", [])
        if isinstance(sentence_manifest.get("sentences", []), list)
        else []
    )
    sentence_lookup = {
        str(entry.get("sentence_id", "") or "").strip(): entry
        for entry in sentence_entries
        if isinstance(entry, dict) and str(entry.get("sentence_id", "") or "").strip()
    }
    markdown_hash = _sha256_text(canonical_paper_markdown)
    maps: dict[str, dict[str, Any]] = {}
    manifest_rows: list[dict[str, Any]] = []

    for task in section_tasks:
        if not isinstance(task, dict):
            continue
        section_id = str(task.get("section_id", "") or "").strip()
        if section_id not in SIX_SECTION_ORDER:
            continue
        sentence_ids = list(section_sentence_ids.get(section_id, []))
        empirical_sentence_ids = [
            sentence_id
            for sentence_id in sentence_ids
            if str(
                sentence_lookup.get(sentence_id, {}).get("role", "") or ""
            ).strip()
            == "empirical"
        ]
        section_text_hash = str(section_content_hashes.get(section_id, "") or "").strip()
        is_placeholder = (
            len(sentence_ids) == 1
            and sentence_lookup.get(sentence_ids[0], {}).get("text", "").strip()
            == DEFAULT_SECTION_TEXT[section_id]
        )
        support_sentence_ids = (
            []
            if is_placeholder
            else list(empirical_sentence_ids or sentence_ids[:1])
        )
        open_issues: list[dict[str, Any]] = []
        if is_placeholder:
            open_issues.append(
                {
                    "issue_id": f"{section_id}_missing_content",
                    "severity": "major",
                    "category": "missing_section_content",
                    "detail": f"{SECTION_TITLES[section_id]} still contains placeholder text.",
                }
            )
        if task.get("evidence_ids") and not support_sentence_ids:
            open_issues.append(
                {
                    "issue_id": f"{section_id}_missing_support_anchor",
                    "severity": "major",
                    "category": "unsupported_claim",
                    "detail": "Evidence was assigned to the section task, but no concrete sentence anchor was found.",
                }
            )
        covered_sentence_ids_by_evidence = {
            evidence_id: list(support_sentence_ids)
            for evidence_id in _normalize_string_list(task.get("evidence_ids", []))
        }
        unknown_ids = {
            "claims": [
                claim_id
                for claim_id in _normalize_string_list(task.get("claim_ids", []))
                if claim_id not in claim_lookup
            ],
            "evidence": [
                evidence_id
                for evidence_id in _normalize_string_list(task.get("evidence_ids", []))
                if evidence_id not in evidence_lookup
            ],
            "citation_intents": [
                intent_id
                for intent_id in _normalize_string_list(task.get("citation_intent_ids", []))
                if intent_id not in citation_lookup
            ],
            "figures": [
                figure_id
                for figure_id in _normalize_string_list(task.get("figure_ids", []))
                if figure_id not in figure_lookup
            ],
        }
        payload = {
            "schema_version": SECTION_SUPPORT_MAP_SCHEMA_VERSION,
            "section_id": section_id,
            "section_title": SECTION_TITLES[section_id],
            "markdown_source_hash": markdown_hash,
            "section_text_hash": section_text_hash,
            "sentence_manifest_hash": sentence_manifest_hash,
            "sentence_ids": sentence_ids,
            "claims_used": _normalize_string_list(task.get("claim_ids", [])),
            "evidence_used": _normalize_string_list(task.get("evidence_ids", [])),
            "empirical_sentences": empirical_sentence_ids,
            "figure_references": _normalize_string_list(task.get("figure_ids", [])),
            "citation_references": _normalize_string_list(task.get("citation_intent_ids", [])),
            "covered_sentence_ids_by_evidence": covered_sentence_ids_by_evidence,
            "open_issues": open_issues,
            "unknown_ids": unknown_ids,
        }
        target_path = section_support_maps_dir / f"{section_id}.json"
        maps[section_id] = {
            "path": str(target_path),
            "payload": payload,
        }
        manifest_rows.append(
            {
                "section_id": section_id,
                "path": str(target_path),
                "sentence_count": len(sentence_ids),
                "empirical_sentence_count": len(empirical_sentence_ids),
                "claim_count": len(payload["claims_used"]),
                "evidence_count": len(payload["evidence_used"]),
                "unknown_id_count": sum(len(values) for values in unknown_ids.values()),
            }
        )

    manifest = {
        "schema_version": SECTION_SUPPORT_MAPS_MANIFEST_SCHEMA_VERSION,
        "markdown_source_hash": markdown_hash,
        "sentence_manifest_hash": sentence_manifest_hash,
        "section_count": len(manifest_rows),
        "section_order": list(SIX_SECTION_ORDER),
        "sections": manifest_rows,
    }
    return manifest, maps


def _build_evidence_priority_map(
    *,
    evidence_priority_seed: dict[str, Any],
    section_tasks: list[dict[str, Any]],
    section_support_maps: dict[str, dict[str, Any]],
    sentence_manifest: dict[str, Any],
) -> dict[str, Any]:
    seed_lookup = _seed_evidence_lookup(evidence_priority_seed)
    sentence_manifest_hash = _sha256_text(
        json.dumps(sentence_manifest, ensure_ascii=False, sort_keys=True)
    )
    planned_sections_by_evidence: dict[str, list[str]] = {}
    covered_by_sentence_ids: dict[str, list[str]] = {}
    for task in section_tasks:
        if not isinstance(task, dict):
            continue
        section_id = str(task.get("section_id", "") or "").strip()
        if section_id not in SIX_SECTION_ORDER:
            continue
        support_payload = (
            section_support_maps.get(section_id, {}).get("payload", {})
            if isinstance(section_support_maps.get(section_id, {}), dict)
            else {}
        )
        covered_mapping = (
            support_payload.get("covered_sentence_ids_by_evidence", {})
            if isinstance(support_payload.get("covered_sentence_ids_by_evidence", {}), dict)
            else {}
        )
        for evidence_id in _normalize_string_list(task.get("evidence_ids", [])):
            planned_sections_by_evidence.setdefault(evidence_id, [])
            if section_id not in planned_sections_by_evidence[evidence_id]:
                planned_sections_by_evidence[evidence_id].append(section_id)
            sentence_ids = _normalize_string_list(covered_mapping.get(evidence_id, []))
            if sentence_ids:
                covered_by_sentence_ids.setdefault(evidence_id, [])
                for sentence_id in sentence_ids:
                    if sentence_id not in covered_by_sentence_ids[evidence_id]:
                        covered_by_sentence_ids[evidence_id].append(sentence_id)

    entries: list[dict[str, Any]] = []
    all_evidence_ids = list(
        dict.fromkeys(
            [*seed_lookup.keys(), *planned_sections_by_evidence.keys()]
        )
    )
    for evidence_id in all_evidence_ids:
        seed_entry = seed_lookup.get(evidence_id, {})
        bucket = str(seed_entry.get("priority_bucket", "") or "").strip()
        covered_sentence_ids = covered_by_sentence_ids.get(evidence_id, [])
        planned_sections = planned_sections_by_evidence.get(evidence_id, [])
        if bucket == "do_not_use_as_support":
            coverage_status = "blocked"
        elif covered_sentence_ids:
            coverage_status = "covered"
        elif planned_sections:
            coverage_status = "planned"
        else:
            coverage_status = "not_planned"
        entries.append(
            {
                "evidence_id": evidence_id,
                "priority_bucket": bucket or "unseeded",
                "claim_ids": _normalize_string_list(seed_entry.get("claim_ids", [])),
                "recommended_usage": str(seed_entry.get("recommended_usage", "") or "").strip(),
                "source_section": str(seed_entry.get("source_section", "") or "").strip(),
                "seed_reason": str(seed_entry.get("reason", "") or "").strip(),
                "planned_section_ids": planned_sections,
                "coverage_status": coverage_status,
                "covered_by_sentence_ids": covered_sentence_ids,
            }
        )
    return {
        "schema_version": EVIDENCE_PRIORITY_MAP_SCHEMA_VERSION,
        "sentence_manifest_hash": sentence_manifest_hash,
        "entry_count": len(entries),
        "entries": entries,
    }


def _materialize_writer_outputs(
    *,
    project_dir: Path,
    route_inputs: dict[str, Any],
    parsed_output: dict[str, Any],
) -> dict[str, Any]:
    claim_graph = _read_json(project_dir / "claim_graph.json")
    evidence_ledger = _read_json(project_dir / "evidence_ledger.json")
    evidence_priority_seed = _read_json(project_dir / "evidence_priority_seed.json")
    citation_intent_seed = _read_json(project_dir / "citation_intent_seed.json")
    citation_candidates = _read_json(project_dir / "citation_candidates.json")
    figure_cards_manifest = _read_json(project_dir / "figure_cards" / "manifest.json")
    paper_figure_data = _read_json(project_dir / "paper_figure_data.json")
    writeup_manifest = _read_json(project_dir / "writeup_inputs" / "manifest.json")
    claim_lookup = _claim_lookup(claim_graph)
    evidence_lookup = _evidence_lookup(evidence_ledger, evidence_priority_seed)
    citation_lookup = _citation_intent_lookup(citation_intent_seed)
    figure_lookup = _approved_figure_card_lookup(
        figure_cards_manifest,
        writeup_manifest,
    )

    paper_output_path = Path(
        str(
            route_inputs.get("paper_output_path", "")
            or route_inputs.get("enhanced_paper_output_path", "")
            or ""
        )
    ).resolve()
    notes_output_path = Path(
        str(
            route_inputs.get("writer_notes_output_path", "")
            or route_inputs.get("improvement_notes_output_path", "")
            or ""
        )
    ).resolve()
    claim_policy_output_path = Path(
        str(route_inputs.get("claim_policy_output_path", "") or "")
    ).resolve()
    section_tasks_output_path = Path(
        str(route_inputs.get("section_tasks_output_path", "") or "")
    ).resolve()
    evidence_priority_map_output_path = Path(
        str(route_inputs.get("evidence_priority_map_output_path", "") or "")
    ).resolve()
    sentence_manifest_output_path = Path(
        str(route_inputs.get("sentence_manifest_output_path", "") or "")
    ).resolve()
    section_support_manifest_output_path = Path(
        str(route_inputs.get("section_support_manifest_output_path", "") or "")
    ).resolve()
    section_support_maps_dir = Path(
        str(route_inputs.get("section_support_maps_dir", "") or "")
    ).resolve()
    revision_response_output_path = Path(
        str(route_inputs.get("revision_response_output_path", "") or "")
    ).resolve()

    paper_markdown = str(parsed_output.get("paper_markdown", "") or "").strip()
    normalized_paper = normalize_markdown_to_six_sections(paper_markdown)
    canonical_paper_markdown = render_normalized_markdown(normalized_paper)
    improvement_notes_markdown = str(
        parsed_output.get("improvement_notes_markdown", "") or ""
    ).strip()
    revision_response_payload = (
        parsed_output.get("revision_response", {})
        if isinstance(parsed_output.get("revision_response", {}), dict)
        else {}
    )
    if improvement_notes_markdown:
        improvement_notes_markdown += "\n"

    claim_policy_entries, unknown_claim_ids, unknown_claim_policy_evidence_ids = (
        _normalize_claim_policy_entries(
            parsed_output.get("claim_policy", []),
            claim_lookup,
            evidence_lookup,
        )
    )
    section_tasks, section_task_unknown_ids = _normalize_section_task_entries(
        parsed_output.get("section_tasks", []),
        claim_policy_entries,
        claim_lookup,
        evidence_lookup,
        citation_lookup,
        figure_lookup,
    )
    paper_plan = _read_current_paper_plan(project_dir)
    claim_policy_entries, section_tasks = _filter_main_text_evidence_against_plan(
        claim_policy_entries=claim_policy_entries,
        section_tasks=section_tasks,
        paper_plan=paper_plan,
    )
    canonical_paper_markdown = _apply_writer_materialization_hygiene(
        canonical_paper_markdown,
        section_tasks=section_tasks,
        paper_plan=paper_plan,
        evidence_lookup=evidence_lookup,
        citation_candidates=citation_candidates,
        paper_figure_data=paper_figure_data,
    )

    sentence_manifest, section_sentence_ids, section_content_hashes = _build_sentence_manifest(
        canonical_paper_markdown=canonical_paper_markdown,
        sentence_manifest_path=sentence_manifest_output_path,
        section_tasks=section_tasks,
    )
    section_support_manifest, section_support_maps = _build_section_support_maps(
        section_tasks=section_tasks,
        sentence_manifest=sentence_manifest,
        section_sentence_ids=section_sentence_ids,
        section_content_hashes=section_content_hashes,
        canonical_paper_markdown=canonical_paper_markdown,
        claim_lookup=claim_lookup,
        evidence_lookup=evidence_lookup,
        citation_lookup=citation_lookup,
        figure_lookup=figure_lookup,
        section_support_maps_dir=section_support_maps_dir,
    )
    evidence_priority_map = _build_evidence_priority_map(
        evidence_priority_seed=evidence_priority_seed,
        section_tasks=section_tasks,
        section_support_maps=section_support_maps,
        sentence_manifest=sentence_manifest,
    )

    claim_policy_payload = {
        "schema_version": CLAIM_POLICY_SCHEMA_VERSION,
        "claim_count": len(claim_policy_entries),
        "claims": claim_policy_entries,
    }
    section_tasks_payload = {
        "schema_version": SECTION_TASKS_SCHEMA_VERSION,
        "section_count": len(section_tasks),
        "section_order": list(SIX_SECTION_ORDER),
        "sections": section_tasks,
    }

    paper_output_path.parent.mkdir(parents=True, exist_ok=True)
    notes_output_path.parent.mkdir(parents=True, exist_ok=True)
    claim_policy_output_path.parent.mkdir(parents=True, exist_ok=True)
    section_tasks_output_path.parent.mkdir(parents=True, exist_ok=True)
    evidence_priority_map_output_path.parent.mkdir(parents=True, exist_ok=True)
    sentence_manifest_output_path.parent.mkdir(parents=True, exist_ok=True)
    section_support_maps_dir.mkdir(parents=True, exist_ok=True)
    revision_response_output_path.parent.mkdir(parents=True, exist_ok=True)

    atomic_write_text(paper_output_path, canonical_paper_markdown, encoding="utf-8")
    atomic_write_text(notes_output_path, improvement_notes_markdown, encoding="utf-8")
    atomic_write_json(claim_policy_output_path, claim_policy_payload, ensure_ascii=False, indent=2)
    atomic_write_json(section_tasks_output_path, section_tasks_payload, ensure_ascii=False, indent=2)
    atomic_write_json(
        evidence_priority_map_output_path,
        evidence_priority_map,
        ensure_ascii=False,
        indent=2,
    )
    atomic_write_json(
        sentence_manifest_output_path,
        sentence_manifest,
        ensure_ascii=False,
        indent=2,
    )
    for section_id, section_row in section_support_maps.items():
        target_path = Path(str(section_row.get("path", "") or "")).resolve()
        atomic_write_json(
            target_path,
            section_row.get("payload", {}),
            ensure_ascii=False,
            indent=2,
        )
    atomic_write_json(
        section_support_manifest_output_path,
        section_support_manifest,
        ensure_ascii=False,
        indent=2,
    )
    if revision_response_payload:
        revision_response_payload = {
            "schema_version": REVISION_RESPONSE_SCHEMA_VERSION,
            **revision_response_payload,
        }
        atomic_write_json(
            revision_response_output_path,
            revision_response_payload,
            ensure_ascii=False,
            indent=2,
        )

    normalized_check = normalize_markdown_to_six_sections(
        paper_output_path.read_text(encoding="utf-8")
    )
    rendered_check = render_normalized_markdown(normalized_check)
    sentence_manifest_hash = _sha256_text(
        json.dumps(sentence_manifest, ensure_ascii=False, sort_keys=True)
    )
    unknown_ids = {
        "claim_policy_claims": unknown_claim_ids,
        "claim_policy_evidence": unknown_claim_policy_evidence_ids,
        **section_task_unknown_ids,
    }
    unknown_id_count = sum(len(values) for values in unknown_ids.values())
    section_support_sync = True
    for section_row in (
        section_support_manifest.get("sections", [])
        if isinstance(section_support_manifest.get("sections", []), list)
        else []
    ):
        section_id = str(section_row.get("section_id", "") or "").strip()
        if section_id not in SIX_SECTION_ORDER:
            section_support_sync = False
            continue
        target_path = Path(str(section_row.get("path", "") or "")).resolve()
        payload = _read_json(target_path)
        if (
            str(payload.get("markdown_source_hash", "") or "").strip()
            != _sha256_text(canonical_paper_markdown)
            or str(payload.get("sentence_manifest_hash", "") or "").strip()
            != sentence_manifest_hash
        ):
            section_support_sync = False
            continue
        expected_ids = list(section_sentence_ids.get(section_id, []))
        actual_ids = _normalize_string_list(payload.get("sentence_ids", []))
        if actual_ids != expected_ids:
            section_support_sync = False

    path_mismatch = {
        "paper_output_path_matches": str(parsed_output.get("paper_output_path", "") or "").strip()
        == str(paper_output_path),
        "notes_output_path_matches": str(parsed_output.get("notes_output_path", "") or "").strip()
        == str(notes_output_path),
    }
    return {
        "success": (
            rendered_check == canonical_paper_markdown
            and sentence_manifest.get("section_order", []) == list(SIX_SECTION_ORDER)
            and section_support_sync
            and unknown_id_count == 0
            and paper_output_path.exists()
        ),
        "paper_output_path": str(paper_output_path),
        "notes_output_path": str(notes_output_path),
        "claim_policy_output_path": str(claim_policy_output_path),
        "section_tasks_output_path": str(section_tasks_output_path),
        "evidence_priority_map_output_path": str(evidence_priority_map_output_path),
        "sentence_manifest_output_path": str(sentence_manifest_output_path),
        "section_support_manifest_output_path": str(section_support_manifest_output_path),
        "section_support_maps_dir": str(section_support_maps_dir),
        "revision_response_output_path": str(revision_response_output_path),
        "markdown_source_hash": _sha256_text(canonical_paper_markdown),
        "sentence_manifest_hash": sentence_manifest_hash,
        "six_section_order_ok": sentence_manifest.get("section_order", []) == list(SIX_SECTION_ORDER),
        "sentence_manifest_synchronized": rendered_check == canonical_paper_markdown,
        "section_support_maps_synchronized": section_support_sync,
        "unknown_id_count": unknown_id_count,
        "unknown_ids": unknown_ids,
        "path_mismatch": path_mismatch,
    }


def _writer_output_ready_for_downstream_review(
    *,
    parsed_output: dict[str, Any],
    writer_contract: dict[str, Any],
) -> bool:
    parsed_output_status = str(parsed_output.get("status", "") or "").strip().lower()
    return bool(
        parsed_output_status == "completed"
        and bool(writer_contract.get("success", False))
        and str(parsed_output.get("paper_markdown", "") or "").strip()
    )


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


def _run_planner_step(
    *,
    project_dir: Path,
    planner_bundle: dict[str, Any],
    workspace_root: Path,
    workspace_package_dir: Path,
    workspace_bundle_path: Path,
    workspace_prompt_path: Path,
    workspace_output_schema_path: Path,
    workspace_core_skill_path: Path,
    workspace_planner_skill_path: Path,
    workspace_final_output_path: Path,
    workspace_parsed_output_path: Path,
    workspace_stdout_path: Path,
    workspace_stderr_path: Path,
    workspace_events_output_path: Path,
    workspace_codex_home_dir: Path,
    planner_bundle_path: Path,
    planner_prompt_path: Path,
    final_output_path: Path,
    parsed_output_path: Path,
    stdout_path: Path,
    stderr_path: Path,
    events_output_path: Path,
    execution_backend: str,
    codex_binary: str,
    model: str,
    timeout_seconds: int,
    sandbox: str,
    dry_run: bool,
) -> dict[str, Any]:
    _clear_previous_execution_artifacts(
        final_output_path,
        parsed_output_path,
        stdout_path,
        stderr_path,
        events_output_path,
    )
    if execution_backend == "docker":
        workspace_bundle = rewrite_project_payload_paths_for_host_root(
            planner_bundle,
            source_root=project_dir,
            destination_root=workspace_package_dir,
        )
        bundle_for_execution = rewrite_project_payload_paths_for_container(
            workspace_bundle,
            project_root=workspace_root,
        )
        atomic_write_json(
            workspace_bundle_path,
            bundle_for_execution,
            ensure_ascii=False,
            indent=2,
        )
        atomic_write_json(
            planner_bundle_path,
            planner_bundle,
            ensure_ascii=False,
            indent=2,
        )
        prompt_text = _build_planner_prompt(
            planner_bundle_path=host_path_to_container_path(
                workspace_bundle_path,
                project_root=workspace_root,
            ),
            output_schema_path=host_path_to_container_path(
                workspace_output_schema_path,
                project_root=workspace_root,
            ),
            core_skill_path=host_path_to_container_path(
                workspace_core_skill_path,
                project_root=workspace_root,
            ),
            planner_skill_path=host_path_to_container_path(
                workspace_planner_skill_path,
                project_root=workspace_root,
            ),
        )
    else:
        atomic_write_json(
            workspace_bundle_path,
            rewrite_project_payload_paths_for_host_root(
                planner_bundle,
                source_root=project_dir,
                destination_root=workspace_package_dir,
            ),
            ensure_ascii=False,
            indent=2,
        )
        atomic_write_json(
            planner_bundle_path,
            planner_bundle,
            ensure_ascii=False,
            indent=2,
        )
        prompt_text = _build_planner_prompt(
            planner_bundle_path=workspace_bundle_path,
            output_schema_path=workspace_output_schema_path,
            core_skill_path=workspace_core_skill_path,
            planner_skill_path=workspace_planner_skill_path,
        )
    atomic_write_text(workspace_prompt_path, prompt_text, encoding="utf-8")
    atomic_write_text(planner_prompt_path, prompt_text, encoding="utf-8")

    runner = CodexCliRunner(binary_parts=[str(codex_binary or "codex")])
    docker_execution: dict[str, Any] = {}
    if execution_backend == "docker":
        docker_execution = run_codex_exec_via_docker(
                prompt=prompt_text,
                project_root=workspace_root,
                working_dir=workspace_package_dir,
                output_schema_path=workspace_output_schema_path,
                final_output_path=workspace_final_output_path,
                sandbox=str(sandbox or "workspace-write"),
                model=str(model or "").strip() or None,
                timeout_seconds=max(60, int(timeout_seconds)),
                stdout_path=workspace_stdout_path,
                stderr_path=workspace_stderr_path,
                events_output_path=workspace_events_output_path,
                codex_home_dir=workspace_codex_home_dir,
                mount_plan=_build_writer_docker_mount_plan(workspace_root),
            dry_run=bool(dry_run),
        )
        if bool(dry_run):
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
                    events_output_path=workspace_events_output_path,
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
                sandbox=str(sandbox or "workspace-write"),
                model=str(model or "").strip() or None,
                timeout_seconds=max(60, int(timeout_seconds)),
                events_output_path=workspace_events_output_path,
                stdout_path=workspace_stdout_path,
                stderr_path=workspace_stderr_path,
                parsed_output_path=workspace_parsed_output_path,
                dry_run=bool(dry_run),
        )

    _copy_text_artifact(workspace_stdout_path, stdout_path)
    _copy_text_artifact(workspace_stderr_path, stderr_path)
    _copy_text_artifact(workspace_events_output_path, events_output_path)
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
    planner_contract = {}
    if bool(cli_validation.get("schema_valid", False)) and parsed_output:
        planner_contract = _materialize_planner_outputs(
            project_dir=project_dir,
            planner_bundle=planner_bundle,
            parsed_output=parsed_output,
        )
    return {
        "prompt_text": prompt_text,
        "cli_validation": cli_validation,
        "docker_execution": docker_execution,
        "parsed_output": parsed_output,
        "planner_contract": planner_contract,
        "success": bool(
            cli_validation.get("schema_valid", False)
            and planner_contract.get("success", False)
        ),
        "reason": str(
            cli_validation.get("validation_error", "")
            or cli_validation.get("execution_status", "")
            or "planner_output_missing"
        ).strip(),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project-dir", required=True)
    parser.add_argument("--status-path", required=True)
    parser.add_argument("--codex-binary", default="codex")
    parser.add_argument("--model", default="")
    parser.add_argument("--timeout-seconds", type=int, default=900)
    parser.add_argument("--sandbox", default="workspace-write")
    parser.add_argument("--patch-manifest-path", default="")
    parser.add_argument("--review-issue-packet-path", default="")
    parser.add_argument("--execution-backend", default="cli")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    project_dir = Path(args.project_dir).resolve()
    status_path = Path(args.status_path).resolve()
    reports_dir = status_path.parent
    route_dir = reports_dir.parent
    inputs_dir = route_dir / "inputs"
    draft_dir = route_dir / "draft"
    reviewer_dir = route_dir / "reviewer"
    render_dir = route_dir / "render"
    for path in (route_dir, inputs_dir, draft_dir, reviewer_dir, render_dir, reports_dir):
        path.mkdir(parents=True, exist_ok=True)

    prompt_path = inputs_dir / "paper_codex_route_prompt.txt"
    final_output_path = reports_dir / "paper_codex_route_final.json"
    parsed_output_path = reports_dir / "paper_codex_route_parsed.json"
    stdout_path = reports_dir / "paper_codex_route_stdout.txt"
    stderr_path = reports_dir / "paper_codex_route_stderr.txt"
    events_output_path = reports_dir / "paper_codex_route_events.jsonl"
    planner_prompt_path = inputs_dir / "paper_codex_planner_prompt.txt"
    planner_final_output_path = reports_dir / "paper_codex_planner_final.json"
    planner_parsed_output_path = reports_dir / "paper_codex_planner_parsed.json"
    planner_stdout_path = reports_dir / "paper_codex_planner_stdout.txt"
    planner_stderr_path = reports_dir / "paper_codex_planner_stderr.txt"
    planner_events_output_path = reports_dir / "paper_codex_planner_events.jsonl"
    route_inputs_path = inputs_dir / "paper_codex_route_inputs.json"
    route_input_snapshot_path = inputs_dir / "route_input_snapshot.json"
    output_schema_path = DEFAULT_SCHEMA_PATH.resolve()
    planner_output_schema_path = PLANNER_SCHEMA_PATH.resolve()
    enhanced_paper_path = project_dir / "paper_codex.md"
    notes_output_path = draft_dir / "paper_improvement_notes.md"
    paper_stage_paths = build_paper_stage_paths(project_dir)
    planner_bundle_path = Path(paper_stage_paths["planner_input_bundle_path"]).resolve()
    patch_manifest_path = (
        Path(str(args.patch_manifest_path or "")).resolve()
        if str(args.patch_manifest_path or "").strip()
        else None
    )
    review_issue_packet_path = (
        Path(str(args.review_issue_packet_path or "")).resolve()
        if str(args.review_issue_packet_path or "").strip()
        else None
    )
    execution_backend = _normalize_execution_backend(args.execution_backend)
    execution_mode = "patch_round" if patch_manifest_path is not None else "initial_draft"
    writer_session_container_name = build_paper_codex_session_container_name(
        project_root=project_dir,
        role=WRITER_WORKSPACE_ROLE,
    )
    writer_session_status_path = build_paper_codex_session_status_path(
        project_root=project_dir,
        role=WRITER_WORKSPACE_ROLE,
    )

    status_payload: dict[str, Any] = {
        "schema_version": "paper_codex_route_status_v1",
        "route_name": "codex_skills",
        "execution_mode": execution_mode,
        "project_dir": str(project_dir),
        "route_dir": str(route_dir),
        "inputs_dir": str(inputs_dir),
        "draft_dir": str(draft_dir),
        "reviewer_dir": str(reviewer_dir),
        "render_dir": str(render_dir),
        "reports_dir": str(reports_dir),
        "status_path": str(status_path),
        "planner_prompt_path": str(planner_prompt_path),
        "prompt_path": str(prompt_path),
        "planner_bundle_path": str(planner_bundle_path),
        "route_inputs_path": str(route_inputs_path),
        "route_input_snapshot_path": str(route_input_snapshot_path),
        "planner_output_schema_path": str(planner_output_schema_path),
        "output_schema_path": str(output_schema_path),
        "planner_final_output_path": str(planner_final_output_path),
        "planner_parsed_output_path": str(planner_parsed_output_path),
        "planner_stdout_path": str(planner_stdout_path),
        "planner_stderr_path": str(planner_stderr_path),
        "planner_events_output_path": str(planner_events_output_path),
        "final_output_path": str(final_output_path),
        "parsed_output_path": str(parsed_output_path),
        "stdout_path": str(stdout_path),
        "stderr_path": str(stderr_path),
        "events_output_path": str(events_output_path),
        "paper_output_path": str(enhanced_paper_path),
        "notes_output_path": str(notes_output_path),
        "patch_manifest_path": str(patch_manifest_path) if patch_manifest_path else "",
        "review_issue_packet_path": str(review_issue_packet_path) if review_issue_packet_path else "",
        "execution_backend": execution_backend,
        "driver_phase": "initializing",
        "debug_mode_enabled": bool(PaperConfig.MULTIMODAL_CODEX_DEBUG_MODE),
        "success": False,
        "reason": "",
        "parsed_output": {},
        "cli_validation": {},
        "docker_execution": {},
        "writer_contract": {},
        "planner_contract": {},
        "workspace_copy": {},
        "dry_run": bool(args.dry_run),
        "writer_session_container_name": writer_session_container_name,
        "writer_session_status_path": str(writer_session_status_path),
        "writer_session": {
            "container_name": writer_session_container_name,
            "session_status_path": str(writer_session_status_path),
            "container_running": False,
            "execution_status": "pending",
            "session_reused": execution_mode == "patch_round",
            "session_started": False,
            "session_container_preserved_on_timeout": False,
            "debug_mode_enabled": bool(PaperConfig.MULTIMODAL_CODEX_DEBUG_MODE),
        },
        "execution_diagnostics": {},
        "timeout_diagnostics": {},
    }

    try:
        project_projection = _materialize_projection_artifacts(project_dir)
        _clear_previous_execution_artifacts(
            planner_final_output_path,
            planner_parsed_output_path,
            planner_stdout_path,
            planner_stderr_path,
            planner_events_output_path,
            final_output_path,
            parsed_output_path,
            stdout_path,
            stderr_path,
            events_output_path,
        )
        if (
            execution_backend == "docker"
            and execution_mode == "initial_draft"
            and bool(PaperConfig.MULTIMODAL_CODEX_WRITER_SESSION_REUSE)
        ):
            cleanup_paper_codex_session_container(
                project_root=project_dir,
                role=WRITER_WORKSPACE_ROLE,
                container_name=writer_session_container_name,
            )
        if (
            execution_backend == "docker"
            and bool(PaperConfig.MULTIMODAL_CODEX_WRITER_SESSION_REUSE)
        ):
            _write_pending_writer_session_status(
                session_status_path=writer_session_status_path,
                project_dir=project_dir,
                container_name=writer_session_container_name,
                execution_mode=execution_mode,
            )
        writer_workspace = _build_writer_workspace_copy(
            project_dir,
            patch_manifest_path=patch_manifest_path,
            review_issue_packet_path=review_issue_packet_path,
            preserve_existing_root=(
                execution_mode == "patch_round"
                and bool(PaperConfig.MULTIMODAL_CODEX_WRITER_SESSION_REUSE)
            ),
        )
        workspace_root = Path(str(writer_workspace["workspace_root"])).resolve()
        workspace_package_dir = Path(
            str(writer_workspace["workspace_package_dir"])
        ).resolve()
        workspace_paper_stage_paths = build_paper_stage_paths(workspace_package_dir)
        workspace_prompt_path = Path(
            str(writer_workspace["workspace_prompt_path"])
        ).resolve()
        workspace_planner_prompt_path = Path(
            str(writer_workspace["workspace_planner_prompt_path"])
        ).resolve()
        workspace_planner_bundle_path = Path(
            str(writer_workspace["workspace_planner_bundle_path"])
        ).resolve()
        workspace_route_inputs_path = Path(
            str(writer_workspace["workspace_route_inputs_path"])
        ).resolve()
        workspace_route_input_snapshot_path = Path(
            str(writer_workspace["workspace_route_input_snapshot_path"])
        ).resolve()
        workspace_planner_output_schema_path = Path(
            str(writer_workspace["workspace_planner_output_schema_path"])
        ).resolve()
        workspace_planner_final_output_path = Path(
            str(writer_workspace["workspace_planner_final_output_path"])
        ).resolve()
        workspace_planner_parsed_output_path = Path(
            str(writer_workspace["workspace_planner_parsed_output_path"])
        ).resolve()
        workspace_planner_stdout_path = Path(
            str(writer_workspace["workspace_planner_stdout_path"])
        ).resolve()
        workspace_planner_stderr_path = Path(
            str(writer_workspace["workspace_planner_stderr_path"])
        ).resolve()
        workspace_planner_events_output_path = Path(
            str(writer_workspace["workspace_planner_events_output_path"])
        ).resolve()
        workspace_output_schema_path = Path(
            str(writer_workspace["workspace_output_schema_path"])
        ).resolve()
        workspace_core_skill_path = Path(
            str(writer_workspace["workspace_core_skill_path"])
        ).resolve()
        workspace_planner_skill_path = Path(
            str(writer_workspace["workspace_planner_skill_path"])
        ).resolve()
        workspace_writer_skill_path = Path(
            str(writer_workspace["workspace_writer_skill_path"])
        ).resolve()
        workspace_writer_skill_paths = [
            Path(str(path)).resolve()
            for path in writer_workspace.get("workspace_writer_skill_paths", [])
            if str(path or "").strip()
        ]
        workspace_final_output_path = Path(
            str(writer_workspace["workspace_final_output_path"])
        ).resolve()
        workspace_parsed_output_path = Path(
            str(writer_workspace["workspace_parsed_output_path"])
        ).resolve()
        workspace_stdout_path = Path(
            str(writer_workspace["workspace_stdout_path"])
        ).resolve()
        workspace_stderr_path = Path(
            str(writer_workspace["workspace_stderr_path"])
        ).resolve()
        workspace_events_output_path = Path(
            str(writer_workspace["workspace_events_output_path"])
        ).resolve()
        workspace_notes_output_path = Path(
            str(writer_workspace["workspace_notes_output_path"])
        ).resolve()
        workspace_codex_home_dir = Path(
            str(writer_workspace["workspace_codex_home_dir"])
        ).resolve()
        workspace_patch_manifest_path = (
            workspace_package_dir
            / _normalize_relative_project_path(
                patch_manifest_path,
                project_dir=project_dir,
            )
            if patch_manifest_path is not None
            else None
        )
        workspace_review_issue_packet_path = (
            workspace_package_dir
            / _normalize_relative_project_path(
                review_issue_packet_path,
                project_dir=project_dir,
            )
            if review_issue_packet_path is not None
            else None
        )
        status_payload["workspace_copy"] = {
            "schema_version": WRITER_WORKSPACE_MANIFEST_SCHEMA_VERSION,
            "role": WRITER_WORKSPACE_ROLE,
            "workspace_root": str(workspace_root),
            "workspace_package_dir": str(workspace_package_dir),
            "workspace_manifest_path": str(
                writer_workspace.get("workspace_manifest_path", "")
            ),
            "visible_root_entries": list(
                writer_workspace.get("visible_root_entries", [])
            ),
            "copied_project_relative_paths": list(
                writer_workspace.get("copied_project_relative_paths", [])
            ),
            "copied_repo_relative_paths": list(
                writer_workspace.get("copied_repo_relative_paths", [])
            ),
            "external_writer_skill_sources": list(
                writer_workspace.get("external_writer_skill_sources", [])
            ),
            "missing_external_writer_skill_sources": list(
                writer_workspace.get("missing_external_writer_skill_sources", [])
            ),
            "external_writer_skill_destinations": list(
                writer_workspace.get("external_writer_skill_destinations", [])
            ),
        }

        patch_round_mode = execution_mode == "patch_round"
        planner_bundle = _planner_input_bundle_payload(
            project_dir=project_dir,
            projection=project_projection,
        )

        planner_prompt_text = ""
        planner_result: dict[str, Any] = {}
        if not patch_round_mode:
            planner_result = _run_planner_step(
                project_dir=project_dir,
                planner_bundle=planner_bundle,
                workspace_root=workspace_root,
                workspace_package_dir=workspace_package_dir,
                workspace_bundle_path=workspace_planner_bundle_path,
                workspace_prompt_path=workspace_planner_prompt_path,
                workspace_output_schema_path=workspace_planner_output_schema_path,
                workspace_core_skill_path=workspace_core_skill_path,
                workspace_planner_skill_path=workspace_planner_skill_path,
                workspace_final_output_path=workspace_planner_final_output_path,
                workspace_parsed_output_path=workspace_planner_parsed_output_path,
                workspace_stdout_path=workspace_planner_stdout_path,
                workspace_stderr_path=workspace_planner_stderr_path,
                workspace_events_output_path=workspace_planner_events_output_path,
                workspace_codex_home_dir=workspace_codex_home_dir,
                planner_bundle_path=planner_bundle_path,
                planner_prompt_path=planner_prompt_path,
                final_output_path=planner_final_output_path,
                parsed_output_path=planner_parsed_output_path,
                stdout_path=planner_stdout_path,
                stderr_path=planner_stderr_path,
                events_output_path=planner_events_output_path,
                execution_backend=execution_backend,
                codex_binary=str(args.codex_binary or "codex"),
                model=str(args.model or ""),
                timeout_seconds=max(60, int(args.timeout_seconds)),
                sandbox=str(args.sandbox or "workspace-write"),
                dry_run=bool(args.dry_run),
            )
            planner_prompt_text = str(planner_result.get("prompt_text", "") or "").strip()
            status_payload["planner_cli_validation"] = planner_result.get("cli_validation", {})
            status_payload["planner_docker_execution"] = planner_result.get("docker_execution", {})
            status_payload["planner_parsed_output"] = planner_result.get("parsed_output", {})
            status_payload["planner_contract"] = planner_result.get("planner_contract", {})
            if not bool(planner_result.get("success", False)):
                if bool(args.dry_run):
                    _write_fallback_paper_plan(project_dir=project_dir, projection=project_projection)
                else:
                    status_payload["reason"] = str(
                        planner_result.get("reason", "") or "planner_step_failed"
                    ).strip()
                    _write_status(status_path, status_payload)
                    return 0
            host_plan_path = Path(project_projection["stage_paths"]["paper_plan_path"]).resolve()
            workspace_plan_path = Path(workspace_paper_stage_paths["paper_plan_path"]).resolve()
            workspace_plan_path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(
                workspace_plan_path,
                host_plan_path.read_text(encoding="utf-8"),
                encoding="utf-8",
            )

        if patch_round_mode:
            route_inputs = _writer_revision_bundle_payload(
                project_dir=project_dir,
                projection=project_projection,
                review_issue_packet_path=review_issue_packet_path or Path(""),
                output_schema_path=output_schema_path,
            )
            host_writer_bundle_path = Path(project_projection["stage_paths"]["writer_revision_bundle_path"]).resolve()
            workspace_writer_bundle_path = Path(workspace_paper_stage_paths["writer_revision_bundle_path"]).resolve()
        else:
            route_inputs = _writer_draft_bundle_payload(
                project_dir=project_dir,
                projection=project_projection,
                output_schema_path=output_schema_path,
            )
            host_writer_bundle_path = Path(project_projection["stage_paths"]["writer_draft_bundle_path"]).resolve()
            workspace_writer_bundle_path = Path(workspace_paper_stage_paths["writer_draft_bundle_path"]).resolve()
        workspace_route_inputs = rewrite_project_payload_paths_for_host_root(
            route_inputs,
            source_root=project_dir,
            destination_root=workspace_package_dir,
        )
        host_writer_bundle_path.parent.mkdir(parents=True, exist_ok=True)
        workspace_writer_bundle_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(host_writer_bundle_path, route_inputs, ensure_ascii=False, indent=2)
        atomic_write_json(workspace_writer_bundle_path, workspace_route_inputs, ensure_ascii=False, indent=2)
        patch_context = (
            _build_patch_context(
                project_dir=workspace_package_dir,
                patch_manifest_path=workspace_patch_manifest_path,
                review_issue_packet_path=workspace_review_issue_packet_path,
            )
            if execution_mode == "patch_round"
            else None
        )
        reviewer_workspace = reviewer_script_module._reviewer_workspace_paths(project_dir)
        reviewer_workspace_root = Path(
            str(reviewer_workspace["workspace_root"])
        ).resolve()
        reviewer_workspace_reviewer_inputs_path = Path(
            str(reviewer_workspace["workspace_reviewer_inputs_path"])
        ).resolve()
        reviewer_workspace_output_schema_path = Path(
            str(reviewer_workspace["workspace_output_schema_path"])
        ).resolve()
        reviewer_workspace_skill_path = Path(
            str(reviewer_workspace["workspace_pdf_review_skill_path"])
        ).resolve()
        reviewer_inputs = reviewer_script_module._build_reviewer_inputs(project_dir)
        if execution_backend == "docker":
            route_inputs_for_execution = rewrite_project_payload_paths_for_container(
                workspace_route_inputs,
                project_root=workspace_root,
            )
            prompt_route_inputs_payload = route_inputs_for_execution
            atomic_write_json(
                workspace_writer_bundle_path,
                route_inputs_for_execution,
                ensure_ascii=False,
                indent=2,
            )
            atomic_write_json(
                workspace_route_inputs_path,
                route_inputs_for_execution,
                ensure_ascii=False,
                indent=2,
            )
            atomic_write_json(
                route_inputs_path,
                route_inputs_for_execution,
                ensure_ascii=False,
                indent=2,
            )
            if patch_context is not None:
                patch_context = rewrite_project_payload_paths_for_container(
                    patch_context,
                    project_root=workspace_root,
                )
            prompt_route_inputs_path = host_path_to_container_path(
                workspace_writer_bundle_path,
                project_root=workspace_root,
            )
            prompt_output_schema_path = host_path_to_container_path(
                workspace_output_schema_path,
                project_root=workspace_root,
            )
            prompt_writer_skill_path = host_path_to_container_path(
                workspace_writer_skill_path,
                project_root=workspace_root,
            )
            prompt_writer_skill_paths = [
                host_path_to_container_path(skill_path, project_root=workspace_root)
                for skill_path in workspace_writer_skill_paths
            ]
            reviewer_prompt_text = reviewer_script_module._build_prompt(
                reviewer_inputs_path=host_path_to_container_path(
                    reviewer_workspace_reviewer_inputs_path,
                    project_root=reviewer_workspace_root,
                ),
                output_schema_path=host_path_to_container_path(
                    reviewer_workspace_output_schema_path,
                    project_root=reviewer_workspace_root,
                ),
                pdf_review_skill_path=host_path_to_container_path(
                    reviewer_workspace_skill_path,
                    project_root=reviewer_workspace_root,
                ),
                reviewer_inputs=reviewer_inputs,
            )
            snapshot_sandbox = resolve_effective_docker_sandbox(args.sandbox)
            translated_source_root = host_path_to_container_path(
                workspace_package_dir,
                project_root=workspace_root,
            )
        else:
            prompt_route_inputs_payload = workspace_route_inputs
            atomic_write_json(
                workspace_writer_bundle_path,
                workspace_route_inputs,
                ensure_ascii=False,
                indent=2,
            )
            atomic_write_json(
                workspace_route_inputs_path,
                workspace_route_inputs,
                ensure_ascii=False,
                indent=2,
            )
            atomic_write_json(
                route_inputs_path,
                workspace_route_inputs,
                ensure_ascii=False,
                indent=2,
            )
            prompt_route_inputs_path = workspace_writer_bundle_path
            prompt_output_schema_path = workspace_output_schema_path
            prompt_writer_skill_path = workspace_writer_skill_path
            prompt_writer_skill_paths = [
                skill_path for skill_path in workspace_writer_skill_paths
            ]
            reviewer_prompt_text = reviewer_script_module._build_prompt(
                reviewer_inputs_path=reviewer_workspace_reviewer_inputs_path,
                output_schema_path=reviewer_workspace_output_schema_path,
                pdf_review_skill_path=reviewer_workspace_skill_path,
                reviewer_inputs=reviewer_inputs,
            )
            snapshot_sandbox = str(args.sandbox or "workspace-write")
            translated_source_root = str(workspace_package_dir)
        prompt_text = _build_prompt(
            route_inputs_path=prompt_route_inputs_path,
            output_schema_path=prompt_output_schema_path,
            patch_context=patch_context,
            route_inputs_payload=prompt_route_inputs_payload,
            core_skill_path=workspace_core_skill_path if execution_backend != "docker" else host_path_to_container_path(
                workspace_core_skill_path,
                project_root=workspace_root,
            ),
            writer_skill_path=prompt_writer_skill_path,
            writer_skill_paths=prompt_writer_skill_paths,
        )
        atomic_write_text(workspace_prompt_path, prompt_text, encoding="utf-8")
        atomic_write_text(prompt_path, prompt_text, encoding="utf-8")
        route_input_snapshot = _build_route_input_snapshot(
            workspace_root=workspace_root,
            project_dir=workspace_package_dir,
            workspace_manifest=writer_workspace,
            route_inputs=workspace_route_inputs,
            route_inputs_path=workspace_writer_bundle_path,
            planner_prompt_text=planner_prompt_text,
            prompt_text=prompt_text,
            output_schema_path=workspace_output_schema_path,
            planner_output_schema_path=workspace_planner_output_schema_path,
            core_skill_path=workspace_core_skill_path,
            planner_skill_path=workspace_planner_skill_path,
            writer_skill_path=workspace_writer_skill_path,
            writer_skill_paths=workspace_writer_skill_paths,
            codex_binary=str(args.codex_binary or "codex"),
            model=str(args.model or ""),
            timeout_seconds=max(60, int(args.timeout_seconds)),
            sandbox=snapshot_sandbox,
            dry_run=bool(args.dry_run),
            reviewer_prompt_text=reviewer_prompt_text,
        )
        atomic_write_json(
            workspace_route_input_snapshot_path,
            route_input_snapshot,
            ensure_ascii=False,
            indent=2,
        )
        atomic_write_json(
            route_input_snapshot_path,
            route_input_snapshot,
            ensure_ascii=False,
            indent=2,
        )
        route_input_snapshot_validation = _validate_route_input_snapshot(
            workspace_root=workspace_root,
            project_dir=workspace_package_dir,
            route_inputs_path=workspace_writer_bundle_path,
            output_schema_path=workspace_output_schema_path,
            planner_output_schema_path=workspace_planner_output_schema_path,
            core_skill_path=workspace_core_skill_path,
            planner_skill_path=workspace_planner_skill_path,
            writer_skill_path=workspace_writer_skill_path,
            writer_skill_paths=workspace_writer_skill_paths,
            planner_prompt_text=planner_prompt_text,
            prompt_text=prompt_text,
            snapshot=route_input_snapshot,
            reviewer_prompt_text=reviewer_prompt_text,
        )
        status_payload["route_input_snapshot_validation"] = (
            route_input_snapshot_validation
        )
        if not bool(route_input_snapshot_validation.get("valid", False)):
            status_payload["reason"] = "route_input_snapshot_validation_failed"
            _write_status(status_path, status_payload)
            return 0

        status_payload["driver_phase"] = "before_writer_exec"
        _write_status(status_path, status_payload)
        runner = CodexCliRunner(binary_parts=[str(args.codex_binary or "codex")])
        if execution_backend == "docker":
            docker_execution = run_codex_exec_via_docker(
                prompt=prompt_text,
                project_root=workspace_root,
                working_dir=workspace_package_dir,
                output_schema_path=workspace_output_schema_path,
                final_output_path=workspace_final_output_path,
                sandbox=str(args.sandbox or "workspace-write"),
                model=str(args.model or "").strip() or None,
                timeout_seconds=max(60, int(args.timeout_seconds)),
                stdout_path=workspace_stdout_path,
                stderr_path=workspace_stderr_path,
                events_output_path=workspace_events_output_path,
                codex_home_dir=workspace_codex_home_dir,
                mount_plan=_build_writer_docker_mount_plan(workspace_root),
                dry_run=bool(args.dry_run),
                session_container_name=(
                    writer_session_container_name
                    if bool(PaperConfig.MULTIMODAL_CODEX_WRITER_SESSION_REUSE)
                    else None
                ),
                session_status_path=(
                    writer_session_status_path
                    if bool(PaperConfig.MULTIMODAL_CODEX_WRITER_SESSION_REUSE)
                    else None
                ),
            )
            status_payload["docker_execution"] = docker_execution
            status_payload["writer_session"] = _build_writer_session_status_summary(
                status_payload=status_payload,
                docker_execution=docker_execution,
            )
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
                        events_output_path=workspace_events_output_path,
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
                sandbox=str(args.sandbox or "workspace-write"),
                model=str(args.model or "").strip() or None,
                timeout_seconds=max(60, int(args.timeout_seconds)),
                events_output_path=workspace_events_output_path,
                stdout_path=workspace_stdout_path,
                stderr_path=workspace_stderr_path,
                parsed_output_path=workspace_parsed_output_path,
                dry_run=bool(args.dry_run),
            )
        status_payload["cli_validation"] = cli_validation
        _copy_text_artifact(workspace_stdout_path, stdout_path)
        _copy_text_artifact(workspace_stderr_path, stderr_path)
        _copy_text_artifact(workspace_events_output_path, events_output_path)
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
        execution_diagnostics = _build_execution_diagnostics(
            execution_backend=execution_backend,
            cli_validation=cli_validation,
            docker_execution=(
                docker_execution
                if execution_backend == "docker"
                and isinstance(docker_execution, dict)
                else {}
            ),
            parsed_output=parsed_output,
            stdout_path=workspace_stdout_path,
            stderr_path=workspace_stderr_path,
            events_output_path=workspace_events_output_path,
        )
        status_payload["execution_diagnostics"] = execution_diagnostics
        if bool(execution_diagnostics.get("timed_out", False)):
            status_payload["timeout_diagnostics"] = execution_diagnostics
        status_payload["driver_phase"] = "writer_exec_completed"

        writer_contract = {}
        if bool(cli_validation.get("schema_valid", False)) and parsed_output:
            writer_contract = _materialize_writer_outputs(
                project_dir=project_dir,
                route_inputs=route_inputs,
                parsed_output=parsed_output,
            )
        status_payload["writer_contract"] = writer_contract
        parsed_output_status = str(parsed_output.get("status", "") or "").strip().lower()
        if execution_mode == "patch_round":
            writer_success_gate = (
                parsed_output_status in {"completed", "partial"}
                and bool(writer_contract.get("success", False))
            )
        else:
            writer_success_gate = _writer_output_ready_for_downstream_review(
                parsed_output=parsed_output,
                writer_contract=writer_contract,
            )
        status_payload["success"] = bool(
            cli_validation.get("schema_valid", False) and writer_success_gate
        )
        if status_payload["success"]:
            status_payload["reason"] = (
                "codex_patch_round_completed"
                if execution_mode == "patch_round"
                else "codex_route_completed"
            )
        elif bool(args.dry_run):
            status_payload["reason"] = (
                "codex_patch_round_dry_run"
                if execution_mode == "patch_round"
                else "codex_route_dry_run"
            )
        elif writer_contract and not writer_contract.get("success", False):
            status_payload["reason"] = "writer_contract_validation_failed"
        else:
            status_payload["reason"] = str(
                cli_validation.get("validation_error", "")
                or cli_validation.get("execution_status", "")
                or "paper_output_missing"
            ).strip()
    except Exception:
        status_payload["reason"] = traceback.format_exc(limit=5)

    _write_status(status_path, status_payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
