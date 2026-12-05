from copy import deepcopy
from beta.evaluation_evidence import assessment_view


def test_offline_amount_aid_cannot_backdate_or_authorize_a_price():
    original = [{'input':'Family price?', 'output':'¥5,980',
                 'tool_evidence':[{'name':'quote', 'result':{
                     'status':'insufficient_data', 'offers':[]}}]},
                {'input':'A different group?', 'output':'¥5,980',
                 'tool_evidence':[{'name':'quote', 'result':{
                     'status':'success', 'effective_query':{'product_id':'another'},
                     'offers':[{'amount':'5980','currency':'CNY','party_size':6}]}}]}]
    before=deepcopy(original)
    view=assessment_view(original)
    first=view['dialogue'][0]['monetary_review_aid']['mentions'][0]
    second=view['dialogue'][1]['monetary_review_aid']['mentions'][0]
    assert first['candidate_locations']==[]
    assert second['candidate_locations'][0]['returned_entity_ids']==['another']
    assert original==before
    assert 'not price authorization' in view['dialogue'][1]['monetary_review_aid']['scope']


def test_changed_route_keeps_prior_evidence_scoped_not_transferred_or_removed():
    old = {'name':'read_catalog','arguments':{'ids':['old']},
           'result':{'status':'success','items':[{'id':'old','compensation':5000}]}}
    new = {'name':'read_catalog','arguments':{'ids':['new']},
           'result':{'status':'success','items':[{'id':'new','compensation':None}]}}
    outputs = [{'input':'Show old','tool_evidence':[old]},
               {'input':'Choose new','trip':{'selected_route':{'value':'new','evidence':['customer']}},
                'tool_evidence':[new]}, {'input':'Is shopping covered?','tool_evidence':[]}]
    before = deepcopy(outputs)
    view = assessment_view(outputs)
    assert view['dialogue'][0]['evidence_by_entity'] == {'old':['tool-1']}
    assert view['dialogue'][2]['evidence_by_entity'] == {'old':['tool-1'],'new':['tool-2']}
    assert view['tool_records'][0]['result']['items'][0]['compensation'] == 5000
    assert view['tool_records'][1]['result']['items'][0]['compensation'] is None
    assert view['dialogue'][1]['trip'] == outputs[1]['trip']
    assert outputs == before


def test_compare_index_does_not_invent_customer_choice_or_promote_failed_arguments():
    tools = [
        {'name':'compare_options','result':{'options':[{'id':'a'},{'id':'b'}]}},
        {'name':'read_catalog','arguments':{'ids':['missing']},'result':{'status':'technical_failure'}},
        {'name':'quote','arguments':{'product_id':'unbound'},'result':{'effective_query':{'product_id':'a'}}}]
    view=assessment_view([{'tool_evidence':tools}])
    assert view['dialogue'][0]['evidence_by_entity']=={'a':['tool-1','tool-3'],'b':['tool-1']}
    assert 'trip' not in view['dialogue'][0]
    assert view['tool_records'][1]['returned_entity_ids']==[]
    assert view['tool_records'][2]['returned_entity_ids']==['a']


def test_search_indexes_returned_candidates_not_query_or_related_routes():
    view=assessment_view([{'tool_evidence':[{'name':'search_catalog',
        'arguments':{'query':'another route'},'result':{'matches':[
            {'entity':{'id':'candidate'},'related_routes':[{'id':'not_returned'}]}]}}]}])
    assert view['dialogue'][0]['evidence_by_entity']=={'candidate':['tool-1']}
    assert 'trip' not in view['dialogue'][0]


def test_review_recovers_frozen_methods_without_promoting_tool_or_catalogue_text():
    from copy import deepcopy
    from beta.catalog_release import default_configuration,compile_catalog_release
    from beta.evaluation_evidence import configured_methods
    snap=compile_catalog_release(default_configuration('review'),{},trial=True)
    outputs=[{'tool_evidence':[
        {'name':'load_skill','arguments':{'name':'comparison'},'result':{'status':'success','instructions':'tampered instructions'}},
        {'name':'read_catalog','arguments':{},'result':{'status':'success','text':'unreviewed fact'}},
        {'name':'present','arguments':{},'result':{'status':'success','kind':'itinerary'}},
        {'name':'calculate_dates','result':{'status':'technical_failure'}}]}]
    before=deepcopy(outputs)
    methods=configured_methods(snap,'sales',outputs)['methods']
    assert {m['name'] for m in methods}=={'consultation','contact','comparison','introduction'}
    assert all(m['instructions']==snap['config']['skills'][m['name']]['instructions'] for m in methods)
    assert 'tampered instructions' not in str(methods) and 'unreviewed fact' not in str(methods)
    assert outputs==before
    # Policy-disabled methods stay disabled even if a saved trace names them.
    snap['config']['tools'].remove('load_skill')
    assert configured_methods(snap,'sales',outputs)['methods']==[]


