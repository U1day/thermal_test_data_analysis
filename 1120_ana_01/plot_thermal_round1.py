"""生成《绘图1.md》主图及T4扩展图。

默认输出SVG和PNG。使用 ``--check-only`` 时只加载、计算和打印审计结果，
不创建目录、不写统计文件、不生成图片。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Iterable

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.patches import Patch

from thermal_round1_data import (
    DAY_CONFIGS,
    DEFAULT_OUTPUT_DIR,
    PROGRESS_GRID,
    DayData,
    Stage,
    ensure_safe_output_dir,
    interpolate_valid_runs,
    load_day,
    stage_frame,
    stage_statistics,
)


CHARGE_COLOR = "#4C78A8"
DISCHARGE_COLOR = "#F58518"
TEMP_COLORS = {"max": "#C44E52", "mean": "#4C72B0", "min": "#55A868"}
PACK_COLORS = ["#4C78A8", "#F58518", "#54A24B", "#E45756", "#B279A2"]
SCENARIO_STYLES = {
    ("T2", 1): ("#1F77B4", "-"),
    ("T2", 2): ("#1F77B4", "--"),
    ("T3", 1): ("#D62728", "-"),
    ("T3", 2): ("#D62728", "--"),
    ("T4", 1): ("#2CA02C", "-"),
    ("T4", 2): ("#2CA02C", "--"),
}

COMPARISON_PROFILES = {
    frozenset(("T2", "T3")): {
        "codes": ("T2", "T3"),
        "title_prefix": "T2、T3四次",
        "file_prefix": "T2_T3_四次",
    },
    frozenset(("T2", "T3", "T4")): {
        "codes": ("T2", "T3", "T4"),
        "title_prefix": "T2、T3、T4六次",
        "file_prefix": "T2_T3_T4_六次",
    },
}


def configure_matplotlib() -> None:
    """配置无界面后端、中文字体和SVG文本保留。"""

    plt.rcParams.update(
        {
            "font.sans-serif": ["Microsoft YaHei", "SimHei", "DejaVu Sans"],
            "axes.unicode_minus": False,
            "svg.fonttype": "none",
            "figure.dpi": 120,
            "savefig.dpi": 180,
        }
    )


def _combined_legend(ax_left: plt.Axes, ax_right: plt.Axes | None = None, **kwargs: object) -> None:
    handles, labels = ax_left.get_legend_handles_labels()
    if ax_right is not None:
        right_handles, right_labels = ax_right.get_legend_handles_labels()
        handles += right_handles
        labels += right_labels
    ax_left.legend(handles, labels, **kwargs)


def _stage_background(axes: Iterable[plt.Axes], day: DayData) -> None:
    for ax in axes:
        for stage in day.config.stages:
            color = CHARGE_COLOR if stage.kind == "charge" else DISCHARGE_COLOR
            ax.axvspan(stage.start, stage.end, color=color, alpha=0.09, linewidth=0)
        cycle_two = next(stage for stage in day.config.stages if stage.cycle == 2)
        ax.axvline(cycle_two.start, color="#555555", linewidth=1.0, linestyle=":")


def _nice_limits(values: Iterable[np.ndarray], padding_fraction: float = 0.06) -> tuple[float, float]:
    finite_parts = [array[np.isfinite(array)] for array in values]
    finite_parts = [array for array in finite_parts if len(array)]
    if not finite_parts:
        return (0.0, 1.0)
    merged = np.concatenate(finite_parts)
    lower = float(np.min(merged))
    upper = float(np.max(merged))
    span = upper - lower
    padding = span * padding_fraction if span > 0 else max(abs(lower) * 0.05, 1.0)
    return lower - padding, upper + padding


def _shared_limits(days: dict[str, DayData], columns: tuple[str, ...]) -> tuple[float, float]:
    arrays = [day.aligned[list(columns)].to_numpy(dtype=float).ravel() for day in days.values()]
    return _nice_limits(arrays)


def _atomic_savefig(fig: plt.Figure, output_dir: Path, base_name: str) -> list[Path]:
    paths: list[Path] = []
    for extension in ("svg", "png"):
        final_path = output_dir / f"{base_name}.{extension}"
        part_path = output_dir / f".{base_name}.{extension}.part"
        fig.savefig(part_path, format=extension, bbox_inches="tight")
        part_path.replace(final_path)
        paths.append(final_path)
    plt.close(fig)
    return paths


def _write_json_atomic(path: Path, payload: object) -> None:
    part_path = path.with_name(f".{path.name}.part")
    part_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    part_path.replace(path)


def _write_csv_atomic(path: Path, frame: pd.DataFrame) -> Path:
    """以UTF-8 BOM原子写入绘图数据，保留缺失值为空字段。"""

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


def _daily_plot_data(
    day: DayData,
    value_columns: tuple[str, ...],
    statistics: dict[str, dict[str, object]] | None = None,
) -> pd.DataFrame:
    """整理单日图实际时间轴数据，并附加阶段背景与标注所需字段。"""

    result = day.aligned[["time", *value_columns]].copy()
    result.rename(columns={"time": "time_bjt"}, inplace=True)
    result.insert(0, "date", day.config.day.isoformat())
    result.insert(0, "day_code", day.config.code)
    result["stage_key"] = pd.Series(pd.NA, index=result.index, dtype="string")
    result["stage_label"] = pd.Series(pd.NA, index=result.index, dtype="string")
    result["direction"] = pd.Series(pd.NA, index=result.index, dtype="string")
    result["cycle"] = pd.Series(pd.NA, index=result.index, dtype="Int64")
    if statistics is not None:
        result["stage_liquid_consume_integral_kwh"] = np.nan
    for stage in day.config.stages:
        mask = result["time_bjt"].between(stage.start, stage.end, inclusive="both")
        result.loc[mask, "stage_key"] = stage.key
        result.loc[mask, "stage_label"] = stage.label
        result.loc[mask, "direction"] = stage.kind
        result.loc[mask, "cycle"] = stage.cycle
        if statistics is not None:
            result.loc[mask, "stage_liquid_consume_integral_kwh"] = statistics[
                stage.key
            ]["liquid_consume_integral_kwh"]
    metadata = ["stage_key", "stage_label", "direction", "cycle"]
    if statistics is not None:
        metadata.append("stage_liquid_consume_integral_kwh")
    return result[["day_code", "date", "time_bjt", *metadata, *value_columns]]


def plot_overview(
    day: DayData,
    output_dir: Path,
    shared: dict[str, tuple[float, float]],
) -> list[Path]:
    """绘制一天5子图运行全景图。"""

    data = day.aligned
    statistics = stage_statistics(day)
    fig, axes = plt.subplots(5, 1, figsize=(18, 20), sharex=True, constrained_layout=True)
    fig.suptitle(f"{day.config.day.isoformat()} 热管理运行全景图", fontsize=18)
    _stage_background(axes, day)

    axes[0].plot(data["time"], data["storage_power_kw"], color="#333333", linewidth=0.8)
    axes[0].axhline(0.0, color="#777777", linewidth=0.6)
    axes[0].set_ylabel("储能有功功率（kW）")
    axes[0].legend(
        handles=[
            Patch(facecolor=CHARGE_COLOR, alpha=0.15, label="充电区间"),
            Patch(facecolor=DISCHARGE_COLOR, alpha=0.15, label="放电区间"),
        ],
        loc="upper right",
    )

    axes[1].plot(data["time"], data["temp_max_c"], color=TEMP_COLORS["max"], label="最高温度")
    axes[1].plot(data["time"], data["temp_mean_c"], color=TEMP_COLORS["mean"], label="平均温度")
    axes[1].plot(data["time"], data["temp_min_c"], color=TEMP_COLORS["min"], label="最低温度")
    axes[1].set_ylabel("电芯温度（℃）")
    axes[1].set_ylim(shared["temperature"])
    axes[1].legend(loc="upper left", ncol=3)

    axes[2].plot(data["time"], data["temp_delta_c"], color="#8172B2", label="电芯最大温差")
    axes[2].set_ylabel("电芯最大温差（℃）")
    axes[2].set_ylim(shared["temp_delta"])
    axes[2].legend(loc="upper left")

    water_right = axes[3].twinx()
    axes[3].plot(data["time"], data["water_in_c"], color="#4C72B0", label="电池进水温度")
    axes[3].plot(data["time"], data["water_out_c"], color="#DD8452", label="电池出水温度")
    water_right.plot(
        data["time"], data["water_delta_c"], color="#55A868", linestyle="--", label="出水温度 - 进水温度"
    )
    axes[3].set_ylabel("水温（℃）")
    water_right.set_ylabel("进出水温差（℃）", color="#55A868")
    axes[3].set_ylim(shared["water_temperature"])
    water_right.set_ylim(shared["water_delta"])
    _combined_legend(axes[3], water_right, loc="upper left", ncol=3)

    power_right = axes[4].twinx()
    axes[4].plot(data["time"], data["compressor_rpm"], color="#4C72B0", label="压缩机转速")
    power_right.plot(
        data["time"], data["liquid_consume_kw"], color="#C44E52", label="液冷机组消耗功率"
    )
    axes[4].set_ylabel("压缩机转速（rpm）")
    power_right.set_ylabel("液冷机组消耗功率（kW）", color="#C44E52")
    axes[4].set_ylim(shared["compressor"])
    power_right.set_ylim(shared["liquid_power"])
    for index, stage in enumerate(day.config.stages):
        axes[4].axvline(stage.end, color="#666666", linewidth=0.8, linestyle="--")
        energy = statistics[stage.key]["liquid_consume_integral_kwh"]
        height = 0.92 if index % 2 == 0 else 0.76
        axes[4].text(
            stage.end,
            height,
            f"{stage.label}\n{energy:.3f} kWh",
            transform=axes[4].get_xaxis_transform(),
            rotation=90,
            va="top",
            ha="right",
            fontsize=8,
        )
    _combined_legend(axes[4], power_right, loc="upper left", ncol=2)

    cycle_two = next(stage for stage in day.config.stages if stage.cycle == 2)
    axes[0].text(
        cycle_two.start,
        0.96,
        "循环2开始",
        transform=axes[0].get_xaxis_transform(),
        ha="left",
        va="top",
        fontsize=9,
    )
    axes[4].set_xlabel("北京时间")
    axes[4].xaxis.set_major_formatter(mdates.DateFormatter("%H:%M"))
    axes[4].set_xlim(data["time"].min(), data["time"].max())
    for ax in axes:
        ax.grid(True, alpha=0.2)

    base_name = f"{day.config.code}_{day.config.day.isoformat()}_运行全景图"
    plot_columns = (
        "storage_power_kw",
        "temp_max_c",
        "temp_mean_c",
        "temp_min_c",
        "temp_delta_c",
        "water_in_c",
        "water_out_c",
        "water_delta_c",
        "compressor_rpm",
        "liquid_consume_kw",
    )
    paths = _atomic_savefig(fig, output_dir, base_name)
    paths.append(
        _write_csv_atomic(
            output_dir / f"{base_name}.csv",
            _daily_plot_data(day, plot_columns, statistics),
        )
    )
    return paths


def _scenario_label(day: DayData, stage: Stage) -> str:
    return f"{day.config.day.strftime('%m-%d')} 循环{stage.cycle}"


def _comparison_profile(days: dict[str, DayData]) -> dict[str, object]:
    """返回受支持的对比日期顺序、标题和文件名前缀。"""

    try:
        return COMPARISON_PROFILES[frozenset(days)]
    except KeyError as exc:
        supported = "T2+T3 或 T2+T3+T4"
        raise ValueError(f"充放电对比图必须加载{supported}") from exc


def plot_comparison(
    days: dict[str, DayData],
    kind: str,
    output_dir: Path,
) -> list[Path]:
    """绘制四次或六次充放电的累计电量比例对比图。"""

    kind_name = "充电" if kind == "charge" else "放电"
    profile = _comparison_profile(days)
    fig, axes = plt.subplots(4, 1, figsize=(16, 19), sharex=True, constrained_layout=True)
    fig.suptitle(f"{profile['title_prefix']}{kind_name}对比图", fontsize=18)
    aux_right = axes[3].twinx()
    plot_frames: list[pd.DataFrame] = []

    for code in profile["codes"]:
        day = days[code]
        for stage in (item for item in day.config.stages if item.kind == kind):
            frame = stage_frame(day, stage)
            color, linestyle = SCENARIO_STYLES[(code, stage.cycle)]
            label = _scenario_label(day, stage)
            plot_values = {
                "temp_max_c": interpolate_valid_runs(frame, "temp_max_c"),
                "temp_delta_c": interpolate_valid_runs(frame, "temp_delta_c"),
                "water_delta_c": interpolate_valid_runs(frame, "water_delta_c"),
                "compressor_rpm": interpolate_valid_runs(frame, "compressor_rpm"),
                "observable_aux_kw": interpolate_valid_runs(
                    frame, "observable_aux_kw"
                ),
            }
            axes[0].plot(
                PROGRESS_GRID,
                plot_values["temp_max_c"],
                color=color,
                linestyle=linestyle,
                label=label,
            )
            axes[1].plot(
                PROGRESS_GRID,
                plot_values["temp_delta_c"],
                color=color,
                linestyle=linestyle,
                label=f"{label} 电芯温差",
            )
            axes[2].plot(
                PROGRESS_GRID,
                plot_values["water_delta_c"],
                color=color,
                linestyle=linestyle,
                label=f"{label} 水温差",
            )
            axes[3].plot(
                PROGRESS_GRID,
                plot_values["compressor_rpm"],
                color=color,
                linestyle=linestyle,
                label=f"{label} 压缩机",
            )
            aux_right.plot(
                PROGRESS_GRID,
                plot_values["observable_aux_kw"],
                color=color,
                linestyle=linestyle,
                linewidth=1.0,
                alpha=0.6,
                label=f"{label} 辅助功耗",
            )
            plot_frames.append(
                pd.DataFrame(
                    {
                        "day_code": code,
                        "date": day.config.day.isoformat(),
                        "stage_key": stage.key,
                        "stage_label": stage.label,
                        "direction": stage.kind,
                        "cycle": stage.cycle,
                        "stage_start_bjt": stage.start,
                        "stage_end_bjt": stage.end,
                        "scenario_label": label,
                        "line_color": color,
                        "line_style": linestyle,
                        "energy_progress_pct": PROGRESS_GRID,
                        **plot_values,
                    }
                )
            )

    axes[0].set_ylabel("最高电芯温度（℃）")
    axes[0].legend(loc="best", ncol=2)
    axes[1].set_ylabel("电芯最大温差（℃）")
    axes[1].legend(loc="best", ncol=2, fontsize=8)
    axes[2].set_ylabel("进出水温差（出水 - 进水，℃）")
    axes[2].legend(loc="best", ncol=2, fontsize=8)
    axes[3].set_ylabel("压缩机转速（rpm）")
    aux_right.set_ylabel("电表可观测辅助功耗（kW）")
    _combined_legend(axes[3], aux_right, loc="best", ncol=2, fontsize=8)
    axes[3].set_xlabel(f"{kind_name}阶段累计电量比例（%，不是实测SOC）")
    axes[3].set_xlim(0.0, 100.0)
    for ax in axes:
        ax.grid(True, alpha=0.2)

    base_name = f"{profile['file_prefix']}{kind_name}对比图"
    paths = _atomic_savefig(fig, output_dir, base_name)
    paths.append(
        _write_csv_atomic(
            output_dir / f"{base_name}.csv",
            pd.concat(plot_frames, ignore_index=True),
        )
    )
    return paths


def plot_pack(
    day: DayData,
    output_dir: Path,
    shared_limits: tuple[float, float],
) -> list[Path]:
    """绘制一天的5个PACK平均温度和最高温度。"""

    data = day.aligned
    fig, axes = plt.subplots(2, 1, figsize=(18, 11), sharex=True, constrained_layout=True)
    fig.suptitle(f"{day.config.day.isoformat()} 分PACK温度图", fontsize=18)
    _stage_background(axes, day)
    for pack_index, color in enumerate(PACK_COLORS, start=1):
        axes[0].plot(
            data["time"], data[f"pack{pack_index}_mean_c"], color=color, label=f"PACK{pack_index}"
        )
        axes[1].plot(
            data["time"], data[f"pack{pack_index}_max_c"], color=color, label=f"PACK{pack_index}"
        )
    axes[0].set_ylabel("PACK平均温度（℃）")
    axes[1].set_ylabel("PACK最高温度（℃）")
    axes[1].set_xlabel("北京时间")
    axes[1].xaxis.set_major_formatter(mdates.DateFormatter("%H:%M"))
    axes[1].set_xlim(data["time"].min(), data["time"].max())
    for ax in axes:
        ax.set_ylim(shared_limits)
        ax.legend(loc="upper left", ncol=5)
        ax.grid(True, alpha=0.2)
    base_name = f"{day.config.code}_{day.config.day.isoformat()}_分PACK温度图"
    plot_columns = tuple(
        [f"pack{index}_mean_c" for index in range(1, 6)]
        + [f"pack{index}_max_c" for index in range(1, 6)]
    )
    paths = _atomic_savefig(fig, output_dir, base_name)
    paths.append(
        _write_csv_atomic(
            output_dir / f"{base_name}.csv",
            _daily_plot_data(day, plot_columns),
        )
    )
    return paths


def _build_statistics(days: dict[str, DayData]) -> dict[str, object]:
    return {
        "definition": {
            "timezone": "Asia/Shanghai",
            "alignment_tolerance_seconds": 0.6,
            "energy_progress": "instantaneous absolute storage power integrated with original timestamps; not measured SOC",
            "liquid_consumption": "max(-liquid_power_kw, 0) integrated with original timestamps",
            "observable_auxiliary_power": "max(ac_power_kw, 0) + max(-liquid_power_kw, 0)",
        },
        "days": {
            code: {"audit": day.audit, "stages": stage_statistics(day)}
            for code, day in days.items()
        },
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--days", nargs="+", choices=sorted(DAY_CONFIGS), default=["T2", "T3"]
    )
    parser.add_argument(
        "--only", choices=["all", "overview", "comparison", "pack"], default="all"
    )
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument(
        "--check-only", action="store_true", help="只读加载并打印审计结果，不写文件、不出图"
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    configure_matplotlib()
    days = {code: load_day(code) for code in args.days}
    statistics = _build_statistics(days)
    if args.check_only:
        print(json.dumps(statistics, ensure_ascii=False, indent=2))
        return 0

    output_dir = ensure_safe_output_dir(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    generated: list[Path] = []

    if args.only in {"all", "overview"}:
        shared = {
            "temperature": _shared_limits(days, ("temp_min_c", "temp_max_c")),
            "temp_delta": _shared_limits(days, ("temp_delta_c",)),
            "water_temperature": _shared_limits(days, ("water_in_c", "water_out_c")),
            "water_delta": _shared_limits(days, ("water_delta_c",)),
            "compressor": _shared_limits(days, ("compressor_rpm",)),
            "liquid_power": _shared_limits(days, ("liquid_consume_kw",)),
        }
        for day in days.values():
            generated.extend(plot_overview(day, output_dir, shared))

    if args.only in {"all", "comparison"}:
        _comparison_profile(days)
        generated.extend(plot_comparison(days, "charge", output_dir))
        generated.extend(plot_comparison(days, "discharge", output_dir))

    if args.only in {"all", "pack"}:
        pack_columns = tuple(
            [f"pack{index}_mean_c" for index in range(1, 6)]
            + [f"pack{index}_max_c" for index in range(1, 6)]
        )
        pack_limits = _shared_limits(days, pack_columns)
        for day in days.values():
            generated.extend(plot_pack(day, output_dir, pack_limits))

    _write_json_atomic(output_dir / "绘图统计结果.json", statistics)
    print(json.dumps({"generated": [str(path) for path in generated]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
