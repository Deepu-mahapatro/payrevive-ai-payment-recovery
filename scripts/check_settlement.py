"""Exercise the read-only projection without a gateway or write access."""
from app.workspace.ledger import reconcile_settled_orders

def failure(oid):
    return dict(order_id=oid, status="failed", amount_due=50000,
                selected_action="MANUAL_REVIEW", execution_status="BLOCKED",
                verified_paise=0, decision_evidence={"reason":"Original"})

first,second,other,partial,unknown = map(failure, ["A","A","B","C",None])
rows = [first,second,other,partial,unknown,
        dict(order_id="A",status="captured",order_status="paid",amount_due=0),
        dict(order_id="C",status="captured",order_status="attempted",amount_due=50000),
        dict(order_id=None,status="captured",order_status="paid")]
for _ in range(2):
    reconcile_settled_orders(rows)
    for row in (first,second):
        assert row["settled"] and row["amount_due"] == row["verified_paise"] == 0
        assert row["selected_action"] == "STOP_RETRY"
        assert row["execution_status"] == "BLOCKED"
        assert row["prior_action"] == "MANUAL_REVIEW"
        assert row["prior_decision_evidence"]["reason"] == "Original"
    for row in (other,partial,unknown):
        assert row == failure(row["order_id"])
print("Passed: settled attempts, partial capture, unrelated orders, absent ID, replay and attribution.")
