"""Re-score recorded sessions offline. All rates use measured time and full-size inputs."""
import argparse,base64,csv,gzip,hashlib,json,math,re,statistics
from collections import Counter
from functools import lru_cache
from pathlib import Path
import numpy as np,soundfile as sf
from tokenizers import Tokenizer
from casebook import F,read,jstr
from stages import parse,rows_csv
@lru_cache(maxsize=1)
def codec():
    return Tokenizer.from_file(str(F/'tokenizer.json'))
def nt(s):
    return len(codec().encode(s,add_special_tokens=False).ids) if s else 0
def delta(t1,t0):
    if t1 is None or t0 is None:return None
    return round(1000*(t1-t0),4)
def pct(v,q):
    xs=[x for x in v if x is not None and math.isfinite(x)]
    return round(float(np.percentile(xs,q)),4) if xs else None
def distribution(prefix,xs):
    return {prefix+'_'+k+'_ms':pct(xs,q) for k,q in [('p50',50),('p95',95),('p99',99),('max',100)]}
def dump(p,d):
    p.write_text(json.dumps(d,indent=2,ensure_ascii=False,allow_nan=False)+'\n')
def rate(n,d):
    return n/d if d else None
def text_of(d):
    if d['type']=='response.output.delta' and d.get('kind')=='text':return d.get('text') or ''
    return ''.join(s.get('text','') for s in (d.get('steps') or []) if s.get('kind')=='text')
def correct(info,answer,frames,tools,thinking):
    name=info['source'];s=re.sub(r'[\s\.,，。!！、：:]+','',answer)
    flags={}
    if name=='text':flags['number']=s=='42'
    elif name=='long':
        flags.update(refraction='折射' in s,reflection='反射' in s,colour=any(w in s for w in ['色','光谱']),examples=any(w in s for w in ['筷','笔','水','杯','透镜']))
    elif name in ('image','image2','screen'):
        n='3159' if name=='image2' else '7826'
        flags['digits']=n in s or ('三一五九' if n=='3159' else '七八二六') in s or ('三千一百五十九' if n=='3159' else '七千八百二十六') in s
        if name.startswith('image'):flags['format_exact']=s==n
    elif name in ('thinking','reason'):
        flags['number']=any(w in s for w in ['29','二十九'])
        if name=='thinking':flags['thought_complete']=bool(thinking)
    elif name=='hello':flags['greeting']='欢迎来到北京' in s
    elif name in ('math','math2'):
        flags['number']=any(w in s for w in (['391','三百九十一','三九一'] if name=='math' else ['579','五百七十九','五七九']))
    elif name=='time':
        flags['clock_tool']=bool(tools and any(x.get('result',{}).get('time') for x in tools)) if info['fc'] else None
        flags['mentions_time_or_limitation']=any(k in s for k in ('点','时间','时','分','查询','访问','无法','不能','钟'))
    elif name in ('story','manual'):
        after=''.join(f.get('text','') for f in frames if f['frame']>=11)
        flags['spoke_before_interrupt']=any(f.get('text') for f in frames if f['frame']<=7)
        flags['acknowledged']='收到' in after
    elif name=='active':
        after=''.join(f.get('text','') for f in frames if f['frame']>=info['signal_index'])
        flags['after_red']=('红灯' in after and '亮' in after) or '红色圆' in after
    elif name=='live':flags['speech_after_tool']=any(f['frame']>=9 and f.get('text') for f in frames)
    return flags
