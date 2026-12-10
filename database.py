import os
import psycopg2
from dotenv import load_dotenv

load_dotenv()


def connect_db():
    return psycopg2.connect(
        host=os.getenv("DB_HOST", "127.0.0.1"),
        port=os.getenv("DB_PORT", "5432"),
        dbname=os.getenv("DB_NAME", "beatmarket"),
        user=os.getenv("DB_USER", "postgres"),
        password=os.getenv("DB_PASSWORD", "1234"),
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
                    g.name,
                    b.price,
                    u.username
                FROM beats AS b
                JOIN genres AS g ON b.genre_id = g.id
                JOIN users AS u ON b.producer_id = u.id
                ORDER BY b.id DESC
            """)
            return cursor.fetchall()
    finally:
        connection.close()