"""Import the v2 candidate into an existing explicit Beta database; never publish."""
import json
import os
import sys
from pathlib import Path
from sqlalchemy import select

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from beta.db import factory,Record
from beta.bootstrap_catalog import install_candidate


def run():
    if not os.environ.get('DATABASE_URL'):
        raise ValueError('Explicit Beta DATABASE_URL required')
    _,sessions=factory()
    if not os.environ.get('BETA_CATALOG'):
        raise ValueError('Explicit BETA_CATALOG required: legacy 1.0 catalogue retired on 2026-12-06')
    source=Path(os.environ['BETA_CATALOG'])
    with sessions() as db:
        actor=db.scalar(select(Record).where(Record.kind=='user',Record.payload['role'].as_string()=='admin'))
        if not actor:
            raise ValueError('Create a Beta administrator first')
        result=install_candidate(db,source,actor.id)
        db.commit()
    return result


if __name__=='__main__':
    print(json.dumps(run(),ensure_ascii=False))
