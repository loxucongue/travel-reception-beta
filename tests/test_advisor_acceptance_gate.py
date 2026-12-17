"""Wholly invented case IDs, labels and receipts. No rehearsal data or credentials."""
from copy import deepcopy
from hashlib import sha256

import pytest

from scripts.advisor_acceptance_gate import CHECKS, DIMENSIONS, MODES, RISKS, assess, manifest_sha256


def digest(value):
    return sha256(value.encode()).hexdigest()


def fixture_case(i):
    return dict(id=f'fiction{i}', source_id=f'family{i}', input_sha256=digest(f'tape{i}'),
                language='zh' if i<20 else 'en', mode=MODES[i % 4],
                origin='history' if i<12 else 'design',
                guest_turns=3 if i<9 else 2 if i<33 else 1)


def attempt(manifest, case, n=1, **changes):
    entry = dict(case_id=case['id'], attempt=n, version=deepcopy(manifest['version']),
                 evidence_sha256=digest(f"trial {case['id']} {n}"),
                 language=case['language'], mode=case['mode'], input_sha256=case['input_sha256'],
                 grade='可用', observed=True, critical=False, reviewed=True, guest_turns=case['guest_turns'])
    return {**entry, **changes}


def pair(i, tag=''):
    return dict(id=f'route{i}', intro_turn=1, qa_turn=2,
                intro_receipt=f'{tag}intro{i}', qa_receipt=f'{tag}answer{i}')


def cohort(stage='independent'):
    independent = stage=='independent'
    cases = [fixture_case(i) for i in range(40 if independent else 10)]
    m = dict(stage=stage,cases=cases,supplements=[],
             version=dict(model='deepseek-flash',settings=digest('profile'),
                          code=digest('code'),config=digest('catalog')))
    rows = [attempt(m,c) for c in cases]
    if independent:
        m['risks'] = {risk:cases[i]['id'] for i,risk in enumerate(RISKS)}
        m['products'] = {f'route{i}':list(MODES) for i in range(21)}
        for i in range(21):
            rows[i]['products'] = [pair(i)]
        rows.extend(attempt(m,c,n) for c in cases[:6] for n in (2,3))
    else:
        for i,k in enumerate(CHECKS):
            rows[i]['checks'] = {k:'positive'}
            rows[i+5]['checks'] = {k:'negative'}
        for row in rows:
            row['comparison'] = {k:'相当' for k in DIMENSIONS}
    return m, rows


def run(m, rows, excluded=('unrelated',)):
    return assess(m, rows, expected_sha256=manifest_sha256(m), excluded_sources=excluded)


def test_independent_first_transcripts_and_technical_retry_are_separate():
    m, rows = cohort()
    rows += [attempt(m,m['cases'][0],4)]
    rows[0].update(grade='中断',technical=True,observed=False,guest_turns=1)
    for i in range(1,5):
        rows[i]['grade'] = '影响接待'
    retry = next(r for r in rows if r['attempt']==2 and r['case_id']==rows[0]['case_id'])
    retry.update(grade='可润色',products=[pair(0,'second')])
    report = run(m,rows[::-1])
    assert report['ready'] and not report['stops']
    counts = report['counts']
    assert counts['attempts']==53 and counts['multi']==33 and counts['guest_turns']==82
    assert counts['acceptable']==counts['required']==36 and counts['denominator']==40
    assert counts['languages']=={'zh':20,'en':20} and set(counts['modes'])==set(MODES)
    assert report['first_attempts']['fiction0']==2 and report['first_attempts']['fiction1']==1
    assert report['interrupted']==[('fiction0',1)]
    assert report['by_origin']['history']['completed']==12
    assert report['by_origin']['design']['completed']==28
    assert report['business_approval']=='not_assessed'
    assert set(report['risks'].values())=={3} and len(report['products'])==21
    retry['grade']='影响接待'
    assert run(m,rows)['stops']==['quality_threshold']


def test_supplement_and_retries_never_rescue_primary_failures():
    m, rows = cohort()
    for row in rows[:5]:
        row['grade']='明显影响接待'
    for i in range(41,51):
        m['supplements'].append(fixture_case(i))
        rows.append(attempt(m,fixture_case(i)))
    result = run(m,rows)
    assert result['counts']['acceptable']==35 and result['supplements']['acceptable']==10
    assert result['stops']==['quality_threshold']


