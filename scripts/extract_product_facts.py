"""Offline migration candidates. Exact source spans only; never approves a product."""
import asyncio,json,sys,os,hashlib
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts.rehearsal_environment import environment
from beta.providers import Provider

SYSTEM='''你负责旧资料迁移，不是接待客户。将输入拆成可引用的产品事实片段。
只摘录原文中产品本身的行程、住宿、费用包含、适用条件、限制、权益、服务边界；每段必须逐字连续摘录，保留限制和例外。
排除要求AI如何说话、何时追问、每次索资、发图、转人工、定时、标签等旧流程指令；排除宣传口号、无依据比较、保证完成办理的对客套话。
历史案例不能当成标准行程；标准与可选安排的条件不能删。混合段落可分多段摘录，无法分清就放入needs_review并说明，不做改写或新增事实。
不要根据常识补充酒店每晚顺序、车程、医疗安全或价格年份。不审定真实性，不批准发布。
返回JSON：{"facts":[{"source_id":"输入id","quotes":["原文连续片段"]}],"needs_review":[{"source_id":"输入id","reason":"原因"}]}。每个输入id必须至少出现在一个列表中。'''

async def main():
    environment();profiles=json.loads(os.environ['MODEL_PROFILES']);profiles['flash']['thinking']=os.getenv('BETA_EXTRACT_THINKING','disabled');profiles['flash']['reasoning_effort']='low'
    os.environ['MODEL_PROFILES']=json.dumps(profiles)
    catalog=json.loads(Path('seed/catalog.json').read_text(encoding='utf8'))
    root=Path('private/fact-extraction');root.mkdir(exist_ok=True)
    provider=Provider('flash')
    retry_only=os.getenv('BETA_EXTRACT_FAILED_ONLY')=='true'
    for route in catalog['routes']:
        facts=route['facts']
        for start in range(0,len(facts),6):
            chunk=facts[start:start+6];fingerprint=hashlib.sha256(json.dumps(chunk,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
            path=root/(route['id']+'-'+str(start)+'.json')
            if path.exists() and json.loads(path.read_text(encoding='utf8')).get('source_digest')==fingerprint:continue
            if retry_only and not (root/(path.stem+'-failure.json')).exists():continue
            prompt={'route_id':route['id'],'facts':[{'id':f['id'],'text':f['text']} for f in chunk]}
            response=''
            try:
                async for event in provider.stream(SYSTEM,[{'role':'user','content':json.dumps(prompt,ensure_ascii=False)}],[],8192,180):
                    if event['type']=='text':response+=event['text']
                raw=response.strip()
                if raw.startswith('```'):raw=raw.split('\n',1)[1].rsplit('```',1)[0]
                result=json.loads(raw);sources={f['id']:f['text'] for f in chunk}
                covered=set()
                for f in result['facts']:
                    assert f['source_id'] in sources
                    assert f['quotes'] and all(q.strip() and q in sources[f['source_id']] for q in f['quotes'])
                    covered.add(f['source_id'])
                for f in result['needs_review']:
                    assert f['source_id'] in sources;covered.add(f['source_id'])
                assert covered==set(sources)
                path.write_text(json.dumps({'source_digest':fingerprint,'business_approved':False,'result':result},ensure_ascii=False,indent=2),encoding='utf8')
                print(route['id'],start,'source spans verified; review pending',flush=True)
            except Exception as exc:
                (root/(path.stem+'-failure.json')).write_text(json.dumps({'error':str(exc),'response':response},ensure_ascii=False),encoding='utf8')
                print(route['id'],start,type(exc).__name__,'not imported',flush=True)

if __name__=='__main__':asyncio.run(main())
