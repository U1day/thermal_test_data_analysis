"""验证T2～T4逐日三分钟热响应与液冷耗电图。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import numpy as np
import pandas as pd
from PIL import Image, ImageStat

from plot_analysis2_three_minute_timeseries import (
    CSV_NAME,
    DAY_CODES,
    DEFAULT_OUTPUT_DIR,
    FIGURE_STEM,
    MIN_COVERAGE_PCT,
    WINDOW_SECONDS,
)


VALIDATION_NAME = "分析2_三分钟热响应与液冷耗电图_验证结果.json"


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()
    output_dir = args.output_dir.resolve()
    csv_path = output_dir / CSV_NAME
    frame = pd.read_csv(csv_path, encoding="utf-8-sig")
    _require(set(frame["day_code"]) == set(DAY_CODES), "日期集合不是T2/T3/T4")
    _require(not frame[["day_code", "window_start_bjt"]].duplicated().any(), "三分钟窗口主键不唯一")
    start = pd.to_datetime(frame["window_start_bjt"])
    end = pd.to_datetime(frame["window_end_bjt"])
    mid = pd.to_datetime(frame["window_mid_bjt"])
    _require(((end - start).dt.total_seconds() == WINDOW_SECONDS).all(), "存在非180秒窗口")
    _require(((mid - start).dt.total_seconds() == WINDOW_SECONDS / 2).all(), "窗口点不在中点")
    _require((frame["compressor_mean_rpm"].dropna() >= 0).all(), "压缩机平均转速出现负值")
    _require((frame["liquid_energy_kwh"].dropna() >= 0).all(), "液冷耗电出现负值")

    metric_coverage = {
        "cell_max_temperature_mean_c": "cell_max_temperature_coverage_pct",
        "batt_inlet_temperature_mean_c": "batt_inlet_temperature_coverage_pct",
        "compressor_mean_rpm": "compressor_rpm_coverage_pct",
        "liquid_energy_kwh": "liquid_power_coverage_pct",
    }
    for metric, coverage in metric_coverage.items():
        _require(frame[coverage].between(0, 100.000001).all(), f"{coverage}越界")
        low = frame[coverage] < MIN_COVERAGE_PCT
        _require(frame.loc[low, metric].isna().all(), f"{metric}覆盖不足时未留空")
        _require(frame.loc[~low, metric].notna().all(), f"{metric}覆盖达标却缺失")

    t4 = frame[frame["day_code"].eq("T4")].sort_values("window_start_bjt")
    _require(t4["cell_max_temperature_mean_c"].tail(1).isna().all(), "T4末段温度缺口未保留")

    result: dict[str, object] = {
        "status": "passed",
        "csv": {"path": str(csv_path), "bytes": csv_path.stat().st_size, "rows": len(frame), "columns": len(frame.columns)},
        "days": {},
        "figures": {},
    }
    for code in DAY_CODES:
        day = frame[frame["day_code"].eq(code)]
        stem = FIGURE_STEM.format(day=code)
        day_csv_path = output_dir / f"{stem}.csv"
        _require(day_csv_path.is_file(), f"缺少与图同名的数据文件：{day_csv_path.name}")
        day_csv = pd.read_csv(day_csv_path, encoding="utf-8-sig")
        _require(list(day_csv.columns) == list(frame.columns), f"{code}同名CSV字段与汇总CSV不一致")
        _require(len(day_csv) == len(day), f"{code}同名CSV行数与汇总CSV不一致")
        _require(set(day_csv["day_code"]) == {code}, f"{code}同名CSV混入其他日期")
        required_metadata = {
            "stage_key",
            "stage_label",
            "direction",
            "cycle",
            "stage_start_bjt",
            "stage_end_bjt",
        }
        _require(required_metadata.issubset(day_csv.columns), f"{code}同名CSV缺少阶段背景字段")
        directions = set(day_csv["direction"].dropna().astype(str))
        _require(directions == {"charge", "discharge"}, f"{code}同名CSV方向字段错误")
        numeric_columns = [
            "elapsed_mid_min",
            "elapsed_mid_h",
            "cell_max_temperature_mean_c",
            "batt_inlet_temperature_mean_c",
            "compressor_mean_rpm",
            "liquid_energy_kwh",
        ]
        for column in numeric_columns:
            left = pd.to_numeric(day_csv[column], errors="coerce").to_numpy(dtype=float)
            right = pd.to_numeric(day[column], errors="coerce").to_numpy(dtype=float)
            _require(
                np.allclose(left, right, equal_nan=True),
                f"{code}同名CSV的{column}与实际绘图汇总数据不一致",
            )
        result["days"][code] = {
            "windows": len(day),
            "elapsed_last_mid_h": float(day["elapsed_mid_h"].max()),
            "temperature_missing_points": int(day["cell_max_temperature_mean_c"].isna().sum()),
            "inlet_missing_points": int(day["batt_inlet_temperature_mean_c"].isna().sum()),
            "rpm_missing_points": int(day["compressor_mean_rpm"].isna().sum()),
            "energy_missing_points": int(day["liquid_energy_kwh"].isna().sum()),
            "liquid_energy_sum_kwh": float(day["liquid_energy_kwh"].sum()),
            "figure_csv": {
                "path": str(day_csv_path),
                "bytes": day_csv_path.stat().st_size,
                "rows": len(day_csv),
                "columns": len(day_csv.columns),
            },
        }
        png_path, svg_path = output_dir / f"{stem}.png", output_dir / f"{stem}.svg"
        with Image.open(png_path) as image:
            image.verify()
        with Image.open(png_path) as image:
            size = list(image.size)
            extrema = list(ImageStat.Stat(image.convert("L")).extrema[0])
        root = ET.parse(svg_path).getroot()
        svg_text = "".join(root.itertext())
        required = ["三分钟", "电芯最高温度", "电池进水温度", "压缩机平均转速", "液冷机耗电量", "第1次放电", "第2次充电"]
        missing = [token for token in required if token not in svg_text]
        _require(size[0] >= 2500 and size[1] >= 1500 and extrema[0] != extrema[1] and not missing, f"{code}图像结构或中文验证失败：{missing}")
        result["figures"][stem] = {"png_bytes": png_path.stat().st_size, "svg_bytes": svg_path.stat().st_size, "png_size": size, "grayscale_extrema": extrema, "required_chinese_text_present": True}

    result_path = output_dir / VALIDATION_NAME
    result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print(f"验证结果：{result_path}")


if __name__ == "__main__":
    main()
