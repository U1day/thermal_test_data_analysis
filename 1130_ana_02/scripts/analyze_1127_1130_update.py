"""Supplement 27/30 thermal results and four-day liquid-cooler energy.

All raw files are read only. Reuse the existing meter/BMS loaders, stage logic,
three-minute aggregator, and compressor plotter.
"""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from analyze_1125_1127 import (
    THERMAL, METER, DayConfig, load_meter, local_bms_current,
    stage_rows, cooling_row, runs, write_csv,
)
from thermal_round1_data import load_bms_single, load_liquid
from stage_temperature_and_rpm import stage_table, rpm_plot
from plot_three_minute_25_26 import aggregate_one, figure_for, bounds, clip_to_cutoff
from plot_analysis2_three_minute_timeseries import (
    configure_matplotlib, _save_figure_atomic,
)

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / 'outputs' / '11-30补充分析' / '温度截止修正'
OLD = HERE.parent / 'outputs' / '25-27查看'
DAY_LIST = (25, 26, 27, 30)


def source_config(day: int) -> tuple[DayConfig, Path]:
    folder = next((THERMAL / 'data').glob(f'26-11-{day:02d}*'))
    single = next(folder.glob('*ems.bmsSingle_*.csv'))
    liquid = next(p for p in folder.glob('*.csv')
                  if 'ems.bms' not in p.name and 'meter' not in p.name)
    meter = next(folder.glob('*meter-power-record.csv')) if day == 30 else METER
    config = DayConfig(str(day), pd.Timestamp(f'2026-11-{day:02d}').date(),
                       liquid, single, meter, ())
    return config, next(folder.glob('*ems.bms_*.csv'))


def integrate_energy(frame: pd.DataFrame) -> tuple[float, float]:
    """Return kWh and covered seconds; exclude missing or >2 s intervals."""
    power = frame['liquid_consume_kw'].to_numpy(dtype=float)
    dt = frame.time.diff().dt.total_seconds().to_numpy(dtype=float)[1:]
    valid = np.isfinite(power[:-1]) & np.isfinite(power[1:]) & (dt > 0) & (dt <= 2)
    energy = float(np.sum((power[:-1][valid] + power[1:][valid]) * 0.5 * dt[valid]) / 3600)
    return energy, float(np.sum(dt[valid]))


