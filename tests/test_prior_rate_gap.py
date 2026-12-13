from beta.context import source_context
from beta.db import Base, factory, put
from beta.advisor_context import advisor_context
from test_advisor_continuity_projection import snapshot


def test_gap_restores_only_current_public_terms_not_old_figures_or_selection(tmp_path):
    snap=snapshot()
    engine, sessions=factory('sqlite:///'+(tmp_path/'check.db').as_posix())
    Base.metadata.create_all(engine)
    with sessions() as db:
        put(db,'session',{},id='s')
        put(db,'tool',dict(name='quote',release_digest=snap['digest'],
            arguments={'product_id':'one','party_size':3},
            result={'status':'insufficient_data','quote_kind':'unpriced',
                    'missing':['applicable_recorded_price_band'],'note':'NEVER-REUSE'}),
            owner='s')
        db.commit()
        evidence=source_context(db,'s',snap,mode='sales')
    assert 'NEVER-REUSE' not in str(evidence)
    data={'retrieved_evidence':evidence}
    view=advisor_context(snap,'sales',data)
    assert view['products'][0]['relationships']==['previous_price_lookup_only_not_selected']
    assert view['products'][0]['facts'][0]['value']=='two minimum'
    data['trip']={'discussing_routes':['other']}
    assert 'two minimum' not in str(advisor_context(snap,'sales',data))
    data.pop('trip')
    evidence['release_digest']='not-current'
    assert not advisor_context(snap,'sales',data)['products']
