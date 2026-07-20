from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any


SENSITIVE_ASSIGNMENT_MARKERS = (
    "OPENAI_API_KEY=",
    "OPENAI_BASE_URL=",
)

SENSITIVE_VALUE_MARKERS = (
    "https://right.codes/codex/v1",
)

AUTH_JSON_MARKERS = (
    '"OPENAI_API_KEY"',
)

CONFIG_TOML_MARKERS = (
    'base_url = "',
)

_API_KEY_VALUE_PATTERN = re.compile(r'sk-[A-Za-z0-9_-]+')
_ENV_ASSIGNMENT_PATTERNS = (
    re.compile(r'(OPENAI_API_KEY=)[^"\s,]+'),
    re.compile(r'(OPENAI_BASE_URL=)[^"\s,]+'),
)
_JSON_FIELD_PATTERNS = (
    re.compile(r'("OPENAI_API_KEY"\s*:\s*")[^"]*(")'),
    re.compile(r'("OPENAI_BASE_URL"\s*:\s*")[^"]*(")'),
)
_UNREDACTED_ENV_ASSIGNMENT_PATTERNS = (
    re.compile(r'OPENAI_API_KEY=(?!<redacted>)[^"\s,]+'),
    re.compile(r'OPENAI_BASE_URL=(?!<redacted>)[^"\s,]+'),
)
_UNREDACTED_JSON_FIELD_PATTERNS = (
    re.compile(r'"OPENAI_API_KEY"\s*:\s*"(?!<redacted>)[^"]+"'),
    re.compile(r'"OPENAI_BASE_URL"\s*:\s*"(?!<redacted>)[^"]+"'),
)
_UNREDACTED_AUTH_JSON_PATTERN = re.compile(
    r'"OPENAI_API_KEY"\s*:\s*"(?!<redacted>)[^"]+"'
)
_UNREDACTED_CONFIG_TOML_PATTERN = re.compile(
    r'^(base_url\s*=\s*")(?!<redacted>)[^"]+(")\s*$',
    re.MULTILINE,
)


def _resolve_project_root(project_root: Any | None = None) -> Path:
    if project_root is None:
        return Path(__file__).resolve().parents[1]
    return Path(project_root).resolve()


def _safe_read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def _detect_markers(text: str, markers: tuple[str, ...]) -> list[str]:
    return [marker for marker in markers if marker and marker in text]


def _detect_unredacted_summary_markers(text: str) -> list[str]:
    matches: list[str] = []
    payload = str(text or "")
    if any(pattern.search(payload) for pattern in _UNREDACTED_ENV_ASSIGNMENT_PATTERNS):
        if "OPENAI_API_KEY=" in payload:
            matches.append("OPENAI_API_KEY=")
        if "OPENAI_BASE_URL=" in payload:
            matches.append("OPENAI_BASE_URL=")
    if any(pattern.search(payload) for pattern in _UNREDACTED_JSON_FIELD_PATTERNS):
        if '"OPENAI_API_KEY"' in payload:
            matches.append('"OPENAI_API_KEY"')
        if '"OPENAI_BASE_URL"' in payload:
            matches.append('"OPENAI_BASE_URL"')
    if "https://right.codes/codex/v1" in payload:
        matches.append("https://right.codes/codex/v1")
    if _API_KEY_VALUE_PATTERN.search(payload):
        matches.append("sk-like-token")
    deduped: list[str] = []
    for item in matches:
        if item not in deduped:
            deduped.append(item)
    return deduped


def _detect_unredacted_auth_json_markers(text: str) -> list[str]:
    payload = str(text or "")
    if _UNREDACTED_AUTH_JSON_PATTERN.search(payload):
        return ['"OPENAI_API_KEY"']
    return []


def _detect_unredacted_config_toml_markers(text: str) -> list[str]:
    payload = str(text or "")
    matches: list[str] = []
    if "https://right.codes/codex/v1" in payload:
        matches.append("https://right.codes/codex/v1")
    if _UNREDACTED_CONFIG_TOML_PATTERN.search(payload):
        matches.append('base_url = "')
    return matches


