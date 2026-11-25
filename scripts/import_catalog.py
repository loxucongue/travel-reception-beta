"""Import candidates to the explicitly configured Beta DB, without publishing."""
import json,os,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from beta.db import factory,initialize,Record,put
from beta.catalog_store import import_catalog
from beta.config import seed_config,digest
from sqlalchemy import select

if __name__=='__main__':
    assert os.environ.get('DATABASE_URL'),'Explicit Beta DATABASE_URL required'
    engine,sessions=factory();initialize(engine)
    catalogue_path=Path(os.environ.get('BETA_CATALOG','seed/catalog-separated.json'))
    catalog=json.loads(catalogue_path.read_text(encoding='utf8'))
    materials=json.loads(Path('seed/materials.json').read_text(encoding='utf8'))
    with sessions() as db:
        actor=db.scalar(select(Record).where(Record.kind=='user',Record.payload['role'].as_string()=='admin'))
        assert actor,'Create a Beta administrator first'
        result=import_catalog(db,catalog,materials,actor.id)
        if not result['operator_conflicts']:
            cfg=seed_config();cfg.update(name='全线路迁移候选 · 未审核',destinations=sorted({d for r in catalog['routes'] for d in r['destinations']}),
                route_ids=result['route_records'])
            cfg['tools']=[t for t in cfg['tools'] if t not in ('remember_need','quote','plan_itinerary')]
            cfg['policy'].update(max_rounds=8,timeout_seconds=180,max_output_tokens=4096)
            cfg['provider']=os.environ.get('BETA_IMPORT_MODEL','unconfigured')
            draft_id='catalogue-draft-'+digest({'catalogue':catalog,'materials':materials})[:32]
            draft=db.get(Record,draft_id)
            if not draft:draft=put(db,'draft',cfg,owner=actor.id,id=draft_id)
            result['draft_id']=draft.id
        db.commit();print(json.dumps(result,ensure_ascii=False))
