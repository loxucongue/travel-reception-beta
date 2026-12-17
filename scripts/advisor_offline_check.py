"""Free execution evidence on reviewed cases, never a model grade or a release.

The previous request sequence is evidence of what Flash actually chose.
New actions below are developer-selected probes. They verify what the model
could see and what the tool would write, not what a future model will do.
"""
from contextlib import contextmanager
from copy import deepcopy
import json
import os
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from beta.advisor_delivery import answer_field, contact_choices, service_options, visible_contracts
from beta.advisor_desk import desk
from beta.business_clock import frozen_business_time
from beta.catalog_actions import read_call
from beta.catalog_execution import CatalogExecutor
from beta.catalog_release import release_tool_contracts
from beta.catalog_service import CatalogService
from beta.communication import invitation_context, invitation_permission
from beta.config import digest
from beta.db import Base, Job, Record, put
from beta.presentation_context import model_tool_result
from scripts.advisor_trial_delivery import prepare, save
from scripts.advisor_quality_cycle import hashed, read, require, write
from scripts.advisor_validation import WORK, runtime

LOCALES={'zh_hant':dict(display_language='zh',chinese_script='Hant'),
         'zh_hans':dict(display_language='zh',chinese_script='Hans'),
         'en':dict(display_language='en')}
ORIGINALS=(870,91006,1674,1813,1908)


def fixture(number):
    require(number in ORIGINALS,'Only the reviewed development problems')
    return WORK/f'repair/h3/D/{number}-B-1.json'


def history(number):
    case=read(fixture(number))
    require(case['case']['source_conversation_id']==number and case['case']['held_out'] is False,
            'Unexpected history')
    return [x for x in case['dialogue'] if 'input' in x]


def calls(number,turn,name):
    return [r for r in history(number)[turn-1]['tool_evidence'] if r['name']==name]


def from_record(number,turn,name,index=-1):
    return deepcopy(calls(number,turn,name)[index]['arguments'])


def matrix(snap):
    """Use the projected public read response, not just the source catalogue."""
    cfg=snap['config']
    products={}
    options=cfg['delivery_choices']['answers']
    count=wrong=0
    for mode in cfg['modes']:
        service=CatalogService(snap['catalog'],mode=mode)
        selected={k:v for k,v in options.items() if mode in v['modes']}
        ids=sorted(set(row['product_id'] for row in selected.values()))
        require(len(ids)>=2,'Expected a cross-product test')
        keys=sorted({f['key'] for pid in ids for f in service.entities[pid]['facts']
                     if any(f['id'] in line['fact_ids'] for line in selected.values() if line['product_id']==pid)})
        require(len(keys)<=12, 'Split queries to stay inside the tool contract')
        routed={}
        for start in range(0,len(ids),10):
            args={'ids':ids[start:start+10],'dimensions':keys}
            data=read_call(snap,'read_catalog',args,mode=mode)
            model=model_tool_result('read_catalog',args,data,snapshot=snap,mode=mode)
            require(model['status']=='success','Public product lookup failed')
            for item in model['items']:
                pid=item['id']
                routed[pid]=item.get('direct_answers',{}).get('reply_fields',{})
        for i,pid in enumerate(ids):
            expected={k:v for k,v in selected.items() if v['product_id']==pid}
            offered=routed[pid]
            require(set(offered)=={'answer.'+k for k in expected},f'Incomplete or mixed service data {mode} {pid}')
            product=service.entities[pid]
            # Actual re-check, also tested on the next unrelated product.
            other=service.entities[ids[(i+1)%len(ids)]]
            require(service_options(product,snap,mode)['reply_fields']==offered,'Read projection changed')
            store=products.setdefault(pid,{})
            store[mode]={'slots':len(expected),'fields':sorted(offered)}
            for key,line in expected.items():
                field='answer.'+key
                for locale,params in LOCALES.items():
                    text,evidence=answer_field(cfg,mode,params,field,product,{})
                    require(text==line['text'][locale] and evidence['locale']==locale and
                            evidence['fact_ids']==offered[field]['fact_ids'] and
                            evidence['public_digest']==line['public_digest'],'Incorrect reply basis')
                    require(answer_field(cfg,mode,params,field,other,{}) is None,'Facts crossed products')
                    count+=1
                    wrong+=1
    return dict(products=products,localized_fields=count,negative_bindings=wrong)


@contextmanager
def session(snap,number,turn):
    """Small disposable session with the actual claims used at that point.

    This is a tool-level counterfactual. It deliberately contains no other
    job, live contact, customer account or history from outside the case.
    """
    data=history(number)[turn-1]
    engine=create_engine('sqlite://')
    try:
        Base.metadata.create_all(engine)
        with Session(engine,expire_on_commit=False) as db, frozen_business_time(data['business_time']):
            put(db,'release',snap,id='r')
            put(db,'trip',data['trip'],id='t')
            mode=read(fixture(number))['case']['mode']
            s=put(db,'session',{'release_id':'r','trip_id':'t','mode':mode,
                                'communication':data['communication']},id='s')
            put(db,'message',{'role':'user','content':data['input']},owner='s',id='u')
            db.add(Job(id='j',owner='s',kind='reception',status='running',
                   payload={'revision':s.revision,'message_id':'u'},dedup_key='j'))
            db.commit()
            yield db,s,CatalogExecutor(db,s,snap,s.revision,'j')
    finally:
        engine.dispose()


