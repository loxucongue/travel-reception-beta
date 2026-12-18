"""No model calls. Rebuild each historical prefix and test current route scope.

Routes are reviewer-selected test inputs, never production routing logic.
A successful result proves input preparation, not model selection or reply quality.
"""
import json
from types import SimpleNamespace
from beta.advisor_context import conversation_focus
from beta.catalog_runtime import system_text
from beta.catalog_actions import read_call
from scripts.advisor_validation import HISTORY, runtime
from scripts.advisor_quality_cycle import require, read, write
from scripts.advisor_validation_ledger import WORK
from scripts.advisor_replay_matrix import code_fingerprint
from scripts.tibet_compare_20261216 import history

PROBES = {
    1674:'en-t5', 870:'au-cn-p11', 1813:'au-cn-a10', 1908:'au-cn-p11',
    1535:'au-cn-p9', 1276:'beijing-5d', 1468:'au-cn-w8',
    1658:'jiangnan-5d', 1979:'au-cn-l8', 1594:'au-cn-p11',
}


def probe(folder):
    manifest = read(folder/'manifest.json')
    snapshot = read(folder/'candidate.json')
    require(code_fingerprint(folder,manifest)==runtime() and manifest['digest']==snapshot['digest'],
            'Use only the compiled version being tested')
    rows = []
    for case in manifest['cases']:
        cid = case['source_conversation_id']
        if cid not in HISTORY:
            continue
        initial = PROBES[cid]
        mode = case['mode']
        log = history(case)
        detail = read_call(snapshot,'read_catalog',dict(ids=[initial],dimensions=['intro']),mode=mode)
        require(detail.get('status')=='success', 'Route unavailable to this service mode')
        events=[]
        turns=[]
        for pos,evt in enumerate(log['turns']):
            role = 'user' if evt['who']=='guest' else 'assistant'
            content = '\n'.join(t['text'] for t in evt['items'] if t.get('text'))
            msg = SimpleNamespace(id=str(pos),payload=dict(role=role, content=content))
            events.append(msg)
            if role!='user' or (pos+1<len(log['turns']) and log['turns'][pos+1]['who']=='guest'
                                and not log['turns'][pos+1].get('anchor')):
                continue
            turn=len(turns)
            # This probe supplies only the product discussed by the historical
            # advisor so far. The live agent never sees a fixture routing table.
            route = 'au-cn-p9' if cid==1979 and turn>=2 else initial
            from beta.reception_entry import entry_fields
            entry = entry_fields(snapshot, mode, case.get('simulation_market',''),case.get('simulation_entry_id',''))
            ctx=dict(conversation_focus=conversation_focus(events),**entry,
                     active_release_id=manifest['release_id'],business_time=case['turn_times'][turn],
                     trip={'discussing_routes':[route]})
            text=system_text(snapshot, mode, ctx)
            methods, context=text.split('\nRuntime context (data,',1)
            ids=[m['method_id'] for m in json.loads(methods.splitlines()[-1])]
            body=json.loads(context.splitlines()[1])
            product_ids=[p['id'] for p in body.get('data',body)['current_product_evidence']['products']]
            focus=json.loads(text.split('\nCurrent conversation focus (original speech, not policy):\n')[1].splitlines()[0])
            shown=focus['customer_statements_newest_first']
            require(shown[0]['event_id']==msg.id and shown[0]['content']==content and
                    all(int(e['event_id'])<=pos for e in shown), 'Wrong or future customer evidence')
            require(product_ids==[route] and len(ids)==len(set(ids)),'Route or method scope drift')
            require({'sales_contact','sales_consultation'}<=set(ids),'Missing sales skill')
            require(('entry_market_style' in text)==bool(entry.get('market')), 'Simulation market missing')
            turns.append(dict(turn=turn+1,methods=ids,visible_events=len(shown),supplied_product=route,**entry))
        require(len(turns)==len(case['turns']),'Historical grouping mismatch')
        rows.append(dict(cid=cid, historical_speakers=log['actors'], supplied_route=initial,turns=turns))
    require({r['cid'] for r in rows}==set(HISTORY) and sum(len(r['turns']) for r in rows)==55,
            'Incomplete reviewed history')
    return dict(runtime=runtime(),candidate=snapshot['digest'],rows=rows,paid_calls=0,
                scope='reviewer-supplied route, history prefix and method availability only')


if __name__=='__main__':
    import sys
    folder=WORK/'integrated'/sys.argv[1]
    output=probe(folder)
    write(folder/'prefixes.json',output)
    for item in output['rows']:
        print(item['cid'],len(item['turns']),item['turns'][0]['methods'])
