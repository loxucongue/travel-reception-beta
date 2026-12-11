"""Recover the supplied FAQ's parent service context, using existing qualifiers.

No answer text, price, permission, language routing or product eligibility changes.
The source remains readable in either language; the model assesses applicability.
"""
from copy import deepcopy
from pathlib import Path
import json

SOURCE_SECTION='3-s1'
SOURCE_QUOTE='英文線全部是包團（private tour），2 位就能出發'


def qualify_english_faq(catalog, sections):
    parent=next(s for s in sections if s['id']==SOURCE_SECTION)
    if SOURCE_QUOTE not in parent['text']:
        raise ValueError('Re-review changed parent service definition')
    graph=deepcopy(catalog)
    faqs=[e for e in graph['entities'] if e['id'].startswith('3-s15-q')]
    if len(faqs)!=42:raise ValueError('Expected the reviewed 42-question source section')
    changes=[]
    for entity in faqs:
        answers=[f for f in entity['facts'] if f['key'] in ('source_answer','reviewed_reference')]
        if not answers:raise ValueError('Missing FAQ answer: '+entity['id'])
        qualifier_id=entity['id']+'-source-service-scope'
        if any(f['id']==qualifier_id for f in entity['facts']):
            raise ValueError('Already qualified; preserve the previous migration evidence')
        source=deepcopy(answers[0]['evidence'][0])
        source.update(pointer=SOURCE_SECTION,quote=SOURCE_QUOTE)
        qualifier={'id':qualifier_id,'key':'source_service_scope',
            'value':{'source_service':'本问答来自英文／双语导游的西藏私人团资料，2位起。',
                'application':'其中公司可提供的安排、调整方式、费用与服务承诺，以该来源的私人团为背景。用于其他产品咨询时，结合目标产品的团型及自身条件判断，不能仅因同属西藏就视为同样提供。',
                'language':'来源语种不限定客户回复语言，也不能推定客户国籍、护照或已选择这种服务。'},
            'evidence':[source], 'audience':'customer','status':'approved'}
        entity['facts'].append(qualifier)
        for answer in answers:
            answer['qualifier_fact_ids']=[*answer.get('qualifier_fact_ids',[]),qualifier_id]
        changes.append({'entity_id':entity['id'],'answer_fact_ids':[f['id'] for f in answers],
            'qualifier_id':qualifier_id,'parent_section':SOURCE_SECTION,'decision':'保留答案原文，恢复其来源服务背景；开发演练审核，不是新增生产政策。'})
    return graph,changes


if __name__=='__main__':
    from beta.catalog_release import compile_catalog_release
    from beta.catalog_service import CatalogService
    root=Path(__file__).resolve().parents[1]
    source=root/'private/advisor-pacing-20261211'
    graph=json.loads((source/'catalog.json').read_text('utf8'))
    config=json.loads((source/'configuration.json').read_text('utf8'))
    sections=json.loads((root/'private/business-html-20261206/3-sections.json').read_text('utf8'))
    candidate,changes=qualify_english_faq(graph,sections)
    compiled=compile_catalog_release(config,candidate,trial=True)
    service=CatalogService(candidate,mode='sales')
    for change in changes:
        entity=service.entities[change['entity_id']]
        for fact in entity['facts']:
            if fact['id'] in change['answer_fact_ids']:
                assert any(q['id']==change['qualifier_id'] for q in fact['qualifying_facts'])
    assert graph['prices']==candidate['prices']
    assert graph.get('rules')==candidate.get('rules')
    out=root/'private/advisor-source-scope-20261211'
    out.mkdir(exist_ok=True)
    (out/'catalog.json').write_text(json.dumps(candidate,ensure_ascii=False,indent=2),'utf8')
    (out/'review.json').write_text(json.dumps({'status':'offline_candidate_not_active',
        'digest':compiled['digest'],'changes':changes,'checks':['42 FAQ public answers retain source qualifiers','No price changes','No permission changes','No source answer rewriting']},ensure_ascii=False,indent=2),'utf8')
    print(json.dumps({'qualified_faqs':len(changes),'compile':'passed','public_projection':'passed','active':False}))
