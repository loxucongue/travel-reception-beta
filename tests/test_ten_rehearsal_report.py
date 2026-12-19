"""Synthetic 1.0/2.0 receipt and privacy checks, offline only."""
from copy import deepcopy
from hashlib import sha256
from shutil import copytree
import json
import zipfile

import pytest

from scripts import ten_rehearsal_report as report


def save(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj), 'utf8')


def example(tmp_path, monkeypatch):
    monkeypatch.setattr(report, 'TITLES', {11: '同行'})
    archive = tmp_path/'history.zip'
    alpha, beta = '2026-11-01T00:00:00.000Z', '2026-11-01T00:00:03.000Z'
    first = dict(role='客户',conversation_id=11,private=False,content='朋友',created_at=alpha)
    ai = dict(first,role='AI',status='read',content='reply </script>')
    rows = [first, ai, dict(ai,role='真人（推断）',content='human'),
            dict(first,content='Line:private123',created_at=beta),dict(ai,content='private',private=True),
            dict(ai,content='undelivered',status='failed'),dict(ai,conversation_id=12,content='other thread')]
    with zipfile.ZipFile(archive,'w') as z:
        z.writestr('原始记录.jsonl','\n'.join(map(json.dumps,rows)))
    parts = [dict(text='朋友',at=alpha),dict(text='Line:testguest11',at=beta)]
    case = dict(source_conversation_id=11,turns=['朋友\nLine:testguest11'],turn_times=[beta],
                privacy_review='reviewed',group='calibration',held_out=False)
    folder = tmp_path/'input'
    save(folder/'cases.json',[case])
    save(folder/'messages.json',{'11':[dict(index=i,source_turn=1,input=p['text'],timestamp=p['at'],
                                           masked=i==2) for i,p in enumerate(parts,1)]})
    proof = {k+'_sha256':sha256(p.read_bytes()).hexdigest() for k,p in
             [('cases',folder/'cases.json'),('messages',folder/'messages.json'),('zip',archive)]}
    save(folder/'source-proof.json',dict(proof,masks=[[11,2]]))
    raw = b'\xff\xd8\xffsynthetic'
    image = sha256(raw).hexdigest()
    (tmp_path/image).write_bytes(raw)
    manifest = dict(cases=[case],digest='pinned',model_spec=dict(model='deepseek-flash'))
    interrupted = dict(input='朋友',part_index=1,source_turn=1,job_status='cancelled',job_id='old',
                       output='UNSHOWN DRAFT',metrics={'reason':'customer_superseded','sent':False},
                       tool_evidence=[dict(name='present',result=dict(status='success',kind='introduction',
                           presentation_id='partial',items=[dict(kind='material',material_id='photo')],
                           complete=False,shown_indices=[3]))])
    turn = dict(source_turn=1,input=case['turns'][0],job_status='completed',output='final',
                metrics=dict(message_id='visible',sent=False),tool_evidence=[])
    tape = dict(case=case,digest='pinned',model_spec=manifest['model_spec'],dialogue=[turn],
                repeat=1,arm='B',customer_tape_complete=True,tail=dict(events=1,through=beta))
    for stage in ('ten19a','ten19b'):
        run = tmp_path/stage/'frozen'
        save(run/'manifest.json',manifest)
        save(run/'D/catalog.json',dict(materials=[dict(id='photo',sha256=image,status='approved')]))
        if stage=='ten19b':
            turn.update(arrival_mode='timed',parts=parts,interrupted=[interrupted])
        save(run/'D/11-B-1.json',tape)
    return archive,tape


def test_phone_compares_original_bubbles_and_timed_receipts_without_private_data(tmp_path, monkeypatch):
    archive,tape = example(tmp_path,monkeypatch)
    html = report.build(archive,notes={'ten19b':{'11':'my@email.net'}},
                        work=tmp_path,runs=tmp_path,blobs=tmp_path).read_text('utf8')
    for private in ['private123','testguest11','undelivered','UNSHOWN DRAFT',
                    'reply </script>','my@email.net','other thread','"private"']:
        assert private not in html
    data = json.loads(html.split('id="source">')[1].split('</script>')[0])
    thread, = data['threads']
    assert thread['historical']['humans']==1
    assert thread['historical']['events'][2]['human']
    a, b = [thread['versions'][key] for key in ('ten19a','ten19b')]
    first,second = a['events']
    assert first['turn']==1 and '一起处理' in first['event']
    assert second['items']==[dict(text='final')] and 'turn' not in second
    cut, later = b['events']
    assert cut['superseded'] and len(cut['items'])==1
    assert cut['items'][0]['image'] in data['images']
    assert later['at'].endswith('08:00:03')
    assert a['complete'] and b['complete'] and b['recorded_turns']==1
    assert not a['timed'] and b['timed']
    assert not a['interruptions'] and b['interruptions']==[1]
    assert '未展示' not in cut['event']
    assert '邮箱' in b['note']


