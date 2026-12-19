"""Replay reviewed customer bubbles at their relative arrival times during real work.

Time with no eligible work is skipped. The session owns one worker slot. A new
customer event supersedes the old job immediately, even while the request is
still being billed. Superseded calls finish reading usage before reuse of the
slot. No old channel job, agent answer or future guest input is handed to Flash.
"""
import asyncio
from collections import Counter
from contextlib import aclosing, contextmanager
from threading import Event, RLock
from time import monotonic
from datetime import timedelta
from hashlib import sha256
import json
from zoneinfo import ZoneInfo

from sqlalchemy import select
from beta.business_clock import advancing_business_time, frozen_business_time
from beta.customer_events import receive_customer
from beta.db import Job, Record, put, uid
from beta.domain import Customer, TripNeeds
from beta.evaluation_background import collect_background, instant
from beta.evaluation_checkpoint import collect_turn, save
from beta.execution_guard import Superseded
from beta.providers import Provider, model_tls_context
from beta.reception_entry import entry_fields
from beta.replay_timing import timestamp
from beta.worker import _run_job


def arrivals(case, source):
    """Reject both omissions and extra messages before opening the first request."""
    if (case.get('held_out') is not False or case.get('group') != 'calibration'
            or case.get('privacy_review') != 'reviewed' or not source):
        raise ValueError('Only reviewed development histories')
    groups = []
    previous = None
    for index, entry in enumerate(source, 1):
        when = timestamp(entry['timestamp'])
        if (entry['index'] != index or not entry['input'] or previous and when < previous
                or entry['source_turn'] not in (len(groups), len(groups)+1) or not entry['source_turn']):
            raise ValueError('Invalid source order')
        if entry['source_turn'] > len(groups):
            groups.append([])
        groups[-1].append(entry)
        previous = when
    if (['\n'.join(e['input'] for e in g) for g in groups] != case['turns']
            or [g[-1]['timestamp'] for g in groups] != case['turn_times']):
        raise ValueError('Source differs from the reviewed customer tape')
    return [dict(e, part_index=j) for g in groups for j,e in enumerate(g, 1)]


class MeteredReplay(Provider):
    """A superseded request must consume its usage receipt, never its answer."""

    def __init__(self, profile, observe, interrupted):
        super().__init__(profile, request_observer=observe)
        self.interrupted = interrupted

    async def stream(self, *args, **kwargs):
        if self.interrupted.is_set():
            raise Superseded()
        async with aclosing(super().stream(*args, **kwargs)) as events:
            async for event in events:
                if not self.interrupted.is_set():
                    yield event
        if self.interrupted.is_set():
            raise Superseded()


def record_bubble(rows, case, item, result):
    number = item['source_turn']
    result.update(source_turn=number, part_index=item['part_index'],
                  business_time=item['timestamp'], arrival_mode='timed')
    parts, earlier = [], []
    if item['part_index'] > 1:
        # There must be no hidden background delivery between two parts.
        if not rows or rows[-1].get('source_turn') != number:
            raise ValueError('Intervening background event must be reported independently')
        last = rows.pop()
        earlier = last.pop('interrupted', [])
        parts = last.pop('parts')
        last['input'] = parts[-1]['text']
        earlier.append(last)
    parts.append(dict(text=item['input'], at=item['timestamp']))
    result.update(input='\n'.join(p['text'] for p in parts), parts=parts, interrupted=earlier)
    if not case['turns'][number-1].startswith(result['input']):
        raise ValueError('Invalid reconstructed prefix')
    rows.append(result)


def trace_write(file, data):
    tmp = file.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding='utf8')
    tmp.replace(file)


def new_session(db, case, release_id, label):
    release=db.get(Record,release_id)
    if not release or release.kind!='release' or not release.payload['trial_only']:
        raise ValueError('Trial-only release required')
    entry=entry_fields(release.payload, case['mode'], case.get('simulation_market') or '',
                       case.get('simulation_entry_id',''))
    owner='evaluation:'+label
    customer=put(db,'customer',Customer().model_dump(mode='json'),owner=owner)
    trip=put(db,'trip',TripNeeds(customer_id=customer.id).model_dump(mode='json'))
    session=put(db,'session',dict(release_id=release_id,trip_id=trip.id,mode=case['mode'],
                                  evaluation=label,case_id=case['id'],**entry),owner=owner)
    parent=Job(kind='evaluation',status='running',dedup_key=uid(),owner=session.id,
               payload={'release_id':release_id})
    db.add(parent)
    db.flush()
    key=uid()
    save(db,key,parent.id,session_id=session.id,dialogue=[],pending=None)
    return session.id,parent.id,key


