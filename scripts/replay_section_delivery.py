"""Replay original invalid attempts and audit scoped delivery, without network or writes to the trial."""
import json
from collections import Counter
from sqlalchemy import select

from beta.advisor_delivery import visible_contracts
from beta.catalog_execution import CatalogExecutor
from beta.catalog_release import release_tool_contracts
from beta.catalog_service import CatalogService
from beta.db import factory, Base, Record, put
from beta.domain import TripNeeds
from beta.presentation_context import model_tool_result
from beta.turn_brief import decode_action, tool_menu
from scripts.reviewed_service_trial import TRIAL, build, read
from scripts.replay_fare_terms import BATCHES


def check():
    snap=build()
    cfg=snap['config']
    rows=[]
    for stage in BATCHES:
        for src in sorted((TRIAL/'flash'/stage/'points').glob('*/result.json')):
            for t in read(src)['tool_evidence']:
                if t['name']=='show_detail':
                    assert t['result']['status']=='invalid_arguments'
                    rows.append(json.loads(t['arguments']))
    assert Counter(a['section'] for a in rows)=={'extra_rongbuk':7,'share_overview':4}
    engine,sessions=factory('sqlite://')
    Base.metadata.create_all(engine)
    def executor(db,mode):
        trip=put(db,'trip',TripNeeds(customer_id='synthetic').model_dump(mode='json'))
        session=put(db,'session',dict(mode=mode,release_id='r',trip_id=trip.id))
        db.flush()
        return CatalogExecutor(db,session,snap,session.revision)
    def deliver(db,mode,data):
        offered=tool_menu(visible_contracts(release_tool_contracts(snap),cfg,mode,{}),cfg,{})
        name,args,error=decode_action('show_detail',data,offered,cfg)
        assert name=='present' and not error
        agent=executor(db,mode)
        result=agent.execute(name,args,'first')
        assert result['status']=='success' and result['presentation_id']
        saved=db.get(Record,result['presentation_id']).payload
        assert saved['detail']['key']==data['section'] and saved['cards'][0]['reason']
        assert saved.get('requested_script')==data.get('chinese_script')
        assert agent.execute(name,args,'retry').get('already_presented')
        assert len(db.scalars(select(Record).where(Record.kind=='presentation')).all())==1
        return saved
    for data in rows:
        with sessions() as db:
            saved=deliver(db,'sales',data)
            if data['section']=='share_overview':
                assert len(saved['detail']['fact_ids'])==4
            assert len(saved['cards'][0]['material_references'])==2
    blocked=0
    for mode in cfg['modes']:
        product='au-cn-p11'
        row=cfg['delivery_choices']['sections']['extra_rongbuk']
        with sessions() as db:
            agent=executor(db,mode)
            args=dict(kind='recommendation',ids=[product],display_language='en',
                      material_ids=row['material_ids'],reasons={product:'Unsupported identification.'})
            assert agent.execute('present',args,'manual')['reason']=='reviewed_photo_required'
            assert not db.scalar(select(Record).where(Record.kind=='presentation'))
            blocked+=1
            res=agent.execute('present',dict(kind='recommendation',ids=[product],
                            display_language='zh',detail_key='extra_rongbuk'),'lookup')
            assert (res.get('status')=='success')==(mode in row['modes'])
            if mode=='au_chinese':
                res=agent.execute('present',dict(kind='recommendation',ids=[product],
                                display_language='zh',detail_key='extra_rongbuk_cn'),'cn')
                assert res['cards'][0]['reason'].startswith('这两张')
        svc=CatalogService(snap['catalog'],mode=mode)
        if product in svc.entities:
            item=svc.entities[product]
            view=model_tool_result('read_catalog',dict(ids=[product],dimensions=['materials']),
                     dict(status='success',items=[item]),snapshot=snap,mode=mode)
            projected=view['items'][0]
            assert 'material_references' not in projected and 'single_image_option' not in projected
            assert ('extra_rongbuk' in projected.get('picture_sections',{}))==(mode in row['modes'])
        for lang in ('zh','en'):
            for subject in ('route','room'):
                with sessions() as db:
                    data=dict(product_id='winter-harbin-9',section='extra_winter_'+subject+'_'+lang,
                              display_language=lang)
                    proof=deliver(db,mode,data)['detail']
                    if subject=='room':
                        assert proof['material_ids']==['m-e6d6b4c1754bb41f5f096804']
                    else:
                        assert proof['material_ids']==[
                            'm-5576652f6cdf0803bd39dd45' if lang=='zh' else 'm-40479898e23178bfee814e8c',
                            'm-300c71bd671def87a6604549']
    engine.dispose()
    return dict(trial=snap['digest'],original_failures=len(rows),display_receipts=len(rows),
                unreviewed_photo_blocks=blocked,winter_checks=len(cfg['modes'])*4)


if __name__=='__main__':
    print(json.dumps(check()))
