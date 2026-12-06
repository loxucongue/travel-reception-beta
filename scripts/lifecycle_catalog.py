"""Frozen source migration plus explicit engineering-only rehearsal decisions."""
import hashlib
import json
from pathlib import Path
from beta.catalog import Catalog, Entity
from beta.domain import Claim,Evidence
from scripts.development_catalog import development_catalog

ROOT=Path(__file__).resolve().parents[1]


def lifecycle_catalog():
    path=ROOT/'private/catalog-v2/production-20261202/catalog.json'
    graph=Catalog.model_validate_json(path.read_text(encoding='utf8'))
    from scripts.lifecycle_knowledge import public_knowledge,company_policy
    current_source=ROOT/'private/production-snapshots/20261202T122527Z/manifest.json'
    knowledge,knowledge_decisions=public_knowledge(json.loads(current_source.read_text(encoding='utf8')))
    graph.entities.extend(knowledge)
    company,company_rule,company_decision=company_policy(ROOT/'private/lifecycle-20261202/company_inquiry-source.py')
    graph.entities.append(company);graph.rules.append(company_rule)
    from scripts.lifecycle_knowledge import reviewed_business_methods
    method_review_path=ROOT/'docs/flash-hardening-20261205/contact-method-review.json'
    method_entities,method_rules,method_decisions=reviewed_business_methods(ROOT,json.loads(method_review_path.read_text(encoding='utf8')))
    graph.entities.extend(method_entities);graph.rules.extend(method_rules)
    introduction_review_path=ROOT/'docs/flash-hardening-20261206/intro-business-review.json'
    introduction_entities,introduction_rules,introduction_decisions=reviewed_business_methods(
        ROOT,json.loads(introduction_review_path.read_text(encoding='utf8')))
    graph.entities.extend(introduction_entities);graph.rules.extend(introduction_rules)
    additions_path=ROOT/'docs/lifecycle-20261204/knowledge-additions.json'
    additions=json.loads(additions_path.read_text(encoding='utf8'))
    if not additions['trial_only']:raise ValueError('This import is authorized for rehearsal only')
    if {e.id for e in graph.entities}&{e['id'] for e in additions['entities']}:
        raise ValueError('Trial knowledge conflicts with an existing entity')
    graph.entities.extend(Entity.model_validate(e) for e in additions['entities'])
    from scripts.lifecycle_schedule import add_operating_conditions
    schedule_decisions=add_operating_conditions(graph,current_source.parent/'files')
    reviewed, prior=development_catalog()
    corrections={e.id:e for e in reviewed.entities}
    decisions=[]
    known={e.id for e in graph.entities}
    # Older extracts only supply missing source-backed day modules. Do not
    # replace current product records with an earlier release wholesale.
    for old in reviewed.entities:
        if old.id not in known:
            graph.entities.append(old.model_copy(deep=True));known.add(old.id)
    for e in graph.entities:
        if e.status in ('retired','conflict'):continue
        e.status='approved'
        old=corrections.get(e.id)
        overrides={f.id:f for f in old.facts} if old else {}
        for index,f in enumerate(e.facts):
            corrected=overrides.get(f.id)
            if corrected and any(s.source_id=='development-assumptions-20261129' for s in corrected.evidence):
                decisions.append({'entity':e.id,'fact':f.id,'before':f.model_dump(mode='json'),
                                  'after':corrected.model_dump(mode='json'),'basis':'prior_test_assumption_not_supplier_approval'})
                e.facts[index]=corrected.model_copy(deep=True)
            elif f.status=='imported':f.status='approved'
        if old:
            existing={f.id for f in e.facts}
            for f in old.facts:
                if f.id not in existing and any(s.source_id=='development-assumptions-20261129' for s in f.evidence):
                    e.facts.append(f.model_copy(deep=True))
            if not e.module_ids and old.module_ids:
                e.module_ids=list(old.module_ids)
                decisions.append({'entity':e.id,'basis':'source-backed prior day modules','modules':e.module_ids})
    for p in graph.prices:
        if p.status=='imported' and p.audience=='customer' and p.kind=='retail':
            p.status='approved'
            if p.eligibility:p.eligibility.status='approved'
            if p.calculation:p.calculation.status='approved'
            # Unstructured conditions deliberately continue to require review
            # in the quote tool; setting trial status is not arithmetic logic.
    for intro in graph.introductions:
        if intro.status=='imported':intro.status='approved'
    # Reuse authorization covers isolated tests, not verified shooting places.
    for material in graph.materials:
        blob=ROOT/'private/material-blobs'/material.sha256
        if material.status in ('retired','conflict') or not material.entity_ids or not material.evidence:
            continue
        if not blob.is_file() or hashlib.sha256(blob.read_bytes()).hexdigest()!=material.sha256:
            decisions.append({'material':material.id,'basis':'missing_or_mismatched_blob_not_enabled'})
            continue
        material.status='approved'
        material.usage_permission=Claim(value=True,state='known',evidence=[Evidence(
            source_id='beta-reuse-authorization-20261201',source_kind='operator_review',
            quote='User authorized reuse of all 1.0 product material for isolated Beta testing; no real customer delivery.')])
        decisions.append({'material':material.id,'basis':'source_association_and_hash_verified_rehearsal_use_only',
                          'location_verified':material.location.state=='known'})
    from scripts.lifecycle_price_rules import convert_prices, apply_content_review
    price_decisions=convert_prices(graph)
    content_review_path=ROOT/'docs/lifecycle-20261204/content-review.json'
    content_decisions=apply_content_review(graph,json.loads(content_review_path.read_text(encoding='utf8')))
    from scripts.lifecycle_activity_review import apply_activity_review
    activity_review_path=ROOT/'docs/flash-hardening-20261205/activity-review.json'
    activity_decisions=apply_activity_review(graph,json.loads(activity_review_path.read_text(encoding='utf8')))
    from scripts.lifecycle_reference_review import apply_reference_review
    reference_review_path=ROOT/'docs/flash-hardening-20261205/reference-price-review.json'
    reference_decisions=apply_reference_review(graph,json.loads(reference_review_path.read_text(encoding='utf8')))
    from scripts.lifecycle_prerequisite_review import apply_prerequisite_review
    prerequisite_review_path=ROOT/'docs/flash-hardening-20261205/price-prerequisite-review.json'
    prerequisite_decisions=apply_prerequisite_review(graph,json.loads(prerequisite_review_path.read_text(encoding='utf8')))
    from scripts.lifecycle_itinerary_review import apply_itinerary_review
    itinerary_review_path=ROOT/'docs/flash-hardening-20261205/itinerary-review.json'
    itinerary_decisions=apply_itinerary_review(graph,json.loads(itinerary_review_path.read_text(encoding='utf8')))
    from scripts.lifecycle_claim_review import apply_claim_review
    claim_review_path=ROOT/'docs/flash-hardening-20261205/claim-review.json'
    graph,claim_decisions=apply_claim_review(graph,json.loads(claim_review_path.read_text(encoding='utf8')))
    from scripts.lifecycle_bundle_review import apply_bundle_review
    bundle_review_path=ROOT/'docs/flash-hardening-20261205/bundle-review.json'
    graph,bundle_decisions=apply_bundle_review(graph,json.loads(bundle_review_path.read_text(encoding='utf8')))
    graph=Catalog.model_validate(graph.model_dump(mode='json'))
    manifest={'source_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
              'trial_only':True,'business_approved':False,'decisions':decisions,
              'public_knowledge':knowledge_decisions,
              'company_policy':company_decision,
              'business_methods':{'sha256':hashlib.sha256(method_review_path.read_bytes()).hexdigest(),
                                  'decisions':method_decisions},
              'introduction_methods':{'sha256':hashlib.sha256(introduction_review_path.read_bytes()).hexdigest(),
                                      'decisions':introduction_decisions},
              'trial_knowledge_source':{'path':str(additions_path.relative_to(ROOT)),
                  'sha256':hashlib.sha256(additions_path.read_bytes()).hexdigest(),'business_approved':False},
              'operating_conditions':schedule_decisions,
              'price_condition_conversion':price_decisions,
              'content_review':{'sha256':hashlib.sha256(content_review_path.read_bytes()).hexdigest(),
                                'decisions':content_decisions},
              'activity_review':{'sha256':hashlib.sha256(activity_review_path.read_bytes()).hexdigest(),
                                 'decisions':activity_decisions},
              'reference_price_review':{'sha256':hashlib.sha256(reference_review_path.read_bytes()).hexdigest(),
                                        'decisions':reference_decisions},
              'price_prerequisite_review':{'sha256':hashlib.sha256(prerequisite_review_path.read_bytes()).hexdigest(),
                                          'decisions':prerequisite_decisions},
              'itinerary_review':{'sha256':hashlib.sha256(itinerary_review_path.read_bytes()).hexdigest(),
                                  'decisions':itinerary_decisions},
              'claim_review':{'sha256':hashlib.sha256(claim_review_path.read_bytes()).hexdigest(),
                              'decisions':claim_decisions},
              'bundle_review':{'sha256':hashlib.sha256(bundle_review_path.read_bytes()).hexdigest(),
                               'decisions':bundle_decisions},
              'routes':[e.id for e in graph.entities if e.kind=='route'],
              'limitations':['Status approval is an isolated engineering test assumption.',
                             'Current source product facts are not independently supplier-verified.',
                             'Asset use is authorized only for isolated rehearsal; unknown location/season remains unknown.',
                             'Imported financial terms/rules remain unapproved.']}
    return graph,manifest
