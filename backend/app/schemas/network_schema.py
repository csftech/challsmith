from pydantic import BaseModel


class NetworkBody(BaseModel):
    listen: str
