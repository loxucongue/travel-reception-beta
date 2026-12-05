"""Explicit diagnostic of a frozen case/release; never counts as the full suite."""
import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from sqlalchemy import select
from beta.db import Record, Job, uid
from scripts.rehearsal_environment import environment
import beta.evaluation as evaluation


def diagnostic_cases(case_id, scenario_file=None):
    suite = (json.loads(Path(scenario_file).read_text(encoding='utf8'))['cases']
             if scenario_file else evaluation.load_suite())
    cases = [c for c in suite if c['id'] == case_id]
    if len(cases) != 1:
        raise ValueError('Choose exactly one scenario ID')
    if scenario_file:
        from beta.evaluation_fixtures import ScenarioFixture
        case = dict(cases[0])
        if case.get('mode') not in ('sales','platform') or case.get('language') not in ('zh','en'):
            raise ValueError('Supplementary case needs an explicit mode and validated language')
        if not case.get('turns') or not all(isinstance(t,str) and t.strip() for t in case['turns']):
            raise ValueError('Supplementary case needs nonempty customer turns')
        if not isinstance(case.get('rubric'),str) or not case['rubric'].strip():
            raise ValueError('Supplementary case needs an acceptance rubric')
        case['fixture'] = ScenarioFixture.model_validate(case.get('fixture',{})).model_dump(mode='json')
        case['held_out'] = False  # Newly developed diagnostics are never holdout evidence.
        cases = [case]
    return cases


async def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--source-job',required=True)
    parser.add_argument('--case',required=True)
    parser.add_argument('--scenario-file',type=Path,help='Supplementary diagnostic cases, never part of the frozen full-suite result')
    parser.add_argument('--run',action='store_true')
    parser.add_argument('--current-candidate',action='store_true',help='Compile current source-reviewed trial and current service-mode configuration')
    parser.add_argument('--experience-candidates',action='store_true',help='Include source-checked experience views in an isolated current candidate; not business approval')
    parser.add_argument('--development-assumptions',action='store_true')
    parser.add_argument('--max-output-tokens',type=int,help='Completion budget, including provider reasoning where applicable; not desired response length')
    parser.add_argument('--max-tool-rounds',type=int,choices=range(1,9),help='Diagnostic-only tool budget in a freshly compiled candidate')
    parser.add_argument('--budget-closing-trial',action='store_true',help='Explicitly enable unaccepted closing experiment in this isolated trial')
    parser.add_argument('--provider',choices=['flash'],help='New Flash candidate; historical model results are read-only')
    parser.add_argument('--thinking',choices=['enabled','disabled'],help='Compare native provider thinking settings on a new candidate snapshot')
    parser.add_argument('--reasoning-effort',choices=['low','high','max'],help='Native provider effort for an explicitly enabled-thinking diagnostic')
    args=parser.parse_args()
    if (args.provider or args.thinking or args.reasoning_effort or args.experience_candidates or args.development_assumptions or args.max_output_tokens or args.max_tool_rounds or args.budget_closing_trial) and not args.current_candidate:
        parser.error('Model overrides require --current-candidate; frozen releases are immutable')
    if args.reasoning_effort and args.thinking!='enabled':
        parser.error('--reasoning-effort requires --thinking enabled')
    cases=diagnostic_cases(args.case,args.scenario_file)
    if not args.run:
        print(json.dumps({'case':args.case,'paid_calls':False}));return
    sessions=environment()
    with sessions() as db:
        running=db.scalar(select(Job.id).where(Job.kind=='evaluation',Job.status=='running').limit(1))
        if running:raise ValueError('Another evaluation is still running; do not start competing paid batches')
        source=db.get(Job,args.source_job)
        release=db.get(Record,source.payload['release_id'])
        original_profile=release.payload['config']['provider']
        profile=args.provider or original_profile
        if profile not in json.loads(os.environ['MODEL_PROFILES']):
            raise ValueError('Historical model is read-only; use --current-candidate --provider flash for a new evaluation')
        spec=release.payload['model_spec']
        profiles=json.loads(os.environ['MODEL_PROFILES'])
        for field in ('thinking','reasoning_effort'):
            if spec.get(field) is not None:profiles[profile][field]=spec[field]
            else:profiles[profile].pop(field,None)
        if args.thinking:profiles[profile]['thinking']=args.thinking
        if args.reasoning_effort:profiles[profile]['reasoning_effort']=args.reasoning_effort
        # Hold the judge profile constant when comparing reception models.
        profiles['judge']={**profiles['flash'],'thinking':'disabled'}
        os.environ['MODEL_PROFILES']=json.dumps(profiles)
        if args.current_candidate:
            from scripts.tibet_acceptance import rehearsal_catalog
            from beta.catalog_release import default_configuration, compile_catalog_release
            from beta.db import put
            graph,manifest=rehearsal_catalog(experience_candidates=args.experience_candidates)
            if args.development_assumptions:
                from scripts.development_catalog import development_catalog
                graph,manifest=development_catalog()
            config=default_configuration('targeted-current-candidate')
            config['provider']=profile
            config['policy']=release.payload['config']['policy']
            if args.max_tool_rounds:
                config['policy']={**config['policy'],'max_rounds':args.max_tool_rounds}
            if args.max_output_tokens:
                config['policy']={**config['policy'],'max_output_tokens':args.max_output_tokens}
            config['policy']={**config['policy'],'budget_closing_response':args.budget_closing_trial}
            release=put(db,'release',{**compile_catalog_release(config,graph,trial=True),
                                      'engineering_manifest':manifest},owner='targeted-replay')
        job=Job(kind='evaluation',dedup_key=uid(),owner='targeted-replay',status='running',payload={
            'release_id':release.id,'judge_provider':'judge','critical_repeats':3,
            'business_time':source.payload['business_time'],'diagnostic_only':True,
            'source_job':source.id,'source_case':args.case,'current_candidate':args.current_candidate,
            'experience_candidates':args.experience_candidates,
            'diagnostic_max_tool_rounds':args.max_tool_rounds,
            'budget_closing_trial':args.budget_closing_trial,
            'comparison_provider':args.provider,'comparison_thinking':args.thinking,
            'comparison_reasoning_effort':args.reasoning_effort})
        db.add(job);db.commit();jid=job.id
    # Use the same input fixture and immutable release, a fresh isolated session,
    # and new runtime code. The original failure remains intact.
    evaluation.load_suite=lambda:cases
    pointer=ROOT/'private/targeted-replay.json'
    pointer.write_text(json.dumps({'job_id':jid,'source_job':args.source_job,'case':args.case}),encoding='utf8')
    print(json.dumps({'job_id':jid,'case':args.case}),flush=True)
    await evaluation.evaluate(sessions,jid)
    with sessions() as db:
        result=db.get(Job,jid)
        rows=[r.payload for r in db.scalars(select(Record).where(Record.kind=='evaluation_case',Record.owner==jid))]
        report={'diagnostic_only':True,'job_id':jid,'status':result.status,'result':result.result,'cases':rows}
    path=ROOT/'docs/tibet-stage1'/('targeted-replay-'+jid+'.json')
    path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({'path':str(path),'status':report['status']}))


if __name__=='__main__':asyncio.run(main())
