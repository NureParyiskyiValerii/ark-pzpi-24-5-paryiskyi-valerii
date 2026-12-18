"""Administrator endpoints: users, devices, system settings, audit log, monitoring, data and backups."""

import json
import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, File, Query, UploadFile, status
from fastapi.responses import FileResponse, JSONResponse

from app.api.deps import AdminUser, ClientIp, DbSession
from app.core.errors import ValidationFailedError
from app.models.enums import DeviceStatus
from app.schemas.admin import AuditLogRead, BackupRead, CertificateRead, ImportResult, SettingRead, SigningKeyRead
from app.schemas.common import Page, PageParams, page_params
from app.schemas.device import DeviceAdminUpdate, DeviceRead
from app.schemas.user import UserAdminUpdate, UserRead
from app.services.admin_data import SECTIONS, AdminDataService
from app.services.audit import AuditService
from app.services.certificates import CertificateService
from app.services.devices import DeviceService
from app.services.settings import SettingsService
from app.services.users import UserService

admin_router = APIRouter(prefix="/admin", tags=["Адміністрування"])
Paging = Annotated[PageParams, Depends(page_params)]
Sections = Annotated[tuple[str, ...], Query(description="Розділи: settings, data")]
ImportSections = Annotated[
    tuple[str, ...] | None, Query(description="Розділи для імпорту; за замовчуванням усі, що є у файлі")
]


# ------------------------------------------------------------------ users and roles
@admin_router.get("/users", response_model=Page[UserRead], summary="Усі користувачі з пошуком")
def list_users(_: AdminUser, db: DbSession, page: Paging, search: Annotated[str | None, Query(max_length=100)] = None):
    items, total = UserService(db).list_all(page, search)
    return Page(items=items, total=total, limit=page.limit, offset=page.offset)


@admin_router.get("/users/{user_id}", response_model=UserRead, summary="Отримати користувача")
def get_user(user_id: uuid.UUID, _: AdminUser, db: DbSession):
    return UserService(db).get(user_id)


@admin_router.patch("/users/{user_id}", response_model=UserRead, summary="Змінити роль або заблокувати користувача")
def update_user(user_id: uuid.UUID, data: UserAdminUpdate, admin: AdminUser, db: DbSession, ip: ClientIp):
    return UserService(db).admin_update(user_id, data, admin, ip)


@admin_router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Видалити користувача")
def delete_user(user_id: uuid.UUID, admin: AdminUser, db: DbSession, ip: ClientIp) -> None:
    UserService(db).admin_delete(user_id, admin, ip)


# ------------------------------------------------------------------ devices
@admin_router.get("/devices", response_model=Page[DeviceRead], summary="Усі пристрої системи")
def list_all_devices(
    _: AdminUser,
    db: DbSession,
    page: Paging,
    status_filter: Annotated[DeviceStatus | None, Query(alias="status")] = None,
):
    items, total = DeviceService(db).list_all(page, status_filter)
    return Page(items=items, total=total, limit=page.limit, offset=page.offset)


@admin_router.patch("/devices/{device_id}", response_model=DeviceRead, summary="Заблокувати або розблокувати пристрій")
def set_device_status(device_id: uuid.UUID, data: DeviceAdminUpdate, admin: AdminUser, db: DbSession, ip: ClientIp):
    return DeviceService(db).set_status(device_id, data.status, admin, ip)


# ------------------------------------------------------------------ system settings
@admin_router.get("/settings", response_model=list[SettingRead], summary="Системні параметри")
def get_settings_list(_: AdminUser, db: DbSession):
    return SettingsService(db).describe()


@admin_router.patch("/settings", response_model=list[SettingRead], summary="Змінити системні параметри")
def update_settings(
    admin: AdminUser,
    db: DbSession,
    ip: ClientIp,
    changes: Annotated[dict[str, Any], Body(examples=[{"conflict_window_seconds": 10, "registration_open": False}])],
):
    service = SettingsService(db)
    service.update(admin, changes, ip)
    return service.describe()


# ------------------------------------------------------------------ audit and monitoring
@admin_router.get("/audit-logs", response_model=Page[AuditLogRead], summary="Журнал аудиту")
def list_audit_logs(
    _: AdminUser,
    db: DbSession,
    page: Paging,
    action: Annotated[str | None, Query(description="Префікс дії, наприклад settings або user")] = None,
    actor_id: uuid.UUID | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
):
    items, total = AuditService(db).search(page, action=action, actor_id=actor_id, date_from=date_from, date_to=date_to)
    return Page(items=items, total=total, limit=page.limit, offset=page.offset)


