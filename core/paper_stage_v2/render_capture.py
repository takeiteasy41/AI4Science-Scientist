from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.atomic_persistence import atomic_write_json
from core.multimodal_page_structure import (
    estimate_main_and_appendix_page_counts,
    page_section_markers_from_text,
    truncate_text_preserving_lines,
)
from core.pypdf_compat import import_pdf_reader

from .contracts import (
    PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION,
    PAPER_STAGE_V2_COMPILE_RECORD_SCHEMA_VERSION,
    PAPER_STAGE_V2_IMPL,
    PAPER_STAGE_V2_LIGHT_CONTENT_REVIEW_ISSUE_PACKET_SCHEMA_VERSION,
    PAPER_STAGE_V2_LIGHT_CONTENT_REVIEW_VERDICT_SCHEMA_VERSION,
    PAPER_STAGE_V2_PAGE_BUDGET_RECORD_SCHEMA_VERSION,
    PAPER_STAGE_V2_PAGE_INDEX_SCHEMA_VERSION,
    PAPER_STAGE_V2_RENDER_MANIFEST_SCHEMA_VERSION,
)

try:
    import pymupdf
except ModuleNotFoundError:
    pymupdf = None

try:
    PdfReader = import_pdf_reader()
except ModuleNotFoundError:
    PdfReader = None


PAGE_IMAGE_FILENAME_TEMPLATE = "page_{page_number:03d}.png"
PAGE_IMAGE_FILENAME_RE = re.compile(r"^page_\d{3}\.png$")
_PDF_PAGE_RE = re.compile(rb"/Type\s*/Page\b")
_REFERENCES_TEXT_RE = re.compile(r"(?:^|\n)\s*(?:References|Bibliography)\b")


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
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except Exception:
        return ""


