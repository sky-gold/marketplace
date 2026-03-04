"""Promo code endpoints."""
import connexion
from openapi_server.openapi_server.models.promo_code_create import PromoCodeCreate

from impl import promo_impl
from impl.errors import api_error


def _require_auth():
    token_info = connexion.context.get('token_info') or {}
    uid = token_info.get('uid')
    role = token_info.get('role', 'USER')
    if not uid:
        return api_error('TOKEN_INVALID')
    return uid, role


def create_promo_code(body):
    auth = _require_auth()
    if isinstance(auth, tuple) and len(auth) == 2:
        uid, role = auth
    else:
        return auth
    if not isinstance(body, PromoCodeCreate) and connexion.request.is_json:
        body = PromoCodeCreate.from_dict(connexion.request.get_json())
    return promo_impl.create_promo_code(body, uid, role)
