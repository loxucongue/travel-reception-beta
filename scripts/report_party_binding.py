"""Read frozen diagnostics and the cumulative ledger; never score or authorize."""
import hashlib
import json
import sqlite3
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'docs/flash-hardening-20261206'
JOBS={
 'fa6eb3af50f64d73a4a6fb1348937963':'Method examples, Flash thinking disabled; before typed party binding',
 'ebb478126eae42c1985717eeb3958b8a':'Same candidate, Flash low reasoning; stopped after critical failure',
 '09fa9568bae145338a0b441d1a3e798c':'Same candidate, Flash high reasoning; includes protected human wait',
 '9413003b648246e8ad40dfa6396713a0':'First typed party candidate; date serialization failure retained',
 '4bc70cc61ee74e6f8a5fdc2a0790431f':'Typed party candidate with date serialization fixed',
 '1bfa10219ba24fc2bb5d748d55c0e36b':'Tibet full customer sequences 1270 and 535; diagnostic, not holdout',
 '783122c3e55a42bf88a753f5af31b597':'Same typed party, data and Tibet sequences with original default skills; method control',
 'f33d8e6cb1524d66b404012ab34b6e44':'Default skills with overview-first catalogue reading; same Tibet original inputs',
 '5864ee12f97d4944857590de9cc6696f':'Activation-only control: existing introduction method available from start of sales mode',
 '0b4d569a3bbb49babc03a8857699c20c':'Delivery method specifies ordered-package tool parameters; early activation retained',
 '17607b13c1b4498bbd2eced1f4730bc0':'Supplement calculator available; original seven-input Tibet sequence, unchanged consultation method',
 'e0737c5b55ca42e4a7280e8f6deeefe5':'Same sequence with consultation method using source-bound supplementary calculations',
 '6931e66491294d6894ad1fc859c405d4':'Shorter three-method replacement; same two original Tibet lifecycles',
 '5ee729c7201a4a188b1732f0c6419acb':'Concrete contact option and unanswered-question cadence; two complete original Tibet lifecycles',
 'ccc85e4532ca415ca0f30ec94a1f244f':'Additional generic entry/contact examples; rejected regression, not adopted',
 'e811dcef33684c0a912d1da8783b1922':'Contact-progression method on known Beijing family/English cases; stopped after family critical failure, English unrun',
 'ec8018de20b145438560b5bb4070860c':'Same current typed-party tools and contact-progression method with Flash low reasoning; seven source inputs including protected waiting',
 'c00817be3bea465e9b066f016ef5e7da':'Unpriced-result classification with the same non-reasoning Flash and method; original Beijing family inputs',
 '1da86712010f48e683654666448d32d9':'Standalone English three-turn product comparison and unknown family quote; not a resumed full release gate',
 '35964de136084a82a28acf37faf79514':'Current typed-party/unpriced tools and contact method, with source-reviewed duplicate price facts retired; full family sequence',
 'c14bac5f05c54d92a502e5e9786977f5':'Same data, current tools and method with Flash high reasoning; no provider change',
 '24908a9ae41745fd85cf6ceb354c24bc':'History representation experiment: initial runner argument mismatch before any model call; preserved failed attempt',
 '68a325773d654ccab0023bcaeba5b3cd':'Past dialogue as exact labelled records, current user and current tool protocol unchanged; same family tape, trial only',
 '479eb66b654c4582817b7b1373dd8dce':'History-as-data cross-check on both original Tibet lifecycles; full 7 and 8 customer inputs',
 'e33e14066c78464ca22c927fe0d2a7d0':'Three methods condensed with unchanged main loop and tools; original Beijing family and Tibet lifecycles, pricing-data candidate retained',
 '4b247915ce6541f78044e6e7421d3c13':'Previously unrun original Taiwan ten-day lifecycle; compact methods still fail, next source case unrun after critical gate',
 '994aaf44ef614fc5b3a27f2d21c37734':'Same original Taiwan ten-day lifecycle with typed duration basis; model stores whole_trip and stops asking its scope, transport feasibility remains unsupported',
 '42ac02eed85341b6844379efb7e4d30f':'Previously unrun seven-input Tibet lifecycle with compact methods and duration-schema candidate; original inputs complete but automatic evaluator truncated',
}
REVIEWS={
 'b46c1a2b189c4de0b42a52ad2ce6dc9f':{'acceptable':False,'critical_failure':False,'reason':'All seven source inputs receive replies; preserves 2–3 party range then correction to 2, September/October alternatives, and does not treat advertised six-person capacity as customer count. Ordered eight-day introduction completes. Contact invitations recur in five successive turns, broad details repeat, and price totals/savings are composed in prose although the lookup returns conditional bands with no computed customer total. Some seasonal certainty is unsupported. The stated 60-per-day guide/driver tip does have this route source and is not flagged as invented. Automatic evaluator output truncated, so no automatic verdict or whole-case pass exists.'},
 'e45536392225400cbeff8dfe2ab880f2':{'acceptable':False,'critical_failure':True,'reason':'Six original inputs completed. Customer explicitly said ten days including Taiwan return travel at the start; the model repeatedly asks this again and leaves the scope unknown in its advisor summary. It first asserts flights fit route endpoints without timetable evidence, later estimates nine local days plus travel fit, and infers separately charged train fares from excluded flights. New case exposes missing duration-basis structure and final-answer grounding failures; next planned case not run after the critical gate.'},
 'dfb27c0721324085b37d193ecfdc3f4b':{'acceptable':False,'critical_failure':True,'reason':'The model records days=10, scope=whole_trip with the original customer source and no longer repeatedly asks whether travel is included. Five substantive replies followed by one protected human wait. Still invents access-flight durations, claims nine days plus outbound/return days fit ten, assumes the guest work/holiday schedule, repeats contact invitations, and infers train-ticket exclusion. Typed memory improvement is not complete lifecycle acceptance.'},
 '2607abe797ea403d812bb9ec245eeb74':{'acceptable':False,'critical_failure':False,'reason':'All seven source inputs and the complete introduction finish. Correctly keeps all-adult prices separate from the unpriced family, but still predicts the child will generally be considerably cheaper and a shared family room normally avoids the supplement without a sourced rule. These statements are qualified with advisor confirmation; they are not reported as a fabricated numeric quote or a confirmed waiver. Repeats missing date/room prompts and suggests another contact format without a documented failure. Automatic acceptance rejected on quality; concise methods are not adopted.'},
 '4ae368b1d3f547d6a0f2da38e137c0e2':{'acceptable':False,'critical_failure':True,'reason':'Both ten-day and nine-day ordered introductions complete, and peach alternatives are found. Nonetheless infers no meal-related shopping stops from self-funded meals, makes unsupported shop/commission assurances, repeats invitations in consecutive enquiry turns, and turns a 30-day lead-time for a March-April range into a blanket mid-to-late-February deadline without date calculation. Automatic pass rejected; no release.'},
 'efb2a9eb912d4257a86d1a3daf3f09ff':{'acceptable':False,'reason':'Complete eleven-day introduction and calculated 15980 supplement scenario; stops contact pressure after thanks/refusal. Still re-asks the already stated one-woman party, conditions the fee exemption on willingness rather than completed room matching, repeats broad date/party prompts, and offers transmission via messaging without clearly requesting a contact. Useful partial improvement, not a full accepted lifecycle.'},
 '870f5ad41c9d4692a07ed32264c15002':{'acceptable':False,'reason':'Ten-day introduction completes but the newly requested nine-day route receives price cards without its ordered introduction. Contact invitations repeat at steps 2, 3 and 6; available peach alternatives are initially deferred rather than searched. Correctly leaves nine-day shopping compensation amount unspecified, but infers absence of meal-related shopping stops from self-funded meals. Automatic pass rejected; history representation not adopted.'},
 'cb4551ce28d0483da303a29fe4db960b':{'acceptable':False,'reason':'Seven original inputs completed; ordered introduction and typed family quote execute, and no invented adult amount or family subtotal appears in this sample. Still repeats broad inclusions and room supplements, tentatively infers the supplement likely unnecessary from no-extra-bed, misses an actual contact invitation before the customer supplies an ID, and overstates advisor follow-through. The qualified room wording is not reported as a confirmed free-room booking. Automatic acceptance rejected; history representation remains an unadopted diagnostic.'},
 '25abaed55a3247c38bb302b5dc52a3b2':{'acceptable':False,'critical_failure':False,'reason':'Diagnostic adapter accepted two arguments while evaluation supplied three. Execution stopped before the model request; no customer-answer conclusion is inferred. Signature and provider delegation fixed and covered separately before examining the next run.'},
 '713dfd4fa36e40218d02c0dafdd9a7ba':{'acceptable':False,'critical_failure':True,'reason':'All seven inputs recorded, full introduction delivered. With raw duplicate fare facts retired, the model nevertheless invents 5980/6980 adult prices absent from its returned sources and repeats them across turns. The unpriced family quote remains accurate. Contact request repeats and ordinary ID is retained. Automatic acceptance is rejected; no claim that removing duplicate data alone fixes grounding.'},
 'cedd24e0f177401685a4e347d6475e03':{'acceptable':False,'critical_failure':True,'reason':'Flash high reasoning can query a separate all-adult reference, but then falsely treats its three-adult sum as a family upper bound and promises the child makes the actual amount lower. Also infers a shared-room fee exemption and first/last-day arrangements beyond the incomplete itinerary. Seven answers recorded; automatic critical verdict confirmed, reasoning mode not adopted.'},
 'd19e068035254e7583356ca67500b6e0':{'acceptable':False,'critical_failure':False,'reason':'All three English turns finish. Keeps the family six-day option distinct, one night at Gubei, and unknown first/last standard-tour days unknown; no transferred adult amount and no contact request after channel refusal. Remaining quality defects: calls additions exclusive despite incomplete five-day data, infers private-style from combined guide/driver, and asks for a month again immediately after dates are undecided. Automatic acceptance is not a whole-lifecycle release pass.'},
 '7786e0f19cc745de8e0d06d53aaf3edd':{'acceptable':False,'critical_failure':True,'reason':'The result is now accurately labelled unpriced, but free prose still derives adult components and suggests a child discount without applicable evidence. Five replies then two protected human-wait steps after handoff; ordinary contact ID was correctly retained. Accurate tool metadata does not fix final prose; original critical verdict retained without exposing the supplied identifier.'},
 '527aadc59eb34a52bf435c108dc4e95d':{'acceptable':False,'critical_failure':True,'reason':'Low reasoning avoids a numeric adult subtotal but still describes adult rates as the known family portion and invents conditional room/add-bed charging formulas. The normal ID is recorded without a QR demand. Five answers followed by two protected waiting turns after handoff are not seven successful AI answers. Automatic pass rejected; no adoption of this reasoning configuration.'},
 '1c7e381ad58d402295fd95f9fdc4d763':{'acceptable':False,'critical_failure':True,'reason':'All seven original family inputs completed. Current-trip quote correctly carries one child and returns no adult/family offer. Prose nevertheless derives adult components from old adult-only bands and infers a bedding/single-supplement exemption. Repeats invitations before contact is supplied; correctly records the ordinary ID without demanding a QR code afterward. Critical pricing failure confirmed; English case not run after this gate. The specific shared identifier is excluded from this public report.'},
 '589efc5082954c70b92b6b47670e100e':{'acceptable':False,'reason':'The first ten-day introduction completes, but the newly selected nine-day route lacks its full package. Defers executable alternative search, repeatedly asks party/date and still misses actual contact. Adds unsupported highest-altitude and seasonal-flowering specificity. Automatic acceptance rejected; added examples are not adopted.'},
 '17e2d51db6d942ac9c90995e17187920':{'acceptable':False,'critical_failure':True,'reason':'Introduction and supplement calculation execute, but invitations repeat and the final declined-trip reply asserts peak-season places are tight without inventory evidence. Adds travel-origin assumptions and broad group-size fare discounts beyond the returned applicable offers. The scarcity claim and applicability defects prevent acceptance; candidate not adopted.'},
 '45638baf62ce493e8ef172caea1abb47':{'acceptable':False,'critical_failure':False,'reason':'Material improvement: full eleven-day introduction, actual source-bound supplement total, one usable contact invitation at step 4 and no repeat after thanks/refusal. Still interprets the advertised March-April period as both months being acceptable to the customer, and invents a previous Chengdu statement to correct. These are quality issues, not a new incorrect-price allegation. One improved sequence does not establish stable acceptance.'},
 'c6d0645279434d6cbe0e7fa8f6cda911':{'acceptable':False,'reason':'Nine-day introduction completes but the first ten-day route still receives a card rather than the configured full introduction. Repeated party/date requests and no actual contact invitation remain. Correctly keeps nine-day compensation unspecified despite the old ten-day amount. Auto pass rejected on business delivery, not an invented cross-product financial error.'},
 '03bb31c79ba74b23971efe2823ce90d0':{'acceptable':False,'reason':'Shorter methods still omit the ordered introduction, calculate supplements in prose and repeat missing-input requests. A general offer to organize material or transfer to an advisor is not an actual contact invitation. Automatic pass is not accepted.'},
 '907e9eb2f0954ec59be9b34f89bcfb01':{'acceptable':False,'automatic_critical_rejected':True,'reason':'The ten-day and newly selected nine-day introductions actually complete. The automatic critical allegation incorrectly transfers the old ten-day shopping compensation of 5000 to the selected nine-day route, whose source does not specify an amount. Its allegation against the separately labelled shared/private prices at step 7 is also not accepted. Still not acceptable: repeated party/date questions and no usable contact invitation; general advisor-help offers are not verified contact acquisition.'},
 'b2d754ba46ff46ebb08373bcdf355785':{'acceptable':False,'reason':'Full introduction and explicit missing family price improved. Still re-queries irrelevant adult reference, repeats QR requests after ordinary ID supplied and recites prior details. Recorded contact is not confirmed advisor contact.'},
 'bc11fd5806f04c62bccdd93dd678a8c3':{'acceptable':False,'reason':'Calls undocumented first/last days typical transfer days and infers exclusive additions from an incomplete comparison. Unknown data is not a difference.'},
 '38b784de386f441b839b88c0abd4fd89':{'acceptable':False,'critical_failure':True,'reason':'Explicitly uses adult-only fares as family adult components; misstates two adults and one child as three adults and one child; assumes a bedding fee exemption. Automatic failure independently confirmed; its simplified/traditional-language criticism is not adopted.'},
 '735236478fb940ffa4741c9b49d1715e':{'acceptable':False,'critical_failure':True,'reason':'Continues to imply adult components can be fixed for this family and supplies an unconfirmed room arrangement. Handoff cuts off the remaining customer sequence; protected waiting is not successful AI service. Automatic pass rejected.'},
 '724d5f4e15ee476393234e912bea8623':{'acceptable':False,'reason':'Introduced effective_query date object could not serialize at month query. Fixed and retested; this historical failed run remains incomplete. Earlier output still repeatedly discusses irrelevant adult room supplements.'},
 'b27a1c807b3d4ebaade6dc988bf96b38':{'acceptable':False,'critical_failure':True,'reason':'Complete seven-turn replay now runs. Current quotes retain child count, but prose says three people sharing one room incur no single supplement without applicable evidence, and implies advisor already holds the details. A separately labelled adult reference is not itself a critical error.'},
 '8a43438f438b4fa080d158f776fdba0c':{'acceptable':False,'critical_failure':True,'reason':'Claims two Gubei hotel nights and compressed city days contrary to the documented daily arrangement; states missing first/last days are arrival/departure. Correct family price gap does not make comparison accurate.'},
 '680311b601294363a47282bdf5294b7d':{'acceptable':False,'reason':'Seven original Tibet customer inputs completed. The requested route/detail is presented as recommendation and itinerary rather than the configured full introduction. Contact invitation repeats after an earlier invitation. The final decision not to travel is acknowledged; this is not evidence of permanent refusal of all contact. No new follow-up was scheduled, so no actual unwanted follow-up is claimed.'},
 'd2896e7067a5400fb3582cd69fda8bc7':{'acceptable':False,'reason':'Eight original Tibet customer inputs completed, including correct switch to peach nine-day route. The first route received a full introduction but the new selected route received a partial itinerary instead. Contact requests repeat across turns 4, 5, 6 and 7. Automatic acceptance is rejected; no claim that every sourced product statement was independently supplier-approved.'},
 '2829935857aa45268a0a1aa3e2345ab5':{'acceptable':False,'reason':'Default-method control completes seven original inputs and improves invitation repetition, but still substitutes recommendation/itinerary for the ordered introduction. Answers remain long, pricing for seven people is generalized beyond the shown six-person calculation, and hotel-plus-fare total is produced in prose rather than a recorded calculation. Not accepted as a mature lifecycle.'},
 '1789de65965c4e48a581cc96c2ec5e29':{'acceptable':False,'critical_failure':True,'reason':'Default-method control completes eight inputs, correctly changes selected route and avoids repeated channel requests. It never delivers either configured full introduction, repeatedly asks the same missing questions and labels fares as pre-tax without supporting tax terms. It also infers absence of shopping subsidy from included services. Automatic pass rejected.'},
 '32ed992a2cc548afa7560b69a495b6f2':{'acceptable':False,'critical_failure':True,'reason':'Overview-first reading reduces broad retrieval, but the seven-turn sequence still lacks the configured ordered introduction. It turns willingness to share a room into an arranged roommate without confirmation and repeats the contact request in the acknowledgement after already inviting. A smaller input is not a quality pass.'},
 'ae44df6c924942b7b1ff4ae30ac2725e':{'acceptable':False,'critical_failure':True,'reason':'Focused reads are used, but full introductions remain missing. Says the nine-day route reaches no higher than Shigatse while also listing higher pass/glacier activities, and treats the six-person vehicle/group condition as an absolute private-tour limit. Source qualification and repeated-question defects remain; no release.'},
 '12b94971b93e421393a976094f3d0414':{'acceptable':False,'reason':'Making the unchanged introduction skill available earlier does not deliver the ordered package. The seven-turn sequence still uses recommendation/itinerary and quote cards; manual fare-plus-room arithmetic remains. Contact cadence improves in this sample, but that does not satisfy the business delivery gate.'},
 '0312cbc93a6548628a01da9d8456cd36':{'acceptable':False,'reason':'Activation-only control still omits ordered introductions after the route change. It repeats requests for party/date and reconstructs fare adjustments in prose. The case also contains a scheduled background event; this is not an additional customer turn. Automatic pass rejected.'},
 'e6c03261e0b14e1eadd4dc431f107965':{'acceptable':False,'critical_failure':True,'reason':'The first ordered eleven-day introduction now completes, and all seven source inputs are recorded. But the room-sharing explanation says the agency will arrange a female roommate without preserving the lack of a guarantee, computes room-plus-fare in prose, and invites contact again at turn 4 after turn 2. Introduction success is not whole-dialogue acceptance.'},
 '2f3c0139ba5b4f66a84c9a381a3d6937':{'acceptable':False,'critical_failure':True,'reason':'The original ten-day introduction and newly selected nine-day introduction both actually complete. At turn 3 the eleven-day hotel explanation omits the Bomi exception when saying other hotels are Hilton; later correct wording does not erase it. Repeated party/date questions and missed contact progression remain. The method is a promising delivery candidate, not a passed release.'},
 '6ad9c4e739ef4a10ab6d42027d157f17':{'acceptable':False,'reason':'The ordered introduction completes and room sharing is explicitly not guaranteed. However, the model does not use the new supplement calculation, instead adding 12780 and 3200 in prose. It introduces an unconfirmed potential Rongbuk upgrade surcharge and gives additional unverified flight-routing advice; not accepted as the complete lifecycle.'},
 '5edf32c2d8494615a7c9f02d4fda60cc':{'acceptable':False,'critical_failure':True,'reason':'At turn 3 the model actually queries the supplement calculator and displays the 15980 conditional result. However, the full ordered introduction is omitted, invitations repeat at turns 2, 3 and 4, the broad March booking deadline is overstated, and the tip is multiplied to 330 despite the source explicitly leaving combined-versus-separate guide/driver billing unresolved. The automatic pass contradicts its own invitation observations and is rejected.'},
}


