"""Fixed offline test vector generator. Keep and reuse the materialized fixtures."""
from pathlib import Path
import json,hashlib,tempfile,subprocess as sp
import numpy as np,soundfile as sf
import shutil
P=Path(__file__).resolve().parent/'fixtures'
S=16000
data={
 'hello':('你好，请你用中文说一句，欢迎来到北京。',14),
 'math':('请务必调用计算器工具，帮我算一下十七乘以二十三，告诉我计算的结果。',19),
 'math2':('请用计算器计算，一百二十三加四百五十六等于多少？',16),
 'time':('请查一下本地时钟，现在几点几分？请用工具查询。',16),
 'screen':('请看画面，告诉我白色卡片上的四位数字，直接说数字就好。',15),
 'story':('请慢慢讲一个关于大海和星星的长故事。',20),
 'stop':('停一下，不讲故事了。请只说，收到。',8),
 'active':('当你看到红色圆形出现时，请主动说，红灯亮了。',20),
 'reason':('请认真想一想。小明用五十元买了三支笔，每支七元。他应该找回多少钱？',22),
}
def synth(name,text):
    dst=P/(name+'.wav')
    if not dst.exists():
        with tempfile.TemporaryDirectory() as tmp:
            raw=Path(tmp)/'source.aiff'
            sp.run(['say','-v','Tingting','-r','183','-o',str(raw),text],timeout=25,check=True)
            sp.run(['ffmpeg','-nostdin','-loglevel','error','-i',str(raw),'-ar','16000','-ac','1','-c:a','pcm_f32le',str(dst)],check=True,timeout=20)
    w,sr=sf.read(dst,dtype='float32')
    assert sr==S and len(w.shape)==1 and np.max(np.abs(w))>.05 and np.isfinite(w).all()
    return w
def main():
    P.mkdir(exist_ok=True)
    lines={}
    audio={n:synth(n,t[0]) for n,t in data.items()}
    for name,(text,n) in data.items():
        y=np.zeros(S*n,dtype='float32')
        start=3300;end=start+len(audio[name]);y[start:end]=audio[name]
        spans=[{'text':text,'start_s':start/S,'end_s':end/S}]
        if name=='story':
            idx=int(S*8.2);w=audio['stop'];assert idx>end
            y[idx:idx+len(w)]=w
            spans.append({'text':data['stop'][0],'start_s':idx/S,'end_s':(idx+len(w))/S,'interrupt':True})
        sf.write(P/(name+'-input.wav'),y,S,subtype='FLOAT')
        lines[name]={'seconds':n,'spans':spans}
    for name in ('card.jpg','other.jpg','signal.jpg'):
        shutil.copyfile(P.parent/'inputs'/name,P/name)
    (P/'utterances.json').write_text(json.dumps({'voice':'Tingting','rate':183,'sample_rate':S,'input':'float32 mono','cases':lines},indent=2,ensure_ascii=False))
    hashes={str(f.relative_to(P)):hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(P.rglob('*')) if f.is_file() and f.name!='hashes.json' and '__pycache__' not in f.parts}
    (P/'hashes.json').write_text(json.dumps(hashes,indent=2))
    print('inputs:',len(hashes),{n:round(len(y)/S,3) for n,y in audio.items()})
if __name__=='__main__':main()
