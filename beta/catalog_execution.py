"""Version-checked state changes. Reads run outside this transaction and are recorded centrally."""
from datetime import datetime, timezone
from sqlalchemy import select
from beta.catalog import PlanItem, TravelPlan
from beta.catalog_actions import CONTRACTS, PURE_READS, NeedReference, read_call
from beta.catalog_service import CatalogService
from beta.db import Job, Record, put, uid
from beta.business_clock import business_now
from beta.domain import Claim, CountRange, Evidence, TripNeeds
from beta.communication import CommunicationState, followup_block_reason


class SourceExcerptMismatch(ValueError):
    """A recoverable argument error, constructed only after source ownership checks."""
    def __init__(self, source):
        super().__init__('Source excerpt does not match')
        content=source.payload['content']
        self.tool_result={'status':'invalid_arguments','code':'source_excerpt_mismatch',
            'retryable':True,'state_changed':False,'source_id':source.id,
            'source_excerpt':content[:2000],'source_excerpt_truncated':len(content)>2000,
            'correction':'Use an exact span of this customer message, preserving its characters and line breaks. If another message supports the need, use that message ID; read_history can retrieve earlier statements. A matching quote verifies provenance, not whether your interpretation is correct.'}


class InvalidCustomerSource(ValueError):
    def __init__(self):
        super().__init__('Source must be a customer message in this conversation')
        # Identical result for nonexistent, foreign and assistant IDs. Never
        # disclose whether another conversation's record exists.
        self.tool_result={'status':'invalid_arguments','code':'invalid_customer_source',
            'reason':str(self),
            'retryable':True,'state_changed':False,
            'correction':'Copy a customer event_id from the supplied conversation or read_history. Do not invent an ID or use an assistant/tool record. No state was changed.'}


def recorded_need(trip, ref):
    value=getattr(TripNeeds.model_validate(trip.payload), ref['field'])
    return value.get(ref['topic'],Claim()) if ref['topic'] else value


def plan_need_changes(plan, trip):
    changes=[]
    for key, before in plan['constraints'].items():
        field, _, topic=key.partition(':')
        try:
            ref=NeedReference(field=field,topic=topic).model_dump()
        except ValueError:
            changes.append({'field':key,'status':'unmapped','saved':before})
            continue
        current=recorded_need(trip,ref).model_dump(mode='json')
        # Exact data comparison, not a judgment about whether an itinerary satisfies a preference.
        same=(type(before['value']) is type(current['value']) and before['value']==current['value']
              and before['state']==current['state'])
        changes.append({'field':key,'status':'unchanged' if same else 'changed',
                        'saved':before,'current':current})
    return changes


