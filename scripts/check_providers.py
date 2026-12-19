"""Optional provider checks. No payment data or credentials are printed."""
import asyncio
import os
from dotenv import load_dotenv
import httpx
from app.workspace.store import ROOT
load_dotenv(ROOT/".env")
from app.workspace import auth, assistant

async def main():
    failed=False
    async with httpx.AsyncClient(timeout=25,headers={"User-Agent":"PayRevive-provider-check"}) as c:
        async def check(label,url,validate,secret=None):
            nonlocal failed
            try:
                c.cookies.clear()
                res=await c.get(url,headers={"Authorization":"Bearer "+secret} if secret else {})
                res.raise_for_status()
                payload=res.json()
                if not validate(payload):raise ValueError
                print("PASS",label)
                return payload
            except Exception as err:
                failed=True
                print("FAIL",label,getattr(getattr(err,"response",None),"status_code",type(err).__name__))
        if auth.PUBLISHABLE:
            public=await check("Clerk signing keys",auth.ISSUER+"/.well-known/jwks.json",lambda x:bool(x["keys"]))
            await check("Clerk Google sign-in",auth.ISSUER+"/v1/environment",lambda x:x["user_settings"]["social"]["oauth_google"]["authenticatable"] and "oauth_google" in x["auth_config"]["identification_strategies"])
            sk=os.getenv("CLERK_SECRET_KEY","").strip()
            if sk:
                trusted={(k.get("kid"),k.get("n")) for k in (public or {}).get("keys",[]) if k.get("n")}
                await check("Clerk server key matches this app", "https://api.clerk.com/v1/jwks",
                            lambda x:any((k.get("kid"),k.get("n")) in trusted for k in x["keys"]),sk)
            else:print("SKIP optional Clerk backend key. Sign-in uses public signing keys.")
        else:print("SKIP Clerk in local mode")
        if os.getenv("GROQ_API_KEY","").strip():
            try:
                result=await assistant.plan("Explain the payment flow",["stop"])
                if result[0]!="flow":raise ValueError
                print("PASS Groq response")
            except Exception as err:
                print("FAIL Groq",getattr(getattr(err,"response",None),"status_code",type(err).__name__))
                failed=True
        else:print("SKIP Groq. Set GROQ_API_KEY for AI queries.")
    return int(failed)
if __name__=="__main__":raise SystemExit(asyncio.run(main()))
