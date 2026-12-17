"""Prepare a source-bound development candidate without calling a provider.

The parent is the exact, reviewed Flash transcript release. Do not re-import
products or approve edited variants without checking their actual evidence.
"""
from copy import deepcopy
from pathlib import Path

from beta.catalog_release import compile_catalog_release
from beta.config import digest
from scripts.advisor_quality_cycle import ROOT, read, require, write
from scripts.advisor_validation import WORK, release, runtime
from scripts.tibet_advisor_20261216 import proof

SOURCE=ROOT/'seed/advisor-delivery-20261217.json'


def choices(material):
    answers={}
    for selected in material['bindings']:
        pid=selected['product_id']
        for part,public in selected['answers'].items():
            text=dict(zip(('zh_hant','zh_hans','en'),material['wording'][public],strict=True))
            for ordinal,basis in enumerate(selected['basis']):
                key=f"{pid.replace('-','_')}_{part}_{ordinal}"
                require(key not in answers, 'Duplicate customer answer key')
                answers[key]={**basis,'product_id':pid,'dimensions':material['dimensions'][part],'text':text}
    return dict(channels=material['channels'],answers=answers)


def amend(parent):
    config=deepcopy(parent['config'])
    package=read(SOURCE)
    require(parent['digest']==package['basis_catalog'] and
            parent['digest']==digest({k:v for k,v in parent.items() if k!='digest'}),
            'Verify the previous Flash release and its products first')
    config['delivery_choices']=choices(package)
    patch=package['method']
    for which,node in [('sales_contact',config['scoped_methods']['sales_contact']),
                       ('contact',config['skills']['contact'])]:
        marker='Record actual channel choice'
        require(node['instructions'].count(marker)==1,'Contact policy changed')
        node['instructions']=patch[which]+'\n'+node['instructions'][node['instructions'].index(marker):]
        if which=='sales_contact':
            node['evidence']=[proof(SOURCE,'method.sales_contact'),*node['evidence']]
    node=config['scoped_methods']['sales_consultation']
    node['instructions']=node['instructions']+'\n'+patch['records']
    node['evidence']=[proof(SOURCE,'method.records'),*node['evidence']]
    return config


def prepare():
    # The previous configuration and data are re-compiled and compared with
    # the paid parent. No budget is opened and no personal transcript is read.
    current, _, _=release('repair')
    parent=read(WORK/'repair/h3/candidate.json')
    require(current==parent and current['trial_only'],'Paid parent mismatch')
    snapshot=compile_catalog_release(amend(parent),parent['catalog'],trial=True)
    require(snapshot['trial_only'] and parent['model_spec']==snapshot['model_spec'] and
            parent['catalog']==snapshot['catalog'] and parent['digest']!=snapshot['digest'],
            'Unexpected change to product or provider')
    return snapshot


def save(snapshot):
    directory=WORK/'offline'/snapshot['digest'][:12]/runtime()[:12]
    directory.mkdir(parents=True,exist_ok=True)
    for name,value in [('candidate',snapshot),('configuration',snapshot['config']),
                       ('catalog',snapshot['catalog']),('source',{'digest':snapshot['digest'],'runtime':runtime()})]:
        path=directory/(name+'.json')
        if path.exists():
            require(read(path)==value,'Do not replace earlier evidence')
        else:
            write(path,value)
    return directory


if __name__=='__main__':
    snap=prepare()
    print(save(snap),snap['digest'],runtime())
