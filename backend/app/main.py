import asyncio
import os
from contextlib import asynccontextmanager, suppress

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import analytics, archive, auth, eval_api, intake, timeline
from .conversations import router
from .db import APP_ENV, engine, get_snapshot, metadata, remember_reports
from .followup import worker


@asynccontextmanager
async def lifespan(app: FastAPI):
    metadata.create_all(engine)
    with engine.begin() as conn:
        remember_reports(conn)
    tasks = [asyncio.create_task(worker(engine))]
    if evaluation:
        tasks.append(asyncio.create_task(evaluation.worker()))
    if intake.enabled():
        tasks.extend(asyncio.create_task(intake.worker(engine, work, delay))
                     for work, delay in [(intake.scan_page, 6), (intake.dispatch, 2)])
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        for task in tasks:
            with suppress(asyncio.CancelledError):
                await task
        engine.dispose()


def require_https(request: Request):
    if request.url.scheme != "https":
        raise HTTPException(400, "HTTPS required.")


production = APP_ENV == "production"
app = FastAPI(title="NDR Rescue", lifespan=lifespan,
              openapi_url=None if production else "/openapi.json",
              dependencies=[Depends(require_https)] if production else [])
if production:
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[os.environ["PUBLIC_HOST"]],
                       www_redirect=False)
evaluation = eval_api.Evaluation() if os.getenv("EVAL_ENABLED") == "1" else None
if evaluation:
    app.include_router(evaluation.router)
app.include_router(auth.router)
app.include_router(auth.management)
desk = [Depends(auth.require("cases"))]
app.include_router(router, dependencies=desk)
app.include_router(archive.router, dependencies=desk)
app.include_router(timeline.router, dependencies=desk)
app.include_router(analytics.router, dependencies=[Depends(auth.require("analytics"))])


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/cases", dependencies=desk)
def open_cases(response: Response):
    """Return a small, sanitized snapshot for local filtering."""
    response.headers["Cache-Control"] = "no-store"
    return get_snapshot()


@app.get("/api/outreach", dependencies=desk)
def outreach_status(response: Response):
    response.headers["Cache-Control"] = "no-store"
    return intake.monitor(engine)
