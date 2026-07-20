from __future__ import annotations

from pathlib import Path
from textwrap import wrap
from typing import Any, Callable

try:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    _HAS_MATPLOTLIB = True
except ModuleNotFoundError:
    matplotlib = None
    plt = None
    _HAS_MATPLOTLIB = False

from core.scientific_plotting.schema import FigureSpec
from core.scientific_plotting.style_registry import (
    get_style_config,
    resolve_plot_kind,
    resolve_style_name,
    resolve_visual_identity,
)
from core.scientific_plotting.table_sidecars import (
    _best_value_lookup,
    _display_columns,
    _normalize_uncertainty_columns,
    _parse_numeric_table_value,
    _sorted_table_rows,
    _table_cell_text,
    _table_cell_value,
    _tabular_header_label,
    write_table_sidecar_assets,
)


def _format_signed_delta(value: float) -> str:
    for decimals in (4, 5, 6):
        formatted = f"{value:+.{decimals}f}"
        if value == 0.0 or round(value, decimals) != 0.0:
            return formatted
    return f"{value:+.6f}"


def _format_numeric_value(value: float) -> str:
    magnitude = abs(float(value))
    if magnitude >= 1.0:
        return f"{value:.3f}"
    for decimals in (4, 5, 6):
        formatted = f"{value:.{decimals}f}"
        if value == 0.0 or round(value, decimals) != 0.0:
            return formatted
    return f"{value:.6f}"


def _row_detail_label(row: dict[str, Any]) -> str:
    if not isinstance(row, dict):
        return ""
    detail = str(row.get("detail_label", "") or "").strip()
    if detail:
        return detail
    parts = [
        str(row.get("cohort", "") or "").strip().replace("_", " "),
        str(row.get("comparison", "") or "").strip().replace("_", " "),
    ]
    compact = " | ".join(part for part in parts if part)
    return compact


def _compact_axis_label(label: Any) -> str:
    normalized = str(label or "").strip().replace("_", " ")
    if not normalized:
        return "metric"
    if "\n" in normalized:
        return normalized
    lowered = normalized.lower()
    replacements = {
        "low homology holdout": "Low-homology\nholdout",
        "low-homology holdout": "Low-homology\nholdout",
        "broad post cutoff panel": "Broad\npost-cutoff\npanel",
        "broad post-cutoff panel": "Broad\npost-cutoff\npanel",
        "moderate homology expansion": "Moderate-\nhomology\nexpansion",
        "moderate-homology expansion": "Moderate-\nhomology\nexpansion",
        "near copy challenge": "Near-copy\nchallenge",
        "near-copy challenge": "Near-copy\nchallenge",
        "retrieval pair bias signal": "Retrieval pair-bias\nsignal",
        "retrieval pair-bias signal": "Retrieval pair-bias\nsignal",
        "pair gate mlp": "Pair gate\nMLP",
        "identity calibration gate": "Identity-calibrated\ngate",
        "identity calibrated gate": "Identity-calibrated\ngate",
        "identity calibration": "Identity\ncalibration",
        "projection only": "Projection-only",
        "full model": "Full model",
        "no retrieval": "No retrieval",
    }
    if lowered in replacements:
        return replacements[lowered]
    if len(normalized) <= 18:
        return normalized
    wrapped = wrap(
        normalized,
        width=16,
        break_long_words=False,
        break_on_hyphens=True,
    )
    return "\n".join(wrapped[:2])


def _compact_horizontal_delta_cohort_label(value: Any) -> str:
    normalized = str(value or "").strip().replace("_", " ")
    if not normalized:
        return ""
    lowered = normalized.lower()
    replacements = {
        "protein structures time split primar": "Primary panel",
        "protein structures time split primary": "Primary panel",
        "casp14 public targets mini panel": "CASP14 mini",
        "combined primary and casp14 panels": "Combined panels",
    }
    if lowered in replacements:
        return replacements[lowered]
    compacted = normalized
    for source, target in (
        ("protein structures", "protein"),
        ("public targets", "targets"),
        ("time split", "time-split"),
    ):
        compacted = compacted.replace(source, target)
    if len(compacted) <= 24:
        return compacted
    wrapped = wrap(
        compacted,
        width=18,
        break_long_words=False,
        break_on_hyphens=True,
    )
    return "\n".join(wrapped[:2])


def _compact_table_preview_text(value: str, *, max_chars: int) -> str:
    text = str(value or "").strip()
    if len(text) <= max_chars:
        return text
    clipped = text[: max(1, max_chars - 1)].rstrip(" ,;")
    return clipped + "..."


def _table_preview_column_weights(columns: list[str]) -> list[float]:
    normalized = [str(column or "").strip().lower() for column in columns]
    if not normalized:
        return []
    if len(normalized) == 4 and normalized[:4] == [
        "cohort",
        "baseline",
        "model",
        "delta",
    ]:
        return [0.46, 0.18, 0.18, 0.18]
    if len(normalized) == 3 and normalized == ["field", "value", "evidence"]:
        return [0.31, 0.45, 0.24]
    weights: list[float] = []
    for column in normalized:
        if any(token in column for token in ("delta", "score", "metric", "baseline", "model")):
            weights.append(0.16)
        elif any(token in column for token in ("evidence", "source", "provenance")):
            weights.append(0.24)
        elif any(token in column for token in ("value", "description", "summary")):
            weights.append(0.36)
        elif any(token in column for token in ("field", "label", "cohort", "panel")):
            weights.append(0.30)
        else:
            weights.append(0.24)
    total = sum(weights) or 1.0
    return [weight / total for weight in weights]


def _table_preview_wrap_widths(columns: list[str], weights: list[float]) -> list[int]:
    if not columns:
        return []
    normalized = [str(column or "").strip().lower() for column in columns]
    widths: list[int] = []
    total_chars = 84 if len(columns) <= 3 else 76
    for column, weight in zip(normalized, weights):
        width = max(8, int(total_chars * weight))
        if any(token in column for token in ("baseline", "model", "delta", "score")):
            width = min(max(width, 10), 14)
        elif "cohort" in column:
            width = min(max(width, 20), 26)
        elif "field" in column:
            width = min(max(width, 18), 24)
        elif "evidence" in column:
            width = min(max(width, 18), 26)
        elif "value" in column:
            width = min(max(width, 28), 40)
        widths.append(width)
    return widths


def _wrap_table_preview_text(value: str, *, width: int, max_lines: int) -> str:
    text = " ".join(str(value or "").strip().split())
    if not text:
        return ""
    if len(text) <= width:
        return text
    lines = wrap(
        text,
        width=max(4, width),
        break_long_words=False,
        break_on_hyphens=True,
    )
    if len(lines) <= max_lines:
        return "\n".join(lines)
    clipped = lines[:max_lines]
    clipped[-1] = _compact_table_preview_text(clipped[-1], max_chars=max(4, width))
    return "\n".join(clipped)


def _table_preview_row_line_counts(rows: list[list[str]]) -> list[int]:
    return [
        max((str(value or "").count("\n") + 1 for value in row), default=1)
        for row in rows
    ]


def _table_preview_header_labels(columns: list[str]) -> list[str]:
    labels = [_tabular_header_label(column_name) for column_name in columns]
    if len(labels) <= 4:
        return labels
    return [
        "\n".join(
            wrap(
                label,
                width=14,
                break_long_words=False,
                break_on_hyphens=True,
            )[:2]
        )
        or label
        for label in labels
    ]


def _style_size(config: dict[str, Any], key: str, fallback: float) -> float:
    try:
        return float(config.get(key, fallback))
    except (TypeError, ValueError):
        return fallback


