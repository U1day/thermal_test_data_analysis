"""回读25、26日三分钟图和数据。"""
import hashlib
import json
import struct
import xml.etree.ElementTree as ET
from pathlib import Path
import numpy as np
import pandas as pd

OUT = Path(__file__).resolve().parent.parent / 'outputs' / '25-27查看'
PAIRS = [('电芯最高温均值_C','电芯温度覆盖率_pct'),
         ('电池进水温均值_C','进水温覆盖率_pct'),
         ('压缩机平均转速_rpm','转速覆盖率_pct'),
         ('液冷耗电_kWh','液冷功率覆盖率_pct')]

def main():
    both = pd.read_csv(OUT/'25-26_三分钟热响应与液冷耗电_数据.csv',encoding='utf-8-sig')
    endpoints = pd.read_csv(OUT/'cooling_endpoints.csv',encoding='utf-8-sig')
    stages = pd.read_csv(OUT/'charge_discharge_stages.csv',encoding='utf-8-sig')
    assert set(both['日期']) == {'2026-11-25','2026-11-26'}
    report = {'status':'passed','days':{}}
    for day in (25,26):
        date=f'2026-11-{day:02d}'
        stem=f'{date}_三分钟热响应与液冷耗电'
        data=pd.read_csv(OUT/f'{stem}.csv',encoding='utf-8-sig')
        assert data.equals(both.loc[both['日期']==date].reset_index(drop=True))
        start=pd.to_datetime(data['窗口开始_北京时间'])
        end=pd.to_datetime(data['窗口结束_北京时间'])
        width=(end-start).dt.total_seconds()
        expected_start=pd.Timestamp(stages.loc[stages['日期']==date,'电表开始'].min())
        endpoint=endpoints.loc[endpoints['日期']==date].iloc[0]
        expected_end=pd.Timestamp(endpoint['最后一次28C及以下采样'] if day==25 else endpoint['可确认的日终点'])
        assert start.iloc[0]==expected_start
        assert abs((end.iloc[-1]-expected_end).total_seconds())<2e-6
        assert (start.iloc[1:].to_numpy()==end.iloc[:-1].to_numpy()).all()
        assert (width.iloc[:-1]==180).all() and 0<width.iloc[-1]<=180
        assert np.allclose(width,data['窗口实际秒数'],atol=2e-6)
        valid={}
        for metric,coverage in PAIRS:
            assert data[coverage].between(0,100.00001).all()
            assert data.loc[data[coverage]<80,metric].isna().all()
            assert data.loc[data[coverage]>=80,metric].notna().all()
            valid[metric]=int(data[metric].notna().sum())
        assert (data['压缩机平均转速_rpm'].dropna()>=0).all()
        assert (data['液冷耗电_kWh'].dropna()>=0).all()
        png=(OUT/f'{stem}.png').read_bytes()
        assert png[:8]==b'\x89PNG\r\n\x1a\n'
        dimensions=struct.unpack('>II',png[16:24])
        assert dimensions[0]>=2500 and dimensions[1]>=1500
        root=ET.parse(OUT/f'{stem}.svg').getroot()
        assert '三分钟热响应' in ''.join(root.itertext())
        report['days'][date]={'windows':len(data),'cutoff':str(expected_end),
                              'last_window_seconds':float(width.iloc[-1]),
                              'valid_windows':valid,
                              'visible_liquid_energy_kwh':float(data['液冷耗电_kWh'].sum()),
                              'png_dimensions':dimensions,'svg_parsed':True}
    old=json.loads((OUT/'validation.json').read_text(encoding='utf-8'))
    for path_string,expected in old['source_sha256'].items():
        digest=hashlib.sha256()
        with Path(path_string).open('rb') as handle:
            for chunk in iter(lambda:handle.read(1024*1024),b''):
                digest.update(chunk)
        assert digest.hexdigest()==expected,path_string
    report['source_hashes_unchanged']=True
    assert not list(OUT.glob('.*.part'))
    (OUT/'三分钟热响应_验证.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=True))

if __name__=='__main__':
    main()
