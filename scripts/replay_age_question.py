"""Re-execute the original field choice on the previous and revised scoped catalogues."""
from copy import deepcopy
import json

from beta.catalog_execution import CatalogExecutor
from beta.catalog_service import CatalogService
from beta.db import Base, Record, factory, put
from beta.domain import TripNeeds
from scripts.reviewed_service_trial import FOCUS, TRIAL, read
from beta.config import digest

PREVIOUS = '5d8b59aa99b6314c8369d7b93033768973b16e22f8b45dc9349b2d33ecd6cbbf'


def check(after):
    before=read(TRIAL/PREVIOUS[:12]/'candidate.json')
    tape=read(TRIAL/'flash/focus10/frozen/D/963-B-1.json')
    assert before['trial_only'] and after['trial_only'] and tape['digest']==before['digest']==PREVIOUS
    for version in (before,after):
        assert digest({k:v for k,v in version.items() if k!='digest'})==version['digest']
    turn,=(t for t in tape['dialogue'] if t.get('source_turn')==4)
    op,=(t for t in turn['tool_evidence'] if t['name']=='present' and t['result']['status']=='success')
    original=op['arguments']
    expected=read(FOCUS)['age_boundary']
    changed=[]
    candidate=deepcopy(after['config'])
    for k,line in candidate['delivery_choices']['answers'].items():
        if k.startswith('boundary_age_review_'):
            assert line['text']==expected
            changed.append(k)
            line['text']=before['config']['delivery_choices']['answers'][k]['text']
    assert len(changed)==12 and candidate==before['config']
    assert after['catalog']==before['catalog'] and after['model_spec']==before['model_spec']
    engine,sessions=factory('sqlite://')
    Base.metadata.create_all(engine)

    def deliver(snap,mode,args):
        with sessions() as db:
            trip=put(db,'trip',TripNeeds(customer_id='synthetic').model_dump(mode='json'))
            session=put(db,'session',dict(mode=mode,release_id='r',trip_id=trip.id))
            db.flush()
            executor=CatalogExecutor(db,session,snap,session.revision)
            result=executor.execute('present',args,'sample')
            assert result.get('status')=='success' and not result.get('delivery_confirmed')
            message=db.get(Record,result['message_id']).payload
            assert message.get('asked_for')==['composition']
            return message['content']

    assert deliver(before,'sales',original)==turn['output']
    assert deliver(after,'sales',original)==expected['zh_hant']
    checks=0
    for key in changed:
        line=after['config']['delivery_choices']['answers'][key]
        for mode in line['modes']:
            product=CatalogService(after['catalog'],mode=mode).entities[line['product_id']]
            assert set(line['fact_ids'])<={f['id'] for f in product['facts']}
            for locale,variation in [('zh_hant',dict(display_language='zh',chinese_script='Hant')),
                                     ('zh_hans',dict(display_language='zh',chinese_script='Hans')),
                                     ('en',dict(display_language='en'))]:
                args=dict(kind='reply',reply_fields=['answer.'+key],ids=[line['product_id']],**variation)
                assert deliver(after,mode,args)==expected[locale]
                checks+=1
    engine.dispose()
    return dict(previous=PREVIOUS,updated=after['digest'],changed=len(changed),checks=checks,model_calls=0)


if __name__=='__main__':
    from scripts.reviewed_service_trial import with_focus
    print(json.dumps(check(with_focus())))
