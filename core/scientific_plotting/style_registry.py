from __future__ import annotations

from typing import Any


_PLOT_KIND_STYLE_CONFIGS: dict[str, dict[str, Any]] = {
    "grouped_bar": {
        "default_style": "bar_grouped_hatch",
        "styles": {
            "bar_grouped_hatch": {
                "figure_size": (4.55, 3.55),
                "dpi": 260,
                "palette": ["#5b5b5b", "#2f8f46", "#1f5aa6"],
                "hatches": ["//", "", "\\\\"],
                "embed_title": False,
                "title_fontsize": 13.0,
                "axis_fontsize": 12.6,
                "tick_fontsize": 11.2,
                "annotation_fontsize": 11.6,
            },
            "bar_horizontal_delta": {
                "figure_size": (6.8, 4.4),
                "dpi": 260,
                "positive_color": "#5B8C6B",
                "negative_color": "#C56A5A",
                "zero_line_color": "#777777",
                "embed_title": False,
                "title_fontsize": 0.0,
                "axis_fontsize": 9.8,
                "tick_fontsize": 8.4,
                "annotation_fontsize": 8.8,
            },
        },
    },
    "paired_bar": {
        "default_style": "bar_paired_delta",
        "styles": {
            "bar_paired_delta": {
                "figure_size": (4.65, 3.6),
                "dpi": 260,
                "baseline_color": "#6a6a6a",
                "delta_positive_color": "#2f8f46",
                "delta_negative_color": "#d62728",
                "embed_title": False,
                "title_fontsize": 13.0,
                "axis_fontsize": 12.4,
                "tick_fontsize": 11.1,
                "annotation_fontsize": 11.5,
                "legend_fontsize": 10.8,
            },
        },
    },
    "training_curve": {
        "default_style": "line_loss_with_inset",
        "styles": {
            "line_loss_with_inset": {
                "figure_size": (6.35, 3.35),
                "dpi": 260,
                "line_color": "#1f77b4",
                "line_alpha": 0.95,
                "embed_title": False,
                "title_fontsize": 11.5,
                "axis_fontsize": 10.2,
                "tick_fontsize": 8.6,
                "annotation_fontsize": 8.0,
                "inset_title_fontsize": 8.4,
                "inset_tick_fontsize": 7.6,
            },
        },
    },
    "table": {
        "default_style": "table_text_card",
        "styles": {
            "table_text_card": {
                "figure_size": (6.4, 3.6),
                "dpi": 260,
            },
        },
    },
    "flowchart": {
        "default_style": "process_text_card",
        "styles": {
            "process_text_card": {
                "figure_size": (6.8, 3.5),
                "dpi": 260,
            },
        },
    },
    "heatmap": {
        "default_style": "heatmap_matrix",
        "styles": {
            "heatmap_matrix": {
                "figure_size": (5.8, 4.2),
                "dpi": 260,
                "cmap": "YlGnBu",
                "embed_title": False,
                "title_fontsize": 12.4,
                "axis_fontsize": 10.6,
                "tick_fontsize": 9.4,
                "annotation_fontsize": 8.8,
            },
        },
    },
    "scatter": {
        "default_style": "scatter_identity",
        "styles": {
            "scatter_identity": {
                "figure_size": (5.2, 4.0),
                "dpi": 260,
                "point_color": "#1f77b4",
                "point_alpha": 0.9,
                "identity_line_color": "#777777",
                "embed_title": False,
                "title_fontsize": 12.4,
                "axis_fontsize": 10.8,
                "tick_fontsize": 9.4,
                "annotation_fontsize": 8.6,
            },
        },
    },
    "calibration": {
        "default_style": "calibration_curve",
        "styles": {
            "calibration_curve": {
                "figure_size": (5.4, 4.0),
                "dpi": 260,
                "curve_color": "#1f77b4",
                "curve_alpha": 0.95,
                "reference_line_color": "#777777",
                "embed_title": False,
                "title_fontsize": 12.4,
                "axis_fontsize": 10.8,
                "tick_fontsize": 9.4,
                "annotation_fontsize": 8.4,
            },
        },
    },
}

