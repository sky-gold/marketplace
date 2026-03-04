"""
User Service: регистрация, логин, обновление токена.
Контракт: JSON как в OpenAPI (UserRegister, UserLogin, RefreshRequest, UserResponse, TokenPair).
"""
import os
from datetime import datetime, timedelta

import jwt
from flask import Flask, request, jsonify
from werkzeug.security import generate_password_hash, check_password_hash

from db import get_db, User

app = Flask(__name__)
JWT_SECRET = os.environ.get('JWT_SECRET', 'dev-secret')
ACCESS_TTL_MINUTES = 20
REFRESH_TTL_DAYS = 7


def _hash_password(password: str) -> str:
    return generate_password_hash(str(password or ''), method='pbkdf2:sha256')


def _verify_password(password: str, h: str) -> bool:
    return check_password_hash(h, str(password or ''))


def _encode_access(user_id: str, role: str) -> str:
    return jwt.encode(
        {'sub': str(user_id), 'role': role, 'exp': datetime.utcnow() + timedelta(minutes=ACCESS_TTL_MINUTES), 'type': 'access'},
        JWT_SECRET, algorithm='HS256',
    )


def _encode_refresh(user_id: str) -> str:
    return jwt.encode(
        {'sub': str(user_id), 'exp': datetime.utcnow() + timedelta(days=REFRESH_TTL_DAYS), 'type': 'refresh'},
        JWT_SECRET, algorithm='HS256',
    )


def _err(code: str, message: str, status: int):
    return jsonify({'error_code': code, 'message': message, 'details': None}), status


@app.route('/health', methods=['GET'])
def health():
    return jsonify(status='OK'), 200


@app.route('/auth/register', methods=['POST'])
def auth_register():
    body = request.get_json() or {}
    try:
        email = body.get('email')
        password = body.get('password')
        role = body.get('role', 'USER')
        if not email or not password:
            return _err('VALIDATION_ERROR', 'email and password required', 400)
        if role not in ('USER', 'SELLER', 'ADMIN'):
            return _err('VALIDATION_ERROR', 'invalid role', 400)
        if len(password) < 8:
            return _err('VALIDATION_ERROR', 'password min 8 characters', 400)
        with get_db() as db:
            if db.query(User).filter(User.email == email).first():
                return _err('VALIDATION_ERROR', 'Email already exists', 400)
            u = User(email=email, password_hash=_hash_password(password), role=role)
            db.add(u)
            db.flush()
            db.refresh(u)
            return jsonify({'id': str(u.id), 'email': u.email, 'role': u.role}), 201
    except Exception as e:
        return jsonify({'error_code': 'INTERNAL_ERROR', 'message': str(e), 'details': None}), 500


@app.route('/auth/login', methods=['POST'])
def auth_login():
    body = request.get_json() or {}
    email = body.get('email')
    password = body.get('password')
    if not email or not password:
        return _err('TOKEN_INVALID', 'email and password required', 401)
    with get_db() as db:
        u = db.query(User).filter(User.email == email).first()
        if not u or not _verify_password(password, u.password_hash):
            return _err('TOKEN_INVALID', 'Invalid credentials', 401)
        access = _encode_access(str(u.id), u.role)
        refresh = _encode_refresh(str(u.id))
        return jsonify({
            'access_token': access,
            'refresh_token': refresh,
            'expires_in': ACCESS_TTL_MINUTES * 60,
        }), 200


@app.route('/auth/refresh', methods=['POST'])
def auth_refresh():
    body = request.get_json() or {}
    refresh_token = body.get('refresh_token')
    if not refresh_token:
        return _err('REFRESH_TOKEN_INVALID', 'Refresh token required', 401)
    try:
        payload = jwt.decode(refresh_token, JWT_SECRET, algorithms=['HS256'])
        if payload.get('type') != 'refresh':
            return _err('REFRESH_TOKEN_INVALID', 'Invalid refresh token', 401)
        user_id = payload['sub']
        with get_db() as db:
            u = db.query(User).filter(User.id == user_id).first()
            if not u:
                return _err('REFRESH_TOKEN_INVALID', 'User not found', 401)
            access = _encode_access(str(u.id), u.role)
            refresh = _encode_refresh(str(u.id))
            return jsonify({
                'access_token': access,
                'refresh_token': refresh,
                'expires_in': ACCESS_TTL_MINUTES * 60,
            }), 200
    except jwt.ExpiredSignatureError:
        return _err('REFRESH_TOKEN_INVALID', 'Refresh token expired', 401)
    except jwt.InvalidTokenError:
        return _err('REFRESH_TOKEN_INVALID', 'Invalid refresh token', 401)


@app.route('/auth/validate', methods=['POST'])
def auth_validate():
    """Внутренний эндпоинт для Gateway: проверка access token, возврат uid и role."""
    auth = request.headers.get('Authorization')
    if not auth or not auth.startswith('Bearer '):
        return jsonify({'valid': False}), 401
    token = auth[7:]
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=['HS256'])
        if payload.get('type') != 'access':
            return jsonify({'valid': False}), 401
        return jsonify({'valid': True, 'uid': payload['sub'], 'role': payload.get('role', 'USER')}), 200
    except jwt.ExpiredSignatureError:
        return jsonify({'valid': False, 'error_code': 'TOKEN_EXPIRED'}), 401
    except jwt.InvalidTokenError:
        return jsonify({'valid': False, 'error_code': 'TOKEN_INVALID'}), 401


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5001)
