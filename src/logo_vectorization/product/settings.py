"""Validated environment settings for the product API and worker."""

from typing import Literal, Self

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class ProductSettings(BaseSettings):
    """Runtime settings loaded from process environment variables."""

    model_config = SettingsConfigDict(
        env_file=None,
        extra="ignore",
        populate_by_name=True,
    )

    env: Literal["dev", "test", "preview", "staging", "prod"] = Field(
        default="dev", alias="ENV"
    )
    database_url: str | None = Field(default=None, alias="DATABASE_URL")
    public_origin: str | None = Field(default=None, alias="VECTORIZATION_PUBLIC_ORIGIN")
    access_key: str | None = Field(default=None, alias="VECTORIZATION_ACCESS_KEY")
    vercel_url: str | None = Field(default=None, alias="VERCEL_URL")
    db_pool_min: int = Field(default=1, ge=1, alias="DB_POOL_MIN")
    db_pool_max: int = Field(default=10, ge=1, alias="DB_POOL_MAX")

    @model_validator(mode="after")
    def _validate_pool_bounds(self) -> Self:
        if self.db_pool_max < self.db_pool_min:
            raise ValueError(
                "DB_POOL_MAX must be greater than or equal to DB_POOL_MIN."
            )
        return self

    @property
    def hosted_origin(self) -> str | None:
        if self.public_origin:
            return self.public_origin
        if self.vercel_url:
            return f"https://{self.vercel_url}"
        return None


def load_settings() -> ProductSettings:
    """Load product settings from the current process environment."""
    return ProductSettings()
