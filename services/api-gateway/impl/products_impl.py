"""Product CRUD and access control."""
from decimal import Decimal
from uuid import UUID

from openapi_server.openapi_server.models.product_response import ProductResponse
from openapi_server.openapi_server.models.product_list_response import ProductListResponse
from openapi_server.openapi_server.models.product_status import ProductStatus

from impl.db import get_db, Product
from impl.errors import api_error


def _status_from_db(s: str) -> ProductStatus:
    if s == 'ACTIVE':
        return ProductStatus(ProductStatus.ACTIVE)
    if s == 'INACTIVE':
        return ProductStatus(ProductStatus.INACTIVE)
    return ProductStatus(ProductStatus.ARCHIVED)


def _row_to_response(row) -> ProductResponse:
    return ProductResponse(
        id=str(row.id),
        name=row.name,
        description=row.description,
        price=float(row.price),
        stock=row.stock,
        category=row.category,
        status=_status_from_db(row.status),
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def get_product(id: str, user_id: str, role: str):
    with get_db() as db:
        row = db.query(Product).filter(Product.id == id).first()
        if not row:
            return api_error('PRODUCT_NOT_FOUND')
        return _row_to_response(row), 200


def list_products(page: int, size: int, status: str, category: str, user_id: str, role: str):
    page = page if page is not None else 0
    size = size if size is not None else 20
    with get_db() as db:
        q = db.query(Product)
        if status is not None:
            q = q.filter(Product.status == status)
        if category is not None:
            q = q.filter(Product.category == category)
        total = q.count()
        rows = q.offset(page * size).limit(size).all()
        content = [_row_to_response(r) for r in rows]
        resp = ProductListResponse(content=content, total_elements=total, page=page, size=size)
        return resp, 200


def create_product(body, user_id: str, role: str):
    if role == 'USER':
        return api_error('ACCESS_DENIED')
    # body is ProductCreate from controller
    status_val = getattr(body, '_status', None) or (body.status.value if hasattr(body, 'status') and body.status else 'ACTIVE')
    if hasattr(status_val, 'value'):
        status_val = status_val.value
    with get_db() as db:
        p = Product(
            name=body.name,
            description=body.description,
            price=Decimal(str(body.price)),
            stock=body.stock,
            category=body.category,
            status=status_val or 'ACTIVE',
            seller_id=UUID(user_id) if isinstance(user_id, str) else user_id,
        )
        db.add(p)
        db.flush()
        db.refresh(p)
        return _row_to_response(p), 201


def update_product(id: str, body, user_id: str, role: str):
    if role == 'USER':
        return api_error('ACCESS_DENIED')
    with get_db() as db:
        row = db.query(Product).filter(Product.id == id).first()
        if not row:
            return api_error('PRODUCT_NOT_FOUND')
        if role == 'SELLER' and str(row.seller_id) != str(user_id):
            return api_error('ACCESS_DENIED')
        if hasattr(body, 'name') and body.name is not None:
            row.name = body.name
        if hasattr(body, 'description'):
            row.description = body.description
        if hasattr(body, 'price') and body.price is not None:
            row.price = Decimal(str(body.price))
        if hasattr(body, 'stock') and body.stock is not None:
            row.stock = body.stock
        if hasattr(body, 'category') and body.category is not None:
            row.category = body.category
        if hasattr(body, 'status') and body.status is not None:
            row.status = getattr(body, '_status', body.status) if not hasattr(body.status, 'value') else body.status.value
        db.flush()
        db.refresh(row)
        return _row_to_response(row), 200


def delete_product(id: str, user_id: str, role: str):
    if role == 'USER':
        return api_error('ACCESS_DENIED')
    with get_db() as db:
        row = db.query(Product).filter(Product.id == id).first()
        if not row:
            return api_error('PRODUCT_NOT_FOUND')
        if role == 'SELLER' and str(row.seller_id) != str(user_id):
            return api_error('ACCESS_DENIED')
        row.status = 'ARCHIVED'
        db.flush()
        return None, 204
