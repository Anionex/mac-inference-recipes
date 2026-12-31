"""Verify the public OmniLiveAct example and tokenizer before importing any example code."""
import hashlib
import json
from pathlib import Path
import subprocess as sp
import shutil

BASE=Path(__file__).resolve().parent
F=BASE/'fixtures'
I=BASE/'inputs'
data=json.loads((I/'omniliveact.json').read_text())
url=f"https://huggingface.co/{data['id']}/resolve/{data['revision']}/"
def verify(src,path,digest):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(path.suffix+'.part')
    if not path.exists():
        sp.run(['curl','-fsSL','--retry','3','--max-time','150','-o',str(tmp),url+src],timeout=650,check=True)
    file=path if path.exists() else tmp
    if hashlib.sha256(file.read_bytes()).hexdigest()!=digest:
        raise SystemExit(f"Checksum mismatch: {file}")
    if file==tmp:tmp.rename(path)
verify('tokenizer.json',F/'tokenizer.json','5258fbbb4ba0f29e68974251e7fcbcf36d39c07cc6ccca063b7b6243ea93a14e')
for src,digest,size in data['files']:
    verify(src,F/'OmniLiveAct'/Path(src).relative_to('assets/example_case'),digest)
shutil.copyfile(I/'omniliveact.json', F/'OmniLiveAct/sources.json')
import fixtures
fixtures.main()
# WAV headers can carry different creation metadata. Compare the encoded requests instead.
from casebook import SETS,prepare
for key, digest in json.loads((I/'request-hashes.json').read_text()).items():
    info=prepare(key)[0]
    if info['input_sha256']!=digest:
        print(f'{key}: local media differs from reference, measure separately.')
    else:
        print(key, 'input matches reference')
