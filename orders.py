"""Корзина, оформление заказа, история покупок. Цены берутся только из БД."""
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from database import db, fetch_all
from payments import payment_provider
from security import current_user, require_roles

router = APIRouter(prefix="/api", tags=["orders"])
buyer_only = require_roles("artist", "producer")


class CartAdd(BaseModel):
    license_id: int


def _problem(cur, user_id: int, lic: dict) -> str | None:
    """Почему эту лицензию нельзя купить сейчас (None — можно)."""
    if not lic["is_active"]:
        return "Бит снят с публикации"
    if lic["producer_id"] == user_id:
        return "Нельзя покупать собственный бит"
    cur.execute(
        """SELECT 1 FROM order_items oi JOIN orders o ON o.id = oi.order_id AND o.status = 'paid'
           JOIN licenses x ON x.id = oi.license_id
           WHERE x.beat_id = %s AND x.is_exclusive LIMIT 1""", (lic["beat_id"],))
    if cur.fetchone():
        return "Бит продан с Exclusive-лицензией"
    cur.execute(
        """SELECT 1 FROM order_items oi JOIN orders o ON o.id = oi.order_id AND o.status = 'paid'
           WHERE o.buyer_id = %s AND oi.license_id = %s LIMIT 1""", (user_id, lic["id"]))
    if cur.fetchone():
        return "Эта лицензия уже куплена"
    return None


LICENSE_SQL = """SELECT l.id, l.beat_id, l.name, l.price, l.is_exclusive, l.includes_wav,
                        b.title, b.is_active, b.producer_id, u.username AS producer
                 FROM licenses l JOIN beats b ON b.id = l.beat_id JOIN users u ON u.id = b.producer_id"""


@router.get("/cart")
def get_cart(user=Depends(current_user)):
    with db() as cur:
        cur.execute(LICENSE_SQL + " JOIN cart_items c ON c.license_id = l.id WHERE c.user_id = %s ORDER BY c.added_at",
                    (user["id"],))
        items = cur.fetchall()
        total = Decimal(0)
        for it in items:
            it["problem"] = _problem(cur, user["id"], it)
            if it["problem"] is None:
                total += it["price"]
            it["price"] = float(it["price"])
    return {"items": items, "total": float(total), "can_checkout": bool(items) and all(not i["problem"] for i in items)}


@router.post("/cart", status_code=201)
def add_to_cart(data: CartAdd, user=Depends(buyer_only)):
    with db() as cur:
        cur.execute(LICENSE_SQL + " WHERE l.id = %s", (data.license_id,))
        lic = cur.fetchone()
        if lic is None:
            raise HTTPException(404, "Лицензия не найдена")
        problem = _problem(cur, user["id"], lic)
        if problem:
            raise HTTPException(409, problem)
        # одна лицензия на бит в корзине: новая заменяет прежнюю
        cur.execute(
            "DELETE FROM cart_items WHERE user_id = %s AND license_id IN (SELECT id FROM licenses WHERE beat_id = %s)",
            (user["id"], lic["beat_id"]))
        cur.execute("INSERT INTO cart_items (user_id, license_id) VALUES (%s, %s)", (user["id"], lic["id"]))
        cur.execute("SELECT count(*) AS n FROM cart_items WHERE user_id = %s", (user["id"],))
        return {"message": "Добавлено в корзину", "cart_count": cur.fetchone()["n"]}


@router.delete("/cart/{license_id}")
def remove_from_cart(license_id: int, user=Depends(current_user)):
    with db() as cur:
        cur.execute("DELETE FROM cart_items WHERE user_id = %s AND license_id = %s", (user["id"], license_id))
    return {"message": "Удалено из корзины"}


