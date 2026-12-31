import { cpSync, readFileSync, writeFileSync, rmSync, renameSync, existsSync } from 'node:fs';
const root = new URL('./',import.meta.url);
const app = new URL('../src/demo/app/playground/',root);
const read = u=>JSON.parse(readFileSync(u,'utf8'));
const examples = read(new URL('examples.json',root));
const cn = examples.audio.fc.payload.system.segments[1].text;
const en = 'You are a local voice assistant. Respond naturally and briefly. Allow interruptions. Always call get_current_time for the local date or time and calculator for arithmetic. Wait for the result before giving the answer.';
const tools = read(new URL('tools.json',root));
const system = text=>({system:{segments:[{kind:'text',text}],tools}});
const paths = {
  '/api/experience-bootstrap': {},
  '/api/settings-presets': {defaultPreset:'local',applyDefaultPresetOnce:true,presets:[
    {id:'local',label:'本机双工',language:'zh',toggles:{tools:true,camera:false},
     settings:{generateAudio:true,audioGapDiagnostics:true,sessionCadenceBoard:true,debugSidePanel:false,recordSession:false}}
  ]},
  '/api/demos/uicard/defaults': {default_quick_setting:'uicard',uicard_presets:{uicard:system(cn),uicard_en:system(en)}},
};
const catalog = read(new URL('server/cases.json',app));
for(const [id,config] of Object.entries(catalog.cases)) {
  const defaults = Object.fromEntries(Object.entries(config.settings_schema).map(([k,s])=>[k,s.default]));
  paths['/api/demos/playground/cases/'+id+'/defaults'] = {schema_version:1,case_id:id,...config,defaults:{...defaults,recordSession:false}};
}
const dist = new URL('dist/',root);
const next = new URL('dist.next/',root);
const prev = new URL('dist.prev/',root);
rmSync(next,{recursive:true,force:true});
cpSync(new URL('dist/',app),next,{recursive:true});
writeFileSync(new URL('config.json',next),JSON.stringify({revision:'1cd6e512756251bbb548564bae31547052ab6af6',paths},null,2));
rmSync(prev,{recursive:true,force:true});
if(existsSync(dist)) renameSync(dist,prev);
try { renameSync(next,dist); }
catch(e) { if(existsSync(prev)) renameSync(prev,dist); throw e; }
rmSync(prev,{recursive:true,force:true});
