"""Rehearsal-only authenticated checks. Never enables models or real sends."""
import json
from pathlib import Path
import time

import httpx

access=json.loads(Path('private/beta-access.json').read_text(encoding='utf8'))
base=access['url'].rstrip('/')
results=[]
with httpx.Client(timeout=30,headers={'Origin':'https://www.travlegu.com'}) as c:
    r=c.get(base+'/api/me');assert r.status_code==401
    r=c.post(base+'/api/login',json={'username':access['username'],'password':access['password']});assert r.status_code==200,r.text
    results.append('login')
    cookie=c.cookies.get('beta_session');assert cookie
    assert 'httponly' in r.headers['set-cookie'].lower() and 'secure' in r.headers['set-cookie'].lower()
    knowledge=c.get(base+'/api/records/knowledge').json();assert len(knowledge)==66
    assert all(k['data']['status']=='candidate' for k in knowledge)
    results.append('66 raw sources remain candidates')
    drafts=c.get(base+'/api/records/draft').json();assert drafts
    release=c.post(base+f"/api/drafts/{drafts[0]['id']}/compile").json();assert 'id' in release,release
    assert c.post(base+f"/api/releases/{release['id']}/publish").status_code==409
    assert c.post(base+f"/api/releases/{release['id']}/evaluate").status_code==409
    results.append('publication and paid evaluation gates')
    s=c.post(base+'/api/sessions',json={'release_id':release['id'],'mode':'en_consultative'}).json();assert 'id' in s
    turn={'content':'Deployment rehearsal only. Do not contact anyone.','request_id':'deployment_probe_20261125'}
    j=c.post(base+f"/api/sessions/{s['id']}/messages",json=turn).json()
    duplicate=c.post(base+f"/api/sessions/{s['id']}/messages",json=turn).json();assert duplicate==j
    with c.stream('GET',base+f"/api/jobs/{j['job_id']}/stream") as stream:
        assert stream.status_code==200 and 'text/event-stream' in stream.headers['content-type']
        events=[line for line in stream.iter_lines() if line.startswith('data:')]
    final=json.loads(events[-1][5:]);assert final['status']=='failed' and 'ModelUnavailable' in final['error'],final
    results.append('SSE stream and explicit disabled-model result; no fabricated answer')
    events=c.get(base+f"/api/sessions/{s['id']}/events").json()
    assert len([e for e in events if e['kind']=='message'])==1
    assert c.post(base+'/api/logout',headers={'Origin':'https://invalid.example'}).status_code==403
    assert c.post(base+'/api/logout').status_code==200
    assert c.get(base+'/api/me').status_code==401
    results.append('logout and CSRF')
    r=c.get(base+'/sessions/deep-link');assert r.status_code==200 and '<div id="root">' in r.text
    assert c.get(base+'/assets/not-a-real-file.js').status_code==404
    results.append('deep link and missing assets are not HTML-as-JS')
before=json.loads(Path('private/public-before.json').read_text(encoding='utf8'))
after=json.loads(Path('private/public-after.json').read_text(encoding='utf8'))
assert before==after[:len(before)],'An existing entrance or resource changed'
results.append('all 4 existing entrances and 8 asset hashes unchanged')
Path('private/public-acceptance.json').write_text(json.dumps({'checks':results,'real_model_effect':'not_tested','paid_requests':0},ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps({'passed_checks':results,'paid_requests':0}))
