"""Coverage is measured from completed evidence, not a count of test definitions."""

def coverage(suite, results, repeats):
    expected={(c['id'],r) for c in suite for r in range(3 if c.get('critical') else 1)}
    completed={(r['case_id'],r['repeat']) for r in results if not r.get('failure') and r.get('model_assessment') is not None}
    unique={c.get('base_id',c['id']):c for c in suite if not c.get('variant')}
    languages={lang:sum(c.get('language')==lang for c in unique.values()) for lang in ['zh','en']}
    multi=sum(len(c['turns'])>=2 for c in unique.values())
    variants={(c.get('language'),c.get('variant')) for c in suite if c.get('variant')}
    required={(lang,variant) for lang in ['zh','en'] for variant in ['customer_message','handoff','declined','already_followed','night']}
    missing_events=[]
    for case in suite:
        events=case.get('fixture',{}).get('events',[])
        if not events: continue
        for repeat in range(3 if case.get('critical') else 1):
            row=next((r for r in results if r['case_id']==case['id'] and r['repeat']==repeat),None)
            actual=[turn['event'] for turn in (row or {}).get('dialogue',[]) if 'event' in turn]
            from beta.evaluation_fixtures import ScenarioFixture
            if actual != [e.model_dump(mode='json') for e in ScenarioFixture(events=events).events]:
                missing_events.append([case['id'],repeat])
    held={c['id'] for c in suite if c.get('held_out')}
    held_done=bool(held) and all((id,0) in completed for id in held)
    missing=sorted(expected-completed)
    complete=(not missing and repeats==3 and len(unique)>=40 and min(languages.values())>=20 and multi>=12
              and required<=variants and not missing_events and held_done
              and len({c.get('topic') for c in unique.values() if c.get('critical')})>=6)
    return {'complete':complete,'independent_scenarios':len(unique),'languages':languages,'multi_turn':multi,
            'missing_runs':missing,'missing_event_runs':missing_events,'held_out_completed':held_done,
            'missing_variants':sorted(required-variants)}
