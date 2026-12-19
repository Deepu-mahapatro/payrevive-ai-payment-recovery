"""Per-connection, read-only gateway notifications."""
import hashlib
import hmac
import json
import re
import secrets
import time
from fastapi import HTTPException
from . import gateway
from .store import database

ROUTE = re.compile(r"/gateway/events/[a-f0-9]{48}")


def initialize():
    with database() as db:
        db.executescript("""
          CREATE TABLE IF NOT EXISTS hooks(
            binding TEXT PRIMARY KEY REFERENCES connections(binding) ON DELETE CASCADE,
            token TEXT UNIQUE, encrypted BLOB, received REAL);
          CREATE TABLE IF NOT EXISTS receipts(
            token TEXT, digest TEXT, PRIMARY KEY(token,digest));
        """)


def settings(uid):
    with database() as db:
        return {row['mode']:dict(path='/gateway/events/'+row['token'],received=row['received'])
                for row in db.execute("""SELECT mode,token,received FROM connections
                  JOIN hooks USING(binding) WHERE uid=?""",(uid,))}


def setup(uid,mode):
    binding,_,_=gateway.credentials(uid,mode)
    token,secret=secrets.token_hex(24),secrets.token_hex(24)
    encoded=gateway.vault().encrypt(json.dumps([binding,token,secret]).encode())
    with database() as db:
        db.execute('BEGIN IMMEDIATE')
        if not db.execute('SELECT 1 FROM connections WHERE binding=? AND uid=? AND mode=?',
                          (binding,uid,mode)).fetchone():
            raise HTTPException(409,'Connection changed. Reload Settings.')
        db.execute('INSERT OR REPLACE INTO hooks VALUES(?,?,?,NULL)',(binding,token,encoded))
    return dict(path='/gateway/events/'+token,secret=secret)


async def receive(request,token):
    with database() as db:
        record=db.execute("""SELECT uid,mode,binding,encrypted_hook FROM connections JOIN
          (SELECT binding,encrypted AS encrypted_hook FROM hooks WHERE token=?) USING(binding)""",
                          (token,)).fetchone()
    if not record:
        raise HTTPException(404,'Unknown connection.')
    binding,issued,secret=json.loads(gateway.vault().decrypt(record['encrypted_hook']))
    if binding!=record['binding'] or issued!=token:
        raise HTTPException(403,'Connection mismatch.')
    raw=bytearray()
    async for chunk in request.stream():
        if len(raw)+len(chunk)>524288:
            raise HTTPException(413,'Event too large.')
        raw.extend(chunk)
    signature=request.headers.get('x-razorpay-signature','')
    expected=hmac.new(secret.encode(),raw,hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected.encode(),signature.encode()):
        raise HTTPException(403,'Invalid signature.')
    digest=hashlib.sha256(raw).hexdigest()
    with database() as db:
        if db.execute('SELECT 1 FROM receipts WHERE token=? AND digest=?',(token,digest)).fetchone():
            return {'duplicate':True}
    try:
        event=json.loads(raw)
        if event['event'] not in ('payment.failed','payment.captured','payment.authorized'):
            return {'ignored':True}
        pid=event['payload']['payment']['entity']['id']
        if not re.fullmatch('pay_[a-zA-Z0-9]+',pid):
            raise ValueError()
    except (ValueError,TypeError,KeyError):
        raise HTTPException(422,'Malformed payment event.')
    uid,mode=record['uid'],record['mode']
    current,key,password=gateway.credentials(uid,mode)
    if current!=binding:
        raise HTTPException(409,'Connection changed.')
    payment=await gateway.call(mode,key,password,'payments/'+pid)
    if payment.get('id')!=pid:
        raise HTTPException(409,'Payment mismatch.')
    if payment.get('currency')!='INR':
        return {'ignored':True}
    orders={}
    oid=payment.get('order_id')
    if oid and re.fullmatch('order_[a-zA-Z0-9]+',oid):
        order=await gateway.call(mode,key,password,'orders/'+oid)
        if order.get('id')!=oid or order.get('currency')!='INR':
            raise HTTPException(409,'Order mismatch.')
        orders[oid]=order
    gateway.cache(uid,mode,binding,[payment],orders)
    with database() as db:
        db.execute('INSERT OR IGNORE INTO receipts VALUES(?,?)',(token,digest))
        db.execute('UPDATE hooks SET received=? WHERE token=?',(time.time(),token))
    return {'received':True}
