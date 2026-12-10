"""Replace the followup method after a false calendar-based urgency failure."""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.business_quality_20261210 import OUT,read,write,freeze


def main():
    target=OUT/'candidate-v9';target.mkdir(exist_ok=False)
    cfg=read(OUT/'candidate-v8/configuration.json')
    cfg['name']='业务效果候选 · 有依据的轻量跟进 V9'
    cfg['skills']['reengagement']['instructions']='''A silence event is an opportunity for one useful, light contribution, or wait. Choose from the guest's unfinished decision: a new sourced highlight, an image with a short reason it fits, a simple comparison, or one easy question. An undecided date can rest while you help them imagine the trip. Keep the focus narrow; the guest is not asking for a full risk audit.
Build this contribution from the customer's own needs and inspected product facts. Earlier assistant messages show what was discussed, not proof of an itinerary, deadline or price. If a calendar claim would change the advice, read the applicable schedule and use the date tools; a reference lead time is not a personal booking deadline. Prefer a useful non-date highlight when dates or documents remain open.
Read previous invitations and explicit communication preferences. A followup need not ask for contact; when a voluntary invitation is useful, connect it to the actual next service. Stay here after a channel refusal. A declined trip, a request for space or no fresh value calls for wait. When the guest returns, continue their current question. Timing and ownership limits remain execution policy.'''
    write(target/'configuration.json',cfg)
    write(target/'catalog.json',read(OUT/'candidate-v8/catalog.json'))
    write(target/'review.json',{'source':'candidate-v8','evidence':'acceptance-v8/1228-B-1-terminal.json',
        'changes':['Replace, rather than append, the reengagement method with a narrow sourced contribution.',
                   'Generic departure calculation returns explicit weekday numbering and English names.'],
        'scope':'No keyword classification, output rewriting or additional model gate.'})
    freeze('candidate-v9',50)


if __name__=='__main__':main()
