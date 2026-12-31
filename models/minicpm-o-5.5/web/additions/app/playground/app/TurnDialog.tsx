import { useEffect, useRef, useState } from 'react';
import { ArrowUp, Check, Copy, ImagePlus, Square, Trash2, X } from 'lucide-react';
import { t } from '../shared/i18n';
import { Dialog, Toggle } from '../shared/ui/controls';
import type { SessionController } from '../shared/session/controller';
import { connectionMessage, type Generation } from '../shared/session/local';

type Picture = { name:string; url:string; width:number; height:number };
type Reply = { question:string; thought:string; answer:string; first?:number; elapsed?:number; picture?:Picture };

function splitReply(raw:string, done=false) {
  // Buffer incomplete delimiters between chunks. Render the contents as text only.
  let input=raw;
  if (!done) {
    const tail=input.slice(input.lastIndexOf('<'));
    if (tail.startsWith('<') && ['<think>','</think>'].some(tag=>tag.startsWith(tail)&&tag!==tail))
      input=input.slice(0,-tail.length);
  }
  const blocks=input.split(/(<\/?think>)/i);
  let within=input.includes('</think>') && !input.includes('<think>');
  let thought='', answer='';
  for (const block of blocks) {
    if (block.toLowerCase()==='<think>') within=true;
    else if (block.toLowerCase()==='</think>') within=false;
    else if (within) thought+=block;
    else answer+=block;
  }
  return {thought:thought.trim(),answer:answer.trim()};
}

