/**
 * Exercises the compiled app, media pipeline and loopback proxy with synthetic
 * media and a protocol fixture. No inference service or real device is touched.
 * Usage: node web/verify.mjs
 */
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { createServer } from 'node:http';
import { once } from 'node:events';
import { readFile, writeFile, mkdir } from 'node:fs/promises';
import { setTimeout as delay } from 'node:timers/promises';
import { chromium } from '../src/demo/app/playground/node_modules/playwright/index.mjs';
import { WebSocketServer } from '../src/demo/app/playground/node_modules/ws/wrapper.mjs';
import { calculate } from '../src/demo/app/uicard/web/local-tools.js';
import { SYSTEM_PREFIX_ZH_NO_THINK, withVideoSlot } from '../src/demo/app/shared/core/system-prefixes.js';

const destination = new URL('../.runtime/validation/',import.meta.url);
await mkdir(destination,{recursive:true});
const validation = new URL('validation/',import.meta.url);
await mkdir(validation,{recursive:true});
const examples = JSON.parse(await readFile(new URL('./examples.json',import.meta.url),'utf8'));
const output = {fixture:true, engine:false, media:'Chrome synthetic devices + generated canvas', checks:[], calls:[], issues:[]};
const count = (name,ok) => { assert.ok(ok,name); output.checks.push(name); };
const until = async (predicate,label, timeout=10000)=>{
  const end = Date.now()+timeout;
  while (Date.now() < end) {
    if (await predicate()) return;
    await delay(50);
  }
  throw new Error('Timeout: '+label);
};
const listen = async server=>{ server.listen(0,'127.0.0.1'); await once(server,'listening'); return server.address().port; };
const temporary = createServer();
const port = await listen(temporary);
await new Promise(resolve=>temporary.close(resolve));
const origin = 'http://127.0.0.1:' + port;
const gateway = createServer((req,res)=>{
  res.setHeader('content-type','application/json');
  if(req.url==='/metrics') return res.end(JSON.stringify({status:'ready',frames:Math.floor(performance.now()/1000)+1,
    frame_ms:320+output.calls.length*50,prefill_tps:103.21,decode_tps:27.21,
    context_size:16384,context_used:2048,memory_gib:12.34,gpu_percent:27.21}));
  if(req.url==='/v1/models') return res.end(JSON.stringify({data:[{id:'MiniCPM-o-5.5',object:'model'}]}));
  res.statusCode=404; res.end('{}');
});
const gatewayPort = await listen(gateway);
const wss = new WebSocketServer({server:gateway,perMessageDeflate:false});
const sockets=[];
let rejectNext=false;
const silence = Buffer.alloc(24000*4*6).toString('base64');
const steps = text=>[{kind:'text',text}];
const send = (socket,type,fields={})=>socket.send(JSON.stringify({type,...fields}));
const tool = (socket,name,args,id,base)=>{
  const data={...base,tool_call_id:id,call:{name,arguments:JSON.stringify(args)}};
  send(socket,'response.tool_call.begin',data);
  send(socket,'response.tool_call.done',data);
};
wss.on('connection',(socket,req)=>{
  sockets.push(socket);
  const call = {path:req.url, events:[], frames:[], results:[]};
  output.calls.push(call);
  socket.on('message',raw=>{
    const {type,...message}=JSON.parse(raw);
    call.events.push(type);
    if (type==='session.init'){
      call.payload = message.payload;
      if (rejectNext){
        rejectNext=false;
        send(socket,'session.closed',{reason:'session_busy'});
        socket.close(1000);
        return;
      }
      send(socket,'session.created',{session_id:'fixture-'+output.calls.length,model:{profile_id:'MiniCPM-o-5.5'},
        session_config:message.payload.config||{}});
    } else if(type==='input.append'){
      const input=message.input;
      if(input.messages){
        const content=input.messages[0].content;
        const image=content.find(v=>v.type==='image');
        const body=content.find(v=>v.type==='text')?.text;
        call.turn={...input,messages:undefined,image_bytes:image?Buffer.from(image.data,'base64').length:0,prompt:body};
        const value=image?'7826':input.enable_thinking?'29 元':'42';
        const fragments=input.enable_thinking?['<th','ink>分块解析 <b>纯文本</b></th','ink>\n',value]:[value];
        for(const text of fragments)send(socket,'response.output.delta',{kind:'text',text});
        send(socket,'response.done',{text:value,reason:'turn_end'});
        return;
      }
      const rawAudio=Buffer.from(input.audio_base64||input.audio||'','base64');
      const vision=input.video_frames||[];
      const base={input_id:input.input_id,unit_index:call.frames.length};
      call.frames.push({...base,bytes:rawAudio.length,nonzero:rawAudio.some(x=>x!==0),
        media:vision.map(frame=>Buffer.from(frame,'base64').subarray(0,3).toString('hex'))});
      if(base.unit_index===0) {
        send(socket,'response.unit.started',base);
        if (call.payload.fc_duplex){
          if (!call.payload.system.segments[0].text.includes('不允许生成 think')) {
            send(socket,'response.think.begin',base);
            send(socket,'response.think.delta',{...base,steps:steps('准备调用计算器')});
            send(socket,'response.think.end',base);
          }
          tool(socket,'calculator',{expression:'37*19'},'t1',base);
          send(socket,'response.spoken.delta',{...base,steps:steps('我来算一下。'),audio:silence});
          send(socket,'response.spoken.end',{...base,reason:vision.length?'slot_eos':'turn_eos'});
          send(socket,'response.unit.committed',base);
        } else {
          send(socket,'response.output.delta',{response_id:'fixture_resp_1',kind:'text',text:'你好，画面很清晰。'});
          send(socket,'response.output.delta',{response_id:'fixture_resp_1',kind:'audio',audio:silence});
          if(!vision.length)send(socket,'response.output.delta',{response_id:'fixture_resp_1',kind:'listen'});
        }
      }
    } else if (type==='input.tool_result') call.results.push({id:message.tool_call_id,content:JSON.parse(message.content)});
    else if (type==='input.interrupt'){
      send(socket,'response.interrupted',{through_unit:0});
      if(call.frames[0]?.media?.length) {
        // One old slot and a tail arriving after its boundary must not restart playback.
        if(call.payload.fc_duplex){
          send(socket,'response.spoken.delta',{unit_index:1,steps:steps('旧回答尾音'),audio:silence});
          send(socket,'response.spoken.end',{unit_index:2,reason:'turn_eos'});
          send(socket,'response.spoken.delta',{unit_index:2,audio:silence});
        } else {
          send(socket,'response.output.delta',{response_id:'fixture_resp_2',kind:'text',text:'旧回答尾音'});
          send(socket,'response.output.delta',{response_id:'fixture_resp_2',kind:'audio',audio:silence});
          send(socket,'response.output.delta',{response_id:'fixture_resp_3',kind:'listen'});
          send(socket,'response.output.delta',{response_id:'fixture_resp_2',kind:'audio',audio:silence});
        }
      }
      if(call.payload.fc_duplex){
        send(socket,'response.spoken.delta',{unit_index:3,steps:steps('新一轮回答'),audio:silence});
        send(socket,'response.spoken.end',{unit_index:3,reason:'turn_eos'});
      } else {
        send(socket,'response.output.delta',{response_id:'fixture_resp_4',kind:'text',text:'新一轮回答'});
        send(socket,'response.output.delta',{response_id:'fixture_resp_4',kind:'audio',audio:silence});
        send(socket,'response.output.delta',{response_id:'fixture_resp_5',kind:'listen'});
      }
    }
    else if (type==='session.close'){
      send(socket,'session.closed',{reason:'client_closed'});
      socket.close(1000);
    }
  });
});

