import pytest
from scripts.run_lifecycle_population import recorded_all_source_inputs,recorded_source_prefix


@pytest.mark.parametrize('inputs,complete,prefix',[
    (['First','Corrected'],True,2),
    (['First','Different diagnostic question'],False,1),
    (['First'],False,1),
    (['First','Corrected','Extra input'],False,2),
    (['Corrected','First'],False,0),
    ([],False,0),
])
def test_full_recording_requires_exact_source_sequence(inputs,complete,prefix):
    source={'turns':['First','Corrected']}
    result={'dialogue':[{'input':text,'output':'synthetic'} for text in inputs]+[
        {'background_task':{'status':'completed'}}]}
    assert recorded_all_source_inputs(source,result) is complete
    assert recorded_source_prefix(source,result)==prefix


def test_recorded_inputs_do_not_claim_successful_customer_answers():
    source={'turns':['Question']}
    result={'dialogue':[{'input':'Question','terminal_action':'awaiting_human','output':None}]}
    assert recorded_all_source_inputs(source,result)
    assert not recorded_all_source_inputs({'turns':[]},{'dialogue':[]})
