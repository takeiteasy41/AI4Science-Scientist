from __future__ import annotations

import re
from typing import Any

from core.scientific_plotting.schema import FigureSpec
from core.scientific_plotting.style_registry import (
    resolve_plot_kind,
    resolve_style_name,
    resolve_visual_identity,
)

_MAIN_METRIC_DELTA_FIGURE_ID = "main_metric_delta_comparison"
_MAIN_METRIC_DELTA_LEGACY_FIGURE_IDS = (
    # Temporary compatibility for bundles emitted before generic A-block naming.
    # Remove when legacy paper_figure_data compatibility is dropped.
    "main_tm_delta_comparison",
)


def build_default_figure_specs(bundle: dict[str, Any]) -> list[FigureSpec]:
    specs = [
        _plan_main_metric_delta_comparison(bundle),
        _plan_main_ablation_effects(bundle),
        _plan_main_result_table(bundle),
        _plan_appendix_training_loss(bundle),
        _plan_appendix_method_pipeline(bundle),
        _plan_appendix_leakage_control(bundle),
        _plan_appendix_repro_table(bundle),
    ]
    return [spec for spec in specs if spec is not None]


def _spec_lookup(
    bundle: dict[str, Any],
    figure_id: str,
    aliases: tuple[str, ...] = (),
) -> dict[str, Any]:
    payload = bundle if isinstance(bundle, dict) else {}
    combined_specs = []
    for key in (
        "main_figure_specs",
        "appendix_figure_specs",
        "main_table_specs",
        "appendix_table_specs",
    ):
        specs = payload.get(key, [])
        if isinstance(specs, list):
            combined_specs.extend(specs)
    for accepted_id in (figure_id, *aliases):
        for item in combined_specs:
            if not isinstance(item, dict):
                continue
            if str(item.get("figure_id", "") or "").strip() == accepted_id:
                return item
    return {}


def _render_contract_or_empty(spec_meta: dict[str, Any]) -> dict[str, Any]:
    return (
        spec_meta.get("render_contract", {})
        if isinstance(spec_meta.get("render_contract", {}), dict)
        else {}
    )


def _resolve_visual_contract(
    spec_meta: dict[str, Any],
    *,
    default_plot_kind: str,
    default_style: str,
) -> tuple[str, str, dict[str, Any]]:
    render_contract = _render_contract_or_empty(spec_meta)
    explicit_plot_kind = str(
        spec_meta.get("plot_kind", "") or render_contract.get("plot_kind", "") or ""
    ).strip()
    explicit_style = str(
        spec_meta.get("style", "") or render_contract.get("style", "") or ""
    ).strip()
    plot_kind, style, conflicts = resolve_visual_identity(
        plot_kind=explicit_plot_kind or str(default_plot_kind or "").strip(),
        style_name=explicit_style or str(default_style or "").strip(),
    )
    if conflicts:
        return (
            explicit_plot_kind or str(default_plot_kind or "").strip(),
            explicit_style or str(default_style or "").strip(),
            render_contract,
        )
    if not plot_kind:
        plot_kind = resolve_plot_kind(
            plot_kind=str(default_plot_kind or "").strip(),
            style_name=str(default_style or "").strip(),
        )
    if not style:
        style = resolve_style_name(
            str(default_style or "").strip(),
            plot_kind=plot_kind,
        )
    return plot_kind, style, render_contract


def _table_schema_payload_fields(render_contract: dict[str, Any]) -> dict[str, Any]:
    payload: dict[str, Any] = {}
    schema_fields = (
        "sort_by",
        "best_value_policy",
        "footnotes",
        "appendix_longtable",
        "uncertainty_columns",
    )
    for key in schema_fields:
        value = render_contract.get(key)
        if value in (None, "", [], {}):
            continue
        payload[key] = value
    return payload


def _row_has_any_value(rows: list[dict[str, Any]], column: str) -> bool:
    for row in rows:
        if not isinstance(row, dict):
            continue
        value = row.get(column, "")
        if str(value or "").strip():
            return True
    return False


def _columns_with_row_values(
    requested_columns: list[Any],
    rows: list[dict[str, Any]],
) -> list[str]:
    normalized: list[str] = []
    for raw_column in requested_columns:
        column = str(raw_column or "").strip()
        if not column:
            continue
        candidates = [
            column,
            column[len("payload.") :] if column.lower().startswith("payload.") else "",
            column.rsplit(".", 1)[-1] if "." in column else "",
        ]
        selected = ""
        for candidate in candidates:
            if candidate and _row_has_any_value(rows, candidate):
                selected = candidate
                break
        if selected and selected not in normalized:
            normalized.append(selected)
    return normalized


