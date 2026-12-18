"""Pure catalogue operations. No DB, session mutations or language-specific branching."""
from datetime import date, timedelta
from decimal import Decimal
from copy import deepcopy
import json
import re

from beta.business_clock import business_date
from beta.catalog import Catalog, TravelPlan, customer_catalog


def terms(text):
    # Retrieval tokens, not intent decisions. Semantic interpretation stays with the Agent.
    text = text.casefold()
    words = query_words(text)
    for run in re.findall(r'[\u3400-\u9fff]+', text):
        words.update(run[i:i+2] for i in range(len(run)-1))
    return words


def query_words(text):
    return set(re.findall(r'[^\W_]+', text.casefold()))


def route_lengths(candidates):
    """Discovery pointers before pruning by words or page size, after visibility and hard filters."""
    groups = {}
    for item in candidates:
        route = item['entity']
        if route['kind'] != 'route':
            continue
        span = route['duration_days']
        days = span.get('value')
        key = days if span.get('state') == 'known' and type(days) is int and days > 0 else None
        groups.setdefault(key, []).append(route['id'])
    if not groups:
        return {}
    return {'local_duration_directory': {
        'by_days': [{'days': days, 'count': len(groups[days]), 'example_ids': groups[days][:3]}
                    for days in sorted(k for k in groups if k is not None)],
        'unknown_count': len(groups.get(None, [])),
        'scope': 'Visible routes after explicit filters, BEFORE word ranking exclusions and pagination. '
                 'Read relevant IDs for service, language, dates and other conditions. Local days only. '
                 'Unknown criteria can remain. This cannot establish a company minimum or a transport connection.'}}


def grouped_facts(entity):
    grouped = {}
    for fact in entity['facts']:
        grouped.setdefault(fact['key'], []).append(fact)
    return grouped


def same_value(left, right):
    return type(left) is type(right) and left == right


def schedule_dimensions(entity):
    # A sourced reference bundle can contain the same ordered day modules as a
    # route. Exposing them neither creates a retail product nor grants sale or
    # combination rights. Leaf experiences/modules do not acquire a schedule.
    return {'itinerary'} if (entity['kind']=='route' or
        entity['kind']=='module' and entity['module_ids']) else set()


def overnight_sequence(days, duration):
    '''Compare documented overnight labels, never infer hotel identity from a city.'''
    if (type(duration) is not int or duration < 2 or len(days) != duration
            or days[-1]['overnight'].get('state') != 'unknown'):
        return {'status': 'insufficient_data', 'reason': 'overnight_span_unconfirmed',
                'reference_label_changes': None,
                'scope': 'No verified nightly sequence. Even one base city or a day trip does not '
                         'confirm consecutive rooms, hotel continuity or how often guests must pack.'}
    unknown = []
    labels = []
    for day in days[:-1]:
        claim = day['overnight']
        label = claim.get('value')
        if claim.get('state') != 'known' or not isinstance(label, str) or not label.strip():
            unknown.append(day['day'])
            label = None
        labels.append(label)
    changes, stays = [], []
    previous_nights, returns = {}, []
    start = 1
    for night, current in enumerate(labels, 1):
        # Different endpoints say nothing about revisiting intermediate stops.
        # Compare exact labels within uninterrupted runs of known nights only.
        if current is None:
            previous_nights.clear()
        else:
            prior = previous_nights.get(current)
            if prior and night > prior + 1:
                returns.append([prior,night])
            previous_nights[current] = night
        if night == 1:
            continue
        previous = labels[night-2]
        if current is not None and previous == current:
            if night == start + 1:
                stays.append({'first_night': start})
            stays[-1].update(last_night=night, nights=night-start+1)
            continue
        if previous is not None and current is not None:
            changes.append(night)
        start = night
    return {
        'status': 'insufficient_data' if unknown else 'success',
        'unknown_overnight_after_days': unknown,
        'consecutive_reference_stays': stays,
        **({'same_label_after_gap_nights': returns} if returns else {}),
        'different_label_from_previous_night_on_days': changes,
        'reference_label_changes': None if unknown else len(changes),
        'scope': 'Exact nightly labels, possibly cities. Unknowns break continuity. Distinct endpoints '
                 'cannot rule out returns. Actual hotels, room moves and luggage handling unconfirmed.'}


def itinerary_fact_view(fact):
    """Already-public facts: retain value, identity, source and nonempty applicability.

    The parent collection names the fact key. Approval and audience were checked
    by customer_catalog; repeating storage defaults does not add evidence.
    """
    return {key:value for key,value in fact.items()
            if key not in ('schema_version','status','audience','key')
            and (key not in ('valid_from','valid_until') or value is not None)
            and (key!='scope' or any(v for k,v in value.items() if k!='schema_version'))}


def service_limits(entity):
    """Use the same product's public limits even on a partial lookup.

    Specific dependencies still travel with their own qualifying_facts.
    """
    limits = [itinerary_fact_view(f) for f in entity.get('facts', []) if f['key']=='service_scope']
    return {'service_scope': limits} if limits else {}


def itinerary_claim_view(claim):
    if (claim.get('state')=='unknown' and claim.get('value') is None
            and not claim.get('evidence') and not claim.get('updated_event_revision')
            and not claim.get('supersedes')):
        return {'state':'unknown'}
    return claim


def structural_dimensions(entity):
    """Expose stored conditions consistently; unknown is neither yes nor no."""
    result = {'duration_days': entity['duration_days']}
    for key in ('independent_sale', 'combination'):
        value = entity[key]
        result[key] = {'state': 'unknown' if value == 'unknown' else 'documented',
                       'value': None if value == 'unknown' else value,
                       'recorded_value': value,
                       'scope': 'Catalogue condition, not live availability or a booking confirmation.'}
    return result


