"""Price inputs are arithmetic prerequisites, not a semantic phrase filter."""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.business_quality_20261210 import OUT,read,write,freeze


def main():
    target=OUT/'candidate-v6';target.mkdir(exist_ok=False)
    cfg=read(OUT/'candidate-v5/configuration.json')
    cfg['name']='业务效果验收 · 条件单价与客户总额分离 V6'
    write(target/'configuration.json',cfg)
    write(target/'catalog.json',read(OUT/'candidate-v5/catalog.json'))
    write(target/'review.json',{'source':'candidate-v5','change':
        'Conditional band queries retain source unit fares but no longer compute a total from invented probe composition. Exact complete-input quotations still calculate. No new phrase checks, inference model or response rewriting.',
        'evidence':'acceptance-v4/1341-B-1.json: known party 3, unknown children, probe children=0 generated 20040 which the response applied to the family.',
        'boundary':'Protect applicability of monetary calculation. Missing parameters return useful bands, not a blocked conversation or handoff.',
        'budget':'Same CNY50 grant. Cumulative CNY40 ceiling for outcome correction and acceptance; last CNY10 remains reserved for final verification.'})
    freeze('candidate-v6',40)
    print('V6 frozen; data and methods unchanged from V5.')


if __name__=='__main__':main()
