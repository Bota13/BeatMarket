import re
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse

from database import fetch_all, fetch_one
from security import current_user, optional_user
import storage

router = APIRouter(prefix="/api", tags=["beats"])

SOLD_EXCLUSIVE_SQL = """EXISTS (
    SELECT 1 FROM order_items oi
    JOIN orders o   ON o.id = oi.order_id AND o.status = 'paid'
    JOIN licenses x ON x.id = oi.license_id
    WHERE x.beat_id = b.id AND x.is_exclusive)"""

BEAT_COLUMNS = f"""
    b.id, b.title, b.bpm, b.description, b.created_at, b.producer_id,
    g.id AS genre_id, g.name AS genre, u.username AS producer, (u.avatar_path IS NOT NULL) AS producer_has_avatar,
    (b.preview_path IS NOT NULL) AS has_preview,
    COALESCE((SELECT array_agg(t.name ORDER BY t.name) FROM beat_tags bt JOIN tags t ON t.id = bt.tag_id
              WHERE bt.beat_id = b.id), '{{}}') AS tags,
    MIN(l.price) AS starting_price,
    {SOLD_EXCLUSIVE_SQL} AS sold_exclusive
"""
BEAT_FROM = """
    FROM beats b
    LEFT JOIN genres g   ON g.id = b.genre_id
    JOIN users u         ON u.id = b.producer_id
    LEFT JOIN licenses l ON l.beat_id = b.id
"""
GROUP_BY = "GROUP BY b.id, g.id, g.name, u.id, u.username"


def _num(row: dict) -> dict:
    if row.get("starting_price") is not None:
        row["starting_price"] = float(row["starting_price"])
    return row


TAG_EXISTS = ("EXISTS (SELECT 1 FROM beat_tags bt JOIN tags t ON t.id = bt.tag_id "
              "WHERE bt.beat_id = b.id AND t.name {op} %s)")


def _like(text: str) -> str:
    return "%" + re.sub(r"([%_\\])", r"\\\1", text) + "%"


@router.get("/tags")
def popular_tags(limit: int = Query(30, ge=1, le=100)):
    return fetch_all(
        """SELECT t.name, count(*) AS beats FROM tags t
           JOIN beat_tags bt ON bt.tag_id = t.id JOIN beats b ON b.id = bt.beat_id AND b.is_active
           GROUP BY t.id, t.name ORDER BY count(*) DESC, t.name LIMIT %s""", (limit,))


@router.get("/genres")
def genres():
    return fetch_all("SELECT id, name FROM genres ORDER BY name")