def _embedded_title_text(spec: FigureSpec, config: dict[str, Any]) -> str:
    if not bool(config.get("embed_title", False)):
        return ""
    return str(spec.title or "").strip()


def _polish_axes(ax: Any) -> None:
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#909090")
    ax.spines["bottom"].set_color("#909090")


def _bar_group_step(labels: list[str]) -> float:
    if not labels:
        return 1.0
    longest_line = max(
        (
            max((len(part) for part in str(label or "").splitlines()), default=0)
            for label in labels
        ),
        default=0,
    )
    has_wrapped_labels = any("\n" in str(label or "") for label in labels)
    if len(labels) >= 4 and longest_line >= 15:
        return 1.52
    if len(labels) >= 4 and (has_wrapped_labels or longest_line >= 12):
        return 1.38
    if len(labels) >= 3 and longest_line >= 15:
        return 1.16
    return 1.0


def _annotation_text_kwargs(color: str = "#1f1f1f") -> dict[str, Any]:
    return {
        "color": color,
        "fontweight": "semibold",
        "bbox": {
            "boxstyle": "round,pad=0.14",
            "facecolor": "white",
            "edgecolor": "none",
            "alpha": 0.92,
        },
    }


def _readable_tick_fontsize(labels: list[str], base_size: float) -> float:
    longest_line = max(
        (
            max((len(part) for part in str(label or "").splitlines()), default=0)
            for label in labels
        ),
        default=0,
    )
    if len(labels) >= 4 and longest_line >= 15:
        return max(10.0, base_size - 1.2)
    if len(labels) >= 4 and longest_line >= 12:
        return max(10.2, base_size - 0.8)
    return base_size


def _humanize_delta_component_label(value: Any) -> str:
    normalized = str(value or "").strip().replace("_", " ")
    lowered = normalized.lower()
    replacements = {
        "local memory pair bias branch": "Memory vs backbone",
        "local memory branch": "Memory vs backbone",
        "multiscale window bank": "Multiscale vs single",
        "multiscale bank": "Multiscale vs single",
        "single scale reference": "Single scale",
    }
    if lowered in replacements:
        return replacements[lowered]
    return _compact_axis_label(normalized).replace("\n", " ")


def _horizontal_delta_row_label(row: dict[str, Any]) -> str:
    if not isinstance(row, dict):
        return "Metric"
    cohort = _compact_horizontal_delta_cohort_label(row.get("cohort", ""))
    component = _humanize_delta_component_label(
        row.get("component", "") or row.get("label", "")
    )
    if cohort and component:
        return f"{cohort}\n{component}"
    if component:
        return _compact_axis_label(component)
    return _compact_axis_label(row.get("label", "Metric"))


RendererFn = Callable[[FigureSpec, Path], None]
_RENDERER_REGISTRY: dict[str, RendererFn] = {}


def register_renderer(plot_kind: str, renderer: RendererFn) -> None:
    normalized_plot_kind = str(plot_kind or "").strip()
    if normalized_plot_kind:
        _RENDERER_REGISTRY[normalized_plot_kind] = renderer


def _spec_plot_kind(spec: FigureSpec) -> str:
    plot_kind, _, conflicts = resolve_visual_identity(
        plot_kind=str(getattr(spec, "plot_kind", "") or "").strip(),
        style_name=str(spec.style or "").strip(),
    )
    if conflicts:
        return ""
    return plot_kind


def _spec_style_name(spec: FigureSpec) -> str:
    _, style_name, conflicts = resolve_visual_identity(
        plot_kind=str(getattr(spec, "plot_kind", "") or "").strip(),
        style_name=str(spec.style or "").strip(),
    )
    if conflicts:
        return ""
    return style_name


def _normalized_spec_identity(spec: FigureSpec) -> tuple[str, str]:
    plot_kind = _spec_plot_kind(spec)
    style_name = _spec_style_name(spec)
    if plot_kind and not style_name:
        style_name = resolve_style_name("", plot_kind=plot_kind)
    return plot_kind, style_name


def _style_config_for_spec(spec: FigureSpec) -> dict[str, Any]:
    plot_kind, style_name = _normalized_spec_identity(spec)
    config = get_style_config(
        style_name,
        plot_kind=plot_kind,
    )
    payload = spec.payload if isinstance(spec.payload, dict) else {}
    style_overrides = (
        payload.get("style_overrides", {})
        if isinstance(payload.get("style_overrides", {}), dict)
        else {}
    )
    if style_overrides:
        config.update(style_overrides)
    return config


def _prepare_table_preview_context(
    *,
    figure_name: str,
    payload: dict[str, Any],
    columns: list[str],
) -> dict[str, Any]:
    rows = payload.get("rows", []) if isinstance(payload.get("rows", []), list) else []
    normalized_rows = _sorted_table_rows(rows, payload.get("sort_by"))
    uncertainty_map = _normalize_uncertainty_columns(payload.get("uncertainty_columns"))
    display_columns = _display_columns(columns, payload.get("uncertainty_columns")) or list(
        columns
    )
    best_lookup = _best_value_lookup(normalized_rows, payload.get("best_value_policy"))
    preview_rows: list[list[str]] = []
    best_mask: list[list[bool]] = []
    uncertainty_mask: list[bool] = []
    for column_name in display_columns:
        uncertainty_mask.append(bool(str(uncertainty_map.get(column_name, "") or "").strip()))
    for row in normalized_rows[:10]:
        if not isinstance(row, dict):
            continue
        preview_row: list[str] = []
        preview_best: list[bool] = []
        for column_name in display_columns:
            rendered = _table_cell_text(
                _table_cell_value(row, column_name),
                figure_name=figure_name,
                column_name=column_name,
                escape_for_latex=False,
            )
            uncertainty_column = str(uncertainty_map.get(column_name, "") or "").strip()
            if uncertainty_column:
                uncertainty_value = _table_cell_text(
                    _table_cell_value(row, uncertainty_column),
                    figure_name=figure_name,
                    column_name=uncertainty_column,
                    escape_for_latex=False,
                )
                if uncertainty_value != "--":
                    rendered = f"{rendered} ± {uncertainty_value}"
            preview_row.append(rendered)
            best_value = best_lookup.get(column_name)
            numeric_value = _parse_numeric_table_value(row.get(column_name, ""))
            preview_best.append(
                best_value is not None
                and numeric_value is not None
                and abs(numeric_value - best_value) <= 1e-12
            )
        preview_rows.append(preview_row)
        best_mask.append(preview_best)
    return {
        "display_columns": display_columns,
        "header_labels": _table_preview_header_labels(display_columns),
        "preview_rows": preview_rows,
        "best_mask": best_mask,
        "uncertainty_mask": uncertainty_mask,
        "footnotes": [
            str(item or "").strip()
            for item in (
                payload.get("footnotes", [])
                if isinstance(payload.get("footnotes", []), list)
                else []
            )
            if str(item or "").strip()
        ],
    }


def render_figure(spec: FigureSpec, output_dir: Path) -> Path:
    output_path = output_dir / spec.filename
    plot_kind, style_name = _normalized_spec_identity(spec)
    renderer = _RENDERER_REGISTRY.get(plot_kind)
    if renderer is None:
        raise ValueError(
            f"Unsupported scientific plotting plot_kind/style: {plot_kind or spec.plot_kind!s}/{style_name or spec.style!s}"
        )
    renderer(spec, output_path)
    return output_path


