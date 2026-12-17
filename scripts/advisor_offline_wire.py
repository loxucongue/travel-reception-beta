"""Reproduce development failures at the provider boundary, with no provider.

Old free text is deliberately submitted to reveal what is still unprotected.
A second pass supplies explicit, developer-selected tools. Neither pass
estimates how often a model would choose the good option.
"""
import asyncio
from copy import deepcopy
import json
import os
from pathlib import Path

from sqlalchemy.orm import sessionmaker

from beta.catalog_runtime import reception
from beta.db import Record, Job, put
from scripts.advisor_offline_check import from_record, history, session, field
from scripts.advisor_quality_cycle import hashed, require, read, write
from scripts.advisor_trial_delivery import prepare, save
from scripts.advisor_validation import runtime


def unpack(messages):
    """Resolve exact value references in the final in-flight tool messages."""
    items=[]
    definitions={}
    def expand(value):
        if isinstance(value,dict):
            if set(value)=={'tool_value_ref'}:
                return expand(definitions[value['tool_value_ref']])
            return {k:expand(v) for k,v in value.items()}
        if isinstance(value,list):
            return [expand(v) for v in value]
        return value
    for m in messages:
        if m['role']!='tool':
            continue
        payload=json.loads(m['content'])
        if 'tool_values_by_ref' in payload:
            definitions.update(payload['tool_values_by_ref'])
            payload=payload['data']
        items.append(expand(payload))
    return items


def director(cid,turn,observation,*,sourced):
    class Probe:
        def __init__(self,_):
            self.round=0

        async def stream(self,system,messages,tools,*args,**kwargs):
            self.round+=1

            def action(tool,body):
                return dict(type='tool',name=tool,id='local-'+str(self.round),
                            arguments=json.dumps(body,ensure_ascii=False))

            schema=next(t['function']['parameters']['properties'] for t in tools if t['function']['name']=='present')
            before=len(observation['rounds'])
            observation['rounds'].append({'invitation_scope':schema.get('invitation',{}).get('enum',[]),
                                           'answers':'anyOf' in schema['reply_fields']['items']})
            require(before<5,'Unexpected tool retry')
            if cid==1674:
                focus=json.loads(system.split('Current conversation focus (original speech, not policy):\n')[1].splitlines()[0])
                stay=focus['transport_and_stay']
                option=stay['if_asked_to_confirm_fit']['available_reply_field']
                require(not stay['guest_local_start_sources'] and option=='local_start_needed',
                        'Unknown service start not preserved in request')
                observation['connection']=option
                if sourced:
                    yield action('present',{'kind':'reply','ids':['en-t5'],'reply_fields':[option]})
                else:
                    original=from_record(cid,turn,'present')
                    # The historical topic is not open in the isolated session.
                    # A change of metadata must not change the quoted reply.
                    for k in ('answer_to','remaining'):
                        original.pop(k,None)
                    yield action('present',original)
                return
            if cid==1908:
                if self.round==1:
                    original=from_record(cid,turn,'update_communication')
                    original['source_id']='u'
                    yield action('update_communication',original)
                else:
                    require(not observation['rounds'][-1]['invitation_scope'],'Invitation still offered')
                    yield {'type':'text','text':'好的，知道了。'}
                return
            if cid==91006 and self.round<=2:
                yield action('read_catalog',from_record(cid,turn,'read_catalog',self.round-1))
                return
            if cid!=91006 and self.round==1:
                yield action('read_catalog',from_record(cid,turn,'read_catalog'))
                return
            records=unpack(messages)
            selected=next(r for r in reversed(records) if r.get('items'))
            active='au-cn-a10' if cid==1813 else 'au-cn-p11'
            products={item['id']:item['direct_answers']['reply_fields'] for item in selected['items']}
            observation['choices']={k:sorted(v) for k,v in products.items()}
            if cid==91006:
                require('food' in selected['separate_product_terms']['by_product'][active]['unconfirmed_here']
                        and len(products)==2,'Missing scope at the final model boundary')
                if not sourced:
                    yield action('present',from_record(cid,turn,'present'))
                    return
            if cid==870 and self.round==2:
                yield action('quote',from_record(cid,turn,'quote'))
                return
            needs={870:['meals'],1813:['departure_reference'],91006:['meals','booking']}
            ids=[field(products[active],k) for k in needs[cid]]
            params=dict(kind='reply',ids=[active],reply_fields=ids)
            if cid==870:
                params['quote_source_id']=records[-1]['quote_record_id']
            yield action('present',params)

    return Probe


def check(snapshot,cid,turn,*,sourced=True):
    result={'case':cid,'turn':turn,'path':'selected' if sourced else 'free_text','rounds':[]}
    with session(snapshot,cid,turn) as (db,s,agent):
        if cid==1908:
            s.payload={**s.payload,'communication':history(1908)[turn-2]['communication']}
        if cid==1674:
            guest=history(cid)[0]
            origin=history(cid)[turn-1]['trip']['duration']['evidence'][-1]
            require(origin['quote'] in guest['input'],'Missing original local days')
            earlier=put(db,'message',{'role':'user','content':guest['input']},
                        owner=s.id,id=origin['source_id'])
            from datetime import timedelta
            earlier.created_at=db.get(Record,'u').created_at-timedelta(minutes=5)
        db.commit()
        factory=sessionmaker(db.get_bind(),expire_on_commit=False)
        asyncio.run(reception(factory,'j',director(cid,turn,result,sourced=sourced)))
        db.expire_all()
        job=db.get(Job,'j')
        require(job.status=='completed','Job failed')
        message=db.get(Record,job.result['message_id'])
        payload=message.payload
        require(payload.get('completion_scope')=='ordinary','Unexpected tool-budget fallback')
        if not sourced:
            expected=from_record(cid,turn,'present')['customer_message']
            require(payload['content']==expected and not payload.get('source_receipt'),
                    'Unchanged text control altered')
            result['unsupported_claim_still_possible']=True
        elif cid==1908:
            require(result['rounds'][0]['invitation_scope'] and len(result['rounds'])==2 and
                    not result['rounds'][-1]['invitation_scope'],'Guest restriction not effective')
            result['invitation_withdrawn']=True
        else:
            fields=payload['source_receipt']['fields']
            require(fields and payload['source_receipt']['release_digest']==snapshot['digest'],
                    'Sourced delivery missing')
            result.update(fields=sorted(fields),display=payload['content'])
        return result


def audit(snapshot):
    version=runtime()
    checks=[]
    for cid,turn in [(91006,1),(870,4),(1674,3),(1813,2),(1908,3)]:
        checks.append(check(snapshot,cid,turn))
        if cid in (91006,1674):
            checks.append(check(snapshot,cid,turn,sourced=False))
    require(version==runtime(),'Candidate changed during the check')
    return dict(release=snapshot['digest'],runtime=version,source=hashed(Path(__file__)),
                developer_selected=True,provider_calls=0,customer_sends=0,paths=checks)


if __name__=='__main__':
    os.environ['PAID_MODELS_ENABLED']='false'
    candidate=prepare()
    path=save(candidate)
    report=audit(candidate)
    dest=path/('wire-'+report['source'][:12]+'.json')
    if dest.exists():
        require(read(dest)==report,'Changing output under the same fingerprint')
    else:
        write(dest,report)
    print(dest,len(report['paths']))
