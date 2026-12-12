from copy import deepcopy

from beta.advisor_context import advisor_context, guest_focus
from beta.catalog import Catalog, CatalogFact, Entity
from beta.catalog_release import compile_catalog_release, default_configuration


def snapshot():
    source=[{'source_id':'service-sheet','source_kind':'business_document'}]
    routes=[Entity(id=name,kind='route',names={'en': name},status='approved',
        source_version='v1', evidence=source, facts=[
            CatalogFact(id=name+'-terms',key='service',value=value,status='approved',
                        audience='customer',evidence=source)])
        for name,value in [('one','two minimum'),('other','four minimum')]]
    return compile_catalog_release(default_configuration('catalog'),Catalog(entities=routes),trial=True)


def omitted(snap):
    return dict(retrieved_evidence=dict(release_digest=snap['digest'], omitted_reload_if_needed=[
        {'tool':'quote','arguments':{'product_id':'one'},'result':{'amount':'OUTDATED'}},
        {'tool':'read_catalog','previously_read_objects':[{'kind':'route','id':'one'}]}]))


def test_restore_bounded_current_terms_without_promoting_a_previous_query():
    snap=snapshot()
    data=omitted(snap)
    before=deepcopy(data)
    view=advisor_context(snap,'sales',data)
    assert view['products'][0]['facts'][0]['value']=='two minimum'
    assert view['products'][0]['relationships']==['previous_price_lookup_only_not_selected']
    assert 'OUTDATED' not in str(view) and data==before
    assert not advisor_context(snap,'sales',data,max_chars=10)['products']
    data['trip']={'discussing_routes':['other']}
    assert 'two minimum' not in str(advisor_context(snap,'sales',data))


def test_index_alone_stale_versions_or_missing_permissions_do_not_preload():
    snap=snapshot()
    data=omitted(snap)
    data['retrieved_evidence']['omitted_reload_if_needed'].pop(0)
    assert not advisor_context(snap,'sales',data)['products']
    data=omitted(snap)
    data['retrieved_evidence']['release_digest']='stale'
    assert not advisor_context(snap,'sales',data)['products']
    snap['config']['tools'].remove('read_catalog')
    assert not advisor_context(snap,'sales',omitted(snap))['products']


def test_keep_bound_and_original_verb_alongside_invitation_receipt():
    snap=snapshot()
    date={'state':'known','value':{'meaning':'return','place':'','relation':'not_after'},
          'evidence':[{'source_id':'guest','source_kind':'customer_event','quote':'back by Friday'}]}
    data={'trip':{'dates':{'end':date}},'recorded_contact_invitations':[{'source_revision':7}]}
    view=guest_focus(data,snap['config'],'sales')
    first=view['guest_sources'][0]
    assert first['event']=='return' and first['relation']=='not_after' and first['place']==''
    assert first['guest_evidence']['words']=='back by Friday'
    assert view['contact']['last_offer_revision']==7
    assert guest_focus(data,snap['config'],'platform')['contact'].get('blocked')
