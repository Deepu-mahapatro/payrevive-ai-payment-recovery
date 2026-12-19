import assert from 'node:assert/strict'
import {aggregate,csv} from '../frontend/js/metrics.js'
const records=[
 {payment_id:'pay_1',order_id:'A',amount_due:0,status:'failed',diagnosis_status:'BLOCKED',amount:50000,verified_paise:0,error_reason:'=1+1'},
 {payment_id:'pay_2',order_id:'A',amount_due:0,status:'captured',captured:true,amount:50000,verified_paise:0},
 {payment_id:'pay_3',order_id:'B',amount_due:700,status:'failed',amount:700,predicted_cause:'AUTH_TIMEOUT',confidence:0.75},
 {payment_id:'pay_4',order_id:'B',amount_due:700,status:'failed',amount:700,simulated_paise:700}]
const a=aggregate(records.slice(0,2))
assert.equal(a.value,50000)
assert.equal(a.captured,50000)
assert.equal(a.outstanding,0)
assert.equal(a.coverage,0)
assert.equal(a.confidence,null)
assert.equal(aggregate([]).coverage,null)
assert.equal(aggregate(records).coverage,1/3)
assert.equal(aggregate(records).outstanding,700)
assert.equal(aggregate(records).verified,0)
assert.equal(aggregate(records).simulated,700)
assert.equal(aggregate(records).confidence,0.75)
assert.ok(csv(records).includes("'=1+1"))
console.log('12 report assertions passed')
