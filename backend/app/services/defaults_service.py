from sqlalchemy.orm import Session

from app.repositories import setting_repository
from app.schemas.challenge_schema import FLAG_PREFIX_RE
from app.services.errors import BadRequest

DEFAULT_FLAG_PREFIX = "CTF"
KEY = "challenge_defaults"


def get_challenge_defaults(db: Session) -> dict:
    stored = setting_repository.get(db, KEY) or {}
    return {"flag_prefix": stored.get("flag_prefix", DEFAULT_FLAG_PREFIX)}


def put_challenge_defaults(db: Session, flag_prefix: str) -> dict:
    flag_prefix = flag_prefix.strip()
    if not FLAG_PREFIX_RE.fullmatch(flag_prefix):
        raise BadRequest(f"flag_prefix must match {FLAG_PREFIX_RE.pattern}", code="invalid_flag_prefix")
    setting_repository.put(db, KEY, {"flag_prefix": flag_prefix})
    db.commit()
    return get_challenge_defaults(db)
