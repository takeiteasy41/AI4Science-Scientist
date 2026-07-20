from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Any


_TABLE_HEADER_LABELS = {
    "cohort": "Cohort",
    "baseline": "Baseline",
    "model": "Model",
    "delta": "Delta",
    "field": "Field",
    "value": "Value",
    "evidence": "Evidence",
    "metric_name": "Metric",
    "stage_name": "Stage",
    "final_status": "Status",
    "limitations": "Limitations",
    "metrics_json": "Metrics",
    "dataset_manifest_json": "Dataset manifest",
    "run_manifest_json": "Run manifest",
    "report_md": "Report",
    "validation_report_json": "Validation report",
    "step": "Step",
    "description": "Description",
}

_TABLE_TEXT_REPLACEMENTS = (
    ("dataset_manifest_json.memory_files", "dataset manifest memory partition"),
    ("dataset_manifest_json.evaluation_files", "dataset manifest evaluation partition"),
    ("dataset_manifest_json.selected_paths", "dataset manifest selected set"),
    ("dataset_manifest_json", "dataset manifest"),
    ("run_manifest_json", "run manifest"),
    ("report_md", "experiment report"),
    ("metrics_json", "metrics file"),
    ("structured_metrics_json", "structured metrics file"),
    (
        "parameter_rows + controlled_fairness_check",
        "execution settings + controlled fairness check",
    ),
    ("parameter_rows", "execution settings"),
    ("paired_metric_rows", "paired metric summary"),
    ("ablation_rows", "controlled ablation summary"),
    ("controlled_fairness_check", "controlled fairness check"),
    (
        "stage4_exploration_summary.multi_dataset_validation",
        "exported multi-dataset validation summary",
    ),
    ("stage4 exploration summary", "exported stage-4 exploration summary"),
    ("stage4 exploration report", "exported stage-4 exploration report"),
    ("multi_dataset_validation", "exported multi-dataset validation summary"),
)


def _clean_table_text(text: str) -> str:
    normalized = re.sub(r"\s+", " ", str(text or "").strip())
    for source, target in _TABLE_TEXT_REPLACEMENTS:
        normalized = normalized.replace(source, target)
    return normalized


def _escape_latex_text(text: str) -> str:
    escaped = str(text or "")
    replacements = (
        ("\\", r"\textbackslash{}"),
        ("&", r"\&"),
        ("%", r"\%"),
        ("$", r"\$"),
        ("#", r"\#"),
        ("_", r"\_"),
        ("{", r"\{"),
        ("}", r"\}"),
        ("~", r"\textasciitilde{}"),
        ("^", r"\textasciicircum{}"),
    )
    for source, target in replacements:
        escaped = escaped.replace(source, target)
    return escaped


_BREAKABLE_MACHINE_TOKEN_PATTERN = re.compile(
    r"(?<![A-Za-z0-9@])([A-Za-z0-9][A-Za-z0-9_./:\\=+\-]{22,}[A-Za-z0-9])"
)


def _looks_like_breakable_machine_token(token: str) -> bool:
    text = str(token or "").strip()
    if len(text) < 24:
        return False
    return any(separator in text for separator in ("_", "/", "\\", ".", ":", "=", "-"))


def _escape_latex_text_with_breakable_machine_tokens(text: str) -> str:
    raw = str(text or "")
    if not raw:
        return ""
    parts: list[str] = []
    cursor = 0
    for match in _BREAKABLE_MACHINE_TOKEN_PATTERN.finditer(raw):
        token = match.group(1)
        if not _looks_like_breakable_machine_token(token):
            continue
        parts.append(_escape_latex_text(raw[cursor : match.start()]))
        parts.append(r"\path{" + token + "}")
        cursor = match.end()
    parts.append(_escape_latex_text(raw[cursor:]))
    return "".join(parts)


def _tabular_header_label(column_name: str) -> str:
    normalized = str(column_name or "").strip().lower()
    if normalized in _TABLE_HEADER_LABELS:
        return _TABLE_HEADER_LABELS[normalized]
    if normalized.startswith("payload."):
        normalized = normalized[len("payload.") :]
    normalized_tail = normalized.rsplit(".", 1)[-1]
    if normalized in _TABLE_HEADER_LABELS:
        return _TABLE_HEADER_LABELS[normalized]
    if normalized_tail in _TABLE_HEADER_LABELS:
        return _TABLE_HEADER_LABELS[normalized_tail]
    text = normalized.replace(".", " ").replace("_", " ")
    return text[:1].upper() + text[1:] if text else "Value"


