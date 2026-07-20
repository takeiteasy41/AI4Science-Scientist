from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from core.atomic_persistence import atomic_write_json, atomic_write_text
from core.paper_section_normalization import (
    SECTION_TITLES,
    SIX_SECTION_ORDER,
    normalize_markdown_to_six_sections,
    render_normalized_markdown,
)

from .contracts import (
    PAPER_STAGE_V2_CONTENT_REVIEW_BUNDLE_SCHEMA_VERSION,
    PAPER_STAGE_V2_CONTENT_REVIEW_ISSUE_PACKET_SCHEMA_VERSION,
    PAPER_STAGE_V2_CONTENT_REVIEW_PATCH_CONTRACT_SCHEMA_VERSION,
    PAPER_STAGE_V2_CONTENT_REVIEW_VERDICT_SCHEMA_VERSION,
    PAPER_STAGE_V2_DRAFT_GROUNDING_SCHEMA_VERSION,
    PAPER_STAGE_V2_FIGURE_INVENTORY_SCHEMA_VERSION,
    PAPER_STAGE_V2_IMPL,
    PAPER_STAGE_V2_PAPER_PLAN_SCHEMA_VERSION,
    PAPER_STAGE_V2_SECTION_SOURCE_PACKET_SCHEMA_VERSION,
    PAPER_STAGE_V2_TABLE_INVENTORY_SCHEMA_VERSION,
    PAPER_STAGE_V2_WRITER_NORMALIZATION_RECORD_SCHEMA_VERSION,
)
from .codex_draft import run_codex_content_review_revision
from .governance import (
    assert_governance_input_paths_match,
    assert_governance_summary_match,
    load_and_validate_governance_inputs,
)
from .paper_plan import validate_paper_plan_payload


ALL_SECTION_IDS = (*SIX_SECTION_ORDER, "appendix")
MAIN_TEXT_SUMMARY_SECTION_IDS = {"abstract", "introduction", "conclusion"}
METHOD_CONTEXT_SECTION_IDS = {"related_work", "methodology"}
PATCH_LOOP_ALLOWED_MUTATIONS = [
    "body_text",
    "figure_captions",
    "table_captions",
    "section_grounding",
    "citation_use_and_placement",
]
PATCH_LOOP_FORBIDDEN_MUTATIONS = [
    "figure_data_semantics",
    "table_data_semantics",
    "claim_meaning",
    "metric_meaning",
]


def _content_review_transaction_root(paths: dict[str, Path]) -> Path:
    audit_dir = Path(
        paths.get(
            "audit_dir",
            Path(paths["content_review_patch_contract_path"]).resolve().parent,
        )
    ).resolve()
    return audit_dir / "content_review_patch_loop"


_CONTENT_REVIEW_LOCAL_LOCKS: dict[str, threading.Lock] = {}
_CONTENT_REVIEW_LOCAL_LOCKS_GUARD = threading.Lock()


def _content_review_lock_error_is_contention(exc: OSError) -> bool:
    return getattr(exc, "errno", None) in {errno.EACCES, errno.EAGAIN} or (
        os.name == "nt" and getattr(exc, "winerror", None) in {32, 33}
    )


