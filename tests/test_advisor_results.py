from copy import deepcopy
from scripts.advisor_results_20261213 import audit, quantiles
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


def test_durations_and_untrusted_text():
    assert quantiles([None,0,2,1])=={'p50':1,'p95':2}
    rendered=turn(dict(input='<script>',output='</pre>',tool_evidence=[]))
    assert '<script>' not in rendered and '&lt;/pre&gt;' in rendered
