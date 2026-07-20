from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core.atomic_persistence import atomic_write_json, atomic_write_text


AI4S_DATASET_REGISTRY_SCHEMA_VERSION = "ai4s_dataset_registry_v1"
AI4S_DATASET_READY_STATUS = "ready"
AI4S_DATASET_NEEDS_REFRESH_STATUS = "needs_refresh"
AI4S_DATASET_INCOMPLETE_STATUS = "incomplete_download"
AI4S_DATASET_BROKEN_STATUS = "broken"
AI4S_DATASET_DOWNLOADING_STATUS = "downloading"
AI4S_DATASET_PLACEHOLDER_STATUS = "placeholder"
AI4S_DATASET_INVALID_STATUS = "invalid"
AI4S_DATASET_ERROR_STATUS = "error"

AI4S_DATASET_UNUSABLE_STATUSES = {
    AI4S_DATASET_DOWNLOADING_STATUS,
    AI4S_DATASET_INCOMPLETE_STATUS,
    AI4S_DATASET_NEEDS_REFRESH_STATUS,
    AI4S_DATASET_BROKEN_STATUS,
    AI4S_DATASET_PLACEHOLDER_STATUS,
    AI4S_DATASET_INVALID_STATUS,
    AI4S_DATASET_ERROR_STATUS,
}

_ALLOWED_SOURCE_FAMILIES = {"local", "huggingface", "openml", "uci"}
_DEFAULT_POLICY_LABEL = "ai4s_datasets_then_hf_then_openml_then_uci"


def _resolve_project_root(project_root: Any | None = None) -> Path:
    if project_root is None:
        return Path(__file__).resolve().parents[1]
    return Path(project_root).resolve()


def build_ai4s_datasets_root(*, project_root: Any | None = None) -> Path:
    return _resolve_project_root(project_root) / "ai4s_datasets"


def build_ai4s_dataset_catalog_path(*, project_root: Any | None = None) -> Path:
    return build_ai4s_datasets_root(project_root=project_root) / "dataset_catalog.json"


def build_ai4s_dataset_readme_path(*, project_root: Any | None = None) -> Path:
    return build_ai4s_datasets_root(project_root=project_root) / "README.md"


def _utc_now_text() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _normalize_text(value: Any) -> str:
    return str(value or "").strip()


def _normalize_text_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    normalized: list[str] = []
    for item in value:
        text = _normalize_text(item)
        if text and text not in normalized:
            normalized.append(text)
    return normalized


def normalize_ai4s_dataset_status(value: Any) -> str:
    normalized = _normalize_text(value).lower()
    aliases = {
        "partial": AI4S_DATASET_INCOMPLETE_STATUS,
        "incomplete": AI4S_DATASET_INCOMPLETE_STATUS,
        "download_started": AI4S_DATASET_DOWNLOADING_STATUS,
        "started": AI4S_DATASET_DOWNLOADING_STATUS,
        "refresh": AI4S_DATASET_NEEDS_REFRESH_STATUS,
        "refresh_required": AI4S_DATASET_NEEDS_REFRESH_STATUS,
        "failed": AI4S_DATASET_BROKEN_STATUS,
    }
    normalized = aliases.get(normalized, normalized)
    if not normalized:
        return AI4S_DATASET_READY_STATUS
    if normalized in {
        AI4S_DATASET_READY_STATUS,
        AI4S_DATASET_NEEDS_REFRESH_STATUS,
        AI4S_DATASET_INCOMPLETE_STATUS,
        AI4S_DATASET_BROKEN_STATUS,
        AI4S_DATASET_DOWNLOADING_STATUS,
        AI4S_DATASET_PLACEHOLDER_STATUS,
        AI4S_DATASET_INVALID_STATUS,
        AI4S_DATASET_ERROR_STATUS,
    }:
        return normalized
    return AI4S_DATASET_READY_STATUS