def scrub_host_visible_summary_text(text: str) -> str:
    scrubbed = str(text or "")
    for pattern in _ENV_ASSIGNMENT_PATTERNS:
        scrubbed = pattern.sub(r"\1<redacted>", scrubbed)
    for pattern in _JSON_FIELD_PATTERNS:
        scrubbed = pattern.sub(r"\1<redacted>\2", scrubbed)
    scrubbed = scrubbed.replace("https://right.codes/codex/v1", "<redacted>")
    scrubbed = _API_KEY_VALUE_PATTERN.sub("<redacted>", scrubbed)
    return scrubbed


def scrub_host_visible_summary_file(path: Any) -> bool:
    target = Path(path).resolve()
    original = _safe_read_text(target)
    if not original:
        return False
    scrubbed = scrub_host_visible_summary_text(original)
    if scrubbed == original:
        return False
    target.write_text(scrubbed, encoding="utf-8")
    return True


def redact_run_local_auth_json_text(text: str) -> str:
    payload = json.loads(str(text or "{}"))
    if not isinstance(payload, dict):
        return str(text or "")
    if "OPENAI_API_KEY" in payload:
        payload["OPENAI_API_KEY"] = "<redacted>"
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def redact_run_local_auth_json_file(path: Any) -> bool:
    target = Path(path).resolve()
    original = _safe_read_text(target)
    if not original:
        return False
    redacted = redact_run_local_auth_json_text(original)
    if redacted == original:
        return False
    target.write_text(redacted, encoding="utf-8")
    return True


def redact_run_local_config_toml_text(text: str) -> str:
    payload = str(text or "")
    return _UNREDACTED_CONFIG_TOML_PATTERN.sub(
        r'\1<redacted>\2',
        payload,
    )


def redact_run_local_config_toml_file(path: Any) -> bool:
    target = Path(path).resolve()
    original = _safe_read_text(target)
    if not original:
        return False
    redacted = redact_run_local_config_toml_text(original)
    if redacted == original:
        return False
    target.write_text(redacted, encoding="utf-8")
    return True


def _build_inventory_item(
    path: Path,
    *,
    project_root: Path,
    markers: list[str],
    action: str,
) -> dict[str, Any]:
    try:
        display_path = str(path.resolve().relative_to(project_root)).replace("\\", "/")
    except ValueError:
        display_path = str(path)
    return {
        "path": display_path,
        "matched_markers": list(markers),
        "recommended_action": action,
    }


def inventory_codex_artifact_exposure(
    *,
    project_root: Any | None = None,
) -> dict[str, Any]:
    resolved_project_root = _resolve_project_root(project_root)
    experiment_results_root = resolved_project_root / "experiment_results"

    host_visible_run_summaries: list[dict[str, Any]] = []
    host_visible_host_statuses: list[dict[str, Any]] = []
    run_local_auth_json: list[dict[str, Any]] = []
    run_local_config_toml: list[dict[str, Any]] = []
    probe_artifacts: list[dict[str, Any]] = []

    for path in sorted((experiment_results_root / "codex_runs").glob("*/run_summary.json")):
        text = _safe_read_text(path)
        markers = _detect_unredacted_summary_markers(text)
        if markers:
            host_visible_run_summaries.append(
                _build_inventory_item(
                    path,
                    project_root=resolved_project_root,
                    markers=markers,
                    action="scrub_host_visible_summary_in_place",
                )
            )

    for path in sorted((experiment_results_root / "codex_runs").glob("*/host_run_status.json")):
        text = _safe_read_text(path)
        markers = _detect_markers(
            text,
            SENSITIVE_ASSIGNMENT_MARKERS + SENSITIVE_VALUE_MARKERS,
        )
        if markers:
            host_visible_host_statuses.append(
                _build_inventory_item(
                    path,
                    project_root=resolved_project_root,
                    markers=markers,
                    action="scrub_host_visible_status_in_place",
                )
            )

    for path in sorted(experiment_results_root.rglob("auth.json")):
        text = _safe_read_text(path)
        markers = _detect_unredacted_auth_json_markers(text)
        if not markers:
            continue
        item = _build_inventory_item(
            path,
            project_root=resolved_project_root,
            markers=markers,
            action="redact_run_local_auth_json",
        )
        if "test_probes" in path.parts:
            probe_artifacts.append(item)
        else:
            run_local_auth_json.append(item)

    for path in sorted(experiment_results_root.rglob("config.toml")):
        text = _safe_read_text(path)
        markers = _detect_unredacted_config_toml_markers(text)
        if not markers:
            continue
        item = _build_inventory_item(
            path,
            project_root=resolved_project_root,
            markers=markers,
            action="redact_run_local_config_toml",
        )
        if "test_probes" in path.parts:
            probe_artifacts.append(item)
        else:
            run_local_config_toml.append(item)

    categories = {
        "host_visible_run_summaries": host_visible_run_summaries,
        "host_visible_host_statuses": host_visible_host_statuses,
        "run_local_auth_json": run_local_auth_json,
        "run_local_config_toml": run_local_config_toml,
        "probe_artifacts": probe_artifacts,
    }
    counts = {
        name: len(items)
        for name, items in categories.items()
    }
    total_exposed_files = sum(counts.values())
    return {
        "schema_version": "codex_artifact_scrub_inventory_v1",
        "project_root": str(resolved_project_root),
        "experiment_results_root": str(experiment_results_root),
        "counts": counts,
        "total_exposed_files": total_exposed_files,
        "categories": categories,
    }


