"""Read-only local connectivity summary. Never prints credentials or payment IDs."""
import os
import sys
from pathlib import Path
from importlib.util import find_spec
import httpx
from dotenv import load_dotenv

root=Path(__file__).resolve().parents[1]
load_dotenv(root/'.env')
errors=[]
with httpx.Client(base_url="http://127.0.0.1:8001",timeout=8,trust_env=False) as client:
    try:
        home=client.get('/health')
        if home.status_code!=200 or home.json().get('status')!='healthy':
            errors.append('Health check failed')
        else:
            print('PASS  Local API health')
        for page in sorted((root/'frontend').glob('*.html')):
            response=client.get('/'+page.name)
            ok=response.status_code==200 and 'text/html' in response.headers.get('content-type','')
            print('PASS ' if ok else 'FAIL ',page.stem)
            if not ok:
                errors.append(page.name)
    except (httpx.HTTPError,ValueError):
        sys.exit('The local API is unavailable. Start bash start.sh in a separate terminal.')
missing=[name for name in ('xgboost','shap','sklearn','cloudpickle','cryptography') if not find_spec(name)]
print('Model and connection packages missing - '+', '.join(missing) if missing else 'PASS  Required package names found')
print('Development ledger settings present' if os.getenv('DATABASE_URL') else 'Standalone mode selected')
print('Check each private connection in Settings. This command makes no gateway calls.')
if errors or missing:
    sys.exit(1)
