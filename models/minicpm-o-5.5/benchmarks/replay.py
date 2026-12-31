"""End-to-end O5 tests with a real-time media clock. No proxy and no compression on the wire."""
import argparse,asyncio,datetime,gzip,hashlib,json,sys,time,traceback
from pathlib import Path
import numpy as np
import soundfile as sf
import websockets
from casebook import ROOT,F,prepare,execute,jstr,read,SETS
from telemetry import Monitor
clock=time.monotonic
def dump(p,d):
    p.write_text(json.dumps(d,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
def save_events(path,events):
    with gzip.open(path,'wt',encoding='utf8',compresslevel=2) as f:
        for e in events:f.write(jstr(e)+'\n')
async def exercise(info,intro,frames,world,url,events,runtime):
    async with websockets.connect(url,proxy=None,max_size=40<<20,ping_interval=None,
                                  close_timeout=5,open_timeout=12,compression=None) as ws:
        async def send(d):
            text=jstr(d)
            events.append([clock(),'>',d])
            await ws.send(text)
        playback=None;completed=set();closing=False;tasks=[];last=None
        async def interrupt(t):
            await asyncio.sleep(max(0,t-clock()))
            await send({'type':'input.interrupt'})
        async def drive():
            nonlocal closing
            t=clock()
            runtime['t0']=t
            if info.get('interrupt_s') is not None:
                tasks.append(asyncio.create_task(interrupt(t+info['interrupt_s'])))
            for i,d in enumerate(frames):
                await asyncio.sleep(max(0,t+i-clock()))
                await send(d)
            if info['mode']=='turn':return
            limit=clock()+12
            while len(completed)<len(frames) and clock()<limit:await asyncio.sleep(.025)
            # Let late vocoder callbacks finish without inventing input frames.
            await asyncio.sleep(1.05)
            while last and clock()-last<.55 and clock()<limit:await asyncio.sleep(.08)
            closing=True
            await send({'type':'session.close'})
        await send(intro)
        try:
            async for raw in ws:
                received=clock();d=json.loads(raw)
                events.append([received,'<',d]);t=d.get('type');i=d.get('unit_index',0)
                if t=='session.created':
                    if playback:raise RuntimeError('duplicate created')
                    playback=asyncio.create_task(drive());tasks.append(playback)
                if t=='response.tool_call.done':
                    started=clock()
                    text,res=execute(d.get('call',{}),i,world)
                    runtime['tools'].append({'ts':received,'unit':i,'id':d['tool_call_id'],'call':d['call'],
                        'local_ms':1000*(clock()-started),'result':res,'content':text})
                    await send({'type':'input.tool_result','tool_call_id':d['tool_call_id'],'content':text})
                if t=='response.unit.committed' or (t=='response.output.delta' and d.get('kind')=='listen') or t=='response.done':
                    completed.add(i)
                if d.get('audio'):last=received
                if t=='response.done' and info['mode']=='turn' and not closing:
                    closing=True;await send({'type':'session.close'})
                if t=='session.closed':
                    runtime['reason']=d.get('reason')
                    if not closing or d.get('reason')!='client_closed':
                        raise RuntimeError('session terminated: '+str(d)[:500])
                    break
            if 'reason' not in runtime:raise RuntimeError('no session.closed from engine')
        finally:
            for task in tasks:
                if not task.done():task.cancel()
            for outcome in await asyncio.gather(*tasks,return_exceptions=True):
                if isinstance(outcome,Exception):raise outcome
async def run_case(a,cfg,key,directory):
    info,intro,frames,world=prepare(key)
    path=a.out/directory
    path.mkdir(parents=True,exist_ok=False)
    url='ws://127.0.0.1:'+str(a.port)+('/backend' if a.direct else '/v1/realtime?model=MiniCPM-o-5.5&mode='+info['mode'])
    log=a.run/'engine.log'
    start=log.stat().st_size
    runtime={'url':url,'started_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'ts':time.time(),'mono':clock(),'tools':[],'engine_log_offset':start,'repeat':directory}
    events=[];failure=None
    print(runtime['started_utc'][11:19],directory,'start',flush=True)
    try:
        with Monitor(int(cfg['pid']),path/'host.csv',hz=10) as mon:
            await asyncio.wait_for(exercise(info,intro,frames,world,url,events,runtime),timeout=info['frames']+100)
    except Exception as e:
        failure=e;runtime['error']=repr(e)
        (path/'error.txt').write_text(traceback.format_exc())
    finally:
        runtime['end']=clock()
        await asyncio.sleep(.28)
        runtime['resources']=mon.summary()
        with log.open('rb') as f:
            f.seek(start);data=f.read()
        (path/'native.log').write_bytes(data)
        dump(path/'meta.json',{'case':info,'run':runtime})
        save_events(path/'wire.jsonl.gz',events)
    if not a.defer:
        from scoring import score
        r=score(path)
        print(directory, jstr({k:r.get(k) for k in ['ok','decision_p95_ms','commit_p95_ms','first_audio_ms','tts_rtf','missing','fc_matched','think_tokens']}),
              str(r.get('answer'))[:95],flush=True)
    if failure:
        print(directory,repr(failure)[:240],flush=True)
        if not a.keep_going:raise failure
async def main(a):
    cfg=read(a.run/'engine.json')
    if (a.run/'ready').read_text().strip()!=str(cfg['pid']):raise RuntimeError('wrong PID or service not ready')
    if not cfg['env'].get('OMNI_BENCH_IDS') and not a.allow_live:raise RuntimeError('activate --trace for collecting model IDs')
    if a.direct:a.port=cfg['port']
    a.out.mkdir(exist_ok=True,parents=True)
    cases=a.cases or SETS[a.suite]
    manifest={'launch':cfg,'cases':cases,'repeats':a.repeats,'direct':a.direct,'port':a.port,
              'script_hashes':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(Path(__file__).parent.glob('*.py'))}}
    dump(a.out/'manifest.json',manifest)
    for i in range(1,a.repeats+1):
        for key in (cases[::-1] if a.reverse and i%2==0 else cases):
            await run_case(a,cfg,key,(str(i).zfill(2)+'-'+key) if a.repeats>1 else key)
    if not a.defer:
        from scoring import gather
        gather(a.out)
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--run',required=True,type=Path,help='directory containing engine.json')
    p.add_argument('--out',required=True,type=Path)
    p.add_argument('--suite',choices=SETS,default='all')
    p.add_argument('--cases',nargs='+')
    p.add_argument('--repeats',type=int,default=1)
    p.add_argument('--reverse',action='store_true')
    p.add_argument('--port',type=int,default=8066)
    p.add_argument('--direct',action='store_true')
    p.add_argument('--defer',action='store_true')
    p.add_argument('--allow-live',action='store_true')
    p.add_argument('--keep-going',action='store_true')
    asyncio.run(main(p.parse_args()))
