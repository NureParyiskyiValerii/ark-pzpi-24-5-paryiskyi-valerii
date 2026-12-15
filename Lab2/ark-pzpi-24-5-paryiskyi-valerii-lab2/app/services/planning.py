"""Business rules for projects, tasks and modes."""

import uuid
from typing import Any

from app.core.errors import ConflictError, ValidationFailedError
from app.models import Mode, Project, Task
from app.repositories import ModeRepository, ProjectRepository, TaskRepository
from app.services.base import OwnedResourceService


class ProjectService(OwnedResourceService[Project]):
    repository_class = ProjectRepository
    entity_name = "project"


class TaskService(OwnedResourceService[Task]):
    repository_class = TaskRepository
    entity_name = "task"

    def validate(self, user_id: uuid.UUID, values: dict[str, Any]) -> None:
        """A task may only be put into a project owned by the same user."""
        project_id = values.get("project_id")
        if project_id is not None and ProjectRepository(self.session).get_owned(project_id, user_id) is None:
            raise ValidationFailedError("invalid_reference", entity="project")


class ModeService(OwnedResourceService[Mode]):
    repository_class = ModeRepository
    entity_name = "mode"

    def before_delete(self, entity: Mode) -> None:
        """Keep history consistent: a mode referenced by sessions cannot disappear."""
        if self.repository.is_used_by_sessions(entity.id):
            raise ConflictError("mode_in_use")


DEFAULT_MODES: tuple[dict[str, Any], ...] = (
    {"name": "Work", "mode_type": "work", "duration_seconds": 25 * 60, "led_color": "#E53935", "is_default": True},
    {"name": "Short break", "mode_type": "short_break", "duration_seconds": 5 * 60, "led_color": "#43A047"},
    {"name": "Long break", "mode_type": "long_break", "duration_seconds": 15 * 60, "led_color": "#1E88E5"},
    {"name": "Meeting", "mode_type": "meeting", "duration_seconds": 60 * 60, "led_color": "#8E24AA"},
    {"name": "Study", "mode_type": "study", "duration_seconds": 45 * 60, "led_color": "#FB8C00"},
    {"name": "Idle", "mode_type": "idle", "duration_seconds": 0, "led_color": "#000000", "sound": "none"},
)