def energy_row(day: int, meter: pd.DataFrame, cutoff: pd.Timestamp | None,
               cutoff_basis: str) -> dict:
    """Integrate to the temperature endpoint; keep full-meter value as reference."""
    meter = meter.assign(liquid_consume_kw=(-meter['liquid_power_kw']).clip(lower=0.0))
    full_energy, full_covered = integrate_energy(meter)
    full_span = float((meter.time.iloc[-1] - meter.time.iloc[0]).total_seconds())
    if cutoff is None:
        target_span, observed_energy, covered, complete = np.nan, np.nan, np.nan, False
        status = '无符合规则的冷却截止时刻，不能计算指定总耗电'
    else:
        clipped = clip_to_cutoff(meter, 'liquid_consume_kw', cutoff)
        observed_energy, covered = integrate_energy(clipped)
        target_span = float((cutoff - meter.time.iloc[0]).total_seconds())
        complete = (meter.time.iloc[0] <= cutoff <= meter.time.iloc[-1]
                    and abs(covered - target_span) < 1e-5)
        status = ('已覆盖指定截止时刻' if complete else
                  '电表早于温度截止结束；仅有截止前部分观测耗电，完整总耗电未知')
    return {
        '日期': f'2026-11-{day:02d}', '电表首条_北京时间': meter.time.iloc[0],
        '电表末条_北京时间': meter.time.iloc[-1], '电表记录数': len(meter),
        '指定截止_北京时间': cutoff if cutoff is not None else pd.NaT,
        '截止依据': cutoff_basis, '指定范围秒数': target_span,
        '指定范围有效积分秒数': covered,
        '指定范围覆盖率_pct': float(100 * covered / target_span) if cutoff is not None and target_span > 0 else np.nan,
        '截止前已观测耗电_kWh': observed_energy,
        '液冷机总耗电_kWh': observed_energy if complete else np.nan,
        '计算状态': status,
        '电表全记录参考耗电_kWh': full_energy,
        '电表全记录有效积分秒数': full_covered,
        '电表全记录覆盖率_pct': float(100 * full_covered / full_span) if full_span else np.nan,
        '电表正向电能首值_kWh': meter.liquid_forward_energy_kwh.iloc[0],
        '电表正向电能末值_kWh': meter.liquid_forward_energy_kwh.iloc[-1],
        '正向电能差_kWh': float(meter.liquid_forward_energy_kwh.iloc[-1] - meter.liquid_forward_energy_kwh.iloc[0]),
        '计算口径': '从电表首条至指定温度截止；负功率取正，邻接采样间隔<=2秒梯形积分，不外推缺失尾段',
    }


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    configure_matplotlib()
    old_stages = pd.read_csv(OLD / 'charge_discharge_stages.csv', encoding='utf-8-sig')
    old_stages = old_stages.loc[old_stages['日期'].isin(('2026-11-25', '2026-11-26'))]
    old_cooling = pd.read_csv(OLD / 'cooling_endpoints.csv', encoding='utf-8-sig')
    old_cooling = old_cooling.loc[old_cooling['日期'].isin(('2026-11-25', '2026-11-26'))]

    stage_rows_new, cooling_rows, temp_rows, energy_rows, activity_rows = [], [], [], [], []
    configs: dict[int, DayConfig] = {}
    meters: dict[int, pd.DataFrame] = {}
    audit: dict[str, dict] = {}
    for day in DAY_LIST:
        config, current_path = source_config(day)
        configs[day] = config
        meter, meter_audit = load_meter(config)
        meters[day] = meter
        audit[str(day)] = {'meter': meter_audit, 'meter_path': str(config.meter_path)}
        if day not in (27, 30):
            continue
        stamp = pd.Timestamp(f'2026-11-{day:02d}')
        current = local_bms_current(current_path, stamp)
        bms, bms_audit = load_bms_single(config)
        liquid, liquid_audit = load_liquid(config)
        bms = bms.loc[bms.time.dt.date == config.day].reset_index(drop=True)
        liquid = liquid.loc[liquid.time.dt.date == config.day].reset_index(drop=True)
        if current.empty or bms.empty or liquid.empty:
            raise ValueError(f'{day}: required current, temperature or liquid data is empty')
        stages = stage_rows(meter, current, day)
        if not stages:
            raise ValueError(f'{day}: no meter/current-confirmed stage')
        stage_rows_new.extend(stages)
        cooling_rows.append(cooling_row(day, bms, stages, '电表、簇电流、单体温度及液冷机数据可用'))
        stage_frame = pd.DataFrame(stages)
        temp_rows.extend(stage_table(day, stage_frame, bms))
        rpm_count = rpm_plot(day, stage_frame, liquid, OUT)
        for source, frame, field, threshold in (
            ('meter', meter, 'storage_power_kw', 1.0),
            ('cluster_current', current, 'batteryCluCur', 2.0),
        ):
            for _, row in runs(frame, field, threshold).query('direction != 0').iterrows():
                activity_rows.append({
                    '日期': f'2026-11-{day:02d}', '来源': source,
                    '开始': row.start, '最后活动采样': row.last_active,
                    '方向': '充电' if row.direction > 0 else '放电',
                    '样本数': row.samples, '持续秒数': row.duration_s,
                    '中位值': row.median_value, '是否达到60秒': row.duration_s >= 60,
                })
        audit[str(day)].update({'current_path': str(current_path),
                                'single_path': str(config.bms_single_path),
                                'liquid_path': str(config.liquid_path),
                                'current_rows': len(current), 'bms': bms_audit,
                                'liquid': liquid_audit, 'rpm_seconds': rpm_count})

    all_stages = pd.concat([old_stages, pd.DataFrame(stage_rows_new)], ignore_index=True)
    all_cooling = pd.concat([old_cooling, pd.DataFrame(cooling_rows)], ignore_index=True)
    for day in DAY_LIST:
        endpoint = all_cooling.loc[all_cooling['日期'] == f'2026-11-{day:02d}'].iloc[0]
        if day == 27:
            cutoff = pd.Timestamp(endpoint['记录结束时间'])
            basis = '27日特例：单体温度最后记录'
        elif pd.notna(endpoint['可确认的日终点']):
            cutoff = pd.Timestamp(endpoint['可确认的日终点'])
            basis = '末次充放电后达到最高温<=28C且后续未超温'
        else:
            cutoff = None
            basis = '未发现末次充放电后达到最高温<=28C且后续未超温的时刻'
        energy_rows.append(energy_row(day, meters[day], cutoff, basis))
    write_csv(OUT / '25-26-27-30_充放电时段.csv', all_stages)
    write_csv(OUT / '25-26-27-30_冷却终点.csv', all_cooling)
    write_csv(OUT / '27-30_逐段温度.csv', pd.DataFrame(temp_rows))
    write_csv(OUT / '27-30_全部活动片段.csv', pd.DataFrame(activity_rows))
    write_csv(OUT / '25-26-27-30_液冷机总耗电.csv', pd.DataFrame(energy_rows))

    computed = {}
    for day in (27, 30):
        stages = all_stages.loc[all_stages['日期'] == f'2026-11-{day:02d}'].copy()
        endpoint = next(row for row in cooling_rows if row['日期'] == f'2026-11-{day:02d}')
        if day == 27:
            cutoff = pd.Timestamp(endpoint['记录结束时间'])
            basis = '末尾仍高于28℃，截到单体温度最后记录'
        else:
            if pd.isna(endpoint['可确认的日终点']):
                raise ValueError('30: no confirmed <=28C endpoint')
            cutoff = pd.Timestamp(endpoint['可确认的日终点'])
            basis = '末次放电后再次降至不高于28℃，后续记录未超温'
        computed[day] = aggregate_one(day, stages, all_cooling, configs[day], (cutoff, basis))
    combined = pd.concat([computed[day][0] for day in (27, 30)], ignore_index=True)
    shared = {
        'temp': bounds(combined['电芯最高温均值_C']),
        'inlet': bounds(combined['电池进水温均值_C']),
        'rpm': bounds(combined['压缩机平均转速_rpm'], True),
        'energy': bounds(combined['液冷耗电_kWh'], True),
    }
    write_csv(OUT / '27-30_三分钟热响应与液冷耗电_数据.csv', combined)
    for day in (27, 30):
        frame, cutoff, basis = computed[day]
        stem = f'2026-11-{day:02d}_三分钟热响应与液冷耗电'
        write_csv(OUT / f'{stem}.csv', frame)
        stages = all_stages.loc[all_stages['日期'] == f'2026-11-{day:02d}'].copy()
        fig = figure_for(day, frame, stages, cutoff, basis, shared)
        _save_figure_atomic(fig, OUT, stem)
        plt.close(fig)
        print(day, 'stages', len(stages), 'cutoff', cutoff, '3min windows', len(frame),
              'last window s', frame.iloc[-1]['窗口实际秒数'])
    (OUT / 'source_audit.json').write_text(
        json.dumps(audit, ensure_ascii=False, indent=2, default=str), encoding='utf-8')
    print(pd.DataFrame(energy_rows)[['日期', '指定截止_北京时间', '截止前已观测耗电_kWh',
                                     '液冷机总耗电_kWh', '指定范围覆盖率_pct', '计算状态']].to_string(index=False))
    print(pd.DataFrame(cooling_rows).to_string(index=False))


if __name__ == '__main__':
    main()
