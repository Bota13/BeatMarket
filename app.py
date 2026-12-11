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
    return get_beats()
