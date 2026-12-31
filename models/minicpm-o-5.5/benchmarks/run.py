"""Run the pinned engine and loopback gateway for this replay, then release both."""
import argparse, json, os, signal, socket, subprocess as sp, sys, time
from datetime import datetime,timezone
from pathlib import Path
from urllib.request import build_opener, ProxyHandler
from aggregate import aggregate
from casebook import SETS
from guard import memory

ROOT=Path(__file__).resolve().parents[1]
PY=sys.executable
parser=argparse.ArgumentParser()
parser.add_argument('--suite',choices=SETS,default='smoke')
parser.add_argument('--engine-port',type=int,default=19095)
parser.add_argument('--gateway-port',type=int,default=8066)
args=parser.parse_args()
def cleanup(p):
    if p.poll() is None:
        p.terminate()
        try:p.wait(timeout=20)
        except sp.TimeoutExpired:
            p.kill()
            p.wait(timeout=5)

def run():
    os.umask(0o077)
    os.chdir(ROOT)
    out=ROOT/'benchmarks/runs'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    out.mkdir(parents=True)
    print('Results:',out,flush=True)
    if memory()[0]!=1:raise SystemExit('Wait for normal memory pressure.')
    for port in (args.engine_port,args.gateway_port):
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
            sock.bind(('127.0.0.1',port))
    children=[]
    opener=build_opener(ProxyHandler({}))
    def launch(name,*cmd):
        with (out/(name+'.log')).open('wb') as log:
            children.append(sp.Popen([PY,'-u','runtime/'+name+'.py',*map(str,cmd)],stdout=log,stderr=sp.STDOUT))
    def wait_until(check,timeout):
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            if any(p.poll()!=None for p in children):raise RuntimeError(f'See logs in {out}')
            if check():return
            time.sleep(.2)
        raise TimeoutError('Service startup')
    def ready():
        try:
            with opener.open(f'http://127.0.0.1:{args.gateway_port}/health',timeout=2) as r:
                data=json.load(r)
                return data['ok'] and data['pid']==int((out/'ready').read_text())
        except OSError:return False
    try:
        launch('engine','--mode','fc','--trace','--bin',ROOT/'bin/baseline','--out',out,'--port',args.engine_port,'--timeout',1800)
        wait_until(lambda:(out/'ready').exists(),330)
        launch('gateway','--run',out,'--port',args.gateway_port)
        wait_until(ready,12)
        suite=out/'suite'
        sp.run([PY,'benchmarks/replay.py','--run',str(out),'--out',str(suite),'--port',str(args.gateway_port),'--suite',args.suite],check=True,timeout=1350)
        results=aggregate(suite)
        if len(list(suite.glob('*/summary.json')))!=len(SETS[args.suite]) or not all(
                r['all_ok'] and r['all_timing_valid'] and r['missing']==0 for r in results.values()):
            raise RuntimeError('Incomplete run. Inspect summary.csv.')
        print('Timing valid. Check semantic_check and the answers in',suite/'summary.csv')
    finally:
        for proc in reversed(children):cleanup(proc)
if __name__=='__main__':
    signal.signal(signal.SIGTERM,lambda *_:sys.exit(143))
    run()
