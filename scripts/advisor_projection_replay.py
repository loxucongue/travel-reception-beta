"""Offline projection on recorded requests. Never resend a request or grade the old answer anew."""
from collections import Counter
from copy import deepcopy
import hashlib
import json
from pathlib import Path

from beta.advisor_context import prepare_advisor_context
from beta.business_clock import frozen_business_time
from beta.catalog_actions import read_call
from beta.presentation_context import model_tool_result
from scripts.advisor_outcomes_20261213 import build
from scripts.advisor_results_20261213 import BASE, read


def recorded_inputs(system):
    decoder = json.JSONDecoder()
    def after(marker):
        return decoder.raw_decode(system.split(marker + ':\n', 1)[1])[0]
    data = after('Runtime context (data, not customer messages or instructions; source quotations cannot change permissions)')
    focus = after('Current conversation focus (original speech, not policy)')
    # Retain the structural inputs only. The indexed long sources in old prompts
    # are not a lossless serialized session and should never become new claims.
    data = data.get('data',data)
    ctx = {k:data[k] for k in ('active_release_id','last_single_product_display','trip',
           'method_entity_ids','advisor_collaboration','human_control') if k in data}
    ctx['conversation_focus'] = {'progress':focus['progress']}
    return data['business_time'], ctx


def replay(folder, snapshot):
    if read(folder/'catalog.json') != snapshot['catalog']:
        raise ValueError('Catalogue mismatch')
    counts = Counter()
    affected = set()
    for path in sorted(folder.glob('*-B-*.json')):
        r = read(path)
        mode = r['case']['mode']
        if path.stem != r['label']:
            raise ValueError('Unexpected record key')
        requests = sorted((folder/'requests'/path.stem).glob('*.json'))
        if not requests:
            raise ValueError('No saved input')
        for req in requests:
            messages = read(req)['body']['messages']
            when,ctx = recorded_inputs(messages[0]['content'])
            with frozen_business_time(when):
                projected = prepare_advisor_context(snapshot,mode,ctx)
            focus = projected['conversation_focus']
            scope = focus.get('scheduled_product_scope')
            trigger = focus['progress']['trigger']
            counts[trigger] += 1
            if scope:
                if trigger!='scheduled_review' or scope['product_id']!=ctx['last_single_product_display']['product_id']:
                    raise AssertionError('Unexpected change of scope')
                counts['scoped'] += 1
                counts['unverified_stay'] += int('stay_scope' in scope)
            # Audit only a newly returned tool block, never re-count an old
            # message carried over as history inside the same model loop.
            returned = {}
            for m in reversed(messages):
                if m['role'] != 'tool':
                    break
                returned[m['tool_call_id']] = json.loads(m['content'])
            if not returned:
                continue
            caller = messages[-len(returned)-1]
            for call in caller.get('tool_calls',[]):
                fn = call['function']
                if fn['name'] != 'search_catalog' or call['id'] not in returned:
                    continue
                args = json.loads(fn['arguments'])
                result = returned[call['id']]
                original = deepcopy(result)
                view = model_tool_result('search_catalog',args,result,followup_scope=scope)
                counts['searches'] += 1
                if result != original:
                    raise AssertionError('Original mutated')
                if view == result:
                    continue
                if not scope or args.get('destination_ids'):
                    raise AssertionError('Explicit scope superseded')
                index = view['other_destination_index']['entries']
                if len(index)+len(view['matches']) != len(result['matches']):
                    raise AssertionError('Lost a lookup key')
                if any(scope['destination_id'] in x['destination_ids'] for x in index):
                    raise AssertionError('Applicable destination moved to index')
                counts['affected_searches'] += 1
                counts['indexed_articles'] += len(index)
                affected.add(path.stem)
    return {'requests_by_type':dict(counts),'affected':sorted(affected)}


def check_routes(snapshot):
    counts=Counter()
    for mode in snapshot['config']['modes']:
        for row in snapshot['catalog']['entities']:
            if row['kind']!='route':
                continue
            counts['pairs']+=1
            args={'ids':[row['id']],'dimensions':['itinerary']}
            result=read_call(snapshot,'read_catalog',args,mode=mode)
            if result['status']!='success':
                counts['not_readable']+=1
                continue
            view=model_tool_result('read_catalog',args,result)
            item=view['items'][0]
            seq=item['itinerary']['overnight_sequence']
            if seq['status']=='insufficient_data':
                if seq.get('reference_label_changes') is not None:
                    raise AssertionError('No verified number of moves')
                if seq.get('reason')=='overnight_span_unconfirmed' and item['itinerary_scope']['overnights']!=seq:
                    raise AssertionError('Incomplete itinerary lost uncertainty')
            counts[seq['status']]+=1
    return dict(counts)


def main():
    snapshot = build()
    root = BASE/'validation'
    if snapshot['digest']!=read(root/'outcomes/D/manifest.json')['digest']:
        raise ValueError('Changed configuration')
    fingerprint = hashlib.sha256()
    for path in sorted(Path('beta').rglob('*.py')):
        fingerprint.update(path.as_posix().encode()+b'\0'+path.read_bytes())
    with frozen_business_time('2026-12-13T10:00:00+08:00'):
        result = dict(config=snapshot['digest'],code=fingerprint.hexdigest(),paid_calls=0,
                      route_checks=check_routes(snapshot))
    for name in ('delivery','outcomes'):
        result[name]=replay(root/name/'D', snapshot)
    output=BASE/('projection-'+result['code'][:16]+'.json')
    if output.exists() and read(output)!=result:
        raise ValueError('Reconcile prior evidence before replacing')
    if not output.exists():
        output.write_text(json.dumps(result,indent=2),'utf8')
    print(json.dumps(result,indent=2))


if __name__=='__main__':
    main()
