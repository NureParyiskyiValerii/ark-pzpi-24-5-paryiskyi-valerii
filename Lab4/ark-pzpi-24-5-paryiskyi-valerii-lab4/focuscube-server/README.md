# FocusCube – серверна частина

Програмна система для керування фокус-сесіями та задачами з фізичним IoT-таймером «FocusCube».
Цей каталог містить серверну частину: базу даних PostgreSQL, REST API на FastAPI, бізнес-логіку
(автомат станів сесії, розв'язання конфліктів, синхронізація часу, статистика, планування) та
функції адміністрування (налаштування, аудит, моніторинг, експорт/імпорт, резервні копії).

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
├── domain/         чисті функції бізнес-логіки без БД: інтервали, автомат станів,
│                   оцінка зсуву годинника, статистика, планувальник
├── services/       бізнес-правила та межі транзакцій
├── repositories/   доступ до БД (CRUD через ORM, без commit)
├── models/         ORM-моделі (14 таблиць) і переліки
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
репозиторії виконують запити до БД. Обчислення винесено в `app/domain`, тому їх можна тестувати
без бази даних.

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
TEST_DATABASE_URL=postgresql+psycopg://focuscube:focuscube@localhost:5433/focuscube_test pytest
ruff check .
```

Те саме всередині контейнера:

```bash
docker compose exec -e TEST_DATABASE_URL=postgresql+psycopg://focuscube:focuscube@db:5432/focuscube_test api pytest
```

## Автентифікація

- **Користувачі**: `POST /api/v1/auth/login` (form-data `username`, `password`) повертає JWT;
  далі заголовок `Authorization: Bearer <token>`. У Swagger достатньо натиснути **Authorize**.
- **IoT-пристрої**: користувач отримує код `POST /api/v1/devices/pairing-codes`, пристрій
  викликає `POST /api/v1/device/pair` з цим кодом і отримує токен для заголовка `X-Device-Token`.

Мова повідомлень про помилки обирається заголовком `Accept-Language` (`uk` – за замовчуванням, `en`).

## Бізнес-логіка

- **Автомат станів сесії** (`app/domain/state_machine.py`): `running`, `paused`, `on_break`,
  `completed`, `abandoned`. Недозволений перехід повертає 409 `invalid_transition`.
- **Фізичний пріоритет кубика**: якщо клієнт змінив сесію, а кубик надіслав подію в межах
  `conflict_window_seconds`, перемагає кубик; зміна з клієнта в цьому вікні отримує 409
  `physical_priority`. Події, старші за останній перехід сесії, позначаються як `stale`.
- **Синхронізація часу** (`POST /device/clock-sync`): зсув годинника оцінюється за схемою NTP
  (θ = ((t1−t0)+(t2−t3))/2) як медіана по кращій половині вимірів за затримкою. Час подій
  кубика виправляється на цей зсув.
- **Статистика** (`GET /stats/summary`): інтервали сесій об'єднуються методом замітання, тому
  перекриття кубика й телефона не рахується двічі; розбиття за локальними днями, середнє,
  медіана, стандартне відхилення, найдовша серія днів.
- **План на кілька днів** (`POST /plans/generate`): задачі сортуються за дедлайном (EDF) і
  розкладаються блоками по 25 хв; денна ємність дорівнює медіані історії фокусу. Текстовий
  підсумок створює шаблон або локальна модель Ollama. Потрібна згода `llm_processing`.

## Адміністрування

Усі маршрути `/api/v1/admin/*` доступні лише ролі `admin`.

- `GET/PATCH /admin/settings` – системні параметри з перевіркою типів і меж.
- `GET /admin/audit-logs` – журнал дій з фільтрами (дія, автор, період).
- `GET /admin/monitoring` – стан БД, кількість записів, час роботи сервера.
- `PATCH/DELETE /admin/users/{id}` – зміна ролі й статусу, захист від блокування себе.
- `GET /admin/export`, `POST /admin/import` – експорт і імпорт даних та налаштувань у JSON
  (формат `focuscube-export`, версія 1).
- `GET/POST /admin/backups`, `POST /admin/backups/{name}/restore` – резервні копії в каталозі
  `BACKUP_DIR` (у compose це том `backups`).

Для підсумку плану через Ollama задайте в налаштуваннях `llm_provider = "ollama"`; контейнер
`api` звертається до хоста за адресою `host.docker.internal:11434`.

## Підтримка IoT-клієнта (ЛР4)

- `GET/PATCH /devices/{id}/settings` – налаштування кубика: яскравість індикатора, гучність зумера,
  поріг нахилу грані, час утримання, тривалість довгого дотику, інтервали синхронізації.
- `GET /device/config` повертає грані з режимами, налаштування і `config_version` – короткий хеш
  усієї конфігурації. Той самий хеш приходить у відповідях `/device/time` і `/device/events`, тому
  кубик дізнається про зміну без окремого опитування.
- Щойно прив'язаний кубик одразу отримує стандартні режими на гранях 1–6 (робота, коротка перерва,
  довга перерва, зустріч, навчання, неактивна грань).