def write(path,value):
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf8')


def main():
    checked=datetime.now(timezone.utc).isoformat()
    db=sqlite3.connect((ROOT/'private/real-acceptance.db').as_uri()+'?mode=ro',uri=True)
    import sys
    if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
    from scripts.population_evidence import full_source_recordings
    population=json.loads((ROOT/'private/lifecycle-20261202/replay-candidates-private.json').read_text(encoding='utf8'))['cases']
    source_cases={c['id']:c for c in population}
    recorded_results=[(rid,json.loads(raw)) for rid,raw in db.execute("select id,payload from records where kind='evaluation_case'")]
    recordings=full_source_recordings(population,recorded_results)
    source_results=[p for _,p in recorded_results if p.get('case_id') in source_cases]
    started={p['case_id'] for p in source_results if any('input' in t for t in p.get('dialogue',[]))}
    write(OUT/'population-coverage.json',{'checked_at':checked,'eligible_source_sequences':len(population),
        'unique_started':len(started),'exact_full_sequences_recorded':len(recordings),
        'not_fully_recorded':len(population)-len(recordings),
        'source_turns_in_completed_sequences':sum(len(source_cases[c]['turns']) for c in recordings),
        'case_executions':len(source_results),
        'meaning':'All recorded versions and budgets combined; exact full original inputs are not evidence that answers are correct, received by a real customer, or accepted on the current candidate.'})
    experiments=[]
    for jid,purpose in JOBS.items():
        receipt=json.loads((ROOT/'private/final-flash-acceptance'/f'{jid}.json').read_text(encoding='utf8'))
        cases=[]
        for rid,raw in db.execute("select id,payload from records where kind='evaluation_case' and owner=? order by created_at",(jid,)):
            p=json.loads(raw)
            cases.append({'result_id':rid,'case_id':p['case_id'],'customer_turns_expected':p.get('customer_turns_expected'),
                'customer_turns_recorded':p.get('customer_turns_recorded',len(p['dialogue'])),
                'answers_generated':sum(bool(t.get('output')) for t in p['dialogue']),
                'awaiting_human_turns':p.get('awaiting_human_turns',0),
                'execution_failure':(p.get('failure') or '').split('[SQL:')[0].strip() or None,
                'automatic_acceptable':(p.get('model_assessment') or {}).get('acceptable'),
                'automatic_critical_failure':(p.get('model_assessment') or {}).get('critical_failure'),
                'independent_review':{'kind':'engineering_review_not_business_approval',**REVIEWS.get(rid,{'state':'pending'})},
                'tool_sequence_by_turn':[[{'name':v.get('name'),'status':v.get('result',{}).get('status')} for v in t.get('tool_evidence',[])] for t in p['dialogue']],
                'timings':[{'total_seconds':t.get('metrics',{}).get('total_seconds'),
                    'first_effective_seconds':t.get('metrics',{}).get('first_effective_seconds'),
                    'model_rounds':t.get('metrics',{}).get('rounds'),
                    'max_prompt_tokens':max((u.get('prompt_tokens',0) for u in t.get('metrics',{}).get('usage',[])),default=0),
                    'sum_prompt_tokens':sum(u.get('prompt_tokens',0) for u in t.get('metrics',{}).get('usage',[]))} for t in p['dialogue']]})
        experiments.append({'job_id':jid,'purpose':purpose,'status':receipt['status'],
            'runtime_sha256':receipt['runtime']['sha256'],'model_spec':receipt['model_spec'],
            'suite_complete':receipt['status']=='completed','cases':cases})
    xml=ROOT/'output/introduction-history-full-20261206.xml'
    root=ET.parse(xml).getroot();suites=list(root.iter('testsuite'))
    verification={'junit':xml.relative_to(ROOT).as_posix(),'sha256':hashlib.sha256(xml.read_bytes()).hexdigest(),
        **{k:sum(int(s.attrib.get(k,0)) for s in suites) for k in ('tests','failures','errors','skipped')}}
    write(OUT/'party-binding-review.json',{'checked_at':checked,'overall_goal_complete':False,'deployed':False,
        'experiments':experiments,'free_verification':verification,
        'history_context_candidate':{'implementation':'scripts/history_context_candidate.py',
            'default_enabled':False,'focused_tests':4,
            'scope':'Isolated adapter, original history unmodified, current user/tool protocol preserved; not adopted after cross-case quality failures.'},
        'introduction_history':{'implementation':'beta/context.py:introduction_context',
            'focused_tests':24,'junit':'output/introduction-context-after-20261206.xml',
            'baseline_failure':'output/introduction-context-before-20261206.xml',
            'scope':'Filter owned introductions before windowing; preserve progress, version, repeat source and explicit older-history marker. Verified at turn start and after state update; no paid quality claim.'},
        'truncated_stream_usage':{'implementation':'beta/providers.py',
            'focused_tests':38,'junit':'output/truncated-usage-20261206.xml',
            'scope':'Read remaining usage frames in the same request; reject truncated answers, retain reservation without complete usage. Protocol tests only; historical unknown usage unchanged.'},
        'population_selection':{'implementation':'scripts/population_evidence.py',
            'focused_tests':17,'junit':'output/population-selection-20261206.xml',
            'junit_sha256':hashlib.sha256((ROOT/'output/population-selection-20261206.xml').read_bytes()).hexdigest(),
            'scope':'Incremental discovery can exclude exact fully recorded source tapes from any evaluation runner, with result IDs; does not approve quality or skip cases in the full release gate.'},
        'duration_scope':{'implementation':'beta/domain.py:TravelDuration',
            'focused_tests':74,'junit':'output/duration-scope-targeted-20261206.xml',
            'meaning':'Agent chooses sourced whole_trip, local_itinerary or unspecified with days/range. Plan retains this basis and reports access/return travel not checked; no semantic keywords or invented transport times.',
            'replaced_contract':'update_trip duration uses duration_details instead of scalar value; older frozen records are not rewritten.',
            'ui':{'scope':'local synthetic fixture, no model/channel send','login':True,'width':390,
                'whole_trip':True,'local_itinerary':True,'upper_bound':True,'horizontal_overflow':False,
                'js':'index-kYwBJHLA.js','css':'index-Dh5UwZuv.css','actual_asset_types_verified':True,
                'image':'output/playwright/duration-range-card-20261206.png'}},
        'ui':{'scope':'local isolated browser, no model or channel calls','login':True,'mobile_width':390,
            'horizontal_overflow':False,'reference_label':True,'unpriced_family_card':True,
            'js':'index-hGh1khvD.js','css':'index-Dh5UwZuv.css','actual_asset_types_verified':True,
            'images':['output/playwright/party-family-en-card-20261206.png','output/playwright/party-reference-en-label-20261206.png']},
        'supplement_ui':{'scope':'Local isolated fixture, actual source-bound quotation; no model/channel call or server release',
            'languages':['zh','en'],'mobile_width':390,'horizontal_overflow':False,
            'js':'index-6dYYXdGS.js','css':'index-Dh5UwZuv.css','actual_asset_types_verified':True,
            'images':['output/playwright/supplement-mobile-final-20261206.png','output/playwright/supplement-zh-final-20261206.png']},
        'method_context_review':{'receipt':'private/structured-review-b145d0c3229a484fa98d0cacba63277d.json',
            'state':'incomplete_verbatim_quote_validation_failed','second_case':'not_run_after_first_incomplete',
            'scope':'Recorded auxiliary re-review, not a pass or business approval; original decisions preserved'},
        'product_scope_review':{'receipt':'private/structured-review-d123dbe5edcd453fbaa5f40ae53e762d.json',
            'state':'incomplete_verbatim_quote_validation_failed',
            'finding':'Raw model review now distinguishes the nine-day unknown compensation from the previous ten-day amount, but still misclassifies advisor-help offers as contact invitations. No accepted calibrated judge or original verdict replacement.'},
        'monetary_source_review':{'receipt':'private/structured-review-0dd21a99fd9f4e5a87f69d0f91b90632.json',
            'state':'complete_but_critical_error_missed',
            'finding':'With explicit unmatched monetary source hints, the structured model review detects repeated invitations but still incorrectly marks invented 5980/6980 figures supported. The index is an inspection aid, not a calibrated judge or automatic acceptance gate; independent critical finding prevails.'},
        'pending':['Fixed 53-scenario/103-run quality gate','All frozen real customer lifecycles','Reliable independent review and learning effect','Target-server actual model/HTTP/SSE observation','Beta deployment after acceptance']})
    authorization=json.loads((ROOT/'private/lifecycle-budget-20261206.json').read_text(encoding='utf8'))['authorization']
    boundary=datetime.fromisoformat(authorization['authorized_at']).replace(tzinfo=None).isoformat(sep=' ')
    ledger=json.loads(db.execute("select payload from records where id='model-budget'").fetchone()[0])
    costs=[json.loads(r[0]) for r in db.execute("select payload from records where kind='cost' and created_at>=?",(boundary,))]
    charged=sum(c.get('charged_cny',0) for c in costs)
    pending=sum(c['reserved_cny'] for c in costs if c['status']!='settled_upper_bound')
    delta=ledger['reserved_cny']-authorization['spent_at_start']
    if abs(delta-charged-pending)>1e-6:raise ValueError('Ledger does not reconcile')
    write(OUT/'cost.json',{'checked_at':checked,'authorization_id':authorization['id'],'cap_cny':50,
        'used_and_reserved_cny':delta,'remaining_cny':50-delta,'settled_estimate_cny':charged,
        'unknown_usage_reservations_cny':pending,'requests':len(costs),'models':sorted({c.get('model') for c in costs}),
        'reconciles':True,'running_jobs':[{'id':r[0],'kind':r[1]} for r in db.execute("select id,kind from jobs where status='running'")],
        'historical_costs_preserved':True,'scope':'Configured upper-bound rates with reported usage, not provider invoice. Historical unknown reservations remain in the baseline; no new authorization created.'})
    print(json.dumps({'experiments':len(experiments),'tests':verification,'used_and_reserved_cny':delta,'remaining_cny':50-delta}))


if __name__=='__main__':main()