_STYLE_TO_PLOT_KIND: dict[str, str] = {}
for _plot_kind_name, _plot_kind_config in _PLOT_KIND_STYLE_CONFIGS.items():
    for _style_name in (
        _plot_kind_config.get("styles", {})
        if isinstance(_plot_kind_config.get("styles", {}), dict)
        else {}
    ):
        _STYLE_TO_PLOT_KIND[str(_style_name or "").strip()] = _plot_kind_name


def default_style_for_plot_kind(plot_kind: str = "") -> str:
    normalized_plot_kind = str(plot_kind or "").strip()
    if normalized_plot_kind not in _PLOT_KIND_STYLE_CONFIGS:
        return ""
    plot_config = _PLOT_KIND_STYLE_CONFIGS.get(normalized_plot_kind, {})
    return str(plot_config.get("default_style", "") or "").strip()


def plot_kind_for_style(style_name: str = "") -> str:
    return _STYLE_TO_PLOT_KIND.get(str(style_name or "").strip(), "")


def resolve_visual_identity(
    *,
    plot_kind: str = "",
    style_name: str = "",
) -> tuple[str, str, list[str]]:
    normalized_plot_kind = str(plot_kind or "").strip()
    normalized_style = str(style_name or "").strip()
    issues: list[str] = []

    explicit_plot_kind = (
        normalized_plot_kind if normalized_plot_kind in _PLOT_KIND_STYLE_CONFIGS else ""
    )
    explicit_style_plot_kind = (
        plot_kind_for_style(normalized_style) if normalized_style else ""
    )

    if normalized_plot_kind and not explicit_plot_kind:
        issues.append(f"Unsupported plot_kind {normalized_plot_kind!r}.")
    if normalized_style and not explicit_style_plot_kind:
        issues.append(f"Unsupported style {normalized_style!r}.")
    if (
        explicit_plot_kind
        and explicit_style_plot_kind
        and explicit_plot_kind != explicit_style_plot_kind
    ):
        issues.append(
            "Conflicting plot_kind/style: "
            f"plot_kind={normalized_plot_kind!r} but style={normalized_style!r} "
            f"belongs to plot_kind={explicit_style_plot_kind!r}."
        )
    if issues:
        return "", "", issues

    resolved_plot_kind = explicit_plot_kind or explicit_style_plot_kind
    if not resolved_plot_kind:
        return "", "", []

    resolved_style_name = (
        normalized_style if explicit_style_plot_kind else default_style_for_plot_kind(resolved_plot_kind)
    )
    if not resolved_style_name:
        return (
            "",
            "",
            [
                "Could not resolve a concrete style for "
                f"plot_kind={resolved_plot_kind!r}, style={normalized_style!r}."
            ],
        )
    return resolved_plot_kind, resolved_style_name, []


def resolve_plot_kind(
    *,
    plot_kind: str = "",
    style_name: str = "",
) -> str:
    resolved_plot_kind, _, _ = resolve_visual_identity(
        plot_kind=plot_kind,
        style_name=style_name,
    )
    return resolved_plot_kind


def resolve_style_name(
    style_name: str = "",
    *,
    plot_kind: str = "",
) -> str:
    _, resolved_style_name, _ = resolve_visual_identity(
        plot_kind=plot_kind,
        style_name=style_name,
    )
    return resolved_style_name


def get_style_config(style_name: str = "", *, plot_kind: str = "") -> dict[str, Any]:
    resolved_plot_kind, resolved_style_name, _ = resolve_visual_identity(
        plot_kind=plot_kind,
        style_name=style_name,
    )
    if not resolved_plot_kind or not resolved_style_name:
        return {}
    plot_config = _PLOT_KIND_STYLE_CONFIGS.get(resolved_plot_kind, {})
    styles = (
        plot_config.get("styles", {})
        if isinstance(plot_config.get("styles", {}), dict)
        else {}
    )
    return dict(
        styles.get(resolved_style_name, {})
        if isinstance(styles.get(resolved_style_name, {}), dict)
        else {}
    )


def list_supported_styles() -> list[str]:
    return sorted(_STYLE_TO_PLOT_KIND)


def list_supported_plot_kinds() -> list[str]:
    return sorted(_PLOT_KIND_STYLE_CONFIGS)


def is_table_plot_kind(*, plot_kind: str = "", style_name: str = "") -> bool:
    return (
        resolve_plot_kind(plot_kind=plot_kind, style_name=style_name) == "table"
    )