def _default_table_columns_for_rows(figure_id: str, rows: list[dict[str, Any]]) -> list[str]:
    preferred_by_id = {
        "main_result_table": ["cohort", "baseline", "model", "delta"],
        "appendix_repro_table": ["field", "value", "evidence"],
    }
    for preferred in (
        preferred_by_id.get(str(figure_id or "").strip(), []),
        ["field", "value", "evidence"],
        ["cohort", "baseline", "model", "delta"],
        ["metric_name", "value", "evidence_id"],
    ):
        selected = [column for column in preferred if _row_has_any_value(rows, column)]
        if selected:
            return selected
    for row in rows:
        if isinstance(row, dict):
            return [
                str(key or "").strip()
                for key, value in row.items()
                if str(key or "").strip() and str(value or "").strip()
            ][:4]
    return []


def _resolve_table_columns(
    figure_id: str,
    render_contract: dict[str, Any],
    rows: list[dict[str, Any]],
) -> list[str]:
    requested_columns = (
        render_contract.get("columns", [])
        if isinstance(render_contract.get("columns", []), list)
        else []
    )
    resolved = _columns_with_row_values(requested_columns, rows)
    preferred = _default_table_columns_for_rows(figure_id, rows)
    if (
        str(figure_id or "").strip() == "main_result_table"
        and len(preferred) >= 3
        and (
            len(resolved) < 3
            or set(resolved).issubset({"metric_name", "value", "limitations"})
        )
    ):
        return preferred
    if resolved:
        return resolved
    return preferred


def _style_overrides_payload(
    bundle: dict[str, Any],
    render_contract: dict[str, Any],
    *,
    default_plot_kind: str,
) -> dict[str, Any]:
    style_overrides = (
        render_contract.get("style_overrides", {})
        if isinstance(render_contract.get("style_overrides", {}), dict)
        else {}
    )
    if style_overrides:
        return {"style_overrides": style_overrides}
    palette = (
        bundle.get("palette", {})
        if isinstance(bundle.get("palette", {}), dict)
        else {}
    )
    hex_colors = [
        str(item or "").strip()
        for item in (
            palette.get("hex_colors", [])
            if isinstance(palette.get("hex_colors", []), list)
            else []
        )
        if str(item or "").strip()
    ]
    if not hex_colors:
        return {}
    if default_plot_kind == "paired_bar":
        return {
            "style_overrides": {
                "baseline_color": hex_colors[16] if len(hex_colors) > 16 else hex_colors[-1],
                "delta_positive_color": hex_colors[3] if len(hex_colors) > 3 else hex_colors[0],
                "delta_negative_color": hex_colors[0],
            }
        }
    if default_plot_kind == "grouped_bar":
        return {
            "style_overrides": {
                "palette": [
                    hex_colors[0],
                    hex_colors[1] if len(hex_colors) > 1 else hex_colors[0],
                    hex_colors[3] if len(hex_colors) > 3 else hex_colors[0],
                    hex_colors[2] if len(hex_colors) > 2 else hex_colors[0],
                ]
            }
        }
    if default_plot_kind == "training_curve":
        return {
            "style_overrides": {
                "line_color": hex_colors[1] if len(hex_colors) > 1 else hex_colors[0]
            }
        }
    return {}


def _select_consistent_unit_rows(
    rows: list[dict[str, Any]],
    *,
    preferred_metric_tokens: list[str] | None = None,
) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        unit = str(row.get("unit", "") or "").strip() or "value"
        grouped.setdefault(unit, []).append(row)
    if len(grouped) <= 1:
        return rows
    candidate_groups = list(grouped.values())
    token_list = [
        str(token or "").strip().lower()
        for token in (preferred_metric_tokens or [])
        if str(token or "").strip()
    ]
    if token_list:
        preferred_groups = [
            group
            for group in candidate_groups
            if any(
                any(
                    token in str(item.get("metric_name", "") or "").lower()
                    for token in token_list
                )
                for item in group
            )
        ]
        if preferred_groups:
            candidate_groups = preferred_groups
    return max(candidate_groups, key=lambda group: (len(group), len(str(group[0].get("metric_name", "")))))


