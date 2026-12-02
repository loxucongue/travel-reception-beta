"""Lossless model-input projection; durable tools keep their original evidence.

Repeated source dictionaries are indexed once per payload. Product facts, scope,
unknown values and caller order are never selected or inferred by this function.
"""
from copy import deepcopy
import json


def compact_evidence(payload):
    references, identifiers = {}, {}

    def walk(value):
        if isinstance(value, list):
            return [walk(item) for item in value]
        if not isinstance(value, dict):
            return value
        result = {}
        for key, item in value.items():
            if key == 'evidence' and isinstance(item, list) and item:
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
    if not references:
        return deepcopy(payload)
    wrapped = {'data': projected, 'evidence_by_ref': references,
               'format': 'Each evidence_ref resolves to the exact source record in evidence_by_ref. Facts and unknowns are unchanged.'}
    # A small result need not carry an index when it saves no input.
    return wrapped if len(json.dumps(wrapped)) < len(json.dumps(payload)) else deepcopy(payload)