@pytest.mark.parametrize('failure',['zip','digest','text','timing','wrong_part','wrong_slice',
                                    'send','delivery','retry','bad_order','blind','wrong_interrupted_turn'])
def test_refuses_mismatched_or_unsafe_sources(tmp_path,monkeypatch,failure):
    archive, tape = example(tmp_path,monkeypatch)
    row = tape['dialogue'][0]
    job = row['interrupted'][0]
    if failure=='zip':
        archive.write_bytes(archive.read_bytes()+b'changed')
    elif failure=='digest':
        tape['digest']='wrong'
    elif failure=='text':
        row['input']='changed'
    elif failure=='timing':
        row['parts'][0]['at']=row['parts'][1]['at']
    elif failure=='wrong_part':
        job['part_index']=2
    elif failure=='wrong_slice':
        job['tool_evidence'][0]['result']['shown_indices']=[]
    elif failure=='send':
        job['metrics']['sent']=True
    elif failure=='delivery':
        job['tool_evidence'][0]['result']['delivery_confirmed']=True
    elif failure=='retry':
        tape['repeat']=2
    elif failure=='bad_order':
        tape['dialogue'].append(deepcopy(row))
    elif failure=='wrong_interrupted_turn':
        job['source_turn']=4
    elif failure=='blind':
        tape['case']['held_out']=True
    save(tmp_path/'ten19b/frozen/D/11-B-1.json',tape)
    with pytest.raises(ValueError):
        report.build(archive,work=tmp_path,runs=tmp_path,blobs=tmp_path)


def test_no_substitution_for_incomplete_or_skipped_versions(tmp_path,monkeypatch):
    archive, tape = example(tmp_path,monkeypatch)
    tape.update(customer_tape_complete=False,dialogue=[],tail=None)
    save(tmp_path/'ten19b/frozen/D/11-B-1.json',tape)
    save(tmp_path/'ten19c/frozen/manifest.json',report.load(tmp_path/'ten19b/frozen/manifest.json'))
    save(tmp_path/'ten19c/frozen/D/catalog.json',{'materials':[]})
    data = report.collect(archive,['ten19a','ten19b','ten19c'],{},tmp_path,tmp_path,tmp_path)
    versions=data['threads'][0]['versions']
    assert versions['ten19a']['complete']
    assert not versions['ten19b']['complete'] and versions['ten19b']['events']==[]
    assert 'ten19c' not in versions and 'ten19c' in data['stages']



def test_preserve_finished_response_between_parts_and_distinguish_timer(tmp_path,monkeypatch):
    archive,tape=example(tmp_path,monkeypatch)
    row=tape['dialogue'][0]
    earlier=row['interrupted'][0]
    earlier.update(job_status='completed',metrics={'message_id':'shown','first_effective_seconds':1.5,'total_seconds':2.1},
                   output='committed',tool_evidence=[])
    row.update(job_status='cancelled',metrics={'reason':'customer_superseded','sent':False})
    timer=dict(job_id='due',job_status='completed',business_time='2026-11-02T03:03:10.000Z',
               terminal_action='wait',background_task=dict(purpose='value_followup'),
               metrics={'sent':False},tool_evidence=[])
    tape['dialogue'].append(timer)
    save(tmp_path/'ten19b/frozen/D/11-B-1.json',tape)
    data = report.collect(archive,['ten19b'],{},tmp_path,tmp_path,tmp_path)
    prior, cut, due = data['threads'][0]['versions']['ten19b']['events']
    assert prior['first']==1.5 and prior['items']==[dict(text='committed')]
    assert not cut['items'] and '没有展示内容' in cut['event']
    assert due['timer']=='沉默跟进' and '等待' in due['event']
    assert not due['items'] and 'guest' not in due



