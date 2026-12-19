
"""Custom application exceptions."""


class PaymentRecoveryError(Exception):
    """Base exception for application errors."""


class ConfigurationError(PaymentRecoveryError):
    """Raised when application configuration is invalid."""


class ArtifactError(PaymentRecoveryError):
    """Base exception for artifact-related errors."""


class ArtifactNotFoundError(ArtifactError):
    """Raised when a required artifact is missing."""


class ArtifactIntegrityError(ArtifactError):
    """Raised when artifact integrity validation fails."""


class ArtifactLoadingError(ArtifactError):
    """Raised when an artifact cannot be loaded."""


class ModelCompatibilityError(ArtifactError):
    """Raised when model dependencies are incompatible."""


class FeatureValidationError(PaymentRecoveryError):
    """Raised when input features are invalid."""


class PreprocessingError(PaymentRecoveryError):
    """Raised when feature preprocessing fails."""


class InferenceError(PaymentRecoveryError):
    """Raised when model inference fails."""


class CalibrationError(PaymentRecoveryError):
    """Raised when probability calibration fails."""


class ConfidenceEvaluationError(PaymentRecoveryError):
    """Raised when confidence evaluation fails."""


class ExplainabilityError(PaymentRecoveryError):
    """Raised when explanation generation fails."""


class DiagnosisError(PaymentRecoveryError):
    """Raised when the diagnosis pipeline fails."""

class APIError(PaymentRecoveryError):
    """Base exception for API-related errors."""

    status_code = 500
    error_code = "INTERNAL_ERROR"
    default_message = "An internal error occurred."

    def __init__(self, message: str | None = None):
        self.message = message or self.default_message
        super().__init__(self.message)


class InvalidRequestError(APIError):
    """Raised when a business request is invalid."""

    status_code = 400
    error_code = "INVALID_REQUEST"
    default_message = "Invalid request."


class PaymentSignatureError(APIError):
    """Raised when payment signature verification fails."""

    status_code = 400
    error_code = "INVALID_PAYMENT_SIGNATURE"
    default_message = "Invalid payment signature."


class PaymentMismatchError(APIError):
    """Raised when payment verification data does not match."""

    status_code = 400
    error_code = "PAYMENT_DATA_MISMATCH"
    default_message = "Payment verification data mismatch."


class ResourceNotFoundError(APIError):
    """Raised when a requested resource does not exist."""

    status_code = 404
    error_code = "RESOURCE_NOT_FOUND"
    default_message = "Requested resource was not found."


class ResourceConflictError(APIError):
    """Raised when an operation conflicts with existing state."""

    status_code = 409
    error_code = "RESOURCE_CONFLICT"
    default_message = "The operation conflicts with existing state."


class PaymentGatewayError(APIError):
    """Raised when the payment gateway fails."""

    status_code = 502
    error_code = "PAYMENT_GATEWAY_ERROR"
    default_message = "Payment gateway is unavailable."


class ServiceUnavailableError(APIError):
    """Raised when a required service is unavailable."""

    status_code = 503
    error_code = "SERVICE_UNAVAILABLE"
    default_message = "Service is temporarily unavailable."


class PaymentGatewayTimeoutError(PaymentGatewayError):
    """Raised when a payment gateway request times out."""

    status_code = 504
    error_code = "PAYMENT_GATEWAY_TIMEOUT"
    default_message = "Payment gateway request timed out."
    
class MissingWebhookSignatureError(APIError):
    """Raised when the webhook signature is missing."""

    status_code = 400
    error_code = "MISSING_WEBHOOK_SIGNATURE"
    default_message = "Webhook signature is missing."


class InvalidWebhookSignatureError(APIError):
    """Raised when webhook signature verification fails."""

    status_code = 400
    error_code = "INVALID_WEBHOOK_SIGNATURE"
    default_message = "Invalid webhook signature."
    
class MissingWebhookEventIDError(APIError):
    """Raised when the webhook event ID is missing."""

    status_code = 400
    error_code = "MISSING_WEBHOOK_EVENT_ID"
    default_message = "Webhook event ID is missing."


class InvalidWebhookPayloadError(APIError):
    """Raised when the webhook payload is invalid."""

    status_code = 400
    error_code = "INVALID_WEBHOOK_PAYLOAD"
    default_message = "Invalid webhook payload."
    
class WebhookEventConflictError(APIError):
    """Raised when an event ID is reused with a different payload."""

    status_code = 409
    error_code = "WEBHOOK_EVENT_CONFLICT"
    default_message = "Webhook event ID conflicts with an existing event."
    
class RazorpayDataMappingError(APIError):
    """Raised when Razorpay returns invalid transaction data."""

    status_code = 502
    error_code = "RAZORPAY_DATA_MAPPING_ERROR"
    default_message = "Invalid transaction data received from Razorpay."


class OrderDataConflictError(APIError):
    """Raised when immutable order information conflicts."""

    status_code = 409
    error_code = "ORDER_DATA_CONFLICT"
    default_message = "Order information conflicts with the stored record."


class DatabasePersistenceError(APIError):
    """Raised when transaction data cannot be persisted."""

    status_code = 503
    error_code = "DATABASE_PERSISTENCE_ERROR"
    default_message = "Transaction data could not be persisted."
    
class PaymentDataConflictError(APIError):
    """Raised when immutable payment information conflicts."""

    status_code = 409
    error_code = "PAYMENT_DATA_CONFLICT"
    default_message = (
        "Payment information conflicts with the stored record."
    )
    
class WebhookProcessingError(APIError):
    """Raised when webhook processing must be retried."""

    status_code = 503
    error_code = "WEBHOOK_PROCESSING_ERROR"
    default_message = (
        "Webhook processing could not be completed."
    )


class WebhookAccountMismatchError(APIError):
    """Raised when the webhook account is not authorized."""

    status_code = 403
    error_code = "WEBHOOK_ACCOUNT_MISMATCH"
    default_message = (
        "Webhook account is not authorized."
    )


class WebhookPayloadTooLargeError(APIError):
    """Raised when the webhook payload exceeds its limit."""

    status_code = 413
    error_code = "WEBHOOK_PAYLOAD_TOO_LARGE"
    default_message = (
        "Webhook payload exceeds the permitted size."
    )