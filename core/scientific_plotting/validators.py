from __future__ import annotations

from pathlib import Path
from typing import Any

from core.scientific_plotting.schema import FigureSpec
from core.scientific_plotting.renderer import (
    _calibration_points,
    _heatmap_cells,
    _scatter_points,
)
from core.scientific_plotting.style_registry import (
    is_table_plot_kind,
    list_supported_plot_kinds,
    list_supported_styles,
    resolve_plot_kind,
    resolve_visual_identity,
)


_RED_FLAG_TEXT = (
    "artifact_root",
    "recommended_next_action",
    "/workspace/project",
    "proceed_to_paper_generation",
    "No baseline/model metric pairs were detected",
    "No numeric metrics were exported",
)


def validate_figure_spec(spec: FigureSpec) -> list[str]:
    issues: list[str] = []
    resolved_plot_kind, resolved_style_name, identity_issues = resolve_visual_identity(
        plot_kind=str(getattr(spec, "plot_kind", "") or "").strip(),
        style_name=str(spec.style or "").strip(),
    )
    issues.extend(identity_issues)
    if not str(spec.figure_id or "").strip():
        issues.append("figure_id is required.")
    if not str(spec.filename or "").strip():
        issues.append("filename is required.")
    if not str(spec.style or "").strip() and not str(
        getattr(spec, "plot_kind", "") or ""
    ).strip():
        issues.append("style or plot_kind is required.")
    elif not resolved_plot_kind:
        issues.append(
            "Unsupported style/plot_kind: "
            f"style={spec.style!r}, plot_kind={getattr(spec, 'plot_kind', '')!r}. "
            f"Supported styles={list_supported_styles()}, "
            f"supported plot_kinds={list_supported_plot_kinds()}"
        )
    elif not resolved_style_name:
        issues.append(
            "Could not normalize style for the resolved plot_kind: "
            f"style={spec.style!r}, plot_kind={resolved_plot_kind!r}."
        )
    if not str(spec.title or "").strip():
        issues.append("title is required.")
    if "placeholder" in str(spec.title or "").lower():
        issues.append("Placeholder-style figure titles are not allowed.")
    if str(spec.role or "").strip() == "main":
        if not isinstance(spec.claim_ids, list) or not [
            str(item or "").strip() for item in spec.claim_ids if str(item or "").strip()
        ]:
            issues.append("Main-paper figures require at least one claim_id.")
        if not str(spec.caption_intent or "").strip():
            issues.append("Main-paper figures require caption_intent.")
    payload = spec.payload if isinstance(spec.payload, dict) else {}
    rows = payload.get("rows", [])
    if not isinstance(rows, list) or not rows:
        issues.append("Figure payload must contain at least one row.")
    elif resolved_plot_kind in {"training_curve", "calibration"} and len(rows) < 2:
        issues.append("Line figures require at least two data points.")
    if _contains_internal_debug_text(str(payload)):
        issues.append("Figure payload contains internal debug text.")
    issues.extend(
        _validate_payload_shape(
            spec,
            plot_kind_override=_payload_diagnostic_plot_kind(spec, resolved_plot_kind),
        )
    )
    issues.extend(_validate_axis_unit_consistency(spec))
    issues.extend(_validate_semantic_clarity(spec))
    return issues


def validate_rendered_figure(path: Path, spec: FigureSpec) -> list[str]:
    issues = validate_figure_spec(spec)
    if not path.exists() or not path.is_file():
        issues.append(f"Rendered figure is missing: {path}")
        return issues
    if path.stat().st_size <= 0:
        issues.append(f"Rendered figure is empty: {path}")
    if is_table_plot_kind(
        plot_kind=str(getattr(spec, "plot_kind", "") or "").strip(),
        style_name=str(spec.style or "").strip(),
    ):
        for suffix in (".csv", ".tex"):
            sidecar_path = path.with_suffix(suffix)
            if not sidecar_path.exists() or not sidecar_path.is_file():
                issues.append(f"Rendered table sidecar is missing: {sidecar_path}")
                continue
            if sidecar_path.stat().st_size <= 0:
                issues.append(f"Rendered table sidecar is empty: {sidecar_path}")
    text_candidates = [
        str(spec.title or ""),
        str(spec.caption_stub or ""),
        str(spec.payload or ""),
    ]
    for candidate in text_candidates:
        if _contains_internal_debug_text(candidate):
            issues.append("Rendered figure payload contains internal debug text.")
            break
    return issues


def _contains_internal_debug_text(value: str) -> bool:
    lowered = str(value or "").lower()
    return any(flag.lower() in lowered for flag in _RED_FLAG_TEXT)


def _validate_axis_unit_consistency(spec: FigureSpec) -> list[str]:
    payload = spec.payload if isinstance(spec.payload, dict) else {}
    rows = payload.get("rows", [])
    if not isinstance(rows, list) or not rows:
        return []
    units = {
        str(row.get("unit", "")).strip()
        for row in rows
        if isinstance(row, dict) and str(row.get("unit", "")).strip()
    }
    if len(units) > 1:
        return [f"Mixed axis units detected for {spec.figure_id}: {sorted(units)}"]
    return []


