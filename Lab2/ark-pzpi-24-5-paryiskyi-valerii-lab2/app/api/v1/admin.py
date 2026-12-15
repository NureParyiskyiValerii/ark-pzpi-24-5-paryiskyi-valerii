"""Administrator endpoints for users and devices (backups, import/export follow in the next lab)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import AdminUser, DbSession
from app.models.enums import DeviceStatus
from app.schemas.common import Page, PageParams, page_params
from app.schemas.device import DeviceAdminUpdate, DeviceRead
from app.schemas.user import UserAdminUpdate, UserRead
from app.services.devices import DeviceService
from app.services.users import UserService

admin_router = APIRouter(prefix="/admin", tags=["Адміністрування"])
Paging = Annotated[PageParams, Depends(page_params)]


@admin_router.get("/users", response_model=Page[UserRead], summary="Усі користувачі з пошуком")
def list_users(_: AdminUser, db: DbSession, page: Paging, search: Annotated[str | None, Query(max_length=100)] = None):
    items, total = UserService(db).list_all(page, search)
    return Page(items=items, total=total, limit=page.limit, offset=page.offset)


@admin_router.get("/users/{user_id}", response_model=UserRead, summary="Отримати користувача")
def get_user(user_id: uuid.UUID, _: AdminUser, db: DbSession):
    return UserService(db).get(user_id)


@admin_router.patch("/users/{user_id}", response_model=UserRead, summary="Змінити роль або заблокувати користувача")
def update_user(user_id: uuid.UUID, data: UserAdminUpdate, _: AdminUser, db: DbSession):
    return UserService(db).admin_update(user_id, data)


@admin_router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Видалити користувача")
def delete_user(user_id: uuid.UUID, _: AdminUser, db: DbSession) -> None:
    UserService(db).admin_delete(user_id)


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
def set_device_status(device_id: uuid.UUID, data: DeviceAdminUpdate, _: AdminUser, db: DbSession):
    return DeviceService(db).set_status(device_id, data.status)
