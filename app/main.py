"""HTTP surface: GET /health, POST /decide and a landing page at /."""
import json
import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse

from . import sessions
from .validate import ApiError, validate

logging.basicConfig(level=logging.INFO)

app = FastAPI(title="Night Watch")


LANDING = (Path(__file__).parent / "landing.html").read_text(encoding="utf-8")


def reject_constant(_):
    raise ValueError("not JSON")


@app.api_route("/", methods=["GET", "HEAD"], response_class=HTMLResponse)
async def home():
    return LANDING


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/decide")
async def decide(request: Request):
    try:
        try:
            event = json.loads(await request.body(), parse_constant=reject_constant)
        except (ValueError, RecursionError):
            raise ApiError("MALFORMED_JSON")
        if not isinstance(event, dict):
            raise ApiError("MALFORMED_JSON")
        validate(event)
        status, body = await sessions.handle(event)
    except ApiError as error:
        status, body = error.status, {"error": error.code}
    return JSONResponse(body, status_code=status)
