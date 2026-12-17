import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from database import db, fetch_all, fetch_one
from routers.producer import remove_beat
from security import require_roles

router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_roles("admin"))])


@router.get("/stats")
def stats():
    row = fetch_one(
        """SELECT (SELECT count(*) FROM users) AS users,
                  (SELECT count(*) FROM users WHERE role = 'producer') AS producers,
                  (SELECT count(*) FROM users WHERE role = 'artist') AS artists,
                  (SELECT count(*) FROM beats WHERE is_active) AS beats,
                  (SELECT count(*) FROM orders) AS orders,
                  (SELECT count(*) FROM orders WHERE status = 'paid') AS paid_orders,
                  (SELECT COALESCE(sum(total_amount), 0) FROM orders WHERE status = 'paid') AS revenue""")
    row["revenue"] = float(row["revenue"])
    return row


@router.get("/users")
def users():
    return fetch_all(
        """SELECT u.id, u.username, u.email, u.role,
                  (SELECT count(*) FROM beats b WHERE b.producer_id = u.id AND b.is_active) AS beats,
                  (SELECT count(*) FROM orders o WHERE o.buyer_id = u.id AND o.status = 'paid') AS orders
           FROM users u ORDER BY u.id""")


@router.get("/beats")
def beats():
    rows = fetch_all(
        """SELECT b.id, b.title, b.created_at, g.name AS genre, u.username AS producer,
                  (SELECT MIN(price) FROM licenses WHERE beat_id = b.id) AS starting_price
           FROM beats b JOIN users u ON u.id = b.producer_id LEFT JOIN genres g ON g.id = b.genre_id
           WHERE b.is_active ORDER BY b.id DESC""")
    for r in rows:
        r["starting_price"] = float(r["starting_price"]) if r["starting_price"] is not None else None
    return rows


@router.delete("/beats/{beat_id}")
def delete_beat(beat_id: int):
    with db() as cur:
        cur.execute("SELECT 1 FROM beats WHERE id = %s AND is_active FOR UPDATE", (beat_id,))
        if not cur.fetchone():
            raise HTTPException(404, "Бит не найден")
        result = remove_beat(cur, beat_id)
    return {"message": "Бит удалён" if result == "deleted" else "Бит снят с публикации (есть покупки)"}


@router.get("/orders")
def orders():
    rows = fetch_all(
        """SELECT o.id, o.total_amount, o.status, o.created_at, u.username AS buyer,
                  (SELECT count(*) FROM order_items WHERE order_id = o.id) AS items
           FROM orders o JOIN users u ON u.id = o.buyer_id ORDER BY o.id DESC LIMIT 500""")
    for r in rows:
        r["total_amount"] = float(r["total_amount"])
    return rows


class GenreIn(BaseModel):
    name: str = Field(min_length=2, max_length=50)


@router.get("/genres")
def genres():
    return fetch_all(
        """SELECT g.id, g.name, (SELECT count(*) FROM beats b WHERE b.genre_id = g.id AND b.is_active) AS beats
           FROM genres g ORDER BY g.name""")


@router.post("/genres", status_code=201)
def add_genre(data: GenreIn):
    name = re.sub(r"\s+", " ", data.name).strip()
    if len(name) < 2:
        raise HTTPException(400, "Слишком короткое название жанра")
    with db() as cur:
        cur.execute("SELECT 1 FROM genres WHERE lower(name) = lower(%s)", (name,))
        if cur.fetchone():
            raise HTTPException(409, "Такой жанр уже есть")
        cur.execute("INSERT INTO genres (name) VALUES (%s) RETURNING id, name", (name,))
        return cur.fetchone()


@router.delete("/genres/{genre_id}")
def delete_genre(genre_id: int):
    with db() as cur:
        cur.execute("SELECT 1 FROM genres WHERE id = %s FOR UPDATE", (genre_id,))
        if not cur.fetchone():
            raise HTTPException(404, "Жанр не найден")
        cur.execute("SELECT 1 FROM beats WHERE genre_id = %s LIMIT 1", (genre_id,))
        if cur.fetchone():
            raise HTTPException(409, "Жанр используется в битах — удалить нельзя")
        cur.execute("DELETE FROM genres WHERE id = %s", (genre_id,))
    return {"message": "Жанр удалён"}
