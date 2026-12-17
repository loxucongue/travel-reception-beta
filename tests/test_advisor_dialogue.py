"""Real request construction with deliberately non-semantic event content."""
import asyncio
from copy import deepcopy
from types import SimpleNamespace
import json

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from beta.db import Base, Job, Record, put
from beta.domain import TripNeeds
from beta.catalog_runtime import reception

from beta.advisor_context import conversation_focus
from beta.catalog_actions import read_call
from beta.catalog_release import default_configuration, compile_catalog_release, release_tool_contracts
from beta.catalog_runtime import system_context, system_text
from beta.advisor_dialogue import focus_continuation
from scripts.advisor_dialogue_candidate import SOURCE, build, EXAMPLES, PIN
from test_introduction import catalog, E


def config():
    cfg = default_configuration('test')
    cfg['modes']['sales']['core_skills'].append('introduction')
    cfg['skills']['introduction']['auto_events'] = ['guest_message']
    cfg['advisor_examples'] = [e for e in json.loads(EXAMPLES.read_text('utf8'))
                               if e['mode'] in cfg['modes'] and e['occasion'] not in ('scheduled', 'pricing')]
    return cfg


def sample():
    graph = catalog()
    graph['introductions'][0]['service_modes'] = ['sales', 'platform']
    graph['entities'][0]['facts'].extend([
        dict(id='limit', key='service_scope', value='Conditions apply', status='approved',
             audience='customer', evidence=[E], qualifier_fact_ids=['detail']),
        dict(id='detail', key='note', value='On approved dates only', status='approved',
             audience='customer', evidence=[E])])
    return compile_catalog_release(config(), graph, trial=True)


def situation(text='need time', timed=False):
    history = [SimpleNamespace(id='guest', payload={'role':'user','content':text})]
    return dict(active_release_id='current', conversation_focus=conversation_focus(history, timed=timed),
        trip={'discussing_routes':['r']},
        recorded_introductions=[dict(id='p', release_id='current', product_id='r', package_id='intro',
            execution_state='recorded_for_rehearsal', package_version='1', complete=True, next_item_index=2, total_items=2)],
        recent_quote_displays=[dict(release_id='current', product_id='r', presentation_id='card')])


def requested(snap, ctx, skill='contact', *, current=True, status='success'):
    return {**ctx, 'current_turn_actions':[dict(tool='load_skill',arguments={})],
            'retrieved_evidence':dict(release_digest=snap['digest'], sources=[
                dict(tool='load_skill', arguments=dict(name=skill), result=dict(status=status),
                     requested_now=current)])}


def test_frozen_example_changes_identity_requires_review_and_never_exposes_editorial_notes():
    cfg = config()
    with pytest.raises(ValueError, match='Unreviewed advisor example'):
        compile_catalog_release(cfg, {})
    before = sample()
    original = system_text(before, 'sales', requested(before, situation()))
    assert 'Illustrative contrast only' in original
    assert '31777' not in original and 'operator_review' not in original
    for ex in cfg['advisor_examples']:
        ex['status']='approved'
    old = compile_catalog_release(cfg, {})
    cfg['advisor_examples'][0]['sample'] += ' OK'
    assert old['digest'] != compile_catalog_release(cfg, {})['digest']
    cfg['tools'].remove('load_skill')
    assert not compile_catalog_release(cfg, {})['config'].get('advisor_examples')


@pytest.mark.parametrize('change', ['duplicate','unknown','unreviewed','invitation_platform','scheduled_invite'])
def test_example_scope_is_unambiguous(change):
    cfg = config()
    e = next(v for v in cfg['advisor_examples'] if v.get('includes_invitation'))
    if change == 'duplicate':
        cfg['advisor_examples'].append(e)
    elif change == 'unknown':
        e['mode'] = 'undefined'
    elif change == 'unreviewed':
        e['evidence'] = [dict(source_kind='customer_event', source_id='raw')]
    elif change == 'invitation_platform':
        e['mode'] = 'platform'
    else:
        e['occasion'] = 'scheduled'
    with pytest.raises(ValueError):
        compile_catalog_release(cfg, {}, trial=True)


