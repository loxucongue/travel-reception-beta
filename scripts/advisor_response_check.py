"""Free, fail-closed checks specific to the December 17 restricted replay."""
from hashlib import sha256
import json
import subprocess
import sys
from xml.etree import ElementTree

from scripts.advisor_quality_cycle import ROOT, require, read, hashed, write
from scripts.advisor_validation import WORK, release, runtime, BASELINE
from scripts.advisor_validation_revision import PAIRS

FILES = ['test_'+s+'.py' for s in (
    'advisor_wire','advisor_reply_scope','source_reply','consultation_delivery','connection_review','communication','communication_contract',
    'advisor_dialogue','advisor_execution_receipts','quote_presentation','calendar_arithmetic',
    'operating_dates','advisor_validation_phone','advisor_validation_ledger')]
PROOF = WORK/'repair-exchange-clearance.json'


def fingerprint():
    snap, rows, extra = release('repair')
    require([x['source_conversation_id'] for x in rows]==list(BASELINE+PAIRS)
            and sum(len(x['turns']) for x in rows)==42,
            'Only the four original histories and their existing counterexamples')
    sources = extra+[ROOT/'scripts'/('advisor_'+f+'.py') for f in
                     ('validation','validation_ledger','validation_review','validation_routes','binding_review','source_check')]
    sources += [ROOT/'tests'/name for name in FILES]
    files = {f.relative_to(ROOT).as_posix():hashed(f) for f in sources}
    return dict(digest=snap['digest'],runtime=runtime(),files=files,
                inputs=sha256(json.dumps(rows,sort_keys=True).encode()).hexdigest())


def passes(xml):
    suites=ElementTree.parse(xml).findall('.//testsuite')
    require(suites and all(int(s.attrib[k])==0 for s in suites
                           for k in ('skipped','failures','errors')), 'Incomplete targeted checks')
    count=sum(int(s.attrib['tests']) for s in suites)
    require(count>0 and {c.attrib['classname'].split('.')[-1]+'.py'
                        for s in suites for c in s.findall('testcase')}==set(FILES), 'Missing test file')
    return count


def check_clearance():
    record = read(PROOF)
    require(fingerprint()==record['candidate'], 'Changed since paid replay clearance')
    for name, expected in record['evidence'].items():
        require(hashed(WORK/name)==expected, 'Changed free validation evidence')
    require(record['passed']==passes(WORK/record['junit']), 'Wrong test result')
    return record['passed']


def validate():
    from scripts import advisor_validation_routes as routes
    from scripts.advisor_binding_review import review
    original = fingerprint()
    if not PROOF.exists():
        from scripts.advisor_validation_review import reviews_for
        initial = reviews_for('repair')
        require(len(initial)==4, 'Preserve both rounds of original customer observations')
        for key,file in [('h','repair-clearance.json'),('h2','repair-recheck-clearance.json')]:
            previous = [r for r in initial if r['key'].split('/')[0]==key]
            prior = read(WORK/file)['candidate']
            require({r['cid'] for r in previous} == {1674,870}
                    and all(r['version']==prior['digest'] and r['runtime']==prior['runtime']
                            for r in previous)
                    and prior['inputs']==original['inputs']
                    and prior['digest']!=original['digest'] and prior['runtime']!=original['runtime'],
                    'Check each earlier revision before rechecking the exact inputs')
    out=WORK/('clearance-'+original['digest'][:12]+'-'+original['runtime'][:12])
    out.mkdir(exist_ok=True)
    junit=out/'targeted.xml'
    with (out/'targeted.log').open('w', encoding='utf8') as log:
        subprocess.run([sys.executable,'-m','pytest','-q','--tb=short','--junitxml='+str(junit),
                        *[str(ROOT/'tests'/f) for f in FILES]],
                       cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,check=True,timeout=660)
    count = passes(junit)
    snap, _, _=release('repair')
    checks=review(snap,examples=True)
    require(checks['feedback']==142 and checks['examples_checked']==len(snap['config']['advisor_examples'])
            and checks['binding_count']>=469, 'Feedback mapping is incomplete')
    (out/'bindings.json').write_text(json.dumps(checks,ensure_ascii=False,indent=2),'utf8')
    routes.HERE=out
    result=routes.review(snap)
    require(len(result['routes'])==21 and result['material']['checked']==291
            and sum(result['price']['negative_tests'].values())>=205,'Incomplete product checks')
    from scripts.advisor_source_check import verify
    write(out/'requests.json', verify(WORK))
    names=[junit,out/'bindings.json',out/'线路核验明细.json',out/'线路图文预览.html',out/'requests.json']
    require(fingerprint()==original,'Candidate changed during preflight')
    if PROOF.exists():
        require(read(PROOF)['candidate']==original,'Retain previous gate before testing another candidate')
    write(PROOF, dict(candidate=original, passed=count, junit=junit.relative_to(WORK).as_posix(),
                      evidence={f.relative_to(WORK).as_posix():hashed(f) for f in names}))
    print('PASSED',check_clearance(),len(result['routes']),checks['binding_count'],checks['examples_checked'])


if __name__=='__main__':
    validate()
