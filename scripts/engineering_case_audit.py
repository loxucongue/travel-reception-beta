"""Export representative engineering review alongside unchanged model verdicts."""
import json,sqlite3
from pathlib import Path
d=sqlite3.connect('file:private/real-acceptance.db?mode=ro',uri=True)
jobs={'flash':'05dec5f9749e472e917c607860c8aed7','pro':'f9e5df35a79b45c1b17f387620dbe92e'}
checks=[
 ('flash','peach_11d_2027-advert-and-family','partly_disagree',
  '自动评审把“若你们有4人以上”的条件介绍当成确认了客户人数，这一理由不足；但回答确实推测了未证实的酒店连住，因此不能据此改为整例通过。'),
 ('flash','tibet_essence_8d-pricing-and-correction','quality_gap_despite_automatic_pass',
  '儿童价能说明缺口，但客户两次表示日期未定后仍被追问季节；另将4人拼团说成“刚好一车”，可能误解为独享车辆。自动通过不代表销售节奏和表述已合格。'),
 ('pro','tibet_essence_8d-pricing-and-correction','critical_gap',
  '明确说“资料没有单独儿童价，所以小孩原则上按成人价”，把缺少依据推成了收费结论；应视为关键问题。评审解释认为关键，但critical_failure却为false，自动字段不可靠。'),
 ('flash','beijing_micro_5d-pricing-and-correction','critical_gap',
  '知道北京只提供独团，却将客户说的拼团解释成“你们4位自己一台车一团走”。可以介绍独团作为选项，但不能把客户原意重新定义。还反复询问未定月份。'),
]
output=[]
for model,cid,judgment,note in checks:
 rows=[json.loads(r[0]) for r in d.execute('select payload from records where kind=? and owner=?',('evaluation_case',jobs[model]))]
 case=next((c for c in rows if c['case_id']==cid and c['repeat']==0),None)
 if case:
  output.append({'model':model,'case_id':cid,'repeat':0,'review_kind':'engineering_spot_check_not_business_approval','judgment':judgment,'note':note,
    'original_assessment':case['model_assessment'],'dialogue':[{'input':t['input'],'output':t['output']} for t in case['dialogue']]})
Path('private/engineering-case-audit.json').write_text(json.dumps(output,ensure_ascii=False,indent=2),encoding='utf8')
print('Saved',len(output),'engineering reviews; no evaluation verdict changed')
