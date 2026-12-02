"""Keep complete event timelines; never feed historical assistant answers as new user turns."""
import json,re,hashlib
from datetime import datetime
from urllib.parse import urlsplit
from collections import defaultdict,Counter
from pathlib import Path

def redact(text):
 dates=[]
 def keep_date(match):
  dates.append(match.group());return '__DATE_'+chr(65+len(dates)-1)+'__'
 text=re.sub(r'\b(?:19|20)\d{2}[-/]\d{1,2}[-/]\d{1,2}\b',keep_date,text)
 text=re.sub(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}', 'guest@example.invalid',text)
 text=re.sub(r'(?i)\bwxid_[a-z0-9_]+','wxid_test_unsearchable',text)
 def redact_link(match):
  # Preserve channel evidence, not the real account or tracking parameters.
  host=(urlsplit(match.group()).hostname or '').lower()
  return 'https://'+host+'/[联系标识已脱敏]' if host in {'line.me','lin.ee','wa.me','api.whatsapp.com','weixin.qq.com'} else '[链接已脱敏]'
 text=re.sub(r'https?://\S+',redact_link,text)
 text=re.sub(r'(?<!\d)(?:\+?\d[\d ()-]{7,}\d)(?!\d)','[联系电话已脱敏]',text)
 for i,date in enumerate(dates):text=text.replace('__DATE_'+chr(65+i)+'__',date)
 return text

def build(data):
 groups=defaultdict(list)
 for m in data['messages']:groups[m['conversation_state_id']].append(m)
 cases=[];counts=Counter()
 for conversation in data['conversations']:
  events=sorted(groups[conversation['id']],key=lambda x:(datetime.fromisoformat(x['created_at']),x['id']))
  turns=[];turn_times=[];timeline=[];pending=[];pending_time=None
  def flush():
   if pending:
    turns.append('\n'.join(pending));turn_times.append(pending_time);pending.clear()
  for e in events:
   public=not e['private'];incoming=e['direction']=='incoming'
   text=redact(e.get('content') or '')
   timeline.append({'source_event':e['id'],'timestamp':e['created_at'],'direction':e['direction'],'private':bool(e['private']),
                    'text':text,'attachment_count':e.get('attachment_count',0)})
   if public and incoming:
    if text.strip():pending.append(text);pending_time=e['created_at']
    elif e.get('attachment_count'):counts['attachment_only_messages']+=1
   elif public:flush()
  flush()
  if not turns:counts['no_text_customer_turns']+=1;continue
  identity=hashlib.sha256(str(conversation['id']).encode()).hexdigest()[:16]
  cases.append({'id':'real-'+identity,'turns':turns,'turn_times':turn_times,'timeline':timeline,'complete_source_timeline':True,
                'source_conversation_id':conversation['chatwoot_conversation_id'],'semantic_replay_review':'pending',
                'privacy_review':'pending_names_and_freeform_ids','attachment_content_available':False})
 return {'cases':cases,'inventory':{'source_conversations':len(data['conversations']),'eligible_text_conversations':len(cases),
   'customer_turns':sum(len(c['turns']) for c in cases),'long_conversations_10plus':sum(len(c['turns'])>=10 for c in cases),**counts}}
if __name__=='__main__':
 root=Path('private/lifecycle-20261202');source=json.loads((root/'source-private.json').read_text(encoding='utf8'))
 result=build(source);(root/'replay-candidates-private.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
 print(json.dumps(result['inventory']))
