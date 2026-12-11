
from pathlib import Path

from fastapi import HTTPException
from fastapi.responses import FileResponse, JSONResponse

from app import app
from database import get_beats


BASE_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = BASE_DIR / "templates"


def get_page(filename: str):
    path = TEMPLATES_DIR / filename

    if not path.is_file():
        raise HTTPException(
            status_code=404,
            detail="Страница не найдена"
        )

    return FileResponse(path)


@app.get("/")
def home():
    return get_page("index.html")


@app.get("/catalog")
def catalog_page():
    return get_page("catalog.html")


@app.get("/beats/{beat_id}")
def beat_page(beat_id: int):
    return get_page("beat.html")


@app.get("/login")
def login_page():
    return get_page("login.html")


@app.get("/register")
def register_page():
    return get_page("register.html")


@app.get("/profile")
def profile_page():
    return get_page("profile.html")


@app.get("/cart")
def cart_page():
    return get_page("cart.html")


@app.get("/purchases")
def purchases_page():
    return get_page("purchases.html")


@app.get("/messages")
def messages_page():
    return get_page("messages.html")


@app.get("/producer")
def producer_page():
    return get_page("producer.html")


@app.get("/producer/upload")
def producer_upload_page():
    return get_page("upload.html")


@app.get("/admin")
def admin_page():
    return get_page("admin.html")


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "application": "BeatMarket"
    }


@app.get("/api/beats")
def beats():
    try:
        return get_beats()

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Не удалось загрузить каталог битов"
        )


@app.get("/api/beats/{beat_id}")
def beat_details(beat_id: int):
    try:
        beat = get_beat_by_id(beat_id)

        if beat is None:
            raise HTTPException(
                status_code=404,
                detail="Бит не найден"
            )

        licenses = get_licenses_for_beat(beat_id)

        beat["licenses"] = licenses

        return beat

    except HTTPException:
        raise

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Не удалось загрузить информацию о бите"
        )
