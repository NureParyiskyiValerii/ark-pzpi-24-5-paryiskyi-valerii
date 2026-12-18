"""Minimal message catalogue for localized API errors (Ukrainian and English)."""

from app.core.config import get_settings

MESSAGES: dict[str, dict[str, str]] = {
    "not_found": {"uk": "Ресурс «{entity}» не знайдено", "en": "{entity} not found"},
    "email_taken": {"uk": "Користувач з такою поштою вже існує", "en": "A user with this email already exists"},
    "invalid_credentials": {"uk": "Невірна пошта або пароль", "en": "Invalid email or password"},
    "inactive_user": {"uk": "Обліковий запис заблоковано", "en": "The account is disabled"},
    "not_authenticated": {"uk": "Потрібна автентифікація", "en": "Authentication required"},
    "forbidden": {"uk": "Недостатньо прав для цієї дії", "en": "You are not allowed to perform this action"},
    "invalid_device_token": {"uk": "Недійсний токен пристрою", "en": "Invalid device token"},
    "device_blocked": {"uk": "Пристрій заблоковано адміністратором", "en": "The device is blocked"},
    "invalid_pairing_code": {
        "uk": "Код прив’язки недійсний або прострочений",
        "en": "The pairing code is invalid or expired",
    },
    "conflict": {"uk": "Запис порушує обмеження цілісності: {detail}", "en": "Integrity constraint violated: {detail}"},
    "invalid_reference": {"uk": "Посилання на «{entity}» недійсне", "en": "Invalid reference to {entity}"},
    "mode_in_use": {
        "uk": "Режим використовується у фокус-сесіях і не може бути видалений",
        "en": "The mode is used by focus sessions and cannot be deleted",
    },
    "too_many_events": {
        "uk": "Забагато подій в одному пакеті (максимум {limit})",
        "en": "Too many events in one batch (max {limit})",
    },
    "validation_error": {"uk": "Помилка валідації даних", "en": "Validation error"},
    "duplicate_face": {"uk": "Грань {face} вказана кілька разів", "en": "Face {face} is listed more than once"},
    "invalid_transition": {
        "uk": "Дія «{action}» неможлива для сесії у стані «{state}»",
        "en": "Action {action} is not allowed for a session in state {state}",
    },
    "physical_priority": {
        "uk": "Сесію щойно змінено на кубику; фізична дія має пріоритет ще {seconds} с",
        "en": "The session was just changed on the cube; the physical action has priority for {seconds} more s",
    },
    "no_active_session": {"uk": "Немає активної фокус-сесії", "en": "There is no active focus session"},
    "consent_required": {
        "uk": "Потрібна згода «{consent}» на обробку даних",
        "en": "The {consent} consent is required",
    },
    "registration_closed": {
        "uk": "Реєстрацію нових користувачів тимчасово вимкнено",
        "en": "Registration of new users is disabled",
    },
    "cannot_modify_self": {
        "uk": "Адміністратор не може позбавити прав або заблокувати сам себе",
        "en": "An administrator cannot demote, block or delete their own account",
    },
    "unknown_setting": {"uk": "Невідомий параметр «{key}»", "en": "Unknown setting {key}"},
    "invalid_import": {"uk": "Файл імпорту некоректний: {detail}", "en": "Invalid import file: {detail}"},
    "invalid_period": {"uk": "Некоректний період: {detail}", "en": "Invalid period: {detail}"},
    "certificate_bad_pem": {
        "uk": "Файл сертифіката не є сертифікатом у форматі PEM",
        "en": "The certificate file is not a PEM certificate",
    },
    "certificate_bad_key": {
        "uk": "Закритий ключ має бути у форматі PEM без пароля",
        "en": "The private key must be an unencrypted PEM key",
    },
    "certificate_key_mismatch": {
        "uk": "Закритий ключ не відповідає сертифікату",
        "en": "The private key does not match the certificate",
    },
    "certificate_expired": {"uk": "Строк дії сертифіката минув", "en": "The certificate has expired"},
    "certificate_not_yet_valid": {"uk": "Сертифікат ще не діє", "en": "The certificate is not valid yet"},
}


def resolve_locale(accept_language: str | None) -> str:
    """Pick the best supported locale from an ``Accept-Language`` header (e.g. ``en-US,en;q=0.9``)."""
    settings = get_settings()
    if accept_language:
        for part in accept_language.split(","):
            code = part.split(";")[0].strip().lower()[:2]
            if code in settings.supported_locales:
                return code
    return settings.default_locale


def translate(code: str, locale: str, **params: object) -> str:
    """Return the message for ``code`` in ``locale`` with ``params`` substituted."""
    templates = MESSAGES.get(code, {})
    template = templates.get(locale) or templates.get("en") or code
    return template.format(**params)
