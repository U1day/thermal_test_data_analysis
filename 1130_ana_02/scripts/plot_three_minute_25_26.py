"""25、26 日从首段充放电开始至指定 28℃ 时刻的三分钟热响应和液冷耗电。"""
from __future__ import annotations

import sys
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
THERMAL = HERE.parents[1]
OUT = HERE.parent / 'outputs' / '25-27查看'
sys.path.insert(0, str(THERMAL / '1120_ana_01'))
from thermal_round1_data import DayConfig, load_meter, load_bms_single, load_liquid
from plot_analysis2_three_minute_timeseries import (
    WINDOW_SECONDS, MIN_COVERAGE_PCT, MAX_GAP_SECONDS,
    COLORS, STAGE_COLORS, configure_matplotlib, aggregate_series,
    _write_csv_atomic, _save_figure_atomic,
)

METER = THERMAL / 'data' / '26-11-25测试数据_raw' / '1125-72meter-power-record.csv'


def config_for(day: int) -> DayConfig:
    folder = THERMAL / 'data' / f'26-11-{day:02d}测试数据_raw'
    liquid = next(p for p in folder.glob('*.csv') if 'ems.bms' not in p.name and 'meter' not in p.name)
    single = next(folder.glob('*ems.bmsSingle_*.csv'))
    return DayConfig(str(day), pd.Timestamp(f'2026-11-{day:02d}').date(), liquid, single, METER, ())


def cutoff_for(day: int, endpoints: pd.DataFrame) -> tuple[pd.Timestamp, str]:
    row = endpoints.loc[endpoints['日期'] == f'2026-11-{day:02d}'].iloc[0]
    if day == 25:
        value, basis = row['最后一次28C及以下采样'], '末次≤28℃采样；之后曾回升'
    else:
        value, basis = row['可确认的日终点'], '末次降至≤28℃且后续记录未超标'
    if pd.isna(value) or value == '':
        raise ValueError(f'{day} 日缺少指定的 28℃ 截止时刻')
    return pd.Timestamp(value), basis


def clip_to_cutoff(frame: pd.DataFrame, column: str, cutoff: pd.Timestamp) -> pd.DataFrame:
    """保留截止前原始采样；仅在两侧有效采样间隔≤2秒时插值到精确截止。"""
    source = frame[['time', column]].sort_values('time').reset_index(drop=True)
    before = source.loc[source.time <= cutoff].copy()
    if before.empty or before.time.iloc[-1] == cutoff:
        return before
    pos = source.time.searchsorted(cutoff)
    if pos == 0 or pos >= len(source):
        return before
    left, right = source.iloc[pos - 1], source.iloc[pos]
    dt = (right.time - left.time).total_seconds()
    if 0 < dt <= MAX_GAP_SECONDS and pd.notna(left[column]) and pd.notna(right[column]):
        fraction = (cutoff - left.time).total_seconds() / dt
        value = float(left[column]) + (float(right[column]) - float(left[column])) * fraction
        before = pd.concat([before, pd.DataFrame({'time': [cutoff], column: [value]})], ignore_index=True)
    return before


