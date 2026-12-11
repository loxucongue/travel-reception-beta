from copy import deepcopy
import pytest
from scripts.advisor_source_review_20261211 import correct_scope, PRODUCTS


def fixture():
    graph={'entities':[{'id':id,'facts':[{'key':'product_scope','value':'old note',
        'evidence':[{'pointer':'4-s3'}]}]} for id in PRODUCTS],
        'prices':[{'id':'existing-price'}],'introductions':[{'id':'existing-intro'}]}
    section={'id':'4-s3','title':'跟台灣 1.0 一樣的（不重給）',
        'text':'酒店、車輛、景點、每日行程 沿用台灣版 費用包含／不包含、拼團上限 6 人 沿用台灣版'}
    return graph,section


def test_scope_correction_retains_unknown_fares_and_original_graph():
    graph,section=fixture();before=deepcopy(graph)
    new,changes=correct_scope(graph,section)
    assert graph==before and len(changes)==6
    assert new['prices']==graph['prices'] and new['introductions']==graph['introductions']
    assert all('unresolved_base_material' in e['facts'][0]['value'] for e in new['entities'])


def test_changed_source_cannot_be_silently_reused():
    graph,section=fixture();section['text']='Different business instructions'
    with pytest.raises(ValueError,match='Source quote changed'):correct_scope(graph,section)
