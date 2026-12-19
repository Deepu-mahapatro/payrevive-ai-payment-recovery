"""Point-in-time evidence for a single scoped, trusted merchant export."""
import calendar
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo,ZoneInfoNotFoundError

def build(item,when,amount,known):
    h=item["history"]
    rule=item["contract"]
    if (rule["confirmed"] is not True or rule["version"]!="calendar-v1" or
        when.tzinfo is None or datetime.fromisoformat(item["as_of"])!=when or
        datetime.fromisoformat(h["complete_since"])>when-timedelta(days=30)):
        raise ValueError("Incomplete window or unconfirmed training definitions")
    try:
        local=when.astimezone(ZoneInfo(rule["timezone"]))
    except ZoneInfoNotFoundError as exc:
        raise ValueError("Invalid time zone") from exc
    edges=rule["upper_paise"]
    if (len(edges)!=4 or any(type(x)!=int or x<=0 for x in edges) or sorted(set(edges))!=edges
        or type(item["maintenance"])!=bool or not h["customer_ref"] or not h["bank"]
        or rule["week_start"] not in ("Monday","Sunday")):
        raise ValueError("Missing context")
    out={k:known[k] for k in ("payment_method","error_source","error_step","error_reason")}
    out.update(amount_bucket=("micro","small","medium","large","premium")[sum(amount>x for x in edges)],
        hour_of_day=local.hour,day_of_week=(local.weekday()+int(rule["week_start"]=="Sunday"))%7,
        is_month_end=local.day==calendar.monthrange(local.year,local.month)[1],
        is_maintenance_window=item["maintenance"])
    bank=[]; method=[]; customer=[]; recent=[]
    seen={item["payment_id"]}
    for p in h["attempts"]:
        t=datetime.fromisoformat(p["created_at"])
        observed=datetime.fromisoformat(p["known_at"])
        if (not p["id"] or not p["bank"] or not p["method"] or not p["customer_ref"] or p["id"] in seen or t>=when or observed>=when or observed<t or
            p["status"] not in ("failed","captured")):
            raise ValueError("Duplicate, invalid or future payment evidence")
        seen.add(p["id"])
        ok=p["status"]=="captured"
        if when-t<=timedelta(hours=1):
            if p["bank"]==h["bank"]:bank.append(ok)
            if p["method"]==out["payment_method"]:method.append(ok)
        if when-t<=timedelta(days=30) and p["customer_ref"]==h["customer_ref"]:
            customer.append(ok)
            if when-t<=timedelta(days=7):recent.append(ok)
    if not (bank and customer and method):
        raise ValueError("Insufficient observations to estimate success rates")
    out.update(bank_success_rate_1h=sum(bank)/len(bank),bank_failure_count_1h=bank.count(False),
        method_success_rate_1h=sum(method)/len(method),customer_success_rate_30d=sum(customer)/len(customer),
        customer_failure_count_7d=recent.count(False))
    return out


def observed(when, amount, known, identity, attempts):
    """Test-only descriptive snapshot. Never passed to the worker or used as approved evidence."""
    local=when.astimezone(ZoneInfo("Asia/Kolkata"))
    data={k:v for k,v in known.items() if v is not None}
    data.update(hour_of_day=local.hour,day_of_week=local.weekday(),
                is_month_end=local.day==calendar.monthrange(local.year,local.month)[1])
    bank,customer,method=[],[],[]
    for p in attempts:
        t=datetime.fromisoformat(p["created_at"])
        if not (t<when and p.get("_seen",float("inf"))<when.timestamp()
                and p["status"] in ("failed","captured")):
            continue
        ok=p["status"]=="captured"
        age=when-t
        if age<=timedelta(hours=1):
            if identity.get("_bank") and identity["_bank"]==p.get("_bank"):
                bank.append(ok)
            if data.get("payment_method") and data["payment_method"]==p.get("method"):
                method.append(ok)
        if age<=timedelta(days=30) and identity.get("_customer") and identity["_customer"]==p.get("_customer"):
            customer.append((ok,age))
    if bank:
        data.update(bank_success_rate_1h=sum(bank)/len(bank),bank_failure_count_1h=bank.count(False))
    if method:
        data["method_success_rate_1h"]=sum(method)/len(method)
    if customer:
        data.update(customer_success_rate_30d=sum(ok for ok,_ in customer)/len(customer),
                    customer_failure_count_7d=sum(not ok and age<=timedelta(days=7) for ok,age in customer))
    return data,dict(bank=len(bank),method=len(method),customer=len(customer))


def from_export(path, pid, when, amount, known):
    """One confirmed history export per connection. Exclude future and late observations."""
    import json
    if not path.is_file():
        return None
    export=json.loads(path.read_text(encoding="utf-8"))
    target=export["payments"].get(pid)
    if not target:
        return None
    if (datetime.fromisoformat(target["payment_time"])!=when or target["amount_paise"]!=amount
        or datetime.fromisoformat(export["complete_through"])<when or not export["source"].strip()
        or datetime.fromisoformat(target["maintenance_known_at"])>when):
        raise ValueError("Mismatched export or incomplete coverage")
    prior=[p for p in export["attempts"] if p["id"]!=pid and
           when-timedelta(days=30)<=datetime.fromisoformat(p["created_at"])<when and
           datetime.fromisoformat(p["known_at"])<when]
    return build(dict(payment_id=pid,as_of=when.isoformat(),maintenance=target["maintenance"],
                 contract=export["contract"],history=dict(complete_since=export["complete_since"],
                 bank=target["bank"],customer_ref=target["customer_ref"],attempts=prior)),when,amount,known)
