from pydantic import BaseModel, StrictInt


class ChallengeDefaultsBody(BaseModel):
    flag_prefix: str
    value: StrictInt
    category: str
