from scripts.build_lifecycle_replays import build,redact

def test_lifecycle_keeps_order_and_never_injects_old_answers():
 messages=[]
 for i,(direction,text,private) in enumerate([('incoming','We are two',False),('incoming','Next May',False),('outgoing','OLD ANSWER',False),('outgoing','INTERNAL NOTE',True),('incoming','I prefer June now',False)]):
  messages.append(dict(id=i,conversation_state_id=1,direction=direction,content=text,private=private,created_at=f'2026-11-01T00:00:0{i}+00:00',attachment_count=0))
 r=build({'conversations':[{'id':1,'chatwoot_conversation_id':9}],'messages':messages})['cases'][0]
 assert r['turns']==['We are two\nNext May','I prefer June now']
 assert len(r['timeline'])==5
 assert 'OLD ANSWER' not in str(r['turns']) and 'INTERNAL NOTE' not in str(r['turns'])
 assert r['semantic_replay_review']=='pending'

def test_redaction_keeps_month_and_party_but_masks_contact():
 text=redact('2人 2027年5月 a@b.com wxid_abcd1234 +886 912 345 678')
 assert '2人 2027年5月' in text
 assert 'a@b.com' not in text and 'abcd1234' not in text and '912' not in text

def test_exact_dates_survive_contact_redaction():
 assert redact('2027-03-20 to 2027/04/10')=='2027-03-20 to 2027/04/10'


def test_contact_link_preserves_channel_but_not_real_account():
 text=redact('https://line.me/ti/p/~realperson?token=secret https://wa.me/886912345678')
 assert 'line.me' in text and 'wa.me' in text
 assert 'realperson' not in text and 'secret' not in text and '912345678' not in text


def test_events_sort_by_instant_not_timezone_string():
 events=[dict(id=1,conversation_state_id=1,direction='incoming',content='earlier',private=False,created_at='2026-11-01T08:00:00+08:00'),
         dict(id=2,conversation_state_id=1,direction='outgoing',content='old response',private=False,created_at='2026-11-01T00:01:00+00:00'),
         dict(id=3,conversation_state_id=1,direction='incoming',content='later',private=False,created_at='2026-11-01T00:02:00+00:00')]
 case=build({'conversations':[{'id':1,'chatwoot_conversation_id':1}],'messages':events})['cases'][0]
 assert case['turns']==['earlier','later']
