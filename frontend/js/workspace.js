import {installVerifiedTestRecovery} from './verified-test-recovery.js'
import {aggregate,csv} from './metrics.js'
const $=s=>document.querySelector(s)
const page=document.body.dataset.page, view=$('#view'), tools=$('#tools')
const params=new URLSearchParams(location.search)
const names={overview:'Overview',live:'Live Payments',payments:'Payments',insights:'AI Insights',recovery:'Recovery',outcomes:'Outcomes',reports:'Reports',playground:'Playground',settings:'Settings'}
const labels={stored:'Stored archive',test:'Razorpay Test',synthetic:'Synthetic lab',live:'Razorpay Live'}
const esc=x=>String(x??'—').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;').replaceAll("'",'&#39;')
const money=x=>x==null?'—':(x/100).toLocaleString('en-IN',{style:'currency',currency:'INR',minimumFractionDigits:0})
const pct=x=>x==null?'Unavailable':(100*x).toFixed(1)+'%'
const ms=x=>x==null?'—':x.toFixed(2)+' ms'
const note=x=>$('#notice').textContent=x
const options=(o,selected)=>Object.entries(o).map(([k,v])=>'<option value="'+esc(k)+'" '+(k===selected?'selected':'')+'>'+esc(v)+'</option>').join('')
const compact=id=>id.length>19?id.slice(0,9)+'…'+id.slice(-7):id
const human=v=>typeof v==='string'?v.replaceAll('_',' ').toLowerCase().replace(/^./,c=>c.toUpperCase()).replace(/\bupi\b/ig,'UPI'):v
const readable=x=>typeof x==='boolean'?(x?'Yes':'No'):typeof x==='string'&&/^[A-Z_]{4,}$/.test(x)?x[0]+x.slice(1).toLowerCase().replaceAll('_',' '):x
const state=r=>readable(r.diagnosis_status)||({pending:'Queued',publishing:'Sending',published:'Sent to worker',running:'Processing',failed:'Processing failed',retrying:'Retry queued',succeeded:'Task finished without diagnosis'}[r.processing]||'No diagnosis recorded')
const facts=o=>'<dl>'+Object.entries(o).filter(([,v])=>v!==undefined && v!==null && v!=='—').map(([k,v])=>'<dt>'+esc(k)+'</dt><dd>'+esc(Array.isArray(v)?v.map(readable).join(', ')||'—':readable(v))+'</dd>').join('')+'</dl>'
const fieldNames={
amount_rupees:'Payment amount (INR)',
bank_history_count_1h:'Bank history count · last hour',
method_history_count_1h:'Method history count · last hour',
customer_history_count_30d:'Customer history count · last 30 days',
customer_history_count_7d:'Customer history count · last 7 days',
bank_history_available:'Bank history available',
method_history_available:'Method history available',
customer_history_available_30d:'Customer history available · 30 days',
customer_history_available_7d:'Customer history available · 7 days',
amount_bucket:'Payment amount range',hour_of_day:'Hour of payment',day_of_week:'Day of the week',bank_success_rate_1h:'Bank success rate · last hour',bank_failure_count_1h:'Bank failures · last hour',method_success_rate_1h:'Method success rate · last hour',customer_success_rate_30d:'Customer success rate · last 30 days',customer_failure_count_7d:'Customer failures · last 7 days',is_month_end:'Month end',is_maintenance_window:'Maintenance window',is_compatible:'Ready for the model',block_reasons:'Why processing stopped'}
const fieldName=k=>fieldNames[k]||k.replaceAll('_',' ').replace(/^./,c=>c.toUpperCase())
function evidence(value,key=''){
  if(value==null||value==='')return '<span class="unavailable">Unavailable</span>'
  if(typeof value!=='object'){
    if(key==='hour_of_day'&&Number.isInteger(value))return (value%12||12)+(value<12?' am':' pm')
    if(key==='day_of_week')return 'Dataset weekday '+esc(value)
    if(typeof value==='number'&&!Number.isInteger(value)&&!key.includes('success_rate'))return esc(Number(value.toPrecision(5)))
    if(key.includes('success_rate')&&typeof value==='number')return pct(value)
    return esc(typeof value==='string'&&Object.hasOwn(fieldNames,value)?fieldName(value):readable(value))
  }
  if(!Object.keys(value).length)return 'None'
  if(Array.isArray(value))return '<ul>'+value.map(v=>'<li>'+evidence(v)+'</li>').join('')+'</ul>'
  return '<dl class="evidence">'+Object.entries(value).map(([k,v])=>'<dt>'+esc(fieldName(k))+'</dt><dd>'+evidence(v,k)+'</dd>').join('')+'</dl>'
}
const more=(title,o)=>o && Object.keys(o).length?'<details><summary>'+esc(title)+'</summary>'+evidence(o)+'</details>':''
const cards=o=>'<div class="cards">'+Object.entries(o).map(([k,v])=>'<article>'+esc(k)+'<b>'+esc(v)+'</b></article>').join('')+'</div>'
const badge=s=>'<span class="badge '+(/failed|blocked|stop|disconnected/i.test(s)?'warn':'')+'">'+esc(s)+'</span>'
const empty=text=>'<article><h2>'+esc(text)+'</h2><p>Change the filters or source, or open the <a href="playground.html">Playground</a> to run a separate experiment.</p></article>'
let me,source,clerk,rows=[],generation=0
let selectedPayment=params.get('id')||''
let casePolling=false
const stamp=t=>t?new Date(t).toLocaleString('en-IN',{timeZone:me.zone,dateStyle:'medium',timeStyle:'medium'}):'—'
const day=t=>new Date(t).toLocaleDateString('sv-SE',{timeZone:me.zone})
let batch=params.get('batch')||''
const url=(name,id)=>name+'.html?source='+(me.sources.includes(source)?source:me.source)+(source==='synthetic'&&batch?'&batch='+encodeURIComponent(batch):'')+(id?'&id='+encodeURIComponent(id):'')
function attempt(fn){return async event=>{try{note('');await fn(event)}catch(e){note(e.message)}}}
async function api(path,data,method=data?'POST':'GET'){
  const headers={'Content-Type':'application/json'}
  if(clerk?.session)headers.Authorization='Bearer '+await clerk.session.getToken()
  const response=await fetch('/workspace/'+path,{headers,method,body:data?JSON.stringify(data):undefined})
  if(response.status===401 && names[page]){
    if(clerk?.session){view.innerHTML='<button id="endSession">Sign out and try again</button>';$('#endSession').onclick=()=>clerk.signOut({redirectUrl:location.origin+'/signin.html'});throw Error('Session verification failed. Check the workspace origin and Clerk issuer, then reopen Sign In.')}
    location.replace('signin.html')
  }
  const body=await response.json().catch(()=>({}))
  if(!response.ok)throw Error(typeof body.detail==='string'?body.detail:body.detail?.[0]?.msg||body.message||'Request failed ('+response.status+'). Check the server log.')
  return body
}
function script(src,key){
  return new Promise((resolve,reject)=>{
    const s=document.createElement('script')
    s.src=src
    if(key){s.crossOrigin='anonymous';s.dataset.clerkPublishableKey=key}
    s.onload=resolve;s.onerror=()=>reject(Error('Could not load '+new URL(src).hostname))
    document.head.append(s)
  })
}
async function login(){
  document.body.classList.add('auth')
  const up=page==='signup'
  if(clerk){
    if(clerk.session)return location.replace('overview.html')
    const opts={appearance:{variables:{colorPrimary:'#635BFF',colorText:'#18264a',fontFamily:'Inter, system-ui, sans-serif',borderRadius:'10px'}},routing:'hash',signInUrl:location.origin+'/signin.html',signUpUrl:location.origin+'/signup.html',forceRedirectUrl:location.origin+(up?'/settings.html?profile=new':'/overview.html')}
    clerk[up?'mountSignUp':'mountSignIn'](view,opts)
    return
  }
  view.innerHTML='<article><h2>'+(up?'Create your account':'Welcome back')+'</h2><p>'+ (up?'Sign up with your email to open your workspace.':'Sign in to your PayRevive workspace.')+'</p><form>'+(up?'<label>Username<input id="username" required autocomplete="nickname" maxlength="60"></label>':'')+'<label>Email<input type="email" required autocomplete="username" maxlength="200"></label><label>Password<input type="password" autocomplete="'+(up?'new':'current')+'-password" minlength="12" maxlength="256" placeholder="At least 12 characters" required></label><button class="primary">'+(up?'Create account':'Sign in')+'</button></form><p><a href="'+(up?'signin':'signup')+'.html">'+(up?'Already registered? Sign in':'Create an account')+'</a></p></article>'
  const password=$('input[type=password]')
  password.insertAdjacentHTML('afterend','<button type="button" id="show">Show password</button>')
  $('#show').onclick=()=>{password.type=password.type==='password'?'text':'password';$('#show').textContent=password.type==='password'?'Show password':'Hide password'}
  $('form').onsubmit=attempt(async e=>{
    e.preventDefault()
    await api(page,{email:$('input[type=email]').value,username:$('#username')?.value.trim(),password:password.value})
    location.replace('overview.html')
  })
}
const allowed=()=>Object.fromEntries(me.sources.map(k=>[k,labels[k]]))
function settings(){
  const connection=mode=>{
    const test=mode==='test',when=me.connections[mode],hook=me.webhooks?.[mode]
    return `<article id="${mode}"><small>${test?'Sandbox':'Read-only monitoring'}</small>
      <h2>${test?'Razorpay Test':'Razorpay Live'}</h2>
      ${badge(when?'Connected':'Disconnected')} ${esc(me.key_ends?.[mode]||'')}${me.sync?.[mode]?'<p>Last payment sync '+stamp(me.sync[mode]*1000)+'</p>':''}
      <p>${when?'Last key check '+stamp(when*1000):test?'Use test keys to create sandbox orders and review payment attempts.':'Use live keys for payment and order lookups. This monitor makes no payment changes.'}</p>
      ${when?`<div class="row"><a href="live.html?source=${mode}">Open monitor →</a><button data-action="check">Check connection</button><button data-action="remove">Disconnect</button></div>`:''}
      <details><summary>${when?'Replace credentials':'Connect account'}</summary>
      ${test&&me.archive?'<p><button data-action="server">Use server Test credentials</button></p><p>This option links your existing development database and workers.</p>':''}
      <form autocomplete="off"><label>Key ID<input required placeholder="rzp_${mode}_…" maxlength="90" autocomplete="off"></label>
      <label>Key secret<input required type="password" autocomplete="new-password" maxlength="256"></label>
      <button class="primary">Verify and save</button></form></details>
      ${when?`<details><summary>Payment notifications</summary>
        <p>For immediate updates, configure the matching gateway account to send failed, authorized and captured payment events. Expose only the event path through a trusted HTTPS relay.</p>
        ${hook?facts({'Event path':hook.path,'Last notification':hook.received?stamp(hook.received*1000):'None received'}):'<p>Using periodic refresh only.</p>'}
        <button type="button" data-action="webhook">${hook?'Replace event path and secret':'Create event path and secret'}</button>
        <div class="hook-result"></div></details>`:''}
      <p role="status"></p></article>`
  }
  view.innerHTML=`<div class="grid">
    <article><h2>Preferences</h2><form id="prefs"><label>Username<input id="name" maxlength="60" value="${esc(me.name)}"></label>
    <label>Time zone<select id="zone">${options({'Asia/Kolkata':'India · IST',UTC:'UTC'},me.zone)}</select></label>
    <label>Default source<select id="default">${options(allowed(),me.source)}</select></label>
    <button class="primary">Save changes</button></form></article>
    <article><h2>Account</h2>${facts({Account:me.account,Role:me.owner?'Owner':'Member',Authentication:clerk?'Clerk':'Local','Synthetic lab':'Ready'})}
    ${clerk?'<button id="account">Manage account and sessions</button>'+facts({'Email':clerk.user.primaryEmailAddress?.emailAddress,'Verification':clerk.user.primaryEmailAddress?.verification?.status}):''}
    ${facts({'Model dependencies':me.model_packages?'Present · verify in Playground':'Check Python 3.13 and ML packages'})}
    <a href="playground.html">Open Synthetic lab →</a>
    ${me.archive?'<p><a href="payments.html?source=stored">View stored payment archive →</a></p>':''}</article></div>
    <h2 class="conn">Payment connections</h2>
    <p>Test and Live use separate keys. Keep your secrets private.</p>
    <div class="grid">${connection('test')}${connection('live')}</div>`
  if(['#live','#test'].includes(location.hash))$(location.hash+' details').open=true
  if(clerk)$('#account').onclick=()=>clerk.openUserProfile()
  if(me.events?.length)view.insertAdjacentHTML('beforeend','<article><h2>Recent settings activity</h2>'+me.events.map(x=>'<p>'+esc(human(x.event))+' · '+stamp(x.created*1000)+'</p>').join('')+'</article>')
  $('#prefs').onsubmit=attempt(async e=>{
    e.preventDefault()
    await api('preferences',{name:$('#name').value,zone:$('#zone').value,source:$('#default').value},'PUT')
    location.replace('settings.html?saved=1')
  })
  for(const mode of ['test','live']){
    const card=$('#'+mode),form=card.querySelector('form'),status=card.querySelector('[role=status]')
    async function change(action){
      if(action==='webhook'){
        if(me.webhooks?.[mode]&&!confirm('Replace the previous notification settings? The old event path will stop working.'))return
        const target=card.querySelector('.hook-result')
        const button=card.querySelector('[data-action=webhook]')
        button.disabled=true
        try{
          const hook=await api('connections/'+mode+'/webhook',{})
          target.innerHTML='<p>Copy these into your gateway setup now. The secret appears once. Keep it out of screenshots.</p>'+facts({'Event path':hook.path,'Webhook secret':hook.secret})+'<button type="button">Hide secret and refresh</button>'
          target.querySelector('button').onclick=()=>location.reload()
        }catch(e){status.textContent=e.message;button.disabled=false}
        return
      }
      if(action==='remove'&&!confirm('Disconnect this account and remove the saved credentials?'))return
      const method={remove:'DELETE',check:'POST',save:'PUT',server:'PUT'}[action]
      const payload=action==='save'?{key:form.elements[0].value,secret:form.elements[1].value}:action==='server'?{use_server:true}:undefined
      form.reset()
      status.textContent='Updating connection…'
      card.querySelectorAll('button').forEach(b=>b.disabled=true)
      try{
        await api('connections/'+mode+(action==='check'?'/check':''),payload,method)
        location.replace('settings.html?updated='+mode+'#'+mode)
      }catch(e){
        status.textContent=e.message
        card.querySelectorAll('button').forEach(b=>b.disabled=false)
      }
    }
    form.onsubmit=e=>{e.preventDefault();change('save')}
    card.querySelectorAll('[data-action]').forEach(b=>b.onclick=()=>change(b.dataset.action))
  }
  if(params.has('saved'))note('Preferences saved.')
  if(params.has('updated'))note('Connection settings updated.')
}
function links(r){
  return '<div class="row">'+['insights','recovery','outcomes'].map(k=>'<a href="'+url(k,r.payment_id)+'">'+names[k]+' →</a>').join('')+'</div>'
}
function timeline(r){
  const events=[[r.created_at,'Payment',r.status],[r.original_predicted_at||r.predicted_at,'Diagnosis',r.original_diagnosis||r.diagnosis_status],[r.original_diagnosis?r.predicted_at:null,'Read-only review',r.diagnosis_status],[r.decided_at,'Decision',r.selected_action],[r.executed_at,'Execution',r.execution_status],[r.observed_at,'Outcome',r.outcome_status],[r.calculated_at,'Feedback',r.feedback_status]]
  return '<h3>Payment timeline</h3>'+events.filter(e=>e[0]).sort((a,b)=>Date.parse(a[0])-Date.parse(b[0])).map(([t,k,s])=>'<p class="event"><strong>'+k+' · '+esc(readable(k==='Decision'?r.prior_action||s:s))+'</strong><br>'+stamp(t)+'</p>').join('')
}
function detail(r){
  $('#details').innerHTML='<h2>Transaction details</h2>'+facts({'Payment ID':r.payment_id,'Order ID':r.order_id,Amount:money(r.amount),Status:r.status,Captured:r.captured,Method:r.method,Code:r.error_code,Reason:r.error_reason,Source:r.error_source,Step:r.error_step,Description:r.error_description,Created:stamp(r.created_at),'Order status':r.order_status,'Order due':money(r.amount_due)})+timeline(r)+(r.status==='failed'?links(r):'')
  $('#details').insertAdjacentHTML('beforeend','<div class="row"><button id="copy">Copy payment ID</button><button id="trace" data-id="'+esc(r.payment_id)+'">Ask about this payment</button></div>')
  $('#copy').onclick=attempt(async()=>{await navigator.clipboard.writeText(r.payment_id);$('#copy').textContent='Copied'})
  $('dialog').showModal()
}
let tableOffset=0
function table(list,offset=0){
  tableOffset=offset
  const target=$('#ledger')
  if(!list.length){target.innerHTML=empty('No matching payments');return}
  const visible=list.slice(offset,offset+12)
  target.innerHTML='<article><h2>Payment activity</h2><div class="scroll"><table><thead><tr><th>Payment ID</th><th>Time</th><th>Amount</th><th>Method</th><th>Status</th><th>Reason</th><th>Action</th></tr></thead><tbody>'+visible.map((r,i)=>'<tr><td><button data-index="'+i+'">'+esc(compact(r.payment_id))+'</button></td><td>'+stamp(r.created_at)+'</td><td>'+money(r.amount)+'</td><td>'+esc(r.method)+'</td><td>'+badge(r.status)+'</td><td>'+esc(human(r.error_reason))+'</td><td>'+esc(readable(r.selected_action))+'</td></tr>').join('')+'</tbody></table></div><p>'+(offset+1)+'–'+(offset+visible.length)+' of '+list.length+'</p><button id="prev" '+(!offset?'disabled':'')+'>Previous</button> <button id="next" '+(offset+12>=list.length?'disabled':'')+'>Next</button></article>'
  target.querySelectorAll("tbody td").forEach((cell,i)=>cell.dataset.label=["Payment","Time","Amount","Method","Status","Reason","Action"][i%7])
  target.querySelectorAll('[data-index]').forEach(b=>b.onclick=()=>detail(visible[b.dataset.index]))
  for(let i=Math.max(0,offset/12-2);i<Math.min(Math.ceil(list.length/12),offset/12+3);i++){
    const b=document.createElement('button');b.textContent=i+1;b.disabled=i===offset/12;b.onclick=()=>table(list,i*12);$('#next').before(b)
  }
  $('#prev').onclick=()=>table(list,offset-12)
  $('#next').onclick=()=>table(list,offset+12)
}
function summary(list){
  const a=aggregate(list)
  return cards({'Failed value':money(a.value),'Captured value':money(a.captured),'Verified recovered':money(a.verified),'Failed attempts':a.failed+' / '+a.count,'Prediction coverage':pct(a.coverage),'Avg confidence':pct(a.confidence),'Avg decision time':ms(a.latency),[source==='synthetic'?'Simulated recovery':'Outstanding by order']:money(source==='synthetic'?a.simulated:a.outstanding),'Failures with prediction':a.predicted,'Blocked diagnoses':list.filter(r=>r.diagnosis_status==='BLOCKED').length})+'<article class="rates">'+facts({'Failure rate':pct(a.count?a.failed/a.count:null),'Captured rate':pct(a.count?list.filter(r=>r.captured).length/a.count:null),[source==='synthetic'?'Simulated recovery by value':'Verified recovery by value']:pct(a.value?(source==='synthetic'?a.simulated:a.verified)/a.value:null)})+'<p>Coverage counts failures with a prediction. Only attributed recoveries count as verified revenue.</p></article>'
}
function report(list){
  if(!list.length)return empty('No payments in this period')
  const groups={},reasons=Object.create(null),methods=Object.create(null)
  for(const r of list){
    methods[r.method||'Other']=(methods[r.method||'Other']||0)+1
    ;(groups[day(r.created_at)]??=[]).push(r)
    if(r.status==='failed'){const reason=r.error_reason||'Unspecified';reasons[reason]=(reasons[reason]||0)+1}
  }
  const days=Object.keys(groups).sort().map(d=>[d,aggregate(groups[d])])
  const metric=source==='synthetic'?'simulated':'verified'
  const max=Math.max(1,...days.map(([,a])=>Math.max(a.value,a[metric])))
  const bars=days.map(([d,a])=>'<div class="bar loss">'+d+'<meter min="0" max="'+max+'" value="'+a.value+'"></meter>'+money(a.value)+'</div><div class="bar">'+(metric==='simulated'?'Simulated':'Verified')+'<meter min="0" max="'+max+'" value="'+a[metric]+'"></meter>'+money(a[metric])+'</div>').join('')
  return summary(list)+breakdown(list)+'<div class="grid"><article><h2>Daily failures and recoveries</h2>'+bars+'</article><article><h2>Failure reasons</h2>'+facts(Object.fromEntries(Object.entries(reasons).sort((a,b)=>b[1]-a[1]).map(([k,v])=>[human(k),v])))+'<h3>Payment methods</h3>'+facts(methods)+(source==='synthetic'?'':'<h3>Orders in this selection</h3><p>Current balance counted once per linked order. Dates use the payment time.</p>')+facts(Object.fromEntries([...aggregate(list).orders].map(([k,v])=>[k,money(v)])))+'</article></div>'
}
function listing(){
  const reporting=page==='reports'
  const values=k=>Object.fromEntries(rows.map(r=>r[k]).filter(Boolean).map(v=>[v,v]))
  view.innerHTML='<article><form class="filters"><label>Payment or order<input id="query" type="search" placeholder="Search ID"></label><label>From<input id="from" type="date"></label><label>Through<input id="to" type="date"></label><label>Method<select id="method">'+options({'':'All methods',...values('method')})+'</select></label><label>Status<select id="status">'+options({'':'All payments',...values('status')})+'</select></label><button type="reset">Clear</button>'+(reporting?'<button type="button" class="primary" id="export">Export CSV</button>':'')+'</form></article><div id="results"></div><div id="ledger"></div>'
  function update(){
    const q=$('#query').value.trim().toLowerCase(),start=$('#from').value,end=$('#to').value
    if(start&&end&&start>end){note('Choose an end date on or after the start date.');$('#ledger').innerHTML='';$('#results').innerHTML='';if(reporting)$('#export').disabled=true;return}
    note('')
    const list=rows.filter(r=>(r.payment_id+' '+(r.order_id||'')).toLowerCase().includes(q)&&(!start||day(r.created_at)>=start)&&(!end||day(r.created_at)<=end)&&['method','status'].every(k=>!$('#'+k).value||r[k]===$('#'+k).value))
    if(reporting){
      $('#results').innerHTML=report(list)
      $('#export').disabled=!list.length
      $('#export').onclick=()=>{
        const a=document.createElement('a')
        a.href=URL.createObjectURL(new Blob([csv(list)],{type:'text/csv'}))
        a.download='payrevive-'+source+'.csv';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)
      }
    }else table(list)
  }
  $('form').oninput=update;$('form').onreset=()=>setTimeout(update);$('form').onsubmit=e=>e.preventDefault()
  update()
}
async function investigate(){
  const failed=rows.filter(r=>r.status==='failed')
  if(!failed.length){view.innerHTML=empty('No failed payments here');return}
  const requested=selectedPayment||params.get('id')
  const r=requested?failed.find(x=>x.payment_id===requested):failed[0]
  if(!r){view.innerHTML=empty('This payment is unavailable in this source');return}
  selectedPayment=r.payment_id
  $('#case')?.parentElement.remove()
  tools.insertAdjacentHTML('beforeend','<label>Failed payment<select id="case">'+options(Object.fromEntries(failed.map(x=>[x.payment_id,compact(x.payment_id)+' · '+state(x)])),r.payment_id)+'</select></label>')
  $('#case').onchange=e=>location.assign(url(page,e.target.value))
  const manual=$('#test-recovery-payment')
  if(manual)manual.value=r.payment_id
  if(page==='insights'){
    const {insights}=await import('./insights.js')
    insights({r,source,esc,fieldName,human,evidence,state,money,stamp,url,detail,preview,more,ms})
    if(r.archived&&me.archive&&['stored','test'].includes(source)){
      view.insertAdjacentHTML('beforeend','<details class="extra"><summary>Review additional evidence</summary><p>Requires a validated server file. The original decision stays unchanged.</p><button id="recheck">Run read-only diagnosis</button><div id="fresh" role="status"></div></details>')
      if(!r.prediction_id && !r.processing){
        $('#fresh').insertAdjacentHTML('afterend','<p><button id="backfill">Queue missing diagnosis</button></p><p>Processes this archived failure through the development workers once. No gateway retry.</p>')
        $('#backfill').onclick=attempt(async()=>{
          $('#backfill').disabled=true
          const job=await api('backfill?payment_id='+encodeURIComponent(r.payment_id),{})
          $('#fresh').textContent='Diagnosis task · '+job.status+'. Refresh after the worker finishes.'
        })
      }
      $('#recheck').onclick=attempt(async()=>{
        const target=$('#fresh')
        target.textContent='Checking…'
        try{
          const result=await api('recheck?source='+source+'&payment_id='+encodeURIComponent(r.payment_id),{})
          target.innerHTML=facts({Status:result.diagnosis_status,Cause:result.diagnosis?.predicted_cause,Confidence:pct(result.diagnosis?.confidence),Reasons:result.block_reasons})+more('Diagnosis details',result)
        }catch(e){target.textContent=e.message}
      })
    }
  }else if(page==='recovery'){
    const {recovery}=await import('./recovery.js')
    recovery({r,rows,source,esc,human,money,pct,stamp,url,detail,more,ms,facts})
  }else{
    const {outcomes}=await import('./pages.js')
    outcomes({r,rows,source,esc,human,money,stamp,detail,url,facts,feedbackPanel,timeline,more})
  }
}
async function playground(){
  view.innerHTML='<div class="grid"><article><small>Synthetic lab</small><h2>Run the trained model</h2><p>Test recovery decisions on held-out examples. The stake sets the simulated value.</p><form id="batch"><label>Batch size<select id="size">'+options({1:'1 failure',10:'10 failures',100:'100 failures',500:'500 failures'})+'</select></label><label>Recovery stake (₹)<input type="number" required id="stake" min="1" max="100000" value="1000"></label><label>Sampling seed<input type="number" required id="seed" min="1" max="999999" value="42"></label><button class="primary">Run simulation</button></form><p id="progress" role="status"></p></article><article><small>Gateway sandbox</small><h2>Razorpay Test</h2><p>Open a test checkout and inspect the resulting payment in your monitor.</p>'+(me.sources.includes('test')?'<form id="checkout"><label>Test amount (₹)<input id="charge" required type="number" min="1" max="100000" step="0.01" value="500"></label><button>Open test checkout</button></form><p id="result"></p>':'<p><a href="settings.html#test">Connect Razorpay Test in Settings →</a></p>')+'</article></div><div id="recent"></div>'
  const {labResult}=await import('./pages.js')
  const runButton=$('#batch button')
  $('#size').value='100'
  $('#tools').innerHTML='<a class="light" href="overview.html?source=synthetic">Open overview →</a>'
  async function poll(){
    const r=await api('runs')
    runButton.disabled=r.state==='running'
    $('#progress').textContent=r.state?r.state+' · '+r.completed+' / '+r.requested+' '+(r.error||''):''
    if(r.state==='running')$('#progress').insertAdjacentHTML('beforeend','<progress value="'+Number(r.completed)+'" max="'+Number(r.requested)+'"></progress>')
    if(r.state==='running')setTimeout(attempt(poll),2000)
    if(r.state==='complete'){
      batch=r.id
      const sample=(await api('ledger?source=synthetic')).items.filter(x=>x.batch_id===batch)
      labResult({sample,money,esc,pct,human})
    }
    if(r.state==='complete')$('#progress').insertAdjacentHTML('beforeend','<a href="overview.html?source=synthetic&batch='+encodeURIComponent(r.id)+'">View this batch →</a>')
  }
  $('#batch').onsubmit=attempt(async e=>{
    e.preventDefault();runButton.disabled=true
    try{await api('runs',{size:+$('#size').value,rupees:+$('#stake').value,seed:+$('#seed').value});await poll()}
    catch(e){runButton.disabled=false;throw e}
  })
  if($('#checkout'))$('#checkout').onsubmit=attempt(async e=>{
    e.preventDefault()
    const button=$('#checkout button');button.disabled=true
    try{
      if(!window.Razorpay)await script('https://checkout.razorpay.com/v1/checkout.js')
      const order=await api('order',{paise:Math.round(Number($('#charge').value)*100)})
      const box=$('#result')
      box.textContent='Test order '+order.order_id
      const done=message=>{box.textContent=message+' ';box.insertAdjacentHTML('beforeend','<a href="payments.html?source=test">View test payments →</a>')}
      const checkout=new window.Razorpay({...order,name:'PayRevive Test',modal:{ondismiss:()=>{button.disabled=false}},
        handler:attempt(async data=>{
          button.disabled=false
          const result=await api('verify',{razorpay_order_id:data.razorpay_order_id,razorpay_payment_id:data.razorpay_payment_id,razorpay_signature:data.razorpay_signature})
          done(result.verified?'Signature verified · '+result.payment_status:'Verification failed')
        })})
      checkout.on('payment.failed',attempt(async()=>{await api('sync',{razorpay_order_id:order.order_id});done('Failed attempt synchronized.')}))
      checkout.open()
    }catch(e){button.disabled=false;throw e}
  })
  await poll()

}
async function load(){
  const id=++generation
  if(!rows.length && !$('#feed'))view.innerHTML='<p>Loading payments…</p>'
  let result
  try{result=await api('ledger?source='+source)}
  catch(e){if($('#syncTime'))$('#syncTime').textContent='Sync failed · showing previous data';else if(!rows.length)view.innerHTML='<article><h2>Payments unavailable</h2><a href="settings.html">Check Settings →</a></article>';throw e}
  if(id!==generation)return
  rows=result.items
  if(source==='test' && ['reports','outcomes','payments','overview','live'].includes(page)){
    rows=rows.map(original=>{
      const receipt=original.verified_test_recovery
      if(!receipt)return original
      const learned=receipt.posterior_updated===true
      return {...original,...receipt,originalDecision:original,prior_action:null,status:original.status,
        selected_action:receipt.automatic_action||'MANUAL_RECOVERY',
        execution_status:'COMPLETED',outcome_status:'VERIFIED',observed_at:receipt.verified_at,
        feedback_status:learned?'Verified Test reward':'Manual recovery',feedback_reasons:[],
        learning_mode:learned?'TEST':'NOT_ELIGIBLE',calculated_at:learned?receipt.verified_at:null,
        alpha_increment:learned?receipt.reward:null,beta_increment:learned?1-receipt.reward:null}
    })
  }
  if(source==='synthetic'&&rows.length){
    const batches=new Map()
    for(const r of rows){
      const b=r.batch_id||r.payment_id.split('-')[0]
      if(!batches.has(b))batches.set(b,{date:stamp(r.created_at),count:0})
      batches.get(b).count++
    }
    $('#batchFilter')?.parentElement.remove()
    tools.insertAdjacentHTML('beforeend','<label>Simulation batch<select id="batchFilter">'+options({'':'All batches',...Object.fromEntries([...batches].map(([k,v])=>[k,page==='overview'?v.date.split(',')[0]+' · '+v.count+' · '+k.slice(0,6):v.date+' · '+v.count+' · '+k.slice(0,6)]))},batch)+'</select></label>')
    $('#batchFilter').onchange=e=>{batch=e.target.value;location.assign(url(page))}
    if(batch)rows=rows.filter(r=>r.batch_id===batch)
  }
  note('')
  if(page==='overview'){
    const picker=$('#batchFilter')
    if(picker){
      picker.setAttribute('aria-label','Simulation batch')
      picker.closest('label').firstChild.remove()
      $('#tools').prepend(picker.closest('label'))
    }
    if(!rows.length){view.innerHTML=empty('No payments in '+labels[source]);return}
    const {overview}=await import('./overview.js')
    return overview({rows,source,esc,money,human,url,detail})
  }
  if(page==='live'){
    const {monitorView}=await import('./live.js')
    return monitorView({rows,source,esc,money,human,detail,stamp,zone:me.zone})
  }
  if(page==='payments'){
    const {historyView}=await import('./payments.js')
    return historyView({rows,source,esc,money,human,day,stamp,zone:me.zone,detail,options})
  }
  if(page==='reports'){
    const {reports}=await import('./pages.js')
    return reports({rows,source,esc,options,human,money,pct,day})
  }
  if(['insights','recovery','outcomes'].includes(page))return investigate()
  view.innerHTML=(page==='live'?'<p>Monitoring · refresh every 15 seconds · last sync '+stamp(Date.now())+'</p>':'')+(rows.length?summary(rows)+'<div id="ledger"></div>':empty('No payments in '+labels[source]))
  if(rows.length)table(rows,page==='live'&&tableOffset<rows.length?tableOffset:0)
}
async function main(){
  const config=await api('config')
  if(config.key){
    await script(config.issuer+'/npm/@clerk/ui@1/dist/ui.browser.js',config.key)
    await script(config.issuer+'/npm/@clerk/clerk-js@6/dist/clerk.browser.js',config.key)
    clerk=window.Clerk
    await clerk.load({signInUrl:location.origin+'/signin.html',signUpUrl:location.origin+'/signup.html',signInForceRedirectUrl:location.origin+'/overview.html',signUpForceRedirectUrl:location.origin+'/overview.html',ui:{ClerkUI:window.__internal_ClerkUICtor}})
  }
  note('')
  if(!names[page]){if(!clerk?.session)sessionStorage.removeItem('payrevive.chat');return login()}
  if(clerk && !clerk.session){sessionStorage.removeItem('payrevive.chat');return location.replace('signin.html')}
  me=await api('me')
  const user=clerk?.user
  const email=user?.primaryEmailAddress?.emailAddress||(!clerk?me.account:'')
  me.name=(me.name?.trim()||user?.username||user?.fullName||email?.split('@')[0]||'Member').slice(0,60)
  const wanted=params.get('source')
  source=page==='live'?(['test','live'].includes(wanted)?wanted:me.sources.includes('live')?'live':me.sources.includes('test')?'test':'live'):['live','test'].includes(wanted)||me.sources.includes(wanted)?wanted:me.source
  $('nav').innerHTML=Object.entries(names).map(([k,n])=>'<a href="'+url(k)+'" '+(k===page?'aria-current="page"':'')+'>'+n+'</a>').join('')
  const icons=['M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z','M2 12h5l3-8 4 16 3-8h5','M2 5h20v14H2z M2 10h20 M6 15h3','M12 2l3 7 7 3-7 3-3 7-3-7-7-3 7-3z','M4 5v6h6 M4 11a8 8 0 1 1 2 7','M4 12l6 6L21 6','M3 20h18 M6 16V9 M12 16V4 M18 16v-5','M8 3h8 M10 3v7L4 20h16l-6-10V3 M8 14h8','M3 7h8m4 0h6M3 17h3m4 0h11M11 5h4v4h-4zM6 15h4v4H6z']
  document.querySelectorAll('nav a').forEach((a,i)=>a.insertAdjacentHTML('afterbegin','<svg aria-hidden="true" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.8" fill="none" stroke-linejoin="round" stroke-linecap="round"><path d="'+icons[i]+'"/></svg>'))
  $('header').innerHTML='<strong>'+esc(me.name||me.account)+'</strong><div class="row"><button id="logout">Sign out</button></div>'
  $('#logout').onclick=attempt(async()=>{
    sessionStorage.removeItem('payrevive.chat')
    if(clerk)return clerk.signOut({redirectUrl:location.origin+'/index.html'})
    await api('logout',{})
    location.replace('index.html')
  })
  $('#close').onclick=()=>$('dialog').close()
  assistant(config)

  const monitor=page==='live'
  const modes=monitor?Object.fromEntries(['test','live'].map(k=>[k,labels[k]])):allowed()
  tools.innerHTML='<label>Source<select id="source">'+options(modes,source)+'</select></label>'
  $('#source').onchange=e=>location.assign(page+'.html?source='+e.target.value)
  {
    const {shell}=await import('./overview.js')
    shell({me,esc,refresh:()=>location.reload()})
    document.documentElement.removeAttribute('data-boot')
  }
  if(['settings','playground'].includes(page)){
    $('.mode').remove()
    $('#refreshOverview').remove()
    if(page==='settings'){
      settings()
      if(params.get('profile')==='new'){
        $('#name').focus()
        $('#name').select()
        note('Choose your PayRevive username and save changes.')
      }
      $('#tools').innerHTML='<button id="signout">Sign out</button>'
      $('#signout').onclick=()=>$('#logout').click()
      return
    }
    return playground()
  }
  if(!me.sources.includes(source)){
    view.innerHTML='<article><h2>Connect '+esc(labels[source])+'</h2><p>Add credentials in Settings to start monitoring this environment.</p><a class="btn" href="settings.html#'+source+'">Open Settings →</a></article>'
    return
  }
  if(['overview','live'].includes(page)&&(source==='test'||source==='live')){
    tools.insertAdjacentHTML('beforeend','<a href="settings.html#'+source+'">Manage connection</a>')
  }
  // Install recovery controls after workspace validation.
  if (
    source === 'test' &&
    me?.owner === true &&
    me?.archive &&
    me?.sources?.includes('test')
  ) {
    installVerifiedTestRecovery(api, page);

  }

  if(monitor){
    $('#refreshOverview').id='refresh'
    tools.prepend($('#tools a'))
    $('#tools a').className='light'

    const refresh=attempt(async()=>{
      if($('#refresh').disabled)return
      $('#refresh').disabled=true
      try{await load()}finally{$('#refresh').disabled=false}
    })
    $('#refresh').onclick=refresh
    setInterval(()=>{if(!document.hidden && !$('dialog').open && !$('#pauseSync')?.matches('[aria-pressed=true]'))refresh()},15000)
    await refresh()
  }else{
    await load()

    if(['insights','recovery','outcomes'].includes(page)
       && ['test','stored'].includes(source)){
      startCasePolling()
    }
  }
}

