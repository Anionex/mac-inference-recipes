"""Parse the native logger without blocking any model work or adding a synchronization."""
from pathlib import Path
from collections import Counter
import csv,json,re
def rows_csv(path,rows):
    fields=list(dict.fromkeys(k for row in rows for k in row))
    with path.open('w',newline='') as fp:
        wr=csv.DictWriter(fp,fieldnames=fields)
        wr.writeheader()
        for row in rows:wr.writerow({k:json.dumps(v,ensure_ascii=False) if isinstance(v,(list,dict)) else v for k,v in row.items()})
def parse(path):
    p=Path(path)
    raw=(p/'native.log').read_text(errors='replace')
    req=re.compile(r'\[request\] frame=(\d+) end_us=(\d+)')
    emitted=re.compile(r'\[model_token\] stage=([\w-]+) id=(-?\d+) end_us=(\d+)')
    submission=re.compile(r'\[model_submit\] ctx=(\d+) tokens=(\d+) outputs=(\d+) start_us=(\d+)')
    submissions=[];pending={}
    perf=re.compile(r'\[model_perf\] ctx=(\d+) tokens=(\d+) batches=(\d+) max_batch=(\d+) us=(\d+) end_us=(\d+)')
    decoder=re.compile(r'\[prof\] llm decode(?: \(fc ([\w-]+)\))? n_past=(-?\d+)->(-?\d+) tokens=(\d+) ms=([\d.]+)(?: (?:listen|steps)=(\d+))?')
    vision=re.compile(r'by vision \((\d+) chunks?, (\d+) total tokens, grid: (\d+)x(\d+)\)')
    cache=re.compile(r'\[vision_cache\] hit=(\d+) chunks=(\d+) tokens=(\d+) slices=(-?\d+)')
    enc=re.compile(r'encoder index=(\d+) VPM=([\d.]+)ms APM=([\d.]+)ms wall=([\d.]+)ms parallel_savings=(-?[\d.]+)ms')
    pf=re.compile(r'\[prof\] llm prefill(?: \(fused\))? n_past=(\d+)->(\d+).*? tokens=(\d+) ms=([\d.]+)')
    canvas=re.compile(r'\[prof2-canvas\] fused_ntok=(\d+) has_vision=(\d+) thumb=(\d+) audio=(\d+) n_pos_used=(\d+) cursor=(\d+) deferred=(\d+)')
    tts=re.compile(r'tts unit=(-?\d+) n_text=(\d+) cond=(\d+) n_audio=(\d+) talker_ms=([\d.]+) end=(\d+) start=(\d+)')
    wave=re.compile(r't2w tok_in=(\d+) audio=([\d.]+)s t2w_ms=([\d.]+).*?flush=(\d+) final=(\d+)')
    data={};stages=[];tokens=[];events=[];frame=-1;start=None
    def at(i):
        if i not in data:data[i]={'frame':i}
        return data[i]
    for line in raw.splitlines():
        if (m:=req.search(line)):
            frame,start=map(int,m.groups())
            at(frame)['request_us']=start
        if (m:=submission.search(line)):
            c,n,o,t=map(int,m.groups())
            item=dict(frame=frame,ctx=c,tokens=n,outputs=o,start_us=t)
            submissions.append(item);pending.setdefault(c,[]).append(item)
            if c==16384:
                f=at(frame)
                f['submitted']=f.get('submitted',0)+n
                f['output_rows']=f.get('output_rows',0)+o
        if (m:=perf.search(line)):
            c,n,b,x,t,end=map(int,m.groups())
            label='single' if x==1 else ('prompt' if b==1 else 'grouped')
            if start is not None and end-t<start-1500:label='cross_frame'
            item=dict(frame=frame,ctx=c,group=label,tokens=n,calls=b,max_batch=x,us=t,end_us=end)
            queue=pending.pop(c,[])
            if queue:
                for batch in queue:batch['sync_us']=end
                within=[r for r in queue if r['frame']==frame and r['tokens']>1]
                if within and c==16384 and frame>=0 and 'first_sample_ms' not in at(frame):
                    # The final combined canvas is the prefill in duplex mode. A
                    # single-turn prompt can be submitted as several mixed chunks.
                    main=within[-1]
                    at(frame).update(prompt_sync_us=end-main['start_us'],prompt_sync_tokens=main['tokens'],
                                     prompt_all_sync_us=end-within[0]['start_us'],prompt_ready_us=end)
            stages.append(item)
            if c==16384:
                target=at(frame)
                for k,v in [('tokens',n),('us',t),('calls',b)]:
                    key=label+'_'+k
                    target[key]=target.get(key,0)+v
        if (m:=emitted.search(line)):
            stage,token,end=m.groups();i=int(token);t=int(end)
            tokens.append(dict(frame=frame,stage=stage,id=i,end_us=t))
            f=at(frame);k=stage+'_tokens';f[k]=f.get(k,0)+1
            if start is not None and not stage.startswith('forced_'):
                f.setdefault('first_sample_ms',(t-start)/1000)
                f['last_sample_ms']=(t-start)/1000
        if (m:=decoder.search(line)):
            side=m[1] or 'plain'
            f=at(frame);f[side+'_evaluated']=int(m[4]);f[side+'_ms']=float(m[5]);f['context_end']=int(m[3])
            if m[6] and side=='plain':f['listen']=int(m[6])
        if (m:=vision.search(line)):
            at(frame).update(vision_chunks=int(m[1]),vision_tokens=int(m[2]),grid_x=int(m[3]),grid_y=int(m[4]))
        if (m:=cache.search(line)):
            at(frame).update(vision_cache_hit=int(m[1]),vision_chunks=int(m[2]),vision_tokens=int(m[3]),max_slices=int(m[4]))
        if (m:=enc.search(line)):
            i,v,a,w,s=m.groups();at(frame).update(encoder_index=int(i),vpm_ms=float(v),apm_ms=float(a),enc_wall_ms=float(w),parallel_ms=float(s))
        if (m:=pf.search(line)):
            at(frame).update(context_start=int(m[1]),prefill_to=int(m[2]),input_tokens=int(m[3]),submit_ms=float(m[4]))
        if (m:=canvas.search(line)):
            at(frame).update(canvas_tokens=int(m[1]),vision_span=int(m[3]),audio_tokens=int(m[4]),position_span=int(m[5]),deferred=int(m[7]))
        if (m:=tts.search(line)):
            idx=int(m[1]);d=dict(tts_text_tokens=int(m[2]),condition_tokens=int(m[3]),audio_out_tokens=int(m[4]),talker_ms=float(m[5]),turn_end=int(m[6]),turn_start=int(m[7]))
            events.append(dict(type='talker',frame=idx,observed_frame=frame,**d))
            if idx>=0:at(idx).update(d)
        if (m:=wave.search(line)):
            events.append(dict(type='vocoder',observed_frame=frame,t2w_tokens=int(m[1]),pcm_s=float(m[2]),t2w_ms=float(m[3]),flush=int(m[4]),final=int(m[5])))
    rows_csv(p/'submissions.csv',submissions);rows_csv(p/'model.csv',stages);rows_csv(p/'speech.csv',events);rows_csv(p/'tokens.csv',tokens)
    def tps(label):
        selection=[s for s in stages if s['group']==label and s['frame']>=0 and s['ctx']==16384 and s['us']>100]
        duration=sum(s['us'] for s in selection)
        return sum(s['tokens'] for s in selection)*1e6/duration if duration else None
    summary=dict(prefill_tps=tps('prompt'),decode_tps=tps('single'),grouped_tps=tps('grouped'),
                 sampled_tokens=sum(not i['stage'].startswith('forced_') for i in tokens),
                 by_stage=dict(Counter(i['stage'] for i in tokens)),
                 pre_session_tokens=sum(s['tokens'] for s in stages if s['ctx']==16384 and s['frame']<0),
                 main_evaluated_tokens=sum(s['tokens'] for s in stages if s['ctx']==16384 and s['frame']>=0),
                 tts_evaluated_tokens=sum(s['tokens'] for s in stages if s['ctx']!=16384 and s['frame']>=0))
    for k in ['talker_ms','t2w_ms','tts_text_tokens','audio_out_tokens','condition_tokens','t2w_tokens']:
        summary[k]=sum(e[k] for e in events if k in e) if any(k in e for e in events) else None
    for k in ['input_tokens','audio_tokens','vision_span','vision_tokens','vision_chunks','plain_evaluated','spoken_evaluated','non-spoken_evaluated']:
        summary[k]=sum(s[k] for s in data.values() if k in s) if any(k in s for s in data.values()) else None
    first=[v for v in data.values() if v.get('prompt_sync_us',0)>0]
    if first:
        summary['prefill_tps']=1e6*sum(v['prompt_sync_tokens'] for v in first)/sum(v['prompt_sync_us'] for v in first)
    if submissions:
        summary['pre_session_tokens']=sum(r['tokens'] for r in submissions if r['ctx']==16384 and r['frame']<0)
        summary['main_evaluated_tokens']=sum(r['tokens'] for r in submissions if r['ctx']==16384 and r['frame']>=0)
        summary['tts_evaluated_tokens']=sum(r['tokens'] for r in submissions if r['ctx']!=16384 and r['frame']>=0)
    summary['vision_reuse']=sum(v.get('vision_cache_hit',0) for v in data.values())
    return data,tokens,summary
