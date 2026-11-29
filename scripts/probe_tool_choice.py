"""Isolated provider protocol experiment, charged to the existing ledger."""
import argparse
import asyncio
import json
import os
from pathlib import Path
from beta.providers import Provider
from scripts.rehearsal_environment import environment

async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--run', action='store_true')
    args = parser.parse_args()
    if not args.run:
        print(json.dumps({'paid_calls':False,'planned_calls':4})); return
    environment()
    profiles = json.loads(os.environ['MODEL_PROFILES'])
    tools = [{'type':'function','function':{'name':'read_catalog','description':'Read documented product facts',
        'parameters':{'type':'object','properties':{'id':{'type':'string'}},'required':['id']}}}]
    results = []
    for thinking in ('enabled','disabled'):
        for history in (False,True):
            profiles['flash']['thinking'] = thinking
            profiles['flash']['reasoning_effort'] = 'low'
            os.environ['MODEL_PROFILES'] = json.dumps(profiles)
            messages = [{'role':'user','content':'Compare the documented visits of products A and B. Do not guess missing details.'}]
            facts = 'Product A: museum. Product B: visits not documented.'
            if history:
                messages += [{'role':'assistant','content':'','tool_calls':[{'id':'lookup_1','type':'function',
                    'function':{'name':'read_catalog','arguments':'{"id":"A,B"}'}}],
                    'reasoning_content':'I need the documented records.'},
                    {'role':'tool','tool_call_id':'lookup_1','content':facts}]
            else:
                messages[0]['content'] += '\nAvailable records: ' + facts
            row = {'thinking':thinking,'tool_history':history,'text':'','calls':[],'usage':[],'metadata':[]}
            try:
                async for e in Provider('flash').stream('Give a brief answer from available records. Tool allowance is exhausted. Explain missing facts.',messages,tools,500,45,allow_tools=False):
                    if e['type']=='text': row['text'] += e['text']
                    elif e['type']=='tool': row['calls'].append({k:v for k,v in e.items() if k!='type'})
                    elif e['type']=='usage': row['usage'].append(e['usage'])
                    elif e['type']=='model_metadata': row['metadata'].append(e['metadata'])
                row['status']='completed'
            except Exception as exc:
                row['status']='failed'; row['error']=str(exc)
            results.append(row)
            path=Path('docs/tibet-stage1/tool-choice-protocol-probe.json')
            path.write_text(json.dumps({'synthetic_data':True,'business_acceptance':False,'cases':results},ensure_ascii=False,indent=2),encoding='utf8')
            print(json.dumps({'thinking':thinking,'tool_history':history,'status':row['status']}),flush=True)

if __name__=='__main__': asyncio.run(main())
