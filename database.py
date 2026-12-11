import os
import psycopg2
from dotenv import load_dotenv

load_dotenv()


def connect_db():
    return psycopg2.connect(
        host=os.getenv("DB_HOST"),
        port=os.getenv("DB_PORT"),
        dbname=os.getenv("DB_NAME"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        client_encoding="UTF8"
    )


def get_beats():
    connection = connect_db()

    try:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT
                    b.id,
                    b.title,
                    g.name AS genre,
                    u.username AS producer,
                    MIN(l.price) AS starting_price
                FROM beats b
                JOIN genres g ON b.genre_id = g.id
                JOIN users u ON b.producer_id = u.id
                LEFT JOIN licenses l ON l.beat_id = b.id
                GROUP BY b.id, b.title, g.name, u.username
                ORDER BY b.id DESC;
            """)

            rows = cursor.fetchall()

            return [
                {
                    "id": row[0],
                    "title": row[1],
                    "genre": row[2],
                    "producer": row[3],
                    "starting_price": float(row[4]) if row[4] is not None else None
                }
                for row in rows
            ]

    finally:
        connection.close()



from pwdlib import PasswordHash

password_hash = PasswordHash.recommended()


def register_user(username, email, password, role):
    connection = connect_db()

    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO users (username, email, password, role)
                VALUES (%s, %s, %s, %s)
                RETURNING id, username, email, role
                """,
                (
                    username,
                    email,
                    password_hash.hash(password),
                    role
                )
            )

            user = cursor.fetchone()
            connection.commit()

            return {
                "id": user[0],
                "username": user[1],
                "email": user[2],
                "role": user[3]
            }

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()