function startCasePolling(){
  if(casePolling)return
  casePolling=true

  const deadline=Date.now()+180000

  async function poll(){
    if(Date.now()>=deadline){
      casePolling=false
      return
    }

    if(document.querySelector('[data-receipt]')){casePolling=false;return}
    if(document.hidden ||
       document.querySelector('dialog[open]') ||
       view.querySelector('details[open]:focus-within') ||
       view.querySelector('form:focus-within')){
      setTimeout(poll,5000)
      return
    }

    const current=rows.find(
      r=>r.payment_id===selectedPayment
    )

    if(!current ||
       (current.prediction_id &&
        current.decision_id &&
        current.execution_id &&
        current.outcome_id &&
        current.feedback_status && !view.querySelector('[data-waiting]'))){
      casePolling=false
      return
    }

    try{
      await load()
    }catch(error){
      console.warn('Case refresh failed:',error.message)
    }

    setTimeout(poll,5000)
  }

  setTimeout(poll,5000)
}

function assistant(config){
  const panel=document.createElement('dialog')
  panel.id='assistant'
  panel.setAttribute('aria-label','Ask PayRevive')
  panel.innerHTML=`<div class="row"><h2>✦ Ask PayRevive</h2><button id="dismiss" aria-label="Close chat">✕</button></div>
    <p id="scope"></p><div id="conversation" role="log" aria-live="polite"></div>
    <div class="row prompts"></div>
    <form id="ask"><label>Ask about this selection<input required maxlength="450" autocomplete="off" placeholder="Ask a question or paste a payment ID"></label>
    <label class="consent"><input type="checkbox" ${config.groq?'':'disabled'}> ${config.groq?'Use Groq for redacted questions':'Local analysis · Groq key missing'}</label>
    <small>Read only · Keep personal details and secrets out of chat.</small>
    <div class="row"><button class="primary">Send ↗</button><button type="button" id="clearChat">Clear history</button></div></form>`
  document.body.append(panel)
  const button=document.createElement('button')
  button.textContent='✦ Ask PayRevive'
  button.className='primary'
  $('header .row').prepend(button)
  const input=$('#ask input'),box=$('#conversation'),ai=$('#ask input[type=checkbox]')
  const key='payrevive.chat',user=me.account+'|'+(clerk?.session?.id||'local')
  let history=[],context,token
  try{
    const saved=JSON.parse(sessionStorage.getItem(key))
    if(saved?.user===user){history=saved.history;ai.checked=config.groq&&saved.ai}
    else sessionStorage.removeItem(key)
  }catch{}
  function save(){
    history=history.slice(-16)
    try{sessionStorage.setItem(key,JSON.stringify({user,ai:ai.checked,history}))}catch{}
  }
  ai.onchange=save
  function line(text,cls){
    const p=document.createElement('p');p.className=cls;p.textContent=text;box.append(p)
    box.scrollTop=box.scrollHeight
    return p
  }
  function open(id=''){
    if(input.disabled){panel.showModal();return}
    const payment=id||$('#case')?.value||''
    const mode=page==='playground'?'synthetic':page==='settings'||!me.sources.includes(source)?me.source:source
    const filters=payment&&page==='payments'?{}:Object.fromEntries(['from','to','method','status','query'].map(k=>[k,$('#'+k)?.value||'']).filter(x=>x[1]))
    context={page,source:mode,batch:mode==='synthetic'&&page!=='settings'?batch:'',payment,filters}
    token=JSON.stringify({...context,page:null})
    $('#scope').textContent=names[page]+' · '+(page==='settings'?'Account connections':labels[mode]+' · '+(payment||context.batch||'All records')+(Object.keys(filters).length?' · filtered':''))
    box.replaceChildren()
    for(const h of history){line(h.question,'mine');line(h.response,'reply')}
    if(!history.length)line('What would you like to understand about '+names[page]+'?','reply')
    const sets={
      overview:['Summarize performance','Which method has the most failures?','Explain verified recovery'],
      live:['Trace the latest failure','Top three failure reasons','What was captured?'],
      payments:['Trace the latest payment','Total failed value','Compare methods'],
      insights:['Explain confidence and missing inputs','Show SHAP contributions','Trace payment flow'],
      recovery:['Explain eligible actions and Thompson sampling','Why did it fail?','Trace payment flow'],
      outcomes:['Explain reward and alpha/beta updates','Explain verified recovery','Trace payment flow'],
      reports:['Daily trends','Top five failure reasons','Which action performed best?'],
      playground:['Explain simulated recovery','Which action performed best?','Explain prediction coverage'],
      settings:['Check my connections','How does polling work?','Test or Live credentials?']
    }
    let prompts=sets[page]
    if(id)prompts=['Trace payment flow','Explain verified recovery','Explain confidence']
    else if(mode==='synthetic'&&page==='overview')prompts[2]='How much was recovered through simulation?'
    if(context.batch&&!payment&&page==='reports')prompts[0]='How much was recovered through simulation?'
    if(payment&&page==='insights'&&rows.find(r=>r.payment_id===payment)?.diagnosis_status==='BLOCKED')prompts[0]='Why is this diagnosis blocked?'
    if(!me.sources.includes(source)&&page==='live'){prompts=sets.settings;context.page='settings';$('#scope').textContent='Live · connection help'}
    $('.prompts').replaceChildren(...prompts.map(t=>{
      const b=document.createElement('button');b.textContent=t
      b.onclick=()=>{input.value=t;$('#ask').requestSubmit()};return b
    }))
    panel.showModal()
    box.scrollTop=box.scrollHeight
    input.focus()
  }
  button.onclick=()=>open()
  document.addEventListener('click',e=>{if(e.target.id==='trace'){ $('dialog').close();open(e.target.dataset.id)}})
  $('#dismiss').onclick=()=>panel.close()
  $('#clearChat').onclick=()=>{history=[];save();box.replaceChildren();input.value='';input.focus()}
  $('#ask').onsubmit=async e=>{
    e.preventDefault()
    const question=input.value.trim()
    if(!question||input.disabled)return
    if(/sk_|pk_|rzp_|gsk_|bearer\s|password\s*[:=]/i.test(question)){line('Remove credentials before asking.','reply');input.value='';return}
    line(question,'mine');input.value=''
    const reply=line('Checking the ledger…','reply')
    const busy=v=>panel.querySelectorAll('.prompts button,#ask button,#ask input:not([type=checkbox])').forEach(el=>el.disabled=v)
    busy(true)
    try{
      const last=history.at(-1)
      const payload={...context,question,groq:ai.checked,previous:last?.token===token?last.intent:''}
      if(!payload.payment&&last?.token===token&&/^(why|and |what about|explain that|how about)/i.test(question))payload.payment=last.ref||''
      const headers={'Content-Type':'application/json',Accept:'application/x-ndjson'}
      if(clerk?.session)headers.Authorization='Bearer '+await clerk.session.getToken()
      const res=await fetch('/workspace/assistant',{method:'POST',headers,body:JSON.stringify(payload)})
      if(!res.ok)throw Error((await res.json()).detail||'Please sign in again.')
      const stream=res.body.pipeThrough(new TextDecoderStream()).getReader()
      let buf='',intent
      while(true){
        const {value,done}=await stream.read()
        if(done)break
        buf+=value
        const events=buf.split('\n');buf=events.pop()
        for(const item of events){
          const part=JSON.parse(item)
          if(part.error)throw Error(part.error)
          if(part.progress)reply.textContent=part.progress
          if(part.engine){intent=part.intent;reply.textContent=names[page]+' · '+part.engine+'\n'+part.scope+'\n\n'}
          if(part.delta)reply.textContent+=part.delta
          box.scrollTop=box.scrollHeight
        }
      }
      if(!intent)throw Error('Incomplete answer. Try again.')
      history.push({token,question,intent,response:reply.textContent,ref:question.match(/\b(?:pay|sim|order)_[\w-]+/i)?.[0]||payload.payment});save()
    }catch(err){reply.textContent=err.message}
    finally{busy(false);box.scrollTop=box.scrollHeight;input.focus()}
  }
}

