"""Thirty-minute real-model rehearsal, two conversations; never customer channels."""
import asyncio,json,time,os
from pathlib import Path
import httpx

async def main():
    access=json.loads(Path('private/beta-access.json').read_text(encoding='utf8'))
    base=access['url'].rstrip('/');results=[];started=time.monotonic();deadline=started+1800
    release_id=os.getenv('BETA_LOAD_RELEASE','paid-rehearsal-20261125')
    output=Path(os.getenv('BETA_LOAD_OUTPUT','private/public-load.json'))
    async with httpx.AsyncClient(timeout=220,headers={'Origin':'https://www.travlegu.com'}) as client:
        r=await client.post(base+'/api/login',json={'username':access['username'],'password':access['password']});r.raise_for_status()
        sessions=[]
        for mode in ['zh_sales','en_consultative']:
            r=await client.post(base+'/api/sessions',json={'release_id':release_id,'mode':mode});r.raise_for_status();sessions.append(r.json()['id'])
        async def conversation(index):
            turns=(['我们两位想了解北京5天。先简单说一下。','早餐包含吗？只回答这一个问题。','机票是另买吗？','先不加联系方式，在这里聊就好。','我们日期还没有定。','酒店是哪家？','谢谢，我先看看。'] if index==0 else
                ['Two adults interested in Beijing. Please give a short overview.','Is breakfast included? One sentence please.','Are flights included?','Please keep the conversation here.','Our dates are undecided.','Which hotel is listed?','Thanks, we will think about it.'])
            count=0
            while time.monotonic()<deadline-180:
                begin=time.monotonic()
                try:
                    response=await client.post(base+f'/api/sessions/{sessions[index]}/messages',json={'content':turns[count%len(turns)],'request_id':f'load-{index}-{count}'})
                    response.raise_for_status();jid=response.json()['job_id'];final=None
                    async with client.stream('GET',base+f'/api/jobs/{jid}/stream') as stream:
                        stream.raise_for_status()
                        async for line in stream.aiter_lines():
                            if line.startswith('data:'):final=json.loads(line[5:])
                    results.append({'session':index,'turn':count,'wall_seconds':time.monotonic()-begin,'job':final})
                except Exception as exc:
                    results.append({'session':index,'turn':count,'failure':type(exc).__name__+': '+str(exc)[:100]})
                count+=1
                output.write_text(json.dumps({'release_id':release_id,'started_unix':time.time()-(time.monotonic()-started),'elapsed_seconds':time.monotonic()-started,'results':results,'complete':False},ensure_ascii=False,indent=2),encoding='utf8')
                await asyncio.sleep(max(0,45-(time.monotonic()-begin)))
        await asyncio.gather(conversation(0),conversation(1))
        while time.monotonic()<deadline:await asyncio.sleep(min(30,deadline-time.monotonic()))
        output.write_text(json.dumps({'release_id':release_id,'elapsed_seconds':time.monotonic()-started,'results':results,'complete':True,'sessions':sessions},ensure_ascii=False,indent=2),encoding='utf8')
        print('Load observation completed',len(results),'turns',flush=True)

if __name__=='__main__':asyncio.run(main())
