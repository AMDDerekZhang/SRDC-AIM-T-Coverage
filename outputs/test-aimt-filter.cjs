const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const fragment = fs.readFileSync(path.join(__dirname, 'aimt-test-cases-filter.html'), 'utf8');
const dataText = fragment.match(/<script id="aimt-case-data-9" type="application\/json">([\s\S]*?)<\/script>/)[1];
const scripts = [...fragment.matchAll(/<script>([\s\S]*?)<\/script>/g)];
assert.equal(scripts.length, 1);
assert(!/<(?:!doctype|html|head|body)(?:\s|>)/i.test(fragment));
assert(!fragment.includes('__AIMT_CASE_DATA__'));
assert(Buffer.byteLength(fragment) < 1024 * 1024);
assert(!/\b(?:fetch|XMLHttpRequest|WebSocket)\s*\(/.test(scripts[0][1]));

class Element {
  constructor(tag = 'div') { this.tagName = tag; this.children = []; this.attributes = {}; this.listeners = {}; this.value = ''; this.textContent = ''; this.disabled = false; }
  append(...items) { for (const item of items) { if (item && typeof item === 'object') item.parentElement = this; this.children.push(item); } }
  replaceChildren(...items) { this.children = []; this.append(...items); }
  setAttribute(key, value) { this.attributes[key] = value; }
  getAttribute(key) { return this.attributes[key] ?? null; }
  addEventListener(type, callback) { (this.listeners[type] ??= []).push(callback); }
  dispatch(type) { for (const callback of this.listeners[type] ?? []) callback({target:this}); }
}
function boot(saved = undefined) {
  const ids = [...fragment.matchAll(/\bid="([^"]+)"/g)].map(match => match[1]);
  const map = Object.fromEntries(ids.map(id => [id, new Element()]));
  map['aimt-case-data-9'].textContent = dataText;
  const sortButtons = ['id', 'name', 'status'].map(key => {
    const th = new Element('th');
    const button = new Element('button');
    button.setAttribute('data-aimt-sort', key);
    th.append(button);
    return button;
  });
  map['aimt-case-filter-9'].querySelectorAll = selector => {
    assert.equal(selector, '[data-aimt-sort]');
    return sortButtons;
  };
  const writes = [];
  const globalListeners = {};
  const window = {openai:{widgetState:saved,setWidgetState: value => {writes.push(value);return Promise.resolve();}},addEventListener(type,callback){globalListeners[type]=callback;}};
  const context = vm.createContext({window,document:{getElementById:id=>{assert(map[id], 'Unknown ID '+id);return map[id];},createElement:tag=>new Element(tag)},__AIMT_TEST__:true});
  new vm.Script(scripts[0][1], {filename:'aimt-table-runtime.js'}).runInContext(context);
  return {model:context.__AIMT_MODEL__,map,sortButtons,writes,globals:state=>globalListeners['openai:set_globals']({detail:{globals:{widgetState:state}}})};
}

const app = boot();
const model = app.model;
assert.equal(model.records.length, 573);
assert.equal(new Set(model.records.map(row=>row.id)).size, 570);
assert.equal(app.writes.length, 0, 'must not save on initial load');
assert.equal(app.map['aimt-case-body-9'].children.length, 25);
assert.equal(app.map['aimt-case-count-9'].textContent, '1–25 of 573 versions · 570 distinct cases');
assert.equal(app.map['aimt-case-page-9'].textContent,'Page 1 of 23');

const base = model.normalizeState({});
const run = patch => model.filterAndSort(model.records,model.normalizeState({...base,...patch}));
assert.equal(run({status:'Released'}).length, 386);
assert.equal(run({status:'Draft'}).length, 187);
assert.equal(run({search:'3264577'}).length, 2);
assert.equal(model.records.find(row=>row.id===3253294).feature,'USB redirection');
assert.equal(model.records.find(row=>row.id===3189207).feature,'WinRE and recovery KVM');
assert.equal(run({search:'  POWER   CONTROL '}).length, 5);
const intersection = run({status:'Draft',tool:'DashCli',feature:'Inventory and profiles'});
assert(intersection.length > 0);
assert(intersection.every(row=>row.status==='Draft'&&row.tool==='DashCli'&&row.feature==='Inventory and profiles'));
assert.equal(run({search:'impossible-casename-zzzz'}).length,0);
const asc=run({sortKey:'id'}),desc=run({sortKey:'id',sortDirection:'desc'});
assert(asc.every((row,i)=>!i||asc[i-1].id<=row.id));
assert(desc.every((row,i)=>!i||desc[i-1].id>=row.id));
assert.equal(model.paginate(asc,999).page,23);
assert.equal(model.paginate(asc,23).rows.length,23);
assert.equal(model.paginate([],99).pageCount,1);
assert.equal(model.paginate([],99).page,1);
const invalid=model.normalizeState({status:'garbage',tool:'garbage',feature:'garbage',page:Infinity,sortKey:'garbage',sortDirection:'garbage',search:7});
assert.equal(JSON.stringify(invalid),JSON.stringify(base));

app.map['aimt-case-status-9'].value='Draft';
app.map['aimt-case-status-9'].dispatch('change');
assert.equal(model.state().status,'Draft');
assert(app.map['aimt-case-count-9'].textContent.includes('187 versions'));
assert.equal(app.writes.length,1);
assert(Buffer.byteLength(JSON.stringify(app.writes[0]))<16384);
assert(!JSON.stringify(app.writes[0]).includes('records'));
app.map['aimt-case-next-9'].dispatch('click');
assert.equal(model.state().page,2);
assert.equal(app.map['aimt-case-page-9'].textContent,'Page 2 of 8');
app.sortButtons[0].dispatch('click');
assert.equal(model.state().sortKey,'id');
assert.equal(model.state().page,1);
assert.equal(app.sortButtons[0].parentElement.getAttribute('aria-sort'),'ascending');
app.sortButtons[0].dispatch('click');
assert.equal(model.state().sortDirection,'desc');

app.map['aimt-case-search-9'].value='impossible-casename-zzzz';
app.map['aimt-case-search-9'].dispatch('input');
assert.equal(app.map['aimt-case-body-9'].children.length,1);
assert.equal(app.map['aimt-case-body-9'].children[0].children[0].textContent,'No cases match these filters.');
assert.equal(app.map['aimt-case-next-9'].disabled,true);
assert.equal(app.map['aimt-case-previous-9'].disabled,true);
const priorWrites=app.writes.length;
app.globals({modelContent:{aimtTable:{status:'Released',search:'3264577',page:9}}});
assert.equal(model.state().status,'Released');
assert.equal(model.state().page,1);
assert.equal(app.writes.length,priorWrites,'incoming global state must not trigger a save');
assert.equal(app.map['aimt-case-body-9'].children.length,2);
const reloaded=boot({modelContent:{aimtTable:{status:'Draft',tool:'AMC',page:2}}});
assert.equal(reloaded.model.state().status,'Draft');
assert.equal(reloaded.model.state().tool,'AMC');
assert.equal(reloaded.writes.length,0);

const draftZero=model.records.find(row=>row.status==='Draft'&&row.released===0);
assert(draftZero);
app.model.update({search:String(draftZero.id),status:'Draft',tool:'',feature:''},false);
const anchors=[];
function collect(node) { if(node.tagName==='a') anchors.push(node);for(const child of node.children??[]) if(child&&typeof child==='object') collect(child); }
collect(app.map['aimt-case-body-9']);
assert(anchors.some(anchor=>anchor.textContent==='Released r0'&&anchor.href.endsWith('&R=0')));
assert(anchors.every(anchor=>anchor.target==='_blank'&&anchor.rel==='noopener noreferrer'));
assert.equal(model.records.filter(row=>row.status==='Draft'&&row.released!==null).length,114);
console.log(JSON.stringify({passed:true,rows:model.records.length,cases:new Set(model.records.map(r=>r.id)).size,released:386,draft:187,tested:['search','combined filters','zero results','numeric sorting','pagination','state validation','restore','global-state updates without saves','DOM event wiring','prior released revision zero','safe links','literal HTML fragment']}));