def _render_bar_grouped_hatch(spec: FigureSpec, output_path: Path) -> None:
    config = _style_config_for_spec(spec)
    if _spec_style_name(spec) == "bar_horizontal_delta":
        _render_bar_horizontal_delta(spec, output_path)
        return
    rows = spec.payload.get("rows", []) if isinstance(spec.payload, dict) else []
    labels = [
        _compact_axis_label(str(row.get("label", "metric")))
        for row in rows
        if isinstance(row, dict)
    ]
    values = [
        float(row.get("value", 0.0))
        for row in rows
        if isinstance(row, dict)
    ]
    colors = config.get("palette", ["#1f77b4"])
    if not _HAS_MATPLOTLIB:
        _render_pil_bar_chart(
            title=spec.title,
            labels=labels,
            values=values,
            output_path=output_path,
            y_label=str(spec.payload.get("y_label", "value")),
        )
        return
    fig, ax = plt.subplots(figsize=config.get("figure_size", (8.5, 4.8)))
    if not values:
        ax.axis("off")
        ax.text(0.5, 0.5, spec.title, ha="center", va="center", fontsize=13)
        _save(fig, output_path, dpi=int(config.get("dpi", 220)))
        return
    title_fontsize = _style_size(config, "title_fontsize", 13.0)
    axis_fontsize = _style_size(config, "axis_fontsize", 12.2)
    tick_fontsize = _readable_tick_fontsize(
        labels,
        _style_size(config, "tick_fontsize", 10.9),
    )
    annotation_fontsize = _style_size(config, "annotation_fontsize", 11.2)
    group_step = _bar_group_step(labels)
    positions = [index * group_step for index in range(len(labels))]
    bar_width = 0.62 if group_step <= 1.05 else 0.56
    bar_colors = [colors[index % len(colors)] for index in range(len(values))]
    bars = ax.bar(positions, values, width=bar_width, color=bar_colors, alpha=0.92)
    hatches = config.get("hatches", [""])
    for index, bar in enumerate(bars):
        bar.set_hatch(hatches[index % len(hatches)])
        bar.set_edgecolor("#444444")
        bar.set_linewidth(0.8)
    ax.set_xticks(positions)
    tick_labels = ax.set_xticklabels(labels, rotation=0, ha="center", fontsize=tick_fontsize)
    for tick_label in tick_labels:
        tick_label.set_linespacing(0.92)
    ax.tick_params(axis="y", labelsize=tick_fontsize)
    ax.tick_params(axis="x", pad=5)
    ax.set_ylabel(
        str(spec.payload.get("y_label", "value")),
        fontsize=axis_fontsize,
        labelpad=6,
    )
    embedded_title = _embedded_title_text(spec, config)
    if embedded_title:
        ax.set_title(embedded_title, fontsize=title_fontsize, pad=8)
    ax.grid(axis="y", alpha=0.16, linewidth=0.7)
    _polish_axes(ax)
    max_value = max(values) if values else 0.0
    y_upper = max_value * 1.18 if max_value > 0 else 1.0
    ax.set_ylim(0.0, y_upper)
    ax.set_xlim(min(positions) - bar_width * 0.85, max(positions) + bar_width * 0.85)
    for index, value in enumerate(values):
        ax.text(
            positions[index],
            value + max(y_upper * 0.015, 0.00002),
            _format_numeric_value(value),
            ha="center",
            va="bottom" if value >= 0 else "top",
            fontsize=annotation_fontsize,
            **_annotation_text_kwargs(),
        )
    _save(fig, output_path, dpi=int(config.get("dpi", 220)))


def _render_bar_horizontal_delta(spec: FigureSpec, output_path: Path) -> None:
    config = _style_config_for_spec(spec)
    payload = spec.payload if isinstance(spec.payload, dict) else {}
    rows = payload.get("rows", []) if isinstance(payload.get("rows", []), list) else []
    labels = [
        _horizontal_delta_row_label(row)
        for row in rows
        if isinstance(row, dict)
    ]
    values = [
        float(row.get("delta", row.get("value", 0.0)) or 0.0)
        for row in rows
        if isinstance(row, dict)
    ]
    if not _HAS_MATPLOTLIB:
        _render_pil_horizontal_delta_chart(
            title=spec.title,
            labels=labels,
            values=values,
            output_path=output_path,
            x_label=str(payload.get("y_label", "delta")),
        )
        return
    fig, ax = plt.subplots(figsize=config.get("figure_size", (6.8, 4.4)))
    if not values:
        ax.axis("off")
        ax.text(0.5, 0.5, spec.title, ha="center", va="center", fontsize=11)
        _save(fig, output_path, dpi=int(config.get("dpi", 220)))
        return
    axis_fontsize = _style_size(config, "axis_fontsize", 9.8)
    tick_fontsize = _style_size(config, "tick_fontsize", 8.4)
    annotation_fontsize = _style_size(config, "annotation_fontsize", 8.8)
    positive_color = str(config.get("positive_color", "#5B8C6B") or "#5B8C6B")
    negative_color = str(config.get("negative_color", "#C56A5A") or "#C56A5A")
    bar_colors = [positive_color if value >= 0 else negative_color for value in values]
    positions = list(range(len(labels)))
    bars = ax.barh(
        positions,
        values,
        height=0.62,
        color=bar_colors,
        edgecolor="#3f3f3f",
        linewidth=0.6,
        alpha=0.92,
    )
    ax.set_yticks(positions)
    tick_labels = ax.set_yticklabels(labels, fontsize=tick_fontsize)
    for tick_label in tick_labels:
        tick_label.set_linespacing(0.92)
    ax.invert_yaxis()
    max_abs = max(abs(value) for value in values) if values else 1.0
    axis_pad = max(max_abs * 0.48, 0.0016)
    lower = min(min(values), 0.0) - axis_pad
    upper = max(max(values), 0.0) + axis_pad
    ax.set_xlim(lower, upper)
    ax.axvline(
        0.0,
        color=str(config.get("zero_line_color", "#777777") or "#777777"),
        linewidth=0.8,
        alpha=0.8,
    )
    ax.set_xlabel(
        str(payload.get("y_label", "delta")),
        fontsize=axis_fontsize,
        labelpad=5,
    )
    ax.tick_params(axis="x", labelsize=tick_fontsize)
    ax.tick_params(axis="y", pad=3)
    ax.grid(axis="x", alpha=0.16, linewidth=0.65)
    _polish_axes(ax)
    label_pad = max(max_abs * 0.035, 0.00012)
    for bar, value in zip(bars, values):
        x = value + label_pad if value >= 0 else value - label_pad
        ax.text(
            x,
            bar.get_y() + bar.get_height() / 2,
            _format_signed_delta(value),
            ha="left" if value >= 0 else "right",
            va="center",
            fontsize=annotation_fontsize,
            **_annotation_text_kwargs("#202020"),
        )
    fig.subplots_adjust(left=0.46, right=0.94, top=0.96, bottom=0.20)
    _save(fig, output_path, dpi=int(config.get("dpi", 220)))