function preview(r,missing){
  const field=k=>{
    const optionsFor={amount_bucket:['micro','small','medium','large','premium'],is_maintenance_window:['true','false']}
    const control=optionsFor[k]?'<select required name="'+k+'"><option value="">Choose…</option>'+optionsFor[k].map(v=>'<option>'+v+'</option>').join('')+'</select>':
      '<input required name="'+esc(k)+'" '+(k.includes('rate')?'type="number" min="0" max="1" step="any" placeholder="0 to 1"':k.includes('count')?'type="number" min="0" step="1"':'')+'>'
    return '<label>'+esc(fieldName(k))+control+'</label>'
  }
  view.insertAdjacentHTML('beforeend','<details class="extra"><summary>Try sandbox assumptions</summary><p>Test only. This temporary estimate cannot change the recorded diagnosis, revenue or recovery.</p><form id="scenario"><div class="grid">'+missing.map(field).join('')+'</div><button class="primary">Preview model</button></form><div id="previewResult" role="status"></div></details>')
  $('#scenario').onsubmit=async e=>{
    e.preventDefault()
    const out=$('#previewResult'),btn=$('#scenario button')
    btn.disabled=true;out.textContent='Checking model…'
    const inputs=Object.fromEntries([...new FormData(e.target)].map(([k,v])=>[k,k.startsWith('is_')?v==='true':/count|rate|hour_of|day_of/.test(k)?Number(v):v]))
    try{
      const {result,inputs:n}=await api('scenario',{payment_id:r.payment_id,inputs})
      const d=result.diagnosis
      out.innerHTML='<h3>Hypothetical only · '+n+'/14 inputs</h3>'+facts({Status:result.diagnosis_status,Estimate:d?.predicted_cause,Confidence:pct(d?.confidence)})+(d?shapPanel(d):more('Compatibility',result.compatibility))
    }catch(err){out.textContent=err.message}finally{btn.disabled=false}
  }
}

