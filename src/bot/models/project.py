from pydantic import BaseModel, ConfigDict, Field


class Project(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    post_url: str = Field(min_length=1)
    github_url: str = Field(min_length=1)
    readme_url: str = Field(min_length=1)
    chat_id: int | None = None
    message_id: int | None = None
    owner_user_id: int | None = None
    created_at: str | None = None
    updated_at: str | None = None
