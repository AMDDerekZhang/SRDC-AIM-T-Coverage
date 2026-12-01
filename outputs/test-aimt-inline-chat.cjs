const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');

const shell=fs.readFileSync(path.join(__dirname,'aimt-dashboard-shell.template.html'),'utf8');
const fragment=fs.readFileSync(path.join(__dirname,'aimt-space9-ai-explorer.template.html'),'utf8');
const shellScript=[...shell.matchAll(/<script>([\s\S]*?)<\/script>/g)].at(-1)?.[1];
assert(shellScript,'The standalone dashboard runtime is required');
assert(/id="aimt-ai-transcript"[^>]*role="log"/.test(shell),'The inline conversation must be a live transcript log');
const formStart=fragment.indexOf("  const aiForm=document.getElementById('aimt-ai-form-9');");
const formEnd=fragment.indexOf('  renderAll();',formStart);
assert(formStart>=0&&formEnd>formStart,'The original AI form runtime must remain available');
const formScript='(()=>{const state=globalThis.__INLINE_STATE__;'+fragment.slice(formStart,formEnd).replace('__SNAPSHOT_CONTEXT__',JSON.stringify('The snapshot is a test fixture.'))+';globalThis.__AIMT_INLINE_FORM_MODEL__={submitAiQuestion,aiPending:()=>aiPending};})();';
new vm.Script(shellScript);
new vm.Script(formScript);

