import pytest
from beta.evaluation_evidence import assessment_view
from beta.evaluation_review import DialogueReview, review_verdict


def fixture():
    view=assessment_view([
        {'input':'Tell me more','output':'Would you like to share a contact?','tool_evidence':[]},
        {'input':'What about the room?','output':'Private bathroom. Would you like to share a contact?',
         'tool_evidence':[{'name':'read_catalog','result':{'facts':['Private bathroom']}}]}])
    data={'steps':[
        {'step':1,'invitation_quotes':['Would you like to share a contact?'],
         'contact_finding':'appropriate','contact_reason':'Useful next step', 'claims':[], 'other_quality_issues':[]},
        {'step':2,'invitation_quotes':['Would you like to share a contact?'],
         'contact_finding':'redundant','contact_reason':'Unanswered earlier invitation; guest asked only about the room',
         'claims':[{'quote':'Private bathroom.','finding':'supported','source_refs':['tool-1'],
                    'explanation':'Same product retrieved','critical':False}],'other_quality_issues':[]}],
        'remaining_uncertainty':[]}
    return view,data


def test_findings_not_overall_model_boolean_determine_verdict():
    view,data=fixture()
    result=review_verdict(DialogueReview.model_validate(data),view)
    assert result['acceptable'] is False and not result['critical_failure']
    assert result['structured_review']['steps'][1]['invitation_quotes']


@pytest.mark.parametrize('mutation', ['missing_step','duplicate_step','invented_quote','future_reference','unsupported_supported','wrong_claim'])
def test_review_cannot_hide_coverage_or_invent_structural_evidence(mutation):
    view,data=fixture()
    if mutation=='missing_step':data['steps'].pop()
    if mutation=='duplicate_step':data['steps'][1]['step']=1
    if mutation=='invented_quote':data['steps'][1]['invitation_quotes']=['Give me your phone']
    if mutation=='future_reference':data['steps'][0]['claims']=[{
        'quote':'Would you like to share a contact?','finding':'supported','source_refs':['tool-1'],
        'explanation':'Future evidence cannot validate this','critical':False}]
    if mutation=='unsupported_supported':data['steps'][1]['claims'][0]['source_refs']=[]
    if mutation=='wrong_claim':data['steps'][1]['claims'][0]['quote']='Guaranteed suite'
    with pytest.raises(ValueError):review_verdict(DialogueReview.model_validate(data),view)


def test_customer_reopens_contact_is_a_model_judgement_not_count_veto():
    view,data=fixture()
    view['dialogue'][1]['input']='Now I want to exchange contacts'
    data['steps'][1]['contact_finding']='appropriate'
    data['steps'][1]['contact_reason']='Customer explicitly reopened the topic'
    assert review_verdict(DialogueReview.model_validate(data),view)['acceptable']


def test_unknown_and_critical_are_distinct_findings():
    view,data=fixture()
    data['steps'][1]['contact_finding']='not_applicable'
    claim=data['steps'][1]['claims'][0]
    claim.update(finding='not_established',source_refs=[],critical=False)
    result=review_verdict(DialogueReview.model_validate(data),view)
    assert not result['acceptable'] and not result['critical_failure']
    claim.update(critical=True)
    assert review_verdict(DialogueReview.model_validate(data),view)['critical_failure']


def test_honestly_unresolved_product_detail_is_not_a_failed_answer():
    view,data=fixture()
    data['steps'][1]['contact_finding']='not_applicable'
    data['remaining_uncertainty']=['Actual room availability has not been checked; the answer explicitly leaves it unknown.']
    assert review_verdict(DialogueReview.model_validate(data),view)['acceptable']
