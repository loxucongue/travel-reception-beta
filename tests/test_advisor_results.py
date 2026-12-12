from copy import deepcopy
from scripts.advisor_readiness import readiness, RISKS
from scripts.advisor_results_20261213 import audit, quantiles, route_id_pattern
from scripts.advisor_results_view import turn


def example():
    case = dict(source_conversation_id=110, turns=['hello'], turn_times=['t0'], origin='history')
    release = dict(digest='x', model_spec={'model':'deepseek-flash'})
    r = dict(case=case,dialogue=[dict(input='hello',business_time='t0',job_status='completed',
             output='hi',terminal_action='contact_invitation')],label='a',repeat=1,
             customer_tape_complete=True,tail={},**release)
    return r, dict(cases=[deepcopy(case)],**release)


def test_technical_check_never_grants_a_language_grade():
    r, manifest = example()
    a = audit(r,manifest)
    assert not a['faults'] and a['invitation_actions']==[1] and 'grade' not in a
    r['model_spec']={'model':'changed'}
    r['dialogue'][0]['input']='different'
    assert set(audit(r,manifest)['faults'])=={'version_or_scope','incomplete'}


def test_proactive_contact_after_stop_is_separate_from_a_direct_reply():
    r, manifest = example()
    r['dialogue'][0].update(communication={'proactive_permission':{'state':'known','value':'declined'}},
                            terminal_action='consultation')
    r['dialogue'].append({'job_status':'completed','output':''})
    assert audit(r,manifest)['faults']==[]
    r['dialogue'][-1]['output']='hello again'
    assert audit(r,manifest)['faults']==['proactive_after_stop_2']


def test_history_marker_audit_checks_visible_reply_and_card_without_modifying_it():
    r,manifest=example()
    marker='[Prior wording only · claims unverified]'
    t=r['dialogue'][0]
    t['output']=marker
    assert 'history_marker_review_1' in audit(r,manifest)['faults']
    assert t['output']==marker
    t['output']='ok'
    t['tool_evidence']=[dict(name='present',result={'presentation_id':'done','cards':[{'reason':marker}]})]
    assert 'history_marker_review_1' in audit(r,manifest)['faults']


def test_durations_and_untrusted_text():
    assert quantiles([None,0,2,1])=={'p50':1,'p95':2}
    rendered=turn(dict(input='<script>',output='</pre>',tool_evidence=[]))
    assert '<script>' not in rendered and '&lt;/pre&gt;' in rendered


def test_review_only_renders_reasons_for_new_successful_cards():
    result={'status':'success','presentation_id':'p','cards':[{'id':'route-a','reason':'<test>',
                                                             'material_references':[{}]}]}
    data=dict(output='ok',tool_evidence=[{'name':'present','result':result}])
    assert '&lt;test&gt;' in turn(data) and '关联素材 1 项' in turn(data)
    result['already_presented']=True
    assert '&lt;test&gt;' not in turn(data)
    result.update(already_presented=False,status='not_applicable')
    assert '&lt;test&gt;' not in turn(data)


def test_mixed_repeats_and_missing_reviews_never_inflate_coverage():
    cases=[dict(source_conversation_id=900000+i, language='en' if i<20 else 'zh',
                held_out=i<8, turns=['a','b'],origin='authored_branch') for i in range(40)]
    manifest={'digest':'frozen','cases':cases}
    records=[dict(case=cid, repeat=n,label=f'{cid}-{n}',faults=[])
             for cid in range(900000,900040) for n in range(1,4 if cid in RISKS else 2)]
    reviews={r['label']:dict(grade='可用',digest='frozen',critical=False,reason='checked')
             for r in records}
    summary=readiness(manifest,records,reviews)
    assert summary['reviewed_acceptable']==40 and summary['expected_runs']==52
    assert not summary['reasons'] and not summary['release_authorized']
    reviews[records[0]['label']]['digest']='previous'
    reviews[records[-1]['label']]['critical']=True
    records[2]['faults']=['failure']
    result=readiness(manifest,records[1:],reviews)
    assert result['reviewed_acceptable']==39 and result['missing_runs']==[(900000,1)]
    assert result['critical'] and result['technical']
    assert readiness(manifest,records,reviews)['missing_grades']==[records[0]['label']]


def test_review_internal_lookup_id_without_failing_public_names_or_rewriting():
    r, manifest = example()
    keys = route_id_pattern({'entities':[
        dict(kind='route',id='en-r8',names={'en':'Winter route'}),
        dict(kind='route',id='north-loop',names={'en':'North-Loop'}),
        dict(kind='route',id='west',names={'en':'Western mountains'})]})
    t = r['dialogue'][0]
    t['output'] = 'North-Loop, west. en-r89'
    assert audit(r,manifest,keys)['faults']==[]
    t['output'] = '冬季路線（EN-R8）'
    assert audit(r,manifest,keys)['faults']==['route_id_review_1']
    assert t['output']=='冬季路線（EN-R8）'


def test_proactive_card_without_text_after_stop_requires_review():
    r, manifest = example()
    r['dialogue'][0].update(communication={'proactive_permission':{'state':'known','value':'declined'}})
    result = dict(status='success',presentation_id='new')
    r['dialogue'].append(dict(job_status='completed',output='',
                              tool_evidence=[dict(name='present',result=result)]))
    assert audit(r,manifest)['faults']==['proactive_after_stop_2']
    result['already_presented']=True
    assert audit(r,manifest)['faults']==[]
