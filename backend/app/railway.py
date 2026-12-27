"""Single-service Railway entry point. The local FastAPI server stays independent."""
import os
from ipaddress import ip_address
from pathlib import Path

import uvicorn
from sqlalchemy import select
from starlette.datastructures import Headers, MutableHeaders
from starlette.staticfiles import StaticFiles


class RailwayEdge:
    """Use Railway's TLS and client-IP headers only in the Railway deployment."""

    def __init__(self, app, host):
        self.app = app
        self.host = host

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        scope = dict(scope)
        if (headers.get("host") == "healthcheck.railway.app"
                and scope["path"] == "/api/health" and scope["method"] == "GET"):
            # Only the platform's fixed health probe may reach this route over HTTP.
            scope["headers"] = list(scope["headers"])
            MutableHeaders(scope=scope)["host"] = self.host
            scope["scheme"] = "https"
        elif headers.getlist("x-forwarded-proto") == ["https"]:
            scope["scheme"] = "https"
        try:
            scope["client"] = (str(ip_address(headers.get("x-real-ip", ""))), 0)
        except ValueError:
            pass  # Retain the socket peer if the proxy didn't supply a valid IP.

        async def send_response(message):
            if message["type"] == "http.response.start":
                response = MutableHeaders(scope=message)
                response["X-Content-Type-Options"] = "nosniff"
                response["X-Frame-Options"] = "DENY"
                response["Referrer-Policy"] = "same-origin"
                if scope["path"].startswith("/api/"):
                    response["Cache-Control"] = "no-store"
            await send(message)

        await self.app(scope, receive, send_response)


def prepare(dist):
    from . import db, main, sync

    if not main.production or not (dist / "index.html").is_file():
        raise RuntimeError("Production settings and built frontend are required")
    db.metadata.create_all(db.engine)
    with db.engine.connect() as conn:
        imported = conn.scalar(select(db.syncs.c.updated_at))
    if not imported:
        sync.main()  # GET only. The snapshot is committed after the final page.
    main.app.mount("/", StaticFiles(directory=dist, html=True), name="dashboard")
    return RailwayEdge(main.app, os.environ["PUBLIC_HOST"])


def run():
    if (os.getenv("APP_ENV") != "production"
            or os.getenv("RAILWAY_VOLUME_MOUNT_PATH") != "/data"
            or os.getenv("DATABASE_URL") != "sqlite:////data/queue.sqlite"):
        raise SystemExit("Attach the production SQLite volume at /data before starting.")
    if not os.getenv("RAILWAY_PUBLIC_DOMAIN"):
        raise SystemExit("Generate a Railway public domain before starting.")
    os.umask(0o077)
    app = prepare(Path(__file__).resolve().parents[1] / "dist")
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ["PORT"]), workers=1,
                proxy_headers=False, access_log=False)


if __name__ == "__main__":
    run()
