"""Offline rejected compression experiment; not active reception code."""
from copy import deepcopy
from collections import Counter
import json
from beta.evidence_projection import compact_evidence


def compact_runtime_context(payload):
    """Keep identical catalogue facts once in the current system context.

    Only complete members of a ``facts`` list are indexed. Equality includes
    every field, source and qualifier; an ID alone never establishes equality.
    Query associations and list order stay in place. Tool/history storage and
    the source-context capacity decision are deliberately unchanged.
    """
    baseline = compact_evidence(payload)
    counts = Counter()
    reserved = {'context_fact_ref', 'context_facts_by_ref'}

    def encoded(value):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)

    def visit(value):
        if isinstance(value, dict):
            if reserved.intersection(value):
                raise ValueError('Context fact marker already present')
            for key, item in value.items():
                if key == 'facts' and isinstance(item, list):
                    for fact in item:
                        if isinstance(fact, dict) and len(encoded(fact)) >= 300:
                            counts[encoded(fact)] += 1
                visit(item)
        elif isinstance(value, list):
            for item in value:
                visit(item)

    try:
        visit(baseline)
    except ValueError:
        return baseline
    if not any(count > 1 for count in counts.values()):
        return baseline

    identifiers, facts = {}, {}

    def walk(value):
        if isinstance(value, list):
            return [walk(item) for item in value]
        if not isinstance(value, dict):
            return value
        result = {}
        for key, item in value.items():
            if key == 'facts' and isinstance(item, list):
                result[key] = []
                for fact in item:
                    identity = encoded(fact)
                    if isinstance(fact, dict) and counts[identity] > 1:
                        if identity not in identifiers:
                            ref = 'fact-' + str(len(facts) + 1)
                            identifiers[identity] = ref
                            facts[ref] = deepcopy(fact)
                        result[key].append({'context_fact_ref': identifiers[identity]})
                    else:
                        result[key].append(walk(fact))
            else:
                result[key] = walk(item)
        return result

    projected = {
        'data': walk(baseline),
        'context_facts_by_ref': facts,
        'format': ('Each context_fact_ref resolves to the exact complete fact in '
                   'context_facts_by_ref in this same request. Repeated occurrences '
                   'keep their original query/product associations and order. '
                   'No conditions, unknowns, sources or authority have changed. '
                   'Any evidence/date/rule references resolve inside data as before.')}
    return projected if len(encoded(projected)) < len(encoded(baseline)) else baseline