def resolve_ai4s_dataset_source_family(value: Any, *, source: Any = "") -> str:
    explicit = _normalize_text(value).lower()
    if explicit in _ALLOWED_SOURCE_FAMILIES:
        return explicit
    normalized_source = _normalize_text(source).lower()
    if not normalized_source or normalized_source.startswith("local:") or "ai4s_datasets" in normalized_source:
        return "local"
    if "huggingface" in normalized_source or "hf.co" in normalized_source:
        return "huggingface"
    if "openml" in normalized_source:
        return "openml"
    if "uci" in normalized_source or "archive.ics.uci.edu" in normalized_source:
        return "uci"
    return "local"


def is_ai4s_dataset_entry_usable(entry: Any) -> bool:
    payload = entry if isinstance(entry, dict) else {}
    return normalize_ai4s_dataset_status(payload.get("status", "ready")) not in AI4S_DATASET_UNUSABLE_STATUSES


def _normalize_target_dir(value: Any) -> str:
    text = _normalize_text(value).replace("\\", "/").strip("/")
    if text in {"", "."}:
        return "."
    return text


def _normalize_relative_paths(
    values: Any,
    *,
    datasets_root: Path,
) -> list[str]:
    normalized: list[str] = []
    items = values if isinstance(values, list) else [values]
    for item in items:
        text = _normalize_text(item)
        if not text:
            continue
        candidate = Path(text)
        if candidate.is_absolute():
            resolved = candidate.resolve()
        else:
            resolved = (datasets_root / candidate).resolve()
        try:
            relative = resolved.relative_to(datasets_root.resolve())
        except ValueError as exc:
            raise ValueError(
                f"Dataset path must stay inside ai4s_datasets/: {resolved}"
            ) from exc
        relative_text = str(relative).replace("\\", "/")
        if relative_text and relative_text not in normalized:
            normalized.append(relative_text)
    return normalized


def load_ai4s_dataset_catalog_payload(
    *,
    project_root: Any | None = None,
) -> dict[str, Any]:
    catalog_path = build_ai4s_dataset_catalog_path(project_root=project_root)
    if not catalog_path.exists():
        return {
            "schema_version": AI4S_DATASET_REGISTRY_SCHEMA_VERSION,
            "datasets": [],
        }
    try:
        payload = json.loads(catalog_path.read_text(encoding="utf-8"))
    except Exception:
        return {
            "schema_version": AI4S_DATASET_REGISTRY_SCHEMA_VERSION,
            "datasets": [],
        }
    datasets = payload.get("datasets", []) if isinstance(payload, dict) else []
    if not isinstance(datasets, list):
        datasets = []
    return {
        "schema_version": AI4S_DATASET_REGISTRY_SCHEMA_VERSION,
        "datasets": [entry for entry in datasets if isinstance(entry, dict)],
    }


def load_ai4s_dataset_catalog_entries(
    *,
    project_root: Any | None = None,
) -> list[dict[str, Any]]:
    payload = load_ai4s_dataset_catalog_payload(project_root=project_root)
    return [dict(entry) for entry in payload.get("datasets", []) if isinstance(entry, dict)]


def _find_dataset_entry_index(
    entries: list[dict[str, Any]],
    *,
    dataset_name: str,
    dataset_id: str = "",
) -> int:
    normalized_name = _normalize_text(dataset_name).lower()
    normalized_id = _normalize_text(dataset_id).lower()
    for index, entry in enumerate(entries):
        if _normalize_text(entry.get("name", "")).lower() == normalized_name:
            return index
        if normalized_id and _normalize_text(entry.get("dataset_id", "")).lower() == normalized_id:
            return index
    return -1


