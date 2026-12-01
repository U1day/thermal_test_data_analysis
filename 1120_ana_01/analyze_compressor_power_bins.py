"""生成《分析2》压缩机实际转速档位—功率分箱统计表。

本脚本只生成分箱表及计算元数据，不生成双子图。稳定样本要求压缩机
档位、电池泵请求、两个风扇请求及PCS泵实际反馈连续30秒保持不变。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Callable, Iterable

import numpy as np
import pandas as pd

from thermal_round1_data import DAY_CONFIGS, ensure_safe_output_dir, load_day, stage_frame


BASE_DIR = Path(__file__).resolve().parent
DEFAULT_OUTPUT_DIR = BASE_DIR / "outputs" / "分析2"
CSV_NAME = "分析2_压缩机转速功率分箱统计表.csv"
MARKDOWN_NAME = "分析2_压缩机转速功率分箱统计表.md"
METADATA_NAME = "分析2_压缩机转速功率分箱_分析元数据.json"
MAX_GAP_S = 2.1
MIN_BIN_DURATION_S = 60.0
STABLE_SECONDS = 30.0
LAG_SCAN_SECONDS = tuple(range(-10, 11))
LAG_MIN_IMPROVEMENT = 0.002
STATE_COLUMNS = (
    "battery_pump_request_pct",
    "fan1_request_pct",
    "fan2_request_pct",
    "pcs_pump_actual_feedback",
)
POWER_COLUMNS = ("liquid_consume_kw", "observable_aux_kw")
STRATA = {
    "t2": lambda frame: frame["day_code"].eq("T2"),
    "t3": lambda frame: frame["day_code"].eq("T3"),
    "t4": lambda frame: frame["day_code"].eq("T4"),
    "charge": lambda frame: frame["direction"].eq("charge"),
    "discharge": lambda frame: frame["direction"].eq("discharge"),
    "cycle1": lambda frame: frame["cycle_no"].eq(1),
    "cycle2": lambda frame: frame["cycle_no"].eq(2),
}


def bin_table_columns() -> list[str]:
    columns = [
        "bin_order",
        "binning_method",
        "rpm_bin_label",
        "rpm_lower_inclusive",
        "rpm_upper_exclusive",
        "rpm_actual_median",
        "applied_power_lag_s",
        "comparison_eligible",
        "comparison_ineligible_reason",
        "stable30s_comparison_eligible",
        "stable30s_comparison_ineligible_reason",
    ]
    for scope in ("all", "stable30s"):
        columns.extend(
            [
                f"{scope}_sample_count",
                f"{scope}_valid_duration_s",
                f"{scope}_date_count",
                f"{scope}_stage_count",
                f"{scope}_liquid_power_mean_kw",
                f"{scope}_liquid_power_median_kw",
                f"{scope}_liquid_power_p10_kw",
                f"{scope}_liquid_power_p90_kw",
                f"{scope}_aux_power_mean_kw",
                f"{scope}_aux_power_median_kw",
                f"{scope}_aux_power_p10_kw",
                f"{scope}_aux_power_p90_kw",
                f"{scope}_runtime_share_pct",
                f"{scope}_liquid_energy_kwh",
                f"{scope}_liquid_energy_share_pct",
            ]
        )
    columns.extend(
        [
            "battery_pump_state_summary",
            "fan1_state_summary",
            "fan2_state_summary",
            "pcs_pump_actual_state_summary",
            "actuator_state_comparable_to_0rpm",
            "baseline_valid",
            "baseline_invalid_reason",
            "baseline_liquid_power_kw",
            "compressor_incremental_power_proxy_kw",
        ]
    )
    for stratum in STRATA:
        columns.extend(
            [
                f"{stratum}_valid_duration_s",
                f"{stratum}_liquid_power_median_kw",
            ]
        )
    columns.extend(["cross_day_median_range_kw", "stratified_stability_note"])
    return columns


def _epoch_seconds(series: pd.Series) -> np.ndarray:
    return series.to_numpy(dtype="datetime64[ns]").astype(np.int64) / 1_000_000_000.0


def _load_stage_frames() -> list[pd.DataFrame]:
    frames: list[pd.DataFrame] = []
    needed = ["time", "compressor_rpm", *STATE_COLUMNS, *POWER_COLUMNS]
    for code in DAY_CONFIGS:
        day = load_day(code)
        for stage in day.config.stages:
            frame = stage_frame(day, stage).loc[:, needed].copy()
            frame["day_code"] = code
            frame["stage_key"] = stage.key
            frame["stage_id"] = f"{code}_{stage.key}"
            frame["direction"] = stage.kind
            frame["cycle_no"] = stage.cycle
            frames.append(frame)
    return frames


def _pair_at_lag(frame: pd.DataFrame, lag_s: int) -> pd.DataFrame:
    """配对 rpm(t) 与 power(t+lag)，正滞后表示功率晚于转速。"""

    left = frame.drop(columns=list(POWER_COLUMNS))
    right = frame.loc[:, ["time", *POWER_COLUMNS]].copy()
    right["time"] = right["time"] - pd.Timedelta(seconds=lag_s)
    return left.merge(right, on="time", how="inner", validate="one_to_one")


def scan_power_lag(frames: Iterable[pd.DataFrame]) -> dict[str, object]:
    frames = list(frames)
    results: list[dict[str, object]] = []
    for lag in LAG_SCAN_SECONDS:
        paired = pd.concat([_pair_at_lag(frame, lag) for frame in frames], ignore_index=True)
        valid = paired[["compressor_rpm", "liquid_consume_kw"]].dropna()
        correlation = float(valid["compressor_rpm"].corr(valid["liquid_consume_kw"]))
        results.append({"lag_s": lag, "sample_count": int(len(valid)), "correlation": correlation})
    zero = next(item for item in results if item["lag_s"] == 0)
    best = max(results, key=lambda item: item["correlation"])
    improvement = float(best["correlation"] - zero["correlation"])
    applied = (
        int(best["lag_s"])
        if improvement >= LAG_MIN_IMPROVEMENT and abs(int(best["lag_s"])) < max(LAG_SCAN_SECONDS)
        else 0
    )
    return {
        "definition": "positive lag pairs rpm(t) with power(t+lag)",
        "scan": results,
        "zero_lag_correlation": zero["correlation"],
        "best_lag_s": best["lag_s"],
        "best_correlation": best["correlation"],
        "best_improvement_over_zero": improvement,
        "applied_lag_s": applied,
        "application_rule": "apply only if improvement >= 0.002 and optimum is not scan boundary",
    }


def _select_binning(samples: pd.DataFrame) -> dict[str, object]:
    rpm = samples["compressor_rpm"].dropna().to_numpy(dtype=float)
    positive = rpm[rpm > 0.0]
    rounded = np.round(positive / 50.0) * 50.0
    near_50_ratio = float(np.mean(np.abs(positive - rounded) <= 1.0))
    levels = np.unique(np.concatenate(([0.0], rounded))).astype(int)
    if near_50_ratio >= 0.95 and len(levels) <= 40:
        return {
            "method": "actual_level",
            "levels": levels.tolist(),
            "near_50rpm_ratio": near_50_ratio,
            "actual_level_count": int(len(levels)),
        }
    return {
        "method": "250rpm",
        "levels": [],
        "near_50rpm_ratio": near_50_ratio,
        "actual_level_count": int(len(levels)),
    }


def _apply_bins(samples: pd.DataFrame, profile: dict[str, object]) -> pd.DataFrame:
    output = samples.copy()
    rpm = output["compressor_rpm"].to_numpy(dtype=float)
    if profile["method"] == "actual_level":
        output["bin_id"] = np.where(rpm <= 0.0, 0, np.round(rpm / 50.0) * 50.0).astype(int)
        output["rpm_bin_label"] = output["bin_id"].map(lambda value: f"{value} rpm")
    else:
        output["bin_id"] = np.where(rpm <= 0.0, 0, np.floor(rpm / 250.0) * 250.0).astype(int)
        output["rpm_bin_label"] = output["bin_id"].map(
            lambda value: "0 rpm" if value == 0 else f"[{value}, {value + 250}) rpm"
        )
    return output


def _mark_stable_samples(samples: pd.DataFrame) -> pd.DataFrame:
    """标记过去连续30秒转速档位和四类执行器状态均稳定的样本。"""

    groups: list[pd.DataFrame] = []
    for _, frame in samples.groupby("stage_id", sort=False):
        frame = frame.sort_values("time").copy()
        valid = frame[["compressor_rpm", *STATE_COLUMNS]].notna().all(axis=1)
        times = _epoch_seconds(frame["time"])
        dt = np.concatenate(([np.nan], np.diff(times)))
        normalized = pd.DataFrame(
            {
                "bin_id": frame["bin_id"],
                "battery": frame["battery_pump_request_pct"].round(1),
                "fan1": frame["fan1_request_pct"].round(1),
                "fan2": frame["fan2_request_pct"].round(1),
                "pcs": frame["pcs_pump_actual_feedback"].round(0),
            },
            index=frame.index,
        )
        same_state = normalized.eq(normalized.shift()).all(axis=1).to_numpy()
        continuous = same_state & valid.to_numpy() & valid.shift(fill_value=False).to_numpy()
        continuous &= np.isfinite(dt) & (dt >= 0.0) & (dt <= MAX_GAP_S)
        segment = (~continuous).cumsum()
        first_time = pd.Series(times, index=frame.index).groupby(segment).transform("first")
        frame["stable30s"] = valid & ((times - first_time.to_numpy()) >= STABLE_SECONDS)
        frame["state_battery_norm"] = normalized["battery"]
        frame["state_fan1_norm"] = normalized["fan1"]
        frame["state_fan2_norm"] = normalized["fan2"]
        frame["state_pcs_norm"] = normalized["pcs"]
        groups.append(frame)
    return pd.concat(groups, ignore_index=True)


def _valid_sample_mask(samples: pd.DataFrame, scope: str) -> pd.Series:
    valid = samples[["compressor_rpm", *STATE_COLUMNS, *POWER_COLUMNS]].notna().all(axis=1)
    if scope == "stable30s":
        valid &= samples["stable30s"]
    return valid


def _interval_totals(
    samples: pd.DataFrame,
    scope: str,
    extra_mask: pd.Series | None = None,
) -> dict[int, dict[str, float]]:
    totals: dict[int, dict[str, float]] = {}
    scope_valid = _valid_sample_mask(samples, scope)
    if extra_mask is not None:
        scope_valid &= extra_mask
    for _, frame in samples.groupby("stage_id", sort=False):
        frame = frame.sort_values("time")
        valid = scope_valid.loc[frame.index].to_numpy()
        times = _epoch_seconds(frame["time"])
        dt = np.diff(times)
        bins = frame["bin_id"].to_numpy(dtype=int)
        power = frame["liquid_consume_kw"].to_numpy(dtype=float)
        keep = (
            valid[:-1]
            & valid[1:]
            & (dt >= 0.0)
            & (dt <= MAX_GAP_S)
        )
        for position in np.flatnonzero(keep):
            left_bin = int(bins[position])
            right_bin = int(bins[position + 1])
            interval_energy = float(
                (power[position] + power[position + 1]) * 0.5 * dt[position] / 3600.0
            )
            allocations = (
                ((left_bin, 1.0),)
                if left_bin == right_bin
                else ((left_bin, 0.5), (right_bin, 0.5))
            )
            for bin_id, fraction in allocations:
                record = totals.setdefault(
                    bin_id, {"duration_s": 0.0, "energy_kwh": 0.0}
                )
                record["duration_s"] += float(dt[position] * fraction)
                record["energy_kwh"] += interval_energy * fraction
    return totals


def _power_statistics(frame: pd.DataFrame, prefix: str) -> dict[str, object]:
    result: dict[str, object] = {
        f"{prefix}_sample_count": int(len(frame)),
        f"{prefix}_date_count": int(frame["day_code"].nunique()),
        f"{prefix}_stage_count": int(frame["stage_id"].nunique()),
    }
    for source, name in (("liquid_consume_kw", "liquid_power"), ("observable_aux_kw", "aux_power")):
        result[f"{prefix}_{name}_mean_kw"] = float(frame[source].mean()) if len(frame) else np.nan
        result[f"{prefix}_{name}_median_kw"] = float(frame[source].median()) if len(frame) else np.nan
        result[f"{prefix}_{name}_p10_kw"] = float(frame[source].quantile(0.10)) if len(frame) else np.nan
        result[f"{prefix}_{name}_p90_kw"] = float(frame[source].quantile(0.90)) if len(frame) else np.nan
    return result


def _state_summary(series: pd.Series) -> str:
    valid = series.dropna().astype(float)
    if valid.empty:
        return "NA"
    mode = float(valid.mode().iloc[0])
    return f"mode={mode:g}; range={valid.min():g}–{valid.max():g}"


def _mode_state(frame: pd.DataFrame) -> tuple[tuple[float, float, float, float] | None, float]:
    columns = ["state_battery_norm", "state_fan1_norm", "state_fan2_norm", "state_pcs_norm"]
    valid = frame[columns].dropna()
    if valid.empty:
        return None, 0.0
    counts = valid.value_counts()
    mode = tuple(float(value) for value in counts.index[0])
    return mode, float(counts.iloc[0] / counts.sum())


def _state_mask(frame: pd.DataFrame, state: tuple[float, float, float, float]) -> pd.Series:
    columns = ["state_battery_norm", "state_fan1_norm", "state_fan2_norm", "state_pcs_norm"]
    mask = pd.Series(True, index=frame.index)
    for column, value in zip(columns, state, strict=True):
        mask &= frame[column].eq(value)
    return mask


def _duration_for_bin(
    samples: pd.DataFrame,
    bin_id: int,
    mask: pd.Series,
    scope: str = "all",
) -> float:
    totals = _interval_totals(samples, scope, mask)
    return float(totals.get(bin_id, {}).get("duration_s", 0.0))


def build_bin_table() -> tuple[pd.DataFrame, dict[str, object]]:
    stage_frames = _load_stage_frames()
    lag = scan_power_lag(stage_frames)
    paired = pd.concat(
        [_pair_at_lag(frame, int(lag["applied_lag_s"])) for frame in stage_frames],
        ignore_index=True,
    )
    paired = paired.loc[paired["compressor_rpm"].notna()].reset_index(drop=True)
    profile = _select_binning(paired)
    samples = _mark_stable_samples(_apply_bins(paired, profile))
    levels = sorted(int(value) for value in samples["bin_id"].dropna().unique())
    scope_totals = {scope: _interval_totals(samples, scope) for scope in ("all", "stable30s")}
    duration_denominator = {
        scope: sum(record["duration_s"] for record in totals.values())
        for scope, totals in scope_totals.items()
    }
    energy_denominator = {
        scope: sum(record["energy_kwh"] for record in totals.values())
        for scope, totals in scope_totals.items()
    }

    zero_stable = samples.loc[
        (samples["bin_id"] == 0) & _valid_sample_mask(samples, "stable30s")
    ]
    zero_mode, zero_mode_share = _mode_state(zero_stable)
    zero_mode_mask = _state_mask(samples, zero_mode) if zero_mode is not None else pd.Series(False, index=samples.index)
    zero_mode_duration = _duration_for_bin(samples, 0, zero_mode_mask, "stable30s")
    zero_baseline = (
        float(zero_stable.loc[_state_mask(zero_stable, zero_mode), "liquid_consume_kw"].median())
        if zero_mode is not None and zero_mode_duration >= MIN_BIN_DURATION_S
        else np.nan
    )

    rows: list[dict[str, object]] = []
    for order, bin_id in enumerate(levels):
        bin_rows_all = samples.loc[(samples["bin_id"] == bin_id) & _valid_sample_mask(samples, "all")]
        bin_rows_stable = samples.loc[
            (samples["bin_id"] == bin_id) & _valid_sample_mask(samples, "stable30s")
        ]
        all_duration = float(scope_totals["all"].get(bin_id, {}).get("duration_s", 0.0))
        eligible = all_duration >= MIN_BIN_DURATION_S
        if profile["method"] == "actual_level":
            lower = upper = float(bin_id)
            label = f"{bin_id} rpm"
        else:
            lower = float(bin_id)
            upper = 0.0 if bin_id == 0 else float(bin_id + 250)
            label = "0 rpm" if bin_id == 0 else f"[{bin_id}, {bin_id + 250}) rpm"
        row: dict[str, object] = {
            "bin_order": order,
            "binning_method": profile["method"],
            "rpm_bin_label": label,
            "rpm_lower_inclusive": lower,
            "rpm_upper_exclusive": upper,
            "rpm_actual_median": float(bin_rows_all["compressor_rpm"].median()),
            "applied_power_lag_s": int(lag["applied_lag_s"]),
            "comparison_eligible": bool(eligible),
            "comparison_ineligible_reason": "" if eligible else "全部有效样本累计时长不足60秒",
        }
        for scope, selected in (("all", bin_rows_all), ("stable30s", bin_rows_stable)):
            totals = scope_totals[scope].get(bin_id, {"duration_s": 0.0, "energy_kwh": 0.0})
            row.update(_power_statistics(selected, scope))
            row[f"{scope}_valid_duration_s"] = float(totals["duration_s"])
            row[f"{scope}_runtime_share_pct"] = (
                float(totals["duration_s"] / duration_denominator[scope] * 100.0)
                if duration_denominator[scope] > 0.0
                else np.nan
            )
            row[f"{scope}_liquid_energy_kwh"] = float(totals["energy_kwh"])
            row[f"{scope}_liquid_energy_share_pct"] = (
                float(totals["energy_kwh"] / energy_denominator[scope] * 100.0)
                if energy_denominator[scope] > 0.0
                else np.nan
            )

        stable_eligible = row["stable30s_valid_duration_s"] >= MIN_BIN_DURATION_S
        row["stable30s_comparison_eligible"] = bool(stable_eligible)
        row["stable30s_comparison_ineligible_reason"] = (
            "" if stable_eligible else "连续稳定30秒样本累计时长不足60秒"
        )

        state_source = bin_rows_stable if len(bin_rows_stable) else bin_rows_all
        row["battery_pump_state_summary"] = _state_summary(state_source["battery_pump_request_pct"])
        row["fan1_state_summary"] = _state_summary(state_source["fan1_request_pct"])
        row["fan2_state_summary"] = _state_summary(state_source["fan2_request_pct"])
        row["pcs_pump_actual_state_summary"] = _state_summary(state_source["pcs_pump_actual_feedback"])

        bin_mode, bin_mode_share = _mode_state(bin_rows_stable)
        comparable = (
            zero_mode is not None
            and bin_mode == zero_mode
            and zero_mode_share >= 0.80
            and bin_mode_share >= 0.80
            and zero_mode_duration >= MIN_BIN_DURATION_S
        )
        bin_mode_duration = (
            _duration_for_bin(samples, bin_id, _state_mask(samples, bin_mode), "stable30s")
            if bin_mode is not None
            else 0.0
        )
        comparable = comparable and bin_mode_duration >= MIN_BIN_DURATION_S
        row["actuator_state_comparable_to_0rpm"] = bool(comparable)
        row["baseline_valid"] = bool(comparable and np.isfinite(zero_baseline))
        if row["baseline_valid"]:
            mode_power = bin_rows_stable.loc[
                _state_mask(bin_rows_stable, bin_mode), "liquid_consume_kw"
            ].median()
            row["baseline_invalid_reason"] = ""
            row["baseline_liquid_power_kw"] = zero_baseline
            row["compressor_incremental_power_proxy_kw"] = float(mode_power - zero_baseline)
        else:
            row["baseline_invalid_reason"] = (
                "0 rpm与该档位的稳定样本主导执行器状态不可比，或可比时长不足60秒"
            )
            row["baseline_liquid_power_kw"] = np.nan
            row["compressor_incremental_power_proxy_kw"] = np.nan

        valid_day_medians: list[float] = []
        for stratum, selector in STRATA.items():
            stratum_mask = selector(samples)
            duration = _duration_for_bin(samples, bin_id, stratum_mask, "all")
            subset = bin_rows_all.loc[selector(bin_rows_all)]
            median = float(subset["liquid_consume_kw"].median()) if duration >= MIN_BIN_DURATION_S else np.nan
            row[f"{stratum}_valid_duration_s"] = duration
            row[f"{stratum}_liquid_power_median_kw"] = median
            if stratum in {"t2", "t3", "t4"} and np.isfinite(median):
                valid_day_medians.append(median)
        row["cross_day_median_range_kw"] = (
            float(max(valid_day_medians) - min(valid_day_medians))
            if len(valid_day_medians) >= 2
            else np.nan
        )
        row["stratified_stability_note"] = (
            f"有效日期={len(valid_day_medians)}；跨日中位数范围={row['cross_day_median_range_kw']:.3f} kW"
            if len(valid_day_medians) >= 2
            else "跨日满足60秒的日期不足2个，不作稳定性比较"
        )
        rows.append(row)

    table = pd.DataFrame(rows).reindex(columns=bin_table_columns())
    metadata = {
        "binning": profile,
        "lag_analysis": lag,
        "stable_sample_rule": {
            "history_seconds": STABLE_SECONDS,
            "max_gap_seconds": MAX_GAP_S,
            "compressor": "same actual 50 rpm level",
            "battery_and_fans": "same request after rounding to 0.1 percentage point",
            "pcs_pump": "same actual feedback after rounding to 1 percentage point; tolerates 90/90.4 jitter",
        },
        "sample_counts": {
            "all_rows": int(len(samples)),
            "all_valid_rows": int(_valid_sample_mask(samples, "all").sum()),
            "stable30s_valid_rows": int(_valid_sample_mask(samples, "stable30s").sum()),
        },
        "classified_totals": {
            scope: {
                "duration_s": duration_denominator[scope],
                "liquid_energy_kwh": energy_denominator[scope],
            }
            for scope in ("all", "stable30s")
        },
        "interval_allocation_rule": (
            "same-bin adjacent endpoints receive the full interval; a transition interval "
            "splits duration and trapezoidal liquid energy 50/50 between endpoint bins"
        ),
        "zero_rpm_baseline": {
            "mode_state": zero_mode,
            "mode_share": zero_mode_share,
            "mode_duration_s": zero_mode_duration,
            "liquid_power_median_kw": (
                float(zero_baseline) if np.isfinite(zero_baseline) else None
            ),
        },
    }
    return table, metadata


def _format_value(value: object) -> str:
    if pd.isna(value):
        return "NA"
    if isinstance(value, (bool, np.bool_)):
        return "true" if bool(value) else "false"
    if isinstance(value, (float, np.floating)):
        return f"{float(value):.6f}".rstrip("0").rstrip(".")
    return str(value).replace("|", "\\|").replace("\n", " ")


def _markdown_table(frame: pd.DataFrame, columns: list[str]) -> str:
    rows = [
        "| " + " | ".join(columns) + " |",
        "| " + " | ".join("---" for _ in columns) + " |",
    ]
    for _, record in frame[columns].iterrows():
        rows.append("| " + " | ".join(_format_value(record[column]) for column in columns) + " |")
    return "\n".join(rows)


def render_markdown(frame: pd.DataFrame, metadata: dict[str, object]) -> str:
    key = ["bin_order", "rpm_bin_label", "rpm_actual_median"]
    sections = [
        (
            "分箱与样本准入",
            [
                "binning_method", "rpm_lower_inclusive", "rpm_upper_exclusive",
                "applied_power_lag_s", "comparison_eligible", "comparison_ineligible_reason",
                "stable30s_comparison_eligible", "stable30s_comparison_ineligible_reason",
                "all_sample_count", "all_valid_duration_s", "all_date_count", "all_stage_count",
                "stable30s_sample_count", "stable30s_valid_duration_s", "stable30s_date_count", "stable30s_stage_count",
            ],
        ),
        ("全部有效样本功率与贡献", [column for column in frame if column.startswith("all_") and column not in {"all_sample_count", "all_valid_duration_s", "all_date_count", "all_stage_count"}]),
        ("连续稳定30秒样本功率与贡献", [column for column in frame if column.startswith("stable30s_") and column not in {"stable30s_sample_count", "stable30s_valid_duration_s", "stable30s_date_count", "stable30s_stage_count"}]),
        (
            "执行器状态与0 rpm基线",
            [
                "battery_pump_state_summary", "fan1_state_summary", "fan2_state_summary",
                "pcs_pump_actual_state_summary", "actuator_state_comparable_to_0rpm",
                "baseline_valid", "baseline_invalid_reason", "baseline_liquid_power_kw",
                "compressor_incremental_power_proxy_kw",
            ],
        ),
        (
            "日期、方向和循环分层",
            [column for column in frame if any(column.startswith(f"{name}_") for name in STRATA)]
            + ["cross_day_median_range_kw", "stratified_stability_note"],
        ),
    ]
    lag = metadata["lag_analysis"]
    blocks = [
        "# 分析2：压缩机转速—功率分箱统计表",
        "",
        "本文件与同名CSV来自同一内存结果。功率为液冷机正向消耗功率；辅助功率只是电表可观测部分。低功率档位不等于效率最高或最优转速。",
        "",
        f"分箱方法：`{metadata['binning']['method']}`；功率配对采用滞后：{lag['applied_lag_s']}秒；稳定样本要求连续{STABLE_SECONDS:.0f}秒状态不变。",
    ]
    for title, columns in sections:
        blocks.extend(["", f"## {title}", "", _markdown_table(frame, [*key, *columns])])
    return "\n".join(blocks) + "\n"


def _atomic_write_csv(frame: pd.DataFrame, path: Path) -> None:
    part = path.with_name(f".{path.name}.part")
    frame.to_csv(part, index=False, encoding="utf-8-sig", na_rep="")
    part.replace(path)


def _atomic_write_text(text: str, path: Path) -> None:
    part = path.with_name(f".{path.name}.part")
    part.write_text(text, encoding="utf-8")
    part.replace(path)


def _atomic_write_json(payload: dict[str, object], path: Path) -> None:
    part = path.with_name(f".{path.name}.part")
    part.write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    part.replace(path)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    output_dir = ensure_safe_output_dir(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    frame, metadata = build_bin_table()
    _atomic_write_csv(frame, output_dir / CSV_NAME)
    _atomic_write_text(render_markdown(frame, metadata), output_dir / MARKDOWN_NAME)
    _atomic_write_json(metadata, output_dir / METADATA_NAME)
    print(f"已生成：{output_dir / CSV_NAME}")
    print(f"已生成：{output_dir / MARKDOWN_NAME}")
    print(f"已生成：{output_dir / METADATA_NAME}")
    print(f"行数={len(frame)}，列数={len(frame.columns)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
