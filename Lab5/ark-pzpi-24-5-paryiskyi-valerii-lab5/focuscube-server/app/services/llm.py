"""Text summary of a period: a local language model (Ollama) or a built-in template.

The template generator is deterministic and works offline; it is also the fallback when
Ollama is not running, so plan generation never fails because of the model.
The prompt asks the model to describe only the work, never abilities or mental state.
"""

import json
import logging
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Protocol

from app.domain.stats import FocusStats

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class SummaryContext:
    locale: str
    stats: FocusStats
    task_titles: dict[str, str]
    plan: dict[str, Any]


class SummaryGenerator(Protocol):
    model_name: str

    def generate(self, context: SummaryContext) -> str: ...


class LLMUnavailableError(RuntimeError):
    """The language model did not answer (not installed, not running, timeout)."""


def format_duration(seconds: float, locale: str) -> str:
    hours, minutes = divmod(round(seconds / 60), 60)
    if locale == "uk":
        return f"{hours} год {minutes:02d} хв" if hours else f"{minutes} хв"
    return f"{hours} h {minutes:02d} min" if hours else f"{minutes} min"


class TemplateSummaryGenerator:
    """Deterministic summary built from the computed statistics."""

    model_name = "template"

    def generate(self, context: SummaryContext) -> str:
        s, locale = context.stats, context.locale

        def fmt(seconds: float) -> str:
            return format_duration(seconds, locale)

        finished = s.sessions_completed + s.sessions_abandoned
        top = s.focus_by_task[0] if s.focus_by_task and s.focus_by_task[0][0] else None
        top_title = context.task_titles.get(str(top[0]), "?") if top else ""
        planned = sum(day["total_minutes"] for day in context.plan["days"]) * 60
        capacity = context.plan["capacity_minutes"]
        period = f"{s.period_start:%d.%m}–{s.period_end:%d.%m}"
        if locale == "uk":
            parts = [
                f"За період {period} час фокусу склав {fmt(s.focus_seconds)}, "
                f"у середньому {fmt(s.daily_mean_seconds)} на день.",
                f"Завершено {s.sessions_completed} з {finished} сесій ({s.completion_rate:.0%}).",
                f"Найбільше часу присвячено задачі «{top_title}» ({fmt(top[1])})." if top else "",
                f"Найдовша серія – {s.longest_streak_days} дн., перерви – {s.break_ratio:.0%} від часу фокусу.",
                f"Запропонований план розподіляє {fmt(planned)} роботи, по {capacity} хв на день.",
            ]
        else:
            parts = [
                f"In {period} you focused for {fmt(s.focus_seconds)}, {fmt(s.daily_mean_seconds)} per day on average.",
                f"{s.sessions_completed} of {finished} sessions were completed ({s.completion_rate:.0%}).",
                f"Most time went to “{top_title}” ({fmt(top[1])})." if top else "",
                f"Longest streak: {s.longest_streak_days} days; breaks took {s.break_ratio:.0%} of focus time.",
                f"The proposed plan schedules {fmt(planned)} of work, {capacity} min per day.",
            ]
        return " ".join(part for part in parts if part)


class OllamaSummaryGenerator:
    """Summary written by a local model served by Ollama (``POST /api/generate``)."""

    def __init__(self, base_url: str, model: str, timeout: float = 120.0) -> None:
        self.url = base_url.rstrip("/") + "/api/generate"
        self.model_name = f"ollama:{model}"
        self.model = model
        self.timeout = timeout

    def generate(self, context: SummaryContext) -> str:
        language = "Ukrainian" if context.locale == "uk" else "English"
        facts = {
            "period": [context.stats.period_start.isoformat(), context.stats.period_end.isoformat()],
            "focus_minutes": round(context.stats.focus_seconds / 60),
            "daily_mean_minutes": round(context.stats.daily_mean_seconds / 60),
            "sessions_completed": context.stats.sessions_completed,
            "sessions_abandoned": context.stats.sessions_abandoned,
            "longest_streak_days": context.stats.longest_streak_days,
            "break_ratio": context.stats.break_ratio,
            "top_tasks": [
                {"title": context.task_titles.get(str(t), "-"), "minutes": round(sec / 60)}
                for t, sec in context.stats.focus_by_task[:3]
                if t
            ],
            "planned_minutes_per_day": context.plan["capacity_minutes"],
        }
        prompt = (
            f"Write a short (3-4 sentences) neutral summary in {language} of this person's focus statistics "
            "and the proposed plan. Describe only the work done; do not judge abilities, health or mood. "
            f"Facts (JSON): {json.dumps(facts, ensure_ascii=False)}"
        )
        body = json.dumps({"model": self.model, "prompt": prompt, "stream": False}).encode()
        request = urllib.request.Request(self.url, data=body, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:  # noqa: S310 – configured URL
                text = json.loads(response.read()).get("response", "").strip()
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
            logger.warning("Ollama is unavailable: %s", exc)
            raise LLMUnavailableError(str(exc)) from exc
        if not text:
            raise LLMUnavailableError("empty response")
        return text
