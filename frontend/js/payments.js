import {aggregate,csv} from './metrics.js'
import {ic} from './overview.js'
const $=s=>document.querySelector(s)
export function historyView({rows,source,esc,money,human,day,stamp,zone,detail,options}){
 const batch=$('#batchFilter')
 if(batch){batch.setAttribute('aria-label','Simulation batch');batch.closest('label').firstChild.remove();$('#tools').prepend(batch.closest('label'))}
 $('#tools').insertAdjacentHTML('beforeend','<button class="primary" id="export"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M12 2v13m-5-5 5 5 5-5M4 15v6h16v-6"/></svg>Export CSV</button>')
 const data=[...rows].sort((a,b)=>Date.parse(b.created_at)-Date.parse(a.created_at))
 const distinct=k=>[...new Set(data.map(r=>r[k]).filter(Boolean))].sort()
 const states=distinct('status'),groups=new Map()
 for(const r of data)if(r.order_id){
   if(!groups.has(r.order_id))groups.set(r.order_id,[])
   groups.get(r.order_id).push(r)
 }
 const lab=source==='synthetic',size=8
 let offset=0,hits=[]
 const badge=r=>`<span class="pill ${r.status==='failed'?'red':r.captured?'mint':''}">${esc(human(r.status))}</span>`
 const peers=r=>groups.get(r.order_id)||[]
 const settled=r=>peers(r).some(x=>x.order_status==='paid'||x.amount_due===0)
 const later=r=>r.status==='failed'&&settled(r)&&peers(r).some(x=>x.captured&&Date.parse(x.created_at)>Date.parse(r.created_at))
 const outcome=r=>lab?human(r.outcome_status)||'—':r.verified_paise>0?'Verified recovery':later(r)?'Paid later':r.order_status==='paid'?'Paid':settled(r)?'Settled':r.amount_due>0?money(r.amount_due)+' due':human(r.order_status)||'—'
 const time=new Intl.DateTimeFormat('en-GB',{timeZone:zone,hour:'2-digit',minute:'2-digit',second:'2-digit'})
 $('#view').innerHTML=`<div class="stats"></div><article class="history"><div class="barhead"><h2>Transaction history</h2><select id="sort" aria-label="Sort transactions"><option value="new">Newest first</option><option value="old">Oldest first</option><option value="high">Highest amount</option><option value="low">Lowest amount</option></select></div>
 <form id="criteria"><label>Payment or order<input id="query" type="search" placeholder="Search by ID"></label><label>Method<select id="method">${options({'':'All methods',...Object.fromEntries(distinct('method').map(v=>[v,human(v)]))})}</select></label><label>From<input type="date" id="from"></label><label>Through<input type="date" id="to"></label><button type="reset">Reset</button></form>
 <input type="hidden" id="status" value=""><div id="states"></div><div id="results"></div></article>`
 function open(r){
  detail(r)
  $('#details h2').innerHTML=money(r.amount)+' '+badge(r)
  const section=document.createElement('section')
  section.className='orderTrail'
  section.innerHTML='<h3>'+esc(outcome(r))+'</h3>'+(later(r)?'<p>The order was paid on a later attempt. No further payment is due.</p>':'')+(lab?'<p>Simulation only · '+money(r.simulated_paise||0)+' simulated recovery</p>':'<p>Verified recovery · '+money(r.verified_paise||0)+'</p>')
  if(peers(r).length>1){
   section.insertAdjacentHTML('beforeend','<h3>Attempts on this order</h3>')
   for(const x of [...peers(r)].reverse()){
    const b=document.createElement('button')
    b.innerHTML=badge(x)+'<span>'+esc(stamp(x.created_at))+'</span><b>'+money(x.amount)+'</b>'
    b.disabled=x===r;b.onclick=()=>open(x);section.append(b)
   }
  }
  $('#details h2').after(section)
  const dialog=$('dialog')
  dialog.scrollTop=0
  dialog.setAttribute('aria-label','Transaction details')
 }
 const card=(name,value,hint,icon,color)=>`<article class="kpi" style="--accent:${color}"><div><span>${ic(icon)}</span>${name}</div><strong>${value}</strong><p>${hint}</p></article>`
 function render(){
  const start=$('#from').value,end=$('#to').value,q=$('#query').value.toLowerCase().trim(),m=$('#method').value,s=$('#status').value
  const invalid=start&&end&&start>end
  const base=invalid?[]:data.filter(r=>(!m||r.method===m)&&(!q||[r.order_id,r.payment_id].some(v=>v?.toLowerCase().includes(q)))&&(!start||day(r.created_at)>=start)&&(!end||day(r.created_at)<=end))
  hits=base.filter(r=>!s||r.status===s)
  const sort=$('#sort').value
  if(sort==='old')hits.reverse()
  if(sort==='high'||sort==='low')hits.sort((a,b)=>(sort==='high'?-1:1)*(a.amount-b.amount))
  $('#export').disabled=!hits.length
  const a=aggregate(hits),n=hits.filter(r=>r.captured).length
  $('.stats').innerHTML=invalid?'':card('Transactions',a.count,new Set(hits.map(r=>r.order_id).filter(Boolean)).size+' linked orders','layers','#635bff')+card('Captured value',money(a.captured),n+' captured','cash','#00a98b')+card('Failed value',money(a.value),a.failed+' failed attempts','warn','#ef6840')+card(lab?'Simulated recovery':'Verified recovery',money(lab?a.simulated:a.verified),lab?'Lab only':source==='test'?'Test payments only':'Attributed payments','target','#347cec')
  $('#states').innerHTML=['',...states].map(k=>`<button data-status="${esc(k)}" aria-pressed="${k===s}">${esc(human(k)||'All')} <b>${k?base.filter(r=>r.status===k).length:base.length}</b></button>`).join('')
  $('#states').querySelectorAll('button').forEach(b=>b.onclick=()=>{$('#status').value=b.dataset.status;offset=0;render();$('#states [aria-pressed=true]').focus({preventScroll:true})})
  if(!hits.length){$('#results').innerHTML='<p role="status">'+(invalid?'Choose an end date on or after the start date.':rows.length?'No matching payments. Reset the filters to see all attempts.':'No transactions in this source.')+'</p>';return}
  const shown=hits.slice(offset,offset+size)
  $('#results').innerHTML=`<div class="tx headings"><span>Payment ID</span><span>Date & time</span><span>Method</span><span>Amount</span><span>Status</span><span>${lab?'Simulation':'Order'}</span></div>`+shown.map((r,i)=>`<button class="tx" data-tx="${i}"><span title="${esc(r.payment_id)}">${esc(r.payment_id)}</span><span>${esc(stamp(r.created_at).split(',')[0])} <small>${time.format(new Date(r.created_at))}</small></span><span>${esc(human(r.method))}</span><strong>${money(r.amount)}</strong><span>${badge(r)}</span><span>${esc(outcome(r))}</span>${ic('arrow',15)}</button>`).join('')+`<div class="pager"><span>${offset+1}–${offset+shown.length} of ${hits.length} transactions</span><button id="prev" ${offset?'':'disabled'}>Previous</button><button id="next" ${offset+size<hits.length?'':'disabled'}>Next</button></div>`
  document.querySelectorAll('[data-tx]').forEach(b=>b.onclick=()=>open(shown[b.dataset.tx]))
  $('#prev').onclick=()=>{offset-=size;render()};$('#next').onclick=()=>{offset+=size;render()}
 }
 $('#criteria').oninput=$('#sort').onchange=()=>{offset=0;render()}
 $('#criteria').onsubmit=e=>e.preventDefault()
 $('#criteria').onreset=()=>{offset=0;$('#status').value='';$('#sort').value='new';setTimeout(render)}
 $('#export').onclick=()=>{
  const a=document.createElement('a')
  a.href=URL.createObjectURL(new Blob([csv(hits)],{type:'text/csv;charset=utf-8'}))
  a.download='payrevive-'+source+'-transactions.csv';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)
 }
 render()
}
