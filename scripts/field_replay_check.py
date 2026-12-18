"""Offline delivery regression. Never import model credentials or start a worker."""
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from beta.advisor_delivery import GuidedPresent, answer_field
from beta.catalog_service import CatalogService
from beta.db import Base, Record, put
from beta.domain import TripNeeds
from beta.source_reply import present_reply
from scripts.field_candidate import TRIAL, read, build


def render(snapshot, raw):
    args = GuidedPresent.model_validate(raw).model_dump()
    if args['kind'] != 'reply' or args.get('invitation') or args.get('quote_source_id'):
        raise ValueError('Expected a standalone service answer')
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        put(db,'trip',TripNeeds(customer_id='test').model_dump(mode='json'),id='t')
        session = put(db,'session',{'release_id':'rehearsal','trip_id':'t','mode':'sales'},id='s')
        service = CatalogService(snapshot['catalog'],mode='sales')
        result = present_reply(db,session,snapshot,service,args,None)
        if result.get('status')!='success' or result.get('delivery_confirmed'):
            raise ValueError(result.get('reason','unexpected receipt'))
        return db.get(Record,result['message_id']).payload['content']


def check():
    original = read(TRIAL/'257e91667c2c/candidate.json')
    source = read(TRIAL/'flash/clarify/frozen/D/963-B-1.json')
    if original['digest'] != source['digest'] or not source['customer_tape_complete']:
        raise ValueError('Wrong replay version')
    question, = [d for d in source['dialogue'] if d.get('source_turn')==5]
    action, = [x['arguments'] for x in question['tool_evidence']
               if x['name']=='present' and x['result']['status']=='success']
    before = render(original,action)
    if before != question['output']:
        raise ValueError('Unable to reproduce recorded reply')
    updated = build()
    original_lines = original['config']['delivery_choices']['answers']
    total = 0
    services = {}
    for key, line in original_lines.items():
        if not key.startswith('age_documents_'):
            continue
        review = original_lines['age_review_'+key.removeprefix('age_documents_')]
        for mode in line['modes']:
            if mode not in services:
                services[mode] = CatalogService(updated['catalog'],mode=mode)
            entity = services[mode].entities[line['product_id']]
            for lang, script, locale in [('zh','Hans','zh_hans'),('zh','Hant','zh_hant'),('en',None,'en')]:
                args = dict(display_language=lang,chinese_script=script)
                text, receipt = answer_field(updated['config'],mode,args,'answer.'+key,entity,{})
                if (text != line['text'][locale]+'\n'+review['text'][locale]
                        or receipt['fact_ids'] != line['fact_ids']):
                    raise ValueError((mode,key,locale))
                total += 1
    return dict(original=original['digest'], candidate=updated['digest'], checks=total,
                before=before, after=render(updated,action), scope='offline_renderer_only')


if __name__=='__main__':
    import json
    print(json.dumps(check(),ensure_ascii=False))
