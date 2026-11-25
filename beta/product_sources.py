"""Expose product evidence separately from archived legacy scripts."""
def product_facts(route):
    result=[]
    for fact in route['facts']:
        if fact.get('status') in ('conflict','retired'):continue
        quotes=fact.get('product_quotes')
        if quotes is not None:
            if not quotes:continue
            result.append({**fact,'text':'\n'.join(quotes)})
        else:result.append(fact)
    return result


def module_outline(route):
    # Preserve layout and evidence relationships, not old mandatory send scripts.
    return [{k:v for k,v in m.items() if k!='reference_text'} for m in route['modules']]