@pytest.mark.parametrize('kind',['quote','reply'])
def test_show_unpriced_receipts_in_place_without_claiming_a_fare(tmp_path,monkeypatch,kind):
    archive,tape=example(tmp_path,monkeypatch)
    row=tape['dialogue'][0]
    source=dict(quote_kind='unpriced',status='insufficient_data',
                party_comparison=dict(status='insufficient_data'),internal='do-not-embed')
    shown=dict(kind=kind,status='success',presentation_id='receipt',quote_source_id='offer')
    if kind=='quote':
        shown['quotation']=source
    else:
        row['tool_evidence']=[dict(name='quote',record_id='offer',result=source)]
    present=dict(name='present',result=shown)
    row.update(queue_seconds=1.82)
    row['tool_evidence'] += [present,present]
    save(tmp_path/'ten19b/frozen/D/11-B-1.json',tape)
    data=report.collect(archive,['ten19b'],{},tmp_path,tmp_path,tmp_path)
    event=data['threads'][0]['versions']['ten19b']['events'][-1]
    assert event['queue']==1.8
    gap,reply=event['items']
    assert '尚无适用报价' in gap['gap'] and '无法比较' in gap['gap']
    assert 'prices' not in gap and reply['text']=='final'
    assert 'do-not-embed' not in json.dumps(data)


def test_closed_day_cannot_turn_into_a_quote_and_conditional_price_keeps_caveats():
    quote=dict(quote_kind='unpriced',departure_check=dict(status='success',departure='2027-04-02',
        evidence=['e'],matches=[dict(field='unavailable_ranges')]))
    assert report.quote_excerpt(quote,'zh')==dict(gap='2027-04-02 · 这条线路当天不开团')
    quote=dict(conditional_offers=[dict(amount=123,currency='CNY')],party_comparison=dict(status='insufficient_data'))
    result=report.quote_excerpt(quote,'zh')
    assert result['price_label']=='条件费用'
    assert '无法比较' in result['prices'][0] and 'CNY 123' in result['prices'][1]



def test_timed_checkpoint_keeps_prefix_separate_and_no_phantom_timer(tmp_path,monkeypatch):
    archive,tape=example(tmp_path,monkeypatch)
    tape.pop('arm')
    tape.pop('repeat')
    row,=tape['dialogue']
    source=[dict(index=i,recorded_at=p['at']) for i,p in enumerate(row['parts'],1)]
    tape.update(label='11-B-1',arrival_mode='timed',arrival_log=source)
    summary=dict(job_id='summary',job_status='completed',background_task=dict(kind='summary'),
                 business_time=source[-1]['recorded_at'],result={'internal':'not visible'})
    tape['dialogue'].append(summary)
    path=tmp_path/'ten19b/frozen/D/11-B-1.json'
    def render():
        save(path,tape)
        data=report.collect(archive,['ten19b'],{},tmp_path,tmp_path,tmp_path)
        return data['threads'][0]['versions']['ten19b']
    v=render()
    assert v['complete'] and 'timer' not in v['events'][-1] and 'input_gap' not in v
    with pytest.raises(ValueError):
        tape['arrival_log']=source[:1]
        render()
    cut=row['interrupted'][0]
    cut.update(arrival_mode='timed',parts=row['parts'][:1],requests=0,tool_evidence=[])
    tape.update(dialogue=[cut],arrival_log=source,customer_tape_complete=False,pending={'stage':'reception'})
    v=render()
    assert not v['complete'] and len(v['events'])==1
    assert '未发起模型请求' in v['events'][0]['event']
    assert '另有 1 条已到达，尚无执行记录' in v['input_gap']
    tape['arrival_log']=source[:1]
    cut.update(job_status='failed',metrics={},error='BudgetExhausted: Model budget exhausted; no request sent')
    v=render()
    assert v['input_gap']=='客户消息已记录 1/2 条。第 2 条未进入本次回放。'
    assert '预算不足未发出' in v['events'][0]['failure']
    cut.update(error='ModelUnavailable: Invalid tool envelope in message stream PRIVATE')
    v=render()
    assert '工具调用格式无效' in v['events'][0]['failure'] and 'PRIVATE' not in json.dumps(v)
    tape.update(customer_tape_complete=True)
    with pytest.raises(ValueError):
        render()