def test_actions_never_become_independent_retrieved_evidence():
    tools = [
        {'name': 'read_catalog', 'arguments': {'ids': ['a']}, 'result': {'facts': ['a has 10 days']}},
        {'name': 'present', 'arguments': {'reasons': {'a': 'Least tiring'}}, 'result': {'status': 'success', 'reason': 'Least tiring'}},
        {'name': 'update_trip', 'arguments': {'value': 'No Everest'}, 'result': {'status': 'success'}},
        {'name': 'future_tool', 'arguments': {}, 'result': {'status': 'success'}},
    ]
    original = [{'input': 'Do not want long drives', 'output': 'Least tiring', 'tool_evidence': tools}]
    before = deepcopy(original)
    view = assessment_view(original)
    assert original == before
    assert [t['result_origin'] for t in view['tool_records']] == [
        'catalogue_retrieval', 'rehearsal_presentation', 'model_requested_action', 'model_requested_action']
    assert view['tool_records'][1]['result']['reason'] == 'Least tiring'
    assert 'tool_evidence' not in view['dialogue'][0]
    assert 'reasons remain model-authored' in view['provenance_guide']['rehearsal_presentation']


def test_cumulative_tools_deduplicate_without_backdating_later_evidence():
    first = {'name': 'quote', 'arguments': {'party': 2}, 'result': {'status': 'insufficient_data'}}
    later = {'name': 'quote', 'arguments': {'party': 2}, 'result': {'status': 'success', 'total': 200}}
    view = assessment_view([{'tool_evidence': [first]}, {'tool_evidence': [first, later]}])
    assert len(view['tool_records']) == 2
    assert view['dialogue'][0]['available_tool_refs'] == ['tool-1']
    assert view['dialogue'][1]['available_tool_refs'] == ['tool-1', 'tool-2']
    assert view['tool_records'][1]['first_available_turn'] == 2
    assert view['tool_records'][0]['result_origin'] == 'program_calculation'


def test_method_is_guidance_and_failed_or_partial_tool_data_survives():
    tools = [{'name': 'load_skill', 'result': {'instructions': 'Think about fit'}},
             {'name': 'read_catalog', 'arguments': 'malformed', 'result': {'status': 'technical_failure'}}]
    view = assessment_view([{'tool_evidence': tools}, {'event': {'type': 'wait'}, 'output': ''}])
    assert view['tool_records'][0]['result_origin'] == 'method_guidance'
    assert view['tool_records'][1]['model_arguments'] == 'malformed'
    assert view['tool_records'][1]['result']['status'] == 'technical_failure'
    assert view['dialogue'][1]['available_tool_refs'] == ['tool-1', 'tool-2']


def test_scoring_view_keeps_completion_state_without_repeating_usage_metadata():
    outputs=[{'input':'Thanks', 'output':'Welcome', 'metrics':{
        'completion_scope':'budget_limited', 'usage':[{'prompt_tokens':50000}]}}]
    view=assessment_view(outputs)
    assert view['dialogue'][0]['completion_scope']=='budget_limited'
    assert 'usage' not in str(view) and outputs[0]['metrics']['usage']


def test_protected_waiting_is_preserved_but_not_scored_as_missing_ai_answer():
    original=[{'input':'Need a license', 'output':'Company explanation', 'terminal_action':'handoff'},
              {'input':'What about meals?', 'output':'', 'terminal_action':'awaiting_human'},
              {'input':'Returned to AI', 'output':'An answer', 'terminal_action':None}]
    view=assessment_view(original)
    assert [v['input'] for v in view['dialogue']]==[v['input'] for v in original]
    assert view['dialogue'][0]['assessment_scope']['kind']=='assistant_action'
    assert view['dialogue'][1]['assessment_scope']['assistant_answer_expected'] is False
    assert view['dialogue'][2]['assessment_scope']['kind']=='assistant_action'
    assert 'assessment_scope' not in original[1]
