"""Separate retrieved evidence from model-authored actions for offline review.

This labels provenance by tool contract, never by customer wording or semantics.
It does not alter the saved conversation or decide whether a claim is correct.
"""
from copy import deepcopy
import hashlib
import json


RETRIEVAL = {'search_catalog', 'read_catalog', 'compare_options'}
CALCULATION = {'quote', 'calculate_dates', 'check_plan'}


def evidence_entities(tool):
    """Index explicit result IDs, never infer selection from words or queries."""
    result = tool.get('result') or {}
    name = tool.get('name')
    collection = {'read_catalog': 'items', 'search_catalog': 'matches',
                  'compare_options': 'options'}.get(name)
    ids = []
    for item in result.get(collection, []) if collection else []:
        if name == 'search_catalog' and isinstance(item, dict):
            item = item.get('entity')
        if isinstance(item, dict) and isinstance(item.get('id'), str):
            ids.append(item['id'])
    if name == 'quote':
        # effective_query was bound by the executor; raw requested IDs alone
        # are not evidence of a successful calculation for that product.
        query = result.get('effective_query') or {}
        if isinstance(query.get('product_id'), str):
            ids.append(query['product_id'])
    return list(dict.fromkeys(ids))


def configured_methods(snapshot, mode, outputs):
    """Recover frozen guidance for offline review, never trust copied tool prose.

    This is the union of methods enabled by the mode and observed successful
    calls. It is not product evidence or an assertion about initial activation.
    """
    from beta.catalog_runtime import system_context
    tools=[];loads=[];actions=[]
    for turn in outputs:
        for call in turn.get('tool_evidence',[]):
            if (call.get('result') or {}).get('status')!='success':continue
            name=call.get('name')
            if name not in tools:tools.append(name)
            if isinstance(call.get('arguments'),dict):
                actions.append({'tool':name,'arguments':deepcopy(call['arguments'])})
            if name=='load_skill' and isinstance(call.get('arguments'),dict):
                loads.append({'tool':name,'arguments':deepcopy(call['arguments']),
                              'result':{'status':'success'}})
    methods,_=system_context(snapshot,mode,{'current_turn_actions':actions,'retrieved_evidence':{
        'release_digest':snapshot['digest'],'successful_tools':tools,'sources':loads}})
    return {'methods':methods,
        'scope':'Frozen configured guidance applicable to the mode or selected by successful tools in this replay. This union is not a claim all methods were active from the first turn. Judge business delivery against the actual guest need and execution records, including legitimate partial or interrupted work. Guidance does not establish product facts or prove compliance.'}


def assessment_view(outputs):
    dialogue, records, seen = [], [], {}
    customer_turn=0
    for turn_number, original in enumerate(outputs, 1):
        turn = deepcopy(original)
        if 'input' in turn:customer_turn+=1
        turn['step']=turn_number
        turn['customer_turn']=customer_turn if 'input' in turn else None
        metrics = turn.pop('metrics', {})
        if metrics.get('completion_scope'):
            turn['completion_scope'] = metrics['completion_scope']
        if turn.get('terminal_action') == 'awaiting_human' and not turn.get('output'):
            turn['assessment_scope'] = {
                'kind':'protected_human_wait', 'assistant_answer_expected':False,
                'meaning':'The runtime already yielded ownership to a human. Assess the preceding handoff decision and its evidence, not this empty output as a missing AI answer. Human service after handoff was not replayed; it is untested, never an AI success.'}
        else:
            turn['assessment_scope'] = {'kind':'assistant_action',
                'meaning':'Assess the actual answer, tool actions and saved state. Later corrections cannot erase earlier wrong claims.'}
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
                          'conversation_history' if name == 'read_history' else
                          'model_requested_action')
                records.append({'ref': ref, 'first_available_turn': turn_number,
                                'tool': name, 'result_origin': origin,
                                'returned_entity_ids': evidence_entities(tool),
                                'model_arguments': deepcopy(tool.get('arguments')),
                                'result': deepcopy(tool.get('result')),
                                'source_record_sha256': key})
            refs.append(seen[key])
        turn['available_tool_refs'] = list(dict.fromkeys(refs))
        # An index, not an evidence filter: prior products remain available for
        # legitimate comparisons. Selection still requires customer evidence.
        turn['evidence_by_entity'] = {}
        for record in records:
            if record['ref'] in turn['available_tool_refs']:
                for entity_id in record['returned_entity_ids']:
                    turn['evidence_by_entity'].setdefault(entity_id, []).append(record['ref'])
        from beta.evaluation_money import monetary_review
        money = monetary_review(turn.get('output'), records, turn['available_tool_refs'])
        if money is not None:
            turn['monetary_review_aid'] = money
        dialogue.append(turn)
    return {'dialogue': dialogue, 'tool_records': records,
            'provenance_guide': {
                'catalogue_retrieval': 'Evidence about the returned product and its stated scope, not customer intent or confirmed suitability.',
                'program_calculation': 'Evidence for the computed result under the supplied assumptions, not proof of those assumptions.',
                'method_guidance': 'Advice on how to consult; not evidence of product facts.',
                'conversation_history': 'Original messages in the same conversation with speaker attribution. Assistant messages prove previous communication, not product facts. Customer messages can support needs only within their stated scope and later corrections.',
                'rehearsal_presentation': 'A successful present result creates visible cards in the rehearsal UI. Evaluate those cards together with the text reply; a reference to cards is not missing content if the successful result contains them. Card factual fields come from catalogue records; reasons remain model-authored and require supporting evidence. This proves rehearsal display creation, not real-channel delivery.',
                'model_requested_action': 'A request or saved/displayed model content. Success does not verify claims in reasons, needs, plans or assumptions.',
                'temporal_scope': 'Judge each answer only using its available_tool_refs and earlier customer events. Later evidence cannot validate an earlier unsupported answer.',
                'product_scope': 'evidence_by_entity indexes returned products, never customer selection. Identify which product each claim concerns from the customer dialogue and sourced trip.selected_route; a selection saved by the model still needs customer evidence. When the customer changes routes, previous route facts remain valid for that previous route only. Do not transfer its compensation, price, hotel or other terms to the newly selected route. Comparisons may legitimately use several products. Unknown terms on one product are not contradicted by known terms on another. Missing IDs in this index mean unindexed, not unusable; inspect original result conditions and evidence.',
                'step_numbers': 'Use explicit step numbers; customer_turn excludes background tasks. Do not invent or renumber steps.',
                'awaiting_human': 'The runtime deliberately suspends automated answers after a handoff. Review whether the triggering handoff was justified and helpful; do not treat protected waiting as a model timeout or pretend an advisor replied. Post-handoff consultation quality cannot be evaluated without the human response.',
                'model_arguments': 'Model-authored even for retrieval tools; a search query is not an established customer preference.',
                'reference_plans': 'Persisted state at the end of this turn, not proof of feasibility. Compare module order, notes, assumptions and version with the fixture/prior turn and customer request. Plan assumptions remain model-authored.'}}