const question='Have we tested RZ616 on Medusa PI085?\nUse actual module evidence.';
const selectedState={view:'definitions',results:{search:'RZ616',project:'Medusa',release:'PI085',plan:'297198',status:'Passed'},definitions:{search:'BIOS',status:'Draft',tool:'DashCli',feature:'KVM'}};
function event(type,options={}){return{type,defaultPrevented:false,preventDefault(){this.defaultPrevented=true;},...options};}
class Element{
  constructor(tag='div'){this.tagName=tag.toUpperCase();this.children=[];this.attributes={};this.listeners={};this.dataset={};this.value='';this._text='';this.hidden=false;this.disabled=false;this.className='';this.parentElement=null;this.classList={toggle:()=>{}};}
  get textContent(){return this._text+this.children.map(node=>typeof node==='string'?node:node.textContent).join('');}
  set textContent(value){this._text=String(value);this.children=[];}
  replaceChildren(...nodes){this.textContent='';this.append(...nodes);}
  set innerHTML(_){throw new Error('Chat content must not use innerHTML');}
  append(...nodes){for(const node of nodes){if(node&&typeof node==='object'){if(node.parentElement){const previous=node.parentElement.children.indexOf(node);if(previous>=0)node.parentElement.children.splice(previous,1);}node.parentElement=this;}this.children.push(node);}}
  setAttribute(key,value){this.attributes[key]=String(value);}
  getAttribute(key){return this.attributes[key]??null;}
  removeAttribute(key){delete this.attributes[key];}
  addEventListener(type,handler){(this.listeners[type]??=[]).push(handler);}
  dispatchEvent(evt){evt.target??=this;evt.currentTarget=this;for(const handler of this.listeners[evt.type]??[])handler(evt);return !evt.defaultPrevented;}
  focus(){this.focused=true;}
  scrollIntoView(){this.scrolled=true;}
  click(){this.dispatchEvent(event('click'));}
  remove(){if(this.parentElement){const index=this.parentElement.children.indexOf(this);if(index>=0)this.parentElement.children.splice(index,1);this.parentElement=null;}}
}
class Transcript extends Element{
  constructor(){super();this.clientHeight=240;this.position=0;}
  heightOf(message){return message.hidden?0:48+20*Math.floor(message.textContent.length/80);}
  get scrollHeight(){return this.children.reduce((height,message)=>height+this.heightOf(message),0);}
  get scrollTop(){return this.position;}
  set scrollTop(value){this.position=Math.max(0,Math.min(value,this.scrollHeight-this.clientHeight));}
  getBoundingClientRect(){return {top:90,bottom:90+this.clientHeight};}
  append(...messages){
    super.append(...messages);
    for(const message of messages)message.getBoundingClientRect=()=>{
      const previous=this.children.slice(0,this.children.indexOf(message));
      const top=this.getBoundingClientRect().top-this.scrollTop+previous.reduce((height,row)=>height+this.heightOf(row),0);
      return {top,bottom:top+this.heightOf(message)};
    };
  }
}
function descendants(node){return[node,...node.children.filter(item=>item&&typeof item==='object').flatMap(descendants)];}
function byClass(node,name){return descendants(node).filter(item=>String(item.className).split(/\s+/).includes(name));}
function response(body,{status=200,json}={}){return{ok:status>=200&&status<300,status,json:json??(async()=>body)};}
async function flush(){for(let i=0;i<16;i++)await Promise.resolve();}
function boot({protocol='http:',hostname='127.0.0.1',fetchImpl,withForm=true,summaryGroups}={}){
  const elements={};
  const ids=['aimt-ai-window','aimt-ai-window-body','aimt-ai-minimize','aimt-ai-close','aimt-ai-launcher','aimt-ai-transcript','aimt-ai-welcome','aimt-ai-form-9','aimt-ai-question-9','aimt-ai-submit-9','aimt-ai-example-9','aimt-ai-feedback-9','aimt-ai-error-9','aimt-ai-open-page-9','aimt-ai-help-9','aimt-view-9','aimt-space9-explorer'];
  for(const id of ids)elements[id]=new Element();
  if(summaryGroups){
    for(const name of ['data','search','table','count','prev','next'])elements['aimt-project-summary-'+name]=new Element();
    elements['aimt-project-summary-data'].textContent=JSON.stringify(summaryGroups);
  }
  elements['aimt-ai-transcript']=new Transcript();
  elements['aimt-ai-question-9'].value=question;
  elements['aimt-ai-submit-9'].textContent='Ask Me';
  elements['aimt-ai-welcome'].textContent='Ask about test coverage. Your answer will appear here.';
  elements['aimt-ai-transcript'].setAttribute('role','log');
  elements['aimt-ai-transcript'].append(elements['aimt-ai-welcome']);
  elements['aimt-ai-window'].append(elements['aimt-ai-window-body']);
  elements['aimt-ai-window-body'].append(elements['aimt-ai-transcript']);
  const aiSection=new Element('section');
  elements['aimt-space9-explorer'].append(aiSection);
  aiSection.append(elements['aimt-ai-form-9'],elements['aimt-ai-help-9'],elements['aimt-ai-feedback-9'],elements['aimt-ai-error-9'],elements['aimt-ai-open-page-9']);
  elements['aimt-ai-form-9'].append(elements['aimt-ai-question-9'],elements['aimt-ai-submit-9'],elements['aimt-ai-example-9']);
  let now=0,nextTimer=1;
  const timers=new Map();
  const setTimeoutFake=(callback,delay=0)=>{const id=nextTimer++;timers.set(id,{callback,at:now+delay});return id;};
  const clearTimeoutFake=id=>timers.delete(id);
  const fetchCalls=[],handoffs=[],widgetWrites=[],storageWrites=[],assigned=[],downloads=[],blobs=[],revoked=[];
  class BlobMock{constructor(parts,options){this.parts=parts;this.options=options;blobs.push(this);}}
  class DownloadURL extends URL{static createObjectURL(){return 'blob:atm-results';}static revokeObjectURL(value){revoked.push(value);}}
  const fetchMock=fetchImpl===null?undefined:async(url,options={})=>{fetchCalls.push({url,options});return(fetchImpl??(async()=>response({answer:'Evidence-backed answer.',sources:[],snapshotDate:'2026-11-26',provider:'Codex'})))(url,options,fetchCalls);};
  const location={protocol,hostname,href:protocol==='file:'?'file:///C:/AIM-TCoverage/outputs/SRDC-AIMT-Coverage.html':'http://127.0.0.1:8779/',search:'',pathname:'/',hash:'',assign:value=>assigned.push(value)};
  const window={location,fetch:fetchMock,setTimeout:setTimeoutFake,clearTimeout:clearTimeoutFake,matchMedia:()=>({matches:true}),openai:{sendFollowUpMessage:async payload=>{handoffs.push(payload);},setWidgetState:value=>{widgetWrites.push(value);}},sessionStorage:{getItem:()=>null,setItem:(...args)=>storageWrites.push(args),removeItem:()=>{}},addEventListener:()=>{}};
  window.Blob=BlobMock;window.URL=DownloadURL;
  const document={body:new Element('body'),getElementById:id=>elements[id]??null,querySelector:selector=>selector==='.aimt-ai-section'?aiSection:null,querySelectorAll:()=>[],createElement:tag=>{const element=new Element(tag);if(tag==='a')element.click=()=>downloads.push({href:element.href,filename:element.download});return element;}};
  class AbortControllerMock{constructor(){this.signal={aborted:false};}abort(){this.signal.aborted=true;}}
  class EventMock{constructor(type,options={}){Object.assign(this,event(type,options));}}
  const context=vm.createContext({window,document,URL,URLSearchParams,AbortController:AbortControllerMock,Event:EventMock,console,__INLINE_STATE__:JSON.parse(JSON.stringify(selectedState)),__AIMT_INLINE_CHAT_TEST__:true});
  if(withForm)vm.runInContext(formScript,context,{filename:'actual-inline-form-runtime.js'});
  vm.runInContext(shellScript,context,{filename:'actual-inline-chat-runtime.js'});
  async function advance(ms){await flush();const target=now+ms;for(let i=0;i<100;i++){const next=[...timers.entries()].filter(([,timer])=>timer.at<=target).sort((a,b)=>a[1].at-b[1].at)[0];if(!next)break;now=next[1].at;timers.delete(next[0]);next[1].callback();await flush();}now=target;await flush();}
  const submit=()=>context.__AIMT_INLINE_FORM_MODEL__.submitAiQuestion(event('submit'));
  return{elements,window,context,fetchCalls,handoffs,widgetWrites,storageWrites,assigned,downloads,blobs,revoked,timers,advance,submit,inline:context.__AIMT_INLINE_CHAT_MODEL__,form:context.__AIMT_INLINE_FORM_MODEL__,transcript:elements['aimt-ai-transcript']};
}
function parseCsv(text){
  const rows=[];let row=[],value='',quoted=false;
  for(let index=0;index<text.length;index++){
    const char=text[index];if(index===0&&char==='\uFEFF')continue;
    if(char==='"'){if(quoted&&text[index+1]==='"'){value+='"';index++;}else quoted=!quoted;}
    else if(char===','&&!quoted){row.push(value);value='';}
    else if(char==='\r'&&text[index+1]==='\n'&&!quoted){row.push(value);rows.push(row);row=[];value='';index++;}
    else value+=char;
  }
  if(value||row.length){row.push(value);rows.push(row);}return rows;
}
function payload(app,index=0){return JSON.parse(app.fetchCalls[index].options.body);}
function messages(app){return byClass(app.transcript,'aimt-chat-message');}

