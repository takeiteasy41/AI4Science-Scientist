from __future__ import annotations

from pathlib import Path
from typing import Any


def _resolve_path(value: Any) -> Path:
    return Path(value).resolve()


def snapshot_allowed_tree(root: Any) -> dict[str, dict[str, Any]]:
    resolved_root = _resolve_path(root)
    try:
        root_exists = resolved_root.exists()
    except OSError:
        return {}
    if not root_exists:
        return {}
    snapshot: dict[str, dict[str, Any]] = {}
    for path in sorted(resolved_root.rglob("*")):
        try:
            is_file = path.is_file()
        except OSError:
            continue
        if not is_file:
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        relative_path = str(path.relative_to(resolved_root)).replace("\\", "/")
        snapshot[relative_path] = {
            "size": int(stat.st_size),
            "mtime_ns": int(stat.st_mtime_ns),
        }
    return snapshot


def snapshot_allowed_trees(roots: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    payload = roots if isinstance(roots, dict) else {}
    return {
        str(name): snapshot_allowed_tree(root)
        for name, root in payload.items()
        if str(name).strip()
    }


def diff_allowed_tree_snapshots(
    before: dict[str, dict[str, Any]] | None,
    after: dict[str, dict[str, Any]] | None,
) -> dict[str, list[str]]:
    before_payload = before if isinstance(before, dict) else {}
    after_payload = after if isinstance(after, dict) else {}
    before_keys = set(before_payload.keys())
    after_keys = set(after_payload.keys())
    created = sorted(after_keys - before_keys)
    deleted = sorted(before_keys - after_keys)
    updated = sorted(
        key
        for key in before_keys.intersection(after_keys)
        if before_payload.get(key) != after_payload.get(key)
    )
    unchanged = sorted(
        key
        for key in before_keys.intersection(after_keys)
        if before_payload.get(key) == after_payload.get(key)
    )
    return {
        "created": created,
        "updated": updated,
        "deleted": deleted,
        "unchanged": unchanged,
    }


def diff_allowed_tree_group_snapshots(
    before: dict[str, dict[str, dict[str, Any]]] | None,
    after: dict[str, dict[str, dict[str, Any]]] | None,
) -> dict[str, dict[str, list[str]]]:
    before_payload = before if isinstance(before, dict) else {}
    after_payload = after if isinstance(after, dict) else {}
    all_names = sorted(set(before_payload.keys()).union(after_payload.keys()))
    return {
        name: diff_allowed_tree_snapshots(
            before_payload.get(name, {}),
            after_payload.get(name, {}),
        )
        for name in all_names
    }
