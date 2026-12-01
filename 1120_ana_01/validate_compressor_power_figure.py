"""回读验证《分析2》压缩机转速—功率及能量贡献双子图。"""

from __future__ import annotations

import argparse
import json
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

import matplotlib.image as mpimg
import numpy as np
import pandas as pd

from analyze_compressor_power_bins import CSV_NAME, METADATA_NAME
from plot_compressor_power_contribution import DEFAULT_OUTPUT_DIR, FIGURE_NAME
from thermal_round1_data import ensure_safe_output_dir
from validate_thermal_analysis2 import _verify_source_hashes


VALIDATION_NAME = "分析2_压缩机转速功率与能量贡献_验证结果.json"


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def _as_bool(series: pd.Series) -> pd.Series:
    if pd.api.types.is_bool_dtype(series):
        return series.fillna(False)
    return series.astype(str).str.strip().str.lower().eq("true")


def _validate_png(path: Path) -> dict[str, object]:
    with path.open("rb") as handle:
        header = handle.read(24)
    _require(header[:8] == b"\x89PNG\r\n\x1a\n", "PNG签名无效")
    width, height = struct.unpack(">II", header[16:24])
    _require(width >= 2400 and height >= 1500, f"PNG尺寸过小：{width}x{height}")
    image = mpimg.imread(path)
    _require(image.ndim in (2, 3), "PNG像素结构异常")
    pixel_std = float(np.nanstd(image[..., :3] if image.ndim == 3 else image))
    _require(pixel_std > 0.03, "PNG像素变化过小，疑似空白图")
    return {
        "bytes": path.stat().st_size,
        "width": width,
        "height": height,
        "pixel_std": pixel_std,
    }


def _validate_svg(path: Path) -> dict[str, object]:
    root = ET.parse(path).getroot()
    _require(root.tag.endswith("svg"), "SVG根元素无效")
    axes = [node for node in root.iter() if node.attrib.get("id", "").startswith("axes_")]
    texts = ["".join(node.itertext()) for node in root.iter() if node.tag.endswith("text")]
    joined = "\n".join(texts)
    required_text = [
        "压缩机转速—液冷功率特性及能量贡献",
        "液冷机正向消耗功率（kW）",
        "压缩机实际转速档位（rpm）",
        "运行时间占比",
        "液冷耗电占比",
        "P10～P90",
        "0 rpm执行器状态不可比",
    ]
    missing = [token for token in required_text if token not in joined]
    _require(not missing, f"SVG缺少中文文本：{missing}")
    _require(len(axes) >= 3, f"SVG坐标轴组不足：{len(axes)}")
    _require(len(texts) >= 50, f"SVG文本节点过少：{len(texts)}")
    return {
        "bytes": path.stat().st_size,
        "axes_groups": len(axes),
        "text_nodes": len(texts),
        "required_text_matched": len(required_text),
    }


def _validate_data_contract(output_dir: Path) -> dict[str, object]:
    table = pd.read_csv(output_dir / CSV_NAME, encoding="utf-8-sig")
    metadata = json.loads((output_dir / METADATA_NAME).read_text(encoding="utf-8"))
    _require(len(table) == 31, f"分箱表应为31行，实际{len(table)}")
    _require(metadata["binning"]["method"] == "actual_level", "图应使用实际转速档位")
    _require(int(metadata["lag_analysis"]["applied_lag_s"]) == 0, "正式滞后不应漂移")
    _require(int(metadata["sample_counts"]["all_valid_rows"]) == 82054, "有效样本数漂移")
    eligible_count = int(_as_bool(table["comparison_eligible"]).sum())
    _require(eligible_count == 29, f"达到60秒档位数漂移：{eligible_count}")
    _require(not _as_bool(table["baseline_valid"]).any(), "0 rpm基线仍应全部不可用")
    runtime_sum = float(table["all_runtime_share_pct"].sum())
    energy_sum = float(table["all_liquid_energy_share_pct"].sum())
    _require(abs(runtime_sum - 100.0) < 1e-8, "运行时间占比不闭合")
    _require(abs(energy_sum - 100.0) < 1e-8, "液冷耗电占比不闭合")
    return {
        "rows": len(table),
        "binning_method": metadata["binning"]["method"],
        "all_valid_rows": int(metadata["sample_counts"]["all_valid_rows"]),
        "eligible_bins": eligible_count,
        "baseline_valid_bins": int(_as_bool(table["baseline_valid"]).sum()),
        "runtime_share_sum_pct": runtime_sum,
        "liquid_energy_share_sum_pct": energy_sum,
    }


def validate(output_dir: Path) -> dict[str, object]:
    svg_path = output_dir / f"{FIGURE_NAME}.svg"
    png_path = output_dir / f"{FIGURE_NAME}.png"
    _require(svg_path.is_file() and png_path.is_file(), "缺少成对SVG/PNG双子图")
    return {
        "status": "passed",
        "svg": _validate_svg(svg_path),
        "png": _validate_png(png_path),
        "data_contract": _validate_data_contract(output_dir),
        "source_hashes": _verify_source_hashes(),
    }


def _atomic_write_json(payload: dict[str, object], path: Path) -> None:
    part_path = path.with_name(f".{path.name}.part")
    part_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    part_path.replace(path)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    output_dir = ensure_safe_output_dir(args.output_dir.resolve())
    result = validate(output_dir)
    _atomic_write_json(result, output_dir / VALIDATION_NAME)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
