"""Validate the 27/30 supplement without rewriting analysis artifacts."""
from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pandas as pd
from PIL import Image

from analyze_1125_1127 import load_meter
from analyze_1127_1130_update import source_config

OUT = Path(__file__).resolve().parent.parent / 'outputs' / '11-30补充分析' / '温度截止修正'


def main() -> None:
    energy = pd.read_csv(OUT / '25-26-27-30_液冷机总耗电.csv')
    stages = pd.read_csv(OUT / '25-26-27-30_充放电时段.csv')
    cooling = pd.read_csv(OUT / '25-26-27-30_冷却终点.csv')
    assert set(energy['日期']) == {f'2026-11-{d:02d}' for d in (25, 26, 27, 30)}
    assert stages.groupby('日期').size().to_dict() == {
        '2026-11-25': 1, '2026-11-26': 3,
        '2026-11-27': 7, '2026-11-30': 2,
    }
    assert energy['电表全记录参考耗电_kWh'].gt(0).all()
    assert energy['电表全记录覆盖率_pct'].ge(99.9).all()
    indexed_energy = energy.set_index('日期')
    assert pd.isna(indexed_energy.loc['2026-11-25', '指定截止_北京时间'])
    assert pd.isna(indexed_energy.loc['2026-11-25', '液冷机总耗电_kWh'])
    assert pd.isna(indexed_energy.loc['2026-11-27', '液冷机总耗电_kWh'])
    assert indexed_energy.loc['2026-11-27', '截止前已观测耗电_kWh'] > 0
    assert indexed_energy.loc['2026-11-27', '指定范围覆盖率_pct'] < 100
    for date in ('2026-11-26', '2026-11-30'):
        endpoint = cooling.loc[cooling['日期'] == date].iloc[0]
        row = indexed_energy.loc[date]
        assert pd.Timestamp(row['指定截止_北京时间']) == pd.Timestamp(endpoint['可确认的日终点'])
        assert row['指定范围覆盖率_pct'] > 99.999
        assert row['液冷机总耗电_kWh'] > 0
        assert row['液冷机总耗电_kWh'] < row['电表全记录参考耗电_kWh']
        config, _ = source_config(int(date[-2:]))
        meter, _ = load_meter(config)
        before = meter.loc[meter.time <= pd.Timestamp(row['指定截止_北京时间'])]
        power = (-before.liquid_power_kw).clip(lower=0).to_numpy(dtype=float)
        seconds = before.time.diff().dt.total_seconds().to_numpy(dtype=float)[1:]
        left_rectangle_kwh = (float(np.sum(power[:-1] * seconds)) +
                              power[-1] * (pd.Timestamp(row['指定截止_北京时间']) - before.time.iloc[-1]).total_seconds()) / 3600
        assert abs(left_rectangle_kwh - row['液冷机总耗电_kWh']) < 0.01
    assert stages['双源核对'].eq('符号与时段吻合').all()
    assert stages['簇电流开始'].notna().all()
    assert stages['簇电流最后活动采样'].notna().all()
    result = {'status': 'passed', 'days': [25, 26, 27, 30], 'figures': {},
              'qualified_energy_kwh': {
                  row['日期']: (float(row['液冷机总耗电_kWh'])
                                if pd.notna(row['液冷机总耗电_kWh']) else None)
                  for _, row in energy.iterrows()
              }}
    for day, expected in ((27, '2026-11-27 15:27:22.138148062'),
                          (30, '2026-11-30 15:02:48.137938368')):
        date = f'2026-11-{day:02d}'
        row = cooling.loc[cooling['日期'] == date].iloc[0]
        cutoff = pd.Timestamp(row['记录结束时间'] if day == 27 else row['可确认的日终点'])
        assert cutoff == pd.Timestamp(expected)
        if day == 27:
            assert pd.isna(row['可确认的日终点']) and row['记录结束最高温_C'] > 28
        else:
            assert row['记录结束最高温_C'] <= 28 + 1e-6
        frame = pd.read_csv(OUT / f'{date}_三分钟热响应与液冷耗电.csv')
        assert pd.Timestamp(frame['窗口结束_北京时间'].iloc[-1]) == cutoff
        assert frame['窗口实际秒数'].between(0, 180, inclusive='right').all()
        assert frame['液冷耗电_kWh'].dropna().ge(0).all()
        assert frame['窗口开始_北京时间'].is_unique
        assert frame['窗口结束_北京时间'].is_monotonic_increasing
        for stem in (f'{date}_三分钟热响应与液冷耗电',
                     f'{date}_compressor_rpm_seconds'):
            png, svg, csv = (OUT / f'{stem}.{ext}' for ext in ('png', 'svg', 'csv'))
            assert all(p.exists() and p.stat().st_size > 0 for p in (png, svg, csv))
            with Image.open(png) as image:
                image.verify()
            ET.parse(svg)
        rpm = pd.read_csv(OUT / f'{date}_compressor_rpm_seconds.csv')
        assert len(rpm) > 0
        assert rpm['压缩机转速_rpm'].eq(0).any()
        result['figures'][date] = {'three_minute_windows': len(frame),
                                   'compressor_seconds': len(rpm),
                                   'cutoff': str(cutoff)}
    assert not list(OUT.glob('*.part*'))
    (OUT / 'validation.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=True, indent=2))


if __name__ == '__main__':
    main()
