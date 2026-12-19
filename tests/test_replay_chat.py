import hashlib
import json

import pytest

from scripts.replay_chat import build, clean, historical, replay


def test_original_timeline_excludes_notes_and_unattributed_messages():
    guest=dict(attribution='customer',direction='incoming',timestamp='2026-12-14T01:02:00Z',
               text='Call +1 202 555 0146',private=False,attachment_count=1)
    case=dict(privacy_review='reviewed',timeline=[
        guest,dict(guest,private=True,text='hidden'),dict(guest,attribution='unknown'),
        dict(guest,attribution='inferred_human',direction='outgoing',text='Hi',attachment_count=0)])
    out=historical(case)
    assert len(out['turns'])==2 and 'hidden' not in str(out) and '0146' not in str(out)
    assert out['turns'][0]['items'][1]==dict(missing=1) and out['turns'][1]['who']=='advisor'
    assert out['turns'][0]['at'].endswith('09:02')
    assert '2027-03-21' in clean('2027-03-21')
    with pytest.raises(ValueError):
        historical(dict(case,privacy_review='pending'))


def test_display_receipts_belong_to_visible_turn_not_plans_or_private_metadata(tmp_path):
    photo=b'\xff\xd8\xffmock-photo'
    key=hashlib.sha256(photo).hexdigest()
    (tmp_path/key).write_bytes(photo)
    result=dict(status='success',kind='introduction',presentation_id='one',delivery_confirmed=False,
                items=[dict(kind='material',material_id='poster'),dict(kind='text',value='Hello')])
    shown=dict(name='present',result=result)
    turn=dict(input='Question',output='Answer',tool_evidence=[
        dict(name='read_catalog',result=result),dict(shown,result=dict(result,status='failed')),
        dict(shown,result=dict(result,already_presented=True)),shown,shown])
    materials={'poster':dict(sha256=key,status='approved')}
    images={}
    rows=replay(dict(dialogue=[turn],tail={'events':0},customer_tape_complete=True),images,materials,tmp_path)
    assert rows[0]['items']==[dict(image=key),dict(text='Hello'),dict(text='Answer')]
    assert list(images)==[key]
    with pytest.raises(ValueError, match='Unapproved material'):
        replay(dict(dialogue=[turn]),images,{'poster':dict(sha256=key,status='pending')},tmp_path)
    (tmp_path/key).write_bytes(b'broken')
    with pytest.raises(ValueError):
        replay(dict(dialogue=[turn]),{},materials,tmp_path)


def test_reviewed_card_replays_only_the_ordered_public_items(tmp_path):
    materials={}
    for mid in ('map','scene'):
        data=b'\xff\xd8\xff'+mid.encode()
        sha=hashlib.sha256(data).hexdigest()
        materials[mid]=dict(sha256=sha,status='approved')
        (tmp_path/sha).write_bytes(data)
    card=dict(material_ids=['scene','map'],reason='internal combined',summary='internal',
              material_references=[dict(id='map',caption='internal.jpg')],
              display_items=[dict(kind='material',material_id='map'),
                             dict(kind='text',value='First stop'),
                             dict(kind='material',material_id='scene'),
                             dict(kind='text',value='Contact guest@example.com')])
    ordinary=dict(reason='Other recommendation',material_ids=[])
    show=dict(name='present',result=dict(status='success',kind='recommendation',presentation_id='one',
                                         cards=[card,dict(card,display_items=[]),ordinary]))
    tape=dict(dialogue=[dict(input='Details?',tool_evidence=[show,show])])
    items=replay(tape,{},materials,tmp_path)[0]['items']
    assert items==[dict(image=materials['map']['sha256']),dict(text='First stop'),
                   dict(image=materials['scene']['sha256']),dict(text='Contact 〔邮箱已隐藏〕'),
                   dict(text='Other recommendation')]
    materials['scene']['status']='pending'
    with pytest.raises(ValueError,match='Unapproved material'):
        replay(tape,{},materials,tmp_path)


def test_quotation_requires_visible_receipt_and_matching_source(tmp_path):
    quote=dict(name='quote',record_id='rate',result=dict(
        conditional_offers=[dict(amount='900',currency='CNY',unit='person',party_min=3,internal='secret')]))
    display=dict(name='present',result=dict(status='success',kind='reply',quote_source_id='rate',
                                            presentation_id='shown'))
    turns=replay(dict(dialogue=[dict(input='...',tool_evidence=[quote]),
                                 dict(input='?',tool_evidence=[display])]),{}, {},tmp_path)
    assert not turns[0]['items']
    assert turns[1]['items'][0]['prices'][0]['amount']=='900' and 'secret' not in str(turns)
    assert turns[-1]['event'].startswith('演练中断')


def test_report_escapes_scripts_and_loads_no_raw_model_data(tmp_path):
    def save(path,value):
        path.write_text(json.dumps(value),'utf8')
    folder=tmp_path/'test'/'D'
    folder.mkdir(parents=True)
    case=dict(source_conversation_id=1,privacy_review='synthetic_no_personal_data',turns=['123'])
    save(folder.parent/'manifest.json',dict(cases=[case],digest='digest'))
    save(folder/'catalog.json',dict(materials=[]))
    save(folder/'1-B-1.json',dict(digest='digest',dialogue=[
        dict(input='</script><script>alert(1)</script>',output='ok',trip={'internal':'PRIVATE'},tool_evidence=[])]))
    index=tmp_path/'review.json'
    save(index,dict(threads=[dict(id=1,name='Trial',versions=[dict(file='test/D/1-B-1.json',label='A',
                                    status='warn',summary='review',notes=[])])]))
    html=build(index,tmp_path).read_text('utf8')
    assert '</script><script>alert' not in html and 'PRIVATE' not in html
    assert '__CHAT_JSON__' not in html and 'alert(1)' in html
