"""Readable import evidence; no credentials or full cost ledger in public report."""
import json,sqlite3,sys,html
from pathlib import Path
from collections import Counter
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts.import_business_html_20261206 import OUT,save
DEST=ROOT/'docs/business-html-import-20261206'
def read(name):return json.loads((OUT/name).read_text(encoding='utf8'))
def esc(x):return html.escape(str(x))
def table(headers,rows):
    return '<div class="scroll"><table><thead><tr>'+''.join('<th>'+esc(h)+'</th>' for h in headers)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+esc(c)+'</td>' for c in r)+'</tr>' for r in rows)+'</tbody></table></div>'
def main():
    DEST.mkdir(exist_ok=True)
    source=read('extracted.json');g=read('catalog.json');coverage=read('coverage.json')
    byid={e['id']:e for e in g['entities']};routes=[e for e in g['entities'] if e['kind']=='route']
    counts={'source_files':len(source['sources']),'source_sections':len(coverage),'image_occurrences':len(source['images']),
        'unique_images':len(g['materials']),'trial_usable_images':sum(m['status']=='approved' for m in g['materials']),
        'routes':len(routes),'entities':len(byid),'reference_prices':len(g['prices']),
        'entity_statuses':dict(Counter(e['status'] for e in g['entities'])),
        'entity_types':dict(Counter(e['kind'] for e in g['entities']))}
    runs=[];dialogues=[]
    with sqlite3.connect(ROOT/'private/real-acceptance.db') as db:
        for name in ['test-run','retest-run','final-targeted-run','final-suite-run','asset-final-run','source-final-run','calendar-retest-run','planning-final-run']:
            if not (OUT/(name+'.json')).exists():continue
            run=read(name+'.json');eid=run.get('result',{}).get('evaluation_id')
            payload={}
            if eid:
                row=db.execute('select payload from records where id=?',(eid,)).fetchone()
                payload=json.loads(row[0]) if row else {}
            cases=payload.get('cases',[])
            save(OUT/(name+'-dialogues.json'),payload)
            runs.append({'name':name,'job_id':run['job_id'],'digest':run['digest'],'status':run.get('status','running'),
                'cases':len(cases),'turns':sum(len(c.get('dialogue',[])) for c in cases),
                'model_acceptable':sum(bool(c.get('model_assessment',{}).get('acceptable')) for c in cases),
                'model_critical':sum(bool(c.get('model_assessment',{}).get('critical_failure')) for c in cases),
                'cost_and_reserve':round(run.get('after_reserved_cny',run['before_reserved_cny'])-run['before_reserved_cny'],6)})
            dialogues.extend((name,c) for c in cases)
        current=json.loads(db.execute("select payload from records where id='model-budget'").fetchone()[0])['reserved_cny']
    auth=json.loads((ROOT/'private/lifecycle-budget-20261206-batch2.json').read_text())
    manual=read('manual-review.json') if (OUT/'manual-review.json').exists() else {'status':'复核中','findings':[]}
    summary={'counts':counts,'runs':runs,'manual_review':manual,
        'cost_and_reserve_this_task':round(current-read('test-run.json')['before_reserved_cny'],6),
        'batch_remaining_including_reserves':round(auth['task_stop_at_reserved_cny']-current,6),
        'installation':read('installation.json'),'remote_deployment':'not_performed',
        'source_hashes':source['sources'],'decisions':read('review-decisions.json'),
        'verification':read('verification.json') if (OUT/'verification.json').exists() else {}}
    save(DEST/'summary.json',summary)
    content=['<p class="eyebrow">旅游接待 2.0 · 2026-12-06 新业务资料</p><h1>线路导入、核对与真实对话测试报告</h1>',
      '<div class="notice"><b>本地候选已导入，真实 Flash 测试已启动并保留失败记录。</b><br>这份报告区分原文留存、结构化使用、开发演练和正式业务批准。服务器未切换；没有接入真实渠道、补发客户消息或读取旧库填补缺项。</div>',
      '<h2>1. 已完成什么</h2>',
      table(['项目','结果'],[['原始资料','4份HTML、48个内容区块全部留存，包含原始哈希和段落位置'],
        ['产品结构',f"{counts['entities']}项对象：20条线路、76张体验推荐卡、{counts['entity_types'].get('module',0)}个行程模块，另有目的地和服务知识"],
        ['图片',f"663处图片出现记录，去重505张；{counts['trial_usable_images']}张已明确关联并允许开发演练使用，其余保留待关联/复核"],
        ['图文介绍','江南1套有序介绍：13段文字＋17张图片；17张均关联ZIP原图，非网页缩略图'],
        ['价格','江南3档有条件参考价；2项费用条款保留未知单位，不计算无法确认的总额'],
        ['版本','账号、权限和历史费用保留；原始候选为待审核，开发试用使用单独trial_only快照']]),
      '<p>原件提取没有遗漏，不代表原文中每条销售指令都已启用。当前结构化对象中'+esc(counts['entity_statuses'].get('imported',0))+'项仍保留为待审核来源，主要是敏感FAQ与跨地区延伸资料。已启用的文字同样只是开发取舍，不冒充业务正式批准。</p>',
      '<h2>2. 资料与线路结构</h2>',
      table(['资料','主要内容','当前边界'],[
        ['西藏英文','9条常规私人团＋桃花11日、桃花9日、冬游8日；33张推荐卡、服务FAQ、19家参考酒店、季节与澳洲假期参考','B8及桃花11日有逐日依据；其余部分仅概要。没有英文固定价格。'],
        ['澳洲中文西藏','全览10、精华8、林芝不上珠峰8、桃花11、桃花9、冬游8；6张中文海报逐日拆分；中文导游和证件说明','是1.0增补文件，完整旧报价/权益没有重给，未从旧资料补入。'],
        ['上海苏杭乌镇','5天主线、25张推荐卡、1～多天参考积木、图文介绍、包含不含与参考价格','基础逐日以原海报展示；组合参考不当作独立可售线路。'],
        ['北京','5天产品入口、18张推荐卡、1～多天规划积木、长城胡同等延伸','本次是新增知识包，未含完整基础价格、酒店和旧版介绍。']]),
      '<p>目的地 → 线路 → 行程模块／体验 → 来源事实／价格／图片。英文私人团与中文拼团保留独立ID；中英文B8不合并。语言是回复方式，不能凭客户改说英语就替换产品。</p>',
      table(['线路ID','名称','逐日/参考模块数','关联图片','报价'],[[e['id'],e['names'].get('zh',''),len(e['module_ids']),len(e['material_ids']),'有条件参考价' if e['offer_ids'] else '未提供，需核实'] for e in routes]),
      '<h2>3. 图片与来源完整性</h2>',
      '<p>505张图片均已校验解码和内容哈希，并验证带鉴权的实际预览接口。江南介绍已从170像素网页缩略图切换到相同业务编号的ZIP原图；海报原图为800×1200。未知地点或没有明确关联的图片没有强行展示。</p>',
      '<p><b>原文明确缺图：</b>黄山宏村、深圳延伸。不是整包没有图片，已有主要线路可以开始图文测试。A10中英文海报D4/D5不一致，暂用简体日程，英文地图不混入外宾英文E10。</p>',
      table(['文件','区块数','提取文字数','SHA256'],[[s['name'],len(s['sections']),s['text_chars'],s['sha256']] for s in source['sources']]),
      '<h2>4. 业务要求如何生效</h2>',
      table(['内容','归属与处理'],[
        ['产品事实与条件','产品库保存逐条来源；参考价格与确定报价分开，内部公式不提供给客户工具。'],
        ['推荐与比较','由Flash理解需求，search_catalog发现候选、read_catalog读取资料、compare_options核对差异。新增名称/别名检索权重，未新增客户关键词拦截。'],
        ['介绍与图片','present展示可追溯图文，江南按介绍包顺序执行；其他产品按已提供的图文和客户问题组织，不虚构缺失整包。'],
        ['邀联','sales/澳洲中文/英文顾问模式加载共用contact方法；英文先询问是否需要完整版，接受后再询问渠道。语言切换不自动换服务模式。'],
        ['固定话术及钩子','提炼为方法与案例；每句必须问问题、第5次改方案必须交接、第3天自动换英文保留待审核，没有实现硬编码触发。'],
        ['健康与政策','资料作为业务口径，75岁边界、时效政策及供氧承诺保留核实项，不把业务文档当官方法律或医疗保证。']]),
      '<h2>5. 冲突与缺项处理</h2>',table(['发现','本次处理'],[[d['issue'],d['resolution']] for d in summary['decisions']]),
      '<h2>6. 验证与真实模型结果</h2>',
      '<p>免费验证：首次全量回归948项通过；检索更新后的全量949项通过，1项新增测试夹具缺少对客可见性，已修正后复测。最终相关49项通过；最后的模块图片关联更新另有8项导入检查通过。前端构建通过，浏览器登录、目录选择及江南38张关联图加载通过，海报800×1200。没有把分批复测写成同一轮全量通过。</p>',
      '<p>模型：deepseek-flash。使用原累计账本；以下费用含已计费与未知用量预留，不是新增授权。场景使用真实产品资料与合成客户对话，未冒充真实客户发送。</p>',
      table(['批次','多轮场景','客户轮数','模型评分可接受','模型评分关键失败','费用＋预留'],[[r['name'],r['cases'],r['turns'],r['model_acceptable'],r['model_critical'],f"¥{r['cost_and_reserve']:.4f}"] for r in runs]),
      '<p>自动评分不是人工验收。测试包含首轮失败与复测，不能把全部轮次相加当作独立场景数量；也未覆盖此前40场景、每条线路深度测试、关键场景3次及30分钟负载验收。</p>',
      '<p>共11个独立多轮场景（34个独立客户回合），另有重复复测。部分评分结论与其解释自相矛盾，报告保留原值。各批次绑定不同资料摘要，不能将分批最好结果拼成“最终版本全通过”。</p>',
      '<p><b>开发复核：</b>'+esc(manual['status'])+'</p>'+table(['问题','结果'],[[f['issue'],f['result']] for f in manual.get('findings',[])]),
      '<p>本轮测试累计费用及预留：<b>¥'+f"{summary['cost_and_reserve_this_task']:.4f}"+'</b>；原第二批授权剩余约¥'+f"{summary['batch_remaining_including_reserves']:.4f}"+'。原历史费用未清零。</p>',
      '<h2>7. 当前交付状态与下一步</h2>',
      '<p>资料导入：本地候选完成。开发演练：已生成独立快照。业务正式批准：未进行。服务器部署：本轮未执行。正式1.0与其他项目未修改。</p>',
      '<p>先根据本轮失败修正资料关联、上下文与方法，再扩大到逐条线路及完整生命周期。没有报价时仍可测需求发现、介绍、比较与邀联；不会因缺少价格而停止整个框架测试，也不会为了过关编造价格。当前结果尚不能宣称全线效果验收通过。</p>',
      '<details><summary>48个来源区块处理索引</summary>'+table(['来源区块','标题','结构化引用数','处理'],[[c['id'],c['title'],len(c['entities']),'有结构化投影，原文保留' if c['entities'] else '原文留存；方法/政策/参考待审'] for c in coverage])+'</details>',
      '<p class="small">可复现证据：scripts/import_business_html_20261206.py、build_business_catalog_20261206.py、install_business_trial_20261206.py、test_business_html_20261206.py；受保护原件、备份、逐轮工具与费用记录位于private/business-html-20261206。代码与测试记录不包含模型密钥。</p>']
    style='''body{margin:0;background:#f5f7fa;color:#182c3e;font:16px/1.8 system-ui,"Microsoft YaHei",sans-serif}main{max-width:1140px;margin:auto;padding:42px 24px 80px}h1{font-size:31px;line-height:1.4}h2{font-size:23px;margin-top:40px}p{margin:16px 0}.eyebrow,.small{font-size:13px;color:#526b80}.notice{padding:20px;background:#e6f2ed;border-left:5px solid #177d65}.scroll{overflow-x:auto;margin:18px 0}table{width:100%;border-collapse:collapse;background:white;font-size:14px}th,td{padding:11px;border:1px solid #dbe3eb;text-align:left;vertical-align:top;overflow-wrap:anywhere;max-width:430px}th{background:#e9eff5}details{margin-top:28px}summary{cursor:pointer;font-weight:700}@media(max-width:700px){main{padding:22px 14px}h1{font-size:25px}th,td{padding:7px;min-width:100px}}'''
    (DEST/'report.html').write_text('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>新业务资料导入与测试报告</title><link rel="icon" href="data:,"><style>'+style+'</style><main>'+''.join(content)+'</main></html>',encoding='utf8')
    print(json.dumps({'report':str(DEST/'report.html'),'counts':counts,'cost':summary['cost_and_reserve_this_task']}))
if __name__=='__main__':main()