def tool_scores(info,tools,events):
    if not info['fc']:return {'fc_expected':None,'fc_matched':None,'fc_execution_success':None,'fc_recall':None}
    name=info['source']
    expected={'math':[('calculator',391)],'math2':[('calculator',579)],'time':[('get_current_time',None)]}.get(name,[])
    if name=='live':expected=[(x['tool'],x) for x in info['expected']]
    for tool in tools:
        feedback=[(ts,d.get('unit_index')) for ts,d in events if any(e.get('type')=='tool_result' and e.get('tool_call_id')==tool['id'] for e in d.get('tool_events',[]))]
        tool['consumed_unit']=feedback[0][1] if feedback else None
        tool['roundtrip_ms']=delta(feedback[0][0],tool['ts']) if feedback else None
        tool['matched']=False
    for label,value in expected:
        for tool in tools:
            if tool['matched'] or not tool['result'].get('ok') or tool['call'].get('name')!=label:continue
            if name=='live':
                if tool['result'].get('matched_action_id')!=value['id']:continue
                tool['trigger_offset_units']=tool['unit']-value['trigger_time_sec']
                tool['on_time_0_to_3']=0<=tool['trigger_offset_units']<=3
            elif value is not None and tool['result'].get('result')!=value:continue
            tool['matched']=True
            break
    matched=sum(t['matched'] for t in tools)
    return {'fc_expected':len(expected),'fc_matched':matched,'fc_execution_success':sum(bool(t['result'].get('ok')) for t in tools),
            'fc_consumed':sum(t['consumed_unit'] is not None for t in tools),'fc_matched_consumed':sum(t['matched'] and t['consumed_unit'] is not None for t in tools),
            'fc_recall':rate(matched,len(expected)),'fc_precision':rate(matched,len(tools)),
            'fc_no_false_positive':len(tools)==matched}
def audio_stats(info,frames,pcm):
    # The 1-second model unit index follows the source of a TTS block. A break
    # in source turns deliberately starts a new playback clock.
    groups=[];last=-1;boundary=False
    for clip in pcm:
        i=clip['frame']
        if not groups or (i>last and (boundary or any(f.get('listen')==1 for f in frames[last+1:i]))):
            groups.append({'clips':[]})
        groups[-1]['clips'].append(clip)
        if i!=last:boundary=False
        if 0<=i<len(frames) and (frames[i].get('turn_end')==1 or frames[i].get('reason')=='turn_eos'):boundary=True
        last=i
    totals=Counter()
    for ig,g in enumerate(groups):
        seq=g.pop('clips');start=seq[0]['frame'];end=seq[-1]['frame']
        lo=max(0,(groups[ig-1].get('last_unit',-1)+1) if ig>0 else 0)
        candidates=[f for f in frames[lo:start+1] if f.get('listen')!=1 and f.get('sent') and f.get('text')]
        f=candidates[0] if candidates else frames[max(0,min(start,len(frames)-1))]
        n=sum(c['samples'] for c in seq)
        dur=n/24000
        decision=f.get('decision_at')
        g.update(first_unit=f['frame'],first_pcm_unit=start,last_unit=end,pcm_s=dur,blocks=len(seq),
                 first_ms=delta(seq[0]['ts'],f.get('sent')),tts_elapsed_ms=delta(seq[-1]['ts'],decision),
                 e2e_elapsed_ms=delta(seq[-1]['ts'],f.get('sent')))
        for k in ['tts','e2e']:
            t=g[k+'_elapsed_ms']
            g[k+'_rtf']=rate(t,dur*1000) if t is not None else None
            if t is not None:
                totals[k+'_ms']+=t;totals[k+'_s']+=dur
        for delay in (0,80,160,250,400):
            free=seq[0]['ts']+delay/1000;stalls=[]
            for c in seq:
                gap=c['ts']-free
                if gap>0.002:stalls.append(gap)
                free=max(free,c['ts'])+c['samples']/24000
            label=str(delay)
            g['stall_ms_'+label]=1000*sum(stalls);g['stalls_'+label]=len(stalls)
            totals['stall_'+label]+=sum(stalls);totals['gaps_'+label]+=len(stalls)
        totals['pcm']+=dur
    out=dict(audio_seconds=totals['pcm'],audio_turns=len(groups),audio_blocks=len(pcm),
             first_audio_ms=groups[0]['first_ms'] if groups else None,
             tts_rtf=rate(totals['tts_ms'],totals['tts_s']*1000),e2e_rtf=rate(totals['e2e_ms'],totals['e2e_s']*1000))
    for delay in (0,80,160,250,400):
        label=str(delay)
        out['stall_fraction_'+label]=rate(totals['stall_'+label],totals['stall_'+label]+totals['pcm'])
        out['gaps_'+label]=totals['gaps_'+label]
    return out,groups
