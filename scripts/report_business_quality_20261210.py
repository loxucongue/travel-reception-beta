"""Evidence report: recorded != reviewed != accepted != deployed."""
from pathlib import Path
import html
import json
import sqlite3
from collections import Counter
from datetime import datetime
from zoneinfo import ZoneInfo
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'private/business-quality-20261210'
read=lambda p:json.loads(p.read_text('utf8'))


def main():
    reviews=read(OUT/'independent-review.json') if (OUT/'independent-review.json').exists() else {}
    cases=[];dialogue_sections=[]
    for folder in sorted(OUT.glob('acceptance-*')):
        for path in sorted(folder.glob('*-B-*.json')):
            if path.stem.endswith(('-terminal','-assessment')):continue
            tape=read(path)
            if 'label' not in tape:continue
            key=folder.name+'/'+tape['label'];review=reviews.get(key,{})
            terminal=path.with_name(path.stem+'-terminal.json')
            dialogue=read(terminal)['dialogue'] if terminal.exists() else tape.get('dialogue',[])
            if folder.name in ('acceptance-v14','acceptance-v13','acceptance-v12-holdout'):
                turns=[]
                for turn in dialogue:
                    if 'input' in turn:
                        turns.append('<p><b>客户</b></p><pre>'+html.escape(str(turn['input']))+'</pre>')
                    else:
                        turns.append('<p><b>后台到期评估</b></p>')
                    turns.append('<p><b>AI</b> · '+html.escape(str(turn.get('job_status','')))+' · '+html.escape(str(turn.get('terminal_action') or ''))+'</p><pre>'+html.escape(str(turn.get('output') or '（未发送文字；请结合任务状态查看）'))+'</pre>')
                dialogue_sections.append('<details><summary>'+html.escape(key)+'</summary>'+''.join(turns)+'</details>')
            cases.append({'key':key,'case':str(tape['case']['source_conversation_id']),
                'origin':tape['case'].get('origin','development replay'),'mode':tape['case'].get('mode'),
                'held_out':tape['case'].get('held_out',False),'model_spec':tape['model_spec'],
                'complete':bool(tape.get('customer_tape_complete')),'failure':tape.get('failure'),
                'customer_turns':sum('input' in d for d in dialogue),
                'background_outcomes':dict(Counter(d.get('job_status','unknown') for d in dialogue if 'background_task' in d)),
                'latencies':[d['metrics']['total_seconds'] for d in dialogue if 'input' in d and d.get('metrics',{}).get('total_seconds') is not None],
                'review':review or {'grade':'未复核','acceptable':False,'critical':None},
                'evidence_file':str(path.relative_to(ROOT))})
    db=sqlite3.connect(OUT/'replays.db')
    budget=json.loads(db.execute("select payload from records where id='model-budget'").fetchone()[0])
    costs=[json.loads(r[0]) for r in db.execute("select payload from records where kind='cost'")]
    settlement=read(OUT/'settlement.json') if (OUT/'settlement.json').exists() else None
    final_tag='acceptance-v14'
    final_cases=[c for c in cases if c['key'].startswith(final_tag+'/')]
    primary=[c for c in final_cases if c['key'].endswith('-B-1')]
    reviewed=[c for c in primary if c['review'].get('finding')]
    accepted=[c for c in reviewed if c['review'].get('acceptable')]
    critical=[c['key'] for c in reviewed if c['review'].get('critical')]
    manifest=read(OUT/final_tag/'manifest.json')
    final_summary={'candidate':final_tag,'planned_independent_cases':len(manifest['cases']),
        'recorded_independent_cases':len(primary),'complete':sum(c['complete'] for c in primary),
        'independently_reviewed':len(reviewed),'acceptable':len(accepted),
        'acceptance_fraction_among_reviewed':len(accepted)/len(reviewed) if reviewed else None,
        'critical_failures':critical,
        'remaining_cases':[c['id'] for c in manifest['cases'] if not any(x['case']==c['id'] and x['complete'] for x in primary)],
        'exposure_note':'All eight added variations were exercised before V13; the four extra V12 holdouts have also been inspected. None is an untouched holdout for V14.',
        'effect_gate_passed':len(primary)==len(manifest['cases']) and len(reviewed)==len(primary) and all(c['complete'] for c in primary) and not critical and len(accepted)/max(1,len(primary))>=.9,
        'release_gate':'Also requires repeated critical-risk checks and deployment preflight; an effect fraction alone is not release approval.'}
    tests={}
    for f in OUT.glob('*regression.xml'):
        root=ET.parse(f).getroot();suites=list(root.iter('testsuite'))
        tests[f.name]={k:sum(int(s.attrib.get(k,0)) for s in suites) for k in ['tests','failures','errors','skipped']}
    test_rows=''.join('<tr>'+''.join('<td>'+html.escape(str(v))+'</td>' for v in
        [name,counts['tests'],counts['failures'],counts['errors'],counts['skipped']])+'</tr>' for name,counts in sorted(tests.items()))
    report={'at':datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),'grant_cny':50,
        'spent_and_reserved_cny':budget['reserved_cny'],'cost_statuses':dict(Counter(c['status'] for c in costs)),
        'settlement':settlement,'cases':cases,'tests':tests,'final_candidate':final_summary,
        'deployment':'本轮尚未切换测试服务器；默认版本保持原状。',
        'scope':'隔离Beta，真实客户原话与合成用例分列；新答复会改变对话分支，历史回放不等于自然客户转化。',
        'fresh_holdout':{'scope':'First run against V12; its age-condition finding informed V13 data. Not an untouched holdout for V13.','planned':4,'cases':[c for c in cases if c['key'].startswith('acceptance-v12-holdout/')]},
        'schema_preflight':read(OUT/'candidate-v14/preflight.json')['counts'],
        'approved_blob_count':222,'local_soak':{k:v for k,v in read(OUT/'local-soak.json').items() if k not in ['results','samples']}}
    (OUT/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),'utf8')
    (OUT/'dialogues-private.html').write_text('<!doctype html><meta charset="utf-8"><title>最终候选完整对话</title><style>body{font:16px/1.7 system-ui;max-width:1000px;margin:30px auto;padding:20px}details{border:1px solid #ccd6de;padding:16px;margin:12px 0}pre{white-space:pre-wrap;font:inherit;background:#f3f6f9;padding:12px}summary{cursor:pointer;font-weight:600}</style><h1>最终候选：逐轮对话与沉默后续</h1><p>仅本地私有审阅；历史客户原话与合成场景来源见主报告。这里显示公开答复和执行状态，不包含模型内部推理。无输出可能是等待、交接或执行失败，不能一律当作成功。</p>'+''.join(dialogue_sections),'utf8')
    rows=[]
    for c in cases:
        r=c['review'];rows.append('<tr>'+''.join('<td>'+html.escape(str(v))+'</td>' for v in [c['key'],c['mode'],c['customer_turns'],
            '完整记录' if c['complete'] else '中断/未完成',r.get('grade'),r.get('finding',c.get('failure') or '待逐例复核')])+'</tr>')
    status='<p>最终候选 V14：完整验收集为 '+str(len(manifest['cases']))+' 个独立场景，本轮最后修复仅完成其中 '+str(final_summary['complete'])+' 个重点场景，开发逐例复核 '+str(len(reviewed))+' 个，可接受 '+str(len(accepted))+' 个。关键失败 '+str(len(critical))+' 个。效果门槛：'+('通过（发布仍需其余验收）' if final_summary['effect_gate_passed'] else '尚未通过／验收未完成')+'。此前版本的通过案例不能合并成V14全部通过。</p>'
    page='''<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><link rel="icon" href="data:,"><title>2.0 业务效果优化 · 2026-12-10</title>
<style>body{font:16px/1.7 system-ui;margin:0;background:#f4f6f8;color:#172b3a}main{max-width:1200px;margin:32px auto;padding:24px;background:white;border-radius:16px}h1{font-size:28px}h2{font-size:21px;margin-top:32px}table{border-collapse:collapse;width:100%;font-size:13px}td,th{padding:10px;border-bottom:1px solid #dce4ea;text-align:left;vertical-align:top}.scroll{overflow:auto}.note{padding:16px;background:#fff5dc;border-left:4px solid #bb8900}code{overflow-wrap:anywhere}</style><main>
<h1>旅游接待2.0：业务效果优化与证据</h1><p>本轮预算最多50元；一个主接待Agent，统一 DeepSeek Flash，无真实渠道发送。</p>
<div class="note">记录完成不等于效果通过。未知、失败和未复核项保留；没有取得联系方式不自动失败，措辞和略长只作润色建议。错误价格、权益、确定承诺、隐私或拒联后打扰阻止通过。</div>
<h2>本轮改动及原因</h2><ul><li>拆清年龄与证件的共同适用条件；审核20条线路的起终点和适用范围，使用有原文依据的结构化字段，未确认内容继续保持未知。</li><li>报价缺少儿童构成或团型时只返回条件单价，不生成由假设拼出的家庭总额。完整参数仍由程序计算。</li><li>日期工具分开给出相隔天数、包含首尾的日历天和中间日期；实际抵达离开时段仍待确认。</li><li>接待技能围绕当前咨询、已有邀请和实际交接组织，保留一次主模型循环，无关键词拦截或生成后删句。</li><li>默认和低推理档位使用相同Flash及资料比较，不把速度当作首要目标。</li></ul>
<h2>实际请求核对发现的根因</h2><p>缺价结果返回 insufficient_data 时，旧执行逻辑没有把这次有效查询登记为技能触发动作；配置里的核价方法未进入下一次模型请求。现在仅对已校验、已授权的正常业务结果加载发布版本中的方法，权限拒绝、参数错误和技术失败不加载。资料不足仍保持不足，不改成成功报价；工具结果不能注入新指令。还修复了跨轮丢失：此前方法只在当轮动作后加载，下一轮客户继续问金额时没有保留。现在从有上限的授权执行记录恢复技能选择，再按当前版本和权限读取方法；旧报价仍失效，不会成为当前价格。已增加实际执行循环、跨轮、能力关闭与版本变化测试，并核对付费请求。</p><p>第三处是逐日资料压缩：#1228上一轮读取了正确的行程，但下一轮上下文只保留普通事实、丢掉了天数与景点住宿对应。现在先保留完整逐日结构及证据，省去重复原文和大量素材描述，原件仍可重新读取。来源上下文上限由16,000字符调到24,000字符，可容纳实测约21,000字符的完整行程及限定条件；仍有上限，不扩张全部聊天历史。此修复不代替模型对事实的正确使用。</p>
<h2>阶段结果及全局意义</h2><table><tr><th>阶段</th><th>为什么及完成内容</th><th>结果边界</th></tr><tr><td>资料适用范围</td><td>区分产品市场、客户出发地、证件与年龄；核对线路起终点，保留原文与修改记录。</td><td>400个对象、20条线路；只有3份价格方案，没有把缺价伪造成完整报价。</td></tr><tr><td>咨询与邀联</td><td>改善缺价承接、服务模式与已邀请历史的使用；修复方法在工具结果和跨轮中的丢失。</td><td>已有完整回放能自然邀请、拒联后继续原平台帮助；不能据此推算真实留资率。</td></tr><tr><td>沉默承接</td><td>真正执行演练Worker到期任务，检查新亮点、轻量问题、等待及取消。</td><td>定时到期不是必发；旧版本仍有过强推断样例，详见案例表。</td></tr><tr><td>最终回归</td><td>重点修复逐日来源保留，最后额度用于真实长对话。</td><td>未完成最终版本全部61场景、关键风险三次重复及服务器真实并发验收，不切换默认版本。</td></tr></table>
<h2>免费检查</h2><p>222张启用素材文件及哈希一致；一张未引用且地点冲突的素材停用，停用前后4种模式、3个日期的对客内容一致。后台开关保存、刷新及手机布局已检查。30分钟本地双会话与后台任务观察：298次接待完成，内存约97–134MiB；不代表PostgreSQL测试服务器和真实模型已完成压力验收。</p>
<table><tr><th>回归批次</th><th>用例数</th><th>失败</th><th>错误</th><th>跳过</th></tr>'''+test_rows+'''</table>
<h2>测试记录与开发逐例复核</h2>'''+status+'''<p>旧候选失败保留。表中来源为历史客户或合成场景，评审只针对相应候选，不互相拼接成一个通过版本。这里的独立复核指与自动模型评分分开检查，不是第三方盲评，也不是业务已认可。八个新增变体均已在前候选运行，不再称作最终版本的全新保留集；另有四个首次在V12运行的保留场景单列；其中年龄条件问题推动了V13资料修改，因此不再称作V13未接触保留集；离线结果不代表成交率。后台任务失败也保留，不因客户后来继续对话而抹掉。</p><div class="scroll"><table><thead><tr><th>候选/案例</th><th>模式</th><th>客户回合</th><th>执行</th><th>开发复核</th><th>发现</th></tr></thead><tbody>'''+''.join(rows)+'''</tbody></table></div>
<h2>仍未完成及下一步范围</h2><p>首先处理“局部事实扩大成全程结论”：例如本地线路起终点不能直接决定国际机票怎么买，接驳方式不自动意味着必须包团，城市住宿海拔不能代替途经山口。应先在资料中分开事实、可用建议和未评估条件，检查主模型当轮是否确实拿到完整依据；不加按客户句子拦截的分支。</p><p>其次，精简缺价时对内部资料和系统过程的解释，减少重复问未定信息，继续保留正常咨询与自愿邀请。这些属于可用答复的润色，不能与错误价格、权益或明确拒联后打扰混为同一等级。</p><p>最终版本尚缺剩余验收集、关键风险三次重复和未接触保留集复核；服务器PostgreSQL及真实并发、实际入口切换验收也未做。本轮没有偷偷用新框架或新模型代替这些检查，也不追加费用。</p>
<h2>费用与发布</h2><p>本轮已计费及未结算预留：¥'''+f"{budget['reserved_cny']:.4f}"+''' / ¥50。历史费用不重置，不重复使用其他任务余额。</p><p>'''+report['deployment']+'''</p><p>完整私有证据：<code>private/business-quality-20261210/</code>；原始请求、逐轮工具结果和成本账本均保留。公开报告不包含客户联系方式或模型凭据。</p></main></html>'''
    (ROOT/'docs/business-quality-20261210.html').write_text(page,'utf8')
    print(json.dumps({'recorded_cases':len(cases),'reviewed':sum(bool(c['review'].get('finding')) for c in cases),'spent_and_reserved':budget['reserved_cny']}))


if __name__=='__main__':main()
