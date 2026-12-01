"""生成逐段温度表与 25–27 日压缩机转速背景色图。仅读取原始 CSV。"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
THERMAL = HERE.parents[1]
OUT = HERE.parent / 'outputs' / '25-27查看'
sys.path.insert(0, str(THERMAL / '1120_ana_01'))
from thermal_round1_data import DayConfig, load_bms_single, load_liquid

MAX_MATCH_OFFSET = pd.Timedelta(milliseconds=600)
CHARGE_COLOR = '#f1a570'
DISCHARGE_COLOR = '#82bacb'
MISSING_COLOR = '#d9d9d9'


def atomic_csv(path: Path, frame: pd.DataFrame) -> None:
    temp = path.with_name(path.name + '.part')
    frame.to_csv(temp, index=False, encoding='utf-8-sig')
    temp.replace(path)


def read_stages() -> pd.DataFrame:
    frame = pd.read_csv(OUT / 'charge_discharge_stages.csv', encoding='utf-8-sig')
    for column in ('电表开始', '电表截止'):
        frame[column] = pd.to_datetime(frame[column], errors='raise').astype('datetime64[ns]')
    return frame.sort_values(['日期', '电表开始']).reset_index(drop=True)


def source_config(day: int) -> DayConfig:
    folder = THERMAL / 'data' / f'26-11-{day:02d}测试数据_raw'
    single = next(folder.glob('*ems.bmsSingle_*.csv'))
    liquid = next(p for p in folder.glob('*.csv') if 'ems.bms' not in p.name and 'meter' not in p.name)
    return DayConfig(str(day), pd.Timestamp(f'2026-11-{day:02d}').date(), liquid, single,
                     THERMAL / 'data' / '26-11-25测试数据_raw' / '1125-72meter-power-record.csv', ())


def matched_temperature(bms: pd.DataFrame, when: pd.Timestamp) -> tuple[object, float, object]:
    position = bms['time'].searchsorted(when)
    candidates = [i for i in (position - 1, position) if 0 <= i < len(bms)]
    if not candidates:
        return pd.NaT, np.nan, '无温度采样'
    index = min(candidates, key=lambda i: abs(bms.iloc[i].time - when))
    sample = bms.iloc[index]
    offset = sample.time - when
    if abs(offset) > MAX_MATCH_OFFSET:
        return pd.NaT, np.nan, f'最近采样偏差 {offset.total_seconds():.3f} 秒，超过 0.6 秒'
    return sample.time, float(sample.temp_max_c), offset.total_seconds()


def stage_table(day: int, stages: pd.DataFrame, bms: pd.DataFrame) -> list[dict]:
    last = bms.iloc[-1]
    rows: list[dict] = []
    for i, stage in stages.iterrows():
        start_sample, start_temp, start_offset = matched_temperature(bms, stage['电表开始'])
        stop_sample, stop_temp, stop_offset = matched_temperature(bms, stage['电表截止'])
        next_start = stages.iloc[i + 1]['电表开始'] if i + 1 < len(stages) else pd.NaT
        tail = bms.loc[bms.time >= stage['电表截止']]
        if pd.notna(next_start):
            tail = tail.loc[tail.time < next_start]
        reached = tail.loc[tail.temp_max_c <= 28.0 + 1e-6]
        reached_time = reached.iloc[0].time if not reached.empty else pd.NaT
        reached_temp = float(reached.iloc[0].temp_max_c) if not reached.empty else np.nan
        if not reached.empty:
            reach_status = '区间内达到'
        elif tail.empty:
            reach_status = '截止后区间无温度样本'
        elif pd.notna(next_start):
            reach_status = '下次充放电前未达到'
        else:
            reach_status = '温度记录结束前未达到'
        rows.append({
            '日期': stage['日期'], '序号': i + 1, '方向': stage['方向'],
            '充放开始': stage['电表开始'], '充放截止': stage['电表截止'],
            '持续时间_秒': (stage['电表截止'] - stage['电表开始']).total_seconds(),
            '开始温度采样时刻': start_sample, '开始最大电芯温度_C': start_temp,
            '开始温度采样偏差_秒': start_offset,
            '结束温度采样时刻': stop_sample, '结束最大电芯温度_C': stop_temp,
            '结束温度采样偏差_秒': stop_offset,
            '下一段开始': next_start, '截止后首次不高于28C时间': reached_time,
            '达标时最大电芯温度_C': reached_temp, '达标判定': reach_status,
            '当日温度记录末尾时刻': last.time, '当日温度记录末尾最大电芯温度_C': float(last.temp_max_c),
        })
    return rows


def rpm_plot(day: int, stages: pd.DataFrame, liquid: pd.DataFrame,
             output_dir: Path = OUT) -> int:
    rpm = liquid[['time', 'compressor_rpm']].copy()
    rpm['秒'] = rpm.time.dt.floor('s')
    seconds = rpm.groupby('秒', as_index=False).agg(
        压缩机转速_rpm=('compressor_rpm', 'median'), 原始采样数=('compressor_rpm', 'size'),
        秒内最小转速_rpm=('compressor_rpm', 'min'), 秒内最大转速_rpm=('compressor_rpm', 'max'))
    base = f'2026-11-{day:02d}_compressor_rpm_seconds'
    atomic_csv(output_dir / (base + '.csv'), seconds)
    fig, ax = plt.subplots(figsize=(17, 5), constrained_layout=True)
    for _, stage in stages.iterrows():
        color = CHARGE_COLOR if stage['方向'] == '充电' else DISCHARGE_COLOR
        ax.axvspan(stage['电表开始'], stage['电表截止'], facecolor=color, alpha=.36, linewidth=0, zorder=0)
    gaps = seconds['秒'].diff().dt.total_seconds()
    for i in np.flatnonzero(gaps.to_numpy() >= 30):
        ax.axvspan(seconds.iloc[i - 1]['秒'] + pd.Timedelta(seconds=1), seconds.iloc[i]['秒'],
                   facecolor=MISSING_COLOR, alpha=.55, linewidth=0, zorder=1)
    # 0 rpm 是有效观测；完整秒网格只让源文件没有记录的秒保持 NaN。
    plot_seconds = seconds.set_index('秒').reindex(pd.date_range(seconds['秒'].min(), seconds['秒'].max(), freq='s'))
    ax.plot(plot_seconds.index, plot_seconds['压缩机转速_rpm'], color='#173b56', linewidth=.7, zorder=2)
    next_gap = seconds['秒'].shift(-1).sub(seconds['秒']).dt.total_seconds()
    isolated_zero = seconds['压缩机转速_rpm'].eq(0) & (gaps.ge(30) | next_gap.ge(30))
    ax.scatter(seconds.loc[isolated_zero, '秒'], seconds.loc[isolated_zero, '压缩机转速_rpm'],
               color='#b82424', s=16, marker='o', zorder=3)
    ax.set_xlim(seconds['秒'].min(), seconds['秒'].max())
    ax.set_ylim(bottom=-80)
    ax.set(title=f'2026-11-{day:02d} compressor speed and charge/discharge periods',
           ylabel='Compressor RPM', xlabel='Beijing time')
    ax.grid(alpha=.2)
    ax.xaxis.set_major_formatter(mdates.DateFormatter('%H:%M'))
    ax.legend(handles=[mpatches.Patch(color=CHARGE_COLOR, alpha=.55, label='Charging (+)'),
                       mpatches.Patch(color=DISCHARGE_COLOR, alpha=.55, label='Discharging (-)'),
                       mpatches.Patch(color=MISSING_COLOR, alpha=.55, label='No source rows >=30 s'),
                       plt.Line2D([], [], color='#b82424', marker='o', linestyle='None', markersize=5,
                                  label='Recorded 0 RPM at gap edge')],
              loc='upper left', ncol=4)
    for extension in ('png', 'svg'):
        dest = output_dir / f'{base}.{extension}'
        part = output_dir / f'{base}.part.{extension}'
        fig.savefig(part, dpi=160, format=extension)
        part.replace(dest)
    plt.close(fig)
    return len(seconds)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    all_stages = read_stages()
    all_rows = []
    for day in (25, 26, 27):
        config = source_config(day)
        bms, _ = load_bms_single(config)
        bms = bms.loc[bms.time.dt.date == config.day].reset_index(drop=True)
        liquid, _ = load_liquid(config)
        liquid = liquid.loc[liquid.time.dt.date == config.day].reset_index(drop=True)
        stages = all_stages.loc[all_stages['日期'] == f'2026-11-{day:02d}'].reset_index(drop=True)
        if bms.empty or liquid.empty or stages.empty:
            raise ValueError(f'{day} 日缺少有效温度、压缩机或时段数据')
        all_rows.extend(stage_table(day, stages, bms))
        count = rpm_plot(day, stages, liquid)
        print(f'{day}: stages={len(stages)}, rpm_seconds={count}')
    atomic_csv(OUT / 'stage_temperature_summary.csv', pd.DataFrame(all_rows))


if __name__ == '__main__':
    main()
