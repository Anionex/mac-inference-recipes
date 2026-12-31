"""Launch one isolated local MiniCPM-o engine with an explicit, auditable profile."""
import threading,datetime,re,os,sys,time,json,subprocess as sp, argparse, signal, socket, urllib.request as ur
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'benchmarks'))
from guard import memory,stop
OFFICIAL={'OMNI_SLICE_CAP':9,'OMNI_TTS_RETRY_FIRST':1,'OMNI_O5_WINDOW_MODE':'capacity','OMNI_O5_EAGER_PCM':1,'OMNI_O5_AUDIO_GRACE_MS':120,'OMNI_O5_REQUIRE_PROMPT_CACHE':1,'LLAMA_MOE_NO_OWN_ALLOC':1}
PROFILES={'mapped':([],{}),'mapped-fa':(['-fa','on'],{}),'mapped-nofa':(['-fa','off'],{})}
ROUND1={'OMNI_RAM_MEDIA':1,'OMNI_EXACT_VISION':1,'OMNI_TEXT_STREAM':1,'OMNI_INLINE_FC':1}
PROFILES.update(round1=([],ROUND1))
def live_log(pipe, path):
    """Only expose numerical performance in interactive mode. No user media or speech."""
    with path.open("wb",buffering=0) as out:
        for raw in pipe:
            marker=max(raw.find(b"[model_perf]"),raw.find(b"[model_submit]"))
            if marker < 0:continue
            if out.tell()>=2<<20:
                out.truncate(0);out.seek(0)
            m=re.match(rb"\[model_(?:perf|submit)\] ctx=\d+ tokens=\d+ (?:batches=\d+ max_batch=\d+ us=\d+ end_us|outputs=\d+ start_us)=\d+",raw[marker:])
            if m:out.write(m[0]+b"\n")
def get_args():
    a=argparse.ArgumentParser()
    a.add_argument('--profile',choices=PROFILES,default='mapped')
    a.add_argument('--bin',type=Path,default=ROOT/'bin'/'baseline')
    a.add_argument('--model',type=Path,default=ROOT/'models'/'MiniCPM-o-5_5-Q4_K_M.gguf')
    a.add_argument('--out',type=Path,required=True)
    a.add_argument('--port',type=int,default=19095)
    a.add_argument('--mode',choices=['plain','fc','turn'],default='plain')
    a.add_argument('--trace',action='store_true')
    a.add_argument('--swiglu',choices=['off','decode','1'],default='off')
    a.add_argument('--set',dest='settings',action='append',default=[])
    a.add_argument('--timeout',type=int,default=3600)
    a.add_argument('--threads',type=int,default=4)
    a.add_argument('--extra',nargs=argparse.REMAINDER,default=[])
    return a.parse_args()
