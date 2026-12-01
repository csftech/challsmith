from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class MoveItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    src: str
    dst: str


class MoveBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[MoveItem] = Field(min_length=1, max_length=2000)
    mode: Literal["move", "copy"] = "move"
    overwrite: bool = False


class PathsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    paths: list[str] = Field(min_length=1, max_length=2000)