def _render_bar_paired_delta(spec: FigureSpec, output_path: Path) -> None:
    config = _style_config_for_spec(spec)
    rows = spec.payload.get("rows", []) if isinstance(spec.payload, dict) else []
    labels = [
        _compact_axis_label(str(row.get("label", "metric")))
        for row in rows
        if isinstance(row, dict)
    ]
    baseline_values = [
        float(row.get("baseline_value", 0.0))
        for row in rows
        if isinstance(row, dict)
    ]
    model_values = [
        float(row.get("model_value", 0.0))
        for row in rows
        if isinstance(row, dict)
    ]
    if not _HAS_MATPLOTLIB:
        _render_pil_paired_bar_chart(
            title=spec.title,
            labels=labels,
            baseline_values=baseline_values,
            model_values=model_values,
            deltas=[
                float(row.get("delta", 0.0) or 0.0)
                for row in rows
                if isinstance(row, dict)
            ],
            output_path=output_path,
            y_label=str(spec.payload.get("y_label", "metric value")),
        )
        return
    fig, ax = plt.subplots(figsize=config.get("figure_size", (8.5, 5.2)))
    if not rows:
        ax.axis("off")
        ax.text(0.5, 0.5, spec.title, ha="center", va="center", fontsize=13)
        _save(fig, output_path, dpi=int(config.get("dpi", 220)))
        return
    title_fontsize = _style_size(config, "title_fontsize", 13.0)
    axis_fontsize = _style_size(config, "axis_fontsize", 12.2)
    tick_fontsize = _readable_tick_fontsize(
        labels,
        _style_size(config, "tick_fontsize", 10.8),
    )
    annotation_fontsize = _style_size(config, "annotation_fontsize", 11.2)
    legend_fontsize = _style_size(config, "legend_fontsize", tick_fontsize)
    group_step = _bar_group_step(labels)
    width = 0.34 if group_step <= 1.05 else 0.31
    x_positions = [index * group_step for index in range(len(labels))]
    shifted_left = [x - width / 2 for x in x_positions]
    shifted_right = [x + width / 2 for x in x_positions]
    ax.bar(
        shifted_left,
        baseline_values,
        width=width,
        label="baseline",
        color=config.get("baseline_color", "#7f7f7f"),
        edgecolor="#4e4e4e",
        linewidth=0.5,
    )
    ax.bar(
        shifted_right,
        model_values,
        width=width,
        label="exported model",
        color=config.get("delta_positive_color", "#2ca02c"),
        edgecolor="#2c6c38",
        linewidth=0.5,
    )
    ax.set_xticks(x_positions)
    tick_labels = ax.set_xticklabels(labels, rotation=0, ha="center", fontsize=tick_fontsize)
    for tick_label in tick_labels:
        tick_label.set_linespacing(0.92)
    ax.tick_params(axis="y", labelsize=tick_fontsize)
    ax.tick_params(axis="x", pad=5)
    ax.set_ylabel(
        str(spec.payload.get("y_label", "metric value")),
        fontsize=axis_fontsize,
        labelpad=6,
    )
    embedded_title = _embedded_title_text(spec, config)
    if embedded_title:
        ax.set_title(embedded_title, fontsize=title_fontsize, pad=8)
    ax.grid(axis="y", alpha=0.16, linewidth=0.7)
    _polish_axes(ax)
    peak_value = max(baseline_values + model_values) if (baseline_values or model_values) else 0.0
    y_upper = peak_value * 1.18 if peak_value > 0 else 1.0
    ax.set_ylim(0.0, y_upper)
    ax.set_xlim(min(x_positions) - 0.55, max(x_positions) + 0.55)
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        delta_value = float(row.get("delta", 0.0) or 0.0)
        peak = max(baseline_values[index], model_values[index])
        ax.plot(
            [shifted_left[index], shifted_right[index]],
            [baseline_values[index], model_values[index]],
            color="#5f5f5f",
            linewidth=1.0,
            alpha=0.7,
        )
        ax.text(
            x_positions[index],
            peak + max(y_upper * 0.015, 0.00002),
            _format_signed_delta(delta_value),
            ha="center",
            va="bottom",
            fontsize=annotation_fontsize,
            **_annotation_text_kwargs(
                config.get("delta_positive_color", "#2ca02c")
                if delta_value >= 0
                else config.get("delta_negative_color", "#d62728")
            ),
        )
    ax.legend(frameon=False, fontsize=legend_fontsize)
    _save(fig, output_path, dpi=int(config.get("dpi", 220)))


def _render_table_text_card(spec: FigureSpec, output_path: Path) -> None:
    config = _style_config_for_spec(spec)
    payload = spec.payload if isinstance(spec.payload, dict) else {}
    rows = payload.get("rows", []) if isinstance(payload.get("rows", []), list) else []
    columns = payload.get("columns", []) if isinstance(payload.get("columns", []), list) else []
    if not columns and rows and isinstance(rows[0], dict):
        columns = [str(key or "").strip() for key in list(rows[0].keys())[:4] if str(key or "").strip()]
    preview_context = _prepare_table_preview_context(
        figure_name=output_path.name,
        payload=payload,
        columns=columns,
    )
    display_columns = preview_context["display_columns"]
    preview_rows = preview_context["preview_rows"]
    best_mask = preview_context["best_mask"]
    uncertainty_mask = preview_context["uncertainty_mask"]
    footnotes = preview_context["footnotes"]
    if not _HAS_MATPLOTLIB:
        lines: list[str] = []
        if display_columns:
            lines.append(" | ".join(str(label) for label in preview_context["header_labels"]))
        for row_values, row_best in list(zip(preview_rows, best_mask))[:14]:
            decorated = [
                f"*{value}*" if is_best else value
                for value, is_best in zip(row_values, row_best)
            ]
            lines.append(" | ".join(item for item in decorated if item))
        if footnotes:
            lines.append("Notes:")
            lines.extend(f"- {note}" for note in footnotes[:3])
        _render_pil_text_card(title="", lines=lines or ["No table rows available."], output_path=output_path)
        if rows:
            _write_table_sidecar_assets(
                output_path=output_path,
                rows=rows,
                columns=columns,
                payload=payload,
            )
        return
    figure_size = tuple(config.get("figure_size", (6.4, 3.6)))
    if "appendix_repro_table" in output_path.name:
        figure_size = (9.4, 6.2)
    elif "key_result_table" in output_path.name:
        figure_size = (7.2, 3.8)
    fig, ax = plt.subplots(figsize=figure_size)
    ax.axis("off")
    if not rows:
        ax.text(
            0.5,
            0.5,
            "No table rows available.",
            ha="center",
            va="center",
            fontsize=10.5,
            color="#4f4f4f",
        )
        _save(fig, output_path, dpi=int(config.get("dpi", 220)))
        return
    column_widths = _table_preview_column_weights(display_columns)
    wrap_widths = _table_preview_wrap_widths(display_columns, column_widths)
    max_lines = 3 if "appendix_repro_table" in output_path.name else 2
    cell_rows = [
        [
            _wrap_table_preview_text(
                value,
                width=wrap_widths[column_index] if column_index < len(wrap_widths) else 18,
                max_lines=max_lines,
            )
            for column_index, value in enumerate(row)
        ]
        for row in preview_rows
    ]
    row_line_counts = _table_preview_row_line_counts(cell_rows)
    table_bbox = [0.01, 0.14, 0.98, 0.82] if footnotes else [0.01, 0.07, 0.98, 0.86]
    table = ax.table(
        cellText=cell_rows,
        colLabels=preview_context["header_labels"],
        loc="upper center",
        cellLoc="left",
        colLoc="left",
        bbox=table_bbox,
        colWidths=column_widths or None,
    )
    table.auto_set_font_size(False)
    longest_row_lines = max(row_line_counts, default=1)
    if "appendix_repro_table" in output_path.name:
        font_size = 6.9 if longest_row_lines <= 2 else 6.3
    elif "key_result_table" in output_path.name:
        font_size = 8.2
    else:
        font_size = 9.0 if len(display_columns) <= 4 else 7.1
    table.set_fontsize(font_size)
    table.scale(1.0, 1.0)
    total_line_units = 1.15 + sum(
        max(1.0, 1.22 * count if count > 1 else 1.0)
        for count in row_line_counts
    )
    header_height = table_bbox[3] * 1.15 / total_line_units
    for column_index in range(len(display_columns)):
        header_cell = table[(0, column_index)]
        header_cell.set_facecolor("#ffffff")
        header_cell.set_edgecolor("#1f1f1f")
        header_cell.set_linewidth(0.9)
        header_cell.visible_edges = "BT"
        header_cell.PAD = 0.035
        header_cell.set_height(header_height)
        header_cell.get_text().set_fontweight("semibold")
        header_cell.get_text().set_wrap(True)
        if uncertainty_mask[column_index]:
            header_cell.get_text().set_color("#1f4f82")
    for row_index, row_values in enumerate(cell_rows, start=1):
        line_count = row_line_counts[row_index - 1]
        row_units = max(1.0, 1.22 * line_count if line_count > 1 else 1.0)
        row_height = table_bbox[3] * row_units / total_line_units
        for column_index, _ in enumerate(row_values):
            cell = table[(row_index, column_index)]
            is_best = bool(best_mask[row_index - 1][column_index])
            is_uncertainty = bool(uncertainty_mask[column_index])
            cell.set_facecolor("#ffffff")
            cell.set_edgecolor("#d8d8d8")
            cell.set_linewidth(0.45)
            cell.visible_edges = "B"
            cell.PAD = 0.035
            cell.set_height(row_height)
            cell.get_text().set_wrap(True)
            cell.get_text().set_linespacing(1.02)
            if row_index == len(cell_rows):
                cell.set_edgecolor("#1f1f1f")
                cell.set_linewidth(0.85)
            if is_best:
                cell.get_text().set_fontweight("semibold")
            if is_uncertainty:
                cell.get_text().set_color("#163d66")
    if footnotes:
        ax.text(
            0.01,
            0.04,
            "Notes: " + " ".join(footnotes[:3]),
            fontsize=7.8,
            color="#4f4f4f",
            transform=ax.transAxes,
            va="bottom",
            ha="left",
            wrap=True,
        )
    _save(fig, output_path, dpi=int(config.get("dpi", 220)))
    _write_table_sidecar_assets(
        output_path=output_path,
        rows=rows,
        columns=columns,
        payload=payload,
    )


