"""Clarify source age/document conjunctions as data, not a runtime classifier."""
from copy import deepcopy
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.business_quality_20261210 import OUT,read,write,freeze


def main():
    target=OUT/'candidate-v13';target.mkdir(exist_ok=False)
    cfg=read(OUT/'candidate-v12/configuration.json')
    cfg['name']='业务效果候选 · 证件年龄条件 V13'
    graph=read(OUT/'candidate-v12/catalog.json')
    entity=next(e for e in graph['entities'] if e['id']=='tibet-service')
    fact=next(f for f in entity['facts'] if f['key']=='age');before=deepcopy(fact)
    fact['value']={
        'source_scope':'Business intake guidance in the supplied Australia Chinese and English documents; not a universal immigration or medical rule.',
        'conditions':[
            {'age_years':{'minimum_inclusive':65,'maximum_exclusive':75},
             'document':['foreign_passport','HK_Macao_mainland_return_permit'],
             'requirement':'Tell the advisor about age and health in advance; these source instructions do not require a health certificate for this combination.'},
            {'age_years':{'minimum_inclusive':65,'maximum_exclusive':75},
             'document':['Taiwan_mainland_travel_permit'],
             'requirement':'The supplied business instructions require a health certificate for this age AND document combination.'},
            {'age_years':{'minimum_inclusive':75},'document':['any'],
             'requirement':'Advisor confirmation of acceptance. The source examples disagree at the age-75 boundary; neither a universal legal ban nor approval is established.'}],
        'age_or_document_unknown':'Applicability not established. Ask for the actual age and document if relevant; residence and reply language do not supply them.',
        'below_65':'These elder conditions do not establish a certificate requirement below 65; they do not waive other medical or document checks.',
        'health_advice':'Medical suitability belongs to the traveller and clinician. Oxygen does not guarantee absence of altitude illness.'}
    fact['evidence'][0]['quote']='澳洲：65～75 歲只有持台胞證的要健康證明'
    write(target/'configuration.json',cfg);write(target/'catalog.json',graph)
    write(target/'review.json',{'source':'candidate-v12','before':before,'after':fact,
        'evidence':'acceptance-v12-holdout/fresh-zh-language-B-1.json',
        'scope':'Development review against original supplied HTML. Replaces ambiguous combined prose; no new hard-coded semantic decision or medical policy.'})
    freeze('candidate-v13',50)


if __name__=='__main__':main()