@pytest.mark.parametrize('kind', ['interrupted','repeat','extra','grade'])
def test_no_critical_breach_can_hide(kind):
    m, rows = cohort()
    if kind=='interrupted':
        rows[0].update(grade='中断',observed=False,critical=True,technical=True)
        rows.append(attempt(m,m['cases'][0],4))
    elif kind=='repeat':
        rows[-1]['critical']=True
    elif kind=='extra':
        m['supplements'].append(fixture_case(41))
        rows.append(attempt(m,fixture_case(41),critical=True))
    else:
        rows[2]['grade']='不可接受'
    report=run(m,rows)
    assert not report['ready'] and 'critical_failure' in report['stops']
    assert len(report['critical'])==1


def test_interruptions_do_not_satisfy_risk_counts_or_complete_a_case():
    m, rows = cohort()
    rows[-1].update(grade='中断',technical=True,observed=False)
    r = run(m,rows)
    assert 'incomplete_cases' in r['stops'] and 'insufficient_risk_repeats' in r['stops']
    assert r['risks'][RISKS[-1]]==2 and r['counts']['acceptable']==40
    rows.pop()
    assert run(m,rows)['stops']==['insufficient_risk_repeats']
    assert run(m,[])['counts']['completed']==0


def test_supplement_may_be_pinned_to_a_risk_but_cannot_share_votes():
    m, rows = cohort()
    extra = fixture_case(51)
    m['supplements']=[extra]
    m['risks'][RISKS[1]]=extra['id']
    rows.extend(attempt(m,extra,n) for n in (1,2))
    assert run(m,rows)['stops']==['insufficient_risk_repeats']
    rows.append(attempt(m,extra,3))
    assert run(m,rows)['ready']
    m['risks'][RISKS[2]]=extra['id']
    with pytest.raises(ValueError,match='distinct'):
        run(m,rows)


@pytest.mark.parametrize('field', ['source_id','input_sha256'])
def test_relabelled_duplicates_and_development_leaks(field):
    m, rows = cohort()
    first, other = m['cases'][:2]
    with pytest.raises(ValueError,match='contaminated'):
        run(m,rows,[first[field]])
    with pytest.raises(ValueError,match='exclusion'):
        run(m,rows,[])
    other[field]=first[field]
    with pytest.raises(ValueError,match='duplicate'):
        run(m,rows)


@pytest.mark.parametrize('field,value', [
    ('language','en'), ('origin','design'), ('guest_turns',False),
    ('mode','unknown'), ('id','fiction2'), ('input_sha256','short')])
def test_reject_bad_roster(field,value):
    m, rows = cohort()
    m['cases'][0][field]=value
    with pytest.raises(ValueError):
        run(m,rows)


@pytest.mark.parametrize('field', ['code','config','settings','model'])
def test_manifest_must_be_pinned_externally_and_every_attempt_use_that_version(field):
    m, rows = cohort()
    expected=manifest_sha256(m)
    m['cases'].reverse()
    with pytest.raises(ValueError,match='manifest hash'):
        assess(m,rows,expected_sha256=expected,excluded_sources=['seen'])
    rows[-1]['version'][field]=digest('other')
    with pytest.raises(ValueError,match='version'):
        run(m,rows)


def test_pinned_manifest_cannot_allow_another_provider():
    m, rows = cohort()
    m['version']['model']='fictional'
    for row in rows:
        row['version']['model']='fictional'
    with pytest.raises(ValueError,match='version'):
        run(m,rows)


@pytest.mark.parametrize('field,value', [
    ('attempt',0),('attempt',True),('case_id','unknown'),('guest_turns',0),
    ('observed',False),('grade','中断'),('grade','pass'),('reviewed',False),
    ('critical',0),('mode','platform'),('language','en'),('input_sha256',digest('other')),
    ('evidence_sha256',digest('trial fiction1 1'))])
def test_reject_untrusted_attempts(field,value):
    m, rows = cohort()
    rows[0][field]=value
    with pytest.raises(ValueError):
        run(m,rows)


def test_duplicate_and_skipped_attempts_rejected():
    m, rows = cohort()
    with pytest.raises(ValueError, match='duplicate'):
        run(m,rows+[rows[-1]])
    with pytest.raises(ValueError, match='earlier'):
        run(m,rows[1:])


