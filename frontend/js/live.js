import {aggregate} from './metrics.js'
import {ic} from './overview.js'
const $=s=>document.querySelector(s)
let offset=0,paused=false,updated
const paid=r=>r.order_status==='paid'||r.amount_due===0
export function monitorView({rows,source,esc,money,human,detail,stamp,zone}){
 const data=[...rows].sort((a,b)=>Date.parse(b.created_at)-Date.parse(a.created_at))
 const groups=new Map()
 for(const r of data)if(r.order_id){
   if(!groups.has(r.order_id))groups.set(r.order_id,[])
   groups.get(r.order_id).push(r)
 }
 const settled=r=>paid(r)||groups.get(r.order_id)?.some(paid)
 const retry=r=>r.status==='failed'&&groups.get(r.order_id)?.find(x=>x.captured&&Date.parse(x.created_at)>Date.parse(r.created_at))
 const clock=(t,sec=false)=>new Date(t).toLocaleTimeString('en-GB',{timeZone:zone,hour:'2-digit',minute:'2-digit',...(sec?{second:'2-digit'}:{})})
 if(!$('#feed')){
  $('#view').innerHTML=`<div class="sync"><span id="modeTag">${source==='test'?'Test mode':'Live · read only'}</span><span id="syncTime"></span><button id="pauseSync" aria-pressed="false"></button></div>
  <div class="stats"></div><div class="panes" id="activity"><article><div class="barhead"><h2>Payment volume</h2><select id="span" aria-label="Time interval"><option value="auto">Auto interval</option><option value="5">5 minutes</option><option value="60">Hourly</option><option value="1440">Daily</option></select></div><div class="series"><i></i>Captured<i></i>Failed<i></i>Other</div><div id="volume"></div></article>
  <article><h2>Failure rate by method</h2><div id="methods"></div></article></div>
  <article id="feed"><div class="barhead"><h2>Payment activity</h2><div class="filters"><input id="find" type="search" aria-label="Search payment or order" placeholder="Payment or order ID"><select id="status" aria-label="Status"><option value="">All statuses</option><option value="failed">Failed</option><option value="captured">Captured</option><option value="other">Other</option><option value="paid">Failed · order paid</option><option value="blocked">Blocked diagnosis</option></select></div></div><div id="feedRows"></div></article>`
 }
 updated=clock(Date.now(),true)
 function sync(){
  $('#syncTime').textContent=(paused?'Paused':'Every 15s')+' · Updated '+updated
  $('#pauseSync').textContent=paused?'▷  Resume':'Ⅱ  Pause'
  $('#pauseSync').setAttribute('aria-pressed',paused)
 }
 $('#pauseSync').onclick=()=>{paused=!paused;sync()}
 sync()
 const a=aggregate(data),fails=data.filter(r=>r.status==='failed'),captured=data.filter(r=>r.captured)
 const card=(name,value,desc,key,color)=>`<article class="kpi" style="--accent:${color}"><div><span>${ic(key)}</span>${name}</div><strong>${value}</strong><p>${desc}</p></article>`
 const rate=(n,d)=>d?+(100*n/d).toFixed(1)+'%':'—'
 const due=[...groups.values()].map(g=>g.some(paid)?0:g.find(r=>r.amount_due!=null)?.amount_due).filter(x=>x!=null)
 $('.stats').innerHTML=card('Captured value',money(a.captured),captured.length+' of '+data.length+' attempts','cash','#00a98b')+
 card('Failed value',money(a.value),a.failed+' failed · '+rate(a.failed,a.count),'warn','#ee6341')+
 card('Outstanding',due.length?money(due.reduce((a,b)=>a+b,0)):'—',due.length?due.filter(x=>x>0).length+' orders with balance':'No known balances','layers','#635bff')+
 card('Verified recovery',money(a.verified),source==='test'?'Test payments only':'Attributed payments','target','#3284ed')
 function plot(){
  const el=$('#volume')
  const list=data.filter(r=>Number.isFinite(Date.parse(r.created_at)))
  if(!list.length){el.textContent='Waiting for payments';return}
  const end=Date.parse(list[0].created_at),duration=end-Date.parse(list.at(-1).created_at)
  const minutes=Number($('#span').value)||[1,5,15,30,60,180,360,720,1440,10080].find(n=>duration<12*n*60000)||Math.ceil(duration/720000)
  const width=minutes*60000, count=Math.min(12,Math.floor(duration/width)+1),start=end-count*width+1
  const bins=Array.from({length:count},()=>[0,0,0])
  for(const r of list){
   const idx=Math.floor((Date.parse(r.created_at)-start)/width)
   if(idx>=0)bins[idx][r.captured?0:r.status==='failed'?1:2]++
  }
  const total=b=>b.reduce((x,y)=>x+y,0),max=Math.max(...bins.map(total))
  const label=t=>minutes>=1440?new Date(t).toLocaleDateString('en-GB',{day:'numeric',month:'short',timeZone:zone}):clock(t)
  el.innerHTML='<div class="bins">'+bins.map((b,i)=>`<button aria-label="${stamp(start+i*width)} to ${stamp(start+(i+1)*width-1)} · ${b[0]} captured, ${b[1]} failed, ${b[2]} other"><b>${total(b)||''}</b>${b.map(n=>'<i style="height:'+100*n/max+'%"></i>').join('')}</button>`).join('')+'</div><div class="axis"><span>'+label(start)+'</span><span>'+minutes+' min / bar</span><span>'+label(end)+'</span></div><output></output>'
  el.querySelectorAll('button').forEach(b=>{
    b.onmouseenter=b.onfocus=b.onclick=()=>el.querySelector('output').textContent=b.ariaLabel
    b.onmouseleave=b.onblur=()=>el.querySelector('output').textContent=''
  })
 }
 $('#span').onchange=plot;plot()
 const methods=[...new Set(data.map(r=>r.method||'Unknown'))].map(m=>{
  const all=data.filter(r=>(r.method||'Unknown')===m),n=all.filter(r=>r.status==='failed').length
  return {m,n,count:all.length}
 }).sort((a,b)=>b.n-a.n)
 $('#methods').innerHTML=methods.map(({m,n,count})=>`<div><span>${esc(human(m))}</span><small>${n} / ${count}</small><b>${rate(n,count)}</b><div><i style="width:${rate(n,count)}"></i></div></div>`).join('')||'<p>No payment methods yet</p>'
 function open(r){
   detail(r)
   const others=groups.get(r.order_id)?.filter(x=>x!==r)||[]
   if(!others.length)return
   const panel=document.createElement('section')
   panel.className='related'
   panel.innerHTML='<h3>Same order</h3>'+(retry(r)&&settled(r)?'<p>Paid on a later attempt. No retry needed.</p>':'')
   for(const x of others){
    const b=document.createElement('button')
    b.textContent=human(x.status)+' · '+money(x.amount)+' · '+stamp(x.created_at)
    b.onclick=()=>open(x);panel.append(b)
   }
   $('#details dl').after(panel)
 }
 function draw(){
  const q=$('#find').value.trim().toLowerCase(),s=$('#status').value
  const hits=data.filter(r=>(!q||[r.payment_id,r.order_id].some(v=>v?.toLowerCase().includes(q)))&&
   (!s||s===r.status||s==='paid'&&r.status==='failed'&&settled(r)||s==='blocked'&&r.diagnosis_status==='BLOCKED'||s==='other'&&!r.captured&&r.status!=='failed'))
  if(offset>=hits.length)offset=0
  const shown=hits.slice(offset,offset+6)
  $('#feedRows').innerHTML=shown.length?`<div class="line titles"><span>Payment ID</span><span>Time</span><span>Method</span><span>Amount</span><span>Status</span><span>Order</span><span></span></div>`+shown.map((r,i)=>`<button class="line" data-row="${i}"><b>${esc(r.payment_id)}</b><span title="${esc(stamp(r.created_at))}">${stamp(r.created_at).split(',')[0].replace(/ \d{4}$/,'')} · ${clock(r.created_at,true)}</span><span>${esc(human(r.method))}</span><strong>${money(r.amount)}</strong><span><em class="${r.captured?'ok':r.status==='failed'?'bad':''}">${esc(human(r.status))}</em></span><span>${settled(r)?(retry(r)?'Paid later':r.order_status==='paid'?'Paid':'Settled'):r.amount_due>0?money(r.amount_due)+' due':esc(human(r.order_status))}</span>${ic('arrow',16)}</button>`).join('')+`<div class="pages">${offset+1}–${offset+shown.length} of ${hits.length}<button id="prev" ${offset?'':'disabled'}>Previous</button><button id="next" ${offset+6>=hits.length?'disabled':''}>Next</button></div>`:'<p>'+(data.length?'No matching payments':'Waiting for the first payment')+'</p>'
  if(!shown.length)return
  $('#prev').onclick=()=>{offset-=6;draw()};$('#next').onclick=()=>{offset+=6;draw()}
  document.querySelectorAll('[data-row]').forEach(b=>b.onclick=()=>open(shown[b.dataset.row]))
 }
 $('#find').oninput=$('#status').onchange=()=>{offset=0;draw()};draw()
}
