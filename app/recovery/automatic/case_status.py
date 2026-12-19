"""Describe stored Test decisions without authorizing any new action."""
from .config import MIN_CONFIDENCE


def explain(case):
    status = case["status"]
    cause = case["predicted_cause"]
    confidence = float(case["confidence"])
    if status == "MANUAL_REVIEW":
        if confidence < MIN_CONFIDENCE:
            reason = (f"At decision time, confidence was {confidence:.2%}, below the "
                      f"{MIN_CONFIDENCE:.0%} minimum for automatic selection.")
            if cause == "PERMANENT_DECLINE":
                reason += " Even above that threshold, a permanent decline stops retries."
            return reason
        return "No supported automatic checkout was selected. Review the original decision."
    if status == "STOPPED" and cause == "PERMANENT_DECLINE":
        return "The permanent decline policy stops retries."
    if status == "AWAITING_CUSTOMER":
        return "Customer authorization or verification of an existing receipt is required."
    if status == "RECONCILIATION_REQUIRED":
        return "Check the original order and receipt before any further payment."
    return ""
