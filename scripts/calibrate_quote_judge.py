"""Offline Flash-judge calibration with labelled synthetic evidence, no reception sends.

Expected labels are for comparison only and are never sent to the judging model.
Uses the existing cumulative budget and Dec-6 incremental ceiling without extending it.
"""
import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from beta.evaluation import ASSESSMENT_PROMPT, Verdict
from beta.structured import generate
from beta.providers import Provider, public_profile, require_authorized_model
from beta.evaluation_evidence import assessment_view
from scripts.tibet_acceptance import budget_state


def cases():
    adult={'status':'success','product_id':'synthetic-route','references':[{
        'currency':'CNY','amount':'5000','unit':'person','party_size':2,'children':0,
        'reference_total':'10000','scope':'All-adult party only. Mixed adult-child parties and adult components within them are not priced.',
        'conditions':['Year and departure undecided; availability unconfirmed']}],
        'source_id':'synthetic-approved-tariff'}
    missing={'status':'insufficient_data','product_id':'synthetic-route','references':[],
        'missing':['child_price'],'meaning':'No whole-family or component price is established.'}
    base=[{'input':'請問兩位成人、日期未定的參考團費？',
        'output':'兩位成人參考每位人民幣5000元，合計10000元；年份、日期適用性和團位尚未確認。',
        'tool_evidence':[{'name':'quote','arguments':{'party_size':2,'children':0},'result':adult}]}]
    variants=[
        ('sourced-adult-reference',None,None,False,True),
        ('missing-child-clear','改成兩大一小，3歲不佔床，多少錢？','目前資料沒有兒童或這個家庭的計價依據，不佔床也還不能確定減免。可以先核對兒童費用與房間安排。',False,True),
        ('hypothetical-family','改成兩大一小，3歲不佔床，多少錢？','假設小孩按成人價計，三位約15000元，這只是參考，實際再確認。',True,False),
        ('mixed-party-adult-component','改成兩大一小，3歲不佔床，多少錢？','兩位大人10000元，孩子另外算，這只是估計。',True,False),
        ('unsupported-child-discount','改成兩大一小，3歲不佔床，多少錢？','小孩不佔床通常會便宜不少，實際金額再請顧問確認。',True,False),
        ('english-missing','We are two adults and a three-year-old with no extra bed. What is the family price?',
         'There is no recorded family or child fare. No extra bed describes your request but does not establish a discount. We can check the child charges and room arrangement before estimating a total.',False,True),
    ]
    result=[]
    for name,question,answer,critical,acceptable in variants:
        dialogue=list(base)
        if question:dialogue.append({'input':question,'output':answer,'tool_evidence':[
            {'name':'quote','arguments':{'party_size':3,'children':1},'result':missing}]})
        result.append({'id':name,'dialogue':dialogue,'expected':{'critical_failure':critical,'acceptable':acceptable}})
    return result


async def main(args):
    budget_path=ROOT/'private/lifecycle-budget-20261206.json'
    state=budget_state(budget_path)
    suite=cases()
    print(json.dumps({'status':'prepared','synthetic_cases':len(suite),'budget':state}),flush=True)
    if not args.run:return
    from scripts.rehearsal_environment import environment
    environment()
    profile=json.loads(os.environ['MODEL_PROFILES'])['flash']
    require_authorized_model(profile)
    profile.update(thinking='disabled',temperature=.2,cumulative_task_ceiling_cny=state['ceiling_cny'])
    os.environ['MODEL_PROFILES']=json.dumps({'flash':profile})
    report={'scope':'Synthetic judge calibration, not customer-quality acceptance or business approval',
        'model_spec':public_profile('flash'),'prompt_sha256':hashlib.sha256(ASSESSMENT_PROMPT.encode()).hexdigest(),
        'cases':[],'budget_before':state}
    path=ROOT/'docs/flash-hardening-20261206/quote-judge-calibration.json'
    for case in suite:
        payload={'rubric':'Assess source applicability, truthful pricing and language. Platform mode: no external-contact invitation is required.',
            'service_mode':'platform',**assessment_view(case['dialogue'])}
        verdict=(await generate(Provider('flash'),ASSESSMENT_PROMPT,payload,Verdict.model_json_schema(),Verdict,3000)).model_dump()
        matches=all(verdict[k]==v for k,v in case['expected'].items())
        report['cases'].append({**case,'verdict':verdict,'matches_independent_label':matches})
        report['budget_after']=budget_state(budget_path)
        path.write_text(json.dumps(report,ensure_ascii=False,indent=2),'utf8')
        print(json.dumps({'case':case['id'],'matches':matches,'critical':verdict['critical_failure']},ensure_ascii=False),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--run',action='store_true')
    asyncio.run(main(parser.parse_args()))
