"""生成《分析2》压缩机转速—液冷功率及能量贡献双子图。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from analyze_compressor_power_bins import (
    CSV_NAME,
    METADATA_NAME,
    POWER_COLUMNS,
    STATE_COLUMNS,
    _load_stage_frames,
    _pair_at_lag,
)
from thermal_round1_data import ensure_safe_output_dir


BASE_DIR = Path(__file__).resolve().parent
DEFAULT_OUTPUT_DIR = BASE_DIR / "outputs" / "分析2"
FIGURE_NAME = "分析2_压缩机转速功率与能量贡献"
MEDIAN_COLOR = "#D55E00"
RUNTIME_COLOR = "#4C78A8"
ENERGY_COLOR = "#F58518"


def configure_matplotlib() -> None:
    """配置无界面绘图、中文字体和可编辑SVG文本。"""

    plt.rcParams.update(
        {
            "font.sans-serif": ["Microsoft YaHei", "SimHei", "DejaVu Sans"],
            "axes.unicode_minus": False,
            "svg.fonttype": "none",
            "svg.hashsalt": "analysis2-compressor-power-contribution",
            "figure.dpi": 120,
            "savefig.dpi": 180,
        }
    )


def _read_inputs(output_dir: Path) -> tuple[pd.DataFrame, dict[str, object]]:
    """读取已经验收的分箱表和分析元数据。"""

    table_path = output_dir / CSV_NAME
    metadata_path = output_dir / METADATA_NAME
    if not table_path.is_file() or not metadata_path.is_file():
        raise FileNotFoundError("缺少步骤03分箱表或分析元数据")
    table = pd.read_csv(table_path, encoding="utf-8-sig")
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    if len(table) != 31 or metadata.get("binning", {}).get("method") != "actual_level":
        raise ValueError("正式分箱输入不是已验收的31档实际转速表")
    return table, metadata


def _load_plot_samples(applied_lag_s: int) -> pd.DataFrame:
    """按正式滞后口径重载三天原始分布，且只保留联合有效样本。"""

    frames = _load_stage_frames()
    if applied_lag_s:
        frames = [_pair_at_lag(frame, applied_lag_s) for frame in frames]
    samples = pd.concat(frames, ignore_index=True)
    required = ["compressor_rpm", *STATE_COLUMNS, *POWER_COLUMNS]
    valid = samples[required].notna().all(axis=1)
    return samples.loc[valid, ["compressor_rpm", "liquid_consume_kw"]].copy()


def _as_bool(series: pd.Series) -> pd.Series:
    if pd.api.types.is_bool_dtype(series):
        return series.fillna(False)
    return series.astype(str).str.strip().str.lower().eq("true")


def build_figure(table: pd.DataFrame, metadata: dict[str, object]) -> plt.Figure:
    """构建两主子图：原始功率分布/分位数，以及时间/能量贡献。"""

    applied_lag_s = int(metadata["lag_analysis"]["applied_lag_s"])
    samples = _load_plot_samples(applied_lag_s)
    expected_rows = int(metadata["sample_counts"]["all_valid_rows"])
    if len(samples) != expected_rows:
        raise ValueError(f"绘图有效样本数漂移：期望{expected_rows}，实际{len(samples)}")

    table = table.sort_values("bin_order").copy()
    eligible = _as_bool(table["comparison_eligible"])
    valid_stats = table[
        [
            "rpm_actual_median",
            "all_liquid_power_median_kw",
            "all_liquid_power_p10_kw",
            "all_liquid_power_p90_kw",
        ]
    ].notna().all(axis=1)
    eligible_stats = table.loc[eligible & valid_stats]
    insufficient_stats = table.loc[~eligible & valid_stats]

    fig, axes = plt.subplots(
        2,
        1,
        figsize=(17, 12),
        sharex=True,
        gridspec_kw={"height_ratios": [1.65, 1.0]},
        constrained_layout=True,
    )
    fig.suptitle("三天合并：压缩机转速—液冷功率特性及能量贡献", fontsize=18)

    upper = axes[0]
    density = upper.hexbin(
        samples["compressor_rpm"].to_numpy(dtype=float),
        samples["liquid_consume_kw"].to_numpy(dtype=float),
        gridsize=(64, 42),
        bins="log",
        mincnt=1,
        cmap="viridis",
        linewidths=0.15,
        alpha=0.90,
    )
    colorbar = fig.colorbar(density, ax=upper, pad=0.012)
    colorbar.set_label("六边形内样本数（对数色阶）")

    x = eligible_stats["rpm_actual_median"].to_numpy(dtype=float)
    median = eligible_stats["all_liquid_power_median_kw"].to_numpy(dtype=float)
    p10 = eligible_stats["all_liquid_power_p10_kw"].to_numpy(dtype=float)
    p90 = eligible_stats["all_liquid_power_p90_kw"].to_numpy(dtype=float)
    errors = np.vstack((median - p10, p90 - median))
    positive = x > 0
    upper.errorbar(
        x[positive],
        median[positive],
        yerr=errors[:, positive],
        fmt="o-",
        color=MEDIAN_COLOR,
        ecolor=MEDIAN_COLOR,
        linewidth=1.8,
        elinewidth=1.1,
        capsize=2.5,
        markersize=4.5,
        label="达到60秒档位：中位数及P10～P90",
        zorder=4,
    )
    zero = x == 0
    if zero.any():
        upper.errorbar(
            x[zero],
            median[zero],
            yerr=errors[:, zero],
            fmt="o",
            color=MEDIAN_COLOR,
            ecolor=MEDIAN_COLOR,
            elinewidth=1.1,
            capsize=2.5,
            markersize=5,
            zorder=4,
        )
    if not insufficient_stats.empty:
        upper.scatter(
            insufficient_stats["rpm_actual_median"],
            insufficient_stats["all_liquid_power_median_kw"],
            marker="x",
            s=55,
            linewidths=1.6,
            color="#7A7A7A",
            label="未达到60秒档位（仅示位置）",
            zorder=5,
        )
    upper.set_ylabel("液冷机正向消耗功率（kW）")
    upper.set_title("a. 原始样本分布与实际转速档位功率分位数", loc="left")
    upper.grid(True, alpha=0.18)
    upper.legend(loc="upper left", framealpha=0.92)

    lower = axes[1]
    rpm = table["rpm_actual_median"].to_numpy(dtype=float)
    width = 19.0
    lower.bar(
        rpm - width / 2,
        table["all_runtime_share_pct"].to_numpy(dtype=float),
        width=width,
        color=RUNTIME_COLOR,
        label="运行时间占比",
    )
    lower.bar(
        rpm + width / 2,
        table["all_liquid_energy_share_pct"].to_numpy(dtype=float),
        width=width,
        color=ENERGY_COLOR,
        label="液冷耗电占比",
    )
    lower.set_title("b. 各实际转速档位的运行时间与液冷耗电贡献", loc="left")
    lower.set_xlabel("压缩机实际转速档位（rpm）")
    lower.set_ylabel("占已分类有效区间的比例（%）")
    lower.set_xticks(rpm)
    lower.set_xticklabels([str(int(value)) for value in rpm], rotation=55, ha="right", fontsize=8)
    lower.set_ylim(bottom=0.0)
    lower.grid(True, axis="y", alpha=0.20)
    lower.legend(loc="upper left", ncol=2, framealpha=0.92)

    upper.set_xlim(-80, max(rpm) + 80)
    lower.text(
        0.5,
        -0.36,
        (
            f"全部有效样本 n={len(samples):,}；功率积分使用原始时间戳；正式滞后={applied_lag_s}秒。"
            "0 rpm执行器状态不可比，未绘制固定基线或增量功率代理；占比分母为已分类有效区间。"
        ),
        transform=lower.transAxes,
        ha="center",
        va="top",
        fontsize=9,
        color="#444444",
    )
    return fig


def _atomic_savefig(fig: plt.Figure, output_dir: Path) -> list[Path]:
    paths: list[Path] = []
    for extension in ("svg", "png"):
        final_path = output_dir / f"{FIGURE_NAME}.{extension}"
        part_path = output_dir / f".{FIGURE_NAME}.{extension}.part"
        metadata = (
            {"Date": None, "Creator": "thermal-analysis2"}
            if extension == "svg"
            else {"Software": "thermal-analysis2"}
        )
        fig.savefig(part_path, format=extension, bbox_inches="tight", metadata=metadata)
        part_path.replace(final_path)
        paths.append(final_path)
    plt.close(fig)
    return paths


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    output_dir = ensure_safe_output_dir(args.output_dir.resolve())
    configure_matplotlib()
    table, metadata = _read_inputs(output_dir)
    figure = build_figure(table, metadata)
    paths = _atomic_savefig(figure, output_dir)
    for path in paths:
        print(f"已生成：{path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
