from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path
from typing import Any

try:
    from PIL import Image

    _HAS_PIL = True
except ModuleNotFoundError:
    Image = None
    _HAS_PIL = False

from core.scientific_plotting.planner import build_default_figure_specs
from core.scientific_plotting.renderer import render_figure
from core.scientific_plotting.schema import (
    BlockedFigure,
    FigureManifest,
    FigureReview,
    FigureSpec,
)
from core.scientific_plotting.style_registry import (
    is_table_plot_kind,
    resolve_visual_identity,
)
from core.scientific_plotting.validators import (
    validate_figure_spec,
    validate_rendered_figure,
)


CODEX_METHOD_FIGURE_MIN_WIDTH = 900
CODEX_METHOD_FIGURE_MIN_HEIGHT = 480
CODEX_METHOD_FIGURE_MIN_ASPECT_RATIO = 1.45
CODEX_METHOD_FIGURE_MAX_ASPECT_RATIO = 2.75
CODEX_PRIOR_LIMITATIONS_FIGURE_MIN_WIDTH = 900
CODEX_PRIOR_LIMITATIONS_FIGURE_MIN_HEIGHT = 900
CODEX_PRIOR_LIMITATIONS_FIGURE_MIN_ASPECT_RATIO = 0.9
CODEX_PRIOR_LIMITATIONS_FIGURE_MAX_ASPECT_RATIO = 1.1
CODEX_METHOD_FIGURE_LAYOUT_PROFILE = "aaai_2027_landscape_architecture"
CODEX_PRIOR_LIMITATIONS_FIGURE_LAYOUT_PROFILE = (
    "aaai_2027_single_column_square_motivation"
)
CODEX_METHOD_FIGURE_MIN_FILE_BYTES = 8_000
CODEX_METHOD_FIGURE_PNG_ONLY_BACKENDS = {
    "direct_image_generation",
    "direct_image_edit_retry",
}
CODEX_PRIOR_LIMITATIONS_BACKGROUND_NEAR_WHITE_MIN_CHANNEL = 252
CODEX_PRIOR_LIMITATIONS_BACKGROUND_MEAN_MIN_CHANNEL = 253.0
CODEX_PRIOR_LIMITATIONS_BACKGROUND_NEAR_WHITE_FRACTION_MIN = 0.95
CODEX_PRIOR_LIMITATIONS_BACKGROUND_OUTER_RING_MAX_WIDTH = 12
CODEX_PRIOR_LIMITATIONS_BACKGROUND_CORNER_PATCH_MAX_SIZE = 32


def _is_codex_method_png_only_backend(asset_generation_backend: str) -> bool:
    return (
        str(asset_generation_backend or "").strip()
        in CODEX_METHOD_FIGURE_PNG_ONLY_BACKENDS
    )


def _png_dimensions_from_header(path: Path) -> tuple[int, int] | None:
    try:
        header = Path(path).read_bytes()[:24]
    except OSError:
        return None
    if len(header) < 24 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
        return None
    return (
        int.from_bytes(header[16:20], byteorder="big"),
        int.from_bytes(header[20:24], byteorder="big"),
    )


def _codex_managed_image_figure_is_prior_limitations(
    spec: dict[str, Any] | None,
) -> bool:
    spec_payload = spec if isinstance(spec, dict) else {}
    figure_id = str(spec_payload.get("figure_id", "") or "").strip()
    prompt_kind = str(spec_payload.get("prompt_kind", "") or "").strip()
    return figure_id == "prior_method_limitations" or prompt_kind == "prior_method_limitations"


def _codex_managed_png_layout_profile(
    spec: dict[str, Any] | None,
) -> dict[str, Any]:
    if _codex_managed_image_figure_is_prior_limitations(spec):
        return {
            "layout_profile": CODEX_PRIOR_LIMITATIONS_FIGURE_LAYOUT_PROFILE,
            "min_width": CODEX_PRIOR_LIMITATIONS_FIGURE_MIN_WIDTH,
            "min_height": CODEX_PRIOR_LIMITATIONS_FIGURE_MIN_HEIGHT,
            "min_aspect_ratio": CODEX_PRIOR_LIMITATIONS_FIGURE_MIN_ASPECT_RATIO,
            "max_aspect_ratio": CODEX_PRIOR_LIMITATIONS_FIGURE_MAX_ASPECT_RATIO,
            "aspect_ratio_issue": (
                "Codex-managed prior-method limitations figure must be square "
                "for first-page single-column layout."
            ),
            "require_white_outer_background": True,
        }
    return {
        "layout_profile": CODEX_METHOD_FIGURE_LAYOUT_PROFILE,
        "min_width": CODEX_METHOD_FIGURE_MIN_WIDTH,
        "min_height": CODEX_METHOD_FIGURE_MIN_HEIGHT,
        "min_aspect_ratio": CODEX_METHOD_FIGURE_MIN_ASPECT_RATIO,
        "max_aspect_ratio": CODEX_METHOD_FIGURE_MAX_ASPECT_RATIO,
        "aspect_ratio_issue": (
            "Codex-managed image figure must be landscape-oriented for AAAI layout."
        ),
    }


