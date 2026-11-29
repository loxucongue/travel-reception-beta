import json
import pytest
from sqlalchemy import create_engine,select
from sqlalchemy.orm import Session
from beta.db import Base,Record,Job,put
from beta.bootstrap_catalog import install_candidate
from beta.catalog_release import ReceptionConfiguration,compile_catalog_release
from test_catalog_v2 import entity


def test_seed_is_unconfigured_candidate_idempotent_and_preserves_edits(tmp_path):
    engine=create_engine('sqlite://');Base.metadata.create_all(engine)
    path=tmp_path/'catalog.json'
    path.write_text(json.dumps({'entities':[entity().model_dump(mode='json')]}))
    with Session(engine) as db:
        put(db,'cost_ledger',{'spent':12},id='budget')
        first=install_candidate(db,path);db.commit()
        catalog=db.get(Record,first['catalog_id']);draft=db.get(Record,first['draft_id'])
        assert catalog.payload['entities'][0]['status']=='imported'
        cfg=ReceptionConfiguration.model_validate(draft.payload)
        assert cfg.provider=='unconfigured' and cfg.catalog_id==catalog.id
        assert compile_catalog_release(draft.payload,catalog.payload,trial=True)['schema_version']==2
        with pytest.raises(ValueError):compile_catalog_release(draft.payload,catalog.payload)
        catalog.payload={**catalog.payload,'entities':[{**catalog.payload['entities'][0],'summary':'operator edit'}]}
        db.commit()
        second=install_candidate(db,path);db.commit()
        assert second['status']=='already_installed'
        assert catalog.payload['entities'][0]['summary']=='operator edit'
        assert db.get(Record,'budget').payload=={'spent':12}
        assert not list(db.scalars(select(Job)))
        assert not list(db.scalars(select(Record).where(Record.kind.in_(['release','deployment','knowledge','route']))))
        path.write_text(json.dumps({'entities':[{**entity().model_dump(mode='json'),'source_version':'v2'}]}))
        # Changed source creates an independent candidate instead of overwriting reviewed data.
        third=install_candidate(db,path);db.commit()
        assert third['catalog_id']!=first['catalog_id']
        assert catalog.payload['entities'][0]['summary']=='operator edit'
