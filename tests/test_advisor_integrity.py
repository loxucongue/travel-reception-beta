"""Offline only. Receipt, attempt and connection boundaries for the new candidate."""
import asyncio
from contextlib import asynccontextmanager
from copy import deepcopy
import json

import httpx
import pytest

from beta.catalog_runtime import system_context
from beta.providers import _open_model_stream
from scripts import advisor_quality_cycle as cycle
from scripts.advisor_integrity_view import render
from test_advisor_dialogue import sample, situation


class Connection:
    def __init__(self, faults):
        self.faults = list(faults)
        self.attempts = 0
        self.closed = 0

    @asynccontextmanager
    async def stream(self, method, url, headers, json):
        self.attempts += 1
        if self.faults:
            raise self.faults.pop(0)('offline')
        try:
            yield object()
        finally:
            self.closed += 1


async def exercise(client, stream_failure=None):
    async with _open_model_stream(client,'https://test.invalid',{},{}):
        if stream_failure:
            raise stream_failure('interrupt')


def test_only_reestablish_a_connection_that_never_opened():
    client = Connection([httpx.ConnectError,httpx.ConnectTimeout])
    asyncio.run(exercise(client))
    assert client.attempts==3 and client.closed==1
    client = Connection([httpx.ConnectError]*4)
    with pytest.raises(httpx.ConnectError):
        asyncio.run(exercise(client))
    assert client.attempts==3


@pytest.mark.parametrize('failure',[httpx.ReadTimeout,httpx.WriteError,httpx.RemoteProtocolError])
def test_ambiguous_post_cannot_repeat(failure):
    client = Connection([failure])
    with pytest.raises(failure):
        asyncio.run(exercise(client))
    assert client.attempts==1


@pytest.mark.parametrize('failure',[httpx.ConnectError,httpx.ReadTimeout,httpx.WriteError])
def test_never_retry_stream_error_after_headers(failure):
    client = Connection([])
    with pytest.raises(failure):
        asyncio.run(exercise(client, failure))
    assert client.closed==client.attempts==1


@pytest.mark.parametrize('field,compact', [
    ('travel_party',True), ('decision_participants',True), ('interests',True),
    ('party_size',True), ('dates',False), ('selected_route',False)])
def test_recording_companions_does_not_resurrect_introduction(field,compact):
    ctx = situation('opaque input')
    ctx['current_turn_actions']=[dict(tool='update_trip',arguments=dict(field=field,state='known'))]
    before = deepcopy(ctx)
    methods,data = system_context(sample(),'sales',ctx)
    assert ('introduction' not in [m['name'] for m in methods]) is compact
    facts = data['current_product_evidence']['products'][0]['facts']
    assert {'detail','limit'} <= {f['id'] for f in facts}
    assert ctx==before


def test_fixture_population():
    designed = cycle.read(cycle.FIXTURES)
    assert len(designed)==30
    assert len({row[2] for row in designed})==len(designed)
    assert sum(row[0] in ('platform','en_advisor') for row in designed)==20
    assert len(cycle.EXPECTED)==20
    if not cycle.SELECTED.exists():
        pytest.skip('requires private reviewed calibration source')
    frozen = cycle.cases()
    assert all(row['held_out'] is False for row in frozen)
    assert {c['source_conversation_id'] for c in frozen if c.get('simulation_market')}=={1535,1276}
    assert all(c['privacy_review']=='reviewed' for c in frozen[:20])


def test_candidate_keeps_tools_prices_and_sales_restrictions(monkeypatch):
    if not cycle.BASE.exists():
        pytest.skip('requires private previous snapshot')
    monkeypatch.setenv('MODEL_PROFILES','{}')
    old=cycle.read(cycle.BASE)
    candidate=cycle.compile_candidate()
    assert candidate['tool_contracts']==old['tool_contracts']
    for key in ('materials','entities','prices','introductions'):
        assert candidate['catalog'][key]==old['catalog'][key]
    changed = {r['id'] for r in candidate['catalog']['rules'] if r not in old['catalog']['rules']}
    assert changed=={'winter-sales','tibet-sales-advisor'}
    cfg=candidate['config']
    assert 'contact' in cfg['modes']['platform']['core_skills']
    assert not cfg['modes']['platform']['proactive_contact']
    assert cfg['policy']==old['config']['policy']
    assert cycle.read(cycle.BASE)==old


