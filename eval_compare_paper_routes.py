from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


COMPARISON_SCHEMA_VERSION = "paper_route_offline_comparison_v1"


def _read_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _normalize_project_dir(candidate: str | Path) -> Path:
    path = Path(candidate).expanduser().resolve()
    if path.is_file():
        path = path.parent
    if path.name == "codex_route":
        path = path.parent
    return path


def _path_entry(path: Path) -> dict[str, Any]:
    return {
        "path": str(path),
        "exists": path.exists(),
    }


def _first_nonempty_string(*values: Any) -> str:
    for value in values:
        text = str(value or "").strip()
        if text:
            return text
    return ""


def _safe_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return None


def _count_open_blocking_issues(packet: dict[str, Any]) -> int | None:
    direct_count = _safe_int(packet.get("blocking_issue_count"))
    if direct_count is not None:
        return direct_count

    issues = packet.get("issues", [])
    if isinstance(issues, list):
        count = 0
        for issue in issues:
            if not isinstance(issue, dict):
                continue
            status = str(issue.get("status", "") or "").strip().lower()
            severity = str(issue.get("severity", "") or "").strip().lower()
            if severity == "blocking" and status not in {"fixed", "stale"}:
                count += 1
        return count

    top_issues = packet.get("top_issues", [])
    if isinstance(top_issues, list):
        return len(top_issues)
    return None


def _count_consistency_issues(report: dict[str, Any]) -> int | None:
    direct_count = _safe_int(report.get("issue_count"))
    if direct_count is not None:
        return direct_count
    issues = report.get("issues", [])
    if isinstance(issues, list):
        return len(issues)
    return None


def summarize_native_project(project_dir: str | Path) -> dict[str, Any]:
    project_path = _normalize_project_dir(project_dir)
    status_path = project_path / "multimodal_pdf_status.json"
    review_issue_packet_path = project_path / "review_issue_packet.json"
    consistency_report_path = project_path / "consistency_report.json"
    writeup_subflow_audit_path = project_path / "writeup_subflow_audit.json"
    manifest_path = project_path / "multimodal_project_manifest.json"

    status_payload = _read_json(status_path)
    review_issue_packet = _read_json(review_issue_packet_path)
    consistency_report = _read_json(consistency_report_path)
    writeup_subflow_audit = _read_json(writeup_subflow_audit_path)

    run_summary = (
        writeup_subflow_audit.get("run_summary", {})
        if isinstance(writeup_subflow_audit.get("run_summary", {}), dict)
        else {}
    )

    pdf_path = _first_nonempty_string(
        status_payload.get("pdf_path", ""),
        status_payload.get("final_pdf_path", ""),
    )
    blocking_issue_count = _count_open_blocking_issues(review_issue_packet)
    consistency_issue_count = _count_consistency_issues(consistency_report)
    final_pdf_published = run_summary.get("final_pdf_published")
    if isinstance(final_pdf_published, bool):
        published = final_pdf_published
    else:
        published = bool(status_payload.get("success", False) and pdf_path)

    return {
        "route_name": "native",
        "project_dir": str(project_path),
        "published": published,
        "pdf_path": pdf_path,
        "status_reason": str(status_payload.get("reason", "") or "").strip(),
        "fallback_used": bool(status_payload.get("fallback_used", False)),
        "attempt_count": _safe_int(status_payload.get("attempt_count")),
        "blocking_issue_count": blocking_issue_count,
        "consistency_issue_count": consistency_issue_count,
        "writeup_failure_reason": str(run_summary.get("failure_reason", "") or "").strip(),
        "artifacts": {
            "status": _path_entry(status_path),
            "review_issue_packet": _path_entry(review_issue_packet_path),
            "consistency_report": _path_entry(consistency_report_path),
            "writeup_subflow_audit": _path_entry(writeup_subflow_audit_path),
            "manifest": _path_entry(manifest_path),
        },
    }


