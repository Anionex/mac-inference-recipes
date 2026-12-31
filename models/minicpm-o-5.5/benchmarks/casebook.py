"""Frozen inputs. Every function call must originate from the model."""
from pathlib import Path
import ast,base64,copy,datetime,hashlib,json,math,operator,re,sys
import numpy as np
import soundfile as sf
BASE=Path(__file__).resolve().parent
ROOT=BASE.parent
F=BASE/'fixtures'
sys.path.insert(0,str(F/'OmniLiveAct'))
import example_usage as live
def read(path):
    return json.loads(Path(path).read_text())
def b64(data):
    return base64.b64encode(data).decode('ascii')
def jstr(obj):
    return json.dumps(obj,ensure_ascii=False,separators=(',',':'),allow_nan=False)
TURNS=('text','long','image','image2','thinking')
AUDIO=('hello','math2','time','reason')
VISUAL=('screen','math','story','active')
PAIRED=('hello','screen','math','math2','time','reason','story','active')
SETS={'all':[*TURNS,*[x+'-'+s for s in ('plain','fc') for x in PAIRED],'live-fc'],
      'short':['text','image','thinking','hello-plain','math-plain','hello-fc','math-fc'],
      'tools':['math-fc','math2-fc','time-fc','live-fc'],
      'smoke':['text','image','thinking','math-fc'],
      'interrupt':['manual-plain','manual-fc'],
      'paired':['hello-plain','screen-plain','math-plain','story-plain','hello-fc','screen-fc','math-fc','story-fc']}
def calc(expr):
    if not isinstance(expr,str) or not 1<=len(expr)<=96 or not re.fullmatch(r'[\d.\s()+*/\-]+',expr):
        raise ValueError('arithmetic only')
    def val(t,depth=0):
        if depth>16:raise ValueError('too deep')
        if isinstance(t,ast.Constant) and type(t.value) in (int,float):n=t.value
        elif isinstance(t,ast.UnaryOp) and type(t.op) in (ast.UAdd,ast.USub):
            n=val(t.operand,depth+1)*(-1 if type(t.op)==ast.USub else 1)
        elif isinstance(t,ast.BinOp) and type(t.op) in (ast.Add,ast.Sub,ast.Mult,ast.Div):
            n={ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,ast.Div:operator.truediv}[type(t.op)](val(t.left,depth+1),val(t.right,depth+1))
        else:raise ValueError('unsupported')
        if not math.isfinite(n) or abs(n)>1e15:raise ValueError('out of range')
        return n
    return val(ast.parse(expr.strip(),mode='eval').body)
def execute(call,index,world=None):
    name=call.get('name','')
    args=call.get('arguments',{})
    try:
        if isinstance(args,str):args=json.loads(args)
        if not isinstance(args,dict):raise ValueError('object required')
        if world is not None:
            res=world.execute(name,args,unit_time_sec=index)
            return (res.get('text') or jstr(res)),res
        if name=='calculator' and sorted(args)==['expression']:
            s=args['expression']
            res={'expression':s,'result':calc(s)}
        elif name=='get_current_time' and not args:
            now=datetime.datetime.now().astimezone()
            res={'date':str(now.date()),'time':now.strftime('%H:%M:%S'),'timezone':now.strftime('%Z'),'weekday':'星期'+'一二三四五六日'[now.weekday()]}
        else:raise ValueError('unknown tool or unexpected arguments')
        return jstr(res),dict(ok=True,**res)
    except (TypeError,ValueError,ArithmeticError,SyntaxError) as e:
        res={'ok':False,'error':str(e)}
        return jstr(res),res
def prepare(key):
    cfg={'seed':123,'temperature':0.,'decode_mode':'greedy'}
    info={'key':key}
    if key in TURNS:
        intro={'type':'session.init','payload':{'mode':'turn_based','use_tts':True,'config':cfg}}
        content=[]
        if key.startswith('image'):
            content.append({'type':'image','data':b64((F/('card.jpg' if key=='image' else 'other.jpg')).read_bytes())})
            q='请只写出卡片上的四位数字。'
        else:q=read(BASE/'inputs'/('text-'+{'text':'input','long':'long','thinking':'think'}[key]+'.json'))['prompt']
        content.append({'type':'text','text':q})
        body={'input_id':'in0','messages':[{'role':'user','content':content}],'generation':{'max_new_tokens':2048},'streaming':True,
              'tts':{'enabled':False},'enable_thinking':key=='thinking','image':{'max_slice_nums':2}}
        info.update(mode='turn',fc=False,source=key,frames=1,spans=[],prompt=q)
        return info,intro,[{'type':'input.append','input':body}],None
    name,variant=key.rsplit('-',1)
    if name not in (*AUDIO,*VISUAL,'live','manual') or variant not in ('fc','plain'):raise KeyError(key)
    mode='audio' if name in AUDIO else 'omni'
    intro=copy.deepcopy(read(BASE/'sessions.json')[mode][variant])
    p=intro['payload']
    p.update(mode='full_duplex',input_mode=mode,use_tts=True,config=cfg)
    world=None
    if name=='live':
        case=live.load_case(live.HERE,{})
        assert variant=='fc'
        p['system']={'segments':[{'kind':'text','text':live.build_prompt(case,'slot_protocol_v1')}],'tools':case.tools}
        world=live.LocalToolWorld();world.set_case(case)
        audio=live.load_audio_16k(case.audio_path)
        frames=sorted(case.frames_dir.glob('*.jpg'))
        n=math.ceil(len(audio)/16000)
        audio=np.pad(audio,(0,n*16000-len(audio)))
        spans=case.question_turns
        info.update(source_id=case.case_id,expected=[{k:a[k] for k in ('id','tool','args','trigger_time_sec')} for a in case.expected_actions])
    else:
        source='story' if name=='manual' else name
        spec=read(F/'utterances.json')['cases'][source]
        spans=spec['spans'];n=spec['seconds']
        audio,sr=sf.read(F/(source+'-input.wav'),dtype='float32')
        assert sr==16000 and len(audio)==16000*n
        frames=[F/('signal.jpg' if name=='active' and i>=10 else 'card.jpg') for i in range(n)]
        if name=='active':info['signal_index']=10
    if name=='manual':info['interrupt_s']=7.2 # after first send; absolute input t=8.2s
    messages=[]
    for i in range(n):
        frame={'input_id':'in'+str(i),'audio_base64':b64(audio[i*16000:(i+1)*16000].astype('<f4').tobytes())}
        if mode=='omni':
            frame.update(video_frames=[b64(frames[min(i,len(frames)-1)].read_bytes())],max_slice_nums=2)
        messages.append({'type':'input.append','input':frame})
    info.update(mode=mode,fc=variant=='fc',source=name,frames=n,spans=spans)
    info['input_sha256']=hashlib.sha256(jstr(messages).encode()).hexdigest()
    return info,intro,messages,world
