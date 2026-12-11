"""Summarize the actual service-context fix separately from style experiments."""
import hashlib
import html
import json
from pathlib import Path
from scripts.report_advisor_breadth_20261211 import public_dialogue, BATCHES

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'private/advisor-scoped-faq-trial-20261211'


def main():
    cases=[]
    for name in ('1594-B-1.json','1594-B-2.json','35-B-1.json'):
        path=OUT/name; raw=json.loads(path.read_text('utf8')); item=public_dialogue(path)
        if not item['complete_customer_tape']:raise ValueError('Incomplete tape')
        qualifiers=[]
        for turn in raw['dialogue']:
            for tool in turn.get('tool_evidence',[]):
                if tool['name']!='read_catalog':continue
                for entity in tool['result'].get('items',[]):
                    for fact in entity.get('facts',[]):
                        qualifiers.extend(q['id'] for q in fact.get('qualifying_facts',[]) if q['id'].endswith('-source-service-scope'))
        if name.startswith('1594') and '3-s15-q37-source-service-scope' not in qualifiers:
            raise ValueError('Claimed scope condition was not actually read')
        item.update(file=name,sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            grade='可用但可润色',source_qualifiers_read=sorted(set(qualifiers)),
            review=('明确区分私人团的调整方式与当前中文拼团，后者需另行确认；两次独立回放均带着来源条件回答。没有把条件遗漏当成通用服务保证。回复仍偏长，最后“排一个真正走得完的版本”等表达应收敛，不能保证个体体力适应。' if name.startswith('1594') else
                '明确想包团时仍能比较私人团产品，没有因增加来源条件而屏蔽包团。缺价格未编造数值；“节奏完全自己定”等措辞偏满，推荐应保留场地与实际安排限制。'))
        cases.append(item)
    settlements=[json.loads((ROOT/f'private/{b}/settlement.json').read_text('utf8')) for b in (*BATCHES,
        'advisor-offering-20261211','advisor-pacing-20261211','advisor-scoped-faq-trial-20261211')]
    if any(s['unresolved_request_count'] for s in settlements):raise ValueError('Unknown usage')
    total=sum(s['known_cost_cny'] for s in settlements)
    data={'status':'source_fix_candidate_validated_in_samples_not_stage_accepted','deployed':False,
        'decision':'保留服务来源范围修正；不采用上一批咨询技能改写。没有恢复旧报价或切换默认版本。',
        'root_cause':'原英文资料3-s1明示私人团；拆出3-s15的42条FAQ时没有把父级服务背景带到子答案。检索正确命中答案也可能跨团型引用。',
        'implementation':'采用现有qualifier_fact_ids关系，将来源条件与答案一起返回。主模型判断适用性；不按语言推定客户身份，不限制它推荐替代产品，不增加地区工具或关键词分支。',
        'source':'英文澳洲2.0.html，3-s1与3-s15；原答案、价格、权限不变。开发演练审核，不是新增生产批准。',
        'qualified_answers':42,'cases':cases,'independent_cases':2,
        'validation':{'compiled':True,'all_42_public_answers_keep_qualifier':True,'source_context_tests':40,'latest_runtime_full_tests':1110,
            'single_product_preload_audit':json.loads((ROOT/'private/advisor-input-audit-20261211.json').read_text('utf8'))},
        'cost':{'batch_cny':settlements[-1]['known_cost_cny'],'first_50_spent_cny':total,'first_50_remaining_cny':50-total,'unknown_requests':0,'expanded_150_allocated_cny':0},
        'stage_remaining':['基础团型、有效报价与完整介绍包缺口：离线拆分成可审核差异，未获范围决定前不恢复有效旧资料。',
            '日期改口误述仍保留；邀联专用记录并非所有文字邀请都覆盖，不能据无记录判断从未邀请。',
            '40场景及多语言/全部产品/保留集验收、当前候选浏览器和30分钟并发观察尚未完成。',
            '真实客户原话连续演练不等于客户对新回复的实际反应；小样本重复不能换算为全量通过率。']}
    (OUT/'manual-review.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),'utf8')
    target=ROOT/'docs/advisor-source-scope-20261211'
    target.with_suffix('.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),'utf8')
    page='<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>顾问资料范围修正</title><style>body{font:16px/1.7 system-ui;max-width:1050px;margin:32px auto;padding:0 24px;color:#243145;background:#f5f7fa}section{background:white;padding:24px;margin:18px 0;border-radius:12px}pre{white-space:pre-wrap;font:inherit}summary{cursor:pointer;padding:10px}</style><h1>让答案带着适用条件进入模型</h1><p>2026-12-11 · 局部样本验证通过，整阶段未完成、未部署</p>'
    page+='<section><h2>改动与原因</h2><p>'+html.escape(data['root_cause'])+'</p><p>'+html.escape(data['implementation'])+'</p><p>'+html.escape(data['decision'])+'</p></section>'
    for c in cases:
        page+=f'<section><h2>#{c["case"]} · {c["file"]}</h2><p>{html.escape(c["review"])}</p>'
        for t in c['turns']:
            page+='<details><summary>'+html.escape(t['customer'] or '后台评估')+'</summary><pre>'+html.escape(t['reply'] or '[没有回复]')+'</pre></details>'
        page+='</section>'
    page+='<section><h2>阶段边界</h2><ul>'+''.join('<li>'+html.escape(x)+'</li>' for x in data['stage_remaining'])+'</ul>'
    page+=f'<p>42条关联条件编译与公开读取检查通过；40项相关测试通过。最新运行时代码全量1110项通过，本批未改主循环。20条线路单产品上下文均能加载，核心方法实际生效，不能归因于整套上下文未进入模型。</p><p>本批¥{data["cost"]["batch_cny"]:.4f}；首批累计¥{total:.4f}，剩余¥{50-total:.4f}，未知用量0，未扩大其余150元。</p><p><a href="advisor-pacing-20261211.html">未采用的方法实验</a> · <a href="advisor-offering-20261211.html">业务定位</a> · <a href="advisor-quality-plan-20261211.html">总计划</a></p></section></html>'
    target.with_suffix('.html').write_text(page,'utf8')
    coverage_path=ROOT/'docs/advisor-business-coverage-20261211.json'
    coverage=json.loads(coverage_path.read_text('utf8'))
    coverage['latest_evidence']=target.name+'.html'
    coverage['requirements'][5]['latest_review']='42条英文私人团FAQ补回父级服务背景；行动不便样例两次完整回放区分了拼团与私人团，尚未完成所有顾虑场景验收。'
    coverage['requirements'][9]['status']='free_regression_passed_not_deployed'
    coverage_path.write_text(json.dumps(coverage,ensure_ascii=False,indent=2),'utf8')
    plan_path=ROOT/'docs/advisor-quality-plan-20261211.html';plan=plan_path.read_text('utf8')
    marker='<!-- offering-scope-review-20261211 -->'
    if marker not in plan:
        plan=plan.replace('</body></html>',marker+'<section><h2>业务定位、方法反证与来源范围</h2><p>通过现有模式字段补充业务推荐起点；咨询方法改写未证明整体改善，已保留记录且不采用。42条英文西藏FAQ补回私人团来源背景，两次行动顾虑回放及明确包团反例分别记录，未恢复旧价、未部署。</p><p>报告：<a href="advisor-source-scope-20261211.html">资料范围与当前进度</a>。下一步优先把新资料依赖的基础内容整理成可审核差异，不继续用提示词解释缺失事实。</p></section></body></html>')
    plan_path.write_text(plan,'utf8')
    print(json.dumps(data['cost']))


if __name__=='__main__':main()
