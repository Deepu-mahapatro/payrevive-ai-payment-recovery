"""Registers all SQLAlchemy database models."""

from app.db.models.task_execution import TaskExecution
from app.db.models.order import Order
from app.db.models.payment import Payment
from app.db.models.webhook_event import WebhookEvent
from app.db.models.payment_downtime import PaymentDowntime
from app.db.models.task_outbox import TaskOutbox
from app.db.models.prediction import Prediction
from app.db.models.recovery_decision import RecoveryDecision
from app.db.models.recovery_execution import RecoveryExecution
from app.db.models.recovery_outcome import RecoveryOutcome
from app.db.models.recovery_feedback import RecoveryFeedback

__all__ = [
    "Order",
    "Payment",
    "WebhookEvent",
    "PaymentDowntime",
    "TaskOutbox",
    "TaskExecution",
    "Prediction",
    "RecoveryDecision",
    "RecoveryExecution",
    "RecoveryOutcome",
    "RecoveryFeedback",
]