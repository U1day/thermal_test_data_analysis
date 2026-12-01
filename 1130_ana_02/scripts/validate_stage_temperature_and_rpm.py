"""独立回读逐段温度表、三日秒级数据及 PNG/SVG。"""
from __future__ import annotations

import hashlib
import json
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / 'outputs' / '25-27查看'


def main() -> None:
    original = pd.read_csv(OUT / 'charge_discharge_stages.csv', encoding='utf-8-sig')
    table = pd.read_csv(OUT / 'stage_temperature_summary.csv', encoding='utf-8-sig')
    assert len(original) == len(table) == 11
    assert list(table['日期'].value_counts().sort_index()) == [1, 3, 7]
    assert (table['充放开始'] == original['电表开始']).all()
    assert (table['充放截止'] == original['电表截止']).all()
    assert (table['开始温度采样偏差_秒'].abs() <= .6).all()
    assert (table['结束温度采样偏差_秒'].abs() <= .6).all()
    for _, row in table.iterrows():
        if pd.notna(row['截止后首次不高于28C时间']):
            assert row['达标时最大电芯温度_C'] <= 28 + 1e-6
            assert row['充放截止'] <= row['截止后首次不高于28C时间']
            if pd.notna(row['下一段开始']):
                assert row['截止后首次不高于28C时间'] < row['下一段开始']
    final = table.groupby('日期')['当日温度记录末尾最大电芯温度_C'].first().round().astype(int).to_dict()
    assert final == {'2026-11-25': 29, '2026-11-26': 20, '2026-11-27': 31}

    day_report = {}
    for day in (25, 26, 27):
        base = f'2026-11-{day:02d}_compressor_rpm_seconds'
        data = pd.read_csv(OUT / f'{base}.csv', encoding='utf-8-sig', parse_dates=['秒'])
        assert data['秒'].is_monotonic_increasing and data['秒'].is_unique
        assert (data['原始采样数'] >= 1).all()
        valid = data['压缩机转速_rpm'].notna()
        assert (data.loc[valid, '秒内最小转速_rpm'] <= data.loc[valid, '压缩机转速_rpm']).all()
        assert (data.loc[valid, '压缩机转速_rpm'] <= data.loc[valid, '秒内最大转速_rpm']).all()
        png = (OUT / f'{base}.png').read_bytes()
        assert png[:8] == b'\x89PNG\r\n\x1a\n' and struct.unpack('>II', png[16:24]) == (2720, 800)
        svg_path = OUT / f'{base}.svg'
        ET.parse(svg_path)
        svg = svg_path.read_text(encoding='utf-8')
        if day == 25:
            assert '#82bacb' in svg
        elif day == 26:
            assert '#82bacb' in svg and '#f1a570' in svg
        else:
            assert '#82bacb' in svg and '#f1a570' in svg
        day_report[str(day)] = {'rpm_seconds': len(data),
                                'largest_sample_gap_s': int(data['秒'].diff().dt.total_seconds().max())}

    old = json.loads((OUT / 'validation.json').read_text(encoding='utf-8'))
    changed = []
    for name, expected in old['source_sha256'].items():
        digest = hashlib.sha256()
        with Path(name).open('rb') as handle:
            for block in iter(lambda: handle.read(1024 * 1024), b''):
                digest.update(block)
        if digest.hexdigest() != expected:
            changed.append(name)
    assert not changed, f'原始数据自上次验证后发生变化：{changed}'
    assert not list(OUT.glob('*.part*'))
    report = {'stage_rows': len(table), 'endpoint_counts': table['达标判定'].value_counts().to_dict(),
              'daily_final_max_c': final, 'plots': day_report,
              'all_source_sha256_unchanged': True,
              'png_svg_readback_ok': True, 'temperature_boundary_checks_ok': True}
    (OUT / '本次验证.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False))


if __name__ == '__main__':
    main()
