"""Actual public rehearsal entry and catalogue smoke, no channel capability."""
import json,hashlib
from pathlib import Path
import httpx

access=json.loads(Path('private/beta-access.json').read_text(encoding='utf8'))
receipt=json.loads(Path('private/remote-catalog-import.json').read_text(encoding='utf8'))
base=access['url'].rstrip('/');checks=[]
with httpx.Client(timeout=240,headers={'Origin':'https://www.travlegu.com'}) as c:
 assert c.get(base+'/api/me').status_code==401
 r=c.post(base+'/api/login',json={'username':access['username'],'password':access['password']});r.raise_for_status()
 assert 'httponly' in r.headers['set-cookie'].lower() and 'secure' in r.headers['set-cookie'].lower()
 routes=c.get(base+'/api/domain/route?limit=200').json();assert len(routes)==9
 materials=[]
 for offset in range(0,250,50):materials+=c.get(base+f'/api/domain/material?offset={offset}&limit=50').json()
 assert len(materials)==213 and all(m['data']['available'] for m in materials)
 scenarios=[]
 for offset in range(0,150,50):scenarios+=c.get(base+f'/api/domain/scenario?offset={offset}&limit=50').json()
 assert len(scenarios)==131
 checks.append('9 routes, 213 verified material references, 131 standalone scenarios')
 sample=materials[0];blob=c.get(base+'/api/materials/'+sample['id']+'/content');blob.raise_for_status()
 assert hashlib.sha256(blob.content).hexdigest()==sample['data']['sha256'] and 'html' not in blob.headers['content-type']
 checks.append('authenticated binary material matches source hash')
 draft=receipt['draft_id']
 assert c.post(base+f'/api/drafts/{draft}/compile').status_code==422
 r=c.post(base+f'/api/drafts/{draft}/compile?trial=true');r.raise_for_status();release=r.json()
 assert release['data']['trial_only'] and len(release['data']['routes'])==9
 assert c.post(base+f"/api/releases/{release['id']}/publish").status_code==409
 checks.append('unreviewed catalogue compiles only as trial; formal publication blocked')
 r=c.post(base+'/api/sessions',json={'release_id':release['id'],'mode':'en_consultative'});r.raise_for_status();s=r.json()
 body={'content':'Does the standard Beijing five-day trip include hotel breakfast? Please answer just this question.','request_id':'all-route-smoke'}
 r=c.post(base+f"/api/sessions/{s['id']}/messages",json=body);r.raise_for_status();job=r.json()
 assert c.post(base+f"/api/sessions/{s['id']}/messages",json=body).json()==job
 with c.stream('GET',base+f"/api/jobs/{job['job_id']}/stream") as stream:
  stream.raise_for_status();assert 'text/event-stream' in stream.headers['content-type']
  events=[json.loads(line[5:]) for line in stream.iter_lines() if line.startswith('data:')]
 assert events[-1]['status']=='completed',events[-1]
 history=c.get(base+f"/api/sessions/{s['id']}/events").json()
 replies=[e for e in history if e['kind']=='message' and e['data']['role']=='assistant'];assert len(replies)==1
 checks.append('real-model streamed turn, persisted source tools and duplicate request suppression')
 assert c.get(base+'/sessions/direct/deep-link').status_code==200
 assert c.get(base+'/assets/missing-all-route.js').status_code==404
 assert c.post(base+'/api/logout',headers={'Origin':'https://invalid.example'}).status_code==403
 assert c.post(base+'/api/logout').status_code==200 and c.get(base+'/api/me').status_code==401
 checks.append('deep link, missing JS 404, CSRF, logout')
result={'runtime':httpx.get(base+'/api/health',timeout=30).json()['version'],'release_id':release['id'],'checks':checks,'model_spec':release['data']['model_spec'],'reply':replies[0]['data']['content'],'job':events[-1]}
Path('private/all-route-public-acceptance.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps(result,ensure_ascii=False))
