"""Application configuration (environment variables, prefix JPMS_).

Defaults run out-of-the-box on SQLite. For production point JPMS_DATABASE_URL
at PostgreSQL (postgresql+psycopg2://...) — the models are dialect-neutral.
"""
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="JPMS_", env_file=".env", extra="ignore")

    app_name: str = "Job Profile Management"
    database_url: str = f"sqlite:///{BASE_DIR / 'jobprofile.db'}"
    cors_origins: list[str] = ["*"]
    public_url: str = ""  # used for links in e-mails / webhooks, e.g. http://hr-server:8000

    # Generative AI — without a key the AI features run in corpus-mining mode.
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-5-5"
    anthropic_base_url: str = "https://api.anthropic.com"

    # Sessions. When empty a random secret is generated once and stored in the database.
    auth_secret: str = ""
    token_hours: int = 8  # session length
    captcha_enabled: bool = True  # sign-in needs a server-validated CAPTCHA
    captcha_ttl_seconds: int = 180

    # Optional SSO: validate Microsoft Entra ID / any OIDC access tokens as bearer tokens.
    oidc_issuer: str = ""  # e.g. https://login.microsoftonline.com/<tenant-id>/v2.0
    oidc_audience: str = ""  # the API's application (client) id
    oidc_role_claim: str = "roles"
    oidc_role_map: str = "{}"  # JSON, e.g. {"JPMS-Admin": "admin", "JPMS-HR": "hr"}

    # Optional Active Directory / LDAP sign-in (users type their domain username + password).
    ldap_url: str = ""  # ldaps://dc1.corp.local:636 (several, comma separated, = fail-over)
    ldap_domain: str = ""  # UPN suffix, e.g. corp.local -> binds as user@corp.local
    ldap_base_dn: str = ""  # e.g. DC=corp,DC=local
    ldap_bind_dn: str = ""  # optional read-only service account used to look users up
    ldap_bind_password: str = ""
    ldap_user_filter: str = "(&(objectCategory=person)(objectClass=user)(|(sAMAccountName={username})(userPrincipalName={username})))"
    ldap_group_map: str = "{}"  # JSON: {"JPMS-OA": "oa", "CN=JPMS-HR,OU=Groups,DC=corp,DC=local": "hr"} (CN or full DN)
    ldap_default_role: str = "employee"  # role of domain users in no mapped group; "none" = refuse them
    ldap_nested_groups: bool = False  # resolve nested group membership (AD matching rule in chain)
    ldap_start_tls: bool = False  # upgrade a plain ldap:// connection with StartTLS
    ldap_tls_verify: bool = True  # verify the domain controller certificate
    ldap_ca_file: str = ""  # PEM file with your internal CA (when it is not in the system store)
    ldap_employee_attr: str = "employeeID"  # attribute that holds the employee number (links to People)
    ldap_id_attr: str = "employeeID"  # attribute with the STABLE organisation id: the account is matched on it, so a changed user name / e-mail never creates a second account
    ldap_allow_unmapped: bool = False  # False: only users an administrator mapped (created) beforehand may sign in
    ldap_timeout: int = 10

    # Optional e-mail notifications.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_tls: bool = True

    db_pool_size: int = 10  # PostgreSQL connections kept per worker process
    db_max_overflow: int = 20

    scan_interval_hours: int = 24  # background review-due / expiry scan
    max_upload_mb: int = 50


settings = Settings()
