import re

from typing import Literal
from pydantic import BaseModel, Field
from psycopg2.errors import UniqueViolation

from database import register_user, login_user, create_session, get_current_user
from pathlib import Path
from database import get_beats

from fastapi import HTTPException, Response, Request
from fastapi.responses import FileResponse, JSONResponse

from app import app



class RegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=30)
    email: str = Field(max_length=254)
    password: str = Field(min_length=8, max_length=128)
    role: Literal["artist", "producer"]

class LoginRequest(BaseModel):
    email: str
    password: str


@app.post("/api/register", status_code=201)
def register(data: RegisterRequest):
    if not re.fullmatch(
        r"[^@\s]+@[^@\s]+\.[^@\s]+",
        data.email
    ):
        raise HTTPException(
            status_code=400,
            detail="Некорректный email"
        )

    try:
        user = register_user(
            data.username.strip(),
            data.email.strip().lower(),
            data.password,
            data.role
        )

        return {
            "message": "Регистрация успешна",
            "user": user
        }

    except UniqueViolation:
        raise HTTPException(
            status_code=409,
            detail="Такой username или email уже существует"
        )

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Ошибка регистрации"
        )

BASE_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = BASE_DIR / "templates"


def get_page(filename: str):
    path = TEMPLATES_DIR / filename

    if not path.is_file():
        raise HTTPException(
            status_code=404,
            detail="Страница не найдена"
        )

    return FileResponse(path)


@app.get("/")
def home():
    return get_page("index.html")


@app.get("/catalog")
def catalog_page():
    return get_page("catalog.html")


@app.get("/beats/{beat_id}")
def beat_page(beat_id: int):
    return get_page("beat.html")


@app.get("/login")
def login_page():
    return get_page("login.html")


@app.get("/register")
def register_page():
    return get_page("register.html")


@app.get("/profile")
def profile_page():
    return get_page("profile.html")


@app.get("/cart")
def cart_page():
    return get_page("cart.html")


@app.get("/purchases")
def purchases_page():
    return get_page("purchases.html")


@app.get("/messages")
def messages_page():
    return get_page("messages.html")


@app.get("/producer")
def producer_page():
    return get_page("producer.html")


@app.get("/producer/upload")
def producer_upload_page():
    return get_page("upload.html")


@app.get("/admin")
def admin_page():
    return get_page("admin.html")


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "application": "BeatMarket"
    }


@app.get("/api/beats")
def beats():
    try:
        result = get_beats()
        print("CATALOG RESULT:", result)
        return result

    except Exception as error:
        print("CATALOG ERROR:", repr(error))
        raise HTTPException(
            status_code=500,
            detail=str(error)
        )

@app.get("/api/beats/{beat_id}")
def beat_details(beat_id: int):
    raise HTTPException(
        status_code=501,
        detail="Функция пока не реализована"
    )
@app.post("/api/login")
def login(data: LoginRequest, response: Response):
    user = login_user(
        data.email.strip().lower(),
        data.password
    )

    if user is None:
        raise HTTPException(
            status_code=401,
            detail="Неверный email или пароль"
        )

    token = create_session(user["id"])

    response.set_cookie(
        key="session_token",
        value=token,
        httponly=True,
        secure=False,
        samesite="lax",
        max_age=604800,
        path="/"
    )

    return {
        "message": "Вход выполнен успешно",
        "user": user
    }

@app.get("/api/me")
def get_me(request: Request):
    token = request.cookies.get("session_token")

    user = get_current_user(token)

    if user is None:
        raise HTTPException(
            status_code=401,
            detail="Вы не авторизованы"
        )

    return {
        "authenticated": True,
        "user": user
    }
