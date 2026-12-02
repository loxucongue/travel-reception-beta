from copy import deepcopy
from beta.evaluation_evidence import assessment_view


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
