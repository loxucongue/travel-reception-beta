from copy import deepcopy
from scripts.advisor_conversation_methods_20261211 import conversation_methods, CONSULTATION


def test_replaces_only_consultation_preserving_permissions_scope_and_other_methods():
    config={'name':'previous','identity':'advisor','skills':{
        'consultation':{'instructions':'old','summary':'Consult','activate_on':[]},
        'contact':{'instructions':'respect mode'}},
        'modes':{'platform':{'proactive_contact':False}},
        'policy':{'budget':1},'tools':['read_catalog'],'scoped_methods':{'t':{'instructions':'method'}}}
    original=deepcopy(config);candidate=conversation_methods(config)
    assert config==original
    assert candidate['skills']['consultation']['instructions']==CONSULTATION
    candidate['name']=config['name'];candidate['skills']['consultation']['instructions']='old'
    assert candidate==config
