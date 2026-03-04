"""Order business logic: create, update, cancel."""
import os
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from openapi_server.openapi_server.models.api_error import ApiError
from openapi_server.openapi_server.models.order_response import OrderResponse
from openapi_server.openapi_server.models.order_item_response import OrderItemResponse
from openapi_server.openapi_server.models.order_status import OrderStatus

from impl.db import get_db, Product, Order, OrderItem, PromoCode, UserOperation
from impl.errors import api_error

ORDER_RATE_LIMIT_MINUTES = int(os.environ.get('ORDER_RATE_LIMIT_MINUTES', '5'))


def _order_status(s: str):
    return getattr(OrderStatus, s, OrderStatus(s))


def _order_to_response(o: Order) -> OrderResponse:
    items = [
        OrderItemResponse(id=str(i.id), product_id=str(i.product_id), quantity=i.quantity, price_at_order=float(i.price_at_order))
        for i in o.items
    ]
    return OrderResponse(
        id=str(o.id),
        user_id=str(o.user_id),
        status=_order_status(o.status),
        total_amount=float(o.total_amount),
        discount_amount=float(o.discount_amount),
        items=items,
        created_at=o.created_at,
        updated_at=o.updated_at,
    )


def _apply_promo(db, total: Decimal, promo_code_str: str):
    """Return (discount_amount, promo_code_id) or raise api_error tuple."""
    if not promo_code_str:
        return Decimal('0'), None
    promo = db.query(PromoCode).filter(PromoCode.code == promo_code_str).first()
    if not promo or not promo.active or promo.current_uses >= promo.max_uses:
        return api_error('PROMO_CODE_INVALID')
    now = datetime.utcnow()
    if promo.valid_from and now < promo.valid_from:
        return api_error('PROMO_CODE_INVALID')
    if promo.valid_until and now > promo.valid_until:
        return api_error('PROMO_CODE_INVALID')
    if total < promo.min_order_amount:
        return api_error('PROMO_CODE_MIN_AMOUNT')
    if promo.discount_type == 'PERCENTAGE':
        discount = total * promo.discount_value / 100
        if discount > total * Decimal('0.7'):
            discount = total * Decimal('0.7')
    else:
        discount = min(promo.discount_value, total)
    return discount, promo.id


def create_order(body, user_id: str, role: str):
    if role == 'SELLER':
        return api_error('ACCESS_DENIED')
    from openapi_server.openapi_server.models.order_create import OrderCreate
    if not isinstance(body, OrderCreate):
        import connexion
        body = OrderCreate.from_dict(connexion.request.get_json())
    items = body.items or []
    promo_code_str = getattr(body, '_promo_code', None) or getattr(body, 'promo_code', None)
    user_uuid = UUID(user_id) if isinstance(user_id, str) else user_id

    with get_db() as db:
        # 1. Rate limit CREATE_ORDER
        last_op = db.query(UserOperation).filter(
            UserOperation.user_id == user_uuid,
            UserOperation.operation_type == 'CREATE_ORDER'
        ).order_by(UserOperation.created_at.desc()).first()
        if last_op:
            delta = (datetime.utcnow() - last_op.created_at.replace(tzinfo=None)).total_seconds()
            if delta < ORDER_RATE_LIMIT_MINUTES * 60:
                return api_error('ORDER_LIMIT_EXCEEDED')

        # 2. Active order check
        active = db.query(Order).filter(
            Order.user_id == user_uuid,
            Order.status.in_(['CREATED', 'PAYMENT_PENDING'])
        ).first()
        if active:
            return api_error('ORDER_HAS_ACTIVE')

        # 3. Validate products (exist, ACTIVE)
        product_ids = []
        for item in items:
            pid = item.product_id
            product_ids.append(UUID(pid) if isinstance(pid, str) else pid)
        products = {str(p.id): p for p in db.query(Product).filter(Product.id.in_(product_ids)).all()}
        for item in items:
            pid = str(item.product_id) if hasattr(item.product_id, 'hex') else item.product_id
            if pid not in products:
                return api_error('PRODUCT_NOT_FOUND')
            if products[pid].status != 'ACTIVE':
                return api_error('PRODUCT_INACTIVE')

        # 4. Stock check
        insufficient = []
        for item in items:
            pid = str(item.product_id) if hasattr(item.product_id, 'hex') else item.product_id
            qty = item.quantity
            if products[pid].stock < qty:
                insufficient.append({'product_id': pid, 'requested': qty, 'available': products[pid].stock})
        if insufficient:
            return api_error('INSUFFICIENT_STOCK', details={'items': insufficient})

        # 5–8: reserve stock, snapshot prices, total, promo, save
        total = Decimal('0')
        order_items_data = []
        for item in items:
            pid = str(item.product_id) if hasattr(item.product_id, 'hex') else item.product_id
            qty = item.quantity
            p = products[pid]
            p.stock -= qty
            price_at = p.price
            total += price_at * qty
            order_items_data.append((pid, qty, price_at))

        discount_amount = Decimal('0')
        promo_code_id = None
        if promo_code_str:
            result = _apply_promo(db, total, promo_code_str)
            if isinstance(result, tuple) and len(result) == 2 and isinstance(result[0], ApiError):
                return result  # api_error
            discount_amount, promo_code_id = result
            promo = db.query(PromoCode).filter(PromoCode.id == promo_code_id).first()
            promo.current_uses += 1
        total -= discount_amount

        order = Order(
            user_id=user_uuid,
            status='CREATED',
            promo_code_id=promo_code_id,
            total_amount=total,
            discount_amount=discount_amount,
        )
        db.add(order)
        db.flush()
        for pid, qty, price_at in order_items_data:
            oi = OrderItem(order_id=order.id, product_id=UUID(pid), quantity=qty, price_at_order=price_at)
            db.add(oi)
        db.add(UserOperation(user_id=user_uuid, operation_type='CREATE_ORDER'))
        db.flush()
        db.refresh(order)
        return _order_to_response(order), 201


