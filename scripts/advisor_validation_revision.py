"""Compile isolated customer-advisor revisions from the verified F source."""
from copy import deepcopy
from datetime import datetime, timezone, timedelta
from pathlib import Path

from beta.catalog_release import compile_catalog_release
from scripts.advisor_quality_cycle import read, require, ROOT
from scripts.tibet_advisor_20261216 import proof

METHODS = ROOT/'seed/advisor-consult-20261217.json'
REPAIR = ROOT/'seed/advisor-repair-20261217.json'
RECHECK = ROOT/'seed/advisor-recheck-20261217.json'
EXCHANGE = ROOT/'seed/advisor-exchange-20261217.json'
FIXTURES = ROOT/'seed/advisor-checkpoints-20261217.json'
# Day meanings, desk status, conditional prices and refusals have both
# affirmative and contrary circumstances. Never replace real tapes with these.
PAIRS = (91001,91002,91003,91004,91005,91006,91007,90003,90004,90027,91017)
SALES = (91008,91009,91010,91011,91012,91013,91014,91015,91016)
OTHER = (90001,90002,90005,90006,90007,90008,90009,90010,90011,90012,90013,
         90014,90015,90016,90017,90018,90019,90020,90021,90022,90023,90024,
         90025,90026,90028,90029,90030)


def revise(draft, patch, source=METHODS):
    config = deepcopy(draft)
    config['connection_review'] = True
    config['name'] = '顾问演练 · 客户原话与服务边界 · 12 月 17 日'
    # Only the existing supported upper bound. The per-request charge cap,
    # single main model, action limits and channel permissions are unchanged.
    config['policy']['timeout_seconds'] = 180
    for key in ('sales_consultation','sales_planning','sales_contact'):
        method = config['scoped_methods'][key]
        ptr = key
        if key == 'sales_contact':
            ptr = 'sales_contact_opening'
            marker = 'For a message with a voluntary invitation'
            old = method['instructions']
            require(old.count(marker) == 1, 'Check invitation receipt contract')
            method['instructions'] = patch[ptr] + '\n' + old[old.index(marker):]
        else:
            method['instructions'] = patch[ptr]
        method['evidence'] = [proof(source,ptr),*method['evidence']]
    for skill in ('pricing', 'reengagement'):
        config['skills'][skill]['instructions'] = patch[skill]
    sample, = [x for x in config['advisor_examples'] if x['mode']=='sales' and x['occasion']=='quoted'
               and not x.get('market') and not x.get('product_ids')]
    for field, ptr in [('service_line','quoted_service'),('help','quoted_help'),('contrast','quoted_contrast')]:
        sample[field] = patch[ptr]
        sample['evidence'].append(proof(source,ptr))
    return config


def repair_config(draft, source=REPAIR):
    # Replace the existing advice in place, retaining the validated data
    # recording and date-tool instructions, without changing any route rule.
    config = deepcopy(draft)
    patch = read(source)
    config['consultation_closing'] = True
    config['name'] = '顧問演練 · 一次問清與溝通紀錄 · 12 月 17 日'
    for key in ('sales_consultation','sales_planning','sales_contact'):
        method = config['scoped_methods'][key]
        old = method['instructions']
        marker = {'sales_planning':'日期更正用 update_trip',
                  'sales_contact':'Record actual channel choice'}.get(key)
        if marker:
            require(old.count(marker)==1,'Reconcile the existing method')
        method['instructions'] = patch[key]+('\n'+old[old.index(marker):] if marker else '')
        method['evidence'] = [proof(source,key),*method['evidence']]
    config['skills']['reengagement']['instructions'] = patch['reengagement']
    for key, edits in patch['examples'].items():
        row, = [x for x in config['advisor_examples']
                if x['mode']=='sales' and x['occasion']==key and not x.get('market')
                and not x.get('product_ids')]
        require(edits.keys() <= {'help','contrast','sample','service_line','situation'},
                'Scope change in method edit')
        row.update(edits)
        row['evidence'].append(proof(source,'examples.'+key))
    return config


