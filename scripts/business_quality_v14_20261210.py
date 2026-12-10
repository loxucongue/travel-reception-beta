"""Freeze exact structured itinerary retention, with unchanged V13 business data."""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.business_quality_20261210 import OUT,read,write,freeze


def main():
    target=OUT/'candidate-v14';target.mkdir(exist_ok=False)
    cfg=read(OUT/'candidate-v13/configuration.json')
    cfg['name']='业务效果候选 · 逐日来源连续性 V14'
    write(target/'configuration.json',cfg)
    write(target/'catalog.json',read(OUT/'candidate-v13/catalog.json'))
    write(target/'review.json',{
        'source':'candidate-v13','evidence':'acceptance-v13/1228-B-1.json',
        'change':'Retain every structured day, overnight, transport unknown and evidence in a bounded outline; omit bulky source text with explicit reload. Source budget 24k characters fits the measured 21k qualified itinerary read, not unbounded history.',
        'scope':'No new semantic gate, classifier, keyword rule, data fact or answer rewriting. No source days may be silently sliced.'})
    freeze('candidate-v14',50)


if __name__=='__main__':main()
