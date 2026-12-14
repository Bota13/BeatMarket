from pathlib import Path
from urllib.parse import quote

from fastapi import Depends, HTTPException
from fastapi.responses import FileResponse, RedirectResponse

from app import app
from security import optional_user

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"


def page(filename: str, roles: tuple[str, ...] | None = None, path: str = "/"):
    """Отдаёт HTML. Для закрытых страниц проверка входа и роли выполняется на сервере."""
    file = TEMPLATES_DIR / filename
    if not file.is_file():
        raise HTTPException(404, "Страница не найдена")

    def handler(user=Depends(optional_user)):
        if roles is not None:
            if user is None:
                return RedirectResponse(f"/login?next={quote(path)}", status_code=303)
            if roles and user["role"] not in roles:
                raise HTTPException(403, "Недостаточно прав")
        return FileResponse(file, headers={"Cache-Control": "no-cache"})
    return handler


PAGES = [  # (url, файл, роли: None — открытая, () — любой вошедший)
    ("/", "index.html", None),
    ("/catalog", "catalog.html", None),
    ("/beats/{beat_id}", "beat.html", None),
    ("/login", "login.html", None),
    ("/register", "register.html", None),
    ("/profile", "profile.html", ()),
    ("/cart", "cart.html", ("artist", "producer")),
    ("/purchases", "purchases.html", ()),
    ("/messages", "messages.html", ()),
    ("/producer", "producer.html", ("producer",)),
    ("/producer/upload", "upload.html", ("producer",)),
    ("/admin", "admin.html", ("admin",)),
]
for url, filename, roles in PAGES:
    app.add_api_route(url, page(filename, roles, url), methods=["GET"], include_in_schema=False)


@app.get("/api/health")
def health():
    return {"status": "ok", "application": "BeatMarket"}
