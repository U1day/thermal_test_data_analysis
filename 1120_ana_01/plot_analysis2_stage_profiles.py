"""基于《分析2》十二阶段总表绘制两循环和第二循环的分阶段综合图。"""

from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
import numpy as np
import pandas as pd


BASE_DIR = Path(__file__).resolve().parent
DEFAULT_OUTPUT_DIR = BASE_DIR / "outputs" / "分析2"
INPUT_NAME = "分析2_三天十二阶段指标总表.csv"
FALLBACK_INPUT_NAME = "分析2_三天十二阶段指标总表-整理.xlsx"
FIGURES = {
    "full": "分析2_两循环分阶段热响应综合图",
    "cycle2": "分析2_第二循环分阶段热响应综合图",
}
DAY_ORDER = ("T2", "T3", "T4")
STAGE_ORDER = ("discharge1", "charge1", "discharge2", "charge2")
DAY_COLORS = {"T2": "#0072B2", "T3": "#D55E00", "T4": "#009E73"}
STAGE_COLORS = {"discharge": "#DDEEFF", "charge": "#FFE8D1"}
P_MARKERS = {25: "o", 50: "s", 75: "^", 100: "D"}


def configure_matplotlib() -> None:
    plt.rcParams.update(
        {
            "font.sans-serif": ["Microsoft YaHei", "SimHei", "DejaVu Sans"],
            "axes.unicode_minus": False,
            "svg.fonttype": "none",
            "svg.hashsalt": "analysis2-stage-profiles-v1",
            "figure.dpi": 120,
            "savefig.dpi": 180,
        }
    )


def load_table(path: Path) -> pd.DataFrame:
    source_path = path
    header = path.read_bytes()[:256]
    if b"E-SafeNet" in header or b"LOCK" in header:
        source_path = path.with_name(FALLBACK_INPUT_NAME)
        if not source_path.is_file():
            raise PermissionError(f"CSV已被E-SafeNet锁定，且缺少只读回退文件：{source_path}")
        table = pd.read_excel(source_path, sheet_name="分析2_三天十二阶段指标总表")
    else:
        table = pd.read_csv(path, encoding="utf-8-sig")
    required = {
        "day_code",
        "stage_key",
        "direction",
        "stage_start_bjt",
        "stage_end_bjt",
    }
    for q in range(1, 5):
        required.update(
            {
                f"q{q}_cell_mean_slope_c_per_h",
                f"q{q}_compressor_mean_rpm",
                f"q{q}_liquid_energy_kwh",
                f"q{q}_batt_inlet_mean_c",
                f"q{q}_batt_outlet_mean_c",
            }
        )
    required.update(f"p{p}_cell_mean_c" for p in (25, 50, 75, 100))
    missing = sorted(required.difference(table.columns))
    if missing:
        raise ValueError(f"总表缺少绘图字段：{missing}")
    if len(table) != 12 or table[["day_code", "stage_key"]].duplicated().any():
        raise ValueError("总表必须包含12行且(day_code, stage_key)主键唯一")
    if set(table["day_code"]) != set(DAY_ORDER) or set(table["stage_key"]) != set(STAGE_ORDER):
        raise ValueError("总表的日期或阶段集合与T2/T3/T4两循环配置不一致")
    table = table.copy()
    table["stage_start"] = pd.to_datetime(table["stage_start_bjt"], errors="raise")
    table["stage_end"] = pd.to_datetime(table["stage_end_bjt"], errors="raise")
    table["stage_rank"] = table["stage_key"].map({k: i for i, k in enumerate(STAGE_ORDER)})
    table = table.sort_values(["day_code", "stage_rank"]).reset_index(drop=True)
    table.attrs["input_path"] = str(source_path)
    return table


def view_table(table: pd.DataFrame, view: str) -> pd.DataFrame:
    stages = STAGE_ORDER if view == "full" else STAGE_ORDER[2:]
    selected = table[table["stage_key"].isin(stages)].copy()
    base_stage = "discharge1" if view == "full" else "discharge2"
    bases = (
        table.loc[table["stage_key"].eq(base_stage), ["day_code", "stage_start"]]
        .set_index("day_code")["stage_start"]
        .to_dict()
    )
    selected["base_time"] = selected["day_code"].map(bases)
    selected["start_h"] = (selected["stage_start"] - selected["base_time"]).dt.total_seconds() / 3600
    selected["end_h"] = (selected["stage_end"] - selected["base_time"]).dt.total_seconds() / 3600
    return selected


