from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.db import get_session
from app.schemas.defaults_schema import ChallengeDefaultsBody
from app.services import defaults_service

router = APIRouter()


@router.get("/settings/challenge-defaults")
def get_challenge_defaults(db: Session = Depends(get_session)):
    return defaults_service.get_challenge_defaults(db)


@router.put("/settings/challenge-defaults")
def put_challenge_defaults(body: ChallengeDefaultsBody, db: Session = Depends(get_session)):
    return defaults_service.put_challenge_defaults(db, body.flag_prefix, body.value, body.category)
