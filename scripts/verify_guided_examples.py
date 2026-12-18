"""Exercise a frozen guided trial on synthetic guest events in an in-memory rehearsal.

No provider, persisted claim, outbound channel or edited snapshot. A visible
example is evidence of retrieval, never evidence of the quality of the reply.
"""
from copy import deepcopy
from datetime import datetime, timedelta
import json

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from beta.advisor_context import conversation_focus
from beta.business_clock import frozen_business_time
from beta.catalog_actions import CONTRACTS
from beta.catalog_execution import CatalogExecutor
from beta.catalog_runtime import system_text, update_method_scope
from beta.communication import invitation_context, invitation_permission
from beta.consultation import focus_questions, work_context
from beta.context import consultation_state, introduction_context
from beta.db import Base, Job, Record, put
from beta.domain import TripNeeds

AT = datetime.fromisoformat('2026-12-18T09:00:00+08:00')
CLAIMS = {
    'duration': ('在當地想玩七天。', dict(duration_details=dict(days=7,scope='local_itinerary'))),
    'party_size': ('我們有兩位。', dict(value=2)),
    'travel_party': ('我是獨旅。', dict(value='solo')),
    'destination': ('想去北京和上海。', dict(value='北京和上海')),
    'dates': ('預計2027年3月21日出發。', dict(topic='timing_1', date_choices=dict(
        meaning='departure', relation='approximate', alternatives=[dict(year=2027,month=3,day=21)]))),
    'budget': ('預算每位人民幣八千。', dict(value=dict(amount=8000,currency='CNY',unit='person'))),
    'origin': ('我們從高雄出發。', dict(value='高雄')),
    'service_mode': ('想自己一團。', dict(value='private')),
    'interests': ('我喜歡老城文化。', dict(topic='culture',value='老城文化')),
    'accessibility': ('家人不方便長時間行走。', dict(value='不方便長時間行走')),
    'concerns': ('住宿會不會離景區太遠？', dict(topic='lodging')),
    'decision_participants': ('我要拿給家人一起討論後再決定。', dict(value='家人')),
}


def _guest(db, session, text, at):
    g = put(db, 'message', dict(role='user',content=text,occurred_at=at.isoformat()),owner=session.id)
    job = Job(kind='reception', owner=session.id, dedup_key=g.id, status='running',
              payload=dict(revision=session.revision,message_id=g.id))
    db.add(job)
    db.flush()
    return g, job


def _snapshot_context(db, session, job, history, context, snapshot, timed):
    trip = db.get(Record,session.payload['trip_id'])
    context.update(consultation_state(trip.payload,session.payload.get('communication',{})))
    focus_questions(context['trip'],session.id)
    context.update(introduction_context(db,session.id))
    context.update(invitation_context(db,session.id))
    context.update(work_context(db,session))
    context.update(active_release_id=session.payload['release_id'],
                   conversation_focus=conversation_focus(history,timed=timed),
                   _invitation_permission=invitation_permission(db,session,snapshot['config'],job.id))
    return context


def _skill(example):
    if example.get('includes_invitation'):
        return 'contact'
    return {'scheduled':'reengagement','pricing':'pricing'}.get(example['occasion'],'consultation')