def get_order(id: str, user_id: str, role: str):
    if role == 'SELLER':
        return api_error('ACCESS_DENIED')
    with get_db() as db:
        o = db.query(Order).filter(Order.id == id).first()
        if not o:
            return api_error('ORDER_NOT_FOUND')
        if role == 'USER' and str(o.user_id) != str(user_id):
            return api_error('ORDER_OWNERSHIP_VIOLATION')
        return _order_to_response(o), 200


def update_order(id: str, body, user_id: str, role: str):
    if role == 'SELLER':
        return api_error('ACCESS_DENIED')
    from openapi_server.openapi_server.models.order_update import OrderUpdate
    import connexion
    if not isinstance(body, OrderUpdate) and connexion.request.is_json:
        body = OrderUpdate.from_dict(connexion.request.get_json())
    items = body.items or []
    user_uuid = UUID(user_id) if isinstance(user_id, str) else user_id

    with get_db() as db:
        o = db.query(Order).filter(Order.id == id).first()
        if not o:
            return api_error('ORDER_NOT_FOUND')
        if str(o.user_id) != str(user_id):
            return api_error('ORDER_OWNERSHIP_VIOLATION')
        if o.status != 'CREATED':
            return api_error('INVALID_STATE_TRANSITION')

        last_op = db.query(UserOperation).filter(
            UserOperation.user_id == user_uuid,
            UserOperation.operation_type == 'UPDATE_ORDER'
        ).order_by(UserOperation.created_at.desc()).first()
        if last_op:
            delta = (datetime.utcnow() - last_op.created_at.replace(tzinfo=None)).total_seconds()
            if delta < ORDER_RATE_LIMIT_MINUTES * 60:
                return api_error('ORDER_LIMIT_EXCEEDED')

        # Return old stock
        for oi in o.items:
            p = db.query(Product).filter(Product.id == oi.product_id).first()
            if p:
                p.stock += oi.quantity
        old_promo_id = o.promo_code_id
        if old_promo_id:
            promo = db.query(PromoCode).filter(PromoCode.id == old_promo_id).first()
            if promo:
                promo.current_uses -= 1
        o.promo_code_id = None
        o.discount_amount = 0
        db.query(OrderItem).filter(OrderItem.order_id == o.id).delete()

        # Validate and reserve new items
        product_ids = [UUID(item.product_id) if isinstance(item.product_id, str) else item.product_id for item in items]
        products = {str(p.id): p for p in db.query(Product).filter(Product.id.in_(product_ids)).all()}
        for item in items:
            pid = str(item.product_id) if hasattr(item.product_id, 'hex') else item.product_id
            if pid not in products:
                return api_error('PRODUCT_NOT_FOUND')
            if products[pid].status != 'ACTIVE':
                return api_error('PRODUCT_INACTIVE')
        for item in items:
            pid = str(item.product_id) if hasattr(item.product_id, 'hex') else item.product_id
            qty = item.quantity
            if products[pid].stock < qty:
                return api_error('INSUFFICIENT_STOCK', details={'items': [{'product_id': pid, 'requested': qty, 'available': products[pid].stock}]})
        total = Decimal('0')
        order_items_data = []
        for item in items:
            pid = str(item.product_id) if hasattr(item.product_id, 'hex') else item.product_id
            qty = item.quantity
            p = products[pid]
            p.stock -= qty
            price_at = p.price
            total += price_at * qty
            order_items_data.append((pid, qty, price_at))

        promo_code_str = getattr(o, 'promo_code', None)  # we don't have it in update body, use old?
        discount_amount = Decimal('0')
        promo_code_id = None
        if old_promo_id:
            promo = db.query(PromoCode).filter(PromoCode.id == old_promo_id).first()
            if promo:
                result = _apply_promo(db, total, promo.code)
                if isinstance(result, tuple) and len(result) == 2 and not hasattr(result[0], 'error_code'):
                    discount_amount, promo_code_id = result
                    promo.current_uses += 1
                # else: promo no longer valid, leave discount 0

        o.total_amount = total - discount_amount
        o.discount_amount = discount_amount
        o.promo_code_id = promo_code_id
        for pid, qty, price_at in order_items_data:
            oi = OrderItem(order_id=o.id, product_id=UUID(pid), quantity=qty, price_at_order=price_at)
            db.add(oi)
        db.add(UserOperation(user_id=user_uuid, operation_type='UPDATE_ORDER'))
        db.flush()
        db.refresh(o)
        return _order_to_response(o), 200


def cancel_order(id: str, user_id: str, role: str):
    if role == 'SELLER':
        return api_error('ACCESS_DENIED')
    with get_db() as db:
        o = db.query(Order).filter(Order.id == id).first()
        if not o:
            return api_error('ORDER_NOT_FOUND')
        if str(o.user_id) != str(user_id):
            return api_error('ORDER_OWNERSHIP_VIOLATION')
        if o.status not in ('CREATED', 'PAYMENT_PENDING'):
            return api_error('INVALID_STATE_TRANSITION')
        for oi in o.items:
            p = db.query(Product).filter(Product.id == oi.product_id).first()
            if p:
                p.stock += oi.quantity
        if o.promo_code_id:
            promo = db.query(PromoCode).filter(PromoCode.id == o.promo_code_id).first()
            if promo:
                promo.current_uses -= 1
        o.status = 'CANCELED'
        db.flush()
        db.refresh(o)
        return _order_to_response(o), 200
