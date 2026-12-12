from beta.catalog_service import overnight_sequence


def itinerary(*labels):
    return [{'day':i+1,'overnight':{'state':'unknown' if v is None else 'known','value':v}}
            for i,v in enumerate(labels)]


def test_count_only_adjacent_moving_labels():
    days = itinerary('A','B','A','C','C','C','D','E','D','C',None)
    result = overnight_sequence(days,11)
    assert result['reference_label_changes']==7
    assert result['same_label_as_previous_night_on_days']==[5,6]
    assert result['different_label_from_previous_night_on_days']==[2,3,4,7,8,9,10]


def test_missing_overnights_cannot_be_joined_across_a_gap():
    result = overnight_sequence(itinerary('Shanghai','Wuzhen',None,None,None),5)
    assert result['status']=='insufficient_data'
    assert result['unknown_overnight_after_days']==[3,4]
    assert result['different_label_from_previous_night_on_days']==[2]
    assert result['reference_label_changes'] is None
    assert 'Shanghai' not in str(result)


def test_not_a_nightly_list_or_unverified_labels():
    assert overnight_sequence([],None)['status']=='insufficient_data'
    assert overnight_sequence(itinerary('A','B'),2)['status']=='insufficient_data'
    assert overnight_sequence(itinerary('A','B',None),4)['status']=='insufficient_data'
    rows=itinerary('A','B',None)
    rows[1]['overnight']['state']='inferred'
    assert overnight_sequence(rows,3)['reference_label_changes'] is None
    assert overnight_sequence(itinerary('A','A',None),3)['reference_label_changes']==0


def test_bilingual_display_preserves_missing_nights_and_reference_scope():
    from beta.source_reply import stay_text
    for en in (True,False):
        assert stay_text(overnight_sequence([],None),en) is None
        partial=stay_text(overnight_sequence(itinerary('A','B',None,None,None),5),en)
        assert '3, 4' in partial and '1' not in partial
        complete=stay_text(overnight_sequence(itinerary('A','B','C',None),4),en)
        assert '2' in complete and ('confirmation' if en else '再確認') in complete