def aggregate_one(day: int, stages: pd.DataFrame, endpoints: pd.DataFrame,
                  config: DayConfig | None = None,
                  cutoff_override: tuple[pd.Timestamp, str] | None = None) -> tuple[pd.DataFrame, pd.Timestamp, str]:
    config = config if config is not None else config_for(day)
    start = pd.Timestamp(stages['电表开始'].min())
    cutoff, basis = cutoff_override if cutoff_override is not None else cutoff_for(day, endpoints)
    if cutoff <= start:
        raise ValueError('截止时间必须晚于首段开始')
    meter, _ = load_meter(config)
    bms, _ = load_bms_single(config)
    liquid, _ = load_liquid(config)
    bms = bms.loc[bms.time.dt.date == config.day].reset_index(drop=True)
    liquid = liquid.loc[liquid.time.dt.date == config.day].reset_index(drop=True)
    meter['liquid_consume_kw'] = (-meter['liquid_power_kw']).clip(lower=0.0)

    width = (cutoff - start).total_seconds()
    n_bins = int(np.ceil(width / WINDOW_SECONDS))
    offsets = np.arange(n_bins) * WINDOW_SECONDS
    window_start = start + pd.to_timedelta(offsets, unit='s')
    window_end = pd.DatetimeIndex([min(t + pd.Timedelta(seconds=WINDOW_SECONDS), cutoff) for t in window_start])
    window_seconds = np.asarray((window_end - window_start).total_seconds(), dtype=float)
    result = pd.DataFrame({
        '日期': f'2026-11-{day:02d}', '窗口开始_北京时间': window_start,
        '窗口结束_北京时间': window_end, '窗口实际秒数': window_seconds,
        '窗口中点_北京时间': window_start + pd.to_timedelta(window_seconds / 2, unit='s'),
        '距首段开始_小时': (offsets + window_seconds / 2) / 3600.0,
        '绘图截止_北京时间': cutoff, '截止口径': basis,
    })
    series = [
        ('电芯最高温均值_C', '电芯温度覆盖率_pct', bms, 'temp_max_c', 'mean'),
        ('电池进水温均值_C', '进水温覆盖率_pct', liquid, 'water_in_c', 'mean'),
        ('压缩机平均转速_rpm', '转速覆盖率_pct', liquid, 'compressor_rpm', 'mean'),
        ('液冷耗电_kWh', '液冷功率覆盖率_pct', meter, 'liquid_consume_kw', 'energy'),
    ]
    for value_name, coverage_name, source, field, kind in series:
        clipped = clip_to_cutoff(source, field, cutoff)
        integral, covered_seconds = aggregate_series(clipped, field, start, n_bins)
        coverage_pct = covered_seconds / window_seconds * 100.0
        value = integral / 3600.0 if kind == 'energy' else np.divide(
            integral, covered_seconds, out=np.full(n_bins, np.nan), where=covered_seconds > 0)
        value[coverage_pct < MIN_COVERAGE_PCT] = np.nan
        result[value_name] = value
        result[coverage_name] = coverage_pct
    return result, cutoff, basis


