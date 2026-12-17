import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {test} from 'node:test';
import {buildSync} from 'esbuild';
import {fileURLToPath} from 'node:url';

const source=buildSync({
  entryPoints:[fileURLToPath(new URL('./src/AdvisorDesk.tsx',import.meta.url))],
  bundle:true,platform:'node',format:'cjs',loader:{'.css':'empty'},external:['react'],write:false,
}).outputFiles[0].text;
const compiled={exports:{}};
new Function('require','module','exports',source)(createRequire(import.meta.url),compiled,compiled.exports);
const run=(d,events,role='reviewer')=>compiled.exports.invitationReview(d,events,'current',role,2);
const fixture=()=>{
 const release_id='trial',kind='contact_invitation';
 const d={rehearsal_only:true,release_id,revision:2,
  communication:{contact_status:{value:'provided',source_ids:['guest']}},
  activity:[{id:'rcpt2',kind,message_id:'later',release_id},{id:'rcpt1',kind,message_id:'before',release_id}],
  tasks:[{id:'review',purpose:'review_contact',status:'pending',source_id:'guest',release_id,rehearsal_only:true}]};
 const event={owner:'current',kind:'message'};
 const events=[
  {...event,id:'before',created_at:'2026-12-17T07:00:00Z',data:{role:'assistant',release_id,action:kind,content:'我可以整理行程，方便加您吗？',source_receipt:{internal:'hidden'}}},
  {...event,id:'tool',kind:'tool',data:{content:'hidden'}},
  {...event,id:'guest',created_at:'2026-12-17T07:01:00Z',data:{role:'user',content:'hidden'}},
  {...event,id:'later',created_at:'2026-12-17T07:02:00Z',data:{role:'assistant',release_id,action:kind,content:'hidden'}}
 ];
 return {d,events};
};

test('The adjacent earlier visible invitation is review evidence only, with no guest text or tool data',()=>{
 const {d,events}=fixture();
 for(const role of ['admin','reviewer']){
  assert.deepEqual(run(d,events,role),{taskId:'review',messageId:'before',content:events[0].data.content,recorded:[]});
 }
 assert.equal(run(d,events,'annotator'),undefined);
});

test('Show only same-source delivery clauses, keeping closed status',()=>{
 const {d,events}=fixture();
 const record={source_id:'before',release_id:'trial',rehearsal_only:true,status:'done',excerpt:'我可以整理行程'};
 d.tasks.push(record,{...record,source_id:'later'},{...record,release_id:'other'},{...record,excerpt:'hidden'});
 assert.deepEqual(run(d,events).recorded,[{status:'done',excerpt:record.excerpt}]);
});

test('Skip stale or ambiguous review, unapproved source, foreign session or mismatched invitation receipt',()=>{
 for(const edit of [
  ({d})=>d.revision++, ({d})=>d.rehearsal_only=false,
  ({d})=>d.communication.contact_status.value='not_provided',({d})=>d.communication.contact_status.source_ids.push('x'),
  ({d})=>d.tasks[0].purpose='verify_request',({d})=>d.tasks[0].release_id='other',
  ({d})=>d.tasks[0].review_source='replaced',({d})=>d.tasks[0].source_id='other',
  ...['done','cancelled','needs_review'].map(status=>({d})=>d.tasks[0].status=status),
  ({d})=>d.activity.pop(),({d})=>d.activity.push(d.activity[1]),({d})=>d.activity[1].release_id='other',
  ({events})=>events[0].owner='other', ({events})=>events[2].owner='other',
  ({events})=>events[0].data.release_id='other',({events})=>events[0].data.action='reply',
  ({events})=>events[0].data.role='user',({events})=>events[2].data.role='assistant',
  ({events})=>events[0].created_at=events[2].created_at,
  ({events})=>events.shift(),({events})=>events.splice(2,0,{...events[2],id:'interrupted'}),
  ({events})=>events.reverse(),
 ]){
  const f=fixture();edit(f);
  assert.equal(run(f.d,f.events),undefined,String(edit));
 }
});

test('Guest chooses a channel before contact. Review an adjacent offer without inventing an invitation',()=>{
 const {d,events}=fixture();
 const reply=events[0].data;
 Object.assign(reply,{action:'consultation',completion_scope:'ordinary',content:'我收到就加您，把五天的行程資料傳過去。'});
 d.activity=[{kind:'consultation',id:'before',release_id:d.release_id}];
 assert.deepEqual(run(d,events),{taskId:'review',messageId:'before',content:reply.content,recorded:[]});
 assert.equal(run(d,events,'annotator'),undefined);
 assert.equal(d.tasks.length,1);
 for (const change of [
  (d,e)=>e[0].data.completion_scope='budget_limited',
  (d,e)=>e[0].data.release_id='elsewhere',
  (d,e)=>e.splice(2,0,{...e[2],id:'intervening'}),
  d=>d.activity[0].release_id='elsewhere',
  d=>d.activity[0].id='elsewhere',
  d=>d.activity.push({...d.activity[0]}),
  d=>d.activity.push({kind:'contact_invitation',message_id:'before',release_id:d.release_id}),
 ]){
  const [copy,history]=structuredClone([d,events]);change(copy,history);
  assert.equal(run(copy,history),undefined,String(change));
 }
});
