"""Sourced communication state; interpretation is provided by the main Agent."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from beta.domain import Claim


class CommunicationUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    field: Literal['external_consent','channel_preference', 'contact_status', 'proactive_permission']
    value: Literal['current_platform','alternate_channel','undecided',
                   'not_provided','provided','customer_reports_added','unusable','allowed','declined'] = Field(
        description='channel_preference: current_platform, alternate_channel, undecided; '
                    'contact_status: not_provided, provided (guest shares contact details; receipt only), '
                    'customer_reports_added (guest explicitly reports an already completed connection; '
                    'permission, a handle or a phone number alone do not establish this), unusable; '
                    'external_consent (permission to add/contact elsewhere) and proactive_permission: allowed, declined, undecided')
    source_id: str
    quote: str = Field(min_length=1,description='Exact guest words expressing this communication choice or action. For channel_preference quote the channel choice itself. Party size, price requests and travel needs alone supply no such evidence.')

    @model_validator(mode='after')
    def valid_value(self):
        allowed = {
            'channel_preference': {'current_platform', 'alternate_channel', 'undecided'},
            'contact_status': {'not_provided', 'provided', 'customer_reports_added', 'unusable'},
            'external_consent': {'allowed','declined','undecided'},
            'proactive_permission': {'allowed', 'declined', 'undecided'},
        }
        if self.value not in allowed[self.field]:
            raise ValueError(f'For {self.field}, value must be one of: '+', '.join(sorted(allowed[self.field])))
        return self


class CommunicationState(BaseModel):
    model_config = ConfigDict(extra='forbid')
    channel_preference: Claim = Field(default_factory=Claim)
    contact_status: Claim = Field(default_factory=Claim)
    external_consent: Claim = Field(default_factory=Claim)
    proactive_permission: Claim = Field(default_factory=Claim)


def followup_block_reason(payload, purpose, policy=None):
    state = CommunicationState.model_validate(payload.get('communication', {}))
    def known(claim, values):
        return claim.state == 'known' and claim.value in values
    if known(state.proactive_permission, {'declined'}):
        return 'customer_declined_proactive_contact'
    verification = payload.get('verified_contact',{}).get('status')
    if verification=='added' and (policy or {}).get('stop_followups_after_contact_added',False):
        return 'advisor_confirmed_external_contact_added'
    if purpose == 'contact_invitation':
        if verification in ('valid','added'):
            return 'contact_verified'
        if payload.get('unreviewed_images'):
            return 'attachment_pending_review'
        if known(state.external_consent, {'declined'}):
            return 'customer_declined_external_contact'
        if known(state.channel_preference, {'current_platform'}):
            return 'customer_prefers_current_platform'
        if (known(state.contact_status, {'provided', 'customer_reports_added'}) and
                not (verification=='invalid' and state.contact_status.evidence and state.contact_status.evidence[-1].source_id==payload['verified_contact'].get('source_id'))):
            return 'contact_already_provided'
    if (policy or {}).get('stop_followups_after_contact_added',False) and known(state.contact_status, {'customer_reports_added'}):
        return 'customer_reports_external_contact_added'
    return None


def invitation_block_reason(payload, config):
    if not config['modes'][payload['mode']]['proactive_contact']:
        return 'external_contact_invitation_disabled'
    return followup_block_reason(payload,'contact_invitation',config['policy'])


def quote_contact_at(payload, config):
    """First eligible time tied to an actual, priced rehearsal display."""
    from datetime import datetime, timedelta
    delay = config['modes'][payload['mode']].get('contact_followup_minutes')
    card = payload.get('latest_priced_display')
    if delay and card and card['release_id'] == payload['release_id']:
        return datetime.fromisoformat(card['at']) + timedelta(minutes=delay)


def invitation_recorded(db, session):
    from beta.db import Record
    from sqlalchemy import select
    return db.scalar(select(Record.id).where(
        Record.kind=='contact_invitation',Record.owner==session.id).limit(1)) is not None


def invitation_permission(db, session, config, job_id, *, with_quote=False):
    """Apply the same policy to the tool, combined replies and the decision context."""
    from beta.business_clock import business_now
    from beta.db import Job
    data = session.payload
    reason = invitation_block_reason(data, config)
    if reason:
        return {'blocked':reason}
    job = db.get(Job, job_id) if job_id else None
    if job and job.owner == session.id and job.kind == 'followup' and job.payload.get('opportunity'):
        if job.payload['opportunity']['stage'] == 'topic':
            return {'blocked':'topic_review_only',
                    'service':'Only offer useful new information on this platform or wait.'}
        if invitation_recorded(db, session):
            return {'blocked':'invitation_already_displayed'}
    if not config['modes'][data['mode']].get('contact_followup_minutes'):
        return {}
    earliest = quote_contact_at(data, config)
    if not with_quote and (not earliest or business_now() >= earliest):
        return {}
    # Only permission sourced from this inbound message can turn this into a
    # requested channel exchange. A timer cannot borrow a previous request.
    if (job and job.owner == session.id and job.kind in ('reception','evaluation_turn')
            and job.payload.get('revision') == session.revision
            and not job.payload.get('trigger') and job.payload.get('message_id')):
        for field, value in [('channel_preference','alternate_channel'),('external_consent','allowed')]:
            claim = data.get('communication', {}).get(field, {})
            if (claim.get('value') == value and claim.get('state') == 'known'
                    and claim.get('updated_event_revision') == session.revision
                    and any(e.get('source_id') == job.payload['message_id']
                            and e.get('source_kind') == 'customer_event' for e in claim.get('evidence', []))):
                return {}
    return {'blocked':'quote_contact_delay',
            **({'eligible_after':earliest.isoformat()} if earliest and not with_quote else {}),
            'service':'Keep helping here or wait. Only a current guest request for another channel '
                      'can be handled now. Record that request with update_communication first.'}


def first_invitation_error(db, session, config, job_id, *, with_quote=False):
    """A voluntary first request is exclusive across all presentation formats."""
    reason=invitation_permission(db,session,config,job_id,with_quote=with_quote).get('blocked')
    if not reason and invitation_recorded(db, session):
        reason='first_invitation_already_recorded'
    if reason:
        return {'status':'not_applicable','reason':reason,
                'correction':'Nothing displayed. Retry the answer without invitation.'}
    return None


def present_invitation(db, session, snapshot, text, job_id, *, source_receipt=None,
                       discussed_route_ids=(),choice=None):
    """Commit one reply with the invitation and optional fact receipt together."""
    from beta.db import put
    if snapshot['config'].get('delivery_choices'):
        # No implicit invitation receipt, even if a consumer calls this boundary
        # without going through present. The authored answer remains untouched.
        from beta.advisor_delivery import contact_question
        from beta.locale_resources import available
        delivery=snapshot['config']['delivery_choices']
        channel=delivery['channels'].get((choice or {}).get('option'))
        locale=(choice or {}).get('locale')
        language='zh' if locale in ('zh_hant','zh_hans') else locale
        product=(source_receipt or {}).get('product_id')
        if not (channel and session.payload['mode'] in channel['modes']
                and channel['name']==choice.get('channel')
                and available(snapshot['config'],language,session.payload['mode'],session.payload.get('market',''),
                              [product] if product else discussed_route_ids)
                and (question:=contact_question(channel,locale,snapshot['config']))):
            return {'status':'not_applicable','reason':'contact_question_unverified'}
        if delivery.get('single_delivery'):
            error=first_invitation_error(db,session,snapshot['config'],job_id)
            if error:
                return error
            # An advisor-authored question is evidence within the submitted message.
            # Only a named, reviewed service offer can ask the renderer to add text.
            if choice.get('owner')=='advisor':
                excerpt=choice.get('question')
                if (not isinstance(excerpt,str) or not excerpt.strip() or text.count(excerpt)!=1
                        or choice.get('offer')):
                    return dict(status='invalid_arguments',reason='invalid_contact_excerpt',
                                displayed=False,state_changed=False,retryable=True,
                                correction='Nothing shown. Write one complete request in customer_message. '
                                           'Copy its one exact excerpt into invitation.excerpt, or omit the invitation.')
            elif choice.get('owner')=='reviewed':
                offer=delivery.get('short_replies',{}).get(choice.get('offer'))
                if (not offer or offer.get('topic') or offer['text'].get(locale)!=text
                        or choice.get('question')!=question or question in text):
                    return dict(status='not_applicable',reason='unverified_contact_offer',displayed=False)
                text += '\n'+question
            else:
                return dict(status='not_applicable',reason='contact_author_required',displayed=False)
        else:
            if question!=choice.get('question'):
                return {'status':'not_applicable','reason':'contact_question_unverified'}
            text += '\n'+question
    permission=invitation_permission(db,session,snapshot['config'],job_id)
    if permission:
        return {'status':'not_applicable','reason':permission['blocked'], **permission}
    from beta.db import Record
    from sqlalchemy import select
    if db.scalar(select(Record.id).where(
            Record.owner==session.id,Record.kind=='contact_invitation',
            Record.payload['source_revision'].as_integer()==session.revision).limit(1)):
        return {'status':'not_applicable','reason':'invited_since_last_guest_event'}
    reply=put(db,'message',{'role':'assistant','content':text,'job_id':job_id,
        'release_id':session.payload['release_id'],'model':snapshot['config']['provider'],
        'completion_scope':'ordinary','action':'contact_invitation',
        **({'contact_question':choice['question'],'asked_for':['channel']} if choice else {}),
        **({'discussed_route_ids':list(discussed_route_ids)} if discussed_route_ids else {}),
        **({'source_receipt':source_receipt} if source_receipt else {})},owner=session.id)
    receipt=put(db,'contact_invitation',{'message_id':reply.id,'job_id':job_id,
        **({'request':choice} if choice else {}),
        'release_id':session.payload['release_id'],'source_revision':session.revision,
        'execution_state':'recorded_for_rehearsal','delivery_confirmed':False},owner=session.id)
    return {'status':'success','kind':'contact_invitation','message_id':reply.id,
        'invitation_id':receipt.id,'execution_state':'recorded_for_rehearsal',
        'delivery_confirmed':False,'turn_complete':True}


def invitation_context(db, session_id):
    """Actual committed invitations, independent of customer consent claims."""
    from sqlalchemy import select
    from beta.db import Record
    rows=list(db.scalars(select(Record).where(Record.owner==session_id,Record.kind=='contact_invitation')
        .order_by(Record.created_at.desc(),Record.id.desc()).limit(11)))
    items=[];size=0
    for row in rows[:10]:
        message=db.get(Record,row.payload['message_id'])
        if message and message.owner==session_id and message.kind=='message':
            content=message.payload['content']
            item={**row.payload,'created_at':row.created_at.isoformat()}
            if size+len(content)<=8000:
                item['content']=content;size+=len(content)
            else:
                item['content_omitted']='Read the stored message via read_history; invitation receipt still retained.'
            items.append(item)
    return {'recorded_contact_invitations':items,'invitation_history':{
        'has_older':len(rows)>10,
        'scope':'Committed rehearsal replies with invitation receipts, newest first. They prove what was offered, not customer agreement, acquired contact or external delivery. Older plain-text replies may contain unindexed invitations; absence here is not proof of no invitation. Consult recent conversation or read_history. Decide whether another invitation helps; there is no mandatory per-turn invitation.'}}
