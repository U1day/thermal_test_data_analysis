"""独立回读结果文件与原始文件的指纹，不修改原始数据。"""
from __future__ import annotations

import csv
import hashlib
import json
import struct
from pathlib import Path

BASE = Path(__file__).resolve().parent
OUT = BASE.parent / 'outputs' / '25-27查看'


def rows(name: str) -> list[dict[str, str]]:
    with (OUT / name).open(encoding='utf-8-sig', newline='') as handle:
        return list(csv.DictReader(handle))


def main() -> None:
    stages = rows('charge_discharge_stages.csv')
    cooling = rows('cooling_endpoints.csv')
    assert len(stages) == 11 and len(cooling) == 3
    assert all(r['双源核对'] == '符号与时段吻合' for r in stages)
    assert all(r['电表开始'] < r['电表截止'] for r in stages)
    assert [r['可确认的日终点'] != '' for r in cooling] == [False, True, False]
    assert [int(r['记录结束最高温_C'].split('.')[0]) for r in cooling] == [29, 20, 31]
    rpm_counts = {}
    for day in (26, 27):
        name = f'2026-11-{day}_compressor_rpm_seconds'
        data = rows(name + '.csv')
        seconds = [r['秒'] for r in data]
        assert seconds == sorted(set(seconds))
        png = (OUT / (name + '.png')).read_bytes()
        assert png[:8] == b'\x89PNG\r\n\x1a\n'
        assert struct.unpack('>II', png[16:24]) == (2720, 800)
        rpm_counts[str(day)] = len(data)
    assert not list(OUT.glob('*.part'))
    audit = json.loads((OUT / 'source_audit.json').read_text(encoding='utf-8'))
    paths = {Path(audit[str(day)][key]['path']) for day in (25, 26, 27)
             for key in ('meter', 'bms_single', 'liquid')}
    paths.update(Path(audit[str(day)]['bms_single']['path']).parent /
                 next(p.name for p in Path(audit[str(day)]['bms_single']['path']).parent.glob('*ems.bms_*.csv'))
                 for day in (25, 26, 27))
    fingerprints = {}
    for path in sorted(paths):
        digest = hashlib.sha256()
        with path.open('rb') as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b''):
                digest.update(chunk)
        fingerprints[str(path)] = digest.hexdigest()
    report = {'stages': len(stages), 'cooling_days': len(cooling),
              'rpm_second_rows': rpm_counts, 'source_sha256': fingerprints,
              'png_signature_and_dimensions_ok': True, 'csv_readback_ok': True}
    (OUT / 'validation.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({k: v for k, v in report.items() if k != 'source_sha256'}, ensure_ascii=False))


if __name__ == '__main__':
    main()