def test_replayed_conversation_preserves_failures_and_folds_waits_by_job(tmp_path,monkeypatch):
    archive,tape=example(tmp_path,monkeypatch)
    turn=tape['dialogue'][0]
    turn.update(job_id='reply',job_status='failed',metrics={'sent':False})
    pending=dict(job_id='follow',job_status='evaluation_pending',tool_evidence=[],
                 background_task={'kind':'followup'},metrics={})
    for i in range(12):
        tape['dialogue'].append(dict(pending,business_time=f'2026-11-01T01:{i:02d}:00Z'))
    tape['dialogue'].append(dict(pending,job_status='failed',business_time='2026-11-01T02:00:00Z'))
    tape['dialogue'].append(dict(pending,job_id='next',job_status='completed',terminal_action='wait'))
    tape['tail']['jobs']=[dict(id='follow',status='failed'),dict(id='tail-only',status='failed'),
                          dict(id='ignored',status='evaluation_pending')]
    save(tmp_path/'ten19b/frozen/D/11-B-1.json',tape)
    v=report.collect(archive,['ten19b'],{},tmp_path,tmp_path,tmp_path)['threads'][0]['versions']['ten19b']
    assert v['complete'] and v['failed']==3
    superseded, failed, timer, waited=v['events']
    assert superseded['superseded'] and 'failure' not in superseded
    assert failed['failure']=='接待任务失败' and timer['failure']=='跟进任务失败'
    assert len(timer['deferred'])==12
    assert timer['deferred'][0].endswith('09:00:00') and timer['deferred'][-1].endswith('09:11:00')
    assert waited['event'].startswith('等待') and 'failure' not in waited
    tape.update(tail=None, pending={'stage':'followup'}, failure='observation interrupted')
    save(tmp_path/'ten19b/frozen/D/11-B-1.json',tape)
    v=report.collect(archive,['ten19b'],{},tmp_path,tmp_path,tmp_path)['threads'][0]['versions']['ten19b']
    assert v['inputs_complete'] and not v['complete'] and v['failed']==2


def test_unfinished_wait_or_superseded_task_is_not_a_failure(tmp_path,monkeypatch):
    archive,tape=example(tmp_path,monkeypatch)
    tape.update(customer_tape_complete=False,tail=None)
    pending=dict(job_id='delayed',job_status='evaluation_pending',tool_evidence=[],
                 background_task={'kind':'followup'},business_time='2026-11-01T01:00:00Z')
    tape['dialogue'] += [pending,dict(pending,business_time='2026-11-01T02:00:00Z')]
    save(tmp_path/'ten19b/frozen/D/11-B-1.json',tape)
    v=report.collect(archive,['ten19b'],{},tmp_path,tmp_path,tmp_path)['threads'][0]['versions']['ten19b']
    assert not v['complete'] and not v['failed']
    assert len(v['events'])==3
    final=v['events'][-1]
    assert final['event']=='等待后续评估' and 'failure' not in final and 'timer' not in final
    assert len(final['deferred'])==2


@pytest.mark.parametrize('invalid', [None, 'hash', 'effect', 'misbound', 'same_job', 'unknown_job'])
@pytest.mark.parametrize('reason', ['ConnectError: internal-connection-detail',
                                    'RemoteProtocolError: Server disconnected without sending a response.'])
def test_reconnect_preserves_one_guest_with_two_separate_attempts(tmp_path, monkeypatch, invalid, reason):
    archive, tape = example(tmp_path, monkeypatch)
    path = tmp_path/'ten19b/frozen/D/11-B-1.json'
    row, = tape['dialogue']
    row.update(part_index=2, job_id='second-job')
    log = [dict(index=i, recorded_at=part['at'], job_id=job)
           for i, (part, job) in enumerate(zip(row['parts'], ['old', 'first-job']), 1)]
    failed = dict(id='first-job', kind='reception', error=reason)
    tape.update(label='11-B-1', arrival_mode='timed', arrival_log=log, session_id='session',
                failed_jobs=[failed])
    prior = deepcopy(tape)
    tools = [dict(name='read_catalog', arguments={'private':'private-arg'}, result=dict(status='success'))]
    if invalid == 'effect':
        tools.append(dict(name='update_trip', result=dict(status='success')))
    prior['dialogue'][0].update(job_id=failed['id'], job_status='failed', error=failed['error'],
                                tool_evidence=tools, output='', metrics={'draft':'hidden-draft'})
    paused = path.with_suffix('.paused-2')
    save(paused, prior)
    digest = sha256(paused.read_bytes()).hexdigest()
    tape['continuations'] = [dict(after=2, sha256='mismatch' if invalid=='hash' else digest)]
    log[-1].update(job_id='second-job', failed_job_id=failed['id'])
    if invalid == 'misbound':
        row['job_id']='wrong-job'
    if invalid == 'same_job':
        log[-1]['job_id']=failed['id']
    if invalid == 'unknown_job':
        tape['failed_jobs']=[]
    save(path, tape)
    if invalid:
        with pytest.raises(ValueError):
            report.collect(archive, ['ten19b'], {}, tmp_path, tmp_path, tmp_path)
        return

    data = report.collect(archive, ['ten19b'], {}, tmp_path, tmp_path, tmp_path)
    v = data['threads'][0]['versions']['ten19b']
    assert v['complete'] and v['reconnected']==v['failed']==1
    previous, current = v['events']
    assert previous.get('superseded') and 'retry' not in previous
    assert current['ordinal']==2 and current['items']==[dict(text='final')]
    assert current['retry']['steps']==['读取产品资料 · 操作成功']
    assert '首次接待连接失败' in current['retry']['failure']
    public = report.page(data)
    for secret in ('first-job','second-job','private-arg','internal-connection-detail','hidden-draft'):
        assert secret not in public


