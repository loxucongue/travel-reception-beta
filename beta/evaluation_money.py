"""Offline review aid: locate amounts in replies and candidate source records.

This is not a response validator, monetary parser for calculations, or verdict.
It never runs in the reception loop and cannot rewrite or suppress an answer.
"""
from decimal import Decimal, InvalidOperation
import re


MENTION = re.compile(
    r'(?P<marker>人民币|人民幣|CNY|RMB|USD|HKD|TWD|NT\$|US\$|HK\$|[¥￥$])'
    r'\s*(?:[¥￥]\s*)?(?P<amount>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)',
    re.IGNORECASE)
SOURCE_TOOLS = {'read_catalog', 'search_catalog', 'compare_options', 'quote'}


def number(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        parsed = Decimal(str(value).replace(',', '').strip())
        return format(parsed.normalize(), 'f') if parsed.is_finite() else None
    except InvalidOperation:
        return None


def mentions(text):
    if not isinstance(text, str):
        return []
    return [{'text': m.group(), 'marker': m['marker'], 'amount': number(m['amount']),
             'start': m.start(), 'end': m.end()} for m in MENTION.finditer(text)]


def source_numbers(value, path=()):
    """Return locations, not extracted source prose or model-written reasons."""
    if isinstance(value, dict):
        for key, child in value.items():
            # Source excerpts qualify facts; model reasons and arguments don't.
            if key not in ('reason', 'reasons', 'arguments', 'model_arguments'):
                yield from source_numbers(child, (*path, key))
    elif isinstance(value, list):
        for i, child in enumerate(value):
            yield from source_numbers(child, (*path, i))
    else:
        normalized = number(value)
        if normalized is not None:
            yield normalized, list(path)
        for item in mentions(value):
            yield item['amount'], list(path)


def monetary_review(output, records, available_refs):
    claims = mentions(output)
    if not claims:
        return None
    index = {}
    for record in records:
        if record['ref'] not in available_refs or record['tool'] not in SOURCE_TOOLS:
            continue
        locations = {}
        for amount, path in source_numbers(record.get('result')):
            if path not in locations.setdefault(amount, []):
                locations[amount].append(path)
        for amount, paths in locations.items():
            index.setdefault(amount, []).append({'ref': record['ref'],
                'example_paths': paths[:3], 'location_count': len(paths),
                'returned_entity_ids': record.get('returned_entity_ids', [])})
    return {'mentions': [{**claim, 'candidate_locations': index.get(claim['amount'], [])}
                         for claim in claims],
            'scope': 'Offline review index only, not an acceptance or failure verdict. '
            'Currency-prefixed numbers only; suffix-only money, ranges, written-out and translated '
            'amounts may be missed. Matching numeric values can have different currencies, units, '
            'products or party conditions, or be non-monetary metadata. All matching record refs '
            'are listed, with at most three example paths per ref; inspect the full original record. '
            'No match means no indexed evidence, not proven fabrication. A match is not price '
            'authorization. Check actual quote offers and assumptions; model prose, presentation '
            'reasons and later tool results cannot substantiate an earlier amount.'}