def score(p):
    p=Path(p);meta=read(p/'meta.json');info=meta['case'];run=meta['run'];tools=run['tools']
    wire=[json.loads(line) for line in gzip.open(p/'wire.jsonl.gz')]
    ev=[(ts,d) for ts,way,d in wire if way=='<']
    sent=[ts for ts,way,d in wire if way=='>' and d['type']=='input.append']
    def when(kind,way='<'):
        return next((ts for ts,w,d in wire if w==way and d['type']==kind),None)
    t0=sent[0] if sent else None
    turn=info['mode']=='turn'
    by_frame,tokens,profile=parse(p)
    frames=[]
    for i in range(info['frames']):
        t=sent[i] if i<len(sent) else None
        f=dict(frame=i,sent=t,send_lag_ms=delta(t,t0+i) if t0 is not None else None,text='',thought='',**{k:v for k,v in by_frame.get(i,{}).items() if k!='frame'})
        frames.append(f)
    pcm=[];parts=[];first=None;first_answer=None;first_frame=None;done=None;answer='';thought='';created={}
    invalid=[];seen_metrics=[];received=[]
    for ts,d in ev:
        kind=d['type'];idx=d.get('unit_index',0)
        if kind=='session.created':created=d
        if idx is None:idx=0
        if idx<0 or idx>=len(frames):invalid.append([idx,kind]);continue
        f=frames[idx]
        if kind=='response.unit.started':
            f['unit_started_ms']=delta(ts,f['sent']);f['tool_input']=d.get('tool_events')
        if kind=='response.unit.metrics':
            f['native_wall_ms']=d.get('wall_clock_ms');f['kv']=d.get('kv_cache_length');f['queue_ms']=d.get('queue_wait_ms')
            seen_metrics.append(idx)
            if d.get('input_id')!='in'+str(idx):invalid.append([idx,d.get('input_id')])
        m=d.get('metrics') or {}
        if m.get('kv_cache_length'):f['kv']=m['kv_cache_length']
        if m.get('vision_tokens'):f['ws_vision_tokens']=m['vision_tokens']
        if kind in ('response.spoken.delta','response.output.delta'):
            text=text_of(d)
            if text:
                if first is None:first=ts;first_frame=idx
                f['text']+=text
                f.setdefault('text_at',ts)
                if not turn or not info['key']=='thinking' or ('</think>' in f['text'] and f['text'].split('</think>')[-1].strip()):
                    if first_answer is None:first_answer=ts
        if kind=='response.think.delta':f['thought']+=text_of(d)
        if kind=='response.spoken.end':
            f.update(decision_at=ts,listen=int(d.get('reason')=='listen'),reason=d.get('reason'))
        if kind=='response.non_spoken.end':f['non_spoken_reason']=d.get('reason')
        if kind=='response.unit.committed':f['commit_at']=ts;received.append(idx)
        if kind=='response.output.delta' and d.get('kind')=='listen':
            f.update(decision_at=ts,commit_at=ts,listen=1,reason='listen');received.append(idx)
        if kind=='response.done':
            f.update(decision_at=ts,commit_at=ts,listen=0,reason=d.get('reason'))
            done=d.get('text');received.append(idx)
        if d.get('audio'):
            audio=np.frombuffer(base64.b64decode(d['audio']),dtype='<f4')
            if not len(audio):continue
            if not np.isfinite(audio).all() or d.get('sample_rate',24000)!=24000:raise ValueError('invalid PCM')
            parts.append(audio)
            pcm.append(dict(frame=idx,ts=ts,samples=len(audio),duration_ms=len(audio)/24,from_push_ms=delta(ts,f['sent'])))
            f['samples']=f.get('samples',0)+len(audio)
    if parts:
        data=np.concatenate(parts)
        sf.write(p/'response.wav',data,24000,subtype='FLOAT')
        # The official vocoder adds leading zeros. Preserve every sample and
        # measure the first non-silent 10 ms window separately from receipt.
        profile['pcm_sha256']=hashlib.sha256(data.tobytes()).hexdigest()
        windows=data[:len(data)//240*240].reshape(-1,240)
        hit=np.flatnonzero(np.mean(np.square(windows,dtype='float64'),axis=1)>1e-5)
        profile['pcm_zero_prefix_ms']=int(np.flatnonzero(data!=0)[0])/24 if np.any(data!=0) else None
        profile['pcm_onset_ms']=int(hit[0])*10 if len(hit) else None
        if len(hit):
            sample_index=int(hit[0])*240
            for chunk in pcm:
                if sample_index<chunk['samples']:
                    profile['first_audible_chunk_ts']=chunk['ts']
                    profile['audible_sample_in_chunk_ms']=sample_index/24
                    break
                sample_index-=chunk['samples']
        profile['pcm_peak']=float(np.max(np.abs(data)));profile['pcm_rms']=float(np.sqrt(np.mean(data**2)))
    for f in frames:
        for field in ('decision','commit','text'):
            f[field+'_ms']=delta(f.get(field+'_at'),f['sent'])
        f['deadline_miss']=int(f.get('commit_ms') is None or f['commit_ms']>1000)
    if turn:
        streamed=frames[0]['text'];full=done or streamed
        profile['delta_match']=streamed==full
        m=re.search(r'<think>(.*?)</think>',full,re.S)
        thought=m[1].strip() if m else ''
        answer=full.split('</think>')[-1].strip() if m or '<think>' not in full else ''
        if m:profile['think_complete']=True
        if profile.get('vision_tokens') is None:profile['vision_tokens']=frames[0].get('ws_vision_tokens')
        if tokens:
            first_us=tokens[0]['end_us'];last_us=tokens[-1]['end_us']
            profile.update(decode_sync_tps=profile.get('decode_tps'),decode_tps=rate((len(tokens)-1)*1e6,last_us-first_us))
            pos=re.search(r'Decode 结束: n_past=(\d+)',(p/'native.log').read_text(errors='replace'))
            if pos:
                n=int(pos[1])-len(tokens);profile['input_tokens']=n
                f=frames[0]
                profile['prefill_tps']=rate(n*1e3,f.get('first_sample_ms'))
                profile['prefill_scope']='input KV positions / native request-to-first-sampled-token'
                profile['main_evaluated_tokens']=int(pos[1])
    else:
        answer=''.join(f['text'] for f in frames);thought=''.join(f['thought'] for f in frames)
        profile['prefill_scope']='last canvas batch of frame to native sync, pre-decision'
    profile['think_tokens']=sum(t['stage']=='thought' and t['id']!=248069 for t in tokens) if turn and tokens else nt(thought)
    profile.update(answer_tokens_reencoded=nt(answer),think_tokens_reencoded=nt(thought),think_chars=len(thought))
    profile['tool_tokens_reencoded']=sum(nt(d.get('full_text')) for ts,d in ev if d['type']=='response.tool_call.done')
    profile.update(fc_calls=len(tools),**tool_scores(info,tools,ev))
    stats,groups=audio_stats(info,frames,pcm)
    profile.update(stats)
    if groups and profile.get('first_audible_chunk_ts'):
        push=frames[groups[0]['first_unit']]['sent']
        free=pcm[0]['ts'];target=profile['pcm_onset_ms']*24
        for chunk in pcm:
            free=max(free,chunk['ts'])
            if target<chunk['samples']:
                profile['first_audible_estimate_ms']=delta(free+target/24000,push)
                break
            free+=chunk['samples']/24000
            target-=chunk['samples']
    if profile.get('talker_ms') is not None and stats['audio_seconds']:
        profile['synthesis_compute_rtf']=(profile['talker_ms']+(profile.get('t2w_ms') or 0))/(1000*stats['audio_seconds'])
    profile.update(distribution('decision',[f['decision_ms'] for f in frames]))
    profile.update(distribution('commit',[f['commit_ms'] for f in frames]))
    profile.update(distribution('sample',[f.get('first_sample_ms') for f in frames]))
    profile['metrics_complete']=len(set(seen_metrics))==info['frames'] and not invalid if info['fc'] else None
    offset=None
    if info.get('spans') and t0:
        span=info['spans'][0]
        offset=t0-1+span.get('end_s',span.get('duration_sec',0))
    last_audio=pcm[-1]['ts'] if pcm else None;first_audio=pcm[0]['ts'] if pcm else None
    finish=max([f['commit_at'] for f in frames if 'commit_at' in f]+([last_audio] if last_audio else []),default=None)
    n=len(frames);missing=n-len(set(received))
    features=correct(info,answer,frames,tools,thought)
    profile.update(ttft_ms=delta(first,sent[first_frame]) if first is not None and first_frame<len(sent) else None,
        ttft_session_ms=delta(first,t0),ttft_after_utterance_ms=delta(first,offset),answer_after_utterance_ms=delta(first_answer,offset),
        answer_from_start_ms=delta(first_answer,t0),first_pcm_session_ms=delta(first_audio,t0),
        first_pcm_after_utterance_ms=delta(first_audio,offset),first_text_frame=first_frame,
        init_ms=delta(when('session.created'),when('session.init','>')),
        duration_ms=delta(finish,t0),session_ms=delta(when('session.closed'),when('session.init','>')),
        last_pcm_ms=delta(last_audio,t0),first_decision_ms=frames[0].get('decision_ms'),
        native_first_sample_ms=frames[0].get('first_sample_ms'),sent=len(sent),received=len(received),missing=missing,
        duplicates=len(received)-len(set(received)),drop_rate=missing/n,late_rate=sum(f['deadline_miss'] for f in frames)/n if not turn else None,
        late_send_max_ms=max((f['send_lag_ms'] for f in frames if f['send_lag_ms'] is not None),default=None),
        peak_context=max((f['kv'] for f in frames if f.get('kv') is not None),default=None),**run['resources'])
    if info['source'] in ('manual','story') and t0:
        onset=t0-1+info['spans'][1]['start_s']
        listen=next((f for f in frames if f['frame']>=8 and f.get('listen')==1 and f.get('decision_at')),None)
        active=any(f.get('text') or f.get('samples',0) for f in frames[6:8]) and not frames[7].get('listen')
        profile['interrupt_while_speaking']=active
        profile['interrupt_natural_ms']=delta(listen['decision_at'],onset) if listen and active and info['source']=='story' else None
        profile['interrupt_frame']=listen['frame'] if listen and active else None
        profile['interrupt_explicit_ms']=delta(when('response.interrupted'),when('input.interrupt','>'))
        profile['ack_after_stop_ms']=delta(next((f.get('text_at') for f in frames[11:] if f.get('text')),None),t0-1+info['spans'][1]['end_s'])
    if info['source']=='active':
        k=info['signal_index']
        profile['active_after_signal_ms']=delta(next((f.get('text_at') for f in frames[k:] if f.get('text')),None),frames[k]['sent'])
        profile['before_signal']=''.join(f['text'] for f in frames[:k])
    if info['source']=='time' and info['fc']:features['clock_tool']=profile['fc_matched']==1
    quality=all(x for k,x in features.items() if k!='format_exact' and x is not None)
    if info['fc']:quality=quality and profile['fc_matched_consumed']==profile['fc_expected'] and profile['fc_no_false_positive']
    ok=not run.get('error') and run.get('reason')=='client_closed' and missing==0 and len(received)==n
    if not turn and answer:ok=ok and bool(parts) and profile['pcm_peak']>.001
    output={'key':info['key'],'mode':info['mode'],'fc':info['fc'],'ok':ok,'semantic_check':quality,
            'rules':features,'answer':answer,**profile}
    rows_csv(p/'frames.csv',frames);rows_csv(p/'pcm.csv',pcm)
    dump(p/'decoded.json',{'frames':frames,'tools':tools,'audio_turns':groups,'thought':thought,'answer':answer,'invalid_indices':invalid,
                            'session_created':created,'tokens_sha256':hashlib.sha256(jstr([i['id'] for i in tokens]).encode()).hexdigest()})
    dump(p/'summary.json',output)
    return output
def gather(base):
    rows=[dict(folder=p.parent.name,**read(p)) for p in sorted(Path(base).glob('*/summary.json'))]
    rows_csv(Path(base)/'summary.csv',rows);dump(Path(base)/'summary.json',rows)
    return rows
if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('folders',nargs='+',type=Path)
    a=ap.parse_args()
    for path in a.folders:
        for p in sorted(path.glob('*/meta.json')):
            r=score(p.parent)
            print(p.parent.name,r['ok'],r['semantic_check'],r['think_tokens'],r['decision_p95_ms'],r['first_audio_ms'],r['answer'][:50].replace('\n',' '))
        gather(path)
