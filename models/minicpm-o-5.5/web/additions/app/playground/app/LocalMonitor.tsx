import { useEffect, useState } from 'react';
import { Activity, Moon, Sun, ArrowUpRight } from 'lucide-react';
import { useLang, t } from '../shared/i18n';
import type { SessionController } from '../shared/session/controller';
import { recentCallEvents } from '../shared/media/call-health';
import { Dialog } from '../shared/ui/controls';

type Telemetry = {
  status: string;
  frame_ms: number | null;
  frames: number;
  memory_gib: number | null;
  gpu_percent: number | null;
  prefill_tps: number | null;
  decode_tps: number | null;
  context_size: number;
  context_used: number | null;
};
type Point = { frame: number; ms: number };
type Sample = { data?: Telemetry; gaps?: number; ahead?: number; awaiting?: number; chunks?: number; offline?: boolean };
const finite = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v);
const fmt = (v: unknown, digits = 0) => finite(v) ? v.toFixed(digits) : '—';
const id = 'minicpm.local.theme';
function preferred() {
  try { const value = localStorage.getItem(id); if (value) return value === 'dark'; } catch {}
  return matchMedia('(prefers-color-scheme:dark)').matches;
}
function apply(dark: boolean) {
  document.documentElement.dataset.theme = dark ? 'dark' : 'light';
  const meta = document.querySelector<HTMLMetaElement>('meta[name="theme-color"]');
  if (meta) meta.content = dark ? '#131923' : '#f4f7fa';
}
apply(preferred());

export function ThemeButton() {
  const [dark,setDark] = useState(preferred);
  const label = dark ? t('切换浅色') : t('切换深色');
  return <button type="button" className="desk-header-button local-theme" title={label} aria-label={label}
    onClick={()=>{ const next = !dark; setDark(next); apply(next); try { localStorage.setItem(id,next?'dark':'light'); } catch {} }}>
    {dark ? <Sun size={17}/> : <Moon size={17}/>}
    <span>{dark ? t('浅色') : t('深色')}</span>
  </button>;
}

function History({points}:{points:Point[]}) {
  const limit = Math.max(1250,...points.map(p=>p.ms));
  const y = (ms:number) => 52 - (Math.min(ms,limit)/limit)*48;
  const x = (i:number) => 2 + (60-points.length+i)*3.5;
  return <svg viewBox="0 0 212 56" role="img" aria-label={t('帧耗时，虚线为一秒预算')} className="local-spark">
    <line x1="0" x2="212" y1={y(1000)} y2={y(1000)} stroke="currentColor" strokeDasharray="3 3" opacity=".52" />
    <path d={points.map((p,i)=>(i?'L':'M')+x(i)+','+y(p.ms)).join(' ')}
      fill="none" stroke="var(--local-accent)" strokeWidth="1.6" strokeLinejoin="round" />
    {points.map((p,i)=> <circle key={p.frame} r={p.ms>1000?2:1.35} cx={x(i)} cy={y(p.ms)} fill={p.ms>1000?'var(--local-warning)':'var(--local-accent)'}>
      <title>#{p.frame} · {fmt(p.ms)} ms</title></circle>)}
  </svg>;
}

export function LocalMonitor({collapsed,controller}:{collapsed:boolean; controller?:SessionController|null}) {
  useLang();
  const [open,setOpen] = useState(false);
  const [{data:d,gaps,ahead,awaiting,chunks,offline},setSample] = useState<Sample>({});
  const [points,setPoints] = useState<Point[]>([]);
  useEffect(()=>{
    const life = new AbortController();
    let timer:number|undefined;
    setPoints([]);
    const sample = async ()=>{
      try {
        const r = await fetch('/metrics',{cache:'no-store',signal:AbortSignal.any([life.signal,AbortSignal.timeout(4000)])});
        if (!r.ok) throw new Error('offline');
        const data:Telemetry = await r.json();
        if (life.signal.aborted) return;
        const view = controller?.snapshot();
        const m = view?.metrics;
        setSample({data,gaps:m?.gapCount ?? m?.gap_count ?? (m?.chunksSent ? 0 : undefined),
          ahead:m?.ahead,awaiting:m?.unit_lag,chunks:m?.chunksSent});
        const ms = data.frame_ms, frame = data.frames;
        setPoints(current=>{
          if (!finite(ms) || !finite(frame) || frame <= 0) return frame === 0 && current.length ? [] : current;
          const last = current.at(-1)?.frame;
          if (frame===last) return current;
          return [...(last!==undefined && frame<last ? [] : current.slice(-59)),{frame,ms}];
        });
      } catch { if (!life.signal.aborted) setSample({offline:true}); }
      if (!life.signal.aborted) timer = window.setTimeout(sample,1000);
    };
    void sample();
    return ()=>{ life.abort(); window.clearTimeout(timer); };
  },[controller]);
  const status = !d && !offline ? 'loading' : offline ? 'offline' : d?.status || '';
  const down = /offline|error|unavailable|failed|stopped/.test(status);
  const loading = /loading|initializing|starting|warming/.test(status);
  const stateName = down ? t('未连接') : loading ? t('加载中') : controller?.busy ? t('推理中') : t('已连接');
  const compact = [
    [t('帧耗时'),fmt(d?.frame_ms),'ms'],
    [t('解码'),fmt(d?.decode_tps,1),'tok/s'],
    ['GPU',fmt(d?.gpu_percent),'%'],
    [t('内存'),fmt(d?.memory_gib,1),'GiB'],
  ];
  const detail = [
    ...compact,[t('预填充'),fmt(d?.prefill_tps,1),'tok/s'],
    [t('上下文'),fmt(d?.context_used)+' / '+fmt(d?.context_size),'token'],
    [t('处理帧数'),fmt(d?.frames),''],
    [t('发送帧数'),fmt(chunks),''],
    [t('回复滞后'),fmt(awaiting),t('帧')],
    [t('播放缓冲'),fmt(ahead),'ms'],
    [t('音频间隙'),fmt(gaps),t('次')],
  ];
  const rows = (items:string[][])=><dl className="local-rows">{items.map(([key,value,unit])=>
    <div key={key}><dt>{key}</dt><dd>{value}{unit&&<small>{unit}</small>}</dd></div>)}</dl>;
  const state = <span className={'local-state '+(down?'off':loading?'loading':'')}><i/>{stateName}</span>;
  return <div className="local-monitor">
    <button type="button" className="local-report" aria-label={t('实时性能')} title={t('实时性能')} onClick={()=>setOpen(true)}>
      <Activity size={16} />
      {!collapsed && <><b>{t('实时性能')}</b>{state}<ArrowUpRight size={14}/></>}
    </button>
    {!collapsed && <>
      {points.length > 1 && <History points={points}/>}
      {rows(compact)}
      {down && <p role="status">{t('请启动本机推理服务。')}</p>}
    </>}
    {open && <Dialog title={t('实时性能')} onClose={()=>setOpen(false)}>
      <div className="local-detail">
        <div className="local-description">Apple M5 Pro · Metal {state}</div>
        {points.length>0 && <><History points={points}/><p>{t('最近的帧耗时采样，虚线为一秒预算。')}</p></>}
        {rows(detail)}
        {recentCallEvents().length>0 && <details className="call-events"><summary>最近通话事件</summary>
          {recentCallEvents().map((event,i)=><p key={i}>{event}</p>)}</details>}
        <p>{t('每秒刷新。GPU 为整机利用率，内存为引擎占用。音频间隙按浏览器排程记录。缺少样本时显示短横线。')}</p>
      </div>
    </Dialog>}
  </div>;
}
