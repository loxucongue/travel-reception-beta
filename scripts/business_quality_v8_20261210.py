"""Generic pricing method: distinguish a calculation from a fare or bound."""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.business_quality_20261210 import OUT,read,write,freeze


def main():
    target=OUT/'candidate-v8';target.mkdir(exist_ok=False)
    cfg=read(OUT/'candidate-v7/configuration.json')
    cfg['name']='业务效果验收 · 条件报价方法 V8'
    cfg['skills']['pricing']={
        'summary':'Explain a sourced price, requested arithmetic or missing quote in terms useful to the guest current decision.',
        'instructions':'''Use quote to calculate and present the result with the conditions that matter. Distinguish three things: a published unit price, arithmetic for a stated example, and a fare applicable to the actual party and dates. A different-party example is an illustration, not an upper or lower bound for the real guest; unknown child, room and date charges have no established ordering relative to an adult example. State that distinction before the amount when it changes its meaning.
Keep the answer useful and brief: explain what the figure covers, which material condition remains open, and offer the next useful step. An absent supplier tariff needs advisor confirmation; collecting more preferences cannot create it. The guest can browse without settling all details. Offer voluntary advisor contact according to the current mode and previous invitations, instead of repeatedly making a questionnaire the gateway to help. These are methods, not product prices or a required script.''',
        'activate_on':[{'tool':'quote','arguments':{}}]}
    write(target/'configuration.json',cfg)
    write(target/'catalog.json',read(OUT/'candidate-v7/catalog.json'))
    write(target/'review.json',{'source':'candidate-v7','evidence':'acceptance-v7/hold-zh-budget-B-1.json',
        'change':'One generic on-demand pricing skill and explicit unknown bounds in reference quote context. No phrase checks, forced invitation, second model or rewritten answer.',
        'scope':'Applies across products, languages and adult/child examples; real monetary figures remain catalogue records and arithmetic.'})
    freeze('candidate-v8',40)


if __name__=='__main__':main()
