import re
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.body_limit import BodyLimit
from app.core.db import get_engine
from app.api.deps import require_session
from app.api.routes import auth, challenges, cleanup, defaults, network, publish, scenarios, startup, sync, templates
from app.services import cleanup_service, publish_batch_service, publish_service
from app.services.errors import DomainError


@asynccontextmanager
async def lifespan(_):
    with Session(get_engine()) as db:
        publish_service.fail_interrupted(db)
        publish_batch_service.interrupt_running(db)  # its runner died with the old process; it does not resume
        cleanup_service.end(db)  # a mark holder ran in this container and died with it
    yield


app = FastAPI(title="challsmith", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

# the three routes that take large bodies authenticate first and enforce their own limits
app.add_middleware(BodyLimit, max_bytes=1024 * 1024, exempt=re.compile(r"^/(challenges/[^/]+/(upload|files/.+)|sync/archive/preview)$"))


@app.exception_handler(DomainError)
def domain_error(_, e: DomainError):
    headers = {"WWW-Authenticate": "Bearer"} if e.status == 401 else None
    return JSONResponse({"detail": e.detail, "code": e.code}, status_code=e.status, headers=headers)


app.include_router(auth.public)
# Every later router must be mounted with dependencies=[Depends(require_session)].
app.include_router(auth.router)
app.include_router(templates.router, dependencies=[Depends(require_session)])
app.include_router(challenges.router, dependencies=[Depends(require_session)])
app.include_router(publish.router, dependencies=[Depends(require_session)])
app.include_router(sync.router, dependencies=[Depends(require_session)])
app.include_router(cleanup.router, dependencies=[Depends(require_session)])
app.include_router(scenarios.router, dependencies=[Depends(require_session)])
app.include_router(defaults.router, dependencies=[Depends(require_session)])
app.include_router(network.router, dependencies=[Depends(require_session)])
app.include_router(startup.router, dependencies=[Depends(require_session)])


@app.get("/health")
def health():
    return {"ok": True}