def quarter_points(day: pd.DataFrame) -> pd.DataFrame:
    rows: list[dict[str, float | int | str]] = []
    for row in day.itertuples(index=False):
        duration_h = row.end_h - row.start_h
        for q in range(1, 5):
            rows.append(
                {
                    "stage_key": row.stage_key,
                    "q": q,
                    "x": row.start_h + (q - 0.5) * duration_h / 4,
                    "slope": getattr(row, f"q{q}_cell_mean_slope_c_per_h"),
                    "rpm": getattr(row, f"q{q}_compressor_mean_rpm"),
                    "energy": getattr(row, f"q{q}_liquid_energy_kwh"),
                    "inlet": getattr(row, f"q{q}_batt_inlet_mean_c"),
                    "outlet": getattr(row, f"q{q}_batt_outlet_mean_c"),
                }
            )
    return pd.DataFrame(rows)


def percentile_points(day: pd.DataFrame) -> pd.DataFrame:
    rows: list[dict[str, float | int | str]] = []
    for row in day.itertuples(index=False):
        duration_h = row.end_h - row.start_h
        for p in (25, 50, 75, 100):
            rows.append(
                {
                    "stage_key": row.stage_key,
                    "p": p,
                    "x": row.start_h + p / 100 * duration_h,
                    "temperature": getattr(row, f"p{p}_cell_mean_c"),
                }
            )
    return pd.DataFrame(rows)


def add_stage_background(ax: plt.Axes, selected: pd.DataFrame) -> None:
    medians = (
        selected.groupby(["stage_rank", "stage_key", "direction"], as_index=False)[["start_h", "end_h"]]
        .median()
        .sort_values("stage_rank")
    )
    labels = {
        "discharge1": "第1次放电",
        "charge1": "第1次充电",
        "discharge2": "第2次放电",
        "charge2": "第2次充电",
    }
    for row in medians.itertuples(index=False):
        ax.axvspan(
            row.start_h,
            row.end_h,
            color=STAGE_COLORS[row.direction],
            alpha=0.42,
            linewidth=0,
            zorder=0,
        )
        ax.axvline(row.start_h, color="#777777", linewidth=0.65, alpha=0.45, zorder=1)
        ax.text(
            (row.start_h + row.end_h) / 2,
            0.985,
            labels[row.stage_key],
            transform=ax.get_xaxis_transform(),
            ha="center",
            va="top",
            fontsize=9,
            color="#444444",
        )
    ax.axvline(float(medians.iloc[-1]["end_h"]), color="#777777", linewidth=0.65, alpha=0.45)


def day_legend() -> list[Line2D]:
    return [Line2D([0], [0], color=DAY_COLORS[d], marker="o", lw=2, label=d) for d in DAY_ORDER]


