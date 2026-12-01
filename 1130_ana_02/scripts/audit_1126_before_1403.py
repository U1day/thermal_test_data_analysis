"""Read-only audit of meter and cluster-current activity before 14:03:16."""
from __future__ import annotations

import pandas as pd

from analyze_1125_1127 import (
    THERMAL, METER, DayConfig, load_meter, local_bms_current, runs,
)


def main() -> None:
    folder = next((THERMAL / 'data').glob('26-11-26*'))
    day = pd.Timestamp('2026-11-26')
    cfg = DayConfig('26', day.date(), folder / 'missing-liquid.csv',
                    folder / 'missing-bmsSingle.csv', METER, ())
    meter, audit = load_meter(cfg)
    current = local_bms_current(next(folder.glob('*ems.bms_*.csv')), day)
    end = pd.Timestamp('2026-11-26 14:03:16')
    print('meter source:', METER)
    print('current source:', next(folder.glob('*ems.bms_*.csv')))
    print('meter audit:', audit)
    for label, frame, column, threshold in (
        ('meter kW', meter, 'storage_power_kw', 1.0),
        ('cluster current A', current, 'batteryCluCur', 2.0),
    ):
        frame = frame.loc[frame.time < end].reset_index(drop=True)
        segments = runs(frame, column, threshold)
        active = segments.loc[segments.direction != 0]
        print('\n', label, 'rows:', len(frame), 'range:', frame.time.min(), frame.time.max())
        print('missing:', frame[column].isna().sum(), 'max gap s:', frame.time.diff().dt.total_seconds().max())
        print('min/max:', frame[column].min(), frame[column].max())
        print('active samples negative/positive:', (frame[column] < -threshold).sum(), (frame[column] > threshold).sum())
        print('active segments:', len(active), 'qualifying >=60s:', (active.duration_s >= 60).sum())
        print(active.to_string(index=False))
        tail = frame.loc[frame.time >= pd.Timestamp('2026-11-26 10:15:57')]
        print('after 10:15:57:', len(tail), 'negative/positive active:',
              (tail[column] < -threshold).sum(), (tail[column] > threshold).sum(),
              'min/max:', tail[column].min(), tail[column].max())


if __name__ == '__main__':
    main()
