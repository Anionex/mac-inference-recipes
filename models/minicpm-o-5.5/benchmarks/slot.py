"""One large process at a time in this installation, shared by experiments and service."""
import fcntl,os,sys,time,subprocess
from pathlib import Path
LOCK=Path(__file__).resolve().parents[1]/'.runtime'/'compute.lock'
def acquire(label='local work'):
    LOCK.parent.mkdir(exist_ok=True,mode=0o700)
    stream=LOCK.open('a+')
    try:fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:
        stream.seek(0)
        raise SystemExit('此环境的计算资源正在使用中，当前任务为 '+stream.read().strip())
    stream.seek(0);stream.truncate()
    stream.write(f'{label} pid={os.getpid()}');stream.flush()
    return stream
if __name__=='__main__':
    if len(sys.argv)<2:raise SystemExit('usage: python slot.py program [arg...]')
    owner=acquire(Path(sys.argv[1]).name)
    os.set_inheritable(owner.fileno(),True)
    os.execvp(sys.argv[1],sys.argv[1:])