const web=spawn(process.execPath,[new URL('serve.mjs',import.meta.url).pathname,String(port),String(gatewayPort)],{
  stdio:['ignore','pipe','inherit'],env:{...process.env,OMNI_WEB_PORT:String(port),OMNI_GATEWAY_PORT:String(gatewayPort)}});
let browser,page;
const checkLocal = url=> {
  if (![origin+'/',origin.replace('http:','ws:')+'/','data:','blob:'].some(prefix=>url.startsWith(prefix)))
    output.issues.push('external URL '+url);
};
async function setup(){
  await page?.close();
  page=await browser.newPage({viewport:{width:1440,height:900},locale:'zh-CN',colorScheme:'light'});
  page.setDefaultTimeout(8000);
  page.on('request',request=>checkLocal(request.url()));
  page.on('websocket',ws=>checkLocal(ws.url()));
  page.on('pageerror',e=>output.issues.push('pageerror '+e.message.slice(0,200)));
  page.on('console',msg=>{if(msg.type()==='error') output.issues.push('console '+msg.text().slice(0,200));});
  await page.addInitScript(()=>{
    const calls=globalThis.testMedia={started:0,stopped:0,gains:[],screen:0,tracks:[]};
    const proto=AudioBufferSourceNode.prototype;
    const start=proto.start, stop=proto.stop;
    proto.start=function(...args){if(this.buffer?.duration>0.5)calls.started++;return start.apply(this,args);};
    proto.stop=function(...args){if(this.buffer?.duration>0.5)calls.stopped++;return stop.apply(this,args);};
    const target=AudioParam.prototype.setTargetAtTime;
    AudioParam.prototype.setTargetAtTime=function(v,...args){calls.gains.push(v);return target.call(this,v,...args)};
    const devices=navigator.mediaDevices;
    if(!devices)return;
    const get=devices.getUserMedia.bind(devices);
    devices.getUserMedia=async constraints=>{
      const stream=await get(constraints);
      calls.tracks.push(...stream.getTracks());
      return stream;
    };
    // Never call the operating system's screen picker in the test.
    devices.getDisplayMedia=async ()=>{
      calls.screen++;
      const canvas=document.createElement('canvas');
      canvas.width=1280;canvas.height=720;
      const g=canvas.getContext('2d');
      const draw=()=>{
        g.fillStyle='#2c6068';g.fillRect(0,0,1280,720);
        g.fillStyle='#f4fcfc';g.font='48px sans-serif';g.fillText('本机共享屏幕测试',480,360);
        g.fillRect(Math.floor(performance.now()/10)%1100,420,160,4);
      };
      draw();
      setInterval(draw,34);
      const stream=canvas.captureStream(30);
      calls.tracks.push(...stream.getTracks());
      return stream;
    };
  });
  await page.goto(origin+'/');
  await button('开始对话').waitFor();
  await page.waitForFunction(()=>document.querySelector('.local-state')?.textContent==='已连接');
  await page.evaluate(()=>document.fonts.ready);
}
const button=text=>page.getByRole('button',{name:text,exact:true}).first();
const snap=async name=>{
  await page.waitForTimeout(220);
  await page.screenshot({path:new URL(name+'.png',destination).pathname,animations:'disabled'});
  const layout=await page.evaluate(()=>({
    width:document.documentElement.scrollWidth,height:document.documentElement.scrollHeight,
    overflowing:document.documentElement.scrollWidth>innerWidth||document.documentElement.scrollHeight>innerHeight,
  }));
  count(name+' viewport fits '+layout.width+'x'+layout.height,!layout.overflowing);
};
async function start({fc,source,config}){
  const mode=source==='mic'?'audio':'omni';
  const index=output.calls.length;
  const label=(fc?'fc':'plain')+'-'+source;
  await page.locator('.desk-start-button').click();
  await until(()=>output.calls[index]?.frames?.length,'first input '+label,14000);
  const session=output.calls[index];
  const expected=examples[mode][fc?'fc':'plain'].payload;
  const payload=session.payload;
  const query=new URL(session.path,origin).searchParams;
  assert.equal(query.get('mode'),mode);
  assert.equal(query.get('model'),'MiniCPM-o-5.5');
  assert.equal(payload.fc_duplex,fc);
  count('turn mode locked '+label,await button('文字与图片').isDisabled());
  assert.deepEqual(payload.config,config);
  if (fc){
    if(config){
      const prefix=source==='mic'?SYSTEM_PREFIX_ZH_NO_THINK:withVideoSlot(SYSTEM_PREFIX_ZH_NO_THINK);
      assert.equal(payload.system.segments[0].text,prefix);
      assert.match(payload.system.segments.at(-1).text,/主动关注画面/);
    } else assert.deepEqual(payload.system.segments,expected.system.segments);
    assert.deepEqual(payload.system.tools,expected.system.tools);
    assert.equal(payload.generate_audio,true);
    await until(()=>session.results.length,'calculator '+label);
    assert.deepEqual(session.results[0],{id:'t1',content:{expression:'37*19',result:703}});
    count('calculator card '+label,await page.locator('.uc-card-box').filter({hasText:'703'}).count()>0);
  } else {
    assert.equal(payload.system_prompt,expected.system_prompt);
    assert.equal(payload.use_tts,true);
  }
  if (mode==='omni') assert.equal(payload.max_slice_nums,expected.max_slice_nums);
  const frame=session.frames[0];
  count('PCM mono 16 kHz '+label,frame.bytes===64000);
  if(mode==='omni')count('one JPEG per unit '+label,frame.media.length===1&&frame.media[0]==='ffd8ff');
  else assert.equal(frame.media.length,0);
  await page.waitForFunction(()=>testMedia.started>0);
  count('normal end preserves queued audio '+label,await page.evaluate(()=>testMedia.stopped===0));
  if(source==='screen')count('display stream selected',await page.evaluate(()=>testMedia.screen===1));
  if(config)count('set reply gain',await page.evaluate(()=>testMedia.gains.includes(0.37)));
  await snap(label);
  const before=await page.evaluate(()=>testMedia.stopped);
  await page.locator('.cb-interrupt').click();
  await until(()=>session.events.includes('input.interrupt'),'manual interrupt '+label);
  count('local cutoff '+label,await page.evaluate(n=>testMedia.stopped>n,before));
  await page.waitForFunction(()=>testMedia.started>=2);
  count('old audio suppressed, new reply plays '+label,await page.evaluate(()=>testMedia.started===2));
  const shown=await page.locator('.call-subtitles').innerText();
  count('new reply in captions '+label,shown.includes('新一轮回答')&&!shown.includes('旧回答尾音'));
  if(fc&&!config){
    await button('推理记录').click();
    await page.getByText('准备调用计算器',{exact:false}).first().waitFor({state:'attached'});
    await snap(label+'-transcript');
    await button('切换深色').click();
    await snap(label+'-dark');
    await button('推理记录').click();
    tool(sockets[index],'get_current_time',{},'t2',{unit_index:1,input_id:'input_000001'});
    await until(()=>session.results.length>1,'date result');
    count('local time reply',/^\d\d:\d\d:\d\d$/.test(session.results[1].content.time));
    tool(sockets[index],'calculator',{expression:'1/0'},'t3',{unit_index:1,input_id:'input_000001'});
    await until(()=>session.results.length>2,'invalid expression response');
    count('local validation feedback',session.results[2].content.status==='error');
    await button('实时性能').click();
    await page.getByText('2048 / 16384',{exact:false}).waitFor();
    await snap(label+'-performance');
    await page.keyboard.press('Escape');
  }
  await until(()=>session.frames.length>1,'keeps listening '+label);
  const previous=session.frames.length;
  await page.locator('.cb-mic').click();
  await until(()=>session.frames.length>=previous+2,'muted silence '+label);
  count('mic mute keeps input cadence '+label,!session.frames.at(-1).nonzero);
  await page.locator('.cb-mic').click();
  await button('挂断通话').click();
  await until(()=>session.events.includes('session.close'),'session.close '+label);
  await until(()=>sockets[index].readyState===3,'socket closed '+label);
  await page.waitForFunction(()=>testMedia.tracks.every(t=>t.readyState==='ended'));
  if(source!=='mic')await page.locator('.cb-video:not(.on)').waitFor();
  output.checks.push('capture tracks released '+label);
  output.checks.push('hang up '+label);
}