def test_tools_distinguish_lookup_from_displayed_receipts_without_exposing_arguments():
    data = {'tool_evidence':[
        dict(name='quote', result=dict(status='success',quote_kind='unpriced')),
        dict(name='present', result=dict(status='success',kind='quote',displayed=False)),
        dict(name='present', result=dict(status='success',kind='introduction',presentation_id='one')),
        dict(name='present', result=dict(status='success',kind='introduction',presentation_id='one')),
        dict(name='present', result=dict(status='success',kind='contact_invitation',message_id='ack')),
    ], 'metrics':{'message_id':'ack'}, 'output':'text'}
    assert report.tool_steps(data, set()) == [
        '核算费用 · 仍待核价', '费用卡 · 无新增展示记录', '图文介绍 · 已展示',
        '图文介绍 · 此前已展示，未重复', '邀联 · 文字已记录',
    ]


def test_d_report_keeps_previous_html_and_notes(tmp_path, monkeypatch):
    archive, _ = example(tmp_path, monkeypatch)
    previous = tmp_path/'十段顾问实测对照.html'
    previous.write_text('keep', encoding='utf8')
    save(tmp_path/'notes.json', {'ten19a':{'11':'original note'}})
    copytree(tmp_path/'ten19b',tmp_path/'ten19d')
    path = report.build(archive, notes={'ten19d':{'11':'new note'}},
                        work=tmp_path, runs=tmp_path, blobs=tmp_path)
    assert path.name=='十段顾问实测对照-D.html'
    assert previous.read_text('utf8')=='keep'
    data = json.loads(path.read_text('utf8').split('id="source">')[1].split('</script>')[0])
    assert list(data['stages'])[-1]=='ten19d'
    versions = data['threads'][0]['versions']
    assert versions['ten19a']['note']=='original note'
    assert versions['ten19d']['note']=='new note'


def test_g_report_keeps_d_review_preserves_output_and_does_not_load_partial_batches(tmp_path, monkeypatch):
    archive,_=example(tmp_path,monkeypatch)
    copytree(tmp_path/'ten19b',tmp_path/'ten19d')
    copytree(tmp_path/'ten19b',tmp_path/'ten19g')
    save(tmp_path/'ten19e/frozen/manifest.json',{'invalid':'single-target diagnostic'})
    save(tmp_path/'notesD.json',{'ten19d':{'11':'prior assessment'}})
    save(tmp_path/'notesG.json',{'ten19g':{'11':'latest assessment'}})
    old=tmp_path/'十段顾问实测对照-D.html'
    old.write_text('previous report', encoding='utf8')
    path=report.build(archive, work=tmp_path, runs=tmp_path, blobs=tmp_path)
    assert old.read_text('utf8')=='previous report'
    assert path.name=='十段顾问实测对照-G.html'
    data=json.loads(path.read_text('utf8').split('id="source">')[1].split('</script>')[0])
    assert list(data['stages'])==['ten19a','ten19b','ten19d','ten19g']
    versions=data['threads'][0]['versions']
    assert versions['ten19d']['note']=='prior assessment'
    assert versions['ten19g']['note']=='latest assessment'
    assert data['coverage']['ten19g']==dict(total=1,complete=1,missing=0,partial=0,failed=0,
                                         recorded=2,expected=2,reconnected=0,reviewed=1)
    with pytest.raises(ValueError,match='ten-session'):
        report.collect(archive,['ten19e'],{},tmp_path,tmp_path,tmp_path)


def test_cohort_coverage_keeps_missing_and_unfinished_in_the_denominator():
    history = dict(events=[dict(guest='a'),dict(items=[dict(text='advisor')]),dict(guest='b')])
    finished = dict(complete=True,failed=1,reconnected=1,note='reviewed',events=history['events'])
    partial = dict(complete=False,failed=0,note='',events=[dict(guest='a')])
    rows = [dict(historical=history,versions={'ten19g':finished}),
            dict(historical=history,versions={'ten19g':partial})]
    rows.extend(dict(historical=history,versions={'ten19d':finished}) for _ in range(8))
    assert report.coverage(rows,'ten19g')==dict(total=10,complete=1,missing=8,partial=1,failed=1,
                                                recorded=3,expected=20,reconnected=1,reviewed=1)
