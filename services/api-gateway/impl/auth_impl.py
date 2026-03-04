"""Auth: register, login, refresh, JWT validation."""
import os
from datetime import datetime, timedelta
from uuid import UUID

import jwt
from passlib.hash import bcrypt

from impl.db import get_db, User
from openapi_server.openapi_server.models.user_response import UserResponse
from openapi_server.openapi_server.models.token_pair import TokenPair

JWT_SECRET = os.environ.get('JWT_SECRET', 'dev-secret')
ACCESS_TTL_MINUTES = 20
REFRESH_TTL_DAYS = 7


def _hash_password(password: str) -> str:
    return bcrypt.hash(password)


def _verify_password(password: str, hash: str) -> bool:
    return bcrypt.verify(password, hash)


def _encode_access(user_id: str, role: str) -> str:
    return jwt.encode(
        {'sub': str(user_id), 'role': role, 'exp': datetime.utcnow() + timedelta(minutes=ACCESS_TTL_MINUTES), 'type': 'access'},
        JWT_SECRET,
        algorithm='HS256',
    )


def _encode_refresh(user_id: str) -> str:
    return jwt.encode(
        {'sub': str(user_id), 'exp': datetime.utcnow() + timedelta(days=REFRESH_TTL_DAYS), 'type': 'refresh'},
        JWT_SECRET,
        algorithm='HS256',
    )


def auth_register(body):
    from openapi_server.openapi_server.models.user_register import UserRegister
    if not isinstance(body, UserRegister):
        body = UserRegister.from_dict(body)
    with get_db() as db:
        if db.query(User).filter(User.email == body.email).first():
            return {'error_code': 'VALIDATION_ERROR', 'message': 'Email already exists', 'details': None}, 400
        role_val = getattr(body, '_role', None) or getattr(body, 'role', 'USER')
        if hasattr(role_val, 'value'):
            role_val = role_val.value
        u = User(
            email=body.email,
            password_hash=_hash_password(body.password),
            role=role_val,
        )
        db.add(u)
        db.flush()
        db.refresh(u)
        return UserResponse(id=str(u.id), email=u.email, role=u.role), 201


def auth_login(body):
    from openapi_server.openapi_server.models.user_login import UserLogin
    if not isinstance(body, UserLogin):
        body = UserLogin.from_dict(body)
    with get_db() as db:
        u = db.query(User).filter(User.email == body.email).first()
        if not u or not _verify_password(body.password, u.password_hash):
            return {'error_code': 'TOKEN_INVALID', 'message': 'Invalid credentials', 'details': None}, 401
        access = _encode_access(str(u.id), u.role)
        refresh = _encode_refresh(str(u.id))
        return TokenPair(access_token=access, refresh_token=refresh, expires_in=ACCESS_TTL_MINUTES * 60), 200


def auth_refresh(body):
    from openapi_server.openapi_server.models.refresh_request import RefreshRequest
    if body is None:
        return {'error_code': 'REFRESH_TOKEN_INVALID', 'message': 'Refresh token required', 'details': None}, 401
    if not isinstance(body, RefreshRequest):
        body = RefreshRequest.from_dict(body) if isinstance(body, dict) else None
    if body is None or not getattr(body, 'refresh_token', None):
        return {'error_code': 'REFRESH_TOKEN_INVALID', 'message': 'Invalid refresh token', 'details': None}, 401
    try:
        payload = jwt.decode(body.refresh_token, JWT_SECRET, algorithms=['HS256'])
        if payload.get('type') != 'refresh':
            return {'error_code': 'REFRESH_TOKEN_INVALID', 'message': 'Invalid refresh token', 'details': None}, 401
        user_id = payload['sub']
        with get_db() as db:
            u = db.query(User).filter(User.id == user_id).first()
            if not u:
                return {'error_code': 'REFRESH_TOKEN_INVALID', 'message': 'User not found', 'details': None}, 401
            access = _encode_access(str(u.id), u.role)
            refresh = _encode_refresh(str(u.id))
            return TokenPair(access_token=access, refresh_token=refresh, expires_in=ACCESS_TTL_MINUTES * 60), 200
    except jwt.ExpiredSignatureError:
        return {'error_code': 'REFRESH_TOKEN_INVALID', 'message': 'Refresh token expired', 'details': None}, 401
    except jwt.InvalidTokenError:
        return {'error_code': 'REFRESH_TOKEN_INVALID', 'message': 'Invalid refresh token', 'details': None}, 401


def validate_bearer(token: str):
    """Return dict with uid, role for Connexion token_info or None if invalid."""
    if not token:
        return None
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=['HS256'])
        if payload.get('type') != 'access':
            return None
        return {'uid': payload['sub'], 'role': payload.get('role', 'USER')}
    except jwt.ExpiredSignatureError:
        raise ValueError('TOKEN_EXPIRED')
    except jwt.InvalidTokenError:
        raise ValueError('TOKEN_INVALID')
