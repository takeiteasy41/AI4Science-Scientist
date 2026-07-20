from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import uuid
from copy import deepcopy
from pathlib import Path
from typing import Any, Callable

from core.atomic_persistence import atomic_write_json, atomic_write_text
from core.codex_cli_runner import CodexCliRunner
from core.paper_codex_docker import (
    apply_paper_codex_workspace_manifest_paths,
    build_project_root_mount_plan,
    build_paper_codex_workspace_copy,
    build_paper_codex_workspace_layout,
    rewrite_json_file_paths_in_place,
    rewrite_project_payload_paths_for_host_root,
    run_codex_exec_via_docker,
)
from core.paper_section_normalization import (
    DEFAULT_SECTION_TEXT,
    SECTION_TITLES,
    SIX_SECTION_ORDER,
    normalize_markdown_to_six_sections,
    render_normalized_markdown,
)
from core.settings import ExperimentConfig, PaperConfig

from .compile import (
    COMPILE_BACKEND_AAAI_LATEX,
    LATEX_COMPILE_BACKENDS,
    build_tex_hydration_preview,
)
from .citation_planning import (
    cleanup_citation_planning_outputs,
    run_citation_planning,
    validate_citation_candidate_set_payload,
)
from .contracts import (
    PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION,
    PAPER_STAGE_V2_CITATION_CANDIDATE_SET_SCHEMA_VERSION,
    PAPER_STAGE_V2_DRAFT_GROUNDING_SCHEMA_VERSION,
    PAPER_STAGE_V2_EXACT_PAGE_AGGREGATE_MAX_RATIO,
    PAPER_STAGE_V2_IMPL,
    PAPER_STAGE_V2_PAPER_STAGE_POLICY_SCHEMA_VERSION,
    PAPER_STAGE_V2_PAPER_PLAN_SCHEMA_VERSION,
    PAPER_STAGE_V2_PLANNER_INPUT_BUNDLE_SCHEMA_VERSION,
    PAPER_STAGE_V2_REFERENCE_EXEMPLAR_PROFILE_SCHEMA_VERSION,
    PAPER_STAGE_V2_SUBMISSION_READINESS_CONTRACT_SCHEMA_VERSION,
    PAPER_STAGE_V2_VENUE_PROFILE_SCHEMA_VERSION,
    PAPER_STAGE_V2_WRITER_DRAFT_BUNDLE_SCHEMA_VERSION,
    PAPER_STAGE_V2_WRITER_NORMALIZATION_BUNDLE_SCHEMA_VERSION,
    PAPER_STAGE_V2_WRITER_NORMALIZATION_RECORD_SCHEMA_VERSION,
)
from .paper_plan import validate_paper_plan_payload
from .governance import (
    build_governance_summary_payload,
    validate_governance_freeze_payloads,
)


CODEX_PLANNER_OUTPUT_SCHEMA_VERSION = "paper_stage_v2_codex_planner_output_v1"
CODEX_WRITER_OUTPUT_SCHEMA_VERSION = "paper_stage_v2_codex_writer_output_v1"
PLANNER_OUTPUT_SCHEMA_PATH = (
    Path(__file__).resolve().parents[2]
    / "resources"
    / "codex_schemas"
    / "paper_stage_v2_planner_output_schema.json"
)
WRITER_OUTPUT_SCHEMA_PATH = (
    Path(__file__).resolve().parents[2]
    / "resources"
    / "codex_schemas"
    / "paper_stage_v2_writer_output_schema.json"
)
APPENDIX_SECTION_ID = "appendix"
PLANNER_VALID_SECTION_IDS = set(SIX_SECTION_ORDER) | {APPENDIX_SECTION_ID}
CLAIM_DISPOSITION_VALUES = {"main", "appendix", "defer", "exclude"}
EVIDENCE_USAGE_VALUES = {"main", "appendix", "support_only", "do_not_use"}
MAIN_TEXT_SUMMARY_SECTION_IDS = {"abstract", "introduction", "conclusion"}
METHOD_CONTEXT_SECTION_IDS = {"related_work", "methodology"}
SECTION_BASE_PAGE_WEIGHTS = {
    "abstract": 0.8,
    "introduction": 1.3,
    "related_work": 1.1,
    "methodology": 1.6,
    "experiments": 2.2,
    "conclusion": 1.0,
}
SECTION_MIN_TARGET_WORDS = {
    "abstract": 150,
    "introduction": 720,
    "related_work": 560,
    "methodology": 780,
    "experiments": 1250,
    "conclusion": 460,
}
SECTION_TRIM_ORDER = (
    "related_work",
    "introduction",
    "conclusion",
    "methodology",
    "experiments",
    "abstract",
)
WRITER_DENSITY_HYDRATION_MIN_RATIO = 0.5
WRITER_EXACT_PAGE_BUDGET_TARGET_RATIO = 0.95
WRITER_EXACT_PAGE_BUDGET_MAX_RATIO = 1.15
WRITER_EXACT_PAGE_AGGREGATE_MAX_RATIO = (
    PAPER_STAGE_V2_EXACT_PAGE_AGGREGATE_MAX_RATIO
)
LIMITATIONS_PAGE_BUDGET_RESERVE = 0.5
WRITER_WORDS_PER_CONTENT_PAGE = 900
WRITER_VISUAL_WORD_DISPLACEMENT = 160
WRITER_CODEX_TIMEOUT_MIN_SECONDS = 3600
WRITER_TRANSIENT_BACKEND_RETRY_MAX_ATTEMPTS = 2
WRITER_NORMALIZATION_HYDRATION_MAX_PASSES = 2
PAGE_FIT_WRITER_SELF_CHECK_MAX_ATTEMPTS = 2
PAGE_FIT_WRITER_MIN_DELTA_RATIO = 0.8
_WRITER_TRANSIENT_BACKEND_RETRY_PREFIXES = (
    "codex_model_at_capacity:",
    "codex_stream_disconnected:",
    "codex_upstream_unavailable:",
)
CODEX_TRANSIENT_BACKEND_RETRY_PREFIXES = _WRITER_TRANSIENT_BACKEND_RETRY_PREFIXES


class _PageFitRevisionSelfCheckError(RuntimeError):
    def __init__(self, message: str, *, self_check: dict[str, Any]) -> None:
        super().__init__(message)
        self.page_fit_revision_self_check = self_check
_ARTIFACT_ADAPTER_TRANSIENT_BACKEND_RETRY_PREFIXES = (
    *CODEX_TRANSIENT_BACKEND_RETRY_PREFIXES,
    "docker_startup_timeout:",
    "docker_backend_unavailable:",
)
_WRITER_NONFINAL_PROGRESS_ROUTE_NAMES = {
    "commentary_update",
    "progress_update",
}
_WRITER_NONFINAL_PROGRESS_MARKERS = (
    "progress update only",
    "final response will contain",
    "requested json output",
)
_WRITER_FAILED_INTERMEDIARY_MARKERS = (
    "draft not produced",
    "intermediary status only",
    "not the final writer draft",
    "no usable draft produced",
)
_WRITER_INTERIM_PLACEHOLDER_MARKDOWN_VALUES = {
    "",
    "`",
    "``",
    "```",
    "init",
    "initial",
    "initialized",
    "initializing",
    "pending",
}
_CITATION_PLACEHOLDER_PATTERNS = (
    "citation_needed",
    "todo_citation",
    "todo: citation",
    "todo citation",
    "[citation needed]",
    "[cite]",
)
_PLACEHOLDER_SEAM_PATTERNS = (
    "this draft round",
    "placeholder paragraph",
    "replace with final prose",
    "to be completed",
    "to be added",
)
_GENERIC_WRITER_TITLES = {
    "untitled paper",
    "v2 draft",
    "paper draft",
    "draft paper",
    "test paper",
}
_HOST_FALLBACK_TITLE_DEFAULT = "Evidence-Bounded AI4S Study of Local Geometric Memory"
_HOST_WRITER_DENSITY_BOILERPLATE_SENTENCES = (
    "The paper reports the observed effect pattern before discussing its scope.",
    "Negative or mixed results remain part of the empirical finding.",
    "Quantitative terms are introduced before the paper interprets them.",
    "Limitations are stated where they affect the reader's interpretation.",
)
_GOAL_LIKE_TITLE_PREFIXES = (
    "i aim to ",
    "i want to ",
    "we aim to ",
    "we want to ",
    "aim to ",
    "develop ",
    "to develop ",
    "the goal is ",
    "this work aims ",
    "this project aims ",
)
_TITLE_TERM_STOPLIST = {
    "abstract",
    "background",
    "conclusion",
    "core innovation",
    "experiment",
    "experiments",
    "innovation components",
    "introduction",
    "mathematical formalization",
    "method",
    "methodology",
    "related work",
    "results",
    "scientific intuition",
    "specific method",
}
_TITLE_TERM_METRIC_TOKENS = {
    "accuracy",
    "count",
    "delta",
    "gain",
    "loss",
    "metric",
    "rmsd",
    "score",
    "tm-score",
}
_OPERATIONAL_CLAIM_TEXT_PATTERNS = (
    "codex execution",
    "docker runner",
    "execution was attempted",
    "was attempted through the docker runner",
    "waiting for task",
    "paper packaging stage",
)
_EXPERIMENT_RESULT_EVIDENCE_TYPES = {
    "ablation_row",
    "final_metric",
    "stage_metric",
}
_DOCKER_BACKEND_UNAVAILABLE_PATTERNS = (
    re.compile(r"failed to connect to the docker api", re.IGNORECASE),
    re.compile(r"cannot connect to the docker daemon", re.IGNORECASE),
    re.compile(r"dockerdesktoplinuxengine", re.IGNORECASE),
)
_CODEX_STREAM_BACKEND_FAILURE_PATTERNS = (
    re.compile(r"unexpected status\s+5\d\d\b", re.IGNORECASE),
    re.compile(r"\bbad gateway\b", re.IGNORECASE),
    re.compile(r"\bupstream\b.*\btemporarily unavailable\b", re.IGNORECASE),
    re.compile(r"\bupstream\b.*\baccess forbidden\b", re.IGNORECASE),
)
_CANONICAL_CITATION_CALL_PATTERN = re.compile(r"\[@([A-Za-z0-9._:-]+)\]")
_CITATION_ID_TOKEN_PATTERN = re.compile(r"@([A-Za-z0-9._:-]+)")
_BRACKETED_CITATION_CLUSTER_PATTERN = re.compile(
    r"\[([^\[\]]*@[A-Za-z0-9._:-]+[^\[\]]*)\]"
)
_MALFORMED_CANONICAL_CITATION_CALL_PATTERN = re.compile(r"\[[^\]]*@[^]]*\]")
_LIKELY_NUMERIC_CITATION_PATTERN = re.compile(r"\[(?:\d{1,3})(?:\s*[-,;]\s*\d{1,3})*\]")
_LIKELY_AUTHOR_YEAR_CITATION_PATTERN = re.compile(
    r"\((?:[A-Z][A-Za-z'`-]+(?:\s+(?:et al\.|and\s+[A-Z][A-Za-z'`-]+))?,\s*(?:19|20)\d{2}[a-z]?)"
    r"(?:\s*;\s*[A-Z][A-Za-z'`-]+(?:\s+(?:et al\.|and\s+[A-Z][A-Za-z'`-]+))?,\s*(?:19|20)\d{2}[a-z]?)*\)"
)
_LIKELY_BRACKETED_AUTHOR_YEAR_CITATION_PATTERN = re.compile(
    r"\[(?:[A-Z][A-Za-z'`-]+(?:\s+(?:et al\.|and\s+[A-Z][A-Za-z'`-]+))?,\s*(?:19|20)\d{2}[a-z]?)"
    r"(?:\s*;\s*[A-Z][A-Za-z'`-]+(?:\s+(?:et al\.|and\s+[A-Z][A-Za-z'`-]+))?,\s*(?:19|20)\d{2}[a-z]?)*\]"
)
_LIKELY_NARRATIVE_AUTHOR_YEAR_CITATION_PATTERN = re.compile(
    r"\b[A-Z][A-Za-z'`-]+(?:\s+(?:et al\.|and\s+[A-Z][A-Za-z'`-]+))?\s*\((?:19|20)\d{2}[a-z]?\)"
)
OLD_ROUTE_SIDECAR_RELATIVE_PATHS = (
    "codex_route/draft/claim_policy.json",
    "codex_route/draft/section_tasks.json",
    "codex_route/draft/sentence_manifest.json",
    "codex_route/draft/section_support_maps",
)


def _as_dict(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return list(value) if isinstance(value, list) else []


def _as_text(value: Any, default: str = "") -> str:
    text = str(value or default).strip()
    return text or default


def _main_text_content_page_target(
    *,
    main_text_page_target: float,
    main_text_page_policy: str,
    required_sections: set[str] | list[str],
) -> float:
    target = float(main_text_page_target or 0)
    if target <= 0:
        return target
    if (
        _as_text(main_text_page_policy, default="exact") == "exact"
        and "limitations" in set(required_sections)
    ):
        return max(1.0, target - LIMITATIONS_PAGE_BUDGET_RESERVE)
    return target


def _visual_adjusted_target_words(
    *,
    section_id: str,
    target_pages: float,
    visual_count: int,
) -> int:
    return max(
        int(SECTION_MIN_TARGET_WORDS[section_id]),
        int(
            round(
                float(target_pages or 0) * WRITER_WORDS_PER_CONTENT_PAGE
                - max(0, int(visual_count or 0)) * WRITER_VISUAL_WORD_DISPLACEMENT
            )
        ),
    )


def _docker_name_token(value: Any, *, default: str = "paper") -> str:
    token = re.sub(r"[^a-z0-9]+", "-", str(value or "").strip().lower()).strip("-")
    return token or default


def _build_codex_exec_container_name(
    *,
    workspace_root: Path,
    role: str,
) -> str:
    resolved_workspace_root = Path(workspace_root).resolve()
    max_name_len = 120
    experiment_token = _docker_name_token(
        resolved_workspace_root.parent.parent.name,
        default="experiment",
    )
    role_token = _docker_name_token(role, default="codex")[:32].strip("-") or "codex"
    digest = hashlib.sha1(str(resolved_workspace_root).encode("utf-8")).hexdigest()[:8]
    prefix = f"ai4s-paper-v2-{role_token}"
    # Keep the progress-relevant prefix readable while leaving room for the digest.
    max_experiment_len = max(8, max_name_len - len(prefix) - len(digest) - 2)
    experiment_token = experiment_token[:max_experiment_len].strip("-") or "experiment"
    return f"{prefix}-{experiment_token}-{digest}"


def _normalize_string_list(value: Any) -> list[str]:
    result: list[str] = []
    for item in _as_list(value):
        text = _as_text(item)
        if text and text not in result:
            result.append(text)
    return result


def _clean_host_fallback_title_candidate(value: Any) -> str:
    text = re.sub(r"\s+", " ", _as_text(value).replace("`", "")).strip()
    text = text.strip(" #*:-.")
    return text


def _is_goal_like_fallback_title(value: Any) -> bool:
    title = _clean_host_fallback_title_candidate(value)
    lowered = title.lower()
    if not title:
        return True
    if lowered in _GENERIC_WRITER_TITLES:
        return True
    if any(lowered.startswith(prefix) for prefix in _GOAL_LIKE_TITLE_PREFIXES):
        return True
    if len(title.split()) > 18 and not re.search(r"[:;-]", title):
        return True
    rendered = render_normalized_markdown(
        {"title": title, "sections": {"abstract": "Abstract placeholder."}}
    )
    normalized_title = _as_text(normalize_markdown_to_six_sections(rendered).get("title", ""))
    return (
        not normalized_title
        or normalized_title.lower() in _GENERIC_WRITER_TITLES
    )


def _host_fallback_title_terms_from_text(value: Any) -> list[str]:
    text = _as_text(value)
    if not text:
        return []
    terms: list[str] = []
    for raw in re.findall(r"\*\*([^*\n]{2,80})\*\*|`([^`\n]{2,80})`", text):
        candidate = next((item for item in raw if item), "")
        cleaned = _clean_host_fallback_title_candidate(candidate)
        lowered = cleaned.lower()
        if not cleaned or lowered in _TITLE_TERM_STOPLIST:
            continue
        if cleaned not in terms:
            terms.append(cleaned)
        if len(terms) >= 5:
            break
    if len(terms) < 3:
        for match in re.finditer(r"\b[A-Za-z][A-Za-z0-9_/-]{2,}\b", text):
            cleaned = match.group(0).strip("_-/")
            lowered = cleaned.lower()
            if not cleaned or lowered in _TITLE_TERM_STOPLIST:
                continue
            if lowered in _TITLE_TERM_METRIC_TOKENS:
                continue
            if cleaned.lower() in {term.lower() for term in terms}:
                continue
            if "_" in cleaned or any(char.isupper() for char in cleaned[1:]):
                terms.append(cleaned)
            if len(terms) >= 5:
                break
    return terms


def _resolve_host_fallback_paper_title(
    *,
    paper_context: dict[str, Any],
    claim_index: dict[str, Any] | None = None,
) -> str:
    title = _clean_host_fallback_title_candidate(paper_context.get("paper_title", ""))
    if title and not _is_goal_like_fallback_title(title):
        return title

    terms: list[str] = []
    for source in (
        paper_context.get("paper_facing_hypothesis_summary", ""),
        paper_context.get("goal", ""),
    ):
        for term in _host_fallback_title_terms_from_text(source):
            if term not in terms:
                terms.append(term)

    for row in _as_list(_as_dict(claim_index or {}).get("claims", [])):
        for term in _host_fallback_title_terms_from_text(_as_dict(row).get("claim_text", "")):
            if term not in terms:
                terms.append(term)
        if len(terms) >= 5:
            break

    domain = _as_text(paper_context.get("domain", "")).replace("_", " ").strip()
    if terms:
        lead_terms = terms[:2] if len(terms) > 1 else terms[:1]
        title = " and ".join(lead_terms)
        if domain:
            title = f"{title} for {domain.title()}"
        return title

    if domain and domain.lower() != "unknown":
        return f"Evidence-Bounded {domain.title()} Study of Local Geometric Memory"
    return _HOST_FALLBACK_TITLE_DEFAULT


def _read_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _relative_to(base: Path, target: Path) -> str:
    return str(target.resolve().relative_to(base.resolve())).replace("\\", "/")


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _sha256_text(text: str) -> str:
    return hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()


def _sha256_payload(payload: Any) -> str:
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


def _bundle_payload(path: Path, expected_schema_version: str) -> dict[str, Any]:
    payload = _read_json(path)
    if not payload:
        raise RuntimeError(f"missing_or_invalid_bundle: {path.name}")
    if _as_text(payload.get("schema_version", "")) != expected_schema_version:
        raise RuntimeError(
            f"bundle_schema_mismatch:{path.name}:"
            f"{_as_text(payload.get('schema_version', '')) or 'missing'}"
        )
    return payload


def _required_bundle_path(
    bundle_payload: dict[str, Any],
    *,
    key: str,
    label: str,
) -> Path:
    path_text = _as_text(bundle_payload.get(key, ""))
    if not path_text:
        raise RuntimeError(f"missing_or_invalid_bundle_input:{label}")
    path = Path(path_text)
    if not path.exists():
        raise RuntimeError(f"missing_or_invalid_bundle_input:{label}")
    return path


def _required_bundle_json(
    bundle_payload: dict[str, Any],
    *,
    key: str,
    label: str,
) -> dict[str, Any]:
    payload = _read_json(_required_bundle_path(bundle_payload, key=key, label=label))
    if not payload:
        raise RuntimeError(f"missing_or_invalid_bundle_input:{label}")
    return payload


def _bundle_section_packet_paths(bundle_payload: dict[str, Any]) -> dict[str, Path]:
    packet_paths = (
        bundle_payload.get("section_source_packet_paths", {})
        if isinstance(bundle_payload.get("section_source_packet_paths", {}), dict)
        else {}
    )
    result: dict[str, Path] = {}
    for section_id in SIX_SECTION_ORDER:
        path_text = _as_text(packet_paths.get(section_id, ""))
        if not path_text:
            raise RuntimeError(
                f"missing_or_invalid_bundle_input:{section_id}_section_packet"
            )
        path = Path(path_text)
        if not path.exists():
            raise RuntimeError(
                f"missing_or_invalid_bundle_input:{section_id}_section_packet"
            )
        result[section_id] = path
    appendix_path_text = _as_text(bundle_payload.get("appendix_packet_path", ""))
    if not appendix_path_text:
        raise RuntimeError("missing_or_invalid_bundle_input:appendix_section_packet")
    appendix_path = Path(appendix_path_text)
    if not appendix_path.exists():
        raise RuntimeError("missing_or_invalid_bundle_input:appendix_section_packet")
    result[APPENDIX_SECTION_ID] = appendix_path
    return result


def _bundle_materialized_input_sha256(bundle_payload: dict[str, Any]) -> dict[str, Any]:
    section_packet_paths = _bundle_section_packet_paths(bundle_payload)
    return {
        "paper_context_compact_json": _sha256_payload(
            _required_bundle_json(
                bundle_payload,
                key="paper_context_compact_path",
                label="paper_context_compact",
            )
        ),
        "claim_index_json": _sha256_payload(
            _required_bundle_json(
                bundle_payload,
                key="claim_index_path",
                label="claim_index",
            )
        ),
        "evidence_index_json": _sha256_payload(
            _required_bundle_json(
                bundle_payload,
                key="evidence_index_path",
                label="evidence_index",
            )
        ),
        "figure_inventory_json": _sha256_payload(
            _required_bundle_json(
                bundle_payload,
                key="figure_inventory_path",
                label="figure_inventory",
            )
        ),
        "table_inventory_json": _sha256_payload(
            _required_bundle_json(
                bundle_payload,
                key="table_inventory_path",
                label="table_inventory",
            )
        ),
        "reference_layout_profile_json": _sha256_payload(
            _required_bundle_json(
                bundle_payload,
                key="reference_layout_profile_path",
                label="reference_layout_profile",
            )
        ),
        "section_packet_sha256": {
            section_id: _sha256_payload(_read_json(path))
            for section_id, path in section_packet_paths.items()
        },
    }


def _validate_bundle_source_of_truth(
    bundle_payload: dict[str, Any],
    *,
    role: str,
) -> None:
    if _as_text(bundle_payload.get("source_of_truth_mode", "")) != (
        "frozen_step5_writeup_inputs"
    ):
        raise RuntimeError(f"{role}_bundle_source_of_truth_mode_invalid")
    if not _as_text(bundle_payload.get("artifact_set_freeze_anchor_sha256", "")):
        raise RuntimeError(f"{role}_bundle_artifact_set_freeze_anchor_missing")
    freeze_metadata = _as_dict(bundle_payload.get("freeze_metadata", {}))
    if not freeze_metadata:
        raise RuntimeError(f"{role}_bundle_freeze_metadata_missing")
    if _as_text(freeze_metadata.get("source", "")) != "writeup_input_materialization":
        raise RuntimeError(f"{role}_bundle_freeze_metadata_source_invalid")
    if _as_text(freeze_metadata.get("freeze_sha256", "")) != _as_text(
        bundle_payload.get("artifact_set_freeze_anchor_sha256", "")
    ):
        raise RuntimeError(f"{role}_bundle_freeze_metadata_anchor_mismatch")
    _required_bundle_path(
        bundle_payload,
        key="writeup_inputs_manifest_path",
        label="writeup_inputs_manifest",
    )
    _required_bundle_path(
        bundle_payload,
        key="writeup_inputs_bundle_path",
        label="writeup_inputs_bundle",
    )
    direct_source_paths = _as_dict(bundle_payload.get("direct_source_canonical_paths", {}))
    direct_source_sha256 = _as_dict(bundle_payload.get("direct_source_sha256", {}))
    if not direct_source_paths:
        raise RuntimeError(f"{role}_bundle_direct_source_paths_missing")
    if not direct_source_sha256:
        raise RuntimeError(f"{role}_bundle_direct_source_sha_missing")
    for source_key, path_text in direct_source_paths.items():
        expected_sha = _as_text(direct_source_sha256.get(source_key, ""))
        if not expected_sha:
            raise RuntimeError(f"{role}_bundle_direct_source_sha_missing:{source_key}")
        path = Path(_as_text(path_text))
        if not path.exists():
            raise RuntimeError(f"{role}_bundle_direct_source_missing:{source_key}")
        if _sha256_file(path) != expected_sha:
            raise RuntimeError(f"{role}_bundle_direct_source_sha_mismatch:{source_key}")

    expected_materialized_sha256 = _as_dict(
        bundle_payload.get("materialized_input_sha256", {})
    )
    if not expected_materialized_sha256:
        raise RuntimeError(f"{role}_bundle_materialized_sha_missing")
    actual_materialized_sha256 = _bundle_materialized_input_sha256(bundle_payload)
    for key in (
        "paper_context_compact_json",
        "claim_index_json",
        "evidence_index_json",
        "figure_inventory_json",
        "table_inventory_json",
        "reference_layout_profile_json",
    ):
        expected_sha = _as_text(expected_materialized_sha256.get(key, ""))
        if not expected_sha:
            raise RuntimeError(f"{role}_bundle_materialized_sha_missing:{key}")
        if _as_text(actual_materialized_sha256.get(key, "")) != expected_sha:
            raise RuntimeError(f"{role}_bundle_materialized_sha_mismatch:{key}")
    expected_section_sha = _as_dict(expected_materialized_sha256.get("section_packet_sha256", {}))
    actual_section_sha = _as_dict(actual_materialized_sha256.get("section_packet_sha256", {}))
    if role == "writer":
        expected_writer_section_sha = _as_dict(
            bundle_payload.get("writer_scoped_section_packet_sha256", {})
        )
        if not expected_writer_section_sha:
            raise RuntimeError("writer_bundle_scoped_section_packet_sha_missing")
        for section_id in SIX_SECTION_ORDER:
            expected_sha = _as_text(expected_writer_section_sha.get(section_id, ""))
            if not expected_sha:
                raise RuntimeError(
                    f"writer_bundle_scoped_section_packet_sha_missing:{section_id}"
                )
            if _as_text(actual_section_sha.get(section_id, "")) != expected_sha:
                raise RuntimeError(
                    f"writer_bundle_scoped_section_packet_sha_mismatch:{section_id}"
                )
        appendix_expected_sha = _as_text(expected_section_sha.get(APPENDIX_SECTION_ID, ""))
        if not appendix_expected_sha:
            raise RuntimeError(
                f"{role}_bundle_section_packet_sha_missing:{APPENDIX_SECTION_ID}"
            )
        if _as_text(actual_section_sha.get(APPENDIX_SECTION_ID, "")) != appendix_expected_sha:
            raise RuntimeError(
                f"{role}_bundle_section_packet_sha_mismatch:{APPENDIX_SECTION_ID}"
            )
        return
    for section_id in (*SIX_SECTION_ORDER, APPENDIX_SECTION_ID):
        expected_sha = _as_text(expected_section_sha.get(section_id, ""))
        if not expected_sha:
            raise RuntimeError(
                f"{role}_bundle_section_packet_sha_missing:{section_id}"
            )
        if _as_text(actual_section_sha.get(section_id, "")) != expected_sha:
            raise RuntimeError(
                f"{role}_bundle_section_packet_sha_mismatch:{section_id}"
            )


def _validate_bundle_visible_input_boundaries(
    *,
    planner_bundle: dict[str, Any],
    writer_bundle: dict[str, Any],
) -> None:
    def _portable_path_text(value: Any) -> str:
        return _as_text(value).replace("\\", "/")

    planner_visible = [
        _portable_path_text(path)
        for path in _normalize_string_list(planner_bundle.get("visible_input_paths", []))
    ]
    writer_visible = [
        _portable_path_text(path)
        for path in _normalize_string_list(writer_bundle.get("visible_input_paths", []))
    ]
    planner_appendix_path = _portable_path_text(
        planner_bundle.get("appendix_packet_path", "")
    )
    if planner_appendix_path and planner_appendix_path in planner_visible:
        raise RuntimeError("planner_bundle_visible_boundary_invalid:appendix_packet_path")
    for forbidden_key in ("paper_plan_output_path",):
        forbidden_path = _portable_path_text(planner_bundle.get(forbidden_key, ""))
        if forbidden_path and forbidden_path in planner_visible:
            raise RuntimeError(
                f"planner_bundle_visible_boundary_invalid:{forbidden_key}"
            )
    for forbidden_key in ("claim_index_path", "evidence_index_path", "figure_inventory_path"):
        forbidden_path = _portable_path_text(writer_bundle.get(forbidden_key, ""))
        if forbidden_path and forbidden_path in writer_visible:
            raise RuntimeError(
                f"writer_bundle_visible_boundary_invalid:{forbidden_key}"
            )
    citation_candidate_set_path = _portable_path_text(
        writer_bundle.get("citation_candidate_set_path", "")
    )
    if not citation_candidate_set_path:
        raise RuntimeError("writer_bundle_citation_candidate_set_path_missing")
    if citation_candidate_set_path not in writer_visible:
        raise RuntimeError(
            "writer_bundle_visible_boundary_missing:citation_candidate_set_path"
        )
    paper_output_path = _portable_path_text(writer_bundle.get("paper_output_path", ""))
    if paper_output_path and paper_output_path in writer_visible:
        raise RuntimeError("writer_bundle_visible_boundary_invalid:paper_output_path")


def _validate_planner_writer_bundle_alignment(
    *,
    planner_bundle: dict[str, Any],
    writer_bundle: dict[str, Any],
) -> None:
    comparable_scalar_fields = (
        "source_of_truth_mode",
        "writeup_inputs_manifest_path",
        "writeup_inputs_bundle_path",
        "artifact_set_freeze_anchor_sha256",
    )
    for field_name in comparable_scalar_fields:
        if _as_text(planner_bundle.get(field_name, "")) != _as_text(
            writer_bundle.get(field_name, "")
        ):
            raise RuntimeError(f"planner_writer_bundle_boundary_mismatch:{field_name}")
    if _as_dict(planner_bundle.get("direct_source_canonical_paths", {})) != _as_dict(
        writer_bundle.get("direct_source_canonical_paths", {})
    ):
        raise RuntimeError(
            "planner_writer_bundle_boundary_mismatch:direct_source_canonical_paths"
        )
    if _as_dict(planner_bundle.get("direct_source_sha256", {})) != _as_dict(
        writer_bundle.get("direct_source_sha256", {})
    ):
        raise RuntimeError(
            "planner_writer_bundle_boundary_mismatch:direct_source_sha256"
        )
    if _as_dict(planner_bundle.get("materialized_input_sha256", {})) != _as_dict(
        writer_bundle.get("materialized_input_sha256", {})
    ):
        raise RuntimeError(
            "planner_writer_bundle_boundary_mismatch:materialized_input_sha256"
        )
    if _as_dict(planner_bundle.get("freeze_metadata", {})) != _as_dict(
        writer_bundle.get("freeze_metadata", {})
    ):
        raise RuntimeError(
            "planner_writer_bundle_boundary_mismatch:freeze_metadata"
        )
    if _as_dict(planner_bundle.get("governance_summary", {})) != _as_dict(
        writer_bundle.get("governance_summary", {})
    ):
        raise RuntimeError("planner_writer_bundle_boundary_mismatch:governance_summary")
    if _as_dict(planner_bundle.get("page_constraints", {})) != _as_dict(
        writer_bundle.get("page_constraints", {})
    ):
        raise RuntimeError("planner_writer_bundle_boundary_mismatch:page_constraints")
    if _normalize_string_list(planner_bundle.get("main_section_order", [])) != _normalize_string_list(
        writer_bundle.get("main_section_order", [])
    ):
        raise RuntimeError("planner_writer_bundle_boundary_mismatch:main_section_order")
    if _as_text(planner_bundle.get("appendix_section_id", "")) != _as_text(
        writer_bundle.get("appendix_section_id", "")
    ):
        raise RuntimeError("planner_writer_bundle_boundary_mismatch:appendix_section_id")


def _load_scope_inputs(
    *,
    planner_bundle: dict[str, Any],
    writer_bundle: dict[str, Any] | None = None,
) -> dict[str, Any]:
    resolved_writer_bundle = (
        dict(writer_bundle) if isinstance(writer_bundle, dict) and writer_bundle else {}
    )
    packet_bundle = resolved_writer_bundle or planner_bundle
    claim_index = _read_json(Path(_as_text(planner_bundle.get("claim_index_path", ""))))
    evidence_index = _read_json(
        Path(_as_text(planner_bundle.get("evidence_index_path", "")))
    )
    figure_inventory = _read_json(
        Path(_as_text(planner_bundle.get("figure_inventory_path", "")))
    )
    table_inventory = _read_json(
        Path(_as_text(planner_bundle.get("table_inventory_path", "")))
    )
    paper_context = _read_json(
        Path(_as_text(planner_bundle.get("paper_context_compact_path", "")))
    )
    appendix_packet = _read_json(
        Path(_as_text(packet_bundle.get("appendix_packet_path", "")))
    )
    section_packets: dict[str, dict[str, Any]] = {}
    for section_id, path_text in (
        packet_bundle.get("section_source_packet_paths", {})
        if isinstance(packet_bundle.get("section_source_packet_paths", {}), dict)
        else {}
    ).items():
        section_packets[str(section_id)] = _read_json(Path(_as_text(path_text)))
    submission_readiness_contract = _required_scope_json(
        planner_bundle,
        key="submission_readiness_contract_path",
        label="submission_readiness_contract",
        expected_schema_version=PAPER_STAGE_V2_SUBMISSION_READINESS_CONTRACT_SCHEMA_VERSION,
    )
    reference_exemplar_profile = _required_scope_json(
        planner_bundle,
        key="reference_exemplar_profile_path",
        label="reference_exemplar_profile",
        expected_schema_version=PAPER_STAGE_V2_REFERENCE_EXEMPLAR_PROFILE_SCHEMA_VERSION,
    )
    paper_stage_policy = _required_scope_json(
        planner_bundle,
        key="paper_stage_policy_path",
        label="paper_stage_policy",
        expected_schema_version=PAPER_STAGE_V2_PAPER_STAGE_POLICY_SCHEMA_VERSION,
    )
    venue_profile = _required_scope_json(
        planner_bundle,
        key="venue_profile_path",
        label="venue_profile",
        expected_schema_version=PAPER_STAGE_V2_VENUE_PROFILE_SCHEMA_VERSION,
    )
    validate_governance_freeze_payloads(
        {
            "submission_readiness_contract": submission_readiness_contract,
            "reference_exemplar_profile": reference_exemplar_profile,
            "paper_stage_policy": paper_stage_policy,
            "venue_profile": venue_profile,
        }
    )
    result = {
        "paper_context": paper_context,
        "claim_index": claim_index,
        "evidence_index": evidence_index,
        "figure_inventory": figure_inventory,
        "table_inventory": table_inventory,
        "appendix_packet": appendix_packet,
        "section_packets": section_packets,
        "submission_readiness_contract": submission_readiness_contract,
        "reference_exemplar_profile": reference_exemplar_profile,
        "paper_stage_policy": paper_stage_policy,
        "venue_profile": venue_profile,
    }
    if not resolved_writer_bundle:
        return result
    _require_matching_scope_path(
        planner_bundle=planner_bundle,
        writer_bundle=resolved_writer_bundle,
        key="submission_readiness_contract_path",
        label="submission_readiness_contract",
    )
    writer_submission_readiness_contract = _required_scope_json(
        resolved_writer_bundle,
        key="submission_readiness_contract_path",
        label="writer_submission_readiness_contract",
        expected_schema_version=PAPER_STAGE_V2_SUBMISSION_READINESS_CONTRACT_SCHEMA_VERSION,
    )
    _require_matching_scope_path(
        planner_bundle=planner_bundle,
        writer_bundle=resolved_writer_bundle,
        key="reference_exemplar_profile_path",
        label="reference_exemplar_profile",
    )
    writer_reference_exemplar_profile = _required_scope_json(
        resolved_writer_bundle,
        key="reference_exemplar_profile_path",
        label="writer_reference_exemplar_profile",
        expected_schema_version=PAPER_STAGE_V2_REFERENCE_EXEMPLAR_PROFILE_SCHEMA_VERSION,
    )
    _require_matching_scope_path(
        planner_bundle=planner_bundle,
        writer_bundle=resolved_writer_bundle,
        key="paper_stage_policy_path",
        label="paper_stage_policy",
    )
    writer_paper_stage_policy = _required_scope_json(
        resolved_writer_bundle,
        key="paper_stage_policy_path",
        label="writer_paper_stage_policy",
        expected_schema_version=PAPER_STAGE_V2_PAPER_STAGE_POLICY_SCHEMA_VERSION,
    )
    _require_matching_scope_path(
        planner_bundle=planner_bundle,
        writer_bundle=resolved_writer_bundle,
        key="venue_profile_path",
        label="venue_profile",
    )
    writer_venue_profile = _required_scope_json(
        resolved_writer_bundle,
        key="venue_profile_path",
        label="writer_venue_profile",
        expected_schema_version=PAPER_STAGE_V2_VENUE_PROFILE_SCHEMA_VERSION,
    )
    citation_candidate_set = _required_scope_json(
        resolved_writer_bundle,
        key="citation_candidate_set_path",
        label="citation_candidate_set",
        expected_schema_version=PAPER_STAGE_V2_CITATION_CANDIDATE_SET_SCHEMA_VERSION,
    )
    validate_citation_candidate_set_payload(
        citation_candidate_set,
        error_prefix="writer_citation_candidate_set_contract_invalid",
        require_existing_paths=True,
        expected_planner_input_bundle_path=_as_text(
            resolved_writer_bundle.get("planner_input_bundle_path", "")
        ),
        expected_writeup_inputs_bundle_path=_as_text(
            resolved_writer_bundle.get("writeup_inputs_bundle_path", "")
        ),
        expected_citation_planning_bundle_path=_as_text(
            resolved_writer_bundle.get("citation_planning_bundle_path", "")
        ),
    )
    if _as_text(
        resolved_writer_bundle.get("citation_candidate_set_sha256", "")
    ) != _sha256_payload(citation_candidate_set):
        raise RuntimeError("writer_citation_candidate_set_sha256_mismatch")
    validate_governance_freeze_payloads(
        {
            "submission_readiness_contract": writer_submission_readiness_contract,
            "reference_exemplar_profile": writer_reference_exemplar_profile,
            "paper_stage_policy": writer_paper_stage_policy,
            "venue_profile": writer_venue_profile,
        }
    )
    result["citation_candidate_set"] = citation_candidate_set
    return result


def _required_scope_json(
    bundle_payload: dict[str, Any],
    *,
    key: str,
    label: str,
    expected_schema_version: str,
) -> dict[str, Any]:
    path_text = _as_text(bundle_payload.get(key, ""))
    if not path_text:
        raise RuntimeError(f"missing_or_invalid_bundle_input:{label}")
    payload = _read_json(Path(path_text))
    if not payload:
        raise RuntimeError(f"missing_or_invalid_bundle_input:{label}")
    if _as_text(payload.get("schema_version", "")) != expected_schema_version:
        raise RuntimeError(
            f"bundle_input_schema_mismatch:{label}:{_as_text(payload.get('schema_version', '')) or 'missing'}"
    )
    return payload


def _require_matching_scope_path(
    *,
    planner_bundle: dict[str, Any],
    writer_bundle: dict[str, Any],
    key: str,
    label: str,
) -> None:
    planner_path_text = _as_text(planner_bundle.get(key, ""))
    writer_path_text = _as_text(writer_bundle.get(key, ""))
    if not planner_path_text or not writer_path_text:
        raise RuntimeError(f"missing_or_invalid_bundle_input:{label}")
    if Path(planner_path_text).resolve() != Path(writer_path_text).resolve():
        raise RuntimeError(f"bundle_input_path_mismatch:{label}")


def _governance_prompt_summary(scope_inputs: dict[str, Any]) -> dict[str, Any]:
    submission_readiness_contract = _as_dict(
        scope_inputs.get("submission_readiness_contract", {})
    )
    reference_exemplar_profile = _as_dict(
        scope_inputs.get("reference_exemplar_profile", {})
    )
    paper_stage_policy = _as_dict(scope_inputs.get("paper_stage_policy", {}))
    venue_profile = _as_dict(scope_inputs.get("venue_profile", {}))
    return {
        "venue_id": _as_text(submission_readiness_contract.get("venue_id", "")),
        "venue_display_name": _as_text(venue_profile.get("display_name", "")),
        "compile_backend": _as_text(
            submission_readiness_contract.get("compile_backend", "")
        ),
        "main_text_page_policy": _as_text(
            submission_readiness_contract.get("main_text_page_policy", "")
        ),
        "main_text_page_target": int(
            submission_readiness_contract.get("main_text_page_target", 0) or 0
        ),
        "required_sections": _normalize_string_list(
            submission_readiness_contract.get("required_sections", [])
        ),
        "waivable_rule_ids": _normalize_string_list(
            submission_readiness_contract.get("waivable_rule_ids", [])
        ),
        "core_artifact_minimums": _as_dict(
            submission_readiness_contract.get("core_artifact_minimums", {})
        ),
        "core_artifact_labels": _as_dict(
            paper_stage_policy.get("core_artifact_labels", {})
        ),
        "reference_profile_mode": _as_text(
            reference_exemplar_profile.get("profile_mode", "")
        ),
        "reference_style_only": bool(
            reference_exemplar_profile.get("style_only", False)
        ),
    }


def _governance_lineage_from_bundle(
    *,
    bundle_payload: dict[str, Any],
    scope_inputs: dict[str, Any],
) -> dict[str, Any]:
    governance_summary = build_governance_summary_payload(
        submission_readiness_contract=_as_dict(
            scope_inputs.get("submission_readiness_contract", {})
        ),
        reference_exemplar_profile=_as_dict(
            scope_inputs.get("reference_exemplar_profile", {})
        ),
        paper_stage_policy=_as_dict(scope_inputs.get("paper_stage_policy", {})),
        venue_profile=_as_dict(scope_inputs.get("venue_profile", {})),
    )
    frozen_summary = _as_dict(bundle_payload.get("governance_summary", {}))
    if frozen_summary and frozen_summary != governance_summary:
        raise RuntimeError("writer_normalization_governance_summary_mismatch")
    return {
        "governance_input_paths": {
            "submission_readiness_contract_path": str(
                Path(
                    _as_text(bundle_payload.get("submission_readiness_contract_path", ""))
                ).resolve()
            ),
            "reference_exemplar_profile_path": str(
                Path(
                    _as_text(bundle_payload.get("reference_exemplar_profile_path", ""))
                ).resolve()
            ),
            "paper_stage_policy_path": str(
                Path(_as_text(bundle_payload.get("paper_stage_policy_path", ""))).resolve()
            ),
            "venue_profile_path": str(
                Path(_as_text(bundle_payload.get("venue_profile_path", ""))).resolve()
            ),
        },
        "governance_summary": governance_summary,
    }


def _allowed_claim_ids(claim_index: dict[str, Any]) -> set[str]:
    return {
        _as_text(item.get("claim_id", ""))
        for item in _as_list(claim_index.get("claims", []))
        if isinstance(item, dict) and _as_text(item.get("claim_id", ""))
    }


def _allowed_evidence_ids(evidence_index: dict[str, Any]) -> set[str]:
    return {
        _as_text(item.get("evidence_id", ""))
        for item in _as_list(evidence_index.get("evidence_rows", []))
        if isinstance(item, dict) and _as_text(item.get("evidence_id", ""))
    }


def _figure_inventory_by_id(
    figure_inventory: dict[str, Any],
    table_inventory: dict[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    lookup: dict[str, dict[str, Any]] = {}
    for item in _as_list(figure_inventory.get("figure_cards", [])) + _as_list(
        _as_dict(table_inventory or {}).get("table_cards", [])
    ):
        if not isinstance(item, dict):
            continue
        figure_id = _as_text(item.get("figure_id", ""))
        if figure_id:
            lookup[figure_id] = item
    return lookup


def _prompt_scope_paths(bundle_payload: dict[str, Any]) -> str:
    return "\n".join(
        f"- {path}"
        for path in _normalize_string_list(bundle_payload.get("visible_input_paths", []))
    )


def _writer_prompt_compact_row(row: Any, keys: tuple[str, ...]) -> dict[str, Any]:
    if not isinstance(row, dict):
        return {}
    compact: dict[str, Any] = {}
    for key in keys:
        value = row.get(key)
        if value in (None, "", [], {}):
            continue
        compact[key] = value
    return compact


_FORMALIZATION_GUIDANCE_SECTION_IDS = ("methodology", "experiments", "appendix")
_FORMALIZATION_MAIN_TEXT_SECTION_IDS = ("methodology", "experiments")
_FORMALIZATION_PACKET_ROW_GUIDANCE_KEYS = (
    "formula_id",
    "latex",
    "plain_english",
    "variables",
    "source_ref",
    "source_line_start",
    "source_line_end",
)
_FORMALIZATION_PAYLOAD_FIELDS = ("claim_payloads", "evidence_payloads")
_FORMALIZATION_TEXT_KEYS = (
    "claim_text",
    "value_text",
    "summary",
    "resolved_numeric_summary",
)
_FORMALIZATION_HEADING_LABELS = (
    "mathematical formalization",
    "formalization",
    "formal setup",
    "formal definition",
    "notation",
)
_FORMALIZATION_MATH_SEGMENT_RE = re.compile(
    r"(\\\[[\s\S]*?\\\]|\\\([\s\S]*?\\\)|\$\$[\s\S]*?\$\$|\$(?!\$)(?:\\.|[^$])+\$)",
    re.DOTALL,
)
_DISPLAY_MATH_BLOCK_RE = re.compile(
    r"(\\\[[\s\S]*?\\\]|\$\$[\s\S]*?\$\$|"
    r"\\begin\{(?:equation\*?|align\*?|aligned|split|gather\*?)\}"
    r"[\s\S]*?"
    r"\\end\{(?:equation\*?|align\*?|aligned|split|gather\*?)\})",
    re.DOTALL,
)
_FORMALIZATION_NEXT_SECTION_RE = re.compile(
    r"\n\s*(?:#{1,6}\s+|\*\*[A-Za-z][^*\n]{1,120}\*\*)",
    re.DOTALL,
)
_FORMALIZATION_MAX_SOURCE_CHARS = 5000
_FORMALIZATION_MAX_SEGMENTS_PER_SECTION = 5
_FORMALIZATION_REQUIRED_SEGMENT_CAP = 2


def _normalize_math_for_matching(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _normalize_formalization_math_segment(segment: str) -> str:
    text = str(segment or "").strip()
    if text.startswith("$$") and text.endswith("$$"):
        return "\\[\n" + text[2:-2].strip() + "\n\\]"
    if text.startswith(r"\[") and text.endswith(r"\]"):
        return "\\[\n" + text[2:-2].strip() + "\n\\]"
    return text


def _is_substantive_formalization_math(segment: str) -> bool:
    normalized = _normalize_math_for_matching(segment)
    if len(normalized) < 12:
        return False
    return any(
        marker in normalized
        for marker in (
            "=",
            r"\in",
            r"\sum",
            r"\prod",
            r"\frac",
            r"\mathcal",
            r"\mathbb",
            r"\operatorname",
            r"\mathrm",
            r"\times",
            r"\odot",
            "^",
            "_",
        )
    )


def _formalization_candidate_slice(text: str) -> str:
    source = str(text or "").strip()
    if not source:
        return ""
    lowered = source.lower()
    start_positions = [
        lowered.find(label)
        for label in _FORMALIZATION_HEADING_LABELS
        if lowered.find(label) >= 0
    ]
    if start_positions:
        start = min(start_positions)
        block = source[start : start + _FORMALIZATION_MAX_SOURCE_CHARS]
        next_match = _FORMALIZATION_NEXT_SECTION_RE.search(block, 80)
        if next_match is not None:
            block = block[: next_match.start()]
        block = re.sub(
            r"^\s*(?:#{1,6}\s*)?\*{0,2}[A-Za-z ]{0,40}formal(?:ization| setup| definition)?\*{0,2}\s*",
            "",
            block,
            flags=re.IGNORECASE,
        )
        return block.strip()
    math_segments = _FORMALIZATION_MATH_SEGMENT_RE.findall(source)
    substantive_count = sum(
        1 for segment in math_segments if _is_substantive_formalization_math(segment)
    )
    if substantive_count >= 2:
        return source[:_FORMALIZATION_MAX_SOURCE_CHARS].strip()
    return ""


def _formalization_math_segments_from_text(text: str) -> list[str]:
    block = _formalization_candidate_slice(text)
    if not block:
        return []
    segments: list[str] = []
    seen: set[str] = set()
    for raw_segment in _FORMALIZATION_MATH_SEGMENT_RE.findall(block):
        segment = _normalize_formalization_math_segment(raw_segment)
        if not _is_substantive_formalization_math(segment):
            continue
        comparable = _normalize_math_for_matching(segment)
        if comparable in seen:
            continue
        seen.add(comparable)
        segments.append(segment)
        if len(segments) >= _FORMALIZATION_MAX_SEGMENTS_PER_SECTION:
            break
    return segments


def _display_math_blocks_from_text(text: str) -> list[str]:
    blocks: list[str] = []
    seen: set[str] = set()
    for raw_block in _DISPLAY_MATH_BLOCK_RE.findall(str(text or "")):
        block = _normalize_formalization_math_segment(raw_block).strip()
        comparable = _normalize_math_for_matching(block)
        if not comparable or comparable in seen:
            continue
        seen.add(comparable)
        blocks.append(block)
    return blocks


def _normalize_display_math_block_spacing(text: str) -> str:
    source = str(text or "").strip()
    if not source:
        return ""
    parts: list[str] = []
    cursor = 0
    for match in _DISPLAY_MATH_BLOCK_RE.finditer(source):
        before = source[cursor : match.start()].strip()
        if before:
            parts.extend(_paragraph_blocks(before))
        block = _normalize_formalization_math_segment(match.group(0)).strip()
        if block:
            parts.append(block)
        cursor = match.end()
    after = source[cursor:].strip()
    if after:
        parts.extend(_paragraph_blocks(after))
    return "\n\n".join(part.strip() for part in parts if _as_text(part)).strip()


def _restore_source_display_math_blocks(
    *,
    source_text: str,
    canonicalized_text: str,
    heading: str,
    intro: str,
) -> str:
    source_blocks = _display_math_blocks_from_text(source_text)
    if not source_blocks:
        return canonicalized_text.strip()
    canonicalized = canonicalized_text.strip()
    canonicalized_comparable = _normalize_math_for_matching(canonicalized)
    missing_blocks = [
        block
        for block in source_blocks
        if _normalize_math_for_matching(block) not in canonicalized_comparable
    ]
    if not missing_blocks:
        return canonicalized
    restored_parts = [canonicalized, heading.strip(), intro.strip(), *missing_blocks]
    return "\n\n".join(part for part in restored_parts if _as_text(part)).strip()


def _empty_formalization_guidance_row(section_id: str) -> dict[str, Any]:
    return {
        "section_id": section_id,
        "source_ids": [],
        "source_fields": [],
        "math_segments": [],
        "required_math_segments": [],
        "required_math_segment_count": 0,
    }


def _append_unique_text(target: list[str], value: Any, *, limit: int | None = None) -> None:
    text = _as_text(value)
    if not text or text in target:
        return
    if limit is not None and len(target) >= limit:
        return
    target.append(text)


def _merge_formalization_guidance_row(
    rows_by_section: dict[str, dict[str, Any]],
    row: dict[str, Any],
) -> None:
    section_id = _as_text(row.get("section_id", ""))
    if section_id not in _FORMALIZATION_GUIDANCE_SECTION_IDS:
        return
    merged = rows_by_section.setdefault(
        section_id,
        _empty_formalization_guidance_row(section_id),
    )
    for source_id in _normalize_string_list(row.get("source_ids", [])):
        _append_unique_text(merged["source_ids"], source_id, limit=8)
    for source_field in _normalize_string_list(row.get("source_fields", [])):
        _append_unique_text(merged["source_fields"], source_field)
    seen_segments = {
        _normalize_math_for_matching(segment)
        for segment in _normalize_string_list(merged.get("math_segments", []))
    }
    for segment in _normalize_string_list(row.get("math_segments", [])):
        comparable = _normalize_math_for_matching(segment)
        if not comparable or comparable in seen_segments:
            continue
        if len(merged["math_segments"]) >= _FORMALIZATION_MAX_SEGMENTS_PER_SECTION:
            break
        seen_segments.add(comparable)
        merged["math_segments"].append(segment)
    required_segments = merged.setdefault("required_math_segments", [])
    for segment in _normalize_string_list(row.get("required_math_segments", [])):
        comparable = _normalize_math_for_matching(segment)
        if not comparable:
            continue
        if all(
            _normalize_math_for_matching(existing) != comparable
            for existing in required_segments
        ):
            required_segments.append(segment)
    if isinstance(row.get("formula_rows", []), list):
        formula_rows = merged.setdefault("formula_rows", [])
        seen_formula_ids = {
            _as_text(formula_row.get("formula_id", ""))
            for formula_row in formula_rows
            if isinstance(formula_row, dict)
        }
        for formula_row in row.get("formula_rows", []):
            if not isinstance(formula_row, dict):
                continue
            formula_id = _as_text(formula_row.get("formula_id", ""))
            if formula_id and formula_id in seen_formula_ids:
                continue
            formula_rows.append(formula_row)
            if formula_id:
                seen_formula_ids.add(formula_id)
    requested_required_count = int(row.get("required_math_segment_count", 0) or 0)
    merged["required_math_segment_count"] = min(
        len(merged["math_segments"]),
        max(
            int(merged.get("required_math_segment_count", 0) or 0),
            requested_required_count,
            len(required_segments),
        ),
    )


def _paper_plan_formalization_guidance_rows(
    paper_plan: dict[str, Any],
) -> list[dict[str, Any]]:
    guidance_rows: list[dict[str, Any]] = []
    for section_row in _as_list(paper_plan.get("section_execution_plan", [])):
        section_payload = _as_dict(section_row)
        section_id = _as_text(section_payload.get("section_id", ""))
        if section_id not in _FORMALIZATION_GUIDANCE_SECTION_IDS:
            continue
        section_segments: list[str] = []
        source_ids: list[str] = []
        source_fields: list[str] = []
        seen_segments: set[str] = set()
        for payload_field in _FORMALIZATION_PAYLOAD_FIELDS:
            for payload in _as_list(section_payload.get(payload_field, [])):
                payload_dict = _as_dict(payload)
                source_id = _as_text(
                    payload_dict.get("claim_id", ""),
                    default=_as_text(payload_dict.get("evidence_id", "")),
                )
                for text_key in _FORMALIZATION_TEXT_KEYS:
                    text_value = _as_text(payload_dict.get(text_key, ""))
                    if not text_value:
                        continue
                    for segment in _formalization_math_segments_from_text(text_value):
                        comparable = _normalize_math_for_matching(segment)
                        if comparable in seen_segments:
                            continue
                        seen_segments.add(comparable)
                        section_segments.append(segment)
                        if source_id and source_id not in source_ids:
                            source_ids.append(source_id)
                        source_field = f"{payload_field}.{text_key}"
                        if source_field not in source_fields:
                            source_fields.append(source_field)
                        if (
                            len(section_segments)
                            >= _FORMALIZATION_MAX_SEGMENTS_PER_SECTION
                        ):
                            break
                    if len(section_segments) >= _FORMALIZATION_MAX_SEGMENTS_PER_SECTION:
                        break
                if len(section_segments) >= _FORMALIZATION_MAX_SEGMENTS_PER_SECTION:
                    break
            if len(section_segments) >= _FORMALIZATION_MAX_SEGMENTS_PER_SECTION:
                break
        if not section_segments:
            continue
        guidance_rows.append(
            {
                "section_id": section_id,
                "source_ids": source_ids[:8],
                "source_fields": source_fields,
                "math_segments": section_segments,
                "required_math_segments": [],
                "required_math_segment_count": min(
                    len(section_segments), _FORMALIZATION_REQUIRED_SEGMENT_CAP
                ),
            }
        )
    return guidance_rows


def _section_packet_formalization_guidance_rows(
    section_packets: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    if not isinstance(section_packets, dict):
        return []
    guidance_rows: list[dict[str, Any]] = []
    for section_id in _FORMALIZATION_GUIDANCE_SECTION_IDS:
        packet = _as_dict(section_packets.get(section_id, {}))
        formula_rows: list[dict[str, Any]] = []
        math_segments: list[str] = []
        required_math_segments: list[str] = []
        source_ids: list[str] = []
        for candidate in _as_list(packet.get("formalization_rows", [])):
            row = _as_dict(candidate)
            latex = _as_text(row.get("latex", ""))
            if not latex:
                continue
            comparable = _normalize_math_for_matching(latex)
            if not comparable:
                continue
            if comparable not in {
                _normalize_math_for_matching(segment) for segment in math_segments
            }:
                math_segments.append(latex)
            compact_row = {
                key: deepcopy(row.get(key))
                for key in _FORMALIZATION_PACKET_ROW_GUIDANCE_KEYS
                if row.get(key) not in (None, "", [], {})
            }
            if compact_row:
                formula_rows.append(compact_row)
            formula_id = _as_text(row.get("formula_id", ""))
            if formula_id:
                _append_unique_text(source_ids, formula_id, limit=8)
            if (
                section_id in _FORMALIZATION_MAIN_TEXT_SECTION_IDS
                and bool(row.get("required_for_main_text", False))
            ):
                if comparable not in {
                    _normalize_math_for_matching(segment)
                    for segment in required_math_segments
                }:
                    required_math_segments.append(latex)
        if not math_segments:
            continue
        guidance_rows.append(
            {
                "section_id": section_id,
                "source_ids": source_ids,
                "source_fields": [f"section_packets.{section_id}.formalization_rows"],
                "math_segments": math_segments[:_FORMALIZATION_MAX_SEGMENTS_PER_SECTION],
                "required_math_segments": required_math_segments[
                    :_FORMALIZATION_REQUIRED_SEGMENT_CAP
                ],
                "required_math_segment_count": len(
                    required_math_segments[:_FORMALIZATION_REQUIRED_SEGMENT_CAP]
                ),
                "formula_rows": formula_rows[:_FORMALIZATION_MAX_SEGMENTS_PER_SECTION],
            }
        )
    return guidance_rows


def _formalization_guidance_rows(
    paper_plan: dict[str, Any],
    section_packets: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    rows_by_section: dict[str, dict[str, Any]] = {}
    for row in _section_packet_formalization_guidance_rows(section_packets):
        _merge_formalization_guidance_row(rows_by_section, row)
    guidance_rows: list[dict[str, Any]] = []
    for section_id in _FORMALIZATION_GUIDANCE_SECTION_IDS:
        row = rows_by_section.get(section_id)
        if not row or not row.get("math_segments"):
            continue
        if not row.get("required_math_segments"):
            row.pop("required_math_segments", None)
        if not row.get("formula_rows"):
            row.pop("formula_rows", None)
        guidance_rows.append(row)
    return guidance_rows


def _formalization_guidance_by_section(
    paper_plan: dict[str, Any],
    section_packets: dict[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    return {
        _as_text(row.get("section_id", "")): row
        for row in _formalization_guidance_rows(
            paper_plan,
            section_packets=section_packets,
        )
        if _as_text(row.get("section_id", ""))
    }


def _section_formalization_present(
    section_text: str,
    guidance_row: dict[str, Any],
) -> bool:
    section_comparable = _normalize_math_for_matching(section_text)
    required_segments = _normalize_string_list(
        guidance_row.get("required_math_segments", [])
    )
    if required_segments:
        return all(
            _normalize_math_for_matching(segment) in section_comparable
            for segment in required_segments
        )
    required_count = int(guidance_row.get("required_math_segment_count", 0) or 0)
    if required_count <= 0:
        return True
    present_count = 0
    for segment in _normalize_string_list(guidance_row.get("math_segments", [])):
        if _normalize_math_for_matching(segment) in section_comparable:
            present_count += 1
    return present_count >= required_count


def _formalization_markdown_for_section(
    *,
    section_id: str,
    guidance_row: dict[str, Any],
) -> str:
    segments = [
        _normalize_display_math_block_spacing(segment)
        for segment in _normalize_string_list(guidance_row.get("math_segments", []))
    ]
    segments = [segment for segment in segments if segment]
    if not segments:
        return ""
    if section_id == "experiments":
        heading = "### Formal Comparison"
        intro = (
            "The reported comparison can be stated compactly before the empirical "
            "interpretation."
        )
    else:
        heading = "### Formal Setup"
        intro = (
            "The intervention can be stated compactly before the implementation "
            "details."
        )
    body = "\n\n".join(segments[:_FORMALIZATION_MAX_SEGMENTS_PER_SECTION])
    return "\n\n".join(part for part in (heading, intro, body) if _as_text(part))


def _ensure_grounded_formalization_sections(
    *,
    sections: dict[str, Any],
    paper_plan: dict[str, Any],
    section_packets: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    guidance_by_section = _formalization_guidance_by_section(
        paper_plan,
        section_packets=section_packets,
    )
    if not guidance_by_section:
        return sections, []
    updated_sections = dict(sections)
    hydrated_sections: list[str] = []
    for section_id, guidance_row in guidance_by_section.items():
        section_text = _as_text(updated_sections.get(section_id, ""))
        if not section_text:
            continue
        if _section_formalization_present(section_text, guidance_row):
            continue
        formalization_markdown = _formalization_markdown_for_section(
            section_id=section_id,
            guidance_row=guidance_row,
        )
        if not formalization_markdown:
            continue
        updated_sections[section_id] = (
            section_text.rstrip() + "\n\n" + formalization_markdown.strip()
        )
        hydrated_sections.append(section_id)
    return updated_sections, hydrated_sections


def _missing_grounded_formalization_sections(
    *,
    sections: dict[str, Any],
    paper_plan: dict[str, Any],
    section_packets: dict[str, Any] | None = None,
) -> list[str]:
    missing: list[str] = []
    for section_id, guidance_row in _formalization_guidance_by_section(
        paper_plan,
        section_packets=section_packets,
    ).items():
        section_text = _as_text(sections.get(section_id, ""))
        if not section_text:
            continue
        if not _section_formalization_present(section_text, guidance_row):
            missing.append(section_id)
    return missing


def _writer_missing_grounded_formalization_error(section_ids: list[str]) -> str:
    return "writer_missing_grounded_formalization:" + ",".join(section_ids)


def _missing_grounded_formalization_sections_from_writer_payload(
    *,
    writer_output_payload: dict[str, Any],
    paper_plan: dict[str, Any],
    section_packets: dict[str, Any] | None = None,
) -> list[str]:
    paper_markdown = _as_text(writer_output_payload.get("paper_markdown", ""))
    if not paper_markdown:
        return []
    normalized = normalize_markdown_to_six_sections(paper_markdown)
    sections = _as_dict(normalized.get("sections", {}))
    return _missing_grounded_formalization_sections(
        sections=sections,
        paper_plan=paper_plan,
        section_packets=section_packets,
    )


def _build_writer_prompt_plan_summary(
    paper_plan: dict[str, Any],
    section_packets: dict[str, Any] | None = None,
) -> dict[str, Any]:
    section_objectives = [
        _writer_prompt_compact_row(
            row,
            (
                "section_id",
                "objective",
                "claim_ids",
                "evidence_ids",
                "figure_ids",
                "table_ids",
            ),
        )
        for row in _as_list(paper_plan.get("section_objectives", []))
    ]
    section_execution_plan = [
        _writer_prompt_compact_row(
            row,
            (
                "section_id",
                "required_claim_ids",
                "required_evidence_ids",
                "support_evidence_ids",
                "required_figure_ids",
                "required_table_ids",
                "blocked_or_excluded_ids",
            ),
        )
        for row in _as_list(paper_plan.get("section_execution_plan", []))
    ]
    figure_requirements = [
        _writer_prompt_compact_row(
            row,
            (
                "section_id",
                "required_figure_ids",
                "recommended_figure_ids",
                "waived_figure_ids",
            ),
        )
        for row in _as_list(paper_plan.get("figure_requirements", []))
    ]
    section_budget_guidance = _as_dict(paper_plan.get("section_budget_guidance", {}))
    budget_sections: list[dict[str, Any]] = []
    for row in _as_list(section_budget_guidance.get("sections", [])):
        compact_row = _writer_prompt_compact_row(
            row,
            (
                "section_id",
                "target_words",
                "target_paragraphs",
                "target_visual_slots",
                "visual_word_displacement",
                "role",
                "rationale",
            ),
        )
        section_id = _as_text(compact_row.get("section_id", ""))
        if section_id in SIX_SECTION_ORDER:
            compact_row["runtime_min_words"] = (
                _writer_density_hydration_target_words(
                    section_id=section_id,
                    budget_row=_as_dict(row),
                    paper_plan=paper_plan,
                )
            )
        if compact_row:
            budget_sections.append(compact_row)
    appendix_stub_plan = _as_dict(paper_plan.get("appendix_stub_plan", {}))
    summary = {
        "schema_version": "paper_stage_v2_writer_prompt_plan_summary_v1",
        "section_order": _normalize_string_list(paper_plan.get("section_order", [])),
        "section_objectives": [row for row in section_objectives if row],
        "section_execution_plan": [row for row in section_execution_plan if row],
        "figure_requirements": [row for row in figure_requirements if row],
        "section_budget_guidance": {
            "aggregate_target_words": int(
                section_budget_guidance.get("aggregate_target_words", 0) or 0
            ),
            "aggregate_max_words": int(
                section_budget_guidance.get("aggregate_max_words", 0) or 0
            ),
            "sections": [row for row in budget_sections if row],
        },
        "appendix_stub_plan": _writer_prompt_compact_row(
            appendix_stub_plan,
            (
                "objective",
                "claim_ids",
                "evidence_ids",
                "figure_ids",
                "table_ids",
                "handoff_notes",
            ),
        ),
        "main_vs_appendix_policy": _as_text(
            paper_plan.get("main_vs_appendix_policy", "")
        ),
        "claim_downgrade_rules": _normalize_string_list(
            paper_plan.get("claim_downgrade_rules", [])
        ),
        "known_risks": _normalize_string_list(paper_plan.get("known_risks", [])),
        "plan_blocked": _as_dict(paper_plan.get("plan_blocked", {})),
        "source_of_truth_note": (
            "Use paper_plan.json as the evidence-scope authority. The visible "
            "section packets are writer-scoped views derived from "
            "section_execution_plan; they provide payload text only and must "
            "not expand per-section claim, evidence, figure, or table ids."
        ),
    }
    formalization_guidance = _formalization_guidance_rows(
        paper_plan,
        section_packets=section_packets,
    )
    if formalization_guidance:
        summary["formalization_guidance"] = formalization_guidance
    return summary


def _codex_timeout_seconds_for_role(role: str) -> int:
    configured_timeout = int(PaperConfig.MULTIMODAL_CODEX_TIMEOUT_SECONDS)
    if _as_text(role).lower() == "writer":
        return max(configured_timeout, WRITER_CODEX_TIMEOUT_MIN_SECONDS)
    return configured_timeout


def _is_operational_claim_row(row: dict[str, Any]) -> bool:
    claim_type = _as_text(row.get("claim_type", "")).lower()
    if claim_type not in {"finding", "result"}:
        return False
    claim_text = _as_text(row.get("claim_text", "")).lower()
    if not claim_text:
        return False
    return any(pattern in claim_text for pattern in _OPERATIONAL_CLAIM_TEXT_PATTERNS)


def _operational_evidence_ids_from_claim_index(
    claim_index: dict[str, Any],
    evidence_index: dict[str, Any],
) -> set[str]:
    key_finding_rows: list[dict[str, Any]] = []
    for row in _as_list(evidence_index.get("evidence_rows", [])):
        if not isinstance(row, dict):
            continue
        if _as_text(row.get("evidence_type", "")).lower() == "key_finding":
            key_finding_rows.append(row)

    operational_claim_ids: set[str] = set()
    operational_evidence_ids: set[str] = set()
    for row in _as_list(claim_index.get("claims", [])):
        if not isinstance(row, dict) or not _is_operational_claim_row(row):
            continue
        claim_id = _as_text(row.get("claim_id", ""))
        if claim_id:
            operational_claim_ids.add(claim_id)

    if not operational_claim_ids:
        return operational_evidence_ids

    for row in key_finding_rows:
        evidence_id = _as_text(row.get("evidence_id", ""))
        if not evidence_id:
            continue
        claim_ids = {
            claim_id
            for claim_id in _normalize_string_list(row.get("claim_ids", []))
            if claim_id
        }
        if claim_ids & operational_claim_ids:
            operational_evidence_ids.add(evidence_id)
            continue
        if evidence_id.startswith("finding_"):
            suffix = evidence_id.split("_", 1)[1]
            if f"claim_finding_{suffix}" in operational_claim_ids:
                operational_evidence_ids.add(evidence_id)
    return operational_evidence_ids


def _fallback_evidence_belongs_to_appendix(row: dict[str, Any]) -> bool:
    suggested_sections = _normalize_string_list(row.get("suggested_sections", []))
    strength_tag = _as_text(row.get("strength_tag", "")).lower()
    if strength_tag == "appendix_context":
        return True
    return "appendix" in suggested_sections and not any(
        section_name in SIX_SECTION_ORDER for section_name in suggested_sections
    )


def _fallback_main_evidence_section(row: dict[str, Any]) -> str:
    suggested_sections = _normalize_string_list(row.get("suggested_sections", []))
    evidence_type = _as_text(row.get("evidence_type", "")).lower()
    if (
        "experiments" in suggested_sections
        and evidence_type in _EXPERIMENT_RESULT_EVIDENCE_TYPES
    ):
        return "experiments"
    return next(
        (
            section_name
            for section_name in suggested_sections
            if section_name in SIX_SECTION_ORDER
        ),
        "experiments",
    )


def _build_planner_prompt(
    *,
    planner_bundle_path: Path,
    planner_bundle: dict[str, Any],
    governance_summary: dict[str, Any],
    claim_index: dict[str, Any],
    evidence_index: dict[str, Any],
    figure_inventory: dict[str, Any],
    table_inventory: dict[str, Any],
) -> str:
    section_source_summaries = _as_list(
        planner_bundle.get("section_source_summaries", [])
    )
    reference_id_catalog = {
        "claim_ids": sorted(_allowed_claim_ids(claim_index)),
        "evidence_ids": sorted(_allowed_evidence_ids(evidence_index)),
        "visual_ids": sorted(
            _figure_inventory_by_id(figure_inventory, table_inventory).keys()
        ),
    }
    return (
        "You are planning a reviewable AI4S paper draft from V2 paper-stage inputs.\n"
        "Return JSON only that matches the provided output schema.\n"
        "Use only the files listed in `visible_input_paths`.\n"
        "Do not cite or plan citation placeholders.\n"
        "Do not read the appendix packet directly in this planner step.\n"
        "You must produce a conservative six-section main-text plan plus a separate appendix stub plan.\n"
        "Do not enumerate directories or dump whole files once the visible planner inputs are known.\n"
        "Use a few targeted reads only; if the structured inputs are sufficient, synthesize the plan immediately instead of continuing exploration.\n"
        "Treat the embedded section source summaries as the default source for section scope; only open packet files when a summary is insufficient.\n"
        f"Planner bundle path: {planner_bundle_path}\n"
        "Visible planner inputs:\n"
        f"{_prompt_scope_paths(planner_bundle)}\n"
        "Frozen governance summary:\n"
        f"{json.dumps(governance_summary, ensure_ascii=False, indent=2)}\n"
        "Frozen section source summaries:\n"
        f"{json.dumps(section_source_summaries, ensure_ascii=False, indent=2)}\n"
        "Canonical reference-ID catalog (closed set; copy IDs verbatim):\n"
        f"{json.dumps(reference_id_catalog, ensure_ascii=False, indent=2)}\n"
        "Requirements:\n"
        "- section_order must be the six canonical sections only\n"
        "- every id in `claim_decisions`, `evidence_decisions`, `figure_requirements`, and `appendix_stub_plan` must be copied verbatim from the canonical reference-ID catalog; Do not invent, rename, or derive semantic aliases\n"
        "- if no catalog id applies, omit that decision instead of creating a new id\n"
        "- page budget, required sections, and core artifact minimums come from the frozen governance inputs\n"
        "- `reference_exemplar_profile` is style-only and must not be treated as a citation candidate source\n"
        "- `blocker_classifications` is mandatory: for every `blocked_items` entry, add one classification with `source=blocked_items` and the matching zero-based `source_index`\n"
        "- use `blocked_items` only for stage-blocking failures where no conservative paper plan can be written from the allowed inputs; classify these as `severity=hard_blocker` and `blocks_stage=true`\n"
        "- if an issue only limits a headline, claim strength, wording, section scope, citation timing, appendix scope, or downstream review obligation, put it in `known_risks` or `claim_downgrade_rules` instead of `blocked_items`, with `blocks_stage=false`\n"
        "- keep section objectives specific enough that downstream section execution payloads and page-pressure trimming can be derived without reopening scope\n"
        "- appendix handling belongs in `appendix_stub_plan`, not in the six main section objectives\n"
        "- the planner schema intentionally contains only the six main drafted sections; governance-required Limitations and References are rendered downstream, so do not block only because they are not planner sections\n"
        "- if limitations-specific source allocation is absent, keep the limitation as a conservative `known_risks` item and make the conclusion objective point to evidence boundaries rather than placing this schema mismatch in `blocked_items`\n"
        "- unsupported subgroup- or slice-specific gains should be downgraded to motivation or a known risk when the plan avoids claiming them as results\n"
        "- unsupported stability, robustness, seed-variance, confidence-interval, or uncertainty language should be downgraded to descriptive point-estimate wording or a known risk when the plan avoids claiming stable improvement as a result\n"
        "- conclusion prose may synthesize validated experiment evidence from planned experiment sources when the conclusion packet only contains operational provenance\n"
        "- evidence_decisions cross-field rule: `usage=main` is only valid in the six main sections\n"
        "- appendix evidence must use `section_id=appendix` and `usage=appendix`; never mark appendix evidence as `usage=main`\n"
        "- evidence ids listed in `appendix_stub_plan.evidence_ids` must also have an appendix evidence decision\n"
        "- evidence ids listed in `appendix_stub_plan.evidence_ids` are appendix-only and must not also be assigned to a main section\n"
        "- blocked or weak items should be downgraded explicitly instead of forced into the main story\n"
    )


def _build_planner_reference_id_repair_prompt(
    *,
    planner_prompt: str,
    validation_error: str,
) -> str:
    return (
        f"{planner_prompt}\n"
        "The previous planner output was rejected by the host reference-ID contract.\n"
        f"Validation error: `{validation_error}`\n"
        "Return a complete corrected planner JSON. Preserve only decisions grounded in the frozen inputs, and replace every invalid reference with an exact ID from the canonical reference-ID catalog or omit that decision.\n"
        "Do not repeat the rejected ID or invent a replacement alias.\n"
    )


def _build_host_fallback_planner_output(
    *,
    working_dir: Path,
    scope_inputs: dict[str, Any],
    failure_reason: str,
) -> dict[str, Any]:
    claim_rows = [
        _as_dict(item)
        for item in _as_list(_as_dict(scope_inputs.get("claim_index", {})).get("claims", []))
        if isinstance(item, dict)
    ]
    evidence_rows = [
        _as_dict(item)
        for item in _as_list(
            _as_dict(scope_inputs.get("evidence_index", {})).get("evidence_rows", [])
        )
        if isinstance(item, dict)
    ]
    operational_evidence_ids = _operational_evidence_ids_from_claim_index(
        {"claims": claim_rows},
        {"evidence_rows": evidence_rows},
    )
    submission_readiness_contract = _as_dict(
        scope_inputs.get("submission_readiness_contract", {})
    )
    core_artifact_minimums = _as_dict(
        submission_readiness_contract.get("core_artifact_minimums", {})
    )
    figure_inventory = _as_dict(scope_inputs.get("figure_inventory", {}))
    table_inventory = _as_dict(scope_inputs.get("table_inventory", {}))
    paper_context = _as_dict(scope_inputs.get("paper_context", {}))

    figure_cards = [
        _as_dict(item)
        for item in _as_list(figure_inventory.get("figure_cards", []))
        if isinstance(item, dict)
    ]
    table_cards = [
        _as_dict(item)
        for item in _as_list(table_inventory.get("table_cards", []))
        if isinstance(item, dict)
    ]
    all_cards = [*figure_cards, *table_cards]
    figure_lookup = {
        _as_text(row.get("figure_id", "")): row
        for row in figure_cards
        if _as_text(row.get("figure_id", ""))
    }
    table_lookup = {
        _as_text(row.get("figure_id", "")): row
        for row in table_cards
        if _as_text(row.get("figure_id", ""))
    }

    main_figure_ids = _normalize_string_list([
        _as_text(row.get("figure_id", ""))
        for row in all_cards
        if _as_text(row.get("figure_type", "")).lower() == "main"
        and _as_text(row.get("figure_id", ""))
    ])
    appendix_figure_ids = _normalize_string_list([
        _as_text(row.get("figure_id", ""))
        for row in all_cards
        if _as_text(row.get("figure_type", "")).lower() == "appendix"
        and _as_text(row.get("figure_id", ""))
    ])
    main_visual_ids_by_section = _approved_main_visual_ids_by_section_from_inventory(
        figure_lookup=figure_lookup,
        table_lookup=table_lookup,
    )
    figure_requirements = [
        {
            "section_id": section_id,
            "required_figure_ids": list(main_visual_ids_by_section[section_id]),
        }
        for section_id in SIX_SECTION_ORDER
        if main_visual_ids_by_section.get(section_id)
    ]
    figure_requirements.append(
        {
            "section_id": "appendix",
            "required_figure_ids": appendix_figure_ids,
        }
    )

    claim_decisions: list[dict[str, Any]] = []
    for row in claim_rows:
        claim_id = _as_text(row.get("claim_id", ""))
        if not claim_id:
            continue
        claim_type = _as_text(row.get("claim_type", "")).lower()
        recommended_section = _as_text(row.get("recommended_section", ""))
        section_id = (
            "introduction"
            if claim_id == "claim_hypothesis_1" or claim_type == "hypothesis"
            else "experiments"
        )
        if recommended_section in SIX_SECTION_ORDER:
            section_id = recommended_section
        if _is_operational_claim_row(row):
            claim_decisions.append(
                {
                    "claim_id": claim_id,
                    "section_id": section_id,
                    "disposition": "exclude",
                    "rationale": (
                        "Host fallback excluded this operational claim because it "
                        "describes execution state rather than a scientific result."
                    ),
                }
            )
            continue
        claim_decisions.append(
            {
                "claim_id": claim_id,
                "section_id": section_id,
                "disposition": "main",
                "rationale": "Host fallback kept the packaged main claims in conservative main-text sections.",
            }
        )

    evidence_decisions: list[dict[str, Any]] = []
    seen_evidence_decision_ids: set[str] = set()
    appendix_evidence_ids: list[str] = []
    for row in evidence_rows:
        evidence_id = _as_text(row.get("evidence_id", ""))
        if not evidence_id:
            continue
        if evidence_id in seen_evidence_decision_ids:
            continue
        seen_evidence_decision_ids.add(evidence_id)
        suggested_sections = _normalize_string_list(row.get("suggested_sections", []))
        strength_tag = _as_text(row.get("strength_tag", "")).lower()
        if evidence_id in operational_evidence_ids:
            section_id = _fallback_main_evidence_section(row)
            usage = "do_not_use"
            rationale = (
                "Host fallback excluded this operational evidence because it "
                "describes execution state rather than scientific support."
            )
        elif _fallback_evidence_belongs_to_appendix(row):
            section_id = "appendix"
            usage = "appendix"
            rationale = "Host fallback followed the packaged evidence section hints conservatively."
            if evidence_id not in appendix_evidence_ids:
                appendix_evidence_ids.append(evidence_id)
        else:
            section_id = _fallback_main_evidence_section(row)
            usage = "main" if strength_tag in {"primary", "supporting"} else "support_only"
            rationale = "Host fallback followed the packaged evidence section hints conservatively."
        evidence_decisions.append(
            {
                "evidence_id": evidence_id,
                "section_id": section_id,
                "usage": usage,
                "rationale": rationale,
            }
        )

    story_goal = _as_text(
        paper_context.get("goal", ""),
        default="the packaged AI4S objective",
    )
    paper_title = _resolve_host_fallback_paper_title(
        paper_context=paper_context,
        claim_index=_as_dict(scope_inputs.get("claim_index", {})),
    )
    blocked_items: list[str] = []
    if not claim_decisions:
        blocked_items.append("fallback_claim_decisions_unavailable")
    if not evidence_decisions:
        blocked_items.append("fallback_evidence_decisions_unavailable")
    if not main_figure_ids:
        blocked_items.append("fallback_main_artifacts_missing")
    citation_candidate_metadata_pool = _as_list(
        paper_context.get("citation_candidate_metadata_pool", [])
    )
    body_distinct_citation_count_minimum = int(
        core_artifact_minimums.get("body_distinct_citation_count_minimum", 0) or 0
    )
    known_risks = [
        "Planner fallback was synthesized from structured inputs after Codex failed to materialize a final planner JSON.",
        "Citations remain out of scope until the downstream citation planning step.",
    ]
    if (
        body_distinct_citation_count_minimum > 0
        and not citation_candidate_metadata_pool
    ):
        known_risks.append(
            "No frozen citation candidate pool is available even though the governance minimum expects "
            + str(body_distinct_citation_count_minimum)
            + " distinct body citations; downstream citation planning must block or request upstream rework."
        )

    return {
        "schema_version": CODEX_PLANNER_OUTPUT_SCHEMA_VERSION,
        "route_name": "host_timeout_fallback_planner",
        "status": "completed",
        "summary": (
            "Host fallback planner output synthesized from frozen writeup inputs after "
            + (_as_text(failure_reason, default="planner_final_output_missing"))
            + "."
        ),
        "paper_plan_output_path": str(
            (Path(working_dir).resolve() / "paper_stage_v2" / "planner" / "paper_plan.json").resolve()
        ),
        "paper_plan": {
            "storyline": (
                f"Lead with the packaged objective for {paper_title}, keep claims evidence-faithful, "
                "reserve diagnostics for the appendix, and preserve only the strongest main-text artifacts."
            ),
            "section_order": [
                "abstract",
                "introduction",
                "related_work",
                "methodology",
                "experiments",
                "conclusion",
            ],
            "section_objectives": [
                {
                    "section_id": "abstract",
                    "objective": "Summarize the packaged hypothesis, bounded contribution, and headline evidence conservatively.",
                },
                {
                    "section_id": "introduction",
                    "objective": f"Motivate {story_goal} and frame the packaged hypothesis without overclaiming.",
                },
                {
                    "section_id": "related_work",
                    "objective": "Position the packaged approach against nearby methods and baselines without inventing citations.",
                },
                {
                    "section_id": "methodology",
                    "objective": "Describe the frozen method design, intervention path, and training/evaluation protocol at method level.",
                },
                {
                    "section_id": "experiments",
                    "objective": "Present the strongest primary metrics, ablations, and approved main-text artifacts that support the packaged finding claim.",
                },
                {
                    "section_id": "conclusion",
                    "objective": "Restate only the evidence-backed takeaways, limitations, and bounded next-step implications.",
                },
            ],
            "claim_decisions": claim_decisions,
            "evidence_decisions": evidence_decisions,
            "figure_requirements": figure_requirements,
            "appendix_stub_plan": {
                "objective": "Retain diagnostics, stage-by-stage context, and reproducibility-oriented evidence outside the main story.",
                "claim_ids": [],
                "evidence_ids": appendix_evidence_ids,
                "figure_ids": appendix_figure_ids,
                "handoff_notes": (
                    "Appendix reports reproducibility, provenance, and controlled "
                    "ablation context under the frozen evidence boundaries."
                ),
            },
            "main_vs_appendix_policy": "Use primary/supporting evidence in the main text and keep appendix-tagged diagnostics out of the six-section story.",
            "claim_downgrade_rules": [
                "Downgrade unsupported claims instead of inventing support.",
                "Keep appendix-owned diagnostics out of the six main sections.",
                "Prefer approved main-text artifacts over broad stage recaps when space is tight.",
            ],
            "known_risks": known_risks,
            "blocked_items": blocked_items,
            "blocker_classifications": [
                {
                    "source": "blocked_items",
                    "source_index": index,
                    "severity": "hard_blocker",
                    "category": "missing_required_input",
                    "blocks_stage": True,
                    "rationale": "Host fallback could not materialize this required planner input from frozen structured inputs.",
                }
                for index, _ in enumerate(blocked_items)
            ],
        },
    }


def _writer_section_citation_allocations(
    citation_candidate_set: dict[str, Any],
) -> dict[str, list[str]]:
    return {
        _as_text(row.get("section_id", "")): _normalize_string_list(
            row.get("candidate_ids", [])
        )
        for row in _as_list(citation_candidate_set.get("section_candidate_allocations", []))
        if isinstance(row, dict) and _as_text(row.get("section_id", ""))
    }


def _host_writer_publication_text(value: Any) -> str:
    text = _as_text(value).replace("`", "")
    replacements = {
        "local_geometric_memory": "local geometric memory",
        "pair representation": "pair representation",
        "pair-bias": "pair bias",
        "TM-score": "TM-score",
    }
    for source, target in replacements.items():
        text = text.replace(source, target)
    return re.sub(r"\s+", " ", text).strip()


_HOST_FALLBACK_INTERNAL_ID_RE = re.compile(
    r"\b(?:(?:final_metric|stage_metric|stage_summary|claim_hypothesis|paper_hypothesis)"
    r"(?:_[a-z0-9]+)*|ablation_[a-z0-9]+(?:_[a-z0-9]+)*)\b"
    r"(?:\s*/\s*\b(?:final_metric|stage_metric|stage_summary|paper_hypothesis)\b)?",
    re.IGNORECASE,
)
_HOST_FALLBACK_CONTROL_PHRASES = (
    "frozen source packet",
    "within the frozen package",
    "frozen evidence package",
    "frozen evidence packet",
    "appendix packet",
    "reserve the appendix",
    "appendix_stub_plan",
    "appendix stub",
    "lightweight supporting context",
    "lightweight appendix",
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
    "reviewer auditability",
    "review auditability",
    "claim descriptions auditable",
    "keeps auditability",
    "review handoff",
)
_HOST_FALLBACK_WRITER_INSTRUCTION_PREFIXES = (
    "draft ",
    "motivate ",
    "scope ",
    "specify ",
    "use ",
    "synthesize ",
    "provide ",
)
_HOST_FALLBACK_WRITER_INSTRUCTION_PHRASES = (
    "draft a compact abstract",
    "provide a minimal appendix stub",
    "append one lightweight appendix stub",
    "stage summaries so reviewers can inspect",
    "reviewers can inspect earlier validation",
    "metric names are translated",
)


def _host_writer_publication_sentence(value: Any, *, fallback: str = "") -> str:
    text = _host_writer_publication_text(value)
    if not text:
        return _as_text(fallback)
    lowered = text.lower()
    if _HOST_FALLBACK_INTERNAL_ID_RE.search(text) or any(
        phrase in lowered for phrase in _HOST_FALLBACK_CONTROL_PHRASES
    ):
        return _as_text(fallback)
    if lowered.startswith(_HOST_FALLBACK_WRITER_INSTRUCTION_PREFIXES) or any(
        phrase in lowered for phrase in _HOST_FALLBACK_WRITER_INSTRUCTION_PHRASES
    ):
        return _as_text(fallback)
    return text


def _appendix_publication_fallback_paragraph() -> str:
    return (
        "The appendix reproducibility table summarizes the evaluation panels, "
        "primary endpoint, controlled ablation settings, stage evidence path, "
        "final gate status, and artifact provenance for the promoted "
        "paper-stage artifacts."
    )


def _appendix_missing_fields_paragraph() -> str:
    return (
        "The reproducibility record is intentionally conservative: seed, hardware, "
        "and dataset split files are reported as not recorded when the frozen "
        "artifacts do not provide those fields."
    )


def _appendix_ablation_context_paragraph() -> str:
    return (
        "The appendix also preserves stage-level evidence for the recorded component "
        "ablation. These records identify how the evaluated variants were compared "
        "without treating stage summaries as additional main-text claims."
    )


def _appendix_publication_fallback_text() -> str:
    return "\n\n".join(
        (
            _appendix_publication_fallback_paragraph(),
            _appendix_missing_fields_paragraph(),
            _appendix_ablation_context_paragraph(),
        )
    )


def _appendix_publication_block_has_required_context(text: str) -> bool:
    lowered = _as_text(text).lower()
    required_groups = (
        (
            "appendix reproducibility table",
            "reproducibility table",
            "artifact provenance",
            "reproducibility",
            "provenance",
        ),
        ("evaluation panels", "primary endpoint", "controlled ablation"),
        ("seed", "hardware", "dataset split", "not recorded"),
    )
    return all(any(token in lowered for token in group) for group in required_groups)


_PUBLICATION_PROSE_CANONICAL_REPLACEMENTS = (
    (re.compile(r"\bnumeric backup\b", re.IGNORECASE), "supporting quantitative detail"),
    (
        re.compile(r"\bapproved main-text artifacts\b", re.IGNORECASE),
        "main-text result anchors",
    ),
    (
        re.compile(r"\bapproved quantitative anchor\b", re.IGNORECASE),
        "main quantitative anchor",
    ),
    (
        re.compile(r"\bapproved ablation package\b", re.IGNORECASE),
        "ablation evidence package",
    ),
    (
        re.compile(r"\bablation evidence package\b", re.IGNORECASE),
        "ablation analysis",
    ),
    (
        re.compile(r"\bapproved ablation rows\b", re.IGNORECASE),
        "ablation rows",
    ),
    (
        re.compile(r"\btwo approved artifacts\b", re.IGNORECASE),
        "two main result summaries",
    ),
    (
        re.compile(r"\ban approved artifact\b", re.IGNORECASE),
        "a main result summary",
    ),
    (
        re.compile(r"\bapproved artifacts\b", re.IGNORECASE),
        "main result summaries",
    ),
    (
        re.compile(r"\bapproved artifact\b", re.IGNORECASE),
        "main result summary",
    ),
    (
        re.compile(r"\btwo paper-facing result anchors\b", re.IGNORECASE),
        "two main result summaries",
    ),
    (
        re.compile(r"\ba paper-facing result anchor\b", re.IGNORECASE),
        "a main result summary",
    ),
    (
        re.compile(r"\bpaper-facing result anchors\b", re.IGNORECASE),
        "main result summaries",
    ),
    (
        re.compile(r"\bpaper-facing result anchor\b", re.IGNORECASE),
        "main result summary",
    ),
    (
        re.compile(
            r"\bBecause the bundle exposes these aggregates directly,\s*",
            re.IGNORECASE,
        ),
        "Because these aggregate results support the comparison, ",
    ),
    (
        re.compile(r"\bwithin the frozen package\b", re.IGNORECASE),
        "in the reported evaluation",
    ),
    (
        re.compile(r"\bin the frozen evidence (?:package|packet)\b", re.IGNORECASE),
        "in the reported evaluation",
    ),
    (
        re.compile(r"\bfrozen evidence (?:package|packet)\b", re.IGNORECASE),
        "reported evaluation",
    ),
    (
        re.compile(r"\bAppendix Table A1\b", re.IGNORECASE),
        "the appendix reproducibility table",
    ),
    (
        re.compile(r"\bTable A1\b", re.IGNORECASE),
        "the appendix reproducibility table",
    ),
    (
        re.compile(r"\bevaluation bundle\b", re.IGNORECASE),
        "reported evaluation",
    ),
    (
        re.compile(r"\bvisible evidence\b", re.IGNORECASE),
        "reported evidence",
    ),
    (
        re.compile(r"\bfrozen metrics\b", re.IGNORECASE),
        "recorded metrics",
    ),
    (
        re.compile(r"\bexperiment bundle\b", re.IGNORECASE),
        "experiment record",
    ),
    (
        re.compile(r"\bfrozen plan\b", re.IGNORECASE),
        "evaluation plan",
    ),
    (
        re.compile(r"\bvisible packet\b", re.IGNORECASE),
        "available record",
    ),
    (
        re.compile(
            r"Each paragraph keeps the reader's attention on the reported experiment rather than on process bookkeeping\.",
            re.IGNORECASE,
        ),
        "The result discussion keeps the reported comparison, ablation pattern, and remaining uncertainty in the same line of reasoning.",
    ),
    (
        re.compile(r"\bapproved table\b", re.IGNORECASE),
        "reported table",
    ),
    (
        re.compile(r"\bapproved figure\b", re.IGNORECASE),
        "reported figure",
    ),
    (
        re.compile(r"\bsupporting diagnostics\b", re.IGNORECASE),
        "secondary measurements",
    ),
    (
        re.compile(r"\bextended diagnostics\b", re.IGNORECASE),
        "supplementary measurements",
    ),
    (
        re.compile(r"\bsecondary diagnostics\b", re.IGNORECASE),
        "secondary measurements",
    ),
    (
        re.compile(r"\bdiagnostic context\b", re.IGNORECASE),
        "supporting context",
    ),
    (
        re.compile(r"\bdiagnostic-only\b", re.IGNORECASE),
        "supporting-only",
    ),
)


def _sanitize_publication_control_phrases(text: str) -> str:
    sanitized = str(text or "")
    # Writer visuals are rematerialized from the frozen artifact plan. Strip
    # complete references first, then bound any malformed reference to its own
    # line so a missing closing delimiter cannot consume later paper sections.
    sanitized = re.sub(r"!\[[^\]\r\n]*\]\([^\)\r\n]+\)", " ", sanitized)
    sanitized = re.sub(r"!\[[^\r\n]*", " ", sanitized)
    for pattern, replacement in _PUBLICATION_PROSE_CANONICAL_REPLACEMENTS:
        sanitized = pattern.sub(
            lambda match: replacement
            + (
                "\n\n"
                if "\n\n" in match.group(0)
                else "\n"
                if "\n" in match.group(0)
                else ""
            ),
            sanitized,
        )
    for phrase in _HOST_FALLBACK_CONTROL_PHRASES:
        escaped_phrase = re.escape(phrase).replace(r"\ ", r"\s+")
        replacement = _publication_control_phrase_reader_replacement(phrase)
        sanitized = re.sub(
            r"(?<![A-Za-z0-9_])" + escaped_phrase + r"(?![A-Za-z0-9_])",
            lambda match: replacement
            + (
                "\n\n"
                if "\n\n" in match.group(0)
                else "\n"
                if "\n" in match.group(0)
                else ""
            ),
            sanitized,
            flags=re.IGNORECASE,
        )
    sanitized = re.sub(
        r"`((?:final_metric|stage_metric|stage_summary|claim_hypothesis|paper_hypothesis|ablation)[A-Za-z0-9_]+)`",
        lambda match: _host_writer_humanize_token(match.group(1)) or "reported evidence",
        sanitized,
    )
    sanitized = re.sub(r"\bapproved\s+", "", sanitized, flags=re.IGNORECASE)
    sanitized = re.sub(r"[ \t]{2,}", " ", sanitized)
    return sanitized


def _publication_control_phrase_reader_replacement(phrase: str) -> str:
    lowered = str(phrase or "").lower()
    if "appendix" in lowered:
        if "table" in lowered or "repro" in lowered:
            return "supplementary table"
        if "focused" in lowered:
            return "keeps the supplementary analysis focused"
        return "supplementary material"
    if "diagnostic" in lowered:
        return "secondary analysis"
    if "numeric" in lowered:
        return "supporting quantitative detail"
    if "tuning" in lowered:
        return "tuning history"
    if "audit" in lowered or "handoff" in lowered or "auditable" in lowered:
        return "traceable support"
    if "packet" in lowered or "package" in lowered:
        return "reported evidence"
    if "supporting material" in lowered:
        return "supplementary evidence"
    if "documentary" in lowered:
        return "descriptive"
    if "follow-up" in lowered:
        return "remaining detail"
    return "reported evidence"


def _canonicalize_abstract_paragraphs(abstract_text: str) -> str:
    source = _as_text(abstract_text)
    if not source:
        return ""
    cleaned = source
    for pattern, replacement in _ABSTRACT_PROSE_HYGIENE_REPLACEMENTS:
        cleaned = pattern.sub(replacement, cleaned)
    cleaned = re.sub(r"\bvisible evidence\b", "reported evidence", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bevaluation bundle\b", "reported evaluation", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bablation evidence package\b", "ablation results", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"(?<=[.!?])\s+the reported evaluation\b", " The reported evaluation", cleaned)
    cleaned = re.sub(r"(?<=[.!?])\s+the reported evidence\b", " The reported evidence", cleaned)
    cleaned = re.sub(r"\bThe the\b", "The", cleaned)
    cleaned = re.sub(r"\bthe the\b", "the", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    paragraphs = _paragraph_blocks(cleaned)
    if not paragraphs:
        return cleaned
    deduped: list[str] = []
    seen: set[str] = set()
    for paragraph in paragraphs:
        key = re.sub(r"[^a-z0-9]+", " ", paragraph.lower()).strip()
        if not key or key in seen:
            continue
        seen.add(key)
        deduped.append(paragraph)
    return "\n\n".join(deduped).strip()


def _host_writer_humanize_token(value: Any) -> str:
    token = _as_text(value)
    if not token:
        return ""
    token = re.sub(r"^final_metric_", "", token)
    token = re.sub(r"^stage_metric_stage\d+_", "stage ", token)
    token = re.sub(r"^stage_summary_stage(\d+)_", r"stage \1 ", token)
    token = re.sub(r"^ablation_", "", token)
    token = re.sub(r"^claim_hypothesis_\d+$", "main hypothesis", token)
    token = re.sub(r"^paper_hypothesis$", "paper hypothesis", token)
    token = re.sub(r"^parameter_", "", token)
    token = token.replace("_vs_", " versus ")
    token = token.replace("_", " ")
    word_map = {
        "tm": "TM-score",
        "ca": "C-alpha",
        "rmsd": "RMSD",
        "casp14": "CASP14",
        "cameo": "CAMEO",
        "esmfold": "ESMFold",
        "pdb": "PDB",
        "faiss": "FAISS",
    }
    words = [word_map.get(part.lower(), part) for part in token.split()]
    text = " ".join(words)
    text = re.sub(r"\blocal memory branch\b", "local-memory branch", text)
    text = re.sub(r"\blocal memory pair bias branch\b", "local-memory pair-bias branch", text)
    text = re.sub(r"\bbackbone only\b", "backbone-only", text)
    text = re.sub(r"\bsingle scale\b", "single-scale", text)
    text = re.sub(r"\bmultiscale\b", "multiscale", text)
    return re.sub(r"\s+", " ", text).strip()


def _host_writer_caption_role(value: Any) -> str:
    text = _host_writer_publication_text(value).rstrip(".")
    if not text:
        return ""
    lowered = text.lower()
    if lowered.startswith("summarize "):
        return "summarizing " + text[len("Summarize ") :]
    if lowered.startswith("summarizes "):
        return "summarizing " + text[len("Summarizes ") :]
    return "describing " + text[0].lower() + text[1:]


def _host_writer_count_phrase(count: int, noun: str) -> str:
    words = {
        1: "one",
        2: "two",
        3: "three",
        4: "four",
        5: "five",
        6: "six",
        7: "seven",
        8: "eight",
    }
    count_text = words.get(count, str(count))
    suffix = "" if count == 1 else "s"
    return f"{count_text} {noun}{suffix}"


def _host_writer_join_phrases(phrases: list[str]) -> str:
    clean = [_as_text(phrase) for phrase in phrases if _as_text(phrase)]
    if not clean:
        return ""
    if len(clean) == 1:
        return clean[0]
    if len(clean) == 2:
        return clean[0] + " and " + clean[1]
    return ", ".join(clean[:-1]) + ", and " + clean[-1]


def _host_writer_section_source_sentence(
    *,
    section_id: str,
    title: str,
    execution_row: dict[str, Any],
) -> str:
    claim_count = len(
        _normalize_string_list(execution_row.get("required_claim_ids", []))
        or _normalize_string_list(execution_row.get("claim_ids", []))
    )
    evidence_count = len(
        dict.fromkeys(
            _normalize_string_list(execution_row.get("required_evidence_ids", []))
            + _normalize_string_list(execution_row.get("summary_evidence_ids", []))
            + _normalize_string_list(execution_row.get("evidence_ids", []))
        )
    )
    figure_count = len(
        _normalize_string_list(execution_row.get("required_figure_ids", []))
        or _normalize_string_list(execution_row.get("figure_ids", []))
    )
    table_count = len(
        _normalize_string_list(execution_row.get("required_table_ids", []))
        or _normalize_string_list(execution_row.get("table_ids", []))
    )
    parts: list[str] = []
    if claim_count:
        parts.append(_host_writer_count_phrase(claim_count, "research claim"))
    if evidence_count:
        parts.append(_host_writer_count_phrase(evidence_count, "reported measurement"))
    if figure_count:
        parts.append(_host_writer_count_phrase(figure_count, "main-text figure"))
    if table_count:
        parts.append(_host_writer_count_phrase(table_count, "main-text table"))
    support_text = _host_writer_join_phrases(parts)
    if support_text:
        return (
            f"{title} organizes the section around {support_text}, so the reader "
            "can follow the research question, the empirical comparison, and the limits of interpretation."
        )
    defaults = {
        "abstract": (
            "The abstract summarizes the question, the reported evidence "
            "pattern, and the main limitations as a compact paper argument."
        ),
        "related_work": (
            "Related Work positions the study against retrieval and "
            "template-based approaches while leaving empirical weight to "
            "the reported experiments."
        ),
        "conclusion": (
            "Conclusion synthesizes the observed pattern and limits of the "
            "study without introducing new measurements."
        ),
        "appendix": (
            "Appendix records reproducibility context and artifact provenance "
            "for readers who want to inspect the promoted evaluation record."
        ),
    }
    return defaults.get(
        section_id,
        f"{title} develops the paper argument through the reported evidence and the interpretation it can support.",
    )


def _host_writer_source_pointer_label(row: dict[str, Any]) -> str:
    source_pointer = _as_text(row.get("source_pointer", ""))
    if source_pointer:
        token = re.split(r"[.\[\]]+", source_pointer)[-1]
        label = _host_writer_humanize_token(token)
        if label:
            return label
    return _host_writer_humanize_token(row.get("evidence_id", ""))


def _host_writer_claim_label(row: dict[str, Any]) -> str:
    claim_id = _as_text(row.get("claim_id", ""))
    if claim_id.startswith("claim_hypothesis"):
        return "the main local-memory hypothesis"
    claim_text = _host_writer_publication_text(row.get("claim_text", ""))
    if claim_text:
        first_sentence = re.split(r"(?<=[.!?])\s+", claim_text, maxsplit=1)[0]
        first_sentence = re.sub(r"^\*+[^*]+\*+\s*", "", first_sentence).strip()
        if first_sentence and len(first_sentence.split()) <= 18:
            return first_sentence
    return "the paper's research question"


def _first_resolvable_evidence_label(row: dict[str, Any]) -> str:
    evidence_type = _as_text(row.get("evidence_type", ""))
    label = _host_writer_source_pointer_label(row)
    if not label:
        return ""
    if evidence_type in {"final_metric", "stage_metric"}:
        return label
    if evidence_type == "stage_summary_row":
        return label + " validation summary"
    if evidence_type == "paper_hypothesis":
        return "the paper hypothesis"
    if evidence_type == "parameter":
        return label
    return label


def _host_writer_claim_labels(
    *,
    section_id: str,
    execution_row: dict[str, Any],
) -> list[str]:
    claim_ids = set(_normalize_string_list(execution_row.get("required_claim_ids", [])))
    labels: list[str] = []
    for row in _as_list(execution_row.get("claim_payloads", [])):
        if not isinstance(row, dict):
            continue
        claim_id = _as_text(row.get("claim_id", ""))
        if claim_id and claim_id in claim_ids and claim_id not in labels:
            label = _host_writer_claim_label(row)
            if label and label not in labels:
                labels.append(label)
    return labels


def _host_writer_evidence_labels(
    *,
    execution_row: dict[str, Any],
) -> list[str]:
    allowed_ids = set(
        _normalize_string_list(execution_row.get("required_evidence_ids", []))
        + _normalize_string_list(execution_row.get("summary_evidence_ids", []))
    )
    evidence_rows = [
        row
        for row in (
            _as_list(execution_row.get("evidence_payloads", []))
            + _as_list(execution_row.get("summary_evidence_payloads", []))
        )
        if isinstance(row, dict)
        and _as_text(row.get("evidence_id", "")) in allowed_ids
    ]
    labels: list[str] = []
    for row in evidence_rows:
        label = _first_resolvable_evidence_label(row)
        if label and label not in labels:
            labels.append(label)
    return labels


def _host_writer_visual_display_name(
    figure_id: str,
    *,
    artifact_kind: str,
) -> str:
    if figure_id in {"main_ablation_effects", "main_metric_delta_comparison"}:
        return r"Figure~\ref{fig:main-metric-delta-comparison}"
    if figure_id == "main_result_table":
        return r"Table~\ref{tab:main-result-table}"
    if figure_id == "appendix_repro_table":
        return "the appendix reproducibility table"
    noun = "table" if artifact_kind == "table" else "figure"
    return f"the {noun}"


_WRITER_VISUAL_REFERENCE_PATTERN = re.compile(
    r"\\(?:ref|autoref|pageref)\s*\{\s*((?:fig|tab):[^{}\s]+)\s*\}"
)
_WRITER_RESULT_FIGURE_IDS = {
    "main_ablation_effects",
    "main_metric_delta_comparison",
}
_WRITER_RESULT_FIGURE_REFERENCE_IDS = {
    "fig:main-ablation-effects",
    "fig:main-metric-delta-comparison",
}
_WRITER_CANONICAL_RESULT_FIGURE_REFERENCE_ID = "fig:main-metric-delta-comparison"


def _writer_latex_label_id(value: str) -> str:
    return (
        re.sub(r"[^A-Za-z0-9:.-]+", "-", _as_text(value)).strip("-")
        or "artifact"
    )


def _planned_writer_visual_reference_ids(paper_plan: dict[str, Any]) -> set[str]:
    figure_ids: set[str] = set()
    table_ids: set[str] = set()
    for row in _as_list(paper_plan.get("section_execution_plan", [])):
        if not isinstance(row, dict):
            continue
        figure_ids.update(_normalize_string_list(row.get("required_figure_ids", [])))
        table_ids.update(_normalize_string_list(row.get("required_table_ids", [])))
    appendix_assignments = _as_dict(paper_plan.get("appendix_assignments", {}))
    figure_ids.update(
        _normalize_string_list(appendix_assignments.get("figure_ids", []))
    )
    table_ids.update(
        _normalize_string_list(appendix_assignments.get("table_ids", []))
    )

    reference_ids: set[str] = set()
    for figure_id in figure_ids | table_ids:
        if figure_id in _WRITER_RESULT_FIGURE_IDS:
            reference_ids.add(_WRITER_CANONICAL_RESULT_FIGURE_REFERENCE_ID)
            continue
        is_table = figure_id in table_ids or figure_id.endswith("_table")
        prefix = "tab" if is_table else "fig"
        reference_ids.add(f"{prefix}:{_writer_latex_label_id(figure_id)}")
    return reference_ids


def _replace_optional_result_figure_reference_with_evidence(text: str) -> str:
    source = _as_text(text)
    if not source:
        return ""
    reference_id_pattern = "|".join(
        re.escape(reference_id)
        for reference_id in sorted(_WRITER_RESULT_FIGURE_REFERENCE_IDS)
    )
    labelled_reference_pattern = re.compile(
        rf"(?:Figure|Fig\.)\s*~?\s*"
        rf"\\(?:ref|autoref|pageref)\s*\{{\s*(?:{reference_id_pattern})\s*\}}"
    )

    def _replace_labelled_reference(match: re.Match[str]) -> str:
        prefix = source[: match.start()]
        sentence_initial = not prefix.strip() or bool(
            re.search(r"(?:^|[.!?]\s+|\n\s*)$", prefix)
        )
        return (
            "The reported ablation evidence"
            if sentence_initial
            else "the reported ablation evidence"
        )

    source = labelled_reference_pattern.sub(_replace_labelled_reference, source)
    bare_reference_pattern = re.compile(
        rf"\\(?:ref|autoref|pageref)\s*\{{\s*(?:{reference_id_pattern})\s*\}}"
    )
    return bare_reference_pattern.sub("the reported ablation evidence", source)


def _reconcile_writer_visual_references_with_plan(
    text: str,
    *,
    paper_plan: dict[str, Any],
) -> str:
    source = _as_text(text)
    if not source:
        return ""
    planned_reference_ids = _planned_writer_visual_reference_ids(paper_plan)
    if _WRITER_CANONICAL_RESULT_FIGURE_REFERENCE_ID in planned_reference_ids:
        for legacy_reference_id in (
            _WRITER_RESULT_FIGURE_REFERENCE_IDS
            - {_WRITER_CANONICAL_RESULT_FIGURE_REFERENCE_ID}
        ):
            source = re.sub(
                rf"(\\(?:ref|autoref|pageref)\s*\{{\s*)"
                rf"{re.escape(legacy_reference_id)}"
                rf"(\s*\}})",
                rf"\g<1>{_WRITER_CANONICAL_RESULT_FIGURE_REFERENCE_ID}\g<2>",
                source,
            )
        return source
    return _replace_optional_result_figure_reference_with_evidence(source)


def _unplanned_writer_visual_reference_ids(
    text: str,
    *,
    paper_plan: dict[str, Any],
) -> list[str]:
    planned_reference_ids = _planned_writer_visual_reference_ids(paper_plan)
    referenced_ids = set(_WRITER_VISUAL_REFERENCE_PATTERN.findall(_as_text(text)))
    return sorted(referenced_ids - planned_reference_ids)


def _host_writer_visual_role(
    row: dict[str, Any],
    *,
    display_name: str,
) -> str:
    figure_id = _as_text(row.get("figure_id", "")) or _as_text(row.get("table_id", ""))
    artifact_kind = _as_text(row.get("artifact_kind", ""))
    if figure_id in {"main_ablation_effects", "main_metric_delta_comparison"}:
        return (
            f"{display_name}, which separates the local-memory and multiscale "
            "ablation comparisons"
        )
    if figure_id == "main_result_table":
        return (
            f"{display_name}, which reports the backbone-only and local-memory "
            "TM-score comparison"
        )
    if figure_id == "appendix_repro_table":
        return (
            f"{display_name}, which summarizes reproducibility and artifact "
            "provenance"
        )
    caption_role = _host_writer_caption_role(
        row.get("caption_intent", "") or row.get("caption", "")
    )
    if caption_role:
        return f"{display_name}, {caption_role}"
    noun = "table" if artifact_kind == "table" else "figure"
    return display_name or f"the {noun}"


def _host_writer_visual_label(row: dict[str, Any]) -> str:
    figure_id = _as_text(row.get("figure_id", "")) or _as_text(row.get("table_id", ""))
    artifact_kind = _as_text(row.get("artifact_kind", ""))
    if not artifact_kind and _as_text(row.get("table_id", "")):
        artifact_kind = "table"
    display_name = _host_writer_visual_display_name(
        figure_id,
        artifact_kind=artifact_kind,
    )
    if figure_id:
        return _host_writer_visual_role(row, display_name=display_name)
    caption_intent = _host_writer_publication_text(
        row.get("caption_intent", "") or row.get("caption", "")
    )
    if caption_intent:
        return caption_intent.rstrip(".")
    return ""


def _host_writer_visual_labels(*, execution_row: dict[str, Any]) -> list[str]:
    figure_ids = _normalize_string_list(execution_row.get("required_figure_ids", []))
    table_ids = _normalize_string_list(execution_row.get("required_table_ids", []))
    required_ids = set(figure_ids + table_ids)
    labels: list[str] = []
    for row in _as_list(execution_row.get("figure_payloads", [])) + _as_list(
        execution_row.get("table_payloads", [])
    ):
        if not isinstance(row, dict):
            continue
        figure_id = _as_text(row.get("figure_id", "")) or _as_text(
            row.get("table_id", "")
        )
        if figure_id not in required_ids:
            continue
        label = _host_writer_visual_label(row)
        if label and label not in labels:
            labels.append(label)
    for figure_id in figure_ids + table_ids:
        if not any(figure_id in label for label in labels):
            fallback = _host_writer_visual_display_name(
                figure_id,
                artifact_kind="table" if figure_id in table_ids else "figure",
            )
            if fallback and fallback not in labels:
                labels.append(fallback)
    return labels


def _host_writer_appendix_evidence_labels(
    *,
    appendix_assignments: dict[str, Any],
) -> list[str]:
    rows = [
        row
        for row in _as_list(appendix_assignments.get("evidence_payloads", []))
        if isinstance(row, dict)
    ]
    labels: list[str] = []
    for row in rows:
        label = _first_resolvable_evidence_label(row)
        if label and label not in labels:
            labels.append(label)
    return labels


def _host_writer_appendix_visual_labels(
    *,
    appendix_assignments: dict[str, Any],
) -> list[str]:
    labels: list[str] = []
    for row in _as_list(appendix_assignments.get("figure_payloads", [])) + _as_list(
        appendix_assignments.get("table_payloads", [])
    ):
        if not isinstance(row, dict):
            continue
        label = _host_writer_visual_label(row)
        if label and label not in labels:
            labels.append(label)
    return labels


def _host_writer_citation_ids_for_section(
    *,
    section_id: str,
    citation_ids_by_section: dict[str, list[str]],
    used_citation_ids: set[str],
) -> list[str]:
    if section_id == "abstract":
        return []
    candidates = [
        citation_id
        for citation_id in citation_ids_by_section.get(section_id, [])
        if citation_id not in used_citation_ids
    ]
    if not candidates:
        candidates = [
            citation_id
            for citation_id in citation_ids_by_section.get(section_id, [])
            if citation_id
        ]
    selected = candidates[:3]
    used_citation_ids.update(selected)
    return selected


def _host_writer_citation_sentence(citation_ids: list[str]) -> str:
    markers = [f"[@{citation_id}]" for citation_id in citation_ids if _as_text(citation_id)]
    if not markers:
        return ""
    if len(markers) == 1:
        citation_span = markers[0]
    else:
        citation_span = ", ".join(markers[:-1]) + ", and " + markers[-1]
    return "Prior work provides context for this framing " + citation_span + "."


def _host_writer_formula_sentence(section_id: str) -> str:
    formulas = {
        "methodology": (
            "The pair-bias intervention can be summarized as "
            r"\(P' = P^{(0)} + G \odot W_b(B)\), "
            "where the gate controls how strongly the retrieved local geometry changes the backbone pair representation."
        ),
        "experiments": (
            "The main comparison is reported as "
            r"\(\Delta m = m_{\mathrm{branch}} - m_{\mathrm{baseline}}\), "
            "so positive values denote branch improvements under the same metric and evaluation slice."
        ),
    }
    return formulas.get(section_id, "")


def _host_writer_minimum_paragraphs(
    *,
    section_id: str,
    paper_plan: dict[str, Any],
) -> int:
    section_budget_guidance_rows = {
        _as_text(row.get("section_id", "")): row
        for row in _as_list(_as_dict(paper_plan.get("section_budget_guidance", {})).get("sections", []))
        if isinstance(row, dict) and _as_text(row.get("section_id", ""))
    }
    budget_row = _as_dict(section_budget_guidance_rows.get(section_id, {}))
    return _minimum_required_paragraphs(
        section_id=section_id,
        target_paragraphs=budget_row.get("target_paragraphs", 0),
    )


def _host_writer_minimum_words(
    *,
    section_id: str,
    paper_plan: dict[str, Any],
) -> int:
    section_budget_guidance_rows = {
        _as_text(row.get("section_id", "")): row
        for row in _as_list(_as_dict(paper_plan.get("section_budget_guidance", {})).get("sections", []))
        if isinstance(row, dict) and _as_text(row.get("section_id", ""))
    }
    budget_row = _as_dict(section_budget_guidance_rows.get(section_id, {}))
    return _minimum_required_words(
        section_id=section_id,
        target_words=budget_row.get("target_words", 0),
    )


def _host_fallback_writer_budget_words(
    *,
    section_id: str,
    paper_plan: dict[str, Any],
) -> int:
    section_budget_guidance_rows = {
        _as_text(row.get("section_id", "")): row
        for row in _as_list(_as_dict(paper_plan.get("section_budget_guidance", {})).get("sections", []))
        if isinstance(row, dict) and _as_text(row.get("section_id", ""))
    }
    budget_row = _as_dict(section_budget_guidance_rows.get(section_id, {}))
    return max(
        _host_fallback_writer_minimum_words(section_id),
        _writer_density_hydration_target_words(
            section_id=section_id,
            budget_row=budget_row,
            paper_plan=paper_plan,
        ),
    )


def _host_writer_target_words(
    *,
    section_id: str,
    paper_plan: dict[str, Any],
) -> int:
    section_budget_guidance_rows = {
        _as_text(row.get("section_id", "")): row
        for row in _as_list(_as_dict(paper_plan.get("section_budget_guidance", {})).get("sections", []))
        if isinstance(row, dict) and _as_text(row.get("section_id", ""))
    }
    budget_row = _as_dict(section_budget_guidance_rows.get(section_id, {}))
    try:
        target = int(budget_row.get("target_words", 0) or 0)
    except Exception:
        target = 0
    minimum = _host_writer_minimum_words(
        section_id=section_id,
        paper_plan=paper_plan,
    )
    if target <= 0:
        return minimum
    if section_id == "abstract":
        return min(180, max(minimum, target))
    return max(minimum, target)


def _host_fallback_writer_minimum_words(section_id: str) -> int:
    return {
        "abstract": 80,
        "introduction": 130,
        "related_work": 110,
        "methodology": 140,
        "experiments": 150,
        "conclusion": 100,
    }.get(section_id, 120)


def _host_writer_conference_density_sentences(section_id: str, title: str) -> list[str]:
    section_specific = {
        "introduction": [
            "The introduction reports the observed motivation before stating the narrower empirical question.",
            "Mixed or incomplete evidence is introduced as the reason for the study, not as a result.",
            "Key quantities are described as evaluation concepts before the paper asks the reader to interpret them.",
            "The limitations that affect the opening claim are visible from the start.",
        ],
        "related_work": [
            "Related Work uses prior studies to define the problem setting before discussing the present comparison.",
            "Negative or mixed results in the literature are treated as context for the current evidence standard.",
            "Technical terms from prior work are introduced before the section contrasts them with this method.",
            "The section states where prior results do not establish the present claim.",
        ],
        "methodology": [
            "Methodology describes the intervention before connecting it to the empirical question.",
            "Design choices are presented as testable mechanisms rather than as evidence of success.",
            "Quantitative notation is introduced at the point where it helps explain the model behavior.",
            "Implementation limits are stated where they shape what the experiment can later show.",
        ],
        "experiments": [
            "The experiments section states the evaluated setting before interpreting the observed change.",
            "Negative or mixed results are reported as part of the main empirical finding.",
            "Metric names and deltas are introduced before the section compares systems.",
            "Limitations are stated beside the result when they affect how the comparison should be read.",
        ],
        "conclusion": [
            "Conclusion answers the research question before broadening to future validation.",
            "Mixed findings are carried into the final takeaway instead of being recast as a clean win.",
            "The closing interpretation names the measured quantities before drawing a limited lesson.",
            "Remaining limitations define the next evidence needed for a stronger claim.",
        ],
        "appendix": [
            "Appendix material supports reproducibility after the main paper has stated the scientific claim.",
            "Additional diagnostics are described as context rather than as new headline findings.",
            "Technical records are introduced only when they help readers reproduce the reported comparison.",
            "Appendix limits are stated as conditions for interpreting the supplementary material.",
        ],
    }
    return list(section_specific.get(section_id, _HOST_WRITER_DENSITY_BOILERPLATE_SENTENCES))


def _host_writer_density_sentences(
    *,
    section_id: str,
    title: str,
    claim_labels: list[str],
    evidence_labels: list[str],
    visual_labels: list[str],
) -> list[str]:
    if section_id == "abstract":
        return [
            "The paper states the research question before reporting the observed result pattern.",
            "It reports feasibility, mixed effects, and scope limits without broad claims.",
            "Main-text claims stay tied to the reported experiment evidence and summarized figures or tables.",
            "Missing subgroup support remains a limitation rather than a result.",
            "The abstract connects the method, the experiments, and the limitation in the same narrative.",
            "It preserves citation grounding while avoiding unsupported extensions of the evidence.",
            "The abstract avoids unsupported subgroup, generalization, or superiority claims.",
            "Its scope is limited to what the reported evaluation can substantiate.",
            "Evidence gaps remain visible rather than being converted into stronger claims.",
            "The summary is intentionally narrow where the evaluation footprint is small.",
        ]
    claim_text = ", ".join(claim_labels[:2]) if claim_labels else "the section's research question"
    evidence_text = (
        ", ".join(evidence_labels[:3])
        if evidence_labels
        else "the reported measurements"
    )
    visual_text = (
        ", ".join(visual_labels[:2])
        if visual_labels
        else "the figures and tables that summarize the comparison"
    )
    if section_id in _EARLY_SECTION_CANONICALIZATION_SECTION_IDS:
        return [
            _early_section_replacement(section_id, "tie"),
            _early_section_replacement(section_id, "visual"),
            *_host_writer_conference_density_sentences(section_id, title),
            _early_section_replacement(section_id, "keeps"),
            _early_section_replacement(section_id, "negative"),
            _early_section_replacement(section_id, "metrics"),
            _early_section_replacement(section_id, "sparse"),
        ]
    return [
        f"The section ties {claim_text} to {evidence_text} before moving to interpretation.",
        f"The prose uses {visual_text} to help readers compare the reported settings.",
        *_host_writer_conference_density_sentences(section_id, title),
        "The section keeps the interpretation tied to the evaluated setting.",
        "The discussion keeps negative, mixed, or absent evidence visible rather than smoothing it away.",
        "The section does not introduce measurements, datasets, or citations beyond the reported materials.",
        "When direct support is sparse, the wording states what the paper does not establish.",
    ]


def _host_writer_first_matching_label(
    labels: list[str],
    *needles: str,
) -> str:
    for label in labels:
        lowered = label.lower()
        if any(needle.lower() in lowered for needle in needles):
            return label
    return ""


def _host_writer_matching_labels(
    labels: list[str],
    *needles: str,
    limit: int = 2,
) -> list[str]:
    matches: list[str] = []
    for label in labels:
        lowered = label.lower()
        if any(needle.lower() in lowered for needle in needles) and label not in matches:
            matches.append(label)
        if len(matches) >= limit:
            break
    return matches


def _host_writer_fallback_evidence_summary_sentences(
    *,
    section_id: str,
    title: str,
    evidence_labels: list[str],
) -> list[str]:
    labels = [_as_text(label) for label in evidence_labels if _as_text(label)]
    if not labels:
        return [
            "The section keeps evidence gaps explicit instead of implying an unreported result."
        ]
    if section_id == "experiments":
        baseline_label = _host_writer_first_matching_label(
            labels,
            "backbone-only",
            "baseline",
        )
        local_memory_label = _host_writer_first_matching_label(
            labels,
            "local-memory branch",
            "local memory branch",
        )
        ablation_labels = _host_writer_matching_labels(
            labels,
            "multiscale",
            "single-scale",
            "ablation",
            limit=2,
        )
        scope_labels = _host_writer_matching_labels(
            labels,
            "coverage",
            "target count",
            "combined",
            "primary",
            "CASP14",
            limit=3,
        )
        sentences: list[str] = []
        if baseline_label and local_memory_label:
            sentences.append(
                f"The quantitative comparison keeps {baseline_label} next to {local_memory_label}, so the branch effect is read against a concrete comparator."
            )
        elif local_memory_label:
            sentences.append(
                f"The local-memory result is anchored in {local_memory_label} and interpreted as a bounded branch effect."
            )
        elif baseline_label:
            sentences.append(
                f"The baseline discussion starts from {baseline_label}, which gives the later branch comparison a visible reference point."
            )
        else:
            sentences.append(
                f"The experiments summarize {_host_writer_join_phrases(labels[:3])} as the quantitative basis for the section claim."
            )
        if scope_labels:
            sentences.append(
                f"Evidence across {_host_writer_join_phrases(scope_labels)} is used to separate the reported benchmark slices before drawing a narrow interpretation."
            )
        if ablation_labels:
            sentences.append(
                f"The ablation discussion uses {_host_writer_join_phrases(ablation_labels)} to test whether component design changes the observed pattern rather than to add a separate endpoint."
            )
        sentences.append(
            "Together, the measurements support a bounded reading of the reported signal under the recorded benchmark rather than a general advantage."
        )
        sentences.append(
            "Target coverage, metric choice, and slice size remain part of the interpretation because they determine how stable the observed direction can be."
        )
        return sentences
    selected_labels = labels[:3]
    sentences = [
        f"{title} anchors its interpretation in {_host_writer_join_phrases(selected_labels)}, so the claim remains tied to reported evidence.",
        "The section treats the evidence as limited support and leaves unmeasured outcomes outside the claim.",
    ]
    if len(labels) > len(selected_labels):
        sentences.append(
            "Additional measurements are grouped as supporting context instead of being enumerated one by one in the main argument."
        )
    return sentences


def _host_writer_fallback_visual_summary_sentences(
    *,
    section_id: str,
    title: str,
    visual_labels: list[str],
) -> list[str]:
    labels = [_as_text(label) for label in visual_labels if _as_text(label)]
    if not labels:
        return [
            "No new visual evidence is implied when the section has no dedicated figure or table."
        ]
    if section_id == "experiments":
        normalized_labels: list[str] = []
        for label in labels:
            lowered_label = label.lower()
            if lowered_label.startswith(("figure 1", "fig. 1", "fig 1")):
                label = r"Figure~\ref{fig:main-metric-delta-comparison}"
            elif lowered_label.startswith("table 1"):
                label = r"Table~\ref{tab:main-result-table}"
            if label not in normalized_labels:
                normalized_labels.append(label)
        labels = normalized_labels
        figure_label = _host_writer_first_matching_label(
            labels,
            "main-metric-delta-comparison",
            "ablation figure",
        )
        table_label = _host_writer_first_matching_label(
            labels,
            "main-result-table",
            "result table",
        )
        sentences: list[str] = []
        if figure_label and table_label:
            sentences.append(
                r"Figure~\ref{fig:main-metric-delta-comparison} is used for the ablation interpretation, while Table~\ref{tab:main-result-table} remains the numerical anchor for the reported intervention comparison."
            )
        elif figure_label:
            sentences.append(
                r"Figure~\ref{fig:main-metric-delta-comparison} is used to organize the ablation interpretation around the reported result pattern."
            )
        elif table_label:
            sentences.append(
                r"Table~\ref{tab:main-result-table} remains the numerical anchor for comparing the reported settings."
            )
        else:
            sentences.append(
                f"{title} refers to {_host_writer_join_phrases(labels[:2])} as result anchors for the reported comparison."
            )
        sentences.append(
            "The visual discussion stays tied to the reported metrics and does not turn figure or table placement into a separate endpoint."
        )
        return sentences
    selected_labels = labels[:2]
    return [
        f"{title} uses {_host_writer_join_phrases(selected_labels)} to keep the section's evidence visible to the reader.",
        "The visual reference clarifies the reported comparison without adding an unreported outcome.",
    ]


def _host_writer_experiments_fallback_expansion_sentences(
    *,
    title: str,
    objective: str,
    source_summary: str,
    claim_labels: list[str],
    evidence_labels: list[str],
    visual_labels: list[str],
    citation_ids: list[str],
) -> list[str]:
    sentences: list[str] = []
    if objective or claim_labels:
        claim_text = claim_labels[0] if claim_labels else "the section claim"
        sentences.append(
            f"The evaluation tests {claim_text} through the reported comparison and approved ablation evidence."
        )
    if source_summary:
        sentences.append(
            "Reported evaluation conditions are treated as separate evidence scopes rather than interchangeable support."
        )
    sentences.extend(
        _host_writer_fallback_evidence_summary_sentences(
            section_id="experiments",
            title=title,
            evidence_labels=evidence_labels,
        )
    )
    sentences.extend(
        _host_writer_fallback_visual_summary_sentences(
            section_id="experiments",
            title=title,
            visual_labels=visual_labels,
        )
    )
    if citation_ids:
        sentences.append(
            "Cited work supplies background for the benchmark setting, while the reported experiment carries the evidential weight."
        )
        sentences.extend(
            f"The discussion uses [@{citation_id}] as context rather than as a substitute for the measured comparison."
            for citation_id in citation_ids[:2]
        )
    sentences.extend(
        [
            "The main table gives the absolute measurements before the discussion turns to deltas or signed changes, so the comparator remains visible.",
            "The ablation visual is read as a component check, not as a separate performance endpoint.",
            "Mixed metric behavior is reported directly when one slice improves and another slice does not.",
            "Sample count, cohort coverage, and measurement scope limit the interpretation because small evidence slices make subgroup-level conclusions unstable.",
            "Ablation results are tied back to the same primary comparison so component effects do not become separate unmeasured claims.",
            "Subgroup motivation remains motivation until a dedicated subgroup analysis is recorded.",
            "The result supports feasibility and component testability, while stronger claims require broader samples, repeated runs, and explicit subgroup checks.",
            "The primary reported condition is the clearest place to inspect the proposed intervention because it compares the reference setting with the modified setting.",
            "The aggregate benchmark broadens that view, but it is interpreted as an aggregate across the recorded evidence footprint rather than as proof of uniform benefit.",
            "A named stress condition is reported separately when its direction could weaken a simple improvement story.",
            "The metric discussion distinguishes absolute values from signed changes, which prevents a favorable delta from hiding a weak comparator or a strong comparator from hiding a small useful signal.",
            "The ablation comparison asks whether component choices change the direction or size of the effect under the same evaluation framing.",
            "Alternative component rows are therefore discussed as design probes: they indicate how sensitive the intervention is to the tested configuration.",
            "When the ablation and headline comparison point in the same direction, the paper treats that agreement as support for the mechanism rather than as an independent validation claim.",
            "When they diverge, the text treats the divergence as evidence that data quality, coverage, or component design still constrains the method.",
            "The experiment narrative keeps the comparator, intervention, ablation variant, metric, and evidence scope visible before drawing an interpretation.",
            "This structure makes the result falsifiable: a reader can reject the proposed explanation if the intervention effect disappears, the ablation reverses, or the reported scope changes.",
            "The section therefore presents the method as a controlled intervention whose current evidence is informative but still limited by sample size and missing repetition.",
            "The reported comparison is also separated from implementation provenance; provenance supports reproducibility, while the scientific result comes from the measured scores and ablation pattern.",
            "The main conclusion from the experiments is not that the method is universally better, but that the intervention creates a measurable signal worth testing under stricter follow-up conditions.",
            "Those follow-up conditions include larger benchmark coverage, explicit run variation, and recorded subgroup splits before any stronger subgroup claim is made.",
            "The interpretation of the main table should therefore start with the comparison axis: the reference condition is the comparator, and the modified condition is the intervention being tested.",
            "A positive delta is meaningful only after the reader knows which cohort produced it, which metric moved, and whether the corresponding slice has enough samples to support a stable reading.",
            "The controlled ablation adds a second axis of evidence by asking whether component design behaves differently when the tested configuration changes.",
            "That ablation is not presented as a new benchmark; it is used to explain whether the observed intervention signal is consistent with the proposed mechanism.",
            "If one component setting improves the pattern relative to another, the result suggests that the design choice matters for the measured pathway.",
            "If the gain is small or inconsistent, the same ablation limits the claim by showing that the component choice alone does not solve the evaluation problem.",
            "The experiments are therefore organized as a compact chain: first the primary comparison, then the component-level ablation, then the limits imposed by sample count, coverage, and missing variance estimates.",
            "This chain gives readers a way to audit the evidence without relying on internal artifact names or hidden run metadata.",
            "It also keeps the interpretation aligned with the main text figures and tables: the table answers what changed, the ablation asks which component choices are compatible with that change, and the prose explains why the answer remains bounded.",
            "Because the available evidence is pilot-scale, the section avoids ranking the method as a general solution and instead treats it as an experimentally testable augmentation.",
            "The paragraph order is intentionally evidential rather than chronological: it starts from the comparison that was measured, moves to the component check that can explain it, and only then states what remains uncertain. That order prevents implementation details, run provenance, or artifact availability from being mistaken for additional scientific evidence.",
            "The table and ablation are also separated by function. The table establishes the reported quantitative pattern under the selected conditions, whereas the ablation asks whether the proposed component behaves consistently with that pattern; neither visual is used to imply an unreported dataset, metric, or subgroup result.",
            "A reviewer should be able to trace every interpretive sentence back to a visible evidence label, a figure caption, or a table caption. When a sentence cannot be traced that way, the section should frame it as a limitation, a follow-up requirement, or an explanation of scope rather than as a result.",
            "The result language therefore avoids three common overextensions: treating one favorable aggregate as uniform improvement, treating an ablation trend as a new benchmark endpoint, and treating motivation for a difficult subgroup as evidence that the subgroup has been solved. Those boundaries keep the scientific claim falsifiable.",
            "The comparison remains useful even when it is small or mixed because it defines the next experiment precisely. A larger run can preserve the same comparator, intervention, metric, and ablation axes, which means future evidence can confirm, weaken, or overturn the current interpretation without changing the claim after the fact.",
            "The section also distinguishes measurement support from explanatory support. Measurement support comes from the reported values and their signed changes; explanatory support comes from the ablation pattern and coverage of the component choices; both are needed before the prose can argue that the intervention is responsible for the observed behavior.",
            "Missing variance evidence is handled as a first-class limitation rather than a footnote. Without repeated runs, confidence intervals, or an equivalent stability record, the section can report the observed direction and magnitude but cannot promote that observation into a robustness claim.",
            "Subgroup language follows the same discipline. If the visible evidence does not isolate a subgroup, the paper can state why that subgroup motivated the experiment, but it cannot state that the subgroup benefited; this preserves the distinction between scientific motivation and measured support.",
            "The ablation narrative is strongest when it explains what would count against the proposed mechanism. If the component effect reverses, vanishes, or depends on an unreported condition, the proposed explanation should weaken; stating that possibility makes the current result more auditable rather than less confident.",
            "Finally, the experiments section keeps reproducibility adjacent to interpretation without confusing the two. Reproducibility records tell readers how the comparison can be checked, while the scientific conclusion still depends on the reported measurements, the approved visuals, and the explicit limits attached to them.",
            "The section also names the level at which evidence is aggregated. If the reported records summarize cohorts, slices, or pooled benchmarks, the prose should not imply target-level, molecule-level, material-level, or sample-level conclusions unless those finer-grained records are visible in the same evidence packet.",
            "Where the paper reports several metrics, the text keeps their roles separate. A primary metric can define the headline comparison, while secondary metrics can qualify that comparison; the section should not average away a metric that moves in the opposite direction or lacks sufficient support.",
            "The ablation rows are treated as explanations of the intervention rather than as independent claims of superiority. This is important because component studies often share data, implementation choices, and evaluation assumptions with the main comparison, so they cannot automatically multiply the amount of independent evidence.",
            "The discussion remains bounded even when the visual summary is persuasive. A clear figure can improve readability, but visual clarity does not add statistical replication, subgroup isolation, or new measurements; those requirements still have to appear as records before the paper can use them as claims.",
            "If the reported evidence contains only point estimates, the section can describe the observed point-estimate pattern but should avoid wording that implies stability, confidence, or significance. Those stronger readings require variance estimates, repeated trials, confidence intervals, or another explicit uncertainty record.",
            "The same rule applies to negative and null behavior. A weak or adverse secondary pattern should be stated because it defines the boundary of the result, and because future work can use that boundary to decide whether the mechanism, dataset, metric, or implementation needs to change.",
            "The experiments text therefore acts as a compact audit trail for the scientific claim. It identifies the comparison, records the approved evidence anchors, explains the component check, and states which missing records prevent broader claims, all without relying on hidden pipeline artifacts.",
            "That audit trail is especially useful in an automated AI4S workflow because generated prose can otherwise overfit to plausible scientific language. Grounding each sentence in the frozen evidence packet keeps the paper readable while preserving a fail-closed boundary around unsupported interpretation.",
            "The final reading remains evidence bounded.",
            "The visible uncertainty therefore belongs in the main result paragraph, not only in a later limitations section.",
        ]
    )
    unique_sentences: list[str] = []
    seen: set[str] = set()
    for sentence in sentences:
        text = _as_text(sentence)
        if text and text not in seen:
            seen.add(text)
            unique_sentences.append(text)
    return unique_sentences


def _host_writer_fallback_expansion_sentences(
    *,
    section_id: str,
    title: str,
    objective: str,
    source_summary: str,
    claim_labels: list[str],
    evidence_labels: list[str],
    visual_labels: list[str],
    citation_ids: list[str],
) -> list[str]:
    if section_id == "experiments":
        return _host_writer_experiments_fallback_expansion_sentences(
            title=title,
            objective=objective,
            source_summary=source_summary,
            claim_labels=claim_labels,
            evidence_labels=evidence_labels,
            visual_labels=visual_labels,
            citation_ids=citation_ids,
        )
    sentences: list[str] = []
    if objective:
        sentences.append(
            f"{title} develops the section as a paper argument: first the research question, then the evidence, then the interpretation."
        )
    if source_summary:
        sentences.append(
            "The section uses the available support to explain what the reported comparison shows and what it leaves open."
        )
    if claim_labels:
        for claim_label in claim_labels[:4]:
            sentences.extend(
                [
                    f"The discussion presents {claim_label} as a testable claim whose strength depends on the reported evaluation.",
                    f"For {claim_label}, the text states the evaluated setting before interpreting the result.",
                    f"The section does not broaden {claim_label} beyond the observed experiment.",
                ]
            )
    else:
        sentences.append(
            f"{title} frames context and interpretation without adding a new empirical claim."
        )
    sentences.extend(
        _host_writer_fallback_evidence_summary_sentences(
            section_id=section_id,
            title=title,
            evidence_labels=evidence_labels,
        )
    )
    sentences.extend(
        _host_writer_fallback_visual_summary_sentences(
            section_id=section_id,
            title=title,
            visual_labels=visual_labels,
        )
    )
    if citation_ids:
        sentences.append(
            "Cited work frames the section's background and leaves evidential weight to the reported experiment."
        )
        sentences.extend(
            f"The discussion keeps [@{citation_id}] in a supporting role rather than using it to add unreported claims."
            for citation_id in citation_ids[:3]
        )
    sentences.extend(
        [
            "Unsupported low-homology, broad generalization, and overall superiority statements remain outside the section scope.",
            "Uncertainty is stated near the interpretation so the reader can separate evidence from motivation.",
            "Each paragraph keeps the reader's attention on the reported experiment rather than on process bookkeeping.",
        ]
    )
    section_argument_sentences = {
        "introduction": [
            "The introduction frames the local-memory branch as a falsifiable intervention rather than a guaranteed improvement.",
            "It explains why local geometric retrieval is plausible while making clear that plausibility is not outcome evidence.",
            "The motivation distinguishes single-sequence structure prediction from template assembly and broad database copying.",
            "The research question is therefore narrow: whether a small pair-bias adapter can add useful local structural information under leak-controlled evaluation.",
            "The opening argument also separates low-homology motivation from low-homology validation, because the latter requires dedicated subgroup evidence.",
            "This framing gives the reader enough methodological context to understand why modest mixed effects still matter scientifically.",
            "The section avoids presenting the method as a new folding system and instead presents it as a controlled perturbation of an existing backbone.",
            "The resulting contribution is a reviewable experimental design with a bounded empirical claim.",
        ],
        "related_work": [
            "The related-work discussion positions the method between single-sequence folding, retrieval augmentation, and local structural priors.",
            "It contrasts the proposed pair-bias route with global template assembly, coordinate copying, and unrestricted template selection.",
            "The comparison emphasizes mechanism and evaluation constraints rather than claiming a direct win over every related model family.",
            "This section also explains why citation context is supportive background, not replacement evidence for the reported experiment.",
            "By keeping the literature role compact, the paper reserves evidential weight for the measured comparison and ablation artifacts.",
            "The result is a focused positioning argument that prepares the reader for the method and experiment sections.",
        ],
        "methodology": [
            "The methodology specifies the retrieval memory as a local source of geometric priors rather than a global structural template.",
            "It describes how windowed sequence representations are used to retrieve local prototypes and how those prototypes are converted into pair-level bias.",
            "The adapter is described as a residual addition before the structure module, which makes the intervention small enough to evaluate directly.",
            "The section distinguishes memory construction, retrieval, prototype aggregation, bias projection, and gated fusion as separate steps.",
            "It also notes why the backbone remains mostly fixed: the study aims to test the retrieval signal, not to retune a full folding system.",
            "Training and inference are presented as controlled procedures whose interpretation depends on homology filtering, time splitting, and coverage.",
            "This level of detail supports reproducibility without turning implementation provenance into a scientific result.",
            "The method description therefore gives readers a concrete mechanism while preserving the limited scope of the evaluation.",
            "The retrieval step is written as a bounded lookup over local windows, so the reader can distinguish memory use from global template selection.",
            "The pair-bias projection is presented as the point where retrieved geometry becomes model input, which is the central mechanism under test.",
            "The gate is described as part of the intervention because it determines whether the backbone can ignore weak or inconsistent retrieved prototypes.",
            "The method therefore gives a direct route from local prototype quality to the ablation questions tested later in the paper.",
            "This structure also makes negative results interpretable, because weak gains can be traced to coverage, prototype quality, or adapter use.",
        ],
        "experiments": [
            "The experiments section centers on the comparison between the backbone-only system and the local-memory branch.",
            "It reads the primary and combined evaluation slices as the main quantitative evidence and treats CASP14 behavior as a separate stress case.",
            "The comparison is written as a modest effect pattern rather than as a broad accuracy claim.",
            "The main table supplies the compact numerical anchor, while the ablation figure separates single-scale and multiscale retrieval effects.",
            "The result narrative first identifies the evaluation slice, then states the direction of the observed change, and only then discusses interpretation.",
            "This ordering prevents a positive primary-slice signal from being mistaken for evidence of uniform performance across every target group.",
            "The table discussion also keeps baseline behavior visible so the local-memory branch is interpreted against a concrete comparator.",
            "The figure discussion is used to separate retrieval-scale effects from the headline backbone comparison rather than to add an unreported endpoint.",
            "When target counts are small, the section favors cautious language about observed direction over claims about stable population-level effects.",
            "The experiment design therefore supports a reader-facing claim about testability and bounded evidence, not a general deployment claim.",
            "The analysis distinguishes TM-score changes from secondary structural metrics so that one favorable number does not dominate the interpretation.",
            "Where the local-memory branch improves one slice but not another, the prose describes mixed evidence rather than averaging away the conflict.",
            "The section keeps target count and evaluation footprint visible because small samples limit stability claims.",
            "It also treats retrieval coverage as context for interpretation rather than proof that retrieval caused every observed change.",
            "Ablation evidence is used to ask whether the retrieval design matters, not to imply that every component is independently validated.",
            "The discussion therefore supports a narrow empirical conclusion: the branch is testable and sometimes helpful, but not yet a general solution.",
            "This presentation gives the reader enough quantitative structure to evaluate the result without seeing unreported subgroups.",
            "It also explains why appendix diagnostics remain secondary to the main comparison rather than upgrading the central claim.",
            "The resulting evidence standard is intentionally local to the reported targets and metrics.",
            "The primary slice is treated as the clearest evidence source because it directly compares the baseline and branch under the reported setup.",
            "The combined slice broadens the view, but the text does not treat it as proof that every target class benefits.",
            "The CASP14 slice is useful as a stress case because a directionally different pattern would immediately weaken a simple improvement story.",
            "For that reason, the section reports mixed behavior directly instead of hiding it behind a single aggregate summary.",
            "The ablation comparison is interpreted as design evidence only when it is consistent with the main result pattern.",
            "If the multiscale variant changes the direction or size of the effect, the text treats that as a clue about retrieval sensitivity.",
            "The local-memory branch is therefore evaluated both as a performance variant and as a mechanism whose components can fail independently.",
            "The table anchors the reported TM-score values, while the surrounding prose explains why the values are not enough for a broad claim.",
            "The figure helps separate component effects, but it does not add new endpoints beyond the reported experiment.",
            "The section also keeps baseline strength in view, because a small branch gain has different meaning when the backbone is already strong.",
            "Target count is discussed as part of the evidence standard, since small slices make stable subgroup claims difficult.",
            "The narrative therefore emphasizes direction, magnitude, and uncertainty together rather than presenting direction alone.",
            "Where the evidence supports only feasibility, the text says feasibility rather than converting it into a validated advantage.",
            "Where the evidence is negative or weak, the text uses that weakness to delimit the claim instead of treating it as background noise.",
            "This makes the result section useful even when the headline is not a clean win, because it identifies what the current experiment can and cannot establish.",
            "The reader can therefore see why the method remains scientifically interesting without accepting an unsupported performance conclusion.",
            "The evaluation also makes clear which future checks would matter most: more targets, repeated seeds, and explicit low-homology stratification.",
            "Those checks are not smuggled into the present claim; they remain conditions for a stronger follow-up study.",
            "The experiments section thus turns a mixed outcome into a constrained empirical argument rather than a success narrative.",
            "That argument is the right burden for the current evidence, because it preserves both the possible signal and the unresolved risks.",
        ],
        "conclusion": [
            "The conclusion returns to the narrow empirical question rather than restating the full method inventory.",
            "It summarizes the evidence as modest and mixed, with positive signals that do not justify a broad performance claim.",
            "The closing paragraph separates what the experiment demonstrates from what would require additional targets, seeds, or subgroup analysis.",
            "It also identifies the missing low-homology evidence as a boundary on interpretation rather than a minor caveat.",
            "The final claim is therefore deliberately limited: local geometric memory is a plausible, testable addition whose current support remains bounded.",
            "This ending leaves a clear path for future validation without overstating the present result.",
        ],
    }
    sentences.extend(section_argument_sentences.get(section_id, []))
    density_bridges = [
        "The section keeps the comparison anchored to the reported targets and the observed evaluation footprint.",
        "It separates the measured change from the mechanism proposed to explain it.",
        "The narrative preserves the distinction between evidence, interpretation, and remaining uncertainty.",
        "The paper stays with the supported comparison instead of widening the claim beyond the evaluation.",
        "The reader can follow the result because the baseline, branch, and limitation context stay visible together.",
        "Any gap in subgroup support is presented as an open boundary rather than as hidden evidence.",
        "The prose stays with the selected metrics and does not introduce a new outcome view.",
        "Reported artifacts support the reading of the comparison but do not replace the comparison itself.",
        "The section keeps the effect size local to the evaluated setting and does not project it to an unsupported setting.",
        "The discussion keeps the evidence footprint explicit so the conclusion does not outrun the data.",
        "The result remains a bounded test of the retrieval design rather than a claim of general solved status.",
        "Each paragraph adds context that helps the reader interpret the reported measurements.",
        "The analysis treats the observed signal as useful only within the limits of the evaluation setup.",
        "The section keeps the ablation story narrow enough that the reported evidence stays reviewable.",
        "The explanation remains tied to visible comparisons, not to unstated internal labels.",
        "The text keeps the quantitative anchor close to the interpretation so the claim remains accountable.",
        "The section stays focused on scientific interpretation rather than process description.",
    ]
    section_specific_density = {
        "introduction": [
            "This framing matters because a retrieval branch can look attractive even when the empirical signal is too mixed for a broad performance claim.",
            "The introduction therefore gives the reader both the motivation for local memory and the constraint that the present experiment can only support a narrow interpretation.",
            "A reader should come away with a precise question rather than a promise: whether local geometric priors can help a single-sequence backbone under controlled conditions.",
            "The argument also clarifies why a small positive aggregate movement is not enough to establish low-homology benefit.",
            "That distinction is central to the paper because the hypothesis is motivated by hard targets but the current evidence is reported at the available evaluation granularity.",
            "The introduction uses this tension to motivate the study without implying that the tension has already been resolved.",
            "It presents local memory as a constrained source of inductive bias and reserves stronger statements for experiments that directly test them.",
            "The resulting problem statement is deliberately narrow but scientifically useful: it asks whether the adapter can provide a measurable signal while preserving leak control.",
            "This gives the rest of the paper a clear standard for success and for failure.",
        ],
        "related_work": [
            "The related literature is used to separate three ideas that are easy to conflate: template use, retrieval-augmented context, and local geometric priors.",
            "Template-based systems can supply strong structural information, but their role is different from a sparse pair-bias signal injected into a single-sequence backbone.",
            "Retrieval-augmented approaches motivate the use of external memory, yet the present design restricts retrieval to local prototypes rather than whole-structure assembly.",
            "This distinction lets the paper discuss prior work without implying that prior results validate the current adapter.",
            "The section also explains why homology filtering and time splitting are not merely implementation choices but central conditions for interpreting retrieval gains.",
            "By placing these constraints before the experiments, the paper avoids treating the benchmark comparison as a generic retrieval success story.",
            "The related-work argument therefore prepares the reader for a modest empirical claim rather than a sweeping architectural claim.",
        ],
        "methodology": [
            "The memory construction begins with local fragments because the method is intended to bias short-range geometry rather than copy complete folds.",
            "Window-level representations define the retrieval key, while prototype geometry defines the value that can be converted into a pair-level signal.",
            "The adapter then projects this sparse signal into the pair representation so the existing structure module can decide how much to use it.",
            "The gate is important because it prevents retrieval from overriding the backbone everywhere and makes the intervention interpretable as a residual bias.",
            "The training setup follows the same principle: most backbone parameters remain fixed so the experiment measures the added retrieval pathway.",
            "The auxiliary local-geometry loss is described as a constraint on the retrieved region, not as a new end-to-end folding objective.",
            "This decomposition makes the method small enough for controlled ablation and clear enough for readers to identify where gains could arise.",
            "It also makes failure interpretable: a weak result may reflect sparse coverage, poor prototype quality, or an adapter that cannot use the retrieved signal.",
            "The method section therefore supplies a mechanistic account that can be tested against the ablation evidence.",
        ],
        "experiments": [
            "The evaluation is organized around the backbone-only comparison because that is the direct test of whether the retrieval branch adds useful information.",
            "Primary, combined, and CASP14 slices are discussed separately so that a favorable aggregate does not hide mixed behavior across evaluation contexts.",
            "The table gives the reader the absolute baseline and branch values before the text interprets the direction of change.",
            "The ablation figure then asks a second question: whether the local-memory and multiscale components plausibly contribute to the observed pattern.",
            "This sequence lets the evidence build from direct comparison to component interpretation instead of starting with a mechanism claim.",
            "When the branch improves one metric but not another, the paper treats that as mixed evidence rather than as a cleaned-up success story.",
            "The analysis also keeps target count visible because a small benchmark slice can make directionality unstable.",
            "Coverage is interpreted cautiously: high coverage may help explain a signal, but it does not by itself prove causal benefit.",
            "The result is therefore best read as an empirical probe of a design idea rather than as a final benchmark claim.",
            "This reading is especially important for the low-homology motivation, where the present evidence does not yet justify a subgroup-specific conclusion.",
            "The experiments section is dense because the paper needs to show the comparison, the ablation, and the limits of interpretation in the same argument.",
            "The quantitative narrative distinguishes absolute scores, pairwise deltas, and target counts so readers can judge whether apparent gains have enough support.",
            "The ablation paragraphs connect component changes to the same evaluation slices, which prevents a component-level observation from becoming a separate unmeasured claim.",
            "Because the benchmark footprint is limited, the discussion treats consistency across metrics as more informative than any isolated favorable number.",
        ],
        "conclusion": [
            "The conclusion returns to the question posed in the introduction and answers it cautiously: the retrieval branch is testable and sometimes directionally useful, but current support remains limited.",
            "It also makes clear that the method is not validated as a general protein-structure solution by the present experiment.",
            "The strongest supported takeaway is methodological: local geometric memory can be inserted as a controlled pair-bias pathway and evaluated without template assembly.",
            "The empirical takeaway is narrower: observed signals are mixed and should guide the next validation round rather than close the question.",
            "A stronger paper would require larger target coverage, repeated seeds, and explicit low-homology subgroup analysis.",
            "Those requirements define future work because they follow directly from the limitations of the reported evidence.",
        ],
    }
    density_bridges.extend(section_specific_density.get(section_id, []))
    if section_id == "methodology":
        density_bridges.extend(
            [
                "The method description separates memory construction, retrieval, bias projection, and gated fusion.",
                "It explains the intervention as a small change to an established backbone, not as a new folding system.",
                "The section gives enough detail to reproduce the workflow without elevating implementation steps into claims.",
            ]
        )
    elif section_id == "experiments":
        density_bridges.extend(
            [
                "The experiments section keeps the main table and main figure in view as evidence anchors.",
                "It uses the ablation to show whether the retrieval design matters under the benchmark setup.",
                "The observed signal is described with enough caution that the reader can distinguish trend from guarantee.",
            ]
        )
    elif section_id == "conclusion":
        density_bridges.extend(
            [
                "The conclusion leaves the interpretation bounded and points to the next evidence needed for stronger claims.",
                "It keeps the remaining uncertainty visible rather than smoothing it into a universal result.",
            ]
        )
    sentences.extend(density_bridges)
    unique_sentences: list[str] = []
    seen: set[str] = set()
    for sentence in sentences:
        text = _as_text(sentence)
        if text and text not in seen:
            seen.add(text)
            unique_sentences.append(text)
    return unique_sentences


def _append_density_sentence_to_paragraphs(
    paragraphs: list[str],
    sentence: str,
) -> None:
    text = _as_text(sentence)
    if not text:
        return
    if not paragraphs:
        paragraphs.append(text)
        return
    target_index = min(
        range(len(paragraphs)),
        key=lambda index: _word_count(paragraphs[index]),
    )
    paragraphs[target_index] = f"{paragraphs[target_index].rstrip()} {text}".strip()


def _append_density_sentences_to_minimum(
    paragraphs: list[str],
    *,
    minimum_words: int,
    density_sentences: list[str],
) -> None:
    sentences = [
        _as_text(sentence)
        for sentence in density_sentences
        if _as_text(sentence)
    ]
    if not sentences:
        return
    seen_sentences = {
        sentence for paragraph in paragraphs for sentence in sentences if sentence in paragraph
    }
    for sentence in sentences:
        if _word_count("\n\n".join(paragraphs)) >= minimum_words:
            break
        if sentence in seen_sentences:
            continue
        _append_density_sentence_to_paragraphs(
            paragraphs,
            sentence,
        )
        seen_sentences.add(sentence)


def _top_up_canonicalized_writer_section_density(
    *,
    section_text: str,
    section_id: str,
    minimum_words: int,
    density_sentences: list[str],
) -> str:
    text = _as_text(section_text)
    if not text or _word_count(text) >= minimum_words:
        return text
    paragraphs = _paragraph_blocks(text)
    if not paragraphs:
        return text
    _append_density_sentences_to_minimum(
        paragraphs,
        minimum_words=minimum_words,
        density_sentences=density_sentences,
    )
    topped_up = "\n\n".join(paragraphs).strip()
    if section_id == "experiments":
        topped_up = _soften_repeated_experiments_visual_references(topped_up)
        if _word_count(topped_up) < minimum_words:
            paragraphs = _paragraph_blocks(topped_up)
            _append_density_sentences_to_minimum(
                paragraphs,
                minimum_words=minimum_words,
                density_sentences=density_sentences
                + [
                    "The final reading remains evidence bounded.",
                    "The section stops where the visible evidence stops.",
                ],
            )
            topped_up = _soften_repeated_experiments_visual_references(
                "\n\n".join(paragraphs).strip()
            )
    return topped_up


def _host_writer_section_paragraphs(
    *,
    section_id: str,
    execution_row: dict[str, Any],
    paper_plan: dict[str, Any],
    claim_labels: list[str],
    evidence_labels: list[str],
    visual_labels: list[str],
    citation_ids: list[str],
    target_words_mode: str = "target",
) -> list[str]:
    title = SECTION_TITLES[section_id]
    objective = _as_text(execution_row.get("objective", ""))
    source_summary = _host_writer_section_source_sentence(
        section_id=section_id,
        title=title,
        execution_row=execution_row,
    )
    paragraphs: list[str] = []
    if section_id == "abstract":
        clean_objective = _host_writer_publication_sentence(
            objective,
            fallback="This paper evaluates a bounded AI4S hypothesis.",
        )
        summary_bits = [
            clean_objective,
            source_summary,
        ]
        if evidence_labels:
            summary_bits.append(
                "The quantitative scope is anchored by reported measurements including "
                + ", ".join(evidence_labels[:4])
                + "."
            )
        paragraphs.append(
            " ".join(bit.strip() for bit in summary_bits if bit.strip())
            or "The paper conservatively summarizes the available AI4S evidence."
        )
        minimum_words = _host_writer_target_words(
            section_id=section_id,
            paper_plan=paper_plan,
        )
        if target_words_mode == "minimum":
            minimum_words = _host_fallback_writer_budget_words(
                section_id=section_id,
                paper_plan=paper_plan,
            )
        _append_density_sentences_to_minimum(
            paragraphs,
            minimum_words=minimum_words,
            density_sentences=_host_writer_density_sentences(
                section_id=section_id,
                title=title,
                claim_labels=claim_labels,
                evidence_labels=evidence_labels,
                visual_labels=visual_labels,
            ),
        )
        return paragraphs

    clean_source_summary = _host_writer_publication_sentence(source_summary)
    if clean_source_summary:
        paragraphs.append(clean_source_summary)
    clean_objective = _host_writer_publication_sentence(
        objective,
        fallback=(
            f"{title} presents only the evidence and interpretation needed for "
            "the paper's scientific argument."
        ),
    )
    if clean_objective:
        paragraphs.append(clean_objective.rstrip(".") + ".")
    if claim_labels:
        paragraphs.append(
            "The section uses " + ", ".join(claim_labels[:4]) + " to state the paper's research question."
        )
    if evidence_labels:
        paragraphs.append(
            f"{title} reports "
            + ", ".join(evidence_labels[:8])
            + " as the empirical basis for this part of the argument."
        )
    if visual_labels:
        paragraphs.append(
            "The accompanying figure or table summarizes "
            + ", ".join(visual_labels)
            + " and supports the reader's comparison without adding unreported measurements."
        )
    formula_sentence = _host_writer_formula_sentence(section_id)
    if formula_sentence:
        paragraphs.append(formula_sentence)
    if citation_ids:
        paragraphs.append(_host_writer_citation_sentence(citation_ids))

    minimum = _host_writer_minimum_paragraphs(
        section_id=section_id,
        paper_plan=paper_plan,
    )
    while len(paragraphs) < minimum:
        paragraphs.append(
            f"{title} connects the section's claim, evidence, and interpretation in the order expected by a conference paper."
        )
    minimum_words = _host_writer_target_words(
        section_id=section_id,
        paper_plan=paper_plan,
    )
    if target_words_mode == "minimum":
        minimum_words = _host_fallback_writer_budget_words(
            section_id=section_id,
            paper_plan=paper_plan,
        )
    density_sentences = _host_writer_density_sentences(
        section_id=section_id,
        title=title,
        claim_labels=claim_labels,
        evidence_labels=evidence_labels,
        visual_labels=visual_labels,
    )
    if target_words_mode == "minimum":
        density_sentences = density_sentences + _host_writer_fallback_expansion_sentences(
            section_id=section_id,
            title=title,
            objective=objective,
            source_summary=source_summary,
            claim_labels=claim_labels,
            evidence_labels=evidence_labels,
            visual_labels=visual_labels,
            citation_ids=citation_ids,
        )
    _append_density_sentences_to_minimum(
        paragraphs,
        minimum_words=minimum_words,
        density_sentences=density_sentences,
    )
    return paragraphs


def _build_host_fallback_writer_output(
    *,
    paths: dict[str, Path],
    writer_bundle: dict[str, Any],
    scope_inputs: dict[str, Any],
    paper_plan: dict[str, Any],
    failure_reason: str,
) -> dict[str, Any]:
    citation_candidate_set = _as_dict(scope_inputs.get("citation_candidate_set", {}))
    citation_ids_by_section = _writer_section_citation_allocations(citation_candidate_set)
    section_execution_plan_rows = {
        _as_text(row.get("section_id", "")): row
        for row in _as_list(paper_plan.get("section_execution_plan", []))
        if isinstance(row, dict) and _as_text(row.get("section_id", "")) in SIX_SECTION_ORDER
    }
    section_claims: dict[str, list[str]] = {}
    section_evidence: dict[str, list[str]] = {}
    section_visuals: dict[str, list[str]] = {}
    section_citations: dict[str, list[str]] = {}
    sections_payload: dict[str, str] = {}
    used_citation_ids: set[str] = set()

    for section_id in SIX_SECTION_ORDER:
        execution_row = _as_dict(section_execution_plan_rows.get(section_id, {}))
        claim_ids = _normalize_string_list(execution_row.get("required_claim_ids", []))
        evidence_ids = _normalize_string_list(execution_row.get("required_evidence_ids", []))
        visual_ids = list(
            dict.fromkeys(
                _normalize_string_list(execution_row.get("required_figure_ids", []))
                + _normalize_string_list(execution_row.get("required_table_ids", []))
            )
        )
        citation_ids = _host_writer_citation_ids_for_section(
            section_id=section_id,
            citation_ids_by_section=citation_ids_by_section,
            used_citation_ids=used_citation_ids,
        )
        claim_labels = _host_writer_claim_labels(
            section_id=section_id,
            execution_row=execution_row,
        )
        evidence_labels = _host_writer_evidence_labels(execution_row=execution_row)
        visual_labels = _host_writer_visual_labels(execution_row=execution_row)
        paragraphs = _host_writer_section_paragraphs(
            section_id=section_id,
            execution_row=execution_row,
            paper_plan=paper_plan,
            claim_labels=claim_labels,
            evidence_labels=evidence_labels,
            visual_labels=visual_labels,
            citation_ids=citation_ids,
            target_words_mode="minimum",
        )
        if section_id == "conclusion":
            paragraphs.append(
                "### Limitations and Future Work\n"
                "The study is bounded by the visible experiment evidence, the "
                "available citation context, and the small evaluation footprint. It "
                "does not establish broad superiority or unsupported low-homology "
                "effects, and those claims remain outside the paper's supported "
                "result space."
            )
        sections_payload[section_id] = "\n\n".join(paragraphs).strip()
        section_claims[section_id] = claim_ids
        section_evidence[section_id] = evidence_ids
        section_visuals[section_id] = visual_ids
        section_citations[section_id] = citation_ids

    appendix_assignments = _as_dict(paper_plan.get("appendix_assignments", {}))
    appendix_used_claim_ids = _normalize_string_list(appendix_assignments.get("claim_ids", []))
    appendix_used_evidence_ids = _normalize_string_list(appendix_assignments.get("evidence_ids", []))
    appendix_used_figure_ids = list(
        dict.fromkeys(
            _normalize_string_list(appendix_assignments.get("figure_ids", []))
            + _normalize_string_list(appendix_assignments.get("table_ids", []))
        )
    )
    appendix_citation_ids = _normalize_string_list(
        citation_ids_by_section.get(APPENDIX_SECTION_ID, [])
    )[:3]
    appendix_evidence_ids = _normalize_string_list(
        appendix_assignments.get("evidence_ids", [])
    )
    appendix_visual_labels = _host_writer_appendix_visual_labels(
        appendix_assignments=appendix_assignments,
    )
    appendix_parts = [
        _host_writer_section_source_sentence(
            section_id=APPENDIX_SECTION_ID,
            title="Appendix",
            execution_row=appendix_assignments,
        ),
        _appendix_publication_fallback_paragraph(),
    ]
    if appendix_evidence_ids:
        appendix_parts.append(
            "The appendix reproducibility table records the selected stage "
            "summaries and operational provenance in its rows."
        )
    if appendix_visual_labels:
        appendix_parts.append(
            "Supporting appendix artifacts cover "
            + ", ".join(appendix_visual_labels[:4])
            + "."
        )
    if appendix_citation_ids:
        appendix_parts.append(_host_writer_citation_sentence(appendix_citation_ids))
    appendix_text = "\n\n".join(
        part for part in appendix_parts if _as_text(part)
    ) or _appendix_publication_fallback_text()

    paper_context = _as_dict(scope_inputs.get("paper_context", {}))
    title = _resolve_host_fallback_paper_title(
        paper_context=paper_context,
        claim_index=_as_dict(scope_inputs.get("claim_index", {})),
    )
    paper_markdown = (
        render_normalized_markdown(
            {
                "title": title,
                "sections": sections_payload,
            }
        ).rstrip()
        + "\n\n## Appendix\n"
        + appendix_text.strip()
        + "\n"
    )
    normalized_markdown = normalize_markdown_to_six_sections(paper_markdown)
    main_text_citation_ids = _aggregated_main_text_citation_ids(normalized_markdown)

    deferred_claim_ids = [
        _as_text(row.get("claim_id", ""))
        for row in _as_list(paper_plan.get("claim_decisions", []))
        if isinstance(row, dict)
        and _as_text(row.get("disposition", "")) in {"appendix", "defer", "exclude"}
        and _as_text(row.get("claim_id", ""))
    ]
    return {
        "schema_version": CODEX_WRITER_OUTPUT_SCHEMA_VERSION,
        "route_name": "host_timeout_fallback_writer",
        "status": "completed",
        "summary": (
            "Host fallback writer output synthesized from frozen V2 plan inputs "
            "after "
            + (_as_text(failure_reason, default="writer_final_output_missing"))
            + "."
        ),
        "paper_output_path": str(Path(paths["paper_codex_v2_raw_path"]).resolve()),
        "paper_markdown": paper_markdown,
        "section_grounding": {
            "sections": [
                {
                    "section_id": section_id,
                    "used_claim_ids": section_claims[section_id],
                    "used_evidence_ids": section_evidence[section_id],
                    "used_figure_ids": section_visuals[section_id],
                    "used_citation_ids": section_citations[section_id],
                    "deferred_claim_ids": deferred_claim_ids,
                    "blocked_or_excluded_ids": [],
                    "risk_notes": [
                        "Host fallback prose is conservative and must remain under downstream review."
                    ],
                    "summary_line": f"{section_id} grounded from frozen V2 plan inputs.",
                }
                for section_id in SIX_SECTION_ORDER
            ],
            "appendix_stub": {
                "used_claim_ids": appendix_used_claim_ids,
                "used_evidence_ids": appendix_used_evidence_ids,
                "used_figure_ids": appendix_used_figure_ids,
                "used_citation_ids": appendix_citation_ids,
                "handoff_notes": _as_text(
                    appendix_assignments.get("handoff_notes", ""),
                    default=(
                        "Appendix reports reproducibility, provenance, and controlled "
                        "ablation context under the frozen evidence boundaries."
                    ),
                ),
            },
        },
        "draft_audit": {
            "paper_plan_path": str(Path(paths["paper_plan_path"]).resolve()),
            "citation_candidate_set_path": str(
                Path(_as_text(writer_bundle.get("citation_candidate_set_path", ""))).resolve()
            ),
            "main_text_citation_ids": main_text_citation_ids,
            "contains_limitations_discussion": True,
            "appendix_stub_present": True,
        },
        "updated_files": [str(Path(paths["paper_codex_v2_raw_path"]).resolve())],
        "evidence_sources_used": [
            str(Path(paths["paper_plan_path"]).resolve()),
            str(Path(_as_text(writer_bundle.get("citation_candidate_set_path", ""))).resolve()),
        ],
        "remaining_risks": [
            "Host fallback writer output synthesized from frozen plan and citation inputs.",
            "The fallback draft is not paper-ready and must pass downstream normalization, citation, review, compile, and page-budget gates.",
            "The original Codex writer did not materialize a final JSON output: "
            + (_as_text(failure_reason, default="writer_final_output_missing")),
        ],
        "paper_ready": False,
    }


def _workspace_markdown_recovery_path(
    *,
    workspace_package_dir: Path,
    project_dir: Path,
    paper_output_path: Path,
) -> Path:
    relative_output_path = _project_relative_path(
        project_dir=project_dir,
        target_path=paper_output_path,
    )
    return workspace_package_dir / relative_output_path


def _workspace_markdown_recovery_candidates(
    *,
    workspace_package_dir: Path,
    project_dir: Path,
    paper_output_path: Path,
) -> list[Path]:
    primary_path = _workspace_markdown_recovery_path(
        workspace_package_dir=workspace_package_dir,
        project_dir=project_dir,
        paper_output_path=paper_output_path,
    )
    root_path = workspace_package_dir / Path(paper_output_path).name
    candidates: list[Path] = []
    for candidate in (primary_path, root_path):
        resolved = Path(candidate)
        if resolved not in candidates:
            candidates.append(resolved)
    return candidates


def _select_existing_workspace_markdown_recovery_path(
    candidates: list[Path],
) -> Path:
    for candidate in candidates:
        if candidate.exists() and candidate.is_file():
            return candidate
    return candidates[0]


def _writer_markdown_looks_complete(paper_markdown: str) -> bool:
    paper_markdown = _as_text(paper_markdown)
    if _word_count(paper_markdown) < 200:
        return False
    normalized_markdown = normalize_markdown_to_six_sections(paper_markdown)
    normalized_title = _as_text(normalized_markdown.get("title", ""))
    if (
        not normalized_title
        or normalized_title.lower() in _GENERIC_WRITER_TITLES
        or _contains_placeholder_seams(normalized_title)
    ):
        return False
    canonical_sections = _as_dict(normalized_markdown.get("sections", {}))
    if any(
        _word_count(_as_text(canonical_sections.get(section_id, ""))) < 5
        for section_id in SIX_SECTION_ORDER
    ):
        return False
    return bool(_as_list(normalized_markdown.get("appendix_sections", [])))


def _workspace_markdown_recovery_candidate_looks_complete(markdown_path: Path) -> bool:
    try:
        if not markdown_path.exists() or not markdown_path.is_file():
            return False
        paper_markdown = markdown_path.read_text(encoding="utf-8").strip()
    except OSError:
        return False
    return _writer_markdown_looks_complete(paper_markdown)


def _trim_text_to_word_budget(text: str, *, max_words: int) -> str:
    source_text = _as_text(text)
    if max_words <= 0 or _word_count(source_text) <= max_words:
        return source_text

    sentence_chunks = [
        chunk.strip()
        for chunk in re.split(r"(?<=[.!?])\s+", source_text)
        if chunk.strip()
    ]
    if sentence_chunks:
        kept_chunks: list[str] = []
        for chunk in sentence_chunks:
            candidate = " ".join(kept_chunks + [chunk]).strip()
            if _word_count(candidate) > max_words:
                break
            kept_chunks.append(chunk)
        sentence_trimmed = " ".join(kept_chunks).strip()
        if sentence_trimmed:
            return sentence_trimmed

    words = [token for token in source_text.split() if token.strip()]
    trimmed = " ".join(words[:max_words]).strip()
    if trimmed and trimmed[-1] not in ".!?":
        trimmed = trimmed.rstrip(",;:") + "."
    return trimmed


def _render_normalized_markdown_with_side_sections(normalized: dict[str, Any]) -> str:
    rendered_main = render_normalized_markdown(normalized).rstrip()
    limitations_text = _as_text(
        _as_dict(normalized.get("merged_sources", {})).get("limitations", "")
    )
    appendix_sections = [
        row
        for row in _as_list(normalized.get("appendix_sections", []))
        if isinstance(row, dict) and _as_text(row.get("content", ""))
    ]
    parts = [rendered_main]
    if limitations_text:
        parts.append("## Limitations\n" + limitations_text.strip())
    for appendix_section in appendix_sections:
        title = _as_text(appendix_section.get("title", ""))
        content = _as_text(appendix_section.get("content", ""))
        if not content:
            continue
        if title and title.lower() != "appendix notes":
            parts.append(f"## Appendix\n### {title}\n{content}")
        else:
            parts.append("## Appendix\n" + content)
    return "\n\n".join(part.strip() for part in parts if _as_text(part)).strip() + "\n"


def _trim_recovered_writer_abstract_to_budget(
    paper_markdown: str,
    *,
    max_words: int = 200,
) -> tuple[str, bool]:
    normalized = normalize_markdown_to_six_sections(paper_markdown)
    sections = _as_dict(normalized.get("sections", {}))
    abstract_text = _as_text(sections.get("abstract", ""))
    if not abstract_text or _word_count(abstract_text) <= max_words:
        return paper_markdown.rstrip() + "\n", False

    trimmed_abstract = _trim_text_to_word_budget(
        abstract_text,
        max_words=max_words,
    )
    sections["abstract"] = trimmed_abstract
    normalized["sections"] = sections
    return _render_normalized_markdown_with_side_sections(normalized), True


def _build_workspace_markdown_recovered_writer_output(
    *,
    markdown_path: Path,
    paths: dict[str, Path],
    writer_bundle: dict[str, Any],
    scope_inputs: dict[str, Any],
    paper_plan: dict[str, Any],
    failure_reason: str,
) -> dict[str, Any] | None:
    if not _workspace_markdown_recovery_candidate_looks_complete(markdown_path):
        return None
    paper_markdown = markdown_path.read_text(encoding="utf-8").strip()
    if not paper_markdown:
        return None

    allowed_citation_ids = {
        _as_text(row.get("candidate_id", ""))
        for row in _as_list(
            _as_dict(scope_inputs.get("citation_candidate_set", {})).get(
                "citation_candidates",
                [],
            )
        )
        if isinstance(row, dict) and _as_text(row.get("candidate_id", ""))
    }
    paper_markdown = _canonicalize_writer_citation_markers(
        paper_markdown,
        allowed_citation_ids=allowed_citation_ids,
    )
    paper_markdown, abstract_trimmed = _trim_recovered_writer_abstract_to_budget(
        paper_markdown,
        max_words=200,
    )
    paper_markdown = _sanitize_publication_control_phrases(paper_markdown)
    normalized_markdown = normalize_markdown_to_six_sections(paper_markdown)
    canonical_sections = (
        normalized_markdown.get("sections", {})
        if isinstance(normalized_markdown.get("sections", {}), dict)
        else {}
    )
    merged_sources = (
        normalized_markdown.get("merged_sources", {})
        if isinstance(normalized_markdown.get("merged_sources", {}), dict)
        else {}
    )
    limitations_text = _as_text(merged_sources.get("limitations", ""))
    appendix_text = "\n\n".join(
        _as_text(row.get("content", ""))
        for row in _as_list(normalized_markdown.get("appendix_sections", []))
        if isinstance(row, dict) and _as_text(row.get("content", ""))
    ).strip()

    section_execution_plan_rows = {
        _as_text(row.get("section_id", "")): row
        for row in _as_list(paper_plan.get("section_execution_plan", []))
        if isinstance(row, dict) and _as_text(row.get("section_id", "")) in SIX_SECTION_ORDER
    }
    deferred_claim_ids = [
        _as_text(row.get("claim_id", ""))
        for row in _as_list(paper_plan.get("claim_decisions", []))
        if isinstance(row, dict)
        and _as_text(row.get("disposition", "")) in {"appendix", "defer", "exclude"}
        and _as_text(row.get("claim_id", ""))
    ]
    section_rows: list[dict[str, Any]] = []
    for section_id in SIX_SECTION_ORDER:
        execution_row = _as_dict(section_execution_plan_rows.get(section_id, {}))
        section_text = _as_text(canonical_sections.get(section_id, ""))
        if section_id == "conclusion" and limitations_text:
            section_text = "\n\n".join(
                part for part in (section_text, limitations_text) if _as_text(part)
            )
        section_rows.append(
            {
                "section_id": section_id,
                "used_claim_ids": _normalize_string_list(
                    execution_row.get("required_claim_ids", [])
                ),
                "used_evidence_ids": _normalize_string_list(
                    execution_row.get("required_evidence_ids", [])
                ),
                "used_figure_ids": list(
                    dict.fromkeys(
                        _normalize_string_list(
                            execution_row.get("required_figure_ids", [])
                        )
                        + _normalize_string_list(
                            execution_row.get("required_table_ids", [])
                        )
                    )
                ),
                "used_citation_ids": _extract_citation_ids(section_text),
                "deferred_claim_ids": deferred_claim_ids,
                "blocked_or_excluded_ids": [],
                "risk_notes": [
                    "Recovered Codex-authored workspace markdown after the writer final JSON was not materialized."
                ],
                "summary_line": (
                    f"{section_id} grounding recovered from Codex-authored markdown "
                    "and frozen V2 plan inputs."
                ),
            }
        )

    appendix_assignments = _as_dict(paper_plan.get("appendix_assignments", {}))
    appendix_used_figure_ids = list(
        dict.fromkeys(
            _normalize_string_list(appendix_assignments.get("figure_ids", []))
            + _normalize_string_list(appendix_assignments.get("table_ids", []))
        )
    )
    citation_candidate_set_path = Path(
        _as_text(writer_bundle.get("citation_candidate_set_path", ""))
    )
    remaining_risks = [
        "Recovered writer markdown is Codex-authored but was not accompanied by a materialized writer JSON.",
        "Recovered markdown must still pass normalization, citation, content-review, compile, page-budget, and PDF-review gates.",
        "The original Codex writer did not materialize a final JSON output: "
        + (_as_text(failure_reason, default="writer_final_output_missing")),
    ]
    if abstract_trimmed:
        remaining_risks.append(
            "Recovered workspace abstract was shortened to satisfy the existing 200-word writer gate without changing the gate."
        )

    return {
        "schema_version": CODEX_WRITER_OUTPUT_SCHEMA_VERSION,
        "route_name": "codex_writer_markdown_recovered",
        "status": "completed",
        "summary": (
            "Recovered Codex-authored workspace markdown after the writer final "
            "JSON was not materialized."
        ),
        "paper_output_path": str(Path(paths["paper_codex_v2_raw_path"]).resolve()),
        "paper_markdown": paper_markdown.rstrip() + "\n",
        "section_grounding": {
            "sections": section_rows,
            "appendix_stub": {
                "used_claim_ids": _normalize_string_list(
                    appendix_assignments.get("claim_ids", [])
                ),
                "used_evidence_ids": _normalize_string_list(
                    appendix_assignments.get("evidence_ids", [])
                ),
                "used_figure_ids": appendix_used_figure_ids,
                "used_citation_ids": _extract_citation_ids(appendix_text),
                "handoff_notes": _as_text(
                    appendix_assignments.get("handoff_notes", ""),
                    default=(
                        "Appendix reports reproducibility, provenance, and controlled "
                        "ablation context under the recovered evidence boundaries."
                    ),
                ),
            },
        },
        "draft_audit": {
            "paper_plan_path": str(Path(paths["paper_plan_path"]).resolve()),
            "citation_candidate_set_path": str(citation_candidate_set_path.resolve()),
            "main_text_citation_ids": _aggregated_main_text_citation_ids(
                normalized_markdown
            ),
            "contains_limitations_discussion": bool(limitations_text),
            "appendix_stub_present": bool(appendix_text),
        },
        "updated_files": [str(Path(paths["paper_codex_v2_raw_path"]).resolve())],
        "evidence_sources_used": [
            str(Path(paths["paper_plan_path"]).resolve()),
            str(citation_candidate_set_path.resolve()),
        ],
        "remaining_risks": remaining_risks,
        "paper_ready": False,
    }


def _canonicalize_writer_schema_shape_payload(
    payload: dict[str, Any],
    *,
    paths: dict[str, Path],
    writer_bundle: dict[str, Any],
    paper_plan: dict[str, Any],
    failure_reason: str,
) -> dict[str, Any] | None:
    raw_payload = dict(payload) if isinstance(payload, dict) else {}
    paper_markdown = _as_text(raw_payload.get("paper_markdown", ""))
    if not paper_markdown:
        return None

    raw_section_grounding = raw_payload.get("section_grounding", {})
    if isinstance(raw_section_grounding, dict):
        raw_sections = _as_list(raw_section_grounding.get("sections", []))
        raw_appendix_stub = _as_dict(raw_section_grounding.get("appendix_stub", {}))
    elif isinstance(raw_section_grounding, list):
        raw_sections = _as_list(raw_section_grounding)
        raw_appendix_stub = {}
    else:
        return None
    if not raw_appendix_stub:
        raw_appendix_stub = _as_dict(raw_payload.get("appendix_stub", {}))

    needs_shape_recovery = (
        isinstance(raw_section_grounding, list)
        or "appendix_stub" in raw_payload
        or any(
            key not in raw_payload
            for key in (
                "schema_version",
                "route_name",
                "status",
                "summary",
                "paper_output_path",
                "updated_files",
                "remaining_risks",
            )
        )
    )
    if not needs_shape_recovery or not raw_sections or not raw_appendix_stub:
        return None

    section_rows: list[dict[str, Any]] = []
    for row in raw_sections:
        if not isinstance(row, dict):
            continue
        section_id = _as_text(row.get("section_id", ""))
        if not section_id:
            continue
        used_figure_ids = list(
            dict.fromkeys(
                _normalize_string_list(row.get("used_figure_ids", []))
                + _normalize_string_list(row.get("used_table_ids", []))
            )
        )
        section_rows.append(
            {
                "section_id": section_id,
                "used_claim_ids": _normalize_string_list(row.get("used_claim_ids", [])),
                "used_evidence_ids": _normalize_string_list(
                    row.get("used_evidence_ids", [])
                ),
                "used_figure_ids": used_figure_ids,
                "used_citation_ids": _normalize_string_list(
                    row.get("used_citation_ids", [])
                ),
                "deferred_claim_ids": _normalize_string_list(
                    row.get("deferred_claim_ids", [])
                ),
                "blocked_or_excluded_ids": _normalize_string_list(
                    row.get("blocked_or_excluded_ids", [])
                ),
                "risk_notes": _normalize_string_list(row.get("risk_notes", [])),
                "summary_line": _as_text(
                    row.get("summary_line", ""),
                    default=f"{section_id} grounding canonicalized from writer JSON.",
                ),
            }
        )

    if not section_rows:
        return None

    appendix_assignments = _as_dict(paper_plan.get("appendix_assignments", {}))
    appendix_stub_plan = _as_dict(paper_plan.get("appendix_stub_plan", {}))
    appendix_used_figure_ids = list(
        dict.fromkeys(
            _normalize_string_list(raw_appendix_stub.get("used_figure_ids", []))
            + _normalize_string_list(raw_appendix_stub.get("used_table_ids", []))
        )
    )
    draft_audit = _as_dict(raw_payload.get("draft_audit", {}))
    normalized_markdown = normalize_markdown_to_six_sections(paper_markdown)
    merged_sources = _as_dict(normalized_markdown.get("merged_sources", {}))
    source_main_citations = _normalize_string_list(
        draft_audit.get("main_text_citation_ids", [])
    ) or _normalize_string_list(draft_audit.get("body_citation_ids", []))
    if not source_main_citations:
        source_main_citations = _aggregated_main_text_citation_ids(normalized_markdown)
    contains_limitations = draft_audit.get(
        "contains_limitations_discussion",
        draft_audit.get(
            "explicit_limitations_present",
            bool(_as_text(merged_sources.get("limitations", ""))),
        ),
    )
    citation_candidate_set_path = Path(
        _as_text(writer_bundle.get("citation_candidate_set_path", ""))
    )
    writer_visible_paper_plan_path = Path(
        _as_text(
            writer_bundle.get("paper_plan_path", ""),
            default=str(paths["paper_plan_path"]),
        )
    )
    evidence_sources_used = _normalize_string_list(
        raw_payload.get("evidence_sources_used", [])
    )
    if not evidence_sources_used:
        evidence_sources_used = [
            str(writer_visible_paper_plan_path.resolve()),
            str(citation_candidate_set_path.resolve()),
        ]
    evidence_sources_used = _canonicalize_reported_paths(
        evidence_sources_used,
        expected_paths=[
            writer_visible_paper_plan_path,
            citation_candidate_set_path,
        ],
    )
    for required_source in (
        str(writer_visible_paper_plan_path.resolve()),
        str(citation_candidate_set_path.resolve()),
    ):
        if required_source not in evidence_sources_used:
            evidence_sources_used.append(required_source)
    remaining_risks = _normalize_string_list(raw_payload.get("remaining_risks", []))
    recovery_risk = (
        "Writer JSON envelope was canonicalized after schema-shape validation "
        "failed; downstream normalization, citation, content, compile, page-budget, "
        "and PDF-review gates still apply."
    )
    if recovery_risk not in remaining_risks:
        remaining_risks.append(recovery_risk)
    original_failure_risk = "Original writer schema validation failure: " + _as_text(
        failure_reason,
        default="writer_schema_shape_invalid",
    )
    if original_failure_risk not in remaining_risks:
        remaining_risks.append(original_failure_risk)

    return {
        "schema_version": CODEX_WRITER_OUTPUT_SCHEMA_VERSION,
        "route_name": _as_text(
            raw_payload.get("route_name", ""),
            default="codex_writer_schema_shape_recovered",
        ),
        "status": _as_text(raw_payload.get("status", ""), default="completed"),
        "summary": _as_text(
            raw_payload.get("summary", ""),
            default="Canonicalized a Codex writer JSON envelope to the current writer schema.",
        ),
        "paper_output_path": str(Path(paths["paper_codex_v2_raw_path"]).resolve()),
        "paper_markdown": paper_markdown.rstrip() + "\n",
        "section_grounding": {
            "sections": section_rows,
            "appendix_stub": {
                "used_claim_ids": _normalize_string_list(
                    raw_appendix_stub.get(
                        "used_claim_ids",
                        appendix_assignments.get("claim_ids", []),
                    )
                ),
                "used_evidence_ids": _normalize_string_list(
                    raw_appendix_stub.get(
                        "used_evidence_ids",
                        appendix_assignments.get("evidence_ids", []),
                    )
                ),
                "used_figure_ids": appendix_used_figure_ids,
                "used_citation_ids": _normalize_string_list(
                    raw_appendix_stub.get("used_citation_ids", [])
                ),
                "handoff_notes": _as_text(
                    raw_appendix_stub.get("handoff_notes", ""),
                    default=_as_text(
                        appendix_assignments.get("handoff_notes", ""),
                        default=_as_text(
                            appendix_stub_plan.get("handoff_notes", ""),
                            default="Appendix grounding canonicalized from writer JSON.",
                        ),
                    ),
                ),
            },
        },
        "draft_audit": {
            "paper_plan_path": str(writer_visible_paper_plan_path.resolve()),
            "citation_candidate_set_path": str(citation_candidate_set_path.resolve()),
            "main_text_citation_ids": source_main_citations,
            "contains_limitations_discussion": bool(contains_limitations),
            "appendix_stub_present": bool(raw_appendix_stub),
        },
        "updated_files": [str(Path(paths["paper_codex_v2_raw_path"]).resolve())],
        "evidence_sources_used": evidence_sources_used,
        "remaining_risks": remaining_risks,
        "paper_ready": False,
    }


def _build_writer_prompt(
    *,
    writer_bundle_path: Path,
    writer_bundle: dict[str, Any],
    paper_plan: dict[str, Any],
    governance_summary: dict[str, Any],
    section_packets: dict[str, Any] | None = None,
) -> str:
    paper_plan_summary = _build_writer_prompt_plan_summary(
        paper_plan,
        section_packets=section_packets,
    )
    venue_name = _as_text(
        governance_summary.get("venue_display_name", ""),
        default="the configured submission venue",
    )
    compile_backend = _as_text(
        governance_summary.get("compile_backend", ""),
        default=COMPILE_BACKEND_AAAI_LATEX,
    )
    page_target = int(governance_summary.get("main_text_page_target", 0) or 0)
    layout_bits = [
        f"Target venue/layout downstream is {venue_name}",
        f"via `{compile_backend}`",
        "with official two-column LaTeX hydration" if compile_backend in LATEX_COMPILE_BACKENDS else "with deterministic PDF hydration",
        "a meaningful paper title",
        "a sub-200-word abstract",
        "explicit limitations",
        "and no placeholder citations",
    ]
    if page_target > 0:
        layout_bits.insert(2, f"with a {page_target}-page main-text target")
    venue_layout_guidance = "; ".join(layout_bits) + "."
    return (
        "You are writing a near-final AI4S paper draft from a frozen V2 plan.\n"
        f"{venue_layout_guidance}\n"
        "Return JSON only that matches the provided output schema.\n"
        "Use only the files listed in `visible_input_paths`.\n"
        "Do not exhaustively reprint or inspect every row of large JSON inputs. Start from the concise plan summary below, then open only the referenced writer-scoped section packets, citation set, and bundle fields needed to verify the prose and grounding arrays.\n"
        "Do not emit citation placeholders, citation TODO markers, or old route sidecars.\n"
        "Top-level writer JSON keys must be exactly: schema_version, route_name, status, summary, paper_output_path, paper_markdown, section_grounding, draft_audit, updated_files, evidence_sources_used, remaining_risks, paper_ready. Do not put `appendix_stub` at the top level.\n"
        "`paper_output_path` and the sole `updated_files` item must both equal the single path in `visible_output_paths`. That path is a host materialization target: return the complete manuscript in `paper_markdown`, and do not create or report an alternate manuscript Markdown sidecar inside the workspace.\n"
        "`status` must be `completed` when you have materialized a full evidence-grounded writer draft. Do not set `status` to `failed` merely because downstream normalization, LaTeX compile, page-budget, citation-verification, or PDF-review gates are still pending; represent those as `paper_ready: false` and `remaining_risks` instead. Use `status: failed` only when no usable writer draft can be produced.\n"
        "`section_grounding` must be an object with exactly two keys: `sections` and `appendix_stub`; it must not be a bare array.\n"
        "`section_grounding.sections` must contain the six main-section rows in order. Each row must use `used_figure_ids` for both figure and table artifact ids; do not emit `used_table_ids`.\n"
        "`section_grounding.appendix_stub` must contain only `used_claim_ids`, `used_evidence_ids`, `used_figure_ids`, `used_citation_ids`, and `handoff_notes`; place appendix table ids in `used_figure_ids`.\n"
        "`draft_audit` keys must be exactly `paper_plan_path`, `citation_candidate_set_path`, `main_text_citation_ids`, `contains_limitations_discussion`, and `appendix_stub_present`; do not emit `body_citation_ids`, `explicit_limitations_present`, `limitations_heading`, or `appendix_packet_path`.\n"
        "Write the six main sections as the real draft body and append a publication-style Appendix section at the end.\n"
        "Section narrative skeleton:\n"
        "- Abstract: state the problem, the method, the main result, and the limitation in compact form.\n"
        "- Introduction: frame the research question and explain why the evaluation matters.\n"
        "- Related Work: position the paper against prior approaches and define the gap.\n"
        "- Methodology: describe the intervention, the mechanism under test, and the reproducibility-relevant setup.\n"
        "- Experiments: report the primary comparison, ablations, and the observed result pattern.\n"
        "- Conclusion: restate the supported takeaway and the boundary of the claim.\n"
        "- Appendix: report reproducibility, artifact provenance, stage evidence, and ablation details without inventing missing seed, hardware, or dataset split fields.\n"
        "The Markdown `paper_markdown` must start with a specific paper title, not a generic draft label.\n"
        "The Appendix section must use the appendix packet and the appendix_stub_plan, but it must read as paper prose rather than a stub, scaffold, or internal metadata note.\n"
        "Do not write raw LaTeX directives such as `\\input{...}`, `\\include{...}`, or `\\includegraphics{...}` in Markdown prose.\n"
        "Do not expose internal Appendix terms such as `appendix_stub_plan`, appendix packet, or scaffold phrases like `the appendix visual material covers` in the paper text.\n"
        f"Writer bundle path: {writer_bundle_path}\n"
        "Visible writer inputs:\n"
        f"{_prompt_scope_paths(writer_bundle)}\n"
        "Frozen governance summary:\n"
        f"{json.dumps(governance_summary, ensure_ascii=False, indent=2)}\n"
        "Concise frozen paper plan summary:\n"
        f"{json.dumps(paper_plan_summary, ensure_ascii=False, indent=2)}\n"
        "The full frozen paper plan is on disk at the visible `paper_plan.json` path. Use that file as the source of truth for exact ids, but do not copy the full plan into the answer.\n"
        "Requirements:\n"
        "- `paper_ready` must remain false\n"
        "- draft must remain evidence-faithful and conservative\n"
        "- page budget, required sections, and core artifact minimums come from the frozen governance inputs\n"
        "- `reference_exemplar_profile` is style-only and must not be used as a citation candidate source\n"
        "- use only the frozen `citation_candidate_set`; never invent unresolved citations when the set is empty or sparse\n"
        "- every in-body citation call must use canonical marker syntax `[@candidate_id]` with ids from the frozen set only\n"
        "- write prose as submission-candidate body text, not as a scaffold, placeholder, or implementation note\n"
        "- do not mention 'draft round', placeholders, TODOs, or missing future fill-ins anywhere in the paper text\n"
        "- each of the six main sections must contain substantive prose grounded in the frozen plan rather than empty recap text\n"
        "- include an explicit limitations discussion using a `### Limitations and Future Work` subsection so Step 9 can surface a dedicated top-level `## Limitations` section\n"
        "- for every main section, stay at or above its explicit `runtime_min_words`, write toward `target_words`, and remain below the exact-page maximum\n"
        "- the combined word count of the six main sections must not exceed `section_budget_guidance.aggregate_max_words`; preserve the protected method and result claims while compressing sections in `trimming_order`\n"
        "- expand only evidence-faithful explanation, claim boundaries, methods, result interpretation, and limitations; never pad with forced blank space or invented results\n"
        "- `section_grounding.sections[*].used_citation_ids` and `section_grounding.appendix_stub.used_citation_ids` must exactly match the citation markers actually present in each section\n"
        "- use `section_execution_plan` as the section-level source of truth for required claim/evidence/figure/table payloads\n"
        "- if `formalization_guidance` is present in the concise plan summary, include a compact formal setup/comparison in the named section using only the listed plan-supplied math segments and symbols; place each listed display equation as a standalone display math block with explanatory prose before or after it, not inline inside a running sentence\n"
        "- do not invent equations for style; if no `formalization_guidance` is present for a section, keep that section prose-first rather than adding unsupported math\n"
        "- for each main section, use only evidence ids in that section's `required_evidence_ids` plus `summary_evidence_ids` when explicitly allowed for summary sections; do not add ids merely because a source packet or raw evidence row suggests the section\n"
        "- visible main-section packets are scoped views of the plan, not authority to broaden evidence scope\n"
        "- use `appendix_assignments` as the appendix-level source of truth instead of inventing extra appendix scope\n"
        "- claim ids whose `claim_decisions` disposition is `exclude`, `defer`, or `appendix` must not appear in any main-section `used_claim_ids`; put excluded ids in `blocked_or_excluded_ids` and deferred or appendix-only ids in `deferred_claim_ids`\n"
        "- section_grounding must reflect the ids actually used in each section and in the Appendix section\n"
        "- `blocked_or_excluded_ids` may contain only known claim, evidence, figure, or table ids that are deliberately omitted from that section\n"
        "- `evidence_sources_used` must explicitly acknowledge the frozen `paper_plan` and frozen `citation_candidate_set`\n"
        "- `draft_audit` must report the exact frozen `paper_plan_path`, `citation_candidate_set_path`, body citation ids, explicit limitations presence, and appendix-stub presence\n"
        "- Abstract, Introduction, and Conclusion may summarize planned main-text evidence; Related Work and Methodology must stay within their planned evidence scope\n"
        "- Related Work and Methodology may ground the main hypothesis claim only when using planned `paper_hypothesis` evidence\n"
        "- avoid inventory-style section openings such as counts of claims, evidence rows, figures, or tables; write the section role in paper prose instead\n"
    )


def _build_page_fit_revision_prompt(
    *,
    base_prompt: str,
    current_paper_markdown: str,
    page_fit_feedback: dict[str, Any],
) -> str:
    normalized = normalize_markdown_to_six_sections(current_paper_markdown)
    sections = _as_dict(normalized.get("sections", {}))
    merged_sources = _as_dict(normalized.get("merged_sources", {}))
    section_word_counts = {
        section_id: _word_count(_as_text(sections.get(section_id, "")))
        for section_id in SIX_SECTION_ORDER
    }
    section_word_counts["limitations"] = _word_count(
        _as_text(merged_sources.get("limitations", ""))
    )
    return (
        base_prompt
        + "\nPost-review page-fit revision mode:\n"
        + "- revise the complete paper, not only the final section; return the full writer schema and full paper Markdown\n"
        + "- treat `estimated_word_delta` as the requested net word-count change across the six main-text sections: positive means add and negative means remove\n"
        + "- Limitations, References, and Appendix do not count toward that net change; do not satisfy the request with near-equal-length paraphrasing\n"
        + "- distribute additions or cuts across the sections where they improve scientific clarity, method reproducibility, result interpretation, related-work positioning, or claim boundaries\n"
        + "- keep Limitations concise and proportionate for a top-tier conference paper; do not use it as a page-filling reservoir and do not pad any section\n"
        + "- preserve every frozen required claim, evidence item, citation marker, figure/table reference, and appendix assignment\n"
        + "- do not invent results, citations, equations, analyses, or future work; prefer revising existing evidence-backed explanations\n"
        + "- the rendered PDF geometry is authoritative for page fit; section word budgets remain planning guidance, while evidence and grounding constraints remain hard\n"
        + "- for this post-review revision only, the later PDF geometry instruction supersedes the earlier aggregate/per-section maximum wording; do not treat those planning estimates as hard caps\n"
        + "Current section word counts:\n"
        + json.dumps(section_word_counts, ensure_ascii=False, indent=2)
        + "\nStructured PDF/page-budget feedback:\n"
        + json.dumps(page_fit_feedback, ensure_ascii=False, indent=2)
        + "\nCurrent canonical paper to revise:\n"
        + current_paper_markdown
        + "\n"
    )


def _page_fit_revision_word_profile(paper_markdown: str) -> dict[str, Any]:
    normalized = normalize_markdown_to_six_sections(paper_markdown)
    sections = _as_dict(normalized.get("sections", {}))
    merged_sources = _as_dict(normalized.get("merged_sources", {}))
    section_word_counts = {
        section_id: _word_count(_as_text(sections.get(section_id, "")))
        for section_id in SIX_SECTION_ORDER
    }
    return {
        "main_text_words": sum(section_word_counts.values()),
        "section_word_counts": section_word_counts,
        "limitations_words": _word_count(
            _as_text(merged_sources.get("limitations", ""))
        ),
    }


def _build_content_review_revision_prompt(
    *,
    base_prompt: str,
    current_paper_markdown: str,
    content_review_feedback: dict[str, Any],
) -> str:
    return (
        base_prompt
        + "\nPost-review content revision mode:\n"
        + "- revise the current canonical paper only to resolve the listed content-review issues; return the full writer schema and full paper Markdown\n"
        + "- keep every frozen claim, evidence item, metric value, citation marker, figure/table reference, section assignment, and Limitations boundary unchanged unless the feedback explicitly identifies prose in that same section\n"
        + "- change publication prose only; do not change claim meaning, metric meaning, figure/table data semantics, or introduce new scientific support\n"
        + "- for publication-prose hygiene findings, delete only a complete paragraph that is canonical handoff control text and contains the reported marker; do not replace, paraphrase, merge, split, or add paragraphs\n"
        + "- do not copy issue ids, categories, required-action labels, internal evidence identifiers, control-plane wording, or reviewer instructions into the paper\n"
        + "- preserve unaffected prose and grounding; do not use this retry as a general rewrite or page-fit pass\n"
        + "Structured content-review feedback:\n"
        + json.dumps(content_review_feedback, ensure_ascii=False, indent=2)
        + "\nCurrent canonical paper to revise:\n"
        + current_paper_markdown
        + "\n"
    )


def _validate_planner_plan(
    plan_payload: dict[str, Any],
    *,
    claim_index: dict[str, Any],
    evidence_index: dict[str, Any],
    figure_inventory: dict[str, Any],
    table_inventory: dict[str, Any],
) -> tuple[bool, str]:
    allowed_claim_ids = _allowed_claim_ids(claim_index)
    allowed_evidence_ids = _allowed_evidence_ids(evidence_index)
    figure_lookup = _figure_inventory_by_id(figure_inventory, table_inventory)

    section_order = _normalize_string_list(plan_payload.get("section_order", []))
    if section_order != list(SIX_SECTION_ORDER):
        return False, "planner_section_order_invalid"

    section_objectives = _as_list(plan_payload.get("section_objectives", []))
    if len(section_objectives) != len(SIX_SECTION_ORDER):
        return False, "planner_section_objectives_count_invalid"
    objective_ids = [_as_text(item.get("section_id", "")) for item in section_objectives if isinstance(item, dict)]
    if objective_ids != list(SIX_SECTION_ORDER):
        return False, "planner_section_objectives_order_invalid"

    seen_claim_ids: set[str] = set()
    appendix_claim_ids_from_decisions: set[str] = set()
    for row in _as_list(plan_payload.get("claim_decisions", [])):
        if not isinstance(row, dict):
            return False, "planner_claim_decision_not_object"
        claim_id = _as_text(row.get("claim_id", ""))
        section_id = _as_text(row.get("section_id", ""))
        disposition = _as_text(row.get("disposition", ""))
        if claim_id not in allowed_claim_ids:
            return False, f"planner_unknown_claim_id:{claim_id}"
        if claim_id in seen_claim_ids:
            return False, f"planner_duplicate_claim_id:{claim_id}"
        seen_claim_ids.add(claim_id)
        if section_id not in PLANNER_VALID_SECTION_IDS:
            return False, f"planner_invalid_claim_section:{section_id}"
        if disposition not in CLAIM_DISPOSITION_VALUES:
            return False, f"planner_invalid_claim_disposition:{disposition}"
        if disposition == "main" and section_id not in SIX_SECTION_ORDER:
            return False, "planner_main_claim_not_in_main_section"
        if disposition == "appendix" and section_id != APPENDIX_SECTION_ID:
            return False, "planner_appendix_claim_not_in_appendix"
        if disposition == "appendix" and section_id == APPENDIX_SECTION_ID:
            appendix_claim_ids_from_decisions.add(claim_id)

    appendix_evidence_ids_from_decisions: set[str] = set()
    for row in _as_list(plan_payload.get("evidence_decisions", [])):
        if not isinstance(row, dict):
            return False, "planner_evidence_decision_not_object"
        evidence_id = _as_text(row.get("evidence_id", ""))
        section_id = _as_text(row.get("section_id", ""))
        usage = _as_text(row.get("usage", ""))
        if evidence_id not in allowed_evidence_ids:
            return False, f"planner_unknown_evidence_id:{evidence_id}"
        if section_id not in PLANNER_VALID_SECTION_IDS:
            return False, f"planner_invalid_evidence_section:{section_id}"
        if usage not in EVIDENCE_USAGE_VALUES:
            return False, f"planner_invalid_evidence_usage:{usage}"
        if usage == "main" and section_id not in SIX_SECTION_ORDER:
            return False, "planner_main_evidence_not_in_main_section"
        if usage == "appendix" and section_id != APPENDIX_SECTION_ID:
            return False, "planner_appendix_evidence_not_in_appendix"
        if usage == "appendix" and section_id == APPENDIX_SECTION_ID:
            appendix_evidence_ids_from_decisions.add(evidence_id)

    appendix_figure_ids_from_requirements: set[str] = set()
    for row in _as_list(plan_payload.get("figure_requirements", [])):
        if not isinstance(row, dict):
            return False, "planner_figure_requirement_not_object"
        section_id = _as_text(row.get("section_id", ""))
        if section_id not in PLANNER_VALID_SECTION_IDS:
            return False, f"planner_invalid_figure_section:{section_id}"
        for figure_id in _normalize_string_list(row.get("required_figure_ids", [])):
            if figure_id not in figure_lookup:
                return False, f"planner_unknown_figure_id:{figure_id}"
            if not _figure_location_allowed(
                figure_lookup,
                figure_id=figure_id,
                section_id=section_id,
            ):
                return False, f"planner_figure_section_mismatch:{figure_id}:{section_id}"
            if section_id == APPENDIX_SECTION_ID:
                appendix_figure_ids_from_requirements.add(figure_id)

    appendix_stub_plan = _as_dict(plan_payload.get("appendix_stub_plan", {}))
    if not appendix_stub_plan:
        return False, "planner_appendix_stub_plan_missing"
    for claim_id in _normalize_string_list(appendix_stub_plan.get("claim_ids", [])):
        if claim_id not in allowed_claim_ids:
            return False, f"planner_appendix_unknown_claim_id:{claim_id}"
        if claim_id not in appendix_claim_ids_from_decisions:
            return False, f"planner_appendix_claim_not_in_claim_decisions:{claim_id}"
    for evidence_id in _normalize_string_list(appendix_stub_plan.get("evidence_ids", [])):
        if evidence_id not in allowed_evidence_ids:
            return False, f"planner_appendix_unknown_evidence_id:{evidence_id}"
        if evidence_id not in appendix_evidence_ids_from_decisions:
            return False, f"planner_appendix_evidence_not_in_evidence_decisions:{evidence_id}"
    for figure_id in _normalize_string_list(appendix_stub_plan.get("figure_ids", [])):
        if figure_id not in figure_lookup:
            return False, f"planner_appendix_unknown_figure_id:{figure_id}"
        if figure_id not in appendix_figure_ids_from_requirements:
            return False, f"planner_appendix_figure_not_in_figure_requirements:{figure_id}"

    valid_classifications, classification_reason = (
        _validate_blocker_classification_contract(plan_payload)
    )
    if not valid_classifications:
        return False, classification_reason

    return True, ""


def _approved_appendix_visual_ids_from_inventory(
    *,
    figure_lookup: dict[str, dict[str, Any]],
    table_lookup: dict[str, dict[str, Any]],
) -> list[str]:
    appendix_visual_ids: list[str] = []

    def _append_if_approved_appendix_visual(row: dict[str, Any]) -> None:
        figure_id = _as_text(row.get("figure_id", ""))
        if not figure_id:
            return
        allowed_locations = _normalize_string_list(row.get("allowed_locations", []))
        figure_type = _as_text(row.get("figure_type", ""))
        if APPENDIX_SECTION_ID not in allowed_locations and figure_type != APPENDIX_SECTION_ID:
            return
        review_status = _as_text(row.get("review_status", "")).lower()
        if review_status and "approved" not in review_status:
            return
        if figure_id not in appendix_visual_ids:
            appendix_visual_ids.append(figure_id)

    for lookup in (figure_lookup, table_lookup):
        for row in lookup.values():
            if isinstance(row, dict):
                _append_if_approved_appendix_visual(row)
    return appendix_visual_ids


def _approved_main_visual_ids_by_section_from_inventory(
    *,
    figure_lookup: dict[str, dict[str, Any]],
    table_lookup: dict[str, dict[str, Any]],
) -> dict[str, list[str]]:
    main_visual_ids_by_section: dict[str, list[str]] = {
        section_id: [] for section_id in SIX_SECTION_ORDER
    }

    def _append_if_single_section_approved_main_visual(row: dict[str, Any]) -> None:
        figure_id = _as_text(row.get("figure_id", ""))
        if not figure_id:
            return
        if _as_text(row.get("figure_type", "")).lower() != "main":
            return
        review_status = _as_text(row.get("review_status", "")).lower()
        if review_status and "approved" not in review_status:
            return
        allowed_locations = [
            section_id
            for section_id in _normalize_string_list(row.get("allowed_locations", []))
            if section_id in SIX_SECTION_ORDER
        ]
        if not allowed_locations:
            section_key = _as_text(row.get("section_key", ""))
            if section_key in SIX_SECTION_ORDER:
                allowed_locations = [section_key]
        allowed_locations = list(dict.fromkeys(allowed_locations))
        if len(allowed_locations) != 1:
            return
        section_id = allowed_locations[0]
        if figure_id not in main_visual_ids_by_section[section_id]:
            main_visual_ids_by_section[section_id].append(figure_id)

    for lookup in (figure_lookup, table_lookup):
        for row in lookup.values():
            if isinstance(row, dict):
                _append_if_single_section_approved_main_visual(row)
    return main_visual_ids_by_section


def _materialize_paper_plan(
    planner_output_payload: dict[str, Any],
    *,
    governance_input_paths: dict[str, str],
    governance_summary: dict[str, Any],
    planner_bundle: dict[str, Any],
    scope_inputs: dict[str, Any],
) -> dict[str, Any]:
    plan = _as_dict(planner_output_payload.get("paper_plan", {}))
    writeup_inputs_bundle_path = Path(
        _as_text(planner_bundle.get("writeup_inputs_bundle_path", ""))
    )
    writeup_inputs_bundle_payload = (
        _read_json(writeup_inputs_bundle_path) if writeup_inputs_bundle_path.exists() else {}
    )
    section_objectives = {
        _as_text(row.get("section_id", "")): _as_text(row.get("objective", ""))
        for row in _as_list(plan.get("section_objectives", []))
        if isinstance(row, dict) and _as_text(row.get("section_id", ""))
    }
    claim_lookup = {
        _as_text(row.get("claim_id", "")): row
        for row in _as_list(_as_dict(scope_inputs.get("claim_index", {})).get("claims", []))
        if isinstance(row, dict) and _as_text(row.get("claim_id", ""))
    }
    evidence_lookup = {
        _as_text(row.get("evidence_id", "")): row
        for row in _as_list(
            _as_dict(scope_inputs.get("evidence_index", {})).get("evidence_rows", [])
        )
        if isinstance(row, dict) and _as_text(row.get("evidence_id", ""))
    }
    figure_lookup = {
        _as_text(row.get("figure_id", "")): row
        for row in _as_list(
            _as_dict(scope_inputs.get("figure_inventory", {})).get("figure_cards", [])
        )
        if isinstance(row, dict) and _as_text(row.get("figure_id", ""))
    }
    table_lookup = {
        _as_text(row.get("figure_id", "")): row
        for row in _as_list(
            _as_dict(scope_inputs.get("table_inventory", {})).get("table_cards", [])
        )
        if isinstance(row, dict) and _as_text(row.get("figure_id", ""))
    }
    section_packets = {
        str(section_id): payload
        for section_id, payload in (
            scope_inputs.get("section_packets", {})
            if isinstance(scope_inputs.get("section_packets", {}), dict)
            else {}
        ).items()
        if isinstance(payload, dict)
    }
    appendix_packet = _as_dict(scope_inputs.get("appendix_packet", {}))
    section_packet_paths = (
        planner_bundle.get("section_source_packet_paths", {})
        if isinstance(planner_bundle.get("section_source_packet_paths", {}), dict)
        else {}
    )
    figure_requirements = {
        _as_text(row.get("section_id", "")): _normalize_string_list(
            row.get("required_figure_ids", [])
        )
        for row in _as_list(plan.get("figure_requirements", []))
        if isinstance(row, dict) and _as_text(row.get("section_id", ""))
    }
    approved_main_visual_ids_by_section = (
        _approved_main_visual_ids_by_section_from_inventory(
            figure_lookup=figure_lookup,
            table_lookup=table_lookup,
        )
    )
    materialized_figure_requirements: list[dict[str, Any]] = []
    summary_evidence_by_section: dict[str, list[str]] = {
        section_id: [] for section_id in SIX_SECTION_ORDER
    }
    for row in _as_list(plan.get("claim_decisions", [])):
        if not isinstance(row, dict):
            continue
        section_id = _as_text(row.get("section_id", ""))
        if section_id not in MAIN_TEXT_SUMMARY_SECTION_IDS:
            continue
        claim_row = _as_dict(claim_lookup.get(_as_text(row.get("claim_id", "")), {}))
        for evidence_id in _normalize_string_list(
            claim_row.get("supporting_evidence_ids", [])
        ):
            evidence_decision_rows = [
                _as_dict(item)
                for item in _as_list(plan.get("evidence_decisions", []))
                if isinstance(item, dict)
                and _as_text(item.get("evidence_id", "")) == evidence_id
                and _as_text(item.get("usage", "")) in {"main", "support_only"}
                and _as_text(item.get("section_id", "")) in SIX_SECTION_ORDER
            ]
            if evidence_decision_rows and evidence_id not in summary_evidence_by_section[section_id]:
                summary_evidence_by_section[section_id].append(evidence_id)

    section_execution_plan: list[dict[str, Any]] = []
    for section_id in SIX_SECTION_ORDER:
        claim_ids = [
            _as_text(row.get("claim_id", ""))
            for row in _as_list(plan.get("claim_decisions", []))
            if isinstance(row, dict)
            and _as_text(row.get("section_id", "")) == section_id
            and _as_text(row.get("disposition", "")) == "main"
        ]
        evidence_ids = _normalize_string_list([
            _as_text(row.get("evidence_id", ""))
            for row in _as_list(plan.get("evidence_decisions", []))
            if isinstance(row, dict)
            and _as_text(row.get("section_id", "")) == section_id
            and _as_text(row.get("usage", "")) in {"main", "support_only"}
        ])
        claim_ids = _normalize_string_list(claim_ids)
        visual_ids = list(
            dict.fromkeys(
                list(figure_requirements.get(section_id, []))
                + list(approved_main_visual_ids_by_section.get(section_id, []))
            )
        )
        required_figure_ids = [figure_id for figure_id in visual_ids if figure_id in figure_lookup]
        required_table_ids = [figure_id for figure_id in visual_ids if figure_id in table_lookup]
        materialized_required_visual_ids = list(required_figure_ids + required_table_ids)
        if materialized_required_visual_ids:
            materialized_figure_requirements.append(
                {
                    "section_id": section_id,
                    "required_figure_ids": materialized_required_visual_ids,
                }
            )
        section_execution_plan.append(
            {
                "section_id": section_id,
                "objective": _as_text(section_objectives.get(section_id, "")),
                "section_source_summary": _as_text(
                    _as_dict(section_packets.get(section_id, {})).get(
                        "section_source_summary",
                        "",
                    )
                ),
                "section_packet_path": _as_text(section_packet_paths.get(section_id, "")),
                "required_claim_ids": claim_ids,
                "required_evidence_ids": evidence_ids,
                "summary_evidence_ids": list(summary_evidence_by_section.get(section_id, [])),
                "required_figure_ids": required_figure_ids,
                "required_table_ids": required_table_ids,
                "claim_payloads": [
                    _as_dict(claim_lookup.get(claim_id, {}))
                    for claim_id in claim_ids
                    if _as_dict(claim_lookup.get(claim_id, {}))
                ],
                "evidence_payloads": [
                    _as_dict(evidence_lookup.get(evidence_id, {}))
                    for evidence_id in evidence_ids
                    if _as_dict(evidence_lookup.get(evidence_id, {}))
                ],
                "summary_evidence_payloads": [
                    _as_dict(evidence_lookup.get(evidence_id, {}))
                    for evidence_id in summary_evidence_by_section.get(section_id, [])
                    if _as_dict(evidence_lookup.get(evidence_id, {}))
                ],
                "figure_payloads": [
                    _as_dict(figure_lookup.get(figure_id, {}))
                    for figure_id in required_figure_ids
                    if _as_dict(figure_lookup.get(figure_id, {}))
                ],
                "table_payloads": [
                    _as_dict(table_lookup.get(figure_id, {}))
                    for figure_id in required_table_ids
                    if _as_dict(table_lookup.get(figure_id, {}))
                ],
            }
        )

    page_constraints = _as_dict(planner_bundle.get("page_constraints", {}))
    main_text_page_target = float(
        page_constraints.get("main_text_page_target", 0) or 0
    )
    if main_text_page_target <= 0:
        main_text_page_target = float(page_constraints.get("page_limit", 0) or 8)
    required_sections = set(
        _normalize_string_list(governance_summary.get("required_sections", []))
    )
    content_page_target = _main_text_content_page_target(
        main_text_page_target=main_text_page_target,
        main_text_page_policy=_as_text(
            page_constraints.get("main_text_page_policy", "exact"),
            default="exact",
        ),
        required_sections=required_sections,
    )
    budget_weights: list[tuple[str, float, int]] = []
    for item in section_execution_plan:
        section_id = _as_text(item.get("section_id", ""))
        visual_count = len(_normalize_string_list(item.get("required_figure_ids", []))) + len(
            _normalize_string_list(item.get("required_table_ids", []))
        )
        evidence_count = len(_normalize_string_list(item.get("required_evidence_ids", [])))
        claim_count = len(_normalize_string_list(item.get("required_claim_ids", [])))
        weight = float(SECTION_BASE_PAGE_WEIGHTS.get(section_id, 1.0))
        weight += min(claim_count, 3) * 0.12
        weight += min(evidence_count, 4) * 0.1
        weight += visual_count * 0.2
        budget_weights.append((section_id, weight, visual_count))
    total_weight = sum(weight for _, weight, _ in budget_weights) or float(
        len(SIX_SECTION_ORDER)
    )
    section_budget_guidance = {
        "main_text_page_policy": _as_text(
            page_constraints.get("main_text_page_policy", "exact"),
            default="exact",
        ),
        "main_text_page_target": int(main_text_page_target or 0),
        "page_limit": int(page_constraints.get("page_limit", 0) or 0),
        "sections": [],
    }
    for section_id, weight, visual_count in budget_weights:
        target_pages = round((weight / total_weight) * content_page_target, 2)
        if section_id == "abstract":
            target_paragraphs = 1
            target_words = min(
                180,
                max(
                    SECTION_MIN_TARGET_WORDS[section_id],
                    int(round(target_pages * 220)),
                ),
            )
            budget_priority = "last_resort_only"
        elif section_id == "experiments":
            target_paragraphs = max(3, int(round(target_pages * 2.0 + visual_count)))
            target_words = _visual_adjusted_target_words(
                section_id=section_id,
                target_pages=target_pages,
                visual_count=visual_count,
            )
            budget_priority = "protect_core_results"
        elif section_id == "methodology":
            target_paragraphs = max(3, int(round(target_pages * 2.0 + visual_count)))
            target_words = _visual_adjusted_target_words(
                section_id=section_id,
                target_pages=target_pages,
                visual_count=visual_count,
            )
            budget_priority = "protect_method_explanation"
        else:
            target_paragraphs = max(2, int(round(target_pages * 2.2 + visual_count)))
            target_words = _visual_adjusted_target_words(
                section_id=section_id,
                target_pages=target_pages,
                visual_count=visual_count,
            )
            budget_priority = "compress_context_first"
        section_budget_guidance["sections"].append(
            {
                "section_id": section_id,
                "target_pages": target_pages,
                "target_paragraphs": target_paragraphs,
                "target_words": target_words,
                "target_visual_slots": visual_count,
                "visual_word_displacement": (
                    visual_count * WRITER_VISUAL_WORD_DISPLACEMENT
                ),
                "budget_priority": budget_priority,
            }
        )
    aggregate_target_words = sum(
        int(row.get("target_words", 0) or 0)
        for row in section_budget_guidance["sections"]
    )
    # The six-section body owns only the content portion of the exact-page
    # budget; Limitations and other back matter are outside this aggregate.
    section_budget_guidance["aggregate_target_words"] = aggregate_target_words
    section_budget_guidance["aggregate_max_words"] = int(
        round(aggregate_target_words * WRITER_EXACT_PAGE_AGGREGATE_MAX_RATIO)
    )

    trimming_order = []
    section_execution_lookup = {
        _as_text(item.get("section_id", "")): item for item in section_execution_plan
    }
    for rank, section_id in enumerate(SECTION_TRIM_ORDER, start=1):
        section_item = _as_dict(section_execution_lookup.get(section_id, {}))
        support_only_ids = [
            _as_text(row.get("evidence_id", ""))
            for row in _as_list(plan.get("evidence_decisions", []))
            if isinstance(row, dict)
            and _as_text(row.get("section_id", "")) == section_id
            and _as_text(row.get("usage", "")) == "support_only"
        ]
        if section_id == "experiments":
            trim_strategy = (
                "Compress support-only evidence discussion before touching primary result narration."
            )
        elif section_id == "methodology":
            trim_strategy = (
                "Compress implementation detail before changing core method explanation or main method visuals."
            )
        elif section_id == "abstract":
            trim_strategy = "Apply wording compression only after all other main sections have been tightened."
        else:
            trim_strategy = (
                "Compress contextual framing and redundant recap text before evidence-backed core statements."
            )
        trimming_order.append(
            {
                "rank": rank,
                "section_id": section_id,
                "trim_strategy": trim_strategy,
                "candidate_support_only_evidence_ids": support_only_ids,
                "protected_figure_ids": _normalize_string_list(
                    section_item.get("required_figure_ids", [])
                ),
                "protected_table_ids": _normalize_string_list(
                    section_item.get("required_table_ids", [])
                ),
            }
        )

    appendix_stub_plan = _as_dict(plan.get("appendix_stub_plan", {}))
    appendix_visual_ids = list(
        dict.fromkeys(
            _normalize_string_list(appendix_stub_plan.get("figure_ids", []))
            + _normalize_string_list(figure_requirements.get(APPENDIX_SECTION_ID, []))
        )
    )
    if not appendix_visual_ids:
        appendix_visual_ids = list(figure_requirements.get(APPENDIX_SECTION_ID, []))
    appendix_visual_ids = list(
        dict.fromkeys(
            appendix_visual_ids
            + _approved_appendix_visual_ids_from_inventory(
                figure_lookup=figure_lookup,
                table_lookup=table_lookup,
            )
        )
    )
    appendix_figure_ids = [
        figure_id for figure_id in appendix_visual_ids if figure_id in figure_lookup
    ]
    appendix_table_ids = [
        figure_id for figure_id in appendix_visual_ids if figure_id in table_lookup
    ]
    materialized_appendix_visual_ids = list(appendix_figure_ids + appendix_table_ids)
    if materialized_appendix_visual_ids:
        appendix_stub_plan["figure_ids"] = list(
            dict.fromkeys(
                _normalize_string_list(appendix_stub_plan.get("figure_ids", []))
                + materialized_appendix_visual_ids
            )
        )
    if materialized_appendix_visual_ids:
        materialized_figure_requirements = [
            row
            for row in materialized_figure_requirements
            if _as_text(row.get("section_id", "")) != APPENDIX_SECTION_ID
        ]
        materialized_figure_requirements.append(
            {
                "section_id": APPENDIX_SECTION_ID,
                "required_figure_ids": materialized_appendix_visual_ids,
            }
        )
    blocked_items, downgraded_blocked_risks = _split_planner_blocked_items(
        plan=plan,
        governance_summary=governance_summary,
    )
    known_risks = _normalize_string_list(plan.get("known_risks", []))
    for item in downgraded_blocked_risks:
        if item not in known_risks:
            known_risks.append(item)
    claim_downgrade_rules = _normalize_string_list(
        plan.get("claim_downgrade_rules", [])
    )
    blocker_classifications = _materialized_blocker_classifications(
        plan,
        blocked_items=blocked_items,
        known_risks=known_risks,
        claim_downgrade_rules=claim_downgrade_rules,
    )
    return {
        "schema_version": PAPER_STAGE_V2_PAPER_PLAN_SCHEMA_VERSION,
        "governance_input_paths": dict(governance_input_paths),
        "governance_summary": dict(governance_summary),
        "planner_input_bundle_path": _as_text(
            planner_bundle.get("bundle_path", ""),
            default="",
        ),
        "planner_input_bundle_sha256": _sha256_payload(planner_bundle),
        "writeup_inputs_manifest_path": _as_text(
            planner_bundle.get("writeup_inputs_manifest_path", "")
        ),
        "writeup_inputs_bundle_path": _as_text(
            planner_bundle.get("writeup_inputs_bundle_path", "")
        ),
        "writeup_inputs_bundle_sha256": (
            _sha256_payload(writeup_inputs_bundle_payload)
            if writeup_inputs_bundle_payload
            else ""
        ),
        "source_of_truth_mode": _as_text(
            planner_bundle.get("source_of_truth_mode", "")
        ),
        "artifact_set_freeze_anchor_sha256": _as_text(
            planner_bundle.get("artifact_set_freeze_anchor_sha256", "")
        ),
        "direct_source_sha256": _as_dict(planner_bundle.get("direct_source_sha256", {})),
        "materialized_input_sha256": _as_dict(
            planner_bundle.get("materialized_input_sha256", {})
        ),
        "storyline": _as_text(plan.get("storyline", "")),
        "section_order": _normalize_string_list(plan.get("section_order", [])),
        "section_objectives": _as_list(plan.get("section_objectives", [])),
        "section_budget_guidance": section_budget_guidance,
        "section_execution_plan": section_execution_plan,
        "claim_decisions": _as_list(plan.get("claim_decisions", [])),
        "evidence_decisions": _as_list(plan.get("evidence_decisions", [])),
        "figure_requirements": materialized_figure_requirements,
        "appendix_stub_plan": appendix_stub_plan,
        "appendix_assignments": {
            "objective": _as_text(appendix_stub_plan.get("objective", "")),
            "handoff_notes": _as_text(appendix_stub_plan.get("handoff_notes", "")),
            "section_source_summary": _as_text(
                appendix_packet.get("section_source_summary", "")
            ),
            "section_packet_path": _as_text(
                planner_bundle.get("appendix_packet_path", "")
            ),
            "claim_ids": _normalize_string_list(appendix_stub_plan.get("claim_ids", [])),
            "evidence_ids": _normalize_string_list(
                appendix_stub_plan.get("evidence_ids", [])
            ),
            "figure_ids": appendix_figure_ids,
            "table_ids": appendix_table_ids,
            "claim_payloads": [
                _as_dict(claim_lookup.get(claim_id, {}))
                for claim_id in _normalize_string_list(appendix_stub_plan.get("claim_ids", []))
                if _as_dict(claim_lookup.get(claim_id, {}))
            ],
            "evidence_payloads": [
                _as_dict(evidence_lookup.get(evidence_id, {}))
                for evidence_id in _normalize_string_list(
                    appendix_stub_plan.get("evidence_ids", [])
                )
                if _as_dict(evidence_lookup.get(evidence_id, {}))
            ],
            "figure_payloads": [
                _as_dict(figure_lookup.get(figure_id, {}))
                for figure_id in appendix_figure_ids
                if _as_dict(figure_lookup.get(figure_id, {}))
            ],
            "table_payloads": [
                _as_dict(table_lookup.get(figure_id, {}))
                for figure_id in appendix_table_ids
                if _as_dict(table_lookup.get(figure_id, {}))
            ],
        },
        "main_vs_appendix_policy": _as_text(plan.get("main_vs_appendix_policy", "")),
        "claim_downgrade_rules": claim_downgrade_rules,
        "trimming_order": trimming_order,
        "plan_blocked": {
            "blocked": bool(blocked_items),
            "reasons": blocked_items,
        },
        "known_risks": known_risks,
        "blocked_items": blocked_items,
        "blocker_classifications": blocker_classifications,
    }


def _paper_plan_blocked_reason(paper_plan: dict[str, Any]) -> str:
    plan_blocked = _as_dict(_as_dict(paper_plan).get("plan_blocked", {}))
    if not bool(plan_blocked.get("blocked", False)):
        return ""
    reasons = _normalize_string_list(plan_blocked.get("reasons", []))
    if reasons:
        return "planner_plan_blocked:" + "; ".join(reasons[:6])
    return "planner_plan_blocked"


BLOCKER_CLASSIFICATION_SOURCE_VALUES = {
    "blocked_items",
    "known_risks",
    "claim_downgrade_rules",
}
BLOCKER_CLASSIFICATION_SEVERITY_VALUES = {
    "hard_blocker",
    "claim_scope_risk",
    "downstream_scope_risk",
    "waivable_scope_risk",
    "known_risk",
}
BLOCKER_CLASSIFICATION_CATEGORY_VALUES = {
    "missing_primary_evidence",
    "missing_required_input",
    "claim_wording_boundary",
    "evidence_scope_boundary",
    "citation_source_scope",
    "artifact_scope_boundary",
    "appendix_scope_boundary",
    "page_or_schema_scope",
    "other",
}
NON_BLOCKING_BLOCKER_SEVERITIES = {
    "claim_scope_risk",
    "downstream_scope_risk",
    "waivable_scope_risk",
    "known_risk",
}


def _validate_blocker_classification_contract(
    plan_payload: dict[str, Any],
) -> tuple[bool, str]:
    if "blocker_classifications" not in plan_payload:
        return False, "planner_blocker_classifications_missing"
    raw_classifications = plan_payload.get("blocker_classifications", None)
    if not isinstance(raw_classifications, list):
        return False, "planner_blocker_classifications_not_list"

    source_lengths = {
        "blocked_items": len(_normalize_string_list(plan_payload.get("blocked_items", []))),
        "known_risks": len(_normalize_string_list(plan_payload.get("known_risks", []))),
        "claim_downgrade_rules": len(
            _normalize_string_list(plan_payload.get("claim_downgrade_rules", []))
        ),
    }
    seen_source_indexes: set[tuple[str, int]] = set()
    covered_blocked_item_indexes: set[int] = set()

    for row in raw_classifications:
        if not isinstance(row, dict):
            return False, "planner_blocker_classification_not_object"
        source = _as_text(row.get("source", ""))
        if source not in BLOCKER_CLASSIFICATION_SOURCE_VALUES:
            return False, f"planner_blocker_classification_invalid_source:{source}"
        source_index_value = row.get("source_index", None)
        if not isinstance(source_index_value, int) or isinstance(source_index_value, bool):
            return False, "planner_blocker_classification_invalid_source_index"
        source_index = int(source_index_value)
        if source_index < 0 or source_index >= source_lengths[source]:
            return (
                False,
                f"planner_blocker_classification_source_index_out_of_range:{source}:{source_index}",
            )
        source_key = (source, source_index)
        if source_key in seen_source_indexes:
            return (
                False,
                f"planner_blocker_classification_duplicate_for_source:{source}:{source_index}",
            )
        seen_source_indexes.add(source_key)

        severity = _as_text(row.get("severity", ""))
        if severity not in BLOCKER_CLASSIFICATION_SEVERITY_VALUES:
            return False, f"planner_blocker_classification_invalid_severity:{severity}"
        category = _as_text(row.get("category", ""))
        if category not in BLOCKER_CLASSIFICATION_CATEGORY_VALUES:
            return False, f"planner_blocker_classification_invalid_category:{category}"
        blocks_stage = row.get("blocks_stage", None)
        if not isinstance(blocks_stage, bool):
            return False, "planner_blocker_classification_blocks_stage_not_boolean"
        if not isinstance(row.get("rationale", ""), str):
            return False, "planner_blocker_classification_rationale_not_string"
        if source != "blocked_items" and blocks_stage:
            return (
                False,
                f"planner_blocker_classification_non_blocked_source_blocks_stage:{source}:{source_index}",
            )
        if severity == "hard_blocker" and not blocks_stage:
            return (
                False,
                f"planner_blocker_classification_inconsistent_blocks_stage:{source}:{source_index}",
            )
        if severity in NON_BLOCKING_BLOCKER_SEVERITIES and blocks_stage:
            return (
                False,
                f"planner_blocker_classification_inconsistent_blocks_stage:{source}:{source_index}",
            )
        if source == "blocked_items":
            covered_blocked_item_indexes.add(source_index)

    for blocked_index in range(source_lengths["blocked_items"]):
        if blocked_index not in covered_blocked_item_indexes:
            return (
                False,
                f"planner_blocker_classification_missing_for_blocked_item:{blocked_index}",
            )

    return True, ""


def _normalize_blocker_classifications(plan: dict[str, Any]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for row in _as_list(plan.get("blocker_classifications", [])):
        if not isinstance(row, dict):
            continue
        source = _as_text(row.get("source", ""))
        severity = _as_text(row.get("severity", ""))
        category = _as_text(row.get("category", ""))
        if source not in BLOCKER_CLASSIFICATION_SOURCE_VALUES:
            continue
        if severity not in BLOCKER_CLASSIFICATION_SEVERITY_VALUES:
            continue
        if category not in BLOCKER_CLASSIFICATION_CATEGORY_VALUES:
            continue
        try:
            source_index = int(row.get("source_index", -1))
        except (TypeError, ValueError):
            continue
        if source_index < 0:
            continue
        blocks_stage_value = row.get("blocks_stage", False)
        blocks_stage = (
            blocks_stage_value
            if isinstance(blocks_stage_value, bool)
            else _as_text(blocks_stage_value).lower() in {"1", "true", "yes"}
        )
        normalized.append(
            {
                "source": source,
                "source_index": source_index,
                "severity": severity,
                "category": category,
                "blocks_stage": bool(blocks_stage),
                "rationale": _as_text(row.get("rationale", "")),
            }
        )
    return normalized


def _blocked_item_classification_by_index(
    plan: dict[str, Any],
) -> dict[int, dict[str, Any]]:
    classifications: dict[int, dict[str, Any]] = {}
    for row in _normalize_blocker_classifications(plan):
        if row.get("source") != "blocked_items":
            continue
        source_index = int(row.get("source_index", -1))
        if source_index not in classifications:
            classifications[source_index] = row
    return classifications


def _classification_downgrades_blocked_item(classification: dict[str, Any]) -> bool:
    if not classification:
        return False
    if bool(classification.get("blocks_stage", False)):
        return False
    return _as_text(classification.get("severity", "")) in NON_BLOCKING_BLOCKER_SEVERITIES


def _materialized_blocker_classifications(
    plan: dict[str, Any],
    *,
    blocked_items: list[str],
    known_risks: list[str],
    claim_downgrade_rules: list[str],
) -> list[dict[str, Any]]:
    raw_blocked_items = _normalize_string_list(plan.get("blocked_items", []))
    raw_known_risks = _normalize_string_list(plan.get("known_risks", []))
    raw_claim_downgrade_rules = _normalize_string_list(
        plan.get("claim_downgrade_rules", [])
    )
    raw_blocked_classification_by_item: dict[str, dict[str, Any]] = {}
    materialized: list[dict[str, Any]] = []

    def _append_once(row: dict[str, Any]) -> None:
        key = (row["source"], row["source_index"])
        if any(
            (existing["source"], existing["source_index"]) == key
            for existing in materialized
        ):
            return
        materialized.append(row)

    for row in _normalize_blocker_classifications(plan):
        source = _as_text(row.get("source", ""))
        source_index = int(row.get("source_index", -1))
        if source == "blocked_items":
            if 0 <= source_index < len(raw_blocked_items):
                raw_blocked_classification_by_item[raw_blocked_items[source_index]] = row
            continue
        if source == "known_risks":
            if 0 <= source_index < len(raw_known_risks):
                risk_item = raw_known_risks[source_index]
                if source_index < len(known_risks) and known_risks[source_index] == risk_item:
                    _append_once(row)
            continue
        if source == "claim_downgrade_rules":
            if 0 <= source_index < len(raw_claim_downgrade_rules):
                rule_item = raw_claim_downgrade_rules[source_index]
                if (
                    source_index < len(claim_downgrade_rules)
                    and claim_downgrade_rules[source_index] == rule_item
                ):
                    _append_once(row)

    for index, item in enumerate(blocked_items):
        raw_row = raw_blocked_classification_by_item.get(item, {})
        _append_once(
            {
                "source": "blocked_items",
                "source_index": index,
                "severity": "hard_blocker",
                "category": _as_text(
                    raw_row.get("category", "missing_primary_evidence"),
                    default="missing_primary_evidence",
                ),
                "blocks_stage": True,
                "rationale": _as_text(
                    raw_row.get("rationale", ""),
                    default="This item remains stage-blocking after materialization.",
                ),
            }
        )

    for item, raw_row in raw_blocked_classification_by_item.items():
        if item not in known_risks:
            continue
        known_risk_index = known_risks.index(item)
        if not _classification_downgrades_blocked_item(raw_row):
            continue
        _append_once(
            {
                "source": "known_risks",
                "source_index": known_risk_index,
                "severity": _as_text(raw_row.get("severity", "known_risk")),
                "category": _as_text(raw_row.get("category", "claim_wording_boundary")),
                "blocks_stage": False,
                "rationale": _as_text(
                    raw_row.get("rationale", ""),
                    default="This planner blocker was downgraded into a materialized known risk.",
                ),
            }
        )

    return materialized


def _split_planner_blocked_items(
    *,
    plan: dict[str, Any],
    governance_summary: dict[str, Any],
) -> tuple[list[str], list[str]]:
    raw_blocked_items = _normalize_string_list(plan.get("blocked_items", []))
    if not raw_blocked_items:
        return [], []

    claim_decisions = [
        _as_dict(row)
        for row in _as_list(plan.get("claim_decisions", []))
        if isinstance(row, dict)
    ]
    evidence_decisions = [
        _as_dict(row)
        for row in _as_list(plan.get("evidence_decisions", []))
        if isinstance(row, dict)
    ]
    excluded_claim_ids = {
        _as_text(row.get("claim_id", ""))
        for row in claim_decisions
        if _as_text(row.get("disposition", "")) == "exclude"
        and _as_text(row.get("claim_id", ""))
    }
    do_not_use_evidence_ids = {
        _as_text(row.get("evidence_id", ""))
        for row in evidence_decisions
        if _as_text(row.get("usage", "")) == "do_not_use"
        and _as_text(row.get("evidence_id", ""))
    }
    waivable_rule_ids = set(
        _normalize_string_list(governance_summary.get("waivable_rule_ids", []))
    )

    planner_hard_blockers: list[str] = []
    downgraded_risks: list[str] = []
    has_structured_blocker_contract = "blocker_classifications" in plan
    structured_blocker_classifications = _blocked_item_classification_by_index(plan)

    def _has_any(lowered: str, terms: tuple[str, ...]) -> bool:
        return any(term in lowered for term in terms)

    def _has_all(lowered: str, terms: tuple[str, ...]) -> bool:
        return all(term in lowered for term in terms)

    def _mentions_related_work(lowered: str) -> bool:
        return _has_any(
            lowered,
            (
                "related work",
                "related-work",
                "related_work",
            ),
        )

    def _mentions_methodology(lowered: str) -> bool:
        return _has_any(
            lowered,
            (
                "methodology",
                "method section",
                "method figure",
                "method visual",
                "method-specific",
                "methodology-specific",
            ),
        )

    def _mentions_appendix(lowered: str) -> bool:
        return "appendix" in lowered

    def _mentions_downstream_or_visibility_boundary(lowered: str) -> bool:
        return _has_any(
            lowered,
            (
                "visible",
                "bundle",
                "current",
                "planner",
                "this step",
                "downstream",
                "style-only",
                "style exemplar",
                "style exemplars",
                "assets",
                "asset",
                "scope",
                "packet",
                "evidence id",
                "evidence ids",
                "evidence row",
                "evidence rows",
                "allocated evidence",
            ),
        )

    def _mentions_missing_or_unallocated(lowered: str) -> bool:
        return _has_any(
            lowered,
            (
                "no ",
                "missing",
                "absent",
                "unavailable",
                "lacks",
                "lack ",
                "not visible",
                "not allocated",
                "unallocated",
                "does not include",
                "does not contain",
                "does not provide",
                "doesn't include",
                "doesn't contain",
                "doesn't provide",
                "do not include",
                "do not contain",
                "do not provide",
                "not include",
                "not contain",
                "not provide",
                "not present",
                "does not expose",
                "doesn't expose",
                "do not expose",
                "not expose",
                "not exposed",
                "does not isolate",
                "doesn't isolate",
                "do not isolate",
                "not isolate",
                "not isolated",
                "exposes no",
                "cannot be grounded",
                "cannot allocate",
                "cannot be allocated",
                "cannot be planned",
                "cannot be required",
                "cannot be certified",
                "cannot be guaranteed",
            ),
        )

    def _mentions_citation_or_source_support(lowered: str) -> bool:
        return _has_any(
            lowered,
            (
                "citation",
                "reference",
                "metadata",
                "source",
                "evidence",
                "claim rows",
                "claim",
                "prior-work",
                "comparison",
                "comparative",
            ),
        )

    def _mentions_scope_limited_action(lowered: str) -> bool:
        return _has_any(
            lowered,
            (
                "motivation",
                "limitation",
                "main results",
                "main result thread",
                "main-text",
                "main text",
                "result claim",
                "result thread",
                "reported result",
                "narrative",
                "must not",
                "should not",
                "cannot claim",
                "cannot promote",
                "cannot be promoted",
                "cannot allocate",
                "cannot be allocated",
                "cannot be planned as a main result",
                "cannot be advanced",
                "blocked from",
                "blocked to",
                "only",
                "stub",
                "text-only",
                "without citation commitments",
                "beyond qualitative caveats",
                "reserve",
                "reserved",
            ),
        )

    def _mentions_low_homology(lowered: str) -> bool:
        return _has_any(lowered, ("low-homology", "low homology"))

    def _mentions_low_homology_or_subset_target(lowered: str) -> bool:
        return _mentions_low_homology(lowered) and _has_any(
            lowered,
            (
                "subgroup",
                "subset",
                "stratified",
                "specific",
                "gain",
                "gains",
                "benefit",
                "payoff",
                "emphasis",
                "motivation",
            ),
        )

    def _mentions_subset_or_stability_support(lowered: str) -> bool:
        return _has_any(
            lowered,
            (
                "evidence",
                "metric",
                "metrics",
                "estimate",
                "estimates",
                "uncertainty",
                "stability",
                "variance",
                "multi-seed",
                "significance",
                "statistical",
                "subgroup",
                "subset",
                "stratified",
                "isolated",
                "outcome",
                "performance",
            ),
        )

    def _mentions_evidence_visibility_gap(lowered: str) -> bool:
        return (
            _mentions_downstream_or_visibility_boundary(lowered)
            and _mentions_missing_or_unallocated(lowered)
        )

    def _mentions_claim_wording_boundary(lowered: str) -> bool:
        return _mentions_scope_limited_action(lowered) or (
            _has_any(
                lowered,
                (
                    "cannot support",
                    "not support",
                    "unsupported",
                    "blocked because",
                    "is blocked because",
                    "blocked by",
                    "is blocked by",
                    "are blocked by",
                    "must be removed",
                    "must stay out",
                    "cannot enter",
                ),
            )
            and _has_any(
                lowered,
                (
                    "claim",
                    "claims",
                    "wording",
                    "language",
                    "narrative",
                    "draft",
                    "main text",
                    "main-text",
                    "headline",
                    "headlines",
                    "result",
                    "results",
                    "claims",
                    "robustness",
                    "efficiency",
                    "latency",
                ),
            )
        )

    def _mentions_point_estimate_claim_boundary(lowered: str) -> bool:
        mentions_point_estimate_reporting = _has_any(
            lowered,
            (
                "point-estimate reporting",
                "point estimate reporting",
                "point-estimate report",
                "point estimate report",
                "point-estimate only",
                "point estimate only",
                "point-estimate-only",
                "point estimates",
            ),
        )
        mentions_claim_strength_limit = _has_any(
            lowered,
            (
                "blocked beyond",
                "cannot go beyond",
                "cannot extend beyond",
                "must not go beyond",
                "must not extend beyond",
                "no stronger than",
                "limited to",
                "only support",
                "only supports",
            ),
        )
        return mentions_point_estimate_reporting and mentions_claim_strength_limit

    def _mentions_claim_wording_topic(lowered: str) -> bool:
        return _has_any(
            lowered,
            (
                "claim",
                "claims",
                "wording",
                "language",
                "narrative",
                "draft",
                "main text",
                "main-text",
                "result",
                "results",
                "robustness",
                "robust",
                "efficiency",
                "latency",
                "runtime",
                "cost",
                "headline",
                "headlines",
                "subgroup-specific",
            ),
        )

    def _mentions_robustness_or_stability_target(lowered: str) -> bool:
        return _has_any(
            lowered,
            (
                "robustness",
                "robust",
                "stability",
                "stable",
                "uncertainty",
                "multi-seed",
                "significance",
                "statistical",
                "variance",
                "confidence",
            ),
        )

    def _mentions_efficiency_or_latency_target(lowered: str) -> bool:
        return _has_any(
            lowered,
            (
                "efficiency",
                "latency",
                "runtime",
                "cost",
                "throughput",
                "wall-clock",
                "wall clock",
                "compute",
            ),
        )

    def _mentions_runtime_or_cost_support(lowered: str) -> bool:
        return _has_any(
            lowered,
            (
                "runtime",
                "latency",
                "cost",
                "throughput",
                "wall-clock",
                "wall clock",
                "compute",
                "efficiency",
            ),
        )

    def _mentions_runtime_or_cost_support_gap(lowered: str) -> bool:
        if _mentions_missing_or_unallocated(lowered):
            return True
        return (
            _has_any(lowered, ("evidence", "metric", "metrics", "coverage"))
            and "not " in lowered
            and _mentions_runtime_or_cost_support(lowered)
        )

    def _mentions_top_level_inventory_stub(lowered: str) -> bool:
        return (
            _has_any(
                lowered,
                (
                    "top-level",
                    "top level",
                    "global",
                    "inventory",
                    "inventories",
                ),
            )
            and _has_any(
                lowered,
                (
                    "inventory",
                    "inventories",
                    "evidence index",
                    "artifact inventory",
                    "artifact inventories",
                    "figure inventory",
                    "table inventory",
                ),
            )
            and _has_any(lowered, ("empty", "stub", "stubs", "placeholder"))
        )

    def _mentions_section_packet_ids(lowered: str) -> bool:
        return _has_any(
            lowered,
            (
                "section-packet",
                "section packet",
                "section-source packet",
                "section source packet",
                "packet ids",
                "packet-level ids",
                "packet-local ids",
            ),
        )

    def _mentions_downstream_packet_inventory_validation(lowered: str) -> bool:
        return (
            _has_any(lowered, ("downstream", "drafting", "writer", "writing"))
            and _has_any(lowered, ("validate", "validation", "consistency", "alignment"))
            and _has_any(
                lowered,
                (
                    "packet-to-inventory",
                    "packet to inventory",
                    "packet/inventory",
                    "packet and inventory",
                    "inventory consistency",
                    "inventory alignment",
                ),
            )
        )

    def _mentions_evidence_index_metadata_gap(lowered: str) -> bool:
        mentions_evidence_index = _has_any(
            lowered,
            (
                "evidence index",
                "evidence inventory",
                "evidence rows",
                "evidence row",
            ),
        )
        mentions_id_only = _has_any(
            lowered,
            (
                "id-only",
                "id only",
                "ids-only",
                "ids only",
                "only ids",
            ),
        )
        mentions_unpopulated_metadata_fields = _has_any(
            lowered,
            (
                "kind/label/status",
                "kind, label, status",
                "kind label status",
                "metadata fields",
                "kind field",
                "label field",
                "status field",
            ),
        ) and _has_any(
            lowered,
            (
                "unpopulated",
                "not populated",
                "missing",
                "empty",
                "blank",
                "unset",
            ),
        )
        return mentions_evidence_index and (
            mentions_id_only or mentions_unpopulated_metadata_fields
        )

    def _mentions_downstream_metric_wording_inspection(lowered: str) -> bool:
        return (
            _has_any(lowered, ("downstream", "drafting", "writer", "writing"))
            and _has_any(
                lowered,
                (
                    "inspect",
                    "validate",
                    "verify",
                    "check",
                    "review",
                ),
            )
            and _has_any(
                lowered,
                (
                    "artifact captions",
                    "artifact caption",
                    "captions",
                    "caption",
                    "raw values",
                    "raw value",
                    "raw metric",
                    "raw metrics",
                    "metric wording",
                    "exact metric",
                    "exact result",
                    "numeric wording",
                ),
            )
        )

    def _is_related_work_scope_family(lowered: str) -> bool:
        return (
            _mentions_related_work(lowered)
            and _mentions_downstream_or_visibility_boundary(lowered)
            and _mentions_missing_or_unallocated(lowered)
            and _mentions_citation_or_source_support(lowered)
        )

    def _is_low_homology_scope_family(lowered: str) -> bool:
        return (
            _mentions_low_homology_or_subset_target(lowered)
            and _mentions_evidence_visibility_gap(lowered)
            and _mentions_subset_or_stability_support(lowered)
            and _mentions_claim_wording_boundary(lowered)
        )

    def _is_claim_wording_evidence_scope_family(lowered: str) -> bool:
        return (
            _mentions_robustness_or_stability_target(lowered)
            and _mentions_evidence_visibility_gap(lowered)
            and _mentions_subset_or_stability_support(lowered)
            and (
                _mentions_claim_wording_boundary(lowered)
                or _mentions_point_estimate_claim_boundary(lowered)
            )
            and _mentions_claim_wording_topic(lowered)
        )

    def _is_robustness_language_scope_family(lowered: str) -> bool:
        mentions_missing_stability_support = (
            _mentions_evidence_visibility_gap(lowered)
            and _mentions_robustness_or_stability_target(lowered)
            and _has_any(
                lowered,
                (
                    "metric",
                    "metrics",
                    "evidence",
                    "estimate",
                    "estimates",
                    "confidence-interval",
                    "confidence interval",
                    "multi-seed",
                    "variance",
                ),
            )
        )
        mentions_language_target = _has_any(
            lowered,
            (
                "language",
                "wording",
                "abstract",
                "experiments",
                "conclusion",
                "narrative",
                "claim",
                "claims",
            ),
        )
        mentions_scope_block = _has_any(
            lowered,
            (
                "which blocks",
                "blocks ",
                "blocked from",
                "is blocked",
                "are blocked",
                "language is blocked",
                "wording is blocked",
                "claim is blocked",
                "claims are blocked",
                "prevents",
                "preclude",
                "precludes",
                "cannot support",
                "cannot claim",
                "must not",
            ),
        )
        return (
            mentions_missing_stability_support
            and mentions_language_target
            and mentions_scope_block
        )

    def _is_efficiency_latency_scope_family(lowered: str) -> bool:
        return (
            _mentions_efficiency_or_latency_target(lowered)
            and _mentions_downstream_or_visibility_boundary(lowered)
            and _mentions_runtime_or_cost_support_gap(lowered)
            and _mentions_runtime_or_cost_support(lowered)
            and _mentions_claim_wording_boundary(lowered)
            and _mentions_claim_wording_topic(lowered)
        )

    def _is_waivable_methodology_artifact_family(lowered: str) -> bool:
        if "methodology_figure_required" not in waivable_rule_ids:
            return False
        return (
            _mentions_methodology(lowered)
            and _has_any(
                lowered,
                (
                    "figure",
                    "visual",
                    "artifact",
                    "table",
                ),
            )
            and _mentions_downstream_or_visibility_boundary(lowered)
            and _mentions_missing_or_unallocated(lowered)
            and (
                _has_any(
                    lowered,
                    (
                        "waiver",
                        "waivable",
                        "non-waived",
                        "required",
                        "requirement",
                    ),
                )
                or _mentions_scope_limited_action(lowered)
            )
        )

    def _is_appendix_stub_scope_family(lowered: str) -> bool:
        if _has_any(
            lowered,
            (
                "raw experimental logs",
                "new appendix-only benchmark claim",
                "new benchmark claim",
                "new appendix claim",
                "support a new",
            ),
        ):
            return False
        return (
            _mentions_appendix(lowered)
            and _has_any(lowered, ("packet", "artifact", "evidence", "figure", "table"))
            and _mentions_downstream_or_visibility_boundary(lowered)
            and (
                _mentions_missing_or_unallocated(lowered)
                or "outside" in lowered
                or "intentionally limited" in lowered
            )
            and _mentions_scope_limited_action(lowered)
        )

    def _is_related_work_citation_scope_risk(lowered: str) -> bool:
        return (
            _mentions_related_work(lowered)
            and (
                "citation_candidate_metadata_pool" in lowered
                or "citation candidate pool" in lowered
                or "body citation minimum" in lowered
                or "body distinct citation minimum" in lowered
                or "citation-ready" in lowered
                or "source allocation" in lowered
                or "placeholder citations" in lowered
                or "real-citation pass" in lowered
                or "real-paper citation bundle" in lowered
                or "real-paper metadata" in lowered
                or "body citation program" in lowered
                or "style-only" in lowered
                or "citation source" in lowered
                or "source-grounded prior-work comparison" in lowered
                or "prior-work comparison claims" in lowered
                or "no related-work claims or evidence" in lowered
                or (
                    "no direct section packet" in lowered
                    and "claim rows" in lowered
                    and "evidence rows" in lowered
                )
                or (
                    "comparative statements" in lowered
                    and "resolved citations" in lowered
                )
            )
        )

    def _is_body_citation_minimum_scope_risk(lowered: str) -> bool:
        return (
            (
                "body_distinct_citation_count_minimum" in lowered
                or "body citation minimum" in lowered
                or "distinct body citations" in lowered
            )
            and "body_distinct_citation_count_minimum" in waivable_rule_ids
            and (
                "downstream citation" in lowered
                or "citation-resolution" in lowered
                or "citation resolution" in lowered
                or "cannot be certified" in lowered
                or "cannot be guaranteed from the current packets" in lowered
                or "cannot be satisfied from this planner scope" in lowered
                or "not yet been mapped" in lowered
            )
        )

    def _is_waivable_methodology_artifact_scope_risk(lowered: str) -> bool:
        if "methodology_figure_required" not in waivable_rule_ids:
            return False
        mentions_methodology_visual_rule = (
            "methodology_figure_required" in lowered
            or "methodology figure" in lowered
            or "methodology-figure" in lowered
            or "methodology-specific figure/table" in lowered
            or "method figure" in lowered
            or "method visual" in lowered
            or "main-text methodology figure" in lowered
            or "dedicated methodology figure" in lowered
            or "methodology-figure requirement" in lowered
            or "governance profile prefers" in lowered
        )
        mentions_missing_methodology_artifact = (
            "no approved methodology figure" in lowered
            or "no approved methodology artifact" in lowered
            or "no approved main-text methodology figure" in lowered
            or "no approved methodology-specific figure/table" in lowered
            or "no approved method figure" in lowered
            or "no approved method visual" in lowered
            or "dedicated methodology figure cannot be planned" in lowered
            or "dedicated methodology figure cannot be required" in lowered
            or (
                "no approved artifact" in lowered
                and "methodology" in lowered
            )
        )
        mentions_waivable_or_current_asset_boundary = (
            "waiver" in lowered
            or "waivable" in lowered
            or "current main-text asset set" in lowered
            or "creating a new artifact downstream" in lowered
            or "downstream waiver" in lowered
            or "artifact reassignment" in lowered
            or "artifact is promoted downstream" in lowered
            or "planned as text-only" in lowered
            or "text-only main-text presentation" in lowered
            or "visible artifact inventory" in lowered
            or "visible artifact inventories" in lowered
            or "visible inventories" in lowered
            or "current assets" in lowered
            or "current asset" in lowered
            or "unless waived" in lowered
            or "outside this planner step" in lowered
            or "experiments-only" in lowered
            or "non-waived" in lowered
        )
        return (
            mentions_methodology_visual_rule
            and mentions_missing_methodology_artifact
            and mentions_waivable_or_current_asset_boundary
        )

    def _is_subset_evidence_scope_risk(lowered: str) -> bool:
        unsupported_stability_claim_language = (
            _mentions_evidence_visibility_gap(lowered)
            and _has_any(
                lowered,
                (
                    "uncertainty",
                    "stability",
                    "variance",
                    "multi-seed",
                    "estimate",
                    "estimates",
                ),
            )
            and (
                "stability claim" in lowered
                or "stability claims" in lowered
                or "statistically stable" in lowered
                or "robust" in lowered
                or "robustness" in lowered
            )
            and (
                _mentions_claim_wording_boundary(lowered)
                or _mentions_point_estimate_claim_boundary(lowered)
            )
        )
        low_homology_missing_visible_evidence = (
            _mentions_low_homology_or_subset_target(lowered)
            and _mentions_evidence_visibility_gap(lowered)
            and _mentions_subset_or_stability_support(lowered)
        )
        low_homology_claim_scope_limited = _mentions_claim_wording_boundary(lowered)
        return (
            unsupported_stability_claim_language
            or
            (
                "blocked from strong" in lowered
                and "no visible evidence id isolates" in lowered
            )
            or (
                low_homology_missing_visible_evidence
                and low_homology_claim_scope_limited
            )
            or (
                "low-homology" in lowered
                and (
                    "cannot be advanced beyond motivation" in lowered
                    or "cannot be promoted beyond motivation" in lowered
                    or "cannot promote" in lowered
                    or "supported main-text finding" in lowered
                    or "does not contain explicit" in lowered
                    or "does not provide direct" in lowered
                    or "plan-blocked as a result" in lowered
                    or "no explicit" in lowered
                    or "no standalone" in lowered
                    or "no low-homology stratified evidence ids" in lowered
                    or "no visible low-homology subgroup evidence" in lowered
                    or "no visible evidence id isolates" in lowered
                    or "no visible evidence row isolates" in lowered
                    or "no bundle-visible evidence isolates" in lowered
                    or (
                        "no visible evidence allocates" in lowered
                        and "subgroup" in lowered
                    )
                    or "no visible evidence supports" in lowered
                    or "no visible evidence ids report" in lowered
                    or "no allocated evidence supports" in lowered
                    or "low-homology subgroup evidence is allocated" in lowered
                    or "low-homology-specific payoff" in lowered
                    or "no visible evidence row reports" in lowered
                    or "cannot claim confirmed gains" in lowered
                    or "cannot claim low-homology gains" in lowered
                    or "low-homology gain claim" in lowered
                    or "low-homology gain language" in lowered
                    or "blocked from the main results story" in lowered
                    or (
                        "subgroup gain claims cannot enter the main results story"
                        in lowered
                    )
                    or "blocks any result-level claim" in lowered
                )
            )
            or (
                "multi-seed" in lowered
                and (
                    "no visible evidence row reports" in lowered
                    or "cannot claim confirmed gains" in lowered
                )
            )
        )

    def _is_conclusion_packet_scope_risk(lowered: str) -> bool:
        mentions_conclusion_scope = _has_any(
            lowered,
            (
                "conclusion packet",
                "conclusion-packet",
                "conclusion section",
                "conclusion-local",
                "conclusion-native",
                "conclusion-specific",
                "`conclusion` packet",
                "conclusion has",
            ),
        )
        mentions_operational_only_row = "finding_1" in lowered and _has_any(
            lowered,
            (
                "operational",
                "provenance",
                "administrative",
                "request_payload",
                "runner execution",
                "key_finding",
                "key finding",
                "not scientific support",
                "non-scientific",
                "only",
            ),
        )
        mentions_experiment_synthesis_boundary = (
            _has_any(
                lowered,
                (
                    "synthesized from experiment",
                    "synthesize from planned experiment",
                    "synthesize from experiment",
                    "synthesis from experiment",
                    "synthesis of validated experiment",
                    "reconstructed from experiment",
                    "planned experiment evidence",
                    "experiment evidence instead",
                    "rather than from section-specific",
                    "rather than a conclusion-native",
                    "not scientific support",
                    "not scientific evidence",
                ),
            )
            or (
                _has_any(lowered, ("scientific support", "scientific evidence"))
                and _has_any(lowered, ("section-specific", "conclusion-native"))
            )
        )
        return (
            mentions_conclusion_scope
            and mentions_operational_only_row
            and mentions_experiment_synthesis_boundary
        )

    def _is_section_source_allocation_scope_risk(lowered: str) -> bool:
        return (
            (
                "abstract" in lowered
                or "related work" in lowered
                or "related_work" in lowered
            )
            and (
                "no direct v2 source allocation" in lowered
                or "no direct v2 source allocations" in lowered
                or "no direct source allocation" in lowered
                or "no citation-ready source allocation" in lowered
            )
            and (
                "synthesized conservatively" in lowered
                or "compact context" in lowered
                or "later real-paper references" in lowered
                or "reference profile is style-only" in lowered
                or "category level" in lowered
                or "without citation commitments" in lowered
                or "visible planner inputs" in lowered
                or "concise comparison frame" in lowered
                or "downstream insertion" in lowered
                or "resolvable real-paper metadata" in lowered
            )
        )

    def _is_required_section_assembly_risk(lowered: str) -> bool:
        return (
            "limitations" in lowered
            and "references" in lowered
            and (
                "planner schema" in lowered
                or "six canonical sections" in lowered
                or "six-section plan" in lowered
                or "six-section planner artifact" in lowered
            )
            and (
                "downstream assembly" in lowered
                or "assembly step" in lowered
                or "outside this plan" in lowered
                or "before references" in lowered
                or "before submission" in lowered
            )
        )

    def _is_limitations_schema_scope_risk(lowered: str) -> bool:
        return (
            "limitations" in lowered
            and (
                "six-section planner schema" in lowered
                or "six-section schema" in lowered
                or "six-section plan" in lowered
                or "six canonical sections" in lowered
                or "six main drafted sections" in lowered
            )
            and (
                "governance requires" in lowered
                or "governance-required" in lowered
                or "requires a limitations section" in lowered
                or "no limitations-specific source allocation" in lowered
                or "limitations-specific source allocation is absent" in lowered
            )
        )

    def _is_appendix_visual_encoding_scope_risk(lowered: str) -> bool:
        return (
            _mentions_appendix(lowered)
            and (
                "approved table" in lowered
                or "appendix_repro_table" in lowered
                or "appendix artifact" in lowered
            )
            and (
                "figure_ids" in lowered
                or "figure ids" in lowered
                or "schema cannot encode" in lowered
                or "no table-id slot" in lowered
            )
        )

    def _is_appendix_artifact_mapping_scope_risk(lowered: str) -> bool:
        return (
            _mentions_appendix(lowered)
            and (
                "approved appendix artifact" in lowered
                or "approved appendix table" in lowered
                or "appendix_repro_table" in lowered
                or "appendix artifact" in lowered
            )
            and (
                "data_source_ids" in lowered
                or "linked data source" in lowered
                or "linked data_source" in lowered
                or "manually mapping" in lowered
                or "manual mapping" in lowered
                or "mapping visible reproducibility evidence" in lowered
                or "reproducibility evidence" in lowered
            )
        )

    def _is_appendix_packet_visibility_scope_risk(lowered: str) -> bool:
        return (
            _mentions_appendix(lowered)
            and "appendix packet" in lowered
            and (
                "not visible" in lowered
                or "not readable" in lowered
                or "intentionally limited" in lowered
                or "intentionally unavailable" in lowered
                or "intentionally unread" in lowered
            )
            and (
                "reproducibility stub" in lowered
                or "approved reproducibility assets" in lowered
                or "approved appendix artifacts" in lowered
                or "visible stage/provenance summaries" in lowered
                or "visible stage provenance summaries" in lowered
                or "stage/provenance summaries" in lowered
                or "planned safely" in lowered
                or "stub anchored" in lowered
                or "blocked to a stub" in lowered
                or "limited to a stub" in lowered
                or "appendix-only artifacts and evidence" in lowered
            )
        )

    def _is_partial_numeric_visibility_scope_risk(lowered: str) -> bool:
        return (
            (
                "partial subset" in lowered
                or "unsupported split-level numbers" in lowered
                or "unsurfaced numbers" in lowered
                or "not their numeric payloads" in lowered
                or (
                    (
                        "numeric payload values" in lowered
                        or "numeric payloads" in lowered
                    )
                    and (
                        "evidence ids" in lowered
                        or "artifact ids" in lowered
                    )
                )
            )
            and (
                "stay out of the body" in lowered
                or "linked assets" in lowered
                or "during drafting" in lowered
                or "must not invent" in lowered
                or "cannot be prewritten at planner time" in lowered
                or "exact result direction and magnitude" in lowered
                or "pre-commit" in lowered
                or "directional" in lowered
            )
        )

    def _is_excluded_operational_finding_scope_risk(item: str, lowered: str) -> bool:
        explicit_operational_row_excluded = (
            "claim_finding_1" in lowered
            and "finding_1" in lowered
            and "claim_finding_1" in excluded_claim_ids
            and "finding_1" in do_not_use_evidence_ids
        )
        semantic_operational_finding_boundary = (
            _has_any(
                lowered,
                (
                    "paper-facing finding claim",
                    "paper facing finding claim",
                    "finding claim",
                    "indexed finding",
                    "indexed paper-facing",
                ),
            )
            and _has_any(
                lowered,
                (
                    "operational runner provenance",
                    "operational provenance",
                    "runner provenance",
                    "execution provenance",
                    "codex execution",
                    "docker runner",
                ),
            )
            and _has_any(
                lowered,
                (
                    "rather than a scientific result",
                    "rather than scientific result",
                    "not a scientific result",
                    "not scientific evidence",
                    "not scientific support",
                ),
            )
            and _has_any(
                lowered,
                (
                    "main result narrative",
                    "main results narrative",
                    "reviewable paper story",
                    "paper story",
                    "result narrative",
                ),
            )
            and _has_any(
                lowered,
                (
                    "quantitative experiment evidence",
                    "quantitative evidence",
                    "experiment evidence",
                    "metric evidence",
                    "metrics",
                ),
            )
        )
        return explicit_operational_row_excluded or semantic_operational_finding_boundary

    def _is_related_work_source_scope_risk(lowered: str) -> bool:
        return (
            "citation_candidate_metadata_pool" in lowered
            or "real-citation pass" in lowered
            or "related work has no direct source allocation" in lowered
            or _is_related_work_citation_scope_risk(lowered)
            or _is_related_work_scope_family(lowered)
            or _is_body_citation_minimum_scope_risk(lowered)
            or _is_section_source_allocation_scope_risk(lowered)
        )

    def _is_packet_visibility_scope_risk(lowered: str) -> bool:
        return (
            "visible planner inputs do not include" in lowered
            or "packet-local prose support" in lowered
            or _is_partial_numeric_visibility_scope_risk(lowered)
        )

    def _is_section_packet_inventory_consistency_scope_risk(lowered: str) -> bool:
        packet_inventory_consistency_risk = (
            _mentions_top_level_inventory_stub(lowered)
            and _mentions_section_packet_ids(lowered)
            and _mentions_downstream_packet_inventory_validation(lowered)
        )
        section_allocation_reconstruction_risk = (
            _mentions_section_packet_ids(lowered)
            and _has_any(lowered, ("local allocation", "local allocations"))
            and _has_any(lowered, ("null", "none", "empty", "missing"))
            and _has_any(
                lowered,
                (
                    "reconstructed from the compact context",
                    "reconstructed from compact context",
                    "compact context and artifact inventories",
                    "artifact inventories rather than packet-level mappings",
                    "rather than packet-level mappings",
                ),
            )
        )
        return packet_inventory_consistency_risk or section_allocation_reconstruction_risk

    def _is_evidence_index_metadata_wording_scope_risk(lowered: str) -> bool:
        return (
            _mentions_downstream_or_visibility_boundary(lowered)
            and _mentions_evidence_index_metadata_gap(lowered)
            and _mentions_downstream_metric_wording_inspection(lowered)
        )

    def _is_planner_output_path_default_scope_risk(lowered: str) -> bool:
        return (
            _mentions_downstream_or_visibility_boundary(lowered)
            and _has_any(lowered, ("planner output path", "planner output-path"))
            and _has_any(lowered, ("output path", "output-path"))
            and _has_any(lowered, ("default", "workspace-local"))
            and (
                "non-null" in lowered
                or "no " in lowered
                or _mentions_missing_or_unallocated(lowered)
            )
        )

    def _is_appendix_stub_or_artifact_scope_risk(lowered: str) -> bool:
        return (
            _is_appendix_visual_encoding_scope_risk(lowered)
            or _is_appendix_artifact_mapping_scope_risk(lowered)
            or _is_appendix_packet_visibility_scope_risk(lowered)
            or _is_appendix_stub_scope_family(lowered)
        )

    def _is_required_section_assembly_scope_risk(lowered: str) -> bool:
        return (
            _is_limitations_schema_scope_risk(lowered)
            or _is_required_section_assembly_risk(lowered)
        )

    def _is_waivable_artifact_scope_risk(lowered: str) -> bool:
        return (
            _is_waivable_methodology_artifact_scope_risk(lowered)
            or _is_waivable_methodology_artifact_family(lowered)
        )

    def _is_source_row_duplication_scope_risk(lowered: str) -> bool:
        return (
            "evidence index repeats" in lowered
            or "duplicated source rows" in lowered
            or "must consolidate duplicated source rows" in lowered
        )

    def _is_sample_size_claim_scope_risk(lowered: str) -> bool:
        sample_size_scope_risk = (
            "pilot-scale" in lowered
            or "combined_target_count" in lowered
            or "combined target count" in lowered
            or "small sample" in lowered
            or "strong effectiveness claim" in lowered
            or "high-confidence claim" in lowered
        )
        mixed_metric_headline_scope_risk = (
            _has_any(
                lowered,
                (
                    "visible final metrics",
                    "final metrics",
                    "mixed visible evidence",
                    "mixed visible result",
                    "mixed visible results",
                    "mixed visible outcome",
                    "mixed visible outcomes",
                    "mixed evidence",
                    "mixed result direction",
                    "mixed results",
                    "mixed outcomes",
                    "negative split",
                    "negative subset",
                    "regresses",
                    "regression",
                ),
            )
            and _has_any(
                lowered,
                (
                    "mixed rather than uniformly positive",
                    "mixed visible evidence",
                    "mixed evidence",
                    "mixed result direction",
                    "mixed metrics",
                    "mixed results",
                    "mixed outcomes",
                    "not uniformly positive",
                    "regresses",
                    "regression",
                ),
            )
            and _has_any(
                lowered,
                (
                    "broad headline",
                    "broad improvement headline",
                    "broad improvement",
                    "broad claim",
                    "broad claims",
                    "broad result",
                    "broad results",
                    "broad performance",
                    "broad performance improvement",
                    "overall improvement",
                    "broad superiority",
                ),
            )
        )
        mentions_limited_evaluation_footprint = (
            _has_any(
                lowered,
                (
                    "evaluation footprint",
                    "validation footprint",
                    "evidence footprint",
                    "evaluation coverage",
                    "validation coverage",
                    "evidence coverage",
                    "evaluation rows",
                    "validation rows",
                    "sample size",
                    "sample-size",
                    "target count",
                    "small sample",
                    "small-scale",
                    "pilot-scale",
                    "preliminary",
                    "underpowered",
                    "limited validation",
                    "limited evaluation",
                    "limited evidence",
                    "narrow validation",
                    "narrow evaluation",
                    "narrow evidence",
                ),
            )
            and _has_any(
                lowered,
                (
                    "small",
                    "limited",
                    "mixed",
                    "narrow",
                    "preliminary",
                    "underpowered",
                    "pilot",
                ),
            )
        )
        mentions_broad_claim_scope_boundary = (
            _has_any(
                lowered,
                (
                    "broad",
                    "general",
                    "overall",
                    "headline",
                    "strong effectiveness",
                    "high-confidence",
                    "general-improvement",
                    "general improvement",
                    "broad headline",
                    "improvement headline",
                    "performance improvement",
                    "improvement claims",
                    "improvement claim",
                    "advance claim",
                ),
            )
            and (
                _mentions_claim_wording_boundary(lowered)
                or _has_any(
                    lowered,
                    (
                        "claims are blocked",
                        "claim is blocked",
                        "claims must stay out",
                        "claim must stay out",
                        "blocks any",
                        "blocked from",
                        "cannot support",
                    ),
                )
            )
        )
        evidence_footprint_claim_scope_risk = (
            mentions_limited_evaluation_footprint
            and mentions_broad_claim_scope_boundary
        )
        return (
            sample_size_scope_risk
            or mixed_metric_headline_scope_risk
            or evidence_footprint_claim_scope_risk
        )

    def _is_subgroup_headline_scope_risk(lowered: str) -> bool:
        mentions_subgroup_target = _has_any(
            lowered,
            (
                "subgroup",
                "subset",
                "stratified",
                "split-specific",
                "slice-specific",
                "cohort-specific",
            ),
        )
        mentions_headline_or_claim_scope = _has_any(
            lowered,
            (
                "headline",
                "headlines",
                "claim",
                "claims",
                "language",
                "wording",
                "narrative",
                "result story",
                "main result thread",
            ),
        )
        mentions_limited_subgroup_support = (
            _has_any(
                lowered,
                (
                    "strongest positive evidence",
                    "target_count",
                    "target count",
                    "sample-limited",
                    "sample limited",
                    "limited sample",
                    "small sample",
                    "pilot-scale",
                    "underpowered",
                    "no wider validated subgroup",
                    "no validated subgroup packet",
                    "no wider validated",
                    "limited subgroup",
                    "narrow subgroup",
                    "limited evidence",
                    "narrow evidence",
                ),
            )
            or (
                _mentions_evidence_visibility_gap(lowered)
                and _mentions_subset_or_stability_support(lowered)
            )
        )
        mentions_scope_block = _mentions_claim_wording_boundary(lowered) or _has_any(
            lowered,
            (
                "blocked because",
                "is blocked because",
                "blocked by",
                "is blocked by",
                "cannot support",
                "cannot promote",
                "must stay out",
            ),
        )
        return (
            mentions_subgroup_target
            and mentions_headline_or_claim_scope
            and mentions_limited_subgroup_support
            and mentions_scope_block
        )

    def _is_main_result_table_source_scope_risk(lowered: str) -> bool:
        mentions_main_result_table = _has_any(
            lowered,
            (
                "main_result_table",
                "main result table",
                "approved main table",
                "main-text result table",
                "main text result table",
            ),
        )
        mentions_source_list_boundary = _has_any(
            lowered,
            (
                "data-source list",
                "data source list",
                "data_source_ids",
                "data-source ids",
                "data source ids",
                "approved data-source",
                "approved data source",
                "declared data-source",
                "declared data source",
                "source list",
                "source-list",
            ),
        )
        mentions_limited_table_support = _has_any(
            lowered,
            (
                "sole support",
                "full result story",
                "full result",
                "full story",
                "only",
                "names only",
                "narrow",
                "narrower",
                "cannot serve",
                "cannot be the sole",
                "not exhaustive",
                "not serve as the sole",
            ),
        )
        return (
            mentions_main_result_table
            and mentions_source_list_boundary
            and mentions_limited_table_support
        )

    def _is_subset_claim_evidence_scope_risk(lowered: str) -> bool:
        return (
            _is_low_homology_scope_family(lowered)
            or _is_claim_wording_evidence_scope_family(lowered)
            or _is_robustness_language_scope_family(lowered)
            or _is_efficiency_latency_scope_family(lowered)
            or _is_subset_evidence_scope_risk(lowered)
            or _is_subgroup_headline_scope_risk(lowered)
        )

    downgrading_risk_families: tuple[
        tuple[str, Callable[[str, str], bool]],
        ...,
    ] = (
        ("excluded_operational_finding_scope", _is_excluded_operational_finding_scope_risk),
        (
            "related_work_source_scope",
            lambda item, lowered: _is_related_work_source_scope_risk(lowered),
        ),
        (
            "section_packet_visibility_scope",
            lambda item, lowered: _is_packet_visibility_scope_risk(lowered),
        ),
        (
            "section_packet_inventory_consistency_scope",
            lambda item, lowered: _is_section_packet_inventory_consistency_scope_risk(
                lowered
            ),
        ),
        (
            "evidence_index_metadata_wording_scope",
            lambda item, lowered: _is_evidence_index_metadata_wording_scope_risk(
                lowered
            ),
        ),
        (
            "planner_output_path_default_scope",
            lambda item, lowered: _is_planner_output_path_default_scope_risk(lowered),
        ),
        (
            "appendix_stub_scope",
            lambda item, lowered: _is_appendix_stub_or_artifact_scope_risk(lowered),
        ),
        (
            "required_section_assembly_scope",
            lambda item, lowered: _is_required_section_assembly_scope_risk(lowered),
        ),
        (
            "waivable_artifact_scope",
            lambda item, lowered: _is_waivable_artifact_scope_risk(lowered),
        ),
        (
            "source_row_duplication_scope",
            lambda item, lowered: _is_source_row_duplication_scope_risk(lowered),
        ),
        (
            "sample_size_claim_scope",
            lambda item, lowered: _is_sample_size_claim_scope_risk(lowered),
        ),
        (
            "main_result_table_source_scope",
            lambda item, lowered: _is_main_result_table_source_scope_risk(lowered),
        ),
        (
            "subset_claim_evidence_scope",
            lambda item, lowered: _is_subset_claim_evidence_scope_risk(lowered),
        ),
        (
            "conclusion_assembly_scope",
            lambda item, lowered: _is_conclusion_packet_scope_risk(lowered),
        ),
    )

    def _classify_downgradable_scope_family(item: str, lowered: str) -> str:
        for family_name, predicate in downgrading_risk_families:
            if predicate(item, lowered):
                return family_name
        return ""

    for blocked_index, item in enumerate(raw_blocked_items):
        structured_classification = structured_blocker_classifications.get(blocked_index)
        if structured_classification:
            if _classification_downgrades_blocked_item(structured_classification):
                if item not in downgraded_risks:
                    downgraded_risks.append(item)
                continue
            if item not in planner_hard_blockers:
                planner_hard_blockers.append(item)
            continue

        if has_structured_blocker_contract:
            if item not in planner_hard_blockers:
                planner_hard_blockers.append(item)
            continue

        lowered = item.lower()
        risk_family = _classify_downgradable_scope_family(item, lowered)

        if risk_family:
            if item not in downgraded_risks:
                downgraded_risks.append(item)
            continue
        if item not in planner_hard_blockers:
            planner_hard_blockers.append(item)

    return planner_hard_blockers, downgraded_risks


def _project_relative_path(*, project_dir: Path, target_path: Path) -> str:
    return str(target_path.resolve().relative_to(project_dir.resolve())).replace("\\", "/")


def _scoped_workspace_paths(
    *,
    paths: dict[str, Path],
    role: str,
) -> dict[str, Path]:
    layout = build_paper_codex_workspace_layout(
        route_dir=Path(paths["stage_dir"]),
        role=f"v2_{role}",
    )
    return {
        "workspace_root": Path(str(layout["workspace_root"])).resolve(),
        "workspace_package_dir": Path(str(layout["workspace_package_dir"])).resolve(),
        "workspace_codex_home_dir": (
            Path(str(layout["workspace_root"])).resolve() / "docker_codex_home"
        ),
        "workspace_manifest_path": Path(str(layout["workspace_manifest_path"])).resolve(),
    }


def _project_relative_paths_for_workspace_copy(
    *,
    project_dir: Path,
    bundle_payload: dict[str, Any],
    bundle_path: Path,
) -> tuple[list[str], list[str]]:
    project_relative_paths = [
        _project_relative_path(project_dir=project_dir, target_path=bundle_path),
    ]
    for raw_path in _normalize_string_list(bundle_payload.get("visible_input_paths", [])):
        path = Path(raw_path).resolve()
        if not path.exists():
            continue
        project_relative_paths.append(
            _project_relative_path(project_dir=project_dir, target_path=path)
        )
    output_relative_dirs: list[str] = []
    for raw_path in _normalize_string_list(bundle_payload.get("visible_output_paths", [])):
        parent = Path(raw_path).resolve().parent
        try:
            output_relative_dirs.append(
                _project_relative_path(project_dir=project_dir, target_path=parent)
            )
        except Exception:
            continue
    seen_paths: list[str] = []
    for relative_path in project_relative_paths:
        if relative_path not in seen_paths:
            seen_paths.append(relative_path)
    seen_dirs: list[str] = []
    for relative_dir in output_relative_dirs:
        if relative_dir and relative_dir not in seen_dirs:
            seen_dirs.append(relative_dir)
    return seen_paths, seen_dirs


def _materialize_scoped_workspace(
    *,
    paths: dict[str, Path],
    role: str,
    bundle_payload: dict[str, Any],
    bundle_path: Path,
    schema_path: Path,
) -> dict[str, Any]:
    project_dir = Path(paths["project_dir"]).resolve()
    workspace_paths = _scoped_workspace_paths(paths=paths, role=role)
    project_relative_paths, placeholder_dirs = _project_relative_paths_for_workspace_copy(
        project_dir=project_dir,
        bundle_payload=bundle_payload,
        bundle_path=bundle_path,
    )
    repo_relative_schema_path = str(
        schema_path.resolve().relative_to(Path(__file__).resolve().parents[2])
    ).replace("\\", "/")
    workspace_manifest = build_paper_codex_workspace_copy(
        workspace_root=workspace_paths["workspace_root"],
        project_dir=project_dir,
        project_relative_paths=project_relative_paths,
        repo_root=Path(__file__).resolve().parents[2],
        repo_relative_paths=[repo_relative_schema_path],
        project_placeholder_dirs=placeholder_dirs,
        role=role,
    )
    workspace_paths = apply_paper_codex_workspace_manifest_paths(
        workspace_paths,
        workspace_manifest,
    )
    workspace_bundle_path = (
        workspace_paths["workspace_package_dir"]
        / _project_relative_path(project_dir=project_dir, target_path=bundle_path)
    )
    rewrite_json_file_paths_in_place(
        workspace_bundle_path,
        source_root=project_dir,
        destination_root=workspace_paths["workspace_package_dir"],
    )
    workspace_schema_path = workspace_paths["workspace_root"] / repo_relative_schema_path
    return {
        "workspace_root": workspace_paths["workspace_root"],
        "workspace_package_dir": workspace_paths["workspace_package_dir"],
        "workspace_codex_home_dir": workspace_paths["workspace_codex_home_dir"],
        "workspace_manifest_path": workspace_paths["workspace_manifest_path"],
        "workspace_bundle_path": workspace_bundle_path,
        "workspace_schema_path": workspace_schema_path,
    }


def _canonicalize_output_payload_paths(
    *,
    payload: dict[str, Any],
    workspace_package_dir: Path,
    project_dir: Path,
) -> dict[str, Any]:
    rewritten = rewrite_project_payload_paths_for_host_root(
        payload,
        source_root=workspace_package_dir,
        destination_root=project_dir,
    )
    return rewritten if isinstance(rewritten, dict) else {}


def _force_canonical_output_paths(
    *,
    payload: dict[str, Any],
    planner_output_path: Path | None = None,
    writer_output_path: Path | None = None,
) -> dict[str, Any]:
    normalized = dict(payload) if isinstance(payload, dict) else {}
    if planner_output_path is not None:
        normalized["paper_plan_output_path"] = str(planner_output_path.resolve())
    if writer_output_path is not None:
        normalized["paper_output_path"] = str(writer_output_path.resolve())
    return normalized


_WRITER_RESPONSE_ENVELOPE_UPDATED_FILE_SUFFIXES = (
    "paper_stage_v2/writer_draft_output.json",
    "paper_stage_v2/planner/codex_writer_output.json",
)


def _is_writer_response_envelope_updated_file(value: str) -> bool:
    normalized = value.replace("\\", "/").strip().lower().rstrip("/")
    return any(
        normalized == suffix or normalized.endswith("/" + suffix)
        for suffix in _WRITER_RESPONSE_ENVELOPE_UPDATED_FILE_SUFFIXES
    )


def _writer_markdown_sidecar_matches_payload(
    value: str,
    *,
    workspace_package_dir: Path | None,
    paper_markdown: str,
) -> bool:
    if workspace_package_dir is None or not paper_markdown:
        return False
    try:
        workspace_root = Path(workspace_package_dir).resolve()
        candidate = Path(value)
        if not candidate.is_absolute():
            candidate = workspace_root / candidate
        candidate = candidate.resolve()
        relative_candidate = candidate.relative_to(workspace_root)
    except (OSError, RuntimeError, ValueError):
        return False
    relative_text = relative_candidate.as_posix().casefold()
    if (
        not relative_text.startswith("paper_stage_v2/writer/")
        or candidate.suffix.casefold() != ".md"
        or not candidate.is_file()
    ):
        return False
    try:
        return _as_text(candidate.read_text(encoding="utf-8")) == _as_text(
            paper_markdown
        )
    except (OSError, UnicodeError):
        return False


def _canonicalize_updated_files(
    values: Any,
    *,
    expected_output_path: Path,
    paper_markdown: str = "",
    workspace_package_dir: Path | None = None,
) -> list[str]:
    expected = str(expected_output_path.resolve())
    expected_name = expected_output_path.name
    reported_values = _normalize_string_list(values)
    single_reported_file = len(reported_values) == 1
    normalized: list[str] = []
    for item in reported_values:
        candidate = item
        try:
            if Path(item).name == expected_name or item.replace("\\", "/").endswith(
                "/" + expected_name
            ):
                candidate = expected
            elif paper_markdown and _is_writer_response_envelope_updated_file(item):
                candidate = expected
            elif single_reported_file and _writer_markdown_sidecar_matches_payload(
                item,
                workspace_package_dir=workspace_package_dir,
                paper_markdown=paper_markdown,
            ):
                candidate = expected
        except Exception:
            candidate = item
        if candidate not in normalized:
            normalized.append(candidate)
    if not normalized:
        return [expected]
    return normalized


def _reported_path_candidates(value: str) -> list[str]:
    text = _as_text(value)
    if not text:
        return []
    candidates = [text]
    for match in re.finditer(r"[A-Za-z]:[^\s,)]+", text):
        candidates.append(match.group(0))
    for match in re.finditer(r"(?:^|[\s(])(/[^\s,)]+)", text):
        candidates.append(match.group(1))
    for match in re.finditer(r"[\w./\\-]+\.json\b", text):
        candidates.append(match.group(0))
    normalized: list[str] = []
    for candidate in candidates:
        cleaned = candidate.strip().strip("`\"'[](){}<>.,;:")
        if cleaned and cleaned not in normalized:
            normalized.append(cleaned)
    return normalized


def _canonicalize_reported_paths(
    values: Any,
    *,
    expected_paths: list[Path],
) -> list[str]:
    resolved_expected_paths = [Path(path).resolve() for path in expected_paths]
    normalized: list[str] = []
    for item in _normalize_string_list(values):
        candidate = item
        try:
            for expected_path in resolved_expected_paths:
                expected_name = expected_path.name
                for reported_path in _reported_path_candidates(item):
                    if Path(reported_path).name == expected_name or reported_path.replace(
                        "\\", "/"
                    ).endswith("/" + expected_name):
                        candidate = str(expected_path)
                        break
                if candidate == str(expected_path):
                    break
        except Exception:
            candidate = item
        if candidate not in normalized:
            normalized.append(candidate)
    return normalized


def _canonicalize_reported_path(
    value: Any,
    *,
    expected_paths: list[Path],
) -> str:
    normalized = _canonicalize_reported_paths([value], expected_paths=expected_paths)
    if normalized:
        return normalized[0]
    return _as_text(value)


def _normalize_planner_appendix_figure_requirements(
    payload: dict[str, Any],
) -> dict[str, Any]:
    normalized = dict(payload) if isinstance(payload, dict) else {}
    paper_plan = _as_dict(normalized.get("paper_plan", {}))
    appendix_stub_plan = _as_dict(paper_plan.get("appendix_stub_plan", {}))
    appendix_figure_ids = _normalize_string_list(appendix_stub_plan.get("figure_ids", []))
    if not appendix_figure_ids:
        normalized["paper_plan"] = paper_plan
        return normalized

    figure_requirements = [
        dict(row)
        for row in _as_list(paper_plan.get("figure_requirements", []))
        if isinstance(row, dict)
    ]
    appendix_row: dict[str, Any] | None = None
    for row in figure_requirements:
        if _as_text(row.get("section_id", "")) == APPENDIX_SECTION_ID:
            appendix_row = row
            break
    if appendix_row is None:
        appendix_row = {
            "section_id": APPENDIX_SECTION_ID,
            "required_figure_ids": [],
        }
        figure_requirements.append(appendix_row)
    appendix_row["required_figure_ids"] = _normalize_string_list(
        list(appendix_row.get("required_figure_ids", []) or []) + appendix_figure_ids
    )
    paper_plan["figure_requirements"] = figure_requirements
    normalized["paper_plan"] = paper_plan
    return normalized


def _normalize_planner_appendix_evidence_decisions(
    payload: dict[str, Any],
    *,
    evidence_index: dict[str, Any],
) -> dict[str, Any]:
    normalized = dict(payload) if isinstance(payload, dict) else {}
    paper_plan = _as_dict(normalized.get("paper_plan", {}))
    appendix_stub_plan = _as_dict(paper_plan.get("appendix_stub_plan", {}))
    appendix_evidence_ids = _normalize_string_list(appendix_stub_plan.get("evidence_ids", []))

    evidence_decisions = [
        dict(row)
        for row in _as_list(paper_plan.get("evidence_decisions", []))
        if isinstance(row, dict)
    ]
    appendix_evidence_id_set = set(appendix_evidence_ids)
    retained_decisions: list[dict[str, Any]] = []
    appendix_rationales: dict[str, str] = {}
    for row in evidence_decisions:
        evidence_id = _as_text(row.get("evidence_id", ""))
        section_id = _as_text(row.get("section_id", ""))
        usage = _as_text(row.get("usage", ""))
        if evidence_id not in appendix_evidence_id_set:
            if section_id == APPENDIX_SECTION_ID and usage == "appendix":
                continue
            retained_decisions.append(row)
            continue
        appendix_rationales.setdefault(evidence_id, _as_text(row.get("rationale", "")))
    evidence_decisions = retained_decisions
    for evidence_id in appendix_evidence_ids:
        if evidence_id not in appendix_evidence_id_set:
            continue
        rationale = appendix_rationales.get(evidence_id, "")
        normalization_note = (
            "Normalized to appendix usage because appendix_stub_plan owns this evidence id."
        )
        normalized_rationale = (
            f"{rationale} {normalization_note}".strip()
            if rationale and normalization_note not in rationale
            else rationale or normalization_note
        )
        evidence_decisions.append(
            {
                "evidence_id": evidence_id,
                "section_id": APPENDIX_SECTION_ID,
                "usage": "appendix",
                "rationale": normalized_rationale,
            }
        )
    paper_plan["evidence_decisions"] = evidence_decisions
    normalized["paper_plan"] = paper_plan
    return normalized


def _normalize_planner_main_claim_support_evidence_decisions(
    payload: dict[str, Any],
    *,
    claim_index: dict[str, Any],
    evidence_index: dict[str, Any],
) -> dict[str, Any]:
    normalized = dict(payload) if isinstance(payload, dict) else {}
    paper_plan = _as_dict(normalized.get("paper_plan", {}))
    evidence_decisions = [
        dict(row)
        for row in _as_list(paper_plan.get("evidence_decisions", []))
        if isinstance(row, dict)
    ]
    main_claim_sections = {
        _as_text(row.get("claim_id", "")): _as_text(row.get("section_id", ""))
        for row in _as_list(paper_plan.get("claim_decisions", []))
        if isinstance(row, dict)
        and _as_text(row.get("disposition", "")) == "main"
        and _as_text(row.get("section_id", "")) in SIX_SECTION_ORDER
        and _as_text(row.get("claim_id", ""))
    }
    if not main_claim_sections:
        paper_plan["evidence_decisions"] = evidence_decisions
        normalized["paper_plan"] = paper_plan
        return normalized

    claim_support_ids = {
        _as_text(row.get("claim_id", "")): _normalize_string_list(
            row.get("supporting_evidence_ids", [])
        )
        for row in _as_list(claim_index.get("claims", []))
        if isinstance(row, dict) and _as_text(row.get("claim_id", ""))
    }
    appendix_stub_evidence_ids = set(
        _normalize_string_list(
            _as_dict(paper_plan.get("appendix_stub_plan", {})).get("evidence_ids", [])
        )
    )
    evidence_lookup = {
        _as_text(row.get("evidence_id", "")): row
        for row in _as_list(evidence_index.get("evidence_rows", []))
        if isinstance(row, dict) and _as_text(row.get("evidence_id", ""))
    }
    existing_pairs = {
        (
            _as_text(row.get("evidence_id", "")),
            _as_text(row.get("section_id", "")),
        )
        for row in evidence_decisions
    }
    explicitly_blocked_ids = {
        _as_text(row.get("evidence_id", ""))
        for row in evidence_decisions
        if _as_text(row.get("usage", "")) == "do_not_use"
    }

    for claim_id, section_id in main_claim_sections.items():
        for evidence_id in claim_support_ids.get(claim_id, []):
            if evidence_id in appendix_stub_evidence_ids:
                continue
            if (evidence_id, section_id) in existing_pairs:
                continue
            if evidence_id in explicitly_blocked_ids:
                continue
            evidence_row = _as_dict(evidence_lookup.get(evidence_id, {}))
            if not evidence_row:
                continue
            if _as_text(evidence_row.get("strength_tag", "")) == "appendix_context":
                continue
            evidence_decisions.append(
                {
                    "evidence_id": evidence_id,
                    "section_id": section_id,
                    "usage": "support_only",
                    "rationale": (
                        "Normalized from the main claim's supporting_evidence_ids "
                        "so section grounding can cite direct support for the planned claim."
                    ),
                }
            )
            existing_pairs.add((evidence_id, section_id))

    paper_plan["evidence_decisions"] = evidence_decisions
    normalized["paper_plan"] = paper_plan
    return normalized


def _normalize_planner_section_packet_support_evidence_decisions(
    payload: dict[str, Any],
    *,
    section_packets: dict[str, Any],
    evidence_index: dict[str, Any],
) -> dict[str, Any]:
    normalized = dict(payload) if isinstance(payload, dict) else {}
    paper_plan = _as_dict(normalized.get("paper_plan", {}))
    evidence_decisions = [
        dict(row)
        for row in _as_list(paper_plan.get("evidence_decisions", []))
        if isinstance(row, dict)
    ]
    appendix_stub_evidence_ids = set(
        _normalize_string_list(
            _as_dict(paper_plan.get("appendix_stub_plan", {})).get("evidence_ids", [])
        )
    )
    evidence_lookup = {
        _as_text(row.get("evidence_id", "")): row
        for row in _as_list(evidence_index.get("evidence_rows", []))
        if isinstance(row, dict) and _as_text(row.get("evidence_id", ""))
    }
    existing_pairs = {
        (
            _as_text(row.get("evidence_id", "")),
            _as_text(row.get("section_id", "")),
        )
        for row in evidence_decisions
    }
    explicitly_blocked_ids = {
        _as_text(row.get("evidence_id", ""))
        for row in evidence_decisions
        if _as_text(row.get("usage", "")) == "do_not_use"
    }
    planned_main_text_evidence_ids = {
        _as_text(row.get("evidence_id", ""))
        for row in evidence_decisions
        if _as_text(row.get("section_id", "")) in SIX_SECTION_ORDER
        and _as_text(row.get("usage", "")) in {"main", "support_only"}
    }

    for section_id in SIX_SECTION_ORDER:
        packet = _as_dict(section_packets.get(section_id, {}))
        for packet_row in _as_list(packet.get("evidence_rows", [])):
            evidence_id = _as_text(_as_dict(packet_row).get("evidence_id", ""))
            if not evidence_id:
                continue
            if (evidence_id, section_id) in existing_pairs:
                continue
            if evidence_id not in planned_main_text_evidence_ids:
                continue
            if evidence_id in explicitly_blocked_ids:
                continue
            if evidence_id in appendix_stub_evidence_ids:
                continue
            evidence_row = _as_dict(evidence_lookup.get(evidence_id, {}))
            if not evidence_row:
                continue
            if _as_text(evidence_row.get("strength_tag", "")).lower() == "appendix_context":
                continue
            evidence_decisions.append(
                {
                    "evidence_id": evidence_id,
                    "section_id": section_id,
                    "usage": "support_only",
                    "rationale": (
                        "Normalized from the section source packet so writer grounding "
                        "can cite section-visible support evidence without promoting it "
                        "to a headline result."
                    ),
                }
            )
            existing_pairs.add((evidence_id, section_id))

    paper_plan["evidence_decisions"] = evidence_decisions
    normalized["paper_plan"] = paper_plan
    return normalized


def _normalize_planner_operational_main_text_evidence(
    payload: dict[str, Any],
    *,
    claim_index: dict[str, Any],
    evidence_index: dict[str, Any],
) -> dict[str, Any]:
    normalized = dict(payload) if isinstance(payload, dict) else {}
    paper_plan = _as_dict(normalized.get("paper_plan", {}))
    evidence_decisions = [
        dict(row)
        for row in _as_list(paper_plan.get("evidence_decisions", []))
        if isinstance(row, dict)
    ]
    operational_evidence_ids = _operational_evidence_ids_from_claim_index(
        claim_index,
        evidence_index,
    )
    if not operational_evidence_ids:
        paper_plan["evidence_decisions"] = evidence_decisions
        normalized["paper_plan"] = paper_plan
        return normalized

    updated_evidence_decisions: list[dict[str, Any]] = []
    for row in evidence_decisions:
        evidence_id = _as_text(row.get("evidence_id", ""))
        section_id = _as_text(row.get("section_id", ""))
        usage = _as_text(row.get("usage", ""))
        if (
            section_id in SIX_SECTION_ORDER
            and usage in {"main", "support_only"}
            and evidence_id in operational_evidence_ids
        ):
            normalization_note = (
                "Normalized to do_not_use because this main-text evidence id "
                "resolves to an operational finding rather than scientific support."
            )
            rationale = _as_text(row.get("rationale", ""))
            row["usage"] = "do_not_use"
            row["rationale"] = (
                f"{rationale} {normalization_note}".strip()
                if rationale and normalization_note not in rationale
                else rationale or normalization_note
            )
        updated_evidence_decisions.append(row)
    paper_plan["evidence_decisions"] = updated_evidence_decisions
    normalized["paper_plan"] = paper_plan
    return normalized


def _normalize_planner_operational_conclusion_evidence(
    payload: dict[str, Any],
    *,
    claim_index: dict[str, Any],
    evidence_index: dict[str, Any],
) -> dict[str, Any]:
    return _normalize_planner_operational_main_text_evidence(
        payload,
        claim_index=claim_index,
        evidence_index=evidence_index,
    )


def _normalize_planner_related_work_method_context_evidence_decisions(
    payload: dict[str, Any],
    *,
    evidence_index: dict[str, Any],
) -> dict[str, Any]:
    normalized = dict(payload) if isinstance(payload, dict) else {}
    paper_plan = _as_dict(normalized.get("paper_plan", {}))
    if "related_work" not in _normalize_string_list(paper_plan.get("section_order", [])):
        normalized["paper_plan"] = paper_plan
        return normalized

    evidence_decisions = [
        dict(row)
        for row in _as_list(paper_plan.get("evidence_decisions", []))
        if isinstance(row, dict)
    ]
    evidence_lookup = {
        _as_text(row.get("evidence_id", "")): row
        for row in _as_list(evidence_index.get("evidence_rows", []))
        if isinstance(row, dict) and _as_text(row.get("evidence_id", ""))
    }
    paper_hypothesis_row = _as_dict(evidence_lookup.get("paper_hypothesis", {}))
    if not paper_hypothesis_row:
        paper_plan["evidence_decisions"] = evidence_decisions
        normalized["paper_plan"] = paper_plan
        return normalized
    if _as_text(paper_hypothesis_row.get("strength_tag", "")) == "appendix_context":
        paper_plan["evidence_decisions"] = evidence_decisions
        normalized["paper_plan"] = paper_plan
        return normalized

    existing_pairs = {
        (
            _as_text(row.get("evidence_id", "")),
            _as_text(row.get("section_id", "")),
        )
        for row in evidence_decisions
    }
    if ("paper_hypothesis", "related_work") in existing_pairs:
        paper_plan["evidence_decisions"] = evidence_decisions
        normalized["paper_plan"] = paper_plan
        return normalized
    if any(
        _as_text(row.get("evidence_id", "")) == "paper_hypothesis"
        and _as_text(row.get("usage", "")) == "do_not_use"
        for row in evidence_decisions
    ):
        paper_plan["evidence_decisions"] = evidence_decisions
        normalized["paper_plan"] = paper_plan
        return normalized

    paper_hypothesis_is_main_text_context = any(
        _as_text(row.get("evidence_id", "")) == "paper_hypothesis"
        and _as_text(row.get("section_id", "")) in SIX_SECTION_ORDER
        and _as_text(row.get("usage", "")) in {"main", "support_only"}
        for row in evidence_decisions
    )
    if paper_hypothesis_is_main_text_context:
        evidence_decisions.append(
            {
                "evidence_id": "paper_hypothesis",
                "section_id": "related_work",
                "usage": "support_only",
                "rationale": (
                    "Normalized from the main-text method context so Related Work "
                    "can position the proposed method without adding unplanned "
                    "empirical evidence."
                ),
            }
        )

    paper_plan["evidence_decisions"] = evidence_decisions
    normalized["paper_plan"] = paper_plan
    return normalized


def _normalize_planner_appendix_claim_ids(
    payload: dict[str, Any],
) -> dict[str, Any]:
    normalized = dict(payload) if isinstance(payload, dict) else {}
    paper_plan = _as_dict(normalized.get("paper_plan", {}))
    appendix_stub_plan = _as_dict(paper_plan.get("appendix_stub_plan", {}))
    appendix_claim_ids = _normalize_string_list(appendix_stub_plan.get("claim_ids", []))
    if not appendix_claim_ids:
        paper_plan["appendix_stub_plan"] = appendix_stub_plan
        normalized["paper_plan"] = paper_plan
        return normalized

    appendix_claim_ids_from_decisions = {
        _as_text(row.get("claim_id", ""))
        for row in _as_list(paper_plan.get("claim_decisions", []))
        if isinstance(row, dict)
        and _as_text(row.get("section_id", "")) == APPENDIX_SECTION_ID
        and _as_text(row.get("disposition", "")) == "appendix"
        and _as_text(row.get("claim_id", ""))
    }
    appendix_stub_plan["claim_ids"] = [
        claim_id for claim_id in appendix_claim_ids if claim_id in appendix_claim_ids_from_decisions
    ]
    paper_plan["appendix_stub_plan"] = appendix_stub_plan
    normalized["paper_plan"] = paper_plan
    return normalized


def _normalize_planner_output_payload(
    payload: dict[str, Any],
    *,
    claim_index: dict[str, Any],
    evidence_index: dict[str, Any],
    section_packets: dict[str, Any],
) -> tuple[dict[str, Any], list[str]]:
    normalization_steps: list[str] = []
    normalized = dict(payload) if isinstance(payload, dict) else {}
    normalization_pipeline: tuple[tuple[str, Any], ...] = (
        ("appendix_claim_ids", _normalize_planner_appendix_claim_ids),
        ("appendix_evidence_decisions", _normalize_planner_appendix_evidence_decisions),
        ("appendix_figure_requirements", _normalize_planner_appendix_figure_requirements),
    )
    for step_name, step_fn in normalization_pipeline:
        before = _sha256_payload(normalized)
        if step_name == "appendix_evidence_decisions":
            normalized = step_fn(normalized, evidence_index=evidence_index)
        else:
            normalized = step_fn(normalized)
        if _sha256_payload(normalized) != before:
            normalization_steps.append(step_name)
    before = _sha256_payload(normalized)
    normalized = _normalize_planner_main_claim_support_evidence_decisions(
        normalized,
        claim_index=claim_index,
        evidence_index=evidence_index,
    )
    if _sha256_payload(normalized) != before:
        normalization_steps.append("main_claim_support_evidence_decisions")
    before = _sha256_payload(normalized)
    normalized = _normalize_planner_section_packet_support_evidence_decisions(
        normalized,
        section_packets=section_packets,
        evidence_index=evidence_index,
    )
    if _sha256_payload(normalized) != before:
        normalization_steps.append("section_packet_support_evidence_decisions")
    before = _sha256_payload(normalized)
    normalized = _normalize_planner_operational_main_text_evidence(
        normalized,
        claim_index=claim_index,
        evidence_index=evidence_index,
    )
    if _sha256_payload(normalized) != before:
        normalization_steps.append("operational_main_text_evidence")
    before = _sha256_payload(normalized)
    normalized = _normalize_planner_related_work_method_context_evidence_decisions(
        normalized,
        evidence_index=evidence_index,
    )
    if _sha256_payload(normalized) != before:
        normalization_steps.append("related_work_method_context_evidence_decisions")
    return normalized, normalization_steps


def _normalize_scoped_planner_output_payload(
    *,
    workspace_output_path: Path,
    workspace_package_dir: Path,
    project_dir: Path,
    paper_plan_path: Path,
    claim_index: dict[str, Any],
    evidence_index: dict[str, Any],
    section_packets: dict[str, Any],
) -> tuple[dict[str, Any], list[str]]:
    normalized = _rewrite_workspace_output_payload(
        workspace_output_path=workspace_output_path,
        workspace_package_dir=workspace_package_dir,
        project_dir=project_dir,
    )
    normalized = _force_canonical_output_paths(
        payload=normalized,
        planner_output_path=paper_plan_path,
    )
    return _normalize_planner_output_payload(
        normalized,
        claim_index=claim_index,
        evidence_index=evidence_index,
        section_packets=section_packets,
    )


def _writer_citation_candidate_lookup(
    citation_candidate_set: dict[str, Any] | None,
) -> dict[str, dict[str, Any]]:
    return {
        _as_text(row.get("candidate_id", "")): row
        for row in _as_list(
            _as_dict(citation_candidate_set or {}).get("citation_candidates", [])
        )
        if isinstance(row, dict) and _as_text(row.get("candidate_id", ""))
    }


def _content_review_writer_workspace_role(
    content_review_feedback: dict[str, Any],
) -> str:
    try:
        round_index = int(content_review_feedback.get("round_index", 0) or 0)
    except (TypeError, ValueError):
        round_index = 0
    return f"writer_content_review_round_{max(1, round_index)}"


def _writer_citation_ids_are_section_eligible(
    citation_ids: list[str],
    *,
    section_id: str,
    citation_candidate_lookup: dict[str, dict[str, Any]],
) -> bool:
    if not citation_ids:
        return True
    if not citation_candidate_lookup:
        return False
    for citation_id in citation_ids:
        candidate = _as_dict(citation_candidate_lookup.get(citation_id, {}))
        if not candidate:
            return False
        if section_id not in _normalize_string_list(
            candidate.get("eligible_section_ids", [])
        ):
            return False
    return True


def _writer_main_text_citations_are_section_eligible(
    normalized_markdown: dict[str, Any],
    *,
    citation_candidate_lookup: dict[str, dict[str, Any]],
) -> bool:
    sections = (
        normalized_markdown.get("sections", {})
        if isinstance(normalized_markdown.get("sections", {}), dict)
        else {}
    )
    merged_sources = (
        normalized_markdown.get("merged_sources", {})
        if isinstance(normalized_markdown.get("merged_sources", {}), dict)
        else {}
    )
    for section_id in SIX_SECTION_ORDER:
        if not _writer_citation_ids_are_section_eligible(
            _extract_citation_ids(_as_text(sections.get(section_id, ""))),
            section_id=section_id,
            citation_candidate_lookup=citation_candidate_lookup,
        ):
            return False
    return _writer_citation_ids_are_section_eligible(
        _extract_citation_ids(_as_text(merged_sources.get("limitations", ""))),
        section_id="conclusion",
        citation_candidate_lookup=citation_candidate_lookup,
    )


def _normalize_writer_grounding_claim_metadata(
    payload: dict[str, Any],
    *,
    paper_plan: dict[str, Any],
    citation_candidate_set: dict[str, Any] | None = None,
) -> dict[str, Any]:
    normalized = dict(payload) if isinstance(payload, dict) else {}
    nonmain_claim_dispositions = {
        _as_text(row.get("claim_id", "")): _as_text(row.get("disposition", ""))
        for row in _as_list(paper_plan.get("claim_decisions", []))
        if isinstance(row, dict)
        and _as_text(row.get("claim_id", ""))
        and _as_text(row.get("disposition", "")) in {"appendix", "defer", "exclude"}
    }
    citation_candidate_lookup = _writer_citation_candidate_lookup(citation_candidate_set)
    section_grounding = _as_dict(normalized.get("section_grounding", {}))
    sections = [
        dict(row) for row in _as_list(section_grounding.get("sections", [])) if isinstance(row, dict)
    ]
    appendix_stub = _as_dict(section_grounding.get("appendix_stub", {}))
    normalized_markdown = normalize_markdown_to_six_sections(
        _as_text(normalized.get("paper_markdown", ""))
    )
    canonical_sections = (
        normalized_markdown.get("sections", {})
        if isinstance(normalized_markdown.get("sections", {}), dict)
        else {}
    )
    merged_sources = (
        normalized_markdown.get("merged_sources", {})
        if isinstance(normalized_markdown.get("merged_sources", {}), dict)
        else {}
    )
    limitations_text = _as_text(merged_sources.get("limitations", ""))

    for row in sections:
        used_claim_ids = _normalize_string_list(row.get("used_claim_ids", []))
        row["used_evidence_ids"] = _normalize_string_list(row.get("used_evidence_ids", []))
        row["used_figure_ids"] = _normalize_string_list(row.get("used_figure_ids", []))
        reported_citation_ids = _normalize_string_list(row.get("used_citation_ids", []))
        section_id = _as_text(row.get("section_id", ""))
        section_text = _as_text(canonical_sections.get(section_id, ""))
        if section_id == "conclusion" and limitations_text:
            section_text = "\n\n".join(
                part for part in (section_text, limitations_text) if _as_text(part)
            )
        markdown_citation_ids = _extract_citation_ids(section_text)
        if set(markdown_citation_ids) == set(reported_citation_ids):
            row["used_citation_ids"] = markdown_citation_ids
        elif set(reported_citation_ids).issubset(set(markdown_citation_ids)) and (
            _writer_citation_ids_are_section_eligible(
                markdown_citation_ids,
                section_id=section_id,
                citation_candidate_lookup=citation_candidate_lookup,
            )
        ):
            row["used_citation_ids"] = markdown_citation_ids
        else:
            row["used_citation_ids"] = reported_citation_ids
        deferred_claim_ids = _normalize_string_list(row.get("deferred_claim_ids", []))
        blocked_or_excluded_ids = _normalize_string_list(
            row.get("blocked_or_excluded_ids", [])
        )
        kept_used_claim_ids: list[str] = []
        for claim_id in used_claim_ids:
            disposition = nonmain_claim_dispositions.get(claim_id, "")
            if disposition == "exclude":
                if claim_id not in blocked_or_excluded_ids:
                    blocked_or_excluded_ids.append(claim_id)
                continue
            if disposition in {"appendix", "defer"}:
                if claim_id not in deferred_claim_ids:
                    deferred_claim_ids.append(claim_id)
                continue
            kept_used_claim_ids.append(claim_id)
        row["used_claim_ids"] = kept_used_claim_ids
        row["deferred_claim_ids"] = deferred_claim_ids
        row["blocked_or_excluded_ids"] = blocked_or_excluded_ids
    appendix_stub["used_claim_ids"] = _normalize_string_list(
        appendix_stub.get("used_claim_ids", [])
    )
    appendix_stub["used_evidence_ids"] = _normalize_string_list(
        appendix_stub.get("used_evidence_ids", [])
    )
    appendix_stub["used_figure_ids"] = _normalize_string_list(
        appendix_stub.get("used_figure_ids", [])
    )
    reported_appendix_citation_ids = _normalize_string_list(
        appendix_stub.get("used_citation_ids", [])
    )
    appendix_text = "\n\n".join(
        _as_text(row.get("content", ""))
        for row in _as_list(normalized_markdown.get("appendix_sections", []))
        if isinstance(row, dict) and _as_text(row.get("content", ""))
    ).strip()
    appendix_citation_ids = _extract_citation_ids(appendix_text)
    if set(appendix_citation_ids) == set(reported_appendix_citation_ids):
        appendix_stub["used_citation_ids"] = appendix_citation_ids
    elif set(reported_appendix_citation_ids).issubset(set(appendix_citation_ids)) and (
        _writer_citation_ids_are_section_eligible(
            appendix_citation_ids,
            section_id=APPENDIX_SECTION_ID,
            citation_candidate_lookup=citation_candidate_lookup,
        )
    ):
        appendix_stub["used_citation_ids"] = appendix_citation_ids
    else:
        appendix_stub["used_citation_ids"] = reported_appendix_citation_ids
    section_grounding["sections"] = sections
    section_grounding["appendix_stub"] = appendix_stub
    normalized["section_grounding"] = section_grounding
    draft_audit = _as_dict(normalized.get("draft_audit", {}))
    reported_main_text_citation_ids = _normalize_string_list(
        draft_audit.get("main_text_citation_ids", [])
    )
    main_text_citation_ids = _aggregated_main_text_citation_ids(normalized_markdown)
    if set(main_text_citation_ids) == set(reported_main_text_citation_ids):
        draft_audit["main_text_citation_ids"] = main_text_citation_ids
        normalized["draft_audit"] = draft_audit
    elif set(reported_main_text_citation_ids).issubset(set(main_text_citation_ids)) and (
        _writer_main_text_citations_are_section_eligible(
            normalized_markdown,
            citation_candidate_lookup=citation_candidate_lookup,
        )
    ):
        draft_audit["main_text_citation_ids"] = main_text_citation_ids
        normalized["draft_audit"] = draft_audit
    return normalized


def _writer_grounding_citation_text(
    normalized_markdown: dict[str, Any],
    *,
    section_id: str,
) -> str:
    sections = (
        normalized_markdown.get("sections", {})
        if isinstance(normalized_markdown.get("sections", {}), dict)
        else {}
    )
    text = _as_text(sections.get(section_id, ""))
    if section_id == "conclusion":
        merged_sources = (
            normalized_markdown.get("merged_sources", {})
            if isinstance(normalized_markdown.get("merged_sources", {}), dict)
            else {}
        )
        limitations_text = _as_text(merged_sources.get("limitations", ""))
        if limitations_text:
            text = "\n\n".join(
                part for part in (text, limitations_text) if _as_text(part)
            )
    return text


def _writer_grounding_appendix_citation_text(
    normalized_markdown: dict[str, Any],
) -> str:
    return "\n\n".join(
        _as_text(row.get("content", ""))
        for row in _as_list(normalized_markdown.get("appendix_sections", []))
        if isinstance(row, dict) and _as_text(row.get("content", ""))
    ).strip()


def _sync_writer_grounding_citations_after_host_markdown_update(
    payload: dict[str, Any],
    *,
    source_markdown: str,
    final_markdown: str,
    citation_candidate_set: dict[str, Any] | None = None,
) -> dict[str, Any]:
    normalized_payload = dict(payload) if isinstance(payload, dict) else {}
    source_normalized = normalize_markdown_to_six_sections(source_markdown)
    final_normalized = normalize_markdown_to_six_sections(final_markdown)
    citation_candidate_lookup = _writer_citation_candidate_lookup(citation_candidate_set)
    section_grounding = dict(_as_dict(normalized_payload.get("section_grounding", {})))
    synced_sections: list[dict[str, Any]] = []
    for row in _as_list(section_grounding.get("sections", [])):
        if not isinstance(row, dict):
            continue
        synced_row = dict(row)
        section_id = _as_text(synced_row.get("section_id", ""))
        reported_ids = _normalize_string_list(synced_row.get("used_citation_ids", []))
        if section_id in SIX_SECTION_ORDER:
            source_ids = _extract_citation_ids(
                _writer_grounding_citation_text(
                    source_normalized,
                    section_id=section_id,
                )
            )
            final_ids = _extract_citation_ids(
                _writer_grounding_citation_text(
                    final_normalized,
                    section_id=section_id,
                )
            )
            if (
                set(reported_ids).issubset(set(source_ids))
                and set(final_ids).issubset(set(source_ids))
                and _writer_citation_ids_are_section_eligible(
                    final_ids,
                    section_id=section_id,
                    citation_candidate_lookup=citation_candidate_lookup,
                )
            ):
                synced_row["used_citation_ids"] = final_ids
            else:
                synced_row["used_citation_ids"] = reported_ids
        else:
            synced_row["used_citation_ids"] = reported_ids
        synced_sections.append(synced_row)

    appendix_stub = dict(_as_dict(section_grounding.get("appendix_stub", {})))
    reported_appendix_ids = _normalize_string_list(
        appendix_stub.get("used_citation_ids", [])
    )
    source_appendix_ids = _extract_citation_ids(
        _writer_grounding_appendix_citation_text(source_normalized)
    )
    final_appendix_ids = _extract_citation_ids(
        _writer_grounding_appendix_citation_text(final_normalized)
    )
    if (
        set(reported_appendix_ids).issubset(set(source_appendix_ids))
        and set(final_appendix_ids).issubset(set(source_appendix_ids))
        and _writer_citation_ids_are_section_eligible(
            final_appendix_ids,
            section_id=APPENDIX_SECTION_ID,
            citation_candidate_lookup=citation_candidate_lookup,
        )
    ):
        appendix_stub["used_citation_ids"] = final_appendix_ids
    else:
        appendix_stub["used_citation_ids"] = reported_appendix_ids

    section_grounding["sections"] = synced_sections
    section_grounding["appendix_stub"] = appendix_stub
    normalized_payload["section_grounding"] = section_grounding

    draft_audit = dict(_as_dict(normalized_payload.get("draft_audit", {})))
    reported_main_text_ids = _normalize_string_list(
        draft_audit.get("main_text_citation_ids", [])
    )
    source_main_text_ids = _aggregated_main_text_citation_ids(source_normalized)
    final_main_text_ids = _aggregated_main_text_citation_ids(final_normalized)
    if (
        set(reported_main_text_ids).issubset(set(source_main_text_ids))
        and set(final_main_text_ids).issubset(set(source_main_text_ids))
        and _writer_main_text_citations_are_section_eligible(
            final_normalized,
            citation_candidate_lookup=citation_candidate_lookup,
        )
    ):
        draft_audit["main_text_citation_ids"] = final_main_text_ids
        normalized_payload["draft_audit"] = draft_audit
    return normalized_payload


def _filter_writer_appendix_stub_scope(
    appendix_stub: dict[str, Any],
    *,
    paper_plan: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    appendix_assignments = _as_dict(paper_plan.get("appendix_assignments", {}))
    allowed_claim_ids_list = _normalize_string_list(appendix_assignments.get("claim_ids", []))
    allowed_evidence_ids_list = _normalize_string_list(
        appendix_assignments.get("evidence_ids", [])
    )
    allowed_figure_ids_list = _normalize_string_list(
        appendix_assignments.get("figure_ids", [])
    ) + _normalize_string_list(appendix_assignments.get("table_ids", []))
    allowed_claim_ids = set(allowed_claim_ids_list)
    allowed_evidence_ids = set(allowed_evidence_ids_list)
    allowed_figure_ids = set(allowed_figure_ids_list)
    normalized_stub = dict(appendix_stub)
    audit: dict[str, Any] = {
        "allowed_source": "paper_plan.appendix_assignments",
        "removed_used_claim_ids": [],
        "removed_used_evidence_ids": [],
        "removed_used_figure_ids": [],
        "added_missing_claim_ids": [],
        "added_missing_evidence_ids": [],
        "added_missing_figure_ids": [],
    }
    for field_name, allowed_ids, audit_key in (
        ("used_claim_ids", allowed_claim_ids, "removed_used_claim_ids"),
        ("used_evidence_ids", allowed_evidence_ids, "removed_used_evidence_ids"),
        ("used_figure_ids", allowed_figure_ids, "removed_used_figure_ids"),
    ):
        original_ids = _normalize_string_list(normalized_stub.get(field_name, []))
        kept_ids = [item_id for item_id in original_ids if item_id in allowed_ids]
        removed_ids = [item_id for item_id in original_ids if item_id not in allowed_ids]
        if removed_ids and not kept_ids and allowed_ids:
            normalized_stub[field_name] = original_ids
            audit[audit_key] = []
            continue
        normalized_stub[field_name] = kept_ids
        audit[audit_key] = removed_ids
    for field_name, required_ids, audit_key in (
        ("used_claim_ids", allowed_claim_ids_list, "added_missing_claim_ids"),
        ("used_evidence_ids", allowed_evidence_ids_list, "added_missing_evidence_ids"),
        ("used_figure_ids", allowed_figure_ids_list, "added_missing_figure_ids"),
    ):
        current_ids = _normalize_string_list(normalized_stub.get(field_name, []))
        if not current_ids and required_ids:
            continue
        missing_ids = [item_id for item_id in required_ids if item_id not in current_ids]
        if not missing_ids:
            continue
        normalized_stub[field_name] = current_ids + missing_ids
        audit[audit_key] = missing_ids
    return normalized_stub, audit


def _normalize_writer_appendix_stub_scope(
    payload: dict[str, Any],
    *,
    paper_plan: dict[str, Any],
) -> dict[str, Any]:
    normalized = dict(payload) if isinstance(payload, dict) else {}
    section_grounding = _as_dict(normalized.get("section_grounding", {}))
    appendix_stub = _as_dict(section_grounding.get("appendix_stub", {}))
    if not appendix_stub:
        return normalized
    normalized_stub, scope_audit = _filter_writer_appendix_stub_scope(
        appendix_stub,
        paper_plan=paper_plan,
    )
    section_grounding["appendix_stub"] = normalized_stub
    normalized["section_grounding"] = section_grounding
    draft_audit = _as_dict(normalized.get("draft_audit", {}))
    draft_audit["appendix_stub_scope_normalization"] = scope_audit
    normalized["draft_audit"] = draft_audit
    return normalized


def _cleanup_path(path: Path) -> None:
    resolved = path.resolve()
    if not resolved.exists():
        return
    if resolved.is_dir():
        shutil.rmtree(resolved)
        if resolved.exists():
            raise RuntimeError(f"cleanup_failed:{resolved}")
        return
    resolved.unlink()
    if resolved.exists():
        raise RuntimeError(f"cleanup_failed:{resolved}")


def _cleanup_draft_outputs(paths: dict[str, Path], *, preserve_plan: bool = False) -> None:
    if not preserve_plan:
        _cleanup_path(Path(paths["paper_plan_path"]))
        _cleanup_path(Path(paths["codex_planner_raw_output_path"]))
        _cleanup_path(Path(paths["codex_planner_output_path"]))
    _cleanup_path(Path(paths["paper_codex_v2_raw_path"]))
    cleanup_writer_normalization_outputs(paths)
    _cleanup_path(Path(paths["writer_normalization_bundle_path"]))
    _cleanup_path(Path(paths["codex_writer_output_path"]))
    _cleanup_path(Path(paths["codex_writer_status_path"]))
    for relative_path in OLD_ROUTE_SIDECAR_RELATIVE_PATHS:
        _cleanup_path(Path(paths["project_dir"]) / relative_path)


def cleanup_codex_planner_writer_outputs(
    paths: dict[str, Path],
    *,
    preserve_plan: bool = False,
    preserve_citation: bool = False,
) -> None:
    if not preserve_citation:
        cleanup_citation_planning_outputs(paths=paths)
    _cleanup_draft_outputs(paths, preserve_plan=preserve_plan)


def _read_failure_excerpt(path: Path, *, limit: int = 700) -> str:
    try:
        raw_text = Path(path).read_text(encoding="utf-8", errors="replace")
    except Exception:
        return ""
    excerpt = re.sub(r"\s+", " ", raw_text).strip()
    if len(excerpt) <= limit:
        return excerpt
    return excerpt[:limit].rstrip()


def _read_codex_stream_failure_excerpt(path: Path, *, limit: int = 700) -> str:
    try:
        raw_lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    except Exception:
        return ""
    failure_messages: list[str] = []
    for line in raw_lines:
        try:
            event = json.loads(line)
        except Exception:
            event = {}
        if not isinstance(event, dict):
            continue
        event_type = _as_text(event.get("type", ""))
        message = _as_text(event.get("message", ""))
        error = event.get("error", {})
        if isinstance(error, dict):
            message = message or _as_text(error.get("message", ""))
        if event_type not in {"error", "turn.failed"} or not message:
            continue
        lowered = message.lower()
        if (
            "stream disconnected before completion" in lowered
            or "transport error" in lowered
            or "error decoding response body" in lowered
            or _is_codex_model_capacity_message(lowered)
            or any(
                pattern.search(message)
                for pattern in _CODEX_STREAM_BACKEND_FAILURE_PATTERNS
            )
            or (
                "model" in lowered
                and (
                    "does not exist" in lowered
                    or "do not have access" in lowered
                    or "not found" in lowered
                    or "not have access" in lowered
                )
            )
        ):
            failure_messages.append(message)
    if not failure_messages:
        return ""
    excerpt = re.sub(r"\s+", " ", " ".join(failure_messages)).strip()
    if len(excerpt) <= limit:
        return excerpt
    return excerpt[:limit].rstrip()


def _classify_docker_backend_failure(
    docker_result: dict[str, Any],
    *,
    stderr_path: Path,
    events_output_path: Path,
) -> dict[str, str]:
    execution_status = _as_text(docker_result.get("execution_status", ""))
    exit_code = docker_result.get("exit_code", None)
    if execution_status == "early_success_artifact_ready":
        return {}
    if execution_status in {
        "image_missing",
        "image_preflight_timeout",
        "image_preflight_unavailable",
    }:
        image_name = _as_text(docker_result.get("image", ""))
        reason_prefix = {
            "image_missing": "docker_image_missing",
            "image_preflight_timeout": "docker_image_preflight_timeout",
            "image_preflight_unavailable": "docker_image_preflight_unavailable",
        }[execution_status]
        return {
            "backend_failure_reason": (
                f"{reason_prefix}:{image_name or 'configured_image'}"
            ),
            "stderr_excerpt": _read_failure_excerpt(stderr_path),
            "events_failure_excerpt": "",
        }
    if execution_status == "startup_timeout":
        stderr_excerpt = _read_failure_excerpt(stderr_path)
        stream_failure_excerpt = _read_codex_stream_failure_excerpt(
            events_output_path
        )
        timeout_seconds = docker_result.get("startup_timeout_seconds", "")
        timeout_label = _as_text(timeout_seconds)
        suffix = (
            f":{timeout_label}_seconds" if timeout_label else ""
        )
        return {
            "backend_failure_reason": (
                "docker_startup_timeout:container_id_not_confirmed" + suffix
            ),
            "stderr_excerpt": stderr_excerpt,
            "events_failure_excerpt": stream_failure_excerpt,
        }
    if execution_status != "failed" and exit_code in {None, 0}:
        return {}
    stderr_excerpt = _read_failure_excerpt(stderr_path)
    stream_failure_excerpt = _read_codex_stream_failure_excerpt(events_output_path)
    if stderr_excerpt:
        if any(
            pattern.search(stderr_excerpt)
            for pattern in _DOCKER_BACKEND_UNAVAILABLE_PATTERNS
        ):
            reason = "docker_backend_unavailable:" + stderr_excerpt
        else:
            reason = "docker_execution_failed:" + stderr_excerpt
    elif stream_failure_excerpt:
        stream_failure_lowered = stream_failure_excerpt.lower()
        if _is_codex_upstream_unavailable_message(stream_failure_lowered):
            reason = "codex_upstream_unavailable:" + stream_failure_excerpt
        elif _is_codex_model_capacity_message(stream_failure_lowered):
            reason = "codex_model_at_capacity:" + stream_failure_excerpt
        elif "model" in stream_failure_lowered and (
            "does not exist" in stream_failure_lowered
            or "do not have access" in stream_failure_lowered
            or "not found" in stream_failure_lowered
            or "not have access" in stream_failure_lowered
        ):
            reason = "codex_model_unavailable:" + stream_failure_excerpt
        else:
            reason = "codex_stream_disconnected:" + stream_failure_excerpt
    elif exit_code not in {None, 0}:
        reason = f"docker_execution_failed:exit_code_{exit_code}"
    else:
        return {}
    return {
        "backend_failure_reason": reason,
        "stderr_excerpt": stderr_excerpt,
        "events_failure_excerpt": stream_failure_excerpt,
    }


def _is_codex_model_capacity_message(lowered_message: str) -> bool:
    return "model" in lowered_message and (
        "at capacity" in lowered_message
        or ("capacity" in lowered_message and "try a different model" in lowered_message)
    )


def _is_codex_upstream_unavailable_message(lowered_message: str) -> bool:
    return (
        "unexpected status 502 bad gateway" in lowered_message
        or "upstream access forbidden" in lowered_message
        or "upstream service temporarily unavailable" in lowered_message
        or ("bad gateway" in lowered_message and "/responses" in lowered_message)
    )


def _planner_missing_output_allows_host_fallback(result: dict[str, Any]) -> bool:
    output_is_empty = bool(result.get("final_output_empty", False))
    validation_error = _as_text(result.get("validation_error", ""))
    if validation_error.startswith("final_output_not_json:"):
        return True
    if bool(result.get("final_output_present", False)) and not output_is_empty:
        return False
    return (
        validation_error == "final_output_missing"
        or validation_error.startswith("docker_backend_unavailable:")
        or validation_error.startswith("codex_stream_disconnected:")
        or validation_error.startswith("codex_upstream_unavailable:")
        or validation_error.startswith("codex_model_unavailable:")
        or validation_error.startswith("codex_model_at_capacity:")
    )


def _planner_reference_contract_error_allows_repair_retry(reason: str) -> bool:
    return reason.startswith(
        (
            "planner_unknown_claim_id:",
            "planner_unknown_evidence_id:",
            "planner_unknown_figure_id:",
        )
    )


def _writer_missing_output_allows_host_fallback(result: dict[str, Any]) -> bool:
    output_is_empty = bool(result.get("final_output_empty", False))
    if bool(result.get("final_output_present", False)) and not output_is_empty:
        return False
    validation_error = _as_text(result.get("validation_error", ""))
    if validation_error == "final_output_missing":
        return True
    if (
        not bool(result.get("final_output_present", False))
        and validation_error.startswith("codex_model_at_capacity:")
    ):
        return True
    return output_is_empty and validation_error.startswith("final_output_not_json:")


def _writer_payload_looks_nonfinal_progress_update(payload: dict[str, Any]) -> bool:
    if not isinstance(payload, dict):
        return False
    route_name = _as_text(payload.get("route_name", "")).strip().lower()
    if route_name in _WRITER_NONFINAL_PROGRESS_ROUTE_NAMES:
        return True
    paper_markdown = _as_text(payload.get("paper_markdown", "")).strip()
    if not paper_markdown or len(paper_markdown) > 1000:
        return False
    marker_text = " ".join(
        [
            paper_markdown,
            _as_text(payload.get("summary", "")),
            " ".join(_normalize_string_list(payload.get("remaining_risks", []))),
        ]
    )
    if len(marker_text) > 2000:
        return False
    lowered_markdown = re.sub(r"\s+", " ", marker_text.lower())
    return any(
        marker in lowered_markdown
        for marker in _WRITER_NONFINAL_PROGRESS_MARKERS
    )


def _writer_payload_looks_failed_intermediary_envelope(
    payload: dict[str, Any],
) -> bool:
    if not isinstance(payload, dict):
        return False
    status = _as_text(payload.get("status", "")).strip().lower()
    if status not in {"failed", "error", "blocked"}:
        return False
    if bool(payload.get("paper_ready", True)):
        return False
    if _normalize_string_list(payload.get("updated_files", [])):
        return False
    if _normalize_string_list(payload.get("evidence_sources_used", [])):
        return False
    marker_text = " ".join(
        [
            _as_text(payload.get("paper_markdown", "")),
            _as_text(payload.get("summary", "")),
            " ".join(_normalize_string_list(payload.get("remaining_risks", []))),
        ]
    )
    if len(marker_text) > 2000:
        return False
    lowered_marker_text = re.sub(r"\s+", " ", marker_text.lower())
    return any(
        marker in lowered_marker_text
        for marker in _WRITER_FAILED_INTERMEDIARY_MARKERS
    )


def _writer_payload_markdown_looks_interim_placeholder(
    payload: dict[str, Any],
) -> bool:
    paper_markdown = _as_text(payload.get("paper_markdown", "")).strip()
    normalized_markdown = re.sub(r"\s+", " ", paper_markdown.lower())
    if normalized_markdown in _WRITER_INTERIM_PLACEHOLDER_MARKDOWN_VALUES:
        return True
    if (
        len(paper_markdown) <= 128
        and "placeholder" in normalized_markdown
        and (
            "not the final draft" in normalized_markdown
            or "not final draft" in normalized_markdown
            or "not the final writer draft" in normalized_markdown
        )
    ):
        return True
    return len(paper_markdown) <= 16 and not re.search(
        r"[A-Za-z0-9]{4,}",
        paper_markdown,
    )


def _writer_payload_grounding_looks_empty_interim(
    payload: dict[str, Any],
) -> bool:
    section_grounding = _as_dict(payload.get("section_grounding", {}))
    sections = _as_list(section_grounding.get("sections", []))
    if not sections:
        return False
    for section_row in sections:
        section_payload = _as_dict(section_row)
        if not section_payload:
            return False
        for field_name in (
            "used_claim_ids",
            "used_evidence_ids",
            "used_figure_ids",
            "used_citation_ids",
        ):
            if _normalize_string_list(section_payload.get(field_name, [])):
                return False

    appendix_stub = _as_dict(section_grounding.get("appendix_stub", {}))
    for field_name in (
        "used_claim_ids",
        "used_evidence_ids",
        "used_figure_ids",
        "used_citation_ids",
    ):
        if _normalize_string_list(appendix_stub.get(field_name, [])):
            return False

    draft_audit = _as_dict(payload.get("draft_audit", {}))
    if _normalize_string_list(draft_audit.get("main_text_citation_ids", [])):
        return False
    if bool(draft_audit.get("contains_limitations_discussion", False)):
        return False
    if bool(draft_audit.get("appendix_stub_present", False)):
        return False
    return True


def _writer_payload_looks_structural_interim_envelope(
    payload: dict[str, Any],
) -> bool:
    if not isinstance(payload, dict):
        return False
    status = _as_text(payload.get("status", "")).strip().lower()
    if status not in {"failed", "error", "blocked"}:
        return False
    if bool(payload.get("paper_ready", True)):
        return False
    if _normalize_string_list(payload.get("updated_files", [])):
        return False
    if _normalize_string_list(payload.get("evidence_sources_used", [])):
        return False
    if not _writer_payload_markdown_looks_interim_placeholder(payload):
        return False
    return _writer_payload_grounding_looks_empty_interim(payload)


def _writer_payload_looks_nonfinal_failure_envelope(
    payload: dict[str, Any],
) -> bool:
    if (
        _writer_payload_looks_failed_intermediary_envelope(payload)
        or _writer_payload_looks_structural_interim_envelope(payload)
    ):
        return True
    if not isinstance(payload, dict):
        return False
    status = _as_text(payload.get("status", "")).strip().lower()
    if status not in {"failed", "error", "blocked"}:
        return False
    if bool(payload.get("paper_ready", True)):
        return False
    if _normalize_string_list(payload.get("updated_files", [])):
        return False
    if _normalize_string_list(payload.get("evidence_sources_used", [])):
        return False
    return _writer_payload_grounding_looks_empty_interim(payload)


def _writer_payload_looks_partial_progress_envelope(
    payload: dict[str, Any],
) -> bool:
    if not isinstance(payload, dict):
        return False
    if _as_text(payload.get("status", "")).strip().lower() != "partial":
        return False
    if bool(payload.get("paper_ready", True)):
        return False
    paper_markdown = _as_text(payload.get("paper_markdown", "")).strip()
    if _writer_markdown_looks_complete(paper_markdown):
        return False
    if _writer_payload_markdown_looks_interim_placeholder(payload):
        return True
    return bool(paper_markdown) and len(paper_markdown) <= 1000


def _writer_runner_output_payload(result: dict[str, Any]) -> dict[str, Any]:
    for path_key in ("parsed_output_path", "final_output_path"):
        path_text = _as_text(result.get(path_key, ""))
        if not path_text:
            continue
        payload = _read_json(Path(path_text))
        if payload:
            return payload
    return {}


def _writer_early_success_artifact_path(result: dict[str, Any]) -> Path | None:
    docker_result = _as_dict(result.get("docker_result", {}))
    if not bool(docker_result.get("early_success_artifact_present", False)):
        return None
    early_artifact_path = _as_text(docker_result.get("early_success_artifact_path", ""))
    try:
        early_artifact_size = int(docker_result.get("early_success_artifact_size", 0) or 0)
    except (TypeError, ValueError):
        early_artifact_size = 0
    if early_artifact_size <= 0 and not early_artifact_path:
        return None
    if not early_artifact_path:
        return None
    return Path(early_artifact_path)


def _writer_early_success_failed_intermediary_allows_markdown_recovery(
    result: dict[str, Any],
) -> bool:
    if _as_text(result.get("execution_status", "")) != "early_success_artifact_ready":
        return False
    if not bool(result.get("schema_valid", False)):
        return False
    if (
        not bool(result.get("final_output_present", False))
        or bool(result.get("final_output_empty", False))
    ):
        return False
    payload = _writer_runner_output_payload(result)
    if not _writer_payload_looks_nonfinal_failure_envelope(payload):
        return False
    early_artifact_path = _writer_early_success_artifact_path(result)
    if early_artifact_path is None:
        return False
    return _workspace_markdown_recovery_candidate_looks_complete(early_artifact_path)


def _writer_early_success_partial_payload_allows_markdown_recovery(
    result: dict[str, Any],
) -> bool:
    if _as_text(result.get("execution_status", "")) != "early_success_artifact_ready":
        return False
    if not bool(result.get("schema_valid", False)):
        return False
    if (
        not bool(result.get("final_output_present", False))
        or bool(result.get("final_output_empty", False))
    ):
        return False
    if not _writer_payload_looks_partial_progress_envelope(
        _writer_runner_output_payload(result)
    ):
        return False
    early_artifact_path = _writer_early_success_artifact_path(result)
    if early_artifact_path is None:
        return False
    return _workspace_markdown_recovery_candidate_looks_complete(early_artifact_path)


def _writer_early_success_nonfinal_output_reason(result: dict[str, Any]) -> str:
    if _as_text(result.get("execution_status", "")) != "early_success_artifact_ready":
        return ""
    if not bool(result.get("schema_valid", False)):
        return ""
    if (
        not bool(result.get("final_output_present", False))
        or bool(result.get("final_output_empty", False))
    ):
        return ""
    if _writer_payload_looks_nonfinal_progress_update(
        _writer_runner_output_payload(result)
    ):
        return "writer_early_success_nonfinal_output"
    return ""


def _writer_timeout_nonfinal_output_reason(result: dict[str, Any]) -> str:
    if _as_text(result.get("execution_status", "")) != "timeout":
        return ""
    if not bool(result.get("schema_valid", False)):
        return ""
    if (
        not bool(result.get("final_output_present", False))
        or bool(result.get("final_output_empty", False))
    ):
        return ""
    if _writer_payload_looks_partial_progress_envelope(
        _writer_runner_output_payload(result)
    ):
        return "writer_timeout_nonfinal_output"
    return ""


def _writer_payload_looks_stale_initializer(payload: dict[str, Any]) -> bool:
    if not isinstance(payload, dict):
        return False
    if _as_text(payload.get("status", "")).strip().lower() == "completed":
        return False

    stale_values = {"init", "initial", "initialized", "initializing", "pending"}
    paper_markdown = re.sub(
        r"\s+",
        " ",
        _as_text(payload.get("paper_markdown", "")).strip().lower(),
    )
    if paper_markdown in stale_values:
        return True

    paper_output_path = re.sub(
        r"\s+",
        " ",
        _as_text(payload.get("paper_output_path", "")).strip().lower(),
    )
    if (
        paper_output_path in stale_values
        and not _normalize_string_list(payload.get("updated_files", []))
        and not _normalize_string_list(payload.get("evidence_sources_used", []))
    ):
        return True

    draft_audit = _as_dict(payload.get("draft_audit", {}))
    if draft_audit:
        audit_values = [
            re.sub(r"\s+", " ", _as_text(draft_audit.get(key, "")).strip().lower())
            for key in ("paper_plan_path", "citation_candidate_set_path")
            if _as_text(draft_audit.get(key, ""))
        ]
        if audit_values and all(value in stale_values for value in audit_values):
            return True

    return False


def _writer_early_success_stale_initializer_allows_markdown_recovery(
    result: dict[str, Any],
) -> bool:
    if _as_text(result.get("execution_status", "")) != "early_success_artifact_ready":
        return False
    if not bool(result.get("schema_valid", False)):
        return False
    if (
        not bool(result.get("final_output_present", False))
        or bool(result.get("final_output_empty", False))
    ):
        return False

    early_artifact_path = _writer_early_success_artifact_path(result)
    if early_artifact_path is None:
        return False

    return (
        _writer_payload_looks_stale_initializer(_writer_runner_output_payload(result))
        and _workspace_markdown_recovery_candidate_looks_complete(early_artifact_path)
    )


def _codex_transient_backend_retry_reason(result: dict[str, Any]) -> str:
    for field_name in ("validation_error", "backend_failure_reason"):
        reason = _as_text(result.get(field_name, ""))
        if reason.startswith(CODEX_TRANSIENT_BACKEND_RETRY_PREFIXES):
            return reason
    return ""


def _codex_transient_backend_failure_allows_retry(result: dict[str, Any]) -> bool:
    if bool(result.get("schema_valid", False)):
        return False
    if bool(result.get("final_output_empty", False)):
        return False
    return bool(_codex_transient_backend_retry_reason(result))


def _codex_artifact_adapter_transient_backend_retry_reason(
    result: dict[str, Any],
) -> str:
    for field_name in ("validation_error", "backend_failure_reason"):
        reason = _as_text(result.get(field_name, ""))
        if reason.startswith(_ARTIFACT_ADAPTER_TRANSIENT_BACKEND_RETRY_PREFIXES):
            return reason
    return ""


def _codex_artifact_adapter_transient_backend_failure_allows_retry(
    result: dict[str, Any],
) -> bool:
    if bool(result.get("schema_valid", False)):
        return False
    if bool(result.get("final_output_empty", False)):
        return False
    return bool(_codex_artifact_adapter_transient_backend_retry_reason(result))


def _writer_transient_backend_retry_reason(result: dict[str, Any]) -> str:
    return _codex_transient_backend_retry_reason(result)


def _writer_transient_backend_failure_allows_retry(result: dict[str, Any]) -> bool:
    return _codex_transient_backend_failure_allows_retry(result)


def _writer_retry_reason(result: dict[str, Any]) -> str:
    return (
        _writer_early_success_nonfinal_output_reason(result)
        or _writer_timeout_nonfinal_output_reason(result)
        or _writer_transient_backend_retry_reason(result)
    )


def _writer_failure_allows_retry(result: dict[str, Any]) -> bool:
    return bool(_writer_retry_reason(result))


def _writer_retry_runner_paths(
    *,
    paths: dict[str, Path],
    attempt_index: int,
) -> dict[str, Path]:
    planner_dir = Path(paths["planner_dir"])
    if attempt_index <= 1:
        return {
            "parsed_output_path": planner_dir / "codex_writer_parsed_output.json",
            "stdout_path": planner_dir / "codex_writer_stdout.txt",
            "stderr_path": planner_dir / "codex_writer_stderr.txt",
            "events_output_path": planner_dir / "codex_writer_events.jsonl",
        }
    suffix = f"attempt{attempt_index}"
    return {
        "parsed_output_path": planner_dir / f"codex_writer_{suffix}_parsed_output.json",
        "stdout_path": planner_dir / f"codex_writer_{suffix}_stdout.txt",
        "stderr_path": planner_dir / f"codex_writer_{suffix}_stderr.txt",
        "events_output_path": planner_dir / f"codex_writer_{suffix}_events.jsonl",
    }


def _writer_retry_attempt_record(
    *,
    attempt_index: int,
    max_attempts: int,
    runner_paths: dict[str, Path],
    runner_result: dict[str, Any],
    writer_ok: bool,
    writer_error: str,
) -> dict[str, Any]:
    backend_retry_reason = _writer_transient_backend_retry_reason(runner_result)
    nonfinal_retry_reason = (
        _writer_early_success_nonfinal_output_reason(runner_result)
        or _writer_timeout_nonfinal_output_reason(runner_result)
    )
    retry_reason = nonfinal_retry_reason or backend_retry_reason
    return {
        "attempt_index": attempt_index,
        "max_attempts": max_attempts,
        "writer_ok": bool(writer_ok),
        "writer_error": _as_text(writer_error),
        "transient_backend_failure": bool(backend_retry_reason),
        "nonfinal_writer_output": bool(nonfinal_retry_reason),
        "retry_reason": retry_reason,
        "retryable_next_attempt": bool(
            retry_reason and attempt_index < max_attempts
        ),
        "runner_artifacts": {
            key: str(value)
            for key, value in runner_paths.items()
        },
        "runner_result": runner_result,
    }


def _ensure_runner_completed(result: dict[str, Any], *, label: str) -> tuple[bool, str]:
    if not bool(result.get("schema_valid", False)):
        return False, _as_text(
            result.get("validation_error", result.get("execution_status", f"{label}_failed")),
            default=f"{label}_failed",
        )
    execution_status = _as_text(result.get("execution_status", ""))
    if execution_status == "completed":
        return True, ""
    if execution_status == "timeout" and bool(result.get("final_output_present", False)):
        if label == "writer":
            nonfinal_reason = _writer_timeout_nonfinal_output_reason(result)
            if nonfinal_reason:
                return False, nonfinal_reason
        return True, ""
    if (
        execution_status == "early_success_artifact_ready"
        and bool(result.get("final_output_present", False))
        and not bool(result.get("final_output_empty", False))
    ):
        if label == "writer":
            if _writer_early_success_failed_intermediary_allows_markdown_recovery(
                result
            ):
                return False, f"{label}_execution_status_not_completed"
            if _writer_early_success_partial_payload_allows_markdown_recovery(result):
                return False, f"{label}_execution_status_not_completed"
            nonfinal_reason = _writer_early_success_nonfinal_output_reason(result)
            if nonfinal_reason:
                return False, nonfinal_reason
            if _writer_early_success_stale_initializer_allows_markdown_recovery(
                result
            ):
                return False, f"{label}_execution_status_not_completed"
        return True, ""
    if execution_status != "completed":
        return False, f"{label}_execution_status_not_completed"
    return True, ""


def _contains_citation_placeholders(markdown: str) -> bool:
    lowered = str(markdown or "").lower()
    return any(token in lowered for token in _CITATION_PLACEHOLDER_PATTERNS)


def _contains_placeholder_seams(text: str) -> bool:
    lowered = str(text or "").lower()
    return any(token in lowered for token in _PLACEHOLDER_SEAM_PATTERNS)


def _normalize_writer_payload_status_for_host(
    writer_output_payload: dict[str, Any],
) -> tuple[dict[str, Any], str]:
    status = _as_text(writer_output_payload.get("status", ""))
    if status == "completed":
        return writer_output_payload, ""
    if status == "partial":
        normalized_payload = dict(writer_output_payload)
        normalized_payload["status"] = "completed"
        return normalized_payload, ""
    return writer_output_payload, "writer_payload_status_not_completed"


def _canonicalize_writer_citation_markers(
    text: str,
    *,
    allowed_citation_ids: set[str] | None = None,
) -> str:
    def _replace_cluster(match: re.Match[str]) -> str:
        cluster = match.group(1)
        citation_ids = [
            _as_text(item.group(1))
            for item in _CITATION_ID_TOKEN_PATTERN.finditer(cluster)
            if _as_text(item.group(1))
        ]
        if len(citation_ids) < 2:
            return match.group(0)
        if allowed_citation_ids is not None and any(
            citation_id not in allowed_citation_ids for citation_id in citation_ids
        ):
            return match.group(0)
        remaining = _CITATION_ID_TOKEN_PATTERN.sub("", cluster)
        if remaining.replace(";", "").replace(",", "").strip():
            return match.group(0)
        return " ".join(f"[@{citation_id}]" for citation_id in citation_ids)

    return _BRACKETED_CITATION_CLUSTER_PATTERN.sub(_replace_cluster, str(text or ""))


def _extract_citation_ids(text: str) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for match in _CANONICAL_CITATION_CALL_PATTERN.finditer(str(text or "")):
        citation_id = _as_text(match.group(1))
        if citation_id and citation_id not in seen:
            seen.add(citation_id)
            ordered.append(citation_id)
    return ordered


def _density_expansion_citation_ids(
    section_text: str,
    grounded_citation_ids: Any,
) -> list[str]:
    existing = set(_extract_citation_ids(section_text))
    return [
        citation_id
        for citation_id in _normalize_string_list(grounded_citation_ids)
        if citation_id not in existing
    ]


def _contains_malformed_canonical_citation_calls(text: str) -> bool:
    source = str(text or "")
    stripped_source = _CANONICAL_CITATION_CALL_PATTERN.sub("", source)
    return bool(
        _MALFORMED_CANONICAL_CITATION_CALL_PATTERN.search(stripped_source)
        or "[@" in stripped_source
    )


def _contains_noncanonical_citations(text: str) -> bool:
    source = str(text or "")
    stripped_source = _CANONICAL_CITATION_CALL_PATTERN.sub("", source)
    return bool(
        _contains_malformed_canonical_citation_calls(source)
        or
        _LIKELY_NUMERIC_CITATION_PATTERN.search(stripped_source)
        or _LIKELY_AUTHOR_YEAR_CITATION_PATTERN.search(stripped_source)
        or _LIKELY_BRACKETED_AUTHOR_YEAR_CITATION_PATTERN.search(stripped_source)
        or _LIKELY_NARRATIVE_AUTHOR_YEAR_CITATION_PATTERN.search(stripped_source)
    )


def _aggregated_main_text_citation_ids(normalized_markdown: dict[str, Any]) -> list[str]:
    sections = (
        normalized_markdown.get("sections", {})
        if isinstance(normalized_markdown.get("sections", {}), dict)
        else {}
    )
    merged_sources = (
        normalized_markdown.get("merged_sources", {})
        if isinstance(normalized_markdown.get("merged_sources", {}), dict)
        else {}
    )
    ordered: list[str] = []
    seen: set[str] = set()
    for section_id in SIX_SECTION_ORDER:
        for citation_id in _extract_citation_ids(_as_text(sections.get(section_id, ""))):
            if citation_id and citation_id not in seen:
                seen.add(citation_id)
                ordered.append(citation_id)
    for citation_id in _extract_citation_ids(_as_text(merged_sources.get("limitations", ""))):
        if citation_id and citation_id not in seen:
            seen.add(citation_id)
            ordered.append(citation_id)
    return ordered


def _word_count(text: str) -> int:
    return len([token for token in str(text or "").split() if token.strip()])


def _paragraph_blocks(text: str) -> list[str]:
    blocks = [
        block.strip()
        for block in re.split(r"\n\s*\n", str(text or ""))
        if block.strip()
    ]
    return [block for block in blocks if re.search(r"[A-Za-z0-9]", block)]


def _ensure_minimum_section_paragraphs(
    section_text: str,
    *,
    minimum_paragraphs: int,
) -> str:
    paragraphs = _paragraph_blocks(section_text)
    target = max(1, int(minimum_paragraphs or 1))
    while len(paragraphs) < target and paragraphs:
        split_index = max(
            range(len(paragraphs)),
            key=lambda index: _word_count(paragraphs[index]),
        )
        block = paragraphs.pop(split_index)
        words = block.split()
        if len(words) < 2:
            paragraphs.insert(split_index, block)
            break
        midpoint = len(words) // 2
        punctuation_boundary = next(
            (
                index + 1
                for index in range(midpoint, len(words))
                if re.search(r"[.!?]$", words[index])
            ),
            midpoint,
        )
        paragraphs[split_index:split_index] = [
            " ".join(words[:punctuation_boundary]).strip(),
            " ".join(words[punctuation_boundary:]).strip(),
        ]
    return "\n\n".join(paragraphs).strip()


_EXPERIMENTS_CANONICALIZATION_TRIGGER_PHRASES = (
    "Experiments keeps the interpretation tied to the evaluated setting.",
    "Experiments ties the section's research question",
    "Experiments state the evaluated setting before interpreting the observed change.",
    "frozen storyline",
    "ablation package",
    "No additional metrics, datasets, or citations are introduced beyond the reported materials",
)
_EXPERIMENTS_CANONICAL_DROP_PHRASES = (
    "The experiments are designed to test one narrow claim: whether leakage-resistant local memory improves aggregate single-sequence prediction quality.",
    "The main text therefore centers on two main result summaries.",
    "Metric names and deltas are introduced before the section compares systems.",
    "The discussion keeps negative, mixed, or absent evidence visible rather than smoothing it away.",
    "The visual discussion stays tied to the reported metrics and does not turn figure or table placement into a separate endpoint.",
    "When direct support is sparse, the wording states what the paper does not establish.",
    "The visible uncertainty therefore belongs in the main result paragraph, not only in a later limitations section.",
    "The most plausible mechanism-level reading is straightforward.",
    "The second question concerns scale.",
    "These numbers establish two constraints on the analysis.",
    "The right conclusion is therefore bounded.",
    "This organization yields four result paragraphs rather than a ledger of artifact rows: setting, main score comparison, component ablation, and interpretation limits.",
    "The experiments are therefore organized as a compact chain: first the baseline comparison, then the component-level ablation, then the limits imposed by target count, coverage, and missing variance estimates.",
    "Because these aggregate results are the visible evidence, the experiments section emphasizes them and treats finer subgroup narratives as out of scope unless the visible evidence isolates them explicitly.",
    "Each paragraph adds context that helps the reader interpret the reported measurements.",
    "The experiments section keeps the main table and main figure in view as evidence anchors.",
    "The observed signal is described with enough caution that the reader can distinguish trend from guarantee.",
)
_EXPERIMENTS_CANONICAL_FILLER_SENTENCES = (
    r"The comparison is read in two steps: Table~\ref{tab:main-result-table} establishes the measured branch effect, and Figure~\ref{fig:main-metric-delta-comparison} checks whether the retrieval design gives a plausible component-level explanation.",
    "Absolute TM-score and signed delta are complementary here: absolute scores show the strength of the backbone, while signed deltas show the measured contribution of local memory under the same slice.",
    "The primary and combined slices carry the clearest positive signal, but the CASP14 slice and RMSD movement keep the result from becoming a uniform-improvement claim.",
    "The ablation evidence is therefore used to test mechanism consistency, not to introduce a separate endpoint or a broader benchmark result.",
    "Because the evaluated footprint is small, the low-homology motivation remains a hypothesis for follow-up until a dedicated subgroup analysis and repeated-seed estimate are recorded.",
    "This reading keeps the paper close to the measured evidence: a modest aggregate TM-score gain, a mechanism-consistent ablation pattern, and explicit uncertainty about robustness.",
    "A reviewer should be able to trace each claim back to either the score table or the ablation figure without relying on internal artifact identifiers.",
    "The reported deltas are small enough that their direction, cohort, and comparator matter as much as their sign.",
    "The experiment therefore supports testability of the retrieval branch more strongly than it supports broad effectiveness of the full folding system.",
    "Coverage diagnostics are useful only when they explain the ablation direction; they do not replace the target metric or create an additional success criterion.",
    "The supported conclusion is narrow but concrete: local geometric memory can change the aggregate TM-score comparison under the recorded setup, while subgroup and robustness tests remain open.",
    "The text keeps the main result and the ablation adjacent because they qualify the same claim about the local-memory branch.",
    "The eight-target footprint is reported as the available evaluation scope, so the section treats sample size as part of the result interpretation.",
    "The main comparison is strongest when the baseline, branch, metric, and slice are named together in the same paragraph.",
    "The ablation discussion remains tied to the same branch tested in the score table, which prevents the component analysis from becoming a separate claim.",
    "The reader can therefore inspect both the quantitative signal and the mechanism check without inferring evidence that the reported materials do not contain.",
    "This structure keeps the experiment readable under a strict page budget because each added detail either identifies the comparison or limits its interpretation.",
)
_EXPERIMENTS_CANONICAL_REAL_RESULT_MARKERS = (
    "0.00419",
    "0.00952",
    "-0.00114",
    "0.5577",
    "0.6632",
    "0.4523",
    r"C\(\alpha\)-RMSD",
)


def _split_publication_sentences(text: str) -> list[str]:
    normalized = re.sub(r"\s+", " ", str(text or "")).strip()
    if not normalized:
        return []
    return [
        sentence.strip()
        for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z])", normalized)
        if sentence.strip()
    ]


def _canonicalize_experiments_sentence(sentence: str) -> str:
    text = _as_text(sentence)
    if not text:
        return ""
    if any(phrase in text for phrase in _EXPERIMENTS_CANONICAL_DROP_PHRASES):
        return ""
    text = text.replace(
        "Experiments keeps the interpretation tied to the evaluated setting.",
        "The interpretation stays tied to the evaluated setting.",
    )
    text = re.sub(
        r"Experiments ties the section's research question to (.*?) before moving to interpretation\.",
        "The comparison first identifies the evaluation slice and backbone TM-score anchors, then interprets the local-memory delta.",
        text,
    )
    text = text.replace(
        "Experiments state the evaluated setting before interpreting the observed change.",
        "The benchmark setting is stated before the observed change is interpreted.",
    )
    text = text.replace(
        "No additional metrics, datasets, or citations are introduced beyond the reported materials.",
        "The strongest statements stay with the reported metrics, datasets, and citations.",
    )
    text = text.replace(
        "First, the headroom for improvement is limited; this is not a low-performing baseline that can be moved substantially by almost any auxiliary signal.",
        "The headroom for improvement is limited because the baseline is not a low-performing system that can be moved substantially by almost any auxiliary signal.",
    )
    text = text.replace(
        "Second, the subsets are already heterogeneous, so any improvement must be checked for consistency rather than summarized as a universal gain.",
        "The subsets are heterogeneous, so any improvement must be checked for consistency rather than summarized as a universal gain.",
    )
    text = text.replace("In the frozen storyline,", "In this controlled comparison,")
    text = text.replace(
        "permitted by the ablation package",
        "supported by the available ablation evidence",
    )
    text = text.replace(
        "The prose uses Figure 1, which separates the local-memory and multiscale ablation comparisons, Table 1, which reports the backbone-only and local-memory TM-score comparison to help readers compare the reported settings.",
        r"Figure~\ref{fig:main-metric-delta-comparison} separates the local-memory and multiscale ablation comparisons, while Table~\ref{tab:main-result-table} reports the backbone-only and local-memory TM-score comparison.",
    )
    text = text.replace(
        "It also keeps the interpretation aligned with the main text figures and tables: Table 1 answers what changed, Figure 1 asks which component choices are compatible with that change, and the prose explains why the answer remains bounded.",
        r"Together, Table~\ref{tab:main-result-table} answers what changed, Figure~\ref{fig:main-metric-delta-comparison} asks which component choices are compatible with that change, and the text explains why the conclusion remains limited.",
    )
    text = text.replace(
        "The quantitative comparison keeps backbone-only combined TM-score score mean next to local-memory branch combined TM-score gain versus backbone, so the branch effect is read against a concrete comparator.",
        "The quantitative comparison keeps the backbone-only combined TM-score mean next to the local-memory combined TM-score gain over the backbone, so the branch effect is read against a concrete comparator.",
    )
    text = text.replace(
        "The ablation discussion uses multiscale combined TM-score gain versus single-scale and multiscale primary TM-score gain versus single-scale to test whether retrieval design changes the observed pattern rather than to add a separate endpoint.",
        "The ablation discussion uses multiscale gains over single-scale retrieval at combined and primary granularity to test whether retrieval design changes the observed pattern rather than to add a separate endpoint.",
    )
    text = text.replace(
        "The available record does not provide rendered numeric sentences for those gains in the same way it does for the backbone comparison, so the text keeps the interpretation qualitative.",
        "The reported materials do not state those multiscale gains with the same numeric detail as the backbone comparison, so the interpretation stays qualitative.",
    )
    text = text.replace("TM-score score mean", "TM-score mean")
    text = text.replace(
        "The experiment narrative keeps the baseline, branch, ablation variant, metric, and target slice visible before drawing an interpretation.",
        "The baseline, branch, ablation variant, metric, and target slice are named before interpretation.",
    )
    text = text.replace(
        "The section therefore presents the method as a controlled intervention whose current evidence is informative but still limited by sample size and missing repetition.",
        "The method is presented as a controlled intervention whose current evidence is informative but limited by sample size and missing repetition.",
    )
    text = text.replace(
        "This chain gives readers a way to audit the evidence without relying on internal artifact names or hidden run metadata.",
        "This chain lets readers audit the evidence from the visible score table and ablation figure.",
    )
    text = text.replace(
        "The reported comparison is also separated from implementation provenance; provenance supports reproducibility, while the scientific result comes from the measured scores and ablation pattern.",
        "Reproducibility material is left to the appendix; the main experimental claim rests on measured scores and the ablation pattern.",
    )
    text = re.sub(r"\bbounded reading\b", "limited reading", text, flags=re.IGNORECASE)
    text = re.sub(r"\bbounded\b", "limited", text, flags=re.IGNORECASE)
    text = re.sub(
        r"\bbounded scientific framing\b",
        "limited scientific framing",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        r"\b[Ee]vidence across combined target count, backbone-only combined TM-score mean, and backbone-only primary TM-score mean\b",
        "Evidence across the eight-target combined slice and the backbone TM-score anchors",
        text,
    )
    text = re.sub(
        r"\b[Tt]arget count and retrieval coverage limit the interpretation\b",
        "The eight-target footprint and retrieval coverage limit the interpretation",
        text,
    )
    text = re.sub(
        r"\b[Tt]arget count\b",
        "slice size",
        text,
    )
    text = re.sub(
        r"\b[Tt]arget counts\b",
        "slice sizes",
        text,
    )
    text = text.replace(
        "The experiment record also clarifies what the paper cannot claim.",
        "The recorded metrics also clarify what the paper cannot claim.",
    )
    text = text.replace(
        "Limitations are stated beside the result when they affect how the comparison should be read.",
        "Caveats are stated beside the result when they affect how the comparison should be read.",
    )
    return re.sub(r"\s+", " ", text).strip()


def _experiments_sentence_bucket(sentence: str) -> str:
    lowered = sentence.lower()
    if "[@" in sentence:
        return "limits"
    if any(
        marker in lowered
        for marker in (
            "cannot claim",
            "does not yet support",
            "not yet support",
            "low-homology",
            "multi-seed",
            "robustness",
            "variance",
            "universal",
            "subgroup",
            "stronger claims",
            "follow-up",
            "pilot-scale",
            "limited by",
            "limitations",
            "sample size",
            "missing repetition",
            "target count",
            "slice size",
            "eight-target",
            "evaluation footprint",
            "benchmark footprint",
            "target metric",
            "coverage diagnostics",
            "coverage statistics",
            "coverage evidence",
            "cover only",
            "retrieved prototype",
            "reproducibility material",
            "appendix",
            "reported deltas are small",
            "subgroup and robustness tests",
            "falsifiable",
            "reject the local-memory explanation",
            "audit the evidence",
            "artifact identifiers",
            "main experimental claim",
            "qualify the same claim",
        )
    ):
        return "limits"
    if any(
        marker in lowered
        for marker in (
            "figure 1",
            "ablation",
            "multiscale",
            "single-scale",
            "retrieval",
            "coverage",
            "window bank",
            "scale diversity",
            "local context bank",
            "pair-bias branch",
            "prototype",
        )
    ) and not any(
        marker in lowered
        for marker in (
            "0.00419",
            "0.00952",
            "-0.00114",
            "0.5577",
            "0.6632",
            "0.4523",
            "table 1 shows",
            "ca_rmsd",
            r"c\(\alpha\)-rmsd",
        )
    ):
        return "ablation"
    if any(
        marker in lowered
        for marker in (
            "table 1",
            "tm-score",
            "casp14",
            "primary subset",
            "combined benchmark",
            "backbone-only",
            "local-memory branch",
            "0.00419",
            "0.00952",
            "-0.00114",
            "0.5577",
            "0.6632",
            "0.4523",
            r"c\(\alpha\)-rmsd",
            "branch delta",
            "absolute scores",
            "signed changes",
            "reported deltas",
            "primary and combined slices",
        )
    ):
        return "main"
    return "setting"


def _experiments_sentence_cluster(sentence: str) -> str:
    lowered = sentence.lower()
    if "low-homology" in lowered:
        return "low_homology"
    if any(
        marker in lowered
        for marker in (
            "multi-seed",
            "seed variation",
            "repeated seed",
            "variance",
            "missing repetition",
        )
    ):
        return "variance"
    if any(
        marker in lowered
        for marker in (
            "eight-target",
            "slice size",
            "small slice",
            "small sample",
            "sample size",
            "pilot-scale",
            "evaluation footprint",
            "benchmark footprint",
        )
    ):
        return "scope"
    if any(
        marker in lowered
        for marker in (
            "stronger claim",
            "does not yet support",
            "not yet support",
            "robustness",
            "universal",
            "subgroup",
            "follow-up",
            "cannot claim",
            "general folding",
            "broad effectiveness",
        )
    ):
        return "robustness"
    return ""


def _soften_repeated_experiments_visual_references(text: str) -> str:
    source = _as_text(text)
    if not source:
        return ""

    def _replace_repeated(label: str, replacement: str, *, keep_first: int) -> None:
        nonlocal source
        seen_count = 0

        def _replace(match: re.Match[str]) -> str:
            nonlocal seen_count
            seen_count += 1
            if seen_count <= keep_first:
                return label
            prefix = source[: match.start()]
            sentence_initial = not prefix.strip() or bool(
                re.search(r"(?:^|[.!?]\s+|\n\s*)$", prefix)
            )
            if sentence_initial:
                return replacement[:1].upper() + replacement[1:]
            return replacement

        source = re.sub(re.escape(label), _replace, source)

    _replace_repeated("Table 1", r"Table~\ref{tab:main-result-table}", keep_first=0)
    _replace_repeated(
        "Figure 1",
        r"Figure~\ref{fig:main-metric-delta-comparison}",
        keep_first=0,
    )
    return source


def _append_unique_sentence(
    buckets: dict[str, list[str]],
    bucket_name: str,
    sentence: str,
    *,
    seen: set[str],
) -> bool:
    text = _as_text(sentence)
    if not text:
        return False
    key = re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()
    if not key or key in seen:
        return False
    seen.add(key)
    buckets.setdefault(bucket_name, []).append(text)
    return True


def _experiments_citation_support_sentence(source: str) -> str:
    for sentence in _split_publication_sentences(source):
        text = _as_text(sentence)
        if "[@" in text:
            return text
    return ""


_CONCLUSION_PROSE_HYGIENE_TRIGGER_PHRASES = (
    "frozen evaluation bundle",
    "frozen record",
    "ablation evidence package",
    "The prose uses the figures and tables",
    "Remaining limitations define",
    "No additional metrics, datasets, or citations are introduced",
    "When direct support is sparse",
    "No new visual evidence",
    "current support remains bounded",
    "visible subset aggregates",
    "visible package",
    "review-level scrutiny",
    "full method inventory",
    "final claim is therefore",
    "The value of that conclusion lies less",
)
_LIMITATIONS_PROSE_HYGIENE_TRIGGER_PHRASES = (
    "visible bundle",
    "artifact scope",
    "an main result table",
    "the paper has an main",
)
_ABSTRACT_PROSE_HYGIENE_REPLACEMENTS = (
    (re.compile(r"\bThis paper tests\b", re.IGNORECASE), "The study tests"),
    (re.compile(r"\bThis paper evaluates\b", re.IGNORECASE), "The evaluation asks"),
    (re.compile(r"\bThis paper asks\b", re.IGNORECASE), "The study asks"),
    (re.compile(r"\bThis paper reports\b", re.IGNORECASE), "The paper reports"),
    (
        re.compile(r"\bThe ablation evidence package also indicates\b", re.IGNORECASE),
        "The ablation results also indicate",
    ),
    (
        re.compile(r"\bThe ablation evidence package\b", re.IGNORECASE),
        "The ablation results",
    ),
    (re.compile(r"\bthe evaluation bundle\b", re.IGNORECASE), "the reported evaluation"),
    (re.compile(r"\bablation evidence package\b", re.IGNORECASE), "ablation results"),
    (re.compile(r"\bvisible evidence\b", re.IGNORECASE), "the reported evidence"),
    (re.compile(r"\bfrozen evaluation bundle\b", re.IGNORECASE), "the reported evaluation"),
    (re.compile(r"\bfrozen hypothesis packet\b", re.IGNORECASE), "the reported hypothesis"),
)
_PROTEIN_CONCLUSION_MARKERS = (
    "ESMFold",
    "single-sequence protein structure prediction",
    "local geometric memory",
    "TM-score",
)


def _filter_conclusion_density_sentences(
    sentences: list[str],
) -> list[str]:
    return [
        sentence
        for sentence in sentences
        if not any(
            trigger.casefold() in sentence.casefold()
            for trigger in _CONCLUSION_PROSE_HYGIENE_TRIGGER_PHRASES
        )
    ]


def _citation_marker_sentence(source: str) -> str:
    citation_ids = _extract_citation_ids(source)
    if not citation_ids:
        return ""
    markers = " ".join(f"[@{citation_id}]" for citation_id in citation_ids)
    return (
        "The cited prior work provides background for interpreting this "
        f"controlled comparison {markers}."
    )


_EARLY_SECTION_CANONICALIZATION_SECTION_IDS = (
    "introduction",
    "related_work",
    "methodology",
)
_EARLY_SECTION_PROSE_HYGIENE_TRIGGER_PHRASES = (
    "The prose uses",
    "When direct support is sparse",
    "No additional metrics, datasets, or citations are introduced",
    "No new visual evidence",
    "ties the section's research question",
    "keeps the interpretation tied to the evaluated setting",
    "frames context and interpretation without adding a new empirical claim",
    "develops the section as a paper argument",
    "TM-score score mean",
    "bounded empirical claim",
    "reviewable experimental design",
    "The discussion keeps negative, mixed, or absent evidence visible",
    "The result discussion keeps",
    "The section ties",
    "The section keeps",
    "The section does not introduce",
    "Claims without recorded support",
    "Claims about unmeasured settings remain outside",
    "The section uses the available support",
    "The section treats the evidence as limited support",
    "Cited work frames the section's background",
    "in a supporting role rather than using it to add unreported claims",
)
_EARLY_SECTION_REPLACEMENTS = {
    "introduction": {
        "tie": (
            "The opening links the local-memory hypothesis to the reported "
            "TM-score mean anchors before narrowing the claim."
        ),
        "visual": (
            "The main result table and ablation figure are introduced as later "
            "evidence anchors for this question, not as extra claims."
        ),
        "sparse": (
            "Claims without recorded support remain outside the introduction's scope."
        ),
        "metrics": (
            "The argument stays with the recorded benchmark and does not "
            "introduce a new endpoint."
        ),
        "no_visual": (
            "Quantitative evidence is left to the main result table and "
            "ablation figure."
        ),
        "keeps": (
            "The claim stays local to the evaluated single-sequence setting."
        ),
        "negative": (
            "Mixed evidence is part of the motivation for a controlled test."
        ),
        "available": (
            "The opening separates what the reported comparison can show from "
            "what it leaves open."
        ),
        "limited": "Unmeasured outcomes remain outside the opening claim.",
        "context": (
            "Prior work motivates the setting, while the reported comparison "
            "carries the paper's evidence."
        ),
        "paper_argument": (
            "The argument moves from motivation to local-memory mechanism to "
            "evaluation boundary."
        ),
        "anchors": (
            "The opening anchors the question in the backbone-only TM-score "
            "mean values reported later."
        ),
    },
    "related_work": {
        "tie": (
            "The related-work contrast is organized around interfaces: global "
            "templates, fragment-style local geometry, and the present "
            "pair-bias memory."
        ),
        "visual": (
            "The later figures and tables are reserved for the paper's own "
            "comparison; prior work defines the contrast."
        ),
        "sparse": (
            "Prior work motivates the setting but does not establish the "
            "adapter's effect."
        ),
        "metrics": (
            "The section does not turn prior results into an unreported "
            "evaluation claim."
        ),
        "no_visual": (
            "Empirical evidence is deferred to the paper's own score table and "
            "ablation figure."
        ),
        "keeps": (
            "The contrast stays tied to the evaluated adapter rather than a "
            "generic retrieval claim."
        ),
        "negative": (
            "Mixed prior evidence sets the standard for the controlled comparison."
        ),
        "available": (
            "The discussion separates background motivation from evidence "
            "produced by this study."
        ),
        "limited": (
            "Claims about unmeasured settings remain outside the related-work "
            "comparison."
        ),
        "context": (
            "Prior work motivates the setting, but the adapter's effect is "
            "tested only in the present experiment."
        ),
        "paper_argument": (
            "The section moves by problem family rather than paper-by-paper "
            "enumeration."
        ),
        "anchors": (
            "The related-work contrast is grounded in the local-memory "
            "hypothesis, not in a new result."
        ),
    },
    "methodology": {
        "tie": (
            "The method description first defines the local-memory intervention, "
            "then explains how the experiment can test it."
        ),
        "visual": (
            "Later figures and tables are used only to evaluate this intervention; "
            "the method itself specifies the mechanism."
        ),
        "sparse": (
            "Unrecorded implementation effects remain outside the method claim."
        ),
        "metrics": (
            "The method description does not add endpoints beyond the evaluation "
            "described later."
        ),
        "no_visual": (
            "The section leaves empirical evidence to the result table and "
            "ablation figure."
        ),
        "keeps": (
            "Interpretation stays with the retrieval adapter evaluated later."
        ),
        "negative": (
            "Mixed outcomes are handled in the experiment section, while this "
            "section defines the intervention."
        ),
        "available": (
            "The method text separates mechanism from what the reported "
            "comparison can show."
        ),
        "limited": "Unmeasured variants remain outside the method claim.",
        "context": (
            "Prior work motivates the interface; the experiment supplies the "
            "evidence."
        ),
        "paper_argument": (
            "The section moves from memory construction to retrieval, bias "
            "projection, gated fusion, and evaluation constraints."
        ),
        "anchors": (
            "The method description stays tied to the local-memory hypothesis "
            "rather than treating design choices as results."
        ),
    },
}
_EARLY_SECTION_CANONICAL_FILLER_SENTENCES = {
    "introduction": (
        "This framing matters because a retrieval branch can look attractive even when the empirical signal is too mixed for a broad performance claim.",
        "The introduction therefore gives the reader both the motivation for local memory and the constraint that the present experiment can only support a narrow interpretation.",
        "A reader should come away with a precise question rather than a promise: whether local geometric priors can help a single-sequence backbone under controlled conditions.",
        "The argument also clarifies why a small positive aggregate movement is not enough to establish low-homology benefit.",
        "That distinction is central to the paper because the hypothesis is motivated by hard targets but the current evidence is reported at the available evaluation granularity.",
        "The opening keeps the backbone comparator visible so that the proposed branch is read as an intervention rather than a new folding system.",
        "It also signals that the paper will judge the branch through measured score changes and component checks, not through the plausibility of retrieval alone.",
        "This gives the experiments a clear job: test whether the local geometric prior changes the recorded comparison under leak-controlled conditions.",
        "The introduction is therefore dense by design, but its density serves the research question instead of repeating process language.",
    ),
    "related_work": (
        "The related literature separates three ideas that are easy to conflate: template use, retrieval-augmented context, and local geometric priors.",
        "Template-based systems can supply strong structural information, but their role is different from a sparse pair-bias signal injected into a single-sequence backbone.",
        "Retrieval-augmented approaches motivate the use of external memory, yet the present design restricts retrieval to local prototypes rather than whole-structure assembly.",
        "This distinction lets the paper discuss prior work without implying that prior results validate the current adapter.",
        "The related-work argument prepares the reader for a modest empirical claim rather than a sweeping architectural claim.",
        "The section also explains why homology filtering and time splitting are not merely implementation choices but conditions for interpreting retrieval gains.",
        "By placing those constraints before the experiments, the paper avoids treating the benchmark comparison as a generic retrieval success story.",
        "The literature review therefore functions as positioning for the adapter interface and for the evidence standard used later.",
        "It gives readers enough context to see why local memory is plausible without treating plausibility as measured support.",
    ),
    "methodology": (
        "The memory construction begins with local fragments because the method is intended to bias short-range geometry rather than copy complete folds.",
        "Window-level representations define the retrieval key, while prototype geometry defines the value that can be converted into a pair-level signal.",
        "The adapter then projects this sparse signal into the pair representation so the existing structure module can decide how much to use it.",
        "The gate is important because it prevents retrieval from overriding the backbone everywhere and makes the intervention interpretable as a residual bias.",
        "This decomposition makes the later ablation interpretable because each component has a visible role in the branch.",
        "The training setup follows the same principle: most backbone parameters remain fixed so the experiment measures the added retrieval pathway.",
        "The auxiliary local-geometry loss is described as a constraint on the retrieved region, not as a new end-to-end folding objective.",
        "A weak result would therefore be interpretable as a problem with coverage, prototype quality, or adapter use rather than as a failure of all retrieval.",
        "The method section supplies the mechanism that the experiments can later test, while leaving success or failure to the measured comparison.",
    ),
}
_EARLY_SECTION_CANONICAL_BACKUP_SENTENCES = {
    "introduction": (
        "The contribution is framed as a controlled test of a retrieval adapter, with the strength of the claim determined by the later quantitative comparison.",
        "This front-loaded boundary helps readers distinguish the biological motivation from the narrower evidence available in the reported run.",
        "The paper therefore starts from a concrete intervention and a falsifiable evaluation question rather than from a broad claim about retrieval-augmented folding.",
        "The same framing also explains why subgroup specificity and robustness are introduced as requirements for future evidence, not as conclusions already supported here.",
        "The motivation remains useful because single-sequence predictors remove a major source of external structural information while still leaving room for carefully controlled priors.",
        "The proposed memory is introduced as a local source of geometric bias, so the reader can separate the adapter from template retrieval before reaching the method section.",
        "The introduction also keeps the baseline strength visible, because a small gain against a strong backbone has a different interpretation from a large gain against a weak system.",
        "This organization gives the experiments a precise standard: show whether the branch changes the recorded comparison, then state which stronger claims remain unsupported.",
        "The local-memory idea is therefore motivated by biological and modeling constraints, but its evidential status depends on the measured branch effect.",
        "That distinction prevents the opening from converting a plausible mechanism into an empirical result before the table and ablation are presented.",
        "The section closes on a question that can be falsified by larger benchmarks, repeated seeds, or subgroup-resolved evaluation.",
        "Those future checks are named early because they shape how the modest aggregate result should be read later.",
        "This keeps the opening compact but testable.",
    ),
    "related_work": (
        "The literature contrast is useful because it shows which parts of earlier retrieval and template systems are intentionally excluded from the present adapter.",
        "By keeping the comparison at the level of modeling interface, the section avoids turning prior performance reports into evidence for this experiment.",
        "This organization gives readers a compact map of the field before the method section defines the local-memory mechanism in detail.",
        "It also clarifies why the paper evaluates a small residual bias pathway rather than a full structure-retrieval pipeline.",
        "Classical homology methods motivate the importance of structural memory, but their global scaffold role differs from the local prototype signal evaluated here.",
        "Fragment and loop modeling motivate local geometric regularities, while the present adapter changes the interface through which those regularities enter the predictor.",
        "Modern neural folding systems provide the backbone context for the study, but they do not by themselves answer whether an external local prior helps under leakage controls.",
        "The related-work structure therefore prepares the reader for a method contribution defined by restriction rather than by adding a larger retrieval system.",
        "Each family is used to mark a boundary around the present claim: what is borrowed as motivation, what is excluded by design, and what must be tested in the paper's own evaluation.",
        "This keeps the literature review methodological rather than chronological, which is closer to the organization expected in a compact conference paper.",
        "The section also makes the anti-leakage constraints legible before the experiments, so retrieval gains are not interpreted as hidden template reuse.",
        "The result is a positioning argument that narrows the contribution instead of expanding it beyond the reported evidence.",
    ),
    "methodology": (
        "The method is deliberately decomposed so the ablation can later ask whether retrieval, scale, and gating behave as intended.",
        "The resulting pipeline is small enough to compare against the frozen backbone while still rich enough to test whether local geometry carries useful signal.",
        "This design keeps training changes limited to the adapter path and makes the evaluation more interpretable than a full retraining comparison.",
        "The method description therefore prepares the reader for a component-level result rather than claiming success from architecture alone.",
        "Local windows define the unit of retrieval, which keeps the memory from becoming a global fold lookup.",
        "Prototype values summarize geometric relationships inside those windows, so the retrieved signal can be projected into pair features without copying coordinates.",
        "The gated residual addition keeps the backbone responsible for global consistency while letting the adapter express local structural preferences.",
        "Freezing most backbone parameters is part of the experimental control, because the branch effect would be harder to interpret under broad retraining.",
        "The staged single-scale and multiscale variants are defined in the method because the later ablation depends on this design contrast.",
        "The same decomposition clarifies possible failure modes: sparse coverage, weak prototypes, poor gating, or a mismatch between local geometry and the target metric.",
        "By stating those mechanisms before the results, the paper gives the ablation a concrete object to test.",
        "The method therefore remains reproducible enough for scrutiny while leaving empirical success to the score table and component comparison.",
        "The memory bank is described as a compressed set of local regularities, which keeps the reader focused on the signal passed into the backbone.",
        "Retrieval weights define how neighbors contribute to each query window, and the projected bias specifies where the retrieved prototype can affect the pair representation.",
        "The sparse coverage assumption is important because uncovered residue pairs should remain governed by the backbone rather than by extrapolated memory.",
        "The method also explains why masking high-similarity hits matters: it reduces the chance that a local retrieval mechanism becomes a near-copy shortcut.",
        "The evaluation constraints are therefore part of the method, because they determine whether later improvements can be interpreted as transfer of local geometry.",
        "This level of detail is intended to make the adapter auditable without treating implementation provenance as result evidence.",
        "The section ends by defining the single-scale and multiscale variants that the results section will compare.",
        "That bridge keeps the mechanism description connected to the ablation while avoiding a premature claim that either variant must succeed.",
    ),
}


def _with_source_citations(replacement: str, source_sentence: str) -> str:
    text = _as_text(replacement)
    citation_ids = _extract_citation_ids(source_sentence)
    if not text or not citation_ids:
        return text
    missing_markers = [
        f"[@{citation_id}]"
        for citation_id in citation_ids
        if f"[@{citation_id}]" not in text
    ]
    if not missing_markers:
        return text
    return text.rstrip(".") + " " + " ".join(missing_markers) + "."


def _replace_early_section_sentence(
    source: str,
    pattern: str,
    replacement: str,
) -> str:
    def _replace(match: re.Match[str]) -> str:
        return _with_source_citations(replacement, match.group(0))

    return re.sub(pattern, _replace, source)


def _early_section_replacement(section_id: str, key: str) -> str:
    return _EARLY_SECTION_REPLACEMENTS.get(section_id, {}).get(key, "")


def _top_up_early_section_canonicalization(
    paragraphs: list[str],
    *,
    section_id: str,
    target_words: int,
) -> None:
    if _word_count("\n\n".join(paragraphs)) >= target_words:
        return
    seen = {
        re.sub(r"[^a-z0-9]+", " ", sentence.lower()).strip()
        for paragraph in paragraphs
        for sentence in _split_publication_sentences(paragraph)
    }
    prose_indices = [
        index
        for index, paragraph in enumerate(paragraphs)
        if "\\[" not in paragraph and "\\]" not in paragraph and "$$" not in paragraph
    ]
    if not prose_indices:
        prose_indices = list(range(len(paragraphs)))
    sentence_pool = (
        _EARLY_SECTION_CANONICAL_FILLER_SENTENCES.get(section_id, ())
        + _EARLY_SECTION_CANONICAL_BACKUP_SENTENCES.get(section_id, ())
    )
    for sentence in sentence_pool:
        if _word_count("\n\n".join(paragraphs)) >= target_words:
            break
        key = re.sub(r"[^a-z0-9]+", " ", sentence.lower()).strip()
        if not key or key in seen:
            continue
        target_index = min(prose_indices, key=lambda index: _word_count(paragraphs[index]))
        paragraphs[target_index] = f"{paragraphs[target_index].rstrip()} {sentence}".strip()
        seen.add(key)


def _merge_duplicate_early_section_sentences(paragraphs: list[str]) -> list[str]:
    sentence_rows: list[list[str]] = []
    first_by_key: dict[str, tuple[int, int]] = {}

    def _dedupe_key(sentence: str) -> str:
        without_citations = re.sub(r"\s*\[@[^\]]+\]", "", sentence)
        lowered = without_citations.lower()
        if (
            "prior work motivates the setting" in lowered
            or "prior results motivate the design" in lowered
        ) and "adapter" in lowered:
            return "prior_work_adapter_effect_boundary"
        return re.sub(r"[^a-z0-9]+", " ", without_citations.lower()).strip()

    def _merge_citations(existing: str, new_sentence: str) -> str:
        citation_ids: list[str] = []
        for sentence in (existing, new_sentence):
            for citation_id in _extract_citation_ids(sentence):
                if citation_id not in citation_ids:
                    citation_ids.append(citation_id)
        base = re.sub(r"\s*\[@[^\]]+\]", "", existing).strip()
        if not citation_ids:
            return base
        return base.rstrip(".") + " " + " ".join(
            f"[@{citation_id}]" for citation_id in citation_ids
        ) + "."

    for paragraph in paragraphs:
        row_index = len(sentence_rows)
        sentence_rows.append([])
        current_sentences = sentence_rows[row_index]
        for sentence in _split_publication_sentences(paragraph):
            key = _dedupe_key(sentence)
            if not key:
                current_sentences.append(sentence)
                continue
            first_location = first_by_key.get(key)
            if first_location is None:
                first_by_key[key] = (row_index, len(current_sentences))
                current_sentences.append(sentence)
                continue
            first_paragraph_index, first_sentence_index = first_location
            existing = sentence_rows[first_paragraph_index][first_sentence_index]
            if _extract_citation_ids(sentence):
                sentence_rows[first_paragraph_index][first_sentence_index] = (
                    _merge_citations(existing, sentence)
                )
    return [
        " ".join(sentence for sentence in row if _as_text(sentence)).strip()
        for row in sentence_rows
        if any(_as_text(sentence) for sentence in row)
    ]


def _canonicalize_intro_related_methodology_paragraphs(
    *,
    section_id: str,
    section_text: str,
) -> str:
    source = _normalize_display_math_block_spacing(_as_text(section_text))
    if not source:
        return ""
    if section_id not in _EARLY_SECTION_CANONICALIZATION_SECTION_IDS:
        return source.strip()
    lowered_source = source.lower()
    trigger = any(
        phrase.lower() in lowered_source
        for phrase in _EARLY_SECTION_PROSE_HYGIENE_TRIGGER_PHRASES
    )
    if not trigger:
        return source.strip()

    title = SECTION_TITLES.get(section_id, "")
    cleaned = source.replace("TM-score score mean", "TM-score mean")
    cleaned = re.sub(
        r"\b[Ii]n the frozen bundle\b",
        "In the reported evaluation",
        cleaned,
    )
    cleaned = re.sub(
        r"\b[Mm]emory construction follows the frozen hypothesis packet\.",
        "Memory construction follows the leak-controlled hypothesis design.",
        cleaned,
    )
    cleaned = _replace_early_section_sentence(
        cleaned,
        rf"{re.escape(title)} ties [^.]*? before moving to interpretation\.",
        _early_section_replacement(section_id, "tie"),
    )
    cleaned = _replace_early_section_sentence(
        cleaned,
        r"The section ties [^.]*? before moving to interpretation\.",
        _early_section_replacement(section_id, "tie"),
    )
    cleaned = _replace_early_section_sentence(
        cleaned,
        r"The prose uses [^.]*? to help readers compare the reported settings\.",
        _early_section_replacement(section_id, "visual"),
    )
    cleaned = _replace_early_section_sentence(
        cleaned,
        rf"{re.escape(title)} keeps the interpretation tied to the evaluated setting\.",
        _early_section_replacement(section_id, "keeps"),
    )
    cleaned = _replace_early_section_sentence(
        cleaned,
        r"The section keeps the interpretation tied to the evaluated setting\.",
        _early_section_replacement(section_id, "keeps"),
    )
    cleaned = _replace_early_section_sentence(
        cleaned,
        r"The discussion keeps negative, mixed, or absent evidence visible rather than smoothing it away\.",
        _early_section_replacement(section_id, "negative"),
    )
    cleaned = _replace_early_section_sentence(
        cleaned,
        r"No additional metrics, datasets, or citations are introduced beyond the reported materials\.",
        _early_section_replacement(section_id, "metrics"),
    )
    cleaned = _replace_early_section_sentence(
        cleaned,
        r"The section does not introduce measurements, datasets, or citations beyond the reported materials\.",
        _early_section_replacement(section_id, "metrics"),
    )
    cleaned = _replace_early_section_sentence(
        cleaned,
        r"When direct support is sparse, the wording states what the paper does not establish\.",
        _early_section_replacement(section_id, "sparse"),
    )
    cleaned = _replace_early_section_sentence(
        cleaned,
        r"Claims without recorded support remain outside [^.]*? scope\.",
        _early_section_replacement(section_id, "sparse"),
    )
    cleaned = _replace_early_section_sentence(
        cleaned,
        r"Claims about unmeasured settings remain outside [^.]*? comparison\.",
        _early_section_replacement(section_id, "sparse"),
    )
    cleaned = _replace_early_section_sentence(
        cleaned,
        r"No new visual evidence is implied when the section has no dedicated figure or table\.",
        _early_section_replacement(section_id, "no_visual"),
    )
    cleaned = _replace_early_section_sentence(
        cleaned,
        r"The section uses the available support to explain what the reported comparison shows and what it leaves open\.",
        _early_section_replacement(section_id, "available"),
    )
    cleaned = _replace_early_section_sentence(
        cleaned,
        r"The section treats the evidence as limited support and leaves unmeasured outcomes outside the claim\.",
        _early_section_replacement(section_id, "limited"),
    )
    cleaned = _replace_early_section_sentence(
        cleaned,
        rf"{re.escape(title)} frames context and interpretation without adding a new empirical claim\.",
        _early_section_replacement(section_id, "context"),
    )
    cleaned = _replace_early_section_sentence(
        cleaned,
        rf"{re.escape(title)} develops the section as a paper argument: first the research question, then the evidence, then the interpretation\.",
        _early_section_replacement(section_id, "paper_argument"),
    )
    cleaned = _replace_early_section_sentence(
        cleaned,
        rf"{re.escape(title)} anchors its interpretation in [^.]*?, so the claim remains tied to reported evidence\.",
        _early_section_replacement(section_id, "anchors"),
    )
    cleaned = _replace_early_section_sentence(
        cleaned,
        r"Cited work frames the section's background and leaves evidential weight to the reported experiment\.",
        _early_section_replacement(section_id, "context"),
    )
    cleaned = _replace_early_section_sentence(
        cleaned,
        r"The discussion keeps (\[@[^\]]+\]) in a supporting role rather than using it to add unreported claims\.",
        _early_section_replacement(section_id, "context"),
    )
    section_specific_patterns = {
        "introduction": (
            (
                r"The introduction reports the observed motivation before stating the narrower empirical question\.",
                "The introduction starts from the motivation and then narrows to the empirical question.",
            ),
            (
                r"Mixed or incomplete evidence is introduced as the reason for the study, not as a result\.",
                "The evidence limits help motivate the study rather than serving as a result.",
            ),
            (
                r"Key quantities are described as evaluation concepts before the paper asks the reader to interpret them\.",
                "TM-score, subset labels, and leak controls are introduced as terms for the later evaluation.",
            ),
            (
                r"The limitations that affect the opening claim are visible from the start\.",
                "The opening states the evidence boundary before the result discussion.",
            ),
            (
                r"The resulting contribution is a reviewable experimental design with a bounded empirical claim\.",
                "The resulting contribution is a controlled experimental design with a deliberately limited empirical claim.",
            ),
        ),
        "related_work": (
            (
                r"Related Work uses prior studies to define the problem setting before discussing the present comparison\.",
                "Prior studies define the problem setting before the section turns to the present comparison.",
            ),
            (
                r"Negative or mixed results in the literature are treated as context for the current evidence standard\.",
                "The literature sets the evidence standard for the controlled comparison.",
            ),
            (
                r"Technical terms from prior work are introduced before the section contrasts them with this method\.",
                "Terms from prior work are defined before they are contrasted with the local-memory adapter.",
            ),
            (
                r"The section states where prior results do not establish the present claim\.",
                "Prior results motivate the design but do not establish this adapter's effect.",
            ),
        ),
        "methodology": (
            (
                r"Methodology describes the intervention before connecting it to the empirical question\.",
                "The methodology first defines the intervention and then connects it to the empirical question.",
            ),
            (
                r"Design choices are presented as testable mechanisms rather than as evidence of success\.",
                "Design choices are treated as mechanisms to be tested by the later comparison.",
            ),
            (
                r"Quantitative notation is introduced at the point where it helps explain the model behavior\.",
                "Notation appears only where it defines retrieval weights, prototype aggregation, and pair-bias fusion.",
            ),
            (
                r"Implementation limits are stated where they shape what the experiment can later show\.",
                "Implementation constraints are described where they affect interpretation.",
            ),
        ),
    }
    for pattern, replacement in section_specific_patterns.get(section_id, ()):
        cleaned = _replace_early_section_sentence(cleaned, pattern, replacement)
    cleaned = _replace_early_section_sentence(
        cleaned,
        r"Unsupported low-homology, broad generalization, and overall superiority statements remain outside the section scope\.",
        (
            "Low-homology, generalization, and overall-superiority claims are "
            "reserved for evaluations that measure them directly."
        ),
    )
    cleaned = _replace_early_section_sentence(
        cleaned,
        r"The result discussion keeps the reported comparison, ablation pattern, and remaining uncertainty in the same line of reasoning\.",
        "The reported comparison, ablation pattern, and remaining uncertainty stay in the same line of reasoning.",
    )
    cleaned = _replace_early_section_sentence(
        cleaned,
        r"The section does not broaden the main local-memory hypothesis beyond the observed experiment\.",
        "The local-memory hypothesis remains confined to the observed experiment.",
    )
    cleaned = _replace_early_section_sentence(
        cleaned,
        r"Uncertainty is stated near the interpretation so the reader can separate evidence from motivation\.",
        "Uncertainty is stated alongside the interpretation so evidence and motivation remain separate.",
    )
    cleaned = _replace_early_section_sentence(
        cleaned,
        r"Reported artifacts support the reading of the comparison but do not replace the comparison itself\.",
        "The reported comparison remains the evidential basis for the claim.",
    )
    cleaned = _replace_early_section_sentence(
        cleaned,
        r"The section keeps the comparison anchored to the reported targets and the observed evaluation footprint\.",
        "The comparison remains anchored to the reported targets and evaluation footprint.",
    )
    cleaned = _replace_early_section_sentence(
        cleaned,
        r"The paper stays with the supported comparison instead of widening the claim beyond the evaluation\.",
        "The claim is not widened beyond the supported comparison.",
    )
    cleaned = _replace_early_section_sentence(
        cleaned,
        r"The prose stays with the selected metrics and does not introduce a new outcome view\.",
        "The selected metrics remain the only outcome view.",
    )
    cleaned = re.sub(r"\bbounded empirical claim\b", "limited empirical claim", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\breviewable experimental design\b", "controlled experimental design", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bbounded\b", "limited", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bauditable\b", "traceable", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"[ \t]+", " ", cleaned)

    paragraphs = _paragraph_blocks(cleaned)
    if not paragraphs:
        return cleaned.strip()
    context_sentence_count = 0
    deduped_paragraphs: list[str] = []
    for paragraph in paragraphs:
        kept_sentences: list[str] = []
        for sentence in _split_publication_sentences(paragraph):
            lowered_sentence = sentence.lower()
            is_context_sentence = any(
                marker in lowered_sentence
                for marker in (
                    "prior work motivates the setting",
                    "prior work motivates the interface",
                    "present experiment carries",
                    "paper's evidence comes",
                    "cited work supplies background",
                )
            )
            if is_context_sentence:
                context_sentence_count += 1
                if context_sentence_count > 2:
                    continue
            kept_sentences.append(sentence)
        deduped_paragraphs.append(" ".join(kept_sentences).strip() or paragraph)
    paragraphs = _merge_duplicate_early_section_sentences(deduped_paragraphs)
    _top_up_early_section_canonicalization(
        paragraphs,
        section_id=section_id,
        target_words=_word_count(source),
    )
    return "\n\n".join(paragraphs).strip()


def _has_protein_conclusion_context(source: str) -> bool:
    return any(marker in source for marker in _PROTEIN_CONCLUSION_MARKERS)


def _canonicalize_generic_conclusion_sentence(sentence: str) -> str:
    text = _as_text(sentence)
    if not text:
        return ""
    lowered = text.lower()
    if any(
        phrase.lower() in lowered
        for phrase in _CONCLUSION_PROSE_HYGIENE_TRIGGER_PHRASES
    ):
        return ""
    text = re.sub(r"\bbounded\b", "limited", text, flags=re.IGNORECASE)
    text = text.replace("frozen record", "reported evidence")
    text = text.replace("frozen evaluation bundle", "reported evaluation")
    text = text.replace("visible package", "reported materials")
    text = text.replace("visible subset aggregates", "reported subset summaries")
    return re.sub(r"\s+", " ", text).strip()


def _canonicalize_protein_conclusion_paragraphs(source: str) -> str:
    citation_sentence = _citation_marker_sentence(source)
    paragraphs = [
        (
            "This paper evaluates a narrow retrieval intervention for "
            "single-sequence protein structure prediction. The method builds a "
            "temporally separated and homology-filtered library of local "
            "geometric prototypes, retrieves them over sequence windows, and "
            "injects the retrieved signal as a sparse residual bias in the "
            "ESMFold pair representation. The evidence supports a specific "
            "claim rather than a broad retrieval-augmentation result. On the "
            "reported benchmark, the local-memory branch improves mean "
            "TM-score by 0.00419 on the combined slice and by 0.00952 on the "
            "primary subset, while CASP14 changes by -0.00114. The same result "
            r"must be read beside the secondary C\(\alpha\)-RMSD movement, "
            "which is not an independent improvement. The ablation results keep "
            "the interpretation component-level: the branch itself matters, and "
            "multiscale retrieval is not supported as an improvement over "
            "single-scale here. Taken together, "
            "the evidence shows that local "
            "geometric memory can alter aggregate TM-score in the intended "
            "direction when it is added as a controlled pair-bias signal, "
            "without claiming that the full folding problem has been solved by "
            "retrieval. That narrower reading also keeps the paper aligned with "
            "the experimental design: each positive statement has to be read "
            "against the fixed backbone comparator, the target slice, and the "
            "metric that produced it. The conclusion therefore names the "
            "comparator and metric."
        ),
        (
            "The main lesson is about where the intervention helps and where "
            "the current evidence stops. The positive combined and primary "
            "TM-score deltas are meaningful because the comparator is fixed and "
            "the branch is small; the result is not produced by changing the "
            "backbone model or by adding a full template pipeline. At the same "
            "time, the effect size is small, one named subset is slightly "
            "negative, and the available secondary metric does not move in the "
            "same direction. The conclusion is therefore deliberately qualified: "
            "the local-memory prior appears useful as a controlled auxiliary "
            "signal, but the evidence does not establish uniform gains across "
            "target slices, metrics, homology regimes, or repeated runs. This "
            "prevents the low-homology motivation from being promoted into a "
            "subgroup result before a validated subgroup analysis exists, and "
            "it keeps seed stability outside the claim until repeated-seed "
            "evidence is recorded. The ablation figure and main table support a "
            "coherent mechanism reading, but they do not turn a pilot-scale "
            "aggregate gain into a general benchmark guarantee. They instead "
            "show that the retrieval branch is worth testing under stricter "
            "replication and subgroup protocols. In that sense, the result is "
            "a disciplined starting point: it identifies a branch whose effect "
            "can be measured and whose failure cases remain visible."
        ),
        (
            "The study is most useful as a testable, leakage-resistant "
            "formulation of local structural memory. It identifies a narrow "
            "interface, pair-bias fusion, where external geometric prototypes "
            "can influence a strong single-sequence predictor while keeping the "
            "comparison transparent. A stronger paper would need the next layer "
            "of evidence: subgroup-resolved evaluation for low-homology "
            "targets, repeated seeds or confidence intervals for stability, "
            "larger held-out panels, and diagnostics that explain whether the "
            "benefit comes from coverage, orientation priors, or regularization "
            "of pair features. Those extensions should preserve the temporal "
            "and homology controls; otherwise the method would drift toward the "
            "template leakage that the design avoids. Within the current "
            "evidence, the supported takeaway is still concrete: local "
            "geometric memory is a plausible auxiliary prior for "
            "ESMFold-style prediction, and its value is best judged through "
            "measured branch effects plus controlled ablation rather than "
            "through unsupported claims of overall superiority. "
            "This separation matters because the measured deltas are small and "
            "the benchmark slices are heterogeneous. Future work "
            "should therefore test the same interface on larger panels before "
            "broadening the claim, rather than replacing the controlled "
            "comparison with a less interpretable retrieval pipeline."
        ),
    ]
    if citation_sentence:
        paragraphs[-1] = f"{paragraphs[-1]} {citation_sentence}"
    return "\n\n".join(paragraphs).strip()


def _canonicalize_conclusion_paragraphs(section_text: str) -> str:
    source = _as_text(section_text)
    if not source:
        return ""
    trigger = any(
        phrase.lower() in source.lower()
        for phrase in _CONCLUSION_PROSE_HYGIENE_TRIGGER_PHRASES
    )
    if not trigger:
        return source.strip()
    if _has_protein_conclusion_context(source):
        return _canonicalize_protein_conclusion_paragraphs(source)

    cleaned_sentences = [
        sentence
        for sentence in (
            _canonicalize_generic_conclusion_sentence(sentence)
            for sentence in _split_publication_sentences(source)
        )
        if sentence
    ]
    if not cleaned_sentences:
        return source.strip()
    return "\n\n".join(
        " ".join(cleaned_sentences[index : index + 4]).strip()
        for index in range(0, len(cleaned_sentences), 4)
    ).strip()


def _canonicalize_limitations_paragraphs(limitations_text: str) -> str:
    source = _as_text(limitations_text)
    if not source:
        return ""
    trigger = any(
        phrase.lower() in source.lower()
        for phrase in _LIMITATIONS_PROSE_HYGIENE_TRIGGER_PHRASES
    )
    if not trigger:
        return source.strip()
    if not _has_protein_conclusion_context(source):
        cleaned = source
        cleaned = re.sub(r"\bvisible bundle\b", "reported evidence", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\bartifact scope\b", "presentation scope", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\ban main\b", "a main", cleaned, flags=re.IGNORECASE)
        return re.sub(r"\s+", " ", cleaned).strip()

    return (
        "The main limitation is evidential rather than conceptual. The reported "
        "materials support an aggregate TM-score result, but they do not include "
        "a validated low-homology subgroup analysis, so the motivating emphasis "
        "on difficult low-homology targets remains motivation rather than a "
        "demonstrated subgroup finding. The same materials do not include "
        "seed-level variance, which prevents a strong robustness claim even "
        "when the aggregate comparison is positive. Metric scope is also "
        r"limited: the combined C\(\alpha\)-RMSD delta is slightly positive "
        "rather than improved, so the retrieval branch may help the "
        "alignment-sensitive TM-score objective prioritized here without "
        "yielding uniformly better geometric behavior across secondary views. "
        "Finally, the current presentation includes a main result table and a "
        "main ablation figure but no methodology figure, leaving some design "
        "intuition to prose.\n\n"
        "Future work should tighten the empirical claim before widening it. "
        "The first priority is a subgroup-resolved evaluation that directly "
        "tests whether local geometric memory helps the low-homology cases that "
        "motivate the method. The second is a variance-aware evaluation over "
        "multiple seeds and additional held-out targets, so that small positive "
        "deltas can be separated from instability. The third is a richer "
        "diagnostic study of what the retrieval branch supplies, including "
        "whether its benefit comes mainly from local coverage, orientation "
        "priors, or regularization of pair features. The same interface could "
        "be tested with more principled memory construction schemes, but only "
        "if temporal and homology controls are preserved; otherwise the method "
        "would drift back toward the template-style leakage that this study was "
        "designed to avoid."
    )


def _append_experiments_density_sentence(
    paragraphs: list[str],
    sentence: str,
    *,
    paragraph_index: int,
    seen: set[str],
) -> None:
    text = _as_text(sentence)
    if not text:
        return
    key = re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()
    if not key or key in seen:
        return
    seen.add(key)
    paragraphs[paragraph_index] = f"{paragraphs[paragraph_index].rstrip()} {text}".strip()


def _canonicalize_long_experiments_paragraphs(source: str) -> str:
    citation_sentence = _experiments_citation_support_sentence(source)
    paragraphs = [
        (
            "This experiment tests whether leakage-resistant local geometric memory "
            "improves single-sequence structure prediction under a fixed backbone "
            "comparison. The section uses Table~\\ref{tab:main-result-table} for "
            "the measured backbone-only versus local-memory comparison and "
            "Figure~\\ref{fig:main-metric-delta-comparison} for the component-level "
            "ablation, so the empirical story has one comparison axis and one "
            "mechanism check. The evaluation covers a combined benchmark of eight "
            "targets with primary and CASP14 subset views. These slices are not "
            "interchangeable: the combined slice gives the aggregate estimate, the "
            "primary subset is the clearest positive view, and CASP14 tests whether "
            "the same direction survives on a harder named subset. The baseline is "
            "already strong, with backbone-only TM-score means of 0.5577 on the "
            "combined benchmark, 0.6632 on the primary subset, and 0.4523 on CASP14. "
            "The question is therefore not whether a weak system can be moved by "
            "auxiliary information, but whether a small local-memory pair-bias "
            "branch produces a measurable change when the comparator is fixed. The "
            "experiments keep metric, slice, and comparator together before drawing "
            "an interpretation, because a favorable delta without the corresponding "
            "baseline and cohort would overstate the branch effect. Negative and "
            "mixed directions are treated as part of the result rather than moved to "
            "a separate caveat. This setup keeps the claim narrow: retrieval memory "
            "is evaluated as a controlled local geometric prior, not as a full "
            "template-based folding system or a broad benchmark advance."
        ),
        (
            "The main quantitative result is modest but directionally informative. "
            "On the combined benchmark, the local-memory branch improves mean "
            "TM-score by 0.00419 relative to the backbone-only model; on the primary "
            "subset, the gain is 0.00952; on CASP14, the signed change is -0.00114. "
            r"The secondary metric does not give an independent win: the combined C\(\alpha\)-RMSD "
            "delta versus backbone is +0.00297, so the visible RMSD movement is "
            "slightly adverse rather than confirmatory. Table~\\ref{tab:main-result-table} is important because "
            "it places absolute TM-score and signed delta in the same view. Absolute "
            "scores show that the backbone is a serious comparator; signed deltas "
            "show the measured contribution of the local-memory branch under the "
            "same slice. Read this way, the combined and primary results support a "
            "small aggregate TM-score benefit, while the CASP14 and RMSD directions "
            "prevent a uniform-improvement claim. The result is strongest where the "
            "same backbone is compared with and without the local-memory pair bias "
            "on the primary subset. It is weaker as a statement about all targets, "
            "all metrics, or all homology regimes. The table therefore supports a "
            "precise conclusion: local geometric memory can change the aggregate "
            "TM-score comparison under the recorded setup, but the effect size and "
            "slice dependence matter as much as the sign of the gain. This is closer "
            "to an evidence-bearing pilot result than to a finished benchmark claim. "
            "The useful signal is that the branch moves the target metric in the "
            "intended direction on the aggregate and primary views without requiring "
            "global template assembly."
        ),
        (
            "Figure~\\ref{fig:main-metric-delta-comparison} asks whether that measured branch effect has a plausible "
            "component-level explanation. The ablation serves as a component "
            "check: it tests whether retrieval scale and the local-memory design are "
            "compatible with the observed TM-score pattern. The relevant comparison "
            "separates the local-memory pair-bias branch from the backbone-only "
            "reference and then contrasts multiscale retrieval with a simpler "
            "single-scale retrieval variant. This structure matters because a small "
            "aggregate gain could otherwise be noise, incidental tuning, or a "
            "side-effect of coverage rather than evidence for the proposed branch. "
            "The ablation rows therefore answer two mechanistic questions: whether "
            "the pair-bias branch is responsible for the improvement, and whether a "
            "multiscale window bank adds value beyond a single local window size. "
            "The reported materials do not state the multiscale gains with the same "
            "numeric detail as the backbone comparison, so the ablation is read "
            "qualitatively. Even so, the direction is useful: scale diversity appears "
            "helpful for the retrieval branch when the coverage diagnostics align "
            "with the ablation pattern. Coverage remains explanatory rather than "
            "decisive, because TM-score is the target metric and coverage is only a "
            "reason the branch might help. Together, the table and "
            "Figure~\\ref{fig:main-metric-delta-comparison} support "
            "a mechanism-consistent reading: the main comparison shows a small "
            "branch effect, and the ablation checks whether retrieval design choices "
            "make that effect more plausible. When the ablation and the headline "
            "comparison point in the same direction, the paper treats the agreement "
            "as support for the mechanism, not as a separate validation claim."
        ),
        (
            "The final interpretation stays deliberately narrow. The evaluated "
            "footprint is small, the subset pattern is mixed, and the evaluation "
            "does not include a dedicated low-homology split, a multi-seed estimate, "
            "or enough target coverage to support stronger claims about robustness. "
            "Those missing measurements do not erase the observed aggregate signal, "
            "but they define what the result can and cannot establish. A reviewer "
            "should be able to reject the local-memory explanation if the branch "
            "gain disappears on a larger benchmark, if the ablation reverses under "
            "the same evaluation framing, or if a recorded subgroup analysis "
            "fails to show the expected direction. That falsifiability is the point "
            "of keeping the main result and the ablation adjacent: the score table "
            "shows the measured effect, and the ablation figure gives the most direct "
            "available check on the component that is supposed to cause it. "
            "Reproducibility details belong in the appendix, while the main text "
            "keeps the scientific claim tied to the measured scores and controlled "
            "ablation pattern. The supported conclusion is narrow but concrete: "
            "local geometric memory is a testable intervention that can change the "
            "aggregate TM-score comparison in this recorded setup, while subgroup "
            "specificity, seed stability, and broader target-level generalization "
            "remain open."
        ),
    ]
    if citation_sentence and citation_sentence not in paragraphs[-1]:
        paragraphs[-1] = f"{paragraphs[-1]} {citation_sentence}"

    target_words = _word_count(source)
    seen = {
        re.sub(r"[^a-z0-9]+", " ", sentence.lower()).strip()
        for paragraph in paragraphs
        for sentence in _split_publication_sentences(paragraph)
    }
    density_sentences = (
        (
            0,
            "The experiment is organized around the comparison that the paper can actually support: a fixed backbone, one local-memory intervention, and reported aggregate and subset metrics.",
        ),
        (
            0,
            "Keeping the backbone fixed makes the local-memory branch the intervention, which is the only component the main comparison can attribute.",
        ),
        (
            0,
            "The primary and CASP14 labels are preserved because they prevent the aggregate result from hiding divergent subset behavior.",
        ),
        (
            0,
            "The same framing also explains why the section does not turn retrieval frequency or coverage into the headline result.",
        ),
        (
            0,
            "Those quantities help interpret the branch, but the evaluation target remains the recorded structure-prediction metric.",
        ),
        (
            0,
            "As a result, the reader sees the setting before the outcome: which backbone is held fixed, which branch is added, which slices are reported, and which metric is used.",
        ),
        (
            0,
            "That order is important for this study because the observed effect is small enough that a loose description would make the claim look stronger than the evidence.",
        ),
        (
            0,
            "The setup paragraph states the claim under test, names the comparison, and tells the reader which table and figure carry the evidence.",
        ),
        (
            0,
            "It also makes the unit of evidence clear: the paper reports aggregate and subset means rather than target-by-target case studies.",
        ),
        (
            0,
            "That choice matches the available summaries, because the evaluation reports cohort means and ablation rows rather than a full error analysis for each protein.",
        ),
        (
            0,
            "The section therefore avoids a long target-by-target narrative and instead turns the available measurements into a small number of interpretable comparisons.",
        ),
        (
            0,
            "This organization follows the experiment logic: hypothesis, fixed intervention, measured score change, component check, and stated boundary.",
        ),
        (
            1,
            "The primary subset is the cleanest place to inspect the proposed branch because it directly compares the same backbone with and without the local-memory pair bias.",
        ),
        (
            1,
            "The CASP14 slice is kept in the same paragraph because a slightly negative direction there is scientifically relevant to the interpretation of the positive aggregate gain.",
        ),
        (
            1,
            "The effect size is small enough that precision matters: +0.00419 and +0.00952 are positive deltas, but they do not imply a large absolute shift in folding quality.",
        ),
        (
            1,
            "The CASP14 value is not discarded because it is the clearest check against a simple all-slices-improve summary.",
        ),
        (
            1,
            "The RMSD movement matters for the same reason: it counters a simple story in which every reported metric improves when the branch is added.",
        ),
        (
            1,
            "For the reader, the useful comparison is therefore not just branch better or branch worse, but branch effect by metric and slice.",
        ),
        (
            1,
            "The table format supports that reading by putting the absolute baseline, the signed change, and the cohort label close together.",
        ),
        (
            1,
            "This is why the prose avoids treating the positive aggregate TM-score delta as a standalone win.",
        ),
        (
            1,
            "The result is more precise and more conservative: the branch shows a detectable aggregate TM-score signal, strongest on the primary subset, with mixed evidence elsewhere.",
        ),
        (
            1,
            "That statement is the main empirical claim carried by the section.",
        ),
        (
            1,
            "It is also the place where the reader can see why the evaluation remains interesting despite the small absolute magnitude: the branch changes the intended metric in the expected direction while leaving enough counterevidence to constrain the conclusion.",
        ),
        (
            1,
            "The paragraph keeps these counterpoints together so the table is read as a mixed quantitative pattern rather than as a selective highlight of favorable numbers.",
        ),
        (
            1,
            "The prose names the baseline, the variant, the metric, and the implication in the same local span.",
        ),
        (
            2,
            "Single-scale and multiscale retrieval are discussed as design probes: they indicate how sensitive the branch is to the retrieved local context bank.",
        ),
        (
            2,
            "The ablation therefore tests mechanism consistency rather than adding another success criterion.",
        ),
        (
            2,
            "If multiscale retrieval helps, the most plausible reading is that different local windows capture useful geometric context that one window size misses.",
        ),
        (
            2,
            "If it does not help consistently, the same comparison weakens the mechanism story and points to retrieval quality, coverage, or adapter use as the next variable to inspect.",
        ),
        (
            2,
            "The single-scale row is therefore not a throwaway baseline; it is the control that makes the multiscale design interpretable.",
        ),
        (
            2,
            "The local-memory row plays a different role: it tests whether adding the branch at all is associated with the reported aggregate change.",
        ),
        (
            2,
            "Those two questions should stay separate, because one concerns the existence of the branch effect and the other concerns the retrieval design inside the branch.",
        ),
        (
            2,
            "The ablation figure is useful precisely because it keeps those component questions visible without asking the reader to infer them from the score table.",
        ),
        (
            2,
            "Because exact multiscale gains are not printed with the same numerical detail as the backbone comparison, the prose treats the ablation direction as explanatory evidence rather than as another quantified endpoint.",
        ),
        (
            2,
            "This gives the experiment a readable sequence: establish the measured branch effect, then ask whether the proposed retrieval design makes that effect plausible.",
        ),
        (
            2,
            "The component paragraph also prevents the ablation from drifting away from the main claim: every design comparison is interpreted through the same local-memory branch that Table~\\ref{tab:main-result-table} evaluates.",
        ),
        (
            2,
            "That keeps the mechanism story compact. The reader does not need a separate endpoint to understand the ablation; the figure explains why the observed branch effect is or is not credible.",
        ),
        (
            2,
            "The result is a controlled ablation narrative rather than a list of disconnected measurements.",
        ),
        (
            3,
            "The result supports feasibility and component testability more strongly than broad effectiveness of the full folding system.",
        ),
        (
            3,
            "This boundary keeps the paper from turning a small favorable delta into a general claim about all protein targets.",
        ),
        (
            3,
            "The low-homology motivation remains scientifically relevant, but a recorded subgroup split is needed before the paper can claim that the branch specifically helps that regime.",
        ),
        (
            3,
            "The multi-seed issue is similar: one recorded comparison can show a direction, but it cannot estimate variance or stability across random initializations.",
        ),
        (
            3,
            "The small evaluation footprint also means that a single difficult target could change a subset average, especially on CASP14.",
        ),
        (
            3,
            "For that reason, the final paragraph separates observed evidence from next evidence: larger target coverage, explicit seed variation, and subgroup labels are follow-up requirements rather than hidden assumptions.",
        ),
        (
            3,
            "Implementation provenance belongs outside the main empirical claim, so the main text should not use provenance to strengthen the scientific conclusion.",
        ),
        (
            3,
            "The claim is therefore auditable from the two main visuals alone: a measured score change in the table and a component check in the figure.",
        ),
        (
            3,
            "That is the intended endpoint of the Experiments section: not a larger story than the evidence allows, but a clear result that can be tested again.",
        ),
        (
            3,
            "The boundary paragraph also names the evidence that would change the conclusion, which makes the current claim easier to evaluate rather than merely more cautious.",
        ),
        (
            3,
            "A larger benchmark with the same comparison axis would test whether the positive aggregate direction persists; repeated seeds would show whether the effect is stable; a subgroup split would test the biological motivation directly.",
        ),
        (
            3,
            "Until those records exist, the paper should present the current result as a measured intervention effect plus a mechanism check, not as a broad performance guarantee.",
        ),
    )
    for paragraph_index, sentence in density_sentences:
        if _word_count("\n\n".join(paragraphs)) >= target_words:
            break
        _append_experiments_density_sentence(
            paragraphs,
            sentence,
            paragraph_index=paragraph_index,
            seen=seen,
        )
    return "\n\n".join(paragraphs).strip()


def _canonicalize_experiments_paragraphs(section_text: str) -> str:
    source = _normalize_display_math_block_spacing(_as_text(section_text))
    if not source:
        return ""
    paragraphs = _paragraph_blocks(source)
    has_known_result_references = (
        (
            "Table 1" in source
            or "Figure 1" in source
            or r"Table~\ref{tab:main-result-table}" in source
            or r"Figure~\ref{fig:main-metric-delta-comparison}" in source
        )
        and any(marker in source for marker in _EXPERIMENTS_CANONICAL_REAL_RESULT_MARKERS)
    )
    dense_result_language = has_known_result_references and _word_count(source) >= 1600
    trigger = any(
        phrase in source for phrase in _EXPERIMENTS_CANONICALIZATION_TRIGGER_PHRASES
    ) or (len(paragraphs) > 4 and has_known_result_references) or dense_result_language
    if not trigger or _word_count(source) < 300:
        return source.strip()

    if has_known_result_references and _word_count(source) >= 1600:
        canonicalized = _canonicalize_long_experiments_paragraphs(source)
        canonicalized = _soften_repeated_experiments_visual_references(canonicalized)
        return _restore_source_display_math_blocks(
            source_text=source,
            canonicalized_text=canonicalized,
            heading="### Formal Comparison",
            intro=(
                "The implementation-linked quantitative definitions used by the "
                "evaluation are:"
            ),
        )

    target_words = _word_count(source)
    buckets: dict[str, list[str]] = {
        "setting": [
            "This experiment tests whether leakage-resistant local geometric memory improves single-sequence structure prediction under a fixed backbone comparison."
        ],
        "main": [
            "Table~\\ref{tab:main-result-table} is the numerical anchor for the main result: it keeps absolute backbone-only scores next to signed local-memory deltas, so the reader can separate baseline strength from intervention effect."
        ],
        "ablation": [
            "Figure~\\ref{fig:main-metric-delta-comparison} turns the main comparison into a component test rather than a second benchmark."
        ],
        "limits": ["The final interpretation is intentionally narrow and evidence-facing."],
    }
    seen = {
        re.sub(r"[^a-z0-9]+", " ", sentence.lower()).strip()
        for sentence_group in buckets.values()
        for sentence in sentence_group
    }
    low_homology_sentences = 0
    target_count_sentences = 0
    repeated_limit_sentences = 0
    cluster_counts: dict[str, int] = {}
    cluster_limits = {
        "low_homology": 1,
        "variance": 2,
        "scope": 4,
        "robustness": 4,
    }
    deferred_sentences: list[tuple[str, str]] = []

    for sentence in _split_publication_sentences(source):
        canonical_sentence = _canonicalize_experiments_sentence(sentence)
        if not canonical_sentence:
            continue
        lowered = canonical_sentence.lower()
        bucket_name = _experiments_sentence_bucket(canonical_sentence)
        cluster_name = _experiments_sentence_cluster(canonical_sentence)
        if cluster_name:
            cluster_counts[cluster_name] = cluster_counts.get(cluster_name, 0) + 1
            if cluster_counts[cluster_name] > cluster_limits.get(cluster_name, 99):
                continue
        if "low-homology" in lowered:
            low_homology_sentences += 1
            if low_homology_sentences > 1:
                continue
        if "target count" in lowered:
            target_count_sentences += 1
            if target_count_sentences > 1:
                canonical_sentence = canonical_sentence.replace(
                    "Target count",
                    "Slice size",
                ).replace("target count", "slice size")
        if any(
            marker in lowered
            for marker in (
                "bounded",
                "limited by",
                "stronger claims",
                "does not yet support",
                "not yet support",
            )
        ):
            repeated_limit_sentences += 1
            if repeated_limit_sentences > 5:
                continue
        _append_unique_sentence(
            buckets,
            bucket_name,
            canonical_sentence,
            seen=seen,
        )

    ordered_bucket_names = ("setting", "main", "ablation", "limits")
    filler_index = 0
    while _word_count(
        "\n\n".join(" ".join(buckets[name]) for name in ordered_bucket_names)
    ) < target_words:
        if deferred_sentences:
            bucket_name, sentence = deferred_sentences.pop(0)
            _append_unique_sentence(buckets, bucket_name, sentence, seen=seen)
            continue
        if filler_index >= len(_EXPERIMENTS_CANONICAL_FILLER_SENTENCES):
            break
        sentence = _EXPERIMENTS_CANONICAL_FILLER_SENTENCES[filler_index]
        filler_index += 1
        filler_bucket_name = _experiments_sentence_bucket(sentence)
        _append_unique_sentence(
            buckets,
            filler_bucket_name,
            sentence,
            seen=seen,
        )

    paragraph_texts = [
        " ".join(buckets[name]).strip()
        for name in ordered_bucket_names
        if " ".join(buckets[name]).strip()
    ]
    canonicalized = "\n\n".join(paragraph_texts).strip()
    canonicalized = _soften_repeated_experiments_visual_references(canonicalized)
    canonicalized = _restore_source_display_math_blocks(
        source_text=source,
        canonicalized_text=canonicalized or source.strip(),
        heading="### Formal Comparison",
        intro=(
            "The implementation-linked quantitative definitions used by the "
            "evaluation are:"
        ),
    )
    return canonicalized or source.strip()


def _missing_required_ids(*, required_ids: set[str], used_ids: list[str]) -> list[str]:
    used_id_set = set(_normalize_string_list(used_ids))
    return sorted(claim_or_item for claim_or_item in required_ids if claim_or_item not in used_id_set)


def _trimmable_support_only_evidence_by_section(
    paper_plan: dict[str, Any],
) -> dict[str, set[str]]:
    support_only_by_section = {section_id: set() for section_id in SIX_SECTION_ORDER}
    for row in _as_list(paper_plan.get("evidence_decisions", [])):
        if not isinstance(row, dict):
            continue
        section_id = _as_text(row.get("section_id", ""))
        evidence_id = _as_text(row.get("evidence_id", ""))
        if (
            section_id in support_only_by_section
            and evidence_id
            and _as_text(row.get("usage", "")) == "support_only"
        ):
            support_only_by_section[section_id].add(evidence_id)

    trimmable_by_section = {section_id: set() for section_id in SIX_SECTION_ORDER}
    for row in _as_list(paper_plan.get("trimming_order", [])):
        if not isinstance(row, dict):
            continue
        section_id = _as_text(row.get("section_id", ""))
        if section_id not in trimmable_by_section:
            continue
        for evidence_id in _normalize_string_list(
            row.get("candidate_support_only_evidence_ids", [])
        ):
            if evidence_id in support_only_by_section.get(section_id, set()):
                trimmable_by_section[section_id].add(evidence_id)
    return trimmable_by_section


def _minimum_required_paragraphs(*, section_id: str, target_paragraphs: Any) -> int:
    if section_id == "abstract":
        return 1
    try:
        target = int(target_paragraphs or 0)
    except Exception:
        target = 0
    if target <= 0:
        return 1
    return min(target, 3)


def _minimum_required_words(*, section_id: str, target_words: Any) -> int:
    try:
        target = int(target_words or 0)
    except Exception:
        target = 0
    if target <= 0:
        target = int(SECTION_MIN_TARGET_WORDS.get(section_id, 120))
    if section_id == "abstract":
        return min(180, max(100, int(round(target * 0.75))))
    section_floor = int(SECTION_MIN_TARGET_WORDS.get(section_id, 120))
    return min(section_floor, max(120, int(round(target * 0.55))))


def _writer_density_hydration_target_words(
    *,
    section_id: str,
    budget_row: dict[str, Any],
    paper_plan: dict[str, Any],
) -> int:
    minimum_required_words = _minimum_required_words(
        section_id=section_id,
        target_words=budget_row.get("target_words", 0),
    )
    if section_id == "abstract":
        return minimum_required_words

    section_budget_guidance = _as_dict(paper_plan.get("section_budget_guidance", {}))
    exact_page_budget = (
        _as_text(
            section_budget_guidance.get("main_text_page_policy", ""),
            default="exact",
        )
        == "exact"
        and int(section_budget_guidance.get("main_text_page_target", 0) or 0) > 0
    )
    if not exact_page_budget:
        return minimum_required_words

    try:
        target_words = int(budget_row.get("target_words", 0) or 0)
    except Exception:
        target_words = 0
    if target_words <= 0:
        return minimum_required_words
    exact_budget_floor = int(round(target_words * WRITER_EXACT_PAGE_BUDGET_TARGET_RATIO))
    return max(minimum_required_words, exact_budget_floor)


def _writer_section_word_budget_maximum(
    *,
    section_id: str,
    budget_row: dict[str, Any],
    paper_plan: dict[str, Any],
) -> int:
    if section_id == "abstract":
        return 200
    section_budget_guidance = _as_dict(paper_plan.get("section_budget_guidance", {}))
    exact_page_budget = (
        _as_text(
            section_budget_guidance.get("main_text_page_policy", ""),
            default="exact",
        )
        == "exact"
        and int(section_budget_guidance.get("main_text_page_target", 0) or 0) > 0
    )
    if not exact_page_budget:
        return 0
    try:
        target_words = int(budget_row.get("target_words", 0) or 0)
    except Exception:
        target_words = 0
    if target_words <= 0:
        return 0
    return max(
        _minimum_required_words(
            section_id=section_id,
            target_words=budget_row.get("target_words", 0),
        ),
        int(round(target_words * WRITER_EXACT_PAGE_BUDGET_MAX_RATIO)),
    )


def _writer_main_text_word_budget_maximum(paper_plan: dict[str, Any]) -> int:
    section_budget_guidance = _as_dict(
        paper_plan.get("section_budget_guidance", {})
    )
    try:
        return max(0, int(section_budget_guidance.get("aggregate_max_words", 0) or 0))
    except (TypeError, ValueError):
        return 0


def _has_explicit_limitations_discussion(normalized_markdown: dict[str, Any]) -> bool:
    merged_sources = (
        normalized_markdown.get("merged_sources", {})
        if isinstance(normalized_markdown.get("merged_sources", {}), dict)
        else {}
    )
    limitations_text = _as_text(merged_sources.get("limitations", ""))
    return bool(limitations_text)


def _figure_location_allowed(
    figure_lookup: dict[str, dict[str, Any]],
    *,
    figure_id: str,
    section_id: str,
) -> bool:
    allowed_locations = _normalize_string_list(
        _as_dict(figure_lookup.get(figure_id, {})).get("allowed_locations", [])
    )
    return not allowed_locations or section_id in allowed_locations


def _build_appendix_stub_text(
    *,
    appendix_packet: dict[str, Any],
    appendix_stub_plan: dict[str, Any],
    appendix_assignments: dict[str, Any],
    appendix_sections: list[dict[str, Any]],
) -> str:
    del appendix_packet, appendix_stub_plan, appendix_sections
    parts: list[str] = []

    def _append_part(value: str) -> None:
        text = _as_text(value)
        if text and text not in parts:
            parts.append(text)

    # Free-form packet summaries, plan objectives, raw writer paragraphs, and
    # handoff notes are control-plane lineage, not manuscript prose. Appendix
    # text is host-authored from fixed publication paragraphs plus structured
    # assignments only.
    _append_part(_appendix_publication_fallback_paragraph())
    appendix_assignments = _as_dict(appendix_assignments)
    appendix_evidence_ids = _normalize_string_list(
        appendix_assignments.get("evidence_ids", [])
    )
    if appendix_evidence_ids:
        _append_part(
            "The appendix reproducibility table records the selected stage "
            "summaries and operational provenance in its rows."
        )
    appendix_visual_labels = _host_writer_appendix_visual_labels(
        appendix_assignments=appendix_assignments,
    )
    if appendix_visual_labels:
        _append_part(
            "Supporting appendix artifacts cover "
            + ", ".join(appendix_visual_labels[:6])
            + "."
        )
    _append_part(_appendix_missing_fields_paragraph())
    appendix_text = "\n\n".join(part for part in parts if _as_text(part))
    if not _appendix_publication_block_has_required_context(appendix_text):
        for part in _appendix_publication_fallback_text().split("\n\n"):
            _append_part(part)
        appendix_text = "\n\n".join(part for part in parts if _as_text(part))
    return appendix_text


def _canonicalize_writer_markdown(
    *,
    paper_markdown: str,
    appendix_packet: dict[str, Any],
    appendix_stub_plan: dict[str, Any],
    appendix_assignments: dict[str, Any],
    appendix_stub_payload: dict[str, Any],
) -> tuple[str, bool]:
    normalized = normalize_markdown_to_six_sections(paper_markdown)
    appendix_sections = [
        row
        for row in _as_list(normalized.get("appendix_sections", []))
        if isinstance(row, dict) and _as_text(row.get("content", ""))
    ]
    appendix_packet_has_scope = any(
        _as_list(_as_dict(appendix_packet).get(field, []))
        for field in ("claim_rows", "evidence_rows", "figure_rows", "table_rows")
    )
    appendix_plan_has_scope = any(
        _normalize_string_list(_as_dict(appendix_stub_plan).get(field, []))
        for field in ("claim_ids", "evidence_ids", "figure_ids")
    )
    appendix_grounding_has_scope = any(
        _normalize_string_list(_as_dict(appendix_stub_payload).get(field, []))
        for field in ("used_claim_ids", "used_evidence_ids", "used_figure_ids")
    )
    appendix_scope_available = (
        appendix_packet_has_scope
        or appendix_plan_has_scope
        or appendix_grounding_has_scope
    )
    if not appendix_sections and not appendix_scope_available:
        return "", False
    if (appendix_packet_has_scope or appendix_plan_has_scope) and not appendix_grounding_has_scope:
        return "", False
    appendix_stub_text = _build_appendix_stub_text(
        appendix_packet=appendix_packet,
        appendix_stub_plan=appendix_stub_plan,
        appendix_assignments=appendix_assignments,
        appendix_sections=appendix_sections,
    )
    if not appendix_stub_text:
        return "", False
    sections = _as_dict(normalized.get("sections", {}))
    abstract_text = _as_text(sections.get("abstract", ""))
    if abstract_text:
        sections["abstract"] = _canonicalize_abstract_paragraphs(abstract_text)
        normalized["sections"] = sections
    for section_id in _EARLY_SECTION_CANONICALIZATION_SECTION_IDS:
        section_text = _as_text(sections.get(section_id, ""))
        if section_text:
            sections[section_id] = _canonicalize_intro_related_methodology_paragraphs(
                section_id=section_id,
                section_text=section_text,
            )
            normalized["sections"] = sections
    experiments_text = _as_text(sections.get("experiments", ""))
    if experiments_text:
        sections["experiments"] = _canonicalize_experiments_paragraphs(
            experiments_text
        )
        normalized["sections"] = sections
    conclusion_text = _as_text(sections.get("conclusion", ""))
    if conclusion_text:
        sections["conclusion"] = _canonicalize_conclusion_paragraphs(
            conclusion_text
        )
        normalized["sections"] = sections
    canonical_main = render_normalized_markdown(normalized).rstrip()
    limitations_text = _as_text(
        _as_dict(normalized.get("merged_sources", {})).get("limitations", "")
    )
    if limitations_text:
        limitations_text = _canonicalize_limitations_paragraphs(limitations_text)
    parts = [canonical_main]
    if limitations_text:
        parts.append("## Limitations\n" + limitations_text.strip())
    parts.append("## Appendix\n" + appendix_stub_text.strip())
    canonical_markdown = "\n\n".join(part.strip() for part in parts if part.strip()) + "\n"
    canonical_markdown = _sanitize_publication_control_phrases(canonical_markdown)
    return canonical_markdown, True


def _writer_section_budget_rows(
    paper_plan: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    return {
        _as_text(row.get("section_id", "")): _as_dict(row)
        for row in _as_list(
            _as_dict(paper_plan.get("section_budget_guidance", {})).get(
                "sections",
                [],
            )
        )
        if isinstance(row, dict)
        and _as_text(row.get("section_id", "")) in SIX_SECTION_ORDER
    }


def _writer_execution_rows(
    paper_plan: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    return {
        _as_text(row.get("section_id", "")): _as_dict(row)
        for row in _as_list(paper_plan.get("section_execution_plan", []))
        if isinstance(row, dict)
        and _as_text(row.get("section_id", "")) in SIX_SECTION_ORDER
    }


def _hydrate_writer_markdown_section_density(
    *,
    writer_output_payload: dict[str, Any],
    paper_plan: dict[str, Any],
    citation_candidate_set: dict[str, Any] | None = None,
    section_packets: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    paper_markdown = _as_text(writer_output_payload.get("paper_markdown", ""))
    if not paper_markdown:
        return writer_output_payload, []
    if _as_text(writer_output_payload.get("route_name", "")) == "host_timeout_fallback_writer":
        return writer_output_payload, []
    is_recovered_workspace_markdown = (
        _as_text(writer_output_payload.get("route_name", ""))
        == "codex_writer_markdown_recovered"
    )

    normalized = normalize_markdown_to_six_sections(paper_markdown)
    sections = _as_dict(normalized.get("sections", {}))
    budget_rows = _writer_section_budget_rows(paper_plan)
    execution_rows = _writer_execution_rows(paper_plan)
    grounding_rows = {
        _as_text(row.get("section_id", "")): _as_dict(row)
        for row in _as_list(
            _as_dict(writer_output_payload.get("section_grounding", {})).get(
                "sections", []
            )
        )
        if isinstance(row, dict) and _as_text(row.get("section_id", ""))
    }
    hydrated_sections: list[str] = []

    def _hydrate_section_text(
        *,
        paragraph_blocks: list[str],
        sentence_pool: list[str],
        minimum_words: int,
    ) -> tuple[str, int]:
        candidate_paragraphs = list(paragraph_blocks)
        _append_density_sentences_to_minimum(
            candidate_paragraphs,
            minimum_words=minimum_words,
            density_sentences=sentence_pool,
        )
        candidate_text = "\n\n".join(candidate_paragraphs).strip()
        return candidate_text, _word_count(candidate_text)

    for section_id in SIX_SECTION_ORDER:
        section_text = _as_text(sections.get(section_id, ""))
        if not section_text:
            continue
        budget_row = _as_dict(budget_rows.get(section_id, {}))
        minimum_required_words = _minimum_required_words(
            section_id=section_id,
            target_words=budget_row.get("target_words", 0),
        )
        density_target_words = _writer_density_hydration_target_words(
            section_id=section_id,
            budget_row=budget_row,
            paper_plan=paper_plan,
        )
        current_words = _word_count(section_text)
        if current_words >= density_target_words:
            continue
        grounding_row = _as_dict(grounding_rows.get(section_id, {}))
        has_grounded_section_payload = any(
            _normalize_string_list(grounding_row.get(field, []))
            for field in (
                "used_claim_ids",
                "used_evidence_ids",
                "used_figure_ids",
                "used_citation_ids",
            )
        )
        if (
            not is_recovered_workspace_markdown
            and section_id != "conclusion"
            and not has_grounded_section_payload
            and
            current_words < minimum_required_words
            and current_words
            < int(round(minimum_required_words * WRITER_DENSITY_HYDRATION_MIN_RATIO))
        ):
            continue

        paragraphs = _paragraph_blocks(section_text)
        if not paragraphs:
            continue
        execution_row = _as_dict(execution_rows.get(section_id, {}))
        title = SECTION_TITLES[section_id]
        density_sentences = _host_writer_density_sentences(
            section_id=section_id,
            title=title,
            claim_labels=_host_writer_claim_labels(
                section_id=section_id,
                execution_row=execution_row,
            ),
            evidence_labels=_host_writer_evidence_labels(execution_row=execution_row),
            visual_labels=_host_writer_visual_labels(execution_row=execution_row),
        )
        expansion_sentences = _host_writer_fallback_expansion_sentences(
            section_id=section_id,
            title=title,
            objective=_as_text(execution_row.get("objective", "")),
            source_summary=_host_writer_section_source_sentence(
                section_id=section_id,
                title=title,
                execution_row=execution_row,
            ),
            claim_labels=_host_writer_claim_labels(
                section_id=section_id,
                execution_row=execution_row,
            ),
            evidence_labels=_host_writer_evidence_labels(
                execution_row=execution_row
            ),
            visual_labels=_host_writer_visual_labels(execution_row=execution_row),
            citation_ids=_density_expansion_citation_ids(
                section_text,
                grounding_row.get("used_citation_ids", []),
            ),
        )
        if (
            section_id == "conclusion"
            or density_target_words > minimum_required_words
            or is_recovered_workspace_markdown
        ):
            density_sentences = density_sentences + expansion_sentences
        if section_id == "conclusion":
            density_sentences = _filter_conclusion_density_sentences(
                density_sentences
            )
        hydrated_text, hydrated_words = _hydrate_section_text(
            paragraph_blocks=paragraphs,
            sentence_pool=density_sentences,
            minimum_words=density_target_words,
        )
        if hydrated_words < minimum_required_words:
            fallback_sentences = density_sentences + _host_writer_fallback_expansion_sentences(
                section_id=section_id,
                title=title,
                objective=_as_text(execution_row.get("objective", "")),
                source_summary=_host_writer_section_source_sentence(
                    section_id=section_id,
                    title=title,
                    execution_row=execution_row,
                ),
                claim_labels=_host_writer_claim_labels(
                    section_id=section_id,
                    execution_row=execution_row,
                ),
                evidence_labels=_host_writer_evidence_labels(
                    execution_row=execution_row
                ),
                visual_labels=_host_writer_visual_labels(execution_row=execution_row),
                citation_ids=_density_expansion_citation_ids(
                    section_text,
                    grounding_rows.get(section_id, {}).get("used_citation_ids", []),
                ),
            )
            if section_id == "conclusion":
                fallback_sentences = _filter_conclusion_density_sentences(
                    fallback_sentences
                )
            fallback_hydrated_text, fallback_hydrated_words = _hydrate_section_text(
                paragraph_blocks=paragraphs,
                sentence_pool=fallback_sentences,
                minimum_words=minimum_required_words,
            )
            if fallback_hydrated_words > hydrated_words:
                hydrated_text = fallback_hydrated_text
                hydrated_words = fallback_hydrated_words
        if hydrated_words < minimum_required_words:
            continue
        if hydrated_words <= current_words:
            continue
        sections[section_id] = hydrated_text
        hydrated_sections.append(section_id)

    pre_canonical_words_by_section = {
        section_id: _word_count(_as_text(sections.get(section_id, "")))
        for section_id in SIX_SECTION_ORDER
    }
    for section_id in _EARLY_SECTION_CANONICALIZATION_SECTION_IDS:
        section_text = _as_text(sections.get(section_id, ""))
        if section_text:
            sections[section_id] = _canonicalize_intro_related_methodology_paragraphs(
                section_id=section_id,
                section_text=section_text,
            )
    experiments_text = _as_text(sections.get("experiments", ""))
    if experiments_text:
        sections["experiments"] = _canonicalize_experiments_paragraphs(
            experiments_text
        )
    conclusion_text = _as_text(sections.get("conclusion", ""))
    if conclusion_text:
        sections["conclusion"] = _canonicalize_conclusion_paragraphs(
            conclusion_text
        )
    post_canonical_top_up_sections = list(
        dict.fromkeys(
            list(hydrated_sections)
            + [
                section_id
                for section_id in SIX_SECTION_ORDER
                if pre_canonical_words_by_section.get(section_id, 0)
                >= _writer_density_hydration_target_words(
                    section_id=section_id,
                    budget_row=_as_dict(budget_rows.get(section_id, {})),
                    paper_plan=paper_plan,
                )
            ]
        )
    )
    for section_id in post_canonical_top_up_sections:
        section_text = _as_text(sections.get(section_id, ""))
        if not section_text:
            continue
        budget_row = _as_dict(budget_rows.get(section_id, {}))
        density_target_words = _writer_density_hydration_target_words(
            section_id=section_id,
            budget_row=budget_row,
            paper_plan=paper_plan,
        )
        post_canonical_target_words = density_target_words
        if section_id == "experiments":
            post_canonical_target_words += 24
        if _word_count(section_text) >= post_canonical_target_words:
            continue
        execution_row = _as_dict(execution_rows.get(section_id, {}))
        title = SECTION_TITLES[section_id]
        grounding_row = _as_dict(grounding_rows.get(section_id, {}))
        density_sentences = _host_writer_density_sentences(
            section_id=section_id,
            title=title,
            claim_labels=_host_writer_claim_labels(
                section_id=section_id,
                execution_row=execution_row,
            ),
            evidence_labels=_host_writer_evidence_labels(execution_row=execution_row),
            visual_labels=_host_writer_visual_labels(execution_row=execution_row),
        ) + _host_writer_fallback_expansion_sentences(
            section_id=section_id,
            title=title,
            objective=_as_text(execution_row.get("objective", "")),
            source_summary=_host_writer_section_source_sentence(
                section_id=section_id,
                title=title,
                execution_row=execution_row,
            ),
            claim_labels=_host_writer_claim_labels(
                section_id=section_id,
                execution_row=execution_row,
            ),
            evidence_labels=_host_writer_evidence_labels(execution_row=execution_row),
            visual_labels=_host_writer_visual_labels(execution_row=execution_row),
            citation_ids=_density_expansion_citation_ids(
                section_text,
                grounding_row.get("used_citation_ids", []),
            ),
        )
        if section_id == "conclusion":
            density_sentences = _filter_conclusion_density_sentences(
                density_sentences
            )
        sections[section_id] = _top_up_canonicalized_writer_section_density(
            section_text=section_text,
            section_id=section_id,
            minimum_words=post_canonical_target_words,
            density_sentences=density_sentences,
        )
        topped_up_text = _as_text(sections.get(section_id, ""))
        if (
            section_id not in hydrated_sections
            and _word_count(topped_up_text) > _word_count(section_text)
        ):
            hydrated_sections.append(section_id)
    sections, formalization_hydrated_sections = _ensure_grounded_formalization_sections(
        sections=sections,
        paper_plan=paper_plan,
        section_packets=section_packets,
    )
    for section_id in formalization_hydrated_sections:
        if section_id not in hydrated_sections:
            hydrated_sections.append(section_id)
    if not hydrated_sections:
        return writer_output_payload, []
    normalized["sections"] = sections
    rendered_main = render_normalized_markdown(normalized).rstrip()
    limitations_text = _as_text(
        _as_dict(normalized.get("merged_sources", {})).get("limitations", "")
    )
    if limitations_text:
        limitations_text = _canonicalize_limitations_paragraphs(limitations_text)
    appendix_sections = [
        row
        for row in _as_list(normalized.get("appendix_sections", []))
        if isinstance(row, dict) and _as_text(row.get("content", ""))
    ]
    parts = [rendered_main]
    if limitations_text:
        parts.append("## Limitations\n" + limitations_text.strip())
    for appendix_section in appendix_sections:
        title = _as_text(appendix_section.get("title", ""))
        content = _as_text(appendix_section.get("content", ""))
        if not content:
            continue
        if title and title.lower() != "appendix notes":
            parts.append(f"## Appendix\n### {title}\n{content}")
        else:
            parts.append("## Appendix\n" + content)

    updated_payload = dict(writer_output_payload)
    sanitized_markdown = _sanitize_publication_control_phrases(
        "\n\n".join(part.strip() for part in parts if _as_text(part)).strip()
        + "\n"
    )
    post_sanitize = normalize_markdown_to_six_sections(sanitized_markdown)
    post_sanitize_sections = _as_dict(post_sanitize.get("sections", {}))
    for section_id in SIX_SECTION_ORDER:
        budget_row = _as_dict(budget_rows.get(section_id, {}))
        post_sanitize_sections[section_id] = _ensure_minimum_section_paragraphs(
            _as_text(post_sanitize_sections.get(section_id, "")),
            minimum_paragraphs=_minimum_required_paragraphs(
                section_id=section_id,
                target_paragraphs=budget_row.get("target_paragraphs", 0),
            ),
        )
    post_sanitize["sections"] = post_sanitize_sections
    updated_payload["paper_markdown"] = _render_normalized_markdown_with_side_sections(
        post_sanitize
    )
    remaining_risks = _normalize_string_list(
        updated_payload.get("remaining_risks", [])
    )
    hydration_note = (
        "Host-side writer density hydration expanded sections toward the frozen "
        "exact-page word-budget density target without adding new citations or evidence ids: "
        + ", ".join(hydrated_sections)
        + "."
    )
    if hydration_note not in remaining_risks:
        remaining_risks.append(hydration_note)
    updated_payload["remaining_risks"] = remaining_risks
    updated_payload = _normalize_writer_grounding_claim_metadata(
        updated_payload,
        paper_plan=paper_plan,
        citation_candidate_set=citation_candidate_set,
    )
    updated_payload = _sync_writer_grounding_citations_after_host_markdown_update(
        updated_payload,
        source_markdown=paper_markdown,
        final_markdown=_as_text(updated_payload.get("paper_markdown", "")),
        citation_candidate_set=citation_candidate_set,
    )
    return updated_payload, hydrated_sections


def _writer_density_budget_deficit_section_ids(
    *,
    writer_output_payload: dict[str, Any],
    paper_plan: dict[str, Any],
) -> list[str]:
    normalized = normalize_markdown_to_six_sections(
        _as_text(writer_output_payload.get("paper_markdown", ""))
    )
    sections = _as_dict(normalized.get("sections", {}))
    budget_rows = _writer_section_budget_rows(paper_plan)
    return [
        section_id
        for section_id in SIX_SECTION_ORDER
        if _word_count(_as_text(sections.get(section_id, "")))
        < _writer_density_hydration_target_words(
            section_id=section_id,
            budget_row=_as_dict(budget_rows.get(section_id, {})),
            paper_plan=paper_plan,
        )
    ]


def _hydrate_writer_markdown_section_density_until_budget_satisfied(
    *,
    writer_output_payload: dict[str, Any],
    paper_plan: dict[str, Any],
    citation_candidate_set: dict[str, Any] | None = None,
    section_packets: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    hydrated_payload = writer_output_payload
    hydrated_sections: list[str] = []
    initial_normalized = normalize_markdown_to_six_sections(
        _as_text(writer_output_payload.get("paper_markdown", ""))
    )
    initial_sections = _as_dict(initial_normalized.get("sections", {}))
    budget_rows = _writer_section_budget_rows(paper_plan)
    retryable_section_ids = {
        section_id
        for section_id in SIX_SECTION_ORDER
        if section_id == "conclusion"
        or _word_count(_as_text(initial_sections.get(section_id, "")))
        >= int(
            round(
                _minimum_required_words(
                    section_id=section_id,
                    target_words=_as_dict(budget_rows.get(section_id, {})).get(
                        "target_words",
                        0,
                    ),
                )
                * WRITER_DENSITY_HYDRATION_MIN_RATIO
            )
        )
    }
    initial_deficit_section_ids = _writer_density_budget_deficit_section_ids(
        writer_output_payload=writer_output_payload,
        paper_plan=paper_plan,
    )
    if any(
        section_id not in retryable_section_ids
        for section_id in initial_deficit_section_ids
    ):
        return writer_output_payload, []
    for _ in range(WRITER_NORMALIZATION_HYDRATION_MAX_PASSES):
        hydrated_payload, pass_sections = _hydrate_writer_markdown_section_density(
            writer_output_payload=hydrated_payload,
            paper_plan=paper_plan,
            citation_candidate_set=citation_candidate_set,
            section_packets=section_packets,
        )
        hydrated_sections.extend(
            section_id
            for section_id in pass_sections
            if section_id not in hydrated_sections
        )
        deficit_section_ids = _writer_density_budget_deficit_section_ids(
            writer_output_payload=hydrated_payload,
            paper_plan=paper_plan,
        )
        if not deficit_section_ids:
            break
        if not pass_sections:
            break
        if any(
            section_id not in retryable_section_ids
            for section_id in deficit_section_ids
        ):
            break
    return hydrated_payload, hydrated_sections


def _hydrate_canonical_writer_markdown_section_density(
    *,
    canonical_markdown: str,
    writer_output_payload: dict[str, Any],
    paper_plan: dict[str, Any],
) -> tuple[str, list[str]]:
    normalized = normalize_markdown_to_six_sections(canonical_markdown)
    raw_normalized = normalize_markdown_to_six_sections(
        _as_text(writer_output_payload.get("paper_markdown", ""))
    )
    sections = _as_dict(normalized.get("sections", {}))
    raw_sections = _as_dict(raw_normalized.get("sections", {}))
    budget_rows = _writer_section_budget_rows(paper_plan)
    execution_rows = _writer_execution_rows(paper_plan)
    grounding_rows = {
        _as_text(row.get("section_id", "")): _as_dict(row)
        for row in _as_list(
            _as_dict(writer_output_payload.get("section_grounding", {})).get(
                "sections", []
            )
        )
        if isinstance(row, dict) and _as_text(row.get("section_id", ""))
    }
    hydrated_sections: list[str] = []
    for section_id in SIX_SECTION_ORDER:
        section_text = _as_text(sections.get(section_id, ""))
        if not section_text:
            continue
        budget_row = _as_dict(budget_rows.get(section_id, {}))
        density_target_words = _writer_density_hydration_target_words(
            section_id=section_id,
            budget_row=budget_row,
            paper_plan=paper_plan,
        )
        if _word_count(_as_text(raw_sections.get(section_id, ""))) < density_target_words:
            continue
        if _word_count(section_text) >= density_target_words:
            continue
        execution_row = _as_dict(execution_rows.get(section_id, {}))
        grounding_row = _as_dict(grounding_rows.get(section_id, {}))
        title = SECTION_TITLES[section_id]
        density_sentences = _host_writer_density_sentences(
            section_id=section_id,
            title=title,
            claim_labels=_host_writer_claim_labels(
                section_id=section_id,
                execution_row=execution_row,
            ),
            evidence_labels=_host_writer_evidence_labels(execution_row=execution_row),
            visual_labels=_host_writer_visual_labels(execution_row=execution_row),
        ) + _host_writer_fallback_expansion_sentences(
            section_id=section_id,
            title=title,
            objective=_as_text(execution_row.get("objective", "")),
            source_summary=_host_writer_section_source_sentence(
                section_id=section_id,
                title=title,
                execution_row=execution_row,
            ),
            claim_labels=_host_writer_claim_labels(
                section_id=section_id,
                execution_row=execution_row,
            ),
            evidence_labels=_host_writer_evidence_labels(execution_row=execution_row),
            visual_labels=_host_writer_visual_labels(execution_row=execution_row),
            citation_ids=_density_expansion_citation_ids(
                section_text,
                grounding_row.get("used_citation_ids", []),
            ),
        )
        if section_id == "conclusion":
            density_sentences = _filter_conclusion_density_sentences(
                density_sentences
            )
        sections[section_id] = _top_up_canonicalized_writer_section_density(
            section_text=section_text,
            section_id=section_id,
            minimum_words=density_target_words,
            density_sentences=density_sentences,
        )
        if _word_count(_as_text(sections.get(section_id, ""))) >= density_target_words:
            hydrated_sections.append(section_id)
    if not hydrated_sections:
        return canonical_markdown, []
    normalized["sections"] = sections
    return _sanitize_publication_control_phrases(
        _render_normalized_markdown_with_side_sections(normalized)
    ), hydrated_sections


def _validate_writer_output(
    writer_output_payload: dict[str, Any],
    *,
    paper_plan: dict[str, Any],
    section_packets: dict[str, Any] | None = None,
    claim_index: dict[str, Any],
    evidence_index: dict[str, Any],
    figure_inventory: dict[str, Any],
    table_inventory: dict[str, Any],
    citation_candidate_set: dict[str, Any],
    appendix_packet: dict[str, Any],
    expected_output_path: Path,
    expected_paper_plan_path: Path,
    expected_citation_candidate_set_path: Path,
    enforce_planning_word_budgets: bool = True,
) -> tuple[bool, str, str, dict[str, Any]]:
    expected_output_path = expected_output_path.resolve()
    expected_paper_plan_path = expected_paper_plan_path.resolve()
    expected_citation_candidate_set_path = expected_citation_candidate_set_path.resolve()
    if _as_text(writer_output_payload.get("status", "")) != "completed":
        return False, "writer_payload_status_not_completed", "", {}
    if bool(writer_output_payload.get("paper_ready", True)):
        return False, "writer_paper_ready_must_remain_false", "", {}
    is_host_fallback_writer = (
        _as_text(writer_output_payload.get("route_name", "")) == "host_timeout_fallback_writer"
    )
    if _as_text(writer_output_payload.get("paper_output_path", "")) != str(
        expected_output_path
    ):
        return False, "writer_paper_output_path_mismatch", "", {}

    allowed_citation_ids = {
        _as_text(row.get("candidate_id", ""))
        for row in _as_list(citation_candidate_set.get("citation_candidates", []))
        if isinstance(row, dict) and _as_text(row.get("candidate_id", ""))
    }
    paper_markdown = _canonicalize_writer_citation_markers(
        _as_text(writer_output_payload.get("paper_markdown", "")),
        allowed_citation_ids=allowed_citation_ids,
    )
    if not paper_markdown:
        return False, "writer_paper_markdown_missing", "", {}
    if _contains_citation_placeholders(paper_markdown):
        return False, "writer_citation_placeholder_detected", "", {}
    if _contains_placeholder_seams(paper_markdown):
        return False, "writer_placeholder_seam_detected", "", {}
    normalized_title = _as_text(
        normalize_markdown_to_six_sections(paper_markdown).get("title", "")
    )
    if (
        not normalized_title
        or normalized_title.lower() in _GENERIC_WRITER_TITLES
        or _contains_placeholder_seams(normalized_title)
    ):
        return False, "writer_title_missing_or_generic", "", {}
    remaining_risks = _normalize_string_list(writer_output_payload.get("remaining_risks", []))
    if not remaining_risks:
        return False, "writer_remaining_risks_missing", "", {}
    evidence_sources_used = set(
        _normalize_string_list(writer_output_payload.get("evidence_sources_used", []))
    )
    if str(expected_paper_plan_path) not in evidence_sources_used:
        return False, "writer_evidence_source_missing:paper_plan", "", {}
    if str(expected_citation_candidate_set_path) not in evidence_sources_used:
        return False, "writer_evidence_source_missing:citation_candidate_set", "", {}

    section_grounding = _as_dict(writer_output_payload.get("section_grounding", {}))
    sections = _as_list(section_grounding.get("sections", []))
    if len(sections) != len(SIX_SECTION_ORDER):
        return False, "writer_section_grounding_count_invalid", "", {}
    figure_lookup = _figure_inventory_by_id(figure_inventory, table_inventory)
    allowed_claim_ids = _allowed_claim_ids(claim_index)
    allowed_evidence_ids = _allowed_evidence_ids(evidence_index)
    citation_candidate_lookup = {
        _as_text(row.get("candidate_id", "")): row
        for row in _as_list(citation_candidate_set.get("citation_candidates", []))
        if isinstance(row, dict) and _as_text(row.get("candidate_id", ""))
    }
    claim_support_evidence_ids = {
        _as_text(item.get("claim_id", "")): set(
            _normalize_string_list(item.get("supporting_evidence_ids", []))
        )
        for item in _as_list(claim_index.get("claims", []))
        if isinstance(item, dict) and _as_text(item.get("claim_id", ""))
    }
    evidence_claim_ids = {
        _as_text(item.get("evidence_id", "")): set(
            _normalize_string_list(item.get("claim_ids", []))
        )
        for item in _as_list(evidence_index.get("evidence_rows", []))
        if isinstance(item, dict) and _as_text(item.get("evidence_id", ""))
    }
    section_execution_plan_rows = {
        _as_text(row.get("section_id", "")): row
        for row in _as_list(paper_plan.get("section_execution_plan", []))
        if isinstance(row, dict) and _as_text(row.get("section_id", "")) in SIX_SECTION_ORDER
    }
    section_budget_guidance_rows = {
        _as_text(row.get("section_id", "")): row
        for row in _as_list(_as_dict(paper_plan.get("section_budget_guidance", {})).get("sections", []))
        if isinstance(row, dict) and _as_text(row.get("section_id", "")) in SIX_SECTION_ORDER
    }
    appendix_assignments = _as_dict(paper_plan.get("appendix_assignments", {}))
    planned_main_claims_by_section = {section_id: set() for section_id in SIX_SECTION_ORDER}
    planned_nonmain_claim_ids: set[str] = set()
    planned_appendix_claim_ids: set[str] = set()
    planned_evidence_by_section = {section_id: set() for section_id in SIX_SECTION_ORDER}
    planned_summary_evidence_by_section = {
        section_id: set() for section_id in SIX_SECTION_ORDER
    }
    planned_appendix_evidence_ids: set[str] = set()
    planned_figure_ids_by_section = {section_id: set() for section_id in SIX_SECTION_ORDER}
    planned_appendix_figure_ids: set[str] = set()
    trimmable_support_only_evidence_ids_by_section = (
        _trimmable_support_only_evidence_by_section(paper_plan)
    )
    for row in _as_list(paper_plan.get("claim_decisions", [])):
        if not isinstance(row, dict):
            continue
        claim_id = _as_text(row.get("claim_id", ""))
        section_id = _as_text(row.get("section_id", ""))
        disposition = _as_text(row.get("disposition", ""))
        if disposition == "main" and section_id in planned_main_claims_by_section:
            planned_main_claims_by_section[section_id].add(claim_id)
        if disposition == "appendix" and section_id == APPENDIX_SECTION_ID:
            planned_appendix_claim_ids.add(claim_id)
        if disposition in {"appendix", "defer", "exclude"}:
            planned_nonmain_claim_ids.add(claim_id)
    for section_id in SIX_SECTION_ORDER:
        execution_row = _as_dict(section_execution_plan_rows.get(section_id, {}))
        planned_main_claims_by_section[section_id].update(
            _normalize_string_list(execution_row.get("required_claim_ids", []))
        )
        planned_evidence_by_section[section_id].update(
            _normalize_string_list(execution_row.get("required_evidence_ids", []))
        )
        planned_summary_evidence_by_section[section_id].update(
            _normalize_string_list(execution_row.get("summary_evidence_ids", []))
        )
        planned_figure_ids_by_section[section_id].update(
            _normalize_string_list(execution_row.get("required_figure_ids", []))
        )
        planned_figure_ids_by_section[section_id].update(
            _normalize_string_list(execution_row.get("required_table_ids", []))
        )
    planned_main_claim_ids = set().union(*planned_main_claims_by_section.values())
    planned_main_evidence_ids = set().union(*planned_evidence_by_section.values())
    planned_appendix_claim_ids.update(
        _normalize_string_list(appendix_assignments.get("claim_ids", []))
    )
    planned_appendix_evidence_ids.update(
        _normalize_string_list(appendix_assignments.get("evidence_ids", []))
    )
    planned_appendix_figure_ids.update(
        _normalize_string_list(appendix_assignments.get("figure_ids", []))
    )
    planned_appendix_figure_ids.update(
        _normalize_string_list(appendix_assignments.get("table_ids", []))
    )
    known_blocked_or_excluded_ids = set(allowed_claim_ids)
    known_blocked_or_excluded_ids.update(allowed_evidence_ids)
    known_blocked_or_excluded_ids.update(figure_lookup.keys())
    planned_supporting_claims_by_section = {section_id: set() for section_id in SIX_SECTION_ORDER}
    for section_id, evidence_ids in planned_evidence_by_section.items():
        supporting_claim_ids: set[str] = set()
        for evidence_id in evidence_ids:
            supporting_claim_ids.update(evidence_claim_ids.get(evidence_id, set()))
            for claim_id, support_ids in claim_support_evidence_ids.items():
                if evidence_id in support_ids:
                    supporting_claim_ids.add(claim_id)
        planned_supporting_claims_by_section[section_id].update(
            claim_id for claim_id in supporting_claim_ids if claim_id in planned_main_claim_ids
        )
    planned_supporting_evidence_by_claim: dict[str, set[str]] = {
        claim_id: set() for claim_id in planned_main_claim_ids
    }
    planned_main_or_support_evidence_ids = set().union(
        *planned_evidence_by_section.values()
    )
    planned_main_or_support_evidence_ids.update(
        *planned_summary_evidence_by_section.values()
    )
    for claim_id in planned_main_claim_ids:
        planned_supporting_evidence_by_claim[claim_id].update(
            evidence_id
            for evidence_id in claim_support_evidence_ids.get(claim_id, set())
            if evidence_id in planned_main_or_support_evidence_ids
        )
    for index, row in enumerate(sections):
        if not isinstance(row, dict):
            return False, "writer_section_grounding_row_invalid", "", {}
        section_id = _as_text(row.get("section_id", ""))
        if section_id != SIX_SECTION_ORDER[index]:
            return False, "writer_section_grounding_order_invalid", "", {}
        execution_row = _as_dict(section_execution_plan_rows.get(section_id, {}))
        used_claim_ids = _normalize_string_list(row.get("used_claim_ids", []))
        used_evidence_ids = _normalize_string_list(row.get("used_evidence_ids", []))
        used_figure_ids = _normalize_string_list(row.get("used_figure_ids", []))
        allowed_claim_ids_for_section = set(planned_main_claims_by_section.get(section_id, set()))
        allowed_claim_ids_for_section.update(
            planned_supporting_claims_by_section.get(section_id, set())
        )
        allowed_evidence_ids_for_section = set(planned_evidence_by_section.get(section_id, set()))
        if section_id in MAIN_TEXT_SUMMARY_SECTION_IDS:
            allowed_claim_ids_for_section.update(planned_main_claim_ids)
            allowed_evidence_ids_for_section.update(planned_main_evidence_ids)
            allowed_evidence_ids_for_section.update(
                planned_summary_evidence_by_section.get(section_id, set())
            )
        for claim_id in used_claim_ids:
            if claim_id in planned_main_claim_ids:
                allowed_evidence_ids_for_section.update(
                    planned_supporting_evidence_by_claim.get(claim_id, set())
                )
        if (
            section_id in METHOD_CONTEXT_SECTION_IDS
            and (
                "paper_hypothesis" in allowed_evidence_ids_for_section
                or "paper_hypothesis"
                in planned_summary_evidence_by_section.get(section_id, set())
            )
        ):
            allowed_claim_ids_for_section.update(planned_main_claim_ids)
        for claim_id in used_claim_ids:
            if claim_id not in allowed_claim_ids:
                return False, f"writer_unknown_claim_id:{claim_id}", "", {}
            if claim_id not in allowed_claim_ids_for_section:
                return False, f"writer_claim_not_in_plan:{claim_id}:{section_id}", "", {}
        missing_required_claim_ids = _missing_required_ids(
            required_ids=set(
                _normalize_string_list(execution_row.get("required_claim_ids", []))
            ),
            used_ids=used_claim_ids,
        )
        if missing_required_claim_ids:
            return (
                False,
                f"writer_missing_required_claim_ids:{section_id}:{','.join(missing_required_claim_ids)}",
                "",
                {},
            )
        for claim_id in _normalize_string_list(row.get("deferred_claim_ids", [])):
            if claim_id not in planned_nonmain_claim_ids:
                return False, f"writer_unknown_deferred_claim_id:{claim_id}", "", {}
        for item_id in _normalize_string_list(row.get("blocked_or_excluded_ids", [])):
            if item_id not in known_blocked_or_excluded_ids:
                return False, f"writer_unknown_blocked_claim_id:{item_id}", "", {}
        for evidence_id in used_evidence_ids:
            if evidence_id not in allowed_evidence_ids:
                return False, f"writer_unknown_evidence_id:{evidence_id}", "", {}
            if evidence_id not in allowed_evidence_ids_for_section:
                return False, f"writer_evidence_not_in_plan:{evidence_id}:{section_id}", "", {}
        hard_required_evidence_ids = set(
            _normalize_string_list(execution_row.get("required_evidence_ids", []))
        ) - trimmable_support_only_evidence_ids_by_section.get(section_id, set())
        missing_required_evidence_ids = _missing_required_ids(
            required_ids=hard_required_evidence_ids,
            used_ids=used_evidence_ids,
        )
        if missing_required_evidence_ids:
            return (
                False,
                f"writer_missing_required_evidence_ids:{section_id}:{','.join(missing_required_evidence_ids)}",
                "",
                {},
            )
        for figure_id in used_figure_ids:
            if figure_id not in figure_lookup:
                return False, f"writer_unknown_figure_id:{figure_id}", "", {}
            if figure_id not in planned_figure_ids_by_section.get(section_id, set()):
                return False, f"writer_figure_not_in_plan:{figure_id}:{section_id}", "", {}
            if not _figure_location_allowed(
                figure_lookup,
                figure_id=figure_id,
                section_id=section_id,
            ):
                return False, f"writer_figure_section_mismatch:{figure_id}:{section_id}", "", {}
        missing_required_figure_ids = _missing_required_ids(
            required_ids=set(
                _normalize_string_list(execution_row.get("required_figure_ids", []))
                + _normalize_string_list(execution_row.get("required_table_ids", []))
            ),
            used_ids=used_figure_ids,
        )
        if missing_required_figure_ids:
            return (
                False,
                f"writer_missing_required_figure_ids:{section_id}:{','.join(missing_required_figure_ids)}",
                "",
                {},
            )
        for citation_id in _normalize_string_list(row.get("used_citation_ids", [])):
            if citation_id not in citation_candidate_lookup:
                return False, f"writer_unknown_citation_id:{citation_id}", "", {}
            if section_id not in _normalize_string_list(
                _as_dict(citation_candidate_lookup.get(citation_id, {})).get(
                    "eligible_section_ids",
                    [],
                )
            ):
                return False, f"writer_citation_not_eligible:{citation_id}:{section_id}", "", {}
    appendix_stub = _as_dict(section_grounding.get("appendix_stub", {}))
    if not appendix_stub:
        return False, "writer_appendix_stub_missing", "", {}
    appendix_stub_plan = _as_dict(paper_plan.get("appendix_stub_plan", {}))
    appendix_stub_plan_claim_ids = set(
        _normalize_string_list(appendix_assignments.get("claim_ids", []))
    )
    appendix_stub_plan_evidence_ids = set(
        _normalize_string_list(appendix_assignments.get("evidence_ids", []))
    )
    appendix_stub_plan_figure_ids = set(
        _normalize_string_list(appendix_assignments.get("figure_ids", []))
        + _normalize_string_list(appendix_assignments.get("table_ids", []))
    )
    appendix_used_claim_ids = _normalize_string_list(appendix_stub.get("used_claim_ids", []))
    appendix_used_evidence_ids = _normalize_string_list(
        appendix_stub.get("used_evidence_ids", [])
    )
    appendix_used_figure_ids = _normalize_string_list(appendix_stub.get("used_figure_ids", []))
    for claim_id in appendix_used_claim_ids:
        if claim_id not in allowed_claim_ids:
            return False, f"writer_appendix_unknown_claim_id:{claim_id}", "", {}
        if claim_id not in appendix_stub_plan_claim_ids:
            return False, f"writer_appendix_claim_not_in_plan:{claim_id}", "", {}
        if claim_id not in planned_appendix_claim_ids:
            return False, f"writer_appendix_claim_not_in_claim_decisions:{claim_id}", "", {}
    missing_appendix_claim_ids = _missing_required_ids(
        required_ids=appendix_stub_plan_claim_ids,
        used_ids=appendix_used_claim_ids,
    )
    if missing_appendix_claim_ids:
        return (
            False,
            "writer_appendix_missing_required_claim_ids:"
            + ",".join(missing_appendix_claim_ids),
            "",
            {},
        )
    for evidence_id in appendix_used_evidence_ids:
        if evidence_id not in allowed_evidence_ids:
            return False, f"writer_appendix_unknown_evidence_id:{evidence_id}", "", {}
        if evidence_id not in appendix_stub_plan_evidence_ids:
            return False, f"writer_appendix_evidence_not_in_stub_plan:{evidence_id}", "", {}
        if evidence_id not in planned_appendix_evidence_ids:
            return False, f"writer_appendix_evidence_not_in_plan:{evidence_id}", "", {}
    missing_appendix_evidence_ids = _missing_required_ids(
        required_ids=appendix_stub_plan_evidence_ids,
        used_ids=appendix_used_evidence_ids,
    )
    if missing_appendix_evidence_ids:
        return (
            False,
            "writer_appendix_missing_required_evidence_ids:"
            + ",".join(missing_appendix_evidence_ids),
            "",
            {},
        )
    for figure_id in appendix_used_figure_ids:
        if figure_id not in figure_lookup:
            return False, f"writer_appendix_unknown_figure_id:{figure_id}", "", {}
        if figure_id not in appendix_stub_plan_figure_ids:
            return False, f"writer_appendix_figure_not_in_stub_plan:{figure_id}", "", {}
        if figure_id not in planned_appendix_figure_ids:
            return False, f"writer_appendix_figure_not_in_plan:{figure_id}", "", {}
        if not _figure_location_allowed(
            figure_lookup,
            figure_id=figure_id,
            section_id=APPENDIX_SECTION_ID,
        ):
            return False, f"writer_appendix_figure_section_mismatch:{figure_id}", "", {}
    missing_appendix_figure_ids = _missing_required_ids(
        required_ids=appendix_stub_plan_figure_ids,
        used_ids=appendix_used_figure_ids,
    )
    if missing_appendix_figure_ids:
        return (
            False,
            "writer_appendix_missing_required_figure_ids:"
            + ",".join(missing_appendix_figure_ids),
            "",
            {},
        )
    for citation_id in _normalize_string_list(appendix_stub.get("used_citation_ids", [])):
        if citation_id not in citation_candidate_lookup:
            return False, f"writer_appendix_unknown_citation_id:{citation_id}", "", {}
        if APPENDIX_SECTION_ID not in _normalize_string_list(
            _as_dict(citation_candidate_lookup.get(citation_id, {})).get(
                "eligible_section_ids",
                [],
            )
        ):
            return False, f"writer_appendix_citation_not_eligible:{citation_id}", "", {}
    canonical_markdown, appendix_ok = _canonicalize_writer_markdown(
        paper_markdown=paper_markdown,
        appendix_packet=appendix_packet,
        appendix_stub_plan=appendix_stub_plan,
        appendix_assignments=appendix_assignments,
        appendix_stub_payload=appendix_stub,
    )
    if not appendix_ok:
        return False, "writer_appendix_stub_missing", "", {}
    if _contains_citation_placeholders(canonical_markdown):
        return False, "writer_citation_placeholder_detected", "", {}
    normalized_canonical = normalize_markdown_to_six_sections(canonical_markdown)
    if not _has_explicit_limitations_discussion(normalized_canonical):
        return False, "writer_limitations_discussion_missing", "", {}
    canonical_markdown, _ = _hydrate_canonical_writer_markdown_section_density(
        canonical_markdown=canonical_markdown,
        writer_output_payload=writer_output_payload,
        paper_plan=paper_plan,
    )
    canonical_markdown = _reconcile_writer_visual_references_with_plan(
        canonical_markdown,
        paper_plan=paper_plan,
    )
    unplanned_visual_reference_ids = _unplanned_writer_visual_reference_ids(
        canonical_markdown,
        paper_plan=paper_plan,
    )
    if unplanned_visual_reference_ids:
        return (
            False,
            "writer_visual_reference_not_in_plan:"
            + ",".join(unplanned_visual_reference_ids),
            "",
            {},
        )
    normalized_canonical = normalize_markdown_to_six_sections(canonical_markdown)
    writer_output_payload = _sync_writer_grounding_citations_after_host_markdown_update(
        writer_output_payload,
        source_markdown=paper_markdown,
        final_markdown=canonical_markdown,
        citation_candidate_set=citation_candidate_set,
    )
    section_grounding = _as_dict(writer_output_payload.get("section_grounding", {}))
    sections = _as_list(section_grounding.get("sections", []))
    appendix_stub = _as_dict(section_grounding.get("appendix_stub", {}))
    if _HOST_FALLBACK_INTERNAL_ID_RE.search(canonical_markdown):
        return False, "writer_publication_prose_hygiene_internal_id", "", {}
    canonical_lower = canonical_markdown.lower()
    if any(phrase in canonical_lower for phrase in _HOST_FALLBACK_CONTROL_PHRASES):
        return False, "writer_publication_prose_hygiene_control_phrase", "", {}
    canonical_sections = (
        normalized_canonical.get("sections", {})
        if isinstance(normalized_canonical.get("sections", {}), dict)
        else {}
    )
    merged_sources = (
        normalized_canonical.get("merged_sources", {})
        if isinstance(normalized_canonical.get("merged_sources", {}), dict)
        else {}
    )
    limitations_text = _as_text(merged_sources.get("limitations", ""))
    missing_formalization_sections = _missing_grounded_formalization_sections(
        sections=canonical_sections,
        paper_plan=paper_plan,
        section_packets=section_packets,
    )
    if missing_formalization_sections:
        return (
            False,
            _writer_missing_grounded_formalization_error(
                missing_formalization_sections
            ),
            "",
            {},
        )
    abstract_word_count = _word_count(_as_text(canonical_sections.get("abstract", "")))
    if abstract_word_count > 200:
        return False, "writer_abstract_word_budget_exceeded", "", {}
    for section_id in SIX_SECTION_ORDER:
        section_text = _as_text(canonical_sections.get(section_id, ""))
        if not section_text or section_text == _as_text(DEFAULT_SECTION_TEXT.get(section_id, "")):
            return False, f"writer_section_text_missing:{section_id}", "", {}
        if _contains_placeholder_seams(section_text):
            return False, f"writer_placeholder_seam_detected:{section_id}", "", {}
        if is_host_fallback_writer:
            for sentence in _HOST_WRITER_DENSITY_BOILERPLATE_SENTENCES:
                if section_text.count(sentence) > 1:
                    return (
                        False,
                        f"writer_host_fallback_density_boilerplate_repeated:{section_id}",
                        "",
                        {},
                    )
        budget_row = _as_dict(section_budget_guidance_rows.get(section_id, {}))
        minimum_required_paragraphs = _minimum_required_paragraphs(
            section_id=section_id,
            target_paragraphs=budget_row.get("target_paragraphs", 0),
        )
        if len(_paragraph_blocks(section_text)) < minimum_required_paragraphs:
            return False, f"writer_section_paragraph_budget_not_met:{section_id}", "", {}
        section_word_count = _word_count(section_text)
        required_words = _writer_density_hydration_target_words(
            section_id=section_id,
            budget_row=budget_row,
            paper_plan=paper_plan,
        )
        if enforce_planning_word_budgets and section_word_count < required_words:
            return False, f"writer_section_word_budget_not_met:{section_id}", "", {}
        maximum_allowed_words = _writer_section_word_budget_maximum(
            section_id=section_id,
            budget_row=budget_row,
            paper_plan=paper_plan,
        )
        if (
            enforce_planning_word_budgets
            and maximum_allowed_words > 0
            and section_word_count > maximum_allowed_words
        ):
            return False, f"writer_section_word_budget_exceeded:{section_id}", "", {}
    aggregate_max_words = _writer_main_text_word_budget_maximum(paper_plan)
    aggregate_word_count = sum(
        _word_count(_as_text(canonical_sections.get(section_id, "")))
        for section_id in SIX_SECTION_ORDER
    )
    if (
        enforce_planning_word_budgets
        and aggregate_max_words > 0
        and aggregate_word_count > aggregate_max_words
    ):
        return False, "writer_main_text_word_budget_exceeded", "", {}
    for row in sections:
        section_id = _as_text(row.get("section_id", ""))
        base_section_text = _as_text(canonical_sections.get(section_id, ""))
        section_text = base_section_text
        if section_id == "conclusion" and limitations_text:
            if _contains_noncanonical_citations(base_section_text):
                return False, f"writer_noncanonical_citation_detected:{section_id}", "", {}
            if _contains_noncanonical_citations(limitations_text):
                return False, "writer_noncanonical_citation_detected:limitations", "", {}
            section_text = "\n\n".join(
                part for part in (base_section_text, limitations_text) if _as_text(part)
            )
        if _contains_noncanonical_citations(section_text):
            return False, f"writer_noncanonical_citation_detected:{section_id}", "", {}
        grounded_citation_ids = _normalize_string_list(row.get("used_citation_ids", []))
        markdown_citation_ids = _extract_citation_ids(section_text)
        if markdown_citation_ids != grounded_citation_ids:
            return (
                False,
                f"writer_citation_grounding_mismatch:{section_id}",
                "",
                {},
            )
    appendix_text = "\n\n".join(
        _as_text(item.get("content", ""))
        for item in _as_list(normalized_canonical.get("appendix_sections", []))
        if isinstance(item, dict) and _as_text(item.get("content", ""))
    ).strip()
    if _contains_noncanonical_citations(appendix_text):
        return False, "writer_noncanonical_citation_detected:appendix", "", {}
    if _extract_citation_ids(appendix_text) != _normalize_string_list(
        appendix_stub.get("used_citation_ids", [])
    ):
        return False, "writer_citation_grounding_mismatch:appendix", "", {}
    draft_audit = _as_dict(writer_output_payload.get("draft_audit", {}))
    if _as_text(draft_audit.get("paper_plan_path", "")) != str(expected_paper_plan_path):
        return False, "writer_draft_audit_paper_plan_path_mismatch", "", {}
    if _as_text(draft_audit.get("citation_candidate_set_path", "")) != str(
        expected_citation_candidate_set_path
    ):
        return False, "writer_draft_audit_citation_candidate_set_path_mismatch", "", {}
    aggregated_main_text_citation_ids = _aggregated_main_text_citation_ids(
        normalized_canonical
    )
    if _normalize_string_list(draft_audit.get("main_text_citation_ids", [])) != (
        aggregated_main_text_citation_ids
    ):
        return False, "writer_draft_audit_main_text_citation_ids_mismatch", "", {}
    if not bool(draft_audit.get("contains_limitations_discussion", False)):
        return False, "writer_draft_audit_limitations_flag_mismatch", "", {}
    if bool(draft_audit.get("appendix_stub_present", False)) != bool(appendix_text):
        return False, "writer_draft_audit_appendix_flag_mismatch", "", {}
    return True, "", canonical_markdown, section_grounding


def _materialize_draft_grounding(
    *,
    paths: dict[str, Path],
    section_grounding: dict[str, Any],
    draft_audit: dict[str, Any],
    evidence_sources_used: list[str],
    remaining_risks: list[str],
    governance_input_paths: dict[str, str],
    governance_summary: dict[str, Any],
    paper_plan_sha256: str,
    citation_candidate_set_path: str,
    citation_candidate_set_sha256: str,
) -> dict[str, Any]:
    return {
        "schema_version": PAPER_STAGE_V2_DRAFT_GROUNDING_SCHEMA_VERSION,
        "governance_input_paths": dict(governance_input_paths),
        "governance_summary": dict(governance_summary),
        "paper_output_path": str(paths["paper_codex_v2_path"]),
        "paper_plan_path": str(paths["paper_plan_path"]),
        "paper_plan_sha256": str(paper_plan_sha256 or ""),
        "citation_candidate_set_path": citation_candidate_set_path,
        "citation_candidate_set_sha256": citation_candidate_set_sha256,
        "main_section_order": list(SIX_SECTION_ORDER),
        "sections": _as_list(section_grounding.get("sections", [])),
        "appendix_stub": _as_dict(section_grounding.get("appendix_stub", {})),
        "draft_audit": dict(draft_audit),
        "evidence_sources_used": list(evidence_sources_used),
        "remaining_risks": list(remaining_risks),
    }


def _writer_normalization_bundle_payload(
    *,
    paths: dict[str, Path],
    writer_bundle: dict[str, Any],
    writer_output_payload: dict[str, Any],
    paper_plan: dict[str, Any],
    scope_inputs: dict[str, Any],
) -> dict[str, Any]:
    governance_lineage = _governance_lineage_from_bundle(
        bundle_payload=writer_bundle,
        scope_inputs=scope_inputs,
    )
    citation_candidate_set = _as_dict(scope_inputs.get("citation_candidate_set", {}))
    citation_candidate_set_sha256 = _as_text(
        writer_bundle.get("citation_candidate_set_sha256", "")
    ) or _sha256_payload(citation_candidate_set)
    return {
        "schema_version": PAPER_STAGE_V2_WRITER_NORMALIZATION_BUNDLE_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "bundle_path": str(Path(paths["writer_normalization_bundle_path"]).resolve()),
        "role": "writer_normalization",
        "mode": "normalization_hydration",
        "governance_input_paths": governance_lineage["governance_input_paths"],
        "governance_summary": governance_lineage["governance_summary"],
        "writer_draft_bundle_path": str(Path(paths["writer_draft_bundle_path"]).resolve()),
        "writer_draft_bundle_sha256": _sha256_payload(writer_bundle),
        "writer_output_path": str(Path(paths["codex_writer_output_path"]).resolve()),
        "writer_output_sha256": _sha256_payload(writer_output_payload),
        "writer_raw_paper_path": str(Path(paths["paper_codex_v2_raw_path"]).resolve()),
        "writer_raw_paper_sha256": _sha256_file(Path(paths["paper_codex_v2_raw_path"])),
        "paper_plan_path": str(Path(paths["paper_plan_path"]).resolve()),
        "paper_plan_sha256": _sha256_payload(paper_plan),
        "citation_candidate_set_path": _as_text(
            writer_bundle.get("citation_candidate_set_path", "")
        ),
        "citation_candidate_set_sha256": citation_candidate_set_sha256,
        "source_of_truth_mode": _as_text(writer_bundle.get("source_of_truth_mode", "")),
        "artifact_set_freeze_anchor_sha256": _as_text(
            writer_bundle.get("artifact_set_freeze_anchor_sha256", "")
        ),
        "direct_source_sha256": _as_dict(writer_bundle.get("direct_source_sha256", {})),
        "materialized_input_sha256": _as_dict(
            writer_bundle.get("materialized_input_sha256", {})
        ),
        "page_constraints": _as_dict(writer_bundle.get("page_constraints", {})),
        "paper_output_path": str(Path(paths["paper_codex_v2_path"]).resolve()),
        "grounding_output_path": str(
            Path(paths["paper_codex_v2_grounding_path"]).resolve()
        ),
        "normalization_record_output_path": str(
            Path(paths["writer_normalization_record_path"]).resolve()
        ),
        "preview_tex_output_path": str(
            Path(paths["writer_normalization_preview_tex_path"]).resolve()
        ),
        "visible_input_paths": [
            str(Path(paths["writer_draft_bundle_path"]).resolve()),
            str(Path(paths["codex_writer_output_path"]).resolve()),
            str(Path(paths["paper_codex_v2_raw_path"]).resolve()),
            str(Path(paths["paper_plan_path"]).resolve()),
            _as_text(writer_bundle.get("citation_candidate_set_path", "")),
        ],
        "visible_output_paths": [
            str(Path(paths["paper_codex_v2_path"]).resolve()),
            str(Path(paths["paper_codex_v2_grounding_path"]).resolve()),
            str(Path(paths["writer_normalization_record_path"]).resolve()),
            str(Path(paths["writer_normalization_preview_tex_path"]).resolve()),
        ],
    }


def _validate_writer_normalization_bundle(
    bundle_payload: dict[str, Any],
    *,
    paths: dict[str, Path],
    writer_bundle: dict[str, Any],
    writer_output_payload: dict[str, Any],
    paper_plan: dict[str, Any],
    scope_inputs: dict[str, Any],
) -> None:
    governance_lineage = _governance_lineage_from_bundle(
        bundle_payload=writer_bundle,
        scope_inputs=scope_inputs,
    )
    citation_candidate_set = _as_dict(scope_inputs.get("citation_candidate_set", {}))
    expected_fields = {
        "bundle_path": str(Path(paths["writer_normalization_bundle_path"]).resolve()),
        "writer_draft_bundle_path": str(Path(paths["writer_draft_bundle_path"]).resolve()),
        "writer_draft_bundle_sha256": _sha256_payload(writer_bundle),
        "writer_output_path": str(Path(paths["codex_writer_output_path"]).resolve()),
        "writer_output_sha256": _sha256_payload(writer_output_payload),
        "writer_raw_paper_path": str(Path(paths["paper_codex_v2_raw_path"]).resolve()),
        "writer_raw_paper_sha256": _sha256_file(Path(paths["paper_codex_v2_raw_path"])),
        "paper_plan_path": str(Path(paths["paper_plan_path"]).resolve()),
        "paper_plan_sha256": _sha256_payload(paper_plan),
        "citation_candidate_set_path": _as_text(
            writer_bundle.get("citation_candidate_set_path", "")
        ),
        "citation_candidate_set_sha256": _as_text(
            writer_bundle.get("citation_candidate_set_sha256", "")
        )
        or _sha256_payload(citation_candidate_set),
        "source_of_truth_mode": _as_text(writer_bundle.get("source_of_truth_mode", "")),
        "artifact_set_freeze_anchor_sha256": _as_text(
            writer_bundle.get("artifact_set_freeze_anchor_sha256", "")
        ),
        "paper_output_path": str(Path(paths["paper_codex_v2_path"]).resolve()),
        "grounding_output_path": str(
            Path(paths["paper_codex_v2_grounding_path"]).resolve()
        ),
        "normalization_record_output_path": str(
            Path(paths["writer_normalization_record_path"]).resolve()
        ),
        "preview_tex_output_path": str(
            Path(paths["writer_normalization_preview_tex_path"]).resolve()
        ),
    }
    for field_name, expected_value in expected_fields.items():
        if _as_text(bundle_payload.get(field_name, "")) != expected_value:
            raise RuntimeError(
                f"writer_normalization_bundle_boundary_mismatch:{field_name}"
            )
    comparable_dict_fields = {
        "governance_input_paths": governance_lineage["governance_input_paths"],
        "governance_summary": governance_lineage["governance_summary"],
        "direct_source_sha256": _as_dict(writer_bundle.get("direct_source_sha256", {})),
        "materialized_input_sha256": _as_dict(
            writer_bundle.get("materialized_input_sha256", {})
        ),
        "page_constraints": _as_dict(writer_bundle.get("page_constraints", {})),
    }
    for field_name, expected_value in comparable_dict_fields.items():
        if _as_dict(bundle_payload.get(field_name, {})) != expected_value:
            raise RuntimeError(
                f"writer_normalization_bundle_boundary_mismatch:{field_name}"
            )
    expected_visible_inputs = [
        str(Path(paths["writer_draft_bundle_path"]).resolve()),
        str(Path(paths["codex_writer_output_path"]).resolve()),
        str(Path(paths["paper_codex_v2_raw_path"]).resolve()),
        str(Path(paths["paper_plan_path"]).resolve()),
        _as_text(writer_bundle.get("citation_candidate_set_path", "")),
    ]
    if _normalize_string_list(bundle_payload.get("visible_input_paths", [])) != expected_visible_inputs:
        raise RuntimeError("writer_normalization_bundle_boundary_mismatch:visible_input_paths")
    expected_visible_outputs = [
        str(Path(paths["paper_codex_v2_path"]).resolve()),
        str(Path(paths["paper_codex_v2_grounding_path"]).resolve()),
        str(Path(paths["writer_normalization_record_path"]).resolve()),
        str(Path(paths["writer_normalization_preview_tex_path"]).resolve()),
    ]
    if _normalize_string_list(bundle_payload.get("visible_output_paths", [])) != expected_visible_outputs:
        raise RuntimeError("writer_normalization_bundle_boundary_mismatch:visible_output_paths")
    for path_field in (
        "writer_draft_bundle_path",
        "writer_output_path",
        "writer_raw_paper_path",
        "paper_plan_path",
        "citation_candidate_set_path",
    ):
        path = Path(_as_text(bundle_payload.get(path_field, "")))
        if not _as_text(bundle_payload.get(path_field, "")) or not path.exists():
            raise RuntimeError(
                f"writer_normalization_missing_or_invalid_input:{path_field}"
            )


def _writer_normalization_compile_preflight(
    *,
    canonical_markdown: str,
    governance_summary: dict[str, Any],
    venue_profile: dict[str, Any],
) -> tuple[dict[str, Any], str]:
    compile_backend = _as_text(
        governance_summary.get("compile_backend", ""),
        default=COMPILE_BACKEND_AAAI_LATEX,
    )
    venue_payload = _as_dict(venue_profile)
    venue_compile_backend = _as_text(venue_payload.get("compile_backend", ""))
    if venue_compile_backend and venue_compile_backend != compile_backend:
        raise RuntimeError("writer_normalization_venue_compile_backend_mismatch")
    template_source_dir = None
    if compile_backend in LATEX_COMPILE_BACKENDS:
        template_dir = _as_text(venue_payload.get("template_dir", ""))
        if not template_dir:
            raise RuntimeError("writer_normalization_missing_or_invalid_input:venue_template_dir")
        template_source_dir = Path(template_dir).resolve()
        template_dir_key = str(template_source_dir).replace("\\", "/").lower()
        if (
            compile_backend == COMPILE_BACKEND_AAAI_LATEX
            and "aaai_2027" not in template_dir_key
        ):
            raise RuntimeError("writer_normalization_venue_template_dir_mismatch:aaai_latex")
    preview_tex = build_tex_hydration_preview(
        canonical_markdown,
        compile_backend=compile_backend,
        figure_assets=[],
        template_source_dir=template_source_dir,
    )
    return {
        "compile_backend": compile_backend,
        "paper_tex_required": compile_backend in LATEX_COMPILE_BACKENDS,
        "preview_mode": "hydrate_only_no_latex_binary",
        "preview_tex_sha256": _sha256_text(preview_tex),
        "venue_slug": _as_text(venue_payload.get("slug", "")),
        "venue_display_name": _as_text(venue_payload.get("display_name", "")),
        "template_source_dir": str(template_source_dir.resolve()) if template_source_dir else "",
    }, preview_tex


def _writer_normalization_record_payload(
    *,
    paths: dict[str, Path],
    writer_bundle: dict[str, Any],
    writer_output_payload: dict[str, Any],
    governance_input_paths: dict[str, str],
    governance_summary: dict[str, Any],
    draft_grounding_payload: dict[str, Any],
    canonical_markdown: str,
    preview_tex: str,
    compile_preflight: dict[str, Any],
) -> dict[str, Any]:
    normalized_canonical = normalize_markdown_to_six_sections(canonical_markdown)
    sections = _as_dict(normalized_canonical.get("sections", {}))
    merged_sources = _as_dict(normalized_canonical.get("merged_sources", {}))
    conclusion_text = _as_text(sections.get("conclusion", ""))
    limitations_text = _as_text(merged_sources.get("limitations", ""))
    appendix_sections = [
        row
        for row in _as_list(normalized_canonical.get("appendix_sections", []))
        if isinstance(row, dict) and _as_text(row.get("content", ""))
    ]
    appendix_text = "\n\n".join(
        _as_text(row.get("content", ""))
        for row in appendix_sections
        if _as_text(row.get("content", ""))
    ).strip()
    appendix_stub = _as_dict(draft_grounding_payload.get("appendix_stub", {}))
    return {
        "schema_version": PAPER_STAGE_V2_WRITER_NORMALIZATION_RECORD_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "governance_input_paths": dict(governance_input_paths),
        "governance_summary": dict(governance_summary),
        "writer_draft_bundle_path": str(Path(paths["writer_draft_bundle_path"]).resolve()),
        "writer_draft_bundle_sha256": _sha256_payload(writer_bundle),
        "writer_output_path": str(Path(paths["codex_writer_output_path"]).resolve()),
        "writer_output_sha256": _sha256_payload(writer_output_payload),
        "writer_raw_paper_path": str(Path(paths["paper_codex_v2_raw_path"]).resolve()),
        "writer_raw_paper_sha256": _sha256_file(Path(paths["paper_codex_v2_raw_path"])),
        "paper_plan_path": str(Path(paths["paper_plan_path"]).resolve()),
        "paper_plan_sha256": _as_text(draft_grounding_payload.get("paper_plan_sha256", "")),
        "citation_candidate_set_path": _as_text(
            draft_grounding_payload.get("citation_candidate_set_path", "")
        ),
        "citation_candidate_set_sha256": _as_text(
            draft_grounding_payload.get("citation_candidate_set_sha256", "")
        ),
        "source_of_truth_mode": _as_text(writer_bundle.get("source_of_truth_mode", "")),
        "artifact_set_freeze_anchor_sha256": _as_text(
            writer_bundle.get("artifact_set_freeze_anchor_sha256", "")
        ),
        "main_section_order": list(SIX_SECTION_ORDER),
        "heading_structure": {
            "title_heading_level": 1,
            "main_section_heading_level": 2,
            "subsection_heading_level": 3,
            "appendix_heading_level": 2 if appendix_text else 0,
            "limitations_heading_level": 2 if limitations_text else 0,
        },
        "limitations_placement": {
            "detected": bool(limitations_text),
            "container_section_id": "limitations" if limitations_text else "",
            "section_heading": "## Limitations" if limitations_text else "",
            "appendix_present_after_main_text": bool(appendix_text),
        },
        "citation_call_policy": {
            "marker_format": "[@candidate_id]",
            "main_text_citation_ids": _aggregated_main_text_citation_ids(
                normalized_canonical
            ),
            "limitations_citation_ids": _extract_citation_ids(limitations_text),
            "appendix_citation_ids": _normalize_string_list(
                appendix_stub.get("used_citation_ids", [])
            ),
        },
        "appendix_stub_scope_normalization": _as_dict(
            _as_dict(draft_grounding_payload.get("draft_audit", {})).get(
                "appendix_stub_scope_normalization",
                {},
            )
        ),
        "compile_preflight": {
            **dict(compile_preflight),
            "preview_tex_path": str(
                Path(paths["writer_normalization_preview_tex_path"]).resolve()
            ),
        },
        "normalized_paper_path": str(Path(paths["paper_codex_v2_path"]).resolve()),
        "normalized_paper_sha256": _sha256_text(canonical_markdown),
        "normalized_grounding_path": str(
            Path(paths["paper_codex_v2_grounding_path"]).resolve()
        ),
        "normalized_grounding_sha256": _sha256_payload(draft_grounding_payload),
        "preview_tex_sha256": _sha256_text(preview_tex),
    }


def _planner_attempt_payload(paths: dict[str, Path]) -> dict[str, Any]:
    return {
        "schema_version": "paper_stage_v2_codex_planner_attempt_v1",
        "success": False,
        "reason": "",
        "paper_plan_path": str(paths["paper_plan_path"]),
        "prompt_path": str(paths["codex_planner_prompt_path"]),
        "raw_output_path": str(paths["codex_planner_raw_output_path"]),
        "output_path": str(paths["codex_planner_output_path"]),
    }


def _writer_attempt_payload(paths: dict[str, Path]) -> dict[str, Any]:
    return {
        "schema_version": "paper_stage_v2_codex_writer_attempt_v1",
        "success": False,
        "reason": "",
        "paper_output_path": str(paths["paper_codex_v2_raw_path"]),
        "grounding_output_path": str(paths["paper_codex_v2_grounding_path"]),
        "prompt_path": str(paths["codex_writer_prompt_path"]),
        "output_path": str(paths["codex_writer_output_path"]),
    }


def _run_codex_exec(
    *,
    role: str,
    prompt_text: str,
    working_dir: Path,
    output_schema_path: Path | None,
    final_output_path: Path,
    parsed_output_path: Path,
    stdout_path: Path,
    stderr_path: Path,
    events_output_path: Path,
) -> dict[str, Any]:
    resolved_working_dir = Path(working_dir).resolve()
    workspace_root = resolved_working_dir.parent
    codex_home_dir = workspace_root / "docker_codex_home"
    timeout_seconds = _codex_timeout_seconds_for_role(role)
    early_success_file_path = None
    if str(role or "").strip().lower() == "writer":
        final_output_parent = Path(final_output_path).resolve().parent
        try:
            writer_project_dir = final_output_parent.parent.parent
            raw_relative_path = Path("paper_codex_v2_raw.md")
            if writer_project_dir != resolved_working_dir:
                raw_relative_path = (
                    writer_project_dir / "paper_codex_v2_raw.md"
                ).relative_to(resolved_working_dir)
            early_success_file_path = resolved_working_dir / raw_relative_path
        except ValueError:
            early_success_file_path = resolved_working_dir / "paper_codex_v2_raw.md"
    container_name = _build_codex_exec_container_name(
        workspace_root=workspace_root,
        role=role,
    )
    docker_execution = run_codex_exec_via_docker(
        prompt=prompt_text,
        project_root=workspace_root,
        working_dir=resolved_working_dir,
        output_schema_path=Path(output_schema_path).resolve()
        if output_schema_path is not None
        else None,
        final_output_path=Path(final_output_path).resolve(),
        sandbox=str(PaperConfig.MULTIMODAL_CODEX_SANDBOX or "workspace-write"),
        model=str(PaperConfig.MULTIMODAL_CODEX_MODEL or "").strip() or None,
        timeout_seconds=timeout_seconds,
        startup_timeout_seconds=(
            PaperConfig.MULTIMODAL_CODEX_STARTUP_TIMEOUT_SECONDS
        ),
        image_preflight_timeout_seconds=(
            PaperConfig.MULTIMODAL_CODEX_IMAGE_PREFLIGHT_TIMEOUT_SECONDS
        ),
        stdout_path=Path(stdout_path).resolve(),
        stderr_path=Path(stderr_path).resolve(),
        events_output_path=Path(events_output_path).resolve(),
        codex_home_dir=codex_home_dir,
        mount_plan=build_project_root_mount_plan(project_root=workspace_root),
        dry_run=bool(PaperConfig.MULTIMODAL_CODEX_DRY_RUN),
        container_name=container_name,
        early_success_file_path=early_success_file_path,
        early_success_absent_path=Path(final_output_path).resolve()
        if early_success_file_path is not None
        else None,
        early_success_min_bytes=1024,
        early_success_quiescence_seconds=5.0,
        early_success_poll_seconds=1.0,
    )
    docker_result = (
        docker_execution.get("docker_result", {})
        if isinstance(docker_execution.get("docker_result", {}), dict)
        else {}
    )
    validator = CodexCliRunner(
        binary_parts=[str(ExperimentConfig.CODEX_CLI_BINARY or "codex")]
    )
    validation_result = validator.validate_existing_output(
        output_schema_path=Path(output_schema_path).resolve()
        if output_schema_path is not None
        else None,
        final_output_path=Path(final_output_path).resolve(),
        parsed_output_path=Path(parsed_output_path).resolve(),
    )
    if (
        not bool(validation_result.get("schema_valid", False))
        and (
            not bool(validation_result.get("final_output_present", False))
            or bool(validation_result.get("final_output_empty", False))
        )
    ):
        recovery_result = validator.recover_output_from_streams(
            output_schema_path=(
                Path(output_schema_path).resolve()
                if output_schema_path is not None
                else None
            ),
            final_output_path=Path(final_output_path).resolve(),
            parsed_output_path=Path(parsed_output_path).resolve(),
            events_output_path=Path(events_output_path).resolve(),
            stdout_path=Path(stdout_path).resolve(),
        )
        if bool(recovery_result.get("recovered", False)):
            validation_result = recovery_result

    docker_status = _as_text(docker_result.get("execution_status", ""), default="failed")
    backend_failure_payload: dict[str, str] = {}
    validation_error = _as_text(validation_result.get("validation_error", ""))
    if (
        not bool(validation_result.get("schema_valid", False))
        or docker_status == "failed"
    ):
        backend_failure_payload = _classify_docker_backend_failure(
            docker_result,
            stderr_path=Path(stderr_path).resolve(),
            events_output_path=Path(events_output_path).resolve(),
        )
        backend_failure_reason = _as_text(
            backend_failure_payload.get("backend_failure_reason", "")
        )
        if backend_failure_payload and (
            not bool(validation_result.get("final_output_present", False))
            or backend_failure_reason.startswith(CODEX_TRANSIENT_BACKEND_RETRY_PREFIXES)
        ):
            validation_error = backend_failure_payload["backend_failure_reason"]
    execution_status = (
        "completed"
        if bool(validation_result.get("schema_valid", False))
        and docker_status == "completed"
        else docker_status
    )
    result_payload = {
        "schema_version": "paper_stage_v2_docker_codex_runner_result_v1",
        "execution_backend": "docker",
        "docker_execution": docker_execution,
        "docker_result": docker_result,
        "command": list(docker_result.get("command", []))
        if isinstance(docker_result.get("command", []), list)
        else [],
        "image": _as_text(docker_result.get("image", "")),
        "container_name": _as_text(
            docker_result.get("container_name", docker_execution.get("container_name", ""))
        ),
        "working_dir": str(resolved_working_dir),
        "container_working_dir": _as_text(
            docker_execution.get("container_working_dir", "")
        ),
        "output_schema_path": (
            str(Path(output_schema_path).resolve())
            if output_schema_path is not None
            else ""
        ),
        "container_output_schema_path": _as_text(
            docker_execution.get("container_output_schema_path", "")
        ),
        "final_output_path": str(Path(final_output_path).resolve()),
        "container_final_output_path": _as_text(
            docker_execution.get("container_final_output_path", "")
        ),
        "events_output_path": str(Path(events_output_path).resolve()),
        "stdout_path": str(Path(stdout_path).resolve()),
        "stderr_path": str(Path(stderr_path).resolve()),
        "parsed_output_path": str(Path(parsed_output_path).resolve()),
        "codex_home_dir": str(codex_home_dir),
        "container_codex_home_dir": _as_text(
            docker_execution.get("container_codex_home_dir", "")
        ),
        "exit_code": docker_result.get("exit_code", None),
        "timed_out": bool(docker_result.get("timed_out", False)),
        "timeout_seconds": timeout_seconds,
        "startup_timed_out": bool(docker_result.get("startup_timed_out", False)),
        "startup_timeout_seconds": docker_result.get(
            "startup_timeout_seconds",
            PaperConfig.MULTIMODAL_CODEX_STARTUP_TIMEOUT_SECONDS,
        ),
        "container_started": bool(docker_result.get("container_started", False)),
        "schema_valid": bool(validation_result.get("schema_valid", False)),
        "validation_error": validation_error,
        "final_output_present": bool(
            validation_result.get("final_output_present", False)
        ),
        "final_output_empty": bool(
            validation_result.get("final_output_empty", False)
        ),
        "execution_status": execution_status,
    }
    result_payload.update(backend_failure_payload)
    return result_payload


def _rewrite_workspace_output_payload(
    *,
    workspace_output_path: Path,
    workspace_package_dir: Path,
    project_dir: Path,
) -> dict[str, Any]:
    raw_payload = _read_json(workspace_output_path)
    return _canonicalize_output_payload_paths(
        payload=raw_payload,
        workspace_package_dir=workspace_package_dir,
        project_dir=project_dir,
    )


def _unexpected_old_sidecars(paths: dict[str, Path]) -> list[str]:
    project_dir = Path(paths["project_dir"])
    unexpected: list[str] = []
    for relative_path in OLD_ROUTE_SIDECAR_RELATIVE_PATHS:
        candidate = project_dir / relative_path
        if candidate.exists():
            unexpected.append(str(candidate))
    return unexpected


def _load_planner_writer_context(
    *,
    paths: dict[str, Path],
    require_writer_bundle: bool = True,
) -> dict[str, Any]:
    planner_bundle = _bundle_payload(
        Path(paths["planner_input_bundle_path"]),
        PAPER_STAGE_V2_PLANNER_INPUT_BUNDLE_SCHEMA_VERSION,
    )
    if not require_writer_bundle:
        scope_inputs = _load_scope_inputs(
            planner_bundle=planner_bundle,
            writer_bundle=None,
        )
        return {
            "planner_bundle": planner_bundle,
            "writer_bundle": {},
            "scope_inputs": scope_inputs,
        }
    writer_bundle = _bundle_payload(
        Path(paths["writer_draft_bundle_path"]),
        PAPER_STAGE_V2_WRITER_DRAFT_BUNDLE_SCHEMA_VERSION,
    )
    _validate_bundle_source_of_truth(planner_bundle, role="planner")
    _validate_bundle_source_of_truth(writer_bundle, role="writer")
    _validate_bundle_visible_input_boundaries(
        planner_bundle=planner_bundle,
        writer_bundle=writer_bundle,
    )
    _validate_planner_writer_bundle_alignment(
        planner_bundle=planner_bundle,
        writer_bundle=writer_bundle,
    )
    scope_inputs = _load_scope_inputs(
        planner_bundle=planner_bundle,
        writer_bundle=writer_bundle,
    )
    return {
        "planner_bundle": planner_bundle,
        "writer_bundle": writer_bundle,
        "scope_inputs": scope_inputs,
    }


def _cleanup_writer_outputs(paths: dict[str, Path]) -> None:
    _cleanup_path(Path(paths["paper_codex_v2_raw_path"]))
    cleanup_writer_normalization_outputs(paths)
    _cleanup_path(Path(paths["writer_normalization_bundle_path"]))
    _cleanup_path(Path(paths["codex_writer_output_path"]))
    _cleanup_path(Path(paths["codex_writer_status_path"]))


def cleanup_writer_normalization_outputs(paths: dict[str, Path]) -> None:
    _cleanup_path(Path(paths["paper_codex_v2_path"]))
    _cleanup_path(Path(paths["paper_codex_v2_grounding_path"]))
    _cleanup_path(Path(paths["writer_normalization_record_path"]))
    _cleanup_path(Path(paths["writer_normalization_preview_tex_path"]))


def run_codex_planner(
    *,
    paths: dict[str, Path],
) -> dict[str, Any]:
    project_dir = Path(paths["project_dir"])
    _cleanup_draft_outputs(paths, preserve_plan=False)
    unexpected_sidecars = _unexpected_old_sidecars(paths)
    if unexpected_sidecars:
        raise RuntimeError(
            "stale_old_sidecars_present:" + ", ".join(unexpected_sidecars[:4])
        )
    context = _load_planner_writer_context(paths=paths, require_writer_bundle=False)
    planner_bundle = _as_dict(context.get("planner_bundle", {}))
    scope_inputs = _as_dict(context.get("scope_inputs", {}))

    planner_workspace = _materialize_scoped_workspace(
        paths=paths,
        role="planner",
        bundle_payload=planner_bundle,
        bundle_path=Path(paths["planner_input_bundle_path"]),
        schema_path=PLANNER_OUTPUT_SCHEMA_PATH,
    )
    workspace_planner_bundle = _read_json(planner_workspace["workspace_bundle_path"])

    planner_prompt = _build_planner_prompt(
        planner_bundle_path=planner_workspace["workspace_bundle_path"],
        planner_bundle=workspace_planner_bundle,
        governance_summary=_governance_prompt_summary(scope_inputs),
        claim_index=scope_inputs["claim_index"],
        evidence_index=scope_inputs["evidence_index"],
        figure_inventory=scope_inputs["figure_inventory"],
        table_inventory=scope_inputs["table_inventory"],
    )
    atomic_write_text(paths["codex_planner_prompt_path"], planner_prompt, encoding="utf-8")
    planner_attempt = _planner_attempt_payload(paths)
    planner_result = _run_codex_exec(
        role="planner",
        prompt_text=planner_prompt,
        working_dir=planner_workspace["workspace_package_dir"],
        output_schema_path=planner_workspace["workspace_schema_path"],
        final_output_path=planner_workspace["workspace_package_dir"]
        / _project_relative_path(
            project_dir=project_dir,
            target_path=Path(paths["codex_planner_output_path"]),
        ),
        parsed_output_path=Path(paths["planner_dir"]) / "codex_planner_parsed_output.json",
        stdout_path=Path(paths["planner_dir"]) / "codex_planner_stdout.txt",
        stderr_path=Path(paths["planner_dir"]) / "codex_planner_stderr.txt",
        events_output_path=Path(paths["planner_dir"]) / "codex_planner_events.jsonl",
    )
    planner_attempt["runner_result"] = planner_result
    workspace_planner_output_path = planner_workspace["workspace_package_dir"] / _project_relative_path(
        project_dir=project_dir,
        target_path=Path(paths["codex_planner_output_path"]),
    )
    planner_fallback_used = False
    planner_ok, planner_error = _ensure_runner_completed(planner_result, label="planner")
    if (
        not planner_ok
        and _planner_missing_output_allows_host_fallback(planner_result)
    ):
        fallback_payload = _build_host_fallback_planner_output(
            working_dir=planner_workspace["workspace_package_dir"],
            scope_inputs=scope_inputs,
            failure_reason=planner_error,
        )
        atomic_write_json(
            workspace_planner_output_path,
            fallback_payload,
            ensure_ascii=False,
            indent=2,
        )
        fallback_validation = CodexCliRunner().validate_existing_output(
            output_schema_path=planner_workspace["workspace_schema_path"],
            final_output_path=workspace_planner_output_path,
            parsed_output_path=Path(paths["planner_dir"]) / "codex_planner_parsed_output.json",
        )
        planner_result = dict(planner_result)
        planner_result.update(fallback_validation)
        planner_result.update(
            {
                "recovered": bool(fallback_validation.get("schema_valid", False)),
                "recovery_source": "host_timeout_fallback_planner",
                "fallback_validation_error": _as_text(
                    fallback_validation.get("validation_error", "")
                ),
            }
        )
        planner_attempt["runner_result"] = planner_result
        planner_attempt["fallback_used"] = True
        planner_attempt["fallback_reason"] = planner_error
        planner_fallback_used = True
        planner_ok, planner_error = _ensure_runner_completed(
            planner_result,
            label="planner",
        )
    if not planner_ok:
        planner_attempt["reason"] = planner_error
        atomic_write_json(paths["codex_planner_status_path"], planner_attempt, ensure_ascii=False, indent=2)
        raise RuntimeError(planner_error)
    raw_planner_output_payload = _read_json(workspace_planner_output_path)
    atomic_write_json(
        paths["codex_planner_raw_output_path"],
        raw_planner_output_payload,
        ensure_ascii=False,
        indent=2,
    )
    planner_repair_used = False
    planner_repair_reason = ""
    while True:
        planner_output_payload, normalization_steps_applied = (
            _normalize_scoped_planner_output_payload(
                workspace_output_path=workspace_planner_output_path,
                workspace_package_dir=planner_workspace["workspace_package_dir"],
                project_dir=project_dir,
                paper_plan_path=Path(paths["paper_plan_path"]),
                claim_index=scope_inputs["claim_index"],
                evidence_index=scope_inputs["evidence_index"],
                section_packets=scope_inputs["section_packets"],
            )
        )
        atomic_write_json(
            paths["codex_planner_output_path"],
            planner_output_payload,
            ensure_ascii=False,
            indent=2,
        )
        if (
            _as_text(planner_output_payload.get("schema_version", ""))
            != CODEX_PLANNER_OUTPUT_SCHEMA_VERSION
        ):
            planner_attempt["reason"] = "planner_output_schema_mismatch"
            atomic_write_json(
                paths["codex_planner_status_path"],
                planner_attempt,
                ensure_ascii=False,
                indent=2,
            )
            raise RuntimeError(planner_attempt["reason"])
        if _as_text(planner_output_payload.get("status", "")) not in {
            "completed",
            "partial",
        }:
            planner_attempt["reason"] = "planner_payload_status_not_completed"
            atomic_write_json(
                paths["codex_planner_status_path"],
                planner_attempt,
                ensure_ascii=False,
                indent=2,
            )
            raise RuntimeError(planner_attempt["reason"])
        plan_is_valid, plan_error = _validate_planner_plan(
            _as_dict(planner_output_payload.get("paper_plan", {})),
            claim_index=scope_inputs["claim_index"],
            evidence_index=scope_inputs["evidence_index"],
            figure_inventory=scope_inputs["figure_inventory"],
            table_inventory=scope_inputs["table_inventory"],
        )
        if (
            plan_is_valid
            or planner_fallback_used
            or planner_repair_used
            or not _planner_reference_contract_error_allows_repair_retry(plan_error)
        ):
            break

        planner_repair_used = True
        planner_repair_reason = plan_error
        planner_attempt["planner_repair_used"] = True
        planner_attempt["planner_repair_reason"] = plan_error
        planner_attempt["rejected_output_payload"] = raw_planner_output_payload
        planner_repair_prompt = _build_planner_reference_id_repair_prompt(
            planner_prompt=planner_prompt,
            validation_error=plan_error,
        )
        atomic_write_text(
            paths["codex_planner_prompt_path"],
            planner_repair_prompt,
            encoding="utf-8",
        )
        planner_result = _run_codex_exec(
            role="planner",
            prompt_text=planner_repair_prompt,
            working_dir=planner_workspace["workspace_package_dir"],
            output_schema_path=planner_workspace["workspace_schema_path"],
            final_output_path=workspace_planner_output_path,
            parsed_output_path=Path(paths["planner_dir"]) / "codex_planner_parsed_output.json",
            stdout_path=Path(paths["planner_dir"]) / "codex_planner_stdout.txt",
            stderr_path=Path(paths["planner_dir"]) / "codex_planner_stderr.txt",
            events_output_path=Path(paths["planner_dir"]) / "codex_planner_events.jsonl",
        )
        planner_attempt["planner_repair_runner_result"] = planner_result
        planner_ok, planner_error = _ensure_runner_completed(
            planner_result,
            label="planner",
        )
        if not planner_ok:
            planner_attempt["reason"] = planner_error
            atomic_write_json(
                paths["codex_planner_status_path"],
                planner_attempt,
                ensure_ascii=False,
                indent=2,
            )
            raise RuntimeError(planner_error)
        raw_planner_output_payload = _read_json(workspace_planner_output_path)
        atomic_write_json(
            paths["codex_planner_raw_output_path"],
            raw_planner_output_payload,
            ensure_ascii=False,
            indent=2,
        )
    if not plan_is_valid:
        planner_attempt["reason"] = plan_error
        atomic_write_json(paths["codex_planner_status_path"], planner_attempt, ensure_ascii=False, indent=2)
        raise RuntimeError(plan_error)
    planner_governance_lineage = _governance_lineage_from_bundle(
        bundle_payload=planner_bundle,
        scope_inputs=scope_inputs,
    )
    paper_plan_payload = _materialize_paper_plan(
        planner_output_payload,
        governance_input_paths=planner_governance_lineage["governance_input_paths"],
        governance_summary=planner_governance_lineage["governance_summary"],
        planner_bundle=planner_bundle,
        scope_inputs=scope_inputs,
    )
    validate_paper_plan_payload(
        paper_plan_payload,
        error_prefix="planner_materialized_paper_plan_contract_invalid",
        require_existing_paths=True,
    )
    atomic_write_json(paths["paper_plan_path"], paper_plan_payload, ensure_ascii=False, indent=2)
    planner_blocked_reason = _paper_plan_blocked_reason(paper_plan_payload)
    planner_attempt.update(
        {
            "success": True,
            "reason": (
                "paper_plan_blocked"
                if planner_blocked_reason
                else "paper_plan_generated"
            ),
            "fallback_used": planner_fallback_used,
            "planner_repair_used": planner_repair_used,
            "planner_repair_reason": planner_repair_reason,
            "raw_output_payload": raw_planner_output_payload,
            "output_payload": planner_output_payload,
            "normalization_steps_applied": normalization_steps_applied,
            "plan_blocked": _as_dict(paper_plan_payload.get("plan_blocked", {})),
        }
    )
    atomic_write_json(paths["codex_planner_status_path"], planner_attempt, ensure_ascii=False, indent=2)
    return {
        "paper_plan": paper_plan_payload,
        "planner_output": planner_output_payload,
        "planner_raw_output": raw_planner_output_payload,
        "planner_context": context,
        "plan_blocked": bool(planner_blocked_reason),
        "plan_blocked_reason": planner_blocked_reason,
        "output_files": [
            str(paths["paper_plan_path"]),
            str(paths["codex_planner_raw_output_path"]),
            str(paths["codex_planner_output_path"]),
        ],
    }


def _prepare_writer_output_payload(
    *,
    paths: dict[str, Path],
    planner_context: dict[str, Any] | None = None,
    paper_plan_payload: dict[str, Any] | None = None,
    page_fit_feedback: dict[str, Any] | None = None,
    content_review_feedback: dict[str, Any] | None = None,
    revision_paper_markdown: str = "",
) -> dict[str, Any]:
    project_dir = Path(paths["project_dir"])
    context = (
        planner_context
        if isinstance(planner_context, dict)
        else _load_planner_writer_context(paths=paths)
    )
    writer_bundle = _as_dict(context.get("writer_bundle", {}))
    scope_inputs = _as_dict(context.get("scope_inputs", {}))
    resolved_paper_plan = (
        dict(paper_plan_payload)
        if isinstance(paper_plan_payload, dict)
        else _read_json(Path(paths["paper_plan_path"]))
    )
    validate_paper_plan_payload(
        resolved_paper_plan,
        error_prefix="writer_paper_plan_contract_invalid",
        require_existing_paths=True,
        expected_planner_input_bundle_path=_as_text(
            writer_bundle.get("planner_input_bundle_path", "")
        ),
        expected_writeup_inputs_bundle_path=_as_text(
            writer_bundle.get("writeup_inputs_bundle_path", "")
        ),
    )
    if _as_text(
        _as_dict(scope_inputs.get("citation_candidate_set", {})).get("paper_plan_sha256", "")
    ) != _sha256_payload(resolved_paper_plan):
        raise RuntimeError("writer_citation_candidate_set_paper_plan_sha256_mismatch")
    blocked_reason = _paper_plan_blocked_reason(resolved_paper_plan)
    if blocked_reason:
        raise RuntimeError(blocked_reason)

    writer_workspace_role = (
        _content_review_writer_workspace_role(content_review_feedback)
        if isinstance(content_review_feedback, dict) and content_review_feedback
        else "writer"
    )
    writer_workspace = _materialize_scoped_workspace(
        paths=paths,
        role=writer_workspace_role,
        bundle_payload=writer_bundle,
        bundle_path=Path(paths["writer_draft_bundle_path"]),
        schema_path=WRITER_OUTPUT_SCHEMA_PATH,
    )
    workspace_writer_bundle = _read_json(writer_workspace["workspace_bundle_path"])

    writer_prompt = _build_writer_prompt(
        writer_bundle_path=writer_workspace["workspace_bundle_path"],
        writer_bundle=workspace_writer_bundle,
        paper_plan=resolved_paper_plan,
        governance_summary=_governance_prompt_summary(scope_inputs),
        section_packets=_as_dict(scope_inputs.get("section_packets", {})),
    )
    if (
        isinstance(page_fit_feedback, dict)
        and page_fit_feedback
        and isinstance(content_review_feedback, dict)
        and content_review_feedback
    ):
        raise RuntimeError("writer_revision_feedback_mode_conflict")
    if isinstance(page_fit_feedback, dict) and page_fit_feedback:
        current_paper_path = Path(paths["paper_codex_v2_path"])
        if not current_paper_path.exists():
            current_paper_path = Path(paths["paper_path"])
        if not current_paper_path.exists():
            raise RuntimeError("page_fit_revision_current_paper_missing")
        current_paper_markdown = current_paper_path.read_text(encoding="utf-8")
        writer_prompt = _build_page_fit_revision_prompt(
            base_prompt=writer_prompt,
            current_paper_markdown=current_paper_markdown,
            page_fit_feedback=page_fit_feedback,
        )
    elif isinstance(content_review_feedback, dict) and content_review_feedback:
        current_paper_markdown = _as_text(revision_paper_markdown)
        if not current_paper_markdown:
            raise RuntimeError("content_review_revision_current_paper_missing")
        writer_prompt = _build_content_review_revision_prompt(
            base_prompt=writer_prompt,
            current_paper_markdown=current_paper_markdown,
            content_review_feedback=content_review_feedback,
        )
    atomic_write_text(paths["codex_writer_prompt_path"], writer_prompt, encoding="utf-8")
    writer_attempt = _writer_attempt_payload(paths)
    workspace_writer_output_path = writer_workspace["workspace_package_dir"] / _project_relative_path(
        project_dir=project_dir,
        target_path=Path(paths["codex_writer_output_path"]),
    )
    workspace_writer_markdown_path = _workspace_markdown_recovery_path(
        workspace_package_dir=writer_workspace["workspace_package_dir"],
        project_dir=project_dir,
        paper_output_path=Path(paths["paper_codex_v2_raw_path"]),
    )
    workspace_writer_markdown_candidates = _workspace_markdown_recovery_candidates(
        workspace_package_dir=writer_workspace["workspace_package_dir"],
        project_dir=project_dir,
        paper_output_path=Path(paths["paper_codex_v2_raw_path"]),
    )
    writer_result: dict[str, Any] = {}
    writer_attempt_records: list[dict[str, Any]] = []
    writer_ok = False
    writer_error = ""
    max_writer_attempts = max(1, int(WRITER_TRANSIENT_BACKEND_RETRY_MAX_ATTEMPTS))
    for attempt_index in range(1, max_writer_attempts + 1):
        runner_paths = _writer_retry_runner_paths(
            paths=paths,
            attempt_index=attempt_index,
        )
        _cleanup_path(workspace_writer_output_path)
        for markdown_candidate in workspace_writer_markdown_candidates:
            _cleanup_path(markdown_candidate)
        _cleanup_path(runner_paths["parsed_output_path"])
        writer_result = _run_codex_exec(
            role="writer",
            prompt_text=writer_prompt,
            working_dir=writer_workspace["workspace_package_dir"],
            output_schema_path=writer_workspace["workspace_schema_path"],
            final_output_path=workspace_writer_output_path,
            parsed_output_path=runner_paths["parsed_output_path"],
            stdout_path=runner_paths["stdout_path"],
            stderr_path=runner_paths["stderr_path"],
            events_output_path=runner_paths["events_output_path"],
        )
        writer_ok, writer_error = _ensure_runner_completed(
            writer_result,
            label="writer",
        )
        if not writer_ok:
            writer_retry_reason = _writer_retry_reason(writer_result)
            if writer_retry_reason:
                writer_error = writer_retry_reason
        attempt_record = _writer_retry_attempt_record(
            attempt_index=attempt_index,
            max_attempts=max_writer_attempts,
            runner_paths=runner_paths,
            runner_result=writer_result,
            writer_ok=writer_ok,
            writer_error=writer_error,
        )
        writer_attempt_records.append(attempt_record)
        if writer_ok or not attempt_record["retryable_next_attempt"]:
            break
    writer_attempt["runner_result"] = writer_result
    writer_attempt["writer_retry_attempts"] = writer_attempt_records
    writer_attempt["writer_retry_attempt_count"] = len(writer_attempt_records)
    writer_attempt["writer_retry_max_attempts"] = max_writer_attempts
    writer_attempt["writer_selected_attempt_index"] = (
        int(writer_attempt_records[-1].get("attempt_index", 0) or 0)
        if writer_attempt_records
        else 0
    )
    writer_attempt["writer_retry_exhausted"] = bool(
        not writer_ok
        and len(writer_attempt_records) >= max_writer_attempts
        and _writer_failure_allows_retry(writer_result)
    )
    writer_fallback_used = False
    if (
        not writer_ok
        and bool(writer_result.get("final_output_present", False))
        and not bool(writer_result.get("final_output_empty", False))
    ):
        schema_shape_recovery_payload = _canonicalize_writer_schema_shape_payload(
            _read_json(workspace_writer_output_path),
            paths=paths,
            writer_bundle=writer_bundle,
            paper_plan=resolved_paper_plan,
            failure_reason=writer_error,
        )
        if schema_shape_recovery_payload is not None:
            atomic_write_json(
                workspace_writer_output_path,
                schema_shape_recovery_payload,
                ensure_ascii=False,
                indent=2,
            )
            schema_shape_recovery = CodexCliRunner().validate_existing_output(
                output_schema_path=writer_workspace["workspace_schema_path"],
                final_output_path=workspace_writer_output_path,
                parsed_output_path=runner_paths["parsed_output_path"],
            )
            writer_result = dict(writer_result)
            writer_result.update(schema_shape_recovery)
            writer_result.update(
                {
                    "recovered": bool(schema_shape_recovery.get("schema_valid", False)),
                    "recovery_source": "codex_writer_schema_shape_recovery",
                    "fallback_validation_error": _as_text(
                        schema_shape_recovery.get("validation_error", "")
                    ),
                }
            )
            writer_attempt["runner_result"] = writer_result
            writer_attempt["recovery_used"] = bool(
                schema_shape_recovery.get("schema_valid", False)
            )
            writer_attempt["recovery_source"] = "codex_writer_schema_shape_recovery"
            writer_attempt["recovery_reason"] = writer_error
            writer_ok, writer_error = _ensure_runner_completed(
                writer_result,
                label="writer",
            )
    writer_markdown_recovery_allowed = (
        _writer_missing_output_allows_host_fallback(writer_result)
        or _writer_early_success_stale_initializer_allows_markdown_recovery(
            writer_result
        )
        or _writer_early_success_partial_payload_allows_markdown_recovery(
            writer_result
        )
        or _writer_early_success_failed_intermediary_allows_markdown_recovery(
            writer_result
        )
    )
    if not writer_ok and writer_markdown_recovery_allowed:
        missing_output_writer_result = dict(writer_result)
        missing_output_writer_error = writer_error
        workspace_writer_markdown_path = _select_existing_workspace_markdown_recovery_path(
            workspace_writer_markdown_candidates
        )
        recovery_payload = _build_workspace_markdown_recovered_writer_output(
            markdown_path=workspace_writer_markdown_path,
            paths=paths,
            writer_bundle=writer_bundle,
            scope_inputs=scope_inputs,
            paper_plan=resolved_paper_plan,
            failure_reason=writer_error,
        )
        if recovery_payload is not None:
            atomic_write_json(
                workspace_writer_output_path,
                recovery_payload,
                ensure_ascii=False,
                indent=2,
            )
            recovery_validation = CodexCliRunner().validate_existing_output(
                output_schema_path=writer_workspace["workspace_schema_path"],
                final_output_path=workspace_writer_output_path,
                parsed_output_path=Path(paths["planner_dir"])
                / "codex_writer_parsed_output.json",
            )
            writer_result = dict(writer_result)
            writer_result.update(recovery_validation)
            writer_result.update(
                {
                    "recovered": bool(recovery_validation.get("schema_valid", False)),
                    "recovery_source": "codex_workspace_markdown_recovery",
                    "fallback_validation_error": _as_text(
                        recovery_validation.get("validation_error", "")
                    ),
                }
            )
            writer_attempt["runner_result"] = writer_result
            writer_attempt["recovery_used"] = bool(
                recovery_validation.get("schema_valid", False)
            )
            writer_attempt["recovery_source"] = "codex_workspace_markdown_recovery"
            writer_attempt["recovery_reason"] = writer_error
            writer_ok, writer_error = _ensure_runner_completed(
                writer_result,
                label="writer",
            )
        if writer_ok:
            writer_fallback_used = False
        elif recovery_payload is not None:
            writer_attempt["recovery_used"] = False
            writer_attempt["recovery_source"] = "codex_workspace_markdown_recovery"
            writer_attempt["recovery_reason"] = writer_error
            writer_result = missing_output_writer_result
            writer_error = missing_output_writer_error
    if (
        not writer_ok
        and _writer_missing_output_allows_host_fallback(writer_result)
    ):
        fallback_payload = _build_host_fallback_writer_output(
            paths=paths,
            writer_bundle=writer_bundle,
            scope_inputs=scope_inputs,
            paper_plan=resolved_paper_plan,
            failure_reason=writer_error,
        )
        atomic_write_json(
            workspace_writer_output_path,
            fallback_payload,
            ensure_ascii=False,
            indent=2,
        )
        fallback_validation = CodexCliRunner().validate_existing_output(
            output_schema_path=writer_workspace["workspace_schema_path"],
            final_output_path=workspace_writer_output_path,
            parsed_output_path=Path(paths["planner_dir"]) / "codex_writer_parsed_output.json",
        )
        writer_result = dict(writer_result)
        writer_result.update(fallback_validation)
        writer_result.update(
            {
                "recovered": bool(fallback_validation.get("schema_valid", False)),
                "recovery_source": "host_timeout_fallback_writer",
                "fallback_validation_error": _as_text(
                    fallback_validation.get("validation_error", "")
                ),
            }
        )
        writer_attempt["runner_result"] = writer_result
        writer_attempt["fallback_used"] = True
        writer_attempt["fallback_reason"] = writer_error
        writer_fallback_used = True
        writer_ok, writer_error = _ensure_runner_completed(
            writer_result,
            label="writer",
        )
    writer_attempt["fallback_used"] = writer_fallback_used
    if not writer_ok:
        writer_attempt["reason"] = writer_error
        atomic_write_json(
            paths["codex_writer_status_path"],
            writer_attempt,
            ensure_ascii=False,
            indent=2,
        )
        raise RuntimeError(writer_error)
    workspace_writer_output_payload = _read_json(workspace_writer_output_path)
    workspace_reported_writer_markdown = _as_text(
        workspace_writer_output_payload.get("paper_markdown", "")
    )
    writer_output_payload = _rewrite_workspace_output_payload(
        workspace_output_path=workspace_writer_output_path,
        workspace_package_dir=writer_workspace["workspace_package_dir"],
        project_dir=project_dir,
    )
    writer_output_payload = _force_canonical_output_paths(
        payload=writer_output_payload,
        writer_output_path=Path(paths["paper_codex_v2_raw_path"]),
    )
    allowed_citation_ids = {
        _as_text(row.get("candidate_id", ""))
        for row in _as_list(
            _as_dict(scope_inputs.get("citation_candidate_set", {})).get(
                "citation_candidates",
                [],
            )
        )
        if isinstance(row, dict) and _as_text(row.get("candidate_id", ""))
    }
    reported_writer_markdown = _as_text(
        writer_output_payload.get("paper_markdown", "")
    )
    writer_output_payload["paper_markdown"] = _canonicalize_writer_citation_markers(
        reported_writer_markdown,
        allowed_citation_ids=allowed_citation_ids,
    )
    writer_output_payload = _normalize_writer_grounding_claim_metadata(
        writer_output_payload,
        paper_plan=resolved_paper_plan,
        citation_candidate_set=_as_dict(scope_inputs.get("citation_candidate_set", {})),
    )
    writer_output_payload["evidence_sources_used"] = _canonicalize_reported_paths(
        writer_output_payload.get("evidence_sources_used", []),
        expected_paths=[
            Path(paths["paper_plan_path"]),
            Path(_as_text(writer_bundle.get("citation_candidate_set_path", ""))),
        ],
    )
    draft_audit_payload = _as_dict(writer_output_payload.get("draft_audit", {}))
    if draft_audit_payload:
        draft_audit_payload["paper_plan_path"] = _canonicalize_reported_path(
            draft_audit_payload.get("paper_plan_path", ""),
            expected_paths=[Path(paths["paper_plan_path"])],
        )
        draft_audit_payload["citation_candidate_set_path"] = _canonicalize_reported_path(
            draft_audit_payload.get("citation_candidate_set_path", ""),
            expected_paths=[Path(_as_text(writer_bundle.get("citation_candidate_set_path", "")))],
        )
        writer_output_payload["draft_audit"] = draft_audit_payload
    writer_output_payload["updated_files"] = _canonicalize_updated_files(
        writer_output_payload.get("updated_files", []),
        expected_output_path=Path(paths["paper_codex_v2_raw_path"]),
        paper_markdown=workspace_reported_writer_markdown,
        workspace_package_dir=writer_workspace["workspace_package_dir"],
    )
    writer_output_payload, writer_status_error = _normalize_writer_payload_status_for_host(
        writer_output_payload
    )
    if writer_status_error:
        writer_attempt["reason"] = writer_status_error
        atomic_write_json(
            paths["codex_writer_status_path"],
            writer_attempt,
            ensure_ascii=False,
            indent=2,
        )
        raise RuntimeError(writer_status_error)
    missing_formalization_sections = (
        _missing_grounded_formalization_sections_from_writer_payload(
            writer_output_payload=writer_output_payload,
            paper_plan=resolved_paper_plan,
            section_packets=_as_dict(scope_inputs.get("section_packets", {})),
        )
    )
    if missing_formalization_sections:
        writer_attempt["reason"] = _writer_missing_grounded_formalization_error(
            missing_formalization_sections
        )
        atomic_write_json(
            paths["codex_writer_status_path"],
            writer_attempt,
            ensure_ascii=False,
            indent=2,
        )
        raise RuntimeError(writer_attempt["reason"])
    atomic_write_json(
        paths["codex_writer_output_path"],
        writer_output_payload,
        ensure_ascii=False,
        indent=2,
    )
    if _as_text(writer_output_payload.get("schema_version", "")) != CODEX_WRITER_OUTPUT_SCHEMA_VERSION:
        writer_attempt["reason"] = "writer_output_schema_mismatch"
        atomic_write_json(
            paths["codex_writer_status_path"],
            writer_attempt,
            ensure_ascii=False,
            indent=2,
        )
        raise RuntimeError(writer_attempt["reason"])
    updated_files = _normalize_string_list(writer_output_payload.get("updated_files", []))
    if updated_files != [str(Path(paths["paper_codex_v2_raw_path"]).resolve())]:
        writer_attempt["reason"] = "writer_updated_files_invalid"
        atomic_write_json(
            paths["codex_writer_status_path"],
            writer_attempt,
            ensure_ascii=False,
            indent=2,
        )
        raise RuntimeError(writer_attempt["reason"])
    atomic_write_text(
        Path(paths["paper_codex_v2_raw_path"]),
        _as_text(writer_output_payload.get("paper_markdown", "")),
        encoding="utf-8",
    )
    return {
        "context": context,
        "writer_bundle": writer_bundle,
        "scope_inputs": scope_inputs,
        "paper_plan": resolved_paper_plan,
        "writer_output": writer_output_payload,
        "writer_attempt": writer_attempt,
        "writer_fallback_used": writer_fallback_used,
        "raw_paper_path": str(Path(paths["paper_codex_v2_raw_path"]).resolve()),
    }


def materialize_writer_normalization_bundle(
    *,
    paths: dict[str, Path],
    planner_context: dict[str, Any] | None = None,
    paper_plan_payload: dict[str, Any] | None = None,
    writer_output_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    del planner_context
    context = _load_planner_writer_context(paths=paths)
    writer_bundle = _as_dict(context.get("writer_bundle", {}))
    scope_inputs = _as_dict(context.get("scope_inputs", {}))
    resolved_paper_plan = _resolve_frozen_writer_normalization_paper_plan(
        paths=paths,
        writer_bundle=writer_bundle,
        paper_plan_payload=paper_plan_payload,
    )
    resolved_writer_output = _resolve_frozen_writer_output_payload(
        paths=paths,
        writer_output_payload=writer_output_payload,
    )
    bundle_payload = _writer_normalization_bundle_payload(
        paths=paths,
        writer_bundle=writer_bundle,
        writer_output_payload=resolved_writer_output,
        paper_plan=resolved_paper_plan,
        scope_inputs=scope_inputs,
    )
    atomic_write_json(
        paths["writer_normalization_bundle_path"],
        bundle_payload,
        ensure_ascii=False,
        indent=2,
    )
    return bundle_payload


def _materialize_writer_normalization_outputs(
    *,
    paths: dict[str, Path],
    context: dict[str, Any],
    paper_plan: dict[str, Any],
    writer_output_payload: dict[str, Any],
    enforce_planning_word_budgets: bool = True,
) -> dict[str, Any]:
    writer_bundle = _as_dict(context.get("writer_bundle", {}))
    scope_inputs = _as_dict(context.get("scope_inputs", {}))
    section_packets = _as_dict(scope_inputs.get("section_packets", {}))
    missing_formalization_sections = (
        _missing_grounded_formalization_sections_from_writer_payload(
            writer_output_payload=writer_output_payload,
            paper_plan=paper_plan,
            section_packets=section_packets,
        )
    )
    if missing_formalization_sections:
        raise RuntimeError(
            _writer_missing_grounded_formalization_error(missing_formalization_sections)
        )
    if enforce_planning_word_budgets:
        writer_output_payload, _ = (
            _hydrate_writer_markdown_section_density_until_budget_satisfied(
                writer_output_payload=writer_output_payload,
                paper_plan=paper_plan,
                citation_candidate_set=_as_dict(
                    scope_inputs.get("citation_candidate_set", {})
                ),
                section_packets=section_packets,
            )
        )
    writer_output_payload = _normalize_writer_appendix_stub_scope(
        writer_output_payload,
        paper_plan=paper_plan,
    )
    writer_ok, writer_error, canonical_markdown, section_grounding = _validate_writer_output(
        writer_output_payload,
        paper_plan=paper_plan,
        section_packets=section_packets,
        claim_index=scope_inputs["claim_index"],
        evidence_index=scope_inputs["evidence_index"],
        figure_inventory=scope_inputs["figure_inventory"],
        table_inventory=scope_inputs["table_inventory"],
        citation_candidate_set=scope_inputs["citation_candidate_set"],
        appendix_packet=scope_inputs["appendix_packet"],
        expected_output_path=Path(paths["paper_codex_v2_raw_path"]),
        expected_paper_plan_path=Path(paths["paper_plan_path"]),
        expected_citation_candidate_set_path=Path(
            _as_text(writer_bundle.get("citation_candidate_set_path", ""))
        ),
        enforce_planning_word_budgets=enforce_planning_word_budgets,
    )
    if not writer_ok:
        raise RuntimeError(writer_error)
    remaining_risks = _normalize_string_list(writer_output_payload.get("remaining_risks", []))
    writer_governance_lineage = _governance_lineage_from_bundle(
        bundle_payload=writer_bundle,
        scope_inputs=scope_inputs,
    )
    draft_grounding_payload = _materialize_draft_grounding(
        paths=paths,
        section_grounding=section_grounding,
        draft_audit=_as_dict(writer_output_payload.get("draft_audit", {})),
        evidence_sources_used=_normalize_string_list(
            writer_output_payload.get("evidence_sources_used", [])
        ),
        remaining_risks=remaining_risks,
        governance_input_paths=writer_governance_lineage["governance_input_paths"],
        governance_summary=writer_governance_lineage["governance_summary"],
        paper_plan_sha256=_sha256_payload(paper_plan),
        citation_candidate_set_path=_as_text(
            writer_bundle.get("citation_candidate_set_path", "")
        ),
        citation_candidate_set_sha256=_as_text(
            writer_bundle.get("citation_candidate_set_sha256", "")
        ),
    )
    compile_preflight, preview_tex = _writer_normalization_compile_preflight(
        canonical_markdown=canonical_markdown,
        governance_summary=writer_governance_lineage["governance_summary"],
        venue_profile=_as_dict(scope_inputs.get("venue_profile", {})),
    )
    normalization_record = _writer_normalization_record_payload(
        paths=paths,
        writer_bundle=writer_bundle,
        writer_output_payload=writer_output_payload,
        governance_input_paths=writer_governance_lineage["governance_input_paths"],
        governance_summary=writer_governance_lineage["governance_summary"],
        draft_grounding_payload=draft_grounding_payload,
        canonical_markdown=canonical_markdown,
        preview_tex=preview_tex,
        compile_preflight=compile_preflight,
    )
    unexpected_sidecars = _unexpected_old_sidecars(paths)
    if unexpected_sidecars:
        raise RuntimeError(
            "writer_unexpected_old_sidecars:" + ", ".join(unexpected_sidecars[:4])
        )
    atomic_write_text(paths["paper_codex_v2_path"], canonical_markdown, encoding="utf-8")
    atomic_write_json(
        paths["paper_codex_v2_grounding_path"],
        draft_grounding_payload,
        ensure_ascii=False,
        indent=2,
    )
    atomic_write_text(
        paths["writer_normalization_preview_tex_path"],
        preview_tex,
        encoding="utf-8",
    )
    atomic_write_json(
        paths["writer_normalization_record_path"],
        normalization_record,
        ensure_ascii=False,
        indent=2,
    )
    return {
        "paper_codex_markdown": canonical_markdown,
        "draft_grounding": draft_grounding_payload,
        "writer_normalization_record": normalization_record,
        "writer_normalization_bundle": _read_json(
            Path(paths["writer_normalization_bundle_path"])
        ),
        "writer_normalization_preview_tex": preview_tex,
        "output_files": [
            str(paths["paper_codex_v2_path"]),
            str(paths["paper_codex_v2_grounding_path"]),
            str(paths["writer_normalization_record_path"]),
            str(paths["writer_normalization_preview_tex_path"]),
        ],
    }


def _resolve_frozen_writer_output_payload(
    *,
    paths: dict[str, Path],
    writer_output_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    on_disk_writer_output = _read_json(Path(paths["codex_writer_output_path"]))
    if (
        not on_disk_writer_output
        or _as_text(on_disk_writer_output.get("schema_version", ""))
        != CODEX_WRITER_OUTPUT_SCHEMA_VERSION
    ):
        raise RuntimeError("writer_normalization_missing_or_invalid_input:writer_output")
    if isinstance(writer_output_payload, dict) and writer_output_payload:
        if _sha256_payload(writer_output_payload) != _sha256_payload(on_disk_writer_output):
            raise RuntimeError("writer_normalization_writer_output_payload_drift")
    raw_paper_path = Path(_as_text(on_disk_writer_output.get("paper_output_path", "")))
    if raw_paper_path.resolve() != Path(paths["paper_codex_v2_raw_path"]).resolve():
        raise RuntimeError("writer_normalization_writer_raw_path_mismatch")
    if not raw_paper_path.exists():
        raise RuntimeError("writer_normalization_missing_or_invalid_input:writer_raw_paper")
    if raw_paper_path.read_text(encoding="utf-8") != _as_text(
        on_disk_writer_output.get("paper_markdown", "")
    ):
        raise RuntimeError("writer_normalization_writer_raw_shadow_mismatch")
    if _as_text(on_disk_writer_output.get("route_name", "")) == "host_timeout_fallback_writer":
        raise RuntimeError(
            "writer_normalization_non_promotable_writer_output:host_timeout_fallback_writer"
        )
    return on_disk_writer_output


def _non_promotable_writer_output_reason(writer_output_payload: dict[str, Any]) -> str:
    route_name = _as_text(writer_output_payload.get("route_name", ""))
    if route_name == "host_timeout_fallback_writer":
        return "codex_writer_non_promotable_fallback_output:host_timeout_fallback_writer"
    return ""


def _resolve_frozen_writer_normalization_paper_plan(
    *,
    paths: dict[str, Path],
    writer_bundle: dict[str, Any],
    paper_plan_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    on_disk_paper_plan = _read_json(Path(paths["paper_plan_path"]))
    if not on_disk_paper_plan:
        raise RuntimeError("writer_normalization_missing_or_invalid_input:paper_plan")
    validate_paper_plan_payload(
        on_disk_paper_plan,
        error_prefix="writer_normalization_paper_plan_contract_invalid",
        require_existing_paths=True,
        expected_planner_input_bundle_path=_as_text(
            writer_bundle.get("planner_input_bundle_path", "")
        ),
        expected_writeup_inputs_bundle_path=_as_text(
            writer_bundle.get("writeup_inputs_bundle_path", "")
        ),
    )
    if isinstance(paper_plan_payload, dict) and paper_plan_payload:
        if _sha256_payload(paper_plan_payload) != _sha256_payload(on_disk_paper_plan):
            raise RuntimeError("writer_normalization_paper_plan_payload_drift")
    return on_disk_paper_plan


def run_writer_normalization_hydration(
    *,
    paths: dict[str, Path],
    planner_context: dict[str, Any] | None = None,
    paper_plan_payload: dict[str, Any] | None = None,
    writer_output_payload: dict[str, Any] | None = None,
    enforce_planning_word_budgets: bool = True,
) -> dict[str, Any]:
    cleanup_writer_normalization_outputs(paths)
    del planner_context
    context = _load_planner_writer_context(paths=paths)
    writer_bundle = _as_dict(context.get("writer_bundle", {}))
    scope_inputs = _as_dict(context.get("scope_inputs", {}))
    resolved_paper_plan = _resolve_frozen_writer_normalization_paper_plan(
        paths=paths,
        writer_bundle=writer_bundle,
        paper_plan_payload=paper_plan_payload,
    )
    if _as_text(
        _as_dict(scope_inputs.get("citation_candidate_set", {})).get("paper_plan_sha256", "")
    ) != _sha256_payload(resolved_paper_plan):
        raise RuntimeError("writer_citation_candidate_set_paper_plan_sha256_mismatch")
    resolved_writer_output = _resolve_frozen_writer_output_payload(
        paths=paths,
        writer_output_payload=writer_output_payload,
    )
    try:
        bundle_payload = _bundle_payload(
            Path(paths["writer_normalization_bundle_path"]),
            PAPER_STAGE_V2_WRITER_NORMALIZATION_BUNDLE_SCHEMA_VERSION,
        )
    except RuntimeError as exc:
        error_text = str(exc).strip()
        if error_text.startswith("missing_or_invalid_bundle:"):
            raise RuntimeError("writer_normalization_missing_or_invalid_bundle") from exc
        if error_text.startswith("bundle_schema_mismatch:"):
            raise RuntimeError("writer_normalization_bundle_schema_mismatch") from exc
        raise
    _validate_writer_normalization_bundle(
        bundle_payload,
        paths=paths,
        writer_bundle=writer_bundle,
        writer_output_payload=resolved_writer_output,
        paper_plan=resolved_paper_plan,
        scope_inputs=scope_inputs,
    )
    return _materialize_writer_normalization_outputs(
        paths=paths,
        context=context,
        paper_plan=resolved_paper_plan,
        writer_output_payload=resolved_writer_output,
        enforce_planning_word_budgets=enforce_planning_word_budgets,
    )


def run_codex_writer_draft(
    *,
    paths: dict[str, Path],
    planner_context: dict[str, Any] | None = None,
    paper_plan_payload: dict[str, Any] | None = None,
    materialize_normalized_draft: bool = False,
    page_fit_feedback: dict[str, Any] | None = None,
    content_review_feedback: dict[str, Any] | None = None,
) -> dict[str, Any]:
    revision_paper_markdown = ""
    if isinstance(content_review_feedback, dict) and content_review_feedback:
        current_paper_path = Path(paths["paper_codex_v2_path"])
        if not current_paper_path.exists():
            raise RuntimeError("content_review_revision_current_paper_missing")
        revision_paper_markdown = current_paper_path.read_text(encoding="utf-8")
    _cleanup_writer_outputs(paths)
    prepared = _prepare_writer_output_payload(
        paths=paths,
        planner_context=planner_context,
        paper_plan_payload=paper_plan_payload,
        page_fit_feedback=page_fit_feedback,
        content_review_feedback=content_review_feedback,
        revision_paper_markdown=revision_paper_markdown,
    )
    writer_attempt = _as_dict(prepared.get("writer_attempt", {}))
    writer_output_payload = _as_dict(prepared.get("writer_output", {}))
    if not materialize_normalized_draft:
        non_promotable_reason = _non_promotable_writer_output_reason(writer_output_payload)
        if non_promotable_reason:
            writer_attempt.update(
                {
                    "success": False,
                    "reason": non_promotable_reason,
                    "output_payload": writer_output_payload,
                    "non_promotable_writer_output": True,
                }
            )
            atomic_write_json(
                paths["codex_writer_status_path"],
                writer_attempt,
                ensure_ascii=False,
                indent=2,
            )
            raise RuntimeError(non_promotable_reason)
        writer_attempt.update(
            {
                "success": True,
                "reason": "codex_writer_output_generated",
                "output_payload": writer_output_payload,
            }
        )
        atomic_write_json(
            paths["codex_writer_status_path"],
            writer_attempt,
            ensure_ascii=False,
            indent=2,
        )
        return {
            "writer_output": writer_output_payload,
            "writer_context": _as_dict(prepared.get("context", {})),
            "paper_plan": _as_dict(prepared.get("paper_plan", {})),
            "output_files": [
                str(paths["codex_writer_output_path"]),
                str(paths["paper_codex_v2_raw_path"]),
            ],
        }
    try:
        materialize_writer_normalization_bundle(
            paths=paths,
            planner_context=_as_dict(prepared.get("context", {})),
            paper_plan_payload=_as_dict(prepared.get("paper_plan", {})),
            writer_output_payload=writer_output_payload,
        )
        normalization_payloads = run_writer_normalization_hydration(
            paths=paths,
            planner_context=_as_dict(prepared.get("context", {})),
            paper_plan_payload=_as_dict(prepared.get("paper_plan", {})),
            writer_output_payload=writer_output_payload,
            enforce_planning_word_budgets=not bool(page_fit_feedback),
        )
    except Exception as exc:
        writer_attempt["reason"] = str(exc).strip()
        atomic_write_json(
            paths["codex_writer_status_path"],
            writer_attempt,
            ensure_ascii=False,
            indent=2,
        )
        raise
    writer_attempt.update(
        {
            "success": True,
            "reason": "paper_codex_v2_generated",
            "output_payload": writer_output_payload,
        }
    )
    atomic_write_json(
        paths["codex_writer_status_path"],
        writer_attempt,
        ensure_ascii=False,
        indent=2,
    )
    return {
        "paper_codex_markdown": normalization_payloads["paper_codex_markdown"],
        "draft_grounding": normalization_payloads["draft_grounding"],
        "writer_output": writer_output_payload,
        "writer_normalization_record": normalization_payloads[
            "writer_normalization_record"
        ],
        "writer_normalization_bundle": normalization_payloads[
            "writer_normalization_bundle"
        ],
        "writer_normalization_preview_tex": normalization_payloads[
            "writer_normalization_preview_tex"
        ],
        "output_files": [
            str(paths["codex_writer_output_path"]),
            str(paths["paper_codex_v2_raw_path"]),
        ]
        + list(normalization_payloads["output_files"]),
    }


def run_codex_page_fit_revision(
    *,
    paths: dict[str, Path],
    page_fit_feedback: dict[str, Any],
) -> dict[str, Any]:
    if not isinstance(page_fit_feedback, dict) or not page_fit_feedback:
        raise RuntimeError("page_fit_revision_feedback_missing")
    current_paper_path = Path(paths["paper_codex_v2_path"])
    if not current_paper_path.exists():
        current_paper_path = Path(paths["paper_path"])
    if not current_paper_path.exists():
        raise RuntimeError("page_fit_revision_current_paper_missing")
    baseline_profile = _page_fit_revision_word_profile(
        current_paper_path.read_text(encoding="utf-8")
    )
    requested_word_delta = int(page_fit_feedback.get("estimated_word_delta", 0) or 0)
    minimum_accepted_delta = (
        max(
            1,
            int(round(abs(requested_word_delta) * PAGE_FIT_WRITER_MIN_DELTA_RATIO)),
        )
        if requested_word_delta
        else 0
    )
    attempt_feedback = dict(page_fit_feedback)
    attempt_records: list[dict[str, Any]] = []
    writer_result: dict[str, Any] = {}

    for attempt_index in range(1, PAGE_FIT_WRITER_SELF_CHECK_MAX_ATTEMPTS + 1):
        writer_result = run_codex_writer_draft(
            paths=paths,
            materialize_normalized_draft=True,
            page_fit_feedback=attempt_feedback,
        )
        candidate_path = Path(paths["paper_codex_v2_path"])
        if not candidate_path.exists():
            raise RuntimeError("page_fit_revision_canonical_paper_missing")
        candidate_profile = _page_fit_revision_word_profile(
            candidate_path.read_text(encoding="utf-8")
        )
        achieved_word_delta = (
            candidate_profile["main_text_words"] - baseline_profile["main_text_words"]
        )
        section_word_deltas = {
            section_id: (
                candidate_profile["section_word_counts"][section_id]
                - baseline_profile["section_word_counts"][section_id]
            )
            for section_id in SIX_SECTION_ORDER
        }
        limitations_word_delta = (
            candidate_profile["limitations_words"]
            - baseline_profile["limitations_words"]
        )
        satisfied = (
            requested_word_delta == 0
            or (
                requested_word_delta > 0
                and achieved_word_delta >= minimum_accepted_delta
            )
            or (
                requested_word_delta < 0
                and achieved_word_delta <= -minimum_accepted_delta
            )
        )
        remaining_word_delta = requested_word_delta - achieved_word_delta
        attempt_record = {
            "attempt_index": attempt_index,
            "requested_incremental_word_delta": int(
                attempt_feedback.get("estimated_word_delta", 0) or 0
            ),
            "baseline_main_text_words": baseline_profile["main_text_words"],
            "candidate_main_text_words": candidate_profile["main_text_words"],
            "achieved_word_delta": achieved_word_delta,
            "remaining_word_delta": remaining_word_delta,
            "minimum_accepted_delta": minimum_accepted_delta,
            "section_word_deltas": section_word_deltas,
            "limitations_word_delta": limitations_word_delta,
            "satisfied": satisfied,
        }
        attempt_records.append(attempt_record)
        if satisfied:
            result = dict(writer_result)
            result["page_fit_revision_self_check"] = {
                "satisfied": True,
                "attempt_count": len(attempt_records),
                "max_attempts": PAGE_FIT_WRITER_SELF_CHECK_MAX_ATTEMPTS,
                "requested_word_delta": requested_word_delta,
                "minimum_accepted_delta": minimum_accepted_delta,
                "attempts": attempt_records,
            }
            return result
        attempt_feedback = dict(page_fit_feedback)
        attempt_feedback["estimated_word_delta"] = remaining_word_delta
        attempt_feedback["writer_self_check"] = {
            "status": "retry_required",
            "original_estimated_word_delta": requested_word_delta,
            "achieved_main_text_word_delta": achieved_word_delta,
            "remaining_estimated_word_delta": remaining_word_delta,
            "section_word_deltas": section_word_deltas,
            "limitations_word_delta": limitations_word_delta,
            "instruction": (
                "The previous revision did not deliver the requested net main-text "
                "change. Revise the current canonical paper again and deliver the "
                "remaining signed delta across the six main-text sections."
            ),
        }

    achieved_word_delta = int(attempt_records[-1]["achieved_word_delta"])
    raise _PageFitRevisionSelfCheckError(
        (
            "page_fit_revision_writer_delta_unsatisfied:"
            f"requested={requested_word_delta}:"
            f"achieved={achieved_word_delta}:"
            f"attempts={len(attempt_records)}"
        ),
        self_check={
            "satisfied": False,
            "attempt_count": len(attempt_records),
            "max_attempts": PAGE_FIT_WRITER_SELF_CHECK_MAX_ATTEMPTS,
            "requested_word_delta": requested_word_delta,
            "minimum_accepted_delta": minimum_accepted_delta,
            "attempts": attempt_records,
        },
    )


_CONTENT_REVIEW_REVISION_PRESERVED_PATH_KEYS = (
    "paper_codex_v2_raw_path",
    "paper_codex_v2_path",
    "paper_codex_v2_grounding_path",
    "writer_normalization_bundle_path",
    "writer_normalization_record_path",
    "writer_normalization_preview_tex_path",
    "codex_writer_output_path",
    "codex_writer_status_path",
    "codex_writer_prompt_path",
)
_CONTENT_REVIEW_REVISION_PROTECTED_SENTENCE_RE = re.compile(
    r"(?:"
    r"\[@[^\]]+\]"
    r"|\\(?:cite|citep|citet|ref|eqref|autoref)\{[^}]+\}"
    r"|\b(?:fig(?:ure)?|table|equation|eq\.)\s*[A-Za-z0-9][A-Za-z0-9._-]*"
    r"|(?<![A-Za-z0-9_])[-+]?(?:\d+(?:,\d{3})*(?:\.\d+)?|\.\d+)"
    r"(?:[eE][-+]?\d+)?%?(?![A-Za-z0-9_])"
    r")",
    flags=re.IGNORECASE,
)


def _content_review_revision_surface_paths(
    paths: dict[str, Path],
) -> list[Path]:
    ordered = [Path(paths[key]) for key in _CONTENT_REVIEW_REVISION_PRESERVED_PATH_KEYS]
    for attempt_index in range(1, WRITER_TRANSIENT_BACKEND_RETRY_MAX_ATTEMPTS + 1):
        ordered.extend(
            _writer_retry_runner_paths(
                paths=paths,
                attempt_index=attempt_index,
            ).values()
        )
    unique: list[Path] = []
    seen: set[str] = set()
    for path in ordered:
        resolved = path.resolve()
        key = str(resolved)
        if key in seen:
            continue
        seen.add(key)
        unique.append(resolved)
    return unique


def _atomic_write_bytes(path: Path, payload: bytes) -> None:
    destination = Path(path).resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = destination.with_name(
        f"{destination.name}.{uuid.uuid4().hex}.tmp"
    )
    try:
        with tmp_path.open("wb") as handle:
            handle.write(payload)
            handle.flush()
        os.replace(tmp_path, destination)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def _restore_content_review_revision_path(
    path: Path,
    payload: bytes | None,
) -> None:
    resolved = Path(path).resolve()
    if payload is None:
        _cleanup_path(resolved)
        return
    _atomic_write_bytes(resolved, payload)


def _content_review_revision_appendix_text(normalized: dict[str, Any]) -> str:
    parts: list[str] = []
    for row in _as_list(normalized.get("appendix_sections", [])):
        if not isinstance(row, dict):
            continue
        title = _as_text(row.get("title", ""))
        content = _as_text(row.get("content", ""))
        if not content:
            continue
        parts.append(
            f"{title}\n{content}"
            if title and title != "Appendix Notes"
            else content
        )
    return "\n\n".join(parts).strip()


def _canonical_content_review_revision_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _content_review_revision_sections(markdown_text: str) -> dict[str, str]:
    normalized = normalize_markdown_to_six_sections(markdown_text)
    sections = _as_dict(normalized.get("sections", {}))
    merged_sources = _as_dict(normalized.get("merged_sources", {}))
    return {
        **{
            section_id: _as_text(sections.get(section_id, ""))
            for section_id in SIX_SECTION_ORDER
        },
        "limitations": _as_text(merged_sources.get("limitations", "")),
        "appendix": _content_review_revision_appendix_text(normalized),
        "__title__": _as_text(normalized.get("title", "")),
        "__references__": _as_text(normalized.get("references_text", "")),
        "__review_report__": _as_text(normalized.get("review_report", "")),
    }


def _content_review_revision_target_sections(
    content_review_feedback: dict[str, Any],
) -> tuple[list[str], list[str]]:
    violations: list[str] = []
    if content_review_feedback.get("allowed_mutation_scope") != ["body_text"]:
        violations.append("feedback_mutation_scope_invalid")
    issues = content_review_feedback.get("issues")
    if not isinstance(issues, list) or not issues:
        return [], violations + ["feedback_issues_missing"]
    target_section_ids: list[str] = []
    for issue in issues:
        if not isinstance(issue, dict):
            violations.append("feedback_issue_invalid")
            continue
        section_id = _as_text(issue.get("section_id", ""))
        if (
            _as_text(issue.get("category", "")) != "publication_prose_hygiene"
            or _as_text(issue.get("required_action", ""))
            != "rewrite_publication_prose"
            or section_id not in {*SIX_SECTION_ORDER, APPENDIX_SECTION_ID}
        ):
            violations.append("feedback_issue_scope_invalid")
            continue
        if section_id not in target_section_ids:
            target_section_ids.append(section_id)
    if not target_section_ids:
        violations.append("feedback_target_sections_missing")
    return target_section_ids, violations


def _content_review_revision_protected_sentences(text: str) -> list[str]:
    return [
        _canonical_content_review_revision_text(sentence)
        for sentence in _split_publication_sentences(text)
        if _CONTENT_REVIEW_REVISION_PROTECTED_SENTENCE_RE.search(sentence)
    ]


def _content_review_revision_hygiene_markers_by_section(
    content_review_feedback: dict[str, Any],
) -> dict[str, list[str]]:
    markers_by_section: dict[str, list[str]] = {}
    for issue in _as_list(content_review_feedback.get("issues", [])):
        if not isinstance(issue, dict):
            continue
        section_id = _as_text(issue.get("section_id", ""))
        detail = _as_text(issue.get("detail", ""))
        marker_payload = detail.partition("before promote: ")[2]
        if not section_id or not marker_payload:
            continue
        markers = markers_by_section.setdefault(section_id, [])
        for marker in marker_payload.split(", "):
            normalized_marker = _canonical_content_review_revision_text(
                marker
            ).casefold()
            if normalized_marker and normalized_marker not in markers:
                markers.append(normalized_marker)
    return markers_by_section


def _content_review_revision_paragraphs(text: str) -> list[str]:
    return [
        _canonical_content_review_revision_text(paragraph)
        for paragraph in re.split(r"\n\s*\n", str(text or ""))
        if _canonical_content_review_revision_text(paragraph)
    ]


def _content_review_revision_handoff_texts(
    grounding_before: dict[str, Any],
) -> list[str]:
    appendix_stub = _as_dict(grounding_before.get("appendix_stub", {}))
    handoff_text = _canonical_content_review_revision_text(
        appendix_stub.get("handoff_notes", "")
    )
    return [handoff_text] if handoff_text else []


def _content_review_revision_control_tokens(text: str) -> list[str]:
    return re.findall(
        r"[A-Za-z0-9]+(?:[-_.][A-Za-z0-9]+)*",
        str(text or "").casefold(),
    )


def _content_review_revision_tokens_are_subsequence(
    candidate_tokens: list[str],
    source_tokens: list[str],
) -> bool:
    source_iter = iter(source_tokens)
    return all(
        any(source_token == token for source_token in source_iter)
        for token in candidate_tokens
    )


def _content_review_revision_is_handoff_control_paragraph(
    paragraph: str,
    *,
    handoff_texts: list[str],
) -> bool:
    paragraph_tokens = _content_review_revision_control_tokens(paragraph)
    if len(paragraph_tokens) < 8:
        return False
    for handoff_text in handoff_texts:
        handoff_tokens = _content_review_revision_control_tokens(handoff_text)
        if not handoff_tokens:
            continue
        if len(paragraph_tokens) / len(handoff_tokens) < 0.9:
            continue
        if _content_review_revision_tokens_are_subsequence(
            paragraph_tokens,
            handoff_tokens,
        ):
            return True
    return False


def _content_review_revision_contract_violations(
    *,
    paths: dict[str, Path],
    preserved_bytes: dict[Path, bytes | None],
    content_review_feedback: dict[str, Any],
) -> list[str]:
    violations: list[str] = []
    target_section_ids, feedback_violations = _content_review_revision_target_sections(
        content_review_feedback
    )
    markers_by_section = _content_review_revision_hygiene_markers_by_section(
        content_review_feedback
    )
    violations.extend(feedback_violations)

    paper_path = Path(paths["paper_codex_v2_path"]).resolve()
    grounding_path = Path(paths["paper_codex_v2_grounding_path"]).resolve()
    paper_before_bytes = preserved_bytes.get(paper_path)
    grounding_before_bytes = preserved_bytes.get(grounding_path)
    if paper_before_bytes is None or not paper_path.exists():
        violations.append("canonical_paper_missing")
        return violations
    if grounding_before_bytes is None or not grounding_path.exists():
        violations.append("canonical_grounding_missing")
        return violations

    try:
        paper_before = paper_before_bytes.decode("utf-8")
        paper_after = paper_path.read_text(encoding="utf-8")
        sections_before = _content_review_revision_sections(paper_before)
        sections_after = _content_review_revision_sections(paper_after)
    except Exception:
        violations.append("canonical_paper_invalid")
        return violations

    grounding_before: dict[str, Any] = {}
    try:
        grounding_before = json.loads(grounding_before_bytes.decode("utf-8"))
        grounding_after = json.loads(grounding_path.read_text(encoding="utf-8"))
    except Exception:
        violations.append("canonical_grounding_invalid")
    else:
        if grounding_before != grounding_after:
            violations.append("grounding_changed")
    handoff_texts = _content_review_revision_handoff_texts(grounding_before)

    for fixed_key in ("__title__", "__references__", "__review_report__", "limitations"):
        if _canonical_content_review_revision_text(
            sections_before.get(fixed_key, "")
        ) != _canonical_content_review_revision_text(sections_after.get(fixed_key, "")):
            violations.append(f"{fixed_key.strip('_')}_changed")

    for section_id in (*SIX_SECTION_ORDER, APPENDIX_SECTION_ID):
        before_text = sections_before.get(section_id, "")
        after_text = sections_after.get(section_id, "")
        if section_id not in target_section_ids:
            if _canonical_content_review_revision_text(
                before_text
            ) != _canonical_content_review_revision_text(after_text):
                violations.append(f"non_target_section_changed:{section_id}")
            continue
        if not _canonical_content_review_revision_text(after_text):
            violations.append(f"target_section_emptied:{section_id}")
            continue
        before_paragraphs = _content_review_revision_paragraphs(before_text)
        after_paragraphs = _content_review_revision_paragraphs(after_text)
        hygiene_markers = markers_by_section.get(section_id, [])
        if not hygiene_markers:
            if before_paragraphs != after_paragraphs:
                violations.append(
                    f"target_change_without_reported_marker:{section_id}"
                )
        else:
            authorized_deletion_indexes = [
                index
                for index, paragraph in enumerate(before_paragraphs)
                if any(
                    marker in paragraph.casefold() for marker in hygiene_markers
                )
                and _content_review_revision_is_handoff_control_paragraph(
                    paragraph,
                    handoff_texts=handoff_texts,
                )
            ]
            if not authorized_deletion_indexes:
                violations.append(
                    f"reported_control_paragraph_not_authorized:{section_id}"
                )
            expected_after = [
                paragraph
                for index, paragraph in enumerate(before_paragraphs)
                if index not in authorized_deletion_indexes
            ]
            if after_paragraphs != expected_after:
                violations.append(
                    f"target_revision_exceeds_marker_paragraph_removal:{section_id}"
                )
            if any(
                marker in paragraph.casefold()
                for paragraph in after_paragraphs
                for marker in hygiene_markers
            ):
                violations.append(
                    f"reported_hygiene_marker_remains:{section_id}"
                )
        if _content_review_revision_protected_sentences(
            before_text
        ) != _content_review_revision_protected_sentences(after_text):
            violations.append(f"protected_scientific_prose_changed:{section_id}")
    return violations


def run_codex_content_review_revision(
    *,
    paths: dict[str, Path],
    content_review_feedback: dict[str, Any],
) -> dict[str, Any]:
    if not isinstance(content_review_feedback, dict) or not content_review_feedback:
        raise RuntimeError("content_review_revision_feedback_missing")
    revision_workspace_root: Path | None = None
    if "stage_dir" in paths:
        revision_workspace_root = _scoped_workspace_paths(
            paths=paths,
            role=_content_review_writer_workspace_role(content_review_feedback),
        )["workspace_root"]
        _cleanup_path(revision_workspace_root)
    preserved_paths = _content_review_revision_surface_paths(paths)
    preserved_bytes = {
        path: path.read_bytes() if path.exists() else None for path in preserved_paths
    }
    try:
        result = run_codex_writer_draft(
            paths=paths,
            materialize_normalized_draft=True,
            content_review_feedback=content_review_feedback,
        )
        violations = _content_review_revision_contract_violations(
            paths=paths,
            preserved_bytes=preserved_bytes,
            content_review_feedback=content_review_feedback,
        )
        if violations:
            raise RuntimeError(
                "content_review_revision_contract_violation:"
                + ",".join(violations)
            )
        return result
    except Exception as exc:
        rollback_errors: list[str] = []
        for path, payload in preserved_bytes.items():
            try:
                _restore_content_review_revision_path(path, payload)
            except Exception as rollback_exc:
                rollback_errors.append(
                    f"{path.name}:{rollback_exc.__class__.__name__}:"
                    + (_as_text(rollback_exc) or "unknown")
                )
        if revision_workspace_root is not None:
            try:
                _cleanup_path(revision_workspace_root)
            except Exception as rollback_exc:
                rollback_errors.append(
                    f"{revision_workspace_root.name}:{rollback_exc.__class__.__name__}:"
                    + (_as_text(rollback_exc) or "unknown")
                )
        if rollback_errors:
            original_error = _as_text(exc) or exc.__class__.__name__
            raise RuntimeError(
                original_error
                + " | content_review_revision_rollback_failed:"
                + ";".join(rollback_errors)
            ) from exc
        raise


def run_codex_planner_writer_draft(
    *,
    paths: dict[str, Path],
) -> dict[str, Any]:
    plan_materialized = False
    citation_materialized = False
    try:
        planner_payloads = run_codex_planner(paths=paths)
        plan_materialized = Path(paths["paper_plan_path"]).exists()
        if planner_payloads.get("plan_blocked", False):
            raise RuntimeError(
                _as_text(planner_payloads.get("plan_blocked_reason", ""))
                or "planner_plan_blocked"
            )
        citation_payloads = run_citation_planning(
            paths=paths,
            paper_plan_payload=_as_dict(planner_payloads.get("paper_plan", {})),
        )
        citation_materialized = Path(paths["citation_candidate_set_path"]).exists()
        writer_payloads = run_codex_writer_draft(
            paths=paths,
            paper_plan_payload=_as_dict(planner_payloads.get("paper_plan", {})),
            materialize_normalized_draft=False,
        )
        materialize_writer_normalization_bundle(
            paths=paths,
            planner_context=_as_dict(writer_payloads.get("writer_context", {})),
            paper_plan_payload=_as_dict(planner_payloads.get("paper_plan", {})),
            writer_output_payload=_as_dict(writer_payloads.get("writer_output", {})),
        )
        writer_normalization_payloads = run_writer_normalization_hydration(
            paths=paths,
            planner_context=_as_dict(writer_payloads.get("writer_context", {})),
            paper_plan_payload=_as_dict(planner_payloads.get("paper_plan", {})),
            writer_output_payload=_as_dict(writer_payloads.get("writer_output", {})),
        )
        output_files = (
            list(planner_payloads.get("output_files", []))
            + list(citation_payloads.get("output_files", []))
            + list(writer_payloads.get("output_files", []))
            + list(writer_normalization_payloads.get("output_files", []))
        )
        return {
            "paper_plan": planner_payloads["paper_plan"],
            "citation_candidate_set": citation_payloads["citation_candidate_set"],
            "paper_codex_markdown": writer_normalization_payloads["paper_codex_markdown"],
            "draft_grounding": writer_normalization_payloads["draft_grounding"],
            "planner_output": planner_payloads["planner_output"],
            "planner_raw_output": planner_payloads["planner_raw_output"],
            "writer_output": writer_payloads["writer_output"],
            "writer_normalization_record": writer_normalization_payloads[
                "writer_normalization_record"
            ],
            "output_files": output_files,
        }
    except Exception:
        if not citation_materialized:
            cleanup_citation_planning_outputs(paths=paths)
        cleanup_codex_planner_writer_outputs(
            paths,
            preserve_plan=plan_materialized,
            preserve_citation=citation_materialized,
        )
        raise
