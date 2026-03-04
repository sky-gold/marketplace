"""
Order Service: создание/обновление/отмена заказов, промокоды.
Вызывает Product Service для резерва и возврата остатков.
Заголовки от Gateway: X-User-Id, X-User-Role.
"""
import os
import requests
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from flask import Flask, request, jsonify

from db import get_db, Order, OrderItem, PromoCode, UserOperation

app = Flask(__name__)
PRODUCT_SERVICE_URL = os.environ.get('PRODUCT_SERVICE_URL', 'http://localhost:5002')
ORDER_RATE_LIMIT_MINUTES = int(os.environ.get('ORDER_RATE_LIMIT_MINUTES', '5'))


def _err(code: str, message: str, status: int, details=None):
    return jsonify({'error_code': code, 'message': message, 'details': details}), status


def _user_id():
    return request.headers.get('X-User-Id', '')


def _user_role():
    return request.headers.get('X-User-Role', 'USER')


def _order_json(o):
    items = [{'id': str(i.id), 'product_id': str(i.product_id), 'quantity': i.quantity, 'price_at_order': float(i.price_at_order)} for i in o.items]
    return {
        'id': str(o.id), 'user_id': str(o.user_id), 'status': o.status,
        'total_amount': float(o.total_amount), 'discount_amount': float(o.discount_amount),
        'items': items, 'created_at': o.created_at.isoformat() if o.created_at else None,
        'updated_at': o.updated_at.isoformat() if o.updated_at else None,
    }


def _call_product_reserve(items):
    """items: [ { product_id, quantity } ]. Returns (ok, error_response_or_None)."""
    try:
        r = requests.post(f'{PRODUCT_SERVICE_URL}/internal/reserve', json={'items': items}, timeout=5)
        if r.status_code == 200:
            return True, None
        return False, (r.json() if r.headers.get('content-type', '').startswith('application/json') else {}, r.status_code)
    except Exception as e:
        return False, ({'error_code': 'PRODUCT_SERVICE_ERROR', 'message': str(e)}, 503)


def _call_product_return_stock(items):
    try:
        r = requests.post(f'{PRODUCT_SERVICE_URL}/internal/return-stock', json={'items': items}, timeout=5)
        return r.status_code == 200
    except Exception:
        return False


def _call_product_prices(product_ids):
    """Return dict product_id -> price."""
    try:
        r = requests.post(f'{PRODUCT_SERVICE_URL}/internal/prices', json={'product_ids': [str(x) for x in product_ids]}, timeout=5)
        if r.status_code == 200:
            return r.json()
        return {}
    except Exception:
        return {}


def _apply_promo(db, total: Decimal, promo_code_str: str):
    if not promo_code_str:
        return Decimal('0'), None
    promo = db.query(PromoCode).filter(PromoCode.code == promo_code_str).first()
    if not promo or not promo.active or promo.current_uses >= promo.max_uses:
        return _err('PROMO_CODE_INVALID', 'Promo code invalid or exhausted', 422)
    now = datetime.utcnow()
    if promo.valid_from and now < promo.valid_from.replace(tzinfo=None):
        return _err('PROMO_CODE_INVALID', 'Promo code invalid', 422)
    if promo.valid_until and now > promo.valid_until.replace(tzinfo=None):
        return _err('PROMO_CODE_INVALID', 'Promo code expired', 422)
    if total < promo.min_order_amount:
        return _err('PROMO_CODE_MIN_AMOUNT', 'Order amount below promo minimum', 422)
    if promo.discount_type == 'PERCENTAGE':
        discount = total * promo.discount_value / 100
        if discount > total * Decimal('0.7'):
            discount = total * Decimal('0.7')
    else:
        discount = min(promo.discount_value, total)
    return discount, promo.id


@app.route('/health', methods=['GET'])
def health():
    return jsonify(status='OK'), 200