def test_review_html_is_data_not_code():
    trap='</script><script>alert(1)</script>'
    page=render({'highlight':trap})
    assert trap not in page and json.dumps(trap).replace('<',r'\u003c') in page
    assert 'c.id===e.target.value' in page


def test_new_guest_does_not_inherit_last_turn_pricing_method():
    from beta.catalog_release import compile_catalog_release
    from test_advisor_dialogue import config
    from test_introduction import catalog
    cfg=config()
    cfg['skills']['pricing']=dict(summary='Fare scope', instructions='Use only current fares.',
                                  activate_on=[dict(tool='quote',arguments={})])
    snap=compile_catalog_release(cfg,catalog(),trial=True)
    ctx=situation('another guest sentence')
    source={'tool':'load_skill','arguments':{'name':'pricing'},'result':{'status':'success'}}
    ctx['retrieved_evidence']={'release_digest':snap['digest'],'sources':[source]}
    def skills():
        return [x['name'] for x in system_context(snap,'sales',ctx)[0]]
    assert 'pricing' not in skills()
    source['requested_now']=True
    assert 'pricing' in skills()
    source.pop('requested_now')
    ctx['current_turn_actions']=[dict(tool='quote',arguments={'product_id':'r'})]
    assert 'pricing' in skills()


def test_pending_work_is_preserved_without_repeating_package():
    ctx=situation('talk to family')
    ctx['unfinished_help']=[dict(status='pending',task_id='example')]
    ctx['recorded_contact_invitations']=[dict(source_revision=1)]
    methods,data=system_context(sample(),'sales',ctx)
    g=data['conversation_focus']['current_guest']
    receipt=g['conversation_receipt']
    assert receipt['already_introduced']==['r'] and receipt['already_quoted']==['r']
    assert receipt['earlier_invitation'] and not receipt['first_invitation_available']
    assert g['work_started_receipts']==[]
    task,=data['unfinished_help']
    assert task['task_id']=='example' and task['status']=='pending' and task['verified_progress']
    assert 'introduction' not in [m['name'] for m in methods]


def test_open_ends_calendar_exposes_only_a_supported_question():
    from beta.advisor_context import calendar_options
    from beta.catalog_actions import Present
    view=dict(operation='local_itinerary',calendar_record_id='c123',status='success')
    focus=dict(progress=dict(trigger='guest_message',already_asked={}))
    ev=dict(open_connection=True,presentation_gap='unconfirmed')
    for asked in (False,True):
        if asked:
            focus['progress']['already_asked']={'return_endpoint':1}
        block=calendar_options(view,ev,focus,True)['connection_check']
        assert block['fits'] is None and block['spare_days'] is None
        action=Present.model_validate(dict(block['presentation'],display_language='zh'))
        assert action.timing_requirements_only
        assert action.asked_for==([] if asked else ['return_endpoint'])
    assert 'connection_check' not in calendar_options(view,{},focus,True)
    assert not calendar_options(view,ev,focus,False)


def test_one_attempt_never_replaces_an_interrupted_case():
    from scripts.advisor_integrity_metrics import aggregate, render as overview
    row=dict(cohort='b',cid=1,historical=True,metrics={'guest':4},examples={},
             title='1',summary='text <script>',key='b/1-B-1',observed=True,version='x',
             first=[3.1],finish=[4],grade='可用')
    records=[dict(row,grade='中断',key='b/1-B-2'), row, dict(row,cohort='a',grade='不可接受')]
    stats=aggregate(records)
    assert len(stats)==2 and stats[1]['grades']=={'中断':1,'可用':1}
    assert stats[1]['cases']==1 and stats[1]['totals']['guest']==4
    assert 'text <script>' not in overview(records,stats,'test')


