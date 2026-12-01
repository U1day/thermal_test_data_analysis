"""回读验证《分析2》三天十二阶段指标总表及源文件保护状态。"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from analyze_thermal_stage_metrics import (
    CSV_NAME,
    MARKDOWN_NAME,
    QUARTERS,
    markdown_section_contract,
    stage_table_columns,
)
from thermal_round1_data import BASE_DIR, DAY_CONFIGS, ensure_safe_output_dir


DEFAULT_OUTPUT_DIR = BASE_DIR / "outputs" / "分析2"
VALIDATION_NAME = "分析2_三天十二阶段指标总表_验证结果.json"
T23_AUDIT = BASE_DIR / "outputs" / "绘图1" / "输入数据审计.json"
T4_AUDIT = BASE_DIR / "outputs" / "绘图1_T4扩展" / "T4输入数据审计.json"
EXISTING_STATISTICS = BASE_DIR / "outputs" / "绘图1_T4扩展" / "绘图统计结果.json"


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest().upper()


def _verify_source_hashes() -> dict[str, object]:
    """对既有审计列出的 12 个源文件重新计算 SHA-256。"""

    t23 = json.loads(T23_AUDIT.read_text(encoding="utf-8"))
    t4 = json.loads(T4_AUDIT.read_text(encoding="utf-8"))
    records: list[dict[str, object]] = []
    for source in t23["source_files"]:
        path = Path(source["path"])
        current = _sha256(path)
        records.append(
            {
                "file": path.name,
                "exists": path.is_file(),
                "matches_audit": current == source["sha256"].upper(),
            }
        )
    t4_root = BASE_DIR.parent / "data" / "26-11-20测试数据_raw"
    for source in t4["source_files"]:
        path = t4_root / source["name"]
        current = _sha256(path)
        records.append(
            {
                "file": path.name,
                "exists": path.is_file(),
                "matches_audit": current == source["sha256"].upper(),
            }
        )
    _require(len(records) == 12, f"源文件数量不是12：{len(records)}")
    _require(all(record["matches_audit"] for record in records), "存在源文件哈希变化")
    return {"matched": 12, "total": 12, "files": records}


def _verify_keys_and_boundaries(frame: pd.DataFrame) -> None:
    key = ["day_code", "stage_key", "stage_start_bjt", "stage_end_bjt"]
    business_key = ["date", "cycle_no", "direction"]
    _require(not frame[key].isna().any().any(), "主键存在缺失")
    _require(not frame.duplicated(key).any(), "四字段主键不唯一")
    _require(not frame.duplicated(business_key).any(), "业务复核键不唯一")

    expected: set[tuple[str, str, str, str]] = set()
    for code, config in DAY_CONFIGS.items():
        for stage in config.stages:
            expected.add(
                (
                    code,
                    stage.key,
                    stage.start.strftime("%Y-%m-%d %H:%M:%S"),
                    stage.end.strftime("%Y-%m-%d %H:%M:%S"),
                )
            )
    actual = set(frame[key].itertuples(index=False, name=None))
    _require(actual == expected, "12阶段边界与公共已确认配置不一致")

    start = pd.to_datetime(frame["stage_start_bjt"])
    end = pd.to_datetime(frame["stage_end_bjt"])
    calculated = (end - start).dt.total_seconds().to_numpy(dtype=float)
    reported = frame["duration_s"].to_numpy(dtype=float)
    _require(np.allclose(calculated, reported), "duration_s 与阶段边界不一致")


def _verify_numeric_ranges(frame: pd.DataFrame) -> dict[str, object]:
    coverage_columns = [column for column in frame if column.endswith("_coverage_pct")]
    runtime_columns = [column for column in frame if column.endswith("_runtime_pct")]
    for column in [*coverage_columns, *runtime_columns]:
        values = pd.to_numeric(frame[column], errors="coerce").dropna()
        _require(values.between(0.0, 100.0).all(), f"{column} 超出0～100%")

    energy_columns = [
        column
        for column in frame
        if column.endswith("_energy_kwh") or column == "storage_abs_energy_kwh"
    ]
    for column in energy_columns:
        values = pd.to_numeric(frame[column], errors="coerce").dropna()
        _require((values >= 0.0).all(), f"{column} 出现负耗电")

    for column in ("rpm_liquid_corr", "rpm_aux_corr"):
        values = pd.to_numeric(frame[column], errors="coerce").dropna()
        _require(values.between(-1.0, 1.0).all(), f"{column} 超出相关系数范围")

    peak_offsets = pd.to_numeric(
        frame["stage_cell_max_peak_offset_to_end_s"], errors="coerce"
    ).dropna()
    post_lags = pd.to_numeric(frame["post_stage_peak_lag_s"], errors="coerce").dropna()
    _require((peak_offsets <= 0.0).all(), "阶段内峰值时刻晚于阶段结束")
    _require((post_lags >= 0.0).all(), "结束后峰值滞后为负")

    _require((frame["storage_abs_energy_kwh"] > 0.0).all(), "阶段储能积分电量非正")
    _require((frame["liquid_energy_kwh"] >= 0.0).all(), "液冷耗电为负")
    quarter_inlet_columns: list[str] = []
    quarter_outlet_columns: list[str] = []
    for quarter, _, _ in QUARTERS:
        inlet_column = f"{quarter}_batt_inlet_mean_c"
        bias_column = f"{quarter}_batt_inlet_signed_bias_to_22c_c"
        outlet_column = f"{quarter}_batt_outlet_mean_c"
        quarter_inlet_columns.append(inlet_column)
        quarter_outlet_columns.append(outlet_column)
        inlet = pd.to_numeric(frame[inlet_column], errors="coerce")
        bias = pd.to_numeric(frame[bias_column], errors="coerce")
        outlet = pd.to_numeric(frame[outlet_column], errors="coerce")
        _require(inlet.notna().all() and outlet.notna().all(), f"{quarter} 四分段水温存在缺失")
        _require(np.allclose(bias, inlet - 22.0), f"{quarter} 进水温度与22℃偏差不一致")
        _require(inlet.between(-20.0, 80.0).all(), f"{quarter} 进水温度超出合理范围")
        _require(outlet.between(-20.0, 80.0).all(), f"{quarter} 出水温度超出合理范围")
    return {
        "coverage_min_pct": float(frame[coverage_columns].min().min()),
        "coverage_max_pct": float(frame[coverage_columns].max().max()),
        "storage_energy_min_kwh": float(frame["storage_abs_energy_kwh"].min()),
        "storage_energy_max_kwh": float(frame["storage_abs_energy_kwh"].max()),
        "liquid_energy_min_kwh": float(frame["liquid_energy_kwh"].min()),
        "liquid_energy_max_kwh": float(frame["liquid_energy_kwh"].max()),
        "quarter_batt_inlet_min_c": float(frame[quarter_inlet_columns].min().min()),
        "quarter_batt_inlet_max_c": float(frame[quarter_inlet_columns].max().max()),
        "quarter_batt_outlet_min_c": float(frame[quarter_outlet_columns].min().min()),
        "quarter_batt_outlet_max_c": float(frame[quarter_outlet_columns].max().max()),
    }


def _verify_t4_missing_tail(frame: pd.DataFrame) -> dict[str, object]:
    record = frame.loc[
        (frame["day_code"] == "T4") & (frame["stage_key"] == "charge2")
    ]
    _require(len(record) == 1, "未唯一定位T4第二次充电")
    row = record.iloc[0]
    _require(
        row["temperature_end_boundary_method"] == "unavailable_long_gap",
        "T4第二次充电温度结束边界未标记为长缺口不可用",
    )
    required_missing = [
        "delta_end_start_cell_mean_c",
        "delta_end_start_cell_max_c",
        "p100_cell_max_c",
        "p100_cell_mean_c",
        "post_stage_cell_max_peak_c",
        "post_stage_peak_lag_s",
    ]
    _require(row[required_missing].isna().all(), "T4末段缺测字段被填充或外推")
    _require(
        float(row["temperature_coverage_pct"]) < 100.0,
        "T4第二次充电温度覆盖率错误地为100%",
    )
    return {
        "temperature_end_boundary_method": row["temperature_end_boundary_method"],
        "temperature_end_nearest_offset_s": float(
            row["temperature_end_nearest_offset_s"]
        ),
        "temperature_coverage_pct": float(row["temperature_coverage_pct"]),
        "missing_fields_verified": required_missing,
    }


def _verify_existing_energy_baseline(frame: pd.DataFrame) -> dict[str, object]:
    """逐阶段对照既有三天验收统计中的两项积分结果。"""

    payload = json.loads(EXISTING_STATISTICS.read_text(encoding="utf-8"))
    storage_differences: list[float] = []
    liquid_differences: list[float] = []
    for _, row in frame.iterrows():
        baseline = payload["days"][row["day_code"]]["stages"][row["stage_key"]]
        storage_differences.append(
            abs(
                float(row["storage_abs_energy_kwh"])
                - float(baseline["storage_abs_integral_kwh"])
            )
        )
        liquid_differences.append(
            abs(
                float(row["liquid_energy_kwh"])
                - float(baseline["liquid_consume_integral_kwh"])
            )
        )
    max_storage = max(storage_differences)
    max_liquid = max(liquid_differences)
    _require(max_storage <= 1e-9, "储能积分与既有验收统计不一致")
    _require(max_liquid <= 1e-9, "液冷积分与既有验收统计不一致")
    return {
        "stages_compared": 12,
        "max_storage_energy_abs_difference_kwh": max_storage,
        "max_liquid_energy_abs_difference_kwh": max_liquid,
    }


def _verify_quarter_closure(frame: pd.DataFrame) -> dict[str, object]:
    duration_sum = frame[[f"q{i}_duration_s" for i in range(1, 5)]].sum(axis=1)
    duration_gap = frame["duration_s"] - duration_sum
    energy_sum = frame[[f"q{i}_liquid_energy_kwh" for i in range(1, 5)]].sum(axis=1)
    energy_gap = frame["liquid_energy_kwh"] - energy_sum
    _require(duration_gap.between(0.0, 4.0).all(), "四分段时长离散缺口超过4秒")
    _require(energy_gap.between(0.0, 0.002).all(), "四分段液冷耗电离散缺口超过0.002kWh")
    return {
        "duration_gap_min_s": float(duration_gap.min()),
        "duration_gap_max_s": float(duration_gap.max()),
        "liquid_energy_gap_min_kwh": float(energy_gap.min()),
        "liquid_energy_gap_max_kwh": float(energy_gap.max()),
        "reason": "四分点落在相邻原始秒级样本之间；各Q只使用区间内原始样本，不跨边界虚构样本",
    }


def _extract_markdown_table(text: str, title: str) -> tuple[list[str], list[list[str]]]:
    """提取指定二级标题后的首个Markdown表格。"""

    lines = text.splitlines()
    heading = f"## {title}"
    _require(heading in lines, f"Markdown缺少分组：{title}")
    start = lines.index(heading) + 1
    while start < len(lines) and not lines[start].startswith("|"):
        start += 1
    _require(start + 1 < len(lines), f"Markdown分组没有表格：{title}")
    table_lines: list[str] = []
    while start < len(lines) and lines[start].startswith("|"):
        table_lines.append(lines[start])
        start += 1

    def parse_row(line: str) -> list[str]:
        return [cell.strip() for cell in line.strip().strip("|").split("|")]

    header = parse_row(table_lines[0])
    rows = [parse_row(line) for line in table_lines[2:]]
    return header, rows


def _verify_markdown(path: Path, frame: pd.DataFrame) -> dict[str, object]:
    text = path.read_text(encoding="utf-8")
    required = [
        "# 分析2：T2、T3、T4 三天十二阶段指标总表",
        "## 基本信息、阶段能量与覆盖",
        "## 边界取值证据",
        "## 阶段开始热状态",
        "## 阶段热响应与能量进度温度",
        "## 四分段升温速率",
        "## 进水与进出水温差",
        "## 四分段压缩机响应",
        "## 四分段液冷功率与耗电",
        "## 阶段能耗强度与转速同步关系",
        "不是实测SOC",
        "start_aux_minus_liquid_power_kw",
        "不新增或改变CSV字段",
        "NA",
    ]
    missing = [token for token in required if token not in text]
    _require(not missing, f"Markdown缺少结构或口径文本：{missing}")

    expected_pairs = [
        (code, stage.key) for code in DAY_CONFIGS for stage in DAY_CONFIGS[code].stages
    ]
    displayed_columns: set[str] = set()
    section_results: dict[str, object] = {}
    start_rows: list[list[str]] | None = None
    start_header: list[str] | None = None
    for title, key, columns in markdown_section_contract():
        expected_header = [*key, *[column for column in columns if column not in key]]
        header, rows = _extract_markdown_table(text, title)
        _require(header == expected_header, f"Markdown分组字段不符合展示合同：{title}")
        _require(len(rows) == 12, f"Markdown分组不是12行：{title} -> {len(rows)}")
        day_index = header.index("day_code")
        stage_index = header.index("stage_key")
        actual_pairs = [(row[day_index], row[stage_index]) for row in rows]
        _require(actual_pairs == expected_pairs, f"Markdown分组阶段顺序不一致：{title}")
        displayed_columns.update(column for column in header if column in frame.columns)
        section_results[title] = {"rows": len(rows), "columns": len(header)}
        if title == "阶段开始热状态":
            start_header, start_rows = header, rows

    _require(start_header is not None and start_rows is not None, "缺少阶段开始热状态表")
    derived_index = start_header.index("start_aux_minus_liquid_power_kw")
    for expected, row in zip(
        (frame["start_aux_power_kw"] - frame["start_liquid_power_kw"]).to_numpy(dtype=float),
        start_rows,
        strict=True,
    ):
        actual_text = row[derived_index]
        if np.isnan(expected):
            _require(actual_text == "NA", "开始辅助减液冷功率的缺失显示错误")
        else:
            _require(abs(float(actual_text) - expected) < 1e-6, "开始辅助减液冷功率计算错误")

    hidden_columns = [column for column in frame.columns if column not in displayed_columns]
    return {
        "bytes": path.stat().st_size,
        "required_tokens": len(required),
        "sections": section_results,
        "csv_columns_displayed": len(displayed_columns),
        "csv_columns_intentionally_hidden": hidden_columns,
        "markdown_only_derived_columns": ["start_aux_minus_liquid_power_kw"],
    }


def validate(output_dir: Path) -> dict[str, object]:
    output_dir = ensure_safe_output_dir(output_dir)
    csv_path = output_dir / CSV_NAME
    markdown_path = output_dir / MARKDOWN_NAME
    _require(csv_path.is_file(), f"缺少CSV：{csv_path}")
    _require(markdown_path.is_file(), f"缺少Markdown：{markdown_path}")

    frame = pd.read_csv(csv_path, encoding="utf-8-sig")
    expected_columns = stage_table_columns()
    _require(list(frame.columns) == expected_columns, "CSV字段或字段顺序不符合合同")
    _require(len(frame) == 12, f"CSV不是12行：{len(frame)}")
    _verify_keys_and_boundaries(frame)
    numeric = _verify_numeric_ranges(frame)
    t4 = _verify_t4_missing_tail(frame)
    existing_energy_baseline = _verify_existing_energy_baseline(frame)
    quarter_closure = _verify_quarter_closure(frame)
    markdown = _verify_markdown(markdown_path, frame)
    source_hashes = _verify_source_hashes()
    return {
        "status": "passed",
        "csv": {
            "path": str(csv_path),
            "bytes": csv_path.stat().st_size,
            "rows": int(len(frame)),
            "columns": int(len(frame.columns)),
        },
        "markdown": markdown,
        "numeric_ranges": numeric,
        "t4_missing_tail": t4,
        "existing_energy_baseline": existing_energy_baseline,
        "quarter_closure": quarter_closure,
        "source_hashes": source_hashes,
    }


def _atomic_write_json(payload: dict[str, object], path: Path) -> None:
    part = path.with_name(f".{path.name}.part")
    part.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    part.replace(path)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    output_dir = ensure_safe_output_dir(args.output_dir)
    result = validate(output_dir)
    result_path = output_dir / VALIDATION_NAME
    _atomic_write_json(result, result_path)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print(f"已生成：{result_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