def build_figure(table: pd.DataFrame, view: str) -> plt.Figure:
    selected = view_table(table, view)
    title = "T2～T4完整两循环分阶段热响应" if view == "full" else "T2～T4第二循环分阶段热响应"
    fig, axes = plt.subplots(4, 1, figsize=(19, 18), sharex=True, constrained_layout=True)
    fig.suptitle(title, fontsize=19, fontweight="bold")

    for ax in axes:
        add_stage_background(ax, selected)
        ax.grid(True, alpha=0.20, linewidth=0.7)

    # 1. 四分段温升速率
    ax1 = axes[0]
    for day_code in DAY_ORDER:
        points = quarter_points(selected[selected["day_code"].eq(day_code)])
        ax1.plot(points["x"], points["slope"], color=DAY_COLORS[day_code], marker="o", ms=4.5, lw=1.8)
    ax1.axhline(0, color="#555555", lw=0.9, alpha=0.7)
    ax1.set_ylabel("电芯平均温升速率\n（℃/h）")
    ax1.set_title("a. 各阶段Q1～Q4电芯平均温升速率", loc="left")
    ax1.legend(handles=day_legend(), loc="upper right", ncol=3, framealpha=0.92)

    # 2. 四分段压缩机转速和液冷耗电
    ax2 = axes[1]
    ax2r = ax2.twinx()
    for day_code in DAY_ORDER:
        points = quarter_points(selected[selected["day_code"].eq(day_code)])
        ax2.plot(points["x"], points["rpm"], color=DAY_COLORS[day_code], marker="o", ms=4, lw=1.8)
        ax2r.plot(
            points["x"], points["energy"], color=DAY_COLORS[day_code], marker="s", ms=3.8,
            lw=1.5, linestyle="--", alpha=0.88,
        )
    ax2.set_ylabel("压缩机平均转速（rpm）")
    ax2r.set_ylabel("液冷耗电量（kWh）")
    ax2.set_title("b. 各阶段Q1～Q4压缩机平均转速与液冷耗电", loc="left")
    metric_handles = [
        Line2D([0], [0], color="#333333", marker="o", lw=1.8, label="平均转速（左轴）"),
        Line2D([0], [0], color="#333333", marker="s", lw=1.5, ls="--", label="液冷耗电（右轴）"),
    ]
    ax2.legend(handles=day_legend() + metric_handles, loc="upper right", ncol=5, framealpha=0.92)

    # 3. 四分段进水温度和出水温度
    ax3 = axes[2]
    for day_code in DAY_ORDER:
        points = quarter_points(selected[selected["day_code"].eq(day_code)])
        ax3.plot(points["x"], points["inlet"], color=DAY_COLORS[day_code], marker="o", lw=1.8)
        ax3.plot(
            points["x"], points["outlet"], color=DAY_COLORS[day_code], marker="^",
            lw=1.5, ls="-.", alpha=0.88,
        )
    ax3.axhline(22, color="#555555", lw=0.9, alpha=0.7)
    ax3.set_ylabel("电池进/出水平均温度（℃）")
    ax3.set_title("c. 各阶段Q1～Q4电池进水与出水平均温度", loc="left")
    inlet_handles = [
        Line2D([0], [0], color="#333333", marker="o", lw=1.8, label="进水平均温度（左轴）"),
        Line2D([0], [0], color="#333333", marker="^", lw=1.5, ls="-.", label="出水平均温度（左轴）"),
    ]
    ax3.legend(handles=day_legend() + inlet_handles, loc="upper right", ncol=5, framealpha=0.92)

    # 4. 阶段累计电量25/50/75/100%位置的电芯平均温度
    ax4 = axes[3]
    for day_code in DAY_ORDER:
        points = percentile_points(selected[selected["day_code"].eq(day_code)])
        ax4.plot(points["x"], points["temperature"], color=DAY_COLORS[day_code], lw=1.5, alpha=0.82)
        for p, marker in P_MARKERS.items():
            part = points[points["p"].eq(p)]
            ax4.scatter(part["x"], part["temperature"], color=DAY_COLORS[day_code], marker=marker, s=31, zorder=3)
    percentile_handles = [
        Line2D([0], [0], color="#333333", marker=m, lw=0, label=f"P{p}") for p, m in P_MARKERS.items()
    ]
    ax4.set_ylabel("电芯平均温度（℃）")
    ax4.set_title("d. 各阶段累计电量P25/P50/P75/P100位置的电芯平均温度", loc="left")
    ax4.legend(handles=day_legend() + percentile_handles, loc="upper right", ncol=7, framealpha=0.92)
    ax4.set_xlabel(
        "相对时间（h）" + ("；0 h = 第一次放电开始" if view == "full" else "；0 h = 第二次放电开始"),
        labelpad=9,
    )

    xmin = min(0.0, float(selected["start_h"].min()))
    xmax = float(selected["end_h"].max())
    ax4.set_xlim(xmin - 0.03, xmax + 0.03)
    ax4.text(
        0.5,
        -0.19,
        "背景色：蓝色=放电，橙色=充电；背景边界采用T2～T4实际相对边界的中位数，数据点使用各日真实阶段时间。",
        transform=ax4.transAxes,
        ha="center",
        va="top",
        fontsize=10,
        color="#555555",
    )
    return fig


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()
    output_dir = args.output_dir.resolve()
    input_path = output_dir / INPUT_NAME
    if not input_path.is_file():
        raise FileNotFoundError(f"找不到输入总表：{input_path}")
    configure_matplotlib()
    table = load_table(input_path)
    print(f"实际读取输入：{table.attrs['input_path']}")
    for view, stem in FIGURES.items():
        fig = build_figure(table, view)
        fig.savefig(output_dir / f"{stem}.png", bbox_inches="tight")
        fig.savefig(output_dir / f"{stem}.svg", bbox_inches="tight")
        plt.close(fig)
        print(f"已生成：{output_dir / stem}.[png|svg]")


if __name__ == "__main__":
    main()
