"""Trusted local point-in-time feature evidence. Never use training rows as merchant data."""
import json
import os
import re
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from app.core.exceptions import FeatureValidationError
from app.features.feature_schema import build_feature_schema
from .store import ROOT


def supplement(payment_id, amount, created, features, *, binding=None):
    if not re.fullmatch(r"pay_[A-Za-z0-9]+",payment_id):
        return None
    path = Path(os.environ.get("PAYREVIVE_STATE",ROOT/".workspace"))/"evidence"/(payment_id+".json")
    if binding is not None:
        if not re.fullmatch("[0-9a-f]{64}",binding):
            raise ValueError("Invalid connection")
        path=path.parent/binding/path.name
    if not path.is_file():
        from .history import from_export
        snapshot=from_export(path.parent/"history.json",payment_id,created,amount,features)
        if not snapshot:
            return None
        item=dict(features=snapshot,source="history export",payment_time=created.isoformat(),
                  as_of=created.isoformat(),payment_id=payment_id,amount_paise=amount)
    else:
        item = json.loads(path.read_text(encoding="utf-8"))
    event = datetime.fromisoformat(item["payment_time"])
    cutoff = datetime.fromisoformat(item["as_of"])
    if (item["payment_id"] != payment_id or item["amount_paise"] != amount
            or event != created or cutoff > created or not item["source"].strip()):
        raise ValueError("Evidence does not match payment or uses later observations")
    try:
        if "features" not in item:
            from .history import build
            item["features"]=build(item,created,amount,features)
        complete = build_feature_schema(item["features"]).to_model_input()
    except FeatureValidationError as error:
        raise ValueError("Evidence does not meet model contract") from error
    if any(value is not None and complete.get(key)!=value for key,value in features.items()):
        raise ValueError("Evidence conflicts with recorded features")
    return complete


@lru_cache(maxsize=1)
def model_tag():
    import hashlib
    manifests=sorted((ROOT/'artifacts/metadata').glob('*_artifact_manifest.json'))
    return hashlib.sha256(b''.join(p.read_bytes() for p in manifests)).hexdigest()


def infer(payment_id, features):
    from app.services.diagnosis_service import diagnosis_service
    return diagnosis_service.diagnose_features(payment_id,features).to_dict()


def enrich(binding, rows, *, sandbox=False, linked=False, readonly=False):
    """Recompute only when trusted evidence changes. Never trigger a payment action."""
    from datetime import timezone
    import hashlib
    from .store import database
    for row in rows:
        if not row.get("assessment_only"):
            continue
        pid=row["payment_id"]
        try:
            features=supplement(pid,row["amount"],datetime.fromisoformat(row["created_at"]),
                                row["features"],binding=binding)
            if not features and linked:
                features=supplement(pid,row["amount"],datetime.fromisoformat(row["created_at"]),row["features"])
            if not features:
                if sandbox:
                    from .history import observed
                    from app.ml.feature_engineering import RAW_FEATURES
                    data,samples=observed(datetime.fromisoformat(row["created_at"]),row["amount"],row["features"],row,rows)
                    row.update(features=data,samples=samples,feature_origin="Test observations · IST, Monday first",
                               compatibility={"missing_features":[k for k in RAW_FEATURES if data.get(k) is None]})
                continue
        except (KeyError,TypeError,ValueError,AttributeError,OSError,OverflowError):
            row["block_reasons"]=["INVALID_PAYMENT_EVIDENCE"]
            continue
        fingerprint=hashlib.sha256((model_tag()+json.dumps(features,sort_keys=True)).encode()).hexdigest()
        with database() as db:
            saved=db.execute("SELECT result FROM gateway_diagnoses WHERE binding=? AND pid=? AND fingerprint=?",
                             (binding,pid,fingerprint)).fetchone()
        if saved:
            result=json.loads(saved[0])
        elif readonly:
            continue
        else:
            try:
                result=infer(pid,features)
                result["recorded"]=datetime.now(timezone.utc).isoformat()
                if result.get("diagnosis"):
                    with database() as db:
                        db.execute("INSERT OR REPLACE INTO gateway_diagnoses VALUES(?,?,?,?)",
                                   (binding,pid,fingerprint,json.dumps(result,allow_nan=False)))
            except Exception:
                row.update(features=features,compatibility={},block_reasons=["MODEL_RUNTIME_UNAVAILABLE"])
                continue
        diagnosis=result.get("diagnosis") or {}
        row.update(features=features,compatibility=result.get("compatibility") or {},
                   diagnosis_status=result["diagnosis_status"],block_reasons=result.get("block_reasons") or [],
                   diagnosis_ms=result.get("latency_ms"),predicted_at=result["recorded"])
        if diagnosis.get("predicted_cause"):
            row.update({key:diagnosis.get(key) for key in ("predicted_cause","model_version","confidence","explanation")})
            row["prediction_id"]="review-"+hashlib.sha256((binding+pid+fingerprint).encode()).hexdigest()[:20]
            row["assessment_only"]=False
            row["read_only_review"]=True
            if row.get("selected_action")=="MANUAL_REVIEW":
                row.update(execution_reasons=["READ_ONLY_REVIEW"],decision_evidence={"reason":"Manual review only"})

    explain_partial(rows)


@lru_cache(maxsize=1)
def categories():
    from app.ml.runtime import initialize_ml_runtime, get_model_registry
    from app.ml.preprocessor import get_fitted_categories
    initialize_ml_runtime()
    return get_fitted_categories(get_model_registry().get_artifacts().preprocessor)


def explain_partial(rows):
    pending=[row for row in rows if row.get("assessment_only") and row.get("compatibility",{}).get("missing_features")]
    if not pending:
        return
    try:
        fitted=categories()
    except Exception:
        for row in pending:
            row["category_check"]="Model category check unavailable"
        return
    for row in pending:
        unknown={k:v for k,v in row["features"].items() if k in fitted and v is not None and v not in fitted[k]}
        compat=row["compatibility"]
        compat.update(available_feature_count=14-len(compat["missing_features"]),required_feature_count=14,
                      unknown_categories=unknown,is_compatible=False)
        if unknown and "UNKNOWN_ML_CATEGORIES" not in row["block_reasons"]:
            row["block_reasons"].append("UNKNOWN_ML_CATEGORIES")
