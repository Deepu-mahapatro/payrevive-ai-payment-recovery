import os
from playwright.sync_api import sync_playwright
from uuid import uuid4
with sync_playwright() as pw:
 b=pw.chromium.launch(executable_path=os.getenv('CHROMIUM_BINARY'))
 p=b.new_page()
 p.set_default_timeout(15000)
 errors=[]
 p.on('pageerror',lambda err:errors.append(str(err)))
 url='http://127.0.0.1:8001/'
 p.goto(url+'signup.html')
 email=uuid4().hex[:10]+'@example.com'
 def credentials():
  p.fill('[type=email]',email)
  p.fill('[type=password]','example-pw-9091918')
  p.click('form .primary')
  p.wait_for_selector('.profile')
 p.fill('#username','Example User')
 credentials()
 for page in 'overview settings insights recovery outcomes payments live reports playground'.split():
  p.goto(url+page+'.html')
  p.wait_for_selector('.profile')
  assert p.inner_text('.profile strong')=='Example User'
  print(page,p.inner_text('#notice'),p.locator('html[data-boot]').count())
  if page=='settings':
   assert p.input_value('#name')=='Example User'
 p.goto(url+'settings.html')
 p.fill('#name','My username')
 p.click('#prefs button')
 p.wait_for_function("document.querySelector('.profile strong')?.textContent==='My username'")
 p.click('#logout')
 p.wait_for_url('**/index.html')
 p.goto(url+'signin.html')
 credentials()
 assert p.inner_text('.profile strong')=='My username'
 print('Browser errors',errors)
 assert not errors
 # Browser-only fixture. The real API/DB is exercised in the PostgreSQL regression.
 p.route('**/workspace/me',lambda r:r.fulfill(json=dict(name='Example User',account='Demo',zone='Asia/Kolkata',archive=True,owner=True,sources=['test'],source='test')))
 case=dict(status="AWAITING_CUSTOMER",selected_action="REQUEST_ALTERNATIVE_METHOD")
 row=dict(payment_id='pay_original',amount=5000,order_id='order_1',order_status='paid',amount_due=0,method='netbanking',status='failed',execution_status='BLOCKED',outcome_status='BLOCKED',selected_action='STOP_RETRY',created_at='2026-12-14T09:00:00Z')
 p.route('**/workspace/ledger?*',lambda r:r.fulfill(json={'items':[row]}))
 p.route('**/workspace/automatic-recovery/case/*',lambda r:r.fulfill(json={'recovery':case}))
 p.route('**/workspace/test-recovery/summary',lambda r:r.fulfill(json={'verified_count':0,'recovered_amount_paise':0}))
 def recheck(route):
  assert route.request.post_data_json=={'original_payment_id':'pay_original'}
  case.update(status='VERIFIED',reward=1,posterior_updated=True,recovered_amount_paise=5000)
  row.update(verified_paise=5000,verified_test_recovery={**case,'automatic_action':case['selected_action'],'attribution_verified':True,'outcome_verified':True})
  route.fulfill(json=case)
 p.route('**/workspace/automatic-recovery/reconcile',recheck)
 p.goto(url+'recovery.html?source=test')
 p.wait_for_selector('[data-receipt]')
 p.reload()
 p.wait_for_selector('[data-receipt]')
 assert p.get_by_text('Open Test checkout').count()==0
 p.click('[data-receipt]')
 p.wait_for_selector('text=Recovery verified')
 p.goto(url+'outcomes.html?source=test')
 p.wait_for_selector('.result')
 assert '₹50' in p.inner_text('.result') and 'Verified' in p.inner_text('.result')
 p.get_by_text('Feedback',exact=True).first.click()
 assert 'Reward 1' in p.inner_text('#outPanel')
 print('PASS paid recheck after reload, no second checkout, outcome and feedback',errors)
 assert not errors
 case.update(status="MANUAL_REVIEW",selected_action="MANUAL_REVIEW",confidence=.74,
             reason="At decision time, confidence was 74.00%, below the 80% minimum for automatic selection.")
 row.pop("verified_test_recovery")
 row.update(verified_paise=0,automatic_case=case,amount_due=5000,order_status="attempted",selected_action="MANUAL_REVIEW",predicted_cause='PERMANENT_DECLINE',confidence=.74)
 p.goto(url+'recovery.html?source=test')
 p.wait_for_selector('.steps')
 assert '74.00%' in p.inner_text('.steps') and 'Blocked' not in p.inner_text('.steps')
 assert p.get_by_text('Open Test checkout').count()==0
 row.update(amount_due=0,order_status='paid',verified_paise=5000,
            verified_test_recovery=dict(status="VERIFIED",recovery_source="MANUAL",posterior_updated=False,reward=None,attribution_verified=True,outcome_verified=True))
 p.reload()
 p.wait_for_selector('text=Manual recovery verified')
 assert '₹50' in p.inner_text('.steps')
 assert p.locator('#authorize-test-recovery').is_disabled()
 p.goto(url+'outcomes.html?source=test')
 p.wait_for_selector('.result')
 assert 'Verified manual recovery' in p.inner_text('.result')
 assert 'Not eligible' in p.inner_text('#outPanel')
 assert not errors, errors
 print('PASS manual review reason, manual receipt, zero automatic credit')
