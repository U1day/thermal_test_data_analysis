"""验证《分析2》两张分阶段热响应综合图。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import xml.etree.ElementTree as ET

from PIL import Image, ImageStat
import pandas as pd

from plot_analysis2_stage_profiles import DEFAULT_OUTPUT_DIR, FIGURES, INPUT_NAME, load_table


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()
    output_dir = args.output_dir.resolve()
    table = load_table(output_dir / INPUT_NAME)
    checks: dict[str, object] = {
        "actual_input": table.attrs.get("input_path"),
        "input_rows": len(table),
        "unique_keys": int(table[["day_code", "stage_key"]].drop_duplicates().shape[0]),
        "known_missing_p100": table.loc[table["p100_cell_mean_c"].isna(), ["day_code", "stage_key"]].to_dict("records"),
        "figures": {},
    }
    for stem in FIGURES.values():
        png_path = output_dir / f"{stem}.png"
        svg_path = output_dir / f"{stem}.svg"
        if not png_path.is_file() or not svg_path.is_file():
            raise FileNotFoundError(f"缺少图像文件：{stem}")
        with Image.open(png_path) as image:
            image.verify()
        with Image.open(png_path) as image:
            width, height = image.size
            extrema = ImageStat.Stat(image.convert("L")).extrema[0]
        root = ET.parse(svg_path).getroot()
        svg_text = "".join(root.itertext())
        required_text = ["温升速率", "压缩机平均转速", "电池进/出水平均温度", "电芯平均温度", "放电", "充电"]
        missing_text = [text for text in required_text if text not in svg_text]
        if width < 2000 or height < 2000 or extrema[0] == extrema[1] or missing_text:
            raise ValueError(f"图像结构或中文文本验证失败：{stem}, missing={missing_text}")
        checks["figures"][stem] = {
            "png_bytes": png_path.stat().st_size,
            "svg_bytes": svg_path.stat().st_size,
            "png_size": [width, height],
            "grayscale_extrema": list(extrema),
            "required_chinese_text_present": True,
        }
    result_path = output_dir / "分析2_分阶段热响应综合图_验证结果.json"
    result_path.write_text(json.dumps(checks, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(checks, ensure_ascii=False, indent=2))
    print(f"验证结果：{result_path}")


if __name__ == "__main__":
    main()
