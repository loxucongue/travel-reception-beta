"""Isolated evidence/method trials. No default release, budget or server changes."""
import json
from copy import deepcopy
from pathlib import Path
from beta.catalog import Catalog
from beta.catalog_service import CatalogService

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'private/quality-evidence-20261209'
SOURCE=ROOT/'private/quality-cycle-20261208/candidate-d2'

def write(name, cfg, graph, changes):
    target=OUT/name
    target.mkdir(parents=True,exist_ok=False)
    graph=Catalog.model_validate(graph).model_dump(mode='json')
    for filename,value in [('configuration.json',cfg),('catalog.json',graph),('changes.json',changes)]:
        (target/filename).write_text(json.dumps(value,ensure_ascii=False,indent=2),'utf8')
    return graph

def main():
    cfg=json.loads((SOURCE/'configuration.json').read_text('utf8'))
    graph=json.loads((SOURCE/'catalog.json').read_text('utf8'))
    route=next(e for e in graph['entities'] if e['id']=='jiangnan-5d')
    included=next(f for f in route['facts'] if f['key']=='included')
    route['facts'].append({
        'id':'jiangnan-5d-accommodation-description','key':'accommodation_spec',
        'value':{'source_label':'四钻酒店','english_literal':'hotels described in the source as four-diamond',
                 'rating_authority':{'state':'unknown'},'equivalent_star_rating':{'state':'unknown'},
                 'named_hotels':{'state':'unknown'},
                 'review_note':'Literal translation for this base product. No rating-system equivalence is established. The separate English extension marketing phrase does not establish a certified rating for this product.'},
        'evidence':deepcopy(included['evidence']), 'audience':'customer','status':'approved'})
    cfg['name']='回答质量E · 产品原文与评级体系分开'
    graph=write('candidate-e',cfg,graph,{'scope':'data-only compared with D2','review':'Delegated development review, not production approval',
        'reason':'The prior model input contained 四钻, not 4-star-standard. The latter exists only in a retired internal extension source. Preserve literal wording without inferring a certifying body.',
        'unmodified':['prices','materials','methods','runtime','existing source text']})
    visible=CatalogService(graph).read(['jiangnan-5d'],['accommodation_spec'])
    assert visible['items'][0]['facts'][0]['value']['equivalent_star_rating']['state']=='unknown'
    cfg=deepcopy(cfg);cfg['name']='回答质量F · 依据与当前决策'
    cfg['skills']['consultation']['instructions']='''Help the guest with the decision or question they have now. Retrieve the relevant dimensions, not every document. For a product introduction use its ordered presentation; for a local question explain the relevant facts. After a displayed package, a useful implication or next step is enough; a second full summary adds little.
Before answering, distinguish what the sources establish from what the guest would need confirmed. Preserve the scope of every claim: a component is not the whole journey, a reference is not availability, and a rating label is not a different certification. In translation retain quantities, qualifications, conditions and uncertainty. A familiar travel pattern is a lead to investigate, not a missing supplier fact.
Choose a small useful answer supported by those facts. Offer a suggestion as a proposal with its unresolved requirements, rather than silently assuming the proposal works. If the guest asks for certainty that the evidence cannot establish, say what can be established and the next concrete check. Do not fill that gap with plausible logistics. Prior assistant replies are not evidence; correct them when needed.
Use the guest's current language and conversational tone. Ordinary replies can be a few short sentences; expand when the guest asks for detail. Ask only for a customer-owned detail that changes the next step. Do not explain databases or audits. A brief acknowledgment or refusal can receive a brief response. Follow the contact method when there is useful next-step help, without withholding the answer.
Example of reasoning scope, not a product fact: a source says “tickets included; evening performance optional”. It supports included tickets for the stated programme, not free entry to every show. A hotel described as central does not establish a walking distance or accessibility. Read the relevant condition or leave it unresolved; adding “usually” does not supply evidence.'''
    cfg['skills']['planning']['instructions']='''Separate recorded itinerary, customer constraints and a proposed change. Read the actual daily order, durations and any documented transport. Calculate dates with calculate_dates; change a plan with revise_plan/check_plan. These tools verify their recorded inputs, not unknown flight or service availability.
Present what is feasible from the evidence, and name unresolved dependencies that prevent a complete conclusion. Missing transport duration stays unknown instead of receiving a typical estimate. A supplier date window describes that product's operation, not weather, blooms, personal leave or inventory. If those matter, explain the specific check needed without promising its outcome.
Keep alternatives small and grounded in inspected products. A suggestion to shorten visits or add rest is a proposal; an unverified lift, transfer, room or ticket is not part of it. Preserve unchanged days and check linked accommodation, dates and costs when modifying a plan.'''
    cfg['skills']['contact']['instructions']='''When the service mode allows, connect one optional invitation to a concrete useful next step already relevant to the guest: organising the discussed itinerary for their family, preparing a tailored option, or arranging an unresolved quote. Answer their question first. A ready-to-discuss proposal can justify an invitation even if all dates and party details are not fixed; hesitation is not itself a refusal.
Check communication and actual conversation history. After an invitation without acceptance, continue helping rather than repeating it. Refusal to change channels or already provided contact details means continue the consultation here. A new travel question does not reset that history. If the guest initiates channel change, assist.
Platform mode has no unsolicited migration. English-advisor mode follows its configured guest-led contact approach. A language switch changes expression, not service mode. An invitation is not a completed contact, delivery or booking.'''
    write('candidate-f',cfg,graph,{'scope':'three method replacements compared with E; no additional semantic gate or second model',
        'purpose':'Test whether concise evidence scope and current decision methods improve final replies',
        'not_accepted_default':True})
    print(OUT)

if __name__=='__main__':main()
