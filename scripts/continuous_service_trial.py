"""Compile an isolated, versioned service trial from the reviewed control."""
from copy import deepcopy
from hashlib import sha256
import json
import os
from unittest.mock import patch

from beta.catalog_release import compile_catalog_release, release_tool_contracts
from beta.catalog_service import CatalogService
from beta.config import digest
from scripts.field_candidate import ROOT, TRIAL, read
from scripts.reviewed_service_trial import SOURCE, signed_section, verify

PARENT = 'e252934ae221540f6ac778bbfaffa5273e40a71f7d7aca862c1a8828966ccba0'
METHODS = ROOT/'seed/continuous-service-20261219.json'


QUESTIONS = ROOT/'seed/interest-questions-20261219.json'


def build(*, interest_questions=False):
    baseline = read(TRIAL/PARENT[:12]/'candidate.json')
    if (not baseline['trial_only'] or baseline['digest'] != PARENT
            or digest({k:v for k,v in baseline.items() if k!='digest'}) != PARENT):
        raise ValueError('The reviewed control changed')
    cfg = deepcopy(baseline['config'])
    old, new = read(SOURCE), read(METHODS)
    for name in ('consultation','contact','reengagement'):
        row = (cfg['skills'][name] if name=='reengagement'
               else cfg['scoped_methods']['sales_'+name])
        original = row['instructions']
        if not original.startswith(old[name]):
            raise ValueError('Review method '+name)
        row['instructions'] = new[name]+original[len(old[name]):]
        if 'evidence' in row:
            row['evidence'].append(dict(source_id=METHODS.name,source_kind='operator_review',
                pointer='/'+name,sha256=sha256(METHODS.read_bytes()).hexdigest()))
    for rule in cfg['delivery_choices']['practice']:
        rule.update(new['practice'])
    for key,text in new['services'].items():
        if key in cfg['delivery_choices']['short_replies']:
            raise ValueError('Duplicate service '+key)
        cfg['delivery_choices']['short_replies'][key]=dict(text=text,topic='',after_quote=True)
    if interest_questions:
        choices = cfg['delivery_choices']['short_replies']
        edits = read(QUESTIONS)
        for key, wording in edits['offer_text'].items():
            if choices[key].get('topic') or set(wording)!=set(choices[key]['text']):
                raise ValueError('Expected a complete localized service offer')
            choices[key]['text'] = wording
        for key, question in edits['questions'].items():
            if key in choices or question.get('topic')!='interests':
                raise ValueError('Unexpected interest question '+key)
            choices[key] = question
    sections = cfg['delivery_choices']['sections']
    for key, row in new['sections'].items():
        if key in sections:
            raise ValueError('Duplicate service section '+key)
        service = CatalogService(baseline['catalog'], mode=row['modes'][0])
        sections[key] = signed_section(service, **row)
    cfg['name'] = '顾问演练 · 连续咨询与服务承接'
    profiles = json.dumps({cfg['provider']:baseline['model_spec']})
    with patch.dict(os.environ,MODEL_PROFILES=profiles,PAID_MODELS_ENABLED='false'):
        result = compile_catalog_release(cfg,deepcopy(baseline['catalog']),trial=True)
    if any(result[k]!=baseline[k] for k in ('model_spec','catalog','rules')):
        raise ValueError('Unexpected product, model or rule difference')
    release_tool_contracts(result)
    return result


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--interest-questions', action='store_true')
    snap = build(interest_questions=parser.parse_args().interest_questions)
    proof = verify(snap)
    folder = TRIAL/snap['digest'][:12]
    folder.mkdir(exist_ok=True)
    for name, data in [('candidate',snap),('projection',proof)]:
        path = folder/(name+'.json')
        if path.exists():
            if read(path)!=data:
                raise ValueError('Existing evidence differs')
        else:
            path.write_text(json.dumps(data,ensure_ascii=False,indent=2),'utf8')
    print(snap['digest'], proof['routes'],proof['tested_sections'],proof['photos'])
