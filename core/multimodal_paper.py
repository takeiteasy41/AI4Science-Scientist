from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from typing import Any

from core.paper_section_normalization import (
    SECTION_TITLES,
    SIX_SECTION_ORDER,
    normalize_markdown_to_six_sections,
    render_normalized_markdown,
)
from core.multimodal_writeup.venue_config import get_writeup_venue_config
from core.multimodal_writeup.tools.literature_search import (
    _build_cite_key,
    _synthesize_bibtex_entry,
)
from core.settings import Config, PaperConfig


REPO_ROOT = Path(__file__).resolve().parents[1]
MULTIMODAL_WRITEUP_ROOT = REPO_ROOT / "core" / "multimodal_writeup"
MULTIMODAL_WRITEUP_ENTRYPOINT = MULTIMODAL_WRITEUP_ROOT / "cli.py"
DEFAULT_OUTPUT_ROOT = REPO_ROOT / "results" / "paper_multimodal"
FINAL_CLOSURE_SCHEMA_VERSION = "paper_ready_final_closure_v1"
MATERIALS_HANDOFF_SCHEMA_VERSION = "experiment_materials_handoff_v1"
CORE_BRIEF_SCHEMA_VERSION = "multimodal_core_brief_v1"
SECTION_BRIEFS_SCHEMA_VERSION = "multimodal_section_briefs_v1"
APPENDIX_BRIEF_SCHEMA_VERSION = "multimodal_appendix_brief_v1"
REFLECTION_BRIEF_SCHEMA_VERSION = "multimodal_reflection_brief_v1"
RESEARCH_PACKET_SCHEMA_VERSION = "paper_research_packet_v1"
EVIDENCE_LEDGER_SCHEMA_VERSION = "paper_evidence_ledger_v1"
CLAIM_GRAPH_SCHEMA_VERSION = "paper_claim_graph_v1"
ARTIFACT_PLAN_SCHEMA_VERSION = "paper_artifact_plan_v1"
PROVENANCE_MAP_SCHEMA_VERSION = "paper_provenance_map_v1"
CITATION_CANDIDATES_SCHEMA_VERSION = "paper_citation_candidates_v1"
FIGURE_CARD_SCHEMA_VERSION = "paper_figure_card_v1"
FIGURE_CARDS_MANIFEST_SCHEMA_VERSION = "paper_figure_cards_manifest_v1"
EVIDENCE_PRIORITY_SEED_SCHEMA_VERSION = "paper_evidence_priority_seed_v1"
CITATION_INTENT_SEED_SCHEMA_VERSION = "paper_citation_intent_seed_v1"
REVIEW_MEMORY_SCHEMA_VERSION = "paper_review_memory_v1"
REVIEWER_FACING_COMPUTE_DISCLOSURE = (
    "Resource accounting is reported only to the extent captured by the packaged "
    "runtime fingerprint and stage artifacts; fields not exported by the runtime "
    "remain unspecified in this appendix package."
)
REVIEWER_FACING_LICENSE_DISCLOSURE = (
    "License accounting is limited to the packaged artifact inventory and source "
    "references available in this appendix package; per-asset license fields that "
    "were not exported remain unspecified."
)
APPENDIX_DISCLOSURE_EVIDENCE = "appendix disclosure status"
COMPUTE_DISCLOSURE_ROWS_KEY = "compute_disclosure_rows"
LICENSE_DISCLOSURE_ROWS_KEY = "license_disclosure_rows"
LEGACY_COMPUTE_DISCLOSURE_ROWS_KEY = "compute_placeholder_rows"
LEGACY_LICENSE_DISCLOSURE_ROWS_KEY = "license_placeholder_rows"


def _ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def _safe_name(value: str, fallback: str = "paper_run") -> str:
    normalized = re.sub(r"[^A-Za-z0-9._-]+", "_", str(value or "").strip())
    normalized = normalized.strip("._-")
    return normalized or fallback


def _package_artifact_locator(path_text: str | Path | None) -> str:
    normalized = str(path_text or "").strip()
    if not normalized:
        return ""
    name = Path(normalized).name
    if not name:
        return ""
    return f"artifacts/{name}".replace("\\", "/")


def _relative_to(base: Path, target: Path) -> str:
    try:
        return os.path.relpath(
            str(target.resolve()),
            start=str(base.resolve()),
        ).replace("\\", "/")
    except Exception:
        return str(target)


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except Exception:
        return ""


def _sha256_text(text: str) -> str:
    return hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()


def _sha256_file(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except Exception:
        return ""


def _path_hash_entry(path: Path, *, relative_to: Path | None = None) -> dict[str, Any]:
    candidate = Path(path)
    try:
        resolved = candidate.resolve()
    except Exception:
        resolved = candidate
    entry = {
        "path": "",
        "exists": bool(resolved.exists()),
        "sha256": "",
    }
    if relative_to is not None:
        entry["path"] = _relative_to(relative_to, resolved)
    else:
        entry["path"] = str(resolved)
    if resolved.exists() and resolved.is_file():
        entry["sha256"] = _sha256_file(resolved)
    return entry


def _writeup_manifest_source_payload(payload: dict[str, Any] | None) -> dict[str, Any]:
    manifest = payload if isinstance(payload, dict) else {}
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
    return {
        "schema_version": str(manifest.get("schema_version", "") or "").strip(),
        "section_inputs": (
            manifest.get("section_inputs", {})
            if isinstance(manifest.get("section_inputs", {}), dict)
            else {}
        ),
        "section_input_entries": section_input_entries,
        "artifact_entries": {
            key: artifact_entries.get(key, {})
            for key in (
                "shared_context_json",
                "appendix_support_json",
                "core_brief_json",
                "section_briefs_json",
                "appendix_brief_json",
                "reflection_brief_json",
                "research_packet_json",
                "evidence_ledger_json",
                "claim_graph_json",
                "artifact_plan_json",
                "provenance_map_json",
                "citation_candidates_json",
                "evidence_priority_seed_json",
                "citation_intent_seed_json",
                "review_memory_json",
                "figure_cards_manifest_json",
            )
            if key in artifact_entries
        },
        "approved_main_figures": list(
            manifest.get("approved_main_figures", [])
            if isinstance(manifest.get("approved_main_figures", []), list)
            else []
        ),
        "approved_appendix_figures": list(
            manifest.get("approved_appendix_figures", [])
            if isinstance(manifest.get("approved_appendix_figures", []), list)
            else []
        ),
        "main_text_page_target": int(manifest.get("main_text_page_target", 0) or 0),
        "main_text_page_policy": str(
            manifest.get("main_text_page_policy", "") or ""
        ).strip(),
        "max_main_figures": int(manifest.get("max_main_figures", 0) or 0),
        "max_appendix_figures": int(manifest.get("max_appendix_figures", 0) or 0),
        "six_section_order": list(
            manifest.get("six_section_order", [])
            if isinstance(manifest.get("six_section_order", []), list)
            else []
        ),
    }


def _writeup_manifest_source_sha(payload: dict[str, Any] | None) -> str:
    return _sha256_text(
        json.dumps(
            _writeup_manifest_source_payload(payload),
            ensure_ascii=False,
            sort_keys=True,
        )
    )


def _sync_plot_artifact_hash_metadata(
    *,
    paper_figure_data_path: Path,
    artifact_plan_path: Path,
    figure_manifest_path: Path,
    figure_review_path: Path,
    source_manifest_sha256: str,
    project_dir: Path | None = None,
) -> dict[str, Any]:
    artifact_plan_sha256 = _sha256_file(artifact_plan_path)
    normalized_source_manifest_sha256 = str(source_manifest_sha256 or "").strip()
    artifact_metadata_updated = False

    paper_figure_data_payload = _read_json(paper_figure_data_path)
    if paper_figure_data_payload:
        current_artifact_plan_sha256 = str(
            paper_figure_data_payload.get("artifact_plan_sha256", "") or ""
        ).strip()
        current_source_manifest_sha256 = str(
            paper_figure_data_payload.get("source_manifest_sha256", "") or ""
        ).strip()
        if (
            current_artifact_plan_sha256 != artifact_plan_sha256
            or current_source_manifest_sha256 != normalized_source_manifest_sha256
        ):
            paper_figure_data_payload["artifact_plan_sha256"] = artifact_plan_sha256
            paper_figure_data_payload["source_manifest_sha256"] = (
                normalized_source_manifest_sha256
            )
            paper_figure_data_path.write_text(
                json.dumps(paper_figure_data_payload, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            artifact_metadata_updated = True
    paper_figure_data_sha256 = _sha256_file(paper_figure_data_path)

    if figure_manifest_path.exists():
        figure_manifest_payload = _read_json(figure_manifest_path)
        if figure_manifest_payload:
            current_artifact_plan_sha256 = str(
                figure_manifest_payload.get("artifact_plan_sha256", "") or ""
            ).strip()
            current_paper_figure_data_sha256 = str(
                figure_manifest_payload.get("paper_figure_data_sha256", "") or ""
            ).strip()
            current_source_manifest_sha256 = str(
                figure_manifest_payload.get("source_manifest_sha256", "") or ""
            ).strip()
            if (
                current_artifact_plan_sha256 != artifact_plan_sha256
                or current_paper_figure_data_sha256 != paper_figure_data_sha256
                or current_source_manifest_sha256
                != normalized_source_manifest_sha256
            ):
                figure_manifest_payload["artifact_plan_sha256"] = (
                    artifact_plan_sha256
                )
                figure_manifest_payload["paper_figure_data_sha256"] = (
                    paper_figure_data_sha256
                )
                figure_manifest_payload["source_manifest_sha256"] = (
                    normalized_source_manifest_sha256
                )
                figure_manifest_path.write_text(
                    json.dumps(figure_manifest_payload, indent=2, ensure_ascii=False),
                    encoding="utf-8",
                )
                artifact_metadata_updated = True

    if figure_review_path.exists():
        figure_review_payload = _read_json(figure_review_path)
        if figure_review_payload:
            current_artifact_plan_sha256 = str(
                figure_review_payload.get("artifact_plan_sha256", "") or ""
            ).strip()
            current_paper_figure_data_sha256 = str(
                figure_review_payload.get("paper_figure_data_sha256", "") or ""
            ).strip()
            current_source_manifest_sha256 = str(
                figure_review_payload.get("source_manifest_sha256", "") or ""
            ).strip()
            if (
                current_artifact_plan_sha256 != artifact_plan_sha256
                or current_paper_figure_data_sha256 != paper_figure_data_sha256
                or current_source_manifest_sha256
                != normalized_source_manifest_sha256
            ):
                figure_review_payload["artifact_plan_sha256"] = artifact_plan_sha256
                figure_review_payload["paper_figure_data_sha256"] = (
                    paper_figure_data_sha256
                )
                figure_review_payload["source_manifest_sha256"] = (
                    normalized_source_manifest_sha256
                )
                figure_review_path.write_text(
                    json.dumps(figure_review_payload, indent=2, ensure_ascii=False),
                    encoding="utf-8",
                )
                artifact_metadata_updated = True

    result: dict[str, Any] = {
        "artifact_plan_sha256": artifact_plan_sha256,
        "paper_figure_data_sha256": paper_figure_data_sha256,
        "figure_manifest_sha256": _sha256_file(figure_manifest_path),
        "figure_review_sha256": _sha256_file(figure_review_path),
        "source_manifest_sha256": normalized_source_manifest_sha256,
    }
    if project_dir is None:
        return result

    resolved_project_dir = Path(project_dir)
    manifest_path = Path(project_dir) / "multimodal_project_manifest.json"
    manifest_payload = _read_json(manifest_path)
    package_build_payload = (
        manifest_payload.get("package_build", {})
        if isinstance(manifest_payload.get("package_build", {}), dict)
        else {}
    )
    core_artifacts_payload = (
        package_build_payload.get("core_artifacts", {})
        if isinstance(package_build_payload.get("core_artifacts", {}), dict)
        else {}
    )
    package_build_sync = {
        "updated": False,
        "manifest_present": bool(manifest_payload),
        "package_build_present": bool(package_build_payload),
        "core_artifacts_present": bool(core_artifacts_payload),
    }
    if not manifest_payload or not package_build_payload or not core_artifacts_payload:
        result["package_build_sync"] = package_build_sync
    else:
        manifest_updated = False
        updated_core_artifacts = dict(core_artifacts_payload)
        for artifact_key, relative_path in (
            ("figure_review_json", "figure_review.json"),
            ("paper_figure_data_json", "paper_figure_data.json"),
            ("figure_manifest_json", "figure_manifest.json"),
        ):
            current_entry = _path_hash_entry(
                resolved_project_dir / relative_path,
                relative_to=resolved_project_dir,
            )
            if updated_core_artifacts.get(artifact_key) != current_entry:
                updated_core_artifacts[artifact_key] = current_entry
                manifest_updated = True
        if package_build_payload.get("plot_artifact_hashes") != result:
            package_build_payload["plot_artifact_hashes"] = dict(result)
            manifest_updated = True
        if manifest_updated:
            package_build_payload["core_artifacts"] = updated_core_artifacts
            manifest_payload["package_build"] = package_build_payload
            manifest_path.write_text(
                json.dumps(manifest_payload, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
        package_build_sync["updated"] = manifest_updated
        result["package_build_sync"] = package_build_sync

    writeup_manifest_path = resolved_project_dir / "writeup_inputs" / "manifest.json"
    writeup_manifest_payload = _read_json(writeup_manifest_path)
    artifact_entries_payload = (
        writeup_manifest_payload.get("artifact_entries", {})
        if isinstance(writeup_manifest_payload.get("artifact_entries", {}), dict)
        else {}
    )
    writeup_manifest_sync = {
        "updated": False,
        "manifest_present": bool(writeup_manifest_payload),
        "artifact_entries_present": bool(artifact_entries_payload),
    }
    if writeup_manifest_payload and artifact_entries_payload:
        writeup_inputs_dir = writeup_manifest_path.parent
        writeup_manifest_updated = False
        updated_artifact_entries = dict(artifact_entries_payload)
        for artifact_key, artifact_path in (
            ("paper_figure_data_json", paper_figure_data_path),
            ("figure_review_json", figure_review_path),
            ("figure_manifest_json", figure_manifest_path),
        ):
            current_entry = _path_hash_entry(
                artifact_path,
                relative_to=writeup_inputs_dir,
            )
            if updated_artifact_entries.get(artifact_key) != current_entry:
                updated_artifact_entries[artifact_key] = current_entry
                writeup_manifest_updated = True
        if writeup_manifest_updated:
            writeup_manifest_payload["artifact_entries"] = updated_artifact_entries
            writeup_manifest_path.write_text(
                json.dumps(writeup_manifest_payload, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
        writeup_manifest_sync["updated"] = writeup_manifest_updated
    result["writeup_inputs_manifest_sync"] = writeup_manifest_sync
    if (
        writeup_manifest_sync.get("updated", False)
        and manifest_payload
        and package_build_payload
        and core_artifacts_payload
    ):
        updated_core_artifacts = (
            package_build_payload.get("core_artifacts", {})
            if isinstance(package_build_payload.get("core_artifacts", {}), dict)
            else {}
        )
        current_writeup_manifest_entry = _path_hash_entry(
            writeup_manifest_path,
            relative_to=resolved_project_dir,
        )
        if (
            updated_core_artifacts.get("writeup_inputs_manifest_json")
            != current_writeup_manifest_entry
        ):
            updated_core_artifacts = dict(updated_core_artifacts)
            updated_core_artifacts["writeup_inputs_manifest_json"] = (
                current_writeup_manifest_entry
            )
            package_build_payload["core_artifacts"] = updated_core_artifacts
            manifest_payload["package_build"] = package_build_payload
            manifest_path.write_text(
                json.dumps(manifest_payload, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            package_build_sync["updated"] = True
            result["package_build_sync"] = package_build_sync
    result["artifact_metadata_updated"] = artifact_metadata_updated
    return result


def _pdf_artifact_is_fresh(
    path_text: str | Path | None,
    *,
    previous_snapshot: dict[str, dict[str, int]] | None = None,
) -> bool:
    normalized = str(path_text or "").strip()
    if not normalized:
        return False
    candidate = Path(normalized).expanduser()
    if not candidate.exists() or not candidate.is_file():
        return False
    if previous_snapshot is None:
        return True
    try:
        stat = candidate.stat()
    except OSError:
        return False
    previous_entry = previous_snapshot.get(str(candidate.resolve()))
    if not isinstance(previous_entry, dict):
        return True
    return bool(
        int(previous_entry.get("mtime_ns", -1)) != int(stat.st_mtime_ns)
        or int(previous_entry.get("size_bytes", -1)) != int(stat.st_size)
    )


def _pdf_output_snapshot(project_dir: Path) -> dict[str, dict[str, int]]:
    pdf_outputs = _collect_pdf_output_summary(project_dir)
    snapshot: dict[str, dict[str, int]] = {}

    def _record(path_text: Any) -> None:
        normalized = str(path_text or "").strip()
        if not normalized:
            return
        candidate = Path(normalized).expanduser()
        if not candidate.exists() or not candidate.is_file():
            return
        try:
            stat = candidate.stat()
        except OSError:
            return
        snapshot[str(candidate.resolve())] = {
            "mtime_ns": int(stat.st_mtime_ns),
            "size_bytes": int(stat.st_size),
        }

    _record(pdf_outputs.get("final_pdf_path", ""))
    for key in (
        "attempt_pdf_paths",
        "latest_archived_pdf_paths",
        "legacy_root_pdf_paths",
    ):
        for path_text in pdf_outputs.get(key, []) or []:
            _record(path_text)
    return snapshot


def _resolve_writeup_source_markdown(project_dir: Path) -> dict[str, str]:
    for filename in ("paper.md", "final_generated_paper.md"):
        candidate = project_dir / filename
        text = _read_text(candidate)
        if text.strip():
            return {
                "source_markdown_path": str(candidate),
                "source_markdown_sha256": _sha256_text(text),
            }
    return {
        "source_markdown_path": "",
        "source_markdown_sha256": "",
    }


def _build_pdf_output_source_hashes(
    pdf_outputs: dict[str, Any],
    *,
    source_markdown_path: str,
    source_markdown_sha256: str,
    previous_snapshot: dict[str, dict[str, int]] | None = None,
) -> list[dict[str, str]]:
    if not isinstance(pdf_outputs, dict):
        return []

    records: list[dict[str, str]] = []
    seen_paths: set[str] = set()

    def _append(path_text: Any, *, pdf_kind: str) -> None:
        normalized = str(path_text or "").strip()
        if not normalized or normalized in seen_paths:
            return
        if previous_snapshot is not None and not _pdf_artifact_is_fresh(
            normalized,
            previous_snapshot=previous_snapshot,
        ):
            return
        seen_paths.add(normalized)
        records.append(
            {
                "pdf_path": normalized,
                "pdf_kind": str(pdf_kind or "").strip(),
                "source_markdown_path": str(source_markdown_path or "").strip(),
                "source_markdown_sha256": str(source_markdown_sha256 or "").strip(),
            }
        )

    _append(pdf_outputs.get("final_pdf_path", ""), pdf_kind="final_pdf")
    for path_text in pdf_outputs.get("attempt_pdf_paths", []) or []:
        _append(path_text, pdf_kind="attempt_pdf")
    for path_text in pdf_outputs.get("latest_archived_pdf_paths", []) or []:
        _append(path_text, pdf_kind="archived_attempt_pdf")
    for path_text in pdf_outputs.get("legacy_root_pdf_paths", []) or []:
        _append(path_text, pdf_kind="legacy_root_pdf")
    return records


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _workspace_to_host_path(path_text: str | Path | None) -> Path:
    normalized = str(path_text or "").strip()
    if not normalized:
        return Path("")
    normalized = normalized.replace("\\", "/")
    project_prefix = "/workspace/project/"
    if normalized.startswith(project_prefix):
        relative = normalized[len(project_prefix) :].strip("/")
        return REPO_ROOT.joinpath(*Path(relative).parts)
    return Path(str(path_text)).expanduser()


def _extract_raw_final_closure(experiment_results: dict[str, Any]) -> dict[str, Any]:
    results = experiment_results if isinstance(experiment_results, dict) else {}
    direct_payload = (
        results.get("final_closure", {})
        if isinstance(results.get("final_closure", {}), dict)
        else {}
    )
    if direct_payload:
        return direct_payload
    stages = results.get("stages", {}) if isinstance(results.get("stages", {}), dict) else {}
    execution = (
        stages.get("execution", {})
        if isinstance(stages.get("execution", {}), dict)
        else {}
    )
    nested_payload = (
        execution.get("final_closure", {})
        if isinstance(execution.get("final_closure", {}), dict)
        else {}
    )
    return nested_payload if isinstance(nested_payload, dict) else {}


def _is_supported_final_closure(payload: Any) -> bool:
    return bool(
        isinstance(payload, dict)
        and str(payload.get("schema_version", "") or "").strip()
        == FINAL_CLOSURE_SCHEMA_VERSION
    )


def _extract_final_closure(experiment_results: dict[str, Any]) -> dict[str, Any]:
    results = experiment_results if isinstance(experiment_results, dict) else {}
    direct_payload = (
        results.get("final_closure", {})
        if isinstance(results.get("final_closure", {}), dict)
        else {}
    )
    if _is_supported_final_closure(direct_payload):
        return direct_payload
    stages = results.get("stages", {}) if isinstance(results.get("stages", {}), dict) else {}
    execution = (
        stages.get("execution", {})
        if isinstance(stages.get("execution", {}), dict)
        else {}
    )
    nested_payload = (
        execution.get("final_closure", {})
        if isinstance(execution.get("final_closure", {}), dict)
        else {}
    )
    return nested_payload if _is_supported_final_closure(nested_payload) else {}


def _extract_raw_materials_handoff(experiment_results: dict[str, Any]) -> dict[str, Any]:
    results = experiment_results if isinstance(experiment_results, dict) else {}
    direct_payload = (
        results.get("experiment_materials_handoff", {})
        if isinstance(results.get("experiment_materials_handoff", {}), dict)
        else {}
    )
    if direct_payload:
        return direct_payload
    stages = results.get("stages", {}) if isinstance(results.get("stages", {}), dict) else {}
    execution = (
        stages.get("execution", {})
        if isinstance(stages.get("execution", {}), dict)
        else {}
    )
    nested_payload = (
        execution.get("experiment_materials_handoff", {})
        if isinstance(execution.get("experiment_materials_handoff", {}), dict)
        else {}
    )
    return nested_payload if isinstance(nested_payload, dict) else {}


def _is_supported_materials_handoff(payload: Any) -> bool:
    return bool(
        isinstance(payload, dict)
        and str(payload.get("schema_version", "") or "").strip()
        == MATERIALS_HANDOFF_SCHEMA_VERSION
    )


def _extract_materials_handoff(experiment_results: dict[str, Any]) -> dict[str, Any]:
    results = experiment_results if isinstance(experiment_results, dict) else {}
    direct_payload = (
        results.get("experiment_materials_handoff", {})
        if isinstance(results.get("experiment_materials_handoff", {}), dict)
        else {}
    )
    if _is_supported_materials_handoff(direct_payload):
        return direct_payload
    stages = results.get("stages", {}) if isinstance(results.get("stages", {}), dict) else {}
    execution = (
        stages.get("execution", {})
        if isinstance(stages.get("execution", {}), dict)
        else {}
    )
    nested_payload = (
        execution.get("experiment_materials_handoff", {})
        if isinstance(execution.get("experiment_materials_handoff", {}), dict)
        else {}
    )
    return nested_payload if _is_supported_materials_handoff(nested_payload) else {}


def _resolve_export_payload(
    *,
    raw_payload: dict[str, Any],
    validated_payload: dict[str, Any],
    consumed: bool,
) -> dict[str, Any]:
    if consumed and isinstance(validated_payload, dict) and validated_payload:
        return validated_payload
    if isinstance(raw_payload, dict) and raw_payload:
        return raw_payload
    if isinstance(validated_payload, dict):
        return validated_payload
    return {}


def _copy_file_if_exists(src: str | Path | None, dst: Path) -> str:
    source_path = Path(str(src or "")).expanduser()
    if not str(source_path).strip() or not source_path.exists() or not source_path.is_file():
        return ""
    _ensure_dir(dst.parent)
    shutil.copy2(source_path, dst)
    return str(dst)


def _tail_text(value: str, limit: int = 4000) -> str:
    text = str(value or "")
    if len(text) <= limit:
        return text
    return text[-limit:]


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _flatten_numeric_metrics(payload: Any, prefix: str = "") -> dict[str, float]:
    flattened: dict[str, float] = {}
    if isinstance(payload, dict):
        for key, value in payload.items():
            normalized_key = str(key or "").strip()
            if not normalized_key:
                continue
            child_prefix = f"{prefix}.{normalized_key}" if prefix else normalized_key
            flattened.update(_flatten_numeric_metrics(value, child_prefix))
        return flattened

    if isinstance(payload, list):
        for index, value in enumerate(payload):
            child_prefix = f"{prefix}[{index}]" if prefix else f"[{index}]"
            flattened.update(_flatten_numeric_metrics(value, child_prefix))
        return flattened

    if _is_number(payload) and prefix:
        flattened[prefix] = float(payload)
    return flattened


def _clean_metric_name(name: str) -> str:
    text = str(name or "").strip()
    return text.replace(".", "_").replace("[", "_").replace("]", "")


def _extract_closure_mapping(final_closure: dict[str, Any], key: str) -> dict[str, Any]:
    payload = final_closure if isinstance(final_closure, dict) else {}
    value = payload.get(key, {})
    return value if isinstance(value, dict) else {}


def _extract_closure_list(final_closure: dict[str, Any], key: str) -> list[Any]:
    payload = final_closure if isinstance(final_closure, dict) else {}
    value = payload.get(key, [])
    return value if isinstance(value, list) else []


def _normalize_artifact_path_text(path_text: Any) -> str:
    normalized = str(path_text or "").strip()
    if not normalized:
        return ""
    return str(_workspace_to_host_path(normalized))


def _build_closure_context(final_closure: dict[str, Any]) -> dict[str, Any]:
    if not _is_supported_final_closure(final_closure):
        return {}
    return {
        "schema_version": str(final_closure.get("schema_version", "") or "").strip(),
        "paper_facing_final_hypothesis": _extract_closure_mapping(
            final_closure,
            "paper_facing_final_hypothesis",
        ),
        "final_result_summary": _extract_closure_mapping(
            final_closure,
            "final_result_summary",
        ),
        "executed_parameter_summary": _extract_closure_mapping(
            final_closure,
            "executed_parameter_summary",
        ),
        "stage_metrics_summary": _extract_closure_mapping(
            final_closure,
            "stage_metrics_summary",
        ),
        "stage4_exploration_summary": _extract_closure_mapping(
            final_closure,
            "stage4_exploration_summary",
        ),
        "ablation_summary": _extract_closure_mapping(final_closure, "ablation_summary"),
        "host_final_evidence_rows_summary": _extract_closure_mapping(
            final_closure,
            "host_final_evidence_rows_summary",
        ),
        "paper_facing_evidence_overview": _extract_closure_mapping(
            final_closure,
            "paper_facing_evidence_overview",
        ),
        "artifact_path_index": _extract_closure_mapping(
            final_closure,
            "artifact_path_index",
        ),
        "executable_sources": _extract_closure_mapping(
            final_closure,
            "executable_sources",
        ),
    }


def _extract_materials_mapping(materials_handoff: dict[str, Any], key: str) -> dict[str, Any]:
    payload = materials_handoff if isinstance(materials_handoff, dict) else {}
    value = payload.get(key, {})
    return value if isinstance(value, dict) else {}


def _extract_materials_list(materials_handoff: dict[str, Any], key: str) -> list[Any]:
    payload = materials_handoff if isinstance(materials_handoff, dict) else {}
    value = payload.get(key, [])
    return value if isinstance(value, list) else []


def _build_materials_context(materials_handoff: dict[str, Any]) -> dict[str, Any]:
    if not _is_supported_materials_handoff(materials_handoff):
        return {}
    return {
        "schema_version": str(materials_handoff.get("schema_version", "") or "").strip(),
        "initial_hypothesis": _extract_materials_mapping(
            materials_handoff,
            "initial_hypothesis",
        ),
        "final_hypothesis": _extract_materials_mapping(
            materials_handoff,
            "final_hypothesis",
        ),
        "stage_records": _extract_materials_list(materials_handoff, "stage_records"),
        "stage_materials_summary": _extract_materials_mapping(
            materials_handoff,
            "stage_materials_summary",
        ),
        "appendix_hypothesis_diff_summary": _extract_materials_list(
            materials_handoff,
            "appendix_hypothesis_diff_summary",
        ),
        "executed_parameter_summary": _extract_materials_mapping(
            materials_handoff,
            "executed_parameter_summary",
        ),
        "final_result_summary": _extract_materials_mapping(
            materials_handoff,
            "final_result_summary",
        ),
        "stage_metrics_summary": _extract_materials_mapping(
            materials_handoff,
            "stage_metrics_summary",
        ),
        "stage4_exploration_summary": _extract_materials_mapping(
            materials_handoff,
            "stage4_exploration_summary",
        ),
        "ablation_summary": _extract_materials_mapping(
            materials_handoff,
            "ablation_summary",
        ),
        "stage_summary_rows": _extract_materials_list(
            materials_handoff,
            "stage_summary_rows",
        ),
        "parameter_rows": _extract_materials_list(materials_handoff, "parameter_rows"),
        "ablation_rows": _extract_materials_list(materials_handoff, "ablation_rows"),
        "host_final_evidence_rows_summary": _extract_materials_mapping(
            materials_handoff,
            "host_final_evidence_rows_summary",
        ),
        "artifact_path_index": _extract_materials_mapping(
            materials_handoff,
            "artifact_path_index",
        ),
        "executable_source_index": _extract_materials_mapping(
            materials_handoff,
            "executable_source_index",
        ),
    }


def _extract_execution_context(experiment_results: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    stages = (
        experiment_results.get("stages", {})
        if isinstance(experiment_results.get("stages", {}), dict)
        else {}
    )
    execution = (
        stages.get("execution", {})
        if isinstance(stages.get("execution", {}), dict)
        else {}
    )
    artifacts = (
        execution.get("artifacts", {})
        if isinstance(execution.get("artifacts", {}), dict)
        else {}
    )
    return execution, artifacts


def _extract_closure_numeric_metrics(
    experiment_results: dict[str, Any],
) -> tuple[dict[str, float], dict[str, Any]]:
    final_closure = _extract_final_closure(experiment_results)
    if not isinstance(final_closure, dict):
        return {}, {}
    final_result_summary = (
        final_closure.get("final_result_summary", {})
        if isinstance(final_closure.get("final_result_summary", {}), dict)
        else {}
    )
    closure_metrics = (
        final_result_summary.get("metrics", {})
        if isinstance(final_result_summary.get("metrics", {}), dict)
        else {}
    )
    if not closure_metrics:
        return {}, {}
    flattened = _flatten_numeric_metrics(closure_metrics)
    return (
        {_clean_metric_name(key): value for key, value in flattened.items()},
        {"final_closure.final_result_summary.metrics": closure_metrics},
    )


def _collect_numeric_metrics(experiment_results: dict[str, Any]) -> tuple[dict[str, float], dict[str, Any]]:
    execution, artifacts = _extract_execution_context(experiment_results)
    collected: dict[str, float] = {}
    metric_sources: dict[str, Any] = {}

    closure_metrics, closure_sources = _extract_closure_numeric_metrics(
        experiment_results if isinstance(experiment_results, dict) else {}
    )
    if closure_metrics:
        collected.update(closure_metrics)
    if closure_sources:
        metric_sources.update(closure_sources)

    inline_metrics = artifacts.get("metrics", {})
    if isinstance(inline_metrics, dict):
        flattened_inline = _flatten_numeric_metrics(inline_metrics)
        for key, value in flattened_inline.items():
            collected.setdefault(_clean_metric_name(key), value)
        metric_sources.setdefault("inline_metrics", inline_metrics)

    for artifact_key in ("structured_metrics_json", "metrics_json"):
        path_text = str(artifacts.get(artifact_key, "") or "").strip()
        if not path_text:
            continue
        artifact_path = Path(path_text)
        if not artifact_path.exists():
            continue
        payload = _read_json(artifact_path)
        if not payload:
            continue
        metric_sources[artifact_key] = payload
        flattened_payload = _flatten_numeric_metrics(payload)
        for key, value in flattened_payload.items():
            normalized = _clean_metric_name(key)
            collected.setdefault(normalized, value)

    runtime_candidates = {
        "runtime_seconds": execution.get("runtime_seconds"),
        "peak_cuda_memory_allocated_mb": execution.get("peak_cuda_memory_allocated_mb"),
    }
    for key, value in runtime_candidates.items():
        if _is_number(value):
            collected.setdefault(key, float(value))

    return collected, metric_sources


def _build_metric_pairs(numeric_metrics: dict[str, float]) -> list[dict[str, Any]]:
    comparisons: list[dict[str, Any]] = []
    for metric_name, baseline_value in sorted(numeric_metrics.items()):
        if not metric_name.startswith("baseline_"):
            continue
        candidate_name = metric_name[len("baseline_") :]
        resolved_candidate_name = candidate_name
        if resolved_candidate_name not in numeric_metrics and resolved_candidate_name.startswith("single_"):
            shortened_candidate = resolved_candidate_name[len("single_") :]
            if shortened_candidate in numeric_metrics:
                resolved_candidate_name = shortened_candidate
        if resolved_candidate_name not in numeric_metrics:
            continue
        model_value = numeric_metrics[resolved_candidate_name]
        delta = model_value - baseline_value
        comparisons.append(
            {
                "metric_name": resolved_candidate_name,
                "baseline_metric_name": metric_name,
                "baseline_value": baseline_value,
                "model_value": model_value,
                "delta": delta,
            }
        )
    return comparisons


def _rank_display_metrics(numeric_metrics: dict[str, float], limit: int = 12) -> list[dict[str, Any]]:
    preferred_tokens = (
        "improvement",
        "rmsd",
        "accuracy",
        "f1",
        "auc",
        "loss",
        "runtime",
        "memory",
        "recall",
        "precision",
        "collapse",
    )

    def sort_key(item: tuple[str, float]) -> tuple[int, float, str]:
        name = item[0]
        lower_name = name.lower()
        preferred_rank = 0
        for index, token in enumerate(preferred_tokens):
            if token in lower_name:
                preferred_rank = index
                break
        else:
            preferred_rank = len(preferred_tokens) + 1
        return (preferred_rank, -abs(float(item[1])), name)

    ranked = []
    for name, value in sorted(numeric_metrics.items(), key=sort_key):
        ranked.append({"name": name, "value": value})
        if len(ranked) >= limit:
            break
    return ranked


def _build_stage_summary_rows_from_closure(
    closure_context: dict[str, Any],
) -> list[dict[str, Any]]:
    context = closure_context if isinstance(closure_context, dict) else {}
    stage_metrics_summary = (
        context.get("stage_metrics_summary", {})
        if isinstance(context.get("stage_metrics_summary", {}), dict)
        else {}
    )
    rows: list[dict[str, Any]] = []
    for stage_name, summary in stage_metrics_summary.items():
        if not isinstance(summary, dict):
            continue
        rows.append(
            {
                "stage_name": str(stage_name or "").strip(),
                "entry_hypothesis": "",
                "exit_hypothesis": "",
                "faithfulness_status": "",
                "final_status": str(summary.get("final_status", "") or "").strip(),
                "key_metrics": (
                    summary.get("key_metrics", {})
                    if isinstance(summary.get("key_metrics", {}), dict)
                    else {}
                ),
                "artifact_paths": (
                    summary.get("artifact_paths", {})
                    if isinstance(summary.get("artifact_paths", {}), dict)
                    else {}
                ),
            }
        )
    return rows


def _build_parameter_rows_from_summary(summary_payload: dict[str, Any]) -> list[dict[str, Any]]:
    payload = summary_payload if isinstance(summary_payload, dict) else {}
    parameters = (
        payload.get("parameters", [])
        if isinstance(payload.get("parameters", []), list)
        else []
    )
    rows: list[dict[str, Any]] = []
    for index, item in enumerate(parameters):
        if not isinstance(item, dict):
            continue
        rows.append(
            {
                "row_index": index,
                "name": str(item.get("name", "") or "").strip(),
                "value": str(item.get("value", "") or "").strip(),
                "evidence": str(item.get("evidence", "") or "").strip(),
                "notes": str(item.get("notes", "") or "").strip(),
            }
        )
    return rows


def _build_ablation_rows_from_summary(ablation_summary: dict[str, Any]) -> list[dict[str, Any]]:
    payload = ablation_summary if isinstance(ablation_summary, dict) else {}
    table = (
        payload.get("ablation_table", [])
        if isinstance(payload.get("ablation_table", []), list)
        else []
    )
    rows: list[dict[str, Any]] = []
    for index, item in enumerate(table):
        if not isinstance(item, dict):
            continue
        normalized = dict(item)
        normalized["row_index"] = index
        normalized["component"] = str(normalized.get("component", "") or "").strip()
        normalized["cohort"] = str(normalized.get("cohort", "") or "").strip()
        normalized["comparison"] = str(normalized.get("comparison", "") or "").strip()
        normalized["variant"] = str(normalized.get("variant", "") or "").strip()
        normalized["notes"] = str(normalized.get("notes", "") or "").strip()
        normalized["ablation_name"] = (
            normalized.get("component")
            or normalized.get("variant")
            or str(normalized.get("name", "") or "").strip()
            or f"ablation_{index + 1}"
        )
        rows.append(normalized)
    return rows


def _resolve_stage_summary_rows(
    *,
    closure_context: dict[str, Any],
    materials_context: dict[str, Any],
) -> list[dict[str, Any]]:
    rows = (
        materials_context.get("stage_summary_rows", [])
        if isinstance(materials_context.get("stage_summary_rows", []), list)
        else []
    )
    return rows or _build_stage_summary_rows_from_closure(closure_context)


def _resolve_parameter_rows(
    *,
    closure_context: dict[str, Any],
    materials_context: dict[str, Any],
) -> list[dict[str, Any]]:
    rows = (
        materials_context.get("parameter_rows", [])
        if isinstance(materials_context.get("parameter_rows", []), list)
        else []
    )
    if rows:
        return rows
    return _build_parameter_rows_from_summary(
        closure_context.get("executed_parameter_summary", {})
        if isinstance(closure_context.get("executed_parameter_summary", {}), dict)
        else {}
    )


def _resolve_ablation_rows(
    *,
    closure_context: dict[str, Any],
    materials_context: dict[str, Any],
) -> list[dict[str, Any]]:
    rows = (
        materials_context.get("ablation_rows", [])
        if isinstance(materials_context.get("ablation_rows", []), list)
        else []
    )
    if rows:
        return rows
    return _build_ablation_rows_from_summary(
        closure_context.get("ablation_summary", {})
        if isinstance(closure_context.get("ablation_summary", {}), dict)
        else {}
    )


def _render_key_findings(
    experiment_results: dict[str, Any],
    *,
    closure_context: dict[str, Any] | None = None,
) -> list[str]:
    key_findings = experiment_results.get("key_findings", [])
    rendered: list[str] = []
    seen: set[str] = set()

    def append_candidate(value: Any) -> None:
        text = str(value or "").strip()
        if not text or text in seen:
            return
        seen.add(text)
        rendered.append(text)

    if isinstance(key_findings, list):
        for item in key_findings:
            append_candidate(item)

    context = closure_context if isinstance(closure_context, dict) else {}
    stage4_summary = (
        context.get("stage4_exploration_summary", {})
        if isinstance(context.get("stage4_exploration_summary", {}), dict)
        else {}
    )
    novelty_note = (
        stage4_summary.get("novelty_note", {})
        if isinstance(stage4_summary.get("novelty_note", {}), dict)
        else {}
    )
    append_candidate(novelty_note.get("summary", ""))
    append_candidate(stage4_summary.get("report_insight", ""))
    multi_dataset_validation = (
        stage4_summary.get("multi_dataset_validation", [])
        if isinstance(stage4_summary.get("multi_dataset_validation", []), list)
        else []
    )
    if multi_dataset_validation:
        append_candidate(
            f"Multi-dataset validation exported for {len(multi_dataset_validation)} dataset(s)."
        )

    ablation_summary = (
        context.get("ablation_summary", {})
        if isinstance(context.get("ablation_summary", {}), dict)
        else {}
    )
    fairness_check = (
        ablation_summary.get("controlled_fairness_check", {})
        if isinstance(ablation_summary.get("controlled_fairness_check", {}), dict)
        else {}
    )
    append_candidate(fairness_check.get("summary", ""))

    final_result_summary = (
        context.get("final_result_summary", {})
        if isinstance(context.get("final_result_summary", {}), dict)
        else {}
    )
    observed_device = str(final_result_summary.get("observed_device", "") or "").strip()
    if observed_device:
        append_candidate(f"Final closure recorded execution on {observed_device}.")

    for item in rendered[:8]:
        text = str(item or "").strip()
        if text:
            continue
    return rendered[:8]


def _coerce_mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _coerce_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _first_nonempty_mapping(*payloads: Any) -> dict[str, Any]:
    for payload in payloads:
        if isinstance(payload, dict) and payload:
            return payload
    return {}


def _merge_preferred_mappings(*payloads: Any) -> dict[str, Any]:
    merged: dict[str, Any] = {}
    for payload in payloads:
        if not isinstance(payload, dict):
            continue
        for key, value in payload.items():
            if key not in merged or merged.get(key) in ({}, [], "", None):
                merged[key] = value
                continue
            if isinstance(value, dict) and isinstance(merged.get(key), dict):
                merged[key] = _merge_preferred_mappings(
                    merged.get(key, {}),
                    value,
                )
    return merged


def _truncate_sentence(value: str, limit: int = 220) -> str:
    text = re.sub(r"\s+", " ", str(value or "").strip())
    if not text:
        return ""
    if len(text) <= limit:
        return text
    return text[: limit - 3].rstrip() + "..."


def _plain_text_from_markdown(value: str) -> str:
    text = str(value or "")
    text = re.sub(r"\[(.*?)\]\((.*?)\)", r"\1", text)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"\1", text)
    text = re.sub(r"__([^_]+)__", r"\1", text)
    text = re.sub(r"^\s*#+\s*", "", text, flags=re.MULTILINE)
    text = re.sub(r"^\s*[-*]\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _split_plain_paragraphs(value: str) -> list[str]:
    chunks = re.split(r"\n\s*\n", str(value or "").replace("\r\n", "\n"))
    paragraphs: list[str] = []
    for chunk in chunks:
        plain = _plain_text_from_markdown(chunk)
        if plain:
            paragraphs.append(plain)
    return paragraphs


def _extract_hypothesis_section(markdown_text: str, heading: str) -> str:
    pattern = rf"\*\*{re.escape(heading)}\*\*\s*(.*?)(?=\n\s*\*\*[^*]+\*\*|\Z)"
    match = re.search(pattern, str(markdown_text or ""), re.DOTALL)
    if not match:
        return ""
    return _plain_text_from_markdown(match.group(1))


def _first_sentence(value: str) -> str:
    text = _plain_text_from_markdown(value)
    if not text:
        return ""
    match = re.match(r"(.+?[.!?])(?:\s|$)", text)
    if match:
        return match.group(1).strip()
    return text


def _contains_cjk(value: str) -> bool:
    return bool(
        re.search(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]", str(value or ""))
    )


def _clean_domain_text_list(value: Any) -> list[str]:
    if isinstance(value, str):
        raw_items = re.split(r"[,\n;]+", value)
    elif isinstance(value, list):
        raw_items = value
    else:
        raw_items = []
    cleaned: list[str] = []
    for item in raw_items:
        text = str(item or "").strip()
        if text and text not in cleaned:
            cleaned.append(text)
    return cleaned


def _normalize_domain_metadata(
    *,
    domain: str,
    domain_metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload = domain_metadata if isinstance(domain_metadata, dict) else {}
    domain_key = str(
        payload.get("domain_key", "") or payload.get("domain", "") or domain or "unknown"
    ).strip() or "unknown"
    raw_context = payload.get("domain_context", {})
    domain_context = raw_context if isinstance(raw_context, dict) else {}
    domain_name = str(
        domain_context.get("name", "") or domain_key.replace("_", " ") or "unknown"
    ).strip()
    return {
        "domain": str(domain or domain_key or "unknown").strip() or "unknown",
        "domain_key": domain_key,
        "domain_context": domain_context,
        "paper_adapter": (
            domain_context.get("paper_adapter", {})
            if isinstance(domain_context.get("paper_adapter", {}), dict)
            else {}
        ),
        "domain_name": domain_name,
        "domain_focus": str(domain_context.get("focus", "") or "").strip(),
        "domain_metrics": str(domain_context.get("metrics", "") or "").strip(),
        "domain_key_gaps": _clean_domain_text_list(domain_context.get("key_gaps", [])),
        "domain_keywords": _clean_domain_text_list(payload.get("domain_keywords", "")),
        "search_keywords": _clean_domain_text_list(payload.get("search_keywords", "")),
        "detected_language": str(payload.get("detected_language", "") or "Unknown").strip(),
    }


def _paper_adapter_config(payload: dict[str, Any] | None) -> dict[str, Any]:
    mapping = payload if isinstance(payload, dict) else {}
    domain_context = (
        mapping.get("domain_context", {})
        if isinstance(mapping.get("domain_context", {}), dict)
        else {}
    )
    paper_adapter = (
        domain_context.get("paper_adapter", {})
        if isinstance(domain_context.get("paper_adapter", {}), dict)
        else mapping.get("paper_adapter", {})
        if isinstance(mapping.get("paper_adapter", {}), dict)
        else {}
    )
    return paper_adapter if isinstance(paper_adapter, dict) else {}


def _paper_adapter_section(
    payload: dict[str, Any] | None,
    section_key: str,
) -> dict[str, Any]:
    paper_adapter = _paper_adapter_config(payload)
    section = (
        paper_adapter.get(section_key, {})
        if isinstance(paper_adapter.get(section_key, {}), dict)
        else {}
    )
    return section


def _hypothesis_seed_adapter_config(
    domain_metadata: dict[str, Any] | None,
) -> dict[str, Any]:
    payload = domain_metadata if isinstance(domain_metadata, dict) else {}
    config = _paper_adapter_section(payload, "hypothesis_seed")
    if isinstance(config, dict) and config:
        return config
    domain_key = str(
        payload.get("domain_key", "") or payload.get("domain", "") or ""
    ).strip().lower()
    if "protein" not in domain_key:
        return {}
    return {
        "model_tokens": ["esmfold"],
        "memory_tokens": ["local_geometric_memory", "local-geometric-memory"],
        "conditioning_tokens": ["pair-bias", "pair_bias"],
        "allow_fold_suffix_model_match": True,
        "claim_sentence_template": (
            "We adapt {model_name} with a local-geometric-memory retrieval branch "
            "and inject the retrieved context through a pair-bias path."
        ),
        "method_sentence_template": (
            "The method extends {model_name} with a local-geometric-memory retrieval "
            "branch that feeds the structural module through pair-bias conditioning."
        ),
        "intuition_sentence_template": (
            "The motivating intuition is that retrieval-grounded local geometric context "
            "can sharpen the backbone signal without replacing the underlying model."
        ),
    }


def _format_adapter_text(template: Any, **kwargs: Any) -> str:
    text = str(template or "").strip()
    if not text:
        return ""
    format_kwargs = {
        key: "" if value is None else str(value).strip()
        for key, value in kwargs.items()
    }
    try:
        return text.format(**format_kwargs).strip()
    except Exception:
        return text


def _domain_task_label(domain: str, domain_metadata: dict[str, Any] | None = None) -> str:
    metadata = _normalize_domain_metadata(domain=domain, domain_metadata=domain_metadata)
    domain_name = str(metadata.get("domain_name", "") or "").strip()
    if domain_name and domain_name.lower() not in {"unknown", "unknown domain"}:
        return domain_name
    clean_domain = str(
        metadata.get("domain_key", "") or metadata.get("domain", "") or "unknown"
    ).strip()
    return clean_domain.replace("_", " ")


def _fallback_claim_sentence(
    goal: str,
    hypothesis: str,
    domain: str,
    domain_metadata: dict[str, Any] | None = None,
) -> str:
    del hypothesis
    task_label = _domain_task_label(domain, domain_metadata)
    metadata = _normalize_domain_metadata(domain=domain, domain_metadata=domain_metadata)
    focus = str(metadata.get("domain_focus", "") or "").strip()
    if focus:
        return (
            f"We test whether a targeted intervention can improve {task_label.lower()} "
            f"under controlled evaluation, with particular emphasis on {focus.lower()}."
        )
    return (
        f"The paper-facing hypothesis investigates whether a targeted intervention "
        f"can improve performance on the {task_label} task."
    )


def _fallback_method_sentence(
    goal: str,
    hypothesis: str,
    domain: str,
    domain_metadata: dict[str, Any] | None = None,
) -> str:
    del goal, hypothesis
    task_label = _domain_task_label(domain, domain_metadata)
    return (
        f"The method section should describe the proposed intervention as a "
        f"controlled modification of the established baseline path for {task_label.lower()}."
    )


def _fallback_intuition_sentence(
    goal: str,
    hypothesis: str,
    domain: str,
    domain_metadata: dict[str, Any] | None = None,
) -> str:
    del goal, hypothesis
    task_label = _domain_task_label(domain, domain_metadata)
    metadata = _normalize_domain_metadata(domain=domain, domain_metadata=domain_metadata)
    key_gaps = metadata.get("domain_key_gaps", [])
    if key_gaps:
        return (
            f"The motivating intuition is that the proposed intervention may help "
            f"address {task_label.lower()} by improving robustness on domain-critical gaps such as {key_gaps[0].lower()}."
        )
    return (
        f"The motivating intuition is that the proposed intervention should capture "
        f"information that the fixed baseline misses while preserving the existing backbone for {task_label.lower()}."
    )


def _mixed_language_hypothesis_override_sentences(
    *,
    hypothesis: str,
    domain: str,
    domain_metadata: dict[str, Any] | None = None,
) -> tuple[str, str, str] | None:
    hypothesis_text = str(hypothesis or "")
    if not _contains_cjk(hypothesis_text):
        return None
    mixed_ascii_tokens = {
        token.strip("_- ").lower(): token
        for token in re.findall(r"[A-Za-z][A-Za-z0-9_\-]{2,}", hypothesis_text)
    }
    if not mixed_ascii_tokens:
        return None

    adapter = _hypothesis_seed_adapter_config(domain_metadata)
    if not adapter:
        return None

    model_token_candidates = [
        str(item or "").strip().lower()
        for item in _clean_domain_text_list(adapter.get("model_tokens", []))
        if str(item or "").strip()
    ]
    local_memory_tokens = [
        str(item or "").strip().lower()
        for item in _clean_domain_text_list(adapter.get("memory_tokens", []))
        if str(item or "").strip()
    ]
    pair_bias_tokens = [
        str(item or "").strip().lower()
        for item in _clean_domain_text_list(adapter.get("conditioning_tokens", []))
        if str(item or "").strip()
    ]
    allow_fold_suffix_model_match = bool(
        adapter.get("allow_fold_suffix_model_match", False)
    )

    model_name = ""
    for token in model_token_candidates:
        if token in mixed_ascii_tokens:
            model_name = mixed_ascii_tokens[token]
            break
    if not model_name and allow_fold_suffix_model_match:
        for normalized, original in mixed_ascii_tokens.items():
            if normalized.endswith("fold"):
                model_name = original
                break

    has_local_memory = any(token in mixed_ascii_tokens for token in local_memory_tokens)
    has_pair_bias = any(token in mixed_ascii_tokens for token in pair_bias_tokens)
    if not (model_name and has_local_memory and has_pair_bias):
        return None

    claim_sentence = _format_adapter_text(
        adapter.get("claim_sentence_template", ""),
        model_name=model_name,
    )
    method_sentence = _format_adapter_text(
        adapter.get("method_sentence_template", ""),
        model_name=model_name,
    )
    intuition_sentence = _format_adapter_text(
        adapter.get("intuition_sentence_template", ""),
        model_name=model_name,
    )
    if not (claim_sentence and method_sentence and intuition_sentence):
        return None
    return claim_sentence, method_sentence, intuition_sentence


def _derive_paper_safe_hypothesis_sentences(
    *,
    goal: str,
    hypothesis: str,
    domain: str,
    domain_metadata: dict[str, Any] | None = None,
) -> tuple[str, str, str]:
    hypothesis_paragraphs = _split_plain_paragraphs(hypothesis)
    core_claim = _extract_hypothesis_section(hypothesis, "Core Innovation") or (
        hypothesis_paragraphs[0] if hypothesis_paragraphs else ""
    )
    specific_method = _extract_hypothesis_section(hypothesis, "Specific Method")
    scientific_intuition = ""
    inline_intuition_match = re.search(
        r"Scientific Intuition:\s*(.+?)(?=\*\*|$)",
        str(hypothesis or ""),
        re.DOTALL,
    )
    if inline_intuition_match:
        scientific_intuition = _plain_text_from_markdown(
            inline_intuition_match.group(1)
        )
    if not scientific_intuition:
        scientific_intuition = _extract_hypothesis_section(
            hypothesis, "Scientific Intuition"
        )

    claim_sentence = _truncate_sentence(_first_sentence(core_claim), limit=260)
    method_sentence = (
        _truncate_sentence(_first_sentence(specific_method), limit=260)
        or claim_sentence
    )
    intuition_sentence = _truncate_sentence(
        _first_sentence(scientific_intuition), limit=240
    )

    override_sentences = _mixed_language_hypothesis_override_sentences(
        hypothesis=hypothesis,
        domain=domain,
        domain_metadata=domain_metadata,
    )
    if override_sentences:
        claim_sentence, method_sentence, intuition_sentence = override_sentences

    if not claim_sentence or _contains_cjk(claim_sentence):
        claim_sentence = _fallback_claim_sentence(
            goal,
            hypothesis,
            domain,
            domain_metadata=domain_metadata,
        )
    if not method_sentence or _contains_cjk(method_sentence):
        method_sentence = _fallback_method_sentence(
            goal,
            hypothesis,
            domain,
            domain_metadata=domain_metadata,
        )
    if not intuition_sentence or _contains_cjk(intuition_sentence):
        intuition_sentence = _fallback_intuition_sentence(
            goal,
            hypothesis,
            domain,
            domain_metadata=domain_metadata,
        )

    return claim_sentence, method_sentence, intuition_sentence


INTERNAL_PIPELINE_PHRASES = (
    "this package",
    "multimodal paper pipeline",
    "structured experiment outputs",
    "writeup inputs",
    "host recommendation",
    "proceed_to_paper_generation",
    "codex execution was attempted",
    "artifact paths",
    "downstream writeup stage",
)


def _contains_internal_pipeline_language(value: str) -> bool:
    lowered = str(value or "").strip().lower()
    return any(phrase in lowered for phrase in INTERNAL_PIPELINE_PHRASES)


REFERENCE_STORY_PRIORITY: tuple[tuple[str, tuple[str, ...], int], ...] = (
    ("alphafold_multimer", ("alphafold-multimer", "alphafold multimer"), 16),
    ("alphafold", ("alphafold",), 40),
    ("rosettafold", ("rosettafold", "three-track neural network"), 38),
    ("psipred", ("psipred",), 34),
    ("phyre", ("phyre",), 30),
    ("equifold", ("equifold",), 20),
    ("bioemu", ("bioemu",), 18),
)
REFERENCE_STORY_ORDER = (
    "alphafold",
    "rosettafold",
    "psipred",
    "phyre",
    "equifold",
    "bioemu",
    "alphafold_multimer",
)
REFERENCE_STORY_LABELS = {
    "alphafold": "AlphaFold",
    "rosettafold": "RoseTTAFold",
    "psipred": "PSIPRED",
    "phyre": "Phyre",
    "equifold": "EquiFold",
    "bioemu": "BioEmu",
    "alphafold_multimer": "AlphaFold-Multimer",
}
PROTEIN_GENERIC_REFERENCE_TITLES = {
    "protein structure prediction",
    "protein structure prediction methods.",
}
PROTEIN_REFERENCE_KEYWORD_BONUS_PATTERNS = (
    "alphafold",
    "rosetta",
    "psipred",
    "phyre",
    "equifold",
    "protein structure",
)


def _reference_adapter_config(domain_metadata: dict[str, Any] | None) -> dict[str, Any]:
    payload = domain_metadata if isinstance(domain_metadata, dict) else {}
    config = _paper_adapter_section(payload, "references")
    return config if isinstance(config, dict) else {}


def _use_default_protein_reference_story(
    domain_metadata: dict[str, Any] | None,
) -> bool:
    payload = domain_metadata if isinstance(domain_metadata, dict) else {}
    adapter = _reference_adapter_config(payload)
    explicit = adapter.get("use_default_story_priority")
    if isinstance(explicit, bool):
        return explicit
    if any(
        key in adapter
        for key in (
            "story_priority",
            "story_order",
            "story_labels",
            "keyword_bonus_patterns",
            "generic_title_filters",
        )
    ):
        return False
    domain_key = str(
        payload.get("domain_key", "") or payload.get("domain", "") or ""
    ).strip().lower()
    return "protein" in domain_key


def _normalized_reference_story_priority(
    domain_metadata: dict[str, Any] | None,
) -> tuple[tuple[str, tuple[str, ...], int], ...]:
    payload = domain_metadata if isinstance(domain_metadata, dict) else {}
    adapter = _reference_adapter_config(payload)
    configured = adapter.get("story_priority", [])
    rows: list[tuple[str, tuple[str, ...], int]] = []
    if isinstance(configured, list):
        for item in configured:
            if not isinstance(item, dict):
                continue
            tag = str(item.get("tag", "") or "").strip().lower()
            patterns = tuple(
                str(pattern or "").strip().lower()
                for pattern in _clean_domain_text_list(item.get("patterns", []))
                if str(pattern or "").strip()
            )
            if not tag or not patterns:
                continue
            try:
                bonus = int(item.get("bonus", 0) or 0)
            except (TypeError, ValueError):
                bonus = 0
            rows.append((tag, patterns, bonus))
    if rows:
        return tuple(rows)
    if _use_default_protein_reference_story(payload):
        return REFERENCE_STORY_PRIORITY
    return ()


def _reference_story_order(
    domain_metadata: dict[str, Any] | None,
) -> tuple[str, ...]:
    payload = domain_metadata if isinstance(domain_metadata, dict) else {}
    adapter = _reference_adapter_config(payload)
    configured = tuple(
        str(item or "").strip().lower()
        for item in _clean_domain_text_list(adapter.get("story_order", []))
        if str(item or "").strip()
    )
    if configured:
        return configured
    configured_priority = (
        adapter.get("story_priority", [])
        if isinstance(adapter.get("story_priority", []), list)
        else []
    )
    if _use_default_protein_reference_story(payload) and not configured_priority:
        return REFERENCE_STORY_ORDER
    priority = _normalized_reference_story_priority(payload)
    if priority:
        return tuple(tag for tag, _, _ in priority)
    return ()


def _reference_story_labels(
    domain_metadata: dict[str, Any] | None,
) -> dict[str, str]:
    payload = domain_metadata if isinstance(domain_metadata, dict) else {}
    labels = dict(REFERENCE_STORY_LABELS) if _use_default_protein_reference_story(payload) else {}
    adapter = _reference_adapter_config(payload)
    configured = (
        adapter.get("story_labels", {})
        if isinstance(adapter.get("story_labels", {}), dict)
        else {}
    )
    for key, value in configured.items():
        normalized_key = str(key or "").strip().lower()
        label = str(value or "").strip()
        if normalized_key and label:
            labels[normalized_key] = label
    for item in (
        adapter.get("story_priority", [])
        if isinstance(adapter.get("story_priority", []), list)
        else []
    ):
        if not isinstance(item, dict):
            continue
        normalized_key = str(item.get("tag", "") or "").strip().lower()
        label = str(item.get("label", "") or "").strip()
        if normalized_key and label and normalized_key not in labels:
            labels[normalized_key] = label
    return labels


def _reference_keyword_bonus_patterns(
    domain_metadata: dict[str, Any] | None,
) -> tuple[str, ...]:
    payload = domain_metadata if isinstance(domain_metadata, dict) else {}
    adapter = _reference_adapter_config(payload)
    configured = tuple(
        str(item or "").strip().lower()
        for item in _clean_domain_text_list(adapter.get("keyword_bonus_patterns", []))
        if str(item or "").strip()
    )
    if configured:
        return configured
    if _use_default_protein_reference_story(payload):
        return PROTEIN_REFERENCE_KEYWORD_BONUS_PATTERNS
    return ()


def _generic_reference_title_filters(
    domain_metadata: dict[str, Any] | None,
) -> set[str]:
    payload = domain_metadata if isinstance(domain_metadata, dict) else {}
    adapter = _reference_adapter_config(payload)
    configured = {
        str(item or "").strip().lower()
        for item in _clean_domain_text_list(adapter.get("generic_title_filters", []))
        if str(item or "").strip()
    }
    if configured:
        return configured
    if _use_default_protein_reference_story(payload):
        return set(PROTEIN_GENERIC_REFERENCE_TITLES)
    return set()


def _reference_story_tag(
    candidate: dict[str, Any],
    *,
    domain_metadata: dict[str, Any] | None = None,
) -> str:
    if not isinstance(candidate, dict):
        return ""
    haystack = " ".join(
        [
            str(candidate.get("title", "") or ""),
            str(candidate.get("venue", "") or ""),
        ]
    ).lower()
    for tag, patterns, _ in _normalized_reference_story_priority(domain_metadata):
        if any(pattern in haystack for pattern in patterns):
            return tag
    return ""


def _reference_story_bonus(
    candidate: dict[str, Any],
    *,
    domain_metadata: dict[str, Any] | None = None,
) -> int:
    tag = _reference_story_tag(candidate, domain_metadata=domain_metadata)
    for known_tag, _, bonus in _normalized_reference_story_priority(domain_metadata):
        if tag == known_tag:
            return bonus
    return 0


def _looks_generic_reference(
    candidate: dict[str, Any],
    *,
    domain_metadata: dict[str, Any] | None = None,
) -> bool:
    if not isinstance(candidate, dict):
        return True
    title = str(candidate.get("title", "") or "").strip().lower()
    venue = str(candidate.get("venue", "") or "").strip().lower()
    publication_types = (
        candidate.get("publication_types", [])
        if isinstance(candidate.get("publication_types", []), list)
        else []
    )
    if title.endswith("-"):
        return True
    if title in _generic_reference_title_filters(domain_metadata):
        return True
    if "springerreference" in venue:
        return True
    if "book-chapter" in publication_types and "alphafold" not in title:
        return True
    return False


def _reference_story_label(
    candidate: dict[str, Any],
    *,
    domain_metadata: dict[str, Any] | None = None,
) -> str:
    tag = _reference_story_tag(candidate, domain_metadata=domain_metadata)
    labels = _reference_story_labels(domain_metadata)
    if tag in labels:
        return labels[tag]
    return str(candidate.get("title", "Untitled")).strip()


def _story_order_reference_candidates(
    reference_candidates: list[dict[str, Any]],
    *,
    domain_metadata: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    candidates = [item for item in reference_candidates if isinstance(item, dict)]
    if not candidates:
        return []
    ordered: list[dict[str, Any]] = []
    used_keys: set[str] = set()
    for tag in _reference_story_order(domain_metadata):
        tagged = [
            item
            for item in candidates
            if _reference_story_tag(item, domain_metadata=domain_metadata) == tag
            and str(item.get("cite_key", "") or "").strip() not in used_keys
        ]
        if not tagged:
            continue
        best = max(
            tagged,
            key=lambda item: (
                int(item.get("citation_count", 0) or 0),
                int(item.get("year", 0) or 0),
                float(item.get("relevance_score", 0.0) or 0.0),
            ),
        )
        ordered.append(best)
        used_keys.add(str(best.get("cite_key", "") or "").strip())
    for candidate in candidates:
        cite_key = str(candidate.get("cite_key", "") or "").strip()
        if cite_key in used_keys:
            continue
        ordered.append(candidate)
        used_keys.add(cite_key)
    return ordered


def _filter_paper_facing_key_findings(key_findings: list[str]) -> list[str]:
    filtered: list[str] = []
    for item in key_findings or []:
        text = _truncate_sentence(_plain_text_from_markdown(str(item or "")), limit=180)
        if not text or _contains_internal_pipeline_language(text):
            continue
        filtered.append(text)
    return filtered or [
        _truncate_sentence(_plain_text_from_markdown(str(item or "")), limit=180)
        for item in (key_findings or [])
        if _truncate_sentence(_plain_text_from_markdown(str(item or "")), limit=180)
    ][:3]


def _extract_literature_stage_payload(
    experiment_results: dict[str, Any],
) -> dict[str, Any]:
    results = experiment_results if isinstance(experiment_results, dict) else {}
    stages = results.get("stages", {}) if isinstance(results.get("stages", {}), dict) else {}
    literature = stages.get("literature", {})
    return literature if isinstance(literature, dict) else {}


def _reference_identity_key(candidate: dict[str, Any]) -> str:
    doi = str(candidate.get("doi", "") or "").strip().lower()
    if doi:
        return f"doi:{doi}"
    title = _plain_text_from_markdown(str(candidate.get("title", "") or "")).lower()
    year = str(candidate.get("year", "") or "").strip()
    return f"title:{title}:{year}"


def _normalize_reference_candidate(candidate: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(candidate, dict):
        return {}
    title = _plain_text_from_markdown(str(candidate.get("title", "") or "").strip())
    if not title:
        return {}
    normalized = dict(candidate)
    normalized["title"] = title
    authors = candidate.get("authors") or []
    if not isinstance(authors, list):
        authors = [str(authors)]
    normalized["authors"] = [str(author).strip() for author in authors if str(author).strip()]
    normalized["year"] = int(candidate.get("year", 0) or 0) if str(candidate.get("year", "")).strip() else 0
    normalized["venue"] = str(candidate.get("venue") or candidate.get("journal") or candidate.get("source") or "").strip()
    normalized["doi"] = str(candidate.get("doi", "") or "").strip()
    normalized["url"] = str(candidate.get("url") or candidate.get("open_access_pdf") or "").strip()
    publication_types = candidate.get("publication_types") or []
    if not isinstance(publication_types, list):
        publication_types = [str(publication_types)]
    normalized["publication_types"] = [
        str(item).strip().lower() for item in publication_types if str(item).strip()
    ]
    normalized["cite_key"] = _build_cite_key(normalized)
    normalized["bibtex"] = _synthesize_bibtex_entry(normalized)
    normalized["relevance_score"] = float(candidate.get("relevance_score", 0.0) or 0.0)
    normalized["domain_keyword_score"] = float(candidate.get("domain_keyword_score", 0.0) or 0.0)
    normalized["citation_count"] = int(
        candidate.get("citation_count") or candidate.get("citations", 0) or 0
    )
    normalized["relevance_reason"] = _truncate_sentence(
        str(candidate.get("relevance_reason", "") or "").strip(),
        limit=180,
    )
    return normalized


def _compact_reference_candidate(candidate: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(candidate, dict):
        return {}
    return {
        "cite_key": str(candidate.get("cite_key", "") or "").strip(),
        "title": str(candidate.get("title", "") or "").strip(),
        "authors": (
            candidate.get("authors", [])
            if isinstance(candidate.get("authors", []), list)
            else []
        ),
        "venue": str(candidate.get("venue", "") or "").strip(),
        "year": candidate.get("year", 0),
        "doi": str(candidate.get("doi", "") or "").strip(),
        "url": str(candidate.get("url", "") or "").strip(),
        "relevance_reason": str(candidate.get("relevance_reason", "") or "").strip(),
        "bibtex": str(candidate.get("bibtex", "") or "").strip(),
    }


def _collect_reference_candidates(
    experiment_results: dict[str, Any],
    *,
    limit: int = 8,
    domain_metadata: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    literature_stage = _extract_literature_stage_payload(experiment_results)
    extraction_db = (
        literature_stage.get("extraction_db", {})
        if isinstance(literature_stage.get("extraction_db", {}), dict)
        else {}
    )
    detailed_extractions = (
        extraction_db.get("detailed_extractions", [])
        if isinstance(extraction_db.get("detailed_extractions", []), list)
        else []
    )
    normalized_candidates: list[dict[str, Any]] = []
    for candidate in detailed_extractions:
        normalized = _normalize_reference_candidate(candidate)
        if normalized:
            if int(normalized.get("year", 0) or 0) <= 0:
                continue
            authors = (
                normalized.get("authors", [])
                if isinstance(normalized.get("authors", []), list)
                else []
            )
            if not authors and not str(normalized.get("doi", "") or "").strip():
                continue
            if str(normalized.get("venue", "") or "").strip().lower() == "n/a":
                continue
            if _looks_generic_reference(
                normalized,
                domain_metadata=domain_metadata,
            ):
                continue
            normalized_candidates.append(normalized)

    seen: set[str] = set()
    deduped: list[dict[str, Any]] = []
    for candidate in normalized_candidates:
        identity = _reference_identity_key(candidate)
        if identity in seen:
            continue
        seen.add(identity)
        deduped.append(candidate)

    keyword_bonus_patterns = _reference_keyword_bonus_patterns(domain_metadata)
    keyword_bonus_value = float(
        _reference_adapter_config(domain_metadata).get("keyword_bonus_value", 6.0)
        or 6.0
    )

    def sort_key(item: dict[str, Any]) -> tuple[float, float, int, int, str]:
        title = str(item.get("title", "") or "").lower()
        venue = str(item.get("venue", "") or "").lower()
        publication_types = item.get("publication_types", []) if isinstance(item.get("publication_types", []), list) else []
        citation_count = int(item.get("citation_count", 0) or 0)
        year = int(item.get("year", 0) or 0)
        quality_bonus = float(
            _reference_story_bonus(item, domain_metadata=domain_metadata)
        )
        if keyword_bonus_patterns and any(
            token in title for token in keyword_bonus_patterns
        ):
            quality_bonus += keyword_bonus_value
        if citation_count > 0:
            quality_bonus += min(citation_count, 5000) / 1000.0
        if year >= 2015:
            quality_bonus += 2.0
        elif year and year < 1990:
            quality_bonus -= 1.5
        if "book-chapter" in publication_types or "springerreference" in venue:
            quality_bonus -= 4.0
        if not str(item.get("doi", "") or "").strip():
            quality_bonus -= 1.0
        if not (item.get("authors", []) if isinstance(item.get("authors", []), list) else []):
            quality_bonus -= 2.5
        if title.endswith("-") or venue == "n/a" or year <= 0:
            quality_bonus -= 3.0
        return (
            -(float(item.get("relevance_score", 0.0) or 0.0) + quality_bonus),
            -float(item.get("domain_keyword_score", 0.0) or 0.0),
            -citation_count,
            -year,
            title,
        )

    selected = sorted(deduped, key=sort_key)[:limit]
    selected = _story_order_reference_candidates(
        selected,
        domain_metadata=domain_metadata,
    )
    return [_compact_reference_candidate(item) for item in selected]


def _human_join(items: list[str]) -> str:
    normalized = [str(item).strip() for item in items if str(item).strip()]
    if not normalized:
        return ""
    if len(normalized) == 1:
        return normalized[0]
    if len(normalized) == 2:
        return f"{normalized[0]} and {normalized[1]}"
    return ", ".join(normalized[:-1]) + f", and {normalized[-1]}"


def _build_reference_notes_markdown(reference_candidates: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    for candidate in reference_candidates[:8]:
        if not isinstance(candidate, dict):
            continue
        title = str(candidate.get("title", "") or "").strip()
        cite_key = str(candidate.get("cite_key", "") or "").strip()
        venue = str(candidate.get("venue", "") or "").strip()
        year = str(candidate.get("year", "") or "").strip()
        reason = str(candidate.get("relevance_reason", "") or "").strip()
        if not title or not cite_key:
            continue
        suffix = f" {venue}, {year}." if venue or year else "."
        line = f"- `{cite_key}`: {title}.{suffix}"
        if reason:
            line += f" Relevance: {reason}"
        lines.append(line)
    return "\n".join(lines).strip()


def _build_reference_seed_sentences(
    reference_candidates: list[dict[str, Any]],
    *,
    domain_metadata: dict[str, Any] | None = None,
) -> list[str]:
    if not reference_candidates:
        return []
    tagged_candidates = [
        candidate
        for candidate in reference_candidates
        if _reference_story_tag(candidate, domain_metadata=domain_metadata)
    ]
    top = tagged_candidates[:4] if tagged_candidates else reference_candidates[:4]
    cited_titles = [
        f"{_reference_story_label(candidate, domain_metadata=domain_metadata)} \\citep{{{candidate.get('cite_key', '')}}}"
        for candidate in top
        if str(candidate.get("cite_key", "") or "").strip()
    ]
    if not cited_titles:
        return []
    adapter = _reference_adapter_config(domain_metadata)
    use_protein_story_defaults = _use_default_protein_reference_story(domain_metadata)
    lead_template = str(
        adapter.get("lead_sentence_template", "") or ""
    ).strip()
    support_template = str(
        adapter.get("support_sentence_template", "") or ""
    ).strip()
    lines: list[str] = []
    if len(cited_titles) >= 2:
        if lead_template:
            lines.append(
                _format_adapter_text(
                    lead_template,
                    cited_refs=_human_join(cited_titles[:2]),
                )
            )
        elif use_protein_story_defaults:
            lines.append(
                "Recent end-to-end structure prediction advances are exemplified by "
                + _human_join(cited_titles[:2])
                + "."
            )
        else:
            lines.append(
                "Representative recent advances include "
                + _human_join(cited_titles[:2])
                + "."
            )
    else:
        lines.append("Representative prior work includes " + _human_join(cited_titles[:1]) + ".")
    if len(cited_titles) >= 4:
        if support_template:
            lines.append(
                _format_adapter_text(
                    support_template,
                    cited_refs=_human_join(cited_titles[2:4]),
                )
            )
        elif use_protein_story_defaults:
            lines.append(
                "Classical and server-style baselines that remain useful comparison anchors include "
                + _human_join(cited_titles[2:4])
                + "."
            )
        else:
            lines.append(
                "Additional relevant context comes from "
                + _human_join(cited_titles[2:4])
                + "."
            )
    elif len(cited_titles) > 2:
        lines.append("Additional context comes from " + _human_join(cited_titles[2:]) + ".")
    return lines


def _split_reference_candidates(
    reference_candidates: list[dict[str, Any]],
    *,
    primary_limit: int = 4,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    ordered = [item for item in reference_candidates if isinstance(item, dict)]
    if not ordered:
        return [], []
    primary = ordered[:primary_limit]
    secondary = ordered[primary_limit:]
    return primary, secondary


def _build_citation_candidates_payload(
    reference_candidates: list[dict[str, Any]],
    *,
    domain: str,
) -> dict[str, Any]:
    ordered = [item for item in reference_candidates if isinstance(item, dict)]
    primary_candidates, secondary_candidates = _split_reference_candidates(ordered)

    def _export_candidate(
        candidate: dict[str, Any],
        *,
        rank: int,
        tier: str,
    ) -> dict[str, Any]:
        compact = _compact_reference_candidate(candidate)
        citation_id = str(compact.get("cite_key", "") or "").strip() or f"citation_{rank}"
        return {
            "citation_id": citation_id,
            "cite_key": str(compact.get("cite_key", "") or "").strip(),
            "tier": str(tier or "").strip() or "secondary",
            "rank": int(rank),
            "title": str(compact.get("title", "") or "").strip(),
            "authors": (
                compact.get("authors", [])
                if isinstance(compact.get("authors", []), list)
                else []
            ),
            "venue": str(compact.get("venue", "") or "").strip(),
            "year": int(candidate.get("year", 0) or 0),
            "doi": str(compact.get("doi", "") or "").strip(),
            "url": str(compact.get("url", "") or "").strip(),
            "relevance_reason": str(compact.get("relevance_reason", "") or "").strip(),
            "bibtex": str(compact.get("bibtex", "") or "").strip(),
            "citation_count": int(candidate.get("citation_count", 0) or 0),
        }

    exported_candidates: list[dict[str, Any]] = []
    for rank, candidate in enumerate(primary_candidates, start=1):
        exported_candidates.append(
            _export_candidate(candidate, rank=rank, tier="primary")
        )
    for offset, candidate in enumerate(secondary_candidates, start=len(exported_candidates) + 1):
        exported_candidates.append(
            _export_candidate(candidate, rank=offset, tier="secondary")
        )

    primary_ids = [
        str(item.get("citation_id", "") or "").strip()
        for item in exported_candidates
        if str(item.get("tier", "") or "").strip() == "primary"
        and str(item.get("citation_id", "") or "").strip()
    ]
    secondary_ids = [
        str(item.get("citation_id", "") or "").strip()
        for item in exported_candidates
        if str(item.get("tier", "") or "").strip() == "secondary"
        and str(item.get("citation_id", "") or "").strip()
    ]

    return {
        "schema_version": CITATION_CANDIDATES_SCHEMA_VERSION,
        "domain": str(domain or "").strip(),
        "selection_policy": {
            "source": "multimodal_paper.reference_candidates",
            "primary_limit": 4,
            "ordering": "story_order_then_quality",
        },
        "primary_citation_ids": primary_ids,
        "secondary_citation_ids": secondary_ids,
        "candidate_count": len(exported_candidates),
        "candidates": exported_candidates,
    }


def _claim_id_list(claim_graph: dict[str, Any]) -> list[str]:
    claims = (
        claim_graph.get("claims", [])
        if isinstance(claim_graph.get("claims", []), list)
        else []
    )
    claim_ids: list[str] = []
    for claim in claims:
        if not isinstance(claim, dict):
            continue
        claim_id = str(claim.get("claim_id", "") or "").strip()
        if claim_id and claim_id not in claim_ids:
            claim_ids.append(claim_id)
    return claim_ids


def _figure_review_status_by_filename(figure_review: dict[str, Any]) -> dict[str, str]:
    rows = (
        figure_review.get("figure_reviews", [])
        if isinstance(figure_review.get("figure_reviews", []), list)
        else []
    )
    mapping: dict[str, str] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        filename = str(row.get("filename", "") or "").strip()
        review_status = str(row.get("review_status", "") or "").strip()
        if filename and review_status:
            mapping[filename] = review_status
    return mapping


def _figure_card_locations_for_artifact(artifact: dict[str, Any]) -> tuple[list[str], list[str]]:
    required_for_sections = [
        str(item or "").strip()
        for item in (
            artifact.get("required_for_sections", [])
            if isinstance(artifact.get("required_for_sections", []), list)
            else []
        )
        if str(item or "").strip()
    ]
    render_contract = (
        artifact.get("render_contract", {})
        if isinstance(artifact.get("render_contract", {}), dict)
        else {}
    )
    placement = str(artifact.get("placement", "") or "").strip()
    section_key = str(render_contract.get("section_key", "") or "").strip()
    allowed_locations = required_for_sections or [
        item for item in (section_key, placement) if item
    ]
    if not allowed_locations:
        role = str(render_contract.get("role", "") or "").strip()
        allowed_locations = ["appendix"] if role == "appendix" else ["experiments"]

    known_locations = list(SIX_SECTION_ORDER) + ["appendix"]
    forbidden_locations = [
        location for location in known_locations if location not in set(allowed_locations)
    ]
    return allowed_locations, forbidden_locations


def _build_figure_cards_payload(
    *,
    artifact_plan: dict[str, Any],
    claim_graph: dict[str, Any],
    figure_review: dict[str, Any],
    project_dir: Path,
) -> dict[str, Any]:
    artifacts = (
        artifact_plan.get("artifacts", [])
        if isinstance(artifact_plan.get("artifacts", []), list)
        else []
    )
    all_claim_ids = _claim_id_list(claim_graph)
    review_status_by_filename = _figure_review_status_by_filename(figure_review)
    figure_cards: list[dict[str, Any]] = []

    for artifact in artifacts:
        if not isinstance(artifact, dict):
            continue
        render_contract = (
            artifact.get("render_contract", {})
            if isinstance(artifact.get("render_contract", {}), dict)
            else {}
        )
        figure_id = str(
            render_contract.get("figure_id", "") or artifact.get("artifact_id", "") or ""
        ).strip()
        filename = str(render_contract.get("filename", "") or "").strip()
        if not figure_id or not filename:
            continue

        role = str(render_contract.get("role", "") or "").strip()
        figure_type = "appendix" if role == "appendix" else "main"
        allowed_locations, forbidden_locations = _figure_card_locations_for_artifact(artifact)
        allowed_claim_ids = [
            str(item or "").strip()
            for item in (
                artifact.get("claim_ids", [])
                if isinstance(artifact.get("claim_ids", []), list)
                else []
            )
            if str(item or "").strip()
        ]
        forbidden_claim_ids = [
            claim_id for claim_id in all_claim_ids if claim_id not in set(allowed_claim_ids)
        ]
        summary_requirements = [
            str(item or "").strip()
            for item in (
                artifact.get("summary_requirements", [])
                if isinstance(artifact.get("summary_requirements", []), list)
                else []
            )
            if str(item or "").strip()
        ]
        allowed_takeaways = _dedupe_compact_strings(
            [
                str(artifact.get("caption_intent", "") or "").strip(),
                *summary_requirements,
            ],
            limit=8,
        )
        forbidden_takeaways = _dedupe_compact_strings(
            [
                (
                    "Do not promote appendix-only evidence into the core main-text narrative."
                    if figure_type == "appendix"
                    else ""
                ),
                (
                    "Do not relocate this figure outside its allowed sections."
                    if forbidden_locations
                    else ""
                ),
                (
                    "Do not infer unsupported quantitative claims from this figure alone."
                    if not allowed_claim_ids
                    else ""
                ),
            ],
            limit=6,
        )
        figure_cards.append(
            {
                "schema_version": FIGURE_CARD_SCHEMA_VERSION,
                "figure_id": figure_id,
                "figure_path": str(project_dir / "figures" / filename),
                "figure_type": figure_type,
                "allowed_locations": allowed_locations,
                "forbidden_locations": forbidden_locations,
                "allowed_claim_ids": allowed_claim_ids,
                "forbidden_claim_ids": forbidden_claim_ids,
                "allowed_takeaways": allowed_takeaways,
                "forbidden_takeaways": forbidden_takeaways,
                "panel_structure": {
                    "artifact_type": str(artifact.get("artifact_type", "") or "").strip(),
                    "artifact_label": str(artifact.get("artifact_label", "") or "").strip(),
                    "filename": filename,
                    "style": str(render_contract.get("style", "") or "").strip(),
                    "role": role,
                    "section_key": str(render_contract.get("section_key", "") or "").strip(),
                    "row_source": str(render_contract.get("row_source", "") or "").strip(),
                    "table_columns": (
                        render_contract.get("columns", [])
                        if isinstance(render_contract.get("columns", []), list)
                        else artifact.get("table_columns", [])
                        if isinstance(artifact.get("table_columns", []), list)
                        else []
                    ),
                },
                "data_source_ids": [
                    str(item or "").strip()
                    for item in (
                        artifact.get("source_evidence_ids", [])
                        if isinstance(artifact.get("source_evidence_ids", []), list)
                        else []
                    )
                    if str(item or "").strip()
                ],
                "review_status": str(
                    review_status_by_filename.get(filename, "") or ""
                ).strip(),
            }
        )

    main_figure_card_ids = [
        str(card.get("figure_id", "") or "").strip()
        for card in figure_cards
        if str(card.get("figure_type", "") or "").strip() == "main"
    ]
    appendix_figure_card_ids = [
        str(card.get("figure_id", "") or "").strip()
        for card in figure_cards
        if str(card.get("figure_type", "") or "").strip() == "appendix"
    ]
    return {
        "schema_version": FIGURE_CARDS_MANIFEST_SCHEMA_VERSION,
        "figure_card_count": len(figure_cards),
        "main_figure_card_ids": main_figure_card_ids,
        "appendix_figure_card_ids": appendix_figure_card_ids,
        "figure_cards": figure_cards,
    }


def _evidence_priority_seed_entry(
    *,
    evidence_id: str,
    evidence_lookup: dict[str, dict[str, Any]],
    claim_ids: list[str],
    reason: str,
) -> dict[str, Any]:
    row = evidence_lookup.get(str(evidence_id or "").strip(), {})
    return {
        "evidence_id": str(evidence_id or "").strip(),
        "claim_ids": [
            str(item or "").strip()
            for item in claim_ids
            if str(item or "").strip()
        ],
        "recommended_usage": str(row.get("recommended_usage", "") or "").strip(),
        "source_section": str(row.get("source_section", "") or "").strip(),
        "reason": str(reason or "").strip(),
    }


def _build_evidence_priority_seed_payload(
    *,
    claim_graph: dict[str, Any],
    evidence_ledger: dict[str, Any],
) -> dict[str, Any]:
    claims = (
        claim_graph.get("claims", [])
        if isinstance(claim_graph.get("claims", []), list)
        else []
    )
    evidence_rows = (
        evidence_ledger.get("evidence_rows", [])
        if isinstance(evidence_ledger.get("evidence_rows", []), list)
        else []
    )
    evidence_lookup = _evidence_row_lookup(evidence_rows)
    must_use_by_default: list[dict[str, Any]] = []
    must_consider: list[dict[str, Any]] = []
    appendix_only: list[dict[str, Any]] = []
    do_not_use_as_support: list[dict[str, Any]] = []

    must_use_ids: set[str] = set()
    must_consider_ids: set[str] = set()
    appendix_only_ids: set[str] = set()
    blocked_ids: set[str] = set()

    for claim in claims:
        if not isinstance(claim, dict):
            continue
        claim_id = str(claim.get("claim_id", "") or "").strip()
        if not claim_id:
            continue
        supporting_evidence_ids = [
            str(item or "").strip()
            for item in (
                claim.get("supporting_evidence_ids", [])
                if isinstance(claim.get("supporting_evidence_ids", []), list)
                else []
            )
            if str(item or "").strip()
        ]
        for evidence_id in supporting_evidence_ids:
            row = evidence_lookup.get(evidence_id, {})
            if not isinstance(row, dict):
                continue
            if _evidence_row_supports_main_text_claim(row) and bool(
                claim.get("main_text_eligible", False)
            ):
                if evidence_id not in must_use_ids:
                    must_use_by_default.append(
                        _evidence_priority_seed_entry(
                            evidence_id=evidence_id,
                            evidence_lookup=evidence_lookup,
                            claim_ids=[claim_id],
                            reason="Supports a main-text-eligible paper-facing claim.",
                        )
                    )
                    must_use_ids.add(evidence_id)
            elif _evidence_row_supports_paper_facing_claim(row):
                if evidence_id not in appendix_only_ids:
                    appendix_only.append(
                        _evidence_priority_seed_entry(
                            evidence_id=evidence_id,
                            evidence_lookup=evidence_lookup,
                            claim_ids=[claim_id],
                            reason="Paper-facing evidence retained for appendix-only or non-main-text support.",
                        )
                    )
                    appendix_only_ids.add(evidence_id)
            if evidence_id not in must_consider_ids:
                must_consider.append(
                    _evidence_priority_seed_entry(
                        evidence_id=evidence_id,
                        evidence_lookup=evidence_lookup,
                        claim_ids=[claim_id],
                        reason="Referenced by the current claim graph and should be considered during paper drafting.",
                    )
                )
                must_consider_ids.add(evidence_id)

        for evidence_id in [
            str(item or "").strip()
            for item in (
                claim.get("counter_evidence_ids", [])
                if isinstance(claim.get("counter_evidence_ids", []), list)
                else []
            )
            if str(item or "").strip()
        ]:
            if evidence_id in blocked_ids:
                continue
            do_not_use_as_support.append(
                _evidence_priority_seed_entry(
                    evidence_id=evidence_id,
                    evidence_lookup=evidence_lookup,
                    claim_ids=[claim_id],
                    reason="Registered as counter-evidence and must not be used as positive support.",
                )
            )
            blocked_ids.add(evidence_id)

    for row in evidence_rows:
        if not isinstance(row, dict):
            continue
        evidence_id = str(row.get("evidence_id", "") or "").strip()
        if not evidence_id:
            continue
        if _evidence_row_promotion_status(row) == "rejected_for_claim" or bool(
            row.get("retain_for_diagnostics", False)
        ):
            if evidence_id not in blocked_ids:
                do_not_use_as_support.append(
                    _evidence_priority_seed_entry(
                        evidence_id=evidence_id,
                        evidence_lookup=evidence_lookup,
                        claim_ids=[],
                        reason="Retained only for diagnostics or explicitly rejected for claim support.",
                    )
                )
                blocked_ids.add(evidence_id)
        elif (
            _evidence_row_supports_paper_facing_claim(row)
            and _evidence_row_recommended_usage(row) == "appendix"
            and evidence_id not in appendix_only_ids
        ):
            appendix_only.append(
                _evidence_priority_seed_entry(
                    evidence_id=evidence_id,
                    evidence_lookup=evidence_lookup,
                    claim_ids=[],
                    reason="Marked as appendix usage in the evidence ledger.",
                )
            )
            appendix_only_ids.add(evidence_id)

    return {
        "schema_version": EVIDENCE_PRIORITY_SEED_SCHEMA_VERSION,
        "must_consider": must_consider,
        "must_use_by_default": must_use_by_default,
        "appendix_only": appendix_only,
        "do_not_use_as_support": do_not_use_as_support,
        "counts": {
            "must_consider": len(must_consider),
            "must_use_by_default": len(must_use_by_default),
            "appendix_only": len(appendix_only),
            "do_not_use_as_support": len(do_not_use_as_support),
        },
    }


def _build_citation_intent_seed_payload(
    *,
    section_inputs: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    intents: list[dict[str, Any]] = []
    for section_key in SIX_SECTION_ORDER:
        section_payload = (
            section_inputs.get(section_key, {})
            if isinstance(section_inputs.get(section_key, {}), dict)
            else {}
        )
        citation_requirements = [
            str(item or "").strip()
            for item in (
                section_payload.get("citation_requirements", [])
                if isinstance(section_payload.get("citation_requirements", []), list)
                else []
            )
            if str(item or "").strip()
        ]
        if not citation_requirements:
            continue

        candidate_citation_ids = [
            str(candidate.get("cite_key", "") or "").strip()
            for candidate in (
                section_payload.get("reference_candidates", [])
                if isinstance(section_payload.get("reference_candidates", []), list)
                else []
            )
            if isinstance(candidate, dict)
            and str(candidate.get("cite_key", "") or "").strip()
        ]
        candidate_citation_ids.extend(
            str(candidate.get("cite_key", "") or "").strip()
            for candidate in (
                section_payload.get("secondary_reference_candidates", [])
                if isinstance(
                    section_payload.get("secondary_reference_candidates", []), list
                )
                else []
            )
            if isinstance(candidate, dict)
            and str(candidate.get("cite_key", "") or "").strip()
        )
        candidate_citation_ids = list(dict.fromkeys(candidate_citation_ids))
        related_claim_ids = [
            str(item or "").strip()
            for item in (
                section_payload.get("claim_refs", [])
                if isinstance(section_payload.get("claim_refs", []), list)
                else []
            )
            if str(item or "").strip()
        ]
        strength = "required" if candidate_citation_ids else "gap_allowed"

        for index, requirement in enumerate(citation_requirements, start=1):
            intents.append(
                {
                    "intent_id": f"citation_intent_{section_key}_{index}",
                    "section": str(section_key),
                    "purpose": requirement,
                    "strength": strength,
                    "candidate_citation_ids": list(candidate_citation_ids),
                    "related_claim_ids": list(related_claim_ids),
                }
            )

    return {
        "schema_version": CITATION_INTENT_SEED_SCHEMA_VERSION,
        "intent_count": len(intents),
        "intents": intents,
    }


def _review_memory_pattern(
    *,
    pattern_id: str,
    category: str,
    severity: str,
    summary: str,
    recommended_action: str,
    related_sections: list[str] | None = None,
    related_claim_ids: list[str] | None = None,
    evidence_ids: list[str] | None = None,
    figure_ids: list[str] | None = None,
    citation_intent_ids: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "pattern_id": str(pattern_id or "").strip(),
        "category": str(category or "").strip(),
        "severity": str(severity or "").strip(),
        "summary": str(summary or "").strip(),
        "recommended_action": str(recommended_action or "").strip(),
        "related_sections": [
            str(item or "").strip()
            for item in (related_sections or [])
            if str(item or "").strip()
        ],
        "related_claim_ids": [
            str(item or "").strip()
            for item in (related_claim_ids or [])
            if str(item or "").strip()
        ],
        "evidence_ids": [
            str(item or "").strip()
            for item in (evidence_ids or [])
            if str(item or "").strip()
        ],
        "figure_ids": [
            str(item or "").strip()
            for item in (figure_ids or [])
            if str(item or "").strip()
        ],
        "citation_intent_ids": [
            str(item or "").strip()
            for item in (citation_intent_ids or [])
            if str(item or "").strip()
        ],
    }


def _build_review_memory_payload(
    *,
    section_inputs: dict[str, dict[str, Any]],
    figure_cards_manifest: dict[str, Any],
    citation_intent_seed: dict[str, Any],
    reflection_brief: dict[str, Any],
) -> dict[str, Any]:
    patterns: list[dict[str, Any]] = []

    for section_key in SIX_SECTION_ORDER:
        section_payload = (
            section_inputs.get(section_key, {})
            if isinstance(section_inputs.get(section_key, {}), dict)
            else {}
        )
        if not section_payload:
            continue
        evidence_ids = [
            str(item or "").strip()
            for item in (
                section_payload.get("evidence_ids", [])
                if isinstance(section_payload.get("evidence_ids", []), list)
                else []
            )
            if str(item or "").strip()
        ]
        limitations_refs = [
            str(item or "").strip()
            for item in (
                section_payload.get("limitations_refs", [])
                if isinstance(section_payload.get("limitations_refs", []), list)
                else []
            )
            if str(item or "").strip()
        ]
        if limitations_refs:
            patterns.append(
                _review_memory_pattern(
                    pattern_id=f"review_memory_{section_key}_limitations",
                    category="claim_limitations",
                    severity="warning",
                    summary=(
                        f"Section `{section_key}` contains claims that are currently limited and should stay calibrated."
                    ),
                    recommended_action=(
                        "Preserve explicit limitation language and avoid restating these claims as settled main-text conclusions."
                    ),
                    related_sections=[section_key],
                    related_claim_ids=limitations_refs,
                    evidence_ids=evidence_ids,
                )
            )

        missing_refs = (
            section_payload.get("missing_evidence_refs", [])
            if isinstance(section_payload.get("missing_evidence_refs", []), list)
            else []
        )
        if missing_refs:
            missing_claim_ids = [
                str(item.get("claim_id", "") or "").strip()
                for item in missing_refs
                if isinstance(item, dict) and str(item.get("claim_id", "") or "").strip()
            ]
            patterns.append(
                _review_memory_pattern(
                    pattern_id=f"review_memory_{section_key}_missing_evidence",
                    category="missing_evidence",
                    severity="warning",
                    summary=(
                        f"Section `{section_key}` includes claims whose current support set is incomplete."
                    ),
                    recommended_action=(
                        "Downgrade claim strength, surface the gap explicitly, or defer the statement until stronger evidence is available."
                    ),
                    related_sections=[section_key],
                    related_claim_ids=missing_claim_ids,
                    evidence_ids=evidence_ids,
                )
            )

        counter_refs = (
            section_payload.get("counter_evidence_refs", [])
            if isinstance(section_payload.get("counter_evidence_refs", []), list)
            else []
        )
        if counter_refs:
            counter_claim_ids = [
                str(item.get("claim_id", "") or "").strip()
                for item in counter_refs
                if isinstance(item, dict) and str(item.get("claim_id", "") or "").strip()
            ]
            counter_evidence_ids = [
                str(evidence_id or "").strip()
                for item in counter_refs
                if isinstance(item, dict)
                for evidence_id in (
                    item.get("counter_evidence_ids", [])
                    if isinstance(item.get("counter_evidence_ids", []), list)
                    else []
                )
                if str(evidence_id or "").strip()
            ]
            patterns.append(
                _review_memory_pattern(
                    pattern_id=f"review_memory_{section_key}_counter_evidence",
                    category="counter_evidence",
                    severity="warning",
                    summary=(
                        f"Section `{section_key}` has counter-evidence that should not be silently erased during drafting."
                    ),
                    recommended_action=(
                        "Acknowledge counter-evidence or narrow the statement so it does not read as stronger than the retained support."
                    ),
                    related_sections=[section_key],
                    related_claim_ids=counter_claim_ids,
                    evidence_ids=counter_evidence_ids or evidence_ids,
                )
            )

    intents = (
        citation_intent_seed.get("intents", [])
        if isinstance(citation_intent_seed.get("intents", []), list)
        else []
    )
    for intent in intents:
        if not isinstance(intent, dict):
            continue
        intent_id = str(intent.get("intent_id", "") or "").strip()
        section = str(intent.get("section", "") or "").strip()
        strength = str(intent.get("strength", "") or "").strip()
        candidate_citation_ids = [
            str(item or "").strip()
            for item in (
                intent.get("candidate_citation_ids", [])
                if isinstance(intent.get("candidate_citation_ids", []), list)
                else []
            )
            if str(item or "").strip()
        ]
        if strength == "gap_allowed":
            patterns.append(
                _review_memory_pattern(
                    pattern_id=f"review_memory_{intent_id}",
                    category="citation_gap",
                    severity="warning",
                    summary=(
                        f"Section `{section}` has a citation requirement without seeded citation candidates."
                    ),
                    recommended_action=(
                        "Either add a suitable citation later or mark the gap explicitly instead of inventing unsupported references."
                    ),
                    related_sections=[section],
                    related_claim_ids=[
                        str(item or "").strip()
                        for item in (
                            intent.get("related_claim_ids", [])
                            if isinstance(intent.get("related_claim_ids", []), list)
                            else []
                        )
                        if str(item or "").strip()
                    ],
                    citation_intent_ids=[intent_id],
                )
            )
        elif candidate_citation_ids:
            patterns.append(
                _review_memory_pattern(
                    pattern_id=f"review_memory_{intent_id}",
                    category="citation_anchor",
                    severity="info",
                    summary=(
                        f"Section `{section}` already has seeded citation anchors that should remain aligned with the intended citation purpose."
                    ),
                    recommended_action=(
                        "Prefer the seeded citation candidates before expanding to additional references."
                    ),
                    related_sections=[section],
                    related_claim_ids=[
                        str(item or "").strip()
                        for item in (
                            intent.get("related_claim_ids", [])
                            if isinstance(intent.get("related_claim_ids", []), list)
                            else []
                        )
                        if str(item or "").strip()
                    ],
                    citation_intent_ids=[intent_id],
                )
            )

    figure_cards = (
        figure_cards_manifest.get("figure_cards", [])
        if isinstance(figure_cards_manifest.get("figure_cards", []), list)
        else []
    )
    for card in figure_cards:
        if not isinstance(card, dict):
            continue
        figure_id = str(card.get("figure_id", "") or "").strip()
        figure_type = str(card.get("figure_type", "") or "").strip()
        allowed_locations = [
            str(item or "").strip()
            for item in (
                card.get("allowed_locations", [])
                if isinstance(card.get("allowed_locations", []), list)
                else []
            )
            if str(item or "").strip()
        ]
        if figure_type == "appendix":
            patterns.append(
                _review_memory_pattern(
                    pattern_id=f"review_memory_{figure_id}_appendix_boundary",
                    category="figure_boundary",
                    severity="info",
                    summary=(
                        f"Figure `{figure_id}` is appendix-scoped and should not be promoted into the main narrative without a deliberate design change."
                    ),
                    recommended_action=(
                        "Keep appendix-only figures inside appendix references and avoid turning them into central evidence claims in the main text."
                    ),
                    related_sections=allowed_locations,
                    related_claim_ids=[
                        str(item or "").strip()
                        for item in (
                            card.get("allowed_claim_ids", [])
                            if isinstance(card.get("allowed_claim_ids", []), list)
                            else []
                        )
                        if str(item or "").strip()
                    ],
                    figure_ids=[figure_id],
                    evidence_ids=[
                        str(item or "").strip()
                        for item in (
                            card.get("data_source_ids", [])
                            if isinstance(card.get("data_source_ids", []), list)
                            else []
                        )
                        if str(item or "").strip()
                    ],
                )
            )

    patterns = [
        pattern
        for pattern in patterns
        if isinstance(pattern, dict) and str(pattern.get("pattern_id", "") or "").strip()
    ]
    category_counts: dict[str, int] = {}
    for pattern in patterns:
        category = str(pattern.get("category", "") or "").strip()
        if not category:
            continue
        category_counts[category] = category_counts.get(category, 0) + 1

    reflection_sections = (
        reflection_brief.get("sections", {})
        if isinstance(reflection_brief.get("sections", {}), dict)
        else {}
    )
    return {
        "schema_version": REVIEW_MEMORY_SCHEMA_VERSION,
        "memory_scope": "package_seed",
        "paper_title": str(reflection_brief.get("paper_title", "") or "").strip(),
        "evidence_stance": str(reflection_brief.get("evidence_stance", "") or "").strip(),
        "pattern_count": len(patterns),
        "category_counts": category_counts,
        "tracked_sections": sorted(str(key) for key in reflection_sections.keys()),
        "patterns": patterns,
    }


def _prepend_unique_lines(existing_markdown: str, seed_lines: list[str]) -> str:
    existing_lines = [line.strip() for line in str(existing_markdown or "").splitlines() if line.strip()]
    seen = {
        _plain_text_from_markdown(line).lower()
        for line in existing_lines
        if _plain_text_from_markdown(line).strip()
    }
    prepend: list[str] = []
    for line in seed_lines:
        normalized = _plain_text_from_markdown(line).lower()
        if not normalized or normalized in seen:
            continue
        prepend.append(line)
        seen.add(normalized)
    return "\n".join(prepend + existing_lines).strip()


def _format_metric_lines(metrics_payload: dict[str, Any], limit: int = 6) -> list[str]:
    flattened = _flatten_numeric_metrics(metrics_payload if isinstance(metrics_payload, dict) else {})
    lines: list[str] = []
    for metric_name, metric_value in list(sorted(flattened.items()))[:limit]:
        lines.append(f"- `{metric_name}`: {metric_value:.4f}")
    return lines


def _format_stage_summary_lines(stage_summary_rows: list[dict[str, Any]], limit: int = 4) -> list[str]:
    lines: list[str] = []
    for row in stage_summary_rows[:limit]:
        if not isinstance(row, dict):
            continue
        stage_name = str(row.get("stage_name", "") or "").strip() or "unknown_stage"
        final_status = str(row.get("final_status", "") or "").strip() or "unknown"
        key_metrics = _coerce_mapping(row.get("key_metrics", {}))
        metric_bits = []
        for metric_name, metric_value in list(_flatten_numeric_metrics(key_metrics).items())[:2]:
            metric_bits.append(f"{metric_name}={metric_value:.4f}")
        metric_suffix = f" ({', '.join(metric_bits)})" if metric_bits else ""
        lines.append(f"- `{stage_name}`: status={final_status}{metric_suffix}")
    return lines


def _format_parameter_lines(parameter_rows: list[dict[str, Any]], limit: int = 4) -> list[str]:
    lines: list[str] = []
    for row in parameter_rows[:limit]:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name", "") or "").strip()
        value = str(row.get("value", "") or "").strip()
        evidence = _truncate_sentence(str(row.get("evidence", "") or "").strip(), limit=120)
        if not name:
            continue
        detail = f" = {value}" if value else ""
        if evidence:
            detail += f" ({evidence})"
        lines.append(f"- `{name}`{detail}")
    return lines


_REVIEWER_STAGE_LABELS = {
    "stage1_basic_validation": "Stage 1 basic validation",
    "stage2_real_dataset_validation": "Stage 2 real-dataset validation",
    "stage3_systematic_tuning": "Stage 3 systematic tuning",
    "stage4_research_exploration": "Stage 4 research exploration",
    "stage5_component_ablation": "Stage 5 component ablation",
}

_REVIEWER_COMPONENT_LABELS = {
    "retrieval_pair_bias_signal": "retrieval pair-bias signal",
    "pair_gate_mlp": "pair-gate MLP",
    "identity_calibration": "identity calibration",
    "local_geometric_memory": "local geometric memory",
}


def _reviewer_stage_label(stage_name: str) -> str:
    normalized = str(stage_name or "").strip()
    if not normalized:
        return ""
    return _REVIEWER_STAGE_LABELS.get(normalized, normalized.replace("_", " "))


def _reviewer_component_label(value: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        return ""
    key = normalized.lower().replace(" ", "_")
    return _REVIEWER_COMPONENT_LABELS.get(key, normalized.replace("_", " "))


def _format_ablation_lines(ablation_rows: list[dict[str, Any]], limit: int = 4) -> list[str]:
    lines: list[str] = []
    for row in ablation_rows[:limit]:
        if not isinstance(row, dict):
            continue
        name = (
            str(row.get("ablation_name", "") or "").strip()
            or str(row.get("component", "") or "").strip()
            or str(row.get("variant", "") or "").strip()
        )
        if not name:
            continue
        name = _reviewer_component_label(name)
        notes = _truncate_sentence(str(row.get("notes", "") or "").strip(), limit=120)
        numeric_bits = []
        for metric_name, metric_value in list(_flatten_numeric_metrics(row).items())[:2]:
            numeric_bits.append(f"{_display_metric_label(metric_name)}={metric_value:.4f}")
        details = ", ".join(bit for bit in numeric_bits if bit)
        if notes:
            details = f"{details}; {notes}" if details else notes
        lines.append(f"- `{name}`{': ' + details if details else ''}")
    return lines


def _select_metric_entries(
    metrics_payload: dict[str, Any],
    limit: int = 4,
) -> list[tuple[str, float]]:
    preferred_tokens = (
        "improvement",
        "rmsd_mean",
        "rmse",
        "mae",
        "accuracy",
        "f1",
        "auc",
        "loss",
        "runtime",
    )
    entries = list(_flatten_numeric_metrics(metrics_payload if isinstance(metrics_payload, dict) else {}).items())
    if not entries:
        return []

    def sort_key(item: tuple[str, float]) -> tuple[int, float, str]:
        metric_name = item[0].lower()
        for index, token in enumerate(preferred_tokens):
            if token in metric_name:
                return (index, -abs(item[1]), item[0])
        return (len(preferred_tokens) + 1, -abs(item[1]), item[0])

    return sorted(entries, key=sort_key)[:limit]


def _format_metric_sentence(metrics_payload: dict[str, Any], limit: int = 4) -> str:
    selected = _select_metric_entries(metrics_payload, limit=limit)
    if not selected:
        return ""
    parts = [f"{_display_metric_label(name)}={value:.4f}" for name, value in selected]
    return "Representative metrics are " + ", ".join(parts) + "."


def _metric_prefers_lower(metric_name: str) -> bool:
    lowered = str(metric_name or "").lower()
    return any(token in lowered for token in ("loss", "error", "rmsd", "rmse", "mae"))


def _best_ablation_summary(ablation_rows: list[dict[str, Any]]) -> str:
    numeric_candidates: list[tuple[str, str, float, bool]] = []
    for row in ablation_rows or []:
        if not isinstance(row, dict):
            continue
        ablation_name = (
            str(row.get("ablation_name", "") or "").strip()
            or str(row.get("component", "") or "").strip()
            or str(row.get("variant", "") or "").strip()
        )
        if not ablation_name:
            continue
        for metric_name, metric_value in _flatten_numeric_metrics(row).items():
            if any(token in metric_name.lower() for token in ("rmsd_mean", "accuracy", "f1", "auc", "loss")):
                numeric_candidates.append(
                    (
                        _reviewer_component_label(ablation_name),
                        _display_metric_label(metric_name),
                        metric_value,
                        _metric_prefers_lower(metric_name),
                    )
                )
                break
    if not numeric_candidates:
        return ""
    metric_name = numeric_candidates[0][1]
    comparable = [item for item in numeric_candidates if item[1] == metric_name]
    if not comparable:
        comparable = numeric_candidates
    if comparable[0][3]:
        best = min(comparable, key=lambda item: item[2])
    else:
        best = max(comparable, key=lambda item: item[2])
    baseline = next(
        (item for item in comparable if "baseline" in item[0].lower()),
        None,
    )
    if baseline is not None and baseline[0] != best[0]:
        return (
            f"In the ablation study, {best[0]} yields the strongest observed {best[1]} "
            f"({best[2]:.4f}) compared with the baseline value of {baseline[2]:.4f}."
        )
    return f"In the ablation study, {best[0]} yields the strongest observed {best[1]} ({best[2]:.4f})."


def _stage_progress_sentence(stage_summary_rows: list[dict[str, Any]]) -> str:
    stage_names = [
        _reviewer_stage_label(str(row.get("stage_name", "") or "").strip())
        for row in (stage_summary_rows or [])
        if isinstance(row, dict) and str(row.get("stage_name", "") or "").strip()
    ]
    if not stage_names:
        return ""
    if len(stage_names) == 1:
        return f"The evaluation centers on {stage_names[0]}."
    if len(stage_names) == 2:
        joined = " and ".join(stage_names)
    else:
        joined = ", ".join(stage_names[:-1]) + ", and " + stage_names[-1]
    return "We evaluate the method through a staged validation path that spans " + joined + "."


def _parameter_summary_sentence(parameter_rows: list[dict[str, Any]]) -> str:
    ignored_names = {"stage_name", "row_index", "notes", "evidence", "value"}
    names: list[str] = []
    for row in parameter_rows or []:
        if not isinstance(row, dict):
            continue
        raw_name = str(row.get("name", "") or "").strip()
        if not raw_name:
            continue
        lowered = raw_name.lower()
        if lowered in ignored_names or lowered.endswith("_json"):
            continue
        label = raw_name.replace("_", " ")
        if label not in names:
            names.append(label)
        if len(names) >= 4:
            break
    if not names:
        return ""
    return "Key controlled settings include " + ", ".join(names) + "."


def _classify_evidence_stance(
    *,
    key_findings: list[str],
    final_result_summary: dict[str, Any],
) -> str:
    negative = 0
    positive = 0
    for item in key_findings or []:
        lowered = str(item or "").lower()
        if any(token in lowered for token in ("regress", "worse", "degrad", "negative", "inconclusive", "mixed")):
            negative += 1
        if any(token in lowered for token in ("improv", "better", "gain", "supports", "outperform")):
            positive += 1
    for metric_name, metric_value in _flatten_numeric_metrics(
        _coerce_mapping(final_result_summary.get("metrics", {}))
    ).items():
        if "improvement" not in metric_name.lower():
            continue
        if metric_value > 0:
            positive += 1
        elif metric_value < 0:
            negative += 1
    if negative and positive:
        return "mixed"
    if negative:
        return "negative"
    if positive:
        return "positive"
    return "mixed"


def _stance_summary_sentence(stance: str) -> str:
    if stance == "positive":
        return "The controlled evaluation suggests that the proposed intervention remains competitive with the fixed baseline and yields small gains in some cohorts."
    if stance == "negative":
        return "The controlled evaluation does not support a robust advantage over simpler baselines and instead highlights failure modes of the current intervention."
    return "The current evidence is mixed: some cohort-level signals are encouraging, but the strongest controlled comparisons do not establish a clean overall advantage over the baseline."


def _generate_seed_title(
    goal: str,
    hypothesis: str,
    domain: str,
    domain_metadata: dict[str, Any] | None = None,
) -> str:
    del hypothesis
    task_label = _domain_task_label(domain, domain_metadata).strip()
    if task_label and task_label.lower() not in {"unknown", "unknown domain"}:
        return _truncate_sentence(
            f"Structured Evaluation of an AI4S Hypothesis for {task_label}",
            limit=120,
        ) or "Structured Evaluation of an AI4S Research Hypothesis"
    return _truncate_sentence(goal, limit=120) or "Structured Evaluation of an AI4S Research Hypothesis"


def _section_writing_goal(section_key: str) -> str:
    goals = {
        "abstract": "Write one compact paragraph that states the problem, the proposed intervention, the evaluation setting, and the most important empirical conclusion.",
        "introduction": "Introduce the scientific problem, motivate why the proposed intervention matters, and preview the evaluation question and the main empirical takeaway.",
        "related_work": "Frame the nearest research comparison class and explain how the present study differs from prior approaches without drifting into implementation detail.",
        "methodology": "Describe the proposed method as a coherent modeling intervention, including the core design choices, constraints, and training objective.",
        "experiments": "Present the evaluation protocol, the main quantitative findings, and the ablation takeaway in prose that reads like a conference paper rather than an artifact dump.",
        "conclusion": "State the main conclusion, explain what the evidence does or does not support, and close with a technically honest limitations/future-work paragraph.",
    }
    return goals.get(section_key, "Write this section in polished scientific prose.")


def _section_citation_requirements(section_key: str) -> list[str]:
    requirements = {
        "introduction": [
            "Use broad problem-setting or perspective citations that justify why the task matters.",
        ],
        "related_work": [
            "Cite representative prior methods and organize them by comparison family.",
        ],
        "methodology": [
            "Cite method-anchor papers for the backbone, retrieval design, or architectural mechanisms used here.",
        ],
        "experiments": [
            "Cite evaluation-protocol, benchmark, or baseline-anchor papers when empirical comparisons depend on them.",
        ],
    }
    return requirements.get(section_key, [])


def _section_budget_hint(section_key: str, *, main_text_page_target: int) -> str:
    target = int(main_text_page_target or 0)
    hints = {
        "abstract": "Keep this section to one compact paragraph and avoid spending page budget on implementation detail.",
        "introduction": "Use this section to establish motivation and contribution early; avoid consuming more than the opening main-text budget.",
        "related_work": "Keep this section comparative and compact so the main-text budget remains available for method and evidence.",
        "methodology": "Explain the intervention clearly, but keep procedural traceability that is not core to the method in the appendix.",
        "experiments": "Spend the largest share of the main-text budget here so the main results, table, and ablation evidence stay adjacent.",
        "conclusion": "Keep this section short and decisive so the paper ends cleanly before Limitations and References.",
    }
    suffix = (
        f" The current venue target is {target} main-text page(s) before References/backmatter."
        if target > 0
        else ""
    )
    return (hints.get(section_key, "Keep this section concise and evidence-driven.") + suffix).strip()


def _section_story_beats(
    section_key: str,
    *,
    title: str,
    goal: str,
    hypothesis: str,
    domain: str,
    domain_metadata: dict[str, Any] | None = None,
    key_findings: list[str],
    final_result_summary: dict[str, Any],
    stage_summary_rows: list[dict[str, Any]],
    parameter_rows: list[dict[str, Any]],
    ablation_rows: list[dict[str, Any]],
    evidence_stance: str,
) -> list[str]:
    claim_sentence, _, _ = _derive_paper_safe_hypothesis_sentences(
        goal=goal,
        hypothesis=hypothesis,
        domain=domain,
        domain_metadata=domain_metadata,
    )
    metric_sentence = _format_metric_sentence(final_result_summary, limit=3)
    stage_sentence = _stage_progress_sentence(stage_summary_rows)
    ablation_sentence = _best_ablation_summary(ablation_rows)
    finding_sentence = key_findings[0] if key_findings else ""
    beats: dict[str, list[str]] = {
        "abstract": [
            f"Present the study as '{title}'.",
            claim_sentence or f"State the research question around: {goal}",
            metric_sentence or _stance_summary_sentence(evidence_stance),
        ],
        "introduction": [
            f"Motivate the scientific problem underlying: {goal}",
            claim_sentence or "State the central hypothesis clearly and early.",
            _stance_summary_sentence(evidence_stance),
        ],
        "related_work": [
            "Discuss neighboring approaches as research baselines, not as package artifacts.",
            "Explain how deterministic baselines, state conditioning, and ensemble-style decoding relate to this study.",
            finding_sentence or "Use the current evidence to motivate why this comparison class matters.",
        ],
        "methodology": [
            claim_sentence or "Describe the proposed intervention precisely.",
            _parameter_summary_sentence(parameter_rows) or "Summarize the controlled modeling and optimization choices.",
            "Keep implementation provenance brief in the main paper and defer full parameter dumps to the appendix.",
        ],
        "experiments": [
            stage_sentence or "Explain the staged evaluation path and the final controlled setting.",
            metric_sentence or "Summarize the most decision-relevant metrics instead of listing every exported scalar.",
            ablation_sentence or "Explain what the ablations say about the proposed components.",
        ],
        "conclusion": [
            _stance_summary_sentence(evidence_stance),
            ablation_sentence or finding_sentence or "Restate the most important experimental takeaway.",
            "End with a direct limitations/future-work paragraph focused on the next scientific question.",
        ],
    }
    return [item for item in beats.get(section_key, []) if str(item or "").strip()]


def _section_evidence_digest(
    section_key: str,
    *,
    key_findings: list[str],
    final_result_summary: dict[str, Any],
    stage_summary_rows: list[dict[str, Any]],
    parameter_rows: list[dict[str, Any]],
    ablation_rows: list[dict[str, Any]],
    figure_names: list[str],
    reference_candidates: list[dict[str, Any]],
) -> list[str]:
    digest: list[str] = []
    if key_findings:
        digest.extend(key_findings[:2])
    if section_key in {"introduction", "related_work"} and reference_candidates:
        cited_titles = [
            f"{candidate.get('title', 'Untitled')} \\citep{{{candidate.get('cite_key', '')}}}"
            for candidate in reference_candidates[:4]
            if str(candidate.get("cite_key", "") or "").strip()
        ]
        if cited_titles:
            digest.append("Useful citation anchors include " + _human_join(cited_titles) + ".")
    if section_key in {"abstract", "experiments", "conclusion"}:
        metric_sentence = _format_metric_sentence(final_result_summary, limit=4)
        if metric_sentence:
            digest.append(metric_sentence)
    if section_key == "experiments":
        stage_sentence = _stage_progress_sentence(stage_summary_rows)
        if stage_sentence:
            digest.append(stage_sentence)
        ablation_sentence = _best_ablation_summary(ablation_rows)
        if ablation_sentence:
            digest.append(ablation_sentence)
        if figure_names:
            digest.append(
                "Available figures for this section include "
                + ", ".join(figure_names[:4])
                + "."
            )
    if section_key == "methodology":
        parameter_sentence = _parameter_summary_sentence(parameter_rows)
        if parameter_sentence:
            digest.append(parameter_sentence)
    return digest[:5]


def _build_seed_paper_markdown_from_context(
    *,
    goal: str,
    hypothesis: str,
    domain: str,
    domain_metadata: dict[str, Any] | None = None,
    final_objective_summary: dict[str, Any],
    key_findings: list[str],
    final_result_summary: dict[str, Any],
    stage_metrics_summary: dict[str, Any],
    stage4_exploration_summary: dict[str, Any],
    stage_summary_rows: list[dict[str, Any]],
    parameter_rows: list[dict[str, Any]],
    ablation_rows: list[dict[str, Any]],
    reference_candidates: list[dict[str, Any]] | None = None,
) -> str:
    clean_goal = _truncate_sentence(_plain_text_from_markdown(goal), limit=160) or "Summarize the exported experiment results."
    clean_domain = str(domain or "unknown").strip() or "unknown"
    filtered_findings = _filter_paper_facing_key_findings(key_findings if isinstance(key_findings, list) else [])
    claim_sentence, method_sentence, intuition_sentence = (
        _derive_paper_safe_hypothesis_sentences(
            goal=goal,
            hypothesis=hypothesis,
            domain=domain,
            domain_metadata=domain_metadata,
        )
    )
    metric_sentence = _format_metric_sentence(final_result_summary, limit=4)
    stage_sentence = _stage_progress_sentence(stage_summary_rows)
    parameter_sentence = _parameter_summary_sentence(parameter_rows)
    ablation_sentence = _best_ablation_summary(ablation_rows)
    novelty_note = _coerce_mapping(stage4_exploration_summary.get("novelty_note", {}))
    novelty_summary = _truncate_sentence(
        str(novelty_note.get("summary", "") or "").strip(),
        limit=220,
    )
    report_insight = _truncate_sentence(
        str(stage4_exploration_summary.get("report_insight", "") or "").strip(),
        limit=220,
    )
    evidence_stance = _classify_evidence_stance(
        key_findings=filtered_findings,
        final_result_summary=final_result_summary,
    )
    stance_sentence = _stance_summary_sentence(evidence_stance)
    representative_findings = filtered_findings[:2]
    reference_seed_sentences = _build_reference_seed_sentences(
        reference_candidates or [],
        domain_metadata=domain_metadata,
    )

    task_label = _domain_task_label(domain, domain_metadata).strip()
    if task_label and task_label.lower() not in {"unknown", "unknown domain"}:
        task_phrase = task_label[:1].lower() + task_label[1:]
        introduction_problem = task_label
    else:
        task_phrase = clean_goal.rstrip(".")
        introduction_problem = clean_goal.rstrip(".")

    abstract_lines = [
        f"We study whether lightweight retrieval-based conditioning can improve {task_phrase}.",
        claim_sentence or f"The paper-facing hypothesis investigates whether a targeted intervention can improve performance on the {clean_domain} task.",
        stance_sentence,
    ]

    introduction_lines = [
        f"{introduction_problem} remains challenging because the target scientific system demands both accurate inductive bias and robust evaluation under controlled conditions.",
        claim_sentence or "Our working hypothesis is that a constrained modeling intervention can outperform a simpler fixed baseline without changing the broader experimental pipeline.",
        intuition_sentence or "The motivating intuition is that the proposed intervention should capture variability that a deterministic baseline may miss.",
        stance_sentence,
    ]
    if reference_seed_sentences:
        introduction_lines.insert(1, reference_seed_sentences[0])

    related_work_lines = [
        "This study should be situated against prior work on strong backbone models, task-specific conditioning, and lightweight ensemble or latent-variable extensions that aim to improve the same scientific prediction problem.",
        "The most relevant comparison class is any method that preserves a strong pretrained backbone while altering only the prediction head, conditioning signal, or decode strategy.",
    ]
    related_work_lines.extend(reference_seed_sentences)
    if novelty_summary:
        related_work_lines.append(
            f"The current evidence suggests a useful comparison point for related work: {novelty_summary}"
        )

    methodology_lines = [
        method_sentence or "The method section should describe the proposed intervention as a controlled modification of the established baseline path.",
        claim_sentence or "",
        "The main-text description focuses on the modeling change, the conditioning signal, and the training objective, while exhaustive provenance and configuration detail are deferred to the appendix.",
    ]
    if parameter_sentence:
        methodology_lines.append(parameter_sentence)
    if report_insight:
        methodology_lines.append(report_insight)

    experiments_lines = [
        stage_sentence or "The evaluation should describe a staged validation path that culminates in the final controlled comparison.",
        "The main text should emphasize the established dataset, baselines, and quantitative comparisons, while stage-wise diagnostics and reproducibility detail are deferred to the appendix.",
    ]
    if metric_sentence:
        experiments_lines.append(metric_sentence)
    if ablation_sentence:
        experiments_lines.append(ablation_sentence)

    conclusion_lines = [
        stance_sentence,
        ablation_sentence or (representative_findings[0] if representative_findings else ""),
    ]
    conclusion_lines.extend(
        [
            "",
            "### Limitations and Future Work",
            (
                "The current package captures a controlled experimental record, but a stronger paper-ready version should sharpen the related-work grounding, distill the quantitative comparison into cleaner tables, and test whether the proposed mechanism remains beneficial under broader held-out conditions."
                if evidence_stance != "positive"
                else "Future work should test the intervention on broader benchmarks, tighten the ablation story, and verify that the observed gains persist under stronger held-out evaluation."
            ),
        ]
    )

    normalized_seed = {
        "title": _generate_seed_title(
            goal,
            hypothesis,
            domain,
            domain_metadata=domain_metadata,
        ),
        "sections": {
            "abstract": "\n".join(abstract_lines).strip(),
            "introduction": "\n".join(introduction_lines).strip(),
            "related_work": "\n".join(related_work_lines).strip(),
            "methodology": "\n".join(methodology_lines).strip(),
            "experiments": "\n".join(experiments_lines).strip(),
            "conclusion": "\n".join(conclusion_lines).strip(),
        },
        "review_report": "",
    }
    return render_normalized_markdown(normalized_seed)


def _resolve_source_markdown_text(
    *,
    goal: str,
    hypothesis: str,
    domain: str,
    domain_metadata: dict[str, Any] | None = None,
    final_objective_summary: dict[str, Any],
    key_findings: list[str],
    closure_context: dict[str, Any],
    materials_context: dict[str, Any],
    stage_summary_rows: list[dict[str, Any]],
    parameter_rows: list[dict[str, Any]],
    ablation_rows: list[dict[str, Any]],
    reference_candidates: list[dict[str, Any]],
    paper_markdown_path: str | None,
) -> tuple[str, str]:
    source_path = (
        Path(str(paper_markdown_path or "")).expanduser().resolve()
        if str(paper_markdown_path or "").strip()
        else None
    )
    if source_path is not None:
        existing_text = _read_text(source_path)
        if existing_text.strip():
            return existing_text, "existing_markdown"

    final_result_summary = _merge_preferred_mappings(
        closure_context.get("final_result_summary", {}),
        materials_context.get("final_result_summary", {}),
    )
    stage_metrics_summary = _merge_preferred_mappings(
        closure_context.get("stage_metrics_summary", {}),
        materials_context.get("stage_metrics_summary", {}),
    )
    stage4_exploration_summary = _merge_preferred_mappings(
        closure_context.get("stage4_exploration_summary", {}),
        materials_context.get("stage4_exploration_summary", {}),
    )
    return (
        _build_seed_paper_markdown_from_context(
            goal=goal,
            hypothesis=hypothesis,
            domain=domain,
            domain_metadata=domain_metadata,
            final_objective_summary=(
                final_objective_summary if isinstance(final_objective_summary, dict) else {}
            ),
            key_findings=key_findings if isinstance(key_findings, list) else [],
            final_result_summary=final_result_summary,
            stage_metrics_summary=stage_metrics_summary,
            stage4_exploration_summary=stage4_exploration_summary,
            stage_summary_rows=stage_summary_rows,
            parameter_rows=parameter_rows,
            ablation_rows=ablation_rows,
            reference_candidates=reference_candidates,
        ),
        "seed_from_context",
    )


def _build_research_idea_markdown(
    *,
    goal: str,
    hypothesis: str,
    domain: str,
    domain_metadata: dict[str, Any] | None = None,
    final_objective_summary: dict[str, Any],
    key_findings: list[str],
    stage4_exploration_summary: dict[str, Any] | None = None,
) -> str:
    normalized_domain_metadata = _normalize_domain_metadata(
        domain=domain,
        domain_metadata=domain_metadata,
    )
    lines = [
        "# Research Idea",
        "",
        "## Goal",
        str(goal or "").strip() or "Not provided.",
        "",
        "## Hypothesis",
        str(hypothesis or "").strip() or "Not provided.",
        "",
        "## Domain",
        str(domain or "unknown").strip() or "unknown",
    ]
    if str(normalized_domain_metadata.get("domain_key", "") or "").strip():
        lines.extend(
            [
                "",
                "## Domain Metadata",
                f"- domain_key: {str(normalized_domain_metadata.get('domain_key', '') or '').strip()}",
            ]
        )
        domain_context = (
            normalized_domain_metadata.get("domain_context", {})
            if isinstance(normalized_domain_metadata.get("domain_context", {}), dict)
            else {}
        )
        if str(domain_context.get("name", "") or "").strip():
            lines.append(f"- domain_name: {str(domain_context.get('name', '') or '').strip()}")
        if str(domain_context.get("focus", "") or "").strip():
            lines.append(f"- focus: {str(domain_context.get('focus', '') or '').strip()}")
        if normalized_domain_metadata.get("domain_keywords", []):
            lines.append(
                "- domain_keywords: "
                + ", ".join(normalized_domain_metadata.get("domain_keywords", []))
            )
        if normalized_domain_metadata.get("search_keywords", []):
            lines.append(
                "- search_keywords: "
                + ", ".join(normalized_domain_metadata.get("search_keywords", []))
            )

    final_status = str(
        final_objective_summary.get("final_objective_status", "") or ""
    ).strip()
    recommended_next_action = str(
        final_objective_summary.get("recommended_next_action", "") or ""
    ).strip()
    if final_status or recommended_next_action:
        lines.extend(
            [
                "",
                "## Validation Outcome",
                f"- final_objective_status: {final_status or 'unknown'}",
                f"- recommended_next_action: {recommended_next_action or 'not provided'}",
            ]
        )

    if key_findings:
        lines.extend(["", "## Key Findings"])
        for item in key_findings:
            lines.append(f"- {item}")

    stage4_summary = (
        stage4_exploration_summary
        if isinstance(stage4_exploration_summary, dict)
        else {}
    )
    novelty_note = (
        stage4_summary.get("novelty_note", {})
        if isinstance(stage4_summary.get("novelty_note", {}), dict)
        else {}
    )
    report_insight = str(stage4_summary.get("report_insight", "") or "").strip()
    multi_dataset_validation = (
        stage4_summary.get("multi_dataset_validation", [])
        if isinstance(stage4_summary.get("multi_dataset_validation", []), list)
        else []
    )
    if novelty_note or report_insight or multi_dataset_validation:
        lines.extend(["", "## Exploration Evidence"])
        novelty_summary = str(novelty_note.get("summary", "") or "").strip()
        novelty_interpretation = str(
            novelty_note.get("interpretation", "") or ""
        ).strip()
        if novelty_summary:
            lines.append(f"- novelty_note: {novelty_summary}")
        if novelty_interpretation:
            lines.append(f"- novelty_interpretation: {novelty_interpretation}")
        if report_insight:
            lines.append(f"- report_insight: {report_insight}")
        if multi_dataset_validation:
            lines.append(
                f"- multi_dataset_validation_count: {len(multi_dataset_validation)}"
            )

    return "\n".join(lines).strip() + "\n"


def _build_shared_context_payload(
    *,
    goal: str,
    hypothesis: str,
    domain: str,
    domain_metadata: dict[str, Any] | None,
    final_objective_summary: dict[str, Any],
    numeric_metrics: dict[str, float],
    metric_pairs: list[dict[str, Any]],
    key_findings: list[str],
    artifact_paths: dict[str, str],
    closure_context: dict[str, Any],
    materials_context: dict[str, Any],
    stage_summary_rows: list[dict[str, Any]],
    parameter_rows: list[dict[str, Any]],
    ablation_rows: list[dict[str, Any]],
    reference_candidates: list[dict[str, Any]],
    copied_artifacts: dict[str, str],
    copied_stage_artifacts: list[dict[str, str]],
    copied_executable_sources: list[dict[str, str]],
) -> dict[str, Any]:
    paper_facing_findings = _filter_paper_facing_key_findings(key_findings)
    normalized_domain_metadata = _normalize_domain_metadata(
        domain=domain,
        domain_metadata=domain_metadata,
    )
    paper_title = _generate_seed_title(
        goal,
        hypothesis,
        domain,
        domain_metadata=normalized_domain_metadata,
    )
    evidence_stance = _classify_evidence_stance(
        key_findings=paper_facing_findings,
        final_result_summary=(
            closure_context.get("final_result_summary", {})
            if isinstance(closure_context.get("final_result_summary", {}), dict)
            else (
                materials_context.get("final_result_summary", {})
                if isinstance(materials_context.get("final_result_summary", {}), dict)
                else {}
            )
        ),
    )
    final_result_summary = _merge_preferred_mappings(
        closure_context.get("final_result_summary", {})
        if isinstance(closure_context.get("final_result_summary", {}), dict)
        else {},
        materials_context.get("final_result_summary", {})
        if isinstance(materials_context.get("final_result_summary", {}), dict)
        else {},
    )
    stage4_exploration_summary = _merge_preferred_mappings(
        closure_context.get("stage4_exploration_summary", {})
        if isinstance(closure_context.get("stage4_exploration_summary", {}), dict)
        else {},
        materials_context.get("stage4_exploration_summary", {})
        if isinstance(materials_context.get("stage4_exploration_summary", {}), dict)
        else {},
    )
    ablation_summary = _merge_preferred_mappings(
        closure_context.get("ablation_summary", {})
        if isinstance(closure_context.get("ablation_summary", {}), dict)
        else {},
        materials_context.get("ablation_summary", {})
        if isinstance(materials_context.get("ablation_summary", {}), dict)
        else {},
    )
    comparison_rows = _build_primary_comparison_pairs(
        final_result_summary=final_result_summary,
        stage4_exploration_summary=stage4_exploration_summary,
        ablation_summary=ablation_summary,
        shared_context={
            "domain_context": (
                normalized_domain_metadata.get("domain_context", {})
                if isinstance(
                    normalized_domain_metadata.get("domain_context", {}), dict
                )
                else {}
            )
        },
        metric_pairs=metric_pairs,
        limit=8,
    )
    primary_reference_candidates, secondary_reference_candidates = _split_reference_candidates(
        reference_candidates
    )
    return {
        "schema_version": "multimodal_writeup_shared_context_v1",
        "paper_title": paper_title,
        "goal": goal,
        "hypothesis": hypothesis,
        "domain": domain,
        "domain_key": str(normalized_domain_metadata.get("domain_key", "") or "").strip(),
        "domain_context": (
            normalized_domain_metadata.get("domain_context", {})
            if isinstance(normalized_domain_metadata.get("domain_context", {}), dict)
            else {}
        ),
        "domain_keywords": list(normalized_domain_metadata.get("domain_keywords", [])),
        "search_keywords": list(normalized_domain_metadata.get("search_keywords", [])),
        "detected_language": str(
            normalized_domain_metadata.get("detected_language", "") or "Unknown"
        ).strip(),
        "final_objective_status": str(
            final_objective_summary.get("final_objective_status", "") or ""
        ).strip(),
        "recommended_next_action": str(
            final_objective_summary.get("recommended_next_action", "") or ""
        ).strip(),
        "paper_gate_decision": str(
            final_objective_summary.get("gate_decision", "") or ""
        ).strip(),
        "final_closure_consumed": bool(closure_context),
        "materials_handoff_consumed": bool(materials_context),
        "final_closure_schema_version": str(
            closure_context.get("schema_version", "") or ""
        ).strip(),
        "materials_handoff_schema_version": str(
            materials_context.get("schema_version", "") or ""
        ).strip(),
        "ranked_numeric_metrics": _rank_display_metrics(numeric_metrics, limit=12),
        "paired_metric_comparisons": comparison_rows,
        "key_findings": paper_facing_findings,
        "raw_key_findings": key_findings,
        "evidence_stance": evidence_stance,
        "reference_candidates": primary_reference_candidates,
        "secondary_reference_candidates": secondary_reference_candidates,
        "artifact_paths": artifact_paths,
        "final_result_summary": final_result_summary,
        "executed_parameter_summary": _merge_preferred_mappings(
            closure_context.get("executed_parameter_summary", {})
            if isinstance(closure_context.get("executed_parameter_summary", {}), dict)
            else {},
            materials_context.get("executed_parameter_summary", {})
            if isinstance(materials_context.get("executed_parameter_summary", {}), dict)
            else {},
        ),
        "stage_metrics_summary": _merge_preferred_mappings(
            closure_context.get("stage_metrics_summary", {})
            if isinstance(closure_context.get("stage_metrics_summary", {}), dict)
            else {},
            materials_context.get("stage_metrics_summary", {})
            if isinstance(materials_context.get("stage_metrics_summary", {}), dict)
            else {},
        ),
        "stage4_exploration_summary": stage4_exploration_summary,
        "ablation_summary": ablation_summary,
        "host_final_evidence_rows_summary": _merge_preferred_mappings(
            closure_context.get("host_final_evidence_rows_summary", {})
            if isinstance(
                closure_context.get("host_final_evidence_rows_summary", {}),
                dict,
            )
            else {},
            materials_context.get("host_final_evidence_rows_summary", {})
            if isinstance(
                materials_context.get("host_final_evidence_rows_summary", {}),
                dict,
            )
            else {},
        ),
        "paper_facing_evidence_overview": (
            closure_context.get("paper_facing_evidence_overview", {})
            if isinstance(
                closure_context.get("paper_facing_evidence_overview", {}),
                dict,
            )
            else {}
        ),
        "stage_summary_rows": stage_summary_rows,
        "parameter_rows": parameter_rows,
        "ablation_rows": ablation_rows,
    }


def _json_char_count(payload: Any) -> int:
    try:
        return len(json.dumps(payload, ensure_ascii=False))
    except Exception:
        return len(str(payload or ""))


def _extract_dataset_label(
    *,
    artifact_paths: dict[str, str],
    copied_artifacts: dict[str, str],
    final_result_summary: dict[str, Any],
    domain: str,
) -> str:
    for value in (
        final_result_summary.get("dataset_name", ""),
        final_result_summary.get("dataset_id", ""),
    ):
        text = str(value or "").strip()
        if text:
            return text

    dataset_manifest_path = str(
        copied_artifacts.get("dataset_manifest_json", "")
        or artifact_paths.get("dataset_manifest_json", "")
        or ""
    ).strip()
    if dataset_manifest_path:
        payload = _read_json(Path(dataset_manifest_path))
        for key in ("dataset_name", "dataset_id", "name", "dataset"):
            text = str(payload.get(key, "") or "").strip()
            if text:
                return text
    return str(domain or "").strip() or "unknown_dataset"


def _extract_target_count(
    *,
    artifact_paths: dict[str, str],
    copied_artifacts: dict[str, str],
    final_result_summary: dict[str, Any],
) -> int:
    candidate_values = [
        final_result_summary.get("target_count"),
        final_result_summary.get("num_targets"),
        final_result_summary.get("sample_count"),
    ]
    dataset_manifest_path = str(
        copied_artifacts.get("dataset_manifest_json", "")
        or artifact_paths.get("dataset_manifest_json", "")
        or ""
    ).strip()
    if dataset_manifest_path:
        payload = _read_json(Path(dataset_manifest_path))
        candidate_values.extend(
            [
                payload.get("target_count"),
                payload.get("num_targets"),
                payload.get("sample_count"),
                payload.get("n_samples"),
                len(payload.get("evaluation_files", []))
                if isinstance(payload.get("evaluation_files", []), list)
                else None,
                len(payload.get("selected_paths", []))
                if isinstance(payload.get("selected_paths", []), list)
                else None,
                len(payload.get("records", []))
                if isinstance(payload.get("records", []), list)
                else None,
            ]
        )
    for value in candidate_values:
        if _is_number(value):
            return max(0, int(value))
    return 0


def _append_positive_int_candidate(
    candidates: list[tuple[int, str]],
    value: Any,
    source: str,
) -> None:
    if not _is_number(value):
        return
    normalized = max(0, int(value))
    if normalized <= 0:
        return
    candidates.append((normalized, str(source or "").strip()))


def _target_count_candidates_from_rows(
    rows: list[dict[str, Any]],
    *,
    source_prefix: str,
) -> list[tuple[int, str]]:
    candidates: list[tuple[int, str]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        _append_positive_int_candidate(
            candidates,
            row.get("target_count"),
            f"{source_prefix}.target_count",
        )
        _append_positive_int_candidate(
            candidates,
            row.get("sample_count"),
            f"{source_prefix}.sample_count",
        )
        _append_positive_int_candidate(
            candidates,
            row.get("count"),
            f"{source_prefix}.count",
        )
    return candidates


def _resolve_target_count_info(
    *,
    shared_context: dict[str, Any],
    artifact_paths: dict[str, str],
    copied_artifacts: dict[str, str],
    final_result_summary: dict[str, Any],
    stage_summary_rows: list[dict[str, Any]],
    ablation_rows: list[dict[str, Any]],
) -> tuple[int, str]:
    candidates: list[tuple[int, str]] = []
    for key in ("target_count", "num_targets", "sample_count"):
        _append_positive_int_candidate(
            candidates,
            final_result_summary.get(key),
            f"final_result_summary.{key}",
        )

    stage4_exploration_summary = (
        shared_context.get("stage4_exploration_summary", {})
        if isinstance(shared_context.get("stage4_exploration_summary", {}), dict)
        else {}
    )
    multi_dataset_validation = (
        stage4_exploration_summary.get("multi_dataset_validation", [])
        if isinstance(stage4_exploration_summary.get("multi_dataset_validation", []), list)
        else []
    )
    candidates.extend(
        _target_count_candidates_from_rows(
            [row for row in multi_dataset_validation if isinstance(row, dict)],
            source_prefix="stage4_exploration_summary.multi_dataset_validation",
        )
    )
    candidates.extend(
        _target_count_candidates_from_rows(
            [row for row in ablation_rows if isinstance(row, dict)],
            source_prefix="ablation_rows",
        )
    )
    candidates.extend(
        _target_count_candidates_from_rows(
            [row for row in stage_summary_rows if isinstance(row, dict)],
            source_prefix="stage_summary_rows",
        )
    )

    dataset_manifest_path = str(
        copied_artifacts.get("dataset_manifest_json", "")
        or artifact_paths.get("dataset_manifest_json", "")
        or ""
    ).strip()
    if dataset_manifest_path:
        payload = _read_json(Path(dataset_manifest_path))
        manifest_candidates: list[tuple[Any, str]] = [
            (payload.get("target_count"), "dataset_manifest_json.target_count"),
            (payload.get("num_targets"), "dataset_manifest_json.num_targets"),
            (payload.get("sample_count"), "dataset_manifest_json.sample_count"),
            (payload.get("n_samples"), "dataset_manifest_json.n_samples"),
            (
                len(payload.get("evaluation_files", []))
                if isinstance(payload.get("evaluation_files", []), list)
                else None,
                "dataset_manifest_json.evaluation_files",
            ),
            (
                len(payload.get("selected_paths", []))
                if isinstance(payload.get("selected_paths", []), list)
                else None,
                "dataset_manifest_json.selected_paths",
            ),
            (
                len(payload.get("records", []))
                if isinstance(payload.get("records", []), list)
                else None,
                "dataset_manifest_json.records",
            ),
        ]
        for value, source in manifest_candidates:
            _append_positive_int_candidate(candidates, value, source)

    if not candidates:
        return 0, ""
    best_value, best_source = max(
        candidates,
        key=lambda item: (item[0], item[1].count(".")),
    )
    return best_value, best_source


def _normalize_seed_value(value: Any) -> str:
    if isinstance(value, bool):
        return ""
    if _is_number(value):
        return str(int(value))
    text = str(value or "").strip()
    return text


def _format_signed_delta(value: float) -> str:
    for decimals in (4, 5, 6):
        formatted = f"{value:+.{decimals}f}"
        if value == 0.0 or round(value, decimals) != 0.0:
            return formatted
    return f"{value:+.6f}"


def _infer_seed_scope(parameter_rows: list[dict[str, Any]]) -> str:
    seed_values: set[str] = set()
    for row in parameter_rows or []:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name", "") or "").strip().lower()
        if "seed" not in name:
            continue
        value = _normalize_seed_value(row.get("value", ""))
        if value:
            seed_values.add(value)
    if len(seed_values) > 1:
        return "multi_seed"
    if len(seed_values) == 1:
        return "single_seed"
    return "unknown"


def _seed_signals_from_payload(payload: Any) -> tuple[set[str], bool]:
    seed_values: set[str] = set()
    same_seed_signal = False

    def _walk(node: Any) -> None:
        nonlocal same_seed_signal
        if isinstance(node, dict):
            for key, value in node.items():
                normalized_key = str(key or "").strip().lower()
                if normalized_key == "same_seed" and value is True:
                    same_seed_signal = True
                if normalized_key == "seed" or normalized_key.endswith("_seed"):
                    normalized_value = _normalize_seed_value(value)
                    if normalized_value:
                        seed_values.add(normalized_value)
                _walk(value)
        elif isinstance(node, list):
            for item in node:
                _walk(item)

    _walk(payload)
    return seed_values, same_seed_signal


def _seed_signals_from_generated_sources(package_root: Path) -> tuple[set[str], bool]:
    seed_values: set[str] = set()
    same_seed_signal = False
    if not isinstance(package_root, Path) or not package_root.exists():
        return seed_values, same_seed_signal

    generated_dir = package_root / "artifacts" / "generated"
    if not generated_dir.exists():
        return seed_values, same_seed_signal

    seed_api_markers = (
        "random.seed(",
        "np.random.seed(",
        "torch.manual_seed(",
        "torch.cuda.manual_seed_all(",
    )
    literal_seed_patterns = (
        re.compile(r"(?m)\bSEED\s*=\s*(-?\d+)\b"),
        re.compile(r"(?m)\bseed\s*=\s*(-?\d+)\b"),
        re.compile(r"(?m)\bset_seeds\(\s*(-?\d+)\s*\)"),
        re.compile(r"(?m)\b_set_seeds\(\s*(-?\d+)\s*\)"),
    )

    for candidate in sorted(generated_dir.glob("*.py")):
        if not candidate.is_file():
            continue
        source_text = _read_text(candidate)
        if not source_text:
            continue
        if any(marker in source_text for marker in seed_api_markers):
            same_seed_signal = True
        for pattern in literal_seed_patterns:
            for match in pattern.finditer(source_text):
                normalized_value = _normalize_seed_value(match.group(1))
                if normalized_value:
                    seed_values.add(normalized_value)

    return seed_values, same_seed_signal


def _infer_seed_scope_from_artifacts(
    *,
    artifact_paths: dict[str, str],
    copied_artifacts: dict[str, str],
    fallback_paths: dict[str, str],
    stage_summary_rows: list[dict[str, Any]],
    final_result_summary: dict[str, Any],
) -> str:
    del final_result_summary
    candidate_paths: list[Path] = []

    def _append_candidate(path_text: Any) -> None:
        text = str(path_text or "").strip()
        if not text:
            return
        candidate = _workspace_to_host_path(text)
        if candidate.exists() and candidate not in candidate_paths:
            candidate_paths.append(candidate)

    for mapping in (copied_artifacts, artifact_paths, fallback_paths):
        if not isinstance(mapping, dict):
            continue
        _append_candidate(mapping.get("run_manifest_json"))
        _append_candidate(mapping.get("final_closure_json"))
        _append_candidate(mapping.get("experiment_materials_handoff_json"))

    for row in stage_summary_rows:
        if not isinstance(row, dict):
            continue
        artifact_map = (
            row.get("artifact_paths", {})
            if isinstance(row.get("artifact_paths", {}), dict)
            else {}
        )
        _append_candidate(artifact_map.get("run_manifest_json"))

    package_root = Path(str(fallback_paths.get("package_root", "") or "").strip())
    if package_root.exists():
        for candidate in sorted(
            (package_root / "artifacts" / "stages").glob("*/run_manifest.json")
        ):
            if candidate.is_file() and candidate not in candidate_paths:
                candidate_paths.append(candidate)

    seed_values: set[str] = set()
    same_seed_signal = False
    for candidate_path in candidate_paths:
        payload = _read_json(candidate_path)
        values, same_seed = _seed_signals_from_payload(payload)
        seed_values.update(values)
        same_seed_signal = same_seed_signal or same_seed

    generated_seed_values, generated_same_seed = _seed_signals_from_generated_sources(
        package_root
    )
    seed_values.update(generated_seed_values)
    same_seed_signal = same_seed_signal or generated_same_seed

    if len(seed_values) > 1:
        return "multi_seed"
    if len(seed_values) == 1:
        return "single_seed"
    if same_seed_signal:
        return "single_seed"
    return "unknown"


def _resolve_seed_scope_info(
    *,
    parameter_rows: list[dict[str, Any]],
    artifact_paths: dict[str, str],
    copied_artifacts: dict[str, str],
    fallback_paths: dict[str, str],
    stage_summary_rows: list[dict[str, Any]],
    final_result_summary: dict[str, Any],
) -> tuple[str, str]:
    seed_values: set[str] = set()
    for row in parameter_rows or []:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name", "") or "").strip().lower()
        if "seed" not in name:
            continue
        normalized_value = _normalize_seed_value(row.get("value", ""))
        if normalized_value:
            seed_values.add(normalized_value)
    if len(seed_values) > 1:
        return "multi_seed", "parameter_rows.seed"
    if len(seed_values) == 1:
        return "single_seed", "parameter_rows.seed"

    artifact_scope = _infer_seed_scope_from_artifacts(
        artifact_paths=artifact_paths,
        copied_artifacts=copied_artifacts,
        fallback_paths=fallback_paths,
        stage_summary_rows=stage_summary_rows,
        final_result_summary=final_result_summary,
    )
    if artifact_scope != "unknown":
        return artifact_scope, "artifact_run_manifest.seed"
    return "unknown", ""


def _infer_effect_direction(metric_name: str) -> str:
    lowered = str(metric_name or "").strip().lower()
    if not lowered:
        return "context_only"
    if any(token in lowered for token in ("improvement", "gain", "lift", "delta_gain")):
        return "higher_is_better"
    if any(
        token in lowered
        for token in ("loss", "error", "rmsd", "rmse", "mae", "runtime", "latency", "memory")
    ):
        return "lower_is_better"
    if any(
        token in lowered
        for token in (
            "accuracy",
            "acc",
            "auc",
            "f1",
            "precision",
            "recall",
            "tm",
            "score",
            "bleu",
            "rouge",
            "pearson",
            "spearman",
        )
    ):
        return "higher_is_better"
    if any(token in lowered for token in ("delta", "difference", "ratio")):
        return "context_only"
    return "context_only"


def _top_ranked_numeric_items(
    payload: dict[str, Any],
    *,
    limit: int,
    exclude_keys: set[str] | None = None,
) -> list[dict[str, Any]]:
    flattened = _flatten_numeric_metrics(payload)
    filtered: dict[str, float] = {}
    blocked = {str(item or "").strip() for item in (exclude_keys or set()) if str(item or "").strip()}
    for key, value in flattened.items():
        normalized = _clean_metric_name(key)
        if normalized in blocked:
            continue
        filtered[normalized] = value
    return _rank_display_metrics(filtered, limit=limit)


def _dedupe_compact_strings(values: list[str], *, limit: int) -> list[str]:
    deduped: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = _truncate_sentence(value, limit=220)
        if not text or text in seen:
            continue
        seen.add(text)
        deduped.append(text)
        if len(deduped) >= limit:
            break
    return deduped


def _collect_research_failure_cases(
    *,
    key_findings: list[str],
    evidence_stance: str,
) -> list[str]:
    negative_tokens = ("worse", "degrad", "failure", "limit", "mixed", "inconclusive", "risk")
    cases = [
        str(item or "").strip()
        for item in key_findings
        if any(token in str(item or "").lower() for token in negative_tokens)
    ]
    if not cases and evidence_stance in {"mixed", "negative"}:
        cases.append(_stance_summary_sentence(evidence_stance))
    return _dedupe_compact_strings(cases, limit=4)


def _choose_source_artifact(
    *,
    artifact_paths: dict[str, str],
    copied_artifacts: dict[str, str],
    fallback_paths: dict[str, str],
    preferred_keys: tuple[str, ...],
) -> str:
    return _choose_source_artifact_entry(
        artifact_paths=artifact_paths,
        copied_artifacts=copied_artifacts,
        fallback_paths=fallback_paths,
        preferred_keys=preferred_keys,
    )[1]


def _choose_source_artifact_entry(
    *,
    artifact_paths: dict[str, str],
    copied_artifacts: dict[str, str],
    fallback_paths: dict[str, str],
    preferred_keys: tuple[str, ...],
) -> tuple[str, str]:
    for key in preferred_keys:
        candidate = str(
            copied_artifacts.get(key, "")
            or artifact_paths.get(key, "")
            or fallback_paths.get(key, "")
            or ""
        ).strip()
        if candidate:
            return key, candidate
    return "", ""


def _collect_evidence_limitations(
    *,
    seed_scope: str,
    note_text: str = "",
    stage_status: str = "",
    dataset_or_panel: str = "",
) -> list[str]:
    limitations: list[str] = []
    if seed_scope == "single_seed":
        limitations.append("Single-seed evidence only.")
    elif seed_scope == "unknown":
        limitations.append("Seed scope is not explicit in the exported parameter summary.")
    if not dataset_or_panel or dataset_or_panel == "unknown_dataset":
        limitations.append("Dataset provenance could not be resolved from the exported manifests.")
    lowered_note = str(note_text or "").lower()
    if any(token in lowered_note for token in ("worse", "degrad", "limit", "mixed", "diagnostic")):
        limitations.append(str(note_text or "").strip())
    normalized_status = str(stage_status or "").strip().lower()
    if normalized_status and normalized_status not in {"completed", "passed", "satisfied"}:
        limitations.append(f"Stage status is {stage_status}.")
    return _dedupe_compact_strings(limitations, limit=3)


def _build_research_metric_rows(numeric_metrics: dict[str, float]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    ranked_rows = _rank_display_metrics(numeric_metrics, limit=12)
    metric_rows = [
        {
            "metric_name": str(item.get("name", "") or "").strip(),
            "metric_value": float(item.get("value", 0.0) or 0.0),
            "effect_direction": _infer_effect_direction(str(item.get("name", "") or "").strip()),
            "is_baseline_metric": str(item.get("name", "") or "").strip().startswith("baseline_"),
        }
        for item in ranked_rows
        if str(item.get("name", "") or "").strip()
    ]
    return metric_rows[:6], metric_rows[6:12]


def _build_research_packet_artifact_index(
    *,
    artifact_paths: dict[str, str],
    copied_artifacts: dict[str, str],
    copied_stage_artifacts: list[dict[str, str]],
    copied_executable_sources: list[dict[str, str]],
    final_closure_path: Path,
    materials_handoff_path: Path,
    project_paper_path: Path,
) -> dict[str, Any]:
    return {
        "canonical_artifacts": {
            key: str(copied_artifacts.get(key, "") or artifact_paths.get(key, "") or "").strip()
            for key in sorted(
                {
                    *artifact_paths.keys(),
                    *copied_artifacts.keys(),
                }
            )
            if str(copied_artifacts.get(key, "") or artifact_paths.get(key, "") or "").strip()
        },
        "package_exports": {
            "final_closure_json": str(final_closure_path),
            "experiment_materials_handoff_json": str(materials_handoff_path),
            "paper_markdown": str(project_paper_path),
        },
        "copied_stage_artifact_count": len(copied_stage_artifacts),
        "copied_executable_source_count": len(copied_executable_sources),
    }


def _build_research_packet_seed_payload(
    *,
    goal: str,
    hypothesis: str,
    domain: str,
    paper_source_mode: str,
    final_objective_summary: dict[str, Any],
    normalized_markdown: dict[str, Any],
    shared_context: dict[str, Any],
    numeric_metrics: dict[str, float],
    artifact_paths: dict[str, str],
    copied_artifacts: dict[str, str],
    copied_stage_artifacts: list[dict[str, str]],
    copied_executable_sources: list[dict[str, str]],
    final_closure_path: Path,
    materials_handoff_path: Path,
    project_paper_path: Path,
    stage_summary_rows: list[dict[str, Any]],
    parameter_rows: list[dict[str, Any]],
    ablation_rows: list[dict[str, Any]],
    reference_candidates: list[dict[str, Any]],
) -> dict[str, Any]:
    final_result_summary = (
        shared_context.get("final_result_summary", {})
        if isinstance(shared_context.get("final_result_summary", {}), dict)
        else {}
    )
    sections = (
        normalized_markdown.get("sections", {})
        if isinstance(normalized_markdown.get("sections", {}), dict)
        else {}
    )
    primary_metrics, secondary_metrics = _build_research_metric_rows(numeric_metrics)
    artifact_index = _build_research_packet_artifact_index(
        artifact_paths=artifact_paths,
        copied_artifacts=copied_artifacts,
        copied_stage_artifacts=copied_stage_artifacts,
        copied_executable_sources=copied_executable_sources,
        final_closure_path=final_closure_path,
        materials_handoff_path=materials_handoff_path,
        project_paper_path=project_paper_path,
    )
    methodology_text = str(sections.get("methodology", "") or "").strip()
    if not methodology_text:
        methodology_text = str(shared_context.get("hypothesis", "") or "").strip()
    primary_reference_candidates, secondary_reference_candidates = _split_reference_candidates(
        reference_candidates if isinstance(reference_candidates, list) else [],
    )
    venue_config = get_writeup_venue_config(None)

    return {
        "schema_version": RESEARCH_PACKET_SCHEMA_VERSION,
        "paper_title": str(shared_context.get("paper_title", "") or "").strip(),
        "research_question": str(goal or "").strip(),
        "hypothesis": str(hypothesis or "").strip(),
        "domain": str(domain or "").strip(),
        "method_summary": _truncate_sentence(methodology_text, limit=400),
        "experiment_protocol": {
            "paper_source_mode": str(paper_source_mode or "").strip(),
            "final_objective_status": str(
                final_objective_summary.get("final_objective_status", "") or ""
            ).strip(),
            "paper_gate_decision": str(
                shared_context.get("paper_gate_decision", "") or ""
            ).strip(),
            "stage_path": [
                {
                    "stage_name": str(row.get("stage_name", "") or "").strip(),
                    "final_status": str(row.get("final_status", "") or "").strip(),
                    "faithfulness_status": str(row.get("faithfulness_status", "") or "").strip(),
                }
                for row in stage_summary_rows[:8]
                if isinstance(row, dict)
                and str(row.get("stage_name", "") or "").strip()
            ],
            "parameter_rows": [
                row for row in parameter_rows[:8] if isinstance(row, dict)
            ],
            "ablation_components": [
                str(
                    row.get("ablation_name", "")
                    or row.get("component", "")
                    or row.get("variant", "")
                    or ""
                ).strip()
                for row in ablation_rows[:8]
                if isinstance(row, dict)
                and str(
                    row.get("ablation_name", "")
                    or row.get("component", "")
                    or row.get("variant", "")
                    or ""
                ).strip()
            ],
        },
        "primary_metrics": primary_metrics,
        "secondary_metrics": secondary_metrics,
        "failure_cases": _collect_research_failure_cases(
            key_findings=(
                shared_context.get("key_findings", [])
                if isinstance(shared_context.get("key_findings", []), list)
                else []
            ),
            evidence_stance=str(shared_context.get("evidence_stance", "") or "").strip(),
        ),
        "constraints": {
            "venue": str(venue_config.get("slug", "") or "").strip(),
            "page_limit": int(PaperConfig.MULTIMODAL_PAGE_LIMIT),
            "main_text_page_target": int(
                getattr(
                    PaperConfig,
                    "MULTIMODAL_MAIN_TEXT_PAGE_TARGET",
                    PaperConfig.MULTIMODAL_PAGE_LIMIT,
                )
            ),
            "main_text_page_policy": str(
                getattr(PaperConfig, "MULTIMODAL_MAIN_TEXT_PAGE_POLICY", "exact") or "exact"
            ).strip().lower()
            or "exact",
            "main_text_page_constraint": "hard",
            "main_text_page_target_mode": (
                "upper_bound"
                if str(
                    getattr(PaperConfig, "MULTIMODAL_MAIN_TEXT_PAGE_POLICY", "exact")
                    or "exact"
                ).strip().lower()
                == "upper_bound"
                else "exact"
            ),
            "citation_style": str(
                venue_config.get("citation_style", "") or "unspecified"
            ).strip(),
            "prompt_budget_chars": {
                "strategy": "sectional",
                "configured": {
                    "main": int(PaperConfig.MULTIMODAL_PROMPT_BUDGET_MAIN),
                    "section": int(PaperConfig.MULTIMODAL_PROMPT_BUDGET_SECTION),
                    "reflection": int(PaperConfig.MULTIMODAL_PROMPT_BUDGET_REFLECTION),
                    "citation": int(PaperConfig.MULTIMODAL_PROMPT_BUDGET_CITATION),
                },
                "observed": {
                    "shared_context": _json_char_count(shared_context),
                    "core_brief": 0,
                    "section_briefs": 0,
                    "section_inputs_total": 0,
                },
            },
        },
        "artifact_index": artifact_index,
        "reference_candidates": [
            {
                "cite_key": candidate.get("cite_key", ""),
                "title": candidate.get("title", ""),
                "authors": candidate.get("authors", []),
                "venue": candidate.get("venue", ""),
                "year": candidate.get("year", ""),
            }
            for candidate in primary_reference_candidates[:8]
            if isinstance(candidate, dict)
        ],
        "secondary_reference_candidates": [
            {
                "cite_key": candidate.get("cite_key", ""),
                "title": candidate.get("title", ""),
                "authors": candidate.get("authors", []),
                "venue": candidate.get("venue", ""),
                "year": candidate.get("year", ""),
            }
            for candidate in secondary_reference_candidates[:8]
            if isinstance(candidate, dict)
        ],
        "artifact_plan_summary": [],
        "appendix_repro_summary": {
            "dataset_split_rows": [],
            "cohort_target_rows": [],
            "protocol_rows": [],
            "artifact_index_rows": [],
        },
        "final_result_summary": final_result_summary,
    }


def _enrich_research_packet_payload(
    *,
    research_packet: dict[str, Any],
    artifact_plan: dict[str, Any],
    appendix_support: dict[str, Any],
    core_brief: dict[str, Any],
    section_briefs: dict[str, Any],
    section_inputs: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    payload = deepcopy(research_packet if isinstance(research_packet, dict) else {})
    constraints = (
        payload.get("constraints", {})
        if isinstance(payload.get("constraints", {}), dict)
        else {}
    )
    prompt_budget_chars = (
        constraints.get("prompt_budget_chars", {})
        if isinstance(constraints.get("prompt_budget_chars", {}), dict)
        else {}
    )
    observed = (
        prompt_budget_chars.get("observed", {})
        if isinstance(prompt_budget_chars.get("observed", {}), dict)
        else {}
    )
    observed["core_brief"] = _json_char_count(core_brief)
    observed["section_briefs"] = _json_char_count(section_briefs)
    observed["section_inputs_total"] = _json_char_count(section_inputs)
    prompt_budget_chars["observed"] = observed
    constraints["prompt_budget_chars"] = prompt_budget_chars
    payload["constraints"] = constraints
    payload["artifact_plan_summary"] = (
        artifact_plan.get("artifacts", [])
        if isinstance(artifact_plan.get("artifacts", []), list)
        else []
    )[:12]
    payload["appendix_repro_summary"] = {
        "dataset_split_rows": (
            appendix_support.get("dataset_split_rows", [])
            if isinstance(appendix_support.get("dataset_split_rows", []), list)
            else []
        ),
        "cohort_target_rows": (
            appendix_support.get("cohort_target_rows", [])
            if isinstance(appendix_support.get("cohort_target_rows", []), list)
            else []
        ),
        "protocol_rows": (
            appendix_support.get("protocol_rows", [])
            if isinstance(appendix_support.get("protocol_rows", []), list)
            else []
        ),
        "artifact_index_rows": (
            appendix_support.get("artifact_index_rows", [])
            if isinstance(appendix_support.get("artifact_index_rows", []), list)
            else []
        ),
    }
    return payload


def _build_final_metric_evidence_rows(
    *,
    numeric_metrics: dict[str, float],
    artifact_paths: dict[str, str],
    copied_artifacts: dict[str, str],
    fallback_paths: dict[str, str],
    dataset_label: str,
    seed_scope: str,
    seed_scope_source: str,
    target_count: int,
    target_count_source: str,
    domain_metadata: dict[str, Any],
    run_id: str,
    source_stage: str,
    main_metric_names: list[str] | None = None,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    prioritized_main_metric_names = {
        str(metric_name or "").strip()
        for metric_name in (main_metric_names or [])
        if str(metric_name or "").strip()
    }
    ranked_metrics = _rank_display_metrics(
        numeric_metrics,
        limit=max(4, min(12, len(numeric_metrics))),
    )
    for index, item in enumerate(ranked_metrics):
        metric_name = str(item.get("name", "") or "").strip()
        if not metric_name:
            continue
        metric_value = float(item.get("value", 0.0) or 0.0)
        source_artifact_key, source_artifact = _choose_source_artifact_entry(
            artifact_paths=artifact_paths,
            copied_artifacts=copied_artifacts,
            fallback_paths=fallback_paths,
            preferred_keys=("final_closure_json", "metrics_json", "structured_metrics_json"),
        )
        rows.append(
            {
                "evidence_id": f"final_metric_{index + 1}",
                "evidence_type": "final_metric",
                "claim_candidate": _truncate_sentence(
                    f"Final exported performance reports {metric_name}={metric_value:.4f} on {dataset_label}.",
                    limit=220,
                ),
                "metric_name": metric_name,
                "metric_value": metric_value,
                "effect_direction": _infer_effect_direction(metric_name),
                "dataset_or_panel": dataset_label,
                "split": "",
                "cohort": "",
                "subset": "final_result_summary",
                "baseline": "",
                "variant": "final_export",
                "component": "",
                "run_id": str(run_id or "").strip(),
                "source_stage": str(source_stage or "").strip(),
                "target_count": target_count,
                "target_count_source": str(target_count_source or "").strip(),
                "seed_scope": seed_scope,
                "seed_scope_source": str(seed_scope_source or "").strip(),
                "confidence_summary": "Final exported metric row from the package assembly inputs.",
                "source_artifact": source_artifact,
                "source_artifact_key": str(source_artifact_key or "").strip(),
                "source_section": "experiments",
                "recommended_usage": (
                    "main"
                    if metric_name in prioritized_main_metric_names
                    else "appendix"
                    if prioritized_main_metric_names
                    else "main"
                    if index < 2
                    else "appendix"
                ),
                "domain_metadata": domain_metadata,
                "limitations": _collect_evidence_limitations(
                    seed_scope=seed_scope,
                    dataset_or_panel=dataset_label,
                ),
                "figure_ready": True,
            }
        )
    return rows


def _build_metric_pair_evidence_rows(
    *,
    final_result_summary: dict[str, Any],
    metric_pairs: list[dict[str, Any]],
    stage4_exploration_summary: dict[str, Any],
    ablation_summary: dict[str, Any],
    shared_context: dict[str, Any],
    artifact_paths: dict[str, str],
    copied_artifacts: dict[str, str],
    fallback_paths: dict[str, str],
    dataset_label: str,
    seed_scope: str,
    seed_scope_source: str,
    target_count: int,
    target_count_source: str,
    domain_metadata: dict[str, Any],
    run_id: str,
    source_stage: str,
) -> list[dict[str, Any]]:
    def _format_signed_delta(value: float) -> str:
        for decimals in (4, 5, 6):
            formatted = f"{value:+.{decimals}f}"
            if value == 0.0 or round(value, decimals) != 0.0:
                return formatted
        return f"{value:+.6f}"

    rows: list[dict[str, Any]] = []
    source_artifact_key, source_artifact = _choose_source_artifact_entry(
        artifact_paths=artifact_paths,
        copied_artifacts=copied_artifacts,
        fallback_paths=fallback_paths,
        preferred_keys=("final_closure_json", "metrics_json", "structured_metrics_json"),
    )
    comparison_pairs = _build_primary_comparison_pairs(
        final_result_summary=final_result_summary,
        stage4_exploration_summary=stage4_exploration_summary,
        ablation_summary=ablation_summary,
        shared_context=shared_context,
        metric_pairs=metric_pairs,
        limit=4,
    )
    for index, pair in enumerate(comparison_pairs):
        if not isinstance(pair, dict):
            continue
        metric_name = str(pair.get("metric_name", "") or "").strip()
        baseline_metric_name = str(pair.get("baseline_metric_name", "") or "").strip()
        if not metric_name:
            continue
        model_value = float(pair.get("model_value", 0.0) or 0.0)
        baseline_value = float(pair.get("baseline_value", 0.0) or 0.0)
        delta = float(pair.get("delta", 0.0) or 0.0)
        subset = str(pair.get("subset", "") or "final_result_summary").strip()
        label = str(pair.get("label", "") or "").strip()
        row_target_count = (
            max(0, int(pair.get("target_count", 0)))
            if _is_number(pair.get("target_count"))
            else target_count
        )
        row_target_count_source = (
            "stage4_exploration_summary.multi_dataset_validation.target_count"
            if _is_number(pair.get("target_count"))
            else target_count_source
        )
        rows.append(
            {
                "evidence_id": f"paired_metric_{index + 1}",
                "evidence_type": "paired_metric",
                "claim_candidate": _truncate_sentence(
                    (
                        f"On {label or subset}, compared with {baseline_metric_name}, the exported model reports "
                        f"{metric_name}={model_value:.4f} (delta {_format_signed_delta(delta)})."
                    ),
                    limit=220,
                ),
                "metric_name": metric_name,
                "source_metric_name": str(
                    pair.get("source_metric_name", "") or metric_name
                ).strip(),
                "metric_value": model_value,
                "effect_direction": _infer_effect_direction(metric_name),
                "dataset_or_panel": dataset_label,
                "split": "",
                "cohort": label,
                "subset": subset,
                "baseline": baseline_metric_name,
                "baseline_value": baseline_value,
                "model_value": model_value,
                "delta": delta,
                "variant": str(pair.get("model_variant", "") or "final_export").strip(),
                "component": "",
                "run_id": str(run_id or "").strip(),
                "source_stage": str(source_stage or "").strip(),
                "target_count": row_target_count,
                "target_count_source": str(row_target_count_source or "").strip(),
                "seed_scope": seed_scope,
                "seed_scope_source": str(seed_scope_source or "").strip(),
                "confidence_summary": "Paired baseline-versus-model metric comparison exported from canonical metrics artifacts.",
                "source_artifact": source_artifact,
                "source_artifact_key": str(source_artifact_key or "").strip(),
                "source_section": "experiments",
                "recommended_usage": "main",
                "domain_metadata": domain_metadata,
                "limitations": _collect_evidence_limitations(
                    seed_scope=seed_scope,
                    dataset_or_panel=dataset_label,
                ),
                "figure_ready": True,
            }
        )
    return rows


def _build_stage_metric_evidence_rows(
    *,
    stage_summary_rows: list[dict[str, Any]],
    fallback_paths: dict[str, str],
    seed_scope: str,
    seed_scope_source: str,
    dataset_label: str,
    target_count: int,
    target_count_source: str,
    domain_metadata: dict[str, Any],
    run_id: str,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for index, row in enumerate(stage_summary_rows[:6]):
        if not isinstance(row, dict):
            continue
        stage_name = str(row.get("stage_name", "") or "").strip()
        if not stage_name:
            continue
        key_metrics = (
            row.get("key_metrics", {})
            if isinstance(row.get("key_metrics", {}), dict)
            else {}
        )
        preferred_metric_name = _preferred_stage_summary_metric_name(key_metrics)
        if preferred_metric_name and _is_number(key_metrics.get(preferred_metric_name)):
            metric_name = str(preferred_metric_name or "").strip()
            metric_value = float(key_metrics.get(preferred_metric_name, 0.0) or 0.0)
        else:
            ranked_metrics = _top_ranked_numeric_items(
                key_metrics,
                limit=1,
            )
            if not ranked_metrics:
                continue
            metric_name = str(ranked_metrics[0].get("name", "") or "").strip()
            metric_value = float(ranked_metrics[0].get("value", 0.0) or 0.0)
        if not metric_name:
            continue
        artifact_paths = (
            row.get("artifact_paths", {})
            if isinstance(row.get("artifact_paths", {}), dict)
            else {}
        )
        row_target_count = (
            max(0, int(row.get("target_count", 0)))
            if _is_number(row.get("target_count"))
            else target_count
        )
        row_target_count_source = (
            "stage_summary_rows.target_count"
            if _is_number(row.get("target_count"))
            else target_count_source
        )
        package_root = Path(str(fallback_paths.get("package_root", "") or "").strip())
        package_stage_report = package_root / "artifacts" / "stages" / stage_name / "report.md"
        package_stage_metrics = package_root / "artifacts" / "stages" / stage_name / "metrics.json"
        source_artifact = ""
        if package_stage_report.exists():
            source_artifact = str(package_stage_report)
        elif package_stage_metrics.exists():
            source_artifact = str(package_stage_metrics)
        else:
            workspace_candidate = _workspace_to_host_path(
                artifact_paths.get("report_md", "") or artifact_paths.get("metrics_json", "")
            )
            if workspace_candidate.exists():
                source_artifact = str(workspace_candidate)
            else:
                source_artifact = str(
                    fallback_paths.get("experiment_materials_handoff_json", "")
                    or ""
                ).strip()
        stage_status = str(row.get("final_status", "") or "").strip()
        rows.append(
            {
                "evidence_id": f"stage_metric_{index + 1}",
                "evidence_type": "stage_metric",
                "claim_candidate": _truncate_sentence(
                    f"{stage_name} is summarized by {metric_name}={metric_value:.4f}.",
                    limit=220,
                ),
                "metric_name": metric_name,
                "metric_value": metric_value,
                "effect_direction": _infer_effect_direction(metric_name),
                "dataset_or_panel": dataset_label,
                "split": "",
                "cohort": "",
                "subset": stage_name,
                "baseline": "",
                "variant": stage_name,
                "component": "",
                "run_id": str(run_id or "").strip(),
                "source_stage": stage_name,
                "target_count": row_target_count,
                "target_count_source": str(row_target_count_source or "").strip(),
                "seed_scope": seed_scope,
                "seed_scope_source": str(seed_scope_source or "").strip(),
                "confidence_summary": (
                    "Stage summary row exported with completed status."
                    if stage_status.lower() == "completed"
                    else "Stage summary row exported without an explicit completed status."
                ),
                "source_artifact": source_artifact,
                "source_artifact_key": "stage_summary_rows.artifact_paths",
                "source_section": "experiments",
                "recommended_usage": "appendix"
                if "stage5" in stage_name or "stage4" in stage_name
                else "diagnostic_only",
                "domain_metadata": domain_metadata,
                "limitations": _collect_evidence_limitations(
                    seed_scope=seed_scope,
                    stage_status=stage_status,
                    dataset_or_panel=dataset_label,
                ),
                "figure_ready": True,
            }
        )
    return rows


def _build_ablation_evidence_rows(
    *,
    ablation_rows: list[dict[str, Any]],
    fallback_paths: dict[str, str],
    dataset_label: str,
    seed_scope: str,
    seed_scope_source: str,
    target_count: int,
    target_count_source: str,
    domain_metadata: dict[str, Any],
    run_id: str,
    source_stage: str,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for index, row in enumerate(
        [item for item in ablation_rows if isinstance(item, dict)]
    ):
        if not isinstance(row, dict):
            continue
        ranked_metrics = _top_ranked_numeric_items(
            row,
            limit=1,
            exclude_keys={"row_index"},
        )
        if not ranked_metrics:
            continue
        metric_name = str(ranked_metrics[0].get("name", "") or "").strip()
        metric_value = float(ranked_metrics[0].get("value", 0.0) or 0.0)
        variant_name = str(
            row.get("ablation_name", "")
            or row.get("component", "")
            or row.get("variant", "")
            or f"ablation_{index + 1}"
        ).strip()
        cohort = str(row.get("cohort", "") or "").strip()
        comparison = str(row.get("comparison", "") or "").strip()
        note_text = str(row.get("notes", "") or "").strip()
        semantic_key = _ablation_semantic_key(row, metric_name=metric_name)
        claim_scope = "Ablation component"
        if cohort or comparison:
            claim_scope = (
                f"Ablation component {variant_name}"
                + (f" on {cohort}" if cohort else "")
                + (f" under {comparison}" if comparison else "")
            )
        row_target_count = (
            max(0, int(row.get("target_count", 0)))
            if _is_number(row.get("target_count"))
            else target_count
        )
        row_target_count_source = (
            "ablation_rows.target_count"
            if _is_number(row.get("target_count"))
            else target_count_source
        )
        rows.append(
            {
                "evidence_id": f"ablation_metric_{index + 1}",
                "evidence_type": "ablation_metric",
                "claim_candidate": _truncate_sentence(
                    f"{claim_scope} reports {metric_name}={metric_value:.4f}.",
                    limit=220,
                ),
                "metric_name": metric_name,
                "metric_value": metric_value,
                "effect_direction": _infer_effect_direction(metric_name),
                "dataset_or_panel": dataset_label,
                "split": "",
                "subset": "ablation_summary",
                "baseline": "",
                "variant": variant_name,
                "component": str(row.get("component", "") or variant_name).strip(),
                "cohort": cohort,
                "comparison": comparison,
                "semantic_key": semantic_key,
                "run_id": str(run_id or "").strip(),
                "source_stage": str(source_stage or "").strip(),
                "target_count": row_target_count,
                "target_count_source": str(row_target_count_source or "").strip(),
                "seed_scope": seed_scope,
                "seed_scope_source": str(seed_scope_source or "").strip(),
                "confidence_summary": "Controlled ablation row exported from the structured summary table.",
                "source_artifact": str(
                    fallback_paths.get("experiment_materials_handoff_json", "")
                    or fallback_paths.get("final_closure_json", "")
                    or ""
                ).strip(),
                "source_artifact_key": "experiment_materials_handoff_json",
                "source_section": "experiments",
                "recommended_usage": "main",
                "domain_metadata": domain_metadata,
                "limitations": _collect_evidence_limitations(
                    seed_scope=seed_scope,
                    note_text=note_text,
                    dataset_or_panel=dataset_label,
                ),
                "figure_ready": True,
            }
        )
    return rows


def _research_packet_experiment_protocol(
    research_packet: dict[str, Any] | None,
) -> dict[str, Any]:
    packet = research_packet if isinstance(research_packet, dict) else {}
    return (
        packet.get("experiment_protocol", {})
        if isinstance(packet.get("experiment_protocol", {}), dict)
        else {}
    )


def _research_packet_stage_path_rows(
    research_packet: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    protocol = _research_packet_experiment_protocol(research_packet)
    rows = protocol.get("stage_path", []) if isinstance(protocol.get("stage_path", []), list) else []
    return [row for row in rows if isinstance(row, dict)]


def _research_packet_parameter_rows(
    research_packet: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    protocol = _research_packet_experiment_protocol(research_packet)
    rows = (
        protocol.get("parameter_rows", [])
        if isinstance(protocol.get("parameter_rows", []), list)
        else []
    )
    return [row for row in rows if isinstance(row, dict)]


def _research_packet_ablation_component_rows(
    research_packet: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    protocol = _research_packet_experiment_protocol(research_packet)
    components = (
        protocol.get("ablation_components", [])
        if isinstance(protocol.get("ablation_components", []), list)
        else []
    )
    rows: list[dict[str, Any]] = []
    for component in components:
        normalized = str(component or "").strip()
        if not normalized:
            continue
        rows.append(
            {
                "ablation_name": normalized,
                "component": normalized,
                "variant": normalized,
            }
        )
    return rows


def _research_packet_metric_rows(
    research_packet: dict[str, Any] | None,
    *,
    field_name: str,
) -> list[dict[str, Any]]:
    packet = research_packet if isinstance(research_packet, dict) else {}
    rows = packet.get(field_name, []) if isinstance(packet.get(field_name, []), list) else []
    return [row for row in rows if isinstance(row, dict)]


def _research_packet_numeric_metrics(
    research_packet: dict[str, Any] | None,
) -> dict[str, float]:
    values: dict[str, float] = {}
    for field_name in ("primary_metrics", "secondary_metrics"):
        for row in _research_packet_metric_rows(research_packet, field_name=field_name):
            metric_name = str(row.get("name", "") or row.get("metric_name", "") or "").strip()
            metric_value = row.get("value", row.get("metric_value"))
            if not metric_name or not _is_number(metric_value):
                continue
            values.setdefault(metric_name, float(metric_value))
    return values


def _research_packet_final_result_summary(
    research_packet: dict[str, Any] | None,
) -> dict[str, Any]:
    packet = research_packet if isinstance(research_packet, dict) else {}
    return (
        packet.get("final_result_summary", {})
        if isinstance(packet.get("final_result_summary", {}), dict)
        else {}
    )


def _research_packet_artifact_index(
    research_packet: dict[str, Any] | None,
) -> dict[str, Any]:
    packet = research_packet if isinstance(research_packet, dict) else {}
    return (
        packet.get("artifact_index", {})
        if isinstance(packet.get("artifact_index", {}), dict)
        else {}
    )


def _host_final_evidence_summary_rows(
    shared_context: dict[str, Any],
) -> list[dict[str, Any]]:
    summary = (
        shared_context.get("host_final_evidence_rows_summary", {})
        if isinstance(shared_context.get("host_final_evidence_rows_summary", {}), dict)
        else {}
    )
    rows = summary.get("rows", []) if isinstance(summary.get("rows", []), list) else []
    return [row for row in rows if isinstance(row, dict)]


def _host_final_evidence_row_prefix(
    *,
    source_stage: str,
    row_type: str,
) -> str:
    normalized_stage = str(source_stage or "").strip()
    normalized_row_type = str(row_type or "").strip()
    if normalized_stage == "stage5_component_ablation":
        return "ablation_metric"
    if normalized_row_type == "paired_row":
        return "paired_metric"
    if normalized_row_type in {"parameter_row", "limitation_row"}:
        return "stage_metric"
    if normalized_stage in {
        "stage3_systematic_tuning",
        "stage4_research_exploration",
    }:
        return "stage_metric"
    return "final_metric"


def _host_final_evidence_claim_candidate(
    *,
    row: dict[str, Any],
    dataset_label: str,
    source_stage: str,
) -> str:
    row_type = str(row.get("row_type", "") or "").strip()
    metric_name = str(row.get("metric_name", "") or "").strip()
    limitation = str(row.get("limitation", "") or "").strip()
    name = str(row.get("name", "") or "").strip()
    value = row.get("value")
    metric_value = row.get("metric_value")
    if row_type == "limitation_row" and limitation:
        return _truncate_sentence(
            f"Host-final limitation retained for diagnostics: {limitation}.",
            limit=220,
        )
    if row_type == "parameter_row" and name:
        if value not in {None, ""}:
            return _truncate_sentence(
                f"Host-final parameter evidence recorded {name}={value} for {source_stage or 'the exported stage'}.",
                limit=220,
            )
        return _truncate_sentence(
            f"Host-final parameter evidence recorded {name} for {source_stage or 'the exported stage'}.",
            limit=220,
        )
    if metric_name and _is_number(metric_value):
        return _truncate_sentence(
            (
                f"Host-final evidence reports {metric_name}={float(metric_value):.4f}"
                f" on {dataset_label or str(row.get('dataset_id', '') or 'the exported dataset').strip()}."
            ),
            limit=220,
        )
    return _truncate_sentence(
        f"Host-final evidence row retained from {source_stage or 'the exported stage'}.",
        limit=220,
    )


def _host_final_evidence_limitations(row: dict[str, Any]) -> list[str]:
    limitations: list[str] = []
    limitation = str(row.get("limitation", "") or "").strip()
    if limitation:
        limitations.append(limitation)
    promotion_status = str(row.get("promotion_status", "") or "").strip()
    recommended_usage = str(row.get("recommended_usage", "") or "").strip()
    if promotion_status == "rejected_for_claim":
        limitations.append("Rejected for claim promotion by host-final artifact validation.")
    elif recommended_usage == "diagnostic_only":
        limitations.append("Retained for diagnostic use only by host-final artifact validation.")
    return _dedupe_compact_strings(limitations, limit=3)


def _build_host_final_evidence_rows(
    *,
    summary_rows: list[dict[str, Any]],
    dataset_label: str,
    target_count: int,
    target_count_source: str,
    seed_scope: str,
    seed_scope_source: str,
    domain_metadata: dict[str, Any],
    run_id: str,
    fallback_paths: dict[str, str],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    counters: dict[str, int] = {}
    for summary_row in summary_rows:
        source_stage = str(summary_row.get("source_stage", "") or "").strip()
        row_type = str(summary_row.get("row_type", "") or "").strip()
        prefix = _host_final_evidence_row_prefix(
            source_stage=source_stage,
            row_type=row_type,
        )
        counters[prefix] = counters.get(prefix, 0) + 1
        evidence_id = f"{prefix}_{counters[prefix]}"
        target_count_value = (
            max(0, int(summary_row.get("target_count", 0)))
            if _is_number(summary_row.get("target_count"))
            else target_count
        )
        target_count_source_value = (
            "host_final_evidence_rows_summary.rows.target_count"
            if _is_number(summary_row.get("target_count"))
            else str(target_count_source or "").strip()
        )
        seed_scope_value = str(summary_row.get("seed_scope", "") or "").strip() or seed_scope
        seed_scope_source_value = (
            "host_final_evidence_rows_summary.rows.seed_scope"
            if str(summary_row.get("seed_scope", "") or "").strip()
            else str(seed_scope_source or "").strip()
        )
        source_artifact = str(summary_row.get("source_artifact", "") or "").strip()
        if not source_artifact:
            source_artifact = str(
                fallback_paths.get("experiment_materials_handoff_json", "")
                or fallback_paths.get("final_closure_json", "")
                or ""
            ).strip()
        evidence_type = prefix
        metric_name = str(summary_row.get("metric_name", "") or "").strip()
        metric_value = (
            float(summary_row.get("metric_value", 0.0))
            if _is_number(summary_row.get("metric_value"))
            else 0.0
        )
        baseline_id = str(summary_row.get("baseline_id", "") or "").strip()
        variant_id = str(summary_row.get("variant_id", "") or "").strip()
        comparison_group_id = str(summary_row.get("comparison_group_id", "") or "").strip()
        recommended_usage = str(summary_row.get("recommended_usage", "") or "").strip()
        promotion_status = str(summary_row.get("promotion_status", "") or "").strip()
        rows.append(
            {
                "evidence_id": evidence_id,
                "evidence_type": evidence_type,
                "host_row_locator": str(summary_row.get("row_locator", "") or "").strip(),
                "row_id": str(summary_row.get("row_id", "") or "").strip(),
                "row_type": row_type,
                "claim_candidate": _host_final_evidence_claim_candidate(
                    row=summary_row,
                    dataset_label=dataset_label,
                    source_stage=source_stage,
                ),
                "metric_name": metric_name,
                "metric_value": metric_value,
                "effect_direction": _infer_effect_direction(metric_name),
                "dataset_or_panel": str(
                    summary_row.get("dataset_id", "") or dataset_label or ""
                ).strip(),
                "split": "",
                "cohort": comparison_group_id,
                "subset": comparison_group_id or row_type or source_stage,
                "baseline": baseline_id,
                "variant": variant_id or row_type or source_stage,
                "component": variant_id,
                "run_id": str(run_id or "").strip(),
                "source_stage": source_stage,
                "target_count": target_count_value,
                "target_count_source": target_count_source_value,
                "seed_scope": seed_scope_value or "unknown",
                "seed_scope_source": seed_scope_source_value,
                "confidence_summary": (
                    "Host-final evidence row retained for diagnostics."
                    if promotion_status == "rejected_for_claim"
                    else "Host-final evidence row exported from artifact validation."
                ),
                "source_artifact": source_artifact,
                "source_artifact_key": "host_final_evidence_rows_summary",
                "source_section": "experiments",
                "recommended_usage": recommended_usage,
                "promotion_status": promotion_status,
                "host_claimability_tier": str(
                    summary_row.get("host_claimability_tier", "") or ""
                ).strip(),
                "retain_for_diagnostics": bool(
                    summary_row.get("retain_for_diagnostics", False)
                ),
                "domain_metadata": domain_metadata,
                "limitations": _host_final_evidence_limitations(summary_row),
                "figure_ready": recommended_usage in {"main", "appendix"},
            }
        )
    return rows


def _build_evidence_ledger_payload(
    *,
    experiment_id: str,
    domain: str,
    research_packet: dict[str, Any] | None,
    shared_context: dict[str, Any],
    numeric_metrics: dict[str, float],
    metric_pairs: list[dict[str, Any]],
    artifact_paths: dict[str, str],
    copied_artifacts: dict[str, str],
    final_closure_path: Path,
    materials_handoff_path: Path,
    stage_summary_rows: list[dict[str, Any]],
    parameter_rows: list[dict[str, Any]],
    ablation_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    research_packet_final_result = _research_packet_final_result_summary(research_packet)
    final_result_summary = (
        research_packet_final_result
        or (
            shared_context.get("final_result_summary", {})
            if isinstance(shared_context.get("final_result_summary", {}), dict)
            else {}
        )
    )
    packet_numeric_metrics = _research_packet_numeric_metrics(research_packet)
    effective_numeric_metrics = packet_numeric_metrics or numeric_metrics
    packet_parameter_rows = _research_packet_parameter_rows(research_packet)
    effective_parameter_rows = packet_parameter_rows or parameter_rows
    packet_stage_summary_rows = _research_packet_stage_path_rows(research_packet)
    effective_stage_summary_rows = stage_summary_rows or packet_stage_summary_rows
    packet_ablation_rows = _research_packet_ablation_component_rows(research_packet)
    effective_ablation_rows = ablation_rows or packet_ablation_rows
    packet_artifact_index = _research_packet_artifact_index(research_packet)
    dataset_label = _extract_dataset_label(
        artifact_paths=artifact_paths,
        copied_artifacts=copied_artifacts,
        final_result_summary=final_result_summary,
        domain=domain,
    )
    target_count, target_count_source = _resolve_target_count_info(
        shared_context=shared_context,
        artifact_paths=artifact_paths,
        copied_artifacts=copied_artifacts,
        final_result_summary=final_result_summary,
        stage_summary_rows=effective_stage_summary_rows,
        ablation_rows=effective_ablation_rows,
    )
    fallback_paths = {
        "final_closure_json": str(final_closure_path),
        "experiment_materials_handoff_json": str(materials_handoff_path),
        "package_root": str(final_closure_path.parent),
    }
    seed_scope, seed_scope_source = _resolve_seed_scope_info(
        parameter_rows=effective_parameter_rows,
        artifact_paths=artifact_paths,
        copied_artifacts=copied_artifacts,
        fallback_paths=fallback_paths,
        stage_summary_rows=effective_stage_summary_rows,
        final_result_summary=final_result_summary,
    )
    stage4_exploration_summary = (
        shared_context.get("stage4_exploration_summary", {})
        if isinstance(shared_context.get("stage4_exploration_summary", {}), dict)
        else {}
    )
    ablation_summary = (
        shared_context.get("ablation_summary", {})
        if isinstance(shared_context.get("ablation_summary", {}), dict)
        else {}
    )
    preferred_final_metric_names = _core_comparison_source_metric_names(
        final_result_summary=final_result_summary,
        ablation_summary=ablation_summary,
        shared_context=shared_context,
    )
    run_id = str(
        (
            packet_artifact_index.get("package_exports", {})
            if isinstance(packet_artifact_index.get("package_exports", {}), dict)
            else {}
        ).get("run_id", "")
        or (
            shared_context.get("artifact_path_index", {}).get("run_id", "")
            if isinstance(shared_context.get("artifact_path_index", {}), dict)
            else ""
        )
    ).strip() or str(experiment_id or "").strip()
    source_stage = str(final_result_summary.get("stage_name", "") or "").strip()
    domain_metadata = {
        "domain": str(shared_context.get("domain", "") or domain or "").strip(),
        "domain_key": str(shared_context.get("domain_key", "") or "").strip(),
        "domain_name": str(
            (
                shared_context.get("domain_context", {})
                if isinstance(shared_context.get("domain_context", {}), dict)
                else {}
            ).get("name", "")
            or ""
        ).strip(),
    }
    host_final_summary_rows = _host_final_evidence_summary_rows(shared_context)
    if host_final_summary_rows:
        evidence_rows = _build_host_final_evidence_rows(
            summary_rows=host_final_summary_rows,
            dataset_label=dataset_label,
            target_count=target_count,
            target_count_source=target_count_source,
            seed_scope=seed_scope,
            seed_scope_source=seed_scope_source,
            domain_metadata=domain_metadata,
            run_id=run_id,
            fallback_paths=fallback_paths,
        )
    else:
        evidence_rows = []
        evidence_rows.extend(
            _build_final_metric_evidence_rows(
                numeric_metrics=effective_numeric_metrics,
                artifact_paths=artifact_paths,
                copied_artifacts=copied_artifacts,
                fallback_paths=fallback_paths,
                dataset_label=dataset_label,
                seed_scope=seed_scope,
                seed_scope_source=seed_scope_source,
                target_count=target_count,
                target_count_source=target_count_source,
                domain_metadata=domain_metadata,
                run_id=run_id,
                source_stage=source_stage,
                main_metric_names=preferred_final_metric_names,
            )
        )
        evidence_rows.extend(
            _build_metric_pair_evidence_rows(
                final_result_summary=final_result_summary,
                metric_pairs=metric_pairs,
                stage4_exploration_summary=stage4_exploration_summary,
                ablation_summary=ablation_summary,
                shared_context=shared_context,
                artifact_paths=artifact_paths,
                copied_artifacts=copied_artifacts,
                fallback_paths=fallback_paths,
                dataset_label=dataset_label,
                seed_scope=seed_scope,
                seed_scope_source=seed_scope_source,
                target_count=target_count,
                target_count_source=target_count_source,
                domain_metadata=domain_metadata,
                run_id=run_id,
                source_stage=source_stage,
            )
        )
        evidence_rows.extend(
            _build_stage_metric_evidence_rows(
                stage_summary_rows=effective_stage_summary_rows,
                fallback_paths=fallback_paths,
                seed_scope=seed_scope,
                seed_scope_source=seed_scope_source,
                dataset_label=dataset_label,
                target_count=target_count,
                target_count_source=target_count_source,
                domain_metadata=domain_metadata,
                run_id=run_id,
            )
        )
        evidence_rows.extend(
            _build_ablation_evidence_rows(
                ablation_rows=effective_ablation_rows,
                fallback_paths=fallback_paths,
                dataset_label=dataset_label,
                seed_scope=seed_scope,
                seed_scope_source=seed_scope_source,
                target_count=target_count,
                target_count_source=target_count_source,
                domain_metadata=domain_metadata,
                run_id=run_id,
                source_stage=source_stage or "stage5_component_ablation",
            )
        )
    return {
        "schema_version": EVIDENCE_LEDGER_SCHEMA_VERSION,
        "evidence_rows": evidence_rows,
    }


def _pick_key_finding(
    key_findings: list[str],
    *,
    include_tokens: tuple[str, ...] = (),
    exclude_tokens: tuple[str, ...] = (),
) -> str:
    candidates = [
        str(item or "").strip()
        for item in key_findings
        if str(item or "").strip()
    ]
    if not include_tokens and not exclude_tokens:
        return candidates[0] if candidates else ""
    for candidate in candidates:
        lowered = candidate.lower()
        if include_tokens and not any(token in lowered for token in include_tokens):
            continue
        if exclude_tokens and any(token in lowered for token in exclude_tokens):
            continue
        return candidate
    return ""


def _evidence_rows_with_prefix(
    evidence_rows: list[dict[str, Any]],
    prefix: str,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for row in evidence_rows:
        if not isinstance(row, dict):
            continue
        evidence_id = str(row.get("evidence_id", "") or "").strip()
        if evidence_id.startswith(prefix):
            rows.append(row)
    return rows


def _evidence_id_list(
    rows: list[dict[str, Any]],
    *,
    limit: int | None = None,
) -> list[str]:
    ids: list[str] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        evidence_id = str(row.get("evidence_id", "") or "").strip()
        if not evidence_id or evidence_id in ids:
            continue
        ids.append(evidence_id)
        if limit is not None and len(ids) >= limit:
            break
    return ids


def _evidence_row_recommended_usage(row: dict[str, Any]) -> str:
    if not isinstance(row, dict):
        return ""
    return str(row.get("recommended_usage", "") or "").strip()


def _evidence_row_promotion_status(row: dict[str, Any]) -> str:
    if not isinstance(row, dict):
        return ""
    return str(row.get("promotion_status", "") or "").strip()


def _evidence_row_supports_paper_facing_claim(row: dict[str, Any]) -> bool:
    if not isinstance(row, dict):
        return False
    if _evidence_row_promotion_status(row) == "rejected_for_claim":
        return False
    usage = _evidence_row_recommended_usage(row)
    if not usage:
        return True
    return usage in {"main", "appendix"}


def _evidence_row_supports_main_text_claim(row: dict[str, Any]) -> bool:
    if not _evidence_row_supports_paper_facing_claim(row):
        return False
    usage = _evidence_row_recommended_usage(row)
    if not usage:
        return True
    return usage == "main"


def _filter_claim_eligible_rows(
    rows: list[dict[str, Any]],
    *,
    main_text_only: bool = False,
) -> list[dict[str, Any]]:
    filtered: list[dict[str, Any]] = []
    predicate = (
        _evidence_row_supports_main_text_claim
        if main_text_only
        else _evidence_row_supports_paper_facing_claim
    )
    for row in rows:
        if isinstance(row, dict) and predicate(row):
            filtered.append(row)
    return filtered


def _filter_artifact_evidence_ids(
    evidence_ids: list[str],
    evidence_lookup: dict[str, dict[str, Any]],
    *,
    main_text_only: bool = False,
) -> list[str]:
    filtered_ids: list[str] = []
    predicate = (
        _evidence_row_supports_main_text_claim
        if main_text_only
        else _evidence_row_supports_paper_facing_claim
    )
    for evidence_id in evidence_ids:
        normalized = str(evidence_id or "").strip()
        if not normalized:
            continue
        row = evidence_lookup.get(normalized, {})
        if isinstance(row, dict) and predicate(row):
            filtered_ids.append(normalized)
    return filtered_ids


def _select_core_claim_support_rows(
    paired_rows: list[dict[str, Any]],
    final_metric_rows: list[dict[str, Any]],
    *,
    preferred_final_metric_names: list[str] | None = None,
) -> list[dict[str, Any]]:
    normalized_paired = [row for row in paired_rows if isinstance(row, dict)]
    normalized_final = [row for row in final_metric_rows if isinstance(row, dict)]
    preferred_final_names = [
        str(metric_name or "").strip()
        for metric_name in (preferred_final_metric_names or [])
        if str(metric_name or "").strip()
    ]

    def _paired_rows_look_like_stage4_tm_fallback(
        rows: list[dict[str, Any]],
    ) -> bool:
        if not rows:
            return False
        return all(
            str(row.get("metric_name", "") or "").strip() == "tm_score_delta_mean"
            and "stage3_fixed_gate"
            in str(
                row.get("baseline", "") or row.get("baseline_metric_name", "") or ""
            )
            .strip()
            .lower()
            for row in rows
            if isinstance(row, dict)
        )

    def _prioritized_final_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        selected: list[dict[str, Any]] = []
        if preferred_final_names:
            for metric_name in preferred_final_names:
                for row in rows:
                    if (
                        str(row.get("metric_name", "") or "").strip() == metric_name
                        and row not in selected
                    ):
                        selected.append(row)
                        break
            if selected:
                for row in rows:
                    metric_name = str(row.get("metric_name", "") or "").strip()
                    if metric_name in preferred_final_names and row not in selected:
                        selected.append(row)
                return selected

        preferred_metric_names = (
            "adaptive_low_homology_tm_score_delta_mean",
            "adaptive_broad_tm_score_delta_mean",
            "contextual_reference_tm_score",
            "training_best_local_distance_loss",
        )
        for metric_name in preferred_metric_names:
            for row in rows:
                if (
                    str(row.get("metric_name", "") or "").strip() == metric_name
                    and row not in selected
                ):
                    selected.append(row)
                    break
        for row in rows:
            if row not in selected:
                selected.append(row)
        return selected

    prioritized_final_rows = _prioritized_final_rows(normalized_final)

    if normalized_paired and not (
        preferred_final_names
        and prioritized_final_rows
        and _paired_rows_look_like_stage4_tm_fallback(normalized_paired)
    ):
        preferred_tokens = (
            "low_homology_holdout",
            "broad_post_cutoff_panel",
            "moderate_homology_expansion",
        )
        selected: list[dict[str, Any]] = []
        for token in preferred_tokens:
            for row in normalized_paired:
                subset_text = str(row.get("subset", "") or "").strip().lower()
                if token in subset_text and row not in selected:
                    selected.append(row)
                    break
        for row in normalized_paired:
            if row not in selected:
                selected.append(row)
        return selected

    return prioritized_final_rows


def _evidence_row_lookup(
    evidence_rows: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    lookup: dict[str, dict[str, Any]] = {}
    for row in evidence_rows:
        if not isinstance(row, dict):
            continue
        evidence_id = str(row.get("evidence_id", "") or "").strip()
        if evidence_id:
            lookup[evidence_id] = row
    return lookup


def _claim_limitations_from_evidence_rows(
    rows: list[dict[str, Any]],
) -> list[str]:
    limitations: list[str] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        values = (
            row.get("limitations", [])
            if isinstance(row.get("limitations", []), list)
            else []
        )
        for value in values:
            text = str(value or "").strip()
            if text:
                limitations.append(text)
    return _dedupe_compact_strings(limitations, limit=4)


def _claim_confidence_level(
    rows: list[dict[str, Any]],
) -> str:
    normalized_rows = [row for row in rows if isinstance(row, dict)]
    if not normalized_rows:
        return "low"
    if len(normalized_rows) >= 3 and all(
        str(row.get("seed_scope", "") or "").strip() == "multi_seed"
        for row in normalized_rows
    ):
        return "high"
    if len(normalized_rows) >= 2:
        return "medium"
    return "low"


def _claim_support_diagnostics(
    rows: list[dict[str, Any]],
    *,
    claim_type: str,
) -> tuple[str, list[str], list[str], bool]:
    normalized_rows = [row for row in rows if isinstance(row, dict)]
    if not normalized_rows:
        return "unsupported", ["No supporting evidence rows were available."], [], False

    missing_evidence: list[str] = []
    counter_evidence_ids: list[str] = []
    has_positive_target_counts = all(
        max(0, int(row.get("target_count", 0) or 0)) > 0
        if _is_number(row.get("target_count"))
        else False
        for row in normalized_rows
    )
    has_known_seed_scope = all(
        str(row.get("seed_scope", "") or "").strip() in {"single_seed", "multi_seed"}
        for row in normalized_rows
    )
    has_multi_seed = any(
        str(row.get("seed_scope", "") or "").strip() == "multi_seed"
        for row in normalized_rows
    )
    has_baseline = any(str(row.get("baseline", "") or "").strip() for row in normalized_rows)
    has_source_artifacts = all(
        str(row.get("source_artifact", "") or "").strip() for row in normalized_rows
    )

    if not has_positive_target_counts:
        missing_evidence.append("Supporting evidence rows do not expose target_count > 0.")
    if not has_known_seed_scope:
        missing_evidence.append("Supporting evidence rows do not expose an explicit seed_scope.")
    if claim_type == "core_claim" and not has_baseline:
        missing_evidence.append("Core claim evidence does not expose an explicit baseline pairing.")
    if not has_source_artifacts:
        missing_evidence.append("Supporting evidence rows do not expose stable source_artifact provenance.")

    for row in normalized_rows:
        note_text = " ".join(
            [
                str(row.get("confidence_summary", "") or "").strip(),
                " ".join(
                    str(item or "").strip()
                    for item in (
                        row.get("limitations", [])
                        if isinstance(row.get("limitations", []), list)
                        else []
                    )
                    if str(item or "").strip()
                ),
            ]
        ).lower()
        if any(token in note_text for token in ("degrad", "worse", "mixed", "inconclusive", "limit")):
            evidence_id = str(row.get("evidence_id", "") or "").strip()
            if evidence_id and evidence_id not in counter_evidence_ids:
                counter_evidence_ids.append(evidence_id)

    if missing_evidence:
        strength = "weak" if normalized_rows else "unsupported"
    elif has_multi_seed and len(normalized_rows) >= 2:
        strength = "strong"
    elif len(normalized_rows) >= 1:
        strength = "moderate"
    else:
        strength = "unsupported"

    main_text_eligible = strength in {"strong", "moderate"} and all(
        _evidence_row_supports_main_text_claim(row) for row in normalized_rows
    )
    return strength, missing_evidence[:4], counter_evidence_ids[:4], main_text_eligible


def _build_claim_graph_payload(
    *,
    research_packet: dict[str, Any] | None,
    shared_context: dict[str, Any],
    evidence_ledger: dict[str, Any],
) -> dict[str, Any]:
    artifact_adapter = _paper_adapter_section(shared_context, "artifact_plan")
    evidence_rows = (
        evidence_ledger.get("evidence_rows", [])
        if isinstance(evidence_ledger.get("evidence_rows", []), list)
        else []
    )
    key_findings = (
        shared_context.get("key_findings", [])
        if isinstance(shared_context.get("key_findings", []), list)
        else []
    )
    evidence_stance = str(shared_context.get("evidence_stance", "") or "").strip()
    packet_ablation_rows = _research_packet_ablation_component_rows(research_packet)
    paired_rows = _evidence_rows_with_prefix(evidence_rows, "paired_metric_")
    final_metric_rows = _evidence_rows_with_prefix(evidence_rows, "final_metric_")
    ablation_rows = _evidence_rows_with_prefix(evidence_rows, "ablation_metric_")
    stage_rows = _evidence_rows_with_prefix(evidence_rows, "stage_metric_")
    paper_facing_rows = _filter_claim_eligible_rows(evidence_rows)
    main_paired_rows = _filter_claim_eligible_rows(paired_rows, main_text_only=True)
    main_final_metric_rows = _filter_claim_eligible_rows(
        final_metric_rows,
        main_text_only=True,
    )
    paper_facing_paired_rows = _filter_claim_eligible_rows(paired_rows)
    paper_facing_final_metric_rows = _filter_claim_eligible_rows(final_metric_rows)
    paper_facing_ablation_rows = _filter_claim_eligible_rows(ablation_rows)
    paper_facing_stage_rows = _filter_claim_eligible_rows(stage_rows)
    preferred_final_metric_names = _core_comparison_source_metric_names(
        final_result_summary=(
            _research_packet_final_result_summary(research_packet)
            or (
                shared_context.get("final_result_summary", {})
                if isinstance(shared_context.get("final_result_summary", {}), dict)
                else {}
            )
        ),
        ablation_summary=(
            shared_context.get("ablation_summary", {})
            if isinstance(shared_context.get("ablation_summary", {}), dict)
            else {}
        ),
        shared_context=shared_context,
    )

    claims: list[dict[str, Any]] = []

    core_support_rows = _select_core_claim_support_rows(
        main_paired_rows,
        main_final_metric_rows,
        preferred_final_metric_names=preferred_final_metric_names,
    )
    if not core_support_rows:
        core_support_rows = _select_core_claim_support_rows(
            paper_facing_paired_rows,
            paper_facing_final_metric_rows,
            preferred_final_metric_names=preferred_final_metric_names,
        )
    if not core_support_rows and paper_facing_rows:
        core_support_rows = paper_facing_rows[:2]
    if core_support_rows:
        core_text = _pick_key_finding(
            key_findings,
            include_tokens=("improv", "better", "gain", "outperform", "baseline"),
        ) or _truncate_sentence(
            _stance_summary_sentence(evidence_stance),
            limit=220,
        )
        core_strength, core_missing, core_counter_ids, core_main_text_eligible = _claim_support_diagnostics(
            core_support_rows,
            claim_type="core_claim",
        )
        claims.append(
            {
                "claim_id": "claim_core_1",
                "claim_text": _truncate_sentence(core_text, limit=220),
                "claim_type": "core_claim",
                "claim_strength": core_strength,
                "supporting_evidence_ids": _evidence_id_list(core_support_rows),
                "counter_evidence_ids": core_counter_ids,
                "limitations": _claim_limitations_from_evidence_rows(core_support_rows),
                "confidence_level": _claim_confidence_level(core_support_rows),
                "missing_evidence": core_missing,
                "writeup_disposition": (
                    "main_text"
                    if core_main_text_eligible
                    else "limitations"
                ),
                "main_text_eligible": core_main_text_eligible,
                "recommended_section": "experiments",
                "recommended_modality": "main_figure",
            }
        )

    if paper_facing_ablation_rows:
        ablation_text = _pick_key_finding(
            key_findings,
            include_tokens=("ablation", "retrieval", "remove", "component", "degrad"),
        ) or _best_ablation_summary(
            (
                shared_context.get("ablation_rows", [])
                if isinstance(shared_context.get("ablation_rows", []), list)
                else []
            )
            or packet_ablation_rows
        ) or "Controlled ablations isolate which components drive the exported outcome."
        main_ablation_rows = _filter_claim_eligible_rows(
            paper_facing_ablation_rows,
            main_text_only=True,
        )
        supporting_claim_rows = main_ablation_rows or paper_facing_ablation_rows
        support_strength, support_missing, support_counter_ids, support_main_text_eligible = _claim_support_diagnostics(
            supporting_claim_rows,
            claim_type="supporting_claim",
        )
        claims.append(
            {
                "claim_id": "claim_support_1",
                "claim_text": _truncate_sentence(ablation_text, limit=220),
                "claim_type": "supporting_claim",
                "claim_strength": support_strength,
                "supporting_evidence_ids": _evidence_id_list(supporting_claim_rows),
                "counter_evidence_ids": support_counter_ids,
                "limitations": _claim_limitations_from_evidence_rows(
                    supporting_claim_rows
                ),
                "confidence_level": _claim_confidence_level(supporting_claim_rows),
                "missing_evidence": support_missing,
                "writeup_disposition": (
                    "main_text"
                    if support_main_text_eligible
                    else "appendix"
                ),
                "main_text_eligible": support_main_text_eligible,
                "recommended_section": "experiments",
                "recommended_modality": "main_figure",
            }
        )
        leakage_strength, leakage_missing, leakage_counter_ids, leakage_main_text_eligible = _claim_support_diagnostics(
            paper_facing_paired_rows + paper_facing_ablation_rows,
            claim_type="supporting_claim",
        )
        claims.append(
            {
                "claim_id": "claim_support_2",
                "claim_text": _truncate_sentence(
                    str(
                        artifact_adapter.get(
                            "leakage_control_claim_text",
                            "The control path remains explicit because the exported evaluation partitions preserve declared cohort boundaries and controlled ablation comparisons component by component.",
                        )
                        or ""
                    ).strip(),
                    limit=220,
                ),
                "claim_type": "supporting_claim",
                "claim_strength": leakage_strength,
                "supporting_evidence_ids": _evidence_id_list(
                    paper_facing_paired_rows + paper_facing_ablation_rows
                ),
                "counter_evidence_ids": leakage_counter_ids,
                "limitations": _claim_limitations_from_evidence_rows(
                    paper_facing_paired_rows + paper_facing_ablation_rows
                ),
                "confidence_level": _claim_confidence_level(
                    paper_facing_paired_rows + paper_facing_ablation_rows
                ),
                "missing_evidence": leakage_missing,
                "writeup_disposition": "appendix",
                "main_text_eligible": False,
                "recommended_section": "experiments",
                "recommended_modality": "appendix_figure",
            }
        )

    if paper_facing_stage_rows:
        stage_text = "Stage-wise summaries provide appendix-level context for how the exported metrics evolved across the validation path."
        appendix_strength, appendix_missing, appendix_counter_ids, _ = _claim_support_diagnostics(
            paper_facing_stage_rows,
            claim_type="appendix_claim",
        )
        claims.append(
            {
                "claim_id": "claim_appendix_1",
                "claim_text": _truncate_sentence(stage_text, limit=220),
                "claim_type": "appendix_claim",
                "claim_strength": appendix_strength,
                "supporting_evidence_ids": _evidence_id_list(paper_facing_stage_rows),
                "counter_evidence_ids": appendix_counter_ids,
                "limitations": _claim_limitations_from_evidence_rows(
                    paper_facing_stage_rows
                ),
                "confidence_level": _claim_confidence_level(paper_facing_stage_rows),
                "missing_evidence": appendix_missing,
                "writeup_disposition": "appendix",
                "main_text_eligible": False,
                "recommended_section": "appendix",
                "recommended_modality": "appendix_figure",
            }
        )
    if paper_facing_paired_rows or paper_facing_ablation_rows:
        repro_strength, repro_missing, repro_counter_ids, _ = _claim_support_diagnostics(
            paper_facing_paired_rows
            + paper_facing_ablation_rows
            + paper_facing_stage_rows,
            claim_type="appendix_claim",
        )
        claims.append(
            {
                "claim_id": "claim_appendix_2",
                "claim_text": _truncate_sentence(
                    str(
                        artifact_adapter.get(
                            "appendix_repro_claim_text",
                            "The appendix should expose reproducibility-facing evidence for dataset partitions, evaluation cohort counts, control rules, and the established ablation protocol.",
                        )
                        or ""
                    ).strip(),
                    limit=220,
                ),
                "claim_type": "appendix_claim",
                "claim_strength": repro_strength,
                "supporting_evidence_ids": _evidence_id_list(
                    paper_facing_paired_rows
                    + paper_facing_ablation_rows
                    + paper_facing_stage_rows
                ),
                "counter_evidence_ids": repro_counter_ids,
                "limitations": _claim_limitations_from_evidence_rows(
                    paper_facing_paired_rows
                    + paper_facing_ablation_rows
                    + paper_facing_stage_rows
                ),
                "confidence_level": _claim_confidence_level(
                    paper_facing_paired_rows
                    + paper_facing_ablation_rows
                    + paper_facing_stage_rows
                ),
                "missing_evidence": repro_missing,
                "writeup_disposition": "appendix",
                "main_text_eligible": False,
                "recommended_section": "appendix",
                "recommended_modality": "appendix_figure",
            }
        )

    if not claims and paper_facing_rows:
        fallback_rows = paper_facing_rows[:2]
        fallback_strength, fallback_missing, fallback_counter_ids, fallback_main_text_eligible = _claim_support_diagnostics(
            fallback_rows,
            claim_type="core_claim",
        )
        claims.append(
            {
                "claim_id": "claim_core_1",
                "claim_text": "The exported package contains compact quantitative evidence for the current experiment outcome.",
                "claim_type": "core_claim",
                "claim_strength": fallback_strength,
                "supporting_evidence_ids": _evidence_id_list(fallback_rows, limit=2),
                "counter_evidence_ids": fallback_counter_ids,
                "limitations": _claim_limitations_from_evidence_rows(fallback_rows),
                "confidence_level": _claim_confidence_level(fallback_rows),
                "missing_evidence": fallback_missing,
                "writeup_disposition": (
                    "main_text"
                    if fallback_main_text_eligible
                    else "limitations"
                ),
                "main_text_eligible": fallback_main_text_eligible,
                "recommended_section": "experiments",
                "recommended_modality": "text",
            }
        )

    return {
        "schema_version": CLAIM_GRAPH_SCHEMA_VERSION,
        "claims": claims,
    }


def _artifact_plan_claim_ids(
    claim_graph: dict[str, Any],
    claim_type: str,
) -> list[str]:
    claims = (
        claim_graph.get("claims", [])
        if isinstance(claim_graph.get("claims", []), list)
        else []
    )
    result: list[str] = []
    for claim in claims:
        if not isinstance(claim, dict):
            continue
        if str(claim.get("claim_type", "") or "").strip() != claim_type:
            continue
        claim_id = str(claim.get("claim_id", "") or "").strip()
        if claim_id:
            result.append(claim_id)
    return result


def _claim_by_id(
    claim_graph: dict[str, Any],
    claim_id: str,
) -> dict[str, Any]:
    claims = (
        claim_graph.get("claims", [])
        if isinstance(claim_graph.get("claims", []), list)
        else []
    )
    for claim in claims:
        if not isinstance(claim, dict):
            continue
        if str(claim.get("claim_id", "") or "").strip() == str(claim_id or "").strip():
            return claim
    return {}


def _build_artifact_plan_payload(
    *,
    research_packet: dict[str, Any] | None,
    claim_graph: dict[str, Any],
    evidence_ledger: dict[str, Any],
    shared_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    shared = shared_context if isinstance(shared_context, dict) else {}
    artifact_adapter = _paper_adapter_section(shared, "artifact_plan")
    plotting_adapter = _paper_adapter_section(shared, "plotting")
    evidence_rows = (
        evidence_ledger.get("evidence_rows", [])
        if isinstance(evidence_ledger.get("evidence_rows", []), list)
        else []
    )
    evidence_lookup = _evidence_row_lookup(evidence_rows)
    core_claim_ids = _artifact_plan_claim_ids(claim_graph, "core_claim")
    supporting_claim_ids = _artifact_plan_claim_ids(claim_graph, "supporting_claim")
    appendix_claim_ids = _artifact_plan_claim_ids(claim_graph, "appendix_claim")
    primary_core_claim_id = core_claim_ids[0] if core_claim_ids else ""
    supporting_claim_id = (
        supporting_claim_ids[0]
        if supporting_claim_ids
        else primary_core_claim_id
    )
    leakage_claim_id = "claim_support_2" if _claim_by_id(claim_graph, "claim_support_2") else ""
    appendix_claim_id = (
        appendix_claim_ids[0]
        if appendix_claim_ids
        else primary_core_claim_id
    )
    appendix_repro_claim_id = "claim_appendix_2" if _claim_by_id(claim_graph, "claim_appendix_2") else ""
    primary_core_claim = _claim_by_id(claim_graph, primary_core_claim_id)
    supporting_claim = _claim_by_id(claim_graph, supporting_claim_id)
    leakage_claim = _claim_by_id(claim_graph, leakage_claim_id)
    appendix_claim = _claim_by_id(claim_graph, appendix_claim_id)
    appendix_repro_claim = _claim_by_id(claim_graph, appendix_repro_claim_id)

    main_tm_evidence_ids = (
        primary_core_claim.get("supporting_evidence_ids", [])
        if isinstance(primary_core_claim.get("supporting_evidence_ids", []), list)
        else []
    )
    main_tm_evidence_ids = _filter_artifact_evidence_ids(
        main_tm_evidence_ids,
        evidence_lookup,
        main_text_only=True,
    )
    main_ablation_evidence_ids = (
        supporting_claim.get("supporting_evidence_ids", [])
        if isinstance(supporting_claim.get("supporting_evidence_ids", []), list)
        else []
    )
    main_ablation_evidence_ids = _filter_artifact_evidence_ids(
        main_ablation_evidence_ids,
        evidence_lookup,
        main_text_only=True,
    )
    appendix_training_evidence_ids = (
        appendix_claim.get("supporting_evidence_ids", [])
        if isinstance(appendix_claim.get("supporting_evidence_ids", []), list)
        else []
    )
    appendix_training_evidence_ids = _filter_artifact_evidence_ids(
        appendix_training_evidence_ids,
        evidence_lookup,
    )
    leakage_control_evidence_ids = (
        leakage_claim.get("supporting_evidence_ids", [])
        if isinstance(leakage_claim.get("supporting_evidence_ids", []), list)
        else []
    )
    leakage_control_evidence_ids = _filter_artifact_evidence_ids(
        leakage_control_evidence_ids,
        evidence_lookup,
    )
    appendix_repro_evidence_ids = (
        appendix_repro_claim.get("supporting_evidence_ids", [])
        if isinstance(appendix_repro_claim.get("supporting_evidence_ids", []), list)
        else []
    )
    appendix_repro_evidence_ids = _filter_artifact_evidence_ids(
        appendix_repro_evidence_ids,
        evidence_lookup,
    )
    encountered_ablation_components: list[str] = [
        _normalize_ablation_component_key(
            row.get("component", "") or row.get("variant", "") or row.get("ablation_name", "") or ""
        )
        for row in _research_packet_ablation_component_rows(research_packet)
        if _normalize_ablation_component_key(
            row.get("component", "") or row.get("variant", "") or row.get("ablation_name", "") or ""
        )
    ]
    ablation_components_present = {
        _normalize_ablation_component_key(
            evidence_lookup.get(str(evidence_id or "").strip(), {}).get("component", "")
            or evidence_lookup.get(str(evidence_id or "").strip(), {}).get("variant", "")
            or ""
        )
        for evidence_id in main_ablation_evidence_ids
    }
    for evidence_id in main_ablation_evidence_ids:
        component_key = _normalize_ablation_component_key(
            evidence_lookup.get(str(evidence_id or "").strip(), {}).get("component", "")
            or evidence_lookup.get(str(evidence_id or "").strip(), {}).get("variant", "")
            or ""
        )
        if component_key and component_key not in encountered_ablation_components:
            encountered_ablation_components.append(component_key)
    configured_component_order = [
        _normalize_ablation_component_key(item)
        for item in (
            plotting_adapter.get("metric_semantics", {}).get("ablation_component_order", [])
            if isinstance(plotting_adapter.get("metric_semantics", {}), dict)
            and isinstance(
                plotting_adapter.get("metric_semantics", {}).get(
                    "ablation_component_order", []
                ),
                list,
            )
            else []
        )
        if _normalize_ablation_component_key(item)
    ]
    required_ablation_components = [
        component
        for component in configured_component_order + encountered_ablation_components
        if component in ablation_components_present
    ]
    required_ablation_components = list(dict.fromkeys(required_ablation_components))

    def _dataset_excerpt(source_ids: list[str]) -> str:
        for evidence_id in source_ids:
            row = evidence_lookup.get(str(evidence_id or "").strip(), {})
            dataset_label = str(row.get("dataset_or_panel", "") or "").strip()
            if dataset_label:
                return dataset_label.replace("_", " ")
        return "the exported evaluation slice"

    def _metric_label(source_ids: list[str], fallback: str = "metric") -> str:
        for evidence_id in source_ids:
            row = evidence_lookup.get(str(evidence_id or "").strip(), {})
            metric_name = str(row.get("metric_name", "") or "").strip()
            if metric_name:
                return _display_metric_label(metric_name)
        return fallback

    comparison_metric_label = _metric_label(main_tm_evidence_ids, fallback="metric")
    ablation_metric_label = _metric_label(
        main_ablation_evidence_ids,
        fallback=comparison_metric_label or "effect metric",
    )
    comparison_title = _format_adapter_text(
        artifact_adapter.get(
            "main_comparison_title_template",
            "Matched baseline versus model {metric_label} comparison",
        ),
        metric_label=comparison_metric_label,
    ) or "Matched baseline versus model metric comparison"
    comparison_caption_stub = _format_adapter_text(
        artifact_adapter.get(
            "main_comparison_caption_stub_template",
            "Matched baseline and model {metric_label} summary rows.",
        ),
        metric_label=comparison_metric_label.lower() or "metric",
    )
    comparison_caption_intent = _format_adapter_text(
        artifact_adapter.get(
            "main_comparison_caption_intent_template",
            "Visualize the matched baseline-versus-model {metric_label} comparisons that support the main experiments claim on {dataset_excerpt}.",
        ),
        metric_label=comparison_metric_label.lower() or "metric",
        dataset_excerpt=_dataset_excerpt(main_tm_evidence_ids),
    )
    ablation_title = _format_adapter_text(
        artifact_adapter.get(
            "main_ablation_title_template",
            "Controlled ablation {metric_label} summary",
        ),
        metric_label=ablation_metric_label.lower() or "metric",
    ) or "Controlled ablation effect summary"
    ablation_caption_stub = _format_adapter_text(
        artifact_adapter.get(
            "main_ablation_caption_stub_template",
            "Controlled ablation {metric_label} on representative comparison rows.",
        ),
        metric_label=ablation_metric_label.lower() or "metric",
    )
    ablation_summary_requirements = (
        artifact_adapter.get("main_ablation_summary_requirements", [])
        if isinstance(artifact_adapter.get("main_ablation_summary_requirements", []), list)
        else []
    ) or [
        "Cover the most decision-relevant ablation components together.",
        "Keep component, cohort, comparison, and metric semantics recoverable from the plotted rows.",
    ]

    artifacts = [
        {
            "artifact_id": "main_tm_delta_comparison",
            "artifact_type": "main_figure",
            "artifact_purpose": "main_result",
            "placement": "experiments",
            "priority": 1,
            "artifact_label": "Figure 1",
            "claim_ids": [primary_core_claim_id] if primary_core_claim_id else [],
            "source_evidence_ids": list(main_tm_evidence_ids),
            "allowed_review_statuses": ["approved_main", "approved_main_heuristic"],
            "main_text_eligible": bool(
                main_tm_evidence_ids
                and primary_core_claim_id
                and primary_core_claim.get("main_text_eligible", False)
            ),
            "render_contract": {
                "figure_id": "main_tm_delta_comparison",
                "filename": "main_tm_delta_comparison.png",
                "plot_kind": "paired_bar",
                "style": "bar_paired_delta",
                "role": "main",
                "section_key": "experiments",
                "row_source": "variant_metric_rows",
                "title": comparison_title,
                "caption_stub": comparison_caption_stub,
                "metric_semantics": (
                    plotting_adapter.get("metric_semantics", {})
                    if isinstance(plotting_adapter.get("metric_semantics", {}), dict)
                    else {}
                ),
            },
            "caption_intent": _truncate_sentence(
                comparison_caption_intent
                or "Visualize the matched baseline-versus-model metric comparisons that support the main experiments claim.",
                limit=220,
            ),
            "appendix_ok": False,
            "required_for_sections": ["experiments"],
            "summary_requirements": [
                "State the cohort names, baseline reference, and signed delta values explicitly.",
                "Preserve delta semantics in the caption and axis text.",
            ],
        },
        {
            "artifact_id": "main_ablation_effects",
            "artifact_type": "main_figure",
            "artifact_purpose": "ablation",
            "placement": "experiments",
            "priority": 2,
            "artifact_label": "Figure 2",
            "claim_ids": [supporting_claim_id] if supporting_claim_id else [],
            "source_evidence_ids": list(main_ablation_evidence_ids),
            "allowed_review_statuses": ["approved_main", "approved_main_heuristic"],
            "main_text_eligible": bool(
                main_ablation_evidence_ids
                and supporting_claim_id
                and supporting_claim.get("main_text_eligible", False)
            ),
            "render_contract": {
                "figure_id": "main_ablation_effects",
                "filename": "main_ablation_effects.png",
                "plot_kind": "grouped_bar",
                "style": "bar_grouped_hatch",
                "role": "main",
                "section_key": "experiments",
                "row_source": "ablation_effect_rows",
                "title": ablation_title,
                "caption_stub": ablation_caption_stub,
                "required_components": required_ablation_components,
                "metric_semantics": (
                    plotting_adapter.get("metric_semantics", {})
                    if isinstance(plotting_adapter.get("metric_semantics", {}), dict)
                    else {}
                ),
            },
            "caption_intent": _truncate_sentence(
                "Show which controlled ablation components preserve or degrade the primary paper-facing effect metric, while retaining representative cohort and comparison metadata for each plotted row.",
                limit=220,
            ),
            "appendix_ok": False,
            "required_for_sections": ["experiments"],
            "summary_requirements": [
                str(item or "").strip()
                for item in ablation_summary_requirements
                if str(item or "").strip()
            ],
        },
        {
            "artifact_id": "main_result_table",
            "artifact_type": "main_result_table",
            "artifact_purpose": "main_result",
            "placement": "experiments",
            "priority": 3,
            "artifact_label": "Table 1",
            "claim_ids": [primary_core_claim_id] if primary_core_claim_id else [],
            "source_evidence_ids": list(main_tm_evidence_ids),
            "allowed_review_statuses": ["approved_main", "approved_main_heuristic"],
            "main_text_eligible": True,
            "render_contract": {
                "figure_id": "main_result_table",
                "filename": "key_result_table.png",
                "latex_path": "figures/key_result_table.tex",
                "csv_path": "figures/key_result_table.csv",
                "plot_kind": "table",
                "style": "table_text_card",
                "role": "main",
                "section_key": "experiments",
                "row_source": "result_table_rows",
                "title": "Main result table",
                "caption_stub": "Compact table for the main cohorts, baseline values, model values, and signed deltas.",
                "columns": ["cohort", "baseline", "model", "delta"],
                "sort_by": [],
                "best_value_policy": {},
                "footnotes": [],
                "appendix_longtable": False,
                "uncertainty_columns": {},
            },
            "caption_intent": _truncate_sentence(
                "Summarize the main paper-facing cohorts in a compact result table that exposes baseline, model, and signed delta values together.",
                limit=220,
            ),
            "appendix_ok": False,
            "required_for_sections": ["experiments"],
            "summary_requirements": [
                "Use the same cohort order as the main comparison figure.",
                "Keep the signed delta visible so small gains are not collapsed away.",
            ],
            "table_columns": ["cohort", "baseline", "model", "delta"],
        },
        {
            "artifact_id": "appendix_training_loss",
            "artifact_type": "appendix_figure",
            "artifact_purpose": "failure_case",
            "placement": "appendix",
            "priority": 3,
            "artifact_label": "Appendix training-loss figure",
            "claim_ids": [appendix_claim_id] if appendix_claim_id else [],
            "source_evidence_ids": list(appendix_training_evidence_ids),
            "allowed_review_statuses": ["approved_appendix", "approved_appendix_heuristic"],
            "main_text_eligible": False,
            "render_contract": {
                "figure_id": "appendix_training_loss",
                "filename": "appendix_training_loss.png",
                "plot_kind": "training_curve",
                "style": "line_loss_with_inset",
                "role": "appendix",
                "section_key": "appendix",
                "row_source": "training_curve_rows",
                "title": "Training-loss trend across exported checkpoints",
                "caption_stub": "Appendix trend for exported loss-like checkpoints.",
            },
            "caption_intent": _truncate_sentence(
                "Provide appendix-only context for how loss-like metrics evolved across exported validation checkpoints.",
                limit=220,
            ),
            "appendix_ok": True,
            "required_for_sections": ["appendix"],
            "summary_requirements": [
                "Show the stage-wise loss trend without promoting it to a main-paper claim artifact."
            ],
        },
        {
            "artifact_id": "appendix_method_pipeline",
            "artifact_type": "method_pipeline_figure",
            "artifact_purpose": "method_overview",
            "placement": "appendix",
            "priority": 4,
            "artifact_label": "Appendix method-pipeline overview",
            "claim_ids": [appendix_claim_id] if appendix_claim_id else [],
            "source_evidence_ids": list(appendix_training_evidence_ids),
            "allowed_review_statuses": ["approved_appendix", "approved_appendix_heuristic"],
            "main_text_eligible": False,
            "render_contract": {
                "figure_id": "appendix_method_pipeline",
                "filename": "appendix_method_pipeline.png",
                "plot_kind": "flowchart",
                "style": "process_text_card",
                "role": "appendix",
                "section_key": "appendix",
                "row_source": "method_pipeline_rows",
                "title": "Method pipeline overview",
                "caption_stub": str(
                    artifact_adapter.get(
                        "appendix_method_pipeline_caption_stub",
                        "Appendix pipeline summary for dataset partitioning, reference/context construction, controlled conditioning, and evaluation.",
                    )
                    or ""
                ).strip(),
            },
            "caption_intent": _truncate_sentence(
                str(
                    artifact_adapter.get(
                        "appendix_method_pipeline_caption_intent",
                        "Expose the method pipeline in appendix form so reviewers can trace the controlled data preparation, reference/context construction, intervention path, and evaluation flow without relying on prose alone.",
                    )
                    or ""
                ).strip(),
                limit=220,
            ),
            "appendix_ok": True,
            "required_for_sections": ["appendix"],
        },
        {
            "artifact_id": "appendix_leakage_control",
            "artifact_type": "leakage_control_figure",
            "artifact_purpose": "leakage_control",
            "placement": "appendix",
            "priority": 5,
            "artifact_label": "Appendix leakage-control overview",
            "claim_ids": [leakage_claim_id] if leakage_claim_id else [],
            "source_evidence_ids": list(leakage_control_evidence_ids),
            "allowed_review_statuses": ["approved_appendix", "approved_appendix_heuristic"],
            "main_text_eligible": False,
            "render_contract": {
                "figure_id": "appendix_leakage_control",
                "filename": "appendix_leakage_control.png",
                "plot_kind": "flowchart",
                "style": "process_text_card",
                "role": "appendix",
                "section_key": "appendix",
                "row_source": "leakage_control_rows",
                "title": "Leakage-control and cohort-selection overview",
                "caption_stub": str(
                    artifact_adapter.get(
                        "appendix_leakage_control_caption_stub",
                        "Appendix summary of partition controls, cohort construction, and fairness checks.",
                    )
                    or ""
                ).strip(),
            },
            "caption_intent": _truncate_sentence(
                str(
                    artifact_adapter.get(
                        "appendix_leakage_control_caption_intent",
                        "Make the control path explicit by summarizing partition boundaries, evaluation-control rules, and cohort target counts in one appendix artifact.",
                    )
                    or ""
                ).strip(),
                limit=220,
            ),
            "appendix_ok": True,
            "required_for_sections": ["appendix"],
        },
        {
            "artifact_id": "appendix_repro_table",
            "artifact_type": "appendix_repro_table",
            "artifact_purpose": "reproducibility",
            "placement": "appendix",
            "priority": 6,
            "artifact_label": "Appendix reproducibility table",
            "claim_ids": [appendix_repro_claim_id] if appendix_repro_claim_id else [],
            "source_evidence_ids": list(appendix_repro_evidence_ids),
            "allowed_review_statuses": ["approved_appendix", "approved_appendix_heuristic"],
            "main_text_eligible": False,
            "render_contract": {
                "figure_id": "appendix_repro_table",
                "filename": "appendix_repro_table.png",
                "latex_path": "figures/appendix_repro_table.tex",
                "csv_path": "figures/appendix_repro_table.csv",
                "plot_kind": "table",
                "style": "table_text_card",
                "role": "appendix",
                "section_key": "appendix",
                "row_source": "appendix_repro_rows",
                "title": "Reproducibility appendix table",
                "caption_stub": str(
                    artifact_adapter.get(
                        "appendix_repro_table_caption_stub",
                        "Appendix table for dataset partitions, cohort counts, control rules, training configuration, artifact index, and placeholder disclosure fields.",
                    )
                    or ""
                ).strip(),
                "columns": ["field", "value", "evidence"],
                "sort_by": [],
                "best_value_policy": {},
                "footnotes": [],
                "appendix_longtable": False,
                "uncertainty_columns": {},
            },
            "caption_intent": _truncate_sentence(
                str(
                    artifact_adapter.get(
                        "appendix_repro_table_caption_intent",
                        "Provide a reviewer-facing reproducibility table for dataset partitions, cohort target counts, control rules, training configuration, artifact index, and placeholder disclosure fields.",
                    )
                    or ""
                ).strip(),
                limit=220,
            ),
            "appendix_ok": True,
            "required_for_sections": ["appendix"],
            "table_columns": ["field", "value", "evidence"],
        },
    ]
    narrative_role_defaults = {
        "main_tm_delta_comparison": "headline_visual",
        "main_result_table": "main_results_table",
        "main_ablation_effects": "ablation",
        "appendix_repro_table": "appendix_repro",
        "appendix_training_loss": "appendix_repro",
        "appendix_method_pipeline": "appendix_protocol",
        "appendix_leakage_control": "appendix_protocol",
    }
    for artifact in artifacts:
        if not isinstance(artifact, dict):
            continue
        artifact_id = str(artifact.get("artifact_id", "") or "").strip()
        placement = str(artifact.get("placement", "") or "").strip().lower()
        priority = int(artifact.get("priority", 0) or 0)
        artifact["narrative_role"] = str(
            artifact.get(
                "narrative_role",
                narrative_role_defaults.get(
                    artifact_id,
                    "appendix_protocol" if placement == "appendix" else "headline_visual",
                ),
            )
            or ""
        ).strip()
        artifact["main_text_priority"] = int(
            artifact.get(
                "main_text_priority",
                priority if placement != "appendix" else 0,
            )
            or 0
        )
    return {
        "schema_version": ARTIFACT_PLAN_SCHEMA_VERSION,
        "artifacts": artifacts,
    }


def _build_figure_specs_from_artifact_plan(
    artifact_plan: dict[str, Any],
    *,
    artifact_type: str | tuple[str, ...] | list[str],
) -> list[dict[str, Any]]:
    from core.scientific_plotting.style_registry import (
        resolve_plot_kind,
        resolve_style_name,
    )

    artifacts = (
        artifact_plan.get("artifacts", [])
        if isinstance(artifact_plan.get("artifacts", []), list)
        else []
    )
    selected: list[dict[str, Any]] = []
    if isinstance(artifact_type, str):
        allowed_types = {artifact_type}
    else:
        allowed_types = {
            str(item or "").strip()
            for item in artifact_type
            if str(item or "").strip()
        }
    for artifact in sorted(
        [item for item in artifacts if isinstance(item, dict)],
        key=lambda item: int(item.get("priority", 999) or 999),
    ):
        if str(artifact.get("artifact_type", "") or "").strip() not in allowed_types:
            continue
        render_contract = (
            artifact.get("render_contract", {})
            if isinstance(artifact.get("render_contract", {}), dict)
            else {}
        )
        figure_id = str(
            render_contract.get("figure_id", "") or artifact.get("artifact_id", "") or ""
        ).strip()
        if not figure_id:
            continue
        plot_kind = resolve_plot_kind(
            plot_kind=str(render_contract.get("plot_kind", "") or "").strip(),
            style_name=str(render_contract.get("style", "") or "").strip(),
        )
        style = resolve_style_name(
            str(render_contract.get("style", "") or "").strip(),
            plot_kind=plot_kind,
        )
        role = str(render_contract.get("role", "") or "").strip()
        section_key = str(render_contract.get("section_key", "") or "").strip()
        title = str(render_contract.get("title", "") or "").strip()
        spec = {
            "figure_id": figure_id,
            "filename": str(render_contract.get("filename", "") or f"{figure_id}.png").strip(),
            "plot_kind": plot_kind,
            "style": style,
            "role": role,
            "section_key": section_key or "experiments",
            "title": title or figure_id.replace("_", " ").title(),
            "artifact_type": str(artifact.get("artifact_type", "") or "").strip(),
            "render_contract": render_contract,
            "caption_stub": str(
                render_contract.get("caption_stub", "") or artifact.get("caption_intent", "") or ""
            ).strip(),
            "claim_ids": [
                str(item or "").strip()
                for item in (
                    artifact.get("claim_ids", [])
                    if isinstance(artifact.get("claim_ids", []), list)
                    else []
                )
                if str(item or "").strip()
            ],
            "source_evidence_ids": [
                str(item or "").strip()
                for item in (
                    artifact.get("source_evidence_ids", [])
                    if isinstance(artifact.get("source_evidence_ids", []), list)
                    else []
                )
                if str(item or "").strip()
            ],
            "caption_intent": str(artifact.get("caption_intent", "") or "").strip(),
            "grouping_keys": [
                str(item or "").strip()
                for item in (
                    render_contract.get("grouping_keys", [])
                    if isinstance(render_contract.get("grouping_keys", []), list)
                    else []
                )
                if str(item or "").strip()
            ],
            "review_mode": "heuristic",
        }
        selected.append(spec)
    return selected


def _source_artifacts_for_evidence_ids(
    evidence_lookup: dict[str, dict[str, Any]],
    evidence_ids: list[str],
) -> list[str]:
    artifacts: list[str] = []
    for evidence_id in evidence_ids:
        row = evidence_lookup.get(str(evidence_id or "").strip(), {})
        if not isinstance(row, dict):
            continue
        source_artifact = str(row.get("source_artifact", "") or "").strip()
        if source_artifact and source_artifact not in artifacts:
            artifacts.append(source_artifact)
    return artifacts


def _artifact_rows_for_claim_id(
    artifact_plan: dict[str, Any],
    claim_id: str,
) -> list[dict[str, Any]]:
    artifacts = (
        artifact_plan.get("artifacts", [])
        if isinstance(artifact_plan.get("artifacts", []), list)
        else []
    )
    rows: list[dict[str, Any]] = []
    for artifact in artifacts:
        if not isinstance(artifact, dict):
            continue
        claim_ids = (
            artifact.get("claim_ids", [])
            if isinstance(artifact.get("claim_ids", []), list)
            else []
        )
        if str(claim_id or "").strip() in {
            str(item or "").strip() for item in claim_ids if str(item or "").strip()
        }:
            rows.append(artifact)
    return rows


def _figure_ids_for_artifacts(
    artifacts: list[dict[str, Any]],
) -> list[str]:
    figure_ids: list[str] = []
    for artifact in artifacts:
        if not isinstance(artifact, dict):
            continue
        artifact_type = str(artifact.get("artifact_type", "") or "").strip()
        if "figure" not in artifact_type:
            continue
        artifact_id = str(artifact.get("artifact_id", "") or "").strip()
        if artifact_id and artifact_id not in figure_ids:
            figure_ids.append(artifact_id)
    return figure_ids


def _build_provenance_seed_payload(
    *,
    claim_graph: dict[str, Any],
    artifact_plan: dict[str, Any],
    evidence_ledger: dict[str, Any],
) -> dict[str, Any]:
    claims = (
        claim_graph.get("claims", [])
        if isinstance(claim_graph.get("claims", []), list)
        else []
    )
    evidence_rows = (
        evidence_ledger.get("evidence_rows", [])
        if isinstance(evidence_ledger.get("evidence_rows", []), list)
        else []
    )
    evidence_lookup = _evidence_row_lookup(evidence_rows)
    paper_units: list[dict[str, Any]] = []

    for claim in claims:
        if not isinstance(claim, dict):
            continue
        claim_id = str(claim.get("claim_id", "") or "").strip()
        if not claim_id:
            continue
        evidence_ids = [
            str(item or "").strip()
            for item in (
                claim.get("supporting_evidence_ids", [])
                if isinstance(claim.get("supporting_evidence_ids", []), list)
                else []
            )
            if str(item or "").strip()
        ]
        counter_evidence_ids = [
            str(item or "").strip()
            for item in (
                claim.get("counter_evidence_ids", [])
                if isinstance(claim.get("counter_evidence_ids", []), list)
                else []
            )
            if str(item or "").strip()
        ]
        artifacts_for_claim = _artifact_rows_for_claim_id(artifact_plan, claim_id)
        claim_type = str(claim.get("claim_type", "") or "").strip()
        paper_unit_type = "appendix_statement" if claim_type == "appendix_claim" else "main_result_sentence"
        if claim_type == "core_claim":
            paper_unit_type = "abstract_claim"
        paper_units.append(
            {
                "paper_unit_id": f"claim::{claim_id}",
                "paper_unit_type": paper_unit_type,
                "text_excerpt": _truncate_sentence(
                    str(claim.get("claim_text", "") or "").strip(),
                    limit=220,
                ),
                "claim_ids": [claim_id],
                "evidence_ids": evidence_ids,
                "counter_evidence_ids": counter_evidence_ids,
                "figure_ids": _figure_ids_for_artifacts(artifacts_for_claim),
                "table_ids": [],
                "source_artifacts": _source_artifacts_for_evidence_ids(
                    evidence_lookup,
                    evidence_ids,
                ),
                "counter_source_artifacts": _source_artifacts_for_evidence_ids(
                    evidence_lookup,
                    counter_evidence_ids,
                ),
            }
        )

    artifacts = (
        artifact_plan.get("artifacts", [])
        if isinstance(artifact_plan.get("artifacts", []), list)
        else []
    )
    for artifact in artifacts:
        if not isinstance(artifact, dict):
            continue
        artifact_id = str(artifact.get("artifact_id", "") or "").strip()
        if not artifact_id:
            continue
        evidence_ids = [
            str(item or "").strip()
            for item in (
                artifact.get("source_evidence_ids", [])
                if isinstance(artifact.get("source_evidence_ids", []), list)
                else []
            )
            if str(item or "").strip()
        ]
        artifact_type = str(artifact.get("artifact_type", "") or "").strip()
        artifact_purpose = str(artifact.get("artifact_purpose", "") or "").strip()
        if artifact_type.startswith("appendix_") or str(artifact.get("placement", "") or "").strip() == "appendix":
            paper_unit_type = "appendix_statement" if "table" not in artifact_type else "table_caption"
        else:
            paper_unit_type = "figure_caption" if "figure" in artifact_type else "table_caption" if "table" in artifact_type else "main_result_sentence"
        paper_units.append(
            {
                "paper_unit_id": f"artifact::{artifact_id}",
                "paper_unit_type": paper_unit_type,
                "text_excerpt": _truncate_sentence(
                    str(artifact.get("caption_intent", "") or "").strip(),
                    limit=220,
                ),
                "claim_ids": [
                    str(item or "").strip()
                    for item in (
                        artifact.get("claim_ids", [])
                        if isinstance(artifact.get("claim_ids", []), list)
                        else []
                    )
                    if str(item or "").strip()
                ],
                "evidence_ids": evidence_ids,
                "figure_ids": [artifact_id] if "figure" in artifact_type else [],
                "table_ids": [artifact_id] if "table" in artifact_type else [],
                "section_refs": (
                    artifact.get("required_for_sections", [])
                    if isinstance(artifact.get("required_for_sections", []), list)
                    else []
                ),
                "artifact_purpose": artifact_purpose,
                "source_artifacts": _source_artifacts_for_evidence_ids(
                    evidence_lookup,
                    evidence_ids,
                ),
            }
        )

    return {
        "schema_version": PROVENANCE_MAP_SCHEMA_VERSION,
        "provenance_stage": "seed_package_assembly",
        "paper_units": paper_units,
    }


def _simplify_prompt_reference_candidates(
    candidates: list[dict[str, Any]],
    *,
    limit: int = 8,
) -> list[dict[str, Any]]:
    simplified: list[dict[str, Any]] = []
    for candidate in candidates[:limit]:
        if not isinstance(candidate, dict):
            continue
        simplified.append(
            {
                "cite_key": str(candidate.get("cite_key", "") or "").strip(),
                "title": str(candidate.get("title", "") or "").strip(),
                "authors": (
                    candidate.get("authors", [])
                    if isinstance(candidate.get("authors", []), list)
                    else []
                ),
                "venue": str(candidate.get("venue", "") or "").strip(),
                "year": candidate.get("year", ""),
                "bibtex": str(candidate.get("bibtex", "") or "").strip(),
            }
        )
    return simplified


def _build_core_brief_payload(
    *,
    research_packet: dict[str, Any] | None,
    shared_context: dict[str, Any],
    claim_graph: dict[str, Any] | None = None,
    artifact_plan: dict[str, Any] | None = None,
) -> dict[str, Any]:
    context = shared_context if isinstance(shared_context, dict) else {}
    packet = research_packet if isinstance(research_packet, dict) else {}
    claims = (
        claim_graph.get("claims", [])
        if isinstance(claim_graph, dict)
        and isinstance(claim_graph.get("claims", []), list)
        else []
    )
    artifacts = (
        artifact_plan.get("artifacts", [])
        if isinstance(artifact_plan, dict)
        and isinstance(artifact_plan.get("artifacts", []), list)
        else []
    )
    packet_experiment_protocol = _research_packet_experiment_protocol(packet)
    packet_primary_metrics = _research_packet_metric_rows(packet, field_name="primary_metrics")
    packet_secondary_metrics = _research_packet_metric_rows(packet, field_name="secondary_metrics")
    packet_reference_candidates = (
        packet.get("reference_candidates", [])
        if isinstance(packet.get("reference_candidates", []), list)
        else []
    )
    packet_secondary_reference_candidates = (
        packet.get("secondary_reference_candidates", [])
        if isinstance(packet.get("secondary_reference_candidates", []), list)
        else []
    )
    packet_ranked_numeric_metrics = (packet_primary_metrics + packet_secondary_metrics)[:6]
    packet_ablation_rows = _research_packet_ablation_component_rows(packet)
    packet_top_ablation_takeaway = (
        "Ablation components retained in the research packet: "
        + ", ".join(
            str(row.get("component", "") or row.get("ablation_name", "") or "").strip()
            for row in packet_ablation_rows[:4]
            if str(row.get("component", "") or row.get("ablation_name", "") or "").strip()
        )
        + "."
        if packet_ablation_rows
        else ""
    )
    return {
        "schema_version": CORE_BRIEF_SCHEMA_VERSION,
        "paper_title": str(packet.get("paper_title", "") or context.get("paper_title", "") or "").strip(),
        "goal": str(packet.get("research_question", "") or context.get("goal", "") or "").strip(),
        "paper_facing_hypothesis": str(packet.get("hypothesis", "") or context.get("hypothesis", "") or "").strip(),
        "domain": str(packet.get("domain", "") or context.get("domain", "") or "").strip(),
        "domain_key": str(context.get("domain_key", "") or "").strip(),
        "domain_context": (
            context.get("domain_context", {})
            if isinstance(context.get("domain_context", {}), dict)
            else {}
        ),
        "domain_keywords": (
            context.get("domain_keywords", [])
            if isinstance(context.get("domain_keywords", []), list)
            else []
        )[:8],
        "search_keywords": (
            context.get("search_keywords", [])
            if isinstance(context.get("search_keywords", []), list)
            else []
        )[:12],
        "evidence_stance": str(context.get("evidence_stance", "") or "").strip(),
        "key_findings": (
            context.get("key_findings", [])
            if isinstance(context.get("key_findings", []), list)
            else []
        )[:5],
        "ranked_numeric_metrics": packet_ranked_numeric_metrics
        or (
            context.get("ranked_numeric_metrics", [])
            if isinstance(context.get("ranked_numeric_metrics", []), list)
            else []
        )[:6],
        "paired_metric_comparisons": (
            context.get("paired_metric_comparisons", [])
            if isinstance(context.get("paired_metric_comparisons", []), list)
            else []
        )[:4],
        "top_ablation_takeaway": packet_top_ablation_takeaway
        or _best_ablation_summary(
            context.get("ablation_rows", [])
            if isinstance(context.get("ablation_rows", []), list)
            else []
        ),
        "reference_candidates": _simplify_prompt_reference_candidates(
            packet_reference_candidates
            or (
                context.get("reference_candidates", [])
                if isinstance(context.get("reference_candidates", []), list)
                else []
            ),
            limit=8,
        ),
        "secondary_reference_candidates": _simplify_prompt_reference_candidates(
            packet_secondary_reference_candidates
            or (
                context.get("secondary_reference_candidates", [])
                if isinstance(context.get("secondary_reference_candidates", []), list)
                else []
            ),
            limit=6,
        ),
        "experiment_protocol": packet_experiment_protocol,
        "main_claim_summaries": [
            {
                "claim_id": str(claim.get("claim_id", "") or "").strip(),
                "claim_strength": str(claim.get("claim_strength", "") or "").strip(),
                "writeup_disposition": str(claim.get("writeup_disposition", "") or "").strip(),
                "claim_text": str(claim.get("claim_text", "") or "").strip(),
                "counter_evidence_ids": (
                    claim.get("counter_evidence_ids", [])
                    if isinstance(claim.get("counter_evidence_ids", []), list)
                    else []
                ),
                "missing_evidence": (
                    claim.get("missing_evidence", [])
                    if isinstance(claim.get("missing_evidence", []), list)
                    else []
                ),
            }
            for claim in claims[:6]
            if isinstance(claim, dict)
        ],
        "main_artifact_summaries": [
            {
                "artifact_id": str(artifact.get("artifact_id", "") or "").strip(),
                "artifact_purpose": str(artifact.get("artifact_purpose", "") or "").strip(),
                "claim_ids": (
                    artifact.get("claim_ids", [])
                    if isinstance(artifact.get("claim_ids", []), list)
                    else []
                ),
                "allowed_review_statuses": (
                    artifact.get("allowed_review_statuses", [])
                    if isinstance(artifact.get("allowed_review_statuses", []), list)
                    else []
                ),
            }
            for artifact in artifacts[:8]
            if isinstance(artifact, dict)
        ],
    }


def _build_section_briefs_payload(
    *,
    research_packet: dict[str, Any] | None,
    section_inputs: dict[str, dict[str, Any]],
    source_sections: dict[str, Any],
    shared_context: dict[str, Any],
) -> dict[str, Any]:
    payload = section_inputs if isinstance(section_inputs, dict) else {}
    normalized_sections = source_sections if isinstance(source_sections, dict) else {}
    packet_parameter_rows = _research_packet_parameter_rows(research_packet)
    packet_stage_summary_rows = _research_packet_stage_path_rows(research_packet)
    packet_ablation_rows = _research_packet_ablation_component_rows(research_packet)
    parameter_rows = (
        (
            shared_context.get("parameter_rows", [])
            if isinstance(shared_context.get("parameter_rows", []), list)
            else []
        )
        or packet_parameter_rows
    )
    stage_summary_rows = (
        (
            shared_context.get("stage_summary_rows", [])
            if isinstance(shared_context.get("stage_summary_rows", []), list)
            else []
        )
        or packet_stage_summary_rows
    )
    ablation_rows = (
        (
            shared_context.get("ablation_rows", [])
            if isinstance(shared_context.get("ablation_rows", []), list)
            else []
        )
        or packet_ablation_rows
    )
    result: dict[str, Any] = {
        "schema_version": SECTION_BRIEFS_SCHEMA_VERSION,
        "sections": {},
    }
    for section_key in SIX_SECTION_ORDER:
        section_payload = (
            payload.get(section_key, {})
            if isinstance(payload.get(section_key, {}), dict)
            else {}
        )
        brief = {
            "section_key": section_key,
            "section_title": str(section_payload.get("section_title", "") or "").strip(),
            "writing_goal": str(section_payload.get("writing_goal", "") or "").strip(),
            "citation_requirements": _section_citation_requirements(section_key),
            "story_beats": (
                section_payload.get("story_beats", [])
                if isinstance(section_payload.get("story_beats", []), list)
                else []
            )[:6],
            "evidence_digest": (
                section_payload.get("evidence_digest", [])
                if isinstance(section_payload.get("evidence_digest", []), list)
                else []
            )[:6],
            "must_cover": (
                section_payload.get("must_cover", [])
                if isinstance(section_payload.get("must_cover", []), list)
                else []
            )[:6],
            "claim_refs": (
                section_payload.get("claim_refs", [])
                if isinstance(section_payload.get("claim_refs", []), list)
                else []
            ),
            "claim_strengths": (
                section_payload.get("claim_strengths", {})
                if isinstance(section_payload.get("claim_strengths", {}), dict)
                else {}
            ),
            "allowed_artifact_refs": (
                section_payload.get("allowed_artifact_refs", [])
                if isinstance(section_payload.get("allowed_artifact_refs", []), list)
                else []
            ),
            "limitations_refs": (
                section_payload.get("limitations_refs", [])
                if isinstance(section_payload.get("limitations_refs", []), list)
                else []
            ),
            "missing_evidence_refs": (
                section_payload.get("missing_evidence_refs", [])
                if isinstance(section_payload.get("missing_evidence_refs", []), list)
                else []
            ),
            "counter_evidence_refs": (
                section_payload.get("counter_evidence_refs", [])
                if isinstance(section_payload.get("counter_evidence_refs", []), list)
                else []
            ),
            "evidence_refs": (
                section_payload.get("evidence_refs", [])
                if isinstance(section_payload.get("evidence_refs", []), list)
                else []
            ),
            "evidence_ids": (
                section_payload.get("evidence_ids", [])
                if isinstance(section_payload.get("evidence_ids", []), list)
                else []
            ),
            "table_refs": (
                section_payload.get("table_refs", [])
                if isinstance(section_payload.get("table_refs", []), list)
                else []
            ),
            "figure_refs": (
                section_payload.get("figure_refs", [])
                if isinstance(section_payload.get("figure_refs", []), list)
                else []
            ),
            "appendix_refs": (
                section_payload.get("appendix_refs", [])
                if isinstance(section_payload.get("appendix_refs", []), list)
                else []
            ),
            "source_draft_section": str(
                normalized_sections.get(section_key, "") or ""
            ).strip(),
        }
        if section_key in {"introduction", "related_work"}:
            brief["reference_candidates"] = _simplify_prompt_reference_candidates(
                section_payload.get("reference_candidates", [])
                if isinstance(section_payload.get("reference_candidates", []), list)
                else [],
                limit=8,
            )
            brief["secondary_reference_candidates"] = _simplify_prompt_reference_candidates(
                section_payload.get("secondary_reference_candidates", [])
                if isinstance(section_payload.get("secondary_reference_candidates", []), list)
                else [],
                limit=6,
            )
        if section_key == "methodology":
            brief["parameter_rows"] = parameter_rows[:8]
        if section_key == "experiments":
            brief["stage_summary_rows"] = stage_summary_rows[:8]
            brief["ablation_rows"] = ablation_rows[:8]
        result["sections"][section_key] = brief
    return result


def _build_appendix_brief_payload(
    *,
    appendix_support: dict[str, Any],
    shared_context: dict[str, Any],
) -> dict[str, Any]:
    support = appendix_support if isinstance(appendix_support, dict) else {}
    context = shared_context if isinstance(shared_context, dict) else {}
    return {
        "schema_version": APPENDIX_BRIEF_SCHEMA_VERSION,
        "paper_title": str(context.get("paper_title", "") or "").strip(),
        "paper_facing_hypothesis": str(context.get("hypothesis", "") or "").strip(),
        "stage_hypothesis_evolution": (
            support.get("stage_hypothesis_evolution", [])
            if isinstance(support.get("stage_hypothesis_evolution", []), list)
            else []
        ),
        "stage_summary_rows": (
            support.get("stage_summary_rows", [])
            if isinstance(support.get("stage_summary_rows", []), list)
            else []
        ),
        "parameter_rows": (
            support.get("parameter_rows", [])
            if isinstance(support.get("parameter_rows", []), list)
            else []
        ),
        "ablation_rows": (
            support.get("ablation_rows", [])
            if isinstance(support.get("ablation_rows", []), list)
            else []
        ),
        "dataset_split_rows": (
            support.get("dataset_split_rows", [])
            if isinstance(support.get("dataset_split_rows", []), list)
            else []
        ),
        "cohort_target_rows": (
            support.get("cohort_target_rows", [])
            if isinstance(support.get("cohort_target_rows", []), list)
            else []
        ),
        "protocol_rows": (
            support.get("protocol_rows", [])
            if isinstance(support.get("protocol_rows", []), list)
            else []
        ),
        "artifact_index_rows": (
            support.get("artifact_index_rows", [])
            if isinstance(support.get("artifact_index_rows", []), list)
            else []
        ),
        COMPUTE_DISCLOSURE_ROWS_KEY: (
            support.get(COMPUTE_DISCLOSURE_ROWS_KEY, [])
            if isinstance(support.get(COMPUTE_DISCLOSURE_ROWS_KEY, []), list)
            else (
                support.get(LEGACY_COMPUTE_DISCLOSURE_ROWS_KEY, [])
                if isinstance(support.get(LEGACY_COMPUTE_DISCLOSURE_ROWS_KEY, []), list)
                else []
            )
        ),
        LICENSE_DISCLOSURE_ROWS_KEY: (
            support.get(LICENSE_DISCLOSURE_ROWS_KEY, [])
            if isinstance(support.get(LICENSE_DISCLOSURE_ROWS_KEY, []), list)
            else (
                support.get(LEGACY_LICENSE_DISCLOSURE_ROWS_KEY, [])
                if isinstance(support.get(LEGACY_LICENSE_DISCLOSURE_ROWS_KEY, []), list)
                else []
            )
        ),
        "artifact_plan_items": (
            support.get("artifact_plan_items", [])
            if isinstance(support.get("artifact_plan_items", []), list)
            else []
        ),
        "appendix_figure_refs": (
            support.get("appendix_figure_refs", [])
            if isinstance(support.get("appendix_figure_refs", []), list)
            else []
        ),
        "references_text": str(support.get("references_text", "") or "").strip(),
        "reference_notes_markdown": str(
            support.get("reference_notes_markdown", "") or ""
        ).strip(),
        "secondary_reference_notes_markdown": str(
            support.get("secondary_reference_notes_markdown", "") or ""
        ).strip(),
        "appendix_sections": (
            support.get("appendix_sections", [])
            if isinstance(support.get("appendix_sections", []), list)
            else []
        ),
        "review_report": str(support.get("review_report", "") or "").strip(),
    }


def _build_reflection_brief_payload(
    *,
    core_brief: dict[str, Any],
    section_briefs: dict[str, Any],
) -> dict[str, Any]:
    sections = (
        section_briefs.get("sections", {})
        if isinstance(section_briefs.get("sections", {}), dict)
        else {}
    )
    section_summary: dict[str, Any] = {}
    for section_key, payload in sections.items():
        if not isinstance(payload, dict):
            continue
        section_summary[str(section_key)] = {
            "story_beats": (
                payload.get("story_beats", [])
                if isinstance(payload.get("story_beats", []), list)
                else []
            )[:3],
            "figure_refs": (
                payload.get("figure_refs", [])
                if isinstance(payload.get("figure_refs", []), list)
                else []
            ),
        }
    return {
        "schema_version": REFLECTION_BRIEF_SCHEMA_VERSION,
        "paper_title": str(core_brief.get("paper_title", "") or "").strip(),
        "goal": str(core_brief.get("goal", "") or "").strip(),
        "paper_facing_hypothesis": str(
            core_brief.get("paper_facing_hypothesis", "") or ""
        ).strip(),
        "evidence_stance": str(core_brief.get("evidence_stance", "") or "").strip(),
        "key_findings": (
            core_brief.get("key_findings", [])
            if isinstance(core_brief.get("key_findings", []), list)
            else []
        )[:4],
        "ranked_numeric_metrics": (
            core_brief.get("ranked_numeric_metrics", [])
            if isinstance(core_brief.get("ranked_numeric_metrics", []), list)
            else []
        )[:4],
        "top_ablation_takeaway": str(
            core_brief.get("top_ablation_takeaway", "") or ""
        ).strip(),
        "sections": section_summary,
    }


def _build_appendix_support_payload(
    *,
    normalized_markdown: dict[str, Any],
    shared_context: dict[str, Any],
    materials_context: dict[str, Any],
    stage_summary_rows: list[dict[str, Any]],
    parameter_rows: list[dict[str, Any]],
    ablation_rows: list[dict[str, Any]],
    reference_candidates: list[dict[str, Any]],
    artifact_paths: dict[str, str],
    artifact_plan: dict[str, Any],
    appendix_figure_names: list[str],
    copied_artifacts: dict[str, str],
    copied_stage_artifacts: list[dict[str, str]],
    copied_executable_sources: list[dict[str, str]],
) -> dict[str, Any]:
    primary_reference_candidates, secondary_reference_candidates = _split_reference_candidates(
        reference_candidates
    )
    stage4_summary = (
        shared_context.get("stage4_exploration_summary", {})
        if isinstance(shared_context.get("stage4_exploration_summary", {}), dict)
        else {}
    )
    cohort_target_rows = [
        {
            "cohort": str(
                row.get("label", "")
                or row.get("cohort", "")
                or row.get("dataset_name", "")
                or row.get("dataset", "")
                or row.get("panel_id", "")
                or ""
            ).strip(),
            "target_count": int(row.get("target_count", 0))
            if _is_number(row.get("target_count"))
            else 0,
            "variant": str(row.get("variant", "") or "").strip(),
        }
        for row in (
            stage4_summary.get("multi_dataset_validation", [])
            if isinstance(stage4_summary.get("multi_dataset_validation", []), list)
            else []
        )
        if isinstance(row, dict)
    ]
    dataset_manifest_path = _workspace_to_host_path(
        artifact_paths.get("dataset_manifest_json", "")
    )
    dataset_manifest = _read_json(dataset_manifest_path) if dataset_manifest_path.exists() else {}
    dataset_split_rows = [
        {
            "split": "memory_files",
            "count": len(
                dataset_manifest.get("memory_files", [])
                if isinstance(dataset_manifest.get("memory_files", []), list)
                else []
            ),
            "evidence": "dataset_manifest_json.memory_files",
        },
        {
            "split": "evaluation_files",
            "count": len(
                dataset_manifest.get("evaluation_files", [])
                if isinstance(dataset_manifest.get("evaluation_files", []), list)
                else []
            ),
            "evidence": "dataset_manifest_json.evaluation_files",
        },
        {
            "split": "selected_paths",
            "count": len(
                dataset_manifest.get("selected_paths", [])
                if isinstance(dataset_manifest.get("selected_paths", []), list)
                else []
            ),
            "evidence": "dataset_manifest_json.selected_paths",
        },
    ]
    protocol_rows = _build_appendix_repro_rows(
        shared_context=shared_context,
        artifact_paths=artifact_paths,
        parameter_rows=parameter_rows,
        variant_metric_rows=_build_stage4_tm_delta_pairs(stage4_summary),
        ablation_effect_rows=_build_ablation_effect_rows(
            ablation_rows=ablation_rows,
            ablation_summary=(
                shared_context.get("ablation_summary", {})
                if isinstance(shared_context.get("ablation_summary", {}), dict)
                else {}
            ),
        ),
    )
    artifact_index_rows = [
        {
            "artifact_key": str(key),
            "path": (
                _package_artifact_locator(copied_artifacts.get(str(key), ""))
                or _package_artifact_locator(value)
                or Path(str(value or "").strip()).name
            ),
            "evidence": (
                "package artifact copy"
                if str(copied_artifacts.get(str(key), "") or "").strip()
                else "source artifact reference"
            ),
        }
        for key, value in sorted(artifact_paths.items())
        if str(value or "").strip()
    ]
    compute_disclosure_rows = [
        {
            "field": "compute",
            "value": REVIEWER_FACING_COMPUTE_DISCLOSURE,
            "evidence": APPENDIX_DISCLOSURE_EVIDENCE,
        }
    ]
    license_disclosure_rows = [
        {
            "field": "licenses",
            "value": REVIEWER_FACING_LICENSE_DISCLOSURE,
            "evidence": APPENDIX_DISCLOSURE_EVIDENCE,
        }
    ]
    artifact_plan_items = [
        {
            "artifact_id": str(item.get("artifact_id", "") or "").strip(),
            "artifact_type": str(item.get("artifact_type", "") or "").strip(),
            "placement": str(item.get("placement", "") or "").strip(),
            "required_for_sections": (
                item.get("required_for_sections", [])
                if isinstance(item.get("required_for_sections", []), list)
                else []
            ),
        }
        for item in (
            artifact_plan.get("artifacts", [])
            if isinstance(artifact_plan.get("artifacts", []), list)
            else []
        )
        if isinstance(item, dict)
    ]
    return {
        "schema_version": "multimodal_appendix_support_v1",
        "references_text": str(
            normalized_markdown.get("references_text", "") or ""
        ).strip(),
        "reference_candidates": primary_reference_candidates,
        "secondary_reference_candidates": secondary_reference_candidates,
        "reference_notes_markdown": _build_reference_notes_markdown(primary_reference_candidates),
        "secondary_reference_notes_markdown": _build_reference_notes_markdown(
            secondary_reference_candidates
        ),
        "appendix_sections": (
            normalized_markdown.get("appendix_sections", [])
            if isinstance(normalized_markdown.get("appendix_sections", []), list)
            else []
        ),
        "review_report": str(
            normalized_markdown.get("review_report", "") or ""
        ).strip(),
        "merged_source_sections": (
            normalized_markdown.get("merged_sources", {})
            if isinstance(normalized_markdown.get("merged_sources", {}), dict)
            else {}
        ),
        "stage_hypothesis_evolution": (
            materials_context.get("appendix_hypothesis_diff_summary", [])
            if isinstance(materials_context.get("appendix_hypothesis_diff_summary", []), list)
            else []
        ),
        "stage_records": (
            materials_context.get("stage_records", [])
            if isinstance(materials_context.get("stage_records", []), list)
            else []
        ),
        "stage_summary_rows": stage_summary_rows,
        "parameter_rows": parameter_rows,
        "ablation_rows": ablation_rows,
        "dataset_split_rows": dataset_split_rows,
        "cohort_target_rows": cohort_target_rows,
        "protocol_rows": protocol_rows,
        "artifact_index_rows": artifact_index_rows,
        COMPUTE_DISCLOSURE_ROWS_KEY: compute_disclosure_rows,
        LICENSE_DISCLOSURE_ROWS_KEY: license_disclosure_rows,
        "artifact_plan_items": artifact_plan_items,
        "appendix_figure_refs": [
            str(item or "").strip()
            for item in appendix_figure_names
            if str(item or "").strip()
        ],
        "artifact_paths": artifact_paths,
        "copied_stage_artifacts": copied_stage_artifacts,
        "copied_executable_sources": copied_executable_sources,
    }


def _section_must_cover(
    section_key: str,
    shared_context: dict[str, Any],
    appendix_support: dict[str, Any],
) -> list[str]:
    base = {
        "abstract": [
            "Summarize the problem, method, and final validated outcome without inventing unsupported claims.",
            "Reflect the paper-facing hypothesis only when a valid final closure was consumed.",
        ],
        "introduction": [
            "Motivate the research goal and explain why the exported validation evidence matters.",
            "State the main contribution boundaries honestly if the evidence is lightweight or mixed.",
        ],
        "related_work": [
            "Position the work against prior methods without duplicating methodology details.",
            "Use the normalized draft plus exported evidence context to keep comparisons consistent.",
        ],
        "methodology": [
            "Describe the method and include problem setting or preliminaries migrated from Background.",
            "Do not present Experimental Setup as a top-level section.",
            "Name the task-specific mechanism and interface explicitly instead of referring to them vaguely.",
        ],
        "experiments": [
            "Include Experimental Setup as an internal subsection and ground tables in exported rows.",
            "Use stage summary and ablation evidence consistently with the copied artifacts and figures.",
            "State cohort counts, component names, and signed delta/effect values explicitly when the exported rows provide them.",
        ],
        "conclusion": [
            "Summarize findings and include Limitations and Future Work as an internal subsection.",
            "Move detailed supporting material to appendix support rather than adding new top-level sections.",
            "Hand off reproducibility-heavy material such as split details, protocol tables, compute placeholders, and license placeholders to the appendix.",
        ],
    }
    dynamic = []
    if section_key == "experiments":
        if shared_context.get("stage_summary_rows"):
            dynamic.append(
                "Discuss the stage-by-stage validation path using the exported stage summary rows, but render them as normal scientific prose rather than raw field names."
            )
        if shared_context.get("ablation_rows"):
            dynamic.append(
                "Discuss the controlled ablation evidence using human-readable component and cohort names rather than raw row identifiers."
            )
            component_names = [
                str(
                    row.get("component", "")
                    or row.get("ablation_name", "")
                    or row.get("variant", "")
                    or ""
                ).strip()
                for row in (
                    shared_context.get("ablation_rows", [])
                    if isinstance(shared_context.get("ablation_rows", []), list)
                    else []
                )
                if isinstance(row, dict)
            ]
            component_names = [name for name in component_names if name]
            if component_names:
                dynamic.append(
                    "Mention the controlled ablation components explicitly when they are present: "
                    + ", ".join(component_names[:4])
                    + "."
                )
    if section_key == "conclusion":
        if appendix_support.get("stage_hypothesis_evolution"):
            dynamic.append("Keep detailed hypothesis evolution in the appendix support material.")
        if appendix_support.get("parameter_rows"):
            dynamic.append("Keep the full parameter table in the appendix support material.")
    return base.get(section_key, []) + dynamic


def _artifact_filename_map(
    artifact_plan: dict[str, Any],
) -> dict[str, str]:
    artifacts = (
        artifact_plan.get("artifacts", [])
        if isinstance(artifact_plan.get("artifacts", []), list)
        else []
    )
    mapping: dict[str, str] = {}
    for artifact in artifacts:
        if not isinstance(artifact, dict):
            continue
        artifact_id = str(artifact.get("artifact_id", "") or "").strip()
        render_contract = (
            artifact.get("render_contract", {})
            if isinstance(artifact.get("render_contract", {}), dict)
            else {}
        )
        filename = str(render_contract.get("filename", "") or "").strip()
        if artifact_id and filename:
            mapping[artifact_id] = filename
    return mapping


def _artifact_by_id(
    artifact_plan: dict[str, Any],
    artifact_id: str,
) -> dict[str, Any]:
    normalized_artifact_id = str(artifact_id or "").strip()
    if not normalized_artifact_id:
        return {}
    artifacts = (
        artifact_plan.get("artifacts", [])
        if isinstance(artifact_plan.get("artifacts", []), list)
        else []
    )
    for artifact in artifacts:
        if not isinstance(artifact, dict):
            continue
        if str(artifact.get("artifact_id", "") or "").strip() == normalized_artifact_id:
            return artifact
    return {}


def _artifact_ids_by_filename_map(
    artifact_plan: dict[str, Any],
) -> dict[str, list[str]]:
    mapping: dict[str, list[str]] = {}
    for artifact_id, filename in _artifact_filename_map(artifact_plan).items():
        normalized_filename = str(filename or "").strip()
        normalized_artifact_id = str(artifact_id or "").strip()
        if not normalized_filename or not normalized_artifact_id:
            continue
        mapping.setdefault(normalized_filename, []).append(normalized_artifact_id)
    return mapping


def _artifact_targets_section(
    *,
    artifact: dict[str, Any],
    section_key: str,
) -> bool:
    if not isinstance(artifact, dict):
        return False
    target_section = (
        "appendix"
        if str(section_key or "").strip() == "conclusion"
        and bool(artifact.get("appendix_ok", False))
        else str(section_key or "").strip()
    )
    required_sections = {
        str(item or "").strip()
        for item in (
            artifact.get("required_for_sections", [])
            if isinstance(artifact.get("required_for_sections", []), list)
            else []
        )
        if str(item or "").strip()
    }
    if required_sections:
        return target_section in required_sections
    placement = str(artifact.get("placement", "") or "").strip()
    if placement:
        return placement == target_section
    return False


def _artifact_is_table_like(artifact: dict[str, Any]) -> bool:
    if not isinstance(artifact, dict):
        return False
    from core.scientific_plotting.style_registry import resolve_plot_kind

    artifact_type = str(artifact.get("artifact_type", "") or "").strip().lower()
    if "table" in artifact_type:
        return True
    render_contract = (
        artifact.get("render_contract", {})
        if isinstance(artifact.get("render_contract", {}), dict)
        else {}
    )
    plot_kind = resolve_plot_kind(
        plot_kind=str(render_contract.get("plot_kind", "") or "").strip(),
        style_name=str(render_contract.get("style", "") or "").strip(),
    )
    return plot_kind == "table"


def _artifact_display_label(artifact: dict[str, Any]) -> str:
    if not isinstance(artifact, dict):
        return ""
    return str(
        artifact.get("artifact_label", "")
        or artifact.get("artifact_id", "")
        or artifact.get("artifact_type", "")
        or ""
    ).strip()


def _artifact_prompt_must_cover_lines(
    *,
    section_key: str,
    artifact_plan: dict[str, Any],
    allowed_artifact_refs: list[str],
) -> list[str]:
    normalized_section = str(section_key or "").strip()
    allowed_ids = [
        str(item or "").strip()
        for item in (allowed_artifact_refs if isinstance(allowed_artifact_refs, list) else [])
        if str(item or "").strip()
    ]
    if not allowed_ids:
        return []

    rows = [
        _artifact_by_id(artifact_plan, artifact_id)
        for artifact_id in allowed_ids
    ]
    rows = [row for row in rows if isinstance(row, dict) and row]

    if normalized_section == "experiments":
        table_ids = [
            str(row.get("artifact_id", "") or "").strip()
            for row in rows
            if _artifact_is_table_like(row)
        ]
        lines: list[str] = []
        if table_ids:
            lines.append(
                "Keep the experiments narrative aligned with the planned result tables and state the same cohort ordering plus baseline/model or signed-delta semantics in prose, without copying raw artifact ids."
            )
        return lines

    if normalized_section == "conclusion":
        appendix_labels = [
            _artifact_display_label(row)
            for row in rows
            if bool(row.get("appendix_ok", False))
        ]
        appendix_ids = [
            str(row.get("artifact_id", "") or "").strip()
            for row in rows
            if bool(row.get("appendix_ok", False))
            and str(row.get("artifact_id", "") or "").strip()
        ]
        if appendix_ids:
            return [
                "Route reproducibility-heavy or reviewer-traceability detail through human-readable appendix references"
                + (
                    " ("
                    + ", ".join(label for label in appendix_labels if label)[:180]
                    + ")"
                    if any(appendix_labels)
                    else ""
                )
                + " rather than repeating internal pipeline bookkeeping or raw artifact ids in the conclusion."
            ]
    return []


def _claim_rows_for_section(
    *,
    section_key: str,
    claim_graph: dict[str, Any],
) -> list[dict[str, Any]]:
    claims = (
        claim_graph.get("claims", [])
        if isinstance(claim_graph.get("claims", []), list)
        else []
    )
    rows: list[dict[str, Any]] = []
    for claim in claims:
        if not isinstance(claim, dict):
            continue
        claim_type = str(claim.get("claim_type", "") or "").strip()
        disposition = str(claim.get("writeup_disposition", "") or "").strip()
        main_text_eligible = bool(claim.get("main_text_eligible", False))
        if section_key in {"abstract", "conclusion"}:
            if claim_type == "appendix_claim" or not main_text_eligible:
                continue
            if disposition != "main_text":
                continue
        elif section_key == "experiments":
            if claim_type == "appendix_claim":
                continue
            if disposition != "main_text" or not main_text_eligible:
                continue
        else:
            if claim_type == "appendix_claim":
                continue
        rows.append(claim)
    return rows


def _section_claim_payload(
    *,
    section_key: str,
    claim_graph: dict[str, Any],
) -> tuple[list[str], dict[str, str], list[str], list[dict[str, Any]], list[str], list[dict[str, Any]]]:
    claims = _claim_rows_for_section(section_key=section_key, claim_graph=claim_graph)
    all_claims = (
        claim_graph.get("claims", [])
        if isinstance(claim_graph.get("claims", []), list)
        else []
    ) if isinstance(claim_graph, dict) else []
    claim_refs: list[str] = []
    claim_strengths: dict[str, str] = {}
    limitations_refs: list[str] = []
    missing_evidence_refs: list[dict[str, Any]] = []
    evidence_ids: list[str] = []
    counter_evidence_refs: list[dict[str, Any]] = []
    for claim in claims:
        claim_id = str(claim.get("claim_id", "") or "").strip()
        if not claim_id:
            continue
        claim_refs.append(claim_id)
        claim_strengths[claim_id] = str(claim.get("claim_strength", "") or "").strip()
        supporting_ids = [
            str(item or "").strip()
            for item in (
                claim.get("supporting_evidence_ids", [])
                if isinstance(claim.get("supporting_evidence_ids", []), list)
                else []
            )
            if str(item or "").strip()
        ]
        for evidence_id in supporting_ids:
            if evidence_id not in evidence_ids:
                evidence_ids.append(evidence_id)
        counter_ids = [
            str(item or "").strip()
            for item in (
                claim.get("counter_evidence_ids", [])
                if isinstance(claim.get("counter_evidence_ids", []), list)
                else []
            )
            if str(item or "").strip()
        ]
        if counter_ids:
            counter_evidence_refs.append(
                {
                    "claim_id": claim_id,
                    "claim_strength": str(claim.get("claim_strength", "") or "").strip(),
                    "counter_evidence_ids": counter_ids,
                }
            )
        if str(claim.get("writeup_disposition", "") or "").strip() == "limitations":
            limitations_refs.append(claim_id)
        missing_evidence = (
            claim.get("missing_evidence", [])
            if isinstance(claim.get("missing_evidence", []), list)
            else []
        )
        if missing_evidence:
            missing_evidence_refs.append(
                {
                    "claim_id": claim_id,
                    "claim_strength": str(claim.get("claim_strength", "") or "").strip(),
                    "missing_evidence": [
                        str(item or "").strip()
                        for item in missing_evidence
                        if str(item or "").strip()
                    ],
                }
            )
    if section_key in {"experiments", "conclusion"}:
        for claim in all_claims:
            if not isinstance(claim, dict):
                continue
            claim_id = str(claim.get("claim_id", "") or "").strip()
            if not claim_id:
                continue
            claim_strength = str(claim.get("claim_strength", "") or "").strip()
            disposition = str(claim.get("writeup_disposition", "") or "").strip()
            if disposition == "limitations" or claim_strength in {"weak", "unsupported"}:
                if claim_id not in limitations_refs:
                    limitations_refs.append(claim_id)
                missing_evidence = (
                    claim.get("missing_evidence", [])
                    if isinstance(claim.get("missing_evidence", []), list)
                    else []
                )
                if missing_evidence and claim_id not in {
                    str(item.get("claim_id", "") or "").strip()
                    for item in missing_evidence_refs
                    if isinstance(item, dict)
                }:
                    missing_evidence_refs.append(
                        {
                            "claim_id": claim_id,
                            "claim_strength": claim_strength,
                            "missing_evidence": [
                                str(item or "").strip()
                                for item in missing_evidence
                                if str(item or "").strip()
                            ],
                        }
                    )
    return (
        claim_refs,
        claim_strengths,
        limitations_refs,
        missing_evidence_refs,
        evidence_ids,
        counter_evidence_refs,
    )


def _section_allowed_artifact_refs(
    *,
    section_key: str,
    artifact_plan: dict[str, Any],
    figure_review: dict[str, Any],
) -> list[str]:
    artifacts = (
        artifact_plan.get("artifacts", [])
        if isinstance(artifact_plan.get("artifacts", []), list)
        else []
    )
    filename_map = _artifact_filename_map(artifact_plan)
    approved_main_names = set(
        _approved_figure_names_from_review(
            figure_review if isinstance(figure_review, dict) else {},
            review_status="approved_main",
        )
    )
    approved_appendix_names = set(
        _approved_figure_names_from_review(
            figure_review if isinstance(figure_review, dict) else {},
            review_status="approved_appendix",
        )
    )
    review_rows = (
        figure_review.get("figure_reviews", [])
        if isinstance(figure_review, dict)
        and isinstance(figure_review.get("figure_reviews", []), list)
        else []
    )
    review_status_by_filename = {
        str(row.get("filename", "") or "").strip(): str(row.get("review_status", "") or "").strip()
        for row in review_rows
        if isinstance(row, dict) and str(row.get("filename", "") or "").strip()
    }
    refs: list[str] = []
    for artifact in artifacts:
        if not isinstance(artifact, dict):
            continue
        artifact_id = str(artifact.get("artifact_id", "") or "").strip()
        filename = filename_map.get(artifact_id, "")
        placement = str(artifact.get("placement", "") or "").strip()
        allowed_statuses = {
            str(item or "").strip()
            for item in (
                artifact.get("allowed_review_statuses", [])
                if isinstance(artifact.get("allowed_review_statuses", []), list)
                else []
            )
            if str(item or "").strip()
        }
        review_status = review_status_by_filename.get(filename, "")
        if not artifact_id:
            continue
        if section_key == "experiments":
            if not _artifact_targets_section(artifact=artifact, section_key=section_key):
                continue
            if filename and filename in approved_main_names and (
                not allowed_statuses or review_status in allowed_statuses
            ):
                refs.append(artifact_id)
        elif section_key == "conclusion":
            if not _artifact_targets_section(artifact=artifact, section_key=section_key):
                continue
            if (
                bool(artifact.get("appendix_ok", False))
                and filename
                and filename in approved_appendix_names
                and (not allowed_statuses or review_status in allowed_statuses)
            ):
                refs.append(artifact_id)
    return refs


def _build_section_input_payloads(
    *,
    normalized_markdown: dict[str, Any],
    research_packet: dict[str, Any] | None,
    shared_context: dict[str, Any],
    appendix_support: dict[str, Any],
    claim_graph: dict[str, Any],
    artifact_plan: dict[str, Any],
    evidence_ledger: dict[str, Any],
    figure_review: dict[str, Any],
    figure_names: list[str],
    main_figure_names: list[str],
) -> dict[str, dict[str, Any]]:
    sections = (
        normalized_markdown.get("sections", {})
        if isinstance(normalized_markdown.get("sections", {}), dict)
        else {}
    )
    packet = research_packet if isinstance(research_packet, dict) else {}
    hypothesis_text = str(packet.get("hypothesis", "") or shared_context.get("hypothesis", "") or "").strip()
    goal_text = str(packet.get("research_question", "") or shared_context.get("goal", "") or "").strip()
    paper_title = str(packet.get("paper_title", "") or shared_context.get("paper_title", "") or "").strip() or "Untitled Paper"
    filtered_findings = (
        shared_context.get("key_findings", [])
        if isinstance(shared_context.get("key_findings", []), list)
        else []
    )
    final_result_summary = _research_packet_final_result_summary(packet) or (
        shared_context.get("final_result_summary", {})
        if isinstance(shared_context.get("final_result_summary", {}), dict)
        else {}
    )
    stage_summary_rows = (
        (
            shared_context.get("stage_summary_rows", [])
            if isinstance(shared_context.get("stage_summary_rows", []), list)
            else []
        )
        or _research_packet_stage_path_rows(packet)
    )
    parameter_rows = (
        (
            shared_context.get("parameter_rows", [])
            if isinstance(shared_context.get("parameter_rows", []), list)
            else []
        )
        or _research_packet_parameter_rows(packet)
    )
    ablation_rows = (
        (
            shared_context.get("ablation_rows", [])
            if isinstance(shared_context.get("ablation_rows", []), list)
            else []
        )
        or _research_packet_ablation_component_rows(packet)
    )
    evidence_stance = str(shared_context.get("evidence_stance", "") or "").strip() or "mixed"
    domain_metadata = {
        "domain_key": shared_context.get("domain_key", ""),
        "domain_context": (
            shared_context.get("domain_context", {})
            if isinstance(shared_context.get("domain_context", {}), dict)
            else {}
        ),
        "domain_keywords": (
            shared_context.get("domain_keywords", [])
            if isinstance(shared_context.get("domain_keywords", []), list)
            else []
        ),
        "search_keywords": (
            shared_context.get("search_keywords", [])
            if isinstance(shared_context.get("search_keywords", []), list)
            else []
        ),
        "detected_language": shared_context.get("detected_language", "Unknown"),
    }
    reference_candidates = (
        packet.get("reference_candidates", [])
        if isinstance(packet.get("reference_candidates", []), list)
        else []
    ) or (
        shared_context.get("reference_candidates", [])
        if isinstance(shared_context.get("reference_candidates", []), list)
        else []
    )
    secondary_reference_candidates = (
        packet.get("secondary_reference_candidates", [])
        if isinstance(packet.get("secondary_reference_candidates", []), list)
        else []
    ) or (
        shared_context.get("secondary_reference_candidates", [])
        if isinstance(shared_context.get("secondary_reference_candidates", []), list)
        else []
    )
    reference_seed_sentences = _build_reference_seed_sentences(
        reference_candidates,
        domain_metadata=domain_metadata,
    )
    validated_main_figure_names = [
        str(item or "").strip()
        for item in (main_figure_names if isinstance(main_figure_names, list) else [])
        if str(item or "").strip()
    ]
    validated_figure_names = [
        str(item or "").strip()
        for item in (figure_names if isinstance(figure_names, list) else [])
        if str(item or "").strip()
    ]
    appendix_figure_refs = [
        str(item or "").strip()
        for item in (
            appendix_support.get("appendix_figure_refs", [])
            if isinstance(appendix_support.get("appendix_figure_refs", []), list)
            else []
        )
        if str(item or "").strip()
    ]
    artifact_ids_by_filename = _artifact_ids_by_filename_map(artifact_plan)
    constraints = (
        packet.get("constraints", {})
        if isinstance(packet.get("constraints", {}), dict)
        else {}
    )
    main_text_page_target = int(
        constraints.get(
            "main_text_page_target",
            constraints.get("page_limit", PaperConfig.MULTIMODAL_PAGE_LIMIT),
        )
        or 0
    )
    section_inputs: dict[str, dict[str, Any]] = {}
    for section_key in SIX_SECTION_ORDER:
        table_refs: list[str] = []
        appendix_refs: list[str] = []
        evidence_refs: list[str] = []
        figure_refs: list[str] = []
        (
            claim_refs,
            claim_strengths,
            limitations_refs,
            missing_evidence_refs,
            evidence_ids,
            counter_evidence_refs,
        ) = _section_claim_payload(
            section_key=section_key,
            claim_graph=claim_graph,
        )
        allowed_artifact_refs = _section_allowed_artifact_refs(
            section_key=section_key,
            artifact_plan=artifact_plan,
            figure_review=figure_review,
        )
        artifact_must_cover = _artifact_prompt_must_cover_lines(
            section_key=section_key,
            artifact_plan=artifact_plan,
            allowed_artifact_refs=allowed_artifact_refs,
        )
        section_digest_figure_names = list(validated_figure_names)
        if section_key == "experiments":
            if shared_context.get("stage_summary_rows"):
                table_refs.append("stage_summary_rows")
            if shared_context.get("ablation_rows"):
                table_refs.append("ablation_rows")
            for artifact_id in allowed_artifact_refs:
                artifact = _artifact_by_id(artifact_plan, artifact_id)
                if not _artifact_is_table_like(artifact):
                    continue
                normalized_artifact_id = str(artifact_id or "").strip()
                if normalized_artifact_id and normalized_artifact_id not in table_refs:
                    table_refs.append(normalized_artifact_id)
            evidence_refs.extend(
                ["final_result_summary", "stage_metrics_summary", "ablation_summary"]
            )
            evidence_refs.extend(evidence_ids)
            if allowed_artifact_refs:
                allowed_artifact_ref_set = {
                    str(item or "").strip()
                    for item in allowed_artifact_refs
                    if str(item or "").strip()
                }
                figure_refs = [
                    filename
                    for filename in validated_main_figure_names
                    if any(
                        artifact_id in allowed_artifact_ref_set
                        for artifact_id in artifact_ids_by_filename.get(filename, [])
                    )
                ]
            else:
                figure_refs = list(validated_main_figure_names)
            section_digest_figure_names = list(figure_refs)
            appendix_refs.extend(["parameter_rows", "stage_hypothesis_evolution", *appendix_figure_refs])
        elif section_key in {"introduction", "related_work"}:
            if reference_candidates:
                evidence_refs.append("reference_candidates")
        elif section_key == "methodology":
            evidence_refs.append("executed_parameter_summary")
            appendix_refs.extend(["parameter_rows", *appendix_figure_refs])
        elif section_key == "conclusion":
            evidence_refs.extend(evidence_ids)
            appendix_refs.extend(
                [
                    str(item or "").strip()
                    for item in allowed_artifact_refs
                    if str(item or "").strip()
                ]
            )
            appendix_refs.extend(
                ["stage_hypothesis_evolution", "references_text", "appendix_sections", *appendix_figure_refs]
            )
        table_refs = list(dict.fromkeys(ref for ref in table_refs if str(ref or "").strip()))
        appendix_refs = list(
            dict.fromkeys(ref for ref in appendix_refs if str(ref or "").strip())
        )
        must_cover_context = dict(shared_context)
        must_cover_context["stage_summary_rows"] = stage_summary_rows
        must_cover_context["ablation_rows"] = ablation_rows
        must_cover = _section_must_cover(
            section_key,
            must_cover_context,
            appendix_support,
        )
        must_cover.extend(
            line
            for line in artifact_must_cover
            if line and line not in must_cover
        )
        draft_markdown = str(sections.get(section_key, "") or "").strip()
        if not draft_markdown or _contains_internal_pipeline_language(draft_markdown):
            fallback_sections = _build_seed_paper_markdown_from_context(
                goal=goal_text,
                hypothesis=hypothesis_text,
                domain=str(shared_context.get("domain", "") or "").strip(),
                domain_metadata=domain_metadata,
                final_objective_summary={
                    "final_objective_status": (
                        _research_packet_experiment_protocol(packet).get("final_objective_status", "")
                        or shared_context.get("final_objective_status", "")
                    ),
                    "recommended_next_action": shared_context.get("recommended_next_action", ""),
                    "gate_decision": (
                        _research_packet_experiment_protocol(packet).get("paper_gate_decision", "")
                        or shared_context.get("paper_gate_decision", "")
                    ),
                },
                key_findings=filtered_findings,
                final_result_summary=final_result_summary,
                stage_metrics_summary=(
                    shared_context.get("stage_metrics_summary", {})
                    if isinstance(shared_context.get("stage_metrics_summary", {}), dict)
                    else {}
                ),
                stage4_exploration_summary=(
                    shared_context.get("stage4_exploration_summary", {})
                    if isinstance(shared_context.get("stage4_exploration_summary", {}), dict)
                    else {}
                ),
                stage_summary_rows=stage_summary_rows,
                parameter_rows=parameter_rows,
                ablation_rows=ablation_rows,
            )
            fallback_normalized = normalize_markdown_to_six_sections(fallback_sections)
            fallback_sections_map = (
                fallback_normalized.get("sections", {})
                if isinstance(fallback_normalized.get("sections", {}), dict)
                else {}
            )
            draft_markdown = str(fallback_sections_map.get(section_key, "") or "").strip()
        if section_key in {"introduction", "related_work"} and reference_seed_sentences:
            if section_key == "introduction":
                seed_lines = reference_seed_sentences[:1]
            else:
                seed_lines = reference_seed_sentences
            draft_markdown = _prepend_unique_lines(draft_markdown, seed_lines)
        section_inputs[section_key] = {
            "schema_version": "multimodal_section_input_v1",
            "section_key": section_key,
            "section_title": SECTION_TITLES[section_key],
            "narrative_role": f"Write the {SECTION_TITLES[section_key]} section within the fixed six-section paper structure.",
            "writing_goal": _section_writing_goal(section_key),
            "story_beats": _section_story_beats(
                section_key,
                title=paper_title,
                goal=goal_text,
                hypothesis=hypothesis_text,
                domain=str(shared_context.get("domain", "") or "").strip(),
                domain_metadata=domain_metadata,
                key_findings=filtered_findings,
                final_result_summary=final_result_summary,
                stage_summary_rows=stage_summary_rows,
                parameter_rows=parameter_rows,
                ablation_rows=ablation_rows,
                evidence_stance=evidence_stance,
            ),
            "evidence_digest": _section_evidence_digest(
                section_key,
                key_findings=filtered_findings,
                final_result_summary=final_result_summary,
                stage_summary_rows=stage_summary_rows,
                parameter_rows=parameter_rows,
                ablation_rows=ablation_rows,
                figure_names=section_digest_figure_names,
                reference_candidates=reference_candidates,
            ),
            "reference_candidates": [
                {
                    "cite_key": candidate.get("cite_key", ""),
                    "title": candidate.get("title", ""),
                    "authors": candidate.get("authors", []),
                    "venue": candidate.get("venue", ""),
                    "year": candidate.get("year", ""),
                }
                for candidate in reference_candidates[:8]
                if isinstance(candidate, dict)
            ],
            "secondary_reference_candidates": [
                {
                    "cite_key": candidate.get("cite_key", ""),
                    "title": candidate.get("title", ""),
                    "authors": candidate.get("authors", []),
                    "venue": candidate.get("venue", ""),
                    "year": candidate.get("year", ""),
                }
                for candidate in secondary_reference_candidates[:8]
                if isinstance(candidate, dict)
            ],
            "citation_requirements": _section_citation_requirements(section_key),
            "budget_hint": _section_budget_hint(
                section_key,
                main_text_page_target=main_text_page_target,
            ),
            "avoid_phrases": list(INTERNAL_PIPELINE_PHRASES),
            "must_cover": must_cover,
            "claim_refs": claim_refs,
            "claim_strengths": claim_strengths,
            "allowed_artifact_refs": allowed_artifact_refs,
            "limitations_refs": limitations_refs,
            "missing_evidence_refs": missing_evidence_refs,
            "counter_evidence_refs": counter_evidence_refs,
            "evidence_refs": evidence_refs,
            "evidence_ids": evidence_ids,
            "table_refs": table_refs,
            "figure_refs": figure_refs,
            "appendix_refs": appendix_refs,
            "draft_markdown": draft_markdown,
        }
    return section_inputs


def _build_summary_payload(
    *,
    stage_name: str,
    narrative: str,
    numeric_metrics: dict[str, float],
    artifact_paths: dict[str, str],
    plot_names: list[str],
    metric_pairs: list[dict[str, Any]],
    key_findings: list[str],
    analysis_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    analysis = {
        "stage_name": stage_name,
        "key_findings": key_findings,
        "paired_metric_count": len(metric_pairs),
    }
    if isinstance(analysis_context, dict):
        for key, value in analysis_context.items():
            if isinstance(value, str):
                if value.strip():
                    analysis[key] = value
                continue
            if value:
                analysis[key] = value
    summary: dict[str, Any] = {
        "best node": {
            "overall_plan": narrative,
            "analysis": analysis,
            "metric": numeric_metrics,
            "code": artifact_paths,
            "plot_analyses": [
                {
                    "figure": plot_name,
                    "purpose": "Locally generated deterministic figure for template-based PDF writeup.",
                }
                for plot_name in plot_names
            ],
            "vlm_feedback_summary": "No native VLM review was exported from the local workflow adapter.",
        }
    }
    return summary


def _build_stage_evidence_ablation_payload(
    final_closure: dict[str, Any],
) -> list[dict[str, Any]]:
    if not isinstance(final_closure, dict):
        return []
    ablation_summary = (
        final_closure.get("ablation_summary", {})
        if isinstance(final_closure.get("ablation_summary", {}), dict)
        else {}
    )
    ablation_table = (
        ablation_summary.get("ablation_table", [])
        if isinstance(ablation_summary.get("ablation_table", []), list)
        else []
    )
    component_comparison = (
        ablation_summary.get("component_comparison", {})
        if isinstance(ablation_summary.get("component_comparison", {}), dict)
        else {}
    )
    fairness_check = (
        ablation_summary.get("controlled_fairness_check", {})
        if isinstance(ablation_summary.get("controlled_fairness_check", {}), dict)
        else {}
    )
    report_interpretation = str(
        ablation_summary.get("report_interpretation", "") or ""
    ).strip()
    payload: list[dict[str, Any]] = []
    for row in ablation_table:
        if not isinstance(row, dict):
            continue
        ablation_name = str(
            row.get("component")
            or row.get("variant")
            or row.get("name")
            or "ablation"
        ).strip()
        analysis = {
            "notes": str(row.get("notes", "") or "").strip(),
            "component_signal": (
                component_comparison.get(ablation_name, {})
                if isinstance(component_comparison.get(ablation_name, {}), dict)
                else {}
            ),
            "controlled_fairness_check": fairness_check,
            "report_interpretation": report_interpretation,
        }
        payload.append(
            {
                "ablation_name": ablation_name or "ablation",
                "overall_plan": "Consume the exported stage-evidence ablation row directly from the final closure bundle.",
                "analysis": analysis,
                "metric": row,
                "plot_analyses": [
                    {
                        "figure_id": "main_ablation_effects",
                        "figure": "main_ablation_effects.png",
                        "purpose": "Stage-evidence ablation comparison exported from the final closure bundle.",
                    }
                ],
                "vlm_feedback_summary": "No VLM ablation review available.",
            }
        )
    return payload


def _build_ablation_payload_from_rows(
    ablation_rows: list[dict[str, Any]],
    *,
    ablation_summary_context: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    summary_context = (
        ablation_summary_context
        if isinstance(ablation_summary_context, dict)
        else {}
    )
    component_comparison = (
        summary_context.get("component_comparison", {})
        if isinstance(summary_context.get("component_comparison", {}), dict)
        else {}
    )
    fairness_check = (
        summary_context.get("controlled_fairness_check", {})
        if isinstance(summary_context.get("controlled_fairness_check", {}), dict)
        else {}
    )
    report_interpretation = str(
        summary_context.get("report_interpretation", "") or ""
    ).strip()
    payload: list[dict[str, Any]] = []
    for row in ablation_rows:
        if not isinstance(row, dict):
            continue
        ablation_name = str(
            row.get("ablation_name")
            or row.get("component")
            or row.get("variant")
            or row.get("name")
            or "ablation"
        ).strip()
        signal_key = str(row.get("component") or ablation_name).strip()
        payload.append(
            {
                "ablation_name": ablation_name or "ablation",
                "overall_plan": "Consume the exported ablation row directly from the shared writeup context.",
                "analysis": {
                    "notes": str(row.get("notes", "") or "").strip(),
                    "component_signal": (
                        component_comparison.get(signal_key, {})
                        if isinstance(component_comparison.get(signal_key, {}), dict)
                        else {}
                    ),
                    "controlled_fairness_check": fairness_check,
                    "report_interpretation": report_interpretation,
                },
                "metric": row,
                "plot_analyses": [
                    {
                        "figure_id": "main_ablation_effects",
                        "figure": "main_ablation_effects.png",
                        "purpose": "Ablation comparison exported from the shared writeup context.",
                    }
                ],
                "vlm_feedback_summary": "No VLM ablation review available.",
            }
        )
    return payload


def _build_ablation_payload(
    metric_pairs: list[dict[str, Any]],
    *,
    final_closure: dict[str, Any] | None = None,
    shared_context: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    shared = shared_context if isinstance(shared_context, dict) else {}
    shared_rows = (
        shared.get("ablation_rows", [])
        if isinstance(shared.get("ablation_rows", []), list)
        else []
    )
    if shared_rows:
        return _build_ablation_payload_from_rows(
            shared_rows,
            ablation_summary_context=(
                shared.get("ablation_summary", {})
                if isinstance(shared.get("ablation_summary", {}), dict)
                else {}
            ),
        )
    closure_payload = (
        final_closure if isinstance(final_closure, dict) else {}
    )
    stage_evidence_payload = _build_stage_evidence_ablation_payload(
        closure_payload
    )
    if stage_evidence_payload:
        return stage_evidence_payload

    if not metric_pairs:
        return [
            {
                "ablation_name": "local_adapter_context",
                "overall_plan": "No explicit ablation package was available; the local adapter exported only canonical metrics and deterministic figures.",
                "analysis": "The multimodal PDF stage should treat this as auxiliary structured context rather than a protocol-grade ablation report.",
                "metric": {},
                "plot_analyses": [],
                "vlm_feedback_summary": "No VLM ablation review available.",
            }
        ]

    payload: list[dict[str, Any]] = []
    for pair in metric_pairs:
        metric_name = str(pair.get("metric_name", "") or "").strip()
        payload.append(
            {
                "ablation_name": f"baseline_comparison_{metric_name or 'metric'}",
                "overall_plan": f"Compare the exported model metric '{metric_name}' against its baseline counterpart.",
                "analysis": {
                    "baseline_metric_name": pair.get("baseline_metric_name"),
                    "delta": pair.get("delta"),
                },
                "metric": pair,
                "plot_analyses": [
                    {
                        "figure_id": "main_tm_delta_comparison",
                        "figure": "main_tm_delta_comparison.png",
                        "purpose": f"Direct baseline-vs-model comparison for '{metric_name}'.",
                    }
                ],
                "vlm_feedback_summary": "No VLM ablation review available.",
            }
        )
    return payload


def _build_artifact_paths(
    experiment_results: dict[str, Any],
    *,
    final_closure: dict[str, Any] | None = None,
    materials_handoff: dict[str, Any] | None = None,
) -> dict[str, str]:
    _, artifacts = _extract_execution_context(experiment_results)
    desired_keys = (
        "artifact_root",
        "metrics_json",
        "structured_metrics_json",
        "dataset_manifest_json",
        "run_manifest_json",
        "report_md",
        "result_file",
        "run_summary_json",
        "host_status_json",
        "final_closure_json",
        "experiment_materials_handoff_json",
    )
    result: dict[str, str] = {}
    for key in desired_keys:
        value = _normalize_artifact_path_text(artifacts.get(key, ""))
        if value:
            result[key] = value
    fallback_indexes = []
    closure_context = _build_closure_context(
        final_closure if isinstance(final_closure, dict) else {}
    )
    materials_context = _build_materials_context(
        materials_handoff if isinstance(materials_handoff, dict) else {}
    )
    for context in (closure_context, materials_context):
        artifact_path_index = (
            context.get("artifact_path_index", {})
            if isinstance(context.get("artifact_path_index", {}), dict)
            else {}
        )
        if artifact_path_index:
            fallback_indexes.append(artifact_path_index)
    for artifact_path_index in fallback_indexes:
        canonical_artifacts = (
            artifact_path_index.get("canonical_artifacts", {})
            if isinstance(artifact_path_index.get("canonical_artifacts", {}), dict)
            else {}
        )
        host_run = (
            artifact_path_index.get("host_run", {})
            if isinstance(artifact_path_index.get("host_run", {}), dict)
            else {}
        )
        fallback_values = {
            **{key: canonical_artifacts.get(key, "") for key in desired_keys},
            "run_summary_json": host_run.get("run_summary_json", ""),
            "host_status_json": host_run.get("host_status_json", ""),
            "final_closure_json": host_run.get("final_closure_json", ""),
            "experiment_materials_handoff_json": (
                host_run.get("experiment_materials_handoff_json", "")
                or host_run.get("materials_handoff_json", "")
            ),
        }
        for key, value in fallback_values.items():
            if result.get(key):
                continue
            normalized = _normalize_artifact_path_text(value)
            if normalized:
                result[key] = normalized
    return result


def _resolve_paper_facing_hypothesis(
    *,
    hypothesis: str,
    final_closure: dict[str, Any],
    materials_handoff: dict[str, Any] | None = None,
) -> str:
    closure_payload = final_closure if isinstance(final_closure, dict) else {}
    paper_facing_payload = (
        closure_payload.get("paper_facing_final_hypothesis", {})
        if isinstance(closure_payload.get("paper_facing_final_hypothesis", {}), dict)
        else {}
    )
    paper_hypothesis = str(paper_facing_payload.get("text", "") or "").strip()
    materials_payload = materials_handoff if isinstance(materials_handoff, dict) else {}
    materials_final_hypothesis = (
        materials_payload.get("final_hypothesis", {})
        if isinstance(materials_payload.get("final_hypothesis", {}), dict)
        else {}
    )
    materials_hypothesis_text = str(
        materials_final_hypothesis.get("text", "") or ""
    ).strip()
    return (
        paper_hypothesis
        or materials_hypothesis_text
        or str(hypothesis or "").strip()
    )


def _copy_executable_sources(
    *,
    final_closure: dict[str, Any],
    materials_handoff: dict[str, Any] | None = None,
    artifacts_dir: Path,
) -> list[dict[str, str]]:
    closure_payload = final_closure if isinstance(final_closure, dict) else {}
    materials_payload = materials_handoff if isinstance(materials_handoff, dict) else {}
    executable_sources = (
        closure_payload.get("executable_sources", {})
        if isinstance(closure_payload.get("executable_sources", {}), dict)
        else (
            materials_payload.get("executable_source_index", {})
            if isinstance(materials_payload.get("executable_source_index", {}), dict)
            else {}
        )
    )
    entries = (
        executable_sources.get("entries", [])
        if isinstance(executable_sources.get("entries", []), list)
        else []
    )
    copied_entries: list[dict[str, str]] = []
    destination_root = _ensure_dir(artifacts_dir / "generated")
    for item in entries:
        if not isinstance(item, dict):
            continue
        source_path = _workspace_to_host_path(
            item.get("copied_path") or item.get("original_path")
        )
        if not str(source_path).strip() or not source_path.exists() or not source_path.is_file():
            continue
        destination_name = str(item.get("relative_path", "") or "").strip()
        destination_path = (
            artifacts_dir / destination_name
            if destination_name
            else destination_root / source_path.name
        )
        copied_path = _copy_file_if_exists(source_path, destination_path)
        if not copied_path:
            continue
        copied_entries.append(
            {
                "source_path": str(source_path),
                "project_path": copied_path,
                "relative_path": str(Path(copied_path).relative_to(artifacts_dir)),
            }
        )
    return copied_entries


def _copy_stage_artifacts(
    *,
    artifacts_dir: Path,
    stage_summary_rows: list[dict[str, Any]],
    materials_context: dict[str, Any],
    closure_context: dict[str, Any],
) -> list[dict[str, str]]:
    copied_entries: list[dict[str, str]] = []
    seen_destinations: set[str] = set()
    stage_indexes: list[dict[str, Any]] = []
    for context in (materials_context, closure_context):
        artifact_path_index = (
            context.get("artifact_path_index", {})
            if isinstance(context.get("artifact_path_index", {}), dict)
            else {}
        )
        stages = (
            artifact_path_index.get("stages", {})
            if isinstance(artifact_path_index.get("stages", {}), dict)
            else {}
        )
        if stages:
            stage_indexes.append(stages)

    def copy_entry(
        *,
        stage_name: str,
        source_key: str,
        path_text: Any,
        destination: Path,
        artifact_kind: str,
    ) -> None:
        source_path = _workspace_to_host_path(path_text)
        if not str(source_path).strip() or not source_path.exists() or not source_path.is_file():
            return
        destination_key = str(destination.resolve())
        if destination_key in seen_destinations:
            return
        copied_path = _copy_file_if_exists(source_path, destination)
        if not copied_path:
            return
        seen_destinations.add(destination_key)
        copied_entries.append(
            {
                "stage_name": stage_name,
                "artifact_key": source_key,
                "artifact_kind": artifact_kind,
                "source_path": str(source_path),
                "project_path": copied_path,
                "relative_path": str(Path(copied_path).relative_to(artifacts_dir)),
            }
        )

    for row in stage_summary_rows:
        if not isinstance(row, dict):
            continue
        stage_name = str(row.get("stage_name", "") or "").strip()
        if not stage_name:
            continue
        artifact_paths = (
            row.get("artifact_paths", {})
            if isinstance(row.get("artifact_paths", {}), dict)
            else {}
        )
        for artifact_key, path_text in artifact_paths.items():
            normalized_key = str(artifact_key or "").strip()
            if not normalized_key:
                continue
            source_path = _workspace_to_host_path(path_text)
            filename = source_path.name or f"{normalized_key}.json"
            copy_entry(
                stage_name=stage_name,
                source_key=normalized_key,
                path_text=path_text,
                destination=artifacts_dir / "stages" / stage_name / filename,
                artifact_kind="stage_artifact",
            )
        for stages in stage_indexes:
            stage_index_entry = (
                stages.get(stage_name, {})
                if isinstance(stages.get(stage_name, {}), dict)
                else {}
            )
            stage_record_json = stage_index_entry.get("stage_record_json", "")
            if stage_record_json:
                copy_entry(
                    stage_name=stage_name,
                    source_key="stage_record_json",
                    path_text=stage_record_json,
                    destination=artifacts_dir / "stages" / stage_name / "stage_record.json",
                    artifact_kind="stage_record",
                )
    return copied_entries


def _metric_unit_label(metric_name: str) -> str:
    lowered = str(metric_name or "").strip().lower()
    if "rmsd" in lowered:
        return "angstrom"
    if "loss" in lowered:
        return "loss"
    if "runtime" in lowered:
        return "seconds"
    if "memory" in lowered:
        return "mb"
    if any(
        token in lowered
        for token in ("accuracy", "precision", "recall", "f1", "auc", "score")
    ):
        return "score"
    return "value"


def _metric_objective_direction(metric_name: str) -> str:
    lowered = str(metric_name or "").strip().lower()
    if any(
        token in lowered
        for token in ("loss", "error", "rmsd", "runtime", "memory")
    ):
        return "lower_is_better"
    return "higher_is_better"


def _display_metric_label(metric_name: str) -> str:
    text = str(metric_name or "").strip()
    if text.lower().startswith("metrics."):
        text = text.split(".", 1)[1]
    text = text.replace("_", " ")
    text = re.sub(r"\btm score\b", "TM-score", text, flags=re.IGNORECASE)
    text = re.sub(r"\bf1\b", "F1", text, flags=re.IGNORECASE)
    return text or "metric"


def _normalize_ablation_component_key(value: Any) -> str:
    return str(value or "").strip().lower().replace(" ", "_")


def _select_representative_ablation_rows(
    ablation_rows: list[dict[str, Any]],
    *,
    limit: int,
) -> list[dict[str, Any]]:
    if not isinstance(ablation_rows, list):
        return []

    preferred_component_order = (
        "retrieval_pair_bias_signal",
        "pair_gate_mlp",
        "identity_calibration",
    )
    preferred_cohort_order = (
        "low_homology_holdout",
        "broad_post_cutoff_panel",
        "moderate_homology_expansion",
        "near_copy_challenge",
    )

    grouped: dict[str, list[tuple[int, dict[str, Any]]]] = {}
    encounter_order: list[str] = []
    for index, row in enumerate(ablation_rows):
        if not isinstance(row, dict):
            continue
        component_key = _normalize_ablation_component_key(
            row.get("component")
            or row.get("ablation_name")
            or row.get("variant")
            or ""
        )
        if not component_key:
            continue
        if component_key not in grouped:
            grouped[component_key] = []
            encounter_order.append(component_key)
        grouped[component_key].append((index, row))

    def _pick_row(entries: list[tuple[int, dict[str, Any]]]) -> dict[str, Any]:
        def sort_key(item: tuple[int, dict[str, Any]]) -> tuple[int, int]:
            index, row = item
            cohort_key = _normalize_ablation_component_key(row.get("cohort", ""))
            try:
                cohort_rank = preferred_cohort_order.index(cohort_key)
            except ValueError:
                cohort_rank = len(preferred_cohort_order)
            return (cohort_rank, index)

        return min(entries, key=sort_key)[1]

    ordered_components: list[str] = []
    for component_key in preferred_component_order:
        if component_key in grouped and component_key not in ordered_components:
            ordered_components.append(component_key)
    for component_key in encounter_order:
        if component_key not in ordered_components:
            ordered_components.append(component_key)

    selected_rows: list[dict[str, Any]] = []
    for component_key in ordered_components:
        selected_rows.append(_pick_row(grouped[component_key]))
        if len(selected_rows) >= limit:
            break
    return selected_rows


def _ablation_semantic_key(
    row: dict[str, Any],
    *,
    metric_name: str = "",
) -> str:
    if not isinstance(row, dict):
        return ""
    component = _normalize_ablation_component_key(
        row.get("component")
        or row.get("ablation_name")
        or row.get("variant")
        or row.get("label")
        or ""
    )
    cohort = _normalize_ablation_component_key(row.get("cohort", ""))
    comparison = _normalize_ablation_component_key(row.get("comparison", ""))
    metric_key = _normalize_ablation_component_key(
        metric_name or row.get("metric_name", "") or ""
    )
    return "::".join(part for part in (component, cohort, comparison, metric_key) if part)


def _humanize_compact_key(value: Any) -> str:
    text = str(value or "").strip().replace("_", " ")
    if not text:
        return ""
    return text[:1].upper() + text[1:]


def _ablation_detail_label(row: dict[str, Any]) -> str:
    if not isinstance(row, dict):
        return ""
    parts = [
        _humanize_compact_key(row.get("cohort", "")),
        _humanize_compact_key(row.get("comparison", "")),
    ]
    return " | ".join(part for part in parts if part)


def _select_preferred_metric_key(rows: list[dict[str, Any]]) -> str:
    if not isinstance(rows, list):
        return ""
    preferred_tokens = (
        "tm_score_effect",
        "tm_score_delta",
        "tm_delta",
        "tm_score",
        "improvement",
        "accuracy",
        "f1",
        "auc",
        "rmsd",
        "loss",
        "runtime",
        "memory",
        "precision",
        "recall",
    )
    candidates: list[str] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        for key, value in row.items():
            if key in {
                "row_index",
                "notes",
                "component",
                "variant",
                "ablation_name",
                "target_count",
            }:
                continue
            if str(key or "").startswith(("control_", "treatment_")):
                continue
            if _is_number(value):
                candidates.append(str(key or "").strip())
    deduped = list(dict.fromkeys(candidate for candidate in candidates if candidate))
    if not deduped:
        return ""
    for token in preferred_tokens:
        for candidate in deduped:
            if token in candidate.lower():
                return candidate
    return deduped[0]


def _build_variant_metric_rows(
    *,
    final_result_summary: dict[str, Any],
    stage4_exploration_summary: dict[str, Any],
    ablation_summary: dict[str, Any],
) -> list[dict[str, Any]]:
    metrics_payload = (
        final_result_summary.get("metrics", {})
        if isinstance(final_result_summary.get("metrics", {}), dict)
        else {}
    )
    flattened_metrics = {
        _clean_metric_name(key): value
        for key, value in _flatten_numeric_metrics(metrics_payload).items()
    }
    metric_pairs = _build_metric_pairs(flattened_metrics)
    rows: list[dict[str, Any]] = []
    for pair in metric_pairs[:8]:
        metric_name = str(pair.get("metric_name", "") or "").strip()
        rows.append(
            {
                "label": _display_metric_label(metric_name),
                "metric_name": metric_name,
                "baseline_value": float(pair.get("baseline_value", 0.0) or 0.0),
                "model_value": float(pair.get("model_value", 0.0) or 0.0),
                "delta": float(pair.get("delta", 0.0) or 0.0),
                "unit": _metric_unit_label(metric_name),
                "objective_direction": _metric_objective_direction(metric_name),
                "source": "final_result_summary.metrics",
            }
        )

    if rows:
        return rows

    rows = _build_final_metric_comparison_rows(
        final_result_summary=final_result_summary,
        ablation_summary=ablation_summary,
    )
    if rows:
        return rows[:8]

    comparison_pairs = _build_stage4_tm_delta_pairs(stage4_exploration_summary)
    if comparison_pairs:
        return comparison_pairs[:8]

    component_comparison = (
        ablation_summary.get("component_comparison", {})
        if isinstance(ablation_summary.get("component_comparison", {}), dict)
        else {}
    )
    baseline_metrics = (
        component_comparison.get("baseline_metrics", {})
        if isinstance(component_comparison.get("baseline_metrics", {}), dict)
        else {}
    )
    variant_metrics = (
        component_comparison.get("variant_metrics", {})
        if isinstance(component_comparison.get("variant_metrics", {}), dict)
        else {}
    )
    merged_metrics = {
        **{f"baseline_{_clean_metric_name(key)}": float(value) for key, value in _flatten_numeric_metrics(baseline_metrics).items()},
        **{_clean_metric_name(key): float(value) for key, value in _flatten_numeric_metrics(variant_metrics).items()},
    }
    for pair in _build_metric_pairs(merged_metrics)[:8]:
        metric_name = str(pair.get("metric_name", "") or "").strip()
        rows.append(
            {
                "label": _display_metric_label(metric_name),
                "metric_name": metric_name,
                "baseline_value": float(pair.get("baseline_value", 0.0) or 0.0),
                "model_value": float(pair.get("model_value", 0.0) or 0.0),
                "delta": float(pair.get("delta", 0.0) or 0.0),
                "unit": _metric_unit_label(metric_name),
                "objective_direction": _metric_objective_direction(metric_name),
                "source": "ablation_summary.component_comparison",
            }
        )

    if rows:
        return rows

    multi_dataset_validation = (
        stage4_exploration_summary.get("multi_dataset_validation", [])
        if isinstance(stage4_exploration_summary.get("multi_dataset_validation", []), list)
        else []
    )
    for item in multi_dataset_validation:
        if not isinstance(item, dict):
            continue
        metric_name = str(item.get("metric_name", "") or "").strip()
        if not metric_name or not _is_number(item.get("baseline_value")) or not _is_number(item.get("model_value")):
            continue
        baseline_value = float(item.get("baseline_value", 0.0) or 0.0)
        model_value = float(item.get("model_value", 0.0) or 0.0)
        rows.append(
            {
                "label": _display_metric_label(metric_name),
                "metric_name": metric_name,
                "baseline_value": baseline_value,
                "model_value": model_value,
                "delta": model_value - baseline_value,
                "unit": _metric_unit_label(metric_name),
                "objective_direction": _metric_objective_direction(metric_name),
                "source": "stage4_exploration_summary.multi_dataset_validation",
            }
        )
    return rows[:8]


def _build_ablation_effect_rows(
    *,
    ablation_rows: list[dict[str, Any]],
    ablation_summary: dict[str, Any],
) -> list[dict[str, Any]]:
    selected_rows = _select_representative_ablation_rows(ablation_rows, limit=8)
    metric_key = _select_preferred_metric_key(selected_rows)
    rows: list[dict[str, Any]] = []
    if metric_key:
        for item in selected_rows:
            if not isinstance(item, dict) or not _is_number(item.get(metric_key)):
                continue
            label = (
                str(item.get("ablation_name", "") or "").strip()
                or str(item.get("component", "") or "").strip()
                or str(item.get("variant", "") or "").strip()
            )
            if not label:
                continue
            rows.append(
                {
                    "label": label.replace("_", " "),
                    "component": str(
                        item.get("component", "") or item.get("ablation_name", "") or label
                    ).strip(),
                    "cohort": str(item.get("cohort", "") or "").strip(),
                    "comparison": str(item.get("comparison", "") or "").strip(),
                    "detail_label": _ablation_detail_label(item),
                    "semantic_key": _ablation_semantic_key(item, metric_name=metric_key),
                    "metric_name": metric_key,
                    "value": float(item.get(metric_key, 0.0) or 0.0),
                    "unit": _metric_unit_label(metric_key),
                    "objective_direction": _metric_objective_direction(metric_key),
                    "source": "ablation_rows",
                    "target_count": (
                        max(0, int(item.get("target_count", 0)))
                        if _is_number(item.get("target_count"))
                        else 0
                    ),
                }
            )
    if rows:
        return rows

    fairness_check = (
        ablation_summary.get("controlled_fairness_check", {})
        if isinstance(ablation_summary.get("controlled_fairness_check", {}), dict)
        else {}
    )
    for key, value in fairness_check.items():
        if not _is_number(value):
            continue
        rows.append(
            {
                "label": _display_metric_label(key),
                "metric_name": key,
                "value": float(value),
                "unit": _metric_unit_label(key),
                "objective_direction": _metric_objective_direction(key),
                "source": "ablation_summary.controlled_fairness_check",
            }
        )
    return rows[:8]


def _build_training_curve_rows(
    *,
    stage_metrics_summary: dict[str, Any],
    final_result_summary: dict[str, Any],
) -> list[dict[str, Any]]:
    summaries = (
        stage_metrics_summary
        if isinstance(stage_metrics_summary, dict)
        else {}
    )
    preferred_metric_groups = (
            (
                "training_best_local_distance_loss",
                (
                    "training_best_local_distance_loss",
                    "best_training_best_local_distance_loss",
                    "training_best_local_geometry_loss",
                    "best_training_best_local_geometry_loss",
                    "best_local_distance_loss",
                    "local_geometry_loss",
                    "local_distance_loss",
                ),
            ),
        (
            "train_loss",
            (
                "train_loss",
                "training_loss",
                "val_loss",
                "loss",
            ),
        ),
    )
    candidate_metric_key = ""
    candidate_metric_aliases: tuple[str, ...] = ()
    ordered_stage_names = list(summaries.keys())
    for canonical_key, aliases in preferred_metric_groups:
        hit_count = 0
        for stage_name in ordered_stage_names:
            summary = summaries.get(stage_name, {})
            if not isinstance(summary, dict):
                continue
            key_metrics = (
                summary.get("key_metrics", {})
                if isinstance(summary.get("key_metrics", {}), dict)
                else {}
            )
            if any(_is_number(key_metrics.get(alias)) for alias in aliases):
                hit_count += 1
        if hit_count >= 2:
            candidate_metric_key = canonical_key
            candidate_metric_aliases = aliases
            break

    rows: list[dict[str, Any]] = []
    if candidate_metric_key:
        for index, stage_name in enumerate(ordered_stage_names):
            summary = summaries.get(stage_name, {})
            if not isinstance(summary, dict):
                continue
            key_metrics = (
                summary.get("key_metrics", {})
                if isinstance(summary.get("key_metrics", {}), dict)
                else {}
            )
            metric_value = None
            for alias in candidate_metric_aliases:
                if _is_number(key_metrics.get(alias)):
                    metric_value = float(key_metrics.get(alias, 0.0) or 0.0)
                    break
            if metric_value is None:
                continue
            rows.append(
                {
                    "step": index,
                    "label": str(stage_name or "").strip().replace("_", " "),
                    "stage_name": str(stage_name or "").strip(),
                    "loss": metric_value,
                    "metric_name": candidate_metric_key,
                    "unit": _metric_unit_label(candidate_metric_key),
                    "source": "stage_metrics_summary",
                }
            )

    final_metrics = (
        final_result_summary.get("metrics", {})
        if isinstance(final_result_summary.get("metrics", {}), dict)
        else {}
    )
    if candidate_metric_key and _is_number(final_metrics.get(candidate_metric_key)):
        rows.append(
            {
                "step": len(rows),
                "label": "final",
                "stage_name": "final",
                "loss": float(final_metrics.get(candidate_metric_key, 0.0) or 0.0),
                "metric_name": candidate_metric_key,
                "unit": _metric_unit_label(candidate_metric_key),
                "source": "final_result_summary.metrics",
            }
        )
    return rows


def _build_result_table_rows(
    variant_metric_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    preferred_rows = [
        row
        for row in variant_metric_rows
        if isinstance(row, dict)
        and str(row.get("evidence_id", "") or "").strip().startswith("paired_metric_")
        and str(row.get("baseline_variant", "") or "").strip().lower()
        == "esmfold_backbone_only"
        and str(row.get("model_variant", "") or "").strip().lower()
        == "single_scale_reference"
    ]
    selected_rows = preferred_rows or [
        row for row in variant_metric_rows if isinstance(row, dict)
    ]
    rows: list[dict[str, Any]] = []
    for row in selected_rows[:4]:
        cohort = str(
            row.get("table_label", "")
            or row.get("label", "")
            or row.get("subset", "")
            or ""
        ).strip()
        baseline_value = float(row.get("baseline_value", 0.0) or 0.0)
        model_value = float(row.get("model_value", 0.0) or 0.0)
        delta_value = float(row.get("delta", 0.0) or 0.0)
        rows.append(
            {
                "cohort": cohort,
                "baseline": f"{baseline_value:.4f}",
                "model": f"{model_value:.4f}",
                "delta": _format_signed_delta(delta_value),
                "metric_name": str(row.get("metric_name", "") or "").strip(),
                "evidence_id": str(row.get("evidence_id", "") or "").strip(),
            }
        )
    return rows


def _build_method_pipeline_rows(
    *,
    shared_context: dict[str, Any],
    artifact_paths: dict[str, str],
) -> list[dict[str, Any]]:
    appendix_adapter = _paper_adapter_section(shared_context, "appendix")
    final_result_summary = (
        shared_context.get("final_result_summary", {})
        if isinstance(shared_context.get("final_result_summary", {}), dict)
        else {}
    )
    dataset_name = str(
        final_result_summary.get("dataset_name", "")
        or shared_context.get("domain", "")
        or "exported dataset"
    ).strip()
    configured_steps = (
        appendix_adapter.get("method_pipeline_steps", [])
        if isinstance(appendix_adapter.get("method_pipeline_steps", []), list)
        else []
    ) or [
        {
            "step": "1. Dataset partition",
            "description": (
                "Build the evaluation slice from the exported real-data package and "
                "keep the declared evaluation partitions explicit."
            ),
            "evidence": "dataset_manifest_json",
        },
        {
            "step": "2. Reference context",
            "description": (
                "Construct the frozen reference/context pool from the exported "
                "upstream slice before the controlled intervention is applied."
            ),
            "evidence": "experiment_materials_handoff.ablation_summary.controlled_fairness_check",
        },
        {
            "step": "3. Context retrieval",
            "description": (
                "Retrieve supporting context or prototypes under the configured "
                "candidate-pool and scoring controls."
            ),
            "evidence": "stage4_exploration_summary.multi_dataset_validation",
        },
        {
            "step": "4. Controlled intervention",
            "description": (
                "Inject the targeted modeling change and compare controlled variants "
                "under matched evaluation conditions."
            ),
            "evidence": "stage5_component_ablation.ablation_table",
        },
        {
            "step": "5. Task evaluation",
            "description": (
                "Evaluate the exported main metric and ablation effects on "
                "{dataset_name} with cohort-level reporting when available."
            ),
            "evidence": "paired_metric_rows + ablation_rows",
        },
    ]
    rows: list[dict[str, Any]] = []
    for item in configured_steps:
        if not isinstance(item, dict):
            continue
        rows.append(
            {
                "step": str(item.get("step", "") or "").strip(),
                "description": _format_adapter_text(
                    item.get("description", ""),
                    dataset_name=dataset_name or "the exported evaluation slice",
                ),
                "evidence": str(item.get("evidence", "") or "").strip(),
                "source_artifact": str(
                    artifact_paths.get("run_manifest_json", "")
                    or artifact_paths.get("dataset_manifest_json", "")
                    or ""
                ).strip(),
            }
        )
    return rows


def _build_leakage_control_rows(
    *,
    shared_context: dict[str, Any],
    artifact_paths: dict[str, str],
) -> list[dict[str, Any]]:
    appendix_adapter = _paper_adapter_section(shared_context, "appendix")
    stage4_summary = (
        shared_context.get("stage4_exploration_summary", {})
        if isinstance(shared_context.get("stage4_exploration_summary", {}), dict)
        else {}
    )
    ablation_summary = (
        shared_context.get("ablation_summary", {})
        if isinstance(shared_context.get("ablation_summary", {}), dict)
        else {}
    )
    fairness = (
        ablation_summary.get("controlled_fairness_check", {})
        if isinstance(ablation_summary.get("controlled_fairness_check", {}), dict)
        else {}
    )
    cohort_rows = (
        stage4_summary.get("multi_dataset_validation", [])
        if isinstance(stage4_summary.get("multi_dataset_validation", []), list)
        else []
    )
    cohort_parts: list[str] = []
    seen_cohorts: set[str] = set()
    for row in cohort_rows:
        if not isinstance(row, dict):
            continue
        cohort_key = str(row.get("cohort", "") or "").strip()
        if not cohort_key or cohort_key in seen_cohorts:
            continue
        seen_cohorts.add(cohort_key)
        label = str(row.get("label", "") or cohort_key).strip()
        target_count = int(row.get("target_count", 0)) if _is_number(row.get("target_count")) else 0
        cohort_parts.append(f"{label} n={target_count}")
    configured_rows = (
        appendix_adapter.get("leakage_control_steps", [])
        if isinstance(appendix_adapter.get("leakage_control_steps", []), list)
        else []
    ) or [
        {
            "step": "Partition control",
            "description": (
                "Keep reference/context sources separated from the evaluation "
                "partitions described in the exported package."
            ),
            "evidence": "dataset manifest + stage4 exploration summary",
        },
        {
            "step": "Cohort accounting",
            "description": (
                "Track declared evaluation cohorts explicitly instead of collapsing "
                "them into one aggregate summary."
            ),
            "evidence": "; ".join(cohort_parts) or "multi_dataset_validation",
        },
        {
            "step": "Fair ablations",
            "description": (
                "Keep shared training and evaluation conditions fixed so only the "
                "targeted ablation changes."
            ),
            "evidence": "same_seed=%s, same_reference_context=%s, same_training_checkpoint=%s"
            % (
                str(fairness.get("same_seed", "")),
                str(fairness.get("same_memory_bank", "")),
                str(fairness.get("same_training_checkpoint", "")),
            ),
        },
        {
            "step": "Protocol anchor",
            "description": (
                "Retain the established reference path as an explicit controlled "
                "comparison rather than silently replacing it."
            ),
            "evidence": str(stage4_summary.get("report_insight", "") or "stage4 exploration report").strip(),
        },
    ]
    rows = []
    fallback_evidence = [
        "dataset manifest + stage4 exploration summary",
        "; ".join(cohort_parts) or "multi_dataset_validation",
        "same_seed=%s, same_reference_context=%s, same_training_checkpoint=%s"
        % (
            str(fairness.get("same_seed", "")),
            str(fairness.get("same_memory_bank", "")),
            str(fairness.get("same_training_checkpoint", "")),
        ),
        str(stage4_summary.get("report_insight", "") or "stage4 exploration report").strip(),
    ]
    for index, item in enumerate(configured_rows):
        if not isinstance(item, dict):
            continue
        rows.append(
            {
                "step": str(item.get("step", "") or "").strip(),
                "description": str(item.get("description", "") or "").strip(),
                "evidence": str(item.get("evidence", "") or "").strip()
                or fallback_evidence[index]
                if index < len(fallback_evidence)
                else "",
            }
        )
    for row in rows:
        row["source_artifact"] = str(
            artifact_paths.get("run_manifest_json", "")
            or artifact_paths.get("dataset_manifest_json", "")
            or ""
        ).strip()
    return rows


def _humanize_repro_cohort_label(value: Any) -> str:
    text = str(value or "").strip().replace("_", " ")
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\bcasp\s*14\b", "CASP14", text, flags=re.IGNORECASE)
    return text


def _appendix_repro_cohort_label_from_metric_row(row: dict[str, Any]) -> str:
    for key in ("cohort", "dataset_name", "dataset", "subset"):
        label = _humanize_repro_cohort_label(row.get(key, ""))
        if label:
            return label

    fallback = str(
        row.get("table_label", "")
        or row.get("full_label", "")
        or row.get("label", "")
        or ""
    ).strip()
    fallback = re.sub(r"\([^)]*\)", " ", fallback)
    fallback = re.sub(r"[:|].*$", " ", fallback)
    fallback = re.sub(
        r"\b(pair[- ]?bias|local memory|branch|multiscale|multi|window bank)\b",
        " ",
        fallback,
        flags=re.IGNORECASE,
    )
    return _humanize_repro_cohort_label(fallback)


def _appendix_repro_cohort_sort_key(entry: tuple[str, int]) -> tuple[int, str, int]:
    label, count = entry
    lowered = label.lower()
    if "primary" in lowered and "combined" not in lowered:
        rank = 0
    elif "casp14" in lowered and "combined" not in lowered:
        rank = 1
    elif "combined" in lowered:
        rank = 2
    else:
        rank = 50
    return (rank, lowered, count)


def _deduped_appendix_cohort_target_summary(
    variant_metric_rows: list[dict[str, Any]],
) -> str:
    entries: list[tuple[str, int]] = []
    seen: set[tuple[str, int]] = set()
    for row in variant_metric_rows:
        if not isinstance(row, dict) or not _is_number(row.get("target_count")):
            continue
        target_count = int(float(row.get("target_count", 0) or 0))
        if target_count <= 0:
            continue
        label = _appendix_repro_cohort_label_from_metric_row(row)
        if not label:
            continue
        normalized_key = re.sub(r"[^a-z0-9]+", "", label.lower())
        key = (normalized_key, target_count)
        if key in seen:
            continue
        seen.add(key)
        entries.append((label, target_count))

    if not entries:
        return "cohort counts not exported"

    rendered_entries = [
        f"{label} n={target_count}"
        for label, target_count in sorted(entries, key=_appendix_repro_cohort_sort_key)
    ]
    noun = "count is" if len(rendered_entries) == 1 else "counts are"
    return (
        f"Appendix A.2 gives variant-specific bullets; unique target {noun} "
        + "; ".join(rendered_entries)
        + "."
    )


def _build_appendix_repro_rows(
    *,
    shared_context: dict[str, Any],
    artifact_paths: dict[str, str],
    parameter_rows: list[dict[str, Any]],
    variant_metric_rows: list[dict[str, Any]],
    ablation_effect_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    appendix_adapter = _paper_adapter_section(shared_context, "appendix")
    repro_fields = (
        appendix_adapter.get("reproducibility_fields", {})
        if isinstance(appendix_adapter.get("reproducibility_fields", {}), dict)
        else {}
    )
    dataset_manifest_path = _workspace_to_host_path(
        artifact_paths.get("dataset_manifest_json", "")
    )
    dataset_manifest = _read_json(dataset_manifest_path) if dataset_manifest_path.exists() else {}
    memory_files = (
        dataset_manifest.get("memory_files", [])
        if isinstance(dataset_manifest.get("memory_files", []), list)
        else []
    )
    evaluation_files = (
        dataset_manifest.get("evaluation_files", [])
        if isinstance(dataset_manifest.get("evaluation_files", []), list)
        else []
    )
    selected_paths = (
        dataset_manifest.get("selected_paths", [])
        if isinstance(dataset_manifest.get("selected_paths", []), list)
        else []
    )
    stage4_summary = (
        shared_context.get("stage4_exploration_summary", {})
        if isinstance(shared_context.get("stage4_exploration_summary", {}), dict)
        else {}
    )
    ablation_summary = (
        shared_context.get("ablation_summary", {})
        if isinstance(shared_context.get("ablation_summary", {}), dict)
        else {}
    )
    fairness = (
        ablation_summary.get("controlled_fairness_check", {})
        if isinstance(ablation_summary.get("controlled_fairness_check", {}), dict)
        else {}
    )
    seed_scope = _infer_seed_scope(parameter_rows)
    if seed_scope == "unknown" and fairness.get("same_seed") is True:
        seed_scope = "single_seed"
    cohort_summary = _deduped_appendix_cohort_target_summary(variant_metric_rows)
    ablation_components = ", ".join(
        str(row.get("label", "") or "").strip()
        for row in ablation_effect_rows
        if isinstance(row, dict) and str(row.get("label", "") or "").strip()
    )
    artifact_index_value = ", ".join(
        key
        for key in ("dataset_manifest_json", "run_manifest_json", "report_md", "metrics_json")
        if str(artifact_paths.get(key, "") or "").strip()
    )
    control_rule_field = str(
        repro_fields.get("control_rule_field", "") or "control_rule"
    ).strip()
    control_rule_value = str(
        repro_fields.get("control_rule_value", "")
        or "We keep the declared evaluation partitions and control rules explicit throughout the validation path."
    ).strip()
    control_rule_evidence = str(
        repro_fields.get("control_rule_evidence", "")
        or "stage exploration summary + controlled_fairness_check"
    ).strip()
    reference_pool_field = str(
        repro_fields.get("reference_pool_field", "") or "reference_pool"
    ).strip()
    reference_pool_value = _format_adapter_text(
        repro_fields.get("reference_pool_template", "reference/context items={reference_count}"),
        reference_count=len(memory_files),
    )
    reference_pool_evidence = str(
        repro_fields.get("reference_pool_evidence", "")
        or "dataset_manifest_json.memory_files"
    ).strip()
    training_config_value = _format_adapter_text(
        repro_fields.get(
            "training_protocol_template",
            "seed_scope={seed_scope}; same_seed={same_seed}; protocol=controlled ablation",
        ),
        seed_scope=seed_scope,
        same_seed=str(fairness.get("same_seed", "unknown")),
    )
    return [
        {
            "field": "dataset_split",
            "value": f"memory={len(memory_files)}; evaluation={len(evaluation_files)}; selected={len(selected_paths)}",
            "evidence": "dataset_manifest_json",
        },
        {
            "field": "cohort_target_count",
            "value": cohort_summary,
            "evidence": "stage4_exploration_summary.multi_dataset_validation",
        },
        {
            "field": control_rule_field,
            "value": control_rule_value,
            "evidence": control_rule_evidence,
        },
        {
            "field": reference_pool_field,
            "value": reference_pool_value,
            "evidence": reference_pool_evidence,
        },
        {
            "field": "training_config",
            "value": training_config_value,
            "evidence": "parameter_rows + controlled_fairness_check",
        },
        {
            "field": "ablation_table",
            "value": ablation_components or "ablation components not exported",
            "evidence": "ablation_rows",
        },
        {
            "field": "compute",
            "value": REVIEWER_FACING_COMPUTE_DISCLOSURE,
            "evidence": APPENDIX_DISCLOSURE_EVIDENCE,
        },
        {
            "field": "licenses",
            "value": REVIEWER_FACING_LICENSE_DISCLOSURE,
            "evidence": APPENDIX_DISCLOSURE_EVIDENCE,
        },
    ]


def _preferred_stage_summary_metric_name(
    key_metrics: dict[str, Any],
) -> str:
    payload = key_metrics if isinstance(key_metrics, dict) else {}
    preferred_keys = (
        "training_best_local_distance_loss",
        "best_training_best_local_distance_loss",
        "best_local_distance_loss",
        "local_distance_loss",
        "train_loss",
        "training_loss",
        "val_loss",
        "loss",
    )
    for key in preferred_keys:
        if _is_number(payload.get(key)):
            return key
    return ""


def _final_metric_component_key(metric_name: str) -> str:
    lowered = str(metric_name or "").strip().lower()
    if lowered.startswith("local_memory_branch_"):
        return "local_memory_pair_bias_branch"
    if lowered.startswith("multiscale_"):
        return "multiscale_window_bank"
    return ""


def _final_metric_cohort_key(metric_name: str) -> str:
    lowered = str(metric_name or "").strip().lower()
    if "_combined_" in lowered:
        return "combined"
    if "_primary_" in lowered:
        return "primary"
    if "_casp14_" in lowered:
        return "casp14"
    return ""


def _final_metric_value_fields(
    metric_name: str,
    ablation_row: dict[str, Any],
) -> tuple[str, str, str]:
    lowered = str(metric_name or "").strip().lower()
    if "ca_rmsd" in lowered:
        return ("baseline_ca_rmsd_mean", "variant_ca_rmsd_mean", "ca_rmsd_mean")
    return (
        "baseline_metric_value",
        "variant_metric_value",
        str(ablation_row.get("metric_name", "") or "tm_score_mean").strip()
        or "tm_score_mean",
    )


def _final_metric_matches_ablation_row(
    ablation_row: dict[str, Any],
    *,
    component_key: str,
    cohort_key: str,
) -> bool:
    if not isinstance(ablation_row, dict):
        return False
    row_component = _normalize_ablation_component_key(
        ablation_row.get("component")
        or ablation_row.get("ablation_name")
        or ablation_row.get("variant")
        or ""
    )
    if row_component != component_key:
        return False
    cohort_text = " ".join(
        str(ablation_row.get(key, "") or "").strip().lower()
        for key in ("dataset_name", "panel_id", "dataset_id", "cohort", "comparison")
    )
    if cohort_key == "combined":
        return "combined" in cohort_text
    if cohort_key == "primary":
        return "primary" in cohort_text
    if cohort_key == "casp14":
        return "casp14" in cohort_text
    return False


def _final_metric_row_label(
    ablation_row: dict[str, Any],
    *,
    cohort_key: str,
) -> str:
    component_label = _humanize_compact_key(
        ablation_row.get("component") or ablation_row.get("ablation_name") or ""
    )
    dataset_label = str(
        ablation_row.get("dataset_name", "")
        or ablation_row.get("cohort", "")
        or cohort_key
        or ""
    ).strip()
    if dataset_label:
        dataset_label = dataset_label.replace("_", " ")
    if component_label and dataset_label:
        return f"{dataset_label}: {component_label}"
    return component_label or dataset_label or "comparison"


def _primary_variant_label_key(value: Any) -> str:
    return (
        str(value or "")
        .strip()
        .lower()
        .replace(" ", "_")
        .replace("-", "_")
    )


def _primary_variant_cohort_labels(row: dict[str, Any]) -> tuple[str, str]:
    subset_key = _primary_variant_label_key(
        row.get("subset", "") or row.get("cohort", "") or row.get("label", "")
    )
    if "casp14" in subset_key and "mini" in subset_key:
        return ("CASP14 mini", "CASP14 mini")
    if "combined" in subset_key:
        return ("Combined", "Combined")
    if "primary" in subset_key:
        return ("Primary", "Primary")
    fallback = str(
        row.get("subset", "") or row.get("cohort", "") or row.get("label", "") or ""
    ).strip()
    fallback = fallback.replace("_", " ")
    return (fallback or "Comparison", fallback or "Comparison")


def _primary_variant_display_labels(row: dict[str, Any]) -> tuple[str, str]:
    component_key = _primary_variant_label_key(
        row.get("component", "") or row.get("model_variant", "") or row.get("label", "")
    )
    if "multiscale" in component_key:
        return ("Multi", "multi")
    if any(
        marker in component_key
        for marker in (
            "local_memory",
            "pair_bias",
            "single_scale_reference",
        )
    ):
        return ("Pair-bias", "pair-bias")
    fallback = _humanize_compact_key(component_key or "variant")
    return (fallback, fallback.lower())


def _normalize_primary_variant_metric_row_labels(
    rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    normalized_rows: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        normalized = dict(row)
        original_label = str(normalized.get("label", "") or "").strip()
        cohort_short, cohort_table = _primary_variant_cohort_labels(normalized)
        variant_short, variant_table = _primary_variant_display_labels(normalized)
        if cohort_short and variant_short:
            normalized["full_label"] = original_label
            normalized["label"] = f"{cohort_short}\n{variant_short}"
            normalized["table_label"] = f"{cohort_table} ({variant_table})"
        normalized_rows.append(normalized)
    return normalized_rows


def _build_final_metric_comparison_rows(
    *,
    final_result_summary: dict[str, Any],
    ablation_summary: dict[str, Any],
) -> list[dict[str, Any]]:
    metrics_payload = (
        final_result_summary.get("metrics", {})
        if isinstance(final_result_summary.get("metrics", {}), dict)
        else {}
    )
    ablation_table = (
        ablation_summary.get("ablation_table", [])
        if isinstance(ablation_summary.get("ablation_table", []), list)
        else []
    )
    rows: list[dict[str, Any]] = []
    used_keys: set[tuple[str, str, str]] = set()
    for raw_metric_name, metric_value in metrics_payload.items():
        normalized_metric_name = _clean_metric_name(raw_metric_name)
        if not _is_number(metric_value):
            continue
        if "_delta_vs_" not in normalized_metric_name and "_gain_vs_" not in normalized_metric_name:
            continue
        component_key = _final_metric_component_key(normalized_metric_name)
        cohort_key = _final_metric_cohort_key(normalized_metric_name)
        if not component_key or not cohort_key:
            continue
        row_key = (component_key, cohort_key, normalized_metric_name)
        if row_key in used_keys:
            continue
        matched_row = next(
            (
                row
                for row in ablation_table
                if _final_metric_matches_ablation_row(
                    row,
                    component_key=component_key,
                    cohort_key=cohort_key,
                )
            ),
            {},
        )
        if not matched_row:
            continue
        baseline_field, model_field, plotted_metric_name = _final_metric_value_fields(
            normalized_metric_name,
            matched_row,
        )
        if not _is_number(matched_row.get(baseline_field)) or not _is_number(
            matched_row.get(model_field)
        ):
            continue
        baseline_value = float(matched_row.get(baseline_field, 0.0) or 0.0)
        model_value = float(matched_row.get(model_field, 0.0) or 0.0)
        rows.append(
            {
                "label": _final_metric_row_label(matched_row, cohort_key=cohort_key),
                "metric_name": plotted_metric_name,
                "source_metric_name": normalized_metric_name,
                "baseline_metric_name": str(
                    matched_row.get("baseline_variant", "") or "baseline"
                ).strip(),
                "baseline_value": baseline_value,
                "model_value": model_value,
                "delta": float(metric_value),
                "unit": _metric_unit_label(plotted_metric_name or normalized_metric_name),
                "objective_direction": _metric_objective_direction(
                    plotted_metric_name or normalized_metric_name
                ),
                "source": "final_result_summary.metrics+ablation_summary.ablation_table",
                "subset": str(
                    matched_row.get("dataset_name", "")
                    or matched_row.get("panel_id", "")
                    or cohort_key
                    or ""
                ).strip(),
                "component": str(
                    matched_row.get("component", "")
                    or matched_row.get("ablation_name", "")
                    or component_key
                ).strip(),
                "target_count": (
                    int(matched_row.get("target_count", 0))
                    if _is_number(matched_row.get("target_count"))
                    else 0
                ),
                "baseline_variant": str(
                    matched_row.get("baseline_variant", "") or "baseline"
                ).strip(),
                "model_variant": str(
                    matched_row.get("variant", "")
                    or matched_row.get("model_variant", "")
                    or component_key
                ).strip(),
            }
        )
        used_keys.add(row_key)
    return rows


def _comparison_preferred_metric_tokens(
    *,
    shared_context: dict[str, Any],
    rows: list[dict[str, Any]],
) -> list[str]:
    plotting_adapter = _paper_adapter_section(shared_context, "plotting")
    metric_semantics = (
        plotting_adapter.get("metric_semantics", {})
        if isinstance(plotting_adapter.get("metric_semantics", {}), dict)
        else {}
    )
    configured_tokens = [
        str(token or "").strip().lower()
        for token in (
            metric_semantics.get("preferred_metric_tokens", [])
            if isinstance(metric_semantics.get("preferred_metric_tokens", []), list)
            else []
        )
        if str(token or "").strip()
    ]
    if configured_tokens:
        return configured_tokens
    if any(
        "tm" in str(row.get("metric_name", "") or "").strip().lower()
        for row in rows
        if isinstance(row, dict)
    ):
        return ["tm"]
    return []


def _select_consistent_comparison_rows(
    rows: list[dict[str, Any]],
    *,
    preferred_metric_tokens: list[str] | None = None,
) -> list[dict[str, Any]]:
    normalized_rows = [row for row in rows if isinstance(row, dict)]
    if not normalized_rows:
        return []
    grouped_rows: dict[str, list[dict[str, Any]]] = {}
    for row in normalized_rows:
        unit = str(row.get("unit", "") or "").strip() or "value"
        grouped_rows.setdefault(unit, []).append(row)
    if len(grouped_rows) <= 1:
        return normalized_rows

    token_list = [
        str(token or "").strip().lower()
        for token in (preferred_metric_tokens or [])
        if str(token or "").strip()
    ]
    candidate_groups = list(grouped_rows.values())
    if token_list:
        preferred_groups = [
            group
            for group in candidate_groups
            if any(
                any(
                    token in str(item.get("metric_name", "") or "").strip().lower()
                    for token in token_list
                )
                for item in group
            )
        ]
        if preferred_groups:
            candidate_groups = preferred_groups

    return max(
        candidate_groups,
        key=lambda group: (
            len(group),
            sum(
                1
                for item in group
                if any(
                    token in str(item.get("metric_name", "") or "").strip().lower()
                    for token in token_list
                )
            ),
        ),
    )


def _select_primary_variant_metric_rows(
    *,
    rows: list[dict[str, Any]],
    shared_context: dict[str, Any],
    limit: int | None = None,
) -> list[dict[str, Any]]:
    selected_rows = _select_consistent_comparison_rows(
        rows,
        preferred_metric_tokens=_comparison_preferred_metric_tokens(
            shared_context=shared_context,
            rows=rows,
        ),
    )
    if limit is not None:
        return selected_rows[:limit]
    return selected_rows


def _core_comparison_source_metric_names(
    *,
    final_result_summary: dict[str, Any],
    ablation_summary: dict[str, Any],
    shared_context: dict[str, Any],
) -> list[str]:
    comparison_rows = _build_final_metric_comparison_rows(
        final_result_summary=final_result_summary,
        ablation_summary=ablation_summary,
    )
    selected_rows = _select_primary_variant_metric_rows(
        rows=comparison_rows,
        shared_context=shared_context,
    )
    metric_names: list[str] = []
    for row in selected_rows:
        if not isinstance(row, dict):
            continue
        metric_name = str(
            row.get("source_metric_name", "") or row.get("metric_name", "") or ""
        ).strip()
        if metric_name and metric_name not in metric_names:
            metric_names.append(metric_name)
    return metric_names


def _build_primary_comparison_pairs(
    *,
    final_result_summary: dict[str, Any],
    stage4_exploration_summary: dict[str, Any],
    ablation_summary: dict[str, Any],
    shared_context: dict[str, Any],
    metric_pairs: list[dict[str, Any]] | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    final_comparison_rows = _build_final_metric_comparison_rows(
        final_result_summary=final_result_summary,
        ablation_summary=ablation_summary,
    )
    if final_comparison_rows:
        selected_rows = _select_primary_variant_metric_rows(
            rows=final_comparison_rows,
            shared_context=shared_context,
            limit=limit,
        )
        if selected_rows:
            return selected_rows

    fallback_metric_pairs = [
        pair for pair in (metric_pairs or []) if isinstance(pair, dict)
    ]
    if fallback_metric_pairs:
        return fallback_metric_pairs[:limit] if limit is not None else fallback_metric_pairs

    stage4_pairs = _build_stage4_tm_delta_pairs(stage4_exploration_summary)
    return stage4_pairs[:limit] if limit is not None else stage4_pairs


def _stage4_row_variant_aliases(row: dict[str, Any]) -> set[str]:
    aliases = {
        str(row.get("variant", "") or "").strip().lower(),
        str(row.get("exploration_role", "") or "").strip().lower(),
    }
    aliases.discard("")
    return aliases


def _select_stage4_variant_row(
    rows: list[dict[str, Any]],
    *,
    aliases: tuple[str, ...],
    exploration_role: str,
) -> dict[str, Any]:
    normalized_aliases = {
        str(alias or "").strip().lower() for alias in aliases if str(alias or "").strip()
    }
    for row in rows:
        if not isinstance(row, dict):
            continue
        if _stage4_row_variant_aliases(row) & normalized_aliases:
            return row
    for row in rows:
        if not isinstance(row, dict):
            continue
        if str(row.get("exploration_role", "") or "").strip().lower() == exploration_role:
            return row
    return {}


def _stage4_tm_delta_value(row: dict[str, Any]) -> float | None:
    if not isinstance(row, dict):
        return None
    if _is_number(row.get("tm_score_delta_mean")):
        return float(row.get("tm_score_delta_mean", 0.0) or 0.0)
    nested_metrics = row.get("metrics", {}) if isinstance(row.get("metrics", {}), dict) else {}
    if _is_number(nested_metrics.get("tm_score_delta_mean")):
        return float(nested_metrics.get("tm_score_delta_mean", 0.0) or 0.0)
    metric_name = str(row.get("metric_name", "") or "").strip()
    if metric_name == "tm_score_delta_mean" and _is_number(row.get("metric_value")):
        return float(row.get("metric_value", 0.0) or 0.0)
    return None


def _build_stage4_tm_delta_pairs(
    stage4_exploration_summary: dict[str, Any],
) -> list[dict[str, Any]]:
    validation_rows = (
        stage4_exploration_summary.get("multi_dataset_validation", [])
        if isinstance(stage4_exploration_summary.get("multi_dataset_validation", []), list)
        else []
    )
    grouped_rows: dict[str, list[dict[str, Any]]] = {}
    encounter_order: list[str] = []
    for row in validation_rows:
        if not isinstance(row, dict):
            continue
        cohort = str(
            row.get("cohort", "")
            or row.get("label", "")
            or row.get("dataset_name", "")
            or row.get("panel_id", "")
            or row.get("dataset_id", "")
            or ""
        ).strip()
        if not cohort:
            continue
        if cohort not in grouped_rows:
            grouped_rows[cohort] = []
            encounter_order.append(cohort)
        grouped_rows[cohort].append(row)

    preferred_cohort_order = (
        "low_homology_holdout",
        "broad_post_cutoff_panel",
        "moderate_homology_expansion",
        "near_copy_challenge",
    )

    def sort_key(cohort: str) -> tuple[int, int]:
        try:
            preferred_index = preferred_cohort_order.index(cohort)
        except ValueError:
            preferred_index = len(preferred_cohort_order)
        return (preferred_index, encounter_order.index(cohort))

    pairs: list[dict[str, Any]] = []
    for cohort in sorted(encounter_order, key=sort_key):
        group = grouped_rows.get(cohort, [])
        baseline_row = _select_stage4_variant_row(
            group,
            aliases=(
                "stage3_fixed_gate",
                "trained_fixed_gate",
                "single_scale_reference",
                "reference",
            ),
            exploration_role="reference",
        )
        model_row = _select_stage4_variant_row(
            group,
            aliases=(
                "identity_calibrated_gate",
                "adaptive",
                "multiscale_exploration",
                "exploration",
            ),
            exploration_role="exploration",
        )
        if not baseline_row or not model_row:
            continue
        baseline_value = _stage4_tm_delta_value(baseline_row)
        model_value = _stage4_tm_delta_value(model_row)
        if baseline_value is None or model_value is None:
            continue
        label = str(
            model_row.get("label", "")
            or baseline_row.get("label", "")
            or model_row.get("dataset_name", "")
            or baseline_row.get("dataset_name", "")
            or cohort
        ).strip()
        pairs.append(
            {
                "label": label,
                "metric_name": "tm_score_delta_mean",
                "baseline_metric_name": "stage3_fixed_gate_tm_score_delta_mean",
                "baseline_value": baseline_value,
                "model_value": model_value,
                "delta": model_value - baseline_value,
                "unit": _metric_unit_label("tm_score_delta_mean"),
                "objective_direction": _metric_objective_direction("tm_score_delta_mean"),
                "source": "stage4_exploration_summary.multi_dataset_validation",
                "subset": cohort,
                "target_count": (
                    int(model_row.get("target_count", 0))
                    if _is_number(model_row.get("target_count"))
                    else (
                        int(baseline_row.get("target_count", 0))
                        if _is_number(baseline_row.get("target_count"))
                        else 0
                    )
                ),
                "baseline_variant": str(
                    baseline_row.get("variant", "")
                    or baseline_row.get("exploration_role", "")
                    or "stage3_fixed_gate"
                ).strip(),
                "model_variant": str(
                    model_row.get("variant", "")
                    or model_row.get("exploration_role", "")
                    or "identity_calibrated_gate"
                ).strip(),
            }
        )
    return pairs


def _evidence_rows_by_prefix(
    evidence_ledger: dict[str, Any],
    prefix: str,
) -> list[dict[str, Any]]:
    rows = (
        evidence_ledger.get("evidence_rows", [])
        if isinstance(evidence_ledger.get("evidence_rows", []), list)
        else []
    )
    return [
        row
        for row in rows
        if isinstance(row, dict)
        and str(row.get("evidence_id", "") or "").strip().startswith(prefix)
    ]


def _annotate_variant_metric_rows_with_evidence_ids(
    rows: list[dict[str, Any]],
    evidence_ledger: dict[str, Any],
) -> list[dict[str, Any]]:
    paired_evidence_rows = _evidence_rows_by_prefix(evidence_ledger, "paired_metric_")
    available_ids_by_metric: dict[str, list[str]] = {}
    available_ids_by_source_metric: dict[str, list[str]] = {}
    for row in paired_evidence_rows:
        metric_name = str(row.get("metric_name", "") or "").strip()
        source_metric_name = str(
            row.get("source_metric_name", "") or metric_name
        ).strip()
        evidence_id = str(row.get("evidence_id", "") or "").strip()
        if metric_name and evidence_id:
            available_ids_by_metric.setdefault(metric_name, []).append(evidence_id)
        if source_metric_name and evidence_id:
            available_ids_by_source_metric.setdefault(
                source_metric_name, []
            ).append(evidence_id)

    final_metric_rows = _evidence_rows_by_prefix(evidence_ledger, "final_metric_")
    final_ids_by_metric: dict[str, list[str]] = {}
    for row in final_metric_rows:
        metric_name = str(row.get("metric_name", "") or "").strip()
        evidence_id = str(row.get("evidence_id", "") or "").strip()
        if metric_name and evidence_id:
            final_ids_by_metric.setdefault(metric_name, []).append(evidence_id)

    used_ids: set[str] = set()
    annotated_rows: list[dict[str, Any]] = []
    for row in rows:
        normalized = dict(row) if isinstance(row, dict) else {}
        metric_name = str(normalized.get("metric_name", "") or "").strip()
        source_metric_name = str(
            normalized.get("source_metric_name", "") or metric_name
        ).strip()
        evidence_id = ""
        for candidate_id in available_ids_by_source_metric.get(source_metric_name, []):
            if candidate_id in used_ids:
                continue
            evidence_id = candidate_id
            used_ids.add(candidate_id)
            break
        for candidate_id in available_ids_by_metric.get(metric_name, []):
            if evidence_id:
                break
            if candidate_id in used_ids:
                continue
            evidence_id = candidate_id
            used_ids.add(candidate_id)
            break
        if not evidence_id:
            for candidate_id in final_ids_by_metric.get(source_metric_name, []):
                if candidate_id in used_ids:
                    continue
                evidence_id = candidate_id
                used_ids.add(candidate_id)
                break
        if evidence_id:
            normalized["evidence_id"] = evidence_id
        annotated_rows.append(normalized)
    return annotated_rows


def _normalize_text_key(value: Any) -> str:
    return str(value or "").strip().lower().replace(" ", "_")


def _annotate_ablation_effect_rows_with_evidence_ids(
    rows: list[dict[str, Any]],
    evidence_ledger: dict[str, Any],
) -> list[dict[str, Any]]:
    evidence_rows = _evidence_rows_by_prefix(evidence_ledger, "ablation_metric_")
    available_ids_by_semantic_key: dict[str, list[str]] = {}
    for row in evidence_rows:
        semantic_key = _ablation_semantic_key(
            row,
            metric_name=str(row.get("metric_name", "") or "").strip(),
        )
        evidence_id = str(row.get("evidence_id", "") or "").strip()
        if semantic_key and evidence_id:
            available_ids_by_semantic_key.setdefault(semantic_key, []).append(evidence_id)

    used_ids: set[str] = set()
    annotated_rows: list[dict[str, Any]] = []
    for row in rows:
        normalized = dict(row) if isinstance(row, dict) else {}
        semantic_key = _ablation_semantic_key(
            normalized,
            metric_name=str(normalized.get("metric_name", "") or "").strip(),
        )
        evidence_id = ""
        for candidate_id in available_ids_by_semantic_key.get(semantic_key, []):
            if candidate_id in used_ids:
                continue
            evidence_id = candidate_id
            used_ids.add(candidate_id)
            break
        if evidence_id:
            normalized["evidence_id"] = evidence_id
        annotated_rows.append(normalized)
    return annotated_rows


def _annotate_training_curve_rows_with_evidence_ids(
    rows: list[dict[str, Any]],
    evidence_ledger: dict[str, Any],
) -> list[dict[str, Any]]:
    evidence_rows = _evidence_rows_by_prefix(evidence_ledger, "stage_metric_")
    available_ids_by_stage: dict[str, list[str]] = {}
    for row in evidence_rows:
        variant = _normalize_text_key(row.get("variant", ""))
        evidence_id = str(row.get("evidence_id", "") or "").strip()
        if variant and evidence_id:
            available_ids_by_stage.setdefault(variant, []).append(evidence_id)

    used_ids: set[str] = set()
    annotated_rows: list[dict[str, Any]] = []
    for row in rows:
        normalized = dict(row) if isinstance(row, dict) else {}
        stage_name = _normalize_text_key(normalized.get("stage_name", ""))
        evidence_id = ""
        for candidate_id in available_ids_by_stage.get(stage_name, []):
            if candidate_id in used_ids:
                continue
            evidence_id = candidate_id
            used_ids.add(candidate_id)
            break
        if evidence_id:
            normalized["evidence_id"] = evidence_id
        annotated_rows.append(normalized)
    return annotated_rows


def _build_paper_figure_data_payload(
    *,
    research_packet: dict[str, Any] | None,
    shared_context: dict[str, Any],
    closure_context: dict[str, Any],
    materials_context: dict[str, Any],
    artifact_paths: dict[str, str],
    artifact_plan: dict[str, Any],
    evidence_ledger: dict[str, Any],
) -> dict[str, Any]:
    shared = shared_context if isinstance(shared_context, dict) else {}
    closure = closure_context if isinstance(closure_context, dict) else {}
    materials = materials_context if isinstance(materials_context, dict) else {}
    final_result_summary = _merge_preferred_mappings(
        _research_packet_final_result_summary(research_packet),
        closure.get("final_result_summary", {}),
        materials.get("final_result_summary", {}),
        shared.get("final_result_summary", {}),
    )
    stage4_exploration_summary = _merge_preferred_mappings(
        closure.get("stage4_exploration_summary", {}),
        materials.get("stage4_exploration_summary", {}),
        shared.get("stage4_exploration_summary", {}),
    )
    ablation_summary = _merge_preferred_mappings(
        closure.get("ablation_summary", {}),
        materials.get("ablation_summary", {}),
        shared.get("ablation_summary", {}),
    )
    stage_metrics_summary = _merge_preferred_mappings(
        closure.get("stage_metrics_summary", {}),
        materials.get("stage_metrics_summary", {}),
        shared.get("stage_metrics_summary", {}),
    )
    ablation_rows = (
        shared.get("ablation_rows", [])
        if isinstance(shared.get("ablation_rows", []), list)
        else []
    )
    variant_metric_rows = _build_variant_metric_rows(
        final_result_summary=final_result_summary,
        stage4_exploration_summary=stage4_exploration_summary,
        ablation_summary=ablation_summary,
    )
    ablation_effect_rows = _build_ablation_effect_rows(
        ablation_rows=ablation_rows,
        ablation_summary=ablation_summary,
    )
    training_curve_rows = _build_training_curve_rows(
        stage_metrics_summary=stage_metrics_summary,
        final_result_summary=final_result_summary,
    )
    variant_metric_rows = _annotate_variant_metric_rows_with_evidence_ids(
        variant_metric_rows,
        evidence_ledger,
    )
    variant_metric_rows = _normalize_primary_variant_metric_row_labels(
        variant_metric_rows,
    )
    ablation_effect_rows = _annotate_ablation_effect_rows_with_evidence_ids(
        ablation_effect_rows,
        evidence_ledger,
    )
    training_curve_rows = _annotate_training_curve_rows_with_evidence_ids(
        training_curve_rows,
        evidence_ledger,
    )
    selected_primary_variant_rows = _select_primary_variant_metric_rows(
        rows=variant_metric_rows,
        shared_context=shared,
        limit=4,
    )
    paired_primary_variant_rows = [
        row
        for row in selected_primary_variant_rows
        if str(row.get("evidence_id", "") or "").startswith("paired_metric_")
    ]
    result_table_rows = _build_result_table_rows(
        paired_primary_variant_rows or selected_primary_variant_rows
    )
    method_pipeline_rows = _build_method_pipeline_rows(
        shared_context=shared,
        artifact_paths=artifact_paths,
    )
    leakage_control_rows = _build_leakage_control_rows(
        shared_context=shared,
        artifact_paths=artifact_paths,
    )
    appendix_repro_rows = _build_appendix_repro_rows(
        shared_context=shared,
        artifact_paths=artifact_paths,
        parameter_rows=(
            shared.get("parameter_rows", [])
            if isinstance(shared.get("parameter_rows", []), list)
            else []
        ),
        variant_metric_rows=variant_metric_rows,
        ablation_effect_rows=ablation_effect_rows,
    )
    plotting_adapter = _paper_adapter_section(shared, "plotting")
    return {
        "schema_version": "scientific_plotting_figure_bundle_v1",
        "paper_title": str(shared.get("paper_title", "") or "").strip(),
        "domain": str(shared.get("domain", "") or "").strip(),
        "domain_context": (
            shared.get("domain_context", {})
            if isinstance(shared.get("domain_context", {}), dict)
            else {}
        ),
        "main_figure_specs": _build_figure_specs_from_artifact_plan(
            artifact_plan,
            artifact_type=("main_figure", "main_result_table"),
        ),
        "appendix_figure_specs": _build_figure_specs_from_artifact_plan(
            artifact_plan,
            artifact_type=(
                "appendix_figure",
                "method_pipeline_figure",
                "leakage_control_figure",
                "appendix_repro_table",
            ),
        ),
        "variant_metric_rows": variant_metric_rows,
        "ablation_effect_rows": ablation_effect_rows,
        "result_table_rows": result_table_rows,
        "method_pipeline_rows": method_pipeline_rows,
        "leakage_control_rows": leakage_control_rows,
        "appendix_repro_rows": appendix_repro_rows,
        "training_curve_rows": training_curve_rows,
        "artifact_inventory_present": bool(
            _research_packet_artifact_index(research_packet)
            or (isinstance(artifact_paths, dict) and artifact_paths)
        ),
        "artifact_plan_schema_version": str(
            artifact_plan.get("schema_version", "") or ""
        ).strip(),
        "artifact_plan_sha256": _sha256_text(
            json.dumps(artifact_plan or {}, ensure_ascii=False, sort_keys=True)
        ),
        "source_manifest_sha256": "",
    }


def _load_figure_manifest(project_dir: Path) -> dict[str, Any]:
    manifest_path = project_dir / "figure_manifest.json"
    payload = _read_json(manifest_path)
    if not payload:
        return {}
    return {
        "schema_version": str(payload.get("schema_version", "") or "").strip(),
        "artifact_plan_sha256": str(
            payload.get("artifact_plan_sha256", "") or ""
        ).strip(),
        "paper_figure_data_sha256": str(
            payload.get("paper_figure_data_sha256", "") or ""
        ).strip(),
        "source_manifest_sha256": str(
            payload.get("source_manifest_sha256", "") or ""
        ).strip(),
        "main_figure_names": [
            str(item or "").strip()
            for item in (
                payload.get("main_figure_names", [])
                if isinstance(payload.get("main_figure_names", []), list)
                else []
            )
            if str(item or "").strip()
        ],
        "appendix_figure_names": [
            str(item or "").strip()
            for item in (
                payload.get("appendix_figure_names", [])
                if isinstance(payload.get("appendix_figure_names", []), list)
                else []
            )
            if str(item or "").strip()
        ],
        "blocked_figures": (
            payload.get("blocked_figures", [])
            if isinstance(payload.get("blocked_figures", []), list)
            else []
        ),
        "render_log": (
            payload.get("render_log", [])
            if isinstance(payload.get("render_log", []), list)
            else []
        ),
    }


def _load_figure_review(project_dir: Path) -> dict[str, Any]:
    review_path = project_dir / "figure_review.json"
    payload = _read_json(review_path)
    if not payload:
        return {}
    return {
        "schema_version": str(payload.get("schema_version", "") or "").strip(),
        "artifact_plan_sha256": str(
            payload.get("artifact_plan_sha256", "") or ""
        ).strip(),
        "paper_figure_data_sha256": str(
            payload.get("paper_figure_data_sha256", "") or ""
        ).strip(),
        "source_manifest_sha256": str(
            payload.get("source_manifest_sha256", "") or ""
        ).strip(),
        "figure_reviews": (
            payload.get("figure_reviews", [])
            if isinstance(payload.get("figure_reviews", []), list)
            else []
        ),
    }


def _approved_figure_names_from_review(
    figure_review: dict[str, Any],
    *,
    review_status: str,
) -> list[str]:
    rows = (
        figure_review.get("figure_reviews", [])
        if isinstance(figure_review.get("figure_reviews", []), list)
        else []
    )
    names: list[str] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        if not _figure_review_status_matches(row, review_status):
            continue
        filename = str(row.get("filename", "") or "").strip()
        if filename and filename not in names:
            names.append(filename)
    return names


def _figure_review_status_matches(
    row: dict[str, Any],
    expected_status: str,
) -> bool:
    status = str(row.get("review_status", "") or "").strip()
    review_mode = str(row.get("review_mode", "") or "").strip().lower()
    aliases = {str(expected_status or "").strip()}
    if expected_status == "approved_main":
        aliases.add("approved_main_heuristic")
        if status == "approved_main" and review_mode == "heuristic":
            return True
    elif expected_status == "approved_appendix":
        aliases.add("approved_appendix_heuristic")
        if status == "approved_appendix" and review_mode == "heuristic":
            return True
    return status in aliases


def _auto_plot_script_text() -> str:
    return """from pathlib import Path

from core.scientific_plotting.package_entry import render_default_package_figures


if __name__ == "__main__":
    render_default_package_figures(Path(__file__).resolve().parent)
"""


def _run_local_plot_aggregator(project_dir: Path) -> tuple[bool, str]:
    script_path = (project_dir / "auto_plot_aggregator.py").resolve()
    command = [Config.USER_PYTHON_PATH or sys.executable, str(script_path)]
    env = os.environ.copy()
    existing_pythonpath = str(env.get("PYTHONPATH", "") or "").strip()
    pythonpath_parts = [str(REPO_ROOT)]
    if existing_pythonpath:
        pythonpath_parts.append(existing_pythonpath)
    env["PYTHONPATH"] = os.pathsep.join(pythonpath_parts)
    try:
        result = subprocess.run(
            command,
            cwd=str(project_dir.resolve()),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=PaperConfig.MULTIMODAL_LOCAL_PLOT_TIMEOUT_SECONDS,
            env=env,
        )
    except Exception as exc:
        return False, str(exc)
    output = "\n".join(
        text for text in [result.stdout.strip(), result.stderr.strip()] if text
    ).strip()
    return result.returncode == 0, output


def prepare_multimodal_project(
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
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_name = _safe_name(
        PaperConfig.MULTIMODAL_PACKAGE_NAME,
        fallback=_safe_name(experiment_id, fallback=f"paper_{timestamp}"),
    )
    root = Path(output_root) if output_root else Path(PaperConfig.MULTIMODAL_OUTPUT_ROOT or DEFAULT_OUTPUT_ROOT)
    if not root.is_absolute():
        root = REPO_ROOT / root
    project_dir = _ensure_dir(root / run_name)
    logs_dir = _ensure_dir(project_dir / "logs" / "0-run")
    artifacts_dir = _ensure_dir(project_dir / "artifacts")
    normalized_domain_metadata = _normalize_domain_metadata(
        domain=domain,
        domain_metadata=domain_metadata,
    )

    raw_materials_handoff = _extract_raw_materials_handoff(
        experiment_results if isinstance(experiment_results, dict) else {}
    )
    raw_final_closure = _extract_raw_final_closure(
        experiment_results if isinstance(experiment_results, dict) else {}
    )
    materials_handoff = _extract_materials_handoff(
        experiment_results if isinstance(experiment_results, dict) else {}
    )
    numeric_metrics, metric_sources = _collect_numeric_metrics(
        experiment_results if isinstance(experiment_results, dict) else {}
    )
    final_closure = _extract_final_closure(
        experiment_results if isinstance(experiment_results, dict) else {}
    )
    closure_context = _build_closure_context(final_closure)
    materials_context = _build_materials_context(materials_handoff)
    metric_pairs = _build_metric_pairs(numeric_metrics)
    key_findings = _render_key_findings(
        experiment_results if isinstance(experiment_results, dict) else {},
        closure_context=closure_context,
    )
    reference_candidates = _collect_reference_candidates(
        experiment_results if isinstance(experiment_results, dict) else {},
        domain_metadata=normalized_domain_metadata,
    )
    artifact_paths = _build_artifact_paths(
        experiment_results if isinstance(experiment_results, dict) else {},
        final_closure=final_closure,
        materials_handoff=materials_handoff,
    )
    paper_hypothesis = _resolve_paper_facing_hypothesis(
        hypothesis=hypothesis,
        final_closure=final_closure,
        materials_handoff=materials_handoff,
    )
    stage_summary_rows = _resolve_stage_summary_rows(
        closure_context=closure_context,
        materials_context=materials_context,
    )
    parameter_rows = _resolve_parameter_rows(
        closure_context=closure_context,
        materials_context=materials_context,
    )
    ablation_rows = _resolve_ablation_rows(
        closure_context=closure_context,
        materials_context=materials_context,
    )
    source_paper_path = (
        Path(str(paper_markdown_path or "")).expanduser().resolve()
        if str(paper_markdown_path or "").strip()
        else None
    )
    paper_text, paper_source_mode = _resolve_source_markdown_text(
        goal=goal,
        hypothesis=paper_hypothesis,
        domain=domain,
        domain_metadata=normalized_domain_metadata,
        final_objective_summary=(
            final_objective_summary if isinstance(final_objective_summary, dict) else {}
        ),
        key_findings=key_findings,
        closure_context=closure_context,
        materials_context=materials_context,
        stage_summary_rows=stage_summary_rows,
        parameter_rows=parameter_rows,
        ablation_rows=ablation_rows,
        reference_candidates=reference_candidates,
        paper_markdown_path=paper_markdown_path,
    )
    normalized_markdown = normalize_markdown_to_six_sections(paper_text)
    normalized_paper_text = render_normalized_markdown(normalized_markdown)

    idea_markdown = _build_research_idea_markdown(
        goal=goal,
        hypothesis=paper_hypothesis,
        domain=domain,
        domain_metadata=normalized_domain_metadata,
        final_objective_summary=(
            final_objective_summary if isinstance(final_objective_summary, dict) else {}
        ),
        key_findings=key_findings,
        stage4_exploration_summary=(
            closure_context.get("stage4_exploration_summary", {})
            if isinstance(closure_context.get("stage4_exploration_summary", {}), dict)
            else {}
        ),
    )
    project_idea_path = project_dir / "idea.md"
    project_research_idea_path = project_dir / "research_idea.md"
    project_paper_path = project_dir / "paper.md"
    project_idea_path.write_text(idea_markdown, encoding="utf-8")
    project_research_idea_path.write_text(idea_markdown, encoding="utf-8")
    project_paper_path.write_text(normalized_paper_text, encoding="utf-8")

    copied_artifacts: dict[str, str] = {}
    for artifact_key, artifact_value in artifact_paths.items():
        copied_path = _copy_file_if_exists(
            artifact_value,
            artifacts_dir / Path(artifact_value).name,
        )
        if copied_path:
            copied_artifacts[artifact_key] = copied_path

    for metric_source_name, metric_source_payload in metric_sources.items():
        source_dump_path = artifacts_dir / f"{metric_source_name}.json"
        source_dump_path.write_text(
            json.dumps(metric_source_payload, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    copied_executable_sources = _copy_executable_sources(
        final_closure=final_closure,
        materials_handoff=materials_handoff,
        artifacts_dir=artifacts_dir,
    )
    copied_stage_artifacts = _copy_stage_artifacts(
        artifacts_dir=artifacts_dir,
        stage_summary_rows=stage_summary_rows,
        materials_context=materials_context,
        closure_context=closure_context,
    )
    exported_final_closure = _resolve_export_payload(
        raw_payload=raw_final_closure,
        validated_payload=final_closure,
        consumed=bool(closure_context),
    )
    exported_materials_handoff = _resolve_export_payload(
        raw_payload=raw_materials_handoff,
        validated_payload=materials_handoff,
        consumed=bool(materials_context),
    )
    final_closure_path = project_dir / "final_closure.json"
    final_closure_path.write_text(
        json.dumps(
            exported_final_closure,
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    materials_handoff_path = project_dir / "experiment_materials_handoff.json"
    materials_handoff_path.write_text(
        json.dumps(
            exported_materials_handoff,
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    artifact_path_index = (
        closure_context.get("artifact_path_index", {})
        if isinstance(closure_context.get("artifact_path_index", {}), dict)
        else (
            materials_context.get("artifact_path_index", {})
            if isinstance(materials_context.get("artifact_path_index", {}), dict)
            else {}
        )
    )

    shared_context_payload = _build_shared_context_payload(
        goal=goal,
        hypothesis=paper_hypothesis,
        domain=domain,
        domain_metadata=normalized_domain_metadata,
        final_objective_summary=(
            final_objective_summary if isinstance(final_objective_summary, dict) else {}
        ),
        numeric_metrics=numeric_metrics,
        metric_pairs=metric_pairs,
        key_findings=key_findings,
        artifact_paths=artifact_paths,
        closure_context=closure_context,
        materials_context=materials_context,
        stage_summary_rows=stage_summary_rows,
        parameter_rows=parameter_rows,
        ablation_rows=ablation_rows,
        reference_candidates=reference_candidates,
        copied_artifacts=copied_artifacts,
        copied_stage_artifacts=copied_stage_artifacts,
        copied_executable_sources=copied_executable_sources,
    )
    research_packet_payload = _build_research_packet_seed_payload(
        goal=goal,
        hypothesis=paper_hypothesis,
        domain=domain,
        paper_source_mode=paper_source_mode,
        final_objective_summary=(
            final_objective_summary if isinstance(final_objective_summary, dict) else {}
        ),
        normalized_markdown=normalized_markdown,
        shared_context=shared_context_payload,
        numeric_metrics=numeric_metrics,
        artifact_paths=artifact_paths,
        copied_artifacts=copied_artifacts,
        copied_stage_artifacts=copied_stage_artifacts,
        copied_executable_sources=copied_executable_sources,
        final_closure_path=final_closure_path,
        materials_handoff_path=materials_handoff_path,
        project_paper_path=project_paper_path,
        stage_summary_rows=stage_summary_rows,
        parameter_rows=parameter_rows,
        ablation_rows=ablation_rows,
        reference_candidates=reference_candidates,
    )
    evidence_ledger_payload = _build_evidence_ledger_payload(
        experiment_id=experiment_id,
        domain=domain,
        research_packet=research_packet_payload,
        shared_context=shared_context_payload,
        numeric_metrics=numeric_metrics,
        metric_pairs=metric_pairs,
        artifact_paths=artifact_paths,
        copied_artifacts=copied_artifacts,
        final_closure_path=final_closure_path,
        materials_handoff_path=materials_handoff_path,
        stage_summary_rows=stage_summary_rows,
        parameter_rows=parameter_rows,
        ablation_rows=ablation_rows,
    )
    claim_graph_payload = _build_claim_graph_payload(
        research_packet=research_packet_payload,
        shared_context=shared_context_payload,
        evidence_ledger=evidence_ledger_payload,
    )
    artifact_plan_payload = _build_artifact_plan_payload(
        research_packet=research_packet_payload,
        claim_graph=claim_graph_payload,
        evidence_ledger=evidence_ledger_payload,
        shared_context=shared_context_payload,
    )
    provenance_map_payload = _build_provenance_seed_payload(
        claim_graph=claim_graph_payload,
        artifact_plan=artifact_plan_payload,
        evidence_ledger=evidence_ledger_payload,
    )
    evidence_ledger_path = project_dir / "evidence_ledger.json"
    claim_graph_path = project_dir / "claim_graph.json"
    artifact_plan_path = project_dir / "artifact_plan.json"
    provenance_map_path = project_dir / "provenance_map.json"
    evidence_ledger_path.write_text(
        json.dumps(evidence_ledger_payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    claim_graph_path.write_text(
        json.dumps(claim_graph_payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    artifact_plan_path.write_text(
        json.dumps(artifact_plan_payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    provenance_map_path.write_text(
        json.dumps(provenance_map_payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    citation_candidates_payload = _build_citation_candidates_payload(
        reference_candidates,
        domain=domain,
    )
    citation_candidates_path = project_dir / "citation_candidates.json"
    citation_candidates_path.write_text(
        json.dumps(citation_candidates_payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    evidence_priority_seed_payload = _build_evidence_priority_seed_payload(
        claim_graph=claim_graph_payload,
        evidence_ledger=evidence_ledger_payload,
    )
    evidence_priority_seed_path = project_dir / "evidence_priority_seed.json"
    evidence_priority_seed_path.write_text(
        json.dumps(evidence_priority_seed_payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    paper_figure_data_payload = _build_paper_figure_data_payload(
        research_packet=research_packet_payload,
        shared_context=shared_context_payload,
        closure_context=closure_context,
        materials_context=materials_context,
        artifact_paths=artifact_paths,
        artifact_plan=artifact_plan_payload,
        evidence_ledger=evidence_ledger_payload,
    )
    paper_figure_data_path = project_dir / "paper_figure_data.json"
    paper_figure_data_path.write_text(
        json.dumps(paper_figure_data_payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    aggregator_path = project_dir / "auto_plot_aggregator.py"
    aggregator_path.write_text(_auto_plot_script_text(), encoding="utf-8")
    plots_ok, plot_output = _run_local_plot_aggregator(project_dir)
    figure_manifest = _load_figure_manifest(project_dir)
    rendered_main_figure_names = (
        figure_manifest.get("main_figure_names", [])
        if isinstance(figure_manifest.get("main_figure_names", []), list)
        else []
    )
    rendered_appendix_figure_names = (
        figure_manifest.get("appendix_figure_names", [])
        if isinstance(figure_manifest.get("appendix_figure_names", []), list)
        else []
    )
    figure_manifest_path = project_dir / "figure_manifest.json"
    figure_review = _load_figure_review(project_dir)
    figure_review_path = project_dir / "figure_review.json"
    figure_cards_payload = _build_figure_cards_payload(
        artifact_plan=artifact_plan_payload,
        claim_graph=claim_graph_payload,
        figure_review=figure_review,
        project_dir=project_dir,
    )
    figure_cards_dir = _ensure_dir(project_dir / "figure_cards")
    figure_card_paths: list[str] = []
    for card in (
        figure_cards_payload.get("figure_cards", [])
        if isinstance(figure_cards_payload.get("figure_cards", []), list)
        else []
    ):
        if not isinstance(card, dict):
            continue
        figure_id = str(card.get("figure_id", "") or "").strip()
        if not figure_id:
            continue
        card_path = figure_cards_dir / f"{figure_id}.json"
        card_path.write_text(
            json.dumps(card, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        figure_card_paths.append(str(card_path))
    figure_cards_manifest = {
        **figure_cards_payload,
        "figure_cards_dir": str(figure_cards_dir),
        "figure_card_paths": figure_card_paths,
    }
    figure_cards_manifest_path = figure_cards_dir / "manifest.json"
    figure_cards_manifest_path.write_text(
        json.dumps(figure_cards_manifest, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    approved_main_figure_names = _approved_figure_names_from_review(
        figure_review,
        review_status="approved_main",
    )
    approved_appendix_figure_names = _approved_figure_names_from_review(
        figure_review,
        review_status="approved_appendix",
    )
    main_figure_names = (
        list(approved_main_figure_names)
        if figure_review
        else list(rendered_main_figure_names)
    )
    appendix_figure_names = (
        list(approved_appendix_figure_names)
        if figure_review
        else list(rendered_appendix_figure_names)
    )
    rendered_figure_names = sorted(
        path.name for path in (project_dir / "figures").glob("*.png") if path.is_file()
    )
    manifest_exists = figure_manifest_path.exists()
    validated_figure_names: list[str] = []
    for candidate in list(main_figure_names) + list(appendix_figure_names):
        name = str(candidate or "").strip()
        if name and name not in validated_figure_names:
            validated_figure_names.append(name)
    figure_names = (
        list(main_figure_names)
        if manifest_exists
        else list(rendered_main_figure_names)
    )
    plots_ok = bool(plots_ok and figure_names)
    if not figure_names:
        plots_ok = False
        plot_output = (
            (plot_output + "\n") if plot_output else ""
        ) + (
            "Local plot aggregator did not produce approved main-paper figures; "
            "appendix-only outputs were preserved but do not count as paper-facing success, "
            "and no placeholder main-paper figures were generated."
        )

    baseline_summary = _build_summary_payload(
        stage_name="baseline",
        narrative="Repository-local baseline context exported from canonical experiment artifacts after the markdown paper stage.",
        numeric_metrics={name: value for name, value in numeric_metrics.items() if name.startswith("baseline_")},
        artifact_paths=artifact_paths,
        plot_names=figure_names,
        metric_pairs=metric_pairs,
        key_findings=key_findings,
        analysis_context={
            "stage_metrics_summary": shared_context_payload.get("stage_metrics_summary", {}),
            "artifact_path_index": artifact_path_index,
            "stage_summary_rows": shared_context_payload.get("stage_summary_rows", []),
        },
    )
    research_summary = _build_summary_payload(
        stage_name="research",
        narrative=(
            "Repository-local research summary exported for template-based multimodal PDF writing. "
            "Use the existing markdown draft as the primary narrative source and the JSON summaries as structured support."
        ),
        numeric_metrics=numeric_metrics,
        artifact_paths=artifact_paths,
        plot_names=figure_names,
        metric_pairs=metric_pairs,
        key_findings=key_findings,
        analysis_context={
            "final_result_summary": shared_context_payload.get("final_result_summary", {}),
            "stage_metrics_summary": shared_context_payload.get("stage_metrics_summary", {}),
            "stage4_exploration_summary": shared_context_payload.get("stage4_exploration_summary", {}),
            "artifact_path_index": artifact_path_index,
            "stage_summary_rows": shared_context_payload.get("stage_summary_rows", []),
            "parameter_rows": shared_context_payload.get("parameter_rows", []),
            "ablation_rows": shared_context_payload.get("ablation_rows", []),
        },
    )
    ablation_summary = _build_ablation_payload(
        (
            shared_context_payload.get("paired_metric_comparisons", [])
            if isinstance(shared_context_payload.get("paired_metric_comparisons", []), list)
            else metric_pairs
        ),
        final_closure=final_closure,
        shared_context=shared_context_payload,
    )

    (logs_dir / "baseline_summary.json").write_text(
        json.dumps(baseline_summary, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    (logs_dir / "research_summary.json").write_text(
        json.dumps(research_summary, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    (logs_dir / "ablation_summary.json").write_text(
        json.dumps(ablation_summary, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    appendix_support_payload = _build_appendix_support_payload(
        normalized_markdown=normalized_markdown,
        shared_context=shared_context_payload,
        materials_context=materials_context,
        stage_summary_rows=stage_summary_rows,
        parameter_rows=parameter_rows,
        ablation_rows=ablation_rows,
        reference_candidates=reference_candidates,
        artifact_paths=artifact_paths,
        artifact_plan=artifact_plan_payload,
        appendix_figure_names=appendix_figure_names,
        copied_artifacts=copied_artifacts,
        copied_stage_artifacts=copied_stage_artifacts,
        copied_executable_sources=copied_executable_sources,
    )
    section_inputs = _build_section_input_payloads(
        normalized_markdown=normalized_markdown,
        research_packet=research_packet_payload,
        shared_context=shared_context_payload,
        appendix_support=appendix_support_payload,
        claim_graph=claim_graph_payload,
        artifact_plan=artifact_plan_payload,
        evidence_ledger=evidence_ledger_payload,
        figure_review=figure_review,
        figure_names=figure_names,
        main_figure_names=main_figure_names,
    )
    core_brief_payload = _build_core_brief_payload(
        research_packet=research_packet_payload,
        shared_context=shared_context_payload,
        claim_graph=claim_graph_payload,
        artifact_plan=artifact_plan_payload,
    )
    section_briefs_payload = _build_section_briefs_payload(
        research_packet=research_packet_payload,
        section_inputs=section_inputs,
        source_sections=(
            normalized_markdown.get("sections", {})
            if isinstance(normalized_markdown.get("sections", {}), dict)
            else {}
        ),
        shared_context=shared_context_payload,
    )
    appendix_brief_payload = _build_appendix_brief_payload(
        appendix_support=appendix_support_payload,
        shared_context=shared_context_payload,
    )
    reflection_brief_payload = _build_reflection_brief_payload(
        core_brief=core_brief_payload,
        section_briefs=section_briefs_payload,
    )
    citation_intent_seed_payload = _build_citation_intent_seed_payload(
        section_inputs=section_inputs,
    )
    review_memory_payload = _build_review_memory_payload(
        section_inputs=section_inputs,
        figure_cards_manifest=figure_cards_manifest,
        citation_intent_seed=citation_intent_seed_payload,
        reflection_brief=reflection_brief_payload,
    )
    research_packet_payload = _enrich_research_packet_payload(
        research_packet=research_packet_payload,
        artifact_plan=artifact_plan_payload,
        appendix_support=appendix_support_payload,
        core_brief=core_brief_payload,
        section_briefs=section_briefs_payload,
        section_inputs=section_inputs,
    )
    if isinstance(research_packet_payload, dict):
        constraints = (
            research_packet_payload.get("constraints", {})
            if isinstance(research_packet_payload.get("constraints", {}), dict)
            else {}
        )
        constraints["page_limit"] = int(PaperConfig.MULTIMODAL_PAGE_LIMIT)
        constraints["main_text_page_target"] = int(
            getattr(
                PaperConfig,
                "MULTIMODAL_MAIN_TEXT_PAGE_TARGET",
                PaperConfig.MULTIMODAL_PAGE_LIMIT,
            )
        )
        constraints["main_text_page_policy"] = str(
            getattr(PaperConfig, "MULTIMODAL_MAIN_TEXT_PAGE_POLICY", "exact") or "exact"
        ).strip().lower() or "exact"
        constraints["main_text_page_constraint"] = "hard"
        constraints["main_text_page_target_mode"] = (
            "upper_bound"
            if str(
                getattr(PaperConfig, "MULTIMODAL_MAIN_TEXT_PAGE_POLICY", "exact")
                or "exact"
            ).strip().lower()
            == "upper_bound"
            else "exact"
        )
        research_packet_payload["constraints"] = constraints
    research_packet_path = project_dir / "research_packet.json"
    research_packet_path.write_text(
        json.dumps(research_packet_payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    writeup_inputs_dir = _ensure_dir(project_dir / "writeup_inputs")
    writeup_sections_dir = _ensure_dir(writeup_inputs_dir / "sections")
    shared_context_path = writeup_inputs_dir / "shared_context.json"
    appendix_support_path = writeup_inputs_dir / "appendix_support.json"
    core_brief_path = writeup_inputs_dir / "core_brief.json"
    section_briefs_path = writeup_inputs_dir / "section_briefs.json"
    appendix_brief_path = writeup_inputs_dir / "appendix_brief.json"
    reflection_brief_path = writeup_inputs_dir / "reflection_brief.json"
    citation_intent_seed_path = project_dir / "citation_intent_seed.json"
    review_memory_path = project_dir / "review_memory.json"
    shared_context_path.write_text(
        json.dumps(shared_context_payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    appendix_support_path.write_text(
        json.dumps(appendix_support_payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    core_brief_path.write_text(
        json.dumps(core_brief_payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    section_briefs_path.write_text(
        json.dumps(section_briefs_payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    appendix_brief_path.write_text(
        json.dumps(appendix_brief_payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    reflection_brief_path.write_text(
        json.dumps(reflection_brief_payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    citation_intent_seed_path.write_text(
        json.dumps(citation_intent_seed_payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    review_memory_path.write_text(
        json.dumps(review_memory_payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    section_paths: dict[str, str] = {}
    section_input_entries: dict[str, dict[str, Any]] = {}
    for section_key, payload in section_inputs.items():
        section_path = writeup_sections_dir / f"{section_key}.json"
        section_path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        relative_section_path = _relative_to(writeup_inputs_dir, section_path)
        section_paths[section_key] = relative_section_path
        section_input_entries[section_key] = _path_hash_entry(
            section_path,
            relative_to=writeup_inputs_dir,
        )
    main_text_page_target = int(
        getattr(
            PaperConfig,
            "MULTIMODAL_MAIN_TEXT_PAGE_TARGET",
            PaperConfig.MULTIMODAL_PAGE_LIMIT,
        )
        or PaperConfig.MULTIMODAL_PAGE_LIMIT
    )
    main_text_page_policy = str(
        getattr(PaperConfig, "MULTIMODAL_MAIN_TEXT_PAGE_POLICY", "exact") or "exact"
    ).strip().lower() or "exact"
    stable_artifact_entries = {
        "shared_context_json": _path_hash_entry(
            shared_context_path,
            relative_to=writeup_inputs_dir,
        ),
        "appendix_support_json": _path_hash_entry(
            appendix_support_path,
            relative_to=writeup_inputs_dir,
        ),
        "core_brief_json": _path_hash_entry(core_brief_path, relative_to=writeup_inputs_dir),
        "section_briefs_json": _path_hash_entry(
            section_briefs_path,
            relative_to=writeup_inputs_dir,
        ),
        "appendix_brief_json": _path_hash_entry(
            appendix_brief_path,
            relative_to=writeup_inputs_dir,
        ),
        "reflection_brief_json": _path_hash_entry(
            reflection_brief_path,
            relative_to=writeup_inputs_dir,
        ),
        "research_packet_json": _path_hash_entry(
            research_packet_path,
            relative_to=writeup_inputs_dir,
        ),
        "evidence_ledger_json": _path_hash_entry(
            evidence_ledger_path,
            relative_to=writeup_inputs_dir,
        ),
        "claim_graph_json": _path_hash_entry(
            claim_graph_path,
            relative_to=writeup_inputs_dir,
        ),
        "artifact_plan_json": _path_hash_entry(
            artifact_plan_path,
            relative_to=writeup_inputs_dir,
        ),
        "provenance_map_json": _path_hash_entry(
            provenance_map_path,
            relative_to=writeup_inputs_dir,
        ),
        "citation_candidates_json": _path_hash_entry(
            citation_candidates_path,
            relative_to=writeup_inputs_dir,
        ),
        "evidence_priority_seed_json": _path_hash_entry(
            evidence_priority_seed_path,
            relative_to=writeup_inputs_dir,
        ),
        "citation_intent_seed_json": _path_hash_entry(
            citation_intent_seed_path,
            relative_to=writeup_inputs_dir,
        ),
        "review_memory_json": _path_hash_entry(
            review_memory_path,
            relative_to=writeup_inputs_dir,
        ),
        "figure_cards_manifest_json": _path_hash_entry(
            figure_cards_manifest_path,
            relative_to=writeup_inputs_dir,
        ),
    }
    writeup_manifest = {
        "schema_version": "multimodal_writeup_inputs_manifest_v1",
        "shared_context_json": _relative_to(writeup_inputs_dir, shared_context_path),
        "appendix_support_json": _relative_to(writeup_inputs_dir, appendix_support_path),
        "paper_figure_data_json": _relative_to(writeup_inputs_dir, paper_figure_data_path),
        "core_brief_json": _relative_to(writeup_inputs_dir, core_brief_path),
        "section_briefs_json": _relative_to(writeup_inputs_dir, section_briefs_path),
        "appendix_brief_json": _relative_to(writeup_inputs_dir, appendix_brief_path),
        "reflection_brief_json": _relative_to(writeup_inputs_dir, reflection_brief_path),
        "research_packet_json": _relative_to(writeup_inputs_dir, research_packet_path),
        "evidence_ledger_json": _relative_to(writeup_inputs_dir, evidence_ledger_path),
        "claim_graph_json": _relative_to(writeup_inputs_dir, claim_graph_path),
        "artifact_plan_json": _relative_to(writeup_inputs_dir, artifact_plan_path),
        "provenance_map_json": _relative_to(writeup_inputs_dir, provenance_map_path),
        "citation_candidates_json": _relative_to(
            writeup_inputs_dir,
            citation_candidates_path,
        ),
        "evidence_priority_seed_json": _relative_to(
            writeup_inputs_dir,
            evidence_priority_seed_path,
        ),
        "citation_intent_seed_json": _relative_to(
            writeup_inputs_dir,
            citation_intent_seed_path,
        ),
        "review_memory_json": _relative_to(
            writeup_inputs_dir,
            review_memory_path,
        ),
        "figure_cards_manifest_json": _relative_to(
            writeup_inputs_dir,
            figure_cards_manifest_path,
        ),
        "figure_review_json": _relative_to(writeup_inputs_dir, figure_review_path),
        "consistency_report_json": "../consistency_report.json",
        "review_issue_packet_json": "../review_issue_packet.json",
        "normalized_paper_markdown_path": _relative_to(writeup_inputs_dir, project_paper_path),
        "section_inputs": section_paths,
        "section_input_entries": section_input_entries,
        "approved_main_figures": list(main_figure_names),
        "approved_appendix_figures": list(appendix_figure_names),
        "main_text_page_target": main_text_page_target,
        "main_text_page_policy": main_text_page_policy,
        "max_main_figures": 3,
        "max_appendix_figures": 4,
        "six_section_order": list(SIX_SECTION_ORDER),
        "artifact_entries": stable_artifact_entries,
        "source_manifest_sha256": "",
    }
    writeup_manifest["source_manifest_sha256"] = _writeup_manifest_source_sha(
        writeup_manifest
    )
    plot_hashes = _sync_plot_artifact_hash_metadata(
        paper_figure_data_path=paper_figure_data_path,
        artifact_plan_path=artifact_plan_path,
        figure_manifest_path=figure_manifest_path,
        figure_review_path=figure_review_path,
        source_manifest_sha256=str(
            writeup_manifest.get("source_manifest_sha256", "") or ""
        ).strip(),
    )
    writeup_manifest["artifact_entries"] = {
        "shared_context_json": _path_hash_entry(
            shared_context_path,
            relative_to=writeup_inputs_dir,
        ),
        "appendix_support_json": _path_hash_entry(
            appendix_support_path,
            relative_to=writeup_inputs_dir,
        ),
        "paper_figure_data_json": _path_hash_entry(
            paper_figure_data_path,
            relative_to=writeup_inputs_dir,
        ),
        "core_brief_json": _path_hash_entry(core_brief_path, relative_to=writeup_inputs_dir),
        "section_briefs_json": _path_hash_entry(
            section_briefs_path,
            relative_to=writeup_inputs_dir,
        ),
        "appendix_brief_json": _path_hash_entry(
            appendix_brief_path,
            relative_to=writeup_inputs_dir,
        ),
        "reflection_brief_json": _path_hash_entry(
            reflection_brief_path,
            relative_to=writeup_inputs_dir,
        ),
        "research_packet_json": _path_hash_entry(
            research_packet_path,
            relative_to=writeup_inputs_dir,
        ),
        "evidence_ledger_json": _path_hash_entry(
            evidence_ledger_path,
            relative_to=writeup_inputs_dir,
        ),
        "claim_graph_json": _path_hash_entry(
            claim_graph_path,
            relative_to=writeup_inputs_dir,
        ),
        "artifact_plan_json": _path_hash_entry(
            artifact_plan_path,
            relative_to=writeup_inputs_dir,
        ),
        "provenance_map_json": _path_hash_entry(
            provenance_map_path,
            relative_to=writeup_inputs_dir,
        ),
        "citation_candidates_json": _path_hash_entry(
            citation_candidates_path,
            relative_to=writeup_inputs_dir,
        ),
        "evidence_priority_seed_json": _path_hash_entry(
            evidence_priority_seed_path,
            relative_to=writeup_inputs_dir,
        ),
        "citation_intent_seed_json": _path_hash_entry(
            citation_intent_seed_path,
            relative_to=writeup_inputs_dir,
        ),
        "review_memory_json": _path_hash_entry(
            review_memory_path,
            relative_to=writeup_inputs_dir,
        ),
        "figure_cards_manifest_json": _path_hash_entry(
            figure_cards_manifest_path,
            relative_to=writeup_inputs_dir,
        ),
        "figure_review_json": _path_hash_entry(
            figure_review_path,
            relative_to=writeup_inputs_dir,
        ),
        "figure_manifest_json": _path_hash_entry(
            figure_manifest_path,
            relative_to=writeup_inputs_dir,
        ),
    }
    writeup_manifest_path = writeup_inputs_dir / "manifest.json"
    writeup_manifest_path.write_text(
        json.dumps(writeup_manifest, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    venue_config = get_writeup_venue_config(None)
    package_build = {
        "venue": str(venue_config.get("slug", "") or "").strip() or "aaai",
        "main_text_page_target": main_text_page_target,
        "main_text_page_policy": main_text_page_policy,
        "max_main_figures": 3,
        "max_appendix_figures": 4,
        "paper_source_mode": paper_source_mode,
        "source_manifest_sha256": str(
            writeup_manifest.get("source_manifest_sha256", "") or ""
        ).strip(),
        "core_artifacts": {
            "research_packet_json": _path_hash_entry(
                research_packet_path,
                relative_to=project_dir,
            ),
            "evidence_ledger_json": _path_hash_entry(
                evidence_ledger_path,
                relative_to=project_dir,
            ),
            "claim_graph_json": _path_hash_entry(
                claim_graph_path,
                relative_to=project_dir,
            ),
            "artifact_plan_json": _path_hash_entry(
                artifact_plan_path,
                relative_to=project_dir,
            ),
            "figure_review_json": _path_hash_entry(
                figure_review_path,
                relative_to=project_dir,
            ),
            "paper_figure_data_json": _path_hash_entry(
                paper_figure_data_path,
                relative_to=project_dir,
            ),
            "figure_manifest_json": _path_hash_entry(
                figure_manifest_path,
                relative_to=project_dir,
            ),
            "writeup_inputs_manifest_json": _path_hash_entry(
                writeup_manifest_path,
                relative_to=project_dir,
            ),
        },
        "plot_artifact_hashes": plot_hashes,
    }

    manifest = {
        "format": "local_multimodal_paper_project.v1",
        "created_at": datetime.now().isoformat(),
        "experiment_id": experiment_id,
        "goal": goal,
        "hypothesis": paper_hypothesis,
        "domain": domain,
        "paper_path": str(project_paper_path),
        "source_paper_path": (
            str(source_paper_path)
            if paper_source_mode == "existing_markdown" and source_paper_path is not None
            else ""
        ),
        "paper_source_mode": paper_source_mode,
        "page_constraints": {
            "page_limit": int(PaperConfig.MULTIMODAL_PAGE_LIMIT),
            "main_text_page_target": int(
                getattr(
                    PaperConfig,
                    "MULTIMODAL_MAIN_TEXT_PAGE_TARGET",
                    PaperConfig.MULTIMODAL_PAGE_LIMIT,
                )
            ),
            "main_text_page_policy": str(
                getattr(PaperConfig, "MULTIMODAL_MAIN_TEXT_PAGE_POLICY", "exact") or "exact"
            ).strip().lower()
            or "exact",
            "main_text_page_constraint": "hard",
            "main_text_page_target_mode": (
                "upper_bound"
                if str(
                    getattr(PaperConfig, "MULTIMODAL_MAIN_TEXT_PAGE_POLICY", "exact")
                    or "exact"
                ).strip().lower()
                == "upper_bound"
                else "exact"
            ),
        },
        "project_dir": str(project_dir),
        "research_idea_path": str(project_research_idea_path),
        "research_packet_json": str(research_packet_path),
        "evidence_ledger_json": str(evidence_ledger_path),
        "claim_graph_json": str(claim_graph_path),
        "artifact_plan_json": str(artifact_plan_path),
        "provenance_map_json": str(provenance_map_path),
        "citation_candidates_json": str(citation_candidates_path),
        "evidence_priority_seed_json": str(evidence_priority_seed_path),
        "citation_intent_seed_json": str(citation_intent_seed_path),
        "review_memory_json": str(review_memory_path),
        "figure_cards_manifest_json": str(figure_cards_manifest_path),
        "paper_figure_data_json": str(paper_figure_data_path),
        "auto_plot_aggregator_py": str(aggregator_path),
        "figure_manifest_json": (
            str(figure_manifest_path) if figure_manifest_path.exists() else ""
        ),
        "figure_review_json": (
            str(figure_review_path) if figure_review_path.exists() else ""
        ),
        "final_closure_json": str(final_closure_path),
        "experiment_materials_handoff_json": str(materials_handoff_path),
        "writeup_inputs_manifest_json": str(writeup_manifest_path),
        "package_build": package_build,
        "figures": figure_names,
        "main_figure_names": main_figure_names,
        "appendix_figure_names": appendix_figure_names,
        "rendered_main_figure_names": rendered_main_figure_names,
        "rendered_appendix_figure_names": rendered_appendix_figure_names,
        "copied_artifacts": copied_artifacts,
        "copied_stage_artifacts": copied_stage_artifacts,
        "copied_executable_sources": copied_executable_sources,
        "final_closure_consumed": bool(closure_context),
        "materials_handoff_consumed": bool(materials_context),
        "final_closure_schema_version": str(
            closure_context.get("schema_version", "") or ""
        ).strip(),
        "materials_handoff_schema_version": str(
            materials_context.get("schema_version", "") or ""
        ).strip(),
        "closure_artifact_path_index": (
            closure_context.get("artifact_path_index", {})
            if isinstance(closure_context.get("artifact_path_index", {}), dict)
            else {}
        ),
        "materials_artifact_path_index": (
            materials_context.get("artifact_path_index", {})
            if isinstance(materials_context.get("artifact_path_index", {}), dict)
            else {}
        ),
        "plot_generation": {
            "success": plots_ok,
            "output": plot_output,
            "figure_manifest_schema_version": str(
                figure_manifest.get("schema_version", "") or ""
            ).strip(),
            "main_figure_names": main_figure_names,
            "appendix_figure_names": appendix_figure_names,
            "rendered_main_figure_names": rendered_main_figure_names,
            "rendered_appendix_figure_names": rendered_appendix_figure_names,
            "figure_review_schema_version": str(
                figure_review.get("schema_version", "") or ""
            ).strip(),
            "blocked_figures": (
                figure_manifest.get("blocked_figures", [])
                if isinstance(figure_manifest.get("blocked_figures", []), list)
                else []
            ),
        },
    }
    manifest_path = project_dir / "multimodal_project_manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    return {
        "project_dir": str(project_dir),
        "manifest_path": str(manifest_path),
        "paper_path": str(project_paper_path),
        "figure_names": figure_names,
        "main_figure_names": main_figure_names,
        "appendix_figure_names": appendix_figure_names,
        "plot_generation_success": plots_ok,
        "plot_generation_output": plot_output,
        "paper_source_mode": paper_source_mode,
        "final_closure_json": str(final_closure_path),
        "experiment_materials_handoff_json": str(materials_handoff_path),
        "research_packet_json": str(research_packet_path),
        "evidence_ledger_json": str(evidence_ledger_path),
        "claim_graph_json": str(claim_graph_path),
        "artifact_plan_json": str(artifact_plan_path),
        "provenance_map_json": str(provenance_map_path),
        "citation_candidates_json": str(citation_candidates_path),
        "evidence_priority_seed_json": str(evidence_priority_seed_path),
        "citation_intent_seed_json": str(citation_intent_seed_path),
        "review_memory_json": str(review_memory_path),
        "figure_cards_manifest_json": str(figure_cards_manifest_path),
        "writeup_inputs_manifest_json": str(writeup_manifest_path),
        "paper_figure_data_json": str(paper_figure_data_path),
        "figure_manifest_json": (
            str(figure_manifest_path) if figure_manifest_path.exists() else ""
        ),
        "figure_review_json": (
            str(figure_review_path) if figure_review_path.exists() else ""
        ),
    }


def _find_generated_pdf(
    project_dir: Path,
    *,
    previous_snapshot: dict[str, dict[str, int]] | None = None,
) -> str:
    preferred_pdf = project_dir / f"{project_dir.name}.pdf"
    if preferred_pdf.exists() and _pdf_artifact_is_fresh(
        preferred_pdf,
        previous_snapshot=previous_snapshot,
    ):
        return str(preferred_pdf)

    attempt_dir = project_dir / "pdf_attempts"
    if attempt_dir.exists():
        attempt_candidates = sorted(
            (
                path
                for path in attempt_dir.glob("*.pdf")
                if path.is_file()
                and _pdf_artifact_is_fresh(
                    path,
                    previous_snapshot=previous_snapshot,
                )
            ),
            key=lambda item: item.stat().st_mtime,
            reverse=True,
        )
        if attempt_candidates:
            return str(attempt_candidates[0])

    pdf_candidates = sorted(
        (
            path
            for path in project_dir.glob("*.pdf")
            if path.is_file()
            and _pdf_artifact_is_fresh(
                path,
                previous_snapshot=previous_snapshot,
            )
        ),
        key=lambda item: item.stat().st_mtime,
        reverse=True,
    )
    if pdf_candidates:
        return str(pdf_candidates[0])
    return ""


def _collect_pdf_output_summary(project_dir: Path) -> dict[str, Any]:
    final_pdf = project_dir / f"{project_dir.name}.pdf"
    attempt_dir = project_dir / "pdf_attempts"
    archive_root = project_dir / "pdf_archive"

    attempt_pdfs = []
    if attempt_dir.exists():
        attempt_pdfs = [
            str(path)
            for path in sorted(
                (item for item in attempt_dir.glob("*.pdf") if item.is_file()),
                key=lambda item: item.stat().st_mtime,
            )
        ]

    archive_dirs = []
    if archive_root.exists():
        archive_dirs = sorted(
            (item for item in archive_root.iterdir() if item.is_dir()),
            key=lambda item: item.stat().st_mtime,
            reverse=True,
        )
    latest_archive_dir = archive_dirs[0] if archive_dirs else None
    latest_archive_pdfs = []
    if latest_archive_dir is not None:
        latest_archive_pdfs = [
            str(path)
            for path in sorted(
                (item for item in latest_archive_dir.rglob("*.pdf") if item.is_file()),
                key=lambda item: item.stat().st_mtime,
            )
        ]

    legacy_root_pdfs = [
        str(path)
        for path in sorted(
            (
                item
                for item in project_dir.glob("*.pdf")
                if item.is_file() and item != final_pdf
            ),
            key=lambda item: item.stat().st_mtime,
        )
    ]

    return {
        "final_pdf_path": str(final_pdf) if final_pdf.exists() else "",
        "attempt_pdf_paths": attempt_pdfs,
        "attempt_pdf_count": len(attempt_pdfs),
        "latest_archive_dir": str(latest_archive_dir) if latest_archive_dir else "",
        "latest_archived_pdf_paths": latest_archive_pdfs,
        "legacy_root_pdf_paths": legacy_root_pdfs,
    }


def _pdf_artifact_kind(
    *,
    pdf_path: str | Path | None,
    pdf_outputs: dict[str, Any],
) -> str:
    normalized = str(pdf_path or "").strip()
    if not normalized:
        return ""

    final_pdf_path = str(pdf_outputs.get("final_pdf_path", "") or "").strip()
    if normalized == final_pdf_path:
        return "final_pdf"

    for key, kind in (
        ("attempt_pdf_paths", "attempt_pdf"),
        ("latest_archived_pdf_paths", "archived_attempt_pdf"),
        ("legacy_root_pdf_paths", "legacy_root_pdf"),
    ):
        values = pdf_outputs.get(key, [])
        if isinstance(values, list) and normalized in {
            str(value or "").strip() for value in values
        }:
            return kind
    return ""


def _publish_latest_attempt_pdf(
    project_dir: Path,
    *,
    previous_snapshot: dict[str, dict[str, int]] | None = None,
) -> str:
    pdf_outputs = _collect_pdf_output_summary(project_dir)
    attempt_candidates = [
        Path(path)
        for path in pdf_outputs.get("attempt_pdf_paths", [])
        if str(path or "").strip()
    ]
    publishable_attempts = [
        path
        for path in attempt_candidates
        if path.is_file()
        and _pdf_artifact_is_fresh(
            path,
            previous_snapshot=previous_snapshot,
        )
    ]
    if not publishable_attempts:
        return ""

    latest_attempt = max(publishable_attempts, key=lambda item: item.stat().st_mtime)
    final_pdf_path = project_dir / f"{project_dir.name}.pdf"
    shutil.copy2(latest_attempt, final_pdf_path)
    return str(final_pdf_path) if final_pdf_path.exists() else ""


def _multimodal_writeup_subflow_config_snapshot() -> dict[str, Any]:
    return {
        "citation_local_first": bool(PaperConfig.MULTIMODAL_CITATION_LOCAL_FIRST),
        "citation_external_policy": str(
            PaperConfig.MULTIMODAL_CITATION_EXTERNAL_POLICY or ""
        ).strip(),
        "citation_local_skip_min_candidates": int(
            PaperConfig.MULTIMODAL_CITATION_LOCAL_SKIP_MIN_CANDIDATES
        ),
        "figure_description_mode": str(
            PaperConfig.MULTIMODAL_FIGURE_DESCRIPTION_MODE or ""
        ).strip(),
        "precomputed_figure_allow_appendix_gaps": bool(
            PaperConfig.MULTIMODAL_PRECOMPUTED_FIGURE_ALLOW_APPENDIX_GAPS
        ),
    }


def run_multimodal_pdf_generation(
    *,
    project_dir: str | Path,
) -> dict[str, Any]:
    project_path = Path(project_dir)
    if not project_path.is_absolute():
        project_path = REPO_ROOT / project_path
    status_path = project_path / "multimodal_pdf_status.json"
    source_markdown = _resolve_writeup_source_markdown(project_path)

    if not MULTIMODAL_WRITEUP_ENTRYPOINT.exists():
        status = {
            "enabled": True,
            "success": False,
            "pipeline_completed_successfully": False,
            "pdf_artifact_available": False,
            "reason": f"Missing multimodal writeup entrypoint: {MULTIMODAL_WRITEUP_ENTRYPOINT}",
            "project_dir": str(project_path),
            "pdf_path": "",
            "final_pdf_path": "",
            "pdf_outputs": {},
            **source_markdown,
            "pdf_output_source_hashes": [],
            "status_path": str(status_path),
        }
        status_path.write_text(
            json.dumps(status, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return status

    python_executable = Config.USER_PYTHON_PATH or sys.executable
    command = [
        python_executable,
        str(MULTIMODAL_WRITEUP_ENTRYPOINT),
        "--folder",
        str(project_path),
        "--model-writeup",
        PaperConfig.MULTIMODAL_MODEL_WRITEUP,
        "--model-writeup-small",
        PaperConfig.MULTIMODAL_MODEL_WRITEUP_SMALL,
        "--num-cite-rounds",
        str(PaperConfig.MULTIMODAL_NUM_CITE_ROUNDS),
        "--writeup-reflections",
        str(PaperConfig.MULTIMODAL_WRITEUP_REFLECTIONS),
        "--page-limit",
        str(PaperConfig.MULTIMODAL_PAGE_LIMIT),
        "--model-vlm",
        str(PaperConfig.MULTIMODAL_MODEL_VLM or ""),
    ]
    preserve_existing_markdown = bool(
        getattr(PaperConfig, "MULTIMODAL_PRESERVE_EXISTING_MARKDOWN", False)
    )
    if PaperConfig.MULTIMODAL_FORCE_NO_WRITING or preserve_existing_markdown:
        command.append("--no-writing")
    if preserve_existing_markdown:
        command.append("--preserve-existing-markdown")

    env = os.environ.copy()
    existing_pythonpath = str(env.get("PYTHONPATH", "") or "").strip()
    pythonpath_parts = [str(REPO_ROOT)]
    if existing_pythonpath:
        pythonpath_parts.append(existing_pythonpath)
    env["PYTHONPATH"] = os.pathsep.join(pythonpath_parts)

    attempts: list[dict[str, Any]] = []
    max_attempts = max(1, int(PaperConfig.MULTIMODAL_RETRY_ATTEMPTS))
    backoff_seconds = max(0, int(PaperConfig.MULTIMODAL_RETRY_BACKOFF_SECONDS))
    initial_pdf_snapshot = _pdf_output_snapshot(project_path)
    status: dict[str, Any] = {}
    for attempt_index in range(max_attempts):
        if attempt_index > 0:
            print(
                f"[PAPER] Retrying multimodal PDF generation "
                f"({attempt_index + 1}/{max_attempts})..."
            )
        source_markdown = _resolve_writeup_source_markdown(project_path)
        try:
            result = subprocess.run(
                command,
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=PaperConfig.MULTIMODAL_TIMEOUT_SECONDS,
                env=env,
            )
            pdf_outputs = _collect_pdf_output_summary(project_path)
            pdf_path = _find_generated_pdf(
                project_path,
                previous_snapshot=initial_pdf_snapshot,
            )
            final_pdf_path = str(pdf_outputs.get("final_pdf_path", "") or "").strip()
            if not _pdf_artifact_is_fresh(
                final_pdf_path,
                previous_snapshot=initial_pdf_snapshot,
            ):
                final_pdf_path = ""
            pipeline_completed_successfully = result.returncode == 0 and bool(pdf_path)
            current_status = {
                "enabled": True,
                "success": pipeline_completed_successfully,
                "pipeline_completed_successfully": pipeline_completed_successfully,
                "pdf_artifact_available": bool(pdf_path),
                "returncode": result.returncode,
                "command": command,
                "project_dir": str(project_path),
                "pdf_path": pdf_path,
                "no_writing": bool(
                    PaperConfig.MULTIMODAL_FORCE_NO_WRITING or preserve_existing_markdown
                ),
                "preserve_existing_markdown": preserve_existing_markdown,
                **source_markdown,
                "writeup_subflow_config": _multimodal_writeup_subflow_config_snapshot(),
                "final_pdf_path": final_pdf_path,
                "pdf_outputs": pdf_outputs,
                "pdf_output_source_hashes": _build_pdf_output_source_hashes(
                    pdf_outputs,
                    source_markdown_path=source_markdown["source_markdown_path"],
                    source_markdown_sha256=source_markdown["source_markdown_sha256"],
                    previous_snapshot=initial_pdf_snapshot,
                ),
                "pdf_artifact_origin": _pdf_artifact_kind(
                    pdf_path=pdf_path,
                    pdf_outputs=pdf_outputs,
                ),
                "pdf_artifact_generated_in_current_run": bool(pdf_path),
                "stdout_tail": _tail_text(result.stdout),
                "stderr_tail": _tail_text(result.stderr),
            }
        except Exception as exc:
            pdf_outputs = _collect_pdf_output_summary(project_path)
            pdf_path = _find_generated_pdf(
                project_path,
                previous_snapshot=initial_pdf_snapshot,
            )
            final_pdf_path = str(pdf_outputs.get("final_pdf_path", "") or "").strip()
            if not _pdf_artifact_is_fresh(
                final_pdf_path,
                previous_snapshot=initial_pdf_snapshot,
            ):
                final_pdf_path = ""
            current_status = {
                "enabled": True,
                "success": False,
                "pipeline_completed_successfully": False,
                "pdf_artifact_available": bool(pdf_path),
                "command": command,
                "project_dir": str(project_path),
                "pdf_path": pdf_path,
                "no_writing": bool(
                    PaperConfig.MULTIMODAL_FORCE_NO_WRITING or preserve_existing_markdown
                ),
                "preserve_existing_markdown": preserve_existing_markdown,
                **source_markdown,
                "writeup_subflow_config": _multimodal_writeup_subflow_config_snapshot(),
                "final_pdf_path": final_pdf_path,
                "pdf_outputs": pdf_outputs,
                "pdf_output_source_hashes": _build_pdf_output_source_hashes(
                    pdf_outputs,
                    source_markdown_path=source_markdown["source_markdown_path"],
                    source_markdown_sha256=source_markdown["source_markdown_sha256"],
                    previous_snapshot=initial_pdf_snapshot,
                ),
                "pdf_artifact_origin": _pdf_artifact_kind(
                    pdf_path=pdf_path,
                    pdf_outputs=pdf_outputs,
                ),
                "pdf_artifact_generated_in_current_run": bool(pdf_path),
                "reason": str(exc),
            }
            if isinstance(exc, subprocess.TimeoutExpired):
                stdout_value = exc.stdout if isinstance(exc.stdout, str) else exc.output
                stderr_value = exc.stderr if isinstance(exc.stderr, str) else ""
                current_status["stdout_tail"] = _tail_text(str(stdout_value or ""))
                current_status["stderr_tail"] = _tail_text(str(stderr_value or ""))
                current_status["timed_out"] = True
                current_status["timeout_seconds"] = PaperConfig.MULTIMODAL_TIMEOUT_SECONDS
            else:
                current_status["stdout_tail"] = ""
                current_status["stderr_tail"] = ""

        current_status["attempt_index"] = attempt_index + 1
        current_status["attempt_count"] = max_attempts
        if (
            not current_status.get("pipeline_completed_successfully", False)
            and current_status.get("pdf_artifact_available", False)
        ):
            current_status["recovered_pdf_without_pipeline_success"] = True
        attempts.append(current_status.copy())
        status = current_status
        if (
            current_status.get("pipeline_completed_successfully", False)
            or current_status.get("pdf_artifact_available", False)
        ):
            break
        if attempt_index + 1 < max_attempts and backoff_seconds > 0:
            time.sleep(backoff_seconds)

    status["success"] = bool(status.get("pipeline_completed_successfully", False))
    status["attempts"] = attempts
    status["attempt_count"] = len(attempts)
    status["retry_attempts_configured"] = max_attempts
    status["retry_backoff_seconds"] = backoff_seconds

    status_path.write_text(
        json.dumps(status, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    status["status_path"] = str(status_path)
    return status


def prepare_and_run_multimodal_pdf(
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
        return {
            "enabled": False,
            "success": False,
            "reason": "paper.multimodal_enabled is false",
            "project_dir": "",
            "pdf_path": "",
            "status_path": "",
            "manifest_path": "",
            "paper_path": "",
            "paper_source_mode": "",
            "final_closure_json": "",
            "experiment_materials_handoff_json": "",
            "writeup_inputs_manifest_json": "",
        }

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
    writeup_status = run_multimodal_pdf_generation(
        project_dir=project_info["project_dir"],
    )
    return {**project_info, **writeup_status}
