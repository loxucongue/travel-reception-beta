"""Build an isolated, auditable local trial. No provider, ledger or release writes."""
from pathlib import Path
from unittest.mock import patch
import json
from shutil import copyfile

from beta.advisor_delivery import public_basis, valid_for_product
from beta.catalog_release import compile_catalog_release
from beta.catalog_service import CatalogService
from beta.config import digest
from scripts import advisor_sales_alignment as sales
from scripts.advisor_quality_cycle import ROOT, read, write, hashed, require
from scripts.advisor_validation import HISTORY, select, runtime
from scripts.advisor_validation_ledger import WORK

PARENT = WORK/'integrated/n-24311311cd-93ca773468'
PARENT_ID = '93ca773468ed96e8b874ffd7b8ed7b08456c2523d101cebcfea5cf8bda2b2d97'
ENTRIES = ROOT/'seed/reception-entry-20261218.json'


def entries(cfg, graph):
    registry = read(ENTRIES)
    labels = {pid:(title, names) for pid,title,names in registry['products']}
    routes = {e['id']:e for e in graph['entities'] if e['kind']=='route' and e['status']=='approved'}
    entries = {}
    for p in graph['introductions']:
        if p['status']!='approved':
            continue
        pid=p['product_id']
        title, aliases = labels.get(pid, (routes[pid]['names'].get('en',pid), []))
        for mode,settings in cfg['modes'].items():
            if p['service_modes'] and mode not in p['service_modes']:
                continue
            for market in ['', *settings.get('markets',{})]:
                key = '/'.join((mode,market or 'general',pid))
                # No product access grant here. A known advertisement merely
                # makes matching authorized service methods visible earlier.
                entries[key] = dict(name=title, mode=mode, market=market, products=[pid],
                    labels=aliases,source=registry['source'] if aliases else p['id']+'@'+p['version'])
    return entries


def rebind_unchanged_answers(before, cfg, graph):
    """For this trial only, verify ALL non-introduction sources before rebinding."""
    require(cfg['delivery_choices']==before['config']['delivery_choices'], 'Verify changed customer answers')
    cache={}
    def view(mode, pid):
        if mode not in cache:
            cache[mode]=[CatalogService(cat, mode=mode).entities for cat in (before['catalog'], graph)]
        return [service[pid] for service in cache[mode]]
    def terms(p):
        return public_basis({**p, 'facts':[f for f in p['facts'] if f['key']!='introduction_copy']})
    changes=[]
    for key, row in cfg['delivery_choices']['answers'].items():
        new=set()
        for mode in row['modes']:
            old, current=view(mode,row['product_id'])
            require(valid_for_product(row,old) and terms(old)==terms(current)
                    and set(row['fact_ids']) <= {f['id'] for f in current['facts'] if f['key']!='introduction_copy'},
                    'Unreviewed change to direct answer '+key)
            new.add(public_basis(current))
        require(len(new)==1,'Answer now varies between modes')
        value=new.pop()
        if row['public_digest']!=value:
            changes.append({'id':key,'old':row['public_digest'],'new':value})
            row['public_digest']=value
    return changes


def candidate():
    prior=read(PARENT/'candidate.json')
    require(prior['trial_only'] and prior['digest']==PARENT_ID==digest({k:v for k,v in prior.items() if k!='digest'}),
            'Unexpected parent version')
    config, graph=sales.align_sales(prior['config'],prior['catalog'])
    config['name']='顾问演练 · 按入口备齐资料与销售服务 · 12 月 18 日'
    config['entry_points']=entries(config,graph)
    config['party_comparison']=True
    config['policy'].update(followup_opportunities=True,silence_evaluation_enabled=True)
    changes=rebind_unchanged_answers(prior,config,graph)
    # Recreate only the parent's public provider identity to compile locally.
    # Do not load prices, credentials or a paid profile into this process.
    profile={config['provider']:prior['model_spec']}
    with patch.dict('os.environ', MODEL_PROFILES=json.dumps(profile), PAID_MODELS_ENABLED='false'):
        snap=compile_catalog_release(config,graph,trial=True)
    require(snap['model_spec']==prior['model_spec'] and snap['config']['tools']==prior['config']['tools'],
            'Changed model or permission')
    for key in ('prices','materials','financial_terms'):
        require(snap['catalog'][key]==prior['catalog'][key], 'Changed approved catalogue boundary '+key)
    return snap, changes


def freeze():
    snap, changes=candidate()
    base=read(PARENT/'manifest.json')
    require(base['digest']==PARENT_ID,'Unexpected development manifest')
    cases=select(base['cases'],HISTORY)
    require(sum(len(c['turns']) for c in cases)==55,'Reconcile customer turns')
    review_id=digest([hashed(Path(__file__)),hashed(Path(__file__).with_name('review_alignment.py'))])
    out=ROOT/'private/reception-alignment-20261218'/(runtime()[:12]+'-'+snap['digest'][:12]+'-'+review_id[:8])
    out.mkdir(parents=True,exist_ok=True)
    files={}
    for file in [*sorted((ROOT/'beta').rglob('*.py')),ENTRIES,sales.SOURCE,Path(sales.__file__),
                 Path(__file__), *(ROOT/'scripts'/f for f in ('advisor_history_probe.py','advisor_branch_probe.py',
                 'advisor_context_diff.py','causal_replay_20261209.py','review_alignment.py','tibet_compare_20261216.py'))]:
        rel=file.resolve().relative_to(ROOT)
        dest=out/'frozen-source'/rel
        dest.parent.mkdir(parents=True,exist_ok=True)
        if dest.exists() and hashed(file)!=hashed(dest):
            raise ValueError('Preserve earlier frozen source '+str(rel))
        if not dest.exists():
            copyfile(file,dest)
        files[rel.as_posix()]=hashed(file)
    manifest=dict(digest=snap['digest'],release_id='offline-'+snap['digest'][:12],cases=cases,
                  parent=PARENT_ID,files=files,model_spec=snap['model_spec'],impact=changes)
    for name,body in [('manifest',manifest), ('candidate',snap)]:
        path=out/(name+'.json')
        if path.exists():
            require(read(path)==body, 'Unexpected existing capture')
        else:
            write(path,body)
    return out,snap,cases


if __name__=='__main__':
    print(freeze()[0])
