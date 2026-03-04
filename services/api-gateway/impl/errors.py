"""Contract error responses (OpenAPI ApiError)."""
from openapi_server.openapi_server.models.api_error import ApiError

ERRORS = {
    'PRODUCT_NOT_FOUND': (404, 'Product not found'),
    'PRODUCT_INACTIVE': (409, 'Product is not active'),
    'ORDER_NOT_FOUND': (404, 'Order not found'),
    'ORDER_LIMIT_EXCEEDED': (429, 'Order rate limit exceeded'),
    'ORDER_HAS_ACTIVE': (409, 'User already has an active order'),
    'INVALID_STATE_TRANSITION': (409, 'Invalid order state transition'),
    'INSUFFICIENT_STOCK': (409, 'Insufficient stock'),
    'PROMO_CODE_INVALID': (422, 'Promo code invalid, expired or exhausted'),
    'PROMO_CODE_MIN_AMOUNT': (422, 'Order amount below promo minimum'),
    'ORDER_OWNERSHIP_VIOLATION': (403, 'Order belongs to another user'),
    'VALIDATION_ERROR': (400, 'Validation error'),
    'ACCESS_DENIED': (403, 'Access denied'),
    'TOKEN_EXPIRED': (401, 'Token expired'),
    'TOKEN_INVALID': (401, 'Invalid token'),
    'REFRESH_TOKEN_INVALID': (401, 'Invalid refresh token'),
}


def api_error(error_code: str, details=None):
    """Return (ApiError, status_code) for contract errors."""
    if error_code not in ERRORS:
        status, message = 500, 'Internal error'
    else:
        status, message = ERRORS[error_code]
    err = ApiError(error_code=error_code, message=message, details=details)
    return err, status
