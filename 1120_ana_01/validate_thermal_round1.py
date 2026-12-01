"""回读验证热管理第一轮绘图及T4扩展的PNG、SVG和统计JSON。"""

from __future__ import annotations

import argparse
import json
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pandas as pd

from thermal_round1_data import DAY_CONFIGS, DEFAULT_OUTPUT_DIR


EXPECTED_STAGE_SEQUENCE = (
    ("discharge1", "discharge", "第一次放电", 1),
    ("charge1", "charge", "第一次充电", 1),
    ("discharge2", "discharge", "第二次放电", 2),
    ("charge2", "charge", "第二次充电", 2),
)


VALIDATION_PROFILES = {
    "base": {
        "days": ("T2", "T3"),
        "figures": {
            "overview": [
                "T2_2026-11-18_运行全景图",
                "T3_2026-11-19_运行全景图",
            ],
            "comparison": [
                "T2_T3_四次充电对比图",
                "T2_T3_四次放电对比图",
            ],
            "pack": [
                "T2_2026-11-18_分PACK温度图",
                "T3_2026-11-19_分PACK温度图",
            ],
        },
    },
    "t4-day": {
        "days": ("T4",),
        "figures": {
            "overview": ["T4_2026-11-20_运行全景图"],
            "comparison": [],
            "pack": ["T4_2026-11-20_分PACK温度图"],
        },
    },
    "t4-extension": {
        "days": ("T2", "T3", "T4"),
        "figures": {
            "overview": ["T4_2026-11-20_运行全景图"],
            "comparison": [
                "T2_T3_T4_六次充电对比图",
                "T2_T3_T4_六次放电对比图",
            ],
            "pack": ["T4_2026-11-20_分PACK温度图"],
        },
    },
}


def validate_png(path: Path) -> dict[str, object]:
    """检查PNG签名、IHDR尺寸和非空文件。"""

    with path.open("rb") as handle:
        header = handle.read(24)
    if len(header) < 24 or header[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"PNG签名无效：{path}")
    width, height = struct.unpack(">II", header[16:24])
    if width < 100 or height < 100:
        raise ValueError(f"PNG尺寸异常：{path} -> {width}x{height}")
    return {"bytes": path.stat().st_size, "width": width, "height": height}


def validate_svg(path: Path) -> dict[str, object]:
    """解析SVG XML并检查Matplotlib坐标轴和文本元素。"""

    root = ET.parse(path).getroot()
    if not root.tag.endswith("svg"):
        raise ValueError(f"SVG根元素无效：{path}")
    axes_groups = [
        element
        for element in root.iter()
        if element.attrib.get("id", "").startswith("axes_")
    ]
    text_nodes = [element for element in root.iter() if element.tag.endswith("text")]
    if not axes_groups:
        raise ValueError(f"SVG中未找到坐标轴：{path}")
    if not text_nodes:
        raise ValueError(f"SVG中未找到可编辑文本：{path}")
    return {
        "bytes": path.stat().st_size,
        "axes_groups": len(axes_groups),
        "text_nodes": len(text_nodes),
    }


PLOT_DATA_COLUMNS = {
    "overview": {
        "day_code",
        "date",
        "time_bjt",
        "stage_key",
        "stage_label",
        "direction",
        "cycle",
        "stage_liquid_consume_integral_kwh",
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
    },
    "pack": {
        "day_code",
        "date",
        "time_bjt",
        "stage_key",
        "stage_label",
        "direction",
        "cycle",
        *{f"pack{index}_{metric}_c" for index in range(1, 6) for metric in ("mean", "max")},
    },
    "comparison": {
        "day_code",
        "date",
        "stage_key",
        "stage_label",
        "direction",
        "cycle",
        "stage_start_bjt",
        "stage_end_bjt",
        "scenario_label",
        "line_color",
        "line_style",
        "energy_progress_pct",
        "temp_max_c",
        "temp_delta_c",
        "water_delta_c",
        "compressor_rpm",
        "observable_aux_kw",
    },
}


