from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.atomic_persistence import atomic_write_json, atomic_write_text

from .contracts import (
    PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION,
    PAPER_STAGE_V2_CITATION_VERIFICATION_VERDICT_SCHEMA_VERSION,
    PAPER_STAGE_V2_CONTENT_REVIEW_ISSUE_PACKET_SCHEMA_VERSION,
    PAPER_STAGE_V2_CONTENT_REVIEW_VERDICT_SCHEMA_VERSION,
    PAPER_STAGE_V2_IMPL,
    PAPER_STAGE_V2_PROMOTE_RECORD_SCHEMA_VERSION,
    PAPER_STAGE_V2_WRITER_NORMALIZATION_RECORD_SCHEMA_VERSION,
)
from .governance import (
    assert_governance_input_paths_match,
    assert_governance_summary_match,
    load_and_validate_governance_inputs,
)


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _as_text(value: Any, default: str = "") -> str:
    text = str(value or "").strip()
    return text if text else default


def _read_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _sha256_file(path: Path) -> str:
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


def _sha256_payload(payload: Any) -> str:
    import hashlib

    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


def _cleanup_output(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        return
    except OSError:
        return


def _utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def cleanup_promote_outputs(*, paths: dict[str, Path]) -> None:
    promote_record_path = Path(paths["promote_record_path"])
    target_paper_path = Path(paths["paper_path"])
    stale_output_paths: list[Path] = [promote_record_path]
    if promote_record_path.exists():
        stale_output_paths.append(target_paper_path)
    for stale_output_path in stale_output_paths:
        _cleanup_output(stale_output_path)
    stale_output_failures = [
        stale_output_path.name
        for stale_output_path in stale_output_paths
        if stale_output_path.exists()
    ]
    if stale_output_failures:
        raise RuntimeError(
            "promote_cleanup_failed_stale_output:" + ",".join(stale_output_failures)
        )


def build_promote_bundle(*, paths: dict[str, Path]) -> dict[str, Any]:
    governance_inputs = load_and_validate_governance_inputs(
        path_refs=paths,
        error_prefix="promote",
    )
    required_inputs = [
        (
            "citation_verification_verdict",
            Path(paths["citation_verification_verdict_path"]),
        ),
        ("content_review_verdict", Path(paths["content_review_verdict_path"])),
        ("content_review_issue_packet", Path(paths["content_review_issue_packet_path"])),
        ("paper_codex_v2_markdown", Path(paths["paper_codex_v2_path"])),
        ("paper_codex_v2_grounding", Path(paths["paper_codex_v2_grounding_path"])),
        (
            "writer_normalization_record",
            Path(paths["writer_normalization_record_path"]),
        ),
    ]
    missing_inputs = [label for label, path in required_inputs if not path.exists()]
    if missing_inputs:
        raise RuntimeError("promote_missing_required_inputs:" + ",".join(missing_inputs))

    return {
        "schema_version": PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "subflow_id": "promote",
        "display_name": "promote",
        "bundle_path": str(paths["promote_bundle_path"]),
        "status_file": str(paths["subflows_path"]),
        "implemented": True,
        "input_dependencies": [
            "submission_readiness_contract.json",
            "reference_exemplar_profile.json",
            "paper_stage_policy.json",
            "venue_profile.json",
            "citation_verification_verdict.json",
            "content_review_verdict.json",
            "content_review_issue_packet.json",
            "paper_codex_v2.md",
            "paper_codex_v2_grounding.json",
            "paper_stage_v2/writer_normalization_record.json",
        ],
        "expected_outputs": [
            "paper.md",
            "paper_stage_v2/promote_record.json",
        ],
        "citation_verification_verdict_path": str(
            paths["citation_verification_verdict_path"]
        ),
        "review_verdict_path": str(paths["content_review_verdict_path"]),
        "review_issue_packet_path": str(paths["content_review_issue_packet_path"]),
        "source_draft_path": str(paths["paper_codex_v2_path"]),
        "source_grounding_path": str(paths["paper_codex_v2_grounding_path"]),
        "source_normalization_record_path": str(paths["writer_normalization_record_path"]),
        "target_paper_path": str(paths["paper_path"]),
        "promote_record_output_path": str(paths["promote_record_path"]),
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
        "visible_input_paths": [
            governance_inputs["governance_input_paths"][
                "submission_readiness_contract_path"
            ],
            governance_inputs["governance_input_paths"][
                "reference_exemplar_profile_path"
            ],
            governance_inputs["governance_input_paths"]["paper_stage_policy_path"],
            governance_inputs["governance_input_paths"]["venue_profile_path"],
            str(paths["citation_verification_verdict_path"]),
            str(paths["content_review_verdict_path"]),
            str(paths["content_review_issue_packet_path"]),
            str(paths["paper_codex_v2_path"]),
            str(paths["paper_codex_v2_grounding_path"]),
            str(paths["writer_normalization_record_path"]),
        ],
        "visible_output_paths": [
            str(paths["paper_path"]),
            str(paths["promote_record_path"]),
        ],
        "notes": [
            "Promote consumes only V2 canonical review outputs, refreshed citation-verification lineage, reviewed draft artifacts, and frozen governance lineage.",
            "Promotion completes only when review verdict is pass and the current draft, grounding, and normalization record still match the latest valid review lineage.",
        ],
    }


def _bundle_payload(path: Path) -> dict[str, Any]:
    payload = _read_json(path)
    if not payload:
        raise RuntimeError(f"promote_missing_or_invalid_bundle:{path.name}")
    if _as_text(payload.get("schema_version", "")) != PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION:
        raise RuntimeError(
            "promote_bundle_schema_mismatch:"
            + (_as_text(payload.get("schema_version", "")) or "missing")
        )
    return payload


def _required_json(
    *,
    path: Path,
    label: str,
    expected_schema_version: str,
) -> dict[str, Any]:
    payload = _read_json(path)
    if not payload:
        raise RuntimeError(f"promote_missing_or_invalid_input:{label}")
    if _as_text(payload.get("schema_version", "")) != expected_schema_version:
        raise RuntimeError(
            "promote_schema_mismatch:"
            + f"{label}:{_as_text(payload.get('schema_version', '')) or 'missing'}"
        )
    return payload


def _normalized_path(path: Path) -> str:
    return str(path.resolve())


def _required_non_negative_int(payload: dict[str, Any], field_name: str) -> int:
    value = payload.get(field_name)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise RuntimeError(f"promote_invalid_review_counts:{field_name}")
    return value


def _required_issue_rows(
    payload: dict[str, Any],
    *,
    error_code: str = "promote_invalid_review_issues_structure",
) -> list[dict[str, Any]]:
    issues_value = payload.get("issues")
    if not isinstance(issues_value, list):
        raise RuntimeError(f"{error_code}:issues_not_list")
    rows: list[dict[str, Any]] = []
    for index, item in enumerate(issues_value):
        if not isinstance(item, dict):
            raise RuntimeError(f"{error_code}:issues[{index}]")
        rows.append(item)
    return rows


def _validate_citation_verification_verdict(
    *,
    review_verdict: str,
    issue_count: int,
    blocking_issue_count: int,
    issue_rows: list[dict[str, Any]],
) -> None:
    if len(issue_rows) != issue_count:
        raise RuntimeError("promote_citation_verification_issue_count_mismatch")
    blocking_issue_rows = [
        row for row in issue_rows if _as_text(row.get("severity", "")) == "blocking"
    ]
    if len(blocking_issue_rows) != blocking_issue_count:
        raise RuntimeError(
            "promote_citation_verification_blocking_issue_count_mismatch"
        )
    if review_verdict == "pass" and (
        issue_count != 0 or blocking_issue_count != 0 or len(issue_rows) != 0
    ):
        raise RuntimeError("promote_citation_verification_pass_verdict_has_issues")
    if review_verdict == "needs_rebalance" and (
        issue_count == 0 or blocking_issue_count == 0 or len(issue_rows) == 0
    ):
        raise RuntimeError(
            "promote_citation_verification_needs_rebalance_without_blocking_issues"
        )


def _load_inputs(bundle: dict[str, Any]) -> dict[str, Any]:
    governance_inputs = load_and_validate_governance_inputs(
        path_refs=bundle,
        error_prefix="promote",
    )
    assert_governance_input_paths_match(
        expected=governance_inputs["governance_input_paths"],
        actual=bundle.get("governance_input_paths", {}),
        error_code="promote_governance_input_paths_mismatch",
    )
    assert_governance_summary_match(
        expected=governance_inputs["governance_summary"],
        actual=bundle.get("governance_summary", {}),
        error_code="promote_governance_summary_mismatch",
    )
    citation_verification_verdict_path = Path(
        _as_text(bundle.get("citation_verification_verdict_path", ""))
    )
    review_verdict_path = Path(_as_text(bundle.get("review_verdict_path", "")))
    review_issue_packet_path = Path(_as_text(bundle.get("review_issue_packet_path", "")))
    source_draft_path = Path(_as_text(bundle.get("source_draft_path", "")))
    source_grounding_path = Path(_as_text(bundle.get("source_grounding_path", "")))
    source_normalization_record_path = Path(
        _as_text(bundle.get("source_normalization_record_path", ""))
    )
    target_paper_path = Path(_as_text(bundle.get("target_paper_path", "")))
    promote_record_output_path = Path(_as_text(bundle.get("promote_record_output_path", "")))

    citation_verification_verdict_payload = _required_json(
        path=citation_verification_verdict_path,
        label="citation_verification_verdict",
        expected_schema_version=PAPER_STAGE_V2_CITATION_VERIFICATION_VERDICT_SCHEMA_VERSION,
    )
    verdict_payload = _required_json(
        path=review_verdict_path,
        label="content_review_verdict",
        expected_schema_version=PAPER_STAGE_V2_CONTENT_REVIEW_VERDICT_SCHEMA_VERSION,
    )
    issue_packet_payload = _required_json(
        path=review_issue_packet_path,
        label="content_review_issue_packet",
        expected_schema_version=PAPER_STAGE_V2_CONTENT_REVIEW_ISSUE_PACKET_SCHEMA_VERSION,
    )
    normalization_record_payload = _required_json(
        path=source_normalization_record_path,
        label="writer_normalization_record",
        expected_schema_version=PAPER_STAGE_V2_WRITER_NORMALIZATION_RECORD_SCHEMA_VERSION,
    )

    verdict_review_verdict = _as_text(verdict_payload.get("review_verdict", "")).lower()
    issue_packet_review_verdict = _as_text(
        issue_packet_payload.get("review_verdict", "")
    ).lower()
    if verdict_review_verdict != issue_packet_review_verdict:
        raise RuntimeError("promote_review_verdict_mismatch")
    if verdict_review_verdict not in {"pass", "revise"}:
        raise RuntimeError(
            "promote_invalid_review_verdict:"
            + (verdict_review_verdict or issue_packet_review_verdict or "missing")
        )

    verdict_reviewed_draft_path = Path(
        _as_text(verdict_payload.get("reviewed_draft_path", ""))
    )
    issue_packet_reviewed_draft_path = Path(
        _as_text(issue_packet_payload.get("reviewed_draft_path", ""))
    )
    verdict_reviewed_grounding_path = Path(
        _as_text(verdict_payload.get("reviewed_grounding_path", ""))
    )
    issue_packet_reviewed_grounding_path = Path(
        _as_text(issue_packet_payload.get("reviewed_grounding_path", ""))
    )
    if (
        _normalized_path(verdict_reviewed_draft_path) != _normalized_path(source_draft_path)
        or _normalized_path(issue_packet_reviewed_draft_path)
        != _normalized_path(source_draft_path)
    ):
        raise RuntimeError("promote_reviewed_draft_path_mismatch")
    if (
        _normalized_path(verdict_reviewed_grounding_path)
        != _normalized_path(source_grounding_path)
        or _normalized_path(issue_packet_reviewed_grounding_path)
        != _normalized_path(source_grounding_path)
    ):
        raise RuntimeError("promote_reviewed_grounding_path_mismatch")

    reviewed_draft_sha256 = _as_text(verdict_payload.get("reviewed_draft_sha256", ""))
    issue_packet_reviewed_draft_sha256 = _as_text(
        issue_packet_payload.get("reviewed_draft_sha256", "")
    )
    reviewed_grounding_sha256 = _as_text(
        verdict_payload.get("reviewed_grounding_sha256", "")
    )
    issue_packet_reviewed_grounding_sha256 = _as_text(
        issue_packet_payload.get("reviewed_grounding_sha256", "")
    )
    if reviewed_draft_sha256 != issue_packet_reviewed_draft_sha256:
        raise RuntimeError("promote_reviewed_draft_sha_mismatch")
    if reviewed_grounding_sha256 != issue_packet_reviewed_grounding_sha256:
        raise RuntimeError("promote_reviewed_grounding_sha_mismatch")
    assert_governance_input_paths_match(
        expected=governance_inputs["governance_input_paths"],
        actual=verdict_payload.get("governance_input_paths", {}),
        error_code="promote_governance_input_paths_mismatch",
    )
    assert_governance_input_paths_match(
        expected=governance_inputs["governance_input_paths"],
        actual=issue_packet_payload.get("governance_input_paths", {}),
        error_code="promote_governance_input_paths_mismatch",
    )
    assert_governance_summary_match(
        expected=governance_inputs["governance_summary"],
        actual=verdict_payload.get("governance_summary", {}),
        error_code="promote_governance_summary_mismatch",
    )
    assert_governance_summary_match(
        expected=governance_inputs["governance_summary"],
        actual=issue_packet_payload.get("governance_summary", {}),
        error_code="promote_governance_summary_mismatch",
    )
    verdict_issue_count = _required_non_negative_int(verdict_payload, "issue_count")
    verdict_blocking_issue_count = _required_non_negative_int(
        verdict_payload,
        "blocking_issue_count",
    )
    issue_packet_issue_count = _required_non_negative_int(
        issue_packet_payload,
        "issue_count",
    )
    issue_packet_blocking_issue_count = _required_non_negative_int(
        issue_packet_payload,
        "blocking_issue_count",
    )
    issue_rows = _required_issue_rows(issue_packet_payload)
    if len(issue_rows) != issue_packet_issue_count:
        raise RuntimeError("promote_issue_count_mismatch")
    blocking_issue_rows = [
        row for row in issue_rows if _as_text(row.get("severity", "")) == "blocking"
    ]
    if len(blocking_issue_rows) != issue_packet_blocking_issue_count:
        raise RuntimeError("promote_blocking_issue_count_mismatch")
    if verdict_issue_count != issue_packet_issue_count:
        raise RuntimeError("promote_issue_count_mismatch")
    if verdict_blocking_issue_count != issue_packet_blocking_issue_count:
        raise RuntimeError("promote_blocking_issue_count_mismatch")
    verdict_issue_packet_path = Path(_as_text(verdict_payload.get("issue_packet_path", "")))
    if _normalized_path(verdict_issue_packet_path) != _normalized_path(review_issue_packet_path):
        raise RuntimeError("promote_verdict_issue_packet_path_mismatch")
    if verdict_review_verdict == "pass" and (
        verdict_issue_count != 0
        or verdict_blocking_issue_count != 0
        or len(issue_rows) != 0
    ):
        raise RuntimeError("promote_pass_verdict_has_issues")
    citation_verification_review_verdict = _as_text(
        citation_verification_verdict_payload.get("review_verdict", "")
    ).lower()
    if citation_verification_review_verdict not in {"pass", "needs_rebalance"}:
        raise RuntimeError(
            "promote_invalid_citation_verification_verdict:"
            + (citation_verification_review_verdict or "missing")
        )
    citation_verification_issue_count = _required_non_negative_int(
        citation_verification_verdict_payload,
        "issue_count",
    )
    citation_verification_blocking_issue_count = _required_non_negative_int(
        citation_verification_verdict_payload,
        "blocking_issue_count",
    )
    citation_verification_issue_rows = _required_issue_rows(
        citation_verification_verdict_payload,
        error_code="promote_invalid_citation_verification_issues_structure",
    )
    _validate_citation_verification_verdict(
        review_verdict=citation_verification_review_verdict,
        issue_count=citation_verification_issue_count,
        blocking_issue_count=citation_verification_blocking_issue_count,
        issue_rows=citation_verification_issue_rows,
    )
    if _normalized_path(
        Path(
            _as_text(citation_verification_verdict_payload.get("reviewed_draft_path", ""))
        )
    ) != _normalized_path(source_draft_path):
        raise RuntimeError("promote_citation_verification_draft_path_mismatch")
    if _normalized_path(
        Path(
            _as_text(
                citation_verification_verdict_payload.get("reviewed_grounding_path", "")
            )
        )
    ) != _normalized_path(source_grounding_path):
        raise RuntimeError("promote_citation_verification_grounding_path_mismatch")
    citation_verification_reviewed_normalization_record_path = Path(
        _as_text(
            citation_verification_verdict_payload.get(
                "reviewed_normalization_record_path",
                "",
            )
        )
    )
    if _normalized_path(
        citation_verification_reviewed_normalization_record_path
    ) != _normalized_path(source_normalization_record_path):
        raise RuntimeError(
            "promote_citation_verification_normalization_record_path_mismatch"
        )
    citation_verification_reviewed_draft_sha256 = _as_text(
        citation_verification_verdict_payload.get("reviewed_draft_sha256", "")
    )
    if not citation_verification_reviewed_draft_sha256:
        raise RuntimeError("promote_citation_verification_draft_sha_missing")
    citation_verification_reviewed_grounding_sha256 = _as_text(
        citation_verification_verdict_payload.get("reviewed_grounding_sha256", "")
    )
    if not citation_verification_reviewed_grounding_sha256:
        raise RuntimeError("promote_citation_verification_grounding_sha_missing")
    citation_verification_reviewed_normalization_record_sha256 = _as_text(
        citation_verification_verdict_payload.get(
            "reviewed_normalization_record_sha256",
            "",
        )
    )
    if not citation_verification_reviewed_normalization_record_sha256:
        raise RuntimeError(
            "promote_citation_verification_normalization_record_sha_missing"
        )
    assert_governance_input_paths_match(
        expected=governance_inputs["governance_input_paths"],
        actual=citation_verification_verdict_payload.get("governance_input_paths", {}),
        error_code="promote_governance_input_paths_mismatch",
    )
    assert_governance_summary_match(
        expected=governance_inputs["governance_summary"],
        actual=citation_verification_verdict_payload.get("governance_summary", {}),
        error_code="promote_governance_summary_mismatch",
    )

    return {
        "citation_verification_verdict_path": citation_verification_verdict_path,
        "citation_verification_verdict_payload": citation_verification_verdict_payload,
        "citation_verification_review_verdict": citation_verification_review_verdict,
        "citation_verification_issue_count": citation_verification_issue_count,
        "citation_verification_blocking_issue_count": (
            citation_verification_blocking_issue_count
        ),
        "citation_verification_reviewed_draft_sha256": (
            citation_verification_reviewed_draft_sha256
        ),
        "citation_verification_reviewed_grounding_sha256": (
            citation_verification_reviewed_grounding_sha256
        ),
        "citation_verification_reviewed_normalization_record_path": (
            citation_verification_reviewed_normalization_record_path
        ),
        "citation_verification_reviewed_normalization_record_sha256": (
            citation_verification_reviewed_normalization_record_sha256
        ),
        "review_verdict_path": review_verdict_path,
        "review_issue_packet_path": review_issue_packet_path,
        "review_verdict_payload": verdict_payload,
        "review_issue_packet_payload": issue_packet_payload,
        "review_verdict": verdict_review_verdict,
        "reviewed_draft_sha256": reviewed_draft_sha256,
        "reviewed_grounding_sha256": reviewed_grounding_sha256,
        "source_draft_path": source_draft_path,
        "source_grounding_path": source_grounding_path,
        "source_normalization_record_path": source_normalization_record_path,
        "target_paper_path": target_paper_path,
        "promote_record_output_path": promote_record_output_path,
        "current_draft_sha256": _sha256_file(source_draft_path),
        "current_grounding_sha256": _sha256_file(source_grounding_path),
        "current_grounding_payload_sha256": _sha256_payload(
            _read_json(source_grounding_path)
        ),
        "current_normalization_record_payload_sha256": _sha256_payload(
            normalization_record_payload
        ),
        "governance_input_paths": governance_inputs["governance_input_paths"],
        "governance_summary": governance_inputs["governance_summary"],
    }


def run_promote(*, paths: dict[str, Path]) -> dict[str, Any]:
    cleanup_promote_outputs(paths=paths)
    bundle_payload = build_promote_bundle(paths=paths)
    atomic_write_json(
        Path(paths["promote_bundle_path"]),
        bundle_payload,
        ensure_ascii=False,
        indent=2,
    )
    bundle = _bundle_payload(Path(paths["promote_bundle_path"]))
    loaded = _load_inputs(bundle)

    blocked_reason = ""
    if loaded["citation_verification_blocking_issue_count"] != 0:
        blocked_reason = "citation_verification_blocking_issues"
    elif loaded["review_verdict"] != "pass":
        blocked_reason = "review_verdict_not_pass"
    elif loaded["current_draft_sha256"] != loaded["reviewed_draft_sha256"]:
        blocked_reason = "reviewed_draft_sha_drift"
    elif loaded["current_grounding_sha256"] != loaded["reviewed_grounding_sha256"]:
        blocked_reason = "reviewed_grounding_sha_drift"
    elif (
        loaded["current_draft_sha256"]
        != loaded["citation_verification_reviewed_draft_sha256"]
    ):
        blocked_reason = "citation_verification_reviewed_draft_sha_drift"
    elif (
        loaded["current_grounding_payload_sha256"]
        != loaded["citation_verification_reviewed_grounding_sha256"]
    ):
        blocked_reason = "citation_verification_reviewed_grounding_sha_drift"
    elif (
        loaded["current_normalization_record_payload_sha256"]
        != loaded["citation_verification_reviewed_normalization_record_sha256"]
    ):
        blocked_reason = "citation_verification_reviewed_normalization_record_sha_drift"

    if blocked_reason:
        return {
            "bundle_payload": bundle,
            "promote_status": "blocked",
            "blocked_reason": blocked_reason,
            "review_verdict": loaded["review_verdict"],
            "promote_record_path": "",
            "target_paper_path": str(loaded["target_paper_path"]),
            "output_files": [],
            "completion_contract_satisfied": False,
        }

    target_paper_path = loaded["target_paper_path"]
    pre_promote_target_sha256 = (
        _sha256_file(target_paper_path) if target_paper_path.exists() else ""
    )
    source_text = loaded["source_draft_path"].read_text(encoding="utf-8")
    atomic_write_text(target_paper_path, source_text, encoding="utf-8")
    post_promote_target_sha256 = _sha256_file(target_paper_path)
    promote_record_path = loaded["promote_record_output_path"]
    promote_record = {
        "schema_version": PAPER_STAGE_V2_PROMOTE_RECORD_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "governance_input_paths": loaded["governance_input_paths"],
        "governance_summary": loaded["governance_summary"],
        "review_verdict": loaded["review_verdict"],
        "review_verdict_path": str(loaded["review_verdict_path"]),
        "review_issue_packet_path": str(loaded["review_issue_packet_path"]),
        "reviewed_draft_sha256": loaded["reviewed_draft_sha256"],
        "reviewed_grounding_sha256": loaded["reviewed_grounding_sha256"],
        "citation_verification_verdict_path": str(
            loaded["citation_verification_verdict_path"]
        ),
        "citation_verification_review_verdict": loaded[
            "citation_verification_review_verdict"
        ],
        "citation_verification_issue_count": loaded[
            "citation_verification_issue_count"
        ],
        "citation_verification_blocking_issue_count": loaded[
            "citation_verification_blocking_issue_count"
        ],
        "citation_verification_reviewed_draft_sha256": loaded[
            "citation_verification_reviewed_draft_sha256"
        ],
        "citation_verification_reviewed_grounding_sha256": loaded[
            "citation_verification_reviewed_grounding_sha256"
        ],
        "citation_verification_reviewed_normalization_record_path": str(
            loaded["citation_verification_reviewed_normalization_record_path"]
        ),
        "citation_verification_reviewed_normalization_record_sha256": loaded[
            "citation_verification_reviewed_normalization_record_sha256"
        ],
        "source_draft_path": str(loaded["source_draft_path"]),
        "source_draft_sha256": loaded["current_draft_sha256"],
        "source_grounding_path": str(loaded["source_grounding_path"]),
        "source_grounding_sha256": loaded["current_grounding_sha256"],
        "source_grounding_payload_sha256": loaded["current_grounding_payload_sha256"],
        "source_normalization_record_path": str(
            loaded["source_normalization_record_path"]
        ),
        "source_normalization_record_payload_sha256": loaded[
            "current_normalization_record_payload_sha256"
        ],
        "target_paper_path": str(target_paper_path),
        "pre_promote_target_sha256": pre_promote_target_sha256,
        "post_promote_target_sha256": post_promote_target_sha256,
        "completed_at": _utc_now_iso(),
    }
    atomic_write_json(promote_record_path, promote_record, ensure_ascii=False, indent=2)
    output_files = [str(target_paper_path), str(promote_record_path)]
    completion_contract_satisfied = (
        target_paper_path.exists()
        and promote_record_path.exists()
        and post_promote_target_sha256 == loaded["current_draft_sha256"]
    )
    return {
        "bundle_payload": bundle,
        "promote_status": "completed",
        "blocked_reason": "",
        "review_verdict": loaded["review_verdict"],
        "promote_record_path": str(promote_record_path),
        "target_paper_path": str(target_paper_path),
        "output_files": output_files,
        "completion_contract_satisfied": completion_contract_satisfied,
    }