@admin_router.get("/monitoring", summary="Моніторинг активності системи")
def monitoring(_: AdminUser, db: DbSession) -> dict[str, Any]:
    return AdminDataService(db).monitoring()


# ------------------------------------------------------------------ export / import
@admin_router.get("/export", summary="Експортувати налаштування та дані (JSON-файл)")
def export_data(admin: AdminUser, db: DbSession, ip: ClientIp, sections: Sections = SECTIONS) -> JSONResponse:
    document = AdminDataService(db).export(list(sections))
    AuditService(db).log(admin, "data.export", "system", details={"sections": list(sections)}, ip=ip)
    db.commit()
    filename = f"focuscube-export-{'-'.join(sections)}.json"
    return JSONResponse(document, headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@admin_router.post("/import", response_model=ImportResult, summary="Імпортувати налаштування та/або дані з файлу")
def import_data(
    admin: AdminUser,
    db: DbSession,
    ip: ClientIp,
    file: Annotated[UploadFile, File(description="Файл, отриманий з /admin/export або резервна копія")],
    sections: ImportSections = None,
):
    """Обрані розділи (за замовчуванням – усі, що є у файлі) замінюються повністю в одній транзакції;
    у разі помилки нічого не змінюється."""
    try:
        document = json.loads(file.file.read().decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValidationFailedError("invalid_import", detail="not a JSON file") from exc
    if not isinstance(document, dict):
        raise ValidationFailedError("invalid_import", detail="not an export document")
    chosen = list(sections) if sections else [name for name in SECTIONS if name in document]
    return ImportResult(imported=AdminDataService(db).import_document(document, chosen, admin, ip))


# ------------------------------------------------------------------ backups
@admin_router.post(
    "/backups", response_model=BackupRead, status_code=status.HTTP_201_CREATED, summary="Створити резервну копію"
)
def create_backup(admin: AdminUser, db: DbSession, ip: ClientIp):
    return AdminDataService(db).create_backup(admin, ip)


@admin_router.get("/backups", response_model=list[BackupRead], summary="Список резервних копій")
def list_backups(_: AdminUser, db: DbSession):
    return AdminDataService(db).list_backups()


@admin_router.get("/backups/{name}", summary="Завантажити резервну копію")
def download_backup(name: str, _: AdminUser, db: DbSession) -> FileResponse:
    path = AdminDataService(db).backup_path(name)
    return FileResponse(path, media_type="application/json", filename=name)


@admin_router.post(
    "/backups/{name}/restore", response_model=ImportResult, summary="Відновити систему з резервної копії"
)
def restore_backup(name: str, admin: AdminUser, db: DbSession, ip: ClientIp):
    return ImportResult(imported=AdminDataService(db).restore_backup(name, admin, ip))


# ------------------------------------------------------------------ certificates and signing keys
@admin_router.get("/certificates", response_model=CertificateRead, summary="TLS-сертифікат зворотного проксі")
def get_certificate(_: AdminUser, db: DbSession):
    return CertificateService(db).info()


@admin_router.put("/certificates", response_model=CertificateRead, summary="Замінити TLS-сертифікат і ключ")
def replace_certificate(
    admin: AdminUser,
    db: DbSession,
    ip: ClientIp,
    certificate: Annotated[UploadFile, File(description="Сертифікат PEM, можна з ланцюжком")],
    private_key: Annotated[UploadFile, File(description="Закритий ключ PEM без пароля")],
):
    return CertificateService(db).replace(certificate.file.read(), private_key.file.read(), admin, ip)


@admin_router.get("/signing-keys", response_model=list[SigningKeyRead], summary="Ключі підпису токенів")
def list_signing_keys(_: AdminUser, db: DbSession):
    return CertificateService(db).signing_keys()


@admin_router.post("/signing-keys/rotate", response_model=list[SigningKeyRead], summary="Ротація ключа підпису токенів")
def rotate_signing_key(admin: AdminUser, db: DbSession, ip: ClientIp):
    return CertificateService(db).rotate_signing_key(admin, ip)