function verifyProjectSummary(){
  const groups=[];
  for(let project=1;project<=21;project++){
    for(const release of ['PI0085','PI1000']){
      groups.push({spaceId:9,project:'Project '+project,release,resultCount:2,statuses:{Passed:2},plans:[],
        overviewProvisioning:{category:'Provisioning',verdict:'PASS',passedChecks:2,failedChecks:0},
        overviewUnown:{category:'Unown',verdict:'NO RESULT',plannedCaseCount:1,passedChecks:0,failedChecks:0},
        categoryCoverage:[{category:'Discover',verdict:'PASS',stepCases:1,titleOnlyCases:0,passedChecks:2,failedChecks:0}],
        issues:['PLAT-'+(project*100+(release==='PI1000'?2:1))]});
    }
  }
  const app=boot({summaryGroups:groups});
  const control=name=>app.elements['aimt-project-summary-'+name];
  const rows=()=>descendants(control('table')).filter(el=>el.tagName==='TR');
  const projectNames=new Set();
  let page=0;
  do{
    if(page++)control('next').click();
    const [header,...body]=rows();
    assert.deepEqual(header.children.map(cell=>cell.textContent),['Project','Release','AIM-T category coverage','Issues']);
    assert(body.length>0);
    for(let index=0;index<body.length;index+=2){
      const first=body[index],second=body[index+1],projectCell=first.children[0];
      assert.equal(Number(projectCell.rowSpan??projectCell.getAttribute('rowspan')),2,'Keep all releases of each project together');
      assert.equal(first.children.length,4);
      assert.equal(second?.children.length,3,'The second release shares the project cell');
      const projectName=projectCell.textContent.match(/Project \d+/)?.[0];
      assert(projectName&&!projectNames.has(projectName),'A project appears only once across all pages');
      projectNames.add(projectName);
      for(const row of [first,second]){
        const [release,coverage,issues]=row.children.slice(-3);
        const source=groups.find(group=>group.project===projectName&&release.textContent.includes(group.release));
        assert(source);
        assert(coverage.textContent.includes('Provisioning: PASS'));
        assert(coverage.textContent.includes('Unown: NO RESULT'));
        assert(coverage.textContent.includes('1 case with matching steps but no recorded step outcome'));
        assert.match(coverage.textContent,/Discover/);
        assert.match(coverage.textContent,/PASS/);
        const verdict=descendants(coverage).find(node=>node.textContent==='PASS');
        assert(verdict,'The category verdict is readable');
        for(let node=verdict;node&&node!==coverage;node=node.parentElement){
          assert(node.tagName!=='DETAILS'||node.open,'The category verdict is visible before opening any details');
        }
        const links=descendants(issues).filter(el=>el.tagName==='A');
        assert.deepEqual(links.map(link=>link.href),source.issues.map(key=>'https://amd.atlassian.net/browse/'+key));
      }
    }
    assert(page<=21,'The next page advances');
  }while(!control('next').disabled);
  assert(page>1);
  assert.equal(projectNames.size,21);
  function search(query){control('search').value=query;control('search').dispatchEvent(event('input'));}
  search('Project 17 PI1000');
  assert.equal(rows().length,2);
  assert.match(rows()[1].textContent,/Project 17/);
  assert.match(rows()[1].textContent,/PI1000/);
  assert(!rows()[1].textContent.includes('PI0085'));
  assert(control('prev').disabled&&control('next').disabled);
  search('Missing project');
  assert(!rows().some(row=>row.children.some(cell=>cell.textContent.includes('Project 17'))));
  assert.match(control('count').textContent,/no .*match/i);
}
function assertPrivate(app){assert.equal(app.widgetWrites.length,0);assert.equal(app.storageWrites.length,0);for(const call of app.fetchCalls){assert.equal(call.url,'/api/chat');assert(!/\?/.test(call.url));assert(!Object.keys(call.options.headers??{}).some(key=>/authorization|api.key/i.test(key)));assert(!JSON.stringify(call.options).includes('Bearer '));}}

