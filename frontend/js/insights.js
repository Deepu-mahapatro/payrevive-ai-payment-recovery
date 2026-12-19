import {ic} from './overview.js'
import {
    isV2,
    featureKeys,
    missingFeatures,
    featureGroups
} from './feature-contract.js'
const $=s=>document.querySelector(s)
export function insights({r,source,esc,fieldName,human,evidence,state,money,stamp,url,detail,preview,more,ms}){
 const lab=source==='synthetic',f=r.features||{},x=r.explanation||{},c=r.compatibility||{}
 const v2=isV2(r)
 const pending=!r.prediction_id&&!r.diagnosis_status
 const keys=pending?[]:featureKeys(r)

 for(const [id,name] of [['case','Failed payment'],['batchFilter','Simulation batch']]){
  const picker=$('#'+id)
  if(picker){picker.setAttribute('aria-label',name);if(picker.parentElement.firstChild.nodeType===3)picker.parentElement.firstChild.remove()}
 }
 const batch=$('#batchFilter')
 if(batch)for(const o of batch.options)if(o.value)o.textContent=o.textContent.split(',')[0]+' · '+o.value.slice(0,6)
 $('#tools').append($('#refreshOverview'))
 const missing=pending?[]:missingFeatures(r)
 const unknown=Object.keys(c.unknown_categories||{}),count=keys.length-missing.length
 const scored=!!r.predicted_cause&&r.diagnosis_status!=='BLOCKED',confidence=scored&&Number.isFinite(r.confidence)?r.confidence:null
 const percent=confidence==null?'—':+(100*confidence).toFixed(2)+'%'
 const status=state(r),paid=r.order_status==='paid'||r.amount_due===0
 const reason=({payment_cancelled:'Payment cancelled',insufficient_funds:'Insufficient funds',authentication_failed:'Authentication failed',timeout:'Payment timed out',network_error:'Network error',gateway_technical_error:'Gateway technical error',upi_psp_error:'UPI provider error'})[r.error_reason]
 const location=[human(r.error_source),human(r.error_step)].filter(Boolean).join(' · ')
 const title=scored?human(r.predicted_cause):reason||location||human(r.error_reason)||'Cause unknown'
 const desc=paid?'Order settled. No additional payment is due.':scored?(r.diagnosis_status==='UNCERTAIN'?'Confidence is insufficient for an automatic decision.':lab?'Estimate from a synthetic payment.':r.read_only_review?'Read-only review. The original decision is unchanged.':'Model estimate based on payment evidence.'):r.error_description||(r.error_reason==='payment_failed'?'The gateway reported a failed attempt without a more specific cause.':'No model estimate is available for this attempt.')
 const fields=(o)=>Object.entries(o).filter(([k,v])=>v!=null).map(([k,v])=>'<div class="pair"><span>'+esc(k)+'</span><b>'+esc(v)+'</b></div>').join('')
 const reasons=(r.block_reasons||[]).filter(v=>!['AUTOMATIC_RECOVERY_NOT_APPROVED','INCOMPLETE_ML_FEATURES','UNKNOWN_ML_CATEGORIES'].includes(v))
 const chart=x.all_feature_contributions?.length?x.all_feature_contributions:x.top_features||[]
 const vals=chart.filter(o=>Number.isFinite(o.shap_value)).sort((a,b)=>Math.abs(b.shap_value)-Math.abs(a.shap_value))
 const max=Math.max(...vals.map(o=>Math.abs(o.shap_value)),1e-10)
 const impacts=vals.map(o=>`<div class="driver ${o.shap_value<0?'opposes':''}"><div>${esc(fieldName(o.feature))}<small>${evidence(o.feature_value,o.feature)}</small></div><div class="track"><i style="width:${Math.abs(o.shap_value)*50/max}%"></i></div><b>${o.shap_value>0?'+':''}${o.shap_value.toFixed(3)}</b></div>`).join('')
 const impact=scored&&vals.length
 const explain=impact?`<div class="barhead"><h2>SHAP contributions</h2>${vals.length>5?'<button id="allDrivers">View all '+vals.length+'</button>':''}</div>
 <p>Influence on the ${x.output_space==='calibrated_probability'?'calibrated probability':'raw score'} for <b>${esc(human(x.explained_class||r.predicted_cause))}</b></p><div class="key"><span>Lower score</span><span>Higher score</span></div>
 <div id="drivers">${impacts}</div>
 <details><summary>Score details</summary>${fields({'Base score':x.baseline_score,'Model score':x.original_model_score,'Reconstructed':x.reconstructed_score,'Additivity error':x.additivity_error})}<p>These contributions explain model output, not the verified cause of failure.</p></details>`:
 `<h2>${scored?'Model evidence':'Diagnosis checks'}</h2>${scored?'<p>No SHAP data was recorded for this estimate.</p>':''}
 ${unknown.length?'<div class="problem"><b>Unsupported model category</b><p>'+unknown.map(k=>esc(fieldName(k))+' · '+esc(c.unknown_categories[k])).join(', ')+'. The current encoder cannot score this value, even with all inputs.</p></div>':''}
 ${missing.length?'<p>Missing inputs · '+missing.length+'</p><div class="chips">'+missing.map(k=>'<span>'+esc(fieldName(k))+'</span>').join('')+'</div>':''}
 ${reasons.map(v=>'<p>'+esc(human(v))+'</p>').join('')}
 ${r.samples?fields({'Prior bank attempts · 1h':r.samples.bank,'Prior method attempts · 1h':r.samples.method,'Prior customer attempts · 30d':r.samples.customer}):''}
 ${r.category_check?'<p>'+esc(r.category_check)+'</p>':''}
 ${!scored?'<p>SHAP requires a scored payment. Only confirmed evidence can support a model review.</p>':''}`
 $('#view').innerHTML=`<div class="aiGrid"><article class="diagnosis"><div><div class="cap">${ic('spark')} ${scored?'Model estimate':'Gateway reason'} <span>${esc(status)}</span></div><h2>${esc(title)}</h2><p>${esc(desc)}</p><div class="meta">${esc(human(r.method))} · ${money(r.amount)} · ${esc(r.payment_id)}</div></div>
 <div class="gauge"><div style="--score:${(confidence||0)*100}%"><b>${percent}</b></div>Confidence</div></article>
 <article><div class="barhead"><h2>Payment evidence</h2><button id="inspect">Details ${ic('arrow',14)}</button></div>
 ${fields({'Gateway reason':human(r.error_reason),'Failure step':human(r.error_step),'Error source':human(r.error_source),'Diagnosis time':r.diagnosis_ms!=null?ms(r.diagnosis_ms):null,'Recorded':stamp(r.predicted_at||r.created_at)})}</article>
 <article class="explain">
    ${explain}

    ${v2?`
      <details open>
        <summary>Class probabilities</summary>
        ${fields(Object.fromEntries(
          Object.entries(r.class_probabilities||{})
            .filter(([,value])=>Number.isFinite(value))
            .sort((a,b)=>b[1]-a[1])
            .map(([cause,value])=>[
              human(cause),
              (value*100).toFixed(2)+'%'
            ])
        ))}
      </details>
      ${fields({
        'Model version':r.model_version,
        'Calibration version':r.calibration_version
      })}
      <p>Experimental diagnosis. Real-world verification required.</p>
    `:''}
    </article>
 <div class="side"><article><div class="barhead"><h2>Model inputs</h2><b>${pending?'Pending':count+' / '+keys.length}</b></div><div class="blocks">${keys.map(k=>'<i title="'+esc(fieldName(k))+'" class="'+(missing.includes(k)?'absent':unknown.includes(k)?'invalid':'')+'"></i>').join('')}</div>
 <p>${pending?'Waiting for recorded model inputs':missing.length?missing.length+' missing':'All inputs present'}${unknown.length?' · '+unknown.length+' unsupported':''}</p>
 ${pending?'':fields(featureGroups(r))}
 ${v2?'<p>History counts and availability flags describe usable evidence. Zero does not establish that no historical payments occurred.</p>':''}
 <button id="inputs">Inspect inputs ${ic('arrow',15)}</button></article>
 <article class="action"><h2>${ic('layers')} ${lab?'Simulated decision':'Recovery decision'}</h2><h3>${esc(paid?'Stop retry':human(r.selected_action)||'Awaiting decision')}</h3>
 <a class="primary" href="${url('recovery',r.payment_id)}">View recovery ${ic('arrow',16)}</a> <a class="light" href="${url('outcomes',r.payment_id)}">Outcomes</a></article></div></div>`
 $('#inspect').onclick=()=>detail(r)
 $('#inputs').onclick=()=>{
  $('#details').innerHTML='<h2>Model inputs</h2><p>'+esc(lab?'Synthetic dataset values. The simulated stake is separate.':r.feature_origin||'Recorded payment evidence')+'</p>'+keys.map(k=>'<div class="pair"><span>'+esc(fieldName(k))+'</span><b>'+(missing.includes(k)?'Missing':evidence(f[k],k))+'</b></div>').join('')+more('Compatibility',c)+fields({'Model version':r.model_version,'Prediction ID':r.prediction_id})
  $('dialog').showModal()
 }
 if($('#allDrivers'))$('#allDrivers').onclick=e=>{e.currentTarget.textContent=$('#drivers').classList.toggle('expanded')?'Top five':'View all '+vals.length}
 if(!pending&&!v2&&source==='test'&&missing.length&&r.samples&&!unknown.length)preview(r,missing)
}