@pytest.mark.parametrize('text',['朋友', '朋友要再想想', 'Do you have English guides?', 'I want to see it again'])
def test_same_receipts_select_the_same_contrast_not_an_intent_or_action(text):
    snap = sample()
    ctx = situation(text)
    original = deepcopy(ctx)
    methods, view = system_context(snap, 'sales', ctx)
    assert text == view['conversation_focus']['customer_statements_newest_first'][0]['content']
    assert 'introduction' not in [m['name'] for m in methods]
    assert 'example_only_not_this_guest' not in view
    _, chosen = system_context(snap, 'sales', requested(snap, ctx))
    e = chosen['example_only_not_this_guest']
    assert set(e) == {'situation','sample','contrast','help'}
    assert e['sample'] == next(i['sample'] for i in snap['config']['advisor_examples'] if i['occasion']=='quoted')
    p, = view['current_product_evidence']['products']
    assert p['relationships'] == ['recorded_discussion']
    assert {f['id'] for f in p['facts']} == {'limit', 'detail'}
    assert 'intro' in p['not_loaded'] and 'introductions' in p['not_loaded']
    loaded = read_call(snap, 'read_catalog', p['reload']['arguments'], mode='sales')
    assert any(f['id']=='a' for f in loaded['items'][0]['facts'])
    assert ctx==original


@pytest.mark.parametrize('override',[{'release_id':'old'}, {'complete':False}, {'next_item_index':1},
    {'package_id':'other'}, {'package_version':'0'}, {'execution_state':'planned'}])
def test_changed_partial_or_planned_intro_cannot_hide_intro_or_show_after_intro_sample(override):
    ctx = situation()
    ctx['recorded_introductions'].insert(0, {**ctx['recorded_introductions'][0],**override})
    methods, view = system_context(sample(), 'sales', ctx)
    assert 'introduction' in [m['name'] for m in methods]
    assert 'example_only_not_this_guest' not in view
    assert 'intro' not in view['current_product_evidence']['products'][0]['not_loaded']


@pytest.mark.parametrize('change',[dict(recorded_contact_invitations=[{'source_revision':2}]),
    dict(communication=dict(external_consent={'state':'known','value':'declined'})),
    dict(communication=dict(contact_status={'state':'known','value':'provided'})),
    dict(communication=dict(channel_preference={'state':'known','value':'current_platform'})),
    dict(communication=dict(proactive_permission={'state':'known','value':'declined'})),
    dict(image_review_pending=True), dict(contact_review={'status':'added'}),
    dict(advisor_collaboration={'control':'operator'}), dict(unfinished_help=[{'status':'pending'}])])
def test_no_contact_sample_when_permission_missing_or_inappropriate(change):
    ctx = {**situation(), **deepcopy(change)}
    for claim in ctx.get('communication', {}).values():
        claim['evidence'] = [dict(source_kind='customer_event', source_id='guest', quote='need time')]
    snap = sample()
    for mode in ('sales','platform'):
        text = system_text(snap, mode, requested(snap, ctx))
        assert all(e['sample'] not in text for e in snap['config']['advisor_examples'] if e['includes_invitation'])


@pytest.mark.parametrize('override',[dict(reference_plans=[{'id':'plan'}]), dict(method_entity_ids=['r']),
    dict(current_turn_actions=[dict(tool='read_catalog', arguments={})]),
    dict(current_turn_actions=[dict(tool='update_trip', arguments={'field':'dates'})]),
    dict(trip={'discussing_routes':['r'], 'duration':{'state':'known','value':8}})])
def test_reinspect_and_planning_keep_complete_evidence(override):
    snap=sample()
    methods,data=system_context(snap,'sales',{**situation(), **override})
    assert 'introduction' in [m['name'] for m in methods]
    assert 'intro' not in data['current_product_evidence']['products'][0]['not_loaded']


def test_invitation_examples_require_a_successful_current_read_for_this_release_and_skill():
    snap=sample()
    ctx=situation()
    good = requested(snap, ctx)
    wrong = deepcopy(good)
    wrong['retrieved_evidence']['release_digest']='past'
    for frame in (ctx, wrong, requested(snap, ctx, current=False),
                  requested(snap, ctx, status='not_applicable'), requested(snap, ctx, 'consultation')):
        assert 'example_only_not_this_guest' not in system_context(snap, 'sales', frame)[1]
    assert 'example_only_not_this_guest' in system_context(snap, 'sales', good)[1]


def test_prices_and_executed_intro_belong_to_the_same_product_and_release():
    snap=sample()
    def occasion(ctx):
        _,view=system_context(snap,'sales',requested(snap,ctx))
        example = view['example_only_not_this_guest']
        return next(e['occasion'] for e in snap['config']['advisor_examples'] if e['sample']==example['sample'])
    ctx=situation()
    assert occasion(ctx)=='quoted'
    ctx['recent_quote_displays'][0]['release_id']='earlier'
    assert occasion(ctx)=='introduced'
    ctx=situation()
    ctx['recorded_introductions'][0]['product_id']='another'
    assert occasion(ctx)=='quote_only'


