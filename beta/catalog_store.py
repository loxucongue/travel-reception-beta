"""Idempotent, non-destructive candidate imports with operator-edit protection."""
import hashlib
from beta.config import digest
from beta.db import Record,put
from beta.domain import DOCUMENT_TYPES


def document_id(kind,canonical):
    return kind+'-'+hashlib.sha256(canonical.encode()).hexdigest()[:32]


def import_catalog(db,catalog,materials,owner):
    report={'created':0,'unchanged':0,'updated':0,'operator_conflicts':[],'route_records':[]}
    routes=[];scenarios=[]
    for route in catalog['routes']:
        cases=[{**s,'id':route['id']+'::'+s['id']} for s in route['scenarios']]
        scenarios.extend(cases)
        routes.append({**route,'scenario_ids':[s['id'] for s in cases]})
    for kind,items in [('route',routes),('offer',catalog['offers']),('material',materials),('scenario',scenarios)]:
        for item in items:
            value=DOCUMENT_TYPES[kind].model_validate(item).model_dump(mode='json')
            id=document_id(kind,value['id']);r=db.get(Record,id);tracking=db.get(Record,'import-'+id)
            if r:
                if r.kind!=kind:raise ValueError('Import identity collision')
                if digest(r.payload)==digest(value):report['unchanged']+=1
                elif not tracking or digest(r.payload)!=tracking.payload['imported_digest']:
                    report['operator_conflicts'].append({'kind':kind,'id':id})
                    continue
                else:
                    put(db,'document_history',{'document_id':id,'revision':r.revision,'data':r.payload},owner=r.owner)
                    r.payload=value;r.revision+=1;report['updated']+=1
            else:
                r=put(db,kind,value,owner=owner,id=id);report['created']+=1
            if not tracking:tracking=put(db,'import_receipt',{},owner=id,id='import-'+id)
            tracking.payload={'imported_digest':digest(value),'source':'catalogue migration','business_approved':False}
            if kind=='route':report['route_records'].append(id)
    put(db,'audit',{'action':'catalogue_candidate_import',**report},owner=owner)
    return report
