from pathlib import Path
from typing import Literal, Optional
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str = "user-service"
    APP_VERSION: str = "0.1.0"
    APP_ENV: Literal["development", "test", "production"] = "development"

    HOST: str = "0.0.0.0"
    PORT: int = 8000

    # Database URL must be supplied via environment in production (PostgreSQL required).
    DATABASE_URL: Optional[str] = None

    # Authentication & internal service-to-service secrets (supplied via environment).
    JWT_SECRET_KEY: Optional[str] = None
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_MINUTES: int = 60
    INTERNAL_SERVICE_TOKEN: Optional[str] = None

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def resolved_database_url(self) -> str:
        """Resolves DATABASE_URL strictly enforcing PostgreSQL in production."""
        raw = (self.DATABASE_URL or "").strip()

        if raw.startswith("postgres://"):
            raw = "postgresql+psycopg://" + raw[len("postgres://") :]
        elif raw.startswith("postgresql://"):
            raw = "postgresql+psycopg://" + raw[len("postgresql://") :]

        if self.APP_ENV == "production":
            if not raw:
                raise RuntimeError(
                    "DATABASE_URL is required when APP_ENV=production. "
                    "Configure a PostgreSQL connection string (postgresql+psycopg://...)."
                )
            if not raw.startswith("postgresql+psycopg://"):
                raise RuntimeError(
                    "Production mode requires PostgreSQL (postgresql+psycopg://...). "
                    "SQLite is disallowed in production."
                )
            return raw

        # Local development or isolated tests may use SQLite if DATABASE_URL is omitted.
        if not raw:
            data_dir = Path("data")
            data_dir.mkdir(parents=True, exist_ok=True)
            return "sqlite:///./data/user_service.db"

        return raw


settings = Settings()
