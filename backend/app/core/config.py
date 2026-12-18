"""Application settings, loaded from environment variables and the repo-root .env file."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from sqlalchemy import URL

REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: Literal["dev", "test", "prod"] = "dev"
    app_base_url: str = "http://localhost:5173"
    api_prefix: str = "/api/v1"
    log_level: str = "INFO"
    log_dir: Path = Path("logs")

    postgres_user: str = "courtbook"
    postgres_password: SecretStr = SecretStr("")
    postgres_db: str = "courtbook"
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    test_postgres_db: str = "courtbook_test"

    jwt_secret: SecretStr
    mfa_encryption_key: SecretStr
    access_token_ttl_seconds: int = 600
    refresh_token_ttl_days: int = 30
    refresh_reuse_grace_seconds: int = 30
    mfa_challenge_ttl_seconds: int = 300
    email_verify_ttl_hours: int = 48
    password_reset_ttl_minutes: int = 60
    cookie_secure: bool = True
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:5173"]
    )
    login_max_failures: int = 5
    login_lockout_minutes: int = 15

    smtp_host: str = "localhost"
    smtp_port: int = 1025
    smtp_username: str = ""
    smtp_password: SecretStr = SecretStr("")
    smtp_starttls: bool = False
    mail_from: str = "CourtBook <no-reply@courtbook.local>"

    jobs_enabled: bool = True

    # Uploaded files (facility photos). Relative paths are resolved from the repo root.
    storage_dir: Path = Path("var/media")
    max_upload_bytes: int = 5 * 1024 * 1024
    max_photos_per_facility: int = 10

    # Geocoding: "none" (offline, default) or "nominatim" (sends addresses to OpenStreetMap).
    geocoder: Literal["none", "nominatim"] = "none"
    nominatim_url: str = "https://nominatim.openstreetmap.org"
    geocoder_user_agent: str = "CourtBook/0.1 (self-hosted court booking app)"

    facility_invite_ttl_days: int = 7

    # Booking: how long a selected slot is held during checkout, how far ahead players can
    # book, and how many unpaid holds one player may have at once.
    hold_minutes: int = 10
    booking_horizon_days: int = 60
    max_active_holds: int = 3

    google_oauth_enabled: bool = False
    google_client_id: str = ""
    google_client_secret: SecretStr = SecretStr("")

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, v: object) -> object:
        if isinstance(v, str):
            return [o.strip() for o in v.split(",") if o.strip()]
        return v

    @property
    def log_path(self) -> Path:
        return self.log_dir if self.log_dir.is_absolute() else REPO_ROOT / self.log_dir

    @property
    def storage_path(self) -> Path:
        return self.storage_dir if self.storage_dir.is_absolute() else REPO_ROOT / self.storage_dir

    @property
    def is_dev(self) -> bool:
        return self.app_env == "dev"

    def database_url(self, *, test: bool = False) -> str:
        return URL.create(
            "postgresql+asyncpg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.test_postgres_db if test else self.postgres_db,
        ).render_as_string(hide_password=False)

    @property
    def google_enabled(self) -> bool:
        return bool(
            self.google_oauth_enabled
            and self.google_client_id
            and self.google_client_secret.get_secret_value()
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
