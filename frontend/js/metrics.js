export function aggregate(rows) {
  const failed = rows.filter(r => r.status === 'failed')
  const orders = new Map()
  for (const r of rows) if (r.order_id && r.amount_due != null) orders.set(r.order_id,r.amount_due)
  const predictions = failed.filter(r=>r.predicted_cause && r.diagnosis_status !== 'BLOCKED')
  const sum = (list,key)=>list.reduce((n,r)=>n+(r[key]??0),0)
  const average = (list,key)=>{
    const available=list.filter(r=>Number.isFinite(r[key]))
    return available.length ? sum(available,key)/available.length : null
  }
  return {count:rows.length,failed:failed.length,value:sum(failed,'amount'),
    captured:sum(rows.filter(r=>r.captured),'amount'),orders,
    outstanding:orders.size?[...orders.values()].reduce((a,b)=>a+b,0):null,
    verified:sum(rows,'verified_paise'),simulated:sum(rows,'simulated_paise'),
    predicted:predictions.length,coverage:failed.length?predictions.length/failed.length:null,
    confidence:average(predictions,'confidence'),latency:average(rows,'decision_ms')}
}
export function csv(rows) {
  const fields='payment_id order_id created_at status method amount currency error_reason diagnosis_status predicted_cause confidence selected_action execution_status outcome_status verified_paise simulated_paise feedback_status reward posterior_updated learning_mode model_version diagnosis_ms decision_ms order_status amount_due batch_id seed'.split(' ')
  const quote=value=>{
    const s=String(value??'')
    return '"'+(/^\s*[=+@-]/.test(s)?"'":"")+s.replaceAll('"','""')+'"'
  }
  return [fields.map(k=>k==='amount'?'amount_paise':k==='amount_due'?'amount_due_paise':k).join(','),...rows.map(r=>fields.map(k=>quote(r[k])).join(','))].join('\r\n')
}
