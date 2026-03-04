"""Order endpoints - delegate to impl with token_info."""
import connexion
from openapi_server.openapi_server.models.order_create import OrderCreate
from openapi_server.openapi_server.models.order_update import OrderUpdate

from impl import orders_impl
from impl.errors import api_error


def _get_user():
    token_info = connexion.context.get('token_info') or {}
    uid = token_info.get('uid')
    role = token_info.get('role', 'USER')
    return uid, role


def _require_auth():
    uid, role = _get_user()
    if not uid:
        return api_error('TOKEN_INVALID')
    return uid, role


def create_order(body):
    auth = _require_auth()
    if isinstance(auth, tuple) and len(auth) == 2:
        uid, role = auth
    else:
        return auth
    return orders_impl.create_order(body, uid, role)


def get_order(id):
    auth = _require_auth()
    if isinstance(auth, tuple) and len(auth) == 2:
        uid, role = auth
    else:
        return auth
    return orders_impl.get_order(id, uid, role)


def update_order(id, body):
    auth = _require_auth()
    if isinstance(auth, tuple) and len(auth) == 2:
        uid, role = auth
    else:
        return auth
    return orders_impl.update_order(id, body, uid, role)


def cancel_order(id):
    auth = _require_auth()
    if isinstance(auth, tuple) and len(auth) == 2:
        uid, role = auth
    else:
        return auth
    return orders_impl.cancel_order(id, uid, role)
