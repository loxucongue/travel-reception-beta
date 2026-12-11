"""Publish aggregate calibration evidence; raw customer text stays private."""
import html,json,sqlite3,statistics
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'private/lifecycle-20261211';BATCH=OUT/'calibration'
def read(p):return json.loads(p.read_text('utf8'))
def esc(v):return html.escape(str(v))

def main():
    capture=read(OUT/'capture-summary.json');population=read(OUT/'population-summary.json')
    review_data=read(BATCH/'reviews.json');reviews=review_data['cases'];selected=read(OUT/'selected-reviewed.json')['cases']
    runs=[];timings=[];first=[]
    for p in sorted(BATCH.rglob('*-B-1.json')):
        d=read(p);turns=[t for t in d['dialogue'] if 'input' in t]
        runs.append({'candidate':str(p.parent.relative_to(BATCH)),'case':d['case']['source_conversation_id'],
          'customer_turns':len(turns),'full_tape':d.get('customer_tape_complete',False),'failure':d.get('failure'),
          'background_events':sum('background_task' in t for t in d['dialogue'])})
        for t in turns:
            m=t.get('metrics') or {}
            if m.get('total_seconds') is not None:timings.append(m['total_seconds'])
            if m.get('first_effective_seconds') is not None:first.append(m['first_effective_seconds'])
    with sqlite3.connect((BATCH/'replays.db').resolve().as_uri()+'?mode=ro',uri=True) as db:
        budget=json.loads(db.execute("select payload from records where id='model-budget'").fetchone()[0])
        costs=[json.loads(r[0]) for r in db.execute("select payload from records where kind='cost'")]
        running=db.execute("select count(*) from jobs where status='running'").fetchone()[0]
    latest=[r for r in reviews if r['candidate']=='candidate-v3'];latest_runs=[r for r in runs if r['candidate']=='candidate-v3']
    parity=[r for r in reviews if r['candidate']=='candidate-v4-entry']
    nodes=[read(p) for p in BATCH.rglob('node-*-*.json')]
    settlement=read(BATCH/'settlement.json') if (BATCH/'settlement.json').exists() else None
    validation_path=ROOT/'docs/lifecycle-validation-20261211.json'
    test_summary='完整验证记录尚未生成。'
    if validation_path.exists():
        validation=read(validation_path)
        test_summary=f'本次全量{validation["full_suite"]["passed"]}项通过；其后新增的账本结算2项单独通过。2条Paramiko弃用警告，无测试失败。'
    done={r['case'] for r in latest_runs};unrun=[c['source_conversation_id'] for c in selected if c['source_conversation_id'] not in done]
    def percentiles(values):
        if not values:return {}
        return {'n':len(values),'p50':statistics.median(values),'p95':sorted(values)[min(len(values)-1,int(len(values)*.95))]}
    stats={'capture':capture,'population':population,'runs':runs,'reviews':reviews,
      'selected_cases':len(selected),'selected_turns':sum(len(c['turns']) for c in selected),
      'unrun_latest':unrun,'active_jobs':running,'paid_calls':len(costs),
      'cost_cny':sum(c.get('charged_cny',0) for c in costs),'cost_and_reservations_cny':budget['reserved_cny'],
      'unsettled_requests':sum(c.get('status') in ['reserved','completed_reserved'] for c in costs),
      'response_seconds':percentiles(timings),'first_effective_seconds':percentiles(first),
      'historical_nodes':[{'case':n['case'],'turn':n['turn'],'status':n['status']} for n in nodes],
      'settlement':settlement,'inbound_parity_fixed':True,
      'pre_fix_followup_evidence':'Not accepted as interactive-entry parity; answer observations retained.',
      'gate':'not_passed','deployment':'not_changed','reviewer':'Codex developer review; not blind business acceptance',
      'budget_cap_cny':200,'calibration_cap_cny':50,'expansion_allocated_cny':0}
    (OUT/'report.json').write_text(json.dumps(stats,ensure_ascii=False,indent=2),'utf8')
    labels={'material':'实质影响接待','critical':'关键风险','usable_with_polish':'可用，可润色','usable':'可用'}
    summaries={1495:'起初能区分出发窗口，但再次收到线路标题后误改客户日期，还推断出没有提供的返程期限。',
      1472:'年龄更正能保存，不再凭没有年龄条款保证接待；住宿与节奏建议保留待确认条件。',
      1813:'取得演练联系方式并交接；但把行程最后一个景点当成结束城市，包团价格优势没有报价依据。',
      1908:'明确停止联系后没有再次邀请；最初误点后的回复偏长，属于润色问题。',
      1658:'江南逐日安排有依据，独旅未知价格没有编造；延伸建议有条件，公司身份表达需改善。',
      870:'多轮重复索要未回答信息和联系方式，年龄通知条件被扩成接待保证。',
      959:'8轮保留独旅需求、提供资料及演练留资交接；反复问年份和资料化表达可润色。',
      1674:'运行前5轮。进藏交通与返程窗口仍有推断；第6轮旧对话指向8日线，新答复讨论5日线，暂停连续回放并单独做历史节点。',
      1535:'9日线路解释有用，但每轮重复邀联；另用其他服务模式的小费参考举例，虽声明待核实，仍应避免不适用的金额锚点。',
      1276:'北京模块、丽晶酒店偏好和未知房价处理可用，没有承诺订到；回复过于像资料审计。'}
    rows=''.join(f'<tr><td>#{r["case"]}</td><td>{esc(labels.get(r["verdict"],r["verdict"]))}</td><td>{esc(summaries[r["case"]])}</td></tr>' for r in latest)
    parity_rows=''.join(f'<tr><td>#{r["case"]}</td><td>{esc(labels.get(r["verdict"],r["verdict"]))}</td><td>{esc(r["reason"])}</td></tr>' for r in parity)
    doc=f'''<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>正式会话校准结果 · 2026-12-11</title>
<style>body{{max-width:1100px;margin:auto;padding:28px;font:16px/1.8 system-ui;color:#253244}}table{{border-collapse:collapse;width:100%}}td,th{{border:1px solid #ccd5df;padding:10px;text-align:left}}.gate{{padding:18px;background:#fff0d5}}code{{overflow-wrap:anywhere}}</style>
<h1>正式会话生命周期校准</h1><p class="gate">效果门槛未通过，本候选未发布。程序、业务状态及答复质量分开记录；当前没有动用后续150元扩展额度。</p>
<h2>来源与覆盖</h2><p>从正式服务器只读取得 {capture['conversations']} 个会话、{capture['messages']:,} 条消息。固定最大消息编号后分页读取，条数核对一致；非单事务快照，不能保证采集期间编辑状态一致，也未证明等于完整Chatwoot历史。原始附件未下载并送入模型。</p>
<p>冻结20个真实客户、112个回合，19条中文及1条越南语探索样本。额外发现的2条英文会话均含客户图片，因此尚未作为完整英文生命周期验收。样本按风险覆盖选取，不是随机代表全体客户的转化率样本。</p>
<h2>执行与费用</h2><p>累计 {len(runs)} 次生命周期运行（含不同候选的复测），涉及 {len({r['case'] for r in runs})} 位客户、{sum(r['customer_turns'] for r in runs)} 个客户回合，另有 {len(nodes)} 个历史节点对照。方法候选V3已运行 {len(latest_runs)}/20，尚未运行：{esc(unrun)}。分支暂停与完整回放分别保留。由于校准出现实质问题，按原计划提前停止扩样，其余样本保留，不宣称20条全部完成。</p>
<p>费用及保守预留合计 ¥{budget['reserved_cny']:.4f}；其中已按用量计费上界 ¥{stats['cost_cny']:.4f}。未结算请求 {stats['unsettled_requests']}，当前运行任务 {running}。本任务总上限200元，首批50元，历史账本未重置。此报告不是供应商发票。</p>
<h2>已完成的改进与证据</h2><ul><li>冻结原件、样本、模型参数、每轮工具结果和状态，区分历史节点对照与连续演练。</li><li>替换现有咨询、规划与价格技能，明确需求更正、日期含义、事实与建议的范围；未增加关键词拦截、运行时评判模型或机械改写。</li><li>同一Flash做低/高推理档位对照；高档位仍出现虚构日期和日程组合错误，未切换默认档位。相同内容调整上下文顺序也没有稳定改善，未采用。</li><li>修复测试与实际入口的不一致：真实后台会撤销被新消息替代的旧任务，旧回放没有及时撤销，可能占用跟进名额。现在后台、内置评测和生命周期回放共用客户事件处理；不取消评测父任务，不解除人工或拒联状态。</li><li>初轮61项回归通过；入口修复52项专项通过。后续全量结果见同目录验证记录，不以程序测试代替效果验收。</li></ul>
<h2>方法候选V3逐例复核</h2><p>可用／可润色不要求照抄参考答案。以下为开发对回答内容的复核，不冒充业务批准。该批跟进状态受旧回放入口偏差影响，不能计算为正式全生命周期通过率。</p><table><tr><th>会话</th><th>结论</th><th>证据摘要</th></tr>{rows}</table>
<h2>修复入口后的V4复测</h2><p>模型、资料、技能保持V3版本，仅统一入站任务失效逻辑。有限复测用于确认测试可信度，尚未达到整体业务验收样本要求。</p><table><tr><th>会话</th><th>结论</th><th>证据摘要</th></tr>{parity_rows}</table>
<p>{esc(test_summary)}<a href="lifecycle-validation-20261211.json">查看验证记录与代码哈希</a>。初轮、专项及全量用例存在重叠，不相加成独立测试数。</p>
<h2>全局结论与下一步</h2><p>联系状态、演练交接、停止联系可以正常执行；主要剩余问题在资料范围与最终解释之间：需求更正后旧推断再次出现、局部行程被扩成全程约束、未知条件变成确定承诺，以及重复追问。资料已在上下文中的错误不能都归因于资料缺失，也不能凭一次提高推理档位解决。</p><p>未通过样本不进入扩大验收；保留未使用样本。下一步按失败证据检查事实引用和会话需求的关系，做小批对照；只有最终候选无关键失败、至少90%可接受才扩大。没有取得联系方式本身不判失败，历史客户的同意不当作对新版回复的认可，离线结果不等于真实转化提升。</p>
<h2>下一步范围与门槛</h2><ol><li>先固定修复后的入站链路，核验沉默时新增跟进、拒联及交接后停止；原入口偏差的跟进结论不沿用。</li><li>检查日期数据表达：出发窗口、到达、最晚返程不能无区别保存成备选日期；由模型解释含义，程序保留类型、来源和计算边界。先做离线结构与真实失败对照，不按词句强判。</li><li>精简工具返回中重复资料，保持依据、适用范围与未知项；核对日程终点、年龄条件及服务模式，避免把参考推成承诺。</li><li>只针对已确认变化做小批修复回放，稳定后再启用未见样本。补齐英文客户图片上下文，再进行完整英文长对话测试。</li></ol>
<p>代码及配置候选保留于Git；原始对话、模型请求和费用明细位于受保护的本地private目录，不上传GitHub。本轮未修改正式接待和测试站默认版本，未向客户发送消息。可从本机 private/lifecycle-20261211/casebook-private.html 查看逐轮对照。</p></html>'''
    (ROOT/'docs/lifecycle-calibration-results-20261211.html').write_text(doc,'utf8')
    print(json.dumps({k:stats[k] for k in ['selected_cases','active_jobs','paid_calls','cost_and_reservations_cny','unsettled_requests','unrun_latest']},ensure_ascii=False))

if __name__=='__main__':main()
