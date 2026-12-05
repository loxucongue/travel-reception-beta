"""Recorded invitation actions. The Agent chooses meaning, timing and wording."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from beta.db import Job, Record, put
from beta.communication import followup_block_reason


class ContactOffer(BaseModel):
    model_config = ConfigDict(extra='forbid')
    customer_message: str = Field(min_length=1, description='Complete final reply, answering the current question and including your voluntary invitation. The tool completes the turn with this exact text.')
    invitation_quote: str = Field(min_length=1, description='Exact contiguous invitation span in customer_message; records what was actually offered, without interpreting words in code.')
    basis: Literal['proactive', 'customer_requested'] = 'proactive'
    customer_source_id: str = Field('', description='For customer_requested, the current customer message actively reopening/accepting contact. A new product question alone is not renewed consent.')
    customer_quote: str = ''

    @model_validator(mode='after')
    def correspondence(self):
        if not self.customer_message.strip() or not self.invitation_quote.strip() or self.invitation_quote not in self.customer_message:
            raise ValueError('Invitation must quote a nonempty exact span of the complete reply')
        if self.basis == 'customer_requested' and not (self.customer_source_id and self.customer_quote.strip()):
            raise ValueError('Customer-requested contact needs a customer event and exact quotation')
        if self.basis == 'proactive' and (self.customer_source_id or self.customer_quote):
            raise ValueError('Use customer_requested when citing customer permission')
        return self


def recorded_offers(db, session_id):
    return list(db.scalars(select(Record).where(Record.kind=='contact_offer', Record.owner==session_id)
        .order_by(Record.created_at.desc(),Record.id.desc()).limit(30)))


def offer_context(db, session_id):
    records=recorded_offers(db,session_id)
    return {'offers':[{'id':r.id,'message_id':r.payload['message_id'],'invitation_quote':r.payload['invitation_quote'],
                      'basis':r.payload['basis'],'created_at':r.created_at.isoformat()} for r in records],
            'scope':'Completed AI invitation actions in this rehearsal, not verified external delivery or customer consent. Absence of a record does not prove no earlier advisor/history invitation; consult the actual dialogue. Use the active method to decide the next action.'}


def prepare_offer(db, session, snapshot, args, origin):
    if (not origin or origin.owner!=session.id or origin.status!='running'
            or origin.kind not in ('reception','evaluation_turn','followup')
            or origin.payload.get('revision')!=session.revision):
        return {'status':'not_applicable','reason':'requires_current_reception_turn'}
    prior=recorded_offers(db,session.id)
    if args['basis']=='proactive':
        if not snapshot['config']['modes'][session.payload['mode']]['proactive_contact']:
            return {'status':'not_applicable','reason':'service_mode_disallows_proactive_contact'}
        reason=followup_block_reason(session.payload,'contact_invitation',snapshot['config']['policy'])
        if reason:return {'status':'not_applicable','reason':reason}
        if prior:
            return {'status':'not_applicable','reason':'invitation_already_recorded',
                    'previous_invitation':prior[0].payload['invitation_quote'],
                    'next':'Continue answering here. If the customer actively reopens contact, cite that new event with customer_requested; do not repeat an unanswered invitation.'}
    else:
        # Provenance and recency, never a keyword/semantic consent classifier.
        source=db.get(Record,args['customer_source_id'])
        if not source or source.kind!='message' or source.owner!=session.id or source.payload.get('role')!='user':
            raise ValueError('Contact request must cite a customer message in this conversation')
        if args['customer_quote'] not in source.payload['content']:
            raise ValueError('Contact request quote must be an exact customer-message span')
        if prior and source.created_at<=prior[0].created_at:
            return {'status':'not_applicable','reason':'request_precedes_last_invitation'}
        for claim in session.payload.get('communication',{}).values():
            for evidence in claim.get('evidence',[]):
                event=db.get(Record,evidence.get('source_id'))
                if event and event.created_at>source.created_at:
                    return {'status':'not_applicable','reason':'newer_communication_preference_exists'}
    return {'status':'success','action':'offer_contact',**args,
            'completion':'Complete this turn with customer_message and record its invitation atomically; no external send.'}


def complete_offer(db, session, reply, result, job):
    """Called only inside the final reply transaction after the revision guard."""
    record=put(db,'contact_offer',{'message_id':reply.id,'job_id':job.id,'release_id':session.payload['release_id'],
        'source_revision':session.revision,'basis':result['basis'],'invitation_quote':result['invitation_quote'],
        'customer_source_id':result['customer_source_id'],'customer_quote':result['customer_quote'],
        'execution_state':'recorded_for_rehearsal','external_delivery_confirmed':False},owner=session.id)
    from beta.followup_schedule import cancel
    tasks=db.scalars(select(Job).where(Job.owner==session.id,Job.kind=='followup',
        Job.status.in_(['waiting_response','scheduled','queued','evaluation_pending'])))
    for task in tasks:
        if task.payload.get('purpose')=='contact_invitation':
            cancel(db,task,'contact_invitation_completed_in_reply')
    return record
