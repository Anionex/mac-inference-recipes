import fs from 'node:fs';
import { SYSTEM_PREFIX_ZH_THINK, withVideoSlot } from '../src/demo/app/shared/core/system-prefixes.js';
const tools = JSON.parse(fs.readFileSync(new URL('tools.json', import.meta.url)));
const settings = JSON.parse(fs.readFileSync(new URL('../src/demo/app/playground/server/cases.json', import.meta.url)));
const task = '你是一个本地实时语音助手。用简洁自然的中文交流，允许用户随时打断。需要知道当前日期或时间时，一定调用 get_current_time。涉及计算时，一定调用 calculator。拿到工具返回结果后，再准确地告诉用户。';
const data = {};
for (const video of [false,true]) {
  const prefix = video ? withVideoSlot(SYSTEM_PREFIX_ZH_THINK) : SYSTEM_PREFIX_ZH_THINK;
  const mode = video ? 'omni' : 'audio';
  const system_prompt = settings.cases[video?'video-duplex':'audio-duplex'].presets.find(x=>x.id==='chinese_call').settings.systemPrompt;
  data[mode] = {
    fc: {type:'session.init', payload:{fc_duplex:true,system:{segments:[{kind:'text',text:prefix},{kind:'text',text:task}], tools},generate_audio:true,...(video && {max_slice_nums:2})}},
    plain: {type:'session.init', payload:{system_prompt, fc_duplex:false, use_tts:true,...(video && {max_slice_nums:2})}},
  };
}
fs.writeFileSync(new URL('examples.json',import.meta.url), JSON.stringify(data, null, 2)+'\n');
