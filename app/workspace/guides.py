"""Small local retrieval index. Only curated workspace explanations can be returned."""
import re

# Keywords, applicable tools, explanation. No credentials, customer data or model conversation.
GUIDES = (
    ("bank history sample missing inputs features 1h", {"diagnosis","shap"},
     "Bank and method rates use terminal attempts in the preceding hour. A rate without a denominator stays unavailable."),
    ("customer history rate missing identity 30d", {"diagnosis","shap"},
     "Customer rates need a stable reference and 30 days of coverage. The failure count looks back seven days."),
    ("maintenance window amount bucket bands", {"diagnosis","shap"},
     "Use a confirmed calendar and amount thresholds. No maintenance record does not establish a maintenance-free window."),
    ("performance model accuracy confidence coverage", {"diagnosis","summary","simulation"},
     "Coverage measures how many failures received estimates. Accuracy requires known labels. An uncertain estimate still contributes to coverage."),
    ("eligibility eligible action thompson sampling", {"recovery","ranking"},
     "An action score is a policy draw for a context. It is different from the diagnosis confidence. Only permitted actions can compete."),
    ("posterior alpha beta feedback reward", {"feedback"},
     "Zero is an observed negative reward. An absent reward carries no learning signal. Synthetic updates stay inside the batch."),
    ("recovery revenue verified attribution captured", {"verified","recovery","summary"},
     "Check Outcomes for the execution, verification and attribution flags. A paid order stops further retries."),
    ("simulated simulation synthetic lab playground", {"simulation","ranking"},
     "The stake determines simulated value. The sampled feature row supplies the model inputs. Neither changes the gateway ledger."),
    ("secret keys credentials key 401", {"settings"},
     "Test IDs begin with rzp_test_ and Live IDs with rzp_live_. Keep the matching secret in the connection form. Never edit a prefix to switch modes."),
    ("webhooks webhook events notifications", {"settings"},
     "Optional payment notifications require the matching account and signed events. For local testing leave periodic refresh enabled."),
)

def retrieve(question,intent):
    words=set(re.findall(r"[a-z0-9]+",question.lower()))
    matches=[(len(words.intersection(tags.split())),body) for tags,tools,body in GUIDES if intent in tools]
    score,body=max(matches,default=(0,""))
    return [body] if score else []