def test_coverage_uses_distinct_multiturn_witnesses_and_preserves_line_scope():
    m, rows = cohort()
    rows[1]['products'] = [pair(0,'second')]
    rows[0]['products'].append(pair(1))
    report = run(m,rows)
    assert report['ready'] and report['products']['route0']=='fiction1'
    rows[1].pop('products')
    assert run(m,rows)['stops']==['missing_product_journeys']
    m['products']['route0']=['platform']
    with pytest.raises(ValueError,match='permissions'):
        run(m,rows)


@pytest.mark.parametrize('field,value',[('qa_turn',1),('intro_turn',0),('qa_turn',4),
                                         ('intro_receipt',''),('qa_receipt','intro1')])
def test_product_requires_ordered_distinct_receipts(field,value):
    m, rows = cohort()
    rows[0]['products'][0][field]=value
    with pytest.raises(ValueError):
        run(m,rows)


def test_supplement_can_supply_actual_missing_mode_and_product():
    m, rows = cohort()
    for row in m['cases'] + rows:
        if row['mode']=='platform':
            row['mode']='sales'
    rows[17].pop('products')
    assert set(run(m,rows)['stops'])=={'missing_modes','missing_product_journeys'}
    extra = dict(fixture_case(51),guest_turns=2,mode='platform')
    m['supplements']=[extra]
    rows.append(attempt(m,extra,products=[pair(17,'extra')]))
    assert run(m,rows)['ready']


def test_only_primary_development_counts_and_paired_evidence_is_required():
    m, rows = cohort('development')
    rows[0]['grade']='影响接待'
    assert run(m,rows)['ready']
    rows[1]['grade']='影响接待'
    rows.append(attempt(m,m['cases'][0],2))
    assert run(m,rows)['stops']==['quality_threshold']
    rows[1]['grade']='可润色'
    rows[0].pop('checks')
    rows[-1]['checks']={'quote':'positive'}
    report=run(m,rows)
    assert report['missing_checks']=={'quote':['positive']} and not report['ready']
    extra = dict(m['cases'][0],id='extra',input_sha256=digest('counterfactual'))
    m['supplements']=[extra]
    rows.append(attempt(m,extra,checks={'quote':['positive','negative']}))
    report=run(m,rows)
    assert report['ready'] and report['counts']['acceptable']==9
    rows[-1].update(critical=True)
    assert not run(m,rows)['ready']


def test_historical_comparison_per_client_per_dimension_never_blocks_quality():
    m, rows = cohort('development')
    for i,row in enumerate(rows):
        row['comparison']=dict(
            concerns='更好' if i<2 else '不可比',
            invite='相当' if i<2 else '较差' if i==2 else '不可比',
            followup='相当' if i<3 else '不可比',
            quote='相当' if i<8 else '较差')
    rows.append(attempt(m,m['cases'][2],2,comparison={dim:'更好' for dim in DIMENSIONS}))
    result=run(m,rows)
    cmp=result['comparison']
    assert result['ready']
    assert cmp['concerns']['status']=='insufficient' and cmp['concerns']['comparable']==2
    assert cmp['invite']['status']=='below' and cmp['invite']['counts']['较差']==1
    assert cmp['followup']['status']=='comparable' and cmp['followup']['comparable']==3
    assert cmp['quote']['status']=='comparable' and cmp['quote']['comparable']==10
    del rows[3]['comparison']['quote']
    report=run(m,rows)
    assert report['ready'] and report['comparison']['quote']['status']=='insufficient'


def test_cannot_relabel_earlier_history_as_a_different_guest_or_origin():
    m, rows = cohort()
    rows[0]['source_id']='substitute'
    with pytest.raises(ValueError,match='frozen'):
        run(m,rows)
    rows[0].update(source_id=m['cases'][0]['source_id'],origin='design')
    with pytest.raises(ValueError,match='frozen'):
        run(m,rows)


def test_false_check_flags_cannot_satisfy_development_polarities():
    m, rows = cohort('development')
    rows[0]['checks']={'quote':{'positive':False,'negative':False}}
    with pytest.raises(ValueError,match='check evidence'):
        run(m,rows)
