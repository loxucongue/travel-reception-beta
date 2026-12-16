"""Lossless model-input projection; durable tools keep their original evidence.

Repeated source dictionaries are indexed once per payload. Product facts, scope,
unknown values and caller order are never selected or inferred by this function.
"""
from copy import deepcopy
from datetime import date, timedelta
import json
from collections import Counter


def compact_tool_history(messages):
    """Index identical large tool values within this request, without dropping facts.

    Every reference is defined in this or an earlier tool message still present
    in the request. No external cache, semantic selection or history truncation.
    Persisted results and user/assistant messages are untouched.
    """
    payloads = {}
    counts = Counter()
    reserved = {'tool_value_ref', 'tool_values_by_ref'}

    def encoded(value):
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))

    def visit(value):
        if isinstance(value, dict):
            if reserved.intersection(value):
                raise ValueError('Reference marker already present in source')
            for item in value.values(): visit(item)
        elif isinstance(value, list):
            for item in value: visit(item)
        if isinstance(value, (dict, list, str)):
            key = encoded(value)
            if len(key) >= 300: counts[key] += 1

    try:
        for index, message in enumerate(messages):
            if message['role'] != 'tool': continue
            payloads[index] = json.loads(message['content'])
            visit(payloads[index])
    except (ValueError, TypeError):
        return deepcopy(messages)

    references = {}

    def project(value, definitions, *, register=True):
        key = encoded(value) if isinstance(value, (dict, list, str)) else None
        if register and counts.get(key, 0) > 1:
            if key not in references:
                ref = 'v' + str(len(references) + 1)
                references[key] = ref
                definitions[ref] = project(value, definitions, register=False)
            return {'tool_value_ref': references[key]}
        if isinstance(value, dict):
            return {k: project(v, definitions) for k, v in value.items()}
        if isinstance(value, list):
            return [project(v, definitions) for v in value]
        return value

    result = deepcopy(messages)
    for index, payload in payloads.items():
        definitions = {}
        data = project(payload, definitions)
        result[index]['content'] = json.dumps({
            'format': 'Exact tool-value references. Resolve tool_value_ref using tool_values_by_ref in this or earlier tool messages in this request. No facts, unknowns, scope or source evidence have been removed. Model-authored arguments remain unverified.',
            'data': data, 'tool_values_by_ref': definitions}, ensure_ascii=False)
    # Existing single-result source/date compression remains the fallback.
    fallback = deepcopy(messages)
    for index, payload in payloads.items():
        fallback[index]['content'] = json.dumps(compact_evidence(payload), ensure_ascii=False)
    return result if len(encoded(result)) < len(encoded(fallback)) else fallback


def reference_configured_rules(payload, rules):
    """Reference exact rules already present in the current system prompt.

    Product facts and restrictions stay intact, including source changes.
    Scoped method prose belongs only to the active methods resolved by the
    runtime. A matching search hit cannot activate instructions for its region.
    This is a model-input view only; stored results are not mutated.
    """
    canonical={json.dumps(rule,sort_keys=True,ensure_ascii=False):rule['id'] for rule in rules}
    def project(rule):
        encoded=json.dumps(rule,sort_keys=True,ensure_ascii=False)
        if encoded in canonical:
            return {'configured_rule_id':canonical[encoded]}
        if isinstance(rule,dict) and rule.get('kind')=='method' and rule.get('id'):
            return {**{k:walk(v) for k,v in rule.items() if k!='value'},
                    'method_source':'Use only if listed in active configured methods.'}
        return walk(rule)

    def walk(value):
        if isinstance(value,list):return [walk(item) for item in value]
        if not isinstance(value,dict):return value
        result={}
        for key,item in value.items():
            if key=='applicable_rules' and isinstance(item,list):
                result[key]=[project(rule) for rule in item]
            else:result[key]=walk(item)
        return result
    return walk(payload)


def compact_evidence(payload):
    references, identifiers = {}, {}
    date_lists, date_identifiers = {}, {}
    rule_records, rule_identifiers = {}, {}

    def date_ranges(values):
        if not isinstance(values,list) or len(values)<4 or not all(isinstance(v,str) for v in values):
            return None
        try:
            days=[date.fromisoformat(v) for v in values]
        except ValueError:
            return None
        if any(d.isoformat()!=v for d,v in zip(days,values)):
            return None
        ranges=[]
        for day in days:
            if ranges and day-ranges[-1][1]==timedelta(days=1):
                ranges[-1][1]=day
            else:
                ranges.append([day,day])
        return [[a.isoformat(),b.isoformat()] for a,b in ranges]

    def walk(value):
        if isinstance(value, list):
            return [walk(item) for item in value]
        if not isinstance(value, dict):
            return value
        result = {}
        for key, item in value.items():
            ranges=date_ranges(item) if key=='excluded_dates' else None
            if ranges is not None and len(json.dumps(ranges))<len(json.dumps(item)):
                encoded=json.dumps(item)
                if encoded not in date_identifiers:
                    ref='dates-'+str(len(date_lists)+1)
                    date_identifiers[encoded]=ref
                    date_lists[ref]={'inclusive_ranges':ranges,'count':len(item)}
                result[key]={'date_list_ref':date_identifiers[encoded]}
            elif key == 'applicable_rules' and isinstance(item, list) and item:
                refs=[]
                for rule in item:
                    encoded=json.dumps(rule,sort_keys=True,ensure_ascii=False)
                    if encoded not in rule_identifiers:
                        ref='rule-'+str(len(rule_records)+1)
                        rule_identifiers[encoded]=ref
                        rule_records[ref]=deepcopy(rule)
                    refs.append({'rule_ref':rule_identifiers[encoded]})
                result[key]=refs
            elif key == 'evidence' and isinstance(item, list) and item:
                refs = []
                for evidence in item:
                    encoded = json.dumps(evidence, sort_keys=True, ensure_ascii=False)
                    if encoded not in identifiers:
                        ref = 'source-' + str(len(references) + 1)
                        identifiers[encoded] = ref
                        references[ref] = deepcopy(evidence)
                    refs.append({'evidence_ref': identifiers[encoded]})
                result[key] = refs
            else:
                result[key] = walk(item)
        return result

    projected = walk(payload)
    if not references and not date_lists and not rule_records:
        return deepcopy(payload)
    wrapped = {'data': projected, 'evidence_by_ref': references,
               'format': 'Each evidence_ref resolves to the exact source record in evidence_by_ref. Each date_list_ref resolves in date_lists_by_ref: expand each inclusive [start,end] range in order to recover every original date. Facts, dates and unknowns are unchanged.'}
    if date_lists:
        wrapped['date_lists_by_ref']=date_lists
    if rule_records:
        wrapped['rules_by_ref']=rule_records
        wrapped['format']+=' Each rule_ref resolves to its exact complete applicable rule in rules_by_ref, retaining scope, conditions, sources and original order. An indexed rule has unchanged authority.'
    # A small result need not carry an index when it saves no input.
    return wrapped if len(json.dumps(wrapped)) < len(json.dumps(payload)) else deepcopy(payload)