def _scatter_points(payload: dict[str, Any]) -> list[dict[str, Any]]:
    raw_points = (
        payload.get("points", [])
        if isinstance(payload.get("points", []), list)
        else payload.get("rows", [])
        if isinstance(payload.get("rows", []), list)
        else []
    )
    points: list[dict[str, Any]] = []
    for point in raw_points:
        if not isinstance(point, dict):
            continue
        x_value = point.get("x", point.get("baseline_value", point.get("predicted_probability", "")))
        y_value = point.get("y", point.get("model_value", point.get("observed_frequency", "")))
        try:
            x_float = float(x_value)
            y_float = float(y_value)
        except (TypeError, ValueError):
            continue
        points.append(
            {
                "x": x_float,
                "y": y_float,
                "label": str(point.get("label", point.get("cohort", "")) or "").strip(),
            }
        )
    return points


def _render_scatter_identity(spec: FigureSpec, output_path: Path) -> None:
    config = _style_config_for_spec(spec)
    payload = spec.payload if isinstance(spec.payload, dict) else {}
    points = _scatter_points(payload)
    if not _HAS_MATPLOTLIB:
        _render_pil_text_card(
            title=spec.title,
            lines=[
                f"{point['label'] or 'point'}: x={point['x']:.3f}, y={point['y']:.3f}"
                for point in points[:14]
            ]
            or [spec.title],
            output_path=output_path,
        )
        return
    fig, ax = plt.subplots(figsize=config.get("figure_size", (5.2, 4.0)))
    if not points:
        ax.axis("off")
        ax.text(0.5, 0.5, spec.title, ha="center", va="center", fontsize=13)
        _save(fig, output_path, dpi=int(config.get("dpi", 220)))
        return
    x_values = [point["x"] for point in points]
    y_values = [point["y"] for point in points]
    point_color = config.get("point_color", "#1f77b4")
    ax.scatter(
        x_values,
        y_values,
        color=point_color,
        alpha=float(config.get("point_alpha", 0.9)),
        s=44,
        edgecolors="#2b2b2b",
        linewidths=0.4,
    )
    min_axis = min(x_values + y_values)
    max_axis = max(x_values + y_values)
    padding = max((max_axis - min_axis) * 0.08, 0.02)
    ax.plot(
        [min_axis - padding, max_axis + padding],
        [min_axis - padding, max_axis + padding],
        linestyle="--",
        color=config.get("identity_line_color", "#777777"),
        linewidth=1.0,
        alpha=0.8,
    )
    for point in points[:8]:
        if point["label"]:
            ax.text(
                point["x"] + padding * 0.08,
                point["y"] + padding * 0.08,
                point["label"],
                fontsize=_style_size(config, "annotation_fontsize", 8.6),
                color="#2b2b2b",
            )
    ax.set_xlabel(str(payload.get("x_label", "baseline value")), fontsize=_style_size(config, "axis_fontsize", 10.8))
    ax.set_ylabel(str(payload.get("y_label", "model value")), fontsize=_style_size(config, "axis_fontsize", 10.8))
    embedded_title = _embedded_title_text(spec, config)
    if embedded_title:
        ax.set_title(embedded_title, fontsize=_style_size(config, "title_fontsize", 12.4), pad=8)
    ax.tick_params(axis="both", labelsize=_style_size(config, "tick_fontsize", 9.4))
    ax.grid(alpha=0.16, linewidth=0.7)
    _polish_axes(ax)
    ax.set_xlim(min_axis - padding, max_axis + padding)
    ax.set_ylim(min_axis - padding, max_axis + padding)
    _save(fig, output_path, dpi=int(config.get("dpi", 220)))


def _heatmap_cells(payload: dict[str, Any]) -> tuple[list[str], list[str], list[list[float | None]]]:
    matrix_payload = payload.get("matrix", {})
    if isinstance(matrix_payload, dict):
        values = matrix_payload.get("values", [])
        x_labels = matrix_payload.get("x_labels", [])
        y_labels = matrix_payload.get("y_labels", [])
        if (
            isinstance(values, list)
            and values
            and all(isinstance(row, list) for row in values)
            and isinstance(x_labels, list)
            and isinstance(y_labels, list)
        ):
            return (
                [str(item or "").strip() for item in x_labels],
                [str(item or "").strip() for item in y_labels],
                values,
            )
    rows = payload.get("rows", []) if isinstance(payload.get("rows", []), list) else []
    x_labels: list[str] = []
    y_labels: list[str] = []
    value_map: dict[tuple[str, str], float] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        x_label = str(
            row.get("x", row.get("column", row.get("comparison", row.get("label", "")))) or ""
        ).strip()
        y_label = str(
            row.get("y", row.get("row", row.get("component", row.get("cohort", "")))) or ""
        ).strip()
        value = row.get("value", row.get("delta", row.get("model_value", "")))
        try:
            numeric_value = float(value)
        except (TypeError, ValueError):
            continue
        if x_label and x_label not in x_labels:
            x_labels.append(x_label)
        if y_label and y_label not in y_labels:
            y_labels.append(y_label)
        if x_label and y_label:
            value_map[(y_label, x_label)] = numeric_value
    matrix: list[list[float | None]] = []
    for y_label in y_labels:
        matrix.append([value_map.get((y_label, x_label)) for x_label in x_labels])
    return x_labels, y_labels, matrix


