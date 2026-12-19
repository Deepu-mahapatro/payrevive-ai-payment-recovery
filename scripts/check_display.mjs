import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import vm from 'node:vm'
const src=readFileSync(new URL('../frontend/js/workspace.js',import.meta.url),'utf8')
const render=vm.runInNewContext(src.slice(src.indexOf('const esc='),src.indexOf('const cards='))+';more')
const panel=render('Model inputs',{bank_success_rate_1h:0.795,amount_bucket:null,checks:{is_compatible:false},missing_features:['hour_of_day'],reason:'<img src=x>'})
for(const fragment of ['79.5%','Unavailable','Ready for the model','No','Hour of payment','&lt;img','<dl'])assert.ok(panel.includes(fragment),fragment)
assert.doesNotMatch(panel,/<pre>|<img|\[object Object\]|hour_of_day|amount_bucket/)
console.log('Readable input, missing value, nested detail and escaping checks passed')