def fixtures():
    start = datetime(2026,12,17,2,tzinfo=timezone.utc)
    rows = []
    for number,(mode,goal,*text) in enumerate(read(FIXTURES), 91001):
        rows.append(dict(id=f'synthetic-{number}',source_conversation_id=number,
            review_focus=goal, group='synthetic', origin='designed', mode=mode,
            turns=text, timeline=[], held_out=False, privacy_review='synthetic',
            turn_times=[(start+timedelta(minutes=k)).isoformat() for k in range(len(text))]))
    return rows


DECISIONS = ROOT/'seed/advisor-service-decisions.json'


def service_config(parent):
    """Reuse the verified H4 delivery contracts with a single set of methods."""
    from scripts.advisor_trial_delivery import amend
    cfg = amend(parent)
    cfg['delivery_choices']['combined_answers'] = True
    patch = read(DECISIONS)
    cfg['name'] = '顧問演練 · 以客人當前決定為主'
    cfg['identity'] = patch['identity']
    for key, marker in [('sales_contact','Record actual channel choice'),
                        ('sales_consultation',None),('sales_planning','幾號到、要玩幾天')]:
        method = cfg['scoped_methods'][key]
        original = method['instructions']
        if marker:
            require(original.count(marker) == 1, 'Changed operational method contract')
        method['instructions'] = patch[key]+('\n'+original[original.index(marker):] if marker else '')
        method['evidence'].insert(0, proof(DECISIONS,key))
    pricing = cfg['skills']['pricing']
    pricing['instructions'] = patch['pricing']+'\n'+pricing['instructions'].split('\n',1)[1]
    cfg['skills']['reengagement']['instructions'] = patch['reengagement']
    return cfg


def prepare(stage, snap, rows):
    from scripts.advisor_validation import select, BASELINE, HISTORY
    if stage in ('facts','repair'):
        ids=BASELINE+PAIRS
    elif stage=='sales':
        ids=HISTORY+SALES+OTHER+PAIRS
    elif stage=='full':
        ids=HISTORY+PAIRS+SALES
    else:
        raise ValueError('Undeclared development phase')
    cfg = revise(snap['config'], read(METHODS))
    extra = [Path(__file__),METHODS,FIXTURES]
    if stage in ('repair','sales','full'):
        cfg = repair_config(cfg)
        extra.extend((REPAIR, RECHECK, EXCHANGE))
        cfg['name']='顧問演練 · 接續當前問題 · 12 月 17 日'
        # Replace the coaching text. Do not repeat the previous version or
        # edit the release facts, permissions or the update_trip contract.
        for name, text in read(RECHECK).items():
            method=cfg['scoped_methods'][name]
            before=read(REPAIR)[name]
            require(method['instructions'].startswith(before), 'Review earlier method edit')
            method['instructions']=text+method['instructions'][len(before):]
            method['evidence'].insert(0, proof(RECHECK,name))
        cfg['name']='顧問演練 · 接續問題與資料依據 · 12 月 17 日'
        edits=read(EXCHANGE)
        for name in ('sales_consultation','sales_contact','sales_planning'):
            method=cfg['scoped_methods'][name]
            old=method['instructions']
            if name=='sales_consultation':
                key=name
                text=edits[key]
            else:
                key=name+'_opening'
                marker='Record actual channel choice' if name=='sales_contact' else '幾號到、要玩幾天'
                require(old.count(marker)==1,'Reconcile previous task evidence before changing this method')
                text=edits[key]+'\n'+old[old.index(marker):]
            method['instructions']=text
            method['evidence'].insert(0,proof(EXCHANGE,key))
    if stage in ('sales','full'):
        from scripts import advisor_trial_delivery as delivery
        parent = compile_catalog_release(cfg, snap['catalog'], trial=True)
        cfg = service_config(parent)
        extra.extend([Path(delivery.__file__),delivery.SOURCE,DECISIONS])
    if stage=='repair':
        extra.append(Path(__file__).with_name('advisor_response_check.py'))
    compiled = compile_catalog_release(cfg, snap['catalog'], trial=True)
    require(compiled['catalog']==snap['catalog'] and compiled['model_spec']==snap['model_spec']
            and all(compiled['config'][k]==snap['config'][k] for k in ('tools','modes','direct_text_approvals')),
            'Reconcile source facts or tool grants')
    return compiled, select(rows+fixtures(),ids), extra
