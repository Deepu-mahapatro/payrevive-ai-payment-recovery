import {missingFeatures} from './feature-contract.js'
import {ic} from './overview.js'
const $=s=>document.querySelector(s)
export function recovery({r,rows,source,esc,human,money,pct,stamp,url,detail,more,ms,facts}){
 const lab=source==='synthetic',paid=!lab&&(r.settled||r.order_status==='paid'||r.amount_due===0)
 const receipt=source==='test'&&r.verified_test_recovery
 const auto=source==='test'&&r.automatic_case
 const reviewed=auto?.status==='MANUAL_REVIEW'
 const manual=receipt?.recovery_source==='MANUAL'
 const action=paid?'STOP_RETRY':r.selected_action
 const names={STOP_RETRY:'Stop retries',MANUAL_REVIEW:'Manual review',NOTIFY_CUSTOMER:'Notify customer',DELAYED_RETRY:'Delayed retry',IMMEDIATE_RETRY:'Immediate retry',REQUEST_REAUTHENTICATION:'Request reauthentication',ESCALATE_MERCHANT:'Escalate to merchant'}
 const label=v=>Object.hasOwn(names,v)?names[v]:human(v)||'Awaiting decision'
 const peers=r.order_id?rows.filter(x=>x.order_id===r.order_id).sort((a,b)=>Date.parse(a.created_at)-Date.parse(b.created_at)):[]
 const capture=peers.find(x=>x.captured&&Date.parse(x.created_at)>Date.parse(r.created_at))
 const scores=Array.isArray(r.action_scores)?r.action_scores.filter(s=>s?.action&&Number.isFinite(s.sampled_probability)).sort((a,b)=>b.sampled_probability-a.sampled_probability):[]
 const method=r.selection_method?.includes('THOMPSON')?'Contextual Thompson sampling':human(r.selection_method)
 const blocked=r.diagnosis_status==='BLOCKED'
 const reason=receipt?'The '+(manual?'manual':'automatic')+' Test receipt was verified. No further payment is due':reviewed&&!paid?auto.reason:paid?(capture?'A later payment settled this order. No further payment is due.':'The order has no remaining balance.'):blocked?'Diagnosis blocked. Review the gateway evidence before taking action.':r.decision_evidence?.summary||r.decision_evidence?.reason||(r.selected_action?'See the recorded eligibility and execution checks.':'Waiting for a recorded decision.')
 const amount=lab?r.simulated_paise:r.verified_paise
 const revenue=lab?'Simulated recovery':'Verified recovery'
 const status=receipt?'Verified in Test':paid?'Order settled':reviewed?'Review required':lab?'Simulation':r.execution_performed?'Executed':r.execution_status==='BLOCKED'||blocked?'Blocked':'Read only'
 for(const [id,title] of [['case','Failed payment'],['batchFilter','Simulation batch']]){
  const picker=$('#'+id)
  if(!picker)continue
  picker.setAttribute('aria-label',title)
  if(picker.parentElement.firstChild.nodeType===3)picker.parentElement.firstChild.remove()
  if(id==='batchFilter')for(const o of picker.options)if(o.value)o.textContent=o.textContent.split(',')[0]+' · '+o.value.slice(0,6)
 }
 for(const option of $('#case').options){
  const row=rows.find(v=>v.payment_id===option.value)
  if(row)option.textContent=option.textContent.split(' · ')[0]+' · '+label(row.selected_action)
 }
 $('#tools').append($('#refreshOverview'))
 const pair=(k,v)=>`<div class="pair"><span>${k}</span><b>${esc(v)}</b></div>`
 const event=(k,v,color)=>`<div class="stage ${color}"><i></i><div>${k}<b>${esc(v)}</b></div></div>`
 const chart=scores.length?`<div class="barhead"><h2>${paid?'Original action scores':'Action comparison'}</h2><select id="measure" aria-label="Score type"><option value="sampled_probability">Sampled score</option>${scores.every(s=>Number.isFinite(s.posterior_mean))?'<option value="posterior_mean">Posterior mean</option>':''}</select></div>
 <p id="explanation"></p><div id="actions"></div><p class="note">Select an action to inspect its model statistics.</p>`:
 `<h2>${paid?'Order attempts':'Decision checks'}</h2>${paid&&peers.length?'<div id="attemptList">'+peers.map((p,i)=>`<button data-attempt="${i}"><span>${esc(human(p.status))}<small>${stamp(p.created_at)}</small></span><b>${money(p.amount)}</b>${ic('arrow',16)}</button>`).join('')+'</div>':
 pair('Gateway reason',human(r.error_reason))+pair('Diagnosis',human(r.diagnosis_status)||'Pending')+pair('Unavailable inputs',r.features?missingFeatures(r).length:'Unknown')+pair('Order status',human(r.order_status)||'Unavailable')+pair('Decision method',method||'Pending')}
 <p class="note">${paid?'A paid order alone does not establish recovery attribution.':'No comparison scores were recorded for this decision.'}</p>`
 const info=lab?'Lab result only · ₹0 verified':source==='test'?'Razorpay Test · no live revenue':r.verified_paise>0?'Verified and attributed':capture?'Later capture · no verified attribution':'No verified attribution'
 const chosen=r.prior_action||r.selected_action
 const executed=lab?human(r.execution_status):r.execution_performed?'Performed':human(r.execution_status)||(r.execution_performed===false?'Not performed':'Not recorded')
 $('#view').innerHTML=`<div class="aiGrid"><article class="decisionBox"><div class="cap">${ic('layers')} Recovery decision <span>${status}</span></div>
 <h2>${receipt?(manual?'Manual recovery verified':'Recovery verified'):esc(label(action))}</h2><p>${esc(String(reason).replace(/\.$/,'')||reason)}.</p>
 <div class="meta">${esc(r.payment_id)} · ${money(r.amount)} · ${esc(human(r.method))}</div>
 <div class="go"><a class="primary" href="${url('outcomes',r.payment_id)}">View outcome ${ic('arrow',16)}</a><a class="light" href="${url('insights',r.payment_id)}">${ic('spark',16)} AI Insights</a></div></article>
 <article class="valueBox"><div class="barhead"><h2>${revenue}</h2>${ic('cash',22)}</div><strong>${money(amount??0)}</strong><p>${info}</p>
 ${pair(lab?'Simulated stake':'Order due',money(r.amount_due??(lab?r.amount:null)))}${pair(lab?'Outcome':'Order status',human(lab?r.outcome_status:r.order_status)||'Unavailable')}${pair('Original external action',r.execution_performed?'Performed':r.execution_performed===false?'None':'Unknown')}</article>
 <article class="policy">${chart}</article>
 <article class="steps"><div class="barhead"><h2>Recovery timeline</h2><button id="payment">Payment ${ic('arrow',14)}</button></div>
 ${event('Diagnosis',r.predicted_cause?human(r.predicted_cause)+' · '+pct(r.confidence):human(r.diagnosis_status)||'Pending',blocked?'amber':'')}
 ${event('Original decision',label(chosen),'')}
 ${auto?event('Automatic Test decision',human(auto.status),reviewed?'amber':'')+event('Automatic action',reviewed?'No checkout issued':label(auto.selected_action),''):event('Execution',executed||'Pending',r.execution_status==='BLOCKED'?'amber':'')+event('Outcome',human(r.outcome_status)||'Not recorded',r.outcome_status?.endsWith('SUCCESS')?'teal':'')}
 ${auto?.reason?'<p class="note">'+esc(auto.reason)+'</p>':''}
 ${receipt?event('Verified Test receipt',human(receipt.automatic_action||'MANUAL_RECOVERY')+' · '+money(amount),'teal'):''}
 ${paid?event('Current order',label('STOP_RETRY')+' · '+money(r.amount_due),'teal'):''}</article></div>
 <article class="review"><div><h2>Decision details</h2><p>${esc(method||'No method recorded')}${r.decision_ms!=null?' · '+ms(r.decision_ms):''}</p></div><div class="go"><button id="eligible">${ic('target',16)} Eligibility</button><button id="controls">${ic('layers',16)} Execution checks</button></div></article>`
 $('#payment').onclick=()=>detail(r)
 if(source==='test' && (paid||receipt)){
   const manualButton=$('#authorize-test-recovery')
   if(manualButton)manualButton.disabled=true
 }
 if(source==='test' && r.payment_id && !receipt && !reviewed){
   const box=document.createElement('article')
   box.className='review'
   const note=document.createElement('div')
   note.setAttribute('role','status')
   note.textContent='Checking automatic Test decision…'
   box.append(note)
   $('#view').prepend(box)
   const pid=r.payment_id
   async function call(path,data){
     const headers={'Content-Type':'application/json'}
     if(window.Clerk?.session)headers.Authorization='Bearer '+await window.Clerk.session.getToken()
     const res=await fetch('/workspace/automatic-recovery/'+path,{credentials:'same-origin',cache:'no-store',headers,method:data?'POST':'GET',body:data?JSON.stringify(data):undefined})
     const value=await res.json()
     if(!res.ok)throw Error(typeof value.detail==='string'?value.detail:'Check linked Test owner access.')
     return value
   }
   async function sdk(){
     if(window.Razorpay)return
     await new Promise((resolve,reject)=>{
       const s=document.createElement('script')
       s.src='https://checkout.razorpay.com/v1/checkout.js'
       s.onload=resolve;s.onerror=()=>reject(Error('Checkout failed to load.'))
       document.head.appendChild(s)
     })
   }
   call('case/'+encodeURIComponent(pid)).then(({recovery:a})=>{
     if(!box.isConnected)return
     if(!a){
       if(receipt){box.remove();return}
       note.textContent='No automatic case yet. Refresh to check the decision.'
       box.dataset.waiting='true'
       return
     }
     if(['PENDING','PROCESSING','SCHEDULED'].includes(a.status))box.dataset.waiting='true'
     if(a.status==='AWAITING_CUSTOMER'&&!paid){
       $('.decisionBox h2').textContent=human(a.selected_action)
       $('.decisionBox .cap span').textContent='Awaiting customer'
       $('.decisionBox p').textContent='Only a customer can complete this Test checkout.'
       $('.steps h2').textContent='Original decision history'
     }
     if(a.status==='MANUAL_REVIEW' && a.reason){
       note.textContent=a.reason
       return
     }
     const why=a.status==='MANUAL_REVIEW' && a.confidence!=null && Number(a.confidence)<0.8?
       ' · Below 80% at decision time':a.status==='VERIFIED'?' · '+money(a.recovered_amount_paise)+' · Test reward '+a.reward:''
     note.textContent='Automatic Test · '+human(a.selected_action)+' · '+human(a.status)+why
     if(a.status!=='AWAITING_CUSTOMER')return
     const recheck=document.createElement('button')
     recheck.dataset.receipt=pid
     recheck.textContent='Recheck receipt'
     recheck.className=paid?'primary':'light'
     box.append(recheck)
     recheck.onclick=async()=>{
       recheck.disabled=true
       note.textContent='Checking the existing Test receipt…'
       try{
         const result=await call('reconcile',{original_payment_id:pid})
         if(result.status!=='VERIFIED')throw Error('Receipt pending.')
         location.reload()
       }catch(err){
         note.textContent=err.message+' If you have paid, do not pay again.'
         recheck.disabled=false
       }
     }
     const manualButton=$('#authorize-test-recovery')
     if(manualButton)manualButton.disabled=true
     if(paid){note.textContent+=' · Order paid. Check attribution without another payment.';return}
     const button=document.createElement('button')
     button.className='primary'
     button.textContent='Open Test checkout'
     box.append(button)
     const prompt=a.selected_action==='REQUEST_ALTERNATIVE_METHOD'?'Choose a different payment method.':'Reauthenticate using the same payment method.'
     note.textContent+=' · '+prompt
     button.onclick=async()=>{
       if(!confirm('Razorpay Test only. '+prompt+' Continue?'))return
       button.disabled=true;recheck.disabled=true
       try{
         await sdk()
         const opts=await call('checkout',{original_payment_id:pid,confirm:true})
         if(!box.isConnected||!opts.key?.startsWith('rzp_test_'))throw Error('Refresh the selected Test case.')
         let submitted=false
         const checkout=new window.Razorpay({...opts,name:'PayRevive Test',description:prompt,retry:{enabled:false},
           modal:{ondismiss:()=>{recheck.disabled=false;if(!submitted)note.textContent='Checkout closed. Check the order status before proceeding.'}},
           handler:async response=>{
             submitted=true
             button.hidden=true
             async function verify(){
               note.textContent='Checking the receipt…'
               try{
                 const value=await call('verify-checkout',{...response,original_payment_id:pid})
                 if(value.status!=='VERIFIED')throw Error('Verification pending.')
                 note.textContent='Verified in Test. Refreshing…'
                 location.reload()
               }catch(err){
                 note.textContent='Do not pay again. '+err.message
                 recheck.disabled=false
               }
             }
             await verify()
           }})
         checkout.open()
       }catch(err){note.textContent=err.message;button.disabled=false;recheck.disabled=false}
     }
   }).catch(err=>{note.textContent='Automatic Test case unavailable. '+err.message})
 }
 document.querySelectorAll('[data-attempt]').forEach(b=>b.onclick=()=>detail(peers[b.dataset.attempt]))
 const show=(title,body)=>{$('#details').innerHTML='<h2>'+esc(title)+'</h2>'+body;$('dialog').showModal()}
 $('#eligible').onclick=()=>show('Decision eligibility',facts({Method:method,'Recorded action':label(chosen),'Current action':label(action),'Estimated cause':human(r.predicted_cause),'Diagnosis confidence':pct(r.confidence),Recorded:r.decided_at?stamp(r.decided_at):null})+more('Eligibility evidence',r.eligibility)+more('Model context',r.policy_context)+more('Decision evidence',r.prior_decision_evidence||r.decision_evidence)+(paid?'<p>Original eligibility is historical. No retry is due.</p>':''))
 $('#controls').onclick=()=>show('Execution checks',facts({'Execution status':executed,Authorized:r.execution_authorized??'Not recorded',Performed:r.execution_performed??'Not recorded','Outcome verified':r.outcome_verified??'Not recorded','Attribution verified':r.attribution_verified??'Not recorded','Verified recovery':money(r.verified_paise??0)})+more('Restrictions',r.execution_reasons)+'<p>'+esc(lab?'This batch simulates actions without contacting customers or moving money.':reason)+'</p>')
 if(!scores.length)return
 function render(){
  const key=$('#measure').value
  $('#explanation').textContent=key==='posterior_mean'?'Mean of each action’s probability distribution before this decision.':'The policy draws one score per eligible action. These scores are not guaranteed success rates.'
  $('#actions').innerHTML=scores.map((s,i)=>`<button class="choice ${s.action===chosen?'winner':''}" data-score="${i}"><span>${esc(label(s.action))}${s.action===chosen?'<em>Selected</em>':''}</span><strong>${pct(s[key])}</strong><i><b style="width:${Math.max(0,Math.min(100,100*s[key]))}%"></b></i></button>`).join('')
  document.querySelectorAll('[data-score]').forEach(b=>b.onclick=()=>{
   const s=scores[b.dataset.score]
   show(label(s.action),facts({'Sampled score':pct(s.sampled_probability),'Posterior mean':pct(s.posterior_mean),Alpha:s.alpha,Beta:s.beta,Observations:s.observations,'Mean observed cost':s.mean_observed_cost})+'<p>Alpha and beta include the starting values. Zero observations means the policy was exploring this action.</p>')
  })
 }
 $('#measure').onchange=render;render()
}