def summarize_codex_project(project_dir: str | Path) -> dict[str, Any]:
    project_path = _normalize_project_dir(project_dir)
    route_dir = project_path / "codex_route"
    route_status_path = route_dir / "paper_route_status.json"
    route_audit_path = route_dir / "route_audit.json"
    render_manifest_path = route_dir / "render" / "render_manifest.json"
    review_issue_packet_path = route_dir / "reviewer" / "review_issue_packet.json"
    review_verdict_path = route_dir / "reviewer" / "review_verdict.json"

    route_status = _read_json(route_status_path)
    route_audit = _read_json(route_audit_path)
    render_manifest = _read_json(render_manifest_path)
    review_issue_packet = _read_json(review_issue_packet_path)
    review_verdict = _read_json(review_verdict_path)

    final_supervisor_decision = (
        route_audit.get("final_supervisor_decision", {})
        if isinstance(route_audit.get("final_supervisor_decision", {}), dict)
        else {}
    )
    patch_rounds = (
        route_audit.get("patch_rounds", [])
        if isinstance(route_audit.get("patch_rounds", []), list)
        else []
    )

    return {
        "route_name": "codex_skills",
        "project_dir": str(project_path),
        "published": bool(route_status.get("published", False)),
        "selected_route_result": str(route_status.get("selected_route_result", "") or "").strip(),
        "fallback_route": str(route_status.get("fallback_route", "") or "").strip(),
        "fallback_result": str(route_status.get("fallback_result", "") or "").strip(),
        "final_artifact_origin": str(route_status.get("final_artifact_origin", "") or "").strip(),
        "review_verdict": _first_nonempty_string(
            route_status.get("review_verdict", ""),
            review_verdict.get("review_verdict", ""),
        ),
        "blocking_issue_count": _count_open_blocking_issues(review_issue_packet),
        "patch_round_count": len(patch_rounds),
        "final_supervisor_decision": str(final_supervisor_decision.get("decision", "") or "").strip(),
        "render_page_count": _safe_int(render_manifest.get("page_count")),
        "status_reason": str(
            (
                route_status.get("execution", {})
                if isinstance(route_status.get("execution", {}), dict)
                else {}
            ).get("reason", "")
            or ""
        ).strip(),
        "artifacts": {
            "route_status": _path_entry(route_status_path),
            "route_audit": _path_entry(route_audit_path),
            "render_manifest": _path_entry(render_manifest_path),
            "review_issue_packet": _path_entry(review_issue_packet_path),
            "review_verdict": _path_entry(review_verdict_path),
        },
    }


def build_offline_comparison(
    *,
    native_project_dir: str | Path,
    codex_project_dir: str | Path,
) -> dict[str, Any]:
    native_summary = summarize_native_project(native_project_dir)
    codex_summary = summarize_codex_project(codex_project_dir)

    native_blocking = native_summary.get("blocking_issue_count")
    codex_blocking = codex_summary.get("blocking_issue_count")
    blocking_issue_delta = (
        codex_blocking - native_blocking
        if isinstance(native_blocking, int) and isinstance(codex_blocking, int)
        else None
    )

    if native_summary["published"] and codex_summary["published"]:
        publication_outcome = "both_published"
    elif codex_summary["published"]:
        publication_outcome = "codex_only_published"
    elif native_summary["published"]:
        publication_outcome = "native_only_published"
    else:
        publication_outcome = "neither_published"

    return {
        "schema_version": COMPARISON_SCHEMA_VERSION,
        "inputs": {
            "native_project_dir": native_summary["project_dir"],
            "codex_project_dir": codex_summary["project_dir"],
        },
        "native": native_summary,
        "codex_skills": codex_summary,
        "comparison": {
            "publication_outcome": publication_outcome,
            "blocking_issue_count_delta_codex_minus_native": blocking_issue_delta,
            "native_fallback_used": bool(native_summary.get("fallback_used", False)),
            "codex_patch_round_count": codex_summary.get("patch_round_count"),
            "codex_final_supervisor_decision": codex_summary.get("final_supervisor_decision"),
        },
    }


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Offline comparison helper for native vs codex_skills paper-route artifacts."
        )
    )
    parser.add_argument(
        "--native-project-dir",
        required=True,
        help="Project directory containing native paper-route artifacts.",
    )
    parser.add_argument(
        "--codex-project-dir",
        required=True,
        help="Project directory containing codex_skills route artifacts.",
    )
    parser.add_argument(
        "--output",
        default="",
        help="Optional path to write the comparison JSON report.",
    )
    parser.add_argument(
        "--pretty",
        action="store_true",
        help="Pretty-print JSON output with indentation.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_arg_parser()
    args = parser.parse_args(argv)

    report = build_offline_comparison(
        native_project_dir=args.native_project_dir,
        codex_project_dir=args.codex_project_dir,
    )
    indent = 2 if args.pretty else None
    payload = json.dumps(report, ensure_ascii=False, indent=indent)

    if args.output:
        output_path = Path(args.output).expanduser().resolve()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(payload + "\n", encoding="utf-8")

    sys.stdout.write(payload + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
