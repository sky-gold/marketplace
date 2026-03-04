"""
Product Service: CRUD товаров, пагинация, фильтры, мягкое удаление.
Заголовки от Gateway: X-User-Id, X-User-Role.
"""
import os
from decimal import Decimal
from uuid import UUID

from flask import Flask, request, jsonify

from db import get_db, Product

app = Flask(__name__)


def _err(code: str, message: str, status: int, details=None):
    return jsonify({'error_code': code, 'message': message, 'details': details}), status


def _row_to_json(r):
    return {
        'id': str(r.id),
        'name': r.name,
        'description': r.description,
        'price': float(r.price),
        'stock': r.stock,
        'category': r.category,
        'status': r.status,
        'created_at': r.created_at.isoformat() if r.created_at else None,
        'updated_at': r.updated_at.isoformat() if r.updated_at else None,
    }


def _user_role():
    return request.headers.get('X-User-Role', 'USER')


def _user_id():
    return request.headers.get('X-User-Id', '')


@app.route('/health', methods=['GET'])
def health():
    return jsonify(status='OK'), 200


@app.route('/products', methods=['GET'])
def list_products():
    page = int(request.args.get('page', 0))
    size = int(request.args.get('size', 20))
    status = request.args.get('status')
    category = request.args.get('category')
    with get_db() as db:
        q = db.query(Product)
        if status:
            q = q.filter(Product.status == status)
        if category:
            q = q.filter(Product.category == category)
        total = q.count()
        rows = q.offset(page * size).limit(size).all()
        content = [_row_to_json(r) for r in rows]
        return jsonify({'content': content, 'totalElements': total, 'page': page, 'size': size}), 200


@app.route('/products', methods=['POST'])
def create_product():
    role = _user_role()
    if role == 'USER':
        return _err('ACCESS_DENIED', 'Access denied', 403)
    body = request.get_json() or {}
    name = body.get('name')
    description = body.get('description')
    price = body.get('price')
    stock = body.get('stock')
    category = body.get('category')
    status = body.get('status', 'ACTIVE')
    if not name or price is None or stock is None or not category:
        return _err('VALIDATION_ERROR', 'name, price, stock, category required', 400)
    if price < 0.01:
        return _err('VALIDATION_ERROR', 'price must be >= 0.01', 400)
    if stock < 0:
        return _err('VALIDATION_ERROR', 'stock must be >= 0', 400)
    seller_id = _user_id() if role == 'SELLER' else body.get('seller_id') or _user_id()
    with get_db() as db:
        p = Product(
            name=name[:255], description=(description or '')[:4000], price=Decimal(str(price)), stock=stock,
            category=category[:100], status=status, seller_id=UUID(seller_id) if seller_id else None,
        )
        db.add(p)
        db.flush()
        db.refresh(p)
        return jsonify(_row_to_json(p)), 201


@app.route('/products/<id>', methods=['GET'])
def get_product(id):
    with get_db() as db:
        r = db.query(Product).filter(Product.id == id).first()
        if not r:
            return _err('PRODUCT_NOT_FOUND', 'Product not found', 404)
        return jsonify(_row_to_json(r)), 200


@app.route('/products/<id>', methods=['PUT'])
def update_product(id):
    role = _user_role()
    if role == 'USER':
        return _err('ACCESS_DENIED', 'Access denied', 403)
    body = request.get_json() or {}
    with get_db() as db:
        r = db.query(Product).filter(Product.id == id).first()
        if not r:
            return _err('PRODUCT_NOT_FOUND', 'Product not found', 404)
        if role == 'SELLER' and str(r.seller_id) != _user_id():
            return _err('ACCESS_DENIED', 'Access denied', 403)
        if 'name' in body:
            r.name = body['name'][:255]
        if 'description' in body:
            r.description = (body['description'] or '')[:4000]
        if 'price' in body:
            r.price = Decimal(str(body['price']))
        if 'stock' in body:
            r.stock = body['stock']
        if 'category' in body:
            r.category = body['category'][:100]
        if 'status' in body:
            r.status = body['status']
        db.flush()
        db.refresh(r)
        return jsonify(_row_to_json(r)), 200


@app.route('/products/<id>', methods=['DELETE'])
def delete_product(id):
    role = _user_role()
    if role == 'USER':
        return _err('ACCESS_DENIED', 'Access denied', 403)
    with get_db() as db:
        r = db.query(Product).filter(Product.id == id).first()
        if not r:
            return _err('PRODUCT_NOT_FOUND', 'Product not found', 404)
        if role == 'SELLER' and str(r.seller_id) != _user_id():
            return _err('ACCESS_DENIED', 'Access denied', 403)
        r.status = 'ARCHIVED'
        db.flush()
        return '', 204


@app.route('/internal/reserve', methods=['POST'])
def internal_reserve():
    """Для Order Service: проверка наличия и списание остатков. Тело: { "items": [ { "product_id": "uuid", "quantity": N } ] }."""
    body = request.get_json() or {}
    items = body.get('items') or []
    if not items:
        return _err('VALIDATION_ERROR', 'items required', 400)
    with get_db() as db:
        insufficient = []
        for it in items:
            pid = it.get('product_id')
            pid = UUID(pid) if isinstance(pid, str) else pid
            qty = int(it.get('quantity', 0))
            p = db.query(Product).filter(Product.id == pid).first()
            if not p:
                return _err('PRODUCT_NOT_FOUND', 'Product not found', 404)
            if p.status != 'ACTIVE':
                return _err('PRODUCT_INACTIVE', 'Product is not active', 409)
            if p.stock < qty:
                insufficient.append({'product_id': str(pid), 'requested': qty, 'available': p.stock})
        if insufficient:
            return _err('INSUFFICIENT_STOCK', 'Insufficient stock', 409, {'items': insufficient})
        for it in items:
            pid = it.get('product_id')
            pid = UUID(pid) if isinstance(pid, str) else pid
            qty = int(it.get('quantity', 0))
            p = db.query(Product).filter(Product.id == pid).with_for_update().first()
            p.stock -= qty
        db.flush()
        return jsonify({'ok': True}), 200


@app.route('/internal/return-stock', methods=['POST'])
def internal_return_stock():
    """Для Order Service: возврат остатков. Тело: { "items": [ { "product_id": "uuid", "quantity": N } ] }."""
    body = request.get_json() or {}
    items = body.get('items') or []
    with get_db() as db:
        for it in items:
            pid = it.get('product_id')
            pid = UUID(pid) if isinstance(pid, str) else pid
            qty = int(it.get('quantity', 0))
            p = db.query(Product).filter(Product.id == pid).first()
            if p:
                p.stock += qty
        db.flush()
        return jsonify({'ok': True}), 200


@app.route('/internal/prices', methods=['POST'])
def internal_prices():
    """Для Order Service: получить текущие цены по product_id. Тело: { "product_ids": ["uuid", ...] }."""
    body = request.get_json() or {}
    pids = [UUID(x) if isinstance(x, str) else x for x in (body.get('product_ids') or [])]
    with get_db() as db:
        rows = db.query(Product).filter(Product.id.in_(pids)).all()
        return jsonify({str(r.id): float(r.price) for r in rows}), 200


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5002)
