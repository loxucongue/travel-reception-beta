from beta.advisor_context import service_evidence


def test_saved_question_does_not_turn_previous_experience_into_a_reservation():
    args = dict(field='concerns',source_id='u',quote='I liked that place last time')
    result = dict(status='success',desk_request={'status':'pending'})
    evidence = service_evidence('update_trip',args,result,{}, {})
    assert evidence['guest_reference']['event']=='u'
    assert evidence['guest_reference']['words']==args['quote']
    assert not evidence['desk_note']['checking_started']
    assert 'guest_reference' not in service_evidence('update_trip',dict(args, feedback='resolved'), result,{}, {})
    assert not service_evidence('update_trip',args,{'status':'not_applicable'}, {}, {})
