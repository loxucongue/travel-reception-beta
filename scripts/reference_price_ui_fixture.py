"""Local UI fixture: real reference-price tool records, no model or live channel."""
from scripts.lifecycle_ui_fixture import app, sessions, snapshot
from beta.db import Record
from beta.catalog_execution import CatalogExecutor

with sessions() as db:
    for route,group in [('yunnan_tw_8d','shared'),('beijing_micro_5d','private')]:
        session=db.get(Record,'preview-'+route)
        CatalogExecutor(db,session,snapshot,session.revision).execute('quote',{
            'product_id':route,'departure':'2027-03-15','party_size':2,
            'children':0,'group_type':group},'reference-price-'+route)
    db.commit()
