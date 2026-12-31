"""Manage this installation's foreground stack. No login items or persistent tasks."""
from pathlib import Path
import contextlib,fcntl,json,os,shutil,signal,socket,subprocess as sp,sys,time,urllib.request as ur
import psutil
HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
RUN=ROOT/'.runtime'
PYTHON=sys.executable
CURRENT=RUN/'live'
STATE=RUN/'service.json'
CONFIG=json.loads((HERE/'profile.json').read_text())
ENGINE=CONFIG['engine_port'];GATE=CONFIG['gateway_port'];WEB=CONFIG['web_port']
ADDRESS=f'http://127.0.0.1:{WEB}'
SESSION=ur.build_opener(ur.ProxyHandler({}))
class ServiceError(Exception):pass
def info(path):
    try:return json.loads(path.read_text())
    except (FileNotFoundError,ValueError,OSError):return {}
def write_state(data):
    tmp=STATE.with_suffix('.new')
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2));tmp.replace(STATE)
def endpoint(port,path='/health'):
    try:
        with SESSION.open('http://127.0.0.1:'+str(port)+path,timeout=1.5) as f:return json.load(f)
    except (OSError,ValueError):return {}
def owned():
    d=info(STATE)
    try:
        proc=psutil.Process(d['supervisor'])
        if proc.is_running() and proc.status()!=psutil.STATUS_ZOMBIE and abs(proc.create_time()-d['birth'])<.05:
            args=proc.cmdline()
            if str(HERE/'service.py') in args and '_serve' in args:return proc
    except (psutil.Error,KeyError,TypeError):pass
    return None
def healthy():
    g=endpoint(GATE);w=endpoint(WEB)
    return bool(g.get('ok') and g.get('service')=='minicpm-local-gateway' and
                g.get('pid')==info(CURRENT/'engine.json').get('pid') and
                w.get('service')=='minicpm-local-web' and w.get('gatewayPort')==GATE)
def check_requirements():
    if not shutil.which('node'):raise ServiceError('找不到 Node.js，见中文说明中的环境恢复。')
    for port in (WEB,GATE,ENGINE):
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
            try:sock.bind(('127.0.0.1',port))
            except OSError as e:raise ServiceError(f'本机端口 {port} 正在使用，未关闭其他服务。') from e
    for f in [ROOT/'bin'/CONFIG['bin']/'llama-omni-server',ROOT/'web/dist/index.html',ROOT/'bin/host.dylib']:
        if not f.is_file():raise ServiceError('缺少文件 '+str(f))
    models=ROOT/'models'
    for file,entry in info(models/'weights.json')['files'].items():
        p=models/file
        if not p.is_file() or p.stat().st_size!=int(entry['size']):raise ServiceError('权重文件缺失或大小异常 '+file)
    sys.path.insert(0,str(ROOT/'benchmarks'))
    from telemetry import sample
    if sample(os.getpid()).get('pressure',4)>=2:raise ServiceError('系统内存压力偏高，暂未加载模型。')
def stop_child(p,deadline):
    if p.poll() is not None:return
    p.terminate()
    try:p.wait(deadline)
    except sp.TimeoutExpired:
        p.kill();p.wait(4)
