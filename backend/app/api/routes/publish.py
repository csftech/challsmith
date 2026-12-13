from fastapi import APIRouter, BackgroundTasks, Depends
from sqlalchemy.orm import Session

from app.clients import ctfd_client, docker_client
from app.core.db import get_engine, get_session
from app.api.deps import get_ctfd_client, get_docker_ops
from app.schemas import publish_batch_schema
from app.services import publish_batch_service, publish_service

router = APIRouter()


@router.post("/challenges/{slug}/publish")
def publish(
    slug: str,
    tasks: BackgroundTasks,
    db: Session = Depends(get_session),
    docker: docker_client.DockerOps = Depends(get_docker_ops),
    ctfd: ctfd_client.CtfdClient = Depends(get_ctfd_client),
):
    run_id = publish_service.start_run(db, slug)
    tasks.add_task(publish_service.run_publish, lambda: Session(get_engine()), run_id, slug, docker, ctfd)
    return {"run_id": run_id}


@router.get("/publish-runs/{run_id}")
def get_run(run_id: int, db: Session = Depends(get_session)):
    return publish_service.get_run(db, run_id)


@router.post("/publish-batches")
def create_batch(
    body: publish_batch_schema.PublishBatchBody,
    tasks: BackgroundTasks,
    db: Session = Depends(get_session),
    docker: docker_client.DockerOps = Depends(get_docker_ops),
    ctfd: ctfd_client.CtfdClient = Depends(get_ctfd_client),
):
    batch_id = publish_batch_service.create_batch(db, body.slugs)
    tasks.add_task(publish_batch_service.run_batch, lambda: Session(get_engine()), batch_id, docker, ctfd)
    return {"batch_id": batch_id}


@router.get("/publish-batches/latest")
def latest_batch(db: Session = Depends(get_session)):
    return publish_batch_service.latest(db)


@router.post("/publish-batches/{batch_id}/cancel")
def cancel_batch(batch_id: int, db: Session = Depends(get_session)):
    publish_batch_service.cancel(db, batch_id)
    return {"ok": True}
