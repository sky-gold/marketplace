#!/usr/bin/env python3
"""
API Gateway: только маршрутизация запросов в сервисы.
Не содержит бизнес-логики. Проверяет JWT и добавляет X-User-Id, X-User-Role при проксировании.
"""
import json
import logging
import os
import time
import uuid

import jwt
import requests
from flask import Flask, request, Response, stream_with_context

app = Flask(__name__)
JWT_SECRET = os.environ.get('JWT_SECRET', 'dev-secret')
USER_SERVICE_URL = os.environ.get('USER_SERVICE_URL', 'http://user-service:5001').rstrip('/')
PRODUCT_SERVICE_URL = os.environ.get('PRODUCT_SERVICE_URL', 'http://product-service:5002').rstrip('/')
ORDER_SERVICE_URL = os.environ.get('ORDER_SERVICE_URL', 'http://order-service:5003').rstrip('/')

# Маршруты без проверки JWT
NO_AUTH_PREFIXES = ('/auth/register', '/auth/login', '/auth/refresh', '/health')


def _get_user_headers():
    """Проверить Bearer token и вернуть заголовки X-User-Id, X-User-Role или None."""
    auth = request.headers.get('Authorization')
    if not auth or not auth.startswith('Bearer '):
        return None, ('TOKEN_INVALID', 401)
    token = auth[7:]
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=['HS256'])
        if payload.get('type') != 'access':
            return None, ('TOKEN_INVALID', 401)
        return {'X-User-Id': payload['sub'], 'X-User-Role': payload.get('role', 'USER')}, None
    except jwt.ExpiredSignatureError:
        return None, ('TOKEN_EXPIRED', 401)
    except jwt.InvalidTokenError:
        return None, ('TOKEN_INVALID', 401)


def _proxy(url: str, add_headers: dict = None):
    """Проксировать текущий запрос на url и вернуть ответ."""
    headers = {k: v for k, v in request.headers if k.lower() not in ('host', 'connection', 'content-length')}
    if add_headers:
        headers.update(add_headers)
    data = request.get_data()
    params = request.args
    try:
        r = requests.request(
            request.method,
            url,
            headers=headers,
            data=data,
            params=params,
            stream=True,
            timeout=30,
        )
    except requests.RequestException as e:
        logging.exception('Proxy error: %s', e)
        return jsonify({'error_code': 'SERVICE_UNAVAILABLE', 'message': str(e), 'details': None}), 503
    excluded = ('content-encoding', 'transfer-encoding')
    resp_headers = {k: v for k, v in r.headers.items() if k.lower() not in excluded}
    return Response(
        stream_with_context(r.iter_content(chunk_size=8192)),
        status=r.status_code,
        headers=resp_headers,
    )


@app.before_request
def before_request():
    request.request_id = str(uuid.uuid4())
    request.start_time = time.perf_counter()


@app.after_request
def after_request(response):
    duration_ms = round((time.perf_counter() - getattr(request, 'start_time', 0)) * 1000)
    log_entry = {
        'request_id': getattr(request, 'request_id', ''),
        'method': request.method,
        'endpoint': request.path,
        'status_code': response.status_code,
        'duration_ms': duration_ms,
        'user_id': getattr(request, 'user_id', None),
        'timestamp': time.strftime('%Y-%m-%dT%H:%M:%S.000Z', time.gmtime()),
    }
    if request.method in ('POST', 'PUT', 'DELETE') and request.get_data():
        try:
            body = request.get_json(silent=True)
            if body:
                for k in ('password', 'refresh_token', 'access_token'):
                    if k in body and body[k]:
                        body = dict(body); body[k] = '***'
                log_entry['request_body'] = body
        except Exception:
            pass
    logging.info(json.dumps(log_entry))
    response.headers['X-Request-Id'] = getattr(request, 'request_id', '')
    return response


@app.route('/health', methods=['GET'])
def health():
    return jsonify({'status': 'OK'}), 200


def _require_auth():
    for prefix in NO_AUTH_PREFIXES:
        if request.path.rstrip('/').startswith(prefix.rstrip('/')):
            return True, {}
    user_headers, err = _get_user_headers()
    if err:
        return False, err
    request.user_id = user_headers.get('X-User-Id')
    return True, user_headers


@app.route('/auth/<path:path>', methods=['GET', 'POST', 'PUT', 'DELETE'])
def proxy_auth(path):
    ok, extra = _require_auth()
    if not ok:
        msg = 'Token expired' if extra[0] == 'TOKEN_EXPIRED' else 'Invalid or missing token'
        return jsonify({'error_code': extra[0], 'message': msg, 'details': None}), extra[1]
    url = f'{USER_SERVICE_URL}/auth/{path}'
    return _proxy(url, extra)


@app.route('/products', methods=['GET', 'POST'])
@app.route('/products/<id>', methods=['GET', 'PUT', 'DELETE'])
def proxy_products(id=None):
    ok, extra = _require_auth()
    if not ok:
        msg = 'Token expired' if extra[0] == 'TOKEN_EXPIRED' else 'Invalid or missing token'
        return jsonify({'error_code': extra[0], 'message': msg, 'details': None}), extra[1]
    path = f'/products/{id}' if id else '/products'
    url = f'{PRODUCT_SERVICE_URL}{path}'
    return _proxy(url, extra)


@app.route('/orders', methods=['GET', 'POST'])
@app.route('/orders/<id>', methods=['GET', 'PUT'])
@app.route('/orders/<id>/cancel', methods=['POST'])
def proxy_orders(id=None):
    ok, extra = _require_auth()
    if not ok:
        msg = 'Token expired' if extra[0] == 'TOKEN_EXPIRED' else 'Invalid or missing token'
        return jsonify({'error_code': extra[0], 'message': msg, 'details': None}), extra[1]
    path = request.path
    url = f'{ORDER_SERVICE_URL}{path}'
    return _proxy(url, extra)


@app.route('/promo-codes', methods=['POST'])
def proxy_promo_codes():
    ok, extra = _require_auth()
    if not ok:
        msg = 'Token expired' if extra[0] == 'TOKEN_EXPIRED' else 'Invalid or missing token'
        return jsonify({'error_code': extra[0], 'message': msg, 'details': None}), extra[1]
    return _proxy(f'{ORDER_SERVICE_URL}/promo-codes', extra)


def jsonify(d):
    return Response(json.dumps(d), mimetype='application/json')


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO, format='%(message)s')
    app.run(host='0.0.0.0', port=5000)