def test_explicit_request_restores_automatic_intro_skill_even_after_full_receipt():
    snap=sample()
    s=dict(tool='load_skill',arguments={'name':'introduction'},result={'status':'success'},requested_now=True)
    ctx={**situation(), 'retrieved_evidence':dict(release_digest=snap['digest'],sources=[s])}
    assert 'introduction' in {m['name'] for m in system_context(snap, 'sales', ctx)[0]}


def test_a_model_authored_explanation_does_not_become_the_guests_voice():
    ctx=situation()
    ctx['trip']['concerns']={'who':dict(state='known',value={'concern':'GUESSED_OBJECTION','product_id':'r'},
        evidence=[dict(source_kind='customer_event', source_id='guest', quote='ORIGINAL')])}
    ctx['trip']['pending_questions']=[dict(source_id='guest',quote='ORIGINAL',topic='who',status='open')]
    before=deepcopy(ctx)
    text=system_text(sample(), 'sales', ctx)
    assert 'GUESSED_OBJECTION' not in text and 'ORIGINAL' in text and 'who' in text and ctx==before


@pytest.mark.parametrize("note", ['{"question":"OBSOLETE_CALCULATION"}',
                                  {"question":"OBSOLETE_CALCULATION"}, "OBSOLETE_CALCULATION"])
def test_question_log_is_not_a_second_source_of_trip_dates(note):
    from beta.presentation_context import model_tool_result
    ctx = situation()
    claim = dict(state="known", value=note, evidence=[
        dict(source_kind="customer_event", source_id="a", quote="GUEST_QUESTION")])
    ctx["trip"]["concerns"] = {"visa":claim}
    before = deepcopy(ctx)
    view = model_tool_result("update_trip", {"field":"concerns"},
                             {"status":"success", "claim":claim, "answer_to_if_addressed":"visa"})
    assert view["answer_to_if_addressed"] == "visa" and "value" not in view["claim"]
    for text in (system_text(sample(), "sales", ctx), json.dumps(view)):
        assert "OBSOLETE_CALCULATION" not in text and "GUEST_QUESTION" in text
    assert ctx == before


def test_proposed_connection_survives_acknowledgement_until_dates_change():
    from beta.advisor_context import prepare_advisor_context
    snap = sample()
    snap["config"]["connection_review"] = True
    ctx = situation()

    def event(day, meaning, revision):
        return dict(state="known", updated_event_revision=revision,
                    value=dict(meaning=meaning, relation="approximate",
                               alternatives=[dict(year=2028, month=2, day=day)]),
                    evidence=[dict(source_kind="customer_event", source_id=str(revision), quote=f"Feb {day}")])

    ctx["trip"]["dates"] = {"arrival": event(9, "arrival", 2), "rail": event(7, "departure", 5)}

    def projection():
        return prepare_advisor_context(snap, "sales", ctx)["timing_scope"]

    review = projection()["connection_review"]
    pair, = review["pairs"]
    assert pair["previous_arrival"]["date"] == "2028-02-09"
    assert pair["possible_departure"]["date"] == "2028-02-07"
    ctx["conversation_focus"]["progress"]["asked_connections"] = [pair]
    assert projection()["connection_review"] == review
    ctx["trip"]["dates"]["arrival"] = event(6, "arrival", 7)
    assert "connection_review" not in projection()
    assert "timing_scope" not in ctx


def test_no_partial_qualification_or_replacement_when_missing_dependencies():
    view={'products':[{'id':'r','reload':{'tool':'read_catalog'},'facts':[
        {'id':'limit','key':'service_scope','qualifying_fact_ids':['bad']}]}]}
    data=dict(current_product_evidence=view, conversation_focus={'progress':{'trigger':'guest_message'}})
    before=deepcopy(data)
    assert not focus_continuation(data,'r') and data==before


@pytest.mark.skipif(not (SOURCE/'candidate.json').is_file(), reason='Requires the pinned private rehearsal')
def test_compiled_rehearsal_preserves_tool_and_fact_boundaries():
    snap=build()
    parent=json.loads((SOURCE/'candidate.json').read_text('utf8'))
    assert snap['trial_only'] and parent['digest']==PIN and snap['digest']!=PIN
    for section in ('entities','prices','financial_terms','materials','introductions'):
        assert snap['catalog'][section]==parent['catalog'][section]
    assert snap['model_spec']==parent['model_spec']
    assert release_tool_contracts(snap)==parent['tool_contracts']
    with pytest.raises(ValueError,match='Execution contract'):
        release_tool_contracts(parent)
    assert snap['config']['modes']['au_chinese']['contact_followup_minutes']==180
    for mode in snap['config']['modes']:
        state = situation(timed=True)
        timer = system_text(snap, mode, requested(snap, state))
        assert all(e['sample'] not in timer for e in snap['config']['advisor_examples'] if e['includes_invitation'])

    method = read_call(snap, 'load_skill', {'name':'contact'}, mode='platform')
    assert method['method_id']=='platform_contact'
    assert 'present(kind=contact_invitation' not in method['instructions']
    assert 'load_skill(name=contact)' not in system_text(snap, 'platform', situation())