def _validate_semantic_clarity(spec: FigureSpec) -> list[str]:
    payload = spec.payload if isinstance(spec.payload, dict) else {}
    rows = payload.get("rows", [])
    if not isinstance(rows, list) or not rows:
        return []
    resolved_plot_kind = resolve_plot_kind(
        plot_kind=str(getattr(spec, "plot_kind", "") or "").strip(),
        style_name=str(spec.style or "").strip(),
    )
    metric_names = {
        str(row.get("metric_name", "") or "").strip().lower()
        for row in rows
        if isinstance(row, dict) and str(row.get("metric_name", "") or "").strip()
    }
    semantic_text = " ".join(
        [
            str(spec.title or ""),
            str(spec.caption_intent or ""),
            str(spec.caption_stub or ""),
            str(payload.get("y_label", "") or ""),
        ]
    ).lower()
    if resolved_plot_kind == "grouped_bar" and str(spec.role or "").strip() == "main":
        normalized_labels = [
            str(row.get("label", "") or "").strip().lower()
            for row in rows
            if isinstance(row, dict) and str(row.get("label", "") or "").strip()
        ]
        if len(set(normalized_labels)) != len(normalized_labels):
            return [
                "Main ablation figures must not reuse duplicate labels across plotted rows."
            ]
        required_components = [
            str(item or "").strip().lower()
            for item in (
                payload.get("required_components", [])
                if isinstance(payload.get("required_components", []), list)
                else []
            )
            if str(item or "").strip()
        ]
        present_components = {
            str(row.get("component", "") or row.get("label", "") or "").strip().lower().replace(" ", "_")
            for row in rows
            if isinstance(row, dict)
        }
        missing_components = [
            component for component in required_components if component not in present_components
        ]
        if missing_components:
            return [
                "Main ablation figures must cover the required component set: "
                + ", ".join(missing_components)
            ]
        if any("effect" in metric_name or "delta" in metric_name for metric_name in metric_names):
            if not any(token in semantic_text for token in ("effect", "delta")):
                return [
                    "Main ablation figures must label effect- or delta-valued axes explicitly in the title, caption, or axis text."
                ]
        return []
    if resolved_plot_kind != "paired_bar":
        return []
    if not metric_names or not any("delta" in metric_name for metric_name in metric_names):
        return []
    if "delta" not in semantic_text:
        return [
            "Delta-valued paired figures must label the plotted quantity as a delta in the title, caption, or axis text."
        ]
    return []


def _payload_diagnostic_plot_kind(
    spec: FigureSpec,
    resolved_plot_kind: str = "",
) -> str:
    if str(resolved_plot_kind or "").strip():
        return str(resolved_plot_kind or "").strip()
    explicit_plot_kind = str(getattr(spec, "plot_kind", "") or "").strip()
    if explicit_plot_kind in set(list_supported_plot_kinds()):
        return explicit_plot_kind
    return resolve_plot_kind(
        plot_kind=explicit_plot_kind,
        style_name=str(spec.style or "").strip(),
    )


def _validate_payload_shape(
    spec: FigureSpec,
    *,
    plot_kind_override: str = "",
) -> list[str]:
    payload = spec.payload if isinstance(spec.payload, dict) else {}
    resolved_plot_kind = str(plot_kind_override or "").strip() or resolve_plot_kind(
        plot_kind=str(getattr(spec, "plot_kind", "") or "").strip(),
        style_name=str(spec.style or "").strip(),
    )
    if resolved_plot_kind == "scatter":
        points = _scatter_points(payload)
        if len(points) < 2:
            return [
                "Scatter payload must resolve to at least two numeric points."
            ]
        return []
    if resolved_plot_kind == "heatmap":
        x_labels, y_labels, matrix = _heatmap_cells(payload)
        if not x_labels or not y_labels or not matrix:
            return [
                "Heatmap payload must resolve to a non-empty labeled numeric matrix."
            ]
        if len(matrix) != len(y_labels):
            return [
                "Heatmap payload produced a row-label/matrix height mismatch."
            ]
        if any(len(row) != len(x_labels) for row in matrix):
            return [
                "Heatmap payload produced a column-label/matrix width mismatch."
            ]
        if not any(value is not None for row in matrix for value in row):
            return [
                "Heatmap payload did not produce any numeric matrix cells."
            ]
        return []
    if resolved_plot_kind == "calibration":
        points = _calibration_points(payload)
        if len(points) < 2:
            return [
                "Calibration payload must resolve to at least two numeric probability points."
            ]
        if any(point["x"] < 0.0 or point["x"] > 1.0 for point in points):
            return [
                "Calibration payload predicted probabilities must stay within [0, 1]."
            ]
        if any(point["y"] < 0.0 or point["y"] > 1.0 for point in points):
            return [
                "Calibration payload observed frequencies must stay within [0, 1]."
            ]
        return []
    return []