@app.route('/orders', methods=['POST'])
def create_order():
    role = _user_role()
    if role == 'SELLER':
        return _err('ACCESS_DENIED', 'Access denied', 403)
    body = request.get_json() or {}
    items = body.get('items') or []
    promo_code_str = body.get('promo_code')
    if not items:
        return _err('VALIDATION_ERROR', 'items required', 400)
    user_uuid = UUID(_user_id())
    with get_db() as db:
        last_op = db.query(UserOperation).filter(
            UserOperation.user_id == user_uuid, UserOperation.operation_type == 'CREATE_ORDER'
        ).order_by(UserOperation.created_at.desc()).first()
        if last_op:
            delta = (datetime.utcnow() - last_op.created_at.replace(tzinfo=None) if last_op.created_at.tzinfo else last_op.created_at).total_seconds()
            if delta < ORDER_RATE_LIMIT_MINUTES * 60:
                return _err('ORDER_LIMIT_EXCEEDED', 'Order rate limit exceeded', 429)
        active = db.query(Order).filter(Order.user_id == user_uuid, Order.status.in_(['CREATED', 'PAYMENT_PENDING'])).first()
        if active:
            return _err('ORDER_HAS_ACTIVE', 'User already has an active order', 409)
        reserve_items = [{'product_id': str(it.get('product_id')), 'quantity': int(it.get('quantity', 0))} for it in items]
        ok, err = _call_product_reserve(reserve_items)
        if not ok:
            if err and isinstance(err[0], dict):
                code = err[0].get('error_code', 'PRODUCT_SERVICE_ERROR')
                msg = err[0].get('message', 'Product service error')
                details = err[0].get('details')
                return _err(code, msg, err[1] if len(err) > 1 else 409, details)
            return _err('PRODUCT_SERVICE_ERROR', 'Reserve failed', 503)
        prices = _call_product_prices([it.get('product_id') for it in items])
        total = Decimal('0')
        order_items_data = []
        for it in items:
            pid = it.get('product_id')
            qty = int(it.get('quantity', 0))
            price_at = Decimal(str(prices.get(str(pid), 0)))
            total += price_at * qty
            order_items_data.append((pid, qty, price_at))
        discount_amount = Decimal('0')
        promo_code_id = None
        if promo_code_str:
            result = _apply_promo(db, total, promo_code_str)
            if isinstance(result, tuple) and len(result) == 2 and isinstance(result[0], Decimal):
                discount_amount, promo_code_id = result
                promo = db.query(PromoCode).filter(PromoCode.id == promo_code_id).first()
                if promo:
                    promo.current_uses += 1
            else:
                _call_product_return_stock(reserve_items)
                return result
        total -= discount_amount
        order = Order(user_id=user_uuid, status='CREATED', promo_code_id=promo_code_id, total_amount=total, discount_amount=discount_amount)
        db.add(order)
        db.flush()
        for pid, qty, price_at in order_items_data:
            oi = OrderItem(order_id=order.id, product_id=UUID(pid) if isinstance(pid, str) else pid, quantity=qty, price_at_order=price_at)
            db.add(oi)
        db.add(UserOperation(user_id=user_uuid, operation_type='CREATE_ORDER'))
        db.flush()
        db.refresh(order)
        return jsonify(_order_json(order)), 201


@app.route('/orders/<id>', methods=['GET'])
def get_order(id):
    role = _user_role()
    if role == 'SELLER':
        return _err('ACCESS_DENIED', 'Access denied', 403)
    with get_db() as db:
        o = db.query(Order).filter(Order.id == id).first()
        if not o:
            return _err('ORDER_NOT_FOUND', 'Order not found', 404)
        if role == 'USER' and str(o.user_id) != _user_id():
            return _err('ORDER_OWNERSHIP_VIOLATION', 'Order belongs to another user', 403)
        return jsonify(_order_json(o)), 200


@app.route('/orders/<id>', methods=['PUT'])
def update_order(id):
    role = _user_role()
    if role == 'SELLER':
        return _err('ACCESS_DENIED', 'Access denied', 403)
    body = request.get_json() or {}
    items = body.get('items') or []
    if not items:
        return _err('VALIDATION_ERROR', 'items required', 400)
    user_uuid = UUID(_user_id())
    with get_db() as db:
        o = db.query(Order).filter(Order.id == id).first()
        if not o:
            return _err('ORDER_NOT_FOUND', 'Order not found', 404)
        if str(o.user_id) != _user_id():
            return _err('ORDER_OWNERSHIP_VIOLATION', 'Order belongs to another user', 403)
        if o.status != 'CREATED':
            return _err('INVALID_STATE_TRANSITION', 'Invalid state transition', 409)
        last_op = db.query(UserOperation).filter(
            UserOperation.user_id == user_uuid, UserOperation.operation_type == 'UPDATE_ORDER'
        ).order_by(UserOperation.created_at.desc()).first()
        if last_op:
            delta = (datetime.utcnow() - (last_op.created_at.replace(tzinfo=None) if last_op.created_at.tzinfo else last_op.created_at)).total_seconds()
            if delta < ORDER_RATE_LIMIT_MINUTES * 60:
                return _err('ORDER_LIMIT_EXCEEDED', 'Order rate limit exceeded', 429)
        return_items = [{'product_id': str(i.product_id), 'quantity': i.quantity} for i in o.items]
        _call_product_return_stock(return_items)
        old_promo_id = o.promo_code_id
        if old_promo_id:
            promo = db.query(PromoCode).filter(PromoCode.id == old_promo_id).first()
            if promo:
                promo.current_uses -= 1
        o.promo_code_id = None
        o.discount_amount = 0
        db.query(OrderItem).filter(OrderItem.order_id == o.id).delete()
        reserve_items = [{'product_id': str(it.get('product_id')), 'quantity': int(it.get('quantity', 0))} for it in items]
        ok, err = _call_product_reserve(reserve_items)
        if not ok:
            if err and isinstance(err[0], dict):
                return _err(err[0].get('error_code', 'ERROR'), err[0].get('message', 'Error'), err[1] if len(err) > 1 else 409, err[0].get('details'))
            return _err('PRODUCT_SERVICE_ERROR', 'Reserve failed', 503)
        prices = _call_product_prices([it.get('product_id') for it in items])
        total = Decimal('0')
        order_items_data = []
        for it in items:
            pid = it.get('product_id')
            qty = int(it.get('quantity', 0))
            price_at = Decimal(str(prices.get(str(pid), 0)))
            total += price_at * qty
            order_items_data.append((pid, qty, price_at))
        promo_for_reapply = db.query(PromoCode).filter(PromoCode.id == old_promo_id).first() if old_promo_id else None
        discount_amount = Decimal('0')
        promo_code_id = None
        if promo_for_reapply:
            result = _apply_promo(db, total, promo_for_reapply.code)
            if isinstance(result, tuple) and len(result) == 2 and isinstance(result[0], Decimal):
                discount_amount, promo_code_id = result
                promo = db.query(PromoCode).filter(PromoCode.id == promo_code_id).first()
                if promo:
                    promo.current_uses += 1
        o.total_amount = total - discount_amount
        o.discount_amount = discount_amount
        o.promo_code_id = promo_code_id
        for pid, qty, price_at in order_items_data:
            oi = OrderItem(order_id=o.id, product_id=UUID(pid) if isinstance(pid, str) else pid, quantity=qty, price_at_order=price_at)
            db.add(oi)
        db.add(UserOperation(user_id=user_uuid, operation_type='UPDATE_ORDER'))
        db.flush()
        db.refresh(o)
        return jsonify(_order_json(o)), 200


