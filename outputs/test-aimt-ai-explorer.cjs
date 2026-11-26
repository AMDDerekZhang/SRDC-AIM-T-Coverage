const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const sourceResults=JSON.parse(fs.readFileSync(path.join(__dirname,'aimt-space9-execution-results-data.json'),'utf8'));
const sourceDefinitions=JSON.parse(fs.readFileSync(path.join(__dirname,'aimt-test-cases-filter-data.json'),'utf8'));
const metadataPath=path.join(__dirname,'aimt-refresh-metadata.json');
const metadata=fs.existsSync(metadataPath)?JSON.parse(fs.readFileSync(metadataPath,'utf8')):{};
const expectedSnapshotContext='The embedded snapshot '+(metadata.refreshedAt?'was refreshed at '+metadata.refreshedAt+' (Asia/Shanghai)':'is dated '+(metadata.snapshotDate||'2026-11-25')+'; its precise refresh time is unavailable')+' and contains '+sourceResults.length+' result records plus '+sourceDefinitions.length+' case-definition version rows across ATM Spaces '+(metadata.spaceIds||[9]).join(', ')+'. It is context, not proof of fresh coverage.';
const fallbackResult={id:900001,caseId:800001,name:'Fixture AIM-T',v:1,r:0,status:'Failed',project:'Fixture non-MDS',release:'Fixture release',label:'Fixture label',planId:700001,planName:'Fixture plan',instance:'Fixture instance',configurationId:600001,configuration:'Board: Fixture board\nCPU: Fixture CPU\nOS: Fixture OS',date:'2026-01-01T00:00:00',tester:'Fixture',defects:[]};

// Execute the complete existing source-integrity/filter/sort/state suite on the new artifact.
const fragmentPath=globalThis.__AIMT_AI_FRAGMENT_PATH__?path.resolve(globalThis.__AIMT_AI_FRAGMENT_PATH__):path.join(__dirname,'aimt-space9-ai-explorer.fragment.html');
const tableSuiteSource=fs.readFileSync(path.join(__dirname,'test-aimt-results-filter.cjs'),'utf8').replace("path.join(__dirname,'aimt-space9-results-filter.html')",JSON.stringify(fragmentPath));
const tableSuiteModule={exports:{}};
vm.runInNewContext(tableSuiteSource,{require,module:tableSuiteModule,__dirname,console,Buffer},{filename:'full-table-suite-on-ai-explorer.cjs'});
assert.equal(tableSuiteModule.exports.passed,true);

