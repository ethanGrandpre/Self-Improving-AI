'use strict';
const $ = id => document.getElementById(id);
const names = {set:'Set + numeric sort',linear:'Sort + adjacent deduplication',quadratic:'Filter by first index + sort'};
const key = 'recursive-lab-browser-v1';
let state = {stable:'set', experiments:[], events:[], emergency:false};
let worker = null, continuous = false, timer = null, busy = false, cancelRun = null;
try {
  const saved = JSON.parse(localStorage.getItem(key));
  if (saved && names[saved.stable] && Array.isArray(saved.experiments) && Array.isArray(saved.events)) state = saved;
} catch (e) { console.warn('Local history could not be read',e); }
function persist() {
  try { localStorage.setItem(key, JSON.stringify(state)); }
  catch (e) { $('status').textContent = 'Storage full or unavailable — export your history'; }
}
function event(message) {
  state.events.unshift({at:new Date().toISOString(),message});
  state.events = state.events.slice(0,300);
  persist(); render();
}
function text(tag, content, className) {
  const element = document.createElement(tag); element.textContent = content;
  if (className) element.className = className;
  return element;
}
function median(values) { const a=values.slice().sort((a,b)=>a-b); return a[Math.floor(a.length/2)]; }
function deviation(values) { const mean=values.reduce((a,b)=>a+b,0)/values.length; return Math.sqrt(values.reduce((a,b)=>a+(b-mean)**2,0)/(values.length-1)); }
function corpus(seed,size) {
  let x=seed>>>0;
  const random=()=>{ x^=x<<13; x^=x>>>17; x^=x<<5; return (x>>>0)/4294967296; };
  return [Array.from({length:size},()=>Math.floor(random()*size)-size/2),
    Array.from({length:size},()=>Math.floor(random()*20)-10),
    Array.from({length:size},(_,i)=>size-i)];
}
function expected(values) {
  // Independent reference: a frequency map and ordered keys.
  const seen = new Map(); for (const number of values) seen.set(number,true);
  return Array.from(seen.keys()).sort((a,b)=>a-b);
}
function grade(result,answers) {
  const checks=result.outputs.flatMap(outputs=>outputs.map((output,i)=>JSON.stringify(output)===JSON.stringify(answers[i])));
  return {samples:result.samples,median:median(result.samples),sd:deviation(result.samples),accuracy:checks.filter(Boolean).length/checks.length};
}
function measure(payload) {
  return new Promise((resolve,reject)=>{
    worker=new Worker('worker.js');
    const timeout=setTimeout(()=>finish(new Error('Worker exceeded 12-second execution limit')),12000);
    function finish(error,result) {
      clearTimeout(timeout); if(worker)worker.terminate(); worker=null; cancelRun=null;
      error ? reject(error) : resolve(result);
    }
    cancelRun=()=>finish(new Error('Experiment cancelled by user'));
    worker.onmessage=({data})=>data.error ? finish(new Error(data.error)) : finish(null,data);
    worker.onerror=e=>finish(new Error(e.message || 'Worker failed'));
    worker.postMessage(payload);
  });
}
async function run() {
  if(busy || state.emergency)return;
  busy=true; $('run').disabled=true; $('status').textContent='Measuring in a background worker';
  const candidate=$('candidate').value, baseline=state.stable, size=Number($('size').value);
  const seed=crypto.getRandomValues(new Uint32Array(1))[0] || 1;
  const row={id:crypto.randomUUID(),at:new Date().toISOString(),baseline,candidate,size,seed,
    objective:$('objective').value.trim() || 'Compare '+names[candidate]+' with '+names[baseline],
    conditions:{suite:'browser-sort-v1',userAgent:navigator.userAgent,repeats:5,size},status:'running'};
  event('Experiment started: '+row.objective);
  try {
    const cases=corpus(seed,size), answers=cases.map(expected);
    const result=await measure({baseline,candidate,cases});
    row.before=grade(result.baseline,answers); row.after=grade(result.candidate,answers);
    const gain=row.before.median-row.after.median;
    const threshold=Math.max(row.before.median*.1,2*Math.max(row.before.sd,row.after.sd),.1);
    const acceptable=row.after.accuracy===1 && row.before.accuracy===1 && gain>threshold;
    row.status=acceptable?'accepted':'rejected';
    row.reason=row.after.accuracy<1?'Correctness regression':acceptable?
      'Latency reduction exceeds 10%, twice observed sample deviation, and 0.1 ms.':
      'No demonstrated improvement beyond timing uncertainty.';
    if(acceptable) state.stable=candidate;
    event(row.status+': '+row.reason);
  } catch(e) { row.status='failed'; row.reason=e.message; event('Experiment failed: '+e.message); }
  finally {
    state.experiments.unshift(row); state.experiments=state.experiments.slice(0,200);
    busy=false; $('run').disabled=state.emergency; $('status').textContent=state.emergency?'Emergency stop latched':continuous?'Waiting for next benchmark':'Ready';
    persist(); render();
    if(continuous&&!state.emergency) timer=setTimeout(run,10000);
  }
}
function render() {
  const rows=state.experiments;
  $('stable').textContent=names[state.stable]; $('count').textContent=rows.length;
  $('decisions').textContent=rows.filter(r=>r.status==='accepted').length+' accepted · '+rows.filter(r=>r.status==='rejected').length+' rejected · '+rows.filter(r=>r.status==='failed').length+' failed';
  const latest=rows[0]; $('accuracy').textContent=latest?.after?(latest.after.accuracy*100).toFixed(0)+'%':'Unavailable';
  $('latest').textContent=latest ? latest.status.toUpperCase()+': '+latest.reason+(latest.after?` Baseline ${latest.before.median.toFixed(3)} ms (SD ${latest.before.sd.toFixed(3)}); candidate ${latest.after.median.toFixed(3)} ms (SD ${latest.after.sd.toFixed(3)}).`:''):'Run an experiment to establish real measurements.';
  $('rows').replaceChildren();
  rows.forEach((row,i)=>{
    const tr=document.createElement('tr'); tr.tabIndex=0;
    [String(rows.length-i),names[row.candidate],row.status,row.after?(row.after.accuracy*100).toFixed(0)+'%':'Unavailable',row.after?row.after.median.toFixed(3)+' ms':'Unavailable'].forEach(v=>tr.append(text('td',v)));
    const select=()=>{
      $('detail').replaceChildren(text('h2',row.objective),text('pre',JSON.stringify(row,null,2)));
      if(row.status==='accepted') {
        const restore=text('button','Restore this stable algorithm');
        restore.onclick=()=>{if(busy){event('Pause and wait for the current experiment before restoring.');return;}state.stable=row.candidate;event('Restored algorithm: '+names[row.candidate]);};
        $('detail').prepend(restore);
      }
    };
    tr.onclick=select; tr.onkeydown=e=>{if(e.key==='Enter')select();}; $('rows').append(tr);
  });
  $('feed').replaceChildren(...state.events.map(e=>{const el=text('div',e.message,'event');el.prepend(text('time',new Date(e.at).toLocaleString()));return el;}));
  const measured=rows.filter(r=>r.after).slice(0,20).reverse(); $('chart').replaceChildren();
  if(!measured.length)$('chart').append(text('p','No measured candidate results yet.'));
  const max=Math.max(1,...measured.map(r=>r.after.median));
  measured.forEach((r,i)=>{const bar=text('div','','bar '+r.status);bar.style.height=(15+160*r.after.median/max)+'px';bar.title=`${r.status}: ${r.after.median.toFixed(3)} ms, ${r.size} integers/case, ${new Date(r.at).toLocaleString()}`;bar.append(text('span',String(i+1)));$('chart').append(bar);});
}
$('run').onclick=run;
$('continuous').onclick=()=>{
  if(state.emergency){state.emergency=false;$('run').disabled=false;event('Emergency latch cleared by Start.');}
  continuous=true;clearTimeout(timer);event('Continuous measurements started; this does not generate AI objectives.');run();
};
$('pause').onclick=()=>{continuous=false;clearTimeout(timer);$('status').textContent=busy?'Pausing after this experiment':'Paused';event('Continuous measurements paused.');};
$('stop').onclick=()=>{continuous=false;clearTimeout(timer);state.emergency=true;if(cancelRun)cancelRun();$('run').disabled=true;$('status').textContent='Emergency stop latched';event('Emergency stop requested; background work is stopped. Use Start to clear the latch.');};
$('export').onclick=()=>{const url=URL.createObjectURL(new Blob([JSON.stringify(state,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download='recursive-lab-browser-history.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);event('History exported as JSON.');};
document.querySelectorAll('[data-tab]').forEach(button=>button.onclick=()=>{
  document.querySelectorAll('.panel').forEach(p=>p.hidden=p.id!==button.dataset.tab);
  document.querySelectorAll('.tab').forEach(b=>b.classList.toggle('active',b===button));
});
$('source-choice').onchange=()=>{$('code').textContent=algorithms[$('source-choice').value].toString();};
$('source-choice').onchange();
if(state.emergency){$('run').disabled=true;$('status').textContent='Emergency stop latched';}
render();
