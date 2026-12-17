"""No private customer material or provider required for the evidence checks."""
from copy import deepcopy
from pathlib import Path

import pytest

from scripts import advisor_offer_sequence as flow
from scripts.advisor_trial_identity import file_digest, reconstruct


def sample(monkeypatch):
    evidence={'request':'pinned'}
    monkeypatch.setattr(flow,'original_context',lambda:evidence)
    monkeypatch.setattr(flow,'fixture',lambda _:Path(__file__))
    calls=[]
    for step,count in [(1,7),(2,2),(3,3),(4,3),('followup',4),(5,1)]:
        row={'step':step,'calls':[{} for _ in range(count)]}
        if step!='followup':
            row['invites']=0
        calls.append(row)
    calls[-1]['calls'][0]=dict(proof=None,example=True,price=True,action={'kind':'consultation'},
        product='au-cn-p11',previous_to_check=4,focus_options=['line'],tool_options=['line'])
    ask=deepcopy(calls)
    ask[-1]['invites']=1
    return {'release':'test','runtime':'local','source':flow.hashed(Path(flow.__file__)),
            'sale_hash':flow.digest({}),'fixture':flow.hashed(Path(__file__)),
            'historical':dict(evidence),'developer_selected':True,'provider_calls':0,
            'customer_sends':0,'controls':{'ask':ask,'wait':calls}}


def test_wait_and_explicit_contact_share_the_same_history(monkeypatch):
    flow.validate(sample(monkeypatch),'test','local',{})


@pytest.mark.parametrize('change', ('no_followup','no_wait','paid','sent','new_fixture','receipt',
                        'no_price','no_example','no_contact','tool_hidden','early','not_recorded',
                        'inconsistent','no_choice','historical'))
def test_reject_incomplete_or_misrepresented_offline_control(monkeypatch,change):
    data=sample(monkeypatch)
    ask=data['controls']['ask']
    end=ask[-1]['calls'][0]
    if change=='no_followup': ask.pop(4)
    if change=='no_wait': del data['controls']['wait']
    if change=='paid': data['provider_calls']=1
    if change=='sent': data['customer_sends']=1
    if change=='new_fixture': data['fixture']='altered'
    if change=='receipt': end['proof']=True
    if change=='no_price': end['price']=False
    if change=='no_example': end['example']=False
    if change=='no_contact': end['focus_options']=[]
    if change=='tool_hidden': end['tool_options']=[]
    if change=='early': ask[1]['invites']=1
    if change=='not_recorded': ask[-1]['invites']=0
    if change=='inconsistent': ask[2]['calls'][0]['price']=True
    if change=='no_choice': data['developer_selected']=False
    if change=='historical': data['historical']['request']='changed'
    with pytest.raises(ValueError):
        flow.validate(data,'test','local',{})


def recipe():
    source={'beta/a.py':b'one\ntwo\n','beta/b.py':b'three\n'}
    actual={'beta/a.py':b'one\r\ntwo\r\n','beta/b.py':source['beta/b.py']}
    row={'count':2,'git_bytes_sha256':file_digest(source),'crlf':['beta/a.py'],
         'runtime_sha256':file_digest(actual)}
    return source,actual,row


def test_newlines_restore_the_reviewed_bytes_without_touching_input():
    source,actual,row=recipe()
    assert reconstruct(source,row)==actual
    assert source['beta/a.py']==b'one\ntwo\n'


@pytest.mark.parametrize('change', ('edit','missing','new','unlisted','recipe','duplicate','hash'))
def test_newline_recipe_cannot_authorize_another_runtime(change):
    source,_,row=recipe()
    if change=='edit': source['beta/b.py']+=b' '
    if change=='missing': source.pop('beta/b.py')
    if change=='new': source['beta/c.py']=b''
    if change=='unlisted': row['crlf'].append('beta/c.py')
    if change=='recipe': row['crlf'].clear()
    if change=='duplicate': row['crlf'].append('beta/a.py')
    if change=='hash': row['runtime_sha256']='0'*64
    with pytest.raises(ValueError):
        reconstruct(source,row)
