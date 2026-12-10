from database import connect_db, get_beats


try:
    connection = connect_db()
    print("PostgreSQL подключен!")

    with connection.cursor() as cursor:
        cursor.execute("SELECT current_database(), current_user, current_port()")
        print("Подключение:", cursor.fetchone())

    connection.close()

    beats = get_beats()
    print("Количество битов:", len(beats))

    for beat in beats:
        print(beat)

except Exception as error:
    print("Ошибка:", error)
