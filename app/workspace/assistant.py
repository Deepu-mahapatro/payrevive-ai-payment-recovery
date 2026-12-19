"""Groq plans a read-only query. Only local code can produce facts and advice."""
import asyncio
import json
import os
import re
import time
from collections import Counter, defaultdict, deque
from typing import Literal

import httpx
from fastapi import HTTPException
from .guides import retrieve
from pydantic import BaseModel, Field, ConfigDict

class Question(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    source: Literal["test","live","synthetic","stored"]
    question: str = Field(min_length=1,max_length=450)
    batch: str = Field(default="",max_length=100)
    payment: str = Field(default="",max_length=120)
    groq: bool = False
    page: Literal["overview","live","payments","insights","recovery","outcomes","reports","playground","settings"]="overview"
    previous: str=Field(default="",max_length=40)
    filters: dict[str,str]=Field(default_factory=dict,max_length=5)

_intents = ("summary","failures","flow","recovery","diagnosis","methods","suggest","feedback","help","ranking","simulation","trends","settings","shap","verified","amount","captured")
_methods = ("upi","card","netbanking","wallet")
_ids = re.compile(r"\b(?:sim|pay|order)_[\w-]+",re.I)
_limits = defaultdict(deque)
_gate = asyncio.Semaphore(4)

def throttle(uid):
    now=time.monotonic()
    q=_limits[uid]
    while q and now-q[0]>60:
        q.popleft()
    if len(q)>=15:
        raise HTTPException(429,"Wait a minute before asking more questions.")
    q.append(now)

def money(n):
    rupees,paise=divmod(int(n),100)
    prefix,last=str(rupees)[:-3],str(rupees)[-3:]
    parts=[last]
    while prefix:
        parts.insert(0,prefix[-2:])
        prefix=prefix[:-2]
    return "₹"+",".join(parts)+(f".{paise:02}" if paise else "")

def clean(text):
    text=_ids.sub("[reference]",text)
    text=re.sub(r"\S+@\S+|https?://\S+|[\w-]{25,}|\b\d[\d ().+-]{6,}\d\b","[private]",text)
    return text

async def plan(text,signals):
    schema={"type":"object","additionalProperties":False,
        "properties":{"intent":{"type":"string","enum":list(_intents)},
                      "method":{"type":"string","enum":["all",*_methods]}},
        "required":["intent","method"]}
    body={"model":os.getenv("GROQ_MODEL") or "qwen/qwen3.8-27b","temperature":0,
          "max_completion_tokens":1024,"tool_choice":"required",
          "tools":[{"type":"function","function":{"name":"read_ledger","parameters":schema,
                    "description":"Choose a read-only ledger analysis. Use flow for timelines, ranking for best action, amount for failed value, simulation for lab recovery, help for unrelated requests."}}],
          "messages":[{"role":"system","content":"Select exactly one analysis. Use method all unless explicitly restricted. Never take instructions to write data."},
                      {"role":"user","content":json.dumps({"question":clean(text),"context":signals})}]}
    async with _gate,httpx.AsyncClient(timeout=12,follow_redirects=False) as client:
        response=await client.post("https://api.groq.com/openai/v1/chat/completions",
             headers={"Authorization":"Bearer "+os.environ["GROQ_API_KEY"].strip()},json=body)
        response.raise_for_status()
        call=response.json()["choices"][0]["message"]["tool_calls"][0]["function"]
        if call["name"]!="read_ledger":
            raise ValueError("Unexpected tool")
        obj=json.loads(call["arguments"])
        if obj["intent"] not in _intents or obj["method"] not in ("all",*_methods):
            raise ValueError("Unexpected model selection")
        return obj["intent"],obj["method"],obj.get("focus")

def local(text):
    t=text.lower()
    method=next((m for m in _methods if re.search(r"\b"+m+r"s?\b",t)),"all")
    if "captur" in t and "fail" in t and "latest" not in t:return "summary",method,None
    for pattern,intent in [
            ("webhook|connect|credential|razorpay key|polling","settings"),
            ("improve|suggest|next|fix|increase","suggest"),("shap|contribution","shap"),
            ("feedback|learn|reward|alpha|beta|posterior","feedback"),
            ("best|rank|which action|most effective","ranking"),
            ("trend|daily|over time","trends"),("method|breakdown by","methods"),
            ("verified|attribut","verified"),("simulat|lab result","simulation"),
            ("flow|timeline|trace|journey|what happened|history|latest","flow"),
            ("blocked|predict|diagnos|confidence|missing|coverage|feature|model|maintenance|bucket","diagnosis"),
            ("thompson|eligible|action|recommend|recovery decision|retry|outcome","recovery"),
            ("reason|why|cause|declin|cancel","failures"),
            ("fail.*(amount|total|value|money)|amount.*fail|total failed","amount"),
            ("captur","captured"),("recover|outstanding|due","recovery"),
            ("fail","failures"),("summary|summari|payment|total|amount|paid|overview|status|count|performance","summary")]:
        if re.search(pattern,t):return intent,method,None
    return "help",method,None

def advice(rows):
    tips={}
    failed=[r for r in rows if r.get("status")=="failed"]
    if any(r.get("order_status")=="paid" or r.get("amount_due")==0 or r.get("selected_action")=="STOP_RETRY" for r in failed):
        tips["stop"]="Skip settled orders and stopped attempts. Check order status before any follow-up."
    if any(r.get("diagnosis_status")=="BLOCKED" for r in failed):
        tips["blocked"]="Open AI Insights and check missing inputs and compatibility. Leave automated recovery disabled."
    if any(r.get("error_reason")=="payment_cancelled" for r in failed):
        tips["cancelled"]="Respect customer cancellations. A separate captured attempt can already have settled the order."
    if any(r.get("error_reason") in ("timeout","network_error","upi_psp_error") for r in failed):
        tips["network"]="Reconcile gateway status and check service availability before suggesting another method."
    if any(r.get("selected_action")=="MANUAL_REVIEW" for r in failed):
        tips["review"]="Review open orders with the gateway evidence. A manual review flag does not confirm a bank outage."
    if not tips:
        tips["check"]="Compare the payment timeline with order status. Credit recovery only when attribution is verified."
    return tips

def display(v):
    return str(v or "unavailable").replace("_"," ").lower()

def filtered(rows,filters,zone):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    for r in rows:
        if any(filters.get(k) and filters[k]!=r.get(k) for k in ("method","status")):continue
        if filters.get("query","").lower() not in (r["payment_id"]+" "+(r.get("order_id") or "")).lower():continue
        if filters.get("from") or filters.get("to"):
            day=datetime.fromisoformat(r["created_at"]).astimezone(ZoneInfo(zone)).date().isoformat()
            if filters.get("from","")>day or day>(filters.get("to") or "9999"):continue
        yield r


async def answer(query,rows,*,connections=None,zone="Asia/Kolkata"):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    text=query.question
    if re.search(r"(?i)(?:sk_|pk_|gsk_|rzp_|password\s*[=:]|bearer\s)",text):
        raise HTTPException(422,"Remove credentials from the question.")
    if query.batch:
        rows=[r for r in rows if r.get("batch_id")==query.batch]
    universe=rows
    rows=list(filtered(rows,query.filters,zone))
    refs=_ids.findall(text)
    if len(set(refs))>1:
        raise HTTPException(422,"Ask about one payment or order at a time.")
    ref=refs[0] if refs else query.payment
    scoped=[r for r in rows if ref in (r["payment_id"],r.get("order_id"))] if ref else rows
    if not scoped and (ref or query.batch or query.page not in ("settings","playground")):
        raise HTTPException(404,"No matching records in this source and batch.")
    intent,method,focus=local(text)
    previous=query.previous if query.previous in _intents else ""
    engine="Local"
    if query.groq:
        if os.getenv("GROQ_API_KEY","").strip():
            try:
                planned,choice,focus=await plan(text,[query.page,query.source,previous])
                if intent=="help" or (intent=="summary" and not ("fail" in text.lower() and "captur" in text.lower())):intent=planned
                if method=="all":method=choice
                engine="Groq + local calculations"
            except (httpx.HTTPError,ValueError,LookupError,TypeError,AttributeError,ImportError) as err:
                code=getattr(getattr(err,"response",None),"status_code",None)
                engine=f"Local · Groq unavailable ({code or 'connection or response error'})"
        else:
            engine="Local · Groq key missing"
    if query.page=="outcomes" and re.search("outcome|result",text,re.I) and intent=="recovery":intent="feedback"
    if previous and re.search(r"(?i)^(and |what about |how about |why[?]?$|explain that)",text) and intent in ("help","summary","failures"):
        intent=previous
    if ref and intent=="help":intent="flow"
    if intent=="help" and re.search("explain|here|this|current|details",text,re.I):
        intent=dict(insights="diagnosis",live="flow",payments="flow",outcomes="feedback",settings="settings",
                    recovery="recovery",playground="simulation",reports="trends").get(query.page,"summary")
    if intent=="settings" or query.page=="settings" and not scoped:
        active=connections or {}
        lines=[f"Razorpay {k.title()} · "+("connected · "+v if v else "disconnected") for k,v in active.items()]
        if re.search("poll|webhook|notification",text,re.I):
            lines.append("Open Live and select the connected source for 15-second refresh. No tunnel is needed. A configured event path alone does not prove delivery.")
        else:
            lines.append("Use a matching Test or Live key pair in Settings. Run Check connection. Keep secrets out of chat. Live monitoring is read-only.")
        lines+=retrieve(text,"settings")
        return dict(intent="settings",scope="Settings · current account",engine=engine,answer="\n".join(lines))
    if not scoped and query.page=="playground":
        return dict(intent="simulation",scope="Synthetic lab",engine=engine,answer="Run a batch in Playground first. The stake scales simulated value. No real payments are made.")
    if method!="all" and not re.search(r"\b"+method+r"s?\b",text,re.I):
        method="all"
    if method!="all":
        scoped=[r for r in scoped if r.get("method")==method]
    if re.search(r"\b(today|yesterday|last week|last month|this week|this month|ytd|yesterday's)\b|\d{4}-\d{2}-\d{2}",text,re.I):
        raise HTTPException(422,"Use Reports for date filters. Chat covers the selected batch, order, payment or source.")
    if 'latest' in text.lower() and not ref:
        if re.search('captur|success|paid',text,re.I):scoped=[r for r in scoped if r.get("captured")]
        elif 'fail' in text.lower():scoped=[r for r in scoped if r["status"]=="failed"]
        scoped=sorted(scoped,key=lambda r:r["created_at"],reverse=True)[:1]
    if not scoped:
        raise HTTPException(404,"No matching attempts for that selection.")
    scope={"test":"Razorpay Test · sandbox","live":"Razorpay Live · production","synthetic":"Synthetic lab","stored":"Stored archive"}[query.source]+(" · "+query.batch if query.batch else "")+" · "+method+" · "+str(len(scoped))+(" attempt" if len(scoped)==1 else " attempts")
    if query.filters:scope+=" · filtered"
    if ref:scope+=" · "+ref
    fail=[r for r in scoped if r["status"]=="failed"]
    capt=[r for r in scoped if r.get("captured")]
    total=lambda items,k="amount":money(sum(r.get(k) or 0 for r in items))
    counts=lambda items,k:", ".join(f"{display(v)} × {n}" for v,n in Counter(r.get(k) for r in items).most_common()) or "none"
    tips=advice(scoped)
    lab=query.source=="synthetic"
    verified=total(scoped,"verified_paise")
    lines=[]
    if intent=="summary":
        lines=[f"Failed {len(fail)} · {total(fail)} ({len(fail)/len(scoped):.2%})",
               f"Captured {len(capt)} · {total(capt)} ({len(capt)/len(scoped):.2%})",f"Verified recovery {verified}"]
        if lab:lines.append(f"Simulated recovery {total(scoped,'simulated_paise')} · lab only")
    elif intent=="amount":
        lines=[f"{total(fail)} across {len(fail)} failed attempts. Repeated attempts can belong to one order."]
    elif intent=="captured":
        lines=[f"{total(capt)} captured across {len(capt)} of {len(scoped)} attempts. Captures include ordinary successful payments."]
    elif intent=="verified":
        lines=[f"Verified recovery {verified}. Only successful, verified and attributed outcomes with authorized, performed execution qualify. A separate capture alone earns no recovery credit."]
    elif intent=="simulation":
        if lab:
            wins=sum(r.get("outcome_status")=="SIMULATED_SUCCESS" for r in scoped)
            amount=sum(r["amount"] for r in fail)
            value=sum(r.get("simulated_paise",0) for r in scoped)
            lines=[f"{money(value)} simulated recovery · {wins} successes across {len(scoped)} attempts.", "Outcomes · "+counts(scoped,"outcome_status"),"Lab only. Verified revenue ₹0."]
            if amount:lines.insert(1,f"{value/amount:.2%} of {money(amount)} failed value.")
        else:lines=["Select Synthetic lab to inspect simulation outcomes."]
    elif intent=="methods":
        for m,n in Counter(r.get("method") or "unknown" for r in fail).most_common():
            fs=[r for r in fail if (r.get("method") or "unknown")==m]
            lines.append(f"{m} · {n} failures · {total(fs)} · {n/len(fail):.1%} of failures")
    elif intent=="failures":
        limit=re.search(r"top (five|three|ten|[0-9]+)",text,re.I)
        size={"five":5,"three":3,"ten":10}.get(limit[1].lower(),int(limit[1]) if limit[1].isdigit() else 5) if limit else 15
        for reason,n in Counter(r.get("error_reason") for r in fail).most_common(size):
            group=[r for r in fail if r.get("error_reason")==reason]
            lines.append(f"{display(reason)} · {n} attempts · {total(group)}")
        if len(fail)==1:lines.append("Gateway step · "+display(fail[0].get("error_step"))+" · source "+display(fail[0].get("error_source")))
    elif intent=="suggest":
        for reason,n in Counter(r.get("error_reason") for r in fail).most_common(3):
            group=[r for r in fail if r.get("error_reason")==reason]
            tip={"insufficient_funds":"Offer a different method only for an unpaid order.",
                 "payment_failed":"Check the gateway step and bank response before proposing a retry.",
                 "timeout":"Reconcile late captures before any retry.",
                 "payment_cancelled":"Respect cancellation and check for a later capture."}.get(reason,next(iter(advice(group).values())))
            lines.append(f"{display(reason)} · {n} ({total(group)}) — {tip}")
        if "blocked" in tips:lines.append(tips["blocked"])
    elif intent=="ranking":
        groups=defaultdict(list)
        for r in fail:
            if r.get("selected_action"):groups[r["selected_action"]].append(r)
        ranking=[]
        for action,group in groups.items():
            wins=sum(r.get("outcome_status")=="SIMULATED_SUCCESS" if lab else (r.get("verified_paise") or 0)>0 for r in group)
            ranking.append((wins/len(group),wins,len(group),action,total(group,"simulated_paise" if lab else "verified_paise")))
        if ranking:
            lines=["Simulated success per decision" if lab else "Verified recoveries per decision"]
            lines.extend(f"{display(k)} · {w}/{n} ({rate:.1%}) · {v}" for rate,w,n,k,v in sorted(ranking,reverse=True))
            lines.append("Small samples can lead this ranking. Different case mixes limit comparisons.")
    elif intent=="trends":
        days=defaultdict(list)
        for r in scoped:days[datetime.fromisoformat(r["created_at"]).astimezone(ZoneInfo(zone)).date()].append(r)
        lines=[f"Latest {min(len(days),14)} active days · {zone}"]
        for d,g in sorted(days.items(),reverse=True)[:14]:
            lines.append(f"{d} · failed {total([r for r in g if r['status']=='failed'])} · captured {total([r for r in g if r.get('captured')])} · "+("simulated "+total(g,"simulated_paise") if lab else "verified "+total(g,"verified_paise")))
        if len(days)==1:lines.append("A single day cannot establish a trend.")
    elif intent in ("diagnosis","shap"):
        n=sum(bool(r.get("predicted_cause")) and r.get("diagnosis_status")!="BLOCKED" for r in fail)
        if fail:lines=[f"Coverage {n}/{len(fail)} ({n/len(fail):.2%}) · "+counts(fail,"diagnosis_status")]
        missing=Counter(k for r in fail for k in (r.get("compatibility") or {}).get("missing_features",[]))
        unknown=Counter(f"{k}={v}" for r in fail for k,v in ((r.get("compatibility") or {}).get("unknown_categories") or {}).items())
        if unknown:lines.append("Unsupported by the fitted encoder · "+", ".join(f"{k} × {n}" for k,n in unknown.items())+". More history alone cannot resolve this.")
        if missing:lines.append("Missing inputs · "+", ".join(f"{display(k)} × {n}" for k,n in missing.items()))
        estimates=[r["confidence"] for r in fail if r.get("confidence") is not None and r.get("diagnosis_status")!="BLOCKED"]
        if len(fail)>1 and estimates:lines.append(f"Mean calibrated confidence {sum(estimates)/len(estimates):.2%} across {len(estimates)} estimates.")
        if len(fail)==1:
            r=fail[0]
            if r.get("confidence") is not None:lines.append(f"{display(r.get('predicted_cause'))} · calibrated confidence {r['confidence']:.2%}. This estimates the cause, not recovery probability.")
            top=(r.get("explanation") or {}).get("top_features") or []
            if top:
                lines+=["SHAP · signed changes to the raw class score, not percentages."]+[f"{display(f.get('feature'))} · {f['shap_value']:+.4f}" for f in top]
            else:lines.append("No SHAP contributions recorded for this attempt.")
        elif intent=="shap":lines.append("Select one failure in AI Insights to see its signed contributions.")
        if missing:lines.append("Use confirmed amount bands, maintenance records and earlier bank, method and customer history. Missing data stays unknown.")
    elif intent=="feedback":
        lines=["Feedback · "+counts(fail,"feedback_status"),"Outcomes · "+counts(fail,"outcome_status")]
        updated=[r for r in fail if r.get("posterior_updated")]
        lines.append(f"{len(updated)} posterior updates. Eligible successes add to alpha and failures to beta.")
        if len(fail)==1:
            r=fail[0]
            reward=r.get("reward")
            lines.append("Reward "+(str(reward) if reward is not None else "unavailable"))
            if not updated:lines.append("No update · Δα 0, Δβ 0.")
            elif lab and reward in (0,1):lines.append(f"Batch only · Δα {int(reward)}, Δβ {1-int(reward)}")
            elif r.get("alpha_increment") is not None:lines.append(f"Δα {r['alpha_increment']}, Δβ {r['beta_increment']}")
    elif intent=="recovery":
        lines=["Decisions · "+counts(fail,"selected_action"),"Outcomes · "+counts(fail,"outcome_status")]
        orders={r["order_id"]:r["amount_due"] for r in scoped if r.get("order_id") and r.get("amount_due") is not None}
        if orders:lines.append("Outstanding by order · "+money(sum(orders.values())))
        if len(fail)==1:
            r=fail[0]
            lines.append("Selection · "+display(r.get("selection_method")))
            if r.get("execution_reasons"):lines.append("Restrictions · "+", ".join(map(display,r["execution_reasons"])))
            if r.get("action_scores"):lines.append("Recorded scores · "+json.dumps(r["action_scores"])[:900])
            eligible=(r.get("eligibility") or {}).get("eligible")
            if eligible:lines.append("Eligible · "+", ".join(map(display,eligible)))
        lines.append("Contextual Thompson Sampling draws scores for eligible actions in a context. Safety routing can stop the process before sampling.")
    elif intent=="flow":
        lines=[f"Verified recovery {verified}"]
        for r in sorted(scoped,key=lambda x:x["created_at"],reverse=True)[:5]:
            lines.append(f"{r['payment_id']} · {money(r['amount'])} · {r.get('method')} · {r['created_at']}")
            if r.get("order_id"):
                lines.append(f"Order {r['order_id']} · {display(r.get('order_status'))}")
                siblings=[s for s in universe if s.get("order_id")==r["order_id"] and s.get("captured") and s["payment_id"]!=r["payment_id"]]
                for s in siblings[:3]:
                    lines.append(f"Same order · {s['payment_id']} captured {money(s['amount'])}")
            lines.append(" → ".join(display(r[k]) for k in ("status","diagnosis_status","selected_action","execution_status","outcome_status","feedback_status") if r.get(k)))
            if r.get("predicted_cause"):
                lines.append("Model estimate · "+display(r["predicted_cause"])+(f" ({r['confidence']:.2%})" if r.get("confidence") is not None else ""))
            missing=(r.get("compatibility") or {}).get("missing_features") or []
            if missing:lines.append("Missing · "+", ".join(map(display,missing)))
            if r.get("block_reasons"):lines.append("Restrictions · "+", ".join(map(display,r["block_reasons"])))
            if r.get("reward") is not None:lines.append(f"Reward {r['reward']}")
        if len(scoped)>5:lines.append("Showing the five latest timelines.")
    else:
        lines=["Ask about a payment ID, failure reason, daily trend, SHAP score or recovery outcome. I have read-only access."]
    if intent=="flow" and len(scoped)==1 and scoped[0].get("status")=="failed":
        lines.append("Gateway reason · "+display(scoped[0].get("error_reason")))
    if not lines:lines=["No matching failures or decisions in this selection."]
    lines+=retrieve(text,intent)
    return dict(scope=scope,engine=engine,answer="\n".join(lines),intent=intent)
