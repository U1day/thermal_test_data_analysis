"""18、19、20日热管理第一轮绘图的公共数据处理。

本模块只读原始 CSV。所有时间统一为无时区标记的北京时间，电表同秒
重复记录先聚合，再作为多源对齐和阶段积分的主时间轴。
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd


BASE_DIR = Path(__file__).resolve().parent
DATA_ROOT = BASE_DIR.parent / "data"
DEFAULT_OUTPUT_DIR = BASE_DIR / "outputs" / "绘图1"
ALIGN_TOLERANCE = pd.Timedelta(milliseconds=600)
PROGRESS_GRID = np.linspace(0.0, 100.0, 201)

METER_COLUMNS = [
    "时间戳",
    "AC箱有功功率",
    "AC箱正向有功电能",
    "储能有功功率",
    "储能正向有功电能",
    "液冷机有功功率",
    "液冷机正向有功电能",
]
METER_INTERNAL_COLUMNS = [
    "time",
    "ac_power_kw",
    "ac_forward_energy_kwh",
    "storage_power_kw",
    "storage_forward_energy_kwh",
    "liquid_power_kw",
    "liquid_forward_energy_kwh",
]


@dataclass(frozen=True)
class Stage:
    """一个人工确认的充电或放电阶段。"""

    key: str
    label: str
    kind: str
    cycle: int
    start: pd.Timestamp
    end: pd.Timestamp


@dataclass(frozen=True)
class DayConfig:
    """一天的源文件、日期和固定阶段配置。"""

    code: str
    day: date
    liquid_path: Path
    bms_single_path: Path
    meter_path: Path
    stages: tuple[Stage, ...]


@dataclass
class DayData:
    """一天经过清洗和对齐后的数据及审计信息。"""

    config: DayConfig
    meter: pd.DataFrame
    bms: pd.DataFrame
    liquid: pd.DataFrame
    aligned: pd.DataFrame
    audit: dict[str, object]


def _stage(
    key: str,
    label: str,
    kind: str,
    cycle: int,
    start: str,
    end: str,
) -> Stage:
    return Stage(key, label, kind, cycle, pd.Timestamp(start), pd.Timestamp(end))


DAY_CONFIGS: dict[str, DayConfig] = {
    "T2": DayConfig(
        code="T2",
        day=date(2026, 11, 18),
        liquid_path=DATA_ROOT / "26-11-18测试数据_raw" / "T2_20261118101333.csv",
        bms_single_path=DATA_ROOT
        / "26-11-18测试数据_raw"
        / "T2ems.bmsSingle_261119115945.csv",
        meter_path=DATA_ROOT
        / "26-11-18测试数据_raw"
        / "T2meter-power-record.csv",
        stages=(
            _stage(
                "discharge1",
                "第一次放电",
                "discharge",
                1,
                "2026-11-18 10:19:43",
                "2026-11-18 12:10:28",
            ),
            _stage(
                "charge1",
                "第一次充电",
                "charge",
                1,
                "2026-11-18 12:11:17",
                "2026-11-18 14:14:47",
            ),
            _stage(
                "discharge2",
                "第二次放电",
                "discharge",
                2,
                "2026-11-18 14:15:03",
                "2026-11-18 16:06:38",
            ),
            _stage(
                "charge2",
                "第二次充电",
                "charge",
                2,
                "2026-11-18 16:21:23",
                "2026-11-18 18:25:05",
            ),
        ),
    ),
    "T3": DayConfig(
        code="T3",
        day=date(2026, 11, 19),
        liquid_path=DATA_ROOT / "26-11-19测试数据_raw" / "T3_20261119094935.csv",
        bms_single_path=DATA_ROOT
        / "26-11-19测试数据_raw"
        / "T3ems.bmsSingle_261119181259.csv",
        meter_path=DATA_ROOT
        / "26-11-19测试数据_raw"
        / "T3meter-power-record.csv",
        stages=(
            _stage(
                "discharge1",
                "第一次放电",
                "discharge",
                1,
                "2026-11-19 09:50:39",
                "2026-11-19 11:41:31",
            ),
            _stage(
                "charge1",
                "第一次充电",
                "charge",
                1,
                "2026-11-19 11:56:13",
                "2026-11-19 13:59:39",
            ),
            _stage(
                "discharge2",
                "第二次放电",
                "discharge",
                2,
                "2026-11-19 13:59:47",
                "2026-11-19 15:51:25",
            ),
            _stage(
                "charge2",
                "第二次充电",
                "charge",
                2,
                "2026-11-19 16:02:05",
                "2026-11-19 18:05:45",
            ),
        ),
    ),
    "T4": DayConfig(
        code="T4",
        day=date(2026, 11, 20),
        liquid_path=DATA_ROOT / "26-11-20测试数据_raw" / "T4_20261120095628.csv",
        bms_single_path=DATA_ROOT
        / "26-11-20测试数据_raw"
        / "T4ems.bmsSingle_261120182324.csv",
        meter_path=DATA_ROOT
        / "26-11-20测试数据_raw"
        / "T4meter-power-record.csv",
        stages=(
            _stage(
                "discharge1",
                "第一次放电",
                "discharge",
                1,
                "2026-11-20 09:57:57",
                "2026-11-20 11:48:53",
            ),
            _stage(
                "charge1",
                "第一次充电",
                "charge",
                1,
                "2026-11-20 12:03:53",
                "2026-11-20 14:07:17",
            ),
            _stage(
                "discharge2",
                "第二次放电",
                "discharge",
                2,
                "2026-11-20 14:07:31",
                "2026-11-20 15:59:17",
            ),
            _stage(
                "charge2",
                "第二次充电",
                "charge",
                2,
                "2026-11-20 16:15:15",
                "2026-11-20 18:18:43",
            ),
        ),
    ),
}


def _require_source(path: Path) -> None:
    if not path.is_file():
        raise FileNotFoundError(f"缺少输入文件：{path}")


def ensure_safe_output_dir(output_dir: Path) -> Path:
    """拒绝把任务产物写入原始数据目录。"""

    resolved = output_dir.resolve()
    data_root = DATA_ROOT.resolve()
    if resolved == data_root or data_root in resolved.parents:
        raise ValueError(f"输出目录不能位于原始数据目录内：{resolved}")
    return resolved


def load_meter(config: DayConfig) -> tuple[pd.DataFrame, dict[str, object]]:
    """流式读取电表CSV，清理内存中的NUL并聚合同秒记录。"""

    _require_source(config.meter_path)
    target_rows: list[list[object]] = []
    whole_rows = 0
    malformed_rows = 0
    target_numeric_invalid_rows = 0
    nul_count = 0

    with config.meter_path.open("r", encoding="utf-8-sig", newline="") as handle:

        def cleaned_lines() -> Iterable[str]:
            nonlocal nul_count
            for line in handle:
                nul_count += line.count("\x00")
                yield line.replace("\x00", "")

        reader = csv.reader(cleaned_lines())
        header = next(reader)
        if header != METER_COLUMNS:
            raise ValueError(f"电表表头不符合预期：{header!r}")

        for row in reader:
            whole_rows += 1
            if len(row) != len(METER_COLUMNS):
                malformed_rows += 1
                continue
            try:
                timestamp = pd.Timestamp(row[0])
            except (TypeError, ValueError):
                malformed_rows += 1
                continue
            if timestamp.date() != config.day:
                continue
            try:
                numeric = [float(value) for value in row[1:]]
            except (TypeError, ValueError):
                target_numeric_invalid_rows += 1
                continue
            target_rows.append([timestamp, *numeric])

    raw = pd.DataFrame(target_rows, columns=METER_INTERNAL_COLUMNS)
    if raw.empty:
        raise ValueError(f"电表文件不含目标日期 {config.day.isoformat()}：{config.meter_path}")
    raw = raw.sort_values("time", kind="stable").reset_index(drop=True)

    group_sizes = raw.groupby("time", sort=False).size()
    duplicate_groups = int((group_sizes > 1).sum())
    duplicate_rows = int((group_sizes - 1).clip(lower=0).sum())
    aggregation = {
        "ac_power_kw": "mean",
        "ac_forward_energy_kwh": "last",
        "storage_power_kw": "mean",
        "storage_forward_energy_kwh": "last",
        "liquid_power_kw": "mean",
        "liquid_forward_energy_kwh": "last",
    }
    meter = raw.groupby("time", as_index=False, sort=True).agg(aggregation)
    meter["time"] = meter["time"].astype("datetime64[ns]")

    audit = {
        "path": str(config.meter_path),
        "whole_file_rows": whole_rows,
        "malformed_rows": malformed_rows,
        "target_numeric_invalid_rows": target_numeric_invalid_rows,
        "nul_removed_in_memory": nul_count,
        "target_rows_before_aggregation": int(len(raw)),
        "target_rows_after_aggregation": int(len(meter)),
        "duplicate_timestamp_groups": duplicate_groups,
        "duplicate_rows_removed_by_aggregation": duplicate_rows,
        "time_min": meter["time"].min().isoformat(),
        "time_max": meter["time"].max().isoformat(),
    }
    return meter, audit


def _parse_temperature_array(value: str) -> np.ndarray:
    parsed = json.loads(value)
    if not isinstance(parsed, list) or len(parsed) != 140:
        raise ValueError(f"signalTemp长度不是140：{len(parsed) if isinstance(parsed, list) else '非列表'}")
    array = np.asarray(parsed, dtype=float)
    valid = np.isfinite(array) & (array > -40.0) & (array <= 100.0)
    array[~valid] = np.nan
    return array


def load_bms_single(config: DayConfig) -> tuple[pd.DataFrame, dict[str, object]]:
    """读取140点温度，计算全柜和5个PACK的温度统计。"""

    _require_source(config.bms_single_path)
    frames: list[pd.DataFrame] = []
    invalid_length_rows = 0
    rows_with_less_than_140_valid = 0
    pack_short_rows = np.zeros(5, dtype=int)

    chunks = pd.read_csv(
        config.bms_single_path,
        encoding="utf-8-sig",
        usecols=["time", "signalTemp"],
        chunksize=5000,
    )
    for chunk in chunks:
        arrays: list[np.ndarray] = []
        kept_times: list[str] = []
        for timestamp, value in zip(chunk["time"], chunk["signalTemp"], strict=True):
            try:
                array = _parse_temperature_array(value)
            except (json.JSONDecodeError, TypeError, ValueError):
                invalid_length_rows += 1
                continue
            valid_count = int(np.isfinite(array).sum())
            rows_with_less_than_140_valid += int(valid_count < 140)
            for pack_index in range(5):
                pack = array[pack_index * 28 : (pack_index + 1) * 28]
                pack_short_rows[pack_index] += int(np.isfinite(pack).sum() < 28)
            arrays.append(array)
            kept_times.append(timestamp)

        if not arrays:
            continue
        matrix = np.vstack(arrays)
        result: dict[str, object] = {
            "time": pd.to_datetime(kept_times, utc=True)
            .tz_convert("Asia/Shanghai")
            .tz_localize(None),
            "temp_max_c": np.nanmax(matrix, axis=1),
            "temp_mean_c": np.nanmean(matrix, axis=1),
            "temp_min_c": np.nanmin(matrix, axis=1),
        }
        result["temp_delta_c"] = result["temp_max_c"] - result["temp_min_c"]
        for pack_index in range(5):
            pack = matrix[:, pack_index * 28 : (pack_index + 1) * 28]
            result[f"pack{pack_index + 1}_mean_c"] = np.nanmean(pack, axis=1)
            result[f"pack{pack_index + 1}_max_c"] = np.nanmax(pack, axis=1)
        frames.append(pd.DataFrame(result))

    if not frames:
        raise ValueError(f"没有可用的signalTemp记录：{config.bms_single_path}")
    bms = pd.concat(frames, ignore_index=True).sort_values("time", kind="stable")
    if bms["time"].duplicated().any():
        raise ValueError(f"BMS单体数据含重复时间戳：{config.bms_single_path}")

    audit = {
        "path": str(config.bms_single_path),
        "usable_rows": int(len(bms)),
        "invalid_array_rows": invalid_length_rows,
        "rows_with_less_than_140_valid": rows_with_less_than_140_valid,
        "pack_rows_with_less_than_28_valid": pack_short_rows.tolist(),
        "time_min_local": bms["time"].min().isoformat(),
        "time_max_local": bms["time"].max().isoformat(),
        "temperature_min_c": float(bms["temp_min_c"].min()),
        "temperature_max_c": float(bms["temp_max_c"].max()),
    }
    bms["time"] = bms["time"].astype("datetime64[ns]")
    return bms.reset_index(drop=True), audit


def load_liquid(config: DayConfig) -> tuple[pd.DataFrame, dict[str, object]]:
    """读取绘图所需的液冷通道，保持原始高频时间戳。"""

    _require_source(config.liquid_path)
    source_columns = [
        "Time[s]",
        "sGlTm_T_AmbtT",
        "sGlTm_T_BattInT",
        "sGlTm_T_BattOutT",
        "sGITM_r_CmprSpd",
        "sGlTm_X_BattPmpPwmSpdReq",
        "sGlTm_X_Rad1FanPwmSpdReq",
        "sGlTm_X_Rad2FanPwmSpdReq",
        "sGlPmp_X_ActuaRPM",
    ]
    liquid = pd.read_csv(
        config.liquid_path,
        encoding="utf-8-sig",
        usecols=source_columns,
    ).rename(
        columns={
            "Time[s]": "time",
            "sGlTm_T_AmbtT": "ambient_c",
            "sGlTm_T_BattInT": "water_in_c",
            "sGlTm_T_BattOutT": "water_out_c",
            "sGITM_r_CmprSpd": "compressor_rpm",
            "sGlTm_X_BattPmpPwmSpdReq": "battery_pump_request_pct",
            "sGlTm_X_Rad1FanPwmSpdReq": "fan1_request_pct",
            "sGlTm_X_Rad2FanPwmSpdReq": "fan2_request_pct",
            "sGlPmp_X_ActuaRPM": "pcs_pump_actual_feedback",
        }
    )
    liquid["time"] = pd.to_datetime(liquid["time"], errors="raise")
    liquid["time"] = liquid["time"].astype("datetime64[ns]")
    for column in (
        "ambient_c",
        "water_in_c",
        "water_out_c",
        "compressor_rpm",
        "battery_pump_request_pct",
        "fan1_request_pct",
        "fan2_request_pct",
        "pcs_pump_actual_feedback",
    ):
        liquid[column] = pd.to_numeric(liquid[column], errors="coerce")
    liquid = liquid.sort_values("time", kind="stable").reset_index(drop=True)
    if liquid["time"].duplicated().any():
        raise ValueError(f"液冷数据含重复时间戳：{config.liquid_path}")

    audit = {
        "path": str(config.liquid_path),
        "rows": int(len(liquid)),
        "time_min": liquid["time"].min().isoformat(),
        "time_max": liquid["time"].max().isoformat(),
        "missing": {
            column: int(liquid[column].isna().sum())
            for column in (
                "ambient_c",
                "water_in_c",
                "water_out_c",
                "compressor_rpm",
                "battery_pump_request_pct",
                "fan1_request_pct",
                "fan2_request_pct",
                "pcs_pump_actual_feedback",
            )
        },
    }
    return liquid, audit


def _align_sources(
    meter: pd.DataFrame,
    bms: pd.DataFrame,
    liquid: pd.DataFrame,
) -> pd.DataFrame:
    aligned = pd.merge_asof(
        meter.sort_values("time"),
        bms.sort_values("time"),
        on="time",
        direction="nearest",
        tolerance=ALIGN_TOLERANCE,
    )
    aligned = pd.merge_asof(
        aligned.sort_values("time"),
        liquid.sort_values("time"),
        on="time",
        direction="nearest",
        tolerance=ALIGN_TOLERANCE,
    )
    aligned["water_delta_c"] = aligned["water_out_c"] - aligned["water_in_c"]
    aligned["liquid_consume_kw"] = (-aligned["liquid_power_kw"]).clip(lower=0.0)
    aligned["observable_aux_kw"] = aligned["ac_power_kw"].clip(lower=0.0) + aligned[
        "liquid_consume_kw"
    ]
    return aligned


def _epoch_seconds(time_series: pd.Series) -> np.ndarray:
    """显式转为纳秒分辨率，避免不同pandas版本的内部时间单位差异。"""

    return (
        time_series.to_numpy(dtype="datetime64[ns]").astype(np.int64) / 1_000_000_000.0
    )


def load_day(code: str) -> DayData:
    """加载一天的三个绘图数据源并形成统一秒级主表。"""

    try:
        config = DAY_CONFIGS[code.upper()]
    except KeyError as exc:
        choices = "、".join(sorted(DAY_CONFIGS))
        raise ValueError(f"未知日期代码：{code}，可选{choices}") from exc
    meter, meter_audit = load_meter(config)
    bms, bms_audit = load_bms_single(config)
    liquid, liquid_audit = load_liquid(config)
    aligned = _align_sources(meter, bms, liquid)
    audit = {
        "code": config.code,
        "date": config.day.isoformat(),
        "meter": meter_audit,
        "bms_single": bms_audit,
        "liquid": liquid_audit,
        "alignment": {
            "tolerance_seconds": ALIGN_TOLERANCE.total_seconds(),
            "rows": int(len(aligned)),
            "temperature_unmatched": int(aligned["temp_max_c"].isna().sum()),
            "liquid_unmatched": int(aligned["water_in_c"].isna().sum()),
        },
    }
    return DayData(config, meter, bms, liquid, aligned, audit)


def trapezoid_energy_kwh(
    frame: pd.DataFrame,
    power_column: str,
    *,
    absolute: bool = False,
    consume_negative: bool = False,
) -> float:
    """使用实际时间差对功率做梯形积分，返回kWh。"""

    if len(frame) < 2:
        return 0.0
    values = frame[power_column].to_numpy(dtype=float)
    if absolute:
        values = np.abs(values)
    if consume_negative:
        values = np.maximum(-values, 0.0)
    seconds = _epoch_seconds(frame["time"])
    dt_hours = np.diff(seconds) / 3600.0
    valid = np.isfinite(values[:-1]) & np.isfinite(values[1:]) & (dt_hours >= 0.0)
    energy = ((values[:-1] + values[1:]) * 0.5 * dt_hours)[valid].sum()
    return float(energy)


def stage_frame(day: DayData, stage: Stage) -> pd.DataFrame:
    """截取阶段并增加0～100%的累计电量比例（不是实测SOC）。"""

    frame = day.aligned.loc[
        day.aligned["time"].between(stage.start, stage.end, inclusive="both")
    ].copy()
    if len(frame) < 2:
        raise ValueError(f"阶段数据不足：{day.config.code} {stage.label}")
    power = np.abs(frame["storage_power_kw"].to_numpy(dtype=float))
    seconds = _epoch_seconds(frame["time"])
    increments = (power[:-1] + power[1:]) * 0.5 * np.diff(seconds) / 3600.0
    cumulative = np.concatenate(([0.0], np.cumsum(increments)))
    total = float(cumulative[-1])
    if not np.isfinite(total) or total <= 0.0:
        raise ValueError(f"阶段累计电量无效：{day.config.code} {stage.label} = {total}")
    frame["energy_progress_pct"] = cumulative / total * 100.0
    return frame


def interpolate_valid_runs(
    frame: pd.DataFrame,
    value_column: str,
    grid: np.ndarray = PROGRESS_GRID,
    *,
    max_time_gap_seconds: float = 2.1,
) -> np.ndarray:
    """只在连续有效片段内部插值，不跨NaN或长时间空档。"""

    output = np.full(grid.shape, np.nan, dtype=float)
    time_seconds = _epoch_seconds(frame["time"])
    progress = frame["energy_progress_pct"].to_numpy(dtype=float)
    values = frame[value_column].to_numpy(dtype=float)
    valid = np.isfinite(progress) & np.isfinite(values)
    run_start: int | None = None

    def fill_run(start: int, stop: int) -> None:
        run_progress = progress[start:stop]
        run_values = values[start:stop]
        run_valid = np.isfinite(run_progress) & np.isfinite(run_values)
        run_progress = run_progress[run_valid]
        run_values = run_values[run_valid]
        if len(run_progress) < 2:
            return
        unique_progress, unique_index = np.unique(run_progress, return_index=True)
        unique_values = run_values[unique_index]
        if len(unique_progress) < 2:
            return
        mask = (grid >= unique_progress[0]) & (grid <= unique_progress[-1])
        output[mask] = np.interp(grid[mask], unique_progress, unique_values)

    for index in range(len(frame)):
        long_gap = (
            index > 0
            and time_seconds[index] - time_seconds[index - 1] > max_time_gap_seconds
        )
        if long_gap and run_start is not None:
            fill_run(run_start, index)
            run_start = None
        if valid[index] and run_start is None:
            run_start = index
        elif not valid[index] and run_start is not None:
            fill_run(run_start, index)
            run_start = None
    if run_start is not None:
        fill_run(run_start, len(frame))
    return output


def stage_statistics(day: DayData) -> dict[str, dict[str, object]]:
    """给出绘图标注和机器复核所需的阶段统计。"""

    results: dict[str, dict[str, object]] = {}
    for stage in day.config.stages:
        frame = stage_frame(day, stage)
        storage_energy = trapezoid_energy_kwh(frame, "storage_power_kw", absolute=True)
        liquid_energy = trapezoid_energy_kwh(
            frame, "liquid_power_kw", consume_negative=True
        )
        counter_delta = float(
            frame["storage_forward_energy_kwh"].iloc[-1]
            - frame["storage_forward_energy_kwh"].iloc[0]
        )
        results[stage.key] = {
            "label": stage.label,
            "kind": stage.kind,
            "cycle": stage.cycle,
            "start": stage.start.isoformat(),
            "end": stage.end.isoformat(),
            "samples": int(len(frame)),
            "storage_abs_integral_kwh": storage_energy,
            "storage_forward_counter_delta_kwh": counter_delta,
            "liquid_consume_integral_kwh": liquid_energy,
            "temperature_unmatched": int(frame["temp_max_c"].isna().sum()),
            "liquid_unmatched": int(frame["water_in_c"].isna().sum()),
        }
    return results


def check_day(code: str) -> dict[str, object]:
    """真实数据只读试运行入口，不生成任何文件。"""

    day = load_day(code)
    return {"audit": day.audit, "stages": stage_statistics(day)}
