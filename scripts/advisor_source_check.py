"""Unpaid checks on the actual long request that did not yield a first reply.

Run before another trial. No credential access, no LLM or customer messages.
"""
import json
from types import SimpleNamespace
import sqlite3
from contextlib import closing

from beta.advisor_wire import TurnEvidence, earlier_directories, source_view
from beta.evidence_projection import compact_tool_history
from beta.consultation_delivery import remove_incidental_routes, exchange_evidence, last_displayed_estimate
from scripts.advisor_quality_cycle import hashed, read, require
from scripts.direct_evidence_diagnostic_20261211 import direct_messages


def source_projection(path):
    original=read(path)['body']['messages'][1:]
    messages=direct_messages(original)
    calls={call['id']:call['function'] for msg in messages for call in msg.get('tool_calls',[])}
    tracker=TurnEvidence()
    for event in messages:
        if event['role']!='tool':
            continue
        f=calls[event['tool_call_id']]
        result=json.loads(event['content'])
        args=json.loads(f['arguments'])
        view=tracker.project(f['name'],result,args)
        require(result.get('status')==view.get('status'),'Do not change the actual tool outcome')
        event['content']=json.dumps(view,ensure_ascii=False)
    projected=earlier_directories(messages)
    preserved=0
    for before,after in zip(messages,projected,strict=True):
        if before!=after:
            require(before['role']=='tool' and calls[before['tool_call_id']]['name']=='search_catalog',
                    'Only earlier discovery can become an index')
            result=json.loads(before['content'])
            keys=[entry['entity']['id'] for entry in result.get('matches',[])]
            keys.extend(x['id'] for x in result.get('route_index',{}).get('entries',[]))
            directory=json.loads(after['content'])
            require(sorted(keys)==sorted(i['id'] for i in directory['prior_directory_only']),
                    'An earlier candidate disappeared')
            preserved+=len(keys)
    size=lambda items:sum(len(m.get('content') or '') for m in items)
    before=size(original)
    after=size(compact_tool_history(projected))
    require(after<before and preserved>0 and tracker.progress()['lookups']>1,
            'No measurable reduction on interrupted consultation')
    return {'message_chars_before':before,'message_chars_after':after,
            'previous_candidates_preserved':preserved,'input_sha256':hashed(path)}


def scope_check(work):
    base=work/'repair/h'
    snap=read(base/'candidate.json')
    run=read(base/'D/1674-B-1.json')
    with closing(sqlite3.connect((work/'repair/replays.db').as_uri()+'?mode=ro',uri=True)) as con:
        con.row_factory=sqlite3.Row
        def row(data):
            return SimpleNamespace(**{k:json.loads(v) if k=='payload' else v for k,v in dict(data).items()})
        def get(_,key):
            return row(con.execute('SELECT * FROM records WHERE id=?',(key,)).fetchone())
        session=get(None,run['session_id'])
        all_rows=[row(x) for x in con.execute("SELECT * FROM records WHERE owner=? AND kind='message' "
                                             "ORDER BY created_at,id",(session.id,))]
        sixth=[n for n,r in enumerate(all_rows) if r.payload['role']=='user'][5]
        history=all_rows[:sixth+1]
        v=last_displayed_estimate(SimpleNamespace(get=get),session,snap,history)
        require(v and v['message_id']==history[-2].id,'Missing earlier date receipt')
    path=next(f for f in sorted((base/'D/requests/1674-B-1').glob('*.json')) if str(read(f)['turn'])=='6')
    system=read(path)['body']['messages'][0]['content']
    context=json.loads(system.split('\nRuntime context (data,',1)[1].splitlines()[1])
    context=context.get('data',context)
    context['conversation_focus']=focus=json.loads(system.split(
        'Current conversation focus (original speech, not policy):\n',1)[1].splitlines()[0])
    context['_previous_outbound_display']=v
    context['_discussed_route_ids']=sorted({pid for m in history for pid in m.payload.get('discussed_route_ids',[])})
    require('en-a8' in json.dumps(context),'Original case not found')
    exchange_evidence(context,[])
    remove_incidental_routes(context)
    require('en-a8' not in json.dumps(context) and 'en-t6' in json.dumps(context)
            and focus['transport_and_stay']['last_outbound_display']==v
            and not focus['transport_and_stay']['guest_local_start_sources'],
            'Do not confuse arrival and tour length')
    return {'input_sha256':hashed(path),'prior_message_bound':True,'hours':v['assumed_hours'],
            'touring_start_confirmed':False,'old_search_reduced':True}


def verify(work):
    trial=work/'repair/h2/D/requests'
    path=sorted((trial/'1674-B-1').glob('*.json'))[-1]
    payload=read(path)
    require(str(payload['turn'])=='1', 'Check the exact opening message')
    article=next(f for f in sorted((trial/'870-B-1').glob('*.json')) if str(read(f)['turn'])=='3')
    system=read(article)['body']['messages'][0]['content']
    runtime=json.loads(system.split('\nRuntime context (data,',1)[1].splitlines()[1])
    view=source_view(runtime)
    require('簡體地圖.png' in str(runtime) and '簡體地圖.png' not in str(view),
            'File language leaked into the customer brief')
    return {'projection':source_projection(path),'arrival':scope_check(work),
            'asset_names_hidden':True,'language_sha256':hashed(article)}