def main():
    from slot import acquire
    session_lock=acquire("llama-omni-server")
    a=get_args();a.out=a.out.absolute();a.bin=a.bin.absolute();a.model=a.model.absolute()
    a.out.mkdir(parents=True,exist_ok=True); (a.out/'tmp').mkdir(exist_ok=True,mode=0o700)
    env={k:v for k,v in os.environ.items() if not k.startswith(('GGML_','OMNI_','LLAMA_','DYLD_'))}
    flags,extra=PROFILES[a.profile]
    opts={**OFFICIAL,**extra,'OMNI_UNIT_PERF':1}
    if a.swiglu!='off':opts['GGML_METAL_OMNI_SWIGLU']=a.swiglu
    for entry in a.settings:
        name,value=entry.split('=',1)
        if not name.startswith(('OMNI_','GGML_','LLAMA_')):raise ValueError(name)
        opts[name]=value
    if a.trace:opts.update({'OMNI_SPEECH_BENCH':1,'OMNI_FC_TRACE':1,'OMNI_BENCH_IDS':1,'LLAMA_OMNI_MEM_TRACE':1})
    env.update({k:str(v) for k,v in opts.items()})
    env.update(DYLD_LIBRARY_PATH=str(a.bin),TMPDIR=str(a.out/'tmp'))
    cmd=[str(a.bin/'llama-omni-server'),'-m',str(a.model),*flags,'-ngl','99','-c','16384','-b','2048','-ub','512','-t',str(a.threads),'--seed','123','--host','127.0.0.1','--port',str(a.port),*a.extra]
    init=dict(media_type=2,duplex_mode=a.mode!='turn',use_tts=True,fc_mode=a.mode=='fc',vision_backend='metal',vision_coreml_model_path='',output_dir=str(a.out/'tmp'/'omni'))
    with socket.socket() as s:
        if not s.connect_ex(('127.0.0.1',a.port)):raise RuntimeError(f'port in use: {a.port}')
    before=time.monotonic()
    level,swap=memory()
    if level>=4:raise RuntimeError('memory pressure already critical')
    p=sp.Popen(cmd,cwd=ROOT/'src'/'omni',env=env,stdout=open(a.out/'engine.log','wb') if a.timeout else sp.PIPE,stderr=sp.STDOUT,start_new_session=True)
    if not a.timeout:
        threading.Thread(target=live_log,args=(p.stdout,a.out/'engine.log'),daemon=True).start()
    from telemetry import Monitor,sample
    monitor=Monitor(p.pid,a.out/'host.csv',hz=10 if a.timeout else 1)
    if a.timeout:monitor.__enter__()
    cfg={'ts':time.time(),'cmd':cmd,'env':opts,'init':init,'profile':a.profile,'pid':p.pid,'supervisor':os.getpid(),'port':a.port,'backend':'7908efa44f05ed5c2619e0386f8d86e3f8bfccb4'}
    def save(): (a.out/'engine.json').write_text(json.dumps(cfg,indent=2))
    def term(*_):raise SystemExit(0)
    signal.signal(signal.SIGTERM,term);signal.signal(signal.SIGINT,term)
    def request(url,data=None,timeout=1):
        req=ur.Request('http://127.0.0.1:'+str(a.port)+url,data=None if data is None else json.dumps(data).encode(),headers={'Content-Type':'application/json'})
        with ur.build_opener(ur.ProxyHandler({})).open(req,timeout=timeout) as r:return json.load(r)
    ready=a.out/'ready'
    try:
        ready.unlink(missing_ok=True); save()
        for _ in range(300):
            if p.poll()!=None:raise RuntimeError(f'engine exited {p.returncode}')
            try:
                if request('/health').get('engine')=='comni':break
            except OSError:time.sleep(.1)
        else:raise TimeoutError('health')
        from concurrent.futures import ThreadPoolExecutor
        executor=ThreadPoolExecutor(max_workers=1)
        future=executor.submit(request,'/v1/stream/omni_init',init,300)
        warn=None
        with (a.out/'pressure.jsonl').open('w') as log:
            while p.poll() is None:
                now=time.monotonic()
                snapshot=sample(p.pid)
                if snapshot:level,s=int(snapshot['pressure']),snapshot['swap_mib']
                else:level,s=memory()
                if level>=2:warn=warn or now
                else:warn=None
                duration=now-warn if warn else 0
                rec={'ts':time.time(),'mono':now,'pressure':level,'warning_s':duration,'swap_mib':s,'delta_mib':round(s-swap,2)}
                if not a.timeout and log.tell()>512*1024:log.seek(0);log.truncate()
                log.write(json.dumps(rec)+'\n');log.flush()
                if level>=4 or (duration>=5 and s-swap>768) or duration>60:sys.exit('memory pressure, stopping our engine')
                if a.timeout and now-before>a.timeout:sys.exit('end of assigned run')
                if future and future.done():
                    response=future.result()
                    if response.get('success')!=True:raise RuntimeError(response)
                    cfg.update(init_seconds=round(now-before,3),response=response)
                    save();ready.write_text(str(p.pid));print('READY',p.pid,cfg['init_seconds'],flush=True);future=None
                time.sleep(.35 if future else 1.0)
        raise RuntimeError(f'engine exited {p.returncode}')
    finally:
        ready.unlink(missing_ok=True);stop(p)
        if a.timeout:monitor.__exit__()
        (a.out/'resources.json').write_text(json.dumps(monitor.summary(),indent=2))
        print('stopped',p.pid,p.returncode,flush=True)
if __name__=='__main__':main()