def supervise():
    os.umask(0o077)
    children=[];exiting=False
    def finish(*_):
        nonlocal exiting
        exiting=True
    signal.signal(signal.SIGINT,finish);signal.signal(signal.SIGTERM,finish)
    def wait_for(ready,timeout):
        stop=time.monotonic()+timeout
        while not exiting and time.monotonic()<stop:
            for name,p in children:
                if p.poll() is not None:raise ServiceError(name+' 已退出，退出码 '+str(p.returncode))
            if ready():return
            time.sleep(.12)
        if exiting:raise SystemExit()
        raise ServiceError('本地服务启动超时')
    def spawn(name,cmd):
        p=sp.Popen([str(x) for x in cmd],cwd=ROOT,stdin=sp.DEVNULL,
                   stdout=sys.stdout,stderr=sp.STDOUT,close_fds=True)
        children.append((name,p));state['processes'][name]=p.pid;write_state(state)
    lock=(RUN/'live.lock').open('a')
    fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
    state={'supervisor':os.getpid(),'birth':psutil.Process().create_time(),'url':ADDRESS,'status':'starting','processes':{}}
    write_state(state)
    CURRENT.mkdir(exist_ok=True,mode=0o700)
    try:
        (CURRENT/'ready').unlink(missing_ok=True)
        cmd=[PYTHON,'-u',HERE/'engine.py','--out',CURRENT,'--bin',ROOT/'bin'/CONFIG['bin'],
             '--mode',CONFIG['mode'],'--profile',CONFIG['profile'],'--swiglu',CONFIG['swiglu'],
             '--threads',CONFIG['threads'],'--port',ENGINE,'--timeout',0]
        for key,value in CONFIG['settings'].items():cmd.extend(['--set',f'{key}={value}'])
        spawn('engine',cmd)
        wait_for(lambda:(CURRENT/'ready').exists() and endpoint(ENGINE).get('engine')=='comni',160)
        spawn('bridge',[PYTHON,'-u',HERE/'gateway.py','--run',CURRENT,'--port',GATE,'--web-port',WEB])
        wait_for(lambda:endpoint(GATE).get('ok'),12)
        spawn('web',[shutil.which('node'),ROOT/'web/serve.mjs',WEB,GATE])
        wait_for(healthy,12)
        state.update(status='running',ready_ts=time.time());write_state(state)
        print('服务就绪',ADDRESS,flush=True)
        while not exiting:
            if any(p.poll() is not None for _,p in children):
                raise ServiceError('子进程已退出，正在释放其余本地资源。')
            time.sleep(.4)
    finally:
        for name,child in reversed(children):stop_child(child,18 if name=='engine' else 7)
        (CURRENT/'ready').unlink(missing_ok=True)
        # Only remove artifacts in this application's private session directory.
        tmp=CURRENT/'tmp'
        if tmp.is_dir() and not tmp.is_symlink():shutil.rmtree(tmp)
        state.update(status='stopped',stopped_ts=time.time());write_state(state)
def start():
    p=owned()
    if p:
        if healthy():print('服务已在运行',ADDRESS);return
        raise ServiceError('已有本地进程，尚未就绪。可运行状态脚本检查。')
    check_requirements()
    logfile=RUN/'service.log'
    env={k:v for k,v in os.environ.items() if not k.startswith(('OMNI_','LLAMA_','GGML_','DYLD_'))}
    env.update(PYTHONUNBUFFERED='1',PYTHONDONTWRITEBYTECODE='1',NO_PROXY='localhost,127.0.0.1',no_proxy='localhost,127.0.0.1')
    with logfile.open('wb') as log:
        p=sp.Popen([PYTHON,'-u',HERE/'service.py','_serve'],cwd=ROOT,stdin=sp.DEVNULL,
            stdout=log,stderr=sp.STDOUT,start_new_session=True,env=env)
    print('正在加载本地模型和语音模块…',flush=True)
    end=time.monotonic()+190
    while time.monotonic()<end:
        if p.poll() is not None:raise ServiceError('启动失败。'+logfile.read_text(errors='replace')[-520:])
        if info(STATE).get('status')=='running' and info(STATE).get('supervisor')==p.pid and healthy():
            print('服务就绪',ADDRESS);return
        time.sleep(.25)
    stop_child(p,22);raise ServiceError('启动超时，请检查 .runtime/service.log。')
def stop():
    p=owned()
    if not p:print('此目录的服务未运行。');return
    p.terminate()
    try:p.wait(38)
    except psutil.TimeoutExpired:raise ServiceError('等待停止超时，请检查 .runtime/service.log。')
    if owned() or (CURRENT/'ready').exists():raise ServiceError('停止状态尚未确认。')
    print('已停止本目录的服务，模型内存已释放。')
def main():
    RUN.mkdir(exist_ok=True,mode=0o700)
    if len(sys.argv)!=2:raise ServiceError('需指定 start、stop、status 或 restart')
    cmd=sys.argv[1]
    if cmd=='_serve':return supervise()
    with (RUN/'control.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if cmd=='start':start()
        elif cmd=='stop':stop()
        elif cmd=='restart':stop();start()
        elif cmd=='status':
            if owned() and healthy():
                print(ADDRESS);print(json.dumps(endpoint(GATE,'/metrics'),indent=2,ensure_ascii=False))
            else:print('当前服务未就绪。');raise SystemExit(3)
        else:raise ServiceError('未知命令。')
if __name__=='__main__':
    try:main()
    except ServiceError as e:print(str(e),file=sys.stderr);sys.exit(1)
