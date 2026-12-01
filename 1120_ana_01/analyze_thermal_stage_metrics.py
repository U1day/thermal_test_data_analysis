"""生成《分析2》T2/T3/T4 三天十二阶段指标总表。

本脚本只生成阶段总表，不生成压缩机转速分箱表或综合图。所有源数据
通过 thermal_round1_data 公共逻辑只读加载；输出使用临时文件后原子发布。
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Iterable, Sequence

import numpy as np
import pandas as pd

from thermal_round1_data import (
    DAY_CONFIGS,
    DayData,
    Stage,
    ensure_safe_output_dir,
    interpolate_valid_runs,
    load_day,
    stage_frame,
    trapezoid_energy_kwh,
)


BASE_DIR = Path(__file__).resolve().parent
DEFAULT_OUTPUT_DIR = BASE_DIR / "outputs" / "分析2"
CSV_NAME = "分析2_三天十二阶段指标总表.csv"
MARKDOWN_NAME = "分析2_三天十二阶段指标总表.md"
MAX_CONTINUOUS_GAP_S = 2.1
BOUNDARY_WINDOW_S = 60.0
MIN_POST_WINDOW_S = 30.0
MIN_POST_COVERAGE_PCT = 80.0
QUARTERS = (("q1", 0.0, 25.0), ("q2", 25.0, 50.0), ("q3", 50.0, 75.0), ("q4", 75.0, 100.0))
PROGRESS_POINTS = (25, 50, 75, 100)


def stage_table_columns() -> list[str]:
    """返回 CSV 的固定字段顺序。"""

    columns = [
        "day_code",
        "date",
        "stage_key",
        "cycle_no",
        "direction",
        "stage_start_bjt",
        "stage_end_bjt",
        "duration_s",
        "storage_abs_energy_kwh",
        "rest_since_previous_stage_s",
        "known_condition_or_anomaly_note",
        "temperature_coverage_pct",
        "liquid_coverage_pct",
        "meter_coverage_pct",
    ]
    for domain in ("temperature", "liquid", "meter"):
        for side in ("start", "end"):
            columns.extend(
                [
                    f"{domain}_{side}_boundary_method",
                    f"{domain}_{side}_valid_samples",
                    f"{domain}_{side}_nearest_offset_s",
                ]
            )
    columns.extend(
        [
            "start_cell_mean_c",
            "start_cell_max_c",
            "start_cell_min_c",
            "start_cell_delta_c",
            "start_ambient_c",
            "start_batt_inlet_c",
            "start_batt_outlet_c",
            "start_compressor_rpm",
            "start_liquid_power_kw",
            "start_aux_power_kw",
            "delta_end_start_cell_mean_c",
            "delta_end_start_cell_max_c",
            "stage_cell_max_peak_c",
            "stage_cell_max_peak_offset_to_end_s",
            "post_stage_cell_max_peak_c",
            "post_stage_peak_lag_s",
            "post_stage_window_duration_s",
            "post_stage_temperature_coverage_pct",
            "stage_cell_delta_max_c",
        ]
    )
    for point in PROGRESS_POINTS:
        columns.extend([f"p{point}_cell_max_c", f"p{point}_cell_mean_c"])
    for quarter, _, _ in QUARTERS:
        columns.extend(
            [
                f"{quarter}_cell_mean_slope_c_per_h",
                f"{quarter}_temperature_valid_samples",
                f"{quarter}_duration_s",
            ]
        )
    for quarter, _, _ in QUARTERS:
        columns.extend(
            [
                f"{quarter}_batt_inlet_mean_c",
                f"{quarter}_batt_inlet_signed_bias_to_22c_c",
                f"{quarter}_batt_outlet_mean_c",
            ]
        )
    columns.extend(
        [
            "batt_inlet_mean_c",
            "batt_inlet_min_c",
            "batt_inlet_max_c",
            "batt_inlet_signed_bias_to_22c_c",
            "batt_inlet_mae_to_22c_c",
            "water_delta_mean_c",
            "water_delta_p95_c",
            "water_delta_max_c",
        ]
    )
    for quarter, _, _ in QUARTERS:
        columns.extend(
            [
                f"{quarter}_compressor_mean_rpm",
                f"{quarter}_compressor_max_rpm",
                f"{quarter}_compressor_runtime_pct",
                f"{quarter}_compressor_coverage_pct",
            ]
        )
    for quarter, _, _ in QUARTERS:
        columns.extend(
            [
                f"{quarter}_liquid_power_mean_kw",
                f"{quarter}_liquid_power_max_kw",
                f"{quarter}_liquid_energy_kwh",
                f"{quarter}_liquid_power_coverage_pct",
            ]
        )
    columns.extend(
        [
            "liquid_energy_kwh",
            "aux_energy_kwh",
            "liquid_energy_per_storage_energy",
            "aux_energy_per_storage_energy",
            "rpm_liquid_pair_coverage_pct",
            "rpm_aux_pair_coverage_pct",
            "rpm_liquid_corr",
            "rpm_aux_corr",
        ]
    )
    return columns


def _epoch_seconds(series: pd.Series) -> np.ndarray:
    return series.to_numpy(dtype="datetime64[ns]").astype(np.int64) / 1_000_000_000.0


def _finite_mask(frame: pd.DataFrame, columns: Sequence[str]) -> np.ndarray:
    if frame.empty:
        return np.zeros(0, dtype=bool)
    values = frame.loc[:, list(columns)].to_numpy(dtype=float)
    return np.isfinite(values).all(axis=1)


def _valid_interval_duration_s(
    frame: pd.DataFrame,
    columns: Sequence[str],
    *,
    max_gap_s: float = MAX_CONTINUOUS_GAP_S,
) -> float:
    """只累计相邻端点均有效且没有长缺口的观测时长。"""

    if len(frame) < 2:
        return 0.0
    times = _epoch_seconds(frame["time"])
    dt = np.diff(times)
    valid = _finite_mask(frame, columns)
    segments = valid[:-1] & valid[1:] & (dt >= 0.0) & (dt <= max_gap_s)
    return float(dt[segments].sum())


def _coverage_pct(
    frame: pd.DataFrame,
    columns: Sequence[str],
    denominator_s: float,
) -> float:
    if denominator_s <= 0.0:
        return np.nan
    return min(100.0, _valid_interval_duration_s(frame, columns) / denominator_s * 100.0)


def _time_weighted_mean(frame: pd.DataFrame, column: str) -> float:
    if len(frame) < 2:
        return np.nan
    times = _epoch_seconds(frame["time"])
    values = frame[column].to_numpy(dtype=float)
    dt = np.diff(times)
    valid = (
        np.isfinite(values[:-1])
        & np.isfinite(values[1:])
        & (dt >= 0.0)
        & (dt <= MAX_CONTINUOUS_GAP_S)
    )
    duration = float(dt[valid].sum())
    if duration <= 0.0:
        return np.nan
    integral = ((values[:-1] + values[1:]) * 0.5 * dt)[valid].sum()
    return float(integral / duration)


def _positive_energy_kwh(frame: pd.DataFrame, column: str) -> float:
    if len(frame) < 2:
        return 0.0
    times = _epoch_seconds(frame["time"])
    values = frame[column].to_numpy(dtype=float)
    dt = np.diff(times)
    valid = (
        np.isfinite(values[:-1])
        & np.isfinite(values[1:])
        & (dt >= 0.0)
        & (dt <= MAX_CONTINUOUS_GAP_S)
    )
    return float((((values[:-1] + values[1:]) * 0.5 * dt / 3600.0)[valid]).sum())


def _runtime_pct(frame: pd.DataFrame, column: str) -> float:
    if len(frame) < 2:
        return np.nan
    times = _epoch_seconds(frame["time"])
    values = frame[column].to_numpy(dtype=float)
    dt = np.diff(times)
    valid = (
        np.isfinite(values[:-1])
        & np.isfinite(values[1:])
        & (dt >= 0.0)
        & (dt <= MAX_CONTINUOUS_GAP_S)
    )
    duration = float(dt[valid].sum())
    if duration <= 0.0:
        return np.nan
    running = (values > 0.0).astype(float)
    run_seconds = ((running[:-1] + running[1:]) * 0.5 * dt)[valid].sum()
    return float(run_seconds / duration * 100.0)


def _boundary_summary(
    frame: pd.DataFrame,
    boundary: pd.Timestamp,
    side: str,
    columns: Sequence[str],
) -> dict[str, object]:
    """计算 60 秒边界窗口中位数及最近样本偏移。"""

    if side == "start":
        window_start = boundary
        window_end = boundary + pd.Timedelta(seconds=BOUNDARY_WINDOW_S)
    elif side == "end":
        window_start = boundary - pd.Timedelta(seconds=BOUNDARY_WINDOW_S)
        window_end = boundary
    else:
        raise ValueError(f"未知边界方向：{side}")

    valid = _finite_mask(frame, columns)
    domain = frame.loc[valid, ["time", *columns]].copy()
    if domain.empty:
        return {
            "method": "unavailable_no_data",
            "valid_samples": 0,
            "nearest_offset_s": np.nan,
            "values": {column: np.nan for column in columns},
        }

    offsets = (domain["time"] - boundary).dt.total_seconds()
    nearest_position = int(np.argmin(np.abs(offsets.to_numpy(dtype=float))))
    nearest_offset = float(offsets.iloc[nearest_position])
    in_window = domain["time"].between(window_start, window_end, inclusive="both")
    window = domain.loc[in_window]
    if len(window) >= 2:
        return {
            "method": "median_60s",
            "valid_samples": int(len(window)),
            "nearest_offset_s": nearest_offset,
            "values": {
                column: float(window[column].median()) for column in columns
            },
        }
    if abs(nearest_offset) <= MAX_CONTINUOUS_GAP_S:
        nearest = domain.iloc[nearest_position]
        return {
            "method": "nearest_valid",
            "valid_samples": int(len(window)),
            "nearest_offset_s": nearest_offset,
            "values": {column: float(nearest[column]) for column in columns},
        }
    return {
        "method": "unavailable_long_gap",
        "valid_samples": int(len(window)),
        "nearest_offset_s": nearest_offset,
        "values": {column: np.nan for column in columns},
    }


def _apply_boundary_fields(
    row: dict[str, object],
    domain: str,
    side: str,
    summary: dict[str, object],
) -> None:
    row[f"{domain}_{side}_boundary_method"] = summary["method"]
    row[f"{domain}_{side}_valid_samples"] = summary["valid_samples"]
    row[f"{domain}_{side}_nearest_offset_s"] = summary["nearest_offset_s"]


def _linear_slope_c_per_h(frame: pd.DataFrame, column: str) -> tuple[float, int]:
    valid = frame[["time", column]].dropna()
    if len(valid) < 2:
        return np.nan, int(len(valid))
    seconds = _epoch_seconds(valid["time"])
    elapsed_hours = (seconds - seconds[0]) / 3600.0
    if float(elapsed_hours[-1]) <= 0.0:
        return np.nan, int(len(valid))
    slope = np.polyfit(elapsed_hours, valid[column].to_numpy(dtype=float), 1)[0]
    return float(slope), int(len(valid))


def _first_peak(frame: pd.DataFrame, column: str) -> tuple[float, pd.Timestamp | None]:
    valid = frame[["time", column]].dropna()
    if valid.empty:
        return np.nan, None
    peak = float(valid[column].max())
    first = valid.loc[valid[column] == peak, "time"].iloc[0]
    return peak, pd.Timestamp(first)


def _post_stage_peak(
    day: DayData,
    stage: Stage,
) -> tuple[float, float, float, float]:
    stages = list(day.config.stages)
    index = stages.index(stage)
    planned_end = stage.end + pd.Timedelta(minutes=15)
    if index + 1 < len(stages):
        planned_end = min(planned_end, stages[index + 1].start)
    window_duration = float((planned_end - stage.end).total_seconds())
    frame = day.bms.loc[
        day.bms["time"].between(stage.end, planned_end, inclusive="both")
    ].copy()
    coverage = _coverage_pct(frame, ["temp_max_c"], window_duration)
    if (
        window_duration < MIN_POST_WINDOW_S
        or not np.isfinite(coverage)
        or coverage < MIN_POST_COVERAGE_PCT
    ):
        return np.nan, np.nan, window_duration, coverage
    peak, peak_time = _first_peak(frame, "temp_max_c")
    lag = (
        float((peak_time - stage.end).total_seconds())
        if peak_time is not None
        else np.nan
    )
    return peak, lag, window_duration, coverage


def _correlation(frame: pd.DataFrame, left: str, right: str) -> float:
    values = frame[[left, right]].dropna()
    if len(values) < 2 or values[left].nunique() < 2 or values[right].nunique() < 2:
        return np.nan
    return float(values[left].corr(values[right]))


def _stage_note(day_code: str, stage_key: str) -> str:
    notes: list[str] = []
    if day_code == "T2" and stage_key == "discharge1":
        notes.append("阶段开始后约17.6秒无BMS温度；开始温度取窗口内后续有效值中位数")
    if day_code == "T3":
        notes.append("电表同秒重复已按既有口径聚合")
    if day_code == "T4" and stage_key == "charge2":
        notes.append("BMS温度约18:14:59结束，阶段末约224秒温度缺测；未外推或前向填充")
    return "；".join(notes)


def compute_stage_row(day: DayData, stage: Stage) -> dict[str, object]:
    """计算一个阶段的完整宽表记录。"""

    frame = stage_frame(day, stage)
    duration_s = float((stage.end - stage.start).total_seconds())
    stage_index = list(day.config.stages).index(stage)
    previous = day.config.stages[stage_index - 1] if stage_index > 0 else None
    rest_s = float((stage.start - previous.end).total_seconds()) if previous else np.nan

    row: dict[str, object] = {
        "day_code": day.config.code,
        "date": day.config.day.isoformat(),
        "stage_key": stage.key,
        "cycle_no": stage.cycle,
        "direction": stage.kind,
        "stage_start_bjt": stage.start.strftime("%Y-%m-%d %H:%M:%S"),
        "stage_end_bjt": stage.end.strftime("%Y-%m-%d %H:%M:%S"),
        "duration_s": duration_s,
        "storage_abs_energy_kwh": trapezoid_energy_kwh(
            frame, "storage_power_kw", absolute=True
        ),
        "rest_since_previous_stage_s": rest_s,
        "known_condition_or_anomaly_note": _stage_note(day.config.code, stage.key),
        "temperature_coverage_pct": _coverage_pct(
            frame,
            ["temp_mean_c", "temp_max_c", "temp_min_c", "temp_delta_c"],
            duration_s,
        ),
        "liquid_coverage_pct": _coverage_pct(
            frame,
            ["ambient_c", "water_in_c", "water_out_c", "compressor_rpm"],
            duration_s,
        ),
        "meter_coverage_pct": _coverage_pct(
            frame,
            ["storage_power_kw", "ac_power_kw", "liquid_power_kw"],
            duration_s,
        ),
    }

    domains = {
        "temperature": ["temp_mean_c", "temp_max_c", "temp_min_c", "temp_delta_c"],
        "liquid": ["ambient_c", "water_in_c", "water_out_c", "compressor_rpm"],
        "meter": ["liquid_consume_kw", "observable_aux_kw"],
    }
    summaries: dict[tuple[str, str], dict[str, object]] = {}
    for domain, columns in domains.items():
        for side, boundary in (("start", stage.start), ("end", stage.end)):
            summary = _boundary_summary(frame, boundary, side, columns)
            summaries[(domain, side)] = summary
            _apply_boundary_fields(row, domain, side, summary)

    temp_start = summaries[("temperature", "start")]["values"]
    temp_end = summaries[("temperature", "end")]["values"]
    liquid_start = summaries[("liquid", "start")]["values"]
    meter_start = summaries[("meter", "start")]["values"]
    row.update(
        {
            "start_cell_mean_c": temp_start["temp_mean_c"],
            "start_cell_max_c": temp_start["temp_max_c"],
            "start_cell_min_c": temp_start["temp_min_c"],
            "start_cell_delta_c": temp_start["temp_delta_c"],
            "start_ambient_c": liquid_start["ambient_c"],
            "start_batt_inlet_c": liquid_start["water_in_c"],
            "start_batt_outlet_c": liquid_start["water_out_c"],
            "start_compressor_rpm": liquid_start["compressor_rpm"],
            "start_liquid_power_kw": meter_start["liquid_consume_kw"],
            "start_aux_power_kw": meter_start["observable_aux_kw"],
            "delta_end_start_cell_mean_c": (
                temp_end["temp_mean_c"] - temp_start["temp_mean_c"]
            ),
            "delta_end_start_cell_max_c": (
                temp_end["temp_max_c"] - temp_start["temp_max_c"]
            ),
        }
    )

    bms_stage = day.bms.loc[
        day.bms["time"].between(stage.start, stage.end, inclusive="both")
    ]
    peak, peak_time = _first_peak(bms_stage, "temp_max_c")
    row["stage_cell_max_peak_c"] = peak
    row["stage_cell_max_peak_offset_to_end_s"] = (
        float((peak_time - stage.end).total_seconds()) if peak_time is not None else np.nan
    )
    post_peak, post_lag, post_duration, post_coverage = _post_stage_peak(day, stage)
    row["post_stage_cell_max_peak_c"] = post_peak
    row["post_stage_peak_lag_s"] = post_lag
    row["post_stage_window_duration_s"] = post_duration
    row["post_stage_temperature_coverage_pct"] = post_coverage
    row["stage_cell_delta_max_c"] = float(bms_stage["temp_delta_c"].max())

    point_grid = np.asarray(PROGRESS_POINTS, dtype=float)
    max_points = interpolate_valid_runs(frame, "temp_max_c", point_grid)
    mean_points = interpolate_valid_runs(frame, "temp_mean_c", point_grid)
    for index, point in enumerate(PROGRESS_POINTS):
        row[f"p{point}_cell_max_c"] = float(max_points[index])
        row[f"p{point}_cell_mean_c"] = float(mean_points[index])

    for quarter, lower, upper in QUARTERS:
        qframe = frame.loc[
            frame["energy_progress_pct"].between(lower, upper, inclusive="both")
        ].copy()
        qduration = (
            float((qframe["time"].iloc[-1] - qframe["time"].iloc[0]).total_seconds())
            if len(qframe) >= 2
            else 0.0
        )
        slope, valid_samples = _linear_slope_c_per_h(qframe, "temp_mean_c")
        row[f"{quarter}_cell_mean_slope_c_per_h"] = slope
        row[f"{quarter}_temperature_valid_samples"] = valid_samples
        row[f"{quarter}_duration_s"] = qduration
        quarter_inlet_mean = _time_weighted_mean(qframe, "water_in_c")
        row[f"{quarter}_batt_inlet_mean_c"] = quarter_inlet_mean
        row[f"{quarter}_batt_inlet_signed_bias_to_22c_c"] = quarter_inlet_mean - 22.0
        row[f"{quarter}_batt_outlet_mean_c"] = _time_weighted_mean(
            qframe, "water_out_c"
        )
        row[f"{quarter}_compressor_mean_rpm"] = _time_weighted_mean(
            qframe, "compressor_rpm"
        )
        row[f"{quarter}_compressor_max_rpm"] = float(qframe["compressor_rpm"].max())
        row[f"{quarter}_compressor_runtime_pct"] = _runtime_pct(
            qframe, "compressor_rpm"
        )
        row[f"{quarter}_compressor_coverage_pct"] = _coverage_pct(
            qframe, ["compressor_rpm"], qduration
        )
        row[f"{quarter}_liquid_power_mean_kw"] = _time_weighted_mean(
            qframe, "liquid_consume_kw"
        )
        row[f"{quarter}_liquid_power_max_kw"] = float(
            qframe["liquid_consume_kw"].max()
        )
        row[f"{quarter}_liquid_energy_kwh"] = _positive_energy_kwh(
            qframe, "liquid_consume_kw"
        )
        row[f"{quarter}_liquid_power_coverage_pct"] = _coverage_pct(
            qframe, ["liquid_consume_kw"], qduration
        )

    inlet_mean = _time_weighted_mean(frame, "water_in_c")
    row.update(
        {
            "batt_inlet_mean_c": inlet_mean,
            "batt_inlet_min_c": float(frame["water_in_c"].min()),
            "batt_inlet_max_c": float(frame["water_in_c"].max()),
            "batt_inlet_signed_bias_to_22c_c": inlet_mean - 22.0,
            "batt_inlet_mae_to_22c_c": _time_weighted_mean(
                frame.assign(water_in_abs_error=(frame["water_in_c"] - 22.0).abs()),
                "water_in_abs_error",
            ),
            "water_delta_mean_c": _time_weighted_mean(frame, "water_delta_c"),
            "water_delta_p95_c": float(frame["water_delta_c"].quantile(0.95)),
            "water_delta_max_c": float(frame["water_delta_c"].max()),
        }
    )

    liquid_energy = _positive_energy_kwh(frame, "liquid_consume_kw")
    aux_energy = _positive_energy_kwh(frame, "observable_aux_kw")
    storage_energy = float(row["storage_abs_energy_kwh"])
    row.update(
        {
            "liquid_energy_kwh": liquid_energy,
            "aux_energy_kwh": aux_energy,
            "liquid_energy_per_storage_energy": liquid_energy / storage_energy,
            "aux_energy_per_storage_energy": aux_energy / storage_energy,
            "rpm_liquid_pair_coverage_pct": _coverage_pct(
                frame, ["compressor_rpm", "liquid_consume_kw"], duration_s
            ),
            "rpm_aux_pair_coverage_pct": _coverage_pct(
                frame, ["compressor_rpm", "observable_aux_kw"], duration_s
            ),
            "rpm_liquid_corr": _correlation(
                frame, "compressor_rpm", "liquid_consume_kw"
            ),
            "rpm_aux_corr": _correlation(
                frame, "compressor_rpm", "observable_aux_kw"
            ),
        }
    )
    return row


def build_stage_table(day_codes: Iterable[str] = ("T2", "T3", "T4")) -> pd.DataFrame:
    """只读加载指定日期并生成固定字段顺序的 12 阶段宽表。"""

    rows: list[dict[str, object]] = []
    for code in day_codes:
        day = load_day(code)
        rows.extend(compute_stage_row(day, stage) for stage in day.config.stages)
    return pd.DataFrame(rows).reindex(columns=stage_table_columns())


def _format_markdown_value(value: object) -> str:
    if pd.isna(value):
        return "NA"
    if isinstance(value, (float, np.floating)):
        return f"{float(value):.6f}".rstrip("0").rstrip(".")
    return str(value).replace("|", "\\|").replace("\n", " ")


def _markdown_table(frame: pd.DataFrame, columns: Sequence[str]) -> str:
    header = "| " + " | ".join(columns) + " |"
    separator = "| " + " | ".join("---" for _ in columns) + " |"
    rows = [header, separator]
    for _, record in frame.loc[:, list(columns)].iterrows():
        rows.append(
            "| "
            + " | ".join(_format_markdown_value(record[column]) for column in columns)
            + " |"
        )
    return "\n".join(rows)


def markdown_section_contract() -> list[tuple[str, list[str], list[str]]]:
    """返回人工审阅版的分组、行标识和展示字段合同。"""

    full_key = ["day_code", "stage_key", "cycle_no", "direction"]
    short_key = ["day_code", "stage_key"]
    boundary: list[str] = []
    for domain in ("temperature", "liquid", "meter"):
        for side in ("start", "end"):
            boundary.extend(
                [
                    f"{domain}_{side}_boundary_method",
                    f"{domain}_{side}_valid_samples",
                    f"{domain}_{side}_nearest_offset_s",
                ]
            )
    return [
        (
            "基本信息、阶段能量与覆盖",
            full_key,
            [
                "date",
                "stage_start_bjt",
                "stage_end_bjt",
                "duration_s",
                "storage_abs_energy_kwh",
                "rest_since_previous_stage_s",
                "temperature_coverage_pct",
                "liquid_coverage_pct",
                "meter_coverage_pct",
                "known_condition_or_anomaly_note",
            ],
        ),
        ("边界取值证据", full_key, boundary),
        (
            "阶段开始热状态",
            short_key,
            [
                *[column for column in stage_table_columns() if column.startswith("start_")],
                "start_aux_minus_liquid_power_kw",
            ],
        ),
        (
            "阶段热响应与能量进度温度",
            short_key,
            [
                column
                for column in stage_table_columns()
                if column.startswith("delta_end_")
                or column.startswith("stage_cell_")
                or column.startswith("post_stage_")
                or column.startswith("p25_")
                or column.startswith("p50_")
                or column.startswith("p75_")
                or column.startswith("p100_")
                if column != "post_stage_temperature_coverage_pct"
            ],
        ),
        (
            "四分段升温速率",
            short_key,
            [
                column
                for column in stage_table_columns()
                if "cell_mean_slope" in column
                or (column.startswith(tuple(q[0] for q in QUARTERS)) and column.endswith("duration_s"))
            ],
        ),
        (
            "进水与进出水温差",
            short_key,
            [
                column
                for column in stage_table_columns()
                if column.startswith("batt_inlet_")
                or column.startswith("water_delta_")
                or (
                    column.startswith(tuple(q[0] for q in QUARTERS))
                    and ("_batt_inlet_" in column or "_batt_outlet_" in column)
                )
            ],
        ),
        (
            "四分段压缩机响应",
            short_key,
            [
                column
                for column in stage_table_columns()
                if "_compressor_" in column and not column.endswith("_compressor_coverage_pct")
            ],
        ),
        (
            "四分段液冷功率与耗电",
            short_key,
            [
                column
                for column in stage_table_columns()
                if column.startswith(tuple(q[0] for q in QUARTERS))
                and (
                    column.endswith("_compressor_mean_rpm")
                    or "liquid_energy" in column
                    or ("liquid_power" in column and not column.endswith("_liquid_power_coverage_pct"))
                )
            ],
        ),
        (
            "阶段能耗强度与转速同步关系",
            short_key,
            [
                "liquid_energy_kwh",
                "aux_energy_kwh",
                "liquid_energy_per_storage_energy",
                "aux_energy_per_storage_energy",
                "rpm_liquid_corr",
                "rpm_aux_corr",
            ],
        ),
    ]


def render_markdown(frame: pd.DataFrame) -> str:
    """把同一宽表按人工审阅合同拆为分组 Markdown。"""

    display_frame = frame.copy()
    display_frame["start_aux_minus_liquid_power_kw"] = (
        display_frame["start_aux_power_kw"] - display_frame["start_liquid_power_kw"]
    )
    blocks = [
        "# 分析2：T2、T3、T4 三天十二阶段指标总表",
        "",
        "本文件由同名 CSV 的完整119列按人工审阅需要分组展示，部分审计列仅保留在CSV。表头保留机器字段名；单位和口径见《分析2.md》及步骤01字段合同。`NA` 表示不可用，不等于0。累计电量比例是阶段能量进度，不是实测SOC。",
        "",
        "`start_aux_minus_liquid_power_kw` 是仅用于本Markdown展示的派生列，严格等于 `start_aux_power_kw - start_liquid_power_kw`；不新增或改变CSV字段。",
    ]
    for title, key, columns in markdown_section_contract():
        unique_columns = [column for column in columns if column not in key]
        blocks.extend(
            ["", f"## {title}", "", _markdown_table(display_frame, [*key, *unique_columns])]
        )
    return "\n".join(blocks) + "\n"


def _atomic_write_csv(frame: pd.DataFrame, path: Path) -> None:
    part = path.with_name(f".{path.name}.part")
    frame.to_csv(part, index=False, encoding="utf-8-sig", na_rep="")
    part.replace(path)


def _atomic_write_text(text: str, path: Path) -> None:
    part = path.with_name(f".{path.name}.part")
    part.write_text(text, encoding="utf-8")
    part.replace(path)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument(
        "--markdown-only",
        action="store_true",
        help="只重新生成Markdown审阅版，不写入或替换正式CSV",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    output_dir = ensure_safe_output_dir(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    frame = build_stage_table(DAY_CONFIGS)
    csv_path = output_dir / CSV_NAME
    markdown_path = output_dir / MARKDOWN_NAME
    if not args.markdown_only:
        _atomic_write_csv(frame, csv_path)
    _atomic_write_text(render_markdown(frame), markdown_path)
    if not args.markdown_only:
        print(f"已生成：{csv_path}")
    else:
        print(f"未写入CSV（--markdown-only）：{csv_path}")
    print(f"已生成：{markdown_path}")
    print(f"行数={len(frame)}，列数={len(frame.columns)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
