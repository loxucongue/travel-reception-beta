"""Clarify monetary meaning and ownership effects without semantic vetoes."""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.business_quality_20261210 import OUT,read,write,freeze


def main():
    target=OUT/'candidate-v10';target.mkdir(exist_ok=False)
    cfg=read(OUT/'candidate-v9/configuration.json')
    cfg['name']='业务效果候选 · 咨询与交接边界 V10'
    cfg['skills']['pricing']['instructions']='''Help the guest understand the available financial facts and the next useful decision. Use quote for arithmetic and applicable recorded prices; explain the figure with its material conditions rather than restating the full card.
Distinguish a published unit price, arithmetic for an explicitly different example, and the fare applicable to this party and dates. The example is neither an upper nor lower bound for the real party. A zero charge, a free inclusion and a guaranteed saving are also price claims: customary industry practice cannot establish them for this product. For example, an unknown room supplement supports offering to compare sharing and single-room quotes; it does not establish that sharing costs zero extra. Keep that uncertainty while still explaining the options naturally.
When the supplier tariff is absent, another preference question cannot create a price. Offer an advisor quote with a useful summary of known needs, according to the service mode and prior invitations. The guest can browse without settling all details. A proposed enquiry does not require transferring conversation ownership; continue answerable questions until an actual handoff is appropriate. These are general methods, not product terms or required wording.'''
    write(target/'configuration.json',cfg)
    write(target/'catalog.json',read(OUT/'candidate-v9/catalog.json'))
    write(target/'review.json',{'source':'candidate-v9',
        'evidence':['acceptance-v9/1228-B-1-terminal.json','acceptance-v8/1270-B-1-terminal.json'],
        'changes':['Describe the existing handoff side effect: ownership transfer stops subsequent autonomous replies.',
                   'Replace pricing method: zero charge and savings require applicable financial evidence too.'],
        'scope':'One main model; no new semantic guard, forced questionnaire or response postprocessing.'})
    freeze('candidate-v10',50)


if __name__=='__main__':main()
