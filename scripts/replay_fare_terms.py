"""Read-only replay of recorded fare text, including repeat trials, not unique guests."""
import ast
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
FLASH = ROOT / 'private/field-guide-20261218/flash'
BASE = '7bd576ded1ff5f339a3b27b99dd36eca513b815d'
SAMPLE = '3cfbba209944e3638a8f824d4d8afbf8a21b806ee8381b6d76931cf3d0f33007'
BATCHES = ('age', 'clarify', 'fields', 'final', 'first', 'more', 'nodes', 'repair')
LOCALES = ((False, False), (False, True), (True, False))
PRICE = re.compile(r'[A-Z]{3}\s+\d+(?:\.\d+)?')
NOTICE = re.compile(r'(?<!\d)(\d+)\s*(?:天|days?\b)')


def _baseline():
    # Pin both functions. Importing today's comparison helper would contaminate the control.
    def function(module, name):
        blob = subprocess.check_output(
            ['git', '--no-replace-objects', 'cat-file', 'blob', f'{BASE}:beta/{module}.py'],
            cwd=ROOT, stderr=subprocess.PIPE, timeout=10,
        )
        return next(n for n in ast.parse(blob).body if isinstance(n, ast.FunctionDef) and n.name == name)

    compare = function('sales_quote_options', 'comparison_text')
    fare = function('source_reply', 'fare_text')
    if not isinstance(fare.body[0], ast.ImportFrom) or fare.body[0].module != 'beta.sales_quote_options':
        raise ValueError('Unexpected baseline import')
    fare.body.pop(0)
    env = {'Decimal': Decimal}
    exec(compile(ast.Module(body=[compare, fare], type_ignores=[]), BASE, 'exec'), env)
    return env['fare_text']


def _records():
    for batch in BATCHES:
        directory = FLASH / batch
        for path in [*directory.glob('frozen/D/*-B-1.json'), *directory.glob('points/*/result.json')]:
            trial = json.loads(path.read_text(encoding='utf-8-sig'))
            for turn in trial.get('dialogue', [trial]):
                quotes = {}
                for tool in turn['tool_evidence']:
                    result = tool['result']
                    if tool['name'] == 'quote' and result.get('quote_record_id'):
                        quotes[result['quote_record_id']] = result
                    if (tool['name'] != 'present' or result.get('kind') != 'reply'
                            or result.get('status') != 'success'):
                        continue
                    quote = quotes.get(result.get('quote_source_id'))
                    if not quote:
                        continue
                    keys = ('offers', 'references', 'conditional_offers', 'conditional_references')
                    terms = {(row.get('eligibility') or {}).get('minimum_notice_days')
                             for key in keys for row in quote.get(key, [])}
                    if not any(terms):
                        continue
                    # This frozen set has one common notice per quote. Do not generalize it.
                    days, = terms
                    args = tool['arguments']
                    en, hans = args.get('display_language') == 'en', args.get('chinese_script') == 'Hans'
                    identity = (path.relative_to(FLASH).as_posix(), turn.get('source_turn'), quote, en, hans)
                    yield identity, str(days), turn['output']


def check():
    from beta.source_reply import fare_text

    old = _baseline()
    samples = []
    scores = {k: {'total': 0, 'before': 0, 'after': 0} for k in ('regular', 'comparison', 'localized')}
    historical_matches = prices_unchanged = comparisons_unchanged = 0
    for identity, days, output in _records():
        samples.append(identity)
        _, _, quote, en, hans = identity
        comparison = bool(quote.get('party_comparison'))
        group = scores['comparison' if comparison else 'regular']
        before, after = old(quote, en, hans), fare_text(quote, en, hans)
        historical_matches += bool(before and before in output)
        group['total'] += 1
        group['before'] += NOTICE.findall(before) == [days]
        group['after'] += NOTICE.findall(after) == [days]
        for locale in LOCALES:
            before, after = old(quote, *locale), fare_text(quote, *locale)
            localized = scores['localized']
            localized['total'] += 1
            localized['before'] += NOTICE.findall(before) == [days]
            localized['after'] += NOTICE.findall(after) == [days]
            prices = PRICE.findall(before)
            prices_unchanged += bool(prices and prices == PRICE.findall(after))
            comparisons_unchanged += comparison and before == after
    digest = hashlib.sha256(json.dumps(sorted(samples), sort_keys=True).encode()).hexdigest()
    passed = (digest == SAMPLE and historical_matches == 15 and prices_unchanged == 45
              and comparisons_unchanged == 21 and scores['regular'] == dict(total=8, before=0, after=8)
              and scores['comparison'] == dict(total=7, before=7, after=7)
              and scores['localized'] == dict(total=45, before=21, after=45))
    return {'passed': passed, 'baseline': BASE, 'sample_sha256': digest, 'records': len(samples),
            'scope': 'fare_text_only_including_repeat_trials', 'model_calls': 0,
            'historical_matches': historical_matches, 'prices_unchanged': prices_unchanged,
            'comparisons_unchanged': comparisons_unchanged, **scores}


if __name__ == '__main__':
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(ROOT))
    try:
        summary = check()
    except Exception as exc:
        summary = {'passed': False, 'error_type': type(exc).__name__}
    print(json.dumps(summary, sort_keys=True))
    sys.exit(0 if summary['passed'] else 1)
