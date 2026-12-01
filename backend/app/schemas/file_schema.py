from pydantic import BaseModel, Field


class MoveItem(BaseModel):
    src: str
    dst: str


class MoveBody(BaseModel):
    items: list[MoveItem] = Field(min_length=1, max_length=2000)
    copy: bool = False
    overwrite: bool = False


class PathsBody(BaseModel):
    paths: list[str] = Field(min_length=1, max_length=2000)
