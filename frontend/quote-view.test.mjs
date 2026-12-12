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
