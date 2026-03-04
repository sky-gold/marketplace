# API Gateway

**Зона ответственности**  
Единая точка входа. **Только маршрутизация** запросов в сервисы, без бизнес-логики:
- Проверка JWT и добавление заголовков `X-User-Id`, `X-User-Role` при проксировании
- Проксирование `/auth/*` → User Service
- Проксирование `/products/*` → Product Service
- Проксирование `/orders/*`, `/promo-codes/*` → Order Service
- Логирование запросов (JSON), заголовок `X-Request-Id` в ответе

**Владеемые данные**  
Нет. Конфигурация маршрутов (переменные окружения: `USER_SERVICE_URL`, `PRODUCT_SERVICE_URL`, `ORDER_SERVICE_URL`).

**Запуск**  
Через общий docker-compose из корня репозитория: `docker compose up --build`.  
Проверка: `curl http://localhost:5000/health` → `{"status":"OK"}`.