def _normalize_entry(
    *,
    existing: dict[str, Any] | None,
    dataset_name: str,
    source: str,
    source_family: str,
    target_dir: str,
    status: str,
    description: str = "",
    modality: str = "",
    domain_tags: list[str] | None = None,
    notes: list[str] | None = None,
    size: str = "",
    dataset_id: str = "",
    resolved_paths: list[str] | None = None,
    partial_paths: list[str] | None = None,
    download_state: str = "",
    integrity_state: str = "",
    refresh_reason: str = "",
    error_message: str = "",
    success: bool = False,
) -> dict[str, Any]:
    base = dict(existing or {})
    acquisition_state = (
        dict(base.get("acquisition_state", {}))
        if isinstance(base.get("acquisition_state", {}), dict)
        else {}
    )
    previous_failure_count = int(acquisition_state.get("failure_count", 0) or 0)
    updated_at = _utc_now_text()

    base["name"] = _normalize_text(dataset_name) or _normalize_text(base.get("name", "")) or "unnamed_dataset"
    base["dataset_id"] = _normalize_text(dataset_id) or _normalize_text(base.get("dataset_id", ""))
    base["source"] = _normalize_text(source) or _normalize_text(base.get("source", ""))
    base["source_family"] = resolve_ai4s_dataset_source_family(
        source_family or base.get("source_family", ""),
        source=base["source"],
    )
    base["description"] = _normalize_text(description) or _normalize_text(base.get("description", ""))
    base["modality"] = _normalize_text(modality) or _normalize_text(base.get("modality", ""))
    base["domain_tags"] = _normalize_text_list(domain_tags if domain_tags is not None else base.get("domain_tags", []))
    base["status"] = normalize_ai4s_dataset_status(status)
    base["size"] = _normalize_text(size) or _normalize_text(base.get("size", ""))
    base["updated_at"] = updated_at
    base["resolved_paths"] = resolved_paths if resolved_paths is not None else _normalize_text_list(base.get("resolved_paths", []))
    if notes is not None:
        base["notes"] = _normalize_text_list(notes)
    elif not isinstance(base.get("notes", []), list):
        base["notes"] = []

    acquisition_state["target_dir"] = _normalize_target_dir(target_dir or acquisition_state.get("target_dir", ""))
    acquisition_state["download_state"] = _normalize_text(download_state or acquisition_state.get("download_state", ""))
    acquisition_state["integrity_state"] = _normalize_text(integrity_state or acquisition_state.get("integrity_state", ""))
    acquisition_state["partial_paths"] = partial_paths if partial_paths is not None else _normalize_text_list(acquisition_state.get("partial_paths", []))
    acquisition_state["last_attempt_at"] = updated_at
    if success:
        acquisition_state["last_success_at"] = updated_at
        acquisition_state["failure_count"] = 0
        acquisition_state["last_error"] = ""
        acquisition_state["last_failure_at"] = ""
        acquisition_state["refresh_requested_at"] = acquisition_state.get("refresh_requested_at", "")
        acquisition_state["refresh_reason"] = acquisition_state.get("refresh_reason", "")
    else:
        if error_message:
            acquisition_state["last_error"] = _normalize_text(error_message)
            acquisition_state["last_failure_at"] = updated_at
            acquisition_state["failure_count"] = previous_failure_count + 1
        else:
            acquisition_state["failure_count"] = previous_failure_count
        if refresh_reason:
            acquisition_state["refresh_requested_at"] = updated_at
            acquisition_state["refresh_reason"] = _normalize_text(refresh_reason)
    base["acquisition_state"] = acquisition_state
    return base


def _write_catalog_payload(
    payload: dict[str, Any],
    *,
    project_root: Any | None = None,
) -> None:
    catalog_path = build_ai4s_dataset_catalog_path(project_root=project_root)
    catalog_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(
        catalog_path,
        payload,
        ensure_ascii=False,
        indent=2,
    )


