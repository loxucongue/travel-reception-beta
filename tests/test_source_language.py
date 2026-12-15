from beta.config import Mode
from beta.source_reply import simplified, calendar_text, fare_text, stay_text, coverage_line


def test_unpriced_fare_does_not_point_the_guest_to_nonexistent_details():
    missing=dict(quote_kind='unpriced',missing=['applicable_recorded_price_band'])
    assert 'separate check' in fare_text(missing,True)
    assert '核價' in fare_text(missing,False)
    assert '核价' in fare_text(missing,False,True)
    for row in [missing,{},dict(missing=['actual_departure'])]:
        assert '明細' not in fare_text(row,False)
        assert '明细' not in fare_text(row,False,True)
        assert 'below' not in fare_text(row,True)
from beta.presentation_context import model_tool_result


def test_explicit_script_only_changes_chinese_templates():
    standard = Mode(name='general',goal='test')
    assert 'chinese_script' not in standard.model_dump()
    hans = Mode(name='market', goal='test', chinese_script='Hans')
    snap = {'config': {'modes': {'same': standard.model_dump(), 'custom': hans.model_dump()}}}
    assert not simplified(snap,'same') and simplified(snap,'custom')
    assert '團費' in fare_text({},False)
    assert '团费' in fare_text({},False,True)
    assert fare_text({},True,True)==fare_text({},True)
    assert '核实' in stay_text({'unknown_overnight_after_days':[3]},False,True)
    fact={'value':'經核准原文'}
    assert coverage_line('excluded',fact,'zh',True)=='团费未含 經核准原文'
    result=dict(status='success',start='2027-01-07',end='2027-01-14',inclusive_calendar_days=8,calendar_record_id='abc')
    preview=model_tool_result('calculate_dates',{},result,snapshot=snap,mode='custom')
    assert preview['automatic_text_preview']['zh']==calendar_text(result,False,True)
    assert '共 8 天' in calendar_text(result,False,True)
    assert calendar_text(result,True,True)==calendar_text(result,True)
    row=dict(group_type='private',unit='person',party_min=2,party_max=3,amount=8200,currency='CNY',applies_when={'children':0})
    assert '2–3 位成人包团，每位 CNY 8200' in fare_text({'offers':[row]},False,True)
    assert '8200' not in fare_text({'offers':[dict(row,applies_when={})]},False,True)