def figure_for(day: int, frame: pd.DataFrame, stages: pd.DataFrame, cutoff: pd.Timestamp, basis: str,
               shared: dict[str, tuple[float, float]]) -> plt.Figure:
    start = pd.Timestamp(stages['电表开始'].min())
    xmax = (cutoff - start).total_seconds() / 3600.0
    x = frame['距首段开始_小时']
    fig, axes = plt.subplots(2, 1, figsize=(18, 11), sharex=True, constrained_layout=True)
    fig.suptitle(f'2026-11-{day:02d} 三分钟热响应与液冷耗电（截至 {cutoff:%H:%M:%S}）', fontsize=17, fontweight='bold')
    for ax in axes:
        for _, stage in stages.iterrows():
            left = (pd.Timestamp(stage['电表开始']) - start).total_seconds() / 3600.0
            right = (pd.Timestamp(stage['电表截止']) - start).total_seconds() / 3600.0
            color = STAGE_COLORS['charge' if stage['方向'] == '充电' else 'discharge']
            ax.axvspan(left, min(right, xmax), facecolor=color, alpha=.5, linewidth=0, zorder=0)
        ax.axvline(xmax, color='#444444', linestyle='--', linewidth=1.0)
        ax.grid(alpha=.2)
    upper = axes[0]
    inlet_axis = upper.twinx()
    line_temp, = upper.plot(x, frame['电芯最高温均值_C'], color=COLORS['temp'], marker='o', ms=2.8,
                            lw=1.35, label='电芯最高温三分钟均值')
    line_inlet, = inlet_axis.plot(x, frame['电池进水温均值_C'], color=COLORS['inlet'], marker='s', ms=2.5,
                                  lw=1.3, label='电池进水温三分钟均值')
    upper.set_ylabel('电芯最高温均值（℃）', color=COLORS['temp'])
    inlet_axis.set_ylabel('电池进水温均值（℃）', color=COLORS['inlet'])
    upper.set_ylim(*shared['temp'])
    inlet_axis.set_ylim(*shared['inlet'])
    upper.legend(handles=[line_temp, line_inlet], loc='upper right', ncol=2)
    upper.set_title('a. 热响应', loc='left')
    lower = axes[1]
    energy_axis = lower.twinx()
    line_rpm, = lower.plot(x, frame['压缩机平均转速_rpm'], color=COLORS['rpm'], marker='o', ms=2.8,
                           lw=1.35, label='压缩机三分钟平均转速（实测0计入）')
    line_energy, = energy_axis.plot(x, frame['液冷耗电_kWh'], color=COLORS['energy'], marker='s', ms=2.5,
                                    lw=1.3, label='液冷三分钟耗电')
    lower.set_ylabel('压缩机平均转速（rpm）', color=COLORS['rpm'])
    energy_axis.set_ylabel('液冷耗电（kWh/窗口）', color=COLORS['energy'])
    lower.set_ylim(*shared['rpm'])
    energy_axis.set_ylim(*shared['energy'])
    lower.legend(handles=[line_rpm, line_energy], loc='upper right', ncol=2)
    lower.set_title('b. 压缩机转速与液冷耗电', loc='left')
    lower.set_xlim(0, xmax)
    lower.set_xlabel('距当日首段充放电开始（小时）')
    lower.text(.5, -.17, f'橙色=充电，蓝色=放电；窗口覆盖不足80%留空；末窗按实际秒数计算。{basis}。',
               transform=lower.transAxes, ha='center', fontsize=10, color='#555555')
    return fig


def bounds(values: pd.Series, zero_floor: bool = False) -> tuple[float, float]:
    numbers = pd.to_numeric(values, errors='coerce').dropna().to_numpy(dtype=float)
    if not len(numbers):
        raise ValueError('图中没有可用数据')
    low, high = float(numbers.min()), float(numbers.max())
    span = max(high - low, max(abs(high), 1.0) * .05)
    return (0.0 if zero_floor else low - span * .06, high + span * .06)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    configure_matplotlib()
    stages = pd.read_csv(OUT / 'charge_discharge_stages.csv', encoding='utf-8-sig')
    endpoints = pd.read_csv(OUT / 'cooling_endpoints.csv', encoding='utf-8-sig')
    computed = {}
    for day in (25, 26):
        day_stages = stages.loc[stages['日期'] == f'2026-11-{day:02d}'].copy()
        computed[day] = aggregate_one(day, day_stages, endpoints)
    combined = pd.concat([computed[day][0] for day in (25, 26)], ignore_index=True)
    shared = {
        'temp': bounds(combined['电芯最高温均值_C']),
        'inlet': bounds(combined['电池进水温均值_C']),
        'rpm': bounds(combined['压缩机平均转速_rpm'], True),
        'energy': bounds(combined['液冷耗电_kWh'], True),
    }
    _write_csv_atomic(OUT / '25-26_三分钟热响应与液冷耗电_数据.csv', combined)
    for day in (25, 26):
        frame, cutoff, basis = computed[day]
        stem = f'2026-11-{day:02d}_三分钟热响应与液冷耗电'
        _write_csv_atomic(OUT / f'{stem}.csv', frame)
        day_stages = stages.loc[stages['日期'] == f'2026-11-{day:02d}'].copy()
        fig = figure_for(day, frame, day_stages, cutoff, basis, shared)
        _save_figure_atomic(fig, OUT, stem)
        plt.close(fig)
        print(f'{day}: {len(frame)} windows; cutoff={cutoff}; last_window_s={frame.iloc[-1]["窗口实际秒数"]:.3f}')


if __name__ == '__main__':
    main()
