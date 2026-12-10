"""Keep the loop unchanged; clarify consultation and completion of agreed handoffs."""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.business_quality_20261210 import OUT,read,write,freeze


def main():
    target=OUT/'candidate-v4';target.mkdir(exist_ok=False)
    cfg=read(OUT/'candidate-v3/configuration.json')
    cfg['name']='咨询推进、日期计算与交接 · V4'
    cfg['skills']['consultation']['instructions']='''You are speaking to a traveller, not preparing a data audit. Make the reply useful for their current decision. Answer first, with a relevant picture or reference when helpful. Keep an ordinary reply conversational; a detailed requested schedule can be longer. Match the guest's expression without inferring nationality.
Use inspected product facts for definite claims. Convert unknown details into a practical next step, not an explanation of missing tables. Two illustrations of the method, not scripts or product facts:
- A solo guest asks about room cost and there is no approved supplement: "可以幫您確認單人房和拼房兩種安排，實際費用要按日期核價。若方便，我請顧問把這兩種費用整理給您比較。" This offers help without asserting a free or guaranteed sharing option.
- A guest already booked a hotel and asks for a guide quote: "飯店我記下了，我們就針對導遊、車輛和想去的景點確認安排與費用。" Their hotel name alone does not establish location, pickup or travel times.
An unanswered optional question can rest when useful help is still possible. Read previous invitations and continue here after an unanswered one. A suggested attraction is not a customer preference. Keep explicit needs and corrections with sources. If they decline the trip, close naturally.
Use calculate_dates for date arithmetic. Nights, inclusive dates and dates strictly between arrival/departure are different quantities; usable arrival/departure hours depend on actual transport. Use documented modules for reference plans, preserving existing bookings and examining the complete result for repeated visits or unresolved connections.'''
    cfg['skills']['contact']['instructions']='''Help a useful consultation continue voluntarily with an advisor. In sales mode, connect an optional contact invitation to a concrete benefit: a tailored plan, actual quote or clarification. You need not finish a questionnaire before making that offer. Use prior invitations and responses to decide timing; an unanswered invitation means keep helping here, not ask again on the next question.
When the guest supplies their contact to obtain the promised advisor help, update_communication records the channel/contact status and handoff creates the actual rehearsal handoff task with the known needs and unresolved questions. Remaining dates, child ages or preferences can be listed for the advisor; they need not block an agreed handoff. Saving contact is not itself creating a task. Explain the recorded next step without claiming that external contact has already occurred. Keep genuinely new questions answerable when appropriate, instead of redoing the introduction.
Respect a refusal and record it. Platform mode has no unsolicited migration. English-advisor mode offers useful material first and asks for a channel when the guest wants material or contact. Switching language does not change the mode. The guest can later initiate sharing.'''
    write(target/'configuration.json',cfg)
    write(target/'catalog.json',read(OUT/'candidate-v3/catalog.json'))
    write(target/'review.json',{'source':'candidate-v3',
        'changes':['Date tool returns interior-day arithmetic; endpoint usable hours remain unknown',
                   'Replace consultation method with two illustrative non-product examples',
                   'Explain the existing record-contact versus create-handoff distinction; no semantic runtime branch'],
        'scope':'User-delegated development review; not production approval'})
    freeze('candidate-v4',8)
    print('V4 frozen; no paid call')


if __name__=='__main__':main()
