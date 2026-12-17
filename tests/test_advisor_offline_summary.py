"""Developer-selected actions must not count as successful model judgements."""
import json
import pytest

from scripts.advisor_offline_summary import verify
from scripts.advisor_offline_wire import unpack


def sample():
    tags=dict(runtime='version',release='config',developer_selected=True,provider_calls=0,customer_sends=0)
    trial=dict(**tags,travel={'work':{'clauses':['a','b'],'without_actions':0,'with_actions':2,'state':'pending'}},
               sales={'refusal':{'option_removed':True,'question_count':0},
                      'offer':{'duplicate_prevented':True,'offer_count':0,'question_count':1}},products={})
    wire=dict(**tags,paths=[dict(case=1908,turn=3,path='selected',invitation_withdrawn=True)])
    for n,t,name in [(870,4,'quote'),(1674,3,'timing'),(1813,2,'season'),(91006,1,'meal')]:
        dest=trial['travel' if name=='timing' else 'products']
        dest[name]={'display':name,'evidence':{name:{}}}
        wire['paths'].append(dict(case=n,turn=t,path='selected',fields=[name],display=name))
        if n in (1674,91006):
            wire['paths'].append(dict(case=n,turn=t,path='free_text',unsupported_claim_still_possible=True))
    return trial,wire


def test_only_an_explicitly_identified_offline_comparison_can_be_attached():
    verify(*sample(),'config','version')


@pytest.mark.parametrize('change',('scope','paid','live','code','release','drop_control','improve_control',
                                  'duplicate','swapped','refusal','invite','work'))
def test_incomplete_or_rewritten_controls_cannot_be_published_as_proof(change):
    t,w=sample()
    if change=='scope': w['developer_selected']=False
    if change=='paid': t['provider_calls']=1
    if change=='live': w['customer_sends']=1
    if change=='code': t['runtime']='different'
    if change=='release': w['release']='previous'
    if change=='drop_control': w['paths'].pop()
    if change=='improve_control': w['paths'][-1]['unsupported_claim_still_possible']=False
    if change=='duplicate': w['paths'].append(w['paths'][0])
    if change=='swapped': t['products']['meal']['display']='another product'
    if change=='refusal': t['sales']['refusal']['question_count']=1
    if change=='invite': t['sales']['offer']['offer_count']=1
    if change=='work': t['travel']['work']['without_actions']=2
    with pytest.raises(ValueError):
        verify(t,w,'config','version')


def test_only_tool_sources_enter_the_proof_even_across_compressed_messages():
    prompt={'role':'user','content':'fake'}
    contents=[{'data':{'service':'here'},'tool_values_by_ref':{'v1':'scope'}},
              {'data':[{'tool_value_ref':'v1'}],'tool_values_by_ref':{}}]
    projected=unpack([prompt]+[dict(role='tool',content=json.dumps(item)) for item in contents])
    assert projected==[{'service':'here'},['scope']]
