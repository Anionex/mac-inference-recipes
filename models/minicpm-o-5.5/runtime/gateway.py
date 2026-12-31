"""Loopback bridge from the OpenBMB demo to the native O5 websocket."""
import argparse,asyncio,json,os,re,sys,time
from collections import deque
from pathlib import Path
from aiohttp import web, ClientSession, WSMsgType, ClientError, ClientTimeout
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'benchmarks'))
from telemetry import sample
MODEL="MiniCPM-o-5.5"
MAX=40*1024*1024
def compact(d):
    return json.dumps(d,ensure_ascii=False,separators=(',',':'))
class Live:
    def __init__(self,run):
        self.run=run
        self.cfg=json.loads((run/'engine.json').read_text())
        self.addr='http://127.0.0.1:'+str(int(self.cfg['port']))
        self.pid=int(self.cfg['pid'])
        self.client=None;self.occupied=False
        self.reset()
        self.kernels={'prefill':deque(maxlen=16),'decode':deque(maxlen=96)}
    def reset(self):
        self.sent={};self.completed=set();self.nsent=0
        self.data={'frame_ms':None,'frames':0,'context_used':None,'context_size':16384,
                   'status':'idle','mode':None,'fc':False,'prefill_tps':None,'decode_tps':None}
    async def runstats(self):
        # Native perf is measured only at existing synchronization points.
        # Group the runs of single-token submissions independently of prefill.
        rx=re.compile(rb'\[model_(perf|submit)\] ctx=(\d+) tokens=(\d+) (?:batches=(\d+) max_batch=(\d+) us=(\d+) end_us|outputs=\d+ start_us)=(\d+)')
        submit=None
        path=self.run/'engine.log';position=0;partial=b'';inode=None
        while True:
            try:
                with path.open('rb') as f:
                    stat=os.fstat(f.fileno())
                    if stat.st_ino!=inode or stat.st_size<position:
                        position=0;partial=b'';inode=stat.st_ino
                    f.seek(position)
                    data=partial+f.read(2<<20);position=f.tell()
                    if data:
                        data,sep,partial=data.rpartition(b'\n')
                        if len(partial)>65536:partial=b''
                        for kind,ctx,toks,nb,bm,us,stamp in rx.findall(data):
                            if ctx!=b'16384':continue
                            if kind==b'submit':
                                if int(toks)>1:submit=(int(toks),int(stamp))
                                continue
                            n,b,m,t=map(int,(toks,nb,bm,us))
                            if m>1 and submit:
                                n,t=submit[0],int(stamp)-submit[1];submit=None
                            elif m>1 and b!=1:continue
                            # Exclude warmup, idle-spanning and empty sync events.
                            if b<1 or t<100 or (m==1 and t>250000*b):continue
                            k='prefill' if m>1 else 'decode'
                            self.kernels[k].append((n,t))
                        for k,q in self.kernels.items():
                            if q:self.data[k+'_tps']=round(1e6*sum(n for n,t in q)/sum(t for n,t in q),2)
            except FileNotFoundError:pass
            await asyncio.sleep(.25)
    def outgoing(self,d):
        if d['type']=='input.append':
            self.sent[self.nsent]=time.monotonic();self.nsent+=1
            self.sent.pop(self.nsent-128,None);self.completed.discard(self.nsent-128)
    def incoming(self,d):
        t=d.get('type');i=d.get('unit_index',self.nsent-1)
        if t=='session.created':self.data['status']='active'
        if t=='session.closed':self.data['status']='idle'
        m=d.get('metrics') or d
        if m.get('kv_cache_length') is not None:self.data['context_used']=m['kv_cache_length']
        if t in ('response.unit.committed','response.done') or (t=='response.output.delta' and d.get('kind')=='listen'):
            if i in self.sent and i not in self.completed:
                self.data['frame_ms']=round(1000*(time.monotonic()-self.sent[i]),2)
                self.data['frames']+=1;self.completed.add(i)
    async def metrics(self,req):
        h=sample(self.pid)
        ok=h and (self.run/'ready').exists()
        value=dict(self.data)
        if not ok:value['status']='offline'
        value.update(model=MODEL,engine='llama.cpp-omni / Metal',gpu_percent=h.get('gpu') if h.get('gpu',-1)>=0 else None,
            memory_gib=round(h['rss']/2**30,2) if h else None,physical_gib=round(h['phys']/2**30,2) if h else None,
            memory_pressure=h.get('pressure'),thermal_state=h.get('thermal'))
        return web.json_response(value,status=200 if ok else 503,headers={'Cache-Control':'no-store'})
    async def health(self,req):
        try:
            async with self.client.get(self.addr+'/health',timeout=ClientTimeout(total=2)) as r:
                ok=(await r.json()).get('engine')=='comni' and (self.run/'ready').is_file()
        except (OSError,ClientError,TimeoutError):ok=False
        return web.json_response({'ok':ok,'service':'minicpm-local-gateway','busy':self.occupied,'pid':self.pid},status=200 if ok else 503)
    async def models(self,req):
        return web.json_response({'object':'list','data':[{'id':MODEL,'object':'model','owned_by':'OpenBMB','local':True}]})
    async def websocket(self,req):
        mode=req.query.get('mode','omni')
        if mode not in ('audio','omni','turn'):raise web.HTTPBadRequest()
        sock=web.WebSocketResponse(max_msg_size=MAX,compress=False,heartbeat=30)
        await sock.prepare(req)
        async def reject(reason):
            if not sock.closed:
                await sock.send_json({'type':'session.closed','reason':reason})
                await sock.close()
            return sock
        if self.occupied:return await reject('session_busy')
        self.occupied=True;self.reset()
        for q in self.kernels.values():q.clear()
        self.data.update(mode=mode,status='connecting')
        tasks=[]
        try:
            raw=await sock.receive(timeout=30)
            if raw.type!=WSMsgType.TEXT:return await reject('missing_session_init')
            init=json.loads(raw.data)
            if init.get('type')!='session.init' or not isinstance(init.get('payload'),dict):
                return await reject('missing_session_init')
            payload=init['payload']
            if mode=='turn':payload.update(mode='turn_based',fc_duplex=False,use_tts=True)
            else:
                payload.update(mode='full_duplex',input_mode=mode,use_tts=True)
                if payload.get('fc_duplex'):payload['generate_audio']=True
            self.data['fc']=bool(payload.get('fc_duplex'))
            async with self.client.ws_connect(self.addr+'/backend',max_msg_size=MAX,compress=0) as native:
                await native.send_str(compact(init))
                async def from_web():
                    async for ev in sock:
                        if ev.type!=WSMsgType.TEXT:break
                        msg=json.loads(ev.data)
                        if msg.get('type') not in ('input.append','input.tool_result','input.standalone_event',
                                'input.tool_result.delta','input.tool_result.done','input.interrupt','session.close'):
                            raise ValueError('unknown client event')
                        self.outgoing(msg)
                        await native.send_str(ev.data)
                        if msg['type']=='session.close':
                            await asyncio.wait_for(terminal.wait(),timeout=15)
                            return
                async def to_web():
                    async for ev in native:
                        if ev.type!=WSMsgType.TEXT:break
                        msg=json.loads(ev.data)
                        self.incoming(msg)
                        await sock.send_str(ev.data)
                        if msg.get('type')=='session.closed':
                            terminal.set()
                            break
                terminal=asyncio.Event()
                tasks=[asyncio.create_task(from_web()),asyncio.create_task(to_web())]
                try:
                    done,_=await asyncio.wait(tasks,return_when=asyncio.FIRST_COMPLETED)
                    for x in done:x.result()
                    if not terminal.is_set() and not sock.closed:
                        await reject('engine_disconnected')
                finally:
                    for task in tasks:task.cancel()
                    await asyncio.gather(*tasks,return_exceptions=True)
        except (ValueError,TypeError,KeyError):return await reject('invalid_input')
        except (ClientError,OSError,TimeoutError):return await reject('engine_unavailable')
        finally:
            self.occupied=False;self.data['status']='idle'
            await sock.close()
        return sock
    async def lifespan(self,app):
        async with ClientSession(trust_env=False, timeout=ClientTimeout(total=None,sock_connect=4)) as c:
            self.client=c
            monitor=asyncio.create_task(self.runstats())
            try:yield
            finally:
                monitor.cancel()
                await asyncio.gather(monitor,return_exceptions=True)
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--run',type=Path,required=True)
    parser.add_argument('--port',type=int,default=8066)
    parser.add_argument('--web-port',type=int,default=9529)
    a=parser.parse_args();state=Live(a.run.resolve())
    allowed={f'{host}:{a.port}' for host in ['localhost','127.0.0.1']}
    origins={f'http://{host}:{port}' for host in ['localhost','127.0.0.1'] for port in [a.port,a.web_port]}
    @web.middleware
    async def local(req,handler):
        if req.host not in allowed or ('Origin' in req.headers and req.headers['Origin'] not in origins):
            raise web.HTTPForbidden()
        return await handler(req)
    app=web.Application(middlewares=[local])
    app.cleanup_ctx.append(state.lifespan)
    for path,action in [('health',state.health),('metrics',state.metrics),('v1/models',state.models),('v1/realtime',state.websocket)]:
        app.router.add_get('/'+path,action)
    web.run_app(app,host='127.0.0.1',port=a.port,access_log=None,shutdown_timeout=4)
if __name__=='__main__':main()