def _latex_table_header_cell(column_name: str) -> str:
    if str(column_name or "").strip().lower() == "delta":
        return r"$\Delta$"
    return _escape_latex_text(_tabular_header_label(column_name))


def _parse_numeric_table_value(value: Any) -> float | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    cleaned = raw.replace(",", "")
    try:
        return float(cleaned)
    except ValueError:
        return None


def _column_lookup_candidates(column_name: str) -> list[str]:
    raw = str(column_name or "").strip()
    candidates: list[str] = []
    for candidate in (
        raw,
        raw[len("payload.") :] if raw.lower().startswith("payload.") else "",
        raw.rsplit(".", 1)[-1] if "." in raw else "",
        raw.replace(".", "_") if "." in raw else "",
    ):
        normalized = str(candidate or "").strip()
        if normalized and normalized not in candidates:
            candidates.append(normalized)
    return candidates


def _lookup_nested_table_value(row: dict[str, Any], column_name: str) -> Any:
    cursor: Any = row
    for part in str(column_name or "").split("."):
        part = part.strip()
        if not part:
            return ""
        if not isinstance(cursor, dict) or part not in cursor:
            return ""
        cursor = cursor[part]
    return cursor


def _table_cell_value(row: dict[str, Any], column_name: str) -> Any:
    if not isinstance(row, dict):
        return ""
    for candidate in _column_lookup_candidates(column_name):
        if candidate in row:
            return row.get(candidate, "")
        nested_value = _lookup_nested_table_value(row, candidate)
        if nested_value not in ("", None):
            return nested_value
    return ""


def _format_table_numeric_value(
    value: Any,
    *,
    column_name: str = "",
) -> str | None:
    number = _parse_numeric_table_value(value)
    if number is None:
        return None
    column_key = str(column_name or "").strip().lower()
    precision = 5 if column_key == "delta" else 4
    formatted = (
        f"{number:+.{precision}f}"
        if column_key == "delta"
        else f"{number:.{precision}f}"
    )
    if "." in formatted:
        formatted = formatted.rstrip("0").rstrip(".")
    if formatted in {"+0", "-0"} and column_key == "delta":
        return "+0"
    if formatted == "-0":
        return "0"
    return formatted


def _normalize_sort_by(sort_by: Any) -> list[dict[str, Any]]:
    if isinstance(sort_by, str) and str(sort_by or "").strip():
        return [{"column": str(sort_by or "").strip(), "direction": "asc"}]
    if isinstance(sort_by, dict):
        if str(sort_by.get("column", "") or "").strip():
            return [dict(sort_by)]
        return [
            {"column": str(column or "").strip(), "direction": direction}
            for column, direction in sort_by.items()
            if str(column or "").strip()
        ]
    if not isinstance(sort_by, list):
        return []
    normalized: list[dict[str, Any]] = []
    for item in sort_by:
        if isinstance(item, str) and str(item or "").strip():
            normalized.append({"column": str(item or "").strip(), "direction": "asc"})
            continue
        if not isinstance(item, dict):
            continue
        column = str(item.get("column", "") or "").strip()
        if not column:
            continue
        normalized.append(dict(item))
    return normalized


def _sorted_table_rows(rows: list[dict[str, Any]], sort_by: Any) -> list[dict[str, Any]]:
    sorted_rows = [row for row in rows if isinstance(row, dict)]
    instructions = _normalize_sort_by(sort_by)
    for instruction in reversed(instructions):
        column = str(instruction.get("column", "") or "").strip()
        if not column:
            continue
        direction = str(instruction.get("direction", "asc") or "asc").strip().lower()
        reverse = direction in {"desc", "descending", "reverse"}
        numeric = bool(instruction.get("numeric", False))

        def _sort_key(row: dict[str, Any]) -> Any:
            value = _table_cell_value(row, column)
            parsed_value = _parse_numeric_table_value(value)
            if numeric or parsed_value is not None:
                if parsed_value is None:
                    return float("-inf") if reverse else float("inf")
                return parsed_value
            return str(value or "").strip().lower() or ("\uffff" if not reverse else "")

        sorted_rows.sort(key=_sort_key, reverse=reverse)
    return sorted_rows


