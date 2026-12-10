"""Freeze the cross-turn method repair; retain V11's critical failure evidence."""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.business_quality_20261210 import OUT,read,write,freeze


def main():
    target=OUT/'candidate-v12';target.mkdir(exist_ok=False)
    cfg=read(OUT/'candidate-v11/configuration.json')
    cfg['name']='业务效果候选 · 跨轮方法连续性 V12'
    write(target/'configuration.json',cfg)
    write(target/'catalog.json',read(OUT/'candidate-v11/catalog.json'))
    write(target/'review.json',{
        'source':'candidate-v11','evidence':'acceptance-v11/hold-zh-budget-B-1.json',
        'change':'Restore permitted method selection across turns from bounded execution records; reload current release instructions while old quotes remain stale.',
        'scope':'No new product-specific branch, phrase check, second model or answer rewriting. No data or method-body changes in this candidate.'})
    freeze('candidate-v12',50)


if __name__=='__main__':main()