def _cleanup_output(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        return
    except OSError:
        return


def _utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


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
        raise RuntimeError(f"render_capture_missing_or_invalid_input:{label}")
    if _as_text(payload.get("schema_version", "")) != expected_schema_version:
        raise RuntimeError(
            "render_capture_schema_mismatch:"
            + f"{label}:{_as_text(payload.get('schema_version', '')) or 'missing'}"
        )
    return payload


def _required_bundle(path: Path) -> dict[str, Any]:
    payload = _read_json(path)
    if not payload:
        raise RuntimeError(f"render_capture_missing_or_invalid_bundle:{path.name}")
    if _as_text(payload.get("schema_version", "")) != PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION:
        raise RuntimeError(
            "render_capture_bundle_schema_mismatch:"
            + (_as_text(payload.get("schema_version", "")) or "missing")
        )
    return payload


def _bundle_payload(path: Path) -> dict[str, Any]:
    payload = _required_bundle(path)
    if _as_text(payload.get("subflow_id", "")) != "render_capture":
        raise RuntimeError("render_capture_missing_or_invalid_bundle:" + path.name)
    return payload


def _first_nonempty_line(text: str) -> str:
    for raw_line in str(text or "").splitlines():
        cleaned = re.sub(r"\s+", " ", raw_line).strip()
        if cleaned:
            return cleaned
    return ""


def _truncate_text(text: str, limit: int = 160) -> str:
    compact = re.sub(r"\s+", " ", str(text or "").strip())
    if len(compact) <= limit:
        return compact
    return compact[: limit - 3].rstrip() + "..."


def _page_section_markers(page_text: str) -> list[str]:
    return page_section_markers_from_text(page_text)


def _fallback_pdf_page_count(pdf_path: Path) -> int:
    try:
        payload = pdf_path.read_bytes()
    except Exception:
        return 0
    return len(_PDF_PAGE_RE.findall(payload))


def _read_pdf_page_count(pdf_path: Path) -> int:
    if PdfReader is not None:
        try:
            reader = PdfReader(str(pdf_path))
            return len(reader.pages)
        except Exception:
            pass
    if pymupdf is not None:
        try:
            document = pymupdf.open(str(pdf_path))
            try:
                return sum(1 for _ in document)
            finally:
                document.close()
        except Exception:
            pass
    return _fallback_pdf_page_count(pdf_path)


def _extract_pdf_page_texts(pdf_path: Path) -> list[str]:
    if pymupdf is not None:
        try:
            document = pymupdf.open(str(pdf_path))
            try:
                return [str(page.get_text("text") or "") for page in document]
            finally:
                document.close()
        except Exception:
            pass
    if PdfReader is not None:
        try:
            reader = PdfReader(str(pdf_path))
            return [str(page.extract_text() or "") for page in reader.pages]
        except Exception:
            return []
    return []


def _render_page_images(*, pdf_path: Path, page_images_dir: Path) -> tuple[list[str], list[str]]:
    page_images_dir.mkdir(parents=True, exist_ok=True)
    image_paths: list[str] = []
    image_errors: list[str] = []
    if pymupdf is None:
        return image_paths, ["pymupdf_unavailable"]
    try:
        document = pymupdf.open(str(pdf_path))
        try:
            for page_index, page in enumerate(document, start=1):
                image_path = page_images_dir / PAGE_IMAGE_FILENAME_TEMPLATE.format(
                    page_number=page_index
                )
                pixmap = page.get_pixmap(
                    matrix=pymupdf.Matrix(1.6, 1.6),
                    alpha=False,
                )
                pixmap.save(str(image_path))
                image_paths.append(str(image_path))
        finally:
            document.close()
    except Exception as exc:
        image_errors.append(str(exc))
    return image_paths, image_errors


def _dedupe_preserve_order(values: list[str]) -> list[str]:
    result: list[str] = []
    for value in values:
        text = _as_text(value)
        if text and text not in result:
            result.append(text)
    return result


def cleanup_render_capture_outputs(*, paths: dict[str, Path]) -> None:
    for output_path in (
        Path(paths["render_manifest_path"]),
        Path(paths["page_index_path"]),
    ):
        _cleanup_output(output_path)
        if output_path.exists():
            raise RuntimeError(
                "render_capture_cleanup_failed_stale_output:" + output_path.name
            )

    page_images_dir = Path(paths["render_page_images_dir"])
    if not page_images_dir.exists():
        return
    for stale_image_path in page_images_dir.iterdir():
        if not stale_image_path.is_file():
            continue
        if not PAGE_IMAGE_FILENAME_RE.fullmatch(stale_image_path.name):
            continue
        _cleanup_output(stale_image_path)
        if stale_image_path.exists():
            raise RuntimeError(
                "render_capture_cleanup_failed_stale_output:" + stale_image_path.name
            )


def build_render_capture_bundle(*, paths: dict[str, Path]) -> dict[str, Any]:
    required_inputs = [
        ("page_budget_bundle", Path(paths["page_budget_bundle_path"])),
        ("page_budget_record", Path(paths["page_budget_record_path"])),
        ("light_content_review_verdict", Path(paths["light_content_review_verdict_path"])),
        (
            "light_content_review_issue_packet",
            Path(paths["light_content_review_issue_packet_path"]),
        ),
        ("compiled_pdf", Path(paths["pdf_path"])),
    ]
    missing_inputs = [label for label, path in required_inputs if not path.exists()]
    if missing_inputs:
        raise RuntimeError(
            "render_capture_missing_required_inputs:" + ",".join(missing_inputs)
        )

    page_budget_bundle_path = Path(paths["page_budget_bundle_path"]).resolve()
    page_budget_record_path = Path(paths["page_budget_record_path"]).resolve()
    light_content_review_verdict_path = Path(
        paths["light_content_review_verdict_path"]
    ).resolve()
    light_content_review_issue_packet_path = Path(
        paths["light_content_review_issue_packet_path"]
    ).resolve()
    pdf_path = Path(paths["pdf_path"]).resolve()
    _required_bundle(page_budget_bundle_path)
    _required_json(
        path=page_budget_record_path,
        label="page_budget_record",
        expected_schema_version=PAPER_STAGE_V2_PAGE_BUDGET_RECORD_SCHEMA_VERSION,
    )
    _required_json(
        path=light_content_review_verdict_path,
        label="light_content_review_verdict",
        expected_schema_version=PAPER_STAGE_V2_LIGHT_CONTENT_REVIEW_VERDICT_SCHEMA_VERSION,
    )
    _required_json(
        path=light_content_review_issue_packet_path,
        label="light_content_review_issue_packet",
        expected_schema_version=PAPER_STAGE_V2_LIGHT_CONTENT_REVIEW_ISSUE_PACKET_SCHEMA_VERSION,
    )

    return {
        "schema_version": PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "subflow_id": "render_capture",
        "display_name": "render capture",
        "bundle_path": str(Path(paths["render_capture_bundle_path"]).resolve()),
        "status_file": str(Path(paths["subflows_path"]).resolve()),
        "implemented": True,
        "input_dependencies": [
            "page_budget_bundle.json",
            "paper_stage_v2/page_budget_record.json",
            "light_content_review_verdict.json",
            "light_content_review_issue_packet.json",
            "paper.pdf",
        ],
        "expected_outputs": [
            "render_manifest.json",
            "page_index.json",
            "render/page_images/",
        ],
        "page_budget_bundle_path": str(page_budget_bundle_path),
        "page_budget_bundle_sha256": _sha256_file(page_budget_bundle_path),
        "page_budget_record_path": str(page_budget_record_path),
        "page_budget_record_sha256": _sha256_file(page_budget_record_path),
        "light_content_review_verdict_path": str(light_content_review_verdict_path),
        "light_content_review_verdict_sha256": _sha256_file(
            light_content_review_verdict_path
        ),
        "light_content_review_issue_packet_path": str(
            light_content_review_issue_packet_path
        ),
        "light_content_review_issue_packet_sha256": _sha256_file(
            light_content_review_issue_packet_path
        ),
        "pdf_path": str(pdf_path),
        "pdf_sha256": _sha256_file(pdf_path),
        "render_manifest_output_path": str(Path(paths["render_manifest_path"]).resolve()),
        "page_index_output_path": str(Path(paths["page_index_path"]).resolve()),
        "page_images_dir": str(Path(paths["render_page_images_dir"]).resolve()),
        "visible_input_paths": [
            str(page_budget_bundle_path),
            str(page_budget_record_path),
            str(light_content_review_verdict_path),
            str(light_content_review_issue_packet_path),
            str(pdf_path),
        ],
        "visible_output_paths": [
            str(Path(paths["render_manifest_path"]).resolve()),
            str(Path(paths["page_index_path"]).resolve()),
            str(Path(paths["render_page_images_dir"]).resolve()),
        ],
        "notes": [
            "Render capture consumes page-budget outputs, the light-content-review pass verdict, and the canonical paper.pdf.",
            "Page-level capture is downstream from page-budget adjustment and does not re-read upstream paper markdown artifacts.",
        ],
    }


def materialize_render_capture_bundle(*, paths: dict[str, Path]) -> dict[str, Any]:
    bundle_payload = build_render_capture_bundle(paths=paths)
    atomic_write_json(
        Path(paths["render_capture_bundle_path"]),
        bundle_payload,
        ensure_ascii=False,
        indent=2,
    )
    return bundle_payload


def _load_inputs(
    bundle: dict[str, Any],
    *,
    paths: dict[str, Path],
) -> dict[str, Any]:
    bundle_path = Path(_as_text(bundle.get("bundle_path", "")))
    page_budget_bundle_path = Path(_as_text(bundle.get("page_budget_bundle_path", "")))
    page_budget_record_path = Path(_as_text(bundle.get("page_budget_record_path", "")))
    light_content_review_verdict_path = Path(
        _as_text(bundle.get("light_content_review_verdict_path", ""))
    )
    light_content_review_issue_packet_path = Path(
        _as_text(bundle.get("light_content_review_issue_packet_path", ""))
    )
    pdf_path = Path(_as_text(bundle.get("pdf_path", "")))
    render_manifest_output_path = Path(
        _as_text(bundle.get("render_manifest_output_path", ""))
    )
    page_index_output_path = Path(_as_text(bundle.get("page_index_output_path", "")))
    page_images_dir = Path(_as_text(bundle.get("page_images_dir", "")))

    _require_canonical_path(
        actual_path=bundle_path,
        expected_path=Path(paths["render_capture_bundle_path"]),
        error_code="render_capture_bundle_path_mismatch",
    )
    _require_canonical_path(
        actual_path=page_budget_bundle_path,
        expected_path=Path(paths["page_budget_bundle_path"]),
        error_code="render_capture_bundle_page_budget_bundle_path_mismatch",
    )
    _require_canonical_path(
        actual_path=page_budget_record_path,
        expected_path=Path(paths["page_budget_record_path"]),
        error_code="render_capture_bundle_page_budget_record_path_mismatch",
    )
    _require_canonical_path(
        actual_path=light_content_review_verdict_path,
        expected_path=Path(paths["light_content_review_verdict_path"]),
        error_code="render_capture_bundle_light_content_review_verdict_path_mismatch",
    )
    _require_canonical_path(
        actual_path=light_content_review_issue_packet_path,
        expected_path=Path(paths["light_content_review_issue_packet_path"]),
        error_code="render_capture_bundle_light_content_review_issue_packet_path_mismatch",
    )
    _require_canonical_path(
        actual_path=pdf_path,
        expected_path=Path(paths["pdf_path"]),
        error_code="render_capture_bundle_pdf_path_mismatch",
    )
    _require_canonical_path(
        actual_path=render_manifest_output_path,
        expected_path=Path(paths["render_manifest_path"]),
        error_code="render_capture_bundle_render_manifest_output_path_mismatch",
    )
    _require_canonical_path(
        actual_path=page_index_output_path,
        expected_path=Path(paths["page_index_path"]),
        error_code="render_capture_bundle_page_index_output_path_mismatch",
    )
    _require_canonical_path(
        actual_path=page_images_dir,
        expected_path=Path(paths["render_page_images_dir"]),
        error_code="render_capture_bundle_page_images_dir_mismatch",
    )

    current_page_budget_bundle_sha256 = _sha256_file(page_budget_bundle_path)
    current_page_budget_record_sha256 = _sha256_file(page_budget_record_path)
    current_light_content_review_verdict_sha256 = _sha256_file(
        light_content_review_verdict_path
    )
    current_light_content_review_issue_packet_sha256 = _sha256_file(
        light_content_review_issue_packet_path
    )
    current_pdf_sha256 = _sha256_file(pdf_path)
    if not current_page_budget_bundle_sha256:
        raise RuntimeError("render_capture_missing_or_invalid_input:page_budget_bundle")
    if not current_page_budget_record_sha256:
        raise RuntimeError("render_capture_missing_or_invalid_input:page_budget_record")
    if not current_light_content_review_verdict_sha256:
        raise RuntimeError(
            "render_capture_missing_or_invalid_input:light_content_review_verdict"
        )
    if not current_light_content_review_issue_packet_sha256:
        raise RuntimeError(
            "render_capture_missing_or_invalid_input:light_content_review_issue_packet"
        )
    if not current_pdf_sha256:
        raise RuntimeError("render_capture_missing_or_invalid_input:compiled_pdf")
    if current_page_budget_bundle_sha256 != _as_text(bundle.get("page_budget_bundle_sha256", "")):
        raise RuntimeError("render_capture_bundle_page_budget_bundle_sha_mismatch")
    if current_page_budget_record_sha256 != _as_text(bundle.get("page_budget_record_sha256", "")):
        raise RuntimeError("render_capture_bundle_page_budget_record_sha_mismatch")
    if current_light_content_review_verdict_sha256 != _as_text(
        bundle.get("light_content_review_verdict_sha256", "")
    ):
        raise RuntimeError(
            "render_capture_bundle_light_content_review_verdict_sha_mismatch"
        )
    if current_light_content_review_issue_packet_sha256 != _as_text(
        bundle.get("light_content_review_issue_packet_sha256", "")
    ):
        raise RuntimeError(
            "render_capture_bundle_light_content_review_issue_packet_sha_mismatch"
        )
    if current_pdf_sha256 != _as_text(bundle.get("pdf_sha256", "")):
        raise RuntimeError("render_capture_bundle_pdf_sha_mismatch")

    page_budget_bundle = _required_bundle(page_budget_bundle_path)
    page_budget_record = _required_json(
        path=page_budget_record_path,
        label="page_budget_record",
        expected_schema_version=PAPER_STAGE_V2_PAGE_BUDGET_RECORD_SCHEMA_VERSION,
    )
    light_content_review_verdict = _required_json(
        path=light_content_review_verdict_path,
        label="light_content_review_verdict",
        expected_schema_version=PAPER_STAGE_V2_LIGHT_CONTENT_REVIEW_VERDICT_SCHEMA_VERSION,
    )
    light_content_review_issue_packet = _required_json(
        path=light_content_review_issue_packet_path,
        label="light_content_review_issue_packet",
        expected_schema_version=PAPER_STAGE_V2_LIGHT_CONTENT_REVIEW_ISSUE_PACKET_SCHEMA_VERSION,
    )

    _require_canonical_path(
        actual_path=Path(_as_text(page_budget_bundle.get("bundle_path", ""))),
        expected_path=page_budget_bundle_path,
        error_code="render_capture_page_budget_bundle_declared_path_mismatch",
    )
    _require_canonical_path(
        actual_path=Path(_as_text(page_budget_bundle.get("pdf_output_path", ""))),
        expected_path=pdf_path,
        error_code="render_capture_page_budget_bundle_pdf_output_path_mismatch",
    )
    _require_canonical_path(
        actual_path=Path(
            _as_text(page_budget_bundle.get("page_budget_record_output_path", ""))
        ),
        expected_path=page_budget_record_path,
        error_code="render_capture_page_budget_bundle_page_budget_record_output_path_mismatch",
    )
    _require_canonical_path(
        actual_path=Path(_as_text(page_budget_record.get("page_budget_bundle_path", ""))),
        expected_path=page_budget_bundle_path,
        error_code="render_capture_page_budget_record_page_budget_bundle_path_mismatch",
    )
    _require_canonical_path(
        actual_path=Path(_as_text(page_budget_record.get("pdf_output_path", ""))),
        expected_path=pdf_path,
        error_code="render_capture_page_budget_record_pdf_output_path_mismatch",
    )
    if _as_text(page_budget_record.get("page_budget_bundle_sha256", "")) != (
        current_page_budget_bundle_sha256
    ):
        raise RuntimeError("render_capture_page_budget_record_page_budget_bundle_sha_mismatch")
    if _as_text(page_budget_record.get("pdf_output_sha256", "")) != current_pdf_sha256:
        raise RuntimeError("render_capture_page_budget_record_pdf_output_sha_mismatch")
    if _as_text(page_budget_record.get("page_budget_status", "")) != "completed":
        raise RuntimeError("render_capture_page_budget_record_not_completed")
    _require_canonical_path(
        actual_path=Path(
            _as_text(light_content_review_verdict.get("page_budget_record_path", ""))
        ),
        expected_path=page_budget_record_path,
        error_code="render_capture_light_content_review_verdict_page_budget_record_path_mismatch",
    )
    _require_canonical_path(
        actual_path=Path(
            _as_text(light_content_review_issue_packet.get("page_budget_record_path", ""))
        ),
        expected_path=page_budget_record_path,
        error_code="render_capture_light_content_review_issue_packet_page_budget_record_path_mismatch",
    )
    _require_canonical_path(
        actual_path=Path(_as_text(light_content_review_verdict.get("pdf_path", ""))),
        expected_path=pdf_path,
        error_code="render_capture_light_content_review_verdict_pdf_path_mismatch",
    )
    _require_canonical_path(
        actual_path=Path(
            _as_text(light_content_review_issue_packet.get("pdf_path", ""))
        ),
        expected_path=pdf_path,
        error_code="render_capture_light_content_review_issue_packet_pdf_path_mismatch",
    )
    if _as_text(light_content_review_verdict.get("pdf_sha256", "")) != current_pdf_sha256:
        raise RuntimeError("render_capture_light_content_review_verdict_pdf_sha_mismatch")
    if _as_text(light_content_review_issue_packet.get("pdf_sha256", "")) != current_pdf_sha256:
        raise RuntimeError("render_capture_light_content_review_issue_packet_pdf_sha_mismatch")
    verdict_review_verdict = _as_text(
        light_content_review_verdict.get("review_verdict", "")
    ).lower()
    issue_packet_review_verdict = _as_text(
        light_content_review_issue_packet.get("review_verdict", "")
    ).lower()
    if verdict_review_verdict != issue_packet_review_verdict:
        raise RuntimeError("render_capture_light_content_review_verdict_mismatch")
    if verdict_review_verdict != "pass":
        raise RuntimeError("render_capture_light_content_review_not_passed")
    verdict_light_content_review_status = _as_text(
        light_content_review_verdict.get("light_content_review_status", "")
    ).lower()
    issue_packet_light_content_review_status = _as_text(
        light_content_review_issue_packet.get("light_content_review_status", "")
    ).lower()
    if verdict_light_content_review_status != issue_packet_light_content_review_status:
        raise RuntimeError("render_capture_light_content_review_status_mismatch")
    if verdict_light_content_review_status != "completed":
        raise RuntimeError("render_capture_light_content_review_status_not_completed")
    verdict_blocked_reason = _as_text(
        light_content_review_verdict.get("blocked_reason", "")
    )
    issue_packet_blocked_reason = _as_text(
        light_content_review_issue_packet.get("blocked_reason", "")
    )
    if verdict_blocked_reason != issue_packet_blocked_reason:
        raise RuntimeError("render_capture_light_content_review_blocked_reason_mismatch")
    if verdict_blocked_reason:
        raise RuntimeError(
            "render_capture_light_content_review_blocked_reason_present_on_pass"
        )
    if int(light_content_review_verdict.get("blocking_issue_count", 0) or 0) != 0:
        raise RuntimeError("render_capture_light_content_review_has_blocking_issues")
    if int(light_content_review_issue_packet.get("blocking_issue_count", 0) or 0) != 0:
        raise RuntimeError("render_capture_light_content_review_has_blocking_issues")
    _require_canonical_path(
        actual_path=Path(
            _as_text(light_content_review_verdict.get("issue_packet_path", ""))
        ),
        expected_path=light_content_review_issue_packet_path,
        error_code="render_capture_light_content_review_issue_packet_path_mismatch",
    )

    return {
        "bundle_path": bundle_path,
        "page_budget_bundle_path": page_budget_bundle_path,
        "page_budget_bundle_sha256": current_page_budget_bundle_sha256,
        "page_budget_bundle": page_budget_bundle,
        "page_budget_record_path": page_budget_record_path,
        "page_budget_record_sha256": current_page_budget_record_sha256,
        "page_budget_record": page_budget_record,
        "light_content_review_verdict_path": light_content_review_verdict_path,
        "light_content_review_verdict_sha256": current_light_content_review_verdict_sha256,
        "light_content_review_verdict": light_content_review_verdict,
        "light_content_review_issue_packet_path": light_content_review_issue_packet_path,
        "light_content_review_issue_packet_sha256": current_light_content_review_issue_packet_sha256,
        "light_content_review_issue_packet": light_content_review_issue_packet,
        "pdf_path": pdf_path,
        "pdf_sha256": current_pdf_sha256,
        "render_manifest_output_path": render_manifest_output_path,
        "page_index_output_path": page_index_output_path,
        "page_images_dir": page_images_dir,
    }


def _page_classification(page_number: int, anchor_detection: dict[str, Any]) -> str:
    appendix_start_page = int(anchor_detection.get("appendix_start_page_estimate", 0) or 0)
    backmatter_start_page = int(
        anchor_detection.get("backmatter_start_page_estimate", 0) or 0
    )
    main_page_count = int(anchor_detection.get("main_page_count_estimate", 0) or 0)
    if main_page_count > 0 and page_number <= main_page_count:
        return "main"
    if appendix_start_page > 1:
        if backmatter_start_page > 1 and page_number >= backmatter_start_page:
            return "appendix" if page_number >= appendix_start_page else "unknown"
        return "appendix" if page_number >= appendix_start_page else "main"
    if backmatter_start_page > 1 and page_number > main_page_count:
        return "unknown"
    if page_number <= max(main_page_count, 1):
        return "main"
    return "unknown"


def run_render_capture(*, paths: dict[str, Path]) -> dict[str, Any]:
    cleanup_render_capture_outputs(paths=paths)
    bundle = _bundle_payload(Path(paths["render_capture_bundle_path"]))
    loaded = _load_inputs(bundle, paths=paths)

    page_texts = _extract_pdf_page_texts(loaded["pdf_path"])
    image_paths, image_errors = _render_page_images(
        pdf_path=loaded["pdf_path"],
        page_images_dir=loaded["page_images_dir"],
    )
    page_count = max(
        _read_pdf_page_count(loaded["pdf_path"]),
        len(page_texts),
        len(image_paths),
    )
    if page_count <= 0:
        raise RuntimeError("render_capture_missing_or_invalid_pdf_page_count")

    page_probe_rows: list[dict[str, Any]] = []
    for page_number in range(1, page_count + 1):
        page_text = page_texts[page_number - 1] if page_number - 1 < len(page_texts) else ""
        page_probe_rows.append(
            {
                "page_number": page_number,
                "summary_line": _truncate_text(
                    _first_nonempty_line(page_text) or f"Page {page_number}",
                    limit=180,
                ),
                "text_excerpt": truncate_text_preserving_lines(page_text, limit=500),
                "heading_probe_text": page_text,
                "section_markers": _page_section_markers(page_text),
            }
        )

    anchor_detection = estimate_main_and_appendix_page_counts(
        page_probe_rows,
        page_count=page_count,
    )

    page_rows: list[dict[str, Any]] = []
    missing_image_pages: list[int] = []
    for page_number in range(1, page_count + 1):
        page_text = page_texts[page_number - 1] if page_number - 1 < len(page_texts) else ""
        first_line = _first_nonempty_line(page_text)
        image_path = image_paths[page_number - 1] if page_number - 1 < len(image_paths) else ""
        image_sha256 = _sha256_file(Path(image_path)) if image_path else ""
        if not image_path:
            missing_image_pages.append(page_number)
        section_markers = _page_section_markers(page_text)
        page_rows.append(
            {
                "page_number": page_number,
                "image_path": image_path,
                "image_sha256": image_sha256,
                "classification": _page_classification(page_number, anchor_detection),
                "anchors": {
                    "first_nonempty_line": _truncate_text(first_line, limit=160)
                    if first_line
                    else "",
                    "section_markers": section_markers,
                    "references_heading_at_top": bool(
                        first_line and re.match(r"^\s*(?:References|Bibliography)\b", first_line)
                    ),
                    "appendix_heading_at_top": bool(
                        first_line and re.match(r"^\s*Appendix\b", first_line, flags=re.IGNORECASE)
                    ),
                    "references_boundary_candidate": bool(
                        page_number
                        == int(anchor_detection.get("references_start_page_estimate", 0) or 0)
                    ),
                    "appendix_boundary_candidate": bool(
                        page_number
                        == int(anchor_detection.get("appendix_start_page_estimate", 0) or 0)
                    ),
                },
            }
        )

    warnings: list[str] = []
    warnings.extend(
        f"page_image_generation_error:{message}"
        for message in image_errors
        if _as_text(message)
    )
    if missing_image_pages:
        warnings.append(
            "missing_page_images:" + ",".join(str(page_number) for page_number in missing_image_pages)
        )
    capture_quality = "complete" if len(image_paths) == page_count else "degraded"
    warnings = _dedupe_preserve_order(warnings)

    page_index_payload = {
        "schema_version": PAPER_STAGE_V2_PAGE_INDEX_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "pdf_path": str(loaded["pdf_path"]),
        "page_count": page_count,
        "page_image_count": len(image_paths),
        "capture_quality": capture_quality,
        "main_page_count_estimate": int(
            anchor_detection.get("main_page_count_estimate", 0) or 0
        ),
        "appendix_page_count_estimate": int(
            anchor_detection.get("appendix_page_count_estimate", 0) or 0
        ),
        "limitations_start_page_estimate": int(
            anchor_detection.get("limitations_start_page_estimate", 0) or 0
        ),
        "references_start_page_estimate": int(
            anchor_detection.get("references_start_page_estimate", 0) or 0
        ),
        "appendix_start_page_estimate": int(
            anchor_detection.get("appendix_start_page_estimate", 0) or 0
        ),
        "pages": page_rows,
        "warnings": warnings,
    }
    atomic_write_json(
        loaded["page_index_output_path"],
        page_index_payload,
        ensure_ascii=False,
        indent=2,
    )
    page_index_sha256 = _sha256_file(loaded["page_index_output_path"])

    render_manifest_payload = {
        "schema_version": PAPER_STAGE_V2_RENDER_MANIFEST_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "render_capture_bundle_path": str(loaded["bundle_path"]),
        "render_capture_bundle_sha256": _sha256_file(loaded["bundle_path"]),
        "page_budget_bundle_path": str(loaded["page_budget_bundle_path"]),
        "page_budget_bundle_sha256": loaded["page_budget_bundle_sha256"],
        "page_budget_record_path": str(loaded["page_budget_record_path"]),
        "page_budget_record_sha256": loaded["page_budget_record_sha256"],
        "pdf_path": str(loaded["pdf_path"]),
        "pdf_sha256": loaded["pdf_sha256"],
        "page_count": page_count,
        "page_image_count": len(image_paths),
        "page_index_path": str(loaded["page_index_output_path"]),
        "page_index_sha256": page_index_sha256,
        "page_images_dir": str(loaded["page_images_dir"]),
        "capture_quality": capture_quality,
        "main_page_count_estimate": int(
            anchor_detection.get("main_page_count_estimate", 0) or 0
        ),
        "appendix_page_count_estimate": int(
            anchor_detection.get("appendix_page_count_estimate", 0) or 0
        ),
        "limitations_start_page_estimate": int(
            anchor_detection.get("limitations_start_page_estimate", 0) or 0
        ),
        "anchor_detection": anchor_detection,
        "warnings": warnings,
        "completed_at": _utc_now_iso(),
    }
    atomic_write_json(
        loaded["render_manifest_output_path"],
        render_manifest_payload,
        ensure_ascii=False,
        indent=2,
    )

    output_files = [
        str(loaded["render_manifest_output_path"]),
        str(loaded["page_index_output_path"]),
        *image_paths,
    ]
    completion_contract_satisfied = (
        loaded["render_manifest_output_path"].exists()
        and loaded["page_index_output_path"].exists()
        and page_count > 0
        and len(page_rows) == page_count
    )
    return {
        "bundle_payload": bundle,
        "render_status": "completed",
        "capture_quality": capture_quality,
        "warnings": warnings,
        "page_count": page_count,
        "page_image_count": len(image_paths),
        "render_manifest_path": str(loaded["render_manifest_output_path"]),
        "page_index_path": str(loaded["page_index_output_path"]),
        "page_images_dir": str(loaded["page_images_dir"]),
        "output_files": output_files,
        "completion_contract_satisfied": completion_contract_satisfied,
    }