def _render_heatmap_matrix(spec: FigureSpec, output_path: Path) -> None:
    config = _style_config_for_spec(spec)
    payload = spec.payload if isinstance(spec.payload, dict) else {}
    x_labels, y_labels, matrix = _heatmap_cells(payload)
    if not _HAS_MATPLOTLIB:
        _render_pil_text_card(
            title=spec.title,
            lines=[
                f"{y_label}: "
                + ", ".join(
                    f"{x_label}={value:.3f}" for x_label, value in zip(x_labels, row_values) if value is not None
                )
                for y_label, row_values in list(zip(y_labels, matrix))[:12]
            ]
            or [spec.title],
            output_path=output_path,
        )
        return
    fig, ax = plt.subplots(figsize=config.get("figure_size", (5.8, 4.2)))
    if not matrix or not x_labels or not y_labels:
        ax.axis("off")
        ax.text(0.5, 0.5, spec.title, ha="center", va="center", fontsize=13)
        _save(fig, output_path, dpi=int(config.get("dpi", 220)))
        return
    matrix_values = [
        [float(value) if value is not None else float("nan") for value in row_values]
        for row_values in matrix
    ]
    image = ax.imshow(matrix_values, cmap=config.get("cmap", "YlGnBu"), aspect="auto")
    ax.set_xticks(range(len(x_labels)))
    ax.set_yticks(range(len(y_labels)))
    ax.set_xticklabels(x_labels, fontsize=_style_size(config, "tick_fontsize", 9.4), rotation=25, ha="right")
    ax.set_yticklabels(y_labels, fontsize=_style_size(config, "tick_fontsize", 9.4))
    embedded_title = _embedded_title_text(spec, config)
    if embedded_title:
        ax.set_title(embedded_title, fontsize=_style_size(config, "title_fontsize", 12.4), pad=8)
    ax.set_xlabel(str(payload.get("x_label", "column")), fontsize=_style_size(config, "axis_fontsize", 10.6))
    ax.set_ylabel(str(payload.get("y_label", "row")), fontsize=_style_size(config, "axis_fontsize", 10.6))
    for y_index, row_values in enumerate(matrix):
        for x_index, value in enumerate(row_values):
            if value is None:
                continue
            ax.text(
                x_index,
                y_index,
                f"{float(value):.2f}",
                ha="center",
                va="center",
                fontsize=_style_size(config, "annotation_fontsize", 8.8),
                color="#17324d",
            )
    fig.colorbar(image, ax=ax, fraction=0.046, pad=0.04)
    _save(fig, output_path, dpi=int(config.get("dpi", 220)))


def _calibration_points(payload: dict[str, Any]) -> list[dict[str, Any]]:
    raw_points = (
        payload.get("points", [])
        if isinstance(payload.get("points", []), list)
        else payload.get("rows", [])
        if isinstance(payload.get("rows", []), list)
        else []
    )
    points: list[dict[str, Any]] = []
    for point in raw_points:
        if not isinstance(point, dict):
            continue
        x_value = point.get(
            "predicted_probability",
            point.get("x", point.get("baseline_value", "")),
        )
        y_value = point.get(
            "observed_frequency",
            point.get("y", point.get("model_value", "")),
        )
        try:
            x_float = float(x_value)
            y_float = float(y_value)
        except (TypeError, ValueError):
            continue
        points.append({"x": x_float, "y": y_float})
    points.sort(key=lambda item: item["x"])
    return points


def _render_calibration_curve(spec: FigureSpec, output_path: Path) -> None:
    config = _style_config_for_spec(spec)
    payload = spec.payload if isinstance(spec.payload, dict) else {}
    points = _calibration_points(payload)
    if not _HAS_MATPLOTLIB:
        _render_pil_text_card(
            title=spec.title,
            lines=[f"bin {idx + 1}: predicted={point['x']:.3f}, observed={point['y']:.3f}" for idx, point in enumerate(points[:14])] or [spec.title],
            output_path=output_path,
        )
        return
    fig, ax = plt.subplots(figsize=config.get("figure_size", (5.4, 4.0)))
    if not points:
        ax.axis("off")
        ax.text(0.5, 0.5, spec.title, ha="center", va="center", fontsize=13)
        _save(fig, output_path, dpi=int(config.get("dpi", 220)))
        return
    x_values = [point["x"] for point in points]
    y_values = [point["y"] for point in points]
    ax.plot(
        x_values,
        y_values,
        color=config.get("curve_color", "#1f77b4"),
        alpha=float(config.get("curve_alpha", 0.95)),
        linewidth=2.0,
        marker="o",
        markersize=5.0,
    )
    ax.plot(
        [0.0, 1.0],
        [0.0, 1.0],
        linestyle="--",
        color=config.get("reference_line_color", "#777777"),
        linewidth=1.0,
        alpha=0.8,
    )
    ax.set_xlim(0.0, 1.0)
    ax.set_ylim(0.0, 1.0)
    ax.set_xlabel(str(payload.get("x_label", "predicted probability")), fontsize=_style_size(config, "axis_fontsize", 10.8))
    ax.set_ylabel(str(payload.get("y_label", "observed frequency")), fontsize=_style_size(config, "axis_fontsize", 10.8))
    embedded_title = _embedded_title_text(spec, config)
    if embedded_title:
        ax.set_title(embedded_title, fontsize=_style_size(config, "title_fontsize", 12.4), pad=8)
    ax.tick_params(axis="both", labelsize=_style_size(config, "tick_fontsize", 9.4))
    ax.grid(alpha=0.16, linewidth=0.7)
    _polish_axes(ax)
    _save(fig, output_path, dpi=int(config.get("dpi", 220)))


def _write_table_sidecar_assets(
    *,
    output_path: Path,
    rows: list[dict[str, Any]],
    columns: list[str],
    payload: dict[str, Any] | None = None,
) -> None:
    selected_columns = [
        str(column or "").strip() for column in columns if str(column or "").strip()
    ]
    if not selected_columns and rows and isinstance(rows[0], dict):
        selected_columns = [str(key or "").strip() for key in list(rows[0].keys())[:4] if str(key or "").strip()]
    if not selected_columns:
        return
    table_payload = payload if isinstance(payload, dict) else {}
    write_table_sidecar_assets(
        output_path=output_path,
        rows=[row for row in rows if isinstance(row, dict)],
        columns=selected_columns,
        sort_by=table_payload.get("sort_by"),
        best_value_policy=table_payload.get("best_value_policy"),
        footnotes=table_payload.get("footnotes"),
        appendix_longtable=bool(table_payload.get("appendix_longtable", False)),
        uncertainty_columns=table_payload.get("uncertainty_columns"),
    )


