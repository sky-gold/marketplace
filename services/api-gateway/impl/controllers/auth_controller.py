"""Auth endpoints - no token required."""
from impl import auth_impl


def auth_register(body):
    return auth_impl.auth_register(body)


def auth_login(body):
    return auth_impl.auth_login(body)


def auth_refresh(body=None):
    return auth_impl.auth_refresh(body)