def _normalize_best_value_policy(best_value_policy: Any) -> dict[str, str]:
    policy_map: dict[str, str] = {}

    def _normalize_mode(value: Any) -> str:
        normalized = str(value or "").strip().lower()
        if normalized in {"max", "maximum", "higher", "higher_is_better", "maximize"}:
            return "max"
        if normalized in {"min", "minimum", "lower", "lower_is_better", "minimize"}:
            return "min"
        return ""

    if isinstance(best_value_policy, dict):
        if str(best_value_policy.get("column", "") or "").strip():
            mode = _normalize_mode(
                best_value_policy.get("mode", "")
                or best_value_policy.get("policy", "")
                or best_value_policy.get("goal", "")
            )
            if mode:
                policy_map[str(best_value_policy.get("column", "") or "").strip()] = mode
            return policy_map
        for column, raw_mode in best_value_policy.items():
            column_name = str(column or "").strip()
            if not column_name:
                continue
            if isinstance(raw_mode, dict):
                mode = _normalize_mode(
                    raw_mode.get("mode", "")
                    or raw_mode.get("policy", "")
                    or raw_mode.get("goal", "")
                )
            else:
                mode = _normalize_mode(raw_mode)
            if mode:
                policy_map[column_name] = mode
        return policy_map
    if not isinstance(best_value_policy, list):
        return policy_map
    for item in best_value_policy:
        if not isinstance(item, dict):
            continue
        column = str(item.get("column", "") or "").strip()
        mode = _normalize_mode(
            item.get("mode", "") or item.get("policy", "") or item.get("goal", "")
        )
        if column and mode:
            policy_map[column] = mode
    return policy_map


def _best_value_lookup(
    rows: list[dict[str, Any]],
    best_value_policy: Any,
) -> dict[str, float]:
    policy_map = _normalize_best_value_policy(best_value_policy)
    lookup: dict[str, float] = {}
    for column, mode in policy_map.items():
        numeric_values = [
            value
            for value in (
                _parse_numeric_table_value(_table_cell_value(row, column))
                for row in rows
                if isinstance(row, dict)
            )
            if value is not None
        ]
        if not numeric_values:
            continue
        lookup[column] = max(numeric_values) if mode == "max" else min(numeric_values)
    return lookup


def _normalize_uncertainty_columns(uncertainty_columns: Any) -> dict[str, str]:
    mapping: dict[str, str] = {}
    if not isinstance(uncertainty_columns, dict):
        return mapping
    for column, raw_spec in uncertainty_columns.items():
        column_name = str(column or "").strip()
        if not column_name:
            continue
        if isinstance(raw_spec, str):
            uncertainty_column = str(raw_spec or "").strip()
        elif isinstance(raw_spec, dict):
            uncertainty_column = str(
                raw_spec.get("column", "") or raw_spec.get("uncertainty_column", "") or ""
            ).strip()
        else:
            uncertainty_column = ""
        if uncertainty_column:
            mapping[column_name] = uncertainty_column
    return mapping


def _display_columns(
    columns: list[str],
    uncertainty_columns: Any,
) -> list[str]:
    uncertainty_map = _normalize_uncertainty_columns(uncertainty_columns)
    hidden_columns = {column for column in uncertainty_map.values() if column}
    return [column for column in columns if column not in hidden_columns]


def _latex_longtable_column_spec(
    *,
    figure_name: str,
    columns: list[str],
) -> str:
    if figure_name == "key_result_table.png" and len(columns) == 4:
        return "@{}p{0.42\\textwidth}rrr@{}"
    if figure_name == "appendix_repro_table.png" and len(columns) == 3:
        return "@{}p{0.16\\textwidth}p{0.33\\textwidth}p{0.43\\textwidth}@{}"
    if figure_name in {"appendix_method_pipeline.png", "appendix_leakage_control.png"} and len(columns) == 3:
        return "@{}p{0.17\\textwidth}p{0.58\\textwidth}p{0.19\\textwidth}@{}"
    if not columns:
        return "l"
    width = max(0.18, round(0.96 / max(len(columns), 1), 3))
    return "@{}" + "".join(f"p{{{width}\\textwidth}}" for _ in columns) + "@{}"


def _latex_table_footnote_lines(footnotes: Any) -> list[str]:
    notes = [
        _escape_latex_text(str(item or "").strip())
        for item in (footnotes if isinstance(footnotes, list) else [])
        if str(item or "").strip()
    ]
    if not notes:
        return []
    return [
        r"\par\medskip",
        r"{\footnotesize\textit{Notes.} " + " ".join(notes) + "}",
    ]