def _filter_rows_by_source_evidence_ids(
    rows: list[dict[str, Any]],
    spec_meta: dict[str, Any],
) -> list[dict[str, Any]]:
    if not isinstance(rows, list):
        return []
    source_evidence_ids = {
        str(item or "").strip()
        for item in (
            spec_meta.get("source_evidence_ids", [])
            if isinstance(spec_meta.get("source_evidence_ids", []), list)
            else []
        )
        if str(item or "").strip()
    }
    if not source_evidence_ids:
        return rows
    if not any(
        isinstance(row, dict) and str(row.get("evidence_id", "") or "").strip()
        for row in rows
    ):
        return rows
    filtered_rows = [
        row
        for row in rows
        if isinstance(row, dict)
        and str(row.get("evidence_id", "") or "").strip() in source_evidence_ids
    ]
    return filtered_rows


def _humanize_metric_label(
    metric_name: str,
    metric_label_map: dict[str, Any] | None = None,
) -> str:
    normalized = str(metric_name or "").strip().lower()
    if isinstance(metric_label_map, dict):
        configured_label = str(metric_label_map.get(normalized, "") or "").strip()
        if configured_label:
            return configured_label
    text = str(metric_name or "").strip().replace("_", " ")
    if not text:
        return "metric value"
    for source, target in (
        ("auc", "AUC"),
        ("f1", "F1"),
        ("mae", "MAE"),
        ("mse", "MSE"),
        ("rmse", "RMSE"),
    ):
        text = re.sub(rf"\b{re.escape(source)}\b", target, text, flags=re.IGNORECASE)
    if text[:1].isalpha() and not text[:1].isupper():
        return text[:1].upper() + text[1:]
    return text[:1].upper() + text[1:]


def _normalize_ablation_component(value: Any) -> str:
    return str(value or "").strip().lower().replace(" ", "_")


def _metric_semantics(
    bundle: dict[str, Any],
    spec_meta: dict[str, Any],
) -> dict[str, Any]:
    payload = bundle if isinstance(bundle, dict) else {}
    domain_context = (
        payload.get("domain_context", {})
        if isinstance(payload.get("domain_context", {}), dict)
        else {}
    )
    paper_adapter = (
        domain_context.get("paper_adapter", {})
        if isinstance(domain_context.get("paper_adapter", {}), dict)
        else {}
    )
    plotting = (
        paper_adapter.get("plotting", {})
        if isinstance(paper_adapter.get("plotting", {}), dict)
        else {}
    )
    domain_metric_semantics = (
        plotting.get("metric_semantics", {})
        if isinstance(plotting.get("metric_semantics", {}), dict)
        else {}
    )
    render_contract = _render_contract_or_empty(spec_meta)
    contract_metric_semantics = (
        render_contract.get("metric_semantics", {})
        if isinstance(render_contract.get("metric_semantics", {}), dict)
        else {}
    )
    return {
        **domain_metric_semantics,
        **contract_metric_semantics,
    }


def _metric_label_map(metric_semantics: dict[str, Any]) -> dict[str, Any]:
    label_map = (
        metric_semantics.get("metric_label_map", {})
        if isinstance(metric_semantics.get("metric_label_map", {}), dict)
        else {}
    )
    return {
        str(key or "").strip().lower(): value
        for key, value in label_map.items()
        if str(key or "").strip()
    }


def _cohort_order(metric_semantics: dict[str, Any]) -> list[str]:
    configured = [
        _normalize_ablation_component(item)
        for item in (
            metric_semantics.get("cohort_order", [])
            if isinstance(metric_semantics.get("cohort_order", []), list)
            else []
        )
        if _normalize_ablation_component(item)
    ]
    if configured:
        return configured
    return []


def _required_main_ablation_components(spec_meta: dict[str, Any]) -> list[str]:
    render_contract = _render_contract_or_empty(spec_meta)
    required_components = [
        _normalize_ablation_component(item)
        for item in (
            render_contract.get("required_components", [])
            if isinstance(render_contract.get("required_components", []), list)
            else []
        )
        if _normalize_ablation_component(item)
    ]
    return required_components


