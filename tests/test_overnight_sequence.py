from beta.catalog_service import overnight_sequence


def itinerary(*labels):
    return [{'day':i+1,'overnight':{'state':'unknown' if v is None else 'known','value':v}}
            for i,v in enumerate(labels)]


def test_outline_exposes_only_its_own_public_daily_activity_references():
    from beta.catalog import Catalog, Entity, CatalogFact
    from beta.catalog_service import CatalogService
    evidence=[dict(source_id='supplier',source_kind='business_document')]
    def entity(key,kind,**values):
        return Entity(id=key,kind=kind,names={'en':key},source_version='1',status='approved',evidence=evidence,**values)
    def fact(key,audience,value):
        return CatalogFact(id=key,key='activities',value=value,status='approved',audience=audience,evidence=evidence)
    unit=entity('day','module',facts=[fact('a','customer','Museum'),fact('b','internal','Hidden')])
    route=entity('r','route',module_ids=['day'])
    other=entity('other','route')
    service=CatalogService(Catalog(entities=[unit,route,other]).model_dump(mode='json'))
    a,b=service.read(['r','other'],['route_outline'])['items']
    assert a['outline_scope']['daily_activities'][0]['activities'][0]['value']=='Museum'
    assert 'Hidden' not in str(a['outline_scope']) and not b['outline_scope']['daily_activities']
    assert 'outline_scope' not in service.read(['r'],['service'])['items'][0]
    assert 'outline_scope' not in service.read(['r'],['itinerary','route_outline'])['items'][0]


def test_count_only_adjacent_moving_labels():
    days = itinerary('A','B','A','C','C','C','D','E','D','C',None)
    result = overnight_sequence(days,11)
    from beta.source_reply import stay_text
    assert '4–6' in stay_text(result,True) and '4–6' in stay_text(result,False)
    assert result['reference_label_changes']==7
    assert result['consecutive_reference_stays']==[dict(first_night=4,last_night=6,nights=3)]
    assert result['different_label_from_previous_night_on_days']==[2,3,4,7,8,9,10]


def test_back_to_back_stays_and_unknown_gaps_preserve_first_night():
    days = itinerary('A','A','B','B',None,None,'B','B',None)
    result = overnight_sequence(days,9)
    assert result['consecutive_reference_stays']==[
        dict(first_night=i,last_night=i+1,nights=2) for i in (1,3,7)]
    assert result['unknown_overnight_after_days']==[5,6]
    assert result['reference_label_changes'] is None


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
