"""Data-scoped rule resolution. Never interprets customer language."""
from beta.catalog import ScopedRule, compile_rules, scope_applies


def applicable(rule, entity, mode):
    return scope_applies(rule.scope, entity, mode)


def rule_selector(raw):
    # Validate once for this exact raw rule set. No process cache, no
    # cross-release reuse. Visibility and replacements still depend on
    # the entity and mode on every call, including internal permission checks.
    rules=[ScopedRule.model_validate(r) for r in raw]
    compile_rules(rules)
    by_id={r.id:r for r in rules}

    def parents(rule):
        return set(rule.replaces).union(*(parents(by_id[id]) for id in rule.replaces))

    def select(entity=None, mode=None, *, include_internal=False):
        selected=[r for r in rules if r.status=='approved' and applicable(r,entity,mode)]
        replaced=set().union(*(parents(r) for r in selected))
        return [{**r.model_dump(mode='json'),'evidence':[
                    {'source_id':e.source_id,'pointer':e.pointer,'sha256':e.sha256} for e in r.evidence]}
                for r in selected if r.id not in replaced and (include_internal or r.audience=='customer')]
    return select


def resolve_rules(raw, entity=None, mode=None, *, include_internal=False):
    return rule_selector(raw)(entity,mode,include_internal=include_internal)


def permission_denied(snapshot, name, ids=(), mode=None):
    raw=snapshot.get('rules',[])
    entities={e['id']:e for e in snapshot['catalog']['entities']}
    contexts=[None]+[entities[id] for id in ids if id in entities]
    return any(r['kind']=='permission' and r['key']=='tool:'+name and r['value'] is False
               for entity in contexts for r in resolve_rules(raw,entity,mode,include_internal=True))