@router.get("/beats")
def list_beats(
    q: str | None = Query(None, max_length=100),
    tag: list[str] | None = Query(None),
    genre_id: int | None = None,
    producer_id: int | None = None,
    sort: Literal["new", "price_asc", "price_desc"] = "new",
    limit: int = Query(48, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    where, params = ["b.is_active"], []
    wanted = [t.strip().lstrip("#").lower() for t in (tag or []) if t.strip().lstrip("#")]
    text = ""
    if q and q.strip():
        words = q.split()
        wanted += [w[1:].lower() for w in words if w.startswith("#") and len(w) > 1]
        text = " ".join(w for w in words if not w.startswith("#")).strip()
    for t in dict.fromkeys(wanted[:5]):
        where.append(TAG_EXISTS.format(op="="))
        params.append(t)
    if text:
        where.append("(b.title ILIKE %s OR " + TAG_EXISTS.format(op="ILIKE") + ")")
        params += [_like(text), _like(text)]
    if genre_id:
        where.append("b.genre_id = %s")
        params.append(genre_id)
    if producer_id:
        where.append("b.producer_id = %s")
        params.append(producer_id)
    order = {
        "new": "b.id DESC",
        "price_asc": "starting_price ASC NULLS LAST, b.id DESC",
        "price_desc": "starting_price DESC NULLS LAST, b.id DESC",
    }[sort]
    sql = f"SELECT {BEAT_COLUMNS} {BEAT_FROM} WHERE {' AND '.join(where)} {GROUP_BY} ORDER BY {order} LIMIT %s OFFSET %s"
    return [_num(r) for r in fetch_all(sql, (*params, limit, offset))]


def _get_beat(beat_id: int, include_inactive_for=None):
    beat = fetch_one(
        f"SELECT {BEAT_COLUMNS}, b.is_active {BEAT_FROM} WHERE b.id = %s {GROUP_BY}", (beat_id,)
    )
    if beat is None:
        raise HTTPException(404, "Бит не найден")
    if not beat["is_active"]:
        u = include_inactive_for
        if not u or (u["role"] != "admin" and u["id"] != beat["producer_id"]):
            raise HTTPException(404, "Бит не найден")
    return _num(beat)


@router.get("/beats/{beat_id}")
def beat_details(beat_id: int, user=Depends(optional_user)):
    beat = _get_beat(beat_id, user)
    licenses = fetch_all(
        "SELECT id, name, price, description, is_exclusive, includes_wav FROM licenses "
        "WHERE beat_id = %s ORDER BY price, id", (beat_id,),
    )
    owned = set()
    if user:
        owned = {r["license_id"] for r in fetch_all(
            "SELECT oi.license_id FROM order_items oi JOIN orders o ON o.id = oi.order_id "
            "WHERE o.buyer_id = %s AND o.status = 'paid'", (user["id"],))}
    is_own = bool(user and user["id"] == beat["producer_id"])
    can_buy_role = bool(user is None or user["role"] in ("artist", "producer"))
    for lic in licenses:
        lic["price"] = float(lic["price"])
        lic["owned"] = lic["id"] in owned
        if lic["owned"]:
            lic["available"], lic["reason"] = False, "Уже куплено"
        elif beat["sold_exclusive"]:
            lic["available"], lic["reason"] = False, "Продан с Exclusive-лицензией"
        elif is_own:
            lic["available"], lic["reason"] = False, "Это ваш бит"
        elif not can_buy_role:
            lic["available"], lic["reason"] = False, "Администратор не покупает биты"
        else:
            lic["available"], lic["reason"] = True, None
    beat["licenses"] = licenses
    beat["has_files"] = bool(fetch_one(
        "SELECT 1 FROM beats WHERE id = %s AND mp3_path IS NOT NULL", (beat_id,)))
    return beat


@router.get("/beats/{beat_id}/preview")
def preview(beat_id: int, user=Depends(optional_user)):
    beat = _get_beat(beat_id, user)
    path = storage.resolve(storage.PREVIEW_DIR, fetch_one(
        "SELECT preview_path FROM beats WHERE id = %s", (beat_id,))["preview_path"])
    if path is None:
        raise HTTPException(404, "Превью недоступно")
    return FileResponse(path, media_type="audio/mpeg", headers={"Cache-Control": "public, max-age=3600"})


@router.get("/beats/{beat_id}/download/{fmt}")
def download(beat_id: int, fmt: Literal["mp3", "wav"], user=Depends(current_user)):
    beat = fetch_one("SELECT id, title, producer_id, mp3_path, wav_path FROM beats WHERE id = %s", (beat_id,))
    if beat is None:
        raise HTTPException(404, "Бит не найден")
    allowed = user["role"] == "admin" or user["id"] == beat["producer_id"]
    if not allowed:
        row = fetch_one(
            """SELECT bool_or(l.includes_wav) AS wav FROM order_items oi
               JOIN orders o ON o.id = oi.order_id AND o.status = 'paid' AND o.buyer_id = %s
               JOIN licenses l ON l.id = oi.license_id AND l.beat_id = %s""",
            (user["id"], beat_id),
        )
        if row is None or row["wav"] is None:
            raise HTTPException(403, "Нет лицензии на этот бит")
        if fmt == "wav" and not row["wav"]:
            raise HTTPException(403, "WAV доступен с лицензиями Premium и Exclusive")
    path = storage.resolve(storage.FULL_DIR, beat[f"{fmt}_path"])
    if path is None:
        raise HTTPException(404, "Файл отсутствует")
    safe = re.sub(r"[^\w\-. ]+", "_", beat["title"]).strip() or "beat"
    return FileResponse(
        path, filename=f"{safe}.{fmt}",
        media_type="audio/mpeg" if fmt == "mp3" else "audio/wav",
        headers={"Cache-Control": "private, no-store"},
    )
