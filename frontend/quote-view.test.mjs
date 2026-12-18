import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {test} from 'node:test';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {buildSync} from 'esbuild';
import {fileURLToPath} from 'node:url';

const source = buildSync({
  entryPoints: [fileURLToPath(new URL('./src/QuoteView.tsx', import.meta.url))],
  bundle:true, platform:'node', format:'cjs', external:['react'], write:false,
}).outputFiles[0].text;
const compiled={exports:{}};
new Function('require','module','exports',source)(createRequire(import.meta.url),compiled,compiled.exports);
const render=(result,language)=>renderToStaticMarkup(React.createElement(compiled.exports.QuoteView,{result,language}));

test('Compare only quoted, same-scope adult rates and preserve the customer quotation',()=>{
  const result={
    offers:[{offer_id:'base',group_type:'shared',amount:'10780',currency:'CNY',unit:'person',
             total:'21560',party_size:2,children:0}],
    fare_guide_language:{value:'Mandarin',evidence:[{}]},
    party_comparison:{status:'partial',group_type:'shared',baseline_adults:2,currency:'CNY',
      valid_from:'2027-03-20',valid_until:'2027-04-10',departure:'2027-04-02',
      eligibility:{minimum_notice_days:45},unpriced_sizes:[6],rows:[
        {adults:2,amount:'10780',difference_per_adult:'0'},
        {adults:4,amount:'10580',difference_per_adult:'-200',evidence:[{quote:'private raw text'}]},
      ]},
  };
  for(const [lang,guide,gap] of [['zh','中文导游','另核的人数'],['en','Mandarin guide','Party sizes to check separately']]){
    const html=render(result,lang);
    for(const text of [guide,gap,'2027-04-02','45','CNY 10580','-200','CNY 21560']) assert.ok(html.includes(text));
    assert.doesNotMatch(html,/private raw text|42320/);
    assert.doesNotMatch(render({...result,party_context:{query_scope:'reference'}},lang),/CNY 10580/);
    assert.doesNotMatch(render({...result,party_comparison:{...result.party_comparison,
      status:'insufficient_data'}},lang),/CNY 10580/);
  }
});

test('Public fields only and conditional charges stay outside the base total',()=>{
  const row={status:'approved',audience:'customer',id:'meal',value:'早餐',qualifying_facts:[{value:'private note'}]};
  const input={
    offers:[{offer_id:'p',group_type:'shared',amount:'100',party_size:3,total:'300',currency:'CNY',unit:'person'}],
    fare_coverage:{
      included:{state:'documented',facts:[row,{...row,audience:'internal',value:'internal price'}]},
      excluded:{state:'unknown',facts:[]}
    },
    financial_terms:[{id:'f',description:'单房差',conditions:['选择单住时'],currency:'CNY',amount:'50',unit:'person_trip'}]
  };
  for(const [lang,group,scope] of [['zh','拼团','待核实'],['en','Shared tour','Coverage requires clarification']]){
    const html=render(input,lang);
    for(const text of [group,scope,'早餐','CNY 300','选择单住时','CNY 50']) assert.ok(html.includes(text));
    assert.ok(html.indexOf('选择单住时')<html.indexOf('CNY 50'));
    assert.doesNotMatch(html,/CNY 350|private note|internal price/);
  }
});

test('No coverage is implied for missing data',()=>{
  assert.match(render({fare_coverage:{}},'en'), /Coverage requires clarification/);
  assert.doesNotMatch(render({},'zh'),/产品费用范围/);
});

const offer={
  offer_id:'spring', group_type:'shared', amount:'7980', party_size:2, children:0,
  total:'15960', currency:'CNY', unit:'person', reference_only:true,
  applies_when:{party_min:1, party_max:6, group_type:'shared', children:0},
  valid_from:'2027-03-01', valid_until:'2027-03-10',
};
for(const lang of ['zh','en']){
  const en=lang==='en';
  const pending=en?'Departure undecided':'出发日未定';
  const matches=en?'Matching departure dates for this fare':'查询范围内符合此价格的出发日';
  const validity=en?'Recorded validity':'资料日期范围';
  for(const key of ['offers','conditional_offers']){
    test(`${lang} ${key}: each fare has its own matching days distinct from its validity`,()=>{
      const first={...offer,eligible_departure_dates:['2027-03-04']};
      const other={...offer,offer_id:'second',amount:'9480',total:'18960',
        valid_from:'2027-03-11',valid_until:'2027-04-20',
        eligible_departure_dates:['2027-03-11','2027-03-18','2027-03-25']};
      const html=render({[key]:[first,other]},lang);
      assert.ok(!html.includes(pending));
      const [firstRow,secondRow]=html.split('CNY 9480');
      assert.ok(firstRow.includes('CNY 7980')&&firstRow.includes('2027-03-04'));
      assert.ok(!firstRow.includes('2027-03-18')&&!secondRow.includes('2027-03-04'));
      assert.ok(secondRow.includes(other.eligible_departure_dates.join(en?', ':'、')));
      for(const row of [firstRow,secondRow]){
        assert.ok(row.includes(matches)&&row.includes(validity));
        assert.ok(row.includes(en?'Departure and availability are unconfirmed':'实际成团和余位待确认'));
      }
    });
    test(`${lang} ${key}: an exact queried date is shown and validity alone supplies no departure`,()=>{
      const dated=render({[key]:[{...offer,departure:'2027-03-04',unresolved_customer_inputs:['departure_date']}]},lang);
      assert.ok(dated.includes('2027-03-04')&&dated.includes(en?'Queried departure date':'查询出发日'));
      assert.ok(!dated.includes(pending)&&!dated.includes(matches));
      assert.ok(!dated.includes(en?'Some customer conditions remain undecided':'客户条件尚未确认：出发日期'));
      const noDay=render({[key]:[offer]},lang);
      assert.ok(noDay.includes(pending)&&noDay.includes(validity)&&!noDay.includes(matches));
    });
  }
  test(`${lang}: applicability of reference prices for requested dates stays unconfirmed`,()=>{
    const reference={...offer,requested_departure:'2027-03-03',reference_total:'15960',
      excluded_conditions:[],unconfirmed_conditions:['hotel']};
    for(const key of ['references','conditional_references']){
      const html=render({[key]:[reference]},lang);
      assert.ok(html.includes('2027-03-03'));
      assert.ok(html.includes(en?'fare applicability unconfirmed':'是否适用此参考价待核实'));
      assert.ok(!html.includes(pending)&&!html.includes(matches));
    }
  });
}

test('A sourced closure is distinct from an unmatched fare or holiday review',()=>{
  const departure_check={status:'success',departure:'2027-03-23',evidence:[{source_id:'calendar'}],matches:[{field:'unavailable_ranges'}]};
  for(const [lang,phrase] of [['zh','当天不开团'],['en','does not operate']]){
    const html=render({departure_check},lang);
    assert.ok(html.includes(phrase)&&html.includes(departure_check.departure));
    for(const changed of [{status:'unknown'},{matches:[{field:'holiday_ranges'}]},{evidence:[]}]){
      assert.ok(!render({departure_check:{...departure_check,...changed}},lang).includes(phrase));
    }
  }
});
