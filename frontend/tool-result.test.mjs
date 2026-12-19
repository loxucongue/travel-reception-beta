import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {test} from 'node:test';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {buildSync} from 'esbuild';
import {fileURLToPath} from 'node:url';

const source=buildSync({
  entryPoints:[fileURLToPath(new URL('./src/ToolResult.tsx',import.meta.url))],
  bundle:true,platform:'node',format:'cjs',external:['react'],write:false,
}).outputFiles[0].text;
const compiled={exports:{}};
new Function('require','module','exports',source)(createRequire(import.meta.url),compiled,compiled.exports);
function render(cards){
  const result={status:'success',kind:'recommendation',detail:{language:'en'},cards};
  const event={kind:'tool',data:{name:'present',result}};
  return renderToStaticMarkup(React.createElement(compiled.exports.ToolResult,{event,releaseId:'trial/scope'}));
}

test('Reviewed cards render only ordered public items under the release image endpoint',()=>{
  const card={id:'route',summary:'INTERNAL summary',reason:'INTERNAL combined',
    material_ids:['scene','map 1'],material_references:[{id:'scene',caption:'INTERNAL file.jpg'}],
    display_items:[{kind:'material',material_id:'map 1'},{kind:'text',value:'First stop'},
                   {kind:'material',material_id:'scene'},{kind:'text',value:'See <the lake>'}]};
  const html=render([card]);
  // React may add image preload links. Only the article determines display order.
  const body=html.slice(html.indexOf('<article'));
  assert.equal((body.match(/<img /g)||[]).length,2);
  assert.match(body,/trial%2Fscope\/materials\/map%201\/content.*First stop.*\/materials\/scene\/content.*See &lt;the lake&gt;/s);
  assert.doesNotMatch(html,/INTERNAL|figcaption|参考展示|拍摄地点|查看原始依据/);
  assert.doesNotMatch(render([{...card,display_items:[]}]),/INTERNAL|<img /);
});

test('Ordinary cards retain the summary, reason, images and evidence',()=>{
  const html=render([{id:'route',summary:'Summary',reason:'A recommendation',material_ids:['map'],
                      material_references:[{id:'map',caption:'Route map'}]}]);
  assert.match(html,/Summary.*A recommendation.*<img .*Route map.*参考展示.*查看原始依据/s);
});
