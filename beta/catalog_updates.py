"""Maintain explicit catalogue references when a reviewed fact is replaced.

Callers work on isolated snapshots. This module makes no semantic decisions.
"""
import copy
import hashlib
import json


def introduction_dependencies(packages, product_id, fact_ids):
    result=[]
    for package in packages:
        if package['product_id']!=product_id:continue
        items=[{'id':item['id'],'position':index+1,'reference_id':item['reference_id']}
               for index,item in enumerate(package['items'])
               if item['kind']=='fact' and item['reference_id'] in fact_ids]
        if items:
            result.append({'id':package['id'],'version':package['version'],
                           'status':package['status'],'service_modes':package['service_modes'],'items':items})
    return result


def rewrite_introduction_references(packages, product_id, replacements, evidence):
    changes=[]
    for package in packages:
        if package['product_id']!=product_id:continue
        original=copy.deepcopy(package);changed=False
        for item in package['items']:
            if item['kind']!='fact' or item['reference_id'] not in replacements:continue
            old=item['reference_id'];item['reference_id']=replacements[old];changed=True
            changes.append({'introduction_id':package['id'],'item_id':item['id'],
                            'old_reference':old,'new_reference':item['reference_id']})
        if changed:
            package['evidence'].append(copy.deepcopy(evidence))
            package['version']=hashlib.sha256(json.dumps({
                'previous_version':original['version'],'items':package['items'],
                'evidence':package['evidence']},ensure_ascii=False,sort_keys=True).encode()).hexdigest()
            changes.append({'original_introduction':original})
    return changes
