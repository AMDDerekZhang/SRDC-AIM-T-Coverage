const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const html=fs.readFileSync(path.join(__dirname,'SRDC-AIMT-Coverage.html'),'utf8');
const scripts=[...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(x=>x[1]);
for(const script of scripts)new vm.Script(script);
class Element{
  constructor(dataset={}){this.dataset=dataset;this.listeners={};this.value='';this.open=false;this.hidden=false;this.attributes={};this.children=[];this.parentElement=null;this.classList={toggle:()=>{}};}
  addEventListener(type,fn){(this.listeners[type]??=[]).push(fn);}
  dispatchEvent(event){if(!event.target)event.target=this;event.currentTarget=this;for(const fn of this.listeners[event.type]??[])fn(event);if(event.bubbles&&this.parentElement)this.parentElement.dispatchEvent(event);return !event.defaultPrevented;}
  setAttribute(key,value){this.attributes[key]=String(value);}
  removeAttribute(key){delete this.attributes[key];}
  scrollIntoView(){this.scrolled=true;}
  append(...children){for(const child of children){if(child.parentElement){const index=child.parentElement.children.indexOf(child);if(index>=0)child.parentElement.children.splice(index,1);}child.parentElement=this;this.children.push(child);}}
  focus(){document.activeElement=this;}
}
function event(type,properties={}){return {type,defaultPrevented:false,preventDefault(){this.defaultPrevented=true;},...properties};}
const nav=['overview','results','definitions','ai','review'].map(name=>new Element({nav:name,...(['results','definitions'].includes(name)?{viewTarget:name}:{}),...(name==='review'?{openDetails:'original-plan-details'}:{})}));
const outcome=[new Element({outcomeFilter:'Passed'})];
const ids=['aimt-view-9','aimt-results-status-9','aimt-results-panel-9','original-plan-details','aimt-space9-explorer','aimt-ai-window','aimt-ai-window-body','aimt-ai-minimize','aimt-ai-close','aimt-ai-launcher','aimt-ai-form-9','aimt-ai-question-9'];
const elements=Object.fromEntries(ids.map(id=>[id,new Element()]));
const aiSection=new Element();
const document={activeElement:new Element(),querySelectorAll:q=>q==='[data-nav]'?nav:outcome,querySelector:q=>q==='.aimt-ai-section'?aiSection:null,getElementById:id=>elements[id]??null};
const originalFocus=document.activeElement;
const question=elements['aimt-ai-question-9'];
const form=elements['aimt-ai-form-9'];
const panel=elements['aimt-ai-window'];
const body=elements['aimt-ai-window-body'];
const minimize=elements['aimt-ai-minimize'];
const close=elements['aimt-ai-close'];
const launcher=elements['aimt-ai-launcher'];
const draft='Have we tested RZ616 on Medusa PI085?\nKeep this draft.';
question.value=draft;
let retainedFormEvents=0;
form.addEventListener('submit',()=>retainedFormEvents++);
elements['aimt-space9-explorer'].append(aiSection);
aiSection.append(form);
form.append(question);
panel.append(body);
vm.runInNewContext(scripts.at(-1),{document,window:{matchMedia:()=>({matches:true})},Event:class{constructor(type){this.type=type;}}});

// Moving the original section retains the existing form, handlers, and draft.
assert.equal(aiSection.parentElement,body);
assert(!elements['aimt-space9-explorer'].children.includes(aiSection));
assert.equal(body.children.filter(node=>node===aiSection).length,1);
assert.equal(aiSection.children[0],form);
assert.equal(question.value,draft);
assert.equal(panel.hidden,false);
assert.equal(body.hidden,false);
assert.equal(launcher.hidden,true);
assert.equal(panel.attributes['data-window-state'],'open');
assert.equal(document.activeElement,originalFocus,'Default-open window must not steal focus');

minimize.dispatchEvent(event('click'));
assert.equal(panel.hidden,false);
assert.equal(body.hidden,true);
assert.equal(launcher.hidden,true);
assert.equal(minimize.attributes['aria-expanded'],'false');
assert.match(minimize.attributes['aria-label'],/Restore/);
assert.equal(document.activeElement,minimize);
assert.equal(question.value,draft);
minimize.dispatchEvent(event('click'));
assert.equal(body.hidden,false);
assert.equal(minimize.attributes['aria-expanded'],'true');

close.dispatchEvent(event('click'));
assert.equal(panel.hidden,true);
assert.equal(launcher.hidden,false);
assert.equal(document.activeElement,launcher);
assert.equal(question.value,draft);
launcher.dispatchEvent(event('click'));
assert.equal(panel.hidden,false);
assert.equal(body.hidden,false);
assert.equal(launcher.hidden,true);
assert.equal(document.activeElement,question);

// Reopening after a minimized-and-closed state restores the full body.
minimize.dispatchEvent(event('click'));
close.dispatchEvent(event('click'));
launcher.dispatchEvent(event('click'));
assert.equal(body.hidden,false);
assert.equal(question.value,draft);
question.dispatchEvent(event('keydown',{key:'a',bubbles:true}));
assert.equal(panel.hidden,false);
const escape=event('keydown',{key:'Escape',bubbles:true});
question.dispatchEvent(escape);
assert.equal(escape.defaultPrevented,true);
assert.equal(panel.hidden,true);
assert.equal(document.activeElement,launcher);
const openFromSidebar=event('click');
nav[3].dispatchEvent(openFromSidebar);
assert.equal(openFromSidebar.defaultPrevented,true,'AI navigation must not jump to the old form location');
assert.equal(panel.hidden,false);
assert.equal(body.hidden,false);
assert.equal(document.activeElement,question);
assert.equal(question.value,draft);
form.dispatchEvent(event('submit'));
assert.equal(retainedFormEvents,1,'Reparenting must retain existing form listeners');

nav[2].dispatchEvent(event('click'));assert.equal(elements['aimt-view-9'].value,'definitions');
nav[4].dispatchEvent(event('click'));assert.equal(elements['original-plan-details'].open,true);
outcome[0].dispatchEvent(event('click'));assert.equal(elements['aimt-view-9'].value,'results');assert.equal(elements['aimt-results-status-9'].value,'Passed');assert.equal(elements['aimt-results-panel-9'].scrolled,true);
module.exports={passed:true,executableScripts:scripts.length,checks:['script syntax','definition navigation','original review expansion','outcome filter handoff','results view and scroll target','single original AI section reparented','default-open non-stealing focus','minimize and restore','close and launcher reopening','minimized-close restores body','Escape close and focus return','sidebar AI open and focus','raw question draft preserved','existing AI form listeners retained']};
