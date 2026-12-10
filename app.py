from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from database import get_beats

app = FastAPI(title="BeatMarket")

app.mount("/static", StaticFiles(directory="static"), name="static")


@app.get("/")
def home():
    return FileResponse("templates/index.html")


@app.get("/api/beats")
def beats():
    try:
        result = get_beats()
        return [
            {
                "id": beat[0],
                "title": beat[1],
                "genre": beat[2],
                "price": float(beat[3]),
                "producer": beat[4]
            }
            for beat in result
        ]
    except Exception as error:
        raise HTTPException(status_code=500, detail=str(error))