class CatalogService:
    def __init__(self, catalog, today=None, mode=None):
        self.mode = mode
        self.catalog = Catalog.model_validate(catalog)
        self.today = today or business_date()
        self.entities = {e['id']: e for e in customer_catalog(self.catalog, self.today, mode)}
        from beta.scoped_rules import rule_selector, denied_by_selector
        select_rules=rule_selector([r.model_dump(mode='json') for r in self.catalog.rules])
        # Match supplier and destination on the original, before public projection.
        # An approved route is not permission to read every linked day.
        self._restricted_days = set()
        if any(r.kind=='permission' and r.key=='tool:read_catalog' and r.value is False
               for r in self.catalog.rules):
            self._restricted_days = {
                e.id for e in self.catalog.entities if e.kind=='module' and e.id in self.entities
                and denied_by_selector(select_rules,'read_catalog',[e.model_dump(mode='json')],mode)}
        for entity in self.entities.values():
            entity['applicable_rules']=select_rules(entity,mode)

    def related_routes(self, entity_id):
        return [{'id': e['id'], 'names': e['names']} for e in self.entities.values()
                if e['kind'] == 'route' and entity_id in e['experience_ids']]

    def search(self, query, kinds, destination_ids, constraints, preferences, limit=6, *, knowledge_scope=None):
        if not 1 <= limit <= 12: raise ValueError('limit must be 1..12')
        if set(kinds) - {'destination', 'experience', 'module', 'route', 'knowledge'}: raise ValueError('Unknown catalogue kind')
        query_terms = terms(query)
        words = query_words(query)
        matches = []
        outside_scope = []
        catalogue_counts={}
        for entity in self.entities.values():
            catalogue_counts[entity['kind']]=catalogue_counts.get(entity['kind'],0)+1
        for entity in self.entities.values():
            if (knowledge_scope and entity['kind'] == 'knowledge' and entity['destination_ids']
                    and not knowledge_scope.intersection(entity['destination_ids'])):
                continue
            facts = grouped_facts(entity)
            headings = json.dumps([entity['names'], entity['aliases'], entity['themes']], ensure_ascii=False).casefold()
            summary = entity['summary'].casefold()
            body = json.dumps({key:[f['value'] for f in items] for key,items in facts.items()
                               if key != 'introduction_copy'}, ensure_ascii=False).casefold()
            lexical = sum(4 if token in headings else 2 if token in summary else 1 if token in body else 0
                          for token in query_terms)
            excluded_by=[]
            if kinds and entity['kind'] not in kinds: excluded_by.append('kinds')
            if destination_ids and not (set(destination_ids) & (set(entity['destination_ids']) | {entity['id']})):
                excluded_by.append('destination_ids')
            if excluded_by:
                # Public directory evidence only. Do not relax filters or infer
                # suitability. This reveals a query limitation, not availability.
                if lexical:
                    outside_scope.append({'id':entity['id'],'names':entity['names'],
                        'kind':entity['kind'],'destination_ids':entity['destination_ids'],
                        'excluded_by':excluded_by,'lexical_score':lexical})
                continue
            # Structural fields advertised by discovery must be filterable too.
            # Unknown or inferred duration remains unknown, never a rejection.
            filter_values = {key: [f['value'] for f in items] for key, items in facts.items()}
            duration = entity['duration_days']
            filter_values['duration_days'] = ([duration['value']]
                if duration['state'] == 'known' else [])
            for key in ('independent_sale', 'combination'):
                filter_values[key] = [] if entity[key] == 'unknown' else [entity[key]]
            unknown, conflicts, ambiguous = [], [], []
            for key, expected in constraints.items():
                values = filter_values.get(key, [])
                if not values or any(v is None for v in values): unknown.append(key)
                elif any(not same_value(v,values[0]) for v in values[1:]):
                    unknown.append(key); ambiguous.append(key)
                elif not same_value(values[0],expected): conflicts.append(key)
            if conflicts: continue
            # A named product/theme is stronger discovery evidence than a word
            # buried in general service conditions. This ranks data, not intent:
            # no destination-specific keywords or suitability decisions here.
            preference_score = sum(any(same_value(actual,value) for actual in filter_values.get(key, [])) for key, value in preferences.items())
            matches.append({'entity': {k: entity[k] for k in ('id', 'kind', 'names', 'summary', 'themes', 'duration_days', 'applicable_rules')},
                            'matched_query_words':sorted(w for w in words if w in headings or w in summary or w in body),
                            'destination_ids':entity['destination_ids'],
                            'planning_conditions':{key:[itinerary_fact_view(f) for f in facts.get(key,[])]
                                for key in ('operating_conditions','departure','departure_reference','service','service_language','traveler_eligibility','product_scope','source_service_scope','service_scope')
                                if key not in ('source_service_scope','service_scope') or facts.get(key)},
                            'related_routes':self.related_routes(entity['id']),
                            'available_dimensions':sorted(set(facts)|set(structural_dimensions(entity))|{'materials','financial_terms'}|schedule_dimensions(entity)), 'ambiguous_constraints':ambiguous,
                            'unknown_constraints': unknown, 'lexical_score': lexical, 'preference_matches': preference_score})
        matches.sort(key=lambda x: (x['lexical_score'], x['preference_matches']), reverse=True)
        eligible_count=len(matches)
        directory=route_lengths(matches)
        lexical_count=sum(bool(m['lexical_score']) for m in matches)
        if any(m['lexical_score'] for m in matches): matches = [m for m in matches if m['lexical_score']]
        outside_scope.sort(key=lambda x:x['lexical_score'],reverse=True)
        missing_words = words.difference(*(m['matched_query_words'] for m in matches[:limit]))
        return {'status': 'success' if matches else 'insufficient_data', **directory, 'matches': matches[:limit],
                'query_scope':{'kinds':kinds,'destination_ids':destination_ids,
                    'matching_public_entries_excluded_by_scope':len(outside_scope),
                    'excluded_examples':outside_scope[:3],
                    'meaning':'These directory entries are excluded, not accepted matches or recommendations. If the requested kinds or destinations were your search assumption rather than the guest requirement, consider another query with appropriate filters. Inspect facts and conditions before using an option. Only public entries for this service mode are considered; no current availability is established.'},
                'coverage':{'customer_visible_catalogue_counts':catalogue_counts,
                    'query_words_absent_from_returned_entries':sorted(missing_words),
                    'word_scope':'Literal words in these public entries only. Partial matches and aliases can still rank. A matching name alone does not verify a requested fact.',
                    'eligible_after_explicit_filters':eligible_count,
                    'lexical_matches':lexical_count,'ranked_candidates':len(matches),
                    'returned':min(limit,len(matches)),'has_more_ranked_candidates':len(matches)>limit,
                    'scope':'This frozen customer-visible catalogue only; not a claim about all company services or live availability.'},
                'method': 'aliases_and_lexical_with_explicit_filters', 'no_match_is_not_service_unavailability': True,
                'interpretation':'Search candidates only; ranking does not identify the advertised or customer-selected product. Compare the sourced planning_conditions with known customer constraints before recommending suitability. Empty condition lists mean unknown, not unrestricted; read details for other relevant dimensions. This search has not verified dates, inventory or transport connections.'}

    def read(self, ids, dimensions=None, departure=None, detail_level='complete', departure_window=None, departure_window_ref=None):
        calendar_source=None
        if departure_window_ref is not None:
            source=self.entities.get(departure_window_ref['entity_id'],{})
            fact=next((f for f in source.get('facts',[]) if f['id']==departure_window_ref['fact_id'] and f['key']=='calendar_windows'),None)
            window=next((w for w in fact['value'] if w['id']==departure_window_ref['window_id']),None) if fact else None
            if window is None:
                return {'status':'insufficient_data','items':[],
                        'reason':'No accessible matching calendar window; read the public source and choose an available record. Do not invent missing dates.'}
            departure_window={k:window[k] for k in ('start','end')}
            calendar_source={'reference':deepcopy(departure_window_ref),'window':deepcopy(window),
                             'evidence':deepcopy(fact['evidence']),
                             'meaning':'Business reference, not customer-confirmed vacation or an independently verified official calendar.'}
        # Internal catalogue operations can require the complete public object.
        # The Agent tool explicitly defaults to overview in its versioned schema.
        if detail_level not in ('overview','complete'): raise ValueError('Unknown detail level')
        if not ids or len(ids) > 12: raise ValueError('Read 1..12 catalogue items')
        dimensions = dimensions or []
        if len(dimensions) > 12 or any(not isinstance(d,str) or not d for d in dimensions):
            raise ValueError('Read up to 12 nonempty dimension keys')
        items=[]
        for id in ids:
            if id not in self.entities: continue
            entity=self.entities[id]
            structural = structural_dimensions(entity)
            available=sorted(set(grouped_facts(entity)) | set(structural) | {'materials','financial_terms'} | schedule_dimensions(entity))
            item={**entity,'available_dimensions':available,
                  'coverage':'All documented facts available for this object; this is not an exhaustive list of services or exclusions. An absent fact remains unknown.',
                  'availability':{'state':'unknown','basis':'static_catalogue','confirmed_departures':False},
                  'operating_conditions':[f for f in entity['facts'] if f['key']=='operating_conditions'],
                  'structural_dimensions':{k:v for k,v in structural.items() if not dimensions or k in dimensions},
                  'related_routes':self.related_routes(entity['id']),
                  'requested_dimensions':dimensions,
                  'unknown_dimensions':[d for d in dimensions if d not in available]}
            if dimensions:
                item['facts']=[f for f in entity['facts'] if f['key'] in dimensions]
                if 'service_scope' not in dimensions:
                    item.update(service_limits(entity))
                item['coverage']='Partial facts selected by requested dimensions; omitted facts are not evidence of exclusion.'
                omitted=[]
                for dimension, fields in [('materials',('material_ids','material_references')),
                                           ('financial_terms',('financial_terms',))]:
                    if dimension not in dimensions:
                        for field in fields: item.pop(field,None)
                        omitted.append(dimension)
                item['omitted_dimensions']=omitted
                item['reload_omitted']={'tool':'read_catalog','ids':[id],'dimensions':omitted}
            if schedule_dimensions(entity) and ('itinerary' in dimensions or not dimensions and detail_level=='complete'):
                item['itinerary']=self.itinerary(id)
            if 'route_outline' in dimensions and 'itinerary' not in dimensions and entity['kind']=='route':
                # The outline is selective. Compare stops against the same product's
                # public daily activities, without loading hotel or financial data.
                schedule = self.itinerary(id)
                item['outline_scope'] = {
                    'meaning':'Unlisted stops are unknown. Use this product’s daily activity evidence '
                              'when comparing stops. The order of a summary does not establish a day number.',
                    'daily_activities':[
                        {'day':day['day'],'module_id':day['module_id'],'activities':day['activities']}
                        for day in schedule['days'] if day['activities']],
                    'schedule_state':schedule['state'],
                }
            if departure is not None:
                from beta.operating_dates import check_operating_date
                item['departure_check']=check_operating_date(item['operating_conditions'],departure)
            if departure_window is not None or departure is not None:
                from beta.operating_dates import reference_departures
                period=departure_window if departure_window is not None else {'start':departure,'end':departure}
                duration=entity['duration_days']
                item['reference_departures']=reference_departures(
                    [f for f in entity['facts'] if f['key']=='departure_schedule'],period,
                    duration['value'] if duration['state']=='known' else None)
                if calendar_source is not None:item['reference_departures']['window_source']=deepcopy(calendar_source)
            if not dimensions and detail_level=='overview':
                # This is a declared index, not an abbreviated answer or source
                # fact selection. All approved dimensions remain retrievable.
                keep={'id','kind','names','aliases','summary','supplier_id','destination_ids',
                      'themes','evidence','source_version','duration_days','start_place','end_place',
                      'independent_sale','combination','available_dimensions','available_introductions',
                      'applicable_rules','structural_dimensions','related_routes','availability','departure_check','reference_departures'}
                item={k:v for k,v in item.items() if k in keep}
                item.update({'view':'overview','facts':[],
                    'coverage':'Index only. Product facts, prices, materials and daily schedules were not loaded. Omission is not absence or exclusion. Read relevant available_dimensions before making specific claims; use present(kind=introduction) for the configured ordered package when appropriate.',
                    'omitted_dimensions':available,
                    'reload_omitted':{'tool':'read_catalog','ids':[id],'detail_level':'complete'}})
            else:
                item['view']='focused' if dimensions else 'complete'
            items.append(item)
        return {'status': 'success' if all(i in self.entities for i in ids) else 'insufficient_data',
                'items': items,
                'unavailable_ids': [i for i in ids if i not in self.entities]}

    def itinerary(self, id):
        original=next(e for e in self.catalog.entities if e.id==id)
        days=[]
        for day,module_id in enumerate(original.module_ids,1):
            module=None if module_id in self._restricted_days else self.entities.get(module_id)
            facts=grouped_facts(module) if module else {}
            activities=[itinerary_fact_view(f) for f in facts.get('activities',[])]
            labels=[itinerary_fact_view(f) for f in facts.get('activity_labels',[])]
            source_text=[itinerary_fact_view(f) for f in facts.get('raw_day_text',[])]
            overnight=itinerary_claim_view(module['overnight']) if module else {'state':'unknown'}
            transport=itinerary_claim_view(module['transport']) if module else {'state':'unknown'}
            coverage={
                'source_text': 'documented' if any(f['value'] not in (None,'',[]) for f in source_text) else 'unknown',
                'activities': 'documented' if any(f['value'] not in (None,'',[]) for f in activities+labels) else 'unknown',
                'overnight': 'documented' if overnight['state']=='known' else 'unknown',
                'transport': 'documented' if transport['state']=='known' else 'unknown'}
            documented=sum(coverage[key]=='documented' for key in ('activities','overnight','transport'))
            days.append({'day':day,'module_id':module_id,
                'state':'documented' if documented==3 else ('partial' if documented or coverage['source_text']=='documented' else 'unknown'),
                'activities':activities,'activity_labels':labels,'source_text':source_text,
                'overnight':overnight,'transport':transport,'coverage':coverage})
        documented_days=sum(day['state']=='documented' for day in days)
        has_evidence=any(day['state']!='unknown' for day in days)
        return {'state':'documented' if days and documented_days==len(days) else ('partial' if has_evidence else 'unknown'),
                'days':days,
                'overnight_sequence':overnight_sequence(days, original.duration_days.value
                    if original.duration_days.state=='known' else None),
                'coverage':{'scheduled_days':len(days),
                    'documented_days_by_dimension':{key:sum(day['coverage'][key]=='documented' for day in days)
                        for key in ('source_text','activities','overnight','transport')},
                    'meaning':'Coverage of approved records only. source_text retains unsplit daily notes, not verified structured activities or logistics. Missing information is not an excluded service; documented fields do not confirm operational feasibility or availability.'}}

    def compare_itineraries(self,ids,schedules):
        indexed={id:{} for id in ids}
        identities={}
        for id,schedule in schedules.items():
            for day in schedule.get('days',[]):
                if day['module_id'] in self._restricted_days:
                    continue
                linked=set(self.entities[id]['experience_ids']) | set(self.entities.get(day['module_id'],{}).get('experience_ids',[]))
                aliases={}
                for experience_id in sorted(linked):
                    experience=self.entities.get(experience_id)
                    if not experience or experience['kind']!='experience':continue
                    for name in set(experience['names'].values()) | set(experience['aliases']):
                        aliases.setdefault(name,[]).append(experience)
                for fact in day['activity_labels']:
                    if not isinstance(fact['value'],list) or not all(isinstance(v,str) for v in fact['value']):continue
                    for label in fact['value']:
                        candidates=aliases.get(label,[])
                        experience=candidates[0] if len(candidates)==1 else None
                        key=('experience',experience['id']) if experience else ('label',label)
                        identities.setdefault(key,{'label':label,'experience_id':experience['id'] if experience else None})
                        indexed[id].setdefault(key,[]).append({'day':day['day'],'source_label':label,'evidence':fact['evidence'],
                            **({'identity_evidence':experience['evidence']} if experience else {})})
        labels=sorted(set().union(*(set(items) for items in indexed.values())))
        return {'schedule_location':'options[].dimensions.itinerary',
            'comparison_basis':'exact source labels, or a unique approved linked experience name/alias; no inferred equivalence',
            'coverage':'Only documented labels compared; absence is not proof of exclusion.',
            'shared':[{**identities[label],'occurrences':{id:indexed[id][label] for id in ids}} for label in labels if all(label in indexed[id] for id in ids)],
            'differences':[{**identities[label],'state':'not_documented_for_all_options',
                'unknown_options':[id for id in ids if label not in indexed[id]],
                'occurrences':{id:indexed[id].get(label,[]) for id in ids}} for label in labels if not all(label in indexed[id] for id in ids)]}

    def compare(self, ids, dimensions):
        if not 2 <= len(ids) <= 6 or len(set(ids)) != len(ids): raise ValueError('Compare 2..6 distinct options')
        result = []
        for id in ids:
            entity = self.entities.get(id)
            if not entity: return {'status': 'insufficient_data', 'missing': [id]}
            facts = {key:{'state':'documented', 'items':[{'fact_id':f['id'],'value':f['value'],'evidence':f['evidence'],
                     **({'qualifying_facts':f['qualifying_facts']} if f.get('qualifying_facts') else {})} for f in items]}
                     for key,items in grouped_facts(entity).items()}
            for key, value in structural_dimensions(entity).items():
                # Preserve any separately sourced prose rather than silently overwriting it.
                facts[key] = {**value, **({'items': facts[key]['items']} if key in facts else {})}
            available=sorted(set(facts) | schedule_dimensions(entity))
            if 'itinerary' in dimensions and schedule_dimensions(entity):
                facts['itinerary']=self.itinerary(id)
            result.append({'id': id, 'names': entity['names'], 'available_dimensions':available,
                           'operating_conditions':[f for f in entity['facts'] if f['key']=='operating_conditions'],
                           **(service_limits(entity) if 'service_scope' not in dimensions else {}),
                           'applicable_rules':entity['applicable_rules'],
                           'dimensions': {key: facts.get(key, {'value': None, 'state': 'unknown'}) for key in dimensions}})
        comparison=[]
        for dimension in dimensions:
            if dimension=='itinerary':continue
            values={};unknown=[];multiple=[]
            for option in result:
                field=option['dimensions'][dimension]
                if field.get('state') not in ('documented','known'):
                    unknown.append(option['id']);continue
                items=field.get('items',[])
                value=field.get('value') if 'value' in field else (items[0]['value'] if items else None)
                if value is None:
                    unknown.append(option['id']);continue
                if any(not same_value(value,item['value']) for item in items):
                    multiple.append(option['id']);continue
                values[option['id']]=value
            state=('multiple_records_require_interpretation' if multiple else 'incomplete' if unknown else
                   'shared_recorded_value' if all(same_value(v,next(iter(values.values()))) for v in values.values()) else 'different_recorded_values')
            comparison.append({'dimension':dimension,'state':state,'values':values,
                               'unknown_options':unknown,'multiple_record_options':multiple})
        return {'status': 'success', 'dimension_comparison':comparison,
                'comparison_scope':'Only the selected values are compared. Equal values may have different qualifying_facts or service_scope in each option. Missing records do not prove exclusions. Multiple records may complement each other or have different conditions.',
                'options': result,
                'itinerary_comparison':self.compare_itineraries(ids,
                    {option['id']:option['dimensions']['itinerary'] for option in result})
                    if 'itinerary' in dimensions else None}

    def quote(self, product_id, departure, party_size, children, group_type, departure_window=None, *, verified_acknowledgements=(), supplements=None, party_bounds=None):
        result=self._quote(product_id,departure,party_size,children,group_type,departure_window,
                           verified_acknowledgements=verified_acknowledgements,party_bounds=party_bounds)
        if 'quote_kind' in result:
            # No matching fare probe may exist for an unpriced trip, but
            # the same product's constraints on service and departure apply.
            result.update(service_limits(self.entities[product_id]))
            result.setdefault('availability',{'state':'unknown','basis':'static_catalogue','confirmed_departures':False})
        # A completed lookup with no applicable offer is not a price band or
        # dated fare. Keep the gaps and acknowledgement path, but describe the
        # actual calculation outcome rather than merely the query shape.
        if 'quote_kind' in result and not any(result.get(key) for key in (
                'offers', 'references', 'conditional_offers', 'conditional_references')):
            result={**result,'quote_kind':'unpriced','requires_confirmation':True,
                'interpretation':'Specialist quotation needed for this arrangement. No confirmed total, adult/child component or room supplement is available. Earlier prices for different conditions do not apply. missing_details and customer_prerequisites describe the unresolved scope; availability is not confirmed.'}
        # A linked supplement is not a standalone rate. Show it only if
        # this query actually returned at least one linked fare.
        if 'financial_terms' in result:
            offer_ids = {o['offer_id'] for k in ('offers','conditional_offers') for o in result.get(k, [])}
            result['financial_terms'] = [
                t for t in result['financial_terms'] if not t.get('calculation')
                or offer_ids.intersection(t['calculation']['offer_ids'])]
        guide = [f for f in self.entities.get(product_id,{}).get('facts',[]) if f['key']=='fare_guide_language']
        if len(guide)==1:
            result['fare_guide_language'] = guide[0]
        if supplements:
            from beta.supplement_quotes import supplement_scenarios
            result={**result,'supplement_scenarios':supplement_scenarios(
                result,supplements,product_id,departure,departure_window,party_size,self.today)}
        return result

    def _quote(self, product_id, departure, party_size, children, group_type, departure_window=None, *, verified_acknowledgements=(), party_bounds=None):
        if product_id not in self.entities: return {'status': 'insufficient_data', 'missing': ['approved_product']}
        if party_size is None or children is None or group_type is None:
            from beta.conditional_quotes import conditional_quotes
            return conditional_quotes(self, product_id, departure, party_size, children,
                                      group_type, departure_window, verified_acknowledgements,party_bounds)
        if type(party_size) is not int or type(children) is not int or party_size < 1 or not 0 <= children <= party_size:
            raise ValueError('Actual party size and child count required')
        if group_type not in ('shared', 'private', 'custom'): raise ValueError('Unknown group type')
        day = date.fromisoformat(departure) if departure else None
        from beta.domain import TravelDateWindow
        window=TravelDateWindow.model_validate(departure_window) if departure_window else None
        if day and window:raise ValueError('Choose an exact departure or a query window, not both')
        if day and day < self.today: return {'status': 'not_applicable', 'reason': 'past_departure', 'offers': []}
        if window and window.end < self.today:return {'status':'not_applicable','reason':'past_departure_window','offers':[]}
        offers, missing, inapplicable, prerequisites = [], set(), [], []
        for p in self.catalog.prices:
            if p.product_id != product_id or p.audience != 'customer' or p.kind != 'retail' or p.status != 'approved': continue
            if not p.valid_from or not p.valid_until:
                missing.add('price_validity'); continue
            if day and not p.valid_from <= day <= p.valid_until: continue
            if window and (p.valid_until < window.start or p.valid_from > window.end):continue
            if not day and p.valid_until < self.today: continue
            if p.group_type != group_type: continue
            if p.party_min is None or p.party_max is None:
                missing.add('party_conditions'); continue
            if not p.party_min <= party_size <= p.party_max: continue
            if children and p.children != 'included':
                missing.add('child_price'); continue
            if p.conditions:
                # Conditional prices require a typed executable price rule; free prose is not arithmetic authority.
                missing.add('conditional_price_confirmation'); continue
            if p.calculation and p.calculation.status != 'approved':
                missing.add('approved_price_calculation'); continue
            eligibility = p.eligibility
            if eligibility:
                if eligibility.status != 'approved':
                    missing.add('approved_price_eligibility'); continue
                reasons = []
                if day and eligibility.weekdays and day.weekday() not in eligibility.weekdays:
                    reasons.append('departure_weekday')
                if day and (day - self.today).days < eligibility.minimum_notice_days:
                    reasons.append('minimum_notice_days')
                if day and day in eligibility.excluded_dates:
                    reasons.append('excluded_date')
                if reasons:
                    inapplicable.append({'offer_id': p.id, 'reasons': reasons,
                        'notice_calculation':self.notice_calculation(eligibility,[day])})
                    continue
            eligible_dates=None
            if not day:
                # Existence of an eligible reference date is arithmetic, not a
                # customer selection or live departure/inventory confirmation.
                first = max(p.valid_from, self.today + timedelta(days=eligibility.minimum_notice_days if eligibility else 0))
                last = p.valid_until
                if window:first,last=max(first,window.start),min(last,window.end)
                excluded = set(eligibility.excluded_dates) if eligibility else set()
                weekdays = eligibility.weekdays if eligibility else []
                probe = first
                while probe <= last and ((weekdays and probe.weekday() not in weekdays) or probe in excluded):
                    probe += timedelta(days=1)
                if probe > last:
                    if window:inapplicable.append({'offer_id':p.id,'reasons':['no_eligible_date_in_window']})
                    continue
                if window:
                    eligible_dates=[]
                    while probe<=last:
                        if (not weekdays or probe.weekday() in weekdays) and probe not in excluded:
                            eligible_dates.append(probe.isoformat())
                        probe+=timedelta(days=1)
            if p.amount is None or p.unit not in ('person', 'group'):
                missing.add('amount_or_unit'); continue
            if any(r.status!='approved' for r in p.prerequisites):
                missing.add('approved_price_prerequisites');continue
            from beta.price_prerequisites import prerequisite_view
            needed=[prerequisite_view(p,r) for r in p.prerequisites]
            pending=[r for r in needed if r['token'] not in verified_acknowledgements]
            if pending:
                prerequisites.extend(pending);continue
            total = p.amount * (Decimal(party_size) if p.unit == 'person' else 1)
            offers.append({'offer_id': p.id, 'amount': str(p.amount), 'currency': p.currency, 'unit': p.unit,
                           'total': str(total), 'total_scope':'fare_only', 'departure': departure, 'party_size': party_size,
                           'group_type':p.group_type, 'children':children,
                           'party_min':p.party_min, 'party_max':p.party_max,
                           'calculation': {'base_amount':str(p.calculation.base_amount),
                               # Keep zero placeholders in the source tariff for audit.
                               # They do not describe a fee or a discount on this offer.
                               'adjustments':[a.model_dump(mode='json') for a in p.calculation.adjustments if a.amount != 0],
                               'applies_to':{'product_id':product_id,'offer_id':p.id,'group_type':p.group_type,
                                   'party_min':p.party_min,'party_max':p.party_max,'children':children,
                                   'valid_from':p.valid_from.isoformat(),'valid_until':p.valid_until.isoformat()},
                               'scope':'This calculation explains this recorded fare band only. Adjustment labels do not establish a wider discount threshold or an offer for another party, date or group type.',
                               'evidence':[{'source_id':e.source_id,'pointer':e.pointer,'sha256':e.sha256} for e in p.calculation.evidence]} if p.calculation else None,
                           'adjustments_already_included': True,
                           'acknowledged_prerequisites':needed,
                           'reference_only': day is None,
                           **({'eligible_departure_dates':eligible_dates} if window else {}),
                           'notice_calculation':self.notice_calculation(eligibility,
                               [day] if day else [date.fromisoformat(value) for value in (eligible_dates or [])]),
                           'valid_from':p.valid_from.isoformat(), 'valid_until':p.valid_until.isoformat(),
                           'eligibility':{'weekdays':eligibility.weekdays,
                               'weekday_convention':'Monday=0 through Sunday=6; scheduled weekdays are not confirmed departures or inventory',
                               'weekday_names':[['Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday'][d] for d in eligibility.weekdays],
                               'minimum_notice_days':eligibility.minimum_notice_days,
                               'excluded_dates':[d.isoformat() for d in eligibility.excluded_dates],
                               'evidence':[{'source_id':e.source_id,'pointer':e.pointer,'sha256':e.sha256} for e in eligibility.evidence]} if eligibility else None,
                           'evidence': [{'source_id': e.source_id, 'pointer': e.pointer, 'sha256': e.sha256} for e in p.evidence]})
        from beta.reference_prices import reference_prices
        references,reference_gaps=reference_prices(self.catalog.prices,product_id,self.today,day,window,party_size,children,group_type)
        missing.update(reference_gaps)
        missing_list=sorted(missing or ([] if offers or references or inapplicable or prerequisites else ['applicable_retail_price']))
        data_gaps={
            'conditional_price_confirmation':'Recorded price conditions are not validated for calculation. Supplying a departure date alone does not resolve this data gap; an advisor must verify the fare.',
            'child_price':'A usable child-pricing rule is missing for this offer; do not substitute adult prices.',
            'price_validity':'The recorded price has no complete validity period; a customer date does not make it valid.',
            'party_conditions':'The recorded offer lacks usable party-size conditions.',
            'approved_price_calculation':'The calculation has not been approved.',
            'approved_price_eligibility':'The eligibility conditions have not been approved.',
            'approved_price_prerequisites':'Customer acknowledgement conditions need catalogue review; do not bypass them.',
            'amount_or_unit':'The price amount or billing unit is incomplete.',
            'reference_terms_review':'Customer-facing reference scope and unresolved conditions have not been reviewed.',
            'reference_condition_conversion':'The reference record still has executable or unstructured conditions that need explicit review; they cannot be silently dropped.',
            'applicable_retail_price':'No approved retail fare matches these inputs in the available records; this does not establish that the service is unavailable.'}
        from beta.operating_dates import check_operating_date
        operating=[f for f in self.entities[product_id]['facts'] if f['key']=='operating_conditions']
        return {'status': 'success' if offers or references else ('needs_customer_confirmation' if prerequisites and not missing else ('not_applicable' if inapplicable and not missing else 'insufficient_data')), 'offers': offers,
                'customer_prerequisites':prerequisites,
                'references':references,
                'departure_check':check_operating_date(operating,day) if day else None,
                'quote_kind':'unconfirmed_reference' if references and not offers else ('dated_fare' if day else ('window_reference' if window else 'conditional_reference')),
                'departure_window':window.model_dump(mode='json') if window else None,
                'availability':{'state':'unknown','basis':'static_catalogue','confirmed_departures':False},
                'requires_confirmation':not bool(day) or bool(references) or bool(prerequisites),
                'unresolved_customer_inputs':([] if day else ['departure_date'])+(['price_prerequisite_acknowledgement'] if prerequisites else []),
                'scope':'Fare under the stated party, group type and validity conditions. Reference offers do not select a departure, confirm availability, or include unknown extras.',
                'missing':missing_list,
                'missing_details':[{'field':key,'origin':'catalogue_data','meaning':data_gaps[key]} for key in missing_list],
                'interpretation':'Missing catalogue data is separate from unresolved customer inputs. Existing offers may still be used under their own conditions; repeat requests for a date or party size cannot fill an unreviewed pricing rule.',
                'inapplicable': inapplicable, 'booking': False,
                'operating_conditions':operating,
                'fare_coverage':{key:{'state':'documented' if facts else 'unknown', 'facts':facts}
                    for key in ('included','excluded')
                    for facts in [[f for f in self.entities.get(product_id,{}).get('facts',[]) if f['key']==key]]},
                'financial_terms':[t for t in self.entities.get(product_id,{}).get('financial_terms',[])
                    if (not day or ((not t['valid_from'] or t['valid_from']<=day.isoformat()) and
                                    (not t['valid_until'] or t['valid_until']>=day.isoformat())))
                    and (not window or ((not t['valid_from'] or t['valid_from']<=window.end.isoformat()) and
                                        (not t['valid_until'] or t['valid_until']>=window.start.isoformat())))],
                'financial_terms_pending':any(t.product_id==product_id and t.status in ('imported','conflict') for t in self.catalog.financial_terms),
                'financial_terms_included_in_total':False}

    def notice_calculation(self, eligibility, departures):
        if eligibility is None:return None
        return {'as_of':self.today.isoformat(), 'minimum_notice_days':eligibility.minimum_notice_days,
                'days_basis':'elapsed_calendar_days',
                'cutoff_by_departure':{day.isoformat():(day-timedelta(days=eligibility.minimum_notice_days)).isoformat()
                                       for day in departures},
                'evidence':[{'source_id':e.source_id,'pointer':e.pointer,'sha256':e.sha256}
                            for e in eligibility.evidence],
                'meaning':'Last calendar date satisfying this recorded fare notice condition. Not an independently verified permit deadline, confirmed departure, inventory hold or guaranteed booking.'}

    def check_plan(self, plan, holiday_days=None):
        plan = TravelPlan.model_validate(plan)
        if holiday_days is not None and (type(holiday_days) is not int or not 1 <= holiday_days <= 365):
            raise ValueError('Invalid holiday duration')
        known_days, unknown, conflicts = 0, [], []
        last = None
        for item in plan.items:
            module = self.entities.get(item.module_id)
            if not module or module['kind'] != 'module':
                unknown.append({'module_id': item.module_id, 'field': 'approved_module'})
                last = None  # Do not invent adjacency across an unavailable segment.
                continue
            duration = module['duration_days']
            if duration['state'] == 'known' and type(duration['value']) in (int, float) and duration['value'] > 0:
                known_days += duration['value']
            else: unknown.append({'module_id': item.module_id, 'field': 'duration'})
            if module['combination'] == 'not_allowed': conflicts.append({'module_id': item.module_id, 'field': 'combination'})
            elif module['combination'] == 'unknown': unknown.append({'module_id': item.module_id, 'field': 'combination'})
            if module['transport']['state'] != 'known': unknown.append({'module_id': item.module_id, 'field': 'transport'})
            if module['overnight']['state'] != 'known': unknown.append({'module_id': item.module_id, 'field': 'overnight_arrangement'})
            if last:
                end, start = last['end_place'], module['start_place']
                if end['state'] != 'known' or start['state'] != 'known' or end['value'] != start['value']:
                    unknown.append({'from': last['id'], 'to': module['id'], 'field': 'connection_transport'})
            last = module
        duration_complete=not any(item['field'] in ('duration','approved_module') for item in unknown)
        holiday_fit='not_checked'
        if holiday_days is not None:
            holiday_fit='unknown' if not duration_complete else 'fits_duration_only'
            if known_days > holiday_days:
                holiday_fit='exceeds_available_days'
                conflicts.append({'field': 'holiday_days', 'minimum_known_days': known_days})
        def check_result(fields):
            missing=[item for item in unknown if item['field'] in fields or item['field']=='approved_module']
            failed=[item for item in conflicts if item['field'] in fields]
            return {'status':'conflict' if failed else 'unknown' if missing else 'supported_by_available_records',
                    'missing':missing,'conflicts':failed}
        checks={
            'duration_sum':{'status':'complete' if duration_complete else 'partial','known_days':known_days},
            'module_combination':check_result({'combination'}),
            'documented_transport':check_result({'transport'}),
            'documented_overnight':check_result({'overnight_arrangement'}),
            'adjacent_place_continuity':check_result({'connection_transport'}),
            'holiday_duration_fit':{'status':holiday_fit,'available_days':holiday_days},
            'journey_to_and_from_itinerary':{'status':'not_checked',
                'customer_duration':plan.constraints['duration'].model_dump(mode='json') if 'duration' in plan.constraints else None,
                'meaning':'Module days and internal connections only. No independent origin-to-first-module or last-module-to-home journey, flight timetable or same-day overlap check was performed. Local days fitting an allowance does not establish whole-trip feasibility.'},
        }
        return {'status': 'not_applicable' if conflicts else ('insufficient_data' if unknown else 'success'),
                'known_days': known_days, 'holiday_days': holiday_days, 'unknown': unknown,
                'duration_complete':duration_complete,'holiday_fit':holiday_fit,
                'conflicts': conflicts, 'reference_only': True, 'inventory_confirmed': False,
                'checks':checks,
                'not_checked':['calendar_date_availability', 'accommodation_availability', 'final_price', 'journey_to_and_from_itinerary',
                    *(['holiday_duration_fit'] if holiday_days is None else [])],
                'result_scope':'Each checks entry has its own result; a check name is not a passed result. Supported records do not confirm inventory, supplier acceptance of a changed plan, or all customer requirements.'}

    def present(self, ids, reasons, kind, dimensions=None, material_ids=None, display_language='zh'):
        material_ids=list(dict.fromkeys(material_ids or []))
        if kind == 'introduction':
            if material_ids:raise ValueError('Introduction materials follow the configured ordered package')
            return self.introduce(ids,display_language)
        if kind not in ('recommendation', 'comparison', 'itinerary'): raise ValueError('Unknown presentation kind')
        dimensions = dimensions or []
        data = self.read(ids, dimensions)
        references={e['id']:{r['id']:r for r in self.entities[e['id']]['material_references']}
                    for e in data['items']}
        allowed={id for values in references.values() for id in values}
        unavailable=[id for id in material_ids if id not in allowed]
        if unavailable:
            return {'status':'insufficient_data','unavailable_material_ids':unavailable,
                    'reason':'Selected materials must be approved and linked to these catalogue items','cards':[]}
        def details(entity):
            fields = {key: {'state': 'documented', 'items': [
                {'fact_id': fact['id'], 'value': fact['value'], 'evidence': fact['evidence'],
                 **({'qualifying_facts':fact['qualifying_facts']} if fact.get('qualifying_facts') else {})}
                for fact in facts]} for key, facts in grouped_facts(entity).items()}
            for key, value in structural_dimensions(entity).items():
                fields[key] = {**value, **({'items': fields[key]['items']} if key in fields else {})}
            if 'itinerary' in entity:
                fields['itinerary'] = entity['itinerary']
            return {key: fields.get(key, {'state': 'unknown', 'value': None}) for key in dimensions}
        return {'status': data['status'], 'kind': kind,
                'cards': [{'id': e['id'], 'names': e['names'], 'summary': e['summary'],
                           'duration_days': e['duration_days'],
                           'material_ids': [id for id in material_ids if id in references[e['id']]],
                           'material_references': [references[e['id']][id] for id in material_ids if id in references[e['id']]],
                           'details': details(e),
                           'applicable_rules': e['applicable_rules'],
                           'coverage': 'Selected source dimensions only; omitted or unknown values do not mean excluded services.',
                           'reason': reasons.get(e['id'], ''),
                           'field_provenance': {
                               'catalogue_fields': ['id', 'names', 'summary', 'duration_days', 'material_ids', 'material_references', 'details', 'applicable_rules'],
                               'reason': {'origin': 'model_argument', 'verified': False},
                               'evidence_scope': 'Catalogue fields only; does not substantiate the recommendation reason.'},
                           'evidence': e['evidence']} for e in data['items']],
                'unavailable_ids': data['unavailable_ids']}

    def introduce(self, ids, display_language='zh'):
        from beta.locale_resources import BUILTIN, language_gap
        localized=display_language not in BUILTIN
        if len(ids)!=1:raise ValueError('Introduce one route at a time')
        product=self.entities.get(ids[0])
        if not product:return {'status':'insufficient_data','missing':['approved_product']}
        packages=[p for p in self.catalog.introductions if p.product_id==ids[0] and p.status=='approved'
                  and (not p.service_modes or self.mode in p.service_modes)]
        if len(packages)!=1:return {'status':'insufficient_data','missing':['unique_applicable_introduction']}
        package=packages[0];facts={f['id']:f for f in product['facts']};items=[];missing=[]
        for item in package.items:
            if item.kind=='fact':
                fact=facts.get(item.reference_id)
                if not fact:missing.append(item.id);continue
                value=fact['value']
                if localized and (fact['key']!='introduction_copy' or fact.get('qualifying_facts')):
                    missing.append(item.id)
                    continue
                if fact['key']=='introduction_copy':
                    value=value.get(display_language)
                    if not value:
                        missing.append(item.id)
                        continue
                items.append({'id':item.id,'kind':'text','fact_key':fact['key'],'fact_id':fact['id'],
                              'value':value,'evidence':fact['evidence'],
                              **({'qualifying_facts':fact['qualifying_facts']} if fact.get('qualifying_facts') else {})})
            else:
                # A new language must explicitly select its asset. Neutral
                # photography may reuse the primary ID; a map may need a translation.
                mid=item.material_by_language.get(display_language,None if localized else item.reference_id)
                if mid not in product['material_ids']:missing.append(item.id);continue
                reference=next(r for r in product['material_references'] if r['id']==mid)
                if localized:
                    reference={**reference,'caption':item.caption_by_language.get(display_language,'')}
                items.append({'id':item.id,'kind':'material','material_id':mid,
                              **({'image_role':item.image_role} if item.image_role else {}),
                              'reference':reference})
        if missing:
            gap=language_gap(display_language,'introduction') if localized else {'status':'insufficient_data'}
            return {**gap,'missing_items':missing,'package_id':package.id}
        return {'status':'success','kind':'introduction','package_id':package.id,'package_version':package.version,
                'product_id':product['id'],'items':items,'display_language':display_language,'rehearsal_only':True}
