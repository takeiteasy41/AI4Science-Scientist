from __future__ import annotations

import hashlib
import errno
import json
import os
import re
import shutil
import threading
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.atomic_persistence import atomic_write_json

from .contracts import (
    PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION,
    PAPER_STAGE_V2_COMPILE_RECORD_SCHEMA_VERSION,
    PAPER_STAGE_V2_IMPL,
    PAPER_STAGE_V2_PAGE_BUDGET_RECORD_SCHEMA_VERSION,
    PAPER_STAGE_V2_PAPER_STAGE_POLICY_SCHEMA_VERSION,
    PAPER_STAGE_V2_PDF_REVIEW_ISSUE_PACKET_SCHEMA_VERSION,
    PAPER_STAGE_V2_PDF_REVIEW_VERDICT_SCHEMA_VERSION,
    PAPER_STAGE_V2_REVIEW_BLOCKED_PATCH_CONTRACT_SCHEMA_VERSION,
    PAPER_STAGE_V2_REVIEW_BLOCKED_PATCH_RECORD_SCHEMA_VERSION,
)


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _as_text(value: Any, default: str = "") -> str:
    text = str(value or "").strip()
    return text if text else default


def _normalize_string_list(values: Any) -> list[str]:
    normalized: list[str] = []
    for value in _as_list(values):
        text = _as_text(value)
        if text and text not in normalized:
            normalized.append(text)
    return normalized


def _normalize_int_list(values: Any) -> list[int]:
    normalized: list[int] = []
    for value in _as_list(values):
        try:
            number = int(value)
        except Exception:
            continue
        if number > 0 and number not in normalized:
            normalized.append(number)
    return normalized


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


def _sha256_path(path: Path) -> str:
    if path.is_file():
        return _sha256_file(path)
    if not path.is_dir():
        return ""
    digest = hashlib.sha256()
    try:
        rows = sorted(path.rglob("*"), key=lambda item: item.relative_to(path).as_posix())
        for item in rows:
            relative_path = item.relative_to(path).as_posix()
            if item.is_dir():
                digest.update(f"directory\0{relative_path}\0".encode("utf-8"))
                continue
            if not item.is_file():
                return ""
            file_sha256 = _sha256_file(item)
            if not file_sha256:
                return ""
            digest.update(f"file\0{relative_path}\0{file_sha256}\0".encode("utf-8"))
    except Exception:
        return ""
    return digest.hexdigest()