def test_only_completed_current_introduction_qualifies_for_continuation():
    ctx = situation('3')
    before = deepcopy(ctx)
    _, view = system_context(sample(), 'sales', ctx)
    f = view['conversation_focus']
    assert f['next_exchange']['product_id']=='r'
    assert f['next_exchange']['price_card_shown']
    assert f['next_exchange']['guest_event']=='guest'
    assert before == ctx
    ctx['recorded_introductions'][0].update(complete=False, next_item_index=1)
    _, view = system_context(sample(), 'sales', ctx)
    f=view['conversation_focus']
    assert 'next_exchange' not in f
    receipt = f['current_guest']['conversation_receipt']
    assert receipt['already_introduced']==[] and receipt['unfinished_displays']==['r']


def test_companion_update_only_relates_to_a_question_we_actually_asked():
    from beta.advisor_context import service_evidence
    progress=dict(trigger='guest_message',inbound_event='now',
                  advisor_side=dict(recent_replies=[dict(questions=['party_size'])]))
    args=dict(source_id='now',field='party_size')
    def show():
        return service_evidence('update_trip',args,dict(status='success'),{},dict(progress=progress))
    assert show()['exchange']['answered_topic']=='party_size'
    args.update(field='travel_party')
    assert show()['exchange']['answered_topic'] is None
    args.update(source_id='before')
    assert 'exchange' not in show()


def test_outbound_never_acquires_spare_days_or_local_service_from_a_calculation():
    from beta.advisor_context import calendar_options
    from beta.catalog_actions import Present
    view=dict(operation='transit_estimate',calendar_record_id='outbound',status='success')
    focus=dict(progress=dict(trigger='guest_message'))
    data=calendar_options(view,dict(open_connection={'missing':'where'}),focus,True)['outbound_only']
    assert data['endpoint_unverified']
    assert data['confirmed_return'] is None and data['spare_days'] is None
    action=Present.model_validate(dict(data['presentation'],display_language='zh'))
    assert action.calendar_source_id == 'outbound' and not action.asked_for
    assert not calendar_options(view,{},focus,False)
    focus['progress']['trigger']='scheduled_review'
    assert not calendar_options(view,{},focus,True)


def test_channel_choice_is_not_consent_or_a_promise():
    from beta.presentation_context import model_tool_result
    args={'field':'channel_preference'}
    observed=dict(status='success',claim=dict(value='alternate_channel'))
    result=model_tool_result('update_communication',args,observed)
    option=result['if_promising_later_delivery']
    assert option['commitment']['channel']=='external'
    assert 'commitment' not in result and 'if_promising_later_delivery' not in observed
    assert 'if_promising_later_delivery' not in model_tool_result(
        'update_communication',args,observed,presentation_enabled=False)
    observed['claim']['value']='current_platform'
    assert 'if_promising_later_delivery' not in model_tool_result('update_communication',args,observed)


