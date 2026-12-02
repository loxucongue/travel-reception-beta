"""Separate retrieved evidence from model-authored actions for offline review.

This labels provenance by tool contract, never by customer wording or semantics.
It does not alter the saved conversation or decide whether a claim is correct.
"""
from copy import deepcopy
import hashlib
import json


RETRIEVAL = {'search_catalog', 'read_catalog', 'compare_options'}
CALCULATION = {'quote', 'calculate_dates', 'check_plan'}


def assessment_view(outputs):
    dialogue, records, seen = [], [], {}
    for turn_number, original in enumerate(outputs, 1):
        turn = deepcopy(original)
        metrics = turn.pop('metrics', {})
        if metrics.get('completion_scope'):
            turn['completion_scope'] = metrics['completion_scope']
        refs = list(seen.values())
        for tool in turn.pop('tool_evidence', []):
            encoded = json.dumps(tool, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
            key = hashlib.sha256(encoded.encode()).hexdigest()
            if key not in seen:
                ref = 'tool-' + str(len(records) + 1)
                seen[key] = ref
                name = tool.get('name')
                origin = ('catalogue_retrieval' if name in RETRIEVAL else
                          'program_calculation' if name in CALCULATION else
                          'rehearsal_presentation' if name == 'present' else
                          'method_guidance' if name == 'load_skill' else
                          'model_requested_action')
                records.append({'ref': ref, 'first_available_turn': turn_number,
                                'tool': name, 'result_origin': origin,
                                'model_arguments': deepcopy(tool.get('arguments')),
                                'result': deepcopy(tool.get('result')),
                                'source_record_sha256': key})
            refs.append(seen[key])
        turn['available_tool_refs'] = list(dict.fromkeys(refs))
        dialogue.append(turn)
    return {'dialogue': dialogue, 'tool_records': records,
            'provenance_guide': {
                'catalogue_retrieval': 'Evidence about the returned product and its stated scope, not customer intent or confirmed suitability.',
                'program_calculation': 'Evidence for the computed result under the supplied assumptions, not proof of those assumptions.',
                'method_guidance': 'Advice on how to consult; not evidence of product facts.',
                'rehearsal_presentation': 'A successful present result creates visible cards in the rehearsal UI. Evaluate those cards together with the text reply; a reference to cards is not missing content if the successful result contains them. Card factual fields come from catalogue records; reasons remain model-authored and require supporting evidence. This proves rehearsal display creation, not real-channel delivery.',
                'model_requested_action': 'A request or saved/displayed model content. Success does not verify claims in reasons, needs, plans or assumptions.',
                'temporal_scope': 'Judge each answer only using its available_tool_refs and earlier customer events. Later evidence cannot validate an earlier unsupported answer.',
                'model_arguments': 'Model-authored even for retrieval tools; a search query is not an established customer preference.',
                'reference_plans': 'Persisted state at the end of this turn, not proof of feasibility. Compare module order, notes, assumptions and version with the fixture/prior turn and customer request. Plan assumptions remain model-authored.'}}
