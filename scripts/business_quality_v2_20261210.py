"""Reviewed candidate data/method edits, plus same-model reasoning comparison.

Explicit product IDs are migration selections, never runtime semantic routing.
"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.business_quality_20261210 import OUT,read,write,freeze,configure
from beta.catalog import Catalog
from beta.catalog_release import ReceptionConfiguration,compile_catalog_release
from beta.db import put


def build():
    old=OUT/'candidate-v1'
    graph=read(old/'catalog.json');cfg=read(old/'configuration.json')
    entities={e['id']:e for e in graph['entities']}
    source=ROOT/'private/business-html-20261206/英文澳洲2.0.html'
    digest=hashlib.sha256(source.read_bytes()).hexdigest()
    route=entities['en-p11']
    assert route['evidence'][0]['sha256']==digest
    evidence={**route['evidence'][0],'pointer':'3-s5-q11',
        'quote':'Day 1: Fly into lower-altitude Nyingchi; Day 10: Tashilhunpo Monastery, then the Lhasa–Shigatse railway back to Lhasa; Day 11: Drop-off for your flight or train'}
    route['start_place']={**route['start_place'],'state':'known','value':'Nyingchi / 林芝','evidence':[evidence]}
    # Last documented city followed by drop-off, not a live flight/airport record.
    route['end_place']={**route['end_place'],'state':'known','value':'Lhasa / 拉萨（参考行程最后城市；具体送机或车站待确认）','evidence':[evidence]}
    route['facts'].append({'id':'en-p11-arrival-departure','key':'arrival_departure',
        'value':{'arrival_city':'Nyingchi / 林芝','last_itinerary_city':'Lhasa / 拉萨',
            'last_day':'Drop-off for flight or train; airport/station and connection unconfirmed',
            'external_flights':'not specified by this itinerary'},
        'evidence':[evidence],'status':'approved','audience':'customer'})
    # Separate customer-useful facts from import diagnostics in Beijing's index.
    b=entities['beijing-5d']
    b['summary']='北京5天微包团咨询：故宫、天坛、长城、胡同，可按客人兴趣讨论安排。'
    for f in b['facts']:
        if f['key']=='included_reference':
            f['value']='增补权益：故宫珍宝馆、宫事颐庭下午茶、三轮车胡同游；按具体日期确认预约与实际安排。'
    b['facts'].append({'id':'beijing-5d-offer-scope','key':'service_scope',
        'value':{'daily_plan':'Tailored reference using documented modules; exact five-day schedule unconfirmed',
                 'fare':'Specialist quote required; no published applicable fare',
                 'own_hotel':'Customer-supplied hotel can be recorded; hotel-free service and its price require confirmation',
                 'hotel_location_and_transfer':'An address supplied by the customer does not establish travel times or pickup eligibility'},
        'evidence':deepcopy(b['evidence']),'status':'approved','audience':'customer'})
    cfg['skills']['consultation']['instructions']='''Help the guest move one useful step forward. Answer the question first, using inspected product facts and the actual customer history. Show relevant material, explain a meaningful difference, or offer a reference direction. Chat can be warm and brief; expand when the guest requests detail. Source wording is evidence, not the style to imitate.
Translate an internal information gap into its practical consequence. For example, when a guest asks a price that needs confirmation, explain that an advisor needs to quote their arrangement and offer that next step; avoid a long account of empty tables or imports. If they have already booked their own hotel, acknowledge it and discuss the remaining service, without inventing its location, transfer times or a hotel-free rate. When extending a three-day reference to five days, preserve the three days and suggest genuinely additional choices or a slower pace; check the resulting itinerary rather than repeating its stops to fill days.
Let an unanswered optional question rest when you can still help. Read prior invitations as well as saved contact state; continue helping on this channel after an unanswered invitation. Record only explicit customer facts and corrections. A useful consultation can end with time to consider or a decision not to travel.'''
    cfg['skills']['contact']['instructions']='''Earn voluntary advisor contact through useful help. In sales mode, if continuing with an advisor has concrete value, briefly connect that value to an optional invitation for the guest's preferred channel. A useful itinerary, comparison or quote request is sufficient; a completed questionnaire is unnecessary. Use the actual conversation to decide timing.
Treat an invitation as part of the ongoing dialogue: if it was not answered, answer the next travel question here. If it was declined, respect that; if contact was supplied, record it and arrange the permitted handoff rather than requesting it again. The guest may later initiate sharing or ask for material. Do not make every unresolved detail another invitation.
Platform mode has no unsolicited migration. In English-advisor mode first offer useful material, and ask a contact channel when the guest wants it. Language switching preserves this mode. A proposed advisor enquiry is not already delivered; execution results determine what happened.'''
    cfg['name']='咨询推进与适用依据 · 端点及接待方法复测 V2'
    graph=Catalog.model_validate(graph).model_dump(mode='json');ReceptionConfiguration.model_validate(cfg)
    profiles=read(OUT/'profiles.json')
    profiles['flash_quality_high']={**profiles['flash_quality'],'reasoning_effort':'high'}
    write(OUT/'profiles.json',profiles)
    for tag,provider in [('candidate-v2','flash_quality'),('candidate-v2-high','flash_quality_high')]:
        target=OUT/tag;target.mkdir(exist_ok=False)
        cfg['provider']=provider
        write(target/'configuration.json',cfg);write(target/'catalog.json',graph)
        write(target/'review.json',{'source_candidate':'candidate-v1','source_html_sha256':digest,
            'review':'Development review delegated by user; no production approval',
            'changes':['P11 first/last city taken from the original 11-day sequence; flight details remain unknown',
                'Separate Beijing operational unknowns from customer-facing summary',
                'Revise existing consultation/contact methods instead of adding global bans'],
            'comparison':'Same candidate data and methods; same deepseek-flash, low versus high reasoning effort'})
        freeze(tag,8)
        manifest=read(target/'manifest.json')
        manifest['files'][str(Path(__file__).relative_to(ROOT))]=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
        write(target/'manifest.json',manifest)
    print('Two frozen Flash settings; no paid call.')


if __name__=='__main__':build()
