"""FastAPI application factory – the entry point of the FocusCube server."""

from fastapi import APIRouter, FastAPI
from sqlalchemy import text

from app.api.deps import DbSession
from app.api.v1.admin import admin_router
from app.api.v1.auth_users import auth_router, consent_router, me_router
from app.api.v1.devices import devices_router, gateway_router
from app.api.v1.focus import plans_router, sessions_router, stats_router
from app.api.v1.planning import modes_router, projects_router, tasks_router
from app.core.config import get_settings
from app.core.errors import register_exception_handlers

DESCRIPTION = """
REST API серверної частини **FocusCube** – системи керування фокус-сесіями та задачами
з фізичним IoT-таймером.

* Користувачі автентифікуються JWT-токеном (кнопка **Authorize**).
* IoT-пристрої автентифікуються заголовком `X-Device-Token`, отриманим під час прив’язки.
* Мова повідомлень про помилки обирається заголовком `Accept-Language` (`uk` або `en`).
"""


def create_app() -> FastAPI:
    """Build the application: routers, error handlers and the health check."""
    settings = get_settings()
    app = FastAPI(title=settings.app_name, version="0.3.0", description=DESCRIPTION, debug=settings.debug)
    register_exception_handlers(app)

    api = APIRouter(prefix=settings.api_prefix)
    for router in (
        auth_router,
        me_router,
        consent_router,
        projects_router,
        tasks_router,
        modes_router,
        devices_router,
        gateway_router,
        sessions_router,
        plans_router,
        stats_router,
        admin_router,
    ):
        api.include_router(router)

    @api.get("/health", tags=["Службові"], summary="Перевірити роботу сервера та БД")
    def health(db: DbSession) -> dict[str, str]:
        db.execute(text("SELECT 1"))
        return {"status": "ok", "database": "ok"}

    app.include_router(api)
    return app


app = create_app()
