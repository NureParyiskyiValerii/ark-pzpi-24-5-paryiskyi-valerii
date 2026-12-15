# FocusCube – серверна частина

Програмна система для керування фокус-сесіями та задачами з фізичним IoT-таймером «FocusCube».
Цей каталог містить серверну частину: базу даних PostgreSQL та REST API на FastAPI.

## Технології

| Компонент | Засіб |
|---|---|
| Мова | Python 3.12+ |
| Вебфреймворк | FastAPI (документація OpenAPI / Swagger UI) |
| ORM та міграції | SQLAlchemy 2 (синхронний режим), Alembic |
| СКБД | PostgreSQL 16 |
| Безпека | JWT (PyJWT), Argon2id для паролів, SHA-256 для токенів пристроїв |
| Тести та якість коду | pytest, httpx, ruff |

## Архітектура

```
app/
├── api/            HTTP-рівень: маршрути та залежності (автентифікація, ролі)
│   └── v1/         auth_users, planning, devices, focus, admin
├── services/       бізнес-правила та межі транзакцій
├── repositories/   доступ до БД (CRUD через ORM, без commit)
├── models/         ORM-моделі (13 таблиць) і переліки
├── schemas/        Pydantic-схеми запитів і відповідей
├── core/           налаштування, безпека, помилки, локалізація повідомлень
└── db/             базовий клас моделей і фабрика сесій
alembic/            міграції схеми БД
tests/              інтеграційні тести API та репозиторіїв
scripts/seed.py     демонстраційні дані
docs/               діаграми (draw.io) і специфікація OpenAPI
```

Запит проходить шлях: **router → service → repository → PostgreSQL**. Маршрути лише перевіряють
вхідні дані та права, сервіси містять правила (власність ресурсів, посилання, ідемпотентність),
репозиторії виконують запити до БД.

## Запуск через Docker Compose

```bash
docker compose up --build
```

- API: http://localhost:8000/api/v1
- Swagger UI: http://localhost:8000/docs
- Adminer (перегляд БД): http://localhost:8080 – сервер `db`, користувач і пароль `focuscube`

Демонстраційні дані:

```bash
docker compose exec api python -m scripts.seed
```

Створюються обліковий запис адміністратора `admin@example.com` / `AdminPass123` і користувач
`valera@example.com` / `DemoPass123` з проєктами, задачами, кубиком, сесіями та подіями.

## Локальний запуск без Docker

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                # вказати DATABASE_URL
alembic upgrade head
uvicorn app.main:app --reload
```

## Тести

Потрібен PostgreSQL (наприклад, контейнер `db` із compose). Тести створюють окрему базу
`focuscube_test`, застосовують до неї міграції та очищують таблиці після кожного тесту.

```bash
pytest
ruff check .
```

## Автентифікація

- **Користувачі**: `POST /api/v1/auth/login` (form-data `username`, `password`) повертає JWT;
  далі заголовок `Authorization: Bearer <token>`. У Swagger достатньо натиснути **Authorize**.
- **IoT-пристрої**: користувач отримує код `POST /api/v1/devices/pairing-codes`, пристрій
  викликає `POST /api/v1/device/pair` з цим кодом і отримує токен для заголовка `X-Device-Token`.

Мова повідомлень про помилки обирається заголовком `Accept-Language` (`uk` – за замовчуванням, `en`).