def validate_plot_csv(
    path: Path,
    group_name: str,
    base_name: str,
    expected_days: tuple[str, ...],
) -> dict[str, object]:
    """检查与图同名的CSV确实覆盖该图的横轴、曲线和阶段信息。"""

    if not path.is_file():
        raise FileNotFoundError(f"缺少同名绘图数据：{path.name}")
    frame = pd.read_csv(path, encoding="utf-8-sig")
    missing = sorted(PLOT_DATA_COLUMNS[group_name] - set(frame.columns))
    if missing:
        raise ValueError(f"{path.name}缺少绘图字段：{missing}")
    if frame.empty:
        raise ValueError(f"绘图数据为空：{path.name}")
    actual_days = set(frame["day_code"].dropna().astype(str))
    if not actual_days or not actual_days.issubset(set(expected_days)):
        raise ValueError(f"{path.name}日期代码异常：{sorted(actual_days)}")

    if group_name in {"overview", "pack"}:
        if len(actual_days) != 1:
            raise ValueError(f"单日图CSV必须只含一天：{path.name}")
        times = pd.to_datetime(frame["time_bjt"], errors="coerce")
        if times.isna().any() or times.duplicated().any() or not times.is_monotonic_increasing:
            raise ValueError(f"{path.name}北京时间轴无效、重复或未排序")
        directions = set(frame["direction"].dropna().astype(str))
        if not directions.issubset({"charge", "discharge"}):
            raise ValueError(f"{path.name}包含错误方向：{sorted(directions)}")
    else:
        expected_direction = "charge" if "充电" in base_name else "discharge"
        directions = set(frame["direction"].dropna().astype(str))
        if directions != {expected_direction}:
            raise ValueError(
                f"{path.name}方向应为{expected_direction}，实际为{sorted(directions)}"
            )
        expected_scenarios = 2 * len(expected_days)
        groups = frame.groupby(["day_code", "stage_key"], sort=False)
        if len(groups) != expected_scenarios or len(frame) != expected_scenarios * 201:
            raise ValueError(
                f"{path.name}应为{expected_scenarios}条曲线×201点，实际{len(groups)}条、{len(frame)}行"
            )
        expected_grid = np.linspace(0.0, 100.0, 201)
        for scenario, scenario_frame in groups:
            progress = scenario_frame["energy_progress_pct"].to_numpy(dtype=float)
            if len(progress) != 201 or not np.allclose(progress, expected_grid):
                raise ValueError(f"{path.name}情景{scenario}的累计电量比例网格错误")

    return {
        "bytes": path.stat().st_size,
        "rows": len(frame),
        "columns": len(frame.columns),
        "days": sorted(actual_days),
    }


def validate_statistics(path: Path, expected_days: tuple[str, ...]) -> dict[str, object]:
    """检查统计JSON的日期、阶段数和非SOC命名约束。"""

    payload = json.loads(path.read_text(encoding="utf-8"))
    actual_days = set(payload.get("days", {}))
    if actual_days != set(expected_days):
        raise ValueError(
            f"统计JSON日期应为{list(expected_days)}，实际为{sorted(actual_days)}"
        )
    stage_count = sum(
        len(day_payload.get("stages", {})) for day_payload in payload["days"].values()
    )
    expected_stage_count = 4 * len(expected_days)
    if stage_count != expected_stage_count:
        raise ValueError(
            f"统计JSON阶段数应为{expected_stage_count}，实际为{stage_count}"
        )
    expected_keys = [item[0] for item in EXPECTED_STAGE_SEQUENCE]
    for day_code in expected_days:
        stages = payload["days"][day_code].get("stages", {})
        if list(stages) != expected_keys:
            raise ValueError(
                f"{day_code}阶段顺序或方向键错误：{list(stages)}"
            )
        for key, kind, label, cycle in EXPECTED_STAGE_SEQUENCE:
            stage = stages[key]
            if (
                stage.get("kind") != kind
                or stage.get("label") != label
                or int(stage.get("cycle", -1)) != cycle
            ):
                raise ValueError(f"{day_code} {key}的方向、标签或循环号错误")
    definition = payload.get("definition", {})
    progress_text = str(definition.get("energy_progress", ""))
    if "not measured SOC" not in progress_text:
        raise ValueError("统计JSON未明确累计电量比例不是实测SOC")
    return {
        "bytes": path.stat().st_size,
        "days": len(expected_days),
        "stages": stage_count,
    }


def validate_stage_config(expected_days: tuple[str, ...]) -> None:
    """检查公共配置中的阶段顺序、方向、标签和循环号。"""

    for day_code in expected_days:
        actual = tuple(
            (stage.key, stage.kind, stage.label, stage.cycle)
            for stage in DAY_CONFIGS[day_code].stages
        )
        if actual != EXPECTED_STAGE_SEQUENCE:
            raise ValueError(f"{day_code}公共阶段配置错误：{actual}")


def validate_output(output_dir: Path, expect: str, profile_name: str) -> dict[str, object]:
    """按照步骤范围回读预期产物，返回结构化验证结果。"""

    profile = VALIDATION_PROFILES[profile_name]
    validate_stage_config(profile["days"])
    figure_groups = profile["figures"]
    groups = figure_groups if expect == "all" else {expect: figure_groups[expect]}
    result: dict[str, object] = {
        "output_dir": str(output_dir),
        "profile": profile_name,
        "figures": {},
    }
    for group_name, base_names in groups.items():
        group_result: dict[str, object] = {}
        for base_name in base_names:
            svg_path = output_dir / f"{base_name}.svg"
            png_path = output_dir / f"{base_name}.png"
            csv_path = output_dir / f"{base_name}.csv"
            if not svg_path.is_file() or not png_path.is_file():
                raise FileNotFoundError(f"缺少成对图像：{base_name}.svg/png")
            group_result[base_name] = {
                "svg": validate_svg(svg_path),
                "png": validate_png(png_path),
                "csv": validate_plot_csv(
                    csv_path, group_name, base_name, profile["days"]
                ),
            }
        result["figures"][group_name] = group_result

    statistics_path = output_dir / "绘图统计结果.json"
    if not statistics_path.is_file():
        raise FileNotFoundError(f"缺少统计文件：{statistics_path}")
    result["statistics"] = validate_statistics(statistics_path, profile["days"])
    return result


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument(
        "--expect", choices=["overview", "comparison", "pack", "all"], default="all"
    )
    parser.add_argument(
        "--profile", choices=sorted(VALIDATION_PROFILES), default="base"
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    result = validate_output(args.output_dir.resolve(), args.expect, args.profile)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
