"""生成T2～T4逐日三分钟热响应、压缩机转速与液冷耗电图。"""

from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from thermal_round1_data import (
    DAY_CONFIGS,
    ensure_safe_output_dir,
    load_bms_single,
    load_liquid,
    load_meter,
)


BASE_DIR = Path(__file__).resolve().parent
DEFAULT_OUTPUT_DIR = BASE_DIR / "outputs" / "分析2"
WINDOW_SECONDS = 180.0
MIN_COVERAGE_PCT = 80.0
MAX_GAP_SECONDS = 2.0
DAY_CODES = ("T2", "T3", "T4")
CSV_NAME = "分析2_三分钟聚合统计.csv"
FIGURE_STEM = "分析2_{day}_三分钟热响应与液冷耗电图"
COLORS = {
    "temp": "#C44E52",
    "inlet": "#4C78A8",
    "rpm": "#6F4E9C",
    "energy": "#F28E2B",
}
STAGE_COLORS = {"discharge": "#DDEEFF", "charge": "#FFE8D1"}


def configure_matplotlib() -> None:
    plt.rcParams.update(
        {
            "font.sans-serif": ["Microsoft YaHei", "SimHei", "DejaVu Sans"],
            "axes.unicode_minus": False,
            "svg.fonttype": "none",
            "svg.hashsalt": "analysis2-three-minute-timeseries-v1",
            "figure.dpi": 120,
            "savefig.dpi": 180,
        }
    )


def _integrate_pieces(
    bins: np.ndarray,
    t0: np.ndarray,
    y0: np.ndarray,
    t1: np.ndarray,
    y1: np.ndarray,
    left: np.ndarray,
    right: np.ndarray,
    n_bins: int,
) -> tuple[np.ndarray, np.ndarray]:
    duration = right - left
    valid = duration > 0.0
    if not valid.any():
        return np.zeros(n_bins), np.zeros(n_bins)
    bins = bins[valid]
    t0, y0, t1, y1 = t0[valid], y0[valid], t1[valid], y1[valid]
    left, right, duration = left[valid], right[valid], duration[valid]
    fraction_left = (left - t0) / (t1 - t0)
    fraction_right = (right - t0) / (t1 - t0)
    value_left = y0 + (y1 - y0) * fraction_left
    value_right = y0 + (y1 - y0) * fraction_right
    integral = (value_left + value_right) * 0.5 * duration
    return (
        np.bincount(bins, weights=integral, minlength=n_bins).astype(float),
        np.bincount(bins, weights=duration, minlength=n_bins).astype(float),
    )


def aggregate_series(
    frame: pd.DataFrame,
    value_column: str,
    start: pd.Timestamp,
    n_bins: int,
) -> tuple[np.ndarray, np.ndarray]:
    """按原始时间戳分配有效线性区间，返回各3分钟窗积分和覆盖秒数。"""

    ordered = frame.sort_values("time")
    times = ordered["time"].to_numpy(dtype="datetime64[ns]").astype(np.int64) / 1e9
    values = pd.to_numeric(ordered[value_column], errors="coerce").to_numpy(dtype=float)
    start_s = start.to_datetime64().astype("datetime64[ns]").astype(np.int64) / 1e9
    plot_end_s = start_s + n_bins * WINDOW_SECONDS

    t0, t1 = times[:-1], times[1:]
    y0, y1 = values[:-1], values[1:]
    dt = t1 - t0
    valid = (
        np.isfinite(y0)
        & np.isfinite(y1)
        & np.isfinite(dt)
        & (dt > 0.0)
        & (dt <= MAX_GAP_SECONDS)
        & (t1 > start_s)
        & (t0 < plot_end_s)
    )
    t0, t1, y0, y1 = t0[valid], t1[valid], y0[valid], y1[valid]
    left = np.maximum(t0, start_s)
    right = np.minimum(t1, plot_end_s)
    bin_left = np.floor((left - start_s) / WINDOW_SECONDS).astype(int)
    bin_right = np.floor((np.nextafter(right, -np.inf) - start_s) / WINDOW_SECONDS).astype(int)
    bin_left = np.clip(bin_left, 0, n_bins - 1)
    bin_right = np.clip(bin_right, 0, n_bins - 1)

    same = bin_left == bin_right
    integral, coverage = _integrate_pieces(
        bin_left[same], t0[same], y0[same], t1[same], y1[same],
        left[same], right[same], n_bins,
    )
    crossing = ~same
    if crossing.any():
        boundary = start_s + (bin_left[crossing] + 1) * WINDOW_SECONDS
        first_i, first_c = _integrate_pieces(
            bin_left[crossing], t0[crossing], y0[crossing], t1[crossing], y1[crossing],
            left[crossing], boundary, n_bins,
        )
        second_i, second_c = _integrate_pieces(
            bin_right[crossing], t0[crossing], y0[crossing], t1[crossing], y1[crossing],
            boundary, right[crossing], n_bins,
        )
        integral += first_i + second_i
        coverage += first_c + second_c
    return integral, coverage