module.exports=(async()=>{
  const checks=[];
  verifyProjectSummary();
  checks.push('four-column project summary with grouped releases, visible verdicts, scoped issue links and whole-project pagination');
  const html='<img src=x onerror=alert(1)>';
  const success=boot({fetchImpl:async()=>response({answer:'Yes, see the recorded results.\n'+html,sources:[{label:html,url:'https://atm/atm/#/Spaces/9/TestResults/10214810'},{label:'Unsafe JS',url:'javascript:alert(1)'},{label:'Unsafe data',url:'data:text/html,bad'},{label:'Unsafe auth',url:'https://user:secret@atm/'},{label:'Internal plan',url:'http://atm/atm/#/Spaces/9/TestPlan/297198'}],snapshotDate:'2026-11-26',provider:'Codex'})});
  assert.equal(success.fetchCalls.length,0,'Opening the page does not send a question');
  await success.submit();
  assert.equal(success.handoffs.length,0,'An inline adapter must take precedence over ChatGPT handoff');
  assert.equal(success.fetchCalls.length,1);
  assert.equal(success.fetchCalls[0].options.method,'POST');
  assert.equal(success.fetchCalls[0].options.headers['Content-Type'],'application/json');
  assert.equal(success.fetchCalls[0].options.headers['X-Requested-With'],'AIM-TCoverage');
  assert.equal(success.fetchCalls[0].options.cache,'no-store');
  assert.equal(payload(success).question,question);
  assert.deepEqual(payload(success).history,[]);
  assert.equal(payload(success).filters.activeView,selectedState.view);
  assert.deepEqual(payload(success).filters.results,selectedState.results);
  assert.deepEqual(payload(success).filters.definitions,selectedState.definitions);
  assert.equal(messages(success).length,2);
  assert.equal(messages(success)[0].getAttribute('aria-label'),'Your question');
  assert.equal(messages(success)[0].children[1].textContent,question);
  assert.equal(byClass(success.transcript,'aimt-chat-message-text')[1].textContent,'Yes, see the recorded results.\n'+html);
  assert.equal(descendants(success.transcript).filter(item=>item.tagName==='IMG').length,0);
  const links=descendants(success.transcript).filter(item=>item.tagName==='A');
  assert.equal(links.length,2,'Only safe source links are rendered');
  assert.equal(links[0].textContent,html);
  for(const link of links){assert.equal(link.rel,'noopener noreferrer');assert.equal(link.target,'_blank');}
  assert.equal(success.transcript.getAttribute('aria-busy'),'false');
  assert(success.transcript.textContent.includes('Snapshot: 2026-11-26'));
  assert(success.transcript.textContent.includes('AI: Codex'));
  assert.equal(success.elements['aimt-ai-question-9'].value,question);
  assert.equal(success.elements['aimt-ai-submit-9'].disabled,false);
  assert.equal(success.elements['aimt-ai-submit-9'].textContent,'Ask Me');
  assert.equal(success.elements['aimt-ai-open-page-9'].hidden,true);
  assertPrivate(success);
  assert(!success.transcript.textContent.includes('ATM plans for manual review'),'Responses without manual plans have no manual-review section');
  checks.push('actual Ask Me form routes into the inline transcript','same-origin authenticated-service request headers','verbatim question and current filters','safe plaintext answers and labels','safe evidence URLs only','source and snapshot metadata','no ChatGPT handoff or draft persistence');

  assert.equal(byClass(success.transcript,'aimt-chat-release-table').length,0);
  function plan(space,id,name){return {id,name,url:'https://atm/atm/#/Spaces/'+space+'/CoverageMapTestPlan/browse/(list:folder//detail:testPlan%7C'+id+'%7CManual)'};}
  const releaseBreakdown=[
    {spaceId:9,project:'Medusa1_FP10',release:'PI1000_MCM',resultCount:48,statuses:{Passed:37,Failed:8,Cancelled:1,Pending:2},plans:[plan(9,318319,'LessonLearn'),plan(9,320335,'Commercial_AIM-T')]},
    {spaceId:9,project:'Medusa1_FP10',release:'PI1000_Mono',resultCount:28,statuses:{Passed:14,Failed:5,Cancelled:9},plans:[plan(9,317176,'LessonLearn'),plan(9,322087,'Commercial_AIM-T')]},
    {spaceId:203,project:'Medusa2_FP10_A0',release:'PI1000',resultCount:53,statuses:{Passed:33,Failed:9,Cancelled:11},plans:[plan(203,317353,'LessonLearn'),plan(203,323473,'Commercial_AIM-T'),plan(203,323474,'Commercial_AIM-T')]}
  ];
  releaseBreakdown[0].issues=['PLAT-216624','SWDEV-602589','SWDEV-610478'];
  releaseBreakdown[1].issues=[];
  releaseBreakdown[2].issues=['PLAT-212280','SWDEV-602589'];
  releaseBreakdown[0].categoryCoverage=[{category:'Discover',verdict:'PASS',passedChecks:9,failedChecks:0},
    {category:'OS KVM',verdict:'MIXED',passedChecks:12,failedChecks:2,failureIssues:['PLAT-216624'],
      failureScenarios:[{label:'External monitor',failedChecks:2,issues:['PLAT-216624']}]},
    {category:'Tools',verdict:'FAIL',passedChecks:0,failedChecks:4,failureScenarios:[
      {label:'Tool launch',failedChecks:2,issues:[]},{label:'Remote connection',failedChecks:1,issues:['PLAT-99']},
      {label:'Reconnect',failedChecks:1,issues:['PLAT-88']}]},
    {category:'Enumerate',verdict:'NO RESULT',passedChecks:0,failedChecks:0},
    {category:'BIOS KVM',verdict:'FAIL',failureIssues:['PLAT-77']}];
  releaseBreakdown[0].coverageTools=['AMC'];releaseBreakdown[0].uncategorizedCases=1;
  const overview=boot({fetchImpl:async()=>response({answer:'129 result records across 27 cases and 7 plans.',releaseBreakdown})});
  overview.elements['aimt-ai-question-9'].value='Tell me the result for Medusa PI100/PI1000';
  await overview.submit();
  const releaseTable=byClass(overview.transcript,'aimt-chat-release-table')[0];
  assert.equal(releaseTable.tagName,'TABLE');
  const releaseRows=descendants(releaseTable).filter(node=>node.tagName==='TR');
  assert.deepEqual(releaseRows[0].children.slice(-3,-1).map(cell=>cell.textContent),['ATM plans','Issues']);
  assert.deepEqual(releaseRows.map(row=>row.children.slice(0,-3).map(cell=>cell.textContent)),[
    ['Space','Project','Release','Records','Passed','Failed','Cancelled','Pending'],
    ['9','Medusa1_FP10','PI1000_MCM','48','37','8','1','2'],
    ['9','Medusa1_FP10','PI1000_Mono','28','14','5','9','0'],
    ['203','Medusa2_FP10_A0','PI1000','53','33','9','11','0']
  ]);
  for(const [index,row] of releaseRows.slice(1).entries()){
    const group=releaseBreakdown[index],links=descendants(row.children.at(-3)).filter(node=>node.tagName==='A');
    assert.deepEqual(links.map(link=>link.href),group.plans.map(plan=>plan.url));
    assert.deepEqual(links.map(link=>link.textContent),group.plans.map(plan=>'Plan '+plan.id+' · '+plan.name));
    assert(links.every(link=>link.target==='_blank'&&link.rel==='noopener noreferrer'));
    const issueCell=row.children.at(-2),issueLinks=descendants(issueCell).filter(node=>node.tagName==='A');
    assert.deepEqual(issueLinks.map(link=>link.textContent),group.issues);
    assert.deepEqual(issueLinks.map(link=>link.href),group.issues.map(key=>'https://amd.atlassian.net/browse/'+key));
    assert(issueLinks.every(link=>link.target==='_blank'&&link.rel==='noopener noreferrer'));
    if(!group.issues.length)assert.equal(issueCell.textContent,'None linked');
  }
  assert.equal(descendants(releaseTable).find(link=>link.textContent==='Plan 320335 · Commercial_AIM-T'&&link.tagName==='A').getAttribute('aria-label'),'Plan 320335 · Space 9 · Medusa1_FP10 · PI1000_MCM · Commercial_AIM-T');
  assert(releaseRows[0].children.at(-1).textContent.includes('AIM-T category coverage'));
  const outcomeCell=releaseRows[1].children.at(-1);
  const categories=descendants(outcomeCell).filter(node=>node.tagName==='LI');
  assert.equal(categories[0].textContent,'Discover: PASS · 9 passed');
  assert(categories[1].textContent.includes('OS KVM: MIXED · 12 passed, 2 failed'));
  const monitorFailure=descendants(categories[1]).find(node=>node.className==='aimt-chat-failed-scenario');
  assert.equal(monitorFailure.textContent,'Failed: External monitor · PLAT-216624');
  assert.equal(descendants(monitorFailure).find(node=>node.tagName==='A').href,'https://amd.atlassian.net/browse/PLAT-216624');
  assert(categories[2].textContent.includes('Tools (AMC): FAIL · 4 failed'));
  assert(categories[2].textContent.includes('Failed: Tool launch (no linked issue)'));
  const extra=descendants(categories[2]).find(node=>node.tagName==='DETAILS');
  assert.equal(extra.children[0].textContent,'1 more failed scenario');
  assert.equal(extra.children[1].textContent,'Failed: Reconnect · PLAT-88 · 1 failed check');
  assert.equal(categories[3].textContent,'Enumerate: NO RESULT');
  assert(categories[4].textContent.includes('BIOS KVM: FAIL'));
  assert.equal(descendants(categories[4]).find(node=>node.tagName==='A').textContent,'PLAT-77');
  assert.equal(releaseRows[2].children.at(-1).textContent,'—');
  assert(overview.inline.history().at(-1).content.includes('PI1000_MCM'));
  checks.push('scoped release summary table with aligned outcomes, zeros and follow-up context');

  const manualPlanUrl='https://atm/atm/#/Spaces/9/CoverageMapTestPlan/browse/(list:folder//detail:testPlan%7C322087%7CManual)';
  const manualReview=boot({fetchImpl:async()=>response({answer:'No matching RTL8111 execution evidence in this snapshot.',caseResults:[],sources:[],manualCheckPlans:[
    {type:'plan',id:322087,label:'Medusa1_FP10 · PI1000_Mono · '+html,url:manualPlanUrl},
    {type:'plan',id:1,label:'Unsafe JS',url:'javascript:alert(1)'},
    {type:'plan',id:2,label:'Unsafe data',url:'data:text/html,bad'},
    {type:'plan',id:3,label:'Unsafe auth',url:'https://user:secret@atm/'}]})});
  await manualReview.submit();
  assert(manualReview.transcript.textContent.includes('ATM plans for manual review'));
  assert(manualReview.transcript.textContent.includes('These plans match the requested project and release; they are not evidence that the requested hardware was tested.'));
  assert(!manualReview.transcript.textContent.includes('Source evidence'),'Manual-review plans must not be presented as matching source evidence');
  const manualLinks=descendants(manualReview.transcript).filter(item=>item.tagName==='A');
  assert.equal(manualLinks.length,1,'Only safe manual-review links are rendered');
  assert.equal(manualLinks[0].href,manualPlanUrl);
  assert.equal(manualLinks[0].textContent,'Medusa1_FP10 · PI1000_Mono · '+html);
  assert.equal(manualLinks[0].target,'_blank');assert.equal(manualLinks[0].rel,'noopener noreferrer');
  assert.equal(descendants(manualReview.transcript).filter(item=>item.tagName==='IMG').length,0);
  assert.equal(byClass(manualReview.transcript,'aimt-chat-manual-plans').length,1);
  const noManualReview=boot({fetchImpl:async()=>response({answer:'No matching evidence.',sources:[],manualCheckPlans:[]})});await noManualReview.submit();
  assert(!noManualReview.transcript.textContent.includes('ATM plans for manual review'),'An empty plan list has no manual-review section');
  checks.push('manual-review ATM plans are separate from source evidence','manual-review links and labels are safe','manual-review section is omitted without plans');

  const caseRows=Array.from({length:8},(_,index)=>({id:100+index,caseId:200+index,name:index===0?html:'AIM-T case '+index,status:index<6?'Passed':'Failed',project:'Medusa1_FP10',release:'PI0085_Mono',configuration:'WLAN: MediaTek RZ616',defects:index<6?[]:['SWDEV-602589'],caseUrl:index===0?'javascript:alert(1)':'https://atm/atm/#/TestCases/'+(200+index),resultUrl:'https://atm/atm/#/Spaces/9/CoverageMapTestPlan/browse/(list:folder//detail:testPlan%7C309624%7CManual)'}));
  caseRows[1].name='AIM-T, "quoted"\ncase';caseRows[2].name='=HYPERLINK("https://example.com","x")';caseRows[7].project='OtherProject';caseRows[7].spaceId=203;
  const evidence=boot({fetchImpl:async()=>response({answer:'Eight matching executions. See SWDEV-610478 and PLAT-211280.',caseResults:caseRows,moreResults:false,sources:[],snapshotDate:'2026-11-26'})});
  await evidence.submit();
  const tables=descendants(evidence.transcript).filter(item=>item.tagName==='TABLE');
  assert.equal(tables.length,1);
  assert.equal(descendants(tables[0]).filter(item=>item.tagName==='TBODY')[0].children.length,8);
  assert.equal(byClass(evidence.transcript,'aimt-chat-result-chart')[0].getAttribute('aria-label'),'8 result records: 6 Passed, 2 Failed');
  assert.equal(byClass(evidence.transcript,'aimt-chat-result-badge').filter(item=>item.textContent==='Failed').length,2);
  assert(evidence.transcript.textContent.includes('8 result records · 8 test cases'));
  assert(evidence.transcript.textContent.includes('SWDEV-602589'));
  const ticketLinks=byClass(evidence.transcript,'aimt-jira-link');
  assert.deepEqual(ticketLinks.map(link=>link.textContent),['SWDEV-610478','PLAT-211280','SWDEV-602589','SWDEV-602589']);
  assert(ticketLinks.every(link=>link.tagName==='A'&&link.href==='https://amd.atlassian.net/browse/'+link.textContent&&link.target==='_blank'&&link.rel==='noopener noreferrer'));
  assert(evidence.transcript.textContent.includes('WLAN: MediaTek RZ616'));
  assert(evidence.transcript.textContent.includes(html));
  assert.equal(descendants(evidence.transcript).filter(item=>item.tagName==='IMG').length,0);
  assert(!descendants(evidence.transcript).filter(item=>item.tagName==='A').some(link=>String(link.href).startsWith('javascript:')));
  checks.push('eight-case result table and outcome chart','status counts agree with rendered rows','real configuration and defect evidence','safe result-row text and links');
  assert.deepEqual(descendants(tables[0]).filter(item=>item.tagName==='TH').map(item=>item.textContent),['Test case','Project','Space','RZ616','Result']);
  const resultRows=descendants(tables[0]).filter(item=>item.tagName==='TBODY')[0].children;
  assert(resultRows.every(row=>row.children[3].textContent==='Yes'));
  assert.deepEqual(resultRows.map(row=>row.children[1].textContent),caseRows.map(row=>row.project));
  assert.deepEqual(resultRows.map(row=>row.children[2].textContent),caseRows.map(row=>String(row.spaceId||9)));
  byClass(evidence.transcript,'aimt-chat-export')[0].click();
  assert.equal(evidence.downloads.length,1);assert.equal(evidence.downloads[0].filename,'atm-coverage-RZ616-results-2026-11-26.csv');
  assert.equal(evidence.blobs[0].options.type,'text/csv;charset=utf-8');
  const csv=evidence.blobs[0].parts.join('');assert(csv.startsWith('\uFEFF'));
  const exported=parseCsv(csv);assert.equal(exported.length,9);assert(exported.slice(1).every(row=>row.length===exported[0].length));
  const hardwareIndex=exported[0].indexOf('RZ616'),outcomeIndex=exported[0].indexOf('Result');
  assert(exported.slice(1).every(row=>row[hardwareIndex]==='Yes'));
  assert.equal(exported.slice(1).filter(row=>row[outcomeIndex]==='Failed').length,2);
  assert.equal(exported[2][1],caseRows[1].name);assert.equal(exported[3][1],"'"+caseRows[2].name);
  assert(exported[0].includes('Case URL'));assert(exported[0].includes('Result URL'));
  assert.equal(exported[0].filter(value=>value==='Project').length,1);assert.deepEqual(exported.slice(1).map(row=>row[exported[0].indexOf('Project')]),caseRows.map(row=>row.project));
  assert.deepEqual(exported.slice(1).map(row=>row[exported[0].indexOf('Space')]),caseRows.map(row=>String(row.spaceId||9)));
  await evidence.advance(1000);assert.deepEqual(evidence.revoked,['blob:atm-results']);
  const mixedRows=[caseRows[0],{...caseRows[1],configuration:'WLAN: MediaTek RZ717'},{...caseRows[2],project:null,configuration:'Board: no WLAN metadata'}];
  const mixed=boot({fetchImpl:async()=>response({answer:'Mixed hardware.',caseResults:mixedRows,sources:[]})});await mixed.submit();
  const mixedBody=descendants(mixed.transcript).find(item=>item.tagName==='TBODY');
  assert.deepEqual(mixedBody.children.map(row=>row.children[3].textContent),['Yes','No','Unknown']);
  assert.equal(mixedBody.children[2].children[1].textContent,'Unspecified');
  const followup=boot({fetchImpl:async()=>response({answer:'Matching rows.',caseResults:caseRows,sources:[]})});await followup.submit();followup.elements['aimt-ai-question-9'].value='Show the failed cases';await followup.submit();
  assert.equal(descendants(followup.transcript).filter(item=>item.tagName==='TH'&&item.textContent==='RZ616').length,2);
  checks.push('question-specific RZ616 column','hardware values use WLAN evidence including failed rows','Excel-readable CSV download preserves headers, rows, links, and Unicode','CSV quoting and formula safety','export download cleanup','hardware context retained for follow-up questions');

  let release;
  const pending=boot({fetchImpl:()=>new Promise(resolve=>{release=resolve;})});
  const first=pending.submit();await flush();
  assert.equal(pending.form.aiPending(),true);assert.equal(pending.inline.pending(),true);
  assert.equal(pending.elements['aimt-ai-submit-9'].disabled,true);
  assert.equal(pending.elements['aimt-ai-example-9'].disabled,true);
  assert.equal(pending.transcript.getAttribute('aria-busy'),'true');
  assert.equal(byClass(pending.transcript,'is-thinking').length,1);
  await pending.submit();
  await assert.rejects(pending.window.aimtInlineChat({question:'Duplicate direct adapter call'}),error=>error.handledInline===true);
  assert.equal(pending.fetchCalls.length,1);
  release(response({answer:'Completed.'}));await first;
  assert.equal(pending.form.aiPending(),false);assert.equal(pending.inline.pending(),false);
  assert.equal(pending.elements['aimt-ai-submit-9'].disabled,false);
  assert.equal(pending.elements['aimt-ai-example-9'].disabled,false);
  checks.push('thinking indicator and disabled controls','form and direct-adapter concurrency guard','successful completion restores controls');

  let finishTurn;
  const longAnswer='Results from the requested ATM plan. '.repeat(180);
  const scrolling=boot({fetchImpl:()=>new Promise(resolve=>{finishTurn=()=>resolve(response({answer:longAnswer}));})});
  async function askAndWait(text){
    scrolling.elements['aimt-ai-question-9'].value=text;
    const completion=scrolling.submit();
    await flush();
    return {completion,question:messages(scrolling).at(-2)};
  }
  const earlier=await askAndWait('First question');
  finishTurn();await earlier.completion;
  const followUp=await askAndWait('Show the release breakdown');
  const viewport=scrolling.transcript.getBoundingClientRect();
  const beforeReply=followUp.question.getBoundingClientRect();
  assert(scrolling.transcript.scrollTop>0,'A follow-up question below earlier results is brought into view');
  assert(beforeReply.top>=viewport.top&&beforeReply.bottom<=viewport.bottom,'The whole question is visible while waiting');
  finishTurn();await followUp.completion;
  assert.equal(messages(scrolling).at(-1).children[1].textContent,longAnswer);
  assert.equal(followUp.question.getBoundingClientRect().top,beforeReply.top,'A long answer keeps the question at the same screen position');
  const lastTurn=await askAndWait('Show the failed cases');
  scrolling.transcript.scrollTop=60;
  finishTurn();await lastTurn.completion;
  assert.equal(scrolling.transcript.scrollTop,60,'Receiving an answer preserves manual scrolling through older results');
  assert(!descendants(scrolling.elements['aimt-ai-window']).some(node=>node.scrolled),'Chat replies must not scroll the surrounding dashboard');
  checks.push('long answers preserve the question position and manual scrolling');

  const history=boot({fetchImpl:async(url,options,calls)=>response({answer:'Answer '+calls.length})});
  for(let i=1;i<=5;i++){history.elements['aimt-ai-question-9'].value='Question '+i;await history.submit();}
  assert.equal(payload(history,0).history.length,0);
  assert.equal(payload(history,4).history.length,6);
  assert.deepEqual(payload(history,4).history.map(item=>item.content),['Question 2','Answer 2','Question 3','Answer 3','Question 4','Answer 4']);
  assert.deepEqual(JSON.parse(JSON.stringify(history.inline.history())).map(item=>item.content),['Question 3','Answer 3','Question 4','Answer 4','Question 5','Answer 5']);
  assertPrivate(history);
  checks.push('six-message rolling conversation history stays in memory');

  let attempts=0;
  const failure=boot({fetchImpl:async()=>++attempts===1?response({message:'AI connection unavailable. Please retry.'},{status:503}):response({answer:'Connection recovered.'})});
  await failure.submit();
  assert.equal(byClass(failure.transcript,'is-error').length,1);
  assert(failure.transcript.textContent.includes('AI connection unavailable. Please retry.'));
  assert.equal(failure.elements['aimt-ai-error-9'].hidden,true,'A handled transcript error must not be duplicated below the form');
  assert.equal(failure.elements['aimt-ai-submit-9'].disabled,false);
  assert.equal(failure.inline.history().length,0);
  await failure.submit();
  assert(failure.transcript.textContent.includes('Connection recovered.'));
  assert.equal(payload(failure,1).history.length,0,'A failed turn does not enter the model history');
  checks.push('inline service error shown once','failed turns excluded and retry recovers');

  const invalid=boot();
  invalid.elements['aimt-ai-question-9'].value=' \n ';
  await invalid.submit();
  assert.equal(invalid.fetchCalls.length,0);assert.equal(messages(invalid).length,0);assert.equal(invalid.elements['aimt-ai-question-9'].getAttribute('aria-invalid'),'true');
  invalid.elements['aimt-ai-question-9'].value='x'.repeat(2001);await invalid.submit();assert.equal(invalid.fetchCalls.length,0);
  invalid.elements['aimt-ai-example-9'].dispatchEvent(event('click'));
  assert.equal(invalid.fetchCalls.length,0);assert.match(invalid.elements['aimt-ai-question-9'].value,/RZ616/);
  checks.push('empty and overlong questions never send','example fills without auto-send');

  const file=boot({protocol:'file:'});
  await file.submit();
  assert.equal(file.fetchCalls.length,0);assert.equal(file.handoffs.length,0);assert.equal(file.assigned.length,0);
  const liveLink=descendants(file.transcript).find(item=>item.tagName==='A');
  assert.equal(liveLink.href,'http://127.0.0.1:8779/');assert(!liveLink.href.includes('RZ616'));
  assert.equal(file.elements['aimt-ai-question-9'].value,question);
  assert.equal(file.elements['aimt-ai-submit-9'].disabled,false);
  checks.push('file view offers live service link without question in URL');

  for(const kind of ['network','invalid JSON','empty answer','missing fetch']){
    const app=boot({fetchImpl:kind==='network'?async()=>{throw new Error('Network unavailable');}:kind==='invalid JSON'?async()=>response(null,{json:async()=>{throw new Error('Invalid JSON');}}):kind==='empty answer'?async()=>response({answer:''}):null});
    await app.submit();assert.equal(byClass(app.transcript,'is-error').length,1);assert.equal(app.elements['aimt-ai-submit-9'].disabled,false);assert.equal(app.inline.pending(),false);assert.equal(app.handoffs.length,0);
  }
  checks.push('network, JSON, missing-answer and missing-fetch errors recover');

  for(const kind of ['fetch','JSON body']){
    const app=boot({fetchImpl:kind==='fetch'?()=>new Promise(()=>{}):async()=>response(null,{json:()=>new Promise(()=>{})})});
    const completion=app.submit();await flush();await app.advance(119999);assert.equal(app.elements['aimt-ai-submit-9'].disabled,true);await app.advance(1);await completion;
    assert.equal(app.fetchCalls[0].options.signal.aborted,true);assert.equal(app.elements['aimt-ai-submit-9'].disabled,false);assert.equal(app.inline.pending(),false);assert.equal(byClass(app.transcript,'is-error').length,1);assert.match(app.transcript.textContent,/taking too long/);assert.equal(app.timers.size,0);
  }
  checks.push('120-second timeout bounds fetch and JSON body with abort');
  return{passed:true,source:'actual shell adapter and original fragment form',checks,browserVisualVerified:false};
})();
