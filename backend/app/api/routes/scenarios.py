from fastapi import APIRouter, BackgroundTasks, Depends
from sqlalchemy.orm import Session

from app.api import deps
from app.core.db import get_engine, get_session
from app.services import scenario_service

router = APIRouter()


@router.get("/scenarios")
def scenario_status(registry=Depends(deps.get_registry_client)):
    return scenario_service.status(registry)


@router.post("/scenarios/rebuild", status_code=202)
def rebuild(
    tasks: BackgroundTasks,
    db: Session = Depends(get_session),
    docker=Depends(deps.get_docker_ops),
    registry_factory=Depends(deps.get_registry_factory),
):
    scenario_service.start(db)
    tasks.add_task(scenario_service.run, lambda: Session(get_engine()), docker, registry_factory)
    return scenario_service.current()


@router.get("/scenarios/rebuild")
def rebuild_status():
    return scenario_service.current()
