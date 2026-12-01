"""回读验证《分析2》压缩机转速—功率分箱统计表。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from analyze_compressor_power_bins import (
    CSV_NAME,
    MARKDOWN_NAME,
    METADATA_NAME,
    MIN_BIN_DURATION_S,
    STRATA,
    bin_table_columns,
)
from thermal_round1_data import BASE_DIR, ensure_safe_output_dir
from validate_thermal_analysis2 import _verify_source_hashes


DEFAULT_OUTPUT_DIR = BASE_DIR / "outputs" / "分析2"
VALIDATION_NAME = "分析2_压缩机转速功率分箱统计表_验证结果.json"
STAGE_TABLE_NAME = "分析2_三天十二阶段指标总表.csv"


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def _verify_structure(frame: pd.DataFrame, metadata: dict[str, object]) -> dict[str, object]:
    expected_columns = bin_table_columns()
    _require(list(frame.columns) == expected_columns, "CSV字段或顺序不符合合同")
    _require(len(frame) == metadata["binning"]["actual_level_count"], "行数与实际档位数不一致")
    _require(frame["bin_order"].tolist() == list(range(len(frame))), "bin_order不连续")
    _require(frame["rpm_bin_label"].is_unique, "转速档位标签不唯一")
    _require((frame["binning_method"] == metadata["binning"]["method"]).all(), "分箱方法不一致")
    _require(metadata["binning"]["method"] == "actual_level", "本数据未采用实际转速档位")
    _require(float(metadata["binning"]["near_50rpm_ratio"]) >= 0.95, "转速不满足实际50rpm档位条件")
    _require((frame["rpm_bin_label"] == "0 rpm").sum() == 1, "0 rpm组不是唯一一行")
    _require(frame["applied_power_lag_s"].nunique() == 1, "表内功率滞后不一致")
    _require(
        int(frame["applied_power_lag_s"].iloc[0]) == int(metadata["lag_analysis"]["applied_lag_s"]),
        "表内滞后与元数据不一致",
    )
    return {"rows": int(len(frame)), "columns": int(len(frame.columns))}


def _verify_scope_statistics(frame: pd.DataFrame) -> dict[str, object]:
    result: dict[str, object] = {}
    for scope in ("all", "stable30s"):
        duration = frame[f"{scope}_valid_duration_s"]
        energy = frame[f"{scope}_liquid_energy_kwh"]
        _require((duration >= 0.0).all(), f"{scope}出现负有效时长")
        _require((energy >= 0.0).all(), f"{scope}出现负液冷耗电")
        _require(frame[f"{scope}_runtime_share_pct"].between(0.0, 100.0).all(), f"{scope}时间占比越界")
        _require(frame[f"{scope}_liquid_energy_share_pct"].between(0.0, 100.0).all(), f"{scope}耗电占比越界")
        _require(abs(frame[f"{scope}_runtime_share_pct"].sum() - 100.0) <= 1e-8, f"{scope}时间占比合计不是100%")
        _require(abs(frame[f"{scope}_liquid_energy_share_pct"].sum() - 100.0) <= 1e-8, f"{scope}耗电占比合计不是100%")
        for power in ("liquid_power", "aux_power"):
            p10 = frame[f"{scope}_{power}_p10_kw"]
            median = frame[f"{scope}_{power}_median_kw"]
            p90 = frame[f"{scope}_{power}_p90_kw"]
            valid = p10.notna() & median.notna() & p90.notna()
            _require((p10[valid] <= median[valid]).all(), f"{scope} {power} P10大于中位数")
            _require((median[valid] <= p90[valid]).all(), f"{scope} {power} 中位数大于P90")
        result[scope] = {
            "duration_s": float(duration.sum()),
            "liquid_energy_kwh": float(energy.sum()),
            "runtime_share_sum_pct": float(frame[f"{scope}_runtime_share_pct"].sum()),
            "energy_share_sum_pct": float(frame[f"{scope}_liquid_energy_share_pct"].sum()),
        }
    _require(
        (frame["stable30s_valid_duration_s"] <= frame["all_valid_duration_s"]).all(),
        "稳定样本时长超过全部样本",
    )
    _require(
        (frame["stable30s_liquid_energy_kwh"] <= frame["all_liquid_energy_kwh"] + 1e-12).all(),
        "稳定样本耗电超过全部样本",
    )
    return result


def _verify_eligibility_and_strata(frame: pd.DataFrame) -> dict[str, object]:
    expected_all = frame["all_valid_duration_s"] >= MIN_BIN_DURATION_S
    expected_stable = frame["stable30s_valid_duration_s"] >= MIN_BIN_DURATION_S
    _require((frame["comparison_eligible"] == expected_all).all(), "全部样本60秒准入标记错误")
    _require((frame["stable30s_comparison_eligible"] == expected_stable).all(), "稳定样本60秒准入标记错误")
    _require(frame.loc[expected_all, "comparison_ineligible_reason"].isna().all(), "已准入档位仍有失败原因")
    _require(frame.loc[~expected_all, "comparison_ineligible_reason"].notna().all(), "未准入档位缺少原因")
    _require(frame.loc[expected_stable, "stable30s_comparison_ineligible_reason"].isna().all(), "稳定样本已准入仍有失败原因")
    _require(frame.loc[~expected_stable, "stable30s_comparison_ineligible_reason"].notna().all(), "稳定样本未准入缺少原因")
    for stratum in STRATA:
        duration = frame[f"{stratum}_valid_duration_s"]
        median = frame[f"{stratum}_liquid_power_median_kw"]
        _require(median[duration < MIN_BIN_DURATION_S].isna().all(), f"{stratum}不足60秒仍给出中位数")
        _require(median[duration >= MIN_BIN_DURATION_S].notna().all(), f"{stratum}达到60秒但中位数缺失")
    return {
        "all_eligible_bins": int(expected_all.sum()),
        "stable30s_eligible_bins": int(expected_stable.sum()),
    }


def _verify_baseline(frame: pd.DataFrame, metadata: dict[str, object]) -> dict[str, object]:
    valid = frame["baseline_valid"]
    _require(frame.loc[~valid, "baseline_liquid_power_kw"].isna().all(), "无效基线仍填写基线功率")
    _require(frame.loc[~valid, "compressor_incremental_power_proxy_kw"].isna().all(), "无效基线仍填写增量代理")
    _require(frame.loc[~valid, "baseline_invalid_reason"].notna().all(), "无效基线缺少原因")
    zero_mode_share = float(metadata["zero_rpm_baseline"]["mode_share"])
    if zero_mode_share < 0.80:
        _require(not valid.any(), "0 rpm主导状态不足80%时不应建立固定基线")
    return {
        "zero_rpm_mode_share": zero_mode_share,
        "baseline_valid_bins": int(valid.sum()),
    }


def _verify_lag(metadata: dict[str, object]) -> dict[str, object]:
    lag = metadata["lag_analysis"]
    _require(len(lag["scan"]) == 21, "滞后扫描不是-10到+10秒共21点")
    _require(lag["scan"][0]["lag_s"] == -10 and lag["scan"][-1]["lag_s"] == 10, "滞后扫描边界错误")
    improvement = float(lag["best_improvement_over_zero"])
    applied = int(lag["applied_lag_s"])
    if improvement < 0.002 or abs(int(lag["best_lag_s"])) == 10:
        _require(applied == 0, "不满足应用门槛时仍应用了滞后")
    return {
        "zero_lag_correlation": float(lag["zero_lag_correlation"]),
        "best_lag_s": int(lag["best_lag_s"]),
        "best_improvement_over_zero": improvement,
        "applied_lag_s": applied,
    }


def _verify_classified_coverage(
    output_dir: Path,
    frame: pd.DataFrame,
) -> dict[str, object]:
    stage_path = output_dir / STAGE_TABLE_NAME
    _require(stage_path.is_file(), f"缺少阶段总表：{stage_path}")
    stages = pd.read_csv(stage_path, encoding="utf-8-sig")
    stage_duration = float(stages["duration_s"].sum())
    stage_energy = float(stages["liquid_energy_kwh"].sum())
    classified_duration = float(frame["all_valid_duration_s"].sum())
    classified_energy = float(frame["all_liquid_energy_kwh"].sum())
    duration_coverage = classified_duration / stage_duration * 100.0
    energy_coverage = classified_energy / stage_energy * 100.0
    _require(classified_duration <= stage_duration + 1e-9, "分箱时长超过12阶段总时长")
    _require(classified_energy <= stage_energy + 1e-9, "分箱液冷耗电超过12阶段总耗电")
    _require(duration_coverage >= 95.0, "执行器状态有效的分箱时长覆盖低于95%")
    _require(energy_coverage >= 95.0, "执行器状态有效的分箱耗电覆盖低于95%")
    return {
        "stage_duration_s": stage_duration,
        "classified_duration_s": classified_duration,
        "unclassified_duration_s": stage_duration - classified_duration,
        "duration_coverage_pct": duration_coverage,
        "stage_liquid_energy_kwh": stage_energy,
        "classified_liquid_energy_kwh": classified_energy,
        "unclassified_liquid_energy_kwh": stage_energy - classified_energy,
        "liquid_energy_coverage_pct": energy_coverage,
        "unclassified_reason": "转速或四类执行器状态未成功对齐/无效；未补零或强行归箱",
    }


def _verify_markdown(path: Path, columns: list[str], frame: pd.DataFrame) -> dict[str, object]:
    text = path.read_text(encoding="utf-8")
    required = [
        "# 分析2：压缩机转速—功率分箱统计表",
        "## 分箱与样本准入",
        "## 全部有效样本功率与贡献",
        "## 连续稳定30秒样本功率与贡献",
        "## 执行器状态与0 rpm基线",
        "## 日期、方向和循环分层",
        "不等于效率最高或最优转速",
    ]
    _require(all(token in text for token in required), "Markdown缺少结构或结论边界")
    missing_columns = [column for column in columns if column not in text]
    _require(not missing_columns, f"Markdown缺少CSV字段：{missing_columns}")
    for label in frame["rpm_bin_label"]:
        _require(f"| {label} |" in text, f"Markdown缺少档位：{label}")
    return {"bytes": path.stat().st_size, "csv_columns_present": len(columns)}


def validate(output_dir: Path) -> dict[str, object]:
    output_dir = ensure_safe_output_dir(output_dir)
    csv_path = output_dir / CSV_NAME
    markdown_path = output_dir / MARKDOWN_NAME
    metadata_path = output_dir / METADATA_NAME
    _require(csv_path.is_file(), f"缺少CSV：{csv_path}")
    _require(markdown_path.is_file(), f"缺少Markdown：{markdown_path}")
    _require(metadata_path.is_file(), f"缺少元数据：{metadata_path}")
    frame = pd.read_csv(csv_path, encoding="utf-8-sig")
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    structure = _verify_structure(frame, metadata)
    scope_statistics = _verify_scope_statistics(frame)
    eligibility = _verify_eligibility_and_strata(frame)
    baseline = _verify_baseline(frame, metadata)
    lag = _verify_lag(metadata)
    classified_coverage = _verify_classified_coverage(output_dir, frame)
    markdown = _verify_markdown(markdown_path, bin_table_columns(), frame)
    source_hashes = _verify_source_hashes()
    return {
        "status": "passed",
        "csv": {"path": str(csv_path), "bytes": csv_path.stat().st_size, **structure},
        "markdown": markdown,
        "scope_statistics": scope_statistics,
        "eligibility": eligibility,
        "baseline": baseline,
        "lag": lag,
        "classified_coverage": classified_coverage,
        "source_hashes": source_hashes,
    }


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
    result = validate(output_dir)
    result_path = output_dir / VALIDATION_NAME
    _atomic_write_json(result, result_path)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print(f"已生成：{result_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