def _run(db, snapshot, release, example, row):
    mode, stage = example['mode'], example['occasion']
    english = mode=='en_advisor'
    lang = 'en' if english else 'zh'
    route = (example.get('product_ids') or [
        ('jiangnan-5d' if stage in ('quoted','quote_only') else 'en-b8') if english else
        ('au-cn-p11' if stage=='pending' else 'au-cn-b8')])[0]
    row.update(product_id=route,skill=_skill(example),actions=[],unknown_dimensions=[])
    timed = stage=='scheduled'
    fields = list(example.get('after_fields',[]))
    if example.get('includes_invitation') and not fields:
        fields.append('decision_participants')
    dims = example.get('after_dimensions',[])
    row['fields']=fields
    row['dimensions']=dims
    row['auto_expected']=bool(fields or dims)
    mode_cfg=snapshot['config']['modes'][mode]
    trip = put(db,'trip',TripNeeds(customer_id='example-check',discussing_routes=[route]).model_dump(mode='json'))
    session=put(db,'session',dict(release_id=release.id,trip_id=trip.id,mode=mode,market=example.get('market','')))
    context=dict(method_entity_ids=[],current_turn_actions=[],market=example.get('market',''),
                 retrieved_evidence={'release_digest':snapshot['digest'],'sources':[]})

    def act(name, args, *, active=False):
        key = 'op-'+str(len(row['actions']))
        result=executor.execute(name,args,key)
        status=result.get('status')
        operation=db.get(Record,key)
        entry={'action':name, 'status':status}
        if name=='present':
            entry['kind']=args['kind']
        if result.get('reason'):
            entry['reason']=result['reason']
        row['actions'].append(entry)
        if (not operation or not operation.payload.get('method_eligible')
                or name != 'quote' and status != 'success'):
            raise ValueError('Not eligible: '+str(entry))
        if active:
            props=CONTRACTS[name][0].model_json_schema()['properties']
            context['current_turn_actions'].append(dict(tool=name,arguments={
                k:v for k,v in args.items() if v in props.get(k,{}).get('enum',[])}))
            update_method_scope(context,name,args,result)
            if name=='load_skill':
                context['retrieved_evidence']['sources'].append(
                    dict(tool=name,arguments=args,result=result,requested_now=True))
        return result

    with frozen_business_time(AT):
        g,job = _guest(db,session,'Can we see this trip?' if english else '我想先看看行程，可以幫我確認住宿嗎？',AT)
        executor=CatalogExecutor(db,session,snapshot,session.revision,job.id)
        common=dict(ids=[route],display_language=lang)
        if stage in ('introduced','quoted','scheduled'):
            receipt=act('present',dict(kind='introduction',**common))
            if not receipt.get('complete'):
                raise ValueError('No completed introduction')
        if stage in ('quoted','quote_only'):
            ref='op-'+str(len(row['actions']))
            quote=act('quote',dict(product_id=route))
            row['quote_kind']=quote.get('quote_kind')
            act('present',dict(kind='reply',quote_source_id=ref,**common))
            if not introduction_context(db,session.id)['recent_quote_displays'][0]['has_price']:
                raise ValueError('No priced receipt')
        if stage=='local' and mode_cfg['proactive_contact']:
            channel=next(k for k,v in snapshot['config']['delivery_choices']['channels'].items() if mode in v['modes'])
            act('present',dict(kind='consultation',customer_message='我可以幫您整理行程。',invitation=channel,**common))
        if stage=='pending':
            act('update_trip',dict(field='concerns', topic='lodging',state='known',source_id=g.id,
                                   quote=g.payload['content'],request_review=True,concern_product=route))
        job.status='completed'
        db.flush()
    at=AT+timedelta(minutes=max(10,mode_cfg.get('contact_followup_minutes',0)+1))
    with frozen_business_time(at):
        if timed:
            job=Job(kind='followup',owner=session.id,dedup_key='timer-'+g.id,status='running',
                    payload=dict(revision=session.revision,purpose='value_followup'))
            db.add(job)
            db.flush()
        else:
            session.revision+=1
            words=[CLAIMS[f][0] for f in fields]
            if english and 'decision_participants' in fields:
                words[fields.index('decision_participants')]='I will discuss this with my family.'
            if mode=='au_chinese' and 'decision_participants' in fields:
                words[fields.index('decision_participants')]='我先跟家里人商量一下。'
            g,job=_guest(db,session,' '.join(words) or '我想再了解一下。',at)
        executor=CatalogExecutor(db,session,snapshot,session.revision,job.id)
        history=list(db.scalars(select(Record).where(Record.owner==session.id, Record.kind=='message')
                                .order_by(Record.created_at)))
        _snapshot_context(db,session,job,history,context,snapshot,timed)
        neutral=deepcopy(context)
        for field,quote in zip(fields,words if not timed else []):
            value=CLAIMS[field][1]
            if field=='decision_participants' and mode!='sales':
                value=dict(value='family' if english else '家里人')
            act('update_trip',dict(field=field,source_id=g.id,state='known',quote=quote,**value),active=True)
        if dims:
            result=act('read_catalog',dict(ids=[route],dimensions=dims),active=True)
            row['unknown_dimensions']=result['items'][0].get('unknown_dimensions',[])
        if stage=='pricing':
            result=act('quote',dict(product_id=route),active=True)
            row['quote_kind']=result.get('quote_kind')
        _snapshot_context(db,session,job,history,context,snapshot,timed)
        # Audit the serialized provider input. Compare both sides of the
        # demonstration to disambiguate lessons sharing one example sentence.
        def found(text,key):
            return json.dumps(example[key],ensure_ascii=False) in text
        def lesson(text):
            return found(text,'situation') and found(text,'help') and found(text,'contrast')
        auto=system_text(snapshot,mode,context)
        row['auto_visible']=lesson(auto)
        row['auto_invitation_script']=bool(example.get('includes_invitation') and found(auto,'sample'))
        loaded=act('load_skill',dict(name=row['skill']),active=True)
        row['method']=loaded.get('method_id')
        explicit=system_text(snapshot,mode,context)
        row['explicit_visible']=lesson(explicit) and found(explicit,'sample')
        # Withhold current-turn evidence, including the active skill request.
        # Keep all previous displays. A historical read alone never selects it.
        neutral['retrieved_evidence']=deepcopy(context['retrieved_evidence'])
        for previous in neutral['retrieved_evidence']['sources']:
            previous['requested_now']=False
        counter=system_text(snapshot,mode,neutral)
        row['negative_clear']=not lesson(counter)
        row['passed']=(row['auto_visible']==row['auto_expected'] and not row['auto_invitation_script']
                       and row['explicit_visible'] and row['negative_clear'])


def verify(snapshot, *, strict=True):
    """Check every example. Use strict=False for a diagnostic list including failures."""
    if not snapshot.get('trial_only') or not snapshot['config']['delivery_choices'].get('guided_delivery'):
        raise ValueError('Requires the frozen guided trial')
    engine=create_engine('sqlite:///:memory:')
    rows=[]
    try:
        Base.metadata.create_all(engine)
        with Session(engine,expire_on_commit=False) as db:
            release=put(db,'release',snapshot)
            db.commit()
            for index, example in enumerate(snapshot['config']['advisor_examples'],1):
                row=dict(index=index,mode=example['mode'],market=example.get('market',''),occasion=example['occasion'],
                         situation=example['situation'],passed=False)
                try:
                    _run(db,snapshot,release,example,row)
                except Exception as exc:
                    row['error']=type(exc).__name__+': '+str(exc)[:250]
                finally:
                    db.rollback()
                rows.append(row)
    finally:
        engine.dispose()
    failed=[r for r in rows if not r['passed']]
    if strict and (failed or not rows):
        raise ValueError('Unreachable or misplaced guided examples: '+json.dumps(failed,ensure_ascii=False))
    return rows
