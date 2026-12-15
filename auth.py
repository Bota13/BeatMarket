"""Регистрация, вход, выход, текущий пользователь."""
import logging
import re
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from database import db, fetch_one
from security import (
    COOKIE_SECURE, SESSION_COOKIE, SESSION_DAYS, create_session, current_user,
    destroy_session, hash_password, throttle, verify_password,
)

log = logging.getLogger("beatmarket.auth")
router = APIRouter(prefix="/api", tags=["auth"])

EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
USERNAME_RE = re.compile(r"[\w.\-]{3,30}")


class RegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=30)
    email: str = Field(max_length=100)          # длина как в users.email
    password: str = Field(min_length=8, max_length=128)
    role: Literal["artist", "producer"]


class LoginRequest(BaseModel):
    email: str = Field(max_length=100)          # email или username
    password: str = Field(max_length=128)


def _set_cookie(response: Response, token: str):
    response.set_cookie(
        key=SESSION_COOKIE, value=token, httponly=True, secure=COOKIE_SECURE,
        samesite="lax", max_age=SESSION_DAYS * 86400, path="/",
    )


@router.post("/register", status_code=201)
def register(data: RegisterRequest, request: Request):
    username, email = data.username.strip(), data.email.strip().lower()
    if not USERNAME_RE.fullmatch(username):
        raise HTTPException(400, "Username: 3–30 символов, буквы, цифры, _ . -")
    if not EMAIL_RE.fullmatch(email):
        raise HTTPException(400, "Некорректный email")
    throttle(f"reg:{request.client.host if request.client else '-'}", limit=10, window=3600)

    with db() as cur:
        cur.execute("SELECT 1 FROM users WHERE lower(email) = %s", (email,))
        if cur.fetchone():
            raise HTTPException(409, "Пользователь с таким email уже существует")
        cur.execute("SELECT 1 FROM users WHERE lower(username) = lower(%s)", (username,))
        if cur.fetchone():
            raise HTTPException(409, "Этот username уже занят")
        cur.execute(
            "INSERT INTO users (username, email, password, role) VALUES (%s, %s, %s, %s) "
            "RETURNING id, username, email, role",
            (username, email, hash_password(data.password), data.role),
        )
        user = cur.fetchone()
    return {"message": "Регистрация успешна", "user": user}


@router.post("/login")
def login(data: LoginRequest, request: Request, response: Response):
    ident = data.email.strip().lower()
    throttle(f"login:{request.client.host if request.client else '-'}:{ident}")
    user = fetch_one(
        "SELECT id, username, email, password, role FROM users "
        "WHERE lower(email) = %s OR lower(username) = %s LIMIT 1",
        (ident, ident),
    )
    if user is None or not verify_password(data.password, user["password"]):
        raise HTTPException(401, "Неверный email или пароль")
    _set_cookie(response, create_session(user["id"]))
    user.pop("password")
    return {"message": "Вход выполнен успешно", "user": user}


@router.post("/logout")
def logout(request: Request, response: Response):
    destroy_session(request.cookies.get(SESSION_COOKIE))
    response.delete_cookie(SESSION_COOKIE, path="/")
    return {"message": "Вы вышли из аккаунта"}


@router.get("/me")
def me(user=Depends(current_user)):
    cart = fetch_one("SELECT count(*) AS n FROM cart_items WHERE user_id = %s", (user["id"],))["n"]
    unread = fetch_one(
        """SELECT count(*) AS n FROM messages m JOIN conversations c ON c.id = m.conversation_id
           WHERE NOT m.is_read AND m.sender_id <> %s AND (c.user1_id = %s OR c.user2_id = %s)""",
        (user["id"],) * 3,
    )["n"]
    return {"authenticated": True, "user": user, "cart_count": cart, "unread_messages": unread}
