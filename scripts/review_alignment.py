"""Evidence checks only. No customer replies, model credentials or budget allocations."""
from datetime import datetime
import json
from types import SimpleNamespace

from beta.advisor_context import conversation_focus
from beta.business_clock import frozen_business_time
from beta.catalog_runtime import system_text
from beta.catalog_service import CatalogService
from beta.catalog_release import release_tool_contracts
from beta.reception_entry import entry_fields
from scripts.advisor_binding_review import review
from scripts.advisor_branch_probe import historical_nodes, nodes
from scripts.advisor_context_diff import sales_inputs
from scripts.advisor_history_probe import probe
from scripts.advisor_quality_cycle import write, read, require
from scripts.advisor_validation_ledger import WORK
from scripts.reception_alignment import freeze
from scripts.tibet_compare_20261216 import history


def entry_check(snap, current, mode, market='', entry_id=''):
    ctx=dict(conversation_focus=conversation_focus(current),**entry_fields(snap,mode,market,entry_id))
    wire=system_text(snap,mode,ctx)
    header, frame = wire.split('\nRuntime context (data,',1)
    methods=json.loads(header.splitlines()[-1])
    body=json.loads(frame.splitlines()[1])
    body=body.get('data',body)
    focus=json.loads(frame.split('\nCurrent conversation focus (original speech, not policy):\n')[1].splitlines()[0])
    require(('entry_market_style' in header)==bool(market),'Market visibility mismatch')
    require('selected_route' not in ctx.get('trip',{}),'Entry was promoted to a selection')
    market_instruction=snap['config']['modes'][mode].get('markets',{}).get(market,{}).get('guidance')
    if market_instruction:
        require(market_instruction in header or json.dumps(market_instruction,ensure_ascii=False)[1:-1] in header,
                'Market guidance was not delivered in full')
    return dict(market=market,entry_id=entry_id,
                products=[p['id'] for p in body.get('current_product_evidence',{}).get('products',[])],
                methods=[v['method_id'] for v in methods],
                openings=[v['product_id'] for v in focus.get('available_introductions',{}).get('options',[])],
                has_contact_choice=bool(focus.get('contact_choices')),
                origin=body.get('entry_candidates',{}).get('basis'))


def controls(snapshot, cases):
    attribution=read(WORK/'comparison/attribution.json')
    rows=[]
    for case in cases:
        cid=case['source_conversation_id']
        role=attribution[str(cid)]['outbound']
        turns=list(nodes(history(case)['turns']))
        starter=turns[0][1]
        baseline=entry_check(snapshot,starter,case['mode'])
        paired=entry_check(snapshot,starter,case['mode'],'tw')
        require(paired['products']==baseline['products'],'Market changed the products')
        if cid in (870,1594,1535):
            pid='au-cn-p9' if cid==1535 else 'au-cn-p11'
            require(paired['products']==[pid] and 'advisor-'+pid in paired['methods']
                    and pid in paired['openings'], 'Missing introduction and method in the actual prompt')
        rows.append(dict(case=cid,prior_outbound=role,guest_nodes=len(turns),
                         comparison='advisor reference only' if cid==1674 else 'inspect individual speaker attribution',
                         free=baseline,simulated_market=paired,
                         prior_lead_injection_counts_as_conversion=False,model_graded=False))
    return rows


def inventory(snapshot):
    config=snapshot['config']
    rows=[]
    services={}
    for key,entry in config['entry_points'].items():
        mode=entry['mode']
        if mode not in services:
            services[mode]=CatalogService(snapshot['catalog'],mode=mode)
        current=[SimpleNamespace(id='first',payload={'role':'user','content':'👋'})]
        info=entry_check(snapshot,current,mode,entry['market'],key)
        require(info['products']==entry['products'] and info['openings']==entry['products'],
                'Missing entry resources '+key)
        require(info['has_contact_choice']==config['modes'][mode]['proactive_contact'],
                'Incorrect market contact scope '+key)
        pid,=entry['products']
        language='en' if mode=='en_advisor' or pid.startswith('en-') else 'zh'
        intro=services[mode].introduce([pid],language)
        require(intro['status']=='success' and intro['items'], 'Incomplete introduction '+key)
        slots=config['short_intro_slots'][pid]
        items=intro['items']
        require({items[i]['kind'] for i in slots}=={'material','text'},'No paired switch display '+key)
        rows.append({**info,'size':len(items),'language':language,'switch':slots,
                     'topic_count':len(config['followup_topics'][pid])})
    return rows


def main():
    out,snap,cases=freeze()
    print(out,flush=True)
    release_tool_contracts(snap)
    with frozen_business_time(datetime.fromisoformat('2026-12-18T10:00:00+08:00')):
        for name,operation in [
            ('entries',lambda:inventory(snap)), ('historical_controls',lambda:controls(snap,cases)),
            ('unguided',lambda:historical_nodes(snap,cases)),('guided',lambda:probe(out)),
            ('permissions',lambda:sales_inputs(out)),('bindings',lambda:review(snap,examples=True))]:
            result=operation()
            write(out/(name+'.json'),result)
            size = (sum(len(row['turns']) for row in result['rows']) if name=='guided'
                    else len(result['checks']) if name=='permissions'
                    else (result['feedback'],result['examples_checked']) if name=='bindings' else len(result))
            print(name,size,flush=True)
    print('Offline checks only. No answers generated.')


if __name__=='__main__':
    main()
