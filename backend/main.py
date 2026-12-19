"""Run with a single Uvicorn worker bound to 127.0.0.1."""

import os
import re
import threading
import time
from collections import deque
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import db, knowledge
from .capture import router as capture_routes
from .analysis import router as analysis_routes
from .inputs import MAX_PHOTO, detect, photo, tesseract
from .research import research


@asynccontextmanager
async def lifespan(app):
    db.init()
    knowledge.init()
    yield


app = FastAPI(title="ProductLens local research", lifespan=lifespan, docs_url=None, redoc_url=None)
app.include_router(capture_routes)
app.include_router(analysis_routes)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "[::1]", "testserver"])
recent = deque()
guard = threading.Lock()
slots = threading.BoundedSemaphore(2)


@app.middleware("http")
async def limits(request: Request, call_next):
    origin = request.headers.get("origin")
    extension = os.getenv("PRODUCTLENS_EXTENSION_ID", "")
    permitted = (request.url.path == "/capture/browser" and request.method == "POST" and
                 re.fullmatch("[a-p]{32}", extension) and origin == "chrome-extension://" + extension)
    if origin and origin != str(request.base_url).rstrip("/") and not permitted:
        return JSONResponse({"detail": "Cross-origin requests denied"}, status_code=403)
    if request.method != "POST":
        return await call_next(request)
    raw_length = request.headers.get("content-length", "")
    if not raw_length.isdecimal() or len(raw_length) > 10 or "transfer-encoding" in request.headers:
        return JSONResponse({"detail": "Content-Length required"}, status_code=411)
    cap = {"/research/photo": MAX_PHOTO + 65536, "/capture/photo": MAX_PHOTO + 65536,
           "/capture/browser": 256000}.get(request.url.path, 40000)
    if int(raw_length) > cap:
        return JSONResponse({"detail": "Request too large"}, status_code=413)
    with guard:
        t = time.monotonic()
        while recent and t - recent[0] >= 60:
            recent.popleft()
        if len(recent) >= 12 or not slots.acquire(blocking=False):
            return JSONResponse({"detail": "Local research rate limit"}, status_code=429,
                                headers={"Retry-After": "60"})
        recent.append(t)
    try:
        return await call_next(request)
    finally:
        slots.release()


class ResearchRequest(BaseModel):
    text: str = Field(min_length=1, max_length=6000)
    discover: bool = True
    max_pages: int = Field(default=4, ge=1, le=6)


@app.get("/health")
def health():
    with db.database() as conn:
        conn.execute("SELECT 1")
    return {"status": "ok", "ocr_installed": bool(tesseract())}


@app.post("/research")
def submit(payload: ResearchRequest):
    try:
        item = detect(payload.text)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if not payload.discover and not (item.url or item.gtin):
        raise HTTPException(422, "Discovery is required for free text")
    return research(item, discover=payload.discover, max_pages=payload.max_pages)


@app.post("/research/photo")
def upload(file: UploadFile):
    try:
        item = photo(file.file.read(MAX_PHOTO + 1))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return research(item)


@app.get("/research/{run_id}")
def saved(run_id: str):
    result = db.load(run_id)
    if not result:
        raise HTTPException(404, "Unknown research ID")
    return result