def _select_main_ablation_rows(
    rows: list[dict[str, Any]],
    spec_meta: dict[str, Any],
    bundle: dict[str, Any],
) -> list[dict[str, Any]]:
    if not isinstance(rows, list):
        return []
    required_components = _required_main_ablation_components(spec_meta)
    if not required_components:
        return [row for row in rows if isinstance(row, dict)]
    cohort_order = _cohort_order(_metric_semantics(bundle, spec_meta))
    selected: list[dict[str, Any]] = []
    for component in required_components:
        candidates = [
            row
            for row in rows
            if isinstance(row, dict)
            and _normalize_ablation_component(
                row.get("component", "") or row.get("label", "")
            )
            == component
        ]
        if not candidates:
            continue
        candidates.sort(
            key=lambda row: (
                cohort_order.index(
                    _normalize_ablation_component(row.get("cohort", ""))
                )
                if _normalize_ablation_component(row.get("cohort", "")) in cohort_order
                else len(cohort_order),
                str(row.get("comparison", "") or "").strip(),
            )
        )
        selected.append(candidates[0])
    if selected:
        return selected
    return [row for row in rows if isinstance(row, dict)]


def _plan_text_card(
    bundle: dict[str, Any],
    *,
    figure_id: str,
    row_key: str,
    default_plot_kind: str,
    default_style: str,
) -> FigureSpec | None:
    spec_meta = _spec_lookup(bundle, figure_id)
    rows = bundle.get(row_key, []) if isinstance(bundle.get(row_key, []), list) else []
    rows = _filter_rows_by_source_evidence_ids(rows, spec_meta)
    if not spec_meta or not rows:
        return None
    plot_kind, style, render_contract = _resolve_visual_contract(
        spec_meta,
        default_plot_kind=default_plot_kind,
        default_style=default_style,
    )
    payload = {
        "rows": rows,
        "columns": _resolve_table_columns(figure_id, render_contract, rows),
        "paper_title": str(bundle.get("paper_title", "") or "").strip(),
        "domain": str(bundle.get("domain", "") or "").strip(),
        **_table_schema_payload_fields(render_contract),
        **_style_overrides_payload(
            bundle,
            render_contract,
            default_plot_kind=default_plot_kind,
        ),
    }
    return FigureSpec(
        figure_id=figure_id,
        filename=str(spec_meta.get("filename", "") or f"{figure_id}.png"),
        style=style,
        role=str(spec_meta.get("role", "") or "appendix"),
        section_key=str(spec_meta.get("section_key", "") or "appendix"),
        title=str(spec_meta.get("title", "") or figure_id.replace("_", " ").title()),
        payload=payload,
        plot_kind=plot_kind,
        artifact_type=str(spec_meta.get("artifact_type", "") or figure_id),
        caption_stub=str(spec_meta.get("caption_stub", "") or "").strip(),
        claim_ids=[
            str(item or "").strip()
            for item in (
                spec_meta.get("claim_ids", [])
                if isinstance(spec_meta.get("claim_ids", []), list)
                else []
            )
            if str(item or "").strip()
        ],
        source_evidence_ids=[
            str(item or "").strip()
            for item in (
                spec_meta.get("source_evidence_ids", [])
                if isinstance(spec_meta.get("source_evidence_ids", []), list)
                else []
            )
            if str(item or "").strip()
        ],
        caption_intent=str(spec_meta.get("caption_intent", "") or "").strip(),
        review_mode="heuristic",
    )


