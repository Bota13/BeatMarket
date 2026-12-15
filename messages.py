"""Мессенджер: диалоги, сообщения, статус прочтения, WebSocket-уведомления."""
import asyncio
from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from database import db, fetch_all, fetch_one
from security import SESSION_COOKIE, current_user, user_from_token

router = APIRouter(prefix="/api", tags=["messages"])


class Connections:
    def __init__(self):
        self.sockets: dict[int, set[WebSocket]] = defaultdict(set)

    async def notify(self, user_id: int, payload: dict):
        for ws in list(self.sockets.get(user_id, ())):
            try:
                await ws.send_json(payload)
            except Exception:
                self.sockets[user_id].discard(ws)


connections = Connections()


class NewConversation(BaseModel):
    user_id: int | None = None
    username: str | None = Field(None, max_length=50)


class NewMessage(BaseModel):
    content: str = Field(min_length=1, max_length=2000)


def _conversation(cur, conv_id: int, user_id: int) -> dict:
    cur.execute("SELECT * FROM conversations WHERE id = %s", (conv_id,))
    conv = cur.fetchone()
    # чужой и несуществующий диалог неразличимы — не раскрываем наличие
    if conv is None or user_id not in (conv["user1_id"], conv["user2_id"]):
        raise HTTPException(404, "Диалог не найден")
    return conv


@router.get("/conversations")
def list_conversations(user=Depends(current_user)):
    return fetch_all(
        """SELECT c.id, c.created_at, u.id AS user_id, u.username, u.role,
                  lm.content AS last_message, lm.created_at AS last_at, lm.sender_id AS last_sender_id,
                  (SELECT count(*) FROM messages m WHERE m.conversation_id = c.id
                     AND NOT m.is_read AND m.sender_id <> %(me)s) AS unread
           FROM conversations c
           JOIN users u ON u.id = CASE WHEN c.user1_id = %(me)s THEN c.user2_id ELSE c.user1_id END
           LEFT JOIN LATERAL (SELECT content, created_at, sender_id FROM messages
                              WHERE conversation_id = c.id ORDER BY id DESC LIMIT 1) lm ON TRUE
           WHERE c.user1_id = %(me)s OR c.user2_id = %(me)s
           ORDER BY COALESCE(lm.created_at, c.created_at) DESC""", {"me": user["id"]})


@router.post("/conversations", status_code=201)
def create_conversation(data: NewConversation, user=Depends(current_user)):
    with db() as cur:
        if data.user_id is not None:
            cur.execute("SELECT id FROM users WHERE id = %s", (data.user_id,))
        elif data.username:
            cur.execute("SELECT id FROM users WHERE lower(username) = lower(%s)", (data.username.strip(),))
        else:
            raise HTTPException(400, "Укажите получателя")
        other = cur.fetchone()
        if other is None:
            raise HTTPException(404, "Пользователь не найден")
        if other["id"] == user["id"]:
            raise HTTPException(400, "Нельзя написать самому себе")
        a, b = sorted((user["id"], other["id"]))
        cur.execute(
            "SELECT id FROM conversations WHERE LEAST(user1_id, user2_id) = %s AND GREATEST(user1_id, user2_id) = %s",
            (a, b))
        row = cur.fetchone()
        if row is None:
            cur.execute("INSERT INTO conversations (user1_id, user2_id) VALUES (%s, %s) "
                        "ON CONFLICT (LEAST(user1_id, user2_id), GREATEST(user1_id, user2_id)) DO NOTHING "
                        "RETURNING id", (user["id"], other["id"]))
            row = cur.fetchone()
            if row is None:
                cur.execute("SELECT id FROM conversations WHERE LEAST(user1_id, user2_id) = %s "
                            "AND GREATEST(user1_id, user2_id) = %s", (a, b))
                row = cur.fetchone()
    return {"id": row["id"]}


@router.get("/conversations/{conv_id}/messages")
def get_messages(conv_id: int, after_id: int = Query(0, ge=0), user=Depends(current_user)):
    with db() as cur:
        conv = _conversation(cur, conv_id, user["id"])
        cur.execute("UPDATE messages SET is_read = TRUE WHERE conversation_id = %s AND sender_id <> %s AND NOT is_read",
                    (conv_id, user["id"]))
        cur.execute(
            """SELECT id, sender_id, content, is_read, created_at FROM messages
               WHERE conversation_id = %s AND id > %s ORDER BY id LIMIT 500""", (conv_id, after_id))
        return cur.fetchall()


def _insert_message(conv_id: int, user_id: int, content: str):
    content = content.strip()
    if not content:
        raise HTTPException(400, "Пустое сообщение")
    with db() as cur:
        conv = _conversation(cur, conv_id, user_id)
        cur.execute("INSERT INTO messages (conversation_id, sender_id, content) VALUES (%s,%s,%s) "
                    "RETURNING id, sender_id, content, is_read, created_at", (conv_id, user_id, content))
        msg = cur.fetchone()
    recipient = conv["user2_id"] if conv["user1_id"] == user_id else conv["user1_id"]
    return msg, recipient


@router.post("/conversations/{conv_id}/messages", status_code=201)
async def send_message(conv_id: int, data: NewMessage, user=Depends(current_user)):
    msg, recipient = await run_in_threadpool(_insert_message, conv_id, user["id"], data.content)
    await connections.notify(recipient, {"type": "message", "conversation_id": conv_id, "message_id": msg["id"]})
    return msg


def _same_origin(ws: WebSocket) -> bool:
    origin = ws.headers.get("origin")
    return origin is None or origin.split("://", 1)[-1] == ws.headers.get("host")


@router.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    user = await run_in_threadpool(user_from_token, ws.cookies.get(SESSION_COOKIE))
    if user is None or not _same_origin(ws):
        await ws.close(code=4401)
        return
    await ws.accept()
    connections.sockets[user["id"]].add(ws)
    try:
        while True:
            await ws.receive_text()      # клиент шлёт ping, содержимое игнорируем
    except WebSocketDisconnect:
        pass
    finally:
        connections.sockets[user["id"]].discard(ws)
