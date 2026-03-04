"""Promo code creation (SELLER, ADMIN)."""
from datetime import datetime
from decimal import Decimal

from openapi_server.openapi_server.models.promo_code_response import PromoCodeResponse

from impl.db import get_db, PromoCode
from impl.errors import api_error


def create_promo_code(body, user_id: str, role: str):
    if role == 'USER':
        return api_error('ACCESS_DENIED')
    code = getattr(body, '_code', None) or getattr(body, 'code')
    discount_type = getattr(body, '_discount_type', None) or getattr(body, 'discount_type')
    if hasattr(discount_type, 'value'):
        discount_type = discount_type.value
    discount_value = getattr(body, '_discount_value', None) or getattr(body, 'discount_value')
    min_order_amount = getattr(body, '_min_order_amount', None) or getattr(body, 'min_order_amount')
    max_uses = getattr(body, '_max_uses', None) or getattr(body, 'max_uses')
    valid_from = getattr(body, '_valid_from', None) or getattr(body, 'valid_from')
    valid_until = getattr(body, '_valid_until', None) or getattr(body, 'valid_until')
    active = getattr(body, '_active', True)
    if hasattr(body, 'active'):
        active = body.active
    if isinstance(valid_from, str):
        valid_from = datetime.fromisoformat(valid_from.replace('Z', '+00:00'))
    if isinstance(valid_until, str):
        valid_until = datetime.fromisoformat(valid_until.replace('Z', '+00:00'))
    with get_db() as db:
        existing = db.query(PromoCode).filter(PromoCode.code == code).first()
        if existing:
            return api_error('VALIDATION_ERROR', details={'code': 'Already exists'})
        p = PromoCode(
            code=code,
            discount_type=discount_type,
            discount_value=Decimal(str(discount_value)),
            min_order_amount=Decimal(str(min_order_amount)),
            max_uses=max_uses,
            valid_from=valid_from,
            valid_until=valid_until,
            active=active,
        )
        db.add(p)
        db.flush()
        db.refresh(p)
        return PromoCodeResponse(
            id=str(p.id),
            code=p.code,
            discount_type=p.discount_type,
            discount_value=float(p.discount_value),
            min_order_amount=float(p.min_order_amount),
            max_uses=p.max_uses,
            current_uses=p.current_uses,
            valid_from=p.valid_from,
            valid_until=p.valid_until,
            active=p.active,
        ), 201
