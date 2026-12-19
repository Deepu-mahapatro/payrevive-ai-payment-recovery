"""Local developer accounts or Clerk sessions, with a single configured ledger owner."""
import hashlib
import hmac
import os
import secrets
from functools import lru_cache
from time import time

from fastapi import HTTPException, Request
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from .store import database

import base64
import re


ORIGIN = os.getenv("WORKSPACE_ORIGIN", "http://127.0.0.1:8001").rstrip("/")
OWNER = os.getenv("CLERK_OWNER_ID", "").strip()
PUBLISHABLE = os.getenv("CLERK_PUBLISHABLE_KEY", "").strip()
if os.getenv("PAYREVIVE_AUTH","clerk") == "local":
    PUBLISHABLE = ""
    OWNER = ""
    ISSUER = ""
else:
    encoded = PUBLISHABLE.split("_",2)[-1]
    host = base64.b64decode(encoded + "="*(-len(encoded)%4),validate=True).decode()
    if not re.fullmatch(r"[A-Za-z0-9.-]+\$",host) or not PUBLISHABLE.startswith(("pk_test_","pk_live_")):
        raise RuntimeError("Invalid Clerk publishable key")
    ISSUER = "https://" + host[:-1]
    if os.getenv("CLERK_ISSUER","").rstrip("/") not in ("",ISSUER):
        raise RuntimeError("Clerk issuer must match the publishable key")
    if OWNER and not re.fullmatch("user_[A-Za-z0-9]+",OWNER):
        raise RuntimeError("CLERK_OWNER_ID must be the Clerk user ID from Settings")


class Credentials(BaseModel):
    username: str = Field(default="", max_length=60)
    email: str = Field(min_length=3, max_length=200, pattern=r"^[^@\s]+@[^@\s]+$")
    password: str = Field(min_length=12, max_length=256)


def token_hash(value):
    return hashlib.sha256(value.encode()).hexdigest()


def local_login(data, signup):
    email = data.email.strip().lower()
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        user = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        salt = user["salt"] if user else secrets.token_bytes(16)
        digest = hashlib.scrypt(data.password.encode(), salt=salt, n=32768, r=8,
                                p=1, maxmem=67108864)
        if signup:
            if user:
                raise HTTPException(409, "Account exists. Sign in instead.")
            owner = db.execute("SELECT count(*) FROM users").fetchone()[0] == 0
            db.execute("INSERT INTO users VALUES(?,?,?,?)", (email, salt, digest, owner))
            if data.username.strip():
                db.execute("INSERT INTO preferences VALUES (?,?,?,?)",
                           ("local:" + email, data.username.strip(), "Asia/Kolkata", "synthetic"))
        elif not user or not hmac.compare_digest(digest, user["digest"]):
            raise HTTPException(401, "Incorrect email or password.")
        token = secrets.token_urlsafe(32)
        db.execute("INSERT INTO sessions VALUES(?,?,?)", (token_hash(token), email, time()+28800))
        return token


@lru_cache
def clerk_keys():
    import jwt
    return jwt.PyJWKClient(ISSUER + "/.well-known/jwks.json", timeout=6)


def clerk_identity(token):
    import jwt
    try:
        key = clerk_keys().get_signing_key_from_jwt(token)
        claims = jwt.decode(token, key.key, algorithms=["RS256"], issuer=ISSUER,
                            options={"require": ["exp", "iat", "sub", "sid", "azp"]})
        if not re.fullmatch("user_[A-Za-z0-9]+", claims["sub"]) or not claims["sid"] or claims["azp"] != ORIGIN or claims.get("sts") == "pending":
            return None
        return ("clerk:" + claims["sub"], claims["sub"] == OWNER)
    except (jwt.PyJWTError, TypeError, ValueError):
        return None


async def identity(request: Request):
    if PUBLISHABLE:
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        return await run_in_threadpool(clerk_identity, token) if token else None
    with database() as db:
        user = db.execute(
            "SELECT users.email, owner FROM sessions JOIN users USING(email) WHERE token=? AND expires>?",
            (token_hash(request.cookies.get("pr_session", "")), time()),
        ).fetchone()
    return ("local:" + user["email"], bool(user["owner"])) if user else None