class CatalogExecutor:
    def __init__(self, db, session, snapshot, expected_revision):
        self.db, self.session, self.snapshot = db, session, snapshot
        self.expected_revision = expected_revision

    def execute(self, name, arguments, call_id, prepared_read=None):
        db, session = self.db, self.session
        db.refresh(session, with_for_update=True)
        if session.revision != self.expected_revision or session.payload.get('handoff'):
            return {'status':'not_applicable','reason':'conversation_superseded_or_handed_off'}
        previous = db.get(Record, call_id)
        if previous:
            if previous.kind != 'tool' or previous.owner != session.id or previous.payload['name'] != name or previous.payload['arguments'] != arguments:
                raise ValueError('Idempotency key conflict')
            return previous.payload['result']
        if name not in self.snapshot['config']['tools']:
            return {'status':'not_applicable','reason':'capability_disabled'}
        args = CONTRACTS[name][0].model_validate(arguments).model_dump()
        from beta.scoped_rules import permission_denied
        ids=args.get('ids',args.get('entity_ids',args.get('module_ids',[]))) or ([args['product_id']] if args.get('product_id') else [])
        if args.get('plan_id'):
            plan=db.get(Record,args['plan_id'])
            if not plan or plan.kind!='travel_plan' or plan.owner!=session.id:
                raise ValueError('Plan outside conversation or missing')
            ids=[*ids,*(item['module_id'] for item in plan.payload['items'])]
        if permission_denied(self.snapshot,name,ids,session.payload['mode']):
            result={'status':'not_applicable','reason':'tool_permission_denied'}
        elif name == 'read_history':
            from beta.context import read_history
            result=read_history(db,session.id,**args)
        elif name in PURE_READS:
            result = prepared_read if prepared_read is not None else read_call(self.snapshot, name, args, mode=session.payload['mode'])
        else:
            result = self._write(name, args)
        put(db, 'tool', {'name':name,'arguments':arguments,'result':result,'release_digest':self.snapshot['digest']},owner=session.id,id=call_id)
        return result

    def _write(self, name, args):
        db, session = self.db, self.session
        service = CatalogService(self.snapshot['catalog'],mode=session.payload['mode'])
        if name == 'update_trip':
            trip = db.scalar(select(Record).where(Record.id == session.payload['trip_id'], Record.kind == 'trip').with_for_update())
            if not trip: raise ValueError('Missing trip')
            source = db.get(Record, args['source_id'])
            if not source or source.kind != 'message' or source.owner != session.id or source.payload.get('role') != 'user':
                raise InvalidCustomerSource()
            if args['quote'] not in source.payload['content']: raise SourceExcerptMismatch(source)
            grouped = args['field'] in ('interests','concerns')
            if bool(args['topic']) != grouped: raise ValueError('Topic is only required for interests and concerns')
            value = args['date_choices'] if args.get('date_choices') is not None else args['value']
            if args['state'] == 'known':
                if args['field'] in ('party_size','duration'):
                    if isinstance(value,dict):
                        value = CountRange.model_validate(value).model_dump()
                    elif type(value) is not int or not 1 <= value <= 365:
                        raise ValueError('Known counts require an integer or explicit min/max bounds')
                if args['field'] == 'budget' and (not isinstance(value,dict) or set(value) != {'amount','currency','unit'}):
                    raise ValueError('Budget needs amount, currency and unit')
                if args['field'] == 'selected_route' and (value not in service.entities or service.entities[value]['kind'] != 'route'):
                    raise ValueError('Selected route must be a published route')
            old = trip.payload.get(args['field'], {})
            if grouped: old = old.get(args['topic'], {})
            for evidence in old.get('evidence', []):
                old_source = db.get(Record, evidence['source_id'])
                if old_source and old_source.created_at > source.created_at:
                    raise ValueError('Older evidence cannot overwrite newer needs')
            claim = Claim(value=value, state=args['state'], evidence=[Evidence(source_id=source.id,source_kind='customer_event',quote=args['quote'])],
                          updated_event_revision=session.revision).model_dump(mode='json')
            updated = {**trip.payload,args['field']:({**trip.payload.get(args['field'],{}),args['topic']:claim} if grouped else claim)}
            TripNeeds.model_validate(updated)
            put(db,'need_change',{'trip_id':trip.id,'field':args['field'],'topic':args['topic'],'before':old,'after':claim},owner=session.id)
            trip.payload=updated; trip.revision+=1
            return {'status':'success','claim':claim}
        if name == 'update_communication':
            source = db.get(Record, args['source_id'])
            if not source or source.kind != 'message' or source.owner != session.id or source.payload.get('role') != 'user':
                raise InvalidCustomerSource()
            if args['quote'] not in source.payload['content']:
                raise SourceExcerptMismatch(source)
            state = CommunicationState.model_validate(session.payload.get('communication', {})).model_dump(mode='json')
            old = state[args['field']]
            for evidence in old['evidence']:
                old_source = db.get(Record, evidence['source_id'])
                if old_source and old_source.created_at > source.created_at:
                    raise ValueError('Older evidence cannot overwrite newer communication state')
            claim = Claim(value=args['value'], state='known', evidence=[Evidence(source_id=source.id,
                source_kind='customer_event', quote=args['quote'])], updated_event_revision=session.revision).model_dump(mode='json')
            state[args['field']] = claim
            session.payload = {**session.payload, 'communication': state}
            put(db, 'communication_change', {'field':args['field'], 'before':old, 'after':claim}, owner=session.id)
            for pending in db.scalars(select(Job).where(Job.owner == session.id, Job.kind == 'followup',
                                                        Job.status.in_(['scheduled', 'queued', 'evaluation_pending']))):
                reason = followup_block_reason(session.payload, pending.payload['purpose'])
                if reason:
                    pending.status = 'cancelled'
                    pending.result = {'sent':False, 'reason':reason}
                    if (session.payload.get('followup') or {}).get('purpose') == pending.payload['purpose']:
                        session.payload = {**session.payload, 'followup':None}
            return {'status':'success', 'claim':claim}
        if name == 'present':
            introduction_limit=args.pop('introduction_limit',None)
            repeat_source=args.pop('repeat_source_id','');repeat_reason=args.pop('repeat_reason','')
            if repeat_source or repeat_reason:
                source=db.get(Record,repeat_source)
                if args['kind']!='introduction' or not repeat_reason.strip() or not source or source.kind!='message' or source.owner!=session.id or source.payload.get('role')!='user':
                    raise ValueError('Repeat requires a customer message in this conversation and a reason')
            result = service.present(**args)
            if args['kind']=='introduction' and result['status']=='success':
                previous=db.scalars(select(Record).where(Record.kind=='presentation',Record.owner==session.id)).all()
                matches=[r for r in previous if r.payload.get('kind')=='introduction'
                            and r.payload.get('package_id')==result['package_id']
                            and r.payload.get('package_version')==result['package_version']
                            and r.payload.get('repeat_source_id','')==repeat_source
                            and r.payload.get('release_id')==session.payload['release_id']]
                offset=max((r.payload.get('next_item_index',len(r.payload.get('items',[]))) for r in matches),default=0)
                total=len(result['items'])
                if offset>=total:return {'status':'success','kind':'introduction','already_presented':True,
                                         'complete':True,'items':[]}
                end=total if introduction_limit is None else min(total,offset+introduction_limit)
                result={**result,'items':result['items'][offset:end],'start_item_index':offset,
                        'next_item_index':end,'total_items':total,'complete':end==total}
                result={**result,'execution_state':'recorded_for_rehearsal',
                        'repeat_source_id':repeat_source,'repeat_reason':repeat_reason,
                        'delivery_confirmed':False}
            put(db,'presentation',{**result,'release_id':session.payload['release_id'],'source_revision':session.revision},owner=session.id)
            return result
        if name in ('revise_plan','check_plan'):
            trip=db.get(Record,session.payload['trip_id'])
            if not trip or trip.kind!='trip':raise ValueError('Missing trip')
            plan = db.get(Record,args['plan_id']) if args['plan_id'] else None
            if plan and (plan.kind != 'travel_plan' or plan.owner != session.id): raise ValueError('Plan outside conversation')
            if args['plan_id'] and not plan: raise ValueError('Unknown plan')
            if name == 'check_plan':
                if not plan: return {'status':'insufficient_data','missing':['plan']}
                result=service.check_plan(plan.payload,args['holiday_days'])
                changes=plan_need_changes(plan.payload,trip)
                return {**result,'customer_conditions':changes,
                        'needs_reassessment':any(c['status']!='unchanged' for c in changes),
                        'condition_coverage':'Only explicitly bound needs compared. Unchanged data does not verify itinerary suitability.'}
            if plan: db.refresh(plan,with_for_update=True)
            version = plan.payload['version'] if plan else 0
            if version != args['expected_version']: raise ValueError('Plan version changed')
            if (args['operation'] == 'create') != (plan is None): raise ValueError('Create requires a new plan; edits require an existing plan')
            for id in args['module_ids']:
                if id not in service.entities or service.entities[id]['kind'] != 'module': raise ValueError('Unknown approved module')
            items = list(plan.payload['items']) if plan else []
            replacement = [PlanItem(module_id=id).model_dump() for id in args['module_ids']]
            position = args['position']
            if args['operation'] == 'create': items = replacement
            elif args['operation'] == 'insert':
                if position > len(items): raise ValueError('Position beyond plan')
                items[position:position] = replacement
            elif args['operation'] in ('replace','remove'):
                if position >= len(items): raise ValueError('Position beyond plan')
                if args['operation'] == 'remove' and replacement: raise ValueError('Remove does not accept replacement modules')
                items[position:position+1] = replacement
            if not items: raise ValueError('Reference plan must contain at least one module')
            id = plan.id if plan else uid()
            assumptions = args['assumptions']
            if assumptions is None:
                assumptions = list(plan.payload['assumptions']) if plan else []
            constraints = dict(plan.payload['constraints']) if plan else {}
            for ref in args['bind_needs']:
                claim=recorded_need(trip,ref)
                key=ref['field']+(':'+ref['topic'] if ref['topic'] else '')
                if not claim.evidence:
                    return {'status':'insufficient_data','missing':['recorded_need:'+key]}
                for evidence in claim.evidence:
                    source=db.get(Record,evidence.source_id)
                    if (evidence.source_kind!='customer_event' or not source or source.kind!='message'
                            or source.owner!=session.id or source.payload.get('role')!='user'
                            or not evidence.quote or evidence.quote not in source.payload['content']):
                        raise ValueError('Plan needs require customer evidence from this conversation')
                constraints[key]=claim.model_dump(mode='json')
            unconfirmed = list(plan.payload['unconfirmed']) if plan else []
            unconfirmed = list(dict.fromkeys([*unconfirmed,'inventory and final price not confirmed']))
            value = TravelPlan(id=id,trip_id=session.payload['trip_id'],version=version+1,source_event_revision=session.revision,
                               items=items,constraints=constraints,assumptions=assumptions,
                               unconfirmed=unconfirmed).model_dump(mode='json')
            if plan:
                put(db,'plan_history',plan.payload,owner=session.id)
                plan.payload=value; plan.revision+=1
            else: put(db,'travel_plan',value,owner=session.id,id=id)
            return {'status':'success','plan':value}
        if name == 'schedule_followup':
            config = self.snapshot['config']
            mode = config['modes'][session.payload['mode']]
            if args['purpose']=='contact_invitation' and not mode['proactive_contact']:
                return {'status':'not_applicable','reason':'service_mode_disallows_proactive_contact'}
            reason = followup_block_reason(session.payload, args['purpose'])
            if reason: return {'status':'not_applicable','reason':reason}
            when = datetime.fromisoformat(args['due_at'])
            if when.tzinfo is None or when <= business_now(): raise ValueError('Future time with timezone required')
            if not config['policy']['daily_followups']: return {'status':'not_applicable','reason':'followup_disabled'}
            from beta.followups import followup_window
            window=followup_window(db,session,config['policy'],when)
            if not window['allowed']:
                return {'status':'not_applicable','reason':window['reason'],'window':window}
            if session.payload.get('followup',{} ) and session.payload['followup'].get('status')=='pending':
                return {'status':'not_applicable','reason':'followup_already_pending'}
            task={**args,'status':'pending','source_revision':session.revision,'rehearsal_only':True,'window':window}
            session.payload={**session.payload,'followup':task}
            db.add(Job(kind='followup',owner=session.id,status='evaluation_pending' if session.payload.get('evaluation') else 'scheduled',available_at=when.astimezone(timezone.utc),
                       dedup_key='followup:'+session.id+':'+str(session.revision),payload={'revision':session.revision,'purpose':args['purpose']}))
            return {'status':'success',**task}
        if name == 'handoff':
            session.payload={**session.payload,'handoff':args['reason'],'followup':None}
            return {'status':'success','rehearsal_only':True,'reason':args['reason']}
        if name == 'wait': return {'status':'success','wait':True,'reason':args['reason']}
        raise ValueError('Unknown action')
