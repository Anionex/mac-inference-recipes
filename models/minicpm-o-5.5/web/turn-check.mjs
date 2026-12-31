/** Browser smoke test for native single-turn text, vision and thinking. */
import assert from 'node:assert/strict';
import { chromium } from '../src/demo/app/playground/node_modules/playwright/index.mjs';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { parseArgs } from 'node:util';

const {values:o}=parseArgs({options:{port:{type:'string',default:'9529'},fixture:{type:'boolean',default:false}}});
assert.ok(/^\d{1,5}$/.test(o.port));
const origin='http://127.0.0.1:'+o.port;
const timestamp=new Date().toISOString().replace(/[:.]/g,'-');
const path=new URL(o.fixture?'../.runtime/validation/':'results/'+timestamp+'-turn/',import.meta.url);
await mkdir(path,{recursive:true});
const card=new URL('../benchmarks/inputs/card.jpg',import.meta.url);
const image=await readFile(card);
const prompt=async name=>JSON.parse(await readFile(new URL('../benchmarks/inputs/text-'+name+'.json',import.meta.url),'utf8')).prompt;
const cases=[['plain',await prompt('input'),false,'42'],['vision','请只写出卡片上的四位数字。',false,'7826'],['thinking',await prompt('think'),true,'29']];
const summary={protocol_fixture:o.fixture,ts:new Date().toISOString(),checks:[],issues:[]};
const events=[];
let browser,page;
try {
  const health=await fetch(origin+'/health',{signal:AbortSignal.timeout(2500),redirect:'error'});
  assert.equal(health.ok,true);summary.service=await health.json();assert.equal(summary.service.service,'minicpm-local-web');
  browser=await chromium.launch({headless:true,channel:process.env.OMNI_CHROME_CHANNEL||'chrome',
    args:['--mute-audio','--use-fake-ui-for-media-stream','--use-fake-device-for-media-stream','--disable-background-networking']});
  summary.browser=browser.version();
  page=await browser.newPage({viewport:{width:1440,height:900},locale:'zh-CN',colorScheme:'light'});
  page.setDefaultTimeout(9000);
  const button=name=>page.getByRole('button',{name,exact:true}).first();
  const snap=async name=>{await page.waitForTimeout(120);await page.screenshot({path:new URL('turn-'+name+'.png',path).pathname,animations:'disabled'})};
  page.on('pageerror',error=>summary.issues.push(error.message.slice(0,250)));
  page.on('request',req=>{
    if(![origin+'/','data:','blob:'].some(prefix=>req.url().startsWith(prefix)))summary.issues.push('External request');
  });
  page.on('websocket',ws=>{
    if(ws.url()!==origin.replace('http:','ws:')+'/v1/realtime?model=MiniCPM-o-5.5&mode=turn')summary.issues.push(ws.url());
    for(const [name,direction] of [['framesent','out'],['framereceived','in']])
      ws.on(name,frame=>events.push({t:performance.now(),direction,data:JSON.parse(frame.payload)}));
  });
  await page.goto(origin+'/');
  await button('开始对话').waitFor();
  await button('文字与图片').click();
  await page.getByRole('dialog',{name:'文字与图片'}).waitFor();
  await snap('open');
  const question=page.getByRole('textbox',{name:'输入问题'});
  const think=page.getByRole('switch',{name:'思考',exact:true});
  for(const [name,prompt,enable,expected] of cases){
    const before=events.length;
    if(name!=='plain')await button('清空本轮').click();
    if((await think.getAttribute('aria-checked')==='true')!==enable)await think.click();
    if(name==='vision'){
      await page.locator('.turn-editor input[type=file]').setInputFiles(card.pathname);
      await button('移除图片').waitFor();
    }
    await question.fill(prompt);
    await button('发送').click();
    await page.waitForFunction(()=>!document.querySelector('.local-turn [role=status]')&&
      (document.querySelector('.turn-measure')?.innerText.includes('总耗时')||document.querySelector('.turn-error')),{},{timeout:180000});
    const answer=(await page.locator('.turn-answer').textContent())||'';
    const thought=(await page.locator('.turn-thought div').allTextContents()).join('');
    const record=events.slice(before);
    const init=record.find(v=>v.data.type==='session.init')?.data;
    const request=record.find(v=>v.data.type==='input.append')?.data?.input;
    const done=record.find(v=>v.data.type==='response.done')?.data;
    summary.checks.push({name,prompt,enable,answer,thought,expected,received_metrics:done?.metrics,
      display:await page.locator('.turn-measure').innerText(),warning:await page.locator('.turn-error').allTextContents()});
    if(thought)await page.locator('.turn-thought summary').click();
    await snap(name);
    assert.equal(init?.payload.mode,'turn_based');
    assert.equal(request?.generation?.max_new_tokens,2048);
    assert.equal(request?.enable_thinking,enable);
    assert.equal(request?.tts?.enabled,false);
    assert.equal(request?.streaming,true);
    assert.equal(request?.messages[0].content.at(-1)?.text,prompt);
    if(name==='vision')assert.equal(request.messages[0].content[0].data,image.toString('base64'));
    assert.ok(done,'Missing response.done');
    assert.ok(answer.includes(expected),name+' did not include '+expected);
    assert.ok(!answer.includes('<think>')&&!answer.includes('</think>'));
    if(o.fixture&&enable){
      assert.equal(thought,'分块解析 <b>纯文本</b>');
      assert.equal(await page.locator('.turn-thought b').count(),0);
    }
    await page.waitForTimeout(350);
  }
  await page.keyboard.press('Escape');
  await button('切换深色').click();
  await button('文字与图片').click();
  await snap('dark');
  assert.ok((await page.locator('.turn-answer').innerText()).includes('29'));
  await button('清空本轮').click();
  await page.getByLabel('输出上限').fill('0');
  await question.fill('测试');
  assert.ok(await button('发送').isDisabled());
  assert.deepEqual(summary.issues,[]);
  summary.ok=true;
} catch(e){
  summary.ok=false;summary.error=String(e.stack||e).slice(0,1100);process.exitCode=1;
  if(page&&!page.isClosed()){
    summary.visible=(await page.locator('body').innerText()).slice(0,900);
    await page.screenshot({path:new URL('turn-error.png',path).pathname,animations:'disabled'}).catch(()=>{});
  }
} finally {
  await browser?.close();
  await writeFile(new URL('turn-events.jsonl',path),events.map(v=>JSON.stringify(v)+'\n').join(''));
  await writeFile(new URL('turn-summary.json',path),JSON.stringify(summary,null,2)+'\n');
  console.log(JSON.stringify({path:path.pathname,ok:summary.ok,issues:summary.issues,error:summary.error,visible:summary.visible,
    checks:summary.checks.map(v=>[v.name,v.answer.slice(0,160),v.thought.length])}));
}