@router.post("/checkout", status_code=201)
def checkout(user=Depends(buyer_only)):
    """Итог считается на сервере из текущих цен лицензий; цена фиксируется в price_at_purchase."""
    with db() as cur:
        cur.execute("SELECT license_id FROM cart_items WHERE user_id = %s ORDER BY license_id", (user["id"],))
        license_ids = [r["license_id"] for r in cur.fetchall()]
        if not license_ids:
            raise HTTPException(400, "Корзина пуста")

        # Блокируем строки битов (в стабильном порядке): два покупателя не купят один Exclusive одновременно
        cur.execute(
            "SELECT id FROM beats WHERE id IN (SELECT beat_id FROM licenses WHERE id = ANY(%s)) "
            "ORDER BY id FOR UPDATE", (license_ids,))
        cur.execute(LICENSE_SQL + " WHERE l.id = ANY(%s)", (license_ids,))
        lics = cur.fetchall()
        if len(lics) != len(license_ids):
            raise HTTPException(409, "Часть лицензий больше не существует. Обновите корзину.")
        problems = [f"«{l['title']}» ({l['name']}): {p}" for l in lics if (p := _problem(cur, user["id"], l))]
        if problems:
            raise HTTPException(409, "Нельзя оформить заказ — " + "; ".join(problems))

        total = sum((l["price"] for l in lics), Decimal(0))
        cur.execute("INSERT INTO orders (buyer_id, total_amount, status) VALUES (%s, %s, 'pending') RETURNING id",
                    (user["id"], total))
        order_id = cur.fetchone()["id"]
        for l in lics:
            cur.execute("INSERT INTO order_items (order_id, license_id, price_at_purchase) VALUES (%s, %s, %s)",
                        (order_id, l["id"], l["price"]))

        result = payment_provider.charge(order_id, total)       # демо-оплата (payments.py)
        status = "paid" if result.success else "canceled"
        cur.execute("UPDATE orders SET status = %s WHERE id = %s", (status, order_id))
        if not result.success:
            raise HTTPException(402, "Оплата не прошла")
        cur.execute("DELETE FROM cart_items WHERE user_id = %s", (user["id"],))
    return {"message": "Заказ оплачен (демо)", "order_id": order_id, "total": float(total), "status": status}


@router.get("/orders")
def my_orders(user=Depends(current_user)):
    rows = fetch_all(
        """SELECT o.id AS order_id, o.total_amount, o.status, o.created_at,
                  oi.price_at_purchase, l.id AS license_id, l.name AS license, b.id AS beat_id, b.title
           FROM orders o JOIN order_items oi ON oi.order_id = o.id
           JOIN licenses l ON l.id = oi.license_id JOIN beats b ON b.id = l.beat_id
           WHERE o.buyer_id = %s ORDER BY o.id DESC, oi.id""", (user["id"],))
    orders: dict[int, dict] = {}
    for r in rows:
        o = orders.setdefault(r["order_id"], {
            "id": r["order_id"], "total": float(r["total_amount"]), "status": r["status"],
            "created_at": r["created_at"], "items": []})
        o["items"].append({"beat_id": r["beat_id"], "title": r["title"], "license": r["license"],
                           "price": float(r["price_at_purchase"])})
    return list(orders.values())


@router.get("/purchases")
def my_purchases(user=Depends(current_user)):
    """Оплаченные лицензии и форматы, доступные для скачивания."""
    rows = fetch_all(
        """SELECT b.id AS beat_id, b.title, u.username AS producer, b.mp3_path IS NOT NULL AS has_mp3,
                  b.wav_path IS NOT NULL AS has_wav, l.name AS license, l.includes_wav, l.is_exclusive,
                  oi.price_at_purchase, o.id AS order_id, o.created_at
           FROM order_items oi JOIN orders o ON o.id = oi.order_id AND o.status = 'paid'
           JOIN licenses l ON l.id = oi.license_id JOIN beats b ON b.id = l.beat_id
           JOIN users u ON u.id = b.producer_id
           WHERE o.buyer_id = %s ORDER BY o.created_at DESC, oi.id""", (user["id"],))
    for r in rows:
        r["price"] = float(r.pop("price_at_purchase"))
        r["formats"] = (["mp3"] if r["has_mp3"] else []) + (["wav"] if r["has_wav"] and r["includes_wav"] else [])
    return rows
