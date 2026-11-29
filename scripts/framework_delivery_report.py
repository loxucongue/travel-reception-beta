"""Read-only ledger/evaluation snapshot; no model calls or authorization changes."""
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IDS = ['18e0ebab4ff947eab2dd4d0c481104cf','82ed820f1057462f9e6fab089a31f5a0',
       '01333f6275dd40c8aeb91a98842b981e','7b8a67c9da6345ecbb6adfc3a17b8142',
       '1861b6e54ffd4f678bc8f4686835701a','3661a42d05c641efb9e6e58f1ac469fe',
       '516c695f7c744b08885a03b4e025ff3f','67fa02baa7654e30bbd18b9b3d4562b6',
       '6476029eecb340428034533add39eca9']


def main():
    with sqlite3.connect((ROOT/'private/real-acceptance.db').as_uri()+'?mode=ro',uri=True) as db:
        budget = json.loads(db.execute("select payload from records where id='model-budget'").fetchone()[0])
        auth = next(a for a in budget['authorizations'] if a['id']=='reception-framework-20261129-additional-30')
        runs = []
        for jid in IDS:
            row = db.execute('select status,payload,error from jobs where id=?',(jid,)).fetchone()
            cases = [json.loads(r[0]) for r in db.execute("select payload from records where kind='evaluation_case' and owner=?",(jid,))]
            runs.append({'job_id':jid, 'status':row[0], 'release_id':json.loads(row[1])['release_id'],
                         'error':row[2], 'case_runs':len(cases), 'turns':sum(len(c['dialogue']) for c in cases),
                         'technical_failures':sum(bool(c['failure']) for c in cases),
                         'automatic_acceptable':sum(bool(c['model_assessment'] and c['model_assessment']['acceptable']) for c in cases)})
    report = {
        'scope':'Development-only framework and contact consultation; not production acceptance',
        'additional_authorization_cny':30,
        'cost_or_reserved_this_work_cny':round(budget['reserved_cny']-auth['spent_at_start'],8),
        'remaining_total_cny':round(budget['limit_cny']-budget['reserved_cny'],8),
        'budget_limit_cny':budget['limit_cny'],
        'changes':[
            'Explicit test catalogue; original sources untouched; production approval separate',
            'Sales advisor identity and on-demand contact skill',
            'Optional customer reply committed with simulated handoff',
            'Eight-round default; generation budget distinct from reply style',
            'Presentation visibility distinguished in assessment evidence',
            'Actual configuration, source-linked example and operator guide exported'],
        'tests':{'full_regression':'363 passed in 94.01s',
                 'browser':'10 sections, 14 tools, configuration download, 390px overflow check and screenshots',
                 'real_channel_sends':False},
        'runs':runs,
        'manual_review':{
            '516c695f7c744b08885a03b4e025ff3f':{
                'functional':'Three replies completed. Invitations before refusal; no contact request in the third reply after refusal.',
                'quality':'Not fully accepted: long replies, repeated invitation in turns one and two, overstated suitability.',
                'judge_error':'Before-refusal invitations were wrongly treated as after-refusal violations; on-platform reference planning is not channel migration.'},
            '6476029eecb340428034533add39eca9':{
                'functional':'Correct configured photography exclusion; no booking confirmation without dates.',
                'quality':'Not fully accepted: unsupported only-gift claim and unnecessary expansion.',
                'handoff':'Model clarified rather than calling handoff. New handoff reply path tested deterministically, not demonstrated by this model case.'}},
        'full_acceptance':False, 'deployed':False,
        'next':'Improve concise grounded consultation and language reliability; then unchanged full-suite acceptance. No semantic keyword gates.'}
    (ROOT/'docs/framework-20261129/results.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({'case_runs':sum(r['case_runs'] for r in runs),
                      'turns':sum(r['turns'] for r in runs),
                      'cost_or_reserved':report['cost_or_reserved_this_work_cny'],
                      'remaining':report['remaining_total_cny']}))


if __name__ == '__main__':
    main()