def refresh_ai4s_dataset_readme(
    *,
    project_root: Any | None = None,
) -> str:
    datasets_root = build_ai4s_datasets_root(project_root=project_root)
    datasets_root.mkdir(parents=True, exist_ok=True)
    catalog_entries = load_ai4s_dataset_catalog_entries(project_root=project_root)
    metadata_files = {
        build_ai4s_dataset_catalog_path(project_root=project_root).name,
        build_ai4s_dataset_readme_path(project_root=project_root).name,
    }
    root_dataset_files = sorted(
        path.name for path in datasets_root.iterdir() if path.is_file() and path.name not in metadata_files
    )
    grouped: dict[str, list[dict[str, Any]]] = {
        "local": [],
        "huggingface": [],
        "openml": [],
        "uci": [],
        "other": [],
    }
    for entry in catalog_entries:
        family = resolve_ai4s_dataset_source_family(
            entry.get("source_family", ""),
            source=entry.get("source", ""),
        )
        grouped[family if family in grouped else "other"].append(entry)

    lines = [
        "# AI4S Dataset Registry",
        "",
        "This directory is the canonical dataset workspace for AI4S experiments, validation runs, cached dataset downloads, and approved shared public backbone caches.",
        "",
        "Selection order:",
        "1. Reuse curated datasets already available under `ai4s_datasets/`.",
        "2. If local datasets are insufficient, download or cache the next candidate under `ai4s_datasets/huggingface/`.",
        "3. If HuggingFace is insufficient, fallback to `ai4s_datasets/openml/`.",
        "4. Use `ai4s_datasets/uci/` only after the earlier sources are exhausted.",
        "",
        "Recommended Directory Layout:",
        "- `ai4s_datasets/`: curated local datasets, legacy flat files, and source-agnostic shared assets.",
        "- `ai4s_datasets/huggingface/`: downloaded HuggingFace datasets or cached exports.",
        "- `ai4s_datasets/pretrained_backbones/huggingface/`: reusable public HuggingFace backbone cache (for approved shared pretrained models only, never for run-scoped experiment checkpoints).",
        "- `ai4s_datasets/openml/`: OpenML downloads and derived cache files.",
        "- `ai4s_datasets/uci/`: UCI downloads and extracted payloads.",
        "",
        "Catalog Maintenance Workflow:",
        "1. Check the current registry here before downloading anything new.",
        "2. If a new dataset is needed, follow the source priority above and store the download inside the matching subdirectory under `ai4s_datasets/`.",
        "3. Add or update the corresponding entry in `dataset_catalog.json` with source, modality, domain tags, resolved paths, and status.",
        "4. Mark incomplete or broken downloads explicitly instead of silently treating them as usable datasets.",
        "5. Refresh this README after catalog changes so the registry remains searchable by source, domain, and file layout.",
        "",
        "Current Snapshot:",
        f"- Registered catalog entries: {len(catalog_entries)}",
        f"- Dataset files currently present in root `ai4s_datasets/`: {len(root_dataset_files)}",
        f"- Preferred policy: `{_DEFAULT_POLICY_LABEL}`",
        "",
        "Key paths:",
        "- Catalog JSON: `/workspace/project/ai4s_datasets/dataset_catalog.json`",
        "- README: `/workspace/project/ai4s_datasets/README.md`",
        "",
        "## Registered Datasets",
        "",
    ]

    title_map = {
        "local": ("## Local Datasets", "Curated datasets already stored inside this workspace and preferred before any remote download."),
        "huggingface": ("## HuggingFace Cache", "Datasets cached from HuggingFace after local AI4S datasets are exhausted."),
        "openml": ("## OpenML Cache", "Datasets cached from OpenML after local and HuggingFace options are exhausted."),
        "uci": ("## UCI Cache", "Datasets cached from UCI after higher-priority sources are exhausted."),
        "other": ("## Other Sources", "Entries with uncategorized provenance."),
    }
    for family in ("local", "huggingface", "openml", "uci", "other"):
        entries = grouped.get(family, [])
        if not entries:
            continue
        title, description = title_map[family]
        lines.extend([title, "", description, ""])
        for entry in entries:
            name = _normalize_text(entry.get("name", "")) or "unnamed_dataset"
            status = normalize_ai4s_dataset_status(entry.get("status", "ready"))
            source = _normalize_text(entry.get("source", "")) or "unknown"
            modality = _normalize_text(entry.get("modality", "")) or "unspecified"
            domain_tags = _normalize_text_list(entry.get("domain_tags", []))
            description_text = _normalize_text(entry.get("description", "")) or "No description provided."
            size = _normalize_text(entry.get("size", "")) or "unknown"
            updated_at = _normalize_text(entry.get("updated_at", "")) or "unknown"
            resolved_paths = _normalize_text_list(entry.get("resolved_paths", []))
            notes = _normalize_text_list(entry.get("notes", []))
            lines.extend(
                [
                    f"### {name}",
                    f"- Status: `{status}`",
                    f"- Source: `{source}`",
                    f"- Modality: {modality}",
                    (
                        f"- Domain Tags: {', '.join(domain_tags)}"
                        if domain_tags
                        else "- Domain Tags: unspecified"
                    ),
                    f"- Description: {description_text}",
                    f"- Size: {size}",
                    f"- Updated At: {updated_at}",
                    "- Resolved Paths:",
                ]
            )
            if resolved_paths:
                lines.extend(f"  - `{path}`" for path in resolved_paths[:12])
                if len(resolved_paths) > 12:
                    lines.append(f"  - `...` ({len(resolved_paths) - 12} more entries)")
            else:
                lines.append("  - `none recorded`")
            if notes:
                lines.append("- Notes:")
                lines.extend(f"  - {note}" for note in notes)
            lines.append("")

    if not any(grouped.values()):
        lines.extend(
            [
                "No catalog entries are currently registered.",
                "",
                "Add datasets to `ai4s_datasets/`, update `dataset_catalog.json`, and keep this README in sync.",
                "",
            ]
        )

    readme_text = "\n".join(lines).rstrip() + "\n"
    readme_path = build_ai4s_dataset_readme_path(project_root=project_root)
    atomic_write_text(readme_path, readme_text, encoding="utf-8", newline="\n")
    return str(readme_path)


