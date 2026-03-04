"""Product endpoints - delegate to impl with token_info."""
import connexion
from openapi_server.openapi_server.models.product_create import ProductCreate
from openapi_server.openapi_server.models.product_update import ProductUpdate
from openapi_server.openapi_server.models.product_status import ProductStatus

from impl import products_impl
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


def create_product(body):
    auth = _require_auth()
    if isinstance(auth, tuple) and len(auth) == 2:
        uid, role = auth
    else:
        return auth
    if not isinstance(body, ProductCreate) and connexion.request.is_json:
        body = ProductCreate.from_dict(connexion.request.get_json())
    return products_impl.create_product(body, uid, role)


def get_product(id):
    auth = _require_auth()
    if isinstance(auth, tuple) and len(auth) == 2:
        uid, role = auth
    else:
        return auth
    return products_impl.get_product(id, uid, role)


def list_products(page=None, size=None, status=None, category=None):
    auth = _require_auth()
    if isinstance(auth, tuple) and len(auth) == 2:
        uid, role = auth
    else:
        return auth
    if status is not None and hasattr(status, 'value'):
        status = status.value
    return products_impl.list_products(page, size, status, category, uid, role)


def update_product(id, body):
    auth = _require_auth()
    if isinstance(auth, tuple) and len(auth) == 2:
        uid, role = auth
    else:
        return auth
    if not isinstance(body, ProductUpdate) and connexion.request.is_json:
        body = ProductUpdate.from_dict(connexion.request.get_json())
    return products_impl.update_product(id, body, uid, role)


def delete_product(id):
    auth = _require_auth()
    if isinstance(auth, tuple) and len(auth) == 2:
        uid, role = auth
    else:
        return auth
    return products_impl.delete_product(id, uid, role)