const fragment=fs.readFileSync(fragmentPath,'utf8');
const data={};
for(const match of fragment.matchAll(/<script id="([^"]+)" type="application\/json">([\s\S]*?)<\/script>/g))data[match[1]]=match[2];
const scripts=[...fragment.matchAll(/<script>([\s\S]*?)<\/script>/g)];
assert.equal(scripts.length,1);
assert(fragment.includes('maxlength="2000"'));
assert(fragment.includes('Answers open in ChatGPT beside this page. Live ATM lookup uses your connected ATM access.'));
assert(!/\b(?:fetch|XMLHttpRequest|WebSocket)\s*\(/.test(scripts[0][1]));

class Element{
  constructor(tag='div'){this.tagName=tag;this.children=[];this.attributes={};this.listeners={};this.value='';this.textContent='';this.disabled=false;this.hidden=false;this.focused=false;}
  append(...items){for(const item of items){if(item&&typeof item==='object')item.parentElement=this;this.children.push(item);}}
  replaceChildren(...items){this.children=[];this.append(...items);}
  setAttribute(key,value){this.attributes[key]=value;}
  getAttribute(key){return this.attributes[key]??null;}
  addEventListener(type,callback){(this.listeners[type]??=[]).push(callback);}
  dispatch(type){const event={target:this,defaultPrevented:false,preventDefault(){this.defaultPrevented=true;}};return Promise.all((this.listeners[type]??[]).map(callback=>callback(event)));}
  focus(){this.focused=true;}
}
function boot(sendFollowUpMessage,saved,fixture){
  const ids=[...fragment.matchAll(/\bid="([^"]+)"/g)].map(m=>m[1]);
  const elements=Object.fromEntries(ids.map(id=>[id,new Element()]));
  for(const [id,text]of Object.entries(data))elements[id].textContent=text;
  if(fixture){elements['aimt-results-data-9'].textContent=JSON.stringify(fixture.results);elements['aimt-definitions-data-9'].textContent=JSON.stringify(fixture.definitions);}
  const buttons={};
  for(const [kind,keys]of Object.entries({results:['id','name','status','date'],definitions:['id','name','status']}))buttons[kind]=keys.map(key=>{const th=new Element('th');const button=new Element('button');button.setAttribute('data-'+kind+'-sort',key);th.append(button);return button;});
  elements['aimt-space9-explorer'].querySelectorAll=selector=>{if(selector==='[data-results-sort]')return buttons.results;if(selector==='[data-definitions-sort]')return buttons.definitions;throw Error('Unexpected selector '+selector);};
  const writes=[],globalListeners={};
  const window={openai:{widgetState:saved,setWidgetState:state=>{writes.push(state);return Promise.resolve();},sendFollowUpMessage},addEventListener:(type,callback)=>{globalListeners[type]=callback;}};
  const context=vm.createContext({window,document:{getElementById:id=>{assert(elements[id],'Unknown element '+id);return elements[id];},createElement:tag=>new Element(tag)},__AIMT_TEST__:true});
  new vm.Script(scripts[0][1],{filename:'aimt-ai-runtime.js'}).runInContext(context);
  return{model:context.__AIMT_RESULTS_MODEL__,elements,writes,globals:state=>globalListeners['openai:set_globals']({detail:{globals:{widgetState:state}}})};
}
function aiElements(app){return Object.fromEntries(['form','question','submit','example','feedback','error','open-page'].map(key=>[key,app.elements['aimt-ai-'+key+'-9']]));}
function descendants(node){return[node,...(node.children??[]).filter(child=>child&&typeof child==='object').flatMap(descendants)];}
function textOf(node){return String(node.textContent??'')+(node.children??[]).map(child=>child&&typeof child==='object'?textOf(child):String(child??'')).join('');}

module.exports=(async()=>{
  const calls=[];
  let release;
  const gate=new Promise(resolve=>{release=resolve;});
  const baseline=boot(undefined);
  assert.equal(baseline.model.results.length,sourceResults.length);assert.equal(baseline.model.definitions.length,sourceDefinitions.length);assert.equal(baseline.writes.length,0);
  const app=boot(payload=>{calls.push(payload);return gate;},undefined,sourceResults.length?undefined:{results:[fallbackResult],definitions:sourceDefinitions});
  const elements=aiElements(app);
  assert.equal(app.writes.length,0);
  assert.equal(app.model.displayDate('2026-11-20T02:37:53.22'),'20 Nov 2026 · 02:37');
  assert.equal(app.model.displayDate('2026-11-20T02:37:53+08:00'),'20 Nov 2026 · 02:37 +08:00','Timestamp offset must not be converted');
  assert.equal(app.model.displayDate('2026-11-20T02:37:53Z'),'20 Nov 2026 · 02:37 Z');
  assert.equal(app.model.displayDate(null),'Unspecified');
  assert.equal(app.model.displayDate('unrecognized source timestamp'),'unrecognized source timestamp');
  assert.equal(app.model.statusLabel('NotApplicable'),'Not Applicable');
  assert.equal(app.model.statusSlug('NotApplicable'),'not-applicable');
  assert.equal(app.model.statusSlug('Not Started'),'not-started');
  const liveConfiguration=app.model.results.find(row=>typeof row.configuration==='string'&&row.configuration.includes('Board:')&&row.configuration.includes('CPU:')&&row.configuration.includes('OS:')&&row.date);
  const configurationApp=liveConfiguration?app:boot(undefined,undefined,{results:[fallbackResult],definitions:[]});
  const configurationFixture=liveConfiguration??configurationApp.model.results[0];
  const info=configurationApp.model.configurationInfo(configurationFixture);
  assert(info.board);assert(info.os);assert(!info.summary.includes('CPU:'));assert.equal(info.fullText,configurationFixture.configuration);
  const objectInfo=app.model.configurationInfo({configuration:{Motherboard:'Example board','Operating System':'Windows 11','WLAN Modules':'RZ616'}});
  assert.equal(objectInfo.board,'Example board');assert.equal(objectInfo.os,'Windows 11');assert(objectInfo.fullText.includes('RZ616'));assert(!objectInfo.summary.includes('RZ616'));
  configurationApp.model.update('results',{search:String(configurationFixture.id)},false);
  const renderedRow=configurationApp.elements['aimt-results-body-9'].children[0];
  assert.equal(renderedRow.children[0].className,'aimt-col-result');
  assert.equal(renderedRow.children[6].className,'aimt-col-config');
  const configDetails=renderedRow.children[6].children[0];
  assert.equal(configDetails.tagName,'details');assert.equal(configDetails.className,'aimt-configuration');
  assert(textOf(configDetails.children[0]).includes(info.board));assert(textOf(configDetails.children[0]).includes(info.os));assert(!textOf(configDetails.children[0]).includes('CPU:'));
  assert.equal(configDetails.children[1].tagName,'pre');assert.equal(configDetails.children[1].textContent,configurationFixture.configuration);
  assert(textOf(configDetails).includes('Configuration '+configurationFixture.configurationId));
  const badge=descendants(renderedRow.children[7]).find(node=>String(node.className).includes('aimt-status'));
  assert(badge);assert.equal(badge.textContent,app.model.statusLabel(configurationFixture.status));assert(String(badge.className).includes('status-'+app.model.statusSlug(configurationFixture.status)));assert.equal(badge.getAttribute('aria-label'),'Status: '+app.model.statusLabel(configurationFixture.status));
  const renderedDate=descendants(renderedRow.children[8]).find(node=>node.tagName==='time');
  assert.equal(renderedDate.getAttribute('datetime'),configurationFixture.date);assert.equal(renderedDate.getAttribute('data-tooltip'),configurationFixture.date);assert.equal(renderedDate.getAttribute('aria-label'),'Executed '+configurationFixture.date);assert.equal(renderedDate.textContent,app.model.displayDate(configurationFixture.date));
  app.model.update('results',{search:''},false);
  await elements.form.dispatch('submit');
  assert.equal(calls.length,0);assert.equal(elements.error.hidden,false);assert.equal(elements.question.getAttribute('aria-invalid'),'true');
  assert(elements.error.textContent.includes('Enter a question'));
  elements.question.value=' '.repeat(5);await elements.form.dispatch('submit');assert.equal(calls.length,0);
  elements.question.value='a'.repeat(2001);await elements.form.dispatch('submit');assert.equal(calls.length,0);assert(elements.error.textContent.includes('2000'));
  await elements.example.dispatch('click');
  assert.equal(elements.question.value,'Tell me whether we have tested RZ616 on Medusa PI085');assert.equal(elements.question.focused,true);assert.equal(calls.length,0,'Example must not auto-send');assert.equal(app.writes.length,0);
  const rawQuestion='  Have we tested RZ616 on Medusa PI085?\nInclude failures, not only passed cases.  ';
  elements.question.value=rawQuestion;
  const selectedResult=app.model.results.find(row=>row.project!=='Medusa1_FP10'&&row.project!=='Unspecified')??app.model.results[0];
  const selectedProject=selectedResult.project,selectedRelease=selectedResult.release,selectedStatus=selectedResult.status;
  app.model.update('results',{project:selectedProject,release:selectedRelease,status:selectedStatus},false);
  app.model.update('definitions',{status:'Draft'},false);
  const beforeState=JSON.stringify(app.model.state());
  const first=elements.form.dispatch('submit');
  assert.equal(app.model.aiPending(),true);assert.equal(elements.submit.disabled,true);assert.equal(elements.example.disabled,true);assert.equal(elements.form.getAttribute('aria-busy'),'true');
  const second=elements.form.dispatch('submit');await second;
  assert.equal(calls.length,1,'Double-submit must be suppressed while bridge request is pending');
  const payload=calls[0];
  assert.equal(payload.title,'Ask AI about ATM testing');assert(payload.title.length<=250);
  assert(payload.prompt.includes('USER REQUEST (verbatim JSON string):\n'+JSON.stringify(rawQuestion)+'\nEND USER REQUEST'));
  assert(payload.prompt.includes('https://chatgpt.com/space/page_ee54d3a045e481919c5a6071078506ae'));
  assert(payload.prompt.includes('ATM Spaces 9 and 203 across all projects'));
  assert(payload.prompt.includes('no default Medusa or MDS project restriction'));
  assert(payload.prompt.includes(expectedSnapshotContext),'AI context must use the source counts and refresh metadata');
  assert(payload.prompt.includes('"project":'+JSON.stringify(selectedProject)));assert(payload.prompt.includes('"status":'+JSON.stringify(selectedStatus)));assert(payload.prompt.includes('"definitions":'));assert(payload.prompt.includes('"status":"Draft"'));
  assert(payload.prompt.includes('"release":'+JSON.stringify(selectedRelease)));
  assert(payload.prompt.includes('user question takes precedence'));
  assert(payload.prompt.includes('Verify fresh ATM data'));assert(payload.prompt.includes('Exhaust relevant pagination'));assert(payload.prompt.includes('configuration text filter'));assert(payload.prompt.includes('WLAN Modules'));
  assert(payload.prompt.includes('assigned or not-started'));assert(payload.prompt.includes('executed record'));assert(payload.prompt.includes('passed result'));assert(payload.prompt.includes('result IDs'));assert(payload.prompt.includes('ATM links'));
  assert(!payload.prompt.includes('Authorization'));assert(!payload.prompt.includes('Bearer '));assert(!payload.prompt.includes('X-API-Key'));assert(payload.prompt.length<10000);
  assert.equal(elements.question.value,rawQuestion,'Draft must be preserved during the handoff');
  assert.equal(app.writes.length,0,'AI question must not be persisted in shared widget state');
  release();await first;
  assert.equal(app.model.aiPending(),false);assert.equal(elements.submit.disabled,false);assert.equal(elements.example.disabled,false);assert.equal(elements.form.getAttribute('aria-busy'),'false');
  assert(elements.feedback.textContent.includes('Question sent to ChatGPT'));assert(elements.feedback.textContent.includes('beside this page'));
  assert.equal(elements.question.value,rawQuestion);assert.equal(JSON.stringify(app.model.state()),beforeState,'AI submission must not change table filters');
  app.model.update('results',{status:'Passed'});
  assert(app.writes.length>0);assert(app.writes.every(write=>!JSON.stringify(write).includes(rawQuestion)));assert(app.writes.every(write=>Buffer.byteLength(JSON.stringify(write))<16384));

  const unavailable=boot(undefined),unavailableElements=aiElements(unavailable);
  unavailableElements.question.value='Did we test this on GPT1?';await unavailableElements.form.dispatch('submit');
  assert(unavailableElements.error.textContent.includes('Open this page in ChatGPT'));assert.equal(unavailableElements['open-page'].hidden,false);assert.equal(unavailableElements.question.value,'Did we test this on GPT1?');assert.equal(unavailableElements.submit.disabled,false);assert.equal(unavailable.writes.length,0);assert.equal(unavailable.model.aiPending(),false);

  const rejected=boot(async()=>{throw new Error('PRIVATE_BACKEND_ERROR_DETAILS');}),rejectedElements=aiElements(rejected);
  rejectedElements.question.value='What is blocked on Medusa?';await rejectedElements.form.dispatch('submit');
  assert(rejectedElements.error.textContent.includes('Could not open the conversation'));assert(!rejectedElements.error.textContent.includes('PRIVATE_BACKEND_ERROR_DETAILS'));assert.equal(rejectedElements.question.value,'What is blocked on Medusa?');assert.equal(rejectedElements.submit.disabled,false);assert.equal(rejected.model.aiPending(),false);assert.equal(rejected.writes.length,0);assert.equal(rejectedElements['open-page'].hidden,false);
  const synchronous=boot(()=>{throw new Error('sync failure');}),syncElements=aiElements(synchronous);syncElements.question.value='Any recent failures?';await syncElements.form.dispatch('submit');assert.equal(synchronous.model.aiPending(),false);assert.equal(syncElements.submit.disabled,false);assert(syncElements.error.textContent.includes('Could not open'));
  rejected.globals({modelContent:{aimtExplorer:{view:'definitions',results:{project:'Source'},definitions:{status:'Released'}}}});
  assert.equal(rejectedElements.question.value,'What is blocked on Medusa?','Shared table-state events must not overwrite the local question');assert.equal(rejected.writes.length,0);
  return{passed:true,bytes:Buffer.byteLength(fragment),tableSuite:tableSuiteModule.exports,aiTests:['real bridge payload','raw freeform question','example fill without auto-send','empty and length validation','selected filter context','user scope precedence','fresh ATM verification instructions','double-submit guard','await and disabled controls','success feedback','draft retained locally','no question in shared state','missing bridge fallback','async rejection','sync error','table state preserved','no saves on initialization or AI question'],presentationTests:['semantic table cell hooks','compact board and OS summary','full expandable configuration and ID','status label and slug badges','readable timestamp without timezone conversion','raw timestamp datetime and accessible tooltip preserved'],browserVisualVerified:false};
})();