def _render_process_text_card(spec: FigureSpec, output_path: Path) -> None:
    config = _style_config_for_spec(spec)
    payload = spec.payload if isinstance(spec.payload, dict) else {}
    rows = payload.get("rows", []) if isinstance(payload.get("rows", []), list) else []
    lines = []
    for row in rows[:10]:
        if not isinstance(row, dict):
            continue
        step = str(row.get("step", "") or "").strip()
        description = str(row.get("description", "") or "").strip()
        evidence = str(row.get("evidence", "") or "").strip()
        line = step
        if description:
            line = f"{line}: {description}" if line else description
        if evidence:
            line = f"{line} [{evidence}]" if line else evidence
        if line:
            lines.append(line)
    if not _HAS_MATPLOTLIB:
        _render_pil_text_card(title=spec.title, lines=lines or [spec.title], output_path=output_path)
        return
    fig, ax = plt.subplots(figsize=config.get("figure_size", (6.8, 3.5)))
    ax.axis("off")
    if not rows:
        ax.text(0.03, 0.9, spec.title, fontsize=11.5, fontweight="bold", va="top")
        _save(fig, output_path, dpi=int(config.get("dpi", 220)))
        return
    cell_rows = []
    for row in rows[:10]:
        if not isinstance(row, dict):
            continue
        cell_rows.append(
            [
                str(row.get("step", "") or "").strip(),
                str(row.get("description", "") or "").strip(),
                str(row.get("evidence", "") or "").strip(),
            ]
        )
    table = ax.table(
        cellText=cell_rows,
        colLabels=["step", "description", "evidence"],
        loc="upper center",
        cellLoc="left",
        colLoc="left",
        bbox=[0.01, 0.08, 0.98, 0.84],
    )
    table.auto_set_font_size(False)
    table.set_fontsize(8.8)
    table.scale(1.0, 1.24)
    ax.set_title(spec.title, fontsize=11.5, pad=8)
    _save(fig, output_path, dpi=int(config.get("dpi", 220)))


def _render_line_loss_with_inset(spec: FigureSpec, output_path: Path) -> None:
    config = _style_config_for_spec(spec)
    rows = spec.payload.get("rows", []) if isinstance(spec.payload, dict) else []
    x_values = [
        float(row.get("step", index))
        for index, row in enumerate(rows)
        if isinstance(row, dict)
    ]
    y_values = [
        float(row.get("loss", row.get("value", 0.0)))
        for row in rows
        if isinstance(row, dict)
    ]
    if not _HAS_MATPLOTLIB:
        _render_pil_line_chart(
            title=spec.title,
            x_labels=[
                str(row.get("label", row.get("stage_name", index)))
                for index, row in enumerate(rows)
                if isinstance(row, dict)
            ],
            y_values=y_values,
            output_path=output_path,
            y_label=str(spec.payload.get("y_label", "loss")),
        )
        return
    fig, ax = plt.subplots(figsize=config.get("figure_size", (8.5, 5.0)))
    if not rows:
        ax.axis("off")
        ax.text(0.5, 0.5, spec.title, ha="center", va="center", fontsize=13)
        _save(fig, output_path, dpi=int(config.get("dpi", 220)))
        return
    title_fontsize = _style_size(config, "title_fontsize", 11.5)
    axis_fontsize = _style_size(config, "axis_fontsize", 9.8)
    tick_fontsize = _style_size(config, "tick_fontsize", 8.0)
    inset_title_fontsize = _style_size(config, "inset_title_fontsize", 8.0)
    inset_tick_fontsize = _style_size(config, "inset_tick_fontsize", 7.0)
    ax.plot(
        x_values,
        y_values,
        color=config.get("line_color", "#1f77b4"),
        alpha=float(config.get("line_alpha", 0.95)),
        linewidth=2.0,
    )
    ax.scatter(x_values, y_values, color=config.get("line_color", "#1f77b4"), s=28)
    ax.set_xlabel(str(spec.payload.get("x_label", "step")), fontsize=axis_fontsize)
    ax.set_ylabel(str(spec.payload.get("y_label", "loss")), fontsize=axis_fontsize)
    embedded_title = _embedded_title_text(spec, config)
    if embedded_title:
        ax.set_title(embedded_title, fontsize=title_fontsize, pad=8)
    ax.tick_params(axis="both", labelsize=tick_fontsize)
    ax.grid(alpha=0.16, linewidth=0.7)
    _polish_axes(ax)
    if len(x_values) >= 4:
        inset = ax.inset_axes([0.6, 0.46, 0.31, 0.33])
        zoom_x = x_values[-3:]
        zoom_y = y_values[-3:]
        inset.plot(
            zoom_x,
            zoom_y,
            color=config.get("line_color", "#1f77b4"),
            linewidth=1.5,
        )
        inset.scatter(zoom_x, zoom_y, color=config.get("line_color", "#1f77b4"), s=16)
        inset.set_title("late steps", fontsize=inset_title_fontsize, pad=4)
        inset.tick_params(labelsize=inset_tick_fontsize)
        inset.grid(alpha=0.15, linewidth=0.6)
    _save(fig, output_path, dpi=int(config.get("dpi", 220)))


def _save(fig: plt.Figure, output_path: Path, dpi: int = 220) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(output_path, dpi=dpi, bbox_inches="tight")
    plt.close(fig)


def _render_pil_bar_chart(
    *,
    title: str,
    labels: list[str],
    values: list[float],
    output_path: Path,
    y_label: str,
    empty_message: str | None = None,
) -> None:
    image, draw = _new_canvas()
    if not values:
        _draw_text_block(draw, title, [empty_message or title])
        _save_pil(image, output_path)
        return
    left, top, right, bottom = 120, 110, 1160, 620
    max_value = max(abs(value) for value in values) or 1.0
    zero_x = left + (right - left) * 0.15
    draw.line((zero_x, top, zero_x, bottom), fill=(90, 90, 90), width=2)
    spacing = max(32, int((bottom - top) / max(1, len(values))))
    for index, (label, value) in enumerate(zip(labels, values)):
        y = top + index * spacing + 10
        bar_width = int((abs(value) / max_value) * (right - zero_x - 40))
        fill = (38, 112, 173) if value >= 0 else (187, 54, 49)
        draw.rectangle((zero_x, y, zero_x + bar_width, y + 20), fill=fill)
        draw.text((18, y), str(label)[:26], fill=(20, 20, 20))
        draw.text((zero_x + bar_width + 12, y), f"{value:.3f}", fill=(20, 20, 20))
    draw.text((left, 28), title, fill=(0, 0, 0))
    draw.text((left, 70), y_label, fill=(70, 70, 70))
    _save_pil(image, output_path)


