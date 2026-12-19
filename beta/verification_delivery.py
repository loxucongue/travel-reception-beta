"""An optional, local verification request bound to the actual reply and guest evidence.

Only the advisor decides that an open question warrants registration. The desk owns
the receipt. Recording an issue neither starts a check nor schedules a later reply.
"""
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from beta.consultation import CLOSED, desk_request, render_work_status, rows, work_receipt
from beta.db import Record
from beta.scoped_rules import permission_denied


class Verification(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    source_id: str = Field(min_length=1, max_length=64, description='Current guest event_id.')
    quote: str = Field(min_length=1, max_length=320, description='Exact unresolved question from that event.')
    topic: str = Field(min_length=1, max_length=100, description='Stable key for this question on this route.')


def offer(runtime, tools):
    progress = runtime.get('conversation_focus', {}).get('progress', {})
    return (not runtime.get('human_control') and not runtime.get('advisor_collaboration')
            and progress.get('trigger', 'guest_message') == 'guest_message'
            and {'update_trip', 'read_catalog'} <= tools)


def schema():
    return {**Verification.model_json_schema(),
            'description': 'Optional local check request for one open question. Use only with a consultation '
                           'or kind=reply, one route in ids, and display_language. The program adds the '
                           'recorded status. Omit for ordinary advice, offers or merely unknown facts.'}


def require_choice(parameters):
    """Only one-route personal advice must explicitly distinguish help from registration."""
    props = parameters['properties']
    props['ids']['uniqueItems'] = True
    props['verification'] = {
        'anyOf':[{'type':'null'}, Verification.model_json_schema()],
        'description':'With one route, choose null for an answer or offer without a promise. '
                      'To register an open question now, give its source, exact words and topic. '
                      'Supply display_language and no invitation. The program adds the pending status.'}
    parameters['if'] = {'required':['ids'], 'properties':{'ids':{'minItems':1, 'maxItems':1}}}
    parameters['then'] = {'required':['verification']}


def choice_error(raw, fn):
    if (not isinstance(raw, dict) or fn.get('name') != 'consult_guest'
            or 'verification' not in fn['parameters']['properties']):
        return None
    ids = raw.get('ids')
    if isinstance(ids, list) and all(isinstance(i, str) for i in ids) and len(set(ids)) != len(ids):
        return refused('verification_duplicate_routes')
    if isinstance(ids, list) and len(ids) == 1 and 'verification' not in raw:
        return dict(status='invalid_arguments', reason='verification_choice_required',
                    displayed=False, state_changed=False, retryable=True,
                    correction='Nothing shown or recorded. For one route, choose verification=null for '
                    'ordinary advice without a promise. To record an unresolved question, use '
                    'verification={source_id,quote,topic} and display_language. The desk adds the pending status.')
    if raw.get('verification') is not None:
        try:
            Verification.model_validate(raw['verification'])
        except ValidationError:
            return refused('invalid_verification_choice')


def refused(reason):
    return dict(status='not_applicable', reason=reason, displayed=False, state_changed=False,
                retryable=True, correction='Nothing shown or registered by this attempt. Check the current '
                'guest event, route, original question and open topic. Otherwise answer without verification. '
                'Use work_status for existing progress.')


def verify_request(db, session, snapshot, job, args, request):
    """Validate before a combined fare, guest message or desk entry can be written."""
    if (not job or job.owner != session.id or job.kind not in ('reception', 'evaluation_turn') or job.status != 'running'
            or job.payload.get('revision') != session.revision or job.payload.get('trigger') == 'advisor_supplement'
            or session.payload.get('handoff') or not snapshot.get('trial_only')):
        return refused('verification_not_guest_turn')
    release = db.get(Record, session.payload['release_id'])
    if not release or release.kind != 'release' or release.payload.get('digest') != snapshot['digest']:
        return refused('verification_release_changed')
    if (args['kind'] not in ('consultation', 'reply') or len(args['ids']) != 1
            or not args.get('display_language') or args.get('invitation') or args.get('calendar_source_id')
            or args.get('local_span') or (args.get('answer_to') and
                (args['answer_to'] != request['topic'] or not args.get('remaining', '').strip()))):
        return refused('verification_needs_one_open_question')
    mode = session.payload['mode']
    if any(name not in snapshot['config']['tools'] or permission_denied(snapshot, name, args['ids'], mode)
           for name in ('read_catalog', 'update_trip', 'present')):
        return refused('tool_permission_denied')
    pid, = args['ids']
    if not any(e['id'] == pid and e['kind'] == 'route' for e in snapshot['catalog']['entities']):
        return refused('verification_product_unavailable')
    # A burst of guest messages can form one question. No guest evidence
    # from a previous exchange, advisor message, or attachment marker.
    for event in rows(db, session.id, 'message'):
        if event.payload.get('role') != 'user':
            return refused('verification_source_unavailable')
        if event.id == request['source_id']:
            if event.payload.get('guest_image') or request['quote'] not in event.payload['content']:
                return refused('verification_source_unavailable')
            break
    else:
        return refused('verification_source_unavailable')
    trip = db.get(Record, session.payload['trip_id'])
    if not trip or trip.kind != 'trip':
        return refused('verification_trip_unavailable')
    for q in trip.payload.get('pending_questions', []):
        if q['session_id'] != session.id or q['topic'] != request['topic']:
            continue
        if ((q.get('product_id') and q['product_id'] != pid)
                or (q['source_id'] == event.id and (q['status'] in CLOSED or q['quote'] != request['quote']))):
            return refused('verification_scope_changed')
    for item in rows(db, session.id, 'deliverable'):
        task = item.payload
        if task.get('purpose') != 'verify_request':
            continue
        same_topic = task['topic'] == request['topic']
        if same_topic and task.get('product_id') and task['product_id'] != pid:
            return refused('verification_scope_changed')
        if task['source_id'] != event.id:
            continue
        if same_topic and (task['release_id'] != release.id or task['excerpt'] != request['quote']
                           or task.get('acknowledgement_id') or work_receipt(db, session, item) != 'pending'):
            return refused('verification_scope_changed')
        if not same_topic and task['excerpt'] == request['quote']:
            return refused('verification_duplicate_question')


def attach_receipt(db, session, snapshot, args, request, result):
    """Called after successful rendering, inside the same locked transaction."""
    from beta.advisor_delivery import edition
    from beta.locale_rendering import extra_pack, message

    reply = db.get(Record, result['message_id'])
    source = db.get(Record, request['source_id'])
    item = desk_request(db, session, source, request['topic'], request['quote'])
    task = db.get(Record, item['task_id'])
    lang = args['display_language']
    rendered = render_work_status(db, session, item['task_id'], lang,
                                  hans=edition(snapshot['config'], session.payload['mode'], args) == 'zh_hans')
    if not rendered or rendered[1]['stage'] != 'pending':
        # A stale receipt cannot attest to registration. Abort the whole write.
        raise ValueError('Verification status changed during registration')
    text, receipt = rendered
    if pack := extra_pack(snapshot['config'], lang):
        text = message(pack, 'work_pending')
    scope = dict(product_id=args['ids'][0], source_revision=session.revision, release_digest=snapshot['digest'])
    receipt = {**receipt, **scope, 'source_id':source.id, 'topic':request['topic'], 'excerpt':text}
    task.payload = {**task.payload, **scope, 'acknowledgement_id':reply.id}
    reply.payload = {**reply.payload, 'content':reply.payload['content']+'\n'+text, 'work_receipt':receipt}
    return {**result, 'work_receipt':receipt}
