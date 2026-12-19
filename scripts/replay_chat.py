"""Render a private, offline conversation viewer for reviewed rehearsal tapes.

python -m scripts.replay_chat private/.../review-chat.json
All paths in the review index are relative to its parent. Only approved blobs,
customer-visible output and explicitly provided review notes are embedded.
"""
import base64
import hashlib
import json
from datetime import datetime, timezone, timedelta
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]


def load(path):
    return json.loads(path.read_text('utf8'))


def stamp(value):
    if not value:
        return ''
    at = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if at.tzinfo is None:
        return ''
    return at.astimezone(timezone(timedelta(hours=8))).strftime('%m月%d日 %H:%M')


def clean(value):
    # Redaction applies to this local report only. Never edit the stored tape.
    value = re.sub(r'[\w.+-]+@[\w.-]+\.\w+', '〔邮箱已隐藏〕', value)
    value = re.sub(r'(?<!\d)\+?\d(?:[ ()-]?\d){7,14}(?!\d)', lambda m:
                   m[0] if re.fullmatch(r'20\d\d-\d\d-\d\d', m[0]) else '〔号码已隐藏〕', value)
    return re.sub(r'(?i)(國旅環球顧問|旅游顾问|旅遊顧問)[a-z]{2,}', r'\1', value)


def embed(key, images, materials, folder):
    entry = materials[key]
    digest = entry['sha256']
    if not re.fullmatch('[a-f0-9]{64}', digest) or entry['status'] != 'approved':
        raise ValueError('Unapproved material')
    if digest in images:
        return digest
    raw = (folder / digest).read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError('Material hash mismatch')
    if raw.startswith(b'\x89PNG\r\n\x1a\n'):
        mime = 'png'
    elif raw.startswith(b'\xff\xd8\xff'):
        mime = 'jpeg'
    elif raw[:4] == b'RIFF' and raw[8:12] == b'WEBP':
        mime = 'webp'
    else:
        raise ValueError('Unexpected image encoding')
    images[digest] = 'data:image/' + mime + ';base64,' + base64.b64encode(raw).decode('ascii')
    return digest


def historical(case):
    if case['privacy_review'] != 'reviewed':
        raise ValueError('Only reviewed historical cases may be displayed')
    turns = []
    for event in case['timeline']:
        if event.get('private') is not False:
            continue
        who = {('customer','incoming'):'guest',('ai','outgoing'):'agent',
               ('inferred_human','outgoing'):'advisor'}.get((event['attribution'],event['direction']))
        if not who:
            continue
        items = []
        if event.get('text'):
            items.append({'text':clean(event['text'])})
        if event.get('attachment_count'):
            items.append({'missing':event['attachment_count']})
        if items:
            turns.append({'at':stamp(event['timestamp']), 'who':who, 'items':items})
    return {'label':'1.0 原对话','turns':turns,'old':True,'notes':[],
            'summary':'仅显示历史公开消息。附件原件未随记录提供，未用新版素材替换。'}


def price_rows(quotation):
    rows = []
    for field in ('offers','references','conditional_offers','conditional_references'):
        for item in quotation.get(field, []):
            if not item.get('currency') or not item.get('amount'):
                continue
            row = {k:item.get(k) for k in ('amount','currency','party_min','party_max','valid_from','valid_until','unit')}
            row['dates'] = item.get('eligible_departure_dates') or []
            row['type'] = {'shared':'拼团','private':'包团'}.get(item.get('group_type'),'')
            rows.append(row)
    return rows


def resolved_rows(dialogue):
    """A deferred timer snapshot is not a second contact or an unfinished job once resolved."""
    done=set()
    rows=[]
    for row in reversed(dialogue):
        job=row.get('job_id')
        if (job in done and row.get('job_status')=='evaluation_pending' and 'input' not in row
                and not any(row.get(k) for k in ('output','metrics','error','terminal_action','tool_evidence'))):
            continue
        if job and row.get('job_status') in ('completed','cancelled') and 'input' not in row:
            done.add(job)
        rows.append(row)
    return rows[::-1]


def itinerary_summary(card):
    itinerary=(card.get('details') or {}).get('itinerary')
    if not isinstance(itinerary,dict):
        return ''
    lines=[]
    for day in itinerary.get('days',[]):
        parts=[a['value'] for a in day.get('activities',[]) if isinstance(a.get('value'),str)]
        if type(day.get('day')) is int and parts:
            lines.append(f"第{day['day']}天  "+clean('、'.join(parts)))
    return '\n'.join(['〔行程卡节选 · 已记录的每日活动〕',*lines]) if lines else ''


