import httpx2 as httpx
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api import deps
from app.clients.docker_client import DockerError
from app.clients.registry_client import RegistryError
from app.core.db import get_session
from app.services import scenario_service
from app.services.errors import BadGateway

router = APIRouter()
TAIL = 15  # lines of the error to show; DockerError already holds the docker output tail


@router.get("/scenarios")
def scenario_status(registry=Depends(deps.get_registry_client)):
    return scenario_service.status(registry)


@router.post("/scenarios/rebuild")
def rebuild(
    db: Session = Depends(get_session),
    docker=Depends(deps.get_docker_ops),
    registry=Depends(deps.get_registry_client),
):
    lines: list[str] = []
    try:
        digests = scenario_service.rebuild(db, docker, registry, lines.append)
    except (DockerError, RegistryError, httpx.HTTPError, OSError) as e:
        tail = "\n".join(str(e).splitlines()[-TAIL:])
        raise BadGateway(f"scenario rebuild failed: {tail}", code="scenario_rebuild_failed")
    return {"digests": digests, "log": lines}
