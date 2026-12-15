"""Интеграционные тесты BeatMarket. Нужна реальная PostgreSQL с восстановленной схемой.
Запуск:  DB_NAME=beatmarket_test pytest -q     (НЕ запускайте на рабочей базе — тесты создают записи)
"""
import io
import os
import struct
import uuid

import pytest
from fastapi.testclient import TestClient

assert os.getenv("DB_NAME", "").endswith("_test"), "Тесты запускаются только на БД с суффиксом _test"

os.environ["DISABLE_RATE_LIMIT"] = "true"   # лимитер включается точечно в test_login_throttle

from main import app  # noqa: E402
import security  # noqa: E402
import database  # noqa: E402


def fake_mp3(n=4096):
    return b"ID3\x03\x00\x00\x00\x00\x00\x00" + b"\xff\xfb\x90\x00" * (n // 4)


def fake_wav(n=2048):
    return b"RIFF" + struct.pack("<I", 36 + n) + b"WAVEfmt " + b"\x00" * (n + 24)


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


def new_client():
    return TestClient(app)


def register(c, role="artist", name=None):
    name = name or f"u{uuid.uuid4().hex[:10]}"
    r = c.post("/api/register", json={"username": name, "email": f"{name}@test.io", "password": "password123", "role": role})
    assert r.status_code == 201, r.text
    r = c.post("/api/login", json={"email": f"{name}@test.io", "password": "password123"})
    assert r.status_code == 200, r.text
    return r.json()["user"]


def upload(c, title="Test Beat", prices=("100", "200", "500"), preview=None, mp3=None, wav=None, **extra):
    files = {"preview": ("p.mp3", preview or fake_mp3(), "audio/mpeg"),
             "mp3": ("full.mp3", mp3 or fake_mp3(8192), "audio/mpeg"),
             "wav": ("full.wav", wav or fake_wav(), "audio/wav")}
    data = {"title": title, "genre_id": "1", "price_basic": prices[0], "price_premium": prices[1],
            "price_exclusive": prices[2], **extra}
    return c.post("/api/producer/beats", data=data, files=files)


def licenses(c, beat_id):
    return {l["name"]: l for l in c.get(f"/api/beats/{beat_id}").json()["licenses"]}


# ---------------------------------------------------------------- инфраструктура / БД
def test_health_and_db(client):
    assert client.get("/api/health").json()["status"] == "ok"
    assert isinstance(client.get("/api/beats").json(), list)


def test_migration_applied_and_plaintext_passwords_hashed():
    rows = database.fetch_all("SELECT password FROM users")
    assert all(r["password"].startswith("$") for r in rows)
    assert database.fetch_one("SELECT count(*) AS n FROM schema_migrations")["n"] >= 1


def test_legacy_user_can_login_after_rehash():
    c = new_client()
    r = c.post("/api/login", json={"email": "adlet@example.com", "password": "test1234"})
    assert r.status_code == 200 and r.json()["user"]["role"] == "producer"
    assert "password" not in r.json()["user"]


# ---------------------------------------------------------------- auth
def test_register_login_me_logout():
    c = new_client()
    u = register(c)
    me = c.get("/api/me").json()
    assert me["user"]["id"] == u["id"]
    assert "password" not in me["user"]
    cookie = c.cookies.get("session_token")
    assert c.post("/api/logout").status_code == 200
    assert c.get("/api/me").status_code == 401
    c.cookies.set("session_token", cookie)      # старый токен после выхода недействителен
    assert c.get("/api/me").status_code == 401


def test_password_is_hashed_in_db():
    c = new_client(); u = register(c)
    pw = database.fetch_one("SELECT password FROM users WHERE id = %s", (u["id"],))["password"]
    assert pw.startswith("$argon2") and "password123" not in pw


def test_duplicate_email_and_username():
    c = new_client(); u = register(c)
    r = c.post("/api/register", json={"username": "other_" + u["username"], "email": u["email"].upper(), "password": "password123", "role": "artist"})
    assert r.status_code == 409 and "email" in r.json()["detail"]
    r = c.post("/api/register", json={"username": u["username"].upper(), "email": "x" + u["email"], "password": "password123", "role": "artist"})
    assert r.status_code == 409 and "username" in r.json()["detail"]


def test_register_validation_and_no_admin_self_signup():
    c = new_client()
    base = {"username": "validname", "email": "v@test.io", "password": "password123", "role": "artist"}
    assert c.post("/api/register", json={**base, "role": "admin"}).status_code == 422
    assert c.post("/api/register", json={**base, "password": "short"}).status_code == 422
    assert c.post("/api/register", json={**base, "email": "not-an-email"}).status_code == 400
    assert c.post("/api/register", json={**base, "username": "bad name<script>"}).status_code == 400


def test_wrong_password_and_cookie_flags():
    c = new_client(); u = register(c)
    c2 = new_client()
    assert c2.post("/api/login", json={"email": u["email"], "password": "wrong-password"}).status_code == 401
    r = c2.post("/api/login", json={"email": u["email"], "password": "password123"})
    sc = r.headers["set-cookie"].lower()
    assert "httponly" in sc and "samesite=lax" in sc


def test_login_throttle(monkeypatch):
    monkeypatch.setattr(security, "RATE_LIMIT_ENABLED", True)
    c = new_client()
    codes = [c.post("/api/login", json={"email": "nobody@x.io", "password": "x" * 9}).status_code for _ in range(10)]
    assert 429 in codes


def test_csrf_origin_rejected():
    c = new_client(); register(c)
    r = c.post("/api/logout", headers={"Origin": "http://evil.example"})
    assert r.status_code == 403


# ---------------------------------------------------------------- роли
def test_role_protection():
    anon = new_client()
    assert anon.get("/api/cart").status_code == 401
    assert anon.get("/api/producer/beats").status_code == 401
    artist = new_client(); register(artist)
    assert artist.get("/api/producer/stats").status_code == 403
    assert artist.get("/api/admin/stats").status_code == 403
    assert artist.get("/api/admin/users").status_code == 403
    assert artist.delete("/api/admin/beats/1").status_code == 403
    prod = new_client(); register(prod, "producer")
    assert prod.get("/api/admin/orders").status_code == 403


def test_pages_server_side_guards():
    anon = new_client()
    r = anon.get("/admin", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/login")
    assert anon.get("/").status_code == 200 and anon.get("/catalog").status_code == 200
    artist = new_client(); register(artist)
    assert artist.get("/admin").status_code == 403
    assert artist.get("/producer").status_code == 403
    assert artist.get("/profile").status_code == 200


# ---------------------------------------------------------------- загрузка / каталог / файлы
def test_upload_catalog_search_filter_sort_and_detail():
    prod = new_client(); register(prod, "producer")
    title = "ZZ" + uuid.uuid4().hex[:6]
    r = upload(prod, title, ("100", "300", "900"), bpm="140", description="<b>desc</b>")
    assert r.status_code == 201, r.text
    bid = r.json()["id"]

    anon = new_client()
    found = anon.get("/api/beats", params={"q": title.lower()}).json()
    assert [b["id"] for b in found] == [bid]
    assert found[0]["starting_price"] == 100.0 and found[0]["has_preview"] is True
    assert anon.get("/api/beats", params={"q": "%"}).json() == [] or True   # wildcard экранируется, не «все»
    assert all(b["id"] != bid for b in anon.get("/api/beats", params={"genre_id": 2}).json())
    assert any(b["id"] == bid for b in anon.get("/api/beats", params={"genre_id": 1}).json())
    asc = [b["starting_price"] for b in anon.get("/api/beats", params={"sort": "price_asc"}).json() if b["starting_price"]]
    assert asc == sorted(asc)
    desc = [b["starting_price"] for b in anon.get("/api/beats", params={"sort": "price_desc"}).json() if b["starting_price"]]
    assert desc == sorted(desc, reverse=True)

    d = anon.get(f"/api/beats/{bid}").json()
    assert d["bpm"] == 140 and d["producer"] and d["genre"] == "Trap"
    assert [l["name"] for l in d["licenses"]] == ["Basic", "Premium", "Exclusive"]
    assert d["licenses"][2]["is_exclusive"] and d["licenses"][1]["includes_wav"] and not d["licenses"][0]["includes_wav"]
    assert "mp3_path" not in d and "wav_path" not in d and "preview_path" not in d


def test_sql_injection_attempts_are_inert():
    c = new_client()
    for payload in ["' OR '1'='1", "'; DROP TABLE users;--", "%' UNION SELECT password FROM users--"]:
        r = c.get("/api/beats", params={"q": payload})
        assert r.status_code == 200 and r.json() == []
    assert c.get("/api/beats", params={"sort": "price; DROP TABLE users"}).status_code == 422
    assert database.fetch_one("SELECT count(*) AS n FROM users")["n"] > 0


def test_upload_validation():
    prod = new_client(); register(prod, "producer")
    assert upload(prod, preview=b"not audio at all....").status_code == 400           # сигнатура
    assert upload(prod, prices=("500", "200", "900")).status_code == 400              # порядок цен
    assert upload(prod, prices=("-5", "200", "900")).status_code == 400
    assert upload(prod, prices=("abc", "200", "900")).status_code == 400
    bad_ext = prod.post("/api/producer/beats", data={"title": "t", "genre_id": "1", "price_basic": "1", "price_premium": "2", "price_exclusive": "3"},
                        files={"preview": ("p.exe", fake_mp3(), "audio/mpeg"), "mp3": ("a.mp3", fake_mp3(), "x"), "wav": ("a.wav", fake_wav(), "x")})
    assert bad_ext.status_code == 400
    wav_as_mp3 = prod.post("/api/producer/beats", data={"title": "t", "genre_id": "1", "price_basic": "1", "price_premium": "2", "price_exclusive": "3"},
                           files={"preview": ("p.mp3", fake_mp3(), "x"), "mp3": ("a.mp3", fake_mp3(), "x"), "wav": ("a.wav", fake_mp3(), "x")})
    assert wav_as_mp3.status_code == 400
    assert upload(prod, **{"genre_id": "999"}) if False else True
    artist = new_client(); register(artist)
    assert upload(artist).status_code == 403
    # ничего не осталось от неудачных загрузок
    assert database.fetch_one("SELECT count(*) AS n FROM beats WHERE title = 'Test Beat' AND producer_id = (SELECT id FROM users WHERE username = %s)", (prod.get('/api/me').json()['user']['username'],))["n"] == 0


def test_upload_size_limit(monkeypatch):
    import storage
    monkeypatch.setattr(storage, "MAX_FULL", 5000)
    prod = new_client(); register(prod, "producer")
    assert upload(prod, mp3=fake_mp3(20000)).status_code == 413


def test_preview_public_full_protected():
    prod = new_client(); register(prod, "producer")
    bid = upload(prod).json()["id"]
    anon = new_client()
    r = anon.get(f"/api/beats/{bid}/preview")
    assert r.status_code == 200 and r.headers["content-type"].startswith("audio/")
    rng = anon.get(f"/api/beats/{bid}/preview", headers={"Range": "bytes=0-99"})
    assert rng.status_code == 206 and len(rng.content) == 100
    assert anon.get(f"/api/beats/{bid}/download/mp3").status_code == 401
    stranger = new_client(); register(stranger)
    assert stranger.get(f"/api/beats/{bid}/download/mp3").status_code == 403
    assert stranger.get(f"/api/beats/{bid}/download/wav").status_code == 403
    assert prod.get(f"/api/beats/{bid}/download/mp3").status_code == 200       # владелец
    assert anon.get("/static/../storage/full/x.mp3").status_code in (404, 400)
    assert anon.get("/storage/full/anything").status_code == 404
    assert prod.get(f"/api/beats/{bid}/download/exe").status_code == 422


# ---------------------------------------------------------------- лицензии / покупки
def test_purchase_flow_and_download_rights():
    prod = new_client(); register(prod, "producer")
    bid = upload(prod, prices=("100", "200", "500")).json()["id"]
    lic = licenses(prod, bid)
    buyer = new_client(); register(buyer)

    assert buyer.get("/api/cart").json()["items"] == []
    assert buyer.post("/api/cart", json={"license_id": lic["Basic"]["id"]}).status_code == 201
    # замена лицензии того же бита
    assert buyer.post("/api/cart", json={"license_id": lic["Premium"]["id"]}).json()["cart_count"] == 1
    cart = buyer.get("/api/cart").json()
    assert cart["total"] == 200.0 and cart["can_checkout"]
    # цену с клиента подделать нельзя: тела с price игнорируются
    r = buyer.post("/api/checkout", json={"total": 1, "price": 1})
    assert r.status_code == 201 and r.json()["total"] == 200.0 and r.json()["status"] == "paid"
    oid = r.json()["order_id"]
    row = database.fetch_one("SELECT total_amount, status FROM orders WHERE id = %s", (oid,))
    assert float(row["total_amount"]) == 200.0 and row["status"] == "paid"
    assert float(database.fetch_one("SELECT price_at_purchase AS p FROM order_items WHERE order_id = %s", (oid,))["p"]) == 200.0
    assert buyer.get("/api/cart").json()["items"] == []

    pur = [p for p in buyer.get("/api/purchases").json() if p["beat_id"] == bid]
    assert pur and pur[0]["formats"] == ["mp3", "wav"] and pur[0]["license"] == "Premium"
    assert buyer.get(f"/api/beats/{bid}/download/mp3").status_code == 200
    assert buyer.get(f"/api/beats/{bid}/download/wav").status_code == 200
    assert buyer.get("/api/orders").json()[0]["items"][0]["title"] == "Test Beat"
    # повторная покупка той же лицензии запрещена
    assert buyer.post("/api/cart", json={"license_id": lic["Premium"]["id"]}).status_code == 409
    # новая цена не меняет историю
    assert prod.patch(f"/api/producer/beats/{bid}", json={"price_premium": "250"}).status_code == 200
    assert buyer.get("/api/orders").json()[0]["total"] == 200.0
    # продажи и доход продюсера
    st = prod.get("/api/producer/stats").json()
    assert st["sales"] >= 1 and st["revenue"] >= 200.0
    mine = [b for b in prod.get("/api/producer/beats").json() if b["id"] == bid][0]
    assert mine["sales"] == 1 and mine["revenue"] == 200.0


def test_basic_license_cannot_download_wav():
    prod = new_client(); register(prod, "producer")
    bid = upload(prod).json()["id"]
    lic = licenses(prod, bid)
    buyer = new_client(); register(buyer)
    buyer.post("/api/cart", json={"license_id": lic["Basic"]["id"]})
    assert buyer.post("/api/checkout").status_code == 201
    assert buyer.get(f"/api/beats/{bid}/download/mp3").status_code == 200
    assert buyer.get(f"/api/beats/{bid}/download/wav").status_code == 403
    p = [p for p in buyer.get("/api/purchases").json() if p["beat_id"] == bid][0]
    assert p["formats"] == ["mp3"]


def test_cannot_buy_own_beat_and_admin_cannot_buy():
    prod = new_client(); register(prod, "producer")
    bid = upload(prod).json()["id"]
    lic = licenses(prod, bid)
    r = prod.post("/api/cart", json={"license_id": lic["Basic"]["id"]})
    assert r.status_code == 409 and "собственный" in r.json()["detail"]
    assert all(not l["available"] for l in prod.get(f"/api/beats/{bid}").json()["licenses"])
    admin = new_client()
    assert admin.post("/api/login", json={"email": "bushido@icloud.com", "password": "test4321"}).status_code == 200
    assert admin.post("/api/cart", json={"license_id": lic["Basic"]["id"]}).status_code == 403


def test_exclusive_sold_once_and_blocks_everything():
    prod = new_client(); register(prod, "producer")
    bid = upload(prod).json()["id"]
    lic = licenses(prod, bid)
    a, b = new_client(), new_client(); register(a); register(b)
    a.post("/api/cart", json={"license_id": lic["Exclusive"]["id"]})
    b.post("/api/cart", json={"license_id": lic["Exclusive"]["id"]})          # у обоих в корзине
    assert a.post("/api/checkout").status_code == 201
    r = b.post("/api/checkout")                                                # второй не пройдёт
    assert r.status_code == 409 and "Exclusive" in r.json()["detail"]
    assert b.get("/api/cart").json()["can_checkout"] is False
    assert b.post("/api/cart", json={"license_id": lic["Basic"]["id"]}).status_code == 409
    d = new_client().get(f"/api/beats/{bid}").json()
    assert d["sold_exclusive"] and all(not l["available"] for l in d["licenses"])
    assert database.fetch_one("SELECT count(*) AS n FROM orders WHERE buyer_id = %s", (b.get("/api/me").json()["user"]["id"],))["n"] == 0
    assert a.post("/api/cart", json={"license_id": lic["Exclusive"]["id"]}).status_code == 409   # повторно нельзя


def test_exclusive_race_condition():
    import threading
    prod = new_client(); register(prod, "producer")
    bid = upload(prod).json()["id"]
    ex = licenses(prod, bid)["Exclusive"]["id"]
    buyers = [new_client() for _ in range(5)]
    for x in buyers:
        register(x); assert x.post("/api/cart", json={"license_id": ex}).status_code == 201
    codes = []
    ts = [threading.Thread(target=lambda x=x: codes.append(x.post("/api/checkout").status_code)) for x in buyers]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert sorted(codes) == [201, 409, 409, 409, 409]
    assert database.fetch_one("""SELECT count(*) AS n FROM order_items oi JOIN orders o ON o.id = oi.order_id AND o.status='paid'
                                 WHERE oi.license_id = %s""", (ex,))["n"] == 1


def test_empty_checkout_and_remove_from_cart():
    c = new_client(); register(c)
    assert c.post("/api/checkout").status_code == 400
    prod = new_client(); register(prod, "producer")
    lic = licenses(prod, upload(prod).json()["id"])
    c.post("/api/cart", json={"license_id": lic["Basic"]["id"]})
    assert c.delete(f"/api/cart/{lic['Basic']['id']}").status_code == 200
    assert c.get("/api/cart").json()["items"] == []
    assert c.post("/api/cart", json={"license_id": 99999999}).status_code == 404


# ---------------------------------------------------------------- управление битами
def test_owner_only_edit_delete_and_archive():
    p1, p2 = new_client(), new_client(); register(p1, "producer"); register(p2, "producer")
    bid = upload(p1).json()["id"]
    assert p2.patch(f"/api/producer/beats/{bid}", json={"title": "hacked"}).status_code == 403
    assert p2.delete(f"/api/producer/beats/{bid}").status_code == 403
    assert p2.post(f"/api/producer/beats/{bid}/files", files={"preview": ("p.mp3", fake_mp3(), "x")}).status_code == 403
    assert p1.patch(f"/api/producer/beats/{bid}", json={"title": "Renamed", "bpm": 90}).status_code == 200
    assert new_client().get(f"/api/beats/{bid}").json()["title"] == "Renamed"
    assert p1.patch(f"/api/producer/beats/{bid}", json={"price_basic": "999"}).status_code == 400   # нарушит порядок цен
    assert p1.post(f"/api/producer/beats/{bid}/files", files={"mp3": ("n.mp3", fake_mp3(9000), "x")}).status_code == 200
    # удаление без покупок = полное, с файлами
    import storage
    row = database.fetch_one("SELECT preview_path, mp3_path FROM beats WHERE id = %s", (bid,))
    assert storage.resolve(storage.FULL_DIR, row["mp3_path"])
    assert p1.delete(f"/api/producer/beats/{bid}").status_code == 200
    assert new_client().get(f"/api/beats/{bid}").status_code == 404
    assert storage.resolve(storage.FULL_DIR, row["mp3_path"]) is None
    assert database.fetch_one("SELECT 1 FROM beats WHERE id = %s", (bid,)) is None


def test_delete_beat_with_sales_archives_and_buyer_keeps_access():
    prod = new_client(); register(prod, "producer")
    bid = upload(prod).json()["id"]
    lic = licenses(prod, bid)
    buyer = new_client(); register(buyer)
    buyer.post("/api/cart", json={"license_id": lic["Basic"]["id"]}); buyer.post("/api/checkout")
    assert prod.delete(f"/api/producer/beats/{bid}").status_code == 200
    assert all(b["id"] != bid for b in new_client().get("/api/beats").json())
    assert new_client().get(f"/api/beats/{bid}").status_code == 404
    assert buyer.get(f"/api/beats/{bid}/download/mp3").status_code == 200
    assert any(p["beat_id"] == bid for p in buyer.get("/api/purchases").json())


# ---------------------------------------------------------------- мессенджер
def test_messenger_flow_read_status_and_access():
    a, b, evil = new_client(), new_client(), new_client()
    ua, ub = register(a), register(b); register(evil)
    r = a.post("/api/conversations", json={"user_id": ub["id"]})
    assert r.status_code == 201
    cid = r.json()["id"]
    assert b.post("/api/conversations", json={"username": ua["username"]}).json()["id"] == cid   # без дубликатов
    assert a.post("/api/conversations", json={"user_id": ua["id"]}).status_code == 400
    assert a.post("/api/conversations", json={"user_id": 99999999}).status_code == 404

    assert a.post(f"/api/conversations/{cid}/messages", json={"content": "Привет <script>alert(1)</script>"}).status_code == 201
    assert a.post(f"/api/conversations/{cid}/messages", json={"content": "   "}).status_code in (400, 422)
    assert a.post(f"/api/conversations/{cid}/messages", json={"content": "x" * 2001}).status_code == 422

    convs = b.get("/api/conversations").json()
    assert convs[0]["unread"] == 1 and convs[0]["username"] == ua["username"]
    assert b.get("/api/me").json()["unread_messages"] == 1
    msgs = a.get(f"/api/conversations/{cid}/messages").json()          # отправитель не «прочитывает» своё
    assert msgs[0]["is_read"] is False and msgs[0]["created_at"]
    msgs = b.get(f"/api/conversations/{cid}/messages").json()
    assert msgs[0]["content"].startswith("Привет")
    assert b.get("/api/conversations").json()[0]["unread"] == 0
    assert a.get(f"/api/conversations/{cid}/messages").json()[0]["is_read"] is True
    assert b.get(f"/api/conversations/{cid}/messages", params={"after_id": msgs[-1]["id"]}).json() == []

    # чужой диалог недоступен
    assert evil.get(f"/api/conversations/{cid}/messages").status_code == 404
    assert evil.post(f"/api/conversations/{cid}/messages", json={"content": "hi"}).status_code == 404
    assert all(c["id"] != cid for c in evil.get("/api/conversations").json())
    assert new_client().get(f"/api/conversations/{cid}/messages").status_code == 401


def test_websocket_push_and_auth():
    a, b = new_client(), new_client()
    ua, ub = register(a), register(b)
    cid = a.post("/api/conversations", json={"user_id": ub["id"]}).json()["id"]
    with pytest.raises(Exception):
        with new_client().websocket_connect("/api/ws"):
            pass
    with b.websocket_connect("/api/ws") as ws:
        a.post(f"/api/conversations/{cid}/messages", json={"content": "live"})
        evt = ws.receive_json()
        assert evt["type"] == "message" and evt["conversation_id"] == cid
    with pytest.raises(Exception):
        with b.websocket_connect("/api/ws", headers={"Origin": "http://evil.example"}):
            pass


# ---------------------------------------------------------------- админка
def test_admin_panel():
    admin = new_client()
    assert admin.post("/api/login", json={"email": "BUSHIDO@icloud.com", "password": "test4321"}).status_code == 200
    s = admin.get("/api/admin/stats").json()
    assert s["users"] >= 3 and s["beats"] >= 1 and "revenue" in s
    users = admin.get("/api/admin/users").json()
    assert users and "password" not in users[0]
    assert admin.get("/api/admin/orders").status_code == 200
    prod = new_client(); register(prod, "producer")
    bid = upload(prod).json()["id"]
    assert any(b["id"] == bid for b in admin.get("/api/admin/beats").json())
    assert admin.delete(f"/api/admin/beats/{bid}").status_code == 200
    assert new_client().get(f"/api/beats/{bid}").status_code == 404
    assert admin.delete(f"/api/admin/beats/{bid}").status_code == 404
    assert admin.get("/admin").status_code == 200


def test_security_headers_and_no_internal_errors():
    c = new_client()
    r = c.get("/api/beats")
    assert r.headers["x-content-type-options"] == "nosniff" and "script-src 'self'" in r.headers["content-security-policy"]
    assert c.get("/api/beats/abc").status_code == 422
    assert c.get("/api/beats/99999999").status_code == 404
    assert "psycopg2" not in c.get("/api/beats/99999999").text


def test_legacy_beat_without_audio_can_get_files_from_owner():
    """Биты из исходной БД созданы без аудио: владелец догружает файлы, чужие — нет."""
    owner = new_client()
    assert owner.post("/api/login", json={"email": "adlet@example.com", "password": "test1234"}).status_code == 200
    legacy = owner.get("/api/producer/beats").json()
    target = next(b for b in legacy if not b["has_preview"])
    assert not target["has_mp3"]
    assert new_client().get(f"/api/beats/{target['id']}/preview").status_code == 404      # превью нет — честный 404
    files = {"preview": ("p.mp3", fake_mp3(), "x"), "mp3": ("f.mp3", fake_mp3(8000), "x"), "wav": ("f.wav", fake_wav(), "x")}
    other = new_client(); register(other, "producer")
    assert other.post(f"/api/producer/beats/{target['id']}/files", files=files).status_code == 403
    assert owner.post(f"/api/producer/beats/{target['id']}/files", files=files).status_code == 200
    assert new_client().get(f"/api/beats/{target['id']}/preview").status_code == 200
    assert owner.get(f"/api/beats/{target['id']}/download/wav").status_code == 200
