"""Configure private keys on the operator's machine. Never log them."""
from getpass import getpass
import os
from pathlib import Path
import re
from dotenv import set_key
from app.workspace.store import ROOT
target=ROOT/".env"
if target.is_symlink():
    raise SystemExit("Use a regular .env in the project directory.")
print("Use freshly rotated secrets. Press Enter to leave a setting as it is.")
changes={}
for name,label,pattern in [
    ("GROQ_API_KEY","Groq API key",r"gsk_[A-Za-z0-9_-]+"),
    ("CLERK_SECRET_KEY","Optional Clerk development secret for backend verification",r"sk_test_[A-Za-z0-9_-]+"),
    ("CLERK_OWNER_ID","Optional Clerk owner ID for access to the original database",r"user_[A-Za-z0-9]+")]:
    value=getpass(label+" > ").strip()
    if not value:continue
    if not re.fullmatch(pattern,value):
        raise SystemExit("Unexpected format for "+name+". No changes saved.")
    changes[name]=value
if changes:
    os.umask(0o077)
    target.touch(mode=0o600,exist_ok=True)
    for k,v in changes.items():
        set_key(str(target),k,v,quote_mode="never")
    target.chmod(0o600)
    print("Updated local settings. Restart the workspace after verification.")