try {
  await until(async()=>{try{return (await fetch(origin+'/health')).ok;}catch{return false;}},'web ready');
  const turnTest=spawn(process.execPath,[new URL('turn-check.mjs',import.meta.url).pathname,
    '--fixture','--port',String(port)],{stdio:'inherit'});
  const [turnStatus]=await once(turnTest,'exit');
  count('turn mode, image fidelity and streamed thought split',turnStatus===0);
  await writeFile(new URL('turn-fixture.json',validation),await readFile(new URL('turn-summary.json',destination)));
  count('same origin proxy rejection',(await fetch(origin+'/metrics',{headers:{origin:'https://invalid.example'}})).status===403);
  count('no POST uploads',(await fetch(origin+'/api/sessions/foo/upload-recording',{method:'POST'})).status===405);
  assert.equal(calculate('（１２ ÷ ３）× -1 + .5'),-3.5);
  assert.equal(calculate('0.1+0.2'),0.3);
  assert.throws(()=>calculate('Function()'));
  output.checks.push('bounded arithmetic grammar');
  browser=await chromium.launch({channel:process.env.OMNI_CHROME_CHANNEL||'chrome',headless:true,
    args:['--mute-audio','--use-fake-ui-for-media-stream','--use-fake-device-for-media-stream','--disable-background-networking']});
  output.browser=browser.version();
  await setup();
  const cdp=await page.context().newCDPSession(page);
  await cdp.send('DOM.enable'); await cdp.send('CSS.enable');
  const {root}=await cdp.send('DOM.getDocument');
  const {nodeId}=await cdp.send('DOM.querySelector',{nodeId:root.nodeId,selector:'.desk-start-button'});
  output.fonts=(await cdp.send('CSS.getPlatformFontsForNode',{nodeId})).fonts;
  count('local font loaded',output.fonts.some(font=>font.isCustomFont&&font.glyphCount>0));
  await snap('connected');
  await start({fc:true,source:'mic'});
  await setup();
  await page.locator('.cb-video').click();
  await page.locator('.cb-video.on').waitFor();
  await button('高级选项').click();
  await page.getByRole('switch',{name:'主动提醒'}).click();
  await page.getByRole('switch',{name:'允许思考 · FC'}).click();
  await button('采样').click();
  await page.getByLabel('Top K',{exact:true}).fill('0');
  count('invalid sampling blocked',await button('确认').isDisabled());
  const config={decode_mode:'sampling',temperature:0.72,top_p:0.93,top_k:40,seed:27};
  for(const [label,key] of [['Temperature','temperature'],['Top P','top_p'],['Top K','top_k'],['随机种子','seed']]){
    await page.getByLabel(label,{exact:true}).fill(String(config[key]));
  }
  await page.getByRole('slider',{name:'回复音量'}).fill('37');
  await button('确认').click();
  await button('收起高级选项').click();
  await start({fc:true,source:'camera',config});
  await setup();
  await page.locator('.cb-tools').click();
  await page.locator('.cb-tools:not(.on)').waitFor();
  await button('选择画面来源').click();
  await page.getByRole('menuitemradio',{name:'共享屏幕'}).click();
  await page.locator('.cb-video.on').waitFor();
  await start({fc:false,source:'screen'});
  await setup();
  await page.locator('.cb-tools').click();
  await page.locator('.cb-tools:not(.on)').waitFor();
  await button('高级选项').click();
  await page.locator('summary').filter({hasText:'本机录制'}).click();
  await page.getByRole('switch',{name:'录制会话',exact:true}).click();
  await button('确认').click();
  await button('收起高级选项').click();
  await start({fc:false,source:'mic'});
  await button('高级选项').click();
  await page.locator('summary').filter({hasText:'本机录制'}).click();
  const download=page.getByRole('link',{name:'下载会话录制'});
  await download.waitFor();
  const wav=await download.evaluate(async el=>{
    const bytes=await (await fetch(el.href)).arrayBuffer();
    return {bytes:bytes.byteLength,header:new TextDecoder().decode(bytes.slice(0,4))};
  });
  count('optional local recording',wav.header==='RIFF'&&wav.bytes>64000);
  await setup();
  rejectNext=true;
  await button('开始对话').click();
  await page.getByRole('alert').filter({hasText:'本机模型正在处理另一段会话'}).waitFor();
  await page.waitForFunction(()=>testMedia.tracks.every(t=>t.readyState==='ended'));
  output.checks.push('busy session feedback and release');
  assert.deepEqual(output.issues,[]);
  output.ok=true;
} catch(error) {
  output.error=String(error.stack||error).slice(0,8000);
  if(page&&!page.isClosed()){
    console.error((await page.locator('body').innerText()).slice(0,900));
    await page.screenshot({path:new URL('failure.png',destination).pathname,animations:'disabled'});
  }
  console.error(output.error);
  process.exitCode=1;
} finally {
  await browser?.close();
  web.kill('SIGTERM');
  for (const socket of sockets) socket.terminate();
  wss.close();gateway.closeAllConnections();gateway.close();
  await writeFile(new URL('verify.json',destination),JSON.stringify(output,null,2)+'\n');
  await writeFile(new URL('browser-fixture.json',validation),JSON.stringify(output,null,2)+'\n');
  console.log(JSON.stringify({ok:!!output.ok,checks:output.checks.length,issues:output.issues,calls:output.calls.map(c=>c.events)},null,2));
}
