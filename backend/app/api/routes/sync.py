from fastapi import APIRouter, Depends, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import HTTPException
from starlette.datastructures import UploadFile
from sqlalchemy.orm import Session

from app.core.db import get_session
from app.schemas.sync_schema import ApplyBody, ExportBody, GitSettings
from app.services import sync_service

router = APIRouter()


@router.get("/settings/git")
def get_git(db: Session = Depends(get_session)):
    return sync_service.get_git_settings(db)


@router.put("/settings/git")
def put_git(body: GitSettings, db: Session = Depends(get_session)):
    return sync_service.put_git_settings(db, body.model_dump())


@router.post("/sync/git/export")
def git_export(body: ExportBody, db: Session = Depends(get_session)):
    return sync_service.git_export(db, body.push)


@router.post("/sync/git/preview")
def git_preview(db: Session = Depends(get_session)):
    return sync_service.git_preview(db)


@router.post("/sync/archive/preview")
async def archive_preview(request: Request, db: Session = Depends(get_session)):
    await run_in_threadpool(db.rollback)  # release the connection require_session left idle in a transaction for the whole body
    # Starlette applies the max_files/max_fields limits to multipart only; other form types parse unbounded in memory
    if not request.headers.get("content-type", "").lower().startswith("multipart/form-data"):
        raise HTTPException(422, "file field required")
    async with request.form(max_files=1, max_fields=4) as form:  # parsed here, after require_session ran
        file = form.get("file")
        if not isinstance(file, UploadFile):
            raise HTTPException(422, "file field required")
        data = await run_in_threadpool(file.file.read, sync_service.MAX_UPLOAD + 1)
    result = await run_in_threadpool(sync_service.archive_preview, db, data)
    await run_in_threadpool(db.rollback)  # don't hold the connection while a slow client reads the response
    return result


@router.post("/sync/apply")
def apply(body: ApplyBody, db: Session = Depends(get_session)):
    return sync_service.apply(db, body.preview_id, body.decisions)


@router.get("/backup")
def backup(db: Session = Depends(get_session)):
    name, data = sync_service.backup(db)
    db.rollback()  # don't hold the connection while a slow client reads the body
    return Response(data, media_type="application/gzip", headers={"Content-Disposition": f'attachment; filename="{name}"'})