def test_auto_skill_has_decision_example_without_seeding_an_invitation():
    snap = sample()
    ctx = situation()
    ctx['example_only_not_this_guest'] = {'sample':'INJECTED'}
    text = system_text(snap, 'sales', ctx)
    chosen = next(e for e in snap['config']['advisor_examples'] if e['occasion']=='quoted')
    assert chosen['help'] in text and chosen['sample'] not in text
    assert 'INJECTED' not in text
    ctx['recorded_contact_invitations'] = [{'source_revision':1}]
    assert chosen['help'] not in system_text(snap, 'sales', ctx)


def test_two_turn_contact_method_request_after_introduction_and_invitation_receipt(tmp_path):
    engine = create_engine('sqlite:///'+str(tmp_path/'dialogue.db'))
    Base.metadata.create_all(engine)
    sessions = sessionmaker(engine, expire_on_commit=False)
    snap = sample()
    example = next(v for v in snap['config']['advisor_examples'] if v['occasion']=='introduced')
    with sessions() as db:
        put(db,'release',snap,id='current')
        put(db,'trip',TripNeeds(customer_id='c',discussing_routes=['r']).model_dump(mode='json'),id='t')
        put(db,'session',{'mode':'sales','release_id':'current','trip_id':'t'},id='s')
        intro = situation()['recorded_introductions'][0]
        put(db,'presentation',{**intro, 'kind':'introduction', 'items':[]},owner='s')
        db.commit()
    frames = []
    class Model:
        def __init__(self,_):
            self.step = 0

        async def stream(self,system,messages,*args,**kwargs):
            self.step += 1
            frames.append(system)
            if self.step == 1:
                yield {'type':'tool','id':'example','name':'load_skill','arguments':'{"name":"contact"}'}
            elif len(frames) == 2:
                yield {'type':'tool','id':'offer','name':'present','arguments':json.dumps(
                    {'kind':'contact_invitation','customer_message':'Would sharing one bundle on LINE help?'})}
            else:
                yield {'type':'text','text':'We can work that out here.'}
    for job, text in [('first','We need to talk it over.'), ('next','Can we discuss the timing here?')]:
        with sessions() as db:
            session = db.get(Record, 's')
            session.revision += 1
            put(db,'message',{'role':'user','content':text},owner='s')
            db.add(Job(id=job,kind='reply',owner='s',status='running',
                       payload={'revision':session.revision},dedup_key=job))
            db.commit()
        asyncio.run(reception(sessions, job, Model))
        with sessions() as db:
            assert db.get(Job,job).status == 'completed'
    assert len(frames)==4
    assert example['help'] in frames[0]
    assert [example['sample'] in frame for frame in frames] == [False,True,False,False]
    assert 'recorded_contact_invitations' in frames[-1]
    with sessions() as db:
        receipt, = db.scalars(select(Record).where(Record.kind=='contact_invitation')).all()
        assert receipt.payload['job_id']=='first' and not receipt.payload['delivery_confirmed']


@pytest.mark.parametrize('tool',['present','read_catalog','load_skill'])
def test_scoped_refusal_cannot_supply_sales_example_or_remove_reload_path(tool):
    graph=catalog()
    graph['introductions'][0]['service_modes']=['sales']
    graph['entities'][0]['facts'].append(dict(id='limit',key='service_scope',value='Conditions apply',
        status='approved',audience='customer',evidence=[E]))
    graph['rules']=[dict(id='restricted',key='tool:'+tool,kind='permission',value=False,
        scope={'product_ids':['r']},status='approved',audience='customer',evidence=[E])]
    snap=compile_catalog_release(config(),graph,trial=True)
    methods,data=system_context(snap,'sales',requested(snap,situation()))
    assert 'example_only_not_this_guest' not in data
    if tool=='read_catalog':
        assert any(m['name']=='introduction' for m in methods)


def test_material_counts_require_a_real_completed_display():
    snap=sample()
    ctx=situation()
    def counts():
        guest=system_context(snap,'sales',ctx)[1]['conversation_focus']['current_guest']
        return guest['consultation_progress']['receipts'][0].get('completed_packages')
    assert counts()==[dict(package_id='intro',pictures=0,text_parts=2)]
    ctx['recorded_introductions'][0]['execution_state']='planned'
    assert not counts()
