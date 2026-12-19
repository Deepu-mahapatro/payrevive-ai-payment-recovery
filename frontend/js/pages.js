import {ic} from './overview.js'
import {aggregate,csv} from './metrics.js'
const $=s=>document.querySelector(s)
function selectors(){
 for(const [id,title] of [['case','Failed payment'],['batchFilter','Simulation batch']]){
  const el=$('#'+id)
  if(!el)continue
  if(el.parentElement.firstChild.nodeType===3)el.parentElement.firstChild.remove()
  el.setAttribute('aria-label',title)
  if(id==='batchFilter')for(const opt of el.options)if(opt.value)opt.textContent=opt.textContent.split(',')[0]+' · '+opt.value.slice(0,6)
 }
 $('#tools').append($('#refreshOverview'))
}
const card=(k,v,info,icon,c)=>`<article class="kpi" style="--accent:${c}"><div><span>${ic(icon)}</span>${k}</div><strong>${v}</strong><p>${info}</p></article>`
function donut(parts,center,label){
 const n=parts.reduce((s,p)=>s+p[1],0)
 let edge=0
 const stops=parts.map(([k,v,c])=>{const start=edge;edge+=100*v/(n||1);return c+' '+start+'% '+edge+'%'}).join(',')
 return `<div class="wheel" style="background:${n?'conic-gradient('+stops+')':'#eef0f8'}"><div><strong>${center}</strong>${label}</div></div>`+parts.map(([k,v,c])=>`<div class="legend"><span><i style="background:${c}"></i>${k}</span><b>${v}</b></div>`).join('')
}
const tally=(list,get)=>{const counts=new Map();for(const r of list){const k=get(r)||'Unknown';counts.set(k,1+(counts.get(k)||0))}return [...counts].sort((a,b)=>b[1]-a[1])}
function bars(pairs,n,esc,human){
 return pairs.map(([key,v])=>`<div class="metricbar"><span>${esc(human(key))}</span><b>${v}</b><i><em style="width:${100*v/(n||1)}%"></em></i></div>`).join('')||'<p>No failures in this selection.</p>'
}
export function outcomes({r,rows,source,esc,human,money,stamp,detail,url,facts,feedbackPanel,timeline,more}){
 selectors()
 const lab=source==='synthetic',a=aggregate(rows),value=lab?r.simulated_paise:r.verified_paise
 const original=r.originalDecision||r
 const receipt=source==='test'&&r.verified_test_recovery
 const auto=source==='test'&&original.automatic_case
 const status=receipt?(receipt.recovery_source==='MANUAL'?'Verified manual recovery':'Verified automatic recovery'):auto?.status==='MANUAL_REVIEW'?'Manual review required':auto?.status==='AWAITING_CUSTOMER'?(r.amount_due===0?'Check receipt':'Awaiting customer'):human(r.outcome_status)||'Awaiting outcome'
 const paid=r.order_status==='paid'||r.amount_due===0
 const success=rows.filter(x=>lab?x.outcome_status==='SIMULATED_SUCCESS':x.verified_paise>0).length
 const skipped=rows.filter(x=>x.status==='failed'&&(lab?x.outcome_status==='SKIPPED':!x.verified_paise&&['STOPPED','BLOCKED'].includes(x.outcome_status))).length
 const parts=[[lab?'Simulated success':'Verified',success,'#0cb695'],[lab?'Other results':'Unverified',a.failed-success-skipped,'#635bff'],[lab?'Skipped':'Stopped or blocked',skipped,'#ffaa52']]
 const result=`<div class="panes"><div class="stack"><article class="result"><div>${ic('target')} ${esc(status)}</div><strong>${money(value??0)}</strong><p>${lab?'Simulated recovery · ₹0 verified':source==='test'?(receipt?'Verified in Test · no live revenue':'Test case · no attributed recovery'):'Verified recovery'}</p><div class="mini">${esc(r.payment_id)} · ${esc(human(r.method))} · ${money(r.amount)}</div></article>
 <article><div class="barhead"><h2>${lab?'Simulation details':'Revenue attribution'}</h2><button id="inspect">Payment ${ic('arrow',15)}</button></div>
 ${auto?.reason?'<p>'+esc(auto.reason)+'</p>':''}
 ${facts({'Action':human(receipt?r.selected_action:auto?.selected_action||r.prior_action||r.selected_action),'Execution':!receipt&&auto?.status==='MANUAL_REVIEW'?'No automatic checkout issued':human(r.execution_status),'Order status':r.order_status,'Order due':money(r.amount_due),'Outcome verified':lab?null:r.outcome_verified??'Unconfirmed','Attribution verified':lab?null:r.attribution_verified??'Unconfirmed','Reward':r.reward??'Not eligible','Learning update':r.posterior_updated,'Observed':stamp(r.observed_at)})}
 ${paid&&!value?'<p>Order settled. No attributed recovery was recorded.</p>':''}
 <a class="primary" href="${url('recovery',r.payment_id)}">Review decision →</a></article></div>
 <article><h2>${lab?'Simulation outcomes':'Recovery outcomes'}</h2><p>${a.failed} failed attempts in this selection</p>${donut(parts,a.failed,'Failures')}<div class="callout">${lab?'Simulated recovery':'Verified recovery'}<strong>${money(lab?a.simulated:a.verified)}</strong></div></article></div>`
 const feedback=`<div class="grid"><article><h2>Feedback eligibility</h2>${facts({Status:r.feedback_status||'Awaiting feedback',Reward:r.reward??'Unavailable',Learning:human(r.learning_mode),'Posterior updated':r.posterior_updated,Evaluated:stamp(r.calculated_at)})}${more('Feedback reasons',r.feedback_reasons)}</article><article><h2>Learning update</h2>${feedbackPanel(r)}${facts({'Alpha increment':r.alpha_increment,'Beta increment':r.beta_increment})}${lab?'<p>Learning is limited to this batch.</p>':''}</article></div>`
 const audit='<div class="grid"><article>'+timeline(original)+'</article><article><h2>Record identifiers</h2>'+facts({'Payment ID':r.payment_id,'Order ID':r.order_id,'Prediction ID':r.original_prediction_id||r.prediction_id,'Decision ID':r.decision_id,'Execution ID':r.execution_id,'Outcome ID':r.outcome_id})+'</article></div>'
 $('#view').innerHTML='<div class="switches"><button>Outcome</button><button>Feedback</button><button>Audit trail</button></div><div id="outPanel"></div>'
 const buttons=document.querySelectorAll('.switches button')
 buttons.forEach((b,i)=>b.onclick=()=>{buttons.forEach(t=>t.setAttribute('aria-pressed',t===b));$('#outPanel').innerHTML=[result,feedback,audit][i];if(!i)$('#inspect').onclick=()=>detail(original)})
 buttons[0].click()
}
export function labResult({sample,esc,human,pct,money}){
 const a=aggregate(sample)
 if(!a.count)return
 const accepted=sample.filter(r=>r.diagnosis_status==='ACCEPTED').length
 $('#recent').innerHTML=`<h2>Latest batch</h2><div class="stats">${card('Failed value',money(a.value),a.count+' attempts','warn','#ed7947')+card('Simulated recovery',money(a.simulated),'Lab only','cash','#00ae90')+card('Prediction coverage',pct(a.coverage),a.predicted+' predictions','target','#605bff')+card('Mean confidence',pct(a.confidence),accepted+' accepted','rate','#468ae6')}</div>
 <div class="panes"><article><h2>Recovery decisions</h2>${bars(tally(sample,r=>r.selected_action),a.count,esc,human)}</article><article><h2>Prediction results</h2>${donut([['Accepted',accepted,'#635bff'],['Other predictions',a.predicted-accepted,'#ffab50'],['No prediction',a.count-a.predicted,'#d5ddec']],a.count,'Attempts')}</article></div>`
}
export function reports({rows,source,esc,options,human,money,pct,day}){
 selectors()
 const lab=source==='synthetic',key=lab?'simulated':'verified',title=lab?'Simulated recovery':'Verified recovery'
 const choices=k=>Object.fromEntries([...new Set(rows.map(r=>r[k]).filter(Boolean))].map(x=>[x,human(x)]))
 $('#tools').insertAdjacentHTML('beforeend','<button id="export" class="primary">↓ Export CSV</button>')
 $('#view').innerHTML=`<form id="reportFilters"><input aria-label="Search by ID" id="query" type="search" placeholder="Payment or order ID"><label>From<input type="date" id="from"></label><label>To<input type="date" id="to"></label><select aria-label="Method" id="method">${options({'':'All methods',...choices('method')})}</select><select aria-label="Status" id="status">${options({'':'All statuses',...choices('status')})}</select><button type="reset">Reset</button></form><div id="reportBody"></div>`
 const render=()=>{
  const q=$('#query').value.trim().toLowerCase(),from=$('#from').value,to=$('#to').value
  const list=rows.filter(r=>(r.payment_id+' '+(r.order_id||'')).toLowerCase().includes(q)&&(!from||day(r.created_at)>=from)&&(!to||day(r.created_at)<=to)&&['method','status'].every(k=>!$('#'+k).value||r[k]===$('#'+k).value))
  $('#export').disabled=!list.length
  if(!list.length){$('#reportBody').innerHTML='<article>'+(from&&to&&from>to?'Choose an end date on or after the start date.':'No matching transactions.')+'</article>';return}
  $('#export').onclick=()=>{const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([csv(list)],{type:'text/csv'}));a.download='payrevive-'+source+'.csv';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1500)}
  const a=aggregate(list),failed=list.filter(r=>r.status==='failed'),groups=new Map()
  for(const r of list){const k=day(r.created_at);if(!groups.has(k))groups.set(k,[]);groups.get(k).push(r)}
  const parts=tally(failed,r=>r.method).map(([k,n],i)=>[esc(human(k)),n,['#645bff','#0bb596','#ffad54','#5995fa','#da79d4'][i%5]])
  $('#reportBody').innerHTML=`<div class="stats">${card('Failed value',money(a.value),a.failed+' failures','warn','#ef7241')+card('Captured value',money(a.captured),list.filter(r=>r.captured).length+' captures','cash','#0ab590')+card(title,money(a[key]),lab?'Lab only':'Attributed only','target','#635bff')+card('Recovery rate',a.value?pct(a[key]/a.value):'—','By failed value','rate','#4a8ce5')}</div>
  <div class="panes"><article><div class="barhead"><h2>Recovery performance</h2><select aria-label="Group results" id="group"><option value="method">By method</option><option value="day">By date</option><option value="selected_action">By action</option></select></div><div class="series"><span>Failed value</span><span>${title}</span></div><div id="compare"></div></article><article><h2>Failures by method</h2>${donut(parts,a.failed,'Failures')}</article></div>
  <div class="panes"><article><h2>Top failure reasons</h2>${bars(tally(failed,r=>r.error_reason).slice(0,5),a.failed,esc,human)}</article><article><h2>Diagnosis coverage</h2>${bars(tally(failed,r=>r.diagnosis_status),a.failed,esc,human)}<div class="callout">Mean confidence<strong>${pct(a.confidence)}</strong></div></article></div>`
  const plot=()=>{
   const field=$('#group').value
   const data=field==='day'?[...groups].sort(([a],[b])=>b.localeCompare(a)).map(([d,rs])=>[d,aggregate(rs)]):tally(failed,r=>r[field]).map(([k])=>[human(k),aggregate(failed.filter(r=>(r[field]||'Unknown')===k))])
   const mx=Math.max(1,...data.map(([,v])=>Math.max(v.value,v[key])))
   $('#compare').innerHTML=data.map(([k,v])=>`<div class="compare"><b>${esc(k)}</b><div>${['value',key].map(i=>'<div><i style="width:'+100*v[i]/mx+'%"></i><span>'+money(v[i])+'</span></div>').join('')}</div></div>`).join('')||'<p>No failures in this selection.</p>'
  }
  $('#group').onchange=plot;plot()
 }
 $('#reportFilters').oninput=render;$('#reportFilters').onreset=()=>setTimeout(render);$('#reportFilters').onsubmit=e=>e.preventDefault();render()
}