def _render_pil_horizontal_delta_chart(
    *,
    title: str,
    labels: list[str],
    values: list[float],
    output_path: Path,
    x_label: str,
    empty_message: str | None = None,
) -> None:
    image, draw = _new_canvas((900, 660))
    if not values:
        _draw_text_block(draw, title, [empty_message or title])
        _save_pil(image, output_path)
        return
    label_font = _pil_font(24)
    value_font = _pil_font(22)
    axis_font = _pil_font(21)
    tick_font = _pil_font(18)
    left, top, right, bottom = 282, 44, 838, 584
    plot_width = right - left
    max_abs = max(abs(value) for value in values) or 1.0
    zero_x = left + plot_width // 2
    draw.line((zero_x, top, zero_x, bottom), fill=(105, 105, 105), width=2)
    draw.line((left, bottom + 10, right, bottom + 10), fill=(190, 190, 190), width=1)
    slot_height = max(56, int((bottom - top) / max(1, len(values))))
    bar_height = min(42, max(30, int(slot_height * 0.46)))
    for index, (label, value) in enumerate(zip(labels, values)):
        y_center = top + index * slot_height + slot_height // 2
        y0 = y_center - bar_height // 2
        y1 = y_center + bar_height // 2
        bar_len = int((abs(value) / max_abs) * (plot_width * 0.42))
        fill = (91, 140, 107) if value >= 0 else (197, 106, 90)
        if value >= 0:
            box = (zero_x, y0, zero_x + bar_len, y1)
            text_x = min(right - 92, zero_x + bar_len + 10)
        else:
            box = (zero_x - bar_len, y0, zero_x, y1)
            text_x = max(left + 4, zero_x - bar_len - 84)
        draw.rectangle(box, fill=fill)
        label_lines = []
        for line in str(label).splitlines() or [str(label)]:
            label_lines.extend(
                wrap(str(line), width=21, break_long_words=False, break_on_hyphens=True)
                or [str(line)]
            )
        label_lines = label_lines[:2]
        label_y = y_center - (len(label_lines) * 25) // 2
        for line_offset, line in enumerate(label_lines):
            draw.text(
                (18, label_y + line_offset * 25),
                line[:30],
                fill=(20, 20, 20),
                font=label_font,
            )
        draw.text(
            (text_x, y_center - 13),
            _format_signed_delta(value),
            fill=(20, 20, 20),
            font=value_font,
        )
    negative_tick = _format_signed_delta(-max_abs)
    positive_tick = _format_signed_delta(max_abs)
    draw.text((left, bottom + 18), negative_tick, fill=(70, 70, 70), font=tick_font)
    draw.text((zero_x - 12, bottom + 18), "0", fill=(70, 70, 70), font=tick_font)
    positive_width = _pil_text_width(draw, positive_tick, positive_tick, font=tick_font)
    draw.text(
        (right - positive_width, bottom + 18),
        positive_tick,
        fill=(70, 70, 70),
        font=tick_font,
    )
    axis_label = str(x_label or "delta")[:80]
    axis_width = _pil_text_width(draw, axis_label, axis_label, font=axis_font)
    draw.text(
        (left + (plot_width - axis_width) // 2, bottom + 48),
        axis_label,
        fill=(50, 50, 50),
        font=axis_font,
    )
    _save_pil(image, output_path)


def _render_pil_paired_bar_chart(
    *,
    title: str,
    labels: list[str],
    baseline_values: list[float],
    model_values: list[float],
    deltas: list[float],
    output_path: Path,
    y_label: str,
    empty_message: str | None = None,
) -> None:
    image, draw = _new_canvas()
    if not labels:
        _draw_text_block(draw, title, [empty_message or title])
        _save_pil(image, output_path)
        return
    left, top, right, bottom = 120, 130, 1160, 620
    baseline_color = (127, 127, 127)
    model_color = (44, 160, 44)
    max_value = max(baseline_values + model_values) or 1.0
    slot_width = max(80, int((right - left) / max(1, len(labels))))
    for index, label in enumerate(labels):
        slot_left = left + index * slot_width
        base_height = int((baseline_values[index] / max_value) * (bottom - top - 50))
        model_height = int((model_values[index] / max_value) * (bottom - top - 50))
        baseline_box = (slot_left + 8, bottom - base_height, slot_left + 26, bottom)
        model_box = (slot_left + 34, bottom - model_height, slot_left + 52, bottom)
        draw.rectangle(baseline_box, fill=baseline_color)
        draw.rectangle(model_box, fill=model_color)
        draw.text((slot_left, bottom + 6), str(label)[:14], fill=(20, 20, 20))
        if index < len(deltas):
            draw.text(
                (slot_left, top - 24),
                _format_signed_delta(deltas[index]),
                fill=(20, 20, 20),
            )
    draw.text((left, 28), title, fill=(0, 0, 0))
    draw.text((left, 70), y_label, fill=(70, 70, 70))
    draw.text((left, 92), "gray=baseline, green=model", fill=(70, 70, 70))
    _save_pil(image, output_path)


def _render_pil_line_chart(
    *,
    title: str,
    x_labels: list[str],
    y_values: list[float],
    output_path: Path,
    y_label: str,
) -> None:
    image, draw = _new_canvas()
    if not y_values:
        _draw_text_block(draw, title, [title])
        _save_pil(image, output_path)
        return
    left, top, right, bottom = 120, 120, 1160, 620
    min_value = min(y_values)
    max_value = max(y_values)
    spread = max(max_value - min_value, 1e-6)
    step_width = (right - left) / max(1, len(y_values) - 1)
    points: list[tuple[int, int]] = []
    for index, value in enumerate(y_values):
        x = int(left + index * step_width)
        y = int(bottom - ((value - min_value) / spread) * (bottom - top - 20))
        points.append((x, y))
        label = x_labels[index] if index < len(x_labels) else str(index)
        draw.text((x - 24, bottom + 6), str(label)[:12], fill=(20, 20, 20))
    if len(points) >= 2:
        draw.line(points, fill=(31, 119, 180), width=3)
    for point, value in zip(points, y_values):
        draw.ellipse((point[0] - 4, point[1] - 4, point[0] + 4, point[1] + 4), fill=(31, 119, 180))
        draw.text((point[0] + 8, point[1] - 8), f"{value:.3f}", fill=(20, 20, 20))
    draw.text((left, 28), title, fill=(0, 0, 0))
    draw.text((left, 70), y_label, fill=(70, 70, 70))
    _save_pil(image, output_path)


def _render_pil_text_card(*, title: str, lines: list[str], output_path: Path) -> None:
    image, draw = _new_canvas()
    _draw_text_block(draw, title, lines)
    _save_pil(image, output_path)


def _new_canvas(size: tuple[int, int] = (1280, 720)):
    from PIL import Image, ImageDraw

    image = Image.new("RGB", size, color=(255, 255, 255))
    draw = ImageDraw.Draw(image)
    return image, draw


def _pil_font(size: int, *, bold: bool = False) -> Any:
    from PIL import ImageFont

    candidates = (
        ["DejaVuSans-Bold.ttf", "arialbd.ttf", "calibrib.ttf"]
        if bold
        else ["DejaVuSans.ttf", "arial.ttf", "calibri.ttf"]
    )
    for font_name in candidates:
        try:
            return ImageFont.truetype(font_name, size=size)
        except OSError:
            continue
    return ImageFont.load_default()


def _pil_text_width(draw: Any, text: str, fallback: str, *, font: Any) -> int:
    try:
        bbox = draw.textbbox((0, 0), text, font=font)
        return max(0, int(bbox[2] - bbox[0]))
    except Exception:
        return len(fallback) * 8


def _draw_text_block(draw: Any, title: str, lines: list[str]) -> None:
    title_font = _pil_font(26, bold=True)
    text_font = _pil_font(20)
    small_font = _pil_font(17)
    y_offset = 36
    if str(title or "").strip():
        draw.text((40, y_offset), str(title)[:120], fill=(0, 0, 0), font=title_font)
        y_offset += 48
    for raw_line in lines[:18]:
        wrapped_lines = wrap(
            str(raw_line or ""),
            width=92,
            break_long_words=False,
            break_on_hyphens=True,
        ) or [str(raw_line or "")]
        for line in wrapped_lines[:2]:
            draw.text((40, y_offset), line, fill=(20, 20, 20), font=text_font)
            y_offset += 30
        if len(wrapped_lines) > 2:
            draw.text((40, y_offset), "...", fill=(70, 70, 70), font=small_font)
            y_offset += 24
        y_offset += 10
        if y_offset >= 660:
            break


def _save_pil(image: Any, output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if output_path.suffix.lower() == ".pdf":
        from PIL import JpegImagePlugin, PdfImagePlugin  # noqa: F401

    image.save(output_path)


register_renderer("grouped_bar", _render_bar_grouped_hatch)
register_renderer("paired_bar", _render_bar_paired_delta)
register_renderer("training_curve", _render_line_loss_with_inset)
register_renderer("table", _render_table_text_card)
register_renderer("flowchart", _render_process_text_card)
register_renderer("heatmap", _render_heatmap_matrix)
register_renderer("scatter", _render_scatter_identity)
register_renderer("calibration", _render_calibration_curve)
