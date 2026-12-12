"""Pin the reviewed Flash arm, keep authored cases distinct from real customer tapes."""
from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
from pathlib import Path

from scripts.advisor_sales_methods_20261213 import candidate
from scripts.advisor_flash_20261213 import BASE, read

COVERAGE_SHA = '0b7f26b30c3b815da6b304ce4310d670ad6b6740950a37010794047dbd646781'
RISKS = (900010, 900014, 900018, 900027, 900030, 900039)


def authored(path):
    if hashlib.sha256(path.read_bytes()).hexdigest() != COVERAGE_SHA:
        raise ValueError('Reconcile authored set before testing')
    branches = read(path)['branches']
    if (Counter(c['language'] for c in branches) != {'zh': 20, 'en': 20}
            or sum(c['held_out'] for c in branches) != 8
            or not set(RISKS).issubset({c['source_conversation_id'] for c in branches if not c['held_out']})):
        raise ValueError('Unexpected coverage')
    start = datetime(2026, 12, 13, 10, tzinfo=timezone(timedelta(hours=8)))
    for c in branches:
        if c['origin'] != 'authored_branch' or c['privacy_review'] != 'synthetic_no_personal_data':
            raise ValueError('Unreviewed test input')
        c.update(turn_times=[(start + timedelta(minutes=2*i)).isoformat() for i in range(len(c['turns']))],
                 timeline=[], clock_origin='simulated', complete_source_timeline=False)
    return branches


def inputs():
    path = BASE/'calibration'
    review = read(path/'review.json')
    frozen = path/'methods'
    manifest = read(frozen/'manifest.json')
    snap = candidate()
    if (review['expand'] is not True or review['candidate'] != manifest['digest']
            or manifest['digest'] != snap['digest'] or manifest['model_spec'] != snap['model_spec']
            or snap['config'] != read(frozen/'D/configuration.json')
            or snap['catalog'] != read(frozen/'D/catalog.json')):
        raise ValueError('Candidate differs from calibration')
    root = Path(__file__).resolve().parents[1]
    for name, expected in manifest['files'].items():
        if Path(name).as_posix() == 'scripts/advisor_flash_20261213.py':
            # Validation preparation was added after closing calibration.
            original = path/'calibration-runner.py'
        else:
            original = root/name
        if hashlib.sha256(original.read_bytes()).hexdigest() != expected:
            raise ValueError('Prior candidate drift: '+name)
    real = read(frozen/'cases.json')
    if real != manifest['cases'] or any(r['privacy_review'] != 'reviewed' for r in real):
        raise ValueError('Unreviewed real case')
    from scripts.advisor_scoped_20261213 import scoped
    next_snap = scoped()
    if (next_snap['digest'] != review['next_candidate']
            or next_snap['digest'] != read(path/'scoped/manifest.json')['digest']
            or next_snap['model_spec'] != snap['model_spec'] or next_snap['catalog'] != snap['catalog']):
        raise ValueError('Unreviewed sales revision')
    return next_snap, real + authored(BASE.parent/'advisor-continuity-20261212/coverage.json')
