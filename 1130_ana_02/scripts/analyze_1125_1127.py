"""审计 11 月 25–27 日充放电、冷却终点与压缩机秒级转速。原始 CSV 只读。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
THERMAL = HERE.parent.parent
sys.path.insert(0, str(THERMAL / '1120_ana_01'))
from thermal_round1_data import DayConfig, load_meter, load_bms_single, load_liquid

METER = THERMAL / 'data' / '26-11-25测试数据_raw' / '1125-72meter-power-record.csv'
OUT = HERE.parent / 'outputs' / '25-27查看'
POWER_THRESHOLD_KW = 1.0
CURRENT_THRESHOLD_A = 2.0
MIN_ACTIVE_SECONDS = 60
MIN_IDLE_SECONDS = 10


def write_csv(path: Path, frame: pd.DataFrame) -> None:
    temp = path.with_name(path.name + '.part')
    frame.to_csv(temp, index=False, encoding='utf-8-sig')
    temp.replace(path)


def local_bms_current(path: Path, day: pd.Timestamp) -> pd.DataFrame:
    frame = pd.read_csv(path, usecols=['time', 'batteryCluCur'], encoding='utf-8-sig')
    frame['time'] = pd.to_datetime(frame['time'], utc=True).dt.tz_convert('Asia/Shanghai').dt.tz_localize(None).astype('datetime64[ns]')
    frame['batteryCluCur'] = pd.to_numeric(frame['batteryCluCur'], errors='coerce')
    return frame.loc[frame['time'].dt.date == day.date()].sort_values('time').reset_index(drop=True)


def runs(frame: pd.DataFrame, value: str, threshold: float) -> pd.DataFrame:
    state = np.select([frame[value] > threshold, frame[value] < -threshold], [1, -1], default=0)
    groups = (pd.Series(state).ne(pd.Series(state).shift()) | frame['time'].diff().gt(pd.Timedelta(seconds=5))).cumsum()
    result = frame.assign(state=state).groupby(groups, sort=True).agg(
        start=('time', 'first'), last_active=('time', 'last'), samples=('time', 'size'),
        direction=('state', 'first'), median_value=(value, 'median'))
    result['duration_s'] = (result.last_active - result.start).dt.total_seconds()
    return result.reset_index(drop=True)


def stage_rows(meter: pd.DataFrame, current: pd.DataFrame | None, day: int) -> list[dict]:
    meter_runs = runs(meter, 'storage_power_kw', POWER_THRESHOLD_KW)
    current_runs = runs(current, 'batteryCluCur', CURRENT_THRESHOLD_A) if current is not None and not current.empty else pd.DataFrame()
    rows = []
    for i, segment in meter_runs.iterrows():
        if segment.direction == 0 or segment.duration_s < MIN_ACTIVE_SECONDS:
            continue
        after = meter_runs.iloc[i + 1] if i + 1 < len(meter_runs) else None
        if after is not None and after.direction == 0 and after.duration_s < MIN_IDLE_SECONDS:
            stop = after.start
            status = '短暂空闲后切换，按首个零功率采样记截止'
        else:
            stop = after.start if after is not None else pd.NaT
            status = '已确认' if after is not None else '到数据末尾仍活动'
        matched = current_runs.loc[
            (current_runs.direction == segment.direction)
            & (current_runs.duration_s >= MIN_ACTIVE_SECONDS)
            & (current_runs.start <= segment.last_active + pd.Timedelta(seconds=5))
            & (current_runs.last_active >= segment.start - pd.Timedelta(seconds=5))
        ] if not current_runs.empty else pd.DataFrame()
        c = matched.iloc[0] if not matched.empty else None
        if c is not None:
            current_values = current.loc[
                current.time.between(segment.start - pd.Timedelta(seconds=5),
                                     segment.last_active + pd.Timedelta(seconds=5))
                & (current.batteryCluCur * segment.direction > CURRENT_THRESHOLD_A),
                'batteryCluCur',
            ]
        rows.append({
            '日期': f'2026-11-{day:02d}', '方向': '充电' if segment.direction > 0 else '放电',
            '电表开始': segment.start, '电表最后活动采样': segment.last_active,
            '电表截止': stop, '截止状态': status, '电表活动秒数': segment.duration_s,
            '电表中位功率_kW': segment.median_value,
            '簇电流开始': matched.start.min() if c is not None else pd.NaT,
            '簇电流最后活动采样': matched.last_active.max() if c is not None else pd.NaT,
            '簇电流中位值_A': current_values.median() if c is not None else np.nan,
            '簇电流匹配片段数': len(matched),
            '双源核对': '符号与时段吻合' if c is not None else '无同向簇电流证据',
        })
    return rows


def cooling_row(day: int, bms: pd.DataFrame | None, stages: list[dict], source_status: str) -> dict:
    row = {'日期': f'2026-11-{day:02d}', '来源状态': source_status,
           '末次充放电截止': pd.NaT, '首次降至28C时间': pd.NaT,
           '该时刻最高温_C': np.nan, '最后一次28C及以下采样': pd.NaT,
           '首次达标后再超28次数': 0,
           '可确认的日终点': pd.NaT, '记录结束时间': pd.NaT,
           '记录结束最高温_C': np.nan, '记录结束平均温_C': np.nan,
           '日终点判定': '无法判定'}
    if stages:
        confirmed = [r['电表截止'] for r in stages if pd.notna(r['电表截止'])]
        if confirmed:
            row['末次充放电截止'] = max(confirmed)
    if bms is None or bms.empty:
        return row
    final = bms.iloc[-1]
    row.update({'记录结束时间': final.time, '记录结束最高温_C': final.temp_max_c,
                '记录结束平均温_C': final.temp_mean_c})
    cutoff = row['末次充放电截止']
    if pd.isna(cutoff):
        row['日终点判定'] = '末次充放电截止不明'
        return row
    tail = bms.loc[bms.time >= cutoff]
    cooled = tail.loc[tail.temp_max_c <= 28.0 + 1e-6]
    if not cooled.empty:
        first = cooled.iloc[0]
        exceed = tail.loc[(tail.time > first.time) & (tail.temp_max_c > 28.0 + 1e-6)]
        row.update({'首次降至28C时间': first.time, '该时刻最高温_C': first.temp_max_c,
                    '最后一次28C及以下采样': cooled.iloc[-1].time,
                    '首次达标后再超28次数': len(exceed)})
        if exceed.empty:
            row.update({'可确认的日终点': first.time, '日终点判定': '达到28C且后续观测未再超标'})
        elif final.temp_max_c <= 28.0 + 1e-6:
            later = tail.loc[(tail.time > exceed.time.max()) & (tail.temp_max_c <= 28.0 + 1e-6)]
            row.update({'可确认的日终点': later.iloc[0].time, '日终点判定': '再次降至28C且后续观测未再超标'})
        else:
            row['日终点判定'] = '曾达标但记录末尾再次高于28C'
    else:
        row['日终点判定'] = '观测期内未达28C及以下'
    return row


def plot_rpm(day: int, liquid: pd.DataFrame, stages: list[dict]) -> None:
    rpm = liquid[['time', 'compressor_rpm']].copy()
    rpm['秒'] = rpm.time.dt.floor('s')
    seconds = rpm.groupby('秒', as_index=False).agg(
        压缩机转速_rpm=('compressor_rpm', 'median'),
        原始采样数=('compressor_rpm', 'size'),
        秒内最小转速_rpm=('compressor_rpm', 'min'),
        秒内最大转速_rpm=('compressor_rpm', 'max'))
    write_csv(OUT / f'2026-11-{day:02d}_compressor_rpm_seconds.csv', seconds)
    fig, ax = plt.subplots(figsize=(17, 5), constrained_layout=True)
    ax.plot(seconds['秒'], seconds['压缩机转速_rpm'], color='#166088', linewidth=.65)
    for stage in stages:
        if pd.notna(stage['电表截止']):
            ax.axvline(stage['电表截止'], color='#d57a23', alpha=.65, linewidth=.8)
    ax.set(title=f'2026-11-{day:02d} compressor RPM (1-second median; orange: charge/discharge stop)',
           ylabel='Compressor RPM', xlabel='Beijing time')
    ax.grid(alpha=.2)
    ax.xaxis.set_major_formatter(mdates.DateFormatter('%H:%M'))
    fig.savefig(OUT / f'2026-11-{day:02d}_compressor_rpm_seconds.png', dpi=160)
    plt.close(fig)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    all_stages, all_cooling, audits = [], [], {}
    for day in [25, 26, 27]:
        stamp = pd.Timestamp(f'2026-11-{day:02d}')
        folder = THERMAL / 'data' / f'26-11-{day:02d}测试数据_raw'
        current_path = next(folder.glob('*ems.bms_*.csv'), None) if folder.exists() else None
        temp_path = next(folder.glob('*ems.bmsSingle_*.csv'), None) if folder.exists() else None
        liquid_path = next(folder.glob('*.csv'), None) if folder.exists() else None
        if liquid_path is not None:
            liquid_path = next((p for p in folder.glob('*.csv') if 'ems.bms' not in p.name and 'meter' not in p.name), None)
        config = DayConfig(str(day), stamp.date(), liquid_path or folder/'missing-liquid.csv',
                           temp_path or folder/'missing-bmsSingle.csv', METER, ())
        meter, meter_audit = load_meter(config)
        current = local_bms_current(current_path, stamp) if current_path else None
        if current is not None and current.empty:
            current = None
        stages = stage_rows(meter, current, day)
        all_stages.extend(stages)
        bms = None
        if temp_path and current is not None:
            bms, bms_audit = load_bms_single(config)
            bms = bms.loc[bms.time.dt.date == stamp.date()].reset_index(drop=True)
        else:
            bms_audit = None
        liquid = None
        if liquid_path and current is not None:
            liquid, liquid_audit = load_liquid(config)
            liquid = liquid.loc[liquid.time.dt.date == stamp.date()].reset_index(drop=True)
            if not liquid.empty and day in (26, 27):
                plot_rpm(day, liquid, stages)
        else:
            liquid_audit = None
        source_status = '三源可用，覆盖范围不同' if current is not None and bms is not None and not bms.empty and liquid is not None and not liquid.empty else '部分源缺失或日期不符'
        all_cooling.append(cooling_row(day, bms, stages, source_status))
        audits[str(day)] = {'meter': meter_audit, 'current_rows': len(current) if current is not None else 0,
                            'bms_single': bms_audit, 'liquid': liquid_audit,
                            'meter_stages': len(stages), 'source_status': source_status}
    write_csv(OUT / 'charge_discharge_stages.csv', pd.DataFrame(all_stages))
    write_csv(OUT / 'cooling_endpoints.csv', pd.DataFrame(all_cooling))
    (OUT / 'source_audit.json').write_text(json.dumps(audits, ensure_ascii=False, indent=2, default=str), encoding='utf-8')
    print(pd.DataFrame(all_stages).to_string(index=False))
    print(pd.DataFrame(all_cooling).to_string(index=False))


if __name__ == '__main__':
    main()

