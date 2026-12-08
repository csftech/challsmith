from pydantic import BaseModel, StrictInt


class InstanceStartBody(BaseModel):
    wait_seconds: StrictInt
