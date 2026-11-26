const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');

const template=fs.readFileSync(path.join(__dirname,'aimt-dashboard-shell.template.html'),'utf8');
const scripts=[...template.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(match=>match[1]);
assert(scripts.length,'Dashboard shell script is missing');
const shellScript=scripts.at(-1);
new vm.Script(shellScript,{filename:'aimt-dashboard-refresh-runtime.js'});
const storageKey='aimt-refresh-ui-v1';
const privateDraft='Have we tested RZ616 on Medusa PI085?\nKeep this local draft exactly.';
const expectedWidgetState={modelContent:{aimtExplorer:{view:'definitions',results:{search:'RZ616',project:'GPT1_FP8',release:'DQ7',plan:'321432',status:'Failed',sortKey:'id',sortDirection:'desc',page:2},definitions:{search:'BIOS',status:'Draft',tool:'DashCli',feature:'KVM',sortKey:'name',sortDirection:'asc',page:3}}},privateContent:null};
const refreshedAt='2026-11-26T01:23:45+08:00';
function event(type,properties={}){return{type,defaultPrevented:false,preventDefault(){this.defaultPrevented=true;},...properties};}
class Element{
  constructor(dataset={}){this.dataset=dataset;this.listeners={};this.value='';this.open=false;this.hidden=false;this.disabled=false;this.textContent='';this.attributes={};this.children=[];this.parentElement=null;this.classList={toggle:()=>{}};}
  addEventListener(type,callback){(this.listeners[type]??=[]).push(callback);}
  dispatchEvent(evt){if(!evt.target)evt.target=this;evt.currentTarget=this;for(const callback of this.listeners[evt.type]??[])callback(evt);if(evt.bubbles&&this.parentElement)this.parentElement.dispatchEvent(evt);return !evt.defaultPrevented;}
  setAttribute(key,value){this.attributes[key]=String(value);}
  getAttribute(key){return this.attributes[key]??null;}
  removeAttribute(key){delete this.attributes[key];}
  scrollIntoView(){this.scrolled=true;}
  append(...children){for(const child of children){if(child.parentElement){const index=child.parentElement.children.indexOf(child);if(index>=0)child.parentElement.children.splice(index,1);}child.parentElement=this;this.children.push(child);}}
  focus(){this.focused=true;}
}
async function flush(){for(let i=0;i<12;i++)await Promise.resolve();}
function response(body,{status=200}={}){return{ok:status>=200&&status<300,status,json:async()=>body,text:async()=>JSON.stringify(body),headers:{get:()=> 'application/json'}};}
function boot({protocol='http:',search='',fetchImpl,savedStorage={},widgetState=expectedWidgetState,restoreDraft=privateDraft}={}){
  let now=0,nextTimer=1;
  const baseTime=Date.parse('2026-11-26T00:00:00Z');
  const timers=new Map();
  const setTimeoutFake=(callback,delay=0)=>{const id=nextTimer++;timers.set(id,{callback,at:now+Math.max(0,Number(delay)||0),interval:0});return id;};
  const setIntervalFake=(callback,delay=0)=>{const id=nextTimer++;timers.set(id,{callback,at:now+Math.max(1,Number(delay)||1),interval:Math.max(1,Number(delay)||1)});return id;};
  const clearTimer=id=>timers.delete(id);
  class FakeDate extends Date{constructor(...args){super(...(args.length?args:[baseTime+now]));}static now(){return baseTime+now;}}
  const elements={};
  const ids=['aimt-refresh-button','aimt-refresh-status','aimt-refresh-metadata-9','aimt-view-9','aimt-results-status-9','aimt-results-panel-9','original-plan-details','aimt-space9-explorer','aimt-ai-window','aimt-ai-window-body','aimt-ai-minimize','aimt-ai-close','aimt-ai-launcher','aimt-ai-form-9','aimt-ai-question-9'];
  for(const kind of ['results','definitions'])for(const key of ['search','space','project','release','plan','status','sortKey','sortDirection','page','tool','feature'])ids.push('aimt-'+kind+'-'+key+'-9');
  for(const id of new Set(ids))elements[id]=new Element();
  elements['aimt-refresh-button'].textContent='Refresh';
  elements['aimt-refresh-metadata-9'].textContent=JSON.stringify({refreshedAt:'2026-11-25T16:00:00+08:00',snapshotDate:'2026-11-25'});
  const question=elements['aimt-ai-question-9'];question.value=restoreDraft;
  const nav=['overview','results','definitions','ai','review'].map(name=>new Element({nav:name,...(['results','definitions'].includes(name)?{viewTarget:name}:{}),...(name==='review'?{openDetails:'original-plan-details'}:{})}));
  const aiSection=new Element();elements['aimt-space9-explorer'].append(aiSection);aiSection.append(elements['aimt-ai-form-9']);elements['aimt-ai-form-9'].append(question);elements['aimt-ai-window'].append(elements['aimt-ai-window-body']);
  const storage=new Map(Object.entries(savedStorage));
  const storageWrites=[];
  const sessionStorage={getItem:key=>storage.get(key)??null,setItem:(key,value)=>{storage.set(key,String(value));storageWrites.push({key,value:String(value)});},removeItem:key=>storage.delete(key),clear:()=>storage.clear()};
  const assigned=[],reloads=[],historyWrites=[],fetchCalls=[],widgetWrites=[],windowListeners={};
  const initialHref=protocol==='file:'?'file:///C:/AIM-TCoverage/outputs/SRDC-AIMT-Coverage.html'+search:'http://127.0.0.1:8779/'+search;
  const location={protocol,hostname:protocol==='file:'?'':'127.0.0.1',href:initialHref,search,origin:protocol==='file:'?'null':'http://127.0.0.1:8779',pathname:protocol==='file:'?'/C:/AIM-TCoverage/outputs/SRDC-AIMT-Coverage.html':'/',hash:'',assign:url=>assigned.push(String(url)),reload:()=>reloads.push({at:now,status:elements['aimt-refresh-status'].textContent})};
  const history={replaceState:(state,title,url)=>{historyWrites.push({state,title,url:String(url)});const next=new URL(String(url),location.href);location.href=next.href;location.search=next.search;location.hash=next.hash;location.pathname=next.pathname;}};
  const applyWidgetState=snapshot=>{
    const value=snapshot?.modelContent?.aimtExplorer??snapshot?.aimtExplorer;
    if(!value)return;
    elements['aimt-view-9'].value=value.view??'results';
    for(const kind of ['results','definitions'])for(const [key,item]of Object.entries(value[kind]??{})){const input=elements['aimt-'+kind+'-'+key+'-9'];if(input)input.value=String(item);}
  };
  applyWidgetState(widgetState);
  const window={location,history,sessionStorage,matchMedia:()=>({matches:true}),openai:{widgetState:JSON.parse(JSON.stringify(widgetState)),setWidgetState:snapshot=>{widgetWrites.push(snapshot);window.openai.widgetState=snapshot;applyWidgetState(snapshot);return Promise.resolve();}},addEventListener:(type,callback)=>{(windowListeners[type]??=[]).push(callback);},dispatchEvent:evt=>{if(evt.type==='openai:set_globals'&&evt.detail?.globals?.widgetState){window.openai.widgetState=evt.detail.globals.widgetState;applyWidgetState(evt.detail.globals.widgetState);}for(const callback of windowListeners[evt.type]??[])callback(evt);return true;}};
  const fetchMock=fetchImpl===null?undefined:async(url,options={})=>{fetchCalls.push({url:String(url),options,at:now});return(fetchImpl??(async()=>response({state:'refreshing',message:'Refreshing from ATM'})))(url,options,fetchCalls);};
  window.fetch=fetchMock;window.setTimeout=setTimeoutFake;window.clearTimeout=clearTimer;window.setInterval=setIntervalFake;window.clearInterval=clearTimer;
  const document={activeElement:new Element(),querySelectorAll:selector=>selector==='[data-nav]'?nav:[],querySelector:selector=>selector==='.aimt-ai-section'?aiSection:null,getElementById:id=>elements[id]??null};
  class EventMock{constructor(type,options={}){Object.assign(this,event(type,options));}}
  class CustomEventMock extends EventMock{constructor(type,options={}){super(type,options);this.detail=options.detail;}}
  class AbortControllerMock{constructor(){this.signal={aborted:false};}abort(){this.signal.aborted=true;}}
  window.AbortController=AbortControllerMock;
  const context=vm.createContext({document,window,location,history,sessionStorage,fetch:fetchMock,Event:EventMock,CustomEvent:CustomEventMock,AbortController:AbortControllerMock,URL,URLSearchParams,Date:FakeDate,performance:{now:()=>now},setTimeout:setTimeoutFake,clearTimeout:clearTimer,setInterval:setIntervalFake,clearInterval:clearTimer,console,__AIMT_DASHBOARD_TEST__:true,__AIMT_REFRESH_TEST__:true});
  vm.runInContext(shellScript,context,{filename:'aimt-dashboard-refresh-runtime.js'});
  async function advance(milliseconds){const target=now+milliseconds;let iterations=0;await flush();while(true){let chosen;for(const [id,timer]of timers)if(timer.at<=target&&(!chosen||timer.at<chosen.timer.at))chosen={id,timer};if(!chosen)break;if(++iterations>1000)throw Error('Timer loop did not settle');now=chosen.timer.at;timers.delete(chosen.id);if(chosen.timer.interval)timers.set(chosen.id,{...chosen.timer,at:now+chosen.timer.interval});chosen.timer.callback();await flush();}now=target;await flush();}
  return{elements,window,context,storage,storageWrites,assigned,reloads,historyWrites,fetchCalls,widgetWrites,timers,advance,click:()=>{elements['aimt-refresh-button'].dispatchEvent(event('click'));},now:()=>now};
}
function pathname(url){return new URL(url,'http://127.0.0.1:8779').pathname;}
function header(options,name){const headers=options.headers??{};if(typeof headers.get==='function')return headers.get(name);const key=Object.keys(headers).find(key=>key.toLowerCase()===name.toLowerCase());return key?headers[key]:undefined;}
function posts(app){return app.fetchCalls.filter(call=>(call.options.method??'GET').toUpperCase()==='POST');}
function gets(app){return app.fetchCalls.filter(call=>(call.options.method??'GET').toUpperCase()==='GET');}
function assertNoCredentialOrDraftRequests(app){for(const call of app.fetchCalls){assert(!Object.keys(call.options.headers??{}).some(key=>/authorization|api.key/i.test(key)));const data=JSON.stringify(call.options);assert(!data.includes('Bearer '));assert(!data.includes(privateDraft));}}

module.exports=(async()=>{
  const checks=[];
  let statusReads=0;
  const success=boot({fetchImpl:async(url,options)=>{
    if((options.method??'GET').toUpperCase()==='POST')return response({state:'refreshing',message:'Reading current ATM records…'});
    statusReads++;
    return response(statusReads===1?{state:'refreshing',message:'Refreshing case definitions…'}:{state:'complete',message:'ATM snapshot refreshed successfully.',lastRefreshed:refreshedAt,counts:{results:1140,caseVersions:573}});
  }});
  assert.equal(success.fetchCalls.length,0,'Opening the dashboard must not refresh implicitly');
  success.elements['aimt-ai-minimize'].dispatchEvent(event('click'));
  success.elements['aimt-results-space-9'].value='203';
  assert.equal(success.elements['aimt-ai-window'].getAttribute('data-window-state'),'minimized');
  success.click();success.click();await flush();
  assert.equal(posts(success).length,1,'Duplicate clicks must not start concurrent refresh jobs');
  assert.equal(pathname(posts(success)[0].url),'/api/refresh');
  assert.match(String(header(posts(success)[0].options,'Content-Type')),/^application\/json/);
  assert.equal(header(posts(success)[0].options,'X-Requested-With'),'AIM-TCoverage');
  assert.equal(success.elements['aimt-refresh-button'].disabled,true);
  assert.match(success.elements['aimt-refresh-button'].textContent,/refreshing/i);
  assert.equal(success.reloads.length,0);
  await success.advance(1499);assert.equal(gets(success).length,0,'First status poll must wait1500ms');
  await success.advance(1);assert.equal(gets(success).length,1);assert.equal(pathname(gets(success)[0].url),'/api/status');assert.equal(gets(success)[0].options.cache,'no-store');
  assert.equal(success.reloads.length,0,'A refreshing response must not reload the page');
  await success.advance(1500);
  assert.equal(gets(success).length,2);assert.equal(success.reloads.length,1,'Reload only after complete');
  assert(success.storage.has(storageKey),'Successful refresh must preserve the current UI before reloading');
  const saved=success.storage.get(storageKey);
  assert(saved.includes(privateDraft.split('\n')[0]));assert(saved.includes('GPT1_FP8'));assert(saved.includes('minimized'));
  assert(!saved.includes('Bearer '));
  assert(success.reloads[0].status.includes('ATM snapshot refreshed successfully.'));
  assert(success.widgetWrites.every(value=>!JSON.stringify(value).includes(privateDraft)),'Question drafts must not enter shared widget state');
  assertNoCredentialOrDraftRequests(success);
  checks.push('one refresh POST with required JSON/client headers','single concurrent frontend request','1500ms no-store polling','no reload before complete','backend status message','UI saved only on completion','private draft excluded from network and widget state');

  const blankState={modelContent:{aimtExplorer:{view:'results',results:{search:'',project:'',release:'',plan:'',status:'',page:1},definitions:{search:'',status:'',tool:'',feature:'',page:1}}},privateContent:null};
  const restored=boot({savedStorage:{[storageKey]:saved},widgetState:blankState,restoreDraft:''});
  await flush();
  assert.equal(restored.storage.has(storageKey),false,'Restore data must be consumed once');
  assert.equal(restored.elements['aimt-ai-question-9'].value,privateDraft);
  assert.equal(restored.elements['aimt-view-9'].value,'definitions');
  assert.equal(restored.elements['aimt-results-project-9'].value,'GPT1_FP8');
  assert.equal(restored.elements['aimt-results-space-9'].value,'203');
  assert.equal(restored.elements['aimt-results-status-9'].value,'Failed');
  assert.equal(restored.elements['aimt-definitions-search-9'].value,'BIOS');
  assert.equal(restored.elements['aimt-ai-window'].getAttribute('data-window-state'),'minimized');
  assert.equal(restored.fetchCalls.length,0,'Restoring UI must not start a second refresh');
  assert(restored.widgetWrites.every(value=>!JSON.stringify(value).includes(privateDraft)));
  checks.push('one-use local UI restore','filters and active view restored','exact multiline draft restored locally','AI window state restored');

  const failed=boot({fetchImpl:async(url,options)=>response((options.method??'GET').toUpperCase()==='POST'?{state:'refreshing',message:'Reading ATM'}:{state:'error',message:'ATM temporarily unavailable',error:'upstream service unavailable'})});
  failed.click();await flush();await failed.advance(1500);
  assert.equal(failed.reloads.length,0);assert.equal(failed.elements['aimt-refresh-button'].disabled,false);assert.equal(failed.elements['aimt-refresh-button'].textContent,'Refresh');
  assert(failed.elements['aimt-refresh-status'].textContent.includes('ATM temporarily unavailable'));
  assert.equal(failed.storage.has(storageKey),false);
  await failed.advance(10000);assert.equal(failed.reloads.length,0);assert(failed.elements['aimt-refresh-status'].textContent.includes('ATM temporarily unavailable'),'Error must remain visible after the button resets');
  checks.push('backend error remains visible','failure re-enables Refresh without reload');

  const rejected=boot({fetchImpl:async()=>{throw Error('Network unavailable');}});rejected.click();await flush();
  assert.equal(rejected.reloads.length,0);assert.equal(rejected.elements['aimt-refresh-button'].disabled,false);assert.equal(rejected.elements['aimt-refresh-button'].textContent,'Refresh');assert(rejected.elements['aimt-refresh-status'].textContent.length>0);
  const missingFetch=boot({fetchImpl:null});assert.doesNotThrow(()=>missingFetch.click());await flush();assert.equal(missingFetch.reloads.length,0);assert.equal(missingFetch.elements['aimt-refresh-button'].disabled,false);assert(missingFetch.elements['aimt-refresh-status'].textContent.length>0);
  checks.push('network rejection recovery','missing fetch does not crash');

  const timeout=boot({fetchImpl:async()=>response({state:'refreshing',message:'Reading ATM records'})});timeout.click();await flush();await timeout.advance(899999);assert.equal(timeout.elements['aimt-refresh-button'].disabled,true);await timeout.advance(1);
  assert.equal(timeout.reloads.length,0);assert.equal(timeout.elements['aimt-refresh-button'].disabled,false);assert.equal(timeout.elements['aimt-refresh-button'].textContent,'Refresh');assert.match(timeout.elements['aimt-refresh-status'].textContent,/timed?\s*out|timeout|five|5\s*min|still running/i);
  checks.push('fifteen-minute timeout without reload');

  const hungPost=boot({fetchImpl:()=>new Promise(()=>{})});hungPost.click();await flush();await hungPost.advance(29999);assert.equal(hungPost.elements['aimt-refresh-button'].disabled,true);await hungPost.advance(1);
  assert.equal(hungPost.reloads.length,0);assert.equal(hungPost.elements['aimt-refresh-button'].disabled,false);assert.equal(hungPost.elements['aimt-refresh-button'].textContent,'Refresh');assert.match(hungPost.elements['aimt-refresh-status'].textContent,/timed?\s*out|timeout|30|did not respond/i);assert.equal(posts(hungPost)[0].options.signal.aborted,true);assert.equal(hungPost.storage.has(storageKey),false);
  const hungStatus=boot({fetchImpl:(url,options)=>(options.method??'GET').toUpperCase()==='POST'?Promise.resolve(response({state:'refreshing',message:'Reading ATM'})):new Promise(()=>{})});hungStatus.click();await flush();await hungStatus.advance(1500);assert.equal(gets(hungStatus).length,1);await hungStatus.advance(30000);
  assert.equal(hungStatus.reloads.length,0);assert.equal(hungStatus.elements['aimt-refresh-button'].disabled,false);assert.match(hungStatus.elements['aimt-refresh-status'].textContent,/timed?\s*out|timeout|30|did not respond/i);assert.equal(gets(hungStatus)[0].options.signal.aborted,true);
  const hungJson=boot({fetchImpl:async()=>({ok:true,status:200,json:()=>new Promise(()=>{})})});hungJson.click();await flush();await hungJson.advance(30000);assert.equal(hungJson.reloads.length,0);assert.equal(hungJson.elements['aimt-refresh-button'].disabled,false);assert.match(hungJson.elements['aimt-refresh-status'].textContent,/timed?\s*out|timeout|30|did not respond/i);
  checks.push('hung POST request aborts after30seconds','hung status request aborts after30seconds','hung JSON body is also bounded');

  const localFile=boot({protocol:'file:'});localFile.click();await flush();
  assert.deepEqual(localFile.assigned,['http://127.0.0.1:8779/?refresh=1']);assert.equal(localFile.fetchCalls.length,0);assert.equal(localFile.reloads.length,0);
  checks.push('file protocol hands off to local HTTP service without fetch');

  const auto=boot({search:'?refresh=1&keep=this',fetchImpl:async()=>response({state:'refreshing',message:'Reading ATM'})});await flush();
  assert.equal(posts(auto).length,1);assert(auto.historyWrites.length>0);assert.equal(new URL(auto.window.location.href).searchParams.has('refresh'),false);assert.equal(new URL(auto.window.location.href).searchParams.get('keep'),'this');
  assertNoCredentialOrDraftRequests(auto);
  checks.push('HTTP refresh query runs once and is removed without losing other query parameters');
  return{passed:true,source:'outputs/aimt-dashboard-shell.template.html',checks,browserVisualVerified:false};
})();
