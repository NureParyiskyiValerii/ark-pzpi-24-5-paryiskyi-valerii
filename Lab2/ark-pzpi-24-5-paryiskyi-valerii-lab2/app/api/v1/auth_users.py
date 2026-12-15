"""Endpoints: registration, login, own profile, GDPR export/erasure and consents."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, status
from fastapi.security import OAuth2PasswordRequestForm

from app.api.deps import CurrentUser, DbSession
from app.models.enums import ConsentType
from app.schemas.user import ConsentCreate, ConsentRead, TokenResponse, UserRead, UserRegister, UserUpdateMe
from app.services.users import AuthService, ConsentService, UserService

auth_router = APIRouter(prefix="/auth", tags=["Автентифікація"])
me_router = APIRouter(prefix="/users/me", tags=["Профіль користувача"])
consent_router = APIRouter(prefix="/consents", tags=["Згоди (GDPR)"])


@auth_router.post(
    "/register", response_model=UserRead, status_code=status.HTTP_201_CREATED, summary="Зареєструвати користувача"
)
def register(data: UserRegister, db: DbSession):
    """Створює обліковий запис, стартовий набір режимів і згоду на обробку даних."""
    return AuthService(db).register(data)


@auth_router.post("/login", response_model=TokenResponse, summary="Увійти та отримати JWT")
def login(form: Annotated[OAuth2PasswordRequestForm, Depends()], db: DbSession):
    """Приймає `username` (пошта) і `password` у форматі form-data – так працює кнопка **Authorize** у Swagger."""
    token, expires_in = AuthService(db).login(form.username, form.password)
    return TokenResponse(access_token=token, expires_in=expires_in)


@me_router.get("", response_model=UserRead, summary="Отримати свій профіль")
def read_me(user: CurrentUser):
    return user


@me_router.patch("", response_model=UserRead, summary="Змінити профіль і регіональні налаштування")
def update_me(data: UserUpdateMe, user: CurrentUser, db: DbSession):
    return UserService(db).update_me(user, data)


@me_router.delete("", status_code=status.HTTP_204_NO_CONTENT, summary="Видалити обліковий запис (право на забуття)")
def delete_me(user: CurrentUser, db: DbSession) -> None:
    UserService(db).delete(user)


@me_router.get("/export", summary="Експортувати всі персональні дані (JSON)")
def export_me(user: CurrentUser, db: DbSession) -> dict[str, Any]:
    return UserService(db).export(user)


@consent_router.get("", response_model=list[ConsentRead], summary="Історія згод користувача")
def list_consents(user: CurrentUser):
    return user.consents


@consent_router.post("", response_model=ConsentRead, status_code=status.HTTP_201_CREATED, summary="Надати згоду")
def grant_consent(data: ConsentCreate, user: CurrentUser, db: DbSession):
    return ConsentService(db).grant(user, data.consent_type)


@consent_router.delete("/{consent_type}", response_model=ConsentRead, summary="Відкликати згоду")
def revoke_consent(consent_type: ConsentType, user: CurrentUser, db: DbSession):
    return ConsentService(db).revoke(user, consent_type)
