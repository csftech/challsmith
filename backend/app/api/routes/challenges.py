from fastapi import APIRouter, Depends, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import HTTPException
from starlette.datastructures import UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.clients import ctfd_client
from app.core.db import get_session
from app.api.deps import get_ctfd_client, get_docker_ops, get_registry_client
from app.schemas import challenge_schema
from app.schemas.challenge_schema import NewChallenge
from app.schemas.file_schema import MoveBody, PathsBody
from app.services import challenge_service, file_service

router = APIRouter()


@router.get("/challenges")
def list_challenges(db: Session = Depends(get_session), ctfd: ctfd_client.CtfdClient = Depends(get_ctfd_client)):
    return challenge_service.list_summaries(db, ctfd)


class OrderBody(BaseModel):
    order: list[str]


@router.put("/challenges/order")
def put_order(body: OrderBody, db: Session = Depends(get_session), ctfd: ctfd_client.CtfdClient = Depends(get_ctfd_client)):
    challenge_service.save_order(db, ctfd, body.order)
    return {"ok": True}


@router.post("/challenges")
def create_challenge(body: NewChallenge, db: Session = Depends(get_session)):
    challenge_service.create_challenge(db, body.slug, body.template, body.name)
    return {"slug": body.slug}


@router.get("/challenges/{slug}")
def get_challenge(slug: str, db: Session = Depends(get_session)):
    return challenge_service.detail(db, slug)


@router.put("/challenges/{slug}")
def put_meta(slug: str, meta: challenge_schema.ChallengeMeta, prune: bool = False, db: Session = Depends(get_session)):
    challenge_service.update_meta(db, slug, meta, prune)
    return {"ok": True}


@router.delete("/challenges/{slug}")
def remove_challenge(
    slug: str,
    db: Session = Depends(get_session),
    ctfd: ctfd_client.CtfdClient = Depends(get_ctfd_client),
    docker=Depends(get_docker_ops),
    registry=Depends(get_registry_client),
):
    # start_run's row lock: no publish can start between the running-publish check and the delete
    ch, _, _ = challenge_service.load_challenge(db, slug, lock=True)
    challenge_service.delete_challenge(db, ch, ctfd, docker, registry)
    return {"ok": True}


@router.get("/challenges/{slug}/files/{path:path}")
def get_file(slug: str, path: str, db: Session = Depends(get_session)):
    data = challenge_service.read_file(db, slug, path)
    db.rollback()  # don't hold the connection while a slow client reads the body
    return Response(data, media_type="application/octet-stream")


@router.put("/challenges/{slug}/files/{path:path}")
async def put_file(slug: str, path: str, request: Request, db: Session = Depends(get_session)):
    _, path = await run_in_threadpool(challenge_service.prepare_put, db, slug, path)
    await run_in_threadpool(db.rollback)  # release the connection require_session left idle in a transaction for the whole body
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        challenge_service.bounded(body, challenge_service.MAX_FILE)  # stop reading as soon as the limit is passed
    await run_in_threadpool(challenge_service.commit_put, db, slug, path, bytes(body))
    return {"ok": True}


@router.delete("/challenges/{slug}/files/{path:path}")
def delete_file(slug: str, path: str, db: Session = Depends(get_session)):
    challenge_service.remove_file(db, slug, path)
    return {"ok": True}


@router.post("/challenges/{slug}/upload")
async def upload(slug: str, dir: str, request: Request, db: Session = Depends(get_session)):
    await run_in_threadpool(db.rollback)  # release the connection require_session left idle in a transaction for the whole body
    # Starlette applies the max_files/max_fields limits to multipart only; other form types parse unbounded in memory
    if not request.headers.get("content-type", "").lower().startswith("multipart/form-data"):
        raise HTTPException(422, "file field required")
    async with request.form(max_files=1, max_fields=4) as form:  # parsed here, after require_session ran
        file = form.get("file")
        if not isinstance(file, UploadFile):
            raise HTTPException(422, "file field required")
        return {"files": await run_in_threadpool(challenge_service.upload, db, slug, dir, file.filename, file.file)}


@router.post("/challenges/{slug}/files-move")
def move_files(slug: str, body: MoveBody, db: Session = Depends(get_session)):
    return {"files": file_service.move(db, slug, body)}


@router.post("/challenges/{slug}/files-delete")
def delete_files(slug: str, body: PathsBody, db: Session = Depends(get_session)):
    return {"removed": file_service.delete(db, slug, body.paths)}


@router.post("/challenges/{slug}/files-archive")
def archive_files(slug: str, body: PathsBody, db: Session = Depends(get_session)):
    data = file_service.archive(db, slug, body.paths)
    db.rollback()  # don't hold the connection while a slow client reads the body
    return Response(content=data, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{slug}.zip"'})
