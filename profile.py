from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from database import db, fetch_one
from security import current_user
import storage

router = APIRouter(prefix="/api", tags=["profiles"])


class ProfileUpdate(BaseModel):
    bio: str | None = Field(None, max_length=500)


@router.patch("/me/profile")
def update_profile(data: ProfileUpdate, user=Depends(current_user)):
    bio = (data.bio or "").strip() or None
    with db() as cur:
        cur.execute("UPDATE users SET bio = %s WHERE id = %s", (bio, user["id"]))
    return {"message": "Профиль сохранён", "bio": bio}


@router.post("/me/avatar")
async def upload_avatar(avatar: UploadFile = File(...), user=Depends(current_user)):
    name = await storage.save_avatar(avatar)
    try:
        with db() as cur:
            cur.execute("SELECT avatar_path FROM users WHERE id = %s FOR UPDATE", (user["id"],))
            old = cur.fetchone()["avatar_path"]
            cur.execute("UPDATE users SET avatar_path = %s WHERE id = %s", (name, user["id"]))
    except BaseException:
        storage.remove(storage.AVATAR_DIR, name)
        raise
    storage.remove(storage.AVATAR_DIR, old)
    return {"message": "Аватарка обновлена"}


@router.delete("/me/avatar")
def delete_avatar(user=Depends(current_user)):
    with db() as cur:
        cur.execute("SELECT avatar_path FROM users WHERE id = %s FOR UPDATE", (user["id"],))
        old = cur.fetchone()["avatar_path"]
        cur.execute("UPDATE users SET avatar_path = NULL WHERE id = %s", (user["id"],))
    storage.remove(storage.AVATAR_DIR, old)
    return {"message": "Аватарка удалена"}


@router.get("/users/{user_id}")
def public_profile(user_id: int):
    row = fetch_one(
        """SELECT u.id, u.username, u.role, u.bio, u.created_at, (u.avatar_path IS NOT NULL) AS has_avatar,
                  (SELECT count(*) FROM beats b WHERE b.producer_id = u.id AND b.is_active) AS beats,
                  (SELECT count(*) FROM order_items oi
                     JOIN orders o ON o.id = oi.order_id AND o.status = 'paid'
                     JOIN licenses l ON l.id = oi.license_id
                     JOIN beats b ON b.id = l.beat_id AND b.producer_id = u.id) AS sales
           FROM users u WHERE u.id = %s""", (user_id,))
    if row is None:
        raise HTTPException(404, "Пользователь не найден")
    if row["role"] != "producer":
        row["beats"] = row["sales"] = None
    return row


@router.get("/users/{user_id}/avatar")
def avatar(user_id: int):
    row = fetch_one("SELECT avatar_path FROM users WHERE id = %s", (user_id,))
    path = storage.resolve(storage.AVATAR_DIR, row["avatar_path"] if row else None)
    if path is None:
        raise HTTPException(404, "Аватарки нет")
    return FileResponse(path, media_type=storage.AVATAR_TYPES.get(path.suffix.lstrip("."), "application/octet-stream"),
                        headers={"Cache-Control": "no-cache"})