def _plan_main_metric_delta_comparison(bundle: dict[str, Any]) -> FigureSpec | None:
    spec_meta = _spec_lookup(
        bundle,
        _MAIN_METRIC_DELTA_FIGURE_ID,
        aliases=_MAIN_METRIC_DELTA_LEGACY_FIGURE_IDS,
    )
    metric_semantics = _metric_semantics(bundle, spec_meta)
    rows = (
        bundle.get("variant_metric_rows", [])
        if isinstance(bundle.get("variant_metric_rows", []), list)
        else []
    )
    rows = _filter_rows_by_source_evidence_ids(rows, spec_meta)
    rows = _select_consistent_unit_rows(
        rows,
        preferred_metric_tokens=[
            str(token or "").strip()
            for token in (
                metric_semantics.get("preferred_metric_tokens", [])
                if isinstance(metric_semantics.get("preferred_metric_tokens", []), list)
                else []
            )
            if str(token or "").strip()
        ],
    )
    if not spec_meta or not rows:
        return None
    metric_name = str(rows[0].get("metric_name", "") or "").strip() if rows else ""
    axis_label = (
        _humanize_metric_label(metric_name, _metric_label_map(metric_semantics))
        if metric_name
        else "metric value"
    )
    title = (
        str(spec_meta.get("title", "") or "").strip()
        or "Matched baseline versus model metric comparison"
    )
    if "delta" in metric_name.lower() and "delta" not in title.lower():
        title = f"Matched baseline versus model {axis_label} comparison"
    plot_kind, style, render_contract = _resolve_visual_contract(
        spec_meta,
        default_plot_kind="paired_bar",
        default_style="bar_paired_delta",
    )
    figure_id = (
        str(spec_meta.get("figure_id", "") or "").strip()
        or _MAIN_METRIC_DELTA_FIGURE_ID
    )
    return FigureSpec(
        figure_id=figure_id,
        filename=str(spec_meta.get("filename", "") or f"{figure_id}.png"),
        style=style,
        role=str(spec_meta.get("role", "") or "main"),
        section_key=str(spec_meta.get("section_key", "") or "experiments"),
        title=title,
        payload={
            "rows": rows,
            "x_label": "evaluation cohort",
            "y_label": axis_label,
            "paper_title": str(bundle.get("paper_title", "") or "").strip(),
            "domain": str(bundle.get("domain", "") or "").strip(),
            **_style_overrides_payload(
                bundle,
                render_contract,
                default_plot_kind="paired_bar",
            ),
        },
        plot_kind=plot_kind,
        artifact_type=str(spec_meta.get("artifact_type", "") or "main_figure"),
        caption_stub=str(spec_meta.get("caption_stub", "") or "").strip(),
        claim_ids=[
            str(item or "").strip()
            for item in (
                spec_meta.get("claim_ids", [])
                if isinstance(spec_meta.get("claim_ids", []), list)
                else []
            )
            if str(item or "").strip()
        ],
        source_evidence_ids=[
            str(item or "").strip()
            for item in (
                spec_meta.get("source_evidence_ids", [])
                if isinstance(spec_meta.get("source_evidence_ids", []), list)
                else []
            )
            if str(item or "").strip()
        ],
        caption_intent=str(spec_meta.get("caption_intent", "") or "").strip(),
    )


def _plan_main_ablation_effects(bundle: dict[str, Any]) -> FigureSpec | None:
    spec_meta = _spec_lookup(bundle, "main_ablation_effects")
    metric_semantics = _metric_semantics(bundle, spec_meta)
    rows = (
        bundle.get("ablation_effect_rows", [])
        if isinstance(bundle.get("ablation_effect_rows", []), list)
        else []
    )
    rows = _filter_rows_by_source_evidence_ids(rows, spec_meta)
    rows = _select_main_ablation_rows(rows, spec_meta, bundle)
    if not spec_meta or not rows:
        return None
    primary_metric = str(rows[0].get("metric_name", "") or "").strip() if rows else ""
    title = str(spec_meta.get("title", "") or "Controlled ablation effect summary")
    humanized_metric = (
        _humanize_metric_label(primary_metric, _metric_label_map(metric_semantics))
        if primary_metric
        else "metric value"
    )
    required_components = _required_main_ablation_components(spec_meta)
    if any(token in primary_metric.lower() for token in ("delta", "effect")) and not any(
        token in title.lower() for token in ("delta", "effect")
    ):
        title = f"Controlled ablation {humanized_metric.lower()} summary"
    plot_kind, style, render_contract = _resolve_visual_contract(
        spec_meta,
        default_plot_kind="grouped_bar",
        default_style="bar_grouped_hatch",
    )
    return FigureSpec(
        figure_id="main_ablation_effects",
        filename=str(spec_meta.get("filename", "") or "main_ablation_effects.png"),
        style=style,
        role=str(spec_meta.get("role", "") or "main"),
        section_key=str(spec_meta.get("section_key", "") or "experiments"),
        title=title,
        payload={
            "rows": rows,
            "x_label": "ablation variant",
            "y_label": humanized_metric,
            "required_components": required_components,
            "paper_title": str(bundle.get("paper_title", "") or "").strip(),
            "domain": str(bundle.get("domain", "") or "").strip(),
            **_style_overrides_payload(
                bundle,
                render_contract,
                default_plot_kind="grouped_bar",
            ),
        },
        plot_kind=plot_kind,
        artifact_type=str(spec_meta.get("artifact_type", "") or "main_figure"),
        caption_stub=str(spec_meta.get("caption_stub", "") or "").strip(),
        claim_ids=[
            str(item or "").strip()
            for item in (
                spec_meta.get("claim_ids", [])
                if isinstance(spec_meta.get("claim_ids", []), list)
                else []
            )
            if str(item or "").strip()
        ],
        source_evidence_ids=[
            str(item or "").strip()
            for item in (
                spec_meta.get("source_evidence_ids", [])
                if isinstance(spec_meta.get("source_evidence_ids", []), list)
                else []
            )
            if str(item or "").strip()
        ],
        caption_intent=str(spec_meta.get("caption_intent", "") or "").strip(),
        grouping_keys=["component", "cohort", "comparison", "metric_name"],
    )


