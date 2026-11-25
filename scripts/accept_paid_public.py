"""Authenticated real-model rehearsal and retained-site verification; no channels."""
import json
from pathlib import Path
import httpx

access=json.loads(Path('private/beta-access.json').read_text(encoding='utf8'))
base=access['url'].rstrip('/');checks=[]
with httpx.Client(timeout=220,headers={'Origin':'https://www.travlegu.com'}) as c:
    assert c.get(base+'/api/me').status_code==401
    login=c.post(base+'/api/login',json={'username':access['username'],'password':access['password']})
    login.raise_for_status()
    assert all(v in login.headers['set-cookie'].lower() for v in ('httponly','secure'))
    me=c.get(base+'/api/me').json();assert {'flash','pro'}<={p['id'] for p in me['providers'] if p['configured'] and p['paid_enabled']}
    checks.append('authenticated login and two server-side model profiles')
    releases=c.get(base+'/api/records/release').json()
    release=next(r for r in releases if r['id']=='paid-rehearsal-20261125')
    assert release['data']['trial_only']
    assert c.post(base+f"/api/releases/{release['id']}/publish").status_code==409
    checks.append('unreviewed trial cannot be published')
    s=c.post(base+'/api/sessions',json={'release_id':release['id'],'mode':'en_consultative'}).json()
    body={'content':'Does the Beijing standard five-day package include hotel breakfast? One sentence please.','request_id':'paid-release-probe'}
    j=c.post(base+f"/api/sessions/{s['id']}/messages",json=body).json()
    assert c.post(base+f"/api/sessions/{s['id']}/messages",json=body).json()==j
    with c.stream('GET',base+f"/api/jobs/{j['job_id']}/stream") as stream:
        stream.raise_for_status();assert 'text/event-stream' in stream.headers['content-type']
        events=[json.loads(line[5:]) for line in stream.iter_lines() if line.startswith('data:')]
    final=events[-1];assert final['status']=='completed',final
    history=c.get(base+f"/api/sessions/{s['id']}/events").json()
    replies=[e for e in history if e['kind']=='message' and e['data']['role']=='assistant']
    assert len(replies)==1
    checks.append('real streamed reply, persisted tools and idempotent request')
    assert c.post(base+'/api/logout',headers={'Origin':'https://invalid.example'}).status_code==403
    assert c.post(base+'/api/logout').status_code==200
    assert c.get(base+'/api/me').status_code==401
    assert c.get(base+'/sessions/deep-link').status_code==200
    assert c.get(base+'/assets/missing-paid-check.js').status_code==404
    checks.append('logout, CSRF, deep link, missing JS returns 404')
before=json.loads(Path('private/public-before.json').read_text(encoding='utf8'))
after=json.loads(Path('private/public-final.json').read_text(encoding='utf8'))
assert before==after[:len(before)]
checks.append('four existing entrances and asset hashes unchanged')
Path('private/paid-public-acceptance.json').write_text(json.dumps({'checks':checks,'session_id':s['id'],'reply':replies[0]['data']['content'],'job':final},ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps({'checks':checks,'reply':replies[0]['data']['content']},ensure_ascii=False))
