from contextlib import asynccontextmanager

from fastapi import FastAPI, Response

from .db import engine, get_snapshot, metadata


@asynccontextmanager
async def lifespan(app: FastAPI):
    metadata.create_all(engine)
    yield
    engine.dispose()


app = FastAPI(title="NDR Rescue", lifespan=lifespan)


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/cases")
def open_cases(response: Response):
    """Return a small, sanitized snapshot for local filtering."""
    response.headers["Cache-Control"] = "no-store"
    return get_snapshot()