def enqueue(db,sid,item):
    session=db.get(Record,sid)
    if not session.payload.get('evaluation'):
        raise ValueError('Isolated evaluation required')
    message=receive_customer(db,session,item['input'],item['timestamp'])
    # As in the actual inbound API, a handoff persists; queued messages
    # are invalidated even when their owner has yet to start processing.
    job=Job(kind='reception',owner=sid,dedup_key=f"turn:{sid}:{item['index']}",
            status='queued',payload=dict(revision=session.revision,message_id=message.id))
    if session.payload.get('handoff'):
        job.status='completed'
        job.result=dict(sent=False,held_for_advisor=True,reason='human_control',action='awaiting_human')
    db.add(job)
    db.flush()
    return job.id


def next_background(db, sid, now, cutoff, end):
    candidates=[]
    for j in db.scalars(select(Job).where(Job.owner==sid,Job.status=='evaluation_pending',
                                         Job.kind.in_(['summary','followup']))):
        due=now if j.kind=='summary' else max(now,instant(j.available_at))
        # A guest always takes precedence on a tie.
        if due<=end and (not cutoff or due<cutoff):
            candidates.append((due,j.id))
    return min(candidates) if candidates else None


async def replay(sessions, target, manifest, case, source, *, make_provider=MeteredReplay,
                 background_lock=None, continue_failed=False, recover_connection=False):
    sequence=arrivals(case,source)
    if make_provider is MeteredReplay:
        # Trust-store setup precedes the simulation and any billing.
        await asyncio.to_thread(model_tls_context)
    label=f"{case['source_conversation_id']}-B-1"
    output=target/(label+'.json')
    folder=target/'requests'/label
    if recover_connection and not continue_failed:
        raise ValueError('Explicit offline continuation required')
    if continue_failed:
        previous=output.read_bytes()
        saved=json.loads(previous)
        if (saved['label']!=label or saved['case']!=case or saved['model_spec']!=manifest['model_spec']
                or saved['digest']!=manifest['digest'] or saved.get('pending') or saved.get('tail')
                or not saved.get('failure') or not saved.get('failed_jobs')):
            raise ValueError('No closed failure from this version to continue')
        sid,parent,key=saved['session_id'],saved['parent_id'],saved['checkpoint_id']
    else:
        if output.exists():
            raise ValueError('Do not replay an existing case')
        folder.mkdir(parents=True,exist_ok=False)
    with sessions.begin() as db:
        if not continue_failed:
            sid,parent,key=new_session(db,case,manifest['release_id'],label)
        snapshot=db.get(Record,manifest['release_id']).payload
        if (manifest['digest']!=snapshot['digest'] or case not in manifest['cases']
                or not snapshot.get('trial_only')):
            raise ValueError('Frozen case or configuration differs')
    policy=snapshot['config']['policy']
    zone=ZoneInfo(policy['timezone'])
    end=timestamp(sequence[-1]['timestamp'])+timedelta(days=policy['followup_horizon_days'])
    rows=[]
    data=dict(label=label,case=case,session_id=sid,parent_id=parent,checkpoint_id=key,
              model_spec=manifest['model_spec'],digest=manifest['digest'],dialogue=rows,
              arrival_mode='timed',arrival_log=[],failed_jobs=[],quality_verdict='not_reviewed')
    index=0
    clocks=[timestamp(i['timestamp']) for i in sequence]
    now=clocks[0]
    queue=[]
    starts=Counter()
    requests=0
    if continue_failed:
        # Keep failed jobs, original tape and every cost. Connection recovery
        # is an explicit new attempt in a trial, never a first-pass success.
        data=saved
        rows=data['dialogue']
        index=len(data['arrival_log'])
        delivered=[r for t in rows if 'input' in t for r in [*t.get('interrupted',[]),t]]
        last=delivered[-1]
        if (index>len(sequence) or len(delivered)!=index or rows[-1] is not last
                or last['job_status']!='failed' or last['job_id']!=data['failed_jobs'][-1]['id']):
            raise ValueError('No matching failed turn')
        if recover_connection:
            # The failed job must be untouched. An earlier bubble may have
            # been superseded. Keep its records and never execute it again.
            prior_parts=last.get('interrupted',[])
            count=last['part_index']
            if not 1<=count<=index or len(prior_parts)!=count-1:
                raise ValueError('Unexpected number of interrupted jobs')
            if (last.get('parts')!=[dict(text=e['input'],at=e['timestamp']) for e in sequence[index-count:index]]
                    or last['input']!='\n'.join(e['input'] for e in sequence[index-count:index])
                    or any(r['job_status']!='cancelled' or r.get('output') or r.get('terminal_action')
                           or r['job_id']!=log['job_id'] or r['source_turn']!=last['source_turn']
                           or r['part_index']!=i or r['input']!=event['input']
                           for i,(r,log,event) in enumerate(zip(prior_parts,
                                 data['arrival_log'][index-count:index-1],sequence[index-count:index-1]),1))):
                raise ValueError('Changed or delivered prior bubble')
            if ((last['error'].partition(':')[0] not in ('ConnectError','ConnectTimeout')
                 and last['error']!='RemoteProtocolError: Server disconnected without sending a response.')
                    or last.get('output') or last.get('terminal_action')
                    or last.get('metrics',{}).get('draft','').strip()
                    or data['arrival_log'][-1].get('failed_job_id')
                    or any(x['name'] not in ('read_catalog','search_catalog')
                           for x in last.get('tool_evidence',()))):
                raise ValueError('Only untouched, read-only connection failures are recoverable')
        elif index==len(sequence) or last['error']!='ModelUnavailable: Invalid tool envelope in message stream':
            raise ValueError('Only a settled malformed tool response with more guest events is resumable')
        now=timestamp(last['finished'])
        if index<len(sequence) and clocks[index]<=now:
            raise ValueError('Unprocessed overlapping arrivals')
        paths=sorted(folder.glob('*.json'))
        requests=len(paths)
        if [f.name for f in paths]!=[f'{i:03d}.json' for i in range(1,requests+1)]:
            raise ValueError('Request archive gap')
        with sessions.begin() as db:
            owner=db.get(Record,sid)
            parent_job=db.get(Job,parent)
            failed=db.get(Job,last['job_id'])
            observed=[(m.payload['content'],m.payload['occurred_at']) for m in db.scalars(
                select(Record).where(Record.kind=='message',Record.owner==sid)
                .order_by(Record.created_at,Record.id)) if m.payload['role']=='user']
            if (owner.payload.get('evaluation')!=label or owner.payload['release_id']!=manifest['release_id']
                    or parent_job.owner!=sid or parent_job.status!='paused' or parent_job.kind!='evaluation'
                    or failed.owner!=sid or failed.status!='failed' or failed.error!=last['error']
                    or db.get(Record,key).payload.get('dialogue')!=rows
                    or observed!=[(i['input'],i['timestamp']) for i in sequence[:index]]):
                raise ValueError('Previous run has changed')
            if recover_connection:
                # A new job for the exact same inbound event. Preserve both task IDs.
                guest=db.get(Record,failed.payload['message_id'])
                if (failed.kind!='reception' or failed.owner!=sid or guest.owner!=sid
                        or failed.payload['revision']!=owner.revision or guest.payload.get('revision')!=owner.revision
                        or owner.payload.get('handoff') or failed.result!=last['metrics']
                        or data['arrival_log'][-1]['job_id']!=failed.id
                        or collect_turn(db,failed.id,sid,last['input'])['tool_evidence']!=last['tool_evidence']):
                    raise ValueError('Guest or failed attempt changed')
                for rec in db.scalars(select(Record).where(Record.owner==sid)):
                    if rec.kind=='tool' and rec.id.startswith(failed.id+':'):
                        if rec.payload.get('name') not in ('read_catalog','search_catalog'):
                            raise ValueError('Prior tool effect')
                    if (rec.kind not in ('model_call','tool') and
                            (rec.payload.get('job_id')==failed.id or
                             (rec.kind in ('presentation','contact_invitation') and
                              rec.payload.get('source_revision')==owner.revision))):
                        raise ValueError('Prior delivery or state change')
                for earlier in prior_parts:
                    prior=db.get(Job,earlier['job_id'])
                    if (not prior or prior.kind!='reception' or prior.owner!=sid
                            or prior.status!='cancelled' or prior.payload['revision']>=owner.revision):
                        raise ValueError('Invalid superseded bubble')
                retry=Job(kind='reception',owner=sid,dedup_key='reconnect:'+failed.id,
                          status='queued',payload=dict(failed.payload))
                db.add(retry)
                db.flush()
                rows.pop()
                if prior_parts:
                    # Restore the prefix for append_bubble. Only the latest
                    # failed event is queued. Its guest and earlier tool effects
                    # are already present in the unchanged trial database.
                    rows.append(dict(prior_parts[-1], interrupted=prior_parts[:-1],
                                     parts=last['parts'][:-1]))
                data['arrival_log'][-1].update(job_id=retry.id,failed_job_id=failed.id)
                queue.append((retry.id,sequence[index-1]))
            digest=sha256(previous).hexdigest()
            backup=target/(label+'.paused-'+str(index))
            if backup.exists() and backup.read_bytes()!=previous:
                raise ValueError('Different saved failure')
            if not backup.exists():
                backup.write_bytes(previous)
            data.setdefault('continuations',[]).append(dict(sha256=digest,after=index,
                previous_requests=requests,failure=data.pop('failure')))
            parent_job.status='running'
    tail_start=None
    ongoing=None
    lock=background_lock or asyncio.Lock()
    # The incoming API and the worker run independently. A synchronous
    # provider setup or context build must not stall the next guest event.
    # Serialize this guest's short DB transactions only. SQLite cannot
    # otherwise implement PostgreSQL's SELECT FOR UPDATE on the session.
    write_guard=RLock()

    @contextmanager
    def worker_session():
        with write_guard, sessions() as db:
            yield db
    try:
        while True:
            # No active worker: index points at the earliest future bubble.
            when=clocks[index] if index<len(sequence) else None
            if not queue and when is None and tail_start is None:
                tail_start=len(rows)
            with sessions() as db:
                timer=None if queue else next_background(db,sid,now,when,end)
            if not queue and not timer:
                if when is None:
                    break
                now=max(now,when)
            def receive_due(wall, interrupted=None):
                nonlocal index
                while index<len(sequence) and clocks[index]<=wall:
                    item=sequence[index]
                    enqueuing=monotonic()
                    with write_guard, frozen_business_time(clocks[index]), sessions.begin() as db:
                        identifier=enqueue(db,sid,item)
                        old=(db.get(Job,job_id) if interrupted is not None else None)
                        if old and old.status=='cancelled':
                            interrupted.set()
                        data['arrival_log'].append(dict(index=index+1,job_id=identifier,
                            recorded_at=item['timestamp'],lag_s=(wall-clocks[index]).total_seconds(),
                            superseded=job_id if old and old.status=='cancelled' else None))
                    data['arrival_log'][-1]['commit_s']=monotonic()-enqueuing
                    queue.append((identifier,item))
                    index+=1
            receive_due(now)
            item=None
            if queue:
                job_id,item=queue.pop(0)
                event=None
            else:
                now,job_id=timer
            started=now.astimezone(zone)
            with sessions.begin() as db:
                job=db.get(Job,job_id)
                execute=job.status in ('queued','evaluation_pending')
                if execute:
                    job.status='running'
                if not item:
                    event=dict(origin='lifecycle_background',kind=job.kind,purpose=job.payload.get('purpose'))
                data['pending']=dict(job_id=job_id,stage=job.kind,turn=item['source_turn'] if item else None)
                save(db,key,parent,pending=data['pending'])
            trace_write(output,data)
            stopped=Event()
            def observer(body):
                nonlocal requests
                requests+=1
                starts[job_id]+=1
                trace_write(folder/f'{requests:03d}.json',dict(case=label,turn=data['pending']['turn'],
                    part=item['part_index'] if item else None,job=job_id,body=body,
                    body_sha256=sha256(json.dumps(body,ensure_ascii=False,sort_keys=True).encode()).hexdigest()))
            def process():
                with advancing_business_time(started):
                    provider=lambda profile:make_provider(profile,observer,stopped)
                    asyncio.run(_run_job(worker_session,job_id,provider))
            async def run_job():
                if item:
                    await asyncio.to_thread(process)
                else:
                    async with lock:
                        if not stopped.is_set():
                            await asyncio.to_thread(process)
            if execute:
                start=asyncio.get_running_loop().time()
                ongoing=asyncio.create_task(run_job())
                while not ongoing.done():
                    delay=(clocks[index]-started).total_seconds() if index<len(sequence) else None
                    timeout=None if delay is None else max(0,start+delay-asyncio.get_running_loop().time())
                    await asyncio.wait({ongoing},timeout=timeout)
                    now=started+timedelta(seconds=asyncio.get_running_loop().time()-start)
                    if not ongoing.done():
                        receive_due(now,stopped)
                await ongoing
                ongoing=None
            with sessions.begin() as db:
                job=db.get(Job,job_id)
                if item:
                    result=collect_turn(db,job_id,sid,item['input'])
                    result.update(queue_seconds=(started-timestamp(item['timestamp'])).total_seconds(),
                                  requests=starts[job_id],started=started.isoformat(),finished=now.isoformat())
                    record_bubble(rows,case,item,result)
                else:
                    result=collect_background(db,job_id,sid,event,started.isoformat())
                    rows.append(result)
                save(db,key,parent,pending=None,dialogue=rows)
                data.pop('pending')
                data['spent_and_reserved_cny']=db.get(Record,'model-budget').payload['reserved_cny']
                outcome=job.status
                # Keep the customer's next message after a declined draft. Do
                # not treat provider, payment, or infrastructure errors as such.
                declined = outcome=='failed' and job.error in {
                    'ValueError: Scheduled service requires a reviewed action or explicit wait',
                    'ValueError: Scheduled invitation requires an explicit offer or wait decision'}
                if outcome=='failed':
                    data['failed_jobs'].append(dict(id=job_id,kind=job.kind,error=job.error))
            trace_write(output,data)
            print(label,item['index'] if item else event['kind'],outcome,starts[job_id],
                  round(data['spent_and_reserved_cny'],4),flush=True)
            if not declined and outcome not in ('completed','cancelled','evaluation_pending'):
                raise ValueError('Unfinished job: '+job_id+' '+outcome)
            if sum(starts.values())>500 or len(rows)>256:
                raise ValueError('Evaluation limit reached')
        with sessions.begin() as db:
            session=db.get(Record,sid)
            timeline=list(db.scalars(select(Record).where(Record.kind=='message', Record.owner==sid)
                                      .order_by(Record.created_at,Record.id)))
            if ([(m.payload['content'],m.payload['occurred_at']) for m in timeline if m.payload['role']=='user']
                    != [(i['input'],i['timestamp']) for i in sequence]
                    or [t['input'] for t in rows if 'input' in t]!=case['turns']):
                raise ValueError('History lost or duplicated')
            jobs=list(db.scalars(select(Job).where(Job.owner==sid,Job.kind=='followup')))
            pending=[j for j in jobs if j.status=='evaluation_pending']
            if any(instant(j.available_at)<=end for j in pending):
                raise ValueError('Due follow-up outstanding')
            if db.scalar(select(Job).where(Job.owner==sid,Job.kind!='evaluation',Job.status.in_(['queued','running']))):
                raise ValueError('Active child at completion')
            data['tail']=dict(through=end.isoformat(),events=len(rows)-tail_start,outside_window=len(pending),
                              jobs=[dict(id=j.id,status=j.status,reason=(j.result or {}).get('reason'),
                                         action=(j.result or {}).get('action')) for j in jobs])
            data['customer_tape_complete']=True
            db.get(Job,parent).status='failed' if data['failed_jobs'] else 'completed'
            save(db,key,parent,dialogue=rows,pending=None)
        trace_write(output,data)
        return data
    except Exception as exc:
        if ongoing is not None:
            await asyncio.gather(ongoing,return_exceptions=True)
        data['failure']=type(exc).__name__+': '+str(exc)[:140]
        with sessions.begin() as db:
            db.get(Job,parent).status='paused'
        trace_write(output,data)
        raise
