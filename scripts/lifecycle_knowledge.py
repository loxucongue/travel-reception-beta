"""Convert only the active published public facts from a frozen source snapshot.

Legacy usage instructions, exclusions and unpublished sources do not become
runtime prompts. This is an engineering trial import, not supplier verification.
"""
import hashlib
import json
from beta.catalog import Entity,CatalogFact,ScopedRule,Scope
from beta.domain import Evidence


def reviewed_business_methods(root, review):
    """Validate frozen evidence before importing reviewed data, not old dispatch code."""
    if not review.get('trial_only') or review.get('business_approved'):
        raise ValueError('Only isolated trial method migration is authorized')
    sources={}
    for source in review['sources']:
        raw=(root/source['path']).read_bytes()
        if hashlib.sha256(raw).hexdigest()!=source['sha256']:
            raise ValueError('Business source changed; review the migration again')
        if source['id'] in sources:raise ValueError('Duplicate business source')
        sources[source['id']]=(source,json.loads(raw))
    entities=[Entity.model_validate(e) for e in review['entities']]
    rules=[ScopedRule.model_validate(r) for r in review['rules']]
    for item in [*entities,*rules,*(f for e in entities for f in e.facts)]:
        for proof in item.evidence:
            source,value=sources[proof.source_id]
            if proof.sha256!=source['sha256'] or not proof.pointer or not proof.pointer.startswith('/'):
                raise ValueError('Reviewed method needs exact source provenance')
            for token in proof.pointer[1:].split('/'):
                token=token.replace('~1','/').replace('~0','~')
                value=value[int(token)] if isinstance(value,list) else value[token]
            original=value if isinstance(value,str) else json.dumps(value,ensure_ascii=False,sort_keys=True)
            if proof.quote!=original:raise ValueError('Reviewed method quote differs from source')
    return entities,rules,{'trial_only':True,'business_approved':False,
        'sources':review['sources'],'decisions':review['decisions'],
        'entity_ids':[e.id for e in entities],'rule_ids':[r.id for r in rules]}


def public_knowledge(manifest):
    entities=[];decisions=[]
    for source in manifest['published_sources']:
        sid=source['source_id']
        if source.get('status')!='active' or not source.get('ai_enabled') or source.get('runtime_scope')!='live':
            decisions.append({'source_id':sid,'decision':'inactive_not_loaded'});continue
        text=source['content'];sha=hashlib.sha256(text.encode()).hexdigest()
        if sha!=source['content_hash']:raise ValueError('Published source content hash mismatch')
        raw=json.loads(text)
        if not isinstance(raw.get('modules'),list):
            decisions.append({'source_id':sid,'decision':'unsupported_format_not_loaded'});continue
        for index,module in enumerate(raw['modules']):
            facts=[]
            for n,fact in enumerate(module.get('facts',[])):
                value=fact.get('text')
                if not isinstance(value,str) or not value.strip():continue
                evidence=Evidence(source_id=f'global-knowledge:{sid}:{source["revision_id"]}',
                    source_kind='legacy_release',sha256=sha,pointer=f'/modules/{index}/facts/{n}/text',quote=value)
                facts.append(CatalogFact(id=f'global-{sid}-{index}-{n}',key='service_information',
                    value=value,evidence=[evidence],status='approved',audience='customer'))
            if not facts:
                decisions.append({'source_id':sid,'module':index,'decision':'no_public_text_facts'});continue
            entities.append(Entity(id=f'knowledge-live-{sid}-{module["key"]}',kind='knowledge',
                names={'zh':module['title']},summary=module.get('summary',''),
                aliases=module.get('topics',[]),facts=facts,evidence=[facts[0].evidence[0]],
                status='approved',source_version=str(source['revision_id'])))
        decisions.append({'source_id':sid,'revision_id':source['revision_id'],'sha256':sha,
                          'decision':'active_public_facts_for_isolated_trial','not_imported':['legacy instructions','excluded items']})
    return entities,decisions


def company_policy(source):
    """Migrate an approved business outcome, never the old regex/dispatcher."""
    import ast
    raw=source.read_bytes();sha=hashlib.sha256(raw).hexdigest()
    values={}
    for node in ast.parse(raw).body:
        if isinstance(node,ast.Assign):
            for target in node.targets:
                if isinstance(target,ast.Name) and target.id in ('OFFICE_TEXT','LICENSE_TEXT','INSTRUCTION'):
                    values[target.id]=ast.literal_eval(node.value)
    if set(values)!= {'OFFICE_TEXT','LICENSE_TEXT','INSTRUCTION'}:
        raise ValueError('Company policy source is incomplete')
    def proof(name):
        return Evidence(source_id='live-company-policy-20261202',source_kind='legacy_release',
                        sha256=sha,pointer='company_inquiry.py:'+name,quote=values[name])
    entity=Entity(id='knowledge-company-verification',kind='knowledge',
        names={'zh':'台湾办公室与公司资质说明'},aliases=['台灣代理','营业执照','營業證','公司行號'],
        summary='业务已确认的台湾代理及公司资质说明；证明材料由顾问承接。',
        source_version=sha,evidence=[proof('INSTRUCTION')],status='approved',facts=[
            CatalogFact(id='company-office-response',key='taiwan_office_response',value=values['OFFICE_TEXT'],
                        evidence=[proof('OFFICE_TEXT')],audience='customer',status='approved'),
            CatalogFact(id='company-license-response',key='company_license_response',value=values['LICENSE_TEXT'],
                        evidence=[proof('LICENSE_TEXT')],audience='customer',status='approved')])
    rule=ScopedRule(id='company-verification-policy',key='company_verification_method',kind='method',
        scope=Scope(service_modes=['sales','platform']),status='approved',evidence=[proof('INSTRUCTION')],
        value={'when':'The customer is currently asking about our Taiwan office/agent/in-person presence or our business registration/license/legitimacy documentation.',
               'approach':'Read knowledge-company-verification and provide the applicable business-approved company explanation, in the customer language. Then use handoff with that explanation as customer_message so it is recorded with the handoff; the advisor handles verification materials. This is a required business handoff, not an instruction to invent a certificate or promise its delivery. The model decides whether the current request fits; a general destination question or the traveler own documents does not fit. Do not restart a handoff merely because an old question remains in history.',
               'scope':'Company verification only; other consulting continues normally. The old company_inquiry classifier, regex and wait/messages dispatcher are not imported.'})
    return entity,rule,{'source_sha256':sha,'source':'live company_inquiry.py',
        'decision':'approved explanation plus advisor handling migrated as data and method; no keyword execution branch',
        'trial_only':True}
