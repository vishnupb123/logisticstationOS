from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import (
    agents,
    analytics,
    decisions,
    health,
    rl,
    runtime,
    simulation,
    station_ops,
)
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.tracing import configure_tracing

configure_logging()
settings = get_settings()
if settings.console_tracing:
    configure_tracing()


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    # Live sessions' agents write their evaluations to the playbook (learning).
    from app.db.postgres import SessionLocal, check_connection
    from app.runtime.session import manager

    # No database (e.g. the hosted demo) → the agents run without playbook
    # learning instead of their thread dying on the first write.
    manager.session_factory = SessionLocal if check_connection() else None
    yield
    manager.stop_all()


app = FastAPI(title=settings.app_name, debug=settings.debug, lifespan=lifespan)

# Local-first, single-operator tool, not a public multi-tenant service
# (app/core/config.py::Settings.cors_allowed_origins) — a narrow,
# explicit allow-list for a local Vite dev server, not a wildcard.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(analytics.router)
app.include_router(agents.router)
app.include_router(simulation.router)
app.include_router(rl.router)
app.include_router(decisions.router)
app.include_router(station_ops.router)
app.include_router(runtime.router)


# Single-container hosting (docs/DEPLOY.md): when STATIC_DIR points at the
# built frontend, the API is also reachable under /api (same origin, so the
# CORS allow-list above stays as it is) and every other GET serves the SPA.
def _mount_frontend(static_dir: str) -> None:
    from pathlib import Path

    from fastapi.responses import FileResponse
    from starlette.types import ASGIApp, Receive, Scope, Send

    root = Path(static_dir).resolve()
    index = root / "index.html"
    if not index.is_file():
        return

    class _ApiPrefix:
        """Strips the /api prefix so the routers keep their own paths."""

        def __init__(self, nxt: ASGIApp):
            self.nxt = nxt

        async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
            if scope["type"] in ("http", "websocket"):
                path = scope["path"]
                if path == "/api" or path.startswith("/api/"):
                    scope = dict(scope, path=path[4:] or "/", raw_path=None)
            await self.nxt(scope, receive, send)

    app.add_middleware(_ApiPrefix)

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str) -> FileResponse:
        target = (root / full_path).resolve()
        if full_path and target.is_relative_to(root) and target.is_file():
            return FileResponse(target)
        return FileResponse(index)


if settings.static_dir:
    _mount_frontend(settings.static_dir)