def _mean_with_gate(integral: np.ndarray, coverage: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    coverage_pct = coverage / WINDOW_SECONDS * 100.0
    result = np.divide(integral, coverage, out=np.full_like(integral, np.nan), where=coverage > 0)
    result[coverage_pct < MIN_COVERAGE_PCT] = np.nan
    return result, coverage_pct


def aggregate_day(code: str) -> pd.DataFrame:
    config = DAY_CONFIGS[code]
    start = config.stages[0].start
    end = config.stages[-1].end
    n_bins = int((end - start).total_seconds() // WINDOW_SECONDS)
    meter, _ = load_meter(config)
    bms, _ = load_bms_single(config)
    liquid, _ = load_liquid(config)
    meter = meter.copy()
    meter["liquid_consume_kw"] = (-meter["liquid_power_kw"]).clip(lower=0.0)

    temp_i, temp_c = aggregate_series(bms, "temp_max_c", start, n_bins)
    inlet_i, inlet_c = aggregate_series(liquid, "water_in_c", start, n_bins)
    rpm_i, rpm_c = aggregate_series(liquid, "compressor_rpm", start, n_bins)
    power_i, power_c = aggregate_series(meter, "liquid_consume_kw", start, n_bins)
    temp_mean, temp_cov = _mean_with_gate(temp_i, temp_c)
    inlet_mean, inlet_cov = _mean_with_gate(inlet_i, inlet_c)
    rpm_mean, rpm_cov = _mean_with_gate(rpm_i, rpm_c)
    power_cov = power_c / WINDOW_SECONDS * 100.0
    energy = power_i / 3600.0
    energy[power_cov < MIN_COVERAGE_PCT] = np.nan

    offsets = np.arange(n_bins, dtype=float) * WINDOW_SECONDS
    window_start = start + pd.to_timedelta(offsets, unit="s")
    window_end = window_start + pd.Timedelta(seconds=WINDOW_SECONDS)
    window_mid = window_start + pd.Timedelta(seconds=WINDOW_SECONDS / 2)
    result = pd.DataFrame(
        {
            "day_code": code,
            "date": config.day.isoformat(),
            "window_start_bjt": window_start,
            "window_end_bjt": window_end,
            "window_mid_bjt": window_mid,
            "elapsed_mid_min": offsets / 60.0 + WINDOW_SECONDS / 120.0,
            "elapsed_mid_h": offsets / 3600.0 + WINDOW_SECONDS / 7200.0,
            "cell_max_temperature_mean_c": temp_mean,
            "cell_max_temperature_coverage_pct": temp_cov,
            "batt_inlet_temperature_mean_c": inlet_mean,
            "batt_inlet_temperature_coverage_pct": inlet_cov,
            "compressor_mean_rpm": rpm_mean,
            "compressor_rpm_coverage_pct": rpm_cov,
            "liquid_energy_kwh": energy,
            "liquid_power_coverage_pct": power_cov,
        }
    )
    result["stage_key"] = pd.Series(pd.NA, index=result.index, dtype="string")
    result["stage_label"] = pd.Series(pd.NA, index=result.index, dtype="string")
    result["direction"] = pd.Series(pd.NA, index=result.index, dtype="string")
    result["cycle"] = pd.Series(pd.NA, index=result.index, dtype="Int64")
    result["stage_start_bjt"] = pd.NaT
    result["stage_end_bjt"] = pd.NaT
    for stage in config.stages:
        mask = result["window_mid_bjt"].between(
            stage.start, stage.end, inclusive="both"
        )
        result.loc[mask, "stage_key"] = stage.key
        result.loc[mask, "stage_label"] = stage.label
        result.loc[mask, "direction"] = stage.kind
        result.loc[mask, "cycle"] = stage.cycle
        result.loc[mask, "stage_start_bjt"] = stage.start
        result.loc[mask, "stage_end_bjt"] = stage.end
    return result


def _write_csv_atomic(path: Path, frame: pd.DataFrame) -> Path:
    """原子写入UTF-8 BOM CSV，空值保持为空字段。"""

    part_path = path.with_name(f".{path.name}.part")
    frame.to_csv(
        part_path,
        index=False,
        encoding="utf-8-sig",
        na_rep="",
        date_format="%Y-%m-%d %H:%M:%S.%f",
    )
    part_path.replace(path)
    return path


def _save_figure_atomic(fig: plt.Figure, output_dir: Path, stem: str) -> None:
    """先写临时文件，再发布PNG和SVG。"""

    for extension in ("png", "svg"):
        final_path = output_dir / f"{stem}.{extension}"
        part_path = output_dir / f".{stem}.{extension}.part"
        fig.savefig(part_path, format=extension, bbox_inches="tight")
        part_path.replace(final_path)


def _limits(series: pd.Series, lower_zero: bool = False, pad_ratio: float = 0.06) -> tuple[float, float]:
    values = pd.to_numeric(series, errors="coerce").dropna().to_numpy(dtype=float)
    low, high = float(values.min()), float(values.max())
    span = max(high - low, max(abs(high), 1.0) * 0.05)
    lower = 0.0 if lower_zero else low - span * pad_ratio
    return lower, high + span * pad_ratio


def add_stage_background(ax: plt.Axes, code: str, start: pd.Timestamp) -> None:
    labels = {"discharge1": "第1次放电", "charge1": "第1次充电", "discharge2": "第2次放电", "charge2": "第2次充电"}
    for stage in DAY_CONFIGS[code].stages:
        left = (stage.start - start).total_seconds() / 3600.0
        right = (stage.end - start).total_seconds() / 3600.0
        ax.axvspan(left, right, color=STAGE_COLORS[stage.kind], alpha=0.42, linewidth=0, zorder=0)
        ax.axvline(left, color="#777777", linewidth=0.65, alpha=0.45)
        ax.text((left + right) / 2, 0.985, labels[stage.key], transform=ax.get_xaxis_transform(), ha="center", va="top", fontsize=9, color="#444444")
    final = (DAY_CONFIGS[code].stages[-1].end - start).total_seconds() / 3600.0
    ax.axvline(final, color="#777777", linewidth=0.65, alpha=0.45)


def build_figure(
    day: pd.DataFrame,
    code: str,
    global_limits: dict[str, tuple[float, float]],
    global_xmax: float,
) -> plt.Figure:
    config = DAY_CONFIGS[code]
    x = day["elapsed_mid_h"]
    fig, axes = plt.subplots(2, 1, figsize=(18, 11), sharex=True, constrained_layout=True)
    fig.suptitle(f"{code}（{config.day.isoformat()}）三分钟热响应与液冷耗电", fontsize=18, fontweight="bold")
    for ax in axes:
        add_stage_background(ax, code, config.stages[0].start)
        ax.grid(True, alpha=0.20, linewidth=0.7)

    upper = axes[0]
    upper_r = upper.twinx()
    temp_line, = upper.plot(x, day["cell_max_temperature_mean_c"], color=COLORS["temp"], marker="o", ms=3.0, lw=1.5, label="3分钟电芯最高温度均值")
    inlet_line, = upper_r.plot(x, day["batt_inlet_temperature_mean_c"], color=COLORS["inlet"], marker="s", ms=2.8, lw=1.4, label="3分钟进水温度均值")
    upper.set_ylabel("电芯最高温度均值（℃）", color=COLORS["temp"])
    upper_r.set_ylabel("电池进水温度均值（℃）", color=COLORS["inlet"])
    upper.set_ylim(*global_limits["temp"])
    upper_r.set_ylim(*global_limits["inlet"])
    upper.set_title("a. 三分钟电芯最高温度均值与进水温度均值", loc="left")
    handles = [temp_line, inlet_line]
    upper.legend(handles, [line.get_label() for line in handles], loc="upper right", ncol=2, framealpha=0.92)

    lower = axes[1]
    lower_r = lower.twinx()
    rpm_line, = lower.plot(x, day["compressor_mean_rpm"], color=COLORS["rpm"], marker="o", ms=3.0, lw=1.5, label="3分钟压缩机平均转速（含0 rpm）")
    energy_line, = lower_r.plot(x, day["liquid_energy_kwh"], color=COLORS["energy"], marker="s", ms=2.8, lw=1.4, label="3分钟液冷机耗电量")
    lower.set_ylabel("压缩机平均转速（rpm）", color=COLORS["rpm"])
    lower_r.set_ylabel("液冷机耗电量（kWh/3 min）", color=COLORS["energy"])
    lower.set_ylim(*global_limits["rpm"])
    lower_r.set_ylim(*global_limits["energy"])
    lower.set_title("b. 三分钟压缩机平均转速与液冷机正向耗电量", loc="left")
    handles = [rpm_line, energy_line]
    lower.legend(handles, [line.get_label() for line in handles], loc="upper right", ncol=2, framealpha=0.92)
    lower.set_xlim(0.0, global_xmax)
    lower.set_xlabel("自当天第一次放电开始的累计时间（h）")
    lower.text(0.5, -0.18, "固定3分钟窗口；功率按原始时间戳积分；覆盖不足80%的点留空；蓝色背景=放电，橙色背景=充电。", transform=lower.transAxes, ha="center", va="top", fontsize=10, color="#555555")
    return fig


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()
    output_dir = ensure_safe_output_dir(args.output_dir.resolve())
    output_dir.mkdir(parents=True, exist_ok=True)
    configure_matplotlib()

    frames = [aggregate_day(code) for code in DAY_CODES]
    combined = pd.concat(frames, ignore_index=True)
    _write_csv_atomic(output_dir / CSV_NAME, combined)
    limits = {
        "temp": _limits(combined["cell_max_temperature_mean_c"]),
        "inlet": _limits(combined["batt_inlet_temperature_mean_c"]),
        "rpm": _limits(combined["compressor_mean_rpm"], lower_zero=True),
        "energy": _limits(combined["liquid_energy_kwh"], lower_zero=True),
    }
    global_xmax = max((DAY_CONFIGS[code].stages[-1].end - DAY_CONFIGS[code].stages[0].start).total_seconds() / 3600 for code in DAY_CODES)
    for code, frame in zip(DAY_CODES, frames, strict=True):
        stem = FIGURE_STEM.format(day=code)
        data_path = _write_csv_atomic(output_dir / f"{stem}.csv", frame)
        fig = build_figure(frame, code, limits, global_xmax)
        _save_figure_atomic(fig, output_dir, stem)
        plt.close(fig)
        print(f"已生成：{output_dir / stem}.[png|svg]")
        print(f"已生成：{data_path}，行数={len(frame)}")
    print(f"已生成：{output_dir / CSV_NAME}，行数={len(combined)}")


if __name__ == "__main__":
    main()
