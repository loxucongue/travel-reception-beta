from scripts.population_evidence import full_source_recordings


def test_cross_runner_result_identity_and_full_order_are_required():
    cases = [{'id':'a','turns':['first','correction']}, {'id':'b','turns':['other']}]
    def result(case_id, texts):
        return {'case_id':case_id,'dialogue':[{'input':text} for text in texts]}
    records = iter([
        ('population',result('a',['first','correction'])),
        ('final-runner',result('a',['first','correction'])),
        ('rewritten',result('a',['first','alternative'])),
        ('reversed',result('a',['correction','first'])),
        ('extra',result('a',['first','correction','extra'])),
        ('wrong-id',result('elsewhere',['first','correction'])),
        ('partial-one',result('b',[])),
    ])
    assert full_source_recordings(cases,records)=={'a':['population','final-runner']}


def test_never_concatenates_partial_runs_or_accepts_empty_source():
    cases=[{'id':'a','turns':['one','two']},{'id':'empty','turns':[]}]
    records=[('v1',{'case_id':'a','dialogue':[{'input':'one'}]}),
             ('v2',{'case_id':'a','dialogue':[{'input':'two'}]}),
             ('empty',{'case_id':'empty','dialogue':[]})]
    assert full_source_recordings(cases,records)=={}


def test_recorded_human_wait_or_failed_quality_is_not_an_accepted_answer():
    payload={'case_id':'a','dialogue':[{'input':'help','terminal_action':'awaiting_human','output':None},
                                     {'background_task':{'status':'failed'}}],
             'model_assessment':{'acceptable':False,'critical_failure':True}}
    assert full_source_recordings([{'id':'a','turns':['help']}],[('record',payload)])=={'a':['record']}


def test_claimed_count_or_good_score_cannot_replace_original_input_evidence():
    payload={'case_id':'a','customer_turns_recorded':2,'customer_turns_expected':2,
             'model_assessment':{'acceptable':True},'dialogue':[{'input':'one'}]}
    assert full_source_recordings([{'id':'a','turns':['one','two']}],[('record',payload)])=={}
