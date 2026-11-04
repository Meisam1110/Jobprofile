"""Application configuration (environment variables, prefix JPMS_).

Defaults run out-of-the-box on SQLite. For production point JPMS_DATABASE_URL
at PostgreSQL (postgresql+psycopg2://...) — the models are dialect-neutral.
"""
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="JPMS_", env_file=".env", extra="ignore")

    app_name: str = "Job Profile Management System"
    database_url: str = f"sqlite:///{BASE_DIR / 'jobprofile.db'}"
    cors_origins: list[str] = ["*"]
    public_url: str = ""  # used for links in e-mails / webhooks, e.g. http://hr-server:8000

    # Generative AI — without a key the AI features run in corpus-mining mode.
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-5-5"
    anthropic_base_url: str = "https://api.anthropic.com"

    # Sessions. When empty a random secret is generated once and stored in the database.
    auth_secret: str = ""
    token_hours: int = 12

    # Optional SSO: validate Microsoft Entra ID / any OIDC access tokens as bearer tokens.
    oidc_issuer: str = ""  # e.g. https://login.microsoftonline.com/<tenant-id>/v2.0
    oidc_audience: str = ""  # the API's application (client) id
    oidc_role_claim: str = "roles"
    oidc_role_map: str = "{}"  # JSON, e.g. {"JPMS-Admin": "admin", "JPMS-HR": "hr"}

    # Optional e-mail notifications.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_tls: bool = True

    scan_interval_hours: int = 24  # background review-due / expiry scan
    max_upload_mb: int = 50


settings = Settings()
