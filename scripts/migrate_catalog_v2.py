"""One-time conversion, not a runtime compatibility path. Approval is never inferred."""
import hashlib
from decimal import Decimal
import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from beta.catalog import Catalog, Entity, CatalogFact, CatalogPrice, CatalogMaterial

ROOT = Path(__file__).resolve().parents[1]


def stable(value): return hashlib.sha256(value.encode()).hexdigest()[:20]


def verified_calculation(offer):
    """Convert only a structurally explicit source formula; never interpret free text."""
    conditions = offer['conditions']
    keys = {'weekdays','minimum_notice_days','private_departure_min_party_size',
            'discount_applied_cny','no_extra_discount','private_supplement_cny'}
    if set(conditions)-keys or conditions.get('no_extra_discount') is not True or offer['currency']!='CNY':
        return None
    if offer['party_min'] != offer['party_max']:
        return None
    source = offer['evidence'][0]
    root = (ROOT/'seed/legacy').resolve()
    path = (root/source['source_id']).resolve()
    if not path.is_relative_to(root) or not path.is_file(): return None
    if hashlib.sha256(path.read_bytes()).hexdigest() != source.get('sha256'): return None
    from scripts.audit_tibet_evidence import pointer
    raw = pointer(json.loads(path.read_text(encoding='utf-8-sig')),source['pointer'])
    if not isinstance(raw,dict) or 'base_price_cny' not in raw or 'discount_progression' not in raw: return None
    rule=raw['discount_progression']; people=offer['party_min']
    if set(rule)!={'starts_at','party_size_step','amount_step_cny'} or rule['party_size_step']<=0: return None
    discount=Decimal(str(rule['amount_step_cny'])) * max(0,(people-rule['starts_at'])//rule['party_size_step']+1)
    if discount != Decimal(str(conditions.get('discount_applied_cny',-1))): return None
    supplement=Decimal(0)
    if offer['service_mode']=='private':
        if people < conditions.get('private_departure_min_party_size',people+1): return None
        value=raw.get('private_supplements_per_person',{}).get(str(people))
        if value is None or Decimal(str(value)) != Decimal(str(conditions.get('private_supplement_cny',-1))): return None
        supplement=Decimal(str(value))
    elif offer['service_mode']!='shared': return None
    base=Decimal(str(raw['base_price_cny']))
    if base+supplement-discount!=Decimal(str(offer['per_person'])): return None
    return {'base_amount':str(base),'adjustments':[
        {'label':'独立成团加价','amount':str(supplement)},
        {'label':'人数优惠（已计入）','amount':str(-discount)}],
        'evidence':offer['evidence'],'status':'imported'}


def convert(legacy, materials):
    entities, prices, pictures, reviews = [], [], [], []
    destinations = {}
    route_map = {r['id']: r for r in legacy['routes']}
    for route in legacy['routes']:
        evidence = route['source']
        status = 'approved' if route['status'] == 'reviewed' else 'imported'
        dest_ids = []
        for name in route['destinations']:
            id = 'destination-'+stable(name); dest_ids.append(id)
            if id not in destinations:
                # A route's geography does not establish a destination-wide recommendation policy.
                destinations[id] = Entity(id=id, kind='destination', names={'zh': name}, evidence=[evidence],
                                          source_version=route['source_version'], status='imported')
        facts = []
        for fact in route['facts']:
            quotes = fact.get('product_quotes')
            if quotes is None:
                reviews.append({'route_id':route['id'],'fact_id':fact['id'],'reason':'unseparated source requires review'})
                continue
            for index, quote in enumerate(quotes):
                if not quote.strip() or quote not in fact['text']:
                    reviews.append({'route_id': route['id'], 'fact_id': fact['id'],
                                    'reason': 'extracted quote is not an exact source span',
                                    'candidate': quote})
                    continue
                facts.append(CatalogFact(id=fact['id']+f'-{index}',key=fact['topic'],value=quote,evidence=[{**item, 'quote':quote} for item in fact['evidence']],
                    audience='customer',status=fact['status'],scope={'product_ids':[route['id']]}))
        modules = []
        for day in route.get('itinerary_days', []):
            id = route['id']+'-day-'+str(day['day']); modules.append(id)
            entities.append(Entity(id=id,kind='module',names={'zh':f"{route['name']} · 第{day['day']}天"},
                summary=day['activities'],supplier_id='legacy-operator',destination_ids=dest_ids,evidence=day['evidence'],
                source_version=route['source_version'],status='approved' if route.get('itinerary_status')=='reviewed' else 'imported',
                duration_days={'state':'known','value':1,'evidence':day['evidence']},overnight=day.get('overnight_city',{}),
                transport=day.get('transport_duration',{}),facts=[CatalogFact(id=id+'-activities',key='raw_day_text' if day.get('raw_day_text') else 'activities',value=day['activities'],
                    evidence=day['evidence'],audience='customer',status='approved' if route.get('itinerary_status')=='reviewed' else 'imported')]))
        entities.append(Entity(id=route['id'],kind='route',names={'zh':route['name']},aliases=route['aliases'],
            supplier_id='legacy-operator',destination_ids=dest_ids,evidence=[evidence],source_version=route['source_version'],
            status=status,facts=facts,module_ids=modules,material_ids=route['material_ids'],offer_ids=route['offer_ids'],
            duration_days={'state':'known','value':route['days'],'evidence':[evidence]} if route.get('days') else {}))
    for offer in legacy['offers']:
        raw_conditions = dict(offer['conditions'])
        calculation = verified_calculation(offer)
        if calculation:
            for key in ('private_departure_min_party_size','discount_applied_cny','no_extra_discount','private_supplement_cny'):
                raw_conditions.pop(key,None)
            reviews.append({'offer_id':offer['id'],'reason':'verified source formula migrated; business approval still required',
                            'classification':'price_calculation','original_conditions':offer['conditions']})
        eligibility = None
        date_conditions = {k: raw_conditions.pop(k) for k in ('weekdays', 'minimum_notice_days') if k in raw_conditions}
        if date_conditions:
            eligibility = {**date_conditions, 'evidence': offer['evidence'], 'status': 'imported'}
        conditions = [CatalogFact(id=offer['id']+'-conditions',key='pricing_conditions',value=raw_conditions,
            evidence=offer['evidence'],audience='customer',status=offer['status'])] if raw_conditions else []
        prices.append(CatalogPrice(id=offer['id'],product_id=offer['route_id'],supplier_id='legacy-operator',audience='customer',
            kind='retail',amount=offer['per_person'],currency=offer['currency'],unit='person',valid_from=offer['valid_from'],
            valid_until=offer['valid_until'],party_min=offer['party_min'],party_max=offer['party_max'],group_type=offer['service_mode'],
            evidence=offer['evidence'],status=offer['status'],conditions=conditions,eligibility=eligibility,calculation=calculation))
        if conditions or offer.get('pricing_basis') == 'current_reference':
            reviews.append({'offer_id':offer['id'],'reason':'existing conditional/reference pricing requires executable v2 rule migration; preserved, not silently dropped'})
    for material in materials:
        pictures.append(CatalogMaterial(id=material['id'],sha256=material['sha256'],blob_path=material['blob_path'],
            mime_type=material['mime_type'],entity_ids=material['route_ids'],caption=material['description'],
            evidence=material['evidence'],status='imported'))
    return Catalog(entities=[*destinations.values(),*entities],prices=prices,materials=pictures), reviews


if __name__ == '__main__':
    raw = json.loads((ROOT/'seed/catalog-separated.json').read_text(encoding='utf8'))
    materials = json.loads((ROOT/'seed/materials.json').read_text(encoding='utf8'))
    if isinstance(materials, dict): materials = materials['materials']
    catalog, reviews = convert(raw, materials)
    output = ROOT/'private/catalog-v2'; output.mkdir(exist_ok=True)
    (output/'legacy-converted.json').write_text(catalog.model_dump_json(indent=2),encoding='utf8')
    (output/'migration-review.json').write_text(json.dumps(reviews,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({'entities':len(catalog.entities),'routes':sum(e.kind=='route' for e in catalog.entities),
        'prices':len(catalog.prices),'materials':len(catalog.materials),'review_items':len(reviews)}))
