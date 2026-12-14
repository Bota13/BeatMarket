from database import connect_db, fetch_all

try:
    with connect_db() as conn, conn.cursor() as cur:
        cur.execute("SELECT current_database(), current_user, current_setting('server_version'), inet_server_port()")
        print("PostgreSQL подключен:", cur.fetchone())
    beats = fetch_all("SELECT id, title FROM beats ORDER BY id")
    print("Количество битов:", len(beats))
    for b in beats:
        print(" ", b["id"], b["title"])
except Exception as error:
    print("Ошибка подключения:", error)