def projected(snap,agent,number,turn):
    args=from_record(number,turn,'read_catalog')
    result=agent.execute('read_catalog',args,'catalog')
    require(result['status']=='success','Actual historical read no longer succeeds')
    view=model_tool_result('read_catalog',args,result,snapshot=snap,mode=agent.session.payload['mode'])
    return view,{i['id']:i.get('direct_answers',{}).get('reply_fields',{}) for i in view['items']}


def field(fields,dimension):
    key,=[key for key,value in fields.items() if dimension in value['covers']]
    return key


def visible(db,agent,action,call='display'):
    outcome=agent.execute('present',action,call)
    require(outcome.get('status')=='success' and outcome.get('message_id'),
            f"Unable to display: {outcome.get('reason')}")
    db.commit()
    message=db.get(Record,outcome['message_id'])
    require(message.kind=='message' and message.owner==agent.session.id and
            agent.execute('present',action,call)==outcome,'Idempotency or ownership failure')
    return message


def evidence_of(message,snap,keys):
    receipt=message.payload['source_receipt']
    require(receipt['release_digest']==snap['digest'] and set(receipt['fields'])==set(keys),
            'Expected committed field evidence')
    return dict(display=message.payload['content'],scope=receipt['product_id'],
                evidence=receipt['fields'])


def verify_products(snap):
    trial={}
    with session(snap,91006,1) as (db,s,agent):
        view,projections=projected(snap,agent,91006,1)
        cn,en='au-cn-p11','en-p11'
        require('food' in view['separate_product_terms']['by_product'][cn]['unconfirmed_here'],
                'A different product supplied a guide service')
        rejected=agent.execute('present',{'kind':'reply','ids':[cn],
                              'reply_fields':[field(projections[en],'booking')]},'wrong')
        require(rejected.get('reason')=='answer_scope_unavailable' and
                not db.scalar(select(Record).where(Record.kind=='message',
                              Record.payload['role'].as_string()=='assistant')),'Wrong product leaked')
        ids=[field(projections[cn],k) for k in ('meals','booking')]
        message=visible(db,agent,dict(kind='reply',ids=[cn],reply_fields=ids))
        trial['meal']={**evidence_of(message,snap,ids),'cross_product':rejected['reason'],
                       'alternative':projections[en][field(projections[en],'booking')]['meaning']}
    with session(snap,870,4) as (db,s,agent):
        _,projections=projected(snap,agent,870,4)
        quote=agent.execute('quote',from_record(870,4,'quote'),'quote1')
        old=calls(870,4,'quote')[-1]['result']
        require(quote['status']=='success' and quote['conditional_offers']==old['conditional_offers']
                and len(quote['conditional_offers'])==2,'Historical fare changed')
        db.flush()
        ids=[field(projections[cn],'meals')]
        message=visible(db,agent,dict(kind='reply',ids=[cn],reply_fields=ids,quote_source_id='quote1'))
        card=db.get(Record,message.payload['source_receipt']['presentation_id'])
        require(card.owner==s.id and card.payload['quote_source_id']=='quote1','No fare receipt')
        trial['quote']={**evidence_of(message,snap,ids),
                        'parts':len(quote['conditional_offers']),'same_fares':True}
    with session(snap,1813,2) as (db,s,agent):
        _,projections=projected(snap,agent,1813,2)
        ids=[field(projections['au-cn-a10'],'departure_reference')]
        message=visible(db,agent,dict(kind='reply',ids=['au-cn-a10'],reply_fields=ids))
        trial['season']=evidence_of(message,snap,ids)
    return trial