def _codex_mean_rgb_from_pixels(pixels: list[tuple[int, int, int]]) -> list[float]:
    if not pixels:
        return [0.0, 0.0, 0.0]
    count = float(len(pixels))
    return [
        round(sum(pixel[index] for pixel in pixels) / count, 2)
        for index in range(3)
    ]


def _codex_prior_limitations_outer_background_metadata(image: Any) -> dict[str, Any]:
    rgb_image = image.convert("RGB")
    width, height = rgb_image.size
    shortest_side = max(1, min(width, height))
    ring_width = max(
        4,
        min(
            CODEX_PRIOR_LIMITATIONS_BACKGROUND_OUTER_RING_MAX_WIDTH,
            shortest_side // 128,
        ),
    )
    corner_patch_size = max(
        ring_width,
        min(
            CODEX_PRIOR_LIMITATIONS_BACKGROUND_CORNER_PATCH_MAX_SIZE,
            shortest_side // 32,
        ),
    )
    ring_width = min(ring_width, width, height)
    corner_patch_size = min(corner_patch_size, width, height)

    outer_ring_pixels: list[tuple[int, int, int]] = []
    outer_ring_pixels.extend(rgb_image.crop((0, 0, width, ring_width)).getdata())
    outer_ring_pixels.extend(
        rgb_image.crop((0, height - ring_width, width, height)).getdata()
    )
    outer_ring_pixels.extend(
        rgb_image.crop((0, ring_width, ring_width, height - ring_width)).getdata()
    )
    outer_ring_pixels.extend(
        rgb_image.crop(
            (width - ring_width, ring_width, width, height - ring_width)
        ).getdata()
    )

    corner_pixels: list[tuple[int, int, int]] = []
    corner_boxes = (
        (0, 0, corner_patch_size, corner_patch_size),
        (width - corner_patch_size, 0, width, corner_patch_size),
        (0, height - corner_patch_size, corner_patch_size, height),
        (width - corner_patch_size, height - corner_patch_size, width, height),
    )
    for box in corner_boxes:
        corner_pixels.extend(rgb_image.crop(box).getdata())

    near_white_count = sum(
        1
        for red, green, blue in outer_ring_pixels
        if min(red, green, blue)
        >= CODEX_PRIOR_LIMITATIONS_BACKGROUND_NEAR_WHITE_MIN_CHANNEL
    )
    near_white_fraction = (
        round(near_white_count / max(1, len(outer_ring_pixels)), 4)
        if outer_ring_pixels
        else 0.0
    )
    return {
        "background_check": "prior_limitations_outer_canvas_white",
        "corner_patch_size": corner_patch_size,
        "outer_ring_width": ring_width,
        "corner_patch_mean_rgb": _codex_mean_rgb_from_pixels(corner_pixels),
        "outer_ring_mean_rgb": _codex_mean_rgb_from_pixels(outer_ring_pixels),
        "outer_ring_near_white_fraction": near_white_fraction,
        "near_white_min_channel_threshold": (
            CODEX_PRIOR_LIMITATIONS_BACKGROUND_NEAR_WHITE_MIN_CHANNEL
        ),
        "mean_rgb_min_channel_threshold": (
            CODEX_PRIOR_LIMITATIONS_BACKGROUND_MEAN_MIN_CHANNEL
        ),
        "outer_ring_near_white_fraction_threshold": (
            CODEX_PRIOR_LIMITATIONS_BACKGROUND_NEAR_WHITE_FRACTION_MIN
        ),
    }


def _codex_prior_limitations_outer_background_issue(
    path: Path,
) -> tuple[str, dict[str, Any]]:
    if not _HAS_PIL or Image is None:
        return (
            "Codex-managed prior-method limitations figure background check is unavailable.",
            {},
        )
    try:
        with Image.open(path) as image:
            metadata = _codex_prior_limitations_outer_background_metadata(image)
    except Exception as exc:
        return f"Codex-managed image figure PNG is unreadable: {exc}", {}
    corner_mean_min = min(metadata["corner_patch_mean_rgb"])
    outer_ring_mean_min = min(metadata["outer_ring_mean_rgb"])
    near_white_fraction = float(metadata["outer_ring_near_white_fraction"])
    if (
        corner_mean_min < CODEX_PRIOR_LIMITATIONS_BACKGROUND_MEAN_MIN_CHANNEL
        or outer_ring_mean_min < CODEX_PRIOR_LIMITATIONS_BACKGROUND_MEAN_MIN_CHANNEL
        or near_white_fraction
        < CODEX_PRIOR_LIMITATIONS_BACKGROUND_NEAR_WHITE_FRACTION_MIN
    ):
        return (
            "Codex-managed prior-method limitations figure background is not white.",
            metadata,
        )
    return "", metadata


