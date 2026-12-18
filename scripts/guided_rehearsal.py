"""Isolated upgrade from a verified development release. No paid calls or activation."""
from datetime import datetime
import json
from pathlib import Path
from shutil import copyfile
from unittest.mock import patch

from beta.business_clock import frozen_business_time
from beta.catalog_release import compile_catalog_release, release_tool_contracts
from beta.config import digest
from scripts.advisor_guided_sales import SOURCE, guide_sales
from scripts.advisor_quality_cycle import ROOT, read, write, hashed, require
from scripts.advisor_validation import HISTORY, select, runtime
from scripts.guided_services import apply_services
from scripts.reception_locales import apply_locales

PARENT = ROOT/'private/reception-alignment-20261218/7eb88f1433c9-17b9f64ab714-2c2d667c'
PARENT_ID = '17b9f64ab714d0ab341a1cc342daedd72f604032d110c0fd1f89b6f6201e459b'
PARENT_MANIFEST = '299a8f471006f6aaea8befb72f61bc12174833e927fe5e4b3089f5158423ab53'


def candidate():
    prior = read(PARENT/'candidate.json')
    require(prior['trial_only'] and prior['digest']==PARENT_ID==digest({k:v for k,v in prior.items() if k!='digest'}),
            'Unexpected parent version')
    cfg = guide_sales(prior['config'])
    graph = prior['catalog']
    apply_services(cfg, graph)
    apply_locales(cfg)
    cfg['name'] = '顾问演练 · 按需使用工具与核对服务进度 · 12 月 18 日'
    intro = cfg['skills']['introduction']
    legacy = 'present(kind=introduction, '
    require(intro['instructions'].count(legacy) == 2, 'Reconcile the introduction skill')
    intro['instructions'] = intro['instructions'].replace(legacy,'show_introduction(')
    profile = {cfg['provider']:prior['model_spec']}
    with patch.dict('os.environ', MODEL_PROFILES=json.dumps(profile), PAID_MODELS_ENABLED='false'):
        snap = compile_catalog_release(cfg,graph,trial=True)
    require(snap['model_spec']==prior['model_spec'] and snap['trial_only'], 'Model or trial changed')
    for key in ('tools', 'entry_points', 'policy'):
        require(snap['config'][key]==prior['config'][key], 'Permission drift: '+key)
    require(snap['catalog']==prior['catalog'], 'Catalogue changed')
    release_tool_contracts(snap)
    return snap


def freeze():
    require(hashed(PARENT/'manifest.json') == PARENT_MANIFEST, 'Recheck parent evidence')
    snap = candidate()
    cases = select(read(PARENT/'manifest.json')['cases'],HISTORY)
    require(len(cases)==10 and sum(len(c['turns']) for c in cases)==55 and all(
        c['privacy_review']=='reviewed' and c['group']=='calibration' for c in cases), 'Unexpected history')
    paths = [*sorted((ROOT/'beta').rglob('*.py')), SOURCE, Path(__file__),
             *(ROOT/'scripts'/f for f in ('advisor_guided_sales.py','guided_services.py','reception_locales.py',
              'advisor_history_probe.py','advisor_branch_probe.py','advisor_context_diff.py','causal_replay_20261209.py',
              'review_alignment.py','tibet_compare_20261216.py','advisor_binding_review.py'))]
    files = {f.resolve().relative_to(ROOT).as_posix():hashed(f) for f in paths}
    out = ROOT/'private/guided-20261218'/(runtime()[:12]+'-'+snap['digest'][:12]+'-'+digest(files)[:8])
    for rel,sha in files.items():
        dest = out/'frozen-source'/rel
        dest.parent.mkdir(parents=True,exist_ok=True)
        if not dest.exists():
            copyfile(ROOT/rel,dest)
        require(hashed(dest)==sha, 'Frozen file mismatch: '+rel)
    manifest = dict(digest=snap['digest'], release_id='offline-'+snap['digest'][:12], cases=cases,
                    parent=PARENT_ID, files=files, model_spec=snap['model_spec'])
    for name, body in [('manifest',manifest), ('candidate',snap)]:
        path = out/(name+'.json')
        if not path.exists():
            write(path,body)
        require(read(path)==body, 'Existing capture mismatch')
    return out,snap,cases


def binding_review(snap):
    from scripts.advisor_binding_review import review
    from scripts.verify_guided_examples import verify
    result = review(snap)
    examples = verify(snap)
    require(len(examples)==len(snap['config']['advisor_examples']) and examples,
            'Incomplete example coverage')
    return {**result, 'examples_checked':len(examples),'example_checks':examples}


def main():
    from scripts import review_alignment as checks
    out,snap,cases = freeze()
    print(out,flush=True)
    with frozen_business_time(datetime.fromisoformat('2026-12-18T10:00:00+08:00')):
        for name,operation in [
            ('entries',lambda:checks.inventory(snap)), ('historical_controls',lambda:checks.controls(snap,cases)),
            ('unguided',lambda:checks.historical_nodes(snap,cases)),('guided',lambda:checks.probe(out)),
            ('permissions',lambda:checks.sales_inputs(out)),('bindings',lambda:binding_review(snap))]:
            result=operation()
            write(out/(name+'.json'),result)
            count = (sum(len(row['turns']) for row in result['rows']) if name=='guided'
                     else len(result['checks']) if name=='permissions'
                     else (result['feedback'],result['examples_checked']) if name=='bindings' else len(result))
            print(name,count,flush=True)
    print('Configuration and history only. No model responses generated.')


if __name__=='__main__':
    main()