@contextmanager
def _content_review_session_guard(*, paths: dict[str, Path]):
    try:
        root = _content_review_transaction_root(paths)
        root.mkdir(parents=True, exist_ok=True)
        lock_path = (root / ".content_review_session.lock").resolve()
    except OSError as exc:
        raise RuntimeError(
            "content_review_patch_loop_session_lock_unavailable"
        ) from exc
    lock_key = str(lock_path)
    with _CONTENT_REVIEW_LOCAL_LOCKS_GUARD:
        local_lock = _CONTENT_REVIEW_LOCAL_LOCKS.setdefault(
            lock_key,
            threading.Lock(),
        )
    if not local_lock.acquire(blocking=False):
        raise RuntimeError("content_review_patch_loop_concurrent_session")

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
            raise RuntimeError(
                "content_review_patch_loop_session_lock_unavailable"
            ) from exc
        try:
            if os.name == "nt":
                import msvcrt
            else:
                import fcntl
        except ImportError as exc:
            raise RuntimeError(
                "content_review_patch_loop_session_lock_unavailable"
            ) from exc
        try:
            if os.name == "nt":
                msvcrt.locking(lock_handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if _content_review_lock_error_is_contention(exc):
                raise RuntimeError(
                    "content_review_patch_loop_concurrent_session"
                ) from exc
            raise RuntimeError(
                "content_review_patch_loop_session_lock_unavailable"
            ) from exc
        yield
    finally:
        try:
            if lock_handle is not None:
                lock_handle.close()
        finally:
            local_lock.release()


_PUBLICATION_PROSE_CONTROL_PHRASES = (
    "starts from the frozen source packet",
    "frozen source packet",
    "the evidence trace for this section is limited to",
    "within the frozen package",
    "outside the frozen writer bundle",
    "frozen writer bundle",
    "host-controlled review",
    "fallback draft",
    "fallback prose",
    "package identifiers",
    "identifiers appear only to preserve traceability",
    "section objective",
    "citation support:",
    "additional citation support:",
    "frozen evidence package",
    "frozen evidence packet",
    "appendix packet",
    "reserve the appendix",
    "appendix_stub_plan",
    "appendix stub",
    "lightweight appendix",
    "lightweight supporting context",
    "supporting diagnostics",
    "extended diagnostics",
    "secondary diagnostics",
    "diagnostic context",
    "diagnostic-only",
    "table a1",
    "appendix_repro_table",
    "supporting material explicitly assigned",
    "documentary rather than argumentative",
    "numeric backup",
    "keep the appendix focused",
    "limited follow-up detail",
    "tuning chronology",
    "lightweight provenance stub",
    "provenance stub",
    "review-oriented metadata",
    "approved appendix reproducibility table",
    "no new scientific claims were introduced",
    "no new scientific claims",
    "used only the appendix packet",
    "paper readiness",
    "artifact inventory",
    "inventory of intermediate records",
    "claim descriptions auditable",
    "keeps auditability",
    "review handoff",
    "grounding records",
    "operational details traceable",
    "source summaries",
    "submission status",
    "available for downstream review",
    "structured grounding",
    "review status",
    "control-plane language",
    "workflow log",
    "draft a compact abstract",
    "this section motivate",
    "this section scope",
    "this section use",
    "this section synthesize",
    "this section specify",
    "provide a minimal appendix stub",
    "append one lightweight appendix stub",
    "the evidence discussed in this section is limited to",
    "metric names are translated into reader-facing descriptions rather than internal evidence labels",
    "reader-facing descriptions rather than internal evidence labels",
    "stage summaries so reviewers can inspect",
)
_PUBLICATION_PROSE_RAW_ID_RE = re.compile(
    r"\b(?:final_metric|stage_metric|stage_summary|claim_hypothesis|paper_hypothesis)"
    r"(?:_[a-z0-9]+)*\b(?:\s*/\s*\b(?:final_metric|stage_metric|stage_summary|paper_hypothesis)\b)?",
    re.IGNORECASE,
)
_READER_FACING_VISUAL_ALIASES = {
    "main_ablation_effects": ("the ablation figure",),
    "main_result_table": ("the result table",),
    "appendix_repro_table": ("the appendix reproducibility table",),
}
_VISUAL_REFERENCE_SECTION_ORDER = (*SIX_SECTION_ORDER, "appendix")


def _as_dict(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return list(value) if isinstance(value, list) else []


def _as_text(value: Any, default: str = "") -> str:
    return str(value or default).strip()


def _normalize_string_list(values: Any) -> list[str]:
    normalized: list[str] = []
    for value in _as_list(values):
        text = _as_text(value)
        if text and text not in normalized:
            normalized.append(text)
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


def _sha256_payload(payload: Any) -> str:
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


def _sha256_text(text: str) -> str:
    return hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()


def _cleanup_output(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except Exception:
        pass


def _required_json(
    path: Path,
    *,
    label: str,
    expected_schema_version: str,
) -> dict[str, Any]:
    payload = _read_json(path)
    if not payload:
        raise RuntimeError(f"content_review_missing_or_invalid_input:{label}")
    if _as_text(payload.get("schema_version", "")) != expected_schema_version:
        raise RuntimeError(
            f"content_review_schema_mismatch:{label}:{_as_text(payload.get('schema_version', '')) or 'missing'}"
        )
    return payload


def _content_review_output_paths(paths: dict[str, Path]) -> tuple[Path, Path, Path]:
    return (
        Path(paths["content_review_verdict_path"]),
        Path(paths["content_review_issue_packet_path"]),
        Path(paths["content_review_patch_contract_path"]),
    )


def _cleanup_review_outputs(paths: dict[str, Path]) -> None:
    for output_path in _content_review_output_paths(paths):
        _cleanup_output(output_path)


def cleanup_content_review_outputs(*, paths: dict[str, Path]) -> None:
    _cleanup_review_outputs(paths)


def _content_review_identity_refresh_paths(
    paths: dict[str, Path],
) -> tuple[Path, Path, Path, Path]:
    return (
        Path(paths["content_review_full_bundle_path"]).resolve(),
        Path(paths["content_review_verdict_path"]).resolve(),
        Path(paths["content_review_issue_packet_path"]).resolve(),
        Path(paths["content_review_patch_contract_path"]).resolve(),
    )


def _snapshot_content_review_identity_refresh(
    paths: dict[str, Path],
) -> dict[Path, bytes | None]:
    return {
        path: path.read_bytes() if path.exists() else None
        for path in _content_review_identity_refresh_paths(paths)
    }


def _restore_content_review_identity_refresh(
    snapshot: dict[Path, bytes | None],
) -> list[str]:
    rollback_errors: list[str] = []
    for path, payload in snapshot.items():
        try:
            if payload is None:
                path.unlink(missing_ok=True)
            else:
                atomic_write_text(
                    path,
                    payload.decode("utf-8"),
                    encoding="utf-8",
                    newline="",
                )
            restored_payload = path.read_bytes() if path.exists() else None
            if restored_payload != payload:
                raise RuntimeError("byte_verification_failed")
        except Exception as exc:
            rollback_errors.append(
                f"{path.name}:{exc.__class__.__name__}:"
                + (_as_text(exc) or "unknown")
            )
    return rollback_errors


def _build_content_review_bundle(
    *,
    paths: dict[str, Path],
    bundle_path_key: str,
    subflow_id: str,
    display_name: str,
    review_mode: str,
    expected_outputs: list[str],
    conditional_expected_outputs: list[str] | None,
    visible_output_paths: list[str],
    include_review_output_paths: bool,
    include_patch_contract_output_path: bool,
) -> dict[str, Any]:
    governance_inputs = load_and_validate_governance_inputs(
        path_refs=paths,
        error_prefix="content_review",
    )
    plan_path = Path(paths["paper_plan_path"])
    draft_path = Path(paths["paper_codex_v2_path"])
    grounding_path = Path(paths["paper_codex_v2_grounding_path"])
    figure_inventory_path = Path(paths["writeup_inputs_figure_inventory_path"])
    table_inventory_path = Path(paths["writeup_inputs_table_inventory_path"])
    section_packet_paths = {
        section_id: Path(paths[f"writeup_inputs_{section_id}_packet_path"])
        for section_id in SIX_SECTION_ORDER
    }
    appendix_packet_path = Path(paths["writeup_inputs_appendix_packet_path"])
    required_inputs = [
        ("paper_plan", plan_path),
        ("paper_draft", draft_path),
        ("draft_grounding", grounding_path),
        ("figure_inventory", figure_inventory_path),
        ("table_inventory", table_inventory_path),
        *[(f"{section_id}_packet", path) for section_id, path in section_packet_paths.items()],
        ("appendix_packet", appendix_packet_path),
    ]
    missing_inputs = [label for label, path in required_inputs if not path.exists()]
    if missing_inputs:
        raise RuntimeError(
            "content_review_missing_required_inputs:" + ",".join(missing_inputs)
        )
    payload = {
        "schema_version": PAPER_STAGE_V2_CONTENT_REVIEW_BUNDLE_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "subflow_id": subflow_id,
        "display_name": display_name,
        "role": "content_reviewer",
        "review_mode": review_mode,
        "review_scope": [
            "claim_evidence_alignment",
            "figure_text_alignment",
            "table_text_alignment",
            "main_vs_appendix_boundary",
            "formalization_grounding",
            "limitations_risk_preservation",
            "limitations_main_text_leakage",
        ],
        "bundle_path": str(paths[bundle_path_key]),
        "status_file": str(paths["subflows_path"]),
        "paper_plan_path": str(plan_path),
        "paper_draft_path": str(draft_path),
        "paper_draft_sha256": _sha256_file(draft_path),
        "draft_grounding_path": str(grounding_path),
        "draft_grounding_sha256": _sha256_file(grounding_path),
        "figure_inventory_path": str(figure_inventory_path),
        "table_inventory_path": str(table_inventory_path),
        "planner_input_bundle_path": str(paths["planner_input_bundle_path"]),
        "writeup_inputs_bundle_path": str(paths["writeup_inputs_bundle_path"]),
        "submission_readiness_contract_path": governance_inputs[
            "governance_input_paths"
        ]["submission_readiness_contract_path"],
        "reference_exemplar_profile_path": governance_inputs["governance_input_paths"][
            "reference_exemplar_profile_path"
        ],
        "paper_stage_policy_path": governance_inputs["governance_input_paths"][
            "paper_stage_policy_path"
        ],
        "venue_profile_path": governance_inputs["governance_input_paths"][
            "venue_profile_path"
        ],
        "governance_input_paths": governance_inputs["governance_input_paths"],
        "governance_summary": governance_inputs["governance_summary"],
        "main_section_packet_paths": {
            section_id: str(path) for section_id, path in section_packet_paths.items()
        },
        "appendix_packet_path": str(appendix_packet_path),
        "visible_input_paths": [
            governance_inputs["governance_input_paths"][
                "submission_readiness_contract_path"
            ],
            governance_inputs["governance_input_paths"][
                "reference_exemplar_profile_path"
            ],
            governance_inputs["governance_input_paths"]["paper_stage_policy_path"],
            governance_inputs["governance_input_paths"]["venue_profile_path"],
            str(plan_path),
            str(draft_path),
            str(grounding_path),
            str(figure_inventory_path),
            str(table_inventory_path),
            *(str(path) for path in section_packet_paths.values()),
            str(appendix_packet_path),
        ],
        "visible_output_paths": list(visible_output_paths),
        "implemented": True,
        "input_dependencies": [
            "submission_readiness_contract.json",
            "reference_exemplar_profile.json",
            "paper_stage_policy.json",
            "venue_profile.json",
            "paper_plan.json",
            "paper_codex_v2.md",
            "paper_codex_v2_grounding.json",
            "writeup_inputs/figure_inventory.json",
            "writeup_inputs/table_inventory.json",
            "writeup_inputs/section_packets/abstract.json",
            "writeup_inputs/section_packets/introduction.json",
            "writeup_inputs/section_packets/related_work.json",
            "writeup_inputs/section_packets/methodology.json",
            "writeup_inputs/section_packets/experiments.json",
            "writeup_inputs/section_packets/conclusion.json",
            "writeup_inputs/section_packets/appendix.json",
        ],
        "expected_outputs": list(expected_outputs),
    }
    if include_review_output_paths:
        payload["review_verdict_output_path"] = str(paths["content_review_verdict_path"])
        payload["review_issue_packet_output_path"] = str(
            paths["content_review_issue_packet_path"]
        )
    if include_patch_contract_output_path:
        payload["review_patch_contract_output_path"] = str(
            paths["content_review_patch_contract_path"]
        )
    if conditional_expected_outputs:
        payload["conditional_expected_outputs"] = list(
            conditional_expected_outputs
        )
    return payload


def build_content_review_full_bundle(*, paths: dict[str, Path]) -> dict[str, Any]:
    return _build_content_review_bundle(
        paths=paths,
        bundle_path_key="content_review_full_bundle_path",
        subflow_id="content_review_full",
        display_name="content review (full)",
        review_mode="full_read_only",
        expected_outputs=[
            "content_review_verdict.json",
            "content_review_issue_packet.json",
        ],
        conditional_expected_outputs=None,
        visible_output_paths=[
            str(paths["content_review_verdict_path"]),
            str(paths["content_review_issue_packet_path"]),
        ],
        include_review_output_paths=True,
        include_patch_contract_output_path=False,
    )


def build_content_review_patch_loop_bundle(*, paths: dict[str, Path]) -> dict[str, Any]:
    payload = _build_content_review_bundle(
        paths=paths,
        bundle_path_key="content_review_bundle_path",
        subflow_id="content_review_patch_loop",
        display_name="content review patch loop",
        review_mode="bounded_auto_repair",
        expected_outputs=[
            "content_review_verdict.json",
            "content_review_issue_packet.json",
        ],
        conditional_expected_outputs=[
            "paper_codex_v2.md",
            "paper_codex_v2_grounding.json",
            "paper_stage_v2/writer_normalization_record.json",
            "content_review_patch_contract.json",
        ],
        visible_output_paths=[
            str(paths["content_review_verdict_path"]),
            str(paths["content_review_issue_packet_path"]),
            str(paths["paper_codex_v2_path"]),
            str(paths["paper_codex_v2_grounding_path"]),
            str(paths["writer_normalization_record_path"]),
            str(paths["content_review_patch_contract_path"]),
        ],
        include_review_output_paths=True,
        include_patch_contract_output_path=True,
    )
    payload["review_verdict_input_path"] = str(paths["content_review_verdict_path"])
    payload["review_issue_packet_input_path"] = str(
        paths["content_review_issue_packet_path"]
    )
    payload["writer_normalization_record_path"] = str(
        paths["writer_normalization_record_path"]
    )
    payload["allowed_mutation_scope"] = list(PATCH_LOOP_ALLOWED_MUTATIONS)
    payload["forbidden_mutation_scope"] = list(PATCH_LOOP_FORBIDDEN_MUTATIONS)
    payload["visible_input_paths"] = [
        str(paths["content_review_full_bundle_path"]),
        str(paths["content_review_verdict_path"]),
        str(paths["content_review_issue_packet_path"]),
        str(paths["writer_normalization_record_path"]),
        *payload["visible_input_paths"],
    ]
    payload["input_dependencies"] = [
        "content_review_full_bundle.json",
        "content_review_verdict.json",
        "content_review_issue_packet.json",
        "paper_stage_v2/writer_normalization_record.json",
        *payload["input_dependencies"],
    ]
    return payload


def build_content_review_bundle(*, paths: dict[str, Path]) -> dict[str, Any]:
    return build_content_review_patch_loop_bundle(paths=paths)


def _bundle_payload(path: Path) -> dict[str, Any]:
    payload = _read_json(path)
    if not payload:
        raise RuntimeError(f"content_review_missing_or_invalid_bundle:{path.name}")
    if (
        _as_text(payload.get("schema_version", ""))
        != PAPER_STAGE_V2_CONTENT_REVIEW_BUNDLE_SCHEMA_VERSION
    ):
        raise RuntimeError(
            f"content_review_bundle_schema_mismatch:{_as_text(payload.get('schema_version', '')) or 'missing'}"
        )
    return payload


def _load_section_packets(bundle: dict[str, Any]) -> dict[str, dict[str, Any]]:
    packets: dict[str, dict[str, Any]] = {}
    main_section_packet_paths = (
        bundle.get("main_section_packet_paths", {})
        if isinstance(bundle.get("main_section_packet_paths", {}), dict)
        else {}
    )
    for section_id in SIX_SECTION_ORDER:
        packet_path_text = _as_text(main_section_packet_paths.get(section_id, ""))
        if not packet_path_text:
            raise RuntimeError(
                f"content_review_missing_section_packet_path:{section_id}"
            )
        packets[section_id] = _required_json(
            Path(packet_path_text),
            label=f"{section_id}_packet",
            expected_schema_version=PAPER_STAGE_V2_SECTION_SOURCE_PACKET_SCHEMA_VERSION,
        )
    packets["appendix"] = _required_json(
        Path(_as_text(bundle.get("appendix_packet_path", ""))),
        label="appendix_packet",
        expected_schema_version=PAPER_STAGE_V2_SECTION_SOURCE_PACKET_SCHEMA_VERSION,
    )
    return packets


def _load_inputs(bundle: dict[str, Any]) -> dict[str, Any]:
    governance_inputs = load_and_validate_governance_inputs(
        path_refs=bundle,
        error_prefix="content_review",
    )
    assert_governance_input_paths_match(
        expected=governance_inputs["governance_input_paths"],
        actual=bundle.get("governance_input_paths", {}),
        error_code="content_review_governance_input_paths_mismatch",
    )
    assert_governance_summary_match(
        expected=governance_inputs["governance_summary"],
        actual=bundle.get("governance_summary", {}),
        error_code="content_review_governance_summary_mismatch",
    )
    draft_path = Path(_as_text(bundle.get("paper_draft_path", "")))
    grounding_path = Path(_as_text(bundle.get("draft_grounding_path", "")))
    draft_sha256 = _sha256_file(draft_path)
    grounding_sha256 = _sha256_file(grounding_path)
    if not draft_sha256 or draft_sha256 != _as_text(bundle.get("paper_draft_sha256", "")):
        raise RuntimeError("content_review_draft_anchor_mismatch")
    if not grounding_sha256 or grounding_sha256 != _as_text(
        bundle.get("draft_grounding_sha256", "")
    ):
        raise RuntimeError("content_review_grounding_anchor_mismatch")
    paper_plan = _required_json(
        Path(_as_text(bundle.get("paper_plan_path", ""))),
        label="paper_plan",
        expected_schema_version=PAPER_STAGE_V2_PAPER_PLAN_SCHEMA_VERSION,
    )
    validate_paper_plan_payload(
        paper_plan,
        error_prefix="content_review_paper_plan_contract_invalid",
        require_existing_paths=True,
        expected_planner_input_bundle_path=_as_text(
            bundle.get("planner_input_bundle_path", "")
        ),
        expected_writeup_inputs_bundle_path=_as_text(
            bundle.get("writeup_inputs_bundle_path", "")
        ),
    )
    draft_grounding = _required_json(
        grounding_path,
        label="draft_grounding",
        expected_schema_version=PAPER_STAGE_V2_DRAFT_GROUNDING_SCHEMA_VERSION,
    )
    if _as_text(draft_grounding.get("paper_plan_path", "")) != _as_text(
        bundle.get("paper_plan_path", "")
    ):
        raise RuntimeError("content_review_draft_grounding_paper_plan_path_mismatch")
    if _as_text(draft_grounding.get("paper_plan_sha256", "")) != _sha256_payload(
        paper_plan
    ):
        raise RuntimeError("content_review_draft_grounding_paper_plan_sha256_mismatch")
    assert_governance_input_paths_match(
        expected=governance_inputs["governance_input_paths"],
        actual=paper_plan.get("governance_input_paths", {}),
        error_code="content_review_paper_plan_governance_input_paths_mismatch",
    )
    assert_governance_summary_match(
        expected=governance_inputs["governance_summary"],
        actual=paper_plan.get("governance_summary", {}),
        error_code="content_review_paper_plan_governance_summary_mismatch",
    )
    assert_governance_input_paths_match(
        expected=governance_inputs["governance_input_paths"],
        actual=draft_grounding.get("governance_input_paths", {}),
        error_code="content_review_draft_grounding_governance_input_paths_mismatch",
    )
    assert_governance_summary_match(
        expected=governance_inputs["governance_summary"],
        actual=draft_grounding.get("governance_summary", {}),
        error_code="content_review_draft_grounding_governance_summary_mismatch",
    )
    figure_inventory = _required_json(
        Path(_as_text(bundle.get("figure_inventory_path", ""))),
        label="figure_inventory",
        expected_schema_version=PAPER_STAGE_V2_FIGURE_INVENTORY_SCHEMA_VERSION,
    )
    table_inventory = _required_json(
        Path(_as_text(bundle.get("table_inventory_path", ""))),
        label="table_inventory",
        expected_schema_version=PAPER_STAGE_V2_TABLE_INVENTORY_SCHEMA_VERSION,
    )
    packets = _load_section_packets(bundle)
    paper_markdown = draft_path.read_text(encoding="utf-8")
    normalized_markdown = normalize_markdown_to_six_sections(paper_markdown)
    merged_sources = _as_dict(normalized_markdown.get("merged_sources", {}))
    appendix_sections = [
        _as_text(item.get("content", ""))
        for item in _as_list(normalized_markdown.get("appendix_sections", []))
        if isinstance(item, dict) and _as_text(item.get("content", ""))
    ]
    return {
        "paper_plan": paper_plan,
        "paper_stage_policy": governance_inputs["paper_stage_policy"],
        "draft_grounding": draft_grounding,
        "figure_inventory": figure_inventory,
        "table_inventory": table_inventory,
        "section_packets": packets,
        "paper_markdown": paper_markdown,
        "normalized_sections": (
            normalized_markdown.get("sections", {})
            if isinstance(normalized_markdown.get("sections", {}), dict)
            else {}
        ),
        "limitations_text": _as_text(merged_sources.get("limitations", "")),
        "appendix_text": "\n\n".join(appendix_sections).strip(),
        "paper_draft_path": draft_path,
        "paper_draft_sha256": draft_sha256,
        "draft_grounding_path": grounding_path,
        "draft_grounding_sha256": grounding_sha256,
        "governance_input_paths": governance_inputs["governance_input_paths"],
        "governance_summary": governance_inputs["governance_summary"],
    }


def _claim_disposition_by_id(paper_plan: dict[str, Any]) -> dict[str, tuple[str, str]]:
    lookup: dict[str, tuple[str, str]] = {}
    for row in _as_list(paper_plan.get("section_execution_plan", [])):
        if not isinstance(row, dict):
            continue
        section_id = _as_text(row.get("section_id", ""))
        if section_id not in SIX_SECTION_ORDER:
            continue
        for claim_id in _normalize_string_list(row.get("required_claim_ids", [])):
            lookup[claim_id] = (section_id, "main")
    appendix_assignments = _as_dict(paper_plan.get("appendix_assignments", {}))
    for claim_id in _normalize_string_list(appendix_assignments.get("claim_ids", [])):
        lookup[claim_id] = ("appendix", "appendix")
    for row in _as_list(paper_plan.get("claim_decisions", [])):
        if not isinstance(row, dict):
            continue
        claim_id = _as_text(row.get("claim_id", ""))
        if not claim_id or claim_id in lookup:
            continue
        disposition = _as_text(row.get("disposition", ""))
        if disposition not in {"defer", "exclude"}:
            continue
        lookup[claim_id] = (
            _as_text(row.get("section_id", "")),
            disposition,
        )
    return lookup


def _evidence_usages_by_id(paper_plan: dict[str, Any]) -> dict[str, list[tuple[str, str]]]:
    lookup: dict[str, list[tuple[str, str]]] = {}
    for row in _as_list(paper_plan.get("section_execution_plan", [])):
        if not isinstance(row, dict):
            continue
        section_id = _as_text(row.get("section_id", ""))
        if section_id not in SIX_SECTION_ORDER:
            continue
        for evidence_id in _normalize_string_list(row.get("required_evidence_ids", [])):
            decision = (section_id, "main")
            lookup.setdefault(evidence_id, [])
            if decision not in lookup[evidence_id]:
                lookup[evidence_id].append(decision)
        for evidence_id in _normalize_string_list(row.get("summary_evidence_ids", [])):
            decision = (section_id, "support_only")
            lookup.setdefault(evidence_id, [])
            if decision not in lookup[evidence_id]:
                lookup[evidence_id].append(decision)
    appendix_assignments = _as_dict(paper_plan.get("appendix_assignments", {}))
    for evidence_id in _normalize_string_list(appendix_assignments.get("evidence_ids", [])):
        decision = ("appendix", "appendix")
        lookup.setdefault(evidence_id, [])
        if decision not in lookup[evidence_id]:
            lookup[evidence_id].append(decision)
    for row in _as_list(paper_plan.get("evidence_decisions", [])):
        if not isinstance(row, dict):
            continue
        evidence_id = _as_text(row.get("evidence_id", ""))
        if not evidence_id:
            continue
        usage = _as_text(row.get("usage", ""))
        if usage != "do_not_use":
            continue
        decision = (_as_text(row.get("section_id", "")), usage)
        lookup.setdefault(evidence_id, [])
        if decision not in lookup[evidence_id]:
            lookup[evidence_id].append(decision)
    return lookup


def _main_text_evidence_sections(decisions: list[tuple[str, str]]) -> set[str]:
    return {
        section_id
        for section_id, usage in decisions
        if section_id in SIX_SECTION_ORDER and usage in {"main", "support_only"}
    }


def _evidence_has_usage(decisions: list[tuple[str, str]], usage: str) -> bool:
    return any(row_usage == usage for _, row_usage in decisions)


def _main_text_evidence_allowed_in_section(
    *,
    decisions: list[tuple[str, str]],
    section_id: str,
) -> bool:
    main_sections = _main_text_evidence_sections(decisions)
    if section_id in main_sections:
        return True
    return bool(main_sections) and section_id in MAIN_TEXT_SUMMARY_SECTION_IDS


def _main_text_claim_allowed_in_section(
    *,
    planned_section_id: str,
    disposition: str,
    section_id: str,
    used_evidence_ids: list[str],
    evidence_lookup: dict[str, list[tuple[str, str]]],
) -> bool:
    if disposition != "main":
        return False
    if planned_section_id == section_id:
        return True
    if section_id in MAIN_TEXT_SUMMARY_SECTION_IDS:
        return True
    paper_hypothesis_sections = _main_text_evidence_sections(
        evidence_lookup.get("paper_hypothesis", [])
    )
    return (
        section_id in METHOD_CONTEXT_SECTION_IDS
        and "paper_hypothesis" in used_evidence_ids
        and section_id in paper_hypothesis_sections
    )


def _format_decision_sections(decisions: list[tuple[str, str]]) -> str:
    sections = [
        section_id
        for section_id, usage in decisions
        if section_id and usage in {"main", "support_only", "appendix"}
    ]
    return ", ".join(dict.fromkeys(sections)) or "unknown"


def _required_figures_by_section(paper_plan: dict[str, Any]) -> dict[str, set[str]]:
    lookup = {section_id: set() for section_id in ALL_SECTION_IDS}
    for row in _as_list(paper_plan.get("section_execution_plan", [])):
        if not isinstance(row, dict):
            continue
        section_id = _as_text(row.get("section_id", ""))
        if section_id not in lookup:
            continue
        lookup[section_id].update(_normalize_string_list(row.get("required_figure_ids", [])))
        lookup[section_id].update(_normalize_string_list(row.get("required_table_ids", [])))
    appendix_assignments = _as_dict(paper_plan.get("appendix_assignments", {}))
    lookup["appendix"].update(_normalize_string_list(appendix_assignments.get("figure_ids", [])))
    lookup["appendix"].update(_normalize_string_list(appendix_assignments.get("table_ids", [])))
    return lookup


def _figure_lookup(figure_inventory: dict[str, Any]) -> dict[str, dict[str, Any]]:
    lookup: dict[str, dict[str, Any]] = {}
    for row in _as_list(figure_inventory.get("figure_cards", [])):
        if not isinstance(row, dict):
            continue
        figure_id = _as_text(row.get("figure_id", ""))
        if figure_id:
            lookup[figure_id] = row
    return lookup


def _combined_visual_lookup(
    figure_inventory: dict[str, Any],
    table_inventory: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    lookup = _figure_lookup(figure_inventory)
    for row in _as_list(table_inventory.get("table_cards", [])):
        if not isinstance(row, dict):
            continue
        figure_id = _as_text(row.get("figure_id", ""))
        if figure_id:
            lookup[figure_id] = row
    return lookup


def _packet_ids(packet: dict[str, Any], key: str) -> set[str]:
    values: set[str] = set()
    rows = _as_list(packet.get(key, []))
    field_name = {
        "claim_rows": "claim_id",
        "evidence_rows": "evidence_id",
        "figure_rows": "figure_id",
        "table_rows": "figure_id",
    }[key]
    for row in rows:
        if not isinstance(row, dict):
            continue
        value = _as_text(row.get(field_name, ""))
        if value:
            values.add(value)
    return values


def _claim_text_lookup(section_packets: dict[str, dict[str, Any]]) -> dict[str, str]:
    lookup: dict[str, str] = {}
    for packet in section_packets.values():
        for row in _as_list(_as_dict(packet).get("claim_rows", [])):
            if not isinstance(row, dict):
                continue
            claim_id = _as_text(row.get("claim_id", ""))
            claim_text = _as_text(row.get("claim_text", ""))
            if claim_id and claim_text and claim_id not in lookup:
                lookup[claim_id] = claim_text
    return lookup


def _all_evidence_ids(section_packets: dict[str, dict[str, Any]]) -> list[str]:
    evidence_ids: list[str] = []
    for packet in section_packets.values():
        for row in _as_list(_as_dict(packet).get("evidence_rows", [])):
            if not isinstance(row, dict):
                continue
            evidence_id = _as_text(row.get("evidence_id", ""))
            if evidence_id and evidence_id not in evidence_ids:
                evidence_ids.append(evidence_id)
    return evidence_ids


def _normalize_text(text: str) -> str:
    return " ".join(str(text or "").lower().split())


def _normalized_text_mentions_identifier(normalized_text: str, identifier: str) -> bool:
    token = _as_text(identifier).lower()
    if not normalized_text or not token:
        return False
    pattern = re.compile(
        rf"(?<![a-z0-9_]){re.escape(token)}(?![a-z0-9_])",
        flags=re.IGNORECASE,
    )
    return bool(pattern.search(normalized_text))


def _visual_target_section(figure_card: dict[str, Any]) -> str:
    figure_type = _as_text(figure_card.get("figure_type", "")).lower()
    allowed_locations = [
        _as_text(value).lower()
        for value in _as_list(figure_card.get("allowed_locations", []))
        if _as_text(value)
    ]
    if figure_type == "appendix":
        if not allowed_locations or allowed_locations == ["appendix"]:
            return "appendix"
        return ""
    main_allowed_locations = [
        location for location in allowed_locations if location in SIX_SECTION_ORDER
    ]
    if (
        main_allowed_locations
        and len(main_allowed_locations) == 1
        and len(main_allowed_locations) == len(allowed_locations)
    ):
        return main_allowed_locations[0]
    section_key = _as_text(figure_card.get("section_key", "")).lower()
    if section_key in SIX_SECTION_ORDER:
        return section_key
    if section_key == "appendix":
        return "appendix"
    return ""


def _reader_facing_visual_aliases_by_id(
    figure_inventory: dict[str, Any],
    table_inventory: dict[str, Any],
) -> dict[str, list[str]]:
    aliases_by_id: dict[str, list[str]] = {}
    rows_by_kind = {
        "figure": [
            _as_dict(row)
            for row in _as_list(figure_inventory.get("figure_cards", []))
            if isinstance(row, dict)
        ],
        "table": [
            _as_dict(row)
            for row in _as_list(table_inventory.get("table_cards", []))
            if isinstance(row, dict)
        ],
    }
    for visual_kind, rows in rows_by_kind.items():
        visual_index = 0
        for section_id in _VISUAL_REFERENCE_SECTION_ORDER:
            for row in rows:
                figure_id = _as_text(row.get("figure_id", ""))
                if not figure_id or _visual_target_section(row) != section_id:
                    continue
                visual_index += 1
                if visual_kind == "table":
                    aliases_by_id[figure_id] = [
                        f"Table {visual_index}",
                        f"Table~{visual_index}",
                    ]
                else:
                    aliases_by_id[figure_id] = [
                        f"Figure {visual_index}",
                        f"Fig. {visual_index}",
                        f"Figure~{visual_index}",
                        f"Fig.~{visual_index}",
                    ]
    return aliases_by_id


def _reader_facing_visual_aliases(
    figure_card: dict[str, Any],
    *,
    reader_facing_aliases_by_id: dict[str, list[str]] | None = None,
) -> list[str]:
    figure_id = _as_text(figure_card.get("figure_id", ""))
    if isinstance(reader_facing_aliases_by_id, dict):
        aliases = list(reader_facing_aliases_by_id.get(figure_id, []))
    else:
        aliases = list(_READER_FACING_VISUAL_ALIASES.get(figure_id, ()))
    ordered: list[str] = []
    for alias in aliases:
        text = _as_text(alias)
        if text and text not in ordered:
            ordered.append(text)
    return ordered


def _section_mentions_figure(
    section_text: str,
    figure_card: dict[str, Any],
    *,
    reader_facing_aliases_by_id: dict[str, list[str]] | None = None,
    include_reader_facing_aliases: bool = True,
) -> bool:
    normalized_text = _normalize_text(section_text)
    if not normalized_text:
        return False
    aliases = [
        _as_text(figure_card.get("figure_id", "")).lower(),
        Path(_as_text(figure_card.get("figure_path", ""))).name.lower(),
        Path(_as_text(_as_dict(figure_card.get("asset_paths", {})).get("png_path", ""))).name.lower(),
        Path(_as_text(_as_dict(figure_card.get("asset_paths", {})).get("png_path", ""))).stem.lower(),
        Path(_as_text(figure_card.get("figure_path", ""))).stem.lower(),
    ]
    if include_reader_facing_aliases:
        aliases[1:1] = _reader_facing_visual_aliases(
            figure_card,
            reader_facing_aliases_by_id=reader_facing_aliases_by_id,
        )
    for alias in aliases:
        alias = alias.strip()
        if alias and _normalized_text_mentions_identifier(normalized_text, alias):
            return True
    return False


def _visual_kind(figure_card: dict[str, Any]) -> str:
    if _as_text(figure_card.get("artifact_kind", "")).lower() == "table":
        return "table"
    return "figure"


def _visual_alignment_category(figure_card: dict[str, Any]) -> str:
    return "table_text_alignment" if _visual_kind(figure_card) == "table" else "figure_text_alignment"


def _visual_noun(figure_card: dict[str, Any]) -> str:
    return "table" if _visual_kind(figure_card) == "table" else "figure"


def _issue(
    *,
    severity: str,
    category: str,
    section_id: str,
    summary: str,
    detail: str,
    required_action: str,
    related_claim_ids: list[str] | None = None,
    related_evidence_ids: list[str] | None = None,
    related_figure_ids: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "severity": severity,
        "category": category,
        "section_id": section_id,
        "summary": summary,
        "detail": detail,
        "required_action": required_action,
        "related_claim_ids": _normalize_string_list(related_claim_ids or []),
        "related_evidence_ids": _normalize_string_list(related_evidence_ids or []),
        "related_figure_ids": _normalize_string_list(related_figure_ids or []),
    }


def _content_review_issue_fingerprint(issue: dict[str, Any]) -> str:
    identity = {
        "severity": _normalize_text(_as_text(issue.get("severity", ""))),
        "category": _normalize_text(_as_text(issue.get("category", ""))),
        "section_id": _normalize_text(_as_text(issue.get("section_id", ""))),
        "summary": _normalize_text(_as_text(issue.get("summary", ""))),
        "detail": _normalize_text(_as_text(issue.get("detail", ""))),
        "required_action": _normalize_text(
            _as_text(issue.get("required_action", ""))
        ),
        "related_claim_ids": sorted(
            _normalize_string_list(issue.get("related_claim_ids", []))
        ),
        "related_evidence_ids": sorted(
            _normalize_string_list(issue.get("related_evidence_ids", []))
        ),
        "related_figure_ids": sorted(
            _normalize_string_list(issue.get("related_figure_ids", []))
        ),
    }
    return hashlib.sha256(
        json.dumps(
            identity,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def _content_review_issue_identity_refresh_required(
    issues: list[dict[str, Any]],
) -> bool:
    for issue in issues:
        if not isinstance(issue, dict):
            return True
        fingerprint = _content_review_issue_fingerprint(issue)
        if issue.get("issue_fingerprint") != fingerprint or issue.get(
            "issue_id"
        ) != f"content_review_issue_{fingerprint[:20]}":
            return True
    return False


def _dedupe_and_number_issues(issues: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ordered: list[dict[str, Any]] = []
    seen: set[str] = set()
    for issue in issues:
        fingerprint = _content_review_issue_fingerprint(issue)
        if fingerprint in seen:
            continue
        seen.add(fingerprint)
        issue["issue_fingerprint"] = fingerprint
        issue["issue_id"] = f"content_review_issue_{fingerprint[:20]}"
        issue["status"] = "open"
        ordered.append(issue)
    return ordered


def _publication_prose_hygiene_hits(section_text: str) -> list[str]:
    text = _as_text(section_text)
    if not text:
        return []
    normalized_text = _normalize_text(text)
    hits: list[str] = []
    for phrase in _PUBLICATION_PROSE_CONTROL_PHRASES:
        if phrase in normalized_text:
            hits.append(phrase)
    for match in _PUBLICATION_PROSE_RAW_ID_RE.finditer(text):
        token = _as_text(match.group(0))
        if token and token not in hits:
            hits.append(token)
    return hits


_FORMALIZATION_REVIEW_SECTION_IDS = ("methodology", "experiments", "appendix")
_FORMALIZATION_DOMAIN_TERM_GUARDS = (
    "CASP",
    "ESMFold",
    "RMSD",
    "TM-score",
    "Angstrom",
)


def _normalize_formula_for_matching(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _domain_term_pattern(term: str) -> re.Pattern[str]:
    def _guard_pattern(body: str) -> re.Pattern[str]:
        return re.compile(
            rf"(?<![A-Za-z0-9]){body}(?![A-Za-z0-9])",
            re.IGNORECASE,
        )

    if term == "CASP":
        return _guard_pattern(r"CASP\d*")
    if term == "TM-score":
        return _guard_pattern(r"TM[-_ ]score")
    return _guard_pattern(re.escape(term))


def _contains_guarded_domain_term(text: str, term: str) -> bool:
    if not text:
        return False
    return bool(_domain_term_pattern(term).search(text))


def _formalization_rows_by_section(
    section_packets: dict[str, dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    rows_by_section: dict[str, list[dict[str, Any]]] = {
        section_id: [] for section_id in _FORMALIZATION_REVIEW_SECTION_IDS
    }
    for section_id in _FORMALIZATION_REVIEW_SECTION_IDS:
        packet = _as_dict(section_packets.get(section_id, {}))
        for candidate in _as_list(packet.get("formalization_rows", [])):
            row = _as_dict(candidate)
            if _as_text(row.get("latex", "")):
                rows_by_section[section_id].append(row)
    return rows_by_section


def _collect_unsupported_domain_term_issues(
    *,
    section_packets: dict[str, dict[str, Any]],
    reviewable_text_by_section: dict[str, str],
) -> list[dict[str, Any]]:
    packet_support_text = json.dumps(
        section_packets,
        ensure_ascii=False,
        sort_keys=True,
    )
    issues: list[dict[str, Any]] = []
    for term in _FORMALIZATION_DOMAIN_TERM_GUARDS:
        if _contains_guarded_domain_term(packet_support_text, term):
            continue
        for section_id, section_text in reviewable_text_by_section.items():
            if not _contains_guarded_domain_term(section_text, term):
                continue
            issues.append(
                _issue(
                    severity="blocking",
                    category="formalization_grounding",
                    section_id=section_id,
                    summary="Draft introduces an unsupported domain-specific formalization term.",
                    detail=(
                        f"Reviewable section `{section_id}` contains `{term}`, but that term is absent from "
                        "the contract-visible section packets and formalization_rows."
                    ),
                    required_action="remove_unsupported_domain_term",
                )
            )
    return issues


def _collect_formalization_review_issues(
    *,
    section_packets: dict[str, dict[str, Any]],
    reviewable_text_by_section: dict[str, str],
) -> list[dict[str, Any]]:
    rows_by_section = _formalization_rows_by_section(section_packets)
    if not any(rows_by_section.values()):
        return []
    issues: list[dict[str, Any]] = []
    target_text_by_section = {
        section_id: _normalize_formula_for_matching(section_text)
        for section_id, section_text in reviewable_text_by_section.items()
        if section_id in _FORMALIZATION_REVIEW_SECTION_IDS
    }
    all_text_by_section = {
        section_id: _normalize_formula_for_matching(section_text)
        for section_id, section_text in reviewable_text_by_section.items()
    }
    allowed_sections_by_formula: dict[str, set[str]] = {}
    row_by_formula: dict[tuple[str, str], dict[str, Any]] = {}
    for section_id, rows in rows_by_section.items():
        for row in rows:
            latex = _as_text(row.get("latex", ""))
            normalized_latex = _normalize_formula_for_matching(latex)
            if not normalized_latex:
                continue
            allowed_sections_by_formula.setdefault(normalized_latex, set()).add(
                section_id
            )
            row_by_formula[(section_id, normalized_latex)] = row
            if not bool(row.get("required_for_main_text", False)):
                continue
            target_text = target_text_by_section.get(section_id, "")
            if normalized_latex in target_text:
                continue
            formula_id = _as_text(row.get("formula_id", ""), default="unknown_formula")
            issues.append(
                _issue(
                    severity="blocking",
                    category="formalization_grounding",
                    section_id=section_id,
                    summary="Required grounded formula is absent from its target section.",
                    detail=(
                        f"{SECTION_TITLES.get(section_id, section_id)} is missing required grounded formula "
                        f"`{formula_id}` from its section packet formalization_rows."
                    ),
                    required_action="add_grounded_formalization",
                    related_claim_ids=_normalize_string_list(
                        row.get("linked_claim_ids", [])
                    ),
                    related_evidence_ids=_normalize_string_list(
                        row.get("linked_evidence_ids", [])
                    ),
                )
            )
    for normalized_latex, allowed_sections in allowed_sections_by_formula.items():
        for section_id, section_text in all_text_by_section.items():
            if section_id in allowed_sections or normalized_latex not in section_text:
                continue
            source_section = sorted(allowed_sections)[0]
            row = _as_dict(row_by_formula.get((source_section, normalized_latex), {}))
            formula_id = _as_text(row.get("formula_id", ""), default="unknown_formula")
            issues.append(
                _issue(
                    severity="blocking",
                    category="formalization_grounding",
                    section_id=section_id,
                    summary="Grounded formula appears outside its target section.",
                    detail=(
                        f"{SECTION_TITLES.get(section_id, section_id)} contains formula "
                        f"`{formula_id}` even though formalization_rows assign it to "
                        f"`{', '.join(sorted(allowed_sections))}`."
                    ),
                    required_action="move_to_assigned_section",
                    related_claim_ids=_normalize_string_list(
                        row.get("linked_claim_ids", [])
                    ),
                    related_evidence_ids=_normalize_string_list(
                        row.get("linked_evidence_ids", [])
                    ),
                )
            )
    return issues


def _collect_actionable_issues(bundle: dict[str, Any], loaded: dict[str, Any]) -> list[dict[str, Any]]:
    paper_plan = loaded["paper_plan"]
    draft_grounding = loaded["draft_grounding"]
    section_packets = loaded["section_packets"]
    normalized_sections = loaded["normalized_sections"]
    limitations_text = _as_text(loaded.get("limitations_text", ""))
    appendix_text = _as_text(loaded.get("appendix_text", ""))
    figure_lookup = _combined_visual_lookup(
        loaded["figure_inventory"],
        loaded["table_inventory"],
    )
    reader_facing_aliases_by_id = _reader_facing_visual_aliases_by_id(
        loaded["figure_inventory"],
        loaded["table_inventory"],
    )
    claim_lookup = _claim_disposition_by_id(paper_plan)
    evidence_lookup = _evidence_usages_by_id(paper_plan)
    required_figures = _required_figures_by_section(paper_plan)
    claim_text_lookup = _claim_text_lookup(section_packets)
    all_evidence_ids = _all_evidence_ids(section_packets)
    grounded_sections = {
        _as_text(row.get("section_id", "")): row
        for row in _as_list(draft_grounding.get("sections", []))
        if isinstance(row, dict) and _as_text(row.get("section_id", ""))
    }
    appendix_stub = _as_dict(draft_grounding.get("appendix_stub", {}))
    issues: list[dict[str, Any]] = []

    for section_id in SIX_SECTION_ORDER:
        grounded_row = _as_dict(grounded_sections.get(section_id, {}))
        if not grounded_row:
            raise RuntimeError(f"content_review_missing_grounding_section:{section_id}")
        packet = _as_dict(section_packets.get(section_id, {}))
        packet_figure_ids = _packet_ids(packet, "figure_rows") | _packet_ids(
            packet,
            "table_rows",
        )
        used_claim_ids = _normalize_string_list(grounded_row.get("used_claim_ids", []))
        used_evidence_ids = _normalize_string_list(grounded_row.get("used_evidence_ids", []))
        used_figure_ids = _normalize_string_list(grounded_row.get("used_figure_ids", []))

        missing_figure_ids = [
            figure_id for figure_id in used_figure_ids if figure_id not in packet_figure_ids
        ]
        if missing_figure_ids:
            issues.append(
                _issue(
                    severity="blocking",
                    category="figure_text_alignment",
                    section_id=section_id,
                    summary="Grounded figures are outside the section packet scope.",
                    detail=(
                        f"{SECTION_TITLES[section_id]} references figure ids that are not in its V2 source packet: "
                        + ", ".join(missing_figure_ids)
                    ),
                    required_action="fix_figure_reference",
                    related_figure_ids=missing_figure_ids,
                )
            )

        for claim_id in used_claim_ids:
            planned_section_id, disposition = claim_lookup.get(claim_id, ("", ""))
            if disposition == "appendix":
                issues.append(
                    _issue(
                        severity="blocking",
                        category="main_vs_appendix_boundary",
                        section_id=section_id,
                        summary="Main-text grounding violates the plan boundary.",
                        detail=(
                            f"{SECTION_TITLES[section_id]} still uses claim `{claim_id}` even though the plan assigned it to "
                            f"`{planned_section_id or disposition or 'out_of_scope'}`."
                        ),
                        required_action="move_to_appendix",
                        related_claim_ids=[claim_id],
                    )
                )
            elif disposition in {"defer", "exclude"}:
                issues.append(
                    _issue(
                        severity="blocking",
                        category="claim_evidence_alignment",
                        section_id=section_id,
                        summary="Main-text grounding preserves a deferred or excluded claim.",
                        detail=(
                            f"{SECTION_TITLES[section_id]} still uses claim `{claim_id}` even though the plan marked it as `{disposition}`."
                        ),
                        required_action="remove_from_main_text",
                        related_claim_ids=[claim_id],
                    )
                )
            elif disposition == "main" and not _main_text_claim_allowed_in_section(
                planned_section_id=planned_section_id,
                disposition=disposition,
                section_id=section_id,
                used_evidence_ids=used_evidence_ids,
                evidence_lookup=evidence_lookup,
            ):
                issues.append(
                    _issue(
                        severity="blocking",
                        category="claim_evidence_alignment",
                        section_id=section_id,
                        summary="Main-text grounding places a claim in the wrong section.",
                        detail=(
                            f"{SECTION_TITLES[section_id]} still uses claim `{claim_id}` even though the plan assigned it to main section `{planned_section_id or 'unknown'}`."
                        ),
                        required_action="move_to_assigned_section",
                        related_claim_ids=[claim_id],
                    )
                )

        for evidence_id in used_evidence_ids:
            decisions = evidence_lookup.get(evidence_id, [])
            if _evidence_has_usage(decisions, "do_not_use"):
                issues.append(
                    _issue(
                        severity="blocking",
                        category="claim_evidence_alignment",
                        section_id=section_id,
                        summary="Main-text grounding preserves do-not-use evidence.",
                        detail=(
                            f"{SECTION_TITLES[section_id]} still uses evidence `{evidence_id}` even though the plan marked it as `do_not_use`."
                        ),
                        required_action="remove_from_main_text",
                        related_evidence_ids=[evidence_id],
                    )
                )
            elif decisions and not _main_text_evidence_sections(decisions):
                issues.append(
                    _issue(
                        severity="blocking",
                        category="main_vs_appendix_boundary",
                        section_id=section_id,
                        summary="Main-text evidence violates the plan boundary.",
                        detail=(
                            f"{SECTION_TITLES[section_id]} still uses evidence `{evidence_id}` even though the plan assigned it to "
                            f"`{_format_decision_sections(decisions) or 'out_of_scope'}`."
                        ),
                        required_action="move_to_appendix",
                        related_evidence_ids=[evidence_id],
                    )
                )
            elif decisions and not _main_text_evidence_allowed_in_section(
                decisions=decisions,
                section_id=section_id,
            ):
                issues.append(
                    _issue(
                        severity="blocking",
                        category="claim_evidence_alignment",
                        section_id=section_id,
                        summary="Main-text grounding places evidence in the wrong section.",
                        detail=(
                            f"{SECTION_TITLES[section_id]} still uses evidence `{evidence_id}` even though the plan assigned it to section `{_format_decision_sections(decisions)}`."
                        ),
                        required_action="move_to_assigned_section",
                        related_evidence_ids=[evidence_id],
                    )
                )

        if (
            section_id in {"methodology", "experiments", "conclusion"}
            and used_claim_ids
            and not used_evidence_ids
        ):
            issues.append(
                _issue(
                    severity="major",
                    category="claim_evidence_alignment",
                    section_id=section_id,
                    summary="Grounded claims are missing evidence handoff ids.",
                    detail=(
                        f"{SECTION_TITLES[section_id]} grounds claims but does not preserve any used_evidence_ids in draft grounding."
                    ),
                    required_action="revise_section_grounding",
                    related_claim_ids=used_claim_ids,
                )
            )

        section_text = _as_text(normalized_sections.get(section_id, ""))
        normalized_section_text = _normalize_text(section_text)
        for claim_id, claim_text in claim_text_lookup.items():
            if claim_id in used_claim_ids:
                continue
            if not claim_text or _normalize_text(claim_text) not in normalized_section_text:
                continue
            planned_section_id, disposition = claim_lookup.get(claim_id, ("", ""))
            if disposition == "appendix":
                issues.append(
                    _issue(
                        severity="blocking",
                        category="main_vs_appendix_boundary",
                        section_id=section_id,
                        summary="Main-text section leaks a non-main claim that is not preserved in grounding.",
                        detail=(
                            f"{SECTION_TITLES[section_id]} mentions claim `{claim_id}` in the draft text, but grounding does not preserve it and the plan marked it as `{disposition}`."
                        ),
                        required_action="move_to_appendix",
                        related_claim_ids=[claim_id],
                    )
                )
            elif disposition in {"defer", "exclude"}:
                issues.append(
                    _issue(
                        severity="blocking",
                        category="claim_evidence_alignment",
                        section_id=section_id,
                        summary="Draft text contains a deferred or excluded claim that grounding omitted.",
                        detail=(
                            f"{SECTION_TITLES[section_id]} mentions claim `{claim_id}` in the draft text, but grounding omits it and the plan marked it as `{disposition}`."
                        ),
                        required_action="remove_from_main_text",
                        related_claim_ids=[claim_id],
                    )
                )
            elif planned_section_id == section_id:
                issues.append(
                    _issue(
                        severity="major",
                        category="claim_evidence_alignment",
                        section_id=section_id,
                        summary="Draft text contains an ungrounded in-scope claim.",
                        detail=(
                            f"{SECTION_TITLES[section_id]} mentions claim `{claim_id}` in the draft text, but grounding omits it."
                        ),
                        required_action="revise_section_grounding",
                        related_claim_ids=[claim_id],
                    )
                )
            elif disposition == "main" and planned_section_id:
                issues.append(
                    _issue(
                        severity="blocking",
                        category="claim_evidence_alignment",
                        section_id=section_id,
                        summary="Draft text contains a claim assigned to another main section, but grounding omits it.",
                        detail=(
                            f"{SECTION_TITLES[section_id]} mentions claim `{claim_id}` in the draft text, but the plan assigned it to main section `{planned_section_id}` and grounding omits it here."
                        ),
                        required_action="move_to_assigned_section",
                        related_claim_ids=[claim_id],
                    )
                )
        for evidence_id in all_evidence_ids:
            if evidence_id in used_evidence_ids:
                continue
            if not _normalized_text_mentions_identifier(
                normalized_section_text,
                evidence_id,
            ):
                continue
            decisions = evidence_lookup.get(evidence_id, [])
            if _evidence_has_usage(decisions, "do_not_use"):
                issues.append(
                    _issue(
                        severity="blocking",
                        category="claim_evidence_alignment",
                        section_id=section_id,
                        summary="Draft text contains do-not-use evidence that grounding omitted.",
                        detail=(
                            f"{SECTION_TITLES[section_id]} mentions evidence `{evidence_id}` in the draft text, but grounding omits it and the plan marked it as `do_not_use`."
                        ),
                        required_action="remove_from_main_text",
                        related_evidence_ids=[evidence_id],
                    )
                )
            elif decisions and not _main_text_evidence_sections(decisions):
                issues.append(
                    _issue(
                        severity="blocking",
                        category="main_vs_appendix_boundary",
                        section_id=section_id,
                        summary="Main-text section leaks appendix-only evidence not preserved in grounding.",
                        detail=(
                            f"{SECTION_TITLES[section_id]} mentions evidence `{evidence_id}` in the draft text, but grounding omits it and the plan marked it as appendix-only."
                        ),
                        required_action="move_to_appendix",
                        related_evidence_ids=[evidence_id],
                    )
                )
            elif decisions and _main_text_evidence_allowed_in_section(
                decisions=decisions,
                section_id=section_id,
            ):
                issues.append(
                    _issue(
                        severity="major",
                        category="claim_evidence_alignment",
                        section_id=section_id,
                        summary="Draft text contains in-scope evidence that grounding omitted.",
                        detail=(
                            f"{SECTION_TITLES[section_id]} mentions evidence `{evidence_id}` in the draft text, but grounding omits it."
                        ),
                        required_action="revise_section_grounding",
                        related_evidence_ids=[evidence_id],
                    )
                )
            elif decisions and _main_text_evidence_sections(decisions):
                issues.append(
                    _issue(
                        severity="blocking",
                        category="claim_evidence_alignment",
                        section_id=section_id,
                        summary="Draft text contains evidence assigned to another main section, but grounding omits it.",
                        detail=(
                            f"{SECTION_TITLES[section_id]} mentions evidence `{evidence_id}` in the draft text, but the plan assigned it to section `{_format_decision_sections(decisions)}` and grounding omits it here."
                        ),
                        required_action="move_to_assigned_section",
                        related_evidence_ids=[evidence_id],
                    )
                )
        for figure_id in used_figure_ids:
            figure_card = _as_dict(figure_lookup.get(figure_id, {}))
            if not figure_card:
                continue
            visual_noun = _visual_noun(figure_card)
            alignment_category = _visual_alignment_category(figure_card)
            allowed_locations = _normalize_string_list(figure_card.get("allowed_locations", []))
            if allowed_locations and section_id not in allowed_locations:
                required_action = (
                    "move_to_appendix"
                    if _as_text(figure_card.get("figure_type", "")) == "appendix"
                    else "move_to_assigned_section"
                )
                issues.append(
                    _issue(
                        severity="blocking",
                        category="main_vs_appendix_boundary",
                        section_id=section_id,
                        summary="Figure location violates the V2 section boundary.",
                        detail=(
                            f"Figure `{figure_id}` is grounded in `{section_id}` but allowed only in "
                            + ", ".join(allowed_locations)
                        ),
                        required_action=required_action,
                        related_figure_ids=[figure_id],
                    )
                )
            if _as_text(figure_card.get("figure_type", "")) == "appendix":
                issues.append(
                    _issue(
                        severity="blocking",
                        category="main_vs_appendix_boundary",
                        section_id=section_id,
                        summary=f"Appendix-only {visual_noun} leaked into the main text.",
                        detail=(
                            f"Main section `{section_id}` still grounds appendix-only {visual_noun} `{figure_id}`."
                        ),
                        required_action="move_to_appendix",
                        related_figure_ids=[figure_id],
                    )
                )
            if not _section_mentions_figure(
                section_text,
                figure_card,
                reader_facing_aliases_by_id=reader_facing_aliases_by_id,
            ):
                issues.append(
                    _issue(
                        severity="blocking",
                        category=alignment_category,
                        section_id=section_id,
                        summary=f"Grounded {visual_noun} is not reflected in the section text.",
                        detail=(
                            f"{SECTION_TITLES[section_id]} grounds {visual_noun} `{figure_id}` but the section text does not mention a stable {visual_noun} alias."
                        ),
                        required_action=(
                            "fix_table_reference"
                            if visual_noun == "table"
                            else "fix_figure_reference"
                        ),
                        related_figure_ids=[figure_id],
                    )
                )
        for figure_id, figure_card in figure_lookup.items():
            if figure_id in used_figure_ids:
                continue
            if not _section_mentions_figure(
                section_text,
                figure_card,
                reader_facing_aliases_by_id=reader_facing_aliases_by_id,
                include_reader_facing_aliases=False,
            ):
                continue
            visual_noun = _visual_noun(figure_card)
            alignment_category = _visual_alignment_category(figure_card)
            allowed_locations = _normalize_string_list(figure_card.get("allowed_locations", []))
            if _as_text(figure_card.get("figure_type", "")) == "appendix" or (
                allowed_locations and section_id not in allowed_locations
            ):
                required_action = (
                    "move_to_appendix"
                    if _as_text(figure_card.get("figure_type", "")) == "appendix"
                    else "move_to_assigned_section"
                )
                issues.append(
                    _issue(
                        severity="blocking",
                        category="main_vs_appendix_boundary",
                        section_id=section_id,
                        summary=f"Main-text section mentions an out-of-scope {visual_noun} that is not preserved in grounding.",
                        detail=(
                            f"{SECTION_TITLES[section_id]} mentions {visual_noun} `{figure_id}` in the draft text, but grounding omits it and the {visual_noun} is not allowed in this section."
                        ),
                        required_action=required_action,
                        related_figure_ids=[figure_id],
                    )
                )
            elif figure_id in required_figures.get(section_id, set()):
                issues.append(
                    _issue(
                        severity="major",
                        category=alignment_category,
                        section_id=section_id,
                        summary=f"Draft text mentions a required {visual_noun} that grounding omitted.",
                        detail=(
                            f"{SECTION_TITLES[section_id]} mentions required {visual_noun} `{figure_id}` in the draft text, but grounding omits it."
                        ),
                        required_action=(
                            "fix_table_reference"
                            if visual_noun == "table"
                            else "fix_figure_reference"
                        ),
                        related_figure_ids=[figure_id],
                    )
                )

        required_section_figures = required_figures.get(section_id, set())
        ungrounded_required_figures = [
            figure_id
            for figure_id in required_section_figures
            if figure_id not in set(used_figure_ids)
        ]
        ungrounded_required_tables = [
            figure_id
            for figure_id in ungrounded_required_figures
            if _visual_noun(_as_dict(figure_lookup.get(figure_id, {}))) == "table"
        ]
        ungrounded_required_charts = [
            figure_id
            for figure_id in ungrounded_required_figures
            if figure_id not in set(ungrounded_required_tables)
        ]
        if ungrounded_required_charts:
            issues.append(
                _issue(
                    severity="blocking",
                    category="figure_text_alignment",
                    section_id=section_id,
                    summary="Required figures were dropped from the grounded section.",
                    detail=(
                        f"{SECTION_TITLES[section_id]} is missing required grounded figures from the paper plan: "
                        + ", ".join(ungrounded_required_charts)
                    ),
                    required_action="fix_figure_reference",
                    related_figure_ids=ungrounded_required_charts,
                )
            )
        if ungrounded_required_tables:
            issues.append(
                _issue(
                    severity="blocking",
                    category="table_text_alignment",
                    section_id=section_id,
                    summary="Required tables were dropped from the grounded section.",
                    detail=(
                        f"{SECTION_TITLES[section_id]} is missing required grounded tables from the paper plan: "
                        + ", ".join(ungrounded_required_tables)
                    ),
                    required_action="fix_table_reference",
                    related_figure_ids=ungrounded_required_tables,
                )
            )

    appendix_packet = _as_dict(section_packets.get("appendix", {}))
    appendix_figure_ids = _packet_ids(appendix_packet, "figure_rows") | _packet_ids(
        appendix_packet,
        "table_rows",
    )
    appendix_used_claim_ids = _normalize_string_list(appendix_stub.get("used_claim_ids", []))
    appendix_used_evidence_ids = _normalize_string_list(appendix_stub.get("used_evidence_ids", []))
    appendix_used_figure_ids = _normalize_string_list(appendix_stub.get("used_figure_ids", []))
    normalized_appendix_text = _normalize_text(appendix_text)
    for claim_id in appendix_used_claim_ids:
        planned_section_id, disposition = claim_lookup.get(claim_id, ("", ""))
        if disposition != "appendix" or planned_section_id != "appendix":
            issues.append(
                _issue(
                    severity="blocking",
                    category="main_vs_appendix_boundary",
                    section_id="appendix",
                    summary="Appendix grounding violates the plan boundary.",
                    detail=(
                        f"Appendix still uses claim `{claim_id}` even though the plan assigned it to "
                        f"`{planned_section_id or disposition or 'out_of_scope'}`."
                    ),
                    required_action="remove_from_appendix",
                    related_claim_ids=[claim_id],
                )
            )
    for evidence_id in appendix_used_evidence_ids:
        decisions = evidence_lookup.get(evidence_id, [])
        if ("appendix", "appendix") not in decisions:
            issues.append(
                _issue(
                    severity="blocking",
                    category="main_vs_appendix_boundary",
                    section_id="appendix",
                    summary="Appendix evidence violates the plan boundary.",
                    detail=(
                        f"Appendix still uses evidence `{evidence_id}` even though the plan assigned it to "
                        f"`{_format_decision_sections(decisions) or 'out_of_scope'}`."
                    ),
                    required_action="remove_from_appendix",
                    related_evidence_ids=[evidence_id],
                )
            )
    for figure_id in appendix_used_figure_ids:
        figure_card = _as_dict(figure_lookup.get(figure_id, {}))
        allowed_locations = _normalize_string_list(figure_card.get("allowed_locations", []))
        if figure_id not in appendix_figure_ids:
            issues.append(
                _issue(
                    severity="blocking",
                    category="figure_text_alignment",
                    section_id="appendix",
                    summary="Appendix grounding is outside the appendix packet scope.",
                    detail=f"Appendix references figure `{figure_id}` but it is not present in appendix packet inputs.",
                    required_action="fix_figure_reference",
                    related_figure_ids=[figure_id],
                )
            )
        if allowed_locations and "appendix" not in allowed_locations:
            issues.append(
                _issue(
                    severity="blocking",
                    category="main_vs_appendix_boundary",
                    section_id="appendix",
                    summary="Appendix figure violates the allowed location boundary.",
                    detail=(
                        f"Appendix uses figure `{figure_id}` even though its allowed locations are "
                        + ", ".join(allowed_locations)
                    ),
                    required_action="remove_from_appendix",
                    related_figure_ids=[figure_id],
                )
            )
    missing_appendix_required_figures = [
        figure_id
        for figure_id in required_figures.get("appendix", set())
        if figure_id not in set(appendix_used_figure_ids)
    ]
    if missing_appendix_required_figures:
        missing_appendix_tables = [
            figure_id
            for figure_id in missing_appendix_required_figures
            if _visual_noun(_as_dict(figure_lookup.get(figure_id, {}))) == "table"
        ]
        missing_appendix_figures = [
            figure_id
            for figure_id in missing_appendix_required_figures
            if figure_id not in set(missing_appendix_tables)
        ]
        if missing_appendix_figures:
            issues.append(
                _issue(
                    severity="blocking",
                    category="figure_text_alignment",
                    section_id="appendix",
                    summary="Required appendix figures were dropped from appendix grounding.",
                    detail=(
                        "Appendix is missing required grounded figures from the paper plan: "
                        + ", ".join(missing_appendix_figures)
                    ),
                    required_action="fix_figure_reference",
                    related_figure_ids=missing_appendix_figures,
                )
            )
        if missing_appendix_tables:
            issues.append(
                _issue(
                    severity="blocking",
                    category="table_text_alignment",
                    section_id="appendix",
                    summary="Required appendix tables were dropped from appendix grounding.",
                    detail=(
                        "Appendix is missing required grounded tables from the paper plan: "
                        + ", ".join(missing_appendix_tables)
                    ),
                    required_action="fix_table_reference",
                    related_figure_ids=missing_appendix_tables,
                )
            )
    for claim_id, claim_text in claim_text_lookup.items():
        if claim_id in appendix_used_claim_ids:
            continue
        if not claim_text or _normalize_text(claim_text) not in normalized_appendix_text:
            continue
        planned_section_id, disposition = claim_lookup.get(claim_id, ("", ""))
        if disposition == "appendix" and planned_section_id == "appendix":
            issues.append(
                _issue(
                    severity="major",
                    category="claim_evidence_alignment",
                    section_id="appendix",
                    summary="Appendix text contains in-scope claim that grounding omitted.",
                    detail=(
                        f"Appendix mentions claim `{claim_id}` in the draft text, but grounding omits it."
                    ),
                    required_action="revise_section_grounding",
                    related_claim_ids=[claim_id],
                )
            )
        else:
            issues.append(
                _issue(
                    severity="blocking",
                    category="main_vs_appendix_boundary",
                    section_id="appendix",
                    summary="Appendix text contains an out-of-scope claim not preserved in grounding.",
                    detail=(
                        f"Appendix mentions claim `{claim_id}` in the draft text, but grounding omits it and the plan did not assign it to appendix."
                    ),
                    required_action="remove_from_appendix",
                    related_claim_ids=[claim_id],
                )
            )
    for evidence_id in all_evidence_ids:
        if evidence_id in appendix_used_evidence_ids:
            continue
        if not _normalized_text_mentions_identifier(
            normalized_appendix_text,
            evidence_id,
        ):
            continue
        decisions = evidence_lookup.get(evidence_id, [])
        if ("appendix", "appendix") in decisions:
            issues.append(
                _issue(
                    severity="major",
                    category="claim_evidence_alignment",
                    section_id="appendix",
                    summary="Appendix text contains in-scope evidence that grounding omitted.",
                    detail=(
                        f"Appendix mentions evidence `{evidence_id}` in the draft text, but grounding omits it."
                    ),
                    required_action="revise_section_grounding",
                    related_evidence_ids=[evidence_id],
                )
            )
        else:
            issues.append(
                _issue(
                    severity="blocking",
                    category="main_vs_appendix_boundary",
                    section_id="appendix",
                    summary="Appendix text contains out-of-scope evidence not preserved in grounding.",
                    detail=(
                        f"Appendix mentions evidence `{evidence_id}` in the draft text, but grounding omits it and the plan did not assign it to appendix."
                    ),
                    required_action="remove_from_appendix",
                    related_evidence_ids=[evidence_id],
                )
            )
    known_risks = _normalize_string_list(paper_plan.get("known_risks", []))
    remaining_risks = _normalize_string_list(draft_grounding.get("remaining_risks", []))
    conclusion_grounding = _as_dict(grounded_sections.get("conclusion", {}))
    conclusion_risk_notes = _normalize_string_list(conclusion_grounding.get("risk_notes", []))
    if known_risks and not remaining_risks and not conclusion_risk_notes:
        issues.append(
            _issue(
                severity="major",
                category="limitations_risk_preservation",
                section_id="conclusion",
                summary="Known risks were dropped from the reviewable draft handoff.",
                detail=(
                    "The paper plan records known risks, but neither the conclusion grounding nor the remaining_risks handoff preserves them."
                ),
                required_action="restore_limitations",
            )
        )
    if not appendix_text and (
        appendix_used_claim_ids or appendix_used_evidence_ids or appendix_used_figure_ids
    ):
        issues.append(
            _issue(
                severity="major",
                category="main_vs_appendix_boundary",
                section_id="appendix",
                summary="Appendix scope was grounded but the appendix text is empty.",
                detail="The draft grounding reserves appendix content, but the normalized appendix body is empty.",
                required_action="restore_limitations",
                related_claim_ids=appendix_used_claim_ids,
                related_evidence_ids=appendix_used_evidence_ids,
                related_figure_ids=appendix_used_figure_ids,
            )
        )
    normalized_limitations_text = _normalize_text(limitations_text)
    if normalized_limitations_text:
        leaking_visual_ids = [
            figure_id
            for figure_id, figure_card in figure_lookup.items()
            if _section_mentions_figure(
                limitations_text,
                figure_card,
                reader_facing_aliases_by_id=reader_facing_aliases_by_id,
                include_reader_facing_aliases=False,
            )
        ]
        leaking_main_tables = [
            figure_id
            for figure_id in leaking_visual_ids
            if _visual_noun(_as_dict(figure_lookup.get(figure_id, {}))) == "table"
        ]
        leaking_other_visuals = [
            figure_id
            for figure_id in leaking_visual_ids
            if figure_id not in set(leaking_main_tables)
        ]
        if leaking_other_visuals:
            issues.append(
                _issue(
                    severity="blocking",
                    category="limitations_main_text_leakage",
                    section_id="conclusion",
                    summary="Limitations appears to carry main-text visual content.",
                    detail=(
                        "The limitations section mentions figure-like artifacts that should stay in their assigned main-text or appendix locations: "
                        + ", ".join(leaking_other_visuals)
                    ),
                    required_action="move_to_assigned_section",
                    related_figure_ids=leaking_other_visuals,
                )
            )
        if leaking_main_tables:
            issues.append(
                _issue(
                    severity="blocking",
                    category="limitations_main_text_leakage",
                    section_id="conclusion",
                    summary="Limitations appears to carry main-text table content.",
                    detail=(
                        "The limitations section mentions table artifacts that should stay in their assigned main-text or appendix locations: "
                        + ", ".join(leaking_main_tables)
                    ),
                    required_action="move_to_assigned_section",
                    related_figure_ids=leaking_main_tables,
                )
            )

    reviewable_text_by_section = {
        **{
            section_id: _as_text(normalized_sections.get(section_id, ""))
            for section_id in SIX_SECTION_ORDER
        },
        "limitations": limitations_text,
        "appendix": appendix_text,
    }
    issues.extend(
        _collect_formalization_review_issues(
            section_packets=section_packets,
            reviewable_text_by_section=reviewable_text_by_section,
        )
    )
    issues.extend(
        _collect_unsupported_domain_term_issues(
            section_packets=section_packets,
            reviewable_text_by_section=reviewable_text_by_section,
        )
    )
    for section_id, section_text in reviewable_text_by_section.items():
        hits = _publication_prose_hygiene_hits(section_text)
        if not hits:
            continue
        issues.append(
            _issue(
                severity="blocking",
                category="publication_prose_hygiene",
                section_id=section_id,
                summary="Draft prose exposes control-plane wording or raw evidence identifiers.",
                detail=(
                    "The reviewable draft contains non-publication control-plane wording "
                    "or internal evidence identifiers that must be rewritten before promote: "
                    + ", ".join(hits[:8])
                ),
                required_action="rewrite_publication_prose",
            )
        )

    return _dedupe_and_number_issues(issues)


def _ordered_unique_section_ids(section_ids: list[str]) -> list[str]:
    ordered: list[str] = []
    for section_id in ALL_SECTION_IDS:
        if section_id in section_ids and section_id not in ordered:
            ordered.append(section_id)
    for section_id in section_ids:
        if section_id and section_id not in ordered:
            ordered.append(section_id)
    return ordered


def _section_packet_path(
    *,
    section_id: str,
    main_section_packet_paths: dict[str, Any],
    appendix_packet_path: str,
) -> str:
    normalized_section_id = _as_text(section_id)
    if normalized_section_id == "appendix":
        return _as_text(appendix_packet_path)
    return _as_text(main_section_packet_paths.get(normalized_section_id, ""))


def _destination_section_for_issue(
    *,
    issue: dict[str, Any],
    paper_plan: dict[str, Any],
    figure_inventory: dict[str, Any],
    table_inventory: dict[str, Any],
) -> str:
    required_action = _as_text(issue.get("required_action", ""))
    if required_action == "move_to_appendix":
        return "appendix"
    if required_action != "move_to_assigned_section":
        return ""
    claim_lookup = _claim_disposition_by_id(paper_plan)
    evidence_lookup = _evidence_usages_by_id(paper_plan)
    for claim_id in _normalize_string_list(issue.get("related_claim_ids", [])):
        section_id, _ = claim_lookup.get(claim_id, ("", ""))
        if section_id:
            return section_id
    for evidence_id in _normalize_string_list(issue.get("related_evidence_ids", [])):
        for section_id, usage in evidence_lookup.get(evidence_id, []):
            if section_id and usage in {"main", "support_only", "appendix"}:
                return section_id
        if evidence_lookup.get(evidence_id):
            section_id, _ = evidence_lookup[evidence_id][0]
            return section_id
    figures = _combined_visual_lookup(figure_inventory, table_inventory)
    source_section_id = _as_text(issue.get("section_id", ""))
    for figure_id in _normalize_string_list(issue.get("related_figure_ids", [])):
        allowed_locations = _normalize_string_list(
            _as_dict(figures.get(figure_id, {})).get("allowed_locations", [])
        )
        for location in allowed_locations:
            if location and location != source_section_id:
                return location
        if allowed_locations:
            return allowed_locations[0]
    return ""


def _build_patch_contract(
    *,
    bundle: dict[str, Any],
    loaded: dict[str, Any],
    issues: list[dict[str, Any]],
) -> dict[str, Any]:
    main_section_packet_paths = (
        bundle.get("main_section_packet_paths", {})
        if isinstance(bundle.get("main_section_packet_paths", {}), dict)
        else {}
    )
    appendix_packet_path = _as_text(bundle.get("appendix_packet_path", ""))
    issue_handoffs: list[dict[str, Any]] = []
    scoped_section_ids: list[str] = []
    for issue in issues:
        source_section_id = _as_text(issue.get("section_id", ""))
        destination_section_id = _destination_section_for_issue(
            issue=issue,
            paper_plan=loaded["paper_plan"],
            figure_inventory=loaded["figure_inventory"],
            table_inventory=loaded["table_inventory"],
        )
        handoff = {
            "issue_id": _as_text(issue.get("issue_id", "")),
            "section_id": source_section_id,
            "source_section_id": source_section_id,
            "source_section_packet_path": _section_packet_path(
                section_id=source_section_id,
                main_section_packet_paths=main_section_packet_paths,
                appendix_packet_path=appendix_packet_path,
            ),
            "destination_section_id": destination_section_id,
            "destination_section_packet_path": _section_packet_path(
                section_id=destination_section_id,
                main_section_packet_paths=main_section_packet_paths,
                appendix_packet_path=appendix_packet_path,
            )
            if destination_section_id
            else "",
            "required_action": _as_text(issue.get("required_action", "")),
            "summary": _as_text(issue.get("summary", "")),
            "related_claim_ids": _normalize_string_list(issue.get("related_claim_ids", [])),
            "related_evidence_ids": _normalize_string_list(
                issue.get("related_evidence_ids", [])
            ),
            "related_figure_ids": _normalize_string_list(
                issue.get("related_figure_ids", [])
            ),
        }
        issue_handoffs.append(handoff)
        if source_section_id:
            scoped_section_ids.append(source_section_id)
        if destination_section_id:
            scoped_section_ids.append(destination_section_id)
    target_section_ids = _ordered_unique_section_ids(scoped_section_ids)
    target_section_packet_paths: dict[str, str] = {}
    for section_id in target_section_ids:
        target_section_packet_paths[section_id] = _section_packet_path(
            section_id=section_id,
            main_section_packet_paths=main_section_packet_paths,
            appendix_packet_path=appendix_packet_path,
        )
    related_figure_ids = _normalize_string_list(
        [
            figure_id
            for issue in issues
            for figure_id in _normalize_string_list(issue.get("related_figure_ids", []))
        ]
    )
    return {
        "schema_version": PAPER_STAGE_V2_CONTENT_REVIEW_PATCH_CONTRACT_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "governance_input_paths": loaded["governance_input_paths"],
        "governance_summary": loaded["governance_summary"],
        "review_issue_packet_path": _as_text(
            bundle.get("review_issue_packet_input_path", "")
            or bundle.get("review_issue_packet_output_path", "")
        ),
        "paper_plan_path": _as_text(bundle.get("paper_plan_path", "")),
        "reviewed_draft_path": str(loaded["paper_draft_path"]),
        "reviewed_draft_sha256": loaded["paper_draft_sha256"],
        "reviewed_grounding_path": str(loaded["draft_grounding_path"]),
        "reviewed_grounding_sha256": loaded["draft_grounding_sha256"],
        "target_section_ids": target_section_ids,
        "target_section_packet_paths": target_section_packet_paths,
        "issue_ids": [_as_text(issue.get("issue_id", "")) for issue in issues],
        "related_figure_ids": related_figure_ids,
        "issue_handoffs": issue_handoffs,
    }


def _validate_patch_contract(
    patch_contract: dict[str, Any],
    issues: list[dict[str, Any]],
) -> None:
    issue_handoffs = (
        patch_contract.get("issue_handoffs", [])
        if isinstance(patch_contract.get("issue_handoffs", []), list)
        else []
    )
    scoped_issue_section_ids = _ordered_unique_section_ids(
        [
            _as_text(section_id)
            for handoff in issue_handoffs
            if isinstance(handoff, dict)
            for section_id in (
                handoff.get("source_section_id", handoff.get("section_id", "")),
                handoff.get("destination_section_id", ""),
            )
            if _as_text(section_id)
        ]
    )
    contract_section_ids = _ordered_unique_section_ids(
        _normalize_string_list(patch_contract.get("target_section_ids", []))
    )
    if contract_section_ids != scoped_issue_section_ids:
        raise RuntimeError("content_review_patch_contract_section_scope_mismatch")
    packet_paths = (
        patch_contract.get("target_section_packet_paths", {})
        if isinstance(patch_contract.get("target_section_packet_paths", {}), dict)
        else {}
    )
    if list(packet_paths.keys()) != contract_section_ids:
        raise RuntimeError("content_review_patch_contract_packet_scope_mismatch")
    for handoff in issue_handoffs:
        if not isinstance(handoff, dict):
            continue
        required_action = _as_text(handoff.get("required_action", ""))
        destination_section_id = _as_text(handoff.get("destination_section_id", ""))
        destination_section_packet_path = _as_text(
            handoff.get("destination_section_packet_path", "")
        )
        if required_action in {"move_to_appendix", "move_to_assigned_section"}:
            if not destination_section_id or not destination_section_packet_path:
                raise RuntimeError(
                    "content_review_patch_contract_destination_scope_missing"
                )


def _required_issue_rows(
    payload: dict[str, Any],
    *,
    error_prefix: str,
) -> list[dict[str, Any]]:
    issues_value = payload.get("issues")
    if not isinstance(issues_value, list):
        raise RuntimeError(f"{error_prefix}_invalid_issues_structure:issues_not_list")
    rows: list[dict[str, Any]] = []
    for index, item in enumerate(issues_value):
        if not isinstance(item, dict):
            raise RuntimeError(
                f"{error_prefix}_invalid_issues_structure:issues[{index}]"
            )
        rows.append(item)
    return rows


def _validate_review_packet_consistency(
    *,
    review_verdict: str,
    issue_count: int,
    blocking_issue_count: int,
    issue_rows: list[dict[str, Any]],
    error_prefix: str,
) -> None:
    if len(issue_rows) != issue_count:
        raise RuntimeError(f"{error_prefix}_issue_count_mismatch")
    blocking_issue_rows = [
        row for row in issue_rows if _as_text(row.get("severity", "")) == "blocking"
    ]
    if len(blocking_issue_rows) != blocking_issue_count:
        raise RuntimeError(f"{error_prefix}_blocking_issue_count_mismatch")
    if review_verdict == "pass" and (
        issue_count != 0 or blocking_issue_count != 0 or len(issue_rows) != 0
    ):
        raise RuntimeError(f"{error_prefix}_pass_verdict_has_issues")
    if review_verdict == "revise" and (
        issue_count == 0 or len(issue_rows) == 0
    ):
        raise RuntimeError(f"{error_prefix}_revise_without_issues")


def _load_patch_loop_review_inputs(
    *,
    bundle: dict[str, Any],
    loaded: dict[str, Any],
) -> dict[str, Any]:
    verdict_path = Path(_as_text(bundle.get("review_verdict_input_path", "")))
    issue_packet_path = Path(_as_text(bundle.get("review_issue_packet_input_path", "")))
    verdict_payload = _required_json(
        verdict_path,
        label="content_review_verdict",
        expected_schema_version=PAPER_STAGE_V2_CONTENT_REVIEW_VERDICT_SCHEMA_VERSION,
    )
    issue_packet_payload = _required_json(
        issue_packet_path,
        label="content_review_issue_packet",
        expected_schema_version=PAPER_STAGE_V2_CONTENT_REVIEW_ISSUE_PACKET_SCHEMA_VERSION,
    )
    review_verdict = _as_text(verdict_payload.get("review_verdict", "")).lower()
    issue_packet_review_verdict = _as_text(
        issue_packet_payload.get("review_verdict", "")
    ).lower()
    if review_verdict != issue_packet_review_verdict:
        raise RuntimeError("content_review_patch_loop_review_verdict_mismatch")
    if review_verdict not in {"pass", "revise"}:
        raise RuntimeError(
            "content_review_patch_loop_invalid_review_verdict:"
            + (review_verdict or issue_packet_review_verdict or "missing")
        )

    assert_governance_input_paths_match(
        expected=loaded["governance_input_paths"],
        actual=verdict_payload.get("governance_input_paths", {}),
        error_code="content_review_patch_loop_governance_input_paths_mismatch",
    )
    assert_governance_input_paths_match(
        expected=loaded["governance_input_paths"],
        actual=issue_packet_payload.get("governance_input_paths", {}),
        error_code="content_review_patch_loop_governance_input_paths_mismatch",
    )
    assert_governance_summary_match(
        expected=loaded["governance_summary"],
        actual=verdict_payload.get("governance_summary", {}),
        error_code="content_review_patch_loop_governance_summary_mismatch",
    )
    assert_governance_summary_match(
        expected=loaded["governance_summary"],
        actual=issue_packet_payload.get("governance_summary", {}),
        error_code="content_review_patch_loop_governance_summary_mismatch",
    )

    if _as_text(verdict_payload.get("issue_packet_path", "")) != str(issue_packet_path):
        raise RuntimeError("content_review_patch_loop_issue_packet_path_mismatch")
    if _as_text(verdict_payload.get("reviewed_draft_path", "")) != str(
        loaded["paper_draft_path"]
    ) or _as_text(issue_packet_payload.get("reviewed_draft_path", "")) != str(
        loaded["paper_draft_path"]
    ):
        raise RuntimeError("content_review_patch_loop_reviewed_draft_path_mismatch")
    if _as_text(verdict_payload.get("reviewed_grounding_path", "")) != str(
        loaded["draft_grounding_path"]
    ) or _as_text(issue_packet_payload.get("reviewed_grounding_path", "")) != str(
        loaded["draft_grounding_path"]
    ):
        raise RuntimeError(
            "content_review_patch_loop_reviewed_grounding_path_mismatch"
        )
    if _as_text(verdict_payload.get("reviewed_draft_sha256", "")) != loaded[
        "paper_draft_sha256"
    ] or _as_text(issue_packet_payload.get("reviewed_draft_sha256", "")) != loaded[
        "paper_draft_sha256"
    ]:
        raise RuntimeError("content_review_patch_loop_reviewed_draft_sha_mismatch")
    if _as_text(verdict_payload.get("reviewed_grounding_sha256", "")) != loaded[
        "draft_grounding_sha256"
    ] or _as_text(
        issue_packet_payload.get("reviewed_grounding_sha256", "")
    ) != loaded["draft_grounding_sha256"]:
        raise RuntimeError(
            "content_review_patch_loop_reviewed_grounding_sha_mismatch"
        )

    verdict_issue_count = int(verdict_payload.get("issue_count", 0) or 0)
    verdict_blocking_issue_count = int(
        verdict_payload.get("blocking_issue_count", 0) or 0
    )
    issue_packet_issue_count = int(issue_packet_payload.get("issue_count", 0) or 0)
    issue_packet_blocking_issue_count = int(
        issue_packet_payload.get("blocking_issue_count", 0) or 0
    )
    issue_rows = _required_issue_rows(
        issue_packet_payload,
        error_prefix="content_review_patch_loop",
    )
    if verdict_issue_count != issue_packet_issue_count:
        raise RuntimeError("content_review_patch_loop_issue_count_mismatch")
    if verdict_blocking_issue_count != issue_packet_blocking_issue_count:
        raise RuntimeError("content_review_patch_loop_blocking_issue_count_mismatch")
    _validate_review_packet_consistency(
        review_verdict=review_verdict,
        issue_count=issue_packet_issue_count,
        blocking_issue_count=issue_packet_blocking_issue_count,
        issue_rows=issue_rows,
        error_prefix="content_review_patch_loop",
    )
    return {
        "review_verdict": review_verdict,
        "issue_rows": issue_rows,
        "issue_count": issue_packet_issue_count,
        "blocking_issue_count": issue_packet_blocking_issue_count,
        "review_verdict_path": str(verdict_path),
        "review_issue_packet_path": str(issue_packet_path),
        "review_verdict_payload": verdict_payload,
        "review_issue_packet_payload": issue_packet_payload,
    }


_PATCH_LOOP_HISTORY_FIELDS = (
    "patch_rounds_attempted",
    "patch_round_budget",
    "applied_issue_ids",
    "applied_patch_ids",
    "patch_round_records",
)


def _patch_loop_history_string_list(value: Any, *, field_name: str) -> list[str]:
    if not isinstance(value, list) or any(
        not isinstance(item, str) or not item.strip() for item in value
    ):
        raise RuntimeError(
            f"content_review_patch_loop_history_invalid:{field_name}"
        )
    ordered: list[str] = []
    for item in value:
        text = item.strip()
        if text in ordered:
            raise RuntimeError(
                f"content_review_patch_loop_history_invalid:{field_name}_duplicate"
            )
        ordered.append(text)
    return ordered


def _patch_loop_history_record_string_list(
    record: dict[str, Any],
    *,
    field_name: str,
) -> list[str]:
    if field_name not in record:
        raise RuntimeError(
            f"content_review_patch_loop_history_invalid:{field_name}_missing"
        )
    return _patch_loop_history_string_list(
        record[field_name],
        field_name=field_name,
    )


def _patch_loop_history_sha256(
    record: dict[str, Any],
    *,
    field_name: str,
) -> str:
    value = record.get(field_name)
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise RuntimeError(
            f"content_review_patch_loop_history_invalid:{field_name}"
        )
    return value


def _ordered_patch_loop_history_union(
    records: list[dict[str, Any]],
    *,
    field_name: str,
) -> list[str]:
    ordered: list[str] = []
    for record in records:
        for value in record[field_name]:
            if value not in ordered:
                ordered.append(value)
    return ordered


def _normalize_patch_loop_history_record(
    record: dict[str, Any],
    *,
    round_index: int,
) -> dict[str, Any]:
    normalized = json.loads(json.dumps(record, ensure_ascii=False))
    repair_mode = _as_text(normalized.get("repair_mode", ""))
    raw_patch_ids = normalized.get("applied_patch_ids", [])
    if not repair_mode:
        if (
            isinstance(raw_patch_ids, list)
            and bool(raw_patch_ids)
            and all(
                isinstance(patch_id, str)
                and patch_id.startswith("content_review_auto_patch:")
                for patch_id in raw_patch_ids
            )
            and "writer_feedback" not in normalized
        ):
            repair_mode = "deterministic"
            normalized["repair_mode"] = repair_mode
            normalized["repair_mode_migrated_from_legacy"] = True
        else:
            raise RuntimeError(
                "content_review_patch_loop_history_invalid:repair_mode_missing"
            )
    if repair_mode not in {"deterministic", "writer_revision"}:
        raise RuntimeError(
            "content_review_patch_loop_history_invalid:repair_mode"
        )

    verdict_before = _as_text(
        normalized.get("review_verdict_before_round", "")
    )
    verdict_after = _as_text(
        normalized.get("review_verdict_after_round", "")
    )
    if verdict_before != "revise" or verdict_after not in {"revise", "pass"}:
        raise RuntimeError(
            "content_review_patch_loop_history_invalid:review_verdict_transition"
        )

    issue_ids_before = _patch_loop_history_record_string_list(
        normalized,
        field_name="issue_ids_before_round",
    )
    if not issue_ids_before:
        raise RuntimeError(
            "content_review_patch_loop_history_invalid:issue_ids_before_round_empty"
        )
    applied_issue_ids = _patch_loop_history_record_string_list(
        normalized,
        field_name="applied_issue_ids",
    )
    applied_patch_ids = _patch_loop_history_record_string_list(
        normalized,
        field_name="applied_patch_ids",
    )
    blocked_issue_ids = _patch_loop_history_record_string_list(
        normalized,
        field_name="blocked_issue_ids",
    )
    remaining_issue_ids = _patch_loop_history_record_string_list(
        normalized,
        field_name="remaining_issue_ids_after_round",
    )
    if not set(applied_issue_ids).issubset(issue_ids_before) or not set(
        blocked_issue_ids
    ).issubset(issue_ids_before):
        raise RuntimeError(
            "content_review_patch_loop_history_invalid:issue_membership"
        )
    if set(applied_issue_ids) & set(blocked_issue_ids):
        raise RuntimeError(
            "content_review_patch_loop_history_invalid:applied_blocked_overlap"
        )
    if verdict_after == "pass" and remaining_issue_ids:
        raise RuntimeError(
            "content_review_patch_loop_history_invalid:pass_with_remaining_issues"
        )
    if verdict_after == "revise" and not remaining_issue_ids:
        raise RuntimeError(
            "content_review_patch_loop_history_invalid:revise_without_remaining_issues"
        )

    expected_patch_prefix = (
        "content_review_auto_patch:"
        if repair_mode == "deterministic"
        else "content_review_writer_retry:"
    )
    expected_patch_ids = [
        expected_patch_prefix + issue_id for issue_id in applied_issue_ids
    ]
    if applied_patch_ids != expected_patch_ids:
        raise RuntimeError(
            "content_review_patch_loop_history_invalid:applied_patch_mapping"
        )
    if repair_mode == "writer_revision" and not isinstance(
        normalized.get("writer_feedback"), dict
    ):
        raise RuntimeError(
            "content_review_patch_loop_history_invalid:writer_feedback_missing"
        )

    blocked_reason = normalized.get("blocked_reason")
    if not isinstance(blocked_reason, str):
        raise RuntimeError(
            "content_review_patch_loop_history_invalid:blocked_reason"
        )
    _patch_loop_history_record_string_list(
        normalized,
        field_name="output_files",
    )
    for field_name in (
        "paper_draft_sha256_before",
        "paper_draft_sha256_after",
        "draft_grounding_sha256_before",
        "draft_grounding_sha256_after",
        "writer_normalization_record_sha256_before",
        "writer_normalization_record_sha256_after",
    ):
        _patch_loop_history_sha256(normalized, field_name=field_name)
    normalized["round_index"] = round_index
    return normalized


def _validate_patch_loop_history_ledger(
    *,
    records: list[dict[str, Any]],
    applied_issue_ids: list[str],
    applied_patch_ids: list[str],
) -> None:
    if applied_issue_ids != _ordered_patch_loop_history_union(
        records,
        field_name="applied_issue_ids",
    ):
        raise RuntimeError(
            "content_review_patch_loop_history_invalid:applied_issue_ids_aggregate_mismatch"
        )
    if applied_patch_ids != _ordered_patch_loop_history_union(
        records,
        field_name="applied_patch_ids",
    ):
        raise RuntimeError(
            "content_review_patch_loop_history_invalid:applied_patch_ids_aggregate_mismatch"
        )
    for previous, current in zip(records, records[1:]):
        if previous["remaining_issue_ids_after_round"] != current[
            "issue_ids_before_round"
        ]:
            raise RuntimeError(
                "content_review_patch_loop_history_invalid:issue_transition_mismatch"
            )
        if previous["review_verdict_after_round"] != current[
            "review_verdict_before_round"
        ]:
            raise RuntimeError(
                "content_review_patch_loop_history_invalid:verdict_discontinuity"
            )
        for surface_name in (
            "paper_draft",
            "draft_grounding",
            "writer_normalization_record",
        ):
            if previous[f"{surface_name}_sha256_after"] != current[
                f"{surface_name}_sha256_before"
            ]:
                raise RuntimeError(
                    "content_review_patch_loop_history_invalid:"
                    + surface_name
                    + "_hash_discontinuity"
                )


def _migrate_patch_loop_history_remaining_issue_ids(
    *,
    patch_history: dict[str, Any],
    legacy_remaining_issue_ids: list[str],
    refreshed_remaining_issue_ids: list[str],
) -> dict[str, Any]:
    migrated = json.loads(json.dumps(patch_history, ensure_ascii=False))
    records = migrated.get("patch_round_records", [])
    if not records:
        return migrated
    last_record = records[-1]
    if last_record.get("remaining_issue_ids_after_round") != legacy_remaining_issue_ids:
        raise RuntimeError(
            "content_review_patch_loop_history_invalid:"
            "identity_refresh_remaining_ids_mismatch"
        )
    last_record["identity_refresh"] = {
        "legacy_remaining_issue_ids": list(legacy_remaining_issue_ids),
        "refreshed_remaining_issue_ids": list(refreshed_remaining_issue_ids),
    }
    last_record["remaining_issue_ids_after_round"] = list(
        refreshed_remaining_issue_ids
    )
    return migrated


def _load_patch_loop_history(
    *,
    patch_inputs: dict[str, Any],
    max_rounds: int,
) -> dict[str, Any]:
    verdict_payload = _as_dict(patch_inputs.get("review_verdict_payload", {}))
    issue_packet_payload = _as_dict(
        patch_inputs.get("review_issue_packet_payload", {})
    )
    verdict_has_history = any(
        field in verdict_payload for field in _PATCH_LOOP_HISTORY_FIELDS
    )
    issue_packet_has_history = any(
        field in issue_packet_payload for field in _PATCH_LOOP_HISTORY_FIELDS
    )
    if not verdict_has_history and not issue_packet_has_history:
        return {
            "rounds_attempted": 0,
            "max_rounds": int(max_rounds),
            "applied_issue_ids": [],
            "applied_patch_ids": [],
            "patch_round_records": [],
        }
    if verdict_has_history != issue_packet_has_history:
        raise RuntimeError(
            "content_review_patch_loop_history_missing_from_paired_output"
        )
    for field in _PATCH_LOOP_HISTORY_FIELDS:
        if field not in verdict_payload or field not in issue_packet_payload:
            raise RuntimeError(
                f"content_review_patch_loop_history_missing_field:{field}"
            )
        if verdict_payload[field] != issue_packet_payload[field]:
            raise RuntimeError(
                f"content_review_patch_loop_history_mismatch:{field}"
            )
    raw_rounds_attempted = verdict_payload["patch_rounds_attempted"]
    raw_max_rounds = verdict_payload["patch_round_budget"]
    if (
        isinstance(raw_rounds_attempted, bool)
        or not isinstance(raw_rounds_attempted, int)
        or isinstance(raw_max_rounds, bool)
        or not isinstance(raw_max_rounds, int)
    ):
        raise RuntimeError(
            "content_review_patch_loop_history_invalid:round_budget"
        )
    rounds_attempted = raw_rounds_attempted
    historical_max_rounds = raw_max_rounds
    if rounds_attempted < 0 or historical_max_rounds < 0:
        raise RuntimeError(
            "content_review_patch_loop_history_invalid:negative_round_budget"
        )
    if historical_max_rounds != int(max_rounds):
        raise RuntimeError(
            "content_review_patch_loop_history_round_budget_mismatch"
        )
    if rounds_attempted > historical_max_rounds:
        raise RuntimeError(
            "content_review_patch_loop_history_round_budget_exceeded"
        )
    patch_round_records = verdict_payload["patch_round_records"]
    if not isinstance(patch_round_records, list) or len(
        patch_round_records
    ) != rounds_attempted:
        raise RuntimeError(
            "content_review_patch_loop_history_invalid:patch_round_records"
        )
    normalized_records: list[dict[str, Any]] = []
    for index, record in enumerate(patch_round_records, start=1):
        round_index = record.get("round_index") if isinstance(record, dict) else None
        if (
            not isinstance(record, dict)
            or isinstance(round_index, bool)
            or not isinstance(round_index, int)
            or round_index != index
        ):
            raise RuntimeError(
                "content_review_patch_loop_history_invalid:round_sequence"
            )
        normalized_records.append(
            _normalize_patch_loop_history_record(
                record,
                round_index=index,
            )
        )
    applied_issue_ids = _patch_loop_history_string_list(
        verdict_payload["applied_issue_ids"],
        field_name="applied_issue_ids",
    )
    applied_patch_ids = _patch_loop_history_string_list(
        verdict_payload["applied_patch_ids"],
        field_name="applied_patch_ids",
    )
    _validate_patch_loop_history_ledger(
        records=normalized_records,
        applied_issue_ids=applied_issue_ids,
        applied_patch_ids=applied_patch_ids,
    )
    return {
        "rounds_attempted": rounds_attempted,
        "max_rounds": historical_max_rounds,
        "applied_issue_ids": applied_issue_ids,
        "applied_patch_ids": applied_patch_ids,
        "patch_round_records": normalized_records,
    }


def _validate_full_review_bundle_for_patch_loop(
    *,
    paths: dict[str, Path],
    full_bundle: dict[str, Any],
    loaded: dict[str, Any],
) -> None:
    expected_bundle_path = str(Path(paths["content_review_full_bundle_path"]))
    if _as_text(full_bundle.get("bundle_path", "")) != expected_bundle_path:
        raise RuntimeError("content_review_patch_loop_full_bundle_path_mismatch")
    if _as_text(full_bundle.get("review_mode", "")) != "full_read_only":
        raise RuntimeError("content_review_patch_loop_full_bundle_review_mode_mismatch")
    if _as_text(full_bundle.get("review_verdict_output_path", "")) != str(
        Path(paths["content_review_verdict_path"])
    ):
        raise RuntimeError(
            "content_review_patch_loop_full_bundle_verdict_output_path_mismatch"
        )
    if _as_text(full_bundle.get("review_issue_packet_output_path", "")) != str(
        Path(paths["content_review_issue_packet_path"])
    ):
        raise RuntimeError(
            "content_review_patch_loop_full_bundle_issue_packet_output_path_mismatch"
        )
    assert_governance_input_paths_match(
        expected=loaded["governance_input_paths"],
        actual=full_bundle.get("governance_input_paths", {}),
        error_code="content_review_patch_loop_full_bundle_governance_input_paths_mismatch",
    )
    assert_governance_summary_match(
        expected=loaded["governance_summary"],
        actual=full_bundle.get("governance_summary", {}),
        error_code="content_review_patch_loop_full_bundle_governance_summary_mismatch",
    )
    if _as_text(full_bundle.get("paper_plan_path", "")) != str(
        Path(paths["paper_plan_path"])
    ):
        raise RuntimeError("content_review_patch_loop_full_bundle_paper_plan_path_mismatch")
    if _as_text(full_bundle.get("paper_draft_path", "")) != str(
        loaded["paper_draft_path"]
    ):
        raise RuntimeError("content_review_patch_loop_full_bundle_reviewed_draft_path_mismatch")
    if _as_text(full_bundle.get("paper_draft_sha256", "")) != loaded[
        "paper_draft_sha256"
    ]:
        raise RuntimeError("content_review_patch_loop_full_bundle_reviewed_draft_sha_mismatch")
    if _as_text(full_bundle.get("draft_grounding_path", "")) != str(
        loaded["draft_grounding_path"]
    ):
        raise RuntimeError(
            "content_review_patch_loop_full_bundle_reviewed_grounding_path_mismatch"
        )
    if _as_text(full_bundle.get("draft_grounding_sha256", "")) != loaded[
        "draft_grounding_sha256"
    ]:
        raise RuntimeError(
            "content_review_patch_loop_full_bundle_reviewed_grounding_sha_mismatch"
        )


def _required_patch_loop_json(
    path: Path,
    *,
    label: str,
    expected_schema_version: str,
) -> dict[str, Any]:
    payload = _read_json(path)
    if not payload:
        raise RuntimeError(f"content_review_patch_loop_missing_or_invalid_input:{label}")
    if _as_text(payload.get("schema_version", "")) != expected_schema_version:
        raise RuntimeError(
            "content_review_patch_loop_schema_mismatch:"
            + f"{label}:{_as_text(payload.get('schema_version', '')) or 'missing'}"
        )
    return payload


def _refresh_patch_loop_bundle(*, paths: dict[str, Path]) -> dict[str, Any]:
    bundle_payload = build_content_review_patch_loop_bundle(paths=paths)
    atomic_write_json(
        Path(_as_text(bundle_payload.get("bundle_path", ""))),
        bundle_payload,
        ensure_ascii=False,
        indent=2,
    )
    return _bundle_payload(Path(_as_text(bundle_payload.get("bundle_path", ""))))


def _content_review_patch_loop_round_budget(loaded: dict[str, Any]) -> int:
    round_budgets = _as_dict(_as_dict(loaded.get("paper_stage_policy", {})).get("round_budgets", {}))
    try:
        budget = int(round_budgets.get("content_review_patch_loop_max_rounds", 0) or 0)
    except Exception as exc:
        raise RuntimeError("content_review_patch_loop_invalid_round_budget") from exc
    return max(0, budget)


def _load_patch_loop_mutation_inputs(
    *,
    bundle: dict[str, Any],
    loaded: dict[str, Any],
) -> dict[str, Any]:
    record_path = Path(_as_text(bundle.get("writer_normalization_record_path", "")))
    writer_normalization_record = _required_patch_loop_json(
        record_path,
        label="writer_normalization_record",
        expected_schema_version=PAPER_STAGE_V2_WRITER_NORMALIZATION_RECORD_SCHEMA_VERSION,
    )
    if _as_text(writer_normalization_record.get("normalized_paper_path", "")) != str(
        loaded["paper_draft_path"]
    ):
        raise RuntimeError(
            "content_review_patch_loop_writer_normalization_record_draft_path_mismatch"
        )
    if _as_text(writer_normalization_record.get("normalized_grounding_path", "")) != str(
        loaded["draft_grounding_path"]
    ):
        raise RuntimeError(
            "content_review_patch_loop_writer_normalization_record_grounding_path_mismatch"
        )
    if _as_text(writer_normalization_record.get("paper_plan_path", "")) != str(
        Path(_as_text(bundle.get("paper_plan_path", "")))
    ):
        raise RuntimeError(
            "content_review_patch_loop_writer_normalization_record_paper_plan_path_mismatch"
        )
    if _as_text(writer_normalization_record.get("paper_plan_sha256", "")) != _sha256_payload(
        loaded["paper_plan"]
    ):
        raise RuntimeError(
            "content_review_patch_loop_writer_normalization_record_paper_plan_sha_mismatch"
        )
    assert_governance_input_paths_match(
        expected=loaded["governance_input_paths"],
        actual=writer_normalization_record.get("governance_input_paths", {}),
        error_code=(
            "content_review_patch_loop_writer_normalization_record_governance_input_paths_mismatch"
        ),
    )
    assert_governance_summary_match(
        expected=loaded["governance_summary"],
        actual=writer_normalization_record.get("governance_summary", {}),
        error_code=(
            "content_review_patch_loop_writer_normalization_record_governance_summary_mismatch"
        ),
    )
    if _as_text(writer_normalization_record.get("normalized_paper_sha256", "")) != _sha256_text(
        str(loaded.get("paper_markdown", "") or "")
    ):
        raise RuntimeError(
            "content_review_patch_loop_writer_normalization_record_draft_sha_mismatch"
        )
    if _as_text(
        writer_normalization_record.get("normalized_grounding_sha256", "")
    ) != _sha256_payload(loaded["draft_grounding"]):
        raise RuntimeError(
            "content_review_patch_loop_writer_normalization_record_grounding_sha_mismatch"
        )
    return {
        "writer_normalization_record_path": record_path,
        "writer_normalization_record": writer_normalization_record,
        "writer_normalization_record_draft_stale": (
            _as_text(writer_normalization_record.get("normalized_paper_sha256", ""))
            != _sha256_text(str(loaded.get("paper_markdown", "") or ""))
        ),
        "writer_normalization_record_grounding_stale": (
            _as_text(writer_normalization_record.get("normalized_grounding_sha256", ""))
            != _sha256_payload(loaded["draft_grounding"])
        ),
        "max_rounds": _content_review_patch_loop_round_budget(loaded),
    }


def _deepcopy_json(value: Any) -> Any:
    return json.loads(json.dumps(value, ensure_ascii=False))


def _ordered_unique_strings(values: list[str]) -> list[str]:
    ordered: list[str] = []
    for value in values:
        text = _as_text(value)
        if text and text not in ordered:
            ordered.append(text)
    return ordered


def _writer_retryable_publication_prose_issues(
    issue_rows: list[dict[str, Any]],
) -> bool:
    normalized_issues = [issue for issue in issue_rows if isinstance(issue, dict)]
    return len(normalized_issues) == len(issue_rows) and bool(normalized_issues) and all(
        _as_text(issue.get("category", "")) == "publication_prose_hygiene"
        and _as_text(issue.get("required_action", "")) == "rewrite_publication_prose"
        and _as_text(issue.get("section_id", "")) in ALL_SECTION_IDS
        and not _normalize_string_list(issue.get("related_claim_ids", []))
        and not _normalize_string_list(issue.get("related_evidence_ids", []))
        and not _normalize_string_list(issue.get("related_figure_ids", []))
        for issue in normalized_issues
    )


def _content_review_writer_feedback(
    *,
    issue_rows: list[dict[str, Any]],
    round_index: int,
) -> dict[str, Any]:
    issues = [
        {
            "issue_id": _as_text(issue.get("issue_id", "")),
            "section_id": _as_text(issue.get("section_id", "")),
            "category": _as_text(issue.get("category", "")),
            "summary": _as_text(issue.get("summary", "")),
            "detail": _as_text(issue.get("detail", "")),
            "required_action": _as_text(issue.get("required_action", "")),
        }
        for issue in issue_rows
        if isinstance(issue, dict)
    ]
    return {
        "schema_version": "paper_stage_v2_content_review_writer_feedback_v1",
        "feedback_source": "content_review",
        "round_index": int(round_index),
        "issue_ids": _ordered_unique_strings(
            [_as_text(issue.get("issue_id", "")) for issue in issues]
        ),
        "issues": issues,
        "allowed_mutation_scope": ["body_text"],
        "forbidden_mutation_scope": list(PATCH_LOOP_FORBIDDEN_MUTATIONS),
    }


def _appendix_body_from_normalized(normalized: dict[str, Any]) -> str:
    appendix_sections = [
        row
        for row in _as_list(normalized.get("appendix_sections", []))
        if isinstance(row, dict) and _as_text(row.get("content", ""))
    ]
    parts: list[str] = []
    for row in appendix_sections:
        title = _as_text(row.get("title", ""))
        content = _as_text(row.get("content", ""))
        if not content:
            continue
        if title and title != "Appendix Notes":
            parts.append(f"### {title}\n{content}")
        else:
            parts.append(content)
    return "\n\n".join(part for part in parts if _as_text(part)).strip()


def _set_appendix_body(normalized: dict[str, Any], appendix_text: str) -> None:
    text = _as_text(appendix_text)
    if not text:
        normalized["appendix_sections"] = []
        return
    normalized["appendix_sections"] = [
        {
            "title": "Appendix Notes",
            "content": text,
        }
    ]


def _public_identifier_aliases(identifiers: list[str]) -> list[str]:
    aliases: list[str] = []
    for identifier in _ordered_unique_strings(identifiers):
        aliases.append(identifier)
        reader_facing_id = re.sub(r"^(?:claim|evidence)_", "", identifier)
        reader_facing_id = re.sub(r"[_-]+", " ", reader_facing_id).strip()
        compact_reader_facing_id = re.sub(r"[^a-zA-Z0-9]+", "", reader_facing_id)
        if (
            reader_facing_id
            and reader_facing_id != identifier
            and re.search(r"[a-zA-Z]", reader_facing_id)
            and len(compact_reader_facing_id) >= 4
        ):
            aliases.append(reader_facing_id)
    return _ordered_unique_strings(aliases)


def _appendix_removal_aliases(
    *,
    issue: dict[str, Any],
    section_packets: dict[str, dict[str, Any]],
) -> list[str]:
    related_claim_ids = _normalize_string_list(issue.get("related_claim_ids", []))
    aliases = _public_identifier_aliases(
        related_claim_ids
        + _normalize_string_list(issue.get("related_evidence_ids", []))
    )
    claim_text_lookup = _claim_text_lookup(section_packets)
    for claim_id in related_claim_ids:
        claim_text = _as_text(claim_text_lookup.get(claim_id, ""))
        if claim_text:
            aliases.append(claim_text)
    return _ordered_unique_strings(aliases)


def _remove_appendix_sentences_with_aliases(
    appendix_text: str,
    *,
    aliases: list[str],
) -> tuple[str, bool]:
    retained_paragraphs: list[str] = []
    changed = False
    for paragraph in re.split(r"\n\s*\n", _as_text(appendix_text)):
        text = paragraph.strip()
        if not text:
            continue
        heading = ""
        body = text
        if "\n" in text:
            first_line, remainder = text.split("\n", 1)
            if first_line.lstrip().startswith("#"):
                heading = first_line.strip()
                body = remainder.strip()
        if not body:
            retained_paragraphs.append(text)
            continue
        retained_sentences: list[str] = []
        for sentence in re.split(r"(?<=[.!?])(?=\s+|$)", body):
            candidate = sentence.strip()
            normalized_candidate = _normalize_text(candidate)
            if normalized_candidate and any(
                _normalized_text_mentions_identifier(normalized_candidate, alias)
                for alias in aliases
            ):
                changed = True
                continue
            if candidate:
                retained_sentences.append(candidate)
        if not retained_sentences:
            continue
        retained_body = " ".join(retained_sentences)
        retained_paragraphs.append(
            f"{heading}\n{retained_body}" if heading else retained_body
        )
    return "\n\n".join(retained_paragraphs).strip(), changed


def _apply_remove_from_appendix_repair(
    *,
    issue: dict[str, Any],
    normalized_paper: dict[str, Any],
    loaded: dict[str, Any],
) -> tuple[bool, str]:
    if _as_text(issue.get("section_id", "")) != "appendix":
        return False, "appendix_removal_scope_not_supported"
    if _as_text(issue.get("required_action", "")) != "remove_from_appendix":
        return False, "appendix_removal_issue_kind_mismatch"
    if _normalize_string_list(issue.get("related_figure_ids", [])):
        return False, "appendix_removal_figure_scope_not_supported"
    aliases = _appendix_removal_aliases(
        issue=issue,
        section_packets={
            _as_text(section_id): _as_dict(packet)
            for section_id, packet in _as_dict(loaded.get("section_packets", {})).items()
        },
    )
    if not aliases:
        return False, "appendix_removal_missing_identifier_scope"
    appendix_text = _appendix_body_from_normalized(normalized_paper)
    if not appendix_text:
        return False, "appendix_removal_missing_body_text"
    repaired_text, changed = _remove_appendix_sentences_with_aliases(
        appendix_text,
        aliases=aliases,
    )
    if not changed:
        return False, "appendix_removal_target_not_found"
    if not repaired_text:
        return False, "appendix_removal_would_empty_body"
    _set_appendix_body(normalized_paper, repaired_text)
    return True, ""


def _render_reviewable_markdown(normalized: dict[str, Any]) -> str:
    canonical_main = render_normalized_markdown(normalized).rstrip()
    merged_sources = _as_dict(normalized.get("merged_sources", {}))
    limitations_text = _as_text(merged_sources.get("limitations", ""))
    appendix_text = _appendix_body_from_normalized(normalized)
    parts = [canonical_main]
    if limitations_text:
        parts.append("## Limitations\n" + limitations_text)
    if appendix_text:
        parts.append("## Appendix\n" + appendix_text)
    return "\n\n".join(part.strip() for part in parts if _as_text(part)) + "\n"


def _mutable_grounding_row(
    draft_grounding: dict[str, Any],
    *,
    section_id: str,
) -> dict[str, Any]:
    if section_id == "appendix":
        appendix_stub = draft_grounding.get("appendix_stub")
        if not isinstance(appendix_stub, dict):
            appendix_stub = {}
            draft_grounding["appendix_stub"] = appendix_stub
        return appendix_stub
    sections = draft_grounding.get("sections")
    if not isinstance(sections, list):
        sections = []
        draft_grounding["sections"] = sections
    for row in sections:
        if isinstance(row, dict) and _as_text(row.get("section_id", "")) == section_id:
            return row
    row = {"section_id": section_id}
    sections.append(row)
    return row


def _add_ids_to_grounding_row(
    row: dict[str, Any],
    *,
    field_name: str,
    values: list[str],
) -> bool:
    current_values = _normalize_string_list(row.get(field_name, []))
    desired_values = _ordered_unique_strings(current_values + values)
    if desired_values == current_values:
        return False
    row[field_name] = desired_values
    return True


def _remove_ids_from_grounding_row(
    row: dict[str, Any],
    *,
    field_name: str,
    values: list[str],
) -> bool:
    current_values = _normalize_string_list(row.get(field_name, []))
    desired_values = [
        value for value in current_values if value not in set(_normalize_string_list(values))
    ]
    if desired_values == current_values:
        return False
    row[field_name] = desired_values
    return True


def _format_visual_alias_sentence(*, visual_noun: str, visual_aliases: list[str]) -> str:
    aliases = _ordered_unique_strings(visual_aliases)
    if not aliases:
        return ""
    noun = "table" if visual_noun == "table" else "figure"
    if len(aliases) == 1:
        return f"{aliases[0]} provides the referenced {noun}."
    return f"{', '.join(aliases[:-1])}, and {aliases[-1]} provide the referenced {noun}s."


def _inject_visual_aliases_into_section_text(
    section_text: str,
    *,
    visual_noun: str,
    visual_aliases: list[str],
) -> tuple[str, bool]:
    normalized_section_text = _normalize_text(section_text)
    missing_aliases = [
        alias
        for alias in _ordered_unique_strings(visual_aliases)
        if not _normalized_text_mentions_identifier(normalized_section_text, alias)
    ]
    if not missing_aliases:
        return section_text, False
    alias_sentence = _format_visual_alias_sentence(
        visual_noun=visual_noun,
        visual_aliases=missing_aliases,
    )
    if not alias_sentence:
        return section_text, False
    separator = " " if section_text.strip() else ""
    return section_text.rstrip() + separator + alias_sentence, True


def _apply_visual_text_alias_repair(
    *,
    issue: dict[str, Any],
    normalized_paper: dict[str, Any],
    loaded: dict[str, Any],
) -> tuple[bool, str]:
    section_id = _as_text(issue.get("section_id", ""))
    figure_ids = _normalize_string_list(issue.get("related_figure_ids", []))
    if section_id not in SIX_SECTION_ORDER or not figure_ids:
        return False, "missing_visual_text_alias_scope"
    sections = normalized_paper.get("sections")
    if not isinstance(sections, dict):
        return False, "missing_normalized_section_text"
    section_text = _as_text(sections.get(section_id, ""))
    target_row = _mutable_grounding_row(
        _deepcopy_json(loaded["draft_grounding"]),
        section_id=section_id,
    )
    grounded_figure_ids = set(_normalize_string_list(target_row.get("used_figure_ids", [])))
    packet = _as_dict(loaded["section_packets"].get(section_id, {}))
    packet_figure_ids = _packet_ids(packet, "figure_rows") | _packet_ids(
        packet,
        "table_rows",
    )
    required_figures = _required_figures_by_section(loaded["paper_plan"]).get(
        section_id,
        set(),
    )
    figure_lookup = _combined_visual_lookup(
        loaded["figure_inventory"],
        loaded["table_inventory"],
    )
    reader_facing_aliases_by_id = _reader_facing_visual_aliases_by_id(
        loaded["figure_inventory"],
        loaded["table_inventory"],
    )
    safe_figure_ids = [
        figure_id
        for figure_id in figure_ids
        if figure_id in grounded_figure_ids
        and (figure_id in packet_figure_ids or figure_id in required_figures)
        and figure_id in figure_lookup
    ]
    if not safe_figure_ids:
        return False, "no_visual_ids_safe_for_text_alias_repair"
    visual_nouns = {
        _visual_noun(_as_dict(figure_lookup.get(figure_id, {})))
        for figure_id in safe_figure_ids
    }
    if len(visual_nouns) != 1:
        return False, "mixed_visual_alias_repair_scope"
    visual_noun = next(iter(visual_nouns))
    expected_action = (
        "fix_table_reference" if visual_noun == "table" else "fix_figure_reference"
    )
    if _as_text(issue.get("required_action", "")) != expected_action:
        return False, "visual_alias_issue_kind_mismatch"
    visual_aliases: list[str] = []
    for figure_id in safe_figure_ids:
        aliases = _reader_facing_visual_aliases(
            _as_dict(figure_lookup.get(figure_id, {})),
            reader_facing_aliases_by_id=reader_facing_aliases_by_id,
        )
        if aliases:
            visual_aliases.append(aliases[0])
    if not visual_aliases:
        return False, "no_reader_facing_visual_alias_available"
    patched_text, changed = _inject_visual_aliases_into_section_text(
        section_text,
        visual_noun=visual_noun,
        visual_aliases=visual_aliases,
    )
    if not changed:
        return False, "visual_text_alias_already_present"
    sections[section_id] = patched_text
    return True, ""


def _default_appendix_patch_text(loaded: dict[str, Any]) -> str:
    del loaded
    return "\n\n".join(
        (
            "The appendix reproducibility table summarizes the evaluation panels, primary endpoint, controlled ablation settings, stage evidence path, final gate status, and artifact provenance for the promoted paper-stage artifacts.",
            "The reproducibility record is intentionally conservative: seed, hardware, and dataset split files are reported as not recorded when the frozen artifacts do not provide those fields.",
            "The appendix also preserves stage-level evidence for the recorded component ablation. These records show how the evaluated variants were compared without treating stage summaries as additional main-text claims.",
        )
    )


def _refresh_writer_normalization_record(
    *,
    writer_normalization_record: dict[str, Any],
    paper_markdown: str,
    draft_grounding: dict[str, Any],
) -> dict[str, Any]:
    normalized = normalize_markdown_to_six_sections(paper_markdown)
    limitations_text = _as_text(_as_dict(normalized.get("merged_sources", {})).get("limitations", ""))
    appendix_text = _appendix_body_from_normalized(normalized)
    refreshed = _deepcopy_json(writer_normalization_record)
    heading_structure = _as_dict(refreshed.get("heading_structure", {}))
    heading_structure["appendix_heading_level"] = 2 if appendix_text else 0
    heading_structure["limitations_heading_level"] = 2 if limitations_text else 0
    refreshed["heading_structure"] = heading_structure
    limitations_placement = _as_dict(refreshed.get("limitations_placement", {}))
    limitations_placement["detected"] = bool(limitations_text)
    limitations_placement["container_section_id"] = "limitations" if limitations_text else ""
    limitations_placement["section_heading"] = "## Limitations" if limitations_text else ""
    limitations_placement["appendix_present_after_main_text"] = bool(appendix_text)
    refreshed["limitations_placement"] = limitations_placement
    refreshed["normalized_paper_sha256"] = _sha256_text(paper_markdown)
    refreshed["normalized_grounding_sha256"] = _sha256_payload(draft_grounding)
    return refreshed


def _update_content_review_outputs_with_patch_loop_metadata(
    *,
    verdict_path: Path,
    issue_packet_path: Path,
    patch_contract_path: str,
    patch_loop_status: str,
    rounds_attempted: int,
    max_rounds: int,
    applied_issue_ids: list[str],
    applied_patch_ids: list[str],
    patch_round_records: list[dict[str, Any]],
    blocked_reason: str,
    final_gate_status: str,
) -> None:
    for path in (verdict_path, issue_packet_path):
        payload = _read_json(path)
        if not payload:
            continue
        payload["patch_loop_status"] = patch_loop_status
        payload["patch_rounds_attempted"] = int(rounds_attempted)
        payload["patch_round_budget"] = int(max_rounds)
        payload["applied_issue_ids"] = list(applied_issue_ids)
        payload["applied_patch_ids"] = list(applied_patch_ids)
        payload["patch_round_records"] = list(patch_round_records)
        payload["blocked_reason"] = _as_text(blocked_reason)
        payload["final_gate_status"] = _as_text(final_gate_status)
        if path == verdict_path:
            payload["patch_contract_path"] = _as_text(patch_contract_path)
        atomic_write_json(path, payload, ensure_ascii=False, indent=2)


def _apply_visual_reference_repair(
    *,
    issue: dict[str, Any],
    draft_grounding: dict[str, Any],
    loaded: dict[str, Any],
) -> tuple[bool, str]:
    section_id = _as_text(issue.get("section_id", ""))
    figure_ids = _normalize_string_list(issue.get("related_figure_ids", []))
    if not section_id or not figure_ids:
        return False, "missing_visual_scope"
    target_row = _mutable_grounding_row(draft_grounding, section_id=section_id)
    packet = _as_dict(loaded["section_packets"].get(section_id, {}))
    packet_figure_ids = _packet_ids(packet, "figure_rows") | _packet_ids(packet, "table_rows")
    required_figures = _required_figures_by_section(loaded["paper_plan"]).get(section_id, set())
    summary = _as_text(issue.get("summary", ""))
    if "not reflected in the section text" in summary:
        return False, "visual_text_alias_repair_requires_body_text_mutation"
    if "outside the section packet scope" in summary:
        changed = _remove_ids_from_grounding_row(
            target_row,
            field_name="used_figure_ids",
            values=figure_ids,
        )
        return changed, "grounding_scope_already_clean"
    allowed_figure_ids = [
        figure_id
        for figure_id in figure_ids
        if figure_id in packet_figure_ids or figure_id in required_figures
    ]
    if not allowed_figure_ids:
        return False, "no_visual_ids_within_packet_scope"
    changed = _add_ids_to_grounding_row(
        target_row,
        field_name="used_figure_ids",
        values=allowed_figure_ids,
    )
    return changed, "visual_grounding_already_present"


def _apply_section_grounding_repair(
    *,
    issue: dict[str, Any],
    draft_grounding: dict[str, Any],
) -> tuple[bool, str]:
    section_id = _as_text(issue.get("section_id", ""))
    if not section_id:
        return False, "missing_section_scope"
    target_row = _mutable_grounding_row(draft_grounding, section_id=section_id)
    changed = False
    related_claim_ids = _normalize_string_list(issue.get("related_claim_ids", []))
    related_evidence_ids = _normalize_string_list(issue.get("related_evidence_ids", []))
    if related_claim_ids:
        changed = _add_ids_to_grounding_row(
            target_row,
            field_name="used_claim_ids",
            values=related_claim_ids,
        ) or changed
    if related_evidence_ids:
        changed = _add_ids_to_grounding_row(
            target_row,
            field_name="used_evidence_ids",
            values=related_evidence_ids,
        ) or changed
    if changed:
        return True, ""
    return False, "grounding_ids_already_present"


def _apply_restore_limitations_repair(
    *,
    issue: dict[str, Any],
    draft_grounding: dict[str, Any],
    normalized_paper: dict[str, Any],
    loaded: dict[str, Any],
) -> tuple[bool, str]:
    changed = False
    known_risks = _normalize_string_list(loaded["paper_plan"].get("known_risks", []))
    if known_risks:
        current_remaining_risks = _normalize_string_list(draft_grounding.get("remaining_risks", []))
        desired_remaining_risks = _ordered_unique_strings(current_remaining_risks + known_risks)
        if desired_remaining_risks != current_remaining_risks:
            draft_grounding["remaining_risks"] = desired_remaining_risks
            changed = True
        conclusion_row = _mutable_grounding_row(draft_grounding, section_id="conclusion")
        changed = _add_ids_to_grounding_row(
            conclusion_row,
            field_name="risk_notes",
            values=known_risks,
        ) or changed
    if _as_text(issue.get("section_id", "")) == "appendix" and not _appendix_body_from_normalized(
        normalized_paper
    ):
        appendix_text = _default_appendix_patch_text(loaded)
        if appendix_text:
            _set_appendix_body(normalized_paper, appendix_text)
            changed = True
    if changed:
        return True, ""
    return False, "limitations_scope_already_restored"


def _apply_content_review_patch_round(
    *,
    loaded: dict[str, Any],
    mutation_inputs: dict[str, Any],
    issue_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    source_paper_markdown = str(loaded.get("paper_markdown", "") or "")
    normalized_paper = normalize_markdown_to_six_sections(
        source_paper_markdown
    )
    draft_grounding = _deepcopy_json(loaded["draft_grounding"])
    writer_normalization_record = _deepcopy_json(
        mutation_inputs["writer_normalization_record"]
    )
    paper_draft_sha256_before = _sha256_text(source_paper_markdown)
    draft_grounding_sha256_before = _sha256_payload(loaded["draft_grounding"])
    writer_normalization_record_sha256_before = _sha256_payload(
        writer_normalization_record
    )
    applied_issue_ids: list[str] = []
    applied_patch_ids: list[str] = []
    blocked_issue_ids: list[str] = []
    blocked_reasons: list[str] = []
    paper_text_mutated = False
    for issue in issue_rows:
        issue_id = _as_text(issue.get("issue_id", ""))
        required_action = _as_text(issue.get("required_action", ""))
        changed = False
        blocked_reason = ""
        if required_action in {
            "move_to_appendix",
            "move_to_assigned_section",
            "remove_from_main_text",
        }:
            blocked_reason = "cross_section_text_rewrite_not_supported"
        elif required_action == "remove_from_appendix":
            appendix_text_before = _appendix_body_from_normalized(normalized_paper)
            changed, blocked_reason = _apply_remove_from_appendix_repair(
                issue=issue,
                normalized_paper=normalized_paper,
                loaded=loaded,
            )
            if _appendix_body_from_normalized(normalized_paper) != appendix_text_before:
                paper_text_mutated = True
        elif required_action in {"fix_figure_reference", "fix_table_reference"}:
            if "not reflected in the section text" in _as_text(
                issue.get("summary", "")
            ):
                changed, blocked_reason = _apply_visual_text_alias_repair(
                    issue=issue,
                    normalized_paper=normalized_paper,
                    loaded=loaded,
                )
                if changed:
                    paper_text_mutated = True
            else:
                changed, blocked_reason = _apply_visual_reference_repair(
                    issue=issue,
                    draft_grounding=draft_grounding,
                    loaded=loaded,
                )
        elif required_action == "revise_section_grounding":
            changed, blocked_reason = _apply_section_grounding_repair(
                issue=issue,
                draft_grounding=draft_grounding,
            )
        elif required_action == "restore_limitations":
            appendix_text_before = _appendix_body_from_normalized(normalized_paper)
            changed, blocked_reason = _apply_restore_limitations_repair(
                issue=issue,
                draft_grounding=draft_grounding,
                normalized_paper=normalized_paper,
                loaded=loaded,
            )
            if _appendix_body_from_normalized(normalized_paper) != appendix_text_before:
                paper_text_mutated = True
        elif required_action == "rewrite_publication_prose":
            blocked_reason = "publication_prose_rewrite_not_supported"
        else:
            blocked_reason = "unsupported_issue_action"
        if changed:
            if issue_id:
                applied_issue_ids.append(issue_id)
                applied_patch_ids.append("content_review_auto_patch:" + issue_id)
            continue
        if issue_id:
            blocked_issue_ids.append(issue_id)
        if blocked_reason:
            blocked_reasons.append(blocked_reason)
    patched_markdown = (
        _render_reviewable_markdown(normalized_paper)
        if paper_text_mutated
        else source_paper_markdown
    )
    draft_changed = patched_markdown != source_paper_markdown
    grounding_changed = _sha256_payload(draft_grounding) != _sha256_payload(
        loaded["draft_grounding"]
    )
    if not draft_changed and not grounding_changed:
        return {
            "mutation_performed": False,
            "applied_issue_ids": applied_issue_ids,
            "applied_patch_ids": applied_patch_ids,
            "blocked_issue_ids": blocked_issue_ids,
            "blocked_reason": ":".join(
                [
                    "no_safe_patch_mutation_applied",
                    ",".join(_ordered_unique_strings(blocked_reasons)),
                ]
            ).rstrip(":"),
            "output_files": [],
        }
    residual_blocked_reason = ""
    if blocked_reasons:
        residual_blocked_reason = ",".join(_ordered_unique_strings(blocked_reasons))
    refreshed_record = _refresh_writer_normalization_record(
        writer_normalization_record=writer_normalization_record,
        paper_markdown=patched_markdown,
        draft_grounding=draft_grounding,
    )
    record_changed = _sha256_payload(refreshed_record) != _sha256_payload(
        mutation_inputs["writer_normalization_record"]
    )
    paper_draft_sha256_after = _sha256_text(patched_markdown)
    draft_grounding_sha256_after = _sha256_payload(draft_grounding)
    writer_normalization_record_sha256_after = _sha256_payload(refreshed_record)
    output_files: list[str] = []
    if draft_changed:
        atomic_write_text(
            loaded["paper_draft_path"],
            patched_markdown,
            encoding="utf-8",
        )
        output_files.append(str(loaded["paper_draft_path"]))
    if grounding_changed:
        atomic_write_json(
            loaded["draft_grounding_path"],
            draft_grounding,
            ensure_ascii=False,
            indent=2,
        )
        output_files.append(str(loaded["draft_grounding_path"]))
    if record_changed:
        atomic_write_json(
            mutation_inputs["writer_normalization_record_path"],
            refreshed_record,
            ensure_ascii=False,
            indent=2,
        )
        output_files.append(str(mutation_inputs["writer_normalization_record_path"]))
    return {
        "mutation_performed": True,
        "applied_issue_ids": applied_issue_ids,
        "applied_patch_ids": applied_patch_ids,
        "blocked_issue_ids": blocked_issue_ids,
        "blocked_reason": residual_blocked_reason,
        "paper_draft_sha256_before": paper_draft_sha256_before,
        "paper_draft_sha256_after": paper_draft_sha256_after,
        "draft_grounding_sha256_before": draft_grounding_sha256_before,
        "draft_grounding_sha256_after": draft_grounding_sha256_after,
        "writer_normalization_record_sha256_before": (
            writer_normalization_record_sha256_before
        ),
        "writer_normalization_record_sha256_after": (
            writer_normalization_record_sha256_after
        ),
        "output_files": _ordered_unique_strings(output_files),
    }


def _classify_current_patch_loop_blocked_residuals(
    issue_rows: list[dict[str, Any]],
) -> tuple[list[str], list[str]]:
    blocked_issue_ids: list[str] = []
    blocked_reasons: list[str] = []
    for issue in issue_rows:
        if not isinstance(issue, dict):
            continue
        issue_id = _as_text(issue.get("issue_id", ""))
        required_action = _as_text(issue.get("required_action", ""))
        summary = _as_text(issue.get("summary", ""))
        blocked_reason = ""
        if required_action in {
            "move_to_appendix",
            "move_to_assigned_section",
            "remove_from_main_text",
        }:
            blocked_reason = "cross_section_text_rewrite_not_supported"
        elif required_action == "remove_from_appendix":
            if _as_text(issue.get("section_id", "")) != "appendix":
                blocked_reason = "appendix_removal_scope_not_supported"
            elif _normalize_string_list(issue.get("related_figure_ids", [])):
                blocked_reason = "appendix_removal_figure_scope_not_supported"
            elif not _normalize_string_list(issue.get("related_claim_ids", [])) and not _normalize_string_list(
                issue.get("related_evidence_ids", [])
            ):
                blocked_reason = "appendix_removal_missing_identifier_scope"
        elif required_action in {"fix_figure_reference", "fix_table_reference"} and (
            "not reflected in the section text" in summary
        ):
            blocked_reason = "text_alias_repair_not_supported"
        if not blocked_reason:
            continue
        if issue_id:
            blocked_issue_ids.append(issue_id)
        blocked_reasons.append(blocked_reason)
    return _ordered_unique_strings(blocked_issue_ids), _ordered_unique_strings(
        blocked_reasons
    )


def _run_content_review(
    *,
    paths: dict[str, Path],
    bundle_payload: dict[str, Any],
    materialize_patch_contract: bool,
) -> dict[str, Any]:
    _cleanup_review_outputs(paths)
    atomic_write_json(
        Path(_as_text(bundle_payload.get("bundle_path", ""))),
        bundle_payload,
        ensure_ascii=False,
        indent=2,
    )
    bundle = _bundle_payload(Path(_as_text(bundle_payload.get("bundle_path", ""))))
    loaded = _load_inputs(bundle)
    issues = _collect_actionable_issues(bundle, loaded)
    review_verdict = "revise" if issues else "pass"
    issue_packet_path = Path(_as_text(bundle.get("review_issue_packet_output_path", "")))
    verdict_path = Path(_as_text(bundle.get("review_verdict_output_path", "")))
    patch_contract_output_path = _as_text(
        bundle.get("review_patch_contract_output_path", "")
    )
    patch_contract_path = (
        Path(patch_contract_output_path)
        if patch_contract_output_path
        else Path(paths["content_review_patch_contract_path"])
    )

    summary = (
        "Pass. The V2 draft remains aligned with the current canonical review inputs."
        if review_verdict == "pass"
        else "Revise. Actionable V2 content-alignment issues remain before writer revision."
    )
    blocking_issue_count = sum(
        1 for issue in issues if _as_text(issue.get("severity", "")) == "blocking"
    )
    issue_packet = {
        "schema_version": PAPER_STAGE_V2_CONTENT_REVIEW_ISSUE_PACKET_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "review_verdict": review_verdict,
        "issue_count": len(issues),
        "blocking_issue_count": blocking_issue_count,
        "governance_input_paths": loaded["governance_input_paths"],
        "governance_summary": loaded["governance_summary"],
        "reviewed_draft_path": str(loaded["paper_draft_path"]),
        "reviewed_draft_sha256": loaded["paper_draft_sha256"],
        "reviewed_grounding_path": str(loaded["draft_grounding_path"]),
        "reviewed_grounding_sha256": loaded["draft_grounding_sha256"],
        "summary": summary,
        "issues": issues,
    }
    atomic_write_json(issue_packet_path, issue_packet, ensure_ascii=False, indent=2)

    output_files = [str(verdict_path), str(issue_packet_path)]
    patch_contract_path_text = ""
    if materialize_patch_contract and review_verdict == "revise":
        patch_contract = _build_patch_contract(
            bundle=bundle,
            loaded=loaded,
            issues=issues,
        )
        _validate_patch_contract(patch_contract, issues)
        atomic_write_json(
            patch_contract_path,
            patch_contract,
            ensure_ascii=False,
            indent=2,
        )
        output_files.append(str(patch_contract_path))
        patch_contract_path_text = str(patch_contract_path)
    else:
        _cleanup_output(patch_contract_path)

    verdict_payload = {
        "schema_version": PAPER_STAGE_V2_CONTENT_REVIEW_VERDICT_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "review_verdict": review_verdict,
        "issue_count": len(issues),
        "blocking_issue_count": blocking_issue_count,
        "governance_input_paths": loaded["governance_input_paths"],
        "governance_summary": loaded["governance_summary"],
        "reviewed_draft_path": str(loaded["paper_draft_path"]),
        "reviewed_draft_sha256": loaded["paper_draft_sha256"],
        "reviewed_grounding_path": str(loaded["draft_grounding_path"]),
        "reviewed_grounding_sha256": loaded["draft_grounding_sha256"],
        "issue_packet_path": str(issue_packet_path),
        "patch_contract_path": patch_contract_path_text,
        "summary": summary,
    }
    atomic_write_json(verdict_path, verdict_payload, ensure_ascii=False, indent=2)
    completion_contract_satisfied = (
        verdict_path.exists()
        and issue_packet_path.exists()
        and (
            not materialize_patch_contract
            or review_verdict == "pass"
            or patch_contract_path.exists()
        )
    )
    return {
        "bundle_payload": bundle,
        "review_verdict": review_verdict,
        "review_verdict_path": str(verdict_path),
        "review_issue_packet_path": str(issue_packet_path),
        "review_patch_contract_path": patch_contract_path_text,
        "issue_count": len(issues),
        "blocking_issue_count": blocking_issue_count,
        "issue_ids": [
            _as_text(issue.get("issue_id", "")) for issue in issues if _as_text(issue.get("issue_id", ""))
        ],
        "output_files": output_files,
        "completion_contract_satisfied": completion_contract_satisfied,
    }


def run_content_review_full(*, paths: dict[str, Path]) -> dict[str, Any]:
    return _run_content_review(
        paths=paths,
        bundle_payload=build_content_review_full_bundle(paths=paths),
        materialize_patch_contract=False,
    )


def run_content_review_patch_loop(*, paths: dict[str, Path]) -> dict[str, Any]:
    with _content_review_session_guard(paths=paths):
        return _run_content_review_patch_loop(paths=paths)


def _run_content_review_patch_loop(*, paths: dict[str, Path]) -> dict[str, Any]:
    patch_contract_path = Path(paths["content_review_patch_contract_path"])
    identity_refresh_snapshot = _snapshot_content_review_identity_refresh(paths)
    _cleanup_output(patch_contract_path)
    if patch_contract_path.exists():
        raise RuntimeError(
            "content_review_patch_loop_cleanup_failed_stale_output:"
            + patch_contract_path.name
        )
    full_bundle_path = Path(paths["content_review_full_bundle_path"])
    verdict_path = Path(paths["content_review_verdict_path"])
    issue_packet_path = Path(paths["content_review_issue_packet_path"])
    missing_inputs: list[str] = []
    if not full_bundle_path.exists():
        missing_inputs.append("content_review_full_bundle")
    if not verdict_path.exists():
        missing_inputs.append("content_review_verdict")
    if not issue_packet_path.exists():
        missing_inputs.append("content_review_issue_packet")
    if missing_inputs:
        raise RuntimeError(
            "content_review_patch_loop_missing_required_inputs:"
            + ",".join(missing_inputs)
        )
    full_bundle = _bundle_payload(full_bundle_path)
    if _as_text(full_bundle.get("subflow_id", "")) != "content_review_full":
        raise RuntimeError("content_review_patch_loop_full_bundle_subflow_mismatch")
    bundle = _refresh_patch_loop_bundle(paths=paths)
    loaded = _load_inputs(bundle)
    _validate_full_review_bundle_for_patch_loop(
        paths=paths,
        full_bundle=full_bundle,
        loaded=loaded,
    )
    patch_inputs = _load_patch_loop_review_inputs(bundle=bundle, loaded=loaded)
    mutation_inputs = _load_patch_loop_mutation_inputs(bundle=bundle, loaded=loaded)
    max_rounds = int(mutation_inputs["max_rounds"])
    patch_history = _load_patch_loop_history(
        patch_inputs=patch_inputs,
        max_rounds=max_rounds,
    )
    if _content_review_issue_identity_refresh_required(
        patch_inputs["issue_rows"]
    ):
        prior_patch_loop_status = _as_text(
            patch_inputs["review_verdict_payload"].get(
                "patch_loop_status",
                "",
            )
        )
        prior_blocked_reason = _as_text(
            patch_inputs["review_verdict_payload"].get(
                "blocked_reason",
                "",
            )
        )
        legacy_remaining_issue_ids = [
            _as_text(issue.get("issue_id", ""))
            for issue in patch_inputs["issue_rows"]
            if _as_text(issue.get("issue_id", ""))
        ]
        try:
            run_content_review_full(paths=paths)
            full_bundle = _bundle_payload(full_bundle_path)
            bundle = _refresh_patch_loop_bundle(paths=paths)
            loaded = _load_inputs(bundle)
            _validate_full_review_bundle_for_patch_loop(
                paths=paths,
                full_bundle=full_bundle,
                loaded=loaded,
            )
            patch_inputs = _load_patch_loop_review_inputs(
                bundle=bundle,
                loaded=loaded,
            )
            mutation_inputs = _load_patch_loop_mutation_inputs(
                bundle=bundle,
                loaded=loaded,
            )
            if int(mutation_inputs["max_rounds"]) != max_rounds:
                raise RuntimeError(
                    "content_review_patch_loop_round_budget_changed_during_identity_refresh"
                )
            refreshed_remaining_issue_ids = [
                _as_text(issue.get("issue_id", ""))
                for issue in patch_inputs["issue_rows"]
                if _as_text(issue.get("issue_id", ""))
            ]
            patch_history = _migrate_patch_loop_history_remaining_issue_ids(
                patch_history=patch_history,
                legacy_remaining_issue_ids=legacy_remaining_issue_ids,
                refreshed_remaining_issue_ids=refreshed_remaining_issue_ids,
            )
            refreshed_review_passed = patch_inputs["review_verdict"] == "pass"
            checkpoint_status = "passed" if refreshed_review_passed else (
                prior_patch_loop_status
                if prior_patch_loop_status in {"blocked", "exhausted"}
                else "blocked"
            )
            _update_content_review_outputs_with_patch_loop_metadata(
                verdict_path=Path(patch_inputs["review_verdict_path"]),
                issue_packet_path=Path(
                    patch_inputs["review_issue_packet_path"]
                ),
                patch_contract_path="",
                patch_loop_status=checkpoint_status,
                rounds_attempted=patch_history["rounds_attempted"],
                max_rounds=max_rounds,
                applied_issue_ids=patch_history["applied_issue_ids"],
                applied_patch_ids=patch_history["applied_patch_ids"],
                patch_round_records=patch_history["patch_round_records"],
                blocked_reason=(
                    "" if refreshed_review_passed else prior_blocked_reason
                ),
                final_gate_status=(
                    "passed" if refreshed_review_passed else "blocked"
                ),
            )
            patch_inputs = _load_patch_loop_review_inputs(
                bundle=bundle,
                loaded=loaded,
            )
            if _load_patch_loop_history(
                patch_inputs=patch_inputs,
                max_rounds=max_rounds,
            ) != patch_history:
                raise RuntimeError(
                    "content_review_patch_loop_identity_refresh_history_checkpoint_mismatch"
                )
        except Exception as exc:
            rollback_errors = _restore_content_review_identity_refresh(
                identity_refresh_snapshot
            )
            if rollback_errors:
                original_error = _as_text(exc) or exc.__class__.__name__
                raise RuntimeError(
                    original_error
                    + " | content_review_identity_refresh_rollback_failed:"
                    + ";".join(rollback_errors)
                ) from exc
            raise
    if patch_inputs["review_verdict"] == "pass":
        _update_content_review_outputs_with_patch_loop_metadata(
            verdict_path=Path(patch_inputs["review_verdict_path"]),
            issue_packet_path=Path(patch_inputs["review_issue_packet_path"]),
            patch_contract_path="",
            patch_loop_status="passed",
            rounds_attempted=patch_history["rounds_attempted"],
            max_rounds=max_rounds,
            applied_issue_ids=patch_history["applied_issue_ids"],
            applied_patch_ids=patch_history["applied_patch_ids"],
            patch_round_records=patch_history["patch_round_records"],
            blocked_reason="",
            final_gate_status="passed",
        )
        return {
            "bundle_payload": bundle,
            "review_verdict": "pass",
            "review_verdict_path": patch_inputs["review_verdict_path"],
            "review_issue_packet_path": patch_inputs["review_issue_packet_path"],
            "review_patch_contract_path": "",
            "issue_count": 0,
            "blocking_issue_count": 0,
            "issue_ids": [],
            "patch_required": False,
            "patch_loop_status": "passed",
            "rounds_attempted": patch_history["rounds_attempted"],
            "max_rounds": max_rounds,
            "applied_patch_ids": patch_history["applied_patch_ids"],
            "patch_round_records": patch_history["patch_round_records"],
            "blocked_reason": "",
            "output_files": [
                patch_inputs["review_verdict_path"],
                patch_inputs["review_issue_packet_path"],
            ],
            "completion_contract_satisfied": Path(
                patch_inputs["review_verdict_path"]
            ).exists()
            and Path(patch_inputs["review_issue_packet_path"]).exists(),
        }

    current_bundle = bundle
    current_loaded = loaded
    current_patch_inputs = patch_inputs
    applied_issue_ids: list[str] = list(patch_history["applied_issue_ids"])
    applied_patch_ids: list[str] = list(patch_history["applied_patch_ids"])
    patch_round_records: list[dict[str, Any]] = list(
        patch_history["patch_round_records"]
    )
    mutation_output_files: list[str] = []
    rounds_attempted = int(patch_history["rounds_attempted"])
    patch_loop_status = "blocked"
    blocked_reason = ""

    while (
        current_patch_inputs["review_verdict"] == "revise"
        and rounds_attempted < max_rounds
    ):
        round_index = rounds_attempted + 1
        issue_ids_before_round = [
            _as_text(issue.get("issue_id", ""))
            for issue in current_patch_inputs["issue_rows"]
            if _as_text(issue.get("issue_id", ""))
        ]
        mutation_result = _apply_content_review_patch_round(
            loaded=current_loaded,
            mutation_inputs=mutation_inputs,
            issue_rows=current_patch_inputs["issue_rows"],
        )
        if not mutation_result["mutation_performed"]:
            if not _writer_retryable_publication_prose_issues(
                current_patch_inputs["issue_rows"]
            ):
                patch_loop_status = "blocked"
                blocked_reason = _as_text(
                    mutation_result.get("blocked_reason", "")
                ) or "no_safe_patch_mutation_applied"
                break
            feedback = _content_review_writer_feedback(
                issue_rows=current_patch_inputs["issue_rows"],
                round_index=round_index,
            )
            paper_draft_sha256_before = _as_text(
                current_loaded.get("paper_draft_sha256", "")
            )
            draft_grounding_sha256_before = _as_text(
                current_loaded.get("draft_grounding_sha256", "")
            )
            writer_normalization_record_sha256_before = _sha256_payload(
                mutation_inputs["writer_normalization_record"]
            )
            rounds_attempted += 1
            try:
                writer_revision_result = run_codex_content_review_revision(
                    paths=paths,
                    content_review_feedback=feedback,
                )
            except Exception as exc:
                blocked_reason = (
                    "content_review_writer_revision_failed:"
                    + (_as_text(exc) or exc.__class__.__name__)
                )
                patch_round_records.append(
                    {
                        "round_index": round_index,
                        "repair_mode": "writer_revision",
                        "review_verdict_before_round": "revise",
                        "review_verdict_after_round": "revise",
                        "issue_ids_before_round": issue_ids_before_round,
                        "writer_feedback": feedback,
                        "applied_issue_ids": [],
                        "applied_patch_ids": [],
                        "blocked_issue_ids": issue_ids_before_round,
                        "blocked_reason": blocked_reason,
                        "paper_draft_sha256_before": paper_draft_sha256_before,
                        "paper_draft_sha256_after": paper_draft_sha256_before,
                        "draft_grounding_sha256_before": draft_grounding_sha256_before,
                        "draft_grounding_sha256_after": draft_grounding_sha256_before,
                        "writer_normalization_record_sha256_before": (
                            writer_normalization_record_sha256_before
                        ),
                        "writer_normalization_record_sha256_after": (
                            writer_normalization_record_sha256_before
                        ),
                        "output_files": [],
                        "remaining_issue_ids_after_round": issue_ids_before_round,
                    }
                )
                patch_loop_status = "blocked"
                break
            writer_output_files = _ordered_unique_strings(
                list(writer_revision_result.get("output_files", []))
            )
            mutation_output_files = _ordered_unique_strings(
                mutation_output_files + writer_output_files
            )
            run_content_review_full(paths=paths)
            current_bundle = _refresh_patch_loop_bundle(paths=paths)
            current_loaded = _load_inputs(current_bundle)
            current_patch_inputs = _load_patch_loop_review_inputs(
                bundle=current_bundle,
                loaded=current_loaded,
            )
            refreshed_mutation_inputs = _load_patch_loop_mutation_inputs(
                bundle=current_bundle,
                loaded=current_loaded,
            )
            if int(refreshed_mutation_inputs["max_rounds"]) != max_rounds:
                raise RuntimeError(
                    "content_review_patch_loop_round_budget_changed_during_session"
                )
            mutation_inputs = refreshed_mutation_inputs
            writer_resolved_issue_ids = (
                issue_ids_before_round
                if current_patch_inputs["review_verdict"] == "pass"
                else []
            )
            writer_patch_ids = [
                "content_review_writer_retry:" + issue_id
                for issue_id in writer_resolved_issue_ids
            ]
            applied_issue_ids = _ordered_unique_strings(
                applied_issue_ids + writer_resolved_issue_ids
            )
            applied_patch_ids = _ordered_unique_strings(
                applied_patch_ids + writer_patch_ids
            )
            patch_round_records.append(
                {
                    "round_index": round_index,
                    "repair_mode": "writer_revision",
                    "review_verdict_before_round": "revise",
                    "review_verdict_after_round": current_patch_inputs["review_verdict"],
                    "issue_ids_before_round": issue_ids_before_round,
                    "writer_feedback": feedback,
                    "applied_issue_ids": writer_resolved_issue_ids,
                    "applied_patch_ids": writer_patch_ids,
                    "blocked_issue_ids": [],
                    "blocked_reason": "",
                    "paper_draft_sha256_before": paper_draft_sha256_before,
                    "paper_draft_sha256_after": _as_text(
                        current_loaded.get("paper_draft_sha256", "")
                    ),
                    "draft_grounding_sha256_before": draft_grounding_sha256_before,
                    "draft_grounding_sha256_after": _as_text(
                        current_loaded.get("draft_grounding_sha256", "")
                    ),
                    "writer_normalization_record_sha256_before": (
                        writer_normalization_record_sha256_before
                    ),
                    "writer_normalization_record_sha256_after": _sha256_payload(
                        mutation_inputs["writer_normalization_record"]
                    ),
                    "output_files": writer_output_files,
                    "remaining_issue_ids_after_round": [
                        _as_text(issue.get("issue_id", ""))
                        for issue in current_patch_inputs["issue_rows"]
                        if _as_text(issue.get("issue_id", ""))
                    ],
                }
            )
            if current_patch_inputs["review_verdict"] == "pass":
                patch_loop_status = "passed"
                break
            continue
        rounds_attempted += 1
        applied_issue_ids = _ordered_unique_strings(
            applied_issue_ids + list(mutation_result.get("applied_issue_ids", []))
        )
        applied_patch_ids = _ordered_unique_strings(
            applied_patch_ids + list(mutation_result.get("applied_patch_ids", []))
        )
        mutation_output_files = _ordered_unique_strings(
            mutation_output_files + list(mutation_result.get("output_files", []))
        )
        run_content_review_full(paths=paths)
        current_bundle = _refresh_patch_loop_bundle(paths=paths)
        current_loaded = _load_inputs(current_bundle)
        current_patch_inputs = _load_patch_loop_review_inputs(
            bundle=current_bundle,
            loaded=current_loaded,
        )
        refreshed_mutation_inputs = _load_patch_loop_mutation_inputs(
            bundle=current_bundle,
            loaded=current_loaded,
        )
        if int(refreshed_mutation_inputs["max_rounds"]) != max_rounds:
            raise RuntimeError(
                "content_review_patch_loop_round_budget_changed_during_session"
            )
        mutation_inputs = refreshed_mutation_inputs
        patch_round_records.append(
            {
                "round_index": round_index,
                "repair_mode": "deterministic",
                "review_verdict_before_round": "revise",
                "review_verdict_after_round": current_patch_inputs["review_verdict"],
                "issue_ids_before_round": issue_ids_before_round,
                "applied_issue_ids": list(
                    mutation_result.get("applied_issue_ids", [])
                ),
                "applied_patch_ids": list(
                    mutation_result.get("applied_patch_ids", [])
                ),
                "blocked_issue_ids": list(
                    mutation_result.get("blocked_issue_ids", [])
                ),
                "blocked_reason": _as_text(
                    mutation_result.get("blocked_reason", "")
                ),
                "paper_draft_sha256_before": _as_text(
                    mutation_result.get("paper_draft_sha256_before", "")
                ),
                "paper_draft_sha256_after": _as_text(
                    mutation_result.get("paper_draft_sha256_after", "")
                ),
                "draft_grounding_sha256_before": _as_text(
                    mutation_result.get("draft_grounding_sha256_before", "")
                ),
                "draft_grounding_sha256_after": _as_text(
                    mutation_result.get("draft_grounding_sha256_after", "")
                ),
                "writer_normalization_record_sha256_before": _as_text(
                    mutation_result.get(
                        "writer_normalization_record_sha256_before", ""
                    )
                ),
                "writer_normalization_record_sha256_after": _as_text(
                    mutation_result.get(
                        "writer_normalization_record_sha256_after", ""
                    )
                ),
                "output_files": list(mutation_result.get("output_files", [])),
                "remaining_issue_ids_after_round": [
                    _as_text(issue.get("issue_id", ""))
                    for issue in current_patch_inputs["issue_rows"]
                    if _as_text(issue.get("issue_id", ""))
                ],
            }
        )
        if current_patch_inputs["review_verdict"] == "pass":
            patch_loop_status = "passed"
            break

    if current_patch_inputs["review_verdict"] == "pass":
        _update_content_review_outputs_with_patch_loop_metadata(
            verdict_path=Path(current_patch_inputs["review_verdict_path"]),
            issue_packet_path=Path(current_patch_inputs["review_issue_packet_path"]),
            patch_contract_path="",
            patch_loop_status="passed",
            rounds_attempted=rounds_attempted,
            max_rounds=max_rounds,
            applied_issue_ids=applied_issue_ids,
            applied_patch_ids=applied_patch_ids,
            patch_round_records=patch_round_records,
            blocked_reason="",
            final_gate_status="passed",
        )
        output_files = _ordered_unique_strings(
            mutation_output_files
            + [
                current_patch_inputs["review_verdict_path"],
                current_patch_inputs["review_issue_packet_path"],
            ]
        )
        return {
            "bundle_payload": current_bundle,
            "review_verdict": "pass",
            "review_verdict_path": current_patch_inputs["review_verdict_path"],
            "review_issue_packet_path": current_patch_inputs["review_issue_packet_path"],
            "review_patch_contract_path": "",
            "issue_count": 0,
            "blocking_issue_count": 0,
            "issue_ids": [],
            "patch_required": False,
            "patch_loop_status": "passed",
            "rounds_attempted": rounds_attempted,
            "max_rounds": max_rounds,
            "applied_patch_ids": applied_patch_ids,
            "patch_round_records": patch_round_records,
            "blocked_reason": "",
            "output_files": output_files,
            "completion_contract_satisfied": all(Path(path).exists() for path in output_files),
        }

    current_blocked_issue_ids, current_blocked_reasons = (
        _classify_current_patch_loop_blocked_residuals(
            current_patch_inputs["issue_rows"]
        )
    )
    if current_blocked_reasons:
        patch_loop_status = "blocked"
        blocked_reason = "unsupported_patch_actions:" + ",".join(
            current_blocked_reasons
        )
    elif not blocked_reason:
        patch_loop_status = "exhausted"
        blocked_reason = "round_budget_exhausted"

    patch_contract = _build_patch_contract(
        bundle=current_bundle,
        loaded=current_loaded,
        issues=current_patch_inputs["issue_rows"],
    )
    patch_contract["mutation_mode"] = "bounded_text_and_grounding_auto_repair"
    patch_contract["patch_loop_status"] = patch_loop_status
    patch_contract["rounds_attempted"] = int(rounds_attempted)
    patch_contract["max_rounds"] = max_rounds
    patch_contract["applied_issue_ids"] = list(applied_issue_ids)
    patch_contract["applied_patch_ids"] = list(applied_patch_ids)
    patch_contract["patch_round_records"] = list(patch_round_records)
    patch_contract["remaining_issue_ids"] = [
        _as_text(issue.get("issue_id", ""))
        for issue in current_patch_inputs["issue_rows"]
        if _as_text(issue.get("issue_id", ""))
    ]
    patch_contract["blocked_issue_ids"] = list(current_blocked_issue_ids)
    patch_contract["blocked_reason"] = blocked_reason
    patch_contract["allowed_mutation_scope"] = list(PATCH_LOOP_ALLOWED_MUTATIONS)
    patch_contract["forbidden_mutation_scope"] = list(PATCH_LOOP_FORBIDDEN_MUTATIONS)
    patch_contract["writer_normalization_record_path"] = str(
        mutation_inputs["writer_normalization_record_path"]
    )
    patch_contract["writer_normalization_record_sha256"] = _sha256_payload(
        mutation_inputs["writer_normalization_record"]
    )
    patch_contract["writer_normalization_record_stale_before_patch"] = {
        "draft_sha256": bool(
            mutation_inputs.get("writer_normalization_record_draft_stale", False)
        ),
        "grounding_sha256": bool(
            mutation_inputs.get("writer_normalization_record_grounding_stale", False)
        ),
    }
    _validate_patch_contract(patch_contract, current_patch_inputs["issue_rows"])
    atomic_write_json(
        patch_contract_path,
        patch_contract,
        ensure_ascii=False,
        indent=2,
    )
    _update_content_review_outputs_with_patch_loop_metadata(
        verdict_path=Path(current_patch_inputs["review_verdict_path"]),
        issue_packet_path=Path(current_patch_inputs["review_issue_packet_path"]),
        patch_contract_path=str(patch_contract_path),
        patch_loop_status=patch_loop_status,
        rounds_attempted=rounds_attempted,
        max_rounds=max_rounds,
        applied_issue_ids=applied_issue_ids,
        applied_patch_ids=applied_patch_ids,
        patch_round_records=patch_round_records,
        blocked_reason=blocked_reason,
        final_gate_status=patch_loop_status,
    )
    output_files = _ordered_unique_strings(
        mutation_output_files
        + [
            current_patch_inputs["review_verdict_path"],
            current_patch_inputs["review_issue_packet_path"],
            str(patch_contract_path),
        ]
    )
    return {
        "bundle_payload": current_bundle,
        "review_verdict": "revise",
        "review_verdict_path": current_patch_inputs["review_verdict_path"],
        "review_issue_packet_path": current_patch_inputs["review_issue_packet_path"],
        "review_patch_contract_path": str(patch_contract_path),
        "issue_count": current_patch_inputs["issue_count"],
        "blocking_issue_count": current_patch_inputs["blocking_issue_count"],
        "issue_ids": [
            _as_text(issue.get("issue_id", ""))
            for issue in current_patch_inputs["issue_rows"]
            if _as_text(issue.get("issue_id", ""))
        ],
        "patch_required": True,
        "patch_loop_status": patch_loop_status,
        "rounds_attempted": rounds_attempted,
        "max_rounds": max_rounds,
        "applied_patch_ids": applied_patch_ids,
        "patch_round_records": patch_round_records,
        "blocked_reason": blocked_reason,
        "output_files": output_files,
        "completion_contract_satisfied": all(Path(path).exists() for path in output_files),
    }
