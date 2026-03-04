"""Bearer token validation for Connexion."""
import flask
from impl.auth_impl import validate_bearer


def info_from_bearerAuth(token):
    """
    Validate JWT and return token_info (uid, role) or None.
    Sets flask.g.auth_error to TOKEN_EXPIRED or TOKEN_INVALID for 401 handler.
    """
    if hasattr(flask, 'g'):
        flask.g.auth_error = None
    if not token:
        if hasattr(flask, 'g'):
            flask.g.auth_error = 'TOKEN_INVALID'
        return None
    try:
        info = validate_bearer(token)
        return info
    except ValueError as e:
        if hasattr(flask, 'g'):
            flask.g.auth_error = str(e)
        return None