def _upsert_entry(
    *,
    project_root: Any | None,
    entry: dict[str, Any],
) -> dict[str, Any]:
    payload = load_ai4s_dataset_catalog_payload(project_root=project_root)
    entries = [dict(item) for item in payload.get("datasets", []) if isinstance(item, dict)]
    entry_index = _find_dataset_entry_index(
        entries,
        dataset_name=entry.get("name", ""),
        dataset_id=entry.get("dataset_id", ""),
    )
    if entry_index >= 0:
        entries[entry_index] = entry
    else:
        entries.append(entry)
    entries.sort(key=lambda item: _normalize_text(item.get("name", "")).lower())
    payload["datasets"] = entries
    _write_catalog_payload(payload, project_root=project_root)
    refresh_ai4s_dataset_readme(project_root=project_root)
    return entry


def record_ai4s_dataset_download_started(
    *,
    project_root: Any | None = None,
    dataset_name: str,
    source: str,
    source_family: str,
    target_dir: str,
    description: str = "",
    modality: str = "",
    domain_tags: list[str] | None = None,
    notes: list[str] | None = None,
    dataset_id: str = "",
) -> dict[str, Any]:
    entry = _normalize_entry(
        existing=_get_existing_entry(
            project_root=project_root,
            dataset_name=dataset_name,
            dataset_id=dataset_id,
        ),
        dataset_name=dataset_name,
        source=source,
        source_family=source_family,
        target_dir=target_dir,
        status=AI4S_DATASET_INCOMPLETE_STATUS,
        description=description,
        modality=modality,
        domain_tags=domain_tags,
        notes=notes,
        dataset_id=dataset_id,
        resolved_paths=None,
        partial_paths=[],
        download_state="started",
        integrity_state="incomplete",
    )
    return _upsert_entry(project_root=project_root, entry=entry)


def record_ai4s_dataset_download_succeeded(
    *,
    project_root: Any | None = None,
    dataset_name: str,
    source: str,
    source_family: str,
    target_dir: str,
    resolved_paths: list[Any],
    description: str = "",
    modality: str = "",
    domain_tags: list[str] | None = None,
    notes: list[str] | None = None,
    size: str = "",
    dataset_id: str = "",
) -> dict[str, Any]:
    datasets_root = build_ai4s_datasets_root(project_root=project_root)
    normalized_paths = _normalize_relative_paths(
        resolved_paths,
        datasets_root=datasets_root,
    )
    entry = _normalize_entry(
        existing=_get_existing_entry(
            project_root=project_root,
            dataset_name=dataset_name,
            dataset_id=dataset_id,
        ),
        dataset_name=dataset_name,
        source=source,
        source_family=source_family,
        target_dir=target_dir,
        status=AI4S_DATASET_READY_STATUS,
        description=description,
        modality=modality,
        domain_tags=domain_tags,
        notes=notes,
        size=size,
        dataset_id=dataset_id,
        resolved_paths=normalized_paths,
        partial_paths=[],
        download_state="completed",
        integrity_state="verified",
        success=True,
    )
    return _upsert_entry(project_root=project_root, entry=entry)


