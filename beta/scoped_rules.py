"""Data-scoped rule resolution. Never interprets customer language."""
from beta.catalog import ScopedRule, compile_rules


def applicable(rule, entity, mode):
    scope=rule.scope
    if scope.service_modes and mode not in scope.service_modes: return False
    if entity is None:
        return not (scope.product_ids or scope.supplier_ids or scope.destination_ids)
    destinations=set(entity.get('destination_ids',[]))
    if entity['kind']=='destination': destinations.add(entity['id'])
    return (not scope.product_ids or entity['id'] in scope.product_ids) and (not scope.supplier_ids or entity.get('supplier_id') in scope.supplier_ids) and (not scope.destination_ids or bool(destinations & set(scope.destination_ids)))


def resolve_rules(raw, entity=None, mode=None, *, include_internal=False):
    rules=[ScopedRule.model_validate(r) for r in raw]
    compile_rules(rules)
    by_id={r.id:r for r in rules}
    selected=[r for r in rules if r.status=='approved' and applicable(r,entity,mode)]
    def parents(rule):
        return set(rule.replaces).union(*(parents(by_id[id]) for id in rule.replaces))
    replaced=set().union(*(parents(r) for r in selected))
    # Raw source excerpts do not belong in model tool results.
    return [{**r.model_dump(mode='json'),'evidence':[{'source_id':e.source_id,'pointer':e.pointer,'sha256':e.sha256} for e in r.evidence]}
            for r in selected if r.id not in replaced and (include_internal or r.audience=='customer')]


def permission_denied(snapshot, name, ids=(), mode=None):
    raw=snapshot.get('rules',[])
    entities={e['id']:e for e in snapshot['catalog']['entities']}
    contexts=[None]+[entities[id] for id in ids if id in entities]
    return any(r['kind']=='permission' and r['key']=='tool:'+name and r['value'] is False
               for entity in contexts for r in resolve_rules(raw,entity,mode,include_internal=True))