@app.route('/orders/<id>/cancel', methods=['POST'])
def cancel_order(id):
    role = _user_role()
    if role == 'SELLER':
        return _err('ACCESS_DENIED', 'Access denied', 403)
    with get_db() as db:
        o = db.query(Order).filter(Order.id == id).first()
        if not o:
            return _err('ORDER_NOT_FOUND', 'Order not found', 404)
        if str(o.user_id) != _user_id():
            return _err('ORDER_OWNERSHIP_VIOLATION', 'Order belongs to another user', 403)
        if o.status not in ('CREATED', 'PAYMENT_PENDING'):
            return _err('INVALID_STATE_TRANSITION', 'Invalid state transition', 409)
        return_items = [{'product_id': str(i.product_id), 'quantity': i.quantity} for i in o.items]
        _call_product_return_stock(return_items)
        if o.promo_code_id:
            promo = db.query(PromoCode).filter(PromoCode.id == o.promo_code_id).first()
            if promo:
                promo.current_uses -= 1
        o.status = 'CANCELED'
        db.flush()
        db.refresh(o)
        return jsonify(_order_json(o)), 200


@app.route('/promo-codes', methods=['POST'])
def create_promo_code():
    role = _user_role()
    if role == 'USER':
        return _err('ACCESS_DENIED', 'Access denied', 403)
    body = request.get_json() or {}
    code = body.get('code')
    discount_type = body.get('discount_type')
    discount_value = body.get('discount_value')
    min_order_amount = body.get('min_order_amount')
    max_uses = body.get('max_uses')
    valid_from = body.get('valid_from')
    valid_until = body.get('valid_until')
    if not all([code, discount_type, discount_value is not None, min_order_amount is not None, max_uses, valid_from, valid_until]):
        return _err('VALIDATION_ERROR', 'Required fields missing', 400)
    if discount_type not in ('PERCENTAGE', 'FIXED_AMOUNT'):
        return _err('VALIDATION_ERROR', 'Invalid discount_type', 400)
    with get_db() as db:
        if db.query(PromoCode).filter(PromoCode.code == code).first():
            return _err('VALIDATION_ERROR', 'Code already exists', 400)
        from dateutil.parser import parse as parse_dt
        p = PromoCode(
            code=code, discount_type=discount_type, discount_value=Decimal(str(discount_value)),
            min_order_amount=Decimal(str(min_order_amount)), max_uses=max_uses,
            valid_from=parse_dt(valid_from), valid_until=parse_dt(valid_until),
            active=body.get('active', True),
        )
        db.add(p)
        db.flush()
        db.refresh(p)
        return jsonify({
            'id': str(p.id), 'code': p.code, 'discount_type': p.discount_type, 'discount_value': float(p.discount_value),
            'min_order_amount': float(p.min_order_amount), 'max_uses': p.max_uses, 'current_uses': p.current_uses,
            'valid_from': p.valid_from.isoformat() if p.valid_from else None,
            'valid_until': p.valid_until.isoformat() if p.valid_until else None, 'active': p.active,
        }), 201


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5003)