def record_ai4s_dataset_download_failed(
    *,
    project_root: Any | None = None,
    dataset_name: str,
    source: str,
    source_family: str,
    target_dir: str,
    failure_status: str,
    error_message: str,
    partial_paths: list[Any] | None = None,
    description: str = "",
    modality: str = "",
    domain_tags: list[str] | None = None,
    notes: list[str] | None = None,
    dataset_id: str = "",
) -> dict[str, Any]:
    datasets_root = build_ai4s_datasets_root(project_root=project_root)
    normalized_partial_paths = _normalize_relative_paths(
        partial_paths or [],
        datasets_root=datasets_root,
    )
    normalized_status = normalize_ai4s_dataset_status(failure_status)
    integrity_state = (
        "incomplete"
        if normalized_status == AI4S_DATASET_INCOMPLETE_STATUS
        else "broken"
    )
    entry = _normalize_entry(
        existing=_get_existing_entry(
            project_root=project_root,
            dataset_name=dataset_name,
            dataset_id=dataset_id,
        ),
        dataset_name=dataset_name,
        source=source,
        source_family=source_family,
        target_dir=target_dir,
        status=normalized_status,
        description=description,
        modality=modality,
        domain_tags=domain_tags,
        notes=notes,
        dataset_id=dataset_id,
        resolved_paths=None,
        partial_paths=normalized_partial_paths,
        download_state="failed",
        integrity_state=integrity_state,
        error_message=error_message,
    )
    return _upsert_entry(project_root=project_root, entry=entry)


def mark_ai4s_dataset_needs_refresh(
    *,
    project_root: Any | None = None,
    dataset_name: str,
    refresh_reason: str,
    dataset_id: str = "",
    notes: list[str] | None = None,
) -> dict[str, Any]:
    existing = _get_existing_entry(
        project_root=project_root,
        dataset_name=dataset_name,
        dataset_id=dataset_id,
    )
    entry = _normalize_entry(
        existing=existing,
        dataset_name=dataset_name,
        source=_normalize_text(existing.get("source", "")),
        source_family=_normalize_text(existing.get("source_family", "")),
        target_dir=_normalize_text(
            (
                existing.get("acquisition_state", {})
                if isinstance(existing.get("acquisition_state", {}), dict)
                else {}
            ).get("target_dir", "")
        ),
        status=AI4S_DATASET_NEEDS_REFRESH_STATUS,
        description=_normalize_text(existing.get("description", "")),
        modality=_normalize_text(existing.get("modality", "")),
        domain_tags=_normalize_text_list(existing.get("domain_tags", [])),
        notes=notes if notes is not None else _normalize_text_list(existing.get("notes", [])),
        dataset_id=_normalize_text(existing.get("dataset_id", "")),
        resolved_paths=_normalize_text_list(existing.get("resolved_paths", [])),
        partial_paths=[],
        download_state="refresh_requested",
        integrity_state="needs_refresh",
        refresh_reason=refresh_reason,
    )
    return _upsert_entry(project_root=project_root, entry=entry)


def _get_existing_entry(
    *,
    project_root: Any | None = None,
    dataset_name: str,
    dataset_id: str = "",
) -> dict[str, Any]:
    entries = load_ai4s_dataset_catalog_entries(project_root=project_root)
    index = _find_dataset_entry_index(
        entries,
        dataset_name=dataset_name,
        dataset_id=dataset_id,
    )
    if index < 0:
        return {}
    return dict(entries[index])
