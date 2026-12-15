"""Endpoints: CRUD for projects, tasks and timer modes of the current user."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import CurrentUser, DbSession
from app.models import Task
from app.models.enums import TaskStatus
from app.schemas.common import Page, PageParams, page_params
from app.schemas.planning import (
    ModeCreate,
    ModeRead,
    ModeUpdate,
    ProjectCreate,
    ProjectRead,
    ProjectUpdate,
    TaskCreate,
    TaskRead,
    TaskUpdate,
)
from app.services.planning import ModeService, ProjectService, TaskService

projects_router = APIRouter(prefix="/projects", tags=["Проєкти"])
tasks_router = APIRouter(prefix="/tasks", tags=["Задачі"])
modes_router = APIRouter(prefix="/modes", tags=["Режими таймера"])
Paging = Annotated[PageParams, Depends(page_params)]


# ------------------------------------------------------------------ projects
@projects_router.get("", response_model=Page[ProjectRead], summary="Список проєктів")
def list_projects(user: CurrentUser, db: DbSession, page: Paging):
    items, total = ProjectService(db).list(user.id, page)
    return Page(items=items, total=total, limit=page.limit, offset=page.offset)


@projects_router.post("", response_model=ProjectRead, status_code=status.HTTP_201_CREATED, summary="Створити проєкт")
def create_project(data: ProjectCreate, user: CurrentUser, db: DbSession):
    return ProjectService(db).create(user.id, data)


@projects_router.get("/{project_id}", response_model=ProjectRead, summary="Отримати проєкт")
def get_project(project_id: uuid.UUID, user: CurrentUser, db: DbSession):
    return ProjectService(db).get(user.id, project_id)


@projects_router.patch("/{project_id}", response_model=ProjectRead, summary="Змінити проєкт")
def update_project(project_id: uuid.UUID, data: ProjectUpdate, user: CurrentUser, db: DbSession):
    return ProjectService(db).update(user.id, project_id, data)


@projects_router.delete(
    "/{project_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Видалити проєкт (задачі залишаються без проєкту)"
)
def delete_project(project_id: uuid.UUID, user: CurrentUser, db: DbSession) -> None:
    ProjectService(db).delete(user.id, project_id)


# ------------------------------------------------------------------ tasks
@tasks_router.get("", response_model=Page[TaskRead], summary="Список задач з фільтрами")
def list_tasks(
    user: CurrentUser,
    db: DbSession,
    page: Paging,
    status_filter: Annotated[TaskStatus | None, Query(alias="status")] = None,
    project_id: uuid.UUID | None = None,
    search: Annotated[str | None, Query(max_length=100)] = None,
):
    filters = []
    if status_filter:
        filters.append(Task.status == status_filter)
    if project_id:
        filters.append(Task.project_id == project_id)
    if search:
        filters.append(Task.title.ilike(f"%{search}%"))
    items, total = TaskService(db).list(user.id, page, filters, order_by=[Task.priority, Task.created_at.desc()])
    return Page(items=items, total=total, limit=page.limit, offset=page.offset)


@tasks_router.post("", response_model=TaskRead, status_code=status.HTTP_201_CREATED, summary="Створити задачу")
def create_task(data: TaskCreate, user: CurrentUser, db: DbSession):
    return TaskService(db).create(user.id, data)


@tasks_router.get("/{task_id}", response_model=TaskRead, summary="Отримати задачу")
def get_task(task_id: uuid.UUID, user: CurrentUser, db: DbSession):
    return TaskService(db).get(user.id, task_id)


@tasks_router.patch("/{task_id}", response_model=TaskRead, summary="Змінити задачу")
def update_task(task_id: uuid.UUID, data: TaskUpdate, user: CurrentUser, db: DbSession):
    return TaskService(db).update(user.id, task_id, data)


@tasks_router.delete("/{task_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Видалити задачу")
def delete_task(task_id: uuid.UUID, user: CurrentUser, db: DbSession) -> None:
    TaskService(db).delete(user.id, task_id)


# ------------------------------------------------------------------ modes
@modes_router.get("", response_model=Page[ModeRead], summary="Список режимів")
def list_modes(user: CurrentUser, db: DbSession, page: Paging):
    items, total = ModeService(db).list(user.id, page)
    return Page(items=items, total=total, limit=page.limit, offset=page.offset)


@modes_router.post("", response_model=ModeRead, status_code=status.HTTP_201_CREATED, summary="Створити режим")
def create_mode(data: ModeCreate, user: CurrentUser, db: DbSession):
    return ModeService(db).create(user.id, data)


@modes_router.get("/{mode_id}", response_model=ModeRead, summary="Отримати режим")
def get_mode(mode_id: uuid.UUID, user: CurrentUser, db: DbSession):
    return ModeService(db).get(user.id, mode_id)


@modes_router.patch("/{mode_id}", response_model=ModeRead, summary="Змінити режим")
def update_mode(mode_id: uuid.UUID, data: ModeUpdate, user: CurrentUser, db: DbSession):
    return ModeService(db).update(user.id, mode_id, data)


@modes_router.delete(
    "/{mode_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Видалити режим (заборонено, якщо є сесії з ним)"
)
def delete_mode(mode_id: uuid.UUID, user: CurrentUser, db: DbSession) -> None:
    ModeService(db).delete(user.id, mode_id)
