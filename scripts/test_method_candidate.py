"""Frozen full-dialogue comparison; candidate is local and never auto-published."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import tibet_acceptance as runner
from scripts.run_lifecycle_population import population
from scripts.test_bundle_scope import CASE
from beta.config import digest
from scripts import lifecycle_catalog as catalog_module


async def main(args):
    path = (args.method_file or ROOT / 'docs/flash-hardening-20261206/method-candidate.json').resolve()
    candidate = json.loads(path.read_text(encoding='utf8'))
    if not candidate['trial_only'] or candidate['business_approved']:
        raise ValueError('Diagnostic candidate only')
    source_path = ROOT / 'private/lifecycle-20261202/replay-candidates-private.json'
    source = json.loads(source_path.read_text(encoding='utf8'))
    if args.full_matrix and (args.matrix_case or args.source_conversation or args.case):
        raise ValueError('Full matrix cannot be filtered')
    if args.matrix_case and (args.source_conversation or args.case):
        raise ValueError('Select frozen matrix or source dialogues, not both')
    selected_sources=args.source_conversation or [1308]
    available={c['source_conversation_id']:c for c in population(source)}
    if set(selected_sources)-available.keys():raise ValueError('Unknown source conversation')
    suite=[available[source_id] for source_id in selected_sources]
    for case in suite:case['held_out']=False  # Explicit diagnostic selection, never a holdout.
    if not args.source_conversation:suite.append(CASE)
    if args.case:
        suite = [c for c in suite if c['id'] in args.case]
        if len(suite) != len(set(args.case)):
            raise ValueError('Unknown diagnostic case')
    old_suite, old_cfg, old_fp = runner.final_suite, runner.default_configuration, runner.fingerprint
    old_catalog = catalog_module.lifecycle_catalog
    import beta.evaluation as evaluation_module
    old_reception = evaluation_module.reception

    async def history_reception(sessions, job_id, provider_factory):
        from scripts.history_context_candidate import HistoryDataProvider
        return await old_reception(sessions, job_id,
            provider_factory=lambda profile: HistoryDataProvider(profile, provider_factory))

    def catalog():
        graph, manifest = old_catalog()
        if args.pricing_candidate:
            from scripts.lifecycle_price_rules import apply_content_review
            review_path = args.pricing_review.resolve()
            manifest['pricing_content_candidate'] = apply_content_review(graph, json.loads(review_path.read_text(encoding='utf8')))
        if getattr(args,'discovery_summary',None):
            from scripts.discovery_summary_review import apply_discovery_summaries
            manifest['discovery_summaries']=apply_discovery_summaries(graph,
                json.loads(args.discovery_summary.read_text(encoding='utf8')))
        if getattr(args,'fact_structure',None):
            from scripts.lifecycle_claim_review import apply_claim_review
            graph,decisions=apply_claim_review(graph,json.loads(args.fact_structure.read_text(encoding='utf8')))
            manifest['fact_structure_review']=decisions
        if getattr(args,'material_facts',None):
            from scripts.material_fact_review import apply_material_facts
            graph,decisions=apply_material_facts(graph,json.loads(args.material_facts.read_text(encoding='utf8')),
                                                ROOT/'private/material-blobs')
            manifest['material_fact_review']=decisions
        return graph, manifest

    def configuration(name):
        cfg = old_cfg(name)
        if args.candidate:
            for key, body in candidate['skills'].items():
                cfg['skills'][key]['instructions'] = body
            for mode, names in candidate.get('core_skills', {}).items():
                if mode not in cfg['modes'] or any(name not in cfg['skills'] for name in names):
                    raise ValueError('Candidate core method must exist in this mode configuration')
                cfg['modes'][mode]['core_skills'] = names
        return cfg

    def fingerprint():
        base = old_fp()
        paths = [Path(__file__), path, source_path, ROOT / 'scripts/test_bundle_scope.py',
                 args.pricing_review.resolve(),
                 ROOT / 'scripts/history_context_candidate.py']
        if getattr(args,'discovery_summary',None):
            paths.extend([args.discovery_summary.resolve(),ROOT/'scripts/discovery_summary_review.py'])
        if getattr(args,'fact_structure',None):
            paths.extend([args.fact_structure.resolve(),ROOT/'scripts/lifecycle_claim_review.py'])
        if getattr(args,'material_facts',None):
            paths.extend([args.material_facts.resolve(),ROOT/'scripts/material_fact_review.py'])
        files = {**base['files'], **{p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}}
        return {'files': files, 'method_candidate': args.candidate, 'pricing_candidate': args.pricing_candidate,
                'history_as_data': args.history_as_data,
                'sha256': digest({'files': files, 'method_candidate': args.candidate, 'pricing_candidate': args.pricing_candidate,
                                 'history_as_data': args.history_as_data})}

    try:
        def selected_suite(graph):
            if args.full_matrix:
                return old_suite(graph)
            if not args.matrix_case:
                return suite
            full = old_suite(graph)
            wanted = set(args.matrix_case)
            selected = [dict(c, held_out=False) for c in full if c['id'] in wanted]
            if len(selected) != len(wanted):
                raise ValueError('Unknown frozen matrix case')
            return selected  # Diagnostic exposure; never claim an untouched holdout.
        runner.final_suite = selected_suite
        runner.default_configuration = configuration
        runner.fingerprint = fingerprint
        catalog_module.lifecycle_catalog = catalog
        if args.history_as_data:evaluation_module.reception = history_reception
        await runner.run(argparse.Namespace(run=args.run, resume=None, case=[] if args.full_matrix else args.matrix_case or [c['id'] for c in suite],
            thinking=args.thinking, reasoning_effort=args.reasoning_effort, judge_thinking='disabled', temperature=.2,
            budget_file=args.budget_file, max_rounds=None, budget_closing_response=False))
    finally:
        runner.final_suite, runner.default_configuration, runner.fingerprint = old_suite, old_cfg, old_fp
        catalog_module.lifecycle_catalog = old_catalog
        evaluation_module.reception = old_reception


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--run', action='store_true')
    parser.add_argument('--candidate', action='store_true')
    parser.add_argument('--method-file', type=Path)
    parser.add_argument('--pricing-candidate', action='store_true')
    parser.add_argument('--pricing-review', type=Path, default=ROOT / 'docs/flash-hardening-20261206/pricing-content-review.json')
    parser.add_argument('--history-as-data', action='store_true', help='Isolated prior-dialogue representation experiment; no default runtime change')
    parser.add_argument('--discovery-summary',type=Path,help='Reviewed exact public facts for existing summary field; trial data only')
    parser.add_argument('--fact-structure',type=Path,help='Source-hashed trial fact representation; does not change reception logic')
    parser.add_argument('--material-facts',type=Path,help='Visually reviewed source-asset facts for an isolated candidate')
    parser.add_argument('--thinking', choices=['disabled','enabled'], default='disabled')
    parser.add_argument('--reasoning-effort', choices=['low','high'], default='low')
    parser.add_argument('--case', action='append')
    parser.add_argument('--source-conversation', type=int, action='append')
    parser.add_argument('--matrix-case', action='append', help='Existing frozen acceptance case; exposed as diagnostic')
    parser.add_argument('--full-matrix', action='store_true', help='Use the entire unchanged acceptance suite, including critical repeats and holdouts')
    parser.add_argument('--budget-file', type=Path, default=ROOT / 'private/lifecycle-budget-20261206.json')
    asyncio.run(main(parser.parse_args()))
