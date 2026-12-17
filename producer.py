import re
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from database import db, fetch_all, fetch_one
from security import require_roles
import storage

router = APIRouter(prefix="/api/producer", tags=["producer"])
producer_only = require_roles("producer")

MAX_PRICE = Decimal("10000000")
MAX_TAGS = 10
TAG_RE = re.compile(r"[\w-]{2,30}")
TIERS = [
    ("Basic", False, False, "MP3"),
    ("Premium", False, True, "MP3 + WAV"),
    ("Exclusive", True, True, "MP3 + WAV + эксклюзивные права"),
]


def parse_price(value, label: str) -> Decimal:
    try:
        d = Decimal(str(value)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        raise HTTPException(400, f"{label}: некорректная цена")
    if d <= 0 or d > MAX_PRICE:
        raise HTTPException(400, f"{label}: цена должна быть от 0.01 до {MAX_PRICE}")
    return d


def parse_tags(raw: str | None) -> list[str]:
    """'#trap, #Dark  type_beat' -> ['trap', 'dark', 'type_beat']. Не более 10, 2–30 символов, без повторов."""
    tags: list[str] = []
    for token in re.split(r"[\s,;]+", raw or ""):
        token = token.lstrip("#").strip().lower()
        if not token:
            continue
        if not TAG_RE.fullmatch(token):
            raise HTTPException(400, f"Недопустимый хештег «{token[:30]}»: 2–30 символов, буквы, цифры, _ и -")
        if token not in tags:
            tags.append(token)
    if len(tags) > MAX_TAGS:
        raise HTTPException(400, f"Не более {MAX_TAGS} хештегов")
    return tags


def set_tags(cur, beat_id: int, tags: list[str]):
    cur.execute("DELETE FROM beat_tags WHERE beat_id = %s", (beat_id,))
    for t in tags:
        cur.execute("INSERT INTO tags (name) VALUES (%s) ON CONFLICT (name) DO NOTHING", (t,))
        cur.execute("INSERT INTO beat_tags (beat_id, tag_id) SELECT %s, id FROM tags WHERE name = %s", (beat_id, t))
    cur.execute("DELETE FROM tags WHERE NOT EXISTS (SELECT 1 FROM beat_tags WHERE tag_id = tags.id)")   # без «осиротевших»


def check_prices(basic, premium, exclusive):
    if not (basic <= premium <= exclusive):
        raise HTTPException(400, "Цены должны возрастать: Basic ≤ Premium ≤ Exclusive")


def check_genre(cur, genre_id):
    cur.execute("SELECT 1 FROM genres WHERE id = %s", (genre_id,))
    if not cur.fetchone():
        raise HTTPException(400, "Выбран несуществующий жанр")


def own_beat(cur, beat_id: int, user: dict, lock=False):
    cur.execute("SELECT * FROM beats WHERE id = %s AND is_active" + (" FOR UPDATE" if lock else ""), (beat_id,))
    beat = cur.fetchone()
    if beat is None:
        raise HTTPException(404, "Бит не найден")
    if beat["producer_id"] != user["id"] and user["role"] != "admin":
        raise HTTPException(403, "Это не ваш бит")
    return beat


def remove_beat(cur, beat_id: int):
    cur.execute("SELECT preview_path, mp3_path, wav_path FROM beats WHERE id = %s", (beat_id,))
    files = cur.fetchone()
    cur.execute("DELETE FROM cart_items WHERE license_id IN (SELECT id FROM licenses WHERE beat_id = %s)", (beat_id,))
    cur.execute("SELECT 1 FROM order_items oi JOIN licenses l ON l.id = oi.license_id WHERE l.beat_id = %s LIMIT 1",
                (beat_id,))
    if cur.fetchone():
        cur.execute("UPDATE beats SET is_active = FALSE WHERE id = %s", (beat_id,))
        storage.remove(storage.PREVIEW_DIR, files["preview_path"])
        return "archived"
    cur.execute("DELETE FROM licenses WHERE beat_id = %s", (beat_id,))
    cur.execute("DELETE FROM beats WHERE id = %s", (beat_id,))
    cur.execute("DELETE FROM tags WHERE NOT EXISTS (SELECT 1 FROM beat_tags WHERE tag_id = tags.id)")
    storage.remove(storage.PREVIEW_DIR, files["preview_path"])
    storage.remove(storage.FULL_DIR, files["mp3_path"])
    storage.remove(storage.FULL_DIR, files["wav_path"])
    return "deleted"


@router.get("/beats")
def my_beats(user=Depends(producer_only)):
    rows = fetch_all(
        """SELECT b.id, b.title, b.bpm, b.description, b.created_at, g.id AS genre_id, g.name AS genre,
                  (b.preview_path IS NOT NULL) AS has_preview, (b.mp3_path IS NOT NULL) AS has_mp3,
                  (b.wav_path IS NOT NULL) AS has_wav,
                  COALESCE((SELECT array_agg(t.name ORDER BY t.name) FROM beat_tags bt JOIN tags t ON t.id = bt.tag_id
                            WHERE bt.beat_id = b.id), '{}') AS tags,
                  (SELECT count(*) FROM order_items oi JOIN orders o ON o.id = oi.order_id AND o.status = 'paid'
                     JOIN licenses l ON l.id = oi.license_id WHERE l.beat_id = b.id) AS sales,
                  (SELECT COALESCE(sum(oi.price_at_purchase), 0) FROM order_items oi
                     JOIN orders o ON o.id = oi.order_id AND o.status = 'paid'
                     JOIN licenses l ON l.id = oi.license_id WHERE l.beat_id = b.id) AS revenue
           FROM beats b LEFT JOIN genres g ON g.id = b.genre_id
           WHERE b.producer_id = %s AND b.is_active ORDER BY b.id DESC""", (user["id"],))
    for r in rows:
        r["revenue"] = float(r["revenue"])
        r["licenses"] = [{**l, "price": float(l["price"])} for l in fetch_all(
            "SELECT id, name, price FROM licenses WHERE beat_id = %s ORDER BY price, id", (r["id"],))]
    return rows


@router.get("/stats")
def stats(user=Depends(producer_only)):
    row = fetch_one(
        """SELECT (SELECT count(*) FROM beats WHERE producer_id = %s AND is_active) AS beats,
                  count(oi.id) AS sales, COALESCE(sum(oi.price_at_purchase), 0) AS revenue
           FROM order_items oi JOIN orders o ON o.id = oi.order_id AND o.status = 'paid'
           JOIN licenses l ON l.id = oi.license_id JOIN beats b ON b.id = l.beat_id AND b.producer_id = %s""",
        (user["id"], user["id"]))
    row["revenue"] = float(row["revenue"])
    return row


@router.post("/beats", status_code=201)
async def upload_beat(
    title: str = Form(..., min_length=1, max_length=100),
    genre_id: int = Form(...),
    price_basic: str = Form(...), price_premium: str = Form(...), price_exclusive: str = Form(...),
    bpm: int | None = Form(None, ge=30, le=400),
    description: str | None = Form(None, max_length=2000),
    tags: str | None = Form(None, max_length=400),
    preview: UploadFile = File(...), mp3: UploadFile = File(...), wav: UploadFile = File(...),
    user=Depends(producer_only),
):
    tag_list = parse_tags(tags)
    prices = [parse_price(price_basic, "Basic"), parse_price(price_premium, "Premium"),
              parse_price(price_exclusive, "Exclusive")]
    check_prices(*prices)
    title = title.strip()
    if not title:
        raise HTTPException(400, "Укажите название")
    if not fetch_one("SELECT 1 FROM genres WHERE id = %s", (genre_id,)):
        raise HTTPException(400, "Выбран несуществующий жанр")

    saved = []
    try:
        p = await storage.save_audio(preview, "mp3", storage.PREVIEW_DIR, storage.MAX_PREVIEW)
        saved.append((storage.PREVIEW_DIR, p))
        m = await storage.save_audio(mp3, "mp3", storage.FULL_DIR, storage.MAX_FULL)
        saved.append((storage.FULL_DIR, m))
        w = await storage.save_audio(wav, "wav", storage.FULL_DIR, storage.MAX_FULL)
        saved.append((storage.FULL_DIR, w))
        with db() as cur:
            cur.execute(
                """INSERT INTO beats (title, price, producer_id, genre_id, bpm, description, preview_path, mp3_path, wav_path)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                (title, prices[0], user["id"], genre_id, bpm, (description or "").strip() or None, p, m, w))
            beat_id = cur.fetchone()["id"]
            for (name, excl, wav_inc, desc), price in zip(TIERS, prices):
                cur.execute("INSERT INTO licenses (beat_id, name, price, description, is_exclusive, includes_wav) "
                            "VALUES (%s,%s,%s,%s,%s,%s)", (beat_id, name, price, desc, excl, wav_inc))
            set_tags(cur, beat_id, tag_list)
    except BaseException:
        for d, n in saved:
            storage.remove(d, n)
        raise
    return {"message": "Бит опубликован", "id": beat_id}


class BeatUpdate(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=100)
    genre_id: int | None = None
    bpm: int | None = Field(None, ge=30, le=400)
    description: str | None = Field(None, max_length=2000)
    price_basic: str | None = None
    price_premium: str | None = None
    price_exclusive: str | None = None
    tags: str | None = Field(None, max_length=400)


@router.patch("/beats/{beat_id}")
def update_beat(beat_id: int, data: BeatUpdate, user=Depends(producer_only)):
    with db() as cur:
        own_beat(cur, beat_id, user, lock=True)
        fields = data.model_dump(exclude_unset=True)
        if "tags" in fields:
            set_tags(cur, beat_id, parse_tags(fields["tags"]))
        if "title" in fields:
            fields["title"] = fields["title"].strip()
            if not fields["title"]:
                raise HTTPException(400, "Название не может быть пустым")
        if fields.get("genre_id") is not None:
            check_genre(cur, fields["genre_id"])
        sets = {k: fields[k] for k in ("title", "genre_id", "bpm", "description") if k in fields}
        if sets:
            cur.execute(f"UPDATE beats SET {', '.join(k + ' = %s' for k in sets)} WHERE id = %s",
                        (*sets.values(), beat_id))
        new_prices = {k: parse_price(fields[k], k) for k in ("price_basic", "price_premium", "price_exclusive")
                      if fields.get(k) is not None}
        if new_prices:
            cur.execute("SELECT name, price FROM licenses WHERE beat_id = %s", (beat_id,))
            cur_prices = {r["name"]: r["price"] for r in cur.fetchall()}
            merged = {n: new_prices.get("price_" + n.lower(), cur_prices.get(n)) for n in ("Basic", "Premium", "Exclusive")}
            if None in merged.values():
                raise HTTPException(409, "У бита нет стандартного набора лицензий")
            check_prices(merged["Basic"], merged["Premium"], merged["Exclusive"])
            for n, p in merged.items():
                cur.execute("UPDATE licenses SET price = %s WHERE beat_id = %s AND name = %s", (p, beat_id, n))
            cur.execute("UPDATE beats SET price = %s WHERE id = %s", (merged["Basic"], beat_id))
    return {"message": "Изменения сохранены"}


@router.post("/beats/{beat_id}/files")
async def replace_files(
    beat_id: int,
    preview: UploadFile | None = File(None), mp3: UploadFile | None = File(None), wav: UploadFile | None = File(None),
    user=Depends(producer_only),
):
    """Замена аудиофайлов (в т.ч. для битов, у которых аудио ещё не было загружено)."""
    with db() as cur:
        own_beat(cur, beat_id, user)
    specs = [("preview_path", preview, "mp3", storage.PREVIEW_DIR, storage.MAX_PREVIEW),
             ("mp3_path", mp3, "mp3", storage.FULL_DIR, storage.MAX_FULL),
             ("wav_path", wav, "wav", storage.FULL_DIR, storage.MAX_FULL)]
    specs = [s for s in specs if s[1] is not None and s[1].filename]
    if not specs:
        raise HTTPException(400, "Файлы не выбраны")
    new = {}
    try:
        for col, f, kind, d, mx in specs:
            new[col] = (d, await storage.save_audio(f, kind, d, mx))
        with db() as cur:
            beat = own_beat(cur, beat_id, user, lock=True)
            for col, (d, name) in new.items():
                cur.execute(f"UPDATE beats SET {col} = %s WHERE id = %s", (name, beat_id))
    except BaseException:
        for d, n in new.values():
            storage.remove(d, n)
        raise
    for col, (d, _) in new.items():
        storage.remove(d, beat[col])
    return {"message": "Файлы обновлены"}


@router.delete("/beats/{beat_id}")
def delete_beat(beat_id: int, user=Depends(producer_only)):
    with db() as cur:
        own_beat(cur, beat_id, user, lock=True)
        result = remove_beat(cur, beat_id)
    return {"message": "Бит удалён" if result == "deleted" else "Бит снят с публикации (есть покупки)"}
