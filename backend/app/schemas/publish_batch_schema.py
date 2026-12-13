from pydantic import BaseModel, ConfigDict, Field


class PublishBatchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slugs: list[str] = Field(min_length=1, max_length=2000)
