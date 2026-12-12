from sqlalchemy.orm import Session

from app.repositories import setting_repository
from app.schemas.challenge_schema import FLAG_PREFIX_RE
from app.services.errors import BadRequest

DEFAULT_FLAG_PREFIX = "CTF"
DEFAULT_VALUE = 10
DEFAULT_CATEGORY = "Lab"
MAX_CATEGORY = 80  # CTFd's category column holds 80 characters
KEY = "challenge_defaults"


def get_challenge_defaults(db: Session) -> dict:
    stored = setting_repository.get(db, KEY) or {}
    # a setting saved before points and category existed holds only the prefix
    return {
        "flag_prefix": stored.get("flag_prefix", DEFAULT_FLAG_PREFIX),
        "value": stored.get("value", DEFAULT_VALUE),
        "category": stored.get("category", DEFAULT_CATEGORY),
    }


def put_challenge_defaults(db: Session, flag_prefix: str, value: int, category: str) -> dict:
    flag_prefix = flag_prefix.strip()
    category = category.strip()
    if not FLAG_PREFIX_RE.fullmatch(flag_prefix):
        raise BadRequest(f"flag_prefix must match {FLAG_PREFIX_RE.pattern}", code="invalid_flag_prefix")
    if value < 1:
        raise BadRequest("value must be a whole number of 1 or more", code="invalid_value")
    if not 1 <= len(category) <= MAX_CATEGORY:
        raise BadRequest(f"category must be 1 to {MAX_CATEGORY} characters", code="invalid_category")
    setting_repository.put(db, KEY, {"flag_prefix": flag_prefix, "value": value, "category": category})
    db.commit()
    return get_challenge_defaults(db)