function breakdown(list){
  const failures=list.filter(r=>r.status==='failed')
  const lab=source==='synthetic'
  const groups=k=>Array.from(new Set(failures.map(r=>r[k]||'Unknown'))).map(value=>[value,failures.filter(r=>(r[k]||'Unknown')===value)]).sort((a,b)=>b[1].length-a[1].length)
  const performance=k=>groups(k).map(([key,items])=>{
    const n=items.filter(r=>r.outcome_status==='SIMULATED_SUCCESS').length
    const a=aggregate(items)
    return '<div class="stat"><b>'+esc(human(key))+'</b> · '+items.length+' failures · '+(lab?n+' simulated successes ('+pct(n/items.length)+') · '+money(a.simulated):money(a.verified)+' verified')+'</div>'
  }).join('')
  const success=failures.filter(r=>r.outcome_status==='SIMULATED_SUCCESS').length
  const loss=failures.filter(r=>r.outcome_status==='SIMULATED_FAILURE').length
  const a=aggregate(failures)
  const scores=failures.flatMap(r=>r.action_scores||[])
  return '<div class="grid"><article><h2>Diagnosis mix</h2>'+groups('predicted_cause').map(([k,v])=>'<div>'+esc(human(k))+' · '+v.length+'<meter max="'+failures.length+'" value="'+v.length+'"></meter></div>').join('')+facts(Object.fromEntries(groups('diagnosis_status').map(([k,v])=>[human(k),v.length])))+'</article><article><h2>Recovery by action</h2>'+performance('selected_action')+'<h3>By method</h3>'+performance('method')+'</article></div>'+(lab?'<article><h2>Simulation outcomes</h2>'+facts({'Successful':success,Failed:loss,Skipped:failures.filter(r=>r.outcome_status==='SKIPPED').length,'Success among attempted':success+loss?pct(success/(success+loss)):'Unavailable','Manual review simulation':money(aggregate(failures.filter(r=>r.selected_action==='MANUAL_REVIEW')).simulated),'Unrecovered in simulation':money(a.value-a.simulated),'Batch feedback updates':failures.filter(r=>r.posterior_updated).length,'Scores with prior observations':scores.filter(s=>s.observations>0).length+' / '+scores.length})+'<p>Action and method rates use all failed payments in each group. Manual review outcomes are simulated. Each batch starts with a fresh learning state.</p></article>':'')
}
function shapPanel(r){
  const x=r.explanation
  if(!x?.top_features?.length)return '<p>No feature contributions were recorded for this case.</p>'
  const {summary,limitation,top_features,all_feature_contributions,supporting_features,opposing_features,...scores}=x
  const max=Math.max(...top_features.map(f=>Math.abs(f.shap_value)),0.000001)
  const row=f=>'<div class="stat"><b>'+esc(f.display_name||fieldName(f.feature))+'</b> · '+evidence(f.feature_value,f.feature)+'<div class="impact"><meter class="'+(f.shap_value<0?'negative':'')+'" max="'+max+'" value="'+Math.abs(f.shap_value)+'"></meter><b>'+(f.shap_value>0?'+':'')+Number(f.shap_value).toFixed(3)+'</b></div></div>'
  return '<p>'+esc(summary||human(r.predicted_cause))+'</p><p>Positive contributions increase the explained model output and negative contributions decrease it. The output space identifies whether this is a raw score or calibrated probability. These contributions do not establish causation.</p>'+top_features.map(row).join('')+more('Score details',scores)+(Array.isArray(all_feature_contributions)?'<details><summary>All feature contributions</summary>'+all_feature_contributions.map(row).join('')+'</details>':'')
}
function actionPanel(r){
  if(!Array.isArray(r.action_scores)||!r.action_scores.length)return '<p>No eligible action comparison was recorded.</p>'
  return '<details><summary>Thompson sampling scores</summary><p>The sampled score guides exploration. The posterior mean estimates success from prior and observed results. Neither is diagnosis confidence.</p>'+r.action_scores.map(s=>'<div class="stat '+(s.action===r.selected_action?'chosen':'')+'"><strong>'+esc(readable(s.action))+(s.action===r.selected_action?' · Selected':'')+'</strong><meter max="1" value="'+Number(s.sampled_probability)+'"></meter>'+facts({'Sampled score':pct(s.sampled_probability),'Posterior mean':pct(s.posterior_mean),'Alpha / Beta':s.alpha+' / '+s.beta,Observations:s.observations,'Mean observed cost':s.mean_observed_cost==null?'Unavailable · no cost recorded':s.mean_observed_cost})+'</div>').join('')+'<p>Alpha counts successes plus the prior. Beta counts failures plus the prior. Zero observations indicates initial exploration.</p></details>'+more('Learning context',r.policy_context)
}
function feedbackPanel(r){
  const s=r.action_scores?.find?.(a=>a.action===r.selected_action)
  if(!r.posterior_updated)return '<p>'+(r.feedback_status==='NOT_ELIGIBLE'?'This decision did not qualify for learning. Check the action and execution status.':'No learning update recorded.')+'</p>'
  return '<p>'+(r.reward===1?'Reward 1 records success.':r.reward===0?'Reward 0 records failure.':'Feedback was applied.')+'</p>'+(source==='synthetic'&&s&&[0,1].includes(r.reward)?facts({'Alpha before → after':s.alpha+' → '+(s.alpha+r.reward),'Beta before → after':s.beta+' → '+(s.beta+1-r.reward)}):'')
}

attempt(main)().finally(()=>document.documentElement.removeAttribute('data-boot'))
