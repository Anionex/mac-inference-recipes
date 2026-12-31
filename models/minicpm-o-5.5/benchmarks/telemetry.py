from pathlib import Path
import threading,csv,time,ctypes as c,os
FIELDS='ts mono continuous swap_mib pressure thermal gpu util_renderer gpu_use gpu_alloc phys rss read write pgins user_s sys_s footprint_peak'.split()
class Host(c.Structure):
    _fields_=[(k,c.c_double) for k in FIELDS]
fn=c.CDLL(str(Path(__file__).resolve().parents[1]/'bin'/'host.dylib')).read_host
fn.argtypes=[c.c_int,c.POINTER(Host)]
def sample(pid):
    h=Host()
    if fn(pid,c.byref(h)):return {}
    return {k:getattr(h,k) for k in FIELDS}
class Monitor:
    def __init__(self,pid,out,hz=10):
        self.pid=pid;self.out=out;self.hz=hz;self.samples=[];self.done=threading.Event()
    def run(self):
        with open(self.out,'w') as f:
            writer=csv.DictWriter(f,fieldnames=FIELDS);writer.writeheader()
            while True:
                d=sample(self.pid)
                if d:self.samples.append(d);writer.writerow(d);f.flush()
                if self.done.wait(1/self.hz):break
    def __enter__(self):
        self.t=threading.Thread(target=self.run,daemon=True);self.t.start();return self
    def __exit__(self,*_):
        self.done.set();self.t.join()
    def summary(self):
        r=self.samples
        if not r:return {}
        gpu=[s['gpu'] for s in r if s['gpu']>=0]
        def diff(k):return r[-1][k]-r[0][k]
        return {'host_samples':len(r),'mean_gpu_pct':sum(gpu)/len(gpu) if gpu else None,
            'peak_gpu_pct':max(gpu,default=None),'peak_rss_bytes':max(s['rss'] for s in r),
            'peak_phys_bytes':max(s['phys'] for s in r),'lifetime_peak_phys_bytes':r[-1]['footprint_peak'],
            'peak_gpu_device_used_bytes':max(s['gpu_use'] for s in r),
            'disk_read_bytes':diff('read'),'disk_write_bytes':diff('write'),'cpu_s':diff('user_s')+diff('sys_s'),
            'swap_change_mib':diff('swap_mib'),'max_thermal_state':max(s['thermal'] for s in r),
            'max_pressure':max(s['pressure'] for s in r),'sleep_gap_s':diff('continuous')-diff('mono'),
            'clock_jump_s':diff('ts')-diff('continuous'),'timing_valid':abs(diff('mono')-diff('ts'))<.3 and abs(diff('continuous')-diff('mono'))<.1}
if __name__=='__main__':print(sample(os.getpid()))