def _plan_appendix_training_loss(bundle: dict[str, Any]) -> FigureSpec | None:
    spec_meta = _spec_lookup(bundle, "appendix_training_loss")
    raw_rows = (
        bundle.get("training_curve_rows", [])
        if isinstance(bundle.get("training_curve_rows", []), list)
        else []
    )
    rows = _filter_rows_by_source_evidence_ids(raw_rows, spec_meta)
    if not rows and any(isinstance(row, dict) for row in raw_rows):
        # Training-curve rows are appendix context rather than claim-support rows.
        # If artifact-level source_evidence_ids point at paired/ablation evidence,
        # do not drop an otherwise valid curve just because the ids do not overlap.
        rows = [row for row in raw_rows if isinstance(row, dict)]
    if not spec_meta or not rows:
        return None
    metric_name = str(rows[0].get("metric_name", "") or "").strip() if rows else ""
    plot_kind, style, render_contract = _resolve_visual_contract(
        spec_meta,
        default_plot_kind="training_curve",
        default_style="line_loss_with_inset",
    )
    return FigureSpec(
        figure_id="appendix_training_loss",
        filename=str(spec_meta.get("filename", "") or "appendix_training_loss.png"),
        style=style,
        role=str(spec_meta.get("role", "") or "appendix"),
        section_key=str(spec_meta.get("section_key", "") or "appendix"),
        title=str(spec_meta.get("title", "") or "Training-loss trend across exported checkpoints"),
        payload={
            "rows": rows,
            "x_label": "exported checkpoint",
            "y_label": metric_name.replace("_", " ") if metric_name else "loss",
            "paper_title": str(bundle.get("paper_title", "") or "").strip(),
            "domain": str(bundle.get("domain", "") or "").strip(),
            **_style_overrides_payload(
                bundle,
                render_contract,
                default_plot_kind="training_curve",
            ),
        },
        plot_kind=plot_kind,
        artifact_type=str(spec_meta.get("artifact_type", "") or "appendix_figure"),
        caption_stub=str(spec_meta.get("caption_stub", "") or "").strip(),
        claim_ids=[
            str(item or "").strip()
            for item in (
                spec_meta.get("claim_ids", [])
                if isinstance(spec_meta.get("claim_ids", []), list)
                else []
            )
            if str(item or "").strip()
        ],
        source_evidence_ids=[
            str(item or "").strip()
            for item in (
                spec_meta.get("source_evidence_ids", [])
                if isinstance(spec_meta.get("source_evidence_ids", []), list)
                else []
            )
            if str(item or "").strip()
        ],
        caption_intent=str(spec_meta.get("caption_intent", "") or "").strip(),
    )


def _plan_main_result_table(bundle: dict[str, Any]) -> FigureSpec | None:
    return _plan_text_card(
        bundle,
        figure_id="main_result_table",
        row_key="result_table_rows",
        default_plot_kind="table",
        default_style="table_text_card",
    )


def _plan_appendix_method_pipeline(bundle: dict[str, Any]) -> FigureSpec | None:
    return _plan_text_card(
        bundle,
        figure_id="appendix_method_pipeline",
        row_key="method_pipeline_rows",
        default_plot_kind="flowchart",
        default_style="process_text_card",
    )


def _plan_appendix_leakage_control(bundle: dict[str, Any]) -> FigureSpec | None:
    return _plan_text_card(
        bundle,
        figure_id="appendix_leakage_control",
        row_key="leakage_control_rows",
        default_plot_kind="flowchart",
        default_style="process_text_card",
    )


def _plan_appendix_repro_table(bundle: dict[str, Any]) -> FigureSpec | None:
    return _plan_text_card(
        bundle,
        figure_id="appendix_repro_table",
        row_key="appendix_repro_rows",
        default_plot_kind="table",
        default_style="table_text_card",
    )
