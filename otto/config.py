"""Settings. Reads environment variables (and a local .env file if present).

Every integration is chosen here: a real adapter when its credentials exist, a mock otherwise.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
SEED_DIR = DATA_DIR / "seed"
ASSET_DIR = DATA_DIR / "assets"


def _load_dotenv() -> None:
    env = ROOT / ".env"
    if not env.exists():
        return
    for line in env.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip())


_load_dotenv()


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


@dataclass
class Settings:
    anthropic_api_key: str = field(default_factory=lambda: _env("ANTHROPIC_API_KEY"))
    model: str = field(default_factory=lambda: _env("OTTO_MODEL", "claude-opus-5-5"))
    effort: str = field(default_factory=lambda: _env("OTTO_EFFORT", "low"))
    signing_secret: str = field(default_factory=lambda: _env("LINK_SIGNING_SECRET", "dev-secret-change-me"))
    admin_token: str = field(default_factory=lambda: _env("ADMIN_TOKEN", "dev-admin"))
    hubspot_token: str = field(default_factory=lambda: _env("HUBSPOT_TOKEN"))
    hubspot_list_id: str = field(default_factory=lambda: _env("HUBSPOT_LIST_ID"))
    hubspot_public_owner_id: str = field(default_factory=lambda: _env("HUBSPOT_PUBLIC_OWNER_ID"))
    mail_host: str = field(default_factory=lambda: _env("MAIL_HOST"))
    mail_port: int = field(default_factory=lambda: int(_env("MAIL_PORT", "587") or 587))
    mail_user: str = field(default_factory=lambda: _env("MAIL_USER"))
    mail_password: str = field(default_factory=lambda: _env("MAIL_PASSWORD"))
    mail_from: str = field(default_factory=lambda: _env("MAIL_FROM", "otto@meetprompt.example"))
    teams_webhook_url: str = field(default_factory=lambda: _env("TEAMS_WEBHOOK_URL"))
    dev_mode: bool = field(default_factory=lambda: _env("OTTO_DEV_MODE", "1") == "1")
    db_path: Path = field(default_factory=lambda: Path(_env("OTTO_DB", str(DATA_DIR / "otto.db"))))
    # PRD §4 / D10: password valid for return visits for 30 days; attempts rate-limited
    code_ttl_days: int = 30
    max_code_requests: int = 5
    max_code_attempts: int = 5
    rate_window_minutes: int = 15
    contact_us_url: str = "https://meetprompt.com/contact"
    privacy_url: str = "https://meetprompt.com/privacy"

    # "claude" also works with `ant auth login` credentials (no key in .env); "mock" forces offline mode.
    llm: str = field(default_factory=lambda: _env("OTTO_LLM", "auto"))

    @property
    def llm_mode(self) -> str:
        if self.llm in ("claude", "mock"):
            return self.llm
        return "claude" if self.anthropic_api_key else "mock"


settings = Settings()