def ordered_items(elements, images, materials, folder):
    for element in elements:
        if element['kind']=='material':
            yield {'image':embed(element['material_id'],images,materials,folder)}
        elif element['kind']=='text' and element.get('value'):
            yield {'text':clean(element['value'])}


def replay(tape, images, materials, folder):
    turns,quotes,seen = [],{},set()
    for record in resolved_rows(tape['dialogue']):
        turn = {'who':'agent','at':stamp(record.get('business_time')), 'items':[]}
        if record.get('input'):
            turn['guest'] = clean(record['input'])
        else:
            turn['scheduled'] = True
        items = turn['items']
        for tool in record['tool_evidence']:
            result = tool.get('result') or {}
            if tool['name']=='quote' and tool.get('record_id'):
                quotes[tool['record_id']] = result
            if (tool['name']!='present' or result.get('status')!='success'
                    or result.get('already_presented')):
                continue
            receipt = result.get('presentation_id')
            if receipt and receipt in seen:
                continue
            if receipt:
                seen.add(receipt)
            if result.get('kind')=='introduction':
                items.extend(ordered_items(result['items'],images,materials,folder))
            for card in result.get('cards',[]):
                if 'display_items' in card:
                    # The audit fields on reviewed cards are not a second message.
                    items.extend(ordered_items(card['display_items'],images,materials,folder))
                    continue
                if result.get('kind')=='itinerary' and (summary:=itinerary_summary(card)):
                    items.append({'text':summary})
                if card.get('reason'):
                    items.append({'text':clean(card['reason'])})
                for mid in card.get('material_ids',[]):
                    items.append({'image':embed(mid,images,materials,folder)})
            if receipt and result.get('quote_source_id'):
                quote = quotes.get(result['quote_source_id'], {})
                items.append({'prices':price_rows(quote)})
        if record.get('output'):
            items.append({'text':clean(record['output'])})
        if record.get('terminal_action')=='handoff':
            turn['event']='演练交接 · 未实际联系'
        elif record.get('terminal_action')=='wait':
            turn['event']='选择等待 · 未发消息'
        elif not items and record.get('job_status')=='cancelled' and record.get('metrics',{}).get('reason')=='current_policy':
            turn['event']='跟进按现行策略取消 · 未发消息'
        elif not items:
            turn['event']='没有可展示的回复'
        turns.append(turn)
    if not (tape.get('customer_tape_complete') and tape.get('tail')):
        turns.append({'event':'演练中断 · 未完成','items':[]})
    return turns


def build(index, folder=ROOT/'data/blobs'):
    base=index.parent
    config=load(index)
    images,threads={},[]
    for c in config['threads']:
        thread={'name':c['name'],'id':c['id'],'versions':[],'real':bool(c.get('history'))}
        source=None
        for version in c['versions']:
            path=(base/version['file']).resolve()
            tape=load(path)
            parent=path.parent.parent
            manifest=load(parent/'manifest.json')
            case,=[k for k in manifest['cases'] if k['source_conversation_id']==c['id']]
            if case['privacy_review'] not in ('reviewed','synthetic_no_personal_data'):
                raise ValueError('Unreviewed case')
            if tape['digest']!=manifest['digest'] or int(path.name.split('-')[0])!=c['id']:
                raise ValueError('Wrong release or case')
            if source and case['turns']!=source['turns']:
                raise ValueError('Mismatched input tapes')
            source=case
            catalog=load(path.parent/'catalog.json')
            turns=replay(tape,images,{m['id']:m for m in catalog['materials']},folder)
            notes=version.get('notes',[])
            for note in notes:
                if not 1<=note[0]<=len(turns) or note[1] not in ('good','warn','bad'):
                    raise ValueError('Invalid review position')
            thread['versions'].append(dict(turns=turns,label=version['label'],notes=notes,
                                           summary=version['summary'],status=version['status']))
        if thread['real']:
            thread['versions'].append(historical(source))
        threads.append(thread)
    payload=json.dumps(dict(threads=threads,images=images),ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c')
    template=Path(__file__).with_suffix('.html').read_text('utf8')
    result=index.with_suffix('.html')
    result.write_text(template.replace('__CHAT_JSON__',payload),'utf8')
    print(result, len(threads),'chats,',len(images),'images,', result.stat().st_size,'bytes')
    return result


if __name__=='__main__':
    build(Path(sys.argv[1]).resolve())
