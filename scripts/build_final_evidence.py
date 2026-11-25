"""Assemble final receipt only after the full observation and entrance checks finish."""
import json,sqlite3,statistics,math
from pathlib import Path
def load(p):return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def percentile(values,p):
 values=sorted(values)
 return round(values[max(0,math.ceil(len(values)*p)-1)],3) if values else None
host=load('private/all-route-host-evidence.json');observation=load('private/all-route-public-load-final.json');resources=load('private/load-resources.json')
load_host=load('private/load-host-evidence.json')
retirement=load('private/retirement-evidence.json')
assert observation['complete'] and observation['elapsed_seconds']>=1800
assert resources['complete'] and resources['elapsed']>=1800
before=load('private/public-pre-allroutes.json');after=load('private/public-final-allroutes.json');assert before[:4]==after[:4]
old=load('private/pre-allroute-runtime.json');new=load('private/current-deploy-inventory.json')
def fingerprints(data):return {c['Name']:(c['Id'],c['Image'],c['State']['StartedAt']) for c in data['containers']}
assert fingerprints(old)==fingerprints(new)
assert new['runtime']['sha']==host['runtime']['sha']
results=observation['results'];bad=[r for r in results if r.get('failure') or r.get('job',{}).get('status')!='completed']
latencies=[r['wall_seconds'] for r in results if not r.get('failure')]
samples=resources['samples'];cpu=[s['cpu']['busy_percent'] for s in samples if s.get('cpu')];io=[s['cpu']['iowait_percent'] for s in samples if s.get('cpu')]
new_failures=[{'kind':j['kind'],'error':j['error']} for j in host['jobs_since_cutover'] if j['status']=='failed']
load_failures=[{'kind':j['kind'],'error':j['error']} for j in load_host['jobs_since_cutover'] if j['status']=='failed']
with sqlite3.connect('file:private/real-acceptance.db?mode=ro',uri=True) as db:
 budget=json.loads(db.execute("select payload from records where id='model-budget'").fetchone()[0])
actual_upper=budget['reserved_cny']+host['server_budget']['reserved_cny'];assert actual_upper<=50
data={
 '实际运行提交':host['runtime']['sha'],'切换验证时间UTC':host['runtime']['verified_at'],
 '工程验证':{'本地确定性测试':72,'服务器发布前同套测试':'通过','前端类型检查及构建':'通过','浏览器':'桌面及390px移动端、九条线路、逐例复核流程通过'},
 '资料':dict(host['records']),
 '保留范围':{'既有公网入口和引用资源':4,'运行容器ID镜像启动时间保持一致':len(new['containers'])},
 '测试Chatwoot替换':{'移除的专属容器':retirement['removed_containers'],'停用服务':retirement['disabled_service'],
                    '保留卷':retirement['preserved_volumes'],'原目录保留用于回退':retirement['rollback_project'],'备份':retirement['backup']},
 '负载观察':{'验证版本':load_host['runtime']['sha'],'最终补丁边界':'随后仅补评测预算暂停保护；主接待、摘要、工具与前端未变。最终补丁已做72项回归及逐入口复验，未另跑一轮30分钟付费负载。',
              '完成秒数':round(observation['elapsed_seconds'],2),'两个并发演练会话':len(observation['sessions']),'轮次':len(results),
              '未完成接待':len(bad),'请求至完整SSE结果P50秒':percentile(latencies,.5),'P95秒':percentile(latencies,.95),
              '资源样本数':len(samples),'全主机CPU平均百分比':round(statistics.mean(cpu),2),'CPU_P95百分比':percentile(cpu,.95),
              'IO等待平均百分比':round(statistics.mean(io),2),'最低可用内存MiB':round(min(int(s['memory']['MemAvailable'].split()[0]) for s in samples)/1024,1),
              '一分钟系统负载最大值':max(s['load'][0] for s in samples),
              '开始队列':samples[0]['jobs'],'结束队列':samples[-1]['jobs'],
              '范围说明':'中英文简单演练、每会话约45秒一轮，不代表最大吞吐或复杂线路响应速度'},
 '负载观察期间任务失败':load_failures,'最终切换后任务失败':new_failures,'服务进程证据':host['unit_resources'],'OOM日志':host['kernel_oom_since_cutover'],
 '备份':{'路径':'/opt/reception-beta/backups/release-'+host['runtime']['sha'][:8],'数据库哈希':host['backup']['database_sha256'],'恢复文件目录检查':'pg_restore --list通过；初次测试Chatwoot数据库曾隔离还原验证'},
 '预算':{'累计授权':50,'本地上限':budget['limit_cny'],'服务器上限':host['server_budget']['limit_cny'],
         '本地计费及保守预留':round(budget['reserved_cny'],4),'服务器计费及保守预留':round(host['server_budget']['reserved_cny'],4),'合计':round(actual_upper,4)},
 '结论':'技术演练验收通过；业务模型效果仍需审核，未启用真实客户发送' if not bad and not new_failures and not load_failures else '存在未通过项，见失败列表',
 '第一轮未掩盖的失败':'690632c基线30分钟72轮中有2次预算拦截；后台摘要截断，修正后原输入3次通过，再进行本次完整观察',
}
Path('private/all-route-final-evidence.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps({'runtime':host['runtime']['sha'],'turns':len(results),'failed':len(bad),'new_job_failures':len(new_failures),'cost_upper':round(actual_upper,4)}))