def _cleanup_output(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        return
    except OSError:
        return


def _utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


_PAGE_FIT_TRANSACTION_PATH_KEYS = (
    "paper_path",
    "paper_tex_path",
    "paper_codex_v2_raw_path",
    "paper_codex_v2_path",
    "paper_codex_v2_grounding_path",
    "promote_record_path",
    "compile_record_path",
    "pdf_path",
    "page_budget_record_path",
    "citation_verification_bundle_path",
    "citation_verification_verdict_path",
    "citation_rebalance_plan_path",
    "content_review_full_bundle_path",
    "content_review_bundle_path",
    "content_review_verdict_path",
    "content_review_issue_packet_path",
    "content_review_patch_contract_path",
    "promote_bundle_path",
    "compile_bundle_path",
    "page_budget_bundle_path",
    "light_content_review_bundle_path",
    "light_content_review_verdict_path",
    "light_content_review_issue_packet_path",
    "render_capture_bundle_path",
    "render_manifest_path",
    "page_index_path",
    "render_page_images_dir",
    "pdf_review_bundle_path",
    "pdf_review_verdict_path",
    "pdf_review_issue_packet_path",
    "review_blocked_patch_bundle_path",
    "review_blocked_patch_record_path",
    "review_blocked_patch_contract_path",
    "writer_normalization_bundle_path",
    "writer_normalization_record_path",
    "writer_normalization_preview_tex_path",
    "codex_writer_output_path",
    "codex_writer_status_path",
    "codex_writer_prompt_path",
)


def _page_fit_transaction_root(paths: dict[str, Path]) -> Path:
    audit_dir = Path(
        paths.get(
            "audit_dir",
            Path(paths["page_budget_record_path"]).resolve().parent / "audit",
        )
    ).resolve()
    return audit_dir / "page_fit_revisions"


_PAGE_FIT_LOCAL_LOCKS: dict[str, threading.Lock] = {}
_PAGE_FIT_LOCAL_LOCKS_GUARD = threading.Lock()


@contextmanager
def _page_fit_session_guard(*, paths: dict[str, Path]):
    try:
        root = _page_fit_transaction_root(paths)
        root.mkdir(parents=True, exist_ok=True)
        lock_path = (root / ".page_fit_session.lock").resolve()
    except OSError as exc:
        raise RuntimeError("page_fit_revision_session_lock_unavailable") from exc
    lock_key = str(lock_path)
    with _PAGE_FIT_LOCAL_LOCKS_GUARD:
        local_lock = _PAGE_FIT_LOCAL_LOCKS.setdefault(lock_key, threading.Lock())
    if not local_lock.acquire(blocking=False):
        raise RuntimeError("page_fit_revision_concurrent_session")

    lock_handle = None
    try:
        try:
            lock_handle = lock_path.open("a+b")
            lock_handle.seek(0, os.SEEK_END)
            if lock_handle.tell() == 0:
                lock_handle.write(b"\0")
                lock_handle.flush()
            lock_handle.seek(0)
        except OSError as exc:
            raise RuntimeError("page_fit_revision_session_lock_unavailable") from exc
        try:
            if os.name == "nt":
                import msvcrt
            else:
                import fcntl
        except ImportError as exc:
            raise RuntimeError("page_fit_revision_session_lock_unavailable") from exc
        try:
            if os.name == "nt":
                msvcrt.locking(lock_handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if _page_fit_lock_error_is_contention(exc):
                raise RuntimeError("page_fit_revision_concurrent_session") from exc
            raise RuntimeError("page_fit_revision_session_lock_unavailable") from exc
        yield
    finally:
        try:
            if lock_handle is not None:
                lock_handle.close()
        finally:
            local_lock.release()


def _page_fit_lock_error_is_contention(
    exc: OSError,
    *,
    platform_name: str | None = None,
) -> bool:
    active_platform = platform_name or os.name
    return getattr(exc, "errno", None) in {errno.EACCES, errno.EAGAIN} or (
        active_platform == "nt" and getattr(exc, "winerror", None) in {32, 33}
    )


def _assert_transaction_target_safe(path: Path, *, project_dir: Path) -> None:
    try:
        path.resolve().relative_to(project_dir.resolve())
    except Exception as exc:
        raise RuntimeError("page_fit_transaction_target_outside_project") from exc


def _create_page_fit_checkpoint(
    *,
    paths: dict[str, Path],
    round_index: int,
    transaction_scope: str,
    page_fit_feedback: dict[str, Any] | None = None,
) -> dict[str, Any]:
    root = _page_fit_transaction_root(paths)
    root.mkdir(parents=True, exist_ok=True)
    safe_scope = re.sub(r"[^a-z0-9_]+", "_", str(transaction_scope or "review").lower())
    checkpoint_dir = root / f"{safe_scope}_round_{int(round_index):02d}"
    suffix = 1
    while checkpoint_dir.exists():
        checkpoint_dir = root / f"{safe_scope}_round_{int(round_index):02d}_{suffix:02d}"
        suffix += 1
    snapshot_dir = checkpoint_dir / "snapshot"
    snapshot_dir.mkdir(parents=True, exist_ok=False)
    project_dir = Path(
        paths.get("project_dir", Path(paths["page_budget_record_path"]).resolve().parents[1])
    ).resolve()
    entries: list[dict[str, Any]] = []
    targets: list[tuple[str, Path]] = [
        (key, Path(paths[key]))
        for key in _PAGE_FIT_TRANSACTION_PATH_KEYS
        if paths.get(key) is not None
    ]
    if paths.get("project_dir") is not None:
        project_path = Path(paths["project_dir"])
        targets.extend(
            [
                ("references_bib_path", project_path / "references.bib"),
                (
                    "generated_crop_dir",
                    project_path / "figures" / "_paper_stage_v2_crops",
                ),
            ]
        )
    for key, raw_path in targets:
        target = Path(raw_path).resolve()
        _assert_transaction_target_safe(target, project_dir=project_dir)
        existed = target.exists()
        entry = {
            "key": key,
            "path": str(target),
            "existed": bool(existed),
            "kind": "directory" if target.is_dir() else "file",
        }
        if existed:
            relative_name = f"{len(entries):04d}_{target.name}"
            snapshot_path = snapshot_dir / relative_name
            if target.is_dir():
                shutil.copytree(target, snapshot_path)
            else:
                snapshot_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(target, snapshot_path)
            entry["snapshot_path"] = str(snapshot_path)
            entry["sha256"] = _sha256_path(target)
        entries.append(entry)
    transaction_path = checkpoint_dir / "transaction.json"
    payload = {
        "schema_version": "paper_stage_v2_page_fit_transaction_v1",
        "round_index": int(round_index),
        "transaction_scope": safe_scope,
        "status": "prepared",
        "phase": "prepared",
        "writer_revision_attempted": False,
        "page_fit_feedback": dict(page_fit_feedback or {}),
        "checkpoint_dir": str(checkpoint_dir),
        "entries": entries,
        "created_at": _utc_now_iso(),
    }
    atomic_write_json(transaction_path, payload, ensure_ascii=False, indent=2)
    return {"checkpoint_dir": checkpoint_dir, "transaction_path": transaction_path, "payload": payload}


def _restore_page_fit_checkpoint(checkpoint: dict[str, Any], *, paths: dict[str, Path]) -> None:
    payload = _as_dict(checkpoint.get("payload", {}))
    project_dir = Path(
        paths.get("project_dir", Path(paths["page_budget_record_path"]).resolve().parents[1])
    ).resolve()
    for entry in _as_list(payload.get("entries", [])):
        if not isinstance(entry, dict):
            continue
        target = Path(_as_text(entry.get("path", ""))).resolve()
        _assert_transaction_target_safe(target, project_dir=project_dir)
        existed = bool(entry.get("existed", False))
        if existed:
            snapshot_path = Path(_as_text(entry.get("snapshot_path", ""))).resolve()
            if not snapshot_path.exists():
                raise RuntimeError("page_fit_transaction_snapshot_missing")
            if target.is_dir():
                shutil.rmtree(target)
            elif target.exists():
                target.unlink()
            target.parent.mkdir(parents=True, exist_ok=True)
            if str(entry.get("kind", "file")) == "directory":
                shutil.copytree(snapshot_path, target)
            else:
                shutil.copy2(snapshot_path, target)
        else:
            if target.is_dir():
                shutil.rmtree(target)
            elif target.exists():
                target.unlink()
    for entry in _as_list(payload.get("entries", [])):
        if not isinstance(entry, dict):
            continue
        target = Path(_as_text(entry.get("path", ""))).resolve()
        _assert_transaction_target_safe(target, project_dir=project_dir)
        key = _as_text(entry.get("key", ""), default=target.name)
        if not bool(entry.get("existed", False)):
            if target.exists():
                raise RuntimeError(
                    f"page_fit_transaction_restore_unexpected_target:{key}"
                )
            continue
        if not target.exists():
            raise RuntimeError(f"page_fit_transaction_restore_target_missing:{key}")
        expected_kind = _as_text(entry.get("kind", "file"), default="file")
        actual_kind = "directory" if target.is_dir() else "file"
        if actual_kind != expected_kind:
            raise RuntimeError(f"page_fit_transaction_restore_kind_mismatch:{key}")
        expected_sha256 = _as_text(entry.get("sha256", ""))
        actual_sha256 = _sha256_path(target)
        if not expected_sha256 or actual_sha256 != expected_sha256:
            raise RuntimeError(f"page_fit_transaction_restore_sha_mismatch:{key}")


def _run_page_fit_revision_transaction(
    *,
    paths: dict[str, Path],
    round_index: int,
    page_fit_feedback: dict[str, Any],
    stop_after_page_budget: bool = False,
    transaction_scope: str = "review",
    revision_round_count: int | None = None,
    revision_round_records: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    checkpoint = _create_page_fit_checkpoint(
        paths=paths,
        round_index=round_index,
        transaction_scope=transaction_scope,
        page_fit_feedback=page_fit_feedback,
    )
    payload = checkpoint["payload"]
    transaction_path = checkpoint["transaction_path"]
    try:
        from .codex_draft import run_codex_page_fit_revision

        payload["phase"] = "writer_revision"
        payload["writer_revision_attempted"] = True
        try:
            atomic_write_json(transaction_path, payload, ensure_ascii=False, indent=2)
        except Exception:
            payload["writer_revision_attempted"] = False
            raise
        writer_revision = run_codex_page_fit_revision(
            paths=paths,
            page_fit_feedback=page_fit_feedback,
        )
        writer_revision_self_check = _as_dict(
            writer_revision.get("page_fit_revision_self_check", {})
        )
        if writer_revision_self_check:
            payload["writer_revision_self_check"] = writer_revision_self_check
        payload["phase"] = "downstream_revalidation"
        atomic_write_json(transaction_path, payload, ensure_ascii=False, indent=2)
        if stop_after_page_budget:
            downstream = _rerun_page_fit_downstream(
                paths=paths,
                stop_after_page_budget=True,
                page_fit_revision_history={
                    "round_count": int(revision_round_count or 0),
                    "round_records": list(revision_round_records or []),
                },
            )
        else:
            downstream = _rerun_page_fit_downstream(
                paths=paths,
                page_fit_revision_history={
                    "round_count": int(revision_round_count or 0),
                    "round_records": list(revision_round_records or []),
                },
            )
    except Exception as exc:
        failed_self_check = _as_dict(
            getattr(exc, "page_fit_revision_self_check", {})
        )
        if failed_self_check:
            payload["writer_revision_self_check"] = failed_self_check
        _rollback_page_fit_checkpoint(checkpoint, paths=paths, cause=exc)
        raise
    payload["status"] = "committed"
    payload["phase"] = "committed"
    payload["downstream_status"] = _as_text(downstream.get("status", ""))
    payload["committed_at"] = _utc_now_iso()
    atomic_write_json(transaction_path, payload, ensure_ascii=False, indent=2)
    return downstream


def _normalized_path(path: Path) -> str:
    return str(path.resolve())


def _require_canonical_path(
    *,
    actual_path: Path,
    expected_path: Path,
    error_code: str,
) -> None:
    if _normalized_path(actual_path) != _normalized_path(expected_path):
        raise RuntimeError(error_code)


def _required_json(
    *,
    path: Path,
    label: str,
    expected_schema_version: str,
) -> dict[str, Any]:
    payload = _read_json(path)
    if not payload:
        raise RuntimeError(f"review_blocked_patch_missing_or_invalid_input:{label}")
    if _as_text(payload.get("schema_version", "")) != expected_schema_version:
        raise RuntimeError(
            "review_blocked_patch_schema_mismatch:"
            + f"{label}:{_as_text(payload.get('schema_version', '')) or 'missing'}"
        )
    return payload


def _required_bundle(path: Path) -> dict[str, Any]:
    payload = _read_json(path)
    if not payload:
        raise RuntimeError(
            f"review_blocked_patch_missing_or_invalid_bundle:{path.name}"
        )
    if _as_text(payload.get("schema_version", "")) != PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION:
        raise RuntimeError(
            "review_blocked_patch_bundle_schema_mismatch:"
            + (_as_text(payload.get("schema_version", "")) or "missing")
        )
    return payload


def _pdf_review_bundle_payload(path: Path) -> dict[str, Any]:
    payload = _required_bundle(path)
    if _as_text(payload.get("subflow_id", "")) != "pdf_review":
        raise RuntimeError("review_blocked_patch_missing_or_invalid_input:pdf_review_bundle")
    return payload


def _matching_path_pair(
    *,
    left_value: Any,
    right_value: Any,
    error_code: str,
) -> Path:
    left_text = _as_text(left_value)
    right_text = _as_text(right_value)
    if not left_text or not right_text:
        raise RuntimeError(error_code)
    left_path = Path(left_text)
    right_path = Path(right_text)
    if _normalized_path(left_path) != _normalized_path(right_path):
        raise RuntimeError(error_code)
    return left_path


def _matching_text_pair(
    *,
    left_value: Any,
    right_value: Any,
    error_code: str,
) -> str:
    left_text = _as_text(left_value)
    right_text = _as_text(right_value)
    if not left_text or not right_text or left_text != right_text:
        raise RuntimeError(error_code)
    return left_text


def cleanup_review_blocked_patch_outputs(*, paths: dict[str, Path]) -> None:
    for output_path in (
        Path(paths["review_blocked_patch_record_path"]),
        Path(paths["review_blocked_patch_contract_path"]),
    ):
        _cleanup_output(output_path)
        if output_path.exists():
            raise RuntimeError(
                "review_blocked_patch_cleanup_failed_stale_output:" + output_path.name
            )


def build_review_blocked_patch_bundle(*, paths: dict[str, Path]) -> dict[str, Any]:
    required_inputs = [
        ("pdf_review_bundle", Path(paths["pdf_review_bundle_path"])),
        ("pdf_review_verdict", Path(paths["pdf_review_verdict_path"])),
        ("pdf_review_issue_packet", Path(paths["pdf_review_issue_packet_path"])),
        ("compile_record", Path(paths["compile_record_path"])),
        ("page_budget_record", Path(paths["page_budget_record_path"])),
        ("paper_stage_policy", Path(paths["paper_stage_policy_path"])),
        ("paper_markdown", Path(paths["paper_path"])),
    ]
    missing_inputs = [label for label, path in required_inputs if not path.exists()]
    if missing_inputs:
        raise RuntimeError(
            "review_blocked_patch_missing_required_inputs:" + ",".join(missing_inputs)
        )

    pdf_review_bundle_path = Path(paths["pdf_review_bundle_path"]).resolve()
    verdict_path = Path(paths["pdf_review_verdict_path"]).resolve()
    issue_packet_path = Path(paths["pdf_review_issue_packet_path"]).resolve()
    compile_record_path = Path(paths["compile_record_path"]).resolve()
    page_budget_record_path = Path(paths["page_budget_record_path"]).resolve()
    paper_stage_policy_path = Path(paths["paper_stage_policy_path"]).resolve()
    paper_path = Path(paths["paper_path"]).resolve()
    _pdf_review_bundle_payload(pdf_review_bundle_path)
    _required_json(
        path=verdict_path,
        label="pdf_review_verdict",
        expected_schema_version=PAPER_STAGE_V2_PDF_REVIEW_VERDICT_SCHEMA_VERSION,
    )
    _required_json(
        path=issue_packet_path,
        label="pdf_review_issue_packet",
        expected_schema_version=PAPER_STAGE_V2_PDF_REVIEW_ISSUE_PACKET_SCHEMA_VERSION,
    )
    _required_json(
        path=compile_record_path,
        label="compile_record",
        expected_schema_version=PAPER_STAGE_V2_COMPILE_RECORD_SCHEMA_VERSION,
    )
    _required_json(
        path=page_budget_record_path,
        label="page_budget_record",
        expected_schema_version=PAPER_STAGE_V2_PAGE_BUDGET_RECORD_SCHEMA_VERSION,
    )
    _required_json(
        path=paper_stage_policy_path,
        label="paper_stage_policy",
        expected_schema_version=PAPER_STAGE_V2_PAPER_STAGE_POLICY_SCHEMA_VERSION,
    )
    paper_sha256 = _sha256_file(paper_path)
    if not paper_sha256:
        raise RuntimeError("review_blocked_patch_missing_or_invalid_input:paper_markdown")

    return {
        "schema_version": PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "subflow_id": "review_blocked_patch_loop",
        "display_name": "review-blocked patch loop",
        "bundle_path": str(Path(paths["review_blocked_patch_bundle_path"]).resolve()),
        "status_file": str(Path(paths["subflows_path"]).resolve()),
        "implemented": True,
        "input_dependencies": [
            "pdf_review_bundle.json",
            "pdf_review_verdict.json",
            "pdf_review_issue_packet.json",
            "paper_stage_v2/compile_record.json",
            "paper_stage_v2/page_budget_record.json",
            "paper_stage_v2/inputs/paper_stage_policy.json",
            "paper.md",
        ],
        "expected_outputs": [
            "review_blocked_patch_record.json",
        ],
        "conditional_expected_outputs": [
            "review_blocked_patch_contract.json",
        ],
        "pdf_review_bundle_path": str(pdf_review_bundle_path),
        "pdf_review_bundle_sha256": _sha256_file(pdf_review_bundle_path),
        "review_verdict_path": str(verdict_path),
        "review_verdict_sha256": _sha256_file(verdict_path),
        "review_issue_packet_path": str(issue_packet_path),
        "review_issue_packet_sha256": _sha256_file(issue_packet_path),
        "compile_record_path": str(compile_record_path),
        "compile_record_sha256": _sha256_file(compile_record_path),
        "page_budget_record_path": str(page_budget_record_path),
        "page_budget_record_sha256": _sha256_file(page_budget_record_path),
        "paper_stage_policy_path": str(paper_stage_policy_path),
        "paper_stage_policy_sha256": _sha256_file(paper_stage_policy_path),
        "paper_path": str(paper_path),
        "paper_sha256": paper_sha256,
        "review_blocked_patch_record_output_path": str(
            Path(paths["review_blocked_patch_record_path"]).resolve()
        ),
        "review_blocked_patch_contract_output_path": str(
            Path(paths["review_blocked_patch_contract_path"]).resolve()
        ),
        "visible_input_paths": [
            str(pdf_review_bundle_path),
            str(verdict_path),
            str(issue_packet_path),
            str(compile_record_path),
            str(page_budget_record_path),
            str(paper_stage_policy_path),
            str(paper_path),
        ],
        "visible_output_paths": [
            str(Path(paths["review_blocked_patch_record_path"]).resolve()),
            str(Path(paths["review_blocked_patch_contract_path"]).resolve()),
        ],
        "notes": [
            "Review-blocked patch planning consumes frozen pdf_review_bundle.json plus PDF review verdict/issue outputs, compile_record.json, page_budget_record.json, paper_stage_policy.json, and canonical paper.md.",
            "Main-text density issues may trigger a bounded whole-paper Codex revision followed by full canonical revalidation; all other residual PDF issues are packaged as patch-request-only work.",
        ],
    }


def materialize_review_blocked_patch_bundle(*, paths: dict[str, Path]) -> dict[str, Any]:
    bundle_payload = build_review_blocked_patch_bundle(paths=paths)
    atomic_write_json(
        Path(paths["review_blocked_patch_bundle_path"]),
        bundle_payload,
        ensure_ascii=False,
        indent=2,
    )
    return bundle_payload


def _bundle_payload(path: Path) -> dict[str, Any]:
    payload = _required_bundle(path)
    if _as_text(payload.get("subflow_id", "")) != "review_blocked_patch_loop":
        raise RuntimeError(
            "review_blocked_patch_missing_or_invalid_bundle:" + path.name
        )
    return payload


def _normalize_anchor_hints(values: Any) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for row in _as_list(values):
        if not isinstance(row, dict):
            continue
        normalized.append(
            {
                "page_number": int(row.get("page_number", 0) or 0),
                "classification": _as_text(row.get("classification", "")).lower(),
                "first_nonempty_line": _as_text(row.get("first_nonempty_line", "")),
                "section_markers": _normalize_string_list(
                    row.get("section_markers", [])
                ),
            }
        )
    return normalized


def _normalize_blocking_issue(issue: dict[str, Any]) -> dict[str, Any]:
    return {
        "issue_id": _as_text(issue.get("issue_id", "")),
        "severity": _as_text(issue.get("severity", "")).lower(),
        "category": _as_text(issue.get("category", "")).lower(),
        "title": _as_text(issue.get("title", "")),
        "detail": _as_text(issue.get("detail", "")),
        "required_action": _as_text(issue.get("required_action", "")),
        "page_numbers": _normalize_int_list(issue.get("page_numbers", [])),
        "image_paths": _normalize_string_list(issue.get("image_paths", [])),
        "anchor_hints": _normalize_anchor_hints(issue.get("anchor_hints", [])),
        "diagnostics": _as_dict(issue.get("diagnostics", {})),
    }


def _page_fit_feedback_from_issue(
    issue: dict[str, Any],
    *,
    round_index: int,
) -> dict[str, Any]:
    diagnostics = _as_dict(issue.get("diagnostics", {}))
    geometry = _as_dict(diagnostics.get("page_fit_geometry", {}))
    return {
        "feedback_source": "pdf_review",
        "round_index": int(round_index),
        "issue_id": _as_text(issue.get("issue_id", "")),
        "required_action": _as_text(issue.get("required_action", "")),
        "detail": _as_text(issue.get("detail", "")),
        "page_numbers": _normalize_int_list(issue.get("page_numbers", [])),
        "page_fit_geometry": geometry,
        "estimated_word_delta": int(geometry.get("estimated_word_delta", 0) or 0),
    }


def _page_budget_fit_feedback(
    *,
    paths: dict[str, Path],
    round_index: int,
) -> dict[str, Any]:
    record = _read_json(Path(paths["page_budget_record_path"]))
    target = int(record.get("main_text_page_target", 0) or 0)
    actual = int(record.get("actual_main_page_count", 0) or 0)
    shortfall = max(0, int(record.get("shortfall_pages", 0) or 0))
    overflow = max(0, int(record.get("overflow_pages", 0) or 0))
    blocked_reason = _as_text(record.get("blocked_reason", ""))
    limitations_boundary_reason = _as_text(
        record.get("limitations_boundary_reason", "")
    )
    limitations_overflow_pages = _normalize_int_list(
        record.get("limitations_overflow_page_numbers", [])
    )
    estimated_word_delta = shortfall * 760
    overflow_word_count = 0
    count_page_numbers = set(range(target + 1, actual + 1))
    if blocked_reason == "limitations_boundary_not_restored":
        count_page_numbers.update(limitations_overflow_pages)
    if overflow > 0 or count_page_numbers:
        estimated_word_delta = -(overflow * 760)
        if Path(paths["pdf_path"]).exists():
            from .pdf_review import (
                _extract_pdf_text_block_diagnostics,
                _split_main_text_blocks_before_backmatter,
                _terminal_page_text_blocks,
            )

            diagnostics = _extract_pdf_text_block_diagnostics(Path(paths["pdf_path"]))
            backmatter_started = False
            diagnostics_available = bool(diagnostics)
            scan_end_page = max(
                [target, actual, *count_page_numbers],
            )
            for page_number in range(max(1, target), scan_end_page + 1):
                if backmatter_started:
                    break
                page_diagnostics = _as_dict(diagnostics.get(page_number, {}))
                page_width = float(page_diagnostics.get("page_width", 0.0) or 0.0)
                page_blocks = _terminal_page_text_blocks(page_diagnostics)
                main_blocks, boundary_found = _split_main_text_blocks_before_backmatter(
                    page_blocks,
                    page_width=page_width,
                )
                if page_number in count_page_numbers:
                    for block in main_blocks:
                        overflow_word_count += max(
                            0,
                            int(block.get("word_count", 0) or 0),
                        )
                backmatter_started = boundary_found
            if overflow_word_count > 0:
                estimated_word_delta = -max(80, overflow_word_count)
            elif diagnostics_available:
                estimated_word_delta = 0
    return {
        "feedback_source": "page_budget",
        "round_index": int(round_index),
        "issue_id": "page_budget_main_text_mismatch",
        "required_action": "rebalance_main_text_density",
        "detail": (
            "The recompiled paper does not yet satisfy the Limitations/back-matter "
            "ordering boundary. Rebalance evidence-grounded content across the whole "
            "paper, keep Limitations concise, and preserve explicit References/Appendix "
            "headings."
            if blocked_reason == "limitations_boundary_not_restored"
            else (
                "The recompiled paper does not yet satisfy the exact main-text page boundary. "
                "Use the signed word delta as a first revision estimate and remeasure after compilation."
            )
        ),
        "page_fit_geometry": {
            "main_text_page_target": target,
            "actual_main_page_count": actual,
            "shortfall_pages": shortfall,
            "overflow_pages": overflow,
            "overflow_page_word_count": overflow_word_count,
            "blocked_reason": blocked_reason,
            "limitations_boundary_reason": limitations_boundary_reason,
            "limitations_overflow_page_numbers": limitations_overflow_pages,
        },
        "estimated_word_delta": estimated_word_delta,
    }


def _rerun_page_fit_downstream(
    *,
    paths: dict[str, Path],
    stop_after_page_budget: bool = False,
    page_fit_revision_history: dict[str, Any] | None = None,
) -> dict[str, Any]:
    from .citation_verification import run_citation_verification_rebalance
    from .compile import materialize_compile_bundle, run_writeup_compile
    from .content_review import run_content_review_full, run_content_review_patch_loop
    from .light_content_review import (
        materialize_light_content_review_bundle,
        run_light_content_review,
    )
    from .page_budget import materialize_page_budget_bundle, run_page_budget_adjustment_loop
    from .pdf_review import materialize_pdf_review_bundle, run_pdf_review
    from .promote import run_promote
    from .render_capture import materialize_render_capture_bundle, run_render_capture

    revalidated_subflows: dict[str, dict[str, Any]] = {}

    def _record(subflow_id: str, result: dict[str, Any], *, started_at: str) -> None:
        revalidated_subflows[subflow_id] = {
            "status": "completed",
            "inputs_ready": True,
            "outputs_present": bool(_as_list(result.get("output_files", []))),
            "output_files": _normalize_string_list(result.get("output_files", [])),
            "started_at": started_at,
            "finished_at": _utc_now_iso(),
            "notes": ["Revalidated by the whole-paper page-fit transaction."],
        }

    started_at = _utc_now_iso()
    citation_result = run_citation_verification_rebalance(paths=paths)
    if (
        _as_text(citation_result.get("review_verdict", "")) != "pass"
        or int(citation_result.get("blocking_issue_count", 0) or 0) > 0
    ):
        raise RuntimeError("page_fit_revision_citation_verification_blocked")
    _record("citation_verification_rebalance", citation_result, started_at=started_at)

    started_at = _utc_now_iso()
    full_review = run_content_review_full(paths=paths)
    if not bool(full_review.get("completion_contract_satisfied", False)):
        raise RuntimeError("page_fit_revision_content_review_incomplete")
    _record("content_review_full", full_review, started_at=started_at)
    started_at = _utc_now_iso()
    content_patch = run_content_review_patch_loop(paths=paths)
    if _as_text(content_patch.get("review_verdict", "")) != "pass":
        raise RuntimeError(
            "page_fit_revision_content_review_blocked:"
            + _as_text(content_patch.get("blocked_reason", ""), default="revise")
        )
    _record("content_review_patch_loop", content_patch, started_at=started_at)

    if int(content_patch.get("rounds_attempted", 0) or 0) > 0:
        started_at = _utc_now_iso()
        citation_result = run_citation_verification_rebalance(paths=paths)
        if (
            _as_text(citation_result.get("review_verdict", "")) != "pass"
            or int(citation_result.get("blocking_issue_count", 0) or 0) > 0
        ):
            raise RuntimeError("page_fit_revision_citation_verification_blocked")
        _record("citation_verification_rebalance", citation_result, started_at=started_at)

    started_at = _utc_now_iso()
    promote_result = run_promote(paths=paths)
    if not bool(promote_result.get("completion_contract_satisfied", False)):
        raise RuntimeError(
            "page_fit_revision_promote_incomplete:"
            + _as_text(
                promote_result.get("blocked_reason", ""),
                default="completion_contract_unsatisfied",
            )
        )
    _record("promote", promote_result, started_at=started_at)

    started_at = _utc_now_iso()
    materialize_compile_bundle(paths=paths)
    compile_result = run_writeup_compile(paths=paths)
    if not bool(compile_result.get("completion_contract_satisfied", False)):
        raise RuntimeError("page_fit_revision_compile_incomplete")
    _record("writeup_compile", compile_result, started_at=started_at)

    started_at = _utc_now_iso()
    materialize_page_budget_bundle(paths=paths)
    page_budget_result = run_page_budget_adjustment_loop(paths=paths)
    if isinstance(page_fit_revision_history, dict):
        _persist_page_fit_revision_history(
            paths=paths,
            round_count=int(page_fit_revision_history.get("round_count", 0) or 0),
            round_records=[
                row
                for row in _as_list(page_fit_revision_history.get("round_records", []))
                if isinstance(row, dict)
            ],
        )
    if _as_text(page_budget_result.get("page_budget_status", "")) != "completed":
        return {
            "status": "page_budget_blocked",
            "page_budget_result": page_budget_result,
            "revalidated_subflows": revalidated_subflows,
        }
    _record("page_budget_adjustment_loop", page_budget_result, started_at=started_at)
    if stop_after_page_budget:
        return {
            "status": "page_budget_completed",
            "page_budget_result": page_budget_result,
            "revalidated_subflows": revalidated_subflows,
        }

    started_at = _utc_now_iso()
    materialize_light_content_review_bundle(paths=paths)
    light_review_result = run_light_content_review(paths=paths)
    if _as_text(light_review_result.get("review_verdict", "")) != "pass":
        raise RuntimeError("page_fit_revision_light_content_review_blocked")
    _record("light_content_review", light_review_result, started_at=started_at)

    started_at = _utc_now_iso()
    materialize_render_capture_bundle(paths=paths)
    render_result = run_render_capture(paths=paths)
    if not bool(render_result.get("completion_contract_satisfied", False)):
        raise RuntimeError("page_fit_revision_render_capture_incomplete")
    _record("render_capture", render_result, started_at=started_at)

    started_at = _utc_now_iso()
    materialize_pdf_review_bundle(paths=paths)
    pdf_review_result = run_pdf_review(paths=paths)
    if not bool(pdf_review_result.get("completion_contract_satisfied", False)):
        raise RuntimeError("page_fit_revision_pdf_review_incomplete")
    _record("pdf_review", pdf_review_result, started_at=started_at)
    return {
        "status": "reviewed",
        "page_budget_result": page_budget_result,
        "pdf_review_result": pdf_review_result,
        "revalidated_subflows": revalidated_subflows,
    }


def _page_fit_revision_attempt_ledger(
    *,
    paths: dict[str, Path],
) -> list[dict[str, Any]]:
    root = _page_fit_transaction_root(paths)
    if not root.exists():
        return []
    attempts: list[dict[str, Any]] = []
    for transaction_path in sorted(root.glob("*/transaction.json")):
        payload = _read_json(transaction_path)
        if not payload:
            raise RuntimeError(
                f"page_fit_revision_transaction_audit_invalid:{transaction_path}"
            )
        if _as_text(payload.get("transaction_scope", "")) not in {
            "page_budget",
            "review",
        }:
            continue
        phase = _as_text(payload.get("phase", ""), default="prepared")
        status = _as_text(payload.get("status", ""), default="prepared")
        attempted = payload.get("writer_revision_attempted")
        if attempted is False:
            continue
        if attempted is None and phase == "prepared" and status == "prepared":
            continue
        attempts.append(
            {
                "transaction_path": str(transaction_path.resolve()),
                "round_index": int(payload.get("round_index", 0) or 0),
                "transaction_scope": _as_text(payload.get("transaction_scope", "")),
                "status": status,
                "phase": phase,
                "created_at": _as_text(payload.get("created_at", "")),
            }
        )
    attempts.sort(
        key=lambda row: (
            _as_text(row.get("created_at", "")),
            int(row.get("round_index", 0) or 0),
            _as_text(row.get("transaction_path", "")),
        )
    )
    return attempts


def _page_fit_revision_budget_state(
    *,
    paths: dict[str, Path],
    max_rounds: int,
    page_budget_record: dict[str, Any] | None = None,
) -> dict[str, Any]:
    record = dict(page_budget_record or {})
    try:
        recorded_rounds = int(record.get("content_revision_round_count", 0) or 0)
    except Exception as exc:
        raise RuntimeError("page_fit_revision_invalid_prior_revision_round_count") from exc
    if recorded_rounds < 0 or recorded_rounds > max_rounds:
        raise RuntimeError("page_fit_revision_prior_revision_round_count_out_of_range")
    attempts = _page_fit_revision_attempt_ledger(paths=paths)
    consumed_rounds = max(recorded_rounds, len(attempts))
    highest_round_index = max(
        [recorded_rounds, *[int(row.get("round_index", 0) or 0) for row in attempts]],
        default=0,
    )
    return {
        "attempts": attempts,
        "recorded_rounds": recorded_rounds,
        "consumed_rounds": consumed_rounds,
        "remaining_rounds": max(0, max_rounds - consumed_rounds),
        "next_round_index": max(consumed_rounds, highest_round_index) + 1,
    }


def _persist_page_fit_revision_history(
    *,
    paths: dict[str, Path],
    round_count: int,
    round_records: list[dict[str, Any]],
) -> None:
    record_path = Path(paths["page_budget_record_path"])
    record = _read_json(record_path)
    if not record_path.exists():
        raise RuntimeError("page_fit_revision_page_budget_record_missing")
    record["content_revision_round_count"] = int(round_count)
    record["content_revision_rounds"] = list(round_records)
    atomic_write_json(record_path, record, ensure_ascii=False, indent=2)


def run_page_budget_blocked_page_fit_loop(
    *,
    paths: dict[str, Path],
) -> dict[str, Any]:
    with _page_fit_session_guard(paths=paths):
        return _run_page_budget_blocked_page_fit_loop_locked(paths=paths)


def _run_page_budget_blocked_page_fit_loop_locked(
    *,
    paths: dict[str, Path],
) -> dict[str, Any]:
    policy = _read_json(Path(paths["paper_stage_policy_path"]))
    max_rounds = max(
        1,
        int(
            _as_dict(policy.get("round_budgets", {})).get(
                "review_blocked_patch_loop_max_rounds",
                2,
            )
            or 2
        ),
    )
    page_budget_record = _read_json(Path(paths["page_budget_record_path"]))
    budget_state = _page_fit_revision_budget_state(
        paths=paths,
        max_rounds=max_rounds,
        page_budget_record=page_budget_record,
    )
    consumed_rounds = int(budget_state["consumed_rounds"])
    remaining_rounds = int(budget_state["remaining_rounds"])
    next_round_index = int(budget_state["next_round_index"])
    if remaining_rounds <= 0:
        blocked_reason = _as_text(
            page_budget_record.get("blocked_reason", ""),
            default="page_budget_target_not_reached",
        )
        raise RuntimeError(
            "page_fit_revision_round_budget_exhausted:" + blocked_reason
        )
    prior_round_records = [
        row
        for row in _as_list(page_budget_record.get("content_revision_rounds", []))
        if isinstance(row, dict)
    ]
    feedback = _page_budget_fit_feedback(
        paths=paths,
        round_index=next_round_index,
    )
    round_records: list[dict[str, Any]] = []
    revalidated_subflows: dict[str, dict[str, Any]] = {}
    session_checkpoint = _create_page_fit_checkpoint(
        paths=paths,
        round_index=next_round_index,
        transaction_scope="page_budget_session",
    )
    try:
        for offset in range(remaining_rounds):
            round_index = next_round_index + offset
            total_round_count = consumed_rounds + len(round_records) + 1
            paper_sha256_before = _sha256_file(Path(paths["paper_path"]))
            pdf_sha256_before = _sha256_file(Path(paths["pdf_path"]))
            provisional_round = {
                "round_index": round_index,
                "estimated_word_delta": int(feedback.get("estimated_word_delta", 0) or 0),
                "paper_sha256_before": paper_sha256_before,
                "pdf_sha256_before": pdf_sha256_before,
            }
            downstream = _run_page_fit_revision_transaction(
                paths=paths,
                round_index=round_index,
                page_fit_feedback=feedback,
                stop_after_page_budget=True,
                transaction_scope="page_budget",
                revision_round_count=total_round_count,
                revision_round_records=[
                    *prior_round_records,
                    *round_records,
                    provisional_round,
                ],
            )
            revalidated_subflows.update(
                _as_dict(downstream.get("revalidated_subflows", {}))
            )
            round_records.append(
                {
                    "round_index": round_index,
                    "estimated_word_delta": int(
                        feedback.get("estimated_word_delta", 0) or 0
                    ),
                    "paper_sha256_before": paper_sha256_before,
                    "paper_sha256_after": _sha256_file(Path(paths["paper_path"])),
                    "pdf_sha256_before": pdf_sha256_before,
                    "pdf_sha256_after": _sha256_file(Path(paths["pdf_path"])),
                    "downstream_status": _as_text(downstream.get("status", "")),
                }
            )
            if downstream["status"] == "page_budget_completed":
                all_round_records = [*prior_round_records, *round_records]
                result = dict(downstream["page_budget_result"])
                result["content_revision_round_count"] = total_round_count
                result["content_revision_rounds"] = all_round_records
                result["revalidated_subflows"] = revalidated_subflows
                _persist_page_fit_revision_history(
                    paths=paths,
                    round_count=total_round_count,
                    round_records=all_round_records,
                )
                _finalize_page_fit_checkpoint(session_checkpoint, status="committed")
                return result
            feedback = _page_budget_fit_feedback(
                paths=paths,
                round_index=round_index + 1,
            )
        raise RuntimeError(
            "page_fit_revision_round_budget_exhausted:"
            + _as_text(
                _as_dict(feedback.get("page_fit_geometry", {})).get(
                    "blocked_reason", ""
                ),
                default="page_budget_target_not_reached",
            )
        )
    except Exception as exc:
        _rollback_page_fit_checkpoint(session_checkpoint, paths=paths, cause=exc)
        raise


def _load_inputs(bundle: dict[str, Any], *, paths: dict[str, Path]) -> dict[str, Any]:
    bundle_path = Path(_as_text(bundle.get("bundle_path", "")))
    pdf_review_bundle_path = Path(_as_text(bundle.get("pdf_review_bundle_path", "")))
    verdict_path = Path(_as_text(bundle.get("review_verdict_path", "")))
    issue_packet_path = Path(_as_text(bundle.get("review_issue_packet_path", "")))
    compile_record_path = Path(_as_text(bundle.get("compile_record_path", "")))
    page_budget_record_path = Path(_as_text(bundle.get("page_budget_record_path", "")))
    paper_stage_policy_path = Path(_as_text(bundle.get("paper_stage_policy_path", "")))
    paper_path = Path(_as_text(bundle.get("paper_path", "")))
    record_output_path = Path(
        _as_text(bundle.get("review_blocked_patch_record_output_path", ""))
    )
    contract_output_path = Path(
        _as_text(bundle.get("review_blocked_patch_contract_output_path", ""))
    )

    _require_canonical_path(
        actual_path=bundle_path,
        expected_path=Path(paths["review_blocked_patch_bundle_path"]),
        error_code="review_blocked_patch_bundle_path_mismatch",
    )
    _require_canonical_path(
        actual_path=pdf_review_bundle_path,
        expected_path=Path(paths["pdf_review_bundle_path"]),
        error_code="review_blocked_patch_bundle_pdf_review_bundle_path_mismatch",
    )
    _require_canonical_path(
        actual_path=verdict_path,
        expected_path=Path(paths["pdf_review_verdict_path"]),
        error_code="review_blocked_patch_bundle_review_verdict_path_mismatch",
    )
    _require_canonical_path(
        actual_path=issue_packet_path,
        expected_path=Path(paths["pdf_review_issue_packet_path"]),
        error_code="review_blocked_patch_bundle_review_issue_packet_path_mismatch",
    )
    _require_canonical_path(
        actual_path=compile_record_path,
        expected_path=Path(paths["compile_record_path"]),
        error_code="review_blocked_patch_bundle_compile_record_path_mismatch",
    )
    _require_canonical_path(
        actual_path=page_budget_record_path,
        expected_path=Path(paths["page_budget_record_path"]),
        error_code="review_blocked_patch_bundle_page_budget_record_path_mismatch",
    )
    _require_canonical_path(
        actual_path=paper_stage_policy_path,
        expected_path=Path(paths["paper_stage_policy_path"]),
        error_code="review_blocked_patch_bundle_paper_stage_policy_path_mismatch",
    )
    _require_canonical_path(
        actual_path=paper_path,
        expected_path=Path(paths["paper_path"]),
        error_code="review_blocked_patch_bundle_paper_path_mismatch",
    )
    _require_canonical_path(
        actual_path=record_output_path,
        expected_path=Path(paths["review_blocked_patch_record_path"]),
        error_code="review_blocked_patch_bundle_record_output_path_mismatch",
    )
    _require_canonical_path(
        actual_path=contract_output_path,
        expected_path=Path(paths["review_blocked_patch_contract_path"]),
        error_code="review_blocked_patch_bundle_contract_output_path_mismatch",
    )

    current_pdf_review_bundle_sha256 = _sha256_file(pdf_review_bundle_path)
    current_verdict_sha256 = _sha256_file(verdict_path)
    current_issue_packet_sha256 = _sha256_file(issue_packet_path)
    current_compile_record_sha256 = _sha256_file(compile_record_path)
    current_page_budget_record_sha256 = _sha256_file(page_budget_record_path)
    current_paper_stage_policy_sha256 = _sha256_file(paper_stage_policy_path)
    current_paper_sha256 = _sha256_file(paper_path)
    if not current_pdf_review_bundle_sha256:
        raise RuntimeError(
            "review_blocked_patch_missing_or_invalid_input:pdf_review_bundle"
        )
    if not current_verdict_sha256:
        raise RuntimeError(
            "review_blocked_patch_missing_or_invalid_input:pdf_review_verdict"
        )
    if not current_issue_packet_sha256:
        raise RuntimeError(
            "review_blocked_patch_missing_or_invalid_input:pdf_review_issue_packet"
        )
    if not current_compile_record_sha256:
        raise RuntimeError(
            "review_blocked_patch_missing_or_invalid_input:compile_record"
        )
    if not current_page_budget_record_sha256:
        raise RuntimeError(
            "review_blocked_patch_missing_or_invalid_input:page_budget_record"
        )
    if not current_paper_stage_policy_sha256:
        raise RuntimeError(
            "review_blocked_patch_missing_or_invalid_input:paper_stage_policy"
        )
    if not current_paper_sha256:
        raise RuntimeError("review_blocked_patch_missing_or_invalid_input:paper_markdown")
    if current_pdf_review_bundle_sha256 != _as_text(
        bundle.get("pdf_review_bundle_sha256", "")
    ):
        raise RuntimeError("review_blocked_patch_bundle_pdf_review_bundle_sha_mismatch")
    if current_verdict_sha256 != _as_text(bundle.get("review_verdict_sha256", "")):
        raise RuntimeError("review_blocked_patch_bundle_review_verdict_sha_mismatch")
    if current_issue_packet_sha256 != _as_text(
        bundle.get("review_issue_packet_sha256", "")
    ):
        raise RuntimeError(
            "review_blocked_patch_bundle_review_issue_packet_sha_mismatch"
        )
    if current_compile_record_sha256 != _as_text(
        bundle.get("compile_record_sha256", "")
    ):
        raise RuntimeError("review_blocked_patch_bundle_compile_record_sha_mismatch")
    if current_page_budget_record_sha256 != _as_text(
        bundle.get("page_budget_record_sha256", "")
    ):
        raise RuntimeError("review_blocked_patch_bundle_page_budget_record_sha_mismatch")
    if current_paper_stage_policy_sha256 != _as_text(
        bundle.get("paper_stage_policy_sha256", "")
    ):
        raise RuntimeError("review_blocked_patch_bundle_paper_stage_policy_sha_mismatch")
    if current_paper_sha256 != _as_text(bundle.get("paper_sha256", "")):
        raise RuntimeError("review_blocked_patch_bundle_paper_sha_mismatch")

    pdf_review_bundle_payload = _pdf_review_bundle_payload(pdf_review_bundle_path)
    verdict_payload = _required_json(
        path=verdict_path,
        label="pdf_review_verdict",
        expected_schema_version=PAPER_STAGE_V2_PDF_REVIEW_VERDICT_SCHEMA_VERSION,
    )
    issue_packet_payload = _required_json(
        path=issue_packet_path,
        label="pdf_review_issue_packet",
        expected_schema_version=PAPER_STAGE_V2_PDF_REVIEW_ISSUE_PACKET_SCHEMA_VERSION,
    )
    compile_record_payload = _required_json(
        path=compile_record_path,
        label="compile_record",
        expected_schema_version=PAPER_STAGE_V2_COMPILE_RECORD_SCHEMA_VERSION,
    )
    page_budget_record_payload = _required_json(
        path=page_budget_record_path,
        label="page_budget_record",
        expected_schema_version=PAPER_STAGE_V2_PAGE_BUDGET_RECORD_SCHEMA_VERSION,
    )
    paper_stage_policy_payload = _required_json(
        path=paper_stage_policy_path,
        label="paper_stage_policy",
        expected_schema_version=PAPER_STAGE_V2_PAPER_STAGE_POLICY_SCHEMA_VERSION,
    )
    round_budgets = _as_dict(paper_stage_policy_payload.get("round_budgets", {}))
    try:
        max_rounds = int(round_budgets.get("review_blocked_patch_loop_max_rounds", 0) or 0)
    except Exception as exc:
        raise RuntimeError("review_blocked_patch_invalid_round_budget") from exc
    if max_rounds <= 0:
        raise RuntimeError("review_blocked_patch_round_budget_invalid")
    revision_budget_state = _page_fit_revision_budget_state(
        paths=paths,
        max_rounds=max_rounds,
        page_budget_record=page_budget_record_payload,
    )
    prior_revision_rounds = int(revision_budget_state["consumed_rounds"])
    if _normalized_path(
        Path(_as_text(pdf_review_bundle_payload.get("review_verdict_output_path", "")))
    ) != _normalized_path(verdict_path):
        raise RuntimeError(
            "review_blocked_patch_pdf_review_bundle_review_verdict_output_path_mismatch"
        )
    if _normalized_path(
        Path(
            _as_text(pdf_review_bundle_payload.get("review_issue_packet_output_path", ""))
        )
    ) != _normalized_path(issue_packet_path):
        raise RuntimeError(
            "review_blocked_patch_pdf_review_bundle_review_issue_packet_output_path_mismatch"
        )

    verdict_review_verdict = _as_text(verdict_payload.get("review_verdict", "")).lower()
    issue_packet_review_verdict = _as_text(
        issue_packet_payload.get("review_verdict", "")
    ).lower()
    if verdict_review_verdict != issue_packet_review_verdict:
        raise RuntimeError("review_blocked_patch_review_verdict_mismatch")
    if verdict_review_verdict not in {"pass", "revise"}:
        raise RuntimeError(
            "review_blocked_patch_invalid_review_verdict:"
            + (verdict_review_verdict or issue_packet_review_verdict or "missing")
        )

    verdict_issue_count = int(verdict_payload.get("issue_count", 0) or 0)
    issue_packet_issue_count = int(issue_packet_payload.get("issue_count", 0) or 0)
    if verdict_issue_count != issue_packet_issue_count:
        raise RuntimeError("review_blocked_patch_issue_count_mismatch")

    verdict_blocking_issue_count = int(
        verdict_payload.get("blocking_issue_count", 0) or 0
    )
    issue_packet_blocking_issue_count = int(
        issue_packet_payload.get("blocking_issue_count", 0) or 0
    )
    if verdict_blocking_issue_count != issue_packet_blocking_issue_count:
        raise RuntimeError("review_blocked_patch_blocking_issue_count_mismatch")

    verdict_blocking_issue_ids = _normalize_string_list(
        verdict_payload.get("blocking_issue_ids", [])
    )
    issue_packet_blocking_issue_ids = _normalize_string_list(
        issue_packet_payload.get("blocking_issue_ids", [])
    )
    if verdict_blocking_issue_ids != issue_packet_blocking_issue_ids:
        raise RuntimeError("review_blocked_patch_blocking_issue_ids_mismatch")

    verdict_issue_packet_path = _as_text(verdict_payload.get("issue_packet_path", ""))
    if verdict_issue_packet_path and _normalized_path(Path(verdict_issue_packet_path)) != _normalized_path(
        issue_packet_path
    ):
        raise RuntimeError("review_blocked_patch_verdict_issue_packet_path_mismatch")

    render_capture_bundle_path = _matching_path_pair(
        left_value=verdict_payload.get("render_capture_bundle_path", ""),
        right_value=issue_packet_payload.get("render_capture_bundle_path", ""),
        error_code="review_blocked_patch_render_capture_bundle_path_mismatch",
    )
    if _normalized_path(render_capture_bundle_path) != _normalized_path(
        Path(_as_text(pdf_review_bundle_payload.get("render_capture_bundle_path", "")))
    ):
        raise RuntimeError("review_blocked_patch_render_capture_bundle_path_mismatch")
    render_capture_bundle_sha256 = _matching_text_pair(
        left_value=verdict_payload.get("render_capture_bundle_sha256", ""),
        right_value=issue_packet_payload.get("render_capture_bundle_sha256", ""),
        error_code="review_blocked_patch_render_capture_bundle_sha_mismatch",
    )
    if render_capture_bundle_sha256 != _as_text(
        pdf_review_bundle_payload.get("render_capture_bundle_sha256", "")
    ):
        raise RuntimeError("review_blocked_patch_render_capture_bundle_sha_mismatch")

    render_manifest_path = _matching_path_pair(
        left_value=verdict_payload.get("render_manifest_path", ""),
        right_value=issue_packet_payload.get("render_manifest_path", ""),
        error_code="review_blocked_patch_render_manifest_path_mismatch",
    )
    if _normalized_path(render_manifest_path) != _normalized_path(
        Path(_as_text(pdf_review_bundle_payload.get("render_manifest_path", "")))
    ):
        raise RuntimeError("review_blocked_patch_render_manifest_path_mismatch")
    render_manifest_sha256 = _matching_text_pair(
        left_value=verdict_payload.get("render_manifest_sha256", ""),
        right_value=issue_packet_payload.get("render_manifest_sha256", ""),
        error_code="review_blocked_patch_render_manifest_sha_mismatch",
    )
    if render_manifest_sha256 != _as_text(
        pdf_review_bundle_payload.get("render_manifest_sha256", "")
    ):
        raise RuntimeError("review_blocked_patch_render_manifest_sha_mismatch")

    page_index_path = _matching_path_pair(
        left_value=verdict_payload.get("page_index_path", ""),
        right_value=issue_packet_payload.get("page_index_path", ""),
        error_code="review_blocked_patch_page_index_path_mismatch",
    )
    if _normalized_path(page_index_path) != _normalized_path(
        Path(_as_text(pdf_review_bundle_payload.get("page_index_path", "")))
    ):
        raise RuntimeError("review_blocked_patch_page_index_path_mismatch")
    page_index_sha256 = _matching_text_pair(
        left_value=verdict_payload.get("page_index_sha256", ""),
        right_value=issue_packet_payload.get("page_index_sha256", ""),
        error_code="review_blocked_patch_page_index_sha_mismatch",
    )
    if page_index_sha256 != _as_text(
        pdf_review_bundle_payload.get("page_index_sha256", "")
    ):
        raise RuntimeError("review_blocked_patch_page_index_sha_mismatch")

    reviewed_compile_record_path = _matching_path_pair(
        left_value=verdict_payload.get("compile_record_path", ""),
        right_value=issue_packet_payload.get("compile_record_path", ""),
        error_code="review_blocked_patch_compile_record_path_mismatch",
    )
    if _normalized_path(reviewed_compile_record_path) != _normalized_path(
        Path(_as_text(pdf_review_bundle_payload.get("compile_record_path", "")))
    ):
        raise RuntimeError("review_blocked_patch_compile_record_path_mismatch")
    if _normalized_path(reviewed_compile_record_path) != _normalized_path(
        compile_record_path
    ):
        raise RuntimeError("review_blocked_patch_compile_record_path_mismatch")
    reviewed_compile_record_sha256 = _matching_text_pair(
        left_value=verdict_payload.get("compile_record_sha256", ""),
        right_value=issue_packet_payload.get("compile_record_sha256", ""),
        error_code="review_blocked_patch_compile_record_sha_mismatch",
    )
    if reviewed_compile_record_sha256 != _as_text(
        pdf_review_bundle_payload.get("compile_record_sha256", "")
    ):
        raise RuntimeError("review_blocked_patch_compile_record_sha_mismatch")
    if reviewed_compile_record_sha256 != current_compile_record_sha256:
        raise RuntimeError("review_blocked_patch_compile_record_sha_mismatch")

    reviewed_page_budget_record_path = _matching_path_pair(
        left_value=verdict_payload.get("page_budget_record_path", ""),
        right_value=issue_packet_payload.get("page_budget_record_path", ""),
        error_code="review_blocked_patch_page_budget_record_path_mismatch",
    )
    if _normalized_path(reviewed_page_budget_record_path) != _normalized_path(
        Path(_as_text(pdf_review_bundle_payload.get("page_budget_record_path", "")))
    ) or _normalized_path(reviewed_page_budget_record_path) != _normalized_path(
        page_budget_record_path
    ):
        raise RuntimeError("review_blocked_patch_page_budget_record_path_mismatch")
    reviewed_page_budget_record_sha256 = _matching_text_pair(
        left_value=verdict_payload.get("page_budget_record_sha256", ""),
        right_value=issue_packet_payload.get("page_budget_record_sha256", ""),
        error_code="review_blocked_patch_page_budget_record_sha_mismatch",
    )
    if reviewed_page_budget_record_sha256 != _as_text(
        pdf_review_bundle_payload.get("page_budget_record_sha256", "")
    ) or reviewed_page_budget_record_sha256 != current_page_budget_record_sha256:
        raise RuntimeError("review_blocked_patch_page_budget_record_sha_mismatch")

    issue_rows = [
        row
        for row in _as_list(issue_packet_payload.get("issues", []))
        if isinstance(row, dict)
    ]
    if verdict_issue_count != len(issue_rows):
        raise RuntimeError("review_blocked_patch_issue_row_count_mismatch")
    if verdict_blocking_issue_count != len(issue_packet_blocking_issue_ids):
        raise RuntimeError("review_blocked_patch_blocking_issue_ids_count_mismatch")

    blocking_issue_rows = [
        row
        for row in issue_rows
        if _as_text(row.get("severity", "")).lower() == "blocking"
    ]
    blocking_issue_row_ids = [
        _as_text(row.get("issue_id", ""))
        for row in blocking_issue_rows
        if _as_text(row.get("issue_id", ""))
    ]
    if verdict_blocking_issue_count != len(blocking_issue_rows):
        raise RuntimeError("review_blocked_patch_blocking_issue_row_count_mismatch")
    if issue_packet_blocking_issue_ids != blocking_issue_row_ids:
        raise RuntimeError("review_blocked_patch_blocking_issue_row_ids_mismatch")

    verdict_pdf_path_text = _as_text(verdict_payload.get("pdf_path", ""))
    issue_packet_pdf_path_text = _as_text(issue_packet_payload.get("pdf_path", ""))
    if not verdict_pdf_path_text or not issue_packet_pdf_path_text:
        raise RuntimeError("review_blocked_patch_missing_review_pdf_path")
    verdict_pdf_path = Path(verdict_pdf_path_text)
    issue_packet_pdf_path = Path(issue_packet_pdf_path_text)
    if (
        _normalized_path(verdict_pdf_path) != _normalized_path(issue_packet_pdf_path)
    ):
        raise RuntimeError("review_blocked_patch_review_pdf_path_mismatch")
    verdict_pdf_sha256 = _as_text(verdict_payload.get("pdf_sha256", ""))
    issue_packet_pdf_sha256 = _as_text(issue_packet_payload.get("pdf_sha256", ""))
    if not verdict_pdf_sha256 or not issue_packet_pdf_sha256:
        raise RuntimeError("review_blocked_patch_missing_review_pdf_sha")
    if verdict_pdf_sha256 != issue_packet_pdf_sha256:
        raise RuntimeError("review_blocked_patch_review_pdf_sha_mismatch")
    if _normalized_path(verdict_pdf_path) != _normalized_path(
        Path(_as_text(pdf_review_bundle_payload.get("pdf_path", "")))
    ):
        raise RuntimeError("review_blocked_patch_review_pdf_path_mismatch")
    if verdict_pdf_sha256 != _as_text(pdf_review_bundle_payload.get("pdf_sha256", "")):
        raise RuntimeError("review_blocked_patch_review_pdf_sha_mismatch")

    if _as_text(page_budget_record_payload.get("page_budget_status", "")) != "completed":
        raise RuntimeError("review_blocked_patch_page_budget_record_not_completed")
    if _normalized_path(
        Path(_as_text(page_budget_record_payload.get("compile_record_path", "")))
    ) != _normalized_path(compile_record_path):
        raise RuntimeError(
            "review_blocked_patch_page_budget_record_compile_record_path_mismatch"
        )
    if _as_text(
        page_budget_record_payload.get("compile_record_sha256", "")
    ) != current_compile_record_sha256:
        raise RuntimeError(
            "review_blocked_patch_page_budget_record_compile_record_sha_mismatch"
        )
    active_pdf_path_text = _as_text(page_budget_record_payload.get("pdf_output_path", ""))
    active_pdf_sha256 = _as_text(page_budget_record_payload.get("pdf_output_sha256", ""))
    if not active_pdf_path_text:
        raise RuntimeError("review_blocked_patch_missing_compile_record_pdf_output_path")
    active_pdf_path = Path(active_pdf_path_text)
    if _normalized_path(active_pdf_path) != _normalized_path(verdict_pdf_path):
        raise RuntimeError("review_blocked_patch_compile_record_pdf_output_path_mismatch")
    if not active_pdf_sha256:
        raise RuntimeError("review_blocked_patch_missing_compile_record_pdf_output_sha")
    if active_pdf_sha256 != verdict_pdf_sha256:
        raise RuntimeError("review_blocked_patch_compile_record_pdf_output_sha_mismatch")

    compile_record_source_paper_path = Path(
        _as_text(compile_record_payload.get("source_paper_path", ""))
    )
    if _normalized_path(compile_record_source_paper_path) != _normalized_path(paper_path):
        raise RuntimeError("review_blocked_patch_compile_record_source_paper_path_mismatch")
    compile_record_source_paper_sha256 = _as_text(
        compile_record_payload.get("source_paper_sha256", "")
    )
    if compile_record_source_paper_sha256 != current_paper_sha256:
        raise RuntimeError("review_blocked_patch_paper_sha_mismatch")

    issues_by_id = {
        _as_text(row.get("issue_id", "")): row
        for row in issue_rows
        if _as_text(row.get("issue_id", ""))
    }
    blocking_issues: list[dict[str, Any]] = []
    for issue_id in issue_packet_blocking_issue_ids:
        issue = issues_by_id.get(issue_id)
        if not issue:
            raise RuntimeError("review_blocked_patch_blocking_issue_missing")
        if _as_text(issue.get("severity", "")).lower() != "blocking":
            raise RuntimeError("review_blocked_patch_blocking_issue_severity_mismatch")
        blocking_issues.append(_normalize_blocking_issue(issue))

    return {
        "bundle_path": bundle_path,
        "pdf_review_bundle_path": pdf_review_bundle_path,
        "pdf_review_bundle_sha256": current_pdf_review_bundle_sha256,
        "verdict_path": verdict_path,
        "verdict_sha256": current_verdict_sha256,
        "verdict_payload": verdict_payload,
        "issue_packet_path": issue_packet_path,
        "issue_packet_sha256": current_issue_packet_sha256,
        "issue_packet_payload": issue_packet_payload,
        "compile_record_path": compile_record_path,
        "compile_record_sha256": current_compile_record_sha256,
        "compile_record_payload": compile_record_payload,
        "page_budget_record_path": page_budget_record_path,
        "page_budget_record_sha256": current_page_budget_record_sha256,
        "page_budget_record_payload": page_budget_record_payload,
        "paper_stage_policy_path": paper_stage_policy_path,
        "paper_stage_policy_sha256": current_paper_stage_policy_sha256,
        "paper_stage_policy_payload": paper_stage_policy_payload,
        "max_rounds": max_rounds,
        "prior_revision_rounds": prior_revision_rounds,
        "revision_budget_state": revision_budget_state,
        "paper_path": paper_path,
        "paper_sha256": current_paper_sha256,
        "reviewed_pdf_path": verdict_pdf_path,
        "reviewed_pdf_sha256": verdict_pdf_sha256,
        "review_verdict": verdict_review_verdict,
        "issue_count": issue_packet_issue_count,
        "blocking_issue_count": issue_packet_blocking_issue_count,
        "blocking_issue_ids": issue_packet_blocking_issue_ids,
        "blocking_issues": blocking_issues,
        "record_output_path": record_output_path,
        "contract_output_path": contract_output_path,
    }


def _finalize_page_fit_checkpoint(
    checkpoint: dict[str, Any],
    *,
    status: str,
    error: str = "",
) -> None:
    payload = _as_dict(checkpoint.get("payload", {}))
    payload["status"] = status
    payload["phase"] = status
    if error:
        payload["error"] = error
    payload["finished_at"] = _utc_now_iso()
    atomic_write_json(
        Path(checkpoint["transaction_path"]),
        payload,
        ensure_ascii=False,
        indent=2,
    )


def _rollback_page_fit_checkpoint(
    checkpoint: dict[str, Any],
    *,
    paths: dict[str, Path],
    cause: Exception,
) -> None:
    original_error = str(cause).strip() or cause.__class__.__name__
    try:
        _restore_page_fit_checkpoint(checkpoint, paths=paths)
    except Exception as restore_exc:
        restore_error = str(restore_exc).strip() or restore_exc.__class__.__name__
        composite_error = f"{original_error} | rollback_failed:{restore_error}"
        _finalize_page_fit_checkpoint(
            checkpoint,
            status="rollback_failed",
            error=composite_error,
        )
        raise RuntimeError(composite_error) from cause
    _finalize_page_fit_checkpoint(
        checkpoint,
        status="rolled_back",
        error=original_error,
    )


def _run_review_page_fit_rounds(
    *,
    paths: dict[str, Path],
    loaded: dict[str, Any],
) -> dict[str, Any]:
    max_rounds = int(loaded["max_rounds"])
    prior_revision_rounds = int(loaded.get("prior_revision_rounds", 0) or 0)
    next_round_index = int(
        _as_dict(loaded.get("revision_budget_state", {})).get(
            "next_round_index",
            prior_revision_rounds + 1,
        )
        or prior_revision_rounds + 1
    )
    rounds_attempted = prior_revision_rounds
    current_loop_rounds_attempted = 0
    applied_issue_ids: list[str] = []
    revision_rounds: list[dict[str, Any]] = []
    pending_page_budget_feedback: dict[str, Any] = {}
    revalidated_subflows: dict[str, dict[str, Any]] = {}
    prior_round_records = [
        row
        for row in _as_list(
            _as_dict(loaded.get("page_budget_record_payload", {})).get(
                "content_revision_rounds",
                [],
            )
        )
        if isinstance(row, dict)
    ]
    density_issue = next(
        (
            issue
            for issue in loaded["blocking_issues"]
            if _as_text(issue.get("required_action", ""))
            == "rebalance_main_text_density"
        ),
        None,
    )
    session_checkpoint: dict[str, Any] | None = None
    if density_issue and rounds_attempted < max_rounds:
        session_checkpoint = _create_page_fit_checkpoint(
            paths=paths,
            round_index=next_round_index,
            transaction_scope="review_session",
        )
    try:
        while rounds_attempted < max_rounds:
            density_issue = next(
                (
                    issue
                    for issue in loaded["blocking_issues"]
                    if _as_text(issue.get("required_action", ""))
                    == "rebalance_main_text_density"
                ),
                None,
            )
            if not density_issue and not pending_page_budget_feedback:
                break
            feedback = (
                dict(pending_page_budget_feedback)
                if pending_page_budget_feedback
                else _page_fit_feedback_from_issue(
                    density_issue or {},
                    round_index=next_round_index,
                )
            )
            paper_sha256_before = _sha256_file(Path(paths["paper_path"]))
            pdf_sha256_before = _sha256_file(Path(paths["pdf_path"]))
            provisional_round = {
                "round_index": next_round_index,
                "feedback_source": _as_text(feedback.get("feedback_source", "")),
                "estimated_word_delta": int(feedback.get("estimated_word_delta", 0) or 0),
                "paper_sha256_before": paper_sha256_before,
                "pdf_sha256_before": pdf_sha256_before,
            }
            downstream = _run_page_fit_revision_transaction(
                paths=paths,
                round_index=next_round_index,
                page_fit_feedback=feedback,
                transaction_scope="review",
                revision_round_count=rounds_attempted + 1,
                revision_round_records=[
                    *prior_round_records,
                    *revision_rounds,
                    provisional_round,
                ],
            )
            rounds_attempted += 1
            current_loop_rounds_attempted += 1
            next_round_index += 1
            revalidated_subflows.update(
                _as_dict(downstream.get("revalidated_subflows", {}))
            )
            applied_issue_id = _as_text(feedback.get("issue_id", ""))
            if applied_issue_id and applied_issue_id not in applied_issue_ids:
                applied_issue_ids.append(applied_issue_id)
            round_record = {
                **provisional_round,
                "paper_sha256_after": _sha256_file(Path(paths["paper_path"])),
                "pdf_sha256_after": _sha256_file(Path(paths["pdf_path"])),
                "downstream_status": _as_text(downstream.get("status", "")),
            }
            revision_rounds.append(round_record)

            if downstream["status"] == "page_budget_blocked":
                pending_page_budget_feedback = _page_budget_fit_feedback(
                    paths=paths,
                    round_index=next_round_index,
                )
                continue

            pending_page_budget_feedback = {}
            materialize_review_blocked_patch_bundle(paths=paths)
            bundle = _bundle_payload(Path(paths["review_blocked_patch_bundle_path"]))
            loaded = _load_inputs(bundle, paths=paths)
            if loaded["review_verdict"] == "pass":
                break

        if pending_page_budget_feedback:
            raise RuntimeError(
                "page_fit_revision_round_budget_exhausted:"
                + _as_text(
                    _as_dict(
                        pending_page_budget_feedback.get("page_fit_geometry", {})
                    ).get("blocked_reason", ""),
                    default="page_budget_target_not_reached",
                )
            )
    except Exception as exc:
        if session_checkpoint is not None:
            _rollback_page_fit_checkpoint(
                session_checkpoint,
                paths=paths,
                cause=exc,
            )
        raise
    if session_checkpoint is not None:
        _finalize_page_fit_checkpoint(session_checkpoint, status="committed")
    return {
        "loaded": loaded,
        "rounds_attempted": rounds_attempted,
        "prior_revision_rounds": prior_revision_rounds,
        "current_loop_rounds_attempted": current_loop_rounds_attempted,
        "applied_issue_ids": applied_issue_ids,
        "revision_rounds": revision_rounds,
        "revalidated_subflows": revalidated_subflows,
    }


def run_review_blocked_patch_loop(*, paths: dict[str, Path]) -> dict[str, Any]:
    with _page_fit_session_guard(paths=paths):
        return _run_review_blocked_patch_loop_locked(paths=paths)


def materialize_and_run_review_blocked_patch_loop(
    *,
    paths: dict[str, Path],
) -> dict[str, Any]:
    with _page_fit_session_guard(paths=paths):
        try:
            materialize_review_blocked_patch_bundle(paths=paths)
            result = _run_review_blocked_patch_loop_locked(paths=paths)
            if not bool(result.get("completion_contract_satisfied", False)):
                raise RuntimeError(
                    "review_blocked_patch_loop completion contract unsatisfied"
                )
            record_path = _as_text(
                result.get("review_blocked_patch_record_path", "")
            )
            output_files = _normalize_string_list(result.get("output_files", []))
            if not record_path or record_path not in output_files:
                raise RuntimeError("review_blocked_patch_loop missing record output")
            return result
        except Exception as exc:
            try:
                cleanup_review_blocked_patch_outputs(paths=paths)
            except Exception as cleanup_exc:
                raise RuntimeError(
                    str(exc).strip()
                    + " | review_blocked_patch_terminal_artifact_cleanup_failed: "
                    + str(cleanup_exc).strip()
                ) from exc
            raise


def _run_review_blocked_patch_loop_locked(*, paths: dict[str, Path]) -> dict[str, Any]:
    cleanup_review_blocked_patch_outputs(paths=paths)
    bundle = _bundle_payload(Path(paths["review_blocked_patch_bundle_path"]))
    loaded = _load_inputs(bundle, paths=paths)
    if loaded["review_verdict"] == "pass" and loaded["blocking_issue_count"] != 0:
        raise RuntimeError("review_blocked_patch_pass_with_blocking_issues")
    if loaded["review_verdict"] == "revise" and loaded["blocking_issue_count"] <= 0:
        raise RuntimeError("review_blocked_patch_revise_without_blocking_issues")

    initial_paper_sha256 = loaded["paper_sha256"]
    initial_pdf_sha256 = loaded["reviewed_pdf_sha256"]
    round_result = _run_review_page_fit_rounds(paths=paths, loaded=loaded)
    bundle = _bundle_payload(Path(paths["review_blocked_patch_bundle_path"]))
    loaded = round_result["loaded"]
    rounds_attempted = int(round_result["rounds_attempted"])
    prior_revision_rounds = int(round_result["prior_revision_rounds"])
    current_loop_rounds_attempted = int(
        round_result["current_loop_rounds_attempted"]
    )
    max_rounds = int(loaded["max_rounds"])
    applied_issue_ids = list(round_result["applied_issue_ids"])
    revision_rounds = list(round_result["revision_rounds"])
    revalidated_subflows = _as_dict(round_result.get("revalidated_subflows", {}))

    patch_required = bool(loaded["review_verdict"] == "revise")
    patch_loop_status = (
        "patch_request_only"
        if patch_required
        else (
            "passed_after_page_fit_revision"
            if current_loop_rounds_attempted
            else "passed"
        )
    )
    remaining_revision_rounds = max(0, max_rounds - rounds_attempted)
    remaining_issue_ids = list(loaded["blocking_issue_ids"]) if patch_required else []
    planned_patch_ids = [
        "review_blocked_patch_request:" + issue_id
        for issue_id in remaining_issue_ids
        if _as_text(issue_id)
    ]
    contract_path_text = ""
    output_files: list[str] = []
    if patch_required:
        contract_payload = {
            "schema_version": (
                PAPER_STAGE_V2_REVIEW_BLOCKED_PATCH_CONTRACT_SCHEMA_VERSION
            ),
            "paper_stage_impl": PAPER_STAGE_V2_IMPL,
            "pdf_review_bundle_path": str(loaded["pdf_review_bundle_path"]),
            "pdf_review_bundle_sha256": loaded["pdf_review_bundle_sha256"],
            "review_verdict_path": str(loaded["verdict_path"]),
            "review_verdict_sha256": loaded["verdict_sha256"],
            "review_issue_packet_path": str(loaded["issue_packet_path"]),
            "review_issue_packet_sha256": loaded["issue_packet_sha256"],
            "compile_record_path": str(loaded["compile_record_path"]),
            "compile_record_sha256": loaded["compile_record_sha256"],
            "page_budget_record_path": str(loaded["page_budget_record_path"]),
            "page_budget_record_sha256": loaded["page_budget_record_sha256"],
            "paper_stage_policy_path": str(loaded["paper_stage_policy_path"]),
            "paper_stage_policy_sha256": loaded["paper_stage_policy_sha256"],
            "target_paper_path": str(loaded["paper_path"]),
            "target_paper_sha256": loaded["paper_sha256"],
            "target_paper_sha256_before": initial_paper_sha256,
            "target_paper_sha256_after": loaded["paper_sha256"],
            "reviewed_pdf_path": str(loaded["reviewed_pdf_path"]),
            "reviewed_pdf_sha256": loaded["reviewed_pdf_sha256"],
            "reviewed_pdf_sha256_before": initial_pdf_sha256,
            "reviewed_pdf_sha256_after": loaded["reviewed_pdf_sha256"],
            "required_followup_subflows": [
                "writeup_compile",
                "page_budget_adjustment_loop",
                "light_content_review",
                "render_capture",
                "pdf_review",
            ],
            "mutation_mode": "patch-request-only",
            "patch_loop_status": patch_loop_status,
            "rounds_attempted": rounds_attempted,
            "max_rounds": max_rounds,
            "prior_revision_rounds": prior_revision_rounds,
            "current_loop_rounds_attempted": current_loop_rounds_attempted,
            "remaining_revision_rounds": remaining_revision_rounds,
            "applied_issue_ids": applied_issue_ids,
            "remaining_issue_ids": remaining_issue_ids,
            "planned_patch_ids": planned_patch_ids,
            "automatic_revision_rounds": revision_rounds,
            "blocking_issue_ids": list(loaded["blocking_issue_ids"]),
            "blocking_issues": list(loaded["blocking_issues"]),
            "issue_handoffs": [
                {
                    "issue_id": issue["issue_id"],
                    "required_action": issue["required_action"],
                    "title": issue["title"],
                    "detail": issue["detail"],
                    "page_numbers": list(issue["page_numbers"]),
                    "image_paths": list(issue["image_paths"]),
                    "anchor_hints": list(issue["anchor_hints"]),
                    "diagnostics": _as_dict(issue.get("diagnostics", {})),
                }
                for issue in loaded["blocking_issues"]
            ],
        }
        atomic_write_json(
            loaded["contract_output_path"],
            contract_payload,
            ensure_ascii=False,
            indent=2,
        )
        contract_path_text = str(loaded["contract_output_path"])
        output_files.append(contract_path_text)
    else:
        _cleanup_output(loaded["contract_output_path"])

    summary = (
        "Revise. Remaining blocking PDF review issues were packaged into a V2 patch contract."
        if patch_required
        else (
            "Pass. Whole-paper page-fit revision converged and the final PDF review has no blocking issues."
            if current_loop_rounds_attempted
            else "Pass. No blocking PDF review issues require a V2 patch contract."
        )
    )
    record_payload = {
        "schema_version": PAPER_STAGE_V2_REVIEW_BLOCKED_PATCH_RECORD_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "review_verdict": loaded["review_verdict"],
        "patch_required": patch_required,
        "issue_count": int(loaded["issue_count"]),
        "blocking_issue_count": int(loaded["blocking_issue_count"]),
        "blocking_issue_ids": list(loaded["blocking_issue_ids"]),
        "pdf_review_bundle_path": str(loaded["pdf_review_bundle_path"]),
        "pdf_review_bundle_sha256": loaded["pdf_review_bundle_sha256"],
        "review_verdict_path": str(loaded["verdict_path"]),
        "review_verdict_sha256": loaded["verdict_sha256"],
        "review_issue_packet_path": str(loaded["issue_packet_path"]),
        "review_issue_packet_sha256": loaded["issue_packet_sha256"],
        "compile_record_path": str(loaded["compile_record_path"]),
        "compile_record_sha256": loaded["compile_record_sha256"],
        "page_budget_record_path": str(loaded["page_budget_record_path"]),
        "page_budget_record_sha256": loaded["page_budget_record_sha256"],
        "paper_stage_policy_path": str(loaded["paper_stage_policy_path"]),
        "paper_stage_policy_sha256": loaded["paper_stage_policy_sha256"],
        "reviewed_paper_path": str(loaded["paper_path"]),
        "reviewed_paper_sha256": loaded["paper_sha256"],
        "target_paper_sha256_before": initial_paper_sha256,
        "target_paper_sha256_after": loaded["paper_sha256"],
        "reviewed_pdf_path": str(loaded["reviewed_pdf_path"]),
        "reviewed_pdf_sha256": loaded["reviewed_pdf_sha256"],
        "reviewed_pdf_sha256_before": initial_pdf_sha256,
        "reviewed_pdf_sha256_after": loaded["reviewed_pdf_sha256"],
        "mutation_mode": (
            "codex-whole-paper-page-fit-revision"
            if current_loop_rounds_attempted
            else ("patch-request-only" if patch_required else "none")
        ),
        "patch_loop_status": patch_loop_status,
        "rounds_attempted": rounds_attempted,
        "max_rounds": max_rounds,
        "prior_revision_rounds": prior_revision_rounds,
        "current_loop_rounds_attempted": current_loop_rounds_attempted,
        "remaining_revision_rounds": remaining_revision_rounds,
        "applied_issue_ids": applied_issue_ids,
        "remaining_issue_ids": remaining_issue_ids,
        "planned_patch_ids": planned_patch_ids,
        "automatic_revision_rounds": revision_rounds,
        "revalidated_subflows": revalidated_subflows,
        "contract_path": contract_path_text,
        "summary": summary,
        "completed_at": _utc_now_iso(),
    }
    atomic_write_json(
        loaded["record_output_path"],
        record_payload,
        ensure_ascii=False,
        indent=2,
    )
    output_files.insert(0, str(loaded["record_output_path"]))

    completion_contract_satisfied = (
        loaded["record_output_path"].exists()
        and (not patch_required or loaded["contract_output_path"].exists())
    )
    return {
        "bundle_payload": bundle,
        "review_verdict": loaded["review_verdict"],
        "patch_required": patch_required,
        "review_blocked_patch_record_path": str(loaded["record_output_path"]),
        "review_blocked_patch_contract_path": contract_path_text,
        "issue_count": int(loaded["issue_count"]),
        "blocking_issue_count": int(loaded["blocking_issue_count"]),
        "patch_loop_status": patch_loop_status,
        "rounds_attempted": rounds_attempted,
        "max_rounds": max_rounds,
        "prior_revision_rounds": prior_revision_rounds,
        "current_loop_rounds_attempted": current_loop_rounds_attempted,
        "remaining_revision_rounds": remaining_revision_rounds,
        "applied_issue_ids": applied_issue_ids,
        "remaining_issue_ids": remaining_issue_ids,
        "planned_patch_ids": planned_patch_ids,
        "revalidated_subflows": revalidated_subflows,
        "output_files": output_files,
        "completion_contract_satisfied": completion_contract_satisfied,
    }
