from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PLACEHOLDER_SECRETS = {"changeme", "change-me", "secret", "your-secret-key"}


class Settings(BaseSettings):
    """Application settings, loaded from the environment and `.env` (NFR-014, NFR-095)."""

    ENVIRONMENT: Literal["development", "test", "production"] = "development"

    # Database
    DB_HOST: str = "localhost"
    DB_PORT: int = 5432
    DB_NAME: str = "thechosenone_db"
    DB_USER: str = "postgres"
    DB_PASSWORD: str
    TEST_DB_NAME: str = "chosen_one_test"

    # Tokens (SEC-001, SEC-002, SEC-007): one signing key, token type carried as a claim.
    JWT_SECRET_KEY: str
    JWT_ALGORITHM: Literal["HS256"] = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    INVITATION_EXPIRE_HOURS: int = 72

    # CORS and cookies (SEC-004, SEC-056). Stored as a comma-separated string.
    CORS_ALLOWED_ORIGINS: str = "http://localhost:3000"
    COOKIE_SECURE: bool = True
    COOKIE_SAMESITE: Literal["lax", "strict", "none"] = "lax"

    # Shared with the frontend's proxy so its client address header can be believed.
    PROXY_SHARED_SECRET: str | None = None

    # Frontend base URL, used to build invitation links (FR-201).
    FRONTEND_BASE_URL: str = "http://localhost:3000"

    # Inputs for the owner-run CLI (app/cli.py). Optional; remove ADMIN_PASSWORD after seeding.
    ADMIN_NAME: str | None = None
    ADMIN_EMAIL: str | None = None
    ADMIN_PASSWORD: str | None = None

    # Business timezone used for "today" and "yesterday" (FR-322).
    BUSINESS_TIMEZONE: str = "Asia/Kolkata"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        # A key left blank (as in a fresh copy of .env.example) means "use the default".
        env_ignore_empty=True,
        extra="ignore",
    )

    @field_validator("JWT_SECRET_KEY")
    @classmethod
    def _check_jwt_secret(cls, value: str) -> str:
        if len(value) < 32:
            raise ValueError("must be at least 32 characters")
        if value.strip().lower() in PLACEHOLDER_SECRETS:
            raise ValueError("must not be a placeholder value")
        return value

    @field_validator("PROXY_SHARED_SECRET")
    @classmethod
    def _check_proxy_secret(cls, value: str | None) -> str | None:
        if value is not None and len(value) < 32:
            raise ValueError("must be at least 32 characters")
        return value

    @field_validator(
        "ACCESS_TOKEN_EXPIRE_MINUTES", "REFRESH_TOKEN_EXPIRE_DAYS", "INVITATION_EXPIRE_HOURS"
    )
    @classmethod
    def _check_positive(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("must be greater than 0")
        return value

    @field_validator("BUSINESS_TIMEZONE")
    @classmethod
    def _check_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError, OSError):
            raise ValueError("must be a valid IANA timezone name, e.g. Asia/Kolkata") from None
        return value

    @field_validator("FRONTEND_BASE_URL")
    @classmethod
    def _check_frontend_url(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        if not value.startswith(("http://", "https://")):
            raise ValueError("must look like https://host[:port]")
        return value

    @field_validator("CORS_ALLOWED_ORIGINS")
    @classmethod
    def _check_origins(cls, value: str) -> str:
        origins = [item.strip() for item in value.split(",") if item.strip()]
        if not origins:
            raise ValueError("must contain at least one origin")
        for origin in origins:
            if origin == "*":
                raise ValueError("must not contain '*' because credentials are used")
            if not origin.startswith(("http://", "https://")) or origin.endswith("/"):
                raise ValueError(
                    f"'{origin}' must look like https://host[:port] with no trailing slash"
                )
        return ",".join(origins)

    @model_validator(mode="after")
    def _check_cross_field(self) -> "Settings":
        if self.COOKIE_SAMESITE == "none" and not self.COOKIE_SECURE:
            raise ValueError("COOKIE_SAMESITE=none requires COOKIE_SECURE=true")
        if self.ENVIRONMENT == "production" and not self.COOKIE_SECURE:
            raise ValueError("COOKIE_SECURE must be true in production")
        return self

    @property
    def cors_origins(self) -> list[str]:
        return self.CORS_ALLOWED_ORIGINS.split(",")


def load_settings() -> Settings:
    """Load settings or exit with a readable message (never echoes values)."""
    try:
        return Settings()
    except ValidationError as exc:
        lines = []
        for error in exc.errors():
            location = ".".join(str(part) for part in error["loc"]) or "settings"
            lines.append(f"  - {location}: {error['msg']}")
        raise SystemExit(
            "Invalid or missing configuration. Fix your environment or .env file "
            "(see .env.example):\n" + "\n".join(lines)
        ) from None


settings = load_settings()