def _codex_method_png_layout_issue(
    path: Path,
    *,
    require_file_size_floor: bool,
    spec: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    dimensions = _png_dimensions_from_header(path)
    if not dimensions:
        return "Codex-managed image figure PNG is unreadable.", {}
    profile = _codex_managed_png_layout_profile(spec)
    width, height = dimensions
    aspect_ratio = width / height if height else 0.0
    try:
        file_bytes = int(Path(path).stat().st_size)
    except OSError:
        file_bytes = 0
    metadata = {
        "width": width,
        "height": height,
        "aspect_ratio": round(aspect_ratio, 4),
        "bytes": file_bytes,
        "min_file_bytes": CODEX_METHOD_FIGURE_MIN_FILE_BYTES,
        "file_size_floor_enforced": bool(require_file_size_floor),
        "layout_profile": str(profile.get("layout_profile", "") or ""),
        "min_width": int(profile.get("min_width", CODEX_METHOD_FIGURE_MIN_WIDTH)),
        "min_height": int(profile.get("min_height", CODEX_METHOD_FIGURE_MIN_HEIGHT)),
        "min_aspect_ratio": float(
            profile.get("min_aspect_ratio", CODEX_METHOD_FIGURE_MIN_ASPECT_RATIO)
        ),
        "max_aspect_ratio": float(
            profile.get("max_aspect_ratio", CODEX_METHOD_FIGURE_MAX_ASPECT_RATIO)
        ),
    }
    if width < metadata["min_width"] or height < metadata["min_height"]:
        return "Codex-managed image figure PNG is too small for AAAI layout.", metadata
    if (
        aspect_ratio < metadata["min_aspect_ratio"]
        or aspect_ratio > metadata["max_aspect_ratio"]
    ):
        return str(profile.get("aspect_ratio_issue", "") or ""), metadata
    if bool(profile.get("require_white_outer_background", False)):
        background_issue, background_metadata = (
            _codex_prior_limitations_outer_background_issue(path)
        )
        metadata.update(background_metadata)
        if background_issue:
            return background_issue, metadata
    if require_file_size_floor and file_bytes < CODEX_METHOD_FIGURE_MIN_FILE_BYTES:
        return "Codex-managed image figure PNG is too small or visually empty.", metadata
    return "", metadata


def _codex_method_caption_problem(codex_main: dict[str, Any]) -> str:
    caption_intent = str(codex_main.get("caption_intent", "") or "").strip()
    if not caption_intent:
        return "Codex-managed image figure is missing a caption intent for figure-card alignment."
    return ""


def _codex_method_review_basis(layout_metadata: dict[str, Any]) -> list[str]:
    basis = [
        "codex_generation_attempt",
        "asset_presence",
        "aaai_landscape_layout_validation",
        "caption_card_alignment_check",
        "no_vlm_review_available",
    ]
    if layout_metadata:
        basis.append("png_dimension_and_file_size_check")
    return basis


def render_default_package_figures(project_dir: Path) -> FigureManifest:
    bundle = _load_figure_bundle(project_dir)
    paper_bundle = (
        bundle.get("paper_figure_data", {})
        if isinstance(bundle.get("paper_figure_data", {}), dict)
        else {}
    )
    output_dir = project_dir / "figures"
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest = FigureManifest(
        schema_version="scientific_plotting_manifest_v1",
    )
    codex_managed_specs = _iter_codex_managed_image_figure_specs(paper_bundle)
    _register_codex_managed_image_figures(
        project_dir=project_dir,
        manifest=manifest,
        codex_specs=codex_managed_specs,
    )

    planned_specs = build_default_figure_specs(paper_bundle)
    _assert_no_codex_managed_local_spec_duplicates(
        codex_specs=codex_managed_specs,
        planned_specs=planned_specs,
    )
    requested_main_ids = _requested_visual_ids(
        paper_bundle,
        keys=("main_figure_specs", "main_table_specs"),
    )
    requested_appendix_ids = _requested_visual_ids(
        paper_bundle,
        keys=("appendix_figure_specs", "appendix_table_specs"),
    )
    built_ids = {spec.figure_id for spec in planned_specs}

    for figure_id in requested_main_ids + requested_appendix_ids:
        if figure_id not in built_ids:
            manifest.blocked_figures.append(
                BlockedFigure(
                    figure_id=figure_id,
                    reason="Planner could not build this visual artifact from the current paper_figure_data.json rows.",
                )
            )

    for spec in planned_specs:
        spec_issues = validate_figure_spec(spec)
        resolved_plot_kind, resolved_style_name, _ = resolve_visual_identity(
            plot_kind=str(getattr(spec, "plot_kind", "") or "").strip(),
            style_name=str(spec.style or "").strip(),
        )
        if spec_issues:
            manifest.blocked_figures.append(
                BlockedFigure(
                    figure_id=spec.figure_id,
                    reason="; ".join(spec_issues),
                )
            )
            continue
        output_path = render_figure(spec, output_dir)
        pdf_output_path = _canonical_pdf_output_path(
            spec=spec,
            output_path=output_path,
        )
        if pdf_output_path != output_path:
            render_figure(
                _spec_with_filename(spec, pdf_output_path.name),
                output_dir,
            )
        render_issues = validate_rendered_figure(output_path, spec)
        if not render_issues and pdf_output_path != output_path:
            render_issues = validate_rendered_figure(
                pdf_output_path,
                _spec_with_filename(spec, pdf_output_path.name),
            )
        if render_issues:
            output_path.unlink(missing_ok=True)
            if pdf_output_path != output_path:
                pdf_output_path.unlink(missing_ok=True)
            manifest.blocked_figures.append(
                BlockedFigure(
                    figure_id=spec.figure_id,
                    reason="; ".join(render_issues),
                )
            )
            continue
        if spec.role == "appendix":
            manifest.appendix_figure_names.append(output_path.name)
        else:
            manifest.main_figure_names.append(output_path.name)
        asset_paths = _render_log_asset_paths(project_dir, spec, output_path)
        asset_semantics = _asset_semantics_for_render_log(
            plot_kind=resolved_plot_kind,
            style_name=resolved_style_name,
            asset_paths=asset_paths,
        )
        manifest.render_log.append(
            {
                "mode": "paper_figure_data",
                "figure_id": spec.figure_id,
                "filename": output_path.name,
                "plot_kind": resolved_plot_kind,
                "style": resolved_style_name,
                "role": spec.role,
                "claim_ids": list(spec.claim_ids),
                "source_evidence_ids": list(spec.source_evidence_ids),
                "caption_intent": str(spec.caption_intent or "").strip(),
                **({"asset_paths": asset_paths} if asset_paths else {}),
                **asset_semantics,
            }
        )

    _write_manifest(project_dir, manifest)
    _write_figure_review(
        project_dir,
        _build_initial_figure_review_payload(
            planned_specs=planned_specs,
            manifest=manifest,
            requested_main_ids=requested_main_ids,
            requested_appendix_ids=requested_appendix_ids,
            codex_specs=codex_managed_specs,
        ),
    )
    return manifest


def _load_figure_bundle(project_dir: Path) -> dict[str, Any]:
    return {
        "paper_figure_data": _read_json(project_dir / "paper_figure_data.json"),
    }


def _read_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _requested_figure_ids(specs: Any) -> list[str]:
    if not isinstance(specs, list):
        return []
    return [
        str(item.get("figure_id", "") or "").strip()
        for item in specs
        if isinstance(item, dict) and str(item.get("figure_id", "") or "").strip()
    ]


def _requested_visual_ids(
    paper_bundle: dict[str, Any],
    *,
    keys: tuple[str, ...],
) -> list[str]:
    ordered_ids: list[str] = []
    for key in keys:
        for figure_id in _requested_figure_ids(paper_bundle.get(key, [])):
            if figure_id not in ordered_ids:
                ordered_ids.append(figure_id)
    return ordered_ids


def _normalize_codex_managed_image_figure_spec(spec: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(spec, dict):
        return {}
    figure_id = str(spec.get("figure_id", "") or "").strip()
    if not figure_id:
        return {}
    filename_png = str(spec.get("filename_png", "") or f"{figure_id}.png").strip()
    filename_svg = str(spec.get("filename_svg", "") or f"{figure_id}.svg").strip()
    asset_paths = spec.get("asset_paths", {}) if isinstance(spec.get("asset_paths", {}), dict) else {}
    role = str(spec.get("role", "") or "main").strip() or "main"
    section_key = str(spec.get("section_key", "") or role).strip() or role
    allowed_locations = [
        str(item or "").strip()
        for item in (
            spec.get("allowed_locations", [])
            if isinstance(spec.get("allowed_locations", []), list)
            else []
        )
        if str(item or "").strip()
    ]
    if not allowed_locations and section_key:
        allowed_locations = [section_key]
    return {
        **spec,
        "figure_id": figure_id,
        "filename_png": filename_png,
        "filename_svg": filename_svg,
        "artifact_kind": str(spec.get("artifact_kind", "") or "figure").strip() or "figure",
        "role": role,
        "section_key": section_key,
        "allowed_locations": allowed_locations,
        "prompt_kind": str(spec.get("prompt_kind", "") or figure_id).strip() or figure_id,
        "claim_ids": [
            str(item or "").strip()
            for item in (spec.get("claim_ids", []) if isinstance(spec.get("claim_ids", []), list) else [])
            if str(item or "").strip()
        ],
        "source_evidence_ids": [
            str(item or "").strip()
            for item in (
                spec.get("source_evidence_ids", [])
                if isinstance(spec.get("source_evidence_ids", []), list)
                else []
            )
            if str(item or "").strip()
        ],
        "caption_intent": str(spec.get("caption_intent", "") or "").strip(),
        "visual_summary": str(spec.get("visual_summary", "") or "").strip(),
        "title": str(spec.get("title", "") or figure_id.replace("_", " ").title()).strip(),
        "generation_status": str(spec.get("generation_status", "") or "").strip(),
        "generation_reason": str(spec.get("generation_reason", "") or "").strip(),
        "asset_generation_backend": str(spec.get("asset_generation_backend", "") or "").strip(),
        "asset_paths": {
            str(key): str(value or "").strip().replace("\\", "/")
            for key, value in asset_paths.items()
            if str(key).strip() and str(value or "").strip()
        },
    }


def _iter_codex_managed_image_figure_specs(
    paper_bundle: dict[str, Any],
) -> list[dict[str, Any]]:
    raw_specs = (
        paper_bundle.get("codex_managed_image_figures", [])
        if isinstance(paper_bundle.get("codex_managed_image_figures", []), list)
        else []
    )
    if not raw_specs:
        legacy = (
            paper_bundle.get("codex_managed_main_figure", {})
            if isinstance(paper_bundle.get("codex_managed_main_figure", {}), dict)
            else {}
        )
        raw_specs = [legacy] if legacy else []
    specs: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for raw_spec in raw_specs:
        if not isinstance(raw_spec, dict):
            continue
        spec = _normalize_codex_managed_image_figure_spec(raw_spec)
        figure_id = str(spec.get("figure_id", "") or "").strip()
        if not figure_id or figure_id in seen_ids:
            continue
        seen_ids.add(figure_id)
        specs.append(spec)
    return specs


def _assert_no_codex_managed_local_spec_duplicates(
    *,
    codex_specs: list[dict[str, Any]],
    planned_specs: list[FigureSpec],
) -> None:
    managed_ids = {
        str(spec.get("figure_id", "") or "").strip()
        for spec in codex_specs
        if str(spec.get("figure_id", "") or "").strip()
    }
    if not managed_ids:
        return
    local_ids = {
        str(getattr(spec, "figure_id", "") or "").strip()
        for spec in planned_specs
        if str(getattr(spec, "figure_id", "") or "").strip()
    }
    duplicates = sorted(managed_ids.intersection(local_ids))
    if duplicates:
        raise RuntimeError(
            "codex_managed_figure_duplicate_local_spec:" + ",".join(duplicates)
        )


def _codex_managed_plot_kind(spec: dict[str, Any]) -> str:
    return "codex_managed_image_figure"


def _codex_managed_asset_paths(
    *,
    project_dir: Path,
    png_rel_path: str,
    svg_rel_path: str,
) -> dict[str, str]:
    asset_paths = {"png_path": str(Path(png_rel_path)).replace("\\", "/")}
    svg_path = (project_dir / svg_rel_path).resolve() if svg_rel_path else Path()
    if svg_rel_path and svg_path.exists() and svg_path.is_file():
        asset_paths["svg_path"] = str(Path(svg_rel_path)).replace("\\", "/")
    return asset_paths


def _codex_managed_asset_semantics(
    *,
    asset_paths: dict[str, str],
    png_only_image_backend: bool,
) -> dict[str, Any]:
    return {
        "canonical_asset_path": "",
        "data_asset_path": "",
        "preview_asset_path": asset_paths.get("png_path", ""),
        "editable_sidecar_path": asset_paths.get("svg_path", ""),
        "asset_semantics": {
            "canonical_asset": "",
            "data_asset": "",
            "preview_asset": "png_path",
            "editable_sidecar": "svg_path" if asset_paths.get("svg_path") else "",
            "canonical_asset_format": "",
            "preview_asset_format": "png",
            "raster_backed": bool(png_only_image_backend),
        },
    }


def _register_codex_managed_image_figures(
    *,
    project_dir: Path,
    manifest: FigureManifest,
    codex_specs: list[dict[str, Any]],
) -> None:
    for spec in codex_specs:
        figure_id = str(spec.get("figure_id", "") or "").strip()
        if not figure_id:
            continue
        asset_paths = (
            spec.get("asset_paths", {})
            if isinstance(spec.get("asset_paths", {}), dict)
            else {}
        )
        generation_status = str(spec.get("generation_status", "") or "").strip()
        generation_reason = str(spec.get("generation_reason", "") or "").strip()
        asset_generation_backend = str(
            spec.get("asset_generation_backend", "") or ""
        ).strip()
        png_rel_path = str(
            asset_paths.get("png_path", "") or spec.get("filename_png", "") or ""
        ).strip()
        svg_rel_path = str(
            asset_paths.get("svg_path", "")
            or (
                ""
                if _is_codex_method_png_only_backend(asset_generation_backend)
                else spec.get("filename_svg", "")
            )
            or ""
        ).strip()
        png_path = (project_dir / png_rel_path).resolve() if png_rel_path else Path()
        svg_path = (project_dir / svg_rel_path).resolve() if svg_rel_path else Path()
        png_only_image_backend = (
            _is_codex_method_png_only_backend(asset_generation_backend)
            and generation_status == "generated"
            and png_rel_path
            and png_path.exists()
            and png_path.is_file()
        )
        svg_backed_asset = (
            generation_status == "generated"
            and png_rel_path
            and svg_rel_path
            and png_path.exists()
            and png_path.is_file()
            and svg_path.exists()
            and svg_path.is_file()
        )
        if png_only_image_backend or svg_backed_asset:
            layout_issue, layout_metadata = _codex_method_png_layout_issue(
                png_path,
                require_file_size_floor=bool(png_only_image_backend),
                spec=spec,
            )
            if layout_issue:
                manifest.blocked_figures.append(
                    BlockedFigure(
                        figure_id=figure_id,
                        reason=layout_issue,
                    )
                )
                registered_asset_paths = {
                    "png_path": str(Path(png_rel_path)).replace("\\", "/"),
                }
                manifest.render_log.append(
                    {
                        "mode": "codex_managed",
                        "figure_id": figure_id,
                        "filename": png_path.name,
                        "plot_kind": _codex_managed_plot_kind(spec),
                        "prompt_kind": str(spec.get("prompt_kind", "") or "").strip(),
                        "style": "codex_asset",
                        "role": str(spec.get("role", "") or "main").strip(),
                        "section_key": str(spec.get("section_key", "") or "").strip(),
                        "allowed_locations": list(spec.get("allowed_locations", []) or []),
                        "claim_ids": list(spec.get("claim_ids", []) or []),
                        "source_evidence_ids": list(
                            spec.get("source_evidence_ids", []) or []
                        ),
                        "caption_intent": str(
                            spec.get("caption_intent", "") or ""
                        ).strip(),
                        "asset_paths": registered_asset_paths,
                        **_codex_managed_asset_semantics(
                            asset_paths=registered_asset_paths,
                            png_only_image_backend=True,
                        ),
                        "asset_generation_backend": asset_generation_backend,
                        "layout_validation": {
                            "status": "blocked",
                            "reason": layout_issue,
                            **layout_metadata,
                        },
                    }
                )
                continue
            filename = png_path.name
            role = str(spec.get("role", "") or "main").strip() or "main"
            if role == "appendix" and filename not in manifest.appendix_figure_names:
                manifest.appendix_figure_names.append(filename)
            elif role != "appendix" and filename not in manifest.main_figure_names:
                manifest.main_figure_names.append(filename)
            registered_asset_paths = _codex_managed_asset_paths(
                project_dir=project_dir,
                png_rel_path=png_rel_path,
                svg_rel_path=svg_rel_path,
            )
            manifest.render_log.append(
                {
                    "mode": "codex_managed",
                    "figure_id": figure_id,
                    "filename": filename,
                    "plot_kind": _codex_managed_plot_kind(spec),
                    "prompt_kind": str(spec.get("prompt_kind", "") or "").strip(),
                    "style": "codex_asset",
                    "role": role,
                    "section_key": str(spec.get("section_key", "") or "").strip(),
                    "allowed_locations": list(spec.get("allowed_locations", []) or []),
                    "claim_ids": list(spec.get("claim_ids", []) or []),
                    "source_evidence_ids": list(
                        spec.get("source_evidence_ids", []) or []
                    ),
                    "caption_intent": str(spec.get("caption_intent", "") or "").strip(),
                    "asset_paths": registered_asset_paths,
                    **_codex_managed_asset_semantics(
                        asset_paths=registered_asset_paths,
                        png_only_image_backend=png_only_image_backend,
                    ),
                    "asset_generation_backend": asset_generation_backend,
                    "layout_validation": {
                        "status": "approved",
                        **layout_metadata,
                    },
                }
            )
            continue
        blocked_reason = generation_reason or (
            f"Codex-managed image figure assets are unavailable: {figure_id}."
        )
        manifest.blocked_figures.append(
            BlockedFigure(
                figure_id=figure_id,
                reason=blocked_reason,
            )
        )
        manifest.render_log.append(
            {
                "mode": "codex_managed",
                "figure_id": figure_id,
                "filename": Path(png_rel_path).name if png_rel_path else "",
                "plot_kind": _codex_managed_plot_kind(spec),
                "prompt_kind": str(spec.get("prompt_kind", "") or "").strip(),
                "style": "codex_asset",
                "role": str(spec.get("role", "") or "main").strip() or "main",
                "section_key": str(spec.get("section_key", "") or "").strip(),
                "allowed_locations": list(spec.get("allowed_locations", []) or []),
                "claim_ids": list(spec.get("claim_ids", []) or []),
                "source_evidence_ids": list(spec.get("source_evidence_ids", []) or []),
                "caption_intent": str(spec.get("caption_intent", "") or "").strip(),
                "asset_generation_backend": asset_generation_backend,
                "layout_validation": {
                    "status": "blocked",
                    "reason": blocked_reason,
                },
            }
        )


def _register_codex_managed_main_figure(
    *,
    project_dir: Path,
    paper_bundle: dict[str, Any],
    manifest: FigureManifest,
) -> None:
    _register_codex_managed_image_figures(
        project_dir=project_dir,
        manifest=manifest,
        codex_specs=_iter_codex_managed_image_figure_specs(paper_bundle),
    )


def _render_log_asset_paths(
    project_dir: Path,
    spec: FigureSpec,
    output_path: Path,
) -> dict[str, str]:
    if is_table_plot_kind(
        plot_kind=str(getattr(spec, "plot_kind", "") or "").strip(),
        style_name=str(spec.style or "").strip(),
    ):
        asset_candidates = {
            "png_path": output_path,
            "csv_path": output_path.with_suffix(".csv"),
            "latex_path": output_path.with_suffix(".tex"),
        }
        asset_paths: dict[str, str] = {}
        for key, candidate in asset_candidates.items():
            if candidate.exists():
                asset_paths[key] = str(candidate.relative_to(project_dir)).replace("\\", "/")
        return asset_paths
    pdf_path = output_path.with_suffix(".pdf")
    asset_candidates = {
        "pdf_path": pdf_path,
        "png_path": output_path if output_path.suffix.lower() == ".png" else None,
        "svg_path": output_path.with_suffix(".svg"),
        "csv_path": output_path.with_suffix(".csv"),
        "json_path": output_path.with_suffix(".json"),
    }
    asset_paths = {}
    for key, candidate in asset_candidates.items():
        if candidate is not None and candidate.exists():
            asset_paths[key] = str(candidate.relative_to(project_dir)).replace("\\", "/")
    return asset_paths


def _canonical_pdf_output_path(*, spec: FigureSpec, output_path: Path) -> Path:
    if is_table_plot_kind(
        plot_kind=str(getattr(spec, "plot_kind", "") or "").strip(),
        style_name=str(spec.style or "").strip(),
    ):
        return output_path
    if output_path.suffix.lower() == ".pdf":
        return output_path
    return output_path.with_suffix(".pdf")


def _spec_with_filename(spec: FigureSpec, filename: str) -> FigureSpec:
    return replace(spec, filename=filename)


def _asset_semantics_for_render_log(
    *,
    plot_kind: str,
    style_name: str,
    asset_paths: dict[str, str],
) -> dict[str, Any]:
    if not asset_paths:
        return {}
    if is_table_plot_kind(plot_kind=plot_kind, style_name=style_name):
        return {
            "canonical_asset_path": asset_paths.get("latex_path", ""),
            "data_asset_path": asset_paths.get("csv_path", ""),
            "preview_asset_path": asset_paths.get("png_path", ""),
            "editable_sidecar_path": "",
            "asset_semantics": {
                "canonical_asset": "latex_path",
                "data_asset": "csv_path",
                "preview_asset": "png_path",
                "editable_sidecar": "",
                "canonical_asset_format": "tex",
                "preview_asset_format": "png",
            },
        }
    return {
        "canonical_asset_path": asset_paths.get("pdf_path", ""),
        "data_asset_path": asset_paths.get("csv_path", "") or asset_paths.get("json_path", ""),
        "preview_asset_path": asset_paths.get("png_path", ""),
        "editable_sidecar_path": asset_paths.get("svg_path", ""),
        "asset_semantics": {
            "canonical_asset": "pdf_path",
            "data_asset": "csv_path" if asset_paths.get("csv_path") else "json_path",
            "preview_asset": "png_path",
            "editable_sidecar": "svg_path",
            "canonical_asset_format": "pdf",
            "preview_asset_format": "png",
        },
    }


def _write_manifest(project_dir: Path, manifest: FigureManifest) -> Path:
    manifest_path = project_dir / "figure_manifest.json"
    manifest_path.write_text(
        json.dumps(manifest.to_dict(), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return manifest_path


def _build_initial_figure_review_payload(
    *,
    planned_specs: list[FigureSpec],
    manifest: FigureManifest,
    requested_main_ids: list[str],
    requested_appendix_ids: list[str],
    codex_specs: list[dict[str, Any]],
) -> dict[str, Any]:
    planned_by_id = {
        str(spec.figure_id or "").strip(): spec
        for spec in planned_specs
        if str(spec.figure_id or "").strip()
    }
    blocked_by_id = {
        str(blocked.figure_id or "").strip(): str(blocked.reason or "").strip()
        for blocked in manifest.blocked_figures
        if hasattr(blocked, "figure_id")
    }
    main_filename_set = set(manifest.main_figure_names)
    appendix_filename_set = set(manifest.appendix_figure_names)
    review_rows: list[dict[str, Any]] = []
    review_rows.extend(
        _codex_managed_review_rows(codex_specs=codex_specs, manifest=manifest)
    )

    for figure_id in requested_main_ids + requested_appendix_ids:
        spec = planned_by_id.get(str(figure_id or "").strip())
        role = "main" if figure_id in requested_main_ids else "appendix"
        filename = str(getattr(spec, "filename", "") or "").strip()
        claim_ids = list(getattr(spec, "claim_ids", []) or [])
        caption_intent = str(getattr(spec, "caption_intent", "") or "").strip()
        plot_kind, style_name, _ = resolve_visual_identity(
            plot_kind=str(getattr(spec, "plot_kind", "") or "").strip(),
            style_name=str(getattr(spec, "style", "") or "").strip(),
        )
        blocked_reason = blocked_by_id.get(str(figure_id or "").strip(), "")
        rendered_successfully = (
            (role == "main" and filename in main_filename_set)
            or (role == "appendix" and filename in appendix_filename_set)
        )

        if spec is None:
            review_rows.append(
                FigureReview(
                    figure_id=str(figure_id or "").strip(),
                    filename=filename,
                    role=role,
                    plot_kind=plot_kind,
                    style=style_name,
                    claim_ids=[],
                    review_mode="heuristic",
                    review_basis=["planner_construction_failure"],
                    visual_summary="Planned figure could not be constructed from the current plotting bundle.",
                    axis_readability="bad",
                    legend_readability="na",
                    caption_match="mismatch",
                    supports_claim=False,
                    problems=[blocked_reason or "Planner could not construct the requested figure."],
                    revision_actions=["Repair the plotting bundle rows for this figure and rerun rendering."],
                    review_status="blocked",
                ).to_dict()
            )
            continue

        if blocked_reason or not rendered_successfully:
            review_rows.append(
                FigureReview(
                    figure_id=spec.figure_id,
                    filename=filename,
                    role=role,
                    plot_kind=plot_kind,
                    style=style_name,
                    claim_ids=claim_ids,
                    review_mode="heuristic",
                    review_basis=["deterministic_spec_validation", "render_validation_failure"],
                    visual_summary=str(spec.title or "").strip(),
                    axis_readability="bad",
                    legend_readability="bad" if role == "main" else "na",
                    caption_match="partial" if caption_intent else "mismatch",
                    supports_claim=False,
                    problems=[blocked_reason or "Rendered figure did not pass deterministic validation."],
                    revision_actions=["Fix the underlying figure spec or rendering output before main-paper use."],
                    review_status="blocked",
                ).to_dict()
            )
            continue

        review_rows.append(
            FigureReview(
                figure_id=spec.figure_id,
                filename=filename,
                role=role,
                plot_kind=plot_kind,
                style=style_name,
                claim_ids=claim_ids,
                review_mode="heuristic",
                review_basis=[
                    "deterministic_spec_validation",
                    "render_success",
                    "no_vlm_review_available",
                ],
                visual_summary=caption_intent or str(spec.title or "").strip(),
                axis_readability="clear",
                legend_readability="clear"
                if plot_kind in {"grouped_bar", "paired_bar"}
                else "na",
                caption_match="aligned" if caption_intent else "partial",
                supports_claim=bool(claim_ids),
                problems=[],
                revision_actions=[],
                review_status=(
                    "approved_main_heuristic"
                    if role == "main"
                    else "approved_appendix_heuristic"
                ),
            ).to_dict()
        )

    return {
        "schema_version": "paper_figure_review_v1",
        "figure_reviews": review_rows,
    }


def _codex_managed_review_rows(
    *,
    codex_specs: list[dict[str, Any]],
    manifest: FigureManifest,
) -> list[dict[str, Any]]:
    blocked_by_id = {
        str(blocked.figure_id or "").strip(): str(blocked.reason or "").strip()
        for blocked in manifest.blocked_figures
        if hasattr(blocked, "figure_id")
    }
    render_log_by_id = {
        str(row.get("figure_id", "") or "").strip(): row
        for row in manifest.render_log
        if isinstance(row, dict) and str(row.get("figure_id", "") or "").strip()
    }
    rows: list[dict[str, Any]] = []
    for spec in codex_specs:
        figure_id = str(spec.get("figure_id", "") or "").strip()
        if not figure_id:
            continue
        asset_paths = spec.get("asset_paths", {}) if isinstance(spec.get("asset_paths", {}), dict) else {}
        filename = str(
            spec.get("filename_png", "")
            or asset_paths.get("png_path", "")
            or ""
        ).strip()
        filename = Path(filename).name if filename else ""
        caption_problem = _codex_method_caption_problem(spec)
        blocked_reason = blocked_by_id.get(figure_id, "")
        role = str(spec.get("role", "") or "main").strip() or "main"
        review_status = (
            "approved_main_codex_asset"
            if role == "main"
            else "approved_appendix_codex_asset"
        )
        if blocked_reason or caption_problem:
            problems = [
                problem
                for problem in (blocked_reason, caption_problem)
                if problem
            ]
            rows.append(
                FigureReview(
                    figure_id=figure_id,
                    filename=filename,
                    role=role,
                    plot_kind=_codex_managed_plot_kind(spec),
                    style="codex_asset",
                    claim_ids=list(spec.get("claim_ids", []) or []),
                    review_mode="codex_asset",
                    review_basis=[
                        "codex_generation_attempt",
                        "asset_validation_failed"
                        if blocked_reason
                        else "caption_card_alignment_check",
                    ],
                    visual_summary=str(spec.get("visual_summary", "") or "").strip(),
                    axis_readability="na",
                    legend_readability="na",
                    caption_match="partial"
                    if str(spec.get("caption_intent", "") or "").strip()
                    else "mismatch",
                    supports_claim=False,
                    problems=problems,
                    revision_actions=[
                        "Regenerate the Codex-managed image figure or repair its exported assets: "
                        + figure_id
                    ],
                    review_status="blocked",
                ).to_dict()
            )
            continue
        layout_metadata = (
            render_log_by_id.get(figure_id, {}).get("layout_validation", {})
            if isinstance(
                render_log_by_id.get(figure_id, {}).get("layout_validation", {}),
                dict,
            )
            else {}
        )
        rows.append(
            FigureReview(
                figure_id=figure_id,
                filename=filename,
                role=role,
                plot_kind=_codex_managed_plot_kind(spec),
                style="codex_asset",
                claim_ids=list(spec.get("claim_ids", []) or []),
                review_mode="codex_asset",
                review_basis=_codex_method_review_basis(layout_metadata),
                visual_summary=str(spec.get("visual_summary", "") or "").strip()
                or str(spec.get("caption_intent", "") or "").strip(),
                axis_readability="clear",
                legend_readability="na",
                caption_match="aligned"
                if str(spec.get("caption_intent", "") or "").strip()
                else "partial",
                supports_claim=bool(spec.get("claim_ids", [])),
                problems=[],
                revision_actions=[],
                review_status=review_status,
            ).to_dict()
        )
    return rows


def _write_figure_review(project_dir: Path, payload: dict[str, Any]) -> Path:
    review_path = project_dir / "figure_review.json"
    review_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return review_path
