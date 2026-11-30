const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const fragment=fs.readFileSync(path.join(__dirname,'aimt-space9-results-filter.html'),'utf8');
const sourceResults=JSON.parse(fs.readFileSync(path.join(__dirname,'aimt-space9-execution-results-data.json'),'utf8'));
const sourceDefinitions=JSON.parse(fs.readFileSync(path.join(__dirname,'aimt-test-cases-filter-data.json'),'utf8'));
const metadataPath=path.join(__dirname,'aimt-refresh-metadata.json');
const metadata=fs.existsSync(metadataPath)?JSON.parse(fs.readFileSync(metadataPath,'utf8')):{};
const normalizedText=value=>value===null||value===undefined||value===''?'Unspecified':String(value);
const sourceProjects=new Set(sourceResults.map(row=>normalizedText(row.project)));
const sourceCaseCount=new Set(sourceResults.map(row=>row.caseId)).size;
const sourceDefinitionCaseCount=new Set(sourceDefinitions.map(row=>row.id)).size;
const pageSize=25;
const pageCount=Math.max(1,Math.ceil(sourceResults.length/pageSize));
for(const [key,value] of [['resultCount',sourceResults.length],['definitionVersionCount',sourceDefinitions.length],['caseCount',sourceDefinitionCaseCount]])if(key in metadata)assert.equal(metadata[key],value,'Metadata/source mismatch: '+key);
const data={};
for(const match of fragment.matchAll(/<script id="([^"]+)" type="application\/json">([\s\S]*?)<\/script>/g))data[match[1]]=match[2];
const scripts=[...fragment.matchAll(/<script>([\s\S]*?)<\/script>/g)];
assert.equal(scripts.length,1);
assert(Buffer.byteLength(fragment)>0,'Generated fragment must not be empty');
assert(!fragment.includes('\uFFFD'),'Replacement characters found');
assert(!fragment.includes('__AIMT_RESULT_DATA__'));
assert(!/<(?:!doctype|html|head|body)(?:\s|>)/i.test(fragment));
assert(!/\b(?:fetch|XMLHttpRequest|WebSocket)\s*\(/.test(scripts[0][1]));

class Element {
  constructor(tag='div'){this.tagName=tag;this.children=[];this.attributes={};this.listeners={};this.value='';this.textContent='';this.disabled=false;this.hidden=false;}
  append(...items){for(const item of items){if(item&&typeof item==='object')item.parentElement=this;this.children.push(item);}}
  replaceChildren(...items){this.children=[];this.append(...items);}
  setAttribute(key,value){this.attributes[key]=value;}
  getAttribute(key){return this.attributes[key]??null;}
  addEventListener(type,callback){(this.listeners[type]??=[]).push(callback);}
  dispatch(type){for(const callback of this.listeners[type]??[])callback({target:this});}
}
function boot(saved,fixture){
  const ids=[...fragment.matchAll(/\bid="([^"]+)"/g)].map(m=>m[1]);
  const elements=Object.fromEntries(ids.map(id=>[id,new Element()]));
  for(const [id,text]of Object.entries(data))elements[id].textContent=text;
  if(fixture){elements['aimt-results-data-9'].textContent=JSON.stringify(fixture.results);elements['aimt-definitions-data-9'].textContent=JSON.stringify(fixture.definitions);}
  const buttons={};
  for(const [kind,keys]of Object.entries({results:['id','name','status','date'],definitions:['id','name','status']}))buttons[kind]=keys.map(key=>{const th=new Element('th');const button=new Element('button');button.setAttribute('data-'+kind+'-sort',key);th.append(button);return button;});
  elements['aimt-space9-explorer'].querySelectorAll=selector=>{if(selector==='[data-results-sort]')return buttons.results;if(selector==='[data-definitions-sort]')return buttons.definitions;throw Error('Unexpected selector '+selector);};
  const writes=[],globalListeners={};
  const window={openai:{widgetState:saved,setWidgetState:state=>{writes.push(state);return Promise.resolve();}},addEventListener:(type,callback)=>{globalListeners[type]=callback;}};
  const context=vm.createContext({window,document:{getElementById:id=>{assert(elements[id],'Unknown element '+id);return elements[id];},createElement:tag=>new Element(tag)},__AIMT_TEST__:true});
  new vm.Script(scripts[0][1],{filename:'aimt-results-runtime.js'}).runInContext(context);
  return{model:context.__AIMT_RESULTS_MODEL__,elements,buttons,writes,globals:state=>globalListeners['openai:set_globals']({detail:{globals:{widgetState:state}}})};
}
const app=boot(),model=app.model;
assert.equal(model.results.length,sourceResults.length);
assert.equal(new Set(model.results.map(row=>row.id)).size,sourceResults.length,'Historical result IDs must not collapse');
assert.equal(new Set(model.results.map(row=>row.caseId)).size,sourceCaseCount);
assert.equal(model.resultOptions.project.length,sourceProjects.size);
assert.equal(model.definitions.length,sourceDefinitions.length);
assert.equal(new Set(model.definitions.map(row=>row.id)).size,sourceDefinitionCaseCount);
assert.equal(app.writes.length,0,'No save on initialization');
assert.equal(model.state().view,'results');
assert.equal(model.state().results.project,'','Default must include all projects');
assert.equal(app.elements['aimt-results-panel-9'].hidden,false);
assert.equal(app.elements['aimt-definitions-panel-9'].hidden,true);
assert.equal(app.elements['aimt-results-body-9'].children.length,sourceResults.length?Math.min(pageSize,sourceResults.length):1);
if(sourceResults.length)assert.equal(app.elements['aimt-results-body-9'].children[0].children.length,9);
assert.equal(app.elements['aimt-results-count-9'].textContent,`${sourceResults.length?1:0}\u2013${Math.min(pageSize,sourceResults.length)} of ${sourceResults.length} result records \u00b7 ${sourceCaseCount} distinct cases \u00b7 ${sourceProjects.size} project labels`);
assert.equal(app.elements['aimt-results-page-9'].textContent,'Page 1 of '+pageCount);

const sourceIndex=new Map(sourceResults.map(row=>[row.id,row]));
for(const row of model.results){const original=sourceIndex.get(row.id);assert(original,'Unexpected result ID '+row.id);for(const key of ['id','caseId','name','v','r','status','project','release','label','planId','planName','instance','configurationId','configuration','date','tester'])assert.equal(row[key],['project','release','status'].includes(key)?normalizedText(original[key]):original[key],key+' differs for '+row.id);assert.equal(row.defects,JSON.stringify(original.defects));}
const definitionIndex=new Map(sourceDefinitions.map(row=>[row.id+':'+row.v,row]));
assert.equal(definitionIndex.size,sourceDefinitions.length,'Source must retain distinct definition versions');
for(const row of model.definitions){const original=definitionIndex.get(row.id+':'+row.v);for(const key of Object.keys(original))assert.equal(JSON.stringify(row[key]),JSON.stringify(original[key]),'Definition field changed: '+key);assert.equal(JSON.stringify(row.spaceIds),JSON.stringify(original.spaceIds||[9]));assert(Array.isArray(row.categories)&&row.categories.length);assert.equal(typeof row.categoryBasis,'string');}
const resultBase=model.normalizePart('results',{});
const resultQuery=patch=>model.filterAndSort('results',model.results,model.normalizePart('results',{...resultBase,...patch}));
const sortedIds=rows=>Array.from(rows,row=>row.id).sort((a,b)=>a-b);
const sourceSpaces=[...new Set(sourceResults.map(row=>String(row.spaceId||9)))].sort((a,b)=>Number(a)-Number(b));
assert.deepEqual(Array.from(model.resultOptions.space),sourceSpaces);
assert.equal(model.state().results.space,'','Both spaces are included by default');
for(const space of sourceSpaces){
  assert.deepEqual(sortedIds(resultQuery({space})),sortedIds(sourceResults.filter(row=>String(row.spaceId||9)===space)));
  const matchingDefinitions=model.filterAndSort('definitions',model.definitions,model.normalizePart('definitions',{space}));
  assert.equal(matchingDefinitions.length,sourceDefinitions.filter(row=>(row.spaceIds||[9]).map(String).includes(space)).length);
}
for(const row of sourceResults.filter((row,index,all)=>all.findIndex(other=>(other.spaceId||9)===(row.spaceId||9))===index))assert(model.planUrl(row).includes('/Spaces/'+(row.spaceId||9)+'/'));
// Compare every available filter value with the raw source, including non-MDS and unspecified projects.
for(const [key,field]of [['project','project'],['release','release'],['status','status'],['plan','planId']]){
  const expectedOptions=[...new Set(sourceResults.map(row=>normalizedText(row[field])))].sort((a,b)=>a.localeCompare(b,undefined,{numeric:true}));
  assert.deepEqual(Array.from(model.resultOptions[key]),expectedOptions,'All source '+key+' options must remain available');
  for(const value of expectedOptions){const expected=sourceResults.filter(row=>normalizedText(row[field])===value);assert.deepEqual(sortedIds(resultQuery({[key]:value})),sortedIds(expected),key+' filter lost source records: '+value);}
}
for(const fixture of sourceResults.filter((row,index,all)=>all.findIndex(other=>normalizedText(other.project)===normalizedText(row.project))===index)){
  const combo={project:normalizedText(fixture.project),release:normalizedText(fixture.release),plan:normalizedText(fixture.planId),status:normalizedText(fixture.status)};
  const expected=sourceResults.filter(row=>normalizedText(row.project)===combo.project&&normalizedText(row.release)===combo.release&&normalizedText(row.planId)===combo.plan&&normalizedText(row.status)===combo.status);
  assert.deepEqual(sortedIds(resultQuery(combo)),sortedIds(expected),'Combined filters must match the source intersection');assert(expected.length>0);
}
const normalizeSearch=value=>String(value).toLowerCase().replace(/[_\s]+/g,' ').trim();
for(const query of sourceResults.length?[String(sourceResults[0].id),String(sourceResults[0].caseId)]:[]){const expected=sourceResults.filter(row=>normalizeSearch([row.id,row.caseId,row.name,row.planId,row.planName,row.instance].join(' ')).includes(normalizeSearch(query)));assert.deepEqual(sortedIds(resultQuery({search:query})),sortedIds(expected));}
const noMatch='no-such-aimt-result-zzzz';
assert(!sourceResults.some(row=>JSON.stringify(row).includes(noMatch)),'Zero-result test sentinel unexpectedly exists in source');
assert.equal(resultQuery({search:noMatch}).length,0);
for(const direction of ['asc','desc']){const rows=resultQuery({sortKey:'id',sortDirection:direction});assert(rows.every((row,index)=>!index||(direction==='asc'?rows[index-1].id<=row.id:rows[index-1].id>=row.id)));}
assert.equal(model.paginate(model.results,Number.MAX_SAFE_INTEGER).page,pageCount);
assert.equal(model.paginate(model.results,pageCount).rows.length,sourceResults.length?(sourceResults.length-1)%pageSize+1:0);
assert.equal(model.paginate([],999).page,1);assert.equal(model.paginate([],999).pageCount,1);
const linkFixture=sourceResults[0]??{id:1,caseId:2,v:0};
assert(!model.caseUrl({...linkFixture,r:null}).includes('&R='));assert(!model.caseUrl({...linkFixture,r:null}).includes('null'));
assert(model.caseUrl({...linkFixture,r:0}).endsWith('&R=0'),'Revision zero is a real revision');

// Stable edge fixtures keep event, pagination and link semantics covered even if live data changes.
const fixtureResults=Array.from({length:30},(_,index)=>({id:900000+index,caseId:800000+index%3,name:'Fixture AIM-T '+index,v:1,r:index%2?0:null,status:index%2?'Failed':'Passed',project:index===29?null:'Fixture non-MDS',release:'Fixture release',label:'Fixture label',planId:700000,planName:'Fixture plan',instance:'Fixture instance',configurationId:600000,configuration:'Board: Fixture; OS: Fixture',date:'2026-01-01T00:00:00',tester:'Fixture',defects:[]}));
const fixtureDefinitions=[{id:800000,name:'Fixture draft',status:'Draft',v:1,r:1,released:0,tool:'AIM-T',feature:'Fixture'},{id:800000,name:'Fixture released',status:'Released',v:0,r:0,released:null,tool:'AIM-T',feature:'Fixture'}];
const ui=boot(undefined,{results:fixtureResults,definitions:fixtureDefinitions}),uiModel=ui.model;
{
  const row={...fixtureResults[0],defects:['SWDEV-610478','PLAT-211280']};
  const ticketApp=boot(undefined,{results:[row],definitions:fixtureDefinitions});
  const nodes=[ticketApp.elements['aimt-results-body-9']],links=[];
  while(nodes.length){
    const node=nodes.pop();
    if(node.className==='aimt-jira-link')links.push(node);
    nodes.push(...(node.children||[]));
  }
  assert.deepEqual(links.map(link=>link.textContent).sort(),['PLAT-211280','SWDEV-610478']);
  assert(links.every(link=>link.href==='https://amd.atlassian.net/browse/'+link.textContent&&link.target==='_blank'&&link.rel==='noopener noreferrer'));
}
const project='Fixture non-MDS';
assert.equal(uiModel.filterAndSort('results',uiModel.results,uiModel.normalizePart('results',{project:'Unspecified'})).length,1);
assert.equal(uiModel.filterAndSort('results',uiModel.results,uiModel.normalizePart('results',{search:'800000'})).length,10,'Repeated case IDs must preserve historical executions');
ui.elements['aimt-results-project-9'].value=project;ui.elements['aimt-results-project-9'].dispatch('change');
assert.equal(uiModel.state().results.project,project);assert(ui.elements['aimt-results-count-9'].textContent.includes('29 result records'));
assert.equal(ui.writes.length,1);assert(Buffer.byteLength(JSON.stringify(ui.writes[0]))<16384);assert(!JSON.stringify(ui.writes[0]).includes('configuration'));
ui.elements['aimt-results-next-9'].dispatch('click');assert.equal(uiModel.state().results.page,2);
ui.buttons.results[0].dispatch('click');assert.equal(uiModel.state().results.sortKey,'id');assert.equal(uiModel.state().results.page,1);
ui.buttons.results[0].dispatch('click');assert.equal(uiModel.state().results.sortDirection,'desc');
ui.elements['aimt-results-search-9'].value=noMatch;ui.elements['aimt-results-search-9'].dispatch('input');
assert.equal(ui.elements['aimt-results-body-9'].children.length,1);assert.equal(ui.elements['aimt-results-next-9'].disabled,true);assert.equal(ui.elements['aimt-results-prev-9'].disabled,true);
app.elements['aimt-view-9'].value='definitions';app.elements['aimt-view-9'].dispatch('change');
assert.equal(model.state().view,'definitions');assert.equal(app.elements['aimt-results-panel-9'].hidden,true);assert.equal(app.elements['aimt-definitions-panel-9'].hidden,false);
assert(app.elements['aimt-definitions-count-9'].textContent.includes(sourceDefinitions.length+' versions'));
const sourceDraftCount=sourceDefinitions.filter(row=>row.status==='Draft').length;
app.elements['aimt-definitions-status-9'].value='Draft';app.elements['aimt-definitions-status-9'].dispatch('change');assert(app.elements['aimt-definitions-count-9'].textContent.includes(sourceDraftCount+' versions'));
ui.elements['aimt-view-9'].value='definitions';ui.elements['aimt-view-9'].dispatch('change');
uiModel.update('definitions',{search:'800000',status:'Draft'},false);
const anchors=[];function collect(node){if(node.tagName==='a')anchors.push(node);for(const child of node.children??[])if(child&&typeof child==='object')collect(child);}
collect(ui.elements['aimt-definitions-body-9']);assert(anchors.some(a=>a.textContent==='Released r0'&&a.href.endsWith('&R=0')));assert(anchors.every(a=>a.target==='_blank'&&a.rel==='noopener noreferrer'));
assert.equal(uiModel.state().results.project,project,'Views must preserve independent filters');
const writesBefore=ui.writes.length;
ui.globals({modelContent:{aimtExplorer:{view:'results',results:{project,release:'Fixture release',plan:'700000',status:'Passed',page:999},definitions:{search:'800000'}}}});
assert.equal(uiModel.state().view,'results');assert.equal(uiModel.state().results.project,project);assert.equal(ui.writes.length,writesBefore,'Incoming state must not cause saves');assert.equal(uiModel.state().results.page,1);
const restored=boot({modelContent:{aimtExplorer:{view:'results',results:{project,page:2},definitions:{status:'Draft'}}}},{results:fixtureResults,definitions:fixtureDefinitions});assert.equal(restored.model.state().results.project,project);assert.equal(restored.model.state().results.page,2);assert.equal(restored.writes.length,0);
const migrated=boot({modelContent:{aimtTable:{status:'Draft',search:'800000'}}},{results:fixtureResults,definitions:fixtureDefinitions});assert.equal(migrated.model.state().definitions.status,'Draft');assert.equal(migrated.model.state().definitions.search,'800000');assert.equal(migrated.model.state().results.project,'');assert.equal(migrated.model.state().view,'results');
const invalid=model.normalizeState({view:'bogus',results:{project:'bogus',release:'bogus',plan:'bogus',status:'bogus',page:Infinity},definitions:{page:-9}});assert.equal(invalid.view,'results');assert.equal(invalid.results.project,'');assert.equal(invalid.results.page,1);assert.equal(invalid.definitions.page,1);
module.exports={passed:true,executions:model.results.length,projects:model.resultOptions.project.length,definitions:model.definitions.length,bytes:Buffer.byteLength(fragment),under256KiB:Buffer.byteLength(fragment)<=256*1024,tests:['exact data preservation','metadata agrees with source','all-project baseline','every source project/release/plan/status filter','non-MDS projects','missing-project category','combined project release plan status','source-derived search','zero results','sort','pagination','historical IDs retained','null revision links','revision zero links','separate views','DOM events','state restore and migration','no-save on initialization/global events','bounded state']};
