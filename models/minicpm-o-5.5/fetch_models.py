"""Retrieve the official release with explicit revisions, resume and SHA-256 verification."""
from pathlib import Path
import sys, json, hashlib, subprocess as sp, os, shutil, argparse, time
p=argparse.ArgumentParser()
p.add_argument('--check',action='store_true')
p.add_argument('--source',choices=['modelscope','huggingface'],default='modelscope')
args=p.parse_args()
D=Path(__file__).resolve().parent/'models'
m=json.loads((D/'weights.json').read_text())
def check(path,s):
    if not path.is_file() or path.stat().st_size!=s['size']:return False
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()==s['sha256']
for k,s in m['files'].items():
    dst=D/k; tmp=dst.with_name(dst.name+'.part'); dst.parent.mkdir(parents=True,exist_ok=True)
    if dst.exists() or args.check:
        if not check(dst,s):sys.exit(f'failed integrity check: {k}')
        print('OK',k,flush=True);continue
    if shutil.disk_usage(D).free < s['size']-(tmp.stat().st_size if tmp.exists() else 0)+2*1024**3:
        sys.exit(f'not enough space for {k}')
    base='https://modelscope.cn/models/OpenBMB/MiniCPM-o-5_5-gguf/resolve/'+s['ms_revision'] if args.source=='modelscope' else 'https://huggingface.co/'+m['id']+'/resolve/'+m['hf_revision']
    print(time.ctime(),'fetch',k,s['size'],flush=True)
    if shutil.which('aria2c'):
        cmd=['aria2c','--no-conf=true','--allow-overwrite=false','--continue=true','--auto-file-renaming=false','--file-allocation=none','--max-tries=8','--timeout=50','--connect-timeout=15','--retry-wait=3','--console-log-level=warn','--summary-interval=20','--show-console-readout=false','-x','10','-s','10','-k','8M','-d',str(dst.parent),'-o',tmp.name,base+'/'+k]
    else:cmd=['curl','-fsSL','--retry','5','--connect-timeout','15','-C','-','-o',str(tmp),base+'/'+k]
    sp.run(cmd,check=True,timeout=14400)
    if not check(tmp,s):sys.exit(f'wrong digest for {k}; check the partial file')
    tmp.rename(dst)
    print(time.ctime(),'verified',k,flush=True)