def verify_sales(snap):
    trial={}
    cfg=snap['config']
    old=from_record(870,2,'present')
    with session(snap,870,2) as (db,s,agent):
        rejected=agent.execute('present',old,'former')
        require(rejected.get('reason')=='unknown_contact_choice','Vague offer still records an invitation')
        # An explicit choice by this probe. The model remains responsible for
        # choosing the right moment to offer a service and/or ask for details.
        same={k:v for k,v in old.items() if k!='invitation'}
        same['customer_message']+='\n'+old['invitation']
        visible(db,agent,same,'ordinary')
        prior=invitation_context(db,s.id)
        require(not prior['recorded_contact_invitations'],'Offer counted as invite')
        s.revision+=1
        put(db,'message',{'role':'user','content':history(870)[4]['input']},owner=s.id,id='later')
        db.add(Job(id='later-job',owner=s.id,kind='reception',status='running',
                   payload={'revision':s.revision,'message_id':'later'},dedup_key='later-job'))
        db.commit()
        choices=contact_choices(cfg,s.payload['mode'],prior,invitation_permission(db,s,cfg,'later-job'))
        require('line' in choices,'First channel option lost')
        later=CatalogExecutor(db,s,snap,s.revision,'later-job')
        explicit=dict(kind='consultation',invitation='line',display_language='zh',chinese_script='Hant',
            customer_message='可以呀～您先跟朋友討論看看😊\n剛才的圖片跟行程比較多，我可以整理在一起，您就不用一張張轉給朋友了～')
        show=visible(db,later,explicit,'ask')
        db.expire_all()
        receipt,=invitation_context(db,s.id)['recorded_contact_invitations']
        require(receipt['message_id']==show.id and receipt['request']['question'] in show.payload['content']
                and receipt['request']['channel']=='LINE' and not receipt['delivery_confirmed'],
                'No reliable channel record')
        require(later.execute('present',explicit,'again')['status']=='not_applicable','Repeated the request')
        trial['offer']={'unverified':rejected['reason'],'offer_count':0,'question_count':1,
                        'scope':'developer_sequence','older_argument':old['invitation'],
                        'display':show.payload['content'],'duplicate_prevented':True}
    with session(snap,1908,3) as (db,s,agent):
        # Re-apply the actual 3rd guest action to the state after turn two.
        s.payload={**s.payload,'communication':history(1908)[1]['communication']}
        db.flush()
        args=from_record(1908,3,'update_communication')
        args['source_id']='u'
        require(agent.execute('update_communication',args,'decline')['status']=='success',
                'Decline lost')
        db.commit()
        permission=invitation_permission(db,s,cfg,'j')
        offered=visible_contracts(release_tool_contracts(snap),cfg,s.payload['mode'],
                                 {'_invitation_permission':permission})
        props=next(t['function']['parameters']['properties'] for t in offered if t['function']['name']=='present')
        refused=agent.execute('present',explicit,'after-decline')
        require('invitation' not in props and refused.get('reason')=='customer_declined_proactive_contact'
                and not invitation_context(db,s.id)['recorded_contact_invitations'],'Refusal bypass')
        trial['refusal']={'reason':refused['reason'],'option_removed':True,'question_count':0}
    return trial


def verify_commitments(snap):
    trial={}
    with session(snap,1674,3) as (db,s,agent):
        ids=['local_start_needed']
        args=dict(kind='reply',ids=['en-t5'],reply_fields=ids)
        message=visible(db,agent,args)
        trial['timing']=evidence_of(message,snap,ids)
        require(trial['timing']['evidence'][ids[0]]['guest_event_id']==
                history(1674)[2]['trip']['duration']['evidence'][-1]['source_id'],
                'Local day request lost its source')
    old=from_record(1674,13,'present')
    with session(snap,1674,13) as (db,s,agent):
        unchanged=visible(db,agent,old,'original')
        require(not desk(db,s)['tasks'],'Probe accidentally registered the omitted task')
        before=unchanged.payload['content']
    with session(snap,1674,13) as (db,s,agent):
        clauses=['我收到就加您','把 5 天的行程資料傳過去']
        work=[{'excerpt':clause,'channel':'external'} for clause in clauses]
        new={**old,'commitment':work[0],'other_commitments':work[1:]}
        message=visible(db,agent,new,'promises')
        db.expire_all()
        view=desk(db,s)
        tasks=view['tasks']
        require(len(tasks)==len(clauses) and {t['excerpt'] for t in tasks}==set(clauses) and
                all(t['source_id']==message.id and t['channel']=='external' and
                    t['status']=='pending' for t in tasks) and before==message.payload['content'],
                'Desk task missing, repeated, attached elsewhere or falsely started')
        trial['work']={'without_actions':0,'with_actions':len(tasks),'state':'pending',
                       'scope':'same_text_explicit_selection','clauses':clauses}
    return trial


def run(snapshot):
    before=runtime()
    require(snapshot['trial_only'] and
            digest({k:v for k,v in snapshot.items() if k!='digest'})==snapshot['digest'],
            'Incorrect offline candidate')
    result=dict(release=snapshot['digest'],runtime=before,source=hashed(Path(__file__)),
                developer_selected=True,provider_calls=0,customer_sends=0,
                source_hashes={str(n):hashed(fixture(n)) for n in ORIGINALS},
                sales=verify_sales(snapshot),products=verify_products(snapshot),
                travel=verify_commitments(snapshot),coverage=matrix(snapshot))
    require(runtime()==before,'Runtime changed mid-probe')
    return result


def main():
    os.environ['PAID_MODELS_ENABLED']='false'
    snapshot=prepare()
    output=save(snapshot)
    report=run(snapshot)
    path=output/('probe-'+report['source'][:12]+'.json')
    if path.exists():
        require(read(path)==report,'Inconsistent evidence on repeat run')
    else:
        write(path,report)
    print(path,len(report['coverage']['products']),report['coverage']['localized_fields'])


if __name__=='__main__':
    main()
