import {aggregate} from './metrics.js'
const svg=(d,size=18)=>`<svg aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${d}"/></svg>`
const paths={
menu:"M4 4h16v16H4z M10 4v16",reload:"M20 10a8 8 0 1 0-1 7M20 4v6h-6",
spark:"M10 3l2.6 6.4L19 12l-6.4 2.6L10 21l-2.6-6.4L1 12l6.4-2.6z M20 2v5M17.5 4.5h5",
arrow:"M4 12h16m-6-6 6 6-6 6",down:"M7 10l5 5 5-5",layers:"M12 3 2 8l10 5 10-5z M2 12l10 5 10-5M2 16l10 5 10-5",
warn:"M10 4Q12 1 14 4L22 18Q23 21 20 21H4Q1 21 2 18Z M12 9v5m0 3v.2",
cash:"M4 6h16v14H4z M4 6l13-4v4 M20 11h-6v5h6 M16 13.5h.2",
rate:"M3 17l6-6 4 4 8-9 M15 6h6v6",
target:"M21 12a9 9 0 1 1-9-9M17 12a5 5 0 1 1-5-5 M12 12l9-9m-4 0v4h4",
chart:"M4 20V10m6 10V4m6 16v-8m5 8H2",out:"M8 4H4v16h4M12 12h10m-5-5 5 5-5 5"}
export const ic=(k,size)=>svg(paths[k],size)
const $=s=>document.querySelector(s)
export function shell({me,esc,refresh}){
 const header=$('header'),right=$('header .row'),ask=$('header .primary')
 $('.brand').innerHTML='<svg viewBox="0 0 40 40" aria-hidden="true"><path fill="#635bff" d="M3 9 24 1q13 0 12 12c0 7-4 11-11 14L3 36Z"/><path fill="#a8a2ff" d="M3 20 21 13c6-2 8 5 2 8L3 29Z"/><path fill="#352dac" d="M3 29 18 23v10L3 39Z"/></svg>PayRevive'
 $('header strong').outerHTML='<div class="crumb"><button title="Toggle navigation" id="navSwitch">'+ic('menu')+'</button><span>Workspace</span><i>/</i><b>'+esc($('h1').textContent)+'</b></div>'
 $('#navSwitch').onclick=()=>document.body.classList.toggle('fold')
 for(const [i,name] of [[0,'Workspace'],[3,'Intelligence'],[6,'Tools']])document.querySelectorAll('nav a')[i].insertAdjacentHTML('beforebegin','<small>'+name+'</small>')
 const name=me.name||me.account
 const log=$('#logout')
 log.innerHTML=ic('out')+'Sign out'
 $('aside').insertAdjacentHTML('beforeend','<div class="profile"><b>'+esc(name[0].toUpperCase())+'</b><div><strong>'+esc(name)+'</strong><span>'+(me.owner?'Owner':'Member')+'</span></div></div>')
 $('.profile').append(log)
 ask.innerHTML=ic('spark')+'Ask PayRevive'
 const sourceLabel=$('#source').closest('label')
 sourceLabel.firstChild.remove()
 sourceLabel.className='mode'
 $('#source').setAttribute('aria-label','Data source')
 right.prepend(sourceLabel)
 $('.heading small').remove()
 $('#tools').insertAdjacentHTML('beforeend','<button id="refreshOverview" title="Refresh data">'+ic('reload',16)+'Refresh</button>')
 $('#refreshOverview').onclick=refresh
 header.classList.add('ready')
}
export function overview({rows,source,esc,money,human,url,detail}){
 const lab=source==='synthetic',a=aggregate(rows)
 const failures=rows.filter(r=>r.status==='failed')
 const buckets=new Map()
 for(const r of rows){
   const k=r.order_id||r.payment_id
   if(!buckets.has(k))buckets.set(k,[])
   buckets.get(k).push(r)
 }
 let later=0
 for(const group of buckets.values()){
   const sorted=group.slice().sort((a,b)=>Date.parse(a.created_at)-Date.parse(b.created_at))
   const first=sorted.find(r=>r.status==='failed')
   if(!first||!first.order_id||sorted.some(r=>r.verified_paise>0||r.execution_performed))continue
   const paid=sorted.find(r=>r.captured&&Date.parse(r.created_at)>Date.parse(first.created_at)&&r.order_status==='paid')
   if(paid)later+=paid.amount
 }
 const amount=lab?a.simulated:a.verified
 const wins=failures.filter(r=>lab?r.outcome_status==='SIMULATED_SUCCESS':r.verified_paise>0)
 const stops=failures.filter(r=>lab?r.outcome_status==='SKIPPED':r.diagnosis_status==='BLOCKED'&&!r.verified_paise)
 const percent=(x,n)=>n?+(100*x/n).toFixed(1)+'%':'—'
 const success=percent(amount,a.value)
 const measure=lab?'Simulated recovery':'Verified recovery'
 const colors=['#0bb596','#655bff','#ffac49']
 const card=(title,value,desc,key,color)=>`<article class="kpi" style="--accent:${color}"><div><span>${ic(key)}</span>${title}</div><strong>${value}</strong><p>${desc}</p></article>`
 const parts=[wins.length,failures.length-wins.length-stops.length,stops.length]
 const status=lab?['Recovered','Unsuccessful','Skipped']:['Verified','Other failures','Blocked']
 const reasons=new Map()
 for(const r of failures){
   const reason=r.error_reason||'Unspecified'
   if(!reasons.has(reason))reasons.set(reason,[])
   reasons.get(reason).push(r)
 }
 const groups=[...reasons.entries()].sort((a,b)=>aggregate(b[1]).value-aggregate(a[1]).value)
 const byMethod=new Map()
 for(const r of failures)byMethod.set(r.method,(byMethod.get(r.method)||0)+1)
 const leader=[...byMethod.entries()].sort((a,b)=>b[1]-a[1])[0]
 const uncertain=failures.filter(r=>r.diagnosis_status==='UNCERTAIN').length
 const blocked=failures.filter(r=>r.diagnosis_status==='BLOCKED').length
 const insight=leader?esc(human(leader[0]||'Unknown'))+' accounts for '+percent(leader[1],failures.length)+' of failures':'No failures recorded'
 const count=blocked||uncertain
 const focus=failures.find(r=>r.diagnosis_status===(blocked?'BLOCKED':'UNCERTAIN'))||failures[0]
 
 $('#view').innerHTML=`
 <section class="stats">
 ${card('Failed value',money(a.value),a.failed+' failed attempts','warn','#ef7050')}
 ${card(measure,money(amount),lab?wins.length+' simulated successes':money(later)+' paid later without attribution','cash','#009f85')}
 ${card('Recovery rate',success,'By '+(lab?'simulated':'verified')+' value','rate','#6254ed')}
 ${card('Prediction coverage',percent(a.predicted,a.failed),a.predicted+' of '+a.failed+' failures scored','target','#3381e8')}
 </section>
 <div class="panes">
 <article class="trend"><div class="barhead"><h2>Revenue overview</h2><select aria-label="Group attempts" id="groupSize">${[5,10,20,50].map(n=>'<option value="'+n+'">Every '+n+' attempts</option>').join('')}</select></div>
 <div class="keys"><button data-series="0" aria-pressed="true">Failed value</button><button data-series="1" aria-pressed="true">${measure}</button></div>
 <div id="plot" tabindex="0" role="group" aria-label="Revenue by attempt group. Use arrow keys to inspect values."></div>
 </article>
 <article class="outcome"><div class="barhead"><h2>Recovery outcomes</h2><a class="square" href="${url('outcomes')}" aria-label="Open outcomes">${ic('arrow')}</a></div>
 <div class="ring"><svg viewBox="0 0 120 120" aria-hidden="true"><circle cx="60" cy="60" r="50" fill="none" stroke="#eef0f7" stroke-width="12"/>${parts.map((v,i)=>{const arc=v/(a.failed||1)*100,off=parts.slice(0,i).reduce((x,y)=>x+y,0)/(a.failed||1)*100;return v?'<circle cx="60" cy="60" r="50" stroke-width="12" pathLength="100" fill="none" stroke="'+colors[i]+'" stroke-dasharray="'+Math.max(arc*.9,arc-.65)+' 100" stroke-dashoffset="-'+off+'" transform="rotate(-90 60 60)"/>':''}).join('')}</svg><div><strong>${a.failed}</strong>Failures</div></div>
 ${parts.map((v,i)=>'<div class="legend"><i style="background:'+colors[i]+'"></i>'+status[i]+'<b>'+v+'</b><span>'+percent(v,a.failed)+'</span></div>').join('')}</article></div>
 <div class="panes bottom"><article><div class="barhead"><h2>Top failure reasons</h2><a class="light" href="${url('reports')}">View report ${ic('arrow',15)}</a></div>
 <div class="reason titles"><span>Reason</span><span>Attempts</span><span>Failed value</span><span></span></div>
 ${groups.slice(0,5).map(([reason,g],i)=>'<button class="reason" data-index="'+i+'"><span>'+esc(human(reason))+'</span><span>'+g.length+'</span><b>'+money(aggregate(g).value)+'</b>'+ic('arrow',15)+'</button>').join('')||'<p>There are no failed attempts.</p>'}</article>
 <article class="insight"><div class="barhead"><h2>${ic('spark',21)} AI Insights</h2></div><h3>${insight}</h3>
 <p>${count?count+(blocked?' diagnoses are blocked. Check the missing or unsupported inputs.':' predictions are uncertain. Review the evidence before choosing a recovery action.'):'See the recorded diagnosis and payment evidence for this selection.'}</p>
 ${focus?'<a class="primary" href="'+url('insights',focus.payment_id)+'">Investigate '+(blocked?'blocks':'failures')+' '+ic('arrow',16)+'</a>':''}
 <div class="foot">${lab?'Simulation only · '+money(a.verified)+' verified revenue':'Captured '+money(a.captured)+' · Outstanding '+(a.outstanding==null?'unknown':money(a.outstanding))}</div></article></div>`
 document.querySelectorAll('button.reason').forEach(btn=>btn.onclick=()=>{
   const [reason,g]=groups[btn.dataset.index]
   $('#details').innerHTML='<h2>'+esc(human(reason))+'</h2><p>'+g.length+' attempts · '+money(aggregate(g).value)+'</p>'+g.map((r,i)=>'<button class="pick" data-pick="'+i+'">'+esc(r.payment_id)+' · '+money(r.amount)+'</button>').join('')
   document.querySelectorAll('.pick').forEach(b=>b.onclick=()=>{$('dialog').close();detail(g[b.dataset.pick])})
   $('dialog').showModal()
 })
 const ordered=rows.slice().sort((a,b)=>Date.parse(a.created_at)-Date.parse(b.created_at))
 const plot=$('#plot'), enabled=[true,true]
 function draw(){
   const size=+$('#groupSize').value
   const data=[]
   for(let i=0;i<ordered.length;i+=size){
     const g=aggregate(ordered.slice(i,i+size))
     data.push([g.value,lab?g.simulated:g.verified])
   }
   const w=Math.max(220,plot.clientWidth),h=plot.clientHeight-33,lo=58,hi=w-14
   const max=data.reduce((m,d)=>Math.max(m,...d),1)
   const unit=Math.pow(10,Math.floor(Math.log10(max/4)))
   const step=Math.max(1,Math.ceil(max/4/unit*2)*unit/2)
   const x=i=>lo+(hi-lo)*(data.length===1?.5:i/(data.length-1)),y=v=>12+(h-12)*(1-v/(step*4))
   let graph='<svg width="100%" height="100%" role="img" aria-label="Amounts in rupees per group">'
   for(let i=0;i<=4;i++){
     const Y=y(i*step)
     graph+='<path d="M'+lo+' '+Y+'H'+hi+'" stroke="#e6eaf3" stroke-dasharray="4 4"/><text x="0" y="'+(Y+4)+'">'+(i*step>=1000000?'₹'+(i*step/100000).toFixed(1)+'k':money(i*step))+'</text>'
   }
   data.forEach((g,i)=>{if((data.length-1-i)%Math.ceil(data.length/(w<440?4:10))===0)graph+='<text x="'+x(i)+'" text-anchor="middle" y="'+(h+25)+'">'+Math.min((i+1)*size,rows.length)+'</text>'})
   ;['#635bff','#0bb596'].forEach((c,j)=>{
     if(!enabled[j])return
     const path=data.map((d,i)=> (i?'L':'M')+x(i)+' '+y(d[j])).join(' ')
     graph+='<defs><linearGradient id="shade'+j+'" x1="0" x2="0" y1="0" y2="1"><stop stop-color="'+c+'" stop-opacity=".2"/><stop offset="1" stop-color="'+c+'" stop-opacity=".01"/></linearGradient></defs><path d="'+path+'V'+h+'H'+x(0)+'Z" fill="url(#shade'+j+')"/><path d="'+path+'" stroke="'+c+'" stroke-width="2.6" stroke-linejoin="round" fill="none"/>'
     graph+=data.map((d,i)=>'<circle cx="'+x(i)+'" cy="'+y(d[j])+'" r="'+(data.length>30?0:3.4)+'" fill="'+c+'" stroke="white" stroke-width="1.3"/>').join('')
   })
   plot.innerHTML=graph+'</svg><output hidden></output>'
   const tip=plot.querySelector('output')
   let index=0
   function show(i){
     index=Math.max(0,Math.min(data.length-1,i))
     tip.hidden=false
     tip.style.left=Math.max(0,Math.min(w-183,x(index)-90))+'px'
     tip.textContent='Attempts '+(index*size+1)+'–'+Math.min((index+1)*size,rows.length)+'\nFailed '+money(data[index][0])+'\n'+(lab?'Simulated ':'Verified ')+money(data[index][1])
   }
   plot.onpointermove=e=>show(Math.round((e.clientX-plot.getBoundingClientRect().left-lo)/(hi-lo)*(data.length-1)))
   plot.onblur=plot.onpointerleave=()=>tip.hidden=true
   plot.onkeydown=e=>{if(e.key==='ArrowRight'||e.key==='ArrowLeft')show(index+(e.key==='ArrowRight'?1:-1))}
 }
 document.querySelectorAll('.keys button').forEach(b=>b.onclick=()=>{
   const i=+b.dataset.series
   if(enabled[i]&&!enabled[1-i])return
   enabled[i]=!enabled[i];b.setAttribute('aria-pressed',String(enabled[i]));draw()
 })
 $('#groupSize').onchange=draw
 draw()
 const resize=new ResizeObserver(()=>{if(plot.isConnected)draw();else resize.disconnect()})
 resize.observe(plot)
}