def build_codex_artifact_scrub_plan_markdown(
    inventory: dict[str, Any],
) -> str:
    payload = inventory if isinstance(inventory, dict) else {}
    counts = payload.get("counts", {}) if isinstance(payload.get("counts", {}), dict) else {}
    categories = (
        payload.get("categories", {})
        if isinstance(payload.get("categories", {}), dict)
        else {}
    )

    lines = [
        "# Codex Artifact Scrub Plan",
        "",
        "## Summary",
        "",
        f"- Host-visible `run_summary.json` hits: `{int(counts.get('host_visible_run_summaries', 0) or 0)}`",
        f"- Host-visible `host_run_status.json` hits: `{int(counts.get('host_visible_host_statuses', 0) or 0)}`",
        f"- Historical run-local `auth.json` hits: `{int(counts.get('run_local_auth_json', 0) or 0)}`",
        f"- Historical run-local `config.toml` hits: `{int(counts.get('run_local_config_toml', 0) or 0)}`",
        f"- Probe artifact hits: `{int(counts.get('probe_artifacts', 0) or 0)}`",
        f"- Total targeted files: `{int(payload.get('total_exposed_files', 0) or 0)}`",
        "",
        "## Recommended Order",
        "",
        "1. Scrub host-visible summaries first so future sharing or debugging no longer re-exposes env-bearing command text.",
        "2. Redact historical run-local `auth.json` files because they can still carry direct API key material.",
        "3. Redact historical run-local `config.toml` files if internal base URLs should not remain in archived artifacts.",
        "4. Remove or scrub probe workspaces after extracting any evidence worth keeping.",
        "",
        "## Actions",
        "",
        "- `scrub_host_visible_summary_in_place`: redact `OPENAI_API_KEY=...` and `OPENAI_BASE_URL=...` command fragments plus any persisted sanitized-env regressions.",
        "- `scrub_host_visible_status_in_place`: only needed if a host status file ever carries the same markers; current scan may legitimately be zero.",
        "- `redact_run_local_auth_json`: rewrite `OPENAI_API_KEY` values to `<redacted>`.",
        "- `redact_run_local_config_toml`: replace sensitive `base_url` lines with `<redacted>` while leaving non-sensitive model metadata intact.",
        "- `remove_probe_workspace_after_review`: preferred for disposable test probes once needed evidence has been copied into stable notes.",
        "",
    ]

    for section_name, title in (
        ("host_visible_run_summaries", "Host-Visible Run Summaries"),
        ("host_visible_host_statuses", "Host-Visible Host Status"),
        ("run_local_auth_json", "Historical Run-Local Auth JSON"),
        ("run_local_config_toml", "Historical Run-Local Config TOML"),
        ("probe_artifacts", "Probe Artifacts"),
    ):
        items = categories.get(section_name, [])
        if not isinstance(items, list):
            items = []
        lines.append(f"## {title}")
        lines.append("")
        if not items:
            lines.append("- No matching files in this category.")
            lines.append("")
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            lines.append(
                f"- `{item.get('recommended_action', '')}` -> `{item.get('path', '')}`"
            )
        lines.append("")

    lines.extend(
        [
            "## Notes",
            "",
            "- This plan is path-only and intentionally does not repeat sensitive values.",
            "- Historical artifacts created before the runtime redaction fix should be treated as potentially exposed until scrubbed.",
            "- Secret rotation should be considered separately from artifact scrubbing.",
            "",
        ]
    )
    return "\n".join(lines)