def native_table_wide_decision(
    *,
    figure_name: str,
    rows: list[dict[str, Any]],
    columns: list[str],
) -> bool:
    figure_key = str(figure_name or "").strip()
    if figure_key == "key_result_table.png":
        max_label_length = max(
            (
                len(str(_table_cell_value(row, "cohort") or "").strip())
                for row in rows
                if isinstance(row, dict)
            ),
            default=0,
        )
        return len(rows) >= 5 or max_label_length >= 24
    if figure_key == "appendix_leakage_control.png":
        return any(
            len(str(row.get("description", "") or "").strip()) >= 90
            for row in rows
            if isinstance(row, dict)
        )
    if figure_key == "appendix_method_pipeline.png":
        return True
    if figure_key == "appendix_repro_table.png":
        value_lengths = [
            len(str(_table_cell_value(row, column) or "").strip())
            for row in rows
            if isinstance(row, dict)
            for column in columns
            if str(column or "").strip().lower() in {"value", "evidence"}
        ]
        return len(rows) >= 6 or max(value_lengths, default=0) >= 72
    return False


def _latex_table_column_spec(
    *,
    figure_name: str,
    wide: bool,
    columns: list[str],
) -> str:
    del columns
    if figure_name == "key_result_table.png":
        width = "\\textwidth" if wide else "\\linewidth"
        if not wide:
            return f"@{{}}L{{0.34{width}}}R{{0.18{width}}}R{{0.18{width}}}R{{0.18{width}}}@{{}}"
        return (
            f"@{{}}L{{0.42{width}}}R{{0.16{width}}}R{{0.16{width}}}R{{0.14{width}}}@{{}}"
        ).replace("\\textwidth\\textwidth", "\\textwidth")
    if figure_name == "appendix_repro_table.png":
        width = "\\textwidth" if wide else "\\linewidth"
        return f"@{{}}L{{0.16{width}}}L{{0.33{width}}}Y@{{}}".replace(
            "\\textwidth\\textwidth",
            "\\textwidth",
        )
    if figure_name in {"appendix_method_pipeline.png", "appendix_leakage_control.png"}:
        width = "\\textwidth" if wide else "\\linewidth"
        return f"@{{}}L{{0.17{width}}}YL{{0.19{width}}}@{{}}".replace(
            "\\textwidth\\textwidth",
            "\\textwidth",
        )
    return "@{}Y Y Y@{}"


def _table_cell_text(
    value: Any,
    *,
    figure_name: str = "",
    column_name: str = "",
    escape_for_latex: bool,
) -> str:
    text = str(value or "").strip()
    if not text:
        return "--"
    normalized = _clean_table_text(text)
    if str(column_name or "").strip().lower() == "field":
        normalized = _tabular_header_label(normalized)
    if figure_name == "key_result_table.png" and str(column_name or "").strip().lower() in {
        "baseline",
        "model",
        "delta",
    }:
        formatted_numeric = _format_table_numeric_value(
            normalized,
            column_name=column_name,
        )
        if formatted_numeric is not None:
            return formatted_numeric
    if escape_for_latex:
        return _escape_latex_text_with_breakable_machine_tokens(normalized)
    return normalized