export function TurnDialog({open,onClose,controller,maxSlices,generation}:{
  open:boolean; onClose:()=>void;controller?:SessionController|null;maxSlices:number;generation?:Generation;
}) {
  const [question,setQuestion]=useState('');
  const [picture,setPicture]=useState<Picture>();
  const [reading,setReading]=useState(false);
  const [think,setThink]=useState(true);
  const [maxTokens,setMaxTokens]=useState('2048');
  const [stage,setStage]=useState('');
  const [reply,setReply]=useState<Reply>();
  const [error,setError]=useState('');
  const [copied,setCopied]=useState(false);
  const upload=useRef<HTMLInputElement>(null);
  const text=useRef<HTMLTextAreaElement>(null);
  const socket=useRef<WebSocket|null>(null);
  const closeAfter=useRef(false);
  const cancel=useRef<()=>void>(()=>{});
  const copyTimer=useRef<number>(undefined);
  const valid=Number.isInteger(Number(maxTokens))&&Number(maxTokens)>=1&&Number(maxTokens)<=16384;
  const busy=Boolean(stage);
  useEffect(()=>{if(open)text.current?.focus();},[open]);
  useEffect(()=>()=>{window.clearTimeout(copyTimer.current);socket.current?.close();socket.current=null;},[]);
  if(!open)return null;

  async function choose(file?:File){
    if(!file||reading||busy)return;
    setReading(true);setError('');
    try{
      if(!['image/jpeg','image/png'].includes(file.type))throw new Error(t('请选择 PNG 或 JPEG 图片。'));
      const url=await new Promise<string>((resolve,reject)=>{
        const reader=new FileReader();
        reader.onload=()=>resolve(String(reader.result));
        reader.onerror=()=>reject(new Error(t('图片无法读取。')));
        reader.readAsDataURL(file);
      });
      const preview=new Image();preview.src=url;
      await preview.decode();
      setPicture({name:file.name,url,width:preview.naturalWidth,height:preview.naturalHeight});
    } catch(e) {setError(e instanceof Error?e.message:t('图片无法读取。'));}
    finally{setReading(false);}
  }

  function ask(){
    if (busy||!valid||reading||socket.current||!question.trim()&&!picture)return;
    if (controller?.busy){setError(t('请先结束通话。'));return;}
    const prompt=question.trim()||t('请描述这张图片。');
    const item={question:prompt,picture};
    const parts=[];
    if(picture)parts.push({type:'image',data:picture.url.slice(picture.url.indexOf(',')+1)});
    parts.push({type:'text',text:prompt});
    const input={input_id:'0',messages:[{role:'user',content:parts}],generation:{max_new_tokens:Number(maxTokens)},
      streaming:true,tts:{enabled:false},enable_thinking:think,image:{max_slice_nums:maxSlices}};
    closeAfter.current=false;
    setStage(t('正在连接'));setError('');setCopied(false);
    setReply({...item,answer:'',thought:''});
    const started=performance.now();
    const ws=new WebSocket('ws://'+location.host+'/v1/realtime?model=MiniCPM-o-5.5&mode=turn');
    socket.current=ws;
    let raw='',first:number|undefined,finished=false,ending=false,created=false;
    let deadline=window.setTimeout(()=>fail(t('连接本机推理服务超时。')),180000);
    const send=(event:object)=>{if (ws.readyState===WebSocket.OPEN)ws.send(JSON.stringify(event));};
    const stop=()=>{
      if(ending)return;
      ending=true;
      window.clearTimeout(deadline);
      setStage(t('正在结束'));
      if(ws.readyState===WebSocket.OPEN) {
        send({type:'session.close'});
        deadline=window.setTimeout(()=>ws.close(),2500);
      } else ws.close();
    };
    function fail(message:string){
      setError(connectionMessage(message));
      stop();
    }
    cancel.current=()=>{finished=true;stop();};
    ws.onopen=()=>{
      send({type:'session.init',payload:{mode:'turn_based',use_tts:true,
        ...(generation&&Object.keys(generation).length?{config:generation}:{})}});
    };
    ws.onmessage=(event)=>{
      if(socket.current!==ws)return;
      let msg;
      try {msg=JSON.parse(event.data);}
      catch {fail(t('收到无法读取的服务响应。'));return;}
      if(msg.type==='session.closed'){
        if(!ending&&!finished)fail(String(msg.error?.message||msg.reason||t('会话已结束')));
        ws.close();return;
      }
      if(ending)return;
      if(msg.type==='session.created'&&!created){
        created=true;
        window.clearTimeout(deadline);
        setStage(t('正在生成'));
        send({type:'input.append',input});
      } else if (msg.type==='response.output.delta'&&msg.kind==='text'){
        if(typeof msg.text==='string'&&msg.text){
          first??=Math.round(performance.now()-started);
          raw+=msg.text;
          setReply({...item,...splitReply(raw),first});
        }
      } else if(msg.type==='response.done'){
        finished=true;
        const stream=splitReply(raw,true);
        const final=splitReply(typeof msg.text==='string'?msg.text:'',true);
        const answer=final.answer||stream.answer, thought=final.thought||stream.thought;
        setReply({...item,answer,thought,first,elapsed:Math.round(performance.now()-started)});
        if(!answer)setError(t('本轮没有返回答案。可增大输出上限后重试。'));
        else {setQuestion('');setPicture(undefined);}
        stop();
      } else if(msg.type==='error'||msg.type==='session.failed') {
        fail(String(msg.error?.message||msg.message||msg.reason||t('推理失败。')));
      }
    };
    ws.onerror=()=>{if(!ending)fail(t('无法连接本机推理服务，请检查启动窗口。'));};
    ws.onclose=()=>{
      if(socket.current!==ws)return;
      window.clearTimeout(deadline);
      if(!finished&&!ending)setError(t('本机推理连接已断开，请重试。'));
      socket.current=null;
      setStage('');
      if(closeAfter.current)onClose();
    };
  }
  const close=()=>{
    if(socket.current){closeAfter.current=true;cancel.current();}
    else onClose();
  };
  const copy=async ()=>{
    try {
      await navigator.clipboard.writeText(reply?.answer||'');
      setCopied(true);
      window.clearTimeout(copyTimer.current);
      copyTimer.current=window.setTimeout(()=>setCopied(false),1800);
    } catch {setError(t('无法写入剪贴板，请选中回答后复制。'));}
  };
  return <Dialog title={t('文字与图片')} onClose={close}>
    <div className="local-turn">
      <p>{t('每次单独提问，可选一张本机图片。')}</p>
      {reply&&<section className="turn-reply" aria-label={t('本轮回答')}>
        <div className="turn-question">
          {reply.picture&&<img src={reply.picture.url} alt={t('本轮图片')}/>}
          <span>{reply.question}</span>
        </div>
        {reply.thought&&<details className="turn-thought">
          <summary>{t('思考过程')}</summary>
          <div>{reply.thought}</div>
        </details>}
        <div className="turn-answer" aria-live="polite">{reply.answer}</div>
        <div className="turn-measure">
          {stage&&<span role="status">{stage}…</span>}
          {reply.first!==undefined&&<span>{t('首段')} {reply.first} ms</span>}
          {reply.elapsed!==undefined&&<span>{t('总耗时')} {reply.elapsed} ms</span>}
          {!busy&&!picture&&!question&&<button className="text-button" onClick={()=>{
            setQuestion(reply.question);setPicture(reply.picture);text.current?.focus();
          }}>{t('重新编辑')}</button>}
          {reply.answer&&<button type="button" onClick={()=>void copy()} className="text-button">
            {copied?<Check size={14}/>:<Copy size={14}/>}{copied?t('已复制'):t('复制回答')}</button>}
        </div>
      </section>}
      <div className="turn-editor" onDragOver={e=>e.preventDefault()} onDrop={e=>{e.preventDefault();void choose(e.dataTransfer.files[0]);}}>
        {picture&&<div className="turn-picture">
          <img src={picture.url} alt={picture.name}/>
          <span>{picture.name}<small>{picture.width} × {picture.height}</small></span>
          <button aria-label={t('移除图片')} className="icon-button" onClick={()=>setPicture(undefined)} disabled={busy}><X size={16}/></button>
        </div>}
        <textarea ref={text} aria-label={t('输入问题')} value={question} disabled={busy} rows={3}
          placeholder={t('输入问题，或拖入、粘贴一张图片')}
          onChange={e=>setQuestion(e.target.value)}
          onPaste={e=>{const file=e.clipboardData.files[0];if(file){e.preventDefault();void choose(file);}}}
          onKeyDown={e=>{if(e.key==='Enter'&&(e.metaKey||e.ctrlKey)&&!e.nativeEvent.isComposing){e.preventDefault();ask();}}}/>
        <div className="turn-actions">
          <input type="file" aria-label={t('选择图片')} ref={upload} accept="image/jpeg,image/png" hidden
            onChange={e=>{void choose(e.target.files?.[0]);e.target.value='';}}/>
          <button type="button" className="turn-add" disabled={busy||reading} onClick={()=>upload.current?.click()}>
            <ImagePlus size={17}/>{reading?t('读取中…'):picture?t('更换图片'):t('添加图片')}
          </button>
          <Toggle label={t('思考')} checked={think} onChange={setThink} disabled={busy}/>
          <label className="turn-limit">{t('输出上限')}
            <input type="number" min={1} max={16384} step={1} value={maxTokens} onChange={e=>setMaxTokens(e.target.value)} disabled={busy}/>
          </label>
          {busy?<button className="secondary-button" onClick={()=>cancel.current()}><Square size={13}/>{t('停止')}</button>
            :<button className="primary-button" disabled={!valid||reading||(!question.trim()&&!picture)} onClick={ask} title="⌘ Enter">
              <ArrowUp size={16}/>{t('发送')}</button>}
        </div>
      </div>
      {!valid&&<p className="turn-error" role="alert">{t('输出上限应为 1 到 16384 的整数。')}</p>}
      {error&&<p className="turn-error" role="alert">{error}</p>}
      {(picture||question||reply)&&<button className="turn-reset" disabled={busy} onClick={()=>{
        setReply(undefined);setQuestion('');setPicture(undefined);setError('');text.current?.focus();
      }}><Trash2 size={13}/>{t('清空本轮')}</button>}
    </div>
  </Dialog>;
}
