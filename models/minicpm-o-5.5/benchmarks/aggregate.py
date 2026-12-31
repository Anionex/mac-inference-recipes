"""Read the raw per-session score products. Never average percentiles."""
from pathlib import Path
import argparse,json,sys,statistics,math
from collections import Counter
from stages import rows_csv
from scoring import dump,pct,read,rate,distribution
def pool(session_dirs):
    snippets=[(read(d/'summary.json'),read(d/'decoded.json')) for d in session_dirs]
    rows=[r for r,_ in snippets];duplex=all(r['mode']!='turn' for r in rows)
    frames=[f for _,d in snippets for f in d['frames']]
    groups=[g for _,d in snippets for g in d['audio_turns']]
    def total(k):return sum(r.get(k) or 0 for r in rows)
    def group(k):return sum(g[k] or 0 for g in groups)
    def frame(k):return sum(f.get(k) or 0 for f in frames)
    def median(k,items=rows):return pct([r.get(k) for r in items],50)
    def peak(k):return max((r[k] for r in rows if r.get(k) is not None),default=None)
    def gpu_mean():
        valid=[r for r in rows if r.get('mean_gpu_pct') is not None]
        return rate(sum(r['mean_gpu_pct']*r['host_samples'] for r in valid),sum(r['host_samples'] for r in valid))
    out=dict(sessions=len(rows),all_ok=all(r['ok'] for r in rows),all_timing_valid=all(r.get('timing_valid') for r in rows),
             semantic=sum(r['semantic_check'] for r in rows),missing=total('missing'),frames=len(frames),
             peak_rss_gib=(peak('peak_rss_bytes') or 0)/2**30,peak_physical_gib=(peak('peak_phys_bytes') or 0)/2**30,
             gpu_mean=gpu_mean(),gpu_peak=peak('peak_gpu_pct'),max_pressure=peak('max_pressure'),max_thermal=peak('max_thermal_state'),
             median_init_ms=median('init_ms'),median_ttft_ms=median('ttft_ms'),
             median_prefill_tps=median('prefill_tps'),median_decode_tps=median('decode_tps'),
             input_tokens=total('input_tokens'),vision_tokens=total('vision_tokens'),audio_tokens=total('audio_tokens'),
             sampled_tokens=total('sampled_tokens'),think_tokens=total('think_tokens'))
    if duplex:
        for name,k in [('decision','decision_ms'),('commit','commit_ms'),('sample','first_sample_ms'),
                       ('vpm','vpm_ms'),('apm','apm_ms'),('encoder','enc_wall_ms'),('spoken','spoken_ms'),
                       ('non_spoken','non-spoken_ms'),('talker','talker_ms')]:
            out.update(distribution(name,[f[k] for f in frames if f.get(k) is not None]))
        out.update(distribution('prefill',[f['prompt_sync_us']/1000 for f in frames if f.get('prompt_sync_us')]))
        out.update(distribution('first_audio',[g['first_ms'] for g in groups]))
        out.update(distribution('utterance_to_pcm',[r.get('first_pcm_after_utterance_ms') for r in rows]))
        out.update(turns=len(groups),audio_s=group('pcm_s'),e2e_rtf=rate(group('e2e_elapsed_ms'),group('pcm_s')*1000),
             tts_rtf=rate(group('tts_elapsed_ms'),group('pcm_s')*1000),
             prefill_tps=rate(frame('prompt_sync_tokens')*1e6,frame('prompt_sync_us')),
             fc_calls=total('fc_calls'),expected=total('fc_expected'),matched=total('fc_matched'),consumed=total('fc_consumed'),
             correct_consumed=total('fc_matched_consumed'),execution_success=total('fc_execution_success'),
             fc_recall=rate(total('fc_matched'),total('fc_expected')),fc_precision=rate(total('fc_matched'),total('fc_calls')),
             drop_rate=rate(total('missing'),len(frames)),over1s=frame('deadline_miss'),
             over1s_rate=rate(frame('deadline_miss'),len(frames)),max_send_lag_ms=peak('late_send_max_ms'))
        for delay in ('0','80','160','250','400'):
            stall=group('stall_ms_'+delay);out['stalls_ms_'+delay]=stall
            out['stall_fraction_'+delay]=rate(stall,group('pcm_s')*1000+stall)
    return out
def aggregate(root):
    dirs=[d.parent for d in sorted(root.glob('*/summary.json')) if (d.parent/'decoded.json').is_file()]
    groups={};store={}
    for d in dirs:
        info=read(d/'meta.json')['case']
        store[d.name]=read(d/'summary.json')
        if info['mode']=='turn':names=['turn']
        else:
            mode=info['mode'];flag='fc' if info['fc'] else 'plain'
            names=['all_duplex',flag,mode+'_'+flag]
            if info['source']!='live':
                names+=['paired_'+flag,'paired_'+mode+'_'+flag]
        for name in names:groups.setdefault(name,[]).append(d)
    table={name:pool(items) for name,items in groups.items()}
    dump(root/'aggregates.json',table)
    rows_csv(root/'aggregates.csv',[dict(group=k,**v) for k,v in table.items()])
    pairs=[]
    for name,val in store.items():
        if name.endswith('-plain') and name[:-6]+'-fc' in store:
            f=store[name[:-6]+'-fc']
            a,b=[read(root/(name[:-6]+s)/'meta.json')['case'] for s in ('-plain','-fc')]
            assert a['input_sha256']==b['input_sha256'],name
            row={'case':name[:-6],'input_sha256':a['input_sha256']}
            for k in ('decision_p50_ms','decision_p95_ms','commit_p95_ms','commit_p99_ms','first_audio_ms','tts_rtf','late_rate',
                      'first_pcm_after_utterance_ms','interrupt_natural_ms','stall_fraction_0','mean_gpu_pct','peak_rss_bytes'):
                x,y=val.get(k),f.get(k)
                row[k+'_plain']=x;row[k+'_fc']=y;row[k+'_diff']=y-x if y is not None and x is not None else None
            pairs.append(row)
    rows_csv(root/'paired.csv',pairs);dump(root/'paired.json',pairs)
    return table
if __name__=='__main__':
    for root in sys.argv[1:]:
        tab=aggregate(Path(root))
        for group in ['turn','paired_plain','paired_fc','fc','all_duplex']:
            if group in tab:
                s=tab[group]
                print(group,*[s.get(k) for k in ['all_ok','semantic','frames','decision_p95_ms','commit_p95_ms','first_audio_p95_ms','tts_rtf','over1s','matched','expected']])
