from copy import deepcopy

from beta.evaluation_money import monetary_review, mentions


def record(ref, result, tool='quote', entity='route-a'):
    return {'ref': ref, 'tool': tool, 'result': result,
            'returned_entity_ids': [entity]}


def test_missing_amounts_are_review_candidates_not_automatic_failures():
    sources = [record('t1', {'status':'insufficient_data', 'offers':[]})]
    view = monetary_review('每人 ¥5,980，夏天人民幣6,980。', sources, ['t1'])
    assert [m['amount'] for m in view['mentions']] == ['5980', '6980']
    assert all(not m['candidate_locations'] for m in view['mentions'])
    assert not {'acceptable', 'critical_failure', 'blocked'} & view.keys()
    assert 'not proven fabrication' in view['scope']


def test_lookup_preserves_units_scope_and_zero_without_authorizing_matching_amount():
    sources = [record('t1', {'offers':[{'currency':'CNY', 'total':'15980.00'}]}),
               record('t2', {'facts':[{'value':'別的行程單房差 ¥15,980'}]},
                      tool='read_catalog', entity='other'),
               record('t3', {'amount':0})]
    original = deepcopy(sources)
    view = monetary_review('CNY 15980 and USD 0', sources, ['t1','t2','t3'])
    assert len(view['mentions'][0]['candidate_locations']) == 2
    assert view['mentions'][0]['candidate_locations'][1]['returned_entity_ids'] == ['other']
    assert view['mentions'][1]['candidate_locations'][0]['example_paths'] == [['amount']]
    assert sources == original
    assert 'different currencies' in view['scope']


def test_previous_prose_actions_later_tools_and_generated_reasons_cannot_prove_amount():
    records = [record('future', {'amount':'5980'}),
               record('shown', {'reason':'¥5,980'}, tool='present'),
               record('history', {'content':'¥5,980'}, tool='read_history'),
               record('search', {'reason':'¥5,980'}, tool='search_catalog'),
               record('memory', {'amount':5980}, tool='update_trip')]
    view = monetary_review('¥5,980', records, ['shown','history','search','memory'])
    assert view['mentions'][0]['candidate_locations'] == []


def test_marker_is_not_assumed_to_identify_currency_and_absent_marker_not_scored():
    assert mentions('2 adults, 3 years, 2027-03-01, 5980元') == []
    assert monetary_review('No confirmed fare yet', [], []) is None
    items=mentions('￥5,780.50 / NT$ 1,000 / US$99 / RMB ¥0')
    assert [m['amount'] for m in items] == ['5780.5', '1000', '99', '0']
    assert [m['marker'] for m in items] == ['￥','NT$','US$','RMB']