def test_after_pricing_dates_do_not_displace_the_customer_exchange():
    from test_advisor_consult_revision import claim
    ctx=situation('with others')
    ctx['trip']['dates']={'a':dict(claim('March',1),value=dict(
        meaning='departure',relation='approximate',alternatives=[{'year':2027,'month':3}] ))}

    def focus(c):
        return system_context(sample(),'sales',c)[1]['conversation_focus']
    key='if_the_guest_is_taking_the_material_to_others'
    state=focus(ctx)
    assert state['next_exchange'][key]['available_action']['kind']=='contact_invitation'
    assert state['current_guest']['conversation_receipt']['already_quoted']==['r']
    for change in [dict(unfinished_help=[dict(status='needs_review',task_id='x')]),
                   dict(recorded_contact_invitations=[dict(source_revision=1)]),
                   dict(communication=dict(external_consent=dict(state='known',value='declined',
                        evidence=[dict(source_kind='customer_event',source_id='guest',quote='with others')])))]:
        blocked=focus(dict(ctx,**change))
        assert key not in blocked['next_exchange']
    assert not system_context(sample(),'platform',ctx)[1]['conversation_focus']['next_exchange'].get(key)
    ctx['recent_quote_displays'][0].update(quote_kind='unpriced',has_price=False)
    state=focus(ctx)
    assert not state['next_exchange']['price_card_shown'] and key not in state['next_exchange']
    assert state['current_guest']['conversation_receipt']['no_price_notices']==['r']


def test_day_change_is_signed_and_has_two_distinct_customer_sources():
    from beta.advisor_context import changed_dates
    from test_advisor_consult_revision import claim
    def dated(n):
        return dict(claim(str(n),n),value=dict(meaning='departure',place='station',relation='approximate',
                    alternatives=[dict(year=2027,month=1,day=n)]))
    earlier,now=dated(6),dated(5)
    diff,=changed_dates({'rail':earlier},{'rail':now})
    assert diff['shift_days']==-1 and diff['calendar_lead_change']=='less time'
    reverse,=changed_dates({'rail':now},{'rail':earlier})
    assert reverse['shift_days']==1
    assert not changed_dates({'plane':earlier},{'rail':now})
    assert not changed_dates({'rail':earlier},{'rail':dict(now,state='inferred')})
    for change in [dict(meaning='return'),dict(place='airport'),dict(relation='not_after'),
                   dict(alternatives=[dict(year=2027,month=1)]),
                   dict(alternatives=[dict(year=2027,month=1,day=n) for n in (4,5)])]:
        assert not changed_dates({'rail':earlier},{'rail':dict(now,value=dict(now['value'],**change))})


def test_no_credit_for_older_builds_short_tests_or_duplicate_attempts():
    from scripts.advisor_replay_matrix import evidence_status, matrix
    def example(cohort,cid,grade,**other):
        entry=dict(cohort=cohort,cid=cid,grade=grade,key=f'{cohort}/{cid}-B-1',
                   historical=True,observed=True,summary='safe',version='same',code=cohort,metrics={'guest':2})
        entry.update(other)
        return entry
    runs=[example('d',i,'可用') for i in range(45)]
    runs.extend([example('e',870,'可润色'),example('e',870,'不可接受',key='e/870-B-2'),
                 example('e',1674,'中断',observed=False),example('e',1611,'可用',observed=False)])
    info=evidence_status(runs)
    assert info['completed_unique']==info['multi_unique']==1 and info['complete_attempts']==2
    assert info['full_attempt_grades']=={'可润色':1,'不可接受':1}
    assert len(info['development_stops'])==5 and info['independent_acceptance']=='not_assessed'
    assert all(s in matrix(runs) for s in ('#e/870-B-1','#e/870-B-2','#e/1674-B-1'))
    with pytest.raises(ValueError):
        evidence_status(runs+[example('e',8,'可用',code='x')])


def test_report_binds_runtime_files_separately_from_configuration(tmp_path):
    from scripts.advisor_replay_matrix import code_fingerprint
    from hashlib import sha256
    p=tmp_path/'frozen-source'/'beta'/'context.py'
    p.parent.mkdir(parents=True)
    p.write_bytes(b'one')
    manifest={'files':{'beta/context.py':sha256(p.read_bytes()).hexdigest()}}
    first=code_fingerprint(tmp_path,manifest)
    p.write_bytes(b'two')
    with pytest.raises(ValueError):
        code_fingerprint(tmp_path,manifest)
    manifest['files']['beta/context.py']=sha256(p.read_bytes()).hexdigest()
    assert first!=code_fingerprint(tmp_path,manifest)
