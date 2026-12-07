from pydantic import BaseModel


class ChallengeDefaultsBody(BaseModel):
    flag_prefix: str