def build_table_body_lines(
    *,
    figure_name: str,
    rows: list[dict[str, Any]],
    columns: list[str],
    wide: bool,
    include_small: bool = True,
    sort_by: Any = None,
    best_value_policy: Any = None,
    footnotes: Any = None,
    appendix_longtable: bool = False,
    uncertainty_columns: Any = None,
) -> list[str]:
    normalized_rows = _sorted_table_rows(rows, sort_by)
    display_columns = _display_columns(columns, uncertainty_columns) or list(columns)
    best_lookup = _best_value_lookup(normalized_rows, best_value_policy)
    uncertainty_map = _normalize_uncertainty_columns(uncertainty_columns)
    table_width = "\\textwidth" if wide else "\\linewidth"
    body_lines = []
    for row in normalized_rows:
        body_lines.append(
            " & ".join(
                _render_latex_table_cell(
                    row=row,
                    column_name=column,
                    figure_name=figure_name,
                    uncertainty_map=uncertainty_map,
                    best_lookup=best_lookup,
                )
                for column in display_columns
            )
            + r" \\"
        )
    if not body_lines:
        body_lines.append(
            " & ".join(
                _render_latex_table_cell(
                    row={},
                    column_name=column,
                    figure_name=figure_name,
                    uncertainty_map=uncertainty_map,
                    best_lookup=best_lookup,
                )
                for column in display_columns
            )
            + r" \\"
        )
    header_row = " & ".join(_latex_table_header_cell(column) for column in display_columns) + r" \\"
    if appendix_longtable:
        lines = [
            r"\setlength{\LTleft}{0pt}",
            r"\setlength{\LTright}{0pt}",
            rf"\begin{{longtable}}{{{_latex_longtable_column_spec(figure_name=figure_name, columns=display_columns)}}}",
            r"\toprule",
            header_row,
            r"\midrule",
            r"\endfirsthead",
            r"\toprule",
            header_row,
            r"\midrule",
            r"\endhead",
            *body_lines,
            r"\bottomrule",
            r"\end{longtable}",
            *_latex_table_footnote_lines(footnotes),
        ]
    else:
        lines = [
            rf"\begin{{tabularx}}{{{table_width}}}{{{_latex_table_column_spec(figure_name=figure_name, wide=wide, columns=display_columns)}}}",
            r"\toprule",
            header_row,
            r"\midrule",
            *body_lines,
            r"\bottomrule",
            r"\end{tabularx}",
            *_latex_table_footnote_lines(footnotes),
        ]
    if include_small:
        return [r"\small", *lines]
    return lines


def _render_latex_table_cell(
    *,
    row: dict[str, Any],
    column_name: str,
    figure_name: str,
    uncertainty_map: dict[str, str],
    best_lookup: dict[str, float],
) -> str:
    base_value = _table_cell_value(row, column_name) if isinstance(row, dict) else ""
    rendered = _table_cell_text(
        base_value,
        figure_name=figure_name,
        column_name=column_name,
        escape_for_latex=True,
    )
    uncertainty_column = str(uncertainty_map.get(column_name, "") or "").strip()
    if uncertainty_column:
        uncertainty_value = (
            _table_cell_value(row, uncertainty_column) if isinstance(row, dict) else ""
        )
        rendered_uncertainty = _table_cell_text(
            uncertainty_value,
            figure_name=figure_name,
            column_name=uncertainty_column,
            escape_for_latex=True,
        )
        if rendered_uncertainty != "--":
            rendered = f"{rendered} $\\pm$ {rendered_uncertainty}"
    best_value = best_lookup.get(column_name)
    numeric_value = _parse_numeric_table_value(base_value)
    if (
        best_value is not None
        and numeric_value is not None
        and abs(numeric_value - best_value) <= 1e-12
    ):
        rendered = rf"\textbf{{{rendered}}}"
    return rendered


def write_table_sidecar_assets(
    *,
    output_path: Path,
    rows: list[dict[str, Any]],
    columns: list[str],
    sort_by: Any = None,
    best_value_policy: Any = None,
    footnotes: Any = None,
    appendix_longtable: bool = False,
    uncertainty_columns: Any = None,
) -> dict[str, str]:
    stem_path = output_path.with_suffix("")
    csv_path = stem_path.with_suffix(".csv")
    latex_path = stem_path.with_suffix(".tex")
    normalized_rows = _sorted_table_rows(rows, sort_by)
    wide = native_table_wide_decision(
        figure_name=output_path.name,
        rows=normalized_rows,
        columns=columns,
    )
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow([_tabular_header_label(column) for column in columns])
        for row in normalized_rows:
            if not isinstance(row, dict):
                continue
            writer.writerow(
                [
                    _table_cell_text(
                        _table_cell_value(row, column),
                        figure_name=output_path.name,
                        column_name=column,
                        escape_for_latex=False,
                    )
                    for column in columns
                ]
            )
    latex_lines = build_table_body_lines(
        figure_name=output_path.name,
        rows=normalized_rows,
        columns=columns,
        wide=wide,
        include_small=False,
        best_value_policy=best_value_policy,
        footnotes=footnotes,
        appendix_longtable=appendix_longtable,
        uncertainty_columns=uncertainty_columns,
    )
    latex_path.write_text(
        "% Auto-generated table body.\n" + "\n".join(latex_lines) + "\n",
        encoding="utf-8",
    )
    return {
        "png_path": str(output_path),
        "csv_path": str(csv_path),
        "latex_path": str(latex_path),
    }
