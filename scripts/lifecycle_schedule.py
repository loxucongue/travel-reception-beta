"""Expose preserved operational conditions as product facts, not dialogue rules."""
import hashlib
import json

from beta.catalog import CatalogFact, Scope
from beta.domain import Evidence


def add_operating_conditions(graph, files_root):
    decisions=[];root=files_root.resolve()
    fields=('years','unavailable_ranges','holiday_ranges','advisor_months','weekday','weekdays',
            'private_departure_min_party_size')
    for entity in graph.entities:
        if entity.kind!='route':continue
        candidates=[e for e in entity.evidence if e.source_id.endswith('/route-package.json')]
        if len(candidates)!=1:
            decisions.append({'product':entity.id,'status':'missing_unique_source'});continue
        proof=candidates[0];path=(root/proof.source_id).resolve()
        if not path.is_relative_to(root):raise ValueError('Source path leaves frozen inventory')
        raw=path.read_bytes();sha=hashlib.sha256(raw).hexdigest()
        if sha!=proof.sha256:raise ValueError('Operating condition source hash mismatch')
        source=json.loads(raw).get('seasonal_pricing',{})
        conditions={key:source[key] for key in fields if key in source}
        if not conditions:continue
        weekdays=conditions.get('weekdays',[]) or ([conditions['weekday']] if 'weekday' in conditions else [])
        if any(type(day) is not int or not 0<=day<=6 for day in weekdays):
            raise ValueError('Invalid sourced departure weekday')
        entity.facts.append(CatalogFact(id=entity.id+':operating_conditions',key='operating_conditions',
            value={'documented_conditions':conditions,
                   'calendar_interpretation':{'weekday_convention':'Monday=0 through Sunday=6',
                       'scheduled_weekdays':[['Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday'][day] for day in weekdays],
                       'confirmed_departures':False},
                   'interpretation':'These are operating/pricing conditions for this product and its stated years. unavailable_ranges and holiday_ranges use inclusive MM-DD pairs, not confirmed departures or inventory. Holiday ranges and advisor_months require advisor confirmation. A private departure threshold alone does not override the product seasonal restrictions. Missing fields remain unknown.'},
            evidence=[Evidence(source_id=proof.source_id,source_kind='legacy_release',sha256=sha,
                               pointer='/seasonal_pricing/'+key,
                               quote=json.dumps(source[key],ensure_ascii=False)) for key in conditions],
            scope=Scope(product_ids=[entity.id]),audience='customer',status='approved'))
        decisions.append({'product':entity.id,'status':'sourced_operating_conditions_for_trial',
                          'fields':list(conditions),'sha256':sha,
                          'price_arithmetic_enabled':False})
    return decisions
