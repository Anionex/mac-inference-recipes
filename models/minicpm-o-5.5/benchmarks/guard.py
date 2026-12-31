"""macOS foreground job guard. Only stops its own child process group."""
import json,os,re,time,signal,subprocess as sp,sys,argparse
from pathlib import Path
def memory():
    data=sp.check_output(['/usr/sbin/sysctl','-n','kern.memorystatus_vm_pressure_level','vm.swapusage'],text=True).splitlines()
    return int(data[0]),float(re.search(r'used =\s*([0-9.]+)M',data[1])[1])
def stop(p):
    if p.poll() is None:
        os.killpg(p.pid,signal.SIGTERM)
        try:p.wait(timeout=8)
        except sp.TimeoutExpired:os.killpg(p.pid,signal.SIGKILL);p.wait()
def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--out',type=Path,required=True);ap.add_argument('--timeout',type=float,required=True);ap.add_argument('cmd',nargs=argparse.REMAINDER)
    from slot import acquire
    guard_lock=acquire("guard")
    a=ap.parse_args()
    if a.cmd[0]=='--':a.cmd.pop(0)
    if not a.cmd:ap.error('missing command')
    a.out.parent.mkdir(exist_ok=True,parents=True)
    with a.out.open('a') as log:
        t=time.monotonic()
        level,swap=memory()
        if level>=4:sys.exit('high initial memory pressure')
        warn=None
        p=sp.Popen(a.cmd,start_new_session=True)
        try:
            while p.poll() is None:
                now=time.monotonic(); level,s=memory()
                if level>=2:warn=warn or now
                else:warn=None
                duration=now-warn if warn else 0
                rec={'ts':time.time(),'mono':now,'pid':p.pid,'pressure':level,'warning_s':duration,'swap_mib':s,'delta_mib':round(s-swap,2)}
                log.write(json.dumps(rec)+'\n');log.flush()
                if level>=4 or (duration>=15 and s-swap>768) or duration>60:sys.exit('job paused (memory pressure)')
                if now-t>a.timeout:sys.exit('timeout')
                try:p.wait(timeout=2)
                except sp.TimeoutExpired:pass
        finally:stop(p)
        return p.returncode
if __name__=='__main__':sys.exit(main())